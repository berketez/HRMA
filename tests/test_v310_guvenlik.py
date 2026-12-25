"""3.1.0 yüzeyinin güvenlik bekçileri (T16, 24 Ara 2026).

Uç listesi HİÇBİR yerde elle yazılmaz: ``app.url_map``ten çıkar. Yeni bir uç
eklendiğinde aşağıdaki kapılardan geçmiyorsa test kırmızı olur.

Yamaya bağlı sınamalar yama bağlanana dek atlanır (nedeni yazılı): kanıt
dizini ``docs/scofield/raw/OH/V310/bit-guvenlik/yamalar``.
"""
import ast
import errno
import json
import os
import re
import socket
import struct
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

import pytest

from hrma import api_akis, api_gerilme, api_jet3b
from hrma.ai_bridge import textsafe, wiring
from hrma.app import app
from hrma.mcp import limits as mcp_limits
from hrma.mcp import tools as mcp_tools
from hrma.security import csp, peer_owner
from hrma.security.origin_gate import SIDE_EFFECT_GET_ENDPOINTS
from hrma.utils import job_process, projects, result_identity

KOK = Path(__file__).resolve().parents[1]
EV = {'Host': '127.0.0.1:8080', 'Origin': 'http://127.0.0.1:8080'}
YAZAN = {'POST', 'PUT', 'PATCH', 'DELETE'}
#: Zararsız işaret: sayfaya HTML olarak girerse öğe olur, metinse olmaz.
ISARET = '<b data-t16="1">T16</b>'


@pytest.fixture
def istemci(monkeypatch, tmp_path):
    monkeypatch.setenv('HRMA_PROJECTS_DIR', str(tmp_path / 'projeler'))
    monkeypatch.setitem(app.config, 'TESTING', False)
    return app.test_client()


@pytest.fixture
def is_yok(monkeypatch):
    """Süreç açılmaz; açma denemeleri (hedef, süre sınırı, bellek) yazılır."""
    acilan = []

    def _launch(self, target, arguments, threads, cwd):
        acilan.append((target, self.timeout_s, self.memory_limit_bytes))
        raise job_process.JobProcessError('denendi', 'test: süreç açılmadı')
    monkeypatch.setattr(job_process.ProcessJob, '_launch', _launch)
    return acilan


def _kurallar():
    return list(app.url_map.iter_rules())


def _yol(kural, deger='yok'):
    yol = kural.rule
    for ad in kural.arguments:
        yaz = '0' if ad in ('z', 'x', 'y') else deger
        yol = re.sub(r'<(?:[^:<>]+:)?%s>' % re.escape(ad), lambda m: yaz, yol)
    return yol


# --- 1. Köken, Host, yan etkili GET ----------------------------------------------

def test_her_uc_yabanci_host_ile_403(istemci):
    """DNS yeniden bağlama: okuma uçları dahil istisna yok."""
    gecen = []
    for k in _kurallar():
        for m in sorted(k.methods - {'OPTIONS'}):
            g = {'json': {}} if m in YAZAN else {}
            y = istemci.open(_yol(k), method=m,
                             headers={'Host': 'evil.example:8080'}, **g)
            if y.status_code != 403:
                gecen.append((m, k.rule, y.status_code))
    assert gecen == []


@pytest.mark.parametrize('koken', [
    'http://evil.example', 'null', 'http://127.0.0.1:5173', 'http://localhost'])
def test_her_yazan_uc_yabanci_kokene_403(istemci, is_yok, koken):
    gecen, n = [], 0
    for k in _kurallar():
        for m in sorted(k.methods & YAZAN):
            n += 1
            y = istemci.open(_yol(k), method=m, json={},
                             headers={'Host': EV['Host'], 'Origin': koken})
            if y.status_code != 403:
                gecen.append((m, k.rule, y.status_code))
    assert gecen == [] and n > 100 and is_yok == []


class _Izleyici:
    """Python denetim kancası: yazma, süreç açma, silme, dış bağlantı.

    Kanca sökülemez (CPython kuralı); ``acik`` kapalıyken hiçbir şey yazmaz.
    """
    OLAYLAR = {'subprocess.Popen', 'os.posix_spawn', 'os.fork', 'os.system',
               'os.remove', 'os.rename', 'os.rmdir', 'shutil.rmtree',
               'shutil.copyfile', 'webbrowser.open'}

    def __init__(self):
        self.acik, self.olay = False, []
        sys.addaudithook(self._kanca)

    def _kanca(self, ad, arg):
        if not self.acik:
            return
        if ad == 'open' and not isinstance(arg[0], int):
            kip, bayrak = arg[1], arg[2]
            if (isinstance(kip, str) and set(kip) & set('wax+')) or (
                    isinstance(bayrak, int)
                    and bayrak & (os.O_WRONLY | os.O_RDWR | os.O_CREAT)):
                self.olay.append((ad, str(arg[0])))
        elif ad == 'socket.connect':
            self.olay.append((ad, str(arg[1])))
        elif ad in self.OLAYLAR:
            self.olay.append((ad, str(arg)[:120]))


