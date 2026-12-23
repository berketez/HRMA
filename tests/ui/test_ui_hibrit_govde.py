"""Yeni hibrit sayfası /calculate'e eski sayfanın gövdesini BİT BİT gönderir.

İki sayfa gerçek tarayıcıda aynı kullanıcı adımlarıyla sürülür (tuşla yazma,
seçim, sekme değiştirme), Hesapla'nın gönderdiği istek gövdesi yakalanır ve
bayt bayt karşılaştırılır. Hesap koşmaz: istek yakalanınca kesilir. Otomatik
dolan yakıt ve oksitleyici özellikleri gerçek uçlardan gelir.
"""
from urllib.parse import quote

import pytest

ORNEK = '?project=' + quote('Example Hybrid N2O-HTPB 3kN')
yaz = lambda alan, deger: ('yaz', alan, deger)          # noqa: E731
sec = lambda alan, deger: ('sec', alan, deger)          # noqa: E731
kip = lambda ad, deger: ('kip', ad, deger)              # noqa: E731
isaret = lambda alan: ('isaret', alan, None)            # noqa: E731

SENARYO = {
    'ornek_proje': (ORNEK, []),
    'bos_form_varsayilanlar': ('', []),
    'bos_form_yazilan': ('', [
        yaz('motor_name', 'Deneme-7'), yaz('thrust', '1500'),
        yaz('burn_time', '8'), yaz('chamber_pressure', '25'),
        yaz('of_ratio', '6.5')]),
    'yakit_parafin': (ORNEK, [sec('fuel_type', 'paraffin')]),
    'oksitleyici_lox': (ORNEK, [sec('oxidizer_type', 'lox'),
                                yaz('oxidizer_temp', '90'),
                                yaz('of_ratio', '2.3')]),
    'oksitleyici_h2o2': (ORNEK, [sec('oxidizer_type', 'h2o2')]),
    'oksitleyici_sicakligi': (ORNEK, [yaz('oxidizer_temp', '285')]),
    'elle_gerileme': (ORNEK, [yaz('regression_a', '0.00005'),
                              yaz('regression_n', '0.6'),
                              yaz('fuel_density', '930')]),
    'kullanici_tank_basinci': (ORNEK, [
        sec('tank_pressure_source', 'user'), yaz('tank_pressure', '60')]),
    'toplam_impuls_kipi': (ORNEK, [kip('tasarim', 'total_impulse'),
                                   yaz('total_impulse', '24000'),
                                   yaz('burn_time_impulse', '12')]),
    'irtifa_profili': (ORNEK, [kip('ortam', 'profile'),
                               yaz('alt_start', '1200'),
                               yaz('alt_end', '9000'),
                               yaz('alt_points', '7')]),
    'tasarim_irtifasi': (ORNEK, [yaz('single_altitude', '2500')]),
    'sahada_olculen_basinc': (ORNEK, [yaz('single_pressure', '0.912')]),
    'pintle': (ORNEK, [
        sec('injector_type', 'pintle'), yaz('pintle_diameter', '14'),
        yaz('annular_gap', '0.8'), yaz('pintle_radial_hole_count', '12'),
        sec('secondary_holes', 'tangential'),
        yaz('pintle_tangential_angle', '30')]),
    'girdap_enjektoru': (ORNEK, [
        sec('injector_type', 'swirl'), yaz('n_slots', '4'),
        yaz('swirl_angle', '40')]),
    'carpisan_enjektor': (ORNEK, [
        sec('injector_type', 'impingement'), yaz('element_pairs', '6'),
        yaz('impingement_angle', '70')]),
    'es_eksenli_enjektor': (ORNEK, [
        sec('injector_type', 'coaxial'),
        yaz('coaxial_inner_flow_fraction', '0.55')]),
    'tasarim_paneli': (ORNEK, [
        yaz('wall_thickness', '6'), yaz('safety_factor', '3'),
        sec('cooling_channels', 'none'), yaz('pressure_drop_percent', '25'),
        yaz('n_holes_override', '10'), sec('nozzle_material', 'graphite'),
        yaz('ambient_temp', '285')]),
    'hat_port_artik_et': (ORNEK, [
        yaz('feed_line_length_m', '1.5'),
        yaz('feed_line_inner_diameter_mm', '12'), yaz('port_count', '3'),
        yaz('residual_web_thickness', '2'),
        yaz('discharge_coefficient', '0.7')]),
    'oda_ve_nozul': (ORNEK, [
        sec('nozzle_type', 'bell'), yaz('expansion_ratio', '6'),
        sec('combustion_type', 'finite'), yaz('contraction_ratio', '5'),
        yaz('chamber_diameter_input', '120'),
        yaz('combustion_efficiency', '93')]),
    'ucus_kapali_parasut': (ORNEK, [
        yaz('final_mass', '31'), yaz('reference_area', '20000'),
        yaz('launch_angle', '85'), yaz('wind_speed', '4'),
        yaz('parachute_area', '3'), yaz('parachute_cd', '1.4'),
        isaret('calculate_trajectory')]),
    'bosaltilan_alanlar': (ORNEK, [
        yaz('l_star', ''), yaz('mass_flux_chamber', ''),
        yaz('plate_thickness', ''), yaz('initial_port_diameter', '45'),
        yaz('drag_coefficient', '')]),
}
#: Eski sayfada ilk hesaptan önce gizli duran bölümler yazılabilsin.
ESKI_AC = """() => {
  for (const id of ['wall_thickness', 'n_holes_override', 'ambient_temp',
                    'cooling_channels', 'hole_pattern', 'drag_coefficient'])
    for (let e = document.getElementById(id); e; e = e.parentElement)
      if (getComputedStyle(e).display === 'none')
        e.style.setProperty('display', 'block', 'important');
}"""
SIRAYA_KOY = """(() => {
  const f = window.fetch.bind(window); let son = Promise.resolve();
  window.fetch = (u, s) => {
    if (typeof u !== 'string' || !u.includes('/api/oxidizer-properties'))
      return f(u, s);
    const y = son.then(() => f(u, s)); son = y.catch(() => {}); return y; };
})()"""
YENI_AC = """() => document.querySelectorAll('.gr .ic')
  .forEach(e => { e.hidden = false; })"""


