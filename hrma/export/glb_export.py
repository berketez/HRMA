"""Tam motor montajının GLB'si: ekrandaki 3B model = indirilen STEP.

CV-7 (A4 SAHNE, 23 Ara 2026). STEP'e yazılan katıların KENDİSİ üçgenlenir;
sahne için ayrı bir geometri kurulmaz. Yapraklar STEP'teki adlarıyla
(``assembly_solids.node_names``), kök STEP'in kök adıyla yazılır.

Birim ve eksen
--------------
glTF 2.0 uzunluğu metredir (Khronos glTF 2.0, 3.4 "Coordinate System and
Units"). Kök düğüm ``scale = 0.001`` taşır; altındaki bütün sayılar mm'dir.
X ekseni motor ekseni, x = 0 enjektör yüzü, +X nozul çıkışıdır (STEP ile
aynı). ``asset.extras`` imzaları, birimi, ekseni ve üçgen sayısını taşır.

Üçgenleme
---------
Sapma ayarları GÖRÜNÜM ayarıdır; hiçbir ölçü üçgenden okunmaz. Normaller
yüzeyin kendi normalidir (``BRepLib_ToolTriangulatedShape``), bu yüzden
silindir düz faset göstermez. Üçgen bütçesi aşılırsa ağ bir kademe
kabalaştırılıp yeniden kurulur; seçilen kademe dosyada yazar.
Üçgenleme katıların KOPYASINDA yapılır: özgün şekle ağ yapışırsa sonraki
kutu ve çakışma hesapları onu kullanabilir.

Keskin kenarlar ayrı ``LINES`` ilkelidir: B-rep kenarlarından, iki yüzün
normali ``SHARP_EDGE_DEG``den çok ayrılıyorsa. Dikiş ve teğet kenar çizilmez.
"""

import json
import math
import struct

GLB_SCHEMA = 'hrma.engine_glb/1'
SCENE_SCHEMA = 'hrma.engine_scene/1'
#: glTF metre ister; düğümler mm'dir.
MM_TO_M = 0.001
#: Toplam üçgen üst sınırı (yerleşimler ayrı sayılır).
TRIANGLE_BUDGET = 1_500_000
#: Kademeler: (büyük parçada açı [rad], standart parçada açı [rad], kiriş
#: sapması / parça yarıçapı). 0,09 rad ~ tam turda 70 dilim.
MESH_LEVELS = ((0.09, 0.2, 1.0e-3), (0.14, 0.3, 2.0e-3), (0.22, 0.4, 4.0e-3),
               (0.35, 0.5, 8.0e-3),
               # Yalnız ek gruplar bu kadar kabalaşır: uzay motorunun yakıt
               # türbini iki diskte 406 kanat taşır (24 Ara 2026).
               (0.7, 0.8, 2.0e-2))
#: Kiriş sapmasının sınırları [mm].
MIN_DEFLECTION_MM, MAX_DEFLECTION_MM = 0.02, 0.6
#: Körük dalgasının ekran hassasiyeti: 0,45 mm'lik dalga duvarında 20 µm
#: kiriş sapması tek körüğü 60 bin üçgene çıkarıyordu (ölçüldü, 23 Ara 2026).
FOLD_ANGLE_RAD, FOLD_DEFLECTION_MM = 0.7, 0.15
#: Tek parçada bundan çok üçgen varsa daha ince kademe önden kurulmaz.
PREPARED_TRIANGLES_MAX = 200_000
#: Keskin kenar eşiği [derece].
SHARP_EDGE_DEG = 20.0

_FLOAT, _UINT = 5126, 5125
_ARRAY, _ELEMENT = 34962, 34963
_TRIANGLES, _LINES = 4, 1


class GlbError(ValueError):
    """Adlı ret; ``code`` makine kodudur."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------------------
# Üçgenleme
# ---------------------------------------------------------------------------
def _clean_copy(shape):
    """Aynı geometri, yeni topoloji: ağ özgün şekle yapışmaz."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    return BRepBuilderAPI_Copy(shape, False, False).Shape()


