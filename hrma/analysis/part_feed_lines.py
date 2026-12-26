"""Sıvı motorun besleme hatları: ölçü, malzeme, yük, emniyet (BESLEME-CAD).

Hat başına: araç ara yüzü flanşı → süzgeç / ana vana → dirsek → esnek mafsal 1
→ gimbal düzleminde çeyrek daire sargı → esnek mafsal 2 → dirsekler → motorun
giriş ağzı (``L04``). Bu modül OCC kullanmaz: şekli ``placed_csg`` ve
``sweep_pipe`` kayıtlarıyla tarif eder, katıyı ``hrma.export.cad_feed_system``
kurar.

Gimbal geçişi
-------------
NASA SP-8123 (1977) s. 17-18, Şekil 5 "wraparound duct": her gimbal ekseninin
üstüne bir esnek mafsal konur. Birinci mafsalın dönme ekseni araç tarafındaki
gimbal ekseni (U), ikincisininki motor tarafındaki eksen (W) ile AYNI
doğrudur; aradaki boru gimbal halkasıyla birlikte döner. Bu yüzden her mafsal
yalnız kendi ekseninde, tam gimbal açısı kadar bükülür; kayma ve eksenel
uzama yoktur (SP-8123 §3.1.1.2).

Kaynaklar
---------
* Cidar: ``pipe_stress`` (B31.3 Eş. 3a, su koçu tepesiyle), ithal.
* Bükme yarıçapı: 1,5·D_o (SP-8123 malzeme tablosu, 300 serisi paslanmaz;
  Crane TP-410 uzun dirsek). Alaşım tablosu ``BEND_RADIUS_MIN_OD``.
* Körük: Huzel & Huang, NASA SP-125 (1967) s. 375-379, Denk. 9-22 … 9-46 ve
  Tablo 9-9; örnek hesap 9-4 ile sınanır (sayfa görüntüsünden okundu).
* Flanş: ``part_flange_joint`` (SP-125 §9.4 halka yöntemi), ithal.
* Conta: ``part_seals`` (SP-125 Tablo 9-5 / 9-6), ithal.
* Süzgeç alanı: SP-8123 §3.4.1.5 (kayıp en dar kesitte, orifis denklemi).
* Küresel vana: SP-125 s. 298 ("up to about 50000-lb thrust", 3 inçe kadar).

Hesaplanmayan her ölçü ``LAYOUT_RULES``ta adıyla ``assumed`` durur. Kullanıcıya
görünen metinler İngilizcedir.
"""

import math
from typing import Dict, List, Optional

import numpy as np

from hrma.analysis import part_flange_joint as pf
from hrma.analysis import part_retention as pr
from hrma.analysis import part_seals as ps_seal
from hrma.analysis.bolted_joint import BOLT_CLEARANCE_HOLE_DIAMETER_MM
from hrma.analysis.feed_route import (_segment_point, not_computed,
                                      route_from_corners)
from hrma.analysis.gimbal_hardware import (GIMBAL_BEARING_PRACTICE,
                                           size_pin_and_lugs)
from hrma.analysis.pipe_stress import (analyze_pipe_stress, pipe_section,
                                       size_pipe_wall, size_wall_with_surge)
from hrma.analysis.water_hammer import (FLUID_PROPERTIES,
                                        MAWP_YIELD_SAFETY_FACTOR)
from hrma.constants import G_0, PA_PER_PSI
from hrma.data import fastener_tables as ft
from hrma.data.materials_db import canonical_name, get_material

__all__ = ['FeedLedger', 'LAYOUT_RULES', 'SOURCES', 'NOT_MODELLED',
           'bellows_response', 'design_bellows', 'design_line',
           'design_flange', 'design_filter', 'design_valve', 'size_parts',
           'frame', 'to_global', 'route_frame', 'line_inputs']

GENERATOR_ID = 'hrma.analysis.part_feed_lines.size_parts'
MM = 1e3

# ---------------------------------------------------------------------------
# Körük katsayıları (SP-125 s. 374-379)
# ---------------------------------------------------------------------------
#: Kat etkileşim katsayısı C_p (s. 374): 1 kat, 2 kat, 3 ve üstü.
PLY_FACTOR = {1: 1.00, 2: 0.90, 3: 0.85}
#: Şekil 9-22, %20 incelme (örnek 9-4'te basılı okumalar): şişme, hareket,
#: yay sabiti denklemlerindeki C_t.
THINNING_20 = {'bulge': 1.36, 'motion': 1.00, 'spring': 0.72}
#: Tablo 9-9 [psi]: akma, sınır şişme gerilmesi (t <= 0,012 in; t >= 0,013
#: in), izinli hareket gerilmesi (1e3, 1e4, 1e5 çevrim).
BELLOWS_TABLE_9_9 = {
    'inconel_718': (170e3, 190e3, 150e3, (160e3, 150e3, 138e3)),
}
BELLOWS_THIN_PLY_M = 0.012 * 0.0254
#: Örnek 9-4: yüksek basınçta hareket gerilmesi = 0,36 x sınır şişme.
MOTION_STRESS_PRACTICE = 0.36
#: Denk. 9-45.
BELLOWS_MAX_OD_RATIO = 1.35
#: Kararlılık (Denk. 9-42) emniyeti: örnek 9-4'te 1,76 bırakılmıştır; burada
#: deponun akma emniyeti alt sınırdır.
BELLOWS_STABILITY_SF = MAWP_YIELD_SAFETY_FACTOR
#: Kat kalınlığı arama adımı [mm] (en küçük folyo kalınlığı varsayım).
PLY_SEARCH_MM = (0.10, 0.50, 0.01)

#: SP-8123 malzeme tablosu (3 in x 0,060 in boru): en küçük bükme yarıçapı/D_o.
BEND_RADIUS_MIN_OD = {'ss_304': 1.5, 'ss_316': 1.5, 'aluminum_6061': 1.5,
                      'inconel_718': 2.3, 'inconel_625': 2.3}
#: Orifis boşaltma katsayısı (keskin kenar; White, Akışkanlar Mekaniği).
ORIFICE_CD = 0.60

LAYOUT_RULES: Dict[str, Dict] = {k: dict(
    v, **{'class': 'layout', 'replaced_by': None}) for k, v in {
        'BEND_RADIUS_RULE': {
            'value': 1.5, 'constant': 'part_feed_lines.BEND_RADIUS_MIN_OD',
            'text': 'bend radius = the smallest ratio of the SP-8123 material '
                    'table for this alloy (1.5 OD for 300-series steel)'},
        'WELD_STRAIGHT_RULE': {
            'value': 0.5, 'constant': 'part_feed_lines.LAYOUT_RULES',
            'text': 'assumed: straight pipe of half an outside diameter next '
                    'to every butt weld'},
        'WRAP_CLEARANCE_RULE': {
            'value': 6.0, 'constant': 'part_feed_lines.LAYOUT_RULES',
            'text': 'assumed: 6 mm between neighbouring moving envelopes on '
                    'the gimbal axes'},
        'INTERFACE_LENGTH_RULE': {
            'value': 1.0, 'constant': 'part_feed_lines.LAYOUT_RULES',
            'text': 'assumed: all lines end in one vehicle interface plane, '
                    'placed by the longest vehicle-side stack'},
        'BALL_SEAT_RULE': {
            'value': (0.10, 15.0), 'constant': 'part_feed_lines.LAYOUT_RULES',
            'text': 'assumed: ball seat land = 0.1 bore; the closed ball '
                    'keeps 15 deg between the bore edge and the seat'},
        'VALVE_FRICTION_RULE': {
            'value': (0.10, 2.5), 'constant': 'part_feed_lines.LAYOUT_RULES',
            'text': 'assumed: seat friction 0.1; actuator torque = 2.5 x the '
                    'breakaway torque (SP-125 p. 297 gives two to three '
                    'times); crank arm = ball radius'},
        'FILTER_AREA_RULE': {
            'value': (0.40, 4.0), 'constant': 'part_feed_lines.LAYOUT_RULES',
            'text': 'assumed: open fraction of the filter support 0.40 and '
                    '4 x the clean area for dirt'},
        'FILTER_CONE_RULE': {
            'value': 30.0, 'constant': 'part_feed_lines.LAYOUT_RULES',
            'text': 'assumed: 30 deg half-angle cones on the filter housing'},
        'BOSS_RULE': {
            'value': (4.0, 1.0), 'constant': 'part_feed_lines.LAYOUT_RULES',
            'text': 'assumed: 4 mm sensing hole, boss as high as one pipe '
                    'radius; the port thread is not drawn'},
        'CLAMP_RULE': {
            'value': (12.0, 'M5'), 'constant': 'part_feed_lines.LAYOUT_RULES',
            'text': 'assumed: 12 mm wide split clamp with two M5 bolts'},
        'PIN_HEAD_RULE': {
            'value': (1.4, 0.3), 'constant': 'part_feed_lines.LAYOUT_RULES',
            'text': 'assumed: pin head 1.4 d wide and 0.3 d thick on both '
                    'ends (retainer not detailed)'},
    }.items()}

SOURCES: Dict[str, Dict] = {
    'method:pipe_wall': {
        'kind': 'solver', 'text': 'pressure wall at the water-hammer design '
        'peak', 'citation': 'ASME B31.3 eq. (3a) via hrma pipe_stress '
        '(standard text not opened)', 'page': None,
        'confidence': 'page_not_verified'},
    'method:bellows': {
        'kind': 'solver', 'text': 'formed bellows: bulging, motion, hoop and '
        'squirm', 'citation': 'NASA SP-125 (Huzel & Huang 1967) eq. 9-22 to '
        '9-46, table 9-9, sample calculation 9-4', 'page': '374-379',
        'confidence': 'page_image_read'},
    'method:hinge': {
        'kind': 'solver', 'text': 'pin and lugs of the bellows restraint '
        'under the pressure separating load', 'citation':
        'AFFDL-TR-69-42 ch. 9 via hrma gimbal_hardware; separating load '
        'NASA SP-125 eq. 9-25', 'page': '376', 'confidence': 'text_read'},
    'method:line_flange': {
        'kind': 'solver', 'text': 'loose-ring flange and bolts, '
        'self-energised seal', 'citation': 'NASA SP-125 eq. 9-1 to 9-18 via '
        'hrma part_flange_joint', 'page': '361-369',
        'confidence': 'text_read'},
    'method:filter': {
        'kind': 'solver', 'text': 'filter open area from the loss coefficient '
        'of the pressure budget: all loss at the smallest area, orifice '
        'equation', 'citation': 'NASA SP-8123 sec. 3.4.1.5', 'page': '143',
        'confidence': 'text_read'},
    'method:ball_valve': {
        'kind': 'solver', 'text': 'ball radius that clears the seat when '
        'closed; body wall by the pressure rule', 'citation':
        'geometry; NASA SP-125 p. 298 (ball valves up to 50 000 lb thrust '
        'and 3 in)', 'page': '298', 'confidence': 'text_read'},
    'method:area_replacement': {
        'kind': 'solver', 'text': 'boss wall replaces the metal cut by the '
        'sensing hole', 'citation': 'ASME VIII-1 UG-37 (as used in '
        'hrma part_manifold)', 'page': None,
        'confidence': 'page_not_verified'},
    'method:route': {
        'kind': 'solver', 'text': 'wraparound duct: one flexible joint on '
        'each gimbal axis', 'citation': 'NASA SP-8123 fig. 5',
        'page': '17-18', 'confidence': 'text_read'},
    'method:bracket': {
        'kind': 'solver', 'text': 'bracket as a cantilever under the inertia '
        'load of the pipe it holds', 'citation': 'Euler-Bernoulli beam',
        'page': None, 'confidence': 'elementary'},
}

