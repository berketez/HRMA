# -*- coding: utf-8 -*-
"""Yanma kararsızlığı ve geçici rejim işleri (Flask Blueprint).

Uçlar:
  GET  /api/stability-jobs/capabilities    → hesaplar, sınırlar, girdi adları
  POST /api/stability-jobs                 → 202 {job_id, poll_url, …}
  GET  /api/stability-jobs/<id>            → durum ve gerçek sayaç
  POST /api/stability-jobs/<id>/cancel     → süreç öldürülür
  GET  /api/stability-jobs/<id>/result     → sonuç gövdesi

Gövde: ``{'analysis', 'motor_type', 'results', 'inputs'}``; ``results`` motor
hesabının kendi yanıtıdır, motor burada YENİDEN hesaplanmaz.

Hesaplar
  acoustics  oda kipleri, n–τ büyüme bandı, deneyim ölçütleri, sönümleyici
             (``hrma.stability``); üç motor
  transient  ateşleme ve kapanış (``hrma.analysis.engine_transient``); sıvı
             ve hibrit, katıda yalnız ateşleme
  throttle   kısma sınırları (``hrma.analysis.throttling``); sıvı ve hibrit
  restart    yeniden ateşleme (``hrma.analysis.engine_restart``); sıvı

Motor yanıtında bulunmayan girdi uydurulmaz: eksikse iş açılmadan 422
``missing_inputs`` ve adları döner. Bu modül fizik içermez; yanıttan modül
girdisini kurar ve modülün çıktısını yayımlar.
"""

import math
import secrets
import threading
import time

from flask import Blueprint, jsonify, request

from hrma.constants import MOTOR_TYPES
from hrma.utils import job_process
from hrma.utils.job_process import JobProcessError, ProcessJob

api_kararlilik = Blueprint('api_kararlilik', __name__)

PREFIX = '/api/stability-jobs'
ANALYSES = ('acoustics', 'transient', 'throttle', 'restart')
#: Motor türleri tek kaynaktan; ekran sırası sıvıdan başlar.
MOTORS = tuple(reversed(MOTOR_TYPES))
#: Süre sınırı [s]. Ölçülen: sıvıda kip tablosu 31–91 s (C10 raporu), katıda
#: yük ortalaması 52 iken 225 s (23 Ara); pompalı 1,5 s'lik başlatma ~10 s.
TIME_LIMIT_S = {'acoustics': 1800.0, 'transient': 900.0, 'throttle': 600.0,
                'restart': 900.0}
MEMORY_LIMIT_BYTES = 3 * 1024 ** 3
MAX_RUNNING = 2
MAX_FINISHED = 6
#: Yayımlanan zaman dizisinin en çok nokta sayısı; tepe nokta korunur.
MAX_SERIES = 1500

#: RP-1'in kritik sıcaklığı [K]: Edwards 2003'ten aktarılan değer, asıl
#: belge okunmadı ("kaynak doğrulanmadı"); yalnız damla ömrünün
#: (1 − T/T_kr)^0,40 çarpanına girer.
RP1_CRITICAL_TEMPERATURE_K = 662.0
#: LOX: tank sıcaklığı (normal kaynama noktası 90,19 K, NIST) ve kritik
#: sıcaklık (NIST).
LOX_TEMPERATURE_K, LOX_CRITICAL_TEMPERATURE_K = 90.0, 154.58
#: Priem–Heidmann buharlaşma eğrisi bulunan iticiler (SP-194 Şek. 6.2.2b;
#: RP-1 için n-heptan eğrisi kullanılır, belgenin hidrokarbon vekili).
_VAPOR_CURVE = {'rp1': 'n_heptane', 'lox': 'oxygen'}
#: Normal kaynama noktası [K]: hangi itici az uçucu (n–τ bağıntısının
#: "denetleyen" iticisi). CoolProp'ta olmayan RP-1 için 490 K; yalnız
#: sıralamada kullanılır.
_RP1_BOILING_K = 490.0
#: Sönümleyici oyuğundaki gazın sıcaklığı / oda sıcaklığı: bilinmediği için
#: iki uç (``hrma.stability.advice`` ile aynı).
CAVITY_TEMPERATURE_RATIOS = (0.5, 1.0)

#: hesap → (zorunlu, pompalıda zorunlu, isteğe bağlı, isteğe bağlı kümeler).
#: Kümenin bir alanı dolduysa öbürleri de zorunludur.
INPUTS = {
    'acoustics': ((), (), ('pressure_amplitude_fraction',), {}),
    'transient': (
        ('line_length_m', 'line_wall_mm', 'ignition_delay_s', 'burn_time_s',
         'oxidizer_dome_volume_m3', 'fuel_dome_volume_m3',
         'oxidizer_valve_start_s', 'fuel_valve_start_s', 'valve_opening_s',
         'valve_closing_s', 'duration_s'),
        ('rotor_inertia_kg_m2', 'shutoff_power_fraction',
         'shutoff_head_ratio', 'starter_flow_ratio', 'starter_duration_s',
         'generator_valve_start_s', 'generator_valve_end_s'),
        ('limit_pressure_bar', 'ambient_pressure_bar',
         'generator_injector_fraction'), {}),
    'throttle': (
        (), (), ('combustion_delay_s', 'minimum_drop_ratio',
                 'coolant_limit_temperature_k', 'pump_head_h0',
                 'pump_head_h1', 'pump_head_h2'),
        {'pump_curve': ('pump_head_h0', 'pump_head_h1', 'pump_head_h2')}),
}
RESTART_GROUPS = {
    'igniter': ('igniter_units',),
    'propellant': ('usable_propellant_kg',),
    'pressurant': (
        'gas_molar_mass', 'tank_gas_temperature_k', 'bottle_volume_m3',
        'bottle_pressure_bar', 'bottle_minimum_pressure_bar',
        'bottle_temperature_k', 'polytropic_exponent'),
    'settling': (
        'settling_thrust_n', 'vehicle_mass_kg', 'liquid_travel_m',
        'settling_isp_s', 'settling_multiple', 'settling_propellant_kg'),
    'chilldown': ('chill_metal_mass_kg', 'chill_specific_heat_j_kg_k',
                  'chill_metal_temperature_k'),
    'soak': (
        'hot_mass_kg', 'hot_specific_heat_j_kg_k', 'hot_temperature_k',
        'node_mass_kg', 'node_specific_heat_j_kg_k', 'node_temperature_k',
        'conductance_w_k', 'node_loss_w_k', 'coast_s'),
}
INPUTS['restart'] = (
    INPUTS['transient'][0], INPUTS['transient'][1],
    INPUTS['transient'][2] + ('burn_duration_s',)
    + tuple(k for g in RESTART_GROUPS.values() for k in g), RESTART_GROUPS)
_LIMITS = ('limit_pressure_bar', 'ambient_pressure_bar')
#: Sıvı dışındaki motorların girdileri (aynı biçim). Burada olmayan (hesap,
#: motor) çifti adlı ret alır.
OTHER_MOTORS = {
    ('transient', 'hybrid'): (
        ('line_length_m', 'line_diameter_mm', 'line_wall_mm',
         'line_drop_bar', 'valve_drop_bar', 'oxidizer_dome_volume_m3',
         'oxidizer_valve_start_s', 'valve_opening_s', 'valve_closing_s',
         'burn_time_s', 'fuel_heating_delay_s', 'duration_s'), (), _LIMITS,
        {}),
    ('transient', 'solid'): (
        ('ignition_lag_s', 'flame_spread_s', 'igniter_flow_kg_s',
         'igniter_duration_s', 'igniter_temperature_k'), (), _LIMITS, {}),
    ('throttle', 'hybrid'): (
        (), (), ('minimum_drop_ratio', 'minimum_oxidizer_flux_kg_m2_s',
                 'mixture_ratio_min', 'mixture_ratio_max'),
        {'mixture_ratio': ('mixture_ratio_min', 'mixture_ratio_max')}),
}
#: Kapsam dışı çiftlerin nedeni.
NOT_COVERED = {
    ('throttle', 'solid'): 'A solid motor has no valve to throttle; its '
    'thrust follows the grain.',
    ('restart', 'solid'): 'A solid motor burns until the grain is gone and '
    'cannot be restarted.',
    ('restart', 'hybrid'): 'After the first burn the hybrid port is larger; '
    'an ignition with the grown port is not modelled.',
}


