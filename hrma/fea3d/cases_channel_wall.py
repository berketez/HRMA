"""3B KANIT vakası: soğutma kanallı cidar sektörü (V310 FEA3D-KANIT).

Soru: programın kanal formülü (``LINER_STRESS_BASIS``: iki ucu ankastre
şerit + NASA SP-125 denk. 4-31'in ısıl terimi) ve 2B katmanlı FEA'sı, kanal
ve kaburgası gerçekten çizilmiş üç boyutlu sektöre göre güvenli tarafta mı?

Bu dosya ayrıca kanıt vakalarının ortak ağ üretecini taşır (başka dosyaya
yazma yetkisi yoktu): sınırı doğru ve yaylardan oluşan düz kesit →
``planar_mesh`` (üçgen ağ) → ``extrude`` (tet10). Üretim ağ hattı
``mesh_gmsh`` kulvarınındır; buradaki üreteç bağımlılıksızdır ve yalnız
prizmatik kesitlere yarar.

KESİT (motor ekseni z; yarım adım, θ = 0 kanal ortası, θ = π/N kaburga
ortası): gaz yüzü r_g, astar r_g…r_g+t, kanal tabanı silindirik ve
yan duvarları koşut (frezelenmiş kanal), tavan r_t = r_g+t+h, dış kabuk
r_t…r_t+t_c. Taban köşesinde ρ yarıçaplı fileto (GİRDİ; programda yoktur).
Tavan köşesi keskindir (iki malzemenin birleştiği yer) → oradaki gerilme
tekildir, hiçbir sonuca girmez.

MEKANİK: θ düzlemlerinde ayna; z = 0'da u_z = 0; z = L'de bütün düğümler
aynı u_z ile hareket eder (genelleştirilmiş düzlem şekil değiştirme) ve
net eksenel kuvvet ``axial_force_n`` (sektörün payı) sağlanır. u_z iki
çözümün doğrusal birleşimiyle bulunur (u_z = 0 çözümü + birim uzama
çözümü; ``_eksenel_denge``): tek bağ denklemi ``constraints3d``'nin kısıt
bileşeni tavanını (600 DOF) aşıyordu. Boğazın boyuna eğriliği bu modelde
YOKTUR (beyanlı).
ISIL: gaz yüzünde h_g, T_aw; kanal yüzlerinde h_c, T_c; geri kalanı yalıtım.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from typing import Callable, Optional, Sequence

import numpy as np
from scipy.spatial import Delaunay

from hrma.fea3d.elements_tet10 import (elasticity_matrix, shape_functions,
                                       von_mises)
from hrma.fea3d.mesh_primitives import MeshPrimitiveError, Tet10Mesh
from hrma.fea3d.model import (DisplacementBC, FilmLoad, Group, Material3D,
                              MirrorSymmetry, Model3D, ModelInputs, ModelMeta,
                              PressureLoad, Step, TemperatureField)
from hrma.fea3d.recovery3d import gauss_stresses, recover_stresses
from hrma.fea3d.solve3d import solve_static
from hrma.fea3d.surface import boundary_faces, face_node_ids
from hrma.fea3d.thermal3d import solve_steady_thermal
from hrma.fea3d.thermal_stress3d import (recover_thermo_stresses,
                                         solve_thermo_static)
from hrma.fea3d.verdict3d import _bul, linearize_scl
from hrma.mesh.topology import TET10_EDGES

__all__ = ['Seg', 'PlanarMesh', 'planar_mesh', 'extrude', 'ChannelWallCase',
           'channel_wall_mesh', 'solve_channel_wall', 'program_liner_stress',
           'linearize_thermo', 'case_from_engine', 'column_linearize',
           'WallProfile', 'profile_from_engine', 'contour_sector',
           'contour_thermal_model', 'solve_contour_sector',
           'interpolate_columns', 'CaseError']

GENERATOR = 'hrma.fea3d.cases_channel_wall.extrude'
#: Üçgen ağ gevşetmesi: tur sayısı ve adım (Persson & Strang 2004, "A Simple
#: Mesh Generator in MATLAB", SIAM Rev. 46(2) 329–345: itki çarpanı 1,2 ve
#: adım 0,2). Tur sayısı seçimdir; sonuç kalite kapısıyla denetlenir.
RELAX_ITERS = 120
RELAX_SCALE = 1.2
RELAX_STEP = 0.2
#: En küçük üçgen açısı kapısı [derece] — altında ağ reddedilir (seçim).
MIN_ANGLE_DEG = 12.0
#: Kapının altındaki üçgenler için eklenebilecek en çok iç nokta (sınır).
REFINE_MAX_POINTS = 200


class CaseError(MeshPrimitiveError):
    """Kanıt vakası girdisi ya da ağı geçersiz."""


# ---------------------------------------------------------------------------
# Düz kesit ağı
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Seg:
    """Sınır parçası: ``p0`` → ``p1`` doğru; ``center`` verilirse kısa yay."""
    p0: tuple
    p1: tuple
    tag: str
    center: Optional[tuple] = None

    def at(self, s):
        """s ∈ [0, 1] (yay uzunluğu oranı) → (n, 2)."""
        s = np.asarray(s, dtype=float)[:, None]
        a, b = np.asarray(self.p0, float), np.asarray(self.p1, float)
        if self.center is None:
            return a + s * (b - a)
        c = np.asarray(self.center, float)
        ra, rb = a - c, b - c
        R = np.linalg.norm(ra)
        if abs(np.linalg.norm(rb) - R) > 1e-9 * R:
            raise CaseError(f'{self.tag}: yay uçları merkeze eşit uzak değil')
        t0 = math.atan2(ra[1], ra[0])
        dt = math.atan2(ra[0] * rb[1] - ra[1] * rb[0], ra @ rb)
        t = t0 + s[:, 0] * dt
        return c + R * np.stack([np.cos(t), np.sin(t)], axis=1)

    @property
    def length(self):
        a, b = np.asarray(self.p0, float), np.asarray(self.p1, float)
        if self.center is None:
            return float(np.linalg.norm(b - a))
        c = np.asarray(self.center, float)
        ra, rb = a - c, b - c
        return float(np.linalg.norm(ra) * abs(math.atan2(
            ra[0] * rb[1] - ra[1] * rb[0], ra @ rb)))

    def points(self, size):
        """``size`` yoğunluğuna göre bölünmüş noktalar (uçlar dahil)."""
        s = np.linspace(0.0, 1.0, 201)
        w = 1.0 / size(self.at(s))
        ic = np.concatenate([[0.0], np.cumsum(0.5 * (w[1:] + w[:-1]))])
        ic *= self.length / 200.0
        n = max(1, int(math.ceil(ic[-1] - 1e-9)))
        return self.at(np.interp(np.linspace(0, ic[-1], n + 1), ic, s))


@dataclass
class PlanarMesh:
    """``pts`` (n, 2) · ``tri`` (m, 3) · ``edges`` {(i, j): (tag, Seg)}
    (i < j; sınır ve iç arayüz kenarları) · ``info``."""
    pts: np.ndarray
    tri: np.ndarray
    edges: dict
    info: dict = field(default_factory=dict)


def _alan(p, t):
    a, b, c = p[t[:, 0]], p[t[:, 1]], p[t[:, 2]]
    return 0.5 * ((b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1])
                  - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0]))


def _min_aci(p, t):
    X = p[t]
    en = np.full(t.shape[0], 180.0)
    for k in range(3):
        u = X[:, (k + 1) % 3] - X[:, k]
        v = X[:, (k + 2) % 3] - X[:, k]
        c = np.einsum('ij,ij->i', u, v) / (np.linalg.norm(u, axis=1)
                                           * np.linalg.norm(v, axis=1))
        en = np.minimum(en, np.degrees(np.arccos(np.clip(c, -1, 1))))
    return en


def _icinde(halkalar, q):
    """Çift-tek kuralı; ``halkalar`` kapalı çokgen dizileri."""
    ic = np.zeros(q.shape[0], dtype=bool)
    for P in halkalar:
        a, b = P, np.roll(P, -1, axis=0)
        for (x0, y0), (x1, y1) in zip(a, b):
            if y0 == y1:
                continue
            m = (q[:, 1] >= min(y0, y1)) & (q[:, 1] < max(y0, y1))
            xk = x0 + (q[:, 1] - y0) * (x1 - x0) / (y1 - y0)
            ic ^= m & (q[:, 0] < xk)
    return ic


def _dar_ucgenleri_bol(B, q, cok, parcalar, min_angle_deg):
    """Kapının altında açı kalmayana dek iç nokta ekler; döner: yeni ``q``.

    Dar üçgenin çevrel merkezine nokta konur (Ruppert 1995, J. Algorithms
    18(3) 548–585): Delaunay ağında o çember boştur, nokta komşularına üçgenin
    en kısa kenarından yakın düşmez. Sınır sabittir; bir sınır parçasının çap
    çemberine düşen merkez atlanır. Eklenecek yer kalmazsa durur, karar
    çağıranın kapısınındır (kapı gevşetilmez)."""
    a, b = B[parcalar[:, 0]], B[parcalar[:, 1]]
    orta, yari = 0.5 * (a + b), 0.5 * np.linalg.norm(b - a, axis=1)
    for _ in range(REFINE_MAX_POINTS):
        P = np.vstack([B, q])
        T = Delaunay(P).simplices
        T = T[_icinde(cok, P[T].mean(axis=1))]
        T = T[np.abs(_alan(P, T)) > 1e-12 * np.ptp(B, axis=0).max()**2]
        aci = _min_aci(P, T)
        yeni = None
        for j in np.argsort(aci):
            if aci[j] >= min_angle_deg:
                break
            u, v = P[T[j, 1]] - P[T[j, 0]], P[T[j, 2]] - P[T[j, 0]]
            m = P[T[j, 0]] + np.linalg.solve(
                2.0 * np.array([u, v]), np.array([u @ u, v @ v]))
            if (_icinde(cok, m[None])[0]
                    and np.all(np.linalg.norm(m - orta, axis=1) > yari)):
                yeni = m
                break
        if yeni is None:
            break
        q = np.vstack([q, yeni])
    return q


def planar_mesh(loops: Sequence[Sequence[Seg]], size: Callable,
                interfaces: Sequence[Seg] = (), h_min: float = None,
                seed: int = 0, min_angle_deg: float = MIN_ANGLE_DEG
                ) -> PlanarMesh:
    """Kapalı halkalar (ilki dış) + iç arayüzler → uyumlu üçgen ağ.

    Sınır noktaları ``size(xy) → h`` ile yerleşir ve SABİTTİR; iç noktalar
    altıgen kafesten yoğunluğa göre seçilir ve kuvvet dengesiyle gevşetilir.
    Kapılar: her sınır/arayüz parçası ağda kenar olmalı, üçgen alanları
    toplamı çokgen alanına eşit olmalı, en küçük açı ≥ ``min_angle_deg``."""
    sabit, halkalar, kenar = [], [], []
    olcek = max(np.ptp([s.p0 for L in loops for s in L], axis=0))

    def ekle(p):
        for i, q in enumerate(sabit):
            if abs(q[0] - p[0]) + abs(q[1] - p[1]) < 1e-9 * olcek:
                return i
        sabit.append((float(p[0]), float(p[1])))
        return len(sabit) - 1

    for L in loops:
        halka = []
        for s in L:
            idx = [ekle(q) for q in s.points(size)]
            kenar += [(a, b, s) for a, b in zip(idx[:-1], idx[1:])]
            halka += idx[:-1]
        halkalar.append(np.array(halka))
    for s in interfaces:
        idx = [ekle(q) for q in s.points(size)]
        kenar += [(a, b, s) for a, b in zip(idx[:-1], idx[1:])]
    B = np.array(sabit)
    nb = B.shape[0]
    cok = [B[h] for h in halkalar]
    lo, hi = B.min(axis=0), B.max(axis=0)
    hb = size(B)
    h0 = float(hb.min()) if h_min is None else float(h_min)
    nx = int((hi[0] - lo[0]) / h0) + 2
    ny = int((hi[1] - lo[1]) / (h0 * math.sqrt(3) / 2)) + 2
    I, J = np.meshgrid(np.arange(nx), np.arange(ny), indexing='ij')
    q = np.stack([lo[0] + h0 * (I + 0.5 * (J % 2)).ravel(),
                  lo[1] + h0 * math.sqrt(3) / 2 * J.ravel()], axis=1)
    q = q[_icinde(cok, q)]
    hq = size(q)
    rng = np.random.default_rng(seed)
    q = q[rng.random(q.shape[0]) < (h0 / hq) ** 2]
    from scipy.spatial import cKDTree
    agac = cKDTree(B)

    def ayikla(x, kat):
        d, _ = agac.query(x)
        return x[(d > kat * size(x)) & _icinde(cok, x)]
    q = ayikla(q, 0.55)
    for tur in range(RELAX_ITERS):
        P = np.vstack([B, q])
        T = Delaunay(P).simplices
        T = T[_icinde(cok, P[T].mean(axis=1))]
        e = np.unique(np.sort(np.concatenate(
            [T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]), axis=1), axis=0)
        v = P[e[:, 0]] - P[e[:, 1]]
        L = np.linalg.norm(v, axis=1)
        h = size(P[e].mean(axis=1))
        L0 = h * RELAX_SCALE * math.sqrt(float((L**2).sum() / (h**2).sum()))
        if tur and tur % 20 == 0 and tur < RELAX_ITERS - 25:
            sik = np.unique(e[(L0 > 2.0 * L)].ravel())
            sik = sik[sik >= nb]
            if sik.size:                       # sıkışan iç noktayı at
                q = np.delete(q, sik[::2] - nb, axis=0)
                continue
        F = (np.maximum(L0 - L, 0.0) / L)[:, None] * v
        yer = np.zeros_like(P)
        np.add.at(yer, e[:, 0], F)
        np.add.at(yer, e[:, 1], -F)
        yeni = q + RELAX_STEP * yer[nb:]
        d, _ = agac.query(yeni)
        iyi = _icinde(cok, yeni) & (d > 0.45 * size(yeni))
        q = np.where(iyi[:, None], yeni, q)

    def ucgenle(q):
        P = np.vstack([B, q])
        T = Delaunay(P).simplices
        T = T[_icinde(cok, P[T].mean(axis=1))]
        A = _alan(P, T)
        T[A < 0] = T[A < 0][:, [0, 2, 1]]
        A = np.abs(A)
        return P, T[A > 1e-12 * olcek**2]
    P, T = ucgenle(q)
    n_ek = 0
    if float(_min_aci(P, T).min()) < min_angle_deg:
        # Sınır noktaları sık, iç noktalar seyrek kaldığında (kalın astar +
        # köşe filetosu) sınırda dar üçgenler oluşur; kapıyı geçen ağda bu
        # adım hiç koşmaz, ağ bit-aynıdır.
        q_ek = _dar_ucgenleri_bol(
            B, q, cok, np.array([(a, b) for a, b, _s in kenar]),
            min_angle_deg)
        n_ek = q_ek.shape[0] - q.shape[0]
        P, T = ucgenle(q_ek)
    kume = {tuple(sorted(x)) for k in ((0, 1), (1, 2), (2, 0))
            for x in T[:, list(k)].tolist()}
    sozluk = {}
    for a, b, s in kenar:
        an = (min(a, b), max(a, b))
        if an not in kume:
            raise CaseError(f'{s.tag}: sınır/arayüz kenarı ağda yok — iç '
                            'nokta sınıra çok yakın ya da boyut çok kaba')
        sozluk[an] = (s.tag, s)
    A_c = sum((1 if i == 0 else -1) * abs(0.5 * float(np.sum(
        c[:, 0] * np.roll(c[:, 1], -1) - np.roll(c[:, 0], -1) * c[:, 1])))
        for i, c in enumerate(cok))
    A_t = float(np.abs(_alan(P, T)).sum())
    if abs(A_t - A_c) > 1e-9 * A_c:
        raise CaseError(f'üçgen alanı {A_t:.9g} ≠ kesit alanı {A_c:.9g}')
    kullan = np.unique(T)
    if kullan.size != P.shape[0]:
        yeni = -np.ones(P.shape[0], dtype=np.int64)
        yeni[kullan] = np.arange(kullan.size)
        P, T = P[kullan], yeni[T]
        sozluk = {tuple(sorted((int(yeni[a]), int(yeni[b])))): v
                  for (a, b), v in sozluk.items()}
    aci = float(_min_aci(P, T).min())
    if aci < min_angle_deg:
        raise CaseError(f'en küçük üçgen açısı {aci:.1f}° < {min_angle_deg}°')
    return PlanarMesh(P, T.astype(np.int64), sozluk, {
        'n_points': int(P.shape[0]), 'n_triangles': int(T.shape[0]),
        'min_angle_deg': aci, 'area_m2': A_t,
        'area_rel_error': abs(A_t - A_c) / A_c,
        **({'refine_points': int(n_ek)} if n_ek else {})})


# ---------------------------------------------------------------------------
# Çekme (prizma → 3 tet) ve gruplar
# ---------------------------------------------------------------------------
def extrude(pm: PlanarMesh, z_levels, region: Callable = None,
            transform: Callable = None, params: dict = None,
            max_nodes: int = None, layer_tags: tuple = ()) -> Tet10Mesh:
    """Kesiti ``z_levels`` boyunca çeker; tet10 + gruplar.

    Prizma köşeleri a < b < c sıralanır; tetler (a, b, c, c'), (a, b, b',
    c'), (a, a', b', c'): dikdörtgen yüzün köşegeni hep küçük numaradan
    çıkar, komşu prizmalar uyumludur. Orta düğümler kesitteki kenar ortasına
    konur; yay kenarında yaya izdüşürülür. ``region(xy_merkez) → ad dizisi``
    eleman gruplarını (``E_<ad>``) verir. Yüz grupları ``F_<etiket>``,
    ``F_Z0``, ``F_Z1``; düğüm grupları ``N_<etiket>``, ``N_Z0``, ``N_Z1``.
    ``transform((n, 3)) → (n, 3)`` son düğüm konumlarına uygulanır.
    ``layer_tags``'taki etiketler için kat başına ``F_<etiket>__k`` de kurulur
    (eksen boyunca değişen basınç / film)."""
    z = np.asarray(z_levels, dtype=float)
    if z.ndim != 1 or z.size < 2 or np.any(np.diff(z) <= 0):
        raise CaseError('z_levels artan en az iki değer olmalı')
    n, nz = pm.pts.shape[0], z.size - 1
    t = np.sort(pm.tri, axis=1)
    a, b, c = t.T
    tet = []
    for k in range(nz):
        o, u = k * n, (k + 1) * n
        tet += [np.stack([a + o, b + o, c + o, c + u], 1),
                np.stack([a + o, b + o, b + u, c + u], 1),
                np.stack([a + o, a + u, b + u, c + u], 1)]
    K = np.concatenate(tet)
    kose = np.concatenate([np.column_stack([pm.pts, np.full(n, zz)])
                           for zz in z])
    v = np.einsum('ij,ij->i', np.cross(kose[K[:, 1]] - kose[K[:, 0]],
                                       kose[K[:, 2]] - kose[K[:, 0]]),
                  kose[K[:, 3]] - kose[K[:, 0]])
    K[v < 0] = K[v < 0][:, [0, 2, 1, 3]]
    ke = np.sort(np.stack([K[:, list(e)] for e in TET10_EDGES], 1), axis=2)
    tek, ters = np.unique(ke.reshape(-1, 2), axis=0, return_inverse=True)
    ters = np.asarray(ters).reshape(-1)
    n_k = kose.shape[0]
    if max_nodes is not None and n_k + tek.shape[0] > max_nodes:
        raise CaseError(f'{n_k + tek.shape[0]} düğüm > tavan {max_nodes}')
    orta = 0.5 * (kose[tek[:, 0]] + kose[tek[:, 1]])
    i2, j2 = tek[:, 0] % n, tek[:, 1] % n
    for m in np.nonzero(i2 != j2)[0]:
        kay = pm.edges.get((min(i2[m], j2[m]), max(i2[m], j2[m])))
        if kay is not None and kay[1].center is not None:
            cc = np.asarray(kay[1].center, float)
            d = orta[m, :2] - cc
            R = np.linalg.norm(np.asarray(kay[1].p0, float) - cc)
            orta[m, :2] = cc + d * (R / np.linalg.norm(d))
    X = np.vstack([kose, orta])
    E = np.column_stack([K, n_k + ters.reshape(-1, 6)]).astype(np.int64)
    merkez = pm.pts[pm.tri].mean(axis=1)
    ad = np.array(['BODY'] * merkez.shape[0]) if region is None else \
        np.asarray(region(merkez))
    ad3 = np.tile(ad, 3 * nz)
    gr = {f'E_{x}': Group('element', np.nonzero(ad3 == x)[0])
          for x in np.unique(ad3)}
    f = boundary_faces(E)
    fd = face_node_ids(E, f)
    k2, kz = fd[:, :3] % n, fd[:, :3] // n
    kat = {}
    for m in range(f.shape[0]):
        u = np.unique(k2[m])
        if u.size == 3:
            e = 'Z0' if kz[m, 0] == 0 else 'Z1'
        else:
            e = pm.edges[(int(u[0]), int(u[1]))][0]
        kat.setdefault(e, []).append(m)
        if e in layer_tags:
            kat.setdefault(f'{e}__{int(kz[m].min())}', []).append(m)
    for e, m in kat.items():
        gr[f'F_{e}'] = Group('face', f[m])
        if '__' not in e:
            gr[f'N_{e}'] = Group('node', np.unique(fd[m]))
    # Düğüm sütunları: kesitin her (köşe + kenar ortası) noktası için
    # 2nz + 1 z düzeyi — kalınlık boyunca doğrusallaştırma bununla yapılır.
    e2 = np.array(sorted({tuple(x) for k in ((0, 1), (1, 2), (0, 2))
                          for x in t[:, list(k)].tolist()}))
    no = {(int(i), int(j)): n + m for m, (i, j) in enumerate(e2)}
    sut = -np.ones((n + e2.shape[0], 2 * nz + 1), dtype=np.int64)
    for k in range(nz + 1):
        sut[:n, 2 * k] = np.arange(n) + k * n
    k0, k1 = tek[:, 0] // n, tek[:, 1] // n
    for m in range(tek.shape[0]):
        i = int(i2[m]) if i2[m] == j2[m] else no[(min(int(i2[m]), int(
            j2[m])), max(int(i2[m]), int(j2[m])))]
        sut[i, k0[m] + k1[m]] = n_k + m
    if np.any(sut < 0):
        raise CaseError('düğüm sütunları eksik (çekme topolojisi)')
    bilgi = dict(pm.info)
    bilgi['_columns'] = sut
    bilgi['_tri6'] = np.column_stack([t] + [
        [no[(int(q[i]), int(q[j]))] for q in t]
        for i, j in ((0, 1), (1, 2), (0, 2))])
    bilgi['_z'] = z
    if transform is not None:
        X = transform(X)
    return Tet10Mesh(X, E, gr, GENERATOR, dict(params or {}, **{
        'nz': nz, 'planar': pm.info['n_points']}), bilgi)


def column_linearize(mesh: Tet10Mesh, nodal) -> tuple:
    """Çekme doğrultusunda (z) zar ve eğilme: her kesit noktası için
    M = (1/t)∫σ dz, B = (6/t²)∫σ (z − t/2) dz (z = t yüzündeki eğilme payı).
    ``nodal`` (N, 6) düğüm gerilmesi; Simpson (her eleman katında 2. derece).
    Dönüş: M, B (n2, 6) — z-normal bileşenleri (σzz, σxz, σyz) eğilmede
    sıfırlanır (``verdict3d`` ile aynı kural)."""
    sut, z = mesh.info['_columns'], mesh.info['_z']
    t = float(z[-1] - z[0])
    w = np.zeros(sut.shape[1])
    zz = np.zeros(sut.shape[1])
    for k in range(z.size - 1):
        d = z[k + 1] - z[k]
        w[2 * k:2 * k + 3] += d / 6 * np.array([1.0, 4.0, 1.0])
        zz[2 * k:2 * k + 3] = z[k], z[k] + d / 2, z[k + 1]
    S = np.asarray(nodal)[sut]
    M = np.einsum('q,nqc->nc', w, S) / t
    B = np.einsum('q,nqc->nc', w * (zz - z[0] - t / 2), S) * 6.0 / t**2
    B[:, [2, 4, 5]] = 0.0
    return M, B


def interpolate_columns(mesh: Tet10Mesh, values, xy) -> np.ndarray:
    """Kesit noktası değerlerinin (n2, …) ``xy`` noktalarında 2. derece
    üçgen yorumu. Ağ dışındaki nokta → ``CaseError``."""
    t6, sut = mesh.info['_tri6'], mesh.info['_columns']
    P = mesh.nodes[sut[:, 0], :2]
    A, B, C = P[t6[:, 0]], P[t6[:, 1]], P[t6[:, 2]]
    det = ((B[:, 0] - A[:, 0]) * (C[:, 1] - A[:, 1])
           - (C[:, 0] - A[:, 0]) * (B[:, 1] - A[:, 1]))
    out = []
    for x in np.atleast_2d(np.asarray(xy, float)):
        l1 = ((x[0] - A[:, 0]) * (C[:, 1] - A[:, 1])
              - (C[:, 0] - A[:, 0]) * (x[1] - A[:, 1])) / det
        l2 = ((B[:, 0] - A[:, 0]) * (x[1] - A[:, 1])
              - (x[0] - A[:, 0]) * (B[:, 1] - A[:, 1])) / det
        L = np.stack([1 - l1 - l2, l1, l2], 1)
        e = int(np.argmax(L.min(axis=1)))
        if L[e].min() < -0.05:          # eğri kenar payı
            raise CaseError(f'nokta ağ dışında: {x}')
        a, b, c = L[e]
        N = np.array([a * (2 * a - 1), b * (2 * b - 1), c * (2 * c - 1),
                      4 * a * b, 4 * b * c, 4 * a * c])
        out.append(np.tensordot(N, np.asarray(values)[t6[e]], axes=1))
    return np.array(out)


# ---------------------------------------------------------------------------
# Vaka
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ChannelWallCase:
    """Kanallı cidar kesiti [SI]. Varsayılan yalnız ``axial_force_n`` = 0
    (serbest uç) ve ``outer_pressure_pa`` = 0 (boşluk; programın kabulü)."""
    name: str
    r_gas_m: float
    t_liner_m: float
    h_channel_m: float
    t_closeout_m: float
    w_channel_m: float
    n_channels: int
    corner_radius_m: float
    p_gas_pa: float
    p_coolant_pa: float
    liner: Material3D
    closeout: Material3D
    T_ref_K: float
    h_gas_w_m2k: Optional[float] = None
    T_aw_K: Optional[float] = None
    h_coolant_w_m2k: Optional[float] = None
    T_coolant_K: Optional[float] = None
    yield_liner_pa: Optional[float] = None
    axial_force_n: float = 0.0
    outer_pressure_pa: float = 0.0
    sources: tuple = ()

    @property
    def beta(self):
        return math.pi / self.n_channels

    @property
    def radii(self):
        rb = self.r_gas_m + self.t_liner_m
        rt = rb + self.h_channel_m
        return self.r_gas_m, rb, rt, rt + self.t_closeout_m


def _kesit(c: ChannelWallCase, h, h_fillet=None, with_channel=True, seed=0):
    """Yarım adım kesiti: (``PlanarMesh``, kök teğet noktası, h_fileto)."""
    rg, rb, rt, ro = c.radii
    be = c.beta
    pol = lambda r, a: (r * math.cos(a), r * math.sin(a))   # noqa: E731
    O = (0.0, 0.0)
    if with_channel:
        w2, ro_ = c.w_channel_m / 2.0, c.corner_radius_m
        if not (0 < ro_ < min(w2, c.h_channel_m)):
            raise CaseError('köşe yarıçapı 0 < ρ < min(w/2, h) olmalı')
        if not w2 < rb * math.sin(be):
            raise CaseError('kanal yarım adıma sığmıyor (kaburga yok)')
        cf = (math.sqrt((rb + ro_)**2 - (w2 - ro_)**2), w2 - ro_)
        t1 = (cf[0] * rb / (rb + ro_), cf[1] * rb / (rb + ro_))
        t2 = (cf[0], w2)
        U = (math.sqrt(rt * rt - w2 * w2), w2)
        dis = [Seg(pol(rg, 0), pol(rb, 0), 'SYM0'),
               Seg(pol(rb, 0), t1, 'CHANNEL', O),
               Seg(t1, t2, 'CHANNEL', cf),
               Seg(t2, U, 'CHANNEL'),
               Seg(U, pol(rt, 0), 'CHANNEL', O),
               Seg(pol(rt, 0), pol(ro, 0), 'SYM0')]
        hf = ro_ / 3.0 if h_fillet is None else float(h_fillet)
        ara = [Seg(U, pol(rt, be), 'INTERFACE', O)]
        cfa = np.array(cf)

        def size(x):
            d = np.maximum(np.linalg.norm(x - cfa, axis=1) - ro_, 0.0)
            return np.minimum(h, hf + 0.35 * d)
    else:
        dis = [Seg(pol(rg, 0), pol(rt, 0), 'SYM0'),
               Seg(pol(rt, 0), pol(ro, 0), 'SYM0')]
        ara = [Seg(pol(rt, 0), pol(rt, be), 'INTERFACE', O)]
        t1 = pol(rb, 0)
        hf = None
        size = lambda x: np.full(x.shape[0], float(h))      # noqa: E731
    dis += [Seg(pol(ro, 0), pol(ro, be), 'OUTER', O),
            Seg(pol(ro, be), pol(rt, be), 'SYMB'),
            Seg(pol(rt, be), pol(rg, be), 'SYMB'),
            Seg(pol(rg, be), pol(rg, 0), 'GAS', O)]
    return planar_mesh([dis], size, ara, seed=seed), t1, hf


def _bolge(c):
    rt = c.radii[2]
    return lambda x: np.where(np.hypot(x[:, 0], x[:, 1]) > rt, 'CLOSEOUT',
                              'LINER')


def channel_wall_mesh(c: ChannelWallCase, h: float, h_fillet: float = None,
                      nz: int = 1, length: float = None, with_channel=True,
                      seed: int = 0, max_nodes=None) -> Tet10Mesh:
    """Yarım adım kesiti + düz çekme. ``h`` genel boyut; köşede ``h_fillet``
    (yoksa ρ/3). ``with_channel=False``: dolu iki katmanlı cidar (K2)."""
    pm, t1, hf = _kesit(c, h, h_fillet, with_channel, seed)
    L = float(length) if length else max(h, c.t_liner_m / 2.0)
    m = extrude(pm, np.linspace(0.0, L, nz + 1), _bolge(c),
                params={'case': c.name, 'h': h, 'h_fillet': hf, 'length': L,
                        'with_channel': bool(with_channel), 'seed': seed},
                max_nodes=max_nodes)
    m.info['root_tangent_xy'] = t1
    m.info['length'] = L
    return m


def _taban(c, mesh, loads, steps, mpcs, bcs, temperature=None):
    return Model3D(
        nodes=mesh.nodes, elements=mesh.elems, element_type='tet10',
        groups=mesh.groups, materials={'liner': c.liner,
                                       'closeout': c.closeout},
        sections={'E_LINER': 'liner', 'E_CLOSEOUT': 'closeout'},
        steps=steps, meta=ModelMeta(None, None, None),
        inputs=ModelInputs(None), mesh_generator=mesh.generator,
        mesh_params=mesh.params, bcs=bcs, loads=loads, mpcs=mpcs,
        temperature=temperature)


def thermal_model(c: ChannelWallCase, mesh: Tet10Mesh) -> Model3D:
    """Isı iletimi modeli (gaz + soğutucu filmi)."""
    for ad in ('h_gas_w_m2k', 'T_aw_K', 'h_coolant_w_m2k', 'T_coolant_K'):
        if getattr(c, ad) is None:
            raise CaseError(f'ısıl vaka için {ad} girdisi yok')
    yuk = [FilmLoad('gas', 'F_GAS', c.h_gas_w_m2k, c.T_aw_K)]
    yuk.append(FilmLoad('coolant', 'F_CHANNEL', c.h_coolant_w_m2k,
                        c.T_coolant_K))
    return _taban(c, mesh, tuple(yuk), (Step(
        'heat', 'thermal', tuple(y.name for y in yuk), ('temperature',)),),
        (), ())


def mechanical_model(c: ChannelWallCase, mesh: Tet10Mesh, temperature=None,
                     pressure=True, uz_end_m: float = 0.0) -> Model3D:
    """Basınç (± ısıl gerinim) modeli, z = L'de u_z = ``uz_end_m``."""
    be = c.beta
    yuk = []
    if pressure:
        yuk.append(PressureLoad('p_gas', 'F_GAS', c.p_gas_pa))
        if 'F_CHANNEL' in mesh.groups:
            yuk.append(PressureLoad('p_coolant', 'F_CHANNEL', c.p_coolant_pa))
        if c.outer_pressure_pa:
            yuk.append(PressureLoad('p_out', 'F_OUTER', c.outer_pressure_pa))
    tur = 'static' if temperature is None else 'thermo_static'
    return _taban(
        c, mesh, tuple(yuk),
        (Step('load', tur, tuple(y.name for y in yuk),
              ('displacement', 'stress', 'von_mises')),),
        (MirrorSymmetry('land', 'N_SYMB', np.zeros(3), np.array(
            [-math.sin(be), math.cos(be), 0.0])),),
        (DisplacementBC('mid', 'N_SYM0', (1,)),
         DisplacementBC('z0', 'N_Z0', (2,)),
         DisplacementBC('z1', 'N_Z1', (2,), float(uz_end_m))), temperature)


