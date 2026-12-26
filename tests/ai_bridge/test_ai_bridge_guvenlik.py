"""Tehdit ⟷ önlem testleri. Bölüm başlıkları (T1–T8) tehdit listesidir."""
import json
import logging
import os
import pathlib
import re
import signal
import stat
import subprocess
import sys
import time

import pytest

from hrma.ai_bridge import executables, limits, process, tickets, wiring
from hrma.ai_bridge.codex_client import ALLOWED_METHODS
from hrma.ai_bridge.executables import ProviderUnavailable
from hrma.ai_bridge.routes import TOKEN_HEADER, token_meta_tag
from hrma.ai_bridge.textsafe import StreamCleaner, clean_text, login_url_allowed
from tests.ai_bridge.conftest import yasiyor

KOK = pathlib.Path(__file__).resolve().parents[2]
PAKET = KOK / 'hrma' / 'ai_bridge'
YOLLAR = ['/check', '/message', '/interrupt', '/new', '/approval', '/login/start',
          '/login/input', '/login/open', '/login/cancel', '/install-page']


# -- T1: başka site / DNS yeniden bağlama / belirteçsiz yerel istemci -------

@pytest.mark.parametrize('degisim,kod', [
    ({'Host': 'evil.example:{p}'}, 'host_not_allowed'),
    ({'Host': '127.0.0.1:1'}, 'host_not_allowed'),
    ({'Host': '127.0.0.1'}, 'host_not_allowed'),
    ({'Origin': 'http://evil.example'}, 'origin_not_allowed'),
    ({'Origin': 'http://127.0.0.1:1'}, 'origin_not_allowed'),
    ({'Origin': 'http://localhost:{p}'}, 'origin_not_allowed'),
    ({'Origin': 'null'}, 'origin_not_allowed'),
    ({'Origin': None}, 'origin_missing'),
    ({'Sec-Fetch-Site': 'cross-site'}, 'cross_site'),
    ({'Sec-Fetch-Site': 'same-site'}, 'cross_site'),
    ({TOKEN_HEADER: None}, 'token_invalid'),
    ({TOKEN_HEADER: 'x' * 43}, 'token_invalid'),
    ({TOKEN_HEADER: 'ğ'.encode('utf-8').decode('latin-1')}, 'token_invalid'),
])
def test_yabanci_istek_her_ucta_reddedilir(duzenek, degisim, kod):
    ek = {k: (v.replace('{p}', str(duzenek.port)) if v else v) for k, v in degisim.items()}
    for yol in YOLLAR:
        r = duzenek.ham('POST', yol, {'provider': 'claude'}, **ek)
        assert (r.status_code, r.get_json()['error']) == (403, kod), yol
        assert 'Access-Control-Allow-Origin' not in r.headers
    if kod != 'origin_missing':
        r = duzenek.ham('GET', '/events?provider=claude', **ek)
        assert r.get_json()['error'] == kod
    assert duzenek.kayitlar('argv') == []       # hiçbir süreç başlamadı


def test_geri_dongu_olmayan_baglanti_reddedilir(duzenek):
    r = duzenek.istemci.get('/api/ai-bridge/events?provider=claude',
                            headers=duzenek.basliklar(),
                            environ_overrides={'REMOTE_ADDR': '192.168.1.5'})
    assert r.get_json()['error'] == 'peer_not_loopback'


def test_butun_uclar_kapidan_gecer(duzenek):
    """Yeni uç eklenirse bu liste ve kapı testi onu da kapsasın."""
    uclar = {str(k) for k in duzenek.app.url_map.iter_rules()
             if str(k).startswith('/api/ai-bridge')}
    assert uclar == {'/api/ai-bridge' + y for y in YOLLAR + ['/events']}


