"""V35 BESLEME — hat modalı (line_modal).

Ölçütler: ``docs/scofield/raw/OH/V35/besleme/olcutler.md`` (M-1 .. M-8).
"""

import math

import numpy as np
import pytest
from scipy.optimize import brentq

from hrma.analysis import line_modal as lm
from hrma.analysis.feed_route import loop_route, route_from_corners
from hrma.analysis.pipe_stress import pipe_section
from hrma.data.materials_db import get_material

D_I, T_W, BOY = 0.05, 0.003, 2.0
MAT = get_material('ss_304')
E, RHO = MAT['elastic_modulus'], MAT['density']


def _duz(uclar, boy=BOY):
    r = route_from_corners([[0, 0, 0], [boy, 0, 0]], 0.1)
    r['support_points'] = uclar
    return r


def _kesit():
    # Testin kendi kesit hesabı.
    d_o = D_I + 2 * T_W
    return (math.pi / 4 * (d_o ** 2 - D_I ** 2),
            math.pi / 64 * (d_o ** 4 - D_I ** 4), math.pi / 4 * D_I ** 2)


def _beta(tur, n):
    """βL kökleri karakteristik denklemden (Blevins tablosunun kaynağı)."""
    if tur == 'pp':
        return n * math.pi
    if tur == 'cc':
        g, m = (lambda b: math.cos(b) - 1 / math.cosh(b)), (n + 0.5)
    else:
        g, m = (lambda b: math.cos(b) + 1 / math.cosh(b)), (n - 0.5)
    return brentq(g, (m - 0.4) * math.pi, (m + 0.4) * math.pi)


def _egilme(sonuc):
    """Eğilme modları çiftler hâlinde gelir; her çiftten biri."""
    f = [m['frequency_hz'] for m in sonuc['modes']]
    return f[::2]


@pytest.mark.parametrize('tur, uclar', [
    ('cc', [{'s_m': 0.0, 'kind': 'fixed'}, {'s_m': BOY, 'kind': 'fixed'}]),
    ('cf', [{'s_m': 0.0, 'kind': 'fixed'}]),
])
def test_m1_closed_form_beam_frequencies(tur, uclar):
    r = lm.analyze_line_modal(
        route=_duz(uclar), inner_diameter_m=D_I, wall_thickness_m=T_W,
        material='ss_304', fluid_density_kg_m3=0.0, elements_per_line=20)
    a, i, _ = _kesit()
    f = _egilme(r)
    for n, pay in ((1, 0.01), (2, 0.02), (3, 0.03)):
        b = _beta(tur, n)
        assert f[n - 1] == pytest.approx(
            b ** 2 / (2 * math.pi * BOY ** 2) * math.sqrt(E * i / (RHO * a)),
            rel=pay)


def test_m1_known_first_roots():
    # Blevins'in tabloladığı λ1² değerleri (B1 tasarımı §3): 22,37 / 9,87.
    assert _beta('cc', 1) ** 2 == pytest.approx(22.37, abs=0.005)
    assert _beta('pp', 1) ** 2 == pytest.approx(9.87, abs=0.005)


def test_m1_pinned_beam():
    # İki mafsal burulmayı serbest bırakır; burulma çekirdekle ayrılır.
    n_el = 20
    x = np.column_stack([np.linspace(0, BOY, n_el + 1),
                         np.zeros((n_el + 1, 2))])
    k, m = lm.assemble_frame(
        x, e_modulus=E, g_modulus=E / 2.58, density=RHO,
        section=pipe_section(D_I, T_W), fluid_density=0.0,
        bend_factors=[1.0] * n_el)
    tut = [0, 1, 2, 3] + [6 * n_el + j for j in (0, 1, 2)]
    f, _, _ = lm.natural_modes(k, m, tut, 6)
    a, i, _ = _kesit()
    for n, pay in ((1, 0.01), (2, 0.02), (3, 0.03)):
        assert f[2 * n - 2] == pytest.approx(
            (n * math.pi) ** 2 / (2 * math.pi * BOY ** 2)
            * math.sqrt(E * i / (RHO * a)), rel=pay)


def test_m2_contained_fluid_lowers_bending_by_the_mass_ratio():
    uc = [{'s_m': 0.0, 'kind': 'fixed'}, {'s_m': BOY, 'kind': 'fixed'}]
    ortak = dict(route=_duz(uc), inner_diameter_m=D_I, wall_thickness_m=T_W,
                 material='ss_304')
    bos = _egilme(lm.analyze_line_modal(**ortak, fluid_density_kg_m3=0.0))
    dolu = _egilme(lm.analyze_line_modal(**ortak,
                                         fluid_density_kg_m3=1141.0))
    a, _, a_i = _kesit()
    oran = math.sqrt(RHO * a / (RHO * a + 1141.0 * a_i))
    assert np.allclose(np.array(dolu) / np.array(bos), oran, rtol=1e-9)


