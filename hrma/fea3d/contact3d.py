"""Ön yüklü / temaslı statik çözüm — aktif küme (Signorini) (V308 FEA3D-F1B2).

``Pretension`` taşıyan ya da ``Step.active_gaps`` olan adım buraya gelir
(``solve3d.solve_static`` → ``constraints3d.solve_static_mpc`` → burası).
Ayna/çevrimsel MPC, sınır koşulu, yükler, seçim kuralı ve doğrusal çözücü
F1a/F1b-1'in AYNI yollarıdır.

ARALIK TEMASI (``GapPairs``)
----------------------------
Çift (i, j), birim yön n, başlangıç aralığı g0: g = g0 + n·(u_j − u_i) ≥ 0,
N ≥ 0, N·g = 0 (CalculiX 2.23 kılavuzu §7.65 denk. 896 / §6.2.38 denk. 22 ile
aynı biçim; http://www.dhondt.de/ccx_2.23.pdf, 19 Kas 2026 okundu).

* KESİN yol (``penalty_stiffness=None``, ``CONTACT_METHOD_EXACT``): aktif
  kümedeki çift homojen olmayan MPC n·(u_j − u_i) = −g0 olarak F1b-1'in
  master-slave elemesine girer; sızma 0. Ceza sayısı GEREKMEZ.
* CEZA yolu (``penalty_stiffness=k``, ``CONTACT_METHOD_PENALTY``): aktif
  çifte k·c cᵀ yayı (c = [−n | +n]); sızma −g = N/k YAYIMLANIR. Beyanlıdır;
  k kullanıcının girdisidir (uydurulmaz). Not: ccx GAPUNI da cezalı yaydır
  (kılavuz §7.65: varsayılan 1e12 kuvvet/uzunluk).

AKTİF KÜME YİNELEMESİ
---------------------
Başlangıç: g0 ≤ tol olan çiftler aktif (dokunan). Her yinelemede doğrusal
sistem çözülür; aktif çiftte N < −tol_N (çekme) → serbest; pasif çiftte
g < −tol_g (sızma) → aktif. Küme değişmezse yakınsadı. Daha önce görülmüş
bir kümeye dönülürse ``ContactCycleError`` (salınım); ``CONTACT_MAX_ITER``
aşılırsa ``ContactNotConvergedError``. İkisinde de sonuç DÖNMEZ.
tol_g = ``CONTACT_TOL_REL``·max(|u|, g0); tol_N = ``CONTACT_TOL_REL``·
kuvvet ölçeği (yuvarlama sınıfı; köşe düğümünde tam sıfır temas kuvveti
gibi dejenere durumların yuvarlamayla salınmasını önler).

Temas kuvveti N, KKT çarpanından: Aᵀμ = F − K u (A: sabit DOF + MPC +
aralık satırları), aralık satırını içeren bileşende en küçük kareler;
denge kalıntısı kapılı. N = −μ (satır c = [−n | +n]).

ÖN YÜK (``Pretension``) — ``pretension3d`` modül notu
-----------------------------------------------------
Artırılmış DOF: [u (artırılmış ağ, 3N_a); s (kesit başına 1)]. Kopyalar
u_A = u_B + n·s ile P dönüşümüyle DOĞRUDAN elenir (v = [u_model; s]);
kalan kısıtlar (ayna/çevrimsel/aralık) v uzayında master-slave elemeyle.
Kip: 'force' + kind='force' → s serbest, s'ye F_i; 'force' + kind=
'displacement' → s = d; 'lock' → s = önceki adımın s'si (``solve_steps``).
"""

from __future__ import annotations

import time

import numpy as np
import scipy.sparse as sp
from scipy.sparse.csgraph import connected_components

from hrma.fea3d import pretension3d as pt
from hrma.fea3d import solve3d
from hrma.fea3d.assembly3d import (assemble_stiffness, body_force_load,
                                   nodal_force_load, pressure_load)
from hrma.fea3d.constraints3d import (MPC_COMPONENT_MAX_DOF,
                                      MPC_RESIDUAL_TOL, ConstraintRows,
                                      constraint_rows, eliminate,
                                      rigid_mode_check_arrays)
from hrma.fea3d.elements_tet10 import elasticity_matrix
from hrma.fea3d.model import (BodyForceLoad, Model3D, NodalForceLoad,
                              PressureLoad)
