"""Oda içi akış işi: girdi kapısı, uç ⟷ modül aynılığı, yakınsama hükmü, iptal.

Ölçütler: docs/scofield/raw/OH/V310/bagla-oda/KABUL.md (K2, K3, K5–K7, K9–K11).
Akış isteyen sınamalar yerel çekirdek (``hrma_cfd_native``) yoksa atlanır.
"""
import copy
import json
import math
import os
import re
import time
from pathlib import Path

import numpy as np
import pytest

from hrma import api_oda
from hrma.cfd_native import available

KOK = Path(__file__).resolve().parents[1]
UC = '/api/chamber-flow-jobs'
HESAP = {'hybrid': '/calculate', 'solid': '/calculate_solid',
         'liquid': '/calculate_liquid'}
CEKIRDEK = pytest.mark.skipif(not available('cfd'),
                              reason='hrma_cfd_native yüklü değil')


@pytest.fixture(scope='module')
def istemci():
    from hrma.app import app
    return app.test_client()


@pytest.fixture(scope='module')
def motorlar(istemci):
    """Üç örnek motorun gerçek hesap yanıtı."""
    cikti = {}
    for tur, uc in HESAP.items():
        govde = json.loads((KOK / f'tests/ui/veri/govde_{tur}.json').read_text(
            encoding='utf-8'))
        y = istemci.post(uc, json=govde)
        assert y.status_code == 200, tur
        cikti[tur] = y.get_json()
    return cikti


def _bekle(istemci, kimlik, saniye=600.0):
    son = time.monotonic() + saniye
    sayac = []
    while time.monotonic() < son:
        d = istemci.get(f'{UC}/{kimlik}').get_json()
        if d['progress']:
            sayac.append(d['progress'])
        if d['state'] != 'running':
            return d, sayac
        time.sleep(.1)
    raise AssertionError('iş bitmedi')


def _kos(istemci, motor, **ek):
    b = istemci.post(UC, json={'results': motor, **ek})
    assert b.status_code == 202, b.get_json()
    durum, sayac = _bekle(istemci, b.get_json()['job_id'])
    r = istemci.get(b.get_json()['result_url'])
    return r, durum, sayac


# ----------------------------------------------------------- K2: girdi kapısı
@pytest.fixture()
def surec_yok(monkeypatch):
    def acma(*a, **k):
        raise AssertionError('ret verilecek istek süreç açtı')
    monkeypatch.setattr(api_oda, 'ProcessJob', acma)


def test_kati_motor_adiyla_reddedilir(istemci, motorlar, surec_yok):
    y = istemci.post(UC, json={'results': motorlar['solid']})
    g = y.get_json()
    assert (y.status_code, g['error']) == (422, 'unsupported_motor')
    assert g['reasons']['tr'] and g['reasons']['en'] == g['message']


@pytest.mark.parametrize('ek,kod', [
    ({'level': 'ultra'}, 'bad_level'), ({'level': None}, 'bad_level'),
    ({'time_point': 'middle'}, 'bad_time'), ({'schmidt': 0.0}, 'bad_schmidt'),
    ({'schmidt': 'x'}, 'bad_schmidt'), ({'schmidt': True}, 'bad_schmidt'),
    ({'schmidt': 9.0}, 'bad_schmidt')])
def test_hatali_secim_adiyla_reddedilir(istemci, motorlar, surec_yok, ek, kod):
    y = istemci.post(UC, json={'results': motorlar['hybrid'], **ek})
    assert (y.status_code, y.get_json()['error']) == (400, kod)
    assert set(y.get_json()['reasons']) == {'tr', 'en'}


def test_govdesiz_ve_motorsuz_istek(istemci, surec_yok):
    y = istemci.post(UC, json=[1])              # gövde türü kapısı uygulamanın kendisinde
    assert y.status_code == 400 and y.get_json()['status'] == 'error'
    assert istemci.post(UC, json={}).get_json()['error'] == 'results_required'


def test_cok_portlu_hibrit_adiyla_reddedilir(istemci, motorlar, surec_yok):
    m = copy.deepcopy(motorlar['hybrid'])
    m['motor']['port_count'] = 4
    y = istemci.post(UC, json={'results': m})
    assert (y.status_code, y.get_json()['error']) == (422, 'multi_port')


