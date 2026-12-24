"""Oksitleyici değişince ileti ekranın dilinde ve doğru (3.1.0, 24 Ara 2026 incelemesi).

LOX seçilince Türkçe ekranda "Yedek oksitleyici verisi kullanılıyor: lox is not a liquid
at 293 K ..." yazıyordu: yedek veri yoktu, cümlenin kalanı İngilizce geliştirici metniydi.
O/F uyarısı da ekranda olmayan bir düğme adı ("Optimumu Bul") söylüyordu.
"""
import pytest

from tests.ui.test_ui_ilk_kullanici import ac, metin


@pytest.mark.parametrize('dil,bant,yedek', (('tr', 'sıvı bandının', 'edek oksitleyici'),
                                            ('en', 'liquid band', 'allback oxidizer')))
def test_bant_disi_sicaklik_banda_gore_soylenir(tarayici, dil, bant, yedek):
    s = ac(tarayici, '/yeni/hibrit', dil)
    y = s.evaluate("""async () => (await fetch('/api/oxidizer-properties', {method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({oxidizer_type: 'lox', temperature: 293})})).json()""")
    ust = y['accepted_range'][1]
    assert ust < 293                                     # önkoşul: LOX 293 K'de sıvı değil
    s.evaluate("""() => { window.iletiler = [];
        document.addEventListener('hibrit:ileti', e => window.iletiler.push(e.detail.metin));
        const e = document.getElementById('oxidizer_type'); e.value = 'lox';
        e.dispatchEvent(new Event('change', {bubbles: true})); }""")
    s.wait_for_function("() => window.iletiler.some(m => m.includes('LOX') || m.includes('lox'))")
    yazi = ' | '.join(s.evaluate('window.iletiler'))
    assert bant in yazi and 'is not a liquid' not in yazi and yedek not in yazi
    assert str(int(ust)) in yazi
    # O/F uyarısının söylediği düğme ekrandadır
    ad = {'tr': 'Optimumu Bul', 'en': 'Find Optimum'}[dil]
    assert s.locator('#form button', has_text=ad).count() == 1
    assert ad in metin(s, '#form') or ad in s.evaluate(
        "document.getElementById('form').textContent")
    s.context.close()