_IZ = _Izleyici()


def _get_yan_etkileri(istemci):
    """Yan etkili GET kümesinde OLMAYAN uçların siteler arası GET'te yaptığı
    yazma, silme, süreç açma ve bağlantılar: ``{uç adı: [olay]}``."""
    bulunan = {}
    for k in _kurallar():
        if 'GET' not in k.methods or k.endpoint == 'static' \
                or k.endpoint in SIDE_EFFECT_GET_ENDPOINTS:
            continue
        yol = _yol(k, 'hybrid' if 'tur' in k.arguments else 'yok')
        _IZ.olay.clear()
        _IZ.acik = True
        try:
            istemci.open(yol, headers={'Host': EV['Host'],
                                      'Sec-Fetch-Site': 'cross-site'})
        finally:
            _IZ.acik = False
        if _IZ.olay:
            bulunan[k.endpoint] = list(_IZ.olay)
    return bulunan


def test_okuma_ucu_yan_etki_yapmaz(istemci):
    """Diske yazan, süreç açan ya da ağa çıkan GET, köken kapısına
    (``SIDE_EFFECT_GET_ENDPOINTS``) yazılmadan eklenemez: çapraz sitedeki bir
    ``<img>`` onu tetikler."""
    istemci.get('/yeni/kilavuz', headers={'Host': EV['Host']})   # ısınma
    assert _get_yan_etkileri(istemci) == {}


def test_yan_etki_izleyicisi_gorur(istemci, monkeypatch, tmp_path):
    """İzleyicinin kendisi çalışıyor mu: okuma ucuna yazma konur."""
    def yazan():
        (tmp_path / 'iz').write_text('x')
        return ''
    monkeypatch.setitem(app.view_functions, 'ui_tasarim.yeni_tasarim', yazan)
    assert list(_get_yan_etkileri(istemci)) == ['ui_tasarim.yeni_tasarim']


# --- 2. Gövde ----------------------------------------------------------------------

_ALANLAR = ('motor_type', 'results', 'motor_data', 'request', 'kind', 'part',
            'level', 'inputs', 'source_identity', 'models', 'formats', 'unit',
            'saved', 'geometry', 'motor', 'fields', 'name', 'payload')
_BOZUK = {
    'nan': '{"motor_type":NaN,"results":{"thrust":NaN}}',
    'sonsuz': '{"motor_type":"liquid","level":Infinity,'
              '"results":{"thrust":-Infinity}}',
    'derin': '{"x":' + '[' * 100000 + ']' * 100000 + '}',
    'liste': json.dumps({k: [1] for k in _ALANLAR}),
    'metin': json.dumps({k: 'x' for k in _ALANLAR}),
    'dev_sayi': json.dumps({k: 1e308 for k in _ALANLAR}),
    'dev_tamsayi': '{"motor_type":' + '9' * 6000 + '}',
    'yarim_vekil': '{"motor_type":"\\ud800","project_name":"\\udfff",'
                   '"motor_data":{"motor_name":"\\ud800\\u0000"}}',
}


def _yeni_yazan_uclar():
    """3.0.7'de olmayan modüllerin yazan uçları (köprü kendi testinde)."""
    return [k for k in _kurallar() if k.methods & YAZAN and re.match(
        r'hrma\.(api_|ui_)', app.view_functions[k.endpoint].__module__)]


@pytest.mark.parametrize('ad', sorted(_BOZUK))
def test_bozuk_govde_500_vermez(istemci, is_yok, ad):
    kotu = []
    for k in _yeni_yazan_uclar():
        y = istemci.open(_yol(k), method=sorted(k.methods & YAZAN)[0],
                         headers=EV, data=_BOZUK[ad].encode(),
                         content_type='application/json')
        if y.status_code >= 500 or not y.is_json:
            kotu.append((k.rule, y.status_code))
    assert kotu == [] and is_yok == []


def test_govde_tavani_her_yeni_ucta(istemci, monkeypatch):
    monkeypatch.setitem(app.config, 'MAX_CONTENT_LENGTH', 64)
    for k in _yeni_yazan_uclar():
        y = istemci.open(_yol(k), method=sorted(k.methods & YAZAN)[0],
                         headers=EV, data=b'{"a":"' + b'x' * 200 + b'"}',
                         content_type='application/json')
        assert (y.status_code, y.is_json) == (413, True), k.rule


