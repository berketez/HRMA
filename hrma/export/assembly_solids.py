"""Montaj katıları ve STEP: B1 §2.4 türlerinin kurucuları, özellik kesimi.

ÖH V308 PARÇA-MONTAJ (22 Ara 2026). ``cad_solids`` bugün yalnız ``revolve`` ve
``revolve_curve`` kurar; burası öteki türleri ekler ve plan parçasını
özellikleriyle (delik, oluk, kanal) tek katıya indirir:

======================  =====================================================
``standard_part``       altıgen başlı cıvata, silindir başlı vida, somun, pul,
                        O-ring, segman; yerleşim başına bir katı
``torus_ring``          içi boş torus (manifold)
``extrude_section``     (y, z) kesitli prizma (yıldız vb. tane)
``weld_bead``           köşe kaynağı halkası
``hole_set``            eksenel, eğimli, radyal delik ve havşa
``groove``              yüz ve silindir oluğu
``channel_array``       sabit genişlikli frezeli soğutma kanalı
======================  =====================================================

Diş ÇİZİLMEZ: cıvata gövdesi anma çapında silindir, somun deliği aynı çapta;
diş bilgisi parça listesindeki gösterimdedir (B1 §3.7).

Her katının hacmi ``assembly_mass``in kapalı biçimiyle karşılaştırılır; plan
şekliyle uyuşmayan katı ADLI rettir. OCC yalnız işlevlerin içinde ithal edilir
(H3-B14 bellek kuralı).
"""

import math

from hrma.export.assembly_model import (AssemblyError, contact_tolerance_mm,
                                        radial_wall)
from hrma.export.cad_solids import (KIND_BUILDERS, STEP_SCHEMAS,
                                    VOLUME_SELF_CHECK_REL_TOL,
                                    CadSolidsError, write_step)

#: Montaj STEP şeması (görev: AP242; ad ve renk XCAF katmanında).
ASSEMBLY_STEP_SCHEMA = 'AP242'
#: Kapalı biçimin tam olmadığı parçalarda hacim bandı (bağıl). Nedeni
#: ``assembly_mass.part_moments`` notlarında; gevşek bant yalnız o parçada.
VOLUME_APPROX_REL_TOL = 1e-4
#: STEP geri okumada, uyarlamalı integralle ölçülen katının hacim bandı.
STEP_ADAPTIVE_REL_TOL = 1e-6
#: STEP geri okumada ağırlık merkezinin yazılandan en çok uzaklığı [mm]:
#: yerleşimin ve serbest yüzlü katının integral yuvarlaması bunun altındadır.
STEP_POSITION_TOL_MM = 1e-4
#: OCC'nin nokta birleştirme toleransı (``Precision::Confusion``) [mm].
OCC_CONFUSION_MM = 1e-7
#: Kapalı hacim bağıntısı olmayan notlar: karşılaştırma yapılmaz, OCC hacmi
#: okunur (delik eğik yüzde bitiyor ya da delikler iç içe).
VOLUME_NOT_COMPARED = ('hole_ends_on_a_sloped_face', 'holes_overlap')
#: Gövdeyi kuran geometri alanları; delik ve özellikler burada kesilir.
_BASE_FIELDS = ('kind', 'profile_axes', 'profile_rz_mm', 'segments',
                'edge_tags')
#: Delik takımının ebeveynden taşma payı [mm] (yalnız tam geçen uçta).
_TOOL_OVERRUN_MM = 1.0


def _hata(kod, m, metin):
    return AssemblyError(kod, f'part {m.id}: {metin}', m.id)


# ---------------------------------------------------------------------------
# Temel katılar
# ---------------------------------------------------------------------------
def _cylinder(p0, yon, r, boy):
    """``p0`` noktasından ``yon`` boyunca silindir."""
    from build123d import Cylinder, Plane, Vector
    d = Vector(*yon).normalized()
    orta = Vector(*p0) + d * (boy / 2.0)
    return Plane(origin=orta, z_dir=d) * Cylinder(radius=r, height=boy)


def _hexagon(s, y, z):
    from build123d import Face, Vector, Wire, extrude
    nok = [(s.x0, y + s.r_out * math.cos(math.pi / 3.0 * i),
            z + s.r_out * math.sin(math.pi / 3.0 * i)) for i in range(6)]
    yuz = Face(Wire.make_polygon([Vector(*n) for n in nok], close=True))
    return extrude(yuz, amount=s.x1 - s.x0, dir=(1, 0, 0))


def _boolean(govde, takimlar, birlesim=False):
    """Tek boolean fark (ya da birleşim). OCC'nin iş parçacığı havuzu
    KAPALIDIR: build123d ``cut`` onu açar ve havuz yüklü makinede bekleme
    döngüsünde yanar (ölçüm: 22 kanallı astar 62,9 s, aynı iş tek parçacıkta
    0,7 s işlemci)."""
    from build123d import Compound
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    from OCP.TopTools import TopTools_ListOfShape
    a, b = TopTools_ListOfShape(), TopTools_ListOfShape()
    a.Append(govde.wrapped)
    for t in takimlar:
        b.Append(t.wrapped)
    k = BRepAlgoAPI_Fuse() if birlesim else BRepAlgoAPI_Cut()
    k.SetArguments(a)
    k.SetTools(b)
    k.SetRunParallel(False)
    k.Build()
    if not k.IsDone():
        raise ValueError('boolean operation failed')
    return Compound(k.Shape())


def _moved_copy(kati, dx, dy, dz):
    """Koordinatları kopyalanmış öteleme (kesici takımlar). Montaja giren
    yerleşimler geometriyi paylaşır: ``shared_solids.moved``."""
    from build123d import Solid
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf, gp_Vec
    t = gp_Trsf()
    t.SetTranslation(gp_Vec(dx, dy, dz))
    k = BRepBuilderAPI_Transform(kati.wrapped, t, True)
    return Solid(k.Shape())


