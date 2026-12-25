#!/usr/bin/env python3
"""Kılavuzun ekran görüntülerini tek komutla çeker.

Plan: ``docs/user_guide/goruntu_plani.json``. Her kayıt bir kılavuz şeklidir:
hangi ekrandan, hangi örnek projeyle, hangi adımlarla ve hangi genişlikte
çekileceği orada yazar. Bu betik adım yorumlayıcısıdır; ekrana özgü bilgi
taşımaz.

    python tools/kilavuz_goruntu.py                    # hepsi, depoya
    python tools/kilavuz_goruntu.py --dil en           # İngilizce kılavuzunkiler
    python tools/kilavuz_goruntu.py --yalniz acilis_tr hibrit_calisma_tr
    python tools/kilavuz_goruntu.py --cikti /gecici/dizin --sunucu http://127.0.0.1:8987
    python tools/kilavuz_goruntu.py --kucult           # çekmeden, var olanları
    python tools/kilavuz_goruntu.py --liste

Düz ekranlar 256 renklik paletle yazılır (:func:`kucult`); planda ``tam_renk``
olan kareler (ışıklı katı, jet, küre, ısı akısı alanı) renk geçişi basamaklanmasın
diye yalnız kayıpsız sıkıştırılır.

``--sunucu`` verilmezse uygulama bu süreçte, örnek projelerin geçici bir
kopyasıyla başlatılır; kullanıcının proje dizinine dokunulmaz. Aynı örneği
kullanan kayıtlar tek hesapla çekilir. Bir adım tutmazsa o görüntü yazılmaz,
adı ve nedeni yazılır, çıkış kodu 1 olur.
"""
import argparse
import glob
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import quote

KOK = Path(__file__).resolve().parents[1]
PLAN = KOK / 'docs/user_guide/goruntu_plani.json'
KILAVUZ = PLAN.parent

#: Playwright'ın kurduğu Chrome for Testing (tests/ui ile aynı yer).
CHROME = os.environ.get('HRMA_TEST_CHROME') or next(iter(sorted(glob.glob(
    str(Path.home() / 'Library/Caches/ms-playwright/chromium-*/*/*.app'
        '/Contents/MacOS/Google Chrome for Testing')), reverse=True)), None)

#: Dil başına: planın kayıt listesi, ekranda işin sürdüğünü gösteren metinler
#: (kare bunlar kalkınca çekilir), analizin başlatma ve durdurma düğmesi.
DILLER = {
    'tr': {'liste': 'goruntuler', 'yerel': 'tr-TR', 'hesapla': 'Hesapla',
           'durdur': 'Durdur',
           'suruyor': ('Hesaplanıyor', 'kuruluyor', 'hazırlanıyor',
                       'Motor hesaplanıyor', 'Proje açılıyor')},
    'en': {'liste': 'goruntuler_en', 'yerel': 'en-US', 'hesapla': 'Calculate',
           'durdur': 'Stop',
           'suruyor': ('Calculating', 'Building the CAD section',
                       'Building the 3D', 'Preparing the CAD section',
                       'Preparing the field', 'Opening the project')},
}

_ADIM = {}


def adim(f):
    _ADIM[f.__name__] = f
    return f


@adim
def ac(p, plan, k, v):
    """Ekranı açar. ``{ornek}`` kaydın örnek projesidir."""
    yol = v
    if k.get('ornek'):
        ad = plan['ornekler'][k['ornek']]
        yol = v.replace('{ornek}', quote(ad))
    p.goto(plan['_sunucu'] + yol)
    p.wait_for_load_state('networkidle')


@adim
def bekle(p, plan, k, v):
    p.wait_for_timeout(int(v))


@adim
def hesapla(p, plan, k, v):
    p.click('#hesapla')
    p.wait_for_timeout(300)
    p.wait_for_function("!document.querySelector('#hesapla').disabled",
                        timeout=180000)
    bitti(p, plan)


