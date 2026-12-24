"""Gerilme geri kazanımı — Gauss gerilmesi, düğüm gerilmesi (SPR / ortalama),
von Mises (F1a kalem 5).

İKİ YOL (hangisinin kullanıldığı sonuçta BEYAN edilir)
------------------------------------------------------
1. ``'spr'`` (birincil): Zienkiewicz–Zhu süperyakınsak yama geri kazanımı
   (O. C. Zienkiewicz, J. Z. Zhu, "The superconvergent patch recovery and a
   posteriori error estimates. Part 1: The recovery technique", *Int. J.
   Numer. Methods Eng.* 33 (1992) 1331–1364). Her KÖŞE düğümünün yaması =
   o köşeyi taşıyan elemanlar; örnekler yamanın 4 noktalı Gauss
   gerilmeleri; bileşen bileşen TAM İKİNCİ DERECE polinom (10 terim — tet10
   yer değiştirmesinin derecesi; ZZ 1992 kuralı) en küçük kareler fiti;
   koordinatlar yama merkezine taşınıp yama boyuyla ölçeklenir (koşul
   sayısı). Köşe değeri fitin köşedeki değeri; KENAR ORTASI düğümü iki uç
   köşenin yama polinomlarının orta düğümdeki ortalamasıdır (ZZ, ikinci
   dereceden elemanlar). Kendi yaması ikinci derece fite yetmeyen (örnek
   < 10 ya da koşul sayısı ``SPR_COND_MAX`` üstü) SINIR köşesinde ZZ'nin
   sınır kuralı: komşu iç köşenin polinomu kullanılır (``borrowed``); o da
   yoksa kendi doğrusal fiti, o da olmazsa yol 2 — sayımlar ``meta``'da
   (sessiz düşüş yok).
2. ``'average'``: eleman içi gerilme düğümün doğal konumunda doğrudan
   (B(ξ_düğüm)·u) hesaplanır ve düğümü paylaşan elemanlar üstünden HACİM
   AĞIRLIKLI ortalanır. Düz kenarlı tet10'da eleman gerilmesi doğrusaldır;
   bu değer 4 Gauss noktasından doğrusal dış değerlemeyle (Hinton–Campbell
   tipi) AYNIDIR (bekçi testte).
3. ``'ccx'``: CalculiX 2.23'ün düğüme taşıma yöntemi (V310 PARÇA-FEA):
   4 Gauss değeri köşelere DOĞRUSAL dış değerlenir, kenar ortası iki köşenin
   ortalamasıdır, elemanlar AĞIRLIKSIZ ortalanır (ccx kılavuzu §*NODE FILE /
   ``extrapolate.f``). Yalnız ikinci yol kıyasında kullanılır: aynı
   yöntemle iki programın düğüm gerilmesi karşılaştırılabilir.
4. ``'patch2'``: iki halkalı yama. SPR'nin sınır köşesindeki zayıflığı
   (yama tek hücreye sıkışır, ikinci derece fit dış değerler) yamayı bir
   komşu katmana genişletip giderir: örnekler yamanın iki halkasındaki Gauss
   gerilmeleri, taban tam ikinci derece, fit her KÖŞEDE kendi yamasınındır;
   kenar ortası iki köşe polinomunun ortalaması. Gerekçe: Zienkiewicz–Zhu'nun
   fikrinin aynısı, yama daha geniş (HRMA seçimi; ölçümü kanıt dizininde).
   SINIRI: dik gradyanda (küçük delik kenarı) kaba ağda tepeyi düşük okur;
   delik kenarında eleman ≤ 0,03·d olmalı, yoksa ``'average'`` kullanılır.

von Mises Gauss noktalarında ve düğümlerde ayrı yayımlanır; düğüm tepesi
ham tepedir (§27-9: ham tepe vM ile HÜKÜM VERİLMEZ — hüküm satırları F2a).
"""

from __future__ import annotations

import numpy as np

from hrma.fea3d.elements_tet10 import (GAUSS4_POINTS, NODE_NATURAL_COORDS,
                                       b_matrices, element_dof_map,
                                       element_volumes, shape_functions,
                                       von_mises)
from hrma.mesh.topology import TET10_EDGES

__all__ = ['RECOVERY_METHODS', 'SPR_COND_MAX', 'StressField3D',
           'gauss_stresses', 'element_node_stresses', 'nodal_average',
           'nodal_ccx', 'nodal_patch2', 'nodal_spr', 'recover_stresses']

