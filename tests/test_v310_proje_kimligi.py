"""Projenin kimliği dosyasının adıdır; açılmayan dosya nedenini söyler (3.1.0).

24 Ara 2026 incelemesi: Finder'da kopyalanıp adı değişen .hrma açılınca içindeki
eski adla açılıyor, "Kaydet" kopyayı değil ASLINI sormadan değiştiriyordu.
Beklenti dosya sisteminden kurulur: açılan dosya hangisiyse yazılan da odur.
"""
import json
import shutil

import pytest

from hrma.app import app
from hrma.utils import projects as store


@pytest.fixture()
def depo(tmp_path, monkeypatch):
    monkeypatch.setenv('HRMA_PROJECTS_DIR', str(tmp_path))
    return tmp_path


@pytest.fixture()
def istemci():
    return app.test_client()


def _belge(itki):
    return {'format': 'hrma-project', 'format_version': 1, 'motor_type': 'liquid',
            'inputs': {'fields': {'thrust': itki}}}


def test_kopyalanan_dosya_kendi_adiyla_acilir_ve_kendine_yazilir(depo, istemci):
    store.save_project('Asıl motor', _belge(30000))
    shutil.copy(depo / 'Asıl motor.hrma', depo / 'Kopya.hrma')
    y = istemci.get('/api/projects/load/Kopya').get_json()
    assert y['name'] == y['project']['name'] == 'Kopya'
    # ekranın yaptığı: açılan belgeyi belgenin adıyla geri yaz
    b = y['project']
    b['inputs']['fields']['thrust'] = 35000
    r = istemci.post('/api/projects/save', json={
        'name': b['name'], 'payload': {k: b[k] for k in (
            'format', 'format_version', 'name', 'motor_type', 'inputs')}, 'overwrite': True})
    assert r.status_code == 200
    oku = lambda ad: json.loads((depo / f'{ad}.hrma').read_text(encoding='utf-8'))
    assert oku('Kopya')['inputs']['fields']['thrust'] == 35000
    assert oku('Asıl motor')['inputs']['fields']['thrust'] == 30000


@pytest.mark.parametrize('icerik,tur', [
    ('{"format": "hrma-pro', 'unreadable'),
    (json.dumps(dict(_belge(1.0), format_version=2)), 'newer_version'),
    (json.dumps({'format': 'baska', 'format_version': 2}), 'schema'),
    (json.dumps(dict(_belge(1.0), motor_type='su')), 'schema'),
])
def test_acilmayan_dosyanin_nedeni_listede_ve_acilista_ayni(depo, istemci, icerik, tur):
    (depo / 'Bozuk.hrma').write_text(icerik, encoding='utf-8')
    satir = {p['name']: p for p in istemci.get('/api/projects').get_json()['projects']}['Bozuk']
    assert satir['corrupt'] and satir['reason_kind'] == tur
    r = istemci.get('/api/projects/load/Bozuk')
    assert r.status_code == 422 and r.get_json()['reason_kind'] == tur


def test_her_nedenin_iki_dilde_cumlesi_var():
    import re
    from pathlib import Path
    s = (Path(__file__).resolve().parents[1]
         / 'hrma/static/ui/i18n/i18n_ui.js').read_text(encoding='utf-8')
    for tur in ('unreadable', 'newer_version', 'schema'):
        c = re.findall(r"'ui\.pn\.%s': '([^']+)'" % tur, s)
        assert len(c) == 2 and c[0] != c[1], tur
