"""Kubbe flanşının deliği ile oksitleyici girişleri aynı yere düşmesin.

3.1.0 (T28, 24 Ara 2026). Kubbe flanşı (``L12-dome``) kubbenin dış yüzüne
oturur; deliği kubbe cidarının iç yarıçapına kadar iner ve kaynak kordonu o
deliğin içindedir. Eksenden kaçık oksitleyici girişleri (``L04-ox``) aynı
yarıçapa kadar uzanabilir: küçük motorda giriş borusu kordonun içinden
geçiyordu (ölçüldü: LOX/metan 5 kN, giriş 38,75 mm'ye uzanıyor, kordon 34,2 ile
39,2 mm arasında; ortak derinlik 1,9 mm).

Kural: giriş kordona değiyorsa delik, girişlerin uzandığı yer + boşluk +
kordon ayağı kadar açılır. Halka kubbeye daha dışarıda kaynaklanır; dikiş
uzadığı için ayak aynı emniyetle küçülebilir. Dış çap, cıvata dairesi ve
kalınlık değişmez (halka modeli zaten kubbenin dış yarıçapından başlar, bkz.
``part_flange_joint._flange_thickness``). Kubbenin dış yarıçapına sığmayan
giriş çizilmez, nedeni mm ile yazılır.

Kaynak ağzı (Y2, 25 Ara 2026). Kubbe yüzü flanş deliğine 31-52 derecelik bir
açıyla kavuşur; dikiş o kadar dar bir ağızda köke inmeyebilir. ``cut_weld_
groove`` deliğin kaynak bacağı kadarını 60 dereceye açar. Küçük motorda flanş
kaynak bacağından incedir: köşe, bacak sığana kadar dışarı alınır (kubbeye
daha yakın ağızda, dikiş uzar). Kaynağı ön yüze taşımak denenmedi: orada iki
yüz ~150 derecede kavuşur (köşe dikişi 135 dereceye kadardır) ve montaj
gövdesi oturur.

Kullanıcıya görünen metinler İngilizce'dir.
"""

import copy
import math

__all__ = ['inlet_reach_mm', 'weld_inner_radius_mm', 'widen_dome_flange',
           'cut_weld_groove', 'INLET_WELD_GAP_MM']

#: Giriş borusunun dış yüzü ile kordonun ucu arasında bırakılan boşluk [mm].
#: Yerleşim varsayımı; montaj gövdesinin ağız boşluğuyla (``part_mount``)
#: aynı değer.
INLET_WELD_GAP_MM = 2.0
FUNCTION = 'hrma.export.dome_flange_fit.widen_dome_flange'


def inlet_reach_mm(dome):
    """Kubbedeki kaçık giriş deliklerinin eksenden en uzak noktası [mm];
    kaçık giriş yoksa ``None``."""
    ozellik = (dome or {}).get('features') or (
        (dome or {}).get('geometry') or {}).get('features') or ()
    uc = [f['ring_r_mm'] + f['d_mm'] / 2.0 for f in ozellik
          if f.get('op') == 'bore' and f.get('ring_r_mm')]
    return max(uc) if uc else None


def weld_inner_radius_mm(flange, dome):
    """Flanş deliğindeki kordonun eksene en yakın noktası [mm]: kubbe
    yüzündeki bacağın ucu. Bacak ölçüsü yoksa deliğin yarıçapı."""
    from hrma.export.assembly_details import walk, weld_corner
    h = ((flange.get('dims') or {}).get('weld_leg_mm') or {}).get('value')
    delik, kubbe = weld_corner(dome, flange)
    yol = walk(kubbe, h) if h and delik else None
    return yol[-1][1] if yol else min(
        r for _x, r in flange['geometry']['profile_rz_mm'])


def widen_dome_flange(flange, dome, weld_sf=None, target_sf=None):
    """Döner ``(kayıt, None)`` ya da sığmıyorsa ``(kayıt, neden)``.

    Girişler kordona değmiyorsa kayıt AYNI nesnedir. ``weld_sf`` /
    ``target_sf``: kordonun bugünkü ve hedef emniyeti; verilirse ayak yeni
    çapta gereken en küçük değere iner (kapasite ∝ ayak x çap)."""
    from hrma.analysis import part_retention as pr
    uc = inlet_reach_mm(dome)
    ayak = ((flange.get('dims') or {}).get('weld_leg_mm') or {}).get('value')
    geo = flange['geometry']
    prof = geo['profile_rz_mm']
    ic = prof[:-2]                      # iç kenar (son ikisi dış köşe)
    r_b = min(r for _x, r in ic)
    if uc is None or not ayak:
        return flange, None
    if uc <= weld_inner_radius_mm(flange, dome) + 1e-9:
        return flange, None
    adim = pr.THICKNESS_STEP_MM

    def yerlestir(h):
        r = pr.ceil_step(uc + INLET_WELD_GAP_MM + h)
        return max(r, r_b)
    gerek = yerlestir(ayak)
    if weld_sf and target_sf:
        # Ayak küçülünce delik içeri gelir: sabit noktaya kadar.
        for h in [i * adim for i in range(
                int(round(pr.MIN_FILLET_LEG_MM / adim)),
                int(round(ayak / adim)) + 1)]:
            r = yerlestir(h)
            if weld_sf * (h / ayak) * (r / r_b) >= target_sf * (1 - 1e-9):
                ayak, gerek = h, r
                break
    x_on = ic[-1][0]                                    # flanşın ön yüzü
    yeni = [list(ic[0])]
    for (xa, ra), (xb, rb) in zip(ic, ic[1:]):
        if ra >= gerek > rb:
            yeni.append([xa + (xb - xa) * (ra - gerek) / (ra - rb), gerek])
            break
        yeni.append([xb, rb])
    x_kose = yeni[-1][0]
    if ic[0][1] <= gerek or x_kose - x_on < ayak:
        return flange, (
            f'the inlets reach r = {uc:.1f} mm; with a '
            f'{INLET_WELD_GAP_MM:g} mm gap and the {ayak:.1f} mm weld leg of '
            f'the dome flange the flange bore would have to be r = '
            f'{gerek:.1f} mm, but the flange can only be welded to the dome '
            f'up to r = {ic[0][1]:.1f} mm; more parallel oxidizer lines or a '
            'larger contraction ratio is needed')
    yeni.append([x_on, gerek])
    out = _with_bore(flange, yeni)
    out['bore_opened_for_inlets'] = True
    out['dims']['weld_leg_mm']['value'] = ayak
    out['dims']['bore_diameter_mm'] = {'value': 2.0 * gerek, 'source': {
        'kind': 'solver', 'function': FUNCTION,
        'kunye_id': 'method:hh_flange_ring',
        'basis': f'the oxidizer inlets reach r = {uc:.2f} mm; '
                 f'{INLET_WELD_GAP_MM:g} mm gap and the weld leg outside '
                 'them (assumed layout)'}}
    return out, None


