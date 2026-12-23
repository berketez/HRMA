"""Doğrusal çok-noktalı kısıt (MPC) katmanı — master-slave eleme (V308 FEA3D kalem 3).

``Model3D.mpcs`` sözleşmesi (``hrma.fea3d.model``) burada çözücüye bağlanır.
``solve3d.py`` F1a'nındır; bu modül onun yanında durur ve onun toplama,
yük, kısıt ve doğrusal çözücü yollarını AYNEN kullanır.

YÖNTEM: MASTER-SLAVE ELEME (Lagrange DEĞİL) — gerekçe
-----------------------------------------------------
Her kısıt satırı ``Σ a_j u_j = b`` biçimindedir. Satırlar ve dokundukları
DOF'lar bağlı bileşenlere ayrılır; her bileşende sabit (``DisplacementBC``)
DOF'lar sağ tarafa taşınır, kalan bilinmeyenlerde sütun pivotlu QR ile
rank ve bağımsız ("slave") DOF'lar seçilir: ``u_S = c + A u_M``. Global
dönüşüm ``u = T ū + g`` (ū = serbest bağımsız DOF'lar) ile indirgenmiş
sistem ``Tᵀ K T ū = Tᵀ (F − K g)`` çözülür.

* İndirgenmiş matris simetrik POZİTİF TANIMLI kalır → ölçülmüş tavanlı
  aynı yollar (SuperLU, CG + Jacobi) ve ``select_method`` kuralı aynen
  geçerlidir. Lagrange çarpanı eyer noktası sistemi üretir (belirsiz):
  CG + Jacobi kullanılamaz, ölçülmüş tavanlar geçersiz olur.
* Kısıt TAM sağlanır (yuvarlama içinde); ceza katsayısı gibi kaynaksız
  bir sayı GEREKMEZ.
* Kısıtlı problemin çözümü, slave seçiminden BAĞIMSIZDIR (aynı kısıt
  manifoldu üstünde enerjinin en küçüğü) — pivot seçimi yalnız
  parametrelemeyi değiştirir.
Fail-closed: çelişen kısıtlar (tutarsız sağ taraf) ve tavanı aşan bileşen
isimli hata verir; tutarlı fazlalık (aynı kısıtın tekrarı) düşürülür ve
sayılır.

KISIT TÜRLERİ
-------------
* ``MirrorSymmetry``: grup düğümlerinde n·u = 0 (düzlem normalinde yer
  değiştirme yok). Düğümler düzlemin ÜSTÜNDE olmalı (geometri kapısı).
* ``CyclicSymmetry``: her (ana, bağımlı) çiftinde u_b = R(α)·u_a,
  α = 2π / n_sectors, R eksen yönü etrafında sağ el kuralıyla dönme.
  Geometri kapısı: x_b = p + R(α)(x_a − p) (eşleşme ve dönme yönü).
* ``Equation`` (V308 FEA3D-F1C kalem 2): genel doğrusal homojen bağ,
  satır başına Σ c_j u(n_j, d_j) = 0 (ccx ``*EQUATION``). Kurucular:
  ``tie_equation`` (düğüm çifti u_a = u_b; cıvata başı/somun ⟷ plaka),
  ``coupling_equation`` (düğüm kümesinin seçili DOF'u referans düğümünkine
  eşit: rijit yüz ötelemesi), ``plane_equation`` (n·u = 0, ayna ile aynı
  satır). Geometri kapısı YOKTUR (bağın anlamı çağıranındır; çift
  eşlemesi ``tie_pairs_by_geometry`` ile toleranslı ve birebir kurulur).
  Ön yük kesiti düğümüne değen ``Equation`` adlı hatadır (hangi yana bağlı
  olduğu belirsiz; ``pretension3d.check_constraints_on_cut`` yalnız ayna
  ve çevrimseli tanır).
* ``Pretension`` burada satır üretmez: kesit düğüm kopyalama + bağ satırları
  ``hrma.fea3d.pretension3d``'tedir (V308 FEA3D-F1B2); ön yüklü ya da
  temaslı (``Step.active_gaps``) model ``hrma.fea3d.contact3d``'ye
  yönlenir.

RİJİT MOD KAPISI (MPC'li)
-------------------------
F1a'nın ``_rijit_mod_denetimi`` yalnız sabit DOF'lara bakar; çevrimsel ve
ayna kısıtları da rijit modları kaldırır (ya da kaldırmaz: çevrimsel
simetri eksen etrafındaki dönmeyi SERBEST bırakır). Burada her ağ
bileşeninin 6 rijit modu Φ için [Φ(sabit); C Φ] matrisinin rankı
denetlenir; MPC'nin birbirine bağladığı ağ bileşenleri birlikte
değerlendirilir. Eksik rank → çözümden ÖNCE ``SolverError``. Ek DOF'lar
(ön yük kesitinin kısalma DOF'u s) kendi tek modlu bileşenleridir; kapı
artırılmış ağda (kopya düğümler) ve bağ satırlarıyla birlikte koşar
(``rigid_mode_check_arrays``).
"""