def inputs_of(analysis, kind):
    """(zorunlu, pompalıda zorunlu, isteğe bağlı, kümeler) ya da ``None``."""
    if kind == 'liquid' or analysis == 'acoustics':
        return INPUTS[analysis]
    return OTHER_MOTORS.get((analysis, kind))


#: Sıfır olabilen girdiler; ötekiler pozitif olmalı. h1 ve h2 işaretlidir.
_MAY_BE_ZERO = {
    'ignition_delay_s', 'burn_time_s', 'oxidizer_dome_volume_m3',
    'fuel_dome_volume_m3', 'oxidizer_valve_start_s', 'fuel_valve_start_s',
    'starter_flow_ratio', 'starter_duration_s', 'generator_valve_start_s',
    'generator_valve_end_s', 'generator_injector_fraction', 'node_loss_w_k',
    'ambient_pressure_bar', 'coast_s', 'line_drop_bar', 'valve_drop_bar',
    'fuel_heating_delay_s', 'ignition_lag_s', 'flame_spread_s',
    'igniter_flow_kg_s', 'igniter_duration_s'}
_SIGNED = {'pump_head_h1', 'pump_head_h2'}
#: Benzetim süresinin üst sınırı [s]: adım sayısı hattın ses süresiyle
#: belirlenir, uzun kayıt yalnız süre ve bellek harcar.
MAX_DURATION_S = 5.0


class Refused(ValueError):
    """Adlı ret: ``code``, HTTP kodu ve ek alanlar."""

    def __init__(self, code, message, http=422, **extra):
        super().__init__(message)
        self.code, self.http, self.extra = code, http, extra

    def body(self):
        return dict({'status': 'error', 'error': self.code,
                     'message': str(self)}, **self.extra)


# ---------------------------------------------------------------------------
# Girdi kapısı
# ---------------------------------------------------------------------------
def _is_number(value):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value))


def _pumped(results):
    feed = results.get('detailed_feed_system')
    return bool(isinstance(feed, dict) and feed.get('turbopump_required'))


def parse(body):
    """Gövde → (hesap, motor tipi, motor yanıtı, temiz girdiler)."""
    if not isinstance(body, dict):
        raise Refused('invalid_request_body', 'A JSON object is required.',
                      400)
    analysis, kind = body.get('analysis'), body.get('motor_type')
    results, raw = body.get('results'), body.get('inputs') or {}
    if analysis not in ANALYSES:
        raise Refused('unknown_analysis', 'analysis must be one of '
                      + ', '.join(ANALYSES) + '.', 400)
    if kind not in MOTORS:
        raise Refused('unknown_motor_type', 'motor_type must be liquid, '
                      'solid or hybrid.', 400)
    if not isinstance(results, dict) or not isinstance(raw, dict):
        raise Refused('invalid_request_body', 'results and inputs must be '
                      'objects.', 400)
    spec = inputs_of(analysis, kind)
    if spec is None:
        raise Refused('motor_class_not_covered',
                      NOT_COVERED[(analysis, kind)], motor_type=kind,
                      analysis=analysis)
    motor = results
    if kind == 'hybrid' and isinstance(results.get('motor'), dict):
        motor = results['motor']
    required, pumped, optional, groups = spec
    if analysis in ('transient', 'restart') and _pumped(motor):
        required = required + pumped
    else:
        optional = optional + pumped
    known = set(required) | set(optional)
    unknown = sorted(set(raw) - known)
    if unknown:
        raise Refused('unknown_inputs', 'Unknown inputs: '
                      + ', '.join(map(str, unknown))[:400], 400,
                      fields=[str(k)[:60] for k in unknown[:20]])
    values = {}
    for name, value in raw.items():
        if value is None or value == '':
            continue
        if not _is_number(value) or (name not in _SIGNED and (
                value < 0 or (value == 0 and name not in _MAY_BE_ZERO))):
            raise Refused('invalid_input', f'{name} must be a finite number'
                          + ('.' if name in _SIGNED else ' >= 0.'
                             if name in _MAY_BE_ZERO else ' > 0.'), 400,
                          field=name)
        values[name] = float(value)
    missing = [k for k in required if k not in values]
    for members in groups.values():
        filled = [k for k in members if k in values]
        if filled and len(filled) < len(members):
            missing += [k for k in members if k not in values]
    if missing:
        raise Refused(
            'missing_inputs', 'The motor result does not contain these '
            'values and they are not assumed: ' + ', '.join(missing) + '.',
            missing=missing)
    if values.get('duration_s', 0.0) > MAX_DURATION_S:
        raise Refused('out_of_range', f'duration_s must not exceed '
                      f'{MAX_DURATION_S:g} s.', field='duration_s')
    if (values.get('generator_valve_end_s', 0.0)
            < values.get('generator_valve_start_s', 0.0)):
        raise Refused('out_of_range', 'The generator valve cannot be fully '
                      'open before it starts to open.',
                      field='generator_valve_end_s')
    return analysis, kind, motor, values


# ---------------------------------------------------------------------------
# Yanma kararsızlığı: motor yanıtı → hrma.stability
# ---------------------------------------------------------------------------
def _warn(code, fallback, severity='warning', **params):
    return {'code': 'warn.stability.' + code, 'severity': severity,
            'params': params, 'fallback': fallback}


def _convergent(points):
    import numpy as np
    p = np.array(points, dtype=float)
    k = int(np.argmin(p[:, 1]))
    return p[:k + 1, 0], p[:k + 1, 1]


def _path(node, *path):
    for key in path:
        node = node.get(key) if isinstance(node, dict) else None
    return node


def _need(node, *path):
    for key in path:
        node = node.get(key) if isinstance(node, dict) else None
    if node is None:
        raise Refused('motor_result_incomplete', 'The motor result lacks '
                      + '.'.join(path) + '; recalculate the motor.',
                      field='.'.join(path))
    return node


def _boiling_k(name):
    if name == 'rp1':
        return _RP1_BOILING_K
    import CoolProp.CoolProp as CP
    from hrma.analysis.engine_restart import FLUIDS
    from hrma.constants import P_SEA_LEVEL_PA
    return (CP.PropsSI('T', 'P', P_SEA_LEVEL_PA, 'Q', 0, FLUIDS[name])
            if name in FLUIDS else None)


def _critical_pressure_pa(name):
    if name == 'rp1':
        from hrma.analysis.regen_cooling import RP1_CRITICAL_PRESSURE_PA
        return RP1_CRITICAL_PRESSURE_PA
    import CoolProp.CoolProp as CP
    from hrma.analysis.engine_restart import FLUIDS
    return CP.PropsSI('Pcrit', FLUIDS[name]) if name in FLUIDS else None


#: Enjektör tipi → (hipergolik değil, hipergolik) bağıntı ailesi ve damla
#: boyu eğrisi (SP-194 §6.3.3 ve Şek. 6.2.2d).
_ELEMENTS = {
    'unlike_impinging': ('impinging_nonhypergolic', 'unlike_hypergolic',
                         'impinging_doublet'),
    'like_impinging': ('nonimpinging_nonhypergolic',
                       'like_on_like_hypergolic', 'impinging_doublet'),
    'showerhead': ('nonimpinging_nonhypergolic', None, 'parallel_jets'),
    'coaxial': ('coaxial_nonhypergolic', None, None),
}


