"""Uzun hesapların iş uçları ve 3B nozul koşusunun kapısı (kulvar A18).

Ölçütler: docs/scofield/raw/OH/V310/ekran-cfd3b/OLCUT.md (I1–I5, G1–G9).
Yerel çekirdek (``hrma_cfd_native``) isteyen sınamalar o yoksa atlanır; iş
uçlarınınki atlanmaz.
"""
import copy
import importlib.util
import json
import os
import re
import struct
import time
from pathlib import Path

import numpy as np
import pytest

from hrma import api_akis
from hrma.app import app
from hrma.cfd3d import gate, run3d
from hrma.utils import result_identity

KOK = Path(__file__).resolve().parents[1]
UC = '/api/analysis-jobs'
CEKIRDEK = importlib.util.find_spec('hrma_cfd_native') is not None
cekirdekli = pytest.mark.skipif(
    not CEKIRDEK, reason='hrma_cfd_native yüklü değil (native/cfd/derle.sh)')
#: Duvar saatiyle ölçülen alanlar iki koşuda farklıdır; başka alan farklı olamaz.
SURE = re.compile(rb'"(?:runtime_s|solver_runtime_s|elapsed_s)":\s*[-+0-9.eE]+')
SABIR_S = 240


def kontur():
    """HRMA'nın yayımladığı türden seyrek noktalı nozul konturu [m]: kosinüs
    yakınsak, küçük boğaz yayı, 15° koni. Gerçek bir motorun değildir."""
    rt, rc, L, a = 0.01, 0.02, 0.04, np.radians(15.0)
    x = np.linspace(0.0, L, 16)
    yak = np.stack([x, rt + (rc - rt) * 0.5 * (1 + np.cos(np.pi * x / L))], 1)
    b = np.linspace(0.0, a, 7)[1:]
    ira = np.stack([L + 0.6 * rt * np.sin(b),
                    rt + 0.6 * rt * (1 - np.cos(b))], 1)
    x1, r1 = ira[-1]
    uc = [[x1 + s, r1 + s * np.tan(a)] for s in np.linspace(0.005, 0.04, 8)]
    return np.concatenate([yak, ira, uc]).tolist()


def govde(**ek):
    return dict({'nozzle_contour': {'points': kontur()}, 'P0_Pa': 2.0e6,
                 'T0_K': 2800.0, 'gamma': 1.2, 'R_J_per_kgK': 350.0,
                 'P_ambient_Pa': 101325.0, 'resolution': 'coarse'}, **ek)


@pytest.fixture(scope='module')
def istemci():
    return app.test_client()


@pytest.fixture(scope='module')
def kati_motor(istemci):
    y = json.loads((KOK / 'tests/ui/veri/govde_solid.json').read_text())
    c = istemci.post('/calculate_solid', json=y.get('payload', y))
    assert c.status_code == 200, c.get_data(as_text=True)[:400]
    return c.get_json()


def baslat(istemci, tur, g, kimlik=None):
    c = istemci.post(UC, json={'kind': tur, 'request': g,
                               'source_identity': kimlik})
    assert c.status_code == 202, c.get_data(as_text=True)
    return c.get_json()


def bekle(istemci, a, sure=SABIR_S):
    son, satir = time.monotonic() + sure, []
    while time.monotonic() < son:
        d = istemci.get(a['poll_url']).get_json()
        if d['progress'] and (not satir or d['progress'] != satir[-1]):
            satir.append(d['progress'])
        if d['state'] != 'running':
            return d, satir
        time.sleep(0.1)
    raise AssertionError(f'iş {sure} s içinde bitmedi: {d}')


# --- I1: eski ucun yanıtı ------------------------------------------------------

@pytest.mark.parametrize('g', [
    govde(), govde(P0_Pa=-1.0), {}, govde(P_ambient_Pa=3.0e6)],
    ids=['200', '400', '422', 'akış yok'])
