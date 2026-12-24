"""V35 BESLEME — gimbal donanımı (gimbal_hardware).

Ölçütler: ``docs/scofield/raw/OH/V35/besleme/olcutler.md`` (G-1 .. G-4).
"""

import math

import pytest

from hrma.analysis import gimbal_hardware as gh
from hrma.analysis.gimbal_mount import analyze_gimbal_mount
from hrma.data.materials_db import get_material

YUK = dict(thrust_N=250e3, gimbal_angle_deg=8.0, yaw_angle_deg=8.0,
           actuator_arm_m=0.5, ring_offset_m=0.3, thrust_offset_m=0.005,
           bolt_circle_diameter_m=0.6, bolt_count=12,
           engine_inertia_kg_m2=100.0, slew_acceleration_deg_s2=100.0)
MALZEME = dict(pin_material='steel_4340', lug_material='steel_4340',
               ring_material='steel_4130', bolt_grip_length_mm=30.0,
               bolt_property_class='12.9', actuator_supply_pressure_bar=207.0)


# --- G-1: AFFDL-TR-69-42 §9.6 (İngiliz birimleri: lb, in, psi) ------------
def test_g1_published_lug_and_pin_example():
    f = gh.lug_design_strength(64000.0, 40000.0)
    assert f == pytest.approx(1.304 * 40000.0)
    assert gh.pin_shear_capacity(0.75, 82000.0) == pytest.approx(
        72400.0, rel=0.02)
    assert gh.pin_bending_capacity(0.75, 125000.0, 0.50, 0.75, 0.10,
                                   plastic_factor=1.56) == pytest.approx(
        30100.0, rel=0.02)
    assert gh.lug_bearing_capacity(1.0, 0.50, f) == pytest.approx(
        28600.0, rel=0.02)
    assert 2 * gh.lug_net_section_capacity(1.0, 0.50, f) == pytest.approx(
        57898.0, rel=0.02)


def test_strength_uses_the_lower_of_ultimate_and_capped_yield():
    assert gh.lug_design_strength(500.0, 400.0) == 500.0
    assert gh.lug_design_strength(500.0, 100.0) == pytest.approx(130.4)


# --- G-2: boyutlandırma ---------------------------------------------------
@pytest.mark.parametrize('sf', [1.5, 2.0])
@pytest.mark.parametrize('kulak', ['steel_4340', 'aluminum_6061'])
def test_g2_every_margin_holds_and_one_is_active(sf, kulak):
    r = gh.size_pin_and_lugs(pivot_reaction_N=2.5e5, safety_factor=sf,
                             pin_material='steel_4340', lug_material=kulak)
    pim, lug = r['pin'], r['lug']
    d, t2 = pim['diameter_mm'] / 1e3, lug['inner_thickness_mm'] / 1e3
    s_y = get_material('steel_4340')['yield_strength']
    # Pim gerilmeleri testte baştan yazılır.
    kesme = 2.5e5 / (2 * math.pi * d ** 2 / 4)
    m = 2.5e5 / 2 * (t2 / 4 + t2 / 4 + lug['gap_mm'] / 1e3)
    egilme = 32 * m / (math.pi * d ** 3)
    assert pim['shear_SF'] == pytest.approx(s_y / math.sqrt(3) / kesme)
    assert pim['bending_SF'] == pytest.approx(s_y / egilme)
    assert min(pim['shear_SF'], pim['bending_SF']) == pytest.approx(
        sf, rel=1e-6)
    paylar = [lug['bearing_SF'] / sf, lug['net_section_SF'] / sf,
              lug['shear_out_SF'] / sf,
              lug['bearing_pressure_limit_MPa']
              / lug['bearing_pressure_MPa']]
    assert min(paylar) == pytest.approx(1.0, rel=1e-6)
    assert lug['outer_thickness_mm'] == pytest.approx(t2 * 500)
    assert lug['width_mm'] == pytest.approx(2.5e3 * d)


def test_static_strength_governs_when_the_surface_limit_is_released():
    r = gh.size_pin_and_lugs(
        pivot_reaction_N=2.5e5, pin_material='steel_4340',
        lug_material='aluminum_6061', bearing_pressure_Pa=1e12)
    assert r['lug']['governing'] == 'shear_out'
    d, t2 = r['pin']['diameter_mm'], r['lug']['inner_thickness_mm']
    # Düz kesme-yırtılma: iki yüzey, a = 0,75·d.
    f = min(310.0, 1.304 * 275.0)
    assert 2 * 0.75 * d * t2 * f / math.sqrt(3) / 2.5e5 == pytest.approx(
        1.5, rel=1e-6)


