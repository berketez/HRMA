#!/usr/bin/env python3
"""STEP -> adlı üçgen ağlar: bütün, yarım kesit, enine kesit (CV-10).

    python tools/cad_kabul/agla.py motor.step <montaj.json> <çıktı.npz>

Ağlar plandan değil **dosyadan** çıkar: görüntüde görülen, mühendisin
SolidWorks'te açacağı katıların kendisidir. ``montaj.json`` yalnız kimlik,
malzeme, patlatma ötelemesi ve kanal/tane konumu için okunur
(``build_full_assembly`` çıktısı: ``{"plan": …, "montaj": …}``).

Kesit gerçek katının OCC'de kesilmesidir; kesilen katının ağı kapalı değilse
(kapak yüzü eksikse) kayda geçer ve ``denetim.py`` G4'te kırmızı verir.
"""

import importlib.util
import json
import math
import pathlib
import re
import sys
import time

import numpy as np

_YOL = pathlib.Path(__file__).resolve().parents[1] / 'step_karne.py'
_spec = importlib.util.spec_from_file_location('step_karne', _YOL)
sk = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sk)

MESH_TOL_MM, MESH_ANGLE_RAD = 0.05, 0.12
#: Kesit düzleminde sayılan nokta payı [mm].
CAP_TOL_MM = 1e-4


def open_edges(v, t, basamak=5):
    """Ağın açık kenar sayısı: kapalı yüzeyde her kenar tam iki üçgende."""
    if not len(t):
        return 0
    _b, ters = np.unique(np.round(v, basamak), axis=0, return_inverse=True)
    q = ters.ravel()[t]
    q = q[(q[:, 0] != q[:, 1]) & (q[:, 1] != q[:, 2]) & (q[:, 0] != q[:, 2])]
    k = np.sort(np.vstack([q[:, [0, 1]], q[:, [1, 2]], q[:, [2, 0]]]), axis=1)
    _u, say = np.unique(k, axis=0, return_counts=True)
    return int((say % 2 != 0).sum())


def cap_mask(v, t, eksen, konum):
    """Kesit düzleminde duran üçgenler (kapak yüzü)."""
    if not len(t):
        return np.zeros(0, bool)
    return (np.abs(v[t][:, :, eksen] - konum) < CAP_TOL_MM).all(axis=1)


def cut(solid, eksen, konum, boy):
    """``eksen`` boyunca ``konum``dan büyük tarafı atılmış katı."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt
    a = [-boy, -boy, -boy]
    b = [boy, boy, boy]
    a[eksen] = konum
    b[eksen] = konum + 2 * boy
    k = BRepAlgoAPI_Cut(solid, BRepPrimAPI_MakeBox(
        gp_Pnt(*a), gp_Pnt(*b)).Solid())
    if not k.IsDone():
        raise RuntimeError('section failed')
    return k.Shape()


def part_index(plan):
    """Yaprak adı -> plan parçası. Çok katılı parçada ad ``_NN`` alır."""
    ad = {p['name']: p for p in plan['parts']}
    # Ek gruplar (besleme, gimbal, turbopompa): yaprak adları kayıttandır.
    ek = [p for g in plan.get('extra_groups') or () for p in g['parts']]
    if ek:
        from hrma.export.assembly_feed import solid_names
        ad.update({n: p for p in ek for n in solid_names(p)})

    def bul(isim):
        return ad.get(isim) or ad.get(re.sub(r'_\d+$', '', isim or ''))
    return bul


def section_station(plan):
    """``(x, tür)``: kanal ortası; kanalsızda tane ya da yakıt ortası."""
    for p in plan['parts']:
        k = p['geometry'].get('channels')
        if k:
            return 0.35 * k['x_end_mm'] + 0.65 * k['x_start_mm'], 'channels'
    q = [p for p in plan['parts'] if p['role'] == 'propellant']
    if q:
        x = q[len(q) // 2]['bbox_mm']['x_mm']
        return sum(x) / 2, 'grain'
    return None, None


def explode_offset(montaj):
    """Parça/örnek -> öteleme; ``radial_mm`` kendi yönünde (montajın verisi)."""
    satir = montaj['sequence']['explode']['offsets']

    def bul(pid, no, v):
        for o in satir:
            if o['part'] != pid or (o['instances'] is not None
                                    and no not in o['instances']):
                continue
            kay, R = list(map(float, o['offset_mm'])), float(
                o['radial_mm'] or 0.0)
            if R:
                y, z = v[:, 1].mean(), v[:, 2].mean()
                d = math.hypot(y, z) or 1.0
                kay[1] += R * y / d
                kay[2] += R * z / d
            return kay
        return [0.0, 0.0, 0.0]
    return bul


def build(step, montaj_yol):
    d = json.load(open(montaj_yol, encoding='utf-8'))
    plan, montaj = d['plan'], d['montaj']
    _birim, yaprak = sk.read_document(step)
    bul = part_index(plan)
    ot = explode_offset(montaj)
    x_kes, tur = section_station(plan)
    boy = 4 * sk.bbox_mm([y['solid'] for y in yaprak])['diagonal_mm']
    veri, liste, sayac = {}, [], {}
    for i, y in enumerate(yaprak):
        p = bul(y['name'])
        if p is None:
            raise SystemExit(f"planda karşılığı yok: {y['name']}")
        sayac[p['id']] = sayac.get(p['id'], 0) + 1
        malz = p.get('material') or {}
        kayit = {'id': p['id'], 'name': p['name'], 'leaf': y['name'],
                 'role': p['role'],
                 'material': malz.get('liner_key') or malz.get('key')}
        haller = {'tam': y['solid'],
                  'yarim': cut(y['solid'], 2, 0.0, boy)}
        if x_kes is not None:
            haller['enine'] = cut(y['solid'], 0, x_kes, boy)
        for ad, s in haller.items():
            v, t, _f = sk.tessellate(s, MESH_TOL_MM, MESH_ANGLE_RAD)
            veri[f'{i}_{ad}_v'] = v.astype(np.float32)
            veri[f'{i}_{ad}_t'] = t.astype(np.int32)
            kapak = np.zeros(len(t), bool) if ad == 'tam' else cap_mask(
                v, t, *((2, 0.0) if ad == 'yarim' else (0, x_kes)))
            veri[f'{i}_{ad}_k'] = kapak
            kayit[f'open_{ad}'] = open_edges(v, t)
            if ad == 'tam':
                kayit['offset'] = ot(p['id'], sayac[p['id']], v)
                kayit['cut_expected'] = bool(
                    v[:, 2].min() < -1e-3 and v[:, 2].max() > 1e-3)
            elif ad == 'yarim':
                kayit['cap_tris'] = int(kapak.sum())
        liste.append(kayit)
    kanal = next((p['geometry']['channels']['count'] for p in plan['parts']
                  if p['geometry'].get('channels')), None)
    veri['bilgi'] = json.dumps({
        'step': pathlib.Path(step).name, 'parts': liste,
        'motor_type': montaj['motor_type'],
        'section_x_mm': x_kes, 'section_kind': tur, 'channels': kanal})
    return veri


def main(argv):
    t = time.time()
    veri = build(argv[0], argv[1])
    np.savez_compressed(argv[2], **veri)
    b = json.loads(veri['bilgi'])
    print(argv[2], len(b['parts']), 'katı; açık kesit',
          sum(p['open_yarim'] > 0 for p in b['parts']),
          round(time.time() - t, 1), 's')


if __name__ == '__main__':
    main(sys.argv[1:])
