# -*- coding: utf-8 -*-
"""SST-2003m kaynak terimleri (sst.hpp) ⟷ bağımsız NumPy kâhini.

Ölçütler koşumdan önce yazıldı: native/cfd/tools/jet_viskoz/KABUL.md §4.
Denklem ve sabitlerin kaynağı NASA TMR, tmbwg.github.io/turbmodels/sst.html,
SST-2003m (22 Ara 2026'da okundu). Kâhin o sayfanın denklemlerinden AYRI
yazıldı: C++ ω üretimini k'sız biçimde, kâhin γρP̃/μ_t biçiminde hesaplar.
"""

from __future__ import annotations

import pytest

from tests.cfd_native.test_viskoz_ortak import YAPILAR, olcum

TOL = 1.0e-12
#: TMR sst.html: ortak sabitler ve SST-2003'ün γ'ları.
TMR = {'beta_star': 0.09, 'a1': 0.31, 'kappa': 0.41, 'sigma_k1': 0.85,
       'sigma_w1': 0.5, 'beta1': 0.075, 'gamma1': 5.0 / 9.0, 'sigma_k2': 1.0,
       'sigma_w2': 0.856, 'beta2': 0.0828, 'gamma2': 0.44,
       'production_limit': 10.0, 'cd_floor': 1e-10}


def _noktalar(n=10_000, tohum=0):
    """ρ, k, ω, μ, S, ∇k·∇ω, d: jet ve sınır tabakasının geniş zarfı."""
    import numpy as np
    g = np.random.default_rng([20261222, 31, tohum])
    rho = 10.0 ** g.uniform(-2, 1.5, n)
    k = 10.0 ** g.uniform(-6, 5, n)
    omega = 10.0 ** g.uniform(0, 8, n)
    mu = 10.0 ** g.uniform(-5.5, -3.5, n)
    strain = 10.0 ** g.uniform(-2, 8, n)
    cross = 10.0 ** g.uniform(-3, 14, n) * np.where(g.random(n) < 0.5, -1.0, 1.0)
    d = 10.0 ** g.uniform(-6, 0.5, n)
    strain[:50] = 0.0
    cross[50:100] = 0.0
    return rho, k, omega, mu, strain, cross, d


def _kahin(rho, k, w, mu, S, cross, d):
    import numpy as np
    c = TMR
    nu = mu / rho
    raw = 2.0 * rho * c['sigma_w2'] / w * cross
    cd = np.maximum(raw, 1e-10)
    wall = np.sqrt(k) / (c['beta_star'] * w * d)
    visc = 500.0 * nu / (d ** 2 * w)
    arg1 = np.minimum(np.maximum(wall, visc),
                      4.0 * rho * c['sigma_w2'] * k / (cd * d ** 2))
    arg2 = np.maximum(2.0 * wall, visc)
    with np.errstate(over='ignore'):
        f1 = np.tanh(arg1 ** 4)
        f2 = np.tanh(arg2 ** 2)
    mu_t = rho * c['a1'] * k / np.maximum(c['a1'] * w, S * f2)

    def mix(name):
        return f1 * c[name + '1'] + (1.0 - f1) * c[name + '2']
    limited = np.minimum(mu_t * S ** 2, 10.0 * c['beta_star'] * rho * w * k)
    return {'f1': f1, 'f2': f2, 'mu_t': mu_t, 'sigma_k': mix('sigma_k'),
            'sigma_w': mix('sigma_w'), 'production_k': limited,
            'destruction_k': c['beta_star'] * rho * w * k,
            'production_w': mix('gamma') * rho / mu_t * limited,
            'destruction_w': mix('beta') * rho * w ** 2,
            'cross_w': (1.0 - f1) * raw, '_raw': raw}


def olc_kahin():
    import numpy as np

    from hrma_cfd_native import sst
    p = _noktalar()
    a, b = sst.source(*p), _kahin(*p)
    raw = np.abs(b.pop('_raw'))
    out = {}
    for ad, dogru in b.items():
        # (1 − F1) yuvarlaması: ölçek, karışımdan önceki çapraz terimdir.
        olcek = raw if ad == 'cross_w' else np.abs(dogru)
        m = olcek > 0.0
        out[ad] = float((np.abs(a[ad] - dogru)[m] / olcek[m]).max())
        assert np.array_equal(a[ad][~m], dogru[~m])
    dallar = dict(sinirli=int((b['production_k'] < b['mu_t'] * p[4] ** 2).sum()),
                  gerilme=int((p[4] * b['f2'] > 0.31 * p[2]).sum()),
                  ic=int((b['f1'] > 0.99).sum()), dis=int((b['f1'] < 0.01).sum()),
                  negatif_capraz=int((b['cross_w'] < 0.0).sum()))
    return {'fark': out, 'dallar': dallar, 'sabitler': sst.constants()}