RECOVERY_METHODS = ('spr', 'average', 'ccx', 'patch2')
#: SPR en küçük kareler matrisinin (ölçekli tabanda) koşul sayısı tavanı.
#: Ölçekli ikinci derece tabanda iyi yamaların koşul sayısı 1e1–1e3
#: mertebesindedir (rapor §5 ölçümü); 1e8 yalnız dejenere yamayı ayıklar.
SPR_COND_MAX = 1e8


class StressField3D:
    """Geri kazanılmış gerilme alanı (Pa), Voigt [xx, yy, zz, xy, xz, yz]."""

    def __init__(self, gauss, gauss_xyz, nodal, meta):
        self.gauss = gauss                    # (E, 4, 6)
        self.gauss_xyz = gauss_xyz            # (E, 4, 3)
        self.nodal = nodal                    # (N, 6)
        self.meta = meta
        self.von_mises_gauss = von_mises(gauss)
        self.von_mises_nodal = von_mises(nodal)

    @property
    def max_von_mises_gauss(self):
        return float(self.von_mises_gauss.max())

    @property
    def max_von_mises_nodal(self):
        return float(self.von_mises_nodal.max())


def _ue(elems, u):
    return np.asarray(u, dtype=float).reshape(-1)[element_dof_map(elems)]


def gauss_stresses(nodes, elems, u, D_list, mat_idx):
    """σ (E, 4, 6) ve Gauss noktası koordinatları (E, 4, 3)."""
    X = nodes[elems]
    ue = _ue(elems, u)
    N, dN = shape_functions(GAUSS4_POINTS)
    De = D_list[mat_idx]
    s = np.empty((elems.shape[0], 4, 6))
    xg = np.empty((elems.shape[0], 4, 3))
    for g in range(4):
        B, _, _ = b_matrices(X, dN[g])
        s[:, g] = np.einsum('eij,ej->ei', De, np.einsum('eik,ek->ei', B, ue))
        xg[:, g] = np.einsum('a,eam->em', N[g], X)
    return s, xg


def element_node_stresses(nodes, elems, u, D_list, mat_idx):
    """Eleman içi gerilme 10 düğümün doğal konumunda (E, 10, 6)."""
    X = nodes[elems]
    ue = _ue(elems, u)
    _, dN = shape_functions(NODE_NATURAL_COORDS)
    De = D_list[mat_idx]
    s = np.empty((elems.shape[0], 10, 6))
    for a in range(10):
        B, _, _ = b_matrices(X, dN[a])
        s[:, a] = np.einsum('eij,ej->ei', De, np.einsum('eik,ek->ei', B, ue))
    return s


def nodal_average(nodes, elems, s_en):
    """Hacim ağırlıklı düğüm ortalaması (N, 6)."""
    w = element_volumes(nodes[elems])
    toplam = np.zeros((nodes.shape[0], 6))
    agirlik = np.zeros(nodes.shape[0])
    np.add.at(toplam, elems.reshape(-1),
              (s_en * w[:, None, None]).reshape(-1, 6))
    np.add.at(agirlik, elems.reshape(-1), np.repeat(w, 10))
    return toplam / agirlik[:, None]


def nodal_ccx(n_nodes, elems, s_gauss):
    """CalculiX taşıması (N, 6): köşeye doğrusal dış değerleme, kenar ortası
    iki köşenin ortalaması, elemanlar üstünden ağırlıksız ortalama."""
    # Gauss noktasında doğrusal tabanlar (bariyerik koordinatlar) → tersi
    g = np.asarray(GAUSS4_POINTS, dtype=float)
    L = np.column_stack([1.0 - g.sum(axis=1), g])
    sk = np.einsum('ag,egk->eak', np.linalg.inv(L), s_gauss)
    s_en = np.empty((elems.shape[0], 10, 6))
    s_en[:, :4] = sk
    for k, (i, j) in enumerate(TET10_EDGES):
        s_en[:, 4 + k] = 0.5 * (sk[:, i] + sk[:, j])
    toplam = np.zeros((n_nodes, 6))
    sayi = np.zeros(n_nodes)
    np.add.at(toplam, elems.reshape(-1), s_en.reshape(-1, 6))
    np.add.at(sayi, elems.reshape(-1), 1.0)
    return toplam / np.maximum(sayi, 1.0)[:, None]


