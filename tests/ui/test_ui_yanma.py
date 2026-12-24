"""Yanma ekranı gerçek tarayıcıda: etiket, örtü, örnek, renk, alev, yerleşim.

Ölçütler: docs/scofield/raw/OH/V310/ekran-yanma/OLCUT.md (E1–E11). Yerel çekirdek
istemez: alan kayıtlı koşudan (``/api/combustion-jobs/samples``) alınır, sonuç
gövdesi ondan kurulur; koşu yolu yönlendirilmiş isteklerle sürülür.
"""
import copy
import json
import re
import urllib.request
from pathlib import Path

import numpy as np
import pytest

from tests.ui.test_ui_analiz_ekran import HESAP, SABIR_S, YERLESIM, _hazir

KOK = Path(__file__).resolve().parents[2]
JS = KOK / 'hrma/static/ui/js/analiz/yanma.js'
SOZLUK = KOK / 'hrma/static/ui/i18n/i18n_ui_yanma.js'
#: Analiz sayfası bu sözlüğü yanmanınkinden önce yükler (analiz.html); yanma
#: ekranı iki sözlüğün anahtarlarını da kullanabilir.
ORTAK_SOZLUK = KOK / 'hrma/static/ui/i18n/i18n_ui_analiz.js'
UC = '/api/combustion-jobs'


# ------------------------------------------------------------- veri ve sayfa
def _al(url, govde=None):
    istek = urllib.request.Request(
        url, None if govde is None else json.dumps(govde).encode(),
        {'Content-Type': 'application/json'})
    with urllib.request.urlopen(istek, timeout=SABIR_S) as r:
        return json.loads(r.read())


@pytest.fixture(scope='module')
def motorlar(tarayici):
    """Örnek motorların gerçek hesap yanıtı (``HRMAAnaliz.motorKoy`` biçimi)."""
    _, taban = tarayici
    cikti = {}
    for tur in HESAP:
        govde = json.loads((KOK / f'tests/ui/veri/govde_{tur}.json').read_text(
            encoding='utf-8'))
        cikti[tur] = {'tur': tur, 'ad': 'Sınama', 'govde': govde, 'zaman': 1.7e12,
                      'sonuc': _al(taban + HESAP[tur], govde)}
    return cikti


@pytest.fixture(scope='module')
def ornekler(tarayici):
    _, taban = tarayici
    return {v: _al(f'{taban}{UC}/samples/{v}')
            for v in ('hybrid_port', 'reference_element')}


def _sonuc(ornek, kimlik=None):
    """Kayıtlı alandan yakınsamış koşu yanıtı (sınama gövdesi)."""
    o = copy.deepcopy(ornek)
    a, port = o['field'], o['case'] == 'hybrid_port'
    zn = np.array(a['z_nodes_m'])
    z = (.5 * (zn[1:] + zn[:-1])).tolist()
    y = {'schema': o['schema'], 'case': o['case'], 'level': 'coarse',
         'status': 'converged', 'maturity': 'preliminary',
         'inputs': o['inputs'], 'grid': o['grid'], 'steps': 4321,
         'validation': o['validation'], 'source_identity': kimlik,
         'mechanism': {**o['mechanism'], 'sources': [
             {'id': 'GRI30', 'text': 'x'},
             {'id': 'YENI', 'text': '<img src=x onerror=window.kotu=1>'}]},
         'assumptions': ['no_radiation', 'axisymmetric'],
         'not_modelled': ['soot'],
         'regression': {'published': False} if port else None,
         'start': {'kind': 'saved_run', 'record': 'k.npz'},
         'closure': {
             'mass': {'value': 4e-4, 'limit': .01, 'met': True},
             'element': {'value': -5e-3, 'limit': .01, 'met': True,
                         'element': 'C'},
             'energy': {'value': 1e-3, 'limit': .02, 'met': True},
             'wall_heat_drift': {'value': 1e-3, 'limit': .02, 'met': True}},
         'history_columns': ['step', 'residual', 'mass', 'element', 'energy',
                             'wall_heat_w_m2'],
         'history': [[200 * (i + 1), 1 / (i + 1), -.2 / (i + 1), .5 / (i + 1),
                      .1 / (i + 1), 5e5] for i in range(20)],
         'temperature': {'peak_k': 3489.0, 'equilibrium_peak_k': 3551.0},
         'wall': {'z_m': z, 'heat_flux_w_m2': [6e5] * len(z),
                  'mean_heat_flux_w_m2': 591234.0},
         'flame': {'z_m': [.002, .309],
                   'wall_distance_m': {'first': 3e-4, 'middle': 4.2e-3,
                                       'largest': 6e-3}},
         'timing_s': {'total': 123.0}}
    if not port:
        y['wall']['experiment'] = {'z_m': z, 'mean_ratio': 1.66,
                                   'heat_flux_w_m2': [3.6e6] * len(z)}
    a.pop('sample')
    return y, a


