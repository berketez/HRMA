"""Parametrik tarama ekranı (A31) gerçek tarayıcıda: katı, sıvı, iki değişken.

Yanıtlar gerçek sunucu işinden gelir (/api/parametric-sweeps); ekrandaki her
sayı o yanıtın alanıdır.
"""
import json
import shutil
import subprocess

import pytest

from tests.ui.conftest import KOK
from tests.ui.test_ui_analiz_ekran import YERLESIM, _analiz, kayit  # noqa: F401


def yaz(s, **alan):
    for ad, deger in alan.items():
        e = s.locator(f'.an-al[data-f={ad}] select, .an-al[data-f={ad}] input')
        if e.evaluate('e => e.tagName') == 'SELECT':
            e.select_option(deger)
        else:
            e.fill(deger)


def kos(s):
    s.click('[data-kos]')
    s.wait_for_function('() => HRMAAnaliz.durum("tarama").hal !== "kosuyor"',
                        timeout=300000)
    d = s.evaluate('() => { const d = HRMAAnaliz.durum("tarama");'
                   'return [d.hal, d.neden]; }')
    assert d[0] == 'tamam', d
    return s.evaluate('() => { const y = Object.assign({}, HRMAAnaliz.durum('
                      '"tarama").y); delete y.motorKaydi; return y; }')


def ac(tarayici, kayit, tur, **k):  # noqa: F811
    s, y = _analiz(tarayici, kayit, tur, **k)
    y.gecir = True
    s.click('.kenar [data-an=tarama]')
    return s


def tr(v, d):
    m = f'{abs(v):.{d}f}'.replace('.', ',')
    return m


@pytest.fixture(scope='module')
def yanit(tarayici, kayit):  # noqa: F811
    o = {}
    s = ac(tarayici, kayit, 'solid')
    yaz(s, param_steps='9')
    o['bir'] = kos(s)
    yaz(s, param2_type='case_thickness')
    yaz(s, param_steps='5', param2_start='1.4', param2_end='3',
        param2_steps='5')
    o['iki'] = kos(s)
    yaz(s, param_type='propellant_type')
    o['barut'] = kos(s)
    assert s.hatalar == []
    s.context.close()
    return o


def koy(s, y):
    s.evaluate('y => { const d = HRMAAnaliz.durum("tarama"); y.motorKaydi = '
               'window.__motor || null; HRMAAnaliz.yanitKoy("tarama", y); }',
               y)
    s.wait_for_timeout(200)


def test_kati_egri_yayimlanan_noktalar(tarayici, kayit, yanit):  # noqa: F811
    y = yanit['bir']
    s = ac(tarayici, kayit, 'solid')
    koy(s, y)
    cizilen = [p for p in y['points'] if p['drawable']]
    assert 0 < len(cizilen) < len(y['points'])
    assert s.locator('.an-sahne .graf circle').count() == len(cizilen)
    assert s.locator('.an-sahne rect.izin').count() >= 1
    assert 'emniyet 2,50' in s.locator('.an-sahne').inner_text()
    en = max(cizilen, key=lambda p: p['outputs']['average_thrust_n'])
    h = s.locator('.an-huk h2').inner_text().replace('\u202f', '')
    assert tr(en['outputs']['average_thrust_n'], 0) in ''.join(h.split())
    # ok tuşu yalnız çizilen noktalarda gezer; sağdaki sayılar o noktanın
    s.locator('.an-sahne .graf').focus()
    s.keyboard.press('ArrowRight')
    ilk = cizilen[0] if y['points'][0]['drawable'] else None
    s.keyboard.press('ArrowRight')
    sec = s.evaluate('() => document.querySelector(".dortlu").innerText')
    assert any(tr(p['outputs']['peak_pressure_bar'], 1) in sec
               for p in cizilen), (sec, ilk)
    s.click('.an-ay > summary')
    s.wait_for_selector('.an-ay table')
    m = s.locator('.an-ay').inner_text()
    assert 'Kasa emniyeti' in m and 'Çizilmeyen noktalar' in m
    assert s.hatalar == []
    s.context.close()


def test_harita_sinir_cizgisi_ve_secim(tarayici, kayit, yanit):  # noqa: F811
    y = yanit['iki']
    s = ac(tarayici, kayit, 'solid')
    koy(s, y)
    assert s.locator('.an-har path[data-sinir=case_safety_factor]').count()
    s.locator('.an-har').focus()
    s.keyboard.press('ArrowUp')
    for _ in range(4):
        s.keyboard.press('ArrowUp')
    p = y['points'][4]
    assert p['index'] == [0, 4]
    m = s.locator('.an-uyg').inner_text()
    assert ('Seçili' in m) == p['drawable']
    assert s.locator('[data-uygula]').is_enabled() == p['drawable']
    assert s.hatalar == []
    s.context.close()