def _eksenel_denge(c, mesh, sonuclar, max_dof=None):
    """Net eksenel kuvveti sağlayan u_z: her sonuca birim uzama çözümü
    eklenir. Dönüş: (birleştirilmiş sonuçlar, u_z listesi [m])."""
    dz = 1e-4 * mesh.info['length']
    z1 = mesh.groups['N_Z1'].ids
    mb = mechanical_model(c, mesh, pressure=False, uz_end_m=dz)
    birim = solve_static(mb, max_dof=max_dof)
    ad, idx = mb.element_materials()
    sg, _ = gauss_stresses(mb.nodes, mb.elements, birim.displacement, np.stack(
        [elasticity_matrix(mb.materials[a].E, mb.materials[a].nu)
         for a in ad]), idx)
    N1 = float(birim.reaction[z1, 2].sum())
    hedef = c.axial_force_n / (2.0 * c.n_channels)
    out, uz = [], []
    for r in sonuclar:
        k = (hedef - float(r.reaction[z1, 2].sum())) / N1
        r2 = replace(r, displacement=r.displacement + k * birim.displacement,
                     reaction=r.reaction + k * birim.reaction)
        if hasattr(r2, 'stress_gauss'):
            r2.stress_gauss = r.stress_gauss + k * sg
        out.append(r2)
        uz.append(k * dz)
    return out, uz


