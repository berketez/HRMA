"""Katı sayfası: ekrandaki kapak çizilen kapaktır, 1T gerçek boşluğundur."""
import pytest

from tests.ui.test_ui_kati_ekran import _ac, _hesapla

METIN = {
    'tr': ('bombeli (hesabın önerisi)', '1,71 mm', '0,110 kg', '9,44 mm',
           'yok: bombeli kapak kaynaklıdır',
           'çizilmez: bombeli kapak kaynaklıdır',
           'Ön kapak 1,71 mm, imalat asgarisi 2 mm'),
    'en': ('dished (recommended by the analysis)', '1.71 mm', '0.110 kg',
           '9.44 mm', 'none: the dished closure is welded',
           'not drawn: the dished closure is welded',
           'The forward closure is 1.71 mm thick')}


@pytest.mark.parametrize('dil', ['tr', 'en'])
def test_kapak_ve_1t_ekranda(tarayici, dil):
    tip, et, kutle, oteki, civatasiz, civatali, uyari = METIN[dil]
    s = _ac(tarayici, dil=dil)
    try:
        def bol(ad):
            s.click('.gor a[href="#sonuc"]')
            s.click(f'[data-bol={ad}]')
            return s.inner_text('#gor-sonuc') if s.locator(
                '#gor-sonuc').count() else s.inner_text('body')
        y = bol('yapi')
        for metin in (tip, et, kutle, oteki, civatasiz):
            assert metin in y, metin
        k = bol('kararlilik')
        assert '4336 Hz' in k and '7916 Hz' in k
        assert uyari in bol('uyari')
        s.click('.gor a[href="#calisma"]')
        s.evaluate("document.querySelector('#closure_bolt_count')"
                   ".closest('details') && (document.querySelector("
                   "'#closure_bolt_count').closest('details').open = true)")
        s.evaluate("() => { const e = document.querySelector("
                   "'#closure_bolt_count'); e.value = '8'; e.dispatchEvent("
                   "new Event('input', {bubbles: true})); e.dispatchEvent("
                   "new Event('change', {bubbles: true})); }")
        _hesapla(s)
        assert civatali in bol('yapi')
        assert s.hatalar == []
    finally:
        s.close()
