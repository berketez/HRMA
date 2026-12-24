"""Montaj çakışma ve temas denetimi: önce analitik kesit, sonra OCC hacmi.

ÖH V308 PARÇA-MONTAJ (22 Ara 2026).

1. **Analitik (OCC'siz).** İki dönel parça ancak ``(x, r)`` kesitleri
   örtüşürse çakışır; ortak hacim Pappus ile ``2π·r̄·A``. Eksen dışı parçada
   (cıvata, somun, yıldız kesitli tane) ortak hacim ``(y, z)`` kesitlerinin
   ortak alanı x boyunca toplanarak bulunur; delikler ebeveynden düşülür.
2. **OCC.** Katılar verilirse sınır kutusu değen her çiftin gerçek ortak
   hacmi (``BRepAlgoAPI_Common``) ölçülür ve hüküm ona geçer; analitik adım
   aynı şeyi söylemiyorsa ``methods_agree`` False olur (eğimli delik gibi
   analitiğin düşmediği özelliklerde beklenir).

Eşik, planın montaj toleransıdır (``contact_tolerance_mm``). Örtüşmenin
derinliği planla aynı tanımdır: ``2·alan/çevre``.

Conta sıkıştırması çakışma değildir: O-ring serbest kesitiyle çizilir, oluk
ve karşı yüz onu ezer. Kauçuk sıkışmaz sayılır (Poisson oranı ≈ 0,5), bu
yüzden kesit alanı oluğun boş alanına sığmalıdır; sığmazsa çakışmadır.
Sıkıştırma oranının uygun bandı conta tablosunundur (H&H Tablo 9-5, B1 §3.3);
burada oran ölçülür, bant uydurulmaz.
"""

import math
from dataclasses import replace

from shapely.geometry import (LineString, MultiPolygon, Point, Polygon,
                              box)
from shapely.ops import unary_union

from hrma.export.assembly_model import CURVE_SAGITTA_MM, contact_tolerance_mm

#: Hacim toplamında dilim başına Gauss noktası (koni yüzünde alan x'in
#: ikinci derece fonksiyonudur; 3 nokta tamdır, 5 kenar geçişleri içindir).
_GAUSS = ((-0.9061798459386640, 0.2369268850561891),
          (-0.5384693101056831, 0.4786286704993665),
          (0.0, 0.5688888888888889),
          (0.5384693101056831, 0.4786286704993665),
          (0.9061798459386640, 0.2369268850561891))


def _polygons(g):
    return [p for p in getattr(g, 'geoms', [g])
            if isinstance(p, Polygon) and p.area > 0.0]


def _depth(poligonlar):
    """``2·alan/çevre``nin en büyüğü (ince şeridin kalınlığına yakınsar)."""
    return max((2.0 * p.area / p.length for p in poligonlar), default=0.0)


