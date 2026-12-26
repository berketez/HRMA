"""Formüller sayfası: sıvı (5), ısı (7), uçuş (9), kararsızlık ve hat dinamiği (13.1, 13.5, 13.6, 14.3, 14.4)."""
import math

import numpy as np
import pytest
from scipy.integrate import solve_ivp, trapezoid

from hrma.analysis import acoustic_modes, turbopump_sizing, water_hammer
from hrma.analysis.heat_transfer_analysis import HeatTransferAnalyzer
from hrma.analysis.regen_cooling import dittus_boelter_nu
from hrma.constants import G_0
from hrma.engines import cycle_power_balance as cevrim
from hrma.stability import chug
from tests.support.formul_latex import Dizi, Islev, esit, kosu, q, sina, sinama, tanim, yakin

SUTTON = 'Sutton & Biblarz 9. baskı '


# --- 5 ---------------------------------------------------------------------
@sinama('s5_1', 1, ((0.66, 3.1e-5, 1140.0, 2.4e6), (0.8, 9.0e-5, 810.0, 9.0e5)), program='injector_design.spi_mass_flow (tersi)', kaynak=SUTTON + 'Denk. 8-2')
def _(k, n):
    from hrma.engines.injector_design import spi_mass_flow
    cd, a, ro, dp = n
    esit(k, {r'\dot{m}': q(spi_mass_flow(cd, a, ro, dp), 'kg/s'), r'\rho': q(ro, 'kg/m^3'), 'A': q(a, 'm^2'), 'C_d': cd}, q(dp, 'Pa'))


tanim('s5_1', 2, r'C_d = f(Re, \text{geometry})',
      'Bağımlılık bildirimi: işlev verilmiyor. Programın karşılığı injector_design ve liquid_orifice.full_flow_cd çizelgeleridir.',
      program='liquid_orifice.full_flow_cd')


@sinama('s5_2', 1, ((6.53, 72.76e5, 1140.0, 0.65), (3.27, 77.2e5, 810.0, 0.7)), program='cycle_power_balance._pump_power_w', kaynak=SUTTON + 'Denk. 10-16')
def _(k, n):
    md, dp, ro, eta = n
    esit(k, {r'\dot{m}': q(md, 'kg/s'), r'\Delta P': q(dp, 'Pa'), r'\rho': q(ro, 'kg/m^3'), r'\eta_{pump}': eta},
         q(cevrim._pump_power_w(md, dp / 1e5, ro, eta), 'W'))


@sinama('s5_2', 2, ((0.85, 0.95, 0.97), (0.78, 0.92, 0.95)), sinif='farklı model', kaynak=SUTTON + 'Böl. 10.5; NASA SP-8109',
        program='turbopump_sizing: tek toplam verim (üç çarpana ayrılmaz)', not_='sayfaya not eklendi (5.2)')
def _(k, n):
    h, v, m = n
    ro_g_q, bas = 7000.0, 400.0                        # ρgQ [N/s], gerçek basma yüksekliği [m]
    mil = (ro_g_q / v) * (bas / h) / m                 # kaçak debi, kuramsal yükseklik, yatak kaybı
    esit(k, {r'\eta_{hydraulic}': h, r'\eta_{volumetric}': v, r'\eta_{mechanical}': m}, q(ro_g_q * bas / mil))


@sinama('s5_2', 3, ((3.0e5, 1.0e5, 1140.0, 0.0), (4.5e5, 2.0e3, 810.0, 0.3e5)), sinif='düzeltildi',
        program='turbopump_sizing.npsh_available_m', kaynak='NASA SP-125 Denk. 6-8; ' + SUTTON + 'Denk. 10-15',
        not_='bağıntı doğruydu, adı yanlıştı: mevcut NPSH\'ye NPSH_r (gerekli) deniyordu')
def _(k, n):
    pt, pv, ro, dp = n
    assert k.denklem(0)[0] == 'NPSH_a'
    v = 6.0
    p1 = pt - dp - ro * v * v / 2                      # tank toplam basıncından giriş statik basıncı
    esit(k, {'v_1': q(v, 'm/s'), 'g': q(G_0, 'm/s^2'), 'P_1': q(p1, 'Pa'), 'P_{vapor}': q(pv, 'Pa'), r'\rho': q(ro, 'kg/m^3')},
         q(turbopump_sizing.npsh_available_m(pt, pv, ro, dp), 'm'))


@sinama('s5_2', 4, (('storable', 6.0), ('lox', 9.0)), sinif='yeni', program='turbopump_sizing.npsh_required_velocity_head_m', kaynak='NASA SP-8109 Böl. 3.2.1.2')
def _(k, n):
    kat = turbopump_sizing.NPSH_VELOCITY_HEAD_FACTORS
    assert sorted(set(kat.values()), reverse=True) == [3.0, 2.3, 1.3]    # sayfadaki üç katsayı
    kv = {'storable': 3.0, 'lox': 2.3}[n[0]]
    esit(k, {'k_v': kv, 'c_m': q(n[1], 'm/s'), 'g': q(G_0, 'm/s^2')}, q(turbopump_sizing.npsh_required_velocity_head_m(n[1], kv), 'm'))


@sinama('s5_3', 1, ((9000.0, 3200.0, 350.0, 1.0e-3, 60000.0, 320.0), (2.2e4, 3500.0, 330.0, 8.0e-4, 1.1e5, 400.0)),
        sinif='düzeltildi', program='regen_cooling (seri direnç)', kaynak='NASA SP-125 Denk. 4-10, 4-19, 4-20; ' + SUTTON + 'Denk. 8-13, 8-15',
        not_='eski kutu T_gaz diyordu; 7.1 ve program adyabatik cidar sıcaklığını kullanır')
def _(k, n):
    hg, taw, kw, tw, hc, tco = n
    akı = (taw - tco) / (1 / hg + tw / kw + 1 / hc)
    esit(k, {'h_g': q(hg, 'W/m^2/K'), 'T_{aw}': q(taw, 'K'), 'T_{wg}': q(taw - akı / hg, 'K'), 'k_w': q(kw, 'W/m/K'), 't_w': q(tw, 'm'),
             'T_{wc}': q(tco + akı / hc, 'K'), 'h_{coolant}': q(hc, 'W/m^2/K'), 'T_{co}': q(tco, 'K')}, q(akı, 'W/m^2'))


@sinama('s5_3', 2, ((24, 0.0015, 0.003, 2.5, 350.0), (60, 0.001, 0.002, 4.0, 330.0)), program='heat_transfer_analysis._coolant_side_dittus_boelter',
        kaynak='Dittus & Boelter 1930; Incropera 6. baskı Denk. 8.60')
