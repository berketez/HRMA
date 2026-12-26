"""3.1.0 zorlama sınaması, kulvar Z3: katı, hibrit ve yapı (26 Ara 2026).

Beklenen sayılar bu dosyada kapalı formla kurulur ya da ürünün fiziksel
kuralından (kenarda sıçrama yok) çıkar; bugünkü çıktı kilitlenmez.
Bulgular: ~/HRMA-calisma/2026-12-25/zorlama/Z1.md, Z3.md, Z4.md, Z6.md.
"""
import contextlib
import io
import json
import math
from pathlib import Path

import pytest

from hrma.analysis import flight_vehicle as fv

KOK = Path(__file__).resolve().parents[1]
VERIMLER = ('nozzle_efficiency', 'combustion_efficiency', 'cf_efficiency',
            'overall_efficiency', 'kinetic_efficiency', 'discharge_coeff',
            'two_phase_loss', 'divergence_loss')


@pytest.fixture(scope='module')
def istemci():
    with contextlib.redirect_stdout(io.StringIO()):
        from hrma.app import app
    return app.test_client()


def _alanlar(ad):
    return json.loads((KOK / 'examples' / (ad + '.hrma')).read_text(
        encoding='utf-8'))['inputs']['fields']


def _iste(istemci, yol, govde):
    with contextlib.redirect_stdout(io.StringIO()):
        return istemci.post(yol, json=govde)


def _kati(istemci, sil=(), **ek):
    alan = dict(_alanlar('Example Solid KNDX BATES 75mm'), **ek)
    govde = fv.page_payload('solid', alan)
    for k in sil:
        govde.pop(k, None)
    return _iste(istemci, '/calculate_solid', govde)


def _aluminyumlu(istemci, cap_mm, bar):
    """Verim alanı boş, %18 alüminyumlu tek taneli motor."""
    cek = .35 * cap_mm
    return _kati(
        istemci, VERIMLER, web_thickness='', propellant_type='apcp',
        propellant_name='apcp', burn_rate_preset='apcp',
        burn_rate_a=.0022334, burn_rate_n=.35, density=1810, flame_temp='',
        molecular_weight='', gamma='', char_velocity='', heat_value='',
        outer_diameter=cap_mm, core_diameter=cek,
        grain_length=(3 * cap_mm + cek) / 2, grain_count=1,
        chamber_pressure=bar, expansion_ratio='', exit_diameter='',
        throat_diameter='', erosion_factor=0, test_altitude='')


# --- 1. İki fazlı kayıp, veri penceresinin kenarında ------------------------

def _kayip(cap_mm, bar):
    """İtki katsayısına giren kayıp [%] ve uzatılan girdiler (motor sınıfı)."""
    from hrma.engines.solid_rocket_engine import SolidRocketEngine
    cek = .35 * cap_mm
    with contextlib.redirect_stdout(io.StringIO()):
        m = SolidRocketEngine(
            grain_type='bates', propellant_type='apcp',
            chamber_diameter=cap_mm, core_diameter=cek,
            grain_length=(3 * cap_mm + cek) / 2, chamber_pressure=bar,
            burn_rate_a=.0022334, burn_rate_n=.35)
        d = m._two_phase_module_state()
    return d['loss_percent'], [e['input'] for e in
                               d.get('extended_inputs', [])]


@pytest.mark.parametrize('cap_mm', [100, 500])   # boğaz 11 mm ve 56 mm
def test_iki_fazli_kayip_basinc_kenarinda_sicramaz(cap_mm):
    """137,9 bar geçilince kayıp %4-5'ten sıfıra düşüyordu."""
    ic, dis, uzak = (_kayip(cap_mm, b) for b in (137.8, 138., 200.))
    assert dis[0] == pytest.approx(ic[0], abs=.05)
    assert uzak[0] > 3
    assert ic[1] == [] and dis[1] == uzak[1] == ['chamber_pressure_bar']


