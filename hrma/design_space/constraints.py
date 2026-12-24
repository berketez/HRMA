"""Kısıtlar: motorun KENDİ hükümlerinden okunur, burada fizik yoktur.

Her kısıt üç durumludur: ``pass`` / ``fail`` / ``not_evaluated``.
"Bilinmiyor" hiçbir zaman "geçti" sayılmaz: ``not_evaluated`` olan aday
puanlanmaz, nedeni listelenir (giriş planı §5, §7). Kullanıcı bir kısıt için
bunu açıkça kabul edebilir (``accept_not_evaluated``); o zaman kayıt
``waived`` olarak aday satırında durur. ``fail`` hiçbir zaman kabul edilemez.

Eşikler motor modüllerinden okunur; her kayıt okunan alanın yolunu taşır.
"""

import math
from typing import Any, Dict, List, Optional

from hrma.engines.hybrid_rocket_engine import (
    GRAIN_LD_WARN_THRESHOLD, OX_FLUX_FLOODING_WARN_KG_M2S)
from hrma.engines.liquid_rocket_engine import COOLING_TYPES_ACTIVE
from hrma.engines.solid_rocket_engine import (
    GRAIN_CRACK_EXCEEDED, GRAIN_CRACK_NOT_EXCEEDED, SOLID_DESIGN_POINT)
from hrma.stability.chug import VERDICT_STABLE

from . import config as C

PASS, FAIL, NOT_EVALUATED, WAIVED = 'pass', 'fail', 'not_evaluated', 'waived'

#: Motorun yayımlanmış sayı olarak kabul etmediği tasarım durumları.
_BAD_DESIGN_STATUS = ('NOT_CONVERGED', 'TARGET_NOT_MET',
                      'UNVALIDATED_ESTIMATE')
#: Hibrit gerileme verisi bu yakıt için ölçülmüş değil (motorun uyarı kodu).
REGRESSION_DATA_CODES = ('warn.hybrid.regression_coeff_borrowed',
                          'warn.hybrid.unvalidated_regression_fuel',
                          'warn.hybrid.fuel_regression_fallback')
#: Sertleşme/yanaşma hükmünün okunduğu uyarı kodları (eşik motorda).
_SOLID_PORT_CODE = 'warn.solid.port_to_throat_low'
_SOLID_FLUX_CODE = 'warn.solid.initial_mass_flux_high'
_CHUG_OK_RATINGS = ('chug_margin_ok',)

CONSTRAINT_NAMES = frozenset({
    'requirement.total_impulse', 'requirement.thrust',
    'requirement.burn_time', 'requirement.apogee',
    'limit.outer_diameter', 'limit.length', 'limit.dry_mass',
    'limit.loaded_mass', 'engine.critical_warnings', 'engine.design_status',
    'engine.mass', 'structure.case', 'structure.end_cap', 'structure.nozzle',
    'structure.validity', 'structure.tank', 'nozzle.separation',
    'nozzle.material', 'flux.initial', 'grain.slenderness',
    'grain.port_to_throat', 'grain.strain', 'feed.stability', 'feed.tank',
    'data.regression', 'data.combustion', 'cooling.wall', 'cooling.throat',
    'cycle.balance'})


def get(d: Any, *path: str) -> Any:
    for k in path:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def num(v: Any) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def record(name, status, source, *, value=None, limit=None, unit=None,
           reason=None, violation=0.0) -> Dict[str, Any]:
    if status != PASS and not reason:
        raise ValueError(f'{name}: a {status} constraint needs a reason')
    return {'name': name, 'status': status, 'value': value, 'limit': limit,
            'unit': unit, 'source': source, 'reason': reason,
            'violation': float(violation)}


def upper(name, value, limit, unit, source, what) -> Dict[str, Any]:
    v = num(value)
    if v is None:
        return record(name, NOT_EVALUATED, source, limit=limit, unit=unit,
                      reason=f'{what} is not published by the engine')
    if v <= limit * (1.0 + 1e-9):
        return record(name, PASS, source, value=v, limit=limit, unit=unit)
    return record(name, FAIL, source, value=v, limit=limit, unit=unit,
                  reason=f'{what} {v:.4g} {unit} is above the limit '
                         f'{limit:.4g} {unit}',
                  violation=v / limit - 1.0 if limit else 1.0)


