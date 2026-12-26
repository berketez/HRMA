"""STEP/OCC katısından tet10 ağ — gmsh köprüsü (F1d; V35 MONTAJ-TİTREŞİM).

İki yol; ikisi de AYNI STEP dosyasından (tek geometri kaynağı):

* ``mesh_step_solid`` — genel parça, 3B yönsüz (izotrop) tet10. Boyut alanı
  yerel et kalınlığından: yüzey örneğinden içeri atılan ışının karşı yüze
  uzaklığı t → h = t/n_through ([h_min, h_max] içinde). Et boyunca eleman
  sayısı ağ kurulduktan SONRA ışın boyunca sayılır.
* ``mesh_revolved`` — ince cidarlı dönel parçalar ve montajları. Yönsüz tet,
  2 mm et / 464 mm boy bir gövdede milyonlarca eleman ister; o yüzden STEP
  katıları bir yarım düzlemle kesilir, kesit(ler) gmsh ile üçgenlenir
  (parçalar arası kenar ORTAK → ağ uyumlu), üçgenler dönme ekseni (x)
  etrafında n_theta dilime süpürülür (kama → 3 tet, köşegen kuralı (x, r)
  sıralı düğüm numarasından → uyumlu ve kilitlenmesiz), orta düğümler yay üstündedir. Dönel olmayan
  katı REDDEDİLİR: Pappus hacmi 2π r̄ A ile OCC hacmi kıyaslanır; tek izinli
  fark adıyla ve ölçüsüyle beyan edilen dolu cıvata delikleridir.

Kapılar (fail-closed, adlı hata): parça adı bulunamadı/çoğul, dönel değil,
ağ hacmi ⟷ OCC hacmi > ``VOLUME_REL_TOL``, ölçekli Jacobi <
``MIN_SCALED_JACOBIAN``, yönsüz ağda gamma < ``MIN_GAMMA``, düğüm tavanı,
boş yüz seçicisi. Belirlenimcilik: gmsh tek iş parçacığı, sabit rastgele
tohum; aynı girdi → aynı düğüm/eleman dizisi (test iki ayrı süreçte bakar).

STEP birimi mm (HRMA CAD dışa aktarımı); ağ SI (m). Bağımlılık: gmsh 4.15
(GPL-2+; 3.1.0 kurulum paketinde vardır, ``packaging/kitaplik_yerlestir.py``).
"""

from __future__ import annotations

import ctypes
import math
import signal
from contextlib import contextmanager
from dataclasses import dataclass, field

import numpy as np

from hrma.fea3d.elements_tet10 import (GAUSS4_POINTS, GAUSS4_WEIGHTS,
                                       NODE_NATURAL_COORDS, jacobians,
                                       shape_functions)
from hrma.fea3d.mesh_primitives import (MeshLimitError, MeshPrimitiveError,
                                        Tet10Mesh)
from hrma.fea3d.surface import boundary_faces, face_node_ids
from hrma.mesh.topology import TET10_EDGES

__all__ = ['VOLUME_REL_TOL', 'MIN_SCALED_JACOBIAN', 'MIN_GAMMA',
           'GmshMeshError', 'MeshQualityError', 'NotRevolvedError',
           'VolumeDeviationError', 'FilledHoles', 'RevolvedMesh',
           'Grading', 'step_solids', 'mesh_step_solid', 'mesh_revolved',
           'scaled_jacobian', 'mesh_volumes']

MM = 1e-3
#: Ağ hacmi ⟷ OCC hacmi (kart ölçütü G4).
VOLUME_REL_TOL = 1e-3
#: min det J / maks det J (eleman içi, Gauss + düğüm noktaları): eğri
#: elemanın bozulması; düz kenarlı elemanda 1. (kart ölçütü G6)
MIN_SCALED_JACOBIAN = 0.1
#: gmsh gamma = iç küre / dış küre yarıçapı · 3 (düzgün tet 1); yalnız yönsüz.
MIN_GAMMA = 0.05
#: Kapı düşerse ağa uygulanan iyileştirme geçişi (gmsh ``Netgen``), en çok.
SLIVER_REPAIRS = 2
#: ``heal`` yolunda giderilen en uzun kenar [mm] (montaj toleransı 0,001'in on
#: katı; çizilen en kısa kenar 0,25 mm).
HEAL_TOL_MM = 0.01
#: Kesit sadeleştirme: CAD'in 0,7 mm'lik kırıkları bu payla birleştirilir;
#: hacim kapısı tutmazsa pay yarıya iner (en çok ``SIMPLIFY_TRIES`` kez).
SIMPLIFY_TOL_MM = 0.2
SIMPLIFY_TRIES = 8
#: Bu açıdan büyük kırılma köşedir, sadeleştirilmez [derece].
CORNER_ANGLE_DEG = 25.0
#: Eğri kesit kenarının örnekleme aralığı [mm] (sadeleştirmeden önce).
CURVE_SAMPLE_MM = 0.5
#: Kesit noktalarını birleştirme payı [mm].
POINT_MERGE_MM = 1e-3
#: OCC, eğrilerin uçlarını kendi toleransı içinde bitişik sayar; örneklenen
#: uçlar o kadar ayrı düşebilir (ÖLÇÜLDÜ, sıvı örneğin ceketi: 0,013 mm).
END_GAP_MM = 0.05
DEFAULT_MAX_NODES = 200_000
#: Et ölçümü ve sayımında ışın sayısı üst sınırı.
THICKNESS_SAMPLES = 3000
THROUGH_CHECK_SAMPLES = 300
GENERATOR_SOLID = 'hrma.fea3d.mesh_gmsh.mesh_step_solid'
GENERATOR_REVOLVED = 'hrma.fea3d.mesh_gmsh.mesh_revolved'


class GmshMeshError(MeshPrimitiveError):
    """gmsh ağı kurulamadı (adlı neden)."""


class MeshQualityError(GmshMeshError):
    """Eleman niteliği kapısı."""


class VolumeDeviationError(GmshMeshError):
    """Ağ hacmi OCC hacminden ayrılıyor."""


class NotRevolvedError(GmshMeshError):
    """Katı, x ekseni etrafında dönel değil."""


@dataclass(frozen=True)
class FilledHoles:
    """Dolu sayılan eksenel delikler (cıvata deliği cıvatayla dolu kabulü)."""
    count: int
    diameter_m: float
    length_m: float

    @property
    def volume_m3(self):
        return self.count * math.pi / 4 * self.diameter_m ** 2 * self.length_m


@dataclass(frozen=True)
class Grading:
    """İnce kabuğun eksenel boyu birleşim yakınında küçülür.

    h(x) = min(h_parça, ``h_junction_m`` + ``growth`` · |x − en yakın köşe|);
    köşe: parçanın kesit köşeleri ve komşu parçayla birleştiği yerler. İç ve
    dış çevre AYNI h(x)'i kullanır → karşılıklı düğümler hizalıdır.
    Gerekçe: silindir kabuğun kenar eğilmesi √(R t) mertebesinde söner; bu
    boydan uzun eleman kabuk modunu yüksek gösterir. ``scaled(r)`` ağ
    ailesinin bir sonraki üyesidir (h(x) her yerde r'ye bölünür)."""
    h_junction_m: float
    growth: float

    def __post_init__(self):
        if not (self.h_junction_m > 0 and self.growth > 0):
            raise GmshMeshError('Grading: h_junction_m, growth > 0 olmalı')

    def scaled(self, ratio):
        return Grading(self.h_junction_m / ratio, self.growth / ratio)


