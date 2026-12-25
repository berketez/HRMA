"""Yapay zekâ paneli (ortak bileşen): gerçek HRMA + SAHTE Codex ve Claude.

Gerçek hesaba, gerçek modele hiçbir istek gitmez: köprünün bulucusu sahte
betikleri verir (``tests/ai_bridge``).
"""
import json
import re
import sys
import time
from pathlib import Path

import pytest

KOK = Path(__file__).resolve().parents[2]
SAHTE = KOK / 'tests' / 'ai_bridge'
ANAHTAR = '/api/ui/ai/anahtar'
HAZIR = "document.documentElement.dataset.hazir === '1'"
BITTI = ("window.currentResults && "
         "!document.querySelector('#hesapla').disabled")
ORNEK = {'kati': 'Example Solid KNDX BATES 75mm',
         'sivi': 'Example Liquid LOX-RP1 25kN'}


# ---------- belirteç ucu ----------
def _istemci():
    from hrma.app import app
    return app.test_client()


def _iste(**baslik):
    h = {'X-HRMA-UI': '1', 'Origin': 'http://127.0.0.1:5000',
         'Host': '127.0.0.1:5000'}
    h.update({k.replace('_', '-'): v for k, v in baslik.items()})
    return _istemci().post(ANAHTAR, json={}, base_url='http://127.0.0.1:5000',
                           headers={k: v for k, v in h.items() if v is not None},
                           environ_base={'REMOTE_ADDR': '127.0.0.1'})


@pytest.fixture
def port(monkeypatch):
    from hrma.app import app
    monkeypatch.setitem(app.config, 'HRMA_SELF_PORT', 5000)


def test_anahtar_hrma_sayfasina_verilir_ve_saklanmaz(port):
    from hrma.ai_bridge import get_bridge
    r = _iste()
    assert r.status_code == 200 and r.get_json()['anahtar'] == get_bridge().token
    assert r.headers['Cache-Control'] == 'no-store'


@pytest.mark.parametrize('baslik,neden', [
    ({'X_HRMA_UI': None}, 'header_missing'),
    ({'Origin': None}, 'origin_missing'),
    ({'Origin': 'http://kotu.test'}, 'origin_not_allowed'),
    ({'Host': 'kotu.test:5000', 'Origin': 'http://kotu.test:5000'},
     'host_not_allowed'),
    ({'Sec_Fetch_Site': 'cross-site'}, 'cross_site')])
def test_anahtar_baskasina_verilmez(port, baslik, neden):
    from hrma.ai_bridge import get_bridge
    r = _iste(**baslik)
    # yabancı köken HRMA'nın genel kapısında da durur (köprünün kapısından önce)
    assert r.status_code == 403 and r.get_json()['error'] in (
        neden, 'Cross-origin request rejected')
    assert get_bridge().token not in r.get_data(as_text=True)


def test_anahtar_uzak_makineye_verilmez(port):
    r = _istemci().post(ANAHTAR, json={}, base_url='http://127.0.0.1:5000',
                        headers={'X-HRMA-UI': '1',
                                 'Origin': 'http://127.0.0.1:5000'},
                        environ_base={'REMOTE_ADDR': '10.0.0.7'})
    assert r.status_code == 403
    assert r.get_json()['error'] == 'peer_not_loopback'


def test_kopru_belirteci_en_son_denetler():
    """ui_ai yalnız ``token_invalid``i hoş görür: sıra değişirse delik açılır."""
    kaynak = (KOK / 'hrma/ai_bridge/routes.py').read_text(encoding='utf-8')
    govde = kaynak[kaynak.index('def _guard('):kaynak.index('def _body(')]
    assert re.findall(r"_Refused\(\d+, '(\w+)'\)", govde)[-1] == 'token_invalid'


# ---------- sözlük ve biçem ----------
def test_sozluk_iki_dilde_ayni_anahtarlar():
    s = (KOK / 'hrma/static/ui/i18n/i18n_ui_ai.js').read_text(encoding='utf-8')
    a = s.index('en: {'), s.index('tr: {')
    en, tr = (set(re.findall(r"'(ui\.ai\.[\w.]+)'\s*:", p))
              for p in (s[a[0]:a[1]], s[a[1]:]))
    assert en and en == tr
    js = (KOK / 'hrma/static/ui/js/ai/ai.js').read_text(encoding='utf-8')
    for k in set(re.findall(r"'(ui\.ai\.[\w.]+[\w])'", js)):
        assert k in en, k


def test_panel_giris_formu_kurmaz():
    """Kendi giriş formu yasak: parola, kod ve anahtar alanı yok."""
    js = (KOK / 'hrma/static/ui/js/ai/ai.js').read_text(encoding='utf-8')
    assert not re.search(r'type=.?(password|email)|api[_-]?key', js, re.I)


