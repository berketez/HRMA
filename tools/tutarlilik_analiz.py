"""Analiz kartları taraması: her kartı gerçekten koşar, ekranını ve isteğini okur.

  python tools/tutarlilik_analiz.py --taban http://127.0.0.1:9413 --cikti DIZIN \
      --motor ornek_hib hib5k [--kart yapisal gecici:chug ...] [--dil tr] [--sn 600]

Motorlar: ``MOTORLAR`` (üç örnek proje + 6+1 portlu 5 kN hibrit + LOX/metan
50 kN). Çıktı ``DIZIN/<motor>_yanit.json`` (hesabın yanıtı; varsa yeniden
hesap yapılmaz) ve kart başına ``DIZIN/<motor>__<kart>[_<bölüm>].json``:
``{hal, neden, istek: [[uç, gövde]], alan, kayit, y, sn}``. ``kayit`` içinde
``yer`` = ``analiz/<kart>[:<bölüm>]`` ilk görünüm, sonuna ``+`` konmuşu yalnız
"Ayrıntı" açılınca görünen satırdır. Sayı üretmez, yalnız okur.
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.tutarlilik import tara as T                          # noqa: E402

#: ad -> (tür, ekran, forma yazılan girdi ya da None, proje adı)
MOTORLAR = {
    'ornek_hib': ('hybrid', 'hibrit', None, 'Example Hybrid N2O-HTPB 3kN'),
    'ornek_kati': ('solid', 'kati', None, 'Example Solid KNDX BATES 75mm'),
    'ornek_sivi': ('liquid', 'sivi', None, 'Example Liquid LOX-RP1 25kN'),
    # son ikisi V310/H4 mühendis turunun girdileri (betik/motorlar.py)
    'hib5k': ('hybrid', 'hibrit', {
        'thrust': 5000, 'burn_time': 10, 'chamber_pressure': 30, 'of_ratio': 6.5,
        'oxidizer_temp': 293.15, 'mass_flux_chamber': 300,
        'grain_shape': 'circular_ring', 'grain_count': 6,
        'grain_center_port_ratio': 1.0, 'residual_web_thickness': 3,
        'airframe_mass': 25, 'payload_mass': 10}, None),
    'ch450k': ('liquid', 'sivi', {
        'fuel_type': 'methane', 'oxidizer_type': 'lox', 'thrust': 50000,
        'chamber_pressure': 60, 'mixture_ratio': 3.2,
        'engine_cycle': 'gas_generator', 'feed_pressure': 110,
        'injector_pressure_drop': 15, 'injector_elements': 200,
        'cooling_type': 'regenerative', 'chamber_material': 'cucrzr',
        'chamber_wall_thickness': 1.0, 'nozzle_type': 'bell_80',
        'coolant_inlet_temp': 115, 'nozzle_expansion_ratio': 12,
        'max_burn_duration': 60}, None)}
#: kart -> [(bölüm alanı, bölümler)] motor türüne göre; None = tek koşu
BOLUM = {
    'gecici': ('parca', {'hybrid': None, 'solid': None, 'liquid': None}),
    'gerilme3b': ('part', None), 'akis3b': ('part', None)}
KART = ('kararlilik', 'gecici', 'calkanti', 'turbopompa', 'isil', 'yapisal',
        'titresim', 'gerilme3b', 'tarama', 'belirsizlik', 'cfd', 'oda',
        'akis3b', 'yanma', 'jet3b')
#: kaba düzey: alan adı -> yazılacak değer (seçenek varsa)
KABA = {'resolution': 'coarse', 'level': 'coarse', 'mesh_level': 'coarse',
        'grid_level': 'coarse', 'duzey': 'coarse'}
KISALT = """o => { const s = (v, d) => { if (Array.isArray(v)) { if (v.length > 60)
  return { __dizi: v.length, bas: s(v[0], d + 1), orta: s(v[v.length >> 1], d + 1),
  son: s(v[v.length - 1], d + 1) }; return v.map(q => s(q, d + 1)); }
  if (v && typeof v === 'object') { if (d > 9 || ArrayBuffer.isView(v)) return '__';
  const r = {}; for (const [k, q] of Object.entries(v)) if (!['motor', 'sivi',
  'govde'].includes(k) || d) r[k] = s(q, d + 1); return r; }
  return typeof v === 'function' ? undefined : v; }; return s(o, 0); }"""


def _metin(s):
    """Panonun ilk görünümündeki bütün cümleler (sayısız olanlar da)."""
    return s.evaluate("(document.querySelector('.pano')||{}).innerText || ''")


def _hal(s, a):
    return s.evaluate("a => { const d = HRMAAnaliz.durum(a); return d ? "
                      "{hal: d.hal, neden: d.neden || '', v: d.v, not: d.not || ''} : null; }", a)


def _yaz(s, a, alan, deger):
    """Alanı kullanıcı gibi değiştirir (``input`` olayı)."""
    return s.evaluate("""([a, f, v]) => { const e = document.querySelector(
      '.an-al[data-f="' + f + '"] select, .an-al[data-f="' + f + '"] input');
      if (!e) return 'yok'; if (e.nodeName === 'SELECT' && ![...e.options].some(
      o => o.value === v)) return 'seçenek yok: ' + [...e.options].map(o => o.value);
      e.value = v; e.dispatchEvent(new Event('input', {bubbles: true})); return ''; }""",
                      [a, alan, str(deger)])


def _git(s, a):
    """Kartı açar; açılışta fırlayan JS hatası sayfa hatası olarak kaydedilir."""
    h = s.evaluate("a => { try { HRMAAnaliz.git(a); return ''; } catch (e) {"
                   " return String(e.stack || e).slice(0, 300); } }", a)
    if h:
        s.hatalar.append('%s açılışı: %s' % (a, h))
        s.wait_for_timeout(500)


def kart_kos(s, a, istek, sn, bolum=None, alanlar=None, kaba=True, tam=False):
    """Bir kartı koşar; dönen sözlük dosyaya yazılır."""
    t0 = time.time()
    _git(s, a)
    s.wait_for_function("a => { const d = HRMAAnaliz.durum(a); return !d || "
                        "d.hal !== 'sor'; }", arg=a, timeout=90000)
    s.wait_for_timeout(150)
    if bolum:
        _yaz(s, a, bolum[0], bolum[1])
        s.wait_for_timeout(200)
    o = {'kart': a, 'bolum': bolum[1] if bolum else '', 'alan': {}}
    h = _hal(s, a)
    if h and kaba:
        for f, v in KABA.items():
            if f in (h['v'] or {}):
                _yaz(s, a, f, v)
    for f, v in (alanlar or {}).items():
        r = _yaz(s, a, f, v)
        if r:
            o.setdefault('yazilamadi', {})[f] = r
    # geçici hesaplar: boş zorunlu alanlara programın kendi örnek değerleri
    if a == 'gecici':
        s.evaluate("() => { const b = [...document.querySelectorAll('.pano button')]"
                   ".find(q => /örnek|example/i.test(q.textContent)); if (b) b.click(); }")
        s.wait_for_timeout(200)
    o['once'] = _metin(s)
    h = _hal(s, a)
    del istek[:]
    if h and h['hal'] == 'bos':
        s.evaluate("a => { HRMAAnaliz.kos(a); }", a)
        try:
            s.wait_for_function("a => !['kosuyor', 'bos'].includes("
                                "HRMAAnaliz.durum(a).hal)", arg=a, timeout=sn * 1000)
        except Exception:                                      # noqa: BLE001
            o['kesildi'] = sn
            s.evaluate("() => { const b = document.querySelector('[data-dur]');"
                       " if (b) b.click(); }")
            s.wait_for_timeout(4000)
    s.wait_for_timeout(500)
    h = _hal(s, a) or {}
    yer = 'analiz/' + a + (':' + bolum[1] if bolum else '')
    kayit = []
    ilk = T._oku(s, '.sbol:not([hidden])')
    T._ekle(kayit, yer, ilk)
    o['metin'] = _metin(s)
    s.evaluate("document.querySelectorAll('.sbol details').forEach(d => { d.open = true; })")
    s.wait_for_timeout(400)
    var = {json.dumps(k, sort_keys=True) for k in ilk}
    T._ekle(kayit, yer + '+', [k for k in T._oku(s, '.sbol:not([hidden])')
                               if json.dumps(k, sort_keys=True) not in var])
    o['metin_acik'] = _metin(s)
    o.update(hal=h.get('hal'), neden=h.get('neden', ''), alan=h.get('v'),
             istek=list(istek), kayit=kayit, sn=round(time.time() - t0, 1),
             y=s.evaluate("a => { const d = HRMAAnaliz.durum(a); return d && d.y "
                          "? (%s)(d.y) : null; }" % KISALT, a))
    if tam:
        o['y_tam'] = s.evaluate("a => JSON.stringify(HRMAAnaliz.durum(a).y)", a)
    return o


def yerlestir_oku(s, a, y_tam, en_az=0):
    """Koşmuş kartın sonucunu ekrana koyar ve okur (çözücü yeniden koşmaz).

    Çizim birkaç kare sonra gelir (yüklü makinede daha geç): kartın ilk
    okunuşundaki satır sayısına (en_az) ulaşana dek, en çok 12 s beklenir."""
    _git(s, a)
    s.evaluate("([a, y]) => HRMAAnaliz.yanitKoy(a, JSON.parse(y))", [a, y_tam])
    for _ in range(30):
        s.wait_for_timeout(400)
        kayit = []
        T._ekle(kayit, 'analiz/' + a, T._oku(s, '.sbol:not([hidden])'))
        if len(kayit) >= en_az:
            break
    return kayit


def bolumler(s, a):
    """Kartın bölüm seçicisindeki seçenekler: [(değer, ekrandaki ad)]."""
    alan = BOLUM[a][0]
    _git(s, a)
    s.wait_for_function("a => { const d = HRMAAnaliz.durum(a); return !d || "
                        "d.hal !== 'sor'; }", arg=a, timeout=90000)
    s.wait_for_timeout(150)
    return s.evaluate("f => [...document.querySelectorAll('.an-al[data-f=\"' + f + "
                      "'\"] option')].map(o => [o.value, o.textContent])", alan)


def ac(b, taban, ad, dil, c, istek, sayfa=False, bozma=()):
    """Motoru açar (yanıt kayıtlıysa onunla), analiz ekranına geçer.

    ``bozma``: ``[(js yolu, eski, yeni)]``; kaynağa dokunmadan tarayıcıya giden
    JS'i değiştirir (``tara.tara`` ile aynı kural)."""
    tur, ekran, girdi, proje = MOTORLAR[ad]
    T.MOTOR[ad] = (ekran, proje, girdi) if girdi else (ekran, proje)
    bg = b.new_context(viewport={'width': 1440, 'height': 900})
    bg.on('request', lambda r: istek.append([r.url.replace(taban, ''), r.post_data])
          if r.method == 'POST' else None)
    f = c / (ad + '_yanit.json')
    if f.exists():
        g = f.read_text(encoding='utf-8')
        bg.route('**' + T.UC[tur], lambda r: r.fulfill(
            status=200, content_type='application/json', body=g))
    for js, eski, yeni in bozma:
        kaynak = (T.BURASI.parents[1] / 'hrma/static/ui/js' / js).read_text(encoding='utf-8')
        if eski not in kaynak:
            raise ValueError('mutasyon metni %s içinde yok: %s' % (js, eski))
        bg.route('**/static/ui/js/' + js + '*', T._js_ver(kaynak.replace(eski, yeni)))
    s = T.ac(bg, taban, ad, dil)
    if not f.exists():
        f.write_text(json.dumps(s.evaluate('window.currentResults'),
                                ensure_ascii=False), encoding='utf-8')
        (c / (ad + '_istek.json')).write_text(next(
            (g for u, g in reversed(istek) if u.endswith(T.UC[tur])), '') or '',
            encoding='utf-8')
    if sayfa:                                   # motorun kendi ekranları
        kayit = []
        for f_ in (T.calisma, T.cad, T.ates, T.sonuc):
            f_(s, kayit)
        (c / ('%s__sayfa.json' % ad)).write_text(json.dumps(
            {'motor': tur, 'dil': dil, 'yanit': s.evaluate('window.currentResults'),
             'kayit': kayit, 'hatalar': s.hatalar}, ensure_ascii=False), encoding='utf-8')
        print('%-10s motor ekranları %d satır' % (ad, len(kayit)), flush=True)
        return bg, s
    s.goto(taban + '/yeni/analiz')
    s.wait_for_function("document.documentElement.dataset.hazir === '1'")
    return bg, s


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--taban', required=True)
    p.add_argument('--cikti', required=True)
    p.add_argument('--motor', nargs='+', default=list(MOTORLAR))
    p.add_argument('--kart', nargs='+', default=list(KART))
    p.add_argument('--dil', default='tr')
    p.add_argument('--sn', type=int, default=600)
    p.add_argument('--sayfa', action='store_true',
                   help='kart koşmaz; motorun kendi ekranlarını okur')
    p.add_argument('--alan', nargs='*', default=[], help='alan=değer')
    a = p.parse_args()
    c = Path(a.cikti)
    c.mkdir(parents=True, exist_ok=True)
    # Tarayıcı yalnız koşuda gerekir; modül tarayıcısız ortamda da yüklenir.
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b = pw.chromium.launch(executable_path=T.CHROME, args=['--disable-3d-apis'])
        for ad in a.motor:
            istek = []
            t0 = time.time()
            bg, s = ac(b, a.taban, ad, a.dil, c, istek, a.sayfa)
            print('%-10s açıldı %.0f s %s' % (ad, time.time() - t0, s.hatalar), flush=True)
            for k in [] if a.sayfa else a.kart:
                k, _, bol = k.partition(':')
                if k in BOLUM:
                    alan = BOLUM[k][0]
                    l = [bol] if bol else [q for q, _ in bolumler(s, k)] or [None]
                    isler = [(alan, q) if q else None for q in l]
                else:
                    isler = [None]
                for i in isler:
                    try:
                        o = kart_kos(s, k, istek, a.sn, i,
                                     dict(q.split('=', 1) for q in a.alan))
                    except Exception as e:                      # noqa: BLE001
                        print('%-10s %s %s PATLADI %s' % (ad, k, i, str(e)[:300]), flush=True)
                        continue
                    (c / ('%s__%s%s%s.json' % (ad, k, '_' + i[1] if i else '',
                                               '' if a.dil == 'tr' else '_' + a.dil))
                     ).write_text(json.dumps(o, ensure_ascii=False), encoding='utf-8')
                    print('%-10s %-12s %-14s %-8s %6.1f s %4d satır %s %s' % (
                        ad, k, i[1] if i else '', o['hal'], o['sn'], len(o['kayit']),
                        'KESİLDİ' if 'kesildi' in o else '', o['neden'][:150]), flush=True)
            if s.hatalar:
                print('JS HATASI', ad, s.hatalar, flush=True)
            bg.close()
        b.close()


if __name__ == '__main__':
    main()
