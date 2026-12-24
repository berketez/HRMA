"""Besleme hatları ve gimbal: katılar, çakışma, kütle, STEP (V310 BESLEME-CAD).

``size_feed_system`` motorun parça planından iki hesap modülünü
(``part_feed_lines``, ``part_gimbal``) doğru sırayla çağırır:
hat kesitleri ve körükler → gimbal ekseninin yeri → gimbal → güzergâhlar.
Ölçü burada TÜRETİLMEZ; yalnız motor parçalarından bağlantı yüzleri okunur.

Yeni geometri türleri (CAD v2 kaydına ek; ``assembly_model`` bugün ikisini de
tanımaz, bağlama yaması kanıt dizinindedir):

* ``sweep_pipe``: ``feed_route`` güzergâhının ``[s0, s1]`` aralığında halka
  kesit süpürmesi. Kapalı hacim ``π/4 (D_o² - D_i²) (s1 - s0)``.
* ``placed_csg``: yerel (s, q, n) çerçevesinde ilkel şekillerin birleşim ve
  farkı; birden çok ``frames`` aynı katının yerleşimleridir.

``motion`` alanı parçanın hangi gövdeyle döndüğünü söyler; ``posed_solids``
sapmış konumu bu alandan kurar. OCC yalnız işlev içinde yüklenir.
"""

import json
import math
from typing import Dict, Optional

import numpy as np

from hrma.analysis import part_feed_lines as pfl
from hrma.analysis import part_gimbal as pg
from hrma.data.materials_db import get_material

__all__ = ['size_feed_system', 'size_hybrid_line', 'attachment_faces', 'build_solids',
           'posed_solids', 'check_interference', 'mass_properties',
           'run_checks', 'write_feed_step', 'assembly_records',
           'closed_form_volume_mm3']

STEP_SCHEMA = 'AP242'
#: Boru hacmi ⟷ kapalı biçim (K2) ve Pappus (K11) toleransı.
VOLUME_REL_TOL = 1e-6


# ---------------------------------------------------------------------------
# Boyutlama zinciri
# ---------------------------------------------------------------------------
def attachment_faces(parts) -> Dict:
    """Motorda gimbalin ve kelepçelerin bağlandığı yüzler.

    ``foot``: kubbe flanşının (L12-dome) ön yüzünde, cıvata pullarının
    içinde kalan halka; ``rim``: gövde flanşının (L12) dış çevresi.
    """
    by = {p['id']: p for p in parts}
    eksik = [i for i in ('L12', 'L12-dome', 'L15-washers') if i not in by]
    if eksik:
        return {'missing': eksik}
    kubbe, fl, pul = by['L12-dome'], by['L12'], by['L15-washers']
    x_on = kubbe['bbox_mm']['x_mm'][0]
    ic = [r for x, r in kubbe['geometry']['profile_rz_mm']
          if abs(x - x_on) < 1e-6]
    on = [p['bbox_mm']['x_mm'][0] for p in parts
          if p['geometry'].get('kind') != 'channel_array'
          and p['bbox_mm']['r_mm'][0] < 1.0
          and p['id'].split('-')[0] not in ('L04', 'L13')]
    r_rim = fl['bbox_mm']['r_mm'][1]
    x_rim = fl['bbox_mm']['x_mm']
    return {
        'missing': [], 'head_front_mm': min(on + [x_on]),
        'foot': {'x_mm': x_on, 'r_in_mm': min(ic),
                 'r_out_mm': pul['bbox_mm']['r_mm'][0] - 0.5,
                 'rim_r_mm': r_rim, 'rim_x_mm': list(x_rim)},
        'rim': {'r_mm': r_rim, 'x_mm': list(x_rim)}}


#: Gimbal açısı sınırının arandığı adım [°].
ANGLE_LIMIT_STEP_DEG = 0.1


def gimbal_angle_limit(motor_data, side, angle_deg, material=None):
    """Hattın körüğünün taşıdığı en büyük gimbal açısı [°] (``angle_deg``den
    küçük, 0,1° adımlı); hiçbir açıda körük yoksa ``None``."""
    def olur(a):
        return pfl.design_line(motor_data, side, angle_deg=a,
                               material=material)['status'] == 'computed'
    lo, hi = 0, int(math.ceil(angle_deg / ANGLE_LIMIT_STEP_DEG))
    while hi - lo > 1:
        m = (lo + hi) // 2
        lo, hi = (m, hi) if olur(m * ANGLE_LIMIT_STEP_DEG) else (lo, m)
    return round(lo * ANGLE_LIMIT_STEP_DEG, 1) if lo else None


def _bellows_refusal(motor_data, lines, angle_deg, material):
    """Körüğü kurulamayan hatların gerekçesi: açı, basınç ve sınır açı."""
    parca, sinir = [], []
    for s, ln in lines.items():
        q = (ln.get('partial') or {})
        if ln['status'] == 'computed' or angle_deg is None or (
                q.get('bellows') or {}).get('status') == 'computed' \
                or not q:
            continue
        a = gimbal_angle_limit(motor_data, s, angle_deg, material)
        ad = {'ox': 'oxidizer', 'fuel': 'fuel'}[s]
        parca.append(
            f'no bellows of the {ad} line carries '
            f"{q['wall']['design_pressure_bar']:.0f} bar at "
            f'{angle_deg:g} deg' + (
                '' if a is None else f'; it does up to {a:.1f} deg'))
        sinir.append(a)
    if not parca:
        return None
    return {'reason': '; '.join(parca), 'angle_deg': angle_deg,
            'largest_angle_deg': None if None in sinir else min(sinir)}


