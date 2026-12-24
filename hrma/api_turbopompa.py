# -*- coding: utf-8 -*-
"""Turbopompa ve besleme hattı tasarımı (Flask Blueprint). Uç öneki: ``/api/turbopump-design``.

Uçlar:
  POST /api/turbopump-design                    → pompalar, türbin, mil, hat kesiti
  POST /api/turbopump-design/jobs               → 202; ek olarak hattın yolu,
                                                  gerilmesi ve doğal frekansı
  GET  /api/turbopump-design/jobs/<id>          → durum, gerçek sayaç
  POST /api/turbopump-design/jobs/<id>/cancel   → süreç öldürülür
  GET  /api/turbopump-design/jobs/<id>/result   → aynı şema, hat koşuları dolu

Gövde: ``{'motor_data': <motor yanıtı>, 'motor_type', 'mount': {...}}``.
``mount`` tam motor CAD'inin ``mount`` sözlüğüdür (``assembly_feed.FEED_INPUTS``
+ ``gimbal_range``): aynı girdi aynı parçayı verir.

TEK KAYNAK. Pompa birimi ``turbopump_layout.size_turbopump_unit`` ile, hat
``part_feed_lines.design_line`` ve ``assembly_feed.size_extra_groups`` ile
kurulur; CAD de bunları çağırır. Bu dosya sayı üretmez, birim çevirip adlandırır.

İş neden var: hattın yolu motorun parça planını, frekansı ise vana ve süzgecin
katıdan ölçülen kütlesini ister (~20 s). ``weigh_solids: true`` pompaların
bütün katılarını da kurup tartar (birkaç dakika). Pompa hesabı saniyenin
altındadır ve iş istemez.
"""

import json
import logging
import os
import secrets
import shutil
import tempfile
import threading
import time

from flask import Blueprint, jsonify, request

from hrma.utils import job_process
from hrma.utils.job_process import JobProcessError, ProcessJob

api_turbopompa = Blueprint('api_turbopompa', __name__)

PREFIX = '/api/turbopump-design'
SCHEMA = 'hrma-turbopump-design/1'
#: İşin sınırları: hat ~20 s; iki pompanın katıları yük altında birim başına
#: 60–120 s (C8 ölçümü), pay bırakıldı.
TIME_LIMIT_S = 1200.0
MEMORY_LIMIT_BYTES = 6 * 1024 ** 3
MAX_RUNNING = 1
MAX_FINISHED = 4
#: Gimbal açısı verilmediğinde ``design_line``a geçirilen açı. Yalnız açıdan
#: BAĞIMSIZ alanlar (cidar, basınç, malzeme) okunur; körük yayımlanmaz.
_ANGLE_PLACEHOLDER_DEG = 1.0
#: Hattın çizilmesi için kullanıcının vermesi gereken alanlar.
ROUTE_INPUTS = ('gimbal_range', 'gimbal_actuator_arm_mm', 'gimbal_material',
                'line_load_factor_g')
SIDES = ('fuel', 'ox')
_MM = 1e3


class DesignRefused(ValueError):
    """Tasarım bu motor için yok: makine kodu, alanlar, cümle."""

    def __init__(self, code, message, fields=(), status=422):
        super().__init__(message)
        self.code, self.fields, self.status = code, list(fields), status

    def body(self):
        return {'status': 'rejected', 'error': self.code,
                'message': str(self), 'fields': self.fields}


# ---------------------------------------------------------------------------
# Bloklar: modül çıktısı → birimli, adlı alanlar
# ---------------------------------------------------------------------------
def _path(d, yol):
    for k in yol.split('.'):
        d = d.get(k) if isinstance(d, dict) else None
    return d


def _mm(v):
    return None if v is None else v * _MM


def _missing(reason_code, basis, fields=()):
    return {'status': 'not_evaluated', 'reason_code': reason_code,
            'basis': basis, 'fields': list(fields)}


def _materials(source, chosen):
    """Rol → malzeme ve nereden geldiği. ``typical``: motor vermiyor."""
    out = []
    for role, key in chosen.items():
        src = source[role]
        out.append({'role': role, 'material': key,
                    'origin': 'engine' if 'field' in src else 'typical',
                    'field': src.get('field'),
                    'substituted': 'note' in src})
    return out


def _speeds(motor_data, side, sized):
    """Motorun yayımladığı devir ⟷ tasarımın kullandığı devir.

    ``flight_practice_rpm``: aynı pompa uçmuş pompaların ortanca emme payıyla
    (NASA SP-8107 Tablo II) çalışsa seçilecek devir; motorun emme özgül devri
    değişmeden tutulur. Motor tank basıncını bu yükle hız yükü kuralının
    büyüğüne göre seçer; yük belirleyiciyse iki devir aynıdır.
    """
    from hrma.analysis.turbopump_layout import PUMPS
    from hrma.analysis import turbopump_sizing as ts
    name = PUMPS[side][0]
    out = {'engine_rpm': _path(motor_data,
                               f'feed_system.turbopump.{name}.rpm'),
           'design_rpm': sized['shaft_speed']['selected_rpm'],
           'suction_limit_rpm': sized['shaft_speed']['suction_limited_max_rpm'],
           'flight_practice_rpm': None, 'flight_practice_npsh_m': None}
    klass = _path(motor_data, 'detailed_feed_system.npsh_tank_sizing.per_pump.'
                  f'{name}.velocity_head_class')
    if klass in ts.NPSH_FLIGHT_MIN_FT:
        npsh = ts.npsh_flight_practice_m(klass)
        out['flight_practice_npsh_m'] = npsh
        out['flight_practice_rpm'] = (
            sized['npsh']['suction_specific_speed_required_us']
            * ts.m_to_ft(npsh) ** 0.75
            / ts.m3s_to_gpm(sized['pump']['volumetric_flow_m3_s']) ** 0.5)
        out['flight_practice_source'] = ts.NPSH_FLIGHT_SOURCE
    return out