def olc_duzgun_akis():
    import numpy as np

    from hrma_cfd_native import sst
    p = list(_noktalar(500, 1))
    p[4] = np.zeros(500)
    s = sst.source(*p)
    sifir_k = [np.array([1.2]), np.array([0.0]), np.array([1e3]), np.array([1.8e-5]),
               np.array([1e4]), np.array([0.0]), np.array([1e-3])]
    z = sst.source(*sifir_k)
    return {'Pk': float(np.abs(s['production_k']).max()),
            'Pw': float(np.abs(s['production_w']).max()),
            'k_sifir': {a: float(v[0]) for a, v in z.items()}}


def olc_pozitiflik():
    import numpy as np

    from hrma_cfd_native import sst
    en_k, en_w = np.inf, np.inf
    for t, dt in enumerate(10.0 ** np.arange(-9.0, 3.1, 1.0)):
        k, w = sst.integrate(*_noktalar(4000, 10 + t), dt=float(dt), steps=3)
        en_k, en_w = min(en_k, float(k.min())), min(en_w, float(w.min()))
    return {'k': en_k, 'w': en_w}


def olc_sonum():
    """S = 0, duvardan uzak: k = k0 (1 + β2 ω0 t)^(−β*/β2) (kapalı çözüm)."""
    import numpy as np

    from hrma_cfd_native import sst
    one = np.ones(1)
    k0, w0, n, t = 10.0, 1000.0, 20000, 1.0e-2
    k, w = sst.integrate(one, k0 * one, w0 * one, 1.8e-5 * one, 0 * one, 0 * one,
                         1.0e3 * one, dt=t / n, steps=n)
    x = 1.0 + TMR['beta2'] * w0 * t
    return {'k': float(k[0] / (k0 * x ** (-0.09 / 0.0828)) - 1.0),
            'w': float(w[0] / (w0 / x) - 1.0), 'azalma': float(k[0] / k0)}


def olc_karisim():
    import numpy as np

    from hrma_cfd_native import sst
    d = np.logspace(-7, 3, 200)
    o = np.ones_like(d)
    s = sst.source(1.2 * o, 1.0 * o, 1e3 * o, 1.8e-5 * o, 1e3 * o, 1e3 * o, d)
    return {'f1': s['f1'].tolist(), 'f2': s['f2'].tolist(),
            'duvar_w': sst.wall_omega(1.5e-5, 1e-5)}


def olc_red():
    import numpy as np

    from hrma_cfd_native import sst
    ad = ('rho', 'k', 'omega', 'mu', 'strain', 'cross', 'wall_distance')
    red = {}
    for q, v in [('rho', 0.0), ('k', -1e-30), ('omega', 0.0), ('mu', -1.0),
                 ('strain', -1.0), ('cross', np.nan), ('wall_distance', 0.0),
                 ('omega', np.inf)]:
        p = dict(zip(ad, _noktalar(8, 2)))
        p[q] = p[q].copy()
        p[q][3] = v
        try:
            sst.source(**p)
            red[f'{q}={v}'] = 'KABUL'
        except ValueError as e:
            red[f'{q}={v}'] = 'ValueError' if q in str(e) or 'strain' in str(e) else str(e)
    return red


@pytest.mark.parametrize('cfg', YAPILAR)
def test_s1_kaynak_kahinle_ayni(cfg):
    d = olcum(cfg, __name__, 'olc_kahin')
    assert max(d['fark'].values()) <= TOL, d['fark']
    assert min(d['dallar'].values()) >= 100, d['dallar']   # her dal sınandı
    for ad, deger in TMR.items():
        assert d['sabitler'][ad] == deger, ad


@pytest.mark.parametrize('cfg', YAPILAR)
def test_s2_duzgun_akista_uretim_sifir(cfg):
    d = olcum(cfg, __name__, 'olc_duzgun_akis')
    assert d['Pk'] == 0.0 and d['Pw'] == 0.0
    z = d['k_sifir']
    assert z['mu_t'] == 0.0 and z['production_k'] == 0.0 and z['production_w'] > 0.0


@pytest.mark.parametrize('cfg', YAPILAR)
def test_s3_nokta_ortuk_adim_pozitif_kalir(cfg):
    d = olcum(cfg, __name__, 'olc_pozitiflik')
    assert d['k'] >= 0.0 and d['w'] > 0.0, d


@pytest.mark.parametrize('cfg', YAPILAR)
def test_s4_turbulans_sonumu_kapali_cozum(cfg):
    d = olcum(cfg, __name__, 'olc_sonum')
    assert abs(d['k']) <= 1e-3 and abs(d['w']) <= 1e-3, d
    assert d['azalma'] < 0.6


@pytest.mark.parametrize('cfg', YAPILAR)
def test_s5_karisim_islevleri(cfg):
    d = olcum(cfg, __name__, 'olc_karisim')
    for f in (d['f1'], d['f2']):
        assert all(0.0 <= x <= 1.0 for x in f)
        assert f[0] == 1.0 and f[-1] < 1e-6
    assert d['duvar_w'] == pytest.approx(60.0 * 1.5e-5 / (0.075 * 1e-10), rel=1e-14)


@pytest.mark.parametrize('cfg', YAPILAR)
def test_tanim_disi_girdi_reddedilir(cfg):
    d = olcum(cfg, __name__, 'olc_red')
    assert set(d.values()) == {'ValueError'}, d
