"""Dışarı atmalı (dump) soğutma: ceket marşı, çıkış itkisi, debi muhasebesi.

Yöntem (NASA SP-125, Huzel & Huang 1967, s. 114): yakıtın bir bölümü ana
yakıt hattından ayrılır, cidardaki kanallardan enjektör yüzünden lüle
çıkışına doğru akar, ısınır ve etek ucundan dışarı genişletilir; ısı geçişi
rejeneratif soğutmayla aynıdır. Bu yüzden burada yeni bir ısı bağıntısı YOK:
``regen_cooling.RegenCooling`` aynı kanalda, ``coflow`` yönünde koşar.

Üç parça:

* ``solve_dump_jacket``: marş + enerji kapanışı + soğutucunun faz durumu.
  Marş kapanmazsa sayı değil adlı neden döner (fail-closed).
* ``dump_discharge``: çıkıştaki soğutucunun izentropik genişlemesi. Gerçek
  akışkanda (metan, hidrojen; CoolProp) kütle akısı ``G = rho*sqrt(2(h0-h))``
  sabit entropide en büyük yapılır (boğulma). Lüle alan oranı girilmezse
  ağız SESLİDİR (DLR, Vulcain eteği: "dumped overboard ... through sonic
  outlets"); ıraksak lüle uydurulmaz. RP-1'de sıkıştırılamaz sıvı ağızı.
* ``dump_performance``: atılan debi toplam debiye ve Isp'ye girer
  (film muhasebesiyle aynı yol); kendi itkisi AYRI satırdır.

Soğutucu payı kullanıcı girdisidir; kaynaklı bir varsayılan yoktur.
Kullanıcıya görünen metinler İngilizcedir (kodlar arayüzde çevrilir).
"""

import math
from typing import Dict, List, Optional

from hrma.constants import G_0

__all__ = ['DUMP_NOT_EVALUATED_REASONS', 'dump_discharge',
           'dump_fuel_flow_kg_s', 'dump_performance', 'solve_dump_jacket']

PA_PER_BAR = 1.0e5

DUMP_JACKET_BASIS = (
    'the coolant is diverted from the main fuel line, flows through the '
    'channels from the injector end to the nozzle exit (one axial pass, NASA '
    'SP-125 p. 114) and is discharged overboard. The heat transfer is the '
    'regenerative one (same page), so the same 1D station march is solved in '
    'the same channels, co-flow, with the dumped flow only. The jacket is a '
    'parallel branch: its pressure drop is NOT in series with the injector')
DUMP_INLET_BASIS_LINE = (
    'fuel main line pressure ahead of the injector = chamber pressure + line '
    'losses + injector pressure drop (the jacket is a parallel branch)')
DUMP_DISCHARGE_BASIS = (
    'ideal (isentropic, real-fluid equilibrium) expansion of the coolant from '
    'its state at the end of the channels; the outlet area is the one that '
    'passes the dumped flow. Without an entered area ratio the outlet is '
    'sonic (no divergent part). Outlet losses are not modelled')
DUMP_DISCHARGE_LIQUID_BASIS = (
    'ideal incompressible liquid outlet (Bernoulli) at the coolant exit '
    'density; flashing is not modelled')
DUMP_PERFORMANCE_BASIS = (
    'at constant design thrust the core flow is unchanged and the dumped '
    'coolant is ADDED to it: total = core + film + dump and Isp = thrust / '
    '(total mass flow * g0), the film-coolant route. The thrust of the '
    'dumped coolant is a separate line and is NOT in the headline thrust or '
    'Isp; isp_with_dump_thrust_* is the engine Isp when it is counted')

#: Çözülmeyen dump ceketinin adlı nedenleri (kod -> İngilizce metin).
DUMP_NOT_EVALUATED_REASONS = {
    'dump_coolant_percent_not_supplied': (
        'the dumped share of the fuel (dump_coolant_percent) was not '
        'entered. It is a design choice with no sourced default, so the '
        'jacket, the wall temperature and the performance cost are not '
        'evaluated'),
    'coolant_without_station_march': (
        'the 1D station march covers RP-1, methane and hydrogen only; this '
        'fuel has no coolant model, so no wall temperature is published'),
    'channels_not_sized': (
        'the cooling channels could not be sized in this throat, so the '
        'jacket is not solved'),
    'jacket_inlet_pressure_unknown': (
        'the fuel line pressure ahead of the injector could not be built, so '
        'the jacket has no inlet pressure'),
    'coolant_circuit_not_solved': (
        'the coolant circuit has no valid solution at this flow'),
    'coolant_outside_property_range': (
        'the coolant leaves the range of its property data, so the wall and '
        'coolant temperatures are not predictions'),
    'march_input_rejected': (
        'the station march rejected the geometry or an input'),
}


