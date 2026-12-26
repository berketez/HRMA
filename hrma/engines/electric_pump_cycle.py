# -*- coding: utf-8 -*-
"""Elektrikli pompa çevrimi (Rutherford sınıfı) ve gaz jeneratörüyle kıyası.

Pompaları türbin yerine batarya → evirici → elektrik motoru zinciri sürer.
Türbin gazı olmadığı için çevrim Isp kaybı yoktur; bedeli yanma boyunca
taşınan (ya da biten parçası atılan) bataryadır.

    solve_electric_pump_cycle(...)      → ElectricPumpSolution (CycleSolution)
    size_battery(...)                   → batarya kütlesi, sınırlayan koşul
    compare_with_gas_generator(...)     → aynı görevde iki çevrimin kütlesi
    crossover_map(...)                  → itki × süre haritası + geçiş eğrisi
    turbopump_mass_sp8107(...)          → turbopompa kütlesi (NASA SP-8107)

Bağıntılar (YU2020 = B. Yu, H.-D. Kwak, H. Kim, "Comparative Study on the
Performance of Small Satellites Launch Vehicle Employing ElecPump Cycle Upper
Stage Engine", J. Aerospace System Engineering 14(5), 107-121, 2020,
doi:10.20910/JASE.2020.14.5.107):

* Pompa mil gücü  P = ṁ·Δp/(ρ·η_p) — ``cycle_power_balance`` ile AYNI işlev.
* Motor giriş gücü P/η_m, evirici giriş gücü P/(η_m·η_i) (YU2020 s. 114).
* Batarya  m = κ·max(P/δ_P, P·t/δ_E) (YU2020 eş. 8-9, s. 113): güç sınırı ile
  enerji sınırının BÜYÜĞÜ.
* Motor, evirici ve pompa kütlesi = güç / güç yoğunluğu (YU2020 s. 114).

Sürücü verileri (verim, güç yoğunluğu, özgül enerji) GİRDİDİR; varsayılan
yoktur. Kaynaklı bir küme ``DRIVE_PARAMETER_SETS`` içinde adıyla durur ve
yalnız çağıran adını yazarsa kullanılır. Eksik girdide ilgili blok
``not_evaluated`` olur, sayı yayımlanmaz.

Birimler: güç W, basınç bar, debi kg/s, kütle kg, süre s, enerji J.
"""

import math
from dataclasses import dataclass, field, asdict
from typing import Callable, Dict, List, Optional, Sequence, Union

import numpy as np
from scipy.optimize import brentq

from hrma.analysis._input_guards import require_positive
from hrma.constants import G_0, LB_KG
from hrma.engines.cycle_power_balance import (
    CycleSolution, DENSITY_NBP_KG_M3, ETA_PUMP_DEFAULT,
    INJECTOR_DP_FRAC_LIQUID_DEFAULT, _eta_gate, _flow_split, _norm_fuel,
    _norm_ox, _pump_dict, _pump_feasibility_gate, _w,
    pump_shaft_power_w,
    solve_cycle)

__all__ = ['solve_electric_pump_cycle', 'size_battery', 'ElectricPumpSolution',
           'DriveParameters', 'DRIVE_PARAMETER_SETS',
           'compare_with_gas_generator', 'crossover_map',
           'turbopump_mass_sp8107', 'SP8107_TABLE_I']

ELECTRIC_PUMP_CYCLE = 'electric_pump'
SECONDS_PER_HOUR = 3600.0

YU2020 = ('B. Yu, H.-D. Kwak, H. Kim, J. Aerospace System Engineering 14(5), '
          '107-121 (2020), doi:10.20910/JASE.2020.14.5.107')


# ===========================================================================
# Sürücü verileri
# ===========================================================================
@dataclass(frozen=True)
class DriveParameters:
    """Motor, evirici ve batarya verileri. ``None`` = verilmedi."""
    motor_efficiency: Optional[float] = None
    inverter_efficiency: Optional[float] = None
    motor_power_density_kw_kg: Optional[float] = None
    inverter_power_density_kw_kg: Optional[float] = None
    pump_power_density_kw_kg: Optional[float] = None
    battery_specific_energy_wh_kg: Optional[float] = None
    battery_specific_power_kw_kg: Optional[float] = None
    battery_pack_mass_factor: Optional[float] = None
    source: Optional[str] = None


#: Kaynaklı veri kümeleri. Varsayılan DEĞİLDİR: çağıran adını yazar.
DRIVE_PARAMETER_SETS: Dict[str, DriveParameters] = {
    # Verimler Tablo 3 (s. 110); yoğunluklar ve κ Tablo 5 (s. 116).
    'yu_2020': DriveParameters(
        motor_efficiency=0.98, inverter_efficiency=0.95,
        motor_power_density_kw_kg=5.3, inverter_power_density_kw_kg=60.0,
        pump_power_density_kw_kg=20.0,
        battery_specific_energy_wh_kg=198.0,
        battery_specific_power_kw_kg=6.95,
        battery_pack_mass_factor=1.10,
        source=YU2020 + ', Table 3 (efficiencies) and Table 5 (power and '
                        'energy densities, pack factor)'),
}

