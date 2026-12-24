"""3B gerilme ve titreşim ekranı: haller, hüküm, yerleşim, renk, işaret, kesit.

Ölçütler: docs/scofield/raw/OH/V310/ekran-gerilme/OLCUT.md (H1–H5, E1–E7).
Renk, işaret ve kesit sınamaları ekran kartlı Chrome ister (yazılımsal WebGL
makineyi kilitler): yalnız macOS'ta ya da ``HRMA_TEST_GPU=1`` ile koşar.
"""
import ast
import io
import json
import re
from pathlib import Path
from urllib.parse import quote

import pytest

from tests.ui.test_ui_analiz_akis3b import GPU, _kartli_chrome
from tests.ui.test_ui_analiz_ekran import ORNEK, YERLESIM, _hazir

KOK = Path(__file__).resolve().parents[2]
SABIR_MS = 400_000
KULAK = {'gimbal_angle_deg': '6', 'lug_material': 'inconel_718',
         'safety_target': '2.5'}


def _ac(b, taban, tur='solid', sec='gerilme3b', dil='tr', w=1440, h=900):
    c = b.new_context(viewport={'width': w, 'height': h})
    c.add_init_script(f"localStorage.getItem('hrma_lang') || "
                      f"localStorage.setItem('hrma_lang', '{dil}')")
    s = c.new_page()
    s.hatalar = []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.goto(f'{taban}/yeni/analiz?project={quote(ORNEK[tur])}#{sec}')
    _hazir(s)
    _soruldu(s, sec)
    return s


def _soruldu(s, sec):
    s.wait_for_function("a => HRMAAnaliz.durum(a).hal !== 'sor'", arg=sec,
                        timeout=SABIR_MS)


def _alan(s, **alan):
    for k, v in alan.items():
        e = s.locator(f'.an-al[data-f={k}] select, .an-al[data-f={k}] input')
        if e.evaluate('e => e.tagName') == 'SELECT':
            e.select_option(v)
        else:
            e.fill(v)


def _kos(s, an='gerilme3b', hata=False, **alan):
    _alan(s, **alan)
    s.click('[data-kos]')
    s.wait_for_function("a => HRMAAnaliz.durum(a).hal !== 'kosuyor'", arg=an,
                        timeout=SABIR_MS)
    d = s.evaluate("a => [HRMAAnaliz.durum(a).hal, HRMAAnaliz.durum(a).neden"
                   " || '']", an)
    assert (d[0] == 'hata') if hata else (d == ['tamam', '']), d
    return d[1]


@pytest.fixture(scope='module')
def kati(tarayici):
    """Katı örnek, kulak koşusu; WebGL kapalı tarayıcı (haller, yerleşim)."""
    s = _ac(*tarayici)
    _alan(s, part='gimbal')
    _kos(s, **KULAK)
    yield s
    assert s.hatalar == []
    s.context.close()


@pytest.fixture(scope='module')
def sivi(tarayici):
    s = _ac(*tarayici, 'liquid')
    _kos(s)
    yield s
    assert s.hatalar == []
    s.context.close()


KOY = """([a, f]) => { window.asilG = window.asilG || {}; const y = asilG[a] ||
  (asilG[a] = HRMAAnaliz.durum(a).y), z = (0, eval)('(' + f + ')')(
  JSON.parse(JSON.stringify({...y, motor: undefined})));
  z.motor = y.motor; Object.defineProperty(z, 'alan', {value: y.alan});
  HRMAAnaliz.yanitKoy(a, z); }"""
ASIL = 'y => y'


def koy(s, f, an='gerilme3b'):
    s.evaluate(KOY, [an, f])


@pytest.fixture(autouse=True)
def _asil_yanit_geri(request):
    """Sınama yarıda kırmızı olsa da modülün ortak sayfası asıl yanıta döner.

    23 Ara: ``test_k11_…`` bir metin kıyasında düşünce değiştirilmiş yanıt
    sayfada kaldı ve ardından koşan altı yerleşim sınaması "ham ``ui.az.``
    anahtarı" diye kırmızı oldu; sözlük yarışı sanıldı."""
    yield
    for ad in {'kati', 'sivi'} & set(request.fixturenames):
        s = request.getfixturevalue(ad)
        if s.evaluate("() => !!(window.asilG && asilG.gerilme3b)"):
            koy(s, ASIL)