def test_kimligi_bozuk_ya_da_olmayan_motor_reddedilir(istemci, motorlar, surec_yok):
    m = copy.deepcopy(motorlar['liquid'])
    m['identity']['inputs_sha256'] = '0' * 64
    y = istemci.post(UC, json={'results': m})
    assert (y.status_code, y.get_json()['error']) == (409, 'stale_result')
    assert y.get_json()['code'] == 'motor_without_identity'


def test_cekirdek_yoksa_adli_ret(istemci, motorlar, surec_yok, monkeypatch):
    from hrma import cfd_native
    monkeypatch.setattr(cfd_native, 'available', lambda core='cfd': False)
    monkeypatch.setattr(cfd_native, 'reason', lambda core='cfd': 'yok')
    y = istemci.post(UC, json={'results': motorlar['liquid']})
    assert (y.status_code, y.get_json()['error']) == (501, 'native_core_missing')


def test_bilinmeyen_is(istemci):
    for y in (istemci.get(UC + '/yok'), istemci.post(UC + '/yok/cancel', json={}),
              istemci.get(UC + '/yok/result')):
        assert (y.status_code, y.get_json()['error']) == (404, 'unknown_chamber_job')


# ----------------------------------------------- K9: doğrulama sayıları kayıttan
def test_dogrulama_sayilari_kayitli_tum_kosusunun_aynisi():
    kayit = json.loads((KOK / 'data/cfd_referans/chamber/tum_kaba_sc0.7.json')
                       .read_text(encoding='utf-8'))
    v, isi = api_oda.VALIDATION, kayit['isi_bolgesi']
    assert v['schmidt_turbulent'] == isi['Pr_t_Sc_t'] and v['grid'] == isi['ag']
    assert v['pressure_profile_error'] == isi['O12']
    assert v['end_pressure_bar'] == isi['O13']
    assert v['wall_heat_ratio'] == isi['O14_oran']
    assert v['end_pressure_mixing_limited_bar'] == kayit['karisim_sinirli']['O13']
    # ölçülen basınç: deney dosyasının son (boğaza en yakın) sensörü
    deney = json.loads((KOK / 'data/cfd_reaktif/deney/tum_tek_eleman.json')
                       .read_text(encoding='utf-8'))['duvar_basinci']
    assert v['end_pressure_measured_bar'] == deney['p_bar'][-1]
    assert deney['z_bogazdan_m'][-1] == max(deney['z_bogazdan_m'])
    # ekranın yazdığı yön: ısı bölgesi yüksek, karışım sınırlı düşük
    assert v['end_pressure_mixing_limited_bar'] < v['end_pressure_measured_bar'] \
        < v['end_pressure_bar']
    assert v['wall_heat_published'] is False


AG_ETKISI = json.loads((KOK / 'tests/fikstur/oda_ag_etkisi.json').read_text(
    encoding='utf-8'))


def test_ekrandaki_ag_etkisi_sayilari_kayittan():
    """"Ne işe yarar" cümlesindeki yüzde ve sıcaklıklar kayıtlı üç ağ koşusudur.

    Kaydın kaba ağı aşağıda gerçek koşuyla kıyaslanır; motor değişirse o sınama
    kırılır ve cümle yeniden ölçülür.
    """
    sozluk = (KOK / 'hrma/static/ui/i18n/i18n_ui_oda.js').read_text(encoding='utf-8')
    for tur, ad in (('hybrid', 'hibrit'), ('liquid', 'sivi')):
        en, tr = re.findall(r'"ui\.az\.od\.n\.ne\.%s": "([^"]*)"' % ad, sozluk)
        yuzde = [round(100 * AG_ETKISI[tur][d]['throat_mixing_efficiency'])
                 for d in ('coarse', 'medium', 'fine')]
        assert [int(q) for q in re.findall(r'%(\d+)', tr)] == yuzde, tur
        assert [int(q) for q in re.findall(r'(\d+)%', en)] == yuzde, tur
    K = [round(AG_ETKISI['liquid'][d]['face_gas_temperature_k']) for d in ('coarse', 'fine')]
    assert [int(q) for q in re.findall(r'(\d{4}) K', tr)] == K
    assert 'from %d to %d K' % tuple(K) in en