_EFFICIENCY_FIELDS = ('motor_efficiency', 'inverter_efficiency')
_BATTERY_FIELDS = ('battery_specific_energy_wh_kg',
                   'battery_specific_power_kw_kg', 'battery_pack_mass_factor')
_HARDWARE_FIELDS = ('motor_power_density_kw_kg',
                    'inverter_power_density_kw_kg',
                    'pump_power_density_kw_kg')


def _resolve_drive(drive) -> DriveParameters:
    """Ad, sözlük ya da nesne → doğrulanmış ``DriveParameters``."""
    if drive is None:
        return DriveParameters()
    if isinstance(drive, str):
        if drive not in DRIVE_PARAMETER_SETS:
            raise ValueError(f'unknown drive parameter set {drive!r}; known: '
                             f'{", ".join(sorted(DRIVE_PARAMETER_SETS))}')
        return DRIVE_PARAMETER_SETS[drive]
    if isinstance(drive, dict):
        unknown = set(drive) - set(DriveParameters.__dataclass_fields__)
        if unknown:
            raise ValueError(f'unknown drive parameter(s): {sorted(unknown)}')
        drive = DriveParameters(**drive)
    if not isinstance(drive, DriveParameters):
        raise ValueError('drive must be a parameter set name, a dict or '
                         'DriveParameters')
    for name in _EFFICIENCY_FIELDS:
        v = getattr(drive, name)
        if v is not None:
            _eta_gate(name, v)
    for name in _BATTERY_FIELDS + _HARDWARE_FIELDS:
        v = getattr(drive, name)
        if v is not None:
            require_positive(v, name)
    if (drive.battery_pack_mass_factor is not None
            and drive.battery_pack_mass_factor < 1.0):
        raise ValueError('battery_pack_mass_factor is pack mass / cell mass '
                         'and cannot be below 1')
    return drive


def _missing(drive: DriveParameters, names: Sequence[str]) -> List[str]:
    return [n for n in names if getattr(drive, n) is None]


def _warn(code: str, severity: str, fallback: str, **params) -> Dict:
    """Bağlantı sözleşmesi biçimi: ``{code, severity, params, fallback}``."""
    return {'code': code, 'params': params, 'severity': severity,
            'fallback': fallback}


# ===========================================================================
# Batarya
# ===========================================================================
def _segments(fractions: Optional[Sequence[float]]) -> List[float]:
    if fractions is None:
        return [1.0]
    out = [require_positive(f, 'battery_segment_fractions') for f in fractions]
    if not out or abs(math.fsum(out) - 1.0) > 1e-9:
        raise ValueError('battery_segment_fractions must be positive and sum '
                         f'to 1, got {list(fractions)!r}')
    return out


def size_battery(power_w: float, duration_s: float,
                 drive: Union[str, Dict, DriveParameters],
                 segment_fractions: Optional[Sequence[float]] = None,
                 jettison: bool = False) -> Dict:
    """Batarya kütlesi; güç sınırı ile enerji sınırının büyüğü.

    ``power_w`` batarya çıkış (DC bara) gücüdür. ``segment_fractions``:
    bataryanın sırayla devreye giren parçaları (yanma süresi payı). Her parça
    çalıştığı sürece bütün gücü tek başına verir; bu yüzden güç sınırı HER
    parçaya uygulanır. ``jettison``: biten parça atılır (sonuncusu kalır) —
    Electron ikinci kademesinin düzeni (Rocket Lab, Electron Payload User's
    Guide v7.0, s. 13).
    """
    drive = _resolve_drive(drive)
    p = require_positive(power_w, 'power_w')
    t = require_positive(duration_s, 'duration_s')
    fr = _segments(segment_fractions)
    if not isinstance(jettison, (bool, np.bool_)):
        raise ValueError(f'jettison must be True or False, got {jettison!r}')
    miss = _missing(drive, _BATTERY_FIELDS)
    if miss:
        return {'status': 'not_evaluated', 'mass_kg': None,
                'missing_inputs': miss,
                'basis': ('battery mass needs ' + ', '.join(miss)
                          + '; no default is assumed')}
    e_kg = drive.battery_specific_energy_wh_kg * SECONDS_PER_HOUR   # J/kg
    p_kg = drive.battery_specific_power_kw_kg * 1000.0              # W/kg
    k = drive.battery_pack_mass_factor
    m_power = k * p / p_kg
    parts = []
    for f in fr:
        m_energy = k * p * (f * t) / e_kg
        parts.append({
            'duration_s': f * t, 'power_limited_mass_kg': m_power,
            'energy_limited_mass_kg': m_energy,
            'mass_kg': max(m_power, m_energy),
            'limited_by': 'energy' if m_energy > m_power else 'power'})
    total = math.fsum(s['mass_kg'] for s in parts)
    dropped = (math.fsum(s['mass_kg'] for s in parts[:-1])
               if jettison else 0.0)
    limits = {s['limited_by'] for s in parts}
    return {
        'status': 'ok', 'mass_kg': total,
        'power_limited_mass_kg': m_power * len(parts),
        'energy_limited_mass_kg': math.fsum(
            s['energy_limited_mass_kg'] for s in parts),
        'limited_by': limits.pop() if len(limits) == 1 else 'mixed',
        'transition_duration_s': e_kg / p_kg,
        'power_w': p, 'duration_s': t, 'energy_delivered_j': p * t,
        'energy_capacity_j': total / k * e_kg,
        'mean_discharge_rate_per_hour': (
            p / (parts[0]['mass_kg'] / k * e_kg) * SECONDS_PER_HOUR),
        'segments': parts, 'jettison': bool(jettison),
        'jettisoned_mass_kg': dropped, 'mass_at_burnout_kg': total - dropped,
        'basis': ('pack mass = pack factor * max(P/specific power, '
                  'P*t/specific energy), eq. 8-9 of Yu et al. 2020; applied '
                  'to each segment because the active segment carries the '
                  'full power'),
        'source': drive.source}