@adim
def sekme(p, plan, k, v):
    """Üst çubuktaki görünüm sekmesi; başka sayfaya da götürebilir."""
    p.locator('header.ust').get_by_text(v, exact=True).first.click()
    p.wait_for_load_state('networkidle')
    bitti(p, plan)


@adim
def bolum(p, plan, k, v):
    """Sonuç görünümünün soldaki dizininden bölüm."""
    p.locator('#gSonuc nav button, #gSonuc aside button, #gSonuc nav a') \
        .filter(has_text=v).first.click()
    bitti(p, plan)


@adim
def tikla(p, plan, k, v):
    p.locator(v).first.click()


@adim
def dugme(p, plan, k, v):
    p.get_by_role('button', name=v, exact=True).first.click()


@adim
def metin(p, plan, k, v):
    p.get_by_text(v, exact=True).first.click()
    bitti(p, plan)


@adim
def yaz(p, plan, k, v):
    """``{alan_kimliği: değer}``; kapalı grup açılır."""
    for ad, deger in v.items():
        p.evaluate("a => { const g = document.getElementById(a)"
                   ".closest('.ic'); if (g && g.hidden) "
                   "g.previousElementSibling.click(); }", ad)
        p.fill('#' + ad, str(deger))
        p.press('#' + ad, 'Tab')


@adim
def sec(p, plan, k, v):
    for secici, etiket in v.items():
        p.select_option(secici, label=etiket)
        p.wait_for_timeout(800)


@adim
def kaydirici(p, plan, k, v):
    """``{seçici: değer}``: sürgü kutusunu değere getirir."""
    for secici, deger in v.items():
        p.locator(secici).first.evaluate(
            "(e, d) => { e.value = d; e.dispatchEvent(new Event('input', "
            "{bubbles: true})); e.dispatchEvent(new Event('change', "
            "{bubbles: true})); }", str(deger))


@adim
def kos(p, plan, k, v):
    """Analizi koşar ve ``Durdur`` düğmesi kalkana dek bekler."""
    d = DILLER[plan['dil']]
    p.get_by_role('button', name=d['hesapla'], exact=True).first.click()
    p.wait_for_timeout(1200)
    p.wait_for_function(
        "x => ![...document.querySelectorAll('button')].some(b => "
        "b.offsetParent && b.innerText.includes(x))", arg=d['durdur'],
        timeout=int(v) * 1000)


def bitti(p, plan, sure_ms=90000):
    """Süren iş metni kalkana dek bekler, sonra iki kare geçirir."""
    p.wait_for_function(
        "L => { if (!document.body) return false; "
        "const t = document.body.innerText; "
        "return !L.some(x => t.includes(x)); }",
        arg=list(DILLER[plan['dil']]['suruyor']),
        timeout=sure_ms)
    p.evaluate("() => new Promise(r => requestAnimationFrame(() => "
               "requestAnimationFrame(r)))")


def plani_oku(yol=PLAN, dil='tr'):
    plan = json.loads(Path(yol).read_text(encoding='utf-8'))
    plan['dil'] = dil
    plan['goruntuler'] = plan[DILLER[dil]['liste']]
    for k in plan['goruntuler']:
        for a in k['adimlar']:
            (ad,) = a
            if ad not in _ADIM:
                raise SystemExit('%s: bilinmeyen adım: %s' % (k['ad'], ad))
    return plan


def sunucu_baslat():
    """Uygulamayı geçici proje diziniyle bu süreçte başlatır."""
    from werkzeug.serving import make_server
    gecici = Path(tempfile.mkdtemp(prefix='kilavuz-goruntu-'))
    for d in (KOK / 'examples').glob('*.hrma'):
        shutil.copy(d, gecici / d.name)
    os.environ['HRMA_PROJECTS_DIR'] = str(gecici)
    sys.path.insert(0, str(KOK))
    from hrma.app import app
    s = make_server('127.0.0.1', 0, app, threaded=True)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s, 'http://127.0.0.1:%d' % s.server_port