NOT_MODELLED = {
    'valve_internals': 'the valve is an envelope: ball, bore and body wall '
                       'only; seats, seals, bearings and stem are not drawn',
    'bellows_flow': 'flow-induced bellows vibration (SP-8123 3.2.1.2.2) and '
                    'an internal liner are NOT evaluated',
    'elastic_line_reaction': 'the elastic reaction of the hard pipe runs is '
                             'zero in this kinematic scheme and is not '
                             'computed for misalignment',
    'sensors': 'pressure and temperature transducers are NOT drawn; only '
               'their bosses',
    'stage_side': 'everything ahead of the vehicle interface plane is NOT '
                  'drawn; the length left in the pressure budget is reported',
}


# ---------------------------------------------------------------------------
# Kayıt defteri
# ---------------------------------------------------------------------------
class FeedLedger(pr.Ledger):
    """``pr.Ledger`` + serbest yerleşimli katı kayıtları.

    ``placed_csg``: yerel (s, q, n) çerçevesinde ilkel şekillerin birleşim ve
    farkı; ``frames`` birden çoksa aynı katı her çerçevede tekrarlanır.
    ``motion``: parçanın hangi gövdeyle hareket ettiği (``vehicle``,
    ``ring``, ``engine``, ``joint:<hat>:<n>``, ``actuator:<n>:<body|rod>``).
    """

    def shape(self, pid, name, group, role, cls, material, frames, ops, dims,
              motion, declared=(), safety=None, interfaces=(), extra=None):
        from hrma.export.motor_assembly import (NON_LOAD_BEARING_CLASSES,
                                                ROLE_COLORS)
        frames = [frames] if isinstance(frames, dict) else list(frames)
        rec = {'id': pid, 'name': name, 'group': group, 'role': role,
               'class': cls, 'material': material,
               'load_bearing': cls not in NON_LOAD_BEARING_CLASSES,
               'color': ROLE_COLORS[role], 'drawn': True, 'geometry': {
                   'kind': 'placed_csg', 'frames': frames, 'ops': ops},
               'dims': dims, 'face_tags': {}, 'motion': motion,
               'declared': list(declared), 'safety': safety or {},
               'interfaces': list(interfaces), 'count': len(frames)}
        if extra:
            rec.update(extra)
        self.parts.append(rec)
        return rec

    def pipe(self, pid, name, material, route, s0, s1, d_i, d_o, dims,
             motion, bosses=(), declared=(), safety=None, interfaces=()):
        from hrma.export.motor_assembly import ROLE_COLORS
        rec = {'id': pid, 'name': name, 'group': '70_feed', 'role': 'feed',
               'class': 'flow_path', 'load_bearing': True,
               'material': material, 'color': ROLE_COLORS['feed'],
               'drawn': True, 'geometry': {
                   'kind': 'sweep_pipe', 'route': route, 's0_mm': s0,
                   's1_mm': s1, 'inner_diameter_mm': d_i,
                   'outer_diameter_mm': d_o, 'bosses': list(bosses)},
               'dims': dims, 'face_tags': {}, 'motion': motion,
               'declared': list(declared), 'safety': safety or {},
               'interfaces': list(interfaces), 'count': 1,
               'volume_mm3': math.pi / 4.0 * (d_o ** 2 - d_i ** 2)
               * (s1 - s0)}
        self.parts.append(rec)
        return rec


def frame(origin, s, q):
    """Yerel çerçeve: ``s`` ve ona dik ``q``; ``n = s x q``."""
    s = np.asarray(s, float) / np.linalg.norm(s)
    q = np.asarray(q, float)
    q = q - s * float(q @ s)
    n = np.linalg.norm(q)
    if n < 1e-9:
        raise ValueError('frame axes are parallel')
    return {'origin_mm': [float(v) for v in origin],
            's_dir': s.tolist(), 'q_dir': (q / n).tolist()}


def to_global(f, p):
    """Yerel (s, q, n) noktasını motor eksenlerine taşır."""
    s, q = np.asarray(f['s_dir']), np.asarray(f['q_dir'])
    return np.asarray(f['origin_mm']) + p[0] * s + p[1] * q \
        + p[2] * np.cross(s, q)


def route_mm(corners_mm, radius_mm):
    """``feed_route.route_from_corners`` (metreyle) ve mm dökümü."""
    r = route_from_corners([[c / MM for c in p] for p in corners_mm],
                           radius_mm / MM)
    return r


def route_frame(route, s_mm, q_hint):
    """Güzergâhın ``s`` istasyonunda çerçeve (s = akış yönü)."""
    s = s_mm / MM
    for seg in route['segments']:
        if s <= seg['s0_m'] + seg['length_m'] + 1e-12:
            u = min(max(s - seg['s0_m'], 0.0), seg['length_m'])
            p = _segment_point(seg, u) * MM
            t = np.asarray(seg['direction'])
            if seg['kind'] == 'bend':
                a = u / seg['radius_m']
                t = t * math.cos(a) + np.asarray(seg['normal']) * math.sin(a)
            return frame(p, t, q_hint)
    raise ValueError('station beyond the route')


# ---------------------------------------------------------------------------
# Körük (SP-125)
# ---------------------------------------------------------------------------
def bellows_response(*, d_i, h, t, plies, pitch, convolutions, pressure,
                     modulus, angle_deg) -> Dict:
    """Verilen körüğün gerilme, rijitlik ve kararlılığı (tutarlı birim)."""
    d_o = d_i + 2.0 * h
    d_m = math.sqrt((d_i ** 2 + d_o ** 2) / 2.0)
    c_p = PLY_FACTOR[min(plies, 3)]
    la = (convolutions - 0.5) * pitch + plies * t
    ra = (1.49 * THINNING_20['spring'] * c_p * plies * modulus * d_i * t ** 3
          / (convolutions * h ** 3))                                  # 9-22
    e_b = d_m * math.sin(math.radians(angle_deg)) / 2.0                # 9-30
    return {
        'outer_diameter': d_o, 'mean_diameter': d_m, 'live_length': la,
        'bulge_stress': THINNING_20['bulge'] * pressure * h ** 2
        / (2.0 * plies * t ** 2),                                      # 9-24
        'hoop_stress': pressure * d_m / (2.0 * plies * t)
        / (0.57 + 2.0 * h / pitch),                                    # 9-26
        'motion_stress': 1.40 * THINNING_20['motion'] * modulus * t * e_b
        / (convolutions * h ** 2),                                     # 9-27
        'axial_rate': ra, 'equivalent_deflection': e_b,
        'bending_rate_per_deg': ra * d_m ** 2 / 458.4,                 # 9-29
        'critical_pressure': 5.02 * ra / (la * d_o / d_i),             # 9-42
        'separating_load': pressure * math.pi / 4.0 * d_m ** 2,        # 9-25
    }


def design_bellows(*, pipe_od_mm, pressure_mpa, angle_deg,
                   material='inconel_718') -> Dict:
    """En kısa körük: şişme, hareket, çember, kararlılık ve biçim sınırları.

    Dalga yüksekliği şişme ve biçim sınırının küçüğüdür; dalga sayısı izinli
    hareket gerilmesinden çıkar. Ölçüler mm, gerilmeler MPa.
    """
    if material not in BELLOWS_TABLE_9_9:
        return not_computed(f"no bellows allowables for '{material}' in "
                            'NASA SP-125 table 9-9', ['bellows_material'])
    mal = get_material(material)
    e_mod = float(mal['elastic_modulus']) / 1e6
    sy_psi, thin, thick, motion = BELLOWS_TABLE_9_9[material]
    psi = PA_PER_PSI / 1e6
    best = None
    t0, t1, dt = PLY_SEARCH_MM
    for plies in (1, 2, 3):
        for i in range(int(round((t1 - t0) / dt)) + 1):
            t = t0 + i * dt
            lim = (thin if t / MM <= BELLOWS_THIN_PLY_M else thick) * psi
            h = min(0.5 * (BELLOWS_MAX_OD_RATIO - 1.0) * pipe_od_mm,
                    t * math.sqrt(2.0 * plies * lim / (
                        THINNING_20['bulge'] * pressure_mpa)))
            pitch = (8.0 + 2.0 * plies) * t                            # 9-46
            s_m = min(MOTION_STRESS_PRACTICE * lim, motion[1] * psi)
            e_b = bellows_response(
                d_i=pipe_od_mm, h=h, t=t, plies=plies, pitch=pitch,
                convolutions=1, pressure=pressure_mpa, modulus=e_mod,
                angle_deg=angle_deg)
            n = max(3, math.ceil(e_b['motion_stress'] / s_m - 1e-9))
            r = bellows_response(
                d_i=pipe_od_mm, h=h, t=t, plies=plies, pitch=pitch,
                convolutions=n, pressure=pressure_mpa, modulus=e_mod,
                angle_deg=angle_deg)
            sf = r['critical_pressure'] / pressure_mpa
            if sf < BELLOWS_STABILITY_SF or h < 2.0 * plies * t:
                continue
            r.update(plies=plies, ply_mm=t, height_mm=h, pitch_mm=pitch,
                     convolutions=n, root_diameter_mm=pipe_od_mm,
                     stability_SF=sf, bulge_limit_mpa=lim,
                     motion_limit_mpa=s_m, yield_mpa=sy_psi * psi,
                     hoop_SF=sy_psi * psi / r['hoop_stress'],
                     allowable_angle_deg=math.degrees(math.asin(min(
                         1.0, math.sin(math.radians(angle_deg)) * motion[1]
                         * psi / r['motion_stress']))) if angle_deg else None)
            if r['hoop_SF'] < MAWP_YIELD_SAFETY_FACTOR:
                continue
            if best is None or r['live_length'] < best['live_length'] - 1e-9:
                best = r
    if best is None:
        return not_computed('no ply thickness up to 0.5 mm in three plies '
                            'passes the SP-125 bellows checks at '
                            f'{pressure_mpa:.4g} MPa')
    return dict(best, status='computed', material=material,
                pressure_mpa=pressure_mpa, angle_deg=angle_deg)


def design_hinge(bellows, material, sf) -> Dict:
    """Körüğün ayırma yükünü taşıyan mafsal: pim, kulak, halka plaka."""
    f = bellows['separating_load']
    lug = size_pin_and_lugs(
        pivot_reaction_N=f / 2.0, pin_material=material,
        lug_material=material, safety_factor=sf, gimbal_type='cross',
        bearing_pressure_Pa=GIMBAL_BEARING_PRACTICE['cross'][2])
    if lug['status'] != 'computed':
        return lug
    d = lug['pin']['diameter_mm']
    k = lug['lug']
    t2, t1, g = k['inner_thickness_mm'], k['outer_thickness_mm'], k['gap_mm']
    q_mid = bellows['outer_diameter'] / 2.0 + 1.5 + t1 + g + t2 / 2.0
    r_pipe = bellows['root_diameter_mm'] / 2.0
    # Plaka: iki kulaktan gelen F/2, boru çevresine kadar konsol; genişlik
    # kulak genişliği alınır (halkanın yanlara yayması sayılmaz).
    w = max(k['width_mm'], 2.0 * r_pipe)
    sy = float(get_material(material)['yield_strength']) / 1e6
    m = f / 2.0 * (q_mid - r_pipe)
    t_p = max(math.sqrt(6.0 * m * sf / (w * sy)), 2.0)
    sigma = 6.0 * m / (w * t_p ** 2)
    kafa = LAYOUT_RULES['PIN_HEAD_RULE']['value']
    q_out = q_mid + t2 / 2.0 + g + t1
    return {'status': 'computed', 'separating_load_n': f, 'pin_mm': d,
            'inner_mm': t2, 'outer_mm': t1, 'gap_mm': g, 'q_mid_mm': q_mid,
            'q_out_mm': q_out, 'half_q_mm': q_out + kafa[1] * d,
            'edge_mm': k['edge_distance_mm'], 'width_mm': k['width_mm'],
            'plate_mm': t_p, 'plate_width_mm': w, 'plate_SF': sy / sigma,
            'pin_shear_SF': lug['pin']['shear_SF'],
            'pin_bending_SF': lug['pin']['bending_SF'],
            'lug_SF': min(k['bearing_SF'], k['net_section_SF'],
                          k['shear_out_SF']),
            'bearing_pressure_mpa': k['bearing_pressure_MPa'],
            'half_length_mm': bellows['live_length'] / 2.0 + t_p
            + 0.25 * bellows['root_diameter_mm']}


