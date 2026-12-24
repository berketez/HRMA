# -*- coding: utf-8 -*-
"""Açık genleştirici (expander bleed) çevrimi — LE-9 / LE-5B sınıfı.

Yakıtın küçük bir kolu soğutma ceketinde ısınır, türbini (türbinleri) döndürür
ve ana odaya GİRMEDEN ayrı egzozdan ya da lüle uzatmasından atılır. Kapalı
genleştiriciden farkı: türbin karşı basıncı oda basıncından bağımsızdır, yüksek
basınç oranı kullanılabilir; bedeli atılan debinin düşük Isp'sidir (MHI
Technical Review 53(4), 2016, s. 29-30; IHI 技報 57(3), 2017, s. 58-60).

    solve_expander_bleed_cycle(...) → ExpanderBleedSolution (CycleSolution)

Denge (mil başına)::

    ṁ_t · η_t · [h(T, p) − h_s(p/PR, s)] = Σ ṁ·Δp/(ρ·η_p)
    Isp_motor = [(ṁ − ṁ_b)·Isp_oda + ṁ_b·Isp_egzoz] / ṁ

Türbin işi gerçek gaz izentropik entalpi düşümüdür
(``cycle_power_balance._turbine_work_real_gas``; kapalı genleştirici dalıyla
AYNI işlev), pompa gücü de aynı ``_pump_power_w``.

İki kip:

* ``tit_K`` verilir → sızdırma debisi güç dengesinden, ceketin SAĞLAMASI
  GEREKEN ısı enerji dengesinden çıkar. ``regen_heat_kw`` da verilirse ısı
  payı yayımlanır; ısı yetmiyorsa çözüm kapanmaz.
* yalnız ``regen_heat_kw`` verilir → türbin giriş sıcaklığı ısıdan gelir.
  Ceketi yalnız sızdırma kolu soğutuyorsa türbin gücü ≈ η·x·Q'dur ve debiye
  çok zayıf bağlıdır; kökün ısı yüküne duyarlılığı ``bleed_heat_sensitivity``
  alanında yayımlanır.

Ceket girişi pompa ÇIKIŞIDIR: h = h(T_depo, p_giriş) + P_pompa/ṁ. (Kapalı
``expander`` dalı pompa ısınmasını hesaba katmaz.)

Birimler: güç W, basınç bar, debi kg/s, sıcaklık K, ısı kW, Isp s.
"""

import math
from dataclasses import dataclass, field
from typing import Callable, Dict, Optional, Union

import numpy as np
from scipy.optimize import brentq

from hrma.analysis._input_guards import require_positive
from hrma.constants import G_0, PA_PER_BAR, R_UNIVERSAL
from hrma.engines.cycle_power_balance import (
    BLEED_FRACTION_FAIL, BLEED_FRACTION_WARN, COOLPROP_FLUID, CycleSolution,
    DENSITY_NBP_KG_M3, ETA_PUMP_DEFAULT, ETA_TURBINE_OPEN_DEFAULT,
    FUEL_MOLAR_MASS_KG_KMOL, FUEL_NBP_K, INJECTOR_DP_FRAC_LIQUID_DEFAULT,
    TIT_UNCOOLED_LIMIT_K, _eta_gate, _exhaust_isp_s, _norm_fuel, _norm_ox,
    _pump_dict, _pump_feasibility_gate, _pump_power_w, _shaft_dict,
    _turbine_dict, _turbine_work_real_gas, _w)

__all__ = ['solve_expander_bleed_cycle', 'ExpanderBleedSolution',
           'exhaust_nozzle_isp_s']

EXPANDER_BLEED_CYCLE = 'expander_bleed'
ARRANGEMENTS = ('single_shaft', 'series')
COOLANT_BRANCHES = ('bleed', 'all_fuel')
MR_BASES = ('chamber', 'engine')
#: Stokiyometrik O/F (kütle): H2 + ½O2 ve CH4 + 2O2; mol kütleleri NIST.
STOICHIOMETRIC_OF = {'lh2': 0.5 * 31.998 / 2.016,
                     'methane': 2.0 * 31.998 / 16.043}
_FIXED_POINT_REL_TOL = 1e-13
_MAX_ITER = 200