def _correlation(m, nozzle, pc, warnings):
    """Yayımlanmış n ve τ; eşleşme yoksa ``not_evaluated`` ve nedeni."""
    from hrma.stability.n_tau import time_lag_correlation
    inj = m['injector_design']
    kind = inj.get('injector_type') or _need(m, 'injection_system',
                                             'injector_type')
    kind = {'impinging': 'unlike_impinging'}.get(kind, kind)
    hyper = bool((m['feed_system'].get('control_system') or {}).get(
        'propellant_hypergolic'))
    row = _ELEMENTS.get(kind)
    family = row[1 if hyper else 0] if row else None
    if family is None:
        return {'status': 'not_evaluated', 'n': None, 'tau_s': None,
                'family': None, 'basis': (
                    f'No interaction index and time lag are published for '
                    f'the {kind} element with these propellants (NASA '
                    'SP-194 sec. 6.3.3).')}
    if kind == 'coaxial':
        warnings.append(_warn(
            'coaxial_swirl', 'The published coaxial data are for shear '
            'elements; this engine has swirl coaxial elements, so n and tau '
            'are the nearest published case, not a match.'))
    fuel, ox = m['fuel_type'], m['oxidizer_type']
    boil = {'fuel': _boiling_k(fuel), 'ox': _boiling_k(ox)}
    side = 'fuel'
    if None not in boil.values() and boil['ox'] > boil['fuel']:
        side = 'ox'
    # Ceketten gaz çıkan yakıt buharlaşmaz: gecikmeyi sıvı oksitleyici belirler.
    if (((m['injection_system'].get('injector_design_detail') or {}).get(
            'fuel_state_at_injector')) or {}).get('phase') == 'gas':
        side = 'ox'
    orifice = (inj.get('fuel_orifice_diameter_mm') if side == 'fuel'
               else inj.get('oxidizer_orifice_diameter_mm'))
    if hyper and orifice is not None:
        orifice = 0.5 * (inj['fuel_orifice_diameter_mm']
                         + inj['oxidizer_orifice_diameter_mm'])
    out = time_lag_correlation(
        family, nozzle.entrance_mach, pc,
        orifice / 1e3 if _is_number(orifice) and orifice > 0 else None,
        _critical_pressure_pa(fuel if side == 'fuel' else ox))
    return dict(out, controlling_side=side, element=kind)


def _droplets(m, nozzle, lc, pc, rho, mu, sound, warnings):
    """(yanma dağılımları, sürükleme işlevi, girdi özeti) ya da (None, None)."""
    from hrma.stability import droplet_drag as dd
    from hrma.stability import vaporization_lag as vl
    inj = m['injector_design']
    kind = inj.get('injector_type')
    element = (_ELEMENTS.get(kind) or (None, None, None))[2]
    names = {'fuel': m['fuel_type'], 'ox': m['oxidizer_type']}
    spray = ((m['injection_system'].get('injector_design_detail') or {})
             .get('atomization') or {})
    exit_k = (m.get('thermal_protection') or {}).get(
        'coolant_exit_temperature')
    regen = str(m.get('cooling_type', '')).lower() == 'regenerative'
    reduced = {
        'fuel': (min(exit_k / RP1_CRITICAL_TEMPERATURE_K, 0.99)
                 if regen and _is_number(exit_k) else None),
        'ox': LOX_TEMPERATURE_K / LOX_CRITICAL_TEMPERATURE_K}
    of = m['mixture_ratio']
    share = {'fuel': 1.0 / (1.0 + of)}
    share['ox'] = 1.0 - share['fuel']
    velocity = {'fuel': inj.get('fuel_injection_velocity_m_s'),
                'ox': inj.get('ox_injection_velocity_m_s')}
    density = {'fuel': m.get('fuel_density'), 'ox': m.get('oxidizer_density')}
    orifice = {'fuel': inj.get('fuel_orifice_diameter_mm'),
               'ox': inj.get('oxidizer_orifice_diameter_mm')}
    size, gap = {}, []
    for side, name in names.items():
        smd = spray.get('smd_%s_um' % side)
        fitted = (dd.priem_heidmann_drop_diameter(orifice[side] / 1e3,
                                                  element)
                  if element and _is_number(orifice[side]) else None)
        if name not in _VAPOR_CURVE:
            gap.append(name)
        elif not (_is_number(smd) and fitted and _is_number(velocity[side])
                  and _is_number(density[side]) and reduced[side]):
            gap.append(name)
        else:
            size[side] = sorted((smd * 1e-6, fitted))
    if gap:
        warnings.append(_warn(
            'droplet_curve_missing', 'No droplet evaporation curve or drop '
            'size applies to: ' + ', '.join(gap) + '. Droplet damping is '
            'left out and combustion is bounded by two limits (all at the '
            'injector, or spread over the whole length).', propellants=gap))
        return None, None, None
    profiles, drag, burned = [], {}, []
    for i in (0, 1):
        prof, end = vl.vaporization_profile(
            [dict(mass_fraction=share[s], propellant=_VAPOR_CURVE[names[s]],
                  reduced_temperature=reduced[s],
                  drop_diameter_m=size[s][i],
                  injection_velocity_m_s=velocity[s])
             for s in ('fuel', 'ox')], lc, nozzle.contraction_ratio, pc)
        profiles.append(prof)
        burned.append(end)
        drag[id(prof)] = [dd.DropletDrag(
            [dd.DropletStream(s, share[s], size[s][i], velocity[s],
                              density[s]) for s in ('fuel', 'ox')],
            prof, rho, mu, nozzle.entrance_mach * sound)]
    return profiles, (lambda p: drag[id(p)]), {
        'drop_diameter_m': size, 'evaporated_at_chamber_end': burned}


def _liquid_case(m, warnings):
    import numpy as np
    from hrma.analysis.acoustic_modes import sound_speed
    from hrma.analysis.liquid_spray import gas_transport
    from hrma.constants import R_UNIVERSAL
    from hrma.stability.nozzle_admittance import SampledNozzle
    g, tc = _need(m, 'gamma'), _need(m, 'chamber_temperature')
    mw = _need(m, 'molecular_weight')
    rc = _need(m, 'chamber_diameter_mm') / 2e3
    lc = _need(m, 'chamber_length_mm') / 1e3
    pc = _need(m, 'chamber_pressure') * 1e5
    a = sound_speed(g, R_UNIVERSAL / mw, tc)
    x, r = _convergent(_need(m, 'nozzle_contour', 'points'))
    nozzle = SampledNozzle(x, r, g)
    rho = g * pc / a ** 2
    cor = _correlation(m, nozzle, pc, warnings)
    profiles, drag, drops = _droplets(
        m, nozzle, lc, pc, rho, gas_transport(tc, mw, g)['mu'], a, warnings)
    contour = (np.concatenate(([0.0], lc + x)), np.concatenate(([rc], r)))
    return dict(radius=rc, length=lc, nozzle=nozzle, sound=a, gamma=g,
                correlation=cor, contour=contour, pc=pc, rho=rho,
                profiles=profiles, drag=drag, drops=drops)


#: Deliği dairesel olan (hattı iki yarıçapla çizilebilen) taneler.
_ROUND_PORT_GRAINS = ('bates', 'cylindrical', 'tubular')


def _solid_case(m, warnings):
    import numpy as np
    from hrma.stability.nozzle_admittance import SampledNozzle
    from hrma.stability.n_tau import CombustionProfile
    eq = _need(m, 'acoustic_modes', 'equivalent_cavity')
    x, r = _convergent(_need(m, 'nozzle_contour', 'points'))
    g, a = _need(m, 'gamma'), _need(m, 'acoustic_modes', 'sound_speed_m_s')
    nozzle = SampledNozzle(x, r, g, entrance_radius_m=eq['diameter_m'] / 2)
    geo, contour = m.get('motor_geometry') or {}, None
    port = geo.get('port_diameter_initial')
    hat = _path(m, 'acoustic_modes', 'first_tangential_mode', 'cavity',
                'contour_m')
    if hat:
        # 3.1.0 (B29): çözücünün yayımladığı boşluk (çizilen yalıtımlı arka
        # yüz). Kart ile sonuç ekranı aynı hattı ve aynı 1T/1L'yi okur.
        contour = tuple(np.asarray(hat, dtype=float).T)
    elif m.get('grain_type') in _ROUND_PORT_GRAINS and _is_number(port):
        rp, rk = port / 2, r[0]
        lg, top = geo['grain_length'], geo['chamber_length']
        contour = (np.concatenate(([0.0, lg, lg + 0.1 * (rk - rp)],
                                   top + x)),
                   np.concatenate(([rp, rp, rk], r)))
    else:
        warnings.append(_warn(
            'contour_not_built', 'The grain port is not a round hole, so the '
            'real cavity outline is not solved; the cylinder values are the '
            'equivalent-cavity table of the motor result.',
            grain_type=m.get('grain_type')))
    return dict(radius=eq['diameter_m'] / 2, length=eq['length_m'],
                nozzle=nozzle, sound=a, gamma=g, correlation=None,
                contour=contour, pc=_need(m, 'chamber_pressure') * 1e5,
                profiles=[CombustionProfile.linear(1.0)], drag=None,
                drops=None)