@dataclass(frozen=True)
class RevolvedMesh:
    """Süpürülmüş montaj ağı (uyumlu; parçalar ortak düğüm taşır).

    ``mesh.groups``: ``P_<parça>`` eleman grupları, ``ALL``. ``section``:
    (S, 2) (x, r) [m]; ``node_section`` düğümün kesit konumu (x, r) ve
    ``node_theta`` açısı [rad]; ``interfaces`` {(a, b): düğüm kümesi};
    ``span_quadrants`` 1 (çeyrek: 0…90°) ya da 4."""
    mesh: Tet10Mesh
    parts: tuple
    element_part: np.ndarray
    node_xr: np.ndarray
    node_theta: np.ndarray
    interfaces: dict
    span_quadrants: int
    volumes_m3: dict
    info: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------
# gmsh oturumu
# ---------------------------------------------------------------------------
def _keep_broken_pipe_ignored():
    """``gmsh.initialize`` SIGPIPE'ı varsayılana çevirir (ölçüldü, 4.x).

    Python onu yok sayar; varsayılana dönünce yanıt yazılırken kapanan ilk
    bağlantı BÜTÜN süreci sessizce öldürür (sunucu ya da sınama koşusu).
    C düzeyinde geri alınır: ``signal.signal`` yalnız ana iş parçacığında
    çalışır, ağ ise iş parçacığında kurulabilir. Windows'ta SIGPIPE yoktur.
    """
    if not hasattr(signal, 'SIGPIPE'):
        return
    libc = ctypes.CDLL(None)
    libc.signal.argtypes = [ctypes.c_int, ctypes.c_void_p]
    libc.signal.restype = ctypes.c_void_p
    libc.signal(int(signal.SIGPIPE), ctypes.c_void_p(1))        # SIG_IGN


@contextmanager
def _oturum():
    try:
        import gmsh
    except (ImportError, OSError) as exc:      # OSError: modül var, kitaplığı yüklenmedi
        raise GmshMeshError('gmsh kurulu değil ya da kitaplığı yüklenemedi — '
                            'STEP\'ten ağ kurulamaz (kaba ağa düşülmez)') from exc
    if gmsh.isInitialized():
        raise GmshMeshError('gmsh oturumu açık — iç içe kullanım yok')
    gmsh.initialize(interruptible=False)
    _keep_broken_pipe_ignored()
    try:
        for ad, v in (('General.Terminal', 0), ('General.NumThreads', 1),
                      ('Mesh.RandomSeed', 1), ('Geometry.OCCImportLabels', 1),
                      ('Mesh.MeshSizeFromPoints', 0),
                      ('Mesh.MeshSizeFromCurvature', 0)):
            gmsh.option.setNumber(ad, v)
        yield gmsh
    finally:
        gmsh.finalize()
        _keep_broken_pipe_ignored()


def _parca_adi(etiket):
    """Etiket yolunun son adı; OCC yazıcısının otomatik adı ad sayılmaz."""
    ad = etiket.split('/')[-1].strip()
    return '' if ad.startswith('Open CASCADE') else ad


def _yukle(gmsh, path):
    try:
        ds = gmsh.model.occ.importShapes(str(path))
    except Exception as exc:                                # noqa: BLE001
        raise GmshMeshError(f'STEP okunamadı: {exc}') from exc
    gmsh.model.occ.synchronize()
    out = {}
    for d, t in ds:
        if d == 3:
            ad = _parca_adi(gmsh.model.getEntityName(3, t)) or f'solid_{t}'
            out.setdefault(ad, []).append(t)
    if not out:
        raise GmshMeshError('STEP dosyasında katı yok')
    return out


def _tek(katilar, ad):
    t = katilar.get(ad)
    if t is None:
        raise GmshMeshError(f'{ad!r} parçası STEP dosyasında yok; var olanlar: '
                            f'{sorted(katilar)[:20]}')
    if len(t) != 1:
        raise GmshMeshError(f'{ad!r} adı {len(t)} katıda geçiyor — belirsiz')
    return t[0]


def step_solids(path) -> list:
    """STEP'teki katılar: ad, hacim [m³], sınır kutusu [m]."""
    with _oturum() as gmsh:
        out = []
        for ad, tags in _yukle(gmsh, path).items():
            for t in tags:
                b = gmsh.model.getBoundingBox(3, t)
                out.append({'name': ad,
                            'volume_m3': gmsh.model.occ.getMass(3, t) * MM**3,
                            'bbox_m': [v * MM for v in b]})
        return out


# ---------------------------------------------------------------------------
# Nitelik
# ---------------------------------------------------------------------------
_NOKTALAR = np.vstack([GAUSS4_POINTS, NODE_NATURAL_COORDS])


def scaled_jacobian(nodes, elems) -> np.ndarray:
    """min det J / maks det J (E,), Gauss + düğüm noktalarında (düz kenarda 1)."""
    X = np.asarray(nodes)[np.asarray(elems)]
    _, dN = shape_functions(_NOKTALAR)
    d = np.stack([jacobians(X, dN[p])[1] for p in range(len(_NOKTALAR))])
    enb = d.max(axis=0)
    return np.where(enb > 0, d.min(axis=0) / np.where(enb > 0, enb, 1), -1.0)


def mesh_volumes(nodes, elems) -> np.ndarray:
    """Eleman hacimleri (E,) [m³], 4 noktalı kural."""
    X = np.asarray(nodes)[np.asarray(elems)]
    _, dN = shape_functions(GAUSS4_POINTS)
    return sum(GAUSS4_WEIGHTS[g] * jacobians(X, dN[g])[1] for g in range(4))


def _nitelik_kapisi(nodes, elems):
    sj = scaled_jacobian(nodes, elems)
    if not sj.min() >= MIN_SCALED_JACOBIAN:
        k = int(np.count_nonzero(sj < MIN_SCALED_JACOBIAN))
        raise MeshQualityError(f'{k} elemanda ölçekli Jacobi < '
                               f'{MIN_SCALED_JACOBIAN} (en küçük '
                               f'{float(sj.min()):.3f})')
    return float(sj.min())


def _hacim_kapisi(ad, V_ag, V_ref):
    sapma = abs(V_ag / V_ref - 1.0)
    if not sapma <= VOLUME_REL_TOL:
        raise VolumeDeviationError(f'{ad}: ağ hacmi {V_ag:.6e} m³, beklenen '
                                   f'{V_ref:.6e} m³ (sapma {sapma:.2e} > '
                                   f'{VOLUME_REL_TOL:g})')
    return sapma