def _with_bore(flange, inner):
    """Flanşın iç kenarı ``inner`` olan kopyası (dış iki köşe değişmez)."""
    from hrma.export.motor_assembly import part_volume_mm3
    out = copy.deepcopy(flange)
    geo = out['geometry']
    eski = geo['profile_rz_mm']
    n = len(eski) - 2                       # eski iç kenarın nokta sayısı
    et = geo.get('edge_tags') or [[] for _ in eski]
    geo['profile_rz_mm'] = [list(q) for q in inner] + [
        list(q) for q in eski[-2:]]
    geo['edge_tags'] = [list(et[0]) for _ in inner[1:]] + [
        list(e) for e in et[n - 1:]]
    out['face_tags'] = {}
    for i, etiketler in enumerate(geo['edge_tags']):
        for t in etiketler:
            out['face_tags'].setdefault(t, []).append(i)
    out['bbox_mm']['r_mm'][0] = min(r for _x, r in inner)
    out['volume_mm3'] = part_volume_mm3(out)
    return out


def cut_weld_groove(flange, dome):
    """Kaynak ağzı açılmış flanş: ``(kayıt, None)`` ya da sığmıyorsa
    ``(kayıt, neden)``. Ağzı zaten açıksa kayıt AYNI nesnedir.

    Köşe, bacak flanşın kalınlığına sığana kadar kubbe boyunca dışarı alınır;
    kubbenin dış yarıçapını geçmez (halka modeli oradan başlar)."""
    from hrma.analysis import part_retention as pr
    from hrma.export.assembly_details import (MIN_WELD_ANGLE_DEG,
                                              dome_flange_weld_or_reason,
                                              walk)
    h = ((flange.get('dims') or {}).get('weld_leg_mm') or {}).get('value')
    prof = (flange.get('geometry') or {}).get('profile_rz_mm')
    if not h or not prof:
        return flange, ('the weld between the dome and its flange has no '
                        'calculated size')
    if flange.get('weld_groove') or dome_flange_weld_or_reason(
            [dome, flange], dome['id'], flange['id'])[0]:
        return flange, None
    kenar = prof[:-3]                       # kubbeyi izleyen iç kenar
    x_on, r_dis = prof[-3][0], kenar[0][1]
    dis = sorted(pr._outer_chain(pr.profile_points(dome['geometry'])),
                 reverse=True)
    r = min(q[1] for q in kenar)
    while r < r_dis:
        yeni = [list(kenar[0])]
        for (xa, ra), (xb, rb) in zip(kenar, kenar[1:]):
            if ra >= r > rb:
                yeni.append([xa + (xb - xa) * (ra - r) / (ra - rb), r])
                break
            yeni.append([xb, rb])
        x_k, r_k = yeni[-1]
        yol = walk([(x_k, r_k)] + [q for q in dis if q[0] < x_k - 1e-9], h)
        if yol is None:
            break
        aci = math.degrees(math.atan2(r_k - yol[-1][1], x_k - yol[-1][0]))
        egim = math.radians(max(0.0, MIN_WELD_ANGLE_DEG - aci))
        uc = [x_k - h * math.cos(egim), r_k + h * math.sin(egim)]
        if uc[0] >= x_on - 1e-9 and uc[1] <= r_dis + 1e-9:
            out = _with_bore(flange, yeni + (
                [uc] if uc[0] > x_on + 1e-6 else []) + [[x_on, uc[1]]])
            out['weld_groove'] = {
                'opening_angle_deg': max(aci, MIN_WELD_ANGLE_DEG),
                'dome_angle_deg': aci, 'corner_mm': [x_k, r_k]}
            out['declared'] = list(out.get('declared') or ()) + [
                f'the bore is opened to {max(aci, MIN_WELD_ANGLE_DEG):.0f} '
                'deg over the weld leg, so that the weld reaches the root']
            return out, None
        r = pr.ceil_step(r + 1e-6)
    return flange, (
        f'the {kenar[0][0] - x_on:.1f} mm thick dome flange has no room for '
        f'the {h:.1f} mm weld leg to the dome in a '
        f'{MIN_WELD_ANGLE_DEG:.0f} deg groove inside r = {r_dis:.1f} mm')