# ===========================================================================
# Çevrim çözümü
# ===========================================================================
@dataclass
class ElectricPumpSolution(CycleSolution):
    """``CycleSolution`` + elektrik sürücü ve batarya blokları."""
    electric_drive: Dict = field(default_factory=dict)
    battery: Dict = field(default_factory=dict)
    feed_system_mass: Dict = field(default_factory=dict)


RESIDUAL_BASIS = (
    'closure of the electric chain on the published leaves: battery terminal '
    'power * inverter efficiency * motor efficiency against the pump shaft '
    'power. The electric power is defined from the pump power, so this is an '
    'arithmetic closure, not an independent check of the pump power.')


def solve_electric_pump_cycle(
        pc_bar: float, mdot_total: float, mr: float, fuel: str,
        oxidizer: str = 'lox', *,
        burn_time_s: Optional[float] = None,
        drive: Union[None, str, Dict, DriveParameters] = None,
        battery_segment_fractions: Optional[Sequence[float]] = None,
        battery_jettison: bool = False,
        rho_ox: Optional[float] = None, rho_fuel: Optional[float] = None,
        pump_inlet_ox_bar: float = 3.0, pump_inlet_fuel_bar: float = 3.0,
        line_dp_ox_bar: float = 2.0, line_dp_fuel_bar: float = 2.0,
        regen_dp_bar: float = 0.0,
        injector_dp_frac: float = INJECTOR_DP_FRAC_LIQUID_DEFAULT,
        eta_pump_ox: float = ETA_PUMP_DEFAULT,
        eta_pump_fuel: float = ETA_PUMP_DEFAULT,
        isp_main_s: Optional[float] = None) -> ElectricPumpSolution:
    """Elektrikli pompa çevriminin güç dengesi ve batarya boyutu.

    Pompa zinciri girdileri ``solve_cycle`` ile aynı ad ve anlamdadır; pompa
    basma basınçları gaz jeneratörü dalıyla aynı bağıntıdan gelir. ``drive``
    verimleri eksikse güç dengesi KAPANMAZ (``converged=False``); batarya
    verisi ya da ``burn_time_s`` eksikse yalnız batarya bloğu
    ``not_evaluated`` olur.
    """
    fuel, oxidizer = _norm_fuel(fuel), _norm_ox(oxidizer)
    pc_bar = require_positive(pc_bar, 'pc_bar')
    mdot_total = require_positive(mdot_total, 'mdot_total')
    mr = require_positive(mr, 'mr')
    if burn_time_s is not None:
        burn_time_s = require_positive(burn_time_s, 'burn_time_s')
    eta_pump_ox = _eta_gate('eta_pump_ox', eta_pump_ox)
    eta_pump_fuel = _eta_gate('eta_pump_fuel', eta_pump_fuel)
    drive = _resolve_drive(drive)

    sol = ElectricPumpSolution(cycle_type=ELECTRIC_PUMP_CYCLE)
    sol.power_residual_basis = RESIDUAL_BASIS
    if rho_ox is None:
        rho_ox = DENSITY_NBP_KG_M3[oxidizer]
        sol.assumptions.append(_w('warn.cycle.ox_density_nbp', 'info',
                                  rho=rho_ox))
    if rho_fuel is None:
        rho_fuel = DENSITY_NBP_KG_M3[fuel]
        sol.assumptions.append(_w('warn.cycle.fuel_density_nbp', 'info',
                                  rho=rho_fuel))
    sol.assumptions.append(_w('warn.cycle.liquid_injector_dp', 'info',
                              frac=injector_dp_frac))

    m_ox, m_fuel = _flow_split(mdot_total, mr)
    p_inj = pc_bar + injector_dp_frac * pc_bar
    disch = {'oxidizer': p_inj + line_dp_ox_bar,
             'fuel': p_inj + line_dp_fuel_bar + regen_dp_bar}
    side_in = {
        'oxidizer': (m_ox, pump_inlet_ox_bar, rho_ox, eta_pump_ox),
        'fuel': (m_fuel, pump_inlet_fuel_bar, rho_fuel, eta_pump_fuel)}

    sol.pump_discharge_ox_bar = disch['oxidizer']
    sol.pump_discharge_fuel_bar = disch['fuel']
    pumps = {}
    for side, (mdot, p_in, rho, eta) in side_in.items():
        power = pump_shaft_power_w(oxidizer if side == 'oxidizer' else fuel,
                                   mdot, p_in, disch[side], rho, eta)
        pumps[side] = _pump_dict(side, mdot, p_in, disch[side], power, eta)
    sol.pump_power_ox_W = pumps['oxidizer']['power_W']
    sol.pump_power_fuel_W = pumps['fuel']['power_W']
    sol.pump_power_total_W = sol.pump_power_ox_W + sol.pump_power_fuel_W

    sol.main_chamber = {
        'mdot_kg_s': mdot_total, 'mr': mr,
        'inlet_streams': [
            {'label': 'liquid oxidizer', 'mdot_kg_s': m_ox,
             'pressure_bar': p_inj, 'phase': 'liquid'},
            {'label': 'liquid fuel', 'mdot_kg_s': m_fuel,
             'pressure_bar': p_inj, 'phase': 'liquid'}]}
    # Türbin gazı yok: bütün itici ana odadan geçer.
    sol.isp_mode = 'no_cycle_loss'
    sol.isp_loss_s = 0.0
    sol.isp_engine_s = isp_main_s

    miss = _missing(drive, _EFFICIENCY_FIELDS)
    if miss:
        reason = ('the electric power drawn from the battery needs '
                  + ' and '.join(miss) + '; no default is assumed')
        sol.shafts = [
            {'name': side, 'pumps': [pumps[side]], 'turbine': None,
             'motor': None, 'pump_power_W': pumps[side]['power_W'],
             'turbine_power_W': None, 'power_residual_rel': None,
             'power_residual_basis': RESIDUAL_BASIS}
            for side in ('oxidizer', 'fuel')]
        sol.electric_drive = {'status': 'not_evaluated',
                              'missing_inputs': miss, 'basis': reason}
        sol.battery = {'status': 'not_evaluated', 'mass_kg': None,
                       'missing_inputs': miss, 'basis': reason}
        sol.feed_system_mass = {'status': 'not_evaluated', 'total_kg': None,
                                'missing_inputs': miss, 'basis': reason}
        sol.not_modelled.append('power_balance')
        sol.warnings.append(_warn(
            'warn.cycle.electric_drive_inputs_missing', 'critical',
            'Motor and inverter efficiency are required for the electric '
            'pump cycle.', missing=miss))
        return sol

    eta_m, eta_i = drive.motor_efficiency, drive.inverter_efficiency
    resid = []
    for side in ('oxidizer', 'fuel'):
        p_shaft = pumps[side]['power_W']
        motor_in = p_shaft / eta_m
        inverter_in = motor_in / eta_i
        delivered = inverter_in * eta_i * eta_m
        r = abs(delivered - p_shaft) / max(p_shaft, 1e-9)
        resid.append(r)
        sol.shafts.append({
            'name': side, 'pumps': [pumps[side]], 'turbine': None,
            'motor': {'shaft_power_W': delivered, 'input_power_W': motor_in,
                      'efficiency': eta_m,
                      'inverter_input_power_W': inverter_in,
                      'inverter_efficiency': eta_i,
                      'heat_loss_W': inverter_in - p_shaft},
            'pump_power_W': p_shaft, 'turbine_power_W': None,
            'power_residual_rel': r, 'power_residual_basis': RESIDUAL_BASIS})
    sol.power_residual_rel = max(resid)
    p_bus = math.fsum(s['motor']['inverter_input_power_W']
                      for s in sol.shafts)
    sol.electric_drive = {
        'status': 'ok', 'battery_power_W': p_bus,
        'overall_efficiency': eta_m * eta_i,
        'heat_loss_W': p_bus - sol.pump_power_total_W,
        'source': drive.source,
        'basis': 'battery power = pump shaft power / (motor * inverter '
                 'efficiency), one motor and one inverter per pump'}
    sol.not_modelled += ['battery_and_motor_cooling', 'battery_voltage_sag']

    # --- batarya ve besleme sistemi kütlesi --------------------------------
    if burn_time_s is None:
        sol.battery = {'status': 'not_evaluated', 'mass_kg': None,
                       'missing_inputs': ['burn_time_s'],
                       'basis': 'battery energy needs the burn time'}
    elif not p_bus > 0.0:
        sol.battery = {'status': 'rejected', 'mass_kg': None,
                       'basis': 'the pumps draw no positive power'}
    else:
        sol.battery = size_battery(p_bus, burn_time_s, drive,
                                   battery_segment_fractions,
                                   battery_jettison)
    sol.feed_system_mass = _feed_mass(sol, drive)
    sol.converged = True
    return _pump_feasibility_gate(sol)