def _critical(built, speed_rpm):
    c = (built['rotor'] or built['drawn_rotor'])['critical_speed']
    return {'status': 'ok', 'operating_rpm': speed_rpm,
            # 'upper': dişli kütlesi yok, gerçek devir daha düşüktür
            'bound': c.get('bound', 'estimate'),
            'bound_reason': c.get('bound_reason'),
            'first_rpm': c['critical_speeds_rpm'][0],
            'second_rpm': c['critical_speeds_rpm'][1],
            'first_gyroscopic_rpm': c.get('first_critical_gyroscopic_rpm'),
            'rigid_support_rpm': c['rigid_support_critical_rpm'],
            'bearing_support': c['bearing_support'],
            'bearing_stiffness_n_m': c['bearing_stiffness_N_m'],
            'verdict': c['verdict']['status'],
            'separation_required': c['verdict']['separation_required'],
            'basis': c['_basis'], 'source': c['verdict']['_basis']}


def _pump(motor_data, side, built):
    from hrma.analysis.turbopump_layout import PUMPS
    from hrma.export.assembly_feed import unit_boxes
    name = PUMPS[side][0]
    sized = _path(motor_data, f'detailed_feed_system.turbopump_sizing.{name}')
    pub = _path(motor_data, f'feed_system.turbopump.{name}')
    p, u = built['pump'], built['unit']
    imp, ind, blade = p['impeller'], p['inducer'], p['impeller']['blade']
    speeds = _speeds(motor_data, side, sized)
    rpm = speeds['design_rpm']
    boxes = unit_boxes(u)
    lo = [min(b[0][i] for b in boxes) for i in range(3)]
    hi = [max(b[1][i] for b in boxes) for i in range(3)]
    leak = u['shaft_seal_leakage']
    clear = u['clearances_mm']
    bearing = u['bearing']
    dn = _bearing_dn(built, rpm)
    chosen = {r: k for r, k in _chosen_materials(u, built)}
    return {
        'status': 'ok', 'side': side, 'speeds': speeds,
        'stage_count': p['stage_count'],
        'mass_flow_kg_s': pub['flow_rate'], 'head_m': pub['head'],
        'stage_head_m': sized['pump']['stage_head_m'],
        'power_kw': pub['power'],
        'discharge_pressure_bar': built['discharge_pressure_bar'],
        'efficiency': pub['efficiency'],
        'efficiency_published': {k: p['efficiency_info'].get(k) for k in (
            'status', 'minimum', 'median', 'maximum', 'count')},
        'specific_speed_us': imp['specific_speed_stage_us'],
        'impeller': {
            'diameter_mm': _mm(imp['exit']['diameter_m']),
            'eye_diameter_mm': _mm(imp['eye']['tip_diameter_m']),
            'exit_width_mm': _mm(imp['exit']['width_m']),
            'tip_speed_m_s': imp['exit']['tip_speed_m_s'],
            'blade_count': blade['count_used'],
            'angle_inlet_tip_deg': blade['angle_inlet_tip_deg'],
            'angle_inlet_mean_deg': blade['angle_inlet_mean_deg'],
            'angle_inlet_hub_deg': blade['angle_inlet_hub_deg'],
            'angle_exit_deg': blade['angle_exit_deg'],
            'wrap_angle_deg': blade['wrap_angle_deg'],
            'thickness_inlet_mm': _mm(blade['thickness_inlet_m']),
            'thickness_exit_mm': _mm(blade['thickness_exit_m']),
            'thickness_castable_min_mm': _mm(
                blade['thickness_castable_min_m']),
            # çıkış dönmesinin sonsuz kanat değerine oranı: başın istediği
            # ve iki kayma modelinin verebildiği en büyük
            'whirl_ratio_required': imp['slip']['implied_by_required_head'],
            'whirl_ratio_reachable': max(imp['slip']['stodola'],
                                         imp['slip']['nasa_sp8109_eq17']),
            'findings': [{'field': q['field'], 'status': q['status'],
                          'message': q['message']}
                         for q in imp['validity']]},
        'inducer': None if not ind else {
            'tip_diameter_mm': _mm(ind['inlet']['tip_diameter_m']),
            'hub_diameter_mm': _mm(ind['inlet']['hub_diameter_m']),
            'blade_count': ind['blade_count'],
            'blade_angle_tip_deg': ind['inlet']['blade_angle_tip_deg'],
            'length_mm': _mm(ind['axial_length_m']),
            'head_m': ind['head_m']},
        'npsh': {
            'available_m': sized['npsh']['available_m'],
            'required_m': sized['npsh']['required_m'],
            'margin_ratio': sized['npsh']['margin_ratio'],
            'inducer_critical_m': None if not ind else ind['cavitation'][
                'npsh_critical_empirical_m'],
            'inducer_margin_ratio': None if not ind else ind['cavitation'][
                'npsh_margin_ratio'],
            'inducer_status': None if not ind else ind['cavitation'][
                'status']},
        'volute': {
            'outer_diameter_mm': _mm(p['volute']['outer_diameter_m']),
            'throat_diameter_mm': _mm(
                p['volute']['throat_equivalent_diameter_m'])},
        'shaft': {
            'bearing_diameter_mm': _mm(
                built['shaft_sizing']['bearing_bore_m']),
            'pump_seat_diameter_mm': _mm(
                built['shaft_sizing']['pump_seat_diameter_m']),
            'torque_n_m': built['shaft_sizing']['torque_N_m'],
            'governing': built['shaft_sizing']['governing'],
            'bearing_span_mm': u['stations_mm']['bearing_span']},
        'critical_speed': _critical(built, rpm),
        'bearing': dict(dn, bore_mm=bearing['bore_mm'],
                        outer_diameter_mm=bearing['outer_diameter_mm'],
                        width_mm=bearing['width_mm'],
                        source=bearing['source']),
        'seals': {
            'shaft_seal_clearance_um': clear['shaft_seal'] * 1e3,
            'wear_ring_clearance_um': clear['wear_ring_1'] * 1e3,
            'leakage_kg_s': leak.get('leakage_kg_s'),
            'leakage_fraction': leak.get('fraction_of_pump_flow'),
            'leakage_status': leak['status'], 'basis': leak.get('_basis')},
        'mass': _rotating_mass(built),
        'envelope_mm': {'length': hi[0] - lo[0], 'width': hi[1] - lo[1],
                        'height': hi[2] - lo[2]},
        'materials': _materials(built['material_source'], chosen),
        'warnings': [dict(w) for w in u['warnings']],
        'not_modelled': [{'id': n['id'], 'reason': n['reason']}
                         for n in u['not_modelled']],
        'section': _section(u)}