# ---------- panel, gerçek tarayıcıda ----------
@pytest.fixture(scope='module')
def kopru(tmp_path_factory):
    from hrma.ai_bridge import get_bridge
    from hrma.ai_bridge.executables import ProviderUnavailable
    k, d = get_bridge(), tmp_path_factory.mktemp('sahte')
    k.kurulu, k.durum, k.acilan = True, d / 'giris', []

    def bul(ad):
        if not k.kurulu:
            raise ProviderUnavailable('not_installed')
        return [sys.executable, str(SAHTE / f'sahte_{ad}.py')]
    mp = pytest.MonkeyPatch()
    mp.setattr(k, '_finder', bul)
    mp.setattr(k, '_opener', k.acilan.append)
    mp.setenv('SAHTE_DURUM', str(k.durum))
    mp.setenv('SAHTE_KAYIT', str(d / 'kayit'))
    alan = d / 'alan.json'
    p = json.loads((KOK / 'examples' / 'example_hybrid_n2o_htpb_3kn.hrma')
                   .read_text(encoding='utf-8')) if (
        KOK / 'examples' / 'example_hybrid_n2o_htpb_3kn.hrma').exists() else None
    if p is None:
        p = next(q for q in (json.loads(f.read_text(encoding='utf-8'))
                             for f in (KOK / 'examples').glob('*.hrma'))
                 if q['motor_type'] == 'hybrid')
    alan.write_text(json.dumps(p['inputs']['fields']))
    mp.setenv('SAHTE_ALANLAR', str(alan))
    k.durum.write_text('1')
    yield k
    for o in k.sessions.values():
        o.stop_process()
    mp.undo()


def _ac(tarayici, tur='kati', dil='tr', hesap=True):
    from urllib.parse import quote
    b, taban = tarayici
    s = b.new_context(viewport={'width': 1440, 'height': 900}).new_page()
    s.hatalar, s.istekler = [], []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.on('request', lambda r: s.istekler.append(r.url))
    s.add_init_script(f"localStorage.setItem('hrma_lang', '{dil}')")
    s.goto(f'{taban}/yeni/{tur}?project={quote(ORNEK[tur])}')
    s.wait_for_function(HAZIR)
    s.wait_for_selector('.ust .aipb')
    if hesap:
        s.click('#hesapla')
        s.wait_for_function(BITTI, timeout=90000)
    return s


def _sor(s, metin):
    # "hazır" yazısı ile düğmenin açılması arasında denetim sürebilir
    s.wait_for_selector('.hrma-aib-composer .hrma-aib-primary:not([disabled])')
    s.fill('.hrma-aib-composer textarea', metin)
    s.press('.hrma-aib-composer textarea', 'Enter')
    s.wait_for_selector('.hrma-aib-user', timeout=30000)


def test_panel_acilana_dek_koprue_istek_gitmez(kopru, tarayici):
    s = _ac(tarayici, hesap=False)
    s.wait_for_timeout(500)
    assert not [u for u in s.istekler if '/ai-bridge/' in u or ANAHTAR in u]
    s.click('.ust .aipb')
    s.wait_for_selector('.hrma-aib-state[data-state=ready]', timeout=30000)
    s.keyboard.press('Escape')
    assert s.evaluate("document.querySelector('.ust .aipb')"
                      ".getAttribute('aria-expanded')") == 'false'
    assert s.hatalar == []
    s.context.close()


@pytest.mark.parametrize('saglayici', ['codex', 'claude'])
@pytest.mark.parametrize('karar', ['decline', 'approve'])
def test_kaydetme_kullanici_onayi_ister(kopru, tarayici, saglayici, karar):
    s = _ac(tarayici)
    s.click('.ust .aipb')
    s.click(f'.hrma-aib-provider[data-provider={saglayici}]')
    s.wait_for_selector('.hrma-aib-state[data-state=ready]', timeout=30000)
    kayitlar = kopru.projects_dir()
    once = {p.name for p in Path(kayitlar).glob('*.hrma')}
    for p in Path(kayitlar).glob('Deneme*.hrma'):
        p.unlink()
        once.discard(p.name)
    _sor(s, 'kaydet')
    s.wait_for_selector('.hrma-aib-ask button', timeout=60000)
    assert {p.name for p in Path(kayitlar).glob('*.hrma')} == once
    s.locator('.hrma-aib-ask button', has_text='Onayla' if karar == 'approve'
              else 'Reddet').click()
    s.wait_for_selector(f'.hrma-aib-ask[data-decision={karar}]', timeout=30000)
    son = time.time() + 20
    while time.time() < son:
        yeni = {p.name for p in Path(kayitlar).glob('*.hrma')} - once
        if yeni or (karar == 'decline' and time.time() > son - 17):
            break
        s.wait_for_timeout(200)
    assert bool(yeni) == (karar == 'approve')
    assert s.hatalar == []
    s.context.close()


