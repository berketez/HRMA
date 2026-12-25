"""3B ısı iletimi (tet10): kararlı ve geçici (V35 FEA3D-MODAL).

    ρ c_p(T) ∂T/∂t = ∇·(k(T) ∇T)
    T = T̄ (``TemperatureBC``) · −k ∂T/∂n = −q (``HeatFluxLoad``, q > 0 katıya
    GİRER) · −k ∂T/∂n = h (T − T_∞) (``FilmLoad``) · geri kalan yüz ADYABATİK

Zayıf form: [K(T) + H] T = F, K_ab = ∫ k ∇N_a·∇N_b dV (4 noktalı Gauss; k
noktadaki T'de), H_ab = ∫ h N_a N_b dA, F_a = ∫ q N_a dA + ∫ h T_∞ N_a dA
(Dunavant 6 noktalı 4. derece kural; düz yüzde kesin). Geçici: C_ab = ∫ ρ c_p
N_a N_b dV TUTARLI matris (``mass3d``; tet10 satır toplamı topaklaması köşeye
negatif sığa verir, kullanılamaz).

Kaynaklar: H. S. Carslaw, J. C. Jaeger, *Conduction of Heat in Solids*, 2.
bs. (1959); R. W. Lewis, K. Morgan, H. R. Thomas, K. N. Seetharamu, *The
Finite Element Method in Heat Transfer Analysis* (1996) (sayfalar
doğrulanmadı; doğruluk analitik ve NAFEMS vakalarıyla ölçülür —
``tests/fea3d/test_thermal3d.py``).

DOĞRUSAL OLMAMA
---------------
k(T) ve c_p(T) tabloları parçalı doğrusaldır. Picard yinelemesi, kabul
ölçütü DOĞRUSAL OLMAYAN kalıntı: ‖b(T) − A(T) T‖ / ‖b‖ ≤
``NONLINEAR_RTOL``; ``PICARD_MAX_ITER`` içinde inmezse
``SolverNotConvergedError`` (sonuç dönmez). Yineleme sırasında tablo dışı
sıcaklık uç değere kırpılır, ama yakınsayan çözüm tablonun dışındaysa
``PropertyRangeError``: tablo dışına SESSİZ dış değerleme yok.
Denklem θ = T − T_kaydırma ile çözülür (K·1 = 0): mutlak sıcaklık düzeyi
(300 K) küçük ΔT'nin basamağını yemez.

ZAMAN
-----
θ-yöntemi: θ = 1 geri Euler (1. mertebe, L-kararlı; varsayılan), θ = 0,5
Crank–Nicolson (2. mertebe). Crank–Nicolson L-kararlı değildir: ani sınır
koşulunun yüksek modlarını sönümlemez (ölçüldü: Bi = 1 levhada mertebe
bozuldu, OLCUT.md EK 2). Bu yüzden θ = 0,5'te ilk ``RANNACHER_STEPS`` adım
ikişer yarım geri Euler adımına bölünür (R. Rannacher, *Numer. Math.* 43
(1984) 309–327; sayfa doğrulanmadı); yarım adımın matrisi C/(Δt/2) + A =
2 (C/Δt + A/2) olduğundan çarpanlar yeniden kullanılır. Sığa c_p orta sıcaklıkta
(½(Tⁿ + Tⁿ⁺¹)) alınır: parçalı doğrusal c_p'de bir tablo aralığı içindeki
entalpi farkını kesin verir. Tutarlı sığada ayrık maksimum ilkesi garanti
DEĞİLDİR (E. Rank, C. Katz, H. Werner, *Int. J. Numer. Methods Eng.* 19
(1983) 1771–1782); aşım ölçülür ve yazılır (``info['max_principle']``).

ENERJİ
------
Kararlı: tutulan düğümlerden giren ısı + akı + taşınım = 0. Geçici: her
adımda giren ısı = depolanan ısı (ayrık şemanın kendi özdeşliği). Kapanış
``info['energy']``'de; ``ENERGY_TOL`` aşılırsa ``ThermalError``.

KAPSAM (fail-closed)
--------------------
* Işıma, hacimsel ısı kaynağı, temas ısıl direnci YOK. Modelde ``Equation``
  bağı, ön yük kesiti ya da etkin aralık varsa ısıl bağın ne olduğu
  belirsizdir → ``UnsupportedFeatureError``. Ayna düzlemi doğal olarak
  adyabatiktir; çevrimsel simetri T_ana = T_bağımlı bağıyla uygulanır.
* Kararlı çözümde her bağlı bileşen en az bir sıcaklık ya da taşınım sınırı
  taşımalı; değilse çözüm tanımsız → ``ThermalError``.
* ``Material3D`` özgül ısı taşımaz: geçici çözüm ``HeatCapacity`` eşlemesini
  (künyeli) ister; eksikse adlı hata.
"""

from __future__ import annotations

import math
import numbers
import time
from dataclasses import dataclass, field
from typing import Callable, Mapping, Optional, Union

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla
from scipy.sparse.csgraph import connected_components

from hrma.fea3d.assembly3d import (DUNAVANT6_POINTS, DUNAVANT6_WEIGHTS,
                                   stiffness_pattern, tri6_shape_functions)
