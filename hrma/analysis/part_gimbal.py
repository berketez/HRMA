"""Kardan mafsalı, eyleyiciler ve itki çerçevesi ara yüzü (V310 BESLEME-CAD).

Halka tipi gimbal (NASA SP-125 §9.6, Şekil 9-23; 20 000 lb itkiye kadar):
araç tarafı çatalı U ekseninde, motor tarafı çatalı W ekseninde bir kare
halkaya dört pimle bağlanır. Pim, kulak, cıvata ve eyleyici kuvveti
``gimbal_hardware`` ve ``gimbal_mount``tan ithaldir; burada halkanın eğilmesi,
çatal plakası, itki ayakları ve eyleyici gövdesi hesaplanır.

Halkanın eğilmesi
-----------------
Sürtünmesiz mafsal U ve W etrafında moment taşımaz; bu yüzden bir eksendeki
iki pim yükü eşit paylaşır (F/2). Halka W çapından kesilirse yarım halkaya
gelen tek dış kuvvet F/2'dir, kolu ``a``dır ve momenti iki kesit taşır:
``2 M = (F/2)·a``, yani ``M = F·a/4``. Kol ortasındaki burulma simetriden
sıfırdır.

Kaynaklar: SP-125 s. 379-381; AFFDL-TR-69-42 Böl. 9 (``gimbal_hardware``
üstünden); temel mukavemet ve Euler burkulması. Yerleşim kuralları
``LAYOUT_RULES``tadır. Kullanıcıya görünen metinler İngilizcedir.
"""

import math
from typing import Dict

import numpy as np

from hrma.analysis import part_flange_joint as pf
from hrma.analysis import part_retention as pr
from hrma.analysis.bolted_joint import BOLT_CLEARANCE_HOLE_DIAMETER_MM
from hrma.analysis.feed_route import not_computed
from hrma.analysis.gimbal_hardware import (ACTUATOR_BODY_BORES, SHEAR_RATIO,
                                           pin_bending_capacity,
                                           pin_shear_capacity,
                                           size_gimbal_hardware,
                                           size_mount_ring,
                                           size_pin_and_lugs)
from hrma.analysis.gimbal_mount import GIMBAL_ANGLE_VALID_DEG
from hrma.analysis.part_feed_lines import (FeedLedger, fastener_set, frame,
                                           straight_bolt)
from hrma.analysis.part_mount import GIMBAL_BEARING_TYPES, _peak_thrust, \
    gimbal_bearing
from hrma.analysis.pipe_stress import SP8123_MIN_WALL_M
from hrma.analysis.water_hammer import MAWP_YIELD_SAFETY_FACTOR
from hrma.data import fastener_tables as ft
from hrma.data.materials_db import canonical_name, get_material
from hrma.utils.input_guard import finite_number

__all__ = ['LAYOUT_RULES', 'SOURCES', 'NOT_MODELLED', 'gimbal_inputs',
           'ring_section', 'leg_section', 'design_gimbal', 'pose',
           'actuator_pose', 'actuator_stroke_mm', 'emit_parts', 'poses',
           'move']

GENERATOR_ID = 'hrma.analysis.part_gimbal.emit_parts'

LAYOUT_RULES: Dict[str, Dict] = {k: dict(
    v, **{'class': 'layout', 'replaced_by': None}) for k, v in {
        'GIMBAL_AXES_RULE': {
            'value': (-45.0, 45.0), 'constant': 'part_gimbal.LAYOUT_RULES',
            'text': 'assumed layout: gimbal axes at -45 and +45 deg from +Y, '
                    'between the four propellant inlets'},
        'GIMBAL_CLEARANCE_RULE': {
            'value': 2.0, 'constant': 'part_gimbal.LAYOUT_RULES',
            'text': 'assumed: 2 mm left between gimbal parts at full '
                    'deflection'},
        'LEG_BORE_RULE': {
            'value': 0.6, 'constant': 'part_gimbal.LAYOUT_RULES',
            'text': 'assumed: thrust-frame legs are tubes with bore = 0.6 '
                    'outside diameter'},
        'ACTUATOR_BODY_RULE': {
            'value': ACTUATOR_BODY_BORES,
            'constant': 'gimbal_hardware.ACTUATOR_BODY_BORES',
            'text': 'assumed: the cylinder tube fills the pin-to-pin length '
                    'left by the extended rod; never shorter than stroke + '
                    '2 bores'},
        'ACTUATOR_PIN_RULE': {
            'value': 0.3, 'constant': 'part_gimbal.LAYOUT_RULES',
            'text': 'assumed: actuator pins not smaller than 0.3 of the '
                    'cylinder bore (handling)'},
        'ROD_END_RULE': {
            'value': (1.0, 1.5), 'constant': 'part_gimbal.LAYOUT_RULES',
            'text': 'assumed: spherical rod-end bearing, ball radius = 1.0 '
                    'and eye radius = 1.5 pin diameters'},
        'PIN_HEAD_RULE': {
            'value': (1.4, 0.3), 'constant': 'part_gimbal.LAYOUT_RULES',
            'text': 'assumed: pin head 1.4 d wide and 0.3 d thick on both '
                    'ends (retainer not detailed)'},
        'HUB_LAND_RULE': {
            'value': 12.0, 'constant': 'part_gimbal.LAYOUT_RULES',
            'text': 'assumed: the interface plate reaches 1.5 clamp widths '
                    'beyond its bolts to carry the line supports'},
        'GIMBAL_BOLT_COUNT_RULE': {
            'value': 8, 'constant': 'part_gimbal.LAYOUT_RULES',
            'text': 'assumed: eight bolts, clear of the lugs'},
        'BRACKET_WIDTH_RULE': {
            'value': 3.0, 'constant': 'part_gimbal.LAYOUT_RULES',
            'text': 'assumed: actuator brackets are triangular plates, three '
                    'times as wide at the root as at the clevis, with a '
                    'window; the strength check uses the clevis width only'},
    }.items()}

SOURCES: Dict[str, Dict] = {
    'method:gimbal_pins': {
        'kind': 'solver', 'text': 'gimbal pins and lugs under the pivot '
        'reaction', 'citation': 'AFFDL-TR-69-42 ch. 9 and NASA SP-125 '
        'sec. 9.6 via hrma gimbal_hardware', 'page': '379-381',
        'confidence': 'text_read'},
    'method:gimbal_ring': {
        'kind': 'solver', 'text': 'square ring loaded at four pins: M = P a '
        '/ 2 at the pin section, net of the pin hole', 'citation':
        'equilibrium of the half ring', 'page': None,
        'confidence': 'elementary'},
    'method:yoke_plate': {
        'kind': 'solver', 'text': 'yoke plate bridging the two outer lugs of '
        'a clevis, plus the lateral thrust moment', 'citation':
        'Euler-Bernoulli beam', 'page': None, 'confidence': 'elementary'},
    'method:gimbal_bolts': {
        'kind': 'solver', 'text': 'bolt circle under thrust, side load and '
        'moment', 'citation': 'hrma gimbal_mount and bolted_joint',
        'page': None, 'confidence': 'module'},
    'method:thrust_leg': {
        'kind': 'solver', 'text': 'thrust-frame leg: axial load, moment '
        'couple, sway bending, Euler buckling', 'citation': 'elementary '
        'strength of materials; Euler column', 'page': None,
        'confidence': 'elementary'},
    'method:foot_ring': {
        'kind': 'solver', 'text': 'mount ring section under the full '
        'resultant at the foot plane', 'citation': 'hrma gimbal_hardware '
        'size_mount_ring', 'page': None, 'confidence': 'module'},
    'method:actuator': {
        'kind': 'solver', 'text': 'hydraulic cylinder: annulus area x supply '
        'pressure = force x SF; rod by Euler; tube wall by hoop stress',
        'citation': 'p A = F; Euler column (NASA SP-8090 not opened)',
        'page': None, 'confidence': 'elementary'},
    'method:bracket': {
        'kind': 'solver', 'text': 'bracket as a cantilever under the load it '
        'carries', 'citation': 'Euler-Bernoulli beam', 'page': None,
        'confidence': 'elementary'},
}