def tessellate_solid(solid, angle_rad, deflection_mm):
    """``(P, N, T, E)``: köşe [mm], birim normal, üçgen, keskin kenar çifti.

    Köşeler yüz başınadır: komşu iki yüz aynı noktayı kendi normaliyle taşır
    (keskin kenar keskin kalır)."""
    import numpy as np
    from OCP.BRep import BRep_Tool
    from OCP.BRepLib import BRepLib_ToolTriangulatedShape
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import (TopAbs_EDGE, TopAbs_FACE, TopAbs_Orientation)
    from OCP.TopExp import TopExp
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS
    from OCP.TopTools import (TopTools_IndexedDataMapOfShapeListOfShape,
                              TopTools_IndexedMapOfShape)
    sekil = _clean_copy(getattr(solid, 'wrapped', solid))
    BRepMesh_IncrementalMesh(sekil, deflection_mm, False, angle_rad, False)
    yuzler = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(sekil, TopAbs_FACE, yuzler)
    P, N, T, yuz = [], [], [], {}
    taban = 0
    for i in range(1, yuzler.Extent() + 1):
        f = TopoDS.Face_s(yuzler.FindKey(i))
        yer = TopLoc_Location()
        ucg = BRep_Tool.Triangulation_s(f, yer)
        if ucg is None:
            raise GlbError('face_not_meshed',
                           f'face {i} of a solid could not be meshed')
        BRepLib_ToolTriangulatedShape.ComputeNormals_s(f, ucg)
        ters = f.Orientation() == TopAbs_Orientation.TopAbs_REVERSED
        n = ucg.NbNodes()
        p = np.empty((n, 3))
        q = np.empty((n, 3))
        for k in range(1, n + 1):
            a = ucg.Node(k)
            b = ucg.Normal(k)
            p[k - 1] = a.X(), a.Y(), a.Z()
            q[k - 1] = b.X(), b.Y(), b.Z()
        if not yer.IsIdentity():
            tr = yer.Transformation()
            M = np.array([[tr.Value(r, c) for c in range(1, 5)]
                          for r in range(1, 4)])
            p = p @ M[:, :3].T + M[:, 3]
            q = q @ M[:, :3].T
        if ters:
            q = -q
        t = np.array([ucg.Triangle(k).Get()
                      for k in range(1, ucg.NbTriangles() + 1)],
                     dtype=np.int64) - 1
        if ters:
            t = t[:, [0, 2, 1]]
        P.append(p)
        N.append(q)
        T.append(t + taban)
        yuz[i] = (p, q, ucg, yer)
        taban += n
    kenar = []
    harita = TopTools_IndexedDataMapOfShapeListOfShape()
    TopExp.MapShapesAndAncestors_s(sekil, TopAbs_EDGE, TopAbs_FACE, harita)
    esik = math.cos(math.radians(SHARP_EDGE_DEG))
    for i in range(1, harita.Extent() + 1):
        e = TopoDS.Edge_s(harita.FindKey(i))
        if BRep_Tool.Degenerated_s(e):
            continue
        liste = harita.FindFromIndex(i)
        # First/Last: listeyi Python'da gezmek kenar başına ~10 ms sürüyor
        # (yineleme sonu bir C++ istisnasıdır; ölçüm: 187 yüzde 4,7 s).
        if liste.Extent() != 2:
            continue
        komsu = (yuzler.FindIndex(liste.First()),
                 yuzler.FindIndex(liste.Last()))
        if komsu[0] == komsu[1]:        # dikiş kenarı
            continue
        uc = []
        for k in komsu:
            p, q, ucg, yer = yuz[k]
            cok = BRep_Tool.PolygonOnTriangulation_s(e, ucg, yer)
            if cok is None:
                break
            uc.append((p, q, [cok.Node(j) - 1
                              for j in range(1, cok.NbNodes() + 1)]))
        if len(uc) != 2 or len(uc[0][2]) != len(uc[1][2]):
            continue
        (p, q, a), (_p2, q2, b) = uc
        orta = len(a) // 2
        if float(np.dot(_unit(q[a[orta]]), _unit(q2[b[orta]]))) > esik:
            continue
        kenar.extend(np.stack([p[a[:-1]], p[a[1:]]], axis=1))
    P, N, T = np.concatenate(P), np.concatenate(N), np.concatenate(T)
    boy = np.linalg.norm(N, axis=1)
    N = _repair_normals(P, N, T, boy)
    E = (np.array(kenar).reshape(-1, 3) if kenar else np.empty((0, 3)))
    return P, N, T, E


