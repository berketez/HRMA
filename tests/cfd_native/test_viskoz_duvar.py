# -*- coding: utf-8 -*-
"""V31 VİSKOZ — duvar mesafesi, y⁺, kurtarma sıcaklığı, h_g, sürtünme kaybı.

ÖLÇÜTLER: kapalı geometri (düz, 45°, koni, daire yayı sehimi), kâhin
(wall_distance.py, wall_output.py, steady.py'nin y⁺ ifadesi) ve Poiseuille'ün
kapalı sürtünme kuvveti.
"""

from __future__ import annotations

import pytest

from tests.cfd_native.test_viskoz_ortak import (CP, GAMMA, KAHIN_TOL, RGAZ,
                                                YAPILAR, _c, bagil,
                                                duvar_sicakligi, islemci,
                                                izgaralar, olcum,
                                                puruzsuz_durum, soa, tasinim)

GEOMETRI_TOL = 1.0e-13


def olc_mesafe_analitik():
    import numpy as np
    import hrma_cfd_native as nat
    r = np.random.default_rng(3)
    z, y = r.uniform(0.2, 0.8, 200), r.uniform(0.0, 0.9, 200)
    f = nat.point_polyline_distance
    c = {}
    duz = f(z, y, np.array([0.0, 1.0]), np.array([1.0, 1.0]))
    c['duz'] = float(np.max(np.abs(duz - (1.0 - y)) / (1.0 - y)))
    # 45° duvar r = 1 + z: d = (1 + z − r)/√2 (izdüşüm parça içinde kalır)
    e = f(z, y, np.array([-5.0, 5.0]), np.array([-4.0, 6.0]))
    t = (1.0 + z - y) / np.sqrt(2.0)
    c['egik'] = float(np.max(np.abs(e - t) / t))
    # Köşe: L biçimli duvar, dış bölgedeki noktanın en yakını köşedir.
    k = f(np.array([2.0]), np.array([2.0]), np.array([0.0, 1.0, 1.0]),
          np.array([1.0, 1.0, 0.0]))
    c['kose'] = abs(float(k[0]) - np.sqrt(2.0))
    # Uzun parça: düğüm mesafesi yanlıştır (kısayolun ters kanıtı)
    u = f(np.array([0.5]), np.array([0.9]), np.array([0.0, 1.0]),
          np.array([1.0, 1.0]))
    c['uzun_parca'] = abs(float(u[0]) - 0.1)
    # Daire yayı (iç nokta merkezde değil): poliçizgi en çok sehim kadar sapar
    n, Rc = 2001, 1.0
    a = np.linspace(-0.5, 0.5, n)
    yay = f(0.3 * np.sin(a), 0.3 * np.cos(a), np.sin(a), np.cos(a))
    sehim = Rc * (1.0 - np.cos(0.5 / (n - 1)))
    c['yay_sapma_sehim_orani'] = float(np.max(np.abs(yay - 0.7))) / sehim
    c['yinelenen_dugum'] = None
    try:
        f(z, y, np.array([0.0, 0.0, 1.0]), np.array([1.0, 1.0, 1.0]))
    except ValueError as h:
        c['yinelenen_dugum'] = str(h)
    return c


def olc_mesafe_kahin():
    import numpy as np
    from hrma.cfd.wall_distance import wall_distance_field
    from tests.cfd.conftest import (LULE_L_CONV, LULE_L_DIV,
                                    lule_duvar_yaricapi)
    c = {}
    for ad, g in izgaralar().items():
        c[ad] = bagil(islemci(g).wall_distance(_c(g.Z), _c(g.R)),
                      wall_distance_field(g))
    zz = np.linspace(0.0, LULE_L_CONV + LULE_L_DIV, 2001)
    pol = (zz, _c(lule_duvar_yaricapi(zz)))
    g = izgaralar()['kumeli']
    c['gercek_kontur'] = bagil(islemci(g).wall_distance_to(*pol),
                               wall_distance_field(g, pol))
    # Koni: duvar düz, d = (r_duvar(z) − r)·cos α (izdüşüm duvar içindeyse)
    g = izgaralar()['koni']
    d = islemci(g).wall_distance(_c(g.Z), _c(g.R))
    egim = 0.06
    tam = (0.005 * (1.0 + 12.0 * g.z_centers) - g.r_centers) \
        / np.sqrt(1.0 + egim ** 2)
    ic = slice(1, -1)
    c['koni_analitik'] = float(np.max(np.abs(d / tam - 1.0)[ic]))
    return c