def size_feed_system(plan, motor_data, context: Optional[Dict] = None
                     ) -> Dict:
    """Besleme + gimbal parça kayıtları.

    ``plan``: ``assembly_full.size_full_motor`` çıktısı. ``context`` kullanıcı
    girdileri: ``gimbal_range`` [±derece], ``gimbal_actuator_arm_mm``,
    ``gimbal_material``, ``thrust_offset_mm``, ``slew_acceleration_deg_s2``,
    ``actuator_supply_pressure_bar`` ya da ``actuator_supply`` =
    ``'fuel_pump_discharge'``, ``line_load_factor_g``; isteğe bağlı
    ``engine_inertia_kg_m2`` (pivot etrafında; çağıran hesaplar, bkz.
    ``pivot_inertia_kg_m2``) ya da ``engine_inertia_of`` (pivot x'inden
    atalet veren işlev).
    """
    ctx = dict(context or {})
    parts = plan['parts']
    led = pfl.FeedLedger('liquid', dict(pfl.SOURCES, **pg.SOURCES),
                         dict(pfl.LAYOUT_RULES, **pg.LAYOUT_RULES),
                         pg.GENERATOR_ID)
    yuz = attachment_faces(parts)
    inlets = {s: pfl.inlet_ends(parts, v[4]) for s, v in pfl.SIDES.items()}
    girdi = pg.gimbal_inputs(motor_data, ctx)
    lines = {s: pfl.design_line(motor_data, s, angle_deg=girdi['angle_deg'],
                                material=ctx.get('pipe_material'))
             for s in pfl.SIDES}
    g = {'status': 'not_computed', 'missing_inputs': girdi['missing']}
    tamam = (not yuz['missing'] and all(inlets.values())
             and all(ln['status'] == 'computed' for ln in lines.values()))
    if tamam:
        x_p = pfl.pivot_station_mm(lines, inlets, yuz['head_front_mm'])
        if ctx.get('engine_inertia_of') and not girdi['inertia']:
            girdi['inertia'] = ctx['engine_inertia_of'](x_p)
        oran = sum(len(inlets[s]) * lines[s]['bellows'][
            'bending_rate_per_deg'] for s in lines) * 180.0 / math.pi / 1e3
        g = pg.design_gimbal(girdi, pivot_x_mm=x_p, foot=yuz['foot'],
                             bellows_rate_n_m_rad=oran,
                             joint_reach=lambda r: (
                                 max(pfl.wrap_radii(lines, r, inlets)
                                     .values()),
                                 max(pfl.joint_half_height_mm(ln)
                                     for ln in lines.values())))
    if g['status'] == 'computed':
        pg.emit_parts(led, g)
        hub_x = x_p - g['pivot_height_mm'] - g['plate_mm'] \
            - pg.hub_thickness_mm(g)
        ctx.update(hub={'kind': 'plate', 'x_mm': hub_x,
                        'r_in': g['hub_foot_r_mm'], 'r_out': g['hub_r_mm']},
                   rim=yuz['rim'])
        led.checks['gimbal'] = _gimbal_check(g)
    else:
        eksik = list(dict.fromkeys(
            yuz['missing'] + (g.get('missing_inputs') or [])
            + [v[4] for s, v in pfl.SIDES.items() if not inlets[s]]))
        koruk = _bellows_refusal(motor_data, lines, girdi['angle_deg'],
                                 ctx.get('pipe_material'))
        if koruk:
            led.checks['gimbal_angle_limit'] = dict(koruk, ok=False)
            eksik = ['gimbal_range'] + [e for e in eksik
                                        if e != 'gimbal_range']
        neden = [g.get('reason')] if g.get('reason') else []
        if koruk:
            neden.append(koruk['reason'])
        if len(eksik) > bool(koruk):
            neden.append('missing: ' + ', '.join(eksik[bool(koruk):]))
        led.skip('L30', 'gimbal', '80_gimbal', 'mount', 'structural',
                 'input_required', 'the gimbal is not drawn: '
                 + '; '.join(neden), fields=eksik)
        led.checks['gimbal'] = {'ok': None, 'missing': eksik}
    a = led.result()
    b = pfl.size_parts(motor_data, 'liquid', dict(
        ctx, parts=parts, gimbal=g, lines=lines))
    koruk = a['checks'].get('gimbal_angle_limit')
    if koruk:       # "bellows, hinge" bir girdi adı değildir: neden yazılır
        for n in b['not_modelled']:
            if n['id'] == 'L20':
                diger = [f for f in dict.fromkeys(n['fields_looked_for'])
                         if f not in ('bellows', 'hinge', 'gimbal',
                                      'gimbal_range')]
                n['fields_looked_for'] = ['gimbal_range'] + diger
                n['reason'] = 'the feed lines are not drawn: ' \
                    + koruk['reason'] + ('; missing: ' + ', '.join(diger)
                                         if diger else '')
    out = {'generator': 'hrma.export.cad_feed_system.size_feed_system',
           'motor_type': 'liquid', 'parts': a['parts'] + b['parts'],
           'not_modelled': a['not_modelled'] + b['not_modelled'],
           'sources': dict(a['sources'], **b['sources']),
           'checks': dict(a['checks'], **b['checks']),
           'gimbal': g, 'lines': lines, 'layout': b.get('layout') or {},
           'declared_not_modelled': dict(pfl.NOT_MODELLED,
                                         **pg.NOT_MODELLED)}
    out['checks']['safety'] = safety_table(out['parts'])
    return out


class _AxisLine(pfl._Line):
    """Motor ekseninde düz hat: çerçevenin radyal yönü +Y'dir (eksendeki
    noktanın radyal yönü yoktur)."""

    def frame(self, govde, s):
        return pfl.route_frame(self.r[govde], s, [0.0, 1.0, 0.0])


