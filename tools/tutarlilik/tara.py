"""Ekran ve dosya taraması: her yerdeki bütün sayılı metinleri toplar.

Kullanım:
  python -m tools.tutarlilik.tara --taban http://127.0.0.1:8996 --cikti DIZIN \
      [--motor hybrid solid liquid space] [--dil tr en] [--dosyasiz] [--analizsiz]

Çıktı: ``DIZIN/<motor>_<dil>.json`` = ``{'yanit', 'kayit': [{yer, y, b, a, m}]}``
ve ``DIZIN/dosya/<motor>_<dil>/``. Sayı üretmez; ekrandaki ve dosyadaki metni
okur. Ekranlar gerçek tarayıcıda, hesap gerçek uçta koşar. 3B çizim kapalıdır
(``--disable-3d-apis``): sayılar WebGL istemez.
"""
import argparse
import base64
import glob
import io
import json
import os
import re
import subprocess
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import quote

BURASI = Path(__file__).resolve().parent
DOKUM = (BURASI / 'dokum.js').read_text(encoding='utf-8')
CHROME = os.environ.get('HRMA_TEST_CHROME') or next(iter(sorted(glob.glob(
    str(Path.home() / 'Library/Caches/ms-playwright/chromium-*/*/*.app'
        '/Contents/MacOS/Google Chrome for Testing')), reverse=True)), None)
#: motor -> (ekran, proje adı[, forma yazılan girdiler]). ``space`` örnek projede
#: yoktur; proje klasöründe "Uzay denemesi LOX-RP1 20kN" varsa taranır.
MOTOR = {'hybrid': ('hibrit', 'Example Hybrid N2O-HTPB 3kN'),
         'solid': ('kati', 'Example Solid KNDX BATES 75mm'),
         'liquid': ('sivi', 'Example Liquid LOX-RP1 25kN'),
         'space': ('sivi', 'Uzay denemesi LOX-RP1 20kN')}
ANALIZ = ('yapisal', 'isil', 'cfd', 'calkanti', 'tarama')
#: dosyalar: aktarim/govde.js ISTEK anahtarları (menünün düğmeleri)
DOSYA = {'hybrid': ('pdf:summary', 'pdf:technical', 'excel', 'eng', 'cizim'),
         'solid': ('pdf:summary', 'pdf:technical', 'excel', 'eng', 'cizim'),
         'liquid': ('pdf:summary', 'pdf:technical', 'excel', 'eng', 'cizim')}
DOSYA['space'] = DOSYA['liquid']
TIKLA = 's => { const e = document.querySelector(s); if (e) e.click(); return !!e; }'


def _oku(s, secici):
    return s.evaluate('([f, q]) => { const r = document.querySelector(q);'
                      ' return r ? eval(f)(r) : []; }', [DOKUM, secici])


def _ekle(kayit, yer, liste):
    kayit += [dict(k, yer=yer) for k in liste]


def _tek(s, kayit, yer, secici):
    _ekle(kayit, yer, _oku(s, secici))


def _gir(s, girdi):
    """Forma sırayla değer yazar (kullanıcı gibi: ``input`` + ``change``)."""
    for k, v in girdi.items():
        yok = s.evaluate("""([k, v]) => {
          const e = document.querySelector('#form #' + CSS.escape(k));
          if (!e) return k + ' yok';
          if (e.type === 'checkbox') { if (e.checked !== !!v) e.click(); return ''; }
          e.value = v; if (e.value !== String(v)) return k + ' = ' + e.value;
          for (const o of ['input', 'change'])
            e.dispatchEvent(new Event(o, {bubbles: true}));
          return ''; }""", [k, v])
        if yok:
            raise ValueError('form alanı yazılamadı: ' + yok)
        s.wait_for_timeout(30)


def ac(baglam, taban, motor, dil):
    s = baglam.new_page()
    s.set_default_timeout(240000)
    s.hatalar = []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)[:200]))
    s.add_init_script("localStorage.setItem('hrma_lang', '%s')" % dil)
    ekran, ad = MOTOR[motor][:2]
    s.goto('%s/yeni/%s' % (taban, ekran) + ('?project=' + quote(ad) if ad else ''))
    s.wait_for_function("document.documentElement.dataset.hazir === '1'")
    s.wait_for_load_state('networkidle')
    if len(MOTOR[motor]) > 2:
        _gir(s, MOTOR[motor][2])
    s.evaluate(TIKLA, '#hesapla')
    s.wait_for_function("window.currentResults && !document.querySelector("
                        "'#hesapla').disabled")
    # CAD planı ve bölüm verisi hesap bitince ayrı istekle gelir
    s.wait_for_load_state('networkidle')
    s.wait_for_timeout(1500)
    return s