def nodal_patch2(nodes, elems, s_gauss, x_gauss, s_avg, only=None):
    """İki halkalı yamayla düğüm gerilmesi (N, 6) ve beyan sözlüğü.

    ``only``: yalnız bu düğümlerde (ve onların kenar komşusu köşelerde)
    hesapla, ötekinde ``s_avg`` kalır (tepe okuması için hız)."""
    import scipy.sparse as sp
    E = elems.shape[0]
    N = nodes.shape[0]
    kose = elems[:, :4]
    inc = sp.csr_matrix((np.ones(4 * E), (
        kose.reshape(-1), np.repeat(np.arange(E), 4))), shape=(N, E))
    orta_el = {}
    for k, (i, j) in enumerate(TET10_EDGES):
        for m, a, b in zip(elems[:, 4 + k].tolist(), elems[:, i].tolist(),
                           elems[:, j].tolist()):
            orta_el[m] = (a, b)
    if only is None:
        koseler = np.unique(kose)
        ortalar = list(orta_el)
    else:
        sec = [int(n) for n in np.asarray(only)]
        ortalar = [n for n in sec if n in orta_el]
        koseler = np.unique([n for n in sec if n not in orta_el] + [
            v for n in ortalar for v in orta_el[n]]).astype(np.int64)
    komsu = (inc[koseler] @ inc.T).tocsr()          # köşe → 1. halka köşeleri
    komsu.data[:] = 1.0
    yama = (komsu @ inc).tocsr()                    # → 2 halkanın elemanları
    fit = {}
    sayim = {'quadratic': 0, 'linear': 0, 'average': 0}
    out = np.array(s_avg, dtype=float, copy=True)
    for r, v in enumerate(koseler.tolist()):
        ee = yama.indices[yama.indptr[r]:yama.indptr[r + 1]]
        f = _yama_fiti(x_gauss[ee].reshape(-1, 3), s_gauss[ee].reshape(-1, 6),
                       nodes[v])
        if f is None:
            sayim['average'] += 1
            continue
        fit[v] = f
        sayim['quadratic' if f[0] == 2 else 'linear'] += 1
        out[v] = _degerlendir(f, nodes[v])
    for m in ortalar:
        d = [_degerlendir(fit[v], nodes[m]) for v in orta_el[m] if v in fit]
        if d:
            out[m] = np.mean(d, axis=0)
    return out, {'method': 'patch2', 'vertex_fits': sayim, 'rings': 2,
                 'cond_max': SPR_COND_MAX, 'n_elems': int(E),
                 'restricted': only is not None}


def _taban(x, derece):
    """Ölçekli koordinatlarda polinom tabanı (m, 10) ya da (m, 4)."""
    birler = np.ones((x.shape[0], 1))
    if derece == 1:
        return np.hstack([birler, x])
    a, b, c = x[:, 0:1], x[:, 1:2], x[:, 2:3]
    return np.hstack([birler, x, a * a, b * b, c * c, a * b, a * c, b * c])


def _yama_fiti(x, s, x0):
    """Ölçekli tabanda en küçük kareler; (derece, katsayı, x0, ölçek) ya da None."""
    olcek = float(np.max(np.linalg.norm(x - x0, axis=1)))
    if not olcek > 0.0:
        return None
    xs = (x - x0) / olcek
    for derece, n_terim in ((2, 10), (1, 4)):
        if xs.shape[0] < n_terim:
            continue
        P = _taban(xs, derece)
        katsayi, _, rank, sv = np.linalg.lstsq(P, s, rcond=None)
        if rank == n_terim and sv[0] / sv[-1] <= SPR_COND_MAX:
            return derece, katsayi, x0, olcek
    return None


def _degerlendir(fit, x):
    derece, katsayi, x0, olcek = fit
    return (_taban(((x - x0) / olcek)[None, :], derece) @ katsayi)[0]