def dump_fuel_flow_kg_s(core_fuel_kg_s: float, dump_percent: float,
                        film_percent: float = 0.0) -> float:
    """Dışarı atılan yakıt debisi [kg/s].

    Yüzde, filmle aynı tanımdadır: TOPLAM yakıt debisinin payı
    (toplam = çekirdek + film + dump).
    """
    d = float(dump_percent) / 100.0
    f = float(film_percent) / 100.0
    if d <= 0.0:
        return 0.0
    if d + f >= 1.0:
        raise ValueError('dump and film shares leave no fuel for the core')
    return d / (1.0 - f - d) * float(core_fuel_kg_s)


def _phase(temperature_k, pressure_pa, t_crit, p_crit, t_sat):
    """Soğutucunun durum adı (hâl denkleminin kritik noktasına göre)."""
    if pressure_pa > p_crit:
        return ('supercritical' if temperature_k > t_crit
                else 'compressed_liquid')
    if temperature_k > t_crit:
        return 'gas'
    if t_sat is None:
        return 'subcritical'
    return 'liquid' if temperature_k < t_sat else 'vapour'


def _not_solved(code, **extra) -> Dict:
    return dict({'status': 'not_evaluated', 'reason_code': code,
                 'basis': DUMP_NOT_EVALUATED_REASONS[code]}, **extra)


def _energy_closure(march: Dict, coolant: str, mdot: float) -> Dict:
    """Cidardan geçen ısı ⟷ soğutucunun entalpi artışı (bağımsız okuma).

    CoolProp soğutucusunda entalpi, marşın toplamından değil çıkıştaki
    (T, P) durumundan yeniden okunur. RP-1'de tablo c_p'si marşın kendi
    adımlarında toplanır.
    """
    s = march['summary']
    heat = float(s['total_heat_W'])
    if coolant in ('methane', 'hydrogen'):
        from CoolProp.CoolProp import PropsSI
        from hrma.analysis.regen_cooling import SUPERCRITICAL_COOLANT_FLUIDS
        fluid = SUPERCRITICAL_COOLANT_FLUIDS[coolant]
        rise = (PropsSI('Hmass', 'T', s['coolant_exit_temp_K'], 'P',
                        s['coolant_exit_pressure_bar'] * PA_PER_BAR, fluid)
                - PropsSI('Hmass', 'T', s['coolant_inlet_temp_K'], 'P',
                          march['P_coolant_bar'][0] * PA_PER_BAR, fluid))
        method = 'real-fluid enthalpy re-read at the exit (T, P)'
    else:
        from hrma.analysis.regen_cooling import rp1_properties
        t = march['T_coolant_K']            # coflow: x artan = akış yönü
        rise = sum(rp1_properties(a)['cp'] * (b - a)
                   for a, b in zip(t[:-1], t[1:]))
        method = 'c_p table summed over the march stations'
    gained = float(mdot) * float(rise)
    return {'wall_heat_w': heat, 'coolant_enthalpy_gain_w': gained,
            'relative_error': abs(gained - heat) / max(abs(heat), 1e-30),
            'basis': method}