from __future__ import annotations

import math
import time

import numpy as np
import scipy.linalg as sla
import scipy.sparse as sp
from scipy.sparse.csgraph import connected_components

from hrma.fea3d import solve3d
from hrma.fea3d.model import (BodyForceLoad, CyclicSymmetry, Equation,
                              MirrorSymmetry, Model3D, NodalForceLoad,
                              PressureLoad, Pretension)
from hrma.fea3d.solve3d import (AUTO_METHOD, RIGID_MODE_REL_TOL,
                                SOLVER_MAX_DOF, SOLVER_METHODS, SolverError,
                                SolverLimitError, StaticResult3D,
                                UnsupportedFeatureError, assemble_model,
                                load_vector, select_method,
                                solve_linear_system)

__all__ = [
    'MPC_METHOD', 'MPC_COMPONENT_MAX_DOF', 'MPC_RANK_REL_TOL',
    'MPC_RESIDUAL_TOL', 'MPC_GEOMETRY_REL_TOL', 'MPCError',
    'ConstraintRows', 'rotation_matrix', 'constraint_rows',
    'eliminate', 'rigid_mode_check', 'rigid_mode_check_arrays',
    'cyclic_pairs_by_geometry', 'solve_static_mpc', 'tie_equation',
    'coupling_equation', 'plane_equation', 'tie_pairs_by_geometry',
]

#: Beyanlı yöntem adı (yanıtta ``info['mpc']['method']``).
MPC_METHOD = 'master_slave_elimination'
#: HRMA seçimi (güvenlik tavanı): bir kısıt bileşeninin DOF sayısı. Bileşen
#: başına yoğun QR yapılır; düğüm-düğüm kısıtlarda bileşen birkaç DOF'tur
#: (çevrimsel çift 6, ayna 3). Tavanı aşan bileşen zincirleme/yanlış
#: kurulmuş kısıt demektir → isimli hata (sessiz yavaşlama yok).
MPC_COMPONENT_MAX_DOF = 600
#: Rank kararı: pivotlu QR'da |R_ii| ≤ tol·|R_00| olan sütun bağımlı sayılır
#: (satırlar birim normlu; çift hassasiyet yuvarlaması ~1e-16).
MPC_RANK_REL_TOL = 1e-10
#: Kısıt kalıntı kapısı (bağıl): tutarlılık denetimi ve çözüm sonrası
#: ‖C u − b‖∞ / ölçek. Yuvarlama dışı bozulmayı yakalar.
MPC_RESIDUAL_TOL = 1e-10
#: Geometri kapısı (bağıl, model sınır kutusu köşegenine göre): ayna
#: düğümü düzlemde, çevrimsel çift dönmeyle çakışık olmalı. Yapısal ağda
#: ölçülen sapma ~1e-16; 1e-9 yuvarlamayı geçer, yanlış grubu yakalar.
MPC_GEOMETRY_REL_TOL = 1e-9


class MPCError(SolverError):
    """Kısıt kümesi kurulamadı (çelişki, geometri, tavan)."""


class ConstraintRows:
    """Seyrek kısıt satırları ``C u = b`` + her satırın kaynağı (MPC adı)."""

    def __init__(self, C, b, origin):
        self.C = C.tocsr()
        self.b = np.asarray(b, dtype=float)
        self.origin = tuple(origin)

    @property
    def n_rows(self):
        return int(self.C.shape[0])


def rotation_matrix(axis_direction, angle):
    """Eksen yönü etrafında sağ el kuralıyla ``angle`` [rad] dönme (Rodrigues)."""
    k = np.asarray(axis_direction, dtype=float).reshape(3)
    k = k / np.linalg.norm(k)
    K = np.array([[0.0, -k[2], k[1]], [k[2], 0.0, -k[0]], [-k[1], k[0], 0.0]])
    return np.eye(3) + math.sin(angle) * K + (1.0 - math.cos(angle)) * (K @ K)


def _olcek(model):
    X = model.nodes
    return float(np.linalg.norm(X.max(axis=0) - X.min(axis=0))) or 1.0


def _ayna_satirlari(model, m: MirrorSymmetry):
    n = m.plane_normal / np.linalg.norm(m.plane_normal)
    ids = model.groups[m.node_group].ids
    sapma = np.abs((model.nodes[ids] - m.plane_point) @ n)
    tol = MPC_GEOMETRY_REL_TOL * _olcek(model)
    if np.any(sapma > tol):
        kotu = int(np.argmax(sapma))
        raise MPCError(f'{m.name}: {int(np.count_nonzero(sapma > tol))} düğüm '
                       f'ayna düzleminde değil (en büyük sapma '
                       f'{float(sapma[kotu]):.3e} m, düğüm {int(ids[kotu])})')
    k = ids.size
    satir = np.repeat(np.arange(k), 3)
    sutun = (3 * ids[:, None] + np.arange(3)[None, :]).reshape(-1)
    deger = np.tile(n, k)
    return satir, sutun, deger, np.zeros(k), k


