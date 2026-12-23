# -*- coding: utf-8 -*-
"""Çok bloklu viskoz + SA jet çözücüsü (mb_viscous.hpp).

Ölçütler koşumdan önce yazıldı: native/cfd/tools/jet_viskoz/KABUL.md §3.
K2 ve K3 TUTMADI: SA ve SA-comp, M_c = 1 karışım tabakasını Papamoschou–Roshko
düzlüğünden hızlı büyütür. Ölçüt gevşetilmedi, düğümler kesin xfail'dir.
"""

from __future__ import annotations

import pytest

from tests.cfd_native.test_viskoz_ortak import YAPILAR, olcum

TOL = 1.0e-12
K1_BANDI = (0.065, 0.100)      # C_ω 0,081–0,091 ± %15
PR_BANDI = (0.10, 0.35)        # Φ(M_c ≳ 1): 0,20–0,25 ± 0,10


def _tabaka():
    import sys

    from tests.cfd_native import NATIVE
    sys.path[:0] = [str(NATIVE / 'tools' / 'jet_viskoz'), str(NATIVE / 'tools')]
    import tabaka
    return tabaka


def _boru_alani(t, nj=24, eksen_boyu=3.0, eq=False):
    """Boru + jet + ortam; bütün bloklar dikdörtgen hücreli."""
    import numpy as np
    r = np.linspace(0.0, 1.0, nj + 1)
    Z, R = t.pipe_nodes(1.0, 1.0, 12, r)
    return t.mb.nozzle_plume(Z, R, jet_length=eksen_boyu, far_radius=2.0,
                             lip_thickness=0.0, ni_jet=30, nj_ambient=nj)


def _cozucu(t, dom, u_dis, mu, sa=True, u_ic=None, **ek):
    import numpy as np
    rho = t.P / (t.RGAS * t.T)
    u_ic = u_dis if u_ic is None else u_ic
    s = t.vj.ViscousJetSolver(
        dom, ambient=t.mb.Ambient(t.P, t.T, t.RGAS, coflow=u_dis),
        inlet={'state': (rho, u_ic, 0.0, t.P)}, transport=t.transport(mu),
        R=t.RGAS, turbulence='sa' if sa else 'laminar', outlet_backflow='far_field',
        wall_distance=[np.full((dom.grid(b)['ni'], dom.grid(b)['nj']), 1e6)
                       for b in range(3)] if sa else None, **ek)
    return s, rho


def olc_duzgun_akis():
    """V1: düzgün akış; ölçekler μ_e U/h² (momentum), ×U (enerji), ν̃U/h."""
    import numpy as np
    t = _tabaka()
    dom = _boru_alani(t)
    u, mu = 700.0, 1e-3
    s, rho = _cozucu(t, dom, u, mu)
    s.set_state([t.prim_block(dom, b, rho, u, t.P) for b in range(3)])
    r = s.viscous_rate()
    h = 1.0 / 24
    nt = max(x.max() for x in s.nu_tilde())
    v = [max(float(np.abs(x[..., q]).max()) for x in r['rate']) for q in range(4)]
    # Enerji: (γ/(γ−1))·R·T·μ/h² ölçeği sıcaklık yuvarlamasını taşır.
    return {'kutle': v[0], 'mom': max(v[1:3]) / (mu * u / h ** 2),
            'enerji': v[3] / (mu * (u * u + 3.5 * t.RGAS * t.T) / h ** 2),
            'nu': max(float(np.abs(x).max()) for x in r['nu_rate']) / (nt * u / h)}


def olc_poiseuille():
    """V2: u_z = U(1 − r²/R²) → viskoz z-kuvveti −4μU/R²; işin ayrımı da."""
    import numpy as np
    t = _tabaka()
    dom = _boru_alani(t)
    s, rho = _cozucu(t, dom, 100.0, 1e-3, sa=False)
    U = []
    for b in range(3):
        g = dom.grid(b)
        x = g['r_centers']
        U.append(np.ascontiguousarray(
            t.prim_block(dom, b, rho, 100.0 * (1.0 - x ** 2), t.P)))
    s.set_state(U)
    r = s.viscous_rate()['rate'][0]
    x = dom.grid(0)['r_centers'][3:-3, 1:-2]
    f = r[3:-3, 1:-2]
    exact = -4.0 * 1e-3 * 100.0
    power = 1e-3 * 100.0 ** 2 * (8.0 * x ** 2 - 4.0)
    return {'mom': float(np.abs(f[..., 1] / exact - 1.0).max()),
            'is': float(np.abs(f[..., 3] - power).max() / np.abs(power).max())}