def calisma(s, kayit):
    s.evaluate(TIKLA, '.gor a[href="#calisma"]')
    s.wait_for_timeout(400)
    _tek(s, kayit, 'calisma/kunye', '#kunye')
    for p in s.evaluate("[...document.querySelectorAll('#parca button')].map("
                        "b => b.dataset.p)"):
        s.evaluate(TIKLA, '#parca [data-p="%s"]' % p)
        s.wait_for_timeout(60)
        _tek(s, kayit, 'calisma/parca:' + p, '#secp')
    # katıda bölüm düğmesi kesitin üstünde tek düğmedir (#tkes); parça adı
    # niteliğindedir, dört parça sırayla açılır
    for p in ('tane', 'kasa', 'kapak', 'nozul'):
        if not s.evaluate("p => { const b = document.querySelector('#tkes');"
                          " if (b) { b.dataset.p = p; b.click(); }"
                          " return !!b; }", p):
            break
        s.wait_for_timeout(60)
        _tek(s, kayit, 'calisma/parca:' + p, '#secp')
    _tek(s, kayit, 'calisma/cea', '#ceak')
    _tek(s, kayit, 'calisma/uyari', '#uyk')
    _tek(s, kayit, 'calisma/kesit', '#s5')
    _tek(s, kayit, 'calisma/form', '#form')
    son = s.evaluate("() => { const r = document.querySelector('#zamanS');"
                     " return r ? +r.max : null; }")
    for ad, i in (('bas', 0), ('son', son)) if son is not None else ():
        s.evaluate("i => { const r = document.querySelector('#zamanS');"
                   " r.value = i; r.dispatchEvent(new Event('input',"
                   " {bubbles: true})); }", i)
        s.wait_for_timeout(120)
        _tek(s, kayit, 'calisma/zaman:' + ad, '#zaman')


def cad(s, kayit):
    s.evaluate(TIKLA, '.gor a[href="#cad"]')
    s.wait_for_timeout(1500)
    _tek(s, kayit, 'cad/ozet', '#csag')
    for p in s.evaluate("[...document.querySelectorAll('#agac li')].map("
                        "b => b.dataset.p)"):
        s.evaluate(TIKLA, '#agac li[data-p="%s"] button.p' % p)
        s.wait_for_timeout(60)
        _tek(s, kayit, 'cad/parca:' + p, '#csag')
        s.evaluate(TIKLA, '#agac li[data-p="%s"] button.p' % p)


def ates(s, kayit):
    s.evaluate(TIKLA, '.gor a[href="#ates"]')
    s.wait_for_timeout(700)
    _tek(s, kayit, 'ates', '#gAtes, .atesk')


def sonuc(s, kayit):
    s.evaluate(TIKLA, '.gor a[href="#sonuc"]')
    s.wait_for_timeout(700)
    _tek(s, kayit, 'sonuc/kenar', '.kenar')
    for k in s.evaluate("[...document.querySelectorAll('.kenar [data-bol]')]"
                        ".map(e => e.dataset.bol)"):
        s.evaluate(TIKLA, '.kenar [data-bol="%s"]' % k)
        s.wait_for_timeout(200)
        # kendi koşusunu isteyen kart (gerileme): sayaç yazısı bitene dek
        s.wait_for_function("![...document.querySelectorAll('.sbol:not([hidden])"
                            " .edurum:not(.hata)')].some(e => e.textContent)",
                            timeout=120000)
        s.evaluate("document.querySelectorAll('.sbol details').forEach("
                   "d => { d.open = true; })")
        s.wait_for_timeout(80)
        _tek(s, kayit, 'sonuc/' + k, '.sbol:not([hidden])')


def analiz(s, kayit, taban, hangi=ANALIZ):
    """Son hesabı devralan analiz ekranı (adres projesiz: yeniden hesap yok)."""
    s.goto(taban + '/yeni/analiz')
    s.wait_for_function("document.documentElement.dataset.hazir === '1'")
    for a in hangi:
        s.evaluate("a => { HRMAAnaliz.git(a); const d = HRMAAnaliz.durum(a);"
                   " if (d && d.hal === 'bos') HRMAAnaliz.kos(a); }", a)
        try:
            s.wait_for_function(
                "a => { const d = HRMAAnaliz.durum(a); return !d || "
                "!['kosuyor', 'bos'].includes(d.hal); }", arg=a,
                timeout=150000)
        except Exception:                                      # noqa: BLE001
            kayit.append({'yer': 'analiz/' + a, 'y': 'kesildi', 'b': '',
                          'a': '', 'm': 'süre 150 s doldu'})
            continue
        s.evaluate("document.querySelectorAll('.sbol details').forEach("
                   "d => { d.open = true; })")
        s.wait_for_timeout(500)
        _tek(s, kayit, 'analiz/' + a, '.sbol:not([hidden])')