def _unit(v):
    import numpy as np
    n = float(np.linalg.norm(v))
    return v / n if n > 0.0 else v


def _repair_normals(P, N, T, boy):
    """Yüzeyin tekil noktasında (koni tepesi, kubbe kutbu) normal tanımsızdır;
    orada komşu üçgenlerin alan ağırlıklı normali kullanılır."""
    import numpy as np
    kotu = ~(boy > 0.5)
    N = N / np.where(kotu, 1.0, boy)[:, None]
    if kotu.any():
        a, b, c = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
        yuz = np.cross(b - a, c - a)
        top = np.zeros_like(P)
        for k in range(3):
            np.add.at(top, T[:, k], yuz)
        n = np.linalg.norm(top, axis=1)
        n[n == 0.0] = 1.0
        N[kotu] = (top / n[:, None])[kotu]
    return N


def mesh_volume_mm3(P, T):
    """Kapalı ağın hacmi (ıraksama teoremi)."""
    import numpy as np
    a, b, c = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
    return float(np.einsum('ij,ij->i', a, np.cross(b, c)).sum() / 6.0)


def open_edge_count(P, T, tol_mm=1e-5):
    """Tek üçgene ait kenar sayısı; köşeler konumdan kaynaştırılır. 0 = kapalı.
    """
    import numpy as np
    _u, k = np.unique(np.round(P / tol_mm).astype(np.int64), axis=0,
                      return_inverse=True)
    t = k.reshape(-1)[T]
    t = t[(t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 2] != t[:, 0])]
    e = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
    w = np.sign(e[:, 1] - e[:, 0])
    e = np.sort(e, axis=1)
    _u, ters = np.unique(e, axis=0, return_inverse=True)
    # yönlü sayım: her kenar iki yönde eşit sayıda geçilmeli
    return int(np.count_nonzero(np.bincount(ters.reshape(-1), weights=w)))


def _mesh_groups(m, katilar):
    """Aynı katının öteleme kopyaları tek ağ paylaşır.

    ``[(katı, [(yaprak sırası, (dx, dy, dz)), ...]), ...]``"""
    if not m.instances or m.placed is not None:
        return [(k, [(i, None)]) for i, k in enumerate(katilar)]
    ornek = {}
    for n, i in enumerate(m.instances):
        if i.direction not in ornek:
            ornek[i.direction] = (i, katilar[n], [])
        j, _k, yer = ornek[i.direction]
        yer.append((n, (i.x_ref - j.x_ref, i.yz[0] - j.yz[0],
                        i.yz[1] - j.yz[1])))
    return [(k, yer) for _j, k, yer in ornek.values()]


def _tolerances(m, kademe):
    ana, std, oran = MESH_LEVELS[kademe]
    r = getattr(m, 'mesh_r', None)      # ek parça: kendi yarı boyu
    if r is None:
        r = (max(s.r_out for i in m.instances for s in i.stack)
             if m.instances and m.placed is None else m.r_max)
    aci = std if m.family is not None or hasattr(m, 'mesh_r') and \
        m.cls == 'fastener' else ana
    if getattr(m, 'folded', False):     # körük: yüzlerce küçük torus
        return max(aci, FOLD_ANGLE_RAD), FOLD_DEFLECTION_MM
    return aci, min(MAX_DEFLECTION_MM, max(MIN_DEFLECTION_MM, oran * r))


#: Serbest yüzlü ek katıda ağ açık kalırsa denenecek hassasiyet çarpanları.
CLOSE_FACTORS = (1.0, 0.5, 0.7, 0.25, 0.35, 0.125)


def tessellate_closed(solid, aci, sapma):
    """``tessellate_solid`` + kapalılık denetimi: kaba hassasiyette OCC, dar
    B-spline yüzünde (salyangoz dili) komşusuyla dikişi tutmayan ağ üretir ya
    da yüzü hiç ağlamaz. Kapanan ilk ağ alınır; hiçbiri kapanmazsa en az açık
    kenarlısı döner ve açık kenar sayısı raporda görünür."""
    en, hata = None, None
    for c in CLOSE_FACTORS:
        try:
            q = tessellate_solid(solid, aci * c, sapma * c)
        except GlbError as exc:
            hata = exc
            continue
        acik = open_edge_count(q[0], q[2])
        if en is None or acik < en[1]:
            en = (q, acik)
        if not acik:
            break
    if en is None:
        raise hata
    return en