# ---------------------------------------------------------------------------
# Doğrusallaştırma (ısıl gerinim çıkarılmış)
# ---------------------------------------------------------------------------
def linearize_thermo(model: Model3D, displacement, dT, p0, p1,
                     segments=40, gauss=4) -> dict:
    """``verdict3d.linearize_scl`` + ısıl gerinimin çıkarılması.

    σ = D B u − K_ısıl·I, K_ısıl = E α ΔT/(1 − 2ν); işlem doğrusal olduğu
    için zar/eğilme parçalarından ayrı çıkarılır. ``dT`` None → mekanik."""
    r = linearize_scl(model, displacement, p0, p1, segments, gauss)
    if dT is None:
        return r
    ad, idx = model.element_materials()
    k = np.array([model.materials[a].E * model.materials[a].alpha
                  / (1 - 2 * model.materials[a].nu) for a in ad])[idx]
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    t = float(np.linalg.norm(p1 - p0))
    gx, gw = np.polynomial.legendre.leggauss(gauss)
    kenar = np.linspace(0.0, t, segments + 1)
    x = (0.5 * (kenar[:-1] + kenar[1:])[:, None]
         + 0.5 * np.diff(kenar)[:, None] * gx).ravel()
    w = (0.5 * np.diff(kenar)[:, None] * gw).ravel()
    s = np.empty(x.size)
    for i, xx in enumerate(x):
        deg = []
        for e, xi in _bul(model, p0 + xx / t * (p1 - p0)):
            N, _ = shape_functions(np.asarray(xi, float).reshape(1, 3))
            deg.append(k[e] * float(N[0] @ dT[model.elements[e]]))
        s[i] = np.mean(deg)
    mem = np.array(r['membrane_local']) - np.eye(3) * float(w @ s) / t
    eg = np.array(r['bending_local']) - np.diag([0.0, 1.0, 1.0]) * float(
        w @ (s * (0.5 * t - x))) * 6.0 / t**2
    vm = lambda T: float(von_mises(np.array(                 # noqa: E731
        [T[0, 0], T[1, 1], T[2, 2], T[0, 1], T[0, 2], T[1, 2]])))
    b, s_ = vm(mem + eg), vm(mem - eg)
    r.update(membrane_local=mem.tolist(), bending_local=eg.tolist(),
             vm_membrane=vm(mem), vm_membrane_bending_start=b,
             vm_membrane_bending_end=s_, vm_membrane_bending_max=max(b, s_),
             thermal_strain_removed=True)
    for a in ('membrane_global_voigt', 'bending_global_voigt'):
        r.pop(a, None)
    return r