def test_belirtec_adrese_yazilmaz_her_acilista_yeni(duzenek):
    from hrma.ai_bridge.manager import Bridge
    r = duzenek.ham('GET', f'/events?provider=claude&token={duzenek.kopru.token}',
                    **{TOKEN_HEADER: None})
    assert r.status_code == 403
    assert Bridge().token != duzenek.kopru.token
    assert len(duzenek.kopru.token) >= 43
    assert duzenek.kopru.token in token_meta_tag(duzenek.kopru)
    js = (KOK / 'hrma/static/js/ai_bridge_panel.js').read_text('utf-8')
    assert 'localStorage' not in js and 'sessionStorage' not in js


# -- T2: istek metni komut satırına / ortama / yola giremez -----------------

KOTU = '--dangerously-skip-permissions; $(touch /tmp/x) `id` \x00 "\' && ../../etc'


def test_istek_metni_argv_ortam_ve_yola_girmez(duzenek, saglayici):
    duzenek.post('/message', provider=saglayici, text='merhaba ' + KOTU, context=KOTU)
    duzenek.bekle(saglayici, lambda d, o: duzenek.turler('turn_finished'))
    argv = [a for a in duzenek.kayitlar('argv')]
    assert any(a[1] in ('app-server', '-p') for a in argv)
    # --dangerously… yalnız istekte geçer; argv'nin hiçbir öğesinde yoktur.
    assert 'dangerously' not in json.dumps(argv)
    assert 'touch' not in json.dumps(duzenek.kayitlar('env'))
    assert duzenek.kayitlar('cwd')[-1] == os.path.realpath(
        duzenek.projeler / limits.WORKSPACE_DIRNAME)


@pytest.mark.parametrize('govde,kod', [
    ({'provider': 'bash', 'text': 'x'}, 'provider_unknown'),
    ({'provider': '../codex', 'text': 'x'}, 'provider_unknown'),
    ({'provider': 'codex'}, 'fields_invalid'),
    ({'provider': 'codex', 'text': 'x', 'argv': ['sh']}, 'fields_invalid'),
    ({'provider': 'codex', 'text': ['x']}, 'fields_invalid'),
    ({'provider': 'codex', 'text': '  '}, 'text_empty'),
    ({'provider': 'codex', 'text': 'a' * (limits.MAX_MESSAGE_CHARS + 1)}, 'text_too_long'),
    ({'provider': 'codex', 'text': 'a' * (limits.MAX_BODY_BYTES + 1)}, 'body_too_large'),
])
def test_bozuk_govde_adiyla_reddedilir(duzenek, govde, kod):
    r = duzenek.ham('POST', '/message', govde)
    assert r.status_code in (400, 413) and r.get_json()['error'] == kod
    assert duzenek.kayitlar('argv') == []


def test_giris_kodu_tek_satir_ascii(duzenek):
    for metin in ('a\nb', 'ş', '\x1b[A', 'x' * 3000, ''):
        r = duzenek.post('/login/input', provider='claude', text=metin)
        assert r.status_code == 400, repr(metin)


def test_kabuk_hicbir_yerde_yok():
    for yol in PAKET.glob('*.py'):
        kaynak = yol.read_text('utf-8')
        assert 'shell=True' not in kaynak, yol.name
        assert not re.search(r'os\.(system|popen)\(|\beval\(|\bexec\(', kaynak), yol.name


