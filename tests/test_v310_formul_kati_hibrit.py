"""Formüller sayfası: katı (4), hibrit (6), iki faz ve oda geçici rejimi (13.2, 13.3)."""
import math
from types import SimpleNamespace

import numpy as np
import pytest

from hrma.analysis.engine_transient import ChamberCore, GasModel, nozzle_mass_flow, vandenkerckhove
from hrma.analysis.hybrid_port_march import march_hybrid_port, single_circular_port
from hrma.analysis.hybrid_regression_models import PowerLawModel
from hrma.analysis.regression_analysis import RegressionAnalyzer, fuel_mass_flow_kg_s
from hrma.constants import G_0
from hrma.engines.solid_rocket_engine import SolidRocketEngine, _cached_star_polygon
from tests.support.formul_latex import Islev, esit, kosu, q, sina, sinama, tanim, yakin

SUTTON = 'Sutton & Biblarz 9. baskı '


# --- 4 ---------------------------------------------------------------------
@sinama('s4_1', 1, ((5.0e6, 0.35, 5.0e-5), (2.1e6, 0.62, 9.0e-7)), program='hybrid/solid: r = a·P^n', kaynak=SUTTON + 'Denk. 12-5')
def _(k, n):
    p, us, a = n
    r = k.deger({'a': q(a, f'm/s*Pa^{-us}'), 'P_c': q(p, 'Pa'), 'n': us})
    yakin(r, q(math.exp(math.log(a) + us * math.log(p)), 'm/s'))


@sinama('s4_1', 2, ((0.0041, 0.35), (0.002, 0.5)), sinif='düzeltildi',
        program='solid_rocket_engine._calculate_environmental_effects', kaynak=SUTTON + 'Denk. 12-8, s. 450 (σ_p 0,001-0,009 1/°C)',
        not_='eski kutu yüzey sıcaklığıyla Arrhenius yazıyordu; programda o model yok')
def _(k, n):
    sp, us = n
    motor = SimpleNamespace(burn_rate_temp_coeff=sp, temp_ref=293.15, n=us)
    d = SolidRocketEngine._calculate_environmental_effects(motor)['temperature_effects']
    a, p = 5e-5, 4e6
    for gun in ('cold_day', 'hot_day'):
        r = k.deger({'a': q(a, f'm/s*Pa^{-us}'), 'P_c': q(p, 'Pa'), 'n': us, r'\sigma_p': q(sp, '1/K'),
                     'T_i': q(d[gun]['ambient_k'], 'K'), 'T_{ref}': q(293.15, 'K')})
        yakin(r, q(a * p ** us * (1 + d[gun]['burn_rate_change_percent'] / 100), 'm/s'))


def _bates(**inhibe):
    m = SolidRocketEngine(grain_type='bates', chamber_diameter=100, grain_length=120, core_diameter=40)
    m._bates_segment_count = lambda: 1
    for ad, v in inhibe.items():
        setattr(m, ad, v)
    return m


@sinama('s4_2', 1, (0.5, 2.0), sinif='düzeltildi', program='solid_rocket_engine.calculate_burn_area (uçları inhibe tek blok)',
        kaynak='Taylor açılımı; ' + SUTTON + 'Böl. 12.3', not_='kutu eşitlik yazıyordu, α birimi m⁻¹ idi; doğrusu ≈ ve m')
def _(k, t):
    m = _bates(inhibit_front=True, inhibit_rear=True)   # A_b = π(d+2w)L: w'de doğrusal
    r, alfa = 5e-3, 2 * math.pi * m.L_grain
    assert r'\approx' in k.tex[0]
    esit(k, {'A_{b0}': q(m.calculate_burn_area(0.0), 'm^2'), r'\alpha': q(alfa, 'm'), r'\dot{r}': q(r, 'm/s'), 't': q(t, 's')},
         q(m.calculate_burn_area(r * t), 'm^2'))


