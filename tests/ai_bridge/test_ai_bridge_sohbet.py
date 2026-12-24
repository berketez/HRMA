"""İki sağlayıcının AYNI olaylara çevrilmesi, araçlar, onay, durdurma.

Sahte app-server ve sahte CLI ile; HRMA'nın MCP sunucusu ve onay kapısı gerçek.
"""
import json
import time

import pytest

from tests.ai_bridge.conftest import yasiyor

pytestmark = pytest.mark.filterwarnings('ignore')


def test_sohbet_ortak_olaylara_cevrilir(duzenek, saglayici):
    son = duzenek.tur(saglayici, 'merhaba')
    assert son['outcome'] == 'completed'
    turler = [o['type'] for o in duzenek.olaylar]
    assert turler[:2] == ['user_message', 'turn_started']
    assert ''.join(o['text'] for o in duzenek.turler('text_delta')) == 'Merhaba dünya'
    ileti = duzenek.turler('message')
    assert [o['text'] for o in ileti] == ['Merhaba dünya']
    assert {o['msg'] for o in duzenek.turler('text_delta')} == {ileti[0]['msg']}


def test_ikinci_ileti_ayni_surece_gider(duzenek, saglayici):
    duzenek.tur(saglayici, 'merhaba')
    duzenek.tur(saglayici, 'merhaba yine')
    acilis = [a for a in duzenek.kayitlar('argv') if a[1] in ('app-server', '-p')]
    assert len(acilis) == 1


def test_bosta_kapanan_sohbet_surer(duzenek, saglayici):
    duzenek.tur(saglayici, 'merhaba')
    duzenek.kopru.sessions[saglayici].stop_process()
    assert duzenek.tur(saglayici, 'merhaba')['outcome'] == 'completed'
    if saglayici == 'claude':
        a, b = [x for x in duzenek.kayitlar('argv') if x[1] == '-p']
        assert a[a.index('--session-id') + 1] == b[b.index('--resume') + 1]
    else:
        yontem = [m['method'] for m in duzenek.kayitlar('codex') if 'method' in m]
        assert yontem.count('thread/start') == 1 and yontem.count('thread/resume') == 1


def test_hesap_araci_ozet_satiri_hrma_sayisidir(duzenek, saglayici):
    duzenek.tur(saglayici, 'hesapla')
    bas, son = duzenek.turler('tool_started')[0], duzenek.turler('tool_finished')[0]
    assert bas['tool'] == son['tool'] == 'hrma_calculate_motor' and son['ok'] is True
    assert son['summary']['motor_type'] == 'hybrid'
    olcu = {m['key']: (m['value'], m['unit'], m['field']) for m in son['summary']['metrics']}
    assert olcu['isp'] == (209.7338, 's', 'specific_impulse_s')
    assert olcu['thrust'] == (3000.0, 'N', 'thrust_N')


def test_kayit_onaysiz_yapilmaz_reddedilir(duzenek, saglayici):
    duzenek.post('/message', provider=saglayici, text='kaydet')
    durum = duzenek.bekle(saglayici, lambda d, o: d['approvals'])
    kart = durum['approvals'][0]
    assert kart['tool'] == 'hrma_save_project' and kart['args']['name'] == 'Deneme'
    assert duzenek.kaydedilen_projeler() == []
    r = duzenek.post('/approval', provider=saglayici, approval=kart['approval'],
                     approve=False)
    assert r.get_json()['status'] == 'ok'
    duzenek.bekle(saglayici, lambda d, o: not d['busy'])
    assert duzenek.kaydedilen_projeler() == []
    assert duzenek.turler('approval_resolved')[0]['decision'] == 'decline'


def test_kayit_onayla_bir_kez_yapilir(duzenek, saglayici):
    duzenek.post('/message', provider=saglayici, text='kaydet')
    kart = duzenek.bekle(saglayici, lambda d, o: d['approvals'])['approvals'][0]
    duzenek.post('/approval', provider=saglayici, approval=kart['approval'], approve=True)
    duzenek.bekle(saglayici, lambda d, o: not d['busy'])
    kayit = duzenek.kaydedilen_projeler()
    assert len(kayit) == 1 and kayit[0]['name'] == 'Deneme' and kayit[0]['overwrite'] is False
    # Aynı kart ikinci kez kullanılamaz.
    r = duzenek.post('/approval', provider=saglayici, approval=kart['approval'], approve=True)
    assert r.get_json()['status'] == 'ignored'


def test_saglayici_sormadan_yazamaz(duzenek, saglayici):
    """Sağlayıcının izin akışı atlansa da son sözü HRMA'nın kapısı söyler."""
    duzenek.tur(saglayici, 'sormadan')
    assert duzenek.kaydedilen_projeler() == []
    son = duzenek.turler('tool_finished')[-1]
    assert son['tool'] == 'hrma_save_project' and son['ok'] is False
    assert 'did not record a user approval' in son['detail']