@dataclass
class ExpanderBleedSolution(CycleSolution):
    """``CycleSolution`` + ceket, sızdırma ve egzoz blokları."""
    regen_jacket: Dict = field(default_factory=dict)
    bleed: Dict = field(default_factory=dict)
    turbine_exhaust: Dict = field(default_factory=dict)
    #: Motor O/F'i (pompalanan debiler); oda O/F'i ``main_chamber.mr``.
    engine_mr: Optional[float] = None


def _warn(code: str, severity: str, fallback: str, **params) -> Dict:
    return {'code': code, 'params': params, 'severity': severity,
            'fallback': fallback}


def _optional(name, value):
    return None if value is None else require_positive(value, name)


def _pressure_ratio(name, value):
    v = _optional(name, value)
    if v is not None and v <= 1.0:
        raise ValueError(f'{name} is inlet / exit pressure and must exceed '
                         f'1, got {v!r}')
    return v


def _prop(out, a, va, b, vb, fluid) -> float:
    import CoolProp.CoolProp as CP
    return float(CP.PropsSI(out, a, va, b, vb, fluid))


def _turbine_gas(fuel: str, fluid: str, t_k: float, p_bar: float) -> Dict:
    """Türbin girişindeki gaz durumu (``expander`` dalıyla aynı anahtarlar)."""
    p = p_bar * PA_PER_BAR
    cp = _prop('C', 'T', t_k, 'P', p, fluid)
    cv = _prop('O', 'T', t_k, 'P', p, fluid)
    r_sp = R_UNIVERSAL / FUEL_MOLAR_MASS_KG_KMOL[fuel]
    return {'temperature_K': t_k,
            'molecular_weight': FUEL_MOLAR_MASS_KG_KMOL[fuel],
            'cp_J_kgK': cp, 'cv_J_kgK': cv, 'gamma': cp / cv,
            'gamma_thermally_perfect': cp / max(cp - r_sp, 1e-6),
            'inlet_pressure_bar': p_bar,
            'model': ('real-gas CoolProp state at the turbine inlet; turbine '
                      'work from the isentropic enthalpy drop')}


def exhaust_nozzle_isp_s(gas: Dict, t_k: float, p_bar: float,
                         p_amb_bar: float,
                         area_ratio: Optional[float] = None) -> float:
    """Türbin egzoz lülesinin Isp'si [s].

    ``area_ratio`` yoksa gaz jeneratörü dalının modeli: ortama ideal
    genişleme. Verilirse sabit alan oranlı lüle: çıkış Mach sayısı alan
    bağıntısından, itkiye (p_e − p_a)·A_e eklenir (Sutton & Biblarz 9. baskı
    Böl. 3). Akış boğazda boğulmuş ve lüle dolu kabul edilir.
    """
    if area_ratio is None:
        return _exhaust_isp_s(gas, t_k, p_bar, p_amb_bar)
    eps = require_positive(area_ratio, 'exhaust_area_ratio')
    if eps < 1.0:
        raise ValueError('exhaust_area_ratio cannot be below 1')
    g = gas['gamma']
    r = gas['cp_J_kgK'] * (g - 1.0) / g
    crit = (2.0 / (g + 1.0)) ** (g / (g - 1.0))
    if p_amb_bar >= p_bar * crit:
        return 0.0                              # boğulmaz; çağıran uyarır

    def area(m):
        return ((2.0 / (g + 1.0) * (1.0 + (g - 1.0) / 2.0 * m * m))
                ** ((g + 1.0) / (2.0 * (g - 1.0))) / m)
    hi = 2.0
    while area(hi) < eps:
        hi *= 2.0
    mach = 1.0 if eps == 1.0 else brentq(lambda m: area(m) - eps, 1.0, hi,
                                         xtol=1e-14, rtol=8.9e-16)
    tr = 1.0 + (g - 1.0) / 2.0 * mach * mach
    te, pe = t_k / tr, p_bar * tr ** (-g / (g - 1.0))
    ve = mach * math.sqrt(g * r * te)
    # A_e/ṁ = R·T_e/(p_e·v_e); basınç birimi sadeleşir
    return (ve + (1.0 - p_amb_bar / pe) * r * te / ve) / G_0