def test_bearing_pressure_practice_values():
    # NASA SP-125 s. 379-380: 10 000 psi (halka), 15 000-20 000 psi (haç).
    psi = 6894.757293168
    assert gh.GIMBAL_BEARING_PRACTICE['ring'][1] == pytest.approx(1e4 * psi)
    assert gh.GIMBAL_BEARING_PRACTICE['cross'][1:] == pytest.approx(
        (1.5e4 * psi, 2e4 * psi))
    r = gh.size_pin_and_lugs(pivot_reaction_N=5e4, gimbal_type='ring',
                             pin_material='steel_4340',
                             lug_material='steel_4340')
    assert r['lug']['bearing_pressure_MPa'] == pytest.approx(68.95, rel=1e-3)


def test_sharing_pins_halves_the_load():
    ortak = dict(pivot_reaction_N=2.5e5, pin_material='steel_4340',
                 lug_material='steel_4340')
    bir = gh.size_pin_and_lugs(**ortak)
    iki = gh.size_pin_and_lugs(**ortak, pins_sharing_load=2)
    assert iki['load_per_pin_N'] == bir['load_per_pin_N'] / 2
    # Bütün ölçüler kuvvetin kareköküyle ölçeklenir.
    assert iki['pin']['diameter_mm'] == pytest.approx(
        bir['pin']['diameter_mm'] / math.sqrt(2), rel=1e-9)


def test_thrust_above_the_cross_gimbal_range_is_flagged():
    r = gh.size_pin_and_lugs(pivot_reaction_N=2.2e6,
                             pin_material='steel_4340',
                             lug_material='steel_4340')
    assert any('SP-125' in u for u in r['warnings'])
    s = gh.size_pin_and_lugs(pivot_reaction_N=2.2e6, gimbal_type='socket',
                             pin_material='steel_4340',
                             lug_material='steel_4340')
    assert s['status'] == 'not_computed'


# --- G-3: halka -----------------------------------------------------------
def test_g3_ring_section_stress_by_hand():
    n, v, m = 245e3, 49e3, 14.7e3
    r = gh.size_mount_ring(axial_N=n, shear_N=v, moment_N_m=m,
                           material='steel_4130', safety_factor=1.5)
    b, h = r['width_mm'] / 1e3, r['height_mm'] / 1e3
    assert h == pytest.approx(2 * b)
    s = n / (b * h) + m * (h / 2) / (b * h ** 3 / 12)
    tau = 1.5 * v / (b * h)
    izin = get_material('steel_4130')['yield_strength'] / 1.5
    assert math.hypot(s, math.sqrt(3) * tau) == pytest.approx(izin, rel=1e-6)
    # Yalnız eksenel yükte kesit N/S'dir.
    r = gh.size_mount_ring(axial_N=n, shear_N=0.0, moment_N_m=0.0,
                           material='steel_4130', safety_factor=1.5)
    assert 2 * (r['width_mm'] / 1e3) ** 2 == pytest.approx(n / izin)


def test_bolts_are_the_smallest_that_pass():
    ortak = dict(bolt_count=12, grip_length_mm=30.0,
                 member_material='steel_4130')
    r = gh.select_ring_bolts(bolt_tension_N=28591.0, property_class='12.9',
                             **ortak)
    assert r['status'] == 'computed'
    assert r['proof_SF_min'] >= 1.0 and r['separation_SF_min'] >= 1.0
    boylar = list(gh.THREAD_STRESS_AREA_MM2)
    kucuk = boylar[boylar.index(r['size']) - 1]
    s = gh.BoltedJointAnalyzer(size=kucuk, property_class='12.9',
                               **ortak).analyze(
        external_axial_load_n=28591.0 * 12)['safety_factors']
    assert min(s['proof_SF_min'], s['separation_factor_n0_min']) < 1.0
    yok = gh.select_ring_bolts(bolt_tension_N=1e7, **ortak)
    assert yok['status'] == 'not_computed'


# --- G-4: aktüatör --------------------------------------------------------
def test_g4_actuator_bore():
    r = gh.size_actuator_envelope(force_N=12e3, stroke_m=0.2,
                                  supply_pressure_bar=207.0)
    d = r['bore_mm'] / 1e3
    assert 207e5 * math.pi * d ** 2 / 4 == pytest.approx(12e3, rel=1e-12)
    assert r['cylinder_length_mm'] == pytest.approx(200 + 2e3 * d)