def _chosen_materials(unit, built):
    """Parçaların taşıdığı malzemeler, kaynağı yazılı rollerle."""
    from hrma.analysis.turbopump_layout import PUMP_MATERIAL_RULE
    role_part = {'impeller': 'impeller', 'shaft': 'shaft',
                 'center_housing': 'center_housing', 'bearing': 'bearing',
                 'wear_ring': None, 'bolt': 'fastener',
                 'pump_housing': 'pump_housing', 'disc': 'turbine_rotor',
                 'turbine_housing': 'turbine_casing'}
    for role in built['material_source']:
        want = role_part[role]
        for q in unit['parts']:
            if (want is None and 'wear_ring' in q['name']) or (
                    want is not None and q['role'] == want):
                yield role, q['material']['key'] if isinstance(
                    q['material'], dict) else q['material']
                break
        else:
            if role in PUMP_MATERIAL_RULE:
                yield role, PUMP_MATERIAL_RULE[role]


def _bearing_dn(built, rpm):
    from hrma.analysis.rotor_design import bearing_assessment
    b = built['rotor']['bearing'] if built['rotor'] else bearing_assessment(
        built['shaft_sizing']['bearing_bore_m'], rpm)
    return {'dn_mm_rpm': b['dn_mm_rpm'], 'dn_flown_max': b['dn_flown_max'],
            'dn_tested_max': b['dn_tested_max'], 'status': b['status'],
            'bearing_type': b['bearing_type']}


def _rotating_mass(built):
    m = (built['rotor'] or built['drawn_rotor'])['mass']
    return {'status': 'ok', 'gear_included': False if built['rotor'] is None
            else None, 'drawn': _missing('not_requested', 'the solids were '
                                         'not built in this run'), 'rotating_kg': m['rotating_total_kg'],
            'parts': m['parts'], 'basis': m['_basis']}


def _ring(coords):
    return [[round(x, 4), round(y, 4)] for x, y in coords]


#: Kesit düzlemi: üst yarı salyangozun 180°, alt yarı 360° kesiti.
SECTION_ANGLES_DEG = (180.0, 360.0)


def volute_loop(surface, theta_deg):
    """Salyangoz yüzeyinin ``theta_deg`` kesiti: kapalı ``(x, r)`` eğrisi."""
    import numpy as np
    from shapely.geometry import Polygon
    sides = {k: np.asarray(v, float) for k, v in surface['sides'].items()}
    theta = np.degrees(sides['pressure'][0, :, 2])
    j = int(np.argmin(np.abs(theta - theta_deg)))
    a, b, c, e = (sides[k][:, j, :2] for k in ('pressure', 'te', 'suction',
                                               'le'))
    # Dört kenar ucundan uca dizilir; ortak uçların yönü yüzeyden okunur.
    out, rest = list(a), [b, c, e]
    while rest:
        son = out[-1]
        i, ters = min(((i, t) for i in range(len(rest)) for t in (0, 1)),
                      key=lambda q: float(np.hypot(*(
                          rest[q[0]][-1 if q[1] else 0] - son))))
        q = rest.pop(i)
        out += list(q[::-1] if ters else q)[1:]
    return Polygon(out).buffer(0)


def _cut_volute(unit, part, polygon):
    """Salyangoz gövdesinin iki yarısı: kabuk eklenir, akış yolu kesilir.
    ``meridional_polygons`` ikisini de atlar (dönel değildirler)."""
    from shapely.geometry import Polygon
    k = part['name'].rsplit('_', 1)[1]
    slot = [Polygon(q['profile']) for s in part['geometry']['steps']
            if s['shape'] == 'group' for q in s['items']
            if q['shape'] == 'revolve']
    out = []
    for angle in SECTION_ANGLES_DEG:
        g = polygon.union(volute_loop(
            unit['surface_sets'][f'volute_{k}_outer_spiral'], angle))
        for h in [volute_loop(unit['surface_sets'][
                f'volute_{k}_fluid_spiral'], angle)] + slot:
            g = g.difference(h)
        out.append(g)
    return out


def _polygons(g):
    return [{'outer': _ring(q.exterior.coords),
             'holes': [_ring(h.coords) for h in q.interiors]}
            for q in getattr(g, 'geoms', [g])
            if q.geom_type == 'Polygon' and not q.is_empty]


def _section(unit):
    """Meridyen kesit [mm]: ``meridional_polygons`` + salyangozun iki
    kesiti. ``polygons`` üst yarı, ``polygons_lower`` (varsa) alt yarıdır."""
    from hrma.analysis.turbopump_housing import meridional_polygons
    pol = meridional_polygons(unit)
    parts, box = [], None
    for p in unit['parts']:
        g = pol[p['id']]
        if g.is_empty:
            continue
        half = _cut_volute(unit, p, g) if 'volute_housing' in p['name'] \
            else [g]
        for b in (q.bounds for q in half):
            box = b if box is None else (
                min(box[0], b[0]), min(box[1], b[1]),
                max(box[2], b[2]), max(box[3], b[3]))
        parts.append({
            'id': p['id'], 'name': p['name'], 'role': p['role'],
            'rotating': bool(p['rotating']),
            'material': p['material']['key'] if isinstance(
                p['material'], dict) else p['material'],
            'polygons': _polygons(half[0]),
            'polygons_lower': _polygons(half[1]) if len(half) > 1 else None})
    s = unit['stations_mm']
    return {'parts': parts, 'x_mm': [box[0], box[2]], 'r_max_mm': box[3],
            'stations_mm': {k: s[k] for k in (
                'impeller_eye', 'volute_center', 'bearing_1', 'bearing_2',
                'turbine_disc_1')},
            'volute_angles_deg': list(SECTION_ANGLES_DEG),
            'note': 'swept meridional area of every part, with the volute '
                    'cut at 180 deg (upper half) and 360 deg (lower half); '
                    'the radial ports are not drawn'}


