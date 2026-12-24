"""V310/T19: ablatif motorda kabuk, astarın arkasındaki sıcaklıkla boyutlanır.

İki istasyonun astarı da boyutlandıysa geçerlidir; yoksa eski kural sürer.
Beklenen et elle: p·r/σ_izin ve boğazın eşdeğer gerilmesi, 2 mm imalat tabanı.
"""

import pytest

from hrma.app import app
from hrma.data.materials_db import get_material

TEMEL = dict(
    motor_name='A', fuel_type='rp1', oxidizer_type='lox', thrust=20000,
    chamber_pressure=10, mixture_ratio=2.3, nozzle_expansion_ratio=2,
    burn_time=30, max_burn_duration=60, feed_pressure=16,
    combustion_efficiency=97, contraction_ratio=4, characteristic_length=1.1,
    safety_factor=2.5, injector_type='impinging', engine_cycle='pressure_fed',
    cooling_type='ablative', chamber_material='steel_304')


def _coz(**ek):
    r = app.test_client().post('/calculate_liquid', json=dict(TEMEL, **ek))
    assert r.status_code == 200, r.get_json()
    return r.get_json()


@pytest.fixture(scope='module')
def boyutlu():
    return _coz()


@pytest.fixture(scope='module')
def boyutsuz():
    return _coz(thrust=10000, chamber_pressure=50, feed_pressure=75,
                nozzle_expansion_ratio=8, burn_time=10)


def _blok(y):
    return (y['structural_analysis']['chamber_structure'],
            y['thermal_protection']['passive_thermal_protection'])


def _akma(ad, t_k):
    """Kayıttaki dayanım eğrisi (°C → çarpan), elle doğrusal ara değer [Pa]."""
    m = get_material(ad)
    e = sorted((m.get('derating_curve') or {20.0: 1.0}).items())
    t = t_k - 273.15
    if t <= e[0][0]:
        c = e[0][1]
    else:
        c = next((a[1] + (b[1] - a[1]) * (t - a[0]) / (b[0] - a[0])
                  for a, b in zip(e, e[1:]) if a[0] <= t <= b[0]), e[-1][1])
    return m['yield_strength'] * c


def test_kabuk_astarin_verdigi_sicaklikla_boyutlanir(boyutlu):
    s, p = _blok(boyutlu)
    assert p['liner_sizing_status'] == 'SIZED'
    t = max(p[a]['insulation']['shell_temperature_bound_k']
            for a in ('chamber_liner', 'nozzle_entry_liner'))
    assert 300. < t < 340.
    # boyutlandırma, hüküm ve flanşın okuduğu akma aynı sıcaklıkta
    assert s['wall_temperature_design_target_K'] == s['wall_temperature'] == t
    assert s['allowable_stress'] == s['allowable_stress_sizing']
    izin = _akma('steel_304', t) / 2.5
    assert s['yield_strength_at_wall_temp'] == pytest.approx(
        izin * 2.5 / 1e6, rel=5e-3)
    r = s['shell_bore_diameter_mm'] / 2
    assert r == pytest.approx(
        s['chamber_diameter'] / 2 + p['chamber_liner']['thickness'], abs=1e-6)
    cember = 1e6 * r / izin                                  # 10 bar, mm
    bogaz = s['throat_meridional_check']['required_wall_thickness'] \
        if s.get('throat_meridional_check') else 0.
    assert s['required_wall_thickness'] == pytest.approx(
        max(cember, bogaz, 2.0), rel=.02)
    assert s['wall_thickness'] >= s['required_wall_thickness'] - 1e-9
    assert s['hoop_safety_factor'] >= 2.5


def test_formun_sicaklik_hedefi_astarin_onune_gecmez(boyutlu):
    s, _ = _blok(_coz(max_wall_temp=800))
    assert s['wall_thickness'] == _blok(boyutlu)[0]['wall_thickness']


def test_astar_boyutlanamadiysa_eski_kural(boyutsuz):
    s, p = _blok(boyutsuz)
    assert p['liner_sizing_status'] != 'SIZED'
    assert s['wall_temperature_design_target_K'] == 1200.
    izin = _akma('steel_304', 1200.) / 2.5
    assert s['required_wall_thickness'] == pytest.approx(
        5e6 * s['shell_bore_diameter_mm'] / 2 / izin, rel=.02)
    assert s['hoop_safety_factor'] is None      # hüküm yine verilmez