def _sunucu_nedenleri():
    """``api_gerilme``nin satırlara yazabildiği bütün neden kodları (AST)."""
    agac = ast.parse((KOK / 'hrma/api_gerilme.py').read_text('utf-8'))
    dizge = lambda n: {c.value for c in ast.walk(n) if isinstance(  # noqa: E731
        c, ast.Constant) and isinstance(c.value, str)}
    kod = set()
    for n in ast.walk(agac):
        if isinstance(n, ast.Call) and getattr(n.func, 'id', '') != 'Joint':
            for k in n.keywords:
                if k.arg == 'reason':
                    kod |= dizge(k.value)
        elif isinstance(n, ast.Assign) and any(
                getattr(h, 'id', '') == 'reason' for h in n.targets):
            kod |= dizge(n.value)
        elif isinstance(n, ast.Assign) and any(
                isinstance(h, ast.Tuple) and [getattr(e, 'id', '') for e in
                                              h.elts] == ['verdict', 'reason']
                for h in n.targets):
            for c in ast.walk(n.value):
                if isinstance(c, ast.Tuple) and len(c.elts) == 2:
                    kod |= dizge(c.elts[1])
    return kod


def test_sunucunun_her_nedeninin_metni_var():
    """Ham anahtarın gerçek kökü: ``life_below_requested`` (istenen ateşleme
    bandın üstünde) sunucuda vardı, sözlükte yoktu; tabloda
    ``ui.az.g3.n.life_below_requested`` yazıyordu."""
    m = (KOK / 'hrma/static/ui/i18n/i18n_ui_gerilme.js').read_text('utf-8')
    en, tr = m.split('        tr: {')
    kod = _sunucu_nedenleri()
    assert {'life_below_requested', 'no_yield', 'mesh_change', 'equilibrium',
            'not_found_below'} <= kod and len(kod) >= 11
    for ad, s in (('en', en), ('tr', tr)):
        yok = [k for k in sorted(kod) if '"ui.az.g3.n.%s"' % k not in s]
        assert yok == [], ad


# ------------------------------------------------------------------ haller
def test_olmayan_parca_nedeniyle_kapali(tarayici):
    s = _ac(*tarayici)
    p = s.locator('.an-al[data-f=part] option').all_inner_texts()
    # örnek katının arka kapağı segmanla tutulur (24 Ara 2026): cıvatalı flanş
    # da bu motorda yoktur ve nedeni yazılır
    assert any(q.startswith('Cıvatalı flanş') and 'bu motorda yok' in q
               for q in p)
    _alan(s, part='channel')
    assert 'yalnız soğutmalı sıvı motorda' in s.locator('.an-neden') \
        .inner_text()
    assert not s.locator('[data-kos]').is_visible()
    _alan(s, part='gimbal')
    # eksik girdi: istek reddi alanın adıyla yazılır, sayı uydurulmaz
    m = _kos(s, hata=True, lug_material='inconel_718', safety_target='2.5')
    assert '“Gimbal açısı” için değer girin' in m
    _alan(s, part='flange')
    assert s.evaluate("HRMAAnaliz.durum('gerilme3b').hal") == 'bos'
    assert 'segman' in s.locator('.an-neden').inner_text()
    assert not s.locator('[data-kos]').is_visible()
    assert s.hatalar == []
    s.context.close()


def test_durdurulan_kosu_sonuc_birakmaz(tarayici):
    s = _ac(*tarayici, 'hybrid')            # cıvatalı flanşı olan örnek
    _alan(s, part='flange')
    s.click('[data-kos]')
    # gerçek adım sayacı: biten / toplam, sunucunun bildirdiği toplamla
    s.wait_for_function("() => /\\d+ \\/ \\d+/.test(document.querySelector("
                        "'.an-dur').innerText)", timeout=90000)
    assert s.locator('.an-al[data-f=part] select').is_disabled()
    s.click('[data-dur]')
    s.wait_for_function("() => HRMAAnaliz.durum('gerilme3b').hal === 'bos'",
                        timeout=20000)
    assert 'durdurdun' in s.locator('.an-neden').inner_text()
    s.context.close()