def _tek(sekil, m):
    k = sekil.solids()
    if len(k) != 1:
        raise _hata('part_not_single_solid', m,
                    f'produced {len(k)} solids instead of one')
    if not k[0].is_valid:
        raise _hata('part_solid_invalid', m, 'is not a valid solid')
    return k[0]


def _instance_solid(i, m):
    """Standart parçanın bir yerleşimi: dilimlerin birleşimi, delik düşülü."""
    y, z = i.yz
    govde = None
    for s in i.stack:
        k = (_hexagon(s, y, z) if s.shape == 'hexagon' else
             _cylinder((s.x0, y, z), (1, 0, 0), s.r_out, s.x1 - s.x0))
        govde = k if govde is None else _boolean(govde, [k], True)
    for s in i.stack:
        if s.r_in > 0.0:
            govde = _boolean(govde, [_cylinder(
                (s.x0 - _TOOL_OVERRUN_MM, y, z), (1, 0, 0), s.r_in,
                s.x1 - s.x0 + 2 * _TOOL_OVERRUN_MM)])
    if m.family == 'hex_bolt':
        govde = _chamfered_bolt(govde, i, m)
    return _tek(govde, m)


def _chamfered_bolt(govde, i, m):
    """Uç ve baş pahı: dönel zarfla kesişim (``bolt_chamfers``)."""
    sekil = chamfered_bolt(govde, m.std, i.x_ref, i.direction, *i.yz)
    if sekil is None:
        raise _hata('part_build_failed', m, 'the bolt chamfer failed')
    return sekil


def chamfered_bolt(govde, std, x_ref, direction, y=0.0, z=0.0):
    """Ekseni X'e paralel cıvatanın pahlı katısı; baş altı ``x_ref``te, gövde
    ``direction`` yönünde. Pah ölçüsü olmayan boyda gövdenin kendisi, OCC
    kesişimi kuramazsa ``None``. Hat ve gimbal cıvataları da buradan geçer."""
    from build123d import Axis, Compound, Face, Vector, Wire, revolve
    from hrma.export import bolt_chamfers as bc
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.TopTools import TopTools_ListOfShape
    p = bc.chamfer(std)
    if p is None:
        return govde
    zarf = revolve(Face(Wire.make_polygon(
        [Vector(x_ref + direction * s, r, 0.0)
         for s, r in bc.envelope_profile(std, p)], close=True)),
        axis=Axis.X)
    zarf = _moved_copy(zarf.solids()[0], 0.0, y, z)
    a, b = TopTools_ListOfShape(), TopTools_ListOfShape()
    a.Append(govde.wrapped)
    b.Append(zarf.wrapped)
    k = BRepAlgoAPI_Common()
    k.SetArguments(a)
    k.SetTools(b)
    k.SetRunParallel(False)
    k.Build()
    return Compound(k.Shape()) if k.IsDone() else None


def _revolve_section(m, daire=None):
    """(x, r) kesitini X ekseni etrafında döndürür. ``daire``: ``(x, R,
    [yarıçaplar])`` verilirse çokgen yerine gerçek çember kullanılır."""
    from build123d import Axis, Edge, Face, Plane, Wire, revolve
    if daire is not None:
        x, R, yaricap = daire
        d = Plane(origin=(x, R, 0.0), z_dir=(0, 0, 1))
        tel = [Wire([Edge.make_circle(r, plane=d)]) for r in yaricap]
        return revolve(Face(tel[0], tel[1:]), axis=Axis.X)
    return _polygon_revolve(m.section, m.rounded)


def _extrude_section(m):
    from build123d import Face, Vector, Wire, extrude
    x0, x1 = m.x_range

    def tel(h):
        return Wire.make_polygon([Vector(x0, y, z)
                                  for y, z in list(h.coords)[:-1]],
                                 close=True)
    q = m.yz_section
    yuz = Face(tel(q.exterior), [tel(h) for h in q.interiors])
    return extrude(yuz, amount=x1 - x0, dir=(1, 0, 0))


def _rounded_wire(nok, koseler):
    """Kapalı çokgen teli; ``koseler``deki iç köşeler çeyrek yayla geçer.

    Yay iki komşu kenara teğettir: merkezi köşeden ``R(u + v)``, uçları
    ``R·u`` ve ``R·v`` uzaklıktadır (dik köşe)."""
    from build123d import Edge, Vector, Wire
    kose = {(round(x, 6), round(r, 6)): (y, R) for (x, r), y, R in koseler}
    uc, kenar = [], []          # köşe başına (giriş, orta, çıkış)
    n = len(nok)
    for i, (x, r) in enumerate(nok):
        k = kose.get((round(x, 6), round(r, 6)))
        if k is None:
            uc.append(((x, r), None, (x, r)))
            continue
        (dx, dr), R = k
        q = [(x + dx * R, r), (x, r + dr * R)]
        o = nok[i - 1]
        if abs(o[1] - r) > abs(o[0] - x):       # önceki kenar eksene dik
            q.reverse()
        s = R * (1.0 - math.sqrt(0.5))
        uc.append((q[0], (x + dx * s, r + dr * s), q[1]))
    for i in range(n):
        a, orta, b = uc[i]
        if orta is not None:
            kenar.append(Edge.make_three_point_arc(
                Vector(*a, 0.0), Vector(*orta, 0.0), Vector(*b, 0.0)))
        kenar.append(Edge.make_line(Vector(*b, 0.0),
                                    Vector(*uc[(i + 1) % n][0], 0.0)))
    return Wire(kenar)