def _bozuk(y, a):
    y, a = copy.deepcopy(y), dict(a, converged=False)
    y.update(status='not_converged', temperature=None, wall=None, flame=None)
    y['closure']['element'].update(value=-.31, met=False)
    return y, a


def _ac(tarayici, motor, w=1440, h=900, dil='tr'):
    b, taban = tarayici
    c = b.new_context(viewport={'width': w, 'height': h})
    c.add_init_script(f"localStorage.setItem('hrma_lang', '{dil}')")
    s = c.new_page()
    s.hatalar = []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.goto(taban + '/yeni/analiz#yanma')
    _hazir(s)
    s.evaluate('k => { window.__k = k; HRMAAnaliz.motorKoy(k); }', motor)
    return s


def _koy(s, y, a, baska=False):
    s.evaluate("""async ([y, a, baska]) => {
      const I = await import('/static/ui/js/analiz/is.js'), k = I.kimlik(window.__k);
      if (y.case === 'hybrid_port') y.source_identity = baska
        ? {...k, result_id: 'f'.repeat(64)} : k;
      Object.assign(y, {motor: window.__k, alan: a});
      HRMAAnaliz.yanitKoy('yanma', y); }""", [y, a, baska])
    s.wait_for_timeout(250)


METIN = "document.querySelector('.pano').innerText"
ETIKET = {'tr': 'Ön çalışma', 'en': 'Preliminary'}


@pytest.fixture()
def hibrit(tarayici, motorlar, ornekler):
    s = _ac(tarayici, motorlar['hybrid'])
    yield s, _sonuc(ornekler['hybrid_port'])
    assert s.hatalar == []
    s.context.close()


# ------------------------------------------------------------------- E1–E4, E11
@pytest.mark.parametrize('dil', ['tr', 'en'])
def test_on_calisma_etiketi_her_halde(tarayici, motorlar, ornekler, dil):
    s = _ac(tarayici, motorlar['hybrid'], dil=dil)
    etiket = lambda: s.locator('.an-huk .ya-etk:visible')       # noqa: E731
    haller = [lambda: None,
              lambda: _koy(s, *_sonuc(ornekler['hybrid_port'])),
              lambda: _koy(s, *_bozuk(*_sonuc(ornekler['hybrid_port']))),
              lambda: _koy(s, *_sonuc(ornekler['reference_element'])),
              lambda: s.click('[data-ornek]'),
              lambda: s.click('[data-ornek]'),
              lambda: s.evaluate("""() => { Object.assign(HRMAAnaliz.durum('yanma'),
                {hal: 'hata', neden: 'x'}); HRMAAnaliz.git('yanma'); }""")]
    for i, f in enumerate(haller):
        f()
        s.wait_for_timeout(150)
        assert etiket().count() == 1, i
        assert etiket().inner_text() == ETIKET[dil], i
    assert s.hatalar == []
    s.context.close()


def test_gerileme_hizi_yok_nedeni_ve_yasasi_var(hibrit, motorlar):
    s, (y, a) = hibrit
    _koy(s, y, a)
    m = s.evaluate(METIN)
    r = motorlar['hybrid']['sonuc']
    assert 'Gerileme hızı gösterilmez' in m
    assert 'deney yasasından gelir' in m and '6,399·10⁻⁵' in m and '0,554' in m
    assert not re.search(r'\d\s*mm/s', m)
    for ad in ('regression_rate', 'regression_rate_avg'):
        v = f"{1e3 * r['motor'][ad]:.2f}".replace('.', ',')
        assert v not in m, ad


