"""Hibrit ekranı: cidar dayanım verisinin üstünde ısınıyorsa katsayı onay almaz.

Çözücü katsayıyı orada yalnız teşhis için verir
(``structural_analysis.chamber_analysis.model_validity_limit_exceeded``).
Sıvı ekranında aynı bayrak okunmadığı için 3234 K cidara yeşil onay basılıyordu
(T32, 24 Ara 2026); hibrit ekranı da okumuyordu. Yanıt gerçek motorundur,
yalnız bayrak çevrilir: örnek hibritte bu durum kendiliğinden oluşmaz.
"""
import json

import pytest

from tests.ui.test_ui_ilk_kullanici import ac, hesapla, metin


@pytest.mark.parametrize('gecersiz', [True, False])
def test_gecersiz_katsayi_onay_almaz(tarayici, gecersiz):
    s = ac(tarayici, '/yeni/hibrit')

    def cevir(yol):
        r = yol.fetch()
        y = r.json()
        b = (y.get('motor') or y)['structural_analysis']['chamber_analysis']
        b['model_validity_limit_exceeded'] = gecersiz
        yol.fulfill(response=r, body=json.dumps(y))
    s.route('**/calculate', cevir)
    hesapla(s)
    m = metin(s, '#kunye')
    assert ('geçersiz: cidar çok sıcak' in m) is gecersiz, m
    assert ('cidarı HRMA seçti' in m) is (not gecersiz), m
    assert s.hatalar == []
