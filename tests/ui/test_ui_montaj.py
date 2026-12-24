"""Tam motor görünümü ve montaj adımları, gerçek tarayıcıda.

Ekrandaki her sayı sunucunun sahne kaydındandır; ağaç, seçili parça, adım
sırası, tork ve imza satırı kayda karşı okunur. Ekran kartlı Chrome gerekir:
yazılımsal WebGL makineyi kilitler, o durumda test atlanır.
"""
import json
import re
from pathlib import Path
from urllib.parse import quote

import pytest

from tests.ui.conftest import CHROME

KOK = Path(__file__).resolve().parents[2]
ORNEK = '/yeni/kati?project=' + quote('Example Solid KNDX BATES 75mm')
TAM = ("document.querySelector('.ab2 [data-v=tam]') && "
       "!document.querySelector('.ab2 [data-v=tam]').disabled")
KAYDIR_JS = ("([i,v]) => { const e = document.querySelector(i); e.value = v; "
         "e.oninput({ target: e }); }")
HAM = ('undefined', 'NaN', '[object', 'ui.', 'null', '_')


@pytest.fixture(scope='module')
def grafik(tarayici):
    """Aynı sunucu, ekran kartlı ikinci tarayıcı."""
    b, taban = tarayici
    if not CHROME:
        pytest.skip('Chrome for Testing kurulu değil')
    try:
        import build123d  # noqa: F401  (montajı kuran CAD çekirdeği)
    except ImportError:
        pytest.skip('CAD çekirdeği kurulu değil: tam motor kurulamaz')
    g = b.browser_type.launch(executable_path=CHROME, headless=False, args=[
        '--headless=new', '--use-angle=metal', '--enable-gpu',
        '--ignore-gpu-blocklist'])
    s = g.new_page()
    kart = s.evaluate(
        "() => { const g = document.createElement('canvas')"
        ".getContext('webgl2'); if (!g) return ''; const e = g.getExtension("
        "'WEBGL_debug_renderer_info'); return e ? g.getParameter("
        "e.UNMASKED_RENDERER_WEBGL) : ''; }")
    s.close()
    if not kart or re.search('SwiftShader|llvmpipe|Software', kart):
        g.close()
        pytest.skip('ekran kartı yok: ' + (kart or 'WebGL2 açılmadı'))
    yield g, taban
    g.close()


def _ac(g, taban, dil='tr', w=1440):
    s = g.new_page(viewport={'width': w, 'height': 900},
                   reduced_motion='reduce')
    s.hatalar = []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.add_init_script(f"localStorage.setItem('hrma_lang', '{dil}')")
    # Arka birleşim cıvatalı seçilir: otomatik seçim 24 Ara'dan beri segmandır
    # ve cıvata, somun, sıkma torku satırları olmazdı.
    s.route('**/calculate_solid', lambda r: r.continue_(post_data=json.dumps(
        dict(json.loads(r.request.post_data), aft_closure_joint='bolted'))))
    s.goto(taban + ORNEK)
    s.wait_for_function("document.documentElement.dataset.hazir === '1'",
                        timeout=60000)
    s.wait_for_load_state('networkidle')
    s.evaluate('window.currentResults = null')
    s.click('#hesapla')
    s.wait_for_function("window.currentResults && !document.querySelector("
                        "'#hesapla').disabled", timeout=120000)
    # Plan geldikten sonra 3B sekmesi motoru alır.
    s.wait_for_function("document.querySelectorAll('#ekes svg path').length"
                        ' > 5', timeout=60000)
    return s


@pytest.fixture(scope='module')
def sayfa(grafik):
    g, taban = grafik
    s = _ac(g, taban)
    s.durumlar = []
    s.on('response', lambda r: s.durumlar.append(r)
         if '/api/cad/assembly/' in r.url and 'glb' not in r.url
         and not r.url.endswith('/scene') else None)
    s.evaluate("location.hash = '#cad'")
    s.wait_for_selector('.tamd')
    s.ilk = {'agac': s.inner_text('#agb'), 'durum': s.inner_text('.tamd'),
             'tam_kapali': s.evaluate('!(' + TAM + ')')}
    s.wait_for_function(TAM, timeout=300000)
    s.wait_for_function("/çakışma \\d+$/.test(document.querySelector("
                        "'.tamd').textContent)", timeout=300000)
    s.kayit = json.loads(s.evaluate(
        "import('/static/ui/js/montaj.js').then(M => JSON.stringify("
        "[...M.SAKLI.values()].pop().kayit))"))
    yield s
    assert s.hatalar == []
    s.close()


def _tr(v, d):
    return f'{v:.{d}f}'.replace('.', ',')


def _parca(s, ad):
    s.evaluate("a => [...document.querySelectorAll('.agac .pr1')].find(e => "
               "e.dataset.p === a).querySelector('.p').click()", ad)
    return s.inner_text('#csag')


