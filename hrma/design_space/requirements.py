"""Gereksinim kümesi: motordan BAĞIMSIZ, fail-closed.

İki giriş biçimi vardır ve ikisi birlikte verilemez:

* **Doğrudan:** ortalama itki, yanma süresi, toplam itki üçlüsünden ikisi
  (üçü verilirse tutarlı olmak zorunda).
* **Görev:** faydalı yük + apoje + araç tanımı. Gereken toplam itki adayın
  kendi Isp'si ve kuru kütlesiyle düzlemsel uçuştan bulunur
  (``hrma.analysis.trajectory_analysis.TrajectoryAnalyzer``).

Eksik alan için varsayılan ATANMAZ; çelişki seçilmez. İkisi de alan adıyla
reddedilir (:class:`RequirementRejected`, ``problems`` listesi 422 gövdesine
aynen konabilir).
"""

import math
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional, Tuple

from scipy.optimize import brentq

from hrma.constants import G_0
from hrma.engines import hybrid_rocket_engine as _hyb
from hrma.engines import liquid_rocket_engine as _liq

from . import config as C

#: Üç motorun da kabul ettiği emniyet katsayısı bandının kesişimi (motorların
#: kendi sabitleri; burada yeni sayı yok).
SAFETY_FACTOR_BAND = (max(_hyb.SAFETY_FACTOR_MIN, _liq.SAFETY_FACTOR_MIN),
                      min(_hyb.SAFETY_FACTOR_MAX, _liq.SAFETY_FACTOR_MAX))

#: İtici aileleri: gereksinimde kullanılan ad → (motor sınıfı, motorun kendi
#: anahtarları). ``any`` hepsini açar.
PROPELLANTS = {
    'n2o/htpb': ('hybrid', ('n2o', 'htpb')),
    'n2o/paraffin': ('hybrid', ('n2o', 'paraffin')),
    'n2o/pe': ('hybrid', ('n2o', 'pe')),
    'n2o/pmma': ('hybrid', ('n2o', 'pmma')),
    'n2o/abs': ('hybrid', ('n2o', 'abs')),
    'apcp': ('solid', ('apcp',)),
    'apcp_nonaluminized': ('solid', ('apcp_nonaluminized',)),
    'kndx': ('solid', ('kndx',)),
    'knsb': ('solid', ('knsb',)),
    'knsu': ('solid', ('knsu',)),
    'lox/rp1': ('liquid', ('lox', 'rp1')),
    'lox/methane': ('liquid', ('lox', 'methane')),
    'lox/lh2': ('liquid', ('lox', 'lh2')),
    'lox/ethanol': ('liquid', ('lox', 'ethanol')),
    'n2o4/mmh': ('liquid', ('n2o4', 'mmh')),
    'n2o4/udmh': ('liquid', ('n2o4', 'udmh')),
}

DIRECT_FIELDS = ('thrust_n', 'burn_time_s', 'total_impulse_ns')
MISSION_FIELDS = ('payload_kg', 'apogee_m', 'airframe_dry_mass_kg',
                  'body_diameter_m', 'drag_coefficient',
                  'launch_elevation_deg', 'launch_altitude_m',
                  'rail_length_m', 'min_liftoff_thrust_to_weight',
                  'max_liftoff_thrust_to_weight')
LIMIT_FIELDS = ('max_outer_diameter_m', 'max_length_m', 'max_dry_mass_kg',
                'max_loaded_mass_kg')
COMMON_FIELDS = ('ambient_pressure_bar', 'safety_factor', 'motor_classes',
                 'propellants')
OPTIONAL_FIELDS = ('liquid_combustion_efficiency_pct',
                   'accept_not_evaluated', 'name')
ALL_FIELDS = frozenset(DIRECT_FIELDS + LIMIT_FIELDS + COMMON_FIELDS
                       + OPTIONAL_FIELDS + ('mission',))

