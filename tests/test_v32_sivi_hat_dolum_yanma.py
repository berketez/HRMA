"""V32 sıvı hat — dolum (E) ve besleme–yanma bağı (F) ölçütleri."""

import math

import numpy as np
import pytest
from scipy.optimize import brentq

from hrma.analysis import liquid_network as ag
from hrma.analysis import liquid_network_components as bl
from hrma.analysis import liquid_startup as ls

PSI, INCH, FT = 6894.757, 0.0254, 0.3048


# --- E-1 ------------------------------------------------------------------------
def test_e1_frictionless_fill():
    r = ls.fill_line(source_pressure_Pa=5e5, density_kg_m3=1000.0,
                     diameter_m=0.02, line_length_m=5.0,
                     initial_liquid_length_m=0.5, gas_pressure_Pa=1e3,
                     gas='vented', friction_factor=0.0)
    v = math.sqrt(2 * 499e3 / 1000.0 * (1 - 0.5 / 5.0))
    assert r['impact']['front_velocity_m_s'] == pytest.approx(v, rel=5e-3)


# --- E-2 / E-3: Lee deneyi (NTRS 20120003148, Şekil 2 ve 7–9) ----------------------
VANA = np.array([[0, 0], [.19, 0], [.2025, 20], [.233, 45], [.275, 68],
                 [.32, 84], [.392, 90], [9, 90]], dtype=float)
HAVA_FT = {0.448: 16.23, 0.1952: 4.85, 0.058: 1.23}
TEPE = {(0.448, 4): 108, (0.448, 7): 250, (0.1952, 2): 50, (0.1952, 3): 102,
        (0.1952, 5): 240, (0.1952, 7): 455, (0.058, 2): 58, (0.058, 3): 130,
        (0.058, 5): 378}
#: Rijit kolon modelinin tuttuğu ve tutmadığı noktalar (sonuç; seçim değil)
TUTAN = {(0.1952, 2), (0.1952, 3), (0.058, 2), (0.058, 3)}


def lee(alfa, oran):
    def kayip(t):
        tau = ls.ball_valve_area_fraction(
            float(np.interp(t, VANA[:, 0], VANA[:, 1])) / 90.0)
        # Ani daralma/genişleme (Borda–Carnot) + keskin olmayan giriş 0,5
        return math.inf if tau < 1e-6 else (1 / tau - 1) ** 2 + 0.5
    r = ls.fill_line(
        source_pressure_Pa=oran * 14.7 * PSI, density_kg_m3=999.0,
        diameter_m=1.025 * INCH, line_length_m=(20 + HAVA_FT[alfa]) * FT,
        initial_liquid_length_m=20 * FT, gas_pressure_Pa=14.7 * PSI,
        polytropic_exponent=1.4, dynamic_viscosity_Pa_s=1.12e-3,
        roughness_m=0.0, loss_coefficient=kayip, duration_s=1.5)
    return r['first_gas_peak_Pa'] / PSI


@pytest.mark.parametrize('nokta', [
    pytest.param(k, marks=() if k in TUTAN else pytest.mark.xfail(
        strict=True, reason='E-2/E-3 TUTMADI: rijit kolon yüksek basınç '
        'oranında tepeyi %18–59 yüksek verir (emniyetli yönde)'))
    for k in TEPE])
def test_e2_e3_trapped_air_peaks(nokta):
    tol = 0.20 if nokta[1] == 7 else 0.15
    assert lee(*nokta) == pytest.approx(TEPE[nokta], rel=tol)


def test_e2_rigid_column_is_never_below_the_measurement():
    for k, v in TEPE.items():
        assert lee(*k) > v, k