# ---------------------------------------------------------------------------
# Yol 1: genel katı, yönsüz tet10
# ---------------------------------------------------------------------------
def _isin_kalinligi(P, n, T):
    """(k,) noktadan ``-+n`` yönünde içeri ışın: karşı yüze uzaklık.

    İç yön: kendisi dışında TEK sayıda üçgen kesen yön (Jordan)."""
    A, e1, e2 = T[:, 0], T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]
    olcek = float(np.linalg.norm(np.ptp(T.reshape(-1, 3), axis=0)))
    t_en = np.full(len(P), np.inf)
    yon = np.zeros_like(P)
    for s in (1.0, -1.0):
        for i in range(0, len(P), 64):
            p, d = P[i:i + 64], s * n[i:i + 64]
            h = np.cross(d[:, None], e2[None])
            a = np.einsum('mk,pmk->pm', e1, h)
            with np.errstate(divide='ignore', invalid='ignore'):
                f = 1.0 / a
                q0 = p[:, None] - A[None]
                u = f * np.einsum('pmk,pmk->pm', q0, h)
                q = np.cross(q0, e1[None])
                v = f * np.einsum('pk,pmk->pm', d, q)
                t = f * np.einsum('mk,pmk->pm', e2, q)
                ok = (np.abs(a) > 0) & (u >= 0) & (v >= 0) & (u + v <= 1) & \
                    (t > 1e-7 * olcek)
            ic = np.count_nonzero(ok, axis=1) % 2 == 1
            tt = np.where(ok, t, np.inf).min(axis=1)
            sec = ic & (tt < t_en[i:i + 64])
            t_en[i:i + 64][sec] = tt[sec]
            yon[i:i + 64][sec] = d[sec]
    return t_en, yon


def _gamma(mdl):
    """Dört düğümlü elemanların gamma'sı (gmsh)."""
    return np.array(mdl.mesh.getElementQualities(
        mdl.mesh.getElementsByType(4)[0], 'gamma'))


def _yuzey_ucgenleri(gmsh):
    tags, xyz, _ = gmsh.model.mesh.getNodes()
    ters = np.full(int(tags.max()) + 1, -1)
    ters[tags.astype(int)] = np.arange(tags.size)
    X = xyz.reshape(-1, 3)
    _, et = gmsh.model.mesh.getElementsByType(2)
    return X[ters[et.astype(int).reshape(-1, 3)]]


