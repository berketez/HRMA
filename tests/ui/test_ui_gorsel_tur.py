"""Görsel tur (V310/H2): yerleşim, kullanıcı yolculukları ve hatalı girdi.

Yerleşim ölçümü ``tools/gorsel_kapi.py``nin kendi ölçümüdür (aynı betik, aynı
sınırlar): burada CI'da her koşuda, beş genişlikte ve iki dilde. Yolculuklar
gerçek sunucuda tıklanarak yürür. Kabul ölçütleri
docs/scofield/raw/OH/V310/bit-gorsel-tur/OLCUTLER.md.
"""
import json
import re
from pathlib import Path
from urllib.parse import quote

import pytest

from tools import gorsel_kapi as gk

KOK = Path(__file__).resolve().parents[2]
GENISLIK = (1920, 1440, 1280, 720, 400)
HAZIR = "document.documentElement.dataset.hazir === '1'"
MOTOR = ('hibrit', 'kati', 'sivi')
#: Hibrit formunun tek cümlelik reddi yamalar/03_hibrit.patch ile gelir; uygulanınca koşar.
HIBRIT_RET = 'ret_metni' in (KOK / 'hrma/static/ui/js/hibrit/ekran.js').read_text(encoding='utf-8')
RET_MOTOR = (pytest.param('hibrit', marks=pytest.mark.skipif(
    not HIBRIT_RET, reason='yamalar/03_hibrit.patch uygulanmadı')), 'kati', 'sivi')
#: Bu turda 0 olması beklenen yerleşim kuralları (dil ve ham ad kapının kendisinde).
YERLESIM = ('ortusme', 'eksen_cakismasi', 'kesik', 'tasma', 'yatay_kaydirma', 'kucuk_yazi')


def sayfa(tarayici, dil='tr', genislik=1440, yerel=None):
    b, taban = tarayici
    s = b.new_page(viewport={'width': genislik, 'height': 900}, reduced_motion='reduce',
                   locale=yerel or {'tr': 'tr-TR', 'en': 'en-US'}[dil])
    s.add_init_script("try{if(!localStorage.getItem('hrma_lang'))"
                      "localStorage.setItem('hrma_lang','%s')}catch(e){}" % dil)
    s.olay = []
    s.on('pageerror', lambda e: s.olay.append('istisna: ' + str(e)))
    s.on('console', lambda m: m.type == 'error' and 'Failed to load' not in m.text
         and s.olay.append('konsol: ' + m.text))
    s.on('response', lambda r: r.status >= 500 and s.olay.append('%d %s' % (r.status, r.url)))
    s.set_default_timeout(120000)
    s.taban = taban
    return s


def ac(s, yol):
    s.goto(s.taban + yol)
    s.wait_for_function(HAZIR)
    return s


def hesapla(s):
    s.click('#hesapla')
    s.wait_for_function(gk.BITTI, timeout=240000)
    s.wait_for_timeout(300)


def kunye(s):
    return s.evaluate("document.querySelector('#kunye').innerText.replace(/\\s+/g, ' ')")


def grup_ac(s, alan):
    s.evaluate("i => { const b = document.getElementById(i).closest('.gr')"
               ".querySelector(':scope > button'); if (b.getAttribute('aria-expanded') === "
               "'false') b.click(); }", alan)


# --- yerleşim (G3, G4) ------------------------------------------------------
@pytest.mark.parametrize('dil', ('tr', 'en'))
@pytest.mark.parametrize('yol', (
    '/yeni', '/yeni/hibrit', '/yeni/kati', '/yeni/sivi', '/yeni/analiz', '/yeni/ucus',
    '/yeni/tasarim', '/yeni/formuller', '/yeni/surum-notlari', '/yeni/ayarlar'))
def test_yerlesim_bes_genislikte_saglam(tarayici, yol, dil):
    s = ac(sayfa(tarayici, dil), yol)
    kotu = []
    for g in GENISLIK:
        s.set_viewport_size({'width': g, 'height': 900})
        s.wait_for_timeout(200)
        s.evaluate(gk.DUR_JS)
        u = s.evaluate("(() => { const u = document.querySelector('.ust'), k = [u, "
                       "...u.querySelectorAll('.gor,.sag')]; return k.map(e => Math.max("
                       "e.scrollWidth - e.clientWidth, Math.round(e.getBoundingClientRect().right)"
                       " - document.documentElement.clientWidth)); })()")
        if max(u) > 1:
            kotu.append((g, 'üst çubuk taşıyor', u))
        for b in s.evaluate(gk.OLCUM_JS, gk.SINIR)['bulgu']:
            if b['kural'] in YERLESIM:
                kotu.append((g, b['kural'], b.get('metin', '')[:60], b.get('secici', '')[-60:]))
    assert not kotu, kotu[:12]
    assert not s.olay, s.olay
    s.close()