def test_kayitli_sonuc_yeniden_acilir(kati):
    """Kayıt: sayfa yenilenince aynı satırlar ve girdiler geri gelir."""
    s = kati
    once = s.locator('.an-g3t tbody').inner_text()
    s.reload()
    _hazir(s)
    _soruldu(s, 'gerilme3b')
    _alan(s, part='gimbal')
    s.click('.an-kay button')
    s.wait_for_function("() => HRMAAnaliz.durum('gerilme3b').hal === 'tamam'",
                        timeout=30000)
    assert s.locator('.an-g3t tbody').inner_text() == once
    assert s.locator('.an-al[data-f=safety_target] input').input_value() \
        == '2.5'
    s.evaluate('() => { delete window.asilG; }')


# --------------------------------------------------------- hüküm ve satırlar
def test_satirlar_yanittan(kati):
    y = kati.evaluate("() => { const {motor, ...y} = HRMAAnaliz.durum("
                      "'gerilme3b').y; return y; }")
    t = kati.locator('.an-g3t tbody tr').all_inner_texts()
    assert len(t) == len(y['rows'])
    r = y['rows'][0]
    assert f"{r['value']:.1f}".replace('.', ',') + ' MPa' in t[0]
    assert f"{r['safety_factor']:.2f} (2.5)".replace('.', ',') in t[0]
    assert f"{r['program_value']:.1f}".replace('.', ',') in t[0]
    assert t[0].rstrip().endswith('Uygun') and t[1].rstrip().endswith('Bilgi')
    assert kati.locator('.an-huk h2').inner_text().startswith('Uygun: ')


def test_k11_iki_ayri_satir_tek_basina_uygun_yok(sivi):
    s = sivi
    t = {e.get_attribute('data-satir'): e.inner_text()
         for e in s.locator('.an-g3t tbody tr').all()}
    assert t['pressure_strength'].rstrip().endswith('Uygun')
    assert 'Değerlendirilmedi' in t['cycle_life'] and '–' in t['cycle_life']
    # Toplam gerilme 2·Sy'nin altında: yalnız ilk ateşlemede akar (shakedown >= 1)
    assert 'ilk ateşlemede akar' in t['pressure_thermal']
    koy(s, """y => { Object.assign(y.rows.find(q => q.id === 'pressure_thermal')
      .params, {yields: true, shakedown: 0.8}); return y; }""")
    assert 'her ateşlemede akar' in s.locator(
        '.an-g3t tbody tr[data-satir=pressure_thermal]').inner_text()
    koy(s, ASIL)
    b = s.locator('.an-huk h2').inner_text()
    assert b.startswith('Değerlendirilmedi: ') and 'çevrim ömrü' in b
    assert s.locator('.kenar [data-an=gerilme3b] em').inner_text() == '–'
    koy(s, """y => { const r = y.rows.find(q => q.id === 'cycle_life');
      Object.assign(r, {verdict: 'warning', limit: 90000, reason:
      'life_below_requested'}); y.verdict = {status: 'warning', rows:
      ['cycle_life']}; return y; }""")
    b = s.locator('.an-huk h2').inner_text()
    # binlik ayıracı dar kesilmez boşluktur (U+202F)
    assert b.startswith('Uyarı: ') and '90 000' in b.replace('\u202f', ' ')
    ham = s.locator('.an-g3t tbody').inner_text()
    assert 'ui.az.' not in ham and 'sayının altında' in ham
    koy(s, ASIL)


@pytest.mark.parametrize('f,bas,ton', [
    ("""y => { Object.assign(y.rows[0], {verdict: 'warning', safety_factor:
      1.4}); y.verdict = {status: 'warning', rows: [y.rows[0].id]};
      return y; }""", 'Uyarı: ', 'uyari'),
    ("""y => { Object.assign(y.rows[0], {verdict: 'warning', safety_factor:
      .8}); y.verdict = {status: 'warning', rows: [y.rows[0].id]};
      return y; }""", 'Uyarı: ', 'kotu'),
    ("""y => { Object.assign(y.rows[0], {verdict: 'not_evaluated', reason:
      'mesh_change', mesh_change_pct: 7.9}); y.verdict = {status:
      'not_evaluated', rows: [y.rows[0].id]}; return y; }""",
     'Değerlendirilmedi: ', 'bilgi')])
