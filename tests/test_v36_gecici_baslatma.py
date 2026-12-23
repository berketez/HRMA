"""V36 GEÇİCİ REJİM: başlatma ve kapatma (``engine_transient``).

Ölçütler: docs/scofield/raw/OH/V310/gecici-rejim/olcutler.md, bölüm A
(koddan önce yazıldı). Motor sayıları 22 Aralık 2026 örnek yanıtlarından
(/calculate_liquid, /calculate, /calculate_solid) alınan alt kümelerdir.
"""
import copy
import math

import numpy as np
import pytest
from scipy.integrate import quad
from scipy.optimize import brentq

from hrma.analysis import engine_transient as et

LIQUID = {'chamber_pressure': 50,
 'throat_diameter': 0.06652396427697871,
 'mixture_ratio': 2,
 'oxidizer_type': 'lox',
 'fuel_type': 'rp1',
 'gamma': 1.2134176416309834,
 'molecular_weight': 20.798693407243352,
 'chamber_temperature': 3328.4475602858874,
 'expansion_ratio': 12,
 'mass_flow_ledger': {'main_injector_mass_flow_kg_s': 9.797539567659312,
                      'main_chamber_isp_sea_level_s': 257.1140587482419},
 'component_sizing': {'component_dimensions': {'chamber_volume': 4170.876886214126}},
 'feed_system': {'pressure_drops': {'oxidizer_line': {'tank_outlet': 0.09738675759734043,
                                                      'main_valve': 0.029216027279202132,
                                                      'filters': 1.947735151946809,
                                                      'feed_lines': 0.68224924579176,
                                                      'injector': 20,
                                                      'line_diameter_mm': 25,
                                                      'n_parallel_lines': 2},
                                    'fuel_line': {'tank_outlet': 0.03810000769645209,
                                                  'main_valve': 0.011430002308935627,
                                                  'filters': 0.7620001539290419,
                                                  'feed_lines': 0.28159120159901124,
                                                  'injector': 20,
                                                  'regen_jacket': 6.129989498553386,
                                                  'line_diameter_mm': 25,
                                                  'n_parallel_lines': 2}}},
 'cooling_system': {'coolant_temperature_rise': 114.61666603912437,
                    'coolant_inlet_temperature': 300},
 'detailed_feed_system': {'turbopump_required': True,
                          'tank_pressure_bar': 3.596055200003543,
                          'turbopump_sizing': {'turbine': {'shaft_speed_rpm': 14237.508302686843}},
                          'engine_cycle_solution': {'shafts': [{'pumps': [{'power_W': 52893.66191786269,
                                                                           'propellant': 'oxidizer'},
                                                                          {'power_W': 41676.36063529308,
                                                                           'propellant': 'fuel'}]}]}}}

HYBRID = {'chamber_pressure': 30,
 'throat_area': 0.0007062264868066965,
 'mdot_ox': 1.250251600669944,
 'mdot_f': 0.20837526677832402,
 'of_ratio': 6,
 'gamma': 1.1690051112174868,
 'molecular_weight': 25.747551775840186,
 'port_diameter_initial': 0.0797964856078614,
 'grain_length': 0.66275624585405,
 'port_count': 1,
 'regression_rate': 0.0013632354621626005,
 'chamber_volume_actual_m3': 0.005050454376588291,
 'expansion_ratio': 5.035480632429308,
 'thrust': 3000,
 'injector_design': {'feed_pressure_bar': 50.52509283127987,
                     'injection_pressure_drop_bar': 20.52509283127987},
 'of_shift': {'regulated': {'regression_exponent_n': 0.554}}}

SOLID = {'throat_diameter': 18.404533333401833,
 'density': 1850,
 'gamma': 1.1206313486780823,
 'expansion_ratio': 6.888141398094979,
 'burn_rate_law': {'regimes': [{'a': 8.88,
                                'n': 0.619,
                                'p_max_mpa': 0.779,
                                'p_min_mpa': 0.103},
                               {'a': 7.55,
                                'n': -0.009,
                                'p_max_mpa': 2.57,
                                'p_min_mpa': 0.779},
                               {'a': 3.84,
                                'n': 0.688,
                                'p_max_mpa': 5.93,
                                'p_min_mpa': 2.57},
                               {'a': 17.2,
                                'n': -0.148,
                                'p_max_mpa': 8.5,
                                'p_min_mpa': 5.93},
                               {'a': 4.78,
                                'n': 0.442,
                                'p_max_mpa': 11.2,
                                'p_min_mpa': 8.5}]},
 'thermochemistry': {'molecular_weight': 42.145468051754584},
 'grain_design': {'case_free_volume_l': 0.7489871045423424},
 'thrust_curve': {'burn_area': [0.05787284906810437],
                  'mass_flow': [0.9734621411088648],
                  'pressure': [32.437596605077196],
                  'thrust': [1183.220683177258]}}

