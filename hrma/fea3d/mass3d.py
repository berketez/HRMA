"""Tutarlı kütle / ısı sığası matrisi (tet10) ve ortak yakınsama kapısı (V35).

TUTARLI KÜTLE
-------------
M_ab = ∫_Ωe ρ N_a N_b dV ⊗ I₃. İntegrand düz kenarlı elemanda 4., genel
izoparametrik (eğri kenarlı) elemanda 7. derecedir: N_a N_b 4. derece, det J
3. derece (J'nin her girdisi doğal koordinatta doğrusal). Rijitlikteki 4
noktalı kural (derece 2) kütle için YETERSİZDİR (rank ve toplam kütle
bozulur). Burada ``conical_rule(4)`` kullanılır: 4×4×4 = 64 nokta, derece 7 →
kütle matrisi eğri kenarlı elemanda da KESİNDİR.

Konik çarpım kuralı (Stroud): başvuru tet'i Duffy eşlemesiyle birim küpe
açılır: L1 = x, L2 = (1 − x) y, L3 = (1 − x)(1 − y) z; dV = (1 − x)²(1 − y)
dx dy dz. Ağırlık (1 − x)² ve (1 − y) Gauss–Jacobi noktalarına alınır; her
yönde n nokta 2n − 1 dereceye kadar kesindir. Noktalar tablodan KOPYALANMAZ,
``scipy.special.roots_jacobi`` ile hesaplanır (kaynaksız ağırlık sabiti yok).
Kaynak: A. H. Stroud, *Approximate Calculation of Multiple Integrals*,
Prentice-Hall (1971), konik çarpım kuralları; P. C. Hammer, O. J. Marlowe,
A. H. Stroud, *Math. Tables Aids Comput.* 10 (1956) 130–137 (sayfalar
doğrulanmadı; doğruluk bekçide barisentrik tek terimli formülüyle ölçülür:
∫ L₀^a L₁^b L₂^c L₃^d dV = 6V · a! b! c! d! / (a+b+c+d+3)!).

TOPAKLAMA YOK
-------------
tet10'da satır toplamı topaklaması köşelere NEGATİF kütle verir (satır
toplamı köşede −ρV/20, kenar ortasında +ρV/5); kullanılamaz. Bu yüzden hem
modal hem geçici ısı çözümü tutarlı matris kullanır; geçici ısıda ayrık
maksimum ilkesi bu yüzden garanti değildir (``thermal3d`` bunu ölçüp yazar).

YAKINSAMA KAPISI
----------------
``gci3d.P_FORMAL_BY_KIND`` bugün yalnız ``stress_tet10`` taşır.
``ladder_with_order`` aynı kuralı (p ≥ ``P_MIN_FRACTION`` · p_formel) başka
formel mertebeli büyüklüklere uygular: sınıflama ve GCI yine
``gci3d.gci_ladder`` → ``hrma.utils.gci``'den gelir, burada yalnız
asimptotik eşik SIKILAŞIR (p_formel ≥ 2 şartı kodda). Formel mertebeler:
özfrekans 4 (özdeğer hatası h^{2p}, p = 2), sıcaklık 3 (L² hatası h^{p+1});
G. Strang, G. J. Fix, *An Analysis of the Finite Element Method* (1973) —
sayfa doğrulanmadı; ölçüm ``tests/fea3d/test_modal3d.py``.
"""

from __future__ import annotations

import math

import numpy as np
import scipy.sparse as sp
from scipy.special import roots_jacobi

from hrma.fea3d.assembly3d import (ASSEMBLY_CHUNK, StiffnessPattern,
                                   stiffness_pattern)
from hrma.fea3d.elements_tet10 import (Tet10Error, check_jacobians, jacobians,
                                       shape_functions)
from hrma.fea3d.gci3d import (GATE_OPEN_STATUS, P_FORMAL_BY_KIND,
                              P_MIN_FRACTION, GCI3DError, gci_ladder)

__all__ = [
    'MASS_RULE_N', 'MassError', 'conical_rule', 'MASS_POINTS', 'MASS_WEIGHTS',
    'MASS_SHAPE', 'point_jacobians', 'scalar_mass_elements',
    'assemble_scalar', 'assemble_scalar_mass', 'assemble_mass',
    'element_density', 'mass_properties', 'P_FORMAL_FREQUENCY',
    'P_FORMAL_TEMPERATURE', 'ladder_with_order',
]

