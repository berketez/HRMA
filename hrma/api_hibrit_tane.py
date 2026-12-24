# -*- coding: utf-8 -*-
"""Hibrit tane düzeni, artık duvar ve imalat uçları (Flask Blueprint).

Uçlar:
  GET  /api/hybrid-grain/capabilities   → şekiller, sınırlar, dayanım kaynakları,
                                          birim fiyat ve süre satırları
  POST /api/hybrid-grain                → 202 {job_id, poll_url, …}
  GET  /api/hybrid-grain/<id>           → durum, gerçek sayaç
  POST /api/hybrid-grain/<id>/cancel    → süreç öldürülür
  GET  /api/hybrid-grain/<id>/result    → sonuç gövdesi
  GET  /api/hybrid-grain/<id>/file      → STEP (yalnız ``kind = 'step'``)

Gövde: ``{kind, motor: {motor, injector, data_sources}, options,
source_identity?}``; ``motor`` ``/calculate`` yanıtının üç bloğudur.

``kind``:
  ``ports``          dört düzen yan yana: boy, çap, artık yakıt, akı, yanma
                     boyunca web (``hybrid_grain_sizing``) ve boyuna yürüyüş
                     (``hybrid_port_march``)
  ``web``            bir düzende artık duvarın dayanımı ve gereken kalınlık
                     aralığı (``hybrid_web_strength``)
  ``manufacturing``  parça parça ham malzeme, işlem, süre, maliyet
                     (``hybrid_cost.analyze_hybrid``)
  ``step``           seçilen bloğun STEP dosyası (``cad_hybrid_ports``)

Motorun ana hesabı DEĞİŞMEZ: bu uçlar biten sonucu okur. Girdi süreç
açılmadan sınanır; bozuk girdi adlı 4xx alır. Çözülemeyen şekil öbürlerini
durdurmaz, kendi satırında ret kodu taşır.
"""

import dataclasses
import math
import os
import secrets
import shutil
import tempfile
import threading
import time

from flask import Blueprint, jsonify, request, send_file

from hrma.analysis import hybrid_port_layout as hpl
from hrma.constants import R_UNIVERSAL
from hrma.utils import job_process
from hrma.utils.job_process import JobProcessError, ProcessJob

api_hibrit_tane = Blueprint('api_hibrit_tane', __name__)

PREFIX = '/api/hybrid-grain'
SCHEMA = 'hrma-hybrid-grain/1'
KINDS = ('ports', 'web', 'manufacturing', 'step')
#: Süreç sınırları: en uzun iş (parça listesi ya da STEP) saniyeler sürer.
TIME_LIMIT_S = 600.0
MEMORY_LIMIT_BYTES = 4 * 1024 ** 3
MAX_RUNNING = 2
MAX_FINISHED = 8

#: Ekranda yan yana duran düzenler ve istedikleri ölçüler: motorun okuduğu
#: tabloyla aynı (seçilen düzen ``/calculate``e o adlarla gider).
SHAPES = {k: hpl.SHAPES[k] for k in hpl.COMPARED_SHAPES}
#: Girdi sınırları (en az, en çok). Fizik sınırı değildir: formun kapısıdır;
#: kurulamayan kesiti çözücü kendi adıyla reddeder.
LIMITS = {
    **{k: hpl.LIMITS[k] for k in ('count', 'center_port_ratio',
                                  'fillet_radius_mm', 'residual_web_mm')},
    'required_safety_factor': (1.0, 10.0),
    'axial_acceleration_g': (0.0, 200.0),
    'cross_web_pressure_kpa': (0.001, 10000.0),
}
OF_BASES = hpl.OF_BASES
#: Gereken kalınlık yukarı yuvarlanır ve yuvarlanmış değerle yeniden sınanır.
WEB_STEP_MM = 0.1
#: Boyuna yürüyüş ağı (kapanış ve yakınsama: test_v31_hibrit_fizik_yuruyus).
MARCH_CELLS, MARCH_STEPS = 40, 60
HISTORY_SAMPLES = 41
#: Motorun kuramsal c*'ı ile burada kurulan c* arasındaki en büyük kabul.
CSTAR_MATCH_TOL = 1e-3


class RequestError(ValueError):
    """Adlı ret: ``code`` + hangi alan."""

    def __init__(self, code, message, field=None, status=422):
        super().__init__(message)
        self.code, self.field, self.status = code, field, status