def _solid_mesh(m, kati, aci, sapma):
    """Katının ağı ve açık kenar sayısı; yan süreçte kurulmuşsa oradan."""
    hazir = getattr(kati, 'prepared_meshes', None) or {}
    if (aci, sapma) in hazir:
        return hazir[aci, sapma]
    if hasattr(m, 'mesh_r'):                    # ek parça: serbest yüzler
        return tessellate_closed(kati, aci, sapma)
    return tessellate_solid(kati, aci, sapma), 0


def prepare_meshes(m, kati, levels):
    """``{(açı, sapma): (ağ, açık kenar)}`` istenen kademelerde. Yan süreç
    bunu katıyla birlikte döndürür (``cad_workers``)."""
    out = {}
    for kademe in levels:
        aci, sapma = _tolerances(m, kademe)
        ag = out[aci, sapma] = _solid_mesh(m, kati, aci, sapma)
        if len(ag[0][2]) > PREPARED_TRIANGLES_MAX:
            break                       # daha incesi bütçeye sığmaz
    return out


def _shared_meshes(m, katilar, aci, sapma, bellek):
    """Yerleşimleri geometri paylaşan ek parçanın ağları: ``[(P, N, T, E,
    [(yaprak sırası, öteleme), ...]), ...]`` ve en kötü açık kenar sayısı.

    Üçgenleme paylaşılan geometri ve hassasiyet başına BİR kezdir; aynı
    dönmedeki yerleşimler tek ağın ötelenmişidir (parçalar arasında da: aynı
    boy pul 24 ayrı parçada geçer). Dönmesi farklı olana döndürülmüş kopya."""
    import numpy as np
    kume, acik = {}, 0
    for i, kati in enumerate(katilar):
        tr = kati.wrapped.Location().Transformation()
        M = np.array([[tr.Value(r, c) for c in range(1, 5)]
                      for r in range(1, 4)])
        R, t = M[:, :3], M[:, 3]
        ornek = (bellek['dizin'].key(kati), aci, sapma)
        if ornek not in bellek:
            from hrma.export.shared_solids import instance_of
            k = instance_of(kati)
            # Bağlantı elemanı ve gövde analitik yüzlüdür; pompanın serbest
            # yüzleri kapalılık denetiminden geçer.
            bellek[ornek] = (tessellate_solid(k, aci, sapma), 0) \
                if m.mesh_key else tessellate_closed(k, aci, sapma)
        (P, N, T, E), a = bellek[ornek]
        acik = max(acik, a)
        yon = (*ornek, tuple(np.round(R, 12).ravel() + 0.0))
        if yon not in bellek:
            bellek[yon] = (P @ R.T, N @ R.T, T, E @ R.T)
        kume.setdefault(yon, []).append((i, tuple(t)))
    return [(*bellek[y], yer) for y, yer in kume.items()], acik


