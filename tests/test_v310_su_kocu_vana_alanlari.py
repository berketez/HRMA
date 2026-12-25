"""/api/water-hammer dört basınç düşümünü okur (E8, 23 Ara 2026).

Yanıtın uyarısı bu alanları istiyordu, uç okumuyordu: gönderilse de tam
Joukowsky artışı kalıyordu.
"""
import pytest

from tests.support.sayi_kahinleri import vana_kapanma_tepesi

HAT = {'fluid': 'water', 'line_length_m': 20.0, 'line_id_mm': 25.0,
       'wall_thickness_mm': 2.0, 'working_pressure_bar': 20.0,
       'flow_velocity_m_s': 5.0, 'valve_closure_time_ms': 50.0,
       'pipe_material': 'ss_304'}
DUSUM = {'line_pressure_drop_bar': 1.5, 'valve_pressure_drop_bar': 2.0,
         'downstream_pressure_drop_bar': 4.0, 'chamber_pressure_bar': 12.5}


@pytest.fixture(scope='module')
def client():
    from hrma.app import app
    app.config['TESTING'] = True
    return app.test_client()


def test_dort_dusum_orifis_yasasina_girer(client):
    w = client.post('/api/water-hammer', json={**HAT, **DUSUM})
    assert w.status_code == 200, w.get_data(as_text=True)[:300]
    w = w.get_json()['water_hammer']
    beklenen = vana_kapanma_tepesi(
        w['fluid_properties']['density_kg_m3'], w['wave_speed_m_s'], 5.0,
        20.0, 0.050, *(1e5 * v for v in DUSUM.values())) / 1e5
    assert w['applied_pressure_rise_bar'] == pytest.approx(beklenen, rel=1e-9)
    assert w['applied_pressure_rise_bar'] < w['joukowsky_pressure_rise_bar']
    assert not any('valve_pressure_drop_bar' in str(u) for u in w['warnings'])


def test_dusumsuz_istek_tam_joukowsky(client):
    w = client.post('/api/water-hammer', json=HAT).get_json()['water_hammer']
    assert w['applied_pressure_rise_bar'] == pytest.approx(
        w['joukowsky_pressure_rise_bar'], rel=1e-12)


def test_yarim_takim_adiyla_reddedilir(client):
    r = client.post('/api/water-hammer', json={
        **HAT, 'valve_pressure_drop_bar': 2.0})
    assert r.status_code == 400
    assert 'chamber_pressure_bar' in r.get_json()['error']