# ---------------------------------------------------------------------------
# İstek
# ---------------------------------------------------------------------------
def _number(options, name, required=False, integer=False):
    value = options.get(name)
    if value is None:
        if required:
            raise RequestError('option_missing', f'{name} is required.', name)
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value) \
            or (integer and value != int(value)):
        raise RequestError('option_invalid', f'{name} must be a '
                           + ('whole ' if integer else '') + 'number.', name)
    low, high = LIMITS[name]
    if not low <= value <= high:
        raise RequestError('option_out_of_range',
                           f'{name} must be between {low:g} and {high:g}.',
                           name)
    return int(value) if integer else float(value)


def _shape_parameters(shape, options):
    """``*_mm`` form alanları → modülün SI parametreleri."""
    out = {}
    for name in SHAPES[shape]:
        value = _number(options, name, True, integer=name == 'count')
        if name.endswith('_mm'):
            out[name[:-3] + '_m'] = value * 1e-3
        else:
            out[name] = value
    return out


def parse(body):
    """Gövde → temiz iş tanımı ya da :class:`RequestError`."""
    from hrma.analysis import hybrid_grain_sizing as hgs
    if not isinstance(body, dict):
        raise RequestError('invalid_body', 'The request body must be a JSON '
                           'object.', status=400)
    kind = body.get('kind')
    if kind not in KINDS:
        raise RequestError('unknown_kind', 'kind must be one of '
                           + ', '.join(KINDS) + '.', 'kind', 400)
    response = body.get('motor')
    if not isinstance(response, dict) \
            or not isinstance(response.get('motor'), dict):
        raise RequestError('motor_result_missing', 'Calculate a hybrid motor '
                           'first; its result is the input of this analysis.',
                           'motor', 400)
    options = body.get('options')
    options = {} if options is None else options
    if not isinstance(options, dict):
        raise RequestError('invalid_options', 'options must be a JSON object.',
                           'options', 400)
    response = {k: response.get(k) for k in ('motor', 'injector',
                                             'data_sources')}
    job = {'kind': kind, 'response': response}
    if kind == 'manufacturing':
        from hrma.analysis import hybrid_manufacturing as hm
        grain = response['motor'].get('grain_design')
        if not isinstance(grain, dict) \
                or grain.get('grain_outer_diameter_mm') is None \
                or response['motor'].get('mdot_ox') is None:
            raise RequestError('not_a_hybrid_motor', 'This result has no '
                               'hybrid fuel grain.', 'motor')
        try:
            job['rates'] = hm.check_user_rates(options.get('rates'))
        except hm.PlanError as exc:
            raise RequestError(exc.code, str(exc), 'rates') from None
        return job
    try:
        hgs.requirement_from_motor(response)
    except hgs.GrainSizingError as exc:
        raise RequestError(exc.code, str(exc), 'motor') from None
    except (TypeError, ValueError) as exc:
        raise RequestError('motor_field_invalid', str(exc), 'motor') from None
    basis = options.get('of_basis', 'initial')
    if basis not in OF_BASES:
        raise RequestError('option_invalid', 'of_basis must be initial or '
                           'average.', 'of_basis')
    job.update(of_basis=basis,
               residual_web_mm=_number(options, 'residual_web_mm'))
    if kind == 'ports':
        shapes = options.get('shapes')
        if not isinstance(shapes, dict) or not shapes:
            raise RequestError('option_missing', 'shapes is required.',
                               'shapes')
        for shape in shapes:
            if shape not in SHAPES or not isinstance(shapes[shape], dict):
                raise RequestError('shape_unknown', 'shapes must be among '
                                   + ', '.join(SHAPES) + '.', 'shapes')
        job['shapes'] = {s: _shape_parameters(s, shapes[s])
                         for s in SHAPES if s in shapes}
        return job
    shape = options.get('shape')
    if shape not in SHAPES:
        raise RequestError('shape_unknown', 'shape must be one of '
                           + ', '.join(SHAPES) + '.', 'shape')
    job.update(shape=shape, parameters=_shape_parameters(shape, options))
    if shape in hgs.SHAPES_WITH_INTERNAL_WEBS \
            and job['residual_web_mm'] is None:
        raise RequestError('residual_web_required', 'Enter the fuel web left '
                           'at the end of the burn; 0 is accepted only when '
                           'you type it.', 'residual_web_mm')
    if kind == 'web':
        for name in ('required_safety_factor', 'axial_acceleration_g',
                     'cross_web_pressure_kpa'):
            job[name] = _number(options, name,
                                name == 'required_safety_factor')
    return job