def _cevrimsel_satirlari(model, m: CyclicSymmetry):
    alfa = 2.0 * math.pi / m.n_sectors
    R = rotation_matrix(m.axis_direction, alfa)
    a, b = m.pairs[:, 0], m.pairs[:, 1]
    X = model.nodes
    beklenen = m.axis_point + (X[a] - m.axis_point) @ R.T
    sapma = np.linalg.norm(X[b] - beklenen, axis=1)
    tol = MPC_GEOMETRY_REL_TOL * _olcek(model)
    if np.any(sapma > tol):
        ters = m.axis_point + (X[a] - m.axis_point) @ R
        yon = (' (bağımlı düğümler TERS yönde: çift sırası ya da eksen '
               'yönü ters)' if np.all(np.linalg.norm(X[b] - ters, axis=1)
                                       <= tol) else '')
        raise MPCError(f'{m.name}: {int(np.count_nonzero(sapma > tol))} çift '
                       f'R(2π/{m.n_sectors}) ile çakışmıyor (en büyük sapma '
                       f'{float(sapma.max()):.3e} m){yon}')
    k = a.size
    # satır (çift i, bileşen r): u_b[r] − Σ_c R[r, c] u_a[c] = 0
    satir = np.repeat(np.arange(3 * k), 4)
    sutun = np.empty((k, 3, 4), dtype=np.int64)
    deger = np.empty((k, 3, 4))
    for r in range(3):
        sutun[:, r, 0] = 3 * b + r
        deger[:, r, 0] = 1.0
        for c in range(3):
            sutun[:, r, 1 + c] = 3 * a + c
            deger[:, r, 1 + c] = -R[r, c]
    return satir, sutun.reshape(-1), deger.reshape(-1), np.zeros(3 * k), 3 * k


def _denklem_satirlari(model, m: Equation):
    k, t = m.nodes.shape
    satir = np.repeat(np.arange(k), t)
    sutun = (3 * m.nodes + m.dofs).reshape(-1)
    return satir, sutun, m.coefficients.reshape(-1), np.zeros(k), k


def _kesit_dugumleri(model):
    """Ön yük kesitlerinin düğümleri (yüz grubu → tet10 yüz düğümleri)."""
    from hrma.mesh.topology import TET10_FACE_NODES
    yuz = np.asarray(TET10_FACE_NODES, dtype=np.int64)
    kume = []
    for m in model.mpcs:
        if isinstance(m, Pretension):
            ef = model.groups[m.section_group].ids
            kume.append(model.elements[ef[:, 0][:, None], yuz[ef[:, 1]]]
                        .reshape(-1))
    return np.unique(np.concatenate(kume)) if kume else np.zeros(0, np.int64)


def constraint_rows(model: Model3D, n_cols=None,
                    bos_izin=False) -> ConstraintRows:
    """Modelin ayna/çevrimsel MPC'lerinden ``C u = b`` (sıfır katsayılar
    atılır). ``Pretension`` burada satır üretmez (``pretension3d``).

    ``n_cols``: sütun sayısı (varsayılan ``model.n_dof``; ön yüklü modelde
    artırılmış DOF sayısı — model düğümlerinin numarası değişmez).
    ``bos_izin``: hiç satır yoksa boş küme döner (ön yük/temas yolu)."""
    n_cols = model.n_dof if n_cols is None else int(n_cols)
    satirlar, sutunlar, degerler, sag, koken = [], [], [], [], []
    taban = 0
    for m in model.mpcs:
        if isinstance(m, Pretension):
            continue
        if isinstance(m, MirrorSymmetry):
            s, c, v, bb, k = _ayna_satirlari(model, m)
        elif isinstance(m, CyclicSymmetry):
            s, c, v, bb, k = _cevrimsel_satirlari(model, m)
        elif isinstance(m, Equation):
            kesit = _kesit_dugumleri(model)
            if kesit.size and np.isin(m.nodes, kesit).any():
                raise MPCError(f'{m.name}: bağ satırı ön yük kesiti düğümüne '
                               'değiyor — kesitin hangi yanına bağlandığı '
                               'belirsiz (kesiti ya da bağı taşıyın)')
            s, c, v, bb, k = _denklem_satirlari(model, m)
        else:  # model sözleşmesi zaten reddeder; savunma
            raise UnsupportedFeatureError(f'{type(m).__name__}: MPC türü yok')
        satirlar.append(s + taban)
        sutunlar.append(c)
        degerler.append(v)
        sag.append(bb)
        koken += [m.name] * k
        taban += k
    if not taban:
        if bos_izin:
            return ConstraintRows(sp.csr_matrix((0, n_cols)), np.zeros(0), ())
        raise MPCError('modelde MPC satırı yok')
    s = np.concatenate(satirlar)
    c = np.concatenate(sutunlar)
    v = np.concatenate(degerler)
    sifir_degil = v != 0.0
    C = sp.coo_matrix((v[sifir_degil], (s[sifir_degil], c[sifir_degil])),
                      shape=(taban, n_cols))
    C.sum_duplicates()
    return ConstraintRows(C, np.concatenate(sag), koken)