def lower(name, value, limit, unit, source, what) -> Dict[str, Any]:
    v = num(value)
    if v is None:
        return record(name, NOT_EVALUATED, source, limit=limit, unit=unit,
                      reason=f'{what} is not published by the engine')
    if v >= limit * (1.0 - 1e-9):
        return record(name, PASS, source, value=v, limit=limit, unit=unit)
    return record(name, FAIL, source, value=v, limit=limit, unit=unit,
                  reason=f'{what} {v:.4g} {unit or ""} is below the required '
                         f'{limit:.4g} {unit or ""}'.replace('  ', ' '),
                  violation=1.0 - v / limit)


def _band(name, value, target, tol, unit, source, what):
    v = num(value)
    if v is None:
        return record(name, NOT_EVALUATED, source, limit=target, unit=unit,
                      reason=f'{what} is not published by the engine')
    sapma = v / target - 1.0
    if abs(sapma) <= tol * (1.0 + 1e-9):
        return record(name, PASS, source, value=v, limit=target, unit=unit)
    return record(name, FAIL, source, value=v, limit=target, unit=unit,
                  reason=f'{what} {v:.5g} {unit} misses the required '
                         f'{target:.5g} {unit} by {100 * sapma:+.1f} % '
                         f'(tolerance {100 * tol:g} %)',
                  violation=abs(sapma) - tol)


def _flag(name, value, bad_when, source, reason, *, missing):
    """Boole hüküm: ``None`` = motor değerlendirmedi."""
    if value is None:
        return record(name, NOT_EVALUATED, source, reason=missing)
    if bool(value) == bad_when:
        return record(name, FAIL, source, value=value, reason=reason,
                      violation=1.0)
    return record(name, PASS, source, value=value)


def warning_codes(warnings: Any, severity: Optional[str] = None) -> List[str]:
    """Uyarı listesinden kodlar; yerine geçeni olan kayıt sayılmaz."""
    out = []
    for w in warnings or []:
        if not isinstance(w, dict) or w.get('superseded_by'):
            continue
        if severity is None or w.get('severity') == severity:
            out.append(str(w.get('code')))
    return out


def _validity(name, exceeded, reasons, source):
    if exceeded is None:
        return record(name, NOT_EVALUATED, source,
                      reason='the engine did not evaluate the validity range '
                             'of its structural model')
    if exceeded:
        return record(name, FAIL, source, value=True,
                      reason='structural model used outside its data: '
                             + ', '.join(map(str, reasons or ['unspecified'])),
                      violation=1.0)
    return record(name, PASS, source, value=False)


def _hottest_k(warnings) -> float:
    """Kritik uyarıların taşıdığı en yüksek sıcaklık [K]; yalnız aramaya
    yön verir (hüküm uyarının kendisidir), yayımlanan sayıya girmez."""
    en = 0.0
    for w in warnings or []:
        if isinstance(w, dict) and w.get('severity') == 'critical':
            for k, v in (w.get('params') or {}).items():
                if str(k).endswith('_K') and num(v) is not None:
                    en = max(en, num(v))
    return en


#: Kritik uyarının SÜREKLİ ihlal ölçüsü: kod → (büyük olması kötü, küçük
#: olması kötü) parametre adları; uzaklık = pay/payda − 1. İki sayıyı da
#: motor yayımlar, burada eşik yoktur. Uzaklık yalnız aramaya yön verir
#: (hüküm uyarının kendisidir) ve yayımlanan sayıya girmez.
CRITICAL_DISTANCE = {
    'warn.liquid.solved_wall_above_allowable': ('solved_K', 'allowable_K'),
    'warn.liquid.solved_wall_above_melting': ('solved_K', 'melting_K'),
    'warn.liquid.radiative_wall_above_allowable': ('solved_K', 'allowable_K'),
    'warn.liquid.radiative_wall_above_melting': ('solved_K', 'melting_K'),
    'warn.liquid.wall_temp_limit_exceeded': ('solved_K', 'limit_K'),
    'warn.liquid.coolant_wall_above_rp1_limit': ('cold_K', 'limit_K'),
    'warn.liquid.deposit_spall_above_melting': ('spall_K', 'melting_K'),
    'warn.liquid.liner_outside_validity': ('temperature_K', 'curve_last_K'),
    'warn.liquid.closeout_outside_validity': ('temperature_K',
                                              'curve_last_K'),
    'warn.liquid.liner_below_target': ('target', 'safety_factor'),
    'warn.liquid.closeout_below_target': ('target', 'safety_factor'),
    'warn.liquid.coolant_reaches_saturation': ('pcrit_bar', 'p_bar'),
    'warn.liquid.cooling_channels_exceed_fit_limit': ('n', 'n_max'),
    'warn.liquid.npsh_insufficient': ('npsh_required_m', 'npsh_available_m'),
    'warn.liquid.npsh_velocity_head_not_met': ('npsh_required_m',
                                               'npsh_available_m'),
    'warn.liquid.water_hammer_unsafe': ('peak_bar', 'yield_bar'),
    'warn.liquid.pressure_fed_tank_too_low': ('required_bar', 'tank_bar'),
    'warn.liquid.wall_thickness_below_required': ('t_required_mm',
                                                  't_used_mm'),
}