def tessellate_assembly(models, solids, budget=TRIANGLE_BUDGET, base=None):
    """``(ağlar, rapor)``. ``ağlar``: ``{kimlik: [(P, N, T, E, yerleşimler),
    ...]}``.

    ``base``: önceki aşamanın ``(ağlar, rapor)``u; oradaki parçaların ağı
    yeniden kurulmaz, yalnız yenilere ``budget`` uygulanır ve rapor ikisini
    toplar (``added_level``)."""
    if base is not None:
        yeni = {i: m for i, m in models.items() if i not in base[0]}
        if not yeni:
            return base
        aglar, r = tessellate_assembly(yeni, solids, budget)
        return {**base[0], **aglar}, dict(
            base[1], triangles=base[1]['triangles'] + r['triangles'],
            added_level=r['level'], **({'open_meshes': dict(
                base[1].get('open_meshes') or {}, **r['open_meshes'])}
                if 'open_meshes' in r else {}))
    from hrma.export.shared_solids import ShapeIndex
    bellek, dizin = {}, ShapeIndex()

    def kur(kademe, sinir):
        """Bir kademenin ağları; toplam sınırı aşınca ``None``."""
        aglar, toplam, acik_ag = {}, 0, {}
        yerel = bellek.setdefault(kademe, {'dizin': dizin})
        for m in models.values():
            aci, sapma = _tolerances(m, kademe)
            liste = []
            if getattr(m, 'mesh_key', None) or (    # ek parça
                    hasattr(m, 'mesh_r') and len(solids[m.id]) > 1):
                liste, acik = _shared_meshes(m, solids[m.id], aci, sapma,
                                             yerel)
                if acik:
                    acik_ag[m.name] = acik
                toplam += sum(len(q[2]) * len(q[4]) for q in liste)
            else:
                for kati, yer in _mesh_groups(m, solids[m.id]):
                    (P, N, T, E), acik = _solid_mesh(m, kati, aci, sapma)
                    if acik:
                        acik_ag[m.name] = acik
                    liste.append((P, N, T, E, yer))
                    toplam += len(T) * len(yer)
            aglar[m.id] = liste
            if toplam > sinir:
                return None
        return aglar, {'level': kademe, 'triangles': toplam,
                       'angle_rad': MESH_LEVELS[kademe][0],
                       'fastener_angle_rad': MESH_LEVELS[kademe][1],
                       **({'open_meshes': acik_ag} if acik_ag else {})}
    # Seçilen kademe her iki yönde aynıdır: bütçeye sığan en incesi. Ek
    # gruplarda (yüzlerce cıvata, serbest kanat yüzü) kabadan inceye gidilir:
    # inceden başlamak üç kademeyi boşa kuruyordu (ölçüldü: 41,6 s).
    kademeler = range(len(MESH_LEVELS))
    if all(hasattr(m, 'mesh_r') for m in models.values()):
        # En kabadan üçgen sayısı kestirilir (silindirde açıyla, küre ve
        # torusta karesiyle artar) ve sığacağı kesin görünen en ince kademeye
        # atlanır. Seçilen yine sığan en incesidir; yalnız aradaki kademeler
        # boşa kurulmaz.
        denenen = {}

        def dene(kademe):
            if kademe not in denenen:
                denenen[kademe] = kur(kademe, budget)
            return denenen[kademe]
        secilen, k = dene(kademeler[-1]), kademeler[-1]
        while secilen is not None and k > 0:
            sigan = [q for q in range(k) if secilen[1]['triangles'] * max(
                (MESH_LEVELS[k][i] / MESH_LEVELS[q][i]) ** 2
                for i in (0, 1)) <= budget]
            hedef = sigan[0] if sigan else k - 1
            r = dene(hedef)
            if r is None:           # kestirim tutmadı: aradaki en incesi
                secilen = next((q for q in map(dene, range(hedef + 1, k))
                                if q is not None), secilen)
                break
            secilen, k = r, hedef
        if secilen is not None:
            return secilen
    else:
        for kademe in kademeler:
            r = kur(kademe, budget)
            if r is not None:
                return r
    raise GlbError('triangle_budget_exceeded',
                   f'the assembly needs more than {budget} triangles even at '
                   'the coarsest level')


# ---------------------------------------------------------------------------
# GLB yazımı
# ---------------------------------------------------------------------------
class _Buffer:
    def __init__(self):
        self.parca, self.boy = [], 0
        self.views, self.accessors = [], []

    def ekle(self, dizi, hedef, tip, bilesen, sinir=False):
        veri = dizi.tobytes()
        self.views.append({'buffer': 0, 'byteOffset': self.boy,
                           'byteLength': len(veri), 'target': hedef})
        a = {'bufferView': len(self.views) - 1, 'componentType': bilesen,
             'count': len(dizi), 'type': tip}
        if sinir:
            a['min'] = [float(v) for v in dizi.min(axis=0)]
            a['max'] = [float(v) for v in dizi.max(axis=0)]
        self.accessors.append(a)
        self.parca.append(veri)
        self.boy += len(veri)       # bütün bileşenler 4 bayt: hizalı
        return len(self.accessors) - 1