def test_yakinsamayan_alan_ortulu_sayisiz(hibrit):
    s, (y, a) = hibrit
    _koy(s, *_bozuk(y, a))
    o = s.locator('.ya-ortu')
    assert o.inner_text() == 'Yakınsamadı: bu alan sonuç değildir'
    k, t = o.bounding_box(), s.locator('.ya-sahne').bounding_box()
    assert t['x'] < k['x'] and k['x'] + k['width'] < t['x'] + t['width']
    assert s.locator('.ya-alev').count() == 0
    assert s.locator('.ya-sahne pattern').count() == 1
    assert s.locator('.dortlu .yok').count() == 3
    m = s.locator('.dortlu').inner_text() + s.locator('.ya-kiy').inner_text()
    assert '3489' not in m and '0,59' not in m      # renk çubuğu ölçektir
    assert 'Sınır dışında: öğe dengesi' in s.locator('h2').first.inner_text()
    _koy(s, y, a)
    assert s.locator('.ya-ortu').count() == 0


def test_kayitli_ornek_ayri_ve_karismaz(hibrit):
    s, (y, a) = hibrit
    _koy(s, y, dict(a, step=77))
    once = s.evaluate("(window.__y = HRMAAnaliz.durum('yanma').y).steps")
    s.click('[data-ornek]')
    s.wait_for_selector('.ya-ornek canvas')
    assert s.locator('h2').first.inner_text().startswith(
        'Örnek sonuç, motorunuz değil')
    assert 'motorunuz değil' in s.locator('.ya-bant').inner_text()
    assert s.locator('.an-form').count() == 0
    m = s.evaluate(METIN)
    assert '4321' not in m                          # motorun sonucu görünmez
    assert s.evaluate("HRMAAnaliz.durum('yanma').y === window.__y")
    s.click('[data-ornek]')
    assert s.locator('.ya-ornek').count() == 0
    assert once == 4321 and '4321' in s.evaluate(METIN)
    # motor değişince örnek kapanır
    s.click('[data-ornek]')
    s.evaluate('HRMAAnaliz.motorKoy(window.__k)')
    assert s.locator('.ya-ornek').count() == 0


def test_baska_motorun_sonucu_cizilmez(hibrit):
    s, (y, a) = hibrit
    _koy(s, y, a, baska=True)
    assert s.locator('.an-gov canvas').count() == 0
    assert 'başka bir motor' in s.evaluate(METIN)
    assert s.locator('.ya-isi').is_hidden()


def test_sivi_ve_kati_motor_nedenini_yazar(tarayici, motorlar, ornekler):
    s = _ac(tarayici, motorlar['liquid'])
    assert 'sıvı püskürtme' in s.locator('.an-neden').inner_text()
    assert s.locator('#anf_yanma_case option').count() == 1
    _koy(s, *_sonuc(ornekler['reference_element']))
    assert s.locator('.ya-sahne canvas').count() == 1
    m = s.evaluate(METIN)
    assert 'motorunuz değildir' in m and 'ölçülen ortalamanın 1,66 katı' in m
    s.evaluate('k => HRMAAnaliz.motorKoy(k)', motorlar['solid'])
    assert s.locator('[data-kos]').count() == 0
    assert 'Katı motorda yanma' in s.locator('.an-neden').inner_text()
    assert s.hatalar == []
    s.context.close()


# ----------------------------------------------------------------- E5, E6: çizim
def _rampa(s):
    r = s.locator('.an-cub i').evaluate('e => e.style.background')
    return np.array([[int(v) for v in m] for m in
                     re.findall(r'rgb\((\d+), (\d+), (\d+)\)', r)], float)


@pytest.mark.parametrize('alan', ['temperature_k', 'fuel', 'oxidizer',
                                  'products'])
