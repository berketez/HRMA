"""TASARIM UZAYI — gereksinim kümesi ve düzlemsel uçuş bekçileri (OLCUT G3-G5)."""

import math

import pytest

from hrma.constants import G_0
from hrma.design_space.requirements import (MISSION_FIELDS, Mission,
                                            RequirementRejected, fly,
                                            parse_requirements,
                                            required_impulse, scaled_vehicle)

GOREV = dict(payload_kg=10.0, apogee_m=100000.0, airframe_dry_mass_kg=20.0,
             body_diameter_m=0.2, drag_coefficient=0.45,
             launch_elevation_deg=87.0, launch_altitude_m=0.0,
             rail_length_m=6.0, min_liftoff_thrust_to_weight=4.0,
             max_liftoff_thrust_to_weight=15.0)
TAM = dict(thrust_n=3000.0, burn_time_s=10.0, ambient_pressure_bar=1.01325,
           safety_factor=2.0, motor_classes=['hybrid'],
           propellants=['n2o/htpb'])


def _red(**ek):
    q = dict(TAM)
    for k, v in ek.items():
        if v is KALDIR:
            q.pop(k, None)
        else:
            q[k] = v
    with pytest.raises(RequirementRejected) as e:
        parse_requirements(q)
    return {(p['field'], p['reason']) for p in e.value.problems}


KALDIR = object()
#: Ortalama Dünya yarıçapı [m] (IUGG); testin kendi kapalı biçimi için.
R_E = 6371000.0


def test_complete_requirement_is_accepted_and_derives_impulse():
    r = parse_requirements(TAM)
    assert r.total_impulse_ns == 30000.0
    assert r.derived == ('total_impulse_ns',)
    assert r.max_length_m is None          # sınır verilmediyse None, 0 değil


@pytest.mark.parametrize('verilen,turetilen,deger', [
    (dict(thrust_n=3000.0, total_impulse_ns=30000.0), 'burn_time_s', 10.0),
    (dict(burn_time_s=10.0, total_impulse_ns=30000.0), 'thrust_n', 3000.0)])
def test_third_quantity_is_solved(verilen, turetilen, deger):
    q = {k: v for k, v in TAM.items() if k not in ('thrust_n', 'burn_time_s')}
    r = parse_requirements({**q, **verilen})
    assert getattr(r, turetilen) == pytest.approx(deger, rel=1e-15)
    assert r.derived == (turetilen,)


@pytest.mark.parametrize('degisim,beklenen', [
    (dict(burn_time_s=KALDIR), ('burn_time_s', 'missing_required')),
    (dict(ambient_pressure_bar=KALDIR),
     ('ambient_pressure_bar', 'missing_required')),
    (dict(safety_factor=KALDIR), ('safety_factor', 'missing_required')),
    (dict(motor_classes=KALDIR), ('motor_classes', 'missing_required')),
    (dict(propellants=KALDIR), ('propellants', 'missing_required')),
    (dict(motor_classes=['liquid'], propellants=['lox/rp1']),
     ('liquid_combustion_efficiency_pct', 'missing_required')),
    (dict(total_impulse_ns=50000.0), ('total_impulse_ns', 'contradicts')),
    (dict(mission=GOREV), ('mission', 'contradicts')),
    (dict(propellants=['lox/rp1']), ('propellants', 'contradicts')),
    (dict(propellants=['n2o/htpb', 'kndx']),
     ('motor_classes', 'contradicts')),
    (dict(max_dry_mass_kg=20.0, max_loaded_mass_kg=10.0),
     ('max_dry_mass_kg', 'contradicts')),
    (dict(propellants=['n2o/unobtainium']), ('propellants', 'unknown_value')),
    (dict(motor_classes=['nuclear']), ('motor_classes', 'unknown_value')),
    (dict(safety_factor=0.5), ('safety_factor', 'out_of_band')),
    (dict(thrust_n=-1.0), ('thrust_n', 'out_of_band')),
    (dict(thrust_n=0), ('thrust_n', 'out_of_band')),
    (dict(thrust_n='3000'), ('thrust_n', 'not_a_number')),
    (dict(thrust_n=True), ('thrust_n', 'not_a_number')),
    (dict(thrust_n=float('nan')), ('thrust_n', 'out_of_band')),
    (dict(trust_n=3000.0), ('trust_n', 'unknown_field')),
    (dict(accept_not_evaluated=['no.such']),
     ('accept_not_evaluated', 'unknown_value')),
])
def test_bad_requirement_is_refused_by_name(degisim, beklenen):
    assert beklenen in _red(**degisim)


