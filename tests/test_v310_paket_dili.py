"""``lang`` ile inen dosyalar: çizim PDF'i, DXF ve tam paketin README'si.

Yama: docs/scofield/raw/OH/V310/turkce-kalinti/yamalar/01.
"""
import importlib.util
import io
import re
import zipfile

import pytest

from tests.test_example_projects import HEADERS
from tests.test_v310_turkce_kalinti import (  # noqa: F401
    INGILIZCE, _ayirma, govdeler, yanitlar)


@pytest.fixture(scope='module')
def istemci(yanitlar):  # noqa: F811
    from hrma.app import app
    return app.test_client()


def _iste(istemci, uc, md, **ek):
    return istemci.post(uc, headers=HEADERS, json={
        'motor_data': dict(md, motor_name='M'), 'motor_name': 'M',
        'motor_type': 'solid', **ek})


def test_desteklenmeyen_dil_her_ucta_adiyla_reddedilir(istemci, govdeler):  # noqa: F811
    for uc in ('/api/export-drawings-pdf', '/api/export-dxf',
               '/api/export-complete-zip'):
        r = _iste(istemci, uc, govdeler['solid'], lang='de')
        assert r.status_code == 422, uc
        assert r.get_json()['invalid_fields'][0]['field'] == 'lang'


def test_tam_paket_turkce_istekte_turkce_readme(istemci, govdeler):  # noqa: F811
    p = {}
    for dil in (None, 'tr'):
        r = _iste(istemci, '/api/export-complete-zip', govdeler['solid'],
                  **({'lang': dil} if dil else {}))
        assert r.status_code == 200, r.get_data(as_text=True)[:300]
        z = zipfile.ZipFile(io.BytesIO(r.data))
        p[dil] = {n: z.read(n) for n in z.namelist()}
    oku = next(n for n in p['tr'] if n.endswith('README.txt'))
    tr = p['tr'][oku].decode()
    assert 'PAKETİN İÇİNDEKİLER' in tr
    if importlib.util.find_spec('build123d'):
        assert sorted(p[None]) == sorted(p['tr'])
        iki = p[None][oku].decode()
        assert 'HRMA CAD PACKAGE' in iki and 'PARTS' in iki
        assert 'Ateşleyici (igniter)' in tr
    else:
        # CAD çekirdeği yok (CI ana dilimleri): parça README'sini STEP
        # üreticisi yazar, o düşünce yalnız Türkçe içindekiler listesi kalır
        # ve düşen kalem iki dilde de adıyla yazılıdır.
        assert set(p['tr']) - set(p[None]) == {oku}
        assert set(p[None]) <= set(p['tr'])
        assert '[FAILED] STEP solids' in p[None]['MANIFEST.txt'].decode()
        assert not [n for n in p['tr'] if n.startswith('step/')]
        from hrma.export.bom_export import PACKAGE_ITEM_TR
        assert '[YAZILMADI] ' + PACKAGE_ITEM_TR['STEP solids (build123d)'] in tr
    # Dosya adı ve parça kimliği sayılmaz.
    kotu = [m for m in tr.split('\n') if INGILIZCE.search(_ayirma(re.sub(
        r'\([a-z0-9_]+\)|[\w/]+\.(stl|json|txt|eng)', '', m)))]
    assert not kotu, kotu
    # Ekranın okuduğu liste dilden bağımsızdır.
    ad = [re.sub(r'\d\d:\d\d', '', p[d]['MANIFEST.txt'].decode())
          for d in (None, 'tr')]
    assert ad[0] == ad[1]