# --- E-4: Prickett boş hat (NTRS 20170008981) ----------------------------------------
def test_e4_evacuated_line_slam():
    def kos(p):
        return ls.fill_line(
            source_pressure_Pa=p * PSI, density_kg_m3=998.0,
            diameter_m=0.25 * INCH, line_length_m=96 * INCH,
            initial_liquid_length_m=0.096 * INCH,
            extra_inertia_length_m=12 * INCH * (0.25 / 0.375) ** 2,
            gas_pressure_Pa=2339.0, gas='vented',
            dynamic_viscosity_Pa_s=1.0e-3, roughness_m=1.5e-6,
            loss_coefficient=0.5, wave_speed_m_s=1430.0,
            duration_s=2.0)['impact']
    p = brentq(lambda q: kos(q)['time_s'] - 0.17, 30.0, 120.0)
    assert kos(p)['pressure_Pa'] / PSI == pytest.approx(2350.0, rel=0.15)


def test_injector_end_relieves_the_slam():
    ortak = dict(front_velocity_m_s=10.0, density_kg_m3=1000.0,
                 wave_speed_m_s=1200.0, front_pressure_Pa=1e5)
    kapali = ls.injector_impact_pressure(**ortak)
    assert kapali == pytest.approx(1e5 + 1.2e7, rel=1e-12)
    delik = ls.injector_impact_pressure(**ortak, outlet_area_ratio=0.1,
                                        discharge_coefficient=0.8,
                                        back_pressure_Pa=1e5)
    v2 = 0.08 * math.sqrt(2 * (delik - 1e5) / 1000.0)
    assert delik == pytest.approx(1e5 + 1.2e6 * (10.0 - v2), rel=1e-10)
    assert delik < kapali


def test_start_transient_settles_to_the_steady_split():
    kw = dict(source_pressure_Pa=3.30156e5, density_kg_m3=1141.0,
              diameter_m=0.025, line_length_m=2.5,
              initial_liquid_length_m=0.05, friction_factor=0.035,
              wave_speed_m_s=851.0, vapor_pressure_Pa=1.01325e5,
              injector_drop_Pa=15.4e5, injector_mass_flow_kg_s=3.081283,
              back_pressure_Pa=1.2e5)
    r = ls.start_transient(**kw, loss_coefficient=0.5, settle_time_s=0.2)
    # Kısmi darbe: kapalı uçtan küçük, kapalı biçim karakteristikle aynı
    assert r['slam_pressure_injector_Pa'] < 0.5 * \
        r['slam_pressure_closed_end_Pa']
    assert r['peak_pressure_Pa'] == pytest.approx(
        r['slam_pressure_injector_Pa'], rel=0.05)
    # Sönüm sonu: p_kaynak = R_hat m² + R_enj m² + p_b (elle)
    a = 0.25 * math.pi * 0.025 ** 2
    r_h = 0.035 * 2.5 / (2 * 1141.0 * 0.025 * a * a)
    r_e = 15.4e5 / 3.081283 ** 2
    m2 = (3.30156e5 - 1.2e5) / (r_h + r_e)
    assert r['settled_pressure_Pa'] == pytest.approx(1.2e5 + r_e * m2,
                                                     rel=1e-3)
    kapali = ls.start_transient(**{**kw, 'source_pressure_Pa': 1.1e5})
    assert kapali['status'] == 'not_computed'


# --- F -----------------------------------------------------------------------------
PC, TETA = 20e5, 2e-3


def _kazanc_hat(g):
    """Tek devre, a = 0,5: açık çevrim kazancı P_c/(2Δp) = g."""
    return {'ox': dict(mass_flow_kg_s=2.0, injector_drop_Pa=PC / (2 * g))}


@pytest.mark.parametrize('g', [1.5, 2.5, 5.0])
def test_f1_neutral_boundary(g):
    w = math.sqrt(g * g - 1) / TETA
    sigma = (math.pi - math.atan(w * TETA)) / w
    c = _kazanc_hat(g)
    c['ox']['delay_s'] = sigma
    r = ag.chugging_analysis(chamber_pressure_Pa=PC, residence_time_s=TETA,
                             circuits=c, max_frequency_Hz=8000.0)
    assert r['dominant_root_1_s'][1] == pytest.approx(w, rel=1e-8)
    assert abs(r['dominant_root_1_s'][0]) <= 1e-8 * w
    assert r['gain_margin'] == pytest.approx(1.0, rel=1e-3)
    for k, kararli in ((0.95, True), (1.05, False)):
        c['ox']['delay_s'] = k * sigma
        r = ag.chugging_analysis(chamber_pressure_Pa=PC, circuits=c,
                                 residence_time_s=TETA,
                                 max_frequency_Hz=8000.0)
        assert r['stable'] is kararli
        assert (r['growth_rate_1_s'] < 0) is kararli