from hrma.fea3d.solve3d import (AUTO_METHOD, SOLVER_MAX_DOF, SOLVER_METHODS,
                                SolverError, SolverLimitError,
                                StaticResult3D, UnsupportedFeatureError,
                                select_method, solve_linear_system)

__all__ = ['CONTACT_METHOD_EXACT', 'CONTACT_METHOD_PENALTY',
           'CONDENSED_PATH',
           'CONTACT_MAX_ITER', 'CONTACT_TOL_REL',
           'CONTACT_EQUILIBRIUM_REL_TOL', 'ContactError',
           'ContactNotConvergedError', 'ContactCycleError',
           'solve_static_general', 'solve_steps']

CONTACT_METHOD_EXACT = 'active_set_signorini_exact_mpc'
CONTACT_METHOD_PENALTY = 'active_set_penalty_declared'
#: ``solve_steps(method=...)``: temas arayüzüne indirgenmiş yol
#: (``contact_condensed``; bir çarpanlara ayırma, bütün adımlar).
CONDENSED_PATH = 'condensed'
#: HRMA seçimi (asılmaya karşı tavan): aktif küme yinelemesi. Her
#: yinelemede küme değişir; düğüm-düğüm çiftlerde ölçülen 1–3 yinelemedir
#: (RAPOR); 50 o ölçümün bir mertebe üstü. Aşılırsa adlı hata.
CONTACT_MAX_ITER = 50
#: Aktif küme karar toleransı (bağıl; yuvarlama sınıfı, ceza DEĞİL).
CONTACT_TOL_REL = 1e-9
#: Temas çarpanı denge kalıntısı kapısı (bağıl, kuvvet ölçeğine göre).
CONTACT_EQUILIBRIUM_REL_TOL = 1e-8


class ContactError(SolverError):
    """Temas çözümü kurulamadı / doğrulanamadı."""


class ContactNotConvergedError(ContactError):
    """Aktif küme ``CONTACT_MAX_ITER`` yinelemede yakınsamadı."""


class ContactCycleError(ContactError):
    """Aktif küme daha önce görülmüş bir kümeye döndü (salınım)."""


# ---------------------------------------------------------------------------
# yardımcılar
# ---------------------------------------------------------------------------
def _destek(model, step):
    if step.kind != 'static':
        raise UnsupportedFeatureError(
            f'{step.name}: {step.kind!r} adımı bu sürümün çözücüsünde yok')
    for ad in step.active_loads:
        y = model.load(ad)
        if not isinstance(y, (PressureLoad, NodalForceLoad, BodyForceLoad)):
            raise UnsupportedFeatureError(f'{ad}: {type(y).__name__} bu '
                                          'çözücüde yok')


def _yuk_vektoru(model, step, X, E):
    F = np.zeros(3 * X.shape[0])
    for ad in step.active_loads:
        y = model.load(ad)
        if isinstance(y, PressureLoad):
            F += pressure_load(X, E, model.groups[y.face_group].ids,
                               y.pressure)
        elif isinstance(y, NodalForceLoad):
            F += nodal_force_load(X.shape[0], model.groups[y.node_group].ids,
                                  y.force)
        else:
            F += body_force_load(X, E, model.groups[y.element_group].ids,
                                 y.force_density)
    return F


def _genislet(C, n_cols):
    C = C.tocsr()
    return sp.csr_matrix((C.data, C.indices, C.indptr),
                         shape=(C.shape[0], int(n_cols)))


def _ciftler(gaps):
    """Bütün GapPairs → düz diziler."""
    I, J, D, G0, K, ad, yerel = [], [], [], [], [], [], []
    for g in gaps:
        k = g.pairs.shape[0]
        I.append(g.pairs[:, 0])
        J.append(g.pairs[:, 1])
        D.append(g.direction)
        G0.append(g.initial_gap)
        K.append(np.full(k, np.nan if g.penalty_stiffness is None
                         else g.penalty_stiffness))
        ad += [g.name] * k
        yerel.append(np.arange(k))
    if not I:
        z = np.zeros(0)
        return (np.zeros(0, np.int64), np.zeros(0, np.int64),
                np.zeros((0, 3)), z, z, (), np.zeros(0, np.int64))
    return (np.concatenate(I), np.concatenate(J), np.vstack(D),
            np.concatenate(G0), np.concatenate(K), tuple(ad),
            np.concatenate(yerel))