def test_cfd_isi_eski_ucla_ayni_yanit(istemci, g):
    eski = istemci.post('/api/cfd/nozzle', json=g)
    a = baslat(istemci, 'cfd', g)
    d, satir = bekle(istemci, a)
    assert d['state'] == 'done', d
    yeni = istemci.get(a['result_url'])
    assert yeni.status_code == eski.status_code
    assert yeni.mimetype == eski.mimetype
    assert SURE.sub(b'""', yeni.data) == SURE.sub(b'""', eski.data)
    if eski.status_code == 200:
        cfd = yeni.get_json()['cfd']
        cozum = [s for s in satir if s['stage'] == 'solve2d']
        # I2: son sayaç yanıttaki yineleme; toplam bilinmez, kesir yok
        assert cozum[-1]['done'] == cfd['iterations']
        assert cozum[-1]['detail']['residual'] == pytest.approx(
            cfd['residual_history']['last'], rel=1e-12)
        assert all(s['fraction'] is None and s['total'] is None for s in satir)
        assert [s['done'] for s in cozum] == sorted(s['done'] for s in cozum)


def test_yapisal_ve_isil_isleri_eski_ucla_ayni(istemci, kati_motor):
    profil = istemci.post('/api/analysis/wall-profile', json={
        'motor_results': kati_motor, 'motor_type': 'solid'}).get_json()
    isler = {
        'fea_structural': {'motor_results': kati_motor},
        'fea_thermal': {'motor_results': kati_motor,
                        'axial_profile': profil['wall_profile'],
                        'ambient_temperature_K': 293.15}}
    for tur, g in isler.items():
        eski = istemci.post(api_akis.LEGACY[tur], json=g)
        assert eski.status_code == 200, eski.get_data(as_text=True)[:300]
        a = baslat(istemci, tur, g)
        d, satir = bekle(istemci, a)
        yeni = istemci.get(a['result_url'])
        assert d['state'] == 'done' and yeni.status_code == 200
        assert _suresiz(yeni.get_json()) == _suresiz(eski.get_json()), tur
        if tur == 'fea_structural':
            assert satir[-1]['stage'] == 'solve_mesh' and satir[-1]['done'] >= 2
            assert satir[-1]['fraction'] is None
        else:                       # zaman adımının toplamı bilinir
            assert satir[-1]['stage'] == 'time_step'
            assert satir[-1]['done'] == satir[-1]['total']


def _suresiz(o):
    """Duvar saati alanları dışında bütün gövde."""
    if isinstance(o, dict):
        return {k: _suresiz(v) for k, v in o.items()
                if not re.search(r'(^|_)(sure|seconds|runtime|elapsed|wall_time)(_s)?$',
                                 k)}
    return [_suresiz(v) for v in o] if isinstance(o, list) else o


def test_eski_uclar_degismedi():
    """``app.py``ye yalnız blueprint satırı girdi; eski uç sayaçtan habersiz."""
    s = (KOK / 'hrma/app.py').read_text(encoding='utf-8')
    assert s.count('api_akis') == 3 and s.count('analysis-jobs') == 1
    for ad in ('hrma/cfd/steady.py', 'hrma/fea/structural_axisym.py',
               'hrma/fea/thermal_axisym.py'):
        assert 'api_akis' not in (KOK / ad).read_text(encoding='utf-8')


def test_sayac_cozumu_degistirmez(monkeypatch):
    """I3: sayaçlı ve sayaçsız çözüm bit-aynı."""
    from hrma.cfd import steady
    g = gate.build_reference_grid(np.array(kontur()), (40, 8))
    coz = lambda: steady.solve_steady_axisym(               # noqa: E731
        g, P0=2e6, T0=2800.0, gamma=1.2, R=350.0, max_iters=400)
    yalin = coz()
    satir = []
    sayac = api_akis._Counter(lambda *a: satir.append(a))
    monkeypatch.setattr(steady, '_section_averages', steady._section_averages)
    monkeypatch.setattr(api_akis, 'PROGRESS_INTERVAL_S', 0.0)
    sayac.cfd(steady)
    sayili = coz()
    sayac.finish()
    # dizi alanların hepsi (alan, geçmişler, duvar basıncı) ve iç içe bloklar
    assert set(yalin) == set(sayili)
    fark = [k for k in yalin if not _bit_ayni(yalin[k], sayili[k])]
    assert [k for k in fark if not re.search('runtime|elapsed', k)] == []
    assert satir[-1][1] == sayili['iterations'] == yalin['iterations']
    assert len(satir) > 100