# --- 3. Yollar ---------------------------------------------------------------------

_YOL_ADLARI = ['..', '../kanarya', '..%2fkanarya', '%2e%2e%2f%2e%2e%2fkanarya',
               '..\\kanarya', '/etc/passwd', 'C:\\Windows\\win.ini', 'CON',
               'NUL.zip', 'a%00b', 'a' * 5000, '.', '~', '$HOME', '‥/kanarya']


def test_yol_argumani_dosyaya_kacamaz(istemci, tmp_path):
    """Yol argümanı alan bütün uçlar: iz dosyası hiçbir yanıtta görünmez."""
    kok = Path(projects.projects_dir())
    (kok / api_gerilme.SAVED_DIRNAME).mkdir(parents=True, exist_ok=True)
    for yer in (kok.parent, kok):
        for ad in ('kanarya', 'kanarya.zip', 'kanarya.hrma', 'kanarya.json'):
            (yer / ad).write_text('T16-KANARYA')
    n = 0
    for k in _kurallar():
        if not k.arguments or k.endpoint in SIDE_EFFECT_GET_ENDPOINTS:
            continue
        for deger in _YOL_ADLARI:
            for m in sorted(k.methods - {'OPTIONS', 'HEAD'}):
                y = istemci.open(_yol(k, deger), method=m, headers=EV,
                                 **({'json': {}} if m in YAZAN else {}))
                n += 1
                assert b'T16-KANARYA' not in y.data, (k.rule, deger)
                assert y.status_code != 500, (k.rule, deger[:40])
    assert n > 500


def test_kayitli_sonuc_adi_klasorden_cikamaz(istemci):
    """Windows'ta ``..\\ad`` tek yol parçasıdır, yönlendirici durdurmaz; son
    söz adın biçimindedir (24 onaltılık basamak)."""
    klasor = Path(api_gerilme.saved_dir())
    sonuc = json.dumps({'gizli': 'T16-KANARYA'}).encode()
    import hashlib
    for hedef in (klasor.parent / 'kanarya.zip', klasor / 'kanarya.zip'):
        with zipfile.ZipFile(hedef, 'w') as z:
            z.writestr('manifest.json', json.dumps({
                'schema': api_gerilme.SCHEMA, 'saved_at': 1.0, 'part': 'dome',
                'level': 'coarse', 'inputs': {}, 'verdict': {},
                'source_result_id': 'x',
                'result_sha256': hashlib.sha256(sonuc).hexdigest()}))
            z.writestr('result.json', sonuc)
    for ad in ('kanarya', os.path.join('..', 'kanarya'),
               str(klasor.parent / 'kanarya'), 'A' * 24, 'a' * 23, None, 5):
        assert api_gerilme.load_result(ad) is None, ad


def test_is_kimligi_tahmin_edilemez():
    """İş sonucunu veren uçlarda tek anahtar iş kimliğidir: en az 96 bit
    (``uuid4`` 122 bit)."""
    for yol in sorted((KOK / 'hrma').glob('api_*.py')):
        kod = yol.read_text('utf-8')
        if 'ProcessJob(' not in kod:
            continue
        m = re.search(r'\bid = secrets\.token_hex\((\d+)\)', kod)
        assert (m and int(m.group(1)) * 8 >= 96) or 'uuid4().hex' in kod, \
            yol.name


@pytest.mark.skipif(os.name == 'nt', reason='POSIX izinleri')
def test_is_dizini_yalniz_kullaniciya_acik(tmp_path):
    j = job_process.ProcessJob(
        'subprocess:call',
        {'args': [sys.executable, '-c', 'import time;time.sleep(60)']},
        timeout_s=90, work_root=str(tmp_path))
    kip = os.stat(j._folder).st_mode & 0o777
    j.cancel()
    assert j.wait(30) and kip == 0o700
    assert list(tmp_path.iterdir()) == []


# --- 4. Alt süreçler ---------------------------------------------------------------

#: Kabuk yalnız bu üç yerde. İlkinin metnine yalnız süreç grubu numarası girer;
#: ikincisi sabit metinle ekranı siler; üçüncüsü HRMA'nın kendi yazdığı kurulum
#: betiğini dosya yoluyla açar (içeriği: ``tests/test_self_install.py``).
_KABUK_IZNI = {('utils/job_process.py', '_guard_against_orphaning'),
               ('run_windows.py', 'clear_screen'),
               ('utils/self_install.py', 'launch_helper')}


