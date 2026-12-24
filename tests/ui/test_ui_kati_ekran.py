"""Yeni katı sayfası: ekrandaki sayılar yanıtın sayılarıdır; ret, bayat hâl,
yanma cephesi, proje, güvenli metin, taşma ve punto."""
import json
import math
import re
from urllib.parse import quote

import pytest

ORNEK = '/yeni/kati?project=' + quote('Example Solid KNDX BATES 75mm')
HAZIR = "document.documentElement.dataset.hazir === '1'"
BITTI = "window.currentResults && !document.querySelector('#hesapla').disabled"
MODUL = "/static/ui/js/kati/"
BOLUMLER = ['genel', 'yanma', 'basarim', 'mc', 'yapi', 'isil', 'atesleyici',
            'kutle', 'imalat', 'maliyet', 'cea', 'uyari']
HAM = ('undefined', 'NaN', '[object', 'Infinity', 'ui.', 'solid.', 'warn.',
       'panel.', 'null')


def _ac(tarayici, yol=ORNEK, dil='tr', hesap=True, **ek):
    b, taban = tarayici
    s = b.new_page(**ek)
    s.hatalar = []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.add_init_script(f"localStorage.setItem('hrma_lang', '{dil}')")
    s.goto(taban + yol)
    s.wait_for_function(HAZIR)
    s.wait_for_load_state('networkidle')
    if hesap:
        _hesapla(s)
    return s


def _hesapla(s):
    s.evaluate('window.currentResults = null')
    s.click('#hesapla')
    s.wait_for_function(BITTI, timeout=60000)
    s.wait_for_function("document.querySelectorAll('#ekes svg path').length"
                        ' > 5', timeout=60000)


def _yaz(s, alan, deger):
    s.locator('#' + alan).click()
    s.keyboard.press('ControlOrMeta+a')
    s.keyboard.press('Backspace')
    s.keyboard.type(deger)
    s.keyboard.press('Tab')


@pytest.fixture(scope='module', autouse=True)
def plan_birimi():
    """``/api/ui/cad-plan`` yaması bağlanana kadar plan birimini tamamlar."""
    from tests.ui import test_ui_kayip_kati_sivi as k
    yield from k.plan_birimi.__wrapped__()


@pytest.fixture(scope='module')
def sayfa(tarayici):
    s = _ac(tarayici)
    yield s
    s.close()


def _tr(v, d):
    return f'{v:.{d}f}'.replace('.', ',')


def test_kunye_seridi_yanittan(sayfa):
    y = sayfa.evaluate('window.currentResults')
    k = sayfa.inner_text('#kunye')
    for metin in (
            _tr(y['average_thrust'], 0) + ' N', _tr(y['max_thrust'], 0),
            _tr(y['isp_sea_level'], 1) + ' s', _tr(y['isp_vacuum'], 1),
            _tr(y['total_impulse'], 0) + ' N·s', _tr(y['burn_time'], 2) + ' s',
            _tr(y['throat_sizing']['peak_chamber_pressure_bar'], 1) + ' bar',
            'Ø' + _tr(y['throat_diameter'], 2) + ' mm',
            _tr(y['propellant_mass'], 2) + ' kg'):
        assert metin in k, metin


def test_kendi_boyutlandirdigi_cidara_onay_isareti_konmaz(sayfa):
    ps = sayfa.evaluate('window.currentResults.safety_analysis'
                        '.pressure_safety')
    assert ps['vessel_status'] == 'NOT_EVALUATED'
    assert sayfa.locator('#kunye svg').count() == 0
    assert 'cidarı HRMA seçti' in sayfa.inner_text('#kunye')


def test_hesaptan_sonra_sonuc_guncel_ve_ciktilar_formda(sayfa):
    y = sayfa.evaluate('window.currentResults')
    assert sayfa.inner_text('#bayat') == ''
    assert sayfa.input_value('#throat_diameter') == \
        f"{y['throat_diameter']:.2f}"
    assert sayfa.input_value('#propellant_mass') == \
        f"{y['propellant_mass']:.3f}"


