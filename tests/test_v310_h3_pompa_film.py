"""H3 bağımsız denetim: film debisi pompadan ve hattan geçer; pompa eğrisi eksi basma yüksekliği çizmez."""
import pytest

S = dict(motor_name='T', combustion_efficiency=97, contraction_ratio=4, characteristic_length=1.1, safety_factor=2.5,
         chamber_material='cucrzr', injector_type='impinging')


@pytest.fixture(scope='module')
def istemci():
    from hrma.app import app
    return app.test_client()


def test_film_debisi_pompada(istemci):
    y = istemci.post('/calculate_liquid', json=dict(
        S, fuel_type='rp1', oxidizer_type='lox', thrust=10000, chamber_pressure=50, mixture_ratio=2.3,
        nozzle_expansion_ratio=8, feed_pressure=75, engine_cycle='pressure_fed', cooling_type='film_cooling',
        film_cooling_percent=8, max_burn_duration=60)).get_json()
    # T3/2'den beri pompa ve hat filmi taşır: uyarı yok, kartın yakıtı = besleme debisi.
    assert 'warn.liquid.film_flow_not_in_pumps' not in {w['code'] for w in y['input_warnings']}
    m = y['feed_system']['mass_flow_rates']
    assert m['fuel'] == pytest.approx(y['fuel_flow'], rel=1e-9)
    assert m['fuel_film_and_dump'] == pytest.approx(m['fuel_core'] * 0.08 / 0.92, rel=1e-9)


def test_pompa_egrisi_sifirin_altina_inmez(istemci):
    # 3.1.0: MMH ile genleşmeli çevrim artık reddediliyor; aynı pompa gaz jeneratöründe.
    y = istemci.post('/calculate_liquid', json=dict(
        S, fuel_type='mmh', oxidizer_type='n2o4', thrust=58440, chamber_pressure=14.89, mixture_ratio=1.7,
        nozzle_expansion_ratio=5.56, feed_pressure=22.34, engine_cycle='gas_generator', cooling_type='regenerative',
        max_burn_duration=23.2)).get_json()
    p = y['detailed_feed_system']['turbopump_analysis']['fuel_pump']
    h, q = p['head_curve'], p['flow_range']
    assert len(h) == len(q) == len(p['efficiency_curve']) == len(p['power_curve'])
    assert min(h) > 0.0 and max(q) > p['design_flow_rate']      # tasarım noktası eğrinin içinde