def program_liner_stress(dp_pa, w_m, t_m, E, alpha, nu, dT_wall_K) -> dict:
    """Programın astar formülünün KOPYASI değil, aynı bağıntının yeniden
    yazımı (``liquid_rocket_engine`` istasyon döngüsü; ``LINER_STRESS_BASIS``).
    Vaka kurarken programın yayımladığı sayıyla birebir denetlenir
    (``case_from_engine``) — sapma varsa vaka kurulmaz."""
    b = dp_pa * w_m**2 / (2 * t_m**2)
    tau = 0.75 * dp_pa * w_m / t_m
    th = E * alpha * dT_wall_K / (2 * (1 - nu))
    return {'bending_pa': b, 'shear_pa': tau, 'thermal_pa': th,
            'equivalent_pa': math.sqrt((b + th)**2 + 3 * tau**2),
            'pressure_only_pa': math.sqrt(b**2 + 3 * tau**2)}


def solve_channel_wall(c: ChannelWallCase, mesh: Tet10Mesh, max_dof=None,
                       thermal=True) -> dict:
    """P ve (varsa) P+Q çözümleri; kök ve kanal ortası SCL'leri.

    Dönüş: ``models``, ``results``, ``fields``, ``temperature`` ve düz
    ``summary`` (Pa, K). ``scl`` anahtarları: ``root`` (filetonun hemen
    dışındaki tam kalınlık kesiti) ve ``mid`` (kanal ortası); uç 0 gaz yüzü."""
    rg, rb, _, _ = c.radii
    zc = mesh.info['length'] * 0.5
    t1 = np.asarray(mesh.info['root_tangent_xy'])
    a1 = math.atan2(t1[1], t1[0])
    cizgi = {'root': (np.array([rg * math.cos(a1), rg * math.sin(a1), zc]),
                      np.array([t1[0], t1[1], zc])),
             'mid': (np.array([rg, 0.0, zc]), np.array([rb, 0.0, zc]))}
    fil = _fileto_dugumleri(c, mesh)
    ozet, out = {}, {'models': {}, 'results': {}, 'fields': {}}
    mp = mechanical_model(c, mesh)
    ham = [solve_static(mp, max_dof=max_dof)]
    if thermal:
        rt = solve_steady_thermal(thermal_model(c, mesh), max_dof=max_dof)
        T = np.asarray(rt.temperature)
        mq = mechanical_model(c, mesh, TemperatureField(T, c.T_ref_K))
        ham.append(solve_thermo_static(mq, max_dof=max_dof))
    son, uz = _eksenel_denge(c, mesh, ham, max_dof)
    rp = son[0]
    ad, idx = mp.element_materials()
    D = np.stack([elasticity_matrix(mp.materials[k].E, mp.materials[k].nu)
                  for k in ad])
    fp = recover_stresses(mp.nodes, mp.elements, rp.displacement, D, idx,
                          method='average')
    out['models']['P'], out['results']['P'], out['fields']['P'] = mp, rp, fp
    ozet['P'] = _ozet(mp, rp.displacement, None, fp, cizgi, fil)
    ozet['P']['uz_end_m'] = uz[0]
    if thermal:
        rq = son[1]
        fq = recover_thermo_stresses(mq, rq)
        out['temperature'] = T
        out['models']['PQ'], out['results']['PQ'] = mq, rq
        out['fields']['PQ'] = fq
        ozet['PQ'] = _ozet(mq, rq.displacement, T - c.T_ref_K, fq, cizgi, fil)
        ozet['PQ']['uz_end_m'] = uz[1]
        X = mesh.nodes
        g = mesh.groups['N_GAS'].ids
        r = np.hypot(X[:, 0], X[:, 1])
        k = np.nonzero(np.abs(r - rb) < 1e-9)[0]
        ozet['temperature'] = {
            'hot_max_K': float(T[g].max()), 'hot_min_K': float(T[g].min()),
            'hot_mid_channel_K': float(T[g][np.argmin(np.abs(X[g, 1]))]),
            'channel_floor_max_K': float(T[k].max()) if k.size else None,
            'closeout_mean_K': float(T[np.unique(mesh.elems[
                mesh.groups['E_CLOSEOUT'].ids])].mean())}
    ozet['mesh'] = {'n_nodes': int(mesh.nodes.shape[0]),
                    'n_dof': int(3 * mesh.nodes.shape[0]),
                    **{k: v for k, v in mesh.info.items() if k[0] != '_'}}
    out['summary'] = ozet
    return out