#: Görev alanlarının geçerlilik aralıkları. Apoje üst sınırı: düzlemsel
#: çözücü dönmeyen Dünya üstünde dik/yatık sondaj uçuşu çözer, yörünge değil.
MISSION_BANDS = {
    'payload_kg': (0.0, 1.0e5), 'apogee_m': (100.0, 2.0e5),
    'airframe_dry_mass_kg': (0.0, 1.0e6), 'body_diameter_m': (0.01, 20.0),
    'drag_coefficient': (0.0, 2.0), 'launch_elevation_deg': (45.0, 90.0),
    'launch_altitude_m': (-500.0, 9000.0), 'rail_length_m': (0.0, 100.0),
    'min_liftoff_thrust_to_weight': (1.05, 50.0),
    'max_liftoff_thrust_to_weight': (1.05, 50.0),
}


class RequirementRejected(ValueError):
    """Gereksinim kabul edilmedi; ``problems`` alan adlarını taşır."""

    def __init__(self, problems: List[Dict[str, Any]]):
        self.problems = problems
        super().__init__('; '.join(
            f"{p['field']}: {p['reason']}" for p in problems))


@dataclass(frozen=True)
class Mission:
    """Görev. Kalkış itki/ağırlığı bir ARALIKTIR: hangi değerin seçileceği
    tasarım kararıdır (kısa yanan katı motor ile uzun yanan sıvı motor aynı
    görevi farklı itkiyle yapar), adayın değişkenidir."""
    payload_kg: float
    apogee_m: float
    airframe_dry_mass_kg: float
    body_diameter_m: float
    drag_coefficient: float
    launch_elevation_deg: float
    launch_altitude_m: float
    rail_length_m: float
    min_liftoff_thrust_to_weight: float
    max_liftoff_thrust_to_weight: float


@dataclass(frozen=True)
class RequirementSet:
    thrust_n: Optional[float]
    burn_time_s: Optional[float]
    total_impulse_ns: Optional[float]
    mission: Optional[Mission]
    ambient_pressure_bar: float
    safety_factor: float
    motor_classes: Tuple[str, ...]
    propellants: Tuple[str, ...]
    max_outer_diameter_m: Optional[float] = None
    max_length_m: Optional[float] = None
    max_dry_mass_kg: Optional[float] = None
    max_loaded_mass_kg: Optional[float] = None
    liquid_combustion_efficiency_pct: Optional[float] = None
    accept_not_evaluated: Tuple[str, ...] = ()
    derived: Tuple[str, ...] = ()
    name: str = ''

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        for k in ('motor_classes', 'propellants', 'accept_not_evaluated',
                  'derived'):
            d[k] = list(d[k])
        return d

    def propellants_of(self, motor_class: str) -> List[Tuple[str, Tuple[str, ...]]]:
        """Bu sınıfta izin verilen iticiler: [(ad, motor anahtarları)]."""
        return [(ad, PROPELLANTS[ad][1]) for ad in self.propellants
                if PROPELLANTS[ad][0] == motor_class]


def _number(data, field, lo, hi, problems, *, required, lo_open=False):
    raw = data.get(field)
    if raw is None or raw == '':
        if required:
            problems.append({'field': field, 'reason': 'missing_required',
                             'message': f"'{field}' is required; no default "
                                        f"is assumed."})
        return None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        problems.append({'field': field, 'reason': 'not_a_number',
                         'value': str(raw)[:60]})
        return None
    v = float(raw)
    if not math.isfinite(v) or v < lo or v > hi or (lo_open and v <= lo):
        problems.append({'field': field, 'reason': 'out_of_band', 'value': v
                         if math.isfinite(v) else str(raw), 'band': [lo, hi]})
        return None
    return v


