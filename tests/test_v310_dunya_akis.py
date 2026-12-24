"""3.1.0 (22 Ara 2026) — Fırlatma Sahası kullanım akışı.

Berke 22 Ara: "dünya kısmındaki arayüzün de biraz değişmesi lazım, bazı
kısımlar kullanışsız gibi." 3.0.7 ekranı örnek araçla baştan sona kullanılarak
ölçüldü (plan: HRMA-calisma/2026-12-22/dunya-ekrani/PLAN.md). Kilitlenen
davranışlar:

1. SAHA RAKIMI UNUTULMAZ. Haritadan ya da elle seçilen saha "Sahayı çöz"e
   basılmadan uçurulunca rakım 0 m alınıyordu; Spaceport America'da (1410 m)
   apoje (saha üstü) 15 496 m çıkıyordu, aynı uçuş rakımla 18 276 m.
2. Uçuş tepeden bakan kamerayla açılıyordu: 15,5 km'lik tırmanış düz çizgi,
   apoje perspektif yüzünden sahanın batısında (uçuş yönü doğu). Oynatılabilir
   uçuş artık yandan görünümle, kendiliğinden açılır.
3. Olay noktalarının adı haritada yazar; adlar birbirini, noktaları ve
   panelleri örtmez.
4. Uçur düğmesi girdilerin yanında; araç yokken sönük, nedeni altında.
"""
import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

KOK = Path(__file__).resolve().parents[1]
SAYFA = (KOK / 'hrma/templates/launch_site.html').read_text(encoding='utf-8')
IZLEME = KOK / 'hrma/static/js/launch_site_tracking.js'
KURE = (KOK / 'hrma/static/js/launch_site_globe.js').read_text(encoding='utf-8')
SOZLUK = (KOK / 'hrma/static/js/i18n_launch_site.js').read_text(encoding='utf-8')

node_gerekli = pytest.mark.skipif(shutil.which('node') is None, reason='node yok')


