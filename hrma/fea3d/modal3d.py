"""3B modal çözüm (tet10): özfrekans, mod biçimi, etkin kütle, ön gerilme (V35).

    (K + K_σ − ω² M) φ = 0,   φᵀ M φ = 1

K: ``assembly3d`` (4 noktalı Gauss) · M: ``mass3d`` tutarlı kütle · K_σ: ön
gerilmenin geometrik rijitliği (aşağıda). Sınır koşulları modelin
``DisplacementBC``'leri (modalde HOMOJEN: verilen değer ne olursa olsun mod
yer değiştirmesi 0) ve MPC'leridir (ayna, ``Equation``;
``constraints3d.eliminate`` ile u = T ū → K_r = TᵀKT, M_r = TᵀMT).

ÇÖZÜCÜ — KAYDIRMALI TERS LANCZOS + TAMLIK KANITI
------------------------------------------------
``scipy.sparse.linalg.eigsh`` (ARPACK) kaydırmalı ters kipte: A = K − s M
çarpanlara ayrılır, s'e en yakın özdeğerler bulunur. Kaydırma s = −s₀ < 0
(``RIGID_SHIFT_FRACTION`` · E_maks/(ρ_maks D²), D: sınır kutusu köşegeni):
serbest cisimde K tekil olsa da A pozitif tanımlıdır.

Lanczos bir modu KAÇIRABİLİR (katlı özdeğer, kötü başlangıç vektörü). Bu
yüzden sonuç Sylvester eylemsizlik yasasıyla denetlenir: bulunan son mod ile
bir sonraki arasındaki σ_c'de K − σ_c M'nin negatif pivot sayısı, σ_c'nin
altındaki özdeğer sayısına EŞİTTİR. Bulunan mod sayısıyla aynı değilse
``ModalError`` — sonuç dönmez. Pivot sayısı SuperLU'nun simetrik kipinden
(köşegen pivot, satır ve sütun permütasyonu aynı → P A Pᵀ = L D Lᵀ) okunur;
permütasyonlar ayrışırsa sayım geçersizdir → hata. Kaynak: K.-J. Bathe,
*Finite Element Procedures* (1996), Böl. 11 (Sturm dizisi denetimi); B. N.
Parlett, *The Symmetric Eigenvalue Problem* (1998) (sayfalar doğrulanmadı).

RİJİT CİSİM MODLARI
-------------------
Beklenen sayı kısıtlardan ÖNCEDEN hesaplanır: 6 × bileşen − rank(kısıtların
rijit modlara etkisi) (``expected_rigid_modes``). Bulunan "sıfır" özdeğer
(yuvarlama tabanının altındaki ω²; ``RIGID_NOISE_FACTOR``) sayısı buna eşit
olmalıdır.
Ön gerilmeli modelde dönme modları K_σ yüzünden sıfırdan ayrılır (öteleme
ayrılmaz: ∇N·sabit = 0); o yüzden serbest DÖNME + ön gerilme REDDEDİLİR.

ETKİN KÜTLE
-----------
Yön d için birim rijit hareket r_d (3 öteleme, başvuru noktası etrafında 3
dönme): Γ_id = φ_iᵀ M r_d, m_eff = Γ². Oran TOPLAM kütleye (r_dᵀ M r_d)
bölünür — sabit düğümlerin kütlesi paydadadır, o yüzden kaba ağda bütün
modların toplamı 1'in biraz altında kalır. Kaynak: R. W. Clough, J. Penzien,
*Dynamics of Structures* (modal katılım; sayfa doğrulanmadı).

ÖN GERİLME (geometrik rijitlik)
-------------------------------
K_σ,ab = ∫ ∇N_aᵀ σ ∇N_b dV · I₃ (toplam Lagrange, küçük ön yer değiştirme),
rijitlikle aynı 4 Gauss noktasında; σ o noktalardaki gerilmedir
(``PrestressState``: statik ya da termostatik çözümden ya da doğrudan).
Kesin çapa: düzgün σ₀ alanında x yönünde k dalga sayılı mod için
ω²(σ₀) = ω²(0) + σ₀ k²/ρ. Kapsam sınırı (beyan): takip eden basınç
yükünün rijitliği ve dönme yumuşaması YOKTUR. K + K_σ negatif özdeğer
taşıyorsa ön yük burkulma yükünü aşmıştır → ``ModalInstabilityError``
(sanal frekans yayımlanmaz).

FAIL-CLOSED
-----------
* yoğunluk yok → ``MassError``; tavan (``MODAL_MAX_DOF``) aşımı →
  ``SolverLimitError`` (toplama başlamadan);
* ön yük kesiti ya da modelde aralık çifti → ``UnsupportedFeatureError``
  (temasın doğrusallaştırılmış durumu bu kartta yok);
* çevrimsel sektör: bu kısıt yalnız harmonik indeks 0 (bütün sektörler aynı
  fazda) modlarını verir; ``cyclic_harmonic_index=0`` AÇIKÇA beyan edilmezse
  ret (halkanın diğer modları sessizce eksik kalmasın). Ayna simetrisi de
  yalnız simetrik modları verir → ``info['symmetry_note']``.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla
from scipy.sparse.csgraph import connected_components

from hrma.fea3d.constraints3d import constraint_rows, eliminate
from hrma.fea3d.elements_tet10 import (GAUSS4_POINTS, GAUSS4_WEIGHTS,
                                       b_matrices, shape_functions)
from hrma.fea3d.mass3d import (P_FORMAL_FREQUENCY, assemble_scalar,
                               assemble_scalar_mass, element_density,
                               ladder_with_order, mass_properties)
from hrma.fea3d.model import (CyclicSymmetry, MirrorSymmetry, Model3D,
                              Pretension)
from hrma.fea3d.recovery3d import gauss_stresses
from hrma.fea3d.solve3d import (RIGID_MODE_REL_TOL, SolverError,
                                SolverLimitError, SolverNotConvergedError,
                                UnsupportedFeatureError, _kisitlar,
                                assemble_model)

__all__ = [
    'DIRECTIONS', 'MODAL_MAX_DOF', 'MODAL_LIMITS', 'RIGID_SHIFT_FRACTION',
    'RIGID_NOISE_FACTOR', 'MODE_RESIDUAL_TOL', 'RESIDUAL_FLOOR_FACTOR',
    'RAYLEIGH_REL_TOL', 'ORTHOGONALITY_TOL',
    'ModalError', 'ModalInstabilityError', 'PrestressState', 'ModalResult3D',
    'geometric_stiffness', 'prestress_from_result', 'expected_rigid_modes',
    'inertia_count', 'solve_modal', 'frequency_ladder',
]

#: Katılım yönleri: öteleme ve başvuru noktası etrafında dönme.
DIRECTIONS = ('x', 'y', 'z', 'rx', 'ry', 'rz')

#: ÖLÇÜLMÜŞ sınır — betik ``docs/scofield/raw/OH/V35/fea3d-modal/olcum/
#: olc_modal_sinir.py``. Kural ``solve3d.SOLVER_LIMITS`` ile aynı: tavan,
#: bütçeye (60 s işlemci, 8 GB) sığan EN BÜYÜK ÖLÇÜLMÜŞ DOF'tur.
MODAL_LIMITS = {
    '_basis': ('22 Ara 2026, Apple M4 Max, scipy 1.13.1 / numpy 1.26.4, BLAS '
               '2 iş parçacığı, nice 10, paylaşılan makine (load_1min). '
               '10 esnek mod; cpu_s = toplama + 2 çarpanlara ayırma '
               '(kaydırma + Sturm) + Lanczos. Tavan, dolgusu en kötü sınıf '
               'olan dolu küpün (kup) HER ölçümünde bütçeye sığan en büyük '
               'boyudur (27 783 DOF yük 10\'da 50 s, yük 40\'ta 80 s → '
               'sayılmadı); levha (plaka) aynı DOF\'ta daha ucuzdur.'),
    'max_dof': 20577,
    'measurements': (
        {'case': 'plaka', 'n_dof': 13125, 'cpu_s': 4.0, 'wall_s': 1.9,
         'peak_rss_mb': 625, 'load_1min': 10, 'within_budget': True},
        {'case': 'plaka', 'n_dof': 13125, 'cpu_s': 7.2, 'wall_s': 3.8,
         'peak_rss_mb': 659, 'load_1min': 40, 'within_budget': True},
        {'case': 'kup', 'n_dof': 14739, 'cpu_s': 12.8, 'wall_s': 6.2,
         'peak_rss_mb': 1013, 'load_1min': 10, 'within_budget': True},
        {'case': 'kup', 'n_dof': 20577, 'cpu_s': 43.3, 'wall_s': 23.0,
         'peak_rss_mb': 1618, 'load_1min': 34, 'within_budget': True},
        {'case': 'kup', 'n_dof': 27783, 'cpu_s': 50.0, 'wall_s': 25.4,
         'peak_rss_mb': 2509, 'load_1min': 10, 'within_budget': True},
        {'case': 'kup', 'n_dof': 27783, 'cpu_s': 79.7, 'wall_s': 42.4,
         'peak_rss_mb': 2545, 'load_1min': 40, 'within_budget': False},
        {'case': 'plaka', 'n_dof': 29403, 'cpu_s': 29.1, 'wall_s': 14.4,
         'peak_rss_mb': 1938, 'load_1min': 10, 'within_budget': True},
        {'case': 'kup', 'n_dof': 36501, 'cpu_s': 88.6, 'wall_s': 44.8,
         'peak_rss_mb': 3753, 'load_1min': 9, 'within_budget': False},
    ),
}
MODAL_MAX_DOF = int(MODAL_LIMITS['max_dof'])

#: Simetrik kipte sıralama: Aᵀ+A'nın en küçük derecesi (SuperLU kılavuzunun
#: simetrik kip önerisi). ÖLÇÜLDÜ (32 994 DOF ince cidarlı montaj, 22 Ara
#: 2026): COLAMD 8,3 s / 36,1 M sıfırdan farklı → 5,1 s / 24,6 M.
MODAL_PERMC_SPEC = 'MMD_AT_PLUS_A'
#: Kaydırma s₀ = bu oran · E_maks/(ρ_maks D²). İnce cisimde ilk esnek ω²
#: bunun altında kalabilir; sonuç kaydırmadan BAĞIMSIZDIR (Sturm sayımı ve
#: kalıntı kapısı), yalnız yineleme sayısı değişir.
RIGID_SHIFT_FRACTION = 1e-3
#: "Sıfır" özdeğer eşiği: ε · maks(K_ii/M_ii) · bu çarpan (ayrık en yüksek
#: ω²'nin yuvarlama gürültüsü). ÖLÇÜLDÜ (22 Ara 2026; ham rijit ω² / eşik):
#: kiriş 7e-5 / 1,2e-2; FV52 plakası 6e-8 / 3e-5; t/L = 1/500 levha 6e-3 /
#: 0,8 (o levhada ilk esnek ω² 1,8e3). İlk esnek moda göre bağıl eşik
#: KULLANILMAZ: ince levhada doğru çözümü reddediyordu (ölçüldü). Eşiğin
#: altında beklenenden çok mod varsa cisim mekanizmadır (ör. yalnız bir
#: kenar çizgisini paylaşan iki gövde: menteşe) ya da çift hassasiyet bu
#: narinliğe yetmez; ikisi de adlı ret.
RIGID_NOISE_FACTOR = 10.0
#: ‖Kφ − ω²Mφ‖ / ‖Kφ‖ kapısı (esnek modlar). Kalıntının hesaplanabilir
#: tabanı ε‖|K||φ|‖/‖Kφ‖'dir; ince cisimde bu taban eşiği geçer (ÖLÇÜLDÜ:
#: t/L = 1/500 levhada kalıntı 2,0e-5, taban 2,2e-5; kalın cisimde 1e-9…
#: 1e-11). Kapı: kalıntı ≤ eşik + ``RESIDUAL_FLOOR_FACTOR`` · taban.
MODE_RESIDUAL_TOL = 1e-6
RESIDUAL_FLOOR_FACTOR = 10.0
#: |φᵀKφ/(ω² φᵀMφ) − 1| kapısı: yayımlanan ω²'nin kendi hatası (Rayleigh
#: oranı mod hatasında ikinci derecedir). 1e-4 → frekansta ≤ 5e-5, ağ
#: ayrıklaştırma hatasının altında. Ölçülen: kiriş 1e-10, t/L = 1/500 levha
#: 4,5e-6, t/L = 1/2000 1,1e-4 (ret: çift hassasiyet yetmiyor).
RAYLEIGH_REL_TOL = 1e-4
#: maks |ΦᵀMΦ − I| kapısı.
ORTHOGONALITY_TOL = 1e-8
#: Sturm kesmesi iki özdeğer arasına konur; aralarındaki bağıl boşluk en az
#: bu kadar olmalı (küme ortasından kesilmez).
STURM_GAP_REL = 1e-4
#: İstenen modun üstünde aranan ek mod sayısı (kesme boşluğu için); boşluk
#: bulunamazsa ikiye katlanır, en çok ``STURM_MAX_TRIES`` deneme.
EXTRA_MODES = 4
STURM_MAX_TRIES = 4
#: Belirlenimci Lanczos başlangıcı (aynı girdi → aynı sonuç).
LANCZOS_SEED = 20261222


class ModalError(SolverError):
    """Modal sonuç üretilemedi (eksik mod, kalıntı, rijit mod uyuşmazlığı)."""


class ModalInstabilityError(ModalError):
    """K + K_σ negatif özdeğer taşıyor: ön yük burkulma yükünün üstünde."""


@dataclass(frozen=True)
class PrestressState:
    """Ön gerilme: 4 Gauss noktasında σ (E, 4, 6) [Pa], Voigt [xx, yy, zz,
    xy, xz, yz]; ``source`` zorunlu künye (hangi adım / hangi alan)."""
    stress_gauss: np.ndarray
    source: str

    def __post_init__(self):
        s = np.array(self.stress_gauss, dtype=float)
        if s.ndim != 3 or s.shape[1:] != (4, 6) or not np.all(np.isfinite(s)):
            raise ModalError('ön gerilme (E, 4, 6) sonlu dizi olmalı')
        if not isinstance(self.source, str) or not self.source.strip():
            raise ModalError('ön gerilme künyesi (source) zorunlu')
        s.setflags(write=False)
        object.__setattr__(self, 'stress_gauss', s)


@dataclass
class ModalResult3D:
    """Modal sonuç; modlar artan frekansta, rijit modlar önce.

    ``frequencies_hz`` (m,) · ``eigenvalues`` ω² (m,) [rad²/s²] · ``modes``
    (m, N, 3) kütle normlu · ``participation`` Γ (m, 6) · ``effective_mass``
    (m, 6) [kg; dönmede kg·m²] · ``effective_mass_ratio`` (m, 6) ·
    ``total_mass`` (6,) · ``n_rigid`` · ``info``."""
    frequencies_hz: np.ndarray
    eigenvalues: np.ndarray
    modes: np.ndarray
    participation: np.ndarray
    effective_mass: np.ndarray
    effective_mass_ratio: np.ndarray
    total_mass: np.ndarray
    n_rigid: int
    info: dict = field(default_factory=dict)

    @property
    def cumulative_ratio(self):
        """Etkin kütle oranının mod sırasındaki birikimli toplamı (m, 6)."""
        return np.cumsum(self.effective_mass_ratio, axis=0)


# ---------------------------------------------------------------------------
# Geometrik rijitlik
# ---------------------------------------------------------------------------
def geometric_stiffness(nodes, elems, stress_gauss) -> sp.csr_matrix:
    """K_σ (3N × 3N CSR); σ 4 Gauss noktasında (E, 4, 6)."""
    nodes = np.asarray(nodes, dtype=float)
    elems = np.asarray(elems, dtype=np.int64)
    s = np.asarray(stress_gauss, dtype=float)
    if s.shape != (elems.shape[0], 4, 6):
        raise ModalError(f'ön gerilme ({elems.shape[0]}, 4, 6) olmalı; '
                         f'{s.shape} (başka bir ağın gerilmesi mi?)')
    _, dN = shape_functions(GAUSS4_POINTS)
    voigt = np.array([[0, 3, 4], [3, 1, 5], [4, 5, 2]])

    def blok(i, j):
        X = nodes[elems[i:j]]
        out = np.zeros((X.shape[0], 10, 10))
        for g in range(4):
            _, detJ, dNdx = b_matrices(X, dN[g])          # dNdx (E, 3, 10)
            S = s[i:j, g][:, voigt]                       # (E, 3, 3)
            out += (GAUSS4_WEIGHTS[g] * detJ)[:, None, None] * np.einsum(
                'ema,emn,enb->eab', dNdx, S, dNdx)
        return out
    Ks = assemble_scalar(blok, elems, nodes.shape[0])
    return sp.kron(Ks, sp.identity(3, format='csr'), format='csr')


def prestress_from_result(model: Model3D, result, source=None):
    """Statik çözümden (``StaticResult3D``) ``PrestressState``.

    Termostatik çözümde (``thermal_stress3d``) sonuç kendi Gauss gerilmesini
    (``stress_gauss``) taşır; ısıl gerinim çıkarılmış gerilme kullanılır."""
    s = getattr(result, 'stress_gauss', None)
    if s is None:
        u = np.asarray(result.displacement, dtype=float)
        if u.shape != (model.n_nodes, 3):
            raise ModalError('ön gerilme sonucu bu modelin ağına ait değil '
                             f'({u.shape} ≠ ({model.n_nodes}, 3))')
        _, D_list, idx = _malzeme_listesi(model)
        s, _ = gauss_stresses(model.nodes, model.elements, u, D_list, idx)
    imza = result.info.get('mesh_signature')
    if imza != model.mesh_signature_computed:
        raise ModalError('ön gerilme sonucu başka bir ağın imzasını taşıyor '
                         f'({imza} ≠ {model.mesh_signature_computed})')
    ad = source or f"statik adım {result.info.get('step')!r}"
    return PrestressState(s, ad)


def _malzeme_listesi(model):
    from hrma.fea3d.elements_tet10 import elasticity_matrix
    anahtar, idx = model.element_materials()
    D = np.stack([elasticity_matrix(model.materials[k].E,
                                    model.materials[k].nu) for k in anahtar])
    return anahtar, D, idx


# ---------------------------------------------------------------------------
# Rijit modlar
# ---------------------------------------------------------------------------
def _bilesenler(model):
    E, N = model.elements, model.n_nodes
    kullanilan = np.zeros(N, dtype=bool)
    kullanilan[E.reshape(-1)] = True
    if not kullanilan.all():
        raise SolverError(f'{int(np.count_nonzero(~kullanilan))} düğüm hiçbir '
                          'elemana bağlı değil — kütlesi ve rijitliği yok')
    r = np.repeat(E[:, 0], E.shape[1] - 1)
    G = sp.coo_matrix((np.ones(r.size), (r, E[:, 1:].reshape(-1))),
                      shape=(N, N))
    return connected_components(G, directed=False)


def rigid_body_vectors(nodes, point, scale=1.0):
    """(3N, 6): 3 öteleme + ``point`` etrafında 3 dönme (kol ``scale``'e
    bölünür)."""
    X = (np.asarray(nodes, dtype=float) - np.asarray(point, float)) / scale
    N = X.shape[0]
    R = np.zeros((N, 3, 6))
    for d in range(3):
        R[:, d, d] = 1.0
        e = np.zeros(3)
        e[d] = 1.0
        R[:, :, 3 + d] = np.cross(e, X)
    return R.reshape(3 * N, 6)


def expected_rigid_modes(model: Model3D, fixed, rows):
    """Kısıtların bıraktığı rijit cisim modları (çözümden önce).

    Dönüş ``(sayı, dönme_var)``: ``dönme_var`` serbest modlardan en az biri
    dönme bileşeni taşıyorsa True."""
    n_bil, etiket = _bilesenler(model)
    X = model.nodes
    ncol = 6 * n_bil
    satir, sutun, deger = [], [], []
    for k in range(n_bil):
        uye = np.flatnonzero(etiket == k)
        merkez = X[uye].mean(axis=0)
        olcek = float(np.max(np.linalg.norm(X[uye] - merkez, axis=1)))
        R = rigid_body_vectors(X[uye], merkez, olcek)
        dof = (3 * uye[:, None] + np.arange(3)).reshape(-1)
        satir.append(np.repeat(dof, 6))
        sutun.append(np.tile(6 * k + np.arange(6), dof.size))
        deger.append(R.reshape(-1))
    Phi = sp.csr_matrix((np.concatenate(deger), (np.concatenate(satir),
                                                 np.concatenate(sutun))),
                        shape=(model.n_dof, ncol))
    Phi_s = Phi[np.asarray(fixed, dtype=np.int64)].toarray()
    Phi_c = (rows.C @ Phi).toarray() if rows.n_rows else np.zeros((0, ncol))
    parcalar = []
    if Phi_s.size:
        parcalar.append(np.linalg.qr(Phi_s, mode='r'))
    if Phi_c.size:
        norm = np.sqrt(np.asarray(rows.C.multiply(rows.C).sum(axis=1))).ravel()
        parcalar.append(np.linalg.qr(Phi_c / norm[:, None], mode='r'))
    if not parcalar:
        return ncol, True
    _, sv, Vt = np.linalg.svd(np.vstack(parcalar), full_matrices=True)
    rank = int(np.count_nonzero(sv >= RIGID_MODE_REL_TOL * sv[0])) \
        if sv[0] > 0.0 else 0
    bos = Vt[rank:].reshape(-1, n_bil, 6)
    donme = bool(bos.size and np.max(np.abs(bos[:, :, 3:]))
                 > math.sqrt(RIGID_MODE_REL_TOL))
    return ncol - rank, donme


# ---------------------------------------------------------------------------
# Çarpanlara ayırma ve eylemsizlik
# ---------------------------------------------------------------------------
def _simetrik_lu(A):
    try:
        lu = spla.splu(A.tocsc(), permc_spec=MODAL_PERMC_SPEC, diag_pivot_thresh=0.0,
                       options={'SymmetricMode': True})
    except RuntimeError as exc:
        raise ModalError(f'kaydırılmış matris çarpanlara ayrılamadı ({exc})'
                         ) from exc
    return lu


def _negatif_pivot(lu):
    if not np.array_equal(lu.perm_r, lu.perm_c):
        raise ModalError('Sturm sayımı geçersiz: köşegen dışı pivot kullanıldı'
                         ' (satır ve sütun permütasyonu farklı)')
    d = lu.U.diagonal()
    if not np.all(np.isfinite(d)) or np.any(d == 0.0):
        raise ModalError('Sturm sayımı geçersiz: sıfır ya da sonlu olmayan '
                         'pivot')
    return int(np.count_nonzero(d < 0.0))


def inertia_count(K, M, sigma: float) -> int:
    """K φ = λ M φ'nin σ'nın ALTINDAKİ özdeğer sayısı (Sylvester yasası)."""
    return _negatif_pivot(_simetrik_lu(K - float(sigma) * M))


# ---------------------------------------------------------------------------
# Çözüm
# ---------------------------------------------------------------------------
def _kapsam_denetimi(model, cyclic_harmonic_index):
    if not isinstance(model, Model3D):
        raise ModalError('model bir Model3D olmalı')
    if model.gaps:
        raise UnsupportedFeatureError(
            'modal: modelde aralık çifti var; temas durumunun '
            'doğrusallaştırılması bu sürümde yok (sessizce açık sayılmaz)')
    notlar = []
    for m in model.mpcs:
        if isinstance(m, Pretension):
            raise UnsupportedFeatureError(
                f'modal: {m.name!r} ön yük kesiti bu sürümde yok')
        if isinstance(m, CyclicSymmetry):
            if cyclic_harmonic_index is None:
                raise UnsupportedFeatureError(
                    f'modal: {m.name!r} çevrimsel sektörü yalnız harmonik '
                    'indeks 0 modlarını verir; cyclic_harmonic_index=0 '
                    'açıkça beyan edilmeli')
            if cyclic_harmonic_index != 0:
                raise UnsupportedFeatureError(
                    'modal: harmonik indeks '
                    f'{cyclic_harmonic_index!r} (karmaşık faz bağı) yok; '
                    'yalnız 0')
            notlar.append(f'{m.name}: yalnız harmonik indeks 0 modları '
                          f'(N = {m.n_sectors} sektör aynı fazda)')
        if isinstance(m, MirrorSymmetry):
            notlar.append(f'{m.name}: yalnız ayna simetrik modlar')
    return notlar


def _ozdeger(K, M, s, n_ev, lu):
    n = K.shape[0]
    rng = np.random.default_rng(LANCZOS_SEED)
    op = spla.LinearOperator((n, n), matvec=lu.solve, dtype=float)
    try:
        w, V = spla.eigsh(K, k=n_ev, M=M, sigma=s, which='LM', OPinv=op,
                          v0=rng.standard_normal(n), tol=0.0)
    except spla.ArpackNoConvergence as exc:
        raise SolverNotConvergedError(
            f'modal: Lanczos {n_ev} moda yakınsamadı '
            f'({len(exc.eigenvalues)} bulundu)') from exc
    except spla.ArpackError as exc:
        raise ModalError(f'modal: ARPACK hatası ({exc})') from exc
    sira = np.argsort(w)
    return w[sira], V[:, sira]


def _kesme(w, en_az):
    """İstenen modları kapsayan ilk belirgin boşluk: (sayı, σ_c) | None."""
    for j in range(en_az - 1, w.size - 1):
        ust = w[j + 1]
        if ust > 0.0 and (ust - w[j]) > STURM_GAP_REL * ust:
            return j + 1, 0.5 * (w[j] + ust)
    return None


def solve_modal(model: Model3D, n_modes: int, *, prestress=None,
                reference_point=None, cyclic_harmonic_index=None,
                max_dof=None) -> ModalResult3D:
    """İlk ``n_modes`` ESNEK mod + bütün rijit cisim modları.

    Args:
        model: BC ve MPC'ler modelden; adımların yükleri kullanılmaz.
        n_modes: esnek mod sayısı (≥ 1).
        prestress: ``PrestressState`` ya da None.
        reference_point: dönme katılımının başvuru noktası (3,) [m];
            varsayılan kütle merkezi.
        cyclic_harmonic_index: çevrimsel modelde 0 beyanı zorunlu.
        max_dof: yalnız ÖLÇÜM betiği içindir (``MODAL_MAX_DOF`` yerine).
    """
    notlar = _kapsam_denetimi(model, cyclic_harmonic_index)
    if isinstance(n_modes, bool) or not isinstance(
            n_modes, (int, np.integer)) or n_modes < 1:
        raise ModalError(f'n_modes ≥ 1 tamsayı olmalı: {n_modes!r}')
    n_modes = int(n_modes)
    if prestress is not None and not isinstance(prestress, PrestressState):
        raise ModalError('prestress bir PrestressState olmalı '
                         '(prestress_from_result)')
    tavan = MODAL_MAX_DOF if max_dof is None else int(max_dof)
    if model.n_dof > tavan:
        raise SolverLimitError(
            f'modal: model {model.n_dof} DOF — ölçülmüş tavan {tavan} DOF; '
            'ağ sınırı (sahte kaba ağ yok)')
    rho = element_density(model)
    t0 = time.perf_counter()
    sabit, _ = _kisitlar(model, bos_izin=True)
    rows = constraint_rows(model, bos_izin=True)
    n_rijit, donme = expected_rigid_modes(model, sabit, rows)
    if prestress is not None and donme:
        raise UnsupportedFeatureError(
            f'modal: ön gerilme + serbest rijit dönme ({n_rijit} rijit mod) — '
            'geometrik rijitlik dönme modlarını sıfırdan kaydırır, rijit mod '
            'sayımı geçersiz olur; kısıt ekleyin')
    K, _, _ = assemble_model(model)
    if prestress is not None:
        K = (K + geometric_stiffness(model.nodes, model.elements,
                                     prestress.stress_gauss)).tocsr()
    Ms = assemble_scalar_mass(model.nodes, model.elements, rho)
    M = sp.kron(Ms, sp.identity(3, format='csr'), format='csr')
    if rows.n_rows:
        T, _, _, mbilgi = eliminate(model.n_dof, sabit,
                                    np.zeros(sabit.size), rows)
        Kr, Mr = (T.T @ K @ T).tocsr(), (T.T @ M @ T).tocsr()
    else:
        serbest = np.setdiff1d(np.arange(model.n_dof), sabit,
                               assume_unique=True)
        T = sp.identity(model.n_dof, format='csr')[:, serbest]
        Kr, Mr = K[serbest][:, serbest], M[serbest][:, serbest]
        mbilgi = None
    n = Kr.shape[0]
    if n_rijit + n_modes + 1 >= n:
        raise ModalError(f'{n_modes} mod isteniyor ama modelde {n} serbest '
                         'DOF var')
    t_top = time.perf_counter() - t0

    # kaydırma: s = −s₀; A = K + s₀ M
    D2 = float(np.sum((model.nodes.max(axis=0)
                       - model.nodes.min(axis=0)) ** 2))
    # En RİJİT malzeme: yumuşak dolgulu gövdede (tane/çelik 1/5000) E_min ile
    # K + s₀M neredeyse tekildir ve mod kalıntısı 1,2e-4 çıkar (23 Ara 2026,
    # montaj-fea). Sonuç kaydırmadan bağımsızdır (Sturm sayımı).
    E_ref = max(model.materials[k].E for k in set(model.sections.values()))
    s0 = RIGID_SHIFT_FRACTION * E_ref / (float(rho.max()) * D2)
    t1 = time.perf_counter()
    lu = _simetrik_lu(Kr + s0 * Mr)
    n_alt = _negatif_pivot(lu)
    if n_alt:
        if prestress is None:
            raise ModalError(f'K + s₀M {n_alt} negatif pivot taşıyor; ön '
                             'gerilmesiz K yarı pozitif olmalıydı')
        raise ModalInstabilityError(
            f'ön gerilme ({prestress.source}) altında {n_alt} kararsız mod '
            '(ω² < 0): ön yük burkulma yükünün üstünde — frekans tanımsız')
    en_az = n_rijit + n_modes
    ek = EXTRA_MODES
    kesme = None
    for _ in range(STURM_MAX_TRIES):
        n_ev = min(en_az + ek, n - 1)
        w, V = _ozdeger(Kr, Mr, -s0, n_ev, lu)
        kesme = _kesme(w, en_az)
        if kesme is not None or n_ev == n - 1:
            break
        ek *= 2
    if kesme is None:
        raise ModalError(f'{n_ev} mod içinde Sturm kesmesi için boşluk yok — '
                         'tamlık kanıtlanamadı')
    n_alti, sigma_c = kesme
    sayim = inertia_count(Kr, Mr, sigma_c)
    if sayim != n_alti:
        raise ModalError(
            f'eksik mod: σ_c = {sigma_c:.6e} altında Sturm sayımı {sayim}, '
            f'Lanczos {n_alti} mod buldu')
    w, V = w[:en_az], V[:, :en_az]

    # rijit mod uyuşması: yuvarlama tabanının altında tam beklenen sayıda mod
    taban = RIGID_NOISE_FACTOR * np.finfo(float).eps * float(
        np.max(Kr.diagonal() / Mr.diagonal()))
    sifir = int(np.count_nonzero(np.abs(w) <= taban))
    if prestress is not None and (float(w[0]) < -taban or sifir != n_rijit):
        raise ModalInstabilityError(
            f'ön gerilme ({prestress.source}) altında en küçük ω² = '
            f'{float(w[0]):.3e} — ön yük burkulma sınırında ya da üstünde, '
            'frekans tanımsız')
    if sifir != n_rijit:
        raise ModalError(
            f'rijit mod uyuşmazlığı: kısıtlardan {n_rijit} bekleniyor; ilk '
            f'özdeğerler {np.array2string(w[:n_rijit + 2], precision=3)}, '
            f'yuvarlama tabanı {taban:.3e} (mekanizma/menteşe bağlantı ya da '
            'çift hassasiyete göre fazla narin cisim)')

    # normalleştirme, işaret, kalıntı
    norm = np.sqrt(np.einsum('ij,ij->j', V, Mr @ V))
    V = V / norm
    en_buyuk = np.argmax(np.abs(V), axis=0)
    V = V * np.where(V[en_buyuk, np.arange(V.shape[1])] < 0.0, -1.0, 1.0)
    G = V.T @ (Mr @ V)
    dik = float(np.max(np.abs(G - np.eye(G.shape[0]))))
    if not dik <= ORTHOGONALITY_TOL:
        raise ModalError(f'kütle dikliği {dik:.3e} > {ORTHOGONALITY_TOL:g}')
    Ve, we = V[:, n_rijit:], w[n_rijit:]
    KV = Kr @ Ve
    nKV = np.linalg.norm(KV, axis=0)
    kalinti = np.linalg.norm(KV - (Mr @ Ve) * we[None, :], axis=0) / nKV
    taban_r = np.finfo(float).eps * np.linalg.norm(
        abs(Kr) @ np.abs(Ve), axis=0) / nKV
    if not np.all(kalinti <= MODE_RESIDUAL_TOL
                  + RESIDUAL_FLOOR_FACTOR * taban_r):
        raise ModalError(f'mod kalıntısı {float(kalinti.max()):.3e} > '
                         f'{MODE_RESIDUAL_TOL:g} (yuvarlama tabanı '
                         f'{float(taban_r.max()):.3e})')
    rayleigh = np.abs(np.einsum('ij,ij->j', Ve, KV) / we - 1.0)
    if not np.all(rayleigh <= RAYLEIGH_REL_TOL):
        raise ModalError(f'Rayleigh oranı ω²\'den {float(rayleigh.max()):.3e} '
                         f'bağıl sapıyor (> {RAYLEIGH_REL_TOL:g}): çift '
                         'hassasiyet bu narinliğe yetmiyor')
    t_coz = time.perf_counter() - t1

    # etkin kütle
    ozellik = mass_properties(model.nodes, Ms)
    p0 = ozellik['centroid'] if reference_point is None else \
        np.asarray(reference_point, dtype=float).reshape(3)
    R = rigid_body_vectors(model.nodes, p0)
    MR = M @ R
    toplam = np.einsum('ij,ij->j', R, MR)
    Phi = T @ V
    Gam = Phi.T @ MR
    m_eff = Gam ** 2
    w_yayin = w.copy()
    w_yayin[:n_rijit] = 0.0
    f = np.sqrt(w_yayin) / (2.0 * math.pi)
    info = {
        'method': 'shift_invert_lanczos', 'n_dof': model.n_dof,
        'n_free': int(n), 'n_modes_elastic': n_modes, 'n_rigid': n_rijit,
        'rigid_eigenvalues_raw': [float(v) for v in w[:n_rijit]],
        'shift': -s0, 'permc_spec': MODAL_PERMC_SPEC,
        'sturm': {'sigma': sigma_c, 'count': sayim, 'found': n_alti,
                  'complete': True},
        'residual_rel': float(kalinti.max()),
        'residual_floor': float(taban_r.max()),
        'rayleigh_rel_max': float(rayleigh.max()), 'orthogonality_max': dik,
        'prestress': None if prestress is None else prestress.source,
        'symmetry_note': notlar, 'mpc': mbilgi,
        'mass': ozellik['mass'], 'centroid': ozellik['centroid'].tolist(),
        'inertia': ozellik['inertia'].tolist(),
        'reference_point': [float(v) for v in p0],
        'mesh_signature': model.mesh_signature_computed,
        'time_assembly_s': t_top, 'time_solve_s': t_coz,
        'lu_nnz': int(lu.nnz),
    }
    return ModalResult3D(
        frequencies_hz=f, eigenvalues=w_yayin,
        modes=Phi.T.reshape(Phi.shape[1], model.n_nodes, 3),
        participation=Gam, effective_mass=m_eff,
        effective_mass_ratio=m_eff / toplam[None, :], total_mass=toplam,
        n_rigid=n_rijit, info=info)


def frequency_ladder(levels, dim=3) -> dict:
    """Üç seviyeli frekans merdiveni: ``gci3d`` sınıfları, formel mertebe 4."""
    return ladder_with_order(levels, P_FORMAL_FREQUENCY, 'frequency_tet10',
                             dim=dim)
