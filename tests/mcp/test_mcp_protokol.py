"""MCP protokol düzeyi testleri: çift dönem, JSON-RPC hata kodları, stdio.

Kaynak: spec/2026-07-28 (versioning, basic/index, transports/stdio,
server/tools, server/discover) ve spec/2025-11-25/basic/lifecycle;
özet: docs/scofield/raw/OH/V308/mcp/ARASTIRMA.md.
"""
import json
import re
import subprocess
import sys

import pytest

from hrma.mcp import limits
from hrma.mcp.http_client import HrmaClient
from hrma.mcp.schema import validate
from hrma.mcp.server import INSTRUCTIONS, McpServer
from hrma.mcp.tools import TOOLS, ResultStore, ToolContext
from tests.mcp.destek import KOK, StdioIstemci, modern_meta


@pytest.fixture()
def srv(tmp_path):
    # Port 9 (discard): kimse dinlemez; protokol testleri HRMA'ya gitmez.
    return McpServer(ToolContext(HrmaClient(9), ResultStore(), str(tmp_path)))


def _rpc(srv, method, params=None, id_=1):
    msg = {'jsonrpc': '2.0', 'id': id_, 'method': method}
    if params is not None:
        msg['params'] = params
    return srv.handle_line(json.dumps(msg).encode('utf-8'))


# -- modern (2026-07-28) ------------------------------------------------------

def test_discover_modern_doner(srv):
    r = _rpc(srv, 'server/discover', {'_meta': modern_meta()})['result']
    assert r['resultType'] == 'complete'
    assert r['supportedVersions'] == ['2026-07-28']
    assert r['capabilities'] == {'tools': {'listChanged': False}}
    assert r['_meta']['io.modelcontextprotocol/serverInfo']['name'] == 'hrma'
    assert r['instructions'] == INSTRUCTIONS
    assert r['cacheScope'] in ('public', 'private') and r['ttlMs'] > 0


def test_desteklenmeyen_surum_32022_listeyle(srv):
    e = _rpc(srv, 'tools/list', {'_meta': modern_meta('1900-01-01')})['error']
    assert e['code'] == -32022
    assert e['data']['requested'] == '1900-01-01'
    assert '2026-07-28' in e['data']['supported']
    assert '2025-11-25' in e['data']['supported']


def test_yetenek_eksikse_32602(srv):
    e = _rpc(srv, 'tools/list', {'_meta': modern_meta(yetenek=False)})['error']
    assert e['code'] == -32602
    assert 'clientCapabilities' in e['message']


def test_discover_surumsuz_32602(srv):
    assert _rpc(srv, 'server/discover', {})['error']['code'] == -32602


def test_modern_tools_list_onbellek_ve_kimlik(srv):
    r = _rpc(srv, 'tools/list', {'_meta': modern_meta()})['result']
    assert r['resultType'] == 'complete'
    assert r['ttlMs'] > 0 and r['cacheScope'] == 'public'
    assert r['_meta']['io.modelcontextprotocol/serverInfo']['version'] == limits.SERVER_VERSION
    # Deterministik sıra (spec: SHOULD) — iki çağrı aynı liste.
    r2 = _rpc(srv, 'tools/list', {'_meta': modern_meta()})['result']
    assert [t['name'] for t in r['tools']] == [t['name'] for t in r2['tools']]


def test_modern_istek_legacy_durumu_okumaz(srv):
    # initialize hiç gelmedi; modern istek yine hizmet alır (durumsuz).
    assert 'result' in _rpc(srv, 'tools/list', {'_meta': modern_meta()})


# -- legacy (el sıkışmalı) ------------------------------------------------------

@pytest.mark.parametrize('istenen,beklenen', [
    ('2025-11-25', '2025-11-25'), ('2025-06-18', '2025-06-18'),
    ('2025-03-26', '2025-03-26'), ('2024-11-05', '2025-11-25'),
    ('2026-07-28', '2025-11-25')])
def test_initialize_surum_uzlasmasi(srv, istenen, beklenen):
    r = _rpc(srv, 'initialize', {'protocolVersion': istenen, 'capabilities': {},
                                 'clientInfo': {'name': 'x', 'version': '0'}})['result']
    assert r['protocolVersion'] == beklenen
    assert r['serverInfo']['name'] == 'hrma'
    assert 'tools' in r['capabilities']


def test_legacy_initialize_oncesi_tools_list_adli_ret(srv):
    e = _rpc(srv, 'tools/list')['error']
    assert e['code'] == -32600
    assert 'initialize' in e['message']


def test_legacy_akis_ve_ping(srv):
    _rpc(srv, 'initialize', {'protocolVersion': '2025-11-25', 'capabilities': {}})
    assert srv.handle_line(b'{"jsonrpc":"2.0","method":"notifications/initialized"}') is None
    assert _rpc(srv, 'ping', id_='p')['result'] == {}
    r = _rpc(srv, 'tools/list')['result']
    assert 'resultType' not in r  # legacy sonuçta modern alan yok
    assert len(r['tools']) == len(TOOLS)


# -- JSON-RPC hata kodları ------------------------------------------------------

def test_bilinmeyen_metod_32601(srv):
    assert _rpc(srv, 'resources/list', {'_meta': modern_meta()})['error']['code'] == -32601


def test_bozuk_json_32700(srv):
    r = srv.handle_line(b'{"jsonrpc": "2.0", "id": 1,')
    assert r['error']['code'] == -32700 and r['id'] is None


def test_toplu_ileti_32600(srv):
    assert srv.handle_line(b'[{"jsonrpc":"2.0","id":1,"method":"ping"}]')['error']['code'] == -32600