def rounded_corner_volume_mm3(koseler):
    """Yuvarlanan iç köşelerde kalan malzeme (kapalı form, Pappus): köşe
    alanı ``(1 − π/4)R²``, ağırlık merkezi köşeden ``(10 − 3π)/(12 − 3π)·R``.
    """
    c = (10.0 - 3.0 * math.pi) / (12.0 - 3.0 * math.pi)
    return sum(2.0 * math.pi * (r + dr * c * R) * (1.0 - math.pi / 4.0)
               * R * R for (_x, r), (_dx, dr), R in koseler)


def _polygon_revolve(kesit, koseler=()):
    from build123d import Axis, Face, Vector, Wire, revolve
    if koseler:
        return revolve(Face(_rounded_wire(
            list(kesit.exterior.coords)[:-1], koseler)), axis=Axis.X,
            clean=False)
    nok = [Vector(x, r, 0.0) for x, r in list(kesit.exterior.coords)[:-1]]
    # ``clean`` komşu, eğimi birbirine yakın konileri tek yüzde birleştirir:
    # 190 kenarlı lüle gövdesinde hacmi 5e-6 bozdu ve kesitini kesilemez
    # yaptı. Kenar başına bir yüz kalır.
    return revolve(Face(Wire.make_polygon(nok, close=True)), axis=Axis.X,
                   clean=False)


def _placed_solid(m):
    """Kendi ekseninde dönel gövde, ``placement``ına taşınmış."""
    from build123d import Plane, Vector
    kesit, o, e = m.placed
    u = Vector(*e)
    yan = Vector(0, 0, 1) if abs(e[2]) < 0.9 else Vector(1, 0, 0)
    return _polygon_revolve(kesit).moved(
        Plane(origin=Vector(*o), x_dir=u, z_dir=u.cross(yan)).location)


def _base_solid(m):
    """Özelliksiz gövde."""
    geo = m.record['geometry']
    if m.placed is not None:
        return _placed_solid(m)
    if m.kind in ('revolve_curve', 'channel_array'):
        try:
            return KIND_BUILDERS[m.kind](dict(m.record, geometry={
                k: v for k, v in geo.items() if k in _BASE_FIELDS + (
                    ('channels',) if m.kind == 'channel_array' else ())}))
        except CadSolidsError as exc:
            raise _hata(exc.code, m, 'the solid could not be built') from exc
    if m.kind == 'torus_ring':
        rf = float(geo['r_flow_mm'])
        return _revolve_section(m, (float(geo['x_mm']),
                                    float(geo['R_center_mm']),
                                    [rf + float(geo['wall_mm']), rf]))
    if m.family == 'oring':
        a = m.std['section_diameter_mm'] / 2.0
        return _revolve_section(m, (float(geo['placement'][0]['x_mm']),
                                    m.std['inner_diameter_mm'] / 2.0 + a,
                                    [a]))
    if m.yz_section is not None:
        if geo.get('ports'):
            try:
                return KIND_BUILDERS[m.kind](m.record)
            except CadSolidsError as exc:
                raise _hata(exc.code, m,
                            'the solid could not be built') from exc
        return _extrude_section(m)
    return _revolve_section(m)      # dönel parça (oluklu dahil), kaynak


# ---------------------------------------------------------------------------
# Kesici takımlar
# ---------------------------------------------------------------------------
def hole_tool(m, h):
    """Delik takımı. Tam geçen uçta takım taşar; kör dipte taşmaz."""
    if h.radial:
        yari = h.d / 2.0
        et, bosluk = radial_wall(m.section, h.x_ref, h.ring_r, yari)
        if et is None:
            raise _hata('hole_depth_ambiguous', m,
                        'there is no wall at the radial hole')
        a = math.radians(h.angle_deg)
        er = (0.0, math.cos(a), math.sin(a))
        # Eğri yüzler: takım etin iki yanından da çıkar, alttaki başka ete
        # (varsa) girmez.
        r0 = math.sqrt(max(0.0, et.bounds[1] ** 2 - yari ** 2))
        r0 = max(0.0, r0 - min(_TOOL_OVERRUN_MM, 0.5 * bosluk))
        r0 = max(r0, h.r_stop)          # kör delik: düz dip, taşma yok
        boy = et.bounds[3] + _TOOL_OVERRUN_MM - r0
        return _cylinder((h.x_ref, er[1] * r0, er[2] * r0), er, yari, boy)
    d = h.direction
    b = m.section.bounds
    tol = contact_tolerance_mm()
    # Yüzde biten uçta takım dışarı taşar; malzeme içinde biten uçta (kör
    # delik, havşa dibi) taşma yok.
    from shapely.geometry import box
    pay0 = pay1 = 0.0
    dis = _TOOL_OVERRUN_MM + h.d
    r0, r1 = max(0.0, h.ring_r - h.d / 2.0), h.ring_r + h.d / 2.0
    if m.section.intersection(box(h.x0 - tol, r0, h.x0, r1)).area < \
            0.5 * tol * (r1 - r0) or h.x0 <= b[0] + tol:
        pay0 = dis
        # İç boşluğa (yakıt galerisi) açılan uçta takım karşı ete girmez:
        # 4,0 mm'lik galeride 4,53 mm taşma kapağı 0,53 mm deliyordu.
        karsi = m.section.intersection(box(b[0] - 1.0, r0, h.x0 - tol, r1))
        if karsi.area > tol * (r1 - r0):
            pay0 = min(pay0, 0.5 * (h.x0 - karsi.bounds[2]))
    if m.section.intersection(box(h.x1, r0, h.x1 + tol, r1)).area < \
            0.5 * tol * (r1 - r0) or h.x1 >= b[2] - tol:
        pay1 = dis
        karsi = m.section.intersection(box(h.x1 + tol, r0, b[2] + 1.0, r1))
        if karsi.area > tol * (r1 - r0):
            pay1 = min(pay1, 0.5 * (karsi.bounds[0] - h.x1))
    # Havşaya açılan eğimli orifis: düz uç, düzlemin ötesine taşar (boşta).
    tas = h.d / 2.0 * math.hypot(d[1], d[2]) / d[0]
    if h.meets_counterbore == 'fore':
        pay0 = tas
    elif h.meets_counterbore == 'aft':
        pay1 = tas
    y, z = h.yz
    xa, xb = h.x0 - pay0, h.x1 + pay1
    k = (xa - h.x_ref) / d[0]
    p0 = (xa, y + d[1] * k, z + d[2] * k)
    return _cylinder(p0, d, h.d / 2.0, (xb - xa) / d[0])