def _turbine(motor_data, built):
    pub = _path(motor_data, 'feed_system.turbopump.turbine') or {}
    tur = built.get('turbine') or {}
    if not tur.get('design'):
        return _missing('turbine_gas_state', tur.get('reason') or 'no '
                        'turbine design', tur.get('fields') or ())
    t, gas, rotor = tur['design'], tur['gas'], built['rotor']
    rows = t['rows']
    design_rpm = rotor['speed_rpm']
    eta = t['efficiency']
    eng = _path(motor_data, 'detailed_feed_system.turbopump_analysis.'
                'turbine') or {}
    return {
        'status': 'ok', 'architecture': t['architecture'],
        'stage_count': t['stage_count'],
        'rotor_row_count': t['rotor_row_count'],
        'speeds': {'engine_rpm': pub.get('rpm'), 'design_rpm': design_rpm},
        # Motor sonucunun türbini başka bir türbindir: yavaş milde, basınç
        # kademeli. Fark gizlenmez, yan yana yayımlanır.
        'engine': {'arrangement': eng.get('arrangement'),
                   'stage_count': eng.get('stage_count'),
                   'pitch_speed_m_s': eng.get('blade_tip_speed'),
                   'mean_diameter_mm': _mm(eng.get('mean_diameter_m')),
                   'power_kw': pub.get('power'),
                   'efficiency': pub.get('efficiency')},
        'mean_diameter_mm': _mm(t['mean_diameter_m']),
        'pitch_speed_m_s': t['pitch_speed_m_s'],
        'velocity_ratio': t['velocity_ratio_single_stage'],
        'pressure_ratio': t['pressure_ratio'],
        'inlet_temperature_k': gas['total_temperature_K'],
        'inlet_pressure_bar': gas['total_pressure_Pa'] / 1e5,
        'mass_flow_kg_s': gas['mass_flow_kg_s'],
        'nozzle': {'count': t['nozzle']['count'],
                   'throat_diameter_mm': _mm(
                       t['nozzle']['throat_equivalent_diameter_m']),
                   'height_mm': _mm(t['nozzle']['height_m']),
                   'exit_mach': t['nozzle']['exit_mach']},
        'admission_fraction': t['admission']['fraction'],
        'rows': [{'row': r['row'], 'kind': r['kind'], 'count': r['count'],
                  'height_mm': _mm(r.get('height_mean_m')
                                   or r.get('height_exit_m'))}
                 for r in rows],
        'efficiency': eta['total_to_static'],
        'efficiency_published_curve': eta['published_curve_info'].get(
            'efficiency'),
        'power': {'available_kw': t['power']['available_shaft_power_W'] / 1e3,
                  'required_kw': t['power']['required_shaft_power_W'] / 1e3,
                  'margin_rel': t['power']['margin_rel'],
                  'mass_flow_for_required_kg_s': t['power'][
                      'mass_flow_for_required_power_kg_s'],
                  'status': t['power']['status']},
        'discs': [{'row': d['row'],
                   'outer_diameter_mm': 2.0 * _mm(d['outer_radius_m']),
                   'hoop_max_mpa': d['stresses']['hoop_max_Pa'] / 1e6,
                   'yield_speed_ratio': d['yield_speed_ratio'],
                   'yield_speed_ratio_min': d['criteria'][
                       'yield_speed_ratio_min'],
                   'yield_ok': d['yield_ok'],
                   'burst_speed_ratio': d['burst_speed_ratio'],
                   'burst_status': d.get('burst_status', d['status'])}
                  for d in rotor['turbine_discs']],
        'findings': [{'field': q['field'], 'status': q['status'],
                      'message': q['message']} for q in t['validity']],
        'basis': t['_basis']}


# ---------------------------------------------------------------------------
# Besleme hattı
# ---------------------------------------------------------------------------
def _line(motor_data, side, mount):
    """Hattın kesiti: yolu ve girdileri istemez."""
    from hrma.analysis import part_feed_lines as pfl
    from hrma.analysis.pipe_stress import pipe_section, sustained_stress
    from hrma.export.cad_feed_system import gimbal_angle_limit
    angle = mount.get('gimbal_range')
    ln = pfl.design_line(motor_data, side, angle_deg=angle if angle
                         else _ANGLE_PLACEHOLDER_DEG,
                         material=mount.get('pipe_material'))
    g = ln['inputs']
    out = {'side': side, 'count': g.get('count'),
           'bore_mm': g.get('bore_mm'), 'velocity_m_s': g.get('velocity_m_s'),
           'fluid': g.get('fluid'),
           'drop_bar': g.get('budget_line_bar'),
           'filter_drop_bar': g.get('budget_filter_bar'),
           'budget_length_m': g.get('budget_length_m'),
           'pump_discharge_pressure_bar': g.get('pressure_bar')}
    q = ln if ln['status'] == 'computed' else ln.get('partial')
    if not q:
        return dict(out, **_missing('line_inputs', ln.get('reason') or '',
                                    ln.get('missing_inputs') or ()))
    sec = pipe_section(q['bore_mm'] / _MM, q['wall_mm'] / _MM)
    end = sustained_stress(sec, q['pressure_mpa'] * 1e6, 0.0)
    bellows = q.get('bellows') or {}
    refused = bellows.get('status') != 'computed'
    out.update(
        status='ok', material=q['material'],
        outer_diameter_mm=q['od_mm'], wall_mm=q['wall_mm'],
        design_pressure_bar=q['wall']['design_pressure_bar'],
        wall_governing=q['wall']['wall_thickness_governing'],
        hoop_mpa=thin_wall_hoop_mpa(q),
        pressure_only_sustained_mpa=end['sustained_stress_Pa'] / 1e6,
        allowable_mpa=q['wall']['allowable_stress_MPa'],
        bend_radius_mm=q['bend_radius_mm'],
        bellows={'status': 'not_requested'} if not angle else {
            'status': 'rejected' if refused else 'ok', 'angle_deg': angle,
            'largest_angle_deg': gimbal_angle_limit(
                motor_data, side, angle, mount.get('pipe_material'))
            if refused else None})
    return out


