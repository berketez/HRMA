"""3B akış ekranı: dilimleme hesabı, haller, renk ve imleç, yerleşim.

Ölçütler: docs/scofield/raw/OH/V310/ekran-cfd3b/OLCUT.md (G8, G9, E1–E9).
Renk ve hizalama sınamaları ekran kartlı Chrome ister (yazılımsal WebGL makineyi
kilitler): yalnız macOS'ta ya da ``HRMA_TEST_GPU=1`` ile koşar.
"""
import io
import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

import pytest

from hrma import cfd_native
from tests.ui.test_ui_analiz_ekran import ORNEK, SABIR_S, YERLESIM, _hazir

KOK = Path(__file__).resolve().parents[2]
DILIM = KOK / 'hrma/static/ui/js/analiz/dilim.js'
CEKIRDEK = cfd_native.available('cfd')
GPU = sys.platform == 'darwin' or os.environ.get('HRMA_TEST_GPU') == '1'
BAYRAK = ['--headless=new', '--use-angle=metal', '--enable-gpu',
          '--ignore-gpu-blocklist']


# ------------------------------------------------ dilimleyici (Node, saf hesap)
def _node(tmp_path, betik):
    if not shutil.which('node'):
        pytest.skip('node kurulu değil')
    m = tmp_path / 'dilim.mjs'
    m.write_text(DILIM.read_text(encoding='utf-8'), encoding='utf-8')
    b = tmp_path / 'b.mjs'
    b.write_text(f"import * as D from {json.dumps(m.as_uri())};\n"
                 "const yaz = o => process.stdout.write(JSON.stringify(o));\n"
                 + betik, encoding='utf-8')
    c = subprocess.run(['node', str(b)], capture_output=True, text=True,
                       timeout=60)
    assert c.returncode == 0, c.stderr
    return json.loads(c.stdout)


ALAN = """
const ni = 21, nj = 9, z = [], r = [], R = [], d = {mach: [], pressure: [], temperature: []};
const y = x => 1 + .5 * (x - .4) * (x - .4);
for (let i = 0; i < ni; i++) { const x = i / (ni - 1); R.push(y(x)); z.push([]); r.push([]);
  for (const k in d) d[k].push([]);
  for (let j = 0; j < nj; j++) { const q = (j + .5) / nj * y(x); z[i].push(x); r[i].push(q);
    d.mach[i].push(x); d.pressure[i].push(2 * x + 1); d.temperature[i].push(5 - x); } }
const alan2 = k => { let s = 0; for (let i = 0; i < k.p.length; i += 9) { const a = k.p.slice(i, i + 9),
  u = [a[3]-a[0], a[4]-a[1], a[5]-a[2]], w = [a[6]-a[0], a[7]-a[1], a[8]-a[2]];
  s += .5 * Math.hypot(u[1]*w[2]-u[2]*w[1], u[2]*w[0]-u[0]*w[2], u[0]*w[1]-u[1]*w[0]); } return s; };
const B = D.donel({z, r, duvar: R, d}, 48);
"""


def test_dilim_alani_kapsar_ve_dogrusal_alani_tam_verir(tmp_path):
    y = _node(tmp_path, ALAN + """
const o = {};
for (const h of [0, .31, -.31]) { const k = D.kesit(B, {e: 2, d: h}); let m = 0;
  for (let i = 0; i < k.p.length; i += 3) m = Math.max(m, Math.abs(k.v[i] - k.p[i]),
    Math.abs(k.v[i + 1] - 2 * k.p[i] - 1), Math.abs(k.p[i + 2] - h)); o[h] = [alan2(k), m]; }
const q = D.kesit(B, {e: 0, d: .5}); o.enine = alan2(q);
o.oku = D.oku(D.kesit(B, {e: 2, d: 0}), 2, .37, -.2); o.dis = D.oku(D.kesit(B, {e: 2, d: 0}), 2, .37, 3);
yaz(o);""")
    n = 4000
    for h in ('0', '0.31', '-0.31'):
        tam = sum(2 * math.sqrt((1 + .5 * ((i + .5) / n - .4) ** 2) ** 2
                                - float(h) ** 2) / n for i in range(n))
        # 48 kenarlı kesit dairenin içindedir: alan en çok %0,3 eksik
        assert 0.996 * tam < y[h][0] <= tam * 1.0005, h
        assert y[h][1] < 1e-6, h
    R = 1 + .5 * .1 ** 2
    assert y['enine'] == pytest.approx(
        24 * R * R * math.sin(2 * math.pi / 48), rel=2e-3)
    assert y['oku'] == pytest.approx([.37, 1.74, 4.63], abs=1e-6)
    assert y['dis'] is None


