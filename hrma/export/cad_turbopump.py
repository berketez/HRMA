"""Turbopompa katıları (OCC), montaj, STEP AP242, kütle ve boşluk denetimi.

V310 TURBO-CAD (22 Ara 2026). Girdi ``hrma.analysis.turbopump_housing``
yerleşimidir (parça kayıtları CAD v2 biçiminde); burada ölçü TÜRETİLMEZ.
OCC yalnız işlevlerin içinde ithal edilir (H3-B14 bellek kuralı).
"""

import math

import numpy as np

from hrma.analysis.blade_geometry import to_xyz

__all__ = ['TurboCadError', 'blade_solid', 'build_part',
           'build_unit_solids', 'build_turbopump', 'mass_properties',
           'swept_envelope_solids',
           'compare_with_rotor', 'check_interference', 'write_unit_step']


class TurboCadError(ValueError):
    """Katı kurulamadı ya da tutarsız — adlı ret (``code``, ``part``)."""

    def __init__(self, code, message, part=None):
        super().__init__(f'{code}: {message}')
        self.code = code
        self.part = part


# ---------------------------------------------------------------------------
# B-spline yüzey ve kanat katısı
# ---------------------------------------------------------------------------
def _tensor_spline(P):
    """Izgaradan TAM geçen tensör çarpım B-spline: (kutuplar, düğümler).

    Her yönde parametre düzgündür ve yalnız nokta sayısına bağlıdır; ortak
    kenarı aynı noktalarla paylaşan iki yüzeyin sınır eğrisi bu yüzden AYNI
    eğridir (dikişte boşluk kalmaz).
    """
    from scipy.interpolate import make_interp_spline
    C = np.asarray(P, dtype=float)
    out = []
    for ax in (0, 1):
        n = C.shape[ax]
        k = min(3, n - 1)
        sp = make_interp_spline(np.linspace(0.0, 1.0, n), C, k=k, axis=ax)
        # make_interp_spline ekseni başa taşır
        C = np.moveaxis(sp.c, 0, ax) if sp.c.shape[ax] != n or ax else sp.c
        out.append((np.asarray(sp.t), k))
    return C, out[0], out[1]


def _knots(t):
    from OCP.TColStd import (TColStd_Array1OfInteger, TColStd_Array1OfReal)
    d, m = np.unique(np.round(t, 14), return_counts=True)
    a, b = (TColStd_Array1OfReal(1, len(d)),
            TColStd_Array1OfInteger(1, len(d)))
    for i, (x, c) in enumerate(zip(d, m), start=1):
        a.SetValue(i, float(x))
        b.SetValue(i, int(c))
    return a, b


def _planar_cap(blade, end):
    """Düzlem kapak: dört yan yüzeyin ``v`` ucundaki eğrileriyle sınırlı.

    Büyük yaylı kesitte (salyangoz) Coons yaması katlanıyor ve boolean geçersiz
    yüz veriyordu (ölçüldü); düzlem kesitte gerçek düzlem kullanılır.
    """
    from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeEdge,
                                    BRepBuilderAPI_MakeFace,
                                    BRepBuilderAPI_MakeWire)
    from OCP.Geom import Geom_BSplineCurve
    from OCP.gp import gp_Pnt
    from OCP.TColgp import TColgp_Array1OfPnt
    tel = BRepBuilderAPI_MakeWire()
    for ad in ('pressure', 'te', 'suction', 'le'):
        C, (t, k), _v = _tensor_spline(to_xyz(blade['sides'][ad]))
        c = C[:, end]
        kutup = TColgp_Array1OfPnt(1, len(c))
        for i, q in enumerate(c, start=1):
            kutup.SetValue(i, gp_Pnt(*map(float, q)))
        a, b = _knots(t)
        tel.Add(BRepBuilderAPI_MakeEdge(
            Geom_BSplineCurve(kutup, a, b, k)).Edge())
    yuz = BRepBuilderAPI_MakeFace(tel.Wire(), True)
    if not yuz.IsDone():
        raise TurboCadError('cap_not_planar', 'the end section is not planar')
    return yuz.Face()


#: Bir yüz en çok bu kadar sarar [rad]. Üç yüz derece saran tek B-spline yüzle
#: altı kanatlı LOX çarkının birleşimi üçüncü kanattan sonra BOŞ sonuç verdi
#: (ölçüldü, 23 Ara 2026); aynı yüzey dilimlenince kurulur ve hızlanır.
FACE_WRAP_MAX_RAD = math.radians(80.0)