def test_boyanan_renk_cubukla_ayni(hibrit, alan):
    s, (y, a) = hibrit
    _koy(s, y, a)
    s.click(f'.an-ust [data-k={alan}]')
    s.click('.an-ust [data-k=yakin]')
    v = np.array(a[alan])
    lo, hi = (v.min(), v.max()) if alan == 'temperature_k' else (0., v.max())
    R = _rampa(s)
    zn, e = np.array(a['z_nodes_m']), np.array(a['eta_nodes'])
    W = a['wall_radius_nodes_m'][0]
    zc, y_mm = .5 * (zn[1:] + zn[:-1]), (1 - .5 * (e[1:] + e[:-1])) * W
    # eksen yazılarından ölçek: sahnenin kendi yayınladığı çerçeve
    d = s.evaluate("""() => { const q = document.querySelector('.ya-sahne clipPath rect'),
      c = document.querySelector('.ya-sahne canvas'); return [...['x', 'y', 'width',
      'height'].map(k => +q.getAttribute(k)), c.width / c.clientWidth]; }""")
    ticks = s.evaluate("""() => [...document.querySelectorAll('.ya-sahne text')]
      .filter(t => t.getAttribute('text-anchor') === 'end' && /^[\\d,]+$/.test(t.textContent))
      .map(t => [parseFloat(t.textContent.replace(',', '.')), +t.getAttribute('y') - 4])""")
    (t0, p0), (t1, p1) = ticks[0], ticks[-1]
    ky = (p1 - p0) / (t1 - t0) * 1e3                       # px/m
    fark, n = 0., 0
    for i in range(1, len(zc) - 1, 2):
        for j in range(4, len(y_mm), 3):
            X = d[0] + zc[i] / zn[-1] * d[2]
            Y = p0 + y_mm[j] * ky
            if Y > d[1] + d[3] - 3 or y_mm[j] < 2 * (1 - e[-2]) * W:
                continue
            p = s.evaluate("""([x, y]) => [...document.querySelector('.ya-sahne canvas')
              .getContext('2d').getImageData(x, y, 1, 1).data]""",
                           [int(X * d[4]), int(Y * d[4])])
            # piksel merkezindeki değer: komşu hücrelerle doğrusal
            yy = ((int(Y * d[4]) + .5) / d[4] - p0) / ky
            zz = ((int(X * d[4]) + .5) / d[4] - d[0]) / d[2] * zn[-1]
            f = [np.interp(yy, y_mm[::-1], v[q][::-1]) for q in range(len(zc))]
            u = (np.interp(zz, zc, f) - lo) / (hi - lo) * (len(R) - 1)
            bek = [np.interp(u, range(len(R)), R[:, k]) for k in range(3)]
            fark, n = max(fark, np.abs(np.array(p[:3]) - bek).max()), n + 1
    assert n >= 30
    assert fark <= 6, fark


def test_alev_cizgisi_dogru_yerde(hibrit):
    s, (y, a) = hibrit
    _koy(s, y, a)
    s.click('.an-ust [data-k=tam]')
    yol = s.locator('.ya-alev').get_attribute('d')
    d = s.evaluate("""() => { const q = document.querySelector('.ya-sahne clipPath rect');
      return ['x', 'y', 'width', 'height'].map(k => +q.getAttribute(k)); }""")
    P = np.array(re.findall(r'[ML]([\d.]+) ([\d.]+)', yol), float)
    Z, zn = np.array(a['mixture_fraction']), np.array(a['z_nodes_m'])
    e, W = np.array(a['eta_nodes']), a['wall_radius_nodes_m'][0]
    rc, zs = .5 * (e[1:] + e[:-1]) * W, a['stoichiometric_mixture_fraction']
    n = 0
    for i, z in enumerate(.5 * (zn[1:] + zn[:-1])):
        k = int(np.argmax(Z[i] > zs))
        if not k:
            continue
        r = np.interp(zs, Z[i][k - 1:k + 1], rc[k - 1:k + 1])
        X, Y = d[0] + z / zn[-1] * d[2], d[1] + (W - r) / W * d[3]
        q = P[np.abs(P[:, 0] - X) < .1]
        assert len(q), z
        assert np.abs(q[:, 1] - Y).min() <= 1.0, z
        n += 1
    assert n >= 15


def test_imlec_yayimlanan_hucre_degerini_okur(hibrit):
    s, (y, a) = hibrit
    _koy(s, y, a)
    k = s.locator('.ya-sahne').bounding_box()
    s.mouse.move(k['x'] + k['width'] * .6, k['y'] + k['height'] * .5)
    m = s.locator('.an-oku').inner_text()
    T = int(re.search(r'Sıcaklık (\d+) K', m).group(1))
    assert np.abs(np.round(np.array(a['temperature_k'])) - T).min() == 0
    assert 'duvardan' in m