def test_hukum_tek_cumle(kati, f, bas, ton):
    koy(kati, f)
    b = kati.locator('.an-huk h2').inner_text()
    assert b.startswith(bas) and b.count('. ') == 0
    assert kati.locator('.an-huk i').get_attribute('data-ton') == ton
    if ton == 'bilgi':
        assert '%7,9' in b
    koy(kati, ASIL)


def test_baska_motorun_alani_cizilmez(kati):
    koy(kati, "y => ({...y, source_identity: {...y.source_identity, "
              "result_id: 'f'.repeat(64)}})")
    assert 'başka bir motor' in kati.locator('.an-gor .an-neden').inner_text()
    assert kati.locator('.an-gor canvas, .an-3k').count() == 0
    koy(kati, ASIL)


def test_sunucu_metni_duz_yazi_kalir(kati):
    kotu = '<img src=x onerror=window.delindi=1>'
    koy(kati, 'y => { y.materials = [%s]; y.left_out = [%s]; y.rows[0].id = '
              '%s; return y; }' % ((json.dumps(kotu),) * 3))
    kati.click('.an-ay > summary')
    kati.wait_for_selector('.an-ay section')
    assert kotu in kati.locator('.an-g3t').inner_text()
    assert '<img' in kati.locator('.an-ay').inner_text()
    assert kati.locator('#ekran img').count() == 0
    assert kati.evaluate('window.delindi') is None
    koy(kati, ASIL)


# ---------------------------------------------------------------- yerleşim
@pytest.mark.parametrize('dil', ['tr', 'en'])
@pytest.mark.parametrize('w,h', [(1440, 900), (1280, 800), (720, 1000)])
@pytest.mark.parametrize('ad', ['kati', 'sivi'])
def test_yerlesim(request, ad, dil, w, h):
    """E5: üç genişlik, iki dil; sonuç ve açık ayrıntı. Çevrilmemiş anahtar
    ekranda kalmaz."""
    s, kusur = request.getfixturevalue(ad), []
    s.set_viewport_size({'width': w, 'height': h})
    s.evaluate('d => I18N.setLang(d)', dil)
    s.wait_for_timeout(300)
    for acik in (False, True):
        if acik:
            s.click('.an-ay > summary')
        for kay in (0, 500, 5000):
            s.evaluate('y => { const p = document.querySelector(".pano");'
                       'p.scrollTop = y; scrollTo(0, y); }', kay)
            s.wait_for_timeout(100)
            o = s.evaluate(YERLESIM)
            if o['tasma'] > 0 or o['kucuk'] or o['ust']:
                kusur.append((acik, kay, o))
    m = s.locator('#ekran').inner_text()
    s.set_viewport_size({'width': 1440, 'height': 900})
    s.evaluate('() => I18N.setLang("tr")')
    s.wait_for_timeout(200)
    assert not kusur, json.dumps(kusur, ensure_ascii=False)[:3000]
    assert not re.search(r'ui\.az\.|\{\w+\}|undefined|NaN', m)


# --------------------------------------------------------- ekran kartlı sınamalar
@pytest.fixture(scope='module')
def kartli(tarayici):
    if not GPU:
        pytest.skip('ekran kartlı tarayıcı yok')
    b, taban = tarayici
    g = _kartli_chrome(b)
    s = _ac(g, taban, 'liquid')
    _kos(s, life='no')
    s.wait_for_function('() => !!HRMAAnaliz.gerilme', timeout=60000)
    s.wait_for_timeout(500)
    yield s
    assert s.hatalar == []
    g.close()


