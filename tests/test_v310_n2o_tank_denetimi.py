"""POST /api/n2o-tank-check: denge dışı N₂O tankı, istek üzerine (3.1.0, E7).

Uç, ekrandaki motorun aynısını çözer (ayrışırsa sayı yok), C9'un denge dışı
bloğunu yayımlar ve süreyi ölçer. ``/calculate`` bu bloğu taşımaz.
Ölçütler: docs/scofield/raw/OH/V310/n2o-oneri-kati-girdi/OLCUT.md (N1-N4).
"""
import json
import pathlib

import pytest

HEADERS = {'X-Requested-With': 'HRMA'}
UC = '/api/n2o-tank-check'
GOVDE = json.loads((pathlib.Path(__file__).parent
                    / 'ui/veri/govde_hybrid.json').read_text('utf-8'))
KIMLIK = ('tank_volume_m3', 'burn_duration_s', 'total_impulse_Ns')


@pytest.fixture(scope='module')
def istemci():
    from hrma.app import app
    return app.test_client()


@pytest.fixture(scope='module')
def bosalma(istemci):
    y = istemci.post('/calculate', json=GOVDE, headers=HEADERS)
    assert y.status_code == 200
    return y.get_json()['motor']['tank_blowdown']


@pytest.fixture(scope='module')
def yayin(bosalma):
    return {k: bosalma[k] for k in KIMLIK}


@pytest.fixture(scope='module')
def cevap(istemci, yayin):
    y = istemci.post(UC, headers=HEADERS,
                     json=dict(GOVDE, published_tank_blowdown=yayin))
    assert y.status_code == 200, y.get_json()
    return y.get_json()


def test_ana_hesap_bu_blogu_tasimaz(bosalma):
    assert 'nonequilibrium' not in bosalma


def test_ekrandaki_motorun_aynisi_cozulur(cevap, bosalma):
    assert cevap['status'] == 'ok'
    assert cevap['published_motor_status'] == 'same_motor'
    for k in KIMLIK:
        assert cevap['motor'][k] == pytest.approx(bosalma[k], rel=1e-9), k


def test_blok_denge_disi_ve_bant_tutarli(cevap):
    q = cevap['nonequilibrium']
    assert cevap['role'] == q['role'] == 'advisory'
    assert q['total_impulse_min_n_s'] < q['total_impulse_n_s'] \
        <= q['total_impulse_max_n_s'] < q['equilibrium_total_impulse_n_s']
    assert [b['residual_liquid_fraction'] for b in q['residual_liquid_band']] \
        == [0.076, 0.213]
    assert q['pressure_dip_bar'] > 1.0
    assert 0.0 < q['early_impulse_loss_fraction'] < 0.2
    assert abs(q['mass_closure']) < 1e-6 and abs(q['energy_closure']) < 1e-6
    n = len(q['time_s'])
    assert n > 50 and all(len(q[k]) == n for k in (
        'tank_pressure_bar', 'thrust_n', 'mdot_ox_kg_s', 'phase'))
    assert [w['code'] for w in cevap['warnings']] == [
        'n2o_tank.residual_liquid_unknown']


def test_sure_olculmus(cevap):
    t = cevap['timing']
    assert t['motor_solution_s'] > 0.5 and t['tank_solution_s'] > 0.2
    assert t['elapsed_s'] == pytest.approx(
        t['motor_solution_s'] + t['tank_solution_s'], rel=1e-9)


def test_ekrandaki_motor_degilse_sayi_yok(istemci, yayin):
    y = istemci.post(UC, headers=HEADERS, json=dict(
        GOVDE, published_tank_blowdown=dict(
            yayin, total_impulse_Ns=yayin['total_impulse_Ns'] * (1 + 1e-6))))
    g = y.get_json()
    assert y.status_code == 409
    assert g['error'] == 'motor_result_mismatch' and g['status'] == 'rejected'
    assert g['nonequilibrium'] is None
    assert [f['field'] for f in g['invalid_fields']] == [
        'published_tank_blowdown.total_impulse_Ns']


def test_eksik_kimlik_ayni_motor_sayilmaz(istemci):
    y = istemci.post(UC, headers=HEADERS,
                     json=dict(GOVDE, published_tank_blowdown={}))
    assert y.status_code == 409
    assert y.get_json()['nonequilibrium'] is None


def test_yukari_agiz_daha_cok_sivi_birakir(istemci, cevap):
    y = istemci.post(UC, headers=HEADERS,
                     json=dict(GOVDE, outlet_height_m=0.1)).get_json()
    a, b = cevap['nonequilibrium'], y['nonequilibrium']
    assert y['published_motor_status'] == 'not_given'
    assert b['outlet_height_m'] == 0.1
    assert b['residual_liquid_fraction'] > a['residual_liquid_fraction']
    assert b['total_impulse_n_s'] < a['total_impulse_n_s']


@pytest.mark.parametrize('deger,neden', [
    (-0.1, 'must_not_be_negative'), ('abc', 'not_a_number'),
    (True, 'not_a_number'), (9.0, 'above_initial_liquid_surface')])
def test_gecersiz_agiz_yuksekligi_adiyla(istemci, deger, neden):
    y = istemci.post(UC, headers=HEADERS,
                     json=dict(GOVDE, outlet_height_m=deger))
    g = y.get_json()
    assert y.status_code == 422
    f = g['invalid_fields'][0]
    assert (f['field'], f['reason']) == ('outlet_height_m', neden)
    assert 'nonequilibrium' not in g


@pytest.mark.parametrize('ek', [
    {'oxidizer_type': 'lox', 'oxidizer_temp': 90},
    {'tank_pressure_source': 'user', 'tank_pressure': 70}])
def test_kendinden_basincli_n2o_degilse_neden_var_sayi_yok(istemci, ek):
    y = istemci.post(UC, headers=HEADERS, json=dict(GOVDE, **ek))
    g = y.get_json()
    assert y.status_code == 200
    assert g['status'] == 'not_evaluated' and g['nonequilibrium'] is None
    assert g['reason_code'] == 'no_self_pressurised_n2o_tank' and g['basis']


@pytest.mark.parametrize('govde,kod', [
    ({}, 400), ({'motor_type': 'solid'}, 422)])
def test_eksik_ya_da_baska_motor_reddedilir(istemci, govde, kod):
    y = istemci.post(UC, headers=HEADERS, json=govde)
    assert y.status_code == kod
    assert y.get_json()['invalid_fields']