def test_uzatilan_kayip_ispye_girer_ve_yazilir(istemci):
    y = _aluminyumlu(istemci, 100, 138.0).get_json()
    tp = y['delivered_performance_basis']['two_phase_loss']
    assert tp['applied_to_isp'] is True and tp['applied_loss_percent'] > 4
    kod = {w['code']: w for w in y['design_warnings']}
    uyari = kod['warn.solid.two_phase_extended_pressure']
    assert uyari['params']['pressure_bar'] == 138.0
    assert 'EXTENDED' in y['two_phase_loss'][
        'two_phase_correction_status_basis']


@pytest.mark.parametrize('alan, pencere, kenar', [
    ('chamber_pressure', 'chamber_pressure_bar', 0),
    ('chamber_pressure', 'chamber_pressure_bar', 1),
    ('throat_diameter', 'throat_diameter_m', 0),
    ('throat_diameter', 'throat_diameter_m', 1),
    ('condensed_mass_fraction', 'condensed_mass_fraction', 1),
    ('residence_time_ms', 'residence_time_ms', 0),
    ('residence_time_ms', 'residence_time_ms', 1),
    ('particle_diameter_um', 'particle_diameter_um', 1)])
def test_kenarda_tutulan_kayip_sureklidir(alan, pencere, kenar):
    from hrma.analysis.two_phase_loss import VALIDITY_RANGES, TwoPhaseLoss
    sinir = VALIDITY_RANGES[pencere]['range'][kenar]
    girdi = dict(condensed_mass_fraction=.34, throat_diameter=.1,
                 chamber_pressure=70., residence_time_ms=30.)
    if alan == 'particle_diameter_um':
        girdi.pop('residence_time_ms')
    disari = 1.5 if kenar else .5
    m = TwoPhaseLoss()
    tam = m.evaluate(**{**girdi, alan: sinir})
    dis = m.evaluate(**{**girdi, alan: sinir * disari},
                     hold_at_window_edge=True)
    assert dis['two_phase_loss_pct'] == tam['two_phase_loss_pct'] > 0
    assert dis['valid'] is False
    tutulan, = dis['held_inputs']
    assert (tutulan['input'], tutulan['held_at']) == (pencere, sinir)
    # Sözleşme değişmedi: istenmezse pencere dışında sayı yok.
    assert m.evaluate(**{**girdi, alan: sinir * disari})[
        'two_phase_loss_pct'] is None


def test_seker_yakitin_kaybi_uzatilmaz(istemci):
    """K çapası alüminyum oksit verisidir; KN-şeker egzozuna taşınmaz."""
    y = _kati(istemci, VERIMLER).get_json()
    assert y['two_phase_loss']['two_phase_loss_pct'] is None
    metin = next(w for w in y['design_warnings'] if w['code'] ==
                 'warn.solid.two_phase_correction_unverified_no_estimate')
    assert 'does not mean the loss is zero' in metin['fallback']


# --- 2. Yanma hızı tavanı ---------------------------------------------------

def _hizli(istemci, mm_s):
    """70 bar'da istenen yanma hızını veren özel yakıt (erozif kapalı)."""
    return _kati(istemci, web_thickness='', burn_rate_preset='custom',
                 burn_rate_n=.35, burn_rate_a=mm_s / 1e3 / 70 ** .35,
                 chamber_pressure=70, core_diameter=55, erosive_k=0,
                 initial_temp=293.15,
                 erosive_k_override=True, erosion_factor=0)


@pytest.mark.parametrize('mm_s', [110, 200])
def test_hiz_tavanini_asan_istek_adiyla_reddedilir(istemci, mm_s):
    r = _hizli(istemci, mm_s)
    y = r.get_json()
    assert r.status_code == 422, y
    k = y['invalid_fields'][0]
    assert k['field'] == 'burn_rate_a'
    assert k['reason'] == 'burning_rate_above_solver_limit'
    assert k['burning_rate_mm_s'] == pytest.approx(mm_s, rel=.01)
    assert k['maximum_mm_s'] == 100
    from tests.test_v3_kucuk import _sunucu_metni
    tr = _sunucu_metni([y['message']])[0]
    assert tr.startswith('Tasarım yayımlanmadı: yanma hızı')
    assert f'{mm_s} mm/s' in tr and 'sınırı 100 mm/s' in tr