def olc_teleskopik():
    """V3: rastgele alan; dış yüzlerde viskoz akı 0 → blokların toplamı 0."""
    import numpy as np
    t = _tabaka()
    dom = _boru_alani(t)
    s, rho = _cozucu(t, dom, 700.0, 1e-2)
    g = np.random.default_rng(20261222)
    U = []
    for b in range(3):
        a = t.prim_block(dom, b, rho, 700.0, t.P)
        a[..., 0] *= 1.0 + 0.2 * g.random(a.shape[:2])
        a[..., 2] += 30.0 * (g.random(a.shape[:2]) - 0.5)
        a[..., 1] *= 1.0 + 0.1 * g.random(a.shape[:2])
        a[..., 3] *= 1.2
        U.append(np.ascontiguousarray(a))
    s.set_state(U, nu_tilde=[np.ascontiguousarray(1e-2 * g.random(a.shape[:2]))
                             for a in U])
    r = s.viscous_rate()
    out, tek = {}, {}
    for q, ad in ((1, 'z_mom'), (3, 'enerji')):
        v = [x[..., q] * dom.grid(b)['volume'] for b, x in enumerate(r['rate'])]
        size = sum(float(np.abs(x).sum()) for x in v)
        out[ad] = abs(sum(float(x.sum()) for x in v)) / size
        tek[ad] = max(abs(float(x.sum())) for x in v) / size   # tek blok 0 DEĞİL
    return {'toplam': out, 'tek_blok': tek, 'kutle': max(
        float(np.abs(x[..., 0]).max()) for x in r['rate'])}


def olc_euler_siniri():
    """V4: μ → 0 (1e-30), laminer: JetSolver ile 10 adım, sıvı örnek jeti."""
    import numpy as np
    t = _tabaka()
    import jet
    k, dom, euler, _, info = jet.jet.build(0.0, 6)
    U0 = euler.state()
    tr = t.transport(1e-30, gamma=k['gamma'], r=k['R'], t_ref=k['T0'])
    s = t.vj.ViscousJetSolver(
        dom, ambient=t.mb.Ambient(info['p_ambient_Pa'], info['T_ambient_model_K'],
                                  k['R']),
        inlet={q: k[q] for q in ('R', 'P0', 'T0')}, transport=tr, R=k['R'],
        turbulence='laminar')
    s.set_state(U0)
    ayar = dict(t_end=1.0, max_steps=10, cfl=0.6, ramp_steps=1, first_order_steps=3)
    a, b = euler.advance(cfl_start=0.06, **ayar), s.advance(**ayar)
    fark = max(float((np.abs(x - y).max((0, 1)) / np.abs(x).max((0, 1))).max())
               for x, y in zip(euler.state(), s.state()))
    oynama = max(float(np.abs(x[..., 0] / y[..., 0] - 1.0).max())
                 for x, y in zip(U0, s.state()))
    return {'fark': fark, 'dt': abs(a['time'] / b['time'] - 1.0), 'oynama': oynama}


