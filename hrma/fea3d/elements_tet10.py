"""10 düğümlü ikinci dereceden tetrahedron (tet10) — şekil fonksiyonları,
B matrisi, 4 noktalı Gauss, Jakobiyen bekçisi, eleman rijitliği.

ÖH V31 H2 · F1a kalem 2. 2B kardeşi ``hrma/fea/structural_axisym.py``
(``_point_B_matrix``) desenindedir: tüm elemanlar vektörel, Jakobiyen
işareti integrasyondan ÖNCE denetlenir.

FORMÜLASYON
-----------
Doğal koordinatlar (ξ, η, ζ) ve hacim koordinatları
L0 = 1 − ξ − η − ζ, L1 = ξ, L2 = η, L3 = ζ. Düğüm sırası gmsh'tir; kenar
tablosu ``hrma.mesh.topology.TET10_EDGES`` TEK kaynaktır:

    köşe i (0..3):         N_i = L_i (2 L_i − 1)
    orta düğüm 4+k:        N_{4+k} = 4 L_i L_j,   (i, j) = TET10_EDGES[k]

Türevler: ∂L_i/∂ξ_k = G[i, k], G = [[−1,−1,−1],[1,0,0],[0,1,0],[0,0,1]];
∂N_i/∂ξ = (4 L_i − 1) G_i, ∂N_{4+k}/∂ξ = 4 (L_j G_i + L_i G_j).

Jakobiyen J_km = ∂x_m/∂ξ_k = Σ_a ∂N_a/∂ξ_k · x_a,m; ∂N/∂x_m = Σ_k (J⁻¹)_mk
∂N/∂ξ_k. Gerinim Voigt sırası [ε_xx, ε_yy, ε_zz, γ_xy, γ_xz, γ_yz]
(mühendislik kayması; CalculiX çıktı sırası SXX SYY SZZ SXY SXZ SYZ ile
aynı — F1b ikinci yolu bileşen eşlemesi yapmaz). İzotropik D:
λ = Eν/((1+ν)(1−2ν)), μ = E/(2(1+ν)); D = λ·1⊗1 + 2μ·I (normal blok), μ
(kayma köşegeni).

Eleman rijitliği K_e = Σ_g w_g B_gᵀ D B_g det J_g. 4 noktalı Gauss
(Hammer–Marlowe–Stroud): a = (5 + 3√5)/20, b = (5 − √5)/20, ağırlık 1/24
(başvuru tet hacmi 1/6). Kenarları DÜZ tet10'da B doğrusaldır, BᵀDB 2.
derecedir → kural KESİN (derece 2; bekçi testte bütün ≤2. derece tek
terimlileri kesin, 3. dereceyi kesin OLMAYAN integre ettiğini ölçer).

JAKOBİYEN BEKÇİSİ
-----------------
det J, 4 Gauss noktasında VE 10 düğümün doğal konumunda denetlenir (eğri
kenarlı elemanda det J Gauss noktalarında pozitifken köşede negatif olabilir).
``det J ≤ JACOBIAN_ZERO_REL · h³`` (h: en uzun köşe kenarı) → ters ya da
dejenere eleman → ``NonPositiveJacobianError`` (eleman listesiyle). Eşik,
O(h) girdili 3×3 determinantın yuvarlama hatası ölçeğidir (birkaç ε·h³); 1e3
pay "sıfır"ı yuvarlamadan ayırır, ince ama geçerli elemanı reddetmez.

KAYNAKLAR (sayfa/denklem numaraları birincil metinden BU TURDA doğrulanmadı;
doğruluk aşağıdaki sayısal çapalarla kanıtlanır — ``tests/fea3d``):
* O. C. Zienkiewicz, R. L. Taylor, *The Finite Element Method*, 5. bs., Cilt
  1 (2000): Böl. 6 (üç boyutlu gerilme analizi, D matrisi), Böl. 8 (hacim
  koordinatları; ikinci dereceden tetrahedron şekil fonksiyonları), Böl. 9
  (tetrahedron sayısal integrasyon tablosu).
* T. J. R. Hughes, *The Finite Element Method: Linear Static and Dynamic
  Finite Element Analysis*, Dover (2000), Böl. 3 (izoparametrik elemanlar,
  10 düğümlü tetrahedron).
* R. D. Cook, D. S. Malkus, M. E. Plesha, R. J. Witt, *Concepts and
  Applications of Finite Element Analysis*, 4. bs. (2002), Böl. 7
  (izoparametrik üçgen ve tetrahedronlar).
* P. C. Hammer, O. J. Marlowe, A. H. Stroud, "Numerical integration over
  simplexes and cones", *Math. Tables Aids Comput.* 10 (1956) 130–137 —
  4 noktalı 2. derece tetrahedron kuralı.
Sayısal çapalar: kısmi birlik Σ N = 1 ve Σ ∇N = 0; düğümde N_a(x_b) = δ_ab;
kesin integrasyon derecesi; sabit gerinim yama testi (iç düğümler serbest,
makine hassasiyeti); rijit cisim modları (6 sıfır özdeğer); Lamé (V1).
"""

