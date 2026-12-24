"""Katıda tane dış çapı boşken program doğru kutuyu gösterir (3.1.0).

24 Ara 2026 incelemesi: "Dış çap" silinince ret "Kasa iç çapı boş" diyordu ve boş
kalması serbest olan kasa kutusunu kırmızıya boyuyordu. Kullanıcı o kutuya 85 yazınca
sunucu onu tane çapı sayıyor, 75 mm tane yerine 85 mm taneli başka bir motoru uyarısız
hesaplıyordu (barut 2,41 yerine 3,24 kg).
"""
import pytest

from tests.ui.test_ui_ilk_kullanici import ac, metin, yaz


@pytest.mark.parametrize('dil,ad,oteki', (('tr', 'Dış çap', 'Kasa iç çapı'),
                                          ('en', 'Outer diameter', 'Case inner')))
def test_silinen_dis_cap_adiyla_istenir(tarayici, dil, ad, oteki):
    s = ac(tarayici, '/yeni/kati?project=Example%20Solid%20KNDX%20BATES%2075mm', dil)
    yaz(s, 'outer_diameter', '')
    s.click('#hesapla')
    s.wait_for_selector('#ret:not([hidden])')
    yazi = metin(s, '#ret')
    assert ad in yazi and oteki not in yazi
    hatali = s.evaluate("[...document.querySelectorAll('.al.hatali input')].map(e => e.id)")
    assert hatali == ['outer_diameter']
    s.context.close()


def test_kasa_ic_capi_tane_capi_sayilmaz(tarayici):
    s = ac(tarayici, '/yeni/kati?project=Example%20Solid%20KNDX%20BATES%2075mm')
    istek = []
    s.on('request', lambda q: 'calculate_solid' in q.url and istek.append(q.post_data))
    yaz(s, 'outer_diameter', '')
    yaz(s, 'chamber_diameter', '85')
    s.click('#hesapla')
    s.wait_for_selector('#ret:not([hidden])')
    s.wait_for_timeout(500)
    assert istek == [] and 'Dış çap' in metin(s, '#ret')
    assert s.evaluate("window.currentResults || null") is None
    assert s.locator('#hesapla').is_enabled()
    s.context.close()