def _published_solid_modes(m, table):
    """Katıda 1T ve 1L satırına çözücünün yayımladığı boşluk frekansı."""
    for label, name in (('1T', 'first_tangential_mode'),
                        ('1L', 'first_longitudinal_mode')):
        f = _path(m, 'acoustic_modes', name, 'frequency_hz')
        for row in table['modes']:
            if row['label'] == label and _is_number(f):
                row['contour_frequency_hz'] = float(f)


def _hybrid_case(m, warnings):
    import numpy as np
    from hrma.stability.nozzle_admittance import SampledNozzle
    eq = _need(m, 'acoustic_modes', 'equivalent_cavity')
    x, r = _convergent(_need(m, 'nozzle_contour', 'points'))
    g, a = _need(m, 'gamma'), _need(m, 'acoustic_modes', 'sound_speed_m_s')
    nozzle = SampledNozzle(x, r, g, entrance_radius_m=eq['diameter_m'] / 2)
    contour = None
    if m.get('port_count') == 1 and (m.get('grain_design') or {}).get(
            'grain_type') != 'port_layout':
        rp, rk = m['port_diameter_initial'] / 2, m['chamber_diameter'] / 2
        l1, l3 = m['pre_chamber_length'], m['post_chamber_length']
        top, e = m['chamber_length'], 0.1 * (rk - rp)
        contour = (np.concatenate(([0.0, l1, l1 + e, top - l3 - e, top - l3],
                                   top + x)),
                   np.concatenate(([rk, rk, rp, rp, rk], r)))
    else:
        warnings.append(_warn(
            'contour_not_built', 'With several ports the cavity is not a '
            'body of revolution, so the real outline is not solved.',
            port_count=m.get('port_count')))
    return dict(radius=eq['diameter_m'] / 2, length=eq['length_m'],
                nozzle=nozzle, sound=a, gamma=g, correlation=None,
                contour=contour, pc=_need(m, 'chamber_pressure') * 1e5,
                profiles=None, drag=None, drops=None)


def _particle_damping(m, modes):
    """Katıda yoğun faz parçacıklarının kip başına sönümü (bant: çap)."""
    import numpy as np
    from types import SimpleNamespace
    from hrma.analysis.liquid_spray import gas_transport
    from hrma.analysis.two_phase_loss import (CONDENSED_PHASE_PROPERTIES,
                                              PARTICLE_DIAMETER_BAND_FACTORS)
    from hrma.engines.solid_rocket_engine import SolidRocketEngine
    from hrma.stability.droplet_drag import suspended_particle_damping
    thermo = m.get('thermochemistry') or {}
    y = thermo.get('condensed_mass_fraction_chamber')
    d_um = (m.get('two_phase_loss') or {}).get('particle_diameter_um')
    mw = thermo.get('molecular_weight_gas_only')
    species = SolidRocketEngine._condensed_species_key(
        SimpleNamespace(propellant_type=m.get('propellant_type')))
    if not (y and d_um and mw and species):
        return {'status': 'not_evaluated', 'rows': [], 'basis': (
            'The combustion products carry no condensed phase, or its '
            'particle size and species are not known for this propellant.')}
    phase = CONDENSED_PHASE_PROPERTIES[species]
    mu = gas_transport(m['chamber_temperature'], mw, m['gamma'])['mu']
    lo, hi = PARTICLE_DIAMETER_BAND_FACTORS
    rows = []
    for mode in modes:
        f = mode['contour_frequency_hz'] or mode['cylinder_frequency_hz']
        q = [suspended_particle_damping(
            f, y, d_um * 1e-6 * k, phase['density_kg_m3'], mu)['growth_1_s']
            for k in np.geomspace(lo, hi, 9)]
        rows.append({'label': mode['label'], 'frequency_hz': f,
                     'growth_min_1_s': min(q), 'growth_max_1_s': max(q)})
    return {'status': 'ok', 'rows': rows, 'species': species,
            'particle_diameter_um': d_um, 'diameter_band_factors': [lo, hi],
            'condensed_mass_fraction': y,
            'density_kg_m3': phase['density_kg_m3'],
            'density_verified': phase['density_verified'],
            'basis': ('Drag damping of particles of one size (Temkin & '
                      'Dobbins 1966, paper not read); the band is the '
                      'particle diameter times 0.5 to 2.')}


def _dampers(case, table, amplitude_fraction):
    """En çok dikkat isteyen enine kip için oyuk ve bölme ölçüsü."""
    from hrma.analysis.acoustic_modes import transverse_root
    from hrma.stability import dampers as dp
    side = [q for q in table['modes'] if q['azimuthal_m']
            or q['radial_nodes']]
    graded = [q for q in side if q['growth_rate_nominal_max_1_s'] is not None]
    target = (max(graded, key=lambda q: q['growth_rate_nominal_max_1_s'])
              if graded else side[0])
    f = target['contour_frequency_hz'] or target['cylinder_frequency_hz']
    a, rc, lc, pc = (case['sound'], case['radius'], case['length'],
                     case['pc'])
    depth = [dp.size_quarter_wave(f, a * math.sqrt(t))
             for t in CAVITY_TEMPERATURE_RATIOS]
    out = {'target_mode': target['label'], 'target_frequency_hz': f,
           'cavity_depth_m': depth,
           'cavity_temperature_ratios': list(CAVITY_TEMPERATURE_RATIOS),
           'open_area': {'status': 'not_evaluated', 'basis': (
               'The open area follows from the growth rate to cancel, and '
               'that was not calculated for this motor.')},
           'baffle': dp.baffle_layout(2 * rc, f, a),
           'not_modelled': dict(dp.DAMPERS_NOT_MODELLED),
           'source': 'NASA SP-194 sec. 8.3, NASA SP-8113 (1974)'}
    if not graded:
        return out
    s = transverse_root(target['azimuthal_m'], target['radial_nodes'])
    rho = case['gamma'] * pc / a ** 2
    face = math.pi * rc ** 2
    per_area = []
    for ratio, d in zip(CAVITY_TEMPERATURE_RATIOS, depth):
        for gamma_r in dp.QUARTER_WAVE_GAMMA_RANGE:
            slot = dp.Resonator(1e-4, 1e-4, d, 0.0, rho / ratio,
                                a * math.sqrt(ratio), gamma_r)
            y = slot.specific_admittance(f, amplitude_fraction * pc, rho * a)
            per_area.append(dp.aperture_growth_1_s(
                rc, lc, a, target['azimuthal_m'], s, target['axial_j'],
                y.real, 1.0))
    need = {}
    for name, growth in (
            ('nominal', target['growth_rate_nominal_max_1_s']),
            ('scatter', target['growth_rate_max_1_s'])):
        q = [dp.required_open_area(growth, k) for k in per_area]
        need[name] = {'growth_to_cancel_1_s': growth,
                      'open_area_m2': [min(q), max(q)],
                      'open_area_over_face': [min(q) / face, max(q) / face]}
    out['open_area'] = dict(
        need, status='ok', pressure_amplitude_pa=amplitude_fraction * pc,
        pressure_amplitude_fraction=amplitude_fraction, basis=(
            'Quarter-wave slots at the injector end of the wall, tuned to '
            'the mode; the range covers cavity gas at 0.5 to 1 times the '
            'chamber temperature and the measured resistance coefficients '
            '0.3 to 0.6 (NASA SP-8113 p. 94).'))
    return out


