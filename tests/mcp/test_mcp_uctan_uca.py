"""Uçtan uca: ``python -m hrma.mcp`` (alt süreç, stdio) ⟷ GERÇEK HRMA.

HRMA iki yoldan biriyle sağlanır:
* ``HRMA_MCP_E2E_PORT`` (+ ``HRMA_MCP_E2E_PROJECTS``) verilmişse dışarıda
  çalışan sunucu (ör. ``HRMA_PORT=8954 python -m hrma.run``);
* yoksa gerçek Flask uygulaması bu süreçte ``werkzeug`` sunucusuyla
  127.0.0.1'in boş bir portunda açılır (gerçek HTTP, gerçek uçlar); proje
  dizini örneklerin kopyasıdır (izlenen ``examples/`` dizinine yazılmaz).

Atlanan test YOK: STEP için ``build123d`` yoksa HRMA'nın kendi 501 reddinin
MCP'den AYNEN geçtiği sınanır (ürün davranışı; CI ana işinde build123d yok).
"""
import importlib.util
import json
import os
import shutil
import threading
import urllib.request

import pytest

from hrma.mcp import limits
from tests.mcp.destek import KOK, StdioIstemci, modern_meta

# Örnek proje adlarının tek doğruluk kaynağı (examples/generate_examples.py
# de buradan içe aktarır).
from tests.test_example_projects import NAMES as ORNEK  # noqa: E402


@pytest.fixture(scope='module')
def hrma(tmp_path_factory):
    dis = os.environ.get('HRMA_MCP_E2E_PORT')
    if dis:
        yield int(dis), os.environ['HRMA_MCP_E2E_PROJECTS']
        return
    proje = tmp_path_factory.mktemp('mcp_projeler')
    for ad in ORNEK.values():
        shutil.copy(KOK / 'examples' / f'{ad}.hrma', proje / f'{ad}.hrma')
    eski = os.environ.get('HRMA_PROJECTS_DIR')
    os.environ['HRMA_PROJECTS_DIR'] = str(proje)
    from werkzeug.serving import make_server
    from hrma.app import app
    sunucu = make_server('127.0.0.1', 0, app, threaded=True)
    t = threading.Thread(target=sunucu.serve_forever, daemon=True)
    t.start()
    try:
        yield sunucu.server_port, str(proje)
    finally:
        sunucu.shutdown()
        if eski is None:
            os.environ.pop('HRMA_PROJECTS_DIR', None)
        else:
            os.environ['HRMA_PROJECTS_DIR'] = eski


@pytest.fixture()
def mcp(hrma):
    port, proje = hrma
    c = StdioIstemci(port, proje)
    yield c
    kod, _hata, kalan = c.kapat()
    assert kod == 0 and kalan == b''


def _dogrudan(port, yol, govde):
    """Aynı ucu MCP'siz çağır: kıyas tabanı (tek kaynak denetimi)."""
    req = urllib.request.Request(
        f'http://127.0.0.1:{port}{yol}', data=json.dumps(govde).encode(),
        headers={'Content-Type': 'application/json', 'Host': f'127.0.0.1:{port}'},
        method='POST')
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def _ornek_alanlar(mcp, tip):
    r = mcp.arac('hrma_load_project', {'name': ORNEK[tip]})['result']
    assert r['isError'] is False
    assert r['structuredContent']['motor_type'] == tip
    return r['structuredContent']['fields']


def test_modern_oturum_ve_tek_kaynak(mcp, hrma):
    port, _ = hrma
    d = mcp.istek('server/discover', {'_meta': modern_meta()})['result']
    assert d['supportedVersions'] == ['2026-07-28']
    adlar = [p['name'] for p in mcp.arac('hrma_list_projects', {})['result']
             ['structuredContent']['projects']]
    assert set(ORNEK.values()) <= set(adlar)
    alanlar = _ornek_alanlar(mcp, 'solid')
    r = mcp.arac('hrma_calculate_motor', {'motor_type': 'solid', 'fields': alanlar})['result']
    sc = r['structuredContent']
    assert r['isError'] is False and sc['hrma_endpoint'] == '/calculate_solid'
    # Tek kaynak: MCP özetindeki HRMA bölümü, aynı ucun doğrudan yanıtıyla aynı.
    durum, dogrudan = _dogrudan(port, '/calculate_solid', alanlar)
    assert durum == 200
    assert sc['summary']['design_summary'] == dogrudan['design_summary']
    assert {s['name'] for s in sc['sections']} == set(dogrudan)
    bol = mcp.arac('hrma_get_result_section',
                   {'result_id': sc['result_id'], 'section': 'design_summary'})['result']
    assert bol['structuredContent']['value'] == dogrudan['design_summary']


