# -*- coding: utf-8 -*-
"""V310/G2 — oksitleyici pompası devri uçuş uygulamasının NPSH'siyle (D1, D2)."""
import pytest

#: Yayımlanan pompa devirleri: NASA SP-8107 (1974) Tablo I.
YAYIMLANAN = {
    'H-1': (6680.0, dict(fuel_type='rp1', oxidizer_type='lox',
                         engine_cycle='gas_generator', thrust=911886,
                         chamber_pressure=48.0, mixture_ratio=2.23,
                         nozzle_expansion_ratio=8)),
}
ESKI = {'H-1': 1423.11}     # yama öncesi HRMA (engine_mass_records.json)


@pytest.fixture(scope='module')
def istemci():
    from hrma.app import app
    return app.test_client()


def pompa(y, k='oxidizer_pump'):
    return y['detailed_feed_system']['turbopump_analysis'][k]


@pytest.mark.parametrize('ad', sorted(YAYIMLANAN))
def test_yayimlanan_devire_yaklasir(istemci, ad):
    yayim, govde = YAYIMLANAN[ad]
    y = istemci.post('/calculate_liquid', json=govde).get_json()
    n = pompa(y)['rotational_speed']
    assert ESKI[ad] < n < yayim
    assert n / yayim > 0.5


def test_mil_yeni_devirde_kritik_devrin_altinda(istemci):
    y = istemci.post('/calculate_liquid', json=dict(
        fuel_type='rp1', oxidizer_type='lox', engine_cycle='gas_generator',
        thrust=25000, chamber_pressure=50, mixture_ratio=2.3,
        nozzle_expansion_ratio=8)).get_json()
    r = istemci.post('/api/turbopump-design',
                     json={'motor_data': y, 'motor_type': 'liquid'})
    assert r.status_code == 200
    k = r.get_json()['pumps']['ox']['critical_speed']
    assert k['operating_rpm'] == pytest.approx(
        pompa(y)['rotational_speed'], rel=1e-9)
    # SP-8110 §3.5.1.2: çalışma devri ilk kritiğin %80'inin altında
    assert k['first_rpm'] / k['operating_rpm'] >= 1.25
    assert k['verdict'] == 'subcritical'