@sinama('s4_2', 2, (0.001, 0.008), program='solid_rocket_engine.calculate_burn_area türevi', kaynak=SUTTON + 'Böl. 12.3')
def _(k, w):
    m = _bates()                                        # iki ucu da yanan tek blok
    d, D, L = m.D_core, m.D_chamber, m.L_grain
    turev = 2 * math.pi * (L - 2 * w) - 2 * math.pi * (d + 2 * w) - 2 * math.pi * (d + 2 * w)
    alan = Islev(lambda x: q(m.calculate_burn_area(x.v), 'm^2'))
    assert m.calculate_burn_area(0.0) == pytest.approx(math.pi * d * L + math.pi / 2 * (D * D - d * d))
    esit(k, {'A_b': alan, 'r': q(w, 'm')}, q(turev, 'm'), rel=1e-6)


GAZ = ((1.2, 350.0, 3000.0, 5.0e6, 0.35, 5.0e-5), (1.13, 200.0, 1700.0, 4.0e6, 0.32, 6.0e-5))


def _denge(n):
    g, r, tc, pc, us, a = n
    cd, at, rop = 0.98, 1.2e-3, 1750.0
    ab = cd * nozzle_mass_flow(pc, r * tc, g, at, 0.0) / (rop * a * pc ** us)   # programın debisiyle denge
    return {'C_d': cd, 'A_t': q(at, 'm^2'), 'p_c': q(pc, 'Pa'), r'\Gamma': vandenkerckhove(g), 'R': q(r, 'J/kg/K'),
            'T_c': q(tc, 'K'), r'\rho_p': q(rop, 'kg/m^3'), 'A_b': q(ab, 'm^2'), 'a': q(a, f'm/s*Pa^{-us}'), 'n': us,
            r'\dot{r}': q(a * pc ** us, 'm/s')}, cd * nozzle_mass_flow(pc, r * tc, g, at, 0.0)


@sinama('s4_3', 1, GAZ, program='engine_transient.nozzle_mass_flow', kaynak=SUTTON + 'Denk. 12-3')
def _(k, n):
    e, md = _denge(n)
    p = k.denklem(0)
    assert p[1] == r'\dot{m}_{nozzle}'
    esit(k, e, q(md, 'kg/s'), yan=0)
    esit(k, e, q(md, 'kg/s'), yan=2)


@sinama('s4_3', 2, GAZ, program='engine_transient.nozzle_mass_flow (denge kökü)', kaynak=SUTTON + 'Denk. 12-6')
def _(k, n):
    e, _md = _denge(n)
    esit(k, e, q(n[3], 'Pa'))


@sinama('s4_4', 1, ((3.1, 2400.0, 6.0e4, 101325.0, 0.004), (40.0, 2900.0, 1.4e5, 2.0e4, 0.11)), kaynak=SUTTON + 'Denk. 2-13')
def _(k, n):
    md, v, pe, pa, ae = n
    e = {r'\dot{m}': Islev(lambda t: q(md * (1 + 0.1 * t.v), 'kg/s')), 't': q(2.0, 's'), 'v_e': q(v, 'm/s'),
         'p_e': q(pe, 'Pa'), 'p_a': q(pa, 'Pa'), 'A_e': q(ae, 'm^2')}
    # momentum teoremi: çıkış kesitinde (ρv² + p − p_a)·A, ρ = ṁ/(vA)
    ro = 1.2 * md / (v * ae)
    esit(k, e, q((ro * v * v + pe - pa) * ae, 'N'))


@sinama('s4_4', 2, ((1750.0, 230.0, 0.004, 6.0), (1880.0, 131.0, 0.0007, 2.5)), kaynak=SUTTON + 'Denk. 2-4')
def _(k, n):
    ro, isp, v, tb = n
    itki = ro * v * isp * G_0 / tb
    egri = Islev(lambda t: q(itki * 2 * t.v / tb, 'N'))
    esit(k, {'F': egri, 't_b': q(tb, 's'), r'\rho_p': q(ro, 'kg/m^3'), 'I_{sp}': q(isp, 's'), 'g_0': q(G_0, 'm/s^2'),
             'V_{prop}': q(v, 'm^3')}, q(ro * v * isp * G_0, 'N*s'))