def channel_tools(k):
    """Bir kanal takımı ve ``n`` kopyası: meridyen bölgesi ±w/2 kalınlaşır.

    Yanaklar düzlemdir, süpürme gerekmez (B1 §3.4)."""
    from build123d import Face, Location, Vector, Wire, extrude
    bolge = k['region']
    nok = [Vector(x, r, -k['width_mm'] / 2.0)
           for x, r in list(bolge.exterior.coords)[:-1]]
    kati = extrude(Face(Wire.make_polygon(nok, close=True)),
                   amount=k['width_mm'], dir=(0, 0, 1))
    return [kati.moved(Location((0, 0, 0), (1, 0, 0),
                                k['phase_deg'] + 360.0 * i / k['count']))
            for i in range(k['count'])]


# ---------------------------------------------------------------------------
# Parça ve montaj
# ---------------------------------------------------------------------------
#: Yan süreçte kurulmuş katılar: ``{id(model): [katı, ...]}``.
_prepared = {}
#: Bundan çok kesici takımı olan parça yan sürece verilir (kanallı astar,
#: ceket, enjektör plakası); ötekiler saniyenin altında kurulur.
HEAVY_TOOL_COUNT = 40


def _tool_count(m):
    return len(m.holes) + sum(
        int(k['count']) * (1 + len(k.get('windows') or ()))
        for k in m.channels)


def _prepare_heavy_parts(models):
    """Ağır parçaları havuza verir; toplayan işlevi döndürür (havuz yoksa
    boş iş). Katı ve ilk kademe ağı birlikte gelir."""
    from hrma.export import cad_workers
    from hrma.export.shared_solids import solids_from_bytes
    havuz = cad_workers.active()
    agir = [m for m in models.values()
            if _tool_count(m) > HEAVY_TOOL_COUNT] if havuz else []
    if not agir:
        return lambda: None
    anahtar = havuz.put({m.id: m for m in agir}, 'motor')
    is_ = [(m, havuz.submit(cad_workers.engine_part_job, anahtar, m.id))
           for m in agir]

    def topla():
        for m, f in is_:
            ikili, aglar, hacimler = f.result()
            katilar = solids_from_bytes(ikili)
            katilar[0].prepared_meshes = aglar
            for k, v in zip(katilar, hacimler):
                if v is not None:       # denetimde alınmış uyarlamalı integral
                    k._hrma_adaptive_volume = v
            _prepared[id(m)] = katilar
    return topla


def build_part_solid(m):
    """Modelin katıları: dönel/uzatılmış parçada tek, standart parçada
    yerleşim sayısı kadar. Hacim kapalı biçimle denetlenir."""
    from hrma.export.assembly_mass import part_moments
    from hrma.export.shared_solids import ShapeIndex, moved
    hazir = _prepared.pop(id(m), None)
    if hazir is not None:           # aynı işlev yan süreçte koştu
        return hazir
    if m.instances and m.placed is None:
        # Aynı yöndeki yerleşimler aynı katının ötelenmişidir (altıgen
        # hepsinde aynı açıda durur).
        ornek, katilar = {}, []
        for i in m.instances:
            if i.direction not in ornek:
                ornek[i.direction] = (i, _instance_solid(i, m))
                katilar.append(ornek[i.direction][1])
                continue
            j, kati = ornek[i.direction]
            katilar.append(moved(kati, i.x_ref - j.x_ref,
                                 i.yz[0] - j.yz[0], i.yz[1] - j.yz[1]))
    else:
        govde = _base_solid(m)
        takim = [hole_tool(m, h) for h in m.holes]
        if m.kind in ('revolve_curve', 'channel_array'):
            # düz kenarlı parçada kesitte düşülü
            takim.extend(_groove_tool(g, m.rounded) for g in m.grooves)
            takim.extend(_cylinder(
                (x0 - _TOOL_OVERRUN_MM, 0.0, 0.0), (1, 0, 0), d / 2.0,
                x1 - x0 + 2 * _TOOL_OVERRUN_MM)
                for d, x0, x1 in m.axis_bores)
        for k in m.channels:
            if k.get('built_in'):   # kanallar gövdede; yalnız pencereler
                for pen in k['windows']:
                    takim.extend(channel_tools(dict(k, region=pen)))
                continue
            takim.extend(channel_tools(k))
        if takim:
            govde = _boolean(govde, takim)
        katilar = [_tek(govde, m)]
    beklenen, notlar = part_moments(m)
    hedef = beklenen.V
    if m.family == 'hex_bolt':
        # Kayıt anma gövdesidir; katıdan uç ve baş pahı eksiktir.
        from hrma.export.bolt_chamfers import removed_volume_mm3
        hedef -= len(katilar) * removed_volume_mm3(m.std)
    hedef += rounded_corner_volume_mm3(m.rounded)
    # Yerleşim hacmi değiştirmez: integral örnek başına bir kez.
    tek = ShapeIndex()
    V = sum(tek.get(k, _volume) for k in katilar)
    if not any(n in VOLUME_NOT_COMPARED for n in notlar):
        # Alt sınır OCC'nin kendi modelleme toleransı × yüzey: komşu iki
        # noktası 1e-7 mm düzeyinde ayrışan profil (ofset yuvarlaması) reddi
        # hak etmez.
        bant = max((VOLUME_APPROX_REL_TOL if notlar else
                    VOLUME_SELF_CHECK_REL_TOL) * hedef,
                   OCC_CONFUSION_MM * sum(k.area for k in katilar))
        if abs(V - hedef) > bant:
            # OCC'nin varsayılan integrali eyer ve B-spline kenarlarında
            # 1e-4'e varan sapma verir; karar uyarlamalı integralindir.
            V = sum(_adaptive_volume(k) for k in katilar)
        if abs(V - hedef) > bant:
            raise _hata('part_volume_mismatch', m,
                        f'the solid is {V:.6f} mm3 but the record describes '
                        f'{hedef:.6f} mm3 (band {bant:.2g} mm3)')
    return katilar