def test_m3_midspan_mass_is_bracketed():
    uc = [{'s_m': 0.0, 'kind': 'fixed'}, {'s_m': BOY, 'kind': 'fixed'}]
    kutle = 12.0
    r = lm.analyze_line_modal(
        route=_duz(uc), inner_diameter_m=D_I, wall_thickness_m=T_W,
        material='ss_304', fluid_density_kg_m3=0.0,
        point_masses=[{'s_m': BOY / 2, 'mass_kg': kutle, 'name': 'valve'}])
    a, i, _ = _kesit()
    # Dunkerley (alt): 1/f² = 1/f_boru² + 1/f_kütle², k = 192EI/L³.
    f_b = _beta('cc', 1) ** 2 / (2 * math.pi * BOY ** 2) * math.sqrt(
        E * i / (RHO * a))
    k = 192 * E * i / BOY ** 3
    f_m = math.sqrt(k / kutle) / (2 * math.pi)
    alt = 1 / math.sqrt(1 / f_b ** 2 + 1 / f_m ** 2)
    # Rayleigh (üst): statik nokta yük eğrisi, etkin boru kütlesi 13/35.
    ust = math.sqrt(k / (kutle + 13 / 35 * RHO * a * BOY)) / (2 * math.pi)
    f = r['modes'][0]['frequency_hz']
    assert alt <= f <= ust
    assert ust / alt < 1.05


def _dirsekli():
    return loop_route(start_m=[-0.4, 0.2, 0.0], end_m=[0.0, 0.05, 0.1],
                      outer_diameter_m=0.056, target_length_m=2.5)


def test_m4_second_solution_path_for_a_bent_line():
    r = _dirsekli()
    s = lm.analyze_line_modal(
        route=r, inner_diameter_m=D_I, wall_thickness_m=T_W,
        material='ss_304', fluid_density_kg_m3=1141.0)
    # İkinci yol: aynı ağ, simetrik çözücü yerine genel özdeğer çözümü.
    k_el = [s['bend_flexibility_factor'] if t == 'bend' else 1.0
            for t in lm.discretize_route(
                r, max_element_m=2.5 / lm.DEFAULT_ELEMENTS_PER_LINE,
                bend_elements=lm.DEFAULT_BEND_ELEMENTS)['element_kind']]
    k, m = lm.assemble_frame(
        np.array(s['nodes_m']), e_modulus=E,
        g_modulus=E / (2 * (1 + MAT['poisson_ratio'])), density=RHO,
        section=pipe_section(D_I, T_W), fluid_density=1141.0,
        bend_factors=k_el)
    n = len(k)
    ic = np.arange(6, n - 6)
    w2 = np.sort(np.linalg.eig(np.linalg.solve(
        m[np.ix_(ic, ic)], k[np.ix_(ic, ic)]))[0].real)[:6]
    f = [q['frequency_hz'] for q in s['modes']]
    assert np.allclose(np.sqrt(w2) / (2 * math.pi), f, rtol=1e-6)


def test_m5_axial_and_torsional_bar_modes():
    boy, e_a, g_j, m, ip = 1.3, 7.1e7, 3.3e4, 2.9, 0.004
    n_el = 40
    k = np.zeros((6 * (n_el + 1),) * 2)
    mm = np.zeros_like(k)
    for j in range(n_el):
        ke, me = lm.beam_matrices(boy / n_el, e_a=e_a, g_j=g_j, e_i=1.0,
                                  mass_per_length=m,
                                  polar_inertia_per_length=ip)
        ix = slice(6 * j, 6 * j + 12)
        k[ix, ix] += ke
        mm[ix, ix] += me
    for dof, hiz in ((0, math.sqrt(e_a / m)), (3, math.sqrt(g_j / ip))):
        tut = [q for q in range(len(k)) if q % 6 != dof] + [
            dof, 6 * n_el + dof]
        f, _, _ = lm.natural_modes(k, mm, tut, 3)
        assert np.allclose(f, [n * hiz / (2 * boy) for n in (1, 2, 3)],
                           rtol=0.01)


def test_m6_frequencies_do_not_depend_on_orientation():
    r = _dirsekli()
    q, _ = np.linalg.qr(np.random.default_rng(7).normal(size=(3, 3)))
    if np.linalg.det(q) < 0:
        q[:, 0] *= -1
    donuk = route_from_corners([q @ np.array(c) for c in r['corners_m']],
                               r['bend_radius_m'])
    donuk['support_points'] = r['support_points']
    ortak = dict(inner_diameter_m=D_I, wall_thickness_m=T_W,
                 material='ss_304', fluid_density_kg_m3=1141.0)
    a = lm.analyze_line_modal(route=r, **ortak)
    b = lm.analyze_line_modal(route=donuk, **ortak)
    assert np.allclose([m['frequency_hz'] for m in a['modes']],
                       [m['frequency_hz'] for m in b['modes']], rtol=1e-7)


@pytest.mark.parametrize('h', [0.3, 0.5, 0.75, 1.0])
def test_m7_bend_flexibility_against_von_karman(h):
    # von Kármán birinci yaklaşımı: k = (12h² + 10)/(12h² + 1).
    d, t = 0.1, 0.004
    r_b = h * ((d + t) / 2) ** 2 / t
    k = lm.bend_flexibility_factor(t, r_b, d)
    assert k == pytest.approx((12 * h * h + 10) / (12 * h * h + 1), rel=0.15)


