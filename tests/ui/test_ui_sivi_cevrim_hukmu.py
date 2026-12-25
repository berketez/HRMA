"""Sıvı Sonuç ekranı: çevrim onayı türbin tasarımıyla ve basınçla çelişmez.

Örnek LOX/RP-1 25 kN motorda çevrim 95,4 kW ile "✓ kapandı" diyor, Analizler
aynı türbinin 79,7 kW verdiğini yazıyordu. Genleşmeli LOX/LH2 motorda türbin
çıkışı (46 bar) enjektörün girişine (60 bar) yetmiyordu.
"""
import json

import pytest

from tests.test_v310_sivi_ceket_cikisi import GENLESMELI, LH2, _hesap
from tests.ui.test_ui_sivi_cidar_hukmu import _sonuc
from tests.ui.test_ui_sivi_ek import _ac, _hesapla


def _isaret(s, bol):
    return s.evaluate("b => (document.querySelector(`#b-${b} h2 .hks`) || {})"
                      ".className || ''", bol)


@pytest.fixture(scope='module')
def ornek(tarayici):
    s = _ac(tarayici)
    yield s
    assert s.hatalar == []
    s.close()


def _yanitla(tarayici, govde):
    """Ekranı motorun gerçek yanıtıyla açar (hesap bir kez koşar)."""
    y = _hesap(**govde)
    s = _ac(tarayici, hesapla=False)
    s.route('**/calculate_liquid', lambda r: r.fulfill(
        status=200, content_type='application/json', body=json.dumps(y)))
    _hesapla(s)
    return s


@pytest.mark.parametrize('bol', ['cevrim', 'turbo'])
def test_sonuc_ve_analizler_ayni_turbini_soyler(ornek, bol):
    _sonuc(ornek, bol)
    ornek.wait_for_selector(f'#b-{bol} .tdn[data-turbin]')
    guc = ornek.evaluate("""async () => {
      const y = window.currentResults, r = await fetch('/api/turbopump-design', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ motor_type: 'liquid', motor_data: y,
                               source_identity: y.identity, mount: {} }) });
      return (await r.json()).turbine.power; }""")
    assert guc['available_kw'] < guc['required_kw']      # Analizler: yetmiyor
    metin = ornek.inner_text(f'#b-{bol} .tdn')
    for v in ('available_kw', 'required_kw'):
        assert f'{guc[v]:.1f}'.replace('.', ',') in metin
    assert ornek.get_attribute(f'#b-{bol} .tdn', 'data-turbin') == 'az'
    if bol == 'cevrim':
        assert _isaret(ornek, bol).endswith('uyari')


def test_kapanmayan_basinc_zinciri_onay_almaz(tarayici):
    s = _yanitla(tarayici, GENLESMELI)
    try:
        metin = _sonuc(s, 'cevrim')
        assert 'Basınç zinciri kapanmıyor: türbin çıkışı 46,0 bar, ' \
            'enjektör 60,0 bar istiyor.' in metin
        s.wait_for_selector('#b-cevrim .tdn[data-turbin]')
        assert _isaret(s, 'cevrim').endswith('kotu')
        assert s.hatalar == []
    finally:
        s.close()


def test_gaz_gelen_yakitta_enjektor_onay_almaz(tarayici):
    s = _yanitla(tarayici, LH2)
    try:
        metin = _sonuc(s, 'enjektor')
        # Delikler artık gaza göre boyutlanır; ekran bunu ve damla boyunun
        # neden olmadığını yazar.
        assert 'delikleri bu hâle göre boyutlandı' in metin
        assert 'Yakıt jeti sıvı olmadığı için damla boyu yok' in metin
        assert 'hedef bandın içinde' not in metin
        assert _isaret(s, 'enjektor').endswith('uyari')
    finally:
        s.close()


def test_perde_sayisinin_ne_oldugu_yazili(ornek):
    """Üç ekran üç perde önerisi veriyordu; buradaki yalnız yerleşimdir."""
    metin = _sonuc(ornek, 'besleme')
    assert 'yerleşim varsayımıdır' in metin and 'Çalkantı bölümünde' in metin