@sinama('s4_5', 1, ((0.0579, 2.607e-4), (0.31, 1.1e-3)), program='solid.json grain_design.Kn_initial', kaynak=SUTTON + 'Böl. 12.1 (K)')
def _(k, n):
    assert 'any_grain' in k.ham, 'K_n BATES\'e özgü değildir'
    esit(k, {'A_b': q(n[0], 'm^2'), 'A_t': q(n[1], 'm^2')}, q(n[0] / n[1]))


@sinama('s4_5', 2, ((100.0, 120.0, 40.0), (150.0, 90.0, 55.0)), program='solid_rocket_engine.calculate_burn_area(0), tek blok', kaynak='geometri')
def _(k, n):
    m = SolidRocketEngine(grain_type='bates', chamber_diameter=n[0], grain_length=n[1], core_diameter=n[2])
    m._bates_segment_count = lambda: 1
    esit(k, {'D': q(m.D_chamber, 'm'), 'd': q(m.D_core, 'm'), 'L': q(m.L_grain, 'm')}, q(m.calculate_burn_area(0.0), 'm^2'))


@sinama('s4_5', 3, (5, 6, 8), program='solid_rocket_engine._cached_star_polygon', kaynak='geometri: 2n kenarlı yıldız')
def _(k, n):
    ic, derinlik, boy = 0.020, 0.012, 0.160
    esit(k, {'n': n, 'L': q(boy, 'm'), 'r_t': q(ic + derinlik, 'm'), 'r_v': q(ic, 'm')},
         q(_cached_star_polygon(n, ic, derinlik).length * boy, 'm^2'))


@sinama('s4_6', 1, ((0.35, 8.26e-3), (0.62, 3.0e-3)), sinif='yeni', program='stability/chamber.bulk_mode_zero_lag', kaynak=SUTTON + 'Denk. 12-3 doğrusallaştırılması')
def _(k, n):
    from hrma.stability.chamber import bulk_mode_zero_lag
    us, tau = n
    al = k.deger({'n': us, r'\tau_c': q(tau, 's')})
    yakin(al, q(bulk_mode_zero_lag(us, tau)['growth_rate_1_s'], '1/s'))
    p, dt = 1.001, tau / 2000                             # τ·dp/dt = pⁿ − p, küçük bozuntu
    for _i in range(2000):
        ara = p + 0.5 * dt * (p ** us - p) / tau
        p += dt * (ara ** us - ara) / tau
    assert math.log((p - 1) / 0.001) / tau == pytest.approx(al.v, rel=2e-3)


# --- 6 ---------------------------------------------------------------------
HIB = ((1.0, 0.05, 0.8, 1e-4, 10.0), (1.25, 0.025, 0.347, 1.876e-4, 9.6))   # ṁ_ox, r0, n, a, t_b


def _hib(n):
    md, r0, us, a, tb = n
    return {r'\dot{m}_{ox}': q(md, 'kg/s'), 'r_0': q(r0, 'm'), 'n': us, 'a': q(a, f'm/s*kg^{-us}*m^{2 * us}*s^{us}'), 't': q(tb, 's')}


def _yuru(n, rho=920.0, boy=0.4):
    md, r0, us, a, tb = n
    return march_hybrid_port(single_circular_port(2 * r0, 40 * r0), boy, md, tb, rho, PowerLawModel(a=a, n=us, flux_basis='ox'),
                             2e6, n_cells=4, n_steps=400, validity_gate='warn')


