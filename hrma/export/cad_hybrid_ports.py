"""Hibrit yakıt bloğunun gerçek katısı: çok portlu ve özel şekilli tane.

V310 HİBRİT-TANE (22 Ara 2026). ``hybrid_port_geometry.PortSet`` + boy ->
CAD v2 parça kaydı (H07 ``fuel_grain``) -> tek katı -> STEP. Kayıt bugünkü
``extrude_section`` türündedir (``motor_assembly.GEOMETRY_KINDS``): dolu
silindir eksi port ilkelleri. Daire ve sivri yıldız bugünkü ilkellerle
(``circle``, ``polygon``) yazılır ve ``cad_solids`` kurucusundan DEĞİŞMEDEN
geçer. Yay kenarlı kesit ve helis için iki yeni ilkel vardır:

* ``path``: kapalı kenar zinciri ``segments`` = ``line`` (2 nokta) ya da
  ``arc`` (3 nokta), ``[y, z]`` mm;
* ``helix_tube``: helis boyunca dik kesiti ``r_mm`` daire olan boru
  (``helix_radius_mm``, ``pitch_mm``, ``phase_deg``; faz tanenin ön yüzünde,
  +y'den +z'ye, sağ vida).

Yeni ilkelleri ortak dosyalar henüz tanımıyor; onlar bağlanana kadar katıyı
``build_grain_solid`` kurar (kanıt dizininde yama: ``yama_cad_v2.patch``).

Hacim: beklenen değer ilkellerden KAPALI BİÇİMDE toplanır
(``grain_volume_mm3``); kurulan katı onunla uyuşmuyorsa adlı ret döner.
OCC modül düzeyinde ithal edilmez (H3-B14 bellek kuralı).
"""

import math

from hrma.analysis import hybrid_port_geometry as hpg
from hrma.export.cad_solids import (CadSolidsError, KIND_BUILDERS,
                                    TOOL_OVERSHOOT_MM,
                                    VOLUME_SELF_CHECK_REL_TOL, _hex_rgb,
                                    _tek_kati, solid_volume_mm3)

M_TO_MM = 1e3
#: Helisel borunun OCC yüzeyi yaklaşımdır (helis NURBS değildir); hacim payı
#: kabul ölçütü C1'dir (ölçülen sapma kanıt dizininde).
HELIX_VOLUME_REL_TOL = 1e-6
#: Ortak kurucunun tanıdığı ilkeller ve bu modülün eklediği.
STANDARD_PRIMITIVES = ('circle', 'polygon')
HYBRID_PRIMITIVES = ('path', 'helix_tube')
#: Kenar zincirinde uçların buluşma payı [mm].
PATH_CLOSURE_TOL_MM = 1e-6
#: Parça kimliği (``PART_CATALOG['hybrid']``).
GRAIN_PART_ID = 'H07'


# ---------------------------------------------------------------------------
# PortSet -> geometri kaydı
# ---------------------------------------------------------------------------
def _yz(z):
    return [float(z.real) * M_TO_MM, float(z.imag) * M_TO_MM]


def _port_primitives(port, w):
    if port.kind == 'helical':
        return [{'type': 'helix_tube', 'r_mm': (port.rho + w) * M_TO_MM,
                 'helix_radius_mm': port.helix_radius_m * M_TO_MM,
                 'pitch_mm': port.pitch_m * M_TO_MM,
                 'phase_deg': 360.0 * j / port.count}
                for j in range(port.count)]
    if not port.core.pieces:
        return [{'type': 'circle', 'center_mm': _yz(c.vertices[0]),
                 'r_mm': (port.rho + w) * M_TO_MM} for c in port.cores]
    outline = port.outline(w)
    ref = port.core.vertices[0]
    out = []
    for c in port.cores:
        q = c.vertices[0] / ref
        seg = [p.rotated(q) for p in outline]
        if all(isinstance(p, hpg.Line) for p in seg):
            out.append({'type': 'polygon',
                        'points_mm': [_yz(p.p0) for p in seg]})
        else:
            out.append({'type': 'path', 'segments': [
                {'type': 'line', 'points': [_yz(p.p0), _yz(p.p1)]}
                if isinstance(p, hpg.Line) else
                {'type': 'arc', 'points': [
                    _yz(p.p0), _yz(complex(p.point(0.5))), _yz(p.p1)]}
                for p in seg]})
    return out


