# -*- coding: utf-8 -*-
"""İlk iki istek aynı anda gelince hesap 500 vermez (yarı yüklenmiş pandas).

plotly, başka iş parçacığının yüklemekte olduğu pandas'ı ``sys.modules``'ta
görüp ``pandas.Series`` okuyordu. Kapı: ilk API isteği pandas'ı TAM yükler;
o bitmeden hiçbir API isteği işlenmez."""
import json
import subprocess
import sys
from pathlib import Path

KOK = Path(__file__).resolve().parents[1]
BETIK = r'''
import contextlib, io, json, sys, threading, time
with contextlib.redirect_stdout(io.StringIO()):
    import hrma.app as u
once = 'pandas' in sys.modules
# Yüklemeyi yavaşlat: yarış penceresi yarım saniyeye açılır.
import builtins
asil = builtins.__import__
def yavas(name, globals=None, locals=None, fromlist=(), level=0):
    if name == 'pandas' and 'pandas' not in sys.modules:
        time.sleep(0.5)
    return asil(name, globals, locals, fromlist, level)
builtins.__import__ = yavas
goruldu = []
@u.app.before_request
def _bak():
    m = sys.modules.get('pandas')
    goruldu.append(m is None or hasattr(m, 'Series'))
def iste():
    u.app.test_client().post('/api/oxidizer-properties', json={})
t = [threading.Thread(target=iste) for _ in range(6)]
[x.start() for x in t]; [x.join() for x in t]
m = sys.modules.get('pandas')
sayfa_bekledi = None
print(json.dumps({'once': once, 'goruldu': goruldu, 'tam': bool(m and hasattr(m, 'Series'))}))
'''


def test_ilk_api_istekleri_yarim_pandas_gormez():
    r = subprocess.run([sys.executable, '-c', BETIK], cwd=str(KOK),
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-1500:]
    s = json.loads(r.stdout.strip().splitlines()[-1])
    assert s['once'] is False          # açılışa yük binmedi
    assert s['tam'] and len(s['goruldu']) == 6 and all(s['goruldu'])


def test_sayfa_istegi_pandas_beklemez():
    r = subprocess.run([sys.executable, '-c', (
        'import contextlib, io, sys\n'
        'with contextlib.redirect_stdout(io.StringIO()):\n'
        '    import hrma.app as u\n'
        "    k = u.app.test_client().get('/yeni').status_code\n"
        "print(k, 'pandas' in sys.modules)")], cwd=str(KOK),
        capture_output=True, text=True, timeout=120)
    assert r.stdout.split() == ['200', 'False'], r.stderr[-800:]