def test_uygula_ayni_motoru_verir(tarayici, kayit):  # noqa: F811
    s = ac(tarayici, kayit, 'solid')
    s.context.unroute_all() if hasattr(s.context, 'unroute_all') else None
    s.unroute('**/*')
    yaz(s, param_type='core_diameter')
    yaz(s, param_steps='3')
    y = kos(s)
    s.locator('.an-sahne .graf').focus()
    s.keyboard.press('ArrowRight')
    s.click('[data-uygula]')
    s.wait_for_function('() => HRMAAnaliz.durum("tarama").hal === "bos"',
                        timeout=60000)
    k = s.evaluate('() => import("/static/ui/js/analiz/devir.js")'
                   '.then(m => m.oku()).then(k => [k.sonuc.identity.result_id,'
                   'k.sonuc.average_thrust, k.govde.core_diameter])')
    p = y['points'][0]
    assert k == [p['result_id'], p['outputs']['average_thrust_n'],
                 p['values']['core_diameter']]
    assert s.hatalar == []
    s.context.close()


@pytest.mark.parametrize('dil', ['tr', 'en'])
@pytest.mark.parametrize('w,h', [(1440, 900), (1280, 800), (720, 1000)])
def test_yerlesim(tarayici, kayit, yanit, dil, w, h):  # noqa: F811
    s = ac(tarayici, kayit, 'solid', w=w, h=h, dil=dil)
    kusur = []
    for ad, y in yanit.items():
        koy(s, y)
        for c in ('average_thrust_n', 'peak_pressure_bar',
                  'case_safety_factor'):
            s.locator('.an-csec select').select_option(c)
            s.wait_for_timeout(150)
            o = s.evaluate(YERLESIM)
            if o['tasma'] > 0 or o['kucuk'] or o['ust']:
                kusur.append((ad, c, o))
        s.click('.an-ay > summary')
        # açılan ayrıntı çizim alanını daraltır; çizim yeni boyda yenilenir
        s.wait_for_function(
            '() => { const k = document.querySelector(".an-sahne");'
            'const g = k.querySelector(".graf"); return !g || '
            'g.offsetHeight <= k.clientHeight; }', timeout=20000)
        s.wait_for_timeout(150)
        o = s.evaluate(YERLESIM)
        if o['tasma'] > 0 or o['kucuk'] or o['ust']:
            kusur.append((ad, 'ayrinti', o))
    assert not kusur, json.dumps(kusur, ensure_ascii=False)[:3000]
    assert s.hatalar == []
    s.context.close()


def test_sozluk_iki_dilde_tam():
    m = (KOK / 'hrma/static/ui/js/analiz/tarama_is.js').read_text('utf-8')
    d = (KOK / 'hrma/static/ui/i18n/i18n_ui_analiz.js').read_text('utf-8')
    import re
    for k in set(re.findall(r"'(ui\.az\.tar\.[\w.]+[a-zA-Z0-9])'", m)):
        assert d.count(f'"{k}":') == 2, k
    from hrma.analysis import parametric_solid as p
    for tur in p.SWEEP_MOTORS.values():
        for v in tur['variables']:
            assert d.count(f'"ui.az.tar.p.{v}":') == 2, v
    kod = (KOK / 'hrma/analysis/parametric_solid.py').read_text('utf-8')
    for k in set(re.findall(r"'sweep\.(\w+)'", kod)) - {
            'input_refused', 'calculation_refused',
            'ambient_thrust_not_evaluated'}:
        assert d.count(f'"ui.az.tar.r.{k}":') == 2, k
    assert 'lüle' not in d.lower()


@pytest.mark.skipif(not shutil.which('node'), reason='node yok')
def test_es_yukselti_duzlemde_tam():
    """Düzlem fonksiyonda çizginin her noktası düzeyin üstündedir."""
    kod = '''
import { duzey, zincir, ara, duzeyler } from "%s";
const X = [1, 2.5, 3, 7], Y = [-4, 0, 1, 10, 11], f = (x, y) => 3 * x - 0.7 * y + 11;
const D = X.map(x => Y.map(y => f(x, y))); let en = 0, n = 0;
for (const v of [12, 14.37, 20, 25]) for (const p of duzey(D, X, Y, v)) for (const q of p) { en = Math.max(en, Math.abs(f(...q) / v - 1)); n++; }
const S = [{ D, en: 15 }]; let dis = 0; for (const p of duzey(D, X, Y, 14, { S })) dis++;
D[1][1] = null; const bos = ara(D, X, Y, 2, 0.5);
console.log(JSON.stringify([en, n, dis, bos, zincir([[[0, 0], [1, 1]], [[2, 2], [1, 1]]]).length, duzeyler(0, 10, 5)]));
''' % (KOK / 'hrma/static/ui/js/analiz/esyukselti.js').as_uri()
    o = json.loads(subprocess.run(
        ['node', '--input-type=module'], input=kod, capture_output=True,
        text=True, check=True).stdout)
    assert o[0] <= 1e-9 and o[1] > 20 and o[2] == 0 and o[3] is None
    assert o[4] == 1 and o[5] == [2, 4, 6, 8]