# ---------------------------------------------------------------------------
# Flanş, süzgeç, vana
# ---------------------------------------------------------------------------
def design_flange(*, bore_mm, pipe_od_mm, load_wall_mm, pressure_mpa,
                  material, sf, temperature_k, fluid) -> Dict:
    """Kaynak boyunlu flanş çifti: en küçük cıvata, sonra halka kalınlığı."""
    mal = get_material(material)
    sy = float(mal['yield_strength']) / 1e6
    comp = ps_seal.compound_for([fluid])
    soguk = ps_seal.service_check(temperature_k, pressure_mpa * 1e6,
                                  'elastomer')
    metal = not (comp['compound'] and comp['compatible']
                 and soguk['temperature_ok'])
    if metal:
        gland = ps_seal._metal_gland(bore_mm)
        if gland is None:
            return not_computed('no metal O-ring row in SP-125 table 9-6 '
                                f'covers a {bore_mm:g} mm bore')
        w = gland['groove_width_mm']
        g_in = max(bore_mm / 2.0 + 1.0,
                   gland['table_nominal_in'] * 25.4 / 2.0 - w)
    else:
        kesit = 0.103 if bore_mm > 20.0 else 0.070
        gland = ps_seal.face_gland(kesit)
        w = gland['groove_width_mm']
        g_in = bore_mm / 2.0 + w
    g_out = g_in + w
    shell = {'yield': sy, 'props': mal, 'r_bore': bore_mm / 2.0,
             'wall': (pipe_od_mm - bore_mm) / 2.0, 'r_outer': pipe_od_mm / 2,
             'load_wall': load_wall_mm}
    best = None
    for size in ('M5', 'M6', 'M8', 'M10', 'M12'):
        hole = BOLT_CLEARANCE_HOLE_DIAMETER_MM[size]
        wr = pf.wrench_radius_mm(size)
        r_b = max(pipe_od_mm / 2.0 + 1.0 + wr,
                  g_out + 1.0 + hole / 2.0)
        r_o = r_b + max(pf.EDGE_DISTANCE_FACTOR * float(size[1:]),
                        ft.PLAIN_WASHER[size]['d2'] / 2.0 + 1.0)
        for cls in ('8.8', '10.9', '12.9'):
            for n in (4, 6, 8, 12):
                if 2.0 * r_b * math.sin(math.pi / n) < pf.min_pitch_mm(size):
                    continue
                d_c = 0.5 * (pipe_od_mm + 2.0 * r_o)
                geo = {'outer_r': r_o, 'hole_d': hole, 'seal_d': 2.0 * g_out,
                       'bolt_circle_d': 2.0 * r_b}
                ring = pf._flange_thickness(
                    pressure_mpa, sf, shell, geo,
                    gland['groove_depth_mm'] * 2.0)
                if ring is None:
                    continue
                t = ring['thickness_mm']
                yuk = pf.hh_bolt_load(pressure_mpa, bore_mm, 2.0 * g_out,
                                      d_c, pf.FLANGE_FACTOR_BOLTS)['W_b']
                pul = ft.PLAIN_WASHER[size]['h']
                b = pf.evaluate_bolts(size, cls, n, 2.0 * t, yuk,
                                      [(material, sy, 0.0)], sf)
                if not b['ok']:
                    continue
                grip = 2.0 * t + 2.0 * pul
                boy = ft.select_bolt_length(
                    size, grip, grip + ft.HEX_NUT[size]['m']
                    + 2.0 * ft.THREAD_PITCH_MM[size])
                if boy is None:
                    continue
                agirlik = r_o ** 2 * t
                if best is None or agirlik < best['score']:
                    best = {'score': agirlik, 'status': 'computed',
                            'size': size, 'property_class': cls, 'count': n,
                            'hole_mm': hole, 'bolt_circle_r_mm': r_b,
                            'outer_r_mm': r_o, 'thickness_mm': t,
                            'bolt': boy, 'bolt_load_n': yuk,
                            'bolt_SF': b['safety_factors'],
                            'ring_SF': ring['safety_factors'],
                            'groove_in_mm': g_in, 'groove_out_mm': g_out,
                            'gland': gland, 'metal_seal': metal,
                            'compound': comp['compound'],
                            'bore_mm': bore_mm, 'pipe_od_mm': pipe_od_mm}
                break
            else:
                continue
            break
    return best or not_computed('no bolt size from M5 to M12 closes this '
                                'line flange', ['pipe_material'])


def design_filter(*, bore_mm, loss_k, wall_of) -> Dict:
    """Süzgeç: açık alan kayıp katsayısından, boy açık alandan."""
    phi, kir = LAYOUT_RULES['FILTER_AREA_RULE']['value']
    a = math.pi / 4.0 * bore_mm ** 2
    a_open = a / (ORIFICE_CD * math.sqrt(loss_k))
    d_e = bore_mm
    boy = a_open * kir / phi / (math.pi * d_e)
    d_h = math.sqrt(bore_mm ** 2 + (d_e + 2.0) ** 2)   # halka alanı = hat
    et = wall_of(d_h)
    if et is None:
        return not_computed('the filter housing wall could not be sized')
    koni = (d_h - bore_mm) / 2.0 / math.tan(math.radians(
        LAYOUT_RULES['FILTER_CONE_RULE']['value']))
    return {'status': 'computed', 'open_area_mm2': a_open,
            'element_length_mm': boy, 'element_diameter_mm': d_e,
            'housing_bore_mm': d_h, 'housing_wall_mm': et,
            'cone_length_mm': koni, 'loss_coefficient': loss_k}


def design_valve(*, bore_mm, pressure_mpa, shut_pressure_mpa, wall_of,
                 material) -> Dict:
    """Küresel vana zarfı: küre, gövde cidarı, tahrik silindiri."""
    oran, pay = LAYOUT_RULES['BALL_SEAT_RULE']['value']
    mu, kat = LAYOUT_RULES['VALVE_FRICTION_RULE']['value']
    d_s = bore_mm * (1.0 + 2.0 * oran)
    hedef = math.radians(90.0 - pay)
    lo, hi = d_s / 2.0 * 1.0001, 5.0 * d_s
    for _ in range(80):
        r = 0.5 * (lo + hi)
        f = math.asin(bore_mm / 2.0 / r) + math.asin(d_s / 2.0 / r)
        lo, hi = (r, hi) if f > hedef else (lo, r)
    r_b = pr.ceil_step(hi)
    ic = r_b + 1.0
    et = wall_of(2.0 * ic)
    if et is None:
        return not_computed('the valve body wall could not be sized')
    f_seat = math.pi / 4.0 * d_s ** 2 * shut_pressure_mpa
    tork = mu * f_seat * r_b                     # N mm
    f_pis = kat * tork / r_b
    cap = math.sqrt(4.0 * f_pis / (math.pi * shut_pressure_mpa))
    strok = 2.0 * r_b * math.sin(math.pi / 4.0)
    sy = float(get_material(material)['yield_strength']) / 1e6
    mil = (16.0 * kat * tork * MAWP_YIELD_SAFETY_FACTOR
           / (math.pi * sy / math.sqrt(3.0))) ** (1.0 / 3.0)
    return {'status': 'computed', 'ball_radius_mm': r_b,
            'seat_diameter_mm': d_s, 'cavity_radius_mm': ic,
            'body_wall_mm': et, 'breakaway_torque_n_m': tork / 1e3,
            'actuator_force_n': f_pis, 'actuator_bore_mm': cap,
            'actuator_stroke_mm': strok, 'stem_diameter_mm': mil,
            'actuator_wall_mm': wall_of(cap) or et}


# ---------------------------------------------------------------------------
# Girdiler
# ---------------------------------------------------------------------------
SIDES = {'ox': ('oxidizer_line', 'pump_discharge_pressure_ox',
                'oxidizer_type', 'oxidizer_density', 'L04-ox'),
         'fuel': ('fuel_line', 'pump_discharge_pressure_fuel', 'fuel_type',
                  'fuel_density', 'L04-fuel')}


def line_inputs(motor_data, side) -> Dict:
    """Motor yanıtından bir itici hattının girdileri; eksikler adıyla."""
    from hrma.engines import liquid_rocket_engine as lre
    hat, p_alan, akis, rho_alan, giris = SIDES[side]
    kok = f'feed_system.pressure_drops.{hat}'
    al = {}
    for ad, yol in (
            ('bore_mm', f'{kok}.line_diameter_mm'),
            ('velocity_m_s', f'{kok}.line_velocity_m_s'),
            ('count', f'{kok}.n_parallel_lines'),
            ('friction', f'{kok}.friction_factor'),
            ('budget_line_bar', f'{kok}.feed_lines'),
            ('budget_filter_bar', f'{kok}.filters'),
            ('density', rho_alan)):
        al[ad], al[ad + '_field'] = pr.lookup(motor_data, (yol,))
    for yol in (f'detailed_feed_system.valve_feedline.{hat}'
                '.inlet_pressure_bar',
                f'feed_system.pressure_drops.{p_alan}'):
        al['pressure_bar'], al['pressure_bar_field'] = pr.lookup(
            motor_data, (yol,))
        if al['pressure_bar'] is not None:
            break
    al['material'] = pr.lookup_raw(
        motor_data, f'detailed_feed_system.valve_feedline.{hat}'
        '.pipe_structural_material')
    al['fluid'] = lre.WATER_HAMMER_FLUID_KEY.get(
        str(motor_data.get(akis)).lower())
    al['temperature_k'] = (FLUID_PROPERTIES.get(al['fluid']) or {}).get(
        'vapor_pressure_ref_K')
    # Girilen hat boyu yanıttadır; boş bırakıldıysa beyanlı varsayım.
    al['budget_length_m'] = pr.lookup(
        motor_data, (f'{kok}.line_length_m',))[0] \
        or lre.FEED_LINE_LENGTH_DEFAULT_M
    al['budget_elbows'] = lre.FEED_ELBOW_COUNT
    al['k_elbow'], al['k_filter'] = lre.FEED_K_ELBOW, lre.FEED_K_FILTER
    al['missing'] = [al.get(k + '_field') or (
        f'{kok}.{k}') for k in ('bore_mm', 'velocity_m_s', 'pressure_bar',
                                'density', 'material', 'fluid',
                                'temperature_k') if al.get(k) is None]
    al['inlet_prefix'] = giris
    return al