def _hardware_mass(p_pump_w: float, p_motor_out_w: float, p_inv_w: float,
                   drive: DriveParameters) -> Dict:
    """Pompa, motor ve evirici kütlesi (YU2020 s. 114).

    Motor gücü YU2020'de P_mot = P_pompa/η_mot, evirici P_inv = P_mot/η_inv
    olarak tanımlıdır; kütle bu güçlerden gelir.
    """
    p_mot = p_motor_out_w / drive.motor_efficiency
    return {'pumps_kg': p_pump_w / (drive.pump_power_density_kw_kg * 1e3),
            'motors_kg': p_mot / (drive.motor_power_density_kw_kg * 1e3),
            'inverters_kg': p_inv_w / (drive.inverter_power_density_kw_kg
                                       * 1e3)}


def _feed_mass(sol: ElectricPumpSolution, drive: DriveParameters) -> Dict:
    miss = _missing(drive, _HARDWARE_FIELDS)
    if sol.battery.get('status') != 'ok':
        miss = miss + (sol.battery.get('missing_inputs') or ['battery'])
    if miss:
        return {'status': 'not_evaluated', 'total_kg': None,
                'missing_inputs': miss,
                'basis': 'feed system mass needs ' + ', '.join(miss)}
    parts = _hardware_mass(sol.pump_power_total_W, sol.pump_power_total_W,
                           sol.electric_drive['battery_power_W'], drive)
    parts['battery_kg'] = sol.battery['mass_kg']
    return dict(parts, status='ok', total_kg=math.fsum(parts.values()),
                source=drive.source,
                basis='component mass = power / power density')