def solve_expander_bleed_cycle(
        pc_bar: float, mdot_total: float, mr: float, fuel: str,
        oxidizer: str = 'lox', *,
        turbine_pr: Optional[float] = None,
        turbine_pr_ox: Optional[float] = None,
        tit_K: Optional[float] = None,
        regen_heat_kw: Optional[float] = None,
        turbine_arrangement: str = 'single_shaft',
        coolant_branch: str = 'bleed',
        mr_basis: str = 'chamber',
        rho_ox: Optional[float] = None, rho_fuel: Optional[float] = None,
        pump_inlet_ox_bar: float = 3.0, pump_inlet_fuel_bar: float = 3.0,
        line_dp_ox_bar: float = 2.0, line_dp_fuel_bar: float = 2.0,
        regen_dp_bar: float = 0.0,
        injector_dp_frac: float = INJECTOR_DP_FRAC_LIQUID_DEFAULT,
        eta_pump_ox: float = ETA_PUMP_DEFAULT,
        eta_pump_fuel: float = ETA_PUMP_DEFAULT,
        eta_turbine: Optional[float] = None,
        eta_turbine_ox: Optional[float] = None,
        pump_discharge_ox_bar: Optional[float] = None,
        pump_discharge_fuel_bar: Optional[float] = None,
        turbine_inlet_pressure_bar: Optional[float] = None,
        turbine_inlet_pressure_ox_bar: Optional[float] = None,
        fuel_inlet_temp_K: Optional[float] = None,
        exhaust_area_ratio: Optional[float] = None,
        ambient_pressure_bar: float = 1.01325,
        isp_main_s: Union[None, float, Callable[[float], float]] = None,
        initial_bleed_fraction: float = 0.03) -> ExpanderBleedSolution:
    """Açık genleştirici çevriminin güç dengesi.

    ``turbine_arrangement``: ``single_shaft`` — iki pompa bir türbinde;
    ``series`` — yakıt türbini, ardından oksitleyici türbini (LE-9, LE-5B);
    ``turbine_pr`` yakıt, ``turbine_pr_ox`` oksitleyici türbininindir. İki
    türbinin istediği debi farklıysa fark ötekinin çevresinden geçirilir.

    ``coolant_branch``: ceketten yalnız sızdırma kolu (``bleed``) ya da bütün
    yakıt (``all_fuel``) geçer. ``mr_basis``: ``mr`` oda (``solve_cycle``
    anlamı) ya da motor (pompalanan toplam) karışım oranıdır. ``isp_main_s``
    sayı ya da oda O/F'ini alıp Isp döndüren işlevdir.

    ``pump_discharge_*`` verilmezse oda zincirinden, türbin giriş basıncı
    verilmezse yakıt pompası çıkışından (hat ve ceket düşümü) kurulur.
    """
    fuel, oxidizer = _norm_fuel(fuel), _norm_ox(oxidizer)
    pc_bar = require_positive(pc_bar, 'pc_bar')
    mdot_total = require_positive(mdot_total, 'mdot_total')
    mr = require_positive(mr, 'mr')
    if turbine_arrangement not in ARRANGEMENTS:
        raise ValueError(f'turbine_arrangement must be one of {ARRANGEMENTS},'
                         f' got {turbine_arrangement!r}')
    if coolant_branch not in COOLANT_BRANCHES:
        raise ValueError(f'coolant_branch must be one of {COOLANT_BRANCHES}, '
                         f'got {coolant_branch!r}')
    if mr_basis not in MR_BASES:
        raise ValueError(f'mr_basis must be one of {MR_BASES}, got '
                         f'{mr_basis!r}')
    series = turbine_arrangement == 'series'
    turbine_pr = _pressure_ratio('turbine_pr', turbine_pr)
    turbine_pr_ox = _pressure_ratio('turbine_pr_ox', turbine_pr_ox)
    tit_K = _optional('tit_K', tit_K)
    regen_heat_kw = _optional('regen_heat_kw', regen_heat_kw)
    f0 = require_positive(initial_bleed_fraction, 'initial_bleed_fraction')
    if f0 >= 1.0:
        raise ValueError('initial_bleed_fraction must be below 1')
    eta_pump_ox = _eta_gate('eta_pump_ox', eta_pump_ox)
    eta_pump_fuel = _eta_gate('eta_pump_fuel', eta_pump_fuel)

    sol = ExpanderBleedSolution(cycle_type=EXPANDER_BLEED_CYCLE)

    def refuse(codes, warning):
        sol.converged = False
        sol.not_modelled += [c for c in codes if c not in sol.not_modelled]
        sol.warnings.append(warning)
        return sol

    if eta_turbine is None:
        eta_turbine = ETA_TURBINE_OPEN_DEFAULT
        sol.assumptions.append(_w('warn.cycle.turbine_eff_open_assumed',
                                  'info', eta=eta_turbine))
    eta_turbine = _eta_gate('eta_turbine', eta_turbine)
    eta_turbine_ox = _eta_gate(
        'eta_turbine_ox',
        eta_turbine if eta_turbine_ox is None else eta_turbine_ox)

    fluid = COOLPROP_FLUID.get(fuel)
    if fluid is None:
        return refuse(['turbine_inlet_state', 'power_balance'], _w(
            'warn.cycle.expander_fuel_unsupported', 'critical', fuel=fuel))
    missing = [n for n, v in (('turbine_pr', turbine_pr),
                              ('turbine_pr_ox',
                               turbine_pr_ox if series else 1.0)) if v is None]
    if tit_K is None and regen_heat_kw is None:
        missing.append('tit_K or regen_heat_kw')
    if missing:
        return refuse(['turbine_inlet_state', 'power_balance'], _warn(
            'warn.cycle.expander_bleed_inputs_missing', 'critical',
            'The expander bleed cycle needs ' + ', '.join(missing)
            + '; no default is assumed.', missing=missing))

    if rho_ox is None:
        rho_ox = DENSITY_NBP_KG_M3[oxidizer]
        sol.assumptions.append(_w('warn.cycle.ox_density_nbp', 'info',
                                  rho=rho_ox))
    if rho_fuel is None:
        rho_fuel = DENSITY_NBP_KG_M3[fuel]
        sol.assumptions.append(_w('warn.cycle.fuel_density_nbp', 'info',
                                  rho=rho_fuel))
    if fuel_inlet_temp_K is None:
        fuel_inlet_temp_K = FUEL_NBP_K[fuel]
        sol.assumptions.append(_w('warn.cycle.fuel_pump_inlet_nbp_assumed',
                                  'info', temp_k=fuel_inlet_temp_K))
    t_f0 = require_positive(fuel_inlet_temp_K, 'fuel_inlet_temp_K')
    sol.assumptions.append(_w('warn.cycle.liquid_injector_dp', 'info',
                              frac=injector_dp_frac))

    # --- basınç zinciri -----------------------------------------------------
    p_inj = pc_bar + injector_dp_frac * pc_bar
    jacket_in_main = regen_dp_bar if coolant_branch == 'all_fuel' else 0.0
    disch_ox = (_optional('pump_discharge_ox_bar', pump_discharge_ox_bar)
                or p_inj + line_dp_ox_bar)
    disch_f = (_optional('pump_discharge_fuel_bar', pump_discharge_fuel_bar)
               or p_inj + line_dp_fuel_bar + jacket_in_main)
    p_t1 = _optional('turbine_inlet_pressure_bar', turbine_inlet_pressure_bar)
    if p_t1 is None:
        p_t1 = disch_f - line_dp_fuel_bar - regen_dp_bar
    if not 0.0 < p_t1 < disch_f:
        return refuse(['turbine_inlet_state', 'power_balance'], _warn(
            'warn.cycle.expander_bleed_turbine_pressure', 'critical',
            'The turbine inlet pressure must lie between zero and the fuel '
            'pump discharge pressure.', p_turbine_bar=p_t1,
            p_discharge_bar=disch_f))
    p_x1 = p_t1 / turbine_pr
    p_t2 = p_x2 = None
    if series:
        p_t2 = _optional('turbine_inlet_pressure_ox_bar',
                         turbine_inlet_pressure_ox_bar) or p_x1
        if p_t2 > p_x1 * (1.0 + 1e-12):
            return refuse(['power_balance'], _warn(
                'warn.cycle.expander_bleed_turbine_pressure', 'critical',
                'The second turbine cannot start above the exit pressure of '
                'the first one.', p_turbine_bar=p_t2, p_discharge_bar=p_x1))
        p_x2 = p_t2 / turbine_pr_ox
    p_exh = p_x2 if series else p_x1

    # --- debi bölüşümü ------------------------------------------------------
    def flows(bleed):
        """(ṁ_ox, ṁ_yakıt_pompa, ṁ_yakıt_oda)."""
        if mr_basis == 'engine':
            m_ox = mdot_total * mr / (1.0 + mr)
            return m_ox, mdot_total - m_ox, mdot_total - m_ox - bleed
        main = mdot_total - bleed
        m_ox = main * mr / (1.0 + mr)
        return m_ox, (main - m_ox) + bleed, main - m_ox

    def pump_powers(bleed):
        m_ox, m_f, _ = flows(bleed)
        return (_pump_power_w(m_ox, disch_ox - pump_inlet_ox_bar, rho_ox,
                              eta_pump_ox),
                _pump_power_w(m_f, disch_f - pump_inlet_fuel_bar, rho_fuel,
                              eta_pump_fuel))

    h_tank = _prop('H', 'T', t_f0, 'P', pump_inlet_fuel_bar * PA_PER_BAR,
                   fluid)

    def jacket_inlet_h(bleed):
        return h_tank + pump_powers(bleed)[1] / flows(bleed)[1]

    def coolant_flow(bleed):
        return bleed if coolant_branch == 'bleed' else flows(bleed)[1]

    # --- verilen giriş sıcaklığında her iki türbinin istediği debi ----------
    def bleed_required(bleed, tit):
        """Güç dengesinin istediği sızdırma debisi ve türbin durumları."""
        p_ox, p_f = pump_powers(bleed)
        dh1, t_x1 = _turbine_work_real_gas(fluid, tit, p_t1 * PA_PER_BAR,
                                           turbine_pr, eta_turbine)
        if not series:
            need = (p_ox + p_f) / dh1
            return need, {'p_ox': p_ox, 'p_f': p_f, 'm1': need, 'dh1': dh1,
                          't_x1': t_x1}
        m1 = p_f / dh1
        h_in = _prop('H', 'T', tit, 'P', p_t1 * PA_PER_BAR, fluid)
        h_x1 = h_in - dh1

        def second(flow):
            """Akış ``flow`` ≥ m1 iken karışımın ikinci türbin işi."""
            h2 = (m1 * h_x1 + (flow - m1) * h_in) / flow
            t2 = _prop('T', 'H', h2, 'P', p_t2 * PA_PER_BAR, fluid)
            dh2, t_x2 = _turbine_work_real_gas(
                fluid, t2, p_t2 * PA_PER_BAR, turbine_pr_ox, eta_turbine_ox)
            return t2, dh2, t_x2, h2
        t2, dh2, t_x2, h2 = second(m1)
        m2 = p_ox / dh2
        if m2 > m1:
            # Yakıt türbininin çevresinden geçen akış ikinciyi besler.
            hi = m2
            m2 = brentq(lambda f: f * second(f)[1] - p_ox, m1, hi,
                        xtol=1e-14 * hi, rtol=8.9e-16)
            t2, dh2, t_x2, h2 = second(m2)
        return max(m1, m2), {
            'p_ox': p_ox, 'p_f': p_f, 'm1': m1, 'dh1': dh1, 't_x1': t_x1,
            'm2': m2, 'dh2': dh2, 't_in2': t2, 't_x2': t_x2, 'h_x1': h_x1,
            'h_x2': h2 - dh2}

    def tit_from_heat(bleed):
        h = jacket_inlet_h(bleed) + (regen_heat_kw * 1e3
                                     / coolant_flow(bleed))
        return _prop('T', 'H', h, 'P', p_t1 * PA_PER_BAR, fluid)

    # --- kök ---------------------------------------------------------------
    sensitivity = None
    bleed = f0 * mdot_total
    try:
        if tit_K is not None:
            # Sabit nokta: debi ihtiyacı debiye yalnız pompa bölüşümünden
            # bağlıdır; daralma güçlü.
            done = False
            for it in range(1, _MAX_ITER + 1):
                new, _ = bleed_required(bleed, tit_K)
                if not new < mdot_total:
                    raise _Infeasible(new / mdot_total)
                if abs(new - bleed) <= _FIXED_POINT_REL_TOL * max(new,
                                                                  1e-12):
                    bleed, done = new, True
                    break
                bleed = new
            sol.iterations = it
            if not done:
                return refuse(['power_balance'], _warn(
                    'warn.cycle.expander_bleed_not_converged', 'critical',
                    'The bleed flow fixed point did not converge.',
                    iterations=it))
        else:
            root = _heat_driven_root(bleed_required, tit_from_heat, flows,
                                      mdot_total, fluid)
            if root['status'] != 'ok':
                return refuse(['turbine_inlet_state', 'power_balance'], _warn(
                    'warn.cycle.expander_bleed_heat_out_of_window',
                    'critical', root['basis'], regen_heat_kw=regen_heat_kw,
                    side=root['side']))
            bleed, sol.iterations = root['bleed'], root['iterations']
    except _Infeasible as exc:
        sol.warnings.append(_w('warn.cycle.open_cycle_bleed_infeasible',
                               'critical',
                               pct=round(float(exc.fraction * 100), 0)))
        sol.not_modelled.append('power_balance')
        return sol
    except ValueError as exc:                      # CoolProp durum dışı
        return refuse(['turbine_inlet_state', 'power_balance'], _w(
            'warn.cycle.coolprop_state_failed', 'critical', error=str(exc)))

    tit = tit_K if tit_K is not None else tit_from_heat(bleed)
    need, st = bleed_required(bleed, tit)
    frac = bleed / mdot_total
    if frac > BLEED_FRACTION_FAIL or flows(bleed)[2] <= 0.0:
        return refuse(['power_balance'], _w(
            'warn.cycle.open_cycle_bleed_infeasible', 'critical',
            pct=round(float(frac * 100), 0)))
    if frac > BLEED_FRACTION_WARN:
        sol.warnings.append(_w('warn.cycle.open_cycle_bleed_high', 'warning',
                               pct=round(float(frac * 100), 0)))
    if tit > TIT_UNCOOLED_LIMIT_K:
        sol.warnings.append(_w('warn.cycle.tit_exceeds_uncooled', 'warning',
                               tit=round(float(tit), 0),
                               limit=round(float(TIT_UNCOOLED_LIMIT_K), 0)))

    # --- ceket ---------------------------------------------------------------
    m_ox, m_f, m_f_main = flows(bleed)
    h_in_j = jacket_inlet_h(bleed)
    h_out_j = _prop('H', 'T', tit, 'P', p_t1 * PA_PER_BAR, fluid)
    m_cool = coolant_flow(bleed)
    q_req = m_cool * (h_out_j - h_in_j) / 1e3
    margin = None if regen_heat_kw is None else regen_heat_kw - q_req
    if tit_K is None:
        dq = 1e-4
        try:
            base = regen_heat_kw
            regen_heat_kw = base * (1.0 + dq)
            b_up = _heat_driven_root(bleed_required, tit_from_heat, flows,
                                     mdot_total, fluid).get('bleed')
            if b_up:
                sensitivity = math.log(b_up / bleed) / math.log1p(dq)
        except ValueError:
            sensitivity = None
        finally:
            regen_heat_kw = base
    sol.regen_jacket = {
        'status': 'ok', 'coolant_branch': coolant_branch,
        'coolant_flow_kg_s': m_cool,
        'inlet_temperature_k': _prop('T', 'H', h_in_j, 'P',
                                     disch_f * PA_PER_BAR, fluid),
        'exit_temperature_k': tit, 'heat_required_kw': q_req,
        'heat_available_kw': regen_heat_kw, 'heat_margin_kw': margin,
        'branch_pressure_drop_bar': disch_f - p_t1,
        'bleed_heat_sensitivity': sensitivity,
        'basis': ('jacket energy balance on real-gas enthalpy: inlet is the '
                  'pump exit (tank enthalpy + shaft work per kg), exit is '
                  'the turbine inlet. bleed_heat_sensitivity is '
                  'd ln(bleed)/d ln(heat), only when the heat is the input')}
    if margin is not None and tit_K is not None and margin < 0.0:
        return refuse(['power_balance'], _warn(
            'warn.cycle.expander_bleed_heat_short', 'critical',
            'The cooling jacket supplies less heat than the turbine inlet '
            'temperature needs.', required_kw=q_req,
            available_kw=regen_heat_kw))

    # --- miller --------------------------------------------------------------
    pump_ox = _pump_dict('oxidizer', m_ox, pump_inlet_ox_bar, disch_ox,
                         st['p_ox'], eta_pump_ox)
    pump_f = _pump_dict('fuel', m_f, pump_inlet_fuel_bar, disch_f, st['p_f'],
                        eta_pump_fuel)
    gas1 = _turbine_gas(fuel, fluid, tit, p_t1)
    turb1 = _turbine_dict(st['m1'], tit, p_t1, turbine_pr, gas1, eta_turbine,
                          st['dh1'], st['m1'] * st['dh1'],
                          exit_temp_K=st['t_x1'])
    if series:
        gas2 = _turbine_gas(fuel, fluid, st['t_in2'], p_t2)
        turb2 = _turbine_dict(st['m2'], st['t_in2'], p_t2, turbine_pr_ox,
                              gas2, eta_turbine_ox, st['dh2'],
                              st['m2'] * st['dh2'], exit_temp_K=st['t_x2'])
        sol.shafts = [
            _shaft_dict('fuel', [pump_f], turb1, st['p_f'],
                        turb1['power_W']),
            _shaft_dict('ox', [pump_ox], turb2, st['p_ox'],
                        turb2['power_W'])]
        m_max = max(st['m1'], st['m2'])
        by1, by2 = m_max - st['m1'], m_max - st['m2']
        # İkinci türbinin çevresinden geçen gaz birinci türbin çıkışıdır.
        h_exh = (st['m2'] * st['h_x2'] + by2 * st['h_x1']) / bleed
        t_exh = _prop('T', 'H', h_exh, 'P', p_exh * PA_PER_BAR, fluid)
        turbine_power = turb1['power_W'] + turb2['power_W']
    else:
        sol.shafts = [_shaft_dict('main', [pump_ox, pump_f], turb1,
                                  st['p_ox'] + st['p_f'], turb1['power_W'])]
        by1, by2, t_exh = 0.0, None, st['t_x1']
        turbine_power = turb1['power_W']
    sol.power_residual_rel = max(s['power_residual_rel'] for s in sol.shafts)
    sol.pump_discharge_ox_bar, sol.pump_discharge_fuel_bar = disch_ox, disch_f
    sol.pump_power_ox_W, sol.pump_power_fuel_W = st['p_ox'], st['p_f']
    sol.pump_power_total_W = st['p_ox'] + st['p_f']
    sol.turbine_power_total_W = turbine_power
    sol.turbine_mdot_total_kg_s = bleed

    # --- oda, egzoz, Isp -----------------------------------------------------
    main = m_ox + m_f_main
    mr_c = m_ox / m_f_main
    sol.engine_mr = m_ox / m_f
    if mr_c > STOICHIOMETRIC_OF[fuel]:
        # Sızdırma ana odadan yakıt eksiltir; motor O/F'i sabit tutulunca
        # oda oksitleyicice zengine geçebilir.
        sol.warnings.append(_warn(
            'warn.cycle.expander_bleed_chamber_over_stoichiometric',
            'warning', 'The bleed leaves the main chamber above the '
            'stoichiometric mixture ratio.', mr=round(float(mr_c), 2),
            limit=round(float(STOICHIOMETRIC_OF[fuel]), 2)))
    fuel_stream = {'label': 'liquid fuel', 'mdot_kg_s': m_f_main,
                   'pressure_bar': p_inj, 'phase': 'liquid'}
    if coolant_branch == 'all_fuel':
        fuel_stream.update(phase='supercritical', temperature_K=tit)
    sol.main_chamber = {
        'mdot_kg_s': main, 'mr': mr_c,
        'inlet_streams': [
            {'label': 'liquid oxidizer', 'mdot_kg_s': m_ox,
             'pressure_bar': p_inj, 'phase': 'liquid'}, fuel_stream]}
    sol.bleed = {
        'mdot_kg_s': bleed, 'fraction_of_total': frac,
        'fraction_of_fuel': bleed / m_f,
        'turbine_bypass_kg_s': {'fuel_turbine': by1, 'ox_turbine': by2},
        'overall_pressure_ratio': p_t1 / p_exh}
    gas_x = _turbine_gas(fuel, fluid, t_exh, p_exh)
    # Egzoz lülesi termik mükemmel gazla: basınç düşük, γ = cp/(cp − R).
    gas_x['gamma'] = gas_x['gamma_thermally_perfect']
    isp_x = exhaust_nozzle_isp_s(gas_x, t_exh, p_exh, ambient_pressure_bar,
                                 exhaust_area_ratio)
    if isp_x <= 0.0:
        sol.warnings.append(_w('warn.cycle.turbine_exit_below_ambient',
                               'warning', p_exit=round(float(p_exh), 2),
                               ambient=round(float(ambient_pressure_bar), 2)))
    sol.secondary_exhaust_isp_s = isp_x
    sol.turbine_exhaust = {
        'mdot_kg_s': bleed, 'temperature_k': t_exh, 'pressure_bar': p_exh,
        'isp_s': isp_x, 'area_ratio': exhaust_area_ratio, 'gas': gas_x,
        'basis': ('ideal expansion to ambient' if exhaust_area_ratio is None
                  else 'fixed area ratio nozzle')
        + ', thermally perfect gas at the turbine exit state'}
    isp_c = isp_main_s(mr_c) if callable(isp_main_s) else isp_main_s
    if isp_c is None:
        sol.isp_mode = 'not_modelled'
        sol.not_modelled.append('isp_loss')
        sol.warnings.append(_w('warn.cycle.open_cycle_isp_not_supplied',
                               'warning'))
    else:
        isp_c = require_positive(isp_c, 'isp_main_s')
        sol.isp_engine_s = (main * isp_c + bleed * isp_x) / mdot_total
        sol.isp_loss_s = isp_c - sol.isp_engine_s
        sol.isp_mode = 'open_cycle_mixture_average'
    sol.converged = True
    return _pump_feasibility_gate(sol)