def test_tavanin_altindaki_hiz_istenen_sureyi_verir(istemci):
    r = _hizli(istemci, 95)
    y = r.get_json()
    assert r.status_code == 200, y
    alan = _alanlar('Example Solid KNDX BATES 75mm')
    web = (float(alan['outer_diameter']) - 55) / 2      # mm, silindir tane
    # Basınç yanma alanıyla biraz oynar; süre web/hız'dan %10 içinde ayrılır.
    assert y['burn_time'] == pytest.approx(web / 95, rel=.10)


# --- 3. Kapağın dayanımı hangi sıcaklıkta -----------------------------------

@pytest.fixture(scope='module')
def yapi():
    from hrma.analysis.structural_analysis import StructuralAnalyzer
    return StructuralAnalyzer()


def _kap(yapi, cidar_K, **ek):
    girdi = dict(chamber_pressure=50., chamber_diameter=.15, chamber_length=.6,
                 throat_diameter=.03, thrust=5000.,
                 wall_temperature_hot=cidar_K, wall_temperature_cold=cidar_K)
    govde = {k: ek.pop(k) for k in list(ek) if k.startswith('actual_')}
    girdi.update(ek)
    return yapi.analyze_structure(girdi, 'steel_4130',
                                  design_safety_factor=2.5, **govde)


def _akma(yapi, T):
    """Malzeme kaydının düşürme eğrisinden elle ara değer [Pa]."""
    m = yapi.materials['steel_4130']
    n = sorted((float(a), float(b)) for a, b in m['derating_curve'].items())
    c = T - 273.15
    (x0, y0), (x1, y1) = next((p, q) for p, q in zip(n, n[1:])
                              if p[0] <= c <= q[0])
    return m['yield_strength'] * (y0 + (y1 - y0) * (c - x0) / (x1 - x0))


def test_sicak_kapagin_emniyeti_o_sicaklikta_verilir(yapi):
    """Oda sıcaklığında 2,5'e boyutlanan kapak 800 K'de 2,5 veremez."""
    t = _kap(yapi, 300.)['end_cap_analysis']['head_thickness_used_mm'] / 1e3
    kapak = _kap(yapi, 800., actual_end_cap_thickness=t)['end_cap_analysis']
    # 2:1 elipsoidal kapak, UG-32(d): sigma = P (D/t + 0,2) / 2
    sigma = 1.5 * 50e5 * (.15 / t + .2) / 2
    assert kapak['head_safety_factor'] == pytest.approx(
        _akma(yapi, 800.) / sigma, rel=1e-3)
    assert kapak['head_safety_factor'] < 1.5
    assert kapak['head_strength_temperature_K'] == pytest.approx(800.)
    assert 'hot chamber wall temperature' in kapak['head_strength_basis']


def test_oksitleyici_kubbesi_cidar_kadar_isinmis_sayilmaz(yapi):
    """Enjektörün önündeki kapak yanma gazını görmez; künye bunu yazar."""
    kapak = _kap(yapi, 800., head_pressure_bar=60.)['end_cap_analysis']
    assert kapak['yield_strength_used_MPa'] == pytest.approx(
        yapi.materials['steel_4130']['yield_strength'] / 1e6)
    assert kapak['head_strength_temperature_K'] is None
    assert kapak['head_strength_basis'].startswith('room-temperature yield')


def test_kapak_metni_dusurulmemis_dayanima_dusuruldu_demez(istemci, yapi):
    kati = _kati(istemci).get_json()['structural_analysis']['end_cap_analysis']
    for kapak in (kati, _kap(yapi, 800., head_pressure_bar=60.)[
            'end_cap_analysis']):
        assert 'derated' not in json.dumps(kapak)
        assert 'room-temperature yield' in kapak['head_strength_basis']


