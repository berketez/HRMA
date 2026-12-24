"""3.1.0 (H9) — 6-DOF ucu kütle varsaymaz; motor hesabı uçuşun ölçülerini taşır.

Bağımsız beklenti: motorun kuru kütlesi ``/calculate`` yanıtının kendi
dökümünden toplanır, uçuşun kullandığı sayıyla karşılaştırılır.
"""
import contextlib
import io
import json
import pathlib

import pytest

from hrma.analysis import flight_vehicle as fv

KOK = pathlib.Path(__file__).resolve().parents[1]
UC = '/api/six-dof-analysis'
ARAC = {'body_diameter': 0.25, 'body_length': 3.0, 'nose_length': 0.5,
        'nose_type': 'ogive', 'cd0': 0.5, 'fin_count': 4,
        'fin_root_chord': 0.2, 'fin_tip_chord': 0.1, 'fin_span': 0.15,
        'fin_sweep': 0.08, 'thrust': 3000.0, 'burn_time': 8.0,
        't_max': 200.0}


@pytest.fixture(scope='module')
def istemci():
    from hrma.app import app
    return app.test_client()


def _post(istemci, uc, govde):
    with contextlib.redirect_stdout(io.StringIO()):
        r = istemci.post(uc, json=govde)
    return r.status_code, r.get_json()


@pytest.mark.parametrize('eksik', [('dry_mass',), ('propellant_mass',),
                                   ('dry_mass', 'propellant_mass')])
def test_bilinmeyen_kutle_adiyla_reddedilir(istemci, eksik):
    g = dict(ARAC, dry_mass=40.0, propellant_mass=12.0)
    for a in eksik:
        g.pop(a)
    kod, y = _post(istemci, UC, g)
    assert kod == 422 and y['error'] == 'missing_fields'
    assert y['missing_fields'] == list(eksik)
    assert [k['field'] for k in y['invalid_fields']] == list(eksik)
    assert 'summary' not in y


def test_motor_kutlesi_biliniyorsa_yalniz_motor_ucar(istemci):
    motor = 37.25
    kod, y = _post(istemci, UC, dict(
        ARAC, propellant_mass=12.0, engine_flying_dry_mass_kg=motor))
    assert kod == 200
    b = y['vehicle_mass']
    assert b['status'] == 'engine_only' and b['flown_dry_mass_kg'] == motor
    assert b['label'].startswith('engine only, no airframe')
    kayit = {k['field']: k for k in y['defaults_applied']}
    assert kayit['dry_mass']['value'] == motor
    assert kayit['dry_mass']['reason'] == 'engine_only'
    # aynı kütle elle verilince uçuş bit aynı
    _k, e = _post(istemci, UC, dict(
        ARAC, propellant_mass=12.0, engine_flying_dry_mass_kg=motor,
        dry_mass=motor))
    assert e['summary'] == y['summary'] and e['series'] == y['series']


@pytest.fixture(scope='module')
def hibrit(istemci):
    kod, y = _post(istemci, '/calculate', dict(
        fuel_type='htpb', oxidizer_type='n2o', thrust=1000, burn_time=10,
        chamber_pressure=20, of_ratio=6, include_plots=False))
    assert kod == 200
    return y


def test_yerlesimden_gelen_motor_kutlesi_ve_itici(istemci, hibrit):
    v = fv.normalize('hybrid', hibrit, assembly=True)
    m = hibrit['motor']
    w = m['structural_analysis']['weight_analysis']
    kalan = v['flight_thrust']['propellant_residual_kg']
    beklenen = (sum(p['mass_kg'] for p in w['drawn_assembly']['parts'])
                + w['oxidizer_tank_weight'] + kalan)
    d = v['airframe_resolved']
    kod, y = _post(istemci, UC, dict(
        ARAC, body_diameter=d['body_diameter_m'],
        # Toplam boyu sayfa kurar: burnun arkası + burun. Burada eskiden boş
        # olan ``body_length_m`` gidiyor, uç 2,0 m'lik yedek gövdeyi uçuruyordu.
        body_length=d['length_behind_nose_m'] + d['nose_length_m'],
        nose_length=d['nose_length_m'],
        mass_layout=d['mass_layout'], thrust=None, burn_time=None,
        thrust_curve=v['thrust_curve']))
    assert kod == 200, y
    b = y['vehicle_mass']
    assert b['flown_dry_mass_kg'] == pytest.approx(beklenen, rel=1e-9)
    assert b['status'] == 'engine_only'
    alan = {k['field']: k['value'] for k in y['defaults_applied']}
    assert alan['propellant_mass'] == pytest.approx(
        v['flight_thrust']['propellant_consumed_kg'], rel=1e-9)


@pytest.mark.parametrize('tur', ['hybrid', 'solid'])
def test_ucus_montaji_ikinci_kez_kurmaz(istemci, hibrit, tur, monkeypatch):
    """Yayımlanan istasyonlar, yanıttan yeniden kurulan montajla bit aynı ve
    uçuş aracı kurulurken montaj hiç kurulmaz."""
    from hrma.export import assembly_envelope as ae
    if tur == 'hybrid':
        y, eng = hibrit, hibrit['motor']
        blok = eng['structural_analysis']['weight_analysis']['drawn_assembly']
    else:
        kod, y = _post(istemci, '/calculate_solid', dict(
            propellant_type='kndx', grain_type='bates', chamber_pressure=40,
            chamber_diameter=75, grain_length=330, core_diameter=25,
            expansion_ratio=6))
        assert kod == 200
        eng = y
        blok = y['design_summary']['masses']['inert_breakdown']
    q = ae.computed_stations(json.loads(json.dumps(eng)), tur)
    assert q['status'] == 'computed'
    for k in ('envelope_diameter_mm', 'envelope_part', 'aft_end_mm',
              'center_of_gravity_mm', 'drawn_dry_mass_kg',
              'propellant_cg_mm'):
        assert blok[k] == q[k], k
    monkeypatch.setattr(ae, 'computed_stations', lambda *a: pytest.fail(
        'the assembly was built again for the flight'))
    v = fv.normalize(tur, y, assembly=True)
    assert v['engine_od_m'] == blok['envelope_diameter_mm'] / 1000.0
    assert v['engine_stations']['grain_cg_from_tail_m'] is not None
