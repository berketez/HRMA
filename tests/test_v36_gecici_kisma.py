"""V36 GEÇİCİ REJİM: kısma haritası (``throttling``).

Ölçütler: docs/scofield/raw/OH/V310/gecici-rejim/olcutler.md, bölüm B.
"""
import math

import numpy as np
import pytest

from hrma.analysis import throttling as th
from hrma.analysis.liquid_network import chugging_analysis
from hrma.flow.separation import assess_separation
from tests.test_v36_gecici_baslatma import HYBRID, LIQUID


def motor(**k):
    e = th.liquid_throttle_input(LIQUID, {
        'combustion_delay_s': 0.0015, 'minimum_drop_ratio': 0.15, **k})
    return e


def hibrit(**k):
    return {**dict(
        oxidizer_flow_kg_s=HYBRID['mdot_ox'], fuel_flow_kg_s=HYBRID['mdot_f'],
        exponent=0.554, port_area_m2=math.pi / 4
        * HYBRID['port_diameter_initial'] ** 2, chamber_pressure_Pa=30e5,
        throat_area_m2=HYBRID['throat_area'], gamma=HYBRID['gamma'],
        area_ratio=HYBRID['expansion_ratio'], ambient_pressure_Pa=101325.0,
        thrust_N=3000.0, injector_drop_Pa=20.52509283127987e5,
        minimum_drop_ratio=0.15), **k}


def sinir(r, ad):
    return [s for s in r['limits'] if s['name'] == ad][0]


def test_b1_tam_itki_noktasi_motorun_yayimladigi():
    n = th.liquid_throttle(motor(), fractions=[1.0])['points'][0]
    assert n['chamber_pressure_bar'] == pytest.approx(50.0, rel=1e-9)
    assert n['injector_drop_bar'] == {
        'oxidizer': pytest.approx(20.0, rel=1e-9),
        'fuel': pytest.approx(20.0, rel=1e-9)}
    assert n['isp_s'] == pytest.approx(257.1140587482419, rel=1e-9)
    h = th.hybrid_throttle(hibrit(), fractions=[1.0])['points'][0]
    assert h['chamber_pressure_bar'] == pytest.approx(30.0, rel=1e-9)
    assert h['mixture_ratio'] == pytest.approx(6.0, rel=1e-9)


def test_b2_sabit_alanda_dusum_orani_debiyle_dogrusal():
    r = th.liquid_throttle(motor(), fractions=[0.8, 0.5, 0.2])
    for n in r['points']:
        assert n['injector_drop_ratio']['fuel'] == pytest.approx(
            0.4 * n['flow_fraction'], rel=1e-9)
    # Sınır kapalı formu: x = 0,15 / 0,40
    assert sinir(r, 'injector_stiffness')['flow_fraction'] == pytest.approx(
        0.375, rel=1e-9)


def test_b3_dusuk_frekans_siniri_iki_yanindan():
    e = {**motor(), 'chamber_model': 'isothermal'}
    x = sinir(th.liquid_throttle(e, fractions=[1.0]),
              'low_frequency')['flow_fraction']

    def kararli(y):
        return chugging_analysis(
            chamber_pressure_Pa=50e5 * y, points=40000,
            residence_time_s=e['residence_time_s'], circuits={
                a: dict(mass_flow_kg_s=c['mass_flow_kg_s'] * y,
                        injector_drop_Pa=20e5 * y * y, delay_s=0.0015)
                for a, c in e['circuits'].items()})['stable']
    assert 0.0 < x < 1.0
    assert kararli(1.01 * x) and not kararli(0.99 * x)