def _names(data, field, valid, problems):
    raw = data.get(field)
    if raw is None or raw == '' or raw == [] or raw == ():
        problems.append({'field': field, 'reason': 'missing_required',
                         'message': f"'{field}' is required: a list, or 'any'."})
        return ()
    if raw == 'any':
        return tuple(valid)
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (list, tuple)):
        problems.append({'field': field, 'reason': 'not_a_list'})
        return ()
    bad = [str(x)[:60] for x in raw if x not in valid]
    if bad:
        problems.append({'field': field, 'reason': 'unknown_value',
                         'value': bad, 'accepted': list(valid)})
        return ()
    return tuple(x for x in valid if x in raw)


def _parse_direct(data, problems):
    f = _number(data, 'thrust_n', 0.0, 1.0e8, problems, required=False,
                lo_open=True)
    t = _number(data, 'burn_time_s', 0.0, 1.0e4, problems, required=False,
                lo_open=True)
    i = _number(data, 'total_impulse_ns', 0.0, C.MAX_TOTAL_IMPULSE_NS,
                problems, required=False, lo_open=True)
    given = [k for k in DIRECT_FIELDS if data.get(k) not in (None, '')]
    if any(p['field'] in DIRECT_FIELDS for p in problems):
        return None, None, None, ()
    if len(given) < 2:
        for k in DIRECT_FIELDS:
            if k not in given:
                problems.append({
                    'field': k, 'reason': 'missing_required',
                    'message': 'two of thrust_n, burn_time_s and '
                               'total_impulse_ns are required (or a mission '
                               'block); no default is assumed.'})
        return None, None, None, ()
    if len(given) == 3:
        if abs(f * t / i - 1.0) > C.REQUIREMENT_CONSISTENCY_REL_TOL:
            problems.append({
                'field': 'total_impulse_ns', 'reason': 'contradicts',
                'value': i, 'conflicts_with': ['thrust_n', 'burn_time_s'],
                'message': f'thrust_n x burn_time_s = {f * t:g} N s but '
                           f'total_impulse_ns = {i:g} N s; HRMA does not '
                           f'choose which one is meant.'})
        return f, t, i, ()
    if i is None:
        return f, t, f * t, ('total_impulse_ns',)
    if t is None:
        return f, i / f, i, ('burn_time_s',)
    return i / t, t, i, ('thrust_n',)


def _form_band_problems(f, t, classes):
    """Seçilen sınıfın motor formu bu itkiyi ya da süreyi kabul ediyor mu?

    Hibrit adayda ikisi de forma aynen yazılır. Formun reddettiği değer
    aranırsa bulunan "uygun" motor açılamaz (1 N ve 1000 s dakikalarca
    aranıyordu). Bant formunkidir (``CANONICAL_LIMITS``); burada sayı yazılmaz.
    """
    if 'hybrid' not in (classes or ()):
        return []
    from hrma.validation.motor_validation import CANONICAL_LIMITS
    out = []
    for alan, ad, v in (('thrust_n', 'thrust', f),
                        ('burn_time_s', 'burn_time', t)):
        lo, hi = CANONICAL_LIMITS[ad]['min'], CANONICAL_LIMITS[ad]['max']
        if v is not None and not lo <= v <= hi:
            out.append({'field': alan, 'reason': 'out_of_band', 'value': v,
                        'band': [lo, hi], 'motor_class': 'hybrid',
                        'message': f"the hybrid motor form accepts {alan} "
                                   f'from {lo:g} to {hi:g}; change the value '
                                   f'or leave hybrid out of motor_classes.'})
    return out


def _parse_mission(raw, problems):
    if not isinstance(raw, dict):
        problems.append({'field': 'mission', 'reason': 'not_an_object'})
        return None
    yerel: List[Dict[str, Any]] = []
    for k in raw:
        if k not in MISSION_FIELDS:
            yerel.append({'field': k, 'reason': 'unknown_field'})
    v = {k: _number(raw, k, *MISSION_BANDS[k], yerel, required=True)
         for k in MISSION_FIELDS}
    for p in yerel:
        p['field'] = 'mission.' + p['field']
    problems.extend(yerel)
    if yerel:
        return None
    if v['apogee_m'] <= v['launch_altitude_m']:
        problems.append({
            'field': 'mission.apogee_m', 'reason': 'contradicts',
            'conflicts_with': ['mission.launch_altitude_m'],
            'message': 'the target apogee (above mean sea level) is not above '
                       'the launch site.'})
        return None
    if v['min_liftoff_thrust_to_weight'] > v['max_liftoff_thrust_to_weight']:
        problems.append({
            'field': 'mission.min_liftoff_thrust_to_weight',
            'reason': 'contradicts',
            'conflicts_with': ['mission.max_liftoff_thrust_to_weight']})
        return None
    return Mission(**v)