def mesh_step_solid(path, part, *, h_max_m, h_min_m=None, n_through=2,
                    face_selectors=None, max_nodes=DEFAULT_MAX_NODES,
                    refine=None, heal=False) -> Tet10Mesh:
    """Tek STEP katısından yönsüz tet10 ağ.

    ``refine``: ``(noktalar (k, 3) [m], h [m], büyüme)`` ya da ``None``;
    noktaların yakınında boy h + büyüme · uzaklık ile sınırlanır (``h_min``in
    altına inebilir). ``None`` iken ağ eskisiyle aynıdır.
    ``heal``: ``HEAL_TOL_MM``den kısa kenar ve dar yüz ağdan önce giderilir,
    yüzeyler Delaunay ile üçgenlenir. Kesişim eğrilerinin son basamağı
    platforma göre değişir; oradan kalan kısa kenar her boyutta yassı eleman
    verir. Hacim ve nitelik kapıları iki yolda da aynıdır.

    ``face_selectors``: {grup adı: f(yüz bilgisi) → bool}; yüz bilgisi
    ``type`` (OCC türü), ``centroid_m``, ``area_m2``, ``bbox_m``. Her yüz
    ayrıca ``S_<sıra>`` grubunu alır (STEP yüz sırası; CAD değişmedikçe
    aynı). Gruplar: ``ALL`` (eleman), ``<ad>`` (yüz), ``N_<ad>`` (düğüm).
    """
    if not (h_max_m > 0 and (h_min_m is None or 0 < h_min_m <= h_max_m)):
        raise GmshMeshError('0 < h_min ≤ h_max olmalı')
    if isinstance(n_through, bool) or int(n_through) != n_through or \
            n_through < 1:
        raise GmshMeshError('n_through ≥ 1 tamsayı olmalı')
    hx = h_max_m / MM
    with _oturum() as gmsh:
        mdl, occ = gmsh.model, gmsh.model.occ
        kat = _yukle(gmsh, path)
        t0 = _tek(kat, part)
        diger = [(3, t) for v in kat.values() for t in v if t != t0]
        if diger:
            occ.remove(diger, recursive=True)
            occ.synchronize()
        V_occ = occ.getMass(3, t0) * MM ** 3
        if heal:
            yeni = [t for d, t in occ.healShapes(
                [(3, t0)], tolerance=HEAL_TOL_MM, sewFaces=False,
                makeSolids=False) if d == 3]
            if len(yeni) != 1:
                raise GmshMeshError(f'{part}: onarılan katı {len(yeni)} parça')
            occ.remove([q for q in occ.getEntities(3) if q[1] != yeni[0]],
                       recursive=True)
            occ.synchronize()
            t0 = yeni[0]
            gmsh.option.setNumber('Mesh.Algorithm', 5)           # Delaunay
        gmsh.option.setNumber('Mesh.MeshSizeMax', hx)
        gmsh.option.setNumber('Mesh.MeshSizeFromCurvature', 12)
        mdl.mesh.generate(2)
        T = _yuzey_ucgenleri(gmsh)
        adim = max(1, len(T) // THICKNESS_SAMPLES)
        orn = T[::adim]
        P = orn.mean(axis=1)
        nrm = np.cross(orn[:, 1] - orn[:, 0], orn[:, 2] - orn[:, 0])
        nrm /= np.linalg.norm(nrm, axis=1)[:, None]
        kal, yon = _isin_kalinligi(P, nrm, T)
        gecerli = np.isfinite(kal)
        if np.count_nonzero(gecerli) < 0.9 * len(P):
            raise GmshMeshError('et kalınlığı yüzeyin %10\'undan çoğunda '
                                'ölçülemedi (yüzey ağı kapalı değil mi?)')
        from scipy.spatial import cKDTree
        agac = cKDTree(P[gecerli])
        kg = kal[gecerli]
        h_alt = 0.0 if h_min_m is None else h_min_m / MM
        k = min(6, len(kg))
        if refine is not None:
            yer, h_yer, buyume = refine
            yakin = cKDTree(np.asarray(yer, dtype=float) / MM)

        def boyut(dim, tag, x, y, z, lc):
            _, idx = agac.query((x, y, z), k=k)
            # tet kenarı, et yönüne eğik durduğu için √(2/3) çarpanı: düzgün
            # tetin yüksekliği = kenar · √(2/3)
            h = float(np.clip(np.min(kg[idx]) / n_through, h_alt, hx))
            if refine is not None:
                h = min(h, h_yer / MM + buyume * yakin.query((x, y, z))[0])
            return h
        mdl.mesh.clear()
        gmsh.option.setNumber('Mesh.MeshSizeFromCurvature', 0)
        mdl.mesh.setSizeCallback(boyut)
        mdl.mesh.generate(3)
        mdl.mesh.removeSizeCallback()
        gamma, onarim = _gamma(mdl), 0
        # Yassı tet (dört köşesi neredeyse aynı düzlemde) boyutla değil
        # köşe bağlantısıyla ilgilidir; hangi boyutta çıktığı platforma göre
        # değişir (Linux'ta kubbe ağının altı boyutunun altısında çıktı).
        # Yalnız kapı düşerse yüz çevirme / düğüm taşıma koşulur: kapıdan
        # geçen ağ eskisiyle aynıdır, kapının eşiği değişmez.
        while onarim < SLIVER_REPAIRS and not gamma.min() >= MIN_GAMMA:
            mdl.mesh.optimize('Netgen')
            gamma, onarim = _gamma(mdl), onarim + 1
        mdl.mesh.setOrder(2)
        gmsh.option.setNumber('Mesh.HighOrderOptimize', 1)
        mdl.mesh.optimize('HighOrderElastic')
        tags, xyz, _ = mdl.mesh.getNodes()
        etag, en = mdl.mesh.getElementsByType(11)
        if etag.size == 0:
            raise GmshMeshError('gmsh hacim elemanı üretmedi')
        kul = np.unique(en.astype(np.int64))
        if kul.size > max_nodes:
            raise MeshLimitError(f'ağ {kul.size} düğüm — tavan {max_nodes}; '
                                 'h_max büyütün ya da dönel yol kullanın')
        ters = np.full(int(tags.max()) + 1, -1)
        ters[tags.astype(np.int64)] = np.arange(tags.size)
        X = xyz.reshape(-1, 3)[ters[kul]]
        yeni = np.full(int(tags.max()) + 1, -1)
        yeni[kul] = np.arange(kul.size)
        E = yeni[en.astype(np.int64)].reshape(-1, 10)
        # et boyunca eleman sayısı (ışın üstünde)
        ii = np.flatnonzero(gecerli)
        ii = ii[::max(1, ii.size // THROUGH_CHECK_SAMPLES)]
        say = []
        for i in ii:
            gor = set()
            for s in np.linspace(0.03, 0.97, 12):
                q = P[i] + s * kal[i] * yon[i]
                try:
                    gor.add(int(mdl.mesh.getElementByCoordinates(
                        *q, dim=3, strict=True)[0]))
                except Exception:                           # noqa: BLE001
                    pass    # eğri yüzeyde kiriş dışına düşen nokta
            say.append(len(gor))
        say = np.array(say)
        # yüz grupları: sınır yüzlerini CAD yüzeyine düğümle bağla
        by = boundary_faces(E)
        kose = np.sort(face_node_ids(E, by)[:, :3], axis=1)
        anah = {tuple(r): j for j, r in enumerate(kose.tolist())}
        gruplar = {'ALL': ('element', np.arange(len(E)))}
        yuzler = []
        for sira, (_, st) in enumerate(mdl.getBoundary([(3, t0)],
                                                       oriented=False)):
            _, fn = mdl.mesh.getElementsByType(9, st)
            f = np.sort(yeni[fn.astype(np.int64)].reshape(-1, 6)[:, :3],
                        axis=1)
            try:
                uye = np.array(sorted(anah[tuple(r)] for r in f.tolist()))
            except KeyError as exc:
                raise GmshMeshError('CAD yüzü ağ sınırında yok') from exc
            b = mdl.getBoundingBox(2, st)
            yuzler.append(({'type': mdl.getType(2, st),
                            'centroid_m': [v * MM for v in
                                           occ.getCenterOfMass(2, st)],
                            'area_m2': occ.getMass(2, st) * MM ** 2,
                            'bbox_m': [v * MM for v in b]}, uye))
            gruplar[f'S_{sira}'] = ('face', by[uye])
        toplanan = np.unique(np.concatenate([u for _, u in yuzler]))
        if toplanan.size != len(by):
            raise GmshMeshError('sınır yüzlerinin bir kısmı hiçbir CAD '
                                'yüzüne bağlanamadı')
        for ad, sec in (face_selectors or {}).items():
            u = [u for b, u in yuzler if sec(b)]
            if not u:
                raise GmshMeshError(f'{ad!r} seçicisi hiçbir yüz bulmadı')
            gruplar[ad] = ('face', by[np.sort(np.concatenate(u))])
        surum = gmsh.option.getString('General.Version')
    for ad in [a for a, g in gruplar.items() if g[0] == 'face']:
        gruplar['N_' + ad] = ('node', np.unique(face_node_ids(
            E, gruplar[ad][1])))
    X = X * MM
    if not gamma.min() >= MIN_GAMMA:
        raise MeshQualityError(f'gamma en küçük {gamma.min():.3f} < '
                               f'{MIN_GAMMA}')
    sj = _nitelik_kapisi(X, E)
    V = float(mesh_volumes(X, E).sum())
    sapma = _hacim_kapisi(part, V, V_occ)
    return Tet10Mesh(
        nodes=X, elems=E, groups=gruplar, generator=GENERATOR_SOLID,
        params={'part': part, 'h_max_m': float(h_max_m),
                'h_min_m': None if h_min_m is None else float(h_min_m),
                'n_through': int(n_through), 'gmsh': surum,
                **({} if refine is None else {'refine': {
                    'points': len(refine[0]), 'h_m': float(refine[1]),
                    'growth': float(refine[2])}})},
        info={'volume_m3': V, 'occ_volume_m3': V_occ,
              'volume_deviation': sapma, 'min_gamma': float(gamma.min()),
              'sliver_repairs': onarim, 'healed': bool(heal),
              'min_scaled_jacobian': sj,
              'thickness_min_m': float(kg.min()) * MM,
              'through_fraction_ge_n': float(np.mean(say >= n_through)),
              'through_min': int(say.min()),
              'surfaces': [b for b, _ in yuzler]})


# ---------------------------------------------------------------------------
# Yol 2: dönel montaj
# ---------------------------------------------------------------------------
def _uclari_kaynat(nokta, kenar, parca_kenar):
    """Bir parçanın çevresinde açıkta kalan iki uç birbirine END_GAP_MM'den
    yakınsa aynı noktadır; uzaksa dokunulmaz (kapalı eğri denetimi reddeder)."""
    for ad in parca_kenar:
        say = {}
        for k in parca_kenar[ad]:
            for q in k:
                say[q] = say.get(q, 0) + 1
        acik = sorted(q for q, c in say.items() if c == 1)
        while len(acik) > 1:
            a = acik.pop(0)
            b = min(acik, key=lambda q: math.dist(nokta[a], nokta[q]))
            if math.dist(nokta[a], nokta[b]) > END_GAP_MM:
                continue
            acik.remove(b)

            def yeni(k):
                return tuple(sorted(a if q == b else q for q in k))
            for liste in parca_kenar.values():
                liste[:] = [k for k in map(yeni, liste) if k[0] != k[1]]
            eski = list(kenar)
            kenar.clear()
            kenar.update((k, True) for k in map(yeni, eski) if k[0] != k[1])


def _kesit_kenarlari(gmsh, tags, parts, aci):
    """Yarım düzlem kesiti: noktalar (x, r) [mm], kenar→(i, j), parça→kenarlar."""
    mdl, occ = gmsh.model, gmsh.model.occ
    bb = mdl.getBoundingBox(-1, -1)
    R = 1.1 * max(abs(v) for v in bb[1:3] + bb[4:6])
    yuzler, sahibi = [], []
    for ad in parts:
        r = occ.addRectangle(bb[0] - 1, 0, 0, bb[3] - bb[0] + 2, R)
        a_ = aci[ad] if isinstance(aci, dict) else aci
        occ.rotate([(2, r)], 0, 0, 0, 1, 0, 0, a_)
        out, _ = occ.intersect([(3, tags[ad])], [(2, r)], removeObject=False,
                               removeTool=True)
        if isinstance(aci, dict):      # farklı düzlemler ortak düzleme taşınır
            occ.rotate([e for e in out if e[0] == 2], 0, 0, 0, 1, 0, 0, -a_)
        occ.synchronize()
        n0 = len(yuzler)
        for d, s in out:
            if d == 2:
                yuzler.append((2, s))
                sahibi.append(ad)
        if len(yuzler) == n0:
            raise GmshMeshError(f'{ad}: yarım düzlem katıyı kesmiyor')
    if len(yuzler) > 1:
        _, harita = occ.fragment(yuzler[:1], yuzler[1:])
        occ.synchronize()
    else:
        harita = [[yuzler[0]]]
    nokta, idx = [], {}

    def pno(p):
        x, r = p[0], math.hypot(p[1], p[2])
        for k in ((round(x / POINT_MERGE_MM) + a, round(r / POINT_MERGE_MM) + b)
                  for a in (0, -1, 1) for b in (0, -1, 1)):
            if k in idx:
                return idx[k]
        idx[(round(x / POINT_MERGE_MM), round(r / POINT_MERGE_MM))] = len(nokta)
        nokta.append((x, r))
        return len(nokta) - 1
    kenar, parca_kenar, gorulen = {}, {ad: [] for ad in parts}, {}
    for ad, par in zip(sahibi, harita):
        for d, s in par:
            if d != 2:
                continue
            if gorulen.setdefault(s, ad) != ad:
                raise GmshMeshError(f'{ad} ile {gorulen[s]} kesitleri ÖRTÜŞÜYOR'
                                    ' (CAD girişimi) — ağ kurulmaz')
            say = {}
            for _, e in mdl.getBoundary([(2, s)], oriented=False):
                lo, hi = mdl.getParametrizationBounds(1, e)
                n = 2 if mdl.getType(1, e) == 'Line' else int(np.clip(
                    math.ceil(occ.getMass(1, e) / CURVE_SAMPLE_MM), 32,
                    4000)) + 1
                t = np.linspace(lo[0], hi[0], n)
                p = [pno(q) for q in
                     np.array(mdl.getValue(1, e, t)).reshape(-1, 3)]
                for a, b in zip(p[:-1], p[1:]):
                    if a != b:
                        say[tuple(sorted((a, b)))] = \
                            say.get(tuple(sorted((a, b))), 0) + 1
            for k, c in say.items():
                if c == 1:                 # iki kez geçen: iç dikiş kenarı
                    kenar[k] = True
                    parca_kenar[ad].append(k)
    _uclari_kaynat(nokta, kenar, parca_kenar)
    P = np.array(nokta)
    pappus = {ad: _donel_hacim(P, k, ad) for ad, k in parca_kenar.items()}
    return P, sorted(kenar), parca_kenar, pappus


def _donel_hacim(P, kenarlar, ad):
    """Kesit çevresinden dönel hacim (Green–Pappus) [mm³].

    OCC'nin yüz kütlesi KULLANILMAZ: uzun B-spline kesitte varsayılan
    integrasyonu %1,2 hatalıdır (ÖLÇÜLDÜ, 22 Ara 2026, sıvı örneğin iç
    cidarı: OCC 824 651, 0,5 mm örneklemeli çevre integrali 814 677 mm³)."""
    kom = {}
    for a, b in kenarlar:
        kom.setdefault(a, set()).add(b)
        kom.setdefault(b, set()).add(a)
    if any(len(v) != 2 for v in kom.values()):
        raise GmshMeshError(f'{ad}: kesit çevresi basit kapalı eğri değil')
    V = []
    while kom:
        i = min(kom)
        yol = [i]
        while True:
            s = [q for q in sorted(kom[yol[-1]]) if q in kom and (
                len(yol) < 2 or q != yol[-2])]
            if len(yol) > 2 and i in s:
                break
            yol.append(s[0])
        for q in yol:
            kom.pop(q)
        q = P[yol + [i]]
        cr = q[:-1, 0] * q[1:, 1] - q[1:, 0] * q[:-1, 1]
        V.append(abs(float(np.sum(cr * (q[:-1, 1] + q[1:, 1])))) * math.pi / 3)
    return 2 * max(V) - sum(V)             # en büyük dış, ötekiler delik


def _zincirler(P, kenarlar, parca_kenar):
    """Köşe/kavşak arası zincirler: [(düğüm listesi, sahip kümesi)]."""
    sahip = {k: frozenset(a for a, v in parca_kenar.items() if k in set(v))
             for k in kenarlar}
    kom = {}
    for a, b in kenarlar:
        kom.setdefault(a, []).append(b)
        kom.setdefault(b, []).append(a)

    def kose(i):
        k = kom[i]
        if len(k) != 2:
            return True
        if sahip[tuple(sorted((i, k[0])))] != sahip[tuple(sorted((i, k[1])))]:
            return True
        u, v = P[i] - P[k[0]], P[k[1]] - P[i]
        c = np.dot(u, v) / (np.linalg.norm(u) * np.linalg.norm(v))
        return c < math.cos(math.radians(CORNER_ANGLE_DEG))
    koseler = {i for i in kom if kose(i)}
    if not koseler:
        raise GmshMeshError('kesit köşesiz (torus) — desteklenmiyor')
    kalan, out = set(kenarlar), []
    for i in sorted(koseler):
        for j in sorted(kom[i]):
            if tuple(sorted((i, j))) not in kalan:
                continue
            z = [i, j]
            kalan.discard(tuple(sorted((i, j))))
            while z[-1] not in koseler:
                s = [q for q in kom[z[-1]] if q != z[-2]][0]
                kalan.discard(tuple(sorted((z[-1], s))))
                z.append(s)
            out.append((z, sahip[tuple(sorted((i, j)))]))
    if kalan:
        raise GmshMeshError('kesitte köşesiz kapalı eğri — desteklenmiyor')
    return out


def _douglas_peucker(P, z, tol):
    if len(z) < 3:
        return z
    a, b = P[z[0]], P[z[-1]]
    d = b - a
    L = np.linalg.norm(d)
    ic = P[z[1:-1]] - a
    uz = np.abs(ic[:, 0] * d[1] - ic[:, 1] * d[0]) / L if L > 0 else \
        np.linalg.norm(ic, axis=1)
    k = int(np.argmax(uz))
    if uz[k] <= tol:
        return [z[0], z[-1]]
    return _douglas_peucker(P, z[:k + 2], tol)[:-1] + \
        _douglas_peucker(P, z[k + 1:], tol)


def _sadelestir(P, z, tol):
    """Douglas–Peucker; eğri bir zincir tek kirişe inerse en uzak nokta
    tutulur (alan düzeltmesinin tutunacağı iç nokta olsun)."""
    s = _douglas_peucker(P, z, tol)
    if len(s) == 2 and len(z) > 2:
        d = P[z[-1]] - P[z[0]]
        ic = P[z[1:-1]] - P[z[0]]
        uz = np.abs(ic[:, 0] * d[1] - ic[:, 1] * d[0]) / np.linalg.norm(d)
        if uz.max() > 0.1 * tol:
            s = [z[0], z[1 + int(np.argmax(uz))], z[-1]]
    return s


def _alan_koru(P, z, sade):
    """Sadeleşen zincirin iç noktalarını normal yönde kaydırıp zincirle kiriş
    arasındaki alanı korur (kirişler hep aynı yana düşer → hacim yanlılığı).
    Kayma ≤ sadeleştirme payı mertebesindedir; uçlar oynamaz."""
    if len(sade) < 3:
        return {}

    def alan(q):
        return 0.5 * float(np.sum(q[:-1, 0] * q[1:, 1] - q[1:, 0] * q[:-1, 1])
                           + q[-1, 0] * q[0, 1] - q[0, 0] * q[-1, 1])
    q = P[sade].copy()
    fark = alan(P[z]) - alan(q)
    t = q[2:] - q[:-2]
    n = np.column_stack([-t[:, 1], t[:, 0]])
    n /= np.linalg.norm(n, axis=1)[:, None]
    dq = q.copy()
    dq[1:-1] += n
    d1 = alan(dq) - alan(q)               # birim kaymanın alan etkisi
    if d1 == 0.0:
        return {}
    q[1:-1] += fark / d1 * n
    return {i: q[k] for k, i in enumerate(sade[1:-1], start=1)}


def _halka_bol(P, zincir, parts, ara_r):
    """Alın yüzü zincirlerini verilen yarıçaplarda böler (P'ye nokta eklemez,
    yeni zincir uçları olarak ``P``nin sonuna yazılmış satırları kullanır)."""
    out = []
    for z, sahip in zincir:
        rr = ara_r.get(frozenset(sahip))
        a, b = z[0], z[-1]
        if rr is None or abs(P[a][0] - P[b][0]) > POINT_MERGE_MM or \
                len(z) != 2:
            out.append((z, sahip))
            continue
        lo, hi = sorted((P[a][1], P[b][1]))
        ic = sorted((i for i, q in rr if lo + POINT_MERGE_MM < q
                     < hi - POINT_MERGE_MM), key=lambda i: dict(rr)[i],
                    reverse=P[a][1] > P[b][1])
        for i in ic:
            P[i] = (P[a][0], dict(rr)[i])
        dizi = [a] + ic + [b]
        out += [([u, v], sahip) for u, v in zip(dizi[:-1], dizi[1:])]
    return out


def _boyut_islevi(P, zincir, parts, h_mm, grading):
    """{parça: h(x) [mm]}; derecelendirme verilmeyen parçada sabit."""
    out = {}
    for ad in parts:
        g = grading.get(ad)
        if g is None:
            out[ad] = None
            continue
        kose = np.unique(np.round([P[i][0] for z, s in zincir if ad in s
                                   for i in (z[0], z[-1])], 6))
        hj, hm, e = g.h_junction_m / MM, h_mm[ad], g.growth
        out[ad] = (lambda x, k=kose, hj=hj, hm=hm, e=e: np.minimum(
            hm, hj + e * np.min(np.abs(np.asarray(x)[..., None] - k),
                                axis=-1)))
    return out


def _bol(a, b, h, sabit):
    """[a, b] doğrusunun iç bölme noktaları (k, 2); h(x) ≤ sabit."""
    L = float(np.linalg.norm(b - a))
    if h is None:
        n = max(1, math.ceil(L / sabit - 1e-9))
        return a + np.arange(1, n)[:, None] / n * (b - a)
    s = np.linspace(0.0, 1.0, 2001)
    y = 1.0 / np.minimum(h(a[0] + s * (b[0] - a[0])), sabit)
    N = np.concatenate([[0.0], np.cumsum(0.5 * (y[1:] + y[:-1]))]) \
        * L / 2000
    n = max(1, math.ceil(N[-1] - 1e-9))
    return a + np.interp(np.arange(1, n) / n * N[-1], N, s)[:, None] * (b - a)


def _kesit_uggenle(gmsh, P, zincir, parts, h_mm, refine, grading):
    """Sadeleştirilmiş kesiti üçgenler: (x, r) (S, 2) mm, üçgen, parça no."""
    islev = _boyut_islevi(P, zincir, parts, h_mm, grading)
    mdl, geo = gmsh.model, gmsh.model.geo
    mdl.add('kesit')
    pt = {}
    for z, _ in zincir:
        for i in z:
            if i not in pt:
                pt[i] = geo.addPoint(P[i][0], P[i][1], 0.0)
    konum = {i: P[i] for i in pt}
    parca_cizgi = {ad: [] for ad in parts}
    for z, sahip in zincir:
        for a, b in zip(z[:-1], z[1:]):
            h = min(h_mm[ad] for ad in sahip)
            f = [islev[ad] for ad in sorted(sahip) if islev[ad] is not None]
            if not f:
                c = geo.addLine(pt[a], pt[b])
                n = max(1, math.ceil(float(np.linalg.norm(P[b] - P[a])) / h
                                     - 1e-9))
                geo.mesh.setTransfiniteCurve(c, n + 1)
                for ad in sahip:
                    parca_cizgi[ad].append((c, a, b))
                continue
            en_kucuk = lambda x: np.min([g(x) for g in f], axis=0)  # noqa: E731
            ara = _bol(P[a], P[b], en_kucuk, h)
            ad_no = [a] + [('ara', a, b, i) for i in range(len(ara))] + [b]
            for k_, q in zip(ad_no[1:-1], ara):
                pt[k_] = geo.addPoint(float(q[0]), float(q[1]), 0.0)
                konum[k_] = q
            for u, v in zip(ad_no[:-1], ad_no[1:]):
                c = geo.addLine(pt[u], pt[v])
                geo.mesh.setTransfiniteCurve(c, 2)
                for ad in sahip:
                    parca_cizgi[ad].append((c, u, v))
    yuz = {}
    for ad in parts:
        kalan = {c: (a, b) for c, a, b in parca_cizgi[ad]}
        donguler = []
        while kalan:
            c0 = min(kalan)
            a, uc = kalan.pop(c0)
            d = [c0]
            nokt = [a, uc]
            while uc != a:
                aday = [(c, p) for c, p in kalan.items() if uc in p]
                if not aday:
                    raise GmshMeshError(f'{ad}: kesit çevresi kapanmıyor')
                c, p = min(aday)
                kalan.pop(c)
                d.append(c if p[0] == uc else -c)
                uc = p[1] if p[0] == uc else p[0]
                nokt.append(uc)
            q = np.array([konum[i] for i in nokt])
            alan = 0.5 * abs(np.sum(q[:-1, 0] * q[1:, 1] - q[1:, 0] * q[:-1, 1]))
            donguler.append((alan, geo.addCurveLoop(d)))
        donguler.sort(reverse=True)
        yuz[ad] = geo.addPlaneSurface([t for _, t in donguler])
    geo.synchronize()
    gmsh.option.setNumber('Mesh.Algorithm', 5)
    mdl.mesh.generate(2)
    for _ in range(refine):
        mdl.mesh.refine()
    tags, xyz, _ = mdl.mesh.getNodes()
    ters = np.full(int(tags.max()) + 1, -1)
    ters[tags.astype(np.int64)] = np.arange(tags.size)
    X = xyz.reshape(-1, 3)[:, :2]
    tri, pn = [], []
    for k, ad in enumerate(parts):
        _, en = mdl.mesh.getElementsByType(2, yuz[ad])
        t = ters[en.astype(np.int64)].reshape(-1, 3)
        tri.append(t)
        pn.append(np.full(len(t), k))
    mdl.remove()
    tri, pn = np.concatenate(tri), np.concatenate(pn)
    # Numaralama (x, r) sırasında: kama → 3 tet köşegenleri numaradan gelir.
    # ÖLÇÜLDÜ (22 Ara 2026, ince kabuk t/R = 0,02; olcum/kabuk_numaralama.txt): gmsh'in
    # kendi numarasıyla köşegenler zikzak yapar ve n = 4 frekansı 16 dilimde
    # %5,45 yüksek çıkar (kilitlenme); (x, r) sırasıyla %0,79 — blok ağla aynı
    kul = np.unique(tri)
    kul = kul[np.lexsort((np.round(X[kul, 1], 6), np.round(X[kul, 0], 6)))]
    yeni = np.full(len(X), -1)
    yeni[kul] = np.arange(kul.size)
    return X[kul], yeni[tri], pn


def _pappus_ucgen(X, tri):
    a, b, c = X[tri[:, 0]], X[tri[:, 1]], X[tri[:, 2]]
    A = 0.5 * np.abs((b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1])
                     - (c[:, 0] - a[:, 0]) * (b[:, 1] - a[:, 1]))
    return 2 * math.pi * A * (a[:, 1] + b[:, 1] + c[:, 1]) / 3


def _supur(XR, tri, n_q, quadrants):
    """Üçgenleri θ boyunca süpürür. Dönüş: düğüm (x, r, θ), tet10, üçgen no.

    n_q: 90° başına dilim. Tek numaralı çeyreklerde köşegen aynalanır → tam
    çember ağı, çeyrek ağın ayna görüntüleridir (simetri sınıfları kesin)."""
    S, nt = len(XR), n_q * quadrants
    tam = quadrants == 4
    t = np.sort(tri, axis=1)
    kat = lambda j: (j % nt) if tam else j                  # noqa: E731
    bloklar, uc_no = [], []
    for j in range(nt):
        a, u = kat(j) * S, kat(j + 1) * S
        if (j // n_q) % 2:
            a, u = u, a
        A, B, C = (t[:, k] + a for k in range(3))
        A2, B2, C2 = (t[:, k] + u for k in range(3))
        for T in ((A, B, C, C2), (A, B, B2, C2), (A, A2, B2, C2)):
            bloklar.append(np.stack(T, axis=1))
            uc_no.append(np.arange(len(t)))
    T4 = np.concatenate(bloklar)
    n_dilim = nt if tam else nt + 1
    th = np.arange(n_dilim) * (math.pi / 2) / n_q
    xrt = np.column_stack([np.tile(XR, (n_dilim, 1)), np.repeat(th, S)])
    # yön
    X = _kart(xrt)
    v = np.einsum('ij,ij->i', np.cross(X[T4[:, 1]] - X[T4[:, 0]],
                                       X[T4[:, 2]] - X[T4[:, 0]]),
                  X[T4[:, 3]] - X[T4[:, 0]])
    ters = v < 0
    T4[ters] = T4[ters][:, [0, 2, 1, 3]]
    # orta düğümler
    k = np.stack([np.sort(T4[:, list(e)], axis=1) for e in TET10_EDGES],
                 axis=1).reshape(-1, 2)
    ek, inv = np.unique(k, axis=0, return_inverse=True)
    p, q = xrt[ek[:, 0]], xrt[ek[:, 1]]
    dth = q[:, 2] - p[:, 2]
    dth = np.where(dth > math.pi, dth - 2 * math.pi,
                   np.where(dth < -math.pi, dth + 2 * math.pi, dth))
    orta = np.column_stack([0.5 * (p[:, :2] + q[:, :2]),
                            np.mod(p[:, 2] + 0.5 * dth, 2 * math.pi)])
    E = np.hstack([T4, len(xrt) + inv.reshape(-1, 6)])
    return np.vstack([xrt, orta]), E, np.concatenate(uc_no)


def _kart(xrt):
    return np.column_stack([xrt[:, 0], xrt[:, 1] * np.cos(xrt[:, 2]),
                            xrt[:, 1] * np.sin(xrt[:, 2])])


def mesh_revolved(path, parts, *, h_m, n_quarter, cut_angle_deg,
                  quadrants=1, refine=0, filled_holes=None,
                  homogenized=(), cad_volumes_m3=None, grading=None,
                  interface_radii=None, max_nodes=DEFAULT_MAX_NODES
                  ) -> RevolvedMesh:
    """STEP'teki dönel parçaların uyumlu tet10 montaj ağı.

    Args:
        parts: STEP parça adları (dosyada tek geçmeli).
        h_m: kesit çevresinde eleman boyu [m]; sayı ya da {parça: sayı}.
        n_quarter: 90° başına dilim (≥ 2).
        cut_angle_deg: kesit düzlemi açısı (+y'den +z'ye); deliklerin
            ARASINDA seçilmeli. {parça: açı} de olur (delik desenleri ayrı
            açılarda olan parçalar için; hepsi verilmeli).
        quadrants: 1 (0…90°) ya da 4 (tam çember).
        refine: üçgenlerin 4'e bölünme sayısı; 1 → et boyunca en az 2 eleman.
        filled_holes: {parça: FilledHoles}; dolu sayılan delikler. Beyan
            edilen hacim Pappus − OCC farkını ``VOLUME_REL_TOL`` içinde
            açıklamalıdır.
        homogenized: soğutma kanalı gibi boşlukları kesitte DOLU görünen
            parçalar; dönellik kapısı uygulanmaz, ``info['fill_factor']``
            φ = V_OCC/V_ağ yayımlanır. Çağıran yoğunluğu ve modülü φ ile
            ölçekler (``assembly_modal.homogenized_material``); kütle CAD'e
            eşittir, rijitlik varsayımdır (beyan).
        cad_volumes_m3: {parça: hacim}; CAD katmanının uyarlamalı integralle
            yazdığı hacim (parça listesi kütlesi / yoğunluk). Verilmezse
            gmsh ``occ.getMass``; uzun B-spline yüzlü parçada o değer
            %1–2 hatalı olabilir.
        grading: {parça: ``Grading``}; ince kabuklarda birleşim yakınında
            eksenel inceltme.
        interface_radii: {(parça, parça): (r1, r2, …) [m]}; iki parçanın
            alın yüzünde ağ çizgisi geçmesi istenen yarıçaplar. Cıvata
            bölgesi (r_b − R, r_b, r_b + R) verilirse tutulan düğüm kümesi
            ağ inceldikçe aynı bölgeyi kaplar.
    """
    parts = tuple(parts)
    homojen = tuple(homogenized)
    if set(homojen) - set(parts):
        raise GmshMeshError('homogenized bilinmeyen parça')
    if not parts or len(set(parts)) != len(parts):
        raise GmshMeshError('parts boş ya da yinelenen ad')
    if quadrants not in (1, 4) or int(n_quarter) != n_quarter or \
            n_quarter < 2 or refine not in (0, 1, 2):
        raise GmshMeshError('quadrants 1|4, n_quarter ≥ 2, refine 0…2 olmalı')
    h = dict(h_m) if isinstance(h_m, dict) else {ad: h_m for ad in parts}
    if set(h) != set(parts) or not all(v > 0 for v in h.values()):
        raise GmshMeshError('h_m her parça için > 0 olmalı')
    dolu = dict(filled_holes or {})
    if set(dolu) - set(parts):
        raise GmshMeshError('filled_holes bilinmeyen parça')
    hmm = {ad: v / MM for ad, v in h.items()}
    if any(set(c) - set(parts) for c in (interface_radii or {})):
        raise GmshMeshError('interface_radii bilinmeyen parça')
    if isinstance(cut_angle_deg, dict):
        if set(cut_angle_deg) != set(parts):
            raise GmshMeshError('cut_angle_deg sözlüğü her parçayı içermeli')
        aci = {ad: math.radians(cut_angle_deg[ad]) for ad in parts}
        aci_kayit = {ad: float(cut_angle_deg[ad]) for ad in parts}
    else:
        aci, aci_kayit = math.radians(cut_angle_deg), float(cut_angle_deg)
    derece = dict(grading or {})
    if set(derece) - set(parts) or not all(
            isinstance(g, Grading) for g in derece.values()):
        raise GmshMeshError('grading {parça: Grading} olmalı')
    with _oturum() as gmsh:
        kat = _yukle(gmsh, path)
        tags = {ad: _tek(kat, ad) for ad in parts}
        cad = dict(cad_volumes_m3 or {})
        if set(cad) - set(parts):
            raise GmshMeshError('cad_volumes_m3 bilinmeyen parça')
        V_occ = {ad: cad[ad] / MM ** 3 if ad in cad else
                 gmsh.model.occ.getMass(3, t) for ad, t in tags.items()}
        P, kenar, pk, pappus = _kesit_kenarlari(
            gmsh, tags, parts, aci)
        for ad in parts:
            if ad in homojen:
                if pappus[ad] < V_occ[ad]:
                    raise GmshMeshError(f'{ad}: kesit boşluktan geçiyor (dönel '
                                        'hacim CAD hacminden küçük); kesit '
                                        'açısını kaburgaya taşıyın')
                continue
            bek = V_occ[ad] + (dolu[ad].volume_m3 / MM ** 3 if ad in dolu
                               else 0.0)
            if not abs(pappus[ad] / bek - 1) <= VOLUME_REL_TOL:
                raise NotRevolvedError(
                    f'{ad}: kesit dönel hacmi {pappus[ad]:.1f} mm³, OCC'
                    f'{" + dolu delik" if ad in dolu else ""} {bek:.1f} mm³ — '
                    'parça x ekseni etrafında dönel değil ya da delik beyanı '
                    'eksik')
        if np.min(P[:, 1]) <= POINT_MERGE_MM:
            raise NotRevolvedError('kesit eksene değiyor (r = 0): kama '
                                   'süpürmesi dejenere olur, desteklenmiyor')
        zincir = _zincirler(P, kenar, pk)
        ara_r = {}
        for cift, rr in (interface_radii or {}).items():
            n0 = len(P)
            P = np.vstack([P, np.full((len(rr), 2), np.nan)])
            ara_r[frozenset(cift)] = [(n0 + i, v / MM) for i, v in
                                      enumerate(rr)]
        zincir = _halka_bol(P, zincir, parts, ara_r)
        # pay parça başınadır: hacmi tutmayan parçanınki yarıya iner, ötekiler
        # kaba kalır (ortak zincirde küçük olan geçer)
        tolp = {ad: SIMPLIFY_TOL_MM for ad in parts}
        for _ in range(SIMPLIFY_TRIES):
            sade = [(_sadelestir(P, z, min(tolp[a] for a in s)), s)
                    for z, s in zincir]
            Q = P.copy()
            for (z, _), (sz, _) in zip(zincir, sade):
                for i, v in _alan_koru(P, z, sz).items():
                    Q[i] = v
            XR, tri, pno = _kesit_uggenle(gmsh, Q, sade, parts, hmm, refine,
                                          derece)
            Vt = _pappus_ucgen(XR, tri)
            sap = {ad: abs(Vt[pno == k].sum() / pappus[ad] - 1)
                   for k, ad in enumerate(parts)}
            if max(sap.values()) <= 0.8 * VOLUME_REL_TOL:
                break
            for ad, v in sap.items():
                if v > 0.8 * VOLUME_REL_TOL:
                    tolp[ad] *= 0.5
        else:
            raise VolumeDeviationError(f'kesit sadeleştirmesi hacim kapısını '
                                       f'tutmadı: {sap}')
        surum = gmsh.option.getString('General.Version')
    xrt, E, uc_no = _supur(XR * MM, tri, int(n_quarter), quadrants)
    if len(xrt) > max_nodes:
        raise MeshLimitError(f'ağ {len(xrt)} düğüm — tavan {max_nodes}')
    X = _kart(xrt)
    ep = pno[uc_no]
    sj = _nitelik_kapisi(X, E)
    V = mesh_volumes(X, E) * (4 / quadrants)
    hacim, sapma = {}, {}
    for k, ad in enumerate(parts):
        hacim[ad] = float(V[ep == k].sum())
        sapma[ad] = _hacim_kapisi(ad, hacim[ad], pappus[ad] * MM ** 3)
    gruplar = {'ALL': ('element', np.arange(len(E)))}
    uyeler = {}
    for k, ad in enumerate(parts):
        gruplar['P_' + ad] = ('element', np.flatnonzero(ep == k))
        uyeler[ad] = np.unique(E[ep == k])
    ara = {}
    for i, a in enumerate(parts):
        for b in parts[i + 1:]:
            o = np.intersect1d(uyeler[a], uyeler[b])
            if o.size:
                ara[(a, b)] = o
    return RevolvedMesh(
        mesh=Tet10Mesh(nodes=X, elems=E, groups=gruplar,
                       generator=GENERATOR_REVOLVED,
                       params={'parts': list(parts), 'h_m': h,
                               'n_quarter': int(n_quarter),
                               'quadrants': quadrants, 'refine': refine,
                               'cut_angle_deg': aci_kayit,
                               'simplify_tol_mm': min(tolp.values()),
                               'gmsh': surum,
                               **({'grading': {
                                   a: [g.h_junction_m, g.growth]
                                   for a, g in derece.items()}}
                                  if derece else {}),
                               **({'interface_radii': {
                                   '|'.join(c): [float(v) for v in rr]
                                   for c, rr in interface_radii.items()}}
                                  if interface_radii else {})},
                       info={}),
        parts=parts, element_part=ep, node_xr=xrt[:, :2],
        node_theta=xrt[:, 2], interfaces=ara, span_quadrants=quadrants,
        volumes_m3=hacim,
        info={'volume_deviation': sapma, 'min_scaled_jacobian': sj,
              'occ_volume_m3': {a: v * MM ** 3 for a, v in V_occ.items()},
              'section_triangles': int(len(tri)),
              'fill_factor': {a: V_occ[a] / pappus[a] for a in homojen},
              'filled_volume_m3': {a: d.volume_m3 for a, d in dolu.items()}})