def _pseudocritical_entrance(march, fluid, p_crit) -> Dict:
    """Soğuk giriş bölgesi (T_b < 1,2·T_pc) ve dışındaki tepe cidar.

    Jackson bağıntısının özellik üssü orada ``n = 0,4 + 0,2(T_w/T_pc − 1)``
    ile büyür; T_w, T_pc'nin onlarca katıysa (hidrojen) üs ölçülmüş aralığın
    çok dışına çıkar ve cidar yerel bir tepe yapar. Hüküm tepeyle verilir;
    bölge ve dışındaki tepe ayrıca yazılır.
    """
    from hrma.analysis.regen_cooling import pseudocritical_temperature
    inside, outside, ratio = [], [], None
    for t_b, p, t_h, t_c in zip(march['T_coolant_K'], march['P_coolant_bar'],
                                march['T_wall_hot_K'],
                                march['T_wall_cold_K']):
        p_pa = p * PA_PER_BAR
        t_pc = (pseudocritical_temperature(fluid, p_pa) if p_pa > p_crit
                else None)
        if t_pc is not None and t_b < 1.2 * t_pc < t_c:
            inside.append(t_h)
            ratio = max(ratio or 0.0, t_c / t_pc)
        else:
            outside.append(t_h)
    return {
        'stations': len(inside),
        'peak_wall_temperature_k': max(inside) if inside else None,
        'peak_wall_temperature_outside_k': (max(outside) if outside
                                            else None),
        'wall_to_pseudocritical_ratio_max': ratio,
        'basis': (
            'stations where the coolant bulk is below 1.2 x its '
            'pseudo-critical temperature while the wall is above it. The '
            'property-ratio exponent of the Jackson correlation grows with '
            'wall / pseudo-critical temperature there and is extrapolated '
            'far outside its data at the listed ratio, so a local wall peak '
            'in this region is a model estimate, not a prediction. The '
            'verdict still uses the overall peak')}