BASLATMA = dict(line_length_m=1.0, line_wall_mm=1.5, ignition_delay_s=0.002,
                burn_time_s=0.002, oxidizer_dome_volume_m3=1e-4,
                fuel_dome_volume_m3=1e-4, oxidizer_valve_s=(0.0, 0.05),
                fuel_valve_s=(0.0, 0.05))
POMPA = dict(rotor_inertia_kg_m2=0.01, shutoff_power_fraction=0.4,
             shutoff_head_ratio=1.25, generator_injector_fraction=0.13)
HIBRIT = dict(line_length_m=1.0, line_diameter_mm=16.0, line_wall_mm=1.0,
              line_drop_Pa=1e5, valve_drop_Pa=1e5,
              oxidizer_dome_volume_m3=2e-5, oxidizer_valve_s=(0.05, 0.1),
              burn_time_s=0.003, ignition_delay_s=0.03)
KATI = dict(ignition_lag_s=0.02, flame_spread_s=0.03,
            igniter_flow_kg_s=lambda t: 0.1 if t < 0.06 else 0.0,
            igniter_temperature_K=2000.0)
GAZ = et.GasModel.constant(c_star_m_s=1700.0, gamma=1.2, molar_mass=22.0,
                           mixture_ratio=2.0)


def basincli():
    m = copy.deepcopy(LIQUID)
    m['detailed_feed_system']['turbopump_required'] = False
    return m


def baslat(motor=None, sure=0.12, adim=4, **girdi):
    e = et.liquid_engine(motor or basincli(), {**BASLATMA, **girdi})
    return e, et.simulate_liquid(
        e['network'], duration_s=sure, reaches_min=adim, thrust=e['thrust'],
        design_pressure_Pa=e['design_pressure_Pa'], limit_pressure_Pa=75e5)


@pytest.fixture(scope='module')
def sivi():
    return baslat()


# --- A-1…A-3, A-12: kapalı formlar -----------------------------------------
def bosalma(n, sure=4, p0=50e5):
    v, a = 1e-3, 1e-4
    c = et.ChamberCore.burning(
        pressure_Pa=p0, mixture_ratio=2.0, flows_kg_s=(0.0, 0.0),
        volume_m3=v, throat_area_m2=a, gas=GAZ, ambient_pressure_Pa=0.0)
    r, t0, g = GAZ.r[0], GAZ.t_ad[0], 1.2
    gama = math.sqrt(g) * (2 / (g + 1)) ** ((g + 1) / (2 * (g - 1)))
    tau = v / (a * gama * math.sqrt(r * t0))
    dt, p = tau / n, [p0]
    for _ in range(sure * n):
        x = brentq(lambda q: c.trial(q, dt)['p'] - q, 0.0, 2 * c.p, xtol=1e-7)
        c.commit(c.trial(x, dt))
        p.append(c.p)
    t = dt * np.arange(sure * n + 1)
    tam = p0 * (1 + 0.1 * t / tau) ** (-2 * g / (g - 1))
    return t, np.array(p), tam, tau


def test_a1_adyabatik_dolma_kapali_form():
    c = et.ChamberCore.burning(
        pressure_Pa=1e5, mixture_ratio=2.0, flows_kg_s=(0.0, 0.0),
        volume_m3=1e-3, throat_area_m2=0.0, gas=GAZ, ambient_pressure_Pa=1e5)
    for _ in range(100):
        c.commit(c.trial(1e5, 1e-4, gas_fuel=0.5))
    h0 = GAZ.cp[0] * GAZ.t_ad[0]
    assert c.p == pytest.approx(1e5 + 0.2 * 0.5 * h0 * 0.01 / 1e-3, rel=1e-9)