@pytest.mark.parametrize('dil', ['tr', 'en'])
def test_uyarilar_eski_sayfayla_ayni_kume(sayfa, tarayici, dil):
    y = sayfa.evaluate('window.currentResults')
    # koşmayan nozul denetimi de bir uyarıdır (eski sayfanın beyanı)
    y2 = dict(y, nozzle_material_analysis={
        'status': 'not_analyzed', 'reason': 'no record'})
    b, taban = tarayici
    yeni = _ac(tarayici, dil=dil, hesap=False)
    e = b.new_page()
    e.add_init_script(f"localStorage.setItem('hrma_lang', '{dil}')")
    e.goto(taban + '/solid')
    try:
        for yanit in (y, y2):
            e.evaluate("y => { window.currentResults = y;"
                       " document.getElementById('results').style.display ="
                       " 'block'; displaySolidWarnings(y); }", yanit)
            eski = e.evaluate(
                "[...document.querySelectorAll('#warningsPanelBody"
                " .warning-item')].map(w => w.lastElementChild.textContent)")
            m = yeni.evaluate(
                f"async y => (await import('{MODUL}veri.js'))"
                ".uyarilar(y).map(u => u.m)", yanit)
            assert eski and sorted(eski) == sorted(m)
    finally:
        e.close()
        yeni.close()


@pytest.mark.parametrize('gorunum', ['calisma', 'cad', 'ates', 'sonuc'])
def test_gorunumde_ham_deger_ya_da_anahtar_yok(sayfa, gorunum):
    sayfa.click(f'.gor a[href="#{gorunum}"]')
    sayfa.wait_for_timeout(300)
    bolumler = BOLUMLER if gorunum == 'sonuc' else [None]
    for b in bolumler:
        if b:
            sayfa.click(f'[data-bol={b}]')
            sayfa.wait_for_timeout(60)
        metin = sayfa.inner_text('#ekran')
        for ham in HAM:
            assert ham not in metin, (gorunum, b, ham)
    assert sayfa.hatalar == []
    sayfa.click('.gor a[href="#calisma"]')


def test_girdi_degisince_sonuc_bayat_geri_al_ile_guncel(sayfa):
    _yaz(sayfa, 'core_diameter', '30')
    sayfa.wait_for_selector('#bayat .bayatlik')
    assert 'Çekirdek çapı' in sayfa.inner_text('#bayat')
    sayfa.click('#bayat button')
    sayfa.wait_for_function("!document.querySelector('#bayat .bayatlik')")
    assert sayfa.input_value('#core_diameter') == '32'


def test_cozucunun_okumadigi_girdi_sonucu_bayatlatmaz(sayfa):
    sayfa.click('[data-gr=olcum]')
    _yaz(sayfa, 'sampling_freq', '2000')
    sayfa.wait_for_timeout(200)
    assert sayfa.inner_text('#bayat') == ''
    sayfa.click('[data-gr=tane]')


def test_ret_alani_adiyla_soyler_ve_eski_sonuc_kalir(sayfa):
    k = sayfa.inner_text('#kunye')
    _yaz(sayfa, 'core_diameter', '80')
    sayfa.click('#hesapla')
    sayfa.wait_for_selector('#ret:not([hidden])')
    assert 'Çekirdek çapı' in sayfa.inner_text('#ret')
    assert 'bayat' in sayfa.get_attribute('#ekran', 'class')
    assert sayfa.get_attribute('#core_diameter', 'aria-invalid') == 'true'
    assert sayfa.locator('.al:has(#core_diameter) small[data-ret]')\
        .count() == 1
    assert sayfa.inner_text('#kunye') == k
    sayfa.click('#bayat button')
    sayfa.wait_for_function("document.querySelector('#ret').hidden")
    assert sayfa.get_attribute('#core_diameter', 'aria-invalid') is None