def critical_violation(warnings: Any) -> float:
    """Kritik uyarıların toplam uzaklığı. Ölçülebilen uyarı pay/payda − 1
    kadar (tavanlı) artı küçük bir taban; ölçülemeyen tam 1 sayılır."""
    top, olculemeyen = 0.0, False
    for w in warnings or []:
        if not isinstance(w, dict) or w.get('superseded_by') \
                or w.get('severity') != 'critical':
            continue
        cift = CRITICAL_DISTANCE.get(str(w.get('code')))
        pr = w.get('params') or {}
        a, b = ((num(pr.get(cift[0])), num(pr.get(cift[1]))) if cift
                else (None, None))
        if a is None or b is None or a <= 0.0:
            top += 1.0
            olculemeyen = True
        else:
            oran = C.CRITICAL_DISTANCE_CAP if b <= 0.0 else a / b - 1.0
            top += C.CRITICAL_BASE + min(max(oran, 0.0),
                                         C.CRITICAL_DISTANCE_CAP)
    return top + (_hottest_k(warnings) / 1000.0 if olculemeyen else 0.0)


def _engine_common(results, warnings):
    kodlar = warning_codes(warnings, 'critical')
    out = []
    if kodlar:
        out.append(record('engine.critical_warnings', FAIL,
                          'warnings[severity=critical]', value=kodlar,
                          reason='the engine raised critical warnings: '
                                 + ', '.join(kodlar),
                          violation=critical_violation(warnings)))
    else:
        out.append(record('engine.critical_warnings', PASS,
                          'warnings[severity=critical]', value=[]))
    durum = get(results, 'design_summary', 'status')
    if durum is None:
        out.append(record('engine.design_status', NOT_EVALUATED,
                          'design_summary.status',
                          reason='the engine published no design status'))
    elif durum in _BAD_DESIGN_STATUS:
        out.append(record('engine.design_status', FAIL,
                          'design_summary.status', value=durum,
                          reason=f'the engine marks this design {durum}',
                          violation=1.0))
    else:
        out.append(record('engine.design_status', PASS,
                          'design_summary.status', value=durum))
    return out