NOT_MODELLED = {
    'bearing_liner': 'the pivot bearing liner and its lubrication are NOT '
                     'drawn; bearing pressure is checked on the pin',
    'actuator_internals': 'piston seals, ports and servo valve are NOT '
                          'detailed',
    'vehicle_structure': 'the vehicle thrust structure behind the interface '
                         'plate is NOT sized',
    'frame_stiffness': 'thrust-frame stiffness and its effect on the engine '
                       'natural frequency are NOT computed',
}


# ---------------------------------------------------------------------------
# Kinematik
# ---------------------------------------------------------------------------
def rotation(axis, deg):
    """Birim eksen etrafında dönme matrisi (Rodrigues)."""
    k = np.asarray(axis, float)
    a = math.radians(deg)
    c = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + math.sin(a) * c + (1.0 - math.cos(a)) * (c @ c)


def pose(layout, alpha_deg, beta_deg) -> Dict:
    """Halka ve motor gövdelerinin ``(R, t)``si; pivot sabittir.

    Halka araç eksenine göre U etrafında ``alpha``, motor halkaya göre W
    etrafında ``beta`` döner (W halkayla taşınır).
    """
    p = np.array([layout['pivot_x_mm'], 0.0, 0.0])
    r1 = rotation(layout['u_dir'], alpha_deg)
    r2 = r1 @ rotation(layout['w_dir'], beta_deg)
    return {'vehicle': (np.eye(3), np.zeros(3)), 'ring': (r1, p - r1 @ p),
            'engine': (r2, p - r2 @ p)}


def move(rt, p):
    return rt[0] @ np.asarray(p, float) + rt[1]


def actuator_pose(act, engine_rt) -> Dict:
    """Eyleyicinin sapmış konumu: üst pim sabit, alt pim motorla gider.

    ``body`` ve ``rod`` için ``(R, t)``; ``length_mm`` pim-pim boyu.
    """
    a = np.asarray(act['upper_pin_mm'])
    b0 = np.asarray(act['lower_pin_mm'])
    b = move(engine_rt, b0)
    d0, d = b0 - a, b - a
    l0, l1 = np.linalg.norm(d0), np.linalg.norm(d)
    u0, u = d0 / l0, d / l1
    v = np.cross(u0, u)
    s = np.linalg.norm(v)
    r = np.eye(3) if s < 1e-15 else rotation(
        v / s, math.degrees(math.atan2(s, float(u0 @ u))))
    return {'body': (r, a - r @ a), 'rod': (r, b - r @ b0),
            'length_mm': float(l1), 'swing_deg': math.degrees(
                math.atan2(s, float(u0 @ u)))}


def poses(angle_deg):
    """Sekiz sapmış konum: iki eksen ve dört köşe."""
    t = angle_deg
    return [(t, 0.0), (-t, 0.0), (0.0, t), (0.0, -t), (t, t), (t, -t),
            (-t, t), (-t, -t)]


def actuator_stroke_mm(layout, act, angle_deg) -> Dict:
    boy = [actuator_pose(act, pose(layout, a, b)['engine'])
           for a, b in poses(angle_deg)]
    l0 = float(np.linalg.norm(np.asarray(act['lower_pin_mm'])
                              - np.asarray(act['upper_pin_mm'])))
    uz = [q['length_mm'] for q in boy] + [l0]
    return {'neutral_mm': l0, 'min_mm': min(uz), 'max_mm': max(uz),
            'stroke_mm': max(uz) - min(uz),
            'swing_deg': max(q['swing_deg'] for q in boy)}


# ---------------------------------------------------------------------------
# Kesitler
# ---------------------------------------------------------------------------
def ring_section(*, thrust_n, half_side_mm, wall_mm, pin_mm, min_height_mm,
                 yield_mpa, sf) -> Dict:
    """Kare halkanın pim kesitinde yüksekliği (pim deliği düşülmüş)."""
    m = thrust_n / 2.0 * half_side_mm / 2.0
    h = min_height_mm

    def sigma(q):
        return m * (q / 2.0) / (wall_mm * (q ** 3 - pin_mm ** 3) / 12.0)
    while sigma(h) > yield_mpa / sf:
        h += 0.5
    return {'height_mm': h, 'moment_n_mm': m, 'bending_mpa': sigma(h),
            'yield_SF': yield_mpa / sigma(h)}


def leg_section(*, axial_n, moment_n_mm, length_mm, yield_mpa, modulus_mpa,
                sf, ratio) -> Dict:
    """Boru ayak: birleşik gerilme ve Euler burkulması (iki ucu ankastre
    sayılmaz: etkin boy = boy). Çap 0,5 mm adımla aranır."""
    d = 6.0
    while True:
        a = math.pi / 4.0 * d ** 2 * (1.0 - ratio ** 2)
        i = math.pi / 64.0 * d ** 4 * (1.0 - ratio ** 4)
        s = axial_n / a + moment_n_mm * d / 2.0 / i
        p_e = math.pi ** 2 * modulus_mpa * i / length_mm ** 2
        if s <= yield_mpa / sf and axial_n <= p_e / sf:
            return {'outer_mm': d, 'inner_mm': ratio * d, 'stress_mpa': s,
                    'yield_SF': yield_mpa / s, 'buckling_SF': p_e / axial_n}
        d += 0.5


# ---------------------------------------------------------------------------
# Girdiler ve tasarım
# ---------------------------------------------------------------------------
def gimbal_inputs(motor_data, context) -> Dict:
    """Gimbal girdileri: bağlam, sonra yanıt. Eksikler adıyla."""
    ctx = context or {}

    def bul(ad):
        v = ctx.get(ad)
        return v if v is not None else pr.lookup_raw(motor_data, ad)
    g = {'angle_deg': finite_number(bul('gimbal_range')),
         'arm_mm': finite_number(bul('gimbal_actuator_arm_mm')),
         'thrust_offset_mm': finite_number(bul('thrust_offset_mm')),
         'slew_deg_s2': finite_number(bul('slew_acceleration_deg_s2')),
         'material': bul('gimbal_material'),
         'supply_bar': finite_number(bul('actuator_supply_pressure_bar')),
         'inertia': finite_number(ctx.get('engine_inertia_kg_m2'))}
    if bul('actuator_supply') == 'fuel_pump_discharge':
        g['supply_bar'], g['supply_field'] = pr.lookup(motor_data, (
            'feed_system.pressure_drops.pump_discharge_pressure_fuel',))
    itki = _peak_thrust(motor_data)
    g['thrust_n'], g['thrust_field'] = itki['value'], itki['field']
    g['missing'] = [ad for ad, v in (
        ('gimbal_range', g['angle_deg']), ('thrust', g['thrust_n']),
        ('gimbal_actuator_arm_mm', g['arm_mm']),
        ('gimbal_material', canonical_name(g['material'])
         if g['material'] else None)) if v is None]
    if g['angle_deg'] is not None and not (
            0.0 < g['angle_deg'] <= GIMBAL_ANGLE_VALID_DEG[1]):
        g['missing'].append('gimbal_range')
    return g