def design_line(motor_data, side, *, angle_deg, material=None, sf=None,
                hinge_material='inconel_718') -> Dict:
    """Bir itici hattının kesiti, körüğü, mafsalı, flanşı, vanası, süzgeci.
    Güzergâhtan bağımsızdır; gimbal ölçülmeden önce çağrılır."""
    g = line_inputs(motor_data, side)
    mat = canonical_name(material or g['material']) if (
        material or g['material']) else None
    if mat is None and 'material' not in ' '.join(g['missing']):
        g['missing'].append('pipe_material')
    if angle_deg is None:
        g['missing'].append('gimbal_range')
    if g['missing']:
        return dict(not_computed('the feed line parts need inputs the '
                                 'solution does not publish', g['missing']),
                    side=side, inputs=g)
    sf = sf or MAWP_YIELD_SAFETY_FACTOR
    if mat not in BEND_RADIUS_MIN_OD:
        return dict(not_computed(f"no bend limit for '{mat}' in the SP-8123 "
                                 'material table', ['pipe_material']),
                    side=side, inputs=g)
    d_i = g['bore_mm']
    wall = size_wall_with_surge(
        fluid=g['fluid'], line_length_m=g['budget_length_m'],
        inner_diameter_m=d_i / MM, working_pressure_bar=g['pressure_bar'],
        flow_velocity_m_s=g['velocity_m_s'], material=mat,
        temperature_K=g['temperature_k'],
        working_pressure_reference='absolute')
    if wall['status'] != 'computed':
        return dict(wall, side=side, inputs=g)
    p = wall['design_pressure_bar'] / 10.0
    d_o = wall['outer_diameter_mm']

    def wall_of(bore):
        r = size_pipe_wall(inner_diameter_m=bore / MM, material=mat,
                           design_pressure_bar=wall['design_pressure_bar'],
                           temperature_K=g['temperature_k'])
        return r['wall_thickness_selected_mm'] \
            if r['status'] == 'computed' else None
    out = {'status': 'computed', 'side': side, 'inputs': g, 'wall': wall,
           'material': mat, 'pressure_mpa': p, 'bore_mm': d_i, 'od_mm': d_o,
           'wall_mm': wall['wall_thickness_selected_mm'], 'sf': sf,
           'hinge_material': hinge_material,
           'bend_radius_mm': BEND_RADIUS_MIN_OD[mat] * d_o}
    out['bellows'] = design_bellows(pipe_od_mm=d_o, pressure_mpa=p,
                                    angle_deg=angle_deg)
    if out['bellows']['status'] == 'computed':
        out['hinge'] = design_hinge(out['bellows'], hinge_material, sf)
    out['filter'] = design_filter(bore_mm=d_i, loss_k=g['k_filter'],
                                  wall_of=wall_of)
    out['valve'] = design_valve(bore_mm=d_i, pressure_mpa=p,
                                shut_pressure_mpa=g['pressure_bar'] / 10.0,
                                wall_of=wall_of, material=mat)
    out['flange'] = design_flange(
        bore_mm=d_i, pipe_od_mm=d_o, load_wall_mm=out['wall_mm'],
        pressure_mpa=p, material=mat, sf=sf,
        temperature_k=g['temperature_k'], fluid=g['fluid'])
    f = out['filter']
    if f['status'] == 'computed':
        out['filter_flange'] = design_flange(
            bore_mm=f['housing_bore_mm'], pipe_od_mm=f['housing_bore_mm']
            + 2.0 * f['housing_wall_mm'], load_wall_mm=f['housing_wall_mm'],
            pressure_mpa=p, material=mat, sf=sf,
            temperature_k=g['temperature_k'], fluid=g['fluid'])
    eksik = [k for k in ('bellows', 'hinge', 'filter', 'valve', 'flange',
                         'filter_flange')
             if (out.get(k) or {}).get('status') != 'computed']
    if eksik:
        return dict(not_computed('; '.join(
            f"{k}: {(out.get(k) or {}).get('reason')}" for k in eksik),
            eksik), side=side, inputs=g, partial=out)
    return out


# ---------------------------------------------------------------------------
# Bağlantı elemanları
# ---------------------------------------------------------------------------
def straight_bolt(size, grip_mm):
    """Pullar dahil sıkma boyuna uyan en kısa standart cıvata (yoksa None)."""
    tam = grip_mm + 2.0 * ft.PLAIN_WASHER[size]['h']
    return ft.select_bolt_length(size, tam, tam + ft.HEX_NUT[size]['m']
                                 + 2.0 * ft.THREAD_PITCH_MM[size])


def fastener_set(led, pid, name, frames, size, bolt, grip_mm, motion, joint,
                 method, property_class='8.8'):
    """Cıvata, iki pul ve somun kayıtları. ``frames``: sıkılan yüzün
    üstünde, +s somuna doğru."""
    hb, w, nt = ft.HEX_BOLT[size], ft.PLAIN_WASHER[size], ft.HEX_NUT[size]
    d, h = ft.nominal_diameter_mm(size), w['h']
    tab = {k: next((t for t in ft.STANDARD_TABLES if k in t.replace(
        ' ', '').replace('_', '').upper()), next(iter(ft.STANDARD_TABLES)))
        for k in ('4014', '4032', '7089')}
    mal = {'key': 'steel', 'property_class': property_class,
           'note': f'fastener steel, property class {property_class}'}
    ek = {'joint': joint, 'property_class': property_class}
    led.shape(f'{pid}-bolts', f'{name}_bolts', '60_fasteners', 'fastener',
              'fastener', mal, frames, [
                  {'op': 'add', 'shape': 'hex', 'from': -h - hb['k'],
                   'to': -h, 'across_flats': hb['s']},
                  {'op': 'add', 'shape': 'cylinder', 'axis': 's',
                   'p0': [-h, 0, 0], 'r': d / 2.0,
                   'length': bolt['length_mm']}],
              {'nominal_diameter_mm': led.standard(d, tab['4014'], joint),
               'length_mm': led.calc(
                   bolt['length_mm'], method,
                   'hrma.data.fastener_tables.select_bolt_length',
                   'shortest standard length for the grip')},
              motion, declared=['threads are not drawn'], extra=dict(
                  ek, designation=f"{bolt['standard']} {size} x "
                  f"{bolt['length_mm']:g} - {property_class}"))
    for yer, a in (('head', -h), ('nut', grip_mm)):
        led.shape(f'{pid}-washers-{yer}', f'{name}_washers_{yer}',
                  '60_fasteners', 'fastener', 'fastener', mal, frames, [
                      {'op': 'add', 'shape': 'revolve', 'profile': [
                          [a, w['d1'] / 2], [a + h, w['d1'] / 2],
                          [a + h, w['d2'] / 2], [a, w['d2'] / 2]]}],
                  {'thickness_mm': led.standard(h, tab['7089'], joint)},
                  motion, extra=dict(ek, designation=f'ISO 7089 {size}'))
    led.shape(f'{pid}-nuts', f'{name}_nuts', '60_fasteners', 'fastener',
              'fastener', mal, frames, [
                  {'op': 'add', 'shape': 'hex', 'from': grip_mm + h,
                   'to': grip_mm + h + nt['m'], 'across_flats': nt['s']},
                  {'op': 'cut', 'shape': 'cylinder', 'axis': 's',
                   'p0': [grip_mm + h - 1.0, 0, 0], 'r': d / 2.0,
                   'length': nt['m'] + 2.0}],
              {'height_mm': led.standard(nt['m'], tab['4032'], joint)},
              motion, extra=dict(ek, designation=f'ISO 4032 {size}'))


# ---------------------------------------------------------------------------
# Yerleşim
# ---------------------------------------------------------------------------
def inlet_ends(parts, prefix) -> List[Dict]:
    """``L04`` giriş ağızlarının dış ucu: konum, dışa yön, iç ve dış çap."""
    out = []
    for p in parts:
        if not str(p.get('id', '')).startswith(prefix + '-'):
            continue
        geo = p['geometry']
        yer = (geo.get('placement') or [{'origin_mm': [0, 0, 0],
                                         'axis': [1.0, 0, 0]}])[0]
        e = np.asarray(yer['axis'], float)
        prof = geo['profile_rz_mm']
        eksenel = abs(e[0]) > 0.5
        s = (min if eksenel else max)(q[0] for q in prof)
        rr = [q[1] for q in prof if abs(q[0] - s) < 1e-6]
        out.append({'id': p['id'], 'point_mm': (np.asarray(
            yer['origin_mm'], float) + s * e).tolist(),
            'outward': (-e if eksenel else e).tolist(), 'axial': eksenel,
            'inner_r_mm': min(rr), 'outer_r_mm': max(rr)})
    return out


def pivot_station_mm(lines, inlets, head_front_mm) -> float:
    """Gimbal ekseninin ``x``i: eksenel girişe giden hattın iki dirseği ve
    bir algılayıcı ağzı kafa ile gimbal düzlemi arasına sığmalı."""
    x = head_front_mm
    for side, ln in lines.items():
        for g in inlets[side]:
            if g['axial']:
                r_b, d_o = ln['bend_radius_mm'], ln['od_mm']
                x = min(x, g['point_mm'][0] - LAYOUT_RULES[
                    'WELD_STRAIGHT_RULE']['value'] * d_o - 3.0 * r_b
                    - boss_length(ln))
    return -pr.ceil_step(-x)


def boss_length(ln):
    """Bir algılayıcı ağzının boru üstünde kapladığı boy [mm]."""
    return 2.0 * boss_radius(ln) + LAYOUT_RULES['WELD_STRAIGHT_RULE'][
        'value'] * ln['od_mm']


def boss_radius(ln):
    """Alan yenilemesi: ağız etinin iki yanı kesilen eti karşılar (UG-37)."""
    d = LAYOUT_RULES['BOSS_RULE']['value'][0]
    kes = d * ln['wall']['wall_thickness_required_mm']
    boy = LAYOUT_RULES['BOSS_RULE']['value'][1] * ln['od_mm'] / 2.0
    return pr.ceil_step(max(d / 2.0 + kes / (2.0 * boy) + 1.0, d))


def wrap_radii(lines, envelope_r, inlets) -> Dict:
    """Gimbal düzlemindeki sargı yarıçapları (iç hat eksenel girişli)."""
    pay = LAYOUT_RULES['WRAP_CLEARANCE_RULE']['value']
    ic, dis = sorted(lines, key=lambda s: not inlets[s][0]['axial'])
    r1 = pr.ceil_step(envelope_r + lines[ic]['hinge']['half_q_mm'] + pay)
    ln, e = lines[dis], inlets[dis][0]
    r_e = float(np.linalg.norm(np.asarray(e['point_mm'])[1:]))
    r2 = pr.ceil_step(max(
        r1 + lines[ic]['hinge']['half_q_mm'] + ln['hinge']['half_q_mm']
        + pay,
        r1 * math.sqrt(2.0) + ln['od_mm'] + pay,
        (r_e + ln['bend_radius_mm'] + 0.5 * ln['od_mm']) / math.sqrt(2.0)))
    return {ic: r1, dis: r2}


def joint_half_height_mm(ln):
    """Esnek mafsalın gimbal düzlemine dik yarı boyu [mm]."""
    h = ln['hinge']
    return max(ln['bellows']['outer_diameter'] / 2.0,
               h['plate_width_mm'] / 2.0 + 2.0, h['width_mm'] / 2.0)


def _az(p):
    return math.atan2(p[2], p[1])


def _birim(a):
    return np.array([0.0, math.cos(a), math.sin(a)])