@pytest.mark.parametrize('alan', MISSION_FIELDS)
def test_every_missing_mission_field_is_named(alan):
    q = {k: v for k, v in TAM.items() if k not in ('thrust_n', 'burn_time_s')}
    g = {k: v for k, v in GOREV.items() if k != alan}
    with pytest.raises(RequirementRejected) as e:
        parse_requirements({**q, 'mission': g})
    assert (f'mission.{alan}', 'missing_required') in {
        (p['field'], p['reason']) for p in e.value.problems}


def test_mission_contradictions_are_named():
    q = {k: v for k, v in TAM.items() if k not in ('thrust_n', 'burn_time_s')}
    with pytest.raises(RequirementRejected) as e:
        parse_requirements({**q, 'mission': dict(
            GOREV, apogee_m=500.0, launch_altitude_m=1000.0)})
    assert e.value.problems[0]['field'] == 'mission.apogee_m'
    with pytest.raises(RequirementRejected) as e:
        parse_requirements({**q, 'mission': GOREV,
                            'max_outer_diameter_m': 0.1})
    assert e.value.problems[0]['field'] == 'mission.body_diameter_m'
    with pytest.raises(RequirementRejected) as e:
        parse_requirements({**q, 'mission': dict(
            GOREV, min_liftoff_thrust_to_weight=20.0)})
    assert e.value.problems[0]['field'] == \
        'mission.min_liftoff_thrust_to_weight'


def test_all_problems_are_reported_together():
    with pytest.raises(RequirementRejected) as e:
        parse_requirements({})
    alanlar = {p['field'] for p in e.value.problems}
    assert {'thrust_n', 'burn_time_s', 'total_impulse_ns', 'safety_factor',
            'ambient_pressure_bar', 'motor_classes',
            'propellants'} <= alanlar


# --- Düzlemsel uçuş ---------------------------------------------------------

def _arac(thrust, t_b, m_p, m_dead):
    return {'thrust_n': thrust, 'burn_time_s': t_b,
            'total_impulse_ns': thrust * t_b, 'propellant_burned_kg': m_p,
            'dead_mass_kg': m_dead, 'diameter_m': 0.2,
            'nozzle_exit_area_m2': None, 'thrust_reference_pressure_pa': None}


def test_drag_free_vertical_flight_matches_closed_form():
    g = Mission(**dict(GOREV, drag_coefficient=0.0,
                       launch_elevation_deg=90.0, rail_length_m=0.0))
    f, tb, mp, md = 9000.0, 12.0, 45.0, 15.0
    m0 = 10.0 + 20.0 + md + mp
    mf = m0 - mp
    ve = f * tb / mp
    vb = ve * math.log(m0 / mf) - G_0 * tb
    hb = ve * tb * (1.0 - mf / mp * math.log(m0 / mf)) - 0.5 * G_0 * tb ** 2
    # Çözücüde g irtifayla azalır (ters kare); süzülme enerji bağıntısı:
    # v²/2 = g0·R²·(1/(R+hb) − 1/(R+h)). Sabit g ile elle hesap 129 973 m
    # verir (%2,1 kısa); ilk yazılan beklenti buydu ve yanlıştı.
    kapali = 1.0 / (1.0 / (R_E + hb) - vb ** 2 / (2.0 * G_0 * R_E ** 2)) - R_E
    h = fly(g, _arac(f, tb, mp, md))
    assert h['status'] == 'ok'
    assert h['apogee_m'] == pytest.approx(kapali, rel=5e-3)


def test_required_impulse_reaches_the_target():
    g = Mission(**GOREV)
    a = _arac(6000.0, 10.0, 26.0, 13.0)
    s = required_impulse(g, a, 6.0)
    assert s['status'] == 'ok'
    h = fly(g, scaled_vehicle(a, s['total_impulse_ns'], g, 6.0))['apogee_m']
    assert h == pytest.approx(GOREV['apogee_m'], rel=2e-3)


def test_unreachable_apogee_is_not_converged_with_reason():
    g = Mission(**dict(GOREV, apogee_m=190000.0))
    a = _arac(6000.0, 10.0, 40.0, 60.0)      # kütle oranı yetmez
    s = required_impulse(g, a, 6.0)
    assert s['status'] == 'not_converged'
    assert s['total_impulse_ns'] is None and 'out of reach' in s['reason']


def test_scaling_keeps_isp_and_mass_ratio():
    g = Mission(**GOREV)
    a = _arac(6000.0, 10.0, 26.0, 13.0)
    b = scaled_vehicle(a, 120000.0, g, 6.0)
    assert b['total_impulse_ns'] / b['propellant_burned_kg'] == pytest.approx(
        a['total_impulse_ns'] / a['propellant_burned_kg'], rel=1e-12)
    m0 = 30.0 + b['dead_mass_kg'] + b['propellant_burned_kg']
    assert b['thrust_n'] == pytest.approx(6.0 * m0 * G_0, rel=1e-12)