def _hybrid(r, req, screening):
    sa = r.get('structural_analysis') or {}
    ca = sa.get('chamber_analysis') or {}
    sf = req.safety_factor
    out = _engine_common(r, r.get('design_warnings'))
    out.append(lower('structure.case', ca.get('earned_safety_factor'), sf, '',
                     'structural_analysis.chamber_analysis.'
                     'earned_safety_factor', 'case safety factor'))
    out.append(lower('structure.end_cap',
                     get(sa, 'end_cap_analysis', 'earned_safety_factor'), sf,
                     '', 'structural_analysis.end_cap_analysis.'
                     'earned_safety_factor', 'end cap safety factor'))
    out.append(lower('structure.nozzle',
                     get(sa, 'safety_analysis', 'safety_factors', 'nozzle'),
                     sf, '', 'structural_analysis.safety_analysis.'
                     'safety_factors.nozzle', 'nozzle safety factor'))
    out.append(_validity('structure.validity',
                         ca.get('model_validity_limit_exceeded'),
                         ca.get('model_validity_reasons'),
                         'structural_analysis.chamber_analysis.'
                         'model_validity_limit_exceeded'))
    out.append(_flag('nozzle.separation',
                     get(r, 'nozzle_expansion_screen', 'separation_predicted'),
                     True, 'nozzle_expansion_screen.separation_predicted',
                     'flow separation predicted in the nozzle at the design '
                     'ambient pressure',
                     missing='the engine did not screen nozzle separation'))
    hukum = get(r, 'nozzle_material_analysis', 'throat_thermal', 'verdict')
    out.append(_verdict('nozzle.material', hukum, ('SAFE',),
                        'nozzle_material_analysis.throat_thermal.verdict',
                        'throat material'))
    out.append(upper('flux.initial', r.get('g_ox_initial'),
                     float(OX_FLUX_FLOODING_WARN_KG_M2S), 'kg/m2/s',
                     'g_ox_initial', 'initial oxidizer flux'))
    d = num(r.get('chamber_diameter'))
    boy = num(r.get('chamber_length'))
    ld_tane = num(get(r, 'grain_design', 'L_over_D'))
    ld = (None if d is None or boy is None or ld_tane is None
          else max(ld_tane, boy / d))
    out.append(upper('grain.slenderness', ld, float(GRAIN_LD_WARN_THRESHOLD),
                     '', 'max(grain_design.L_over_D, chamber_length / '
                     'chamber_diameter)', 'grain / chamber L/D'))
    kodlar = [k for k in warning_codes(r.get('design_warnings'))
              if k in REGRESSION_DATA_CODES]
    if kodlar:
        out.append(record('data.regression', NOT_EVALUATED,
                          'design_warnings', value=kodlar,
                          reason='no measured regression data for this fuel: '
                                 + ', '.join(kodlar)))
    else:
        out.append(record('data.regression', PASS, 'design_warnings'))
    out.append(_verdict('feed.stability',
                        get(r, 'combustion_stability', 'chug_loop', 'verdict'),
                        (VERDICT_STABLE,),
                        'combustion_stability.chug_loop.verdict',
                        'feed-coupled (chug) stability'))
    if not screening:
        b = r.get('tank_blowdown') or {}
        if b.get('status') == 'modelled' and b.get('vapor_model_valid') \
                is not False and not b.get('tank_saturation_band_clamped'):
            out.append(record('feed.tank', PASS, 'tank_blowdown.status',
                              value='modelled'))
        else:
            out.append(record('feed.tank', NOT_EVALUATED,
                              'tank_blowdown.status', value=b.get('status'),
                              reason='the oxidizer tank blowdown was not '
                                     'solved inside its model range: '
                                     + str(b.get('reason')
                                           or b.get('status'))[:200]))
    return out


def _verdict(name, value, good, source, what):
    if value is None or str(value).upper().startswith('NOT_'):
        return record(name, NOT_EVALUATED, source, value=value,
                      reason=f'{what}: no verdict published by the engine')
    if value in good:
        return record(name, PASS, source, value=value)
    return record(name, FAIL, source, value=value,
                  reason=f'{what}: engine verdict is {value}', violation=1.0)


