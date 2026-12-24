"""Yeni katı sayfası /calculate_solid'e eski sayfanın gövdesini BİT BİT gönderir.

İki sayfa gerçek tarayıcıda aynı kullanıcı adımlarıyla sürülür (tuşla yazma,
seçim, işaret kutusu, katalog satırı), Hesapla'nın gönderdiği istek gövdesi
yakalanır ve bayt bayt karşılaştırılır. İkinci hesap senaryolarında ilk hesap
gerçekten koşar: çözücünün forma yazdığı çıktı alanları da gövdeye girer.
"""
import json
from urllib.parse import quote

import pytest

ORNEK = '?project=' + quote('Example Solid KNDX BATES 75mm')
yaz = lambda alan, deger: ('yaz', alan, deger)          # noqa: E731
sec = lambda alan, deger: ('sec', alan, deger)          # noqa: E731
tus = lambda alan, metin: ('tus', alan, metin)          # noqa: E731
isaret = lambda alan: ('isaret', alan, None)            # noqa: E731
barut = lambda anahtar: ('barut', anahtar, None)        # noqa: E731
HESAPLA = ('hesapla', None, None)
KATALOGA_DON = ('don', None, None)
C_HESAPLA = ('cyildiz', None, None)

SENARYO = {
    'ornek_proje_bates': (ORNEK, []),
    'bos_form': ('', []),
    'yildiz': (ORNEK, [sec('grain_type', 'star'), yaz('star_points', '7'),
                       yaz('star_radius', '12')]),
    'finocyl_tusla_secim': (ORNEK, [tus('grain_type', 'Finocyl')]),
    'yivli_tusla_secim_elle_genislik': (ORNEK, [
        sec('grain_type', 'slotted'), yaz('slot_width', '3.5'),
        sec('grain_type', 'bates'), tus('grain_type', 'Slotted')]),
    'vagon_tekeri': (ORNEK, [
        sec('grain_type', 'wagon_wheel'), yaz('wagon_hole_count', '5'),
        yaz('wagon_hole_diameter', '14'), yaz('wagon_pitch_diameter', '40')]),
    'uctan_yanan': (ORNEK, [sec('grain_type', 'end_burner'),
                            yaz('grain_length', '120')]),
    'barut_secici_apcp': (ORNEK, [sec('propellant_type', 'apcp')]),
    'katalog_satiri_knsb': (ORNEK, [barut('knsb')]),
    'katalog_ezme_korunur': (ORNEK, [
        yaz('density', '1790'), yaz('burn_rate_a', '0.0009'),
        barut('apcp')]),
    'katalog_ezme_geri_al': (ORNEK, [
        yaz('density', '1790'), barut('apcp'), KATALOGA_DON]),
    'benim_degerim_kipleri': (ORNEK, [
        sec('thermo_source', 'user'), yaz('flame_temp', '1650'),
        yaz('char_velocity', '890'), sec('erosive_k_source', 'user'),
        yaz('erosive_k', '0.0003'), sec('temp_coeff_source', 'user'),
        yaz('temp_coeff', '0.0021'), sec('yield_strength_source', 'user'),
        yaz('yield_strength', '310')]),
    'c_yildiz_dugmesi': (ORNEK, [
        sec('thermo_source', 'user'), yaz('gamma', '1.14'), C_HESAPLA]),
    'c_yildiz_dugmesi_katalog_kipinde': (ORNEK, [C_HESAPLA]),
    'irtifa_basinc_kilidi': (ORNEK, [yaz('test_altitude', '8000')]),
    'irtifa_kilidi_acilir': (ORNEK, [
        yaz('atm_pressure', '90'), yaz('test_altitude', '3000'),
        yaz('test_altitude', '0')]),
    'kasa_kapak_inhibitor': (ORNEK, [
        sec('case_material', 'al_7075_t6'), yaz('case_thickness', '3.2'),
        yaz('closure_bolt_count', '8'), sec('closure_bolt_size', 'M6'),
        isaret('inhibit_front'), isaret('inhibit_outer'),
        yaz('grain_count', '4'), yaz('grain_gap', '3')]),
    'bosaltilan_alanlar': (ORNEK, [
        yaz('outer_diameter', ''), yaz('density', ''),
        yaz('safety_factor', ''), yaz('two_phase_loss', '0.93')]),
    'basinc_degisince_hiz_yasasi': (ORNEK, [yaz('chamber_pressure', '62')]),
    'ikinci_hesap_geri_besleme': (ORNEK, [HESAPLA]),
    'ikinci_hesap_baska_motor': (ORNEK, [
        yaz('case_mass', '1.234'), HESAPLA, yaz('core_diameter', '28'),
        sec('nozzle_material', 'copper')]),
}