def test_a2_izentropik_bosalma_ve_yakinsama_mertebesi():
    hata = [np.max(np.abs(p / tam - 1.0))
            for _, p, tam, _ in (bosalma(1000), bosalma(2000))]
    assert hata[1] <= 5e-3
    assert math.log2(hata[0] / hata[1]) >= 0.9


def test_a3_bosalmanin_basinc_integrali():
    t, p, _, tau = bosalma(200, sure=60)
    assert np.sum(0.5 * (p[1:] + p[:-1]) * np.diff(t)) == pytest.approx(
        50e5 * tau * 2.0 / 2.2, rel=1e-2)


def test_a12_yanma_gecikmeli_havuz():
    c = et.ChamberCore.burning(
        pressure_Pa=1e5, mixture_ratio=2.0, flows_kg_s=(0.0, 0.0),
        volume_m3=1.0, throat_area_m2=0.0, gas=GAZ, ambient_pressure_Pa=1e5,
        burn_time_s=0.01)
    dt = 0.01 / 200
    for k in range(1, 601):
        c.commit(c.trial(1e5, dt, w_ox=2.0))
        assert c.s['uo'] == pytest.approx(
            2.0 * 0.01 * (1 - math.exp(-k * dt / 0.01)), rel=1e-2)


def test_nozul_debisi_iki_kol_ve_surekliligi():
    m = [et.nozzle_mass_flow(p, 3e5, 1.2, 1e-4, 1e5)
         for p in (0.9e5, 1e5, 1.0000001e5, 1e5 * 1.7713, 1e5 * 1.7715, 5e5)]
    assert m[0] == m[1] == 0.0 < m[2] < 1e-3 * m[3]
    assert m[4] == pytest.approx(m[3], rel=1e-3)
    # Boğulmuş kolda ortam basıncı etkisiz
    assert m[5] == et.nozzle_mass_flow(5e5, 3e5, 1.2, 1e-4, 0.0)


# --- A-4…A-6: kararlı sınır = motorun yayımladığı ---------------------------
def test_a4_sivi_kararli_sinir(sivi):
    e, r = sivi
    assert r['final_pressure_pa'] == pytest.approx(50e5, rel=1e-6)
    h = r['history']
    assert h['oxidizer_in_kg_s'][-1] == pytest.approx(
        6.531693045106214, rel=1e-6)
    assert h['fuel_in_kg_s'][-1] == pytest.approx(3.2658465225531073,
                                                  rel=1e-6)
    assert r['thrust_n'][-1] == pytest.approx(
        9.797539567659312 * 257.1140587482419 * 9.80665, rel=1e-6)


def test_a4_pompali_kararli_nokta_sabit_kalir():
    """Tam devirde, vanalar açık: 60 ms sonra hiçbir şey kaymamalı."""
    e = et.liquid_engine(LIQUID, {**BASLATMA, **POMPA,
                                  'oxidizer_valve_s': (1.0, 1.1),
                                  'fuel_valve_s': (1.0, 1.1)},
                         mode='shutdown')
    b = e['initial']
    assert b['pressure_Pa']['chamber'] == pytest.approx(50e5, rel=1e-6)
    r = et.simulate_liquid(e['network'], duration_s=0.06, reaches_min=4,
                           design_pressure_Pa=50e5, initial=b)
    assert np.max(np.abs(r['chamber_pressure_pa'] / 50e5 - 1)) <= 1e-6
    assert np.max(np.abs(r['rotor']['speed_ratio'] - 1.0)) <= 1e-6


def test_a5_hibrit_kararli_sinir():
    e = et.hybrid_engine(HYBRID, HIBRIT)
    r = et.simulate_hybrid(e['network'], duration_s=0.6,
                           design_pressure_Pa=30e5, thrust=e['thrust'])
    h = r['history']
    assert r['final_pressure_pa'] == pytest.approx(30e5, rel=1e-6)
    assert h['oxidizer_in_kg_s'][-1] == pytest.approx(HYBRID['mdot_ox'],
                                                      rel=1e-6)
    assert h['nozzle_kg_s'][-1] - h['oxidizer_in_kg_s'][-1] == pytest.approx(
        HYBRID['mdot_f'], rel=1e-5)
    assert max(r['closure'].values()) <= 1e-9


