"""Montajda eksik kalan küçük parçalar: kubbe flanşının kaynak kordonu ve
katı yakıt dilimleri arasındaki aralayıcılar.

3.1.0 (G5, 24 Ara 2026). İkisi de başka bir kaydın ölçüsünden türetilir;
burada yeni bir dayanım hesabı yoktur.

* **Kordon** (``L12-dome-weld``, ``H04-flange-weld``). Kubbe flanşı kubbenin
  dış yüzüne köşe kaynağıyla bağlanır; ayak ölçüsü birleşim hesabındadır
  (``dims.weld_leg_mm``) ama kordon çizilmiyordu. Kordon, flanş deliğinin
  yüzü ile kubbe yüzü arasındaki köşeye oturur: iki bacağı da ``h``. İki yüz
  arasındaki açı 60°-90° olduğu için dikiş köke iner ve boğaz ``h·cos(açı/2)``
  hesaptaki ``0,707·h``den küçük değildir. Kurulamayan kordonun nedeni
  döner (``dome_flange_weld_or_reason``), sessiz geçilmez.
* **Aralayıcı** (``S06-spacer-i``). Dilimler arasında çözücünün bıraktığı
  boşluğu tutan halka; dış çapı yakıtın dış çapı, kalınlığı boşluğun
  kendisi, radyal eni boşluk kadar (kare kesit). En için yayımlanmış kural
  bulunamadı: yerleşim varsayımıdır. Malzemesi astarınkidir.

OCC gerekmez.
"""

import copy
import math

__all__ = ['dome_flange_weld', 'grain_spacers']

FUNCTION = 'hrma.export.assembly_details'
#: Bu açıdan dik kavuşan iki yüzde boğaz 0,707·h'nin altına iner [derece].
MAX_WELD_ANGLE_DEG = 90.0
#: Bu açıdan dar ağızda dikiş köke inmeyebilir [derece]: AWS D1.1 60 derecenin
#: altında boğazdan pay düşer (Z-kaybı; tablo değerleri doğrulanamadı). Pay
#: uydurmak yerine flanş deliğine bu açıyı veren kaynak ağzı açılır
#: (``dome_flange_fit.cut_weld_groove``).
MIN_WELD_ANGLE_DEG = 60.0
#: Komşu dilimlerin boşluğu bundan küçükse aralayıcı çizilmez [mm].
MIN_SPACER_MM = 0.5
SPACER_WIDTH_RULE = ('assumed: the ring is as wide as the gap it holds (square '
                     'section); no published rule was found')


def _record(pid, name, like, geometry, dims, section, declared, **extra):
    from shapely.geometry import Polygon
    p = Polygon(section)
    out = {
        'id': pid, 'catalog_id': like.get('catalog_id'), 'name': name,
        **{k: like[k] for k in ('group', 'role', 'color') if k in like},
        'class': 'structural', 'load_bearing': False, 'drawn': True,
        'material': copy.deepcopy(like.get('material')),
        'geometry': geometry, 'dims': dims, 'face_tags': {},
        'bbox_mm': {'x_mm': [p.bounds[0], p.bounds[2]],
                    'r_mm': [p.bounds[1], p.bounds[3]]},
        'volume_mm3': 2.0 * math.pi * p.centroid.y * p.area,
        'volume_basis': 'exact', 'declared': declared}
    out.update(extra)
    return out


def dome_flange_weld(parts, dome_id, flange_id):
    """Kubbe flanşının kordonu: ``[kayıt]``; kurulamıyorsa ``[]`` (nedeni
    ``dome_flange_weld_or_reason``)."""
    return dome_flange_weld_or_reason(parts, dome_id, flange_id)[0]