def solve_dump_jacket(march_inputs: Dict,
                      max_channel_height_m: float) -> Dict:
    """Dump ceketini rejeneratif marşla, akış yönünde çözer.

    Args:
        march_inputs: ``RegenCooling`` anahtarları (SI), ``coolant_mdot``
            dışarı atılan debidir.
        max_channel_height_m: marş basıncı kanalda tüketirse derinliğin
            ikiye katlanarak büyütülebileceği üst sınır (rejeneratif
            boyutlandırmanın kuralı).

    Döner: ``status='ok'`` ve marşın sayıları, ya da ``not_evaluated`` +
    ``reason_code``.
    """
    from hrma.analysis.regen_cooling import (
        CIRCUIT_FAIL_PRESSURE_EXHAUSTED, FLOW_COFLOW, CoolantCircuitNotSolved,
        station_march_from_inputs)
    k = dict(march_inputs)
    n_grown = 0
    # Kullanıcının girdiği derinlik değiştirilmez (max = girilen değer).
    limit = min(float(max_channel_height_m),
                0.999 * 0.5 * float(k['throat_diameter']))
    while True:
        try:
            march = station_march_from_inputs(k, flow_direction=FLOW_COFLOW)
            break
        except CoolantCircuitNotSolved as exc:
            if (exc.code == CIRCUIT_FAIL_PRESSURE_EXHAUSTED
                    and k['channel_height'] < limit and n_grown < 8):
                k['channel_height'] = min(2.0 * k['channel_height'], limit)
                n_grown += 1
                continue
            return _not_solved('coolant_circuit_not_solved',
                               failure_code=exc.code, detail=str(exc)[:400])
        except ValueError as exc:
            return _not_solved('march_input_rejected', detail=str(exc)[:400])
    s = march['summary']
    coolant = s['coolant']
    band = s.get('property_table_band_K')
    if band is not None:
        # Sıvı tablosu: marşın kendi zarfı (tablo genişliği kadar üstü).
        edge = band[1] + (band[1] - band[0])
        hottest = max(max(march['T_coolant_K']), s['coolant_exit_temp_K'])
        if hottest > edge:
            return _not_solved('coolant_outside_property_range',
                               coolant_temperature_max_k=float(hottest),
                               property_range_max_k=float(edge))
    mdot = float(k['coolant_mdot'])
    t_ex = float(s['coolant_exit_temp_K'])
    p_ex = float(s['coolant_exit_pressure_bar']) * PA_PER_BAR
    if coolant in ('methane', 'hydrogen'):
        from CoolProp.CoolProp import PropsSI
        from hrma.analysis.regen_cooling import SUPERCRITICAL_COOLANT_FLUIDS
        fluid = SUPERCRITICAL_COOLANT_FLUIDS[coolant]
        t_c = float(s['coolant_critical_temperature_K'])
        p_c = float(s['coolant_critical_pressure_bar']) * PA_PER_BAR

        def phase(t, p):
            sat = (float(PropsSI('T', 'P', p, 'Q', 0.0, fluid))
                   if p < p_c else None)
            return _phase(t, p, t_c, p_c, sat)
        phases = [phase(t, p * PA_PER_BAR) for t, p in
                  zip(march['T_coolant_K'], march['P_coolant_bar'])]
        rho_ex = float(PropsSI('D', 'T', t_ex, 'P', p_ex, fluid))
        entrance = _pseudocritical_entrance(march, fluid, p_c)
        phase_note = ('state relative to the critical point of the '
                      'real-fluid equation of state')
    else:
        from hrma.analysis.regen_cooling import (RP1_CRITICAL_PRESSURE_PA,
                                                 rp1_properties)
        phases = [('liquid_above_critical_pressure'
                   if p * PA_PER_BAR > RP1_CRITICAL_PRESSURE_PA
                   else 'liquid_below_critical_pressure')
                  for p in march['P_coolant_bar']]
        rho_ex = float(rp1_properties(t_ex)['density'])
        phase_note = ('RP-1 property table (single-phase liquid); boiling '
                      'and pyrolysis are not modelled')
        entrance = None
    changes: List[Dict] = []
    for i, name in enumerate(phases):
        if not changes or changes[-1]['phase'] != name:
            changes.append({'phase': name, 'from_x_mm': march['x_mm'][i]})
    n_ch = int(k['n_channels'])
    area = float(k['channel_width']) * float(k['channel_height'])
    i_t = int(march['throat_index'])
    return {
        'status': 'ok', 'basis': DUMP_JACKET_BASIS, 'coolant': coolant,
        'coolant_flow_kg_s': mdot,
        'flow_direction': 'injector end to nozzle exit',
        'inlet_temperature_k': float(s['coolant_inlet_temp_K']),
        'inlet_pressure_bar': float(k['coolant_inlet_pressure']) / PA_PER_BAR,
        'exit_temperature_k': t_ex, 'exit_pressure_bar': p_ex / PA_PER_BAR,
        'exit_velocity_m_s': mdot / n_ch / (rho_ex * area),
        'temperature_rise_k': float(s['coolant_dT_K']),
        'pressure_drop_bar': float(s['total_pressure_drop_bar']),
        'inlet_phase': phases[0], 'exit_phase': phases[-1],
        'phase_history': changes, 'phase_basis': phase_note,
        'pseudocritical_entrance': entrance,
        'peak_wall_temperature_k': float(s['max_wall_hot_K']),
        'peak_wall_x_mm': float(s['max_wall_hot_x_mm']),
        'throat_wall_temperature_k': float(march['T_wall_hot_K'][i_t]),
        'peak_coolant_side_wall_temperature_k': float(s['max_wall_cold_K']),
        'peak_heat_flux_mw_m2': float(s['peak_heat_flux_MW_m2']),
        'total_heat_w': float(s['total_heat_W']),
        'material_allowable_k': float(s['material_allowable_temp_K']),
        'material_melting_k': float(s['material_melting_K']),
        'max_coolant_velocity_m_s': float(s['max_coolant_velocity_m_s']),
        'min_reynolds': float(s['min_reynolds']),
        'n_channels': n_ch,
        'channel_width_mm': float(k['channel_width']) * 1e3,
        'channel_height_mm': float(k['channel_height']) * 1e3,
        'channel_height_doublings': n_grown,
        'coking': bool(s['coking']), 'coking_risk': bool(s['coking_risk']),
        'coking_threshold_k': s['coking_threshold_K'],
        'coking_warning_threshold_k': s['coking_warning_threshold_K'],
        'energy_closure': _energy_closure(march, coolant, mdot),
        'march_warnings': list(s['warnings']),
        'stations': {
            'x_mm': march['x_mm'], 'wall_hot_k': march['T_wall_hot_K'],
            'wall_cold_k': march['T_wall_cold_K'],
            'coolant_k': march['T_coolant_K'],
            'coolant_bar': march['P_coolant_bar'],
            'heat_flux_mw_m2': march['q_MW_m2'],
            'velocity_m_s': march['velocity_m_s'],
            'throat_index': i_t},
        'march_inputs': k, '_march': march,
        'source': 'NASA SP-125 (Huzel & Huang, 1967), Dump Cooling, p. 114',
    }