def test_dilim_dondurulunce_tam_cevre_bosluksuz(tmp_path):
    """1/6 dilim altı kez: blok yüzünün tam üstünden geçen düzlem ne iki kez
    çizilir ne boşluk bırakır."""
    y = _node(tmp_path, """
const n = [4, 5, 9], xyz = [], v = [];
for (let i = 0; i < 4; i++) for (let j = 0; j < 5; j++) for (let k = 0; k < 9; k++) {
  const a = Math.PI / 3 * k / 8, r = j / 4; xyz.push(i, r * Math.cos(a), r * Math.sin(a)); v.push(i, r, 0); }
const T = D.cevir([{n, xyz: new Float32Array(xyz), v: new Float32Array(v), duvar: true}], 6);
const s = k => { let q = 0; for (let i = 0; i < k.p.length; i += 9) q += .5 * Math.abs(
  (k.p[i+3]-k.p[i])*(k.p[i+7]-k.p[i+1]) - (k.p[i+6]-k.p[i])*(k.p[i+4]-k.p[i+1])); return q; };
yaz([s(D.kesit(T, {e: 2, d: 0})), D.duvar(T).p.length / 9]);""")
    assert y[0] == pytest.approx(3 * 2, rel=1e-5)
    assert y[1] == 6 * 3 * 8 * 2


def test_ham_alan_bozuksa_cizilmez(tmp_path):
    y = _node(tmp_path, """
const b = {schema: 'hrma-cfd3d-field/1', dtype: 'float32-le', values: 48, wall_blocks: [0],
  blocks: [{shape: [2, 2, 2], offset: 0}]}, t = new Float32Array(48).map((_, i) => i).buffer, o = [];
const q = D.coz(t, b)[0]; o.push([...q.xyz.slice(0, 6)], [...q.v.slice(0, 6)], q.duvar);
for (const z of [[t.slice(4), b], [t, {...b, schema: 'x'}], [t, null]]) { try { D.coz(...z); o.push('çizdi'); }
  catch (e) { o.push('ret'); } } yaz(o);""")
    assert y == [[0, 8, 16, 1, 9, 17], [24, 32, 40, 25, 33, 41], True,
                 'ret', 'ret', 'ret']


# --------------------------------------------------------------------- tarayıcı
def _ac(b, taban, tur='solid', w=1440, h=900, dil='tr', sec='akis3b'):
    c = b.new_context(viewport={'width': w, 'height': h})
    c.add_init_script(f"localStorage.setItem('hrma_lang', '{dil}')")
    s = c.new_page()
    s.hatalar = []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.goto(f'{taban}/yeni/analiz?project={quote(ORNEK[tur])}#{sec}')
    _hazir(s)
    return s


def _kos(s, an='akis3b', **alan):
    for k, v in alan.items():
        e = s.locator(f'.an-al[data-f={k}] select, .an-al[data-f={k}] input')
        if e.evaluate('e => e.tagName') == 'SELECT':
            e.select_option(v)
        else:
            e.fill(v)
    s.click('[data-kos]')
    s.wait_for_function(
        'a => ["hata", "tamam", "bos"].includes(HRMAAnaliz.durum(a).hal)',
        arg=an, timeout=SABIR_S * 1000)
    assert s.evaluate('a => HRMAAnaliz.durum(a).neden || ""', an) == ''


