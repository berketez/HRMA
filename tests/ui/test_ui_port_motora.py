"""Port düzenini motora uygulama (V310 G3).

Ölçütler: docs/scofield/raw/OH/V310/son-hibrit-port/KABUL.md, P12 ve E1.
Akış: Sonuç > Port düzeni > Motora uygula → form alanı → /calculate → sahne,
kesit, proje kaydı. Form alanları gövdeye ancak ``yamalar/04_ekran`` kuruluysa
girer; kurulu değilse düğme kapalıdır ve bunu söyler.
"""
import pytest

from hrma import ui_hibrit
from tests.ui.test_ui_hibrit_tane import (GOVDE, SORGU, TASMA, _bol, _kos,
                                          _sayfa)

ACIK = bool(ui_hibrit.EK_ALANLAR.get('grain_shape'))
SEKIL = ('single_circular', 'circular_ring', 'wagon_wheel', 'double_d')
KUCUK = """() => [...document.querySelectorAll('.pano *, .orta svg text')]
  .filter(e => [...e.childNodes].some(n => n.nodeType === 3
                                      && n.textContent.trim())
    && e.getClientRects().length
    && parseFloat(getComputedStyle(e).fontSize) < 12)
  .map(e => e.tagName + ':' + e.textContent.slice(0, 30))"""


@pytest.fixture(scope='module')
def tek():
    from hrma.app import app
    r = app.test_client().post('/calculate', json=GOVDE)
    assert r.status_code == 200
    return r.get_json()


def _karsilastir(s):
    _bol(s, 'portDuzeni')
    s.fill('#ti_web', '2')
    return _kos(s, '#pdUygula')


def _uygula(s, sekil):
    s.unroute('**/calculate')
    with s.expect_response('**/calculate', timeout=120000) as y:
        s.click(f'#pdUygula [data-uygula={sekil}]')
    s.wait_for_function("window.currentResults && "
                        "!document.querySelector('#hesapla').disabled",
                        timeout=90000)
    s.wait_for_timeout(500)
    return y.value.request.post_data_json, y.value


@pytest.mark.skipif(ACIK, reason='form alanları okunuyor')
def test_buttons_are_closed_while_the_form_field_is_not_read(tarayici, tek):
    s = _sayfa(tarayici, tek)
    _karsilastir(s)
    assert s.evaluate("[...document.querySelectorAll('[data-uygula]')]"
                      ".every(b => b.disabled)")
    assert not s.hatalar


@pytest.mark.skipif(not ACIK, reason='yamalar/04_ekran kurulu değil')
@pytest.mark.parametrize('sekil', SEKIL[1:])
def test_applied_layout_reaches_motor_scene_and_section(tarayici, tek, sekil):
    s = _sayfa(tarayici, tek)
    kiyas = _karsilastir(s)['layouts'][sekil]['grain_geometry']
    # Motorda duran düzen (tek port, artık et 2 değil 0) ile aynı değil: açık.
    govde, yanit = _uygula(s, sekil)
    assert govde['grain_shape'] == sekil
    assert float(govde['residual_web_thickness']) == 2
    g = yanit.json()['motor']['grain_design']
    assert g['port_layout']['shape'] == sekil
    # Karşılaştırma tablosunun söz verdiği blok ile motorun çözdüğü blok aynı.
    assert g['grain_length_mm'] == pytest.approx(kiyas['length_mm'],
                                                 rel=2e-3)
    assert g['grain_outer_diameter_mm'] == pytest.approx(
        kiyas['outer_diameter_mm'], rel=2e-3)
    s.evaluate("location.hash = 'sonuc'")
    s.click('.kenar [data-bol="taneGeo"]')
    s.wait_for_selector('.sbol svg')
    assert not s.evaluate(TASMA)
    assert not s.hatalar


@pytest.mark.skipif(not ACIK, reason='yamalar/04_ekran kurulu değil')
@pytest.mark.parametrize('dil,w', [('tr', 720), ('en', 1280)])
def test_layout_survives_reload_and_fits(tarayici, tek, dil, w):
    s = _sayfa(tarayici, tek, dil, w)
    _karsilastir(s)
    assert not s.evaluate(TASMA)
    assert not s.evaluate(KUCUK)
    _uygula(s, 'wagon_wheel')
    degerler = ("['grain_shape', 'grain_count', 'grain_center_port_ratio',"
                " 'grain_fillet_radius_mm', 'residual_web_thickness']"
                ".map(i => document.getElementById(i).value)")
    once = s.evaluate(degerler)
    assert once[0] == 'wagon_wheel' and float(once[4]) == 2
    s.evaluate("document.querySelector('details.menu').open = true")
    with s.expect_response(lambda r: '/api/projects' in r.url
                           and r.request.method in ('POST', 'PUT')) as k:
        s.click('[data-is=kaydet]')
    assert k.value.ok
    s.goto(s.url.split('/yeni')[0] + '/yeni/hibrit' + SORGU)
    s.wait_for_function("document.documentElement.dataset.hazir === '1'")
    s.wait_for_load_state('networkidle')
    s.wait_for_timeout(500)
    assert s.evaluate(degerler) == once
    assert not s.hatalar