def design_gimbal(inputs: Dict, *, pivot_x_mm: float, foot: Dict,
                  bellows_rate_n_m_rad: float = 0.0, joint_reach=None,
                  sf: float = MAWP_YIELD_SAFETY_FACTOR) -> Dict:
    """Bütün gimbal ölçüleri. ``foot``: ayak halkasının oturduğu yüz
    (``x_mm``, ``r_in_mm``, ``r_out_mm``) ve eyleyici kulağının kaynaklandığı
    flanş (``rim_r_mm``, ``rim_x_mm``). ``joint_reach``: gimbal zarf
    yarıçapından hat mafsallarının ``(en büyük yarıçap, eksenel yarı boy)``
    sini veren işlev; üst eyleyici kolu sapan mafsalın üstünde kalır."""
    if inputs['missing']:
        return not_computed('the gimbal needs inputs the solution does not '
                            'publish', inputs['missing'])
    f, th = inputs['thrust_n'], inputs['angle_deg']
    mat = canonical_name(inputs['material'])
    mal = get_material(mat)
    sy = float(mal['yield_strength']) / 1e6
    e_mod = float(mal['elastic_modulus']) / 1e6
    yatak = gimbal_bearing(f)
    if yatak['type'] == 'socket':
        return not_computed('thrust above the range of ring and cross '
                            'gimbals (200 000 lb): a socket bearing is not '
                            'modelled', ['thrust'])
    mu = next(r[3] for r in GIMBAL_BEARING_TYPES if r[0] == yatak['type'])
    bosluk = LAYOUT_RULES['GIMBAL_CLEARANCE_RULE']['value']
    kafa = LAYOUT_RULES['PIN_HEAD_RULE']['value']
    n_b = LAYOUT_RULES['GIMBAL_BOLT_COUNT_RULE']['value']
    ortak = dict(thrust_N=f, gimbal_angle_deg=th, yaw_angle_deg=th,
                 actuator_arm_m=inputs['arm_mm'] / 1e3,
                 thrust_offset_m=(inputs['thrust_offset_mm'] or 0.0) / 1e3,
                 duct_torsional_stiffness_N_m_rad=bellows_rate_n_m_rad
                 or None)
    if inputs['inertia'] and inputs['slew_deg_s2']:
        ortak.update(engine_inertia_kg_m2=inputs['inertia'],
                     slew_acceleration_deg_s2=inputs['slew_deg_s2'])
    size, d_pin, h_p, t_y = 'M6', yatak['diameter_mm'], 20.0, 6.0
    halka_dis = 0.0
    for _ in range(60):
        wr = pf.wrench_radius_mm(size)
        w = 2.5 * d_pin
        # Somunlar hem kulaktan hem sapan halkanın dışından açıkta kalmalı:
        # içeride kalınca 5°'de halka 0,8 mm somuna giriyordu.
        kose = ft.HEX_NUT[size]['s'] / math.sqrt(3.0)
        r_bc = max((w / 2.0 + wr) / math.sin(math.pi / n_b),
                   (halka_dis + bosluk + kose) / math.cos(math.pi / n_b))
        hw = size_gimbal_hardware(
            pin_material=mat, lug_material=mat, ring_material=mat,
            safety_factor=sf, pins_sharing_load=2,
            gimbal_type=yatak['type'], ring_offset_m=(h_p + t_y) / 1e3,
            bolt_circle_diameter_m=2.0 * r_bc / 1e3, bolt_count=n_b,
            bolt_grip_length_mm=2.0 * t_y,
            bearing_friction_moment_N_m=mu * f * d_pin / 2e3, **ortak)
        k = hw['pin_and_lugs']
        if k['status'] != 'computed' or hw['bolts']['status'] != 'computed':
            return not_computed(k.get('reason') or hw['bolts'].get('reason'),
                                ['gimbal_material'])
        d, lug = k['pin']['diameter_mm'], k['lug']
        t2, t1, g = (lug['inner_thickness_mm'], lug['outer_thickness_mm'],
                     lug['gap_mm'])
        w = lug['width_mm']
        a = pr.ceil_step(w / 2.0 + bosluk + kafa[1] * d + t1 + g + t2 / 2.0)
        dis = a + t2 / 2.0 + g + t1
        v = max(q['side_N'] + q['actuator_force_N'] for q in hw['load_cases'])
        h_yeni = pr.ceil_step(w / 2.0 + (dis + w / 2.0) * math.sin(
            math.radians(th)) + bosluk)
        # Çatal plakası: iki dış kulak arasında köprü + yanal yükün momenti.
        m_pl = f / 4.0 * (t2 / 2.0 + g + t1 / 2.0) + v / 2.0 * h_yeni
        t_yeni = pr.ceil_step(math.sqrt(6.0 * m_pl * sf / (w * sy)))
        ayni = (abs(h_yeni - h_p) < 1e-9 and abs(t_yeni - t_y) < 1e-9
                and abs(a + t2 / 2.0 - halka_dis) < 1e-9
                and hw['bolts']['size'] == size and abs(d - d_pin) < 1e-9)
        size, d_pin, h_p, t_y = hw['bolts']['size'], d, h_yeni, t_yeni
        halka_dis = a + t2 / 2.0
        if ayni:
            break
    sigma_kulak = v / 4.0 * h_p / (w * t1 ** 2 / 6.0)
    ring = ring_section(thrust_n=f + v, half_side_mm=a, wall_mm=t2, pin_mm=d,
                        min_height_mm=w, yield_mpa=sy, sf=sf)
    r_pl = pr.ceil_step(max(r_bc + pf.EDGE_DISTANCE_FACTOR * float(size[1:]),
                            r_bc + ft.PLAIN_WASHER[size]['d2'] / 2.0 + 1.0,
                            math.hypot(dis, w / 2.0) + 1.0))
    # --- itki ayakları -----------------------------------------------------
    r_f = 0.5 * (foot['r_in_mm'] + foot['r_out_mm'])
    x_ust = pivot_x_mm + h_p + 2.0 * t_y
    h_kok = foot['x_mm'] - pivot_x_mm
    halka = size_mount_ring(axial_N=f, shear_N=v, moment_N_m=v * h_kok / 1e3,
                            material=mat, safety_factor=sf,
                            max_width_mm=foot['r_out_mm'] - foot['r_in_mm'])
    t_halka = pr.ceil_step(halka['height_mm'])
    x_alt = foot['x_mm'] - t_halka
    if x_alt - x_ust < 2.0 * w:
        return not_computed('the pivot is too close to the head for a thrust '
                            'frame', ['pivot_x_mm'])
    boy = math.hypot(x_alt - x_ust, r_f - a)
    cos = (x_alt - x_ust) / boy
    n_ayak = (f / 2.0 + v * h_kok / (2.0 * r_f)) / cos
    ayak = leg_section(axial_n=n_ayak, moment_n_mm=v / 4.0 * boy / 2.0,
                       length_mm=boy, yield_mpa=sy, modulus_mpa=e_mod, sf=sf,
                       ratio=LAYOUT_RULES['LEG_BORE_RULE']['value'])
    halka_ok = halka['width_mm'] <= (foot['r_out_mm'] - foot['r_in_mm']) \
        * (1.0 + 1e-12)
    out = {
        'status': 'computed', 'inputs': inputs, 'material': mat, 'sf': sf,
        'yield_mpa': sy, 'hardware': hw, 'bearing': yatak,
        'pivot_x_mm': pivot_x_mm, 'pin_mm': d, 'inner_mm': t2,
        'outer_mm': t1, 'gap_mm': g, 'lug_width_mm': w, 'half_side_mm': a,
        'lug_out_mm': dis, 'envelope_r_mm': dis + kafa[1] * d,
        'pivot_height_mm': h_p, 'plate_mm': t_y, 'plate_r_mm': r_pl,
        'plate_SF': sy / (6.0 * m_pl / (w * t_y ** 2)),
        'lug_side_SF': sy / sigma_kulak, 'ring': ring, 'bolt_size': size,
        'bolt_circle_r_mm': r_bc, 'bolt_count': n_b, 'side_load_n': v,
        'leg': dict(ayak, x0_mm=x_ust, x1_mm=x_alt, r0_mm=a, r1_mm=r_f,
                    length_mm=boy, axial_n=n_ayak),
        'foot_ring': dict(halka, thickness_mm=t_halka, x0_mm=x_alt,
                          x1_mm=foot['x_mm'], r_in_mm=foot['r_in_mm'],
                          r_out_mm=foot['r_out_mm'], fits=halka_ok)}
    # Ara yüz plakasında cıvataların dışında kol ayağı payı.
    ayak_ic = r_bc + ft.PLAIN_WASHER[size]['d2'] / 2.0 + bosluk
    out['hub_foot_r_mm'] = ayak_ic
    out['hub_r_mm'] = max(r_pl, pr.ceil_step(ayak_ic + 1.5 * LAYOUT_RULES[
        'HUB_LAND_RULE']['value']))
    az = [math.radians(q) for q in LAYOUT_RULES['GIMBAL_AXES_RULE']['value']]
    out['u_dir'] = [0.0, math.cos(az[0]), math.sin(az[0])]
    out['w_dir'] = [0.0, math.cos(az[1]), math.sin(az[1])]
    r_m, yari = joint_reach(out['envelope_r_mm']) if joint_reach else (0., 0.)
    out['arm_height_mm'] = max(h_p + t_y, pr.ceil_step(
        r_m * math.sin(math.radians(th)) + yari + bosluk))
    out['actuators'] = _design_actuators(out, foot, bosluk)
    return out