def _criteria(kind, m, case, dampers):
    """Deneyim ölçütleri; ürünün yayımladığı oran yeniden hesaplanmaz."""
    from hrma.stability.empirical_criteria import compartment_frequency_rule
    rows = []
    acoustic = (m.get('acoustic_modes') if kind != 'liquid' else (
        (m.get('combustion_analysis') or {}).get('stability_analysis')
        or {}).get('acoustic_modes')) or {}
    rule = (acoustic.get('stability_report') or {}).get('chug') or {}
    ratio = rule.get('injector_dp_ratio')
    limit = rule.get('recommended_min_ratio')
    if kind != 'solid':
        known = _is_number(ratio) and _is_number(limit)
        rows.append({
            'criterion': 'injector_drop_ratio',
            'status': 'ok' if known else 'not_evaluated',
            'value': ratio, 'value_unit': None, 'threshold': limit,
            'satisfied': ratio >= limit if known else None,
            'source': 'motor_result', 'source_status': 'motor_result',
            'basis': 'Read from the motor result; not recalculated here.'})
    b = dampers['baffle']
    if kind == 'liquid' and b['status'] == 'ok':
        rows.append(compartment_frequency_rule(b['compartment_width_m'],
                                               case['sound']))
        lo, hi = b['compartment_width_band_m']
        rows.append({
            'criterion': 'baffle_compartment_width', 'status': 'ok',
            'value': b['compartment_width_m'], 'value_unit': 'm',
            'threshold': [lo, hi],
            'satisfied': lo < b['compartment_width_m'] < hi,
            'source': b['source'], 'source_status': 'verified',
            'basis': b['basis']})
        rows.append({
            'criterion': 'baffle_diameter_rule', 'status': 'ok',
            'value': b['diameter_over_blades_minus_2_in'],
            'value_unit': 'in', 'threshold': 5.0,
            'satisfied': b['diameter_rule_satisfied'],
            'source': 'NASA SP-8113 (1974) p. 13',
            'source_status': 'verified',
            'basis': 'Chamber diameter divided by (blades - 2).'})
    # Hewitt ölçütü: asıl belge okunana dek değeri yayımlanmaz (karar 22 Ara)
    if kind == 'liquid':
        rows.append({
            'criterion': 'hewitt_d_over_v', 'status': 'withheld',
            'value': None, 'threshold': None, 'satisfied': None,
            'source': 'AIAA 2008-5113', 'source_status': 'secondary_only',
            'basis': 'The primary document has not been read; no value is '
                     'published.'})
    return rows


def _low_frequency(kind, m):
    """Motor yanıtının düşük frekans satırları; burada HESAPLANMAZ."""
    if kind == 'liquid':
        block = (m.get('combustion_analysis') or {}).get(
            'stability_analysis') or {}
        names = ('chug_loop',)
    else:
        block = m.get('combustion_stability') or {}
        names = ('bulk_mode',) if kind == 'solid' else ('lfi', 'chug_loop')
    return [{'mechanism': n, 'source': 'motor_result',
             **{k: block[n].get(k) for k in (
                 'frequency_hz', 'growth_rate_1_s', 'verdict')}}
            for n in names if isinstance(block.get(n), dict)]


def acoustics(kind, m, values, progress=None):
    """Kip tablosu, bant, harita eğrileri, öneri. ``motor`` sözlüğünden."""
    from hrma.stability.advice import stability_advice
    from hrma.stability.n_tau import _MODE_SET, assess_high_frequency
    warnings = []
    case = {'liquid': _liquid_case, 'solid': _solid_case,
            'hybrid': _hybrid_case}[kind](m, warnings)
    total = len(_MODE_SET) * len(case['profiles'] or (0, 1)) * 2

    def tick(done, label):
        if progress is not None:
            progress('modes', done, total, {'mode': label})
    if progress is not None:
        progress('modes', 0, total, {'mode': _MODE_SET[0][0]})
    table = assess_high_frequency(
        case['radius'], case['length'], case['nozzle'], case['sound'],
        case['gamma'], case['correlation'], contour=case['contour'],
        theory='finite_mach', profiles=case['profiles'],
        droplet_drag=case['drag'], keep_curves=True, progress=tick)
    if kind == 'solid':
        _published_solid_modes(m, table)
    particle = _particle_damping(m, table['modes']) if kind == 'solid' \
        else None
    rows = [{'kip': q['label'], 'f_hz': q['frequency_hz'],
             'sonum_1_s': [q['growth_min_1_s'], q['growth_max_1_s']]}
            for q in (particle or {}).get('rows', [])
            if q['label'] in ('1L', '1T')]
    advice = stability_advice(table, kind, case['sound'],
                              2 * case['radius'], particle=rows or None)
    dampers = _dampers(case, table,
                       values.get('pressure_amplitude_fraction', 0.10))
    return dict(
        table, analysis='acoustics', motor_type=kind,
        warnings=warnings + table['warnings'], advice=advice,
        confidence=advice['confidence'], dampers=dampers,
        gas_density_kg_m3=case['gamma'] * case['pc'] / case['sound'] ** 2,
        particle_damping=particle, droplets=case['drops'],
        criteria=_criteria(kind, m, case, dampers),
        low_frequency=_low_frequency(kind, m),
        chamber={'radius_m': case['radius'], 'length_m': case['length'],
                 'contraction_ratio': float(
                     case['nozzle'].contraction_ratio),
                 'contour_solved': case['contour'] is not None},
        not_validated=(
            'Growth rates were compared with NASA SP-194 curves (neutral '
            'index within 20%, one time lag of five outside), never with a '
            'hot-fire test of this kind of engine.'))


# ---------------------------------------------------------------------------
# Geçici rejim: motor yanıtı + girdiler → hrma.analysis
# ---------------------------------------------------------------------------
def _limit_pressure(m, values):
    """Oda sınır basıncı [Pa] ve kaynağı; yoksa (None, 'none').

    Sıvıda yapının tasarım basıncı (MDP). Katının ``mdp_bar``ı yanmanın kendi
    tepesidir, pay içermez; orada deneme (proof) basıncı alınır. Hibrit
    yanıtı oda için sınır basıncı yayımlamıyor.
    """
    if 'limit_pressure_bar' in values:
        return values['limit_pressure_bar'] * 1e5, 'input'
    proof = ((m.get('safety_analysis') or {}).get('pressure_safety')
             or {}).get('proof_pressure_bar')
    if _is_number(proof):
        return proof * 1e5, 'motor_proof'
    mdp = ((m.get('structural_analysis') or {}).get('design_requirements')
           or {}).get('mdp_bar')
    return (mdp * 1e5, 'motor_mdp') if _is_number(mdp) else (None, 'none')


def _start_inputs(m, v, mode):
    """Uç girdileri → ``liquid_engine`` girdileri."""
    from hrma.analysis.engine_transient import ramp
    out = {k: v[k] for k in (
        'line_length_m', 'line_wall_mm', 'ignition_delay_s', 'burn_time_s',
        'oxidizer_dome_volume_m3', 'fuel_dome_volume_m3')}
    if mode == 'start':
        for side in ('oxidizer', 'fuel'):
            t0 = v[side + '_valve_start_s']
            out[side + '_valve_s'] = (t0, t0 + v['valve_opening_s'])
    else:
        t0 = shutdown_signal_s(v)
        out['oxidizer_valve_s'] = out['fuel_valve_s'] = (
            t0, t0 + v['valve_closing_s'])
    if 'ambient_pressure_bar' in v:
        out['ambient_pressure_Pa'] = v['ambient_pressure_bar'] * 1e5
    if _pumped(m):
        for k in ('rotor_inertia_kg_m2', 'shutoff_power_fraction',
                  'shutoff_head_ratio', 'generator_injector_fraction'):
            if k in v:
                out[k] = v[k]
        if mode == 'start':
            level, end = v['starter_flow_ratio'], v['starter_duration_s']
            out['starter'] = lambda t: level if t < end else 0.0
            out['generator_valve'] = ramp(v['generator_valve_start_s'],
                                          v['generator_valve_end_s'])
    return out


def _hybrid_inputs(m, v, mode):
    """Uç girdileri → ``hybrid_engine`` girdileri."""
    out = {k: v[k] for k in (
        'line_length_m', 'line_diameter_mm', 'line_wall_mm',
        'oxidizer_dome_volume_m3', 'burn_time_s')}
    out.update(line_drop_Pa=v['line_drop_bar'] * 1e5,
               valve_drop_Pa=v['valve_drop_bar'] * 1e5,
               ignition_delay_s=v['fuel_heating_delay_s'],
               oxidizer=(m.get('oxidizer_inlet_state') or {}).get(
                   'oxidizer') or 'n2o')
    t0 = v['oxidizer_valve_start_s'] if mode == 'start' else \
        shutdown_signal_s(v)
    out['oxidizer_valve_s'] = (t0, t0 + v[
        'valve_opening_s' if mode == 'start' else 'valve_closing_s'])
    if 'ambient_pressure_bar' in v:
        out['ambient_pressure_Pa'] = v['ambient_pressure_bar'] * 1e5
    return out