def parse_requirements(data: Dict[str, Any]) -> RequirementSet:
    """Ham sözlük → :class:`RequirementSet`; her sorun adıyla reddedilir."""
    if not isinstance(data, dict):
        raise RequirementRejected([{'field': '(root)',
                                    'reason': 'not_an_object'}])
    problems: List[Dict[str, Any]] = []
    for k in data:
        if k not in ALL_FIELDS:
            problems.append({'field': str(k)[:60], 'reason': 'unknown_field'})

    direct_given = [k for k in DIRECT_FIELDS if data.get(k) not in (None, '')]
    mission = None
    f = t = i = None
    derived: Tuple[str, ...] = ()
    if data.get('mission') not in (None, ''):
        if direct_given:
            problems.append({
                'field': 'mission', 'reason': 'contradicts',
                'conflicts_with': direct_given,
                'message': 'a mission block and a direct thrust / impulse '
                           'requirement cannot be given together: the mission '
                           'determines the total impulse.'})
        mission = _parse_mission(data['mission'], problems)
    else:
        f, t, i, derived = _parse_direct(data, problems)

    pa = _number(data, 'ambient_pressure_bar', *C.AMBIENT_PRESSURE_BAND_BAR,
                 problems, required=True)
    sf = _number(data, 'safety_factor', *SAFETY_FACTOR_BAND, problems,
                 required=True)
    classes = _names(data, 'motor_classes', C.MOTOR_CLASSES, problems)
    props = _names(data, 'propellants', tuple(PROPELLANTS), problems)
    problems += _form_band_problems(f, t, classes)
    limits = {k: _number(data, k, 0.0, 1.0e6, problems, required=False,
                         lo_open=True) for k in LIMIT_FIELDS}

    if data.get('propellants') != 'any' and classes and props:
        for c in classes:
            if not any(PROPELLANTS[p][0] == c for p in props):
                problems.append({
                    'field': 'propellants', 'reason': 'contradicts',
                    'conflicts_with': ['motor_classes'],
                    'message': f"no permitted propellant belongs to the "
                               f"requested motor class '{c}'."})
        for p in props:
            if PROPELLANTS[p][0] not in classes:
                problems.append({
                    'field': 'motor_classes', 'reason': 'contradicts',
                    'conflicts_with': ['propellants'],
                    'message': f"propellant '{p}' belongs to the "
                               f"{PROPELLANTS[p][0]} class, which is not in "
                               f"motor_classes."})
    if data.get('propellants') == 'any':
        props = tuple(p for p in props if PROPELLANTS[p][0] in classes)

    d_max, d_dry, d_loaded = (limits['max_outer_diameter_m'],
                              limits['max_dry_mass_kg'],
                              limits['max_loaded_mass_kg'])
    if d_dry is not None and d_loaded is not None and d_dry > d_loaded:
        problems.append({
            'field': 'max_dry_mass_kg', 'reason': 'contradicts',
            'conflicts_with': ['max_loaded_mass_kg'],
            'message': 'the dry mass limit is above the loaded mass limit.'})
    if mission is not None and d_max is not None \
            and mission.body_diameter_m > d_max:
        problems.append({
            'field': 'mission.body_diameter_m', 'reason': 'contradicts',
            'conflicts_with': ['max_outer_diameter_m'],
            'message': 'the vehicle body is wider than the outer diameter '
                       'limit.'})

    eta = _number(data, 'liquid_combustion_efficiency_pct', 50.0, 100.0,
                  problems, required='liquid' in classes)
    waive = data.get('accept_not_evaluated') or ()
    if isinstance(waive, str):
        waive = (waive,)
    if not isinstance(waive, (list, tuple)):
        problems.append({'field': 'accept_not_evaluated',
                         'reason': 'not_a_list'})
        waive = ()
    else:
        from .constraints import CONSTRAINT_NAMES
        bad = [str(x)[:60] for x in waive if x not in CONSTRAINT_NAMES]
        if bad:
            problems.append({'field': 'accept_not_evaluated',
                             'reason': 'unknown_value', 'value': bad,
                             'accepted': sorted(CONSTRAINT_NAMES)})

    if problems:
        raise RequirementRejected(problems)
    return RequirementSet(
        thrust_n=f, burn_time_s=t, total_impulse_ns=i, mission=mission,
        ambient_pressure_bar=pa, safety_factor=sf, motor_classes=classes,
        propellants=props, liquid_combustion_efficiency_pct=eta,
        accept_not_evaluated=tuple(waive), derived=derived,
        name=str(data.get('name') or '')[:120], **limits)