def line_routes(ln, inlet, r_wrap, x_pivot, sigma, x_iface) -> Dict:
    """Bir hattın üç güzergâhı ve iki mafsal noktası.

    ``sigma``: sargının dönüş yönü (azimut artışı +1). Motor tarafındaki
    köşe girişle aynı azimuttadır: W mafsalı ondan 45° geridedir.
    """
    r_b, d_o = ln['bend_radius_mm'], ln['od_mm']
    e = np.asarray(inlet['point_mm'], float)
    fi = _az(e)
    a_w, a_u = fi - sigma * math.pi / 4.0, fi - sigma * 3.0 * math.pi / 4.0
    piv = np.array([x_pivot, 0.0, 0.0])
    teget = lambda a: sigma * _birim(a + math.pi / 2.0)       # noqa: E731
    j1, j2 = piv + r_wrap * _birim(a_u), piv + r_wrap * _birim(a_w)
    d_v = (ln['hinge']['half_length_mm'] + r_b
           + LAYOUT_RULES['WELD_STRAIGHT_RULE']['value'] * d_o)
    c0 = j1 - d_v * teget(a_u)
    v = c0 + np.array([x_iface - x_pivot, 0.0, 0.0])
    c1 = j2 + r_wrap * teget(a_w)
    if inlet['axial']:
        x_l = e[0] - LAYOUT_RULES['WELD_STRAIGHT_RULE']['value'] * d_o - r_b
        kose = [j2, c1, [x_l, c1[1], c1[2]], [x_l, e[1], e[2]], e]
    else:
        kose = [j2, c1, [e[0], c1[1], c1[2]], e]
    return {'joints': [(j1, teget(a_u), _birim(a_u)),
                       (j2, teget(a_w), _birim(a_w))],
            'vehicle': route_mm([v, c0, j1], r_b),
            # Mafsal uçları düzdür: yay onların arasında kalan boya sığar.
            'ring': route_mm([j1, j1 + r_wrap * teget(a_u), j2],
                             r_wrap - ln['hinge']['half_length_mm']),
            'engine': route_mm(kose, r_b)}


def filter_length(ln):
    f, k = ln['filter'], ln['filter_flange']
    return (2.0 * f['cone_length_mm'] + f['element_length_mm']
            + 2.0 * k['thickness_mm'])


def nut_side(fl):
    """Somun tarafında flanşın arkasına taşan cıvata boyu [mm]."""
    return fl['bolt']['length_mm'] - fl['thickness_mm'] * 2.0 \
        - ft.PLAIN_WASHER[fl['size']]['h']


def valve_half(ln):
    v = ln['valve']
    return (v['cavity_radius_mm'] + v['body_wall_mm'] + nut_side(
        ln['flange']) + 1.0 + ln['flange']['thickness_mm'])


NECK_MM = 5.0


def valve_stack(ln):
    return 2.0 * (valve_half(ln) + ln['flange']['thickness_mm'] + NECK_MM)


def vehicle_run(ln, with_valve):
    """Araç tarafındaki düz koşunun gereken boyu [mm]."""
    w = LAYOUT_RULES['WELD_STRAIGHT_RULE']['value'] * ln['od_mm']
    kel = LAYOUT_RULES['CLAMP_RULE']['value'][0]
    b = ln['flange']['thickness_mm'] + NECK_MM + w + filter_length(ln) + w \
        + kel + w + boss_length(ln)
    return b + (valve_stack(ln) + w if with_valve else 0.0)


# ---------------------------------------------------------------------------
# Parça kayıtları
# ---------------------------------------------------------------------------
_FN = 'hrma.analysis.part_feed_lines.'


def _rev(*profil):
    return {'op': 'add', 'shape': 'revolve',
            'profile': [[float(a), float(b)] for a, b in profil]}


def _cyl(op, axis, p0, r, boy):
    return {'op': op, 'shape': 'cylinder', 'axis': axis,
            'p0': [float(c) for c in p0], 'r': float(r),
            'length': float(boy)}


def _box(op, lo, hi):
    return {'op': op, 'shape': 'box', 'min': [float(c) for c in lo],
            'max': [float(c) for c in hi]}


def _bolt_holes(fl, s0, boy):
    n, r = fl['count'], fl['bolt_circle_r_mm']
    return [_cyl('cut', 's', [s0, r * math.cos(a), r * math.sin(a)],
                 fl['hole_mm'] / 2.0, boy)
            for a in (math.pi / n * (2 * i + 1) for i in range(n))]