from hrma.fea3d.constraints3d import (ConstraintRows, _cevrimsel_satirlari,
                                      eliminate)
from hrma.fea3d.elements_tet10 import (GAUSS4_POINTS, GAUSS4_WEIGHTS,
                                       check_jacobians, element_volumes,
                                       jacobians, shape_functions)
from hrma.fea3d.mass3d import (MASS_SHAPE, P_FORMAL_TEMPERATURE,
                               assemble_scalar, assemble_scalar_mass,
                               element_density, ladder_with_order)
from hrma.fea3d.model import (CyclicSymmetry, FilmLoad, HeatFluxLoad,
                              MirrorSymmetry, Model3D, TemperatureBC,
                              _tablo_ya_da_sayi)
from hrma.fea3d.solve3d import (AUTO_METHOD, DIRECT_RESIDUAL_TOL, PERMC_SPEC,
                                SOLVER_MAX_DOF, SOLVER_METHODS, SolverError,
                                SolverLimitError, SolverNotConvergedError,
                                UnsupportedFeatureError, select_method,
                                solve_linear_system)
from hrma.fea3d.surface import face_node_ids

__all__ = [
    'NONLINEAR_RTOL', 'PICARD_MAX_ITER', 'ENERGY_TOL', 'HISTORY_MAX_VALUES',
    'THETA_SCHEMES', 'RANNACHER_STEPS', 'ThermalError', 'PropertyRangeError', 'HeatCapacity',
    'ThermalResult3D', 'TransientThermalResult3D', 'conductivity_matrix',
    'film_terms', 'flux_vector', 'solve_steady_thermal',
    'solve_transient_thermal', 'nodal_heat_flux', 'temperature_ladder',
]

#: Doğrusal olmayan bağıl kalıntı kapısı: CG yolunun hedefinin (1e-10,
#: ``ITERATIVE_RTOL``) bir mertebe üstü.
NONLINEAR_RTOL = 1e-9
PICARD_MAX_ITER = 60
#: Enerji kapanışı kapısı (bağıl). Ayrık özdeşliktir; yalnız çözücü kalıntısı
#: ve yuvarlama kadar açılabilir.
ENERGY_TOL = 1e-6
#: Zaman geçmişi bellek tavanı (değer sayısı; 8 bayt → 160 MB).
HISTORY_MAX_VALUES = 20_000_000
#: İzinli θ: geri Euler ve Crank–Nicolson.
THETA_SCHEMES = (1.0, 0.5)
#: Crank–Nicolson başlangıcı: ilk bu kadar adım ikişer yarım geri Euler adımı.
RANNACHER_STEPS = 2


class ThermalError(SolverError):
    """Isı iletimi çözümü üretilemedi (sınır koşulu, enerji, girdi)."""


class PropertyRangeError(ThermalError):
    """Çözülen sıcaklık özellik tablosunun dışında (dış değerleme yok)."""


@dataclass(frozen=True)
class HeatCapacity:
    """Özgül ısı c_p [J/(kg·K)]: sayı ya da ((T [K], c_p), …); künye zorunlu."""
    specific_heat: Union[float, tuple]
    source: str

    def __post_init__(self):
        v = _tablo_ya_da_sayi(self.specific_heat, 'specific_heat')
        if v is None:
            raise ThermalError('specific_heat verilmedi')
        object.__setattr__(self, 'specific_heat', v)
        if not isinstance(self.source, str) or not self.source.strip():
            raise ThermalError('özgül ısı künyesi (source) zorunlu')


@dataclass
class ThermalResult3D:
    """Kararlı çözüm: ``temperature`` (N,) [K], ``heat_flux_gauss``
    (E, 4, 3) [W/m²] (−k∇T), ``info``."""
    temperature: np.ndarray
    heat_flux_gauss: np.ndarray
    info: dict = field(default_factory=dict)


@dataclass
class TransientThermalResult3D:
    """Geçici çözüm: ``times`` (m,) [s], ``temperatures`` (m, N) [K]."""
    times: np.ndarray
    temperatures: np.ndarray
    info: dict = field(default_factory=dict)

    @property
    def final(self):
        return self.temperatures[-1]


# ---------------------------------------------------------------------------
# Özellikler
# ---------------------------------------------------------------------------
class _Ozellik:
    """Eleman başına malzeme özelliği; T'de değerlendirir."""

    def __init__(self, model, degerler, ad):
        self.anahtar, self.idx = model.element_materials()
        self.deger = [degerler[k] for k in self.anahtar]
        self.ad = ad
        self.sabit = all(isinstance(v, float) for v in self.deger)

    def degerlendir(self, T):
        """``T`` (E, P) → özellik (E, P); tablo dışı uç değere kırpılır."""
        out = np.empty(T.shape)
        for m, v in enumerate(self.deger):
            sec = self.idx == m
            if isinstance(v, float):
                out[sec] = v
            else:
                t = np.array(v)
                out[sec] = np.interp(T[sec], t[:, 0], t[:, 1])
        return out

    def aralik_denetimi(self, T_dugum, elems):
        for m, v in enumerate(self.deger):
            if isinstance(v, float):
                continue
            Tm = T_dugum[np.unique(elems[self.idx == m])]
            alt, ust = v[0][0], v[-1][0]
            if Tm.min() < alt or Tm.max() > ust:
                raise PropertyRangeError(
                    f'{self.anahtar[m]!r} {self.ad} tablosu {alt:g}–{ust:g} K; '
                    f'çözülen sıcaklık {Tm.min():.6g}–{Tm.max():.6g} K — '
                    'dış değerleme yapılmaz')


