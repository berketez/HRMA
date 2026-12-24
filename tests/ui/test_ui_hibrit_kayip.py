"""KAYIP YOK, hibrit: eski ``/hybrid`` sayfasında olup yeni ekranda yeri
olmayan ya da eksik kalan kalemler. Beklenen değer sabit yazılmaz: eski
sayfanın kendi işlevinden/isteğinden ya da gerçek uçtan okunur. Liste:
``docs/scofield/raw/OH/V310/kayip-hibrit/KAYIP_YOK.md``.
"""
import csv
import io
import json
import re
from pathlib import Path
from urllib.parse import quote

import pytest

KOK = Path(__file__).resolve().parents[2]
SORGU = '?project=' + quote('Example Hybrid N2O-HTPB 3kN')
BITTI = "!document.querySelector('#hesapla').disabled"
#: şekil -> (tür, hybrid_grain_sizing parametreleri)
SEKILLER = {
    'single_circular': {},
    'circular_ring': dict(count=6, center_port_ratio=1.0),
    'wagon_wheel': dict(count=6, fillet_radius_m=3e-3, center_port_ratio=1.0),
    'star': dict(points=6, valley_ratio=0.5, fillet_ratio=0.06),
    'double_d': dict(fillet_radius_m=3e-3),
    'helical': dict(starts=1, helix_radius_ratio=0.3, pitch_ratio=3.0),
}


def _sayfa(tarayici, yol, dil='tr', w=1440):
    b, taban = tarayici
    s = b.new_page(viewport={'width': w, 'height': 900}, accept_downloads=True)
    s.hatalar = []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.on('console', lambda m: m.type == 'error' and 'HRMA ui' in m.text
         and s.hatalar.append(m.text))
    s.add_init_script("localStorage.setItem('hrma_lang', '%s')" % dil)
    s.goto(taban + yol + SORGU)
    if yol.startswith('/yeni'):
        s.wait_for_function("document.documentElement.dataset.hazir === '1'")
    s.wait_for_load_state('networkidle')
    return s


def _hesapla(s, yanit=None):
    if yanit is not None:
        s.unroute('**/calculate')
        s.route('**/calculate', lambda r: r.fulfill(
            status=200, content_type='application/json',
            body=json.dumps(yanit)))
    s.evaluate("location.hash = 'calisma'")
    s.wait_for_timeout(150)
    s.click('#hesapla')
    s.wait_for_function('window.currentResults && ' + BITTI, timeout=90000)
    s.wait_for_timeout(250)


@pytest.fixture(scope='module')
def yeni(tarayici):
    s = _sayfa(tarayici, '/yeni/hibrit')
    _hesapla(s)
    s.wait_for_selector('#parca button', timeout=30000)
    yield s
    s.close()


@pytest.fixture(scope='module')
def yanit(yeni):
    return yeni.evaluate('window.currentResults')


@pytest.fixture(scope='module')
def eski(tarayici, yanit):
    """Eski sayfa, yeni ekranla AYNI yanıtla: sayı farkı yalnız gösterimden."""
    s = _sayfa(tarayici, '/hybrid')
    s.route('**/calculate', lambda r: r.fulfill(
        status=200, content_type='application/json', body=json.dumps(yanit)))
    s.evaluate('void calculate()')
    s.wait_for_function('window.currentResults && window.currentResults.motor',
                        timeout=60000)
    s.wait_for_timeout(1500)
    yield s
    s.close()


@pytest.fixture(scope='module')
def tipli(tarayici, yeni):
    """Örneğin gövdesi, başka enjektör tipiyle gerçek ``/calculate``'ten."""
    g = yeni.evaluate("import('/static/ui/js/hibrit/form.js')"
                      '.then(F => F.govde())')

    def al(tip):
        return yeni.evaluate(
            """g => fetch('/calculate', {method: 'POST', headers:
              {'Content-Type': 'application/json'}, body: JSON.stringify(g)})
              .then(r => r.json())""", dict(g, injector_type=tip))
    return al


def _bol(s, k):
    s.evaluate("location.hash = 'sonuc'")
    s.wait_for_timeout(150)
    s.click(f'.kenar [data-bol="{k}"]')
    s.wait_for_timeout(250)