def _bspline_faces(xyz, slices=1, reverse=False):
    """Izgaradan geçen TEK B-spline yüzeyin ``slices`` eşit dilimi. Dilim
    yüzeyin kendisidir (``Segment``), yeniden uydurma yoktur. ``reverse``:
    u'su ters akan komşu yüzeyle dilim sınırları çakışsın diye."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.Geom import Geom_BSplineSurface
    from OCP.gp import gp_Pnt
    from OCP.TColgp import TColgp_Array2OfPnt
    C, (tu, ku), (tv, kv) = _tensor_spline(xyz)
    nu, nv = C.shape[:2]
    kutup = TColgp_Array2OfPnt(1, nu, 1, nv)
    for i in range(nu):
        for j in range(nv):
            kutup.SetValue(i + 1, j + 1, gp_Pnt(*map(float, C[i, j])))
    (au, bu), (av, bv) = _knots(tu), _knots(tv)
    yuzey = Geom_BSplineSurface(kutup, au, av, bu, bv, ku, kv)
    if slices <= 1:
        return [BRepBuilderAPI_MakeFace(yuzey, 1e-7).Face()]
    out = []
    sinir = [i / slices for i in range(slices + 1)]
    if reverse:
        sinir = [1.0 - q for q in reversed(sinir)]
    for a, b in zip(sinir, sinir[1:]):
        dilim = Geom_BSplineSurface.DownCast_s(yuzey.Copy()) \
            if hasattr(Geom_BSplineSurface, 'DownCast_s') else yuzey.Copy()
        dilim.Segment(a, b, 0.0, 1.0)
        out.append(BRepBuilderAPI_MakeFace(dilim, 1e-7).Face())
    return out


def blade_solid(blade, part='blade'):
    """Dört yan yüzey + iki kapak -> tek geçerli katı (dikiş 1e-5 mm)."""
    from build123d import Solid
    from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeSolid,
                                    BRepBuilderAPI_Sewing)
    from OCP.BRepLib import BRepLib
    from OCP.TopAbs import TopAbs_ShapeEnum
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    dikis = BRepBuilderAPI_Sewing(1e-5)
    th = np.asarray(blade['sides']['pressure'])[..., 2]
    n = 1 if blade.get('planar_caps') else max(1, math.ceil(
        float(np.max(np.abs(th[-1] - th[0]))) / FACE_WRAP_MAX_RAD))
    for ad, g in blade['sides'].items():
        for f in _bspline_faces(to_xyz(g),
                                n if ad in ('pressure', 'suction') else 1,
                                ad == 'suction'):
            dikis.Add(f)
    for j, g in enumerate(blade['caps']):
        for f in ([_planar_cap(blade, -j)] if blade.get('planar_caps')
                  else _bspline_faces(to_xyz(g), n)):
            dikis.Add(f)
    dikis.Perform()
    if dikis.NbFreeEdges():
        raise TurboCadError('blade_not_closed',
                            f'{part}: {dikis.NbFreeEdges()} free edges remain '
                            'after sewing', part)
    gez = TopExp_Explorer(dikis.SewedShape(), TopAbs_ShapeEnum.TopAbs_SHELL)
    kati = BRepBuilderAPI_MakeSolid(TopoDS.Shell_s(gez.Current())).Solid()
    BRepLib.OrientClosedSolid_s(kati)
    k = Solid(kati)
    if not k.is_valid or k.volume <= 0.0:
        raise TurboCadError('blade_solid_invalid',
                            f'{part}: the blade solid is not valid', part)
    return k


# ---------------------------------------------------------------------------
# CSG adımları -> katı
# ---------------------------------------------------------------------------
def _revolve(profile, part):
    """(x, r) profili: doğru parçaları ve ``{'spline': [...]}`` eğrileri."""
    from build123d import Axis, Edge, Face, Vector, Wire, revolve
    halka = []          # (tür, noktalar)
    for p in profile:
        if isinstance(p, dict):
            halka.append(('s', [tuple(q) for q in p['spline']]))
        else:
            halka.append(('p', [tuple(p)]))
    kenar, son, ilk = [], None, halka[0][1][0]

    def v(q):
        return Vector(float(q[0]), float(q[1]), 0.0)

    def dogru(a, b):
        if math.dist(a, b) > 1e-7:
            kenar.append(Edge.make_line(v(a), v(b)))
    for tur, pts in halka:
        if son is not None:
            dogru(son, pts[0])
        if tur == 's':
            kenar.append(Edge.make_spline([v(q) for q in pts]))
        son = pts[-1]
    dogru(son, ilk)
    try:
        yuz = Face(Wire(kenar))
        k = revolve(yuz, axis=Axis.X)
    except Exception as exc:
        raise TurboCadError('revolve_failed', f'{part}: the profile could '
                            f'not be revolved ({type(exc).__name__})',
                            part) from None
    return k


def _cone(o, d, r0, r1, L):
    from build123d import Cone, Cylinder, Plane, Vector
    n = Vector(*d).normalized()
    pl = Plane(origin=Vector(*o) + n * (L / 2.0), z_dir=n)
    if abs(r0 - r1) < 1e-9:
        return pl * Cylinder(radius=r0, height=L)
    return pl * Cone(bottom_radius=r0, top_radius=r1, height=L)


def _rot_copies(kati, acilar):
    """X ekseni etrafında döndürülmüş yerleşimler; geometri paylaşılır
    (``shared_solids``: STEP'te cıvata ve bilya tek parça tanımıdır)."""
    from hrma.export.shared_solids import turned
    return [turned(kati, a) for a in acilar]


def _hexagon(x0, x1, af, y=0.0, z=0.0):
    from build123d import Face, Vector, Wire, extrude
    rk = af / math.sqrt(3.0)
    n = [Vector(x0, y + rk * math.cos(math.pi / 3 * i),
                z + rk * math.sin(math.pi / 3 * i)) for i in range(6)]
    return extrude(Face(Wire.make_polygon(n, close=True)), amount=x1 - x0,
                   dir=(1, 0, 0))


def _step_solids(s, unit, part, cache):
    """Bir adımın katı listesi."""
    from build123d import Plane, Sphere, Torus, Vector
    sh = s['shape']
    if sh == 'revolve':
        return [_revolve(s['profile'], part)]
    if sh == 'torus':
        return [Plane(origin=Vector(s['x_mm'], 0, 0), z_dir=(1, 0, 0))
                * Torus(s['ring_r_mm'], s['section_r_mm'])]
    if sh in ('cylinder', 'cone'):
        return [_cone(s['origin_mm'], s['axis'], s['radius_mm'],
                      s.get('radius_end_mm', s['radius_mm']),
                      s['length_mm'])]
    n = s.get('count', 1)
    faz = math.radians(s.get('phase_deg', 0.0))
    if sh == 'hole_ring':
        k = _cone((s['x0_mm'], s['ring_r_mm'], 0), (1, 0, 0), s['d_mm'] / 2,
                  s['d_mm'] / 2, s['x1_mm'] - s['x0_mm'])
        return _rot_copies(k.solids()[0], [faz + 2 * math.pi * i / n
                                           for i in range(n)])
    if sh == 'balls':
        k = Plane(origin=Vector(s['x_mm'], s['ring_r_mm'], 0)) * Sphere(
            s['d_mm'] / 2.0)
        return _rot_copies(k.solids()[0], [2 * math.pi * i / n
                                           for i in range(n)])
    if sh == 'hex_bolts':
        y = 1.0 if s['direction'] == '+x' else -1.0
        a, b = sorted((s['x_mm'], s['x_mm'] - y * s['head_height_mm']))
        bas = _hexagon(a, b, s['across_flats_mm'], s['ring_r_mm'])
        gov = _cone((s['x_mm'] - y * 0.5 * s['head_height_mm'],
                     s['ring_r_mm'], 0), (y, 0, 0), s['d_mm'] / 2,
                    s['d_mm'] / 2, s['length_mm']
                    + 0.5 * s['head_height_mm'])
        k = _bool(bas, [gov], True).solids()[0]
        return _rot_copies(k, [faz + 2 * math.pi * i / n for i in range(n)])
    if sh == 'hex_nut':
        k = _hexagon(s['x_mm'], s['x_mm'] + s['length_mm'],
                     s['across_flats_mm'])
        return [_bool(k, [_cone((s['x_mm'] - 1, 0, 0), (1, 0, 0),
                                s['d_mm'] / 2, s['d_mm'] / 2,
                                s['length_mm'] + 2)], False)]
    if sh == 'surface_set':
        ad = s['set']
        if ad not in cache:
            cache[ad] = blade_solid(unit['surface_sets'][ad], ad)
        b = unit['surface_sets'][ad]
        ac = b.get('angles_rad') or [b['phase_rad'] + 2 * math.pi * i
                                     / b['count'] for i in range(b['count'])]
        out = _rot_copies(cache[ad], ac)
        hacim = cache.setdefault(('hacim', ad), cache[ad].volume)
        for k in out:               # döndürme hacmi değiştirmez
            k.known_volume = hacim
        return out
    if sh == 'group':
        k = [a for q in s['items'] for a in _step_solids(q, unit, part,
                                                         cache)]
        return _bool(k[0], k[1:], True).solids()
    raise TurboCadError('shape_unknown', f'{part}: {sh!r}', part)


#: Boolean'da sırayla denenen bulanıklık [mm]: önce tam, sonuç tek geçerli katı
#: değilse en çok 1 µm. Kullanılan değer ``build_report`` satırına yazılır.
BOOLEAN_FUZZY_MM = (0.0, 1e-4, 1e-3)
_son_bulanik = [0.0]


def _bool(a, takim, birlesim, tek=False):
    """Boolean fark/birleşim. ``tek``: sonuç tek geçerli katı değilse ya da
    hacmi olanaksızsa (birleşim girdiden küçük, fark girdiden büyük) bir üst
    bulanıklıkla yeniden denenir; hiçbiri tutmazsa ADLI ret. OCC "geçerli"
    dediği hâlde eksi hacimli katı verebiliyor (ölçüldü)."""
    from build123d import Compound
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    from OCP.TopTools import TopTools_ListOfShape
    son = None
    ilk = a.volume if tek else 0.0
    buyuk = max([ilk] + [getattr(t, 'known_volume', None) or t.volume
                         for t in takim]) if tek and birlesim else 0.0
    for fz in BOOLEAN_FUZZY_MM:
        x, y = TopTools_ListOfShape(), TopTools_ListOfShape()
        x.Append(a.wrapped)
        for t in takim:
            y.Append(t.wrapped)
        k = BRepAlgoAPI_Fuse() if birlesim else BRepAlgoAPI_Cut()
        k.SetArguments(x)
        k.SetTools(y)
        # OCC havuzu yüklü makinede bekleme döngüsünde yanar (assembly_solids)
        k.SetRunParallel(False)
        k.SetUseOBB(True)       # uzun helisel yüzde eksen kutusu hep değer
        if fz:
            k.SetFuzzyValue(fz)
        k.Build()
        if not k.IsDone():
            continue
        son = Compound(k.Shape())
        if not tek:
            return son
        kat = son.solids()
        v = kat[0].volume if len(kat) == 1 else -1.0
        makul = (v >= buyuk * (1 - 1e-6) if birlesim
                 else 0.0 < v <= ilk * (1 + 1e-6))
        if len(kat) == 1 and kat[0].is_valid and makul:
            _son_bulanik[0] = max(_son_bulanik[0], fz)
            return son
    if son is None:
        raise TurboCadError('boolean_failed', 'the boolean operation failed '
                            'at every tolerance')
    if len(son.solids()) == 1:
        raise TurboCadError('boolean_result_invalid', 'the boolean result is '
                            'not a valid solid of plausible volume at any '
                            'tolerance')
    return son


#: Birden çok katıdan oluşan (birleştirilmeyen) biçimler.
MULTI_SHAPES = ('hex_bolts', 'balls')


#: Kanat kökü başka derinlikte denenecek hatalar (katı kurulamadı).
_ROOT_RETRY_CODES = ('part_not_single_solid', 'part_solid_invalid',
                     'boolean_failed', 'boolean_result_invalid')


def _with_sets(steps, esle):
    """Adımlar, yüzey takımlarının adları değiştirilmiş."""
    return [dict(q, **({'set': esle.get(q['set'], q['set'])}
                       if q['shape'] == 'surface_set' else
                       {'items': _with_sets(q['items'], esle)}
                       if q['shape'] == 'group' else {})) for q in steps]


def build_part(rec, unit, cache=None, body=None):
    """``_build_part``; çark kurulamazsa kanat kökünün öteki derinlikleriyle
    (``turbopump_housing.ROOT_DEPTH_FRACTIONS``) yeniden denenir. Parçanın
    biçimi aynıdır: kök göbeğin içindedir."""
    geo, hata = rec['geometry'], None
    for esle in [{}] + list(geo.get('root_alternates') or ()):
        try:
            return _build_part(dict(rec, geometry=dict(geo, steps=_with_sets(
                geo['steps'], esle))) if esle else rec, unit, cache, body)
        except TurboCadError as exc:
            if exc.code not in _ROOT_RETRY_CODES or body is not None:
                raise
            hata = hata or exc
    raise hata


def _build_part(rec, unit, cache=None, body=None):
    """Parça kaydı -> katı listesi (cıvata ve bilyada adet kadar). ``body``:
    hazır gövde (tekrarlanan çark); denetim ve etiket yine burada yapılır."""
    cache = {} if cache is None else cache
    ad = rec['name']
    adim = rec['geometry']['steps']
    if body is not None:
        kat = body.solids()
        if len(kat) != 1:
            raise TurboCadError('part_not_single_solid', f'{ad} came out as '
                                f'{len(kat)} solids', ad)
    elif adim[0]['shape'] in MULTI_SHAPES:
        kat = _step_solids(adim[0], unit, ad, cache)
    else:
        govde, i = None, 0
        while i < len(adim):
            op = adim[i]['op']
            takim = []
            while i < len(adim) and adim[i]['op'] == op:
                for k in _step_solids(adim[i], unit, ad, cache):
                    takim.append(k)
                i += 1
            if govde is None:
                govde, takim = takim[0], takim[1:]
            if takim:
                govde = _bool(govde, takim, op == 'add', tek=True)
        kat = govde.solids()
        if len(kat) != 1:
            raise TurboCadError(
                'part_not_single_solid', f'{ad} came out as {len(kat)} solids '
                f'({[round(k.volume, 3) for k in kat][:6]})', ad)
    for k in kat:
        if not k.is_valid:
            raise TurboCadError('part_solid_invalid',
                                f'{ad} is not a valid solid', ad)
    return label_solids(rec, kat)


def label_solids(rec, kat):
    """Parçanın katılarına ad ve renk."""
    from build123d import Color
    ad, c = rec['name'], rec['color']
    renk = [int(c[j:j + 2], 16) / 255.0 for j in (1, 3, 5)]
    for j, k in enumerate(kat):
        k.label = ad if len(kat) == 1 else f'{ad}_{j + 1:02d}'
        k.color = Color(*renk)
    return kat


def _repeat(rec, base, base_key):
    """Önceki kademenin çarkından: eksen boyunca ötelenir, delik büyütülür.
    Deliği de aynıysa geometri paylaşılır."""
    from hrma.export.shared_solids import moved
    k = rec['geometry']['repeat_key']
    g = moved(base, k['x_mm'] - base_key['x_mm'], 0.0, 0.0)
    if k['bore_r_mm'] > base_key['bore_r_mm']:
        g = _bool(g, [_cone((k['x_mm'] - 1.0, 0, 0), (1, 0, 0),
                            k['bore_r_mm'], k['bore_r_mm'],
                            k['length_mm'] + 2.0)], False, tek=True)
    return g


def build_unit_solids(unit, progress=None):
    """``{kimlik: [katı, ...]}`` — bütün parçalar. ``progress(ad)`` her biten
    parçada çağrılır (iş sayacı).

    ``unit['build_report']``: parça başına süre ve kullanılan en büyük boolean
    bulanıklığı.
    """
    import time
    cache, out, rapor, tekrar = {}, {}, [], {}
    for p in unit['parts']:
        t0, _son_bulanik[0] = time.time(), 0.0
        k = p['geometry'].get('repeat_key')
        once = tekrar.get(k['group']) if k else None
        if once and k['bore_r_mm'] >= once[1]['bore_r_mm'] and abs(
                k['length_mm'] - once[1]['length_mm']) < 1e-9:
            out[p['id']] = build_part(p, unit, cache,
                                      _repeat(p, once[0], once[1]))
        else:
            out[p['id']] = build_part(p, unit, cache)
            if k:
                tekrar[k['group']] = (out[p['id']][0], k)
        rapor.append({'id': p['id'], 'name': p['name'],
                      'solids': len(out[p['id']]),
                      'fuzzy_mm': _son_bulanik[0],
                      'seconds': time.time() - t0})
        if progress is not None:
            progress(p['name'])
    unit['build_report'] = rapor
    return out


# ---------------------------------------------------------------------------
# Kütle ve atalet
# ---------------------------------------------------------------------------
#: Uyarlamalı Gauss integralinin bağıl toleransı. OCC'nin varsayılan kuralı 36
#: kanatlı stator halkasında hacmi %1,4 eksik verdi (ağ hacmi ve uyarlamalı
#: integral birbirini tuttu); Gauss–Kronrod ise aynı parçada dakikalar sürdü.
PROPERTY_EPS = 1e-5


def solid_properties(kati, inertia=False):
    """``_properties``; katı değişmediği için bir kez alınır (kütle ve STEP
    geri okuması aynı katıyı sorar)."""
    g = getattr(kati, '_hrma_properties', None)
    if g is None or inertia and isinstance(g, _Measured):
        g = kati._hrma_properties = _properties(kati.wrapped)
    return g


class _Measured:
    """Yan süreçte ölçülmüş ``GProp_GProps`` değerleri (aynı adlarla)."""

    def __init__(self, volume, center):
        self._v, self._c = volume, center

    def Mass(self):
        return self._v

    def CentreOfMass(self):
        from OCP.gp import gp_Pnt
        return gp_Pnt(*self._c)


def measured(kati):
    """``(hacim, merkez)`` taşınabilir biçimde; ``remember_measured`` ile
    katıya geri yazılır."""
    g = solid_properties(kati)
    c = g.CentreOfMass()
    return g.Mass(), (c.X(), c.Y(), c.Z())


def remember_measured(kati, olcum):
    kati._hrma_properties = _Measured(*olcum)


def carry_measured(yerel, yerinde):
    """Yerel katının ölçümü yerleştirilmişine taşınır (integral yeniden
    alınmaz); ölçüm yoksa iş yapmaz."""
    g = getattr(yerel, '_hrma_properties', None)
    if g is None:
        return
    c = g.CentreOfMass().Transformed(
        yerel.wrapped.Location().Transformation().Inverted()).Transformed(
        yerinde.wrapped.Location().Transformation())
    yerinde._hrma_properties = _Measured(g.Mass(), (c.X(), c.Y(), c.Z()))


def _properties(sekil):
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(sekil, g, PROPERTY_EPS, True)
    return g


def _moments(kati, rho):
    """(m [kg], ağırlık merkezi [m], KM'ye göre atalet matrisi [kg·m²])."""
    g = solid_properties(kati, inertia=True)
    c = g.CentreOfMass()
    M = g.MatrixOfInertia()
    I = np.array([[M.Value(i, j) for j in (1, 2, 3)] for i in (1, 2, 3)])
    return (g.Mass() * rho * 1e-9, np.array([c.X(), c.Y(), c.Z()]) * 1e-3,
            I * rho * 1e-15)


def _combine(parcalar):
    m = sum(p[0] for p in parcalar)
    c = sum(p[0] * p[1] for p in parcalar) / m
    I = np.zeros((3, 3))
    for mi, ci, Ii in parcalar:
        d = ci - c
        I += Ii + mi * (d @ d * np.eye(3) - np.outer(d, d))
    return m, c, I


def _polar(m, c, I):
    """Dönme eksenine (x) göre atalet [kg·m²]."""
    return float(I[0, 0] + m * (c[1] ** 2 + c[2] ** 2))


def mass_properties(unit, solids):
    """Parça, dönen takım ve birim kütlesi: çizilen katıdan, SI.

    Yoğunluk ``materials_db`` kaydındandır; kaydı olmayan malzeme ADLI rettir.
    """
    from hrma.data.materials_db import get_material
    satir, hepsi, donen = [], [], []
    for p in unit['parts']:
        try:
            rho = get_material(p['material'])['density']
        except KeyError as exc:
            raise TurboCadError('density_unknown', str(exc),
                                p['name']) from None
        mm = _combine([_moments(k, rho) for k in solids[p['id']]])
        hepsi.append(mm)
        if p['rotating']:
            donen.append(mm)
        satir.append({'id': p['id'], 'name': p['name'], 'mass_kg': mm[0],
                      'cg_x_mm': float(mm[1][0] * 1e3),
                      'polar_inertia_kg_m2': _polar(*mm),
                      'rotating': p['rotating'],
                      'density_kg_m3': rho})

    def ozet(liste):
        m, c, I = _combine(liste)
        return {'mass_kg': float(m), 'cg_mm': (c * 1e3).tolist(),
                'polar_inertia_kg_m2': _polar(m, c, I),
                'diametral_inertia_kg_m2': float(0.5 * (I[1, 1] + I[2, 2]))}
    return {'status': 'ok', 'parts': satir, 'rotating': ozet(donen),
            'total': ozet(hepsi),
            'basis': 'volume of every drawn solid times the material density; '
            'thread, fluid and seals at the joints are not included',
            'source': 'hrma.export.cad_turbopump'}


def compare_with_rotor(unit, mass, rotor):
    """Çizilen dönen kütle ⟷ ``rotor_design``.

    ``rotor_design`` yatak, burç, somun ve başlığı saymaz: kıyas eş parçalarla
    yapılır, artanlar ayrı satırdadır.
    """
    es = {'inducer': 'inducer', 'shaft': 'shaft'}
    for i in range(1, 9):
        es[f'impeller_{i}'] = f'impeller_{i}'
        es[f'turbine_disc_{i}'] = f'turbine_disc_{i}'
    cizilen = {p['name'][len(unit['unit']) + 1:]: p['mass_kg']
               for p in mass['parts'] if p['rotating']}
    satir, toplam = [], [0.0, 0.0]
    for q in rotor['mass']['parts']:
        m = cizilen.pop(es[q['name']])
        satir.append({'part': q['name'], 'drawn_kg': m,
                      'rotor_design_kg': q['mass_kg'],
                      'difference_rel': m / q['mass_kg'] - 1.0})
        toplam[0] += m
        toplam[1] += q['mass_kg']
    return {'parts': satir, 'drawn_total_kg': toplam[0],
            'rotor_design_total_kg': toplam[1],
            'difference_rel': toplam[0] / toplam[1] - 1.0,
            'not_in_rotor_design_kg': cizilen}


# ---------------------------------------------------------------------------
# Çakışma ve boşluk
# ---------------------------------------------------------------------------
#: Süpürülen zarfın denetim için şişirilmesi [mm]: köşe seyreltme payı. Zarf
#: gerçek parçayı KAPSAR; en küçük boşluğun (≥ 15 µm) çok altındadır.
SWEPT_ENVELOPE_MARGIN_MM = 0.002
#: Ortak hacim eşikleri [mm³]: dönen–duran ve öteki çiftler.
COMMON_VOLUME_TOL_MM3 = (1e-6, 1e-3)


def swept_envelope_solids(polygon, part='envelope'):
    """Meridyen süpürme alanından dönel katı(lar): parçanın bütün dönme
    açılarında kapladığı hacmi İÇERİR (tek ya da birkaç katı)."""
    from shapely.geometry import box
    m = SWEPT_ENVELOPE_MARGIN_MM
    p = polygon.buffer(m, join_style=2).simplify(m)
    p = p.union(polygon).intersection(box(-1e4, 0.0, 1e4, 1e4))
    out = []
    for g in getattr(p, 'geoms', [p]):
        if g.area < 1e-9:
            continue
        k = _revolve([list(q) for q in g.exterior.coords[:-1]], part)
        ic = [_revolve([list(q) for q in h.coords[:-1]], part)
              for h in g.interiors]
        out += (_bool(k, ic, False) if ic else k).solids()
    return out


def check_interference(unit, solids, only_rotating=False, progress=None):
    """``start_interference`` + sonucu topla (tek süreçte)."""
    return start_interference(unit, solids, only_rotating)(progress)


def start_interference(unit, solids, only_rotating=False, pool=None):
    """OCC ortak hacmi, kutusu değen her çift; dönenler SÜPÜRÜLEN zarfla.

    Döner ``bitir(progress)``. ``pool`` verilirse çiftler yan süreçlerde
    ölçülmeye hemen başlar.

    * dönen–duran: dönen parçanın yerine meridyen süpürme alanının dönel
      katısı girer. O katı parçayı kapsadığı için sıfır ortak hacim, parçanın
      BÜTÜN açılarda çakışmadığının kanıtıdır (kurulu konumdaki tek açıdan
      güçlü) ve kanat yüzeyleri işleme girmediğinden saniyeler sürer.
    * dönen–dönen: süpürme alanları örtüşmüyorsa ortak hacim yoktur;
      örtüşüyorsa gerçek katılarla ölçülür.
    * duran–duran: gerçek katılar.
    """
    from hrma.analysis.turbopump_housing import (meridional_polygons,
                                                 swept_clearances)
    from hrma.export.assembly_interference import occ_common_volume
    P = unit['parts']
    pol = meridional_polygons(unit)
    zarf, isler = {}, []

    def kutu(L):
        b = [k.bounding_box() for k in L]
        return [f(getattr(getattr(q, m), e) for q in b)
                for f, m in ((min, 'min'), (max, 'max')) for e in 'XYZ']

    def deger(x, y):
        return all(x[i] <= y[i + 3] and y[i] <= x[i + 3] for i in range(3))
    kt = {p['id']: kutu(solids[p['id']]) for p in P}
    birim = pool.put(unit, 'birim-olcum') if pool is not None else None

    def anahtar(pid):
        return pool.solids_key('yerel ' + pid, solids[pid])
    for i, a in enumerate(P):
        for b in P[i + 1:]:
            karma = a['rotating'] != b['rotating']
            if only_rotating and not karma:
                continue
            if karma:
                d, s = (a, b) if a['rotating'] else (b, a)
                if d['id'] not in zarf:
                    k = swept_envelope_solids(pol[d['id']], d['name'])
                    zarf[d['id']] = (k, kutu(k))
                k, kk = zarf[d['id']]
                if not deger(kk, kt[s['id']]):
                    continue
                yontem = 'swept_envelope'
                if pool is None:
                    def olc(k=k, s=s):
                        return occ_common_volume(k, solids[s['id']], 0.0)[0]
                else:
                    from hrma.export.cad_workers import envelope_pair_job
                    olc = pool.submit(envelope_pair_job, birim, d['id'],
                                      anahtar(s['id'])).result
            else:
                if not deger(kt[a['id']], kt[b['id']]):
                    continue
                if a['rotating'] and pol[a['id']].intersection(
                        pol[b['id']]).area <= 1e-9:
                    yontem, olc = 'swept_areas_disjoint', float
                elif pool is None:
                    yontem = 'solids'

                    def olc(a=a, b=b):
                        return occ_common_volume(solids[a['id']],
                                                 solids[b['id']], 0.0)[0]
                else:
                    from hrma.export.cad_workers import solid_pair_job
                    yontem = 'solids'
                    olc = pool.submit(solid_pair_job, anahtar(a['id']),
                                      anahtar(b['id'])).result
            isler.append((a['name'], b['name'], yontem, karma, olc))

    def bitir(progress=None):
        cift = []
        for a, b, yontem, karma, olc in isler:
            cift.append({'a': a, 'b': b, 'volume_mm3': float(olc()),
                         'method': yontem, 'rotating_stationary': karma})
            if progress is not None:
                progress(cift[-1])
        sup = swept_clearances(unit)
        kotu = [c for c in cift if c['volume_mm3'] > COMMON_VOLUME_TOL_MM3[
            0 if c['rotating_stationary'] else 1]]
        return {'pairs_checked': len(cift),
                'pairs_by_method': {m: sum(c['method'] == m for c in cift)
                                    for m in ('swept_envelope', 'solids',
                                              'swept_areas_disjoint')},
                'pairs_with_volume': sorted((c for c in cift
                                             if c['volume_mm3'] > 0.0),
                                            key=lambda c: -c['volume_mm3']),
                'interferences': kotu,
                'swept_min_clearance_mm': sup[0]['clearance_mm'],
                'swept_min_pair': [sup[0]['rotating'], sup[0]['stationary']],
                'swept_overlaps': [s for s in sup if s['overlap_mm2'] > 1e-9],
                'ok': not kotu and sup[0]['clearance_mm'] > 0.0
                and all(s['overlap_mm2'] <= 1e-9 for s in sup)}
    return bitir


# ---------------------------------------------------------------------------
# STEP AP242
# ---------------------------------------------------------------------------
#: STEP geri okumasında bağıl hacim bandı (B-spline yüzlü katı).
STEP_VOLUME_REL_TOL = 1e-4


def write_unit_step(unit, solids, path):
    """Adlı, renkli, gruplu montaj STEP'i (AP242); geri okunup doğrulanır."""
    import os

    from build123d import Compound
    from hrma.export.assembly_solids import read_step_leaves
    from hrma.export.cad_solids import write_step
    from hrma.export.motor_assembly import geometry_signature
    from hrma.export.shared_solids import assembly_document
    imza = geometry_signature(unit['parts'])
    grup = {}
    for p in unit['parts']:
        grup.setdefault(p['subgroup'], []).extend(solids[p['id']])
    kok = Compound(label=f'HRMA_turbopump_{unit["unit"]}_{imza}', children=[
        Compound(label=g, children=grup[g]) for g in sorted(grup)])
    write_step(kok, path, schema='AP242', document=assembly_document)
    bekle = {k.label: k for v in solids.values() for k in v}
    oku = read_step_leaves(path)
    adlar = sorted(o['name'] or '' for o in oku)
    en, en_ad = 0.0, None
    for o in oku:
        k = bekle.get(o['name'])
        if k is None:
            continue
        d = abs(o['volume_mm3'] - k.volume) / k.volume
        if d > 1e-6:
            # Varsayılan integral kararsızdır (PROPERTY_EPS notu); karar
            # uyarlamalı integralindir.
            V = _properties(k.wrapped).Mass()
            d = abs(_properties(o['shape']).Mass() - V) / V
        if d >= en:
            en, en_ad = d, o['name']
    ok = adlar == sorted(bekle) and en <= STEP_VOLUME_REL_TOL
    with open(path, encoding='latin-1') as f:
        bas = f.read(4096)
    if not ok:
        raise TurboCadError('step_verification_failed',
                            f'{len(oku)} solids read, {len(bekle)} written, '
                            f'largest volume difference {en:.2e} ({en_ad})')
    return {'path': str(path), 'bytes': os.path.getsize(path),
            'schema_ap242': 'AP242' in bas, 'solids': len(oku),
            'root': kok.label, 'max_volume_rel_error': en,
            'max_volume_error_part': en_ad, 'ok': True}


def build_turbopump(unit, *, step_path=None, rotor=None,
                    interference=True):
    """Tek giriş: katılar + kütle + boşluk + (istenirse) STEP.

    Dönüş ``(rapor, katılar)``; rapor JSON'a uygundur (sözleşme alanları
    ``status``, ``basis``, ``warnings``, ``source``).
    """
    kati = build_unit_solids(unit)
    kutle = mass_properties(unit, kati)
    rapor = {'status': 'ok', 'basis': unit['basis'],
             'warnings': list(unit['warnings']),
             'source': 'hrma.export.cad_turbopump', 'unit': unit['unit'],
             'parts': unit['parts'], 'not_modelled': unit['not_modelled'],
             'clearances_mm': unit['clearances_mm'],
             'assumed': unit['assumed'], 'mass': kutle,
             'build_report': unit['build_report']}
    if rotor is not None:
        rapor['rotor_design_comparison'] = compare_with_rotor(unit, kutle,
                                                              rotor)
    if interference:
        rapor['interference'] = check_interference(unit, kati)
        if not rapor['interference']['ok']:
            rapor['status'] = 'rejected'
            rapor['warnings'].append({
                'code': 'warn.turbocad.interference', 'severity': 'error',
                'params': {'pairs': len(rapor['interference'][
                    'interferences'])},
                'fallback': 'drawn parts overlap; do not manufacture from '
                'this model'})
    if step_path:
        rapor['step'] = write_unit_step(unit, kati, step_path)
    return rapor, kati