# ---------------------------------------------------------------------------
# Eleman ve yüz terimleri
# ---------------------------------------------------------------------------
_GAUSS_N, _GAUSS_DN = shape_functions(GAUSS4_POINTS)


class _Geometri:
    """Gauss noktası gradyanları bir kez hesaplanır (Picard'da yeniden
    kullanılır)."""

    def __init__(self, nodes, elems):
        self.nodes = np.asarray(nodes, dtype=float)
        self.elems = np.asarray(elems, dtype=np.int64)
        X = self.nodes[self.elems]
        check_jacobians(X)
        self.grad = np.empty((X.shape[0], 4, 3, 10))
        self.w = np.empty((X.shape[0], 4))
        for g in range(4):
            J, detJ = jacobians(X, _GAUSS_DN[g])
            self.grad[:, g] = np.linalg.inv(J) @ _GAUSS_DN[g].T
            self.w[:, g] = GAUSS4_WEIGHTS[g] * detJ
        self.pattern = stiffness_pattern(self.elems, self.nodes.shape[0])

    def gauss_T(self, T):
        return T[self.elems] @ _GAUSS_N.T                      # (E, 4)

    def matris(self, k):
        """K (N × N), k (E, 4)."""
        def blok(i, j):
            G = self.grad[i:j]
            wk = (self.w[i:j] * k[i:j])[:, :, None, None]
            return np.sum(np.swapaxes(G, 2, 3) @ (wk * G), axis=1)
        return assemble_scalar(blok, self.elems, self.nodes.shape[0],
                               pattern=self.pattern)

    def aki(self, T, k):
        return -k[:, :, None] * np.einsum('egma,ea->egm', self.grad,
                                          T[self.elems])


def conductivity_matrix(nodes, elems, k) -> sp.csr_matrix:
    """∫ k ∇N_a·∇N_b dV (N × N); ``k`` sayı, (E,) ya da (E, 4) [W/(m·K)]."""
    g = _Geometri(nodes, elems)
    k = np.asarray(k, dtype=float)
    k = np.broadcast_to(k[:, None] if k.ndim == 1 else k, g.w.shape)
    if not np.all(np.isfinite(k)) or np.any(k <= 0.0):
        raise ThermalError('iletkenlik pozitif sonlu olmalı')
    return g.matris(k)


def _yuz(nodes, elems, faces):
    """Yüz düğümleri (k, 6), noktada N (P, 6), alan ağırlığı (k, P)."""
    dug = face_node_ids(elems, faces)
    X = np.asarray(nodes, dtype=float)[dug]
    N, dN = tri6_shape_functions(DUNAVANT6_POINTS)
    dA = np.empty((dug.shape[0], N.shape[0]))
    for q in range(N.shape[0]):
        t = np.einsum('ad,kam->kdm', dN[q], X)
        dA[:, q] = DUNAVANT6_WEIGHTS[q] * np.linalg.norm(
            np.cross(t[:, 0], t[:, 1]), axis=1)
    return dug, N, dA


def flux_vector(nodes, elems, faces) -> np.ndarray:
    """∫ N_a dA (N,) — birim akının (1 W/m²) tutarlı düğüm yükü."""
    dug, N, dA = _yuz(nodes, elems, faces)
    return np.bincount(dug.reshape(-1), weights=(dA @ N).reshape(-1),
                       minlength=np.asarray(nodes).shape[0])


def film_terms(nodes, elems, faces, h):
    """(H, g): H_ab = ∫ h N_a N_b dA (N × N), g_a = ∫ h N_a dA."""
    n = np.asarray(nodes).shape[0]
    dug, N, dA = _yuz(nodes, elems, faces)
    H = np.einsum('kq,qa,qb->kab', float(h) * dA, N, N)
    s = np.repeat(dug, 6, axis=1).reshape(-1)
    c = np.tile(dug, (1, 6)).reshape(-1)
    M = sp.coo_matrix((H.reshape(-1), (s, c)), shape=(n, n)).tocsr()
    return M, float(h) * flux_vector(nodes, elems, faces)


