"""3B seyrek toplama (CSR), yüzey basıncı ve gövde kuvveti yükleri (F1a kalem 3).

RİJİTLİK TOPLAMA
----------------
Eleman bloklarının (10×10 düğüm çifti × 3×3) global konumu BİR KEZ
hesaplanır: düğüm çifti anahtarı ``a·N + b`` için ``np.unique`` hem blok
seyrekliğini (CSR sırasında, satır-sütun sıralı) hem her yerel bloğun hedef
indeksini verir. Eleman rijitlikleri bloklar halinde (``chunk`` eleman)
hesaplanıp ``np.add.at`` ile bu diziye eklenir; sonuç 3×3 bloklu BSR'dir ve
çözücü için CSR'ye çevrilir. Bellek: blok dizisi 72 bayt × blok sayısı +
eleman başına 100 indeks; COO üçlüsü (eleman başına 900 × 24 bayt) hiç
kurulmaz.

YÜZEY BASINCI (tutarlı düğüm kuvveti)
-------------------------------------
f_a = −p ∫_Γ N_a n_dış dA. tet10 yüzü 6 düğümlü ikinci dereceden üçgendir;
x(r, s) = Σ N̂_a(r, s) x_a, n dA = (x_r × x_s) dr ds (yön düzeltmesi aşağıda).
N̂_a 2., x_r × x_s 2. derece → integrand 4. derece; Dunavant 6 noktalı
4. derece kuralı KESİNDİR (D. A. Dunavant, "High degree efficient
symmetrical Gaussian quadrature rules for the triangle", *Int. J. Numer.
Methods Eng.* 21 (1985) 1129–1148, 4. derece kural; bekçi testte ≤4. derece
tek terimlileri kesin integre ettiğini ölçer). Yön: yüz köşe sırası
(``hrma.mesh.topology.TET_FACES``, ccx F1..F4) pozitif hacimli elemanda
İÇE bakar; dış yön, yüz merkezinin karşı köşeye göre konumuyla eleman eleman
DOĞRULANIR (ters numaralı yüz sessizce ters basınç uygulamaz). Düz yüzde
bilinen kapalı biçim: köşe düğümlerine 0, orta düğümlere p·A/3 (bekçi).

GÖVDE KUVVETİ
-------------
f_a = ∫_Ω N_a b dV, 4 noktalı Gauss (düz kenarlı elemanda kesin; Σ_a f_a = b·V).
"""

from __future__ import annotations

import math

import numpy as np
import scipy.sparse as sp

from hrma.fea3d.elements_tet10 import (GAUSS4_POINTS, GAUSS4_WEIGHTS,
                                       Tet10Error, check_jacobians,
                                       element_stiffness, jacobians,
                                       shape_functions)
from hrma.mesh.topology import TET10_FACE_NODES

__all__ = [
    'DUNAVANT6_POINTS', 'DUNAVANT6_WEIGHTS', 'ASSEMBLY_CHUNK',
    'StiffnessPattern', 'stiffness_pattern', 'assemble_stiffness',
    'pressure_load', 'body_force_load', 'nodal_force_load',
    'tri6_shape_functions',
]

#: Toplama blok boyu (eleman). Sonucu değiştirmez (bekçi: 1 ve 7 ile aynı K),
#: yalnız ara belleği sınırlar: 30×30×8 bayt × 2048 ≈ 15 MB.
ASSEMBLY_CHUNK = 2048

_D1 = 0.445948490915965
_D2 = 0.091576213509771
#: Dunavant 6 noktalı 4. derece üçgen kuralı (r, s); ağırlıklar başvuru
#: üçgen alanı 1/2 ile çarpılmış.
DUNAVANT6_POINTS = np.array([[_D1, _D1], [1 - 2 * _D1, _D1], [_D1, 1 - 2 * _D1],
                             [_D2, _D2], [1 - 2 * _D2, _D2], [_D2, 1 - 2 * _D2]])
DUNAVANT6_WEIGHTS = 0.5 * np.array([0.223381589678011] * 3
                                   + [0.109951743655322] * 3)