# --- 4. Burkulmada yayımlanan kritik gerilme --------------------------------

def _burk(yapi, r, t, L, F=3000., **ek):
    return yapi._check_buckling(0., r, t, L, dict(yapi.materials['steel_4130']),
                                axial_compression_force=F, **ek)


@pytest.mark.parametrize('r, t, L, mod', [
    (.0516, .00216, .745, 'column_yield_limited'),   # örnek hibrit ölçüsü
    (.075, .003, 15., 'column_elastic'),             # uzun ince gövde
    (.5, .0008, 1., 'shell_buckling')])              # r/t = 625, ince kabuk
def test_kritik_gerilme_uc_sinirin_en_kucugudur(yapi, r, t, L, mod):
    m = yapi.materials['steel_4130']
    E, nu, sy = m['elastic_modulus'], m['poisson_ratio'], m['yield_strength']
    gama = 1 - .901 * (1 - math.exp(-math.sqrt(r / t) / 16))      # SP-8007
    kabuk = gama * E / math.sqrt(3 * (1 - nu ** 2)) * t / r
    euler = math.pi ** 2 * E * r ** 2 / 2 / L ** 2
    sutun = euler if euler <= sy / 2 else sy * (1 - sy / 4 / euler)
    beklenen = min(kabuk, sy, sutun)
    b = _burk(yapi, r, t, L)
    assert b['governing_critical_stress_MPa'] == pytest.approx(
        beklenen / 1e6, rel=1e-9)
    assert b['governing_buckling_safety_factor'] == pytest.approx(
        beklenen / (3000. / (2 * math.pi * r * t)), rel=1e-9)
    assert b['governing_buckling_mode'] == mod
    assert b['critical_axial_buckling_stress_MPa'] <= sy / 1e6


def test_panel_ve_emniyet_ozeti_ayni_burkulma_sayisini_verir(yapi):
    """Rapor ve ekran özeti ``safety_factors``i, panel bloğun kendisini okur."""
    r = _kap(yapi, 293.15)
    b = r['buckling_analysis']
    assert r['safety_analysis']['safety_factors']['buckling_axial'] == \
        b['governing_buckling_safety_factor']
    # Emniyet akma/gerilme oranını geçemez (örnek hibritte 868 yazıyordu).
    assert b['governing_buckling_safety_factor'] <= yapi.materials[
        'steel_4130']['yield_strength'] / 1e6 / b['applied_axial_stress_MPa']


def test_dis_basinc_burkulmasi_orta_yaricapla(yapi):
    m = yapi.materials['steel_4130']
    for t in (.003, .010):
        p = m['elastic_modulus'] / 4 / (1 - m['poisson_ratio'] ** 2) * (
            t / (.075 + t / 2)) ** 3
        assert _burk(yapi, .075, t, .6)['critical_external_pressure_bar'] == \
            pytest.approx(p / 1e5, rel=1e-9)


def test_sicak_cidarda_burkulma_siniri_o_sicakligin_akmasidir(yapi):
    b = _kap(yapi, 800.)['buckling_analysis']
    assert b['governing_critical_stress_MPa'] <= _akma(yapi, 800.) / 1e6 * 1.001


# --- 5. Regüleli hibritte itki katsayısı oda basıncını izler ----------------

@pytest.fixture(scope='module')
def lox_motoru():
    from hrma.engines.hybrid_rocket_engine import HybridRocketEngine
    with contextlib.redirect_stdout(io.StringIO()):
        m = HybridRocketEngine(
            thrust=5000, burn_time=60, of_ratio=2.2, chamber_pressure=30,
            oxidizer_type='lox', fuel_type='htpb', regression_a=3.04e-5,
            regression_n=.681, fuel_density=920,
            uq_mode=True)            # yan bloklar atlanır, eğri aynı
        m.calculate()
    return m


def _mach(eps, g):
    lo, hi = 1.0001, 50.
    for _ in range(100):
        x = (lo + hi) / 2
        oran = ((2 / (g + 1)) * (1 + (g - 1) / 2 * x * x)) ** (
            (g + 1) / 2 / (g - 1)) / x
        lo, hi = (x, hi) if oran < eps else (lo, x)
    return lo