def _bekle(s):
    s.wait_for_load_state('networkidle')
    s.wait_for_timeout(350)


def _adim(s, yeni, tur, alan, deger):
    if tur == 'yaz':
        s.locator('#' + alan).click()
        s.keyboard.press('ControlOrMeta+a')
        s.keyboard.press('Backspace')
        s.keyboard.type(deger)
        s.keyboard.press('Tab')
    elif tur == 'sec':
        s.select_option('#' + alan, deger)
    elif tur == 'tus':               # gerçek (isTrusted) change olayı
        s.focus('#' + alan)
        s.keyboard.type(deger)
        s.keyboard.press('Tab')
    elif tur == 'isaret':
        s.click('#' + alan)
    elif tur == 'barut':
        if yeni:
            s.click('#barutKatalogu')
            s.click(f'.kat tr[data-kayit={alan}]')
        else:
            s.evaluate('k => selectPropellantRow(k)', alan)
    elif tur == 'cyildiz':
        s.click('#cHesapla' if yeni
                else 'button[onclick^="calculateCharVelocity()"]')
    elif tur == 'don':
        s.click('#katalogBandi [data-don]' if yeni
                else '#catalogOverrideBanner button >> nth=0')
    elif tur == 'hesapla':
        s.evaluate('window.currentResults = null')
        if yeni:
            s.click('#hesapla')
        else:
            s.evaluate('() => { calculateSolid(); }')
        s.wait_for_function('!!window.currentResults', timeout=60000)
        s.wait_for_timeout(700)
    _bekle(s)


def _govde(tarayici, yeni, sorgu, adimlar):
    b, taban = tarayici
    s = b.new_page()
    hatalar, yakalanan = [], []
    s.on('pageerror', lambda e: hatalar.append(str(e)))
    try:
        s.goto(taban + ('/yeni/kati' if yeni else '/solid') + sorgu)
        if yeni:
            s.wait_for_function(
                "document.documentElement.dataset.hazir === '1'")
            s.evaluate("document.querySelectorAll('.gr .ic')"
                       ".forEach(e => { e.hidden = false; })")
        s.wait_for_load_state('networkidle')
        s.wait_for_timeout(1200)
        for tur, alan, deger in adimlar:
            _adim(s, yeni, tur, alan, deger)
        s.route('**/calculate_solid',
                lambda r: (yakalanan.append(r.request.post_data), r.abort()))
        if yeni:
            s.click('#hesapla')
        else:
            s.evaluate('() => { calculateSolid(); }')
        s.wait_for_timeout(300)
    finally:
        s.close()
    assert len(yakalanan) == 1
    if yeni:
        assert hatalar == []
    return yakalanan[0].encode('utf-8')


def fark(a, b):
    """Okunur fark: yalnız ayrışan anahtarlar."""
    x, y = json.loads(a), json.loads(b)
    return {k: (x.get(k), y.get(k)) for k in {**x, **y}
            if x.get(k) != y.get(k)}


@pytest.mark.parametrize('ad', list(SENARYO))
def test_govde_bit_ayni(tarayici, ad):
    sorgu, adimlar = SENARYO[ad]
    yeni = _govde(tarayici, True, sorgu, adimlar)
    eski = _govde(tarayici, False, sorgu, adimlar)
    assert yeni == eski, fark(yeni, eski)