# ---------------------------------------------------------------------------
# Ortak hazırlık
# ---------------------------------------------------------------------------
class _Problem:
    """Adımın sınır koşulları, indirgeme işleci ve zaman işlevleri."""

    def __init__(self, model, step_name, time_functions=None):
        if not isinstance(model, Model3D):
            raise ThermalError('model bir Model3D olmalı')
        step = model.steps[0] if step_name is None else model.step(step_name)
        if step.kind != 'thermal':
            raise ThermalError(f'{step.name}: {step.kind!r} adımı ısıl değil '
                               "(kind 'thermal' olmalı)")
        if model.gaps:
            raise UnsupportedFeatureError(
                'ısıl: modelde aralık çifti var; temas ısıl direnci '
                'tanımlı değil')
        self.model, self.step = model, step
        satirlar = []
        for m in model.mpcs:
            if isinstance(m, MirrorSymmetry):
                continue                     # ayna düzlemi: doğal adyabatik
            if isinstance(m, CyclicSymmetry):
                _cevrimsel_satirlari(model, m)     # geometri kapısı
                satirlar.append((m.name, m.pairs))
            else:
                raise UnsupportedFeatureError(
                    f'ısıl: {m.name!r} ({type(m).__name__}) yer değiştirme '
                    'bağının ısıl karşılığı tanımlı değil')
        self.fonksiyon = dict(time_functions or {})
        self.bcs = [b for b in model.bcs if isinstance(b, TemperatureBC)]
        yukler = [model.load(ad) for ad in step.active_loads]
        self.akilar = [y for y in yukler if isinstance(y, HeatFluxLoad)]
        self.filmler = [y for y in yukler if isinstance(y, FilmLoad)]
        adlar = {y.name for y in self.bcs + self.akilar + self.filmler}
        fazla = sorted(set(self.fonksiyon) - adlar)
        if fazla:
            raise ThermalError(f'zaman işlevi verilen ad bu adımda yok: '
                               f'{fazla}')
        for ad, fn in self.fonksiyon.items():
            if not callable(fn):
                raise ThermalError(f'{ad}: zaman işlevi çağrılabilir olmalı')
        N = model.n_nodes
        X, E = model.nodes, model.elements
        self.aki_vek = {y.name: flux_vector(X, E, model.groups[
            y.face_group].ids) for y in self.akilar}
        self.film = {y.name: film_terms(X, E, model.groups[
            y.face_group].ids, y.h) for y in self.filmler}
        self.H = sum((H for H, _ in self.film.values()),
                     sp.csr_matrix((N, N)))
        self.sabit = np.unique(np.concatenate(
            [model.groups[b.node_group].ids for b in self.bcs])) \
            if self.bcs else np.zeros(0, dtype=np.int64)
        self._bilesen_ve_indirgeme(satirlar)

    def _bilesen_ve_indirgeme(self, satirlar):
        E, N = self.model.elements, self.model.n_nodes
        kullanilan = np.zeros(N, dtype=bool)
        kullanilan[E.reshape(-1)] = True
        if not kullanilan.all():
            raise ThermalError(f'{int(np.count_nonzero(~kullanilan))} düğüm '
                               'hiçbir elemana bağlı değil')
        r = [np.repeat(E[:, 0], 9)] + [p[:, 0] for _, p in satirlar]
        c = [E[:, 1:].reshape(-1)] + [p[:, 1] for _, p in satirlar]
        r, c = np.concatenate(r), np.concatenate(c)
        self.n_bil, self.etiket = connected_components(
            sp.coo_matrix((np.ones(r.size), (r, c)), shape=(N, N)),
            directed=False)
        if satirlar:
            p = np.concatenate([q for _, q in satirlar])
            k = p.shape[0]
            C = sp.coo_matrix((np.tile([1.0, -1.0], k),
                               (np.repeat(np.arange(k), 2),
                                p[:, ::-1].reshape(-1))), shape=(k, N))
            koken = [ad for ad, q in satirlar for _ in range(len(q))]
            self.T_ind, _, self.bag, self.mpc = eliminate(
                N, self.sabit, np.zeros(self.sabit.size),
                ConstraintRows(C, np.zeros(k), koken))
        else:
            self.bag = np.setdiff1d(np.arange(N), self.sabit,
                                    assume_unique=True)
            self.T_ind = None
            self.mpc = None

    def yalniz_akili_bilesen(self):
        """Sıcaklık ya da taşınım sınırı OLMAYAN bileşenler."""
        var = np.zeros(self.n_bil, dtype=bool)
        var[self.etiket[self.sabit]] = True
        for y in self.filmler:
            f = self.model.groups[y.face_group].ids
            var[self.etiket[self.model.elements[f[:, 0], 0]]] = True
        return np.flatnonzero(~var)

    def _deger(self, ad, sabit, t, pozitif):
        fn = self.fonksiyon.get(ad)
        v = sabit if fn is None else fn(t)
        if isinstance(v, bool) or not isinstance(v, (numbers.Real, np.number)) \
                or not math.isfinite(float(v)) or (pozitif and
                                                   not float(v) > 0.0):
            raise ThermalError(f'{ad}: t = {t:g} s değeri geçersiz: {v!r}')
        return float(v)

    def kosullar(self, t):
        """(T_sabit (n_s,), sink {ad: T}, akı {ad: q}); çelişki → hata."""
        T = np.full(self.model.n_nodes, np.nan)
        for b in self.bcs:
            v = self._deger(b.name, b.temperature, t, True)
            ids = self.model.groups[b.node_group].ids
            cel = ~np.isnan(T[ids]) & (T[ids] != v)
            if np.any(cel):
                raise ThermalError(
                    f'{b.name}: {int(np.count_nonzero(cel))} düğümde başka '
                    f'bir sıcaklık koşuluyla çelişiyor '
                    f'({float(T[ids][cel][0])} ve {v} K)')
            T[ids] = v
        sink = {y.name: self._deger(y.name, y.sink_temperature, t, True)
                for y in self.filmler}
        aki = {y.name: self._deger(y.name, y.flux, t, False)
               for y in self.akilar}
        return T[self.sabit], sink, aki

    def yuk(self, sink, aki, kayma):
        F = np.zeros(self.model.n_nodes)
        for ad, q in aki.items():
            F += q * self.aki_vek[ad]
        for ad, Ts in sink.items():
            F += (Ts - kayma) * self.film[ad][1]
        return F

    def indirge(self, A, rhs, th_s):
        """A θ = rhs, θ[sabit] = th_s → (A_r, b_r)."""
        if self.T_ind is None:
            Af = A[self.bag]
            return Af[:, self.bag], rhs[self.bag] - Af[:, self.sabit] @ th_s
        g = np.zeros(A.shape[0])
        g[self.sabit] = th_s
        g = self._sabit_bag(g)
        return (self.T_ind.T @ A @ self.T_ind).tocsr(), \
            self.T_ind.T @ (rhs - A @ g)

    def _sabit_bag(self, g):
        """Sabit düğüme bağlı çevrimsel eşin değeri (T_b = T_a)."""
        for m in self.model.mpcs:
            if isinstance(m, CyclicSymmetry):
                a, b = m.pairs[:, 0], m.pairs[:, 1]
                sa, sb = np.isin(a, self.sabit), np.isin(b, self.sabit)
                cel = sa & sb & (g[a] != g[b])
                if np.any(cel):
                    raise ThermalError(f'{m.name}: çevrimsel çiftin iki '
                                       'ucunda farklı sıcaklık koşulu')
                g[b[sa & ~sb]] = g[a[sa & ~sb]]
                g[a[sb & ~sa]] = g[b[sb & ~sa]]
        return g

    def genislet(self, x, th_s):
        th = np.zeros(self.model.n_nodes)
        th[self.sabit] = th_s
        if self.T_ind is None:
            th[self.bag] = x
            return th
        return self.T_ind @ x + self._sabit_bag(th)

    def kayma(self, kosul, T0=None):
        """Sayısal başvuru sıcaklığı (sonucu değiştirmez; yuvarlama için)."""
        Ts, sink, _ = kosul
        v = list(Ts) + list(sink.values())
        if T0 is not None:
            v += [float(np.mean(T0))]
        return float(np.mean(v)) if v else 0.0