def test_calistirilabilir_yalniz_guvenli_yoldan(tmp_path, monkeypatch):
    ev, kotu, iyi = tmp_path / 'ev', tmp_path / 'kotu', tmp_path / 'iyi'
    for d in (ev, kotu, iyi):
        d.mkdir()
    monkeypatch.setattr(executables, '_candidate_dirs', executables._candidate_dirs)
    monkeypatch.setenv('HOME', str(ev))
    # Göreli ve boş PATH girdileri: çalışma dizinindeki dosya bulunamaz.
    (tmp_path / 'claude').write_text('#!/bin/sh\n')
    (tmp_path / 'claude').chmod(0o755)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('PATH', '.::' + str(kotu) + ':' + str(iyi))
    dizinler = executables._candidate_dirs('claude')
    assert all(os.path.isabs(d) for d in dizinler)
    monkeypatch.setattr(executables, '_candidate_dirs', lambda p: [str(kotu), str(iyi)])
    with pytest.raises(ProviderUnavailable) as h:
        executables.find_executable('claude')
    assert h.value.code == 'not_installed'
    (kotu / 'claude').write_text('#!/bin/sh\n')
    (kotu / 'claude').chmod(0o757)              # herkes yazabilir
    with pytest.raises(ProviderUnavailable) as h:
        executables.find_executable('claude')
    assert h.value.code == 'insecure_executable'
    (iyi / 'claude').write_text('#!/bin/sh\n')
    (iyi / 'claude').chmod(0o755)
    assert executables.find_executable('claude') == [str(iyi / 'claude')]
    with pytest.raises(ValueError):
        executables.find_executable('sh')


# -- T3: sağlayıcının kabuk / dosya / yabancı araç erişimi ------------------

def test_claude_argv_araclari_kapatir():
    a = wiring.claude_args('/x/mcp.json', 'kimlik', False)
    assert a[0] == '-p' and '--bare' not in a
    assert a[a.index('--tools') + 1] == ''
    for bayrak in ('--restricted', '--strict-mcp-config', '--disable-slash-commands'):
        assert bayrak in a
    izinli = a[a.index('--allowedTools') + 1].split(',')
    assert izinli == [f'mcp__hrma_panel__{t}' for t in wiring.READ_ONLY_TOOLS]
    assert not any('save' in t or 'export' in t for t in izinli)
    assert not any('dangerous' in x or 'bypass' in x for x in a)


def test_yazan_araclar_mcp_beyanindan_turetilir():
    assert wiring.WRITE_TOOLS == ('hrma_export_step', 'hrma_save_project')
    assert set(wiring.WRITE_TOOLS) | set(wiring.READ_ONLY_TOOLS) == set(wiring.TOOL_NAMES)


def test_codex_argv_araclari_kapatir():
    o = wiring.codex_overrides(['py', '-B'])
    assert o['sandbox_mode'] == 'read-only' and o['web_search'] == 'disabled'
    assert o['notify'] == []
    assert all(o['features.' + n] is False for n in wiring.CODEX_FEATURES_MUST_BE_OFF)
    assert o['mcp_servers.hrma_panel.default_tools_approval_mode'] == 'writes'
    g = o['approval_policy']['granular']
    assert [k for k, v in g.items() if v] == ['mcp_elicitations']


def test_codex_istemcisi_tehlikeli_yontemleri_gonderemez(duzenek):
    yasak = ('command/exec', 'thread/shellCommand', 'fs/writeFile', 'fs/readFile',
             'config/value/write', 'config/batchWrite', 'account/logout',
             'mcpServer/tool/call', 'plugin/install')
    assert not ALLOWED_METHODS & set(yasak)
    with pytest.raises(ValueError):
        duzenek.kopru.sessions['codex']._rpc('command/exec', {})


@pytest.mark.parametrize('mod,kod', [
    ('kabuk_acik', 'tools_not_closed'), ('kabuk_listede_yok', 'tools_not_closed'),
    ('sandbox_acik', 'sandbox_not_readonly'),
    ('yazilabilir_sandbox', 'sandbox_not_readonly'), ('ag_acik', 'sandbox_not_readonly'),
    ('politika_degisti', 'approval_policy_changed'),
    ('kabuk_sorulur', 'approval_policy_changed'),
    ('denetci_degisti', 'approval_policy_changed'),
    ('yabanci_sunucu', 'foreign_mcp_server')])
