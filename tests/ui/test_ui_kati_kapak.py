"""Katı sayfası: ekrandaki kapak çizilen kapaktır, 1T gerçek boşluğundur."""
import pytest

from tests.ui.test_ui_kati_ekran import _ac, _hesapla

METIN = {
    'tr': ('bombeli (hesabın önerisi)', '2,00 mm', '0,130 kg', '9,44 mm',
           'yok: bombeli kapak kaynaklıdır',
           'düz (cıvata sayısı girdiğiniz için)',
           '1,71 mm'),
    'en': ('dished (recommended by the analysis)', '2.00 mm', '0.130 kg',
           '9.44 mm', 'none: the dished closure is welded',
           'flat (because you entered a bolt count)',
           '1.71 mm')}


@pytest.mark.parametrize('dil', ['tr', 'en'])
def test_kapak_ve_1t_ekranda(tarayici, dil):
    # Basınç 1,71 mm ister; kapak kasanın 2 mm imalat asgarisiyle çizilir ve
    # tartılır, o yüzden asgarinin altında kaldı uyarısı artık yoktur.
    tip, et, kutle, oteki, civatasiz, civatali, basinc = METIN[dil]
    s = _ac(tarayici, dil=dil)
    try:
        def bol(ad):
            s.click('.gor a[href="#sonuc"]')
            s.click(f'[data-bol={ad}]')
            return s.inner_text('#gor-sonuc') if s.locator(
                '#gor-sonuc').count() else s.inner_text('body')
        y = bol('yapi')
        for metin in (tip, et, kutle, oteki, civatasiz, basinc):
            assert metin in y, metin
        k = bol('kararlilik')
        assert '4658 Hz' in k and '7916 Hz' in k
        assert basinc not in bol('uyari')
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