def _yontem(n, method, max_dof):
    if method == AUTO_METHOD:
        return select_method(n, max_dof)
    if method not in SOLVER_METHODS:
        raise SolverError(f'bilinmeyen yöntem {method!r}')
    tavan = SOLVER_MAX_DOF[method] if max_dof is None else int(max_dof)
    if n > tavan:
        raise SolverLimitError(f'ısıl model {n} DOF — {method} için ölçülmüş '
                               f'tavan {tavan} DOF; ağ sınırı')
    return method, None


def _iletkenlik(model):
    eksik = [k for k in sorted(set(model.sections.values()))
             if model.materials[k].conductivity is None]
    if eksik:
        raise ThermalError(f'iletkenlik (conductivity) yok: {eksik}')
    return _Ozellik(model, {k: m.conductivity for k, m in
                            model.materials.items()}, 'iletkenlik')


def _isi_dokumu(prob, A_ic, F, th, sink, aki, kayma):
    """Kararlı ısı dökümü [W]: tutulan düğümlerden, akılardan, filmlerden
    giren ısı (pozitif: katıya)."""
    ic = A_ic @ th - F
    q_sabit = float(ic[prob.sabit].sum())
    q_aki = {ad: float(q * prob.aki_vek[ad].sum()) for ad, q in aki.items()}
    q_film = {ad: float((Ts - kayma) * prob.film[ad][1].sum()
                        - (prob.film[ad][0] @ th).sum())
              for ad, Ts in sink.items()}
    return q_sabit, q_aki, q_film