def _disc(y, z, r):
    """Daire: içten çizilen çokgen (ok hatası ``CURVE_SAGITTA_MM``)."""
    n = max(16, int(math.ceil(math.pi / math.acos(
        1.0 - min(1.0, CURVE_SAGITTA_MM / r)))))
    return Point(y, z).buffer(r, quad_segs=max(4, n // 4))


def _hexagon(y, z, r_kose):
    return Polygon([(y + r_kose * math.cos(math.pi / 3.0 * i),
                     z + r_kose * math.sin(math.pi / 3.0 * i))
                    for i in range(6)])


def revolve_volume_mm3(kesit):
    """Pappus: kesitin X ekseni etrafında süpürdüğü hacim."""
    return sum(2.0 * math.pi * p.centroid.y * p.area for p in _polygons(kesit))


def section_yz(m, x):
    """Parçanın ``x`` düzlemindeki ``(y, z)`` kesiti (delikler düşülmüş).

    Eğimli ve radyal delikler düşülmez: kesit olduğundan dolu kalır, yani
    analitik adım o çiftte fazladan çakışma söyleyebilir ama kaçırmaz."""
    if m.instances:
        parca = []
        for i in m.instances:
            y, z = i.yz
            for s in i.stack:
                if s.x0 <= x <= s.x1:
                    dis = (_hexagon(y, z, s.r_out) if s.shape == 'hexagon'
                           else _disc(y, z, s.r_out))
                    parca.append(dis.difference(_disc(y, z, s.r_in))
                                 if s.r_in > 0.0 else dis)
        return unary_union(parca) if parca else MultiPolygon()
    b = m.section.bounds
    if x < b[0] or x > b[2]:
        return MultiPolygon()
    if m.yz_section is not None:
        govde = next((g for a, b, g in m.yz_slabs if a <= x <= b),
                     m.yz_section)
    else:
        k = m.section.intersection(LineString([(x, -1.0),
                                               (x, b[3] + 1.0)]))
        halkalar = []
        for g in getattr(k, 'geoms', [k]):
            if g.is_empty or g.length == 0.0:
                continue
            r0, r1 = g.bounds[1], g.bounds[3]
            h = _disc(0.0, 0.0, r1)
            halkalar.append(h.difference(_disc(0.0, 0.0, r0))
                            if r0 > 1e-9 else h)
        if not halkalar:
            return MultiPolygon()
        govde = unary_union(halkalar)
    delik = [_disc(*h.yz, h.d / 2.0) for h in m.holes
             if h.axial and h.x0 <= x <= h.x1]
    return govde.difference(unary_union(delik)) if delik else govde


def _breaks(m):
    if m.instances:
        return {v for i in m.instances for s in i.stack for v in (s.x0, s.x1)}
    out = {p[0] for p in m.section.exterior.coords}
    out.update(p[0] for h in m.section.interiors for p in h.coords)
    out.update(v for h in m.holes for v in (h.x0, h.x1))
    return out


def _slab_overlap(a, b, tol):
    """Eksen dışı çiftin ortak hacmi: ``(hacim, derinlik, x aralığı)``."""
    a0, a1 = a.x_range
    b0, b1 = b.x_range
    lo, hi = max(a0, b0), min(a1, b1)
    if hi - lo <= tol:
        return 0.0, 0.0, None
    xs = sorted({lo, hi} | {v for v in _breaks(a) | _breaks(b)
                            if lo < v < hi})
    V, derin, u0, u1 = 0.0, 0.0, None, None
    for p, q in zip(xs, xs[1:]):
        if q - p <= 1e-9:
            continue
        dilim = 0.0
        for t, w in _GAUSS:
            x = 0.5 * (p + q) + 0.5 * (q - p) * t
            ortak = _polygons(section_yz(a, x).intersection(
                section_yz(b, x)))
            alan = sum(g.area for g in ortak)
            dilim += w * alan
            d = _depth(ortak)
            if d > tol / 2.0:
                derin = max(derin, d)
                u0 = p if u0 is None else u0
                u1 = q
        V += 0.5 * (q - p) * dilim
    if u0 is None:
        return V, derin, None
    return V, min(derin, u1 - u0), [u0, u1]


def _hole_key(i, p):
    """Yerleşimin dönel ``p``ye göre konumu: aynı anahtarlı yerleşimler
    eksen etrafında birbirinin dönmüşüdür, hesap bir kez yapılır."""
    delik = [(h.x0, h.x1, h.d, math.hypot(h.yz[0] - i.yz[0],
                                          h.yz[1] - i.yz[1]))
             for h in p.holes if h.axial
             and math.hypot(h.yz[0] - i.yz[0], h.yz[1] - i.yz[1]) < h.d]
    return (round(i.ring_r, 6), round(i.x_ref, 6), i.direction,
            tuple(sorted((a, b, d, round(e, 6)) for a, b, d, e in delik))), \
        delik


def _patterned_overlap(f, p, tol):
    """``_slab_overlap``ın yerleşim takımı için toplamı."""
    kume = {}
    for i in f.instances:
        kume.setdefault(_hole_key(i, p)[0], []).append(i)
    V, derin, xs = 0.0, 0.0, []
    for uyeler in kume.values():
        tek = replace(f, instances=uyeler[:1])
        v, d, x = _slab_overlap(tek, p, tol)
        V += v * len(uyeler)
        derin = max(derin, d)
        if x:
            xs.extend(x)
    return V, derin, [min(xs), max(xs)] if xs else None


def _band_overlap(f, p, tol):
    """Eksene paralel ``f`` ⟷ dönel ``p``: ``(çakışır, değer)`` (tam).

    Dönel metal bir yarıçapta bütün çevreyi kaplar: dilim çakışır ancak ve
    ancak ``[R − r, R + r]`` bandında, o dilimi içine alan bir deliğin
    dışında metal varsa."""
    cakisir = deger = False
    gorulen = set()
    for i in f.instances:
        k, delik = _hole_key(i, p)
        if k in gorulen:
            continue
        gorulen.add(k)
        for s in i.stack:
            metal = p.section
            for a, b, d, e in delik:
                if s.r_out + e <= d / 2.0 + tol:
                    metal = metal.difference(box(
                        a - tol, -1.0, b + tol, p.section.bounds[3] + 1.0))
            bant = box(s.x0, max(0.0, i.ring_r - s.r_out), s.x1,
                       i.ring_r + s.r_out)
            if metal.is_empty:
                continue
            if _depth(_polygons(metal.intersection(bant))) > tol:
                cakisir = True
            elif metal.distance(bant) <= tol:
                deger = True
    return cakisir, deger


def _pair_overlap(f, g, tol):
    """İki eksene paralel eleman: ``(çakışabilir, değer)``."""
    cakisir = deger = False
    for i in f.instances:
        for j in g.instances:
            D = math.hypot(i.yz[0] - j.yz[0], i.yz[1] - j.yz[1])
            if D > max(s.r_out for s in i.stack) + max(
                    t.r_out for t in j.stack) + tol:
                continue
            for s in i.stack:
                for t in j.stack:
                    eks = min(s.x1, t.x1) - max(s.x0, t.x0)
                    if D <= tol:
                        yan = min(s.r_out, t.r_out) - max(s.r_in, t.r_in)
                    else:
                        yan = s.r_out + t.r_out - D
                    if eks > tol and yan > tol:
                        cakisir = True
                    elif eks >= -tol and yan >= -tol:
                        deger = True
        if cakisir:
            break
    return cakisir, deger


def _lateral_map(p, t, ters=False):
    """Dönel kesitin eksenden ``t`` kaçık düzlemdeki izi: ``r -> √(r² − t²)``.
    ``ters``: yarıçap birinci koordinattadır ((r, s) düzeni)."""
    def tasi(h):
        if ters:
            return [(math.sqrt(max(0.0, x * x - t * t)), y) for x, y in h]
        return [(x, math.sqrt(max(0.0, y * y - t * t))) for x, y in h]
    boy = max(p.bounds[2] - p.bounds[0], p.bounds[3] - p.bounds[1])
    q = p.segmentize(boy / 100.0)
    return Polygon(tasi(q.exterior.coords),
                   [tasi(h.coords) for h in q.interiors]).buffer(0)


def radial_slice(q, t):
    """Radyal gövdenin ``(x, s)`` düzlemindeki izi (yanal kaçıklık ``t``)."""
    yari = _lateral_map(Polygon([(r, s) for s, r in
                                 q.local.exterior.coords]), t, ters=True)
    parca = [Polygon([(q.x0 + i * x, y) for x, y in g.exterior.coords],
                     [[(q.x0 + i * x, y) for x, y in h.coords]
                      for h in g.interiors])
             for g in _polygons(yari) for i in (1, -1)]
    return unary_union(parca) if parca else MultiPolygon()


def revolved_slice(m, t, aci, altta):
    """Dönel parçanın aynı düzlemdeki izi; gövdeyle eş eksenli radyal
    delikleri düşülür. ``altta``: eksenin öbür yanı da gerekir."""
    ust = unary_union([_lateral_map(p, t) for p in _polygons(m.section)])
    for h in m.holes:
        if h.radial and abs((h.angle_deg - aci + 180.0) % 360.0
                            - 180.0) <= 1e-6 and h.d / 2.0 > t:
            w = math.sqrt(h.d * h.d / 4.0 - t * t)
            ust = ust.difference(box(h.x_ref - w, 0.0, h.x_ref + w,
                                     m.section.bounds[3] + 1.0))
    if not altta:
        return ust
    alt = unary_union([Polygon([(x, -s) for x, s in g.exterior.coords])
                       for g in _polygons(ust)])
    return unary_union([ust, alt])


def _radial_analytic(a, b, tol):
    """En az biri radyal olan çift. Eksenleri ayrı iki radyal gövde ve radyal
    gövde ⟷ cıvata yakınlığı analitik çözülmez: ``not_evaluated``."""
    if a.radial is None:
        a, b = b, a
    q = a.radial
    bos = {'volume_mm3': None, 'depth_mm': None, 'x_mm': None,
           'min_distance_mm': None, 'method': 'not_evaluated'}
    if b.radial is not None:
        w = b.radial
        ayni = abs((q.angle_deg - w.angle_deg + 180.0) % 360.0
                   - 180.0) <= 1e-6
        if ayni and abs(q.x0 - w.x0) <= tol:
            d = q.local.distance(w.local)
            ortak = _polygons(q.local.intersection(w.local))
            return {'volume_mm3': sum(revolve_volume_mm3(p) for p in ortak),
                    'depth_mm': _depth(ortak), 'x_mm': None,
                    'min_distance_mm': d, 'method': 'section'}
        if abs(q.x0 - w.x0) >= q.r + w.r or (
                not ayni and min(q.local.bounds[0], w.local.bounds[0])
                > max(q.r, w.r) / math.sin(math.radians(0.5 * abs(
                    (q.angle_deg - w.angle_deg + 180.0) % 360.0 - 180.0)))):
            return None
        return bos
    if b.instances:
        for i in b.instances:
            f = math.radians(i.angle_deg - q.angle_deg)
            s, t = i.ring_r * math.cos(f), abs(i.ring_r * math.sin(f))
            r = max(k.r_out for k in i.stack)
            if t < q.r + r + tol and s + r > q.local.bounds[0] - tol and \
                    s - r < q.local.bounds[2] + tol:
                return bos
        return None
    V, derin, deger = 0.0, 0.0, False
    altta = q.local.bounds[0] < 0.0
    # t = r·sin θ; profilin her yarıçapında ayrı aralık (kesit orada kırılır).
    kir = sorted({0.0, math.pi / 2.0} | {
        math.asin(min(1.0, r / q.r)) for _s, r in q.local.exterior.coords})
    for a0, a1 in zip(kir, kir[1:]):
        if a1 - a0 <= 1e-9:
            continue
        for g, w in _GAUSS:
            th = 0.5 * (a0 + a1) + 0.5 * (a1 - a0) * g
            t = q.r * math.sin(th)
            u = radial_slice(q, t)
            v = revolved_slice(b, t, q.angle_deg, altta)
            if u.is_empty or v.is_empty:
                continue
            ortak = _polygons(u.intersection(v))
            # Çarpan 2: t ve −t dilimleri eştir.
            V += (a1 - a0) * w * q.r * math.cos(th) * sum(
                p.area for p in ortak)
            derin = max(derin, _depth(ortak))
            deger = deger or u.distance(v) <= 10.0 * tol
    if not deger:
        return None
    return {'volume_mm3': V, 'depth_mm': derin,
            'x_mm': [q.x0 - q.r, q.x0 + q.r] if derin > tol else None,
            'min_distance_mm': 0.0, 'method': 'lateral_slabs'}


def _analytic(a, b, tol):
    """``{'volume_mm3', 'depth_mm', 'x_mm', 'method', 'min_distance_mm'}``."""
    ax, bx = a.x_range, b.x_range
    if ax[1] < bx[0] - tol or bx[1] < ax[0] - tol:
        return None
    if a.radial is not None or b.radial is not None:
        return _radial_analytic(a, b, tol)
    duz = (a.section is not None and b.section is not None
           and not a.envelope and not b.envelope)
    if duz:
        d = a.section.distance(b.section)
        if d > 0.0:
            return {'volume_mm3': 0.0, 'depth_mm': 0.0, 'x_mm': None,
                    'min_distance_mm': d, 'method': 'section'}
        ortak = _polygons(a.section.intersection(b.section))
        derin = _depth(ortak)
        k = unary_union(ortak).bounds if ortak else None
        return {'volume_mm3': sum(revolve_volume_mm3(p) for p in ortak),
                'depth_mm': derin,
                'x_mm': [k[0], k[2]] if k else None,
                'min_distance_mm': 0.0, 'method': 'section'}
    if a.section is not None and b.section is not None and \
            a.section.distance(b.section) > 0.0:
        return {'volume_mm3': 0.0, 'depth_mm': 0.0, 'x_mm': None,
                'min_distance_mm': a.section.distance(b.section),
                'method': 'envelope'}
    if a.instances and b.instances:
        cakisir, deger = _pair_overlap(a, b, tol)
    elif (a.instances or b.instances) and not (a.envelope or b.envelope):
        f, p = (a, b) if a.instances else (b, a)
        cakisir, deger = _band_overlap(f, p, tol)
    else:
        cakisir, deger = True, True
    if not cakisir:
        return {'volume_mm3': 0.0, 'depth_mm': 0.0, 'x_mm': None,
                'min_distance_mm': 0.0 if deger else None,
                'method': 'axis_parallel_band'} if deger else None
    if (a.instances or b.instances) and not (a.instances and b.instances):
        V, derin, x = _patterned_overlap(*((a, b) if a.instances
                                           else (b, a)), tol)
    else:
        V, derin, x = _slab_overlap(a, b, tol)
    return {'volume_mm3': V, 'depth_mm': derin, 'x_mm': x,
            'min_distance_mm': None, 'method': 'axial_slabs'}


def seal_squeeze(seal, models, tol):
    """Conta sıkıştırması ve oluk doluluğu (oluğu olan ilk ebeveynle).

    Döner ``None`` (conta hiçbir olukta değil) ya da ``{'groove',
    'groove_part', 'gland_depth_mm', 'squeeze_ratio', 'gland_fill_ratio'}``.
    Kauçuk sıkışmaz sayıldığından doluluk = kesit alanı / oluğun boş alanı."""
    cs = seal.seal_section_mm
    if cs is None:
        return None
    alan = math.pi * cs * cs / 4.0
    merkez = seal.section.centroid
    for p in models.values():
        for g in p.grooves:
            if not g['rect'].buffer(cs).contains(merkez) or \
                    not g['rect'].intersects(seal.section):
                continue
            a, b, c, d = g['rect'].bounds
            eksenel = g['type'] == 'face'
            # Oluğun ağzından dışarı bakıp karşı yüze kadar olan boşluk.
            uzun = 10.0 * cs
            if eksenel:
                bant = (box(c, b, c + uzun, d) if g['opens'] > 0
                        else box(a - uzun, b, a, d))
            else:
                bant = (box(a, d, c, d + uzun) if g['opens'] > 0
                        else box(a, max(0.0, b - uzun), c, b))
            bosluk = None
            for q in models.values():
                if q is p or q is seal or q.section is None:
                    continue
                k = q.section.intersection(bant)
                if k.is_empty or k.area <= tol * tol:
                    continue
                m = (g['rect'].distance(k))
                bosluk = m if bosluk is None else min(bosluk, m)
            derinlik = (c - a) if eksenel else (d - b)
            genislik = (d - b) if eksenel else (c - a)
            if bosluk is None:
                return {'groove': g['feature'], 'groove_part': p.id,
                        'gland_depth_mm': derinlik, 'closed': False,
                        'squeeze_ratio': None, 'gland_fill_ratio': None}
            toplam = derinlik + bosluk
            return {'groove': g['feature'], 'groove_part': p.id,
                    'gland_depth_mm': toplam, 'closed': True,
                    'squeeze_ratio': (cs - toplam) / cs,
                    'gland_fill_ratio': alan / (genislik * toplam)}
    return None


# ---------------------------------------------------------------------------
# OCC ortak hacmi
# ---------------------------------------------------------------------------
def _occ_boxes_touch(a, b, tol):
    ka, kb = a.bounding_box(), b.bounding_box()
    return all(getattr(ka.min, e) <= getattr(kb.max, e) + tol
               and getattr(kb.min, e) <= getattr(ka.max, e) + tol
               for e in ('X', 'Y', 'Z'))


def _occ_common(a, b):
    """İki katının ortak hacmi ve yüzeyi (tek iş parçacığı)."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.TopTools import TopTools_ListOfShape
    u, v = TopTools_ListOfShape(), TopTools_ListOfShape()
    u.Append(a.wrapped)
    v.Append(b.wrapped)
    k = BRepAlgoAPI_Common()
    k.SetArguments(u)
    k.SetTools(v)
    k.SetRunParallel(False)
    k.Build()
    if not k.IsDone():
        raise ValueError('boolean common failed')
    hacim, yuzey = GProp_GProps(), GProp_GProps()
    BRepGProp.VolumeProperties_s(k.Shape(), hacim)
    BRepGProp.SurfaceProperties_s(k.Shape(), yuzey)
    return abs(hacim.Mass()), abs(yuzey.Mass())


def occ_common_volume(katilar_a, katilar_b, tol):
    """İki katı kümesinin ortak hacmi ve derinliği (yerleşimler ayrı ayrı)."""
    from hrma.export.assembly_solids import surely_separate
    V, derin = 0.0, 0.0
    for a in katilar_a:
        for b in katilar_b:
            if not _occ_boxes_touch(a, b, tol):
                continue
            # Kapsayan (x, r) kesitleri ayrıksa (kamara ⟷ çevresindeki
            # cıvata) ortak hacim yoktur.
            if surely_separate(a, b):
                continue
            v, s = _occ_common(a, b)
            V += v
            if s > 0.0:
                derin = max(derin, 2.0 * v / s)
    return V, derin


#: Bu mertebeden küçük dönel simetride dilim almak işi kısaltmaz.
CYCLIC_ORDER_MIN = 6


def cyclic_order(m):
    """``(n, faz)``: parça X ekseni etrafında n katlı simetrik mi? ``n = 0``:
    tam dönel. ``None``: simetri kayıttan söylenemez."""
    if m.instances or m.placed is not None or m.yz_section is not None \
            or m.radial is not None or m.holes or m.section is None:
        return None
    n, faz = 0, None
    for k in m.channels:
        n = math.gcd(n, int(k['count']))
        if faz is not None and k['phase_deg'] != faz:
            return None
        faz = k['phase_deg']
    return n, faz


def _occ_pair(a, b, solids, tol):
    """Çiftin ortak hacmi. İki parça da aynı n katlı desendeyse (kanallı
    astar ⟷ ceket) boolean TEK dilimde yapılır, hacim n ile çarpılır: 47
    kanallı iki yüzeyin tam boolean'ı 5 dakikada bitmedi. Dilim kanal orta
    düzleminde ortalanır, yani kanal ve pencere bütün olarak içindedir."""
    ca, cb = cyclic_order(a), cyclic_order(b)
    n = math.gcd(ca[0], cb[0]) if ca and cb else 1
    fazlar = {c[1] for c in (ca, cb) if c and c[1] is not None}
    if n < CYCLIC_ORDER_MIN or len(fazlar) != 1 or not (
            a.channels and b.channels):
        from hrma.export.assembly_solids import cyclic_upper_bound
        ust = cyclic_upper_bound(a, b, solids, tol)
        if ust is not None:         # üst sınır tolerans içinde: temas
            return ust
        return occ_common_volume(solids[a.id], solids[b.id], tol)
    from build123d import Axis, Face, Vector, Wire, revolve
    x0 = max(a.section.bounds[0], b.section.bounds[0]) - 1.0
    x1 = min(a.section.bounds[2], b.section.bounds[2]) + 1.0
    if x1 - x0 <= 2.0:
        return occ_common_volume(solids[a.id], solids[b.id], tol)
    r1 = max(a.section.bounds[3], b.section.bounds[3]) + 1.0
    kama = revolve(Face(Wire.make_polygon(
        [Vector(x0, 0, 0), Vector(x1, 0, 0), Vector(x1, r1, 0),
         Vector(x0, r1, 0)], close=True)), axis=Axis.X,
        revolution_arc=360.0 / n).rotate(
            Axis.X, fazlar.pop() - 180.0 / n)
    V, derin = occ_common_volume(_sector(solids[a.id], kama),
                                 _sector(solids[b.id], kama), tol)
    return V * n, derin


def _sector(katilar, kama):
    from build123d import Compound
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.TopTools import TopTools_ListOfShape
    out = []
    for k in katilar:
        u, v = TopTools_ListOfShape(), TopTools_ListOfShape()
        u.Append(k.wrapped)
        v.Append(kama.wrapped)
        c = BRepAlgoAPI_Common()
        c.SetArguments(u)
        c.SetTools(v)
        c.SetRunParallel(False)
        c.Build()
        if not c.IsDone():
            raise ValueError('boolean common failed')
        out.append(Compound(c.Shape()))
    return out


# ---------------------------------------------------------------------------
# Toplu denetim
# ---------------------------------------------------------------------------
def _may_share_volume(a, b, solids, tol):
    """Çiftin en az bir katı ikilisinde boolean gerekiyor mu? Hayırsa ortak
    hacim sıfırdır (``occ_common_volume`` ile aynı eleme)."""
    from hrma.export.assembly_solids import surely_separate
    return any(_occ_boxes_touch(p, q, tol) and not surely_separate(p, q)
               for p in solids[a.id] for q in solids[b.id])


def measure_in_pool(models, solids):
    """OCC çift ölçümlerini yan süreçlere verir; ``olcum(a, b)`` işlevini
    döndürür (sonuç gelene dek bekler). Havuz yoksa ``None``."""
    from hrma.export import cad_workers
    havuz = cad_workers.active()
    if havuz is None:
        return None
    tol = contact_tolerance_mm()
    liste = list(models.values())
    anahtar = havuz.put(dict(models), 'modeller')
    kati = {m.id: havuz.solids_key(m.id, solids[m.id]) for m in liste}
    is_ = {}
    for i, a in enumerate(liste):
        for b in liste[i + 1:]:
            if _may_share_volume(a, b, solids, tol):
                is_[a.id, b.id] = havuz.submit(
                    cad_workers.part_pair_job, anahtar, {
                        a.id: kati[a.id], b.id: kati[b.id]}, a.id, b.id, tol)

    def olcum(a, b):
        f = is_.get((a.id, b.id))
        return (0.0, 0.0) if f is None else f.result()
    return olcum


def check_interference(models, solids=None, measured=None):
    """Bütün çiftler. ``solids``: ``{kimlik: [katı, ...]}``. ``measured``:
    ``measure_in_pool`` çıktısı (ölçüm yan süreçte sürüyor).

    ``verdict``: ``contact`` (değiyor, iç içe değil), ``interference``,
    ``seal_squeeze`` (conta ezilmesi), ``weld_overlap`` (kaynak dikişi kendi
    birleştirdiği parçanın içinde; ergime bölgesi), ``not_evaluated``
    (analitik çözüm yok, OCC istenmedi; ``ok`` None olur). Uzak çiftler
    listelenmez, yalnız sayılır."""
    tol = contact_tolerance_mm()
    liste = list(models.values())
    ciftler, uzak = [], 0
    contalar = {m.id: seal_squeeze(m, models, tol)
                for m in liste if m.is_seal}
    for i, a in enumerate(liste):
        for b in liste[i + 1:]:
            an = _analytic(a, b, tol)
            if an is not None and (an['min_distance_mm'] or 0.0) > tol:
                an = None
            bilinmez = an is not None and an['depth_mm'] is None
            derin = 0.0 if an is None or bilinmez else an['depth_mm']
            occ = None
            if solids is not None:
                # OCC analitik elemeye GÜVENMEZ: kutusu değen her çift ölçülür.
                V, derin = _occ_pair(a, b, solids, tol) if measured is None \
                    else measured(a, b)
                occ = {'volume_mm3': V, 'depth_mm': derin}
            if an is None and derin <= tol:
                uzak += 1
                continue
            kayit = {'a': a.id, 'b': b.id, 'analytic': an, 'occ': occ,
                     'verdict': (
                         'not_evaluated' if bilinmez and occ is None else
                         'contact' if derin <= tol else
                         _overlap_verdict(a, b, contalar))}
            if occ is not None and not bilinmez:
                analitik = an is not None and an['depth_mm'] > tol
                kayit['methods_agree'] = analitik == (derin > tol)
            ciftler.append(kayit)
    kotu = [c for c in ciftler if c['verdict'] == 'interference']
    acik = [c for c in ciftler if c['verdict'] == 'not_evaluated']
    return {'tolerance_mm': tol,
            'method': 'occ_common_volume' if solids is not None
            else 'analytic', 'pairs': ciftler, 'separate_pairs': uzak,
            'interferences': len(kotu), 'not_evaluated': len(acik),
            'ok': False if kotu else None if acik else True,
            'seals': {k: v for k, v in contalar.items()}}


def _overlap_verdict(a, b, contalar):
    for c, d in ((a, b), (b, a)):
        if c.id in contalar:
            s = contalar[c.id]
            if s is not None and (s['gland_fill_ratio'] is None
                                  or s['gland_fill_ratio'] <= 1.0) and \
                    d.section is not None:
                return 'seal_squeeze'
        if c.kind == 'weld_bead' and d.id in c.joins:
            return 'weld_overlap'
    return 'interference'