def test_hazir_olana_kadar_ana_parcalar_ve_isin_sayaci(sayfa):
    i = sayfa.ilk
    if not i['tam_kapali']:
        pytest.skip('montaj sekme açılmadan bitti')
    assert i['agac'].startswith('CAD planı')
    assert i['durum']
    # Satırdaki sayaç işin yayımladığı sayaçlardan biridir.
    m = re.search(r'(\d+) / (\d+)$', i['durum'])
    if m:
        son = [r.json()['progress'] for r in sayfa.durumlar
               if r.status == 200]
        assert any(p and p['total'] == int(m[2]) for p in son)


def test_agac_ve_ozet_kayittan(sayfa):
    k, s = sayfa.kayit, sayfa
    assert s.inner_text('#agb') == \
        f"{len(k['parts'])} parça, {k['solid_count']} katı"
    satir = s.evaluate("[...document.querySelectorAll('.agac .pr1')]"
                       ".map(e => [e.dataset.p, e.innerText])")
    assert sorted(a for a, _ in satir) == sorted(p['name']
                                                 for p in k['parts'])
    for p in k['parts']:
        t = dict(satir)[p['name']]
        assert p['id'] in t
        assert (f"× {p['count']}" in t) == (p['count'] > 1)
    t = s.inner_text('#csag')
    assert _tr(k['mass']['empty']['mass_kg'], 2) + ' kg' in t
    # İmza satırları: sayfanın planı, GLB ve STEP özeti aynı değer.
    assert k['plan_signature'] in t and k['geometry_signature'] in t
    assert s.locator('.imza [data-ok=true]').count() == 2
    assert s.locator('.imza [data-ok=false]').count() == 0


def test_secili_parca_kayittan(sayfa):
    k, s = sayfa.kayit, sayfa
    adlar = ['case_tube', 'nozzle_housing', 'aft_closure_bolts',
             'throat_insert_ring_1_of_2', 'oring_nozzle', 'grain_segment_1_of_3']
    for ad in adlar:
        p = next(q for q in k['parts'] if q['name'] == ad)
        t = _parca(s, ad)
        if p['mass_kg'] is None:
            assert 'verilmedi' in t.lower(), ad
        else:
            m = p['mass_kg']
            assert (_tr(m, 2) + ' kg' if m >= 1 else
                    _tr(m * 1000, 1 if m < 0.01 else 0) + ' g') in t, ad
        if p['designation']:
            assert p['designation'] in t
        assert s.locator('.okl li').count() == len(p['dims'])
        for h in HAM:
            assert h not in t, (ad, h)
        _parca(s, ad)                       # seçimi bırak


def test_kesit_yuzleri_dolu(sayfa):
    s = sayfa
    s.evaluate(KAYDIR_JS, ['#cadKes', 500])
    s.wait_for_timeout(300)
    # Kapak yüzü, düzlemi kesen her parçada vardır ve halkaları kapalıdır.
    o = s.evaluate("""async () => {
      const M = await import('/static/ui/js/montaj.js');
      const { glb, kayit } = [...M.SAKLI.values()].pop();
      const m = new M.TamMotor(glb, kayit); m.kes(0);
      const l = m.parca.flatMap(p => p.uye.filter(u => u.kap.visible)
        .map(u => [p.ad, u.alan])); const r = [m.acik, l]; m.birak();
      return r; }""")
    assert o[0] == 0
    assert {'case_tube', 'nozzle_housing', 'grain_segment_1_of_3',
            'aft_closure_bolts'} <= {a for a, _ in o[1]}
    assert all(v > 0 for _, v in o[1])
    s.evaluate(KAYDIR_JS, ['#cadKes', 0])


def test_montaj_adimlari_siranin_kendisi(sayfa):
    k, s = sayfa.kayit, sayfa
    S = k['sequence']['steps']
    s.click('[data-v=montaj]')
    assert s.inner_text('.mbar output') == f'1 / {len(S)}'
    assert s.locator('.adl li').count() == len(S)
    # Konumlar: her adımın sonunda takılan parça ``to_mm``de, sonda hepsi 0.
    yer = s.evaluate("""async () => {
      const M = await import('/static/ui/js/montaj.js');
      const { glb, kayit } = [...M.SAKLI.values()].pop();
      const m = new M.TamMotor(glb, kayit), out = [];
      kayit.sequence.steps.forEach((q, i) => { m.adim(i, 0);
        const oku = () => m.parca.map(p => p.uye.map(u =>
          [u.goster, ...u.ote])); const a = oku(); m.adim(i, 1);
        out.push([a, oku()]); });
      const r = [m.parca.map(p => p.id), out]; m.birak(); return r; }""")
    sira, kare = yer
    gorunen = set()
    for i, a in enumerate(S):
        for h in a['moves']:
            j = sira.index(h['part'])
            p = k['parts'][j]
            for n in h['instances'] or range(1, p['count'] + 1):
                bas, son = kare[i][0][j][n - 1], kare[i][1][j][n - 1]
                assert son[0] and son[1:] == pytest.approx(h['to_mm'],
                                                           abs=1e-6)
                if not a['appears']:
                    y, z = (p['placements_yz_mm'] or [[1.0, 0.0]] * n)[n - 1]
                    b = (y * y + z * z) ** 0.5 or 1.0
                    R = h['radial_from_mm']
                    assert bas[1:] == pytest.approx(
                        [h['from_mm'][0], h['from_mm'][1] + R * y / b,
                         h['from_mm'][2] + R * z / b], abs=1e-6)
                gorunen.add((h['part'], n))
        # O ana dek takılmayan hiçbir parça görünmez.
        acik = {(sira[j], n + 1) for j, l in enumerate(kare[i][1])
                for n, u in enumerate(l) if u[0]}
        assert acik == gorunen, a['step']
    assert len(gorunen) == k['solid_count']
    assert max(abs(v) for l in kare[-1][1] for u in l for v in u[1:]) <= 1e-6