def _bilesen_gruplari(etiket):
    sira = np.argsort(etiket, kind='stable')
    sinir = np.flatnonzero(np.diff(etiket[sira])) + 1
    return np.split(sira, sinir)


def eliminate(n_dof, fixed, fixed_values, rows: ConstraintRows):
    """Master-slave eleme: ``u = T ū + g``.

    Dönüş ``(T, g, independent, bilgi)``: T (n_dof × n_ind) CSR, g (n_dof,),
    ``independent`` ū'nun global DOF numaraları, ``bilgi`` sayımlar.
    """
    C = rows.C
    m, n = C.shape
    sabit_mi = np.zeros(n, dtype=bool)
    sabit_mi[fixed] = True
    sabit_deger = np.zeros(n)
    sabit_deger[fixed] = fixed_values
    coo = C.tocoo()
    # satır–DOF iki parçalı grafı: düğümler [0, m) satır, [m, m+n) DOF
    G = sp.coo_matrix((np.ones(coo.nnz), (coo.row, m + coo.col)),
                      shape=(m + n, m + n))
    _, etiket = connected_components(G, directed=False)
    dokunan = np.zeros(n, dtype=bool)
    dokunan[coo.col] = True
    satir_et = etiket[:m]
    dof_idx = np.flatnonzero(dokunan)
    dof_et = etiket[m + dof_idx]
    # bileşen → satırlar, DOF'lar
    tum = np.concatenate([satir_et, dof_et])
    tur = np.concatenate([np.zeros(m, dtype=bool), np.ones(dof_idx.size,
                                                           dtype=bool)])
    numara = np.concatenate([np.arange(m), dof_idx])
    slave_dof, slave_sabit, slave_sat, slave_sut, slave_val = [], [], [], [], []
    en_buyuk = 0
    fazlalik = 0
    Cd = C.tocsr()
    for grup in _bilesen_gruplari(tum):
        r_k = numara[grup[~tur[grup]]]
        d_k = numara[grup[tur[grup]]]
        if r_k.size == 0:
            continue
        en_buyuk = max(en_buyuk, int(d_k.size))
        if d_k.size > MPC_COMPONENT_MAX_DOF:
            raise MPCError(
                f'kısıt bileşeni {d_k.size} DOF — tavan '
                f'{MPC_COMPONENT_MAX_DOF} (zincirleme ya da yanlış kurulmuş '
                f'kısıt; kaynak {sorted({rows.origin[i] for i in r_k[:50]})})')
        A = Cd[r_k][:, d_k].toarray()
        bb = rows.b[r_k].copy()
        F_mask = sabit_mi[d_k]
        olcek_b = max(float(np.max(np.abs(bb))) if bb.size else 0.0,
                      float(np.max(np.abs(sabit_deger[d_k]))) if F_mask.any()
                      else 0.0)
        bb = bb - A[:, F_mask] @ sabit_deger[d_k[F_mask]]
        Au = A[:, ~F_mask]
        U = d_k[~F_mask]
        satir_norm = np.linalg.norm(A, axis=1)
        satir_norm[satir_norm == 0.0] = 1.0
        Au = Au / satir_norm[:, None]
        bb = bb / satir_norm
        if U.size == 0:
            rank = 0
            artik = np.abs(bb)
        else:
            Q, R, P = sla.qr(Au, mode='economic', pivoting=True)
            kosegen = np.abs(np.diag(R))
            rank = int(np.count_nonzero(kosegen > MPC_RANK_REL_TOL *
                                        kosegen[0])) if kosegen[0] > 0 else 0
            if rank:
                R11 = R[:rank, :rank]
                R12 = R[:rank, rank:]
                Q1 = Q[:, :rank]
                c0 = sla.solve_triangular(R11, Q1.T @ bb)
                Acoef = -sla.solve_triangular(R11, R12)
                S = U[P[:rank]]
                M = U[P[rank:]]
                artik = np.abs(Au[:, P[:rank]] @ c0 - bb)
                slave_dof.append(S)
                slave_sabit.append(c0)
                if M.size:
                    ii, jj = np.nonzero(Acoef)
                    slave_sat.append(S[ii])
                    slave_sut.append(M[jj])
                    slave_val.append(Acoef[ii, jj])
            else:
                artik = np.abs(bb)
        if artik.size and float(artik.max()) > MPC_RESIDUAL_TOL * max(
                olcek_b, 1e-300):
            raise MPCError(
                'çelişen kısıtlar: '
                f'{sorted({rows.origin[i] for i in r_k})} — tutarsız sağ '
                f'taraf (kalıntı {float(artik.max()):.3e})')
        fazlalik += int(r_k.size) - rank
    S_all = np.concatenate(slave_dof) if slave_dof else np.zeros(0, np.int64)
    slave_mi = np.zeros(n, dtype=bool)
    slave_mi[S_all] = True
    bagimsiz = np.flatnonzero(~sabit_mi & ~slave_mi)
    sutun_no = -np.ones(n, dtype=np.int64)
    sutun_no[bagimsiz] = np.arange(bagimsiz.size)
    sat = [bagimsiz]
    sut = [np.arange(bagimsiz.size)]
    val = [np.ones(bagimsiz.size)]
    if slave_sat:
        ss = np.concatenate(slave_sat)
        mm = np.concatenate(slave_sut)
        if np.any(sutun_no[mm] < 0):  # bileşen ayrımı bunu dışlar; savunma
            raise MPCError('iç tutarsızlık: master DOF bağımsız değil')
        sat.append(ss)
        sut.append(sutun_no[mm])
        val.append(np.concatenate(slave_val))
    T = sp.csr_matrix((np.concatenate(val), (np.concatenate(sat),
                                             np.concatenate(sut))),
                      shape=(n, bagimsiz.size))
    g = sabit_deger.copy()
    if slave_dof:
        g[S_all] = np.concatenate(slave_sabit)
    bilgi = {'method': MPC_METHOD, 'n_rows': int(m),
             'n_slaves': int(S_all.size), 'n_redundant_rows': int(fazlalik),
             'max_component_dof': en_buyuk, 'n_independent': int(bagimsiz.size)}
    return T, g, bagimsiz, bilgi