def test_a6_kati_kararli_sinir_ve_uc_evre():
    r = et.solid_engine(SOLID, KATI)
    p0 = SOLID['thrust_curve']['pressure'][0] * 1e5
    assert r['final_pressure_pa'] == pytest.approx(p0, rel=1e-2)
    assert max(r['closure'].values()) <= 1e-9
    # Yüzey tamamen açılmadan (50 ms) %90'a ulaşılamaz
    assert r['time_to_90_percent_s'] > KATI['ignition_lag_s'] \
        + 0.8 * KATI['flame_spread_s']
    # Düzeltmesiz yasa motorun basıncını VERMEZ: çarpan açıkça yazılır
    assert r['burn_rate_multiplier'] == pytest.approx(1.0537552858917534)


# --- A-7: korunum, bağımsız sayım -------------------------------------------
def test_a7_korunum_kaydedilen_debilerden(sivi):
    e, r = sivi
    h, c = r['history'], e['chamber'].core
    dt = r['network']['numerics']['dt_s']
    giren = dt * (h['oxidizer_in_kg_s'] + h['fuel_in_kg_s']).sum()
    cikan = dt * h['nozzle_kg_s'].sum()
    v = LIQUID['component_sizing']['component_dimensions'][
        'chamber_volume'] * 1e-6
    ilk = 101325.0 * v / (8314.462618 / 28.0134 * 288.15)
    # Son envanter gaz yasasından: çözülen p ve T ile
    gaz = r['final_pressure_pa'] * v / (c._gaz_eski[1] * c.t)
    son = gaz + h['unburned_oxidizer_kg'][-1] + h['unburned_fuel_kg'][-1]
    assert abs(ilk + giren - cikan - son) / giren <= 1e-9
    assert max(r['closure'].values()) <= 1e-9
    # Oksitleyici ve yakıt ayrı ayrı: giren - havuz = yanan
    for ad in ('oxidizer', 'fuel'):
        yanan = dt * h[f'{ad}_burn_kg_s'].sum()
        assert dt * h[f'{ad}_in_kg_s'].sum() - yanan == pytest.approx(
            h[f'unburned_{ad}_kg'][-1], rel=1e-6)


def test_a7_kapatma_korunumu_ve_kuyruk():
    e = et.liquid_engine(basincli(), {
        **BASLATMA, 'oxidizer_valve_s': (0.02, 0.06),
        'fuel_valve_s': (0.02, 0.06)}, mode='shutdown')
    r = et.simulate_liquid(e['network'], duration_s=0.2, reaches_min=4,
                           design_pressure_Pa=50e5, thrust=e['thrust'],
                           initial=e['initial'], shutdown_signal_s=0.02)
    assert max(r['closure'].values()) <= 1e-9
    k = r['tail_off']
    f0 = float(e['thrust'](50e5))
    # Kuyruk: en az doğrusal kapanışın yarısı, en çok kapanış + birkaç θ
    assert 0.5 * f0 * 0.04 < k['cutoff_impulse_n_s'] < f0 * 0.05
    assert 0.03 < k['time_to_10_percent_s'] < 0.06
    assert k['residual_thrust_n'] < 1e-3 * f0


# --- A-8, A-9 ----------------------------------------------------------------
def test_a8_zaman_adimi_yariya():
    tepe = [baslat(adim=n, sure=0.05)[1]['peak_pressure_pa'] for n in (6, 12)]
    assert abs(tepe[1] / tepe[0] - 1.0) <= 0.02


def test_a9_gecikme_arttikca_tepe_artar():
    tepe, sinir = [], []
    for g in (0.0, 0.001, 0.002, 0.004, 0.008):
        _, r = baslat(sure=0.05, ignition_delay_s=g)
        tepe.append(r['peak_pressure_pa'])
        sinir.append(r['charge_at_ignition']['constant_volume_pressure_Pa'])
    assert all(b >= a for a, b in zip(tepe, tepe[1:]))
    # Birikim yokken (gecikme 0) tepeyi ateşlemeden SONRA giren itici
    # belirler: sınır yalnız birikimindir (ölçütün tutmadığı uç, raporda)
    assert all(s > t for s, t in list(zip(sinir, tepe))[1:])
    assert sinir[0] < tepe[0]


