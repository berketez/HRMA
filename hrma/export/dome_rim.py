"""Kubbe ağzının conta için yerel kalınlaştırılması (L02, sıvı).

3.1.0 (G5, 24 Ara 2026). Kubbe contasının oluğu kubbenin ağız yüzüne açılır.
Kubbe eti basınca göre boyutlanır; ağız yüzü oluk + iki dudaktan darsa oluğun
dışında ince bir dudak kalıyordu (sıvı örnek: 0,82 mm, gereken 2,59 mm; uzay
motorunda oluk yüzden taşıyordu). Kubbenin bütününü kalınlaştırmak yerine
yalnız ağza silindirik bir bilezik konur:

* dış yarıçap: conta modülünün istediği en küçük değer (oluk + dudak),
* silindirik boy: oluk derinliği + oluğun dibinde bir dudak kadar metal,
* geriye: farklı kalınlıkların geçişi, farkın üç katı boyda koni
  (``closeout_wall.EXTENSION_TAPER_RATIO``); kubbe o kadar uzamadan eğimi
  koniyle eşitleniyorsa koni kubbeye TEĞET iner.

İç yüz ve kubbenin geri kalanı değişmez; basınç hesabı etkilenmez (et yalnız
artar). OCC gerekmez.
"""

import copy

from hrma.analysis.closeout_wall import EXTENSION_TAPER_RATIO

__all__ = ['thicken_dome_rim']

FUNCTION = 'hrma.export.dome_rim.thicken_dome_rim'


def _radius_at(curve, x):
    for (xa, ra), (xb, rb) in zip(curve, curve[1:]):
        if xa <= x <= xb:
            return ra + (rb - ra) * (x - xa) / (xb - xa) if xb > xa else rb
    return None


def thicken_dome_rim(dome, outer_radius_mm, groove_depth_mm, land_mm):
    """Ağız bileziği eklenmiş kubbe kaydı; ağız zaten yeterince genişse
    kaydın kendisi."""
    from hrma.export.assembly_full import _trim_chain
    from hrma.export.assembly_model import _spline_points
    from hrma.export.motor_assembly import part_volume_mm3, section_polygon
    need = float(outer_radius_mm)
    r_o = float(dome['bbox_mm']['r_mm'][1])
    if need <= r_o + 1e-9:
        return dome
    geo = dome['geometry']
    segs = [copy.deepcopy(s) for s in geo['segments']]
    # Dış kontur: ağız halkasından (x = 0'daki doğru) hemen önceki kenarlar.
    n = next(i for i, s in enumerate(segs) if s['type'] == 'line' and
             all(abs(p[0]) <= 1e-9 for p in s['points']))
    first = next(i for i in range(n) if segs[i]['type'] == 'bspline_interp'
                 and segs[i]['points'][-1][0] > segs[i]['points'][0][0])
    outer = segs[first:n]
    curve = []
    for s in outer:
        p = [tuple(q) for q in s['points']]
        curve += _spline_points(dict(s, points=p)) \
            if s['type'] == 'bspline_interp' else p
    boy = float(groove_depth_mm) + float(land_mm)

    # Et farkı bileziğin bittiği kesitte ölçülür; koni kubbenin üstüne bu
    # farkın üç katı ötede iner.
    fark = need - (_radius_at(curve, -boy) or need)
    if fark <= 0.0:
        return dome
    # Bilezik kenarından kubbeye çekilen teğetin değme noktası; koni bundan
    # öteye uzarsa kubbenin içinden geçerdi. Teğette köşe hiç kalmaz.
    aday = [(need - r) / (-boy - x) for x, r in curve if x < -boy - 1e-6]
    if not aday:
        return dome             # kubbe bilezikten kısa: ağız değişmez
    x_t = curve[aday.index(min(aday))][0]
    x_c = max(-boy - EXTENSION_TAPER_RATIO * fark, x_t)
    r_c = _radius_at(curve, x_c)
    kalan = _trim_chain(outer, curve[0][0], x_c)
    kalan[-1]['points'][-1] = [x_c, r_c]
    if kalan[-1]['type'] == 'bspline_interp':
        # Kesilen eğrinin uç teğeti özgün eğriden: biçim uçta oynamasın.
        k = max(i for i in range(len(curve) - 1) if curve[i][0] <= x_c)
        (xa, ra), (xb, rb) = curve[k], curve[k + 1]
        kalan[-1]['end_tangent'] = [xb - xa, rb - ra]
    ic = segs[n]['points'][-1]          # ağızda iç yüz
    yeni = segs[:first] + kalan + [
        {'type': 'line', 'points': [[x_c, r_c], [-boy, need]]},
        {'type': 'line', 'points': [[-boy, need], [0.0, need]]},
        {'type': 'line', 'points': [[0.0, need], list(ic)]}]
    # Kenar etiketleri ve kesit düz kayıtla aynı kurala bağlıdır.
    et = list(geo.get('edge_tags') or [[] for _ in segs])
    son = et[n]
    et = et[:first] + [et[first]] * len(kalan) + [[], [], son] + et[n + 1:]
    yeni += segs[n + 1:]
    out = copy.deepcopy(dome)
    out['geometry'].update(
        segments=yeni, edge_tags=et,
        profile_rz_mm=[list(p) for p in section_polygon(yeni)[0]])
    out['volume_mm3'] = part_volume_mm3(out)
    out['bbox_mm']['r_mm'][1] = need
    kaynak = {'kind': 'calculation', 'function': FUNCTION,
              'basis': 'seal groove + one land outside it (part_seals); '
                       'taper of three times the offset back to the dome '
                       'wall (ASME VIII-1 UW-9(c), source not verified)'}
    out['dims'].update(
        rim_outer_diameter_mm={'value': 2.0 * need, 'source': dict(kaynak)},
        rim_length_mm={'value': boy, 'source': dict(
            kaynak, basis='groove depth + one land of metal behind it')})
    out['declared'] = list(out.get('declared') or ()) + [
        'the rim is locally thicker so that the seal groove keeps its outer '
        'land; the pressure wall behind it is unchanged']
    return out
