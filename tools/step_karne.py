#!/usr/bin/env python3
"""STEP karnesi: "dosyayı SolidWorks'te açan mühendis gerçek bir motor görüyor mu?"

CK-0 (CAD karnesi, 23 Ara 2026). Saf okuyucudur: ``hrma/`` ithal etmez, HRMA
dosyasını da üçüncü taraf dosyasını da aynı yoldan, yalnız STEP'ten okur.

    python tools/step_karne.py motor.step [başka.step ...] --out <dizin>
        [--timeout 300] [--max-mb 200] [--no-walls]

Her dosya ayrı süreçte açılır; boyut ve süre tavanı vardır. Ayrıştırıcı
hatası karne satırı olur (``status: unreadable`` + neden), ana süreç çökmez.
Çıktı: ``<ad>.karne.json`` ve ``<ad>.karne.md``.

EŞİKLER
-------
``RULES`` içindeki sayılar TANIMA eşiğidir (bir yüzün pah mı, oluk mu
sayılacağı); fizik ya da imalat katsayısı değildir. İmalat uyarılarının
sınırları ``FAB_LIMITS``tadır ve her birinin kaynağı yanındadır.

BİLİNEN SINIRLAR
----------------
* B-spline ile yazılmış yuvarlatma/pah tanınmaz (yalnız silindir ve torus).
* En ince et üçgen ağda ışınla ölçülür; belirsizlik ağ sapması kadardır
  (``WALL_MESH_DEFLECTION_MM``).
* Diş yalnız gerçek helis kenarı varsa sayılır; kozmetik diş özniteliği
  (AP242) OCC okuyucusunda görünmez.
"""

import argparse
import json
import math
import os
import re
import subprocess
import sys
import time
from collections import Counter, defaultdict

SCHEMA = 'hrma.step_karne/1'
DEFAULT_TIMEOUT_S = 300.0
DEFAULT_MAX_MB = 200.0
IN_MM = 25.4

#: Tanıma eşikleri (sezgi; fizik katsayısı değil).
RULES = {
    'smooth_deg': 1.0,              # iki yüz teğet sayılır
    'facet_max_deg': 20.0,          # çokgenle örneklenmiş yayda komşu yüz açısı
    'facet_min_faces': 6,           # en az bu kadar koni şerit = "çokgen yay"
    'axis_tol_mm': 2e-3, 'axis_tol_dir': 1e-5,
    'hole_min_cover': 0.60,         # silindirin en az bu oranı yüzeyde olmalı
    'pattern_min': 3, 'pattern_tol_mm': 0.02, 'pattern_tol_deg': 0.1,
    'chamfer_deg': (15.0, 75.0), 'chamfer_max_mm': 5.0,
    'chamfer_min_aspect': 3.0,
    'fillet_max_r_mm': 10.0, 'fillet_min_turn_deg': 60.0,
    'groove_max_width_mm': 25.0, 'groove_max_aspect': 6.0,
    'groove_wall_deg': (75.0, 105.0),
    'channel_min': 8, 'channel_min_aspect': 3.0,
    'cavity_turn_deg': 150.0, 'cavity_min_mm': 4.0,
    'helix_min_turns': 1.5,
    'sharp_deg': 30.0,              # bundan keskin iç kenar = keskin iç köşe
    'scale_diag_mm': (10.0, 1e5),   # bütün gövdenin köşegeni bu bandın dışı
}

#: İmalat uyarı sınırları; kaynak yanında. Uyarıdır, ret değildir.
FAB_LIMITS = {
    'smallest_hole_mm': (0.020 * IN_MM, 'NASA SP-8089 (1976), s. 2.1.2.2: '
                         'orifices less than about 0.020 in. have been '
                         'particularly subject to plugging'),
    'smallest_hole_abs_mm': (0.015 * IN_MM, 'NASA SP-8089 (1976), s. 2.1.2.2: '
                             'absolute lower limit of approximately 0.015 in. '
                             'in some cases'),
    'thinnest_wall_mm': (0.010 * IN_MM, 'NASA SP-8087 (1972), recommended '
                         'practice: tube walls should exceed 0.010 in.'),
}
WALL_MESH_DEFLECTION_MM = 0.02
WALL_MESH_ANGLE_RAD = 0.15
WALL_SAMPLES = 1500

AP_NAMES = (('AP242', 'AP242'), ('AP203', 'AP203'), ('CONFIG_CONTROL', 'AP203'),
            ('AUTOMOTIVE_DESIGN', 'AP214'), ('AP214', 'AP214'))


# ---------------------------------------------------------------------------
# Ana süreç: güvenlik kabuğu
# ---------------------------------------------------------------------------
def read_header(path):
    """Başlıktan AP sürümü ve yazan program (OCC'siz, ilk 64 KB)."""
    with open(path, 'rb') as f:
        bas = f.read(65536).decode('latin-1')
    m = re.search(r"FILE_SCHEMA\s*\(\s*\(\s*'([^']*)'", bas)
    ham = m.group(1).strip() if m else None
    ap = next((ad for anahtar, ad in AP_NAMES
               if ham and anahtar in ham.upper()), None)
    return {'is_step': bas.lstrip().startswith('ISO-10303-21'),
            'schema_raw': (ham or '')[:120] or None, 'ap': ap}