#: Yüzeyin ve kesik yüzün üçgenlerinde birer piksel: beklenen renk düğüm
#: değerlerinden, yer izdüşümden. Örtülen ve kenar çizgisine yakın üçgenler atlanır.
NOKTA = """async kesik => {
  const {renk} = await import('/static/ui/js/analiz/alan.js'), T = THREE;
  const s = HRMAAnaliz.gerilme, A = s.o.deger(), o = [], K = s.el.getBoundingClientRect();
  const agl = kesik ? s.kesG.children : s.kop.map(k => k.ag), R = new T.Raycaster(), c = s.g.p.position;
  const hepsi = [...s.kesG.children, ...s.kop.map(k => k.ag)];
  for (const m of agl) { const p = m.geometry.attributes.position, v = m.geometry.attributes.v;
    const adim = 3 * Math.max(1, Math.floor(p.count / 3 / 60));
    for (let i = 0; i < p.count; i += adim) {
      const q = [0, 1, 2].map(j => new T.Vector3().fromBufferAttribute(p, i + j).applyMatrix4(m.matrix));
      const e = q.map(w => s.iz(w)), al = Math.abs((e[1][0]-e[0][0])*(e[2][1]-e[0][1]) - (e[2][0]-e[0][0])*(e[1][1]-e[0][1])) / 2;
      if (al < 6) continue; const g = q[0].clone().add(q[1]).add(q[2]).divideScalar(3);
      R.set(c, g.clone().sub(c).normalize());
      const h = R.intersectObjects(hepsi).find(n => n.object.parent === s.kesG || n.point.dot(s.u.kn.value) <= s.u.kd.value);
      if (!h || Math.abs(h.distance - g.distanceTo(c)) > .02) continue;
      // renk pikselin ortasında örneklenir: değer oradaki doğrusal aradeğerdir
      const z = s.iz(g), X = Math.floor(K.left + z[0]) + .5 - K.left, Y = Math.floor(K.top + z[1]) + .5 - K.top;
      const [a, b, d] = e, D = (b[1]-d[1])*(a[0]-d[0]) + (d[0]-b[0])*(a[1]-d[1]);
      const l = ((b[1]-d[1])*(X-d[0]) + (d[0]-b[0])*(Y-d[1])) / D, n = ((d[1]-a[1])*(X-d[0]) + (a[0]-d[0])*(Y-d[1])) / D;
      if (Math.min(l, n, 1 - l - n) < .05) continue;
      const w = l * v.getX(i) + n * v.getX(i + 1) + (1 - l - n) * v.getX(i + 2);
      o.push({px: [K.left + X, K.top + Y], renk: renk(A.rampa, (w - A.min) / (A.max - A.min)), w}); } }
  return o.slice(0, 60); }"""


def _kare(s):
    from PIL import Image
    s.mouse.move(5, 5)
    s.wait_for_timeout(400)
    return Image.open(io.BytesIO(s.screenshot())).convert('RGB')


def _renk_farki(s, kesik):
    n = s.evaluate(NOKTA, kesik)
    im = _kare(s)
    # etiketin ve çizgisinin altındaki noktalar ölçülmez
    k = s.evaluate("() => { const e = document.querySelector('.an-tepe'); if "
                   "(!e) return null; const r = e.getBoundingClientRect(); "
                   "return [r.left, r.top, r.right, r.bottom]; }")
    n = [q for q in n if not k or not (k[0] - 4 < q['px'][0] < k[2] + 4
                                       and k[1] - 4 < q['px'][1] < k[3] + 4)]
    return n, [max(abs(a - b) for a, b in zip(im.getpixel(tuple(
        int(v) for v in q['px'])), q['renk'])) for q in n]


def test_renk_cubuktaki_renktir(kartli):
    """E1: yüzey ve kesik yüz, üç alan; en az 30 nokta, fark ≤ 6/255."""
    s, sayi = kartli, 0
    for alan in ('stress_thermal', 'stress_pressure', 'temperature'):
        s.click(f'.an-ust .hap [data-k={alan}]')
        n, f = _renk_farki(s, False)
        sayi += len(n)
        assert n and max(f) <= 6, (alan, sorted(f)[-5:])
    s.click('.an-ust .hap [data-k=stress_thermal]')
    s.click('.an-g3k [data-k=enine]')
    n, f = _renk_farki(s, True)
    sayi += len(n)
    assert n and max(f) <= 6, sorted(f)[-5:]
    assert sayi >= 30
    s.click('.an-g3k [data-k=yok]')