def test_zaman_surgusu_yayimlanan_ornegi_gosterir(sayfa):
    y = sayfa.evaluate('window.currentResults')
    t = y['thrust_curve']
    sayfa.evaluate("() => { const z = document.querySelector('#zaman');"
                   " z.value = 500; z.dispatchEvent(new Event('input')); }")
    i = min(range(len(t['time'])),
            key=lambda j: abs(t['time'][j] - y['burn_time'] / 2))
    # kesit bir sonraki ekran karesinde çizilir; yüklü makinede kare gecikir
    sayfa.wait_for_function(
        "z => document.querySelector('#kan').innerText.includes(z)",
        arg=_tr(t['time'][i], 2) + ' s', timeout=10000)
    k = sayfa.inner_text('#kan')
    assert _tr(t['time'][i], 2) + ' s' in k
    assert _tr(t['pressure'][i], 1) + ' bar' in k
    assert _tr(t['thrust'][i], 0) + ' N' in k
    assert _tr(t['burn_area'][i] * 1e4, 1) + ' cm²' in k


OLC_TANE = """async () => {
  const { Tane } = await import('%stane.js');
  const { modelKur } = await import('%sveri.js');
  const y = window.currentResults, m = modelKur(y, {}, null);
  const t = new Tane(y, m.E), c = y.thrust_curve, n = c.time.length, S = 20;
  return { w: t.w && [t.w[0], t.w[t.w.length - 1]], g: y.grain_design,
           artan: t.w && t.w.every((v, i) => !i || v >= t.w[i - 1] - 1e-6),
           yol: t.cephe(t.w[t.w.length >> 1], 1, 0, 0).length,
           port: [.15, .3, .45, .6, .75].map(f =>
             c.port_area[Math.round(f * (n - 1))] * 1e6),
           an: [.15, .3, .45, .6, .75].map(f => {
             const i = Math.round(f * (n - 1));
             return [t.w[i], c.burn_area[i], t.cephe(t.w[i], S, 0, 0)]; }) };
}""" % (MODUL, MODUL)


def _iceride(p, q, ro):
    """p–q doğru parçasının ro yarıçaplı çember içindeki boyu."""
    dx, dy = q[0] - p[0], q[1] - p[1]
    a = dx * dx + dy * dy
    if a == 0:
        return 0.0
    b, c = p[0] * dx + p[1] * dy, p[0] ** 2 + p[1] ** 2 - ro * ro
    d = b * b - a * c
    if d <= 0:
        return 0.0
    t0, t1 = (-b - math.sqrt(d)) / a, (-b + math.sqrt(d)) / a
    return max(0.0, min(1.0, t1) - max(0.0, t0)) * math.sqrt(a)


def _cevre(yol, ro, olcek=20):
    """Çizilen SVG yolunun tane içinde kalan boyu [mm]; kasa duvarındaki
    parça yanma yüzeyi değildir."""
    toplam, bas, son = 0.0, None, None
    for komut, sayilar in re.findall(r'([MLZ])([^MLZ]*)', yol):
        v = [float(x) / olcek for x in re.findall(r'-?[\d.]+', sayilar)]
        noktalar = list(zip(v[::2], v[1::2])) or [bas]
        if komut == 'M':
            bas = son = noktalar.pop(0)
        for q in noktalar:
            toplam += _iceride(son, q, ro)
            son = q
    return toplam


@pytest.mark.parametrize('tip', ['bates', 'star', 'finocyl', 'slotted',
                                 'wagon_wheel', 'end_burner'])