def olc_capraz():
    """V5/V6: boru bloğu ⟷ var olan tek blok operatörleri (aynı ağ, aynı alan)."""
    import numpy as np

    import hrma_cfd_native as nat
    t = _tabaka()
    dom = _boru_alani(t)
    g = dom.grid(0)
    op = nat.ViscousOperator(*(np.ascontiguousarray(g[a]) for a in (
        'Z', 'R', 'volume', 'area_planar', 'face_i', 'face_j', 'z_centers',
        'r_centers')))
    ic = (slice(3, -3), slice(2, -3))
    rho = t.P / (t.RGAS * t.T)
    z, r = g['z_centers'], g['r_centers']
    mu = 1.0e-3

    def kos(uz, ur, T, nt=None, d=None, **ek):
        a = dict(turbulence='laminar') if nt is None else dict(
            turbulence='sa', wall_distance=[
                d if b == 0 else np.full((dom.grid(b)['ni'], dom.grid(b)['nj']), 1.0)
                for b in range(3)])
        s = t.vj.ViscousJetSolver(
            dom, ambient=t.mb.Ambient(t.P, t.T, t.RGAS, coflow=100.0),
            inlet={'state': (rho, 100.0, 0.0, t.P)}, transport=t.transport(mu),
            R=t.RGAS, outlet_backflow='far_field', **a, **ek)
        q = t.P / (t.RGAS * T)
        U0 = np.stack([q, q * uz, q * ur, t.P / (t.GAMMA - 1)
                       + 0.5 * q * (uz ** 2 + ur ** 2)], -1)
        U = [np.ascontiguousarray(U0)] + [t.prim_block(dom, b, rho, 100.0, t.P)
                                          for b in (1, 2)]
        s.set_state(U, nu_tilde=None if nt is None else [nt] + [
            np.full(x.shape[:2], 1e-3) for x in U[1:]])
        return s.viscous_rate(), np.ascontiguousarray(np.moveaxis(U0, -1, 0))
    # V5: u_z(r), ν̃(r) iki işaretli bölge içermez; taşınım tam sıfırdır.
    one = np.ones_like(r)
    nt = np.ascontiguousarray((mu / rho) * (40.0 + 25.0 * np.cos(2.5 * r)))
    d = np.ascontiguousarray(1.0001 - r)
    a, U = kos(80.0 * r ** 2, 0.0 * r, t.T * one, nt, d)
    sa = nat.SaNegOperator(op)
    om = np.ascontiguousarray(160.0 * r)
    v5 = {}
    for ad, c5 in (('sa', 0.0), ('sa_comp', 3.5)):
        if c5:
            a, U = kos(80.0 * r ** 2, 0.0 * r, t.T * one, nt, d,
                       compressibility_c5=c5)
        b, _ = sa.residual(U, t.transport(mu), R=t.RGAS, nu_tilde=nt, omega=om,
                           wall_distance=d)
        beklenen = b / rho - c5 * nt ** 2 * om ** 2 / (t.GAMMA * t.RGAS * t.T)
        fark = np.abs(a['nu_rate'][0] - beklenen)[ic]
        v5[ad] = float(fark.max() / np.abs(beklenen[ic]).max())
        v5[ad + '_mu_t'] = float(np.abs(a['mu_t'][0] / _['mu_t'] - 1.0)[ic].max())
    # V6: iki yönlü hız ve sıcaklık alanı.
    uz = 100.0 + 20.0 * np.sin(3.0 * z) * np.cos(2.0 * r)
    ur = 15.0 * r * np.cos(2.0 * z)
    T = t.T * (1.0 + 0.1 * np.sin(2.0 * z + r ** 2))
    a, U = kos(uz, ur, T)
    b, _ = op.residual(U, t.transport(mu), R=t.RGAS, wall_thermal='adiabatic')
    v6 = {ad: float(np.abs(a['rate'][0][..., q] - b[q])[ic].max()
                    / np.abs(b[q][ic]).max())
          for q, ad in ((1, 'z'), (2, 'r'), (3, 'enerji'))}
    return {'v5': v5, 'v6': v6}


def _buyume(mc, r, c5, **ek):
    t = _tabaka()
    d = t.measure(*t.run(mc, r, c5, h=0.005, budget_s=60.0, **ek))
    return {q: d[q] for q in ('C_omega_effective', 'phi_mid', 'change',
                              'cells_across_end', 'nu_tilde_min', 'steps',
                              'linear_fit_max_dev')}


def olc_tabaka():
    import hrma_cfd_native as nat
    if nat.build_info()['build'] == 'debug':     # ASan'da dakikalar; ölçüt ref'te
        return None
    return {'K1': _buyume(0.3, 0.7, 0.0, length=3.2, steps=3000),
            'K2': _buyume(1.0, 0.4, 3.5, steps=1500),
            'K3': _buyume(1.0, 0.4, 0.0, steps=1500)}