def _fileto_dugumleri(c, mesh):
    if 'N_CHANNEL' not in mesh.groups:
        return None
    w2, ro = c.w_channel_m / 2, c.corner_radius_m
    rb = c.radii[1]
    cf = np.array([math.sqrt((rb + ro)**2 - (w2 - ro)**2), w2 - ro])
    n = np.asarray(mesh.groups['N_CHANNEL'].ids)
    d = np.linalg.norm(mesh.nodes[n, :2] - cf, axis=1)
    return n[np.abs(d - ro) < 1e-6 * ro + 1e-12]


def _ozet(m, u, dT, alan, cizgi, fil):
    o = {'u_max_m': float(np.max(np.linalg.norm(u, axis=1)))}
    vm = von_mises(alan.nodal)
    for ad, (a, b) in cizgi.items():
        s = linearize_thermo(m, u, dT, a, b)
        o[ad] = {k: s[k] for k in ('vm_membrane', 'vm_membrane_bending_start',
                                   'vm_membrane_bending_end',
                                   'vm_membrane_bending_max',
                                   'membrane_local', 'bending_local')}
        o[ad]['local_axes'] = s['local_axes']
    if fil is not None and fil.size:
        o['fillet_peak_vm_pa'] = float(vm[fil].max())
    o['liner_scl_max_pa'] = max(o[k]['vm_membrane_bending_max']
                                for k in cizgi)
    return o