def test_onaylanan_cagri_degistirilemez(duzenek, saglayici):
    """Kullanıcı üzerine yazmayan kaydı onayladı; sağlayıcı overwrite ile çağırdı."""
    duzenek.post('/message', provider=saglayici, text='degistir')
    kart = duzenek.bekle(saglayici, lambda d, o: d['approvals'])['approvals'][0]
    assert kart['overwrites'] is False
    duzenek.post('/approval', provider=saglayici, approval=kart['approval'], approve=True)
    duzenek.bekle(saglayici, lambda d, o: not d['busy'])
    assert duzenek.kaydedilen_projeler() == []


def test_codex_argumansiz_onay_suren_cagridan_okunur(duzenek):
    duzenek.post('/message', provider='codex', text='argumansiz')
    kart = duzenek.bekle('codex', lambda d, o: d['approvals'])['approvals'][0]
    assert kart['args']['name'] == 'Deneme'
    duzenek.post('/approval', provider='codex', approval=kart['approval'], approve=True)
    duzenek.bekle('codex', lambda d, o: not d['busy'])
    assert len(duzenek.kaydedilen_projeler()) == 1


def test_kabuk_istegi_sorulmadan_reddedilir(duzenek, saglayici):
    duzenek.tur(saglayici, 'kabuk')
    assert duzenek.turler('approval_requested') == []
    assert any(o['code'] == 'request_declined' for o in duzenek.turler('notice'))
    if saglayici == 'codex':
        yanit = [m for m in duzenek.kayitlar('codex') if 'method' not in m]
        assert yanit[0]['result'] == {'decision': 'decline'}
        assert yanit[1]['result'] == {'decision': 'decline'}
        assert yanit[2]['result'] == {'permissions': {}, 'scope': 'turn'}
        assert yanit[3]['error']['code'] == -32601
    else:
        yanit = [m for m in duzenek.kayitlar('claude') if m['type'] == 'control_response']
        assert yanit[0]['response']['response']['behavior'] == 'deny'


def test_durdur(duzenek, saglayici):
    duzenek.post('/message', provider=saglayici, text='uzun')
    duzenek.bekle(saglayici, lambda d, o: duzenek.turler('text_delta'))
    assert duzenek.post('/interrupt', provider=saglayici).get_json()['status'] == 'ok'
    duzenek.bekle(saglayici, lambda d, o: not d['busy'])
    assert duzenek.turler('turn_finished')[-1]['outcome'] == 'interrupted'
    assert duzenek.turler('error') == []
    # Süreç yaşar, sohbet sürer.
    assert duzenek.tur(saglayici, 'merhaba')['outcome'] == 'completed'


def test_durdurmaya_uymayan_surec_kapatilir(duzenek, saglayici, monkeypatch):
    from hrma.ai_bridge import limits
    monkeypatch.setattr(limits, 'INTERRUPT_GRACE_S', 0.3)
    monkeypatch.setattr(limits, 'WATCHDOG_PERIOD_S', 0.1)
    monkeypatch.setattr(limits, 'STOP_GRACE_S', 0.3)
    duzenek.mod('inatci')
    duzenek.post('/message', provider=saglayici, text='uzun')
    duzenek.bekle(saglayici, lambda d, o: duzenek.turler('text_delta'))
    pid = duzenek.kopru.sessions[saglayici].proc.popen.pid
    duzenek.post('/interrupt', provider=saglayici)
    duzenek.bekle(saglayici, lambda d, o: not d['busy'])
    assert duzenek.turler('turn_finished')[-1]['outcome'] == 'interrupted'
    assert not yasiyor(pid)


def test_ayni_anda_tek_tur(duzenek, saglayici):
    duzenek.post('/message', provider=saglayici, text='uzun')
    r = duzenek.post('/message', provider=saglayici, text='merhaba')
    assert r.status_code == 409 and r.get_json()['error'] == 'busy'


def test_yeni_sohbet_ekrani_ve_kimligi_sifirlar(duzenek, saglayici):
    duzenek.tur(saglayici, 'merhaba')
    eski = duzenek.gunluk
    yeni = duzenek.post('/new', provider=saglayici).get_json()['log']
    assert yeni != eski
    duzenek.yokla(saglayici)
    assert duzenek.olaylar == []
    duzenek.tur(saglayici, 'merhaba')
    if saglayici == 'claude':
        argv = [x for x in duzenek.kayitlar('argv') if x[1] == '-p']
        assert '--resume' not in argv[1]


def test_saglayici_hatasi_adiyla_gelir(duzenek, saglayici):
    son = duzenek.tur(saglayici, 'hata')
    assert (son['outcome'], son['code']) == ('failed', 'provider_error')
    assert 'limit' in duzenek.turler('error')[-1]['detail'].lower()