def test_b11_adyabatik_oda_sinirlari():
    f = th.adiabatic_chamber_factor
    assert complex(f(0.0, 1e-3, 1.2)) == 1.0
    assert complex(f(1e12j, 1e-3, 1.2)) == pytest.approx(1.2, rel=1e-6)
    # Doğrusallaştırılmış iki denklemin elle çözümü (π, τ), s = iω
    g, z = 1.2, 1.0j * 0.7
    a = np.array([[z + 1.0, -(z + 0.5)], [-(g - 1.0) / g * z, 1.0 + z]])
    pi = np.linalg.solve(a, np.array([1.0, 0.0]))[0]
    assert complex(f(0.7j / 1e-3, 1e-3, g)) == pytest.approx(
        pi * (1.0 + z), rel=1e-12)


@pytest.mark.parametrize('oda', ['adiabatic', 'isothermal'])
def test_b11_kisma_siniri_zaman_cozumuyle_ayni(oda):
    """Sınırın %3 altında bozuntu büyür, %3 üstünde söner (tam çözüm)."""
    from hrma.analysis import engine_transient as et
    from hrma.analysis import liquid_network_components as bl
    e = {**motor(), 'chamber_model': oda}
    x0 = sinir(th.liquid_throttle(e, fractions=[1.0]),
               'low_frequency')['flow_fraction']
    ox, yk = (e['circuits'][a]['mass_flow_kg_s'] for a in ('oxidizer',
                                                           'fuel'))
    gaz = et.GasModel.constant(
        c_star_m_s=e['c_star_m_s'], gamma=LIQUID['gamma'],
        molar_mass=LIQUID['molecular_weight'], mixture_ratio=2.0)
    v = e['residence_time_s'] * e['throat_area_m2'] * gaz.r[0] \
        * gaz.t_ad[0] / e['c_star_m_s']

    def buyume(x):
        pc, dp = 50e5 * x, 20e5 * x * x
        c = et.ChamberCore.burning(
            pressure_Pa=1.001 * pc, mixture_ratio=2.0, flows_kg_s=(0.0, 0.0),
            volume_m3=v, throat_area_m2=e['throat_area_m2'], gas=gaz,
            ambient_pressure_Pa=0.0, isothermal=oda == 'isothermal')
        d = et.EngineChamber(
            'oda', e['throat_area_m2'], e['c_star_m_s'], 1e-3,
            {'ox': 1.5e-3, 'yk': 1.5e-3}, 0.0, 0.0, core=c,
            oxidizer_links=('ox',), fuel_links=('yk',))
        ag = et.EngineNetwork(
            [bl.PressureBoundary('k', pc + dp), d],
            [bl.Resistance('ox', 'k', 'oda', dp / (ox * x) ** 2),
             bl.Resistance('yk', 'k', 'oda', dp / (yk * x) ** 2)])
        r = et.simulate_liquid(
            ag, duration_s=0.06, design_pressure_Pa=pc, dt_s=1e-5, initial={
                'status': 'computed', 'warnings': [], 'npsh': {},
                'pressure_Pa': {'k': pc + dp, 'oda': 1.001 * pc},
                'mass_flow_kg_s': {'ox': ox * x, 'yk': yk * x}})
        z = np.abs(r['chamber_pressure_pa'] / pc - 1.0)
        n = len(z) // 6
        return z[-n:].max() / z[n:2 * n].max()
    assert buyume(0.97 * x0) > 1.0 > buyume(1.03 * x0)


def test_b3_gecikme_uzarsa_sinir_yukselir():
    x = [sinir(th.liquid_throttle(motor(combustion_delay_s=t),
                                  fractions=[1.0]),
               'low_frequency')['flow_fraction'] for t in (1e-3, 1.5e-3, 2e-3)]
    assert x[0] < x[1] < x[2]
    # Gecikme hız düştükçe büyürse sınır da yükselir
    e = motor()
    e['delay_exponent'] = 0.5
    assert sinir(th.liquid_throttle(e, fractions=[1.0]), 'low_frequency')[
        'flow_fraction'] > x[1]