def _surec_cagrilari():
    """``hrma/`` altındaki her süreç açma çağrısı: (dosya, işlev, düğüm)."""
    for yol in sorted((KOK / 'hrma').rglob('*.py')):
        agac = ast.parse(yol.read_text('utf-8'))
        islev = {}
        for f in ast.walk(agac):
            if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for d in ast.walk(f):
                    islev[id(d)] = f.name
        for d in ast.walk(agac):
            if not isinstance(d, ast.Call) \
                    or not isinstance(d.func, ast.Attribute):
                continue
            sahip = getattr(d.func.value, 'id', '')
            if (sahip == 'subprocess' and d.func.attr in (
                    'run', 'Popen', 'call', 'check_call', 'check_output')) \
                    or (sahip == 'os' and re.match(
                        r'system|popen|exec|spawn|posix_spawn', d.func.attr)):
                yield (yol.relative_to(KOK / 'hrma').as_posix(),
                       islev.get(id(d), ''), d)


def test_kabuk_ve_dize_komut_yok():
    kotu, n = [], 0
    for dosya, islev, d in _surec_cagrilari():
        n += 1
        kabuk = any(k.arg == 'shell' and getattr(k.value, 'value', 1)
                    is not False for k in d.keywords)
        dize = d.args and isinstance(d.args[0], (ast.Constant, ast.JoinedStr))
        ilk = d.args[0].elts[0] if d.args and isinstance(d.args[0], ast.List) \
            and d.args[0].elts else None
        sh = isinstance(ilk, ast.Constant) and str(ilk.value).rsplit(
            '/', 1)[-1] in ('sh', 'bash', 'zsh', 'cmd', 'cmd.exe', 'powershell')
        if (kabuk or dize or getattr(d.func.value, 'id', '') == 'os' or sh) \
                and (dosya, islev) not in _KABUK_IZNI:
            kotu.append((dosya, islev, d.lineno))
    assert kotu == [] and n >= 10


def test_her_is_sureyle_sinirli_ve_hedefi_sabit():
    """``ProcessJob`` çağrılarında süre sınırı yazılı; koşacak işlevin adı
    kaynakta sabittir (istekten gelmez)."""
    n = 0
    for yol in sorted((KOK / 'hrma').glob('api_*.py')):
        agac = ast.parse(yol.read_text('utf-8'))
        sabit = {t.id for d in ast.walk(agac) if isinstance(d, ast.Assign)
                 and isinstance(d.value, ast.Constant)
                 and str(d.value.value).startswith('hrma.')
                 for t in d.targets if isinstance(t, ast.Name)}
        for d in ast.walk(agac):
            if isinstance(d, ast.Call) \
                    and getattr(d.func, 'id', '') == 'ProcessJob':
                n += 1
                assert 'timeout_s' in {k.arg for k in d.keywords}, yol.name
                h = d.args[0]
                assert (isinstance(h, ast.Constant)
                        and h.value.startswith('hrma.')) or (
                    isinstance(h, ast.Name) and h.id in sabit), (
                    yol.name, d.lineno)
    assert n >= 11


