"""Katı ekranında arka birleşim ve tasarım uzayına geçiş (G4); gerçek
tarayıcı, gerçek yanıt."""
import re

import pytest


@pytest.fixture(scope='module')
def sayfa(tarayici):
    b, kok = tarayici
    p = b.new_page(viewport={'width': 1280, 'height': 900})
    hata = []
    p.on('pageerror', lambda e: hata.append(str(e)))
    p.goto(kok + '/yeni/kati?project=Example%20Solid%20KNDX%20BATES%2075mm')
    p.wait_for_function("document.documentElement.dataset.hazir==='1'",
                        timeout=60000)
    yield p, kok, hata
    p.close()


def _hesapla(p):
    # Sonuç görünümünde düğme gizlidir; aynı işlem sayfanın kendi olayıyla.
    p.evaluate("document.getElementById('hesapla').click()")
    p.wait_for_function("window.currentResults && "
                        "!document.querySelector('#hesapla').disabled",
                        timeout=90000)
    return p.evaluate("window.currentResults.structural_analysis"
                      ".aft_closure_joint")


def _liste(p):
    bul = ("[...document.querySelectorAll('h3')].find(e => e.textContent"
           " === window.I18N.t('ui.kt.arka'))")
    p.evaluate("document.querySelector('[data-an=yapi]').click()")
    p.wait_for_function(bul)
    return p.evaluate(bul + '.parentElement.innerText')


def test_arka_birlesim_ekranda_ve_secilebilir(sayfa):
    p, _kok, hata = sayfa
    a = _hesapla(p)
    assert a['type'] == 'retaining_ring'
    metin = _liste(p)
    assert a['designation'] in metin
    kg = '%.3f' % a['retaining_ring_mass_kg']
    assert kg in metin or kg.replace('.', ',') in metin
    p.evaluate("""() => { const e = document.getElementById('aft_closure_joint');
      e.value = 'bolted'; e.dispatchEvent(new Event('change', {bubbles: true})); }""")
    b = _hesapla(p)
    assert b['type'] == 'bolted' and b['reason_code'] == 'requested'
    assert b['designation'] in _liste(p)
    assert not hata


def test_gereksinim_tasarim_uzayina_tasinir(sayfa):
    p, _kok, hata = sayfa
    _hesapla(p)
    y = p.evaluate("(({average_thrust, burn_time}) => "
                   "({average_thrust, burn_time}))(window.currentResults)")
    p.evaluate("document.querySelector('[data-is=ara]').click()")
    p.wait_for_url(re.compile('/yeni/tasarim'))
    p.wait_for_function("document.documentElement.dataset.hazir==='1'")
    assert float(p.input_value('#tu-thrust_n')) == pytest.approx(
        y['average_thrust'], rel=1e-5)
    assert float(p.input_value('#tu-burn_time_s')) == pytest.approx(
        y['burn_time'], rel=1e-5)
    assert float(p.input_value('#tu-safety_factor')) == 2.5
    # Arama kendiliğinden başlamaz.
    assert p.locator('#tuDurdur').count() == 0 and not hata


def test_motorun_ret_metni_okunur(sayfa):
    """İstisna adı ve sunucu cümlesi değil, ekranın dilinde neden."""
    p, kok, _hata = sayfa
    p.goto(kok + '/yeni/tasarim')
    p.wait_for_function("document.documentElement.dataset.hazir==='1'")
    m = p.evaluate("""async () => { const s = await import('/static/ui/js/tasarim/sonuc.js');
      const o = {}; for (const d of ['tr', 'en']) { window.I18N.setLang(d);
        o[d] = ['engine.refused: the solid motor page accepts grain_length between 50 and 10000 mm, this design needs 23.9',
          'engine.refused: SolidDesignRejected: No design was published: the initial port flow area 160.9 mm^2 (core diameter 14.3 mm, bates) is not larger than the throat area 191.8 mm^2 (throat',
          'engine.refused: ValueError: something new'].map(s.retMetni); } return o; }""")
    assert 'Tane boyu' in m['tr'][0] and '23,9' in m['tr'][0]
    assert 'Grain length' in m['en'][0] and '23.9' in m['en'][0]
    assert '160,9' in m['tr'][1] and 'boğaz' in m['tr'][1]
    assert 'throat' in m['en'][1] and 'Rejected' not in m['en'][1]
    assert m['en'][2] == 'something new'