def _linear(hexa):
    """sRGB onaltılık -> doğrusal RGB (glTF ``baseColorFactor``)."""
    c = [int(hexa[i:i + 2], 16) / 255.0 for i in (1, 3, 5)]
    return [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
            for v in c]


#: Metal görünen sınıflar (yalnız GLB'nin kendi malzemesi; sahne malzemeyi
#: parça kaydından seçer).
_METAL = ('pressure_boundary', 'structural', 'fastener', 'flow_path')


def write_glb(models, aglar, rapor, path, motor_type, geometry_signature,
              plan_signature, chambers=1):
    """GLB dosyasını yazar; döner özet."""
    from hrma.export.assembly_solids import assembly_root_name, node_names
    from hrma.export.export_workspace import atomic_write
    from hrma.export.motor_assembly import ROLE_COLORS
    b = _Buffer()
    dugum, ag, malzeme, gruplar = [], [], [], {}
    malz_no, yazili = {}, {}
    for m in models.values():
        kayit = m.record
        rol = kayit['role']
        renk = kayit['color'] if hasattr(m, 'solid_names') else \
            ROLE_COLORS[rol]
        mkey = (rol, m.cls in _METAL, renk)
        if mkey not in malz_no:
            malz_no[mkey] = len(malzeme)
            malzeme.append({'name': rol, 'pbrMetallicRoughness': {
                'baseColorFactor': _linear(renk) + [1.0],
                'metallicFactor': 0.9 if mkey[1] else 0.0,
                'roughnessFactor': 0.38 if mkey[1] else 0.7}})
        adlar = node_names(m)
        cocuk = gruplar.setdefault(kayit.get('group') or 'other', [])
        for n, (P, N, T, E, yer) in enumerate(aglar[m.id]):
            # Aynı ağı paylaşan parçalar aynı tamponu okur.
            if id(P) not in yazili:
                yazili[id(P)] = (
                    b.ekle(P.astype('<f4'), _ARRAY, 'VEC3', _FLOAT, True),
                    b.ekle(N.astype('<f4'), _ARRAY, 'VEC3', _FLOAT),
                    b.ekle(T.reshape(-1).astype('<u4'), _ELEMENT, 'SCALAR',
                           _UINT),
                    b.ekle(E.astype('<f4'), _ARRAY, 'VEC3', _FLOAT, True)
                    if len(E) else None)
            p_no, n_no, t_no, e_no = yazili[id(P)]
            ilkel = [{'attributes': {'POSITION': p_no, 'NORMAL': n_no},
                      'indices': t_no, 'material': malz_no[mkey],
                      'mode': _TRIANGLES}]
            if e_no is not None:
                ilkel.append({'attributes': {'POSITION': e_no},
                              'material': malz_no[mkey], 'mode': _LINES})
            ag.append({'name': m.name if not n else f'{m.name}_{n + 1}',
                       'primitives': ilkel})
            for sira, ote in yer:
                d = {'name': adlar[sira], 'mesh': len(ag) - 1,
                     'extras': {'part_id': m.id, 'part': m.name,
                                'instance': sira + 1}}
                if ote is not None and any(abs(v) > 0.0 for v in ote):
                    d['translation'] = [float(v) for v in ote]
                dugum.append(d)
                cocuk.append(len(dugum) - 1)
    yaprak = len(dugum)
    ust = []
    for g in sorted(gruplar):
        dugum.append({'name': g, 'children': gruplar[g]})
        ust.append(len(dugum) - 1)
    # Kök adı STEP'in kök adıdır (build_assembly_compound).
    kok = assembly_root_name(motor_type, geometry_signature, chambers)
    dugum.append({'name': kok, 'children': ust,
                  'scale': [MM_TO_M, MM_TO_M, MM_TO_M]})
    ek = {'schema': GLB_SCHEMA, 'motor_type': motor_type,
          'plan_signature': plan_signature,
          'geometry_signature': geometry_signature,
          'unit': 'mm (root node scale 0.001 converts to the glTF metre)',
          'axis': '+X: injector face (x = 0) to nozzle exit',
          'solids': yaprak, 'mesh': rapor}
    belge = {
        'asset': {'version': '2.0', 'generator': 'HRMA', 'extras': ek},
        'scene': 0, 'scenes': [{'name': kok, 'nodes': [len(dugum) - 1]}],
        'nodes': dugum, 'meshes': ag, 'materials': malzeme,
        'accessors': b.accessors, 'bufferViews': b.views,
        'buffers': [{'byteLength': b.boy}]}
    j = json.dumps(belge, separators=(',', ':'), allow_nan=False).encode()
    j += b' ' * (-len(j) % 4)
    toplam = 12 + 8 + len(j) + 8 + b.boy
    if toplam > 0xffffffff:
        raise GlbError('glb_too_large', 'the GLB passes 4 GiB')
    veri = b''.join([struct.pack('<4sII', b'glTF', 2, toplam),
                     struct.pack('<I4s', len(j), b'JSON'), j,
                     struct.pack('<I4s', b.boy, b'BIN\0')] + b.parca)
    atomic_write(str(path), veri)
    return {'bytes': toplam, 'solids': yaprak, 'root': kok, **rapor}


