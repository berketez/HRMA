"""V308 PARÇA-KAFA — sayılar: el hesabı ve bağımsız yöntemlerle karşılaştırma.

Beklenen değerler modülün çıktısından DEĞİL, ``docs/scofield/raw/OH/V308/
parca-kafa/el_hesabi.py`` ile aynı bağıntıların burada yeniden yazılmasından ya
da farklı bir yöntemden (kaba kuvvet, sınır değer çözücüsü, kuvvet dengesi)
gelir.
"""
import copy
import math

import numpy as np
import pytest

from hrma.analysis import (part_cooling_jacket as pc, part_igniter as pg,
                           part_injector_plate as pp, part_inlets as pi_,
                           part_manifold as pm)
from tests.test_v308_parca_kafa_veri import HYBRID, LIQUID, SOLID

PI = math.pi


def liq(**degis):
    d = copy.deepcopy(LIQUID)
    for yol, v in degis.items():
        o = d
        *ata, son = yol.split('__')
        for a in ata:
            o = o[a]
        o[son] = v
    return pm.Body(d, 'liquid')


HYB = pm.Body(HYBRID, 'hybrid')
LIQ = pm.Body(LIQUID, 'liquid')
SOL = pm.Body(SOLID, 'solid')


def yakin(a, b, tol=1e-6):
    assert a == pytest.approx(b, rel=tol)


# --- K5: el hesabı ----------------------------------------------------------
def test_hybrid_dome_required_thickness():
    P, D, S = 5.052509283127987, 103.23023351893838, 215.0 / 4.0
    yakin(pm.design_head(HYB)['required_mm'], P * D / (2 * S - 0.2 * P))


def test_liquid_dome_required_thickness():
    P, D, S = 7.0, 133.0479285539574, 310.0 / 2.5
    yakin(pm.design_head(LIQ)['required_mm'], P * D / (2 * S - 0.2 * P))


def test_inlet_bores_from_ten_feet_per_second():
    a = pi_.oxidizer_ports(HYB)
    rho = 1.250251600669944 / (0.1 * 42.66784745875045 * PI / 4
                               * 0.021799162821803687 ** 2)
    yakin(a['bore_required_mm'],
          math.sqrt(4 * 1.250251600669944 / (rho * PI * 3.048)) * 1e3)
    assert a['bore_mm'] == 26.0
    b = pi_.oxidizer_ports(LIQ)
    yakin(b['bore_required_mm'],
          math.sqrt(4 * 3.265846522553104 / (1141.16 * PI * 3.048)) * 1e3)
    assert (b['count'], b['bore_mm'], b['line_bore_mm']) == (2, 35.0, 25.0)


def test_ring_flow_radii():
    den = PI - PI / 4 + 0.5
    A3 = 3.265846522553104 / (815 * 0.1 * 49.03986108728411) / 4
    A8 = 3.265846522553104 / (815 * 0.1 * 14.209835628739086) / 4
    yakin(pm.design_fuel_ring(LIQ)['r_flow_velocity_mm'],
          math.sqrt(A3 / den) * 1e3)
    yakin(pc.design_inlet_ring(LIQ)['r_flow_mm'], math.sqrt(A8 / den) * 1e3)


def test_jacket_requirement_matches_solver_and_hand():
    p, r, S = 7.722311086408683, 118.22288604862412, 426.63866673569635
    yakin(pc.jacket_required_mm(p * 1e6, r, S * 1e6), p * r / (S - p), 1e-12)
    yakin(pc.jacket_required_mm(p * 1e6, r, S * 1e6), 2.1793226530520946)


def test_jacket_sized_without_published_layers():
    """Katman yayımlanmazsa aynı bağıntı aynı standart levhayı verir."""
    b = liq()
    del b.md['structural_analysis']['chamber_structure']['wall_layers']
    b.md['motor_geometry']['structural_analysis']['chamber_structure'].pop(
        'wall_layers', None)
    k = pc.closeout(b)
    assert not k['published']
    yakin(k['required_mm'], 2.1793226530520946, 1e-6)
    assert k['thickness_mm'] == 2.5