class _Line:
    """Bir hattın parça kayıtlarını yazar."""

    def __init__(self, led, ln, ad, inlet, routes, g, n_g, first_valve):
        self.led, self.ln, self.ad = led, ln, ad
        self.inlet, self.r, self.g, self.n_g = inlet, routes, g, n_g
        self.valve_on_vehicle = first_valve
        self.mat = {'key': ln['material'],
                    'field': 'detailed_feed_system.valve_feedline.*.'
                             'pipe_structural_material'}
        self.hmat = {'key': ln['hinge_material'], 'note': 'bellows alloy '
                     'recommended by NASA SP-8123 sec. 3.2.1.4'}
        self.ri, self.ro = ln['bore_mm'] / 2.0, ln['od_mm'] / 2.0
        self.w = LAYOUT_RULES['WELD_STRAIGHT_RULE']['value'] * ln['od_mm']
        self.fasteners = 0
        self.stations = {'vehicle': [], 'ring': [], 'engine': []}
        self.fill = {'vehicle': [], 'ring': [], 'engine': []}
        self.bosses = {'vehicle': [], 'ring': [], 'engine': []}

    # -- ortak -------------------------------------------------------------
    def frame(self, govde, s):
        rt = self.r[govde]
        p = np.asarray(route_frame(rt, s, [0.0, 0.123, 0.456])['origin_mm'])
        return route_frame(rt, s, [0.0, p[1], p[2]])

    def flange_dims(self, fl):
        led = self.led
        return {
            'thickness_mm': led.calc(fl['thickness_mm'], 'line_flange', _FN
                                     + 'design_flange', 'ring and pipe '
                                     'junction stress'),
            'outer_diameter_mm': led.calc(2 * fl['outer_r_mm'],
                                          'line_flange', _FN
                                          + 'design_flange',
                                          'bolt circle + edge distance'),
            'bolt_circle_mm': led.calc(2 * fl['bolt_circle_r_mm'],
                                       'line_flange', _FN + 'design_flange',
                                       'wrench or groove clearance'),
            'bolt_hole_mm': led.standard(fl['hole_mm'], 'ISO273',
                                         'design_flange'),
            'bore_mm': led.field(self.ln['bore_mm'],
                                 self.ln['inputs']['bore_mm_field'])}

    def flange_safety(self, fl):
        return dict({f'ring_{k}': v for k, v in fl['ring_SF'].items()},
                    **{f'bolt_{k}': v for k, v in fl['bolt_SF'].items()
                       if v is not None}, target=self.ln['sf'])

    def weld_flange(self, pid, ad, govde, s, yon, fl, ri, ro, groove):
        """Kaynak boyunlu flanş: yüzü ``s``te, gövdesi ``yon`` tarafında."""
        f = self.frame(govde, s)
        fr = frame(f['origin_mm'], [-yon * c for c in f['s_dir']],
                   f['q_dir'])
        t = fl['thickness_mm']
        ops = [_rev([-t - NECK_MM, ri], [0, ri], [0, fl['outer_r_mm']],
                    [-t, fl['outer_r_mm']], [-t, ro], [-t - NECK_MM, ro])]
        ops += _bolt_holes(fl, -t - 1.0, t + 2.0)
        if groove:
            d = fl['gland']['groove_depth_mm']
            ops.append(dict(_rev([-d, fl['groove_in_mm']],
                                 [1, fl['groove_in_mm']],
                                 [1, fl['groove_out_mm']],
                                 [-d, fl['groove_out_mm']]), op='cut'))
        self.led.shape(pid, ad, '70_feed', 'flange', 'pressure_boundary',
                       self.mat, fr, ops, self.flange_dims(fl), govde,
                       safety=self.flange_safety(fl), interfaces=[
                           {'kind': 'bolted_face', 'bolts': fl['count'],
                            'size': fl['size'],
                            'bolt_circle_mm': 2 * fl['bolt_circle_r_mm']},
                           {'kind': 'butt_weld', 'with': 'feed pipe'}])
        if groove:
            self.seal(pid.replace('L21', 'L27'), ad + '_seal', fr, fl, govde)
        return fr

    def seal(self, pid, ad, fr, fl, govde):
        gl = fl['gland']
        d2 = gl['section_in'] * 25.4
        h = min(gl['groove_depth_mm'], d2)
        gen = min(ps_seal.ring_width_mm(d2, h),
                  gl['groove_width_mm'] - 0.02)
        kesit = ps_seal.installed_section(
            0.5 * (fl['groove_in_mm'] + fl['groove_out_mm']), 0.0, h, gen)
        mal = ({'key': 'inconel_718', 'note': 'metal O-ring; tube wall '
                'not drawn'} if fl['metal_seal'] else
               ps_seal._ring_material(fl['compound'], None))
        led = self.led
        tablo = 'NASA SP-125 table ' + ('9-6' if fl['metal_seal'] else '9-5')
        led.shape(pid, ad, '60_fasteners', 'seal', 'seal', mal, fr, [
            _rev(*[(-h + v, u) for u, v in kesit])],
            {'section_diameter_mm': led.calc(d2, 'line_flange',
                                             'hrma.analysis.part_seals',
                                             tablo),
             'groove_depth_mm': led.calc(gl['groove_depth_mm'],
                                         'line_flange',
                                         'hrma.analysis.part_seals', tablo)},
            govde, declared=[
                'metal O-ring (cryogenic line), drawn solid' if
                fl['metal_seal'] else f"elastomer {fl['compound']}, drawn "
                'as installed'])

    def bolts(self, pid, ad, fr, fl, govde):
        """``fr``: flanş çerçevesi (s dışa bakar); baş ``fr`` tarafında."""
        f = fr
        s, q = np.asarray(f['s_dir']), np.asarray(f['q_dir'])
        n = np.cross(s, q)
        t = fl['thickness_mm']
        cer = []
        for i in range(fl['count']):
            a = math.pi / fl['count'] * (2 * i + 1)
            c = np.asarray(f['origin_mm']) - t * s + fl[
                'bolt_circle_r_mm'] * (math.cos(a) * q + math.sin(a) * n)
            cer.append(frame(c, s, q))
        fastener_set(self.led, pid, ad, cer, fl['size'], fl['bolt'], 2 * t,
                     govde, pid, 'line_flange', fl['property_class'])

    # -- bileşenler ----------------------------------------------------------
    def interface(self):
        fl = self.ln['flange']
        self.weld_flange(f'L21-{self.ad}-interface',
                         f'{self.ad}_interface_flange', 'vehicle', 0.0, 1.0,
                         fl, self.ri, self.ro, True)
        son = fl['thickness_mm'] + NECK_MM
        self.fill['vehicle'].append((0.0, son))
        return son

    def filter(self, govde, s0):
        """Süzgeç gövdesi, orta flanş çifti ve eleman; ``s0`` girişi."""
        ln, led = self.ln, self.led
        f, fl = ln['filter'], ln['filter_flange']
        rh = f['housing_bore_mm'] / 2.0
        ro = rh + f['housing_wall_mm']
        kon, t = f['cone_length_mm'], fl['thickness_mm']
        boy = filter_length(ln)
        yuz = kon + t
        fr0 = self.frame(govde, s0)
        # Yukarı akış parçası: koni + flanş; aşağı akış: flanş + silindir +
        # koni. Ortak yüz ``yuz``te.
        o = fl['outer_r_mm']
        dims = dict(self.flange_dims(fl), housing_bore_mm=led.calc(
            2 * rh, 'filter', _FN + 'design_filter', 'annulus around the '
            'element = line area'), housing_wall_mm=led.calc(
            f['housing_wall_mm'], 'pipe_wall', _FN + 'design_filter',
            'B31.3 at the housing bore'))
        d = fl['gland']['groove_depth_mm']
        led.shape(f'L23-{self.ad}-inlet', f'{self.ad}_filter_inlet',
                  '70_feed', 'feed', 'pressure_boundary', self.mat, fr0,
                  [_rev([0, self.ri], [kon, rh], [yuz, rh], [yuz, o],
                        [yuz - t, o], [yuz - t, ro], [0, self.ro])]
                  + _bolt_holes(fl, yuz - t - 1.0, t + 2.0)
                  + [dict(_rev([yuz - d, fl['groove_in_mm']],
                               [yuz + 1, fl['groove_in_mm']],
                               [yuz + 1, fl['groove_out_mm']],
                               [yuz - d, fl['groove_out_mm']]), op='cut')],
                  dims, govde, safety=self.flange_safety(fl))
        led.shape(f'L23-{self.ad}-housing', f'{self.ad}_filter_housing',
                  '70_feed', 'feed', 'pressure_boundary', self.mat, fr0,
                  [_rev([yuz, rh], [boy - kon, rh], [boy, self.ri],
                        [boy, self.ro], [boy - kon, ro], [yuz + t, ro],
                        [yuz + t, o], [yuz, o])]
                  + _bolt_holes(fl, yuz - 1.0, t + 2.0), dims, govde,
                  safety=self.flange_safety(fl))
        et = 1.0
        e_boy = kon + f['element_length_mm']
        led.shape(f'L23-{self.ad}-element', f'{self.ad}_filter_element',
                  '70_feed', 'feed', 'flow_path', self.mat, fr0, [
                      _rev([0.2, self.ri - et], [0.2, self.ri - 0.02],
                           [e_boy, self.ri - 0.02], [e_boy, 0.0],
                           [e_boy - et, 0.0], [e_boy - et, self.ri - et])],
                  {'length_mm': led.calc(
                      f['element_length_mm'], 'filter', _FN
                      + 'design_filter', f"open area {f['open_area_mm2']:.0f}"
                      ' mm2 from K = 10, with the open fraction and dirt '
                      'factor of FILTER_AREA_RULE'),
                   'support_open_fraction': led.rule(
                      LAYOUT_RULES['FILTER_AREA_RULE']['value'][0],
                      'FILTER_AREA_RULE')}, govde, declared=[
                      'filter element drawn as an unperforated 1 mm sleeve '
                      '(envelope of the pleated wire cloth)'])
        s, q = fr0['s_dir'], fr0['q_dir']
        fy = frame(to_global(fr0, [yuz, 0, 0]), s, q)
        self.seal(f'L27-{self.ad}-filter', f'{self.ad}_filter_seal', fy, fl,
                  govde)
        self.bolts(f'L28-{self.ad}-filter', f'{self.ad}_filter', fy, fl,
                   govde)
        self.fill[govde].append((s0, s0 + boy))
        self.stations[govde].append({'name': 'filter', 's_mm': s0 + yuz,
                                     'ids': [f'L23-{self.ad}-inlet',
                                             f'L23-{self.ad}-housing',
                                             f'L23-{self.ad}-element']})
        return s0 + boy

    def valve(self, govde, s0):
        """Ana vana zarfı, iki yanında kaynak boyunlu flanşlar."""
        ln, led = self.ln, self.led
        v, fl = ln['valve'], ln['flange']
        t, half = fl['thickness_mm'], valve_half(ln)
        orta = s0 + NECK_MM + t + half
        f = self.frame(govde, orta)
        ic, et = v['cavity_radius_mm'], v['body_wall_mm']
        rb, lb, o = ic + et, ic + et, fl['outer_r_mm']
        pah = 0.35 * rb
        rs = v['stem_diameter_mm'] / 2.0
        q1 = rb + 6.0
        cyl_r = v['actuator_bore_mm'] / 2.0 + max(v['actuator_wall_mm'], 0.9)
        krank = v['ball_radius_mm'] * math.cos(math.pi / 4.0)
        cyl_l = v['actuator_stroke_mm'] + 2.0 * v['actuator_bore_mm']
        q2 = q1 + 2.0 * cyl_r + 3.0
        ops = [
            _rev([-half, 0], [half, 0], [half, o], [half - t, o],
                 [half - t, self.ro], [lb, self.ro], [lb, rb - pah],
                 [lb - pah, rb], [-lb + pah, rb], [-lb, rb - pah],
                 [-lb, self.ro], [-half + t, self.ro], [-half + t, o],
                 [-half, o]),
            _cyl('add', 'q', [0, 0.3 * rb, 0], rs + 4.0, q1 - 0.3 * rb),
            _box('add', [-rs - 5, q1, -rs - 5],
                 [rs + 5, q2, krank + cyl_r + 2.0]),
            _cyl('add', 's', [-cyl_l / 2, 0.5 * (q1 + q2), krank], cyl_r,
                 cyl_l),
            _cyl('add', 's', [-cyl_l / 2 - 3, 0.5 * (q1 + q2), krank],
                 cyl_r + 1.5, 5.0),
            _cyl('add', 's', [cyl_l / 2 - 2, 0.5 * (q1 + q2), krank],
                 cyl_r + 1.5, 5.0),
            _cyl('cut', 's', [-half - 1, 0, 0], self.ri, 2 * half + 2),
            {'op': 'cut', 'shape': 'sphere', 'axis': 's',
             'p0': [0, 0, 0], 'r': ic}]
        ops += _bolt_holes(fl, -half - 1.0, t + 2.0)
        ops += _bolt_holes(fl, half - t - 1.0, t + 2.0)
        dims = dict(
            self.flange_dims(fl), body_wall_mm=led.calc(
                et, 'pipe_wall', _FN + 'design_valve', 'B31.3 at the ball '
                'cavity diameter'), cavity_diameter_mm=led.calc(
                2 * ic, 'ball_valve', _FN + 'design_valve', 'ball + 1 mm'),
            face_to_face_mm=led.calc(2 * half, 'ball_valve', _FN
                                     + 'valve_half', 'ball cavity, walls and '
                                     'nut access'),
            actuator_bore_mm=led.calc(
                v['actuator_bore_mm'], 'ball_valve', _FN + 'design_valve',
                f"{v['actuator_force_n']:.0f} N at line pressure"),
            stem_diameter_mm=led.rule(v['stem_diameter_mm'],
                                      'VALVE_FRICTION_RULE'))
        led.shape(f'L22-{self.ad}-body', f'{self.ad}_main_valve_body',
                  '70_feed', 'feed', 'pressure_boundary', self.mat, f, ops,
                  dims, govde, safety=self.flange_safety(fl), declared=[
                      'envelope: one-piece body, solid actuator; seats, '
                      'stem and drive are not drawn'],
                  interfaces=[{'kind': 'bolted_face', 'bolts': fl['count'],
                               'size': fl['size']}] * 2)
        led.shape(f'L22-{self.ad}-ball', f'{self.ad}_main_valve_ball',
                  '70_feed', 'feed', 'flow_path', self.mat, f, [
                      {'op': 'add', 'shape': 'sphere', 'axis': 's',
                       'p0': [0, 0, 0], 'r': v['ball_radius_mm']},
                      _cyl('cut', 's', [-2 * ic, 0, 0], self.ri, 4 * ic)],
                  {'radius_mm': led.calc(v['ball_radius_mm'], 'ball_valve',
                                         _FN + 'design_valve', 'the closed '
                                         'ball clears the seat by 15 deg')},
                  govde, declared=['drawn open'])
        a = self.weld_flange(f'L21-{self.ad}-valve-in',
                             f'{self.ad}_valve_inlet_flange', govde,
                             orta - half, -1.0, fl, self.ri, self.ro, True)
        b = self.weld_flange(f'L21-{self.ad}-valve-out',
                             f'{self.ad}_valve_outlet_flange', govde,
                             orta + half, 1.0, fl, self.ri, self.ro, True)
        self.bolts(f'L28-{self.ad}-valve-in', f'{self.ad}_valve_inlet', a,
                   fl, govde)
        self.bolts(f'L28-{self.ad}-valve-out', f'{self.ad}_valve_outlet', b,
                   fl, govde)
        self.fill[govde].append((s0, s0 + valve_stack(ln)))
        self.stations[govde].append({'name': 'main_valve', 's_mm': orta,
                                     'ids': [f'L22-{self.ad}-body',
                                             f'L22-{self.ad}-ball']})
        return s0 + valve_stack(ln)

    def boss(self, govde, s, tur):
        """Basınç ya da sıcaklık ağzı: köşe kaynaklı göbek."""
        ln, led = self.ln, self.led
        d = LAYOUT_RULES['BOSS_RULE']['value'][0]
        rb, h = boss_radius(ln), LAYOUT_RULES['BOSS_RULE']['value'][1] \
            * self.ro
        f = self.frame(govde, s)
        kes = d * ln['wall']['wall_thickness_required_mm']
        dolu = 2.0 * h * (rb - d / 2.0)
        led.shape(f'L25-{self.ad}-{tur[0]}', f'{self.ad}_{tur}_port',
                  '70_feed', 'feed', 'pressure_boundary', self.mat, f, [
                      _cyl('add', 'q', [0, 0, 0], rb, self.ro + h),
                      _cyl('cut', 's', [-3 * rb, 0, 0], self.ro, 6 * rb),
                      _cyl('cut', 'q', [0, 0, 0], d / 2.0,
                           self.ro + h + 1.0)],
                  {'sensing_hole_mm': led.rule(d, 'BOSS_RULE'),
                   'outer_diameter_mm': led.calc(
                       2 * rb, 'area_replacement', _FN + 'boss_radius',
                       'wall on both sides of the hole replaces the cut '
                       'metal, + 1 mm weld land'),
                   'height_mm': led.rule(h, 'BOSS_RULE')}, govde,
                  safety={'area_replacement_ratio': dolu / kes,
                          'target': 1.0},
                  interfaces=[{'kind': 'fillet_weld', 'with': 'feed pipe'},
                              {'kind': 'sensor_port', 'measures': tur}])
        self.bosses[govde].append({'s_mm': s, 'd_mm': d, 'measures': tur})

    def clamp(self, govde, s, root, no=''):
        """İki parçalı kelepçe ve kolu. ``root``: ``{'kind': 'plate',
        'x_mm', 'r_in', 'r_out'}``, ``{'kind': 'rim', 'r_mm'}`` ya da
        ``{'kind': 'arm', 'x_mm', 'r_mm', 'with'}`` (ilk kelepçenin kolundan
        çıkan eğik çubuk)."""
        ln, led, g = self.ln, self.led, self.g
        gen, boy = LAYOUT_RULES['CLAMP_RULE']['value']
        f = self.frame(govde, s)
        r_l = float(np.linalg.norm(np.asarray(f['origin_mm'])[1:]))
        r_k = root['r_out'] if root['kind'] == 'plate' else root['r_mm']
        ds = root.get('x_mm', 0.0) - f['origin_mm'][0]
        kol_boy = (math.hypot(r_l - r_k, ds) if root['kind'] == 'arm'
                   else r_l - r_k)
        m_l = self.span_mass(govde)
        kuvvet = self.n_g * G_0 * m_l
        kmat, sy = {'key': g['material'], 'field': 'gimbal_material',
                    'note': 'user input'}, g['yield_mpa']
        a = max(pr.ceil_step((6.0 * kuvvet * kol_boy * ln['sf'] / sy)
                             ** (1.0 / 3.0)), gen)
        d = ft.nominal_diameter_mm(boy)
        ro, k = self.ro, 5.0
        c_b = ro + 2.0 + pf.wrench_radius_mm(boy)
        dis = c_b + 1.5 * d
        delik = BOLT_CLEARANCE_HOLE_DIAMETER_MM[boy]
        kulak = 8.0

        def yarim(sg):
            lo, hi = sorted((0.0, sg * (ro + k)))
            l2, h2 = sorted((0.0, sg * kulak))
            return [_box('add', [-gen / 2, lo, -ro - 1], [gen / 2, hi,
                                                         ro + 1]),
                    _box('add', [-gen / 2, l2, -dis], [gen / 2, h2, dis])]
        kes = [_cyl('cut', 's', [-gen, 0, 0], ro, 2 * gen)] + [
            _cyl('cut', 'q', [0, -kulak - 1, sg * c_b], delik / 2,
                 2 * kulak + 2) for sg in (1, -1)]
        if root['kind'] == 'arm':
            # Yuvarlak çubuk: aynı momentte kare kesitten kalın.
            a = max(pr.ceil_step((32.0 * kuvvet * kol_boy * ln['sf']
                                  / (math.pi * sy)) ** (1.0 / 3.0)), gen)
            u = np.array([ds, r_k - r_l]) / kol_boy
            p1 = np.array([ds, r_k - r_l]) + 2.0 * a * u
            kol = [{'op': 'add', 'shape': 'strut', 'p0': [0, -ro - k, 0],
                    'p1': [p1[0], p1[1], 0], 'r': a / 2.0},
                   _box('cut', [min(ds, ds + math.copysign(5 * a, ds)),
                                -2 * r_l, -2 * a],
                        [max(ds, ds + math.copysign(5 * a, ds)), 0,
                         2 * a])]
        elif root['kind'] == 'plate':
            kol = [_box('add', [-a / 2, root['r_in'] - r_l, -a / 2],
                        [a / 2, -ro - k + 0.5, a / 2]),
                   _box('add', [0, root['r_in'] - r_l, -a / 2],
                        [ds, r_k - r_l, a / 2])]
        else:
            kol = [_box('add', [-a / 2, r_k - r_l - 5.0, -a / 2],
                        [a / 2, -ro - k + 0.5, a / 2]),
                   _cyl('cut', 's', [-gen - a, -r_l, 0], r_k,
                        2 * gen + 2 * a)]
        alt = yarim(-1.0)
        kesme = [q for q in kol if q['op'] == 'cut']
        kol = [q for q in kol if q['op'] == 'add']
        sigma = (32.0 / math.pi if root['kind'] == 'arm' else 6.0) \
            * kuvvet * kol_boy / a ** 3
        ek = {'span_mass_kg': m_l, 'load_n': kuvvet,
              'load_factor_g': self.n_g}
        ad = f'{self.ad}_{govde}_clamp{no}'
        kim = f'L26-{self.ad}-{govde}{no}'
        dims = {'width_mm': led.rule(gen, 'CLAMP_RULE'),
                'arm_section_mm': led.calc(
                    a, 'bracket', _FN + 'clamp', f'{kuvvet:.0f} N at '
                    f'{kol_boy:.0f} mm, or the clamp width'),
                'bore_mm': led.calc(2 * ro, 'pipe_wall', _FN + 'design_line',
                                    'pipe outside diameter')}
        led.shape(kim, ad, '70_feed', 'mount',
                  'structural', kmat, f, alt + kol + kes + kesme, dims, govde,
                  safety=dict(ek, arm_yield_SF=sy / sigma,
                              target=ln['sf']), interfaces=[
                      {'kind': 'fillet_weld', 'with': {
                          'plate': 'L35-hub', 'rim': 'L12'}.get(
                              root['kind'], root.get('with'))}])
        led.shape(f'{kim}-cap', ad + '_cap', '70_feed',
                  'mount', 'structural', kmat, f, yarim(1.0) + kes, dims,
                  govde, safety=ek)
        s_, q_ = np.asarray(f['s_dir']), np.asarray(f['q_dir'])
        b = straight_bolt(boy, 2 * kulak)
        fastener_set(led, f'L28-{self.ad}-{govde}{no}-clamp', ad, [
            frame(to_global(f, [0, kulak, sg * c_b]), -q_, s_)
            for sg in (1, -1)], boy, b, 2 * kulak, govde, kim,
            'line_flange')
        self.stations[govde].append({'name': 'clamp', 's_mm': s,
                                     'support': 'pinned'})

    def span_mass(self, govde):
        """Kelepçenin taşıdığı kütle: koşudaki boru + sıvı + bileşenler
        (hepsi tek kelepçeye; tutucu)."""
        ln = self.ln
        k = pipe_section(ln['bore_mm'] / MM, ln['wall_mm'] / MM)
        rho = float(get_material(ln['material'])['density'])
        m = (rho * k['metal_area_m2'] + ln['inputs']['density']
             * k['flow_area_m2']) * self.r[govde]['length_m']
        for ist in self.stations[govde]:
            for pid in ist.get('ids', ()):
                rec = next(p for p in self.led.parts if p['id'] == pid)
                m += rho * _ops_mass_bound(rec['geometry']['ops']) * 1e-9
        return m

    def joint(self, j):
        """Esnek mafsal: körük, iki çatallı uç, iki pim."""
        ln, led = self.ln, self.led
        b, h = ln['bellows'], ln['hinge']
        o, s, q = self.r['joints'][j - 1]
        fr = frame(o, s, q)
        la, tp = b['live_length'] / 2.0, h['plate_mm']
        hl, ro, ri = h['half_length_mm'], self.ro, self.ri
        tu, ta = (('vehicle', 'ring'), ('ring', 'engine'))[j - 1]
        t1, t2, gp, qm = (h['outer_mm'], h['inner_mm'], h['gap_mm'],
                          h['q_mid_mm'])
        w, d = h['width_mm'], h['pin_mm']
        pw = h['plate_width_mm']
        kafa = LAYOUT_RULES['PIN_HEAD_RULE']['value']
        emn = {'pin_shear_SF': h['pin_shear_SF'],
               'pin_bending_SF': h['pin_bending_SF'],
               'lug_SF': h['lug_SF'], 'plate_SF': h['plate_SF'],
               'separating_load_n': h['separating_load_n'],
               'target': ln['sf']}
        dims = {
            'lug_width_mm': led.calc(w, 'hinge', _FN + 'design_hinge',
                                     'w/D = 2.5'),
            'pin_hole_mm': led.calc(d, 'hinge', _FN + 'design_hinge',
                                    'half of the separating load per side'),
            'plate_thickness_mm': led.calc(tp, 'hinge', _FN + 'design_hinge',
                                           'cantilever from the lug to the '
                                           'pipe'),
            'bore_mm': led.field(ln['bore_mm'],
                                 ln['inputs']['bore_mm_field'])}

        def uc(sg, kulaklar):
            ops = [_rev([-hl, ri], [-la, ri], [-la, pw / 2 + 2],
                        [-la - tp, pw / 2 + 2], [-la - tp, ro], [-hl, ro]),
                   # Plaka eni momentle birlikte kulağa doğru daralır.
                   {'op': 'add', 'shape': 'prism', 'from': -la - tp,
                    'to': -la, 'polygon': [
                        [-h['q_out_mm'], -w / 2], [-ro, -pw / 2],
                        [ro, -pw / 2], [h['q_out_mm'], -w / 2],
                        [h['q_out_mm'], w / 2], [ro, pw / 2],
                        [-ro, pw / 2], [-h['q_out_mm'], w / 2]]}]
            kes = [_cyl('cut', 's', [-hl - 1, 0, 0], ri, hl + la + 2)]
            for y in (1.0, -1.0):
                for a0, a1 in kulaklar:
                    lo, hi = sorted((y * a0, y * a1))
                    ops += [_box('add', [-la, lo, -w / 2], [0, hi, w / 2]),
                            _cyl('add', 'q', [0, lo, 0], w / 2, hi - lo)]
            kes.append(_cyl('cut', 'q', [0, -h['q_out_mm'] - 1, 0], d / 2,
                            2 * h['q_out_mm'] + 2))
            return ops + kes
        catal = [(qm - t2 / 2 - gp - t1, qm - t2 / 2 - gp),
                 (qm + t2 / 2 + gp, qm + t2 / 2 + gp + t1)]
        dil = [(qm - t2 / 2, qm + t2 / 2)]
        ad = f'{self.ad}_flex_joint_{j}'
        for ek, mot, yon, kul in (('a', tu, 1.0, catal),
                                  ('b', ta, -1.0, dil)):
            led.shape(f'L24-{self.ad}-{j}{ek}', f'{ad}_end_{ek}', '70_feed',
                      'feed', 'pressure_boundary', self.hmat,
                      frame(o, yon * np.asarray(s), q), uc(yon, kul), dims,
                      mot, safety=emn, interfaces=[
                          {'kind': 'butt_weld', 'with': 'feed pipe'},
                          {'kind': 'pin_joint', 'with':
                           f'L24-{self.ad}-{j}' + ('b' if ek == 'a'
                                                   else 'a')}])
        led.shape(f'L24-{self.ad}-{j}-bellows', f'{ad}_bellows', '70_feed',
                  'feed', 'pressure_boundary', dict(self.hmat,
                                                    key=b['material']), fr,
                  [{'op': 'add', 'shape': 'bellows', 'root_r': ro,
                    'height': b['height_mm'], 'pitch': b['pitch_mm'],
                    'convolutions': b['convolutions'],
                    'wall': b['plies'] * b['ply_mm'],
                    'live_length': b['live_length']}],
                  {'ply_mm': led.calc(b['ply_mm'], 'bellows', _FN
                                      + 'design_bellows', 'thinnest foil '
                                      'that passes bulging and squirm'),
                   'plies': led.calc(b['plies'], 'bellows', _FN
                                     + 'design_bellows', 'shortest bellows'),
                   'convolutions': led.calc(b['convolutions'], 'bellows', _FN
                                            + 'design_bellows', 'motion '
                                            'stress at full gimbal angle'),
                   'height_mm': led.calc(b['height_mm'], 'bellows', _FN
                                         + 'design_bellows', 'eq. 9-24'),
                   'live_length_mm': led.calc(b['live_length'], 'bellows',
                                              _FN + 'design_bellows',
                                              'eq. 9-46 pitch')},
                  f'joint:{self.ad}:{j}', safety={
                      'stability_SF': b['stability_SF'],
                      'hoop_SF': b['hoop_SF'],
                      'motion_stress_ratio': b['motion_stress']
                      / b['motion_limit_mpa'],
                      'allowable_angle_deg': b['allowable_angle_deg'],
                      'target': ln['sf']},
                  declared=['plies drawn as one wall; no internal liner',
                            'the 0.2-0.9 squirm knock-down of SP-125 for '
                            'angulated bellows is NOT applied'])
        kb = kafa[1] * d
        q0, q1 = qm - t2 / 2 - gp - t1, h['q_out_mm']
        led.shape(f'L24-{self.ad}-{j}-pins', f'{ad}_pin', '70_feed',
                  'mount', 'structural', self.hmat, [
                      frame(o, y * np.asarray(q), s) for y in (1.0, -1.0)], [
                      _cyl('add', 's', [q0, 0, 0], d / 2, q1 - q0 + kb),
                      _cyl('add', 's', [q1, 0, 0], kafa[0] * d / 2, kb)],
                  {'diameter_mm': led.calc(d, 'hinge', _FN + 'design_hinge',
                                           'pin bending'),
                   'head_diameter_mm': led.rule(kafa[0] * d,
                                                'PIN_HEAD_RULE')}, tu,
                  safety=emn)

    def pipes(self):
        """Doldurulmamış aralıklara boru parçaları."""
        hl = self.ln['hinge']['half_length_mm']
        no = 0
        for govde in ('vehicle', 'ring', 'engine'):
            rt = self.r[govde]
            boy = rt['length_m'] * MM
            dolu = sorted(self.fill[govde]
                          + ([(0.0, hl)] if govde != 'vehicle' else [])
                          + ([(boy - hl, boy)] if govde != 'engine' else []))
            s = 0.0
            for a, b in dolu + [(boy, boy)]:
                if a - s > 1e-6:
                    no += 1
                    self.pipe(govde, no, s, a)
                s = max(s, b)

    def pipe(self, govde, no, s0, s1):
        ln, led = self.ln, self.led
        rt = self.r[govde]
        st = self.stress[govde]
        led.pipe(f'L20-{self.ad}-{no}', f'{self.ad}_pipe_{no}', self.mat, rt,
                 s0, s1, ln['bore_mm'], ln['od_mm'], {
                     'bore_mm': led.field(ln['bore_mm'],
                                          ln['inputs']['bore_mm_field']),
                     'wall_mm': led.calc(
                         ln['wall_mm'], 'pipe_wall',
                         'hrma.analysis.pipe_stress.size_wall_with_surge',
                         f"design peak {ln['wall']['design_pressure_bar']:.1f}"
                         ' bar'),
                     'bend_radius_mm': led.rule(
                         rt['bend_radius_m'] * MM, 'BEND_RADIUS_RULE')
                     if govde != 'ring' else led.calc(
                         rt['bend_radius_m'] * MM, 'route', _FN
                         + 'wrap_radii', 'gimbal envelope + joint + '
                         'clearance'),
                     'length_mm': led.calc(s1 - s0, 'route', _FN
                                           + 'line_routes', 'between the '
                                           'neighbouring parts')},
                 govde, bosses=[q for q in self.bosses[govde]
                                if s0 < q['s_mm'] < s1], safety={
                     'wall_required_mm': ln['wall'][
                         'wall_thickness_required_mm'],
                     'sustained_SF': st.get('sustained_SF'),
                     'load_factor_g': self.n_g, 'target': 1.0},
                 interfaces=[{'kind': 'butt_weld', 'with': 'neighbours'}],
                 declared=['the B31.3 allowable already holds the 1.5 yield '
                           'and 3.0 ultimate factors'])

    def run_stress(self):
        ln = self.ln
        self.stress = {k: analyze_pipe_stress(
            wall=ln['wall'], inner_diameter_m=ln['bore_mm'] / MM,
            fluid_density_kg_m3=ln['inputs']['density'],
            fluid_temperature_K=ln['inputs']['temperature_k'],
            route=self.r[k], transverse_load_factor_g=self.n_g)
            for k in ('vehicle', 'ring', 'engine')}

    def emit(self, hub, rim):
        ln, w = self.ln, self.w
        r_b = ln['bend_radius_mm']
        kel = LAYOUT_RULES['CLAMP_RULE']['value'][0]
        self.run_stress()
        kosu = self.r['vehicle']['straight_lengths_m'][0] * MM
        s = self.interface() + w
        s = self.filter('vehicle', s) + w
        if self.valve_on_vehicle:
            s = self.valve('vehicle', s) + w
        s_k = kosu - w - kel / 2.0
        self.clamp('vehicle', s_k, hub)
        self.boss('vehicle', s_k - kel / 2.0 - w / 2.0 - boss_length(ln) / 2,
                  'pressure')
        self.joint(1)
        self.joint(2)
        d = self.r['engine']
        s1 = d['straight_lengths_m'][0] * MM + math.pi / 2.0 * r_b
        kosu2 = d['straight_lengths_m'][1] * MM
        if self.inlet['axial']:
            self.boss('engine', s1 + kosu2 / 2.0, 'temperature')
        else:
            x0 = self.frame('engine', s1)['origin_mm'][0]
            s_c = s1 + 0.5 * sum(rim['x_mm']) - x0
            # Üç kelepçe: vananın iki yanı ve gimbal dirseğinin dibi.
            # Dıştakiler ilk koldan eğik çubukla tutulur (tek kelepçede
            # 10 g'de gerilme sınırı aşılıyor, ilk mod 34 Hz çıkıyordu).
            son = self.valve('engine', s_c + kel / 2.0 + w)
            self.clamp('engine', s_c, {'kind': 'rim', 'r_mm': rim['r_mm']})
            # Eğik çubuk vana flanşının altından geçer: bir kelepçe eni pay.
            for no, s_k, yon in (('-2', son + w + 1.5 * kel, 1.0),
                                 ('-3', s1 + w + kel / 2.0, -1.0)):
                self.clamp('engine', s_k, {
                    'kind': 'arm', 'with': f'L26-{self.ad}-engine',
                    'x_mm': 0.5 * sum(rim['x_mm']) + yon * kel / 2.0,
                    'r_mm': rim['r_mm'] + kel}, no=no)
            self.boss('engine', s_c - kel / 2.0 - w - boss_length(ln),
                      'temperature')
        self.pipes()