# ===========================================================================
# Gaz jeneratörlü turbopompanın kütlesi — NASA SP-8107 Tablo I
# ===========================================================================
_HP_W = 745.69987158227022

#: NASA SP-8107 (1974) Tablo I, s. 3 (sayfa görüntüsünden okundu): turbopompa
#: ağırlığı [lbm], özgül güç [hp/lbm]. Yalnız iki itici gazlı jeneratörle
#: (açık çevrim) sürülenler: A-7 (H2O2), RL10 (genleştirici) ve SSME
#: (kademeli) bu kıyasın sınıfı değildir ve alınmadı.
SP8107_TABLE_I = (
    ('MB-3', 562.0, 5.40), ('LR87-AJ-3', 720.0, 5.11),
    ('LR91-AJ-3', 204.0, 7.25), ('H-1', 520.0, 7.98),
    ('MA-5 sustainer', 229.0, 7.27), ('MA-5 booster', 875.0, 3.59),
    ('F-1', 3150.0, 16.6), ('YLR81-BA-11', 60.5, 5.81),
    ('YLR87-AJ-7', 484.0, 10.70), ('YLR91-AJ-7', 256.0, 8.30),
    ('J-2 oxidizer', 305.0, 7.73), ('J-2 fuel', 369.0, 21.60))


def _fit_sp8107():
    power = np.array([w * s for _, w, s in SP8107_TABLE_I]) * _HP_W
    mass = np.array([w for _, w, _ in SP8107_TABLE_I]) * LB_KG
    b, a = np.polyfit(np.log(power), np.log(mass), 1)
    resid = np.log(mass) - (a + b * np.log(power))
    rms = float(np.sqrt(np.sum(resid ** 2) / (len(mass) - 2)))
    return float(a), float(b), rms, float(power.min()), float(power.max())


_SP8107_A, _SP8107_B, SP8107_FIT_RMS_LOG, SP8107_POWER_MIN_W, \
    SP8107_POWER_MAX_W = _fit_sp8107()


def turbopump_mass_sp8107(power_w: float) -> Dict:
    """Turbopompa kütlesi m = a·P^b; SP-8107 Tablo I'e log-log en küçük kare.

    Gaz jeneratörünün kendi kütlesi İÇİNDE DEĞİLDİR (tabloda yok). Veri
    aralığının dışı ``extrapolated`` ile işaretlenir.
    """
    p = require_positive(power_w, 'power_w')
    m = math.exp(_SP8107_A + _SP8107_B * math.log(p))
    s = math.exp(SP8107_FIT_RMS_LOG)
    return {'mass_kg': m, 'low_kg': m / s, 'high_kg': m * s,
            'extrapolated': not (SP8107_POWER_MIN_W <= p
                                 <= SP8107_POWER_MAX_W),
            'exponent': _SP8107_B, 'fit_points': len(SP8107_TABLE_I),
            'source': 'log-log least squares fit to the gas generator '
                      'driven turbopumps of NASA SP-8107 (1974) Table I, '
                      'p. 3; low/high is one standard error of the fit'}