def test_g4_no_pressure_or_no_force_means_no_bore():
    a = gh.size_actuator_envelope(force_N=12e3, stroke_m=0.2)
    assert a['bore_mm'] is None
    assert a['missing_inputs'] == ['actuator_supply_pressure_bar']
    b = gh.size_actuator_envelope(force_N=0.0, stroke_m=0.2,
                                  supply_pressure_bar=207.0)
    assert b['bore_mm'] is None and b['status'] == 'not_computed'


# --- G1: yük durumları ve zincir ------------------------------------------
def test_load_cases_come_from_gimbal_mount():
    r = gh.gimbal_load_cases(**YUK)
    d = {q['name']: q for q in r['load_cases']}
    assert list(d) == ['nominal', 'single_axis_max', 'corner', 'slew']
    g = analyze_gimbal_mount(
        thrust_N=250e3, gimbal_angle_deg=8.0, actuator_arm_m=0.5,
        ring_offset_m=0.3, thrust_offset_m=0.005,
        bolt_circle_diameter_m=0.6, bolt_count=12)
    assert d['single_axis_max']['side_N'] == g['thrust']['side_N']
    assert d['single_axis_max']['actuator_force_N'] == g['actuator'][
        'force_total_N'] == pytest.approx(250e3 * 0.005 / 0.5)
    # Köşe: cos θ = cos² 8°.
    assert math.cos(math.radians(d['corner']['gimbal_angle_deg'])) == (
        pytest.approx(math.cos(math.radians(8.0)) ** 2))
    # Savurma, atalet momentini ekler: I·α / kol.
    assert (d['slew']['actuator_force_N'] - d['corner']['actuator_force_N']
            == pytest.approx(100.0 * math.radians(100.0) / 0.5))
    # Pivot tepkisi üçgen eşitsizliğinin üst sınırıdır.
    for q in d.values():
        assert q['pivot_reaction_N'] == pytest.approx(
            250e3 + q['actuator_force_N'])


def test_missing_cases_are_explained():
    girdi = {k: v for k, v in YUK.items()
             if k not in ('yaw_angle_deg', 'engine_inertia_kg_m2')}
    r = gh.gimbal_load_cases(**girdi)
    assert [q['name'] for q in r['load_cases']] == ['nominal',
                                                    'single_axis_max']
    assert [q['name'] for q in r['not_evaluated']] == ['corner', 'slew']
    assert gh.gimbal_load_cases(thrust_N=1e3)['missing_inputs'] == [
        'gimbal_angle_deg', 'actuator_arm_m']


def test_full_chain():
    r = gh.size_gimbal_hardware(**YUK, **MALZEME)
    assert r['governing_pivot_case'] == 'slew'
    for blok in ('pin_and_lugs', 'mount_ring', 'bolts', 'actuator'):
        assert r[blok]['status'] == 'computed', r[blok].get('reason')
    assert r['mount_ring']['load_case'] == 'corner'
    en_buyuk = max(q['actuator_force_N'] for q in r['load_cases'])
    assert r['actuator']['force_N'] == en_buyuk


def test_each_item_fails_on_its_own():
    r = gh.size_gimbal_hardware(
        thrust_N=250e3, gimbal_angle_deg=8.0, actuator_arm_m=0.5,
        pin_material='steel_4340', lug_material='steel_4340')
    assert r['pin_and_lugs']['status'] == 'computed'
    # Halka uzaklığı yok: moment 0 değil, HESAPLANMADI.
    assert r['mount_ring']['status'] == 'not_computed'
    assert r['load_cases'][1]['ring_moment_N_m'] is None
    assert r['bolts']['status'] == 'not_computed'
    assert r['actuator']['bore_mm'] is None
    # Bütçe boş: basınç verilse de çap yok.
    s = gh.size_gimbal_hardware(
        thrust_N=250e3, gimbal_angle_deg=8.0, actuator_arm_m=0.5,
        pin_material='steel_4340', lug_material='steel_4340',
        actuator_supply_pressure_bar=207.0)
    assert s['actuator']['bore_mm'] is None


def test_unknown_material_is_refused():
    r = gh.size_pin_and_lugs(pivot_reaction_N=1e4, pin_material='unobtanium',
                             lug_material='steel_4340')
    assert r['missing_inputs'] == ['pin_material']