def test_low_gain_is_stable_for_any_delay():
    c = _kazanc_hat(0.95)
    c['ox']['delay_s'] = 0.05
    r = ag.chugging_analysis(chamber_pressure_Pa=PC, residence_time_s=TETA,
                             circuits=c, max_frequency_Hz=4000.0)
    assert r['stable'] is True and r['gain_margin'] > 1.0


def test_f2_gains_are_the_derivatives_of_chamber_pressure():
    w = {'ox': 6.0, 'fuel': 2.0}

    def c_yildiz(r):
        return 1800.0 - 40.0 * (r - 2.6) ** 2

    def p_c(o, f):
        return c_yildiz(o / f) * (o + f) / 4e-3
    r = w['ox'] / w['fuel']
    e = -80.0 * (r - 2.6) / c_yildiz(r)
    k = ag.chugging_gains(chamber_pressure_Pa=p_c(6.0, 2.0),
                          mass_flows_kg_s=w, oxidizer='ox',
                          dcstar_dmr_over_cstar=e)
    h = 1e-5
    assert k['ox'] == pytest.approx(
        (p_c(6 + h, 2) - p_c(6 - h, 2)) / (2 * h), rel=1e-6)
    assert k['fuel'] == pytest.approx(
        (p_c(6, 2 + h) - p_c(6, 2 - h)) / (2 * h), rel=1e-6)


@pytest.mark.parametrize('sigma', [2.0e-3, 4.0e-3])
def test_f3_time_solution_follows_the_characteristic_root(sigma):
    m, dp, c_y = 2.0, 5e5, 1700.0
    a_t = c_y * m / PC
    n = ag.LiquidNetwork(
        [bl.PressureBoundary('tank',
                             lambda t: PC + dp if t <= 0 else
                             PC + dp * (1 + 1e-4)),
         bl.Chamber('oda', a_t, c_y, TETA, delays_s={'enj': sigma})],
        [bl.Resistance('enj', 'tank', 'oda',
                       bl.resistance_from_drop(dp, m))])
    kok = ag.chugging_analysis(
        chamber_pressure_Pa=PC, residence_time_s=TETA,
        circuits={'ox': dict(mass_flow_kg_s=m, injector_drop_Pa=dp,
                             delay_s=sigma)}, max_frequency_Hz=5000.0)
    s, w = kok['dominant_root_1_s']
    r = n.transient(8 * 2 * math.pi / w, dt_s=1e-5)
    p, t = r['pressure_Pa']['oda'], r['t_s']
    yeni = n.steady(1.0)['pressure_Pa']['oda']
    y = p - yeni
    # Sıfır geçişleri ve tepe oranları (geçici baştaki 2 periyot atlanır)
    g = np.nonzero((y[:-1] < 0) & (y[1:] >= 0))[0]
    tg = t[g] - y[g] * (t[g + 1] - t[g]) / (y[g + 1] - y[g])
    tg = tg[tg > 2 * 2 * math.pi / w]
    per = np.diff(tg).mean()
    assert 2 * math.pi / per == pytest.approx(w, rel=0.03)
    tepe = [y[(t >= a) & (t < b)].max() for a, b in zip(tg[:-1], tg[1:])]
    buyume = np.polyfit(np.arange(len(tepe)) * per, np.log(tepe), 1)[0]
    assert buyume == pytest.approx(s, rel=0.03)