def read_glb(path):
    """``(JSON belgesi, düğüm listesi)``; düğüm: ad, parça, P, N, T, E (mm,
    yerleşimi uygulanmış). Yazan koddan bağımsız denetim için."""
    import numpy as np
    with open(path, 'rb') as f:
        veri = f.read()
    imza, surum, boy = struct.unpack_from('<4sII', veri, 0)
    if imza != b'glTF' or surum != 2 or boy != len(veri):
        raise GlbError('not_a_glb', 'the file is not a glTF 2.0 binary')
    n, tip = struct.unpack_from('<I4s', veri, 12)
    if tip != b'JSON':
        raise GlbError('not_a_glb', 'the first chunk is not JSON')
    d = json.loads(veri[20:20 + n])
    bas = 20 + n + 8

    def oku(i):
        a = d['accessors'][i]
        v = d['bufferViews'][a['bufferView']]
        k = {'SCALAR': 1, 'VEC3': 3}[a['type']]
        x = np.frombuffer(veri, {_FLOAT: '<f4', _UINT: '<u4'}[
            a['componentType']], a['count'] * k, bas + v['byteOffset'])
        return x.reshape(-1, 3) if k == 3 else x
    out = []
    for q in d['nodes']:
        if 'mesh' not in q:
            continue
        o = np.array(q.get('translation', (0.0, 0.0, 0.0)))
        k = {'name': q['name'], 'part_id': q['extras']['part_id'],
             'E': np.empty((0, 3))}
        for p in d['meshes'][q['mesh']]['primitives']:
            x = oku(p['attributes']['POSITION']) + o
            if p['mode'] == _LINES:
                k['E'] = x
            else:
                k.update(P=x, N=oku(p['attributes']['NORMAL']),
                         T=oku(p['indices']).reshape(-1, 3).astype(np.int64))
        out.append(k)
    return d, out


# ---------------------------------------------------------------------------
# Sahne kaydı: ağacın, seçili parçanın ve montaj adımlarının verisi
# ---------------------------------------------------------------------------
def _text(v):
    return v if isinstance(v, str) and v else None


def _thread(m):
    """Cıvatanın dişi (ISO 261 hatve, ISO 4014 diş boyu; ``fastener_tables``).

    Katıda diş ÇİZİLMEZ (STEP ile aynı düz gövde); ekran bunu yalnız ışıkla
    gösterir. Tabloda olmayan boyda ``None``."""
    from hrma.data.fastener_tables import THREAD_PITCH_MM, thread_length_mm
    if m.family != 'hex_bolt':
        return None
    d, L = m.std['d_mm'], m.std['length_mm']
    boy = f'M{d:g}'
    if boy not in THREAD_PITCH_MM:
        return None
    boydan = str(m.record['geometry'].get('standard', '')).endswith('4017')
    return {'nominal_diameter_mm': d, 'pitch_mm': THREAD_PITCH_MM[boy],
            'length_mm': L if boydan else min(
                L, thread_length_mm(boy, L))}