@sinama('s6_1', 1, ((210.0, 0.8, 1e-4), (95.0, 0.347, 1.876e-4)), program="regression_analysis.RegressionAnalyzer.regression_rate(flux_mode='ox'); varsayılan kip 'ox'",
        kaynak=SUTTON + 'Denk. 16-2', not_='kutu doğru; altındaki not varsayılanı "total" diye yanlış yazıyordu, düzeltildi')
def _(k, n):
    import inspect
    from hrma.engines.hybrid_rocket_engine import HybridRocketEngine
    g, us, a = n
    r = RegressionAnalyzer.regression_rate(a, us, g)['r_dot']
    esit(k, {'a': q(a, f'm/s*kg^{-us}*m^{2 * us}*s^{us}'), 'G_{ox}': q(g, 'kg/m^2/s'), 'n': us}, q(r, 'm/s'))
    # sayfadaki notun iddiası: çözücünün varsayılan akı tabanı
    assert inspect.signature(HybridRocketEngine.__init__).parameters['flux_mode'].default == 'ox'
    from tests.support.formul_latex import SAYFA
    not_ = SAYFA.read_text(encoding='utf-8').split('data-i18n="fx.s6_1.model_note"')[1].split('</span>')[0]
    assert "whose default is <code>'ox'</code>" in not_


@sinama('s6_1', 2, ((1.25, 0.05), (0.4, 0.03)), program='hybrid_port_march yerel akı (x = 0)', kaynak=SUTTON + 'Denk. 16-2 (G_o)')
def _(k, n):
    md, d = n
    p = single_circular_port(d, 3 * d).ports[0]
    esit(k, {r'\dot{m}_{ox}': q(md, 'kg/s'), 'A_{port}': q(float(p.area_m2(0.0)), 'm^2')}, q(md / (math.pi * d * d / 4), 'kg/m^2/s'))


@sinama('s6_1', 3, HIB, program='hybrid_port_march (zaman adımlı yürüyüş)', kaynak='6.2 ODE\'sinin integrali')
def _(k, n):
    s = _yuru(n)
    rf = float(np.mean(s['ports'][0]['hydraulic_diameter_mm'][-1])) / 2000
    ort = (rf - n[1]) / n[4]
    e = _hib(n) | {'r_f': q(rf, 'm'), 't_b': q(n[4], 's')}
    esit(k, e, q(ort, 'm/s'), rel=3e-5)                  # yürüyüşün zaman şeması 2. mertebe


@sinama('s6_2', 1, HIB, program="regression_analysis.RegressionAnalyzer.regression_rate(flux_mode='ox')", kaynak=SUTTON + 'Denk. 16-2')
def _(k, n):
    md, r0, us, a, _t = n
    r = RegressionAnalyzer.regression_rate(a, us, md / (math.pi * r0 * r0))['r_dot']
    p = k.denklem(0)
    assert p[1] == r'\dot{r}'
    esit(k, _hib(n) | {'r': q(r0, 'm')}, q(r, 'm/s'), yan=2)


@sinama('s6_2', 2, HIB, program='hybrid_port_march (zaman adımlı yürüyüş)', kaynak='6.2 ODE\'sinin kapalı çözümü (ayırma)')
def _(k, n):
    s = _yuru(n)
    esit(k, _hib(n), q(float(np.mean(s['ports'][0]['hydraulic_diameter_mm'][-1])) / 2000, 'm'), rel=3e-5)


@pytest.mark.parametrize('us,yon', [(0.8, 1), (0.6, 1), (0.5, 0), (0.347, -1)])
def test_s6_2_notu_of_yonu(us, yon):
    """6.2 notu: O/F n > 0,5 iken artar, n < 0,5 iken azalır (eski not her n < 1 için 'azalır' diyordu)."""
    s = _yuru((1.0, 0.03, us, 1e-4, 12.0))
    of = 1.0 / (np.pi * s['ports'][0]['hydraulic_diameter_mm'][:, 0] ** (1 - 2 * us))
    oran = of[-1] / of[0]
    assert (oran > 1.02) if yon > 0 else (oran < 0.98) if yon < 0 else oran == pytest.approx(1.0, abs=1e-9)
    from tests.support.formul_latex import SAYFA
    m = SAYFA.read_text(encoding='utf-8').split('data-i18n="fx.s6_2.info">')[1].split('</span>')[0]
    assert 'rises during the burn when n &gt; 0.5, falls when n &lt; 0.5' in m


