# -*- coding: utf-8 -*-
"""Gövde borusu ve kanat dayanımı: kapalı form ve yayımlanmış sayılar.

Beklenen değerler bugünkü çıktı değildir: halka kesit formülleri, kaba kuvvet
taraması, NASA/SP-8007-2020/REV 2 Eş. 7–46, Beal (SUDAER 161, 1963) ve NACA
TN 4197 (1958) s. 6–7'nin sayısal örnekleri.
"""
import json
import math

import numpy as np
import pytest

from hrma.analysis import airframe_strength as af
from hrma.data import materials_db

PSI = 6894.757293168
AL = materials_db.get_material('aluminum_6061')
E, NU, FY = (AL['elastic_modulus'], AL['poisson_ratio'],
             AL['yield_strength'])


def _loads(L=3.0, N0=8000.0, M0=450.0, fin_N=600.0, n=121, tension=False):
    x = np.linspace(0.0, L, n)
    M = M0 * np.sin(math.pi * x / L) ** 2
    V = M0 * math.pi / L * np.sin(2.0 * math.pi * x / L)
    N = -N0 * x / L * (-1.0 if tension else 1.0)
    k = 'max_q_alpha'
    return {'status': 'ok', 'x_m': x.tolist(),
            'cases': [{'id': k, 'aero': [{'part': 'fins', 'force_N': fin_N,
                                          'x_m': 0.97 * L}]}],
            'axial_N': {k: N.tolist()}, 'shear_N': {k: V.tolist()},
            'moment_Nm': {k: M.tolist()}}


GEO = {'body_diameter_m': 0.15, 'body_length_m': 3.0, 'nose_length_m': 0.5,
       'engine_x0_m': 2.0, 'engine_od_m': 0.14,
       'entered_airframe_mass_kg': 20.0,
       'fins': {'count': 4, 'root_chord_m': 0.25, 'tip_chord_m': 0.12,
                'span_m': 0.15, 'sweep_m': 0.1, 'position_m': 2.75}}
MACH = [0.0, 0.4, 0.79, 0.85, 1.5, 2.2, 1.0, 0.2]
ALT = [0.0, 80.0, 300.0, 400.0, 1500.0, 4000.0, 9000.0, 11000.0]


def _opt(wall=None, sf=None, fin=None, mach=MACH, alt=ALT, **govde):
    return {'airframe': dict({'wall_thickness_mm': wall,
                              'design_safety_factor': sf}, **govde),
            'fins': {'thickness_mm': fin}, 'mach': mach, 'altitude_m': alt}


# --- kesit ------------------------------------------------------------------

@pytest.mark.parametrize('D,t', [(0.15, 0.001), (0.15, 0.02), (0.5, 0.0004)])
def test_tube_section_closed_form(D, t):
    k = af.tube_section(D, t)
    ro, ri = D / 2, D / 2 - t
    assert k['area'] == pytest.approx(math.pi * (ro**2 - ri**2), rel=1e-12)
    # atalet momenti ve statik moment bağımsız sayısal integralle
    th, wt = np.polynomial.legendre.leggauss(40)
    r = 0.5 * (ro - ri) * th + 0.5 * (ro + ri)
    w = 0.5 * (ro - ri) * wt
    inertia = float(np.sum(w * r**3)) * math.pi
    q = float(np.sum(w * r**2)) * 2.0
    assert k['inertia'] == pytest.approx(inertia, rel=1e-12)
    assert k['shear_per_force'] == pytest.approx(q / (inertia * 2 * t),
                                                 rel=1e-10)


def test_thin_ring_shear_is_twice_average():
    k = af.tube_section(1.0, 1e-4)
    assert k['shear_per_force'] * k['area'] == pytest.approx(2.0, rel=1e-3)


def test_von_mises_matches_brute_force_around_ring():
    rng = np.random.default_rng(7)
    c = np.cos(np.linspace(0.0, math.pi / 2, 20001))
    for a, b, t in rng.uniform(0, 100, (60, 3)):
        kaba = np.sqrt(np.max((a + b * c)**2 + 3 * t**2 * (1 - c**2)))
        assert float(af.max_von_mises(-a, b, t)) == pytest.approx(
            kaba, rel=1e-6)