from __future__ import annotations

import math

import numpy as np

from hrma.mesh.topology import TET10_EDGES

__all__ = [
    'GAUSS4_POINTS', 'GAUSS4_WEIGHTS', 'NODE_NATURAL_COORDS',
    'STRESS_COMPONENTS', 'JACOBIAN_ZERO_REL', 'Tet10Error',
    'NonPositiveJacobianError', 'shape_functions', 'elasticity_matrix',
    'jacobians', 'check_jacobians', 'b_matrices', 'element_stiffness',
    'element_volumes', 'element_dof_map', 'von_mises',
]

#: Hammer–Marlowe–Stroud 4 noktalı kural (derece 2).
_GA = (5.0 + 3.0 * math.sqrt(5.0)) / 20.0
_GB = (5.0 - math.sqrt(5.0)) / 20.0
#: Gauss noktaları (ξ, η, ζ) = (L1, L2, L3); nokta g'de L_g = a, diğerleri b.
GAUSS4_POINTS = np.array([[_GB, _GB, _GB],      # L0 = a
                          [_GA, _GB, _GB],      # L1 = a
                          [_GB, _GA, _GB],      # L2 = a
                          [_GB, _GB, _GA]])     # L3 = a
GAUSS4_WEIGHTS = np.full(4, 1.0 / 24.0)
_G = np.array([[-1.0, -1.0, -1.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0],
               [0.0, 0.0, 1.0]])
_KOSE_DOGAL = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0],
                        [0.0, 0.0, 1.0]])
#: Düğümlerin doğal koordinatları (köşeler + kenar ortaları; gmsh sırası).
NODE_NATURAL_COORDS = np.vstack(
    [_KOSE_DOGAL] + [0.5 * (_KOSE_DOGAL[i] + _KOSE_DOGAL[j])[None, :]
                     for i, j in TET10_EDGES])
STRESS_COMPONENTS = ('xx', 'yy', 'zz', 'xy', 'xz', 'yz')
#: Jakobiyen "sıfır" eşiği, h³'e göre (yuvarlama ölçeği × 1e3 pay).
JACOBIAN_ZERO_REL = 1e3 * np.finfo(float).eps


class Tet10Error(ValueError):
    """tet10 eleman hesabı girdisi geçersiz."""


class NonPositiveJacobianError(Tet10Error):
    """Ters ya da dejenere eleman: bir noktada det J ≤ 0 (göreli)."""

    def __init__(self, elements, min_ratio):
        self.elements = np.asarray(elements, dtype=np.int64)
        self.min_ratio = float(min_ratio)
        ilk = ', '.join(str(int(e)) for e in self.elements[:10])
        super().__init__(
            f'{len(self.elements)} elemanda det J ≤ 0 (ters ya da dejenere '
            f'tet10; en küçük det J / h³ = {self.min_ratio:.3e}); ilk '
            f'elemanlar: [{ilk}]')


def shape_functions(xi):
    """N (P, 10) ve ∂N/∂ξ (P, 10, 3); ``xi`` (3,) ya da (P, 3)."""
    xi = np.atleast_2d(np.asarray(xi, dtype=float))
    L = np.empty((xi.shape[0], 4))
    L[:, 0] = 1.0 - xi.sum(axis=1)
    L[:, 1:] = xi
    N = np.empty((xi.shape[0], 10))
    dN = np.empty((xi.shape[0], 10, 3))
    for i in range(4):
        N[:, i] = L[:, i] * (2.0 * L[:, i] - 1.0)
        dN[:, i, :] = (4.0 * L[:, i] - 1.0)[:, None] * _G[i]
    for k, (i, j) in enumerate(TET10_EDGES):
        N[:, 4 + k] = 4.0 * L[:, i] * L[:, j]
        dN[:, 4 + k, :] = 4.0 * (L[:, j, None] * _G[i] + L[:, i, None] * _G[j])
    return N, dN


def elasticity_matrix(E: float, nu: float) -> np.ndarray:
    """İzotropik 3B D (6×6), Voigt [xx, yy, zz, xy, xz, yz], mühendislik kayması."""
    if not (E > 0.0 and math.isfinite(E)) or not (0.0 < nu < 0.5):
        raise Tet10Error(f'E > 0 ve 0 < ν < 0,5 olmalı (E={E!r}, ν={nu!r})')
    lam = E * nu / ((1.0 + nu) * (1.0 - 2.0 * nu))
    mu = E / (2.0 * (1.0 + nu))
    D = np.zeros((6, 6))
    D[:3, :3] = lam
    D[0, 0] = D[1, 1] = D[2, 2] = lam + 2.0 * mu
    D[3, 3] = D[4, 4] = D[5, 5] = mu
    return D


def element_dof_map(elems: np.ndarray) -> np.ndarray:
    """(E, 30) serbestlik haritası; düğüm başına [u_x, u_y, u_z]."""
    elems = np.asarray(elems, dtype=np.int64)
    edof = np.empty((elems.shape[0], 30), dtype=np.int64)
    for d in range(3):
        edof[:, d::3] = 3 * elems + d
    return edof