@pytest.fixture(scope='module')
def sayfa(tarayici):
    """Katı örnek, 1/6 dilim, WebGL kapalı tarayıcı (haller ve yerleşim)."""
    if not CEKIRDEK:
        pytest.skip('hrma_cfd_native yüklü değil')
    s = _ac(*tarayici)
    _kos(s, level='coarse', domain='sector')
    yield s
    assert s.hatalar == []
    s.context.close()


#: Gerçek yanıtın bir alanı değiştirilerek kurulan haller.
HAL = {
    'yakinsamadi': """y => ({...y, status: 'not_converged', field: null,
        field_reason: 'not_converged', gate: null, reference_2d: undefined,
        convergence: {...y.convergence, converged: false, residual: 3e-3}})""",
    'bant': """y => ({...y, field: null, field_reason: 'outside_band',
        gate: {...y.gate, verdict: 'outside_band', rows: y.gate.rows.map(
          (r, i) => i ? r : {...r, difference: -.034, within_band: false})}})""",
    'kiyas': """y => ({...y, field: null, reference_2d: undefined,
        field_reason: 'reference_not_converged',
        gate: {verdict: 'not_evaluated', basis: 'residual_plateau'}})""",
    'baska': """y => ({...y, source_identity: {...y.source_identity,
        result_id: 'f'.repeat(64)}})""",
    'kimliksiz': """y => ({...y, source_identity: null})""",
}
KOY = """f => { const y = window.asil3b || (window.asil3b =
  HRMAAnaliz.durum('akis3b').y), z = (0, eval)('(' + f + ')')(y);
  if (y.bloklar) Object.defineProperty(z, 'bloklar', {value: y.bloklar});
  HRMAAnaliz.yanitKoy('akis3b', z); }"""
ASIL = 'y => ({...y})'


@pytest.mark.parametrize('hal,baslik,neden', [
    ('yakinsamadi', 'yakınsamadı', 'alan çizilmedi'),
    ('bant', 'Doğrulanmadı', 'banttan fazla'),
    ('kiyas', 'Doğrulanmadı', 'doğrulanamadığı'),
    ('baska', 'uyuşuyor', 'başka bir motorun'),
    ('kimliksiz', 'uyuşuyor', 'hangi motora')])
def test_gecmeyen_sonuc_cizilmez_nedeni_yazilir(sayfa, hal, baslik, neden):
    s = sayfa
    s.evaluate(KOY, HAL[hal])
    assert baslik in s.locator('.an-huk h2').inner_text()
    assert neden in s.locator('.an-gor .an-neden').inner_text()
    assert s.locator('.an-gor canvas, .an-3k, .an-ust .hap').count() == 0
    if hal in ('yakinsamadi', 'bant', 'kiyas'):
        assert s.locator('.an-huk i').get_attribute('data-ton') == 'uyari'
    if hal == 'yakinsamadi':           # yakınsamayan koşunun sayısı da yazılmaz
        assert s.locator('.an-alt:not([hidden]) svg, .an-kiy').count() == 0
        assert s.locator('.dortlu .yok').count() == 3
    if hal == 'bant':
        assert '−%3,40' in s.locator('.an-kiy tr.dis').inner_text()
    s.evaluate(KOY, ASIL)


