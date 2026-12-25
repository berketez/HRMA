"""Yeni sıvı sayfası /calculate_liquid'e eski sayfanın gövdesini BİT BİT gönderir.

İki sayfa gerçek tarayıcıda aynı kullanıcı adımlarıyla sürülür (tuşla yazma,
seçim), Hesapla'nın gönderdiği istek gövdesi yakalanır ve bayt bayt
karşılaştırılır. Hesap koşmaz: istek yakalanınca kesilir. Otomatik dolan
itici özellikleri gerçek uçtan gelir.
"""
from urllib.parse import quote

import pytest

ORNEK = '?project=' + quote('Example Liquid LOX-RP1 25kN')
yaz = lambda alan, deger: ('yaz', alan, deger)          # noqa: E731
sec = lambda alan, deger: ('sec', alan, deger)          # noqa: E731

SENARYO = {
    'ornek_proje': (ORNEK, []),
    'bos_form_zorunlu_alanlar': ('', [
        yaz('thrust', '12000'), yaz('chamber_pressure', '35'),
        yaz('mixture_ratio', '2.3'), yaz('nozzle_expansion_ratio', '9')]),
    'yakit_metan': (ORNEK, [sec('fuel_type', 'methane')]),
    'yakit_lh2_oks_n2o4': (ORNEK, [sec('fuel_type', 'lh2'),
                                   sec('oxidizer_type', 'n2o4')]),
    'elle_yogunluk_sonra_yakit': (ORNEK, [
        yaz('fuel_density', '805'), yaz('fuel_viscosity', '0.002'),
        sec('fuel_type', 'mmh')]),
    'elle_oksitleyici_viskozitesi': (ORNEK, [
        yaz('oxidizer_viscosity', '0.0002'), sec('fuel_type', 'lh2')]),
    'basinc_beslemeli': (ORNEK, [sec('engine_cycle', 'pressure_fed'),
                                 yaz('feed_pressure', '88')]),
    'kademeli_on_yakici': (ORNEK, [sec('engine_cycle', 'staged_combustion'),
                                   sec('preburner_type', 'ox_rich')]),
    'pintle': (ORNEK, [
        sec('injector_type', 'pintle'), yaz('pintle_diameter', '30'),
        yaz('annular_gap', '1.2'), yaz('pintle_radial_hole_count', '24')]),
    'irtifa_ortami': (ORNEK, [sec('design_ambient_mode', 'altitude'),
                              yaz('design_ambient_altitude_m', '20000')]),
    'vakum_ortami': (ORNEK, [sec('design_ambient_mode', 'vacuum')]),
    'ablatif_film': (ORNEK, [sec('cooling_type', 'ablative'),
                             yaz('film_cooling_percent', '6')]),
    'kabuk_civata_hat': (ORNEK, [
        sec('closeout_material', 'inconel_718'),
        yaz('closeout_thickness', '3.1'), yaz('closure_bolt_count', '12'),
        sec('closure_bolt_size', 'M10'), sec('feed_line_material', 'ss_304'),
        yaz('feed_line_length_m', '1.75'),
        sec('pressurization_type', 'helium')]),
    'bosaltilan_alanlar': (ORNEK, [
        yaz('chamber_wall_thickness', ''), yaz('max_burn_duration', ''),
        yaz('chamber_diameter', '150'), yaz('film_cooling_percent', '')]),
    'zorunlu_alan_bos': (ORNEK, [yaz('thrust', '')]),
}


def _govde(tarayici, yeni, sorgu, adimlar):
    b, taban = tarayici
    s = b.new_page()
    yakalanan = []
    s.route('**/calculate_liquid',
            lambda r: (yakalanan.append(r.request.post_data), r.abort()))
    try:
        s.goto(taban + ('/yeni/sivi' if yeni else '/liquid') + sorgu)
        if yeni:
            s.wait_for_function(
                "document.documentElement.dataset.hazir === '1'")
            s.evaluate("document.querySelectorAll('.gr .ic')"
                       ".forEach(e => { e.hidden = false; })")
        s.wait_for_load_state('networkidle')
        s.wait_for_timeout(1200)
        for tur, alan, deger in adimlar:
            if tur == 'yaz':
                s.locator('#' + alan).click()
                s.keyboard.press('ControlOrMeta+a')
                s.keyboard.press('Backspace')
                s.keyboard.type(deger)
                s.keyboard.press('Tab')
            else:
                s.select_option('#' + alan, deger)
                s.wait_for_load_state('networkidle')
                s.wait_for_timeout(300)
        s.wait_for_load_state('networkidle')
        s.wait_for_timeout(300)
        if yeni:
            s.click('#hesapla')
        else:
            s.evaluate('() => { calculateLiquid(); }')
        s.wait_for_timeout(300)
    finally:
        s.close()
    assert len(yakalanan) == 1
    return yakalanan[0].encode('utf-8')


@pytest.mark.parametrize('ad', list(SENARYO))
def test_govde_bit_ayni(tarayici, ad):
    sorgu, adimlar = SENARYO[ad]
    assert _govde(tarayici, True, sorgu, adimlar) == \
        _govde(tarayici, False, sorgu, adimlar)