def jacobians(X: np.ndarray, dN: np.ndarray):
    """Tek doğal noktada (dN (10, 3)) J (E, 3, 3) ve det J (E,)."""
    J = np.einsum('ak,eam->ekm', dN, X)
    return J, np.linalg.det(J)


def _h3(X):
    """Elemanın en uzun köşe kenarının küpü (E,)."""
    k = X[:, :4]
    d = [np.sum((k[:, i] - k[:, j]) ** 2, axis=1) for i, j in TET10_EDGES]
    return np.max(np.stack(d, axis=1), axis=1) ** 1.5


def check_jacobians(X: np.ndarray, offset: int = 0) -> np.ndarray:
    """Gauss + düğüm noktalarında det J / h³ (E,) en küçüğünü döner.

    ``X`` (E, 10, 3). Eşik altındaki eleman varsa ``NonPositiveJacobianError``
    (indeksler ``offset`` eklenmiş global numaralarla).
    """
    X = np.asarray(X, dtype=float)
    if X.ndim != 3 or X.shape[1:] != (10, 3):
        raise Tet10Error(f'tet10 koordinatları (E, 10, 3) olmalı; {X.shape}')
    if not np.all(np.isfinite(X)):
        raise Tet10Error('eleman koordinatlarında NaN/sonsuz')
    h3 = _h3(X)
    noktalar = np.vstack([GAUSS4_POINTS, NODE_NATURAL_COORDS])
    _, dN = shape_functions(noktalar)
    en_kucuk = np.full(X.shape[0], np.inf)
    for p in range(noktalar.shape[0]):
        _, detJ = jacobians(X, dN[p])
        with np.errstate(divide='ignore', invalid='ignore'):
            oran = np.where(h3 > 0.0, detJ / h3, -np.inf)
        en_kucuk = np.minimum(en_kucuk, oran)
    kotu = np.nonzero(~(en_kucuk > JACOBIAN_ZERO_REL))[0]
    if kotu.size:
        raise NonPositiveJacobianError(kotu + offset, float(en_kucuk[kotu].min()))
    return en_kucuk


def b_matrices(X: np.ndarray, dN: np.ndarray):
    """Tek doğal noktada B (E, 6, 30), det J (E,), ∂N/∂x (E, 3, 10)."""
    J, detJ = jacobians(X, dN)
    invJ = np.linalg.inv(J)
    dNdx = np.einsum('emk,ak->ema', invJ, dN)
    E = X.shape[0]
    B = np.zeros((E, 6, 30))
    B[:, 0, 0::3] = dNdx[:, 0]
    B[:, 1, 1::3] = dNdx[:, 1]
    B[:, 2, 2::3] = dNdx[:, 2]
    B[:, 3, 0::3] = dNdx[:, 1]
    B[:, 3, 1::3] = dNdx[:, 0]
    B[:, 4, 0::3] = dNdx[:, 2]
    B[:, 4, 2::3] = dNdx[:, 0]
    B[:, 5, 1::3] = dNdx[:, 2]
    B[:, 5, 2::3] = dNdx[:, 1]
    return B, detJ, dNdx


def element_stiffness(X: np.ndarray, D: np.ndarray, offset: int = 0) -> np.ndarray:
    """K_e (E, 30, 30). ``D`` (6, 6) ya da eleman başına (E, 6, 6).

    Önce Jakobiyen bekçisi koşar (ters eleman integre edilmez).
    """
    check_jacobians(X, offset=offset)
    D = np.asarray(D, dtype=float)
    _, dN = shape_functions(GAUSS4_POINTS)
    Ke = np.zeros((X.shape[0], 30, 30))
    for g in range(4):
        B, detJ, _ = b_matrices(X, dN[g])
        DB = np.einsum('ij,ejk->eik', D, B) if D.ndim == 2 else D @ B
        Ke += (GAUSS4_WEIGHTS[g] * detJ)[:, None, None] * \
            np.einsum('eji,ejk->eik', B, DB)
    return Ke


def element_volumes(X: np.ndarray) -> np.ndarray:
    """Eleman hacimleri (E,) = Σ_g w_g det J_g (düz kenarlıda kesin)."""
    _, dN = shape_functions(GAUSS4_POINTS)
    V = np.zeros(X.shape[0])
    for g in range(4):
        V += GAUSS4_WEIGHTS[g] * jacobians(X, dN[g])[1]
    return V


def von_mises(stress: np.ndarray) -> np.ndarray:
    """von Mises; son eksen [σ_xx, σ_yy, σ_zz, τ_xy, τ_xz, τ_yz]."""
    s = np.asarray(stress, dtype=float)
    sx, sy, sz = s[..., 0], s[..., 1], s[..., 2]
    txy, txz, tyz = s[..., 3], s[..., 4], s[..., 5]
    return np.sqrt(0.5 * ((sx - sy) ** 2 + (sy - sz) ** 2 + (sz - sx) ** 2)
                   + 3.0 * (txy ** 2 + txz ** 2 + tyz ** 2))
