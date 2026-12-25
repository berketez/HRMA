"""Yanmalı akış işi: girdi kapısı, yakınsama hükmü, kapanışlar, uçlar.

Ölçütler: docs/scofield/raw/OH/V310/ekran-yanma/OLCUT.md (U1–U10). Gerçek koşu
isteyen sınamalar yerel çekirdek (``hrma_cfd_native``) yoksa atlanır.
"""
import json
import math
import time

import numpy as np
import pytest

from hrma.cfd_native import available
from hrma.cfd_native import reactive as rx

CEKIRDEK = pytest.mark.skipif(not available('cfd'),
                              reason='hrma_cfd_native yüklü değil')
#: Örnek hibrit motor (Example Hybrid N2O-HTPB 3kN yanıtından)
PORT = {'case': 'hybrid_port', 'level': 'coarse', 'fuel': 'htpb',
        'oxidizer': 'n2o', 'port_count': 1, 'chamber_pressure_pa': 3.0e6,
        'port_diameter_m': 0.0797964856078614,
        'grain_length_m': 0.66275624585405,
        'oxidizer_mass_flow_kg_s': 1.250251600669944,
        'oxidizer_inlet_temperature_k': 700.0,
        'regression_law': {'law': 'r = a * G_ox^n', 'a_si': 6.399e-05,
                           'n': 0.554, 'citation': None, 'origin': 'request'}}


# --------------------------------------------------------------- U8: girdi kapısı
@pytest.mark.parametrize('degis,kod,alan', [
    ({'fuel': 'paraffin'}, 'fuel_not_supported', 'fuel'),
    ({'fuel': None}, 'fuel_not_supported', 'fuel'),
    ({'oxidizer': 'lox'}, 'oxidizer_not_supported', 'oxidizer'),
    ({'port_count': 4}, 'multi_port', 'port_count'),
    ({'port_count': None}, 'missing_input', 'port_count'),
    ({'port_diameter_m': None}, 'missing_input', 'port_diameter_m'),
    ({'port_diameter_m': 'x'}, 'invalid_input', 'port_diameter_m'),
    ({'grain_length_m': True}, 'invalid_input', 'grain_length_m'),
    ({'grain_length_m': float('nan')}, 'out_of_range', 'grain_length_m'),
    ({'chamber_pressure_pa': 1.0e8}, 'out_of_range', 'chamber_pressure_pa'),
    ({'oxidizer_mass_flow_kg_s': 10.0}, 'out_of_range',
     'oxidizer_mass_flow_kg_s'),
    ({'oxidizer_inlet_temperature_k': 300.0}, 'out_of_range',
     'oxidizer_inlet_temperature_k'),
    ({'level': 'ultra'}, 'invalid_input', 'level'),
    ({'case': 'solid_grain'}, 'invalid_input', 'case'),
])
def test_girdi_adli_ret(degis, kod, alan):
    with pytest.raises(rx.RunRefused) as h:
        rx.parse({**PORT, **degis})
    assert (h.value.code, h.value.field) == (kod, alan)


def test_eleman_prandtl_araligi():
    e = {'case': 'reference_element'}
    assert rx.parse(e)['turbulent_prandtl'] == 0.9
    assert rx.parse({**e, 'turbulent_prandtl': 0.6})['turbulent_prandtl'] == 0.6
    with pytest.raises(rx.RunRefused):
        rx.parse({**e, 'turbulent_prandtl': 0.3})


def test_cekirdek_yoksa_adli_ret_ve_iki_dilde_neden(monkeypatch):
    def yok(core='cfd'):
        raise rx.NotAvailable('cfd', 'not_installed', 'Türkçe neden', 'reason')
    monkeypatch.setattr(rx, 'load', yok)
    y = rx.run(PORT)
    assert y['status'] == 'rejected'
    assert y['refused']['code'] == 'native_core_not_installed'
    assert y['refused']['reasons'] == {'tr': 'Türkçe neden', 'en': 'reason'}


