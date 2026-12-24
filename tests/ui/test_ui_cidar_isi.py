"""Nozul cidar ısı akısı ekranı (analiz/cidar_isi.js) gerçek tarayıcıda.

Yanıt, ürün modülünün üç ağlı koşusudur (``native/cfd/tools/duvar_isisi/cikti/
motor_deney268.json``; ``motor_isi.py`` yazar). Koşu dakikalar sürdüğü için burada
yinelenmez; iş ucu yalnız ret yolunda sınanır. Ekran ``analiz.js``e bağlanmadan
(yama 02) bu dosya atlanır.
"""
import copy
import json
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote

import pytest

from tests.ui.test_ui_analiz_ekran import ORNEK, SABIR_S, YERLESIM, _hazir

KOK = Path(__file__).resolve().parents[2]
VERI = KOK / 'native/cfd/tools/duvar_isisi/cikti/motor_deney268.json'
BAGLI = "from './cidar_isi.js'" in (
    KOK / 'hrma/static/ui/js/analiz/analiz.js').read_text(encoding='utf-8')
pytestmark = pytest.mark.skipif(not BAGLI, reason='analiz.js cidar ısısı '
                                'ekranını henüz çağırmıyor (yama 02)')
KOY = 'y => HRMAAnaliz.yanitKoy("cidarisi", y)'


@pytest.fixture(scope='module')
def yanit():
    y = json.loads(VERI.read_text(encoding='utf-8'))
    assert y['status'] == 'ok' and y['wall_heat_flux_status'] == 'indicative'
    return y


@pytest.fixture(scope='module')
def ekran(tarayici):
    b, taban = tarayici
    c = b.new_context(viewport={'width': 1440, 'height': 900})
    c.add_init_script("localStorage.setItem('hrma_lang', 'tr')")
    s = c.new_page()
    s.hatalar = []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.goto(f'{taban}/yeni/analiz?project={quote(ORNEK["solid"])}')
    _hazir(s)
    s.evaluate('() => HRMAAnaliz.git("cidarisi")')
    yield s
    assert s.hatalar == []
    c.close()


def _sayi(v, dil):
    m = f'{v:.2f}' if v < 10 else f'{v:.1f}'
    return m.replace('.', ',') if dil == 'tr' else m


@pytest.mark.parametrize('dil', ('tr', 'en'))
def test_sayi_etiketi_ve_nedenleriyle(ekran, yanit, dil):
    s = ekran
    s.evaluate('d => I18N.setLang(d)', dil)
    s.wait_for_timeout(250)
    s.evaluate(KOY, yanit)
    q = _sayi(max(yanit['heat_flux_W_m2']) / 1e6, dil)
    b = s.locator('.an-huk h2').inner_text()
    assert q in b and ('yön gösterici' if dil == 'tr' else 'indicative') in b
    assert '±' not in b                      # band yok: ± yazılmaz
    d = s.locator('.dortlu .dg').all_inner_texts()
    assert q in d[0]
    i = yanit['r_m'].index(min(yanit['r_m']))
    assert _sayi(yanit['bartz_heat_flux_W_m2'][i] / 1e6, dil) in d[1]
    n = s.locator('.an-not').first.inner_text()
    assert '16' in n and '39' in n           # deneydeki sapma aralığı ekranda
    assert 'ui.az' not in s.locator('.pano').inner_text()
    assert s.locator('.an-gor svg path').count() > 5 and 'Bartz' in s.locator(
        '.an-gor svg').first.text_content()


def test_gosterilmeyen_sayi_hicbir_yerde_yazmaz(ekran, yanit):
    s, y = ekran, copy.deepcopy(yanit)
    y.update(wall_heat_flux_status='withheld', heat_flux_W_m2=None, peak_heat_flux_W_m2=None,
             wall_heat_flux_reasons=['turbulence_not_converged', 'grid_dependent'])
    s.evaluate('() => I18N.setLang("tr")')
    s.wait_for_timeout(250)
    s.evaluate(KOY, y)
    m = s.locator('.pano').inner_text()
    assert 'Isı akısı gösterilmedi' in m and 'Türbülans denklemi oturmadı' in m
    assert 'MW/m²' not in m


@pytest.mark.parametrize('en, boy', ((1440, 900), (1280, 800), (720, 900)))
def test_yerlesim(ekran, yanit, en, boy):
    s, kusur = ekran, []
    s.set_viewport_size({'width': en, 'height': boy})
    for dil in ('tr', 'en'):
        s.evaluate('d => I18N.setLang(d)', dil)
        s.wait_for_timeout(250)
        s.evaluate(KOY, yanit)
        for acik in (False, True):
            if acik:
                s.click('.an-ay > summary')
            for kay in (0, 700, 5000):
                s.evaluate('y => { const p = document.querySelector(".pano");'
                           'p.scrollTop = y; scrollTo(0, y); }', kay)
                s.wait_for_timeout(120)
                o = s.evaluate(YERLESIM)
                if o['tasma'] > 0 or o['kucuk'] or o['ust']:
                    kusur.append((dil, acik, kay, o))
    s.set_viewport_size({'width': 1440, 'height': 900})
    assert not kusur, json.dumps(kusur, ensure_ascii=False)[:3000]


def test_is_ucu_eksik_girdiyi_adiyla_reddeder(tarayici, yanit):
    _, taban = tarayici

    def cagir(yol, govde=None):
        i = urllib.request.Request(taban + yol, headers={'Content-Type': 'application/json'},
                                   data=None if govde is None else json.dumps(govde).encode())
        try:
            with urllib.request.urlopen(i, timeout=60) as c:
                return c.status, json.loads(c.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())
    kod, y = cagir('/api/analysis-jobs', {'kind': 'wall_heat', 'request': {
        'nozzle_contour': {'points': [[0, 2], [1, 1], [2, 1.5], [3, 2]]}, 'P0_Pa': 1e6,
        'T0_K': 3000, 'gamma': 1.2, 'R_J_per_kgK': 350}})
    assert kod == 202, y
    son = time.monotonic() + SABIR_S
    while cagir(y['poll_url'])[1]['state'] == 'running' and time.monotonic() < son:
        time.sleep(0.5)
    kod, r = cagir(y['result_url'])
    assert kod == 422 and r['refused'] == {
        'code': 'missing_input', 'field': 'wall_temperature_K',
        'message': "'wall_temperature_K' is required."}