def _govde(tarayici, yeni, sorgu, adimlar):
    b, taban = tarayici
    s = b.new_page()
    yakalanan = []
    s.route('**/calculate',
            lambda r: (yakalanan.append(r.request.post_data), r.abort()))
    # Eski sayfa, üst üste binen özellik isteklerinden HANGİSİ son dönerse onu
    # yazar (sunucu sırası karışınca eski sıcaklığın yoğunluğu kalabiliyor:
    # 785,1 yerine 786,3). Burada eski sayfanın istekleri de yeni sayfadaki
    # gibi sıraya konur; ölçülen şey kuralın kendisidir, sunucunun iş
    # parçacığı sırası değil.
    if not yeni:
        s.add_init_script(SIRAYA_KOY)
    try:
        s.goto(taban + ('/yeni/hibrit' if yeni else '/hybrid') + sorgu)
        if yeni:
            s.wait_for_function(
                "document.documentElement.dataset.hazir === '1'")
        s.wait_for_load_state('networkidle')
        s.wait_for_timeout(1200)
        s.evaluate(YENI_AC if yeni else ESKI_AC)
        for tur, alan, deger in adimlar:
            if tur == 'yaz':
                s.locator('#' + alan).click()
                s.keyboard.press('ControlOrMeta+a')
                s.keyboard.press('Backspace')
                s.keyboard.type(deger)
                s.keyboard.press('Tab')
            elif tur == 'isaret':
                s.locator('#' + alan).click()
            elif tur == 'kip':
                islev = {'tasarim': 'switchDesignTab',
                         'ortam': 'switchEnvironmentTab'}[alan]
                s.click(f'.kip[data-kip={alan}] [data-k={deger}]' if yeni else
                        f'button[onclick="{islev}(\'{deger}\')"]')
            else:
                s.select_option('#' + alan, deger)
                s.wait_for_load_state('networkidle')
                s.wait_for_timeout(300)
        s.wait_for_load_state('networkidle')
        s.wait_for_timeout(300)
        if yeni:
            s.click('#hesapla')
        else:
            s.evaluate('() => { calculate(); }')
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
