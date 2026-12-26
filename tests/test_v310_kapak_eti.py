"""Sıvı motorda ön kapağın eti tek sayı (V310/T28).

Yapı bölümü, kapaklı boy, CAD gövdesi, zarf planı ve tam montaj aynı kapağı
yazar. Beklenen et UG-34'ten elle kurulur: basınç terimi + cıvata momenti.
"""

import contextlib
import functools
import io
import json
import math

import pytest

BASE = dict(motor_name='T', fuel_type='rp1', oxidizer_type='lox',
            mixture_ratio=2.3, burn_time=10, max_burn_duration=20,
            combustion_efficiency=97, contraction_ratio=4,
            characteristic_length=1.1, safety_factor=2.5,
            injector_type='impinging', engine_cycle='pressure_fed',
            nozzle_expansion_ratio=8, thrust=10000, chamber_pressure=50,
            feed_pressure=75)
CASES = {
    'regen': dict(BASE, cooling_type='regenerative',
                  chamber_material='cucrzr'),
    'dump': dict(BASE, cooling_type='dump_cooling',
                 chamber_material='inconel_718'),
    # Elemanlar yüze sığmıyor: plaka yok, kapağa oda gazı ulaşır.
    'no_plate': dict(BASE, cooling_type='dump_cooling', thrust=3000,
                     chamber_pressure=30, feed_pressure=46,
                     chamber_material='inconel_718'),
    'dome': dict(BASE, cooling_type='film_cooling', film_cooling_percent=8,
                 chamber_material='inconel_718', chamber_pressure=30,
                 feed_pressure=46, injector_type='unlike_impinging'),
    'staged': dict(BASE, cooling_type='regenerative', thrust=200000,
                   chamber_pressure=100, feed_pressure=150,
                   engine_cycle='staged_combustion',
                   chamber_material='cucrzr'),
}


@functools.lru_cache(maxsize=None)
def _raw(name):
    from hrma.app import app
    with contextlib.redirect_stdout(io.StringIO()):
        r = app.test_client().post('/calculate_liquid', json=CASES[name])
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    return json.dumps(r.get_json())


@functools.lru_cache(maxsize=None)
def _plans(name):
    from hrma.export.assembly_full import size_full_motor
    from hrma.export.motor_assembly import build_plan
    y = json.loads(_raw(name))
    return build_plan(y, 'liquid'), size_full_motor(y, 'liquid')


def _thickness(plan, pid):
    return [p['dims']['thickness_mm']['value'] for p in plan['parts']
            if p['id'] == pid]


@pytest.mark.parametrize('name', ['regen', 'dump', 'no_plate', 'staged'])
def test_every_place_writes_the_same_flat_closure(name):
    y = json.loads(_raw(name))
    envelope, full = _plans(name)
    drawn, = _thickness(full, 'L16')
    cap = y['structural_analysis']['end_cap_analysis']
    kd = y['design_summary']['key_dimensions']
    body = y['motor_geometry']['structural_analysis']['end_cap_analysis']
    for value in (cap['flat_head_thickness'], cap['head_thickness_used_mm'],
                  kd['forward_closure_length_mm'],
                  kd['overall_length_with_closure_mm']
                  - kd['overall_length_mm'],
                  body['flat_head_thickness'],
                  _thickness(envelope, 'L16')[0]):
        assert value == pytest.approx(drawn, abs=1e-6)
    assert f'{drawn:.3f} mm flat closure' in kd['overall_length_basis']
    assert cap['drawn_closure_part'] == 'L16'
    assert cap['head_thickness_used_type'] == 'flat'


def part_load(plan, name):
    plate = next(p for p in plan['parts'] if p['id'] == 'L01')
    return plate['safety']['load_cases'][name]['load_bar']