def thin_wall_hoop_mpa(q):
    """İnce cidar çevre gerilmesi P·d/(2t); ``analyze_pipe_stress`` ile aynı
    tanım (testte bit kıyaslanır)."""
    return q['pressure_mpa'] * q['bore_mm'] / (2.0 * q['wall_mm'])


def _lines(motor_data, mount):
    rows = [_line(motor_data, s, mount) for s in SIDES]
    missing = [k for k in ROUTE_INPUTS if mount.get(k) in (None, '')]
    refused = [r['side'] for r in rows
               if (r.get('bellows') or {}).get('status') == 'rejected']
    limits = [r['bellows']['largest_angle_deg'] for r in rows
              if r['side'] in refused]
    if missing:
        route = _missing('input_required', 'the stress and the natural '
                         'frequency need the drawn route', missing)
    elif refused:
        route = dict(_missing('bellows_angle', 'no bellows carries this '
                              'pressure at this gimbal angle',
                              ('gimbal_range',)),
                     largest_angle_deg=None if None in limits
                     else min(limits))
    else:
        route = _missing('not_run', 'run the line job for the route')
    return {'rows': rows, 'route': route}


def _route(motor_data, mount, progress):
    """Yol, gerilme, frekans: CAD'in kaydı + katıdan ölçülen parça kütlesi."""
    from hrma.export import assembly_feed as fe
    from hrma.export import cad_feed_system as cfs
    from hrma.export.assembly_full import size_full_motor
    progress('engine_plan')
    plan = size_full_motor(motor_data, 'liquid')
    progress('line_route')
    # Atalet yalnız dönüş ivmesiyle birlikte kullanılır; yoksa motorun
    # bütün katıları boşuna kurulmaz (kayıt bit aynı kalır).
    empty = None if mount.get('slew_acceleration_deg_s2') else {
        'mass_kg': 0.0, 'cg_mm': [0.0, 0.0, 0.0],
        'inertia_cg_kg_m2': {'Iyy': 0.0, 'Izz': 0.0}}
    ek = fe.size_extra_groups(plan, motor_data, 'liquid', mount,
                              empty_state=empty)
    feed = ek['feed']
    if not feed['layout']:
        skipped = next((n for n in feed['not_modelled']
                        if n['id'] == 'L20'), {})
        return _missing('route_refused', skipped.get('reason') or 'the feed '
                        'lines are not drawn',
                        skipped.get('fields_looked_for') or ())
    need = [p for p in feed['parts'] if p['id'].startswith(
        ('L21', 'L22', 'L23', 'L24', 'L27', 'L28'))]
    for i, p in enumerate(need):
        one = dict(feed, parts=[p])
        cfs.mass_properties(one, cfs.build_solids(one))
        progress('line_parts', i + 1, len(need))
    progress('line_modes')
    chk = cfs.run_checks(feed)
    budget = feed['checks']['feed_budget']['lines']
    runs = []
    for line, bodies in chk['runs'].items():
        lay = feed['layout'][line]
        for body in ('vehicle', 'ring', 'engine'):
            q, st = bodies[body], lay['stress'][body]
            modes = q.get('first_modes_hz')
            runs.append({
                'line': line, 'side': lay['side'], 'body': body,
                'length_mm': _mm(lay['routes'][body]['length_m']),
                'pipe_only_mpa': st['sustained_stress_MPa'],
                'sustained_mpa': q.get('sustained_mpa'),
                'allowable_mpa': q.get('allowable_mpa')
                or st['allowable_stress_MPa'],
                'safety_factor': q.get('stress_SF_on_allowable'),
                'governing': q.get('governing'),
                'first_modes_hz': modes,
                'mode_status': 'ok' if modes else 'not_evaluated'})
    return {'status': 'ok', 'load_factor_g': mount['line_load_factor_g'],
            'gimbal_range_deg': mount['gimbal_range'], 'runs': runs,
            'budget': [{'line': k, 'side': feed['layout'][k]['side'],
                        'drawn_length_mm': _mm(b['drawn_length_m']),
                        'budget_length_mm': _mm(b['budget_length_m']),
                        'elbows': b['elbows_drawn'],
                        'drawn_drop_bar': b['drawn_drop_bar'],
                        'budget_drop_bar': b['budget_drop_bar'],
                        'ok': b['ok']} for k, b in budget.items()],
            'ok': chk['ok'], 'basis': chk['load_basis'],
            'source': chk['stress_basis']}


def _weigh(built, say):
    """Pompa birimlerinin çizilen katılardan kütlesi: ``{yan: blok}``."""
    from hrma.export import cad_turbopump as ct
    units = {s: b['unit'] for s, b in built.items() if 'unit' in b}
    total, done, out = sum(len(u['parts']) for u in units.values()), 0, {}
    for side, unit in units.items():
        say('unit_solids', done, total)

        def step(*_a, base=done, seen=[0], **_k):
            seen[0] += 1
            say('unit_solids', base + seen[0], total)
        try:
            m = ct.mass_properties(unit, ct.build_unit_solids(
                unit, progress=step))
            out[side] = {
                'status': 'ok', 'total_kg': m['total']['mass_kg'],
                'rotating_kg': m['rotating']['mass_kg'],
                'parts': [{'id': p['id'], 'name': p['name'],
                           'mass_kg': p['mass_kg'], 'rotating': p['rotating']}
                          for p in m['parts']], 'basis': m['basis']}
        except ct.TurboCadError as exc:
            out[side] = _missing('solid_not_built', str(exc))
        done += len(unit['parts'])
    return out