def _fuel_inner_radius_m(port_set, webs):
    """Yakıtın eksene en yakın noktası (merkezde yakıt varsa 0)."""
    for p in port_set.ports:
        w = webs[p.name]
        if p.kind == 'helical':
            if p.count == 1 and p.rho + w > p.helix_radius_m:
                return float(min(abs(z) for z in p.section_points(w, 2880)))
        elif not p.core.pieces:
            if abs(p.core.vertices[0]) == 0.0:
                return p.rho + w
        elif p.count == 1 and p.core.distance(0j)[0] <= p.rho + w:
            return min(abs(q) for s in p.outline(w)
                       for q in (s.p0, s.p1, complex(s.point(0.5))))
    return 0.0


def port_set_from_layout(layout, grain_diameter_mm):
    """``grain_design.port_layout`` bloğu → :class:`PortSet` (yanmamış kesit).

    Ölçüler çözücünün yayımladığı ``dimensions``tır; kesit burada yeniden
    boyutlandırılmaz. Bozuk blok adlı ret verir."""
    shape = layout.get('shape') if isinstance(layout, dict) else None
    dims = layout.get('dimensions') if isinstance(layout, dict) else None
    if shape not in hpg.SHAPES or not isinstance(dims, dict):
        raise CadSolidsError('port_layout_invalid', 'the published fuel port '
                             'layout has no shape or no dimensions')
    kw = {(k[:-3] + '_m' if k.endswith('_mm') else k):
          (v / M_TO_MM if k.endswith('_mm') and isinstance(v, (int, float))
           else v) for k, v in dims.items() if k != 'inner_arc'}
    try:
        return hpg.SHAPES[shape](
            grain_diameter_m=float(grain_diameter_mm) / M_TO_MM, **kw)
    except (hpg.PortGeometryError, TypeError, ValueError) as exc:
        raise CadSolidsError('port_layout_invalid', 'the published fuel port '
                             f'layout cannot be drawn: {exc}') from None


def layout_section(layout, grain_diameter_mm, length_mm):
    """Tam montaj planının tane kesiti: ``{'ports', 'r_min'}`` (mm).

    Her portun ilkelleri CAD parça kaydıyla aynı üreticiden
    (:func:`grain_geometry`) gelir; plan, STEP ve sahne aynı taneyi çizer."""
    g = grain_geometry(port_set_from_layout(layout, grain_diameter_mm),
                       float(length_mm) / M_TO_MM)
    return {'ports': [{'span': (0.0, float(length_mm)),
                       'primitives': g['ports'][0]['primitives']}],
            'r_min': g['profile_rz_mm'][0][1]}


def grain_geometry(port_set, length_m, x0_mm=0.0, webs=0.0):
    """``extrude_section`` kaydı. ``webs``: gerileme (0 = yanmamış tane);
    birleşmiş kesit çizilmez (``Port`` web sınırında adlı ret verir)."""
    if not (isinstance(length_m, (int, float)) and math.isfinite(length_m)
            and length_m > 0.0):
        raise CadSolidsError('grain_length_invalid',
                             'length_m must be a finite number > 0')
    if not isinstance(webs, dict):
        webs = {p.name: float(webs) for p in port_set.ports}
    x0, x1 = float(x0_mm), float(x0_mm) + length_m * M_TO_MM
    R = port_set.outer_radius_m * M_TO_MM
    r_ic = _fuel_inner_radius_m(port_set, webs) * M_TO_MM
    return {
        'kind': 'extrude_section', 'profile_axes': ['x', 'r'],
        'section_axes': ['y', 'z'],
        'profile_rz_mm': [[x0, r_ic], [x1, r_ic], [x1, R], [x0, R]],
        'edge_tags': [['HOT_GAS'], ['HOT_GAS'], ['MATING_H01'],
                      ['HOT_GAS']],
        'x0_mm': x0, 'x1_mm': x1, 'outer_radius_mm': R,
        'ports': [{'x0_mm': x0, 'x1_mm': x1, 'face_tags': ['HOT_GAS'],
                   'primitives': [q for p in port_set.ports for q in
                                  _port_primitives(p, webs[p.name])]}]}


# ---------------------------------------------------------------------------
# Yeni ilkeller: denetim ve kapalı biçim alan
# ---------------------------------------------------------------------------
def _finite(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) \
        and math.isfinite(v)


