# -*- coding: utf-8 -*-
"""POST /api/liner-life: astarın iki satırlık hükmü (3.1.0, A8)."""
import pytest

from hrma.app import app
from tests.test_example_projects import HEADERS


@pytest.fixture(scope='module')
def istemci():
    return app.test_client()


@pytest.fixture(scope='module')
def motor(istemci):
    from tests.test_v301_kabul import basarili_hesap
    return basarili_hesap(istemci, 'liquid')[1]


def _gonder(istemci, govde):
    r = istemci.post('/api/liner-life', headers=HEADERS, json=govde)
    return r.status_code, r.get_json()


def test_girdi_yoksa_adiyla_ret(istemci):
    kod, y = _gonder(istemci, {})
    assert kod == 422 and y['missing_fields'] == ['motor_data']


@pytest.mark.parametrize('alan, deger', [
    ('ignition_ramp_s', 0), ('shutdown_ramp_s', 'uzun'),
    ('cold_temperature_k', -5), ('required_cycles', 0)])
def test_gecersiz_cevrim_girdisi_adiyla_ret(istemci, alan, deger):
    kod, y = _gonder(istemci, {'motor_data': {}, alan: deger})
    assert kod == 422 and y['invalid_fields'] == [alan]


def test_motor_satiri_kosana_kadar_degerlendirilmedi_der(motor):
    a = next(k for k in motor['structural_analysis']['chamber_structure'][
        'wall_layers'] if k['role'] == 'liner')
    assert a['verdict_scope'] == 'pressure_strength'
    assert a['cycle_life']['verdict'] == 'not_evaluated'
    assert a['cycle_life']['endpoint'] == '/api/liner-life'


def test_ornek_motorda_omur_araligi_ve_varsayimlar(istemci, motor):
    kod, y = _gonder(istemci, {'motor_data': motor})
    assert kod == 200, y
    o = y['cycle_life']
    # Gereken ateşleme sayısı verilmedi: hüküm yok, aralık bildirilir.
    assert o['verdict'] == 'reported' and o['required_cycles'] is None
    assert 0 < o['cycles_low'] < o['cycles_high']
    assert o['fatigue_status'] == 'analog_only'      # alaşımın kendi tablosu yok
    assert y['assumptions']