def test_f3_network_with_feed_line_follows_the_root():
    """Hat + enjektör + oda: zaman çözümü ⟷ empedanslı karakteristik kök."""
    m, dp, c_y, sigma = 2.0, 4e5, 1700.0, 4.0e-3
    boy, d, a, rho = 2.5, 0.05, 900.0, 1100.0
    alan = 0.25 * math.pi * d * d
    n = ag.LiquidNetwork(
        [bl.PressureBoundary('tank', lambda t: PC + dp if t <= 0 else
                             PC + dp * (1 + 1e-4)), bl.Junction('e'),
         bl.Chamber('oda', c_y * m / PC, c_y, TETA,
                    delays_s={'enj': sigma})],
        [bl.Pipe('hat', 'tank', 'e', boy, d, rho, a, 0.0),
         bl.Resistance('enj', 'e', 'oda', bl.resistance_from_drop(dp, m))])
    kok = ag.chugging_analysis(
        chamber_pressure_Pa=PC, residence_time_s=TETA,
        circuits={'ox': dict(
            mass_flow_kg_s=m, injector_drop_Pa=dp, delay_s=sigma,
            feed_impedance=lambda s: ag.line_impedance(
                s, length_m=boy, area_m2=alan, wave_speed_m_s=a))},
        max_frequency_Hz=5000.0)
    s, w = kok['dominant_root_1_s']
    r = n.transient(0.35, reaches_min=100)
    y = r['pressure_Pa']['oda'] - n.steady(1.0)['pressure_Pa']['oda']
    t = r['t_s']
    son = t > 0.2                       # baskın kök öbürlerini geçtikten sonra
    y, t = y[son], t[son]
    g = np.nonzero((y[:-1] < 0) & (y[1:] >= 0))[0]
    tg = t[g] - y[g] * (t[g + 1] - t[g]) / (y[g + 1] - y[g])
    per = np.diff(tg).mean()
    assert 2 * math.pi / per == pytest.approx(w, rel=0.03)
    tepe = [y[(t >= p) & (t < q)].max() for p, q in zip(tg[:-1], tg[1:])]
    buyume = np.polyfit(np.arange(len(tepe)) * per, np.log(tepe), 1)[0]
    assert buyume == pytest.approx(s, abs=0.03 * w)


def test_f4_line_impedance():
    a, alan, boy = 900.0, 2e-3, 3.0
    s = complex(-3.0, 400.0)
    z = ag.line_impedance(s, length_m=boy, area_m2=alan, wave_speed_m_s=a)
    assert z == pytest.approx(a / alan * np.tanh(s * boy / a), rel=1e-8)
    # Çeyrek dalga: |Z| tepesi a/(4L)
    f = np.linspace(50.0, 100.0, 5001)
    zz = [abs(ag.line_impedance(2j * math.pi * q, length_m=boy, area_m2=alan,
                                wave_speed_m_s=a)) for q in f]
    assert f[int(np.argmax(zz))] == pytest.approx(a / (4 * boy), abs=0.02)
    # Düşük frekansta atalet: s·L/A
    assert ag.line_impedance(1e-3j, length_m=boy, area_m2=alan,
                             wave_speed_m_s=a) == pytest.approx(
        1e-3j * boy / alan, rel=1e-6)


def test_feed_line_inertia_changes_the_margin():
    c = _kazanc_hat(2.0)
    c['ox']['delay_s'] = 2.5e-3
    ortak = dict(chamber_pressure_Pa=PC, residence_time_s=TETA,
                 max_frequency_Hz=4000.0)
    ayrik = ag.chugging_analysis(circuits=c, **ortak)
    c['ox']['feed_impedance'] = lambda s: ag.line_impedance(
        s, length_m=2.5, area_m2=4.9e-4, wave_speed_m_s=850.0)
    hatli = ag.chugging_analysis(circuits=c, **ortak)
    assert hatli['gain_margin'] != pytest.approx(ayrik['gain_margin'],
                                                 rel=0.05)


def test_missing_delay_gives_no_verdict():
    r = ag.chugging_analysis(chamber_pressure_Pa=PC, residence_time_s=TETA,
                             circuits=_kazanc_hat(2.0))
    assert r['status'] == 'not_computed' and 'stable' not in r
    assert r['missing_inputs'] == ['ox.delay_s']