def _aralik_satirlari(I, J, D, G0, sec, n_cols):
    """Seçili çiftler: c·u = −g0, c = [−n (i) | +n (j)]."""
    idx = np.flatnonzero(sec)
    k = idx.size
    if not k:
        return sp.csr_matrix((0, n_cols)), np.zeros(0)
    sat = np.repeat(np.arange(k), 6)
    sut = np.concatenate([3 * I[idx][:, None] + np.arange(3)[None, :],
                          3 * J[idx][:, None] + np.arange(3)[None, :]],
                         axis=1).reshape(-1)
    deg = np.concatenate([-D[idx], D[idx]], axis=1).reshape(-1)
    nz = deg != 0.0
    C = sp.coo_matrix((deg[nz], (sat[nz], sut[nz])), shape=(k, n_cols))
    return C.tocsr(), -G0[idx]


def _carpanlar(n, sabit, C, r, hedef, kuvvet_olcegi):
    """Aᵀμ = r (A = [C; birim satırlar(sabit)]); ``hedef`` C satırlarının μ'sü.

    Hedef satırı içeren satır–DOF bileşeninde en küçük kareler; rank eksikse
    (çarpan belirsiz) ya da denge kalıntısı kapıyı aşarsa ``ContactError``."""
    hedef = np.asarray(hedef, dtype=np.int64)
    if not hedef.size:
        return np.zeros(0)
    ne = sabit.size
    Ef = sp.csr_matrix((np.ones(ne), (np.arange(ne), sabit)), shape=(ne, n))
    A = sp.vstack([C.tocsr(), Ef]).tocsr()
    mA = A.shape[0]
    coo = A.tocoo()
    G = sp.coo_matrix((np.ones(coo.nnz), (coo.row, mA + coo.col)),
                      shape=(mA + n, mA + n))
    _, et = connected_components(G, directed=False)
    satir_et = et[:mA]
    dof_et = et[mA:]
    mu = np.full(hedef.size, np.nan)
    sira_s = np.argsort(satir_et, kind='stable')
    sira_d = np.argsort(dof_et, kind='stable')
    ss = satir_et[sira_s]
    dd = dof_et[sira_d]
    konum = {int(h): i for i, h in enumerate(hedef)}
    for lab in np.unique(satir_et[hedef]):
        rs = sira_s[np.searchsorted(ss, lab, 'left'):
                    np.searchsorted(ss, lab, 'right')]
        ds = sira_d[np.searchsorted(dd, lab, 'left'):
                    np.searchsorted(dd, lab, 'right')]
        if ds.size > MPC_COMPONENT_MAX_DOF:
            raise ContactError(f'temas çarpanı bileşeni {ds.size} DOF — tavan '
                               f'{MPC_COMPONENT_MAX_DOF}')
        Ad = A[rs][:, ds].toarray()
        sol, _, rank, _ = np.linalg.lstsq(Ad.T, r[ds], rcond=None)
        if rank < rs.size:
            raise ContactError('temas kuvveti belirsiz: aralık satırı başka '
                               'kısıtlarla doğrusal bağımlı (ör. çiftin iki '
                               'düğümü de kapanma yönünde sabit)')
        kal = float(np.max(np.abs(Ad.T @ sol - r[ds])))
        if kal > CONTACT_EQUILIBRIUM_REL_TOL * kuvvet_olcegi:
            raise ContactError(f'temas çarpanı denge kalıntısı {kal:.3e} > '
                               f'{CONTACT_EQUILIBRIUM_REL_TOL:g}·'
                               f'{kuvvet_olcegi:.3e}')
        for yer, satir in enumerate(rs):
            if int(satir) in konum:
                mu[konum[int(satir)]] = sol[yer]
    return mu