def _(k, n):
    say, w, h, md, t = n
    c, eksik = HeatTransferAnalyzer()._coolant_side_dittus_boelter(
        {'n_channels': say, 'channel_width': w, 'channel_height': h, 'coolant_mdot': md, 'coolant': 'water', 'coolant_inlet_temp': t}, None)
    assert not eksik, eksik
    d = c['detail']
    esit(k, {'k': q(d['coolant_conductivity_W_mK'], 'W/m/K'), 'D': q(d['hydraulic_diameter_m'], 'm'), 'Re': d['reynolds_number'],
             'Pr': d['prandtl_number']}, q(c['value'], 'W/m^2/K'))


@sinama('s5_3', 3, ((3.27, 2100.0, 150.0), (1.1, 3500.0, 210.0)), kaynak='açık sistemin birinci yasası, sabit basınç')
def _(k, n):
    esit(k, {r'\dot{m}_{coolant}': q(n[0], 'kg/s'), 'C_p': q(n[1], 'J/kg/K'), r'\Delta T': q(n[2], 'K')}, q(n[0] * n[1] * n[2], 'W'))


@sinama('s5_4', 1, ((1.2, 5e6, 4.2, 0.3), (1.14, 7e6, 5.9, 1.1)), program='acoustic_modes.longitudinal_frequency', kaynak='NASA SP-194 Böl. 3')
def _(k, n):
    g, p, ro, L = n
    f = acoustic_modes.longitudinal_frequency(math.sqrt(g * p / ro), L, 1)
    esit(k, {r'\gamma': g, 'P_c': q(p, 'Pa'), 'L': q(L, 'm'), r'\rho': q(ro, 'kg/m^3')}, q(2 * math.pi * f, 'rad/s'))


@sinama('s5_4', 2, ((0.03, 45.0), (0.012, 28.0)), kaynak='tanım: yol ÷ hız (NASA SP-194 Böl. 5)')
def _(k, n):
    esit(k, {'L_{mix}': q(n[0], 'm'), 'v_{injection}': q(n[1], 'm/s')}, q(n[0] / n[1], 's'))


@sinama('s5_4', 3, ((2600.0, 4e-4), (900.0, 1.1e-3)), kaynak='tanım: gecikmeye sığan çevrim sayısı f·τ')
def _(k, n):
    f, tau = n
    esit(k, {r'\omega': q(2 * math.pi * f, 'rad/s'), r'\tau_{injection}': q(tau, 's')}, q(f * tau))


CHUG = ((0.20, 1.63e-3), (0.35, 1.2e-2))


@sinama('s5_5', 1, CHUG, sinif='yeni', program='stability/chug.chug_neutral_frequency_hz', kaynak='NASA SP-194 Böl. 5-6; Crocco & Cheng 1956')
def _(k, n):
    j, tau = n
    esit(k, {'J': j, r'\tau_c': q(tau, 's')}, q(2 * math.pi * chug.chug_neutral_frequency_hz(j, tau), 'rad/s'))
    esit(k, {r'\Delta P_{inj}': q(j * 7e6, 'Pa'), 'P_c': q(7e6, 'Pa')}, q(j), denklem=1)


@sinama('s5_5', 2, CHUG, sinif='yeni', program='stability/chug.chug_neutral_delay_s', kaynak='NASA SP-194 Böl. 5-6; Crocco & Cheng 1956')
def _(k, n):
    j, tau = n
    t = k.deger({'J': j, r'\tau_c': q(tau, 's')})
    yakin(t, q(chug.chug_neutral_delay_s(j, tau), 's'))
    # 5.5 metni: az hat ataleti sınırı düşürür, uzun hat yükseltir
    assert chug.chug_neutral_delay_s(j, tau, 0.05 * tau) < t.v < chug.chug_neutral_delay_s(j, tau, 2 * tau)
    # karakteristik denklem: τ_c·s + 1 + e^(−sτ)/(2J) = 0, s = iω
    w = math.sqrt(1 - 4 * j * j) / (2 * j * tau)
    assert abs(1j * w * tau + 1 + np.exp(-1j * w * t.v) / (2 * j)) < 1e-9


TURB = ((3064.905, 1.26723637, 900.0, 4.0, 0.65), (2450.0, 1.12, 950.0, 12.0, 0.58))


@sinama('s5_6', 1, TURB, sinif='yeni', program='cycle_power_balance._turbine_specific_work', kaynak=SUTTON + 'Denk. 10-18')
def _(k, n):
    cp, g, t, pr, eta = n
    esit(k, {r'\eta_t': eta, 'c_p': q(cp, 'J/kg/K'), 'T_{in}': q(t, 'K'), 'p_{out}': q(6.3e6 / pr, 'Pa'), 'p_{in}': q(6.3e6, 'Pa'), r'\gamma': g},
         q(cevrim._turbine_specific_work({'cp_J_kgK': cp, 'gamma': g}, t, pr, eta), 'J/kg'))


@sinama('s5_6', 2, TURB, sinif='yeni', program='cycle_power_balance.solve_cycle: güç dengesi', kaynak=SUTTON + 'Denk. 10-3, 10-4')
def _(k, n):
    cp, g, t, pr, eta = n
    w = cevrim._turbine_specific_work({'cp_J_kgK': cp, 'gamma': g}, t, pr, eta)
    p = ((6.53, 69.7e5, 1140.0, 0.65), (3.27, 74.2e5, 810.0, 0.7))
    guc = sum(cevrim._pump_power_w(m, d / 1e5, r, e) for m, d, r, e in p)
    env = {r'\dot{m}_t': q(guc / w, 'kg/s'), 'w_t': q(w, 'J/kg'), r'\dot{m}_i': Dizi([q(x[0], 'kg/s') for x in p]),
           r'\Delta P_i': Dizi([q(x[1], 'Pa') for x in p]), r'\rho_i': Dizi([q(x[2], 'kg/m^3') for x in p]), r'\eta_i': Dizi([q(x[3]) for x in p])}
    for yan in (0, 1):
        yakin(k.deger(env, yan=yan), q(guc, 'W'))