def _rod_and_bore(kuvvet, p, kin, sf, e_mod):
    i_mil = kuvvet * sf * max(k['max_mm'] for k in kin) ** 2 / (
        math.pi ** 2 * e_mod)
    mil = pr.ceil_step((64.0 * i_mil / math.pi) ** 0.25)
    return mil, pr.ceil_step(math.sqrt(4.0 * kuvvet * sf / (math.pi * p)
                                       + mil ** 2))


def _actuator_pin(kuvvet, cap, g, oran):
    pim = size_pin_and_lugs(pivot_reaction_N=kuvvet, pin_material=g[
        'material'], lug_material=g['material'], safety_factor=g['sf'],
        gimbal_type='cross')
    return pim, max(pim['pin']['diameter_mm'], oran * cap)


def _eye_radius(kuvvet, p, kin, g, oran, e_mod):
    cap = _rod_and_bore(kuvvet, p, kin, g['sf'], e_mod)[1]
    return LAYOUT_RULES['ROD_END_RULE']['value'][1] * _actuator_pin(
        kuvvet, cap, g, oran)[1]


def _design_actuators(g, foot, bosluk) -> Dict:
    """İki eyleyici: kuvvet, silindir, mil, kulaklar, kollar."""
    inp, sf, sy = g['inputs'], g['sf'], g['yield_mpa']
    if inp['supply_bar'] is None:
        return not_computed('the actuators need a hydraulic supply pressure',
                            ['actuator_supply_pressure_bar'])
    kuvvet = max(q['actuator_force_each_N'] for q in g['hardware'][
        'load_cases'])
    if kuvvet <= 0.0:
        return not_computed('the actuator moment budget is empty',
                            ['thrust_offset_mm'])
    r_a, th = inp['arm_mm'], inp['angle_deg']
    x_lo = 0.5 * sum(foot['rim_x_mm'])
    x_yuz = g['pivot_x_mm'] - g['arm_height_mm']
    oran = LAYOUT_RULES['ACTUATOR_PIN_RULE']['value']
    e_mod = float(get_material(g['material'])['elastic_modulus']) / 1e6
    p = inp['supply_bar'] / 10.0
    # Üst pim, kolun alt yüzünden göz + 1 mm aşağıdadır; göz silindir
    # çapından çıktığı için konum ve çap birlikte yakınsar.
    goz = 8.0
    for _ in range(50):
        acts = []
        for i, yon in enumerate((g['w_dir'], [-c for c in g['u_dir']])):
            yon = np.asarray(yon)
            acts.append({
                'index': i + 1, 'dir': yon.tolist(),
                'lower_pin_mm': (yon * r_a + [x_lo, 0, 0]).tolist(),
                'upper_pin_mm': (yon * r_a + [x_yuz + goz + 1.0, 0, 0]
                                 ).tolist()})
        kin = [actuator_stroke_mm(g, a, th) for a in acts]
        once, goz = goz, _eye_radius(kuvvet, p, kin, g, oran, e_mod)
        if abs(goz - once) < 1e-9:
            break
    strok = max(k['stroke_mm'] for k in kin)
    l0 = kin[0]['neutral_mm']
    mil, cap = _rod_and_bore(kuvvet, p, kin, sf, e_mod)
    et = max(p * cap / 2.0 * sf / sy, SP8123_MIN_WALL_M * 1e3)
    kacik = max(k['swing_deg'] for k in kin) + th
    pim, d = _actuator_pin(kuvvet, cap, g, oran)
    t2 = max(pim['lug']['inner_thickness_mm'] * pim['pin']['diameter_mm'] / d,
             d)
    r_kure = LAYOUT_RULES['ROD_END_RULE']['value'][0] * d
    goz = LAYOUT_RULES['ROD_END_RULE']['value'][1] * d
    aralik = goz * math.sin(math.radians(kacik)) + 0.3
    t1 = t2 / 2.0
    kose = 0.5 * t2 + aralik + t1
    piston = LAYOUT_RULES['ACTUATOR_BODY_RULE']['value'] * cap
    mil_acik = strok / 2.0 + goz + cap / 2.0
    govde = l0 - goz - cap / 2.0 - mil_acik
    kok_r = {'upper': g['hub_r_mm'], 'lower': foot['rim_r_mm']}
    kollar = {}
    for uc, kok in kok_r.items():
        m = kuvvet * (r_a - kok)
        b = 2.0 * kose
        h = max(math.sqrt(6.0 * m * sf / (b * sy)), 2.0 * goz)
        if uc == 'lower':
            h = min(h, foot['rim_x_mm'][1] - foot['rim_x_mm'][0])
        else:
            h = max(h, g['plate_mm'])
        kollar[uc] = {'root_r_mm': kok, 'thickness_mm': b, 'depth_mm': h,
                      'moment_n_mm': m, 'yield_SF': sy / (
                          6.0 * m / (b * h ** 2))}
    return {
        'status': 'computed', 'items': acts, 'force_n': kuvvet,
        'supply_mpa': p, 'bore_mm': cap, 'rod_mm': mil, 'tube_wall_mm': et,
        'stroke_mm': strok, 'neutral_length_mm': l0, 'body_length_mm': govde,
        'body_minimum_mm': strok + piston,
        'body_fits': govde >= strok + piston, 'pin_mm': d, 'eye_mm': goz,
        'eye_thickness_mm': t2, 'gap_mm': aralik, 'cheek_mm': t1,
        'half_width_mm': kose, 'misalignment_deg': kacik,
        'rod_buckling_SF': math.pi ** 2 * e_mod * math.pi / 64.0 * mil ** 4
        / max(k['max_mm'] for k in kin) ** 2 / kuvvet,
        'force_SF': math.pi / 4.0 * (cap ** 2 - mil ** 2) * p / kuvvet,
        'hoop_SF': sy / (p * cap / 2.0 / et),
        # Gerçek çatal aralığıyla: pim kesmesi ve eğilmesi.
        'pin_SF': min(
            pin_shear_capacity(d / 1e3, SHEAR_RATIO * sy * 1e6),
            pin_bending_capacity(d / 1e3, sy * 1e6, t1 / 1e3, t2 / 1e3,
                                 aralik / 1e3)) / kuvvet,
        'ball_radius_mm': r_kure,
        'ball_half_width_mm': min(0.5 * t2 + aralik, math.sqrt(
            r_kure ** 2 - (0.55 * d) ** 2)),
        'ball_pressure_mpa': kuvvet / (2.0 * r_kure * t2),
        'arms': kollar, 'kinematics': kin,
        'hub_thickness_mm': kollar['upper']['depth_mm'] + g[
            'arm_height_mm'] - g['pivot_height_mm'] - g['plate_mm']}