def test_bend_flexibility_never_stiffens():
    assert lm.bend_flexibility_factor(0.01, 0.5, 0.05) == 1.0


def test_m8_rocking_mode():
    r = lm.rocking_frequency_hz(
        actuator_stiffness_N_m=2e7, actuator_arm_m=0.4,
        pivot_inertia_kg_m2=30.0, duct_torsional_stiffness_N_m_rad=5e4,
        actuators_per_axis=2)
    assert r['rocking_mode_hz'] == pytest.approx(
        math.sqrt((2 * 2e7 * 0.16 + 5e4) / 30.0) / (2 * math.pi), rel=1e-12)
    eksik = lm.rocking_frequency_hz(actuator_arm_m=0.4)
    assert eksik['missing_inputs'] == ['actuator_stiffness_N_m',
                                       'pivot_inertia_kg_m2']


# --- ağ, kütle, destek, uyarma --------------------------------------------
def _hat(**ek):
    girdi = dict(route=_dirsekli(), inner_diameter_m=D_I,
                 wall_thickness_m=T_W, material='ss_304',
                 fluid_density_kg_m3=1141.0)
    girdi.update(ek)
    return lm.analyze_line_modal(**girdi)


def test_mesh_is_converged():
    kaba = [m['frequency_hz'] for m in _hat()['modes']]
    ince = [m['frequency_hz'] for m in _hat(elements_per_line=180,
                                            bend_elements=24)['modes']]
    assert np.allclose(kaba, ince, rtol=0.01)


def test_more_support_raises_and_more_mass_lowers():
    f0 = _hat()['modes'][0]['frequency_hz']
    boy = _dirsekli()['length_m']
    uc = [{'s_m': 0.0, 'kind': 'fixed'}, {'s_m': boy, 'kind': 'fixed'}]
    orta = uc + [{'s_m': boy / 2, 'kind': 'pinned'}]
    assert _hat(supports=orta)['modes'][0]['frequency_hz'] > f0
    agir = _hat(point_masses=[{'s_m': 0.3 * boy, 'mass_kg': 8.0}])
    assert agir['modes'][0]['frequency_hz'] < f0
    assert not agir['warnings'] and _hat()['warnings']


def test_mode_shape_is_normalised_and_respects_supports():
    r = _hat()
    for m in r['modes']:
        u = np.linalg.norm(np.array(m['shape']), axis=1)
        assert u.max() == pytest.approx(1.0)
        assert u[0] == u[-1] == 0.0
        assert sum(m['displacement_share_xyz']) == pytest.approx(1.0)


def test_excitation_ratio_without_an_invented_verdict():
    f = _hat()['modes'][2]['frequency_hz']
    r = _hat(excitations_hz={'pump': 1.1 * f, 'blade': None})[
        'excitation_check']
    pompa, kanat = r['rows']
    assert pompa['status'] == 'ratio_only'
    assert pompa['separation'] <= abs(1 / 1.1 - 1) + 1e-12
    assert kanat['status'] == 'not_evaluated'
    h = _hat(excitations_hz={'pump': f}, required_separation=0.2)
    assert h['excitation_check']['rows'][0]['status'] == 'too_close'
    assert _hat()['excitation_check']['status'] == 'not_evaluated'


def test_neglected_flow_and_pressure_effects_are_sized():
    r = _hat(flow_velocity_m_s=6.0, pressure_bar=130.0)['neglected_effects']
    _, i, a_i = _kesit()
    boy = r['longest_straight_leg_m']
    v_cr = 2 * math.pi / boy * math.sqrt(E * i / (1141.0 * a_i))
    assert r['flow_velocity_to_divergence'] == pytest.approx(6.0 / v_cr)
    assert r['pressure_thrust_to_buckling_load'] == pytest.approx(
        130e5 * a_i * boy ** 2 / (4 * math.pi ** 2 * E * i))


def test_refusals_are_named():
    r = lm.analyze_line_modal(route=_dirsekli())
    assert r['missing_inputs'] == ['inner_diameter_m', 'wall_thickness_m',
                                   'material', 'fluid_density_kg_m3']
    bozuk = loop_route(start_m=[0, 1, 0], end_m=[0.01, 1, 0],
                       outer_diameter_m=0.1, target_length_m=2.5)
    assert _hat(route=bozuk)['missing_inputs'] == ['route']
    assert _hat(supports=[{'s_m': 0.0, 'kind': 'pinned'}])[
        'missing_inputs'] == ['supports']
    # Düz hatta iki mafsal burulmayı serbest bırakır: mekanizma.
    iki = _hat(route=_duz([{'s_m': 0.0, 'kind': 'pinned'},
                           {'s_m': BOY, 'kind': 'pinned'}]))
    assert iki['status'] == 'not_computed' and 'mechanism' in iki['reason']
    with pytest.raises(ValueError, match='support kind'):
        _hat(supports=[{'s_m': 0.0, 'kind': 'hanger'}])