def _sonuc(g, d, U, T_wall_kip='isothermal'):
    """steady çıktısının wall_output'un okuduğu alt kümesi (test düzeneği)."""
    import numpy as np
    from hrma.cfd.euler_core import cons_to_prim_axisym
    w = cons_to_prim_axisym(U, GAMMA)
    T = w[..., 3] / (w[..., 0] * RGAZ)
    a = np.sqrt(GAMMA * RGAZ * T)
    wg = islemci(g).wall_geometry()
    return {
        'viscous': {
            'thermal_mode': T_wall_kip, 'turbulence': None,
            'wall_z_m': wg['z_m'], 'wall_area_m2': wg['area_m2'],
            'wall_heat_flux_W_m2': d['q_wall_W_m2'],
            'wall_temperature_K': d['T_wall_K'],
            'wall_shear_Pa': d['tau_wall_Pa'],
            'axial_friction_force_on_fluid_N':
                d['axial_friction_force_on_fluid_N'],
            'declaration': {'transport': {'prandtl': 0.72}}},
        'inputs': {'gamma': GAMMA, 'P0_Pa': 3.0e6, 'T0_K': 3000.0},
        'fields': {'rho_kg_m3': w[..., 0], 'u_z_m_s': w[..., 1],
                   'u_r_m_s': w[..., 2], 'pressure_Pa': w[..., 3],
                   'temperature_K': T,
                   'mach': np.hypot(w[..., 1], w[..., 2]) / a}}


def olc_duvar_cikti_kahin():
    import numpy as np
    import hrma_cfd_native as nat
    from hrma.cfd.euler_core import cons_to_prim_axisym, precompute_geometry
    from hrma.cfd.gradients import precompute_gradient_geometry
    from hrma.cfd.wall_output import (friction_thrust_loss,
                                      thermal_axial_profile)
    from hrma.flow.boundary_layer import recovery_factor, recovery_temperature
    c = {}
    for ad in ('koni', 'lule', 'kumeli'):
        g = izgaralar()[ad]
        op, (_, tr) = islemci(g), tasinim()
        U = puruzsuz_durum(g, tohum=9, gurultu=0.0)
        _, d = op.residual(soa(U), tr, R=RGAZ, wall_thermal='isothermal',
                           T_wall=duvar_sicakligi(g) - 1.0)
        s = _sonuc(g, d, U)
        w = cons_to_prim_axisym(U, GAMMA)
        ref = friction_thrust_loss(s, g)
        yer = op.friction_thrust_loss(d['tau_wall_Pa'], d['traction_z_Pa'],
                                      soa(w[-1]))
        for a in ('friction_force_N', 'friction_force_tangential_N',
                  'momentum_thrust_N', 'exit_pressure_force_N',
                  'exit_mass_flow_kg_s', 'friction_loss_fraction'):
            c[f'{ad}/{a}'] = abs(yer[a] / ref[a] - 1.0)
        # y⁺: steady.py _viscous_output_block ifadesi
        b = precompute_gradient_geometry(g)['b_j_hi']
        n = precompute_geometry(g)['wall_n_hat']
        y = np.abs(b[:, 0] * n[:, 0] + b[:, 1] * n[:, 1])
        rho_w = w[:, -1, 3] / (RGAZ * d['T_wall_K'])
        ut = np.sqrt(np.abs(d['tau_wall_Pa']) / rho_w)
        c[f'{ad}/y_plus'] = bagil(
            op.y_plus(_c(w[:, -1, 3]), d['T_wall_K'], d['tau_wall_Pa'],
                      d['mu_wall_Pa_s'], R=RGAZ),
            rho_w * ut * y / d['mu_wall_Pa_s'])
        prof = thermal_axial_profile(s)
        T_e, M_e = np.array(prof['T_edge_K']), np.array(prof['mach_edge'])
        rf = nat.recovery_factor(0.72, False)
        T_aw = np.array([nat.recovery_temperature(t, m, GAMMA, rf)
                         for t, m in zip(T_e, M_e)])
        c[f'{ad}/T_aw'] = bagil(T_aw, prof['T_recovery'])
        c[f'{ad}/h_g'] = bagil(
            nat.heat_transfer_coefficient(d['q_wall_W_m2'], T_aw,
                                          d['T_wall_K']), prof['h_g'])
    c['r_turb'] = abs(nat.recovery_factor(0.72, True)
                      / recovery_factor(0.72, True) - 1.0)
    c['T_aw_tek'] = abs(nat.recovery_temperature(900.0, 2.5, 1.2, 0.9)
                        / recovery_temperature(900.0, 2.5, 1.2, 0.9) - 1.0)
    return c