def _clevis(a, t1, t2, g, w, h, d, axis):
    """Bir çatalın dört dış kulağı (iki yanda ikişer) ve pim delikleri."""
    ops, cut = [], []
    for sg in (1.0, -1.0):
        for ic in (a - t2 / 2.0 - g - t1, a + t2 / 2.0 + g):
            lo, hi = sorted((sg * ic, sg * (ic + t1)))
            if axis == 'q':
                ops.append({'op': 'add', 'shape': 'box',
                            'min': [-h, lo, -w / 2], 'max': [0, hi, w / 2]})
                p0 = [0, lo, 0]
            else:
                ops.append({'op': 'add', 'shape': 'box',
                            'min': [-h, -w / 2, lo], 'max': [0, w / 2, hi]})
                p0 = [0, 0, lo]
            ops.append({'op': 'add', 'shape': 'cylinder', 'axis': axis,
                        'p0': p0, 'r': w / 2.0, 'length': t1})
    r = a + t2 + g + t1
    p0 = [0, -r, 0] if axis == 'q' else [0, 0, -r]
    cut.append({'op': 'cut', 'shape': 'cylinder', 'axis': axis, 'p0': p0,
                'r': d / 2.0, 'length': 2.0 * r})
    return ops, cut


def emit_parts(led: FeedLedger, g: Dict) -> None:
    """``design_gimbal`` sonucundan parça kayıtları."""
    mal = {'key': g['material'], 'field': 'gimbal_material',
           'note': 'user input'}
    fn = 'hrma.analysis.part_gimbal.design_gimbal'
    k, hw = g['hardware']['pin_and_lugs'], g['hardware']
    x_p, h_p, t_y = g['pivot_x_mm'], g['pivot_height_mm'], g['plate_mm']
    a, t1, t2, gap = (g['half_side_mm'], g['outer_mm'], g['inner_mm'],
                      g['gap_mm'])
    w, d = g['lug_width_mm'], g['pin_mm']
    piv = [x_p, 0.0, 0.0]
    u, wd = g['u_dir'], g['w_dir']
    n_b, r_bc, size = g['bolt_count'], g['bolt_circle_r_mm'], g['bolt_size']
    hole = BOLT_CLEARANCE_HOLE_DIAMETER_MM[size]
    cop = f'{sorted(q["name"] for q in hw["load_cases"])[0]}'
    lug_dims = {
        'lug_thickness_mm': led.calc(t1, 'gimbal_pins', fn, 'half of the '
                                     'inner lug: it carries half the load'),
        'lug_width_mm': led.calc(w, 'gimbal_pins', fn, 'w/D = 2.5'),
        'pin_hole_mm': led.calc(d, 'gimbal_pins', fn, 'pin diameter'),
        'plate_thickness_mm': led.calc(t_y, 'yoke_plate', fn, 'bridge '
                                       'between the outer lugs'),
        'plate_diameter_mm': led.rule(2 * g['plate_r_mm'],
                                      'GIMBAL_BOLT_COUNT_RULE'),
        'pivot_height_mm': led.rule(h_p, 'GIMBAL_CLEARANCE_RULE')}
    emn = {'plate_SF': g['plate_SF'], 'lug_side_bending_SF': g['lug_side_SF'],
           'lug_bearing_SF': k['lug']['bearing_SF'],
           'lug_net_section_SF': k['lug']['net_section_SF'],
           'target': g['sf'], 'load_n': hw['load_cases'][-1][
               'pivot_reaction_N']}
    delik = [{'op': 'cut', 'shape': 'cylinder', 'axis': 's', 'p0': [
        -h_p - t_y - 1.0, r_bc * math.cos(q), r_bc * math.sin(q)],
        'r': hole / 2.0, 'length': t_y + 2.0} for q in (
            math.pi / n_b * (2 * i + 1) for i in range(n_b))]
    disk = {'op': 'add', 'shape': 'cylinder', 'axis': 's',
            'p0': [-h_p - t_y, 0, 0], 'r': g['plate_r_mm'], 'length': t_y}
    for pid, ad, yon, eks, mot, who in (
            ('L30', 'gimbal_yoke_vehicle', [1.0, 0, 0], u, 'vehicle',
             'vehicle interface'),
            ('L32', 'gimbal_yoke_engine', [-1.0, 0, 0], wd, 'engine',
             'thrust frame')):
        ops, cut = _clevis(a, t1, t2, gap, w, h_p, d, 'q')
        led.shape(pid, ad, '80_gimbal', 'mount', 'structural', mal,
                  frame(piv, yon, eks), [disk] + ops + delik + cut, lug_dims,
                  mot, safety=emn, interfaces=[
                      {'kind': 'bolted_face', 'with': who,
                       'bolt_circle_mm': 2 * r_bc, 'bolts': n_b,
                       'size': size},
                      {'kind': 'pin_joint', 'with': 'L31', 'diameter_mm': d}],
                  declared=['pin and lugs carry the pivot reaction split '
                            'equally between two pins (frictionless pivot)'])
    # Halka
    dis, ic, c = a + t2 / 2.0, a - t2 / 2.0, t2 * 0.6
    kare = [[dis, -dis + c], [dis, dis - c], [dis - c, dis], [-dis + c, dis],
            [-dis, dis - c], [-dis, -dis + c], [-dis + c, -dis],
            [dis - c, -dis]]
    kc = ic * 0.25
    icp = [[ic, -ic + kc], [ic, ic - kc], [ic - kc, ic], [-ic + kc, ic],
           [-ic, ic - kc], [-ic, -ic + kc], [-ic + kc, -ic], [ic - kc, -ic]]
    hh = g['ring']['height_mm'] / 2.0
    led.shape('L31', 'gimbal_ring', '80_gimbal', 'mount', 'structural', mal,
              frame(piv, [1.0, 0, 0], u), [
                  {'op': 'add', 'shape': 'prism', 'polygon': kare,
                   'from': -hh, 'to': hh},
                  {'op': 'cut', 'shape': 'prism', 'polygon': icp,
                   'from': -hh - 1, 'to': hh + 1},
                  {'op': 'cut', 'shape': 'cylinder', 'axis': 'q',
                   'p0': [0, -dis - 1, 0], 'r': d / 2, 'length': 2 * dis + 2},
                  {'op': 'cut', 'shape': 'cylinder', 'axis': 'n',
                   'p0': [0, 0, -dis - 1], 'r': d / 2,
                   'length': 2 * dis + 2}],
              {'wall_mm': led.calc(t2, 'gimbal_pins', fn, 'inner lug '
                                   'thickness from the bearing pressure'),
               'height_mm': led.calc(2 * hh, 'gimbal_ring', fn,
                                     f"M = {g['ring']['moment_n_mm']:.0f} "
                                     'N mm at the pin section'),
               'pin_circle_mm': led.rule(2 * a, 'GIMBAL_CLEARANCE_RULE')},
              'ring', safety={'bending_SF': g['ring']['yield_SF'],
                              'target': g['sf']},
              interfaces=[{'kind': 'pin_joint', 'with': 'L30'},
                          {'kind': 'pin_joint', 'with': 'L32'}])
    # Pimler
    kafa = LAYOUT_RULES['PIN_HEAD_RULE']['value']
    s0, s1 = a - t2 / 2 - gap - t1, a + t2 / 2 + gap + t1
    for pid, ad, eks in (('L33-U', 'gimbal_pin_vehicle_axis', u),
                         ('L33-W', 'gimbal_pin_engine_axis', wd)):
        fr = [frame(piv, np.asarray(eks) * sg, [1.0, 0, 0])
              for sg in (1.0, -1.0)]
        led.shape(pid, ad, '80_gimbal', 'mount', 'structural', mal, fr, [
            {'op': 'add', 'shape': 'cylinder', 'axis': 's',
             'p0': [s0 - kafa[1] * d, 0, 0], 'r': d / 2,
             'length': s1 - s0 + 2 * kafa[1] * d},
            {'op': 'add', 'shape': 'cylinder', 'axis': 's',
             'p0': [s0 - kafa[1] * d, 0, 0], 'r': kafa[0] * d / 2,
             'length': kafa[1] * d},
            {'op': 'add', 'shape': 'cylinder', 'axis': 's',
             'p0': [s1, 0, 0], 'r': kafa[0] * d / 2,
             'length': kafa[1] * d}],
            {'diameter_mm': led.calc(d, 'gimbal_pins', fn, 'governed by '
                                     + k['pin']['governing']),
             'head_diameter_mm': led.rule(kafa[0] * d, 'PIN_HEAD_RULE')},
            'ring', safety={'shear_SF': k['pin']['shear_SF'],
                            'bending_SF': k['pin']['bending_SF'],
                            'bearing_pressure_mpa':
                            k['lug']['bearing_pressure_MPa'],
                            'bearing_limit_mpa':
                            k['lug']['bearing_pressure_limit_MPa'],
                            'target': g['sf']},
            interfaces=[{'kind': 'pin_joint', 'with': 'L31',
                         'load_case': cop}])
    # İtki çerçevesi: üst plaka, dört ayak, ayak halkası
    lg, fh = g['leg'], g['foot_ring']
    led.shape('L34-plate', 'thrust_frame_plate', '80_gimbal', 'mount',
              'structural', mal, frame(piv, [-1.0, 0, 0], wd), [
                  {'op': 'add', 'shape': 'cylinder', 'axis': 's',
                   'p0': [-h_p - 2 * t_y, 0, 0], 'r': g['plate_r_mm'],
                   'length': t_y}] + [dict(q, p0=[q['p0'][0] - t_y - 1]
                                           + q['p0'][1:], length=t_y + 3)
                                      for q in delik],
              {'thickness_mm': led.calc(t_y, 'yoke_plate', fn, 'same bridge '
                                        'moment as the yoke plate'),
               'diameter_mm': led.rule(2 * g['plate_r_mm'],
                                       'GIMBAL_BOLT_COUNT_RULE')},
              'engine', safety={'plate_SF': g['plate_SF'],
                                'target': g['sf']},
              interfaces=[{'kind': 'bolted_face', 'with': 'L32'},
                          {'kind': 'fillet_weld', 'with': 'L34-legs'}])
    az = [math.radians(45.0 + 90.0 * i) for i in range(4)]
    dx, dr = lg['x1_mm'] - lg['x0_mm'], lg['r1_mm'] - lg['r0_mm']
    uz = lg['outer_mm'] / dx
    p0 = [lg['x0_mm'] - uz * dx, lg['r0_mm'] - uz * dr, 0.0]
    p1 = [lg['x1_mm'] + uz * dx, lg['r1_mm'] + uz * dr, 0.0]
    buyuk = 4.0 * lg['outer_mm']
    led.shape('L34-legs', 'thrust_frame_leg', '80_gimbal', 'mount',
              'structural', mal, [frame([0, 0, 0], [1.0, 0, 0], [
                  0, math.cos(q), math.sin(q)]) for q in az], [
                  {'op': 'add', 'shape': 'strut', 'p0': p0, 'p1': p1,
                   'r': lg['outer_mm'] / 2},
                  {'op': 'cut', 'shape': 'strut', 'p0': p0, 'p1': p1,
                   'r': lg['inner_mm'] / 2},
                  {'op': 'cut', 'shape': 'box', 'min': [
                      lg['x0_mm'] - buyuk, lg['r0_mm'] - buyuk, -buyuk],
                   'max': [lg['x0_mm'], lg['r0_mm'] + buyuk, buyuk]},
                  {'op': 'cut', 'shape': 'box', 'min': [
                      lg['x1_mm'], lg['r1_mm'] - buyuk, -buyuk],
                   'max': [lg['x1_mm'] + buyuk, lg['r1_mm'] + buyuk,
                           buyuk]}],
              {'outer_diameter_mm': led.calc(
                  lg['outer_mm'], 'thrust_leg', fn, f"N = {lg['axial_n']:.0f}"
                  ' N: two of the four legs carry the thrust'),
               'inner_diameter_mm': led.rule(lg['inner_mm'],
                                             'LEG_BORE_RULE')},
              'engine', safety={'yield_SF': lg['yield_SF'],
                                'buckling_SF': lg['buckling_SF'],
                                'target': g['sf']},
              interfaces=[{'kind': 'fillet_weld', 'with': 'L34-plate'},
                          {'kind': 'fillet_weld', 'with': 'L34-foot'}])
    led.shape('L34-foot', 'thrust_frame_foot_ring', '80_gimbal', 'mount',
              'structural', mal, frame([fh['x0_mm'], 0, 0], [1.0, 0, 0],
                                       [0, 1.0, 0]), [
                  {'op': 'add', 'shape': 'revolve', 'profile': [
                      [0, fh['r_in_mm']], [fh['thickness_mm'],
                                           fh['r_in_mm']],
                      [fh['thickness_mm'], fh['r_out_mm']],
                      [0, fh['r_out_mm']]]}],
              {'thickness_mm': led.calc(
                  fh['thickness_mm'], 'foot_ring', fn, 'section h = 2b, or as '
                  'wide as the free land when that is narrower, under the '
                  'resultant at the head flange'),
               'required_width_mm': led.calc(fh['width_mm'], 'foot_ring', fn,
                                             'needed; the ring fills the '
                                             'free land of the flange face')},
              'engine', safety={'yield_SF': fh['yield_SF'],
                                'fits_land': fh['fits'], 'target': g['sf']},
              interfaces=[{'kind': 'full_penetration_weld',
                           'with': 'L12-dome'}],
              declared=['welded to the front face of the dome flange inside '
                        'the bolt circle; the flange itself is not rechecked '
                        'for this load'], extra={'supersedes': [
                            'L13', 'L13-stub']})
    grip = 2.0 * t_y
    b = straight_bolt(size, grip)
    q0 = np.cross([1.0, 0, 0], wd)
    fr = [frame(np.array([x_p + h_p, 0, 0]) + r_bc * (
        math.cos(q) * np.asarray(wd) + math.sin(q) * q0), [1.0, 0, 0], wd)
        for q in (math.pi / n_b * (2 * i + 1) for i in range(n_b))]
    fastener_set(led, 'L37-engine', 'gimbal_engine_joint', fr, size, b, grip,
                 'engine', 'gimbal_engine', 'gimbal_bolts',
                 hw['bolts']['property_class'])
    _emit_actuators(led, g, mal, fn)