def _solid(r, req, screening):
    sa = r.get('structural_analysis') or {}
    ca = sa.get('case_analysis') or {}
    gs = sa.get('grain_structural') or {}
    sf = req.safety_factor
    out = _engine_common(r, r.get('design_warnings'))
    out.append(lower('structure.case', ca.get('safety_factor'), sf, '',
                     'structural_analysis.case_analysis.safety_factor',
                     'case safety factor'))
    out.append(lower('structure.end_cap',
                     get(sa, 'end_cap_analysis', 'earned_safety_factor'), sf,
                     '', 'structural_analysis.end_cap_analysis.'
                     'earned_safety_factor', 'end cap safety factor'))
    out.append(_validity('structure.validity',
                         ca.get('model_validity_limit_exceeded'),
                         ca.get('model_validity_reasons'),
                         'structural_analysis.case_analysis.'
                         'model_validity_limit_exceeded'))
    if not screening:
        # Arka birleşim yalnız tam montajda boyutlanır. Hiçbir düzen
        # tutmuyorsa motor yapılamaz, kütlesi de eksik tartılmıştır.
        b = sa.get('aft_closure_joint') or {}
        kaynak = 'structural_analysis.aft_closure_joint.status'
        if b.get('status') == 'sized':
            out.append(record('structure.aft_joint', PASS, kaynak,
                              value=b.get('designation')))
        elif b:
            out.append(record('structure.aft_joint', FAIL, kaynak,
                              value=b.get('status'),
                              reason='no aft closure joint fits this case: '
                                     + str(b.get('reason') or 'not sized'),
                              violation=1.0))
        else:
            out.append(record('structure.aft_joint', NOT_EVALUATED, kaynak,
                              reason='the engine published no aft closure '
                                     'joint'))
    ayr = r.get('nozzle_flow_separation') or {}
    out.append(_flag('nozzle.separation',
                     ayr.get('separated') if ayr.get('status') == 'computed'
                     else None, True, 'nozzle_flow_separation.separated',
                     'flow separation predicted in the nozzle at the design '
                     'chamber pressure',
                     missing='the engine did not evaluate nozzle separation'))
    out.append(_verdict('nozzle.material',
                        get(r, 'nozzle_material_analysis', 'verdict'),
                        ('SAFE',), 'nozzle_material_analysis.verdict',
                        'throat material'))
    kodlar = warning_codes(r.get('design_warnings'))
    for ad, kod, sinir, birim, ne in (
            ('flux.initial', _SOLID_FLUX_CODE,
             SOLID_DESIGN_POINT['mass_flux_warn'], 'kg/m2/s',
             'initial port mass flux above the engine limit'),
            ('grain.port_to_throat', _SOLID_PORT_CODE,
             SOLID_DESIGN_POINT['port_to_throat_min'], '',
             'port to throat area ratio below the engine limit')):
        if kod in kodlar:
            out.append(record(ad, FAIL, f'design_warnings: {kod}',
                              limit=float(sinir), unit=birim, reason=ne,
                              violation=0.5))
        else:
            out.append(record(ad, PASS, f'design_warnings: {kod} absent',
                              limit=float(sinir), unit=birim))
    risk = gs.get('crack_propagation_risk')
    kaynak = 'structural_analysis.grain_structural.crack_propagation_risk'
    if risk == GRAIN_CRACK_NOT_EXCEEDED:
        out.append(record('grain.strain', PASS, kaynak, value=risk))
    elif risk == GRAIN_CRACK_EXCEEDED:
        out.append(record('grain.strain', FAIL, kaynak, value=risk,
                          reason='grain strain is above the propellant strain '
                                 'capability (safety factor '
                                 f"{gs.get('strain_safety_factor')})",
                          violation=1.0))
    else:
        out.append(record('grain.strain', NOT_EVALUATED, kaynak, value=risk,
                          reason='the grain strain model has no verdict for '
                                 f'this grain: {risk}'))
    return out