def test_codex_beklenti_tutmazsa_sohbet_baslamaz(duzenek, mod, kod):
    duzenek.mod(mod)
    son = duzenek.tur('codex', 'merhaba')
    assert (son['outcome'], son['code']) == ('failed', kod)
    assert duzenek.turler('message') == []
    assert not [m for m in duzenek.kayitlar('codex') if m.get('method') == 'turn/start']
    assert duzenek.kopru.sessions['codex'].proc is None


def test_codex_kullanicinin_sunuculari_kapatilir(duzenek):
    duzenek.tur('codex', 'merhaba')
    ac = [m for m in duzenek.kayitlar('codex') if m.get('method') == 'thread/start'][0]
    assert ac['params']['config'] == {
        'mcp_servers."kullanicinin.sunucusu".enabled': False}
    # İç içe tablo HRMA'nın kendi sunucusunu da silerdi: araçlar gelmeliydi.
    assert 'mcp_unavailable' not in [o['code'] for o in duzenek.turler('notice')]
    assert ac['params']['sandbox'] == 'read-only'
    # Kullanıcının MCP ortam değerleri HRMA'da kalmaz.
    assert 'sir-degeri' not in repr(vars(duzenek.kopru.sessions['codex']))


def test_codex_ic_kaynak_listesi_sohbeti_kesmez(duzenek):
    son = duzenek.tur('codex', 'kaynaklar')
    assert son['outcome'] == 'completed'
    assert duzenek.turler('tool_started') == []


def test_codex_ic_arac_baska_sunucuyu_okuyamaz(duzenek):
    son = duzenek.tur('codex', 'yabanciarac')
    assert (son['outcome'], son['code']) == ('failed', 'foreign_mcp_server')


def test_codex_deneysel_yetenek_bildirilir(duzenek):
    """Ayrıntılı onay politikası bu yetenek olmadan reddedilir (codex-cli 0.179.0)."""
    duzenek.tur('codex', 'merhaba')
    ilk = [m for m in duzenek.kayitlar('codex') if m.get('method') == 'initialize'][0]
    assert ilk['params']['capabilities'] == {'experimentalApi': True}


def test_codex_kabuk_calisirsa_surec_kapatilir(duzenek):
    son = duzenek.tur('codex', 'kabuk-calisti')
    assert son['code'] == 'unexpected_tools'
    time.sleep(1.2)
    duzenek.yokla('codex')
    assert 'GÖRÜNMEMELİ' not in json.dumps(duzenek.olaylar, ensure_ascii=False)


@pytest.mark.parametrize('mod,kod', [('kabuk_acik', 'unexpected_tools'),
                                     ('init_yok', 'init_missing')])
def test_claude_beklenti_tutmazsa_surec_kapatilir(duzenek, mod, kod):
    duzenek.mod(mod)
    son = duzenek.tur('claude', 'merhaba')
    assert (son['outcome'], son['code']) == ('failed', kod)
    assert duzenek.turler('message') == [] and duzenek.turler('text_delta') == []


def test_kullanici_metni_claude_komutu_olamaz(duzenek):
    for metin in ('/config theme=x', '@/etc/passwd oku', '  /model y'):
        duzenek.tur('claude', metin)
    giden = [m['message']['content'][0]['text'] for m in duzenek.kayitlar('claude')
             if m['type'] == 'user']
    assert giden == ['User message: /config theme=x', '@ /etc/passwd oku',
                     'User message:   /model y']


def test_kullanici_ayar_dosyalari_degismez(duzenek, saglayici, tmp_path, monkeypatch):
    ev = tmp_path / 'ev'
    for ad in ('.claude/settings.json', '.codex/config.toml', '.claude.json'):
        (ev / ad).parent.mkdir(parents=True, exist_ok=True)
        (ev / ad).write_text('dokunma')
    once = {p: p.stat().st_mtime_ns for p in ev.rglob('*')}
    monkeypatch.setenv('HOME', str(ev))
    duzenek.tur(saglayici, 'merhaba')
    assert {p: p.stat().st_mtime_ns for p in ev.rglob('*')} == once