def dome_flange_weld_or_reason(parts, dome_id, flange_id):
    """``([kayıt], None)`` ya da ``([], neden)``. Kubbe ya da flanş yoksa,
    kordon zaten listedeyse ``([], None)``."""
    var = {p['id']: p for p in parts}
    if dome_id not in var or flange_id not in var or \
            flange_id + '-weld' in var:
        return [], None
    k, neden = _dome_bead(var[dome_id], var[flange_id])
    if k is None:
        return [], neden
    from shapely.geometry import Polygon
    kesit = Polygon(k['geometry']['profile_rz_mm'])
    for p in parts:
        prof = (p.get('geometry') or {}).get('profile_rz_mm')
        if p['id'] in (dome_id, flange_id) or not prof or len(prof) < 3 or \
                p['geometry'].get('kind') not in ('revolve', 'revolve_curve'):
            continue
        q = Polygon(prof)
        if q.is_valid and q.intersection(kesit).area > 1e-3:
            return [], (f"part {p['id']} stands where the weld between the "
                        'dome and its flange has to be')
    return [k], None


def walk(points, length):
    """Zincirin ilk ``length`` mm'si: ``[(x, r)]``; zincir kısaysa ``None``."""
    out, kalan = [tuple(points[0])], float(length)
    for q in points[1:]:
        d = math.dist(out[-1], q)
        if d >= kalan - 1e-9:
            t = min(1.0, kalan / d)
            out.append(tuple(a + t * (b - a) for a, b in zip(out[-1], q)))
            return out
        out.append(tuple(q))
        kalan -= d
    return None


def weld_corner(dome, flange):
    """Kordonun köşesi ve iki yüzü: ``(flanş yüzü, kubbe yüzü)``; ikisi de
    köşeden (kubbenin flanş deliğinden çıktığı yer) öne doğru zincirdir."""
    from hrma.analysis import part_retention as pr
    prof = (flange.get('geometry') or {}).get('profile_rz_mm')
    if not prof:
        return None, None
    r_b = min(r for _x, r in prof)
    x_k = max(x for x, r in prof if abs(r - r_b) <= 1e-9)
    x_on = min(x for x, _r in prof)
    # Delik: köşeden flanşın ön yüzüne inen iç kenar (varsa kaynak ağzı).
    delik = sorted((tuple(q) for q in prof[:-2]
                    if x_on - 1e-9 <= q[0] <= x_k + 1e-9), reverse=True)
    kontur = sorted(pr._outer_chain(pr.profile_points(dome['geometry'])),
                    reverse=True)
    return delik, [(x_k, r_b)] + [q for q in kontur if q[0] < x_k - 1e-9]


def opening_angle_deg(flange_leg, dome_leg):
    """İki kaynak yüzünün arasındaki açı (kirişlerle) [derece]."""
    k = flange_leg[0]
    a, b = ((q[-1][0] - k[0], q[-1][1] - k[1]) for q in (flange_leg,
                                                         dome_leg))
    c = (a[0] * b[0] + a[1] * b[1]) / math.hypot(*a) / math.hypot(*b)
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def _dome_bead(dome, flange):
    """``(kayıt, None)`` ya da ``(None, neden)``."""
    ayak = ((flange.get('dims') or {}).get('weld_leg_mm') or {})
    h = ayak.get('value')
    delik, kubbe = weld_corner(dome, flange)
    if not h or not delik:
        return None, ('the weld between the dome and its flange has no '
                      'calculated size')
    bacak = walk(delik, h)
    if bacak is None:
        yer = sum(math.dist(p, q) for p, q in zip(delik, delik[1:]))
        return None, (f'the bore of the dome flange leaves {yer:.1f} mm for '
                      f'the {h:.1f} mm weld leg')
    yol = walk(kubbe, h)
    if yol is None:
        return None, 'the dome wall is shorter than the weld leg'
    a = opening_angle_deg(bacak, yol)
    if not 0.0 < a <= MAX_WELD_ANGLE_DEG:
        return None, (f'the dome and its flange meet at {a:.0f} deg; above '
                      f'{MAX_WELD_ANGLE_DEG:.0f} deg the throat is thinner '
                      'than calculated')
    if a < MIN_WELD_ANGLE_DEG - 0.05:
        return None, (f'the dome and its flange meet at {a:.0f} deg; below '
                      f'{MIN_WELD_ANGLE_DEG:.0f} deg the weld may not reach '
                      'the root')
    kesit = [list(q) for q in reversed(bacak[1:])] + [
        list(q) for q in [bacak[0]]] + [list(q) for q in yol[1:]]
    return _record(
        flange['id'] + '-weld', flange['name'] + '_weld', flange, {
            'kind': 'weld_bead', 'between': [dome['id'], flange['id']],
            'type': 'fillet', 'throat_mm': h * math.cos(math.radians(a / 2)),
            'profile_axes': ['x', 'r'], 'profile_rz_mm': kesit,
            'edge_tags': []},
        {'leg_mm': copy.deepcopy(ayak)}, kesit,
        [f'fillet weld between the flange bore and the dome wall, equal legs; '
         f'the faces meet at {a:.0f} deg, so the throat is not smaller than '
         '0.707 x leg'],
        joins=dome['id'], joint_method='fillet_weld', load_bearing=True,
        joint=flange.get('joint')), None