# --- NASA/SP-8007-2020/REV 2 -------------------------------------------------

def test_sp8007_classical_coefficient_eq8():
    c = af.shell_critical_stresses(1.0, 1e-3, 70e9, 0.3, 1e12, 2.0)
    assert c['classical'] * c['r_over_t'] / 70e9 == pytest.approx(
        0.605, rel=1e-3)


@pytest.mark.parametrize('rt', [25.0, 100.0, 400.0, 1200.0])
def test_sp8007_knockdown_eq9_eq14(rt):
    e = math.exp(-math.sqrt(rt) / 16.0)
    assert af.knockdown_axial(rt) == pytest.approx(0.099 + 0.901 * e,
                                                   rel=1e-12)
    assert af.knockdown_bending(rt) == pytest.approx(0.269 + 0.731 * e,
                                                     rel=1e-12)


def test_sp8007_section_collapse_eq16_limits_long_tube_bending():
    # r/t = 50: Eş. 14 katsayısı 0,739; Eş. 16 uzun tüpte 0,544'e indirir.
    t = 1e-3
    D = 2.0 * 50.0 * t + t
    c = af.shell_critical_stresses(D, t, E, NU, 1e12, 2.0)
    r = c['r_over_t'] * t
    M16 = 0.987 * E * r * t**2 / math.sqrt(1 - NU**2)
    assert c['bending_mode'] == 'section_collapse'
    assert c['bending'] * math.pi * r**2 * t == pytest.approx(M16, rel=1e-9)
    # r/t = 1000: kabuk burkulması yönetir.
    ince = af.shell_critical_stresses(2.001, 1e-3, E, NU, 1e12, 2.0)
    assert ince['bending_mode'] == 'shell_buckling'


def test_sp8007_torsion_eq34_eq36():
    r, t = 0.1, 1e-3
    kisa = af.torsion_critical_stress(r, t, 1.0, E, NU)
    assert kisa == pytest.approx(
        0.747 * 0.67 * E / (100.0**1.25 * math.sqrt(10.0)), rel=1e-12)
    uzun = af.torsion_critical_stress(r, t, 60.0, E, NU)
    assert uzun == pytest.approx(
        0.80 * E * 0.01**1.5 / (3 * math.sqrt(2) * (1 - NU**2)**0.75),
        rel=1e-12)


def test_interaction_line_gives_factor_one():
    # Sütun etkisi olmayan elastik kabukta R_c + R_b = 1 yükü → s = 1.
    rec = dict(AL, yield_strength=1e12, ultimate_strength=1e12)
    D, t = 1.0, 1e-3
    c = af.shell_critical_stresses(D, t, E, NU, 1e12, 1.0)
    k = af.tube_section(D, t)
    N = np.array([[-0.4 * c['axial'] * k['area']]])
    M = np.array([[0.6 * c['bending'] * k['inertia'] / k['ro']]])
    y = af._check_tube(D, t, rec, N, 0 * N, M, [None], 1.0)
    assert y['sf_buckling'][0, 0] == pytest.approx(1.0, rel=1e-9)


# --- sütun --------------------------------------------------------------------

def test_column_free_flight_uniform_vehicle_beal():
    L, P = 3.0, 1000.0
    x = np.linspace(0, L, 301)
    lam, kip = af.column_load_factor(x, -P * x / L, L)
    # Belgenin kendi koşulu J_2/3 = 0 → (1,5·3,375611)² = 25,638; basılı
    # yuvarlatılmış sayı 25,67.
    assert kip == 'free_flight'
    assert lam * P * L**2 == pytest.approx(25.638181, rel=1e-3)
    assert lam * P * L**2 == pytest.approx(25.67, rel=2e-3)


def test_column_uniform_compression_is_euler_and_lower_bound():
    L, P = 2.0, 500.0
    x = np.linspace(0, L, 201)
    lam, _ = af.column_load_factor(x, np.full_like(x, -P), L)
    assert lam * P * L**2 == pytest.approx(math.pi**2, rel=1e-3)
    rng = np.random.default_rng(3)
    for _ in range(10):
        N = -P * np.interp(x, np.linspace(0, L, 6), rng.uniform(0, 1, 6))
        alt = math.pi**2 / (L**2 * float(np.max(-N)))
        assert af.column_load_factor(x, N, L)[0] >= alt * (1 - 1e-12)