def test_reguleli_itki_katsayisi_basinci_izler(lox_motoru):
    """F = C_F(P_c) P_c A_t; C_F burada Sutton Eş. 3-30'dan elle kurulur."""
    m = lox_motoru
    g, eps, pa = m.gamma, m.epsilon, 1.01325
    pr = (1 + (g - 1) / 2 * _mach(eps, g) ** 2) ** (-g / (g - 1))
    mom = m.lambda_eff * math.sqrt(
        2 * g * g / (g - 1) * (2 / (g + 1)) ** ((g + 1) / (g - 1))
        * (1 - pr ** ((g - 1) / g)))
    F, P = m._thrust_history, m._pc_history
    assert P[-1] < .93 * P[0]                    # basınç gerçekten düşüyor

    def cf(p):
        return mom + eps * (pr - pa / p)
    for i in range(0, len(F), max(1, len(F) // 20)):
        beklenen = F[0] * P[i] * cf(P[i]) / (P[0] * cf(P[0]))
        assert F[i] == pytest.approx(beklenen, rel=1e-4)
    assert F[-1] < .99 * F[0] * P[-1] / P[0]     # sabit C_F bunu verirdi


def test_reguleli_egri_gecici_cozucuyle_ortusur(lox_motoru):
    """İkinci yol: kendi adım denklemini çözen geçici balistik modülü."""
    from hrma.analysis.transient_ballistics import TransientBallistics
    with contextlib.redirect_stdout(io.StringIO()):
        r = TransientBallistics(lox_motoru, 'regulated').solve()
    assert lox_motoru._thrust_history[-1] == pytest.approx(
        r['thrust'][-1], rel=1e-3)


# --- 6. Eksik ya da yanıltıcı metinler --------------------------------------

def test_tasma_sinirinin_ustundeki_aki_kritik_uyari_verir(lox_motoru):
    m = lox_motoru
    once = list(m.design_warnings)
    try:
        for aki, var in ((599., False), (5000., True)):
            m.design_warnings = []
            m._assess_tested_flux(aki)
            k = [w for w in m.design_warnings
                 if w['code'] == 'warn.hybrid.oxidizer_flux_flooding']
            assert bool(k) is var
        assert k[0]['severity'] == 'critical'
        assert k[0]['params'] == {'flux': 5000, 'limit': 600}
    finally:
        m.design_warnings = once


@pytest.mark.parametrize('n, var', [(.60, False), (.95, True)])
def test_yuksek_yanma_ussu_duyarliligini_yazar(istemci, n, var):
    y = _kati(istemci, burn_rate_preset='custom', burn_rate_n=n,
              burn_rate_a=.0125 / 40 ** n, chamber_pressure=40).get_json()
    k = [w for w in y['design_warnings']
         if w['code'] == 'warn.solid.burn_rate_exponent_sensitive']
    assert bool(k) is var
    if var:    # P ~ a^(1/(1-n)): 1,01^20 = 1,220
        assert k[0]['params']['pressure_change_percent'] == 22.0
    # Aynı yanıtta: burkulmaya bakılmadığı yazılır, sayı verilmez.
    b = y['structural_analysis']['buckling_analysis']
    assert b['buckling_status'] == 'NOT_EVALUATED' and 'not checked' in b[
        'reason']
    assert 'warn.solid.case_buckling_not_checked' in {
        w['code'] for w in y['design_warnings']}


@pytest.mark.parametrize('ek', [{'initial_temperature': 230.},
                                {'liquid_fill_fraction': .99}])
def test_tank_reddi_ingilizce_yazilir(ek):
    from hrma.analysis.tank_blowdown import N2OTankBlowdown
    with pytest.raises(ValueError) as e:
        N2OTankBlowdown(.02, **ek)
    assert str(e.value).isascii()


def test_tank_reddinin_turkcesi_var():
    from tests.test_v3_kucuk import _sunucu_metni
    tr = _sunucu_metni([
        'the blowdown model could not run for this design: the tank '
        'temperature of 230.0 K is outside the 240-306 K range of the N2O '
        'tank model'])[0]
    assert tr.startswith('boşalma modeli') and '240-306 K' in tr


# --- 7. Basınçlandırma şişesi hibritin kuru kütlesinde ----------------------

def _tankli(kaynak):
    """20 kN, 20 s LOX motorunun tank ölçüsü: 113 L, 50 bar."""
    kap = {'tank_pressure_source': kaynak, 'meop_bar': 50.,
           'shell_mass_kg': 17.8,
           'dimensions': {'diameter': 386.5, 'cylinder_length_mm': 837.,
                          'head_depth_mm': 96.6}}
    return {'oxidizer_tank_pressure_vessel': kap, 'warnings': [],
            'structural_analysis': {'weight_analysis': {
                'chamber_weight': 300., 'total_weight': 300.}},
            'design_summary': {'key_dimensions': {
                'dry_mass_estimate_kg': 300., 'total_mass_kg': 400.}}}


def test_kullanicinin_basincini_tutan_sise_kuru_kutlede():
    from hrma.engines import hybrid_rocket_engine as h
    r = _tankli('user')
    assert h.apply_oxidizer_tank_to_dry_mass(r)
    w = r['structural_analysis']['weight_analysis']
    kd = r['design_summary']['key_dimensions']
    sise, gaz = w['pressurant_bottle_weight'], w['pressurant_gas_weight']
    # Elle: adyabatik şişe bağıntısı (Sutton & Biblarz, Böl. 6)
    # m0 = p V / (R T0) x k / (1 - p_son / p0); 200 bar şişe, son basınç
    # tankın 1,1 katı, tankın %95'i boşalır, 293,15 K.
    hacim = math.pi / 4 * .3865 ** 2 * (.837 + 4 / 3 * .0966)
    RT = 2077.1 * 293.15
    m0 = 50e5 * hacim / .95 / RT * (5 / 3) / (1 - 55 / 200)
    assert gaz == pytest.approx(m0, rel=5e-3)
    # Küre: t = p r / 2 sigma, Ti-6Al-4V 4430 kg/m³, sigma = 950 / 3,5 MPa;
    # hacim gerçek gaz yoğunluğundan (Z = 1,095 @ 200 bar).
    r = (3 * 1.095 * gaz * RT / 200e5 / 4 / math.pi) ** (1 / 3)
    t = 200e5 * r / (2 * 950e6 / 3.5)
    assert sise == pytest.approx(
        4430 * 4 / 3 * math.pi * ((r + t) ** 3 - r ** 3), rel=5e-3)
    # Yazılan basınç hesabın kullandığıdır.
    from hrma.analysis.pressurant_sizing import DEFAULT_STORAGE_PRESSURE
    assert f'at {DEFAULT_STORAGE_PRESSURE / 1e5:.0f} bar' in \
        w['pressurant_basis']
    toplam = 300. + 17.8 + sise + gaz
    assert w['total_weight'] == pytest.approx(toplam, rel=1e-12)
    assert kd['dry_mass_estimate_kg'] == pytest.approx(toplam, rel=1e-12)
    assert kd['total_mass_kg'] == pytest.approx(100. + toplam, rel=1e-12)
    assert sum(w['weight_breakdown'].values()) == pytest.approx(100.)
    assert 'pressurant bottle' in kd['dry_mass_basis']


def test_kendinden_basincli_tankta_sise_yok():
    from hrma.engines import hybrid_rocket_engine as h
    r = _tankli('self_pressurised')
    h.apply_oxidizer_tank_to_dry_mass(r)
    w = r['structural_analysis']['weight_analysis']
    assert w['total_weight'] == 317.8 and 'pressurant_bottle_weight' not in w


# --- 8. Besleme yolunun itkiye girmeyen iki belirsizliği --------------------

def _besleme(l_over_d=1.23, hat=(None, None)):
    """Örnek hibritin ölçüleri: 1,25 kg/s N2O, 30 bar, enjektör payı 20,5."""
    from types import SimpleNamespace

    from hrma.engines.hybrid_rocket_engine import HybridRocketEngine
    m = SimpleNamespace(
        P_c=30., mdot_ox=1.25, mdot_f=.208, n=.555, oxidizer_type='n2o',
        feed_line_length_m=hat[0], feed_line_inner_diameter_mm=hat[1],
        _get_oxidizer_density=lambda: 785.)
    r = {'warnings': [], 'injector_design_detail': {'ox_circuit': {
        'flow_model': 'NHNE', 'delta_p_bar': 20.5, 'l_over_d': l_over_d,
        'nhne': {'mdot_hem_kg_s': .953, 'mdot_spi_kg_s': 1.858}}}}
    HybridRocketEngine._warn_unmeasured_feed(m, r)
    return {w['code']: w['params'] for w in r['warnings']}


def test_kisa_delikte_debi_araligi_ve_oda_basinci_yazilir():
    p = _besleme()['warn.hybrid.injector_short_orifice']
    assert (p['low'], p['high'], p['used']) == (.95, 1.86, 1.25)
    # Yazılan basınçta kütle dengesi kapanır: P/30 = üretilen/1,458.
    P = p['pressure_bar']
    ox = 1.858 * math.sqrt((50.5 - P) / 20.5)
    uretilen = ox + .208 * (ox / 1.25) ** .555
    assert P / 30 == pytest.approx(uretilen / 1.458, rel=5e-3)
    assert 'warn.hybrid.injector_short_orifice' not in _besleme(3.)


def test_hat_kaybi_enjektor_payinin_yuzde_besini_gecince_yazilir():
    kod = 'warn.hybrid.feed_line_loss_not_in_thrust'
    p = _besleme(hat=(1.5, 10.))[kod]
    # Swamee-Jain ile elle: V = 20,3 m/s, Re = 2,5e6, f = 0,0135.
    V = 1.25 / (785 * math.pi / 4 * .01 ** 2)
    f = .25 / math.log10(1.5e-4 / 3.7
                         + 5.74 / (785 * V * .01 / 6.3e-5) ** .9) ** 2
    assert p['loss_bar'] == pytest.approx(
        f * 150 * 785 * V * V / 2 / 1e5, abs=.15)
    assert p['velocity_m_s'] == pytest.approx(V, abs=.06)
    assert kod not in _besleme(hat=(1.5, 20.)) and kod not in _besleme()


# --- 9. Hibritte akan oda cidarı --------------------------------------------

@pytest.mark.parametrize('cidar_mm, kod, siddet', [
    (.5, 'warn.hybrid.chamber_wall_yields', 'critical'),
    (1.2, 'warn.hybrid.chamber_wall_below_target', 'warning'),
    (3., None, None)])
def test_akan_oda_cidari_kritik_uyari_verir(yapi, cidar_mm, kod, siddet):
    from types import SimpleNamespace

    from hrma.engines.hybrid_rocket_engine import HybridRocketEngine
    r = {'warnings': [], 'structural_analysis': yapi.analyze_structure(
        dict(chamber_pressure=30., chamber_diameter=.1032,
             chamber_length=.745, throat_diameter=.03, thrust=3000.,
             wall_temperature_hot=293.15, wall_temperature_cold=293.15),
        'ss_304', design_pressure_factor=1., design_safety_factor=2.5,
        actual_wall_thickness=cidar_mm / 1e3)}
    HybridRocketEngine._warn_wall_below_target(SimpleNamespace(P_c=30.), r)
    if kod is None:
        assert r['warnings'] == []
        return
    w, = r['warnings']
    assert (w['code'], w['severity']) == (kod, siddet)
    # İnce cidar elle: 215 MPa / (30 bar x 51,6 mm / t)
    assert w['params']['safety_factor'] == pytest.approx(
        215 / (3. * 51.6 / cidar_mm), abs=.02)
