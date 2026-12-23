"""MCP testlerinin ortak düzenekleri (test altyapısı; ürün verisi değil).

* :class:`SahteHrma` — standart kitaplık ``http.server`` ile yol başına
  hazır yanıt veren yerel sahte HRMA. Yalnız hata yollarını (422 aktarımı,
  yanlış içerik türü, kimliksiz port) sınamak içindir; motor sayısı
  üretmez.
* :class:`StdioIstemci` — ``python -m hrma.mcp``'yi alt süreç olarak açan,
  satır sonuyla ayrılmış JSON-RPC konuşan küçük istemci.
* :func:`modern_meta` — 2026-07-28 istek başı ``_meta``.
"""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KOK = pathlib.Path(__file__).resolve().parents[2]


def modern_meta(surum='2026-07-28', yetenek=True):
    m = {'io.modelcontextprotocol/protocolVersion': surum,
         'io.modelcontextprotocol/clientInfo': {'name': 'hrma-test', 'version': '0'}}
    if yetenek:
        m['io.modelcontextprotocol/clientCapabilities'] = {}
    return m


class SahteHrma:
    """``yanitlar[(metod, yol)] = (durum, içerik_tipi, gövde_bayt)``."""

    def __init__(self, yanitlar):
        self.yanitlar = dict(yanitlar)
        self.istekler = []
        dis = self

        class _H(BaseHTTPRequestHandler):
            def _cevap(self, metod):
                n = int(self.headers.get('Content-Length') or 0)
                govde = self.rfile.read(n) if n else b''
                dis.istekler.append((metod, self.path, govde))
                durum, tip, veri = dis.yanitlar.get(
                    (metod, self.path), (404, 'application/json', b'{"error":"not found"}'))
                self.send_response(durum)
                self.send_header('Content-Type', tip)
                self.send_header('Content-Length', str(len(veri)))
                self.end_headers()
                self.wfile.write(veri)

            def do_GET(self):
                self._cevap('GET')

            def do_POST(self):
                self._cevap('POST')

            def log_message(self, *a):
                pass

        self.sunucu = ThreadingHTTPServer(('127.0.0.1', 0), _H)
        self.port = self.sunucu.server_address[1]
        self.is_parcacigi = threading.Thread(target=self.sunucu.serve_forever, daemon=True)

    def __enter__(self):
        self.is_parcacigi.start()
        return self

    def __exit__(self, *a):
        self.sunucu.shutdown()
        self.sunucu.server_close()


def json_yanit(durum, obj):
    return (durum, 'application/json', json.dumps(obj).encode('utf-8'))


class StdioIstemci:
    def __init__(self, port, proje_dizini, ek_argv=()):
        self.p = subprocess.Popen(
            [sys.executable, '-m', 'hrma.mcp', '--port', str(port),
             '--projects-dir', str(proje_dizini), *ek_argv],
            cwd=str(KOK), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE)
        self._id = 0

    def yaz_ham(self, veri: bytes):
        self.p.stdin.write(veri)
        self.p.stdin.flush()

    def oku(self):
        satir = self.p.stdout.readline()
        assert satir.endswith(b'\n'), f'eksik çerçeve: {satir[:200]!r}'
        return json.loads(satir)

    def istek(self, method, params=None):
        self._id += 1
        msg = {'jsonrpc': '2.0', 'id': self._id, 'method': method}
        if params is not None:
            msg['params'] = params
        self.yaz_ham((json.dumps(msg) + '\n').encode('utf-8'))
        return self.oku()

    def bildirim(self, method, params=None):
        msg = {'jsonrpc': '2.0', 'method': method}
        if params is not None:
            msg['params'] = params
        self.yaz_ham((json.dumps(msg) + '\n').encode('utf-8'))

    def arac(self, ad, args):
        return self.istek('tools/call', {'name': ad, 'arguments': args,
                                         '_meta': modern_meta()})

    def kapat(self, sure=20):
        try:
            self.p.stdin.close()
        except OSError:
            pass
        kod = self.p.wait(timeout=sure)
        hata = self.p.stderr.read().decode('utf-8', 'replace')
        kalan = self.p.stdout.read()
        return kod, hata, kalan
