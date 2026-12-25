# -*- coding: utf-8 -*-
"""Ses altı çıkışta Pb'nin akıya doğrudan yazılması ve geri akış (boundary.hpp).

Ölçütler koşumdan önce yazıldı: native/cfd/tools/duvar_isisi/KABUL.md (Ç2, Ç3).
Beklentiler bağımsızdır: enerji denklemi, izantropik bağıntı, akustik uyumluluk.
"""

from __future__ import annotations

import pytest

from tests.cfd_native.test_ortuk_ortak import hata_adi, olcum

YAPILAR = ('ref', 'debug')
G, R, PB, TA = 1.4, 296.8, 1.0e5, 283.0


def _aki(d, nz, nr):
    """F(b)·n̂ (numpy, çekirdekten bağımsız)."""
    rho, uz, ur, p = d['state']
    un = uz * nz + ur * nr
    h = G / (G - 1.0) * p / rho + 0.5 * (uz * uz + ur * ur)
    return [rho * un, rho * un * uz + p * nz, rho * un * ur + p * nr, rho * un * h]


def olc_yuz():
    import hrma_cfd_native as mod
    import numpy as np
    f = mod.solver.outlet_pressure_face
    kw = dict(pb=PB, ambient_T0=TA, R=R, gamma=G)
    s = {'giren': [], 'cikan': [], 'sicrama': []}
    for T in (150.0, 283.0, 900.0):
        rho = 0.9 * PB / (R * T)
        c = (G * 0.9 * PB / rho) ** 0.5
        for un in (-0.6 * c, -0.2 * c, -0.05 * c):
            for ut in (0.0, 40.0):
                nz, nr = 0.8, 0.6
                w = (rho, un * nz - ut * nr, un * nr + ut * nz, 0.9 * PB)
                d = f(w, nz=nz, nr=nr, **kw)
                r, uz, ur, p = d['state']
                ub, ta = uz * nz + ur * nr, -uz * nr + ur * nz
                T0 = p / (r * R) + 0.5 * (G - 1) / (G * R) * (uz ** 2 + ur ** 2)
                P0 = p * (T0 * r * R / p) ** (G / (G - 1))
                a_a = (G * R * TA) ** 0.5
                bogulmus = ub <= -a_a * (2 / (G + 1)) ** 0.5 * (1 - 1e-12)
                aku = p + rho * c * ub - (w[3] + rho * c * un)
                s['giren'].append([T0 / TA - 1, P0 / PB - 1, 0.0 if bogulmus else aku / PB, ta, ub])
        d = f((rho, 0.3 * c, 5.0, 0.9 * PB), **kw)
        r, uz, ur, p = d['state']
        s['cikan'].append([p / PB - 1, uz - 0.3 * c - 0.1 * 0.9 * PB / 0.9 * -1 / (rho * c), ur - 5.0,
                           d['weight'] - 1.0])
        # u_b = 0 eşiği: u_n* = (Pb − p)/(ρc). İki yandan akı farkı δ ile sıfıra iner.
        esik = 0.1 * PB / (rho * c)
        for delta in (1e-2, 1e-4, 1e-6):
            a, b = (np.array(_aki(f((rho, esik + q * delta * c, 0.0, 0.9 * PB), **kw), 1.0, 0.0))
                    for q in (1, -1))
            olcek = np.array([PB / (R * TA) * a_a, PB, PB, PB * a_a])
            s['sicrama'].append(float(np.max(np.abs(a - b) / olcek)))
    c = (G * R * 300.0) ** 0.5
    r0 = PB / (R * 300.0)
    s['pay'] = [f((r0, m * c, 0.0, PB), **kw)['weight'] for m in (0.5, 0.75, 0.9, 1.0, 1.3)]
    s['sicakliksiz'] = hata_adi(f, (r0, -10.0, 0.0, PB), pb=PB, ambient_T0=0.0, R=R, gamma=G)
    return s