def _pieces(q):
    """``path`` ilkeli -> ``Line`` / ``Arc`` (mm)."""
    out = []
    for s in q['segments']:
        z = [complex(*p) for p in s['points']]
        if s['type'] == 'line':
            out.append(hpg.Line(z[0], z[1]))
            continue
        a, b, c = z
        u, v = b - a, c - a
        d = 2.0 * (u.conjugate() * v).imag
        if d == 0.0:
            raise CadSolidsError('port_path_invalid',
                                 'the three points of an arc are collinear')
        m = a + 1j * (v * abs(u) ** 2 - u * abs(v) ** 2) / (-d)
        t0 = math.atan2((a - m).imag, (a - m).real)
        t1 = math.atan2((c - m).imag, (c - m).real)
        sweep = (t1 - t0) % hpg.TWO_PI
        out.append(hpg.Arc(m, abs(a - m), t0,
                           sweep if d > 0 else sweep - hpg.TWO_PI))
    return out


def primitive_problem(q, outer_radius_mm):
    """Yeni ilkelin sorunu (metin) ya da ``None``."""
    tur = q.get('type')
    if tur == 'helix_tube':
        if not all(_finite(q.get(k)) and q[k] > 0.0 for k in
                   ('r_mm', 'helix_radius_mm', 'pitch_mm')) or \
                not _finite(q.get('phase_deg')):
            return ('helix_tube needs r_mm, helix_radius_mm, pitch_mm > 0 '
                    'and phase_deg')
        if q['helix_radius_mm'] + q['r_mm'] >= outer_radius_mm:
            return 'the helical port leaves the grain'
        return None
    if tur != 'path':
        return f'primitive type must be one of {list(HYBRID_PRIMITIVES)}'
    seg = q.get('segments')
    if not isinstance(seg, list) or len(seg) < 2:
        return 'path needs at least two segments'
    for s in seg:
        n = {'line': 2, 'arc': 3}.get(s.get('type')
                                      if isinstance(s, dict) else None)
        nok = s.get('points') if n else None
        if not isinstance(nok, list) or len(nok) != n or not all(
                isinstance(p, list) and len(p) == 2 and all(map(_finite, p))
                for p in nok):
            return 'a path segment is a line (2 points) or an arc (3 points)'
    for s, t in zip(seg, seg[1:] + seg[:1]):
        if math.dist(s['points'][-1], t['points'][0]) > PATH_CLOSURE_TOL_MM:
            return 'the path segments do not form a closed chain'
    try:
        core = hpg.Core(_pieces(q))
    except CadSolidsError as exc:
        return str(exc)
    if core.max_radius >= outer_radius_mm:
        return 'the port path leaves the grain'
    if core.area <= 0.0:
        return 'the port path must run counterclockwise (+y towards +z)'
    return None


def primitive_area_mm2(q):
    """İlkelin eksene dik kesit alanı (kapalı biçim)."""
    if q['type'] == 'circle':
        return math.pi * q['r_mm'] ** 2
    if q['type'] == 'polygon':
        z = [complex(*p) for p in q['points_mm']]
        return abs(sum((a.conjugate() * b).imag
                       for a, b in zip(z, z[1:] + z[:1]))) / 2.0
    if q['type'] == 'path':
        return sum(p.green for p in _pieces(q))
    return math.pi * q['r_mm'] ** 2 * math.hypot(
        1.0, hpg.TWO_PI * q['helix_radius_mm'] / q['pitch_mm'])


#: Montaj modelinde helis bir turda bu kadar dilime bölünür; kesitlerdeki
#: yaylar tur başına bu kadar kirişle yazılır (alan payı ~1,3e-5; katıya
#: girmez).
HELIX_SLABS_PER_TURN = 36
SECTION_POINTS_PER_TURN = 720


def section_slabs_mm(q, x0, x1):
    """Montaj modelinin ``(y, z)`` dilimleri: ``[(xa, xb, noktalar)]``
    (OCC'siz). ``path`` tek dilimdir; helis x boyunca döndüğü için kısa
    dilimlerle, her dilimde orta düzlemin gerçek kesitiyle yazılır."""
    if q['type'] == 'path':
        z = hpg._discretize(_pieces(q),
                            hpg.TWO_PI / SECTION_POINTS_PER_TURN)
        return [(x0, x1, [(p.real, p.imag) for p in z])]
    port = hpg.HelicalPort('helix', q['r_mm'], q['helix_radius_mm'],
                           q['pitch_mm'], 1)
    n = max(1, math.ceil((x1 - x0) / q['pitch_mm'] * HELIX_SLABS_PER_TURN))
    faz = math.radians(q['phase_deg'])
    don = complex(math.cos(faz), math.sin(faz))
    out = []
    for k in range(n):
        a, b = (x0 + (x1 - x0) * j / n for j in (k, k + 1))
        z = port.section_points(0.0, SECTION_POINTS_PER_TURN,
                                0.5 * (a + b) - x0) * don
        out.append((a, b, [(float(p.real), float(p.imag)) for p in z]))
    return out


