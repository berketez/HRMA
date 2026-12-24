"""Tam motor montajı işi (``hrma/api_cad.py``): başlat, durum, iptal, indir.

Montaj gerçek katı motorla koşar (arka birleşimi cıvatalı); hesap gerçek,
süreç gerçek. Kapılar ve hata yolları kısa işlerle sınanır.
"""
import io
import json
import os
import time
import zipfile

import pytest

from tests.test_example_projects import (
    ENDPOINTS, HEADERS, calculate_payload, load_example_doc)

pytest.importorskip('build123d')

#: Testin montajı bekleyeceği en uzun süre [s].
BEKLEME_S = 300.0


@pytest.fixture(scope='module')
def client(tmp_path_factory):
    os.environ.setdefault('HRMA_PROJECTS_DIR',
                          str(tmp_path_factory.mktemp('projeler')))
    os.environ.setdefault('BROWSER', 'echo')
    from hrma.app import app
    return app.test_client()


@pytest.fixture(scope='module')
def kati(client):
    """Örnek katı, arka birleşimi cıvatalı seçilmiş: otomatik seçim 24 Ara'dan
    beri segmanlı birleşimdir ve bağlantı elemanı neredeyse kalmaz (22 katı);
    bu dosya ve ``test_cv7_glb`` cıvatalı takımı da sınar."""
    r = client.post(ENDPOINTS['solid'], headers=HEADERS, json=dict(
        calculate_payload('solid', load_example_doc('solid')['inputs'][
            'fields']), aft_closure_joint='bolted'))
    assert r.status_code == 200
    return dict(r.get_json(), motor_name='API_CAD')


def _basla(client, md, **ek):
    return client.post('/api/cad/assembly', headers=HEADERS, json={
        'motor_data': md, 'motor_type': 'solid', **ek})


def _izle(client, kimlik):
    kayit, son = [], time.monotonic() + BEKLEME_S
    while time.monotonic() < son:
        d = client.get(f'/api/cad/assembly/{kimlik}').get_json()
        kayit.append(d)
        if d['state'] != 'running':
            return kayit
        time.sleep(0.2)
    pytest.fail('montaj süresinde bitmedi')


def _canli(pid):
    from hrma.utils.job_process import group_pids
    return group_pids(pid)


def test_montaj_kurulur_ilerler_ve_iner(client, kati):
    r = _basla(client, kati, project_name='Deneme Roketi')
    assert r.status_code == 202, r.get_data(as_text=True)[:300]
    kimlik = r.get_json()['job_id']
    # Aynı anda ikinci montaj başlamaz.
    assert _basla(client, kati).status_code == 409
    assert client.get(
        f'/api/cad/assembly/{kimlik}/download').status_code == 409
    kayit = _izle(client, kimlik)
    son = kayit[-1]
    assert son['state'] == 'done' and son['downloadable'], son
    ozet = son['summary']
    assert ozet['interferences'] == 0 and ozet['step']['ok']
    assert ozet['solids'] == ozet['step']['solids_read'] > 60
    # İlerleme gerçek sayaçtan: kesir hiç geriye gitmez, sayaç yoksa yok.
    kesir = [d['progress']['fraction'] for d in kayit if d['progress']
             and d['progress']['fraction'] is not None]
    assert kesir == sorted(kesir) and all(0.0 <= k <= 1.0 for k in kesir)
    for d in kayit:
        p = d['progress']
        if p:
            assert set(p['stage_text']) == {'tr', 'en'}
            assert (p['fraction'] is None) == (p['total'] is None)
    r = client.get(f'/api/cad/assembly/{kimlik}/download')
    assert r.status_code == 200
    assert 'filename=Deneme_Roketi_' in r.headers['Content-Disposition']
    z = zipfile.ZipFile(io.BytesIO(r.data))
    assert set(z.namelist()) == {
        'Deneme_Roketi_full_motor_assembly.step',
        'Deneme_Roketi_parts_list.csv', 'Deneme_Roketi_parts_list.json',
        'README.txt'}
    liste = json.loads(z.read('Deneme_Roketi_parts_list.json'))
    assert liste['solid_count'] == ozet['solids'] == sum(
        r['quantity'] for r in liste['rows'])
    metin = z.read('README.txt').decode('utf-8')
    assert 'TAM MOTOR MONTAJI' in metin and 'FULL MOTOR ASSEMBLY' in metin


def test_iptal_sureci_oldurur(client, kati):
    from hrma import api_cad
    kimlik = _basla(client, kati).get_json()['job_id']
    is_ = api_cad._isler[kimlik].job
    pid, t0 = is_.pid, time.monotonic()
    while not is_.progress() and time.monotonic() - t0 < 60.0:
        time.sleep(0.05)
    t0 = time.monotonic()
    r = client.post(f'/api/cad/assembly/{kimlik}/cancel', headers=HEADERS,
                    json={})
    assert r.get_json()['state'] == 'cancelled'
    assert time.monotonic() - t0 <= 5.0
    assert not _canli(pid)
    assert client.get(
        f'/api/cad/assembly/{kimlik}/download').status_code == 409


@pytest.mark.parametrize('govde, kod', (
    ({'motor_type': 'solid'}, 'missing_export_geometry'),
    ({'motor_data': {'a': 1}}, 'invalid_motor_type'),
    ({'motor_data': {'a': 1}, 'motor_type': 'nukleer'}, 'invalid_motor_type'),
    ({'motor_data': {'a': 1}, 'motor_type': 'solid', 'mount': 3},
     'invalid_export_inputs')))
def test_bozuk_istek_adiyla_reddedilir(client, govde, kod):
    r = client.post('/api/cad/assembly', headers=HEADERS, json=govde)
    assert r.status_code == 422 and r.get_json()['error'] == kod


def test_olmayan_is(client):
    for ek, yol in (({}, ''), ({'json': {}}, '/cancel'), ({}, '/download')):
        r = (client.post if ek else client.get)(
            f'/api/cad/assembly/yok{yol}', headers=HEADERS, **ek)
        assert r.status_code == 404
        assert r.get_json()['error'] == 'assembly_job_not_found'


def test_cakisan_montaj_indirilemez(client, monkeypatch):
    """Çakışma bulunan montajın dosyası verilmez, neden söylenir."""
    from hrma import api_cad

    class _Is:
        state = 'done'

        def result(self):
            return {'interferences': 2}

        def progress(self):
            return None

        def report(self):
            return {'elapsed_s': 1.0, 'peak_memory_bytes': None,
                    'message': None}
    monkeypatch.setitem(api_cad._isler, 'x', api_cad._AssemblyJob(
        _Is(), '/yok', 'AD', 'solid'))
    d = client.get('/api/cad/assembly/x').get_json()
    assert d['state'] == 'interference' and not d['downloadable']
    assert client.get('/api/cad/assembly/x/download').status_code == 409