@sinama('s5_6', 3, (('Methane', 277.0, 133e5, 1.8, 0.6), ('ParaHydrogen', 130.0, 70e5, 1.6, 0.55)), sinif='yeni', program='cycle_power_balance._turbine_work_real_gas', kaynak=SUTTON + 'Denk. 10-17')
def _(k, n):
    pytest.importorskip('CoolProp')
    from CoolProp.CoolProp import PropsSI
    ad, t, p, pr, eta = n
    e = {r'\eta_t': eta, 'h': Islev(lambda T, P: q(PropsSI('H', 'T', T.v, 'P', P.v, ad), 'J/kg')), 'T_{in}': q(t, 'K'), 'p_{in}': q(p, 'Pa'),
         'h_s': Islev(lambda s, P: q(PropsSI('H', 'S', s.v, 'P', P.v, ad), 'J/kg')), 's_{in}': q(PropsSI('S', 'T', t, 'P', p, ad), 'J/kg/K'), 'p_{out}': q(p / pr, 'Pa')}
    w = cevrim._turbine_work_real_gas(ad, t, p, pr, eta)[0]
    esit(k, e, q(w, 'J/kg'))
    if ad == 'Methane':                                  # 5.6 metnindeki sayı: %42 yüksek
        cp, R = PropsSI('C', 'T', t, 'P', p, ad), 8.314462618 / PropsSI('M', ad)
        assert cevrim._turbine_specific_work({'cp_J_kgK': cp, 'gamma': cp / (cp - R)}, t, pr, eta) / w == pytest.approx(1.42, abs=0.005)


@sinama('s5_7', 1, ((30000.0, 5.7e-3, 620.0, 21.0), (52000.0, 4.0e-3, 970.0, 35.0)), sinif='yeni',
        program='turbopump_sizing.specific_speed_us, suction_specific_speed_us, npsh_required_m', kaynak='NASA SP-125 Denk. 6-10; NASA SP-8107')
def _(k, n):
    dev, qm, bas, npsh = n                              # ABD birimleri: boyutlu sayı, SI'ya çevrilmez
    gpm, ft = turbopump_sizing.m3s_to_gpm(qm), turbopump_sizing.m_to_ft
    e = {'N': dev, 'Q': gpm, 'H': ft(bas), 'NPSH': ft(npsh)}
    esit(k, e, q(turbopump_sizing.specific_speed_us(dev, gpm, ft(bas))))
    s = turbopump_sizing.suction_specific_speed_us(dev, gpm, ft(npsh))
    esit(k, e, q(s), denklem=1)
    assert turbopump_sizing.npsh_required_m(dev, qm, s) == pytest.approx(npsh, rel=1e-9)


@sinama('s5_8', 1, ((60e5, 293.0, 30e5), (55e5, 283.0, 25e5)), sinif='yeni', program='liquid_orifice.two_phase_flux', kaynak='Dyer 2007; Waxman 2013')
def _(k, n):
    pytest.importorskip('CoolProp')
    from CoolProp.CoolProp import PropsSI

    from hrma.analysis.liquid_orifice import two_phase_flux
    p1, t, p2 = n
    s = two_phase_flux(p1, t, p2)
    e = {'P_1': q(p1, 'Pa'), 'P_2': q(p2, 'Pa'), 'P_v': q(PropsSI('P', 'T', t, 'Q', 0, 'N2O'), 'Pa')}
    esit(k, e, q(s['kappa']), denklem=1)
    e |= {r'\kappa': s['kappa'], r'\rho_l': q(PropsSI('D', 'T', t, 'P', p1, 'N2O'), 'kg/m^3'), 'G_{HEM}': q(s['G_hem'], 'kg/m^2/s')}
    esit(k, e, q(s['G_nhne'], 'kg/m^2/s'))


@sinama('s5_9', 1, ((0.012, 620.0, 24000.0, 0.110, 0.72), (0.020, 400.0, 18000.0, 0.120, 0.75)), sinif='yeni', program='turbopump_design.design_impeller', kaynak='NASA SP-125 Denk. 6-31, 6-34')
def _(k, n):
    from hrma.analysis.turbopump_design import design_impeller
    debi, h, dev, d2, eta = n
    c = design_impeller(flow_m3_s=debi, stage_head_m=h, shaft_speed_rpm=dev, impeller_diameter_m=d2, eye_tip_diameter_m=0.062,
                        eye_hub_diameter_m=0.022, blade_exit_angle_deg=25.0, blade_count=7, hydraulic_efficiency=eta, inlet_tangential_velocity_m_s=6.0)
    cu2 = _bul(c, 'exit', 'tangential_velocity_m_s')
    w, d1 = dev * 2 * math.pi / 60, math.sqrt((0.062 ** 2 + 0.022 ** 2) / 2)
    e = {'u_2': q(w * d2 / 2, 'm/s'), 'c_{u2}': q(cu2, 'm/s'), 'u_1': q(w * d1 / 2, 'm/s'), 'c_{u1}': q(6.0, 'm/s'), 'g_0': q(G_0, 'm/s^2'),
         'H': q(h, 'm'), r'\eta_h': eta}
    for yan in (0, 1):
        esit(k, e, q(h / eta, 'm'), yan=yan)


def _bul(d, dal, alan):
    """İç içe sözlükte adı ``dal`` içeren dalın ``alan`` değeri."""
    for ad, v in d.items():
        if isinstance(v, dict):
            if dal in ad and alan in v:
                return v[alan]
            s = _bul(v, dal, alan)
            if s is not None:
                return s
    return None


# --- 7 ---------------------------------------------------------------------
@sinama('s7_1', 1, ((9000.0, 3200.0, 900.0), (2.2e4, 3500.0, 800.0)), program='heat_transfer_analysis._design_heat_flux (taşınım payı)', kaynak=SUTTON + 'Denk. 8-15')
def _(k, n):
    hg, taw, tw = n
    a = HeatTransferAnalyzer()
    ort = dict(chamber_temperature=3400.0, chamber_pressure=5e6, gamma=1.2, local_diameter=0.05, emissivity=0.8, x_H2O=0.3, x_CO2=0.2, mach_local=1.0)
    fark = a._design_heat_flux(h_gas=2 * hg, taw=taw, t_wall=tw, **ort) - a._design_heat_flux(h_gas=hg, taw=taw, t_wall=tw, **ort)
    esit(k, {'h_g': q(hg, 'W/m^2/K'), 'T_{aw}': q(taw, 'K'), 'T_{wall}': q(tw, 'K')}, q(fark, 'W/m^2'), rel=1e-9)


@sinama('s7_1', 2, ((3400.0, 1.2, 0.75, 1.0), (3000.0, 1.25, 0.6, 2.8)), program='heat_transfer_analysis._adiabatic_wall_temperature', kaynak=SUTTON + 'Böl. 8.5')
def _(k, n):
    t, g, pr, m = n
    r = k.deger({'Pr': pr}, denklem=1)
    esit(k, {'T_c': q(t, 'K'), r'\gamma': g, 'r': r, 'M': m},
         q(HeatTransferAnalyzer()._adiabatic_wall_temperature(t, {'gamma': g, 'prandtl': pr}, m), 'K'))