def test_tablo_ve_sayilar_yanittan(sayfa):
    s = sayfa
    s.evaluate(KOY, ASIL)
    y = s.evaluate('() => { const {motor, ...y} = HRMAAnaliz.durum("akis3b").y;'
                   'return y; }')
    tr = lambda v, d: f'{v:.{d}f}'.replace('.', ',')      # noqa: E731
    m = s.locator('.dortlu .dg').all_inner_texts()
    assert m[0].split()[0] == tr(y['thrust_vacuum_n'], 0)
    assert m[1].split()[0] == tr(y['mass_flow_kg_s'], 3)
    assert m[2].strip() == tr(y['stations']['mach'][-1], 2)
    satir = s.locator('.an-kiy tbody tr').all_inner_texts()
    assert len(satir) == 4
    for r, t in zip(y['gate']['rows'], satir):
        assert tr(abs(100 * r['difference']), 2) in t
        assert tr(100 * r['band'], 1) in t
    assert y['source_identity']['result_id'] == s.evaluate(
        'window.currentResults.identity.result_id')


def test_isi_akisi_gosterilmez_notu_var(sayfa):
    s = sayfa
    s.evaluate(KOY, ASIL)
    s.click('.an-ay > summary')
    s.wait_for_selector('.an-ay section')
    m = s.locator('.an-ay').inner_text()
    assert 'Cidar ısı akısı' in m and 'Gösterilmez' in m
    assert 'MW/m²' not in s.locator('#ekran').inner_text()
    assert not s.evaluate('/ui\\.az\\.[a-z0-9]/i.test(document.body.innerText)')


#: Sürtünmeli koşunun sunucu yanıtı (örnek sıvı, kaba dilim: y⁺ 38,7).
VISKOZ = """y => ({...y, model: 'viscous', friction_axial_n: null,
    friction_withheld: {code: 'wall_not_resolved', limit: 1, y_plus: 38.7},
    wall: {...y.wall, shear_pa: null, y_plus_max: 38.7},
    gate: {...y.gate, rows: y.gate.rows.map((r, i) => i !== 1 ? r :
      {...r, name: 'thrust_plus_friction', value_3d: null, value_2d: null})}})"""


def test_viskoz_kosuda_cozulmemis_surtunme_yerine_neden(sayfa):
    """Y5: y⁺ sınırın üstündeyse sürtünme sayısı, eğrisi ve toplamı yok."""
    s = sayfa
    s.evaluate(KOY, VISKOZ)
    alt = s.locator('.dortlu').inner_text()
    assert 'cidar sürtünmesini çözmez' in alt and ' N alır' not in alt
    satir = s.locator('.an-kiy tbody tr').all_inner_texts()
    assert 'sürtünme kuvveti' in satir[1] and 'kN' not in satir[1]
    s.click('.an-ay > summary')
    s.wait_for_selector('.an-ay section')
    m = s.locator('.an-ay').inner_text()
    assert '38,7' in m and 'bu yüzden verilmez' in m and 'kPa' not in m
    assert not s.evaluate('/ui\\.az\\.[a-z0-9]/i.test(document.body.innerText)')
    s.evaluate(KOY, ASIL)


@pytest.mark.parametrize('dil', ['tr', 'en'])
@pytest.mark.parametrize('w,h', [(1440, 900), (1280, 800), (720, 1000)])
def test_yerlesim(sayfa, dil, w, h):
    """E6: üç genişlik, iki dil; sonuç, ayrıntı ve dört olumsuz hâl."""
    s, kusur = sayfa, []
    s.set_viewport_size({'width': w, 'height': h})
    s.evaluate('d => I18N.setLang(d)', dil)
    s.wait_for_timeout(300)
    for ad, f in [('asil', ASIL)] + list(HAL.items()):
        s.evaluate(KOY, f)
        for acik in (False, True):
            if acik:
                s.click('.an-ay > summary')
            for kay in (0, 700, 5000):
                s.evaluate('y => { const p = document.querySelector(".pano");'
                           'p.scrollTop = y; scrollTo(0, y); }', kay)
                s.wait_for_timeout(120)
                o = s.evaluate(YERLESIM)
                if o['tasma'] > 0 or o['kucuk'] or o['ust']:
                    kusur.append((ad, acik, kay, o))
    s.set_viewport_size({'width': 1440, 'height': 900})
    s.evaluate('() => I18N.setLang("tr")')
    s.wait_for_timeout(200)
    s.evaluate(KOY, ASIL)
    assert not kusur, json.dumps(kusur, ensure_ascii=False)[:3000]