# --- sayı kutusu (B1) -------------------------------------------------------
@pytest.mark.parametrize('dil,yerel,beklenen', (
    ('en', 'tr-TR', '0.0007876'), ('tr', 'en-US', '0,0007876'), ('tr', 'tr-TR', '0,0007876')))
def test_sayi_kutusu_ekranin_dilinde(tarayici, dil, yerel, beklenen):
    """Yazı ekranın dilinde, formun okuduğu değer hep noktalı."""
    s = ac(sayfa(tarayici, dil, yerel=yerel),
           '/yeni/kati?project=' + quote(gk.ORNEK['kati']))
    s.wait_for_function("document.getElementById('burn_rate_a').value !== ''")
    grup_ac(s, 'burn_rate_a')
    oku = ("(() => { const e = document.getElementById('burn_rate_a'); return [e.value, "
           "e.type, JSON.parse(getComputedStyle(e.parentElement, '::before').content)]; })()")
    assert s.evaluate(oku) == ['0.0007876', 'number', beklenen]
    # yazarken tarayıcının kendi kutusu, çıkınca yine ekranın dili
    s.fill('#burn_rate_a', '0.00125')
    assert s.evaluate("getComputedStyle(document.getElementById('burn_rate_a').parentElement, "
                      "'::before').content") == 'none'
    s.press('#burn_rate_a', 'Tab')
    assert s.evaluate(oku)[2] == beklenen[:1] + beklenen[1] + '00125'
    s.close()


# --- yolculuk (Y1, Y3) ------------------------------------------------------
@pytest.mark.parametrize('tur', MOTOR)
def test_acilistan_kutuya_ve_hesaba(tarayici, tur):
    """Bilgisiz kullanıcı: kutu, Hesapla. Sıvıda zorunlu üç değer adıyla sorulur."""
    s = ac(sayfa(tarayici), '/yeni')
    s.click('.kutu[data-tur=%s]' % tur)
    s.wait_for_function(HAZIR + " && !!document.querySelector('#hesapla')")
    s.click('#hesapla')
    if tur == 'sivi':
        s.wait_for_selector('#ret:not([hidden]) .retalan')
        assert s.locator('#ret p').first.inner_text() == '3 girdi düzeltilmeli.'
        assert s.locator('#ret .retalan').all_inner_texts() == [
            '%s boş: bir değer girin.' % a for a in ('İtki', 'Oda basıncı', 'Karışım oranı')]
        for a, v in (('thrust', '25000'), ('chamber_pressure', '50'), ('mixture_ratio', '2')):
            s.fill('#' + a, v)
        s.click('#hesapla')
    s.wait_for_function(gk.BITTI, timeout=240000)
    s.wait_for_timeout(300)
    assert '–' not in kunye(s)[:60]
    assert not s.olay, s.olay
    s.close()


ALANLAR = {'hibrit': ('burn_time', 'Yanma süresi'), 'kati': ('outer_diameter', 'Dış çap'),
           'sivi': ('chamber_pressure', 'Oda basıncı')}


@pytest.mark.parametrize('tur', RET_MOTOR)
def test_hatali_girdi_tek_cumle(tarayici, tur):
    """Yarım sayı, eksi, çok büyük: alanı adıyla söyleyen tek cümle, hesap yapılmaz."""
    alan, ad = ALANLAR[tur]
    s = ac(sayfa(tarayici), '/yeni/%s?project=%s' % (tur, quote(gk.ORNEK[tur])))
    s.wait_for_function("i => document.getElementById(i).value !== ''", arg=alan)
    lo, hi = {'hibrit': ('0,1', '300 s'), 'kati': ('1', '5000 mm'), 'sivi': ('10', '500 bar')}[tur]
    for yazi, beklenen in (
            ('12e', ad + ' sayı değil: yalnız rakam ve ondalık ayırıcı yazın.'),
            ('-5', '%s %s ile %s arasında olmalı (girilen −5).' % (ad, lo, hi)),
            ('1e12', '%s %s ile %s arasında olmalı (girilen 1 000 000 000 000).' % (ad, lo, hi))):
        grup_ac(s, alan)
        s.click('#' + alan)
        s.press('#' + alan, 'ControlOrMeta+a')
        s.keyboard.type(yazi)
        s.keyboard.press('Tab')
        s.click('#hesapla')
        s.wait_for_function("t => { const r = document.querySelector('#ret p'); return r && "
                            "!r.closest('#ret').hidden && r.textContent.replace(/\\s/g, ' ') === t"
                            " && !document.querySelector('#hesapla').disabled; }", arg=beklenen)
        assert s.evaluate('!window.currentResults')
    assert not s.olay, s.olay
    s.close()