def test_gercek_422_aynen_iletilir(mcp, hrma):
    port, _ = hrma
    alanlar = _ornek_alanlar(mcp, 'solid')
    alanlar['grain_count'] = 0
    r = mcp.arac('hrma_calculate_motor', {'motor_type': 'solid', 'fields': alanlar})['result']
    durum, dogrudan = _dogrudan(port, '/calculate_solid', alanlar)
    assert durum == 422
    sc = r['structuredContent']
    assert r['isError'] is True and sc['error_class'] == 'hrma_rejected'
    assert sc['http_status'] == 422
    # Gövde AYNEN: tek fark HRMA'nın istek başına ürettiği trace_id (iki ayrı
    # istek). O da MCP gövdesinde durur (kaybolmaz, yerine bir şey konmaz).
    mcp_govde = dict(sc['hrma_body'])
    assert mcp_govde.pop('trace_id') and dogrudan.pop('trace_id')
    assert mcp_govde == dogrudan
    assert any(f.get('field') == 'grain_count' for f in sc['hrma_body']['invalid_fields'])


def test_step_proje_dizinine_ya_da_501_aynen(mcp, hrma):
    _, proje = hrma
    alanlar = _ornek_alanlar(mcp, 'solid')
    rid = mcp.arac('hrma_calculate_motor', {'motor_type': 'solid', 'fields': alanlar}
                   )['result']['structuredContent']['result_id']
    kok = 'e2e_' + os.urandom(4).hex()
    r = mcp.arac('hrma_export_step', {'result_id': rid, 'file_stem': kok})['result']
    sc = r['structuredContent']
    if importlib.util.find_spec('build123d') is None:
        assert sc['error_class'] == 'hrma_rejected' and sc['http_status'] == 501
        return
    assert r['isError'] is False, sc
    yol = os.path.join(os.path.realpath(proje), limits.EXPORT_SUBDIR, f'{kok}_STEP_package.zip')
    assert os.path.realpath(sc['file']) == yol and os.path.getsize(yol) == sc['bytes']
    assert any(m['name'].endswith('.step') for m in sc['members'])


def test_proje_kaydet_ve_geri_yukle(mcp, hrma):
    alanlar = _ornek_alanlar(mcp, 'solid')
    rid = mcp.arac('hrma_calculate_motor', {'motor_type': 'solid', 'fields': alanlar}
                   )['result']['structuredContent']['result_id']
    ad = 'MCP e2e ' + os.urandom(3).hex()
    r = mcp.arac('hrma_save_project', {'name': ad, 'result_id': rid})['result']
    assert r['isError'] is False and r['structuredContent']['hrma_response']['status'] == 'saved'
    r2 = mcp.arac('hrma_save_project', {'name': ad, 'result_id': rid})['result']
    assert r2['structuredContent']['http_status'] == 409   # üzerine yazma onaysız olmaz
    geri = mcp.arac('hrma_load_project', {'name': ad})['result']['structuredContent']
    assert geri['fields'] == alanlar and geri['motor_type'] == 'solid'


def test_legacy_oturum(mcp):
    r = mcp.istek('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {},
                                 'clientInfo': {'name': 'eski', 'version': '0'}})['result']
    assert r['protocolVersion'] == '2025-06-18'
    mcp.bildirim('notifications/initialized')
    assert len(mcp.istek('tools/list')['result']['tools']) == 6
    r = mcp.istek('tools/call', {'name': 'hrma_list_projects', 'arguments': {}})['result']
    assert r['isError'] is False and r['structuredContent']['count'] >= 3