def test_cekirdek_yoksa_analiz_nedenini_yazar(tarayici):
    """G7: ekran açılır, öbür analizler çalışır, 3B akış nedenini söyler."""
    b, taban = tarayici
    c = b.new_context()
    c.add_init_script("localStorage.setItem('hrma_lang', 'tr')")
    s = c.new_page()
    s.route('**/api/analysis-jobs/capabilities', lambda r: r.fulfill(
        status=200, content_type='application/json',
        body='{"flow3d": {"available": false, "code": "native_core_missing"}}'))
    s.goto(f'{taban}/yeni/analiz?project={quote(ORNEK["solid"])}#akis3b')
    _hazir(s)
    assert 'yerel 3B çözücü yüklü değil' in s.locator('.an-neden').inner_text()
    assert s.locator('[data-kos]').count() == 0
    s.click('.kenar [data-an=cfd]')
    assert s.locator('[data-kos]').is_visible()
    c.close()


# --------------------------------------------------------- ekran kartlı sınamalar
@pytest.fixture(scope='module')
def kartli(tarayici):
    if not GPU:
        pytest.skip('ekran kartlı tarayıcı yok')
    if not CEKIRDEK:
        pytest.skip('hrma_cfd_native yüklü değil')
    b, taban = tarayici
    g = _kartli_chrome(b)
    s = _ac(g, taban, 'liquid')
    _kos(s, level='coarse', domain='full')
    s.wait_for_function('() => !!HRMAAnaliz.sahne3b', timeout=120000)
    s.wait_for_timeout(600)
    yield s
    assert s.hatalar == []
    g.close()


def _kartli_chrome(b):
    from tests.ui.conftest import CHROME
    return b.browser_type.launch(executable_path=CHROME, headless=False,
                                 args=BAYRAK)


NOKTA = """async () => {
  const {renk} = await import('/static/ui/js/analiz/alan.js'), s = HRMAAnaliz.sahne3b;
  const A = s.o.A(), p = s.k.p, v = s.k.v, o = [], K = s.el.getBoundingClientRect();
  const X = [], ek = (x, y) => X.push([x, y]);
  for (const t of [.08, .3, .45, .6, .75, .9]) for (const q of [-.55, 0, .4]) {
    const x = s.xa + (s.xz - s.xa) * t; ek(x, q); }
  const {oku} = await import('/static/ui/js/analiz/dilim.js');
  for (const [x, q] of X) { let r = 0; for (let i = 0; i < p.length; i += 3)
      if (Math.abs(p[i] - x) < 6) r = Math.max(r, p[i + 1]);
    const y = q * r * .8, w = oku(s.k, 2, x, y); if (!w) continue;
    const e = s.iz(x, y, s.d), f = (w[A.c] - A.min) / (A.max - A.min);
    o.push({px: [K.left + e[0], K.top + e[1]], renk: renk(A.rampa, f), w}); }
  return o; }"""


def test_sahnedeki_renk_cubuktaki_renktir(kartli):
    """E2: ton eğrisi, ışık ve gölge alan rengini değiştirmez."""
    from PIL import Image
    s = kartli
    for alan in ('mach', 'pressure', 'temperature'):
        s.click(f'.an-ust .hap [data-k={alan}]')
        s.mouse.move(5, 5)
        s.wait_for_timeout(400)
        n = s.evaluate(NOKTA)
        assert len(n) >= 12
        im = Image.open(io.BytesIO(s.screenshot())).convert('RGB')
        fark = [max(abs(a - b) for a, b in zip(
            im.getpixel(tuple(round(q) for q in k['px'])), k['renk']))
            for k in n]
        assert max(fark) <= 6, (alan, fark)
    s.click('.an-ust .hap [data-k=mach]')