def test_istege_bagli_yarim_sayi_varsayilanla_hesaplanmaz(tarayici):
    """"4e" kutuda görünür ama değeri boştur: gönderilseydi hesap varsayılanla yapılırdı."""
    s = ac(sayfa(tarayici), '/yeni/kati?project=' + quote(gk.ORNEK['kati']))
    istek = []
    s.on('request', lambda r: r.url.endswith('/calculate_solid') and istek.append(r.url))
    grup_ac(s, 'case_thickness')
    s.click('#case_thickness')
    s.keyboard.type('4e')
    s.click('#hesapla')
    s.wait_for_selector('#ret:not([hidden])')
    assert 'sayı değil' in s.locator('#ret p').first.inner_text()
    assert not istek
    s.close()


# --- yolculuk (Y2, Y4, Y5) --------------------------------------------------
@pytest.mark.parametrize('tur,alan,deger', (
    ('hibrit', 'burn_time', '8'), ('kati', 'grain_length', '330'), ('sivi', 'thrust', '24000')))
def test_degistir_hesapla_rapor_kaydet_yeniden_ac_dil(tarayici, tur, alan, deger):
    s = ac(sayfa(tarayici), '/yeni/%s?project=%s' % (tur, quote(gk.ORNEK[tur])))
    s.wait_for_function("i => document.getElementById(i).value !== ''", arg=alan)
    hesapla(s)
    ilk = kunye(s)
    grup_ac(s, alan)
    s.fill('#' + alan, deger)
    s.press('#' + alan, 'Tab')
    s.wait_for_selector('#bayat .bayatlik')
    hesapla(s)
    yeni = kunye(s)
    assert yeni != ilk
    s.click('details.akm > summary')
    with s.expect_download(timeout=240000) as d:
        s.click('[data-ak=pdf] button.dug')
    with open(d.value.path(), 'rb') as f:
        assert f.read(5) == b'%PDF-'
    s.keyboard.press('Escape')
    ad = 'Gorsel tur %s' % tur
    s.evaluate("document.querySelector('.menu [data-is=farkli]').click()")
    s.fill('#projeAdi', ad)
    s.click('dialog[open] .dug.ana')
    s.wait_for_url(re.compile('project=Gorsel'))
    assert not s.olay, s.olay
    s.close()
    # kapat, açılıştaki "Proje aç" penceresinden yeniden aç
    s = ac(sayfa(tarayici), '/yeni')
    s.click('button:has-text("Proje aç")')
    s.click('dialog[open] button:has-text("%s")' % ad)
    s.wait_for_function(HAZIR + " && !!document.querySelector('#hesapla')")
    s.wait_for_function("([i, v]) => document.getElementById(i).value === v", arg=[alan, deger])
    hesapla(s)
    assert kunye(s) == yeni
    # dil değişince girdi ve sonuç durur, ekran öteki dile geçer
    s.evaluate("window.I18N.setLang('en')")
    s.wait_for_function("document.querySelector('#hesapla').textContent === 'Calculate'")
    s.wait_for_timeout(400)
    assert s.input_value('#' + alan) == deger
    rakam = lambda t: re.findall(r'\d+(?:[.,]\d+)?', t)             # noqa: E731
    assert [x.replace(',', '.') for x in rakam(yeni)] == rakam(kunye(s))
    assert not re.search('[çğışöüÇĞİŞÖÜ]', kunye(s))
    assert not s.olay, s.olay
    s.close()


# --- 3B model beklerken (B2) ------------------------------------------------
def test_plan_gelene_kadar_durum_yazar(tarayici):
    """Sayılar hazırken Ateşleme "Henüz sonuç yok" demez; süre ölçülür, yüzde yazılmaz."""
    s = sayfa(tarayici)
    tut = []
    s.route('**/api/ui/cad-plan', lambda r: tut.append(r))
    ac(s, '/yeni/kati?project=' + quote(gk.ORNEK['kati']))
    s.wait_for_function("document.getElementById('grain_length').value !== ''")
    hesapla(s)
    for g in ('cad', 'ates'):
        s.click('.gor a[href="#%s"]' % g)
        t = s.wait_for_selector('.pdur:visible').inner_text()
        assert t.startswith('CAD planı hazırlanıyor') and re.search(r'\d+ s$', t), t
        assert '%' not in t
    for r in tut:
        r.fulfill(status=422, content_type='application/json',
                  body=json.dumps({'status': 'error', 'message': 'deneme nedeni'}))
    # yalnız görünen görünüm yazılır; gizli kalan açılınca yenilenir
    gorunen = ("t => [...document.querySelectorAll('.pdur')].some(e => e.checkVisibility()"
               " && e.textContent === t)")
    s.wait_for_function(gorunen, arg='CAD planı kurulamadıdeneme nedeni')
    s.click('.gor a[href="#cad"]')
    s.wait_for_function(gorunen, arg='CAD planı kurulamadıdeneme nedeni')
    s.close()