class _Infeasible(Exception):
    def __init__(self, fraction):
        super().__init__(fraction)
        self.fraction = fraction


def _heat_driven_root(bleed_required, tit_from_heat, flows, mdot_total,
                       fluid) -> Dict:
    """Verilen ceket ısısında sızdırma debisi (iki soğutma düzeni de).

    Artık g(ṁ_b) = ṁ_b − ṁ_gereken(ṁ_b, T(ṁ_b)). Sabit nokta yineleme burada
    güvenli değildir: sızdırma arttıkça gaz soğur ve gereken debi büyür
    (kazanç, yalnız sızdırma soğutuyorsa ≈ 1; bütün yakıt soğutuyorsa ısı
    kıtken 1'i geçer). Kök ayraçla aranır; birden çok kök varsa KÜÇÜK debili
    olan alınır. Alt uç: gazın sıcaklığı EOS sınırına (Tmax) değer; üst uç:
    oda yakıtı biter ya da sızdırma ``BLEED_FRACTION_FAIL``i geçer.
    """
    import CoolProp.CoolProp as CP
    t_max = float(CP.PropsSI('Tmax', fluid))
    count = 0

    def g(b):
        nonlocal count
        count += 1
        return b - bleed_required(b, tit_from_heat(b))[0]

    lo_ok = None
    grid = np.geomspace(1e-4 * mdot_total, 0.999 * BLEED_FRACTION_FAIL
                        * mdot_total, 80)
    prev = None
    for b in grid:
        if flows(b)[2] <= 0.0:
            break
        try:
            if tit_from_heat(b) >= t_max:
                continue
            v = g(b)
        except ValueError:
            continue
        if lo_ok is None:
            lo_ok = v
        if prev is not None and prev[1] < 0.0 <= v:
            root = brentq(g, prev[0], b, xtol=1e-15 * b, rtol=8.9e-16)
            return {'status': 'ok', 'bleed': root, 'iterations': count}
        prev = (b, v)
    surplus = lo_ok is None or lo_ok >= 0.0
    return {'status': 'rejected',
            'side': 'surplus' if surplus else 'deficit',
            'basis': ('the jacket heat gives more turbine power than the '
                      'pumps need at every bleed flow below the equation of '
                      'state temperature limit; set the turbine inlet '
                      'temperature instead and read the required heat'
                      if surplus else
                      'the jacket heat cannot give the turbine power the '
                      'pumps need at any bleed flow')}