def shutdown_signal_s(values):
    """Kapanış kaydının başındaki kararlı süre: vana kapanış süresinin yarısı."""
    return 0.5 * values['valve_closing_s']


def simulate(m, v, mode, progress=None, kind='liquid'):
    """Başlatma ya da kapanış; modülün kendi sözlüğü (dizi ve nesneleriyle)."""
    from hrma.analysis import engine_transient as et
    engine = (et.hybrid_engine(m, _hybrid_inputs(m, v, mode), mode=mode)
              if kind == 'hybrid' else
              et.liquid_engine(m, _start_inputs(m, v, mode), mode=mode))
    if engine['status'] != 'ok':
        raise Refused('missing_inputs', engine['basis'],
                      missing=engine['missing'])
    length = (v['duration_s'] if mode == 'start' else
              shutdown_signal_s(v) + v['valve_closing_s'] + v['duration_s'])
    limit, _ = _limit_pressure(m, v)
    if progress is not None:
        chamber, last = engine['chamber'], [0]
        accept = chamber.accept

        def counted(flow, d, t, dt, link_flow):
            accept(flow, d, t, dt, link_flow)
            ms = int(1e3 * t)
            if ms > last[0]:
                last[0] = ms
                progress(mode, min(ms, int(1e3 * length)),
                         int(1e3 * length))
        chamber.accept = counted
        progress(mode, 0, int(1e3 * length))
    out = et.simulate_liquid(
        engine['network'], duration_s=length, thrust=engine['thrust'],
        design_pressure_Pa=engine['design_pressure_Pa'],
        limit_pressure_Pa=limit, reaches_min=4,
        **({} if mode == 'start' else {
            'initial': engine['initial'],
            'shutdown_signal_s': shutdown_signal_s(v)}))
    out['warnings'] = engine.get('warnings', []) + out['warnings']
    return out


def simulate_solid_start(m, v):
    """Katı motorun ateşlenmesi; ateşleyici debisi verilen sürede sabit."""
    from hrma.analysis import engine_transient as et
    limit, _ = _limit_pressure(m, v)
    given = {'ignition_lag_s': v['ignition_lag_s'],
             'flame_spread_s': v['flame_spread_s'],
             'igniter_temperature_K': v['igniter_temperature_k'],
             'igniter_flow_kg_s': lambda t: (
                 v['igniter_flow_kg_s'] if t < v['igniter_duration_s']
                 else 0.0), 'limit_pressure_Pa': limit}
    if 'ambient_pressure_bar' in v:
        given['ambient_pressure_Pa'] = v['ambient_pressure_bar'] * 1e5
    return et.solid_engine(m, given)


def thin(columns, key, limit=MAX_SERIES):
    """Aynı uzunlukta diziler → en çok ``limit`` nokta; ``key`` dizisinin her
    aralıktaki en küçük ve en büyük noktası kalır."""
    import numpy as np
    n = len(columns[key])
    if n <= limit:
        return {k: np.asarray(v) for k, v in columns.items()}
    keep = {0, n - 1}
    step = int(math.ceil(n / (limit / 3)))
    y = np.asarray(columns[key])
    for a in range(0, n, step):
        part = y[a:a + step]
        keep |= {a, a + int(np.argmin(part)), a + int(np.argmax(part))}
    index = np.array(sorted(keep))
    return {k: np.asarray(v)[index] for k, v in columns.items()}


_SCALARS = ('status', 'basis', 'ignition_time_s', 'peak_pressure_pa',
            'peak_time_s', 'overshoot_fraction', 'time_to_10_percent_s',
            'time_to_90_percent_s', 'final_pressure_pa', 'closure',
            'hard_start', 'peak_pressure_bound', 'charge_at_ignition',
            'priming_time_s', 'reverse_flow_s', 'tail_off',
            'manifold_residual_kg', 'residence_time_s', 'warnings',
            'gas_basis', 'source')


def _published(r):
    """Modül sonucu → yayımlanan blok (nesneler çıkar, dizi seyrelir)."""
    out = {k: r.get(k) for k in _SCALARS}
    if r['status'] != 'ok':
        return out
    out.update(thin({'t_s': r['t_s'],
                     'chamber_pressure_pa': r['chamber_pressure_pa'],
                     'thrust_n': r['thrust_n']}, 'chamber_pressure_pa'))
    if r.get('rotor'):
        q = r['rotor']
        out['rotor'] = thin({'t_s': q['t_s'],
                             'speed_ratio': q['speed_ratio']}, 'speed_ratio')
        out['rotor']['final_speed_ratio'] = float(q['speed_ratio'][-1])
    return out


_TRANSIENT_CHECKED = {
    'liquid': (
        'The start was compared with one RL10 start (chamber pressure '
        'within 5% at 3 s, driven by the measured feed pressures). The '
        'RL10 shutdown did not match: 50% pressure 25 ms late, 10% '
        'pressure 89 ms late, impulse 48% high. Use the shutdown '
        'impulse as an order of magnitude only.'),
    'hybrid': (
        'No hybrid start or shutdown test was compared. The steady end '
        'state equals the motor result; the path to it is not validated.'),
    'solid': (
        'No solid ignition test was compared. The steady end state equals '
        'the start of the thrust curve; the path to it is not validated.')}


def transient(kind, m, values, progress=None):
    """Ateşleme ve (katı dışında) kapanış."""
    from hrma.analysis import engine_transient as et
    if kind == 'solid':
        if progress is not None:
            progress('ignition')
        start, stop = simulate_solid_start(m, values), None
        design = m['thrust_curve']['pressure'][0] * 1e5
    else:
        start = simulate(m, values, 'start', progress, kind)
        stop = simulate(m, values, 'shutdown', progress, kind)
        design = m['chamber_pressure'] * 1e5
    limit, source = _limit_pressure(m, values)
    failed = [r for r in (start, stop)
              if r is not None and r['status'] != 'ok']
    return {
        'analysis': 'transient', 'motor_type': kind,
        'status': 'not_evaluated' if failed else 'ok',
        'design_pressure_pa': design,
        # %90 basınca varmayan kayıtta tepe, başlatmanın tepesi değildir
        'start_complete': start.get('time_to_90_percent_s') is not None,
        'limit_pressure_pa': limit, 'limit_pressure_source': source,
        'start_transient': _published(start),
        'shutdown_transient': None if stop is None else dict(
            _published(stop), shutdown_signal_s=shutdown_signal_s(values)),
        'warnings': [], 'not_modelled': dict(et.NOT_MODELLED),
        'confidence': 'low', 'not_validated': _TRANSIENT_CHECKED[kind]}


def hybrid_throttle_engine(m, values, ambient_pa):
    """Hibrit yanıtı → ``hybrid_throttle`` girdisi."""
    from hrma.constants import g0
    flow = m['mdot_ox'] + m['mdot_f']
    # V310 G3: port düzeni olan motorda akış alanı düzenin kendisidir.
    layout = (m.get('grain_design') or {}).get('port_layout') or {}
    out = dict(
        oxidizer_flow_kg_s=m['mdot_ox'], fuel_flow_kg_s=m['mdot_f'],
        exponent=m['of_shift']['regulated']['regression_exponent_n'],
        port_area_m2=layout.get('flow_area_initial_m2')
        or math.pi / 4 * m['port_diameter_initial'] ** 2
        * m['port_count'], chamber_pressure_Pa=m['chamber_pressure'] * 1e5,
        throat_area_m2=m['throat_area'], gamma=m['gamma'],
        area_ratio=m['expansion_ratio'], ambient_pressure_Pa=ambient_pa,
        thrust_N=m['thrust'] if ambient_pa else flow * g0 * m['vacuum_isp'],
        injector_drop_Pa=m['injector_design'][
            'injection_pressure_drop_bar'] * 1e5,
        minimum_drop_ratio=values.get('minimum_drop_ratio'),
        minimum_oxidizer_flux_kg_m2s=values.get(
            'minimum_oxidizer_flux_kg_m2_s'))
    if 'mixture_ratio_min' in values:
        out['mixture_ratio_range'] = (values['mixture_ratio_min'],
                                      values['mixture_ratio_max'])
    return out