def test_sert_baslatma_hukmu_uc_durum():
    def h(tepe, birikim, sinir=75e5):
        return et.hard_start_assessment(
            peak_pressure_Pa=tepe, charge_pressure_Pa=birikim,
            limit_pressure_Pa=sinir, design_pressure_Pa=50e5)
    assert h(60e5, 70e5)['verdict'] == 'ok'
    assert h(60e5, 90e5)['verdict'] == 'marginal'
    assert h(80e5, 90e5)['verdict'] == 'hard_start'
    assert h(80e5, 90e5, None)['status'] == 'not_evaluated'
    assert h(80e5, None)['status'] == 'not_evaluated'


# --- A-10: mil ----------------------------------------------------------------
def test_a10_yuksuz_mil_sabit_tork():
    m = et.Rotor(inertia_kg_m2=0.02, design_speed_rad_s=1000.0,
                 design_torque_Nm=50.0, pumps={},
                 turbine_flow_ratio=lambda t, p, n: 1.0 / (2.0 - n))
    for k in range(1000):
        m.advance(k * 1e-4, 1e-4, {}, {})
    # Tork 50 N·m sabit: ω = T·t/I = 250 rad/s
    assert m.n * 1000.0 == pytest.approx(50.0 * 0.1 / 0.02, rel=1e-9)


def test_a10_mil_serbest_yavaslama():
    """Yalnız n² yükü: 1/n = 1 + a·T·t/(I·ω0)."""
    m = et.Rotor(inertia_kg_m2=0.02, design_speed_rad_s=1000.0,
                 design_torque_Nm=50.0, turbine_flow_ratio=lambda *_: 0.0,
                 initial_speed_ratio=1.0, pumps={'p': dict(
                     design_torque_Nm=50.0, design_flow_kg_s=1.0,
                     shutoff_power_fraction=0.4)})
    for k in range(20000):
        m.advance(k * 1e-5, 1e-5, {'p': 0.0}, {})
    assert m.n == pytest.approx(
        1.0 / (1.0 + 0.4 * 50.0 * 0.2 / (0.02 * 1000.0)), rel=1e-3)


# --- A-11: katı motor, SP-8051 varsayımları ------------------------------------
def test_a11_bernoulli():
    v, a, n = 2e-3, 3e-4, 0.35
    c = et.ChamberCore.burning(
        pressure_Pa=5e5, mixture_ratio=2.0, flows_kg_s=(0.0, 0.0),
        volume_m3=v, throat_area_m2=a, gas=GAZ, ambient_pressure_Pa=0.0,
        isothermal=True)
    k, rho, ab = 5e-3 / 1e6 ** n, 1700.0, 0.25
    teta = v * 1700.0 / (a * GAZ.r[0] * GAZ.t_ad[0])
    p_d = (rho * k * ab * 1700.0 / a) ** (1.0 / (1.0 - n))
    r = et.simulate_solid(
        c, burn_rate_m_s=lambda p: k * p ** n, propellant_density_kg_m3=rho,
        burning_area_m2=ab, flame_spread_s=0.0, ignition_lag_s=0.0,
        duration_s=8 * teta, dt_s=teta / 4000.0, design_pressure_Pa=p_d)
    m = 1.0 - n
    tam = (p_d ** m + (5e5 ** m - p_d ** m)
           * np.exp(-m * r['t_s'] / teta)) ** (1.0 / m)
    assert np.max(np.abs(r['chamber_pressure_pa'] / tam - 1.0)) <= 1e-3


# --- Isınma süresi: sayısal ısı denklemi ----------------------------------------
def test_isinma_suresi_sayisal_isi_denklemi():
    k, rho, c, q, d = 0.2, 920.0, 2000.0, 1e6, 400.0
    t = et.heating_time(conductivity_W_mK=k, density_kg_m3=rho,
                        specific_heat_J_kgK=c, heat_flux_W_m2=q,
                        surface_temperature_K=700.0,
                        initial_temperature_K=300.0)
    alfa = k / (rho * c)
    n, dx = 400, 12.0 * math.sqrt(alfa * t) / 400
    dt = 0.4 * dx * dx / alfa
    u, zaman = np.zeros(n), 0.0
    while u[0] < d:
        e = u[0]
        yeni = u.copy()
        yeni[1:-1] += dt * alfa / dx ** 2 * (u[2:] - 2 * u[1:-1] + u[:-2])
        yeni[0] += 2 * dt * alfa / dx ** 2 * (u[1] - u[0] + q * dx / k)
        u, zaman = yeni, zaman + dt
    assert zaman - dt * (u[0] - d) / (u[0] - e) == pytest.approx(t, rel=1e-2)


