"""H3 bağımsız denetim: film debisinin pompada olmadığı söylenir; pompa eğrisi eksi basma yüksekliği çizmez."""
import pytest

S = dict(motor_name='T', combustion_efficiency=97, contraction_ratio=4, characteristic_length=1.1, safety_factor=2.5,
         chamber_material='cucrzr', injector_type='impinging')


@pytest.fixture(scope='module')
def istemci():
    from hrma.app import app
    return app.test_client()


def test_film_debisi_pompada_yok_uyarisi(istemci):
    y = istemci.post('/calculate_liquid', json=dict(
        S, fuel_type='rp1', oxidizer_type='lox', thrust=10000, chamber_pressure=50, mixture_ratio=2.3,
        nozzle_expansion_ratio=8, feed_pressure=75, engine_cycle='pressure_fed', cooling_type='film_cooling',
        film_cooling_percent=8, max_burn_duration=60)).get_json()
    u = [w for w in y['input_warnings'] if w['code'] == 'warn.liquid.film_flow_not_in_pumps']
    assert len(u) == 1
    # %8, TOPLAM yakıtın payıdır: film = çekirdek x 0,08 / 0,92.
    cekirdek = y['feed_system']['mass_flow_rates']['fuel']
    assert u[0]['params'] == {'film_kg_s': round(cekirdek * 0.08 / 0.92, 4), 'pct': 8.0}


def test_pompa_egrisi_sifirin_altina_inmez(istemci):
    y = istemci.post('/calculate_liquid', json=dict(
        S, fuel_type='mmh', oxidizer_type='n2o4', thrust=58440, chamber_pressure=14.89, mixture_ratio=1.7,
        nozzle_expansion_ratio=5.56, feed_pressure=22.34, engine_cycle='expander', cooling_type='regenerative',
        max_burn_duration=23.2)).get_json()
    p = y['detailed_feed_system']['turbopump_analysis']['fuel_pump']
    h, q = p['head_curve'], p['flow_range']
    assert len(h) == len(q) == len(p['efficiency_curve']) == len(p['power_curve'])
    assert min(h) > 0.0 and max(q) > p['design_flow_rate']      # tasarım noktası eğrinin içinde