# ---------------------------------------------------------------------------
# Rapor
# ---------------------------------------------------------------------------
def _checks(pumps, turbine, lines):
    """Hüküm satırları. ``met``: True / False / None (değerlendirilmedi)."""
    out = []

    def ekle(cid, side, met, value=None, limit=None, unit=None, why=None):
        out.append({'id': cid, 'side': side, 'met': met, 'value': value,
                    'limit': limit, 'unit': unit, 'reason_code': why})
    for side in SIDES:
        p = pumps[side]
        if p['status'] != 'ok':
            ekle('pump_geometry', side, None, why=p['reason_code'])
            continue
        c = p['critical_speed']
        alti = c['verdict'] == 'subcritical'
        # Üst sınır yalnız çürütür: altında kalmak hüküm vermez.
        ekle('critical_speed', side,
             None if alti and c['bound'] == 'upper' else alti,
             c['first_rpm'], c['operating_rpm'] / (
                 1.0 - c['separation_required']), 'rpm',
             'gear_not_sized' if alti and c['bound'] == 'upper'
             else c['verdict'])
        n = p['npsh']
        if n['inducer_margin_ratio'] is not None:
            ekle('suction', side, n['inducer_status'] == 'adequate',
                 n['available_m'], n['inducer_critical_m'], 'm')
        b = p['bearing']
        ekle('bearing_dn', side, b['dn_mm_rpm'] <= b['dn_flown_max'],
             b['dn_mm_rpm'], b['dn_flown_max'], 'mm·rpm')
        i = p['impeller']
        durum = {q['field']: q['status'] for q in i['findings']}
        ekle('impeller_head', side, durum.get('exit_whirl')
             != 'not_reachable_with_blading', i['whirl_ratio_required'],
             i['whirl_ratio_reachable'], '')
        ekle('blade_thickness', side, i['thickness_inlet_mm']
             >= i['thickness_castable_min_mm'], i['thickness_inlet_mm'],
             i['thickness_castable_min_mm'], 'mm')
    if turbine['status'] == 'ok':
        w = turbine['power']
        ekle('turbine_power', 'fuel', w['status'] == 'sufficient'
             or w['margin_rel'] >= 0.0, w['available_kw'], w['required_kw'],
             'kW')
        for d in turbine['discs']:
            ekle('disc_yield', f"disc_{d['row']}", bool(d['yield_ok']),
                 d['yield_speed_ratio'], d['yield_speed_ratio_min'], '')
            if d['burst_speed_ratio'] is None:
                ekle('disc_burst', f"disc_{d['row']}", None,
                     why=d['burst_status'])
    elif pumps['fuel']['status'] == 'ok':
        ekle('turbine_power', 'fuel', None, why=turbine['reason_code'])
    r = lines['route']
    if r['status'] == 'ok':
        for side in SIDES:
            worst = min((q for q in r['runs'] if q['side'] == side
                         and q['safety_factor']),
                        key=lambda q: q['safety_factor'])
            ekle('line_stress', side, worst['safety_factor'] >= 1.0,
                 worst['sustained_mpa'], worst['allowable_mpa'], 'MPa')
    else:
        ekle('line_stress', None, None, why=r['reason_code'])
    return out


def _refuse_unless_pump_fed(motor_data, motor_type):
    from hrma.analysis.turbopump_layout import pump_fed
    if motor_type != 'liquid':
        raise DesignRefused('not_turbopump_engine', 'only a liquid engine '
                            'has a turbopump in this program', ('motor_type',))
    fed = pump_fed(motor_data)
    if fed is False:
        raise DesignRefused('pressure_fed', 'the engine cycle is pressure '
                            'fed: the tanks push the propellant, so there is '
                            'no turbopump', (
                                'turbopump_system.turbopumps_required',))
    if fed is None:
        raise DesignRefused('cycle_unknown', 'the result does not say '
                            'whether the cycle has pumps', (
                                'turbopump_system.turbopumps_required',))


def design_report(motor_data, motor_type, mount=None, with_route=False,
                  weigh=False, progress=None):
    """Bütün kart. ``DesignRefused``: bu motorda turbopompa yok.

    ``with_route``: hattın yolu, gerilmesi, frekansı. ``weigh``: pompaların
    katıları kurulup tartılır. İkisi de iş sürecinde istenir."""
    from hrma.analysis.turbopump_layout import size_turbopump_unit
    say = progress or (lambda *a, **k: None)
    _refuse_unless_pump_fed(motor_data, motor_type)
    mount = {k: v for k, v in (mount or {}).items() if v not in (None, '')}
    say('pumps')
    built = {s: size_turbopump_unit(motor_data, s) for s in SIDES}
    pumps = {s: _pump(motor_data, s, b) if 'unit' in b else dict(
        _missing(b['reason_code'], b['reason'], b['fields']), side=s)
        for s, b in built.items()}
    turbine = _turbine(motor_data, built['fuel']) if 'unit' in built[
        'fuel'] else _missing('pump_geometry', built['fuel']['reason'])
    say('lines')
    lines = _lines(motor_data, mount)
    if with_route and lines['route']['reason_code'] == 'not_run':
        lines['route'] = _route(motor_data, mount, say)
    if weigh:
        for side, block in _weigh(built, say).items():
            pumps[side]['mass']['drawn'] = block
    checks = _checks(pumps, turbine, lines)
    tp = _path(motor_data, 'feed_system.turbopump') or {}
    return {
        'schema': SCHEMA, 'status': 'ok', 'maturity': 'preliminary',
        'validated': False,
        'architecture': 'turbine_on_fuel_shaft_geared_oxidizer_pump',
        'pumps': pumps, 'turbine': turbine, 'lines': lines, 'checks': checks,
        'engine_total_mass_kg': tp.get('total_mass'),
        'engine_total_mass_basis': tp.get('total_mass_basis'),
        'mount': mount,
        'basis': 'preliminary sizing from published design rules; no '
                 'complete turbopump was reproduced as a test of this chain',
        'source': 'hrma.analysis.turbopump_layout'}