# --- Davranış: dolum, ateşlenmeme, eksik girdi, yön ------------------------------
def test_manifold_dolmadan_odaya_itici_girmez(sivi):
    e, r = sivi
    h, d = r['history'], r['priming_time_s']
    for ad, bag in (('oxidizer', 'ox_injector'), ('fuel', 'fuel_injector')):
        once = h['t_s'] < d[bag] - 1e-12
        assert once.any() and not h[f'{ad}_in_kg_s'][once].any()
    # Dolum süresi: vana ve hattan geçen kütle = manifold hacmi
    dt = r['network']['numerics']['dt_s']
    m = r['network']['mass_flow_kg_s']['ox_injector'][1:]
    k = int(round(d['ox_injector'] / dt))
    rho = e['network'].links['ox_injector'].density_kg_m3
    assert dt * m[:k].sum() >= rho * 1e-4 > dt * m[:k - 1].sum()


def test_atesleyici_erken_kapanirsa_atesleme_yok():
    _, r = baslat(sure=0.03, ignition_delay_s=0.01,
                  igniter=dict(duration_s=0.012))
    assert r['ignition_time_s'] is None
    assert r['peak_pressure_pa'] < 1.1 * 101325.0
    assert any('never ignited' in u['fallback'] for u in r['warnings'])
    assert r['hard_start']['verdict'] is None
    for u in r['warnings']:
        assert set(u) == {'code', 'severity', 'params', 'fallback'}


def test_hipergolik_atesleyicisiz_tutusur():
    _, r = baslat(sure=0.03, igniter=dict(duration_s=0.0, hypergolic=True))
    assert r['ignition_time_s'] is not None


def test_buyuk_manifold_atesleme_oncesi_farki_acar():
    """Yakıt manifoldu büyükse yakıt geç gelir, oksitleyici birikir."""
    _, a = baslat(sure=0.05)
    _, b = baslat(sure=0.05, fuel_dome_volume_m3=2e-4)
    assert b['charge_at_ignition']['oxidizer_kg'] \
        > 1.5 * a['charge_at_ignition']['oxidizer_kg']


def test_eksik_girdi_reddedilir():
    for kur, motor, tam in ((et.liquid_engine, LIQUID, {**BASLATMA, **POMPA}),
                            (et.hybrid_engine, HYBRID, HIBRIT),
                            (et.solid_engine, SOLID, KATI)):
        for ad in tam:
            if ad == 'generator_injector_fraction':
                continue
            r = kur(motor, {k: v for k, v in tam.items() if k != ad})
            assert r['status'] == 'not_evaluated' and ad in r['missing']


def test_vakumda_baslatma_ve_kapatma():
    e, r = baslat(ambient_pressure_Pa=0.0)
    assert r['final_pressure_pa'] == pytest.approx(50e5, rel=1e-6)
    # Vakum itkisi motorun ayrıca yayımladığı ana oda Isp'sine yakın olmalı
    assert r['thrust_n'][-1] == pytest.approx(
        9.797539567659312 * 301.09922942629714 * 9.80665, rel=0.015)
    e = et.liquid_engine(basincli(), {
        **BASLATMA, 'oxidizer_valve_s': (0.02, 0.06), 'fuel_valve_s':
        (0.02, 0.06), 'ambient_pressure_Pa': 0.0}, mode='shutdown')
    k = et.simulate_liquid(e['network'], duration_s=0.4, reaches_min=4,
                           design_pressure_Pa=50e5, thrust=e['thrust'],
                           initial=e['initial'], shutdown_signal_s=0.02)
    assert max(k['closure'].values()) <= 1e-9
    # Oksijen kendi buharıyla boşalır, RP-1 (buhar basıncı düşük) kalır
    assert k['manifold_residual_kg']['ox_injector'] == 0.0
    assert k['manifold_residual_kg']['fuel_injector'] > 0.05