def _throttle_hybrid(m, values, progress):
    from hrma.analysis import throttling as th
    from hrma.constants import P_SEA_LEVEL_PA
    out = {}
    for i, (name, pa) in enumerate((('sea_level', P_SEA_LEVEL_PA),
                                    ('vacuum', 0.0))):
        if progress is not None:
            progress('throttle', i, 2)
        out[name] = th.hybrid_throttle(hybrid_throttle_engine(m, values, pa))
    if progress is not None:
        progress('throttle', 2, 2)
    return {
        'analysis': 'throttle', 'motor_type': 'hybrid', 'status':
        'ok' if any(b['status'] == 'ok' for b in out.values())
        else 'not_evaluated', **out, 'low_frequency_limits': None,
        'combustion_delay_s': None, 'combustion_delay_source': 'none',
        'motor_result_check': [], 'warnings': [],
        'not_modelled': dict(th.NOT_MODELLED), 'confidence': 'low',
        'not_validated': (
            'No throttled hybrid firing was compared. Only the oxidizer is '
            'throttled; the characteristic velocity is held constant while '
            'the mixture ratio shifts.')}


def throttle(kind, m, values, progress=None):
    """Kısma sınırları: deniz seviyesi ve vakum; ürünün hükmüyle kıyas."""
    from hrma.analysis import throttling as th
    from hrma.constants import P_SEA_LEVEL_PA
    if kind == 'hybrid':
        return _throttle_hybrid(m, values, progress)
    v = dict(values)
    loop = (((m.get('combustion_analysis') or {}).get('stability_analysis')
             or {}).get('chug_loop') or {})
    delay, delay_source = v.get('combustion_delay_s'), 'input'
    if delay is None:
        delay, delay_source = loop.get('tau_s'), 'motor_result'
    if delay is None:
        delay_source = 'none'
    given = {'combustion_delay_s': delay,
             'minimum_drop_ratio': v.get('minimum_drop_ratio'),
             'coolant_limit_temperature_K':
                 v.get('coolant_limit_temperature_k')}
    if 'pump_head_h0' in v:
        given['pump_head_shape'] = (v['pump_head_h0'], v['pump_head_h1'],
                                    v['pump_head_h2'])
    out, places = {}, (('sea_level', P_SEA_LEVEL_PA), ('vacuum', 0.0))
    for i, (name, pa) in enumerate(places):
        if progress is not None:
            progress('throttle', i, len(places))
        engine = th.liquid_throttle_input(
            m, dict(given, ambient_pressure_Pa=pa))
        # deney bandı yalnız debiye bağlı: bir kez (vakumda) çözülür
        out[name] = th.liquid_throttle(engine,
                                       low_frequency_band=name == 'vacuum')
    if progress is not None:
        progress('throttle', len(places), len(places))
    # Sonuç ekranındaki kısma haritasıyla aynı model, aynı noktalar
    checks = []
    if delay is not None:
        iso = dict(th.liquid_throttle_input(m, given),
                   chamber_model='isothermal')
        points = ((m.get('throttle_map') or {}).get('points') or [])
        fractions = [p['throttle_fraction'] for p in points]
        if fractions:
            mine = th.liquid_throttle(iso, fractions=fractions,
                                      low_frequency_band=False)['points']
            checks = [{'flow_fraction': p['throttle_fraction'],
                       'motor_result': p.get('chug_loop_verdict'),
                       'isothermal_stable': q.get('low_frequency_stable')}
                      for p, q in zip(points, mine)]
    return {
        'analysis': 'throttle', 'motor_type': kind, 'status':
        'ok' if any(b['status'] == 'ok' for b in out.values())
        else 'not_evaluated',
        **out, 'low_frequency_limits': out['vacuum'].get(
            'low_frequency_limits'),
        'combustion_delay_s': delay, 'combustion_delay_source': delay_source,
        'motor_result_check': checks, 'warnings': [],
        'not_modelled': dict(th.NOT_MODELLED), 'confidence': 'low',
        'not_validated': (
            'The low-frequency limit was compared with eight chugging '
            'boundaries of NASA TN D-5303; the measured injector drop was '
            '0.61 to 1.46 times the calculated one, so the limit is not '
            'always on the safe side. No deep-throttling engine was '
            'compared.')}


def restart(kind, m, values, progress=None):
    """Yeniden ateşleme koşulu ve bütçesi; kayıplar kendi benzetiminden."""
    from hrma.analysis import engine_restart as er
    from hrma.analysis.engine_transient import main_chamber_flow
    v = values
    start = simulate(m, v, 'start', progress)
    stop = simulate(m, v, 'shutdown', progress)
    if progress is not None:
        progress('budget')
    isp = main_chamber_flow(m)[1]
    loss = er.transient_losses(start=start, shutdown=stop,
                               shutdown_signal_s=shutdown_signal_s(v),
                               specific_impulse_s=isp)
    burn_s = v.get('burn_duration_s', m['burn_time'])
    burn = {'propellant_kg': m['total_mass_flow'] * burn_s}
    if loss['status'] == 'ok':
        burn.update(start_loss_kg=loss['start_loss_kg']
                    + loss['dome_fill_kg'],
                    shutdown_loss_kg=loss['shutdown_loss_kg'])
    has = {g: keys[0] in v for g, keys in RESTART_GROUPS.items()}
    tank = m['detailed_feed_system']['tank_pressure_bar'] * 1e5
    ox, fuel = m['oxidizer_type'], m['fuel_type']
    args = {}
    if has['igniter']:
        args['igniter'] = {'units': int(v['igniter_units'])}
    if has['propellant']:
        args['propellant'] = {'usable_kg': v['usable_propellant_kg']}
    if has['settling']:
        args['settling'] = dict(
            thrust_N=v['settling_thrust_n'],
            vehicle_mass_kg=v['vehicle_mass_kg'],
            liquid_travel_m=v['liquid_travel_m'],
            specific_impulse_s=v['settling_isp_s'],
            settling_multiple=v['settling_multiple'],
            available_kg=v['settling_propellant_kg'])
    if has['pressurant']:
        volume = (m['oxidizer_flow'] / m['oxidizer_density']
                  + m['fuel_flow'] / m['fuel_density']) * burn_s
        args['pressurant'] = dict(
            tank_pressure_Pa=tank, expelled_volume_m3=volume,
            tank_gas_temperature_K=v['tank_gas_temperature_k'],
            gas_molar_mass=v['gas_molar_mass'],
            bottle_volume_m3=v['bottle_volume_m3'],
            bottle_pressure_Pa=v['bottle_pressure_bar'] * 1e5,
            bottle_temperature_K=v['bottle_temperature_k'],
            minimum_bottle_pressure_Pa=v['bottle_minimum_pressure_bar']
            * 1e5, polytropic_exponent=v['polytropic_exponent'])
    if has['soak']:
        args['soak'] = dict(
            hot_mass_kg=v['hot_mass_kg'],
            hot_specific_heat=v['hot_specific_heat_j_kg_k'],
            hot_temperature_K=v['hot_temperature_k'],
            node_mass_kg=v['node_mass_kg'],
            node_specific_heat=v['node_specific_heat_j_kg_k'],
            node_temperature_K=v['node_temperature_k'],
            conductance_W_K=v['conductance_w_k'],
            node_loss_W_K=v['node_loss_w_k'], coast_s=v['coast_s'])
        args['feed'] = [{'fluid': q, 'pressure_Pa': tank}
                        for q in (ox, fuel) if q in er.FLUIDS]
    warnings = []
    if has['chilldown']:
        # Yalnız kriyojenik itici metali soğutur; giriş, 1 atm'de kaynama
        cold = [q for q in (ox, fuel) if q in er.FLUIDS
                and _boiling_k(q)
                < v['chill_metal_temperature_k']]
        if cold:
            args['chilldown'] = [dict(
                fluid=q, pressure_Pa=tank, inlet_temperature_K=_boiling_k(q),
                metal_mass_kg=v['chill_metal_mass_kg'],
                metal_specific_heat=v['chill_specific_heat_j_kg_k'],
                metal_temperature_K=v['chill_metal_temperature_k'])
                for q in cold]
        else:
            warnings.append(_warn(
                'no_cryogenic', 'Neither propellant boils below the metal '
                'temperature, so no chilldown propellant is spent.', 'info'))
    budget = er.restart_budget(burn=burn, **args)
    soak = budget.get('soak_back') or {}
    if soak.get('status') == 'ok':
        budget['soak_back'] = dict(soak, **thin(
            {k: soak[k] for k in ('t_s', 'hot_temperature_k',
                                  'node_temperature_k')},
            'node_temperature_k', 400))
        if not math.isfinite(soak['node_peak_time_s']):
            budget['soak_back']['node_peak_time_s'] = None
    return {
        'analysis': 'restart', 'motor_type': kind,
        'status': budget['status'], 'basis': budget.get('basis'),
        # boşsa neden: başlatma %90 basınca varmadı ya da kaynak girilmedi
        'reason': (None if budget['status'] == 'ok' else 'start_incomplete'
                   if loss['status'] != 'ok' else 'no_resource'),
        'restart_budget': budget, 'losses': loss,
        'burn_duration_s': burn_s, 'tank_pressure_pa': tank,
        'hard_start': start['hard_start'],
        'warnings': warnings, 'not_modelled': dict(er.NOT_MODELLED),
        'confidence': 'low',
        'not_validated': (
            'No restart test was compared with this budget. It adds up '
            'supplied resources; it does not prove that the engine can be '
            'restarted.')}