# ---------------------------------------------------------------------------
# Kararlı
# ---------------------------------------------------------------------------
def solve_steady_thermal(model: Model3D, step_name=None, method=AUTO_METHOD,
                         max_dof=None) -> ThermalResult3D:
    """``thermal`` adımının kararlı çözümü (k(T) Picard)."""
    prob = _Problem(model, step_name)
    acik = prob.yalniz_akili_bilesen()
    if acik.size:
        raise ThermalError(
            f'kararlı ısıl çözüm tanımsız: {acik.size} bağlı bileşende ne '
            'sıcaklık ne taşınım sınırı var (yalnız akı/adyabatik)')
    N = model.n_nodes
    method_istenen = method
    method, secim = _yontem(N, method, max_dof)
    kos = _iletkenlik(model)
    t0 = time.perf_counter()
    geo = _Geometri(model.nodes, model.elements)
    Ts, sink, aki = prob.kosullar(0.0)
    kayma = prob.kayma((Ts, sink, aki))
    F = prob.yuk(sink, aki, kayma)
    th_s = Ts - kayma
    th = prob.genislet(np.zeros(prob.bag.size), th_s)
    k = kos.degerlendir(geo.gauss_T(th + kayma))
    A = (geo.matris(k) + prob.H).tocsr()
    Ar, br = prob.indirge(A, F, th_s)
    gecmis = []
    for it in range(1, PICARD_MAX_ITER + 1):
        if prob.bag.size:
            x, bilgi = solve_linear_system(Ar, br, method=method)
        else:
            x, bilgi = np.zeros(0), {'method': method, 'residual_rel': 0.0}
        th = prob.genislet(x, th_s)
        if kos.sabit:
            kal = bilgi['residual_rel']
            break
        k = kos.degerlendir(geo.gauss_T(th + kayma))
        A = (geo.matris(k) + prob.H).tocsr()
        Ar, br = prob.indirge(A, F, th_s)
        nb = float(np.linalg.norm(br))
        kal = float(np.linalg.norm(Ar @ x - br)) / (nb if nb > 0 else 1.0)
        gecmis.append(kal)
        if kal <= NONLINEAR_RTOL:
            break
    else:
        raise SolverNotConvergedError(
            f'ısıl Picard {PICARD_MAX_ITER} yinelemede {NONLINEAR_RTOL:g} '
            f'kalıntıya inmedi (son {kal:.3e})')
    T = th + kayma
    if not np.all(np.isfinite(T)) or T.min() <= 0.0:
        raise ThermalError(f'çözülen sıcaklık fiziksel değil (en küçük '
                           f'{float(np.min(T)):.6g} K)')
    kos.aralik_denetimi(T, model.elements)
    q_sabit, q_aki, q_film = _isi_dokumu(prob, A, F, th, sink, aki, kayma)
    tum = [q_sabit, *q_aki.values(), *q_film.values()]
    # ölçek: yüzeyden geçen ısının büyüklüğü (iki yönlü akışta net 0 olabilir)
    olcek = max(sum(abs(v) for v in tum), 0.5 * float(np.abs(
        (A @ th - F)[prob.sabit]).sum()))
    kapanis = abs(sum(tum)) / olcek if olcek > 0.0 else 0.0
    if not kapanis <= ENERGY_TOL:
        raise ThermalError(f'enerji dengesi kapanmadı: bağıl {kapanis:.3e} > '
                           f'{ENERGY_TOL:g}')
    info = {
        'step': prob.step.name, 'n_dof': N, 'n_free': int(prob.bag.size),
        'method': bilgi['method'], 'method_requested': method_istenen,
        'method_selection': secim, 'residual_rel': float(kal),
        'nonlinear_iterations': it, 'nonlinear_residuals': gecmis,
        'temperature_dependent': not kos.sabit, 'mpc': prob.mpc,
        'energy': {'fixed_nodes_W': q_sabit, 'flux_W': q_aki,
                   'film_W': q_film, 'closure_rel': kapanis},
        'mesh_signature': model.mesh_signature_computed,
        'time_total_s': time.perf_counter() - t0,
    }
    return ThermalResult3D(temperature=T, heat_flux_gauss=geo.aki(th, k),
                           info=info)


