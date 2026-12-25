"""Katı çalışma alanı: portu daire olmayan tanede de barut çizilir.

Yıldız, finocyl, yarıklı ve vagon tanesi CAD planında dönel parça değil,
kesiti uzatılmış silindirdir. Boyuna kesit ve Sonuç sahnesi yalnız dönel
parçaları aldığı için motor yakıtsız çiziliyordu.
"""
from urllib.parse import quote

import pytest

from .test_ui_ucus_govde import ORNEK, SABIR_S

BARUT = '#ekes rect[fill="url(#tBarut)"]'


@pytest.fixture(scope='module')
def sayfa(tarayici):
    b, taban = tarayici
    c = b.new_context(viewport={'width': 1440, 'height': 900})
    c.add_init_script("localStorage.setItem('hrma_lang', 'tr')")
    s = c.new_page()
    s.hatalar = []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.goto(f'{taban}/yeni/kati?project={quote(ORNEK["solid"])}')
    s.wait_for_function("document.documentElement.dataset.hazir === '1'",
                        timeout=SABIR_S * 1000)
    yield s
    assert s.hatalar == []
    c.close()


def _hesapla(s, tip):
    s.evaluate("""t => { const e = document.getElementById('grain_type');
        e.value = t; ['input', 'change'].forEach(o =>
        e.dispatchEvent(new Event(o, { bubbles: true })));
        /* varsayılan 20 mm kanat ve yarık bu Ø75 mm taneye sığmaz */
        ['fin_length', 'slot_depth'].forEach(i => { const d =
        document.getElementById(i); d.value = 12; d.dispatchEvent(
        new Event('change', { bubbles: true })); }); }""", tip)
    with s.expect_response('**/api/ui/cad-plan', timeout=SABIR_S * 1000):
        s.click('#hesapla')
    # plan geldi; kesit onunla yeniden çizilir (eksen çizgisi hep vardır)
    s.wait_for_timeout(1500)
    s.wait_for_selector('#ekes svg .eks', state='attached', timeout=20000)
    s.evaluate("""() => { const z = document.getElementById('zaman');
        z.value = 0; z.dispatchEvent(new Event('input', { bubbles: true })); }
        """)


@pytest.mark.parametrize('tip', ['bates', 'star', 'finocyl', 'slotted',
                                 'wagon_wheel', 'end_burner'])
def test_boyuna_kesitte_barut_var(sayfa, tip):
    _hesapla(sayfa, tip)
    kutular = sayfa.eval_on_selector_all(BARUT, """l => l.map(q =>
        [+q.getAttribute('width'), +q.getAttribute('height')])""")
    assert kutular, tip
    assert max(w for w, _ in kutular) > 50, kutular


def test_uctan_yananda_cekirdek_capi_kapali(sayfa):
    """Deliksiz tanede çekirdek çapı sonucu değiştirmez; alan kapanır ve
    nedeni yazılır, delikli taneye dönünce açılır."""
    al = sayfa.locator('.al', has=sayfa.locator('#core_diameter'))
    for tip, kapali in (('end_burner', True), ('star', False),
                        ('bates', False)):
        sayfa.evaluate("""t => { const e =
            document.getElementById('grain_type'); e.value = t;
            e.dispatchEvent(new Event('change', { bubbles: true })); }""",
                       tip)
        assert sayfa.locator('#core_diameter').is_disabled() is kapali, tip
        assert ('delik yoktur' in al.text_content()) is kapali, tip