def nodal_spr(nodes, elems, s_gauss, x_gauss, s_avg):
    """ZZ SPR düğüm gerilmesi (N, 6) ve beyan sözlüğü.

    Köşe yaması ikinci derece fite yetmiyorsa (sınır köşeleri: az eleman)
    ZZ 1992'nin sınır kuralı uygulanır: aynı elemanı paylaşan ve kendi
    ikinci derece fiti olan komşu köşelerden EN ÇOK ÖRNEKLİSİNİN polinomu
    bu köşede değerlendirilir (``borrowed``). O da yoksa kendi doğrusal fiti
    (``linear``), o da yoksa hacim ağırlıklı ortalama (``average``).
    """
    E = elems.shape[0]
    kose = elems[:, :4]
    sira = np.argsort(kose.reshape(-1), kind='stable')
    k_sirali = kose.reshape(-1)[sira]
    el_sirali = sira // 4
    koseler, bas = np.unique(k_sirali, return_index=True)
    son = np.r_[bas[1:], k_sirali.size]
    kendi = {}
    ornek = {}
    yama = {}
    for v, i0, i1 in zip(koseler, bas, son):
        ee = el_sirali[i0:i1]
        yama[int(v)] = ee
        x = x_gauss[ee].reshape(-1, 3)
        f = _yama_fiti(x, s_gauss[ee].reshape(-1, 6), nodes[v])
        if f is not None:
            kendi[int(v)] = f
            ornek[int(v)] = x.shape[0]
    sayim = {'quadratic': 0, 'borrowed': 0, 'linear': 0, 'average': 0}
    fit = {}
    out = np.array(s_avg, dtype=float, copy=True)
    for v in (int(x) for x in koseler):
        f = kendi.get(v)
        if f is not None and f[0] == 2:
            fit[v] = f
            sayim['quadratic'] += 1
        else:
            adaylar = sorted({int(w) for w in kose[yama[v]].reshape(-1)
                              if int(w) != v and int(w) in kendi
                              and kendi[int(w)][0] == 2},
                             key=lambda w: (-ornek[w], w))
            if adaylar:
                fit[v] = kendi[adaylar[0]]
                sayim['borrowed'] += 1
            elif f is not None:
                fit[v] = f
                sayim['linear'] += 1
            else:
                sayim['average'] += 1
                continue
        out[v] = _degerlendir(fit[v], nodes[v])
    # Kenar ortası düğümleri: iki uç köşenin polinomlarının ortalaması
    orta = {}
    for k, (i, j) in enumerate(TET10_EDGES):
        for m, a, b in zip(elems[:, 4 + k], elems[:, i], elems[:, j]):
            orta[int(m)] = (int(a), int(b))
    orta_sayim = {'two_patches': 0, 'one_patch': 0, 'average': 0}
    for m, (a, b) in orta.items():
        degerler = [_degerlendir(fit[v], nodes[m]) for v in (a, b) if v in fit]
        if len(degerler) == 2:
            out[m] = 0.5 * (degerler[0] + degerler[1])
            orta_sayim['two_patches'] += 1
        elif len(degerler) == 1:
            out[m] = degerler[0]
            orta_sayim['one_patch'] += 1
        else:
            orta_sayim['average'] += 1
    meta = {'method': 'spr', 'vertex_fits': sayim, 'midside': orta_sayim,
            'n_elems': int(E), 'cond_max': SPR_COND_MAX}
    return out, meta


def recover_stresses(nodes, elems, u, D_list, mat_idx, method='spr',
                     only=None):
    """Gauss + düğüm gerilmeleri. ``method`` ∈ ``RECOVERY_METHODS``.
    ``only`` yalnız ``'patch2'`` içindir (``nodal_patch2``)."""
    if method not in RECOVERY_METHODS:
        raise ValueError(f'bilinmeyen geri kazanım yöntemi {method!r}')
    nodes = np.asarray(nodes, dtype=float)
    elems = np.asarray(elems, dtype=np.int64)
    sg, xg = gauss_stresses(nodes, elems, u, D_list, mat_idx)
    s_en = element_node_stresses(nodes, elems, u, D_list, mat_idx)
    s_avg = nodal_average(nodes, elems, s_en)
    if method == 'average':
        return StressField3D(sg, xg, s_avg,
                             {'method': 'average', 'weights': 'volume'})
    if method == 'ccx':
        return StressField3D(sg, xg, nodal_ccx(nodes.shape[0], elems, sg),
                             {'method': 'ccx', 'weights': 'none'})
    if method == 'patch2':
        s2, meta = nodal_patch2(nodes, elems, sg, xg, s_avg, only)
        return StressField3D(sg, xg, s2, meta)
    s_spr, meta = nodal_spr(nodes, elems, sg, xg, s_avg)
    return StressField3D(sg, xg, s_spr, meta)