# ===========================================================================
# Aynı görevde iki çevrimin kıyası
# ===========================================================================
def _specific_solution(pc_bar, mr, fuel, oxidizer, isp_main_s, drive,
                       ambient_pressure_bar, chain, gg_kwargs) -> Dict:
    """Birim itki başına güç ve Isp (iki çevrim de itkiyle doğrusaldır)."""
    ve = isp_main_s * G_0
    ep = solve_electric_pump_cycle(pc_bar, 1.0, mr, fuel, oxidizer,
                                   drive=drive, isp_main_s=isp_main_s,
                                   **chain)
    gg = solve_cycle('gas_generator', pc_bar, 1.0, mr, fuel, oxidizer,
                     isp_main_s=isp_main_s,
                     ambient_pressure_bar=ambient_pressure_bar,
                     **chain, **gg_kwargs)
    if not ep.converged:
        return {'status': 'not_evaluated',
                'basis': ep.electric_drive.get('basis')
                or 'the electric pump cycle did not close'}
    if not gg.converged or gg.isp_engine_s is None:
        return {'status': 'not_evaluated',
                'basis': 'the gas generator cycle did not close'}
    ve_gg = gg.isp_engine_s * G_0
    return {'status': 'ok', 've_ep': ve, 've_gg': ve_gg,
            'pump_ep': ep.pump_power_total_W / ve,          # W/N
            'bus_ep': ep.electric_drive['battery_power_W'] / ve,
            'pump_gg': gg.pump_power_total_W / ve_gg,
            'bleed_fraction': gg.turbine_mdot_total_kg_s,
            'isp_gg': gg.isp_engine_s, 'gg_solution': gg}


def _useful_mass_jettison(m0, mdot, ve, dv, fractions, segment_mass,
                          jettison):
    """ΔV'yi veren yanma süresi ve sonundaki kütle (parçalar atılırken).

    ``segment_mass(t_b)`` → parça kütleleri. Dönüş: (t_b, son kütle).
    """
    def run(t_b):
        mass, total = m0, 0.0
        parts = segment_mass(t_b)
        for i, f in enumerate(fractions):
            end = mass - mdot * f * t_b
            if end <= 0.0:
                return math.inf, 0.0
            total += ve * math.log(mass / end)
            mass = end
            if jettison and i < len(fractions) - 1:
                mass -= parts[i]
                if mass <= 0.0:
                    return math.inf, 0.0
        return total, mass

    hi = m0 / mdot * (1.0 - math.exp(-dv / ve)) * (1.0 + 1e-9)
    # Parça atmak ΔV'yi yalnız artırır → atmasız süre üst sınırdır.
    t_b = brentq(lambda t: run(t)[0] - dv, hi * 1e-6, hi, xtol=1e-12 * hi,
                 rtol=8.9e-16) if jettison and len(fractions) > 1 \
        else m0 / mdot * (1.0 - math.exp(-dv / ve))
    return t_b, run(t_b)[1]


def _break_even(allowed_kg, p_bus, burn_time_s, drive) -> Dict:
    """Tek parça bataryada iki çevrimi eşitleyen kütle ve özgül enerji.

    Ölçüt ateşleme kütlesidir. İzin verilen kütle ≤ 0 ise ya da güç
    sınırının altındaysa hiçbir özgül enerji yetmez; değer ``None`` kalır.
    """
    k = drive.battery_pack_mass_factor
    m_power = k * p_bus / (drive.battery_specific_power_kw_kg * 1e3)
    ok = allowed_kg > 0.0 and allowed_kg >= m_power
    return {'battery_mass_kg': allowed_kg,
            'specific_energy_wh_kg': (
                k * p_bus * burn_time_s / allowed_kg / SECONDS_PER_HOUR
                if ok else None),
            'status': 'ok' if ok else 'rejected',
            'basis': ('battery specific energy at which both cycles have the '
                      'same ignition mass' if ok else
                      'the power limited battery alone is heavier than the '
                      'mass the gas generator cycle leaves for it, so no '
                      'specific energy closes the gap')}