def _cekirdek(ifade):
    betik = 'const C = require(%s); process.stdout.write(JSON.stringify(%s));' % (
        json.dumps(str(IZLEME)), ifade)
    r = subprocess.run(['node', '-'], input=betik, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


# --- 2. kendiliğinden oynatma ve açılış ------------------------------------
@node_gerekli
def test_otomatik_carpan_ucusu_otuz_saniyeye_sigdirir():
    out = _cekirdek('[5, 30, 30.01, 60, 132.15, 299, 1e5].map(C.otomatikCarpan)')
    assert out == [1, 1, 2, 2, 5, 10, 50]
    # her sürede: seçilen çarpanla ≤ 30 s ve bir küçüğüyle > 30 s
    carpanlar = _cekirdek('C.HIZ_CARPANLARI')
    for sure in range(1, 1500, 7):
        c = _cekirdek_onbellek(sure)
        assert sure / c <= 30
        k = carpanlar.index(c)
        assert k == 0 or sure / carpanlar[k - 1] > 30


_ONBELLEK = {}


def _cekirdek_onbellek(sure):
    if not _ONBELLEK:
        sureler = list(range(1, 1500, 7))
        for s, c in zip(sureler, _cekirdek('%s.map(C.otomatikCarpan)' % json.dumps(sureler))):
            _ONBELLEK[s] = c
    return _ONBELLEK[sure]


def test_yalniz_oynatilabilir_ucusta_acilir():
    """Kararsız araçta (oynatma izni yok) ve küre çizilemeyince planlama
    panelinde kalınır: neden ve düzeltme düğmesi oradadır."""
    js = IZLEME.read_text(encoding='utf-8')
    kosul = re.search(r'if \(D\.opts\.autoOpen &&([^{]*)\{', js).group(1)
    for parca in ('D.iz', '!D.acik', 'D.ctx.flight()', 'sayfaOynatmaAcik()'):
        assert parca in kosul, parca
    assert re.search(r'LaunchSiteTracking\.bind\(\{[^}]*autoOpen: true', SAYFA)
    assert "matchMedia('(prefers-reduced-motion: reduce)').matches) return;" in js
    assert "kip: 'yandan'" in js


# --- 3. etiket yerleşimi ----------------------------------------------------
def _kesisir(a, b):
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


@node_gerekli
def test_olay_adlari_ortusmez():
    """Rastgele 400 düzen: basılan hiçbir ad ekran dışına, panele, başka bir
    ada ya da herhangi bir olay noktasına binmez."""
    import random
    r = random.Random(310)
    yonler = ['sag', 'sol', 'alt', 'ust']
    duzen = []
    for _ in range(400):
        kutular = [None if r.random() < 0.1 else
                   {'x': r.uniform(0, 1440), 'y': r.uniform(0, 850), 'w': r.uniform(50, 170),
                    'h': 23, 'once': r.sample(yonler, 4)} for _ in range(r.randint(1, 7))]
        if r.random() < 0.5:                        # sık küme: üst üste binen noktalar
            for k in kutular:
                if k:
                    k['x'], k['y'] = 700 + r.uniform(-60, 60), 400 + r.uniform(-60, 60)
        engel = [[14, 14, 302, 735], [384, 780, 1114, 886]]
        duzen.append([kutular, engel])
    out = _cekirdek('%s.map(d => C.etiketYerlestir(d[0], d[1], 1440, 850))' % json.dumps(duzen))
    basilan = 0
    for (kutular, engel), yer in zip(duzen, out):
        assert len(yer) == len(kutular)
        konan = []
        for k, y in zip(kutular, yer):
            if k is None:
                assert y is None
                continue
            if y is None:
                continue
            a = [y['x'], y['y'], y['x'] + k['w'], y['y'] + k['h']]
            assert a[0] >= 0 and a[1] >= 0 and a[2] <= 1440 and a[3] <= 850
            assert not any(_kesisir(a, e) for e in engel + konan)
            for n in kutular:
                if n:
                    assert not _kesisir(a, [n['x'] - 9, n['y'] - 9, n['x'] + 9, n['y'] + 9])
            konan.append(a)
            basilan += 1
    assert basilan > 400


def test_roket_noktanin_ustunde_cizilir():
    nokta = KURE[KURE.index('_buildEventMarkers = function'):]
    nokta = nokta[:nokta.index('\n    };')]
    assert 'depthWrite: false' in nokta and 'm.renderOrder = OLAY_RO;' in nokta
    assert 'c.renderOrder = OLAY_RO + 1; c.material.transparent = true;' in KURE
    ro = float(re.search(r'var OLAY_RO = ([\d.]+);', KURE).group(1))
    zemin = float(re.search(r'var ZEMIN_RO_TABANI = ([\d.]+);', KURE).group(1))
    assert ro > zemin          # karo, derinlik yazmayan noktayı silemez


@node_gerekli
def test_gunduz_atmosferin_icinde_yildiz_sonuk():
    """Yandan uçuş görünümünde (kamera ~15 km) gündüz sahada gökyüzü
    yıldızlıydı. Uzaydan ve gece her yükseklikte yıldız tam görünür."""
    betik = """
const vm = require('vm'), fs = require('fs'); const ctx = { Math: Math, isFinite: isFinite };
ctx.window = ctx; vm.createContext(ctx);
vm.runInContext(fs.readFileSync(%s, 'utf8'), ctx);
const f = ctx.LaunchSiteSky.yildizPayi;
process.stdout.write(JSON.stringify([f(15e3, 36), f(15e3, -25), f(18e6, 36), f(100e3, 36), f(60e3, 36),
    f(15e3, -9), f(15e3, null)]));
""" % json.dumps(str(KOK / 'hrma/static/js/launch_site_sky.js'))
    r = subprocess.run(['node', '-'], input=betik, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    gunduz, gece, uzay, karman, orta, alaca, bilinmiyor = json.loads(r.stdout)
    assert gunduz == 0 and gece == 1 and uzay == 1 and karman == 1 and bilinmiyor == 1
    assert 0 < orta < 1 and alaca == pytest.approx(0.5)
    assert 'self._yildizlariSoldur(f);' in KURE


# --- 4. uçur düğmesi, harita düğmeleri, sözlük -------------------------------
def test_ucur_dugmesi_aracsiz_nedenini_soyler():
    assert "setAttribute('aria-disabled', currentVehicle ? 'false' : 'true')" in SAYFA
    a = SAYFA.index('id="ls-ucur-cubuk"')
    assert a < SAYFA.index('data-i18n="site.flyNeedsVehicle"') < SAYFA.index('id="ls-harita-dug"')
    # düğme `disabled` DEĞİL: tıklanınca adlı ret yazılır (V301 C-25 kapısı)
    assert re.search(r'<button class="ls-btn accent" id="ls-fly"[^>]*disabled', SAYFA) is None


def test_harita_dugmeleri_haritanin_kenarinda():
    a, b = SAYFA.index('id="ls-harita-dug"'), SAYFA.index('id="ls-right"')
    for k in ('ls-zoom-in', 'ls-zoom-out', 'ls-view-site', 'ls-view-globe'):
        assert SAYFA.count('id="%s"' % k) == 1 and a < SAYFA.index('id="%s"' % k) < b, k
    assert "globe.zoomStep(1)" in SAYFA and "globe.zoomStep(-1)" in SAYFA


def test_yeni_metinler_iki_dilde():
    en, tr = SOZLUK.split('\n        tr: {', 1)
    for k in ('site.flyNeedsVehicle', 'site.siteElevationUnknown',
              'site.grpPlayOnMap', 'site.siteDetails', 'site.zoomIn', 'site.zoomOut'):
        assert en.count("'%s':" % k) == 1 and tr.count("'%s':" % k) == 1, k


# --- 1. saha rakımı (gerçek sayfa, WebGL kapalı) -----------------------------
CHROME = Path('/Users/apple/Library/Caches/ms-playwright/chromium-1208/chrome-mac-arm64/'
              'Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing')


@pytest.fixture(scope='module')
def sayfa(tmp_path_factory):
    if importlib.util.find_spec('playwright') is None:
        pytest.skip('playwright paketi yok')
    if not CHROME.exists():
        pytest.skip('Chromium yok: %s' % CHROME)
    import os
    from playwright.sync_api import sync_playwright
    from tools.browser_harness.sunucu import UygulamaSunucusu
    depo = tmp_path_factory.mktemp('dunya_akis')
    eski = os.environ.get('HRMA_PROJECTS_DIR')
    os.environ['HRMA_PROJECTS_DIR'] = str(depo)
    s = UygulamaSunucusu(gunluk_yolu=str(depo / 'sunucu.log'))
    try:
        s.baslat()
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=str(CHROME), headless=True, args=[
                '--disable-3d-apis', '--disable-gpu', '--use-gl=disabled'])
            yield b, s.temel_url
            b.close()
    finally:
        s.durdur()
        if eski is None:
            os.environ.pop('HRMA_PROJECTS_DIR', None)
        else:
            os.environ['HRMA_PROJECTS_DIR'] = eski


def _ac(sayfa):
    b, temel = sayfa
    s = b.new_page(viewport={'width': 1440, 'height': 900})
    s.set_default_timeout(60000)
    s.goto(temel + '/launch-site', wait_until='domcontentloaded')
    s.wait_for_function('window.FlightHandoff && document.getElementById("ls-fly")')
    return s


def _uc(s):
    with s.expect_response(lambda r: '/api/six-dof-analysis' in r.url, timeout=120000) as y:
        s.click('#ls-fly')
    s.wait_for_function('window.LaunchSiteFlightResult !== null', timeout=30000)
    return y.value.request.post_data_json


def test_elle_girilen_saha_rakimiyla_ucar(sayfa):
    """Kullanıcı "Sahayı çöz"e HİÇ basmaz; uçuş isteği yine rakımı taşır."""
    s = _ac(sayfa)
    try:
        assert s.get_attribute('#ls-fly', 'aria-disabled') == 'true'
        assert s.is_visible('#ls-ucur-not') and not s.is_visible('#ls-right')
        s.select_option('#ls-vehicle-source', 'example')
        s.wait_for_function("document.getElementById('ls-fly').getAttribute('aria-disabled') === 'false'")
        s.fill('#ls-lat', '32.9903')
        s.fill('#ls-lon', '-106.9750')
        govde = _uc(s)          # odak alandan düğmeye geçer: yazılan koordinat uygulanır
        assert govde['launch_altitude'] == pytest.approx(1410.0, abs=1.0)
        r = s.evaluate('window.LaunchSiteFlightResult')
        assert r['site']['elevation_m'] == pytest.approx(1410.0, abs=1.0)
        assert r['site']['elevation_source'] == 'site_resolved'
        assert s.is_visible('#ls-right') and s.is_visible('#ls-apogee')
        # WebGL yok: izleme ekranı kendiliğinden açılmaz
        assert s.evaluate('window.LaunchSiteTracking.state().acik') is False
    finally:
        s.close()


def test_saha_cozulemezse_ucmaz_ve_soyler(sayfa):
    """Çözüm ucu düşerse 0 m varsayılıp uçulmaz."""
    s = _ac(sayfa)
    try:
        s.select_option('#ls-vehicle-source', 'example')
        s.wait_for_function("document.getElementById('ls-fly').getAttribute('aria-disabled') === 'false'")
        s.route('**/api/launch-site/resolve', lambda r: r.fulfill(status=503, body='{}'))
        ucus = []
        s.on('request', lambda r: ucus.append(r.url) if 'six-dof' in r.url else None)
        s.fill('#ls-lat', '38.75')
        s.fill('#ls-lon', '33.4')
        s.click('#ls-fly')
        s.wait_for_function("document.getElementById('ls-lat').classList.contains('ls-input-invalid')")
        assert ucus == [] and s.evaluate('window.LaunchSiteFlightResult') is None
        assert s.inner_text('#ls-status').strip() and s.is_visible('#ls-resolve')
    finally:
        s.close()


def test_cevrimici_acikken_secim_disari_istek_cikarmaz(sayfa):
    """Open-Meteo kutusu açıkken harita seçimi tek başına istek göndermez;
    istek yalnız "Sahayı çöz" ya da "Uçur" ile çıkar (rıza eylemi)."""
    s = _ac(sayfa)
    try:
        s.wait_for_timeout(500)
        istek = []
        s.route('**/api/launch-site/resolve', lambda r: (
            istek.append(r.request.post_data_json), r.fulfill(status=503, body='{}')))
        s.evaluate("""() => { const c = document.getElementById('ls-online');
            c.checked = true; c.dispatchEvent(new Event('change', {bubbles: true})); }""")
        s.fill('#ls-lat', '41.0')
        s.fill('#ls-lon', '29.0')
        s.press('#ls-lon', 'Enter')
        s.wait_for_timeout(700)
        assert istek == []
        s.click('#ls-resolve')
        s.wait_for_timeout(500)
        assert [i['use_online'] for i in istek] == [True]
    finally:
        s.close()