def _bit_ayni(a, b):
    if isinstance(a, np.ndarray):
        return a.dtype == b.dtype and a.tobytes() == b.tobytes()
    if isinstance(a, dict):
        return set(a) == set(b) and all(_bit_ayni(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(map(_bit_ayni, a, b))
    return a == b or (a != a and b != b)


# --- I4, I5: iptal, sınır, bilinmeyen iş ----------------------------------------

def test_iptal_sureci_oldurur_sonuc_yayimlanmaz(istemci):
    a = baslat(istemci, 'cfd', govde(resolution='standard'))
    is_ = api_akis._find(a['job_id'])
    pid = is_.process.pid
    os.kill(pid, 0)                                   # süreç gerçekten var
    son = time.monotonic() + 60
    while time.monotonic() < son:
        p = istemci.get(a['poll_url']).get_json()['progress']
        if p and p['stage'] == 'solve2d' and p['done']:
            break
        time.sleep(0.05)
    t = time.monotonic()
    assert istemci.post(a['cancel_url'], json={}).get_json()['cancel_requested']
    d, _ = bekle(istemci, a, 5)
    assert d['state'] == 'cancelled' and time.monotonic() - t <= 5.0
    with pytest.raises(OSError):
        os.kill(pid, 0)
    c = istemci.get(a['result_url'])
    assert c.status_code == 409
    assert c.get_json()['error'] == 'analysis_job_cancelled'


def test_ayni_anda_en_cok_iki_is(istemci):
    isler = [baslat(istemci, 'cfd', govde(resolution='standard'))
             for _ in range(api_akis.MAX_RUNNING)]
    try:
        c = istemci.post(UC, json={'kind': 'cfd', 'request': govde()})
        assert c.status_code == 503
        assert c.get_json()['error'] == 'analysis_jobs_busy'
        assert istemci.get(isler[0]['result_url']).status_code == 409
    finally:
        for a in isler:
            istemci.post(a['cancel_url'], json={})
        for a in isler:
            bekle(istemci, a, 10)


def test_bilinmeyen_is_ve_bozuk_istek(istemci):
    for son in ('', '/result', '/field'):
        assert istemci.get(f'{UC}/yok{son}').status_code == 404
    assert istemci.post(f'{UC}/yok/cancel', json={}).status_code == 404
    for g, hata in (({'kind': 'baska', 'request': {}}, 'invalid_analysis_kind'),
                    ({'kind': 'cfd', 'request': 3}, 'invalid_analysis_request'),
                    ({'kind': 'cfd', 'request': {},
                      'source_identity': {'result_id': 'x'}},
                     'invalid_source_identity')):
        c = istemci.post(UC, json=g)
        assert c.status_code == 400 and c.get_json()['error'] == hata


def test_yalniz_adi_yazili_uclar_cagrilir():
    assert set(api_akis.LEGACY.values()) == {
        '/api/cfd/nozzle', '/api/fea/structural', '/api/fea/thermal'}


# --- 3B: girdi, geometri, kapı (çekirdek istemez) --------------------------------

def test_kontur_duzeltmesi_noktalari_ve_bogazi_korur():
    p = np.array(kontur())
    q = run3d.smooth_contour(p)
    n = run3d.CONTOUR_SUBDIVISION
    assert np.array_equal(q[::n], p)
    assert q[:, 1].min() == p[:, 1].min()
    assert q[np.argmin(q[:, 1]), 0] == p[np.argmin(p[:, 1]), 0]
    # parça içinde yeni uç değer yok: her ara nokta komşu iki noktanın arasında
    for i in range(len(p) - 1):
        a, b = sorted(p[i:i + 2, 1])
        r = q[i * n:(i + 1) * n + 1, 1]
        assert r.min() >= a - 1e-15 and r.max() <= b + 1e-15
    # yayda kırık küçülür: en büyük komşu eğim farkı en az 5 kat iner
    kirik = lambda c: np.abs(np.diff(                       # noqa: E731
        np.arctan(np.diff(c[:, 1]) / np.diff(c[:, 0]))))
    yay = (p[:, 0] >= p[3, 0]) & (p[:, 0] <= p[12, 0])
    ic = (q[:, 0] >= p[3, 0]) & (q[:, 0] <= p[12, 0])
    assert kirik(q[ic]).max() < kirik(p[yay]).max() / 5


@pytest.mark.parametrize('ek,kod,alan', [
    ({'nozzle_contour': None}, 'missing_input', 'nozzle_contour'),
    ({'T0_K': None}, 'missing_input', 'T0_K'),
    ({'gamma': 2.5}, 'invalid_input', 'gamma'),
    ({'P0_Pa': float('nan')}, 'invalid_input', 'P0_Pa'),
    ({'P0_Pa': True}, 'invalid_input', 'P0_Pa'),
    ({'level': 'ultra'}, 'invalid_input', 'level'),
    ({'model': 'viscous', 'domain': 'sector'}, 'missing_input',
     'viscous_T_wall_K'),
    ({'model': 'viscous', 'viscous_T_wall_K': 800.0}, 'invalid_input',
     'domain')])
def test_3b_girdi_reddi_adiyla(ek, kod, alan):
    y = run3d.run(govde(**ek))
    assert y['status'] == 'rejected' and 'field' not in y
    assert (y['refused']['code'], y['refused']['field']) == (kod, alan)


def _olcu():
    x = np.linspace(0.0, 0.1, 401)
    p = 2e6 * np.exp(-30 * x)
    e = np.linspace(0.0, 0.1, 41)
    ref = {'grid': [400, 1], 'mass_flow_kg_s': 1.0, 'thrust_vacuum_n': 2000.0,
           'wall_x_m': x, 'wall_pressure_pa': p}
    kos = {'mass_flow_kg_s': 1.0, 'thrust_vacuum_n': 2000.0,
           'wall_edges_m': e,
           'wall_pressure_pa': gate.average_over(e, x, p)}
    return kos, ref


def test_kapi_ayni_cozumu_gecirir_ve_her_olcuyu_ayri_yakalar():
    """G4: debi, itki ve duvar basıncı; her biri tek başına hükmü çevirir."""
    kos, ref = _olcu()
    y = gate.judge(kos, ref, 2e6)
    assert y['verdict'] == 'within_band' and y['stations_compared'] == 40
    assert max(abs(r['difference']) for r in y['rows']) < 1e-12
    boz = {
        'mass_flow': lambda k: k.update(mass_flow_kg_s=1.011),
        'thrust_vacuum': lambda k: k.update(thrust_vacuum_n=1979.0),
        'wall_pressure_mean': lambda k: k.update(
            wall_pressure_pa=k['wall_pressure_pa'] * np.where(
                np.arange(40) > 25, 1.065, 1.0)),
        'wall_pressure_max': lambda k: k['wall_pressure_pa'].__setitem__(
            3, k['wall_pressure_pa'][3] - 0.011 * 2e6)}
    for ad, f in boz.items():
        k = copy.deepcopy(kos)
        f(k)
        z = gate.judge(k, ref, 2e6)
        assert z['verdict'] == 'outside_band', ad
        assert [r['name'] for r in z['rows'] if not r['within_band']] == [ad]
    k = dict(kos, mass_flow_kg_s=float('nan'))
    assert gate.judge(k, ref, 2e6)['verdict'] == 'outside_band'


def test_kapi_bantlari_kabul_belgesindeki_gibi():
    assert dict(gate.BANDS) == {
        'mass_flow': 0.010, 'thrust_vacuum': 0.010,
        'wall_pressure_mean': 0.020, 'wall_pressure_max': 0.010}


def test_yuz_ortalamasi_tam_integraldir():
    x = np.array([0.0, 1.0, 3.0])
    p = np.array([0.0, 2.0, 0.0])                   # üçgen, alan 3
    assert gate.average_over([0.0, 3.0], x, p) == pytest.approx([1.0])
    assert gate.average_over([0.0, 0.5, 2.0], x, p) == pytest.approx(
        [0.5, (0.75 + 1.5) / 1.5])


def test_surtunmeli_itkiye_surtunme_geri_eklenir():
    kos, ref = _olcu()
    kos.update(thrust_vacuum_n=1960.0, friction_axial_n=38.0)
    y = gate.judge(kos, ref, 2e6)
    assert y['verdict'] == 'within_band' and y['friction_verified'] is False
    assert y['rows'][1]['name'] == 'thrust_plus_friction'
    assert y['rows'][1]['value_3d'] == pytest.approx(1998.0)


def test_merdiven_yalniz_takilmada_tirmanir():
    cagri = []

    def coz(durum, o, nedenler=('residual_plateau', 'converged')):
        cagri.append((durum, o['cfl_max']))
        n = nedenler[len(cagri) - 1]
        return {'steps': [(1, 0, 0.5, 0, 0, 0, 0, 7, 0)], 'residual_calls': 7,
                'converged': n == 'converged', 'reason': n, 'U': durum + 1}
    r = gate.climb(coz, 0, {})
    assert cagri == [(0, 1e3), (1, 3e2)]
    assert r['calls_total'] == 14 and r['history_total'] == [[7, .5], [14, .5]]
    cagri.clear()
    r = gate.climb(lambda d, o: coz(d, o, ('time_budget',)), 0, {})
    assert len(cagri) == 1 and not r['converged']


def test_cekirdek_yoksa_adli_ret(istemci, monkeypatch):
    """G7: program çalışır, uç adını verir."""
    import builtins
    asil = builtins.__import__

    def yok(ad, *a, **k):
        if ad == 'hrma_cfd_native':
            raise ImportError('yok')
        return asil(ad, *a, **k)
    monkeypatch.setattr(builtins, '__import__', yok)
    y = run3d.run(govde(level='coarse'))
    assert y['refused']['code'] == 'native_core_missing'
    monkeypatch.setattr(importlib.util, 'find_spec', lambda ad: None)
    f = istemci.get(UC + '/capabilities').get_json()['flow3d']
    assert f['available'] is False and f['code'] == 'native_core_missing'


# --- 3B: gerçek koşu -------------------------------------------------------------

KIMLIK = result_identity.build_identity('solid', {'a': 1})


@pytest.fixture(scope='module')
def kos3b(istemci):
    """Kaba tam çevre koşusu, iş ucundan (tek sefer)."""
    if not CEKIRDEK:
        pytest.skip('hrma_cfd_native yüklü değil')
    a = baslat(istemci, 'flow3d', govde(level='coarse', domain='full'), KIMLIK)
    d, satir = bekle(istemci, a)
    assert d['state'] == 'done', d
    c = istemci.get(a['result_url'])
    assert c.status_code == 200, c.get_data(as_text=True)[:400]
    return c.get_json(), istemci.get(a['field_url']), satir


@cekirdekli
def test_3b_kosu_yakinsar_kapidan_gecer_ve_korunur(kos3b):
    y, alan, satir = kos3b
    c = y['convergence']
    assert y['status'] == 'ok' and c['converged']
    assert c['residual'] <= c['residual_target']
    assert abs(c['mass_balance_rel']) <= 1e-4                       # G5
    assert y['gate']['verdict'] == 'within_band', y['gate']['rows']
    assert y['heat_flux_w_m2'] is None                              # G9
    asama = [s['stage'] for s in satir]
    assert 'solve3d' in asama
    assert all(s['fraction'] is None for s in satir)
    son = [s for s in satir if s['stage'] == 'solve3d'][-1]
    assert 0 < son['done'] <= c['evaluations']


@cekirdekli
def test_3b_yanitinda_isi_alani_yok(kos3b):
    y, _, _ = kos3b

    def gez(o, yol=''):
        if isinstance(o, dict):
            for k, v in o.items():
                yield from gez(v, f'{yol}.{k}')
        elif isinstance(o, list) and o and not isinstance(o[0], (dict, list)):
            yield yol
    assert not [k for k in gez(y) if re.search(r'heat|h_g|q_w', k)]


@cekirdekli
def test_3b_kaynak_kimligi(kos3b):
    """G8: sonuç hangi motora ait olduğunu söyler."""
    y, _, _ = kos3b
    assert y['source_identity']['result_id'] == KIMLIK['result_id']
    assert result_identity.check_binding(y, {'identity': KIMLIK}) == []
    baska = result_identity.build_identity('solid', {'a': 2})
    assert [p['code'] for p in result_identity.check_binding(
        y, {'identity': baska})] == ['stale_inputs']


@cekirdekli
def test_3b_alani_ham_verisi(kos3b):
    y, alan, _ = kos3b
    f = y['field']
    assert alan.status_code == 200
    assert len(alan.data) == 4 * f['values']
    d = np.frombuffer(alan.data, '<f4')
    assert struct.unpack('<f', alan.data[:4])[0] == d[0]
    toplam, r = 0, 0.0
    for b in f['blocks']:
        n = int(np.prod(b['shape']))
        q = d[b['offset']:b['offset'] + 6 * n].reshape(6, *b['shape'])
        toplam += 6 * n
        r = max(r, float(np.hypot(q[1], q[2]).max()))
        for i, ad in enumerate(('mach', 'pressure_pa', 'temperature_k')):
            a, z = f['range'][ad]
            assert q[3 + i].min() >= a * (1 - 1e-6)
            assert q[3 + i].max() <= z * (1 + 1e-6)
    assert toplam == f['values']
    p = np.array(kontur())
    assert r == pytest.approx(p[:, 1].max(), rel=1e-6)
    assert f['wall_blocks'] == [1, 2, 3, 4]
    # durma hâli aşılmaz
    assert f['range']['pressure_pa'][1] <= 2.0e6 * 1.001
    assert f['range']['temperature_k'][1] <= 2800.0 * 1.001


@cekirdekli
def test_dilim_tam_cevreyle_ayni_ve_dugumler_periyodik(tmp_path, kos3b):
    """G6 ve periyodik yüzde alan sürekliliği."""
    y, _, _ = kos3b
    yol = tmp_path / 'alan.bin'
    z = run3d.run(govde(level='coarse', domain='sector'), field_path=str(yol))
    assert z['status'] == 'ok' and z['sector'] == 6
    assert z['mass_flow_kg_s'] == pytest.approx(y['mass_flow_kg_s'], rel=5e-3)
    d = np.fromfile(yol, '<f4')
    deg = {}
    for b in z['field']['blocks']:
        n = int(np.prod(b['shape']))
        q = d[b['offset']:b['offset'] + 6 * n].reshape(6, -1)
        for x, yy, zz, m in q[:4].T:
            r = np.hypot(yy, zz)
            aci = np.degrees(np.arctan2(zz, yy)) % 60.0 if r > 1e-7 else 0.0
            aci = 0.0 if min(aci, 60.0 - aci) < 1e-2 else aci
            deg.setdefault((round(float(x) * 1e6), round(float(r) * 1e6),
                            round(aci, 1)), []).append(float(m))
    cift = [max(v) - min(v) for v in deg.values() if len(v) > 1]
    assert len(cift) > 100 and max(cift) < 1e-5


@cekirdekli
@pytest.mark.parametrize('boz', ['yakinsamaz', 'bant', 'kiyas'])
def test_gecmeyen_kosu_alan_yayimlamaz(monkeypatch, tmp_path, boz):
    """G4: yakınsamayan, bant dışı ve kıyassız koşuda alan dosyası yazılmaz."""
    if boz == 'yakinsamaz':
        monkeypatch.setattr(run3d, 'RESIDUAL_TOLERANCE', 1e-300)
        monkeypatch.setattr(gate, 'CFL_LADDER', (1e3,))
    elif boz == 'bant':
        monkeypatch.setattr(gate, 'BANDS', tuple(
            (k, 1e-9) for k, _ in gate.BANDS))
    else:
        def kirik(*a, **k):
            raise gate.ReferenceNotConverged('residual_plateau')
        monkeypatch.setattr(gate, 'reference_2d', kirik)
    yol = tmp_path / 'alan.bin'
    y = run3d.run(govde(level='coarse', domain='sector'), field_path=str(yol),
                  time_budget_s=20.0)
    assert y['field'] is None and not yol.exists()
    assert y['field_reason'] == {
        'yakinsamaz': 'not_converged', 'bant': 'outside_band',
        'kiyas': 'reference_not_converged'}[boz]
    assert y['status'] == ('not_converged' if boz == 'yakinsamaz' else 'ok')


@cekirdekli
def test_3b_ret_iletilir_ve_alan_ucu_kapali(istemci):
    a = baslat(istemci, 'flow3d', govde(gamma=3.0), KIMLIK)
    bekle(istemci, a)
    c = istemci.get(a['result_url'])
    assert c.status_code == 422
    assert c.get_json()['refused']['field'] == 'gamma'
    assert istemci.get(a['field_url']).status_code == 404


def test_bitmis_isler_siniri_asmaz(istemci):
    for _ in range(3):
        a = baslat(istemci, 'cfd', {})
        bekle(istemci, a)
    with api_akis._jobs_lock:
        api_akis._prune()
        assert len(api_akis._jobs) <= api_akis.MAX_FINISHED