def grain_spacers(parts):
    """Katı yakıt dilimleri arasındaki aralayıcı halkalar."""
    dilim = sorted((p for p in parts if p['id'].startswith('S05-')
                    and (p.get('geometry') or {}).get('profile_rz_mm')
                    or p['id'].startswith('S05-')
                    and (p.get('geometry') or {}).get('kind')
                    == 'extrude_section'),
                   key=lambda p: p['bbox_mm']['x_mm'][0])
    astar = next((p for p in parts if p['id'] == 'S06'), None)
    if astar is None or len(dilim) < 2:
        return []
    out, n = [], len(dilim) - 1
    for i, (a, b) in enumerate(zip(dilim, dilim[1:]), 1):
        x0, x1 = a['bbox_mm']['x_mm'][1], b['bbox_mm']['x_mm'][0]
        t = x1 - x0
        R = min(a['bbox_mm']['r_mm'][1], b['bbox_mm']['r_mm'][1])
        ic = max(a['bbox_mm']['r_mm'][0], b['bbox_mm']['r_mm'][0])
        if t < MIN_SPACER_MM or R - t <= ic:
            continue
        kesit = [[x0, R - t], [x1, R - t], [x1, R], [x0, R]]
        kaynak = {'kind': 'calculation', 'function': FUNCTION
                  + '.grain_spacers'}
        rec = _record(
            f'S06-spacer-{i}', f'grain_spacer_{i}_of_{n}', astar,
            {'kind': 'revolve', 'profile_axes': ['x', 'r'],
             'profile_rz_mm': kesit,
             'edge_tags': [[], ['MATING_' + b['id']], [],
                           ['MATING_' + a['id']]]},
            {'thickness_mm': {'value': t, 'source': dict(
                kaynak, basis='the gap the solver leaves between two grain '
                'segments')},
             'outer_diameter_mm': {'value': 2.0 * R, 'source': dict(
                 kaynak, basis='outer diameter of the grain')},
             'width_mm': {'value': t, 'source': {
                 'kind': 'assumed', 'rule': 'GRAIN_SPACER_WIDTH_RULE',
                 'basis': SPACER_WIDTH_RULE}}},
            kesit, ['ring that keeps the gap between two grain segments; it '
                    'covers the outer rim of the two end faces, which the '
                    'burn model does not subtract'])
        rec['class'] = astar.get('class')
        rec['face_tags'] = {'MATING_' + b['id']: [1],
                            'MATING_' + a['id']: [3]}
        out.append(rec)
    return out


def groove_corner_radii(plan):
    """Conta oluklarının dibi yuvarlanır (yalnız CAD planı): yarıçap conta
    kaydının ``groove_radius_mm`` ölçüsüdür (NASA SP-125 Tablo 9-5; tablo
    vermeyen metal halkada köşe keskin kalır, ölçü uydurulmaz)."""
    parcalar = []
    for p in plan['parts']:
        d = (p.get('dims') or {}).get('groove_radius_mm')
        R = d.get('value') if isinstance(d, dict) else None
        if p.get('class') == 'seal' and R and p.get('cuts'):
            p = dict(p, cuts=[dict(c, corner_radius_mm=float(R))
                              if c.get('op') == 'groove' else c
                              for c in p['cuts']])
        parcalar.append(p)
    return dict(plan, parts=parcalar)