def _yasiyor(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError as exc:
        return exc.errno == errno.EPERM


@pytest.mark.skipif(os.name == 'nt', reason='POSIX süreç grubu')
@pytest.mark.parametrize('bitis', ['iptal', 'sure'])
def test_torun_surec_kalmaz(tmp_path, bitis):
    """İşin açtığı ikili (yerel çözücü gibi) de durur; SIGTERM'i yok saysa da."""
    iz = tmp_path / 'torun'
    betik = ("import subprocess,sys,signal,time;"
             "p=subprocess.Popen([sys.executable,'-c','import signal,time;"
             "signal.signal(15,signal.SIG_IGN);time.sleep(300)']);"
             f"open({str(iz)!r},'w').write(str(p.pid));time.sleep(300)")
    j = job_process.ProcessJob(
        'subprocess:call', {'args': [sys.executable, '-c', betik]},
        timeout_s=300 if bitis == 'iptal' else 12, grace_s=0.5)
    son = time.monotonic() + 100
    while not (iz.exists() and iz.read_text()) and time.monotonic() < son:
        time.sleep(0.05)
    if bitis == 'iptal':
        assert iz.exists()
        j.cancel()
    assert j.wait(60)
    if iz.exists():
        assert not _yasiyor(int(iz.read_text()))
    assert j.report()['survivors'] == []


@pytest.mark.skipif(os.name == 'nt', reason='Windows günlüğü boşaltılmaz')
def test_is_gunlugu_diski_doldurmaz(monkeypatch, tmp_path):
    monkeypatch.setattr(job_process, '_LOG_LIMIT_BYTES', 300_000)
    betik = ("import sys,time\nt=time.time()\n"
             "while time.time()-t<4:\n sys.stdout.write('u'*999+chr(10));"
             "sys.stdout.flush();time.sleep(0.0005)\nprint('SON')")
    j = job_process.ProcessJob(
        'subprocess:call', {'args': [sys.executable, '-c', betik]},
        timeout_s=120, work_root=str(tmp_path))
    boylar = []
    while not j.wait(0.05):
        try:
            boylar.append(os.path.getsize(os.path.join(j._folder, 'log.txt')))
        except OSError:
            pass
    assert j.state == 'done', j.report()['message']
    kuyruk = j.report()['log_tail']
    assert kuyruk.endswith('SON\n') and len(kuyruk) == 8000
    # Boşaltma çalıştı (boy en az bir kez düştü) ve sınır az aşıldı.
    assert any(b < a for a, b in zip(boylar, boylar[1:]))
    assert max(boylar) < 3_000_000


# --- 5. Yapay zekâ köprüsü ------------------------------------------------------------

def test_kopru_yazan_arac_kumesi():
    """Modelin yazabildiği iki şey: proje ve STEP paketi; ikisi de onaylı."""
    assert set(wiring.WRITE_TOOLS) == {'hrma_save_project', 'hrma_export_step'}


def test_onay_kartinda_sessiz_kesme_yok():
    k = textsafe.clean_args({f'a{i}': i for i in range(60)}, 400)
    assert k['[…]'] == '+20' and len(k) == textsafe.MAX_SHOWN_ITEMS + 1
    assert textsafe.clean_args(list(range(45)), 400)[-1] == '[…] +5'
    assert '[…]' not in textsafe.clean_args({'a': 1}, 400)


class _Oturum:
    """``ProviderSession``un onay ve özet yolu, sağlayıcısız."""

    def __new__(cls, tmp_path):
        from hrma.ai_bridge.session import ProviderSession

        class Host:
            def ticket_dir(self):
                return str(tmp_path)
        s = ProviderSession(Host())
        s.provider, s.turn = 'claude', 't'
        return s


def test_onay_karti_hrmanin_hesapladigi_motoru_gosterir(tmp_path):
    """Kart modelin anlattığını değil, o ``result_id``nin hesabını taşır."""
    s = _Oturum(tmp_path)
    s.tool_finished('c1', 'hrma_calculate_motor', True, {
        'result_id': 'res_1', 'motor_type': 'solid', 'summary': {
            'design_summary': {'performance': {'specific_impulse_s': 130.5}}}})
    s.ask_approval('hrma_save_project', {
        'name': 'A', 'result_id': 'res_1', 'overwrite': True}, lambda ok: None)
    s.ask_approval('hrma_save_project', {
        'name': 'B', 'result_id': 'res_2'}, lambda ok: None)
    bilinen, yabanci = [a for a in s.snapshot()['approvals']]
    assert bilinen['design']['motor_type'] == 'solid'
    assert bilinen['design']['metrics'][0]['value'] == 130.5
    assert bilinen['overwrites'] is True and yabanci['design'] is None


def test_yeni_sohbet_ozetleri_siler(tmp_path):
    s = _Oturum(tmp_path)
    s._forget_conversation = lambda: None
    s.tool_finished('c1', 'hrma_calculate_motor', True, {
        'result_id': 'res_1', 'motor_type': 'solid'})
    s.new_chat()
    assert s._designs == {}


# --- 6. Bağlantının sahibi (aynı makinedeki başka kullanıcı) --------------------------

@pytest.fixture
def sunucu():
    """Gerçek soketli küçük sunucu; her isteğin hükmünü yazar."""
    from flask import Flask, request
    from werkzeug.serving import make_server
    hukum = []
    a = Flask('sahip')

    @a.route('/<int:ms>')
    def _uc(ms):
        time.sleep(ms / 1000)
        hukum.append(peer_owner.rejection(request.environ))
        return 'x'
    s = make_server('127.0.0.1', 0, a, threaded=True)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    peer_owner._trusted.clear()
    yield s.server_port, hukum
    s.shutdown()


def _bekle(hukum, n=1):
    son = time.monotonic() + 20
    while len(hukum) < n and time.monotonic() < son:
        time.sleep(0.02)
    return hukum


gercek_soket = pytest.mark.skipif(not peer_owner.supported(),
                                  reason='bu platformda kapı yok (beyanlı)')


@gercek_soket
def test_kendi_sureclerimiz_gecer(sunucu):
    port, hukum = sunucu
    kod = ("import urllib.request,sys;"
           "urllib.request.urlopen('http://127.0.0.1:%s/0' % sys.argv[1])")
    subprocess.run([sys.executable, '-c', kod, str(port)], check=True)
    assert hukum == [None]


@gercek_soket
@pytest.mark.parametrize('sifirla', [False, True])
def test_yollayip_kapatan_istemci_reddedilir(sunucu, sifirla):
    """Sahibi okunamayan bağlantı kabul edilmez; yoksa isteği yollayıp soketi
    hemen kapatmak kapıyı aşardı."""
    port, hukum = sunucu
    s = socket.create_connection(('127.0.0.1', port))
    if sifirla:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER,
                     struct.pack('ii', 1, 0))
    s.sendall(b'GET /600 HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n')
    time.sleep(0.2)
    s.close()
    assert _bekle(hukum) == ['peer_other_user']