def test_thickness_matches_ug34_by_hand():
    y = json.loads(_raw('regen'))
    _envelope, full = _plans('regen')
    drawn, = _thickness(full, 'L16')
    cap = y['structural_analysis']['end_cap_analysis']
    j = full['checks']['joints']['head_end']
    from hrma.data.materials_db import get_material
    from hrma.analysis.joint_temperature import yield_mpa
    T = y['cooling_system']['coolant_exit_temperature']
    assert cap['closure_temperature_k'] == pytest.approx(T)
    sy = yield_mpa(get_material(cap['material_key']), T)
    assert cap['yield_strength_used_MPa'] == pytest.approx(sy)
    # Malzeme çizilen parçanınkidir (ceketli motorda ceketin dış kabuğu).
    part = next(p for p in full['parts'] if p['id'] == 'L16')
    assert cap['material_key'] == part['material']['key'] == 'inconel_718'
    # Kapağın arkası manifolddur (D10): oda, dolu manifold (P_c + dP) ve vana
    # koçu (4 x besleme, akma sınırında: 2,5'e bölünür) basıncının büyüğü.
    dp = part_load(full, 'operating')
    d, p = j['seal_diameter_mm'], max(
        y['chamber_pressure'], y['chamber_pressure'] + dp,
        4 * BASE['feed_pressure'] / 2.5) / 10.0
    assert p == pytest.approx(12.0) and j['design_pressure_bar'] == \
        pytest.approx(120.0)
    arm = (j['bolt_circle_diameter_mm'] - d) / 2.0
    S = sy / 2.5
    need = d * math.sqrt(0.3 * p / S + 1.9 * j['bolt_load_with_prying_n']
                         * arm / (S * d ** 3))
    assert need - 1e-6 <= drawn <= need + 0.5
    assert cap['head_safety_factor'] == pytest.approx(
        2.5 * (drawn / need) ** 2, rel=1e-6)
    assert cap['head_stress'] == pytest.approx(
        sy / cap['head_safety_factor'], rel=1e-6)


@pytest.mark.parametrize('name, solved', [
    ('dump', True), ('no_plate', False), ('staged', False)])
def test_strength_changes_only_when_the_temperature_is_solved(name, solved):
    y = json.loads(_raw(name))
    cap = y['structural_analysis']['end_cap_analysis']
    assert (cap['closure_temperature_k'] is not None) is solved
    assert len(cap['closure_temperature_basis']) > 20
    if name == 'no_plate':
        assert 'injector plate' in cap['closure_temperature_basis']
    if name == 'staged':
        # Çözülmeyince eski (sıcak cidar) dayanımı kalır; malzeme çizilen
        # kapağınkidir (D10: blok bakırı yazarken Inconel çiziliyordu).
        # Elle: CuCrZr 310 MPa; 800 K cidarda 500 °C'deki 0,45 ile
        # 600 °C'deki 0,20 arasında doğrusal.
        assert cap['material_key'] == 'inconel_718'
        assert cap['yield_strength_used_MPa'] == pytest.approx(
            310.0 * (0.45 - 0.25 * (800.0 - 273.15 - 500.0) / 100.0))


def test_domed_engine_reports_the_drawn_dome():
    y = json.loads(_raw('dome'))
    envelope, full = _plans('dome')
    dome, = _thickness(full, 'L02')
    cap = y['structural_analysis']['end_cap_analysis']
    assert cap['drawn_closure_part'] == 'L02'
    assert cap['head_thickness_used_mm'] == pytest.approx(dome, abs=1e-9)
    record = next(p for p in full['parts'] if p['id'] == 'L02')
    assert cap['head_safety_factor'] == record['safety']['safety_factor']
    # Zarf görünümü düz kapak çizer; onun eti yapı bölümündekiyle aynıdır.
    assert _thickness(envelope, 'L16')[0] == pytest.approx(
        cap['flat_head_thickness'], abs=1e-9)
    # Düz kapağın emniyeti kendi etine taşınınca hedefe iner (Roark, t^2).
    flat = cap['head_safety_factor_by_type']['flat'] * (
        cap['flat_head_thickness'] / dome) ** 2
    assert flat == pytest.approx(2.5, rel=1e-6)


def test_publishing_twice_changes_nothing():
    from hrma.export.assembly_full import size_full_motor
    y = json.loads(_raw('regen'))
    drawn, = _thickness(size_full_motor(y, 'liquid'), 'L16')
    assert drawn == y['structural_analysis']['end_cap_analysis'][
        'flat_head_thickness']