def test_imlec_cizilen_degeri_okur(kartli):
    """E3: okuma, kesitin o noktadaki değeridir."""
    s = kartli
    s.wait_for_timeout(300)
    for k in s.evaluate(NOKTA)[::4]:
        s.mouse.move(*k['px'])
        m = s.locator('.an-oku').inner_text()
        mach = float(m.split('Mach ')[1].split()[0].replace(',', '.'))
        assert mach == pytest.approx(k['w'][0], abs=.03), (m, k)
        assert 'bar' in m and 'K' in m


def test_alan_motorun_icindedir(kartli):
    """E4: boğaz CAD boğazında, cidar CAD konturunda (≤ 0,5 mm)."""
    x, r = kartli.evaluate("""() => { const s = HRMAAnaliz.sahne3b, k = s.m.kontur;
      let b = [0, 1e9], m = 0; for (const q of s.b) { if (!q.duvar) continue; const [ni, nj, nk] = q.n;
        for (let i = 0; i < ni; i++) { const o = ((i * nj + nj - 1) * nk) * 3, x = q.xyz[o],
          r = Math.hypot(q.xyz[o + 1], q.xyz[o + 2]); if (r < b[1]) b = [x, r];
          let c = 1; while (c < k.length - 1 && k[c][0] < x) c++; const p = k[c - 1], w = k[c];
          m = Math.max(m, Math.abs(r - p[1] - (w[1] - p[1]) * (x - p[0]) / (w[0] - p[0]))); } }
      return [Math.abs(b[0] - s.m.xb), m]; }""")
    assert x <= 0.5 and r <= 0.5


def test_kesit_surgusu_ve_enine_kesit(kartli):
    s = kartli
    g = s.locator('.an-3k input')
    g.evaluate('e => { e.value = 200; e.dispatchEvent(new Event("input")); }')
    d = s.evaluate('HRMAAnaliz.sahne3b.d')
    assert d > 10 and s.evaluate('HRMAAnaliz.sahne3b.m.duzlem.constant') == \
        pytest.approx(d)
    assert s.locator('.an-3k .an-sur b').inner_text() == \
        f'{d:.1f} mm'.replace('.', ',')
    s.click('.an-3k [data-k=enine]')
    g.evaluate('e => { e.value = 900; e.dispatchEvent(new Event("input")); }')
    x, bog = s.evaluate('[HRMAAnaliz.sahne3b.xs, HRMAAnaliz.sahne3b.m.xb]')
    assert f'{x - bog:.1f} mm'.replace('.', ',') == \
        s.locator('.an-3k .an-sur b').inner_text()
    assert 'Mach' in s.locator('.an-alt .oku').inner_text()
    s.click('.an-3k [data-k=boyuna]')


def test_cfd_alani_3b_sahnede(kartli):
    """E5: 2B alan aynı motorda; viskozsuz koşuda sürtünme grafiği yok."""
    s = kartli
    s.click('.kenar [data-an=cfd]')
    _kos(s, 'cfd')
    s.evaluate('() => { HRMAAnaliz.sahne3b = null; }')
    s.click('[data-uc3]')
    s.wait_for_function('() => !!HRMAAnaliz.sahne3b', timeout=60000)
    M = s.evaluate('HRMAAnaliz.durum("cfd").y.cfd.field.mach')
    A = s.evaluate('(() => { const a = HRMAAnaliz.sahne3b.o.A();'
                   'return [a.min, a.max]; })()')
    d = [v for q in M for v in q]
    assert A == pytest.approx([min(d), max(d)], rel=1e-6)
    assert s.locator('.an-kiy[data-viskoz]').count() == 0
    s.click('[data-uc3]')
    assert s.locator('.an-sahne canvas').count() == 1