def test_torch_port_bore():
    A = 0.005 * (6.531693045106208 + 3.265846522553104) \
        * 1738.3017951696318 / 50e5
    k = pg.torch_port(LIQ)
    yakin(k['bore_required_mm'], math.sqrt(4 * A / PI) * 1e3)
    assert k['bore_mm'] == 5.0


def test_solid_basket_dimensions():
    k = pg.design_pyrotechnic(SOL, 9.4413154538973, 250e6)
    V = 2.485525580621683e3 / 0.60
    d = (2 * V / PI) ** (1 / 3)
    yakin(k['basket_id_mm'], d)
    eta = 1 - math.sqrt(0.40 * 2 * math.sqrt(3) / PI)
    yakin(k['eta'], eta)
    p = 250 * 6894.757293168
    yakin(k['basket_wall_required_mm'],
          p * d / 2 / (k['allowable_Pa'] * eta - p))


def test_hybrid_charge_from_free_volume():
    m_gaz = 0.15 * 30e5 * 0.005050454376588291 / (
        8314.462618 / 65.411 * 1915.7)
    yakin(pg.charge(HYB)['mass_g'], m_gaz / 0.45 * 1e3)


# --- Bağımsız yöntemler -----------------------------------------------------
def test_torus_stress_from_axial_force_balance():
    """Tepe ile iç ekvator arası parça: basınç izdüşümü = zar kuvveti."""
    a, r_f, t = 90.0, 14.0, 2.0
    b = r_f + t
    kuvvet = PI * (a ** 2 - (a - b) ** 2)            # birim basınç
    yakin(pm.torus_stress_per_pa(a, r_f, t), kuvvet / (2 * PI * (a - b) * t),
          1e-12)


def test_torus_required_thickness_is_the_root():
    t = pm.torus_required_mm(20e6, 90.0, 14.0, 124e6)
    yakin(pm.torus_stress_per_pa(90.0, 14.0, t) * 20e6, 124e6, 1e-9)
    assert pm.torus_required_mm(200e6, 90.0, 14.0, 124e6) == math.inf


@pytest.mark.parametrize('beta', (0.05, 0.3, 0.7))
def test_annular_plate_against_boundary_value_solver(beta):
    from scipy.integrate import solve_bvp
    nu = 0.31

    def f(r, y):
        return np.vstack((y[1], (r * r - beta ** 2) / (2 * r)
                          - y[1] / r + y[0] / r ** 2))

    def sinir(ya, yb):
        return np.array([ya[1] + nu * ya[0] / beta, yb[0]])
    r = np.linspace(beta, 1.0, 400)
    s = solve_bvp(f, sinir, r, np.zeros((2, r.size)), tol=1e-9,
                  max_nodes=200000)
    assert s.success
    phi, d = s.sol(r)
    M = np.maximum(abs(d + nu * phi / r), abs(phi / r + nu * d))
    yakin(pp.annular_plate_coefficient(beta, nu), 6 * M.max(), 1e-3)


def test_annular_plate_limits():
    assert pp.annular_plate_coefficient(0.0, 0.3) == 0.75
    yakin(pp.annular_plate_coefficient(1e-4, 0.3), 0.75 * 1.3, 1e-4)


def kaba_kuvvet(rings, son, havsa):
    """Bütün delik çiftleri, aynı derinlik düzlemleri."""
    en = 1.0
    for k in range(pp.DEPTH_SAMPLES):
        z = son * k / (pp.DEPTH_SAMPLES - 1)
        c = havsa if k == pp.DEPTH_SAMPLES - 1 else 1.0
        P = []
        for h in rings:
            r = h['ring_r_mm'] + z * math.tan(math.radians(h['incline_deg']))
            for i in range(h['n']):
                a = math.radians(h['phase_deg']) + 2 * PI * i / h['n']
                P.append((r * math.cos(a), r * math.sin(a), h['d_mm'] * c))
        for i, (x, y, d) in enumerate(P):
            for u, v, e in P[:i]:
                en = min(en, 1 - (d + e) / 2 / math.hypot(x - u, y - v))
    return en