# ----------------------------------------------------------------- koşu yolu
def _yonlendir(s, y, a, son='done', bekle=2):
    """Sunucu yerine: iki yoklama koşuyor (ara alanlı), sonra ``son``."""
    k = {'govde': None, 'yok': 0, 'iptal': 0}

    def yanit(r):
        yol = r.request.url.split(UC)[1]
        ver = lambda g, kod=200: r.fulfill(                     # noqa: E731
            status=kod, content_type='application/json', body=json.dumps(g))
        if r.request.method == 'POST' and not yol:
            k['govde'] = json.loads(r.request.post_data)
            ver({'job_id': 'q', 'poll_url': UC + '/q', 'cancel_url':
                 UC + '/q/cancel', 'result_url': UC + '/q/result',
                 'field_url': UC + '/q/field'}, 202)
        elif yol.endswith('/cancel'):
            k['iptal'] += 1
            ver({})
        elif yol.endswith('/result'):
            ver(y)
        elif yol.endswith('/field'):
            bitti = k['yok'] > bekle
            ver(dict(a, final=bitti, converged=bitti and a['converged']))
        else:
            k['yok'] += 1
            durum = 'cancelled' if k['iptal'] else (
                son if k['yok'] > bekle else 'running')
            ver({'state': durum, 'progress': {
                'stage': 'solve', 'done': 200 * k['yok'], 'total': None,
                'detail': {'residual': 1.3, 'mass': -.0079, 'element': -.19,
                           'element_name': 'C', 'energy': .031,
                           'snapshot_step': 200 * k['yok']}}})
    s.route('**' + UC, yanit)
    s.route('**' + UC + '/**', yanit)
    return k


def test_kosu_ara_alan_ortulu_sonra_sonuc(hibrit, motorlar):
    s, (y, a) = hibrit
    m = motorlar['hybrid']['sonuc']['motor']
    s.evaluate("""async () => { const I = await import('/static/ui/js/analiz/is.js');
      window.__kim = I.kimlik(window.__k); }""")
    y['source_identity'] = s.evaluate('window.__kim')
    k = _yonlendir(s, y, a, bekle=8)
    s.click('[data-kos]')
    s.wait_for_selector('.ya-ara .ya-ortu')
    assert re.fullmatch(r'Ara sonuç, [\d\s]+\. adım: henüz yakınsamadı',
                        s.locator('.ya-ortu').inner_text())
    d = s.locator('.an-dur').inner_text()
    assert re.search(r'\d+\. adım, kalıntı 1,3', d) and '−%0,79' in d
    assert s.locator('.an-dur progress').is_hidden()        # toplam bilinmiyor
    t = s.locator('.ya-ara tbody tr')
    assert t.count() == 3 and 'dis' in t.nth(1).get_attribute('class')
    assert s.locator('.ya-etk').count() == 1
    s.wait_for_function("HRMAAnaliz.durum('yanma').hal === 'tamam'",
                        timeout=30000)
    assert s.locator('.ya-ortu').count() == 0
    g = k['govde']['request']
    assert g == {**g, 'case': 'hybrid_port', 'level': 'coarse', 'fuel': 'htpb',
                 'oxidizer': 'n2o', 'port_count': 1,
                 'chamber_pressure_pa': m['chamber_pressure'] * 1e5,
                 'port_diameter_m': m['port_diameter_initial'],
                 'grain_length_m': m['grain_length'],
                 'oxidizer_mass_flow_kg_s': m['mdot_ox'],
                 'oxidizer_inlet_temperature_k': 700}
    assert g['regression_law']['a_si'] == 6.399e-05
    assert k['govde']['source_identity'] == s.evaluate('window.__kim')


def test_durdur_sunucudaki_sureci_iptal_eder(hibrit):
    s, (y, a) = hibrit
    k = _yonlendir(s, y, a, bekle=10 ** 6)
    s.click('[data-kos]')
    s.wait_for_selector('.ya-ara .ya-ortu')
    s.click('[data-dur]')
    s.wait_for_function("HRMAAnaliz.durum('yanma').hal === 'bos'", timeout=9000)
    assert k['iptal'] >= 1
    assert s.locator('.an-gov canvas').count() == 0


@pytest.mark.parametrize('son,parca', [('crashed', 'sonuç bırakmadan'),
                                       ('timed_out', 'süre sınırını')])
def test_surec_olurse_neden_alan_yok(hibrit, son, parca):
    s, (y, a) = hibrit
    _yonlendir(s, y, a, son=son)
    s.click('[data-kos]')
    s.wait_for_function("HRMAAnaliz.durum('yanma').hal === 'hata'", timeout=9000)
    assert parca in s.locator('.an-neden').inner_text()
    assert s.locator('.an-gov canvas').count() == 0