@sinama('s6_3', 1, ((1.0, 0.03, 0.4, 920.0, 1.1e-3), (2.4, 0.06, 1.1, 1100.0, 8.0e-4)), program='regression_analysis.fuel_mass_flow_kg_s', kaynak=SUTTON + 'Denk. 16-11')
def _(k, n):
    md, r, L, ro, rd = n
    mf = fuel_mass_flow_kg_s(ro, 2 * r, L, rd)
    e = {r'\dot{m}_{ox}': q(md, 'kg/s'), r'\dot{m}_f': Islev(lambda t: q(mf, 'kg/s')), r'\rho_f': q(ro, 'kg/m^3'),
         'r': Islev(lambda t: q(r, 'm')), 'L': q(L, 'm'), r'\dot{r}': Islev(lambda t: q(rd, 'm/s')), 't': q(1.0, 's')}
    esit(k, e, q(md / mf))


@sinama('s6_3', 2, ((0.03, 0.4, 920.0, 1.1e-3), (0.06, 1.1, 1100.0, 8.0e-4)), program='regression_analysis.fuel_mass_flow_kg_s', kaynak=SUTTON + 'Denk. 16-11')
def _(k, n):
    r, L, ro, rd = n
    e = {r'\rho_f': q(ro, 'kg/m^3'), 'A_{burn}': Islev(lambda t: q(2 * math.pi * r * L, 'm^2')), r'\dot{r}': Islev(lambda t: q(rd, 'm/s')), 't': q(1.0, 's')}
    esit(k, e, q(fuel_mass_flow_kg_s(ro, 2 * r, L, rd), 'kg/s'))


@sinama('s6_4', 1, ((0.66, 3.1e-5, 780.0, 2.4e6), (0.8, 9.0e-5, 1140.0, 9.0e5)), program='injector_design.spi_mass_flow', kaynak='NASA SP-8089; ' + SUTTON + 'Denk. 8-2')
def _(k, n):
    from hrma.engines.injector_design import spi_mass_flow
    cd, a, ro, dp = n
    md, ideal = spi_mass_flow(cd, a, ro, dp), spi_mass_flow(1.0, a, ro, dp)
    e = {r'\dot{m}_{actual}': q(md, 'kg/s'), r'\dot{m}_{ideal}': q(ideal, 'kg/s'), r'\dot{m}': q(md, 'kg/s'),
         'A_{inj}': q(a, 'm^2'), r'\rho': q(ro, 'kg/m^3'), r'\Delta P': q(dp, 'Pa')}
    esit(k, e, q(cd))


@sinama('s6_4', 2, ((0.0021, 7.06e-4), (0.03, 0.012)), program='stability/chamber.tau_c_from_volume (l_star_m)', kaynak=SUTTON + 'Denk. 8-9')
def _(k, n):
    from hrma.stability.chamber import tau_c_from_volume
    v, at = n
    esit(k, {'V_c': q(v, 'm^3'), 'A_t': q(at, 'm^2')}, q(tau_c_from_volume(v, at, 1500.0, 1.2)['l_star_m'], 'm'))


YUR = ((1.25, 0.025, 0.62, 5.0e-5, 6.0), (3.0, 0.05, 0.5, 9.0e-5, 4.0))


def _yerel(n):
    """Toplam akı kipinde (yerel yakıt eklenir) yürüyüşün son anı."""
    md, r0, us, a, tb = n
    boy, rho, N = 0.6, 950.0, 200
    s = march_hybrid_port(single_circular_port(2 * r0, 12 * r0), boy, md, tb, rho, PowerLawModel(a=a, n=us, flux_basis='total'),
                          2e6, n_cells=N, n_steps=20, validity_gate='warn')
    p = s['ports'][0]
    return s, p, boy, rho, N