def _part_row(m, mass, satir):
    from hrma.export.assembly_bom import standard_designation
    from hrma.export.assembly_solids import node_names
    if hasattr(m, 'mesh_r'):            # ek parça: kaynağı işlev olabilir
        from hrma.export.assembly_feed import dimension_rows
    else:
        from hrma.export.bom_export import dimension_rows
    p = m.record
    mal = p.get('material') if isinstance(p.get('material'), dict) else {}
    k = mass['parts'][m.id]
    x0, x1 = m.x_range
    # Yoğunluk bulunamadıysa nedeni ``density_source``dadır.
    return {
        'id': m.id, 'name': m.name, 'group': p.get('group'),
        'role': p.get('role'), 'class': m.cls, 'family': m.family,
        'kind': m.kind, 'nodes': node_names(m), 'count': m.count,
        'material': {'key': mal.get('key'),
                     'name': _text(mal.get('name'))
                     or _text(mal.get('compound')),
                     'field': _text(mal.get('field'))},
        'density_kg_m3': k['density_kg_m3'],
        'density_source': (k.get('density_source') or {}).get('field'),
        'volume_mm3': k['volume_mm3'], 'mass_kg': k['mass_kg'],
        'x_mm': [x0, x1], 'r_max_mm': m.r_max,
        'designation': standard_designation(m),
        'dims': dimension_rows(p),
        'features': (satir or {}).get('features') or [],
        'formed_in_place': bool(m.in_place),
        'welds': list(m.joins or m.welded_to),
        # Yerleşim merkezleri [y, z]: yandan takılan somunun yönü, cıvata no.
        'thread': _thread(m),
        'placements_yz_mm': [list(i.yz) for i in m.instances],
        'retention': [{k: r.get(k) for k in (
            'method', 'to', 'status', 'safety_factor', 'missing_inputs')}
            for r in p.get('retention') or ()],
        'seal': bool(m.is_seal),
        # Ek gruplar: dönen parça ve hangi gövdeyle hareket ettiği.
        **{k: p[k] for k in ('motion', 'rotating', 'unit_role')
           if k in p},
        # Montajın kendi yük denetimi (kubbe flanşı ⟷ itki çerçevesi).
        **({'load_check': p['load_check']} if p.get('load_check') else {})}


def scene_record(models, sequence, mates, mass, bom, seals, alignment,
                 motor_type, geometry_signature, plan_signature):
    """Arayüzün okuduğu montaj kaydı. Hesap YOKTUR: her alan montajın bir
    alanıdır (``assembly_sequence``, ``assembly_mates``, ``assembly_mass``,
    ``assembly_bom``)."""
    satir = {i: s for s in bom['rows'] for i in s['part_ids']}
    es = {}
    for e in mates['mates']:
        es[e['id']] = {k: e.get(k) for k in (
            'a', 'b', 'kind', 'gap_nominal_mm', 'in_contact')}
        g = e.get('fit') or {}
        if g:
            es[e['id']]['fit'] = {k: g.get(k) for k in (
                'class', 'min_diametral_clearance_mm',
                'max_diametral_clearance_mm', 'input_required')}
    return {
        'schema': SCENE_SCHEMA, 'motor_type': motor_type,
        'plan_signature': plan_signature,
        'geometry_signature': geometry_signature,
        'units': {'length': 'mm', 'volume': 'mm3', 'mass': 'kg',
                  'density': 'kg/m3', 'torque': 'N m'},
        'parts': [_part_row(m, mass, satir.get(m.id))
                  for m in models.values()],
        'sequence': sequence, 'mates': es,
        'seals': seals, 'threads': alignment.get('threads') or [],
        'mass': {'empty': mass['empty'], 'loaded': mass['loaded'],
                 'complete': mass['complete'],
                 'missing_inputs': mass['missing_inputs'],
                 **({'extra': mass['extra']} if 'extra' in mass else {})},
        'solid_count': bom['solid_count'],
        'missing': [n for n in bom['missing'] if n.get('reason_code')
                    not in ('not_applicable', 'superseded')]}


__all__ = ['GLB_SCHEMA', 'GlbError', 'MESH_LEVELS', 'SCENE_SCHEMA',
           'TRIANGLE_BUDGET', 'mesh_volume_mm3', 'open_edge_count',
           'read_glb', 'scene_record', 'tessellate_assembly',
           'tessellate_solid', 'write_glb']