def _emit_actuators(led, g, mal, fn):
    from hrma.analysis.bolted_joint import BOLT_CLEARANCE_HOLE_DIAMETER_MM
    ac = g['actuators']
    x_top = g['pivot_x_mm'] - g['pivot_height_mm'] - g['plate_mm']
    size, n_b, r_bc = g['bolt_size'], g['bolt_count'], g['bolt_circle_r_mm']
    hole = BOLT_CLEARANCE_HOLE_DIAMETER_MM[size]
    u, piv = np.asarray(g['u_dir']), [x_top, 0.0, 0.0]
    q0 = np.cross([1.0, 0, 0], u)
    acilar = [math.pi / n_b * (2 * i + 1) for i in range(n_b)]
    t_h = hub_thickness_mm(g)
    # Araç ara yüz plakası (gövdenin itki yapısı değil)
    led.shape('L35-hub', 'vehicle_interface_plate', '80_gimbal', 'mount',
              'structural', mal, frame(piv, [-1.0, 0, 0], u), [
                  {'op': 'add', 'shape': 'cylinder', 'axis': 's',
                   'p0': [0, 0, 0], 'r': g['hub_r_mm'], 'length': t_h}]
              + [{'op': 'cut', 'shape': 'cylinder', 'axis': 's', 'p0': [
                  -1.0, r_bc * math.cos(q), r_bc * math.sin(q)],
                  'r': hole / 2.0, 'length': t_h + 2.0} for q in acilar],
              {'thickness_mm': led.calc(t_h, 'bracket', fn, 'depth of the '
                                        'actuator arms'),
               'diameter_mm': led.rule(2 * g['hub_r_mm'], 'HUB_LAND_RULE')},
              'vehicle', interfaces=[
                  {'kind': 'bolted_face', 'with': 'L30'},
                  {'kind': 'vehicle_interface', 'with': None}],
              declared=['interface plate only: the vehicle thrust structure '
                        'behind it is not sized'])
    grip = g['plate_mm'] + t_h
    b = straight_bolt(size, grip)
    fr = [frame(np.array([x_top - t_h, 0, 0]) + r_bc * (
        math.cos(q) * u + math.sin(q) * q0), [1.0, 0, 0], u) for q in acilar]
    fastener_set(led, 'L37-vehicle', 'gimbal_vehicle_joint', fr, size, b,
                 grip, 'vehicle', 'gimbal_vehicle', 'gimbal_bolts',
                 g['hardware']['bolts']['property_class'])
    if ac['status'] != 'computed':
        led.skip('L36', 'gimbal_actuators', '80_gimbal', 'mount',
                 'structural', 'input_required', ac['reason'],
                 fields=ac.get('missing_inputs') or ())
        return
    d, goz, t2, kose = (ac['pin_mm'], ac['eye_mm'], ac['eye_thickness_mm'],
                        ac['half_width_mm'])
    ic = t2 / 2.0 + ac['gap_mm']
    kafa = LAYOUT_RULES['PIN_HEAD_RULE']['value']
    oran_b = LAYOUT_RULES['BRACKET_WIDTH_RULE']['value']
    for it in ac['items']:
        i, yon = it['index'], np.asarray(it['dir'])
        for uc in ('upper', 'lower'):
            kol = ac['arms'][uc]
            pim = np.asarray(it[f'{uc}_pin_mm'])
            # Çerçeve: s = +x, q = radyal, n = teğet (pim ekseni).
            sg = 1.0 if uc == 'upper' else -1.0
            fr = frame(pim, [sg, 0, 0], yon)
            r_a = float(np.linalg.norm(pim[1:]))
            hk = kol['depth_mm']
            # Kol pimin arkasında; çatal yanakları pime uzanır.
            geri = goz + 1.0
            kok_y = oran_b * kose
            if uc == 'upper':
                fr = frame(pim - np.array([geri, 0, 0]), [1.0, 0, 0], yon)
                ops = _bracket_plate(-hk, 0.0, kol['root_r_mm'] - r_a - 5.0,
                                     goz, kose, kok_y)
                pn = [geri, 0, 0]
                for q in (-kose, ic):
                    ops += [{'op': 'add', 'shape': 'box', 'min': [
                        0, -goz, q], 'max': [geri, goz, q + kose - ic]},
                        {'op': 'add', 'shape': 'cylinder', 'axis': 'n',
                         'p0': [geri, 0, q], 'r': goz,
                         'length': kose - ic}]
            else:
                # Alt kol flanş çevresinden çıkar; göz kolun UCUNDA çatalda.
                ops = _bracket_plate(-hk / 2, hk / 2, kol['root_r_mm'] - r_a
                                     - 5.0, -goz - 1.0, kose, kok_y)
                pn = [0, 0, 0]
                for q in (-kose, ic):
                    ops += [{'op': 'add', 'shape': 'box', 'min': [
                        -goz, -goz - 1.0, q], 'max': [goz, 0,
                                                      q + kose - ic]},
                        {'op': 'add', 'shape': 'cylinder', 'axis': 'n',
                         'p0': [0, 0, q], 'r': goz, 'length': kose - ic}]
            o = to_local_axis(fr)
            ops += [{'op': 'cut', 'shape': 'cylinder', 'axis': 'n',
                     'p0': [pn[0], 0, -kose - 1], 'r': d / 2,
                     'length': 2 * kose + 2},
                    {'op': 'cut', 'shape': 'cylinder', 'axis': 's',
                     'p0': [-3 * hk, o, 0], 'r': kol['root_r_mm'],
                     'length': 6 * hk + 50}]
            led.shape(
                f'L36-{i}-bracket-{uc}', f'actuator_{i}_bracket_{uc}',
                '80_gimbal', 'mount', 'structural', mal, fr, ops,
                {'width_mm': led.calc(2 * kose, 'actuator', fn, 'clevis over '
                                      'the rod eye with the swing gap'),
                 'depth_mm': led.calc(hk, 'bracket', fn,
                                      f"M = {kol['moment_n_mm']:.0f} N mm at "
                                      'the root'),
                 'pin_hole_mm': led.calc(d, 'actuator', fn, 'pin')},
                'vehicle' if uc == 'upper' else 'engine',
                safety={'yield_SF': sy_sf(g, kol, kose),
                        'target': g['sf']},
                interfaces=[{'kind': 'full_penetration_weld',
                             'with': 'L35-hub' if uc == 'upper' else 'L12'},
                            {'kind': 'pin_joint', 'with': f'L36-{i}'}])
            led.shape(
                f'L36-{i}-pin-{uc}', f'actuator_{i}_pin_{uc}', '80_gimbal',
                'mount', 'structural', mal,
                frame(pim, np.cross([1.0, 0, 0], yon), yon), [
                    {'op': 'add', 'shape': 'cylinder', 'axis': 's', 'p0': [
                        -kose - kafa[1] * d, 0, 0], 'r': d / 2,
                     'length': 2 * kose + 2 * kafa[1] * d}] + [
                    {'op': 'add', 'shape': 'cylinder', 'axis': 's',
                     'p0': [q, 0, 0], 'r': kafa[0] * d / 2,
                     'length': kafa[1] * d} for q in (
                         -kose - kafa[1] * d, kose)],
                {'diameter_mm': led.calc(d, 'actuator', fn, 'pin bending or '
                                         'the handling minimum')},
                'vehicle' if uc == 'upper' else 'engine',
                safety={'pin_SF': ac['pin_SF'], 'target': g['sf']})
            hw_k = ac['ball_half_width_mm']
            rk = ac['ball_radius_mm']
            led.shape(
                f'L36-{i}-ball-{uc}', f'actuator_{i}_rod_end_ball_{uc}',
                '80_gimbal', 'mount', 'structural', mal,
                frame(pim, np.cross([1.0, 0, 0], yon), yon), [
                    {'op': 'add', 'shape': 'sphere', 'axis': 's',
                     'p0': [0, 0, 0], 'r': rk},
                    {'op': 'cut', 'shape': 'cylinder', 'axis': 's',
                     'p0': [-2 * rk, 0, 0], 'r': d / 2, 'length': 4 * rk},
                    {'op': 'cut', 'shape': 'box', 'min': [
                        hw_k, -2 * rk, -2 * rk], 'max': [
                        3 * rk, 2 * rk, 2 * rk]},
                    {'op': 'cut', 'shape': 'box', 'min': [
                        -3 * rk, -2 * rk, -2 * rk], 'max': [
                        -hw_k, 2 * rk, 2 * rk]}],
                {'radius_mm': led.rule(rk, 'ROD_END_RULE')},
                'vehicle' if uc == 'upper' else 'engine', safety={
                    'bearing_pressure_mpa': ac['ball_pressure_mpa']})
        # Silindir ve mil (s ekseni üstten alta)
        fr = frame(it['upper_pin_mm'], [1.0, 0, 0], yon)
        r_i, r_o = ac['bore_mm'] / 2, ac['bore_mm'] / 2 + ac['tube_wall_mm']
        b0 = goz + ac['bore_mm'] / 2.0
        b1 = b0 + ac['body_length_mm']
        kapak = ac['bore_mm'] / 2.0
        led.shape(f'L36-{i}-body', f'actuator_{i}_cylinder', '80_gimbal',
                  'mount', 'structural', mal, fr, [
                      {'op': 'add', 'shape': 'cylinder', 'axis': 's',
                       'p0': [b0 - 0.0, 0, 0], 'r': r_o, 'length': b1 - b0},
                      {'op': 'add', 'shape': 'cylinder', 'axis': 's',
                       'p0': [b0, 0, 0], 'r': r_o + 2.0, 'length': kapak},
                      {'op': 'add', 'shape': 'cylinder', 'axis': 's',
                       'p0': [b1 - kapak, 0, 0], 'r': r_o + 2.0,
                       'length': kapak},
                      {'op': 'add', 'shape': 'box', 'min': [
                          0, -goz * .8, -t2 / 2], 'max': [b0 + 1, goz * .8,
                                                          t2 / 2]},
                      {'op': 'add', 'shape': 'cylinder', 'axis': 'n',
                       'p0': [0, 0, -t2 / 2], 'r': goz, 'length': t2},
                      {'op': 'cut', 'shape': 'cylinder', 'axis': 's',
                       'p0': [b0 + kapak * .8, 0, 0], 'r': r_i,
                       'length': b1 - b0 - 1.6 * kapak},
                      {'op': 'cut', 'shape': 'cylinder', 'axis': 's',
                       'p0': [b1 - kapak, 0, 0], 'r': ac['rod_mm'] / 2,
                       'length': kapak + 1},
                      {'op': 'cut', 'shape': 'sphere', 'axis': 'n',
                       'p0': [0, 0, 0], 'r': ac['ball_radius_mm']}],
                  {'bore_mm': led.calc(ac['bore_mm'], 'actuator', fn,
                                       f"F = {ac['force_n']:.0f} N x SF at "
                                       f"{ac['supply_mpa'] * 10:.1f} bar on "
                                       'the rod-side annulus'),
                   'wall_mm': led.calc(ac['tube_wall_mm'], 'actuator', fn,
                                       'hoop stress or 0.032 in handling '
                                       'minimum (SP-8123)'),
                   'length_mm': led.rule(ac['body_length_mm'],
                                         'ACTUATOR_BODY_RULE')},
                  f'actuator:{i}:body', safety={
                      'force_SF': ac['force_SF'], 'hoop_SF': ac['hoop_SF'],
                      'target': g['sf']},
                  interfaces=[{'kind': 'pin_joint',
                               'with': f'L36-{i}-bracket-upper'},
                              {'kind': 'sliding', 'with': f'L36-{i}-rod'}])
        boy = ac['neutral_length_mm']
        p_b = b0 + 0.5 * (b1 - b0)
        led.shape(f'L36-{i}-rod', f'actuator_{i}_rod', '80_gimbal', 'mount',
                  'structural', mal, fr, [
                      {'op': 'add', 'shape': 'cylinder', 'axis': 's',
                       'p0': [p_b, 0, 0], 'r': ac['rod_mm'] / 2,
                       'length': boy - p_b},
                      {'op': 'add', 'shape': 'cylinder', 'axis': 's',
                       'p0': [p_b, 0, 0], 'r': r_i, 'length': kapak},
                      {'op': 'add', 'shape': 'cylinder', 'axis': 'n',
                       'p0': [boy, 0, -t2 / 2], 'r': goz, 'length': t2},
                      {'op': 'cut', 'shape': 'sphere', 'axis': 'n',
                       'p0': [boy, 0, 0], 'r': ac['ball_radius_mm']}],
                  {'rod_diameter_mm': led.calc(ac['rod_mm'], 'actuator', fn,
                                               'Euler column over the '
                                               'longest pin-to-pin length'),
                   'stroke_mm': led.calc(ac['stroke_mm'], 'actuator', fn,
                                         'exact two-axis kinematics')},
                  f'actuator:{i}:rod', safety={
                      'buckling_SF': ac['rod_buckling_SF'],
                      'target': g['sf']},
                  declared=['spherical rod ends take '
                            f"{ac['misalignment_deg']:.1f} deg misalignment "
                            'at full deflection'])