def karne(path, timeout_s=DEFAULT_TIMEOUT_S, max_mb=DEFAULT_MAX_MB,
          walls=True, python=sys.executable):
    """Dosyanın karnesi (sözlük). Hiçbir girdi bu süreci çökertmez."""
    path = os.path.abspath(path)
    out = {'schema': SCHEMA, 'file': os.path.basename(path), 'status': 'ok'}
    t0 = time.time()

    def ret(durum, neden):
        return dict(out, status=durum, reason=neden,
                    elapsed_s=round(time.time() - t0, 2))
    if not os.path.isfile(path):
        return ret('unreadable', 'file not found')
    out['bytes'] = os.path.getsize(path)
    if out['bytes'] > max_mb * 1e6:
        return ret('rejected_size', f'{out["bytes"]} bytes exceeds the '
                                    f'{max_mb:g} MB cap')
    out['header'] = read_header(path)
    if not out['header']['is_step']:
        return ret('unreadable', 'the file does not start with ISO-10303-21')
    komut = [python, '-I', os.path.abspath(__file__), '--worker', path]
    if not walls:
        komut.append('--no-walls')
    try:
        p = subprocess.run(komut, stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        return ret('timed_out', f'the analysis passed {timeout_s:g} s and '
                                'was killed')
    satir = [s for s in p.stdout.decode('utf-8', 'replace').splitlines()
             if s.startswith('KARNE ')]
    if p.returncode or not satir:
        son = p.stderr.decode('utf-8', 'replace').strip().splitlines()
        return ret('unreadable', (son[-1][:300] if son else
                                  f'reader ended with code {p.returncode}'))
    out.update(json.loads(satir[-1][6:]))
    out['elapsed_s'] = round(time.time() - t0, 2)
    out['flags'] = flags(out)
    return out


def flags(k):
    """Kırmızı işaretler: her biri kod + ölçülen değer."""
    f = []

    def ekle(kod, deger):
        f.append({'code': kod, 'value': deger})
    lo, hi = RULES['scale_diag_mm']
    d = k['bbox']['diagonal_mm']
    if not lo <= d <= hi:
        ekle('scale_suspect', d)
    if k['header']['ap'] is None:
        ekle('ap_unknown', k['header']['schema_raw'])
    if k['tree']['unnamed']:
        ekle('unnamed_parts', k['tree']['unnamed'])
    if k['validity']['invalid']:
        ekle('invalid_solids', k['validity']['invalid'])
    if k['validity']['open']:
        ekle('open_solids', k['validity']['open'])
    if not k['tree']['leaves']:
        ekle('no_solids', 0)
    return f


# ---------------------------------------------------------------------------
# İşçi süreç: OCC
# ---------------------------------------------------------------------------
def _load_ocp():
    """OCP adlarını modül düzeyine alır (yalnız işçide ve testte)."""
    if 'BRepAdaptor_Surface' in globals():
        return
    import importlib
    for modul, adlar in {
            'BRep': 'BRep_Tool', 'BRepAdaptor': 'BRepAdaptor_Surface '
            'BRepAdaptor_Curve BRepAdaptor_Curve2d', 'BRepBndLib':
            'BRepBndLib', 'Bnd': 'Bnd_Box', 'BRepCheck': 'BRepCheck_Analyzer',
            'BRepGProp': 'BRepGProp', 'GProp': 'GProp_GProps',
            'BRepMesh': 'BRepMesh_IncrementalMesh', 'BRepTools': 'BRepTools',
            'ShapeUpgrade': 'ShapeUpgrade_UnifySameDomain', 'TopAbs':
            'TopAbs_EDGE TopAbs_FACE TopAbs_SOLID TopAbs_SHELL '
            'TopAbs_REVERSED TopAbs_VERTEX', 'TopExp': 'TopExp TopExp_Explorer',
            'TopLoc': 'TopLoc_Location', 'TopTools':
            'TopTools_IndexedMapOfShape', 'TopoDS': 'TopoDS', 'gp':
            'gp_Pnt gp_Vec'}.items():
        m = importlib.import_module('OCP.' + modul)
        for ad in adlar.split():
            globals()[ad] = getattr(m, ad)


def read_document(path):
    """``(birim, yapraklar)``: XCAF ile, dosyayı yazandan bağımsız."""
    _load_ocp()
    from OCP.IFSelect import IFSelect_ReturnStatus
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TCollection import (TCollection_AsciiString,
                                 TCollection_ExtendedString)
    from OCP.TColStd import TColStd_SequenceOfAsciiString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDF import TDF_Label, TDF_LabelSequence
    from OCP.TDocStd import TDocStd_Document
    from OCP.XCAFApp import XCAFApp_Application
    from OCP.XCAFDoc import XCAFDoc_DocumentTool
    belge = TDocStd_Document(TCollection_ExtendedString('XmlOcaf'))
    uyg = XCAFApp_Application.GetApplication_s()
    uyg.NewDocument(TCollection_ExtendedString('MDTV-XCAF'), belge)
    uyg.InitDocument(belge)
    r = STEPCAFControl_Reader()
    r.SetNameMode(True)
    if r.ReadFile(str(path)) != IFSelect_ReturnStatus.IFSelect_RetDone:
        raise ValueError('OCC could not parse the STEP file')
    u = [TColStd_SequenceOfAsciiString() for _ in range(3)]
    r.ChangeReader().FileUnits(*u)
    birim = sorted({u[0].Value(i).ToCString()
                    for i in range(1, u[0].Length() + 1)})
    if not r.Transfer(belge):
        raise ValueError('OCC could not transfer the STEP file')
    st = XCAFDoc_DocumentTool.ShapeTool_s(belge.Main())

    def ad(lab):
        n = TDataStd_Name()
        if lab is None or not lab.FindAttribute(TDataStd_Name.GetID_s(), n):
            return None
        return TCollection_AsciiString(n.Get()).ToCString() or None
    yaprak = []

    def gez(lab, yol, ornek, konum, derin):
        if derin > 64:
            raise ValueError('assembly tree deeper than 64 levels')
        if st.IsAssembly_s(lab):
            alt = TDF_LabelSequence()
            st.GetComponents_s(lab, alt, False)
            for i in range(1, alt.Length() + 1):
                b, ref = alt.Value(i), TDF_Label()
                st.GetReferredShape_s(b, ref)
                gez(ref, yol + [ad(lab)], b,
                    konum * st.GetLocation_s(b), derin + 1)
            return
        sekil = st.GetShape_s(lab).Moved(konum)
        isim = ad(ornek) or ad(lab)
        # XCAF adsız kaydı "SOLID" / "COMPOUND" diye doldurur: ad sayılmaz.
        for q in (ad(lab), isim):
            if q and q.upper() not in ('SOLID', 'COMPOUND', 'SHELL', 'PART'):
                isim = q
                break
        else:
            isim = None
        ks = _sub(sekil, TopAbs_SOLID)
        for j, s in enumerate(ks):
            yaprak.append({'name': isim and (isim if len(ks) == 1
                                             else f'{isim}#{j + 1}'),
                           'path': yol, 'solid': TopoDS.Solid_s(s)})
        if not ks:
            yaprak.append({'name': isim, 'path': yol, 'solid': None})
    kok = TDF_LabelSequence()
    st.GetFreeShapes(kok)
    for i in range(1, kok.Length() + 1):
        gez(kok.Value(i), [], None, TopLoc_Location(), 0)
    return birim, yaprak


def _sub(shape, tur):
    m = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, tur, m)
    return [m.FindKey(i) for i in range(1, m.Extent() + 1)]


def volume_mm3(solid):
    """Uyarlamalı hacim: B-spline yüzlü katıda OCC'nin sabit noktalı
    integrali yüzde mertebesinde yanılır."""
    p = GProp_GProps()
    BRepGProp.VolumeProperties_s(solid, p)
    if any(str(BRepAdaptor_Surface(TopoDS.Face_s(f)).GetType()).split('_')[-1]
           in ('SurfaceOfRevolution', 'SurfaceOfExtrusion', 'BSplineSurface',
               'BezierSurface', 'OtherSurface')
           for f in _sub(solid, TopAbs_FACE)):
        # Gauss–Kronrod: Gauss uyarlaması kanallı astarda yanlış sonuca
        # yakınsıyor (ölçüm: hrma/export/assembly_solids.py).
        q = GProp_GProps()
        BRepGProp.VolumePropertiesGK_s(solid, q, 1e-6, True)
        return abs(q.Mass())
    return abs(p.Mass())


def is_closed(solid):
    """Her kenar tam iki yüz kullanımına ait mi (dejenere kenar hariç)?"""
    say = Counter()
    m = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(solid, TopAbs_EDGE, m)
    for f in _sub(solid, TopAbs_FACE):
        ex = TopExp_Explorer(f, TopAbs_EDGE)
        while ex.More():
            say[m.FindIndex(ex.Current())] += 1
            ex.Next()
    return all(say[i] == 2 for i in range(1, m.Extent() + 1)
               if not BRep_Tool.Degenerated_s(TopoDS.Edge_s(m.FindKey(i))))


def bbox_mm(shapes):
    b = Bnd_Box()
    for s in shapes:
        BRepBndLib.AddOptimal_s(s, b, False, False)
    if b.IsVoid():
        return {'min': None, 'max': None, 'size_mm': None, 'diagonal_mm': 0.0}
    v = b.Get()
    boy = [v[i + 3] - v[i] for i in range(3)]
    return {'min': [round(q, 4) for q in v[:3]],
            'max': [round(q, 4) for q in v[3:]],
            'size_mm': [round(q, 4) for q in boy],
            'diagonal_mm': round(math.dist(v[:3], v[3:]), 4)}