def test_yanma_cephesi_yayimlanan_webde_biter(tarayici, tip):
    s = _ac(tarayici, hesap=False)
    try:
        s.select_option('#grain_type', tip)
        s.evaluate("() => ['fin_width', 'fin_length', 'slot_width',"
                   " 'slot_depth'].forEach(k => {"
                   " document.getElementById(k).value = ''; })")
        _hesapla(s)
        o = s.evaluate(OLC_TANE)
        assert abs(o['w'][0]) < 0.15 and o['artan']
        g = o['g']
        assert abs(o['w'][1] - g['web_burnout_mm']) < 0.5, o['w']
        # w yayımlanan port alanından çözülür; bağımsız sınama: çizilen
        # cephenin çevresi × boy, yayımlanan yanma alanını verir
        if tip not in ('bates', 'end_burner'):
            ro, boy = g['outer_diameter_mm'] / 2, g['grain_length_mm']
            pay = 1.0
            if tip == 'finocyl':
                pay = g['finned_length_fraction']
            for w_i, (w, alan, yol) in enumerate(o['an']):
                yuzey = pay * _cevre(yol, ro) * boy
                if pay < 1:      # kanatsız bölüm yuvarlak delik gibi yanar
                    yuzey += (1 - pay) * 2 * math.pi * boy * (
                        g['inner_diameter_mm'] / 2 + w)
                # %2; barut ince uçlara indiğinde (kesitin %1'inden az)
                # ızgara her ucun köşesini bir hücre (h) kısaltır
                h = 2 * 1.12 * ro / 259
                uc = {'star': g.get('star_points'), 'slotted':
                      g.get('slot_count')}.get(tip) or 0
                kalan = 1 - o['port'][w_i] / (math.pi * ro * ro)
                tol = max(0.02 * alan * 1e6,
                          uc * h * boy if kalan < 0.01 else 0)
                assert abs(yuzey - alan * 1e6) <= tol, (tip, w, kalan)
        assert o['yol'] > 20 or tip == 'end_burner'
        assert s.inner_text('#kannot') == '' or tip in ('finocyl', 'slotted')
        assert s.locator('.tkes svg').count() == 1
        assert s.hatalar == []
    finally:
        s.close()


def test_ilerleme_yayimlanmadiysa_cephe_cizilmez(sayfa):
    n = sayfa.evaluate("""async () => {
      const { Tane } = await import('%stane.js');
      const { modelKur } = await import('%sveri.js');
      const { taneKesiti, cepheYok } = await import('%skesit.js');
      const y = structuredClone(window.currentResults);
      delete y.thrust_curve.port_area;
      const m = modelKur(y, {}, null), t = new Tane(y, m.E);
      const s = taneKesiti(m, t, null, { alan: 'T' });
      delete y.grain_design.inner_diameter_mm;
      const u = new Tane(y, m.E);
      return [t.w, s.includes('class="cep"'), s.includes('class="es"'),
              cepheYok(t), u.k]; }""" % (MODUL, MODUL, MODUL))
    assert n[0] is None and not n[1] and not n[2] and n[3] and n[4] is None


def test_yanit_metni_html_olarak_yorumlanmaz(tarayici):
    s = _ac(tarayici, hesap=False)
    zarar = '<img src=x onerror="window.__zarar=1">'

    def bulastir(o):
        if isinstance(o, dict):
            return {k: bulastir(v) for k, v in o.items()}
        if isinstance(o, list):
            return [bulastir(v) for v in o]
        return o + zarar if isinstance(o, str) and ' ' in o else o

    def yanit(r):
        c = r.fetch()
        r.fulfill(status=c.status, content_type='application/json',
                  body=json.dumps(bulastir(c.json())))
    s.route('**/calculate_solid', yanit)
    s.route('**/api/ui/cad-plan', yanit)
    try:
        s.click('#hesapla')
        s.wait_for_function(BITTI, timeout=60000)
        s.wait_for_timeout(1500)
        for g in ('calisma', 'cad', 'ates', 'sonuc'):
            s.click(f'.gor a[href="#{g}"]')
            s.wait_for_timeout(150)
        for b in BOLUMLER:
            if s.locator(f'[data-bol={b}]').count():
                s.click(f'[data-bol={b}]')
        assert s.locator('#ekran img').count() == 0
        assert s.evaluate('window.__zarar') is None
    finally:
        s.close()