BARTZ = ((0.05, 2.0e6, 1650.0, 3200.0, 900.0, 1.5, 0.0, 1.0), (0.02, 8.0e6, 1750.0, 3600.0, 1100.0, 0.75, 1.0, 2.4))


def _bartz(n):
    dt, pc, cs, tc, tw, rc, uz, m = n
    gaz = {'gas_viscosity': 9.5e-5, 'gas_cp': 2100.0, 'prandtl': 0.55, 'gamma': 1.2}
    alan = 1.0 if uz == 0.0 else 0.35                    # A_t/A
    h = HeatTransferAnalyzer()._bartz_coefficient(dt, pc, cs, gaz, tc, tw, rc, area_ratio_local=alan, mach_local=m)
    e = {'D_t': q(dt, 'm'), r'\mu': q(gaz['gas_viscosity'], 'Pa*s'), 'c_p': q(gaz['gas_cp'], 'J/kg/K'), 'Pr': gaz['prandtl'],
         'P_c': q(pc, 'Pa'), 'c^*': q(cs, 'm/s'), 'R_c': q(rc * dt, 'm'), 'A_t': q(alan, 'm^2'), 'A': q(1.0, 'm^2'),
         'T_{wall}': q(tw, 'K'), 'T_c': q(tc, 'K'), r'\gamma': 1.2, 'M': m}
    return e, h


@sinama('s7_1', 3, BARTZ, program='heat_transfer_analysis._bartz_coefficient', kaynak='Bartz 1965 (NTRS 19650013685) Denk. 50')
def _(k, n):
    from tests.support.formul_latex import _dizin
    e, h = _bartz(n)
    esit(k, e | {r'\sigma': _dizin()['s7_1', 4].deger(e)}, q(h, 'W/m^2/K'))


@sinama('s7_1', 4, BARTZ, program='heat_transfer_analysis._bartz_coefficient (σ oranı)', kaynak='Bartz 1965 Denk. 49')
def _(k, n):
    e, h = _bartz(n)
    e2, h2 = _bartz(n[:4] + (n[4] * 1.7,) + n[5:])
    yakin(k.deger(e) / k.deger(e2), q(h / h2))           # cidar sıcaklığına bağlılık
    e3, h3 = _bartz(n[:7] + (n[7] * 0.4,))
    yakin(k.deger(e) / k.deger(e3), q(h / h3))           # Mach sayısına bağlılık
    assert k.deger(e | {'M': 0.0, 'T_{wall}': q(n[3], 'K')}).v == pytest.approx(1.0)


@sinama('s7_1', 5, ((1500.0, 5.0, 900.0, 2100.0, 0.05, 1.4e-4), (9000.0, 1.1, 1200.0, 1900.0, 0.02, 9e-5)), kaynak='Incropera, boyutsuz sayıların tanımı')
def _(k, n):
    h, ro, u, cp, d, mu = n
    kk = 0.35
    e = {'h': q(h, 'W/m^2/K'), r'\rho': q(ro, 'kg/m^3'), 'u': q(u, 'm/s'), 'C_p': q(cp, 'J/kg/K'), 'Nu': h * d / kk, 'Re': ro * u * d / mu, 'Pr': cp * mu / kk}
    esit(k, e, q(h / (ro * u * cp)))


@sinama('s7_2', 1, ((0.8, 1200.0, 300.0), (0.35, 2600.0, 900.0)), sinif='farklı model', program='heat_transfer_analysis._gas_radiation_flux (Leckner)',
        kaynak='Stefan–Boltzmann; σ = 2π⁵k⁴/(15h³c²), CODATA', not_='sayfaya 7.2 notu eklendi')
def _(k, n):
    eps, t1, t2 = n
    kb, h, c = 1.380649e-23, 6.62607015e-34, 299792458.0
    sb = 2 * math.pi ** 5 * kb ** 4 / (15 * h ** 3 * c ** 2)
    assert HeatTransferAnalyzer().stefan_boltzmann == pytest.approx(sb, rel=1e-6) and f'{sb:.2e}' == '5.67e-08'
    esit(k, {r'\epsilon': eps, r'\sigma': q(sb, 'W/m^2/K^4'), 'T_1': q(t1, 'K'), 'T_2': q(t2, 'K')}, q(eps * sb * (t1 ** 4 - t2 ** 4), 'W/m^2'))


@sinama('s7_2', 2, ((1.5, 0.1), (6.0, 0.4)), program='hybrid_regression_models.MarxmanModel.gas_emissivity', kaynak='Beer–Lambert')
def _(k, n):
    kap, L = n
    i = solve_ivp(lambda x, y: -kap * y, (0, L), [1.0], rtol=1e-11, atol=1e-13).y[0, -1]
    esit(k, {r'\kappa': q(kap, '1/m'), 'L': q(L, 'm')}, q(1 - i), rel=1e-7)


@sinama('s7_2', 3, ((1800.0, 0.3, 0.2), (2400.0, 0.12, 0.35)), program='hybrid_regression_models.planck_mean_absorption (is yok)', kaynak='TNF Workshop, optik ince toplam')
def _(k, n):
    from hrma.analysis.hybrid_regression_models import planck_mean_absorption as f
    t, xh, xc = n
    e = {r'\kappa_{CO_2}': q(f(t, 0.0, xc), '1/m'), r'\kappa_{H_2O}': q(f(t, xh, 0.0), '1/m'), r'\kappa_{soot}': q(0.7, '1/m')}
    esit(k, e, q(f(t, xh, xc) + 0.7, '1/m'))


@sinama('s7_3', 1, ((350.0, 9.0e6), (25.0, 4.0e5)), kaynak='Fourier yasası')
def _(k, n):
    kk, akı = n
    esit(k, {'k': q(kk, 'W/m/K'), 'T': Islev(lambda x: q(1200.0 - akı / kk * x.v, 'K')), 'x': q(0.001, 'm')}, q(akı, 'W/m^2'), rel=1e-6)