# -- T4: çalışma dizini ve özel dosyalar ------------------------------------

def test_calisma_dizini_bos_olmali(duzenek, saglayici):
    d = duzenek.projeler / limits.WORKSPACE_DIRNAME
    d.mkdir()
    (d / 'AGENTS.md').write_text('kötü yönerge')
    assert duzenek.tur(saglayici, 'merhaba')['code'] == 'workspace_not_empty'
    (d / 'AGENTS.md').unlink()
    (d / '.DS_Store').write_text('')
    assert duzenek.tur(saglayici, 'merhaba')['outcome'] == 'completed'


def test_calisma_dizini_sembolik_bagsa_reddedilir(duzenek, saglayici, tmp_path):
    (tmp_path / 'baska').mkdir()
    (duzenek.projeler / limits.WORKSPACE_DIRNAME).symlink_to(tmp_path / 'baska')
    assert duzenek.tur(saglayici, 'merhaba')['code'] == 'workspace_unsafe'


@pytest.mark.skipif(os.name == 'nt', reason='POSIX izinleri')
def test_ozel_dizin_izinleri_ve_silinmesi(duzenek):
    duzenek.tur('claude', 'merhaba')
    ozel = pathlib.Path(duzenek.kopru.private_dir())
    assert stat.S_IMODE(ozel.stat().st_mode) == 0o700
    assert stat.S_IMODE((ozel / 'claude_mcp.json').stat().st_mode) == 0o600
    duzenek.kopru.shutdown()
    assert not ozel.exists()


# -- T5: onay bileti --------------------------------------------------------

def test_bilet_tek_kullanimlik_ve_cagriya_bagli(tmp_path):
    d, arg = str(tmp_path), {'name': 'A', 'overwrite': False}
    assert not tickets.consume_ticket(d, 'hrma_save_project', arg, 60)
    tickets.write_ticket(d, 'hrma_save_project', arg)
    assert not tickets.consume_ticket(d, 'hrma_save_project', dict(arg, overwrite=True), 60)
    assert not tickets.consume_ticket(d, 'hrma_export_step', arg, 60)
    assert tickets.consume_ticket(d, 'hrma_save_project', arg, 60)
    assert not tickets.consume_ticket(d, 'hrma_save_project', arg, 60)


def test_bilet_bayatlar(tmp_path):
    yol = tickets.write_ticket(str(tmp_path), 't', {})
    pathlib.Path(yol).write_text(repr(time.time() - 500))
    assert not tickets.consume_ticket(str(tmp_path), 't', {}, 120)


def test_yanitlanmayan_onay_reddedilir(duzenek, saglayici, monkeypatch):
    monkeypatch.setattr(limits, 'APPROVAL_TIMEOUT_S', 0.3)
    monkeypatch.setattr(limits, 'WATCHDOG_PERIOD_S', 0.1)
    duzenek.tur(saglayici, 'kaydet')
    assert duzenek.turler('approval_resolved')[0]['decision'] == 'expired'
    assert duzenek.kaydedilen_projeler() == []


# -- T6: süreç ağacı --------------------------------------------------------

@pytest.mark.skipif(os.name == 'nt', reason='Windows yolu denenmedi')
def test_kapanista_torunlar_dahil_agac_olur(duzenek, saglayici):
    duzenek.tur(saglayici, 'torun')
    kok = duzenek.kopru.sessions[saglayici].proc.popen.pid
    pidler = duzenek.kayitlar('torun') + duzenek.kayitlar('mcp_pid') + [kok]
    assert len(pidler) == 3 and all(yasiyor(p) for p in pidler)
    duzenek.kopru.shutdown()
    time.sleep(0.2)
    assert [p for p in pidler if yasiyor(p)] == []