def _ag_bilesenleri_dizi(E, N):
    r = np.repeat(E[:, 0], E.shape[1] - 1)
    c = E[:, 1:].reshape(-1)
    Gm = sp.coo_matrix((np.ones(r.size), (r, c)), shape=(N, N))
    return connected_components(Gm, directed=False)


def _ag_bilesenleri(model):
    return _ag_bilesenleri_dizi(model.elements, model.n_nodes)


def rigid_mode_check(model: Model3D, fixed, rows: ConstraintRows):
    """MPC'li kısıt kümesi her ağ bileşeninin 6 rijit modunu tutmalı.

    Φ: bileşen başına 6 ölçekli rijit mod. MPC'nin bağladığı bileşenler
    birlikte: M = [Φ(sabit satırlar); Ĉ Φ] (Ĉ birim normlu satırlar).
    rank(M) < 6k → ``SolverError`` (çözümden ÖNCE).
    """
    rigid_mode_check_arrays(model.nodes, model.elements, 0, fixed, rows)


def rigid_mode_check_arrays(nodes, elements, n_extra, fixed,
                            rows: ConstraintRows):
    """``rigid_mode_check``'in dizi sürümü: artırılmış ağ + ``n_extra`` ek
    DOF (global numara 3N + k; ön yük kesitinin kısalma DOF'u s).

    Ek DOF kendi TEK modlu bileşenidir (birim s); bağ satırları (u_A − u_B −
    n·s = 0) onu ağ bileşenlerine bağlar. Kuvvet kipinde s serbesttir: kesitin
    bir yanı başka hiçbir yerden tutulmuyorsa (A yanı + s birlikte öteleniyor)
    kapı bu modu adıyla yakalar."""
    X = np.asarray(nodes, dtype=float)
    E = np.asarray(elements, dtype=np.int64)
    N = X.shape[0]
    n_extra = int(n_extra)
    kullanilan = np.zeros(N, dtype=bool)
    kullanilan[E.reshape(-1)] = True
    if not kullanilan.all():
        raise SolverError(f'{int(np.count_nonzero(~kullanilan))} düğüm hiçbir '
                          'elemana bağlı değil — rijitliği yok, çözüm tanımsız')
    n_bil, etiket = _ag_bilesenleri_dizi(E, N)
    merkez = np.zeros((n_bil, 3))
    olcek = np.zeros(n_bil)
    for k in range(n_bil):
        uye = etiket == k
        merkez[k] = X[uye].mean(axis=0)
        olcek[k] = float(np.max(np.linalg.norm(X[uye] - merkez[k], axis=1))) \
            or 1.0
    # bileşen başına mod sayısı: ağ 6, ek DOF 1
    n_top = n_bil + n_extra
    mod_sayisi = np.concatenate([np.full(n_bil, 6, dtype=np.int64),
                                 np.ones(n_extra, dtype=np.int64)])

    def phi(dof):
        """(len(dof), 6) ölçekli rijit mod satırları + bileşen etiketi."""
        dof = np.asarray(dof, dtype=np.int64)
        out = np.zeros((dof.size, 6))
        k = np.empty(dof.size, dtype=np.int64)
        ek = dof >= 3 * N
        if ek.any():
            k[ek] = n_bil + (dof[ek] - 3 * N)
            out[ek, 0] = 1.0
        ag = ~ek
        if ag.any():
            d = dof[ag]
            dug = d // 3
            yon = d % 3
            kk = etiket[dug]
            k[ag] = kk
            xs = (X[dug] - merkez[kk]) / olcek[kk][:, None]
            o = np.zeros((d.size, 6))
            o[np.arange(d.size), yon] = 1.0
            for j in range(3):
                e = np.zeros(3)
                e[j] = 1.0
                o[:, 3 + j] = np.cross(e, xs)[np.arange(d.size), yon]
            out[ag] = o
        return out, k

    C = rows.C.tocoo()
    norm = np.sqrt(np.asarray(rows.C.multiply(rows.C).sum(axis=1))).ravel()
    norm[norm == 0.0] = 1.0
    # MPC'nin bağladığı bileşenler: satır başına bileşen kümesi
    _, bil_satir = phi(C.col)
    birlesim = sp.coo_matrix((np.ones(C.nnz), (C.row, bil_satir)),
                             shape=(rows.n_rows, n_top)).tocsc()
    bag = (birlesim.T @ birlesim)
    n_grup, grup_et = connected_components(bag, directed=False)
    fixed = np.asarray(fixed, dtype=np.int64)
    sabit_phi, sabit_bil = phi(fixed) if fixed.size else (np.zeros((0, 6)),
                                                         np.zeros(0, int))
    ph_c, bil_c = phi(C.col)
    for gk in range(n_grup):
        bil = np.flatnonzero(grup_et == gk)
        ofs = -np.ones(n_top, dtype=np.int64)
        ofs[bil] = np.concatenate([[0], np.cumsum(mod_sayisi[bil])[:-1]])
        ncol = int(mod_sayisi[bil].sum())
        parcalar = []
        sec = np.isin(sabit_bil, bil)
        if sec.any():
            Ms = np.zeros((int(sec.sum()), ncol))
            loc = ofs[sabit_bil[sec]]
            ms = mod_sayisi[sabit_bil[sec]]
            for j in range(6):
                v = j < ms
                Ms[np.flatnonzero(v), loc[v] + j] = sabit_phi[sec][v, j]
            parcalar.append(np.linalg.qr(Ms, mode='r'))
        secc = np.isin(bil_c, bil)
        if secc.any():
            satir_no, satir_ters = np.unique(C.row[secc], return_inverse=True)
            Mc = np.zeros((satir_no.size, ncol))
            loc = ofs[bil_c[secc]]
            ms = mod_sayisi[bil_c[secc]]
            v = (C.data[secc] / norm[C.row[secc]])
            for j in range(6):
                w = j < ms
                np.add.at(Mc, (satir_ters[w], loc[w] + j),
                          v[w] * ph_c[secc][w, j])
            parcalar.append(np.linalg.qr(Mc, mode='r'))
        if parcalar:
            Mt = np.vstack(parcalar)
            sv = np.linalg.svd(Mt, compute_uv=False)
            serbest = int(np.count_nonzero(sv < RIGID_MODE_REL_TOL * sv[0])
                          + max(0, ncol - sv.size))
        else:
            serbest = ncol
        if serbest:
            ag_bil = bil[bil < n_bil]
            dug = int(np.count_nonzero(np.isin(etiket, ag_bil)))
            ek = ''
            if np.any(bil >= n_bil):
                ek = (f' + {int(np.count_nonzero(bil >= n_bil))} ön yük '
                      'kısalma DOF\'u')
            raise SolverError(
                f'yetersiz kısıt: bağlı bileşen(ler) {ag_bil.tolist()} '
                f'({dug} düğüm{ek}) için {serbest} rijit cisim modu serbest '
                '(sabit DOF + MPC birlikte) — K_ff tekil, çözüm tanımsız')