# ---------------------------------------------------------------------------
# Motor yanıtından vaka
# ---------------------------------------------------------------------------
def _malzeme(anahtar, T_K):
    """materials_db kaydı → ``Material3D``; E, ν, α programın kullandığı oda
    sıcaklığı değerleri, k(T) kaydın eğrisi (yoksa sabiti)."""
    from hrma.data.materials_db import get_material
    m = get_material(anahtar)
    k = m.get('k_curve')
    k = tuple(sorted((float(a), float(b)) for a, b in k.items())) if k \
        else float(m['thermal_conductivity'])
    return Material3D(E=float(m['elastic_modulus']), nu=float(
        m['poisson_ratio']), source=f'materials_db:{anahtar}',
        alpha=float(m['thermal_expansion']), conductivity=k,
        name=str(m['name']))


def _istasyon(a, i, mi, malzeme):
    """Marş istasyonu i: sıcaklık, izantropik gaz basıncı, σ_y(T_ort)."""
    from hrma.data.materials_db import get_material
    g, M = float(mi['gamma']), float(a['mach'][i])
    m = get_material(malzeme)
    e = sorted((float(k) + 273.15, float(v))
               for k, v in m['derating_curve'].items())
    T = 0.5 * (a['T_wall_hot_K'][i] + a['T_wall_cold_K'][i])
    k = float(np.interp(T, [x for x, _ in e], [y for _, y in e]))
    return {'x_mm': float(a['x_mm'][i]), 'r_mm': float(a['r_mm'][i]),
            'T_hot_K': float(a['T_wall_hot_K'][i]),
            'T_cold_K': float(a['T_wall_cold_K'][i]),
            'gas_static_pressure_bar': float(mi['chamber_pressure']) / 1e5
            * (1 + (g - 1) / 2 * M * M) ** (-g / (g - 1)),
            'yield_at_mean_temperature_MPa':
                float(m['yield_strength']) / 1e6 * k}