def test_b4_ceket_sicaklik_artisi_ussu():
    r = th.liquid_throttle(motor(coolant_limit_temperature_K=460.0),
                           fractions=[1.0, 0.5, 0.25])
    for n in r['points']:
        assert (n['coolant_exit_temperature_k'] - 300.0) \
            / 114.61666603912437 == pytest.approx(
                n['flow_fraction'] ** -0.2, rel=1e-9)
    assert sinir(r, 'cooling')['flow_fraction'] == pytest.approx(
        (160.0 / 114.61666603912437) ** -5, rel=1e-9)


def test_b5_ayrilma_urunle_ayni_hukum():
    r = th.liquid_throttle(motor(), fractions=np.linspace(1.0, 0.2, 9))
    for n in r['points']:
        assert n['flow_separated'] == assess_separation(
            n['chamber_pressure_bar'] * 1e5, 101325.0, LIQUID['gamma'],
            area_ratio_exit=12)['separated']
    v = th.liquid_throttle(motor(ambient_pressure_Pa=0.0), fractions=[0.2])
    assert sinir(v, 'nozzle_separation')['flow_fraction'] == 0.0
    assert not v['points'][0]['flow_separated']
    assert 'nozzle_separation' not in v['not_evaluated_limits']


def test_b6_hibrit_of_kaymasi():
    r = th.hybrid_throttle(hibrit(), fractions=[1.0, 0.5, 0.1])
    for n in r['points']:
        assert n['mixture_ratio'] / 6.0 == pytest.approx(
            n['flow_fraction'] ** 0.446, rel=1e-9)
        assert n['fuel_flow_kg_s'] == pytest.approx(
            HYBRID['mdot_f'] * n['flow_fraction'] ** 0.554, rel=1e-12)
    # O/F penceresi ve akı sınırı kapalı biçimde
    r = th.hybrid_throttle(hibrit(mixture_ratio_range=(4.0, 9.0),
                                  minimum_oxidizer_flux_kg_m2s=50.0),
                           fractions=[1.0])
    assert sinir(r, 'mixture_ratio')['flow_fraction'] == pytest.approx(
        (4.0 / 6.0) ** (1.0 / 0.446), rel=1e-9)
    assert sinir(r, 'oxidizer_flux')['flow_fraction'] == pytest.approx(
        50.0 / 250.0, rel=1e-3)


def test_b7_belirleyen_sinir_en_buyugu():
    for o in (motor(), motor(ambient_pressure_Pa=0.0),
              motor(ambient_pressure_Pa=0.0,
                    coolant_limit_temperature_K=425.0)):
        r = th.liquid_throttle(o, fractions=[1.0])
        d = {s['name']: s['flow_fraction'] for s in r['limits']
             if s['status'] == 'ok'}
        assert r['limiting'] == max(d, key=d.get)
        assert r['minimum_flow_fraction'] == max(d.values())
        assert r['throttle_ratio'] == pytest.approx(
            1.0 / r['minimum_thrust_fraction'], rel=1e-12)
    assert r['limiting'] == 'cooling'


def test_b8_sabit_enjektor_tasarim_kuraliyla_iki_uc_kat():
    """Düşüm oranı kuralı %15–20 iken bu motor 2,0–2,7 kat kısılır."""
    for kural, kat in ((0.15, 0.4 / 0.15), (0.20, 2.0)):
        x = sinir(th.liquid_throttle(motor(minimum_drop_ratio=kural),
                                     fractions=[1.0]),
                  'injector_stiffness')['flow_fraction']
        assert 2.0 <= 1.0 / x + 1e-9 and 1.0 / x <= 3.0
        assert 1.0 / x == pytest.approx(kat, rel=1e-9)