def _ops_mass_bound(ops):
    """Kelepçe yükü için hacim üst sınırı [mm³]: eklenen şekillerin toplamı,
    kesilenlerden yalnız eksendeki akış deliği düşülür. Gerçek kütle OCC'den
    gelir; bu yalnız kelepçe yükünü tutucu tarafta tutar."""
    v = 0.0
    for q in ops:
        if q['shape'] == 'revolve':
            p = q['profile']
            alan = sum(a[0] * b[1] - b[0] * a[1]
                       for a, b in zip(p, p[1:] + p[:1])) / 2.0
            r_c = sum((a[1] + b[1]) * (a[0] * b[1] - b[0] * a[1])
                      for a, b in zip(p, p[1:] + p[:1])) / (6.0 * alan)
            h = abs(2.0 * math.pi * r_c * alan)
        elif q['shape'] == 'cylinder':
            h = math.pi * q['r'] ** 2 * q['length']
        elif q['shape'] == 'sphere':
            h = 4.0 / 3.0 * math.pi * q['r'] ** 3
        elif q['shape'] == 'box':
            h = float(np.prod(np.subtract(q['max'], q['min'])))
        else:
            continue
        if q['op'] == 'add':
            v += h
    return v


def line_budget(ln, routes) -> Dict:
    """Çizilen hattın boyu ve basınç düşümü ⟷ motorun bütçe kalemi."""
    g = ln['inputs']
    boy = sum(routes[k]['length_m'] for k in ('vehicle', 'ring', 'engine'))
    n = sum(routes[k]['elbow_count'] for k in ('vehicle', 'engine'))
    q = 0.5 * g['density'] * g['velocity_m_s'] ** 2 / 1e5
    dp = None if g['friction'] is None else (
        g['friction'] * boy / (ln['bore_mm'] / MM)
        + g['k_elbow'] * (n + 1)) * q
    return {'drawn_length_m': boy, 'budget_length_m': g['budget_length_m'],
            'length_left_for_the_stage_m': g['budget_length_m'] - boy,
            'elbows_drawn': n, 'wrap_bends_drawn': 1,
            'elbows_budget': g['budget_elbows'],
            'drawn_drop_bar': dp, 'budget_drop_bar': g['budget_line_bar'],
            'ok': (boy <= g['budget_length_m'] and n <= g['budget_elbows']
                   and (dp is None or g['budget_line_bar'] is None
                        or dp <= g['budget_line_bar'])),
            'basis': 'friction + K = 0.3 per bend, the wraparound counted as '
                     'one bend; bellows and valve losses are not in this '
                     'item'}