# ------------------------------------------------------- K7: yakınsamayan koşu
def _blok(durum='not_converged', **ek):
    ni, nj = 4, 3
    z = np.repeat(np.linspace(0, .1, ni + 1)[:, None], nj + 1, axis=1)
    r = np.repeat(np.linspace(0, .02, nj + 1)[None], ni + 1, axis=0)
    a = np.full((ni, nj), 2.0)
    f = dict(z_nodes_m=z, r_nodes_m=r, velocity_z_m_s=a, velocity_r_m_s=0 * a,
             density_kg_m3=a, pressure_pa=a, temperature_flow_k=a,
             temperature_eq_k=np.where(np.arange(nj) > 0, a, np.nan),
             mixture_fraction=a / 4, of_ratio=np.where(np.arange(nj) > 0, a, np.inf))
    return dict(dict(
        status=durum, basis='b', source='s', warnings=[], not_modelled={},
        notes={'motor_type': 'liquid'}, rings=[], geometry={}, fields=f,
        equilibrium_table=None, summary={'throat_mixing_efficiency': .5},
        mixing_cases={'separate': {'throat_mixing_efficiency': .5}},
        stations={'z': [1.0]},
        convergence=dict(iterations=9, residual=3e-2, mass_balance=1e-3,
                         flow_seconds=5.0, seconds=6.0,
                         mixture={'change': 1e-9, 'balance': 1e-9})), **ek)


def test_yakinsamayan_kosu_sonuc_tasimaz():
    y = api_oda.package(_blok(), {'level': 'coarse'}, 600.0)
    assert y['status'] == y['summary_status'] == 'not_converged'
    assert y['summary'] is y['mixing_cases'] is y['stations'] is None
    assert y['field']['converged'] is False
    kotu = {c['id'] for c in y['convergence']['criteria'] if not c['met']}
    assert kotu == {'residual', 'mass_balance'}
    assert y['convergence']['stopped_by_time'] is False
    y = api_oda.package(_blok(), {'level': 'coarse'}, 4.0)
    assert y['convergence']['stopped_by_time'] is True
    json.dumps(y, allow_nan=False)
    assert api_oda.package(_blok('ok'), {}, 600.0)['summary'] == {
        'throat_mixing_efficiency': .5}


def test_newton_adimi_kabul_edilmeyen_kosu():
    """``solve_chamber`` alan vermeden döner; gövde yine adlı ve boştur."""
    b = dict(status='not_converged', basis='Newton', summary=None, fields=None,
             convergence=dict(log=[{'step': 7, 'residual': float('inf')}]),
             notes={'motor_type': 'hybrid'})
    y = api_oda.package(b, {'level': 'coarse'}, 600.0)
    assert y['field'] is None and y['summary'] is None
    assert y['convergence']['iterations'] == 7
    assert y['convergence']['residual'] is None
    assert not any(c['met'] for c in y['convergence']['criteria'])
    json.dumps(y, allow_nan=False)


def test_bos_deger_uydurulmaz_ve_akim_payi():
    y = api_oda.package(_blok('ok'), {}, 600.0)['field']
    assert y['temperature_eq_k'][0] == [None, 2.0, 2.0]
    assert y['of_ratio'][0] == [None, 2.0, 2.0]
    # düzgün akış: hücre ortasına kadar akan pay, halka alanlarının payı
    assert y['stream_share'][1] == pytest.approx([1 / 18, 5 / 18, 13 / 18], rel=1e-5)