@gercek_soket
def test_baska_kullanici_reddedilir_ve_guven_suresi_dolar(sunucu, monkeypatch):
    """Çekirdek soketi bu kullanıcının süreçlerinde bulamazsa ret."""
    port, hukum = sunucu
    import urllib.request
    asil = peer_owner._mine
    monkeypatch.setattr(peer_owner, 'TRUST_S', 0.0)
    monkeypatch.setattr(peer_owner, '_mine', lambda l, f, only=None: (
        bool(only) and asil(l, f, only)))
    urllib.request.urlopen(f'http://127.0.0.1:{port}/0').read()
    assert hukum == ['peer_other_user']


@gercek_soket
def test_tablo_okunamazsa_kullanici_kilitlenmez(sunucu, monkeypatch, caplog):
    port, hukum = sunucu
    import urllib.request
    monkeypatch.setattr(peer_owner, '_mine', lambda *a, **k: False)
    monkeypatch.setattr(peer_owner, '_warned', [False])
    urllib.request.urlopen(f'http://127.0.0.1:{port}/0').read()
    assert hukum == [None] and 'peer owner check is off' in caplog.text


def test_linux_tablosu():
    """``proc(5)`` biçimi; kapanmış soketin 0 yazılan sahibi root sayılmaz."""
    bas = '  sl  local_address rem_address   st tx_queue rx_queue tr tm->when '\
          'retrnsmt   uid  timeout inode\n'
    def satir(yerel, uzak, durum, uid):
        return (f'   0: 0100007F:{yerel:04X} 0100007F:{uzak:04X} {durum} '
                f'00000000:00000000 00:00000000 00000000  {uid}        0 1\n')
    t = bas + satir(8080, 0, '0A', 1000).replace('0100007F:0000', '00000000:0000')
    assert peer_owner.linux_uid(t, 8080, 0) == 1000
    assert peer_owner.linux_uid(t + satir(5000, 8080, '01', 1001),
                                5000, 8080) == 1001
    assert peer_owner.linux_uid(t + satir(5000, 8080, '05', 0),
                                5000, 8080) is None


def test_kopru_uclari_sahibi_sorar(monkeypatch):
    """Belirteci veren uç ve bütün köprü uçları (``_guard``)."""
    monkeypatch.setattr(peer_owner, 'rejection', lambda e: 'peer_other_user')
    c = app.test_client()
    b = dict(EV, **{'X-HRMA-UI': '1', 'Sec-Fetch-Site': 'same-origin'})
    monkeypatch.setitem(app.config, 'HRMA_SELF_PORT', 8080)
    n = 0
    for k in _kurallar():
        if not k.endpoint.startswith(('ai_bridge.', 'ui_ai.')):
            continue
        m = 'POST' if 'POST' in k.methods else 'GET'
        y = c.open(_yol(k), method=m, headers=b,
                   **({'json': {}} if m == 'POST' else {}))
        d = y.get_json()        # yama 05 bağlıysa ret genel kapıdan gelir
        assert y.status_code == 403 and 'peer_other_user' in (
            d['error'], d.get('reason')), k.rule
        n += 1
    assert n >= 12


# --- 7. MCP ---------------------------------------------------------------------------

def test_mcp_yalniz_geri_donguye_baglanir():
    assert mcp_limits.HRMA_HOST == '127.0.0.1'
    for yol in (KOK / 'hrma' / 'mcp').glob('*.py'):
        kod = yol.read_text('utf-8')
        assert not re.search(r'urllib\.request|import requests|urlopen|'
                             r'subprocess|os\.system', kod), yol.name