@sinama('s7_3', 2, ((1.1e-4, 800.0), (4.0e-6, 2500.0)), kaynak='ısı denkleminin ayrık çözümü e^(−αK²t)·sin(Kx)')
def _(k, n):
    al, dalga = n
    T = lambda x, t: 300 + 50 * math.exp(-al * dalga ** 2 * t) * math.sin(dalga * x)
    x0, t0, h = 4e-4, 0.01, 1e-6
    lap = (T(x0 + h, t0) - 2 * T(x0, t0) + T(x0 - h, t0)) / h ** 2
    e = {r'\alpha': q(al, 'm^2/s'), 'dT/dt': q(-al * dalga ** 2 * (T(x0, t0) - 300), 'K/s')}
    from tests.support.formul_latex import ortam, _Ayristirici
    o = ortam(e) | {'∇²T': q(lap, 'K/m^2')}
    for yan in k.denklem(0):
        p = _Ayristirici(yan, o)
        f = p.toplam()
        p.bitti()
        yakin(f(o), e['dT/dt'], 1e-3)


@sinama('s7_3', 3, (('steel_4130',), ('copper',)), program='materials_db: k, ρ, c', kaynak='tanım (Incropera)')
def _(k, n):
    m = HeatTransferAnalyzer().materials[n[0]]
    a = k.deger({'k': q(m['thermal_conductivity'], 'W/m/K'), r'\rho': q(m['density'], 'kg/m^3'), 'C_p': q(m['specific_heat'], 'J/kg/K')})
    yakin(a, q(m['thermal_conductivity'] / (m['density'] * m['specific_heat']), 'm^2/s'))
    assert 1e-6 < a.v < 1.3e-4


# --- 9 ---------------------------------------------------------------------
ROKET = ((3200.0, 5200.0, 900.0), (2450.0, 60.0, 31.0))


@sinama('s9_1', 1, ROKET, program='bağımsız: m dv = −v_e dm sayısal integrali', kaynak=SUTTON + 'Denk. 4-6')
def _(k, n):
    c, m0, mf = n
    dv = solve_ivp(lambda m, v: -c / m, (m0, mf), [0.0], rtol=1e-11, atol=1e-10).y[0, -1]
    esit(k, {'v_e': q(c, 'm/s'), 'm_0': q(m0, 'kg'), 'm_f': q(mf, 'kg'), 'I_{sp}': q(c / G_0, 's'), 'g_0': q(G_0, 'm/s^2')}, q(dv, 'm/s'), rel=1e-7)


@sinama('s9_1', 2, ROKET, kaynak='9.1 birinci kutunun tersi')
def _(k, n):
    c, m0, mf = n
    esit(k, {'m_0': q(m0, 'kg'), 'm_f': q(mf, 'kg'), r'\Delta v': q(c * math.log(m0 / mf), 'm/s'), 'I_{sp}': q(c / G_0, 's'), 'g_0': q(G_0, 'm/s^2')}, q(m0 / mf))


@sinama('s9_2', 1, (6.578e6, 4.2164e7), kaynak='Newton: v²/r = μ/r²', program='launch_site_flight (μ)')
def _(k, r):
    mu = 3.986004418e14
    esit(k, {r'\mu': q(mu, 'm^3/s^2'), 'r': q(r, 'm')}, q(math.sqrt(mu / r ** 2 * r), 'm/s'))


@sinama('s9_2', 2, (6.378e6, 4.2164e7), kaynak='enerji: v²/2 = μ/r')
def _(k, r):
    mu = 3.986004418e14
    esit(k, {r'\mu': q(mu, 'm^3/s^2'), 'r': q(r, 'm'), 'v_{orbit}': q(math.sqrt(mu / r), 'm/s')}, q(math.sqrt(2 * mu / r), 'm/s'))


@sinama('s9_2', 3, (1, 2), kaynak='WGS84: GM = 3,986004418e14 m³/s²')
def _(k, n):
    esit(k, {}, q(3.986004418e14), yan=-1, rel=2e-6)
    esit(k, {'G': q(6.6743e-11, 'm^3/kg/s^2'), 'M': q(5.9722e24, 'kg')}, q(3.986004418e14, 'm^3/s^2'), yan=1, rel=1e-4)


UCUS = ((30.0, 0.0), (45.0, 0.12))                        # (yanma süresi, itki-hız açısı genliği)


def _ucus(n):
    """Düz Dünya'da nokta kütle: kayıplar kuvvet dengesinden, Δv_ideal'den BAĞIMSIZ."""
    tb, gen = n
    f, c, m0, cda, g = 3.2e4, 2700.0, 1100.0, 0.05, G_0
    m = lambda t: m0 - f / c * t
    ro = lambda h: 1.225 * math.exp(-h / 8500.0)
    de = lambda t: gen * math.sin(math.pi * t / tb)

    def y(t, s):
        v, th, h = s[:3]
        d = 0.5 * ro(h) * v * v * cda
        return [f / m(t) * math.cos(de(t)) - d / m(t) - g * math.sin(th), f / m(t) * math.sin(de(t)) / v - g * math.cos(th) / v,
                v * math.sin(th), g * math.sin(th), d / m(t)]
    s = solve_ivp(y, (0, tb), [60.0, math.radians(84.0), 0.0, 0.0, 0.0], rtol=1e-10, atol=1e-9, dense_output=True)
    ideal = c * math.log(m0 / m(tb))
    son = s.y[:, -1]
    e = {'t_{burn}': q(tb, 's'), 'g': q(g, 'm/s^2'), r'\theta': Islev(lambda t: q(s.sol(t.v)[1])), 'v': Islev(lambda t: q(s.sol(t.v)[0], 'm/s')),
         r'\rho': Islev(lambda t: q(ro(s.sol(t.v)[2]), 'kg/m^3')), 'C_d': 0.5, 'A': q(cda / 0.5, 'm^2'), 'm': Islev(lambda t: q(m(t.v), 'kg')),
         'F': q(f, 'N'), r'\delta': Islev(lambda t: q(de(t.v)))}
    return e, dict(ideal=ideal, dv=son[0] - 60.0, gk=son[3], sk=son[4], tb=tb)


@sinama('s9_3', 1, UCUS, program='bağımsız: nokta kütle uçuşu (ODE)', kaynak=SUTTON + 'Denk. 4-13, 4-19')
def _(k, n):
    e, s = _ucus(n)
    esit(k, e, q(s['gk'], 'm/s'), yan=1, rel=1e-6)
    sabit = {'t_{burn}': q(n[0], 's'), 'g_0': q(G_0, 'm/s^2'), r'\theta': 1.1}
    yakin(k.deger(sabit, yan=2), k.deger({'t_{burn}': q(n[0], 's'), 'g': q(G_0, 'm/s^2'), r'\theta': 1.1}, yan=1))


@sinama('s9_3', 2, UCUS, program='bağımsız: nokta kütle uçuşu (ODE)', kaynak=SUTTON + 'Denk. 4-13, 4-19')
def _(k, n):
    e, s = _ucus(n)
    esit(k, e, q(s['sk'], 'm/s'), rel=1e-6)