# ---------------------------------------------------------------------------
# İş sürecinin içi
# ---------------------------------------------------------------------------
def _clean(value):
    """JSON'a girer hâl: numpy → düz, sonsuz ve NaN → ``None``."""
    if isinstance(value, dict):
        return {str(k): _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    if hasattr(value, 'tolist'):
        return _clean(value.tolist())
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def flame_gas(fuel, oxidizer, pressure_pa):
    """Web yükünün gazı: stokiyometrik alev (en sıcak, en seyrek).

    Viskozite alev sıcaklığındadır: port sürtünmesi ``μ^0,2`` ile arttığı için
    basınç düşümünü büyüten uçtur ve yakıtın yüzey sıcaklığını istemez."""
    from hrma.analysis import hybrid_regression_models as hrm
    try:
        first = hrm.flame_state(fuel, oxidizer, pressure_pa, 1000.0)
        return hrm.flame_state(fuel, oxidizer, pressure_pa,
                               first.temperature_k - 1.0)
    except (ValueError, LookupError, RuntimeError, ArithmeticError) as exc:
        raise RequestError(
            'propellant_not_supported', f'No combustion gas could be computed '
            f'for {fuel or "this fuel"} with {oxidizer or "this oxidizer"}: '
            f'{exc}', 'motor') from None


def c_star_function(response, fuel, oxidizer):
    """``(O/F → kuramsal c*, durum)``: motorun denge çözücüsü, aynı giriş
    durumuyla. Tasarım noktasında motorun kendi c*'ını vermiyorsa
    kullanılmaz: ``(None, neden)``."""
    from hrma.engines.combustion_analysis import CombustionAnalyzer
    motor = response['motor']
    pressure, of0 = motor.get('chamber_pressure'), motor.get('of_ratio')
    reference = motor.get('c_star_theoretical')
    if not isinstance(reference, (int, float)):
        return None, 'motor_c_star_missing'
    solver = CombustionAnalyzer()
    inlet = motor.get('oxidizer_inlet_state') or {}
    if oxidizer == 'n2o' and inlet.get('phase'):
        solver.set_oxidizer_inlet_state(inlet.get('temperature_K'),
                                        inlet['phase'])
    seen = {}

    def exact(of):
        if of not in seen:
            seen[of] = float(solver.analyze_combustion(
                {fuel: 100.0}, oxidizer, of, pressure, None,
                c_star_only=True)['performance']['c_star'])
        return seen[of]

    def c_star(of):
        # 0,25 adımlı düğümler arasında doğrusal: her an için denge çözülmez.
        node = math.floor(of / 0.25) * 0.25
        share = (of - node) / 0.25
        return exact(node) * (1.0 - share) + exact(node + 0.25) * share

    if abs(exact(float(of0)) / reference - 1.0) > CSTAR_MATCH_TOL:
        return None, 'motor_c_star_not_reproduced'
    return c_star, 'ok'


def _local_law(law, fuel, of_ratio, oxidizer=None):
    """Motorun boy ortalamalı yasası → yerel yasa (boyuna yürüyüş)."""
    from hrma.analysis import hybrid_regression_models as hrm
    try:
        band = hrm.power_law_for_fuel(fuel, oxidizer=oxidizer)
        limits, basis = band.flux_band_kg_m2_s, band.band_basis
    except hrm.ModelNotEvaluated:
        limits, basis = None, ''
    return hrm.local_law_from_average(hrm.PowerLawModel(
        law.a_si, law.n, 'motor', law.source, 'ox', limits, basis), of_ratio)


def _flow(response, gas):
    """Debi bölüşümü ve akı tabanı motorunkiyle aynı: farklı çaplı merkez
    portuna düşen pay boyuna yürüyüşün basınç dengesinden (karar, 22 Ara)."""
    from hrma.analysis.hybrid_grain_sizing import PortFlow
    mode = response['motor'].get('regression_flux_mode')
    return PortFlow(gas.viscosity_pa_s, 'total' if mode == 'total' else 'ox')


def _march(sizing, req, local, pressure_pa, gas):
    """Boyuna yürüyüşün özeti: bölüşüm, ilk delinme, kalan yakıt."""
    from hrma.analysis import hybrid_port_march as hpm
    from hrma.analysis import hybrid_web_strength as hws
    try:
        m = hpm.march_hybrid_port(
            sizing.port_set, sizing.length_m, req.oxidizer_flow_kg_s,
            req.burn_time_s, req.fuel_density_kg_m3, local, pressure_pa,
            n_cells=MARCH_CELLS, n_steps=MARCH_STEPS,
            viscosity_pa_s=gas.viscosity_pa_s, validity_gate='warn')
    except (hpm.PortMarchNotConverged, ValueError) as exc:
        return {'status': 'not_converged', 'reason': str(exc)}
    density = pressure_pa * gas.molecular_weight_kg_kmol / (
        R_UNIVERSAL * gas.temperature_k)
    return {
        'status': 'ok', 'model_role': m['model_role'], 'basis': m['basis'],
        'ports': [{
            'name': p['name'], 'count': p['count'],
            'oxidizer_flux_initial_kg_m2_s': p['oxidizer_flux_kg_m2_s'][0][0],
            'oxidizer_flux_final_kg_m2_s': p['oxidizer_flux_kg_m2_s'][-1][0],
            'web_burned_front_mm': p['web_burned_mm'][-1][0],
            'web_burned_aft_mm': p['web_burned_mm'][-1][-1],
            'web_max_mm': p['web_max_mm'],
        } for p in m['ports']],
        'web_burnout_first_s': m['web_burnout_first_s'],
        'fuel_burned_kg': m['fuel_burned_kg'],
        'fuel_remaining_kg': m['fuel_remaining_kg'],
        'mass_closure_rel': m['mass_closure_rel'],
        'design_pressure_difference': hws.cross_web_pressure_from_march(
            m, gas.viscosity_pa_s, density),
        'warnings': m['warnings']}


def _own_port(response, req):
    """Motorun kendi portu: yalnız motor yanıtının alanları (yeni hesap yok).

    Port geçmişi ve O/F, buradaki düzenler gibi SABİT oksitleyici debisiyle
    olan koşudan okunur; tank boşalması koşusu ayrı bölümdedir."""
    motor = response['motor']
    grain = motor.get('grain_design') or {}
    loaded, left = motor.get('fuel_mass_loaded'), grain.get(
        'fuel_mass_residual_kg')
    shift = (motor.get('of_shift') or {}).get('regulated') or {}
    march = (motor.get('constant_oxidizer_flow_budget') or {}).get(
        'port_history') or {}
    times, widths = march.get('time') or [], march.get('port_diameter') or []
    if len(times) != len(widths) or len(times) < 2:
        times = widths = []
    last = max(len(times) - 1, 0)
    pick = sorted({round(i * last / (HISTORY_SAMPLES - 1))
                   for i in range(HISTORY_SAMPLES)}) if times else []
    return {
        'port_count': motor.get('port_count') or 1,
        'length_mm': grain.get('grain_length_mm'),
        'outer_diameter_mm': grain.get('grain_outer_diameter_mm'),
        'l_over_d': grain.get('L_over_D'),
        'port_diameter_initial_mm': grain.get('port_diameter_initial_mm'),
        'port_diameter_final_mm': grain.get('port_diameter_final_mm'),
        'residual_web_mm': grain.get('residual_web_mm'),
        'fuel_mass_loaded_kg': loaded, 'fuel_mass_residual_kg': left,
        'residual_fuel_fraction': grain.get('fuel_sliver_fraction'),
        'oxidizer_flux_initial_kg_m2_s': motor.get('g_ox_initial'),
        'oxidizer_flux_final_kg_m2_s': motor.get('g_ox_final'),
        'of_ratio_initial': shift.get('of_ratio_initial'),
        'of_ratio_final': shift.get('of_ratio_final'),
        'history': {'time_s': [times[i] for i in pick],
                    'port_diameter_mm': [1e3 * widths[i] for i in pick]},
        # Motora uygulanmış düzen: kesiti ve her portun kalınlık geçmişi.
        'layout': grain.get('port_layout'),
        'web_history_mm': {
            n: [w[i] for i in pick]
            for n, w in (march.get('web_mm') or {}).items()
            if isinstance(w, list) and len(w) == len(times)} or None,
        'burn_time_s': req.burn_time_s}


def _own_in_same_model(own, req, law, c_star, load, flow):
    """Motor yanıtında OLMAYAN üç büyüklük, motorun kendi düzeni ve kendi
    artık etiyle, öbür sütunların modelinden: kopuk yakıt, itki oynaması,
    duvar emniyeti. Boy ve çap buradan OKUNMAZ (onlar motorundur)."""
    from hrma.analysis import hybrid_grain_sizing as hgs
    count, layout = own['port_count'], own['layout'] or {}
    shape, parameters = ('single_circular', {}) if count == 1 else (
        'circular_ring', {'count': count, 'center_port_ratio': 0})
    basis = 'initial'
    if layout.get('request') and layout.get('dimensions'):
        try:
            asked = hpl.parse(layout['request'])
        except hpl.PortLayoutError as exc:
            return _refusal(exc)
        shape, parameters = asked.shape, asked.parameters
        basis = asked.of_basis
    try:
        b = hgs.size_grain(shape, parameters, dataclasses.replace(
            req, of_basis=basis,
            residual_web_m=1e-3 * (own['residual_web_mm'] or 0.0)),
            law, c_star, web_load=load, flow=flow).block
    except ValueError as exc:
        return _refusal(exc)
    w = b['web_structural']
    return {'status': 'ok', 'shape': shape,
            'unsupported_fuel_at_burnout_kg':
                b['unsupported_fuel_at_burnout_kg'],
            'thrust_variation_pct': b['thrust_variation_pct'],
            'web_safety_factor': w['safety_factor'],
            'web_verdict': w.get('verdict'), 'web_status': w['status']}


def _refusal(exc):
    return {'status': 'rejected',
            'code': getattr(exc, 'code', 'shape_not_solved'),
            'message': str(exc)}


def _context(job):
    """Her şekil için ortak girdiler."""
    from hrma.analysis import hybrid_grain_sizing as hgs
    response = job['response']
    sources = response.get('data_sources') or {}
    fuel = str((sources.get('fuel') or {}).get('key') or '').lower()
    oxidizer = str((sources.get('oxidizer') or {}).get('key') or '').lower()
    web = job.get('residual_web_mm')
    req, law = hgs.requirement_from_motor(
        response, of_basis=job['of_basis'],
        residual_web_m=None if web is None else web * 1e-3)
    return response, fuel, oxidizer, req, law


def run_ports(job, progress):
    from hrma.analysis import hybrid_grain_sizing as hgs
    from hrma.analysis import hybrid_regression_models as hrm
    total = len(job['shapes']) + 1
    progress('gas', 0, total)
    response, fuel, oxidizer, req, law = _context(job)
    pressure = 1e5 * response['motor']['chamber_pressure']
    gas = flame_gas(fuel, oxidizer, pressure)
    c_star, c_star_status = c_star_function(response, fuel, oxidizer)
    local = _local_law(law, fuel, req.of_ratio, oxidizer)
    # Aynı yük ``web`` işinin boş alanlarıyla kurulur: iki bölüm aynı sayı.
    load = web_load(dict.fromkeys(('cross_web_pressure_kpa',
                                   'axial_acceleration_g'),
                                  None) | {'required_safety_factor': 1.0},
                    fuel, pressure, gas)
    layouts, flow = {}, _flow(response, gas)
    for k, (shape, parameters) in enumerate(job['shapes'].items(), 1):
        progress('shape', k, total, {'shape': shape})
        try:
            s = hgs.size_grain(shape, parameters, req, law, c_star,
                               web_load=load, flow=flow)
        except ValueError as exc:       # adlı retler ValueError soyundandır
            layouts[shape] = _refusal(exc)
            continue
        last = len(s.history['time_s']) - 1
        pick = [round(i * last / (HISTORY_SAMPLES - 1))
                for i in range(HISTORY_SAMPLES)]
        # Kuyruğun süresi ve kütlesi c*'tan bağımsızdır; itkisi yayımlanmaz
        # (yakıt biterken O/F sonsuza gider, c* tablosu orada yoktur).
        tail = hgs.burn_tail(s, req, law)
        layouts[shape] = {
            'status': 'ok', 'grain_geometry': s.block,
            'history': {
                'time_s': [s.history['time_s'][i] for i in pick],
                'web_mm': {n: [max(1e3 * w[i], 0.0) for i in pick]
                           for n, w in s.history['web_m'].items()},
                'oxidizer_flux_kg_m2_s': {
                    n: [g[i] for i in pick] for n, g in
                    s.history['oxidizer_flux_kg_m2_s'].items()},
                'of_ratio': [s.history['of_ratio'][i] for i in pick]},
            'march': _march(s, req, local, pressure, gas),
            'tail': {n: tail.get(n) for n in (
                'status', 'fuel_at_tail_start_kg', 'duration_s',
                'detached_fuel_kg', 'basis')}}
    own = _own_port(response, req)
    own['same_model'] = _own_in_same_model(own, req, law, c_star, load, flow)
    progress('shape', total, total)
    return {
        'motor_port': own, 'layouts': layouts,
        'inputs': {
            'of_basis': job['of_basis'],
            'residual_web_mm': job['residual_web_mm'], 'fuel': fuel,
            'oxidizer': oxidizer, 'burn_time_s': req.burn_time_s,
            'initial_flux_kg_m2_s': req.initial_flux_kg_m2_s,
            'regression': {'a_si': law.a_si, 'n': law.n,
                           'source': law.source}},
        'c_star_status': c_star_status,
        'flux_assessment': hrm.tested_flux_assessment(
            fuel, req.initial_flux_kg_m2_s,
            response['motor'].get('g_ox_final'), oxidizer)}


def web_load(job, fuel, pressure_pa, gas):
    from hrma.analysis import hybrid_grain_sizing as hgs
    dp = job['cross_web_pressure_kpa']
    return hgs.WebLoad(
        fuel, pressure_pa, gas.temperature_k, gas.molecular_weight_kg_kmol,
        gas.viscosity_pa_s, axial_acceleration_g=job['axial_acceleration_g'],
        safety_factor=job['required_safety_factor'],
        cross_web_pressure_pa=None if dp is None else dp * 1e3)


def required_residual_web(size, target, key, guess_mm, count=None):
    """Emniyeti yanma boyunca ``target``ta tutan en küçük artık duvar [mm].

    ``size(web_m)`` → ``GrainSizing``; ``key``: geçmişteki emniyet dizisi
    (dayanımın alt ya da üst değeri). Kök ikiye bölmeyle bulunur, 0,1 mm'ye
    yukarı yuvarlanır ve yuvarlanmış değer yeniden sınanır."""
    from hrma.analysis.hybrid_grain_sizing import GrainSizingError

    def holds(web_mm):
        if count is not None:
            count()
        try:
            w = size(web_mm * 1e-3).block['web_structural']
        except (GrainSizingError, ValueError):
            return None
        return w['status'] == 'ok' and min(w['history'][key]) >= target
    low, high = 0.0, max(WEB_STEP_MM, guess_mm or 1.0)
    while holds(high) is not True:
        low, high = high, 2.0 * high
        if high > LIMITS['residual_web_mm'][1]:
            return None
    while high - low > 0.25 * WEB_STEP_MM:
        middle = 0.5 * (low + high)
        low, high = (low, middle) if holds(middle) else (middle, high)
    out = math.ceil(high / WEB_STEP_MM - 1e-9) * WEB_STEP_MM
    while holds(out) is not True:       # yuvarlama yukarıdır: bir adım yeter
        out += WEB_STEP_MM
        if out > LIMITS['residual_web_mm'][1]:
            return None
    return round(out, 6)


def run_web(job, progress):
    from hrma.analysis import hybrid_grain_sizing as hgs
    from hrma.analysis import hybrid_web_strength as hws
    progress('gas')
    response, fuel, oxidizer, req, law = _context(job)
    pressure = 1e5 * response['motor']['chamber_pressure']
    strength = hws.FUEL_STRENGTH.get(fuel)
    head = {'shape': job['shape'], 'inputs': {
        k: job[k] for k in ('of_basis', 'residual_web_mm', 'parameters',
                            'required_safety_factor', 'axial_acceleration_g',
                            'cross_web_pressure_kpa')}}
    head['inputs'].update(fuel=fuel, oxidizer=oxidizer)
    gas = flame_gas(fuel, oxidizer, pressure)
    head['gas'] = {'temperature_k': gas.temperature_k,
                   'molecular_weight_kg_kmol': gas.molecular_weight_kg_kmol,
                   'viscosity_pa_s': gas.viscosity_pa_s, 'basis': gas.basis}
    load = web_load(job, fuel, pressure, gas)
    flow = _flow(response, gas)

    def size(web_m):
        return hgs.size_grain(
            job['shape'], job['parameters'],
            dataclasses.replace(req, residual_web_m=web_m), law,
            web_load=load, flow=flow)
    progress('web')
    try:
        s = size(None if job['residual_web_mm'] is None
                 else job['residual_web_mm'] * 1e-3)
    except ValueError as exc:
        return dict(head, **_refusal(exc))
    web = s.block['web_structural']
    out = dict(head, grain_geometry=s.block, web_structural=web,
               required_residual_web_mm=None,
               march=_march(s, req, _local_law(law, fuel, req.of_ratio,
                                               oxidizer),
                            pressure, gas))
    if strength is None or web['status'] != 'ok':
        return out
    done = [0]

    def count():
        done[0] += 1
        progress('required_web', done[0])
    target, guess = job['required_safety_factor'], web[
        'required_web_thickness_mm']
    high = required_residual_web(size, target, 'safety_factor', guess, count)
    low = required_residual_web(size, target, 'safety_factor_high',
                                0.5 * high if high else guess, count)
    out['required_residual_web_mm'] = {
        'at_low_strength': high, 'at_high_strength': low,
        'limit_mm': LIMITS['residual_web_mm'][1], 'step_mm': WEB_STEP_MM}
    return out


def run_manufacturing(job, progress):
    from hrma.analysis.hybrid_cost import analyze_hybrid
    from hrma.export.assembly_full import size_full_motor
    motor, injector = job['response']['motor'], job['response']['injector']
    progress('part_list', 0, 2)
    try:
        plan = size_full_motor(motor, 'hybrid', injector=injector)
    except (ValueError, LookupError, TypeError) as exc:
        return dict(_refusal(exc), code=getattr(
            exc, 'code', 'part_list_not_available'))
    progress('operations', 1, 2)
    out = analyze_hybrid(motor, injector, plan=plan, rates=job['rates'])
    progress('operations', 2, 2)
    return out


def run_step(job, progress, folder):
    """Tek parça STEP (AP242): yanmamış blok, motor eksenindeki yerinde
    değil, kendi başlangıcından ölçülü."""
    from hrma.analysis import hybrid_grain_sizing as hgs
    from hrma.export import cad_hybrid_ports as chp
    progress('shape')
    response, fuel, oxidizer, req, law = _context(job)
    flow = None
    if job['parameters'].get('center_port_ratio'):
        flow = _flow(response, flame_gas(
            fuel, oxidizer, 1e5 * response['motor']['chamber_pressure']))
    try:
        s = hgs.size_grain(job['shape'], job['parameters'], req, law,
                           flow=flow)
    except ValueError as exc:
        return _refusal(exc)
    progress('solid')
    part = chp.fuel_grain_part(s.port_set, s.length_m, fuel)
    solid = chp.build_grain_solid(part)
    path = os.path.join(folder, 'fuel_grain.step')
    chp.write_grain_step(part, path, solid=solid)
    return {'shape': job['shape'], 'solid_volume_mm3': solid.volume,
            'section_volume_mm3': part['volume_mm3'],
            'length_mm': s.block['length_mm'],
            'outer_diameter_mm': s.block['outer_diameter_mm'],
            'file_name': f'fuel_grain_{job["shape"]}.step',
            'bytes': os.path.getsize(path)}


def run_job(job, folder=None, source_identity=None, progress=None):
    """İŞ SÜRECİNDE: tanım → ``{http_status, result}``."""
    tell = progress or (lambda *a, **k: None)
    try:
        if job['kind'] == 'ports':
            body = run_ports(job, tell)
        elif job['kind'] == 'web':
            body = run_web(job, tell)
        elif job['kind'] == 'manufacturing':
            body = run_manufacturing(job, tell)
        else:
            body = run_step(job, tell, folder)
    except RequestError as exc:
        body = _refusal(exc)
    refused = body.get('status') == 'rejected'
    body = dict({'status': 'ok'}, **body)
    body.update(schema=SCHEMA, kind=job['kind'],
                maturity='preliminary_not_validated',
                source_identity=source_identity)
    return {'http_status': 422 if refused else 200, 'result': _clean(body)}


# ---------------------------------------------------------------------------
# Kayıt
# ---------------------------------------------------------------------------
class _Job:
    def __init__(self, kind, process, folder, source_identity):
        self.id = secrets.token_hex(12)
        self.kind, self.process, self.folder = kind, process, folder
        self.source_identity = source_identity
        self.created = time.monotonic()

    def finished(self):
        return self.process.state != job_process.STATE_RUNNING

    def drop(self):
        self.process.cancel()
        shutil.rmtree(self.folder, ignore_errors=True)


_jobs = {}
_lock = threading.Lock()


def _find(job_id):
    with _lock:
        return _jobs.get(job_id)


def _unknown(job_id):
    return jsonify({'status': 'error', 'error': 'unknown_analysis_job',
                    'message': 'Unknown or expired analysis job id.',
                    'job_id': str(job_id)[:64]}), 404


def _status(job):
    report = job.process.report()
    return {'status': 'success', 'job_id': job.id, 'kind': job.kind,
            'state': report['state'], 'elapsed_s': report['elapsed_s'],
            'time_limit_s': report['timeout_s'],
            'progress': report['progress'],
            'peak_memory_bytes': report['peak_memory_bytes'],
            'message': report['message'],
            'source_identity': job.source_identity}


# ---------------------------------------------------------------------------
# Uçlar
# ---------------------------------------------------------------------------
@api_hibrit_tane.route(PREFIX + '/capabilities', methods=['GET'])
def capabilities():
    from hrma.analysis import hybrid_web_strength as hws
    from hrma.data import manufacturing_rates as mr
    return jsonify({
        'status': 'success', 'schema': SCHEMA, 'kinds': list(KINDS),
        'shapes': {k: list(v) for k, v in SHAPES.items()},
        'limits': {k: list(v) for k, v in LIMITS.items()},
        'of_bases': list(OF_BASES), 'max_running': MAX_RUNNING,
        'time_limit_s': TIME_LIMIT_S,
        'fuel_strength': {k: {
            'tensile_mpa': [1e-6 * v.tensile_low_pa, 1e-6 * v.tensile_high_pa],
            'source': v.source, 'source_status': v.source_status}
            for k, v in hws.FUEL_STRENGTH.items()},
        'rates': [{k: r.get(k) for k in ('name', 'value', 'unit', 'low',
                                         'high', 'source', 'confidence',
                                         'note')}
                  for r in map(mr.rate, mr.RATES)]})


@api_hibrit_tane.route(PREFIX, methods=['POST'])
def start_job():
    body = request.get_json(silent=True)
    try:
        definition = parse(body)
    except RequestError as exc:
        return jsonify({'status': 'error', 'error': exc.code,
                        'field': exc.field, 'message': str(exc)}), exc.status
    source = None
    if body.get('source_identity') is not None:
        from hrma.utils import result_identity
        source = result_identity.identity_of(body['source_identity'])
        if source is None:
            return jsonify({
                'status': 'error', 'error': 'invalid_source_identity',
                'field': 'source_identity',
                'message': ('The motor identity block is incomplete or was '
                            'altered; recalculate the motor.')}), 400
    with _lock:
        done = sorted((j for j in _jobs.values() if j.finished()),
                      key=lambda j: j.created)
        for old in done[:max(0, len(done) - MAX_FINISHED)]:
            del _jobs[old.id]
            old.drop()
        running = sum(1 for j in _jobs.values() if not j.finished())
        if running >= MAX_RUNNING:
            return jsonify({
                'status': 'error', 'error': 'analysis_jobs_busy',
                'running': running, 'max_running': MAX_RUNNING,
                'message': (f'{running} grain analyses are already running '
                            f'(limit {MAX_RUNNING}). Stop one or wait for '
                            'it.')}), 503
        folder = tempfile.mkdtemp(prefix='hrma-tane-')
        try:
            process = ProcessJob(
                'hrma.api_hibrit_tane:run_job',
                {'job': definition, 'folder': folder,
                 'source_identity': source},
                timeout_s=TIME_LIMIT_S, threads=2,
                memory_limit_bytes=MEMORY_LIMIT_BYTES)
        except JobProcessError as exc:
            shutil.rmtree(folder, ignore_errors=True)
            return jsonify({'status': 'error', 'error': exc.code,
                            'message': str(exc)}), 500
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        job = _Job(definition['kind'], process, folder, source)
        _jobs[job.id] = job
    url = f'{PREFIX}/{job.id}'
    return jsonify({
        'status': 'queued', 'job_id': job.id, 'kind': job.kind,
        'poll_url': url, 'cancel_url': url + '/cancel',
        'result_url': url + '/result',
        'file_url': url + '/file' if job.kind == 'step' else None,
        'time_limit_s': TIME_LIMIT_S}), 202


@api_hibrit_tane.route(PREFIX + '/<job_id>', methods=['GET'])
def job_status(job_id):
    job = _find(job_id)
    return _unknown(job_id) if job is None else jsonify(_status(job))


@api_hibrit_tane.route(PREFIX + '/<job_id>/cancel', methods=['POST'])
def cancel_job(job_id):
    """Süreci öldürür; durum ``cancelled`` olunca süreç yoktur."""
    job = _find(job_id)
    if job is None:
        return _unknown(job_id)
    requested = job.process.cancel()
    return jsonify(dict(_status(job), cancel_requested=bool(requested)))


def _answer(job_id):
    """``(iş, yanıt, hata)``: biten işin gövdesi ya da adlı hata yanıtı."""
    job = _find(job_id)
    if job is None:
        return None, None, _unknown(job_id)
    if not job.finished():
        return job, None, (jsonify(dict(
            _status(job), status='error', error='analysis_job_running')), 409)
    try:
        return job, job.process.result(), None
    except JobProcessError as exc:
        return job, None, (jsonify({
            'status': 'error', 'error': 'analysis_job_' + exc.code,
            'state': exc.code, 'message': str(exc)}),
            409 if exc.code == job_process.STATE_CANCELLED else 500)


@api_hibrit_tane.route(PREFIX + '/<job_id>/result', methods=['GET'])
def job_result(job_id):
    _job, answer, failure = _answer(job_id)
    return failure if failure is not None else (
        jsonify(answer['result']), answer['http_status'])


@api_hibrit_tane.route(PREFIX + '/<job_id>/file', methods=['GET'])
def job_file(job_id):
    job, answer, failure = _answer(job_id)
    if failure is not None:
        return failure
    path = os.path.join(job.folder, 'fuel_grain.step')
    if job.kind != 'step' or not os.path.isfile(path):
        return jsonify({'status': 'error', 'error': 'file_not_available',
                        'message': 'This job has no file.'}), 404
    return send_file(path, mimetype='application/step', as_attachment=True,
                     download_name=answer['result']['file_name'])