def test_coken_surec_turu_bitirir_sohbet_yeniden_baslar(duzenek, saglayici):
    son = duzenek.tur(saglayici, 'coken')
    assert (son['outcome'], son['code']) == ('failed', 'process_exited')
    assert duzenek.tur(saglayici, 'merhaba')['outcome'] == 'completed'


def test_form_baglami_metne_eklenir_ekrana_boyu_yazilir(duzenek, saglayici):
    duzenek.yokla(saglayici)
    duzenek.post('/message', provider=saglayici, text='merhaba', context='[HRMA CONTEXT] {}')
    duzenek.bekle(saglayici, lambda d, o: duzenek.turler('turn_finished'))
    olay = duzenek.turler('user_message')[0]
    assert (olay['text'], olay['context_chars']) == ('merhaba', 17)
    ham = json.dumps(duzenek.kayitlar(saglayici), ensure_ascii=False)
    assert '[HRMA CONTEXT]' in ham


# -- kurulum ve giriş -------------------------------------------------------

def test_denetim_surum_ve_giris(duzenek, saglayici):
    duzenek.post('/check', provider=saglayici)
    d = duzenek.bekle(saglayici, lambda d, o: d['checked'] and not d['checking'])
    assert (d['auth'], d['auth_kind'], d['problem']) == ('signed_in', 'subscription', None)
    assert d['version'] in ('0.179.0', '2.1.355')


def test_eski_surum_reddedilir(duzenek, saglayici):
    duzenek.mod('eski')
    duzenek.post('/check', provider=saglayici)
    d = duzenek.bekle(saglayici, lambda d, o: d['checked'] and not d['checking'])
    assert d['problem'] == 'version_too_old'


def test_giris_yoksa_ileti_gitmez(duzenek, saglayici):
    duzenek.durum.unlink()
    son = duzenek.tur(saglayici, 'merhaba')
    assert (son['outcome'], son['code']) == ('failed', 'signed_out')
    assert not [m for m in duzenek.kayitlar('codex') if m.get('method') == 'turn/start']
    assert duzenek.kayitlar('claude') == []


def test_codex_girisi_sistem_tarayicisinda(duzenek):
    duzenek.durum.unlink()
    duzenek.post('/login/start', provider='codex')
    d = duzenek.bekle('codex', lambda d, o: d['auth'] == 'signed_in'
                      and not d['login']['active'])
    assert duzenek.acilan == ['https://auth.openai.com/oauth/authorize?state=abc']
    assert [o['state'] for o in duzenek.turler('login')] == ['started', 'done']
    assert d['login'] == {'active': False, 'text': '', 'can_open': False}


def test_codex_yabanci_giris_adresi_acilmaz(duzenek):
    duzenek.durum.unlink()
    duzenek.mod('kotu_adres')
    duzenek.post('/login/start', provider='codex')
    d = duzenek.bekle('codex', lambda d, o: d['problem'])
    assert d['problem'] == 'login_url_refused' and duzenek.acilan == []


def test_claude_girisi_cli_istemiyle_kod_saklanmaz(duzenek):
    duzenek.durum.unlink()
    duzenek.post('/login/start', provider='claude')
    d = duzenek.bekle('claude', lambda d, o: 'Paste code' in d['login']['text'])
    assert '\x1b' not in d['login']['text'] and d['login']['can_open'] is True
    duzenek.post('/login/open', provider='claude')
    assert duzenek.acilan == ['https://claude.ai/oauth/authorize?code=true&state=abc']
    duzenek.post('/login/input', provider='claude', text='dogru-kod')
    d = duzenek.bekle('claude', lambda d, o: d['auth'] == 'signed_in'
                      and not d['login']['active'])
    assert d['login']['text'] == ''
    assert 'dogru-kod' not in json.dumps([d, duzenek.olaylar])
    assert 'dogru-kod' not in repr(vars(duzenek.kopru.sessions['claude']))


def test_claude_yanlis_kod_ve_vazgecme(duzenek):
    duzenek.durum.unlink()
    duzenek.post('/login/start', provider='claude')
    duzenek.bekle('claude', lambda d, o: 'Paste code' in d['login']['text'])
    duzenek.post('/login/input', provider='claude', text='yanlis')
    duzenek.bekle('claude', lambda d, o: not d['login']['active'])
    assert duzenek.turler('login')[-1]['state'] == 'failed'
    duzenek.post('/login/start', provider='claude')
    duzenek.bekle('claude', lambda d, o: 'Paste code' in d['login']['text'])
    pid = duzenek.kopru.sessions['claude']._login_proc.popen.pid
    duzenek.post('/login/cancel', provider='claude')
    assert duzenek.yokla('claude')['login']['active'] is False
    time.sleep(0.1)
    assert not yasiyor(pid)