def _iki_terimli(c, ist, malzeme):
    """Motorun yürürlükteki astar formülü (zar payı + genleşme farkı,
    ``liquid_rocket_engine._liner_membrane_mismatch``), aynı kesitte: basınç
    ve basınç + ısı gerilmesi [Pa]. Motor gibi 3B bandının alt ucuna bölünür;
    ısı iletkenliği de motorunki, yani kaydın tek değeridir."""
    from hrma.analysis import liner_life
    from hrma.data.materials_db import get_material
    c = replace(c, liner=replace(c.liner, conductivity=float(
        get_material(malzeme)['thermal_conductivity'])))
    bant = liner_life.CLOSED_FORM_ERROR_BAND
    return {ad: liner_life.closed_form_stress(
        c, ist['T_hot_K'], ist['T_cold_K'], thermal=isil)[
            'equivalent_pa'] / bant[k][0]
        for ad, k, isil in (('pressure_only_pa', 'P', False),
                            ('equivalent_pa', 'PQ', True))}


def case_from_engine(results: dict, corner_radius_m: float,
                     station='throat', name: str = 'engine') -> tuple:
    """``/calculate_liquid`` yanıtından cidar kesiti vakası.

    ``station``: ``'throat'`` / ``'governing'`` (programın yayımladığı
    istasyon) ya da marş istasyonu numarası (int; yayımlanmayan istasyon:
    gaz basıncı izantropik p(M), σ_y ``derating_curve`` — ikisi de
    yayımlanan boğaz istasyonunda programla birebir denetlenir).

    İstasyonun film katsayıları yanıtta YOKTUR; programın kendi
    ``RegenCooling``'i, yanıtın ``march_inputs``'ı ile yeniden koşar ve
    sıcak/soğuk yüz sıcaklığı yanıttakiyle karşılaştırılır (≤ 1e-6 bağıl;
    yoksa ``CaseError``). Gaz tarafı direnci 1/h_g + R_d (kurum tabakası).
    Basınç: programın gerilme denetimindeki üst sınır (ceket girişi).

    Dönüş: ``(ChannelWallCase, program)`` — ``program``: aynı kesitte
    programın yayımladığı gerilme parçaları [Pa], σ_y [Pa], emniyet."""
    from hrma.analysis.pressure_vessel import ROOM_TEMPERATURE_K
    from hrma.analysis.regen_cooling import RegenCooling
    cs = results['structural_analysis']['chamber_structure']
    astar = next(k for k in cs['wall_layers'] if k['role'] == 'liner')
    kabuk = next(k for k in cs['wall_layers'] if k['role'] == 'closeout')
    mi = results['thermal_protection']['station_march']['march_inputs']
    a = RegenCooling(**mi).solve()
    ad = station if isinstance(station, str) else 'throat'
    ist = astar[f'{ad}_station']
    i = int(np.argmin(np.abs(np.array(a['x_mm']) - ist['x_mm'])))
    hesap = _istasyon(a, i, mi, astar['material_key'])
    for k in ('T_hot_K', 'T_cold_K', 'gas_static_pressure_bar', 'r_mm',
              'yield_at_mean_temperature_MPa'):
        if abs(hesap[k] / ist[k] - 1.0) > 1e-6:
            raise CaseError(f'istasyon {i}: {k} yeniden koşumda '
                            f'{hesap[k]:.6g}, yanıtta {ist[k]:.6g}')
    if not isinstance(station, str):
        i = int(station)
        ist = _istasyon(a, i, mi, astar['material_key'])
        dp = float(astar['coolant_pressure_bar']) * 1e5 \
            - ist['gas_static_pressure_bar'] * 1e5
        lin = _malzeme(astar['material_key'], None)
        f = program_liner_stress(
            dp, float(results['cooling_channels']['channel_width_m']),
            float(astar['thickness_mm']) * 1e-3, lin.E, lin.alpha, lin.nu,
            ist['T_hot_K'] - ist['T_cold_K'])
        ist['stress_MPa'] = f['equivalent_pa'] / 1e6
        ist['safety_factor'] = ist['yield_at_mean_temperature_MPa'] \
            / ist['stress_MPa']
    Rd = a.get('carbon_deposit_resistance_m2K_W')
    Rd = float(Rd[i]) if Rd else 0.0
    cc = results['cooling_channels']
    p_co = float(astar['coolant_pressure_bar']) * 1e5
    p_g = float(ist['gas_static_pressure_bar']) * 1e5
    from hrma.analysis.closeout_wall import closeout_thickness_mm
    lin, clo = (_malzeme(astar['material_key'], None),
                _malzeme(kabuk['material_key'], None))
    c = ChannelWallCase(
        name=name, r_gas_m=float(ist['r_mm']) * 1e-3,
        t_liner_m=float(astar['thickness_mm']) * 1e-3,
        h_channel_m=float(cc['channel_height_m']),
        # SAYI/K13: kabuğun o kesitteki eti (yerel yarıçapla iner).
        t_closeout_m=closeout_thickness_mm(
            kabuk, float(ist['r_mm']) + float(astar['thickness_mm'])
            + float(cc['channel_height_m']) * 1e3) * 1e-3,
        w_channel_m=float(cc['channel_width_m']),
        n_channels=int(cc['n_channels']), corner_radius_m=corner_radius_m,
        p_gas_pa=p_g, p_coolant_pa=p_co, liner=lin, closeout=clo,
        T_ref_K=float(ROOM_TEMPERATURE_K),
        h_gas_w_m2k=1.0 / (1.0 / float(a['h_gas_W_m2K'][i]) + Rd),
        T_aw_K=float(a['T_recovery_K'][i]),
        h_coolant_w_m2k=float(a['h_coolant_W_m2K'][i]),
        T_coolant_K=float(a['T_coolant_K'][i]),
        yield_liner_pa=float(ist['yield_at_mean_temperature_MPa']) * 1e6,
        sources=(('geometry', 'response: wall_layers, cooling_channels'),
                 ('films', 'RegenCooling(march_inputs), station '
                  f'{i}'), ('corner_radius', 'assumed (not in program)')))
    pr = program_liner_stress(p_co - p_g, c.w_channel_m, c.t_liner_m, lin.E,
                              lin.alpha, lin.nu, ist['T_hot_K']
                              - ist['T_cold_K'])
    # Motorun hükmünü iki terimli formül veriyorsa (``stress_primary_mpa``)
    # programın sayısı odur ve yöneten istasyonda yayımlanan sayıdır; boğaz
    # istasyonu eski şerit formülünün ayrıntısını taşımayı sürdürür.
    iki = astar.get('stress_primary_mpa') is not None
    emniyet = ist['safety_factor']
    if iki:
        yeni = _iki_terimli(c, ist, astar['material_key'])
    denet = (yeni['pressure_only_pa'] if iki and ad == 'governing'
             and isinstance(station, str) else pr['equivalent_pa'])
    if abs(denet / (ist['stress_MPa'] * 1e6) - 1.0) > 1e-9:
        raise CaseError('programın yayımladığı astar gerilmesi bu bağıntıyla '
                        f'çıkmıyor: {denet / 1e6:.6g} ⟷ '
                        f'{ist["stress_MPa"]:.6g} MPa')
    if iki:
        pr.update(yeni)
        emniyet = c.yield_liner_pa / yeni['pressure_only_pa']
    pr.update(yield_pa=c.yield_liner_pa, safety_factor=emniyet,
              T_hot_K=ist['T_hot_K'], T_cold_K=ist['T_cold_K'],
              q_W_m2=float(a['q_MW_m2'][i]) * 1e6, x_mm=ist['x_mm'])
    return c, pr


# ---------------------------------------------------------------------------
# Nozul konturu boyunca gerçek 3B sektör (boğaz eğriliği + eksenel değişim)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class WallProfile:
    """Gaz konturu ve eksen boyunca yükler. Diziler ``x_m``'ye göre artan;
    ``contour_x_m``/``contour_r_m`` gaz yüzü konturu."""
    contour_x_m: np.ndarray
    contour_r_m: np.ndarray
    x_m: np.ndarray
    p_gas_pa: np.ndarray
    h_gas_w_m2k: np.ndarray
    T_aw_K: np.ndarray
    h_coolant_w_m2k: np.ndarray
    T_coolant_K: np.ndarray