@sinama('s6_5', 1, YUR, sinif='yeni', program='hybrid_port_march._fluxes', kaynak='yakıt kütle dengesi')
def _(k, n):
    s, p, boy, rho, N = _yerel(n)
    d = p['hydraulic_diameter_mm'][-1] / 1000
    g_tot, g_ox = p['total_flux_kg_m2_s'][-1], p['oxidizer_flux_kg_m2_s'][-1]
    mf = (g_tot - g_ox) * math.pi * d ** 2 / 4          # hücre ortasına kadar toplanan yakıt
    r = p['regression_rate_mm_s'][-1] / 1000
    i, dx = N // 2, boy / N
    # programın yakıt debisinin eksenel türevi ⟷ kutu
    env = {r'\rho_f': q(rho, 'kg/m^3'), 'S': q(math.pi * d[i], 'm'), r'\dot{r}': q(r[i], 'm/s')}
    yakin(k.deger(env), q((mf[i + 1] - mf[i - 1]) / (2 * dx), 'kg/s/m'), rel=2e-4)


@sinama('s6_5', 2, YUR, sinif='yeni', program='hybrid_port_march._fluxes', kaynak='debi ÷ yerel alan')
def _(k, n):
    s, p, boy, rho, N = _yerel(n)
    d = p['hydraulic_diameter_mm'][-1] / 1000
    g_tot = p['total_flux_kg_m2_s'][-1]
    yak = rho * math.pi * d * p['regression_rate_mm_s'][-1] / 1000 * boy / N    # hücre başına yakıt
    for i in (3, N - 1):
        mf = float(np.sum(yak[:i]) + 0.5 * yak[i])
        e = {r'\dot{m}_{ox}': q(n[0], 'kg/s'), r'\dot{m}_f': Islev(lambda x: q(mf, 'kg/s')), 'x': q(boy * (i + 0.5) / N, 'm'),
             'A_{port}': Islev(lambda x: q(math.pi * d[i] ** 2 / 4, 'm^2'))}
        esit(k, e, q(float(g_tot[i]), 'kg/m^2/s'), rel=1e-6)


@sinama('s6_6', 1, (0.5, 12.0), sinif='yeni', program='nitrous_tank_nonequilibrium.bubble_growth_beta',
        kaynak='Scriven 1959 (tam çözüm; program onunla sınanır). Labuntsov: kaynak doğrulanmadı')
def _(k, ja):
    from hrma.analysis.nitrous_tank_nonequilibrium import bubble_growth_beta, scriven_beta
    b = bubble_growth_beta(ja)
    esit(k, {'Ja': ja}, q(b), denklem=1)
    assert b == pytest.approx(scriven_beta(ja), rel=0.03)
    esit(k, {r'\beta': b, r'\alpha_l': q(8e-8, 'm^2/s'), 't': q(0.04, 's')}, q(2 * b * math.sqrt(8e-8 * 0.04), 'm'))


@sinama('s6_6', 2, ((280.0, 3.0), (293.0, 6.0)), sinif='yeni', program='nitrous_tank_nonequilibrium (ja satırı)', kaynak='Scriven 1959; CoolProp N2O')
def _(k, n):
    pytest.importorskip('CoolProp')
    from CoolProp.CoolProp import PropsSI
    t, dt = n
    s = lambda y, x: PropsSI(y, 'T', t, 'Q', x, 'N2O')
    e = {r'\rho_l': q(s('D', 0), 'kg/m^3'), 'c_{p,l}': q(s('C', 0), 'J/kg/K'), r'\Delta T_{sup}': q(dt, 'K'),
         r'\rho_v': q(s('D', 1), 'kg/m^3'), 'h_{fg}': q(s('H', 1) - s('H', 0), 'J/kg')}
    # duyulur ısı ÷ aynı hacim buharın gizli ısısı
    esit(k, e, q(s('D', 0) * s('C', 0) * dt / (s('D', 1) * (s('H', 1) - s('H', 0)))))