def test_pattern_efficiency_against_all_pairs():
    k = pp.design_plate(LIQ)
    d = k['layout']
    yakin(k['efficiency'], kaba_kuvvet(d['rings'], d['bore_axial_mm'],
                                       pp.COUNTERBORE_RATIO), 1e-9)
    assert sum(h['n'] for h in d['rings']) == 200
    # Gerçek desen eşdeğer kare adımdan zayıf: bugünkü hesap iyimser.
    assert k['efficiency'] < k['square_pitch_efficiency']


def test_plate_thickness_formula():
    k = pp.design_plate(LIQ)
    y = k['cases']['start_shutdown']
    beklenen = 133.0479285539574 / 2 * math.sqrt(
        k['coefficient'] * 7.0 * 2.5 / (310.0 * k['efficiency']))
    assert abs(y['required_mm'] - beklenen) <= 1.1e-3   # µm yuvarlaması
    y = k['cases']['operating']
    beklenen = 133.0479285539574 / 2 * math.sqrt(
        k['coefficient'] * 2.0 * 2.5 / (y['yield_strength_MPa']
                                        * k['efficiency']))
    assert abs(y['required_mm'] - beklenen) <= 1.1e-3
    assert y['yield_strength_MPa'] == pytest.approx(118.69125)


def test_context_pattern_is_used():
    """Çizim kartının deseni varsa verim ONDAN hesaplanır."""
    rec = {'id': 'L01', 'bbox_mm': {'x_mm': [0, 25], 'r_mm': [0, 66.5]},
           'geometry': {'holes': [
               {'n': 40, 'd_mm': 2.0, 'ring_r_mm': 40.0, 'phase_deg': 0.0,
                'incline_deg': 0.0, 'circuit': 'oxidizer'}]}}
    k = pp.design_plate(pm.Body(LIQUID, 'liquid', {'parts': [rec]}))
    assert k['pattern_source'] == 'context'
    yakin(k['efficiency'], 1 - 2.0 / (2 * 40.0 * math.sin(PI / 40)), 1e-9)


def test_dome_wall_is_never_thinner_than_calculated():
    R, t = 66.5, 6.0
    p, _e, egri = pm.dome_profile(R, t, 0.0, 0.0)
    ic = np.array(egri[0]['points'])
    dis = np.array(egri[2]['points'])
    sik = np.array([(-R / 2 * math.sin(f), R * math.cos(f))
                    for f in np.linspace(0, PI / 2, 20001)])
    en = [np.hypot(*(sik - q).T).min() for q in dis]
    assert min(en) == pytest.approx(t, abs=1e-5)
    assert max(en) == pytest.approx(t, abs=1e-5)
    assert ic[:, 1].max() == pytest.approx(R)


def test_dome_volume_closed_form():
    R = 66.5
    x = np.linspace(0, R / 2, 200001)
    r2 = R ** 2 * (1 - (2 * x / R) ** 2)
    V = float(np.sum((r2[1:] + r2[:-1]) / 2 * np.diff(x))) * PI
    yakin(pm.dome_free_volume_mm3(R, 0.0), V, 1e-6)


def test_opening_ledger_hand_numbers():
    d = pm.opening_ledger(7e6, 124e6, 35.0, 5.0, 3.4, 5.0)
    trn = 7 * 17.5 / (124 - 4.2)
    yakin(d['required_mm2'], 35 * 3.4, 1e-12)
    yakin(d['nozzle_mm2'], 5 * (5 - trn) * 5, 1e-12)
    yakin(d['shell_mm2'], (5 - 3.4) * 35.0, 1e-12)
    assert d['ok']