def _guarded(*args, **kwargs):
    """``design_report``; eksik ya da bozuk motor yanıtı 500 değil adlı ret
    olur. İz sunucu günlüğündedir, yanıta girmez."""
    try:
        return design_report(*args, **kwargs)
    except (KeyError, TypeError) as exc:
        logging.getLogger(__name__).exception('turbopump design')
        raise DesignRefused(
            'incomplete_engine_result', 'the engine result lacks a field the '
            'turbopump design reads; recalculate the engine',
            [str(exc.args[0])[:80]] if isinstance(exc, KeyError) else [
                'motor_data']) from None


def run_job(input_path, source_identity=None, progress=None):
    """İŞ SÜRECİNDE: hattın yoluyla birlikte bütün kart."""
    with open(input_path, encoding='utf-8') as handle:
        body = json.load(handle)
    try:
        return {'http_status': 200, 'result': dict(_guarded(
            body['motor_data'], body['motor_type'], body['mount'],
            with_route=True, weigh=body['weigh_solids'], progress=progress),
            source_identity=source_identity)}
    except DesignRefused as exc:
        return {'http_status': exc.status, 'result': exc.body()}


# ---------------------------------------------------------------------------
# İstek
# ---------------------------------------------------------------------------
def _parse(body):
    """Gövde → ``(motor_data, motor_type, mount, kimlik)``."""
    from hrma.data.materials_db import canonical_name
    from hrma.export.assembly_feed import FEED_INPUTS
    from hrma.utils import result_identity
    if not isinstance(body, dict):
        raise DesignRefused('invalid_input', 'the body must be a JSON object',
                            status=400)
    md, tip = body.get('motor_data'), body.get('motor_type')
    if not isinstance(md, dict) or not md:
        raise DesignRefused('invalid_input', 'motor_data must be the engine '
                            'result object', ('motor_data',), 400)
    if tip not in ('liquid', 'solid', 'hybrid'):
        raise DesignRefused('invalid_input', "motor_type must be 'liquid', "
                            "'solid' or 'hybrid'", ('motor_type',), 400)
    ham = body.get('mount') or {}
    if not isinstance(ham, dict):
        raise DesignRefused('invalid_input', 'mount must be an object',
                            ('mount',), 400)
    izin = ('gimbal_range', 'engine_mount') + FEED_INPUTS
    yabanci = [k for k in ham if k not in izin]
    if yabanci:
        raise DesignRefused('invalid_input', 'unknown mount field: '
                            + ', '.join(sorted(map(str, yabanci)))[:120],
                            [f'mount.{k}'[:80] for k in yabanci], 400)
    mount = {}
    for k, v in ham.items():
        if v in (None, ''):
            continue
        if k in ('gimbal_material', 'pipe_material'):
            try:
                ad = canonical_name(v) if isinstance(v, str) else None
            except (KeyError, ValueError):
                ad = None
            if ad is None:
                raise DesignRefused('invalid_input', f'{k} is not in the '
                                    'material list', (f'mount.{k}',), 422)
            mount[k] = ad
        elif k in ('engine_mount', 'actuator_supply'):
            if not isinstance(v, str):
                raise DesignRefused('invalid_input', f'{k} must be text',
                                    (f'mount.{k}',), 422)
            mount[k] = v
        else:
            alt = 0.0
            if isinstance(v, bool) or not isinstance(v, (int, float)) or \
                    not (abs(v) < 1e6) or (v <= alt if k != 'thrust_offset_mm'
                                           else False):
                raise DesignRefused('invalid_input', f'{k} must be a positive '
                                    'number', (f'mount.{k}',), 422)
            mount[k] = float(v)
    kimlik = None
    if body.get('source_identity') is not None:
        kimlik = result_identity.identity_of(body['source_identity'])
        if kimlik is None:
            raise DesignRefused('invalid_source_identity', 'The motor '
                                'identity block is incomplete or was altered; '
                                'recalculate the motor.',
                                ('source_identity',), 400)
    return md, tip, mount, kimlik


@api_turbopompa.route('/api/electric-drive-sets', methods=['GET'])
def electric_drive_sets():
    """Elektrikli pompa sürücüsünün yayımlanmış veri kümeleri, form birimiyle.

    Tek kaynak ``electric_pump_cycle.DRIVE_PARAMETER_SETS``; iki sıvı sayfası
    "Yayımlanmış değerlerle doldur" düğmesinde buradan okur.
    """
    from hrma.engines.electric_pump_cycle import DRIVE_PARAMETER_SETS
    from hrma.engines.liquid_rocket_engine import ELECTRIC_DRIVE_FIELDS
    short = {'yu_2020': 'Yu, Kwak and Kim, J. Aerospace System Engineering '
                        '14(5), 2020, Tables 3 and 5'}
    return jsonify({'sets': {name: {
        'fields': {field: round(getattr(data, attr) / factor, 9)
                   for field, (attr, factor) in ELECTRIC_DRIVE_FIELDS.items()},
        'source': data.source, 'source_short': short.get(name, data.source),
    } for name, data in DRIVE_PARAMETER_SETS.items()}})


