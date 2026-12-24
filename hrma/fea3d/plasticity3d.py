"""Akma sonrası (elastoplastik) çözüm: J2 + kinematik pekleşme, çevrimli yük.

V310 / A8 ASTAR ÖMRÜ. İki katman:

1. MALZEME (``ElastoPlasticTable``, ``return_map``) — üç boyutlu, 6 bileşenli
   Voigt (xx, yy, zz, xy, xz, yz; kayma birim uzaması mühendislik γ'sı).
   Akma: f = √(3/2)·‖s − a‖ − σ_y(T). Kinematik pekleşme Armstrong–Frederick
   (Chaboche tek terim): a = (2/3)·C(T)·α, dα = dε_p − γ(T)·α·dp. γ = 0 iken
   çift doğrulu (Prager) model. İzotrop pekleşme YOKTUR: σ_y, C, γ oturmuş
   çevrimin değerleridir (beyanlı).
   Örtük Euler: tek bilinmeyen dp,
       q(ζ) = σ_y + 3G·dp + C·θ·dp,  θ = 1/(1 + γ·dp),
       ζ = s_deneme − (2/3)·C·θ·α_n,  q(·) = √(3/2)‖·‖
   (Simo & Hughes, "Computational Inelasticity", 1998, böl. 3'ün radyal
   dönüşünün Armstrong–Frederick hâli; bağıntılar burada türetildi, tutarlı
   teğet sayısal türevle sınanır: tests/fea3d/test_plastisite3d.py).

2. KESİT (``SectionModel``, ``solve_cycle``) — 6 düğümlü üçgen,
   GENELLEŞTİRİLMİŞ DÜZLEM birim uzama: ε_zz = e₀ bütün kesitte aynı tek
   bilinmeyen; ∫σ_zz dA = verilen eksenel kuvvet. Prizmatik kanal sektöründe
   3B sektörün kendisidir (z'den bağımsız alan); boğazın boyuna eğriliği
   yoktur. 3 noktalı Gauss kuralı: tek kat C3D15 ağ aynı ayrık çözümü verir
   (CalculiX ikinci yolu bunu kullanır).

Isıl birim uzama tablosu ``eps_th(T)`` doğrudan verilir (T_ref'te 0): kriyojen
aralıkta α sabit olmadığından ortalama α girilmez.
Birimler SI (m, Pa, K).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional, Sequence

import numpy as np
import scipy.sparse as sp
from scipy.sparse.linalg import splu

__all__ = ['PlasticityError', 'ElastoPlasticTable', 'return_map',
           'uniaxial_cycle', 'SectionModel', 'SectionState', 'LoadPoint',
           'solve_path', 'tri6_mesh', 'gauss_points', 'nodal_average',
           'equivalent_strain_range']

#: Voigt sırası xx, yy, zz, xy, xz, yz (``elements_tet10`` ile aynı).
_DEV = np.eye(6)
_DEV[:3, :3] -= 1.0 / 3.0
#: s:s = Σ s_i² (ilk üç) + 2 Σ s_i² (kayma) — gerilme benzeri Voigt çarpanı.
_SW = np.array([1.0, 1.0, 1.0, 2.0, 2.0, 2.0])
#: Newton sınırları (HRMA seçimi): yakınsama bağıl kalıntı ve tavanlar.
NEWTON_RTOL = 1e-8
NEWTON_MAX_ITER = 25
MAX_BISECTIONS = 8


class PlasticityError(RuntimeError):
    """Girdi geçersiz ya da çevrimli çözüm yakınsamadı."""


# ---------------------------------------------------------------------------
# Malzeme
# ---------------------------------------------------------------------------
def _tablo(x, ad):
    a = np.asarray(x, dtype=float)
    if a.ndim == 0:
        a = np.array([[293.15, float(a)]])
    if a.ndim != 2 or a.shape[1] != 2 or np.any(np.diff(a[:, 0]) <= 0) \
            or not np.all(np.isfinite(a)):
        raise PlasticityError(f'{ad}: artan sıcaklıklı (T, değer) tablosu değil')
    return a


@dataclass(frozen=True)
class ElastoPlasticTable:
    """Sıcaklığa bağlı J2 malzemesi. Her alan sabit sayı ya da (T_K, değer)
    satırlarıdır; tablo dışında uç değer TUTULUR ve ``T_range`` dışına
    çıkılırsa çözücü bunu bildirir (``SectionState.info``)."""
    name: str
    E: object
    nu: float
    eps_th: object                      # (T, ε_ısıl); T_ref'te sıfır
    sigma_y: object
    C: object                           # kinematik modül [Pa] (tek eksenli)
    gamma: object = 0.0                 # Armstrong–Frederick geri dönüş terimi
    T_range: tuple = (0.0, 1e9)
    source: str = ''

    def __post_init__(self):
        for ad in ('E', 'eps_th', 'sigma_y', 'C', 'gamma'):
            object.__setattr__(self, ad, _tablo(getattr(self, ad), ad))
        if np.any(self.E[:, 1] <= 0) or np.any(self.sigma_y[:, 1] <= 0):
            raise PlasticityError(f'{self.name}: E ve σ_y pozitif olmalı')
        if np.any(self.C[:, 1] < 0) or np.any(self.gamma[:, 1] < 0):
            raise PlasticityError(f'{self.name}: C, γ negatif olamaz')
        if not 0.0 <= self.nu < 0.5:
            raise PlasticityError(f'{self.name}: ν [0, 0,5) dışında')

    def at(self, T):
        """T (…,) → sözlük: E, G, K, sy, C, g, eth."""
        T = np.asarray(T, dtype=float)
        al = lambda t: np.interp(T, t[:, 0], t[:, 1])       # noqa: E731
        E = al(self.E)
        return {'E': E, 'G': E / (2 * (1 + self.nu)),
                'K': E / (3 * (1 - 2 * self.nu)), 'sy': al(self.sigma_y),
                'C': al(self.C), 'g': al(self.gamma), 'eth': al(self.eps_th)}


def _q(s):
    return np.sqrt(1.5 * np.einsum('...i,i,...i->...', s, _SW, s))


def return_map(eps, eps_p, alpha, prop, tangent=True):
    """Örtük Euler gerilme güncellemesi.

    ``eps`` (n, 6) toplam birim uzama (γ mühendislik), ``eps_p`` ve ``alpha``
    (n, 6) önceki adımın plastik birim uzaması ve geri gerilme birim uzaması
    (ikisi de TENSÖR kaymalı, iz = 0). ``prop``: ``ElastoPlasticTable.at``.
    Dönüş: σ (n, 6), ε_p, α, dp (n,), D (n, 6, 6) ya da None."""
    G, K, sy, C, g = (prop[k] for k in ('G', 'K', 'sy', 'C', 'g'))
    ev = eps[:, :3].sum(axis=1) - 3.0 * prop['eth']
    e = eps.copy()
    e[:, 3:] *= 0.5                                   # tensör kayması
    e[:, :3] -= eps[:, :3].sum(axis=1)[:, None] / 3.0
    s_tr = 2.0 * G[:, None] * (e - eps_p)
    q0 = _q(s_tr - (2.0 / 3.0) * C[:, None] * alpha)
    ak = q0 > sy * (1.0 + 1e-12)
    dp = np.zeros(eps.shape[0])
    if np.any(ak):
        i = np.nonzero(ak)[0]
        Gi, Ci, gi, syi = G[i], C[i], g[i], sy[i]
        x = (q0[i] - syi) / (3 * Gi + Ci)
        A = (2.0 / 3.0) * Ci[:, None] * alpha[i]
        # F(0) > 0 ve F(x_üst) ≤ 0 (q(ζ) ≤ q(s_deneme) + C·√(3/2)... üst
        # sınır): Newton bu aralığın dışına çıkarsa ikiye bölme.
        lo = np.zeros_like(x)
        hi = (_q(s_tr[i]) + _q(A) - syi) / (3 * Gi) * (1 + 1e-12) + 1e-30
        x = np.clip(x, lo, hi)
        olc_ = syi + _q(s_tr[i])             # yuvarlama ölçeği
        for _ in range(100):
            th = 1.0 / (1.0 + gi * x)
            z = s_tr[i] - th[:, None] * A
            q = _q(z)
            F = q - syi - 3 * Gi * x - Ci * th * x
            hata = np.abs(F) / olc_
            if np.max(hata) < 1e-12:
                break
            lo = np.where(F > 0, x, lo)
            hi = np.where(F > 0, hi, x)
            nh = z / q[:, None]
            na = np.einsum('ni,i,ni->n', nh, _SW, A) * 1.5
            dF = gi * th**2 * na - 3 * Gi - Ci * th**2
            y = x - F / np.where(np.abs(dF) > 0, dF, -1.0)
            ic = (y > lo) & (y < hi) & np.isfinite(y)
            x = np.where(hata < 1e-13, x, np.where(ic, y, 0.5 * (lo + hi)))
        else:
            if np.max(hata) > 1e-8:
                raise PlasticityError('gerilme güncellemesi yakınsamadı')
        dp[i] = x
    th = 1.0 / (1.0 + g * dp)
    z = s_tr - (2.0 / 3.0) * (C * th)[:, None] * alpha
    q = _q(z)
    nh = np.where(ak[:, None], z / np.where(q > 0, q, 1.0)[:, None], 0.0)
    dep = 1.5 * dp[:, None] * nh
    s = s_tr - 2.0 * G[:, None] * dep
    ep2 = eps_p + dep
    al2 = (alpha + dep) * th[:, None]
    sig = s.copy()
    sig[:, :3] += (K * ev)[:, None]
    if not tangent:
        return sig, ep2, al2, dp, None
    # Tutarlı teğet: dσ/dε (ε mühendislik kaymalı).
    n = eps.shape[0]
    M = np.zeros((n, 6, 6))                 # ds/d(s_deneme); tensör bileşenleri
    M[:] = np.eye(6)
    if np.any(ak):
        nw = nh * _SW                       # n̂ : (·) satırı
        na = np.einsum('ni,ni->n', nw, alpha)
        H = 3 * G + C * th**2 - g * C * th**2 * na
        r = np.where(ak, 1.5 / H, 0.0)      # ddp = r · n̂:ds_deneme
        b = np.where(ak, 3 * G * dp / np.where(q > 0, q, 1.0), 0.0)
        Pn = np.eye(6) - 1.5 * nh[:, :, None] * nw[:, None, :]
        ic = np.eye(6) + (2.0 / 3.0) * (C * g * th**2 * r)[:, None, None] \
            * alpha[:, :, None] * nw[:, None, :]
        M = M - (3 * G * r)[:, None, None] * nh[:, :, None] * nw[:, None, :] \
            - b[:, None, None] * np.einsum('nij,njk->nik', Pn, ic)
    T = _DEV.copy()
    T[3:, 3:] *= 0.5                        # γ → tensör kayması
    D = 2.0 * G[:, None, None] * np.einsum('nij,jk->nik', M, T)
    D[:, :3, :3] += K[:, None, None]
    return sig, ep2, al2, dp, D


def uniaxial_cycle(mat: ElastoPlasticTable, eps_axial, T_K):
    """Tek eksenli gerilme hâlinde (yanal serbest) birim uzama güdümlü yol.
    ``eps_axial`` MEKANİK (ısıl payı düşülmüş) eksenel birim uzama dizisi.
    Dönüş: σ_xx dizisi, plastik eksenel birim uzama dizisi."""
    T = np.broadcast_to(np.asarray(T_K, float), np.shape(eps_axial))
    ep, al = np.zeros((1, 6)), np.zeros((1, 6))
    yan, sig, pl = 0.0, [], []
    for e, t in zip(np.asarray(eps_axial, float), T):
        pr = {k: np.atleast_1d(v) for k, v in mat.at(np.array([t])).items()}
        eth = float(pr['eth'][0])
        yan = -mat.nu * e if not sig else yan
        for _ in range(60):
            E6 = np.array([[e + eth, yan + eth, yan + eth, 0, 0, 0]])
            s, e2, a2, _, D = return_map(E6, ep, al, pr)
            if abs(s[0, 1]) < 1e-12 * float(pr['E'][0]):
                break
            yan -= s[0, 1] / (D[0, 1, 1] + D[0, 1, 2])
        else:
            raise PlasticityError('tek eksenli yanal denge yakınsamadı')
        ep, al = e2, a2
        sig.append(s[0, 0])
        pl.append(ep[0, 0])
    return np.array(sig), np.array(pl)


# ---------------------------------------------------------------------------
# Kesit ağı (6 düğümlü üçgen)
# ---------------------------------------------------------------------------
_KENAR = ((0, 1), (1, 2), (2, 0))


def tri6_mesh(pm):
    """``cases_channel_wall.PlanarMesh`` → (X (n, 2), T6 (m, 6), kenarlar).
    ``kenarlar`` {etiket: (k, 3)} üç düğümlü sınır kenarları (uç, uç, orta);
    yay kenarında orta düğüm yaya izdüşürülür."""
    t = np.asarray(pm.tri)
    P = np.asarray(pm.pts, float)
    e = np.sort(np.concatenate([t[:, list(k)] for k in _KENAR]), axis=1)
    tek, ters = np.unique(e, axis=0, return_inverse=True)
    ters = np.asarray(ters).reshape(3, -1).T
    orta = 0.5 * (P[tek[:, 0]] + P[tek[:, 1]])
    ken = {}
    for m, (a, b) in enumerate(tek):
        kay = pm.edges.get((int(a), int(b)))
        if kay is None:
            continue
        if kay[1].center is not None:
            c = np.asarray(kay[1].center, float)
            d = orta[m] - c
            R = np.linalg.norm(np.asarray(kay[1].p0, float) - c)
            orta[m] = c + d * (R / np.linalg.norm(d))
        ken.setdefault(kay[0], []).append((a, b, P.shape[0] + m))
    X = np.vstack([P, orta])
    T6 = np.column_stack([t, P.shape[0] + ters]).astype(np.int64)
    return X, T6, {k: np.array(v, dtype=np.int64) for k, v in ken.items()}


#: 3 noktalı kural (derece 2; Strang & Fix) — alan koordinatları.
_G3 = np.array([[2 / 3, 1 / 6, 1 / 6], [1 / 6, 2 / 3, 1 / 6],
                [1 / 6, 1 / 6, 2 / 3]])


def _sekil(L):
    a, b, c = L[:, 0], L[:, 1], L[:, 2]
    N = np.stack([a * (2 * a - 1), b * (2 * b - 1), c * (2 * c - 1),
                  4 * a * b, 4 * b * c, 4 * c * a], axis=1)
    z = np.zeros_like(a)
    # ∂N/∂(ξ, η): ξ = b, η = c, a = 1 − ξ − η
    dx = np.stack([1 - 4 * a, 4 * b - 1, z, 4 * (a - b), 4 * c, -4 * c], 1)
    dy = np.stack([1 - 4 * a, z, 4 * c - 1, -4 * b, 4 * b, 4 * (a - c)], 1)
    return N, np.stack([dx, dy], axis=1)


def gauss_points(X, T6):
    """Dönüş: N (3, 6), dN (m, 3, 2, 6), w (m, 3) [m²], x_g (m, 3, 2)."""
    N, dN = _sekil(_G3)
    J = np.einsum('qia,maj->mqij', dN, X[T6])
    det = J[..., 0, 0] * J[..., 1, 1] - J[..., 0, 1] * J[..., 1, 0]
    if np.any(det <= 0):
        raise PlasticityError('ağda ters dönmüş eleman var')
    inv = np.empty_like(J)
    inv[..., 0, 0], inv[..., 1, 1] = J[..., 1, 1] / det, J[..., 0, 0] / det
    inv[..., 0, 1], inv[..., 1, 0] = -J[..., 0, 1] / det, -J[..., 1, 0] / det
    return N, np.einsum('mqij,qja->mqia', inv, dN), det / 6.0, \
        np.einsum('qa,maj->mqj', N, X[T6])


def nodal_average(T6, n, deger):
    """Gauss değerlerini (m, 3, …) doğrusal dış değerlemeyle düğüme taşır ve
    alan ağırlıksız ortalar (yalnız görüntü ve nokta okuma)."""
    A = np.linalg.inv(_G3)                      # Gauss → köşe
    k = np.einsum('ij,mj...->mi...', A, deger)
    o = np.stack([0.5 * (k[:, i] + k[:, j]) for i, j in _KENAR], axis=1)
    v = np.concatenate([k, o], axis=1)
    top = np.zeros((n,) + v.shape[2:])
    say = np.zeros(n)
    np.add.at(top, T6.ravel(), v.reshape((-1,) + v.shape[2:]))
    np.add.at(say, T6.ravel(), 1.0)
    # Alt küme elemanlarında dışarıda kalan düğüm NaN döner.
    with np.errstate(invalid='ignore'):
        return top / say.reshape((-1,) + (1,) * (v.ndim - 2))


# ---------------------------------------------------------------------------
# Kesit modeli ve çevrimli çözüm
# ---------------------------------------------------------------------------
@dataclass
class LoadPoint:
    """Yük yolunun bir noktası; aradaki yol doğrusaldır.
    ``temperature`` (n_düğüm,) ya da tek sayı; ``pressures`` {etiket: Pa}."""
    name: str
    temperature: object
    pressures: dict = field(default_factory=dict)
    axial_force_n: float = 0.0
    time_s: float = 0.0


@dataclass
class SectionState:
    """Yolun her noktasındaki çözüm. ``u`` (k, n, 2), ``e0`` (k,), Gauss
    alanları (k, m, 3, 6): ``eps`` toplam (γ mühendislik), ``sig``,
    ``eps_p`` (tensör kayması), ``p`` (k, m, 3) birikmiş plastik uzama."""
    names: list
    times: np.ndarray
    u: np.ndarray
    e0: np.ndarray
    eps: np.ndarray
    sig: np.ndarray
    eps_p: np.ndarray
    p: np.ndarray
    T: np.ndarray
    info: dict


class SectionModel:
    """Genelleştirilmiş düzlem birim uzamalı kesit.

    ``materials`` {ad: ElastoPlasticTable}, ``region`` (m,) eleman malzeme adı.
    ``mirrors``: [(düğümler, normal (2,))] — düzleme dik yer değiştirme 0.
    ``fixed``: [(düğümler, bileşen 0/1)]. ``plane_strain`` → e₀ = 0."""

    def __init__(self, X, T6, edges, materials, region, mirrors=(), fixed=(),
                 plane_strain=False):
        self.X, self.T6, self.edges = np.asarray(X, float), T6, edges
        self.materials, self.region = materials, np.asarray(region)
        self.plane_strain = bool(plane_strain)
        self.N, self.dN, self.w, self.xg = gauss_points(self.X, T6)
        n, m = self.X.shape[0], T6.shape[0]
        self.n, self.m = n, m
        self.grup = {a: np.nonzero(self.region == a)[0]
                     for a in np.unique(self.region)}
        for a in self.grup:
            if a not in materials:
                raise PlasticityError(f'malzeme tanımsız: {a}')
        # Kısıtlar: u = P q
        ser = np.ones(2 * n, dtype=bool)
        rot = {}
        for ids, b in fixed:
            ser[2 * np.asarray(ids) + int(b)] = False
        for ids, nn in mirrors:
            nn = np.asarray(nn, float) / np.linalg.norm(nn)
            for i in np.asarray(ids):
                rot[int(i)] = nn
        sat, sut, deg, k = [], [], [], 0
        for i in range(n):
            if i in rot:
                nn = rot[i]
                t = np.array([-nn[1], nn[0]])
                if not (ser[2 * i] and ser[2 * i + 1]):
                    continue                    # hem ayna hem sabit → sabit
                sat += [2 * i, 2 * i + 1]
                sut += [k, k]
                deg += [t[0], t[1]]
                k += 1
                continue
            for b in (0, 1):
                if ser[2 * i + b]:
                    sat.append(2 * i + b)
                    sut.append(k)
                    deg.append(1.0)
                    k += 1
        self.P = sp.csr_matrix((deg, (sat, sut)), shape=(2 * n, k))
        d = np.empty((m, 12), dtype=np.int64)
        d[:, 0::2], d[:, 1::2] = 2 * T6, 2 * T6 + 1
        self.dof = d
        self._I = np.repeat(d, 12, axis=1).ravel()
        self._J = np.tile(d, (1, 12)).ravel()
        B = np.zeros((m, 3, 6, 12))
        B[:, :, 0, 0::2] = self.dN[:, :, 0]
        B[:, :, 1, 1::2] = self.dN[:, :, 1]
        B[:, :, 3, 0::2] = self.dN[:, :, 1]
        B[:, :, 3, 1::2] = self.dN[:, :, 0]
        self.B = B[:, :, [0, 1, 2, 3], :]       # xz, yz sıfır
        self._fp = {t: self._kenar_kuvveti(k) for t, k in edges.items()}

    def _kenar_kuvveti(self, ken):
        """Birim basıncın düğüm kuvveti (basınç elemanın içine bastırır)."""
        f = np.zeros(2 * self.n)
        gx, gw = np.polynomial.legendre.leggauss(3)
        N = np.stack([gx * (gx - 1) / 2, gx * (gx + 1) / 2, 1 - gx**2], 1)
        dN = np.stack([gx - 0.5, gx + 0.5, -2 * gx], 1)
        ic = self._komsu(ken)
        for (a, b, c), g in zip(ken, ic):
            x = self.X[[a, b, c]]
            t = dN @ x
            nn = np.stack([t[:, 1], -t[:, 0]], 1)
            if np.dot(nn[1], g - x[2]) < 0:     # içe dönük normal
                nn = -nn
            F = np.einsum('q,qa,qi->ai', gw, N, nn)
            for j, i in enumerate((a, b, c)):
                f[2 * i:2 * i + 2] += F[j]
        return f

    def _komsu(self, ken):
        kom = {}
        for t in self.T6:
            g = self.X[t[:3]].mean(axis=0)
            for i in range(3):
                kom[int(t[3 + i])] = g
        return [kom[int(c)] for _, _, c in ken]

    def unit_pressure_area(self, tag):
        return float(np.linalg.norm(self._fp[tag].reshape(-1, 2).sum(axis=0)))

    # ---- tek adım ---------------------------------------------------------
    def _prop(self, Tg):
        out = {k: np.empty((self.m, 3)) for k in ('E', 'G', 'K', 'sy', 'C',
                                                  'g', 'eth')}
        for a, e in self.grup.items():
            for k, v in self.materials[a].at(Tg[e]).items():
                out[k][e] = v
        return {k: v.reshape(-1) for k, v in out.items()}

    def _birim(self, u, e0):
        ue = u.reshape(-1)[self.dof]
        eps = np.zeros((self.m, 3, 6))
        eps[:, :, :4] = np.einsum('mqij,mj->mqi', self.B, ue)
        eps[:, :, 2] = e0
        return eps

    def _newton(self, u, e0, ep, al, prop, fdis, Fz):
        P, B, w = self.P, self.B, self.w
        ref = None
        tarih = []
        for it in range(NEWTON_MAX_ITER + 1):
            eps = self._birim(u, e0)
            try:
                sig, e2, a2, dp, D = return_map(
                    eps.reshape(-1, 6), ep.reshape(-1, 6), al.reshape(-1, 6),
                    prop)
            except PlasticityError:
                return None                     # ıraksayan deneme → adım böl
            s4 = sig.reshape(self.m, 3, 6)[:, :, :4]
            fe = np.einsum('mq,mqij,mqi->mj', w, B, s4)
            fi = np.bincount(self.dof.ravel(), fe.ravel(), 2 * self.n)
            Nz = float(np.sum(w * s4[:, :, 2]))
            r = P.T @ (fdis - fi)
            rz = Fz - Nz
            olc = float(np.sum(w)) * float(np.max(prop['sy']))
            boy = math.sqrt(float(np.sum(w)))
            # Ölçek: eleman kuvvetlerinin (birbirini götürmeden) toplamı;
            # gerilmesiz hâlde yuvarlama gürültüsü σ_y ölçeğiyle tabanlanır.
            ref = max(np.linalg.norm(np.bincount(
                self.dof.ravel(), np.abs(fe).ravel(), 2 * self.n)),
                np.linalg.norm(fdis), 1e-3 * olc / boy)
            hata = np.linalg.norm(r) / ref
            hz = 0.0 if self.plane_strain else abs(rz) / olc
            tarih.append(max(hata, hz))
            if max(hata, hz) < NEWTON_RTOL:
                return u, e0, eps, sig, e2, a2, dp, tarih
            if it == NEWTON_MAX_ITER or not np.isfinite(hata) or (
                    it > 6 and tarih[-1] > 1e3 * min(tarih)):
                return None
            D4 = D.reshape(self.m, 3, 6, 6)[:, :, :4, :4] \
                * w[:, :, None, None]
            DB = np.einsum('mqij,mqjk->mqik', D4, B)
            Ke = np.einsum('mqij,mqik->mjk', B, DB)
            K = sp.csr_matrix((Ke.ravel(), (self._I, self._J)),
                              shape=(2 * self.n, 2 * self.n))
            lu = splu((P.T @ K @ P).tocsc())
            if self.plane_strain:
                u = u + (P @ lu.solve(r)).reshape(-1, 2)
                continue
            kue = P.T @ np.bincount(self.dof.ravel(), np.einsum(
                'mqij,mqi->mj', B, D4[:, :, :, 2]).ravel(), 2 * self.n)
            keu = P.T @ np.bincount(
                self.dof.ravel(), DB[:, :, 2].sum(axis=1).ravel(), 2 * self.n)
            kee = float(D4[:, :, 2, 2].sum())
            c = lu.solve(np.column_stack([r, kue]))
            de = (rz - keu @ c[:, 0]) / (kee - keu @ c[:, 1])
            u = u + (P @ (c[:, 0] - de * c[:, 1])).reshape(-1, 2)
            e0 = e0 + de
        return None


def _dis_kuvvet(m: SectionModel, bas):
    f = np.zeros(2 * m.n)
    for t, p in bas.items():
        if t not in m._fp:
            raise PlasticityError(f'basınç kenarı yok: {t}')
        f += p * m._fp[t]
    return f


def solve_path(m: SectionModel, path: Sequence[LoadPoint],
               initial: Optional[LoadPoint] = None, max_strain_step=None,
               ) -> SectionState:
    """Yük yolunu sırayla çözer. ``initial`` gerilmesiz başlangıç (yoksa
    yolun ilk noktası: orada gerilme sıfır kabul edilir). ``max_strain_step``
    verilirse ısıl birim uzama değişimi bunu aşan adım bölünür. Newton
    yakınsamazsa adım ikiye bölünür (en çok ``MAX_BISECTIONS`` kez)."""
    bas = path[0] if initial is None else initial
    Tn = np.broadcast_to(np.asarray(bas.temperature, float), (m.n,)).copy()
    pn = dict(bas.pressures)
    Fn = float(bas.axial_force_n)
    u, e0 = np.zeros((m.n, 2)), 0.0
    ep, al = np.zeros((m.m, 3, 6)), np.zeros((m.m, 3, 6))
    p = np.zeros((m.m, 3))
    Tg0 = np.einsum('qa,ma->mq', m.N, Tn[m.T6])
    eth0 = m._prop(Tg0)['eth']
    kay = {k: [] for k in ('u', 'e0', 'eps', 'sig', 'eps_p', 'p', 'T')}
    say = {'newton': 0, 'steps': 0, 'bisections': 0, 'histories': []}
    disi = set()
    for hedef in path:
        T1 = np.broadcast_to(np.asarray(hedef.temperature, float), (m.n,))
        etk = set(pn) | set(hedef.pressures)
        for a, e in m.grup.items():
            lo, hi = m.materials[a].T_range
            t = T1[np.unique(m.T6[e])]
            if t.min() < lo - 1e-9 or t.max() > hi + 1e-9:
                disi.add(a)
        nb = 1
        if max_strain_step:
            eg = m._prop(np.einsum('qa,ma->mq', m.N, T1[m.T6]))['eth']
            es = m._prop(np.einsum('qa,ma->mq', m.N, Tn[m.T6]))['eth']
            nb = max(1, int(math.ceil(np.max(np.abs(eg - es))
                                      / max_strain_step)))
        s, ds, bol = 0.0, 1.0 / nb, 0
        while s < 1.0 - 1e-12:
            s1 = min(1.0, s + ds)
            T = Tn + s1 * (T1 - Tn)
            pr = {t: pn.get(t, 0.0) + s1 * (hedef.pressures.get(t, 0.0)
                                            - pn.get(t, 0.0)) for t in etk}
            Fz = Fn + s1 * (hedef.axial_force_n - Fn)
            prop = m._prop(np.einsum('qa,ma->mq', m.N, T[m.T6]))
            prop['eth'] = prop['eth'] - eth0
            r = m._newton(u, e0, ep, al, prop, _dis_kuvvet(m, pr), Fz)
            if r is None:
                bol += 1
                say['bisections'] += 1
                if bol > MAX_BISECTIONS:
                    raise PlasticityError(
                        f'{hedef.name}: {MAX_BISECTIONS} bölmede yakınsamadı')
                ds *= 0.5
                continue
            u, e0, eps, sig, e2, a2, dp, th = r
            ep, al = e2.reshape(ep.shape), a2.reshape(al.shape)
            p = p + dp.reshape(p.shape)
            say['newton'] += len(th) - 1
            say['steps'] += 1
            say['histories'].append(th)
            s = s1
        Tn, pn, Fn = np.array(T1), dict(hedef.pressures), \
            float(hedef.axial_force_n)
        for k, v in (('u', u), ('e0', e0), ('eps', eps), (
                'sig', sig.reshape(m.m, 3, 6)), ('eps_p', ep), ('p', p),
                ('T', Tn)):
            kay[k].append(np.array(v))
    say['outside_material_table'] = sorted(disi)
    return SectionState([h.name for h in path],
                        np.array([h.time_s for h in path]),
                        **{k: np.array(v) for k, v in kay.items()}, info=say)


def equivalent_strain_range(eps, sig, E, nu):
    """Bir çevrimin k anı arasındaki en büyük eşdeğer birim uzama aralığı.

    Δε_eş = √(2/3·Δe:Δe) + (1 − 2ν)/3·Δσ_vM/E  (Δe: toplam birim uzama
    aralığının sapma kısmı). İkinci terim elastik payı tek eksenli deneyin
    boyuna uzamasına çevirir: tek eksenli hâlde Δε_eş = Δε_boyuna AYNEN
    (elastik + plastik), LCF deneyinin okuduğu nicelik budur. ``eps`` ve
    ``sig`` (k, …, 6); ``E`` son boyutsuz yayınlanır. Dönüş: aralık (…),
    en büyük çiftin an numaraları (…, 2)."""
    e = np.array(eps, float)
    e[..., 3:] *= 0.5
    e[..., :3] -= e[..., :3].sum(axis=-1, keepdims=True) / 3.0
    s = np.array(sig, float)
    s[..., :3] -= s[..., :3].sum(axis=-1, keepdims=True) / 3.0
    k = e.shape[0]
    en = np.zeros(e.shape[1:-1])
    cift = np.zeros(e.shape[1:-1] + (2,), dtype=int)
    for i in range(k):
        for j in range(i + 1, k):
            de, ds = e[j] - e[i], s[j] - s[i]
            r = np.sqrt(2.0 / 3.0 * np.einsum('...i,i,...i->...', de, _SW, de)
                        ) + (1 - 2 * nu) / 3.0 * _q(ds) / E
            b = r > en
            en = np.where(b, r, en)
            cift[b] = (i, j)
    return en, cift