def ucus(s, kayit, taban):
    s.goto(taban + '/yeni/ucus')
    s.wait_for_function("document.documentElement.dataset.hazir === '1'")
    s.wait_for_timeout(800)
    s.evaluate("document.querySelectorAll('.uc-form details').forEach("
               "d => { d.open = true; })")
    _tek(s, kayit, 'ucus/form', '.uc-form')
    s.evaluate(TIKLA, '[data-is=ucur]')
    s.wait_for_timeout(600)
    s.wait_for_function("!document.querySelector('#ekran').classList"
                        ".contains('kosuyor')", timeout=200000)
    s.wait_for_timeout(800)
    for ad, q in (('hukum', '.uc-huk'), ('son', '.uc-son'),
                  ('olay', '.uc-olay'), ('dayanak', '.uc-uy'),
                  ('calkanti', '.uc-ck')):
        _tek(s, kayit, 'ucus/' + ad, q)


DOSYA_ISTE = """async ([k, r]) => {
  const { ISTEK } = await import('/static/ui/js/aktarim/govde.js');
  const tur = document.documentElement.dataset.ekran, y = window.currentResults;
  const q = ISTEK[k](tur, y, { rapor: r });
  const c = await fetch(q.uc, { method: 'POST', headers: {
    'Content-Type': 'application/json' }, body: JSON.stringify(q.govde) });
  if (!c.ok) return { hata: (await c.text()).slice(0, 400), kod: c.status };
  if (q.icerik) { const j = await c.json(); return { ad: q.ad, metin: j[q.icerik] }; }
  const b = new Uint8Array(await c.arrayBuffer()); let s = '';
  for (let i = 0; i < b.length; i += 32768) s += String.fromCharCode(...b.subarray(i, i + 32768));
  return { ad: q.ad, b64: btoa(s) }; }"""


def dosya_satirlari(ad, ham):
    """Dosya -> [(alt yer, ad, metin)]; PDF ``pdftotext -layout``, xlsx openpyxl."""
    if ad.endswith('.pdf') or ham[:5] == b'%PDF-':
        with tempfile.NamedTemporaryFile(suffix='.pdf') as f:
            f.write(ham)
            f.flush()
            t = subprocess.run(['pdftotext', '-layout', f.name, '-'],
                               capture_output=True, check=True).stdout
        for i, sayfa in enumerate(t.decode('utf-8', 'replace').split('\f')):
            for l in sayfa.splitlines():
                p = [q for q in re.split(r'\s{2,}', l.strip()) if q]
                if len(p) > 1 and re.search(r'\d', ' '.join(p[1:])):
                    yield 's%d' % (i + 1), p[0], ' '.join(p[1:])
                elif p and re.search(r'\d', l):
                    # ad ile sayı arasında tek boşluk olan satır
                    q = re.match(r'([^\d:;=()]{6,}?) ([−-]?\d.*)$', l.strip())
                    yield ('s%d' % (i + 1), *(q.groups() if q else
                                              ('', l.strip())))
    elif ad.endswith('.xlsx'):
        import openpyxl
        kitap = openpyxl.load_workbook(io.BytesIO(ham), read_only=True)
        for sayfa in kitap:
            satirlar = list(sayfa.iter_rows(values_only=True))
            for r in satirlar[1:41] if len(satirlar[0]) > 2 else satirlar:
                if len(r) == 2 and (isinstance(r[1], (int, float)) or
                                    re.match(r'[−-]?\d[\d.,]*$', str(r[1] or ''))):
                    yield sayfa.title, str(r[0]), str(r[1])
    elif ad.endswith('.zip'):
        with zipfile.ZipFile(io.BytesIO(ham)) as z:
            for n in z.namelist():
                if re.search(r'\.(txt|md|eng|csv|json|pdf)$', n):
                    for a, b, c in dosya_satirlari(n, z.read(n)):
                        yield n + '#' + a, b, c
    else:
        for l in ham.decode('utf-8', 'replace').splitlines():
            if re.search(r'\d', l):
                yield '', l.split(':')[0] if ':' in l else '', l