OLC = """() => {
  let enk = 99, kim = '';
  document.querySelectorAll('body *').forEach(e => {
    const r = e.getBoundingClientRect();
    if (!r.width || !r.height) return;
    if (![...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()))
      return;
    let p = parseFloat(getComputedStyle(e).fontSize);
    const sv = e.closest('svg'), v = sv && sv.viewBox && sv.viewBox.baseVal;
    if (v && v.width) p *= sv.getBoundingClientRect().width / v.width;
    if (p < enk) { enk = p; kim = e.textContent.trim().slice(0, 40); }
  });
  return [document.documentElement.scrollWidth - innerWidth, enk, kim]; }"""


@pytest.mark.parametrize('en', [1440, 1280, 720])
def test_tasma_ve_kucuk_yazi_yok(tarayici, en):
    s = _ac(tarayici, viewport={'width': en, 'height': 900})
    try:
        s.evaluate("document.querySelectorAll('.gr .ic')"
                   ".forEach(e => { e.hidden = false; })")
        for g in ('calisma', 'cad', 'ates', 'sonuc'):
            s.click(f'.gor a[href="#{g}"]')
            s.wait_for_timeout(200)
            for b in (BOLUMLER if g == 'sonuc' else [None]):
                if b:
                    s.click(f'[data-bol={b}]')
                    s.wait_for_timeout(50)
                tasma, punto, kim = s.evaluate(OLC)
                assert tasma <= 0, (en, g, b, tasma)
                assert punto >= 11.99, (en, g, b, punto, kim)
    finally:
        s.close()


def test_proje_kaydet_ac_degerleri_ve_bilinmeyen_alanlari_korur(tarayici):
    b, taban = tarayici
    ad = 'kati gidis donus'
    api = b.new_page()
    api.goto(taban + '/yeni')
    yukle = ("async a => (await (await fetch('/api/projects/load/' +"
             ' encodeURIComponent(a))).json()).project')
    asil = api.evaluate(yukle, 'Example Solid KNDX BATES 75mm')
    s = _ac(tarayici, hesap=False)
    try:
        _yaz(s, 'core_diameter', '30')
        s.click('#inhibit_front')
        _hesapla(s)
        s.click('.menu summary')
        s.click('[data-is=farkli]')
        s.fill('#projeAdi', ad)
        s.keyboard.press('Enter')
        s.wait_for_function("location.search.includes('gidis')")
    finally:
        s.close()
    kayit = api.evaluate(yukle, ad)
    f, g = kayit['inputs']['fields'], asil['inputs']['fields']
    assert f['core_diameter'] == 30 and f['inhibit_front'] is True
    assert set(g) <= set(f)
    assert kayit['motor_type'] == 'solid'
    assert kayit['results_summary']['isp_basis'] == 'sea_level'
    t = _ac(tarayici, '/yeni/kati?project=' + quote(ad), hesap=False)
    try:
        assert t.input_value('#core_diameter') == '30'
        assert t.is_checked('#inhibit_front')
        # aynı dosya eski sayfada da açılır
        e = b.new_page()
        e.goto(taban + '/solid?project=' + quote(ad))
        e.wait_for_load_state('networkidle')
        e.wait_for_timeout(1200)
        assert e.input_value('#core_diameter') == '30'
        e.close()
    finally:
        t.close()
        api.close()


