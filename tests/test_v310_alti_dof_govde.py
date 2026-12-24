"""6-DOF ucu gövdenin çapını ve boyunu varsaymaz (3.1.0, T9).

Eskiden alan yokken Ø0,1 m ve 2,0 m'lik yedek gövde uçuyor, kararlılık hükmü
çekiliyor ama o gövdenin tepesi yayımlanıyordu.
"""
import pytest

UC = '/api/six-dof-analysis'
ARAC = {'body_diameter': 0.15, 'body_length': 2.4, 'nose_length': 0.4,
        'nose_type': 'ogive', 'fin_count': 4, 'fin_root_chord': 0.2,
        'fin_tip_chord': 0.1, 'fin_span': 0.12, 'fin_sweep': 0.08,
        'dry_mass': 18.0, 'propellant_mass': 6.0, 'thrust': 2500.0,
        'burn_time': 4.0, 'cd0': 0.45, 'rail_length': 5.0}


@pytest.fixture(scope='module')
def istemci():
    from hrma.app import app
    return app.test_client()


@pytest.mark.parametrize('eksik', [['body_diameter'], ['body_length'],
                                   ['body_diameter', 'body_length']])
def test_body_size_is_asked_for_not_assumed(istemci, eksik):
    r = istemci.post(UC, json={k: v for k, v in ARAC.items()
                               if k not in eksik})
    y = r.get_json()
    assert r.status_code == 422 and y['missing_fields'] == eksik
    assert [k['unit'] for k in y['invalid_fields']] == ['m'] * len(eksik)
    assert 'summary' not in y and 'series' not in y


def test_missing_mass_is_named_in_the_same_answer(istemci):
    y = istemci.post(UC, json={'thrust': 2500.0, 'burn_time': 4.0}).get_json()
    assert y['missing_fields'] == ['body_diameter', 'body_length', 'dry_mass',
                                   'propellant_mass']


def test_described_vehicle_still_flies(istemci):
    y = istemci.post(UC, json=ARAC).get_json()
    assert y['status'] == 'success' and y['summary']['apogee'] > 0
    beyan = {k['field'] for k in y.get('defaults_applied') or []}
    assert not beyan & {'body_diameter', 'body_length'}