def _liquid(r, req, screening):
    sa = r.get('structural_analysis') or {}
    cs = sa.get('chamber_structure') or {}
    sf = req.safety_factor
    out = _engine_common(r, r.get('input_warnings'))
    out.append(lower('structure.case', cs.get('hoop_safety_factor'), sf, '',
                     'structural_analysis.chamber_structure.'
                     'hoop_safety_factor', 'chamber wall safety factor'))
    out.append(lower('structure.end_cap',
                     get(sa, 'end_cap_analysis', 'earned_safety_factor'), sf,
                     '', 'structural_analysis.end_cap_analysis.'
                     'earned_safety_factor', 'end cap safety factor'))
    out.append(_validity('structure.validity',
                         cs.get('model_validity_limit_exceeded'),
                         cs.get('model_validity_reasons'),
                         'structural_analysis.chamber_structure.'
                         'model_validity_limit_exceeded'))
    hukumler = [str(get(r, 'propellant_tanks', t, 'pressure_vessel',
                        'status')).upper()
                for t in ('oxidizer_tank', 'fuel_tank')]
    kaynak = 'propellant_tanks.*.pressure_vessel.status'
    if all(h == 'PASS' for h in hukumler):
        out.append(record('structure.tank', PASS, kaynak, value=hukumler))
    elif any('FAIL' in h for h in hukumler):
        out.append(record('structure.tank', FAIL, kaynak, value=hukumler,
                          reason='a propellant tank fails its pressure vessel '
                                 'check', violation=1.0))
    else:
        out.append(record('structure.tank', NOT_EVALUATED, kaynak,
                          value=hukumler, reason='a propellant tank has no '
                          'pressure vessel approval: ' + ', '.join(hukumler)))
    ayr = r.get('_design_space_separation_refusal')
    out.append(_flag('nozzle.separation', ayr, True,
                     'LiquidRocketEngine.fixed_nozzle_separation_refusal()',
                     'the fixed nozzle separates at the design ambient '
                     'pressure', missing='nozzle separation was not checked'))
    tip = str(r.get('cooling_type') or '').lower()
    c = r.get('cooling_system') or {}
    if tip in COOLING_TYPES_ACTIVE:
        t_w = num(c.get('wall_temperature_solved_K'))
        cozuldu = get(r, 'cooling_circuit_publication', 'status') == 'solved'
        if cozuldu and t_w is not None:
            # Hüküm (erime, izin verilen, kok, doyma) kritik uyarılardadır;
            # burada yalnız "cidar gerçekten çözüldü mü" sorulur.
            out.append(record('cooling.wall', PASS,
                              'cooling_system.wall_temperature_solved_K',
                              value=t_w, unit='K'))
        else:
            out.append(record('cooling.wall', NOT_EVALUATED,
                              'cooling_circuit_publication.status',
                              value=get(r, 'cooling_circuit_publication',
                                        'status'),
                              reason='the cooled wall temperature was not '
                                     'solved for this engine'))
    else:
        p = get(r, 'thermal_protection', 'passive_thermal_protection') or {}
        # İki istasyon ayrı okunur: motor kamara astarını boyutlandırıp boğaz
        # girişini boyutlandıramayabilir (PARTIALLY_SIZED). Boğaz takozu
        # (grafit, karbon-karbon) sıvı motorda modellenmiyor.
        for ad, blok, ne in (
                ('cooling.wall', 'chamber_liner', 'chamber'),
                ('cooling.throat', 'nozzle_entry_liner', 'throat')):
            yol = ('thermal_protection.passive_thermal_protection.'
                   f'{blok}.thickness_status')
            durum = get(p, blok, 'thickness_status')
            if p.get('status') == 'modelled' and durum == 'sized':
                out.append(record(ad, PASS, yol, value=durum))
            else:
                gerileme = num(get(p, blok, 'total_recession_mm'))
                out.append(record(
                    ad, NOT_EVALUATED, yol, value=durum,
                    reason=f'the ablative {ne} liner was not sized ({durum})'
                           + (f'; the recession model gives {gerileme:.1f} mm '
                              'over the burn' if gerileme is not None
                              else ''),
                    violation=(gerileme or 0.0) / 10.0))
    cyc = get(r, 'detailed_feed_system', 'engine_cycle_solution') or {}
    out.append(_flag('cycle.balance', cyc.get('converged'), False,
                     'detailed_feed_system.engine_cycle_solution.converged',
                     'the engine cycle power balance did not close',
                     missing='the engine cycle was not solved'))
    out.append(_verdict('feed.stability',
                        get(r, 'combustion_analysis', 'stability_analysis',
                            'chug_rating'), _CHUG_OK_RATINGS,
                        'combustion_analysis.stability_analysis.chug_rating',
                        'feed-coupled (chug) stability'))
    gecer = r.get('combustion_validity') or {}
    out.append(_flag('data.combustion', gecer.get('extrapolated'), True,
                     'combustion_validity.extrapolated',
                     'the combustion data are extrapolated',
                     missing='the engine published no combustion validity'))
    return out


_READERS = {'hybrid': _hybrid, 'solid': _solid, 'liquid': _liquid}


def engine_constraints(motor_class: str, results: Dict[str, Any], req, *,
                       screening: bool = False) -> List[Dict[str, Any]]:
    """Yalnız motorun hükümleri (gereksinim, uçuş ve zarf sınırı yok)."""
    return _READERS[motor_class](results, req, screening)