RUNNERS = {'acoustics': acoustics, 'transient': transient,
           'throttle': throttle, 'restart': restart}


# ---------------------------------------------------------------------------
# İş süreci
# ---------------------------------------------------------------------------
def _clean(value):
    """NaN ve sonsuz JSON'da yer almaz: ``None``."""
    if hasattr(value, 'tolist'):
        value = value.tolist()
    if isinstance(value, dict):
        return {str(k): _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def compute(analysis, kind, motor, values, progress=None):
    """Tek hesap; yayımlanan gövde (kimliksiz)."""
    out = _clean(RUNNERS[analysis](kind, motor, values, progress))
    out['inputs'] = dict(values)
    return out


def run_job(analysis, motor_type, motor, values, source_identity=None,
            progress=None):
    """İŞ SÜRECİNDE: hesap + kimlik."""
    from hrma.utils import result_identity
    if progress is not None:
        progress('load')
    try:
        result = compute(analysis, motor_type, motor, values, progress)
    except Refused as exc:
        return {'http_status': exc.http, 'result': exc.body()}
    except (ValueError, KeyError) as exc:
        name = type(exc).__name__
        return {'http_status': 422, 'result': {
            'status': 'error', 'error': 'calculation_refused',
            'message': (f'The motor result lacks {exc}; recalculate the '
                        'motor.' if name == 'KeyError' else str(exc))}}
    result['source_identity'] = source_identity
    result_identity.attach_identity(
        result, 'stability_' + analysis, {'analysis': analysis,
                                          'inputs': values},
        **({'parent': source_identity} if source_identity else {}))
    return {'http_status': 200, 'result': result}


class _Job:
    def __init__(self, analysis, process, source_identity):
        self.id = secrets.token_hex(12)
        self.analysis, self.process = analysis, process
        self.source_identity = source_identity
        self.created = time.monotonic()

    def finished(self):
        return self.process.state != job_process.STATE_RUNNING


_jobs = {}
_jobs_lock = threading.Lock()


class _Busy(RuntimeError):
    pass


def _start(analysis, kind, motor, values, source_identity):
    with _jobs_lock:
        done = sorted((j for j in _jobs.values() if j.finished()),
                      key=lambda j: j.created)
        for old in done[:max(0, len(done) - MAX_FINISHED)]:
            del _jobs[old.id]
            old.process.cancel()
        if sum(not j.finished() for j in _jobs.values()) >= MAX_RUNNING:
            raise _Busy()
        process = ProcessJob(
            'hrma.api_kararlilik:run_job',
            {'analysis': analysis, 'motor_type': kind, 'motor': motor,
             'values': values, 'source_identity': source_identity},
            timeout_s=TIME_LIMIT_S[analysis],
            memory_limit_bytes=MEMORY_LIMIT_BYTES, threads=2)
        job = _Job(analysis, process, source_identity)
        _jobs[job.id] = job
    return job


def _find(job_id):
    with _jobs_lock:
        return _jobs.get(job_id)


def _unknown(job_id):
    return jsonify({'status': 'error', 'error': 'unknown_stability_job',
                    'message': 'Unknown or expired stability job id.',
                    'job_id': str(job_id)[:64]}), 404


def _status(job):
    report = job.process.report()
    return {'status': 'success', 'job_id': job.id, 'analysis': job.analysis,
            'state': report['state'], 'elapsed_s': report['elapsed_s'],
            'time_limit_s': report['timeout_s'],
            'progress': report['progress'], 'message': report['message'],
            'source_identity': job.source_identity}


# ---------------------------------------------------------------------------
# Uçlar
# ---------------------------------------------------------------------------
@api_kararlilik.route(PREFIX + '/capabilities', methods=['GET'])
def capabilities():
    """Hesaplar, kapsadıkları motor sınıfı, girdi adları ve sınırlar."""
    return jsonify({
        'status': 'success', 'max_running': MAX_RUNNING,
        'memory_limit_bytes': MEMORY_LIMIT_BYTES,
        'analyses': {k: {
            'motor_types': [q for q in MOTORS if inputs_of(k, q)],
            'time_limit_s': TIME_LIMIT_S[k],
            'inputs': {q: {
                'required': list(spec[0]),
                'required_with_turbopump': list(spec[1]),
                'optional': list(spec[2]),
                'groups': {g: list(v) for g, v in spec[3].items()}}
                for q in MOTORS for spec in [inputs_of(k, q)] if spec}}
            for k in ANALYSES}})


@api_kararlilik.route(PREFIX, methods=['POST'])
def start_job():
    body = request.get_json(silent=True)
    try:
        analysis, kind, motor, values = parse(body)
    except Refused as exc:
        return jsonify(exc.body()), exc.http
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
    try:
        job = _start(analysis, kind, motor, values, source)
    except _Busy:
        return jsonify({
            'status': 'error', 'error': 'stability_jobs_busy',
            'max_running': MAX_RUNNING,
            'message': ('Two stability or transient runs are already in '
                        'progress. Stop one or wait for it.')}), 503
    except JobProcessError as exc:
        return jsonify({'status': 'error', 'error': exc.code,
                        'message': str(exc)}), 500
    url = f'{PREFIX}/{job.id}'
    return jsonify({'status': 'queued', 'job_id': job.id,
                    'analysis': job.analysis, 'poll_url': url,
                    'cancel_url': url + '/cancel',
                    'result_url': url + '/result',
                    'time_limit_s': TIME_LIMIT_S[analysis]}), 202


@api_kararlilik.route(PREFIX + '/<job_id>', methods=['GET'])
def job_status(job_id):
    job = _find(job_id)
    return _unknown(job_id) if job is None else jsonify(_status(job))


@api_kararlilik.route(PREFIX + '/<job_id>/cancel', methods=['POST'])
def cancel_job(job_id):
    job = _find(job_id)
    if job is None:
        return _unknown(job_id)
    requested = job.process.cancel()
    return jsonify(dict(_status(job), cancel_requested=bool(requested)))


@api_kararlilik.route(PREFIX + '/<job_id>/result', methods=['GET'])
def job_result(job_id):
    job = _find(job_id)
    if job is None:
        return _unknown(job_id)
    if not job.finished():
        return jsonify(dict(_status(job), status='error',
                            error='stability_job_running')), 409
    try:
        answer = job.process.result()
    except JobProcessError as exc:
        return jsonify({'status': 'error', 'error': 'stability_job_' + exc.code,
                        'state': exc.code, 'message': str(exc)}), (
                            409 if exc.code == job_process.STATE_CANCELLED
                            else 500)
    return jsonify(answer['result']), answer['http_status']
