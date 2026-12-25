"""Uçuş ve Analizler yalnız gelinen motoru gösterir (3.1.0 incelemesi, 24 Ara 2026).

Son hesap tek kayıtta durur. Hesaplanmamış bir motordan Uçuş'a basınca o kayıttaki
BAŞKA motor uçuyor, "Çalışma alanı" da onu açıp yazılanları siliyordu. Uçuş'tan
Analizler'e geçince de kaydedilmemiş girdiyle hesaplanan motor bırakılıp kayıtlı
proje yeniden çözülüyordu.
"""
import urllib.parse

import pytest

KATI = 'Example Solid KNDX BATES 75mm'


@pytest.fixture()
def sayfa(tarayici):
    b, B = tarayici
    bag = b.new_context(viewport={'width': 1440, 'height': 900})
    bag.add_init_script("localStorage.setItem('hrma_lang', 'tr')")
    s = bag.new_page(); s.set_default_timeout(60000)
    yield s, B
    bag.close()


def _kati_hesapla(s, B, bogaz=None):
    s.goto(B + '/yeni/kati?project=' + urllib.parse.quote(KATI), wait_until='load')
    s.wait_for_function("() => document.querySelector('#outer_diameter, #chamber_diameter') && document.documentElement.dataset.hazir")
    if bogaz:
        s.evaluate("""v => { const e = document.querySelector('#fixed_throat_diameter_mm');
            e.value = v; for (const o of ['input', 'change']) e.dispatchEvent(new Event(o, { bubbles: true })); }""", bogaz)
    s.click('#hesapla')
    s.wait_for_function("() => /N·s/.test(document.querySelector('#kunye').innerText)")


def _git(s, yer):
    s.click('.gor a[href^="/yeni/%s"]' % yer)
    s.wait_for_url('**/yeni/%s**' % yer)
    s.wait_for_function('() => document.documentElement.dataset.hazir')


def test_hesaplanmamis_motor_baska_motorun_ucusunu_acmaz(sayfa):
    s, B = sayfa
    _kati_hesapla(s, B)
    s.goto(B + '/yeni/sivi', wait_until='load')
    s.wait_for_function('() => document.documentElement.dataset.hazir')
    s.fill('#thrust', '20000'); s.fill('#chamber_pressure', '45')
    for yer, kutu in (('ucus', '.uc-sec'), ('analiz', '.an-sec')):
        _git(s, yer)
        s.wait_for_selector(kutu + ' a.dug')
        metin = s.inner_text(kutu)
        assert 'henüz hesaplanmadı' in metin
        assert KATI not in s.inner_text('body')
        s.click(kutu + ' a.dug'); s.wait_for_url('**/yeni/sivi**')
        s.wait_for_function("() => document.querySelector('#thrust') && document.querySelector('#thrust').value !== ''")
        assert s.input_value('#thrust').replace('.', '') == '20000'
        assert s.input_value('#chamber_pressure') == '45'


def test_ucustan_analize_gecince_degistirilen_motor_kalir(sayfa):
    s, B = sayfa
    _kati_hesapla(s, B, bogaz='20')
    _git(s, 'ucus')
    s.wait_for_function('() => window.HRMAUcus.durum().motor')
    once = s.evaluate("() => window.HRMAUcus.durum().motor.sonuc.chamber_pressure_peak || window.HRMAUcus.durum().motor.sonuc.throat_diameter")
    cozum = []
    s.on('request', lambda r: cozum.append(r.url) if '/calculate_solid' in r.url else None)
    _git(s, 'analiz')
    s.wait_for_function('() => window.currentResults')
    sonra = s.evaluate('() => window.currentResults.chamber_pressure_peak || window.currentResults.throat_diameter')
    assert sonra == once and not cozum