def tri6_shape_functions(rs):
    """6 düğümlü üçgen: N (P, 6) ve ∂N/∂(r, s) (P, 6, 2).

    Düğüm sırası (a, b, c, orta ab, orta bc, orta ca); a ↔ (0,0), b ↔ (1,0),
    c ↔ (0,1). ``TET10_FACE_NODES`` aynı sırayı kullanır.
    """
    rs = np.atleast_2d(np.asarray(rs, dtype=float))
    r, s = rs[:, 0], rs[:, 1]
    t = 1.0 - r - s
    N = np.stack([t * (2 * t - 1), r * (2 * r - 1), s * (2 * s - 1),
                  4 * t * r, 4 * r * s, 4 * s * t], axis=1)
    dr = np.stack([-(4 * t - 1), 4 * r - 1, np.zeros_like(r),
                   4 * (t - r), 4 * s, -4 * s], axis=1)
    ds = np.stack([-(4 * t - 1), np.zeros_like(r), 4 * s - 1,
                   -4 * r, 4 * r, 4 * (t - s)], axis=1)
    return N, np.stack([dr, ds], axis=2)


class StiffnessPattern:
    """Blok seyrekliği: ``indptr``, ``indices`` (düğüm düzeyi) ve her
    (eleman, a, b) yerel bloğun hedef konumu ``pos`` (E, 10, 10)."""

    def __init__(self, indptr, indices, pos, n_nodes):
        self.indptr = indptr
        self.indices = indices
        self.pos = pos
        self.n_nodes = int(n_nodes)

    @property
    def n_blocks(self):
        return int(self.indices.shape[0])

    @property
    def nnz(self):
        return 9 * self.n_blocks


def stiffness_pattern(elems: np.ndarray, n_nodes: int) -> StiffnessPattern:
    """Düğüm çifti seyrekliği (CSR sırası) ve yerel → global blok haritası."""
    elems = np.asarray(elems, dtype=np.int64)
    a = elems[:, :, None]
    b = elems[:, None, :]
    anahtar = (a * n_nodes + b).reshape(-1)
    tekil, pos = np.unique(anahtar, return_inverse=True)
    satir = tekil // n_nodes
    sutun = tekil - satir * n_nodes
    indptr = np.zeros(n_nodes + 1, dtype=np.int64)
    np.cumsum(np.bincount(satir, minlength=n_nodes), out=indptr[1:])
    tip = np.int32 if tekil.size < np.iinfo(np.int32).max else np.int64
    return StiffnessPattern(indptr.astype(tip), sutun.astype(tip),
                            pos.reshape(elems.shape[0], 10, 10).astype(tip),
                            n_nodes)


def assemble_stiffness(nodes: np.ndarray, elems: np.ndarray, D,
                       chunk: int = ASSEMBLY_CHUNK, pattern=None):
    """Global K (CSR, 3N × 3N).

    ``D``: (6, 6) tek malzeme, ya da ``(D_listesi (M, 6, 6), malzeme_indeksi
    (E,))`` çifti. Jakobiyen bekçisi her blokta koşar.
    """
    nodes = np.asarray(nodes, dtype=float)
    elems = np.asarray(elems, dtype=np.int64)
    if int(chunk) < 1:
        raise Tet10Error('chunk ≥ 1 olmalı')
    if pattern is None:
        pattern = stiffness_pattern(elems, nodes.shape[0])
    if isinstance(D, tuple):
        D_list, m_idx = np.asarray(D[0], float), np.asarray(D[1], np.int64)
    else:
        D_list, m_idx = np.asarray(D, float)[None], None
    veri = np.zeros((pattern.n_blocks, 3, 3))
    for i in range(0, elems.shape[0], int(chunk)):
        e = elems[i:i + int(chunk)]
        X = nodes[e]
        De = D_list[0] if m_idx is None else D_list[m_idx[i:i + int(chunk)]]
        Ke = element_stiffness(X, De, offset=i)              # (c, 30, 30)
        bloklar = Ke.reshape(-1, 10, 3, 10, 3).transpose(0, 1, 3, 2, 4)
        np.add.at(veri, pattern.pos[i:i + int(chunk)].reshape(-1),
                  bloklar.reshape(-1, 3, 3))
    n = 3 * nodes.shape[0]
    K = sp.bsr_matrix((veri, pattern.indices, pattern.indptr),
                      shape=(n, n), blocksize=(3, 3))
    return K.tocsr()