# --- küçük vektör işleri (numpy'siz; yüz başına birkaç çağrı) ---------------
def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _sub3(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _unit(a):
    n = math.sqrt(_dot(a, a))
    return (a[0] / n, a[1] / n, a[2] / n) if n > 1e-14 else (0., 0., 0.)


def _deg(a, b):
    return math.degrees(math.acos(max(-1.0, min(1.0, _dot(a, b)))))


def _xyz(p):
    return (p.X(), p.Y(), p.Z())


class SolidGraph:
    """Katının yüz-kenar çizgesi: tür, eksen, dış normal, komşuluk açısı."""

    REVOLVED = ('Cylinder', 'Cone', 'Torus', 'SurfaceOfRevolution')

    def __init__(self, solid):
        _load_ocp()
        self.solid = solid
        self.faces = [TopoDS.Face_s(f) for f in _sub(solid, TopAbs_FACE)]
        self.f = [self._face(f) for f in self.faces]
        self._edges()
        self.axis = self._main_axis()
        if self.axis:
            for f in self.f:
                f['coax'] = bool(f['axis']) and self._same_axis(
                    f['axis'], self.axis) or (
                    f['type'] == 'Plane' and abs(_dot(
                        f['normal'], self.axis[1])) > 1 - 1e-9)
        else:
            for f in self.f:
                f['coax'] = False

    def _normal(self, ad, ters, u, v):
        p, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()
        ad.D1(u, v, p, du, dv)
        n = _unit(_cross(_xyz(du), _xyz(dv)))
        return _xyz(p), (tuple(-q for q in n) if ters else n)

    def _face(self, face):
        ad = BRepAdaptor_Surface(face)
        tur = str(ad.GetType()).split('_')[-1]
        tur = {'BSplineSurface': 'BSpline', 'BezierSurface': 'BSpline'}.get(
            tur, tur)
        g = GProp_GProps()
        BRepGProp.SurfaceProperties_s(face, g)
        lim = BRepTools.UVBounds_s(face)
        ters = face.Orientation() == TopAbs_REVERSED
        um, vm = (lim[0] + lim[1]) / 2, (lim[2] + lim[3]) / 2
        p, n = self._normal(ad, ters, um, vm)
        f = {'type': tur, 'area': g.Mass(), 'c': _xyz(g.CentreOfMass()),
             'uv': lim, 'ad': ad, 'ters': ters, 'pm': p, 'normal': n,
             'axis': None, 'r': None, 'r2': None, 'inner': None}
        if tur == 'Cylinder':
            s = ad.Cylinder()
            f['axis'], f['r'] = self._ax(s.Axis()), s.Radius()
        elif tur == 'Cone':
            s = ad.Cone()
            f['axis'], f['half'] = self._ax(s.Axis()), abs(s.SemiAngle())
        elif tur == 'Torus':
            s = ad.Torus()
            f['axis'] = self._ax(s.Axis())
            f['r'], f['r2'] = s.MajorRadius(), s.MinorRadius()
        elif tur == 'SurfaceOfRevolution':
            f['axis'] = self._ax(ad.AxeOfRevolution())
        if f['axis'] and tur in ('Cylinder', 'Cone', 'SurfaceOfRevolution'):
            # Malzeme eksenden uzakta mı (delik/iç yüz)?
            o, d = f['axis']
            w = _sub3(p, o)
            rad = _sub3(w, tuple(_dot(w, d) * q for q in d))
            f['inner'] = _dot(rad, n) < 0
        elif tur == 'Torus':
            o, d = f['axis']
            w = _sub3(p, o)
            rad = _unit(_sub3(w, tuple(_dot(w, d) * q for q in d)))
            mrk = tuple(o[i] + f['r'] * rad[i] for i in range(3))
            f['inner'] = _dot(_sub3(p, mrk), n) < 0
        return f

    @staticmethod
    def _ax(a):
        return _xyz(a.Location()), _unit(_xyz(a.Direction()))

    @staticmethod
    def _same_axis(a, b):
        if abs(_dot(a[1], b[1])) < 1 - RULES['axis_tol_dir']:
            return False
        w = _sub3(a[0], b[0])
        k = _dot(w, b[1])
        return math.dist(w, tuple(k * q for q in b[1])) < RULES['axis_tol_mm']

    def _edges(self):
        m = TopTools_IndexedMapOfShape()
        TopExp.MapShapes_s(self.solid, TopAbs_EDGE, m)
        self.edges = [TopoDS.Edge_s(m.FindKey(i))
                      for i in range(1, m.Extent() + 1)]
        kul = defaultdict(list)
        for i, face in enumerate(self.faces):
            ex = TopExp_Explorer(face, TopAbs_EDGE)
            while ex.More():
                e = TopoDS.Edge_s(ex.Current())
                ex.Next()
                if BRep_Tool.Degenerated_s(e):
                    continue
                k = m.FindIndex(e) - 1
                c2 = BRepAdaptor_Curve2d(e, face)
                t = c2.FirstParameter() + 0.4871 * (
                    c2.LastParameter() - c2.FirstParameter())
                uv = c2.Value(t)
                _p, n = self._normal(self.f[i]['ad'], self.f[i]['ters'],
                                     uv.X(), uv.Y())
                c3 = BRepAdaptor_Curve(e)
                q, dq = gp_Pnt(), gp_Vec()
                c3.D1(t, q, dq)
                tan = _unit(_xyz(dq))
                if e.Orientation() == TopAbs_REVERSED:
                    tan = tuple(-a for a in tan)
                kul[k].append((i, n, _cross(n, tan), _xyz(q), c3))
        self.adj = defaultdict(list)
        self.e = {}
        for k, u in kul.items():
            if len(u) != 2:
                continue
            (a, na, da, p, c3), (b, nb, _db, _p, _c) = u
            tur = str(c3.GetType()).split('_')[-1]
            r = c3.Circle().Radius() if tur == 'Circle' else None
            aci = _deg(na, nb)
            s = _dot(nb, da)
            sinif = 'smooth' if aci < RULES['smooth_deg'] else (
                'concave' if s > 0 else 'convex')
            self.e[k] = {'kind': sinif, 'deg': aci, 'curve': tur, 'r': r,
                         'p': p, 'faces': (a, b), 'len': None, 'seam': a == b,
                         'c3': c3}
            if a != b:
                self.adj[a].append((b, sinif, aci, k))
                self.adj[b].append((a, sinif, aci, k))

    def edge_length(self, k):
        e = self.e[k]
        if e['len'] is None:
            g = GProp_GProps()
            BRepGProp.LinearProperties_s(self.edges[k], g)
            e['len'] = g.Mass()
        return e['len']

    def _main_axis(self):
        gr = []
        for f in self.f:
            if f['axis'] is None:
                continue
            for q in gr:
                if self._same_axis(f['axis'], q[0]):
                    q[1] += f['area']
                    q[2] |= not f['inner']
                    break
            else:
                gr.append([f['axis'], f['area'], not f['inner']])
        # Ana eksen dış (dışbükey) dönel yüz ister: altı delikli düz plakada
        # deliklerden biri ana eksen sayılmaz. Tek eksenli gövde (somun) hariç.
        dis = [q for q in gr if q[2]]
        self.outer_axis = bool(dis)
        if dis:
            return max(dis, key=lambda q: q[1])[0]
        return gr[0][0] if len(gr) == 1 else None

    # --- eksenel konum yardımcıları ---
    def along(self, p, axis=None):
        o, d = axis or self.axis
        return _dot(_sub3(p, o), d)

    def polar(self, p):
        """``(x, R, açı°)``: ana eksene göre."""
        o, d = self.axis
        w = _sub3(p, o)
        x = _dot(w, d)
        rad = _sub3(w, tuple(x * q for q in d))
        e1, e2 = _frame(d)
        return x, math.sqrt(_dot(rad, rad)), math.degrees(
            math.atan2(_dot(rad, e2), _dot(rad, e1)))

    def meridian(self, i, v):
        """Eşeksenli dönel yüzün V'deki ``(x, r, nx, nr)`` noktası."""
        f = self.f[i]
        p, n = self._normal(f['ad'], f['ters'],
                            (f['uv'][0] + f['uv'][1]) / 2, v)
        o, d = self.axis
        w = _sub3(p, o)
        x = _dot(w, d)
        rad = _unit(_sub3(w, tuple(x * q for q in d)))
        return x, _dot(w, rad), _dot(n, d), _dot(n, rad)


def _frame(d):
    """Eksene dik, belirlenimci iki birim vektör."""
    a = (0., 1., 0.) if abs(d[1]) < 0.9 else (0., 0., 1.)
    e2 = _unit(_cross(d, a))
    return _cross(e2, d), e2


# ---------------------------------------------------------------------------
# Sezgiler (tek katı)
# ---------------------------------------------------------------------------
def find_holes(g):
    """``(delikler, merkez delikler)``. Eş eksenli, uç uca silindirler tek
    delik sayılır (havşa, kademe); ayrı duvarlardaki delikler ayrıdır."""
    gr = []
    for i, f in enumerate(g.f):
        if f['type'] != 'Cylinder' or not f['inner']:
            continue
        for q in gr:
            if g._same_axis(f['axis'], q['axis']):
                q['i'].append(i)
                break
        else:
            gr.append({'axis': f['axis'], 'i': [i]})
    delik, merkez = [], []
    for q in gr:
        o, d = q['axis']
        silindir = defaultdict(list)
        for i in q['i']:
            silindir[round(g.f[i]['r'], 5)].append(i)
        parca = []
        for r, idx in silindir.items():
            ar = []
            for i in idx:
                f = g.f[i]
                a0 = _dot(_sub3(f['axis'][0], o), d)
                s = 1.0 if _dot(f['axis'][1], d) > 0 else -1.0
                u = sorted((a0 + s * f['uv'][2], a0 + s * f['uv'][3]))
                ar.append([u[0], u[1], f['area'], [i]])
            ar.sort()
            bir = [ar[0]]
            for a in ar[1:]:
                if a[0] <= bir[-1][1] + 1e-3:
                    bir[-1][1] = max(bir[-1][1], a[1])
                    bir[-1][2] += a[2]
                    bir[-1][3] += a[3]
                else:
                    bir.append(a)
            for a, b, alan, ii in bir:
                if b - a > 1e-6 and alan / (2 * math.pi * r * (b - a)) >= \
                        RULES['hole_min_cover']:
                    parca.append((a, b, r, ii))
        parca.sort()
        yigin = []
        for a, b, r, ii in parca:
            if yigin and a <= yigin[-1]['b'] + 1e-3 + 2 * abs(
                    r - yigin[-1]['r'][-1]):
                yigin[-1]['b'] = max(b, yigin[-1]['b'])
                yigin[-1]['r'].append(r)
                yigin[-1]['i'] += ii
            else:
                yigin.append({'a': a, 'b': b, 'r': [r], 'i': list(ii)})
        for y in yigin:
            orta = (y['a'] + y['b']) / 2
            kayit = {'d_mm': 2 * min(y['r']), 'steps': len(set(y['r'])),
                     'depth_mm': y['b'] - y['a'], 'dir': d,
                     'mid': tuple(o[k] + orta * d[k] for k in range(3)),
                     'faces': y['i']}
            (merkez if g.outer_axis and g._same_axis(q['axis'], g.axis)
             else delik).append(kayit)
    return delik, merkez


def _chain(items, key, tol):
    """Sıralı değerleri ``tol``dan büyük boşluklarda böler."""
    items = sorted(items, key=key)
    out = []
    for q in items:
        if out and key(q) - key(out[-1][-1]) <= tol:
            out[-1].append(q)
        else:
            out.append([q])
    return out


def _split(items, keys):
    gr = [items]
    for key, tol in keys:
        gr = [h for q in gr for h in _chain(q, key, tol)]
    return gr


def _equal_spacing(acilar, n=None):
    n = n or len(acilar)
    a = sorted(q % 360.0 for q in acilar)
    fark = [(a[(i + 1) % n] - a[i]) % 360.0 for i in range(n)]
    if n == 1:
        return False
    return max(abs(f - 360.0 / n) for f in fark) <= RULES['pattern_tol_deg']


def hole_patterns(g, delikler):
    """Aynı çaplı deliklerin çemberleri: ``n``, ``D_bc``, eşit aralık."""
    if not delikler:
        return []
    out = []
    t = RULES['pattern_tol_mm']
    if g.axis:
        nok = []
        for h in delikler:
            x, R, a = g.polar(h['mid'])
            nok.append({'h': h, 'x': x, 'R': R, 'a': a,
                        'e': abs(_dot(h['dir'], g.axis[1]))})
        for q in _split(nok, ((lambda s: s['h']['d_mm'], t),
                              (lambda s: s['e'], 1e-3), (lambda s: s['R'], t),
                              (lambda s: s['x'], t))):
            if len(q) < RULES['pattern_min'] or q[0]['R'] < 1e-3:
                continue
            acilar = [s['a'] for s in q]
            es = _equal_spacing(acilar)
            e = q[0]['e']
            out.append({'n': len(q), 'd_mm': round(q[0]['h']['d_mm'], 5),
                        'circle_d_mm': round(2 * sum(s['R'] for s in q)
                                             / len(q), 5),
                        'x_mm': round(q[0]['x'], 4), 'equal': es,
                        'direction': 'axial' if e > 1 - 1e-6 else
                        'radial' if e < 1e-6 else 'inclined',
                        'holes': [s['h'] for s in q]})
        return out
    # Ana ekseni olmayan katı (plaka): aynı yönlü deliklerin ortak çemberi.
    for q in _split([{'h': h} for h in delikler], (
            (lambda s: s['h']['d_mm'], t),
            (lambda s: abs(s['h']['dir'][0]), 1e-5),
            (lambda s: abs(s['h']['dir'][1]), 1e-5))):
        if len(q) < RULES['pattern_min']:
            continue
        d = q[0]['h']['dir']
        m = tuple(sum(s['h']['mid'][k] for s in q) / len(q) for k in range(3))
        e1, e2 = _frame(d)
        nok = [(_dot(_sub3(s['h']['mid'], m), e1),
                _dot(_sub3(s['h']['mid'], m), e2)) for s in q]
        R = [math.hypot(*p) for p in nok]
        if max(R) - min(R) > t or min(R) < 1e-3:
            continue
        out.append({'n': len(q), 'd_mm': round(q[0]['h']['d_mm'], 5),
                    'circle_d_mm': round(2 * sum(R) / len(R), 5),
                    'x_mm': None, 'direction': 'axial',
                    'equal': _equal_spacing(
                        [math.degrees(math.atan2(b, a)) for a, b in nok]),
                    'holes': [s['h'] for s in q]})
    return out


def find_chamfers(g):
    """Dar koni ya da dar düzlem, iki uzun yanı dışbükey ve eğik."""
    lo, hi = RULES['chamfer_deg']
    out = []
    for i, f in enumerate(g.f):
        yan = [(k, a) for _j, s, a, k in g.adj[i]
               if s == 'convex' and lo <= a <= hi]
        if len(yan) < 2:
            continue
        if f['type'] == 'Cone':
            w = abs(f['uv'][3] - f['uv'][2])
            boy = f['area'] / w if w > 1e-9 else 0.0
        elif f['type'] == 'Plane':
            boy = max(g.edge_length(k) for k, _a in yan)
            uzun = [k for k, _a in yan if g.edge_length(k) > 0.8 * boy]
            if len(uzun) < 2:
                continue
            w = f['area'] / boy
        else:
            continue
        if 1e-6 < w <= RULES['chamfer_max_mm'] and \
                boy / w >= RULES['chamfer_min_aspect']:
            out.append({'face': i, 'width_mm': round(w, 4),
                        'inner': bool(f['inner'])})
    return out


def find_fillets(g):
    """Teğet bağlanan küçük yarıçaplı kısmi silindir ya da torus."""
    out = []
    for i, f in enumerate(g.f):
        if f['type'] == 'Cylinder':
            r, donus = f['r'], math.degrees(f['uv'][1] - f['uv'][0])
        elif f['type'] == 'Torus':
            r, donus = f['r2'], math.degrees(f['uv'][3] - f['uv'][2])
        else:
            continue
        if r > RULES['fillet_max_r_mm'] or not \
                RULES['fillet_min_turn_deg'] <= donus <= 200.0:
            continue
        if sum(1 for _j, s, _a, _k in g.adj[i] if s == 'smooth') >= 2:
            out.append({'face': i, 'r_mm': round(r, 4),
                        'inner': bool(f['inner'])})
    return out


def find_grooves(g, yuvarlak=()):
    """Dikdörtgen kesitli halka oluk: dip + iki dik yan duvar.

    Dibin köşesi yuvarlatılmışsa yuvarlatmanın öbür yanındaki duvara bakılır."""
    if not g.axis:
        return []
    lo, hi = RULES['groove_wall_deg']
    fil = {q['face'] for q in yuvarlak}
    out = []
    for i, f in enumerate(g.f):
        if not f['coax'] or f['type'] not in ('Plane', 'Cylinder'):
            continue
        duvar = {}
        for j, s, a, k in g.adj[i]:
            if s == 'smooth' and j in fil and g.f[j]['inner']:
                for m, s2, _a2, _k2 in g.adj[j]:
                    if m != i and s2 == 'smooth' and g.f[m]['coax']:
                        duvar[m] = g.f[j]['r2'] or 0.0
            elif s == 'concave' and lo <= a <= hi and g.f[j]['coax']:
                duvar[j] = 0.0
        if len(duvar) != 2 or len({g.f[j]['type'] for j in duvar}) != 1:
            continue
        dt = 'Cylinder' if f['type'] == 'Plane' else 'Plane'
        if any(g.f[j]['type'] != dt for j in duvar):
            continue
        # Her duvarın dıştaki kenarı dışbükey ya da pahlı/yuvarlatılmış olmalı.
        derin, tamam = [], True
        for j, r in duvar.items():
            ox = [q for q in g.adj[j] if q[0] != i and q[1] == 'convex']
            tegs = [q for q in g.adj[j] if q[0] in fil
                    and not g.f[q[0]]['inner']]
            if not ox and not tegs:
                tamam = False
                break
            if dt == 'Cylinder':
                derin.append(g.f[j]['uv'][3] - g.f[j]['uv'][2] + r)
            else:
                R = [_circle_r(g, k) for _q, _s, _a, k in g.adj[j]]
                R = [q for q in R if q is not None]
                if len(R) < 2:
                    tamam = False
                    break
                derin.append(max(R) - min(R) + r)
        if not tamam:
            continue
        rf = max(duvar.values())
        if f['type'] == 'Plane':
            rr = sorted(g.f[j]['r'] for j in duvar)
            en = rr[1] - rr[0]
            x = g.along(f['pm'])
            nx = _dot(f['normal'], g.axis[1])
            kutu = {'x': sorted((x, x + nx * min(derin))), 'r': rr,
                    'on': 'face'}
        else:
            en = f['uv'][3] - f['uv'][2] + 2 * rf
            x = g.along(f['pm'])
            s = -1.0 if f['inner'] else 1.0
            kutu = {'x': [x - en / 2, x + en / 2],
                    'r': sorted((f['r'], f['r'] + s * min(derin))),
                    'on': 'bore' if f['inner'] else 'outside'}
        h = min(derin)
        if en <= RULES['groove_max_width_mm'] and h > 1e-3 and \
                en / h <= RULES['groove_max_aspect']:
            out.append({'width_mm': round(en, 4), 'depth_mm': round(h, 4),
                        **kutu})
    return out


def _circle_r(g, k):
    e = g.e[k]
    if e['curve'] != 'Circle':
        return None
    c = _xyz(e['c3'].Circle().Location())
    return e['r'] if g.polar(c)[1] < 1e-3 else None


def find_channels(g):
    """Eşit açılı, özdeş, iki içbükey yanlı dip yüzleri: kanal dizisi
    (uzun) ya da pencere dizisi (kısa)."""
    if not g.axis or len(g.f) < 3 * RULES['channel_min']:
        return []
    aday = []
    for i, f in enumerate(g.f):
        if f['coax'] and (f['type'] != 'Plane'
                          or g.polar(f['c'])[1] < 1e-3):
            continue
        if f['type'] == 'Cylinder' and f['inner'] and \
                f['uv'][1] - f['uv'][0] > 0.6 * 2 * math.pi:
            continue
        x, R, a = g.polar(f['c'])
        if R < 1e-3:
            continue
        aday.append({'i': i, 'x': x, 'R': R, 'a': a, 't': f['type'],
                     'la': math.log(max(f['area'], 1e-12))})
    out = []
    for tur in {q['t'] for q in aday}:
        for q in _split([s for s in aday if s['t'] == tur], (
                (lambda s: s['la'], 2e-3), (lambda s: s['x'], 0.02),
                (lambda s: s['R'], 0.02))):
            n = len(q)
            if n < RULES['channel_min'] or not _equal_spacing(
                    [s['a'] for s in q]):
                continue
            i = q[0]['i']
            f = g.f[i]
            yan = [(j, k) for j, s, _a, k in g.adj[i] if s == 'concave']
            cift = [(p, r) for a, p in enumerate(yan) for r in yan[a + 1:]
                    if _dot(g.f[p[0]]['normal'], g.f[r[0]]['normal']) < -0.7]
            if not cift:
                continue
            (_j1, k1), (_j2, k2) = max(cift, key=lambda c: g.edge_length(
                c[0][1]) + g.edge_length(c[1][1]))
            boy = (g.edge_length(k1) + g.edge_length(k2)) / 2
            en = f['area'] / boy if boy > 1e-9 else 0.0
            if en <= 1e-6:
                continue
            uzun = boy / en >= RULES['channel_min_aspect']
            ex = abs(_dot(f['normal'], g.axis[1]))
            out.append({'n': n, 'kind': 'channel' if uzun else 'window',
                        'width_mm': round(en, 4), 'length_mm': round(boy, 3),
                        'x_mm': round(q[0]['x'], 3),
                        'r_mm': round(q[0]['R'], 3),
                        'floor': 'axial' if ex > 0.9 else 'radial'})
    return out


def meridian_chains(g):
    """Aralarındaki açı küçük, eş eksenli dönel yüz zincirleri."""
    if not g.axis:
        return []
    def dar_duzlem(i, f):
        # Yayın ortasındaki dik şerit: iki yanı da küçük açıyla bağlanır.
        k = [a for _j, _s, a, _k in g.adj[i]]
        return f['type'] == 'Plane' and len(k) == 2 and \
            max(k) < RULES['facet_max_deg']
    # Kısmi dönel yüz (kanal dibi) zincire girmez.
    idx = [i for i, f in enumerate(g.f) if f['coax'] and (
        dar_duzlem(i, f) if f['type'] == 'Plane' else
        f['uv'][1] - f['uv'][0] > RULES['hole_min_cover'] * 2 * math.pi)]
    kok = {i: i for i in idx}

    def bul(i):
        while kok[i] != i:
            i = kok[i]
        return i
    ic = defaultdict(list)
    for i in idx:
        for j, _s, a, _k in g.adj[i]:
            if j in kok and j > i and a < RULES['facet_max_deg']:
                kok[bul(j)] = bul(i)
                ic[i].append(a)
    gr = defaultdict(list)
    for i in idx:
        gr[bul(i)].append(i)
    out = []
    for q in gr.values():
        nok, net = [], 0.0            # net: içbükey dönüş artı, dışbükey eksi
        for i in q:
            if g.f[i]['type'] == 'Plane':
                nx = _dot(g.f[i]['normal'], g.axis[1])
                nok += [(g.along(g.f[i]['pm']), R, nx, 0.0)
                        for *_, k in g.adj[i]
                        for R in [_circle_r(g, k)] if R is not None]
                continue
            v0, v1 = g.f[i]['uv'][2], g.f[i]['uv'][3]
            m = 1 if g.f[i]['type'] in ('Cylinder', 'Cone') else 12
            p = [g.meridian(i, v0 + (v1 - v0) * t / m) for t in range(m + 1)]
            nok += p
            for a, b in zip(p, p[1:]):
                aci = math.degrees(math.acos(max(-1, min(
                    1, a[2] * b[2] + a[3] * b[3]))))
                yon = (b[2] - a[2]) * (b[0] - a[0]) + \
                    (b[3] - a[3]) * (b[1] - a[1])
                net += aci if yon < 0 else -aci
        koni = [i for i in q if g.f[i]['type'] == 'Cone']
        ara = [a for i in q for a in ic[i]]
        # Çokgen zincirde bükülme yüzler arasındadır: kenarların işaretiyle.
        net += sum((a if t == 'concave' else -a) for i in q
                   for j, t, a, _k in g.adj[i]
                   if j > i and j in kok and t != 'smooth'
                   and a < RULES['facet_max_deg'])
        xs, rs = [p[0] for p in nok], [p[1] for p in nok]
        out.append({'faces': len(q), 'cones': len(koni),
                    'turn_deg': round(abs(net), 2), 'concave': net > 0,
                    'x': [min(xs), max(xs)], 'r': [min(rs), max(rs)],
                    'facet_deg': round(max([a for a in ara if a >= RULES[
                        'smooth_deg']], default=0.0), 2)})
    return out


def find_threads(g):
    """Helis kenarı: yarıçap sabit, açı eksenel konumla doğrusal."""
    if not g.axis:
        return 0
    say = 0
    for k, e in g.e.items():
        if e['curve'] in ('Line', 'Circle', 'Ellipse'):
            continue
        c = e['c3']
        a, b = c.FirstParameter(), c.LastParameter()
        p = [g.polar(_xyz(c.Value(a + (b - a) * i / 200))) for i in range(201)]
        R = [q[1] for q in p]
        if min(R) < 1e-6 or max(R) - min(R) > 1e-3 * max(R):
            continue
        top = 0.0
        fark = []
        for u, v in zip(p, p[1:]):
            d = (v[2] - u[2] + 180.0) % 360.0 - 180.0
            top += d
            fark.append((v[0] - u[0], d))
        if abs(top) < 360.0 * RULES['helix_min_turns']:
            continue
        egim = [dx / d for dx, d in fark if abs(d) > 1e-9]
        if egim and abs(egim[0]) > 1e-9 and \
                max(egim) - min(egim) < 1e-2 * abs(sum(egim) / len(egim)):
            say += 1
    return say


def classify_part(g, name):
    """``bolt`` | ``nut`` | ``washer`` | ``weld`` | ``seal`` | ``None``."""
    ad = (name or '').lower()
    if re.search(r'weld|kaynak', ad):
        return 'weld'
    if not g.axis:
        return None
    d = g.axis[1]
    yan = [(i, f) for i, f in enumerate(g.f) if f['type'] == 'Plane'
           and abs(_dot(f['normal'], d)) < 1e-6]
    if len(yan) == 6:
        R = [abs(_dot(_sub3(f['pm'], g.axis[0]), f['normal'])) for _i, f in yan]
        e1, e2 = _frame(d)
        ac = [math.degrees(math.atan2(_dot(f['normal'], e2),
                                      _dot(f['normal'], e1))) for _i, f in yan]
        if max(R) - min(R) < 1e-3 * max(R) and _equal_spacing(ac):
            ic = [f for f in g.f if f['type'] == 'Cylinder' and f['coax']]
            if any(f['inner'] for f in ic):
                return 'nut'
            if ic:
                return 'bolt'
    turler = Counter(f['type'] for f in g.f)
    if len(g.f) == 3 and all(f['coax'] for f in g.f) and turler['Cone'] >= 1:
        return 'weld'                 # üçgen kesitli halka kordon
    if len(g.f) == 1 and turler['Torus'] == 1:
        return 'seal'
    z = meridian_chains(g)
    if len(z) == 1 and z[0]['faces'] == len(g.f) and not z[0]['concave'] \
            and z[0]['turn_deg'] > 300:
        return 'seal'                 # çokgenle yazılmış halka
    if re.search(r'o-?ring|gasket|conta|(^|_)seal', ad):
        return 'seal'
    if turler == Counter({'Cylinder': 2, 'Plane': 2}) and \
            all(f['coax'] for f in g.f):
        r = sorted(f['r'] for f in g.f if f['type'] == 'Cylinder')
        h = abs(g.f[0]['uv'][3] - g.f[0]['uv'][2]) if \
            g.f[0]['type'] == 'Cylinder' else next(
                f['uv'][3] - f['uv'][2] for f in g.f
                if f['type'] == 'Cylinder')
        if re.search(r'washer|pul|rondela', ad) or (
                h < 0.2 * r[1] and r[1] < 30.0 and r[1] / r[0] > 1.5
                and re.search(r'washer|pul', ad)):
            return 'washer'
    return None


def sharp_internal_corners(g):
    """Keskin iç köşeler: ``turned`` (çember kenar, torna) ve ``milled``
    (öteki; frezeyle yarıçapsız çıkmaz)."""
    out = {'turned': 0, 'milled': 0, 'milled_length_mm': 0.0}
    for k, e in g.e.items():
        if e['kind'] != 'concave' or e['deg'] < RULES['sharp_deg']:
            continue
        if e['curve'] == 'Circle':
            out['turned'] += 1
        else:
            out['milled'] += 1
            out['milled_length_mm'] += g.edge_length(k)
    out['milled_length_mm'] = round(out['milled_length_mm'], 2)
    return out


def thinnest_wall(solid, samples=WALL_SAMPLES):
    """``(mm, nokta)``: iç normal boyunca karşı duvara en kısa uzaklık.

    Karşı yüz normalinin ters bakması istenir (>= 154°); köşe yakınındaki
    yandan çarpma et sayılmaz. Her yüzden en az bir örnek alınır."""
    import numpy as np
    from vtkmodules.util.numpy_support import (numpy_to_vtk,
                                               numpy_to_vtkIdTypeArray)
    from vtkmodules.vtkCommonCore import vtkIdList, vtkPoints
    from vtkmodules.vtkCommonDataModel import (vtkCellArray, vtkPolyData,
                                               vtkStaticCellLocator)
    v, t, yuz = tessellate(solid)
    if not len(t):
        return None
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    n = np.cross(b - a, c - a)
    alan = np.linalg.norm(n, axis=1)
    iyi = alan > 1e-10
    v3, t, yuz, n, alan = v, t[iyi], yuz[iyi], n[iyi], alan[iyi]
    n = n / alan[:, None]
    p = vtkPoints()
    p.SetData(numpy_to_vtk(v3.astype(float), deep=True))
    ca = vtkCellArray()
    ca.SetCells(len(t), numpy_to_vtkIdTypeArray(np.hstack(
        [np.full((len(t), 1), 3), t]).astype(np.int64).ravel(), deep=True))
    pd = vtkPolyData()
    pd.SetPoints(p)
    pd.SetPolys(ca)
    loc = vtkStaticCellLocator()
    loc.SetDataSet(pd)
    loc.BuildLocator()
    rng = np.random.default_rng(0)
    sec = set(rng.choice(len(t), size=min(samples, 4 * len(t)),
                         p=alan / alan.sum()).tolist())
    for y in np.unique(yuz):
        q = np.flatnonzero(yuz == y)
        sec.add(int(q[np.argmax(alan[q])]))
    sec = np.array(sorted(sec))
    w = rng.dirichlet((2, 2, 2), size=len(sec))
    P = (v3[t[sec]] * w[:, :, None]).sum(1)
    boy = float(np.linalg.norm(v3.max(0) - v3.min(0)))
    en, yer = None, None
    ids, hp = vtkIdList(), vtkPoints()
    for i, s in enumerate(sec):
        d = -n[s]
        a0 = P[i] + d * 1e-4
        # İlk kesişimleri sıralı al; kendi üçgeni ve bitişikler atlanır.
        loc.IntersectWithLine(a0, a0 + d * boy, 1e-9, hp, ids)
        for k in range(ids.GetNumberOfIds()):
            j = ids.GetId(k)
            if j == s:
                continue
            u = float(np.linalg.norm(np.array(hp.GetPoint(k)) - P[i]))
            if float(n[j] @ n[s]) < -0.9 and u > 1e-3 and \
                    (en is None or u < en):
                en, yer = u, P[i]
            break
    return None if en is None else (en, [round(float(q), 3) for q in yer])


def tessellate(shape, defl=WALL_MESH_DEFLECTION_MM, aci=WALL_MESH_ANGLE_RAD):
    """``(noktalar, üçgenler, üçgenin yüz sırası)``; dışa dönük yön."""
    import numpy as np
    _load_ocp()
    BRepMesh_IncrementalMesh(shape, defl, False, aci, False)
    V, T, Y = [], [], []
    k0 = 0
    for i, f in enumerate(_sub(shape, TopAbs_FACE)):
        f = TopoDS.Face_s(f)
        L = TopLoc_Location()
        tr = BRep_Tool.Triangulation_s(f, L)
        if tr is None:
            continue
        M = L.Transformation()
        n = tr.NbNodes()
        V += [_xyz(tr.Node(j).Transformed(M)) for j in range(1, n + 1)]
        ters = f.Orientation() == TopAbs_REVERSED
        for j in range(1, tr.NbTriangles() + 1):
            a, b, c = tr.Triangle(j).Get()
            T.append((k0 + a - 1, k0 + (c if ters else b) - 1,
                      k0 + (b if ters else c) - 1))
            Y.append(i)
        k0 += n
    return (np.array(V, float).reshape(-1, 3),
            np.array(T, np.int64).reshape(-1, 3), np.array(Y, int))


def analyse_solid(solid, name=None, walls=True):
    """Tek katının karne kaydı."""
    _load_ocp()
    kayit = {'name': name, 'volume_mm3': volume_mm3(solid),
             'valid': bool(BRepCheck_Analyzer(solid).IsValid()),
             'closed': is_closed(solid)}
    birlik = ShapeUpgrade_UnifySameDomain(solid, True, True, False)
    kayit['faces'] = len(_sub(solid, TopAbs_FACE))
    try:
        birlik.Build()
        s2 = _sub(birlik.Shape(), TopAbs_SOLID)
        g = SolidGraph(TopoDS.Solid_s(s2[0]) if len(s2) == 1 else solid)
    except Exception:                  # OCC istisnası: ham katıyla devam
        g = SolidGraph(solid)
    delik, merkez = find_holes(g)
    desen = hole_patterns(g, delik)
    yuv = find_fillets(g)
    kanal = find_channels(g)
    zincir = meridian_chains(g)
    kayit.update({
        'surfaces': dict(Counter(f['type'] for f in g.f)),
        'area_mm2': sum(f['area'] for f in g.f),
        'axis': g.axis, 'kind': classify_part(g, name),
        'holes': len(delik), 'hole_d_mm': dict(Counter(
            round(h['d_mm'], 3) for h in delik)),
        'counterbored': sum(h['steps'] > 1 for h in delik),
        'bores': [round(h['d_mm'], 3) for h in merkez],
        'patterns': [{k: v for k, v in p.items() if k != 'holes'}
                     for p in desen],
        'chamfers': find_chamfers(g), 'fillets': yuv,
        'grooves': find_grooves(g, yuv), 'channels': kanal,
        'threads': find_threads(g),
        'cavities': [q for q in zincir if q['concave']
                     and q['turn_deg'] >= RULES['cavity_turn_deg']
                     and q['r'][0] > 1e-3
                     and max(q['x'][1] - q['x'][0], q['r'][1] - q['r'][0])
                     >= RULES['cavity_min_mm']],
        'faceted_arcs': [q for q in zincir if q['facet_deg'] > 0
                         and q['cones'] >= RULES['facet_min_faces']],
        'sharp_internal': sharp_internal_corners(g)})
    kayit['_pattern_axes'] = [[(h['mid'], h['dir'], h['d_mm'])
                               for h in p['holes']] for p in desen]
    kayit['_shank'] = None
    if kayit['kind'] == 'bolt':
        govde = min((f for f in g.f if f['type'] == 'Cylinder' and f['coax']),
                    key=lambda f: f['r'])
        kayit['_shank'] = (g.axis, 2 * govde['r'])
    if walls and kayit['kind'] is None:
        try:
            w = thinnest_wall(solid)
        except ImportError as exc:     # vtk yok: ölçü boş, neden yazılı
            w, kayit['wall_note'] = None, f'not measured: {exc}'
        kayit['thinnest_wall_mm'] = None if w is None else round(w[0], 4)
        kayit['thinnest_wall_at'] = None if w is None else w[1]
    return kayit


# ---------------------------------------------------------------------------
# Montaj düzeyi
# ---------------------------------------------------------------------------
def mark_bolted(parcalar):
    """Delik çemberinden hangisinin içinde gerçekten cıvata var?"""
    govde = [p['_shank'] for p in parcalar if p['_shank']]
    for p in parcalar:
        for desen, delik in zip(p['patterns'], p['_pattern_axes']):
            dolu = 0
            for mid, d, cap in delik:
                for (o, e), shaft in govde:
                    if abs(_dot(d, e)) < 1 - 1e-6 or not \
                            0.7 * cap <= shaft <= cap * 1.001:
                        continue
                    w = _sub3(mid, o)
                    k = _dot(w, e)
                    if math.dist(w, tuple(k * q for q in e)) < 0.05 * cap:
                        dolu += 1
                        break
            desen['bolted'] = dolu


def mark_sealed(parcalar, kutular):
    """Oluğun içinde ayrı bir halka katı duruyor mu (conta)?"""
    for p in parcalar:
        for o in p['grooves']:
            o['filled'] = False
            if not p['axis']:
                continue
            for q, k in zip(parcalar, kutular):
                if q is p or not q['axis'] or q['kind'] in (
                        'bolt', 'nut', 'washer', 'weld') or k is None or not \
                        SolidGraph._same_axis(q['axis'], p['axis']):
                    continue
                x, r = k
                s = _dot(q['axis'][1], p['axis'][1])
                x0 = _dot(_sub3(q['axis'][0], p['axis'][0]), p['axis'][1])
                x = sorted((x0 + s * x[0], x0 + s * x[1]))
                if x[0] >= o['x'][0] - 1.0 and x[1] <= o['x'][1] + 1.0 and \
                        r[0] >= o['r'][0] - 1.0 and r[1] <= o['r'][1] + 1.0:
                    o['filled'] = True
                    break


def _ring_box(solid, axis):
    """Eş eksenli küçük halkanın ``(x aralığı, r aralığı)``; ağdan."""
    if axis is None:
        return None
    v, _t, _y = tessellate(solid, 0.1, 0.3)
    if not len(v):
        return None
    o, d = axis
    x, r = [], []
    for p in v.tolist():
        w = _sub3(p, o)
        k = _dot(w, d)
        x.append(k)
        r.append(math.dist(w, tuple(k * q for q in d)))
    return (min(x), max(x)), (min(r), max(r))


def _family(name):
    """``head_end_bolts_07`` -> ``head_end_bolts``."""
    return re.sub(r'([_\- #]\d+)+$', '', name) if name else None


def inventory(parcalar):
    """Ayrıntı envanteri (sayılar montajın bütünü için)."""
    def top(fn):
        return int(sum(fn(p) for p in parcalar))
    tur = Counter(p['kind'] for p in parcalar if p['kind'])
    kan = [q for p in parcalar for q in p['channels'] if q['kind'] == 'channel']
    return {
        'holes': top(lambda p: 0 if p['kind'] in ('nut', 'washer')
                     else p['holes']),
        'counterbored_holes': top(lambda p: p['counterbored']),
        'hole_circles': top(lambda p: len(p['patterns'])),
        'bolt_patterns': top(lambda p: sum(
            1 for q in p['patterns'] if q.get('bolted') == q['n'])),
        'chamfers': top(lambda p: len(p['chamfers'])),
        'fillets': top(lambda p: len(p['fillets'])),
        'threads': top(lambda p: p['threads']),
        'grooves': top(lambda p: len(p['grooves'])),
        'seal_grooves': top(lambda p: sum(
            1 for q in p['grooves'] if q.get('filled'))),
        'channel_count': max([q['n'] for q in kan], default=0),
        'window_arrays': top(lambda p: sum(
            1 for q in p['channels'] if q['kind'] == 'window')),
        'manifold_cavities': top(lambda p: len(p['cavities'])),
        'welds': tur['weld'], 'bolts': tur['bolt'], 'nuts': tur['nut'],
        'washers': tur['washer'], 'seals': tur['seal'],
        'faceted_arcs': top(lambda p: len(p['faceted_arcs'])),
        'faceted_strips': top(lambda p: sum(
            q['cones'] for q in p['faceted_arcs'])),
    }


def fabrication(parcalar):
    """En ince et, en küçük delik, keskin iç köşeler + kaynaklı uyarılar."""
    et = sorted(((p['thinnest_wall_mm'], p['name']) for p in parcalar
                 if p.get('thinnest_wall_mm')), key=lambda q: q[0])
    delik = sorted(((d, p['name']) for p in parcalar if p['kind'] is None
                    for d in [float(q) for q in p['hole_d_mm']]
                    + p['bores']), key=lambda q: q[0])
    uyari = []

    def bak(deger, anahtar, kod):
        sinir, kaynak = FAB_LIMITS[anahtar]
        if deger and deger[0] < sinir:
            uyari.append({'code': kod, 'part': deger[1],
                          'value_mm': deger[0], 'limit_mm': round(sinir, 4),
                          'source': kaynak})
            return True
        return False
    if delik and not bak(delik[0], 'smallest_hole_abs_mm', 'hole_below_limit'):
        bak(delik[0], 'smallest_hole_mm', 'hole_plugging')
    if et:
        bak(et[0], 'thinnest_wall_mm', 'wall_too_thin')
    koseli = [{'part': p['name'], **p['sharp_internal']} for p in parcalar
              if p['kind'] is None and p['sharp_internal']['milled']]
    return {
        'wall_note': next((p['wall_note'] for p in parcalar
                           if p.get('wall_note')), None),
        'thinnest_walls': [{'mm': a, 'part': b} for a, b in et[:8]],
        'smallest_holes': [{'mm': a, 'part': b} for a, b in delik[:5]],
        'sharp_internal_turned': sum(
            p['sharp_internal']['turned'] for p in parcalar),
        'sharp_internal_milled': sum(
            p['sharp_internal']['milled'] for p in parcalar),
        'sharp_milled_parts': sorted(
            koseli, key=lambda q: -q['milled'])[:8],
        'warnings': uyari, 'limits': {k: {'mm': round(v[0], 4),
                                          'source': v[1]}
                                      for k, v in FAB_LIMITS.items()}}


def analyse_file(path, walls=True):
    """İşçinin gövdesi: bütün karne (süreç içinde; test de çağırır)."""
    birim, yaprak = read_document(path)
    katilar = [y for y in yaprak if y['solid'] is not None]
    parcalar, kutular, es = [], [], {}
    for y in katilar:
        # Aynı ailenin özdeş üyesi (cıvata 02..16) yeniden çözülmez: konumu
        # dışında her şeyi aynıdır. Özdeşlik yüz sayısı + hacim + alanla.
        fam = _family(y['name'])
        p = GProp_GProps()
        BRepGProp.VolumeProperties_s(y['solid'], p)
        imza = (fam, len(_sub(y['solid'], TopAbs_FACE)),
                round(abs(p.Mass()), 3)) if fam and fam != y['name'] else None
        k = None
        if imza in es and es[imza]['kind'] in ('nut', 'washer'):
            k = dict(es[imza], name=y['name'],
                     valid=bool(BRepCheck_Analyzer(y['solid']).IsValid()),
                     closed=is_closed(y['solid']), axis=None)
        if k is None:
            k = analyse_solid(y['solid'], y['name'], walls)
            if imza:
                es[imza] = k
        k['path'] = [q or '' for q in y['path']]
        parcalar.append(k)
        kucuk = k['axis'] and k['kind'] not in ('bolt', 'nut', 'washer',
                                                'weld') and k['faces'] < 80
        kutular.append(_ring_box(y['solid'], k['axis']) if kucuk else None)
    mark_bolted(parcalar)
    mark_sealed(parcalar, kutular)
    yuzey = Counter()
    for p in parcalar:
        yuzey.update(p['surfaces'])
    alan = sum(p['area_mm2'] for p in parcalar)
    env = inventory(parcalar)
    ayrinti = sum(env[k] for k in (
        'holes', 'chamfers', 'fillets', 'threads', 'grooves',
        'manifold_cavities', 'welds', 'bolts', 'nuts', 'washers', 'seals'
    )) + sum(q['n'] for p in parcalar for q in p['channels'])
    out = {
        'units': {'length': birim, 'is_mm': birim in (
            ['millimetre'], ['MILLIMETRE'], ['mm'], ['millimeter'])},
        'tree': {'depth': max([len(y['path']) for y in yaprak], default=0),
                 'leaves': len(katilar),
                 'without_solid': len(yaprak) - len(katilar),
                 'unnamed': sum(not y['name'] for y in yaprak),
                 'families': len({_family(y['name']) for y in katilar}),
                 'groups': dict(Counter(
                     (y['path'][-1] if y['path'] else None) or '(kök)'
                     for y in katilar))},
        'validity': {'invalid': [p['name'] for p in parcalar
                                 if not p['valid']],
                     'open': [p['name'] for p in parcalar
                              if not p['closed']]},
        'bbox': bbox_mm([y['solid'] for y in katilar]),
        'surfaces': dict(yuzey), 'area_mm2': round(alan, 2),
        'volume_mm3': sum(p['volume_mm3'] for p in parcalar),
        'inventory': env,
        'density': {'features': int(ayrinti),
                    'per_part': round(ayrinti / max(len(parcalar), 1), 2),
                    'per_100cm2': round(ayrinti / max(alan / 1e4, 1e-9), 2)},
        'fabrication': fabrication(parcalar),
        'parts': [{k: v for k, v in p.items() if not k.startswith('_')}
                  for p in parcalar]}
    return out


# ---------------------------------------------------------------------------
# İnsan okuru: markdown
# ---------------------------------------------------------------------------
INVENTORY_TEXT = {
    'holes': ('Delik', 'Holes'),
    'counterbored_holes': ('Kademeli ya da havşalı delik',
                           'Stepped or counterbored holes'),
    'hole_circles': ('Delik çemberi', 'Hole circles'),
    'bolt_patterns': ('İçinde cıvata olan çember', 'Bolted circles'),
    'chamfers': ('Pah', 'Chamfers'),
    'fillets': ('Yuvarlatma', 'Fillets'),
    'threads': ('Gerçek diş (helis)', 'Modelled threads (helix)'),
    'grooves': ('Halka oluk', 'Ring grooves'),
    'seal_grooves': ('İçinde conta olan oluk', 'Grooves with a seal'),
    'channel_count': ('Soğutma kanalı sayısı', 'Cooling channel count'),
    'window_arrays': ('Pencere dizisi', 'Window arrays'),
    'manifold_cavities': ('Manifold boşluğu', 'Manifold cavities'),
    'welds': ('Kaynak kordonu', 'Weld beads'),
    'bolts': ('Cıvata', 'Bolts'), 'nuts': ('Somun', 'Nuts'),
    'washers': ('Pul', 'Washers'), 'seals': ('Conta halkası', 'Seal rings'),
    'faceted_arcs': ('Çokgenle yazılmış yay', 'Arcs written as polygons'),
    'faceted_strips': ('O yayların koni şerit sayısı',
                       'Cone strips in those arcs'),
}


def to_markdown(k):
    s = [f"# STEP karnesi: {k['file']}", '']
    if k['status'] != 'ok':
        return '\n'.join(s + [f"Durum: **{k['status']}** — {k['reason']}", ''])
    s += [f"- Birim: {', '.join(k['units']['length'])}; "
          f"sürüm: {k['header']['ap']} ({k['header']['schema_raw']})",
          f"- Ağaç: {k['tree']['leaves']} katı, {k['tree']['families']} ayrı "
          f"parça, derinlik {k['tree']['depth']}, adsız {k['tree']['unnamed']}",
          f"- Geçersiz katı: {len(k['validity']['invalid'])}; kapalı olmayan: "
          f"{len(k['validity']['open'])}",
          f"- Kutu: {k['bbox']['size_mm']} mm; hacim "
          f"{k['volume_mm3']:.1f} mm³",
          f"- İşaretler: {', '.join(q['code'] for q in k['flags']) or 'yok'}",
          '', '| Ayrıntı | Sayı |', '|---|---|']
    s += [f'| {INVENTORY_TEXT[a][0]} | {b} |'
          for a, b in k['inventory'].items()]
    fb = k['fabrication']
    s += ['', '## İmalat ölçüleri', '',
          '- En ince etler: ' + ', '.join(
              f"{q['part']} {q['mm']:.2f} mm" for q in fb['thinnest_walls'][:4]),
          '- En küçük delikler: ' + ', '.join(
              f"{q['part']} {q['mm']:.2f} mm" for q in fb['smallest_holes'][:3]),
          f"- Keskin iç köşe: {fb['sharp_internal_turned']} torna, "
          f"{fb['sharp_internal_milled']} freze"]
    s += [f"- Uyarı: {u['code']} ({u['part']}, {u['value_mm']} mm < "
          f"{u['limit_mm']} mm; {u['source']})" for u in fb['warnings']]
    return '\n'.join(s) + '\n'


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('files', nargs='*')
    ap.add_argument('--out', default='.')
    ap.add_argument('--timeout', type=float, default=DEFAULT_TIMEOUT_S)
    ap.add_argument('--max-mb', type=float, default=DEFAULT_MAX_MB)
    ap.add_argument('--no-walls', action='store_true')
    ap.add_argument('--worker', help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if a.worker:
        print('KARNE ' + json.dumps(analyse_file(a.worker, not a.no_walls)))
        return 0
    os.makedirs(a.out, exist_ok=True)
    kotu = 0
    for f in a.files:
        k = karne(f, a.timeout, a.max_mb, not a.no_walls)
        kok = os.path.join(a.out, os.path.splitext(os.path.basename(f))[0])
        with open(kok + '.karne.json', 'w', encoding='utf-8') as h:
            json.dump(k, h, ensure_ascii=False, indent=1)
        with open(kok + '.karne.md', 'w', encoding='utf-8') as h:
            h.write(to_markdown(k))
        kotu += k['status'] != 'ok'
        print(f, k['status'], k.get('reason') or '', k['elapsed_s'], 's')
    return 1 if kotu else 0


if __name__ == '__main__':
    sys.exit(main())