def test_ret_metni_dilde(hibrit):
    s, _ = hibrit
    s.route('**' + UC, lambda r: r.fulfill(
        status=503, content_type='application/json',
        body='{"status":"error","error":"combustion_jobs_busy"}'))
    s.click('[data-kos]')
    s.wait_for_function("HRMAAnaliz.durum('yanma').hal === 'hata'", timeout=9000)
    assert 'Başka bir yanma koşusu sürüyor' in s.evaluate(METIN)


# ------------------------------------------------------------- E8: dil ve güven
def test_sozluk_iki_dilde_tam_ve_anahtarlar_tanimli():
    al = lambda t: re.findall(r'^\s+"(ui[^"]+)": "(.*)",?$', t, re.M)  # noqa: E731
    sayfa = (KOK / 'hrma/templates/ui/analiz.html').read_text(encoding='utf-8')
    E, T = {}, {}
    for yol in (ORTAK_SOZLUK, SOZLUK):
        assert f'/i18n/{yol.name}"' in sayfa, yol.name
        en, tr = yol.read_text(encoding='utf-8').split('        tr: {')
        e, t = dict(al(en)), dict(al(tr))
        assert len(al(en)) == len(e) and set(e) == set(t), yol.name
        assert not set(e) & set(E), 'aynı anahtar iki sözlükte'
        E.update(e)
        T.update(t)
    yer = lambda m: sorted(re.findall(r'\{\w+\}', m))           # noqa: E731
    assert [k for k in E if yer(E[k]) != yer(T[k])] == []
    kod = JS.read_text(encoding='utf-8')
    tam = set(re.findall(r"'(ui\.az\.(?:y\.|yanma)[\w.]*[a-zA-Z])'", kod))
    assert tam and tam <= set(E)
    on = set(re.findall(r"'(ui\.az\.y\.[\w.]*\.)'", kod))
    assert on and all(any(k.startswith(o) for k in E) for o in on)
    from hrma.cfd_native import reactive as rx
    for v in rx.CASES:
        for a in rx.ASSUMPTIONS[v]:
            assert f'ui.az.y.vs.{a}' in E
        for a in rx.NOT_MODELLED[v]:
            assert f'ui.az.y.md.{a}' in E


def test_yanittaki_isaretleme_metin_olarak_basilir(hibrit):
    s, (y, a) = hibrit
    _koy(s, y, a)
    s.click('.an-ay > summary')
    s.wait_for_timeout(200)
    assert '<img src=x' in s.evaluate(METIN)
    assert s.locator('.pano img').count() == 0
    assert not s.evaluate('!!window.kotu')


# ---------------------------------------------------------------- E7: yerleşim
@pytest.mark.parametrize('dil', ['tr', 'en'])
@pytest.mark.parametrize('w,h', [(1440, 900), (1280, 800), (720, 1000)])
def test_yerlesim(tarayici, motorlar, ornekler, dil, w, h):
    kusur = []

    def olc(s, ad):
        for y in (0, 420, 99999):
            s.evaluate("y => { document.querySelector('.pano').scrollTop = y; "
                       "scrollTo(0, y); }", y)
            s.wait_for_timeout(60)
            o = s.evaluate(YERLESIM)
            if o['tasma'] > 0 or o['kucuk'] or o['ust']:
                kusur.append((ad, y, o))
    for tur, vaka in (('hybrid', 'hybrid_port'),
                      ('liquid', 'reference_element')):
        s = _ac(tarayici, motorlar[tur], w=w, h=h, dil=dil)
        olc(s, tur + ' boş')
        y, a = _sonuc(ornekler[vaka])
        _koy(s, y, a)
        olc(s, tur + ' sonuç')
        s.click('.an-ay > summary')
        s.wait_for_timeout(200)
        olc(s, tur + ' ayrıntı')
        _koy(s, *_bozuk(y, a))
        olc(s, tur + ' yakınsamadı')
        s.click('[data-ornek]')
        s.wait_for_selector('.ya-ornek canvas')
        olc(s, tur + ' örnek')
        s.click('[data-ornek]')
        _yonlendir(s, y, a, bekle=10 ** 6)
        s.click('[data-kos]')
        s.wait_for_selector('.ya-ara .ya-ortu')
        olc(s, tur + ' koşuyor')
        assert s.hatalar == []
        s.context.close()
    assert not kusur, json.dumps(kusur, ensure_ascii=False)[:3000]
