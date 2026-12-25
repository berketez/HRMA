"""Montajda eksik kalan küçük parçalar: kubbe flanşının kaynak kordonu ve
katı yakıt dilimleri arasındaki aralayıcılar.

3.1.0 (G5, 24 Ara 2026). İkisi de başka bir kaydın ölçüsünden türetilir;
burada yeni bir dayanım hesabı yoktur.

* **Kordon** (``L12-dome-weld``, ``H04-flange-weld``). Kubbe flanşı kubbenin
  dış yüzüne köşe kaynağıyla bağlanır; ayak ölçüsü birleşim hesabındadır
  (``dims.weld_leg_mm``) ama kordon çizilmiyordu. Kordon, flanş deliğinin
  silindiri ile kubbe yüzü arasındaki köşeye oturur: iki bacağı da ``h``.
  İki yüz arasındaki açı 90°'den küçük olduğu için boğaz ``h·cos(açı/2)``
  hesaptaki ``0,707·h``den küçük değildir.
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
    """Kubbe flanşının kordonu: ``[kayıt]``; ölçüsü ya da yeri yoksa, ya da
    yerinde başka parça duruyorsa ``[]``."""
    var = {p['id']: p for p in parts}
    if dome_id not in var or flange_id not in var or \
            flange_id + '-weld' in var:
        return []
    k = _dome_bead(var[dome_id], var[flange_id])
    if k is None:
        return []
    from shapely.geometry import Polygon
    kesit = Polygon(k['geometry']['profile_rz_mm'])
    for p in parts:
        prof = (p.get('geometry') or {}).get('profile_rz_mm')
        if p['id'] in (dome_id, flange_id) or not prof or len(prof) < 3 or \
                p['geometry'].get('kind') not in ('revolve', 'revolve_curve'):
            continue
        q = Polygon(prof)
        if q.is_valid and q.intersection(kesit).area > 1e-3:
            return []
    return [k]


def _dome_bead(dome, flange):
    from hrma.analysis import part_retention as pr
    ayak = ((flange.get('dims') or {}).get('weld_leg_mm') or {})
    h = ayak.get('value')
    prof = (flange.get('geometry') or {}).get('profile_rz_mm')
    if not h or not prof:
        return None
    r_b = min(r for _x, r in prof)
    xs = [x for x, r in prof if abs(r - r_b) <= 1e-9]
    x_on, x_k = min(xs), max(xs)        # flanşın ön yüzü, köşe
    if x_k - x_on < h:
        return None                     # delikte kordona yer yok
    # Kubbenin dış yüzü köşeden öne doğru (azalan x).
    kontur = sorted(pr._outer_chain(pr.profile_points(dome['geometry'])),
                    reverse=True)
    yol, kalan, son = [(x_k, r_b)], float(h), (x_k, r_b)
    for q in kontur:
        if q[0] >= x_k - 1e-9:
            continue
        d = math.dist(son, q)
        if d >= kalan:
            t = kalan / d
            yol.append((son[0] + t * (q[0] - son[0]),
                        son[1] + t * (q[1] - son[1])))
            break
        yol.append(q)
        kalan, son = kalan - d, q
    else:
        return None
    a = math.degrees(math.atan2(r_b - yol[-1][1], x_k - yol[-1][0]))
    if not 0.0 < a <= MAX_WELD_ANGLE_DEG:
        return None
    kesit = [[x_k - h, r_b]] + [list(q) for q in reversed(yol)]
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
        joint=flange.get('joint'))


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
