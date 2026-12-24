"""Temas arayüzüne indirgenmiş çözüm: bir çarpanlara ayırma, çok yük adımı.

``contact3d.solve_steps`` her yük adımının her temas yinelemesinde rijitliği
yeniden kurar, kısıtları yeniden eler ve sistemi baştan çözer. Doğrusal esnek
gövdelerde rijitlik adımdan adıma değişmez; değişen yalnız hangi çiftin
dokunduğudur. Burada rijitlik BİR KEZ, bütün aralık çiftleri açık ve ön yük
kısalması s verilmiş hâlde çarpanlara ayrılır; temas kuvvetleri N ile s, küçük
yoğun bir problemin bilinmeyenleri olur (statik yoğunlaştırma / esneklik
matrisi: Klarbring, "A mathematical programming approach to three-dimensional
contact problems with friction", CMAME 58 (1986) 175–200'ün sürtünmesiz hâli;
makalenin kendisi okunmadı, bağıntılar aşağıda baştan çıkarılmıştır).

BAĞINTILAR
----------
v = v_F + s·v_s + V_c·N. v_F: yük; v_s: s = 1, yük yok; V_c'nin i. sütunu: i.
çifte birim basma kuvveti (hepsinde bağlar ve sınır koşulları aynı). Aralık

    w = G0 + C v = w_F + s·h + H N,   h = C v_s,   H = C V_c   (H simetrik, PT)

s verildiğinde problem

    w = q + H N,  w ≥ 0,  N ≥ 0,  wᵀN = 0,   q = w_F + s·h

doğrusal tümleyicilik problemidir; H pozitif tanımlı olduğundan çözümü TEKTİR.
Blok pivotlama kullanılır; uygunsuz çift sayısı azalmazsa en küçük numaralı tek
pivota geçilir (Murty 1974), bu pivotlama pozitif tanımlı H'de sonlu adımda
biter: aktif küme yinelemesindeki salınım (``ContactCycleError``) oluşmaz.

Kesit kuvveti (karşılık teoremi: e_sᵀ K V_c = −hᵀ, a = e_sᵀ K v_s)

    T(s) = e_sᵀK v_F + a·s − hᵀN(s),   dT/ds = a + h_Aᵀ H_AA⁻¹ h_A  (A: dokunan)

parçalı doğrusal ve artandır. Kilit kipinde s önceki adımdan gelir; kuvvet
kipinde T(s) = F_i, eğimi bilinen doğru parçalarında Newton adımıyla bulunur
(kök aralığa alınır, adım aralıktan çıkarsa ikiye bölünür). Temas açıkken
cıvata flanşları yalnız öteler, a sıfırdır: sıkma kuvveti temastan gelir.

DENETİM
-------
N bulunduktan sonra tam alan tek bir çözümle kurulur ve temas koşulları
İNDİRGENMİŞ problemden değil tam alandan yeniden okunur: denge kalıntısı,
aralık ≥ 0, dokunan çiftte aralık = 0, kesit kuvveti = F_i. Biri tutmazsa sonuç
dönmez. İkinci yol ``contact3d.solve_steps``tir (testte karşılaştırılır).

KAPSAM: tek ön yük kesiti (kuvvet kipi, sonra kilit), kesin (cezasız) aralık
çiftleri, doğrusal esnek malzeme.
"""

from __future__ import annotations

import time
import warnings

import numpy as np
import scipy.linalg as sla
import scipy.sparse as sp
import scipy.sparse.linalg as spla

from hrma.fea3d import contact3d as c3
from hrma.fea3d import pretension3d as pt
from hrma.fea3d import solve3d
from hrma.fea3d.assembly3d import assemble_stiffness
from hrma.fea3d.constraints3d import (ConstraintRows, constraint_rows,
                                      eliminate, rigid_mode_check_arrays)