#: Paletin ilk kurulumundan sonra tek tek eklenen vurgu renkleri. Uyarı imi,
#: seçili sekme gibi az pikselli renkler ortalamaya karışıp solmasın.
VURGU = 48


def kucult(yol, tam_renk=False):
    """PNG'yi yerinde küçültür; ``(eski bayt, yeni bayt, en büyük renk farkı)``.

    Düz ekranda önce 256 - ``VURGU`` renk orta kesimle bulunur, kalan yerler
    paletten en uzak kalan renklere (uzaklık × piksel sayısı) verilir. Tam renkli kare
    piksel piksel aynı kalır. Boyutu düşürmeyen sonuç yazılmaz."""
    import io
    import numpy as np
    from PIL import Image
    yol = Path(yol)
    eski = yol.stat().st_size
    im = Image.open(yol)
    if im.mode == 'P':
        return eski, eski, 0
    im = im.convert('RGB')
    fark = 0
    cikti = im
    if not tam_renk:
        a = np.asarray(im)
        tek = a.astype(np.uint32) @ np.array([65536, 256, 1], np.uint32)
        kod, ters, say = np.unique(tek.ravel(), return_inverse=True,
                                   return_counts=True)
        renk = np.stack([kod >> 16, kod >> 8 & 255, kod & 255], 1)
        if len(renk) > 256:
            q = im.quantize(256 - VURGU, method=Image.Quantize.MEDIANCUT,
                            kmeans=3, dither=Image.Dither.NONE)
            palet = np.array(q.getpalette(), np.int32).reshape(-1, 3)[
                :256 - VURGU]
        else:
            palet = renk.astype(np.int32)
        r32 = renk.astype(np.int32)
        uzak = np.full(len(renk), 1 << 30)
        yer = np.zeros(len(renk), int)
        for i, p in enumerate(palet):
            d = ((r32 - p) ** 2).sum(1)
            yer[d < uzak], uzak = i, np.minimum(uzak, d)
        while len(palet) < 256 and uzak.max() > 0:
            # büyük fark önce gelir; aynı farkta kalabalık renk
            j = int(np.argmax(uzak * np.log1p(say)))
            palet = np.vstack([palet, r32[j]])
            d = ((r32 - r32[j]) ** 2).sum(1)
            yer[d < uzak], uzak = len(palet) - 1, np.minimum(uzak, d)
        fark = int(np.abs(palet[yer] - r32).max())
        cikti = Image.fromarray(
            yer[ters].reshape(a.shape[:2]).astype(np.uint8), 'P')
        cikti.putpalette(palet.astype(np.uint8).tobytes())
    b = io.BytesIO()
    cikti.save(b, 'PNG', optimize=True)
    if len(b.getvalue()) >= eski:
        return eski, eski, 0
    yol.write_bytes(b.getvalue())
    return eski, len(b.getvalue()), fark