def size_hybrid_line(plan, motor_data, context: Optional[Dict] = None
                     ) -> Dict:
    """Hibritin oksitleyici hattı: ara yüz flanşı, ana vana, basınç ağzı.

    Hibrit çözümü hat yayımlamaz; ama kubbenin giriş ağzı (``H05``) akış
    hızından boyutlanmıştır ve hattın çapı odur. Cidar, flanş ve vana sıvı
    motorla AYNI hesaplardan (``part_feed_lines``) gelir: basınç enjektörün
    besleme basıncı, tepe vananın ani kapanmasıdır (Joukowsky). Güzergâh düz
    ve eksendedir; tankın yeri bilinmediği için hat ara yüz flanşında biter.
    Yatay yük (g) girilmezse borunun eğilmesi denetlenmez ve bu yazılır.
    """
    from hrma.engines import liquid_rocket_engine as lre
    ctx = context or {}
    led = pfl.FeedLedger('hybrid', pfl.SOURCES, pfl.LAYOUT_RULES,
                         'hrma.export.cad_feed_system.size_hybrid_line')

    def bitir(ln=None, yer=None):
        a = led.result()
        return {'motor_type': 'hybrid', 'parts': a['parts'],
                'not_modelled': a['not_modelled'], 'sources': a['sources'],
                'checks': a['checks'], 'layout': yer or {},
                'lines': {'ox': ln} if ln else {}}

    def eksik(neden, alanlar):
        for pid, ad, sinif in (('H20', 'oxidizer_feed_line', 'flow_path'),
                               ('H22', 'oxidizer_main_valve',
                                'pressure_boundary')):
            led.skip(pid, ad, '70_feed', 'feed', sinif, 'input_required',
                     neden, fields=list(alanlar))
        return bitir()
    giris = pfl.inlet_ends([dict(p, id='H05-1') for p in plan['parts']
                            if p['id'] == 'H05'], 'H05')
    alan = {'mdot_kg_s': 'mdot_ox',
            'pressure_bar': 'injector_design.feed_pressure_bar'}
    deg = {k: pfl.pr.lookup(motor_data, (v,))[0] for k, v in alan.items()}
    akiskan = 'n2o' if str(motor_data.get('oxidizer_type') or motor_data.get(
        'oxidizer') or 'n2o').lower() in ('n2o', 'nitrous_oxide') else None
    yok = [alan[k] for k, v in deg.items() if v is None] + (
        [] if giris else ['H05 (oxidizer inlet)']) + (
        [] if akiskan else ['oxidizer_type'])
    if yok:
        return eksik('the oxidizer line needs the inlet port, the flow and '
                     'the feed pressure; missing: ' + ', '.join(yok), yok)
    if len(giris) != 1 or not giris[0]['axial']:
        return eksik('the oxidizer line is drawn for one inlet on the motor '
                     'axis', ['H05'])
    g0 = giris[0]
    oz = pfl.FLUID_PROPERTIES[akiskan]
    # Yoğunluk motorun kendi tank durumundan; yoksa su koçu tablosundan.
    rho = pfl.pr.lookup(motor_data, (
        'oxidizer_tank_slosh.liquid_density_kg_m3',))[0] or float(
            oz['density_kg_m3'])
    bore = 2.0 * g0['inner_r_mm']
    mat = ctx.get('pipe_material') or lre.WATER_HAMMER_DEFAULT_PIPE_MATERIAL
    T = oz.get('vapor_pressure_ref_K')
    hiz = deg['mdot_kg_s'] / (rho * math.pi / 4.0 * (bore / 1e3) ** 2)
    wall = pfl.size_wall_with_surge(
        fluid=akiskan, line_length_m=1.0, inner_diameter_m=bore / 1e3,
        working_pressure_bar=deg['pressure_bar'], flow_velocity_m_s=hiz,
        material=mat, temperature_K=T, working_pressure_reference='absolute')
    if wall['status'] != 'computed':
        return eksik('the line wall is not computed: '
                     + str(wall.get('reason')), ['pipe_material'])
    P = wall['design_pressure_bar']

    def wall_of(b):
        r = pfl.size_pipe_wall(inner_diameter_m=b / 1e3, material=mat,
                               design_pressure_bar=P, temperature_K=T)
        return r['wall_thickness_selected_mm'] \
            if r['status'] == 'computed' else None
    od = wall['outer_diameter_mm']
    ln = {'status': 'computed', 'side': 'ox', 'wall': wall, 'material': mat,
          'pressure_mpa': P / 10.0, 'bore_mm': bore, 'od_mm': od,
          'wall_mm': wall['wall_thickness_selected_mm'],
          'sf': pfl.MAWP_YIELD_SAFETY_FACTOR, 'hinge_material': mat,
          'bend_radius_mm': pfl.BEND_RADIUS_MIN_OD.get(mat, 1.5) * od,
          'inputs': {'density': rho, 'velocity_m_s': hiz, 'temperature_k': T,
                     'bore_mm_field': 'H05.bore (part_inlets.design_head)',
                     'fluid': akiskan}}
    ln['valve'] = pfl.design_valve(
        bore_mm=bore, pressure_mpa=P / 10.0, shut_pressure_mpa=deg[
            'pressure_bar'] / 10.0, wall_of=wall_of, material=mat)
    ln['flange'] = pfl.design_flange(
        bore_mm=bore, pipe_od_mm=od, load_wall_mm=ln['wall_mm'],
        pressure_mpa=P / 10.0, material=mat, sf=ln['sf'], temperature_k=T,
        fluid=akiskan)
    kotu = [k for k in ('valve', 'flange') if ln[k]['status'] != 'computed']
    if kotu:
        return eksik('; '.join(f"{k}: {ln[k].get('reason')}" for k in kotu),
                     kotu)
    w = pfl.LAYOUT_RULES['WELD_STRAIGHT_RULE']['value'] * od
    uc = np.asarray(g0['point_mm'], float)
    boy = pfl.pr.ceil_step(ln['flange']['thickness_mm'] + pfl.NECK_MM
                           + pfl.valve_stack(ln) + pfl.boss_length(ln)
                           + 3.0 * w)
    rt = pfl.route_mm([(uc - [boy, 0, 0]).tolist(), uc.tolist()],
                      ln['bend_radius_mm'])
    n_g = ctx.get('line_load_factor_g')
    hat = _AxisLine(led, ln, 'ox-1', g0, {'vehicle': rt}, None, n_g, True)
    hat.mat = {'key': mat, 'field': 'pipe_material' if ctx.get(
        'pipe_material') else 'liquid_rocket_engine.'
        'WATER_HAMMER_DEFAULT_PIPE_MATERIAL', 'note':
        'user input' if ctx.get('pipe_material') else
        'default pipe alloy of the water-hammer module; the hybrid result '
        'has no line material'}
    hat.stress = {'vehicle': {} if n_g is None else pfl.analyze_pipe_stress(
        wall=wall, inner_diameter_m=bore / 1e3, fluid_density_kg_m3=rho,
        fluid_temperature_K=T, route=rt,
        transverse_load_factor_g=float(n_g))}
    s = hat.interface() + w
    s = hat.valve('vehicle', s) + w
    hat.boss('vehicle', s + pfl.boss_length(ln) / 2.0, 'pressure')
    no, s = 0, 0.0
    for a, b in sorted(hat.fill['vehicle']) + [(boy, boy)]:
        if a - s > 1e-6:
            no += 1
            hat.pipe('vehicle', no, s, a)
        s = max(s, b)
    for p in led.parts:         # hibrit katalog harfi
        p['id'] = 'H' + p['id'][1:]
        for f in p['interfaces']:
            if str(f.get('with')).startswith('L2'):
                f['with'] = 'H' + f['with'][1:]
        if p.get('joint'):
            p['joint'] = 'H' + p['joint'][1:]
    led.checks['oxidizer_line'] = {
        'ok': True, 'velocity_m_s': hiz, 'design_pressure_bar': P,
        'working_pressure_bar': deg['pressure_bar'],
        'interface_x_mm': float(uc[0] - boy), 'bending_checked':
        n_g is not None, 'note': 'the tank position is not known: the line '
        'ends at the vehicle interface flange'}
    led.checks['safety'] = safety_table(led.parts)
    return bitir(ln, {'ox-1': {'routes': {'vehicle': rt}, 'side': 'ox',
                               'inlet': dict(g0, id='H05'),
                               'stations': hat.stations}})