def evaluate(motor_class: str, results: Dict[str, Any],
             metrics: Dict[str, Any], req, *, screening: bool = False
             ) -> List[Dict[str, Any]]:
    """Bütün kısıtlar; sıra sabittir. ``metrics``: aday satırının sayıları."""
    out: List[Dict[str, Any]] = []
    pay = C.thrust_time_tol(motor_class)
    if req.mission is None:
        # Taramada (yürüyüşsüz hibrit) itki gereksinimi henüz teslim edilen
        # değildir; tam motorda denetlenir.
        out.append(_band('requirement.total_impulse',
                         metrics.get('total_impulse_ns'),
                         req.total_impulse_ns, C.IMPULSE_REL_TOL, 'N s',
                         'delivered total impulse', 'delivered total impulse'))
        out.append(_band('requirement.thrust',
                         metrics.get('average_thrust_n'), req.thrust_n,
                         pay, 'N',
                         'total_impulse / burn_time', 'average thrust'))
        out.append(_band('requirement.burn_time', metrics.get('burn_time_s'),
                         req.burn_time_s, pay, 's',
                         'burn_time', 'burn time'))
    else:
        h = num(metrics.get('apogee_m'))
        hedef = req.mission.apogee_m
        lo, hi = (hedef * (1.0 + b) for b in C.APOGEE_REL_BAND)
        if h is None:
            # Ulaşılabilen en yüksek apoje aramaya yön verir (hüküm aynıdır).
            tavan = (hedef if metrics.get('flight_not_run')
                     else num(metrics.get('apogee_limit_m')) or 0.0)
            out.append(record('requirement.apogee', NOT_EVALUATED,
                              'planar flight', limit=hedef, unit='m',
                              violation=3.0 * max(0.0, 1.0 - tavan / hedef),
                              reason=str(metrics.get('flight_reason')
                                         or 'the flight was not solved')))
        elif lo * (1 - 1e-12) <= h <= hi * (1 + 1e-12):
            out.append(record('requirement.apogee', PASS, 'planar flight',
                              value=h, limit=hedef, unit='m'))
        else:
            out.append(record('requirement.apogee', FAIL, 'planar flight',
                              value=h, limit=hedef, unit='m',
                              reason=f'flown apogee {h:.0f} m is outside '
                                     f'[{lo:.0f}, {hi:.0f}] m',
                              violation=abs(h / hedef - 1.0)))
    for ad, alan, sinir, birim, ne in (
            ('limit.outer_diameter', 'outer_diameter_m',
             req.max_outer_diameter_m, 'm', 'outer diameter'),
            ('limit.length', 'length_m', req.max_length_m, 'm', 'length'),
            ('limit.dry_mass', 'dry_mass_kg', req.max_dry_mass_kg, 'kg',
             'dry mass'),
            ('limit.loaded_mass', 'loaded_mass_kg', req.max_loaded_mass_kg,
             'kg', 'loaded mass')):
        if sinir is not None:
            out.append(upper(ad, metrics.get(alan), sinir, birim, alan, ne))
    if any(num(metrics.get(k)) is None for k in
           ('loaded_mass_kg', 'dry_mass_kg', 'isp_s', 'length_m')):
        eksik = [k for k in ('loaded_mass_kg', 'dry_mass_kg', 'isp_s',
                             'length_m') if num(metrics.get(k)) is None]
        out.append(record('engine.mass', NOT_EVALUATED, 'metrics',
                          value=eksik, reason='the engine did not publish: '
                          + ', '.join(eksik)))
    else:
        out.append(record('engine.mass', PASS, 'metrics'))
    out.extend(_READERS[motor_class](results, req, screening))
    for k in out:
        if k['status'] == NOT_EVALUATED \
                and k['name'] in req.accept_not_evaluated:
            k['status'] = WAIVED
    return out


def summarize(constraints: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Üç durumlu hüküm + nedenler. ``feasible`` yalnız hepsi geçtiyse."""
    bozan = [k for k in constraints if k['status'] == FAIL]
    bos = [k for k in constraints if k['status'] == NOT_EVALUATED]
    if bozan:
        durum = 'violates'
    elif bos:
        durum = 'not_evaluated'
    else:
        durum = 'feasible'
    if not constraints:
        durum = 'not_evaluated'
    return {'status': durum,
            'reasons': [f"{k['name']}: {k['reason']}" for k in bozan + bos],
            'waived': [k['name'] for k in constraints
                       if k['status'] == WAIVED],
            'total_violation': (sum(k['violation'] for k in bozan + bos)
                                + float(len(bos)))}
