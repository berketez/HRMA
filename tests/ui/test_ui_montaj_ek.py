"""Ek gruplar (besleme hattı, ana vana) yeni arayüzde: 2. aşama ekrana gelir.

01 yamasıyla birlikte ``tests/ui/test_ui_montaj_ek.py`` olarak eklenir.
"""
import json
import os
from urllib.parse import quote

from tests.ui import test_ui_montaj as t
from tests.ui.test_ui_montaj import TAM, grafik  # noqa: F401


def test_hibritte_ikinci_asama_agaca_ve_ozete_gelir(
        grafik):  # noqa: F811
    g, taban = grafik
    s = g.new_page(viewport={'width': 1440, 'height': 900},
                   reduced_motion='reduce')
    s.hatalar = []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.add_init_script("localStorage.setItem('hrma_lang', 'tr')")
    s.goto(taban + '/yeni/hibrit?project='
           + quote('Example Hybrid N2O-HTPB 3kN'))
    s.wait_for_function("document.documentElement.dataset.hazir === '1'",
                        timeout=60000)
    s.wait_for_load_state('networkidle')
    s.evaluate('window.currentResults = null')
    s.click('#hesapla')
    s.wait_for_function("window.currentResults && !document.querySelector("
                        "'#hesapla').disabled", timeout=120000)
    s.evaluate("location.hash = '#cad'")
    s.wait_for_selector('.tamd')
    s.wait_for_function(TAM, timeout=300000)
    s.wait_for_function("/çakışma \\d+$/.test(document.querySelector("
                        "'.tamd').textContent)", timeout=300000)
    s.wait_for_function("[...document.querySelectorAll('.agac .pr1')].some("
                        "e => e.dataset.p === 'ox_1_main_valve_body')",
                        timeout=20000)
    k = json.loads(s.evaluate(
        "import('/static/ui/js/montaj.js').then(M => JSON.stringify("
        "[...M.SAKLI.values()].pop().kayit))"))
    assert k['stage'] == k['stages'] == 2
    ad = s.evaluate("[...document.querySelectorAll('.agac .pr1')]"
                    ".map(e => e.dataset.p)")
    assert sorted(ad) == sorted(p['name'] for p in k['parts'])
    assert 'besleme hatları ve vanalar' in s.inner_text('.agac').lower()
    ozet = s.inner_text('#csag')
    assert t._tr(k['mass']['extra']['mass_kg'], 2) + ' kg' in ozet
    assert 'Takma sırası tanımlı değil: 2 parça' in ozet
    assert t._tr(k['mass']['empty']['mass_kg'], 2) + ' kg' in ozet
    if os.environ.get('B16_KARE'):
        s.wait_for_timeout(1500)
        s.screenshot(path=os.environ['B16_KARE'])
    assert s.hatalar == []
    s.close()