#: Yön başına nokta sayısı; 2·4 − 1 = 7. derece kesin (modül belgesi).
MASS_RULE_N = 4
#: Formel yakınsama mertebeleri (tet10, p = 2): özfrekans 2p, sıcaklık p + 1.
P_FORMAL_FREQUENCY = 4.0
P_FORMAL_TEMPERATURE = 3.0


class MassError(ValueError):
    """Kütle / ısı sığası matrisi girdisi geçersiz ya da eksik."""


def conical_rule(n: int):
    """Birim tet'te konik çarpım kuralı: noktalar (n³, 3), ağırlıklar (n³,).

    Σ ağırlık = 1/6 (başvuru hacmi); 2n − 1 dereceye kadar kesin.
    """
    if isinstance(n, bool) or not isinstance(n, (int, np.integer)) or n < 1:
        raise MassError(f'n ≥ 1 tamsayı olmalı: {n!r}')

    def birim(alfa):
        # ∫_{-1}^{1} (1 − t)^α f dt → ∫_0^1 (1 − x)^α f dx, x = (1 + t)/2
        t, w = roots_jacobi(int(n), alfa, 0.0)
        return 0.5 * (1.0 + t), w / 2.0 ** (alfa + 1.0)
    x, wx = birim(2.0)
    y, wy = birim(1.0)
    z, wz = birim(0.0)
    X, Y, Z = np.meshgrid(x, y, z, indexing='ij')
    W = wx[:, None, None] * wy[None, :, None] * wz[None, None, :]
    P = np.stack([X, (1.0 - X) * Y, (1.0 - X) * (1.0 - Y) * Z], axis=-1)
    return P.reshape(-1, 3), W.reshape(-1)


MASS_POINTS, MASS_WEIGHTS = conical_rule(MASS_RULE_N)
MASS_SHAPE, _MASS_DSHAPE = shape_functions(MASS_POINTS)
for _a in (MASS_POINTS, MASS_WEIGHTS, MASS_SHAPE, _MASS_DSHAPE):
    _a.setflags(write=False)


def point_jacobians(X: np.ndarray) -> np.ndarray:
    """Kütle kuralı noktalarında det J (E, P)."""
    return np.stack([jacobians(X, _MASS_DSHAPE[g])[1]
                     for g in range(MASS_WEIGHTS.size)], axis=1)


def scalar_mass_elements(X, coeff, offset=0) -> np.ndarray:
    """m_ab = ∫ c N_a N_b dV (E, 10, 10).

    ``coeff``: (E,) eleman sabiti (ör. ρ) ya da (E, P) kural noktası değeri
    (ör. ρ c_p(T)). Jakobiyen bekçisi önce koşar.
    """
    X = np.asarray(X, dtype=float)
    check_jacobians(X, offset=offset)
    c = np.asarray(coeff, dtype=float)
    if c.shape == (X.shape[0],):
        c = c[:, None]
    elif c.shape != (X.shape[0], MASS_WEIGHTS.size):
        raise MassError(f'katsayı (E,) ya da (E, {MASS_WEIGHTS.size}) olmalı; '
                        f'{c.shape}')
    if not np.all(np.isfinite(c)) or np.any(c <= 0.0):
        raise MassError('kütle / ısı sığası katsayısı pozitif sonlu olmalı')
    detJ = point_jacobians(X)
    if np.any(detJ <= 0.0):
        raise Tet10Error('kütle kuralı noktasında det J ≤ 0 (eğri kenarlı '
                         'bozuk eleman)')
    w = c * detJ * MASS_WEIGHTS[None, :]
    NN = (MASS_SHAPE[:, :, None] * MASS_SHAPE[:, None, :]).reshape(-1, 100)
    return (w @ NN).reshape(-1, 10, 10)