def test_en_yuksek_yer_isareti(kartli):
    """E2: işaret alanın en büyük düğümünde, etiketi aynı değer."""
    s = kartli
    o = s.evaluate("""() => { const s = HRMAAnaliz.gerilme, F = s.o.duzen,
      q = F.scalars[0], A = s.o.alan, v = A.skaler[q.id], X = A.dugum;
      const i = q.peak.node, p = s.kop.map(k => s.iz(new THREE.Vector3(X[i*3],
        X[i*3+1], X[i*3+2]).applyMatrix4(k.M)));
      const c = document.querySelector('.an-tepe circle');
      return {deger: v[i], isaret: [+c.getAttribute('cx'),
        +c.getAttribute('cy')], p, ad: document.querySelector(
        '.an-tepe text').textContent}; }""")
    uzak = min(((a - o['isaret'][0]) ** 2 + (b - o['isaret'][1]) ** 2) ** .5
               for a, b, _ in o['p'])
    assert uzak <= 3
    assert str(round(o['deger'])) in o['ad']


def test_imlec_cizilen_degeri_okur(kartli):
    """E3: okuma, o noktadaki düğüm aradeğeridir (≤ %1)."""
    s = kartli
    for kip in ('yok', 'enine'):
        s.click(f'.an-g3k [data-k={kip}]')
        s.wait_for_timeout(300)
        n = s.evaluate(NOKTA, kip == 'enine')[::12]
        assert n
        for q in n:
            s.mouse.move(*q['px'])
            s.wait_for_timeout(60)
            m = s.locator('.an-oku').inner_text()
            assert float(re.search(r'([\d,]+) MPa', m)[1].replace(
                ',', '.')) == pytest.approx(q['w'], rel=0.01, abs=1.5)
    s.click('.an-g3k [data-k=yok]')


def test_kesit_alani_kapatir(kartli):
    """Kesik yüzün alanı, dörtyüzlülerin düzlemle kesişim alanıdır: prizmatik
    kesitte enine kesit alanı = parçanın hacmi / boyu."""
    o = kartli.evaluate("""() => { const s = HRMAAnaliz.gerilme, A = s.o.alan;
      s.kipYap('enine'); let a = 0; const alan = p => { let q = 0; for (let i = 0;
        i < p.length; i += 9) { const u = [0,1,2].map(j => p[i+3+j]-p[i+j]), w =
        [0,1,2].map(j => p[i+6+j]-p[i+j]); q += .5 * Math.hypot(u[1]*w[2]-u[2]*w[1],
        u[2]*w[0]-u[0]*w[2], u[0]*w[1]-u[1]*w[0]); } return q; };
      s.kesG.children.forEach(m => { a += alan(m.geometry.attributes.position.array); });
      let V = 0, z = 0; const X = A.dugum, E = A.eleman; for (let i = 2; i < X.length; i += 3)
        z = Math.max(z, X[i]); for (let e = 0; e < E.length; e += 10) { const P = [0,1,2,3].map(
        i => [0,1,2].map(j => X[E[e+i]*3+j])), [u,v,w] = [1,2,3].map(i => P[i].map((q,j) => q-P[0][j]));
        V += Math.abs(u[0]*(v[1]*w[2]-v[2]*w[1]) - u[1]*(v[0]*w[2]-v[2]*w[0]) + u[2]*(v[0]*w[1]-v[1]*w[0])) / 6; }
      s.kipYap('yok'); return [a / s.kop.length, V / z]; }""")
    assert o[0] == pytest.approx(o[1], rel=0.01)