def test_kapanirken_acilan_surec_kalmaz(duzenek, saglayici):
    """Kapatma, sağlayıcı süreci tam açılırken gelir."""
    oturum = duzenek.kopru.sessions[saglayici]
    duzenek.tur(saglayici, 'merhaba')
    oturum.stop_process()
    oturum.closed = True                        # shutdown() ilk bunu yazar
    son = duzenek.tur(saglayici, 'merhaba')
    assert son['code'] == 'shutdown' and oturum.proc is None
    time.sleep(0.2)
    assert [p for p in duzenek.kayitlar('mcp_pid') if yasiyor(p)] == []


def test_acilirken_yeni_sohbet_denirse_ileti_gitmez(duzenek, saglayici, monkeypatch):
    oturum = duzenek.kopru.sessions[saglayici]
    ad = '_start' if saglayici == 'claude' else '_open_thread'
    asil = getattr(oturum, ad)

    def ac(*a):
        asil(*a)
        oturum.turn = None                      # new_chat() turu bıraktı
    monkeypatch.setattr(oturum, ad, ac)
    duzenek.post('/message', provider=saglayici, text='merhaba GITMEMELI')
    son = time.monotonic() + 15
    while oturum.turn is not None and time.monotonic() < son:
        time.sleep(0.02)
    time.sleep(0.3)
    assert 'GITMEMELI' not in json.dumps(duzenek.kayitlar(saglayici))


def test_denetim_sirasinda_ileti_gonderilebilir(duzenek, saglayici):
    duzenek.tur(saglayici, 'merhaba')
    duzenek.kopru.sessions[saglayici].stop_process()
    duzenek.post('/check', provider=saglayici)
    assert duzenek.tur(saglayici, 'merhaba')['outcome'] == 'completed'


def test_panel_kaybolunca_surec_kapanir(duzenek, saglayici, monkeypatch):
    monkeypatch.setattr(limits, 'WATCHDOG_PERIOD_S', 0.1)
    duzenek.tur(saglayici, 'merhaba')
    pid = duzenek.kopru.sessions[saglayici].proc.popen.pid
    monkeypatch.setattr(limits, 'LEASE_IDLE_S', 0.2)
    son = time.monotonic() + 15
    while yasiyor(pid) and time.monotonic() < son:
        time.sleep(0.05)                        # yoklama YOK
    assert not yasiyor(pid)


def test_bosta_kalan_surec_kapanir(duzenek, saglayici, monkeypatch):
    monkeypatch.setattr(limits, 'WATCHDOG_PERIOD_S', 0.1)
    duzenek.tur(saglayici, 'merhaba')
    pid = duzenek.kopru.sessions[saglayici].proc.popen.pid
    monkeypatch.setattr(limits, 'IDLE_STOP_S', 0.2)
    duzenek.bekle(saglayici, lambda d, o: d['process'] == 'stopped')
    time.sleep(0.2)
    assert not yasiyor(pid)


def test_uzun_suredir_acik_programda_yeni_surec_kapanmaz(duzenek, saglayici, monkeypatch):
    """25 Ara 2026: HRMA 15 dakikadan uzun açıkken bekçi yeni açılan Codex'i boşta sayıp kapatıyordu."""
    monkeypatch.setattr(limits, 'WATCHDOG_PERIOD_S', 0.02)
    s = duzenek.kopru.sessions[saglayici]
    for _ in range(3):
        s.stop_process()
        s.last_activity = time.monotonic() - 10 * limits.IDLE_STOP_S
        duzenek.post('/check', provider=saglayici)
        duzenek.bekle(saglayici, lambda d, o: d['checked'] and not d['checking'])
        time.sleep(0.15)
        d = s.snapshot()
        assert d['problem'] is None and d['auth'] == 'signed_in'
        assert saglayici != 'codex' or d['process'] == 'ready'
    assert duzenek.tur(saglayici, 'merhaba')['outcome'] == 'completed'