# ------------------------------------------------------------ U6: yakınsama hükmü
def _gecmis(n=40, son=(), **sabit):
    g = [{'step': 200 * (i + 1), 'mass': 1e-3, 'element': 2e-3,
          'element_name': 'C', 'energy': 1e-3, 'wall_heat_w_m2': 5e5,
          'blowing_gap': 1e-2, **sabit} for i in range(n)]
    for ad, deger, yer in son:
        g[yer][ad] = deger
    return g


@pytest.mark.parametrize('son,ok', [
    ((), True),
    ((('mass', -1.1e-2, -1),), False),
    ((('mass', -1.1e-2, -10),), False),          # tutuş kesintisiz olmalı
    ((('mass', -1.1e-2, -11),), True),
    ((('element', 1.2e-2, -3),), False),
    ((('energy', 2.1e-2, -1),), False),
    ((('wall_heat_w_m2', 5.2e5, -5),), False),
    ((('blowing_gap', 6e-2, -1),), False),
])
def test_hukum_dort_sinir_on_dilim(son, ok):
    assert rx.judge(_gecmis(son=son), 1500)[0] is ok


def test_hukum_erken_ve_kisa_kosu_yakinsamis_sayilmaz():
    assert not rx.judge(_gecmis(n=7), 1500)[0]        # adım yetmez
    assert not rx.judge(_gecmis(n=9), 0)[0]           # on dilim yok
    t = rx.judge(_gecmis(n=9), 0)[1]
    assert not t['mass']['met'] and t['mass']['limit'] == 1e-2


class _Sahte:
    """İki tür (A: yakıt, B: ürün), tek öğe; elle hesaplanan kapanış."""
    class gas:
        element_mass = np.array([[1.0, 1.0]])
        elements = ['C']
        h_reference = np.array([1000.0, 0.0])


def test_kapanis_isaretleri_ve_olcekleri():
    # giren 2 kg/s A; duvardan 1 kg/s A üflenir (dışa −1); çıkan 2,97 kg/s B
    y = rx.closures(_Sahte, {
        'flux_in': np.array([2.0, 0, 0, 2000.0, 2.0, 0.0]),
        'flux_wall': np.array([-1.0, 0, 0, -1000.0, -1.0, 0.0]),
        'flux_out': np.array([2.97, 0, 0, 3030.0, 0.0, 2.97])})
    assert y['mass'] == pytest.approx((2.97 - 1.0) / 2.0 - 1.0)
    assert y['element'] == pytest.approx(-0.03 / 3.0)
    assert y['heat_release_w'] == pytest.approx(3000.0)
    assert y['energy'] == pytest.approx(30.0 / 3000.0)


# ----------------------------------------------------------- U9: doğrulama kaydı
def test_tum_hukmu_dosyadan_yoksa_degerlendirilmedi(monkeypatch, tmp_path):
    v = rx.validation('hybrid_port')
    kayit = json.loads((rx._DATA / 'sonuc' / rx.VALIDATION_RECORD).read_text(
        encoding='utf-8'))
    assert kayit['turbulans'] == rx.TURBULENCE       # hüküm ürünün modeliyle
    assert v['status'] == 'limited' and not v['applies_to_case']
    assert v['criteria_total'] == len(kayit['satirlar'])
    assert v['criteria_met'] == sum(s['tuttu'] for s in kayit['satirlar'])
    monkeypatch.setattr(rx, '_DATA', tmp_path)
    y = rx.validation('hybrid_port')
    assert y['status'] == 'not_evaluated' and y['heat_ratio'] is None


# ------------------------------------------------------------- gerçek çekirdekle
@pytest.fixture(scope='module')
def port():
    if not available('cfd'):
        pytest.skip('hrma_cfd_native yüklü değil')
    return rx.HybridPort(rx.load('cfd'), rx.parse(PORT), 'coarse')