def _volume(sekil):
    """OCC'nin varsayılan integraliyle hacim (``Shape.volume`` ile aynı)."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(sekil, g)
    return g.Mass()


def _adaptive_volume(kati):
    """Uyarlamalı integralle hacim; katı değişmediği için bir kez alınır
    (kurulum denetimi ve STEP geri okuması aynı katıyı sorar)."""
    v = getattr(kati, '_hrma_adaptive_volume', None)
    if v is None:
        v = _adaptive_integral(kati)
        try:
            kati._hrma_adaptive_volume = v
        except AttributeError:      # çıplak OCC şekli: saklanamaz
            pass
    return v


def _adaptive_integral(kati):
    # Gauss–Kronrod: kanallı astarda Gauss uyarlaması yanlış sonuca yakınsar
    # (ölçüm: 649 168 mm³'lük astarda 439 459 mm³).
    from types import SimpleNamespace

    from hrma.export.cad_solids import solid_volume_mm3
    return solid_volume_mm3(SimpleNamespace(
        wrapped=getattr(kati, 'wrapped', kati)))


def _groove_tool(g, koseler=()):
    from build123d import Axis, Face, Vector, Wire, revolve
    ham = list(g['rect'].exterior.coords)[:-1]
    k = [q for q in koseler if any(math.dist(q[0], p) < 1e-6 for p in ham)]
    if k:
        return revolve(Face(_rounded_wire(ham, k)), axis=Axis.X)
    nok = [Vector(x, r, 0.0) for x, r in ham]
    return revolve(Face(Wire.make_polygon(nok, close=True)), axis=Axis.X)


def node_names(m):
    """STEP düğüm adları: tek katıda parça adı, çoklu yerleşimde ``ad_01``."""
    ek = getattr(m, 'solid_names', None)
    if ek is not None:              # ek grup parçası (``assembly_feed``)
        return list(ek)
    if not m.instances or len(m.instances) == 1:
        return [m.name]
    b = max(2, len(str(len(m.instances))))
    return [f'{m.name}_{i + 1:0{b}d}' for i in range(len(m.instances))]


def build_part_solids(models):
    """``{kimlik: [katı, ...]}``; ad ve rol rengi yazılı."""
    from build123d import Color
    from hrma.export.cad_solids import _hex_rgb
    from hrma.export.motor_assembly import ROLE_COLORS
    out = {}
    topla = _prepare_heavy_parts(models)
    # Önce hafif parçalar; ağırların sonucu en sonda beklenir.
    sirali = sorted(models.values(),
                    key=lambda m: _tool_count(m) > HEAVY_TOOL_COUNT)
    for m in sirali:
        if topla is not None and _tool_count(m) > HEAVY_TOOL_COUNT:
            try:
                topla()
            except (AssemblyError, CadSolidsError):
                raise
            except Exception as exc:
                raise _hata('part_build_failed', m, 'the solid could not be '
                            f'built ({type(exc).__name__})') from None
            topla = None
        try:
            katilar = build_part_solid(m)
        except (AssemblyError, CadSolidsError):
            raise
        except Exception as exc:    # OCC kuruluş hatası: adlı ret
            raise _hata('part_build_failed', m,
                        f'the {m.kind} solid could not be built '
                        f'({type(exc).__name__})') from None
        renk = _hex_rgb(ROLE_COLORS[m.record['role']])
        for k, ad in zip(katilar, node_names(m)):
            k.label = ad
            k.color = Color(*renk)
        remember_shape_bounds(m, katilar)
        out[m.id] = katilar
    return {i: out[i] for i in models}      # sıra modellerin sırasıdır


def remember_shape_bounds(m, katilar):
    """Çift elemesinin okuduğu sınır kutusu ve kapsayan kesit."""
    kesit = meridian_shapes(m) or [None] * len(katilar)
    ornekler = []           # [(geometri, yerleşim, kutu)]
    for k, h in zip(katilar, kesit):
        t = k.wrapped.Location().Transformation()
        es = next((q for q in ornekler if q[0].IsPartner(k.wrapped)
                   and _same_rotation(q[1], t)), None)
        if es is None:
            ornekler.append((k.wrapped, t, _remember_box(m, k)))
        else:               # ötelenmiş yerleşim: kutu da ötelenir
            _keep_box(k, _shifted_box(es[2], es[1], t))
        k.meridian_shape = h


def _same_rotation(a, b):
    return all(abs(a.Value(i, j) - b.Value(i, j)) <= 1e-12
               for i in (1, 2, 3) for j in (1, 2, 3))


def _shifted_box(kutu, a, b):
    from build123d import BoundBox
    from OCP.Bnd import Bnd_Box
    d = [b.Value(i, 4) - a.Value(i, 4) for i in (1, 2, 3)]
    q = Bnd_Box()
    q.Update(kutu.min.X + d[0], kutu.min.Y + d[1], kutu.min.Z + d[2],
             kutu.max.X + d[0], kutu.max.Y + d[1], kutu.max.Z + d[2])
    return BoundBox(q)


def _remember_box(m, kati):
    """Katının sınır kutusu BİR kez hesaplanır.

    Çakışma denetimi her katı çiftinde iki kutu ister; ``AddOptimal`` pahalıdır
    (ölçüm: 80 katılı sıvı montajında 5 288 çağrı 85 s; tek başına kanallı
    astar ve ceket ~30 s). Tam dönel gövdede kutu kesitin kendisidir
    (x aralığı ve en büyük yarıçap); ötekilerde aynı hesabın sonucu saklanır."""
    from build123d import BoundBox
    from OCP.Bnd import Bnd_Box
    if m.instances or m.placed is not None or m.radial is not None or \
            m.section is None:
        kutu = kati.bounding_box()
    else:
        (x0, x1), r = m.x_range, m.r_max
        b = Bnd_Box()
        b.Update(x0, -r, -r, x1, r, r)
        kutu = BoundBox(b)
    _keep_box(kati, kutu)
    return kutu


def _keep_box(kati, kutu):
    """Katının kutusu sonraki sorularda yeniden hesaplanmaz."""
    hesapla = kati.bounding_box

    def bounding_box(tolerance=None, optimal=True):
        return kutu if tolerance is None and optimal else hesapla(
            tolerance, optimal)
    kati.bounding_box = bounding_box


#: Kesitleri bundan uzak iki parçanın boolean'ı atlanır [mm]: örnekleme
#: hatasının (``CURVE_SAGITTA_MM`` 1e-4) ve temas toleransının çok üstünde.
SEPARATION_MARGIN_MM = 0.05


def meridian_shapes(m):
    """Katı başına, katıyı KAPSAYAN (x, r) kesiti: dönel parçada kendi kesiti
    (delik ve kanal düşülmeden), standart parçada yerleşimin halka kutusu.

    Sınır kutusu dönel parçanın içini dolu sayar (kamaranın çevresindeki
    cıvata kutuya girer); kesit saymaz. ``None``: yerleşimli gövde."""
    from shapely.geometry import box
    if m.instances and m.placed is None:
        return [box(min(s.x0 for s in i.stack),
                    max(0.0, i.ring_r - max(s.r_out for s in i.stack)),
                    max(s.x1 for s in i.stack),
                    i.ring_r + max(s.r_out for s in i.stack))
                for i in m.instances]
    if m.placed is not None or m.radial is not None or m.section is None:
        return None
    return [m.section]


def surely_separate(a, b):
    """İki katının kapsayan kesitleri ayrık mı? Ayrıksa ortak hacim sıfırdır
    (dönel dönüşüm uzaklığı küçültmez)."""
    p, q = (getattr(k, 'meridian_shape', None) for k in (a, b))
    return p is not None and q is not None and \
        p.distance(q) > SEPARATION_MARGIN_MM


def cyclic_upper_bound(a, b, solids, tol):
    """n katlı desenli parça ⟷ dönel parça ortak hacminin ÜST SINIRI.

    Biri (``a``) n katlı simetrik kanallıysa öteki yerine onun özelliksiz
    (deliksiz, oluksuz) dönel gövdesi alınır: gövde parçayı KAPSAR, ortak
    hacim ancak büyür. Boolean tek dilimde yapılır, n ile çarpılır. Sınır
    tolerans içindeyse çift temas ediyordur ve tam boolean gerekmez; değilse
    ``None`` döner, tam boolean ölçer (hüküm değişmez).

    Ölçüm (yüklü makine): kanallı astar ⟷ soğutucu halkası 25 s -> 1,4 s."""
    from hrma.export.assembly_interference import (CYCLIC_ORDER_MIN,
                                                   _sector, cyclic_order,
                                                   occ_common_volume)
    for x, y in ((a, b), (b, a)):
        c = cyclic_order(x)
        if not (x.channels and c and c[0] >= CYCLIC_ORDER_MIN):
            continue
        if y.instances or y.placed is not None or y.radial is not None \
                or y.section is None or y.yz_section is not None \
                or y.kind == 'channel_array':
            continue
        from build123d import Axis, Face, Vector, Wire, revolve
        n, faz = c
        u, v = x.section.bounds, y.section.bounds
        x0, x1 = max(u[0], v[0]) - 1.0, min(u[2], v[2]) + 1.0
        if x1 - x0 <= 2.0:
            return None
        r1 = max(u[3], v[3]) + 1.0
        kama = revolve(Face(Wire.make_polygon(
            [Vector(x0, 0, 0), Vector(x1, 0, 0), Vector(x1, r1, 0),
             Vector(x0, r1, 0)], close=True)), axis=Axis.X,
            revolution_arc=360.0 / n).rotate(Axis.X, faz - 180.0 / n)
        V, derin = occ_common_volume(_sector(solids[x.id], kama),
                                     _sector([_base_solid(y)], kama), tol)
        return (V * n, derin) if derin <= tol else None
    return None


def assembly_chambers(motor_data):
    """Motorun oda sayısı (``chamber_count``; yoksa 1). Montaj BİR odayı
    çizer: odaların birbirine göre yeri ve ortak hatları hesaplanmaz."""
    n = (motor_data or {}).get('chamber_count')
    return int(n) if isinstance(n, (int, float)) \
        and not isinstance(n, bool) and n >= 1 else 1


def assembly_root_name(motor_type, signature, chambers=1):
    """STEP ve GLB kök adı. Çok odalı motorda adın kendisi söyler: dosya N
    özdeş odadan birini taşır."""
    return f'HRMA_{motor_type}_assembly_' + (
        f'1_of_{chambers}_chambers_' if chambers > 1 else '') + signature


def build_assembly_compound(models, solids, motor_type, signature,
                            chambers=1):
    """Kök -> grup -> katı ağacı. Kök adı istemci metni taşımaz."""
    from build123d import Compound
    gruplar = {}
    for m in models.values():
        gruplar.setdefault(m.record.get('group') or 'other', []).extend(
            solids[m.id])
    return Compound(
        label=assembly_root_name(motor_type, signature, chambers),
        children=[Compound(label=g, children=gruplar[g])
                  for g in sorted(gruplar)])


# ---------------------------------------------------------------------------
# STEP yazımı ve geri okuma
# ---------------------------------------------------------------------------
def read_step_leaves(path, unmeasured=()):
    """STEP'in yaprak katıları: ``[{'name', 'product', 'path', 'color',
    'volume_mm3', 'center_mm', 'shape'}]``
    (XCAF; dosyayı yazan koddan bağımsız okuyucu).

    Ad YERLEŞİMİN adıdır (tekrar eden parçada ürün adı ``product``tadır);
    yerleşimin adı yoksa ürününki. Şekil kurulu konumundadır; hacim integrali
    ürün başına bir kez alınır. ``unmeasured``: hacmi ve merkezi ``None``
    dönecek yapraklar (çağıran onları başka integralle ölçer)."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.IFSelect import IFSelect_ReturnStatus
    from OCP.Quantity import Quantity_Color, Quantity_TypeOfColor
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TCollection import (TCollection_AsciiString,
                                 TCollection_ExtendedString)
    from hrma.export.shared_solids import ShapeIndex
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDF import TDF_Label, TDF_LabelSequence
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopLoc import TopLoc_Location
    from OCP.XCAFApp import XCAFApp_Application
    from OCP.XCAFDoc import (XCAFDoc_ColorTool, XCAFDoc_ColorType,
                             XCAFDoc_DocumentTool)
    belge = TDocStd_Document(TCollection_ExtendedString('XmlOcaf'))
    uyg = XCAFApp_Application.GetApplication_s()
    uyg.NewDocument(TCollection_ExtendedString('MDTV-XCAF'), belge)
    uyg.InitDocument(belge)
    r = STEPCAFControl_Reader()
    r.SetNameMode(True)
    r.SetColorMode(True)
    if r.ReadFile(str(path)) != IFSelect_ReturnStatus.IFSelect_RetDone or \
            not r.Transfer(belge):
        raise AssemblyError('step_read_failed',
                            'the written STEP file could not be read back')
    st = XCAFDoc_DocumentTool.ShapeTool_s(belge.Main())

    def ad(lab):
        n = TDataStd_Name()
        return (TCollection_AsciiString(n.Get()).ToCString()
                if lab.FindAttribute(TDataStd_Name.GetID_s(), n) else None)

    def renk(*labs):
        c = Quantity_Color()
        for lab in labs:
            for t in (XCAFDoc_ColorType.XCAFDoc_ColorSurf,
                      XCAFDoc_ColorType.XCAFDoc_ColorGen):
                if XCAFDoc_ColorTool.GetColor_s(lab, t, c):
                    # Dosya sRGB yazar, OCC doğrusal RGB tutar.
                    return '#%02x%02x%02x' % tuple(
                        round(v * 255) for v in c.Values(
                            Quantity_TypeOfColor.Quantity_TOC_sRGB))
        return None
    out, olculen = [], ShapeIndex()

    def olc(sekil):
        g = GProp_GProps()
        BRepGProp.VolumeProperties_s(sekil, g)
        return g.Mass(), g.CentreOfMass()

    def gez(lab, yol, ornek=None, yer=TopLoc_Location()):
        if st.IsAssembly_s(lab):
            alt = TDF_LabelSequence()
            st.GetComponents_s(lab, alt, False)
            for i in range(1, alt.Length() + 1):
                b = alt.Value(i)
                ref = TDF_Label()
                st.GetReferredShape_s(b, ref)
                gez(ref, yol + [ad(lab)], b,
                    yer.Multiplied(st.GetLocation_s(b)))
            return
        sekil = st.GetShape_s(lab).Moved(yer)
        isim = (ad(ornek) if ornek else None) or ad(lab)
        V = merkez = None
        if isim not in unmeasured:
            V, c = olculen.get(sekil, olc)
            c = c.Transformed(sekil.Location().Transformation())
            merkez = (c.X(), c.Y(), c.Z())
        out.append({'name': isim,
                    'product': ad(lab), 'path': yol, 'shape': sekil,
                    'volume_mm3': V, 'center_mm': merkez,
                    'color': renk(*((ornek, lab) if ornek else (lab,)))})
    kokler = TDF_LabelSequence()
    st.GetFreeShapes(kokler)
    for i in range(1, kokler.Length() + 1):
        gez(kokler.Value(i), [])
    return out