@pytest.mark.parametrize('tur', ['kati', 'sivi'])
def test_ozet_sorusu_ekrandaki_motorun_sayilarini_tasir(kopru, tarayici, tur):
    """Eski "Yapay Zekâya Yorumlat"ın karşılığı: hazır soru + bağlam paketi."""
    s = _ac(tarayici, tur)
    s.click('.ust .aipb')
    s.wait_for_selector('.hrma-aib-state[data-state=ready]', timeout=30000)
    with s.expect_request('**/message', timeout=30000) as istek:
        s.click('[data-hz=ozet]')
    c = istek.value.post_data_json['context']
    p = json.loads(c.split('[HRMA BAĞLAMI]', 1)[1])
    y = s.evaluate('window.currentResults')
    assert p['results_state'] == 'calculated'
    r = {h['key']: h['value'] for h in p['results']['headline']}
    alan = 'isp_vacuum' if tur == 'sivi' else 'total_impulse'
    assert r[alan] == pytest.approx(y[alan], rel=1e-5)
    assert len(p['fields']) > 50
    # gönderince odak belgeye düşer; Escape yine kapatır ve yoklama durur
    s.keyboard.press('Escape')
    s.wait_for_function("document.querySelector('#aip').hidden")
    s.wait_for_timeout(800)
    n = len([u for u in s.istekler if '/ai-bridge/events' in u])
    s.wait_for_timeout(3500)
    assert len([u for u in s.istekler if '/ai-bridge/events' in u]) == n
    s.context.close()


def test_oneri_once_gosterilir_onayla_uygulanir(kopru, tarayici):
    s = _ac(tarayici)
    s.click('.ust .aipb')
    s.wait_for_selector('.hrma-aib-state[data-state=ready]', timeout=30000)
    once = s.input_value('#chamber_pressure')
    metin = '```hrma-oneri\n' + json.dumps({
        'hrma_oneri': 1, 'motor_type': 'solid', 'degisiklikler': [
            {'alan': 'chamber_pressure', 'deger': 35, 'birim': 'bar',
             'gerekce': 'Kasa <b>x</b>'}]}) + '\n```'
    s.evaluate("document.querySelector('.aip-kopya').open = true")
    s.locator('.aip-kopya textarea:not([readonly])').last.fill(metin)
    s.locator('.aip-kopya [data-ai-act=check]').click()
    s.wait_for_selector('#aip [data-ai-act=apply]')
    assert s.input_value('#chamber_pressure') == once      # henüz uygulanmadı
    assert '<b>x</b>' in s.inner_text('#aip')              # HTML yorumlanmaz
    s.locator('#aip [data-ai-act=apply]').click()
    s.wait_for_function("document.querySelector('#chamber_pressure').value"
                        " === '35'")
    s.wait_for_selector('#ekran.bayat')                    # sonuç artık eski
    s.context.close()


@pytest.mark.parametrize('dil,kurulu,beklenen', [
    ('tr', False, 'kurulu değil'), ('en', False, 'not installed'),
    ('tr', True, 'claude\n'), ('en', True, 'claude\n')])
def test_cli_ya_da_giris_yoksa_ne_yapilacagi_yazar(kopru, tarayici, dil,
                                                   kurulu, beklenen):
    kopru.kurulu = kurulu
    if kopru.durum.exists():
        kopru.durum.unlink()
    for o in kopru.sessions.values():
        o.stop_process()
    try:
        s = _ac(tarayici, dil=dil, hesap=False)
        s.click('.ust .aipb')
        s.click('.hrma-aib-provider[data-provider=claude]')
        son, metin = time.time() + 40, ''
        while beklenen not in metin and time.time() < son:
            s.wait_for_timeout(700)
            metin = s.inner_text('.hrma-aib-setup')
            yine = s.locator('.hrma-aib-setup button', has_text=(
                'Yeniden denetle' if dil == 'tr' else 'Check again'))
            if beklenen not in metin and yine.count():
                yine.first.click()              # eski denetim önbellekte
        assert beklenen in metin
        assert s.locator('#aip input:not([type=checkbox])').count() == 0
        assert 'ui.ai.' not in s.inner_text('#aip')
        s.context.close()
    finally:
        kopru.kurulu = True
        kopru.durum.write_text('1')