def cyclic_pairs_by_geometry(nodes, master_ids, slave_ids, n_sectors,
                             axis_point, axis_direction):
    """Ana düğümleri R(2π/n) ile döndürüp bağımlı kümede birebir eşler.

    Her ana düğüm tam bir bağımlı düğüme ``MPC_GEOMETRY_REL_TOL`` · model
    ölçeği içinde düşmeli; eşleşmeyen ya da iki kez eşleşen düğüm →
    ``MPCError`` (tolerans gevşetilmez, en yakına sessizce bağlanmaz).
    """
    from scipy.spatial import cKDTree
    X = np.asarray(nodes, dtype=float)
    a = np.asarray(master_ids, dtype=np.int64)
    b = np.asarray(slave_ids, dtype=np.int64)
    if a.size != b.size or a.size == 0:
        raise MPCError(f'ana ({a.size}) ve bağımlı ({b.size}) küme boyu eşit '
                       've sıfırdan büyük olmalı')
    p = np.asarray(axis_point, dtype=float).reshape(3)
    R = rotation_matrix(axis_direction, 2.0 * math.pi / int(n_sectors))
    hedef = p + (X[a] - p) @ R.T
    tol = MPC_GEOMETRY_REL_TOL * (float(np.linalg.norm(
        X.max(axis=0) - X.min(axis=0))) or 1.0)
    agac = cKDTree(X[b])
    d, j = agac.query(hedef, k=1)
    if np.any(d > tol):
        raise MPCError(f'{int(np.count_nonzero(d > tol))} ana düğümün dönmüş '
                       f'konumunda bağımlı düğüm yok (en büyük uzaklık '
                       f'{float(d.max()):.3e} m)')
    if np.unique(j).size != j.size:
        raise MPCError('bağımlı düğüm birden çok ana düğüme eşlendi')
    return np.stack([a, b[j]], axis=1)