# ---------------------------------------------------------------------------
# Çıkış: atılan soğutucunun itkisi
# ---------------------------------------------------------------------------
def _isentrope(fluid, h0, s):
    """``p -> (h, rho, v, G)``; HEM (denge) ve tek faz aynı yoldan."""
    import CoolProp
    state = CoolProp.AbstractState('HEOS', fluid)

    def at(p):
        # Hâl denkleminin (p, s) kökü bulunamayan nokta akı aramasına girmez
        # (kritik noktanın hemen altında tekil noktalarda oluyor).
        try:
            state.update(CoolProp.PSmass_INPUTS, float(p), s)
        except ValueError:
            return float('nan'), float('nan'), float('nan'), -1.0
        h, rho = state.hmass(), state.rhomass()
        v = math.sqrt(max(2.0 * (h0 - h), 0.0))
        return h, rho, v, rho * v
    return at


def dump_discharge(coolant: str, *, temperature_k: float, pressure_bar: float,
                   velocity_m_s: float, mass_flow_kg_s: float,
                   ambient_pressure_bar: float,
                   area_ratio: Optional[float] = None) -> Dict:
    """Atılan soğutucunun ideal genişlemesi ve itkisi (tek ortam basıncı).

    ``F = mdot*v_e + (p_e - p_a)*A_e``. Ağız boğuluyorsa ``p_e`` boğulma
    basıncıdır; boğulmuyorsa ``p_e = p_a``.
    """
    p0 = float(pressure_bar) * PA_PER_BAR
    p_a = float(ambient_pressure_bar) * PA_PER_BAR
    mdot = float(mass_flow_kg_s)
    if not (mdot > 0.0 and p0 > 0.0 and p_a >= 0.0):
        raise ValueError('dump discharge needs a positive flow and pressure')
    if p0 <= p_a:
        return {'status': 'rejected',
                'reason_code': 'dump_exit_pressure_below_ambient',
                'basis': 'the coolant leaves the channels at or below the '
                         'ambient pressure: it cannot be discharged'}
    if coolant == 'rp1':
        from hrma.analysis.regen_cooling import rp1_properties
        rho = float(rp1_properties(float(temperature_k))['density'])
        v = math.sqrt(2.0 * (p0 - p_a) / rho + float(velocity_m_s) ** 2)
        thrust = mdot * v
        return {'status': 'ok', 'choked': False, 'exit_velocity_m_s': v,
                'outlet_pressure_bar': p_a / PA_PER_BAR,
                'outlet_area_mm2': mdot / (rho * v) * 1e6,
                'thrust_n': thrust, 'isp_s': thrust / (mdot * G_0),
                'ambient_pressure_bar': p_a / PA_PER_BAR,
                'area_ratio': 1.0, 'basis': DUMP_DISCHARGE_LIQUID_BASIS}
    from CoolProp.CoolProp import PropsSI
    from scipy.optimize import brentq, minimize_scalar
    from hrma.analysis.regen_cooling import SUPERCRITICAL_COOLANT_FLUIDS
    fluid = SUPERCRITICAL_COOLANT_FLUIDS[coolant]
    s0 = float(PropsSI('Smass', 'T', float(temperature_k), 'P', p0, fluid))
    h0 = (float(PropsSI('Hmass', 'T', float(temperature_k), 'P', p0, fluid))
          + 0.5 * float(velocity_m_s) ** 2)
    at = _isentrope(fluid, h0, s0)
    # Üçlü noktanın altına inilmez (denge modeli orada biter).
    p_min = max(p_a, 1.001 * float(PropsSI('ptriple', fluid)))
    lo, hi = math.log(p_min), math.log(p0)
    n = 80
    grid = [lo + (hi - lo) * i / n for i in range(n + 1)]
    flux = [at(math.exp(x))[3] for x in grid]
    i = max(range(n + 1), key=flux.__getitem__)
    near = flux[max(i - 1, 0):i + 2]
    if not all(g >= 0.0 for g in near):
        return {'status': 'not_evaluated',
                'reason_code': 'dump_expansion_not_solved',
                'basis': 'the equation of state has no solution along the '
                         'expansion of the coolant, so no outlet thrust is '
                         'published'}
    if i == 0:
        p_star, choked = p_min, False
    else:
        a, b = grid[max(i - 1, 0)], grid[min(i + 1, n)]
        r = minimize_scalar(lambda x: -at(math.exp(x))[3], bounds=(a, b),
                            method='bounded', options={'xatol': 1e-10})
        p_star, choked = math.exp(float(r.x)), True
    _h, _rho, _v, g_star = at(p_star)
    a_star = mdot / g_star
    p_e, eps = p_star, 1.0
    if choked and area_ratio is not None and float(area_ratio) > 1.0:
        eps = float(area_ratio)
        floor = 1.001 * float(PropsSI('ptriple', fluid))
        target = g_star / eps

        def miss(x):
            return at(math.exp(x))[3] - target
        if miss(math.log(floor)) >= 0.0:
            return {'status': 'rejected',
                    'reason_code': 'dump_nozzle_below_triple_point',
                    'basis': 'the entered outlet area ratio expands the '
                             'coolant below its triple point'}
        p_e = math.exp(brentq(miss, math.log(floor), math.log(p_star),
                              xtol=1e-12))
    _h, rho_e, v_e, _g = at(p_e)
    a_e = mdot / (rho_e * v_e)
    thrust = mdot * v_e + (p_e - p_a) * a_e
    return {'status': 'ok', 'choked': bool(choked),
            'exit_velocity_m_s': v_e, 'outlet_pressure_bar': p_e / PA_PER_BAR,
            'throat_pressure_bar': p_star / PA_PER_BAR,
            'throat_area_mm2': a_star * 1e6, 'outlet_area_mm2': a_e * 1e6,
            'area_ratio': eps, 'thrust_n': thrust,
            'isp_s': thrust / (mdot * G_0),
            'ambient_pressure_bar': p_a / PA_PER_BAR,
            'basis': DUMP_DISCHARGE_BASIS}