def test_column_absent_in_tension():
    x = np.linspace(0, 1, 11)
    assert af.column_load_factor(x, 100 * x, 1.0) == (None, 'no_compression')


def test_bending_grows_with_axial_load():
    # Büyüme 1/(1 − s/λ): sayısal kökle aynı.
    Rc, Rb, lam = 0.05, 0.2, 6.0

    def f(q):
        return q * Rc + q * Rb / (1 - q / lam) - 1
    lo, hi = 0.0, lam * (1 - 1e-9)
    for _ in range(200):
        m = 0.5 * (lo + hi)
        lo, hi = (lo, m) if f(m) > 0 else (m, hi)
    rec = dict(AL, yield_strength=1e12, ultimate_strength=1e12)
    D, t = 1.0, 1e-3
    c = af.shell_critical_stresses(D, t, E, NU, 1e12, 1.0)
    k = af.tube_section(D, t)
    y = af._check_tube(
        D, t, rec, np.array([[-Rc * c['axial'] * k['area']]]),
        np.zeros((1, 1)),
        np.array([[Rb * c['bending'] * k['inertia'] / k['ro']]]),
        [lam / (E * k['inertia'])], 1.0)
    assert y['sf_buckling'][0, 0] == pytest.approx(lo, rel=1e-9)


# --- NACA TN 4197 ---------------------------------------------------------------

@pytest.mark.parametrize('A,tc,X_psi', [
    (2.0, 0.04, 1.25e6), (1.0, 0.025, 0.8e6), (2.0, 0.045, 0.8e6),
    (3.0, 0.065, 0.8e6)])
def test_tn4197_worked_examples(A, tc, X_psi):
    X = af.flutter_parameter_X(A, tc, 14.696 * PSI) / PSI
    assert X == pytest.approx(X_psi, rel=0.08)
    assert X == pytest.approx(39.3 * A**3 / (tc**3 * (A + 2)), rel=1e-3)


def test_tn4197_verdicts_magnesium_aluminium_steel():
    # s. 6–7: A = 2, t/c = %4, deniz seviyesi: Mg çırpınır, Al sınırda,
    # çelik güvenli (Şekil 3'ün apsis işaretleri, 10⁶ psi).
    def N(G):
        return float(af.flutter_mach(G * 1e6 * PSI, 2.0, 1.0, 0.04,
                                     14.696 * PSI))
    assert N(2.5) < af.TN4197_BAND_UNSAFE
    assert af.TN4197_BAND_UNSAFE * 0.98 < N(4.0) < af.TN4197_BAND_SAFE
    assert N(10.0) > af.TN4197_BAND_SAFE


def test_tn4197_reasonable_margin_equals_default_target():
    # s. 7: titanyum için "makul pay" ordinatı 0,8e6 psi.
    N = math.sqrt(6.0 / 0.8)
    assert N / af.TN4197_BAND_SAFE == pytest.approx(
        af.DESIGN_SAFETY_FACTOR_DEFAULT, rel=0.01)


def test_flutter_checks_both_speed_and_transonic_passage():
    M = np.array([0.5, 0.79, 0.81, 1.5, 3.0])
    assert af.flutter_required_mach(M) == pytest.approx(
        [0.5, 0.79, af.TN4197_BAND_SAFE, af.TN4197_BAND_SAFE, 3.0])


def test_flutter_scaling_with_thickness_and_pressure():
    a = af.flutter_mach(26e9, 1.0, 0.5, 0.03, 101325.0)
    assert af.flutter_mach(26e9, 1.0, 0.5, 0.06, 101325.0) / a == \
        pytest.approx(2**1.5)
    assert af.flutter_mach(26e9, 1.0, 0.5, 0.03, 25331.25) / a == \
        pytest.approx(2.0)


def test_single_fin_share():
    # n eşit aralıklı kanatta Σ sin²φ = n/2 (her yuvarlanma açısında).
    for n in (3, 4, 6):
        for faz in (0.0, 0.3, 1.1):
            fi = faz + 2 * math.pi * np.arange(n) / n
            assert np.sum(np.sin(fi)**2) == pytest.approx(n / 2)
        assert af.single_fin_force(-90.0, n) == pytest.approx(180.0 / n)