def grain_volume_mm3(geo):
    """Yakıt hacmi: silindir eksi AYRIK portlar (ayrıklığı ``PortSet``
    güvenceler: her aralık > 0)."""
    R = geo['outer_radius_mm']
    v = math.pi * R * R * (geo['x1_mm'] - geo['x0_mm'])
    for port in geo['ports']:
        v -= (port['x1_mm'] - port['x0_mm']) * sum(
            primitive_area_mm2(q) for q in port['primitives'])
    return v


# ---------------------------------------------------------------------------
# Parça kaydı
# ---------------------------------------------------------------------------
def fuel_grain_part(port_set, length_m, fuel_key, x0_mm=0.0, webs=0.0,
                    field_prefix='grain_geometry'):
    """CAD v2 H07 kaydı (``motor_assembly`` parça alanlarıyla)."""
    from hrma.export import motor_assembly as ma
    geo = grain_geometry(port_set, length_m, x0_mm, webs)
    _i, ad, grup, rol, sinif = next(
        k for k in ma.PART_CATALOG['hybrid'] if k[0] == GRAIN_PART_ID)
    olculer = {'grain_length_mm': ('length_mm', length_m * M_TO_MM),
               'outer_diameter_mm': ('outer_diameter_mm',
                                     port_set.outer_diameter_m * M_TO_MM)}
    for k, v in port_set.parameters.items():
        if k.endswith('_m') and v:
            olculer[f'{k[:-2]}_mm'] = (f'dimensions.{k[:-2]}_mm',
                                       v * M_TO_MM)
    dims = {}
    for k, (alan, v) in olculer.items():
        yol = f'{field_prefix}.{alan}'
        dims[k] = ma._dim(v, 'solver', field=yol, raw=v, unit='mm')
    for k in ('count', 'points', 'starts'):
        if k in port_set.parameters:
            dims[f'port_{k}'] = ma._dim(
                port_set.parameters[k], 'solver',
                field=f'{field_prefix}.dimensions.{k}')
    part = {
        'id': GRAIN_PART_ID, 'name': ad, 'group': grup, 'role': rol,
        'class': sinif,
        'load_bearing': sinif not in ma.NON_LOAD_BEARING_CLASSES,
        'material': {'key': fuel_key, 'field': 'fuel_type'},
        'color': ma.ROLE_COLORS[rol], 'drawn': True, 'geometry': geo,
        'dims': dims,
        'declared': [f'port shape: {port_set.shape}',
                     'web strength and retention of unsupported fuel are '
                     f'{hpg.WEB_STRENGTH_STATUS}'],
        'bbox_mm': ma._kutu(geo['profile_rz_mm']),
        'face_tags': {'HOT_GAS': [0, 1, 3], 'MATING_H01': [2]},
        'volume_mm3': grain_volume_mm3(geo), 'volume_basis': 'exact'}
    return part


# ---------------------------------------------------------------------------
# Katı
# ---------------------------------------------------------------------------
def _path_tool(q, a, b):
    from build123d import Edge, Face, Vector, Wire, extrude
    kenar = []
    for s in q['segments']:
        n = [(a, float(y), float(z)) for y, z in s['points']]
        kenar.append(Edge.make_line(*n) if s['type'] == 'line'
                     else Edge.make_three_point_arc(*n))
    tel = Wire.combine(kenar)
    if len(tel) != 1 or not tel[0].is_closed:
        raise CadSolidsError('port_path_invalid',
                             'the port edges do not form one closed wire')
    return extrude(Face(tel[0]), amount=b - a, dir=Vector(1.0, 0.0, 0.0))