def test_ring_section_area_equals_required_area():
    """Çizilen C kesitinin iç alanı hız hesabının alanıdır (düz yüzeyde)."""
    h = pm.ring_profile([(-500.0, 80.0), (500.0, 80.0)], 0.0, 12.0, 2.0,
                        samples=4000)
    et = h['tags']                                  # kenar i: (i, i + 1)
    ic = [q for i, q in enumerate(h['profile']) if et[i] or et[i - 1]]
    alan = 0.0
    for (xa, ra), (xb, rb) in zip(ic, ic[1:] + ic[:1]):
        alan += (xa * rb - xb * ra) / 2
    yakin(abs(alan), pm.segment_area_factor() * 144.0, 1e-4)


def test_normal_offset_distance():
    c = pc.gas_contour(LIQ)
    d = pc.normal_offset(c, 5.5)
    ic = np.array([(x, np.interp(x, *zip(*c)))
                   for x in np.linspace(c[0][0], c[-1][0], 60001)])
    en = [np.hypot(*(ic - q).T).min() for q in d[2:-2]]
    assert min(en) > 5.5 * 0.995 and max(en) < 5.5 * 1.005


# --- Davranış ---------------------------------------------------------------
def test_ram_governs_a_pressure_fed_head():
    """SP-125 Denk. 4-45: yüksek tank basıncında koç boyutu yönetir."""
    n = pm.design_head(LIQ)
    y = pm.design_head(liq(feed_system__tank_pressure_bar=80.0))
    assert n['governing'] == 'steady' and y['governing'] == 'start_ram'
    assert y['thickness_mm'] > n['thickness_mm']
    s = y['verdict']['load_cases']['start_ram']
    assert s['pressure_bar'] == pytest.approx(320.0)
    assert s['yield_safety_factor'] >= 1.0


def test_dome_gets_a_skirt_when_flow_is_too_fast():
    b = liq()
    b.md['motor_geometry']['chamber_diameter'] = 0.133
    k = pm.design_head(b)
    assert k['skirt_mm'] == 0.0
    assert k['spread_velocity_m_s'] <= pm.DOME_VELOCITY_LIMIT_M_S
    c = b.md['injection_system']['injector_design_detail']['ox_circuit']
    c['mdot_kg_s'] *= 1.7
    c['manifold']['d_mm'] *= math.sqrt(1.7)
    y = pm.design_head(b)
    assert y['spread_velocity_m_s'] <= pm.DOME_VELOCITY_LIMIT_M_S * (1 + 1e-9)


def test_thermal_mismatch_hand_number():
    """Astar akıyor: kabuktaki gerilme = astar akması x et oranı."""
    th = pc.design_jacket(LIQ)['thermal']
    assert th['liner_yields']
    dolu = 1 - 47 * 3.0 / (2 * PI * 118.22288604862412)
    yakin(th['closeout_Pa'], 263.7609867999877e6 * (1 + 2 * dolu) / 2.5, 1e-6)


def test_user_plate_is_verified_not_replaced():
    k = pp.design_plate(HYB)
    assert k['user'] and k['thickness_mm'] == 3.0
    assert not k['ok']
    assert k['cases']['start_shutdown']['required_mm'] > 12.0


def test_wall_offset_constants_are_the_single_definitions():
    from hrma.engines.injector_design import DEFAULT_ORIFICE_L_OVER_D
    assert pp.ORIFICE_MIN_L_OVER_D == DEFAULT_ORIFICE_L_OVER_D


def test_inlet_taper_stays_below_fifteen_degrees():
    """SP-8089 s. 48/88: toplam koniklik ≤ 15 derece (sayfa görüntüsü)."""
    p, _e, _b = pi_.stub_profile(-20.0, -40.0, 35.0, 47.0, 25.0)
    (xa, ra), (xb, rb) = p[1], p[2]
    aci = 2 * math.degrees(math.atan((ra - rb) / (xa - xb)))
    assert aci == pytest.approx(15.0)