@CEKIRDEK
def test_kayitli_alan_bu_kurulumun_da_cozumu(monkeypatch):
    """U1: A19'un türbülans modeliyle kurulunca, onun yakınsamış alanı ürün
    kurulumunda da dengede kalır (ağ, sınırlar ve üfleme aynıdır)."""
    monkeypatch.setattr(rx.HybridPort, 'turbulence', 'mixing_length_bl')
    port = rx.HybridPort(rx.load('cfd'), rx.parse(PORT), 'coarse')
    yol = rx.record_path('gercek_port_18x32_alan.npz')
    ozet = json.loads(rx.record_path('gercek_port_18x32.json').read_text(
        encoding='utf-8'))
    U, RY = port.seed(yol)
    with np.load(yol) as k:
        T, z = np.array(k['T']), np.array(k['zc'][:, 0])
    assert np.abs(port.solver.primitives(U, RY)['T'] / T - 1).max() < 1e-6
    port.before()
    d = port.solver.steady(U, RY, 40, **port.settings(0))
    k = rx.closures(port, d)
    # Satır örtük adım kaydın kalan açığını kapatır; ısı aynı kalır.
    assert abs(k['mass']) <= abs(ozet['kutle_dengesi'])
    assert abs(k['element']) <= abs(ozet['karbon_dengesi'])
    i = int(np.argmin(np.abs(z - 0.3193342)))
    assert d['wall']['q_W_m2'][i] / 1e6 == pytest.approx(
        ozet['istasyonlar'][2]['q_w_MW_m2'], rel=5e-3)


@CEKIRDEK
def test_denge_sicakligi_cantera_ile(port):
    """U10: aynı mekanizma, aynı girdi; Cantera'dan en çok 1 K."""
    pytest.importorskip('cantera')
    from tests.chemistry.cantera_bridge import cantera_solution
    g = cantera_solution(rx.PORT_MECHANISM)
    z = port.z_st
    y = z * port.fuel_Y + (1 - z) * port.ox_Y
    h = z * port.h_f + (1 - z) * port.h_o
    g.TPY = 2500.0, port.P, y
    g.HP = h, port.P
    g.equilibrate('HP')
    assert port.gas.equilibrium(h, port.P, y)[0] == pytest.approx(g.T, abs=1.0)


@pytest.fixture(scope='module')
def kosu(tmp_path_factory):
    """Örnek motorun kaba portu, gerçek koşu (çözümlemeli tahminden başlar)."""
    if not available('cfd'):
        pytest.skip('hrma_cfd_native yüklü değil')
    yol, izlem, ara = tmp_path_factory.mktemp('y') / 'alan.json', [], []

    def ilerleme(stage, done=None, total=None, detail=None):
        izlem.append((stage, done, total, detail))
        if yol.exists():
            ara.append(json.loads(yol.read_text())['converged'])
    y = rx.run(PORT, field_path=str(yol), progress=ilerleme)
    return y, izlem, ara, json.loads(yol.read_text())


def test_ornek_motor_sifirdan_yakinsar_marxman_bandinda(kosu, port):
    """U2: sıfırdan, kayıtlı alan kullanmadan; süre bütçesinin çok altında."""
    y = kosu[0]
    assert y['timing_s']['total'] < rx.TIME_BUDGET_S['hybrid_port']['coarse'] / 3
    assert y['residual'] <= 1e-2      # dengeler 1e-3'ün altında kapanır
    assert max(abs(y['closure'][k]['value']) for k in ('mass', 'element')) <= 1e-3
    assert y['status'] == 'converged', y['closure']
    assert all(s['met'] for s in y['closure'].values())
    # Bağımsız kıyas: ışınımsız Marxman bağıntısı, 0,2 m'den sonra 0,5–2 kat.
    z, q = np.array(y['wall']['z_m']), np.array(y['wall']['heat_flux_w_m2'])
    oran = (q / port.h_v / (.036 * port.G * (port.G * z / port.mu) ** -.2
                            * port.blowing_number ** .23))[z > .2]
    assert .5 <= oran.min() and oran.max() <= 2.0, oran
    t = y['temperature']
    assert t['peak_k'] == pytest.approx(3489, rel=.01)
    assert t['peak_k'] < t['equilibrium_peak_k']
    assert y['maturity'] == 'preliminary' and y['start'] == {'kind': 'analytic', 'record': None}