def _bracket_plate(s0, s1, q0, q1, uc, kok):
    """Üçgen kol plakası (s kalınlığı) ve penceresi: iki ayak, ayak eni en
    az çatal eninin yarısı."""
    boy = q1 - q0
    disa = [[q0, -kok], [q1, -uc], [q1, uc], [q0, kok]]
    a, b = q0 + 0.12 * boy, q0 + 0.72 * boy
    y = lambda q: kok + (uc - kok) * (q - q0) / boy - uc     # noqa: E731
    return [{'op': 'add', 'shape': 'prism', 'polygon': disa, 'from': s0,
             'to': s1},
            {'op': 'cut', 'shape': 'prism', 'polygon': [
                [a, -y(a)], [b, -y(b)], [b, y(b)], [a, y(a)]],
             'from': s0 - 1.0, 'to': s1 + 1.0}]


def hub_thickness_mm(g):
    """Ara yüz plakasının kalınlığı: eyleyici kolunun derinliği + göz payı;
    eyleyici yoksa çatal plakasının iki katı."""
    ac = g['actuators']
    return (ac['hub_thickness_mm'] if ac['status'] == 'computed'
            else 2.0 * g['plate_mm'])


def to_local_axis(fr):
    """Motor ekseninin yerel q koordinatı (q radyal, n teğet çerçevede)."""
    o, q = np.asarray(fr['origin_mm']), np.asarray(fr['q_dir'])
    return -float(o[1:] @ q[1:])


def sy_sf(g, kol, kose):
    return g['yield_mpa'] / (6.0 * kol['moment_n_mm'] / (
        2.0 * kose * kol['depth_mm'] ** 2))