# ----------------------------------------------- K3, K6, K9, K11: gerçek koşular
@CEKIRDEK
@pytest.mark.parametrize('tur', ['liquid', 'hybrid'])
def test_uc_yaniti_modulun_dogrudan_cagrisinin_aynisi(istemci, motorlar, tur):
    pytest.importorskip('rocketcea')
    from hrma.cfd.chamber_post import solve_chamber
    r, durum, sayac = _kos(istemci, motorlar[tur])
    assert r.status_code == 200 and durum['state'] == 'done', r.get_json()
    y = r.get_json()
    adim = []
    b = solve_chamber(motorlar[tur], 'coarse', threads=2,
                      seconds=api_oda.TIME_BUDGET_S['coarse'],
                      progress=lambda *a, **k: adim.append(a))
    assert y['status'] == b['status'] == 'ok'
    # ekrandaki örnek sayıların kaydı bu motorun bugünkü sonucudur
    for ad, pay in (('throat_mixing_efficiency', .002), ('face_gas_temperature_k', 5.)):
        assert y['summary'][ad] == pytest.approx(AG_ETKISI[tur]['coarse'][ad], abs=pay), ad
    # özet, iki uç ve istasyonlar bit aynı
    for ad in ('summary', 'mixing_cases', 'stations', 'rings', 'geometry'):
        assert y[ad] == json.loads(json.dumps(api_oda._clean(b[ad]))), ad
    assert set(y['mixing_cases']) == (
        {'separate', 'element'} if tur == 'liquid' else {'separate'})
    # alanlar beyan edilen basamağa yuvarlanmış
    f, g = y['field'], b['fields']
    assert f['converged'] is True and f['digits'] == api_oda.FIELD_DIGITS
    for ad in ('temperature_flow_k', 'temperature_eq_k', 'mixture_fraction',
               'of_ratio', 'velocity_z_m_s'):
        u = np.array([[math.nan if v is None else v for v in s] for s in f[ad]])
        d = np.where(np.isfinite(g[ad]), g[ad], np.nan)
        assert (np.isnan(u) == np.isnan(d)).all(), ad
        assert np.nanmax(np.abs(u - d) / np.maximum(np.abs(d), 1e-300)) <= 5e-6, ad
    hiz = np.hypot(g['velocity_z_m_s'], g['velocity_r_m_s'])
    assert np.abs(np.array(f['velocity_m_s']) / hiz - 1).max() <= 5e-6
    # sayaç Newton'un kendi adımıdır; toplam ve kesir yoktur
    cozum = [a for a in adim if a[0] == 'chamber_solve']
    assert [a[1] for a in cozum] == sorted({a[1] for a in cozum})
    assert cozum[-1][1] == b['convergence']['iterations']
    s = [p for p in sayac if p['stage'] == 'chamber_solve']
    assert s and all(p['total'] is None and p.get('fraction') is None for p in s)
    assert {p['done'] for p in s} <= {a[1] for a in cozum}
    # duvar ısı akısı hiçbir adla gitmez; sınırlar iş kaydında
    assert 'heat_flux' not in r.text and 'q_w' not in r.text
    assert durum['memory_limit_bytes'] == api_oda.MEMORY_LIMIT_BYTES['coarse']
    assert 0 < durum['peak_memory_bytes'] < .5 * durum['memory_limit_bytes']
    assert durum['time_limit_s'] == 900.0
    # kimlik: sonuç bu motora bağlı
    ust = motorlar[tur].get('identity') or motorlar[tur]['motor']['identity']
    assert y['source_identity']['result_id'] == ust['result_id']
    assert y['identity']['source_identity']['result_id'] == ust['result_id']


@CEKIRDEK
def test_iptal_iki_saniyede_ve_tek_kosu(istemci, motorlar):
    b = istemci.post(UC, json={'results': motorlar['hybrid']}).get_json()
    is_ = api_oda._find(b['job_id'])
    pid = is_.process.pid
    son = time.monotonic() + 120
    while (istemci.get(b['poll_url']).get_json()['progress'] or {}).get(
            'stage') != 'chamber_solve':          # çözücü gerçekten koşarken
        assert time.monotonic() < son
        time.sleep(.05)
    ikinci = istemci.post(UC, json={'results': motorlar['liquid']})
    assert (ikinci.status_code, ikinci.get_json()['error']) == (
        503, 'chamber_jobs_busy')
    assert istemci.get(b['result_url']).status_code == 409
    t = time.monotonic()
    istemci.post(b['cancel_url'], json={})
    is_.process.wait(5.0)
    sure = time.monotonic() - t
    assert sure <= 2.0, sure
    with pytest.raises(OSError):
        os.kill(pid, 0)
    r = istemci.get(b['result_url'])
    assert (r.status_code, r.get_json()['error']) == (409, 'chamber_job_cancelled')


@CEKIRDEK
def test_sure_ve_bellek_siniri_adiyla_biter(istemci, motorlar, monkeypatch):
    for ad, deger, durum in (('OVERHEAD_S', 1.0 - 600.0, 'timed_out'),
                             ('MEMORY_LIMIT_BYTES', {'coarse': 40 * 1024 ** 2},
                              'memory_limit_exceeded')):
        with monkeypatch.context() as m:
            m.setattr(api_oda, ad, deger)
            r, d, _ = _kos(istemci, motorlar['liquid'])
        assert d['state'] == durum
        assert (r.status_code, r.get_json()['error']) == (500, 'chamber_job_' + durum)