def _marxman():
    from hrma.analysis.hybrid_regression_models import FlameState, MarxmanModel
    alev = FlameState(temperature_k=3000.0, enthalpy_drop_j_kg=5.2e6, viscosity_pa_s=7.5e-5, molecular_weight_kg_kmol=26.0, x_h2o=0.2,
                      x_co2=0.1, of_flame=8.6, bulk_temperature_k=2000.0)
    return MarxmanModel(flame=alev, fuel_density_kg_m3=920.0, heat_of_gasification_j_kg=1.812e6, surface_temperature_k=935.0)


@sinama('s6_7', 1, ((250.0, 0.2), (90.0, 0.6)), sinif='yeni', program='hybrid_regression_models.MarxmanModel.rate_m_s', kaynak='Marxman 1965; AIAA 2020-3758 Denk. 9-15 aktarımı')
def _(k, n):
    from hrma.analysis.hybrid_regression_models import blocking_ratio
    m = _marxman()
    g, x = n
    r = float(m.rate_m_s(g * 0.8, g, x, 0.05, 2e6))
    e = {'G': q(g, 'kg/m^2/s'), 'x': q(x, 'm'), r'\mu': q(7.5e-5, 'Pa*s'), 'B': m.blowing_number, 'C_H': float(blocking_ratio(m.blowing_number)), 'C_{H0}': 1.0,
         r'\rho_f': q(920.0, 'kg/m^3'), r'\dot{r}': q(r, 'm/s')}
    for yan in (0, 1):
        esit(k, e, q(920.0 * r, 'kg/m^2/s'), yan=yan)


@sinama('s6_7', 2, (3.0, 12.0), sinif='yeni', program="hybrid_regression_models.blocking_ratio('full')", kaynak='Marxman 1965; AIAA 2020-3758 Denk. 15 aktarımı')
def _(k, b):
    from hrma.analysis.hybrid_regression_models import blocking_ratio
    c = float(blocking_ratio(b))
    for yan in (0, 1):
        esit(k, {'B': b, 'C_H': 0.02 * c, 'C_{H0}': 0.02}, q(c), yan=yan)
    assert 0 < c < 1


# --- 13.2, 13.3 --------------------------------------------------------------
@sinama('s13_2', 1, ((0.33, 0.08, 6.5), (0.15, 0.03, 3.0)), program='two_phase_loss.TwoPhaseLoss.evaluate', kaynak='NASA SP-8039 Şek. 8, 19; Hermsen 1981')
def _(k, n):
    from hrma.analysis.two_phase_loss import TwoPhaseLoss
    beta, dt, d43 = n
    m = TwoPhaseLoss()
    s = m.evaluate(beta, dt, 60.0, particle_diameter_um=d43)
    assert s['valid']
    x = s['diagnostics']['stokes_ratio']
    e = {'d_{43}': q(d43 * 1e-6, 'm'), 'd_{43,ref}': q(m.D43_REF_UM * 1e-6, 'm'), 'D_{t,ref}': q(m.D_THROAT_REF_M, 'm'), 'D_t': q(dt, 'm')}
    esit(k, e, q(x), denklem=2)
    g = s['diagnostics']['size_factor']
    yakin(k.deger({'x': x}, denklem=1), q(g))
    esit(k, {'K': m._central_loss_coeff(), r'\beta': beta, 'g': Islev(lambda _x: q(g)), 'x': x}, q(s['two_phase_loss_pct']))


@sinama('s13_2', 2, ((0.3, 0.7), (1.1, 2.9)), kaynak=SUTTON + 'Denk. 3-35 (β = φ/(1+φ))')
def _(k, n):
    f = k.deger({r'\dot{m}_{particles}': q(n[0], 'kg/s'), r'\dot{m}_{gas}': q(n[1], 'kg/s')}).yalin()
    assert f / (1 + f) == pytest.approx(n[0] / (n[0] + n[1]), rel=1e-12)