def profile_from_engine(results: dict) -> WallProfile:
    """Yanıttaki nozul konturu + programın soğutma marşının istasyonları.
    Gaz basıncı programın bağıntısı: izantropik p(M), istasyon Mach'ı."""
    from hrma.analysis.regen_cooling import RegenCooling
    mi = results['thermal_protection']['station_march']['march_inputs']
    a = RegenCooling(**mi).solve()
    P = np.array(results['nozzle_contour']['points'], float)
    g, M = float(mi['gamma']), np.array(a['mach'], float)
    Rd = np.array(a.get('carbon_deposit_resistance_m2K_W')
                  or np.zeros(M.size), float)
    return WallProfile(
        P[:, 0], P[:, 1], np.array(a['x_mm']) * 1e-3,
        float(mi['chamber_pressure']) * (1 + (g - 1) / 2 * M**2)
        ** (-g / (g - 1)),
        1.0 / (1.0 / np.array(a['h_gas_W_m2K']) + Rd),
        np.array(a['T_recovery_K']), np.array(a['h_coolant_W_m2K']),
        np.array(a['T_coolant_K']))


def contour_sector(c: ChannelWallCase, w: WallProfile, x_levels, h: float,
                   h_fillet: float = None, seed: int = 0, max_nodes=None):
    """Kesiti kontur boyunca süpürür: her kat gaz yüzünün normali boyunca
    kalınlaşır; kanal genişliği w ve derinliği h SABİT, kaburga yerel adıma
    göre genişler (programın kanal kuralı). Dönüş: (ağ, yerleştirici) —
    ``yerleştirici(e, y_ref, x)`` kesit noktasını gerçek konuma taşır."""
    from scipy.interpolate import CubicSpline
    xl = np.asarray(x_levels, float)
    pm, t1, hf = _kesit(c, h, h_fillet, True, seed)
    sp_ = CubicSpline(w.contour_x_m, w.contour_r_m)
    be, w2 = c.beta, c.w_channel_m / 2

    def tasi(X):
        x, rr = X[:, 2], np.hypot(X[:, 0], X[:, 1])
        th = np.arctan2(X[:, 1], X[:, 0])
        e = rr - c.r_gas_m
        rp = sp_(x, 1)
        nl = np.hypot(rp, 1.0)
        z = x - e * rp / nl
        ro = sp_(x) + e / nl
        ah, al = np.arcsin(w2 / rr), np.arcsin(w2 / ro)
        ic = th <= ah
        th2 = np.where(ic, np.arcsin(np.minimum(rr * np.sin(th), w2) / ro),
                       al + (th - ah) * (be - al) / (be - ah))
        return np.column_stack([ro * np.cos(th2), ro * np.sin(th2), z])
    m = extrude(pm, xl, _bolge(c), tasi, params={
        'case': c.name, 'h': h, 'h_fillet': hf, 'seed': seed,
        'x_levels': [float(v) for v in xl]}, max_nodes=max_nodes,
        layer_tags=('GAS', 'CHANNEL'))
    m.info['root_tangent_xy'] = t1
    m.info['length'] = float(xl[-1] - xl[0])
    return m, lambda xy, x: tasi(np.array([[xy[0], xy[1], x]]))[0]


def _kat_degerleri(w: WallProfile, mesh):
    xl = np.array(mesh.params['x_levels'])
    xm = 0.5 * (xl[1:] + xl[:-1])
    return {k: np.interp(xm, w.x_m, getattr(w, k)) for k in (
        'p_gas_pa', 'h_gas_w_m2k', 'T_aw_K', 'h_coolant_w_m2k',
        'T_coolant_K')}, xm.size


def contour_thermal_model(c: ChannelWallCase, w: WallProfile, mesh):
    """Kontur sektörünün ısı iletimi modeli (kat başına film)."""
    al, n = _kat_degerleri(w, mesh)
    film = [FilmLoad(f'g{k}', f'F_GAS__{k}', al['h_gas_w_m2k'][k],
                     al['T_aw_K'][k]) for k in range(n)]
    film += [FilmLoad(f'c{k}', f'F_CHANNEL__{k}', al['h_coolant_w_m2k'][k],
                      al['T_coolant_K'][k]) for k in range(n)]
    return _taban(c, mesh, tuple(film), (Step('heat', 'thermal', tuple(
        y.name for y in film), ('temperature',)),), (), ())


def solve_contour_sector(c: ChannelWallCase, w: WallProfile, mesh, yer,
                         x_eval, max_dof=None, temperature=None,
                         states=('P', 'PQ')) -> dict:
    """Kontur sektörü: P ve P+Q. Baş ucunda u_z = 0, çıkış ucu serbest
    (ıraksak bölümün ittiği eksenel kuvvet yazılmaz — beyanlı). ``x_eval``
    kesitlerinde kök ve kanal ortası doğrusallaştırması. ``temperature``
    (N,) verilirse kararlı ısıl çözüm yerine o alan kullanılır."""
    be = c.beta
    al, n = _kat_degerleri(w, mesh)
    T = np.asarray(solve_steady_thermal(
        contour_thermal_model(c, w, mesh), max_dof=max_dof).temperature
        if temperature is None else temperature)
    yuk = [PressureLoad(f'p{k}', f'F_GAS__{k}', al['p_gas_pa'][k])
           for k in range(n)]
    yuk.append(PressureLoad('pc', 'F_CHANNEL', c.p_coolant_pa))
    ad = tuple(y.name for y in yuk)
    out = {'temperature': T, 'models': {}, 'results': {}, 'fields': {},
           'summary': {'n_dof': int(3 * mesh.nodes.shape[0])}}
    for hal in states:
        tur = 'static' if hal == 'P' else 'thermo_static'
        m = _taban(
            c, mesh, tuple(yuk), (Step('load', tur, ad, (
                'displacement', 'stress')),),
            (MirrorSymmetry('land', 'N_SYMB', np.zeros(3), np.array(
                [-math.sin(be), math.cos(be), 0.0])),),
            (DisplacementBC('mid', 'N_SYM0', (1,)),
             DisplacementBC('head', 'N_Z0', (2,))),
            None if hal == 'P' else TemperatureField(T, c.T_ref_K))
        if hal == 'P':
            r = solve_static(m, max_dof=max_dof)
            a_, idx = m.element_materials()
            f = recover_stresses(m.nodes, m.elements, r.displacement, np.stack(
                [elasticity_matrix(m.materials[q].E, m.materials[q].nu)
                 for q in a_]), idx, method='average')
        else:
            r = solve_thermo_static(m, max_dof=max_dof)
            f = recover_thermo_stresses(m, r)
        kes = []
        t1 = np.asarray(mesh.info['root_tangent_xy'])
        tb = t1 / np.linalg.norm(t1)
        for x in x_eval:
            q = {'x_m': float(x)}
            for ad_, yon in (('root', tb), ('mid', np.array([1.0, 0.0]))):
                eps = 1e-6 * c.t_liner_m
                p0 = yer(yon * (c.r_gas_m + eps), x)
                p1 = yer(yon * (c.r_gas_m + c.t_liner_m - eps), x)
                s = linearize_thermo(m, r.displacement, None if hal == 'P'
                                     else T - c.T_ref_K, p0, p1, 8, 4)
                q[ad_] = {k: s[k] for k in (
                    'vm_membrane', 'vm_membrane_bending_start',
                    'vm_membrane_bending_end', 'vm_membrane_bending_max')}
            kes.append(q)
        out['summary'][hal] = kes
        out['models'][hal], out['results'][hal] = m, r
        out['fields'][hal] = f
    return out
