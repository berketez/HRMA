# tests/cfd_native — YANMALI AKIŞ: uygulama (hibrit port) ve türbülans girişi
"""Kısa uygulama sınamaları; uzun koşu: native/cfd/tools/yanma/hibrit_port.py.

Marxman benzerliğinin (Pr = Sc = 1, ρμ sabit) alevsiz hâli Blasius sınır
tabakasıdır: aynı kurulum, kaba ağ, tepkime ve üfleme kapalı.
"""

from __future__ import annotations

import importlib.util
import json

import numpy as np
import pytest

from tests.cfd_native import NATIVE
from tests.cfd_native.test_rx_ortak import PERIYODIK, cozucu, duzlemsel_ag, durum, gaz

ARAC = NATIVE / 'tools' / 'yanma'


@pytest.fixture(scope='module')
def hp():
    spec = importlib.util.spec_from_file_location('hibrit_port', ARAC / 'hibrit_port.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_blasius_kendi_cozumu(hp):
    """f''(0) = 0,332057 (Blasius; White, Viscous Fluid Flow — kaynak doğrulanmadı)."""
    assert hp.blasius(0.0)[0] == pytest.approx(0.332057, abs=1e-6)


def test_turbulans_girisi_laminer_esdeger():
    """μ = 0, μ_t = m, Pr_t, Sc_t ⟷ μ = m, Pr, Sc: iç kalıntı aynı olmalı."""
    a, b = np.meshgrid(np.linspace(0, 1, 13), np.linspace(0, 1, 9), indexing='ij')
    ag = duzlemsel_ag(a, b)
    m = 3e-3
    W, gm = [28.0, 28.0], [1.4, 1.3]
    x, y = ag.zc, ag.rc
    f = np.sin(2 * np.pi * x) * np.cos(np.pi * y)
    alan = (1e5, 500 + 50 * f, 20 * f, 10 * np.cos(2 * np.pi * x) * np.sin(np.pi * y),
            np.stack([0.5 + 0.3 * f, 0.5 - 0.3 * f], axis=-1))
    lam = cozucu(ag, gas=gaz(W, gm, mu0=m, Pr=0.8, Sc=[0.6, 0.6]), viscous=True, **PERIYODIK)
    tur = cozucu(ag, gas=gaz(W, gm, mu0=0.0), viscous=True, Pr_t=0.8, Sc_t=0.6, **PERIYODIK)
    tur.set_mu_t(np.full((ag.ni, ag.nj), m))
    U, RY = durum(lam, ag, *alan)
    p, q = lam.residual(U, RY), tur.residual(U, RY)
    ic = np.s_[:, :-1]                              # duvar komşusu dışında (duvarda μ_t = 0)
    for k in ('dU', 'drhoY'):
        assert np.abs(p[k][ic] - q[k][ic]).max() <= 1e-11 * np.abs(p[k][ic]).max(), k
    assert np.abs(p['diffusive_i'][..., 3:]).max() > 0


def test_alevsiz_sinir_tabaka(hp, monkeypatch):
    """Kaba ağda Blasius sürtünmesi ve Reynolds benzeşimi (düz levha sınırı)."""
    monkeypatch.setattr(hp, 'YARICAP', 0.15)
    ag, c, _ = hp.kur('soguk', 24, 30)
    U, RY = hp.baslangic(ag, c, 'soguk')
    d = c.advance(U, RY, 6000, cfl=0.8, cfl_start=0.1, ramp_steps=500)
    satir, _ = hp.degerlendir(ag, c, d['U'], d['rhoY'], d, 'soguk')
    for s in satir[1:]:
        assert s['tau_w'] == pytest.approx(s['tau_blasius'], rel=0.10), s
        He_Hw = hp.CP * (hp.T_E - hp.T_W) + 0.5 * s['u_e'] ** 2
        assert s['q_w'] == pytest.approx(s['tau_w'] / s['u_e'] * He_Hw, rel=0.05), s


def test_kayitli_uygulama_sonucu_tutarli():
    """Yayımlanan JSON kendi bağıntılarıyla tutarlı mı (sahte sayı bekçisi)."""
    dosyalar = sorted((ARAC / 'cikti').glob('alevli_*.json'))
    assert dosyalar, 'uygulama çıktısı yok: tools/yanma/hibrit_port.py koşulmalı'
    for f in dosyalar:
        d = json.loads(f.read_text(encoding='utf-8'))
        assert abs(d['kutle_dengesi']) < 1e-3 and abs(d['enerji_dengesi']) < 1e-3, f.name
        for s in d['istasyonlar']:
            assert s['B'] == pytest.approx(s['mdot'] * s['u_e'] / s['tau_w'], rel=1e-9)
            assert s['Z_w_marxman'] == pytest.approx(s['B'] / (1 + s['B']), rel=1e-12)
            assert 0 < s['u_flame_ratio'] < 1 and s['T_max'] > 700.0