@pytest.mark.parametrize('ham', [
    b'{"jsonrpc":"2.0","id":null,"method":"ping"}',
    b'{"jsonrpc":"2.0","id":true,"method":"ping"}',
    b'{"jsonrpc":"1.0","id":1,"method":"ping"}',
    b'{"jsonrpc":"2.0","id":1,"method":5}'])
def test_gecersiz_istek_32600(srv, ham):
    assert srv.handle_line(ham)['error']['code'] == -32600


def test_params_nesne_degilse_32602(srv):
    assert srv.handle_line(b'{"jsonrpc":"2.0","id":1,"method":"ping","params":[1]}')['error']['code'] == -32602


def test_bildirime_yanit_yok(srv):
    assert srv.handle_line(b'{"jsonrpc":"2.0","method":"notifications/cancelled","params":{"requestId":1}}') is None


def test_istemci_yanitlari_yok_sayilir(srv):
    assert srv.handle_line(b'{"jsonrpc":"2.0","id":7,"result":{}}') is None


# -- araç tanımları -------------------------------------------------------------

def test_arac_tanimlari_istemci_sinirlarina_uyar():
    adlar = [t['name'] for t in TOOLS]
    assert len(adlar) == len(set(adlar)) == 6
    for t in TOOLS:
        # spec: 1-128 karakter, [A-Za-z0-9_.-]; Gemini CLI: mcp_<sunucu>_<araç> <= 63
        assert re.fullmatch(r'[A-Za-z0-9_.-]{1,128}', t['name'])
        assert len(f'mcp_{limits.SERVER_NAME}_{t["name"]}') <= 63
        # Claude Code: önden yüklenen açıklama 4096 karakterde kesilir.
        assert len(t['description']) < 4096
        a = t['annotations']
        # Varsayılanlar tehlikeli yönde (destructive/openWorld true): dördü de açık.
        assert set(a) >= {'readOnlyHint', 'destructiveHint', 'idempotentHint', 'openWorldHint'}
        assert a['openWorldHint'] is False
        # Şema denetleyicisi her anahtarı tanır (bilinmeyende SchemaDefinitionError).
        validate({}, t['inputSchema'])
    assert len(INSTRUCTIONS) < 4096


def test_yazan_araclar_salt_okunur_isaretlenmez():
    a = {t['name']: t['annotations'] for t in TOOLS}
    assert a['hrma_export_step']['readOnlyHint'] is False
    assert a['hrma_save_project']['readOnlyHint'] is False
    assert a['hrma_save_project']['destructiveHint'] is True  # overwrite=true yolu
    for ad in ('hrma_list_projects', 'hrma_load_project', 'hrma_get_result_section'):
        assert a[ad]['readOnlyHint'] is True


def test_bilinmeyen_arac_32602(srv):
    e = _rpc(srv, 'tools/call', {'name': 'rm_rf', 'arguments': {},
                                 '_meta': modern_meta()})['error']
    assert e['code'] == -32602 and 'Unknown tool' in e['message']


# -- stdio (alt süreç) --------------------------------------------------------

def test_stdio_eof_ile_cikar_ve_stdout_yalniz_json(tmp_path):
    c = StdioIstemci(9, tmp_path)
    assert c.istek('server/discover', {'_meta': modern_meta()})['result']['resultType'] == 'complete'
    kod, hata, kalan = c.kapat()
    assert kod == 0
    assert kalan == b''
    assert 'hrma-mcp: ready' in hata  # günlük stderr'de, stdout'ta değil


def test_stdio_asiri_uzun_satir_adli_hata_ve_devam(tmp_path):
    c = StdioIstemci(9, tmp_path)
    c.yaz_ham(b'{"x":"' + b'a' * (limits.MAX_MESSAGE_BYTES + 10) + b'"}\n')
    e = c.oku()['error']
    assert e['code'] == -32600 and 'exceeds' in e['message']
    # Sunucu ayakta: sonraki istek yanıtlanır.
    assert c.istek('ping')['result'] == {}
    assert c.kapat()[0] == 0


def test_stdio_print_ve_fd1_yazimi_protokolu_bozamaz(tmp_path):
    """Bir araç stdout'a yazsa bile (print ya da os.write(1)) çerçeve bozulmaz."""
    kod = (
        'import os, sys\n'
        'from hrma.mcp import tools\n'
        'from hrma.mcp.http_client import HrmaClient\n'
        'from hrma.mcp.server import run_stdio\n'
        'def kirli(ctx, args):\n'
        '    print("PRINT-KIRLILIGI")\n'
        '    os.write(1, b"FD1-KIRLILIGI\\n")\n'
        '    return tools.tool_ok("ok", {"ok": True})\n'
        'tools.HANDLERS["hrma_list_projects"] = kirli\n'
        f'sys.exit(run_stdio(tools.ToolContext(HrmaClient(9), tools.ResultStore(), {str(tmp_path)!r})))\n')
    p = subprocess.Popen([sys.executable, '-c', kod], cwd=str(KOK),
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE)
    istek = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
             'params': {'name': 'hrma_list_projects', 'arguments': {},
                        '_meta': modern_meta()}}
    out, err = p.communicate((json.dumps(istek) + '\n').encode(), timeout=30)
    satirlar = out.decode().splitlines()
    assert len(satirlar) == 1, satirlar
    assert json.loads(satirlar[0])['result']['isError'] is False
    assert b'PRINT-KIRLILIGI' in err and b'FD1-KIRLILIGI' in err