def dosyalar(s, kayit, motor, klasor, liste=None):
    klasor.mkdir(parents=True, exist_ok=True)
    for k in liste or DOSYA[motor]:
        k, _, r = k.partition(':')
        yer = 'dosya/' + k + (':' + r if r else '')
        y = s.evaluate(DOSYA_ISTE, [k, r])
        if 'hata' in y:
            kayit.append({'yer': yer, 'y': 'hata', 'b': '', 'a': str(y['kod']),
                          'm': y['hata']})
            continue
        ham = y['metin'].encode() if 'metin' in y else base64.b64decode(y['b64'])
        ad = re.sub(r'[^\w.-]+', '_', y['ad'])
        (klasor / ad).write_bytes(ham)
        for alt, a, m in dosya_satirlari(ad, ham):
            kayit.append({'yer': yer, 'y': 'dosya', 'b': alt, 'a': a, 'm': m})


def _js_ver(govde):
    # Playwright iki değişkenli işleve isteği de verir; tek değişken şart
    return lambda r: r.fulfill(status=200, content_type='text/javascript',
                               body=govde)


UC = {'hybrid': '/calculate', 'solid': '/calculate_solid',
      'liquid': '/calculate_liquid', 'space': '/calculate_liquid'}


def tara(taban, motor, dil, cikti, dosyali=True, analizli=True, tarayici=None,
         yanit=None, bozma=(), analizler=ANALIZ, ucuslu=True, dosya_listesi=None):
    """Bir motoru bir dilde tarar; ``{'yanit', 'kayit', 'hatalar'}`` döndürür.

    ``yanit`` verilirse hesap yeniden koşmaz: aynı yanıt (metin) ekrana verilir.
    ``bozma``: ``[(js yolu, eski, yeni)]``, kaynağa dokunmadan tarayıcıya giden
    JS'i değiştirir (mutasyon sınaması); ``eski`` yoksa hata verir.
    """
    baglam = tarayici.new_context(viewport={'width': 1440, 'height': 900})
    kayit = []
    if yanit is not None:
        baglam.route('**' + UC[motor], lambda r: r.fulfill(
            status=200, content_type='application/json', body=yanit))
    for js, eski, yeni in bozma:
        kaynak = (BURASI.parents[1] / 'hrma/static/ui/js' / js).read_text(encoding='utf-8')
        if eski not in kaynak:
            raise ValueError('mutasyon metni %s içinde yok: %s' % (js, eski))
        baglam.route('**/static/ui/js/' + js + '*',
                     _js_ver(kaynak.replace(eski, yeni)))
    s = ac(baglam, taban, motor, dil)
    y = s.evaluate('window.currentResults')
    calisma(s, kayit)
    cad(s, kayit)
    ates(s, kayit)
    sonuc(s, kayit)
    if dosyali:
        dosyalar(s, kayit, motor, Path(cikti) / 'dosya' / ('%s_%s' % (motor, dil)),
                 dosya_listesi)
    if analizli:
        analiz(s, kayit, taban, analizler)
        if ucuslu:
            ucus(s, kayit, taban)
    o = {'motor': motor, 'dil': dil, 'yanit': y, 'kayit': kayit,
         'hatalar': s.hatalar}
    baglam.close()
    return o


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--taban', required=True)
    p.add_argument('--cikti', required=True)
    p.add_argument('--motor', nargs='+', default=list(MOTOR))
    p.add_argument('--dil', nargs='+', default=['tr'])
    p.add_argument('--dosyasiz', action='store_true')
    p.add_argument('--analizsiz', action='store_true')
    a = p.parse_args()
    c = Path(a.cikti)
    c.mkdir(parents=True, exist_ok=True)
    # Tarayıcı yalnız koşuda gerekir; modül tarayıcısız ortamda da yüklenir.
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b = pw.chromium.launch(executable_path=CHROME,
                               args=['--disable-3d-apis'])
        for motor in a.motor:
            for dil in a.dil:
                o = tara(a.taban, motor, dil, c, not a.dosyasiz,
                         not a.analizsiz, b)
                (c / ('%s_%s.json' % (motor, dil))).write_text(
                    json.dumps(o, ensure_ascii=False), encoding='utf-8')
                yer = {}
                for k in o['kayit']:
                    yer[k['yer'].split(':')[0]] = yer.get(k['yer'].split(':')[0], 0) + 1
                print(motor, dil, len(o['kayit']), yer, o['hatalar'], flush=True)
        b.close()


if __name__ == '__main__':
    main()