@pytest.mark.skipif(os.name == 'nt', reason='POSIX')
def test_sigterm_dinlemeyen_surec_oldurulur(tmp_path):
    kod = ('import signal,time,sys;signal.signal(signal.SIGTERM,signal.SIG_IGN);'
           'print("hazir",flush=True);time.sleep(300)')
    satir = []
    p = process.ManagedProcess([sys.executable, '-c', kod], str(tmp_path), dict(os.environ),
                               lambda _p, b: satir.append(b), lambda _p, c: None)
    p.start()
    son = time.monotonic() + 10
    while not satir and time.monotonic() < son:
        time.sleep(0.02)
    p.stop(0.2)
    assert p.popen.returncode == -signal.SIGKILL


@pytest.mark.skipif(os.name == 'nt', reason='POSIX')
def test_hrma_aniden_olurse_stdin_kapanir(tmp_path):
    """os._exit / çökme: boru kapanır; stdin sonunu dinleyen süreç biter."""
    ana = subprocess.Popen([sys.executable, '-c', (
        'import os,sys\n'
        'from hrma.ai_bridge.process import ManagedProcess\n'
        'p=ManagedProcess([sys.executable,"-c","import sys;sys.stdin.read()"],'
        f'{str(tmp_path)!r},dict(os.environ),lambda a,b:None,lambda a,b:None)\n'
        'p.start()\nprint(p.popen.pid,flush=True)\nos._exit(0)\n')],
        cwd=str(KOK), stdout=subprocess.PIPE)
    pid = int(ana.stdout.readline())
    ana.wait(timeout=20)
    son = time.monotonic() + 10
    while yasiyor(pid) and time.monotonic() < son:
        time.sleep(0.05)
    assert not yasiyor(pid)


# -- T7: çıktı güvenilmez ve sınırlı ----------------------------------------

def test_kacis_dizileri_suzulur(duzenek, saglayici):
    duzenek.tur(saglayici, 'ansi')
    for metin in (duzenek.turler('message')[0]['text'],
                  ''.join(o['text'] for o in duzenek.turler('text_delta'))):
        assert metin == '<b>x</b>kırmızı'       # HTML metin olarak kalır


@pytest.mark.parametrize('ham,temiz', [
    ('\x1b]8;;http://kotu\x07tık\x1b]8;;\x07', 'tık'),
    ('\x1b]0;başlık\x1b\\a', 'a'), ('a\x9b31mb', 'ab'), ('\x1bPq..\x1b\\z', 'z'),
    ('a\x00\x07\x08b\tc\n', 'ab\tc\n'), ('x\u202ey\u2066z', 'xyz'), ('\ud800', '\ufffd')])
def test_metin_temizligi(ham, temiz):
    assert clean_text(ham) == temiz
    akis = StreamCleaner()
    assert ''.join(akis.feed(c) for c in ham) + akis.flush() == temiz


def test_tur_cikti_siniri(duzenek):
    son = duzenek.tur('codex', 'sel')
    assert son['outcome'] == 'interrupted'
    assert [o['code'] for o in duzenek.turler('notice')] == ['output_limit']
    toplam = sum(len(o['text']) for o in duzenek.turler('text_delta'))
    assert toplam <= limits.MAX_TURN_CHARS


def test_dev_satir_atilir_sohbet_surer(duzenek):
    duzenek.tur('codex', 'dev-satir')
    assert duzenek.turler('message')[-1]['text'] == 'Satır geçti'
    assert any(o['code'] == 'line_dropped' for o in duzenek.turler('notice'))


@pytest.mark.parametrize('adres,izin', [
    ('https://auth.openai.com/oauth/authorize?x=1', True),
    ('http://auth.openai.com/', False), ('https://auth.openai.com.evil.example/', False),
    ('https://evil.example/?https://auth.openai.com/', False),
    ('https://auth.openai.com@evil.example/', False),
    ('https://auth.openai.com:444/', False),
    ('https://auth.openai.com/"&open -a Calculator', False),
    ('https://auth.openai.com/\nx', False), ('javascript:alert(1)', False),
    ('file:///etc/passwd', False), (None, False),
    ('https://auth.openai.com/' + 'a' * 5000, False)])