def cek(plan, kayitlar, cikti):
    from playwright.sync_api import sync_playwright
    hatalar = []
    with sync_playwright() as pw:
        # Metal arka ucu: 3B sahne ekran kartında çizilir (macOS); başka
        # sistemde bayrak yok sayılır.
        b = pw.chromium.launch(executable_path=CHROME,
                               args=['--use-angle=metal', '--enable-gpu'])
        baglam = {}
        onceki = (None, None)
        for k in kayitlar:
            t0 = time.monotonic()
            boyut = (k['genislik'], k['yukseklik'])
            if boyut not in baglam:
                c = b.new_context(
                    viewport={'width': boyut[0], 'height': boyut[1]},
                    device_scale_factor=plan['piksel_orani'],
                    locale=DILLER[plan['dil']]['yerel'],
                    reduced_motion='reduce')
                c.add_init_script(
                    "try{localStorage.setItem('hrma_lang', '%s')}catch(e){}"
                    % plan['dil'])
                baglam[boyut] = c.new_page()
            p = baglam[boyut]
            adimlar = k['adimlar']
            # Bir önceki kayıtla aynı başlangıç adımları yeniden koşulmaz.
            ortak = 0
            if onceki[0] == boyut and k.get('surdur'):
                ortak = k['surdur']
                if onceki[1][:ortak] != adimlar[:ortak]:
                    ortak = 0
            try:
                for a in adimlar[ortak:]:
                    ((ad, v),) = a.items()
                    _ADIM[ad](p, plan, k, v)
                bitti(p, plan)
                hedef = cikti / k['dosya']
                hedef.parent.mkdir(parents=True, exist_ok=True)
                kare = {'path': str(hedef)}
                if k.get('kirp'):
                    p.locator(k['kirp']).first.screenshot(**kare)
                else:
                    p.screenshot(**kare)
                onceki = (boyut, adimlar)
                _, bayt, _ = kucult(hedef, k.get('tam_renk', False))
                print('%-28s %5.1f s  %4d KB  %s' % (
                    k['ad'], time.monotonic() - t0, bayt // 1024, hedef),
                    flush=True)
            except Exception as e:  # görüntü yazılmaz, neden adıyla durur
                hatalar.append(k['ad'])
                onceki = (None, None)
                print('%-28s ÇEKİLEMEDİ: %s' % (
                    k['ad'], str(e).splitlines()[0][:200]), flush=True)
        b.close()
    return hatalar


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--yalniz', nargs='+', metavar='AD')
    ap.add_argument('--cikti', type=Path, default=KILAVUZ,
                    help='görüntü yollarının kökü (varsayılan: '
                         'docs/user_guide)')
    ap.add_argument('--sunucu', help='çalışan uygulamanın adresi')
    ap.add_argument('--plan', type=Path, default=PLAN)
    ap.add_argument('--dil', choices=sorted(DILLER), default='tr')
    ap.add_argument('--liste', action='store_true')
    ap.add_argument('--kucult', action='store_true',
                    help='çekmez; var olan görüntüleri küçültür')
    a = ap.parse_args(argv)
    plan = plani_oku(a.plan, a.dil)
    kayitlar = plan['goruntuler']
    if a.liste:
        for k in kayitlar:
            print('%-28s %-8s %d×%d  %s' % (k['ad'], k.get('ornek') or '-',
                                            k['genislik'], k['yukseklik'],
                                            k['dosya']))
        return 0
    if a.yalniz:
        bilinmeyen = set(a.yalniz) - {k['ad'] for k in kayitlar}
        if bilinmeyen:
            raise SystemExit('planda yok: ' + ', '.join(sorted(bilinmeyen)))
        kayitlar = [k for k in kayitlar if k['ad'] in a.yalniz]
    if a.kucult:
        once = sonra = 0
        for k in kayitlar:
            e, y, f = kucult(a.cikti / k['dosya'], k.get('tam_renk', False))
            once, sonra = once + e, sonra + y
            print('%-28s %5d → %4d KB  en büyük renk farkı %d%s' % (
                k['ad'], e // 1024, y // 1024, f,
                '  (tam renk, kayıpsız)' if k.get('tam_renk') else ''))
        print('toplam %.1f → %.1f MB' % (once / 1e6, sonra / 1e6))
        return 0
    if not CHROME:
        raise SystemExit('Chrome for Testing bulunamadı '
                         '(HRMA_TEST_CHROME ile yol verilebilir)')
    s = None
    if a.sunucu:
        plan['_sunucu'] = a.sunucu.rstrip('/')
    else:
        s, plan['_sunucu'] = sunucu_baslat()
    try:
        hatalar = cek(plan, kayitlar, a.cikti)
    finally:
        if s is not None:
            s.shutdown()
    print('%d görüntü çekildi, %d çekilemedi' % (
        len(kayitlar) - len(hatalar), len(hatalar)))
    return 1 if hatalar else 0


if __name__ == '__main__':
    sys.exit(main())