def test_monte_carlo_ekrandaki_motorla_kosar(tarayici):
    s = _ac(tarayici)
    try:
        istek = []
        s.on('request', lambda r: istek.append(r.post_data_json)
             if r.url.endswith('/api/solid-monte-carlo') else None)
        s.click('.gor a[href="#sonuc"]')
        s.click('[data-bol=mc]')
        s.fill('#mc_n_samples', '30')
        s.click('[data-kos]')
        s.wait_for_selector('.mcg svg', timeout=90000)
        assert istek[0]['n_samples'] == 30
        assert istek[0]['core_diameter'] == 32
        assert '30 motorun' in s.inner_text('#b-mc h2')
        assert s.locator('.mcg svg').count() == 2
        # form değişirse eski motorun dağılımı koşulmaz, nedeni yazılır
        s.click('.gor a[href="#calisma"]')
        _yaz(s, 'core_diameter', '30')
        s.click('.gor a[href="#sonuc"]')
        s.click('[data-kos]')
        s.wait_for_selector('.mcn:not([hidden])')
        assert 'Çekirdek çapı' in s.inner_text('#b-mc .mcn')
        assert len(istek) == 1
    finally:
        s.close()


def test_imalat_bileseni_blok_yoksa_kurulmaz_kismi_fiyati_toplam_saymaz(sayfa):
    """Bağlantı sözleşmesindeki parça satırları ve fiyatı eksik kalemler."""
    o = sayfa.evaluate("""async () => {
      const i = await import('%simalat.js'), k = document.createElement('div');
      const y = { cost_analysis: {
        material_costs_usd: { nozzle: 171.2, total_materials: null,
          priced_subtotal_usd: 171.2, unpriced_items: ['H15'] },
        manufacturing_costs_usd: { machining: null, total_manufacturing: null,
          priced_subtotals_usd: { machining: 90, curing: 0 },
          priced_subtotal_usd: 90 },
        cost_per_flight: { recurring_cost_usd: null,
          priced_subtotal_usd: 261.2, band_usd: { low: 200, high: 400 } },
        parts: [{ id: 'H01', name: '<b>tup</b>', material_usd: 12,
          total_usd: null, priced_subtotal_usd: 12 }] },
        manufacturing_analysis: { totals: { priced_hours: 4.2 }, parts: [
          { id: 'H01', name: 'case_tube', material: 'ss_304', mass_kg: 2,
            stock: { designation: 'bar 40 mm' }, hours: null,
            operations: [{ process: 'turn_rough' }] }] } };
      i.maliyetKur(k, y); i.imalatKur(k, y);
      return [i.imalatVar({}), i.maliyetVar({ cost_analysis: null }),
              k.innerText || k.textContent, k.querySelector('b b, td b')]; }"""
                       % MODUL)
    assert o[0] is False and o[1] is False and o[3] is None
    for metin in ('261', 'Toplam verilmedi', '200–400', 'en az 12',
                  'bar 40 mm', 'kaba torna', 'H15', '<b>tup</b>'):
        assert metin in o[2], metin
    # fiyatı olmayan kalem sıfır sayılmaz
    assert not re.search(r'(?<![\d,])0 USD', o[2])
    assert 'İmalat90 USD' in o[2] and 'Malzeme171 USD' in o[2]


def test_geri_al_irtifa_kilidinin_sakladigi_basinci_da_dondurur(tarayici):
    """Kilitli anlık + kilit açılıp başka basınç yazılması: geri dönünce
    kutu yine kilitli, irtifa silinince yazılan ilk basınç yerinde."""
    s = _ac(tarayici, hesap=False)
    try:
        s.evaluate("document.querySelectorAll('.gr .ic')"
                   ".forEach(e => { e.hidden = false; })")
        _yaz(s, 'atm_pressure', '90')
        _yaz(s, 'test_altitude', '3000')
        _hesapla(s)
        _yaz(s, 'test_altitude', '0')
        assert s.input_value('#atm_pressure') == '90'
        _yaz(s, 'atm_pressure', '70')
        s.click('#bayat button')
        s.wait_for_function("!document.querySelector('#bayat .bayatlik')")
        assert s.is_disabled('#atm_pressure')
        assert s.input_value('#test_altitude') == '3000'
        _yaz(s, 'test_altitude', '0')
        assert s.input_value('#atm_pressure') == '90'
    finally:
        s.close()