def test_ilerleme_cozucunun_adimi_toplam_yok(kosu):
    """U3, U5."""
    y, izlem, ara, alan = kosu
    adim = [q for q in izlem if q[0] == 'solve']
    assert [q[1] for q in adim] == [h[0] for h in y['history']]
    assert adim[-1][1] == y['steps'] == alan['step']
    assert all(q[2] is None for q in adim)
    assert ara and not any(ara) and alan['converged'] and alan['final']


YASAK = ('rdot', 'regression_rate', 'blowing', 'mdot', 'fuel_flow',
         'fuel_mass', 'gerileme')


def test_yanitta_gerileme_hizi_ve_yakit_debisi_yok(kosu, port):
    """U7: anahtar ve sayı taraması; motorun yasası adıyla durur."""
    y, _, _, alan = kosu
    q = y['wall']['heat_flux_w_m2']
    rho = 920.0
    yasak = {f'{v / port.h_v * c:.5g}' for v in q
             for c in (1.0, 1.0 / rho, 1e3 / rho)}

    def gez(o, yol=''):
        if isinstance(o, dict):
            for k, v in o.items():
                assert not any(a in k.lower() for a in YASAK), yol + k
                gez(v, f'{yol}{k}.')
        elif isinstance(o, list):
            for v in o:
                gez(v, yol)
        elif isinstance(o, float) and not yol.startswith('history'):
            assert f'{o:.5g}' not in yasak, (yol, o)
    gez({k: v for k, v in y.items()})
    assert not any(a in k for k in alan for a in YASAK)
    r = y['regression']
    assert r['published'] is False and r['motor_law']['law'].startswith('r = a')
    assert r['motor_law']['a_si'] == 6.399e-05


@CEKIRDEK
def test_butce_dolunca_yakinsamadi_ve_sayi_yok(tmp_path):
    yol = tmp_path / 'a.json'
    y = rx.run({**PORT, 'port_diameter_m': .06, 'grain_length_m': .4,
                'oxidizer_mass_flow_kg_s': .8}, field_path=str(yol),
               time_budget_s=1e-3)
    assert y['status'] == 'not_converged'
    assert (y['temperature'], y['wall'], y['flame']) == (None, None, None)
    alan = json.loads(yol.read_text())
    assert alan['final'] and not alan['converged']


@CEKIRDEK
def test_alev_cizgisi_bagimsiz_bulunanla(kosu):
    """Z = Z_st, alan belgesinden sütun sütun doğrusal ara değerle."""
    y, _, _, a = kosu
    Z = np.array(a['mixture_fraction'])
    R, e = np.array(a['wall_radius_nodes_m']), np.array(a['eta_nodes'])
    r = .5 * (R[1:] + R[:-1])[:, None] * (.5 * (e[1:] + e[:-1]))[None]
    s = a['stoichiometric_mixture_fraction']
    bulunan = [float(np.interp(s, Z[i][k - 1:k + 1], r[i][k - 1:k + 1]))
               for i in range(len(Z)) for k in [int(np.argmax(Z[i] > s))] if k]
    assert np.allclose(bulunan, y['flame']['radius_m'], atol=2e-6)
    d = y['flame']['wall_distance_m']
    assert d['first'] < d['middle'] < d['largest'] < .01


# --------------------------------------------------------------------- uçlar
@pytest.fixture()
def istemci():
    from hrma.app import app
    return app.test_client()


UC = '/api/combustion-jobs'


def test_uc_ret_kodlari_surec_acmadan(istemci, monkeypatch):
    from hrma import api_yanma
    monkeypatch.setattr(api_yanma, '_start', lambda *a: pytest.fail('açıldı'))
    for govde, kod, ad in (
            ({}, 400, 'invalid_input'),
            ({'request': {**PORT, 'fuel': 'abs'}}, 422, 'fuel_not_supported'),
            ({'request': {**PORT, 'grain_length_m': 0}}, 422, 'out_of_range'),
            ({'request': PORT, 'source_identity': {'a': 1}}, 400,
             'invalid_source_identity')):
        r = istemci.post(UC, json=govde)
        assert (r.status_code, r.get_json()['error']) == (kod, ad)
    for yol in ('yok', 'yok/result', 'yok/field'):
        assert istemci.get(f'{UC}/{yol}').status_code == 404
    assert istemci.post(f'{UC}/yok/cancel', json={}).status_code == 404