# --- Düzlemsel uçuş ---------------------------------------------------------

def fly(mission: Mission, vehicle: Dict[str, float],
        thrust_curve: Optional[Dict[str, List[float]]] = None
        ) -> Dict[str, Any]:
    """Adayı düzlemsel çözücüyle uçurur, apojeyi döndürür.

    ``vehicle``: ``thrust_n``, ``burn_time_s``, ``total_impulse_ns``,
    ``propellant_burned_kg``, ``dead_mass_kg`` (motor kuru + tank + yanmayan
    itici), ``diameter_m``, ``nozzle_exit_area_m2``,
    ``thrust_reference_pressure_pa``. Fizik deponun kendi
    ``TrajectoryAnalyzer``ıdır; burada yalnız giriş kurulur.
    """
    from hrma.analysis.trajectory_analysis import TrajectoryAnalyzer
    ta = TrajectoryAnalyzer()
    d = max(mission.body_diameter_m, vehicle['diameter_m'])
    ta.set_vehicle_parameters(
        mass_dry=(mission.payload_kg + mission.airframe_dry_mass_kg
                  + vehicle['dead_mass_kg']),
        diameter=d, drag_coefficient=mission.drag_coefficient)
    if vehicle.get('nozzle_exit_area_m2') is not None:
        ta.set_nozzle_exit(vehicle['nozzle_exit_area_m2'],
                           vehicle['thrust_reference_pressure_pa'])
    if thrust_curve:
        ta.set_thrust_curve(thrust_curve)
    r = ta.calculate_trajectory(
        {'thrust': vehicle['thrust_n'], 'burn_time': vehicle['burn_time_s'],
         'total_impulse': vehicle['total_impulse_ns'],
         'propellant_mass_total': vehicle['propellant_burned_kg']},
        {'launch_angle': mission.launch_elevation_deg,
         'launch_altitude': mission.launch_altitude_m,
         'rail_length': mission.rail_length_m})
    durum = r['flight_status']
    m = r['performance']['trajectory_metrics']
    ok = bool(durum.get('apogee_reached')) and bool(durum.get('lifted_off'))
    return {
        'status': 'ok' if ok else 'not_evaluated',
        'reason': None if ok else str(durum.get('phase_end_reasons')),
        'apogee_m': float(m['max_altitude']) if ok else None,
        'max_velocity_m_s': float(m['max_velocity']) if ok else None,
        'max_load_factor_g': float(m['max_load_factor_g']) if ok else None,
        'body_diameter_m': d,
        'basis': 'planar flight, hrma.analysis.trajectory_analysis.'
                 'TrajectoryAnalyzer (thrust corrected for ambient pressure, '
                 'Mach-dependent drag, launch rail)'}