from hrma.fea3d.elements_tet10 import elasticity_matrix
from hrma.fea3d.solve3d import (DIRECT_RESIDUAL_TOL, SolverError,
                                SolverLimitError, StaticResult3D,
                                UnsupportedFeatureError)

__all__ = ['CONDENSED_METHOD', 'CONDENSED_MAX_DOF', 'CondensedContact',
           'ContactState', 'solve_complementarity', 'solve_steps_condensed']

CONDENSED_METHOD = 'interface_condensation_complementarity'
#: Ölçüm (24 Ara 2026, Apple M4 Max, BLAS 2 iş parçacığı, çok yüklü makine;
#: betik ``docs/scofield/raw/OH/V310/bit-gerilme-sure/olcum/tavan.py``): katı
#: örneğin 24 × M8 flanşı, ön yük + bir yük adımı. İlk satır çarpanlara ayırma
#: ve esneklik matrisidir; her ek yük 0,1 sn'nin altındadır.
CONDENSED_LIMITS = (
    {'n_dof': 50215, 'pairs': 611, 'cpu_s': 85.6, 'peak_rss_mb': 842,
     'load_1min': 64},
    {'n_dof': 91975, 'pairs': 1019, 'cpu_s': 289.1, 'peak_rss_mb': 1776,
     'load_1min': 82})
#: Ürün tavanı: ölçülmüş en büyük model. İnce düzeyin en sık yayı (çeyrekte 8
#: hücre, ``ARC_CELL_LADDER``) bu boydadır.
CONDENSED_MAX_DOF = max(q['n_dof'] for q in CONDENSED_LIMITS)
#: Simetrik kipte ayrıştırma: matris simetrik pozitif tanımlıdır, köşegen
#: pivot yeter. Ölçüldü (29 248 bilinmeyen): dolgu 20,4 milyon, varsayılan
#: COLAMD sıralamasında 34,7 milyon; çözüm başına süre de o oranda azalır.
FACTOR_OPTIONS = dict(permc_spec='MMD_AT_PLUS_A', diag_pivot_thresh=0.0,
                      options=dict(SymmetricMode=True))
#: Bir çözüm çağrısına verilen sağ taraf sayısı (bellek ⟷ hız).
RHS_BLOCK = 64
#: Esneklik matrisinin simetri kapısı (bağıl).
SYMMETRY_REL_TOL = 1e-8
#: Tek pivotlu yürüyüşün üst sınırı: çift sayısının bu katı.
PIVOT_LIMIT_FACTOR = 20
#: Kuvvet kipinde s için Newton adımı üst sınırı (ölçülen 2–4).
FORCE_MODE_MAX_ITER = 60


def solve_complementarity(M, q, tol_w, tol_n, active=None):
    """w = q + M N, w ≥ 0, N ≥ 0, wᵀN = 0. Dönüş (N, w, dokunan, yineleme).

    ``active``: başlangıç kümesi (önceki yük adımınınki). Blok pivotlama;
    uygunsuz sayısı üç kez üst üste azalmazsa Murty'nin en küçük numara
    kuralı (tek pivot)."""
    m = q.size
    act = np.zeros(m, bool) if active is None else np.array(active, bool)
    best, patience = m + 1, 3
    for k in range(1, PIVOT_LIMIT_FACTOR * max(m, 1) + 1):
        N = np.zeros(m)
        ids = np.flatnonzero(act)
        if ids.size:
            try:
                N[ids] = -sla.cho_solve(sla.cho_factor(
                    M[np.ix_(ids, ids)], check_finite=False), q[ids],
                    check_finite=False)
            except np.linalg.LinAlgError as exc:
                raise c3.ContactError(
                    'temas esneklik matrisi pozitif tanımlı değil: aralık '
                    'satırları başka kısıtlarla bağımlı') from exc
        w = q + M @ N
        w[ids] = 0.0
        wrong = np.where(act, N < -tol_n, w < -tol_w)
        n_wrong = int(np.count_nonzero(wrong))
        if not n_wrong:
            return N, w, act, k
        if n_wrong < best:
            best, patience = n_wrong, 3
        else:
            patience -= 1
        if patience > 0:
            act = act ^ wrong
        else:
            act[np.flatnonzero(wrong)[0]] ^= True
    raise c3.ContactNotConvergedError(
        f'tümleyicilik problemi {PIVOT_LIMIT_FACTOR * m} pivotta bitmedi — '
        'sonuç yayımlanmaz')