def test_yetenek_ucu(istemci):
    y = istemci.get(UC + '/capabilities').get_json()
    assert set(y['cases']) == set(rx.CASES)
    assert y['available'] is available('cfd') or not y['available']
    assert y['fuels'] == ['htpb'] and y['max_running'] == 1


@CEKIRDEK
def test_is_kosar_ara_alan_verir_ikinci_ret_iptal_oldurur(istemci):
    """U4, U5, U8: gerçek süreç, HTTP üzerinden."""
    from hrma.utils import job_process, result_identity
    govde = {**PORT, 'port_diameter_m': .06, 'grain_length_m': .4,
             'oxidizer_mass_flow_kg_s': .8, 'level': 'fine'}
    kaynak = result_identity.build_identity('hybrid', {'a': 1})
    r = istemci.post(UC, json={'request': govde, 'source_identity': kaynak})
    assert r.status_code == 202, r.get_json()
    a = r.get_json()
    try:
        assert istemci.post(UC, json={'request': govde}).status_code == 503
        assert istemci.get(a['result_url']).status_code == 409
        son = time.monotonic() + 240
        while time.monotonic() < son:
            f = istemci.get(a['field_url'])
            if f.status_code == 200:
                break
            time.sleep(.3)
        alan = f.get_json()
        assert not alan['converged'] and not alan['final'] and alan['step'] > 0
        d = istemci.get(a['poll_url']).get_json()
        assert d['progress']['detail']['residual'] > 0
        assert d['source_identity']['result_id'] == kaynak['result_id']
        from hrma import api_yanma
        pid = api_yanma._find(a['job_id']).process.pid
    finally:
        t = time.monotonic()
        istemci.post(a['cancel_url'], json={})
    while istemci.get(a['poll_url']).get_json()['state'] == 'running':
        assert time.monotonic() - t < 5.0
        time.sleep(.05)
    assert not job_process.group_pids(pid)
    assert istemci.get(a['result_url']).status_code == 409


@pytest.mark.parametrize('vaka,tur', [('hybrid_port', 'C2H4'),
                                      ('reference_element', 'CH4')])
def test_kayitli_ornek_kaydin_kendisi(istemci, vaka, tur):
    from hrma import api_yanma
    y = istemci.get(f'{UC}/samples/{vaka}').get_json()
    assert y['sample'] is True and y['field']['sample'] is True
    with np.load(rx.record_path(api_yanma.SAMPLES[vaka][0])) as k:
        T = np.array(k['T'])
    assert np.abs(np.array(y['field']['temperature_k']) - T).max() <= .051
    assert y['field']['species']['fuel'] == tur
    assert y['status'] == ('converged' if all(
        s['met'] for s in y['closure'].values()) else 'not_converged')


def test_ornek_yoksa_404(istemci, monkeypatch):
    monkeypatch.setattr(rx, 'record_path', lambda ad: None)
    r = istemci.get(UC + '/samples/hybrid_port')
    assert (r.status_code, r.get_json()['error']) == (404,
                                                      'sample_not_installed')
    assert istemci.get(UC + '/samples/solid').status_code == 404
    y = istemci.get(UC + '/capabilities').get_json()
    assert not y['cases']['hybrid_port']['sample']


def test_ornek_karbon_tutmazsa_yakinsamadi_damgali(istemci, monkeypatch):
    from hrma import api_yanma
    monkeypatch.setitem(api_yanma.SAMPLES, 'hybrid_port', (
        'gercek_port_36x44_alan.npz', 'gercek_port_36x44.json'))
    y = istemci.get(UC + '/samples/hybrid_port').get_json()
    assert y['status'] == 'not_converged' and not y['field']['converged']
    assert not y['closure']['element']['met'] and y['closure']['mass']['met']
    assert math.isclose(y['closure']['element']['value'], .04248765669447862)
