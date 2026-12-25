"""Üç örnek motorun hesap gövdesini uygulamanın kendi ekranından yakalar.

Kılavuzun örnek sayıları, kullanıcı örneği açıp Hesapla'ya basınca çıkan
sayılardır. Gövde bu yüzden elle yazılmaz: örnek proje yeni ekranda açılır,
Hesapla'ya basılır, giden istek yakalanır (hesap koşmaz). Sonuç
``tests/support/kilavuz_govdeleri.json`` dosyasına yazılır; form ya da örnek
değişince ``ornek_sayilari.py --yaz`` bunu kendiliğinden yeniler.
"""
import contextlib
import glob
import json
import os
import shutil
import tempfile
import threading
from pathlib import Path
from urllib.parse import quote

KOK = Path(__file__).resolve().parents[2]
ORNEK = {
    '/calculate': ('hibrit', 'Example Hybrid N2O-HTPB 3kN'),
    '/calculate_solid': ('kati', 'Example Solid KNDX BATES 75mm'),
    '/calculate_liquid': ('sivi', 'Example Liquid LOX-RP1 25kN'),
}
#: Hesaba girmeyen beyan alanları: projenin adı, açıklaması, kaynağı.
BEYAN = ('motor_name', 'motor_description', 'design_config_opened',
         'design_config_source', 'design_config_fields')

#: Bekleme sınırı; yüklü makinede sayfa açılışı 30 saniyeyi geçiyor.
SURE_MS = 300000


def chrome():
    yol = os.environ.get('HRMA_TEST_CHROME')
    return yol or next(iter(sorted(glob.glob(str(
        Path.home() / 'Library/Caches/ms-playwright/chromium-*/*/*.app'
        '/Contents/MacOS/Google Chrome for Testing')), reverse=True)), None)


def _kesici(giden):
    def kes(istek):
        giden.append(istek.request.post_data)
        istek.abort()
    return kes


@contextlib.contextmanager
def tarayici():
    """Geçici proje dizinli sunucu ve ekransız Chrome: ``(b, taban)``."""
    from playwright.sync_api import sync_playwright
    from werkzeug.serving import make_server
    eski = os.environ.get('HRMA_PROJECTS_DIR')
    with tempfile.TemporaryDirectory(prefix='kilavuz-govde-') as d:
        for p in (KOK / 'examples').glob('*.hrma'):
            shutil.copy(p, d)
        os.environ['HRMA_PROJECTS_DIR'] = d
        from hrma.app import app
        sunucu = make_server('127.0.0.1', 0, app, threaded=True)
        threading.Thread(target=sunucu.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as pw:
                b = pw.chromium.launch(executable_path=chrome(),
                                       args=['--disable-3d-apis'])
                yield b, 'http://127.0.0.1:%d/yeni/' % sunucu.server_port
                b.close()
        finally:
            sunucu.shutdown()
            if eski is None:
                os.environ.pop('HRMA_PROJECTS_DIR', None)
            else:
                os.environ['HRMA_PROJECTS_DIR'] = eski


def tarayici_var():
    try:
        import playwright.sync_api                               # noqa: F401
    except ImportError:
        return False
    return bool(chrome())


def yakala():
    """``{uç: gövde}``; her örnek kendi ekranında açılıp Hesapla'ya basılır."""
    cikti = {}
    with tarayici() as (b, taban):
        for uc, (ekran, ad) in ORNEK.items():
            s, giden = b.new_page(), []
            s.set_default_timeout(SURE_MS)
            s.route('**' + uc, _kesici(giden))
            s.goto(taban + ekran + '?project=' + quote(ad))
            s.wait_for_function(
                "document.documentElement.dataset.hazir === '1'")
            s.wait_for_load_state('networkidle')
            s.wait_for_timeout(1200)
            if not giden:              # örneği açınca ekran hesaplamadıysa
                s.click('#hesapla')
                s.wait_for_timeout(500)
            assert giden, uc + ': istek yakalanamadı'
            cikti[uc] = {k: v for k, v in json.loads(giden[-1]).items()
                         if k not in BEYAN}
            s.close()
    return cikti


def analizler(yanit, dokum=print):
    """Üç örnekte CFD, yapısal ve ısıl analizin EKRANDA yazan sayıları.

    ``yanit(uç)`` motorun hesap yanıtıdır; sayfaya o verilir, motor ikinci kez
    çözülmez. Analizlerin kendisi sunucuda gerçekten koşar."""
    cikti = {}
    with tarayici() as (b, taban):
        for uc, (ekran, ad) in ORNEK.items():
            s = b.new_page(viewport={'width': 1440, 'height': 900})
            s.set_default_timeout(SURE_MS)
            s.add_init_script("localStorage.setItem('hrma_lang', 'tr')")
            metin = json.dumps(yanit(uc))
            s.route('**' + uc, lambda r, _=None, metin=metin: r.fulfill(
                body=metin, content_type='application/json'))
            s.goto(taban + 'analiz?project=' + quote(ad))
            s.wait_for_function("document.documentElement.dataset.hazir === '1'",
                                timeout=SURE_MS)
            for an in ('cfd', 'yapisal', 'isil') + (
                    ('tarama',) if ekran == 'hibrit' else ()):
                if not s.locator('.kenar [data-an=%s]' % an).count():
                    continue
                s.click('.kenar [data-an=%s]' % an)
                kos = s.locator('[data-kos]')
                if not kos.count() or not kos.first.is_visible():
                    continue
                kos.first.click()
                s.wait_for_function(
                    "a => ['hata', 'tamam', 'bos'].includes("
                    "HRMAAnaliz.durum(a).hal)", arg=an, timeout=600000)
                cikti[ekran + '.' + an] = {
                    'hukum': s.inner_text('.an-huk h2'),
                    'sayi': s.locator('.dortlu .dg').all_inner_texts(),
                    # koşu süresi makineye bağlıdır, kayda girmez
                    'alt': [x for x in s.locator(
                        '.dortlu .alt').all_inner_texts()
                        if 'çözüldü' not in x]}
                dokum(ekran, an, cikti[ekran + '.' + an])
            if ekran == 'kati':
                cikti['kati.ucus'] = _ucus(s, taban, ad)
                dokum(ekran, 'ucus', cikti['kati.ucus'])
            s.close()
    return cikti


def _ucus(s, taban, ad):
    """Uçuş ekranı: hüküm cümlesi, altındaki açıklama ve sonuç satırları."""
    s.goto(taban + 'ucus?project=' + quote(ad))
    s.wait_for_function("document.documentElement.dataset.hazir === '1'",
                        timeout=SURE_MS)
    s.wait_for_function(
        "() => { const h = document.querySelector('.uc-huk');"
        " return h && /tepe/.test(h.innerText); }", timeout=SURE_MS)
    m = s.inner_text('.uc-huk').split('\n')
    sonuc = s.inner_text('main.uc')
    return {'hukum': m[0], 'sayi': [], 'alt': [x for x in m[1:] if x.strip()],
            'mach': sonuc.split('En büyük Mach')[1].split('\n')[1].strip()}