# ---------------------------------------------------------------------------
# tek adım
# ---------------------------------------------------------------------------
def _adim(model: Model3D, step, method, max_dof, s_kilit):
    _destek(model, step)
    pm = pt.build_pretension_mesh(model)
    gaps = model.gaps if step.active_gaps else ()
    pt.check_constraints_on_cut(model, pm, step, gaps)
    n_aug = pm.n_dof
    istenen = method
    secim = None
    if method == AUTO_METHOD:
        method, secim = select_method(n_aug, max_dof)
    if method not in SOLVER_METHODS:
        raise SolverError(f'bilinmeyen yöntem {method!r}; '
                          f'{(AUTO_METHOD,) + SOLVER_METHODS}')
    tavan = SOLVER_MAX_DOF[method] if max_dof is None else int(max_dof)
    if n_aug > tavan:
        raise SolverLimitError(
            f'model {n_aug} DOF (ön yük kopyaları dahil) — {method} için '
            f'ölçülmüş tavan {tavan} DOF; ağ sınırı (sahte kaba ağ yok, F5 '
            'gri + "ağ sınırı" der)')
    N0 = model.n_nodes
    Na = pm.n_nodes
    ns = pm.n_extra
    nv = 3 * N0 + ns
    # sabit DOF'lar: model BC'leri (asıl düğümler) + kilitli / verilmiş s
    sabit0, deger0 = solve3d._kisitlar(model, bos_izin=True)
    s_sabit, s_deger = [], []
    F_s = np.zeros(ns)
    kip = {}
    for sec in pm.sections:
        k = sec.s_index
        if step.pretension_mode == 'lock':
            if s_kilit is None:
                raise SolverError(f'{step.name}: kilit kipi önceki adımın '
                                  'kısalmasını ister (solve_steps)')
            s_sabit.append(k)
            s_deger.append(float(s_kilit[k]))
            kip[sec.name] = 'lock'
        elif sec.kind == 'displacement':
            s_sabit.append(k)
            s_deger.append(sec.value)
            kip[sec.name] = 'displacement'
        else:
            F_s[k] = sec.value
            kip[sec.name] = 'force'
    s_sabit = np.array(s_sabit, dtype=np.int64)
    s_deger = np.array(s_deger, dtype=float)
    sabit_v = np.concatenate([sabit0, 3 * N0 + s_sabit])
    deger_v = np.concatenate([deger0, s_deger])
    sabit_a = np.concatenate([sabit0, 3 * Na + s_sabit])
    # toplama artırılmış ağda (eleman sırası modelinkiyle aynı)
    t0 = time.perf_counter()
    anahtar, idx = model.element_materials()
    D_list = np.stack([elasticity_matrix(model.materials[a].E,
                                         model.materials[a].nu)
                       for a in anahtar])
    K = assemble_stiffness(pm.nodes, pm.elements, (D_list, idx))
    t_top = time.perf_counter() - t0
    F_aug = np.concatenate([_yuk_vektoru(model, step, pm.nodes, pm.elements),
                            F_s])
    K_aug = sp.block_diag((K, sp.csr_matrix((ns, ns))), format='csr') \
        if ns else K.tocsr()
    P = pt.elimination_map(pm)
    Kv = (P.T @ K_aug @ P).tocsr()
    Fv = P.T @ F_aug
    # kısıt satırları
    mpc_v = constraint_rows(model, n_cols=nv, bos_izin=True)
    mpc_a = ConstraintRows(_genislet(mpc_v.C, n_aug), mpc_v.b, mpc_v.origin)
    C_tie, _, koken_tie = pt.tie_rows(pm)
    I, J, Dn, G0, Kpen, cift_ad, cift_yerel = _ciftler(gaps)
    kesin = np.isnan(Kpen)
    ceza = ~kesin
    X0 = model.nodes
    L_olcek = float(np.linalg.norm(X0.max(axis=0) - X0.min(axis=0))) or 1.0
    aktif = G0 <= CONTACT_TOL_REL * L_olcek
    gorulen = {aktif.tobytes()}
    gecmis = []
    f_dis = max(float(np.max(np.abs(Fv))) if Fv.size else 0.0,
                float(np.max(np.abs(F_s))) if ns else 0.0)
    for yineleme in range(1, CONTACT_MAX_ITER + 1):
        a_kesin = aktif & kesin
        a_ceza = aktif & ceza
        Cg_v, bg = _aralik_satirlari(I, J, Dn, G0, a_kesin, nv)
        rows_v = ConstraintRows(sp.vstack([mpc_v.C, Cg_v]).tocsr(),
                                np.concatenate([mpc_v.b, bg]),
                                mpc_v.origin + tuple(
                                    cift_ad[i] for i in np.flatnonzero(
                                        a_kesin)))
        # rijit mod kapısı: artırılmış ağ + bağ + aktif çiftler (ceza dahil)
        Cg_a, _ = _aralik_satirlari(I, J, Dn, G0, aktif, n_aug)
        rows_a = ConstraintRows(
            sp.vstack([mpc_a.C, C_tie, Cg_a]).tocsr(),
            np.zeros(mpc_a.n_rows + C_tie.shape[0] + Cg_a.shape[0]),
            mpc_a.origin + koken_tie + tuple(
                cift_ad[i] for i in np.flatnonzero(aktif)))
        rigid_mode_check_arrays(pm.nodes, pm.elements, ns, sabit_a, rows_a)
        Kit, Fit = Kv, Fv
        if a_ceza.any():
            Cp, _ = _aralik_satirlari(I, J, Dn, G0, a_ceza, nv)
            kp = Kpen[a_ceza]
            Kit = (Kv + Cp.T @ sp.diags(kp) @ Cp).tocsr()
            Fit = Fv - Cp.T @ (kp * G0[a_ceza])
        T, g, bagimsiz, mbilgi = eliminate(nv, sabit_v, deger_v, rows_v)
        Kr = (T.T @ Kit @ T).tocsr()
        fr = T.T @ (Fit - Kit @ g)
        u_r, bilgi = solve_linear_system(Kr, fr, method=method)
        v = T @ u_r + g
        if rows_v.n_rows:
            kal = rows_v.C @ v - rows_v.b
            olcek = max(float(np.max(np.abs(v))),
                        float(np.max(np.abs(rows_v.b))) if rows_v.b.size
                        else 0.0)
            mbilgi['constraint_residual_max'] = float(np.max(np.abs(kal)))
            if not mbilgi['constraint_residual_max'] <= MPC_RESIDUAL_TOL * \
                    max(olcek, 1e-300):
                raise SolverError(
                    f'kısıt kalıntısı {mbilgi["constraint_residual_max"]:.3e}'
                    f' > {MPC_RESIDUAL_TOL:g}·{olcek:.3e}')
        U = v[:3 * N0].reshape(-1, 3)
        aralik = G0 + np.einsum('kd,kd->k', Dn, U[J] - U[I])
        r_v = Fit - Kit @ v
        N = np.zeros(G0.size)
        f_olcek = max(f_dis, float(np.max(np.abs(r_v[sabit_v])))
                      if sabit_v.size else 0.0, 1e-300)
        if a_kesin.any():
            hedef = mpc_v.n_rows + np.arange(int(a_kesin.sum()))
            N[a_kesin] = -_carpanlar(nv, sabit_v, rows_v.C, r_v, hedef,
                                     f_olcek)
        if a_ceza.any():
            N[a_ceza] = -Kpen[a_ceza] * aralik[a_ceza]
        if N.size:
            f_olcek = max(f_olcek, float(np.max(np.abs(N))))
        u_olcek = max(float(np.max(np.abs(U))) if U.size else 0.0,
                      float(np.max(G0)) if G0.size else 0.0, 1e-300)
        tol_g = CONTACT_TOL_REL * u_olcek
        tol_N = CONTACT_TOL_REL * f_olcek
        yeni = aktif.copy()
        yeni[aktif & (N < -tol_N)] = False
        yeni[~aktif & (aralik < -tol_g)] = True
        gecmis.append({'n_active': int(aktif.sum()),
                       'n_released': int(np.count_nonzero(aktif & ~yeni)),
                       'n_activated': int(np.count_nonzero(~aktif & yeni))})
        if np.array_equal(yeni, aktif):
            break
        anahtar_k = yeni.tobytes()
        if anahtar_k in gorulen:
            raise ContactCycleError(
                f'{step.name}: aktif küme {yineleme}. yinelemede daha önce '
                'görülmüş bir kümeye döndü (salınım) — sonuç yayımlanmaz')
        gorulen.add(anahtar_k)
        aktif = yeni
    else:
        raise ContactNotConvergedError(
            f'{step.name}: aktif küme {CONTACT_MAX_ITER} yinelemede '
            'yakınsamadı — sonuç yayımlanmaz')
    # sonuçlar
    u_aug = P @ v
    r_aug = K_aug @ u_aug - F_aug
    T_kesit = pt.section_forces(pm, r_aug)
    onyuk = {}
    for sec in pm.sections:
        k = sec.s_index
        s_k = float(v[3 * N0 + k])
        if kip[sec.name] == 'force':
            Fi = sec.value
            if abs(T_kesit[k] - Fi) > pt.PRETENSION_FORCE_REL_TOL * max(
                    abs(Fi), f_olcek):
                raise pt.PretensionError(
                    f'{sec.name}: kesit kuvveti {T_kesit[k]:.6e} N, '
                    f'uygulanan {Fi:.6e} N — denge kapısı aşıldı')
        onyuk[sec.name] = {
            'method': pt.PRETENSION_METHOD, 'kind': sec.kind,
            'mode': kip[sec.name], 'shortening': s_k,
            'section_force': float(T_kesit[k]),
            'normal': sec.normal.tolist(),
            'n_section_nodes': int(sec.cut.size),
            'n_section_faces': sec.n_faces,
            'n_elements_reconnected': sec.n_elements_reconnected}
    # destek tepkisi: K v − F + (kesin aralık satırlarının kısıt kuvveti)
    tepki_v = Kit @ v - Fit
    if a_kesin.any():
        Cg_v, _ = _aralik_satirlari(I, J, Dn, G0, a_kesin, nv)
        tepki_v = tepki_v + Cg_v.T @ (-N[a_kesin])
    R = np.zeros(nv)
    R[sabit_v] = tepki_v[sabit_v]
    temas = {}
    for g in gaps:
        sec = np.array([a == g.name for a in cift_ad], dtype=bool)
        temas[g.name] = {
            'method': (CONTACT_METHOD_EXACT if g.penalty_stiffness is None
                       else CONTACT_METHOD_PENALTY),
            'penalty_stiffness': g.penalty_stiffness,
            'active': aktif[sec].copy(), 'gap': aralik[sec].copy(),
            'force': N[sec].copy(), 'total_force': float(N[sec].sum()),
            'penetration': (None if g.penalty_stiffness is None else
                            np.where(aktif[sec], np.maximum(-aralik[sec], 0.0),
                                     0.0))}
    bilgi.update({
        'method_requested': istenen, 'method_selection': secim,
        'step': step.name, 'n_dof': n_aug, 'n_dof_model': model.n_dof,
        'n_free': int(bagimsiz.size), 'n_fixed': int(sabit_v.size),
        'nnz': int(K.nnz), 'time_assembly_s': t_top,
        'mesh_signature': model.mesh_signature_computed, 'mpc': mbilgi,
        'pretension': onyuk, 'contact': temas,
        'contact_iterations': len(gecmis), 'contact_history': gecmis,
        'contact_tol': {'gap_m': tol_g, 'force_N': tol_N},
        'pretension_shortening': np.array(
            [float(v[3 * N0 + k]) for k in range(ns)]),
        'augmented': {'nodes': pm.nodes, 'elements': pm.elements,
                      'displacement': u_aug[:3 * Na].reshape(-1, 3)}})
    return StaticResult3D(displacement=U.copy(),
                          reaction=R[:3 * N0].reshape(-1, 3), info=bilgi)