# --- bütün hesap -----------------------------------------------------------------

def test_entered_wall_stresses_closed_form():
    y = af.evaluate(GEO, _loads(), _opt(wall=2.0, fin=6.0))
    b = y['airframe']
    k = af.tube_section(0.15, 0.002)
    s = max(b['sections'], key=lambda q: q['bending_stress_MPa'])
    x = s['x_m']
    M = np.interp(x, _loads()['x_m'], _loads()['moment_Nm']['max_q_alpha'])
    assert s['bending_stress_MPa'] == pytest.approx(
        M * 0.075 / k['inertia'] / 1e6, rel=1e-9)
    assert s['axial_stress_MPa'] == pytest.approx(
        -8000.0 * x / 3.0 / k['area'] / 1e6, rel=1e-9)
    assert b['wall_source'] == 'entered' and b['status'] == 'ok'
    assert b['tube_mass_kg'] == pytest.approx(2700 * k['area'] * 2.5,
                                              rel=1e-12)
    # kök: 6·F₁·kol/(c·t²), F₁ = F/2 (4 kanat)
    f = y['fins']
    kol = 0.15 * 4 / (3 * math.pi)
    alan = 0.15 * (1 + 2 * 0.48) / (3 * 1.48)
    assert f['root_bending_MPa'] == pytest.approx(
        6 * 300.0 * max(kol, alan) / (0.25 * 0.006**2) / 1e6, rel=1e-9)
    assert y['airframe']['mass_check']['ok'] is True


def test_sized_wall_meets_target_and_thinner_does_not():
    yuk = _loads(N0=60000.0, M0=9000.0)
    y = af.evaluate(GEO, yuk, _opt())['airframe']
    assert y['wall_source'] == 'sized' and y['status'] == 'ok'
    assert y['wall_thickness_mm'] > 1.0
    assert y['minimum_wall_reason'] in ('strength', 'buckling')
    ince = af.evaluate(GEO, yuk, _opt(
        wall=round(y['wall_thickness_mm'] - 0.1, 6)))
    assert ince['airframe']['minimum_safety_factor'] < y['target']
    assert ince['airframe']['status'] == 'below_target'
    assert any(w['code'] == 'wall_below_required' for w in ince['warnings'])


def test_sized_fin_meets_target_and_thinner_does_not():
    y = af.evaluate(GEO, _loads(), _opt())['fins']
    assert y['status'] == 'ok' and y['thickness_source'] == 'sized'
    ince = af.evaluate(GEO, _loads(), _opt(
        fin=round(y['thickness_mm'] - 0.1, 6)))['fins']
    assert ince['minimum_safety_factor'] < y['target']


def test_transonic_passage_uses_lowest_altitude():
    y = af.evaluate(GEO, _loads(), _opt(fin=5.0))['fins']
    assert y['flutter_governing'] == 'transonic_chart'
    assert y['flutter_at']['mach'] == pytest.approx(0.85)
    assert y['flutter_at']['altitude_m'] == pytest.approx(400.0)


def test_reverse_taper_uses_the_longer_chord():
    ters = dict(GEO, fins=dict(GEO['fins'], root_chord_m=0.12,
                               tip_chord_m=0.25))
    y = af.evaluate(ters, _loads(), _opt(fin=5.0))['fins']
    assert y['thickness_ratio'] == pytest.approx(0.02)


def test_descent_after_apogee_is_ignored():
    mach = MACH + [0.5, 2.5, 3.0]
    alt = ALT + [9000.0, 3000.0, 10.0]
    a = af.evaluate(GEO, _loads(), _opt(fin=5.0))['fins']
    b = af.evaluate(GEO, _loads(), _opt(fin=5.0, mach=mach, alt=alt))['fins']
    assert a['flutter_safety_factor'] == b['flutter_safety_factor']


def test_light_load_falls_back_to_manufacturing_minimum():
    y = af.evaluate(GEO, _loads(N0=100.0, M0=5.0), _opt())['airframe']
    assert y['minimum_wall_reason'] == 'manufacturing'
    assert y['wall_thickness_mm'] == pytest.approx(1.0)