def test_tork_ve_sira_kayittan(sayfa):
    k, s = sayfa.kayit, sayfa
    S = k['sequence']['steps']
    if s.get_attribute('[data-v=montaj]', 'aria-pressed') != 'true':
        s.click('[data-v=montaj]')
    git = ("i => { const e = document.querySelector('.mbar input'); "
           "e.value = i; e.oninput(); }")
    somun = next(i for i, a in enumerate(S) if a['action'] == 'fit_nuts')
    civata = next(i for i, a in enumerate(S)
                  if a['action'] == 'insert_bolts')
    s.evaluate(git, somun)
    t = s.inner_text('.tork')
    tork = S[civata]['fastening']['torque_nm']
    assert tork is not None and _tr(tork, 1) + ' N·m' in t
    assert ' – '.join(map(str, S[somun]['fastening']['cross_pattern'])) in t
    # Cıvata adımında tork kartı yoktur: sıkma somunladır.
    s.evaluate(git, civata)
    assert s.locator('.tork').count() == 0
    # Conta adımı: sıkışma kayıttaki orandır.
    c = next(i for i, a in enumerate(S)
             if a['moves'][0]['part'] in k['seals'] and len(a['moves']) == 1)
    s.evaluate(git, c)
    oran = k['seals'][S[c]['moves'][0]['part']]['squeeze_ratio']
    assert '%' + _tr(oran * 100, 1) in s.inner_text('#csag')
    s.click('[data-v=tam]')
    assert s.locator('.mbar').is_hidden()


def test_ana_parcalara_donulur(sayfa):
    s = sayfa
    s.click('[data-v=ana]')
    assert s.inner_text('#agb').startswith('CAD planı')
    s.click('[data-v=tam]')
    assert s.inner_text('#agb').endswith('katı')


def test_baska_hesabin_modeli_gosterilmez(grafik):
    """Bozma: plan imzası farklı bir GLB ekrana gelmez, nedeni yazar."""
    g, taban = grafik
    s = _ac(g, taban)

    def boz(yol):
        y = yol.fetch()
        d = y.json()
        if d.get('scene', {}).get('ready'):
            d['scene']['plan_signature'] = '0' * 16
        yol.fulfill(status=y.status, json=d)
    s.route(re.compile(r'/api/cad/assembly(/[0-9a-f]+)?$'), boz)
    s.evaluate("location.hash = '#cad'")
    s.wait_for_function("/başka bir hesaba ait/.test((document.querySelector("
                        "'.tamd') || {}).textContent)", timeout=300000)
    assert s.evaluate('!(' + TAM + ')')
    assert s.inner_text('#agb').startswith('CAD planı')
    s.close()


def test_ret_nedeniyle_yazilir(grafik):
    g, taban = grafik
    s = _ac(g, taban, 'en')
    s.route(re.compile(r'/api/cad/assembly$'), lambda y: y.fulfill(
        status=503, json={'status': 'error', 'error': 'assembly_job_not_started',
                          'message': '<img src=x onerror=alert(1)>'}))
    s.evaluate("location.hash = '#cad'")
    s.wait_for_function("/^Main parts shown/.test((document.querySelector("
                        "'.tamd') || {}).textContent)", timeout=60000)
    assert s.locator('.tamd img').count() == 0      # textContent
    s.close()


def test_sozluk_iki_dilde_tam():
    m = (KOK / 'hrma/static/ui/i18n/i18n_ui_montaj.js').read_text(
        encoding='utf-8')
    js = (KOK / 'hrma/static/ui/js/montaj.js').read_text(encoding='utf-8')
    anahtar = {a or b for a, b in re.findall(
        r"(?:^\s*'([\w.]+)'|, '([\w.]+)'): \[", m, re.M)}
    assert len(anahtar) > 150
    for k in set(re.findall(r"T[F]?\('ui\.mt\.([\w.]+)'", js)):
        if not k.endswith('.'):
            assert k in anahtar, k
    # Her kayıt iki dilde ve boş değil.
    for a, en, tr in re.findall(r"'([\w.]+)': \['((?:[^'\\]|\\.)*)', "
                                r"'((?:[^'\\]|\\.)*)'\]", m):
        assert en and tr, a
        assert set(re.findall(r'\{\w+\}', en)) == \
            set(re.findall(r'\{\w+\}', tr)), a