# ---------------------------------------------------------------------------
# adımlar
# ---------------------------------------------------------------------------
def solve_steps(model: Model3D, method=AUTO_METHOD, max_dof=None):
    """Bütün adımları sırayla çözer; kilit kipi önceki adımın kısalmasını
    taşır. Dönüş: adım sırasıyla ``StaticResult3D`` listesi.

    ``method=CONDENSED_PATH``: aynı problem, rijitlik bir kez çarpanlara
    ayrılarak (``contact_condensed``); kapsamı dışındaki model adıyla
    reddedilir, bu yola sessizce dönülmez."""
    if not isinstance(model, Model3D):
        raise SolverError('model bir Model3D olmalı')
    if method == CONDENSED_PATH:
        from hrma.fea3d.contact_condensed import solve_steps_condensed
        return solve_steps_condensed(model, max_dof)
    sonuc = []
    s_kilit = None
    for st in model.steps:
        if st.pretension_mode == 'lock' or st.active_gaps or any(
                isinstance(m, pt.Pretension) for m in model.mpcs):
            r = _adim(model, st, method, max_dof, s_kilit)
            s_kilit = r.info['pretension_shortening']
        else:
            r = solve3d.solve_static(model, st.name, method, max_dof)
        sonuc.append(r)
    return sonuc


def solve_static_general(model: Model3D, step_name=None, method=AUTO_METHOD,
                         max_dof=None) -> StaticResult3D:
    """Tek adım. Kilit kipindeki adım için geriye doğru en yakın 'force'
    kipli adımdan başlayıp zinciri çözer (s o adımlardan gelir)."""
    if not isinstance(model, Model3D):
        raise SolverError('model bir Model3D olmalı')
    adlar = [st.name for st in model.steps]
    hedef = 0 if step_name is None else adlar.index(model.step(step_name).name)
    bas = hedef
    while bas > 0 and model.steps[bas].pretension_mode == 'lock':
        bas -= 1
    s_kilit = None
    r = None
    for st in model.steps[bas:hedef + 1]:
        r = _adim(model, st, method, max_dof, s_kilit)
        s_kilit = r.info['pretension_shortening']
    return r