def test_giris_adresi_beyaz_liste(adres, izin):
    assert login_url_allowed('codex', adres) is izin


# -- T8: gizlilik -----------------------------------------------------------

def test_gunlukte_ve_olaylarda_kisisel_veri_yok(duzenek, saglayici, caplog, capfd):
    caplog.set_level(logging.DEBUG)
    duzenek.tur(saglayici, 'merhaba COKGIZLISOHBET')
    duzenek.tur(saglayici, 'hata')
    duzenek.tur(saglayici, 'coken')
    duzenek.post('/message', provider=saglayici, text='merhaba', olmayan='COKGIZLISOHBET')
    gunluk = caplog.text + ''.join(capfd.readouterr())
    for iz in ('gizli@example.com', 'COKGIZLISOHBET', duzenek.kopru.token, 'Merhaba dünya'):
        assert iz not in gunluk
    durum = json.dumps(duzenek.yokla(saglayici))
    assert 'gizli@example.com' not in durum + json.dumps(duzenek.olaylar)
    for yol in duzenek.projeler.rglob('*'):
        assert not yol.is_file(), yol           # sohbet diske yazılmadı


def test_ic_hata_iz_ve_metin_sizdirmaz(duzenek, caplog, monkeypatch):
    def patla(*a, **k):
        raise RuntimeError('COKGIZLISOHBET')
    monkeypatch.setattr(duzenek.kopru.sessions['codex'], 'send', patla)
    r = duzenek.post('/message', provider='codex', text='x')
    assert r.status_code == 500 and r.get_json() == {
        'status': 'error', 'error': 'internal_error'}
    assert 'COKGIZLISOHBET' not in caplog.text and 'RuntimeError' in caplog.text


def test_yuvali_oturum_isaretleri_gecmez_giris_yontemi_korunur():
    taban = {'PATH': '/usr/bin', 'CLAUDECODE': '1', 'CLAUDE_CODE_SESSION_ID': 'x',
             'CLAUDE_CODE_MESSAGING_TOKEN': 't', 'CODEX_SANDBOX': 's',
             'CLAUDE_CODE_USE_BEDROCK': '1', 'ANTHROPIC_API_KEY': 'k',
             'CLAUDE_CONFIG_DIR': '/c', 'CODEX_HOME': '/h'}
    env = executables.build_env('claude', ['/opt/x/claude'], taban)
    assert not {'CLAUDECODE', 'CLAUDE_CODE_SESSION_ID', 'CLAUDE_CODE_MESSAGING_TOKEN',
                'CODEX_SANDBOX'} & set(env)
    assert {'CLAUDE_CODE_USE_BEDROCK', 'ANTHROPIC_API_KEY', 'CLAUDE_CONFIG_DIR',
            'CODEX_HOME'} <= set(env)
    assert env['PATH'].split(':')[0] == '/opt/x'
    assert env['ENABLE_CLAUDEAI_MCP_SERVERS'] == 'false'
    assert 'ENABLE_CLAUDEAI_MCP_SERVERS' not in executables.build_env(
        'codex', ['/opt/x/codex'], taban)


def test_ice_aktarma_surec_baslatmaz(duzenek):
    r = subprocess.run([sys.executable, '-c', (
        'import subprocess\n'
        'def yok(*a,**k): raise SystemExit("süreç açıldı")\n'
        'subprocess.Popen.__init__=yok\n'
        'import hrma.ai_bridge as b\n'
        'k=b.get_bridge(); assert k is b.get_bridge(); b.shutdown_all(); b.shutdown_all()')],
        cwd=str(KOK), capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