def olc_poiseuille_kuvveti():
    """Boru: F = 2πRL·τ_w; τ_w = (2μU/R)(1 − 1/(4nj)) (ayrık kapalı form)."""
    import numpy as np
    from hrma.cfd.euler_core import prim_to_cons_axisym
    from hrma.cfd.grid_axisym import build_grid_from_wall
    nj, Rw, L, U, mu = 10, 0.005, 0.04, 30.0, 1.0e-3
    g = build_grid_from_wall(np.linspace(0, L, 9), np.full(9, Rw), nj)
    tr = tasinim(ussu=0.0, mu_ref=mu, T_ref=300.0, prandtl=0.7)[1]
    p = np.full((8, nj), 1.0e5)
    V = prim_to_cons_axisym(p / (RGAZ * 300.0),
                            U * (1.0 - (g.r_centers / Rw) ** 2),
                            np.zeros_like(p), p, GAMMA)
    op = islemci(g)
    _, d = op.residual(soa(V), tr, R=RGAZ, wall_thermal='adiabatic')
    from hrma.cfd.euler_core import cons_to_prim_axisym
    f = op.friction_thrust_loss(d['tau_wall_Pa'], d['traction_z_Pa'],
                                soa(cons_to_prim_axisym(V, GAMMA)[-1]))
    tam = 2 * np.pi * Rw * L * (2 * mu * U / Rw) * (1.0 - 0.25 / nj)
    # y⁺ = ρ u_τ (h/2)/μ, u_τ = √(τ_w/ρ); T_w = T = 300 K, p sabit
    rho = 1.0e5 / (RGAZ * 300.0)
    yp = rho * np.sqrt((2 * mu * U / Rw) * (1.0 - 0.25 / nj) / rho) \
        * (0.5 * Rw / nj) / mu
    y = op.y_plus(np.full(8, 1.0e5), d['T_wall_K'], d['tau_wall_Pa'],
                  d['mu_wall_Pa_s'], R=RGAZ)
    return {'y_plus': float(np.max(np.abs(y / yp - 1.0))),
            'traction': abs(f['friction_force_N'] / tam - 1.0),
            'teget': abs(f['friction_force_tangential_N'] / tam - 1.0)}


def olc_h_g_kapilari():
    import numpy as np
    import hrma_cfd_native as nat
    c = {}
    for ad, q, Taw, Tw in (('T_aw_kucuk', 1.0, 500.0, 600.0),
                           ('adyabatik', 0.0, 500.0, 400.0),
                           ('ters_aki', -1.0, 500.0, 400.0)):
        try:
            nat.heat_transfer_coefficient(np.array([q]), np.array([Taw]),
                                          np.array([Tw]))
            c[ad] = None
        except ValueError as e:
            c[ad] = str(e)
    return c


@pytest.mark.parametrize('cfg', YAPILAR)
def test_mesafe_kapali_geometri(cfg):
    s = olcum(cfg, __name__, 'olc_mesafe_analitik')
    for ad in ('duz', 'egik', 'kose', 'uzun_parca'):
        assert s[ad] < GEOMETRI_TOL, s
    # Poliçizgi yayın kirişleridir: sapma sehimi aşamaz.
    assert s['yay_sapma_sehim_orani'] < 1.0 + 1e-6, s
    assert 'sıfır uzunluklu' in s['yinelenen_dugum'], s


@pytest.mark.parametrize('cfg', YAPILAR)
def test_mesafe_kahinle_ayni(cfg):
    s = olcum(cfg, __name__, 'olc_mesafe_kahin')
    assert s.pop('koni_analitik') < 1e-12
    assert max(s.values()) <= KAHIN_TOL, s


@pytest.mark.parametrize('cfg', YAPILAR)
def test_duvar_ciktilari_kahinle_ayni(cfg):
    s = olcum(cfg, __name__, 'olc_duvar_cikti_kahin')
    assert max(s.values()) <= KAHIN_TOL, s


@pytest.mark.parametrize('cfg', YAPILAR)
def test_surtunme_kuvveti_poiseuille(cfg):
    s = olcum(cfg, __name__, 'olc_poiseuille_kuvveti')
    assert max(s.values()) < 1e-11, s


@pytest.mark.parametrize('cfg', YAPILAR)
def test_h_g_tanimsiz_yerde_yayimlanmaz(cfg):
    s = olcum(cfg, __name__, 'olc_h_g_kapilari')
    assert 'T_aw ≤ T_w' in s['T_aw_kucuk'], s
    assert 'h_g ≤ 0' in s['adyabatik'] and 'h_g ≤ 0' in s['ters_aki'], s
