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

import math
from typing import Dict, Optional

import numpy as np

from hrma.analysis import part_feed_lines as pfl
from hrma.analysis import part_gimbal as pg
from hrma.data.materials_db import get_material

__all__ = ['size_feed_system', 'attachment_faces', 'build_solids',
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
        led.skip('L30', 'gimbal', '80_gimbal', 'mount', 'structural',
                 'input_required', g.get('reason') or 'the gimbal is not '
                 'drawn; missing: ' + ', '.join(eksik), fields=eksik)
        led.checks['gimbal'] = {'ok': None, 'missing': eksik}
    a = led.result()
    b = pfl.size_parts(motor_data, 'liquid', dict(
        ctx, parts=parts, gimbal=g, lines=lines))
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
    """Dönme + öteleme uygulanmış bağımsız kopya."""
    from build123d import Solid
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf
    g = gp_Trsf()
    g.SetValues(*[float(v) for i in range(3) for v in (*R[i], t[i])])
    k = BRepBuilderAPI_Transform(
        getattr(kati, 'wrapped', kati), g, True)
    return Solid(k.Shape())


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
            fr = pfl.route_frame(rt, b['s_mm'], [0.0, p[1], p[2]])
            from hrma.export.assembly_solids import _cylinder
            delik.append(_cylinder(p, fr['q_dir'], b['d_mm'] / 2.0,
                                   geo['outer_diameter_mm']))
        boru = _boolean(boru, delik).solids()[0]
    return boru


def build_part(rec):
    """Bir kaydın nötr konumdaki katıları."""
    geo = rec['geometry']
    if geo['kind'] == 'sweep_pipe':
        return [pipe_solid(geo)]
    ekle = [_primitive(o) for o in geo['ops'] if o['op'] == 'add']
    kes = [_primitive(o) for o in geo['ops'] if o['op'] == 'cut']
    k = ekle[0]
    if len(ekle) > 1:
        k = _boolean(k, ekle[1:], True)
    if kes:
        k = _boolean(k, kes)
    s = k.solids()
    if len(s) != 1 or not s[0].is_valid:
        raise ValueError(f"part {rec['id']}: {len(s)} solids or an invalid "
                         'solid')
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


def check_interference(solids, others=None, tol=None, deflected=False,
                       skip=None) -> Dict:
    """Çift çift OCC ortak hacmi. ``others``: motorun katıları (kendi
    aralarında denetlenmez). Derinlik ``2V/A`` montaj toleransını aşarsa
    çakışmadır. ``skip(a, b)`` doğru dönen çift atlanır (aynı rijit gövde)."""
    from hrma.export.assembly_interference import _occ_common
    from hrma.export.assembly_model import contact_tolerance_mm
    tol = contact_tolerance_mm() if tol is None else tol
    liste = [(p, k, True) for p, ks in solids.items() for k in ks] + [
        (p, k, False) for p, ks in (others or {}).items() for k in ks]
    kutu = _boxes([k for _p, k, _y in liste])
    cift, bakilan, atlanan = [], 0, []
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
            bakilan += 1
            v, s = _occ_common(ka, kb)
            d = 2.0 * v / s if s > 0.0 else 0.0
            if d > tol:
                cift.append({'a': a, 'b': b, 'volume_mm3': v,
                             'depth_mm': d})
    return {'ok': not cift, 'pairs': cift, 'pairs_checked': bakilan,
            'not_compared': sorted(set(atlanan)), 'tolerance_mm': tol}


# ---------------------------------------------------------------------------
# Kütle
# ---------------------------------------------------------------------------
def _inertia(ks, x0):
    """Katı kümesinin hacmi, birinci ve (x0 etrafında) ikinci momentleri."""
    from OCP.BRepGProp import BRepGProp
    from OCP.gp import gp_Pnt
    from OCP.GProp import GProp_GProps
    V, c, I = 0.0, np.zeros(3), np.zeros((3, 3))
    for k in ks:
        p = GProp_GProps(gp_Pnt(x0, 0.0, 0.0))
        BRepGProp.VolumeProperties_s(getattr(k, 'wrapped', k), p)
        v, m = p.Mass(), p.MatrixOfInertia()
        q = p.CentreOfMass()
        r = np.array([q.X() - x0, q.Y(), q.Z()])
        a = np.array([[m.Value(i, j) for j in (1, 2, 3)] for i in (1, 2, 3)])
        V += v
        c += v * (r + [x0, 0, 0])
        I += a + v * (float(r @ r) * np.eye(3) - np.outer(r, r))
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
    write_step(c, path, schema=STEP_SCHEMA)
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
