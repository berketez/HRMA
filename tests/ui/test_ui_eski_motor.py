"""Eski sonuç uyarısı ekran değişince kaybolmaz (3.1.0, 24 Ara 2026 inceleme turu).

İki kusur kilitlenir. Birincisi: hesap sürerken girdi değişirse öbür ekranlara
devredilen kayıt, isteğin değil o anki formun gövdesini taşıyordu; dönünce eski
sonuç yeni girdininmiş gibi uyarısız duruyordu. İkincisi: Analizler ve Uçuş son
hesaplanan motoru kullanırken bunu söylemiyordu. Beklenti girilen değerlerden
kurulur, ekranın çıktısından değil.
"""
import pytest

from tests.ui.test_ui_ilk_kullanici import HAZIR, MOTORLAR, ac, hesapla, metin, yaz
from tools import gorsel_kapi as gk

#: hesap başlar başlamaz değişen girdinin yeni değeri
YENI = {'kati': '95', 'sivi': '48', 'hibrit': '9'}
SERIT = {'tr': 'Çalışma alanında değiştirilen girdiler henüz hesaplanmadı',
         'en': 'Inputs changed in the workspace have not been calculated yet'}


def _git(s, secici):
    s.locator(secici).first.click()
    s.wait_for_function(HAZIR)
    s.wait_for_timeout(500)


@pytest.mark.parametrize('tur', sorted(MOTORLAR))
def test_hesap_surerken_degisen_girdi_uyarisini_tasir(tarayici, tur):
    alan, eski, ek = MOTORLAR[tur]
    s = ac(tarayici, '/yeni/' + tur)
    for a, v in (*ek, (alan, eski)):
        yaz(s, a, v)
    # Hibritte Hesapla, oksitleyici özellikleri yoldayken onları bekler ve
    # gövdeyi sonra kurar: istek yeni değeri taşır, eskiyen sonuç olmaz.
    s.wait_for_load_state('networkidle')
    # aynı JS turunda: istek yola çıkar, sonra kutu değişir
    s.evaluate("""([a, v]) => { document.getElementById('hesapla').click();
        const e = document.getElementById(a); e.value = v;
        ['input', 'change'].forEach(t => e.dispatchEvent(new Event(t, {bubbles: true}))); }""",
               [alan, YENI[tur]])
    s.wait_for_function(gk.BITTI, timeout=240000)
    s.wait_for_timeout(400)
    assert eski in metin(s, '#bayat') and YENI[tur] in metin(s, '#bayat')
    _git(s, '.gor a[href="/yeni/analiz"]')
    assert SERIT['tr'] in metin(s, '.eskimot')
    s.click('.eskimot a')
    s.wait_for_function(HAZIR)
    s.wait_for_timeout(600)
    # dönüşte kutu yeni değeri, uyarı ikisini de gösterir; Geri al hesaplanan girdiye döner
    assert s.input_value('#' + alan) == YENI[tur]
    assert eski in metin(s, '#bayat') and YENI[tur] in metin(s, '#bayat')
    s.click('#bayat button')
    s.wait_for_timeout(300)
    assert s.input_value('#' + alan) == eski
    assert not s.locator('#bayat .bayatlik').count()
    assert s.hatalar == []
    s.context.close()


def test_guncel_motorda_serit_yok_degisince_iki_ekranda_var(tarayici):
    """Sağlam motorda şerit çıkmaz; girdi değişince Uçuş da söyler; yeniden hesap siler."""
    s = ac(tarayici, '/yeni/kati', 'en')
    yaz(s, 'outer_diameter', '90')
    hesapla(s)
    _git(s, '.gor a[href="/yeni/analiz"]')
    assert s.locator('.eskimot').count() == 0
    _git(s, '.gor a')
    assert not s.locator('#bayat .bayatlik').count()
    yaz(s, 'outer_diameter', '95')
    _git(s, '.gor a[href="/yeni/ucus"]')
    assert SERIT['en'] in metin(s, '.eskimot')
    s.click('.eskimot a')
    s.wait_for_function(HAZIR)
    s.wait_for_timeout(600)
    hesapla(s)
    _git(s, '.gor a[href="/yeni/analiz"]')
    assert s.locator('.eskimot').count() == 0
    s.context.close()


def test_iki_satirlik_uyari_tank_ciziminin_ustunde(tarayici):
    """Dar pencerede uyarı iki satıra iner; ikinci satır tank çiziminin altında kalıyordu."""
    s = ac(tarayici, '/yeni/hibrit?project=Example%20Hybrid%20N2O-HTPB%203kN')
    s.set_viewport_size({'width': 1110, 'height': 800})
    hesapla(s)
    yaz(s, 'thrust', '3500')
    yaz(s, 'burn_time', '12')
    s.wait_for_selector('#bayat .bayatlik')
    s.wait_for_timeout(300)
    # çizim katmanları tıklamayı geçirir (elementFromPoint görmez): katman sırası karşılaştırılır
    boy, kutu, cizim = s.evaluate("""() => { const z = e => +getComputedStyle(e).zIndex || 0,
        k = document.querySelector('.bayatlik'), o = [...document.querySelectorAll('.sahnek *')]
            .filter(e => !k.contains(e) && getComputedStyle(e).position !== 'static');
        return [k.getBoundingClientRect().height, z(k), Math.max(0, ...o.map(z))]; }""")
    assert boy > 40                                       # önkoşul: gerçekten iki satır
    assert kutu > cizim
    s.context.close()