def _gimbal_check(g):
    ac = g['actuators']
    r = {'ok': bool(g['foot_ring']['fits']), 'pivot_x_mm': g['pivot_x_mm'],
         'angle_deg': g['inputs']['angle_deg'], 'bearing': g['bearing'],
         'load_cases': g['hardware']['load_cases'],
         'bolts': g['hardware']['bolts'],
         'gimbal_actuator_arm_mm': g['inputs']['arm_mm']}
    if ac['status'] == 'computed':
        r['ok'] = r['ok'] and ac['body_fits']
        r['actuator'] = {k: ac[k] for k in (
            'force_n', 'supply_mpa', 'bore_mm', 'rod_mm', 'stroke_mm',
            'body_length_mm', 'body_minimum_mm', 'misalignment_deg')}
    return r


def safety_table(parts):
    """Emniyeti hedefinin altında kalan yük taşıyan parçalar."""
    kotu, en_az = [], None
    for p in parts:
        s = p.get('safety') or {}
        hedef = s.get('target')
        if hedef is None:
            continue
        for k, v in s.items():
            if not isinstance(v, (int, float)) or isinstance(v, bool):
                continue
            esik = {'bolt_proof_at_max_preload': 1.0,
                    'bolt_washer_bearing_yield': 1.0}.get(k, hedef)
            if k.endswith('_on_limit'):
                esik = 1.0          # sınırın kendisi SF'yi içerir
            if not (k.endswith('SF') or k.startswith(('bolt_', 'ring_'))
                    or k == 'area_replacement_ratio'):
                continue
            pay = v / esik
            if en_az is None or pay < en_az[2]:
                en_az = (p['id'], k, pay)
            if pay < 1.0 - 1e-9:
                kotu.append({'part': p['id'], 'check': k, 'value': v,
                             'target': esik})
    return {'ok': not kotu, 'below_target': kotu, 'lowest_margin': en_az}


# ---------------------------------------------------------------------------
# Katılar
# ---------------------------------------------------------------------------
def _boolean(govde, takim, birlesim=False):
    from hrma.export.assembly_solids import _boolean as b
    return b(govde, takim, birlesim)


def _profile_solid(op):
    from build123d import Axis, Face, Vector, Wire, revolve
    nok = [Vector(a, b, 0.0) for a, b in op['profile']]
    return revolve(Face(Wire.make_polygon(nok, close=True)), axis=Axis.X,
                   clean=False)


def _bellows_solid(op):
    """U dalgalı körük: yay ve düz kenarlardan gerçek kesit."""
    from build123d import Axis, Edge, Face, Vector, Wire, revolve
    p, T = op['pitch'], op['wall']
    ro_k = op['root_r']                     # kök dalganın dış yarıçapı
    r_r = ro_k - T / 2.0                    # orta çizgi kök yarıçapı
    r_c = r_r + op['height']
    rho = p / 4.0
    n = op['convolutions']
    s0 = -(n - 1) * p / 2.0
    y_t, y_b = r_c - rho, r_r + rho         # tepe ve kök yay merkezleri
    alt = ro_k - T

    def yol(dis):
        """Bir yüzün kenarları (soldan sağa). ``dis``: hava tarafı."""
        a, b = (rho + T / 2, rho - T / 2) if dis else (rho - T / 2,
                                                       rho + T / 2)
        ucta = s0 - a
        kenar, q = [], Vector(ucta, alt, 0)
        for i in range(n):
            c = s0 + i * p
            u = Vector(c - a, y_t, 0)
            kenar.append(Edge.make_line(q, u))
            v = Vector(c + a, y_t, 0)
            kenar.append(Edge.make_three_point_arc(
                u, Vector(c, y_t + a, 0), v))
            if i < n - 1:
                w = Vector(c + p / 2 - b, y_b, 0)
                kenar.append(Edge.make_line(v, w))
                q = Vector(c + p / 2 + b, y_b, 0)
                kenar.append(Edge.make_three_point_arc(
                    w, Vector(c + p / 2, y_b - b, 0), q))
            else:
                q = Vector(c + a, alt, 0)
                kenar.append(Edge.make_line(v, q))
        return kenar, Vector(ucta, alt, 0), q
    dk, d0, d1 = yol(True)
    ik, i0, i1 = yol(False)
    tel = Wire(dk + [Edge.make_line(d1, i1)] + ik + [Edge.make_line(i0, d0)])
    return revolve(Face(tel), axis=Axis.X)


def _primitive(op):
    """İlkel şekil, yerel eksenlerde (X = s, Y = q, Z = n)."""
    from build123d import (Box, Face, Plane, Pos, Sphere, Vector, Wire,
                           extrude)
    from hrma.export.assembly_solids import _cylinder
    t = op['shape']
    if t == 'revolve':
        return _profile_solid(op)
    if t == 'cylinder':
        return _cylinder(op['p0'], {'s': (1, 0, 0), 'q': (0, 1, 0),
                                    'n': (0, 0, 1)}[op['axis']], op['r'],
                         op['length'])
    if t == 'strut':
        d = np.subtract(op['p1'], op['p0'])
        return _cylinder(op['p0'], d, op['r'], float(np.linalg.norm(d)))
    if t == 'sphere':
        # Kutup ekseni deliğin ekseniyle aynı olmalı: dikiş çizgisini kesen
        # delikli küre yüzü STEP'ten %21 fazla hacimle geri okunuyor.
        d = {'s': (1, 0, 0), 'q': (0, 1, 0), 'n': (0, 0, 1)}[op['axis']]
        return Plane(origin=Vector(*op['p0']), z_dir=Vector(*d)) \
            * Sphere(op['r'])
    if t == 'box':
        b = np.subtract(op['max'], op['min'])
        m = np.add(op['max'], op['min']) / 2.0
        return Pos(*m) * Box(*b)
    if t == 'prism':
        yuz = Face(Wire.make_polygon([Vector(op['from'], y, z) for y, z in
                                      op['polygon']], close=True))
        return extrude(yuz, amount=op['to'] - op['from'], dir=(1, 0, 0))
    if t == 'hex':
        r = op['across_flats'] / math.sqrt(3.0)
        nok = [Vector(op['from'], r * math.cos(math.pi / 3 * i),
                      r * math.sin(math.pi / 3 * i)) for i in range(6)]
        return extrude(Face(Wire.make_polygon(nok, close=True)),
                       amount=op['to'] - op['from'], dir=(1, 0, 0))
    if t == 'bellows':
        return _bellows_solid(op)
    raise ValueError(f'unknown shape {t!r}')


def _transform(kati, R, t):
    """Dönme + öteleme uygulanmış yerleşim; geometri paylaşılır
    (``shared_solids``: STEP'te ve GLB'de tek tanım)."""
    from hrma.export.shared_solids import placed
    return placed(kati, R, t)


def _frame_rt(f):
    s, q = np.asarray(f['s_dir']), np.asarray(f['q_dir'])
    return np.column_stack([s, q, np.cross(s, q)]), np.asarray(
        f['origin_mm'], float)