def tie_equation(name, pairs, dofs=(0, 1, 2)) -> Equation:
    """Düğüm çiftlerini seçili DOF'larda bağlar: u_a,d − u_b,d = 0.

    Cıvata başı / somun ⟷ plaka (F1b-2 öneri 1; ccx ``*EQUATION``)
    için. ``pairs`` (k, 2); ``dofs`` 0/1/2 alt kümesi."""
    p = np.asarray(pairs)
    if p.ndim != 2 or p.shape[1] != 2 or p.shape[0] == 0:
        raise MPCError(f'{name}: pairs (k, 2) ve boş olmayan olmalı')
    d = tuple(dofs)
    if not d or len(set(d)) != len(d) or any(x not in (0, 1, 2) for x in d):
        raise MPCError(f'{name}: dofs 0/1/2 içinden tekrarsız olmalı')
    k = p.shape[0] * len(d)
    nodes = np.repeat(p, len(d), axis=0)
    dd = np.tile(np.array(d, dtype=np.int64), p.shape[0])
    return Equation(name, nodes, np.stack([dd, dd], axis=1),
                    np.tile([1.0, -1.0], (k, 1)))


def coupling_equation(name, ref_node, node_ids, dofs) -> Equation:
    """Kümedeki her düğümün seçili DOF'u referans düğümünkine eşit:
    u_i,d − u_ref,d = 0 (rijit yüz ÖTELEMESİ; dönme DOF'u yok — tet10
    düğümlerinde dönme serbestliği olmadığı için ``*RIGID BODY`` değil)."""
    ids = np.asarray(node_ids, dtype=np.int64).reshape(-1)
    ids = ids[ids != int(ref_node)]
    if ids.size == 0:
        raise MPCError(f'{name}: referans dışında düğüm yok')
    return tie_equation(name, np.stack([ids, np.full_like(ids, int(ref_node))],
                                       axis=1), dofs)


def plane_equation(name, node_ids, normal) -> Equation:
    """Düğüm başına n·u = 0 (sıfır bileşenler atılmaz: satır 3 terimli).
    ``MirrorSymmetry`` ile aynı satır; geometri kapısı YOK."""
    ids = np.asarray(node_ids, dtype=np.int64).reshape(-1)
    n = np.asarray(normal, dtype=float).reshape(3)
    if not np.all(np.isfinite(n)) or np.count_nonzero(n) < 2:
        raise MPCError(f'{name}: normal en az iki sıfırdan farklı bileşenli '
                       'olmalı (tek bileşen = sınır koşulu)')
    n = n / np.linalg.norm(n)
    nz = np.flatnonzero(n)
    return Equation(name, np.repeat(ids[:, None], nz.size, axis=1),
                    np.tile(nz, (ids.size, 1)), np.tile(n[nz], (ids.size, 1)))


def tie_pairs_by_geometry(nodes, ids_a, ids_b):
    """A kümesindeki her düğüme B'de ÇAKIŞIK tek düğüm (birebir).

    Tolerans ``MPC_GEOMETRY_REL_TOL`` · model ölçeği; eşleşmeyen ya da iki
    kez eşleşen düğüm → ``MPCError`` (en yakına sessizce bağlanmaz)."""
    from scipy.spatial import cKDTree
    X = np.asarray(nodes, dtype=float)
    a = np.asarray(ids_a, dtype=np.int64).reshape(-1)
    b = np.asarray(ids_b, dtype=np.int64).reshape(-1)
    if a.size == 0 or b.size == 0:
        raise MPCError('bağ kümeleri boş olamaz')
    tol = MPC_GEOMETRY_REL_TOL * (float(np.linalg.norm(
        X.max(axis=0) - X.min(axis=0))) or 1.0)
    d, j = cKDTree(X[b]).query(X[a], k=1)
    if np.any(d > tol):
        raise MPCError(f'{int(np.count_nonzero(d > tol))} düğümün çakışık eşi '
                       f'yok (en büyük uzaklık {float(d.max()):.3e} m)')
    if np.unique(j).size != j.size:
        raise MPCError('bir düğüm birden çok düğüme eşlendi')
    return np.stack([a, b[j]], axis=1)