def test_denge_c_yildizi_dusuk_basincta_kayip_verir():
    r = th.liquid_throttle(motor(ambient_pressure_Pa=0.0,
                                 equilibrium_c_star=True),
                           fractions=[1.0, 0.5, 0.1])
    isp = [n['isp_s'] for n in r['points']]
    assert isp[0] > isp[1] > isp[2] > 0.95 * isp[0]
    # Tam itki noktası c* düzeltmesinden etkilenmez
    assert r['points'][0]['chamber_pressure_bar'] == pytest.approx(
        50.0, rel=1e-9)
    # p_c = ṁ·c*/A_t bağıntısı düzeltilmiş c* ile
    o = th.equilibrium_c_star_ratio(oxidizer='lox', fuel='rp1',
                                    mixture_ratio=2.0,
                                    design_pressure_Pa=50e5)
    p = r['points'][2]['chamber_pressure_bar'] * 1e5
    assert p == pytest.approx(5e5 * o(p), rel=1e-9)


# --- Yöntemler ----------------------------------------------------------------
def test_yontemlerin_dusum_yasalari():
    c = dict(injector_drop_Pa=20e5, density_kg_m3=1000.0)

    def d(m, x, **o):
        return th.injector_drop_ratio(m, x, o, c, 50e5 * x)
    assert d('single_valve', 0.5) == 0.25
    o = dict(primary_area_fraction=0.4, switch_fraction=0.4)
    assert d('dual_manifold', 0.4, **o) == pytest.approx(1.0)
    assert d('dual_manifold', 0.41, **o) == pytest.approx(0.41 ** 2)
    assert d('pintle', 0.3, minimum_area_fraction=0.1) == 1.0
    assert d('pintle', 0.05, minimum_area_fraction=0.1) == pytest.approx(
        0.25)
    g = dict(gas_mass_fraction=0.01, gas_molar_mass=4.0026,
             gas_temperature_K=290.0)
    r = d('gas_injection', 0.5, **g)
    # Homojen karışım: enjektör girişindeki gaz yoğunluğuyla elle denetim
    p = 25e5 + 20e5 * r
    vk = 0.01 * 8314.462618 / 4.0026 * 290.0 / p + 0.99 / 1000.0
    assert r == pytest.approx(0.25 * vk * 1000.0, rel=1e-10)
    assert d('gas_injection', 0.5, **{**g, 'gas_mass_fraction': 0.0}) == 0.25


def test_yontem_kiyasi_vakumda():
    r = th.compare_methods(motor(ambient_pressure_Pa=0.0), {
        'single_valve': {},
        'dual_manifold': dict(primary_area_fraction=0.4,
                              maximum_drop_ratio=2.5),
        'pintle': dict(minimum_area_fraction=0.1)})
    x = {m['method']: m['minimum_thrust_fraction'] for m in r['methods']}
    # Pintle'da taranan aralıkta sınır yok: sayı uydurulmaz, None kalır
    assert x['pintle'] is None
    assert x['dual_manifold'] < 0.5 * x['single_valve']
    assert r['deepest'] == 'pintle'


def test_erken_gecisli_cift_manifoldda_sinir_yeniden_acilir():
    """Geçiş 0,40'ta: 0,53–0,40 arası kararsız, altı yeniden kararlı."""
    s = sinir(th.liquid_throttle(
        motor(ambient_pressure_Pa=0.0), method='dual_manifold', options=dict(
            primary_area_fraction=0.4, maximum_drop_ratio=1.0),
        fractions=[1.0]), 'low_frequency')
    assert s['flow_fraction'] > 0.5
    assert s['clears_again_below'] == pytest.approx(0.4, rel=1e-3)


# --- Pompa ----------------------------------------------------------------------
def test_pompa_noktasi_ve_sifir_egim():
    k = (1.1 * 600.0, 0.15 * 600.0 / 5e-3, -0.25 * 600.0 / 5e-3 ** 2)
    p = th.pump_operating_point(head_coefficients=k, flow_m3_s=5e-3,
                                head_m=600.0)
    assert p['speed_ratio'] == pytest.approx(1.0, rel=1e-12)
    # dH/dQ = h1·n + 2·h2·Q = 0
    q = p['zero_slope_flow_m3_s']
    assert k[1] + 2.0 * k[2] * q == pytest.approx(0.0, abs=1e-6 * k[1])
    assert p['stability_ratio'] == pytest.approx(1.0 / 0.3, rel=1e-12)
    # Tank basıncı yetiyorsa pompa sınırı yoktur
    assert th.pump_operating_point(head_coefficients=k, flow_m3_s=5e-3,
                                   head_m=-200.0)['stability_ratio'] == math.inf