def test_failure_is_reported():
    y = af.evaluate(GEO, _loads(N0=60000.0, M0=9000.0), _opt(wall=0.8))
    assert y['airframe']['status'] == 'fails'
    assert y['airframe']['minimum_safety_factor'] < 1.0


def test_wall_beyond_shell_data_is_refused():
    geo = dict(GEO, body_diameter_m=0.5)
    y = af.evaluate(geo, _loads(), _opt(wall=0.16))['airframe']
    assert y['status'] == 'not_evaluated'
    assert y['reason'] == 'wall_too_thin_for_shell_data'
    assert 'minimum_safety_factor' not in y
    ok = af.evaluate(geo, _loads(), _opt(wall=0.17))['airframe']
    assert ok['radius_over_thickness'] < 1500


def test_very_thick_wall_is_plain_beam():
    y = af.evaluate(GEO, _loads(), _opt(wall=30.0))['airframe']
    s = max(y['sections'], key=lambda q: q['von_mises_MPa'])
    assert y['status'] == 'ok'
    assert s['buckling']['critical_axial_MPa'] < FY / 1e6
    assert s['buckling']['critical_axial_MPa'] > 0.95 * FY / 1e6


def test_tension_has_no_buckling_credit():
    y = af.evaluate(GEO, _loads(tension=True), _opt(wall=1.0))['airframe']
    assert y['column']['end_condition'] == 'no_compression'
    assert y['column_safety_factor'] is None
    s = y['sections'][4]
    kesme = s['shear_stress_MPa'] / s['buckling']['critical_shear_MPa']
    egilme = s['bending_stress_MPa'] / s['buckling']['critical_bending_MPa']
    assert s['buckling']['interaction'] == pytest.approx(max(kesme, egilme))


def test_motor_case_and_tank_regions_are_not_tube():
    y = af.evaluate(dict(GEO, engine_od_m=0.15), _loads(), _opt())['airframe']
    assert y['load_path'] == 'motor_case' and y['x1_m'] == pytest.approx(2.0)
    yuk = dict(_loads(), engine={
        'carries_airframe_moment': False,
        'tanks': [{'id': 'a', 'x0_m': 1.0, 'x1_m': 1.8,
                   'carries_airframe_moment': True}]})
    y = af.evaluate(GEO, yuk, _opt())['airframe']
    assert [(round(s['x0_m'], 6), round(s['x1_m'], 6))
            for s in y['segments']] == [(0.5, 1.0), (1.8, 3.0)]
    assert all(s['x1_m'] <= 1.0 + 1e-9 or s['x0_m'] >= 1.8 - 1e-9
               for s in y['sections'])
    y = af.evaluate(dict(GEO, engine_x0_m=0.4, engine_od_m=0.15), _loads(),
                    _opt())['airframe']
    assert y['reason'] == 'no_tube_between_nose_and_engine'
    # Araç boyu 10 mm'ye yuvarlanır: 4 mm'lik artık boru sayılmaz.
    y = af.evaluate(dict(GEO, engine_x0_m=0.5041, engine_od_m=0.15),
                    _loads(), _opt())['airframe']
    assert y['reason'] == 'no_tube_between_nose_and_engine'


def test_given_tube_spans_are_used_and_overlap_is_said():
    y = af.evaluate(dict(GEO, tube_spans_m=[[0.2, 0.9], [2.0, 3.0]]),
                    _loads(), _opt(wall=6.0))
    assert [(s['x0_m'], s['x1_m']) for s in y['airframe']['segments']] == \
        [(0.5, 0.9), (2.0, 3.0)]
    # Motor 140 mm, gövde 150 mm: yarıçapta 5 mm yer var, cidar 6 mm.
    w = [w for w in y['warnings'] if w['code'] == 'tube_overlaps_engine']
    assert w and w[0]['params'] == {'wall_mm': 6.0, 'room_mm': 5.0}
    y = af.evaluate(GEO, _loads(), _opt(wall=5.0))
    assert not any(w['code'] == 'tube_overlaps_engine' for w in y['warnings'])


def test_mass_lighter_than_structure_warns():
    y = af.evaluate(dict(GEO, entered_airframe_mass_kg=1.0), _loads(), _opt())
    assert y['airframe']['mass_check']['ok'] is False
    assert any(w['code'] == 'airframe_mass_below_structure'
               for w in y['warnings'])