@sinama('s9_3', 3, ((45.0, 0.12), (30.0, 0.2)), sinif='düzeltildi', program='bağımsız: Δv_ideal − Δv − çekim − sürükleme (ODE)',
        kaynak='teğetsel kuvvet dengesi (elle türetme, kanıt dizininde)', not_='eski kutu ∫|θ̇|v dt dönüş ivmesidir; kütleçekim dönüşünde sıfır olması gerekirken olmuyordu')
def _(k, n):
    e, s = _ucus(n)
    esit(k, e, q(s['ideal'] - s['dv'] - s['gk'] - s['sk'], 'm/s'), rel=1e-6)
    e0, _s = _ucus((n[0], 0.0))
    assert k.deger(e0).v == pytest.approx(0.0, abs=1e-9)   # kütleçekim dönüşü


KADEME = (((3000.0, 4400.0), (100e3, 24e3), (31e3, 6e3), (6e3, 1.5e3)), ((2600.0, 2900.0, 4400.0), (5e5, 9e4, 2e4), (1.3e5, 3e4, 7e3), (3e4, 8e3, 2e3)))


def _kademe(n):
    v, m0, mb, ms = n
    kg = lambda x: Dizi([q(a, 'kg') for a in x])
    return {'n': len(v), 'v_{e,i}': Dizi([q(a, 'm/s') for a in v]), 'm_{0,i}': kg(m0), 'm_{b,i}': kg(mb), 'm_{s,i}': kg(ms),
            'MR_i': Dizi([q(a / b) for a, b in zip(m0, mb)])}, sum(a * math.log(b / c) for a, b, c in zip(v, m0, mb))


@sinama('s9_4', 1, KADEME, kaynak=SUTTON + 'Denk. 4-35, 4-36')
def _(k, n):
    e, dv = _kademe(n)
    esit(k, e, q(dv, 'm/s'))
    esit(k, e | {'i': 2}, q(n[1][1] / n[2][1]), denklem=1)


@sinama('s9_4', 2, (KADEME[0], ((2600.0, 2900.0), (5e5, 9e4), (1.3e5, 3e4), (3e4, 8e3))), kaynak=SUTTON + 'Denk. 4-36')
def _(k, n):
    e, dv = _kademe(n)
    env = {f'v_{{e{i}}}': e['v_{e,i}'][i - 1] for i in (1, 2)} | {f'MR_{i}': e['MR_i'][i - 1] for i in (1, 2)}
    esit(k, env, q(dv, 'm/s'))


@sinama('s9_4', 3, KADEME, kaynak='kütle defteri: üst kademe = tükenmiş kademe − atılan yapı')
def _(k, n):
    e, _dv = _kademe(n)
    e['m_{b,i}'] = Dizi([q(b, 'kg') for b in (31e3, 6e3, 2e3)])
    e['i'] = 1
    yakin(k.deger(e), q(31e3 - n[3][0], 'kg'))
    ust = q(31e3 - n[3][0], 'kg')
    e['m_{0,i}'] = Dizi([q(1e5, 'kg'), ust])
    yakin(k.deger(e, yan=0), ust)


@sinama('s9_4', 4, ((2, 16.0, 0.08), (3, 60.0, 0.1)), kaynak=SUTTON + 'Böl. 4.7 (benzer kademeler)', program='bağımsız: yük oranı taraması')
def _(k, n):
    adet, top, eps = n                                  # aynı I_sp ve yapı katsayısı
    mr = k.deger({'n': adet, 'MR_{total}': top}).yalin()
    yuk = lambda x: (1 / x - eps) / (1 - eps)             # kademe yük oranı
    en = max((yuk(a) * yuk((top / a ** (adet - 1)) if adet > 2 else top / a) * (yuk(a) if adet > 2 else 1.0), a)
             for a in np.linspace(mr * 0.7, min(mr * 1.4, 0.98 / eps), 14001) if top / a ** (adet - 1) < 1 / eps)[1]
    assert mr == pytest.approx(en, rel=2e-4)
    e, _dv = _kademe(KADEME[0])
    m0, mb = KADEME[0][1], KADEME[0][2]
    esit(k, e, q(m0[0] * m0[1] / mb[0] / mb[1]), denklem=1, yan=1)
    ucta = k.deger({'m_{0,1}': q(m0[0], 'kg'), 'm_{b,n}': q(mb[1], 'kg')}, denklem=1)
    yakin(ucta, q(m0[0] / mb[1]))
    assert r'\neq' in k.tex[0] and ucta.v != pytest.approx(m0[0] * m0[1] / mb[0] / mb[1])


@sinama('s9_5', 1, ((3.2e4, 1100.0, 2700.0), (900.0, 31.0, 2100.0)), program='trajectory_analysis thrust_to_weight', kaynak=SUTTON + 'Denk. 4-22')
def _(k, n):
    f, m, c = n
    esit(k, {'F': q(f, 'N'), 'm': q(m, 'kg'), 'g': q(G_0, 'm/s^2'), r'\dot{m}': q(f / c, 'kg/s'), 'v_e': q(c, 'm/s')}, q(f / (m * G_0)))


@sinama('s9_5', 2, ((3.2e4, 1100.0, 1.5), (900.0, 31.0, 0.6)), kaynak='uçuş yolu boyunca Newton (sürüklemesiz)')
def _(k, n):
    f, m, th = n
    itki, agir = np.array([math.cos(th), math.sin(th)]) * f, np.array([0.0, -m * G_0])
    yol = np.array([math.cos(th), math.sin(th)])
    esit(k, {'F': q(f, 'N'), 'm': q(m, 'kg'), 'g': q(G_0, 'm/s^2'), r'\theta': th}, q(float((itki + agir) @ yol) / m, 'm/s^2'))


@sinama('s9_5', 3, (math.pi / 2, 0.7), kaynak='9.5 ikinci kutuda a_net = 0')
def _(k, th):
    from tests.support.formul_latex import _dizin
    t = k.deger({r'\theta': th})
    m, g = 100.0, G_0
    a = _dizin()['s9_5', 2].deger({'F': q(t.v * m * g, 'N'), 'm': q(m, 'kg'), 'g': q(g, 'm/s^2'), r'\theta': th})
    assert a.v == pytest.approx(0.0, abs=1e-12)


# --- 13.1, 13.5, 13.6, 14.3, 14.4 --------------------------------------------
AKUS = ((1, 1150.0, 0.32), (3, 1020.0, 1.4))