def _compare_point(thrust_n, burn_time_s, spec, drive, tp_mass_kg,
                   initial_twr, fractions, jettison) -> Dict:
    mdot_ep = thrust_n / spec['ve_ep']
    mdot_gg = thrust_n / spec['ve_gg']
    p_pump = spec['pump_ep'] * thrust_n
    p_bus = spec['bus_ep'] * thrust_n
    bat = size_battery(p_bus, burn_time_s, drive, fractions, jettison)
    hw = math.fsum(_hardware_mass(p_pump, p_pump, p_bus, drive).values())
    prop_ep, prop_gg = mdot_ep * burn_time_s, mdot_gg * burn_time_s
    out = {
        'thrust_n': thrust_n, 'burn_time_s': burn_time_s,
        'electric': {'propellant_kg': prop_ep, 'battery_kg': bat['mass_kg'],
                     'pump_motor_inverter_kg': hw,
                     'feed_system_kg': bat['mass_kg'] + hw,
                     'battery_limited_by': bat['limited_by'],
                     'pump_power_w': p_pump, 'battery_power_w': p_bus},
        'gas_generator': {'propellant_kg': prop_gg,
                          'turbopump_kg': tp_mass_kg,
                          'extra_propellant_kg': prop_gg - prop_ep,
                          'pump_power_w': spec['pump_gg'] * thrust_n},
        # Aynı toplam darbe (F·t): ateşlemedeki itici + besleme kütlesi.
        'ignition_mass_saving_kg': (prop_gg + tp_mass_kg)
        - (prop_ep + bat['mass_kg'] + hw)}
    out['break_even'] = _break_even(prop_gg - prop_ep + tp_mass_kg - hw,
                                    p_bus, burn_time_s, drive)
    if initial_twr is None:
        out['useful_mass_gain_kg'] = None
        out['useful_mass_status'] = 'not_evaluated'
        return out
    m0 = thrust_n / (initial_twr * G_0)
    if prop_ep >= m0:
        out['useful_mass_gain_kg'] = None
        out['useful_mass_status'] = 'rejected'
        return out
    dv = spec['ve_ep'] * math.log(m0 / (m0 - prop_ep))
    seg = _segments(fractions)

    def segment_mass(t_b):
        b = size_battery(p_bus, t_b, drive, seg, jettison)
        return [s['mass_kg'] for s in b['segments']]

    t_b, m_end = _useful_mass_jettison(m0, mdot_ep, spec['ve_ep'], dv, seg,
                                       segment_mass, jettison)
    b_end = size_battery(p_bus, t_b, drive, seg, jettison)
    useful_ep = m_end - hw - b_end['mass_at_burnout_kg']
    useful_gg = m0 * math.exp(-dv / spec['ve_gg']) - tp_mass_kg
    out.update(initial_mass_kg=m0, delta_v_m_s=dv,
               useful_mass_status='ok',
               useful_mass_gain_kg=useful_ep - useful_gg)
    out['electric'].update(useful_mass_kg=useful_ep,
                           burn_time_at_delta_v_s=t_b)
    out['gas_generator']['useful_mass_kg'] = useful_gg
    return out


def _comparison_setup(pc_bar, mr, fuel, oxidizer, isp_main_s, drive,
                      turbopump_mass, ambient_pressure_bar, chain, gg_kwargs):
    drive = _resolve_drive(drive)
    miss = _missing(drive, _EFFICIENCY_FIELDS + _BATTERY_FIELDS
                    + _HARDWARE_FIELDS)
    if turbopump_mass is None:
        miss.append('turbopump_mass')
    if isp_main_s is None:
        miss.append('isp_main_s')
    if miss:
        return drive, None, {'status': 'not_evaluated',
                             'missing_inputs': miss,
                             'basis': 'the comparison needs '
                                      + ', '.join(miss)}
    if turbopump_mass == 'sp8107':
        def tp(p):
            return turbopump_mass_sp8107(p)
    elif callable(turbopump_mass):
        def tp(p):
            return {'mass_kg': require_positive(turbopump_mass(p),
                                                'turbopump_mass'),
                    'extrapolated': False, 'source': 'caller function'}
    else:
        raise ValueError("turbopump_mass must be 'sp8107' or a function of "
                         'the pump shaft power in W')
    spec = _specific_solution(pc_bar, mr, fuel, oxidizer,
                              require_positive(isp_main_s, 'isp_main_s'), drive,
                              ambient_pressure_bar, chain, gg_kwargs)
    if spec['status'] != 'ok':
        return drive, None, spec
    return drive, (spec, tp), None


COMPARISON_BASIS = (
    'Both cycles deliver the same thrust at the same chamber pressure and '
    'main chamber specific impulse. ignition_mass_saving_kg compares '
    'propellant plus feed system at equal total impulse. '
    'useful_mass_gain_kg starts both stages at the same mass and gives them '
    'the same velocity increment; it needs initial_twr. Positive means the '
    'electric pump cycle is better. The gas generator body, tanks and '
    'pressurization are not in the comparison.')


def compare_with_gas_generator(
        thrust_n: float, burn_time_s: float, pc_bar: float, mr: float,
        fuel: str, oxidizer: str = 'lox', *,
        isp_main_s: Optional[float] = None, drive=None,
        turbopump_mass: Union[None, str, Callable] = None,
        initial_twr: Optional[float] = None,
        battery_segment_fractions: Optional[Sequence[float]] = None,
        battery_jettison: bool = False,
        ambient_pressure_bar: float = 1.01325,
        gg_kwargs: Optional[Dict] = None, **chain) -> Dict:
    """Aynı itki ve yanma süresinde elektrikli pompa ⟷ gaz jeneratörü.

    ``chain``: iki çözücünün ortak pompa zinciri girdileri. ``gg_kwargs``:
    yalnız gaz jeneratörüne gidenler (``tit_K``, ``turbine_pr`` ...).
    """
    thrust_n = require_positive(thrust_n, 'thrust_n')
    burn_time_s = require_positive(burn_time_s, 'burn_time_s')
    if initial_twr is not None:
        initial_twr = require_positive(initial_twr, 'initial_twr')
    drive, ready, refusal = _comparison_setup(
        pc_bar, mr, fuel, oxidizer, isp_main_s, drive, turbopump_mass,
        ambient_pressure_bar, chain, gg_kwargs or {})
    if refusal:
        return refusal
    spec, tp = ready
    tp_row = tp(spec['pump_gg'] * thrust_n)
    out = _compare_point(thrust_n, burn_time_s, spec, drive,
                         tp_row['mass_kg'], initial_twr,
                         battery_segment_fractions, battery_jettison)
    out['gas_generator'].update(
        isp_engine_s=spec['isp_gg'], bleed_fraction=spec['bleed_fraction'],
        turbopump_mass_extrapolated=tp_row['extrapolated'])
    key = ('useful_mass_gain_kg' if out['useful_mass_status'] == 'ok'
           else 'ignition_mass_saving_kg')
    out.update(status='ok', basis=COMPARISON_BASIS, criterion=key,
               preferred=('electric_pump' if out[key] > 0.0
                          else 'gas_generator'),
               source=[drive.source, tp_row['source']])
    return out