def scaled_vehicle(vehicle: Dict[str, float], impulse_ns: float,
                   mission: Mission, thrust_to_weight: float
                   ) -> Dict[str, float]:
    """Motoru toplam itkiyle ölçekler (kütle oranları ve Isp sabit).

    Yalnız gereken itkinin KESTİRİMİNDE kullanılır; sonuç gerçek motorla
    yeniden boyutlandırılıp uçurulur. İtki, kalkış ağırlığının verilen
    itki/ağırlık katıdır.
    """
    k = impulse_ns / vehicle['total_impulse_ns']
    mp = vehicle['propellant_burned_kg'] * k
    dead = vehicle['dead_mass_kg'] * k
    m0 = mission.payload_kg + mission.airframe_dry_mass_kg + dead + mp
    f = thrust_to_weight * m0 * G_0
    ae = vehicle.get('nozzle_exit_area_m2')
    return dict(
        vehicle, thrust_n=f, burn_time_s=impulse_ns / f,
        total_impulse_ns=impulse_ns, propellant_burned_kg=mp,
        dead_mass_kg=dead,
        diameter_m=vehicle['diameter_m'] * k ** (1.0 / 3.0),
        nozzle_exit_area_m2=(None if ae is None else
                             ae * f / vehicle['thrust_n']))


def required_impulse(mission: Mission, vehicle: Dict[str, float],
                     thrust_to_weight: float,
                     apogee_target_m: Optional[float] = None,
                     start_ns: Optional[float] = None
                     ) -> Dict[str, Any]:
    """Bu kütle oranı ve Isp ile hedef apojeye çıkan toplam itki [N·s].

    Apoje toplam itkiyle artar; kök önce katlayarak kuşatılır, sonra log
    uzayında ikiye bölünür. Kütle oranı yetmiyorsa (itki büyüdükçe apoje
    doyar) ya da motor aracın ``MISSION_MAX_PROPULSION_RATIO`` katını aşıyorsa
    ``not_converged`` döner, sayı uydurulmaz.
    """
    hedef = mission.apogee_m if apogee_target_m is None else apogee_target_m

    def h(i_ns):
        r = fly(mission, scaled_vehicle(vehicle, i_ns, mission,
                                        thrust_to_weight))
        return r['apogee_m'] if r['apogee_m'] is not None else 0.0

    # ``start_ns``: önceki çözüm; verilirse dar adımla kuşatılır.
    lo = hi = float(start_ns or vehicle['total_impulse_ns'])
    kat = 1.1 if start_ns else 2.0
    h_lo = h_hi = h(lo)
    for _ in range(40):
        if h_lo <= hedef:
            break
        hi, h_hi = lo, h_lo
        lo /= kat
        h_lo = h(lo)
    tavan = (C.MISSION_MAX_PROPULSION_RATIO
             * (mission.payload_kg + mission.airframe_dry_mass_kg)
             / (vehicle['propellant_burned_kg'] + vehicle['dead_mass_kg'])
             * float(vehicle['total_impulse_ns']))
    while h_hi < hedef and hi < tavan:
        lo, h_lo = hi, h_hi
        hi = min(kat * hi, tavan)
        h_hi = h(hi)
    if not (h_lo <= hedef <= h_hi):
        return {'status': 'not_converged', 'total_impulse_ns': None,
                'reason': 'the target apogee is out of reach in a single '
                          'stage with the mass fraction and Isp of this '
                          f'candidate: {h_hi:.0f} m with a propulsion system '
                          f'{C.MISSION_MAX_PROPULSION_RATIO:g} times the '
                          'payload plus airframe mass',
                'apogee_limit_m': h_hi}
    if hi > lo:
        x = brentq(lambda y: h(math.exp(y)) - hedef, math.log(lo),
                   math.log(hi), xtol=C.IMPULSE_ROOT_LOG_TOL, rtol=1e-12)
        lo = hi = math.exp(x)
    return {'status': 'ok', 'total_impulse_ns': math.sqrt(lo * hi),
            'reason': None}