def assemble_scalar(blocks_of, elems, n_nodes, chunk=ASSEMBLY_CHUNK,
                    pattern: StiffnessPattern = None) -> sp.csr_matrix:
    """Skaler (düğüm başına 1 DOF) eleman matrislerini N×N CSR'ye toplar.

    ``blocks_of(i, j)`` → [i, j) elemanlarının (c, 10, 10) matrisleri.
    """
    elems = np.asarray(elems, dtype=np.int64)
    if pattern is None:
        pattern = stiffness_pattern(elems, n_nodes)
    veri = np.zeros(pattern.n_blocks)
    for i in range(0, elems.shape[0], int(chunk)):
        j = min(i + int(chunk), elems.shape[0])
        veri += np.bincount(pattern.pos[i:j].reshape(-1),
                            weights=blocks_of(i, j).reshape(-1),
                            minlength=pattern.n_blocks)
    return sp.csr_matrix((veri, pattern.indices, pattern.indptr),
                         shape=(n_nodes, n_nodes))


def assemble_scalar_mass(nodes, elems, coeff, chunk=ASSEMBLY_CHUNK,
                         pattern=None) -> sp.csr_matrix:
    """∫ c N_a N_b dV, N×N CSR (``coeff`` (E,) ya da (E, P))."""
    nodes = np.asarray(nodes, dtype=float)
    elems = np.asarray(elems, dtype=np.int64)
    c = np.asarray(coeff, dtype=float)
    if c.shape[:1] != (elems.shape[0],):
        raise MassError('katsayı eleman başına verilmeli')
    return assemble_scalar(
        lambda i, j: scalar_mass_elements(nodes[elems[i:j]], c[i:j], offset=i),
        elems, nodes.shape[0], chunk=chunk, pattern=pattern)


def assemble_mass(nodes, elems, density, chunk=ASSEMBLY_CHUNK,
                  pattern=None) -> sp.csr_matrix:
    """Tutarlı kütle matrisi (3N × 3N CSR) = skaler kütle ⊗ I₃ [kg]."""
    Ms = assemble_scalar_mass(nodes, elems, density, chunk=chunk,
                              pattern=pattern)
    return sp.kron(Ms, sp.identity(3, format='csr'), format='csr')


def element_density(model) -> np.ndarray:
    """Eleman yoğunlukları (E,) [kg/m³]; eksik ``rho`` → adlı hata."""
    anahtar, idx = model.element_materials()
    eksik = [k for k in anahtar if model.materials[k].rho is None]
    if eksik:
        raise MassError(f'yoğunluk (rho) verilmemiş malzeme: {eksik} — kütle '
                        'matrisi kurulmaz (varsayılan yoğunluk yok)')
    return np.array([model.materials[k].rho for k in anahtar])[idx]


def mass_properties(nodes, Ms) -> dict:
    """Skaler kütle matrisinden toplam kütle, kütle merkezi ve merkeze göre
    atalet tensörü (konum alanı tet10 uzayındadır → düz kenarlıda kesin)."""
    X = np.asarray(nodes, dtype=float)
    bir = np.ones(X.shape[0])
    m1 = Ms @ bir
    m = float(bir @ m1)
    g = (m1 @ X) / m
    Y = X - g
    S = Y.T @ (Ms @ Y)
    return {'mass': m, 'centroid': g,
            'inertia': np.trace(S) * np.eye(3) - S}


def ladder_with_order(levels, p_formal, quantity_kind, dim=3) -> dict:
    """``gci3d.gci_ladder`` + verilen formel mertebenin asimptotik eşiği.

    Taban çağrının eşiği (``stress_tet10``, p_formel = 2) yalnız
    SIKILAŞTIRILIR; daha düşük formel mertebe kabul edilmez.
    """
    taban = 'stress_tet10'
    p_formal = float(p_formal)
    if not math.isfinite(p_formal) or p_formal < P_FORMAL_BY_KIND[taban]:
        raise GCI3DError(
            f'p_formal ≥ {P_FORMAL_BY_KIND[taban]} olmalı: {p_formal!r}')
    out = gci_ladder(levels, dim=dim, quantity_kind=taban)
    p_min = P_MIN_FRACTION * p_formal
    out.update(quantity_kind=str(quantity_kind), p_formal=p_formal,
               p_min=p_min)
    if 'p' in out:
        out['p_above_formal'] = bool(out['p'] > p_formal)
        if out['status3d'] == GATE_OPEN_STATUS and out['p'] < p_min:
            out.update(status3d='not_asymptotic', gate_open=False, reason=(
                f'gözlenen mertebe p = {out["p"]:.3f} < {p_min:.2f} (formel '
                f'{p_formal:.1f} × {P_MIN_FRACTION}): asimptotik aralık dışı, '
                'dışdeğer güvenilmez'))
    return out