def _yuz_kuvvetleri(nodes, elems, faces):
    """Birim basınç için yüz başına tutarlı kuvvet (k, 6, 3) ve düğümleri (k, 6).

    Kuvvet = −∫ N_a n_dış dA (p = 1 Pa). Dış yön elemanın karşı köşesine
    göre doğrulanır.
    """
    faces = np.asarray(faces, dtype=np.int64)
    yerel = np.array(TET10_FACE_NODES)[faces[:, 1]]          # (k, 6)
    dug = np.take_along_axis(elems[faces[:, 0]], yerel, axis=1)
    Xf = nodes[dug]                                          # (k, 6, 3)
    N, dN = tri6_shape_functions(DUNAVANT6_POINTS)
    f = np.zeros((faces.shape[0], 6, 3))
    for q in range(DUNAVANT6_POINTS.shape[0]):
        xr = np.einsum('a,kam->km', dN[q, :, 0], Xf)
        xs = np.einsum('a,kam->km', dN[q, :, 1], Xf)
        ndA = np.cross(xr, xs)                               # köşe sırası yönünde
        f += DUNAVANT6_WEIGHTS[q] * N[q][None, :, None] * ndA[:, None, :]
    # Yön: yüz köşe sırası İÇE bakmalı; karşı köşe ile doğrula.
    karsi = 6 - np.array([sum(t) for t in
                          (tuple(r[:3]) for r in TET10_FACE_NODES)])
    x_karsi = nodes[elems[faces[:, 0], karsi[faces[:, 1]]]]
    merkez = Xf[:, :3].mean(axis=1)
    alan_vek = f.sum(axis=1)                                 # = ∫ n dA
    ice = np.einsum('km,km->k', alan_vek, x_karsi - merkez)
    if np.any(ice <= 0.0):
        raise Tet10Error(
            f'{int(np.count_nonzero(ice <= 0.0))} yüzün yönü doğrulanamadı '
            '(köşe sırası içe bakmıyor ya da yüz dejenere) — basınç '
            'uygulanmaz')
    # İçe bakan ∫N n dA; dış normal tersidir: f_a = −p ∫ N_a n_dış = +p ∫ N_a n_iç
    return f, dug


def pressure_load(nodes, elems, faces, pressure: float) -> np.ndarray:
    """Yüz kümesine düzgün basınç p [Pa] → global kuvvet vektörü (3N,).

    ``faces`` (k, 2) [eleman, yerel_yüz]. t = −p·n_dış.
    """
    p = float(pressure)
    if not math.isfinite(p):
        raise Tet10Error('basınç sonlu olmalı')
    nodes = np.asarray(nodes, dtype=float)
    elems = np.asarray(elems, dtype=np.int64)
    f, dug = _yuz_kuvvetleri(nodes, elems, faces)
    F = np.zeros((nodes.shape[0], 3))
    np.add.at(F, dug.reshape(-1), p * f.reshape(-1, 3))
    return F.reshape(-1)


def body_force_load(nodes, elems, elem_ids, force_density) -> np.ndarray:
    """Hacimsel kuvvet b [N/m³] (3,) → (3N,), 4 noktalı Gauss."""
    b = np.asarray(force_density, dtype=float).reshape(3)
    if not np.all(np.isfinite(b)):
        raise Tet10Error('gövde kuvveti sonlu olmalı')
    nodes = np.asarray(nodes, dtype=float)
    e = np.asarray(elems, dtype=np.int64)[np.asarray(elem_ids, dtype=np.int64)]
    X = nodes[e]
    check_jacobians(X)
    N, dN = shape_functions(GAUSS4_POINTS)
    agirlik = np.zeros((e.shape[0], 10))
    for g in range(4):
        _, detJ = jacobians(X, dN[g])
        agirlik += GAUSS4_WEIGHTS[g] * detJ[:, None] * N[g][None, :]
    F = np.zeros((nodes.shape[0], 3))
    np.add.at(F, e.reshape(-1), agirlik.reshape(-1, 1) * b[None, :])
    return F.reshape(-1)


def nodal_force_load(n_nodes: int, node_ids, force) -> np.ndarray:
    """Her düğüme aynı kuvvet [N] (3,) → (3N,)."""
    v = np.asarray(force, dtype=float).reshape(3)
    if not np.all(np.isfinite(v)):
        raise Tet10Error('düğüm kuvveti sonlu olmalı')
    F = np.zeros((int(n_nodes), 3))
    np.add.at(F, np.asarray(node_ids, dtype=np.int64), v[None, :])
    return F.reshape(-1)