class ContactState:
    """İndirgenmiş çözüm: yük, kısalma, temas kuvvetleri ve aralıklar."""

    def __init__(self, load, mode, shortening, force, gap, active,
                 section_force, iterations, tol):
        self.load, self.mode, self.shortening = load, mode, shortening
        self.force, self.gap, self.active = force, gap, active
        self.section_force, self.iterations = section_force, iterations
        self.tol = tol


class CondensedContact:
    """Bir modelin temas arayüzüne indirgenmiş hâli (bir çarpanlara ayırma)."""

    def __init__(self, model, max_dof=None):
        t0 = time.process_time()
        self.model = model
        self.pm = pm = pt.build_pretension_mesh(model)
        if len(pm.sections) != 1 or pm.sections[0].kind != 'force':
            raise UnsupportedFeatureError(
                'indirgenmiş temas çözümü tek ve kuvvet kipinde ön yük '
                'kesiti ister')
        if not model.gaps or any(g.penalty_stiffness is not None
                                 for g in model.gaps):
            raise UnsupportedFeatureError(
                'indirgenmiş temas çözümü kesin (cezasız) aralık çiftleri '
                'ister')
        limit = CONDENSED_MAX_DOF if max_dof is None else int(max_dof)
        if pm.n_dof > limit:
            raise SolverLimitError(
                f'model {pm.n_dof} DOF — indirgenmiş temas çözümü için '
                f'ölçülmüş tavan {limit} DOF; ağ sınırı')
        for st in model.steps:
            c3._destek(model, st)
            pt.check_constraints_on_cut(model, pm, st, model.gaps)
        self.section = pm.sections[0]
        self.preload = float(self.section.value)
        n0 = model.n_nodes
        nv, self.s_dof = 3 * n0 + 1, 3 * n0
        names, index = model.element_materials()
        D = np.stack([elasticity_matrix(model.materials[a].E,
                                        model.materials[a].nu)
                      for a in names])
        K = assemble_stiffness(pm.nodes, pm.elements, (D, index))
        self.K_aug = sp.block_diag((K, sp.csr_matrix((1, 1))), format='csr')
        self.P = pt.elimination_map(pm)
        self.K = (self.P.T @ self.K_aug @ self.P).tocsr()
        self.K_s = np.asarray(self.K[self.s_dof].todense()).ravel()
        bc, value = solve3d._kisitlar(model, bos_izin=True)
        self.bc = bc
        rows = constraint_rows(model, n_cols=nv, bos_izin=True)
        self.rows = rows
        tie, _, origin = pt.tie_rows(pm)
        rigid_mode_check_arrays(
            pm.nodes, pm.elements, 1, np.append(bc, 3 * pm.n_nodes),
            ConstraintRows(sp.vstack([c3._genislet(rows.C, pm.n_dof),
                                      tie]).tocsr(),
                           np.zeros(rows.n_rows + tie.shape[0]),
                           rows.origin + origin))
        self.T, self.g, self.free, self.mpc_info = eliminate(
            nv, np.append(bc, self.s_dof), np.append(value, 0.0), rows)
        self.K_r = (self.T.T @ self.K @ self.T).tocsc()
        self.time_setup_s = time.process_time() - t0
        t0 = time.process_time()
        with warnings.catch_warnings():
            warnings.simplefilter('error', spla.MatrixRankWarning)
            try:
                self.factor = spla.splu(self.K_r, **FACTOR_OPTIONS)
            except (spla.MatrixRankWarning, RuntimeError) as exc:
                raise SolverError('temas açıkken rijitlik tekil: gövdeler '
                                  f'cıvatayla tutulmuyor ({exc})') from exc
        self.time_factor_s = time.process_time() - t0
        t0 = time.process_time()
        (self.I, self.J, self.dir, self.G0, _, self.pair_name,
         _) = c3._ciftler(model.gaps)
        self.C, _ = c3._aralik_satirlari(self.I, self.J, self.dir, self.G0,
                                         np.ones(self.G0.size, bool), nv)
        # kısalma s = 1 (yük yok); s hiçbir bağ satırına girmez
        self.v_s = np.zeros(nv)
        self.v_s[self.s_dof] = 1.0
        self.v_s += self.T @ self._solve(-(self.T.T @ self.K_s))
        self.h = self.C @ self.v_s
        self.a = float(self.K_s @ self.v_s)
        B = (self.C @ self.T).tocsr()
        m = B.shape[0]
        H = np.empty((m, m))
        for i in range(0, m, RHS_BLOCK):
            H[:, i:i + RHS_BLOCK] = B @ self.factor.solve(
                B[i:i + RHS_BLOCK].toarray().T)
        skew = float(np.max(np.abs(H - H.T)))
        if not skew <= SYMMETRY_REL_TOL * float(np.max(np.abs(H))):
            raise SolverError(f'temas esneklik matrisi simetrik değil '
                              f'({skew:.3e})')
        self.H = 0.5 * (H + H.T)
        self.time_condense_s = time.process_time() - t0
        self._loaded = {}

    # -- indirgenmiş problem --------------------------------------------------
    def _solve(self, rhs):
        """Kr x = rhs; bir yinelemeli iyileştirme ve kalıntı kapısı."""
        x = self.factor.solve(rhs)
        x = x + self.factor.solve(rhs - self.K_r @ x)
        size = float(np.linalg.norm(rhs))
        left = float(np.linalg.norm(self.K_r @ x - rhs))
        if not left <= DIRECT_RESIDUAL_TOL * max(size, 1e-300):
            raise SolverError(f'SuperLU: bağıl kalıntı {left / size:.3e} > '
                              f'{DIRECT_RESIDUAL_TOL:g}')
        return x

    def _load(self, name):
        """(F, w_F, e_sᵀK v_F) — adımın yüküyle, temas açık ve s = 0."""
        if name not in self._loaded:
            step = self.model.step(name)
            F = self.P.T @ np.append(c3._yuk_vektoru(
                self.model, step, self.pm.nodes, self.pm.elements), 0.0)
            v = self.T @ self._solve(self.T.T @ (F - self.K @ self.g)) \
                + self.g
            self._loaded[name] = (F, self.G0 + self.C @ v,
                                  float(self.K_s @ v), v)
        return self._loaded[name]

    def solve(self, name, shortening=None, scale=1.0, active=None):
        """Bir yük adımı. ``shortening`` None: kuvvet kipi (s bulunur);
        verilirse kilit kipi. ``scale``: adımın yüküne çarpan."""
        F, w1, t1, v1 = self._load(name)
        if scale != 1.0:
            # yük doğrusaldır; verilen yer değiştirme ve aralık payı değil
            F0, w0, t0, v0 = self._load_free()
            w1, t1 = w0 + scale * (w1 - w0), t0 + scale * (t1 - t0)
            v1 = v0 + scale * (v1 - v0)
        size = max(abs(self.preload), scale * float(np.max(np.abs(F))),
                   1e-300)
        tol_n = c3.CONTACT_TOL_REL * size
        if active is None:
            active = self.G0 <= c3.CONTACT_TOL_REL * float(np.linalg.norm(
                np.ptp(self.model.nodes, axis=0)))
        count = 0

        def at(s, start):
            """Verilen s'de temas: (N, w, küme, T, dT/ds, w toleransı)."""
            nonlocal count
            q = w1 + s * self.h
            tol_w = c3.CONTACT_TOL_REL * max(
                float(np.max(np.abs(v1))),
                abs(s) * float(np.max(np.abs(self.v_s))), 1e-300)
            N, w, act, k = solve_complementarity(self.H, q, tol_w, tol_n,
                                                 start)
            count += k
            return N, w, act, t1 + self.a * s - float(self.h @ N), \
                self._slope(act), tol_w
        if shortening is not None:
            s = float(shortening)
            N, w, act, section, _, tol_w = at(s, active)
        else:
            # başlangıç: bütün çiftler dokunuyormuş gibi
            x = sla.solve(self.H, np.column_stack([w1, self.h]),
                          assume_a='pos', check_finite=False)
            s = (self.preload - t1 - float(self.h @ x[:, 0])) / (
                self.a + float(self.h @ x[:, 1]))
            low, high = -np.inf, np.inf
            for _ in range(FORCE_MODE_MAX_ITER):
                N, w, act, section, slope, tol_w = at(s, active)
                miss = self.preload - section
                if abs(miss) <= c3.CONTACT_TOL_REL * abs(self.preload):
                    break
                low, high = (s, high) if miss > 0 else (low, s)
                active = act
                step = miss / slope if slope > 0 else np.nan
                if not low < s + step < high:
                    if not (np.isfinite(low) and np.isfinite(high)):
                        raise c3.ContactError(
                            f'{name}: ön yük temasla taşınamıyor')
                    s = 0.5 * (low + high)
                else:
                    s += step
            else:
                raise c3.ContactNotConvergedError(
                    f'{name}: ön yük kısalması {FORCE_MODE_MAX_ITER} adımda '
                    'bulunamadı')
        return ContactState((name, float(scale)),
                            'force' if shortening is None else 'lock', s, N,
                            w, act, section, count, (tol_w, tol_n))

    def _slope(self, act):
        ids = np.flatnonzero(act)
        if not ids.size:
            return self.a
        return self.a + float(self.h[ids] @ sla.solve(
            self.H[np.ix_(ids, ids)], self.h[ids], assume_a='pos',
            check_finite=False))

    def _load_free(self):
        if None not in self._loaded:
            v = self.T @ self._solve(-(self.T.T @ (self.K @ self.g))) \
                + self.g if np.any(self.g) else np.zeros(self.g.size)
            self._loaded[None] = (np.zeros(self.g.size), self.G0 + self.C @ v,
                                  float(self.K_s @ v), v)
        return self._loaded[None]

    # -- tam alan -------------------------------------------------------------
    def expand(self, state) -> StaticResult3D:
        """Tam yer değiştirme alanı; temas koşulları alandan denetlenir."""
        t0 = time.process_time()
        model, pm = self.model, self.pm
        name, scale = state.load
        F = scale * self._load(name)[0]
        if state.mode == 'force':
            F = F.copy()
            F[self.s_dof] += self.preload
        push = self.C.T @ state.force
        base = self.g.copy()
        base[self.s_dof] = state.shortening
        v = base + self.T @ self._solve(self.T.T @ (F + push - self.K @ base))
        residual = self.K @ v - F - push
        U = v[:3 * model.n_nodes].reshape(-1, 3)
        gap = self.G0 + self.C @ v
        force_size = max(abs(self.preload), float(np.max(np.abs(F))),
                         float(np.max(np.abs(state.force))))
        gap_tol = 10 * c3.CONTACT_EQUILIBRIUM_REL_TOL * max(
            float(np.max(np.abs(U))), 1e-300)
        inner = float(np.max(np.abs(self.T.T @ residual)))
        if inner > c3.CONTACT_EQUILIBRIUM_REL_TOL * force_size:
            raise c3.ContactError(f'{name}: denge kalıntısı {inner:.3e} N')
        if np.any(gap < -gap_tol) or np.any(np.abs(gap[state.active])
                                            > gap_tol):
            raise c3.ContactError(f'{name}: tam alandaki aralık indirgenmiş '
                                  'çözümle tutmuyor')
        u_aug = self.P @ v
        F_aug = np.append(scale * c3._yuk_vektoru(
            model, model.step(name), pm.nodes, pm.elements),
            self.preload if state.mode == 'force' else 0.0)
        cut = float(pt.section_forces(pm, self.K_aug @ u_aug - F_aug)[0])
        if abs(cut - state.section_force) > pt.PRETENSION_FORCE_REL_TOL * \
                force_size:
            raise pt.PretensionError(
                f'{self.section.name}: kesit kuvveti {cut:.6e} N, indirgenmiş '
                f'çözüm {state.section_force:.6e} N')
        R = np.zeros(v.size)
        R[self.bc] = residual[self.bc]
        contact = {}
        for g in model.gaps:
            pick = np.array([a == g.name for a in self.pair_name], bool)
            contact[g.name] = {
                'method': CONDENSED_METHOD, 'penalty_stiffness': None,
                'active': state.active[pick].copy(), 'gap': gap[pick].copy(),
                'force': state.force[pick].copy(),
                'total_force': float(state.force[pick].sum()),
                'penetration': None}
        info = {
            'condensed': self,
            'method': 'superlu', 'permc_spec': FACTOR_OPTIONS['permc_spec'],
            'step': name, 'load_scale': scale, 'n_dof': pm.n_dof,
            'n_dof_model': model.n_dof, 'n_free': int(self.free.size),
            'n_fixed': int(self.bc.size) + 1, 'mpc': self.mpc_info,
            'mesh_signature': model.mesh_signature_computed,
            'residual_rel': inner / force_size,
            'time_setup_s': self.time_setup_s,
            'time_factor_s': self.time_factor_s,
            'time_condense_s': self.time_condense_s,
            'time_solve_s': time.process_time() - t0,
            'pretension': {self.section.name: {
                'method': pt.PRETENSION_METHOD, 'kind': self.section.kind,
                'mode': state.mode, 'shortening': state.shortening,
                'section_force': cut, 'normal': self.section.normal.tolist(),
                'n_section_nodes': int(self.section.cut.size),
                'n_section_faces': self.section.n_faces,
                'n_elements_reconnected':
                    self.section.n_elements_reconnected}},
            'contact': contact, 'contact_iterations': state.iterations,
            'contact_tol': {'gap_m': state.tol[0], 'force_N': state.tol[1]},
            'pretension_shortening': np.array([state.shortening]),
            'augmented': {'nodes': pm.nodes, 'elements': pm.elements,
                          'displacement': u_aug[:3 * pm.n_nodes].reshape(
                              -1, 3)}}
        return StaticResult3D(displacement=U.copy(),
                              reaction=R[:3 * model.n_nodes].reshape(-1, 3),
                              info=info)


def solve_steps_condensed(model, max_dof=None):
    """``contact3d.solve_steps``in karşılığı: adımlar sırayla, tek çarpanlara
    ayırmayla. Dönüş adım sırasıyla ``StaticResult3D`` listesi;
    ``info['condensed']`` başka yükleri denemek içindir (``solve``)."""
    c = CondensedContact(model, max_dof)
    out, s, active = [], None, None
    for st in model.steps:
        if not st.active_gaps:
            raise UnsupportedFeatureError(f'{st.name}: adımda temas kapalı')
        if st.pretension_mode == 'lock' and s is None:
            raise SolverError(f'{st.name}: kilit kipi önceki adımın '
                              'kısalmasını ister')
        state = c.solve(st.name, s if st.pretension_mode == 'lock' else None,
                        active=active)
        s, active = state.shortening, state.active
        out.append(c.expand(state))
    return out