@sinama('s13_2', 3, ((0.45, 0.8, 0.97), (0.2, 0.95, 0.99)), sinif='düzeltildi', kaynak='momentum dengesi (elle türetme, kanıt dizininde)',
        not_='eski kutu (1−ξ)/ξ² yazıyordu: φ = 0,5, ξ = 0,5 için verimi 0,33 gösteriyordu; programda değerlendirilmez')
def _(k, n):
    fi, ksi, gaz = n
    mg, v = 1.0, 2500.0                                # gaz v, parçacık ξ·v ile çıkar
    itki = mg * v + fi * mg * ksi * v
    esit(k, {r'\phi': fi, r'\xi': ksi, r'\eta_{gas}': gaz}, q(gaz * itki / ((1 + fi) * mg * v)))


ODA = ((1.2, 1600.0, 0.022, 2.0e-3, 1.2e-3), (1.24, 1750.0, 0.026, 6.0e-3, 2.5e-3))


def _oda(n, isothermal=True):
    g, cs, mm, v, at = n
    gaz = GasModel.constant(c_star_m_s=cs, gamma=g, molar_mass=mm)
    c = ChamberCore.burning(pressure_Pa=3.0e6, mixture_ratio=1.0, flows_kg_s=(0.0, 0.0), volume_m3=v, throat_area_m2=at,
                            gas=gaz, ambient_pressure_Pa=0.0, isothermal=isothermal)
    return c, float(gaz.r[0]), float(gaz.t_ad[0])


@sinama('s13_3', 1, ODA, sinif='düzeltildi', program='engine_transient.ChamberCore(isothermal=True).trial', kaynak='NASA SP-8051 Denk. 39',
        not_='eski kutuda fazladan γ vardı; 13.3 ikinci kutunun zaman sabitiyle ve kararlılık koduyla çelişiyordu')
def _(k, n):
    g, cs, mm, v, at = n
    c, r, tc = _oda(n)
    p0, dt, gir = c.p, 1e-7, 1.7 * c.p * at / cs
    d = c.trial(p0, dt, gas_ox=gir / 2, gas_fuel=gir / 2)
    e = {'R': q(r, 'J/kg/K'), 'T_c': q(tc, 'K'), 'V_c': q(v, 'm^3'), r'\dot{m}_{gen}': q(gir, 'kg/s'), r'\dot{m}_{nozzle}': q(p0 * at / cs, 'kg/s')}
    esit(k, e, q((d['p'] - p0) / dt, 'Pa/s'), rel=1e-6)


@sinama('s13_3', 2, ODA, sinif='düzeltildi', program='stability/chamber.tau_c_from_volume', kaynak='13.3 birinci kutunun doğrusallaştırılması',
        not_='eski kutuda Γ² yoktu: süreyi 2,4 kat kısa gösteriyordu')
def _(k, n):
    from hrma.stability.chamber import tau_c_from_volume
    g, cs, mm, v, at = n
    tau = tau_c_from_volume(v, at, cs, g)['tau_c_s']
    e = {'V_c': q(v, 'm^3'), 'A_t': q(at, 'm^2'), 'c^*': q(cs, 'm/s'), r'\Gamma': vandenkerckhove(g)}
    esit(k, e, q(tau, 's'))
    # bağımsız: girişi kesilen odada p(t) = p0·e^(−t/τ)
    c, _r, _t = _oda(n)
    p0, N, dt = c.p, 400, tau / 400
    for _ in range(N):
        c.commit(c.trial(c.p, dt))
    assert c.p / p0 == pytest.approx(math.exp(-1), rel=5e-3)


@pytest.mark.parametrize('b,i,nokta', kosu(__name__))
def test_kutu(b, i, nokta):
    sina(b, i, nokta)