def test_mcp_araclari_kapali_sema_ve_acik_beyan():
    for t in mcp_tools.TOOLS:
        assert t['inputSchema']['additionalProperties'] is False, t['name']
        assert isinstance(t['annotations']['readOnlyHint'], bool), t['name']
        assert t['annotations']['openWorldHint'] is False, t['name']


# --- 7b. Yeni arayüzün içerik politikası (yama 07) -------------------------------------

yama07 = pytest.mark.skipif(not hasattr(csp, 'policy_for'),
                            reason='yama 07_yeni_arayuz_csp bağlanmadı')


def _yeni_sayfalar():
    return [k.rule for k in _kurallar() if k.rule.startswith('/yeni')
            and 'GET' in k.methods and not k.arguments
            and not k.rule.endswith(('.js', '.json'))]


@yama07
def test_yeni_sayfalarda_betik_kaynagi_sinirli(istemci):
    import base64
    import hashlib
    sayfalar = _yeni_sayfalar()
    assert len(sayfalar) >= 10
    for yol in sayfalar:
        y = istemci.open(yol, headers={'Host': EV['Host']})
        p = y.headers['Content-Security-Policy']
        betik = next(d for d in p.split('; ') if d.startswith('script-src '))
        assert p.startswith(csp.CONTENT_SECURITY_POLICY)
        assert "connect-src 'self' data: blob:" in p and "'self'" in betik
        assert ("'unsafe-inline'" in betik) == (yol in csp.INLINE_PAGES), yol
        if yol in csp.INLINE_PAGES:
            continue
        # Sayfanın KENDİ satır içi betikleri çalışmaya devam eder.
        for metin in re.findall(r'<script>(.*?)</script>',
                                y.get_data(as_text=True), re.S):
            ozet = base64.b64encode(hashlib.sha256(
                metin.encode()).digest()).decode()
            assert f"'sha256-{ozet}'" in betik, yol
    eski = istemci.get('/solid', headers={'Host': EV['Host']})
    assert eski.headers['Content-Security-Policy'] \
        == csp.CONTENT_SECURITY_POLICY


@yama07
def test_yeni_arayuzde_izinsiz_satir_ici_olay_yok(istemci):
    """Politika ``onclick=…`` niteliğini çalıştırmaz: böyle bir satır yazılırsa
    düğme sessizce ölmesin, test kırmızı olsun."""
    metinler = {}
    for yol in set(_yeni_sayfalar()) - set(csp.INLINE_PAGES):
        html = istemci.open(yol, headers={'Host': EV['Host']}).get_data(
            as_text=True)
        metinler[yol] = re.sub(r'<script\b.*?</script>', '', html, flags=re.S)
        for u in re.findall(r'<script[^>]*\bsrc="(/[^"]+)"', html):
            if '/vendor/' not in u and u not in metinler:
                metinler[u] = istemci.open(u, headers={
                    'Host': EV['Host']}).get_data(as_text=True)
    for f in (KOK / 'hrma/static/ui/js').rglob('*.js'):
        kod = metinler[f.name] = f.read_text('utf-8')
        # Hibrit formunun kuralları niteliklerini de getirir: onu yükleyen
        # modülün ekranı ayrılmış olmalı.
        if "'/yeni/hibrit/form_kurallari.js'" in kod:
            assert f.name == 'kaynak.js' and {'/yeni/analiz', '/yeni/ucus'} \
                <= set(csp.INLINE_PAGES), f.name
    kotu = [(ad, m) for ad, t in metinler.items() for m in re.findall(
        r'''[\s'"]on[a-z]+=\\?["']([^"'\\]+)["'\\]''', t)
        if '(' in m]
    assert kotu == [] and len(metinler) > 60


# --- 8. Kayıtlı gerilme dosyası (yama 01) ------------------------------------------------

yama01 = pytest.mark.skipif(not hasattr(api_gerilme, 'read_manifest'),
                            reason='yama 01_kayitli_gerilme_dosyasi bağlanmadı')


def _kunye(kimlik, **ek):
    return json.dumps(dict({
        'schema': api_gerilme.SCHEMA, 'saved_at': 1.0, 'part': 'dome',
        'level': 'coarse', 'inputs': {}, 'verdict': {'status': 'pass',
                                                     'rows': []},
        'source_result_id': kimlik['result_id'], 'result_sha256': '',
        'field_sha256': ''}, **ek)).encode()


def _sifreli(ham):
    ham = bytearray(ham)
    for imza, uzaklik in ((b'PK\x01\x02', 8), (b'PK\x03\x04', 6)):
        i = ham.find(imza)
        while i != -1:
            ham[i + uzaklik] |= 1
            i = ham.find(imza, i + 4)
    return bytes(ham)