def _duz(m):
    return re.sub(r'\s+', ' ', m).strip()


def _istek(s, uc, eylem, bekle=20000):
    """Eylemin gönderdiği ilk istek gövdesi; istek kesilir, hesap koşmaz."""
    y = []
    s.route(uc, lambda r: (y.append(r.request.post_data), r.abort()))
    eylem()
    for _ in range(bekle // 100):
        if y:
            break
        s.wait_for_timeout(100)
    s.wait_for_timeout(100)
    s.unroute(uc)
    assert y, f'{uc} çağrılmadı'
    return y[0]


# ---------------------------------------------------------------- CAD planı ucu
def test_cad_plani_ucu_hibritte_calisir(yanit):
    from hrma.app import app
    r = app.test_client().post('/api/ui/cad-plan', json={
        'motor_type': 'hybrid', 'results': yanit['motor']})
    assert r.status_code == 200 and r.get_json()['unit'] == 'mm'


# ---------------------------------------------------------------- L2, L9 rapor
def _eski_satirlar(eski, secici):
    return [[_duz(h) for h in r] for r in eski.evaluate(
        """q => [...document.querySelectorAll(q)].map(r =>
             [...r.cells].map(h => h.textContent))""", secici)]


def _ayni_sayi(eski, yeni):
    """Yeni ekran ölçüleri ortak basamakla yazar (V310/A36, bicim.js); aynı
    birimde iki yazım, ancak ikisinin yuvarlaması kadar ayrılabilir."""
    p, q = (re.findall(r'\d+(?:,\d+)?', t) for t in (eski, yeni))
    kalan = [re.sub(r'\d+(?:,\d+)?|\s', lambda m: '#' if m.group(0).strip()
                    else '', t) for t in (eski, yeni)]
    d = lambda t: .5 * 10 ** -len(t.partition(',')[2])       # noqa: E731
    f = lambda t: float(t.replace(',', '.'))                 # noqa: E731
    return bool(p) and len(p) == len(q) and kalan[0] == kalan[1] and all(
        abs(f(u) - f(v)) <= d(u) + d(v) + 1e-9 for u, v in zip(p, q))


def test_motor_tasarimi_tablosunun_butun_satirlari(eski, yeni):
    b = [[a, v if u in ('', '-') else f'{v} {u}'] for a, v, u in
         _eski_satirlar(eski, '#motor_table tbody tr')]
    assert len(b) == 12
    _bol(yeni, 'rapor')
    y = yeni.evaluate("""[...document.querySelectorAll('[data-motor-tablosu]'
      + ' dl > div')].map(r => [r.children[0].textContent,
      r.children[1].textContent])""")
    y = [[_duz(a), _duz(v)] for a, v in y]
    assert [a for a, v in y] == [a for a, v in b]
    assert not [(e, n) for e, n in zip(b, y)
                if e[1] != n[1] and not _ayni_sayi(e[1], n[1])]


def test_tasarim_raporu_eski_raporun_satirlari(eski, yeni):
    b = [r[:2] for r in _eski_satirlar(
        eski, '#designReport .report-section tr') if len(r) >= 2]
    assert len(b) > 15
    # eski rapor enjektör tipini ham koduyla basar; yeni ekranda form
    # seçeneğinin adıdır
    ad = {k.lower(): v for k, v in yeni.evaluate(
        "[...document.getElementById('injector_type').options].map(o =>"
        ' [o.value, o.textContent.trim()])')}
    b = [[a, ad.get(v.lower(), v)] for a, v in b]
    _bol(yeni, 'rapor')
    y = {(_duz(a), _duz(v)) for a, v in yeni.evaluate(
        """[...document.querySelectorAll('.rapb:not([data-motor-tablosu]) dl >'
          + ' div')].map(r => [r.children[0].textContent,
          r.children[1].textContent])""")}
    # V310/A36: ortak basamakla (bicim.js) yazılan ölçü satırları ve koşulu
    # söyleyen üç ad (sabit debiyle, boğaz yayı hariç) eski metinden ayrılır;
    # değerleri tests/test_v310_tutarlilik.py yanıtla kıyaslar
    ad3 = {'Yanan yakıt kütlesi': 'Yanan yakıt kütlesi, sabit oksitleyici '
                                  'debisiyle',
           'Son Port Çapı': 'Son port çapı, sabit oksitleyici debisiyle',
           'Iraksak Bölüm Uzunluğu': 'Iraksak koni boyu, boğaz yayı hariç'}
    eksik = [r for r in b if tuple(r) not in y and not any(
        ad3.get(r[0], r[0]) == c and _ayni_sayi(r[1], v) for c, v in y)]
    assert not eksik, eksik


# ---------------------------------------------------------------- L3, L4 form
def test_en_iyi_of_egrisi_ucun_noktalari(yeni):
    yeni.evaluate("location.hash = 'calisma'")
    yeni.evaluate("(e => e.nextElementSibling.hidden && e.click())"
                  "(document.querySelector('[data-gr=itici]'))")
    with yeni.expect_response('**/api/find-optimum-of', timeout=60000) as r:
        yeni.click('[onclick^=findOptimumOF]')
    c = r.value.json()['performance_curve']
    yeni.wait_for_selector('#ofEgri svg')
    yeni.wait_for_timeout(200)
    n = yeni.evaluate("""Math.max(...[...document.querySelectorAll(
      '#ofEgri svg path')].map(p => (p.getAttribute('d')
      .match(/[ML]/g) || []).length))""")
    assert len(c['of_ratios']) > 5 and n == len(c['of_ratios'])
    of, isp = max(zip(c['of_ratios'], c['isp_values']), key=lambda a: a[1])
    # sürgü en iyi noktaya götürülünce okunan değer ucun değeridir
    x = yeni.evaluate("""([i, n]) => { const p = [...document.querySelectorAll(
      '#ofEgri svg path')].find(q => (q.getAttribute('d').match(/[ML]/g)
      || []).length === n), k = p.getAttribute('d').match(/-?[\\d.]+/g)
      .map(Number), m = p.getScreenCTM(); return [k[2 * i] * m.a + m.e,
      k[2 * i + 1] * m.d + m.f]; }""", [c['of_ratios'].index(of), n])
    yeni.mouse.move(*x)
    yeni.wait_for_timeout(120)
    assert f'{isp:.1f}'.replace('.', ',') in yeni.inner_text('#ofEgri .oku')
    yeni.click('#bayat button')
    yeni.wait_for_timeout(200)


def test_irtifa_onizlemesi_eski_sayfanin_dizisi(tarayici):
    d = {'alt_start': '1200', 'alt_end': '9000', 'alt_points': '7'}
    e = _sayfa(tarayici, '/hybrid')
    y = _sayfa(tarayici, '/yeni/hibrit')
    try:
        for s in (e, y):
            s.evaluate("""d => Object.entries(d).forEach(([k, v]) => {
              const q = document.getElementById(k); q.value = v;
              q.dispatchEvent(new Event('input', {bubbles: true})); })""", d)
        a = e.evaluate("""(() => { previewAltProfile(); const g = document
          .getElementById('altitude_preview'); return [[...g.data[0].x],
          [...g.data[0].y]]; })()""")
        b = y.evaluate("import('/static/ui/js/hibrit/form.js')"
                       '.then(F => F.profilNoktalari())')
        assert len(b['x']) == 7
        assert sorted(map(tuple, (b['x'], b['y']))) == sorted(map(tuple, a))
    finally:
        e.close()
        y.close()


# ---------------------------------------------------------------- L5 enjektör
@pytest.mark.parametrize('tip, alanlar', [
    ('swirl', [('swirl_chamber_diameter', 2), ('exit_orifice_diameter', 2),
               ('film_thickness_mm', 2), ('spray_half_angle_deg', 0)]),
    ('impingement', [('hole_diameter', 2), ('impingement_angle_deg', 0),
                     ('impingement_distance', 1)]),
])
def test_girdap_ve_carpisan_jet_olculeri_yanittan(tarayici, tipli, tip,
                                                  alanlar):
    y = tipli(tip)
    i = y['injector']
    s = _sayfa(tarayici, '/yeni/hibrit')
    try:
        _hesapla(s, y)
        _bol(s, 'enjektor')
        m = ' '.join(s.evaluate("[...document.querySelectorAll('.sbol svg text"
                                "')].map(t => t.textContent)"))
        for k, d in alanlar:
            assert f'{i[k]:.{d}f}'.replace('.', ',') in m, (k, i[k], m)
        yazi = {'swirl': 'girdap odası', 'impingement': 'Çarpışma uzaklığı'}
        assert yazi[tip] in m
        # ölçü yanıtta yoksa bu çizim yok (yerini CAD planının delik düzeni
        # alabilir; o da planın kendi delikleridir)
        eksik = json.loads(json.dumps(y))
        eksik['injector'].pop(alanlar[1][0])
        _hesapla(s, eksik)
        _bol(s, 'enjektor')
        m = ' '.join(s.evaluate("[...document.querySelectorAll('.sbol svg text"
                                "')].map(t => t.textContent)"))
        assert yazi[tip] not in m
        assert 'undefined' not in m and 'NaN' not in m
        assert not s.hatalar
    finally:
        s.close()


# ---------------------------------------------------------------- L6 enjektör
@pytest.mark.parametrize('tip', ['showerhead', 'pintle', 'like_impinging',
                                 'swirl', 'coaxial'])
def test_enjektor_hesabi_istegi_eski_panelinki(eski, yeni, tip):
    uc = '**/api/injector-design'

    def e():
        eski.evaluate("""t => { const q = document.getElementById('inj_type');
          q.value = t; q.dispatchEvent(new Event('change', {bubbles: true}));
          document.getElementById('inj_run').click(); }""", tip)

    def y():
        yeni.select_option('#ei_type', tip)
        yeni.evaluate("document.querySelector('.eform').requestSubmit()")
    if not yeni.query_selector('#ei_type'):
        _bol(yeni, 'enjHesap')
        yeni.wait_for_selector('.esonuc > *', timeout=60000)
    assert _istek(yeni, uc, y) == _istek(eski, uc, e)


# ---------------------------------------------------------------- L7 zamanlı
@pytest.mark.parametrize('besleme', ['regulated', 'blowdown'])
def test_zaman_cozumlu_istek_eski_panelinki(eski, yeni, besleme):
    uc = '**/api/transient-analysis'
    if not yeni.query_selector('#tp_feed_mode'):
        _bol(yeni, 'gecici')
        yeni.wait_for_selector('#tp_feed_mode')
    js = """b => { const q = document.getElementById('tp_feed_mode');
      q.value = b; q.dispatchEvent(new Event('change', {bubbles: true})); }"""

    def e():
        eski.evaluate(js, besleme)
        eski.evaluate("document.getElementById('tp_run').click()")

    def y():
        yeni.evaluate(js, besleme)
        yeni.evaluate("document.querySelector('.eform').requestSubmit()")
    a, b = _istek(yeni, uc, y), _istek(eski, uc, e)
    assert json.loads(a)['feed_mode'] == besleme
    assert a == b


def test_zaman_cozumlu_kosu_yanittan_ve_excel_iner(yeni):
    openpyxl = pytest.importorskip('openpyxl')
    _bol(yeni, 'gecici')
    yeni.wait_for_selector('#tp_feed_mode')
    with yeni.expect_response('**/api/transient-analysis', timeout=90000) as r:
        yeni.evaluate("document.querySelector('.eform').requestSubmit()")
    t = r.value.json()['transient']
    yeni.wait_for_selector('.esonuc svg')
    h = yeni.inner_text('.pbas h2')
    assert f"{t['burn_duration']:.2f}".replace('.', ',') in h and ':' in h
    with yeni.expect_download() as i:
        yeni.click('#tp_excel')
    k = openpyxl.load_workbook(
        io.BytesIO(Path(i.value.path()).read_bytes())).active
    assert k.max_row - 1 == len(t['time'])


# ---------------------------------------------------------------- L8 gerileme
def test_gerileme_istegi_tablosu_ve_dosyalari(eski, yeni):
    openpyxl = pytest.importorskip('openpyxl')
    uc = '**/api/regression-analysis'
    # Zaman çözümlü koşu sonucunu iki sayfada da motora yazar (eski davranış);
    # istek motorun tamamını taşıdığı için iki sayfa aynı durumdan başlar.
    for q in (yeni, eski):
        q.evaluate('delete window.currentResults.motor.transient')
    a = _istek(yeni, uc, lambda: _bol(yeni, 'regresyon'))
    b = _istek(eski, uc,
               lambda: eski.evaluate('void performRegressionAnalysis()'))
    assert a == b
    yeni.wait_for_function("!document.querySelector('.bgov .eson .dug')"
                           '.disabled')
    with yeni.expect_response(uc, timeout=60000) as r:
        yeni.click('.bgov .eson .dug')
    n = len(r.value.json()['regression_data']['time'])
    yeni.wait_for_selector('.uzunt tbody tr')
    assert yeni.locator('.uzunt tbody tr').count() == n > 10
    with yeni.expect_download() as i:
        yeni.click('#exportRegressionCsvBtn')
    metin = Path(i.value.path()).read_text(encoding='utf-8-sig')
    ayrac = ';' if metin.count(';') > n else ','
    dolu = [r for r in csv.reader(io.StringIO(metin), delimiter=ayrac)
            if len(r) > 1 and re.match(r'^-?\d', r[0])]
    assert len(dolu) == n
    with yeni.expect_download() as i:
        yeni.click('#exportRegressionBtn')
    k = openpyxl.load_workbook(
        io.BytesIO(Path(i.value.path()).read_bytes()))
    assert any(sum(isinstance(r[0], (int, float)) for r in y.iter_rows(
        values_only=True)) == n for y in k)


# ---------------------------------------------------------------- L11 menü
def test_proje_menusunden_cadden_al(yeni, tmp_path):
    yeni.evaluate("location.hash = 'calisma'")
    yeni.click('details.menu > summary')
    with yeni.expect_file_chooser() as d:
        yeni.click('[data-is=cadal]')
    f = tmp_path / 'bos.step'
    f.write_text('STEP degil', encoding='ascii')
    d.value.set_files(str(f))
    yeni.wait_for_selector('dialog.akcad[open]')
    yeni.keyboard.press('Escape')
    yeni.wait_for_selector('dialog.akcad', state='detached')


# ---------------------------------------------------------------- L12 matris
def test_bilesen_analizleri_eski_matrisin_satirlari(eski, yeni):
    b = eski.evaluate("AnalysisCenter._matrix.map(x => x.componentId + '.' + "
                      'x.analysisId)')
    _bol(yeni, 'matris')
    yeni.wait_for_selector('[data-satir]')
    y = yeni.evaluate("[...document.querySelectorAll('[data-satir]')].map(r =>"
                      " [r.dataset.satir, r.cells[2].textContent.trim()])")
    assert sorted(a for a, _ in y) == sorted(b) and len(b) == 7
    assert all(v for _, v in y)
    bag = yeni.evaluate("[...document.querySelectorAll('[data-satir] a')]"
                        '.map(a => a.href)')
    assert len(bag) == 3
    for a in bag:
        assert yeni.request.get(a).status == 200


# ---------------------------------------------------------------- L13 güverte
def test_elle_hesaplar_eski_guvertenin_panelleri(eski, yeni):
    b = set(eski.evaluate("[...document.querySelectorAll('#analysisDock "
                          "[id^=ad_sec_]')].map(e => e.id.slice(7))"))
    _bol(yeni, 'guverte')
    yeni.wait_for_selector('.guvl button', timeout=30000)
    y = set(yeni.evaluate("[...document.querySelectorAll('.guvl button')]"
                          '.map(e => e.dataset.guv)'))
    # belirsizlik ve CFD Analizler ekranındadır
    assert b - y <= {'uncertainty', 'uq', 'cfd', 'fea'}, b - y
    yeni.click('.guvl [data-guv=joint]')
    with yeni.expect_response(lambda r: '/api/' in r.url
                              and r.request.method == 'POST',
                              timeout=60000) as r:
        yeni.evaluate("[...document.querySelectorAll('#ad_sec_joint .btn')]"
                      ".find(d => /^ad_run_/.test(d.id)).click()")
    assert r.value.status == 200
    _bol(yeni, 'of')                 # bölüm değişince düğümler depoya döner
    assert yeni.evaluate("!!document.querySelector('#guvDepo #analysisDock')")


# ---------------------------------------------------------------- L14, L15
@pytest.fixture(scope='module')
def bloklar(yanit):
    from hrma.analysis import hybrid_grain_sizing as g
    req, law = g.requirement_from_motor(yanit, residual_web_m=0.0)
    gaz = g.PortGas(viscosity_pa_s=8e-5, density_kg_m3=3.0)
    return {s: g.size_grain(s, p, req, law, gas=gaz).block
            for s, p in SEKILLER.items()}


ALAN_OLC = """b => import('/static/ui/js/hibrit/tanegeo.js').then(m =>
  new Promise((ok, no) => {
    const l = m.cekirdekler(b), R = b.outer_diameter_mm / 2, N = 1400,
      s = `<svg xmlns="http://www.w3.org/2000/svg" width="${N}" height="${N}"
        viewBox="${-R} ${-R} ${2 * R} ${2 * R}"><g fill="#fff" stroke="#fff"
        >${m.portSvg(l, {}, '').replace(/<circle /g,
          '<circle stroke="none" ')}</g></svg>`, g = new Image();
    g.onerror = no; g.onload = () => { const c = document.createElement(
      'canvas'); c.width = c.height = N; const x = c.getContext('2d');
      x.drawImage(g, 0, 0); const p = x.getImageData(0, 0, N, N).data;
      let t = 0; for (let i = 3; i < p.length; i += 4) t += p[i];
      ok(t / 255 * (2 * R / N) ** 2); };
    g.src = 'data:image/svg+xml,' + encodeURIComponent(s); }))"""


@pytest.mark.parametrize('sekil', list(SEKILLER))
def test_yakit_kesiti_gercek_olculerle_cizilir(yeni, bloklar, sekil):
    b = bloklar[sekil]
    port = yeni.evaluate(ALAN_OLC, b)
    dolu = 3.141592653589793 * b['outer_diameter_mm'] ** 2 / 4
    assert (1 - port / dolu) == pytest.approx(b['volumetric_loading'],
                                              rel=0.01)


def test_yakit_imalat_maliyet_bloklari_gorunur(tarayici, yanit, bloklar):
    from hrma.analysis.hybrid_cost import analyze_hybrid
    y = json.loads(json.dumps(yanit))
    im = json.loads(json.dumps(analyze_hybrid(y['motor'], y.get('injector')),
                               default=str))
    y['motor'].update(im)
    y['motor']['grain_geometry'] = dict(
        bloklar['wagon_wheel'], shape='wagon_wheel')
    s = _sayfa(tarayici, '/yeni/hibrit')
    try:
        _hesapla(s, y)
        _bol(s, 'taneGeo')
        m = s.inner_text('.sbol')
        assert 'Vagon tekeri' in m and s.query_selector('#tgWeb')
        _bol(s, 'imalat')
        p = im['manufacturing_analysis']['parts']
        assert s.locator('.sbol tbody tr').count() == len(p)
        assert not re.search(r'hollow bar|round bar|square blank|mandrel',
                             s.inner_text('.sbol'))
        _bol(s, 'maliyet')
        assert s.evaluate("document.querySelector('.sbol h2').textContent")
        # yanıtta blok yoksa kenarda da yoktur
        _hesapla(s, yanit)
        s.evaluate("location.hash = 'sonuc'")
        s.wait_for_timeout(200)
        for k in ('taneGeo', 'imalat', 'maliyet'):
            assert not s.query_selector(f'.kenar [data-bol="{k}"]')
        assert not s.hatalar
    finally:
        s.close()


# ---------------------------------------------------------------- L16 form
def test_yeni_alanlar_okunmadigini_soyler_ve_govdeye_girmez(tarayici):
    from hrma.analysis.hybrid_port_layout import FORM_FIELDS
    from hrma.ui_hibrit import EK_ALANLAR
    kaynak = (KOK / 'hrma/app.py').read_text(encoding='utf-8')
    uc = kaynak[kaynak.index("@app.route('/calculate'"):]
    uc = uc[:uc.index('\n@app.route(', 10)]
    for ad, okunur in EK_ALANLAR.items():
        # 3.1.0: port düzeni alanlarını uç tek okuyucudan alır
        # (hybrid_port_layout.from_request, FORM_FIELDS).
        assert okunur == (f"'{ad}'" in uc or (
            '_port_duzeni(data)' in uc and ad in FORM_FIELDS)), (
            f'{ad}: /calculate durumu değişti, EK_ALANLAR güncellenmeli')
    s = _sayfa(tarayici, '/yeni/hibrit')
    try:
        g = "import('/static/ui/js/hibrit/form.js').then(F => JSON.stringify"
        g += '(F.govde()))'
        once = s.evaluate(g)
        for ad in EK_ALANLAR:
            assert s.query_selector(f'#{ad}'), ad
        s.evaluate("""l => l.forEach(k => { const q = document
          .getElementById(k); q.value = q.tagName === 'SELECT' ? 'star' : '7';
          q.dispatchEvent(new Event('change', {bubbles: true})); })""",
                   list(EK_ALANLAR))
        sonra = s.evaluate(g)
        assert (once == sonra) == (not any(EK_ALANLAR.values()))
        assert EK_ALANLAR['grain_shape'] == (
            json.loads(sonra).get('grain_shape') == 'star')
        notlar = s.evaluate("[...document.querySelectorAll('.eknot')].map(e =>"
                            ' e.textContent)')
        # Not yalnız okunmayan alan varken yazılır.
        assert bool(notlar) == (not all(EK_ALANLAR.values()))
        assert all('esaba girmiyor' in n for n in notlar), notlar
        # "projeyle saklanır" sözü: kaydın alan sözlüğünde durur
        k = s.evaluate('HibritProje.alanlar()')
        assert k['grain_shape'] == 'star' and k['grain_count'] == 7
    finally:
        s.close()


# ---------------------------------------------------------------- L21, L22
@pytest.mark.parametrize('dil', ['tr', 'en'])
def test_yeni_bolumlerde_ham_anahtar_ve_bos_deger_yok(tarayici, yanit, dil):
    s = _sayfa(tarayici, '/yeni/hibrit', dil)
    try:
        _hesapla(s, yanit)
        for k in ('gosterge', 'bosalma', 'enjHesap', 'gecici', 'regresyon',
                  'guverte', 'rapor', 'matris'):
            _bol(s, k)
            s.wait_for_timeout(700)
            m = s.inner_text('.pano')
            for kotu in ('undefined', 'NaN', '[object', 'ui.h', 'ui.a'):
                assert kotu not in m, (k, kotu)
        assert not s.hatalar, s.hatalar
    finally:
        s.close()


def test_yanittaki_metin_html_sayilmaz(tarayici, yanit, bloklar):
    zehir = '<img src=x onerror="window.__zehir=1">'
    y = json.loads(json.dumps(yanit))
    y['motor']['grain_geometry'] = dict(
        bloklar['single_circular'], shape='single_circular',
        warnings=[{'code': 'x', 'message': zehir}])
    y['motor']['motor_name'] = zehir
    y['design_summary'] = {'recommendation': zehir}
    y['motor']['design_summary'] = {'recommendation': zehir}
    y['motor']['tank_blowdown'] = dict(y['motor']['tank_blowdown'],
                                       warnings=[zehir])
    y['motor']['manufacturing_analysis'] = {'status': 'ok', 'parts': [
        {'name': zehir, 'material': zehir, 'stock': zehir, 'mass_kg': 1.0,
         'operations': [{'op': zehir, 'hours': 1.0}]}]}
    s = _sayfa(tarayici, '/yeni/hibrit')
    try:
        _hesapla(s, y)
        for k in ('taneGeo', 'bosalma', 'imalat', 'rapor', 'matris'):
            _bol(s, k)
            s.wait_for_timeout(300)
            assert not s.evaluate("!!document.querySelector('.pano img')"), k
        assert not s.evaluate('window.__zehir')
    finally:
        s.close()