def olc_red():
    import numpy as np
    t = _tabaka()
    dom = _boru_alani(t)
    out = {}

    def dene(ad, f):
        try:
            f()
            out[ad] = 'KABUL'
        except Exception as e:                              # noqa: BLE001
            out[ad] = type(e).__name__
    dene('R uyumsuz', lambda: t.vj.ViscousJetSolver(
        dom, ambient=t.mb.Ambient(t.P, t.T, 300.0),
        inlet={'state': (1.0, 0.0, 0.0, t.P)}, transport=t.transport(1e-5),
        R=300.0, turbulence='laminar'))
    dene('duvar uzaklığı yok', lambda: t.vj.ViscousJetSolver(
        dom, ambient=t.mb.Ambient(t.P, t.T, t.RGAS),
        inlet={'state': (1.0, 0.0, 0.0, t.P)}, transport=t.transport(1e-5),
        R=t.RGAS, turbulence='sa'))
    dene('oran 0', lambda: _cozucu(t, dom, 10.0, 1e-5, nu_ratio_inlet=0.0))
    s, rho = _cozucu(t, dom, 700.0, 1e-3)
    dene('durum yok', lambda: s.advance(max_steps=1, cfl=0.5, t_end=1.0))
    U = [t.prim_block(dom, b, rho, 700.0, t.P) for b in range(3)]
    U[1][3, 4, 3] = 1.0                                     # negatif basınç
    s.set_state([np.ascontiguousarray(x) for x in U],
                nu_tilde=[np.full(x.shape[:2], 1e-3) for x in U])
    dene('negatif basınç', lambda: s.advance(max_steps=1, cfl=0.5, t_end=1.0))
    out['durum korunur'] = str(float(s.state()[1][3, 4, 3]))
    return out


@pytest.mark.parametrize('cfg', YAPILAR)
def test_v1_duzgun_akis_kalintisi_sifir(cfg):
    d = olcum(cfg, __name__, 'olc_duzgun_akis')
    assert d['kutle'] == 0.0 and max(d.values()) <= TOL, d


@pytest.mark.parametrize('cfg', YAPILAR)
def test_v2_poiseuille_kuvveti(cfg):
    d = olcum(cfg, __name__, 'olc_poiseuille')
    assert max(d.values()) <= 0.01, d


@pytest.mark.parametrize('cfg', YAPILAR)
def test_v3_viskoz_aki_teleskopik(cfg):
    d = olcum(cfg, __name__, 'olc_teleskopik')
    assert d['kutle'] == 0.0 and max(d['toplam'].values()) <= TOL, d
    assert min(d['tek_blok'].values()) > 1e-6, d            # arayüzden akı geçiyor


@pytest.mark.parametrize('cfg', YAPILAR)
def test_v4_viskozite_sifira_giderken_euler(cfg):
    d = olcum(cfg, __name__, 'olc_euler_siniri')
    assert d['fark'] <= TOL and d['dt'] <= TOL, d
    assert d['oynama'] > 1e-4, d


@pytest.mark.parametrize('cfg', YAPILAR)
def test_v5_v6_tek_blok_operatorleriyle_ayni(cfg):
    d = olcum(cfg, __name__, 'olc_capraz')
    assert max(d['v5'].values()) <= 1e-10, d['v5']
    assert max(d['v6'].values()) <= 1e-2, d['v6']


def test_k1_dusuk_mach_tabaka_buyumesi():
    d = olcum('ref', __name__, 'olc_tabaka')['K1']
    assert d['change'] < 1e-5 and d['cells_across_end'] >= 8, d
    assert K1_BANDI[0] <= d['C_omega_effective'] <= K1_BANDI[1], d


@pytest.mark.xfail(strict=True, reason='KABUL.md K2 TUTMADI: SA-comp Φ(M_c = 1) '
                   'Papamoschou–Roshko bandının (0,10–0,35) üstünde')
def test_k2_sa_comp_papamoschou_roshko_bandi():
    d = olcum('ref', __name__, 'olc_tabaka')['K2']
    assert PR_BANDI[0] <= d['phi_mid'] <= PR_BANDI[1], d


@pytest.mark.xfail(strict=True, reason='KABUL.md K3 TUTMADI (beklenen): SA '
                   'sıkıştırılabilirlik düzeltmesiz')
def test_k3_sa_papamoschou_roshko_bandi():
    d = olcum('ref', __name__, 'olc_tabaka')['K3']
    assert PR_BANDI[0] <= d['phi_mid'] <= PR_BANDI[1], d


def test_sa_comp_buyumeyi_dusurur():
    d = olcum('ref', __name__, 'olc_tabaka')
    assert d['K2']['phi_mid'] < 0.7 * d['K3']['phi_mid'], d
    assert min(x['nu_tilde_min'] for x in d.values()) >= 0.0


@pytest.mark.parametrize('cfg', YAPILAR)
def test_bozuk_girdi_adli_istisna(cfg):
    d = olcum(cfg, __name__, 'olc_red')
    assert float(d.pop('durum korunur')) == 1.0
    assert 'KABUL' not in d.values(), d