def size_parts(motor_data, motor_type: str,
               context: Optional[Dict] = None) -> Dict:
    """``L20``-``L28`` besleme hattı parçaları.

    ``context``: ``parts`` (motorun parça kayıtları), ``gimbal``
    (``part_gimbal.design_gimbal`` sonucu), ``lines`` (``design_line``
    sonuçları, ``{'ox', 'fuel'}``), ``hub`` ve ``rim`` (kelepçe kollarının
    kökleri), ``line_load_factor_g`` (kullanıcı girdisi).
    """
    from hrma.analysis import part_gimbal
    led = FeedLedger(motor_type, dict(SOURCES, **part_gimbal.SOURCES),
                     dict(LAYOUT_RULES, **part_gimbal.LAYOUT_RULES),
                     GENERATOR_ID)
    if motor_type != 'liquid':
        return led.result()
    ctx = context or {}
    g, lines = ctx.get('gimbal') or {}, ctx.get('lines') or {}
    n_g = ctx.get('line_load_factor_g')
    inlets = {s: inlet_ends(ctx.get('parts') or (), SIDES[s][4])
              for s in SIDES}
    eksik = []
    for s in SIDES:
        if (lines.get(s) or {}).get('status') != 'computed':
            eksik += (lines.get(s) or {}).get('missing_inputs') or [
                f'{s} feed line']
        if not inlets[s]:
            eksik.append(SIDES[s][4])
    if g.get('status') != 'computed':
        eksik += g.get('missing_inputs') or ['gimbal']
    if n_g is None:
        eksik.append('line_load_factor_g')
    if not eksik and inlets['ox'][0]['axial'] == inlets['fuel'][0]['axial']:
        eksik.append('one axial and one radial propellant inlet')
    if eksik:
        led.skip('L20', 'feed_lines', '70_feed', 'feed', 'flow_path',
                 'input_required', 'the feed lines are not drawn; missing: '
                 + ', '.join(dict.fromkeys(eksik)), fields=eksik)
        return led.result()
    r_w = wrap_radii(lines, g['envelope_r_mm'], inlets)
    ic = max(SIDES, key=lambda s: inlets[s][0]['axial'])
    x_p = g['pivot_x_mm']
    x_if = -pr.ceil_step(-min(
        x_p - lines[s]['bend_radius_mm'] - vehicle_run(lines[s], s == ic)
        for s in SIDES))
    yer, butce = {}, {}
    for s in SIDES:
        sigma = -1.0 if s == ic else 1.0
        for i, g_ in enumerate(inlets[s]):
            ad = f'{s}-{i + 1}'
            rt = line_routes(lines[s], g_, r_w[s], x_p, sigma, x_if)
            hat = _Line(led, lines[s], ad, g_, rt, g, float(n_g), s == ic)
            hat.emit(ctx['hub'], ctx['rim'])
            yer[ad] = {'routes': rt, 'stations': hat.stations,
                       'stress': hat.stress, 'side': s, 'inlet': g_}
            butce[ad] = line_budget(lines[s], rt)
    led.checks['feed_budget'] = dict(
        ok=all(b['ok'] for b in butce.values()), lines=butce)
    led.checks['wrap_radii_mm'] = r_w
    led.checks['interface_x_mm'] = x_if
    out = led.result()
    out['layout'] = yer
    return out