def _destek(model, step):
    if step.kind != 'static':
        raise UnsupportedFeatureError(
            f'{step.name}: {step.kind!r} adımı bu sürümün çözücüsünde yok')
    if step.active_gaps:
        raise UnsupportedFeatureError(
            f'{step.name}: aralık teması F1b-2 kartında')
    for ad in step.active_loads:
        y = model.load(ad)
        if not isinstance(y, (PressureLoad, NodalForceLoad, BodyForceLoad)):
            raise UnsupportedFeatureError(f'{ad}: {type(y).__name__} bu '
                                          'çözücüde yok')


def solve_static_mpc(model: Model3D, step_name=None, method=AUTO_METHOD,
                     max_dof=None) -> StaticResult3D:
    """MPC'li ``static`` adımı. Seçim kuralı, tavanlar ve kapılar
    ``solve3d.solve_static`` ile aynıdır; MPC'siz model oraya gider."""
    if not isinstance(model, Model3D):
        raise SolverError('model bir Model3D olmalı')
    step = model.steps[0] if step_name is None else model.step(step_name)
    if any(isinstance(m, Pretension) for m in model.mpcs) or step.active_gaps:
        # V308 FEA3D-F1B2: ön yük kesiti / aralık teması
        from hrma.fea3d.contact3d import solve_static_general
        return solve_static_general(model, step.name, method, max_dof)
    if not model.mpcs:
        return solve3d.solve_static(model, step_name, method, max_dof)
    _destek(model, step)
    istenen = method
    secim = None
    if method == AUTO_METHOD:
        method, secim = select_method(model.n_dof, max_dof)
    if method not in SOLVER_METHODS:
        raise SolverError(f'bilinmeyen yöntem {method!r}; '
                          f'{(AUTO_METHOD,) + SOLVER_METHODS}')
    tavan = SOLVER_MAX_DOF[method] if max_dof is None else int(max_dof)
    if model.n_dof > tavan:
        raise SolverLimitError(
            f'model {model.n_dof} DOF — {method} için ölçülmüş tavan {tavan} '
            'DOF; ağ sınırı (sahte kaba ağ yok, F5 gri + "ağ sınırı" der)')
    rows = constraint_rows(model)
    sabit, deger = solve3d._kisitlar(model, bos_izin=True)
    rigid_mode_check(model, sabit, rows)
    t0 = time.perf_counter()
    K, _, _ = assemble_model(model)
    t_top = time.perf_counter() - t0
    F = load_vector(model, step)
    T, g, bagimsiz, mbilgi = eliminate(model.n_dof, sabit, deger, rows)
    Kr = (T.T @ K @ T).tocsr()
    fr = T.T @ (F - K @ g)
    u_r, bilgi = solve_linear_system(Kr, fr, method=method)
    u = T @ u_r + g
    kalinti = rows.C @ u - rows.b
    olcek = max(float(np.max(np.abs(u))), float(np.max(np.abs(rows.b)))
                if rows.b.size else 0.0)
    mbilgi['constraint_residual_max'] = float(np.max(np.abs(kalinti)))
    if not mbilgi['constraint_residual_max'] <= MPC_RESIDUAL_TOL * max(
            olcek, 1e-300):
        raise MPCError(f'kısıt kalıntısı {mbilgi["constraint_residual_max"]:.3e}'
                       f' > {MPC_RESIDUAL_TOL:g}·{olcek:.3e}')
    ic = K @ u - F
    R = np.zeros(model.n_dof)
    R[sabit] = ic[sabit]
    mpc_dof = np.unique(rows.C.tocoo().col)
    mpc_dof = mpc_dof[~np.isin(mpc_dof, sabit)]
    mbilgi['n_mpc_dof'] = int(mpc_dof.size)
    mbilgi['sources'] = sorted(set(rows.origin))
    bilgi.update({'method_requested': istenen, 'method_selection': secim,
                  'step': step.name, 'n_dof': model.n_dof,
                  'n_free': int(bagimsiz.size), 'n_fixed': int(sabit.size),
                  'nnz': int(K.nnz), 'time_assembly_s': t_top,
                  'mesh_signature': model.mesh_signature_computed,
                  'mpc': mbilgi})
    return StaticResult3D(displacement=u.reshape(-1, 3),
                          reaction=R.reshape(-1, 3), info=bilgi)