def test_kesit_degeri_dugum_aradegeridir(kartli):
    """E3: doğrusal bir alan kesilince kesik yüzün her köşesi o alanın tam
    değerini taşır (kesişim noktası ve değeri aynı oranla kurulur)."""
    o = kartli.evaluate("""async () => {
      const {kesit} = await import('/static/ui/js/analiz/gerilme3b.js'), A = HRMAAnaliz.gerilme.o.alan;
      const f = (x, y, z) => 3 * x - 2 * y + 5 * z + 7, X = A.dugum, v = new Float32Array(X.length / 3);
      for (let i = 0; i < v.length; i++) v[i] = f(X[i*3], X[i*3+1], X[i*3+2]);
      let zu = 0; for (let i = 2; i < X.length; i += 3) zu = Math.max(zu, X[i]);
      const k = kesit(A, v, [0, 0, 1], zu * .37), h = []; let duz = 0;
      for (let i = 0; i < k.v.length; i++) { h.push(Math.abs(k.v[i] - f(k.p[i*3], k.p[i*3+1], k.p[i*3+2])));
        duz = Math.max(duz, Math.abs(k.p[i*3+2] - zu * .37)); }
      return [h.length, Math.max(...h), duz, zu]; }""")
    assert o[0] > 300 and o[1] < 5e-4 * abs(5 * o[3]) and o[2] < 1e-4 * o[3], o


@pytest.fixture(scope='module')
def titresim(tarayici):
    if not GPU:
        pytest.skip('ekran kartlı tarayıcı yok')
    pytest.importorskip('gmsh')
    b, taban = tarayici
    g = _kartli_chrome(b)
    s = _ac(g, taban, 'solid', 'titresim')
    _kos(s, 'titresim')
    s.wait_for_function('() => !!HRMAAnaliz.titresim', timeout=60000)
    yield s
    assert s.hatalar == []
    g.close()


def test_titresim_yalniz_bant_ve_etiket(titresim):
    """H4 (karar K16): bant, "doğrulanmamış", üç kip türü."""
    s = titresim
    assert s.locator('.an-huk h2').inner_text().startswith('Doğrulanmamış: ')
    for e in s.locator('.an-tit tbody tr').all():
        h = e.locator('td').all_inner_texts()
        assert re.match(r'(Eğilme|Eksenel|Burulma) \d$', h[0]), h
        assert h[-1] == 'doğrulanmamış' or 'bulunmadı' in h[-1]
    assert 'kabuk kipi listelenmedi' in s.locator('.an-tit').inner_text()


def test_kip_sekli_duragan_ve_abarti_yazili(titresim):
    """E4: iki kare arasında tek piksel değişmez; genlik katı yazılıdır."""
    from PIL import ImageChops
    s = titresim
    assert re.search(r'%6 kadarı \(\d+ mm\)', s.locator('.an-not')
                     .first.inner_text())
    a = _kare(s)
    s.wait_for_timeout(900)
    assert ImageChops.difference(a, _kare(s)).getbbox() is None
    # çizilen en büyük kaydırma yazılan değerdir
    boy = s.evaluate("""() => { const s = HRMAAnaliz.titresim, A = s.o.alan.dugum,
      B = s.konumlar(1); let m = 0; for (let i = 0; i < A.length; i += 3) m = Math.max(m,
      Math.hypot(B[i]-A[i], B[i+1]-A[i+1], B[i+2]-A[i+2])); return [m, s.o.sekil.boy]; }""")
    assert boy[0] == pytest.approx(boy[1], rel=1e-3)
    s.click('.an-ust [data-k=torsion_1]')
    s.wait_for_timeout(400)
    assert 'Burulma 1' in s.locator('.an-oku').inner_text()
    assert ImageChops.difference(a, _kare(s)).getbbox() is not None


def test_kip_sekli_dilim_siniri_surekli(titresim):
    """Çeyrek modelin dört kopyası simetri düzleminde birleşir: kaydırma
    işareti yanlışsa yırtık açılır."""
    s = titresim
    for k in ('bending_1', 'torsion_1', 'axial_1'):
        s.click(f'.an-ust [data-k={k}]')
        acik = s.evaluate("""() => { const s = HRMAAnaliz.titresim, A = s.o.alan.dugum,
          n = []; for (let i = 0; i < A.length; i += 3) if (Math.abs(A[i+2]) < 1e-3) n.push(i);
          const al = q => { const B = s.konumlar(q.s); return n.map(i => new THREE.Vector3(
            B[i], B[i+1], B[i+2]).applyMatrix4(q.M)); };
          const [a, b] = [s.kop[0], s.kop[1]].map(al); return [n.length, Math.max(
            ...a.map((p, i) => p.distanceTo(b[i])))]; }""")
        assert acik[0] > 20 and acik[1] < 1e-2, (k, acik)