def _boyuna(k, n):
    q_, c, L = n
    esit(k, {'n': q_, 'c': q(c, 'm/s'), 'L': q(L, 'm'), 'L_{chamber}': q(L, 'm')},
         q(2 * math.pi * acoustic_modes.longitudinal_frequency(c, L, q_), 'rad/s'))


sinama('s13_1', 1, AKUS, program='acoustic_modes.longitudinal_frequency', kaynak='NASA SP-194 Böl. 3',
       not_='kutu doğru; tablodaki birim Hz idi, rad/s yapıldı; ses hızı aralığı 300-1000 idi')(_boyuna)
sinama('s14_4', 1, AKUS, program='acoustic_modes.longitudinal_frequency', kaynak='NASA SP-194 Böl. 3')(_boyuna)


@sinama('s13_1', 2, ((40.0, 0.01), (-15.0, 0.05)), sinif='düzeltildi', kaynak='tanım: p̂ ∝ e^(αt) (Culick; NASA SP-194 Böl. 3)', program='stability/chug growth_rate_1_s tanımı',
        not_='eski kutu frekansın değişim hızını yazıyordu: sabit frekansta büyüyen salınıma 0 diyordu')
def _(k, n):
    al, t = n
    p = q(2e4 * math.exp(al * t), 'Pa')
    esit(k, {r'\hat{p}': p, r'd\hat{p}/dt': q(al * p.v, 'Pa/s')}, q(al, '1/s'))


KOC = ((1000.0, 2.2e9, 0.05, 0.002, 2.0e11, 3.0), (1140.0, 9.6e8, 0.08, 0.003, 7.0e10, 8.0))


@sinama('s13_5', 1, KOC, sinif='yeni', program='water_hammer.wave_speed, joukowsky_pressure_rise', kaynak='Wylie & Streeter 1978, Denk. 1-6, 1-10')
def _(k, n):
    ro, kh, d, t, e_, dv = n
    a, _rij = water_hammer.wave_speed(kh, ro, d, t, e_)
    esit(k, {'K': q(kh, 'Pa'), r'\rho': q(ro, 'kg/m^3'), 'D': q(d, 'm'), 'E': q(e_, 'Pa'), 't': q(t, 'm')}, q(a, 'm/s'), denklem=1)
    esit(k, {r'\rho': q(ro, 'kg/m^3'), 'a': q(a, 'm/s'), r'\Delta v': q(dv, 'm/s')}, q(water_hammer.joukowsky_pressure_rise(ro, a, dv), 'Pa'))


@sinama('s13_5', 2, ((3.0e6, 2.5, 1100.0, 0.03), (4.2e6, 6.0, 900.0, 0.2)), sinif='yeni', program='water_hammer.slow_closure_pressure_rise, critical_closure_time', kaynak='Michaud 1878; Wylie & Streeter 1978')
def _(k, n):
    dp, L, a, t = n
    kritik = water_hammer.critical_closure_time(L, a)
    assert t > kritik
    esit(k, {r'\Delta P': q(dp, 'Pa'), 'L': q(L, 'm'), 'a': q(a, 'm/s'), 't_{close}': q(t, 's')}, q(water_hammer.slow_closure_pressure_rise(dp, kritik, t), 'Pa'))


@sinama('s13_6', 1, ((0.15, 0.4, 9.80665), (0.9, 0.35, 32.0)), sinif='yeni', program='slosh_analysis.CylindricalTankSlosh.natural_frequency', kaynak='Dodge 2000 Denk. 1.40; NASA SP-8009')
def _(k, n):
    from hrma.analysis.slosh_analysis import CylindricalTankSlosh
    r, h, g = n
    esit(k, {'g_{eff}': q(g, 'm/s^2'), 'R': q(r, 'm'), 'h': q(h, 'm')}, q(CylindricalTankSlosh(r, h, g).natural_frequency()[0], 'rad/s'), rel=1e-5)


ATES = ((2.0, 0.030, 0.0015, 24.0, 3200.0, 1.0e5, 293.0), (0.5, 0.120, 0.0040, 28.0, 2900.0, 0.4e5, 288.0))


def _ates(n):
    from hrma.analysis import igniter_sizing as ig
    md, t, v, mw, tf, pi, ti = n
    ort = dict(main_mass_flow_kg_s=md, free_volume_m3=v, gas_molecular_weight_g_mol=mw, flame_temperature_K=tf,
               chamber_initial_pressure_Pa=pi, chamber_initial_temperature_K=ti)
    e = {r'\dot{m}': q(md, 'kg/s'), 'R': q(ig.specific_gas_constant(mw), 'J/kg/K'), 'T_{flame}': q(tf, 'K'), 'V_{free}': q(v, 'm^3'),
         'p_i': q(pi, 'Pa'), 'T_i': q(ti, 'K')}
    return ig, ort, e


@sinama('s13_7', 1, ATES, sinif='yeni', program='igniter_sizing.hard_start_pressure', kaynak='ideal gaz, sabit hacim')
def _(k, n):
    ig, ort, e = _ates(n)
    esit(k, e | {'t_{delay}': q(n[1], 's')}, q(ig.hard_start_pressure(ignition_delay_s=n[1], **ort), 'Pa'))


@sinama('s13_7', 2, ATES, sinif='yeni', program='igniter_sizing.safe_ignition_window_s', kaynak='13.7 birinci kutunun tersi')
def _(k, n):
    ig, ort, e = _ates(n)
    esit(k, e | {'p_{allow}': q(6.0e6, 'Pa')}, q(ig.safe_ignition_window_s(allowable_pressure_Pa=6.0e6, **ort), 's'))


@sinama('s14_3', 1, ((9000.0, 3200.0, 900.0), (2.2e4, 3500.0, 700.0)), sinif='düzeltildi', program='heat_transfer_analysis._design_heat_flux', kaynak='Bartz 1965; Leckner 1972',
        not_='eski üç kutu (q_base, Gauss, 1+0,5(1−e^(−t/τ))) programda yoktu; akı zamanla artıyor görünüyordu')
def _(k, n):
    hg, taw, tw = n
    a = HeatTransferAnalyzer()
    ort = dict(chamber_temperature=3400.0, chamber_pressure=5e6, gamma=1.2, local_diameter=0.05, emissivity=0.8, x_H2O=0.3, x_CO2=0.2, mach_local=1.0)
    rad = a._design_heat_flux(h_gas=0.0, taw=taw, t_wall=tw, **ort)
    esit(k, {'h_g': q(hg, 'W/m^2/K'), 'T_{aw}': q(taw, 'K'), 'T_w': q(tw, 'K'), 'q_{rad}': q(rad, 'W/m^2')},
         q(a._design_heat_flux(h_gas=hg, taw=taw, t_wall=tw, **ort), 'W/m^2'))