def pipe_solid(geo, with_bosses=True):
    """Halka kesitin güzergâh boyunca süpürülmesi (silindir + torus)."""
    from build123d import Edge, Face, Plane, Vector, Wire
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakePipe
    rt, s0, s1 = geo['route'], geo['s0_mm'], geo['s1_mm']
    kenar = []
    for seg in rt['segments']:
        a = max(s0 / 1e3, seg['s0_m'])
        b = min(s1 / 1e3, seg['s0_m'] + seg['length_m'])
        if b - a < 1e-9:
            continue
        pt = [Vector(*(pfl._segment_point(seg, u - seg['s0_m']) * 1e3))
              for u in (a, 0.5 * (a + b), b)]
        kenar.append(Edge.make_line(pt[0], pt[2]) if seg['kind'] ==
                     'straight' else Edge.make_three_point_arc(*pt))
    f = pfl.route_frame(rt, s0, [0.0, 0.3, 0.7])
    pl = Plane(origin=f['origin_mm'], z_dir=f['s_dir'])
    yuz = Face(Wire([Edge.make_circle(geo['outer_diameter_mm'] / 2,
                                      plane=pl)]),
               [Wire([Edge.make_circle(geo['inner_diameter_mm'] / 2,
                                       plane=pl)])])
    k = BRepOffsetAPI_MakePipe(Wire(kenar).wrapped, yuz.wrapped)
    from build123d import Compound
    boru = Compound(k.Shape()).solids()[0]
    if with_bosses and geo.get('bosses'):
        delik = []
        for b in geo['bosses']:
            p = np.asarray(pfl.route_frame(rt, b['s_mm'], [0, .3, .7])[
                'origin_mm'])
            # Eksendeki hatta radyal yön yoktur: +Y (``_AxisLine.frame``).
            fr = pfl.route_frame(rt, b['s_mm'], [0.0, p[1], p[2]]
                                 if math.hypot(p[1], p[2]) > 1e-6
                                 else [0.0, 1.0, 0.0])
            from hrma.export.assembly_solids import _cylinder
            delik.append(_cylinder(p, fr['q_dir'], b['d_mm'] / 2.0,
                                   geo['outer_diameter_mm']))
        boru = _boolean(boru, delik).solids()[0]
    return boru


def bolt_dimensions(ops):
    """Altıköşe başlı cıvatanın ölçüleri (``bolt_chamfers``in ``std``si):
    baş prizması ve onun yüzünden çıkan silindir; başka biçimde ``None``."""
    if len(ops) != 2 or [o['shape'] for o in ops] != ['hex', 'cylinder'] or \
            any(o['op'] != 'add' for o in ops):
        return None
    bas, gov = ops
    if gov['axis'] != 's' or abs(gov['p0'][0] - bas['to']) > 1e-9 or \
            any(gov['p0'][1:]):
        return None
    return {'d_mm': 2.0 * gov['r'], 'length_mm': gov['length'],
            'across_flats_mm': bas['across_flats'],
            'head_height_mm': bas['to'] - bas['from']}


def build_part(rec, cache=None):
    """Bir kaydın nötr konumdaki katıları. ``cache``: aynı biçimli parçalar
    (aynı boy pul, somun, cıvata) örnek katıyı paylaşır."""
    geo = rec['geometry']
    if geo['kind'] == 'sweep_pipe':
        return [pipe_solid(geo)]
    if cache is not None:
        anahtar = json.dumps(geo['ops'], sort_keys=True, default=float)
        if anahtar in cache:
            return [_transform(cache[anahtar], *_frame_rt(f))
                    for f in geo['frames']]
    ekle = [_primitive(o) for o in geo['ops'] if o['op'] == 'add']
    kes = [_primitive(o) for o in geo['ops'] if o['op'] == 'cut']
    k = ekle[0]
    if len(ekle) > 1:
        k = _boolean(k, ekle[1:], True)
    if kes:
        k = _boolean(k, kes)
    std = bolt_dimensions(geo['ops'])
    if std is not None:         # uç ve baş pahı: motorun cıvatalarıyla aynı
        from hrma.export.assembly_solids import chamfered_bolt
        k = chamfered_bolt(k, std, geo['ops'][1]['p0'][0], 1) or k
    s = k.solids()
    if len(s) != 1 or not s[0].is_valid:
        raise ValueError(f"part {rec['id']}: {len(s)} solids or an invalid "
                         'solid')
    if cache is not None:
        cache[anahtar] = s[0]
    return [_transform(s[0], *_frame_rt(f)) for f in geo['frames']]


def build_solids(result) -> Dict:
    """``{kimlik: [katı, ...]}``; ad ve rol rengi yazılı."""
    from build123d import Color
    from hrma.export.cad_solids import _hex_rgb
    out = {}
    for rec in result['parts']:
        ks = build_part(rec)
        for k, ad in zip(ks, solid_names(rec)):
            k.label = ad
            k.color = Color(*_hex_rgb(rec['color']))
        out[rec['id']] = ks
        kutu = [k.bounding_box() for k in ks]
        rec['bbox_xyz_mm'] = [[min(getattr(b.min, e) for b in kutu),
                               max(getattr(b.max, e) for b in kutu)]
                              for e in 'XYZ']
        V = sum(k.volume for k in ks)
        rec['volume_mm3'], rec['volume_source'] = V, 'occ'
    return out


def solid_names(rec):
    n = rec['count']
    return [rec['name']] if n == 1 else [
        f"{rec['name']}_{i + 1:02d}" for i in range(n)]


def closed_form_volume_mm3(rec):
    """Kapalı biçim hacim: boru (ağız deliksiz) ve tek dönel gövdeler; başka
    şekilde ``None``."""
    geo = rec['geometry']
    if geo['kind'] == 'sweep_pipe':
        return math.pi / 4.0 * (geo['outer_diameter_mm'] ** 2
                                - geo['inner_diameter_mm'] ** 2) * (
            geo['s1_mm'] - geo['s0_mm'])
    if len(geo['ops']) == 1 and geo['ops'][0]['shape'] == 'revolve':
        return pfl._ops_mass_bound(geo['ops']) * rec['count']
    return None