def test_temizleme_gazi_yakiti_bosaltir_ve_kuyrugu_uzatir():
    def kapat(**k):
        e = et.liquid_engine(basincli(), {
            **BASLATMA, 'oxidizer_valve_s': (0.02, 0.06),
            'fuel_valve_s': (0.02, 0.06), **k}, mode='shutdown')
        return et.simulate_liquid(
            e['network'], duration_s=0.3, reaches_min=4,
            design_pressure_Pa=50e5, thrust=e['thrust'],
            initial=e['initial'], shutdown_signal_s=0.02)
    a, b = kapat(), kapat(fuel_purge_pressure_Pa=15e5)
    assert b['manifold_residual_kg']['fuel_injector'] == 0.0 \
        < a['manifold_residual_kg']['fuel_injector']
    assert b['tail_off']['cutoff_impulse_n_s'] \
        > a['tail_off']['cutoff_impulse_n_s']
    # Manifold bitince debi kesilir ve giren yakıt = vana + manifold
    h, dt = b['history'], b['network']['numerics']['dt_s']
    assert h['fuel_in_kg_s'][-1] == 0.0
    m = b['network']['mass_flow_kg_s']
    vana = dt * (m['fuel_valve1'][1:] + m['fuel_valve2'][1:]).sum()
    assert dt * h['fuel_in_kg_s'].sum() - vana == pytest.approx(
        1e-4 * 810.0, rel=0.02)


def test_olu_zaman_yoldaki_kutle_ve_kararli_sinir():
    e, r = baslat(dead_time_s=0.0011)
    assert r['final_pressure_pa'] == pytest.approx(50e5, rel=1e-6)
    m = 9.797539567659312
    assert r['in_flight_kg'] == pytest.approx(m * 0.0011, rel=1e-6)
    # Korunum: enjektörden çıkan = havuza katılan + yoldaki
    h, dt = r['history'], r['network']['numerics']['dt_s']
    q = r['network']['mass_flow_kg_s']
    # (ters debi odadan kütle çekmez: yalnız artı kısım sayılır)
    cikan = sum(dt * np.maximum(q[a][1:], 0.0).sum()
                - e['network'].links[a].capacity_kg
                for a in ('ox_injector', 'fuel_injector'))
    girdi = dt * (h['oxidizer_in_kg_s'] + h['fuel_in_kg_s']).sum()
    assert cikan == pytest.approx(girdi + r['in_flight_kg'], rel=1e-9)
    # Ölü zaman ateşlemeyi σ kadar öteler
    assert r['ignition_time_s'] - baslat()[1]['ignition_time_s'] \
        == pytest.approx(0.0011, abs=2 * dt)


def test_hibritte_isil_gecikme_yukselmeyi_yavaslatir():
    def t90(**k):
        e = et.hybrid_engine(HYBRID, {**HIBRIT, **k})
        r = et.simulate_hybrid(e['network'], duration_s=0.4,
                               design_pressure_Pa=30e5)
        return r['time_to_90_percent_s']
    assert t90(fuel_diffusivity=1e-7) > t90() + 0.005


# --- İtki --------------------------------------------------------------------
def test_itki_katsayisi_vakum_ve_deniz_seviyesi_farki():
    ortak = dict(gamma=1.2, area_ratio=12.0, throat_area_m2=1e-3)
    v = et.NozzleThrust(**ortak, ambient_pressure_Pa=0.0)
    d = et.NozzleThrust(**ortak, ambient_pressure_Pa=101325.0)
    # Tam akışta fark yalnız p_a·A_e
    assert v(50e5) - d(50e5) == pytest.approx(101325.0 * 12e-3, rel=1e-9)
    # Vakum C_F: izentropik integralin kendisi
    g = 1.2
    m = brentq(lambda m: (2 / 2.2 * (1 + 0.1 * m * m)) ** 5.5 / m - 12,
               1.0, 10.0)
    pr = (1 + 0.1 * m * m) ** -6.0
    itme = quad(lambda x: 1.0, 0.0, 1.0)[0] * pr * 12 * (1 + g * m * m)
    assert v(50e5) / (50e5 * 1e-3) == pytest.approx(itme, rel=1e-9)


def test_ayrilmada_itki_tam_akistan_buyuk():
    """Ayrılınca aşırı genleşen kısım emmez: itki tam akıştan büyük."""
    ortak = dict(gamma=1.2, area_ratio=40.0, throat_area_m2=1e-3)
    d = et.NozzleThrust(**ortak, ambient_pressure_Pa=101325.0)
    v = et.NozzleThrust(**ortak, ambient_pressure_Pa=0.0)
    assert d.separation_mach(20e5) is not None
    assert d(20e5) > v(20e5) - 101325.0 * 40e-3
    assert d.separation_mach(400e5) is None