def test_heating_warning_above_material_limit():
    y = af.evaluate(GEO, _loads(), _opt())
    # M 2,2 @ 4 km: T0 = 262,2·(1 + 0,2·4,84) = 516 K > 477 K
    assert y['heating']['max_total_temperature_K'] == pytest.approx(
        262.17 * (1 + 0.2 * 2.2**2), rel=1e-3)
    assert sum(w['code'] == 'aero_heating_above_material_limit'
               for w in y['warnings']) == 2
    y = af.evaluate(GEO, _loads(), _opt(mach=[0.1, 0.6, 0.2],
                                        alt=[0.0, 500.0, 900.0]))
    assert not any('heating' in w['code'] for w in y['warnings'])


@pytest.mark.parametrize('ad,neden', [
    ('unobtanium', 'material_unknown'),
    ('carbon_carbon', 'material_not_supported'),
    ('ablative', 'material_not_supported')])
def test_material_without_allowable_is_refused(ad, neden):
    y = af.evaluate(GEO, _loads(), _opt(material=ad))
    assert y['airframe']['status'] == 'not_evaluated'
    assert y['airframe']['invalid_fields'][0]['reason'] == neden


@pytest.mark.parametrize('ek,alan', [
    ({'wall': -1.0}, 'wall_thickness_mm'), ({'wall': 80.0},
                                            'wall_thickness_mm'),
    ({'wall': 'x'}, 'wall_thickness_mm'),
    ({'sf': 0.5}, 'design_safety_factor'), ({'fin': 0.0}, 'thickness_mm')])
def test_invalid_numbers_are_refused(ek, alan):
    y = af.evaluate(GEO, _loads(), _opt(**ek))
    assert y['airframe']['reason'] == 'invalid_input'
    assert y['airframe']['invalid_fields'][0]['field'].endswith(alan)


def test_missing_inputs_leave_named_gaps():
    y = af.evaluate(GEO, {'status': 'not_evaluated', 'reason': 'neden'},
                    _opt())
    assert y['airframe']['reason'] == y['fins']['reason'] == 'neden'
    for alan in ('axial_N', 'shear_N', 'moment_Nm', 'x_m', 'cases'):
        eksik = _loads()
        eksik.pop(alan)
        y = af.evaluate(GEO, eksik, _opt())
        assert y['airframe']['reason'] == 'loads_missing'
    eksik = _loads()
    eksik['cases'].append({'id': 'burnout'})
    assert af.evaluate(GEO, eksik, _opt())['airframe']['reason'] == \
        'loads_missing'
    y = af.evaluate(dict(GEO, fins=None), _loads(), _opt())
    assert y['fins'] == {'status': 'not_evaluated', 'reason': 'no_fins'}
    assert y['airframe']['status'] == 'ok'
    y = af.evaluate(GEO, _loads(), _opt(mach=None, alt=None))
    assert y['fins']['reason'] == 'flight_series_missing'
    yuk = _loads()
    yuk['cases'][0].pop('aero')
    y = af.evaluate(GEO, yuk, _opt(fin=20.0))['fins']
    assert y['status'] == 'not_evaluated' and y['root_bending_MPa'] is None
    assert y['flutter_safety_factor'] > y['target']


def test_numpy_series_are_accepted():
    yuk = _loads()
    yuk['x_m'] = np.array(yuk['x_m'])
    y = af.evaluate(GEO, yuk, _opt(mach=np.array(MACH), alt=np.array(ALT)))
    assert y['airframe']['status'] == y['fins']['status'] == 'ok'


def test_response_is_strict_json():
    for yuk in (_loads(), _loads(N0=0.0, M0=0.0, fin_N=0.0),
                _loads(tension=True)):
        json.dumps(af.evaluate(GEO, yuk, _opt()), allow_nan=False)


def test_sources_of_factors_are_named():
    y = af.evaluate(GEO, _loads(), _opt())
    metin = ' '.join(y['sources'])
    for ad in ('SP-8007-2020', 'NASA-STD-5001B', 'SUDAER', 'TN 4197'):
        assert ad in metin
    assert y['airframe']['target'] == 1.4
    ids = [m['id'] for m in af.available_materials()]
    assert 'aluminum_6061' in ids and 'carbon_carbon' not in ids