def _placement_error_mm(a, b):
    """Aynı geometrinin yazılan ve okunan yerleşimi arasındaki en büyük kayma:
    başlangıç noktası ve 100 mm uzaktaki üç eksen noktası."""
    from OCP.gp import gp_Pnt
    p, q = (getattr(x, 'wrapped', x).Location().Transformation()
            for x in (a, b))
    return max(gp_Pnt(*n).Transformed(p).Distance(gp_Pnt(*n).Transformed(q))
               for n in ((0, 0, 0), (100, 0, 0), (0, 100, 0), (0, 0, 100)))


def verify_step(path, models, solids):
    """Geri okuma: ad, adet, hacim, ağırlık merkezi ve renk yazılanla aynı mı?

    Kendi hacim bandı olan ek parça (turbopompanın B-spline yüzleri) kendi
    integraliyle ölçülür ve ayrı bildirilir. İntegraller paylaşılan geometri
    başına bir kez alınır; her yerleşimin konumu ayrıca karşılaştırılır."""
    from hrma.export.motor_assembly import ROLE_COLORS
    from hrma.export.shared_solids import ShapeIndex
    beklenen, bant = {}, {}
    for m in models.values():
        for k, ad in zip(solids[m.id], node_names(m)):
            beklenen[ad] = (k, m.record['color'] if hasattr(
                m, 'solid_names') else ROLE_COLORS[m.record['role']])
            bant[ad] = getattr(m, 'volume_tol', None)
    okunan = read_step_leaves(path, {ad for ad, b in bant.items()
                                     if b is not None})
    adlar = [o['name'] for o in okunan]
    en = yaklasik_en = ozel_en = konum_en = 0.0
    yaklasik = []
    renk_ok = ozel_ok = True
    yazilan, okuma, hukum = ShapeIndex(), ShapeIndex(), {}

    def olc(sekil):
        from OCP.BRepGProp import BRepGProp
        from OCP.GProp import GProp_GProps
        g = GProp_GProps()
        BRepGProp.VolumeProperties_s(sekil, g)
        return g.Mass(), g.CentreOfMass()

    def uzaklik(p, q):
        return math.dist((p.X(), p.Y(), p.Z()), (q.X(), q.Y(), q.Z()))

    def yerinde(k):
        V, c = yazilan.get(k, olc)
        return V, c.Transformed(k.wrapped.Location().Transformation())

    def sapmalar(o, k, ozel):
        """``(tür, hacmin bağıl sapması, merkezin sapması [mm] ya da
        None)``; merkez yalnız kendi integrali olan katıda verilir."""
        if ozel:
            from hrma.export.cad_turbopump import (_properties,
                                                   solid_properties)
            # Varsayılan integral bu yüzlerde kararsızdır (hacimde %1'e,
            # merkezde yüzde bir mm'ye varır); merkez de aynı integralden.
            g, q = solid_properties(k), _properties(o['shape'])
            return ('ozel', abs(q.Mass() - g.Mass()) / g.Mass(),
                    uzaklik(q.CentreOfMass(), g.CentreOfMass()))
        V = yerinde(k)[0]
        sapma = abs(o['volume_mm3'] - V) / V
        # Aynı geometri aynı integrali verir: iki okuma bandın içindeyse
        # pahalı uyarlamalı integrale gerek yoktur.
        if sapma <= VOLUME_SELF_CHECK_REL_TOL:
            return 'tam', sapma, None
        # Eyer/B-spline kenarlı katıda iki okuma da yaklaşık integral
        # verir; uyarlamalı integralle ve gevşek bantla karşılaştır.
        V = _adaptive_volume(k)
        # Merkezin varsayılan integrali bu kenarlarda 1e-3 mm oynar:
        # yerleşim, yazılan merkezin iki yerleşimdeki yeriyle ölçülür.
        q = yazilan.get(k, olc)[1]
        return ('uyarlamali', abs(_adaptive_volume(o['shape']) - V) / V,
                uzaklik(*(q.Transformed(x.Location().Transformation())
                          for x in (k.wrapped, o['shape']))))
    for o in okunan:
        if o['name'] not in beklenen:
            continue
        k, c = beklenen[o['name']]
        renk_ok = renk_ok and o['color'] == c
        ozel = bant[o['name']] is not None
        cift = (yazilan.key(k), okuma.key(o['shape']))
        if cift not in hukum:
            hukum[cift] = sapmalar(o, k, ozel)
        tur, sapma, konum = hukum[cift]
        if tur == 'tam':        # her yerleşimin yeri ayrı ayrı
            c = yerinde(k)[1]
            konum = math.dist(o['center_mm'], (c.X(), c.Y(), c.Z()))
        else:
            konum = max(konum, _placement_error_mm(k, o['shape']))
        konum_en = max(konum_en, konum)
        if tur == 'tam':
            en = max(en, sapma)
        elif tur == 'ozel':
            ozel_en = max(ozel_en, sapma)
            ozel_ok = ozel_ok and sapma <= bant[o['name']]
        else:
            yaklasik.append(o['name'])
            yaklasik_en = max(yaklasik_en, sapma)
    return {'solids_written': len(beklenen), 'solids_read': len(okunan),
            # Dosyadaki ayrı parça tanımı (tekrar eden cıvata bir kez).
            'products': len({okuma.key(o['shape']) for o in okunan}),
            'names_ok': sorted(a or '' for a in adlar) == sorted(beklenen),
            'max_volume_rel_error': en, 'colors_ok': renk_ok,
            'max_position_error_mm': konum_en,
            # Band 1e-9 dışında kalıp uyarlamalı integralle ölçülen katılar.
            'adaptive_volume_parts': yaklasik,
            'max_adaptive_rel_error': yaklasik_en,
            **({'max_free_form_rel_error': ozel_en} if any(
                b is not None for b in bant.values()) else {}),
            'ok': (sorted(a or '' for a in adlar) == sorted(beklenen)
                   and yaklasik_en <= STEP_ADAPTIVE_REL_TOL and renk_ok
                   and ozel_ok and konum_en <= STEP_POSITION_TOL_MM)}


def write_assembly_step(models, solids, path, motor_type, signature,
                        schema=ASSEMBLY_STEP_SCHEMA, chambers=1):
    """Adlı ve renkli montaj STEP'i yazar, geri okuyup doğrular. Doğrulama
    tutmazsa ADLI ret: tutarsız dosya "yazıldı" diye bildirilmez."""
    import os

    from hrma.export.shared_solids import assembly_document
    if schema not in STEP_SCHEMAS:
        raise AssemblyError('step_schema_unknown',
                            f'STEP schema must be one of '
                            f'{sorted(STEP_SCHEMAS)}')
    c = build_assembly_compound(models, solids, motor_type, signature,
                                chambers)
    write_step(c, path, schema=schema, document=assembly_document)
    d = verify_step(path, models, solids)
    if not d['ok']:
        raise AssemblyError('step_verification_failed',
                            'the STEP file read back does not match the '
                            f'assembly: {d}')
    return dict(d, schema=schema, root=c.label, bytes=os.path.getsize(path))