# ---------------------------------------------------------------------------
# Sapmış konum
# ---------------------------------------------------------------------------
def body_transforms(result, alpha_deg, beta_deg) -> Dict:
    """``motion`` adı → ``(R, t)``. Körük iki ucunun ortalama dönmesini
    alır (açının yarısı; gerçek körük yay biçiminde bükülür)."""
    g = result['gimbal']
    ps = pg.pose(g, alpha_deg, beta_deg)
    out = dict(ps)
    ac = g['actuators']
    if ac['status'] == 'computed':
        for a in ac['items']:
            q = pg.actuator_pose(a, ps['engine'])
            out[f"actuator:{a['index']}:body"] = q['body']
            out[f"actuator:{a['index']}:rod"] = q['rod']
    for ad, y in result['layout'].items():
        for j, (o, _s, q) in enumerate(y['routes']['joints'], 1):
            aci = alpha_deg if j == 1 else beta_deg
            govde = ps['vehicle'] if j == 1 else ps['ring']
            eks = np.asarray(g['u_dir'] if j == 1 else g['w_dir'])
            R = pg.rotation(eks, aci / 2.0)
            piv = np.array([g['pivot_x_mm'], 0.0, 0.0])
            R1, t1 = govde
            out[f'joint:{ad}:{j}'] = (R1 @ R, R1 @ (piv - R @ piv) + t1)
            del o, _s, q
    return out


def posed_solids(result, solids, alpha_deg, beta_deg) -> Dict:
    """Sapmış konumdaki katılar (motor tarafı parçalar da taşınır)."""
    tr = body_transforms(result, alpha_deg, beta_deg)
    hareket = {p['id']: p['motion'] for p in result['parts']}
    out = {}
    for pid, ks in solids.items():
        rt = tr[hareket.get(pid, 'engine')]
        out[pid] = ks if hareket.get(pid) == 'vehicle' else [
            _transform(k, *rt) for k in ks]
    return out


def joint_closure(result, alpha_deg, beta_deg) -> Dict:
    """Hat kinematiği: her mafsal merkezinin iki gövdedeki yeri arasındaki
    fark ve mafsalın kendi ekseni dışına açısı."""
    g = result['gimbal']
    ps = pg.pose(g, alpha_deg, beta_deg)
    fark = kacik = aci_en = 0.0
    for y in result['layout'].values():
        for j, (o, s, q) in enumerate(y['routes']['joints'], 1):
            a, b = (('vehicle', 'ring'), ('ring', 'engine'))[j - 1]
            fark = max(fark, float(np.linalg.norm(
                pg.move(ps[a], o) - pg.move(ps[b], o))))
            qa, qb = ps[a][0] @ q, ps[b][0] @ q
            kacik = max(kacik, math.degrees(float(np.linalg.norm(
                np.cross(qa, qb)))))
            sa, sb = ps[a][0] @ s, ps[b][0] @ s
            aci_en = max(aci_en, math.degrees(math.atan2(float(
                np.linalg.norm(np.cross(sa, sb))), float(sa @ sb))))
    return {'gap_mm': fark, 'hinge_axis_error_deg': kacik,
            'joint_angle_deg': aci_en}


# ---------------------------------------------------------------------------
# Çakışma
# ---------------------------------------------------------------------------
#: Sapmış konumda körük katısı yarım açıyla döndürülür (gerçekte yay biçiminde
#: bükülür); kendi mafsalının uçlarıyla teması bu yüzden denetlenmez.
def _own_joint(a, b):
    return a.startswith('L24-') and b.startswith('L24-') and \
        (a.endswith('bellows') or b.endswith('bellows')) and \
        '-'.join(a.split('-')[:3]) == '-'.join(b.split('-')[:3])


def _boxes(ks):
    out = []
    for k in ks:
        b = k.bounding_box()
        out.append((b.min.X, b.min.Y, b.min.Z, b.max.X, b.max.Y, b.max.Z))
    return np.array(out)


def _oriented_box(kati, tol):
    """Katının yönlü sınır kutusu (OCC), ``tol`` kadar şişirilmiş."""
    from OCP.Bnd import Bnd_OBB
    from OCP.BRepBndLib import BRepBndLib
    b = Bnd_OBB()
    BRepBndLib.AddOBB_s(kati.wrapped, b, False, False, True)
    b.Enlarge(tol)
    return b


def check_interference(solids, others=None, tol=None, deflected=False,
                       skip=None, progress=None) -> Dict:
    """``start_interference`` + sonucu topla (tek süreçte)."""
    return start_interference(solids, others, tol, deflected, skip)(progress)


#: Yan sürece bir seferde verilen çift sayısı.
PAIRS_PER_JOB = 12