def test_pompa_siniri_pintle_ile_ortaya_cikar():
    e = motor(ambient_pressure_Pa=0.0, pump_head_shape=(1.1, 0.15, -0.25))
    r = th.liquid_throttle(e, method='pintle',
                           options=dict(minimum_area_fraction=0.05),
                           fractions=[1.0])
    s = sinir(r, 'pump_stability')
    assert 0.0 < s['flow_fraction'] < 1.0 and r['limiting'] == s['name']


# --- Eksik girdi --------------------------------------------------------------------
def test_eksik_girdi_sessiz_gecilmez():
    r = th.liquid_throttle(th.liquid_throttle_input(LIQUID),
                           fractions=[1.0])
    assert set(r['not_evaluated_limits']) == {
        'injector_stiffness', 'low_frequency', 'cooling', 'pump_stability'}
    assert r['limiting'] == 'nozzle_separation'
    assert any('not evaluated' in u['fallback'] for u in r['warnings'])
    r = th.liquid_throttle(th.liquid_throttle_input(
        LIQUID, dict(ambient_pressure_Pa=0.0)), fractions=[1.0])
    # Hiçbir sınıra ulaşılmadıysa "en düşük itki" yayımlanmaz
    assert r['minimum_thrust_n'] is None and r['limiting'] is None


def test_tam_itkide_ihlal_acikca_yazilir():
    r = th.liquid_throttle(motor(combustion_delay_s=0.006),
                           fractions=[1.0])
    s = sinir(r, 'low_frequency')
    assert s['violated_at_full_thrust'] and r['throttle_ratio'] == 1.0
    assert any('already violated' in u['fallback'] for u in r['warnings'])


def test_gecersiz_yontem_ve_secenek():
    with pytest.raises(ValueError):
        th.liquid_throttle(motor(), method='sihir')
    with pytest.raises(ValueError):
        th.injector_drop_ratio('pintle', 0.5, dict(minimum_area_fraction=1.5),
                               {}, 1e6)


# --- B-10: NASA TN D-5303 deneyi (yapılandırma A) ------------------------------------
@pytest.mark.parametrize('xf, tau_ms, alt, ust', [
    # Δp_yakıt/P_t, buharlaşma gecikmesi (Şekil 10), deneyde kararsız ve
    # kararlı oksitleyici düşüm oranları (Tablo I ve Şekil 8a)
    (0.92, 1.42, 0.221, 0.312),
    (0.72, 1.70, 0.163, 0.350)])
def test_b10_titresim_siniri_deneyle(xf, tau_ms, alt, ust):
    pt, wo, pc = 240.0, 0.650, 1.053 * 240.0
    pif, rf = pc + xf * pt, 2.0 * 17.34 ** 2 * wo

    def kararli(xo):
        return chugging_analysis(
            chamber_pressure_Pa=pc, residence_time_s=0.576e-3,
            mixing_delay_s=0.2e-3, oxidizer='o', points=60000,
            dcstar_dmr_over_cstar=-0.0301, max_frequency_Hz=3000.0,
            circuits={
                'o': dict(mass_flow_kg_s=wo, injector_drop_Pa=xo * pt,
                          delay_s=tau_ms * 1e-3, feed_impedance=lambda s:
                          s * 0.0754 + rf / (1.0 + s * 7.3e-4 * rf)),
                'f': dict(mass_flow_kg_s=wo / 5.0, injector_drop_Pa=xf * pt,
                          delay_s=0.0, injector_exponent=pc / (pif + pc),
                          feed_impedance=lambda s: (pif / pc) / (np.where(
                              s == 0, 1e-9, s) * 1.67e-4))})['stable']
    assert not kararli(alt)
    assert kararli(ust)