def dump_performance(*, core_mass_flow_kg_s: float,
                     core_fuel_flow_kg_s: float, oxidizer_flow_kg_s: float,
                     film_flow_kg_s: float, dump_flow_kg_s: float,
                     isp_core_design_s: float, isp_core_vacuum_s: float,
                     discharge_design: Optional[Dict] = None,
                     discharge_vacuum: Optional[Dict] = None) -> Dict:
    """Atılan debinin toplam debi ve Isp muhasebesi (film yoluyla aynı)."""
    core = float(core_mass_flow_kg_s)
    fuel = float(core_fuel_flow_kg_s)
    film, dump = float(film_flow_kg_s), float(dump_flow_kg_s)
    total = core + film + dump
    ratio = core / total
    out = {
        'status': 'APPLIED', 'basis': DUMP_PERFORMANCE_BASIS,
        'core_mass_flow_kg_s': core, 'core_fuel_flow_kg_s': fuel,
        'film_coolant_flow_kg_s': film, 'dump_coolant_flow_kg_s': dump,
        'total_mass_flow_kg_s': total,
        'total_fuel_flow_kg_s': fuel + film + dump,
        'overall_mixture_ratio': (float(oxidizer_flow_kg_s)
                                  / (fuel + film + dump)),
        'core_flow_fraction': ratio, 'isp_loss_pct': (1.0 - ratio) * 100.0,
        'isp_core_design_ambient_s': float(isp_core_design_s),
        'isp_core_vacuum_s': float(isp_core_vacuum_s),
        'isp_delivered_design_ambient_s': float(isp_core_design_s) * ratio,
        'isp_delivered_vacuum_s': float(isp_core_vacuum_s) * ratio,
    }
    for name, isp, d in (
            ('design_ambient', isp_core_design_s, discharge_design),
            ('vacuum', isp_core_vacuum_s, discharge_vacuum)):
        ok = isinstance(d, dict) and d.get('status') == 'ok'
        f_d = float(d['thrust_n']) if ok else None
        out['dump_thrust_%s_n' % name] = f_d
        out['dump_isp_%s_s' % name] = float(d['isp_s']) if ok else None
        out['isp_with_dump_thrust_%s_s' % name] = (
            (core * G_0 * float(isp) + f_d) / (total * G_0) if ok else None)
        out['isp_loss_with_dump_thrust_%s_pct' % name] = (
            (1.0 - out['isp_with_dump_thrust_%s_s' % name] / float(isp))
            * 100.0 if ok else None)
    return out