def start_interference(solids, others=None, tol=None, deflected=False,
                       skip=None, pool=None):
    """Çift çift OCC ortak hacmi. ``others``: motorun katıları (kendi
    aralarında denetlenmez). Derinlik ``2V/A`` montaj toleransını aşarsa
    çakışmadır. ``skip(a, b)`` doğru dönen çift atlanır (aynı rijit gövde).
    Döner ``bitir(progress)``: ``progress(a, b)`` ölçülen her çiftten sonra
    çağrılır. ``pool`` verilirse ölçüm yan süreçlerde hemen başlar.

    Kutuları değen ama YÖNLÜ kutuları ayrık çiftte ortak hacim yoktur;
    boolean kurulmaz (``pairs_apart``)."""
    from hrma.export.assembly_interference import _occ_common
    from hrma.export.assembly_model import contact_tolerance_mm
    tol = contact_tolerance_mm() if tol is None else tol
    liste = [(p, k, True) for p, ks in solids.items() for k in ks] + [
        (p, k, False) for p, ks in (others or {}).items() for k in ks]
    kutu = _boxes([k for _p, k, _y in liste])
    olculecek, atlanan, ayrik = [], [], 0
    yonlu = {}

    def yk(i):
        if i not in yonlu:
            yonlu[i] = _oriented_box(liste[i][1], tol)
        return yonlu[i]
    for i, (a, ka, _ya) in enumerate(liste):
        if not _ya:
            break
        dok = np.all((kutu[i, :3] <= kutu[i + 1:, 3:] + tol)
                     & (kutu[i + 1:, :3] <= kutu[i, 3:] + tol), axis=1)
        for j in np.nonzero(dok)[0] + i + 1:
            b, kb, _yb = liste[j]
            if a == b and ka is kb:
                continue
            if skip and skip(a, b):
                continue
            if deflected and _own_joint(a, b):
                atlanan.append((a, b))
                continue
            if yk(i).IsOut(yk(int(j))):
                ayrik += 1
                continue
            olculecek.append((i, int(j)))
    isler = None
    if pool is not None:
        from hrma.export import cad_workers
        sira = {}       # parçanın liste içindeki ilk satırı
        for n, (p, _k, _y) in enumerate(liste):
            sira.setdefault(p, n)
        anahtar = {}

        def yer(n):
            p = liste[n][0]
            if p not in anahtar:
                ks = solids[p] if p in solids else others[p]
                anahtar[p] = pool.solids_key(p, ks)
            return anahtar[p], n - sira[p]
        ikili = [(*yer(i), *yer(j)) for i, j in olculecek]
        isler = [pool.submit(cad_workers.common_volumes_job,
                             ikili[q:q + PAIRS_PER_JOB])
                 for q in range(0, len(ikili), PAIRS_PER_JOB)]

    def bitir(progress=None):
        cift = []
        for n, (i, j) in enumerate(olculecek):
            a, b = liste[i][0], liste[j][0]
            v, s = _occ_common(liste[i][1], liste[j][1]) if isler is None \
                else isler[n // PAIRS_PER_JOB].result()[n % PAIRS_PER_JOB]
            if progress is not None:
                progress(a, b)
            d = 2.0 * v / s if s > 0.0 else 0.0
            if d > tol:
                cift.append({'a': a, 'b': b, 'volume_mm3': v,
                             'depth_mm': d})
        return {'ok': not cift, 'pairs': cift,
                'pairs_checked': len(olculecek), 'pairs_apart': ayrik,
                'not_compared': sorted(set(atlanan)), 'tolerance_mm': tol}
    return bitir


# ---------------------------------------------------------------------------
# Kütle
# ---------------------------------------------------------------------------
def _inertia(ks, x0):
    """Katı kümesinin hacmi, birinci ve (x0 etrafında) ikinci momentleri.
    İntegral paylaşılan geometri başına bir kezdir; yerleşimler onun kendi
    merkezindeki momentlerinin döndürülmüşüdür."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from hrma.export.shared_solids import ShapeIndex

    def olc(sekil):
        p = GProp_GProps()
        BRepGProp.VolumeProperties_s(sekil, p)
        m, q = p.MatrixOfInertia(), p.CentreOfMass()
        return p.Mass(), np.array([q.X(), q.Y(), q.Z()]), np.array(
            [[m.Value(i, j) for j in (1, 2, 3)] for i in (1, 2, 3)])
    ornekler = ShapeIndex()
    V, c, I = 0.0, np.zeros(3), np.zeros((3, 3))
    for k in ks:
        v, q, a = ornekler.get(k, olc)
        t = getattr(k, 'wrapped', k).Location().Transformation()
        M = np.array([[t.Value(i, j) for j in (1, 2, 3, 4)]
                      for i in (1, 2, 3)])
        R = M[:, :3]
        q = R @ q + M[:, 3]
        r = q - [x0, 0.0, 0.0]
        V += v
        c += v * q
        I += R @ a @ R.T + v * (float(r @ r) * np.eye(3) - np.outer(r, r))
    return V, c, I


def mass_properties(result, solids, x_ref_mm=0.0) -> Dict:
    """Parça ve toplam kütle [kg], ağırlık merkezi, hareketli atalet.

    Yoğunluğu ``materials_db``de olmayan parça (elastomer conta) adıyla
    eksik yazılır.
    """
    satir, eksik = [], []
    M, C, J = 0.0, np.zeros(3), np.zeros((3, 3))
    hareketli = 0.0
    for rec in result['parts']:
        key = (rec.get('material') or {}).get('key')
        if key is None:
            eksik.append(rec['id'])
            rec['mass_kg'] = None
            continue
        rho = float(get_material(key)['density']) * 1e-9
        V, c, I = _inertia(solids[rec['id']], x_ref_mm)
        rec['mass_kg'] = V * rho
        satir.append((rec['id'], V * rho))
        M += V * rho
        C += c * rho
        J += I * rho
        if rec['motion'] != 'vehicle':
            hareketli += V * rho
    return {'total_kg': M, 'centre_mm': (C / M).tolist() if M else None,
            'inertia_kg_m2_at_ref': (J * 1e-6).tolist(),
            'reference_x_mm': x_ref_mm, 'gimballed_kg': hareketli,
            'parts': satir, 'missing_density': eksik}


def pivot_inertia_kg_m2(empty_state, x_pivot_mm) -> float:
    """Motorun gimbal ekseni etrafındaki ataleti: ``assembly_mass`` boş durum
    kaydından paralel eksenle (iki enine atalet momentinin büyüğü)."""
    m = float(empty_state['mass_kg'])
    enine = empty_state['inertia_cg_kg_m2']
    return float(max(enine['Iyy'], enine['Izz'])) + m * (
        (float(empty_state['cg_mm'][0]) - x_pivot_mm) / 1e3) ** 2


def run_checks(result) -> Dict:
    """Her düz hattın gerçek kütleyle taşınması: serbest uç momenti ve ilk
    doğal frekans (K14). ``mass_properties`` önce çağrılmış olmalıdır.

    Mafsal pimi moment taşımadığı için sargı borusu iki yanındaki hatların
    ucuna asılıdır: her uç yarım sargıyı ve kendi mafsalını konsol taşır.
    Desteğin ötesindeki kütle x uzaklık toplanır (yön bilinmediği için en
    büyük kol); iki destek arası basit kiriş sayılır (``wL²/8 + P a b/L``).
    """
    from hrma.analysis.line_modal import analyze_line_modal
    from hrma.analysis.pipe_stress import (B313_SOURCE, pipe_section,
                                           sustained_stress)
    from hrma.constants import G_0
    kg = {p['id']: p.get('mass_kg') for p in result['parts']}
    out = {}
    for ad, y in result['layout'].items():
        ln = result['lines'][y['side']]
        k = pipe_section(ln['bore_mm'] / 1e3, ln['wall_mm'] / 1e3)
        rho_f = ln['inputs']['density']
        n_g = next(p['safety']['load_factor_g'] for p in result['parts']
                   if p['id'].startswith(f'L20-{ad}-'))
        w = (float(get_material(ln['material'])['density'])
             * k['metal_area_m2'] + rho_f * k['flow_area_m2'])

        def topla(*on):
            return sum(m or 0.0 for i, m in kg.items() if any(
                i.startswith(f'{o.split("|")[0]}-{ad}{o.split("|")[1]}')
                for o in on))
        yari = 0.5 * w * y['routes']['ring']['length_m']
        satir = {}
        for govde, uc, j in (('vehicle', 1.0, 1), ('engine', 0.0, 2)):
            rt, boy = y['routes'][govde], y['routes'][govde]['length_m']
            kutle = []
            for i in y['stations'][govde]:
                m = {'filter': topla('L23|', 'L27|-filter', 'L28|-filter'),
                     'main_valve': topla('L22|', 'L21|-valve', 'L27|-valve',
                                         'L28|-valve')}.get(i['name'])
                if m:
                    kutle.append({'name': i['name'], 's_m': i['s_mm'] / 1e3,
                                  'mass_kg': m})
            mafsal = topla(f'L24|-{j}') + yari
            kutle.append({'name': 'joint_and_half_wrap', 's_m': uc * boy,
                          'mass_kg': mafsal})
            des = [{'s_m': (1.0 - uc) * boy, 'kind': 'fixed'}] + [
                {'s_m': i['s_mm'] / 1e3, 'kind': 'pinned'}
                for i in y['stations'][govde] if i.get('support')]
            uzak = max(des, key=lambda q: q['s_m'] * (1 if uc else -1))
            p0 = np.array(pfl.route_frame(rt, uzak['s_m'] * 1e3,
                                          [0, .3, .7])['origin_mm']) / 1e3
            ds = np.linspace(uzak['s_m'], uc * boy, 81)
            kol = [np.linalg.norm(np.array(pfl.route_frame(
                rt, s * 1e3, [0, .3, .7])['origin_mm']) / 1e3 - p0)
                for s in ds]
            kol = np.array(kol)
            m_uc = w * abs(float(np.sum(0.5 * (kol[1:] + kol[:-1])
                                        * np.diff(ds))))
            for q in kutle:
                if (q['s_m'] - uzak['s_m']) * (1 if uc else -1) >= -1e-9:
                    p = pfl.route_frame(rt, q['s_m'] * 1e3, [0, .3, .7])
                    m_uc += q['mass_kg'] * float(np.linalg.norm(
                        np.array(p['origin_mm']) / 1e3 - p0))
            m_ara = 0.0
            sira = sorted(q['s_m'] for q in des)
            for a, b in zip(sira, sira[1:]):
                m_ara = max(m_ara, w * (b - a) ** 2 / 8.0 + sum(
                    q['mass_kg'] * (q['s_m'] - a) * (b - q['s_m']) / (b - a)
                    for q in kutle if a < q['s_m'] < b))
            M = n_g * G_0 * max(m_uc, m_ara)
            g = sustained_stress(k, ln['pressure_mpa'] * 1e6, M,
                                 bend_radius_m=ln['bend_radius_mm'] / 1e3)
            izin = ln['wall']['allowable_stress_MPa']
            mod = analyze_line_modal(
                route=rt, inner_diameter_m=ln['bore_mm'] / 1e3,
                wall_thickness_m=ln['wall_mm'] / 1e3,
                material=ln['material'], fluid_density_kg_m3=rho_f,
                point_masses=kutle, supports=des, mode_count=3)
            satir[govde] = {
                'moment_n_m': M, 'governing': 'overhang' if m_uc >= m_ara
                else 'span', 'sustained_mpa': g['sustained_stress_Pa'] / 1e6,
                'allowable_mpa': izin,
                'stress_SF_on_allowable': izin * 1e6
                / g['sustained_stress_Pa'], 'point_masses': kutle,
                'supports': des, 'first_modes_hz': [
                    q['frequency_hz'] for q in mod['modes']]
                if mod['status'] == 'computed' else None}
        satir['ring'] = {'first_modes_hz': None, 'reason':
                         'the wraparound hangs on two hinges; its mode '
                         'depends on both neighbours and is not computed'}
        out[ad] = satir
    kotu = [f'{a}:{k}' for a, s in out.items() for k, q in s.items()
            if q.get('stress_SF_on_allowable', 1.0) < 1.0]
    return {'ok': not kotu, 'overloaded': kotu, 'runs': out,
            'load_basis': 'user load factor across the pipe, in the worst '
                          'direction', 'stress_basis': B313_SOURCE}


# ---------------------------------------------------------------------------
# STEP ve montaj kayıtları
# ---------------------------------------------------------------------------
def write_feed_step(result, solids, path, extra=None) -> Dict:
    """Adlı, renkli STEP AP242; geri okunup ad, adet, renk, hacim denetlenir.
    ``extra``: ``{grup: [katı, ...]}`` motor katıları (denetlenir)."""
    import os
    from build123d import Compound
    from hrma.export.assembly_solids import (_adaptive_volume,
                                             read_step_leaves)
    from hrma.export.cad_solids import write_step
    from hrma.export.shared_solids import assembly_document
    gruplar, bek = {}, {}
    for rec in result['parts']:
        gruplar.setdefault(rec['group'], []).extend(solids[rec['id']])
        for k, ad in zip(solids[rec['id']], solid_names(rec)):
            bek[ad] = (k, rec['color'])
    for ad, ks in (extra or {}).items():
        gruplar.setdefault(ad, []).extend(ks)
        for k in ks:
            bek[k.label] = (k, None)
    c = Compound(label='HRMA_liquid_feed_and_gimbal', children=[
        Compound(label=a, children=gruplar[a]) for a in sorted(gruplar)])
    write_step(c, path, schema=STEP_SCHEMA, document=assembly_document)
    okunan = read_step_leaves(path)
    sapma, renk, uyarlamali = 0.0, True, []
    for o in okunan:
        if o['name'] in bek:
            k, r = bek[o['name']]
            fark = abs(o['volume_mm3'] - k.volume) / k.volume
            if fark > VOLUME_REL_TOL:
                # Eyer kenarlı yüzde iki okuma da yaklaşık integraldir:
                # aynı bantla, uyarlamalı integralle karşılaştır.
                V = _adaptive_volume(k)
                fark = abs(_adaptive_volume(o['shape']) - V) / V
                uyarlamali.append(o['name'])
            sapma = max(sapma, fark)
            renk = renk and (r is None or o['color'] == r)
    ad_ok = sorted(o['name'] or '' for o in okunan) == sorted(bek)
    return {'ok': ad_ok and renk and sapma <= VOLUME_REL_TOL,
            'solids_written': len(bek), 'solids_read': len(okunan),
            'names_ok': ad_ok, 'colors_ok': renk,
            'max_volume_rel_error': sapma, 'schema': STEP_SCHEMA,
            'adaptive_volume_parts': uyarlamali,
            'bytes': os.path.getsize(path)}


def assembly_records(result) -> Dict:
    """Üst montaja (``assembly_full``) eklenecek kayıtlar, düşecek parçalar ve
    eşleşme yüzeyleri."""
    esles = []
    for p in result['parts']:
        for f in p['interfaces']:
            if f.get('with') and f['with'].split('-')[0] in (
                    'L12', 'L04', 'L08'):
                esles.append({'part': p['id'], **f})
    for ad, y in result['layout'].items():
        e = y['inlet']
        esles.append({'part': f'L20-{ad}', 'kind': 'feed_line_butt_weld',
                      'with': e['id'], 'point_mm': e['point_mm'],
                      'axis': e['outward'],
                      'line_bore_mm': result['lines'][y['side']]['bore_mm'],
                      'line_od_mm': result['lines'][y['side']]['od_mm'],
                      'inlet_od_mm': 2.0 * e['outer_r_mm']})
    return {'parts': result['parts'],
            'supersedes': sorted({d for p in result['parts']
                                  for d in p.get('supersedes', ())}),
            'mates': esles}