def _helix_tool(q, x0, x1):
    """Helis boyunca süpürülen daire; iki uçta taneyi tam geçer."""
    from build123d import Edge, Face, Location, Plane, Solid, Wire
    r, R, P = (float(q[k]) for k in ('r_mm', 'helix_radius_mm', 'pitch_mm'))
    k = P / hpg.TWO_PI
    # Uç diski eğiktir; eksenel uzanımı r·sin(yükseliş).
    pay = r * R / math.hypot(R, k) + TOOL_OVERSHOOT_MM
    duzlem = Plane(origin=(x0 - pay, 0.0, 0.0), x_dir=(0.0, 1.0, 0.0),
                   z_dir=(1.0, 0.0, 0.0))
    yol = Edge.make_helix(P, x1 - x0 + 2.0 * pay, R)
    kesit = Face(Wire.make_circle(r, Plane(yol @ 0, z_dir=yol % 0)))
    boru = Solid.sweep(section=kesit, path=yol, is_frenet=True)
    aci = float(q['phase_deg']) - math.degrees(pay / k)
    return boru.moved(duzlem.location * Location((0, 0, 0), (0, 0, aci)))


def build_grain_solid(part):
    """Parça kaydı -> tek geçerli katı (hacmi kapalı biçimle sınanmış).

    Yalnız ``circle`` / ``polygon`` taşıyan kayıt ortak ``cad_solids``
    kurucusuna aynen gider."""
    ad, geo = part['name'], part['geometry']
    ilkeller = [q for p in geo['ports'] for q in p['primitives']]
    yeni = [q for q in ilkeller if q.get('type') not in STANDARD_PRIMITIVES]
    for q in yeni:
        sorun = primitive_problem(q, geo['outer_radius_mm'])
        if sorun:
            raise CadSolidsError('part_geometry_invalid',
                                 f'part {ad!r}: {sorun}', part=ad)
    if not yeni:
        kati = KIND_BUILDERS[geo['kind']](part)
    else:
        from build123d import Plane, Solid
        x0, x1 = float(geo['x0_mm']), float(geo['x1_mm'])
        eksen = (1.0, 0.0, 0.0)
        a, b = x0 - TOOL_OVERSHOOT_MM, x1 + TOOL_OVERSHOOT_MM
        takim = []
        for q in ilkeller:
            if q['type'] == 'circle':
                y, z = q['center_mm']
                takim.append(Solid.make_cylinder(q['r_mm'], b - a, Plane(
                    origin=(a, y, z), z_dir=eksen)))
            elif q['type'] == 'polygon':
                nok = q['points_mm']
                takim.append(_path_tool({'segments': [
                    {'type': 'line', 'points': [p, r]}
                    for p, r in zip(nok, nok[1:] + nok[:1])]}, a, b))
            elif q['type'] == 'path':
                takim.append(_path_tool(q, a, b))
            else:
                takim.append(_helix_tool(q, x0, x1))
        govde = Solid.make_cylinder(float(geo['outer_radius_mm']), x1 - x0,
                                    Plane(origin=(x0, 0.0, 0.0),
                                          z_dir=eksen))
        kati = _tek_kati(govde.cut(*takim), ad)
    beklenen = grain_volume_mm3(geo)
    helis = any(q['type'] == 'helix_tube' for q in ilkeller)
    v = solid_volume_mm3(kati) if helis else kati.volume
    pay = HELIX_VOLUME_REL_TOL if helis else VOLUME_SELF_CHECK_REL_TOL
    if not (beklenen > 0.0 and abs(v - beklenen) <= pay * beklenen):
        raise CadSolidsError(
            'part_volume_mismatch', f'part {ad!r}: the built solid is '
            f'{v:.6f} mm3 but the port section describes {beklenen:.6f} mm3',
            part=ad)
    from build123d import Color
    kati.label = ad
    kati.color = Color(*_hex_rgb(part['color']))
    return kati


def grain_plan(part, motor_name=None):
    """Tek parçalık ``hrma.cad_assembly.v2`` planı (yalnız taneyi yazmak
    için; motor planının yerine geçmez)."""
    from hrma.export import motor_assembly as ma
    return {'schema': ma.SCHEMA_ID, 'schema_version': ma.SCHEMA_VERSION,
            'status': 'ok', 'motor_type': 'hybrid', 'parts': [part],
            'inputs': {'motor_name': motor_name},
            'plan_signature': ma.plan_signature([part],
                                                ma.rules_version())}


def write_grain_step(part, path, motor_name=None, schema='AP242',
                     solid=None):
    """Taneyi CAD v2 STEP yazıcısıyla (ad + renk) yazar."""
    from hrma.export.cad_solids import build_compound, write_step
    plan = grain_plan(part, motor_name)
    kati = build_grain_solid(part) if solid is None else solid
    return write_step(build_compound(plan, {part['name']: kati}), path,
                      schema=schema)