# ---------------------------------------------------------------------------
# Geçici
# ---------------------------------------------------------------------------
def solve_transient_thermal(
        model: Model3D, step_name=None, *, t_end: float, n_steps: int,
        initial_temperature, heat_capacity: Mapping[str, HeatCapacity],
        theta: float = 1.0,
        time_functions: Optional[Mapping[str, Callable]] = None,
        store: str = 'all', method=AUTO_METHOD,
        max_dof=None) -> TransientThermalResult3D:
    """``thermal`` adımının geçici çözümü (eşit adımlı θ-yöntemi).

    Args:
        t_end, n_steps: süre [s] ve adım sayısı (Δt = t_end/n_steps).
        initial_temperature: sayı ya da (N,) [K].
        heat_capacity: {malzeme anahtarı: HeatCapacity} — her kesit malzemesi.
        theta: 1,0 (geri Euler) ya da 0,5 (Crank–Nicolson).
        time_functions: {BC/yük adı: t → değer}. ``TemperatureBC`` için T [K],
            ``HeatFluxLoad`` için q [W/m²], ``FilmLoad`` için T_∞ [K]; verilen
            ad modeldeki sabit değerin YERİNE geçer.
        store: ``'all'`` (bütün adımlar) ya da ``'last'`` (ilk + son).
    """
    prob = _Problem(model, step_name, time_functions)
    N = model.n_nodes
    if isinstance(t_end, bool) or not isinstance(t_end, numbers.Real) or \
            not math.isfinite(t_end) or not t_end > 0.0:
        raise ThermalError(f't_end > 0 sonlu olmalı: {t_end!r}')
    if isinstance(n_steps, bool) or not isinstance(n_steps, numbers.Integral) \
            or n_steps < 1:
        raise ThermalError(f'n_steps ≥ 1 tamsayı olmalı: {n_steps!r}')
    if theta not in THETA_SCHEMES:
        raise ThermalError(f'theta {theta!r}; izinli {THETA_SCHEMES}')
    if store not in ('all', 'last'):
        raise ThermalError("store 'all' ya da 'last' olmalı")
    n_steps = int(n_steps)
    if store == 'all' and (n_steps + 1) * N > HISTORY_MAX_VALUES:
        raise ThermalError(f'sıcaklık geçmişi {(n_steps + 1) * N} değer > '
                           f"tavan {HISTORY_MAX_VALUES}; store='last' kullanın")
    T0 = np.array(initial_temperature, dtype=float)
    T0 = np.full(N, float(T0)) if T0.ndim == 0 else T0
    if T0.shape != (N,) or not np.all(np.isfinite(T0)) or np.any(T0 <= 0.0):
        raise ThermalError('başlangıç sıcaklığı sayı ya da (N,), pozitif [K]')
    method_istenen = method
    method, secim = _yontem(N, method, max_dof)
    kos = _iletkenlik(model)
    rho = element_density(model)
    kesit = sorted(set(model.sections.values()))
    eksik = [k for k in kesit if not isinstance(
        (heat_capacity or {}).get(k), HeatCapacity)]
    if eksik:
        raise ThermalError(f'özgül ısı (HeatCapacity) verilmemiş malzeme: '
                           f'{eksik} — varsayılan değer yok')
    cps = _Ozellik(model, {k: heat_capacity[k].specific_heat
                           if k in heat_capacity else 0.0
                           for k in model.materials}, 'özgül ısı')
    dogrusal = kos.sabit and cps.sabit
    t_bas = time.perf_counter()
    geo = _Geometri(model.nodes, model.elements)
    dt = float(t_end) / n_steps
    times = np.linspace(0.0, float(t_end), n_steps + 1)

    def sigma(T):
        cp = cps.degerlendir(T[model.elements] @ MASS_SHAPE.T)
        return assemble_scalar_mass(model.nodes, model.elements,
                                    rho[:, None] * cp, pattern=geo.pattern)

    def iletim(T):
        return (geo.matris(kos.degerlendir(geo.gauss_T(T))) + prob.H).tocsr()
    kosul = prob.kosullar(0.0)
    kayma = prob.kayma(kosul, T0)
    sicrama = float(np.max(np.abs(T0[prob.sabit] - kosul[0]))) \
        if prob.sabit.size else 0.0
    lo = [T0.min(), *kosul[0], *kosul[1].values()]
    hi = [T0.max(), *kosul[0], *kosul[1].values()]
    th = T0 - kayma
    F0 = prob.yuk(kosul[1], kosul[2], kayma)
    C = sigma(T0)
    A0 = iletim(T0)
    lu = None
    if dogrusal and method == 'superlu' and prob.bag.size:
        Ar, _ = prob.indirge((C / dt + theta * A0).tocsr(), F0, kosul[0]
                             - kayma)
        try:
            lu = spla.splu(Ar.tocsc(), permc_spec=PERMC_SPEC)
        except RuntimeError as exc:
            raise SolverError(f'ısıl çarpanlara ayırma başarısız ({exc})'
                              ) from exc
    hist = [T0.copy()]
    en_cok_it, kapanis_maks, kalinti_maks = 0, 0.0, 0.0
    giren, depolanan = 0.0, 0.0
    asim_ust = asim_alt = 0.0
    # alt adımlar: (bitiş zamanı, Δt, θ, kaydet)
    plan = []
    for n in range(n_steps):
        if theta == 0.5 and n < RANNACHER_STEPS:
            plan += [(float(times[n]) + 0.5 * dt, 0.5 * dt, 1.0, False),
                     (float(times[n + 1]), 0.5 * dt, 1.0, True)]
        else:
            plan.append((float(times[n + 1]), dt, float(theta), True))
    for t1, h_t, th_n, kaydet in plan:
        Ts, sink, aki = prob.kosullar(t1)
        F1 = prob.yuk(sink, aki, kayma)
        th_s = Ts - kayma
        lo += [*Ts, *sink.values()]
        hi += [*Ts, *sink.values()]
        lo, hi = [min(lo)], [max(hi)]
        acik = (1.0 - th_n) * (F0 - A0 @ th)
        th_yeni = th.copy()
        th_yeni[prob.sabit] = th_s
        A1 = A0
        x, kal = np.zeros(prob.bag.size), 0.0
        for it in range(1, PICARD_MAX_ITER + 1):
            Sys = (C / h_t + th_n * A1).tocsr()
            Ar, br = prob.indirge(Sys, C @ th / h_t + th_n * F1 + acik, th_s)
            if it > 1:
                nb = float(np.linalg.norm(br))
                kal = float(np.linalg.norm(Ar @ x - br)) / (nb if nb > 0
                                                            else 1.0)
                if kal <= NONLINEAR_RTOL:
                    break
            if not prob.bag.size:
                pass                                  # bütün düğümler tutulu
            elif lu is not None:
                # yarım geri Euler matrisi = 2 × çarpanlara ayrılan matris
                x = lu.solve(br * (h_t / dt))
                nb = float(np.linalg.norm(br))
                kal = float(np.linalg.norm(Ar @ x - br)) / (nb if nb > 0
                                                            else 1.0)
                if not kal <= DIRECT_RESIDUAL_TOL:
                    raise SolverError(f'ısıl t = {t1:g} s: bağıl kalıntı '
                                      f'{kal:.3e}')
            else:
                x, b_ = solve_linear_system(Ar, br, method=method)
                kal = b_['residual_rel']
            th_yeni = prob.genislet(x, th_s)
            if dogrusal:
                break
            C = sigma(0.5 * (th + th_yeni) + kayma)
            A1 = iletim(th_yeni + kayma)
        else:
            raise SolverNotConvergedError(
                f'ısıl t = {t1:g} s: Picard {PICARD_MAX_ITER} '
                f'yinelemede {NONLINEAR_RTOL:g} kalıntıya inmedi')
        en_cok_it = max(en_cok_it, it)
        kalinti_maks = max(kalinti_maks, kal)
        T1 = th_yeni + kayma
        if not np.all(np.isfinite(T1)) or T1.min() <= 0.0:
            raise ThermalError(f'ısıl t = {t1:g} s: sıcaklık fiziksel değil')
        kos.aralik_denetimi(T1, model.elements)
        cps.aralik_denetimi(T1, model.elements)
        # ayrık enerji: depolanan = Δt (θ Q¹ + (1−θ) Q⁰), Q düğüm toplamı.
        # Kalan fark serbest satırların kalıntısı + K·1 = 0 sapmasıdır.
        dE_vek = C @ (th_yeni - th)
        dis1, dis0 = F1 - prob.H @ th_yeni, F0 - prob.H @ th
        R = dE_vek / h_t + th_n * (A1 @ th_yeni - F1) - acik
        dE = float(dE_vek.sum())
        Q = h_t * (float(th_n * dis1.sum() + (1 - th_n) * dis0.sum())
                   + float(R[prob.sabit].sum()))
        giren += Q
        depolanan += dE
        # ölçek: depolanan ısı, sınırdan GEÇEN ısı (kararlı hâle yaklaşınca
        # net ikisi de 0'a iner, geçen ısı inmez) ve ısı içeriğinin
        # ``ENERGY_TOL`` katı (hiç akış yokken yuvarlama tabanı)
        dis = th_n * dis1 + (1.0 - th_n) * dis0
        olcek = max(float(np.abs(dE_vek).sum()),
                    h_t * float(np.abs(R[prob.sabit]).sum()
                                + np.abs(dis).sum()),
                    ENERGY_TOL * float((C @ np.abs(th_yeni)).sum()))
        if olcek > 0.0:
            kapanis_maks = max(kapanis_maks, abs(Q - dE) / olcek)
        asim_ust = max(asim_ust, float(T1.max()) - hi[0])
        asim_alt = max(asim_alt, lo[0] - float(T1.min()))
        th, F0, A0 = th_yeni, F1, A1
        if store == 'all' and kaydet:
            hist.append(T1)
    if store == 'last':
        hist.append(th + kayma)
        times = times[[0, -1]]
    if not kapanis_maks <= ENERGY_TOL:
        raise ThermalError(f'geçici enerji dengesi kapanmadı: '
                           f'{kapanis_maks:.3e} > {ENERGY_TOL:g}')
    aralik = hi[0] - lo[0]
    if prob.akilar:
        ilke = {'status': 'not_evaluated',
                'reason': 'dayatılmış akı var; veri aralığı üst sınır değil'}
    else:
        ilke = {'status': 'ok' if max(asim_ust, asim_alt) <= 1e-9 * max(
            aralik, 1.0) else 'violated', 'overshoot_K': asim_ust,
            'undershoot_K': asim_alt, 'data_range_K': [lo[0], hi[0]],
            'reason': 'tutarlı sığa + tet10: ayrık maksimum ilkesi garanti '
                      'değil'}
    info = {
        'step': prob.step.name, 'n_dof': N, 'n_free': int(prob.bag.size),
        'method': 'superlu_factor_once' if lu is not None else method,
        'method_requested': method_istenen, 'method_selection': secim,
        'theta': float(theta), 'dt_s': dt, 'n_steps': n_steps,
        'rannacher_steps': min(RANNACHER_STEPS, n_steps) if theta == 0.5
        else 0,
        'temperature_dependent': not dogrusal,
        'nonlinear_iterations_max': en_cok_it, 'residual_rel': kalinti_maks,
        'initial_bc_jump_K': sicrama, 'max_principle': ilke, 'mpc': prob.mpc,
        'energy': {'heat_in_J': giren, 'stored_J': depolanan,
                   'closure_rel_max': kapanis_maks},
        'heat_capacity_sources': {k: heat_capacity[k].source for k in kesit},
        'mesh_signature': model.mesh_signature_computed,
        'time_total_s': time.perf_counter() - t_bas,
    }
    return TransientThermalResult3D(times=times, temperatures=np.array(hist),
                                    info=info)


# ---------------------------------------------------------------------------
# Sonuç yardımcıları
# ---------------------------------------------------------------------------
def nodal_heat_flux(model: Model3D, heat_flux_gauss) -> np.ndarray:
    """Hacim ağırlıklı düğüm ısı akısı (N, 3) (Gauss ortalamasından)."""
    q = np.asarray(heat_flux_gauss, dtype=float).mean(axis=1)
    V = element_volumes(model.nodes[model.elements])
    e = model.elements.reshape(-1)
    top = np.stack([np.bincount(e, weights=np.repeat(q[:, d] * V, 10),
                                minlength=model.n_nodes) for d in range(3)],
                   axis=1)
    return top / np.bincount(e, weights=np.repeat(V, 10),
                             minlength=model.n_nodes)[:, None]


def temperature_ladder(levels, dim=3) -> dict:
    """Üç seviyeli sıcaklık merdiveni: ``gci3d`` sınıfları, formel mertebe 3."""
    return ladder_with_order(levels, P_FORMAL_TEMPERATURE,
                             'temperature_tet10', dim=dim)