@api_turbopompa.route('/api/cycle-graph', methods=['POST'])
def cycle_graph():
    """Motor yanıtının çevrim şeması: düğüm, akış ve mil listesi.

    İstek ``{"motor_data": /calculate_liquid yanıtı}``. Sayı üretmez; her
    nicelik yanıttaki yaprağın kopyası ve yoludur (``analysis.cycle_graph``).
    """
    from hrma.analysis.cycle_graph import build_cycle_graph
    body = request.get_json(silent=True)
    data = body.get('motor_data') if isinstance(body, dict) else None
    if not isinstance(data, dict):
        return jsonify({'status': 'error', 'error': 'invalid_input',
                        'fields': ['motor_data'],
                        'message': 'motor_data must be the liquid engine '
                                   'result object.'}), 400
    try:
        return jsonify(build_cycle_graph(data))
    except (TypeError, ValueError, KeyError, AttributeError) as exc:
        return jsonify({'status': 'error', 'error': 'cycle_graph_rejected',
                        'message': f'The cycle graph could not be built from '
                                   f'this result: {exc}'}), 422


@api_turbopompa.route(PREFIX, methods=['POST'])
def design():
    """Hemen dönen kart: yol, gerilme ve frekans dışında her şey."""
    try:
        md, tip, mount, kimlik = _parse(request.get_json(silent=True))
        return jsonify(dict(_guarded(md, tip, mount),
                            source_identity=kimlik))
    except DesignRefused as exc:
        return jsonify(exc.body()), exc.status


# ---------------------------------------------------------------------------
# İş kaydı
# ---------------------------------------------------------------------------
class _Job:
    def __init__(self, process, folder, source_identity):
        self.id = secrets.token_hex(12)
        self.process, self.folder = process, folder
        self.source_identity = source_identity
        self.created = time.monotonic()

    def finished(self):
        done = self.process.state != job_process.STATE_RUNNING
        if done and self.folder:
            shutil.rmtree(self.folder, ignore_errors=True)
            self.folder = None
        return done


_jobs = {}
_lock = threading.Lock()


def _find(job_id):
    with _lock:
        return _jobs.get(job_id)


def _unknown(job_id):
    return jsonify({'status': 'error', 'error': 'unknown_turbopump_job',
                    'message': 'Unknown or expired turbopump job id.',
                    'job_id': str(job_id)[:64]}), 404


def _status(job):
    job.finished()
    r = job.process.report()
    return {'status': 'success', 'job_id': job.id, 'state': r['state'],
            'elapsed_s': r['elapsed_s'], 'time_limit_s': r['timeout_s'],
            'progress': r['progress'], 'message': r['message'],
            'source_identity': job.source_identity}


@api_turbopompa.route(PREFIX + '/jobs', methods=['POST'])
def start_job():
    try:
        md, tip, mount, kimlik = _parse(request.get_json(silent=True))
        weigh = request.get_json(silent=True).get('weigh_solids', False)
        if not isinstance(weigh, bool):
            raise DesignRefused('invalid_input', 'weigh_solids must be true '
                                'or false', ('weigh_solids',), 422)
        _refuse_unless_pump_fed(md, tip)     # süreç açmadan ret
    except DesignRefused as exc:
        return jsonify(exc.body()), exc.status
    with _lock:
        done = sorted((j for j in _jobs.values() if j.finished()),
                      key=lambda j: j.created)
        for old in done[:max(0, len(done) - MAX_FINISHED)]:
            del _jobs[old.id]
        if sum(1 for j in _jobs.values() if not j.finished()) >= MAX_RUNNING:
            return jsonify({
                'status': 'error', 'error': 'turbopump_jobs_busy',
                'max_running': MAX_RUNNING,
                'message': 'A feed line calculation is already running. Stop '
                           'it or wait for it.'}), 503
        folder = tempfile.mkdtemp(prefix='hrma-turbo-')
        try:
            path = os.path.join(folder, 'input.json')
            with open(path, 'w', encoding='utf-8') as handle:
                json.dump({'motor_data': md, 'motor_type': tip,
                           'mount': mount, 'weigh_solids': weigh}, handle)
            process = ProcessJob(
                'hrma.api_turbopompa:run_job',
                {'input_path': path, 'source_identity': kimlik},
                timeout_s=TIME_LIMIT_S, threads=2,
                memory_limit_bytes=MEMORY_LIMIT_BYTES)
        except (JobProcessError, OSError) as exc:
            shutil.rmtree(folder, ignore_errors=True)
            return jsonify({'status': 'error',
                            'error': 'turbopump_job_not_started',
                            'message': str(exc)}), 500
        job = _Job(process, folder, kimlik)
        _jobs[job.id] = job
    url = f'{PREFIX}/jobs/{job.id}'
    return jsonify({'status': 'queued', 'job_id': job.id, 'poll_url': url,
                    'cancel_url': url + '/cancel',
                    'result_url': url + '/result',
                    'time_limit_s': TIME_LIMIT_S}), 202


@api_turbopompa.route(PREFIX + '/jobs/<job_id>', methods=['GET'])
def job_status(job_id):
    job = _find(job_id)
    return _unknown(job_id) if job is None else jsonify(_status(job))


@api_turbopompa.route(PREFIX + '/jobs/<job_id>/cancel', methods=['POST'])
def cancel_job(job_id):
    """Süreci öldürür; durum ``cancelled`` olunca süreç yoktur."""
    job = _find(job_id)
    if job is None:
        return _unknown(job_id)
    asked = job.process.cancel()
    return jsonify(dict(_status(job), cancel_requested=bool(asked)))


@api_turbopompa.route(PREFIX + '/jobs/<job_id>/result', methods=['GET'])
def job_result(job_id):
    job = _find(job_id)
    if job is None:
        return _unknown(job_id)
    if not job.finished():
        return jsonify(dict(_status(job), status='error',
                            error='turbopump_job_running')), 409
    try:
        answer = job.process.result()
    except JobProcessError as exc:
        return jsonify({'status': 'error', 'error': 'turbopump_job_' + exc.code,
                        'state': exc.code, 'message': str(exc)}), (
                            409 if exc.code == job_process.STATE_CANCELLED
                            else 500)
    return jsonify(answer['result']), answer['http_status']