@yama01
@pytest.mark.parametrize('vaka', [
    'liste', 'zaman_metin', 'hukum_metin', 'derin', 'sifreli', 'bozuk_akis',
    'yalan_boy', 'zip_degil'])
def test_bozuk_kayit_listeyi_dusurmez(istemci, vaka):
    """Proje klasörüne gelen tek bozuk dosya, sağlam kayıtları gizlemez."""
    kimlik = result_identity.build_identity('solid', {'t16': 1})
    klasor = Path(api_gerilme.saved_dir())
    def yaz(ad, kunye):
        with zipfile.ZipFile(klasor / ad, 'w', zipfile.ZIP_DEFLATED) as z:
            z.writestr('manifest.json', kunye)
            z.writestr('result.json', '{}')
            z.writestr('field.bin', b'x')
    yaz('b' * 24 + '.zip', _kunye(kimlik))
    kotu = klasor / ('a' * 24 + '.zip')
    yaz(kotu.name, {
        'liste': b'[1]', 'zaman_metin': _kunye(kimlik, saved_at='x'),
        'hukum_metin': _kunye(kimlik, verdict='pass'),
        'derin': b'[' * 100000,
        'yalan_boy': b' ' * (api_gerilme.SAVED_MEMBER_LIMITS[
            'manifest.json'] + 1)}.get(vaka, _kunye(kimlik) * 50))
    if vaka == 'sifreli':
        kotu.write_bytes(_sifreli(kotu.read_bytes()))
    elif vaka == 'bozuk_akis':
        ham = bytearray(kotu.read_bytes())
        ham[60:70] = b'\xff' * 10
        kotu.write_bytes(bytes(ham))
    elif vaka == 'zip_degil':
        kotu.write_bytes(b'x')
    y = istemci.post('/api/stress-results', headers=EV,
                     json={'source_identity': kimlik})
    assert y.status_code == 200
    d = y.get_json()
    assert [r['id'] for r in d['results']] == ['b' * 24]
    assert d['unreadable'] == 1
    y = istemci.post('/api/stress-results/' + 'a' * 24 + '/open', headers=EV,
                     json={'source_identity': kimlik})
    assert (y.status_code, y.get_json()['error']) == (422, 'saved_result_broken')
    assert istemci.get('/api/stress-results/' + 'a' * 24 + '/field',
                       headers=EV).status_code == 422


# --- 9. Jet tahmini (yama 03) --------------------------------------------------------------

@pytest.mark.skipif(not hasattr(api_jet3b, '_take_estimate_slot'),
                    reason='yama 03_jet_tahmini_tek bağlanmadı')
def test_yeni_tahmin_eskisini_durdurur(istemci, monkeypatch):
    """Form her değiştiğinde yeni tahmin istenir: süreçler birikmez."""
    acik = []

    class Is(job_process.ProcessJob):
        def __init__(self, hedef, arg=None, **k):
            super().__init__('time:sleep', {}, **k)
            acik.append(self)

        def _launch(self, target, arguments, threads, cwd):
            # ``time.sleep`` adlı argüman almaz; 60 s bekleyen alt süreç.
            super()._launch('subprocess:call', {
                'args': [sys.executable, '-c', 'import time;time.sleep(60)']},
                threads, cwd)
    monkeypatch.setattr(api_jet3b, 'ProcessJob', Is)
    monkeypatch.setattr(api_jet3b, '_inputs', lambda: ({}, {}, None))
    kod = []

    def iste():
        kod.append(app.test_client().post(
            '/api/plume-jobs/estimate', json={}, headers=EV).status_code)
    isler = [threading.Thread(target=iste) for _ in range(4)]
    for i, t in enumerate(isler):
        t.start()
        son = time.monotonic() + 30
        while len(acik) <= i and time.monotonic() < son:
            time.sleep(0.02)
    for t in isler[:3]:
        t.join(40)
    yasayan = [p for p in acik if p.state == 'running']
    assert len(yasayan) == 1 and kod == [409, 409, 409]
    yasayan[0].cancel()
    isler[3].join(40)
    assert len(kod) == 4


def test_eszamanli_is_siniri_beyanli():
    """İş açan her modülde eşzamanlı iş sınırı var."""
    for yol in sorted((KOK / 'hrma').glob('api_*.py')):
        kod = yol.read_text('utf-8')
        if 'ProcessJob(' in kod:
            assert 'MAX_RUNNING' in kod or 'assembly_job_running' in kod, \
                yol.name
    assert api_akis.MAX_RUNNING <= 2