@sinama('s14_3', 2, ((0.35, 2.4), (0.6, 0.35)), sinif='düzeltildi', program='heat_transfer_analysis._bartz_coefficient', kaynak='Bartz 1965 Denk. 50',
        not_='eski kutu: uydurma 1 + 2·exp(−(x−x_t)²/L²)')
def _(k, n):
    from tests.support.formul_latex import _dizin
    alan, m = n
    gaz = {'gas_viscosity': 9.5e-5, 'gas_cp': 2100.0, 'prandtl': 0.55, 'gamma': 1.2}
    f = lambda a, mm: HeatTransferAnalyzer()._bartz_coefficient(0.03, 5e6, 1700.0, gaz, 3400.0, 900.0, 1.0, area_ratio_local=a, mach_local=mm)
    s = lambda mm: _dizin()['s7_1', 4].deger({'T_{wall}': q(900.0, 'K'), 'T_c': q(3400.0, 'K'), r'\gamma': 1.2, 'M': mm})
    e = {'A_t': q(alan, 'm^2'), 'A': q(1.0, 'm^2'), r'\sigma': s(m), r'\sigma_{throat}': s(1.0),
         'h_g': q(f(alan, m), 'W/m^2/K'), 'h_{g,throat}': q(f(1.0, 1.0), 'W/m^2/K')}
    for yan in (0, 1):
        esit(k, e, q(f(alan, m) / f(1.0, 1.0)), yan=yan)


@sinama('s14_3', 3, ((9000.0, 3200.0, 7850.0, 490.0, 0.005, 2.0e-3, 2.0), (1500.0, 2900.0, 8960.0, 385.0, 0.01, 0.05, 9.0)), sinif='düzeltildi',
        program='visualization.py T_w = T_eq − (T_eq − T_w0)·e^(−t/τ)', kaynak='toplu kapasite, enerji dengesi (ODE ile)', not_='eski kutu zamanla ARTAN akı yazıyordu')
def _(k, n):
    h, taw, ro, c, tw, rout, t = n
    t0, tdis = 293.15, 293.15
    teq = (h * taw + tdis / rout) / (h + 1 / rout)
    e = {r'\rho_w': q(ro, 'kg/m^3'), 'c_w': q(c, 'J/kg/K'), 't_w': q(tw, 'm'), 'h_g': q(h, 'W/m^2/K'), 'R_{out}': q(rout, 'm^2*K/W')}
    tau = k.deger(e, denklem=1)
    s = solve_ivp(lambda _t, T: (h * (taw - T) - (T - tdis) / rout) / (ro * c * tw), (0, t), [t0], rtol=1e-11, atol=1e-9)
    esit(k, {'T_{eq}': q(teq, 'K'), 'T_{w,0}': q(t0, 'K'), 't': q(t, 's'), r'\tau': tau}, q(s.y[0, -1], 'K'), rel=1e-7)


@sinama('s14_3', 4, ((2.0e4, 4.0), (1.5e5, 0.9)), program='regen_cooling.dittus_boelter_nu', kaynak='Dittus & Boelter 1930; Incropera Denk. 8.60')
def _(k, n):
    esit(k, {'Re': n[0], 'Pr': n[1]}, q(dittus_boelter_nu(*n)))


@sinama('s14_4', 2, ((900.0, 0.06, 190.0), (320.0, 0.11, 140.0)), kaynak='Strouhal sayısının tanımı')
def _(k, n):
    f, d, v = n
    esit(k, {'f': q(f, 'Hz'), 'D_{port}': q(d, 'm'), 'V_{mean}': q(v, 'm/s')}, q(d / (v / f)))   # çap ÷ girdap aralığı


@sinama('s14_4', 3, ((1.2, 9000.0, 30.0), (1.3, 6000.0, -25.0)), sinif='düzeltildi', kaynak='Rayleigh ölçütü; dalga denkleminden türetme (kanıt dizininde), Culick',
        program='bağımsız: p̈ + ω²p = (γ−1)·dq̇′/dt sayısal çözümü', not_='eski kutunun birimi K/m idi, büyüme oranı değildi')
def _(k, n):
    g, w, al = n
    b = 2 * al / (g - 1)                                # q̇′ = b·p′
    T = 2 * math.pi / w
    s = solve_ivp(lambda t, y: [y[1], (g - 1) * b * y[1] - w * w * y[0]], (0, 40 * T), [1e4, 0.0], rtol=1e-10, atol=1e-4, dense_output=True)
    genlik = lambda c: max(abs(s.sol(np.linspace(c * T, (c + 1) * T, 4001))[0]))
    olculen = math.log(genlik(39) / genlik(0)) / (39 * T)
    x = np.linspace(20 * T, 21 * T, 2001)
    p = s.sol(x)[0]
    e = {r'\gamma': g, r"\overline{p' \dot{q}'}": q(float(trapezoid(p * b * p, x) / T), 'Pa*W/m^3'), r"\overline{p'^2}": q(float(trapezoid(p * p, x) / T), 'Pa^2')}
    esit(k, e, q(olculen, '1/s'), rel=2e-3)


@sinama('s14_4', 4, (((1, 0), 1.841, 1150.0, 0.12), ((2, 0), 3.054, 1100.0, 0.3), ((0, 1), 3.832, 1100.0, 0.3)), sinif='yeni', program='acoustic_modes.transverse_frequency', kaynak='NASA SP-194 Böl. 3; Abramowitz & Stegun Tablo 9.5')
def _(k, n):
    kip, lam, c, d = n
    kok = acoustic_modes.transverse_root(*kip)
    assert kok == pytest.approx(lam, abs=5e-4) and f'{lam:.3f}' in k.ham
    esit(k, {r'\lambda_{mn}': kok, 'c': q(c, 'm/s'), 'D_c': q(d, 'm')}, q(acoustic_modes.transverse_frequency(c, d, kok), 'Hz'))


@sinama('s14_4', 5, ((5300.0, 1700.0), (2100.0, 900.0)), sinif='yeni', program='acoustic_modes.combined_frequency', kaynak='NASA SP-194 Böl. 3; Kinsler & Frey Böl. 9')
def _(k, n):
    esit(k, {'f_{mn}': q(n[0], 'Hz'), 'f_{long}': q(n[1], 'Hz')}, q(acoustic_modes.combined_frequency(*n), 'Hz'))


@pytest.mark.parametrize('b,i,nokta', kosu(__name__))
def test_kutu(b, i, nokta):
    sina(b, i, nokta)