def crossover_map(thrusts_n: Sequence[float], burn_times_s: Sequence[float],
                  pc_bar: float, mr: float, fuel: str, oxidizer: str = 'lox',
                  *, isp_main_s: Optional[float] = None, drive=None,
                  turbopump_mass: Union[None, str, Callable] = None,
                  initial_twr: Optional[float] = None,
                  battery_segment_fractions: Optional[Sequence[float]] = None,
                  battery_jettison: bool = False,
                  ambient_pressure_bar: float = 1.01325,
                  gg_kwargs: Optional[Dict] = None, **chain) -> Dict:
    """İtki × yanma süresi haritası ve iki çevrimin eşitlendiği süreler.

    Ölçüt ``initial_twr`` verilirse faydalı kütle farkı, verilmezse
    ateşleme kütlesi farkıdır. ``difference_kg[i][j]``: i itki, j süre;
    artı = elektrikli pompa iyi. ``crossover_burn_times_s[i]``: o itkide
    farkın işaret değiştirdiği bütün süreler (boş liste = aralıkta yok).
    """
    f_axis = [require_positive(f, 'thrusts_n') for f in thrusts_n]
    t_axis = [require_positive(t, 'burn_times_s') for t in burn_times_s]
    if len(t_axis) < 2 or any(b <= a for a, b in zip(t_axis, t_axis[1:])):
        raise ValueError('burn_times_s must hold at least two increasing '
                         'values')
    if initial_twr is not None:
        initial_twr = require_positive(initial_twr, 'initial_twr')
    drive, ready, refusal = _comparison_setup(
        pc_bar, mr, fuel, oxidizer, isp_main_s, drive, turbopump_mass,
        ambient_pressure_bar, chain, gg_kwargs or {})
    if refusal:
        return refusal
    spec, tp = ready
    key = ('useful_mass_gain_kg' if initial_twr is not None
           else 'ignition_mass_saving_kg')
    diff, cross, rejected, extrap = [], [], 0, []
    for f in f_axis:
        row_tp = tp(spec['pump_gg'] * f)
        extrap.append(row_tp['extrapolated'])

        def value(t, _f=f, _m=row_tp['mass_kg']):
            return _compare_point(_f, t, spec, drive, _m, initial_twr,
                                  battery_segment_fractions,
                                  battery_jettison)[key]
        row = [value(t) for t in t_axis]
        rejected += sum(v is None for v in row)
        roots = []
        for ta, tb, va, vb in zip(t_axis, t_axis[1:], row, row[1:]):
            if va is None or vb is None:
                continue
            if va == 0.0:
                roots.append(ta)
            elif va * vb < 0.0:
                roots.append(float(brentq(value, ta, tb, xtol=1e-10,
                                          rtol=1e-14)))
        diff.append(row)
        cross.append(roots)
    tr = size_battery(1.0, 1.0, drive)['transition_duration_s']
    n_ok = sum(v is not None for r in diff for v in r)
    return {
        'status': 'ok', 'criterion': key, 'thrust_n': f_axis,
        'burn_time_s': t_axis, 'difference_kg': diff,
        'electric_better': [[None if v is None else v > 0.0 for v in r]
                            for r in diff],
        'electric_better_fraction': (
            sum(v is not None and v > 0.0 for r in diff for v in r) / n_ok
            if n_ok else None),
        'crossover_burn_times_s': cross,
        'battery_transition_s': tr, 'rejected_points': rejected,
        'turbopump_mass_extrapolated': extrap,
        'isp_main_s': isp_main_s, 'isp_gas_generator_s': spec['isp_gg'],
        'bleed_fraction': spec['bleed_fraction'],
        'specific_pump_power_w_per_n': spec['pump_ep'],
        'inputs': {'pc_bar': pc_bar, 'mr': mr, 'fuel': fuel,
                   'oxidizer': oxidizer, 'initial_twr': initial_twr,
                   'battery_segment_fractions': battery_segment_fractions,
                   'battery_jettison': battery_jettison,
                   'ambient_pressure_bar': ambient_pressure_bar,
                   'drive': asdict(drive), 'chain': dict(chain),
                   'gas_generator': dict(gg_kwargs or {})},
        'basis': COMPARISON_BASIS}