@pytest.mark.parametrize('cfg', YAPILAR)
def test_giren_gaz_ortam_haznesindendir(cfg):
    s = olcum(cfg, 'test_g7_cikis', 'olc_yuz')
    for dT0, dP0, aku, ut, ub in s['giren']:
        assert ub < 0.0
        assert abs(dT0) <= 1e-12 and abs(dP0) <= 1e-12
        assert abs(aku) <= 1e-11 and abs(ut) <= 1e-10
    assert s['sicakliksiz'][0] == 'EulerNonPhysicalStateError'
    assert 'outlet_ambient_T0' in s['sicakliksiz'][1]


@pytest.mark.parametrize('cfg', YAPILAR)
def test_cikan_gazda_basinc_pb_ve_pay(cfg):
    s = olcum(cfg, 'test_g7_cikis', 'olc_yuz')
    for dp, du, dt, pay in s['cikan']:
        assert abs(dp) <= 1e-14 and abs(dt) <= 1e-12 and abs(pay) == 0.0
    p = s['pay']
    assert p[0] == p[1] == 1.0 and 0.0 < p[2] < 1.0 and p[3] == p[4] == 0.0


@pytest.mark.parametrize('cfg', YAPILAR)
def test_aki_hiz_isaret_degistirirken_surekli(cfg):
    """Yoğunluk iki dalda 6 kata kadar farklıyken akı farkı δ ile doğrusal sıfıra iner."""
    s = olcum(cfg, 'test_g7_cikis', 'olc_yuz')['sicrama']
    for k in range(0, 9, 3):
        assert s[k + 1] <= 1.2e-2 * s[k] and s[k + 2] <= 1.2e-2 * s[k + 1]
        assert s[k + 2] < 2e-5


def olc_cozucu():
    """Çözücüye bağ: düzgün ses altı akım artıksız; kip hataları adıyla."""
    import hrma_cfd_native as mod
    import numpy as np
    from hrma.cfd.grid_axisym import build_grid_from_wall
    z = np.linspace(0.0, 1.0, 13)
    g = build_grid_from_wall(z, np.full(13, 0.2), 6)
    u, T = 60.0, 300.0
    T0 = T + u * u * (G - 1) / (2 * G * R)
    P0 = PB * (T0 / T) ** (G / (G - 1))
    rho = PB / (R * T)
    U = np.zeros((12, 6, 4))
    U[...] = [rho, rho * u, 0.0, PB / (G - 1) + 0.5 * rho * u * u]
    kw = dict(gamma=G, R=R, P0=P0, T0=T0, Pb=PB)
    s = {}
    for bo in (1, 2):
        a = mod.solver.AxisymSolver(g, **kw, boundary_order=bo, outlet_flux='pressure',
                                    outlet_ambient_T0=283.0).residual(U)[0]
        b = mod.solver.AxisymSolver(g, **kw, boundary_order=bo).residual(U)[0]
        olcek = np.array([rho * u, rho * u * u + PB, PB, (PB * G / (G - 1)) * u]) / 0.05
        s[f'duzgun/{bo}'] = [float(np.max(np.abs(x) / olcek)) for x in (a, b)]
    kw.pop('Pb')
    s['pb_yok'] = hata_adi(mod.solver.AxisymSolver, g, **kw, outlet_flux='pressure')
    s['sicaklik_tek'] = hata_adi(mod.solver.AxisymSolver, g, **kw, outlet_ambient_T0=283.0)
    s['ad'] = hata_adi(mod.solver.AxisymSolver, g, **kw, outlet_flux='x')
    return s


@pytest.mark.parametrize('cfg', YAPILAR)
def test_cozucu_bagi(cfg):
    s = olcum(cfg, 'test_g7_cikis', 'olc_cozucu')
    for bo in (1, 2):
        assert max(s[f'duzgun/{bo}']) <= 1e-11
    for ad in ('pb_yok', 'sicaklik_tek', 'ad'):
        assert s[ad][0] == 'ValueError', s[ad]
