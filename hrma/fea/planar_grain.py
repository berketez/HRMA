"""
Katı yakıt tanesi kesiti için 2B DÜZLEM ŞEKİL DEĞİŞTİRME (plane strain)
lineer elastik FEM çözücüsü (V2.7 Aşama C).

Neden düzlemsel kip: kamara/lüle cidarı eksenel simetriktir ve
structural_axisym o işi görür; ama star/finocyl/slotted tane kesitleri
eksenel simetrik DEĞİLDİR (docs/mimari/yol-haritasi.md §5). Bu çözücü,
mesh_planar'ın ürettiği kesit mesh'i üstünde port basıncı altındaki tane
gerilme/gerinim alanını çözer.

Varsayımlar (hepsi sonuç meta'sında beyan edilir):
  * DÜZLEM ŞEKİL DEĞİŞTİRME: tane uzun, uçlar tutulu kabul edilir
    (ε_z = 0). Kısa tanede uç etkileri modellenmez.
  * LİNEER ELASTİK malzeme: katı yakıtın gerçek davranışı VİSKOELASTİKTİR
    (NASA SP-8073); bu kip zaman/oran bağımlılığı olmayan bir ÖN
    BOYUTLANDIRMA aracıdır, kabul analizi değildir.
  * Birim kalınlık (1 m) — düzlemsel kesit başına sonuç.
  * ISIL YÜK (V306/TANE NR-16): üniform serbest ısıl gerinim α·ΔT
    (``thermal_strain``) ilk gerinim olarak taşınır. Gövdeye yapıştırılmış
    tanede kürleme sıcaklığından depolama/işletme sıcaklığına soğuma,
    dış yüzeyi gövdeyle tutulu tanede port yüzeyinde ÇEKME gerinimi
    üretir; motorun analitik _calculate_grain_structural bloğu aynı yükü
    aynı kaynaktan (SOLID_GRAIN_MECHANICS + tane yerleşimi) taşır.
    Varsayılan 0 → yalnız basınç yükü (bugünkü sonuç bit-aynı).

Isıl yük formülasyonu (düzlem şekil değiştirme, ε_z = 0)
--------------------------------------------------------
Serbest ısıl gerinim ε_T = α·ΔT her yönde eşittir. ε_z = 0 kısıtı altında
düzlem içi etkin ilk gerinim ε₀ = (1+ν)·α·ΔT·[1, 1, 0] olur ve

    σ = D (ε − ε₀),   σ_z = ν(σ_x + σ_y) − E·α·ΔT,
    F_T = Σ_e ∫ B̄ᵀ D ε₀ dA   (eşdeğer ısıl düğüm kuvvetleri).

D ε₀ = E·α·ΔT/(1−2ν)·[1, 1, 0] analitik bloktaki T0 terimidir
(Timoshenko & Goodier, kalın cidarlı silindirde üniform sıcaklık;
ilk gerinim yükünün eleman formülasyonu Cook ve ark.'ndaki standart
biçimdir — bölüm numarası burada iddia edilmez). Port lif gerinimi yer
değiştirmeden ölçüldüğü için TOPLAM gerinimdir (u_θ/r) — analitik
bloğun ``bore_strain = u(a)/a`` tanımıyla aynı büyüklük.

Formülasyon
-----------
ε = [ε_x, ε_y, γ_xy]; izotropik düzlem şekil değiştirme matrisi

    D = E/((1+ν)(1-2ν)) · [[1-ν, ν,   0        ],
                            [ν,   1-ν, 0        ],
                            [0,   0,   (1-2ν)/2 ]]

4 düğümlü bilineer quad, 2×2 Gauss. Katı yakıt neredeyse SIKIŞTIRILAMAZ
(HTPB ν ≈ 0.4995): tam integrasyonlu Q4 bu rejimde hacimsel KİLİTLENİR
(volumetric locking). Bu yüzden B-bar (ortalama dilatasyon) yöntemi
kullanılır: B matrisinin dilatasyon kısmı her Gauss noktasında eleman
MERKEZİ değeriyle değiştirilir (B̄ = B_dev + B̄_dil). Sabit gerinim
alanında B̄ = B olduğundan patch testi bozulmaz; ν → 0.5 limitinde
kilitlenme kalkar (doğrulama: Lamé çember gerilmesi ν'den bağımsızdır,
tests/test_fea_planar_grain.py bunu ν = 0.4995'te de kilitler).

σ_z = ν(σ_x + σ_y) (düzlem şekil değiştirme); von Mises dört bileşenle
hesaplanır. Gerilme geri kazanımı structural_axisym ile aynı kurgudur:
birincil yol Zienkiewicz-Zhu SPR (eleman merkezi Barlow noktası örneklemesi,
iç köşe yamalarında lineer EKK, sınır düğümleri en yakın iç yamadan),
yedek yol Gauss→köşe ekstrapolasyonu + düğüm ortalaması.

Port yüzeyi GERİNİMİ: katı tane kabul ölçütü gerilme değil GERİNİMDİR
(NASA SP-8073) — port yüzeyi lif gerinimi, yüzey kenarlarının şekil
değiştirmiş/orijinal boy oranından DOĞRUDAN yer değiştirme alanından
hesaplanır (gerilme geri kazanım hatasından bağımsız) ve yakıtın kopma
uzaması (SOLID_GRAIN_MECHANICS 'strain_capability') ile oranlanır.

Sınır koşulları:
  * Port yüzeyi: sabit oda basıncı P_c (tutarlı kenar kuvvetleri).
  * Dış yüzey ('outer_bc'):
      - "bonded_rigid" (varsayılan): u = 0 — RİJİT kasaya yapışık tane
        (case-bonded). Kasanın kendi esnemesi MODELLENMEZ; esneyen kasa
        port gerinimini BÜYÜTÜR, yani bu seçim port gerinimi için
        alt-taraflı olabilir — beyan edilir (motorun analitik bloğu kasa
        esnemesini içerir, ikisi birlikte okunmalıdır).
      - "free": serbest dış yüzey — Lamé doğrulaması için (kartuş tane
        değil; doğrulama kipi olduğu beyan edilir).
  * Dilim kenarları: ayna simetrisi → kayar mesnet (düzleme dik bileşen
    sıfır). Eğik düzlemde kısıt, düğüm serbestliklerinin yerel (radyal,
    teğet) eksenlere DÖNDÜRÜLMESİYLE uygulanır (K̂ = RᵀKR standart
    dönüşümü; Cook ve ark., Böl. 13 — eğik mesnet).

Geçerlilik kapıları: ters/dejenere eleman mesh üreticisinde reddedilir;
tekil sistem (serbest rijit cisim modu bırakan BC bileşimi) çözümden ÖNCE
açık hatayla reddedilir; çözüm sonlu değilse RuntimeError.

Kaynaklar
---------
* Cook, Malkus, Plesha & Witt, "Concepts and Applications of Finite
  Element Analysis", 4. baskı — düzlem elastisite Q4 formülasyonu (Böl. 3,
  6), eğik mesnet dönüşümü (Böl. 13).
* Zienkiewicz & Taylor, "The Finite Element Method", 5. baskı, Cilt 1 —
  izoparametrik eleman ve sayısal integrasyon.
* T.J.R. Hughes, "Generalization of selective integration procedures to
  anisotropic and nonlinear media", Int. J. Numer. Methods Eng. 15 (1980)
  1413-1418; Hughes, "The Finite Element Method" (1987), Böl. 4 — B-bar /
  seçmeli azaltılmış integrasyon (sıkıştırılamaz limitte kilitlenme).
* Timoshenko & Goodier, "Theory of Elasticity", 3. baskı, Böl. 4 — iç
  basınçlı kalın cidarlı silindir (Lamé; doğrulama tabanı).
* NASA SP-8073 "Solid Propellant Grain Structural Integrity Analysis" —
  kabul ölçütünün gerinim olduğu ve viskoelastisite gerçeği.
* Zienkiewicz & Zhu, IJNME 33 (1992) 1331-1364 — SPR geri kazanımı.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional, Union

import numpy as np
import scipy.sparse as sp
from scipy.sparse.linalg import spsolve

from hrma.fea.mesh_axisym import DEFAULT_ELEMS_THROUGH_WALL
from hrma.fea.mesh_planar import PlanarSectionMesh, build_grain_section_mesh
# Merkezî sayısal politika + eleman altyapısı structural_axisym'den paylaşılır
# (parametre tutarlılığı kuralı: inceltme çarpanı/toleransı ve Gauss/şekil
# fonksiyonu tanımları TEK yerde durur, burada tekrarlanmaz).
from hrma.fea.structural_axisym import (
    DEFAULT_MAX_REFINE_ROUNDS,
    DEFAULT_REFINE_TOL,
    Material,
    REFINE_FACTOR,
    _GAUSS_COORD,
    _QUAD_SIGNS,
    _element_dof_map,
    _shape_functions,
)

#: Yakınsama sürücüsünün başlangıç çevresel bölümü (dilim başına).
DEFAULT_N_THETA0 = 24

OUTER_BC_MODES = ("bonded_rigid", "free")

#: KÜÇÜK GERİNİM / GEOMETRİK LİNEERLİK SINIRI (P8B2-07, ÖH D15/a3).
#: Bu çözücü küçük gerinim + küçük yer değiştirme varsayar: denge DEFORME
#: OLMAMIŞ geometride kurulur, basınç yükü deforme yüzeyi TAKİP ETMEZ
#: (follower değil) ve bünye bağıntısı lineerleştirilmiş gerinim ölçüsüyle
#: yazılır. Ölçüldü (bates, apcp E = 6 MPa, ν = 0,4995, D 100/40 mm):
#: Pc 800 bar'da port lif gerinimi %10,43 çıkıyor, 0 uyarı basılıyor ve
#: pay 3,36 hüküm gibi yayımlanıyordu; ``not_modelled`` listesinin altı
#: kaleminin hiçbiri küçük gerinimden söz etmiyordu. Sınırın SAYISAL yeri
#: artık burada, TEK yerde durur ve her sonuçta beyan edilir.
#:
#: Eşiklerin gerekçesi: mühendislik gerinimi ile logaritmik (gerçek)
#: gerinim farkı ε²/2 mertebesindedir — %2'de bağıl fark %1'in altında,
#: %5'te ~%2,5, %10'da ~%5. UYARI eşiği %2 (sonuç ön boyutlandırma için
#: hâlâ okunabilir, ama sapma beyan edilir); HÜKÜM eşiği %5 — bunun
#: üstünde kabul payı YAYIMLANMAZ, çünkü lineer çözümün kendi varsayımı
#: kırılmıştır (fail-closed).
SMALL_STRAIN_WARN = 0.02
SMALL_STRAIN_LIMIT = 0.05


@dataclass
class PlanarGrainResult:
    """Tek mesh üstünde düzlem şekil değiştirme çözümü.

    displacement : (N, 2) [u_x, u_y], m.
    stress_nodal : (N, 4) [σ_x, σ_y, σ_z, τ_xy], Pa — SPR (yedek yol
        beyan edilir, meta['stress_nodal_kaynagi']).
    stress_gauss : (M, 4gp, 4) Pa.
    von_mises_nodal / von_mises_gauss : Pa; max_von_mises Gauss noktaları
        üzerinden, max_von_mises_nodal SPR düğüm alanı üzerinden maksimum.
        Tepe gerilme PORT SINIRINDADIR: Gauss noktası sınıra ancak O(h)
        yaklaşır, SPR sınır değeri O(h²) doğruluktadır (ölçüldü, bates:
        24 576 elemanda Gauss maks %2,4 değişmeye devam ederken düğüm maks
        %0,62'ye düşer) — yakınsama sürücüsünün hedefi bu yüzden düğüm
        maksimumudur ve beyan edilir.
    max_principal_nodal : (N,) Pa — maks asal gerilme (düzlem içi asal
        ile σ_z'nin büyüğü).
    bore_node_ids : (n_theta+1,) int — port yüzeyi istasyon düğümleri
        (artan θ; tam halkada son = ilk).
    bore_strain_edges : (n_theta,) — port yüzeyi kenar lif gerinimi
        (yer değiştirmeden doğrudan; birim, çekme +).
    bore_strain_nodal : (n_theta+1,) — komşu kenarların düğüm ortalaması.
    max_bore_strain : float — |gerinim| maksimumu (işareti korunur).
    strain_margin : float|None — strain_capability / |maks gerinim|
        (kabiliyet verilmemişse None; sahte değer üretilmez).
    meta : dict — varsayım ve NOT_MODELLED beyanları.
    """
    displacement: np.ndarray
    stress_nodal: np.ndarray
    stress_gauss: np.ndarray
    von_mises_nodal: np.ndarray
    von_mises_gauss: np.ndarray
    max_von_mises: float
    max_von_mises_nodal: float
    max_principal_nodal: np.ndarray
    bore_node_ids: np.ndarray
    bore_strain_edges: np.ndarray
    bore_strain_nodal: np.ndarray
    max_bore_strain: float
    strain_margin: Optional[float]
    meta: dict = field(default_factory=dict)


@dataclass
class GrainRefinementResult:
    """Ardışık inceltme sürücüsünün sonucu (structural_axisym deseni).

    converged / final_rel_change : inceltme DÖNGÜSÜNÜN hedefi olan maks
        düğüm von Mises'inin durumu (görsel kontur çözünürlüğü; geriye
        uyum için anlamı DEĞİŞMEZ).
    acceptance : KABUL ÖLÇÜTÜNÜN (port lif gerinimi, NASA SP-8073) ayrı
        yakınsama beyanı: {quantity: 'max_bore_strain', rel_change:
        float|None, converged: bool, tol: float}. ν → 0.5 düzlem şekil
        değiştirmede tepe vM yavaş yakınsarken port gerinimi çok önce
        oturur (ölçüldü — bates varsayılanında vM %2,02 değişmeye devam
        ederken gerinim %0,0008'de); kabul kararı bu bloktan okunur.
        history girdilerindeki ``rel_change_bore`` tur tur aynı büyüklüğün
        bağıl değişimidir. Aynı blok meta['acceptance'] olarak da taşınır.
    """
    result: PlanarGrainResult
    mesh: PlanarSectionMesh
    converged: bool
    history: list
    final_rel_change: Optional[float]
    tol: float
    meta: dict = field(default_factory=dict)
    acceptance: dict = field(default_factory=dict)


def elasticity_matrix_plane_strain(E: float, nu: float) -> np.ndarray:
    """İzotropik düzlem şekil değiştirme D matrisi (3×3), ε=[ε_x, ε_y, γ_xy]."""
    c = E / ((1.0 + nu) * (1.0 - 2.0 * nu))
    return c * np.array([
        [1.0 - nu, nu,       0.0],
        [nu,       1.0 - nu, 0.0],
        [0.0,      0.0,      (1.0 - 2.0 * nu) / 2.0],
    ])


def von_mises_plane_strain(stress: np.ndarray) -> np.ndarray:
    """von Mises; son eksen [σ_x, σ_y, σ_z, τ_xy]."""
    s = np.asarray(stress, dtype=float)
    sx, sy, sz, txy = s[..., 0], s[..., 1], s[..., 2], s[..., 3]
    return np.sqrt(0.5 * ((sx - sy) ** 2 + (sy - sz) ** 2 + (sz - sx) ** 2)
                   + 3.0 * txy ** 2)


def max_principal_plane_strain(stress: np.ndarray) -> np.ndarray:
    """Maks asal gerilme: düzlem içi σ₁ ile σ_z'nin büyüğü."""
    s = np.asarray(stress, dtype=float)
    sx, sy, sz, txy = s[..., 0], s[..., 1], s[..., 2], s[..., 3]
    s1_ip = 0.5 * (sx + sy) + np.sqrt((0.5 * (sx - sy)) ** 2 + txy ** 2)
    return np.maximum(s1_ip, sz)


def _point_B_planar(X: np.ndarray, xi: float, eta: float):
    """(ξ, η) noktasında düzlemsel B (M, 3, 8) + det J (tüm elemanlar)."""
    _N, dN = _shape_functions(xi, eta)
    J = np.einsum('ak,eai->eki', dN, X)
    detJ = J[:, 0, 0] * J[:, 1, 1] - J[:, 0, 1] * J[:, 1, 0]
    if np.any(detJ <= 0.0):
        raise ValueError(
            "det J <= 0 at an integration point: the mesh contains an "
            "inverted/degenerate element.")
    invJ = np.empty_like(J)
    invJ[:, 0, 0] = J[:, 1, 1]
    invJ[:, 0, 1] = -J[:, 0, 1]
    invJ[:, 1, 0] = -J[:, 1, 0]
    invJ[:, 1, 1] = J[:, 0, 0]
    invJ /= detJ[:, None, None]
    dNdx = np.einsum('eik,ak->eia', invJ, dN)      # (M, 2, 4)

    M = X.shape[0]
    B = np.zeros((M, 3, 8))
    B[:, 0, 0::2] = dNdx[:, 0, :]                  # ε_x ← ∂u_x/∂x
    B[:, 1, 1::2] = dNdx[:, 1, :]                  # ε_y ← ∂u_y/∂y
    B[:, 2, 0::2] = dNdx[:, 1, :]                  # γ  ← ∂u_x/∂y
    B[:, 2, 1::2] = dNdx[:, 0, :]                  # γ  ← ∂u_y/∂x
    return B, detJ


def _bbar(B: np.ndarray, b_dil_cent: np.ndarray) -> np.ndarray:
    """B-bar: dilatasyon satır katkısı eleman merkezi değeriyle değiştirilir.

    b_dil = B satır1 + satır2 (u_e → ε_x + ε_y). Düzlem şekil değiştirmede
    dilatasyon payı iki normal satıra 1/2'şer dağılır (Hughes 1980 ortalama
    dilatasyon, 2B hâli). Sabit gerinimde b_dil = b_dil_cent → B̄ = B.
    """
    b_dil = B[:, 0, :] + B[:, 1, :]                # (M, 8)
    Bbar = B.copy()
    duzeltme = 0.5 * (b_dil_cent - b_dil)          # (M, 8)
    Bbar[:, 0, :] += duzeltme
    Bbar[:, 1, :] += duzeltme
    return Bbar


def _assemble_stiffness_planar(mesh: PlanarSectionMesh, D: np.ndarray):
    """Global rijitlik (birim kalınlık) + geri kazanım önbellekleri.

    Dönüş: (K csr, cache) — cache: Bbar_gauss (M, 4gp, 3, 8),
    B_cent (M, 3, 8), cent_xy (M, 2), edof (M, 8).
    """
    X = mesh.nodes[mesh.elems]                     # (M, 4, 2)
    M = mesh.n_elems
    Ke = np.zeros((M, 8, 8))
    Bbar_gauss = np.zeros((M, 4, 3, 8))
    detJ_gauss = np.zeros((M, 4))

    B_cent, _detJ_c = _point_B_planar(X, 0.0, 0.0)
    b_dil_cent = B_cent[:, 0, :] + B_cent[:, 1, :]
    N_c, _dN_c = _shape_functions(0.0, 0.0)
    cent_xy = np.einsum('a,eai->ei', N_c, X)

    for g, (sx, sy) in enumerate(_QUAD_SIGNS):
        xi, eta = _GAUSS_COORD * sx, _GAUSS_COORD * sy
        B, detJ = _point_B_planar(X, xi, eta)
        Bb = _bbar(B, b_dil_cent)
        # Gauss ağırlığı 1; birim kalınlık t = 1 m.
        Ke += detJ[:, None, None] * np.einsum('esi,st,etj->eij', Bb, D, Bb)
        Bbar_gauss[:, g] = Bb
        detJ_gauss[:, g] = detJ

    edof = _element_dof_map(mesh.elems)
    rows = np.repeat(edof, 8, axis=1).ravel()
    cols = np.tile(edof, (1, 8)).ravel()
    ndof = 2 * mesh.n_nodes
    K = sp.coo_matrix((Ke.ravel(), (rows, cols)), shape=(ndof, ndof)).tocsr()
    cache = {"Bbar_gauss": Bbar_gauss, "B_cent": B_cent,
             "cent_xy": cent_xy, "edof": edof, "detJ_gauss": detJ_gauss}
    return K, cache


def thermal_initial_strain_plane_strain(thermal_strain: float,
                                        nu: float) -> np.ndarray:
    """Düzlem şekil değiştirmede üniform ısıl ilk gerinim ε₀ (3,).

    ``thermal_strain`` = α·ΔT serbest (kısıtsız) ısıl gerinimdir. ε_z = 0
    kısıtı düzlem dışı genleşmeyi düzlem içine aktarır: ε₀ = (1+ν)·α·ΔT
    her iki normal bileşende, kaymada 0. D·ε₀ = E·α·ΔT/(1−2ν)·[1, 1, 0]
    — analitik bloğun T0 terimi.
    """
    e0 = (1.0 + nu) * float(thermal_strain)
    return np.array([e0, e0, 0.0])


def _add_thermal_load(F: np.ndarray, cache: dict, D: np.ndarray,
                      eps0: np.ndarray) -> None:
    """Eşdeğer ısıl düğüm kuvvetleri F_T = Σ ∫ B̄ᵀ D ε₀ dA (birim kalınlık).

    Rijitlikle AYNI B̄ ve AYNI Gauss noktaları kullanılır (tutarlı yük):
    sabit ε₀'da B̄ = B olduğundan serbest cisimde üniform ısıl gerinim
    gerilmesiz çözülür (yama testi).
    """
    sig0 = D @ eps0                                         # (3,)
    fe = np.einsum('egsj,s,eg->ej', cache["Bbar_gauss"], sig0,
                   cache["detJ_gauss"])                     # (M, 8)
    np.add.at(F, cache["edof"].ravel(), fe.ravel())


def _add_bore_pressure(F: np.ndarray, nodes: np.ndarray, edges: np.ndarray,
                       p: float) -> None:
    """Port basıncının tutarlı kenar kuvvetlerini F'ye ekler.

    Kenarlar artan θ sırasıyla verilir; tane bölgesi port sınırının +r
    tarafındadır. Kenar vektörü d = P2 − P1 (≈ ê_θ yönü); bölgeye bakan
    normal d'nin −90° dönüğüdür: (d_y, −d_x) (|n| = L). Lineer kenarda
    sabit basıncın tutarlı yükü her iki düğüme p·n/2.
    """
    if p == 0.0 or edges.size == 0:
        return
    P1 = nodes[edges[:, 0]]
    P2 = nodes[edges[:, 1]]
    d = P2 - P1
    n_unnorm = np.stack([d[:, 1], -d[:, 0]], axis=1)     # bölgeye bakan, |n|=L
    f_half = 0.5 * p * n_unnorm
    np.add.at(F, 2 * edges[:, 0], f_half[:, 0])
    np.add.at(F, 2 * edges[:, 0] + 1, f_half[:, 1])
    np.add.at(F, 2 * edges[:, 1], f_half[:, 0])
    np.add.at(F, 2 * edges[:, 1] + 1, f_half[:, 1])


def _symmetry_rotation(mesh: PlanarSectionMesh):
    """Eğik simetri kısıtı için düğüm dönüşü R ve yerel sabit serbestlikler.

    Dönüş: (R csr (2N×2N), sym_fixed_local: yerel çerçevede sıfırlanacak
    serbestlik indeksleri). R blokları [ê_r ê_t] sütunlarıdır; simetri
    kenarındaki düğümde yerel 2. serbestlik (düzleme dik bileşen, ê_t)
    sıfırlanır. Kenarda olmayan düğümlerde blok birimdir.
    """
    ndof = 2 * mesh.n_nodes
    diag = np.ones(ndof)
    rows = list(range(ndof))
    cols = list(range(ndof))
    vals = list(diag)
    sym_fixed = []

    def _apply(nodes_on_edge, angle):
        c, s = np.cos(angle), np.sin(angle)
        for n in np.asarray(nodes_on_edge, dtype=int):
            ix, iy = 2 * n, 2 * n + 1
            # Önce birim köşegeni sıfırla (aynı konuma toplanmasın diye
            # değerini geri alarak), sonra 2×2 bloğu yaz.
            vals[ix] = 0.0
            vals[iy] = 0.0
            rows.extend([ix, ix, iy, iy])
            cols.extend([ix, iy, ix, iy])
            vals.extend([c, -s, s, c])
            sym_fixed.append(iy)       # yerel 2. serbestlik = ê_t bileşeni

    if mesh.sym_start_nodes.size:
        _apply(mesh.sym_start_nodes, mesh.sym_start_angle)
    if mesh.sym_end_nodes.size:
        _apply(mesh.sym_end_nodes, mesh.sym_end_angle)

    R = sp.coo_matrix((vals, (rows, cols)), shape=(ndof, ndof)).tocsr()
    return R, sorted(set(sym_fixed))


def _check_well_posed(mesh: PlanarSectionMesh, outer_bc: str) -> None:
    """Rijit cisim modu bırakan BC bileşimlerini çözümden ÖNCE reddeder."""
    if outer_bc != "free":
        return
    if mesh.is_full:
        raise ValueError(
            "outer_bc='free' is singular on a full ring: no constraint "
            "holds the rigid-body rotation. A free outer surface can be "
            "solved only in the slice mode (the symmetry edges hold the "
            "rotation).")
    span = mesh.sym_end_angle - mesh.sym_start_angle
    if abs(abs(span) - np.pi) < 1e-12:
        raise ValueError(
            "outer_bc='free' with a 180-degree slice (N = 2) is singular: "
            "the normals of the two symmetry planes are parallel, so the "
            "rigid-body translation along the plane stays free. Use a "
            "slice with N >= 3 or outer_bc='bonded_rigid'.")


def _nodal_stress_spr_planar(mesh: PlanarSectionMesh, sig_cent: np.ndarray,
                             cent_xy: np.ndarray):
    """Zienkiewicz-Zhu SPR düğüm geri kazanımı (structural_axisym kurgusu).

    Örnekleme, bilineer Q4'ün süperyakınsak noktası olan eleman MERKEZİDİR;
    her iç köşe düğümünün yaması düğümü paylaşan 4 elemanın merkez
    değerleridir, bileşen bileşen lineer EKK fiti yapılır, sınır düğümleri
    en yakın iç yamadan değerlendirilir (ZZ 1992). Tam halkada seam sütunu
    sınır gibi ele alınır (çevresel yama sarımı yapılmaz; beyan meta'da).
    n_theta < 2 ya da n_radial < 2 ise None döner (çağıran yedek yola düşer).
    """
    n_th, n_rad = mesh.n_theta, mesh.n_radial
    if n_th < 2 or n_rad < 2:
        return None

    iv, jv = np.meshgrid(np.arange(1, n_th), np.arange(1, n_rad),
                         indexing="ij")
    iv, jv = iv.ravel(), jv.ravel()
    e00 = (iv - 1) * n_rad + (jv - 1)
    e01 = (iv - 1) * n_rad + jv
    e10 = iv * n_rad + (jv - 1)
    e11 = iv * n_rad + jv
    epatch = np.stack([e00, e01, e10, e11], axis=1)

    pts = cent_xy[epatch]                          # (P, 4, 2)
    vals = sig_cent[epatch]                        # (P, 4, C)
    vtx = mesh.nodes[mesh.node_index_grid[iv, jv]]

    dx = pts[:, :, 0] - vtx[:, None, 0]
    dy = pts[:, :, 1] - vtx[:, None, 1]
    scale_x = np.abs(dx).max(axis=1)
    scale_y = np.abs(dy).max(axis=1)
    if np.any(scale_x <= 0.0) or np.any(scale_y <= 0.0):
        return None
    Xd = np.stack([np.ones_like(dx), dx / scale_x[:, None],
                   dy / scale_y[:, None]], axis=2)
    G = np.einsum('pki,pkj->pij', Xd, Xd)
    rhs = np.einsum('pki,pks->pis', Xd, vals)
    coef = np.linalg.solve(G, rhs)

    # Değerlendirilecek istasyonlar: tam halkada seam kopyası (i = n_theta)
    # atlanır (aynı düğüm i = 0'da zaten yazılır).
    i_max = n_th if mesh.is_full else n_th + 1
    ni, nj = np.meshgrid(np.arange(i_max), np.arange(n_rad + 1),
                         indexing="ij")
    ni, nj = ni.ravel(), nj.ravel()
    pi = np.clip(ni, 1, n_th - 1)
    pj = np.clip(nj, 1, n_rad - 1)
    p_idx = (pi - 1) * (n_rad - 1) + (pj - 1)
    node_ids = mesh.node_index_grid[ni, nj]
    nxy = mesh.nodes[node_ids]
    dxn = (nxy[:, 0] - vtx[p_idx, 0]) / scale_x[p_idx]
    dyn = (nxy[:, 1] - vtx[p_idx, 1]) / scale_y[p_idx]
    vals_n = (coef[p_idx, 0, :]
              + coef[p_idx, 1, :] * dxn[:, None]
              + coef[p_idx, 2, :] * dyn[:, None])

    stress_nodal = np.empty((mesh.n_nodes, sig_cent.shape[1]))
    stress_nodal[node_ids] = vals_n
    return stress_nodal


def _nodal_stress_extrapolation_planar(mesh: PlanarSectionMesh,
                                       sig_gauss: np.ndarray) -> np.ndarray:
    """Yedek yol: Gauss→köşe √3 ekstrapolasyonu + düğüm ortalaması."""
    sqrt3 = np.sqrt(3.0)
    Ex = 0.25 * ((1.0 + sqrt3 * np.outer(_QUAD_SIGNS[:, 0], _QUAD_SIGNS[:, 0]))
                 * (1.0 + sqrt3 * np.outer(_QUAD_SIGNS[:, 1],
                                           _QUAD_SIGNS[:, 1])))
    sig_corner = np.einsum('ag,egs->eas', Ex, sig_gauss)
    C = sig_gauss.shape[-1]
    acc = np.zeros((mesh.n_nodes, C))
    cnt = np.zeros(mesh.n_nodes)
    np.add.at(acc, mesh.elems.ravel(), sig_corner.reshape(-1, C))
    np.add.at(cnt, mesh.elems.ravel(), 1.0)
    return acc / cnt[:, None]


def _bore_fiber_strain(mesh: PlanarSectionMesh, u: np.ndarray):
    """Port yüzeyi lif gerinimi — doğrudan yer değiştirme alanından.

    Her port kenarı için mühendislik gerinimi
        ε = (|P₂+u₂ − P₁−u₁| − |P₂−P₁|) / |P₂−P₁|
    (yüzey lifinin boy değişimi). Düğüm değeri komşu kenarların
    ortalamasıdır; tam halkada ilk/son istasyon aynı düğümdür ve sarımlı
    ortalama alınır.
    """
    edges = mesh.inner_edges
    P1 = mesh.nodes[edges[:, 0]]
    P2 = mesh.nodes[edges[:, 1]]
    U1 = u[edges[:, 0]]
    U2 = u[edges[:, 1]]
    L0 = np.hypot(*(P2 - P1).T)
    L1 = np.hypot(*((P2 + U2) - (P1 + U1)).T)
    eps_edge = (L1 - L0) / L0

    n_st = mesh.n_theta + 1
    eps_node = np.empty(n_st)
    if mesh.is_full:
        onceki = np.roll(eps_edge, 1)              # istasyon i'nin sol kenarı
        eps_node[:-1] = 0.5 * (onceki + eps_edge)
        eps_node[-1] = eps_node[0]
    else:
        eps_node[0] = eps_edge[0]
        eps_node[-1] = eps_edge[-1]
        eps_node[1:-1] = 0.5 * (eps_edge[:-1] + eps_edge[1:])
    return eps_edge, eps_node


def _result_meta_planar(outer_bc: str, thermal_strain: float = 0.0) -> dict:
    """Varsayım/NOT_MODELLED beyanı (sahte veri yasağı gereği)."""
    if outer_bc == "bonded_rigid":
        dis_beyan = (
            "u = 0 @ outer surface — grain bonded to a RIGID case "
            "(case-bonded). Case expansion was not modelled; an expanding "
            "case INCREASES the port strain, so this choice can "
            "underestimate the port strain. The analytic solution that "
            "includes the case expansion is in the grain_structural block "
            "of the motor; read the two together.")
    else:
        dis_beyan = ("outer surface FREE (traction-free) — Lamé "
                     "verification mode; for a real case-bonded grain use "
                     "'bonded_rigid'.")
    return {
        "_source": "hrma.fea.planar_grain",
        "_basis": ("2D plane-strain linear elastic FEM; 4-node bilinear "
                   "quad + B-bar (mean dilatation, Hughes 1980 — prevents "
                   "locking at ν → 0.5), 2x2 Gauss, scipy.sparse direct "
                   "solution; unit thickness (1 m)"),
        "max_von_mises_kaynagi": "maximum over the Gauss points",
        "bore_strain_kaynagi": (
            "change of fibre length along the port surface edges, directly "
            "from the displacement field (independent of the stress "
            "recovery error); by NASA SP-8073 the acceptance criterion is "
            "STRAIN"),
        "sinir_kosullari": {
            "port": "constant chamber pressure P_c (consistent edge forces)",
            "isil_yuk": (
                f"uniform free thermal strain α·ΔT = {thermal_strain:.6g} as initial strain "
                "(ε₀ = (1+ν)·α·ΔT in the plane, ε_z = 0)"
                if thermal_strain != 0.0 else
                "none (α·ΔT = 0: port pressure only)"),
            "dis_yuzey": dis_beyan,
            "simetri": ("roller support on the slice edges (mirror "
                        "symmetry; on an inclined plane with the RᵀKR "
                        "transformation)"),
        },
        "birimler": {"uzunluk": "m", "gerilme_basinc": "Pa",
                     "yer_degistirme": "m", "gerinim": "unit (m/m)"},
        "not_modelled": [
            "VISCOELASTICITY — a solid propellant is viscoelastic in "
            "reality (NASA SP-8073); this mode is a linear elastic "
            "PRELIMINARY SIZING, not an acceptance analysis",
            # NR-16: ısıl yük artık çözücüde; modellenmeyen kısım ısıl
            # GRADYAN ve kasanın kendi ısıl büzülmesidir.
            ("temperature gradient (uniform temperature in the grain is "
             "assumed) and the thermal shrinkage of the case itself (the "
             "case is held free of thermal strain)"),
            "case expansion (the outer surface is held rigid)" if
            outer_bc == "bonded_rigid" else
            ("case support (the outer surface was left free — verification "
             "mode)"),
            "end effects / 3D axial variation (plane strain: assumption of "
            "a long grain with held ends)",
            "grain-case bond stresses",
            "port growth by burning (the geometry at t = 0 is solved)",
            # P8B2-08: kabul payı bir ÇEKME ölçütüdür; basma tarafının
            # kabiliyeti (ezilme/akma) modellenmiyor ve pay ondan
            # hesaplanmıyor.
            ("COMPRESSION CAPABILITY — the elongation at break is a "
             "capability of the TENSION side only; the compressive strain "
             "around the port is measured and published in "
             "meta['port_lif_gerinimi']['maks_basma'], but there is NO "
             "acceptance criterion against it (P8B2-08)"),
            # P8B2-07: listede küçük gerinim/geometrik lineerlik kalemi HİÇ
            # yoktu; sınırın sayısal yeri modül sabitlerindedir ve her
            # sonuçta meta['kucuk_gerinim_siniri'] içinde yayımlanır.
            ("GEOMETRIC LINEARITY — small strain + small displacement are "
             "assumed: equilibrium is written on the undeformed geometry "
             "and the pressure load does NOT FOLLOW the deformed surface "
             f"(not a follower load). Warning threshold {100.0 * SMALL_STRAIN_WARN:.0f} %, verdict "
             f"threshold {100.0 * SMALL_STRAIN_LIMIT:.0f} % port fibre strain; above the verdict "
             "threshold no acceptance margin is published"),
        ],
    }


def solve_plane_strain_section(mesh: PlanarSectionMesh,
                               material: Material,
                               bore_pressure_pa: float,
                               outer_bc: str = "bonded_rigid",
                               strain_capability: Optional[float] = None,
                               thermal_strain: float = 0.0,
                               outer_radial_displacement: float = 0.0
                               ) -> PlanarGrainResult:
    """Tane kesiti için düzlem şekil değiştirme çözümü.

    Parametreler
    ------------
    mesh : mesh_planar.build_grain_section_mesh çıktısı.
    material : structural_axisym.Material (E, ν; akma alanı tane için
        kullanılmaz — kabul ölçütü gerinimdir).
    bore_pressure_pa : port iç yüzeyine etkiyen basınç [Pa] (>= 0).
    outer_bc : "bonded_rigid" (varsayılan) | "free" — modül docstring'i.
    strain_capability : yakıtın kopma uzaması (birim, 0-1) — verilirse
        gerinim emniyet katsayısı hesaplanır, verilmezse None beyan edilir.
    thermal_strain : üniform serbest ısıl gerinim α·ΔT (birim; soğumada
        negatif). 0 → ısıl yük yok ve sonuç bugünkü basınç-yalnız çözümle
        BİT-AYNI (ısıl dal hiç koşmaz). Modül docstring'i: formülasyon.
    outer_radial_displacement : V306/KATI-MODEL (M-KATI-16) — "bonded_rigid"
        dış yüzeyde uygulanan RADYAL yer değiştirme [m] (kasanın basınç
        altındaki genişlemesi, motorun analitik bloğunun dış sınır koşuluyla
        AYNI sayı). 0 → bugünkü rijit kasa çözümüyle BİT-AYNI (dal koşmaz).
        Yalnız "bonded_rigid" ile geçerlidir.
    """
    if outer_bc not in OUTER_BC_MODES:
        raise ValueError(f"outer_bc must be one of {OUTER_BC_MODES}.")
    p = float(bore_pressure_pa)
    if not np.isfinite(p) or p < 0.0:
        raise ValueError("bore_pressure_pa must be finite and >= 0.")
    if strain_capability is not None:
        strain_capability = float(strain_capability)
        if not np.isfinite(strain_capability) or strain_capability <= 0.0:
            raise ValueError("strain_capability, if supplied, must be "
                             "finite and > 0.")
    eps_T = float(thermal_strain)
    if not np.isfinite(eps_T):
        raise ValueError("thermal_strain must be finite.")
    if abs(eps_T) >= 1.0:
        raise ValueError(
            "thermal_strain is a unit strain (α·ΔT); |α·ΔT| >= 1 is not "
            "physical — unit (percent?) error.")
    _check_well_posed(mesh, outer_bc)

    D = elasticity_matrix_plane_strain(material.E, material.nu)
    K, cache = _assemble_stiffness_planar(mesh, D)

    ndof = 2 * mesh.n_nodes
    F = np.zeros(ndof)
    _add_bore_pressure(F, mesh.nodes, mesh.inner_edges, p)
    # NR-16: ısıl ilk gerinim yükü. 0'da dal koşmaz → basınç-yalnız çözüm
    # bit-aynı kalır (kartuş yüklü tane ve doğrudan çağıranlar).
    eps0 = None
    if eps_T != 0.0:
        eps0 = thermal_initial_strain_plane_strain(eps_T, material.nu)
        _add_thermal_load(F, cache, D, eps0)

    # Eğik simetri kısıtı: yerel (ê_r, ê_t) çerçevesine dönüş.
    R, sym_fixed_local = _symmetry_rotation(mesh)
    K_hat = (R.T @ K @ R).tocsr()
    F_hat = R.T @ F

    fixed = np.zeros(ndof, dtype=bool)
    fixed[sym_fixed_local] = True
    if outer_bc == "bonded_rigid":
        fixed[2 * mesh.outer_nodes] = True
        fixed[2 * mesh.outer_nodes + 1] = True
    if not np.any(fixed):
        raise ValueError(
            "No constraint is left (full ring + free outer surface?): the "
            "system is singular, no solution is attempted.")

    free = ~fixed
    u_hat = np.zeros(ndof)
    # V306/KATI-MODEL (M-KATI-16): kasa esnemesi — dış düğümlerde
    # ÖNGÖRÜLEN radyal yer değiştirme (global x, y bileşenleri; simetri
    # kenarındaki düğümde yerel çerçeveye R^T ile döner — radyal yön ayna
    # düzlemindedir, düzleme dik yerel bileşeni sıfırdır). 0'da dal koşmaz.
    u_r_dis = float(outer_radial_displacement)
    if not np.isfinite(u_r_dis):
        raise ValueError("outer_radial_displacement must be finite.")
    if u_r_dis != 0.0:
        if outer_bc != "bonded_rigid":
            raise ValueError("outer_radial_displacement is given only with "
                             "the 'bonded_rigid' outer boundary condition.")
        dis = np.asarray(mesh.outer_nodes, dtype=int)
        xy = mesh.nodes[dis]
        rr = np.hypot(xy[:, 0], xy[:, 1])
        u_p = np.zeros(ndof)
        u_p[2 * dis] = u_r_dis * xy[:, 0] / rr
        u_p[2 * dis + 1] = u_r_dis * xy[:, 1] / rr
        u_p_hat = np.asarray(R.T @ u_p)
        u_hat[fixed] = u_p_hat[fixed]
        F_hat = F_hat - np.asarray(K_hat @ u_hat)
    K_ff = K_hat[free][:, free]
    u_free = spsolve(K_ff.tocsc(), F_hat[free])
    if not np.all(np.isfinite(u_free)):
        raise RuntimeError(
            "The solution of the linear system is not finite "
            "(singular/ill-conditioned K); review the boundary conditions "
            "and the mesh.")
    u_hat[free] = u_free
    u = np.asarray(R @ u_hat)

    # Gerilmeler: σ̄ = D ε̄ (B-bar alanı); σ_z = ν(σ_x + σ_y).
    # Isıl yükte: σ̄ = D (ε̄ − ε₀), σ_z = ν(σ_x + σ_y) − E·α·ΔT.
    ue = u[cache["edof"]]                                  # (M, 8)
    eps_g = np.einsum('egsj,ej->egs', cache["Bbar_gauss"], ue)
    sig3_g = np.einsum('st,egt->egs', D, eps_g)            # (M, 4gp, 3)
    eps_c = np.einsum('esj,ej->es', cache["B_cent"], ue)
    sig3_c = eps_c @ D.T                                   # (M, 3)
    if eps0 is not None:
        sig0 = D @ eps0
        sig3_g = sig3_g - sig0
        sig3_c = sig3_c - sig0

    def _dort_bilesen(sig3):
        sz = material.nu * (sig3[..., 0] + sig3[..., 1])
        if eps0 is not None:
            sz = sz - material.E * eps_T
        return np.stack([sig3[..., 0], sig3[..., 1], sz, sig3[..., 2]],
                        axis=-1)

    sig_gauss = _dort_bilesen(sig3_g)                      # (M, 4gp, 4)
    sig_cent = _dort_bilesen(sig3_c)                       # (M, 4)

    stress_nodal = _nodal_stress_spr_planar(mesh, sig_cent, cache["cent_xy"])
    if stress_nodal is not None:
        yontem = ("Zienkiewicz-Zhu SPR: linear least squares to the values "
                  "at 4 element centres (Barlow point) on the inner corner "
                  "patches; boundary nodes from the nearest inner patch "
                  "(ZZ 1992). On a full ring the seam column is treated as "
                  "a boundary (no circumferential patch wrap).")
    else:
        stress_nodal = _nodal_stress_extrapolation_planar(mesh, sig_gauss)
        yontem = ("Gauss→corner sqrt(3) extrapolation + nodal average (the "
                  "SPR patch could not be built: n_theta < 2 or n_radial < "
                  "2)")

    vm_gauss = von_mises_plane_strain(sig_gauss)
    vm_nodal = von_mises_plane_strain(stress_nodal)
    max_vm = float(vm_gauss.max())
    max_vm_nodal = float(vm_nodal.max())
    sp_nodal = max_principal_plane_strain(stress_nodal)

    u2 = u.reshape(-1, 2)
    eps_edge, eps_node = _bore_fiber_strain(mesh, u2)
    i_max = int(np.argmax(np.abs(eps_node)))
    max_bore = float(eps_node[i_max])

    # --- P8B2-08 (ÖH D26 / fea-cfd a3): PAY ÇEKME GERİNİMİNDEN ------------
    # ÖLÇÜLDÜ (taban 7751531, ``once_a3.json``): ``max_bore_strain`` en
    # büyük MUTLAK değeri aldığı için port çevresinde basma (negatif)
    # gerinim baskın olduğunda pay o BASMA gerinimi üzerinden veriliyordu.
    # Ölçülen vaka (8 uçlu yıldız, r_port 20 mm, r_uç 40 mm, r_dış 50 mm,
    # p 3 MPa, ν 0,499, kopma uzaması 0,30): yayımlanan max_bore_strain
    # −0,0022649 (BASMA), pay 132,455; oysa aynı kesitin en büyük ÇEKME
    # gerinimi +0,0011524 ve doğru pay 260,333.
    # Kabul ölçütü (NASA SP-8073, katı yakıt tanesi gerinim kabulü)
    # KOPMA UZAMASIDIR: bir ÇEKME kabiliyeti. Basma gerinimini kopma
    # uzamasına bölmek büyüklükleri karıştırır — sayı bu vakada kötümser
    # çıksa bile ölçüt yanlıştır ve işaret değiştiğinde (basma > çekme)
    # payın hangi mekanizmayı temsil ettiği belirsizleşir.
    # ARTIK: pay yalnız en büyük ÇEKME gerinimiyle hesaplanır; port
    # çevresinde hiç çekme yoksa pay UYDURULMAZ, adıyla geri çekilir.
    # ``max_bore_strain`` (işaretli, mutlak maksimum) alan sözleşmesi
    # DEĞİŞMEDİ — silinmez, yanında durur.
    eps_cekme = float(np.max(eps_node))
    eps_basma = float(np.min(eps_node))
    max_bore_tensile = eps_cekme if eps_cekme > 0.0 else None
    margin_geri_cekme = None
    if strain_capability is None:
        margin = None
    elif max_bore_tensile is None:
        margin = None
        margin_geri_cekme = (
            "ACCEPTANCE MARGIN NOT COMPUTED: no station on the port "
            f"surface has a TENSILE fibre strain (largest strain {eps_cekme:.6g}, "
            f"smallest {eps_basma:.6g} — all compressive). The elongation at break "
            "(strain_capability) is a TENSILE capability; dividing the "
            "compressive strain by it relates two different quantities. "
            "The compression capability is not modelled, so no number is "
            "published (P8B2-08).")
    elif max_bore_tensile > 0.0:
        margin = float(strain_capability / max_bore_tensile)
    else:                                    # tam sıfır çekme
        margin = float("inf")

    meta = _result_meta_planar(outer_bc, eps_T)
    if u_r_dis != 0.0:
        # V306/KATI-MODEL (M-KATI-16): dış yüzey artık rijit DEĞİL.
        meta["sinir_kosullari"]["dis_yuzey"] = (
            f"u_r = {u_r_dis:.6g} m @ outer surface — the grain seated in the case "
            "follows the expansion of the case under pressure (the SAME "
            "number as the outer boundary condition of the analytic block "
            "of the motor: P·b²/(E_case·t)).")
        meta["not_modelled"] = [
            k for k in meta["not_modelled"]
            if not k.startswith("case expansion")]
        meta["outer_radial_displacement_m"] = u_r_dis
    meta["stress_nodal_kaynagi"] = yontem
    meta["malzeme"] = {"E_Pa": material.E, "nu": material.nu,
                       "ad": material.name}
    meta["yukler"] = {"bore_pressure_Pa": p, "thermal_strain": eps_T}
    meta["simetri"] = mesh.meta.get("simetri")
    # P8B2-08: gerinim uçları AYRI AYRI yayımlanır — payın hangi sayıdan
    # geldiği ve hangi işaretin baskın olduğu figüre değil ALANA yazılır.
    meta["port_lif_gerinimi"] = {
        "maks_cekme": eps_cekme,
        "maks_basma": eps_basma,
        "mutlak_maksimum_isaretli": max_bore,
        "pay_hangi_gerinimden": ("cekme" if max_bore_tensile is not None
                                 else "NONE — no tensile strain was found"),
        "_basis": (
            "the elongation at break (strain_capability) is a TENSILE "
            "capability (NASA SP-8073 grain strain acceptance); the "
            "acceptance margin is therefore computed only from the largest "
            "TENSILE fibre strain. The compressive end stands in a "
            "separate field; the compression capability is NOT MODELLED "
            "(P8B2-08)."),
    }
    if strain_capability is None:
        meta["strain_margin_durumu"] = (
            "NOT COMPUTED — the elongation at break (strain_capability) "
            "was not supplied; no other value is put in its place")
    elif margin_geri_cekme is not None:
        meta["strain_margin_durumu"] = margin_geri_cekme
    else:
        meta["strain_margin_temeli"] = (
            "strain_capability / max port TENSILE fibre strain — the "
            "elongation at break comes from the SOLID_GRAIN_MECHANICS "
            "record supplied by the caller; the compressive end also "
            "stands in meta['port_lif_gerinimi']['maks_basma'] (P8B2-08)")

    # --- P8B2-07: KÜÇÜK GERİNİM SINIRI DENETLENİR VE BEYAN EDİLİR --------
    # Sınırın sayısal yeri modül sabitlerindedir (SMALL_STRAIN_WARN /
    # SMALL_STRAIN_LIMIT). Uyarı bandında sayı yayımlanır ama sapma
    # söylenir; hüküm bandının üstünde KABUL PAYI GERİ ÇEKİLİR — beyanla
    # geçiştirilmez, çünkü lineer çözümün varsayımı kırılmıştır.
    eps_abs = abs(max_bore)
    uyarilar = list(meta.get("uyarilar") or [])
    meta["kucuk_gerinim_siniri"] = {
        "uyari_esigi": SMALL_STRAIN_WARN,
        "hukum_esigi": SMALL_STRAIN_LIMIT,
        "olculen_maks_port_gerinimi": max_bore,
        "_basis": (
            "equilibrium is written on the UNDEFORMED geometry, the "
            "pressure load does not follow the deformed surface and the "
            "constitutive relation uses the linearised strain measure; the "
            "difference between engineering and logarithmic strain is of "
            "order ε²/2"),
    }
    if eps_abs > SMALL_STRAIN_LIMIT:
        meta["kucuk_gerinim_durumu"] = "asildi"
        meta["strain_margin_geri_cekme"] = (
            f"ACCEPTANCE MARGIN WITHHELD: the max port fibre strain {100.0 * eps_abs:.2f} % "
            f"is above the small-strain verdict threshold {100.0 * SMALL_STRAIN_LIMIT:.2f} %. The "
            "displacement and stress fields are the real output of the "
            "solver and are NOT DELETED, but because the geometric "
            "linearity assumption broke, no verdict 'the grain is accepted "
            "/ not accepted' can be drawn from this strain. A solution "
            "with large displacement + a follower pressure load is needed.")
        uyarilar.append({
            "code": "warn.fea.planar_grain_small_strain_exceeded",
            "params": {"strain_pct": round(100.0 * eps_abs, 4),
                       "limit_pct": round(100.0 * SMALL_STRAIN_LIMIT, 4)}})
        margin = None
        # --- V306/TANE NR-16: KAPASİTE HÜKMÜ GEÇERLİLİK ARALIĞINDA -------
        # Pay SAYISI yukarıda geri çekildi (doğru: cap/ε oranı geçerlilik
        # dışındaki bir gerinime bölünür). Ama hüküm sorusu ("kapasite
        # aşılıyor mu") bundan bağımsız cevaplanabilir: lineer çözümde
        # gerinim alanı yükle orantılıdır (basınç ve ısıl yük birlikte
        # λ ile ölçeklenir). Kopma uzamasına λ_c = cap / ε_çekme yük
        # oranında ulaşılır; o anda en büyük |ε| = λ_c · |ε|_maks'tır. Bu
        # değer küçük-gerinim hüküm eşiğinin altındaysa kapasiteye LİNEER
        # ÇÖZÜMÜN GEÇERLİ OLDUĞU aralıkta, tam yükten önce ulaşılır →
        # "kapasite aşılıyor" hükmü bu çözümden kurulur (pay sayısı yine
        # yayımlanmaz). Aksi hâlde hüküm de belirlenemez ve adıyla söylenir.
        # ÖLÇÜLDÜ (nr16_sonra.json): örnek KNDX star/finocyl/slotted tane
        # gövdeye yapıştırılmışken FEA port gerinimi %6,1-11,6; kopma
        # uzaması %2 → λ_c 0,17-0,33, o anda |ε| %2 < %5.
        if (strain_capability is not None and max_bore_tensile is not None
                and max_bore_tensile > 0.0):
            lam_c = strain_capability / max_bore_tensile
            eps_at_cap = lam_c * eps_abs
            asiliyor = bool(lam_c < 1.0 and eps_at_cap <= SMALL_STRAIN_LIMIT)
            meta["kapasite_hukmu"] = {
                "durum": "asiliyor" if asiliyor else "belirlenemedi",
                "yuk_orani_kapasitede": float(lam_c),
                "kapasitedeki_maks_gerinim": float(eps_at_cap),
                "hukum_esigi": SMALL_STRAIN_LIMIT,
                "_basis": (
                    "in the linear solution the strain is proportional to "
                    "the load; the elongation at break is reached at "
                    "yuk_orani_kapasitede times the load, and if the "
                    "largest port strain at that moment is below the "
                    "small-strain verdict threshold (range of validity) "
                    "the capability is exceeded before full load. No "
                    "margin number is published; only the verdict exceeded "
                    "/ could not be determined."),
            }
    elif eps_abs > SMALL_STRAIN_WARN:
        meta["kucuk_gerinim_durumu"] = "uyari_bandi"
        uyarilar.append({
            "code": "warn.fea.planar_grain_small_strain_warn",
            "params": {"strain_pct": round(100.0 * eps_abs, 4),
                       "warn_pct": round(100.0 * SMALL_STRAIN_WARN, 4)}})
    else:
        meta["kucuk_gerinim_durumu"] = "gecerli"
    if uyarilar:
        meta["uyarilar"] = uyarilar

    return PlanarGrainResult(
        displacement=u2,
        stress_nodal=stress_nodal,
        stress_gauss=sig_gauss,
        von_mises_nodal=vm_nodal,
        von_mises_gauss=vm_gauss,
        max_von_mises=max_vm,
        max_von_mises_nodal=max_vm_nodal,
        max_principal_nodal=sp_nodal,
        bore_node_ids=mesh.node_index_grid[:, 0].copy(),
        bore_strain_edges=eps_edge,
        bore_strain_nodal=eps_node,
        max_bore_strain=max_bore,
        strain_margin=margin,
        meta=meta,
    )


def solve_grain_with_refinement(r_inner: Union[float, Callable],
                                r_outer: float,
                                material: Material,
                                bore_pressure_pa: float,
                                symmetry_fraction: int = 1,
                                theta_start: float = 0.0,
                                outer_bc: str = "bonded_rigid",
                                strain_capability: Optional[float] = None,
                                tol: float = DEFAULT_REFINE_TOL,
                                n_theta0: int = DEFAULT_N_THETA0,
                                n_radial0: int = DEFAULT_ELEMS_THROUGH_WALL,
                                max_rounds: int = DEFAULT_MAX_REFINE_ROUNDS,
                                thermal_strain: float = 0.0,
                                outer_radial_displacement: float = 0.0
                                ) -> GrainRefinementResult:
    """Ardışık inceltme sürücüsü (structural_axisym.solve_with_refinement
    deseni): her turda çevresel ve radyal bölüm REFINE_FACTOR ile çarpılır,
    hedef büyüklük son iki turda bağıl ``tol`` altında değişince durulur.
    Yakınsamazsa ``converged=False`` + açık beyan döner — yakınsamamış
    sonuç yakınsamış gibi sunulmaz.

    Hedef büyüklük MAKS DÜĞÜM von Mises'idir (SPR alanı): tane probleminde
    tepe gerilme PORT SINIRINDA oturur; Gauss noktası sınıra ancak O(h)
    yaklaştığı için Gauss maksimumu alan yakınsadıktan sonra bile tur
    başına ~%2 büyümeye devam eder (ölçüldü — PlanarGrainResult docstring'i),
    SPR sınır değeri ise O(h²) yakınsar. Gauss maksimumu yine hesaplanır ve
    geçmişte raporlanır; hedef seçimi beyanlıdır.

    KABUL ÖLÇÜTÜ AYRI İZLENİR: tane kabul ölçütü gerilme değil PORT LİF
    GERİNİMİDİR (NASA SP-8073). ν → 0.5 yakın-sıkıştırılamaz düzlem şekil
    değiştirmede tepe vM yavaş yakınsar; port gerinimi (doğrudan yer
    değiştirmeden) çok önce oturur (ölçüldü — bates varsayılanında
    max_rounds=3'te vM son değişimi %2,02 iken gerinim değişimi %0,0008).
    Bu yüzden her turda ``rel_change_bore`` (max_bore_strain bağıl değişimi,
    vM ile aynı ölçek kuralı) geçmişe yazılır ve sonuçta ``acceptance``
    bloğu {quantity, rel_change, converged, tol} döner. İnceltme DÖNGÜSÜNÜN
    programı ve ``converged`` alanının vM anlamı DEĞİŞMEZ (geriye uyum +
    kontur çözünürlüğü); kabul kararı acceptance bloğundan okunur.

    DİKKAT (beyan): keskin iç köşeli kesitlerde (star ucu kökü gibi) tepe
    gerilme mesh inceldikçe BÜYÜMEYE devam edebilir — keskin köşe lineer
    elastisitede tekildir ve modelde fileto yarıçapı yoktur (motorun kendi
    kesit poligonu da modellemez). Böyle koşularda converged=False beyanı
    kusur değil, modelin dürüst sınırıdır.
    """
    if not (0.0 < tol < 1.0):
        raise ValueError(("tol must be a relative change in the range (0, "
                          "1)."))
    if max_rounds < 0:
        raise ValueError("max_rounds must be >= 0.")

    history = []
    prev_vm = None
    prev_bore = None
    rel_change = None
    rel_change_bore = None
    converged = False
    result = None
    mesh = None

    for k in range(max_rounds + 1):
        n_th = int(n_theta0) * REFINE_FACTOR ** k
        n_rad = int(n_radial0) * REFINE_FACTOR ** k
        mesh = build_grain_section_mesh(r_inner, r_outer, n_th, n_rad,
                                        symmetry_fraction=symmetry_fraction,
                                        theta_start=theta_start)
        result = solve_plane_strain_section(
            mesh, material, bore_pressure_pa, outer_bc=outer_bc,
            strain_capability=strain_capability,
            thermal_strain=thermal_strain,
            outer_radial_displacement=outer_radial_displacement)
        vm = result.max_von_mises_nodal        # hedef: SPR düğüm maksimumu
        if prev_vm is not None:
            scale = max(abs(vm), abs(prev_vm), 1e-300)
            rel_change = abs(vm - prev_vm) / scale
        # Kabul ölçütü (port lif gerinimi) bağıl değişimi — vM ile aynı
        # ölçek kuralı; döngü kararını ETKİLEMEZ, yalnız beyan/kabul için.
        bore = result.max_bore_strain
        if prev_bore is not None:
            scale_b = max(abs(bore), abs(prev_bore), 1e-300)
            rel_change_bore = abs(bore - prev_bore) / scale_b
        history.append({
            "n_elems": mesh.n_elems,
            "n_theta": mesh.n_theta,
            "n_radial": mesh.n_radial,
            "max_von_mises": vm,               # hedef büyüklük (düğüm/SPR)
            "max_von_mises_gauss": result.max_von_mises,
            "max_bore_strain": result.max_bore_strain,
            "rel_change": rel_change,
            "rel_change_bore": rel_change_bore,
        })
        if rel_change is not None and rel_change < tol:
            converged = True
            break
        prev_vm = vm
        prev_bore = bore

    # KABUL ÖLÇÜTÜ bloğu: port lif gerinimi (NASA SP-8073) — döngü hedefi
    # olan vM'den AYRI beyan edilir; aynı tolerans kullanılır.
    acceptance = {
        "quantity": "max_bore_strain",
        "rel_change": rel_change_bore,
        "converged": (rel_change_bore is not None
                      and rel_change_bore <= tol),
        "tol": tol,
    }

    def _yuzde(x):
        # Bağıl değişim yüzdesi; küçük değer %0,00'a EZİLMEZ (bore gerinimi
        # değişimi ~%0,0008 mertebesinde ölçülür — dürüst basamak şart).
        return f"{100.0 * x:.4g}"

    # Beyan İKİ metriklidir ve KABUL ÖLÇÜTÜ ÖNCE gelir: kullanıcı kabul
    # kararını gerinimden okur, vM yalnız kontur çözünürlüğünün durumudur.
    if rel_change is None:
        beyan = (f"CONVERGENCE COULD NOT BE CHECKED: one round was run ({mesh.n_elems} "
                 "elements); there is no second round to compare with — "
                 "the change can be measured neither for the acceptance "
                 "criterion (port fibre strain) nor for the peak von Mises "
                 "stress.")
    else:
        if acceptance["converged"]:
            kabul = ("THE ACCEPTANCE CRITERION CONVERGED: the port fibre "
                     f"strain (NASA SP-8073) changed by {_yuzde(rel_change_bore)} % between the "
                     f"last two rounds (tolerance {_yuzde(tol)} %).")
        else:
            kabul = ("THE ACCEPTANCE CRITERION DID NOT CONVERGE: the port "
                     f"fibre strain (NASA SP-8073) changed by {_yuzde(rel_change_bore)} % between "
                     "the last two rounds and did not fall below the "
                     f"tolerance {_yuzde(tol)} %.")
        if converged:
            vm_metni = ("The contour field settled too: last difference of "
                        f"the max von Mises stress (SPR nodal field) {_yuzde(rel_change)} % "
                        f"({mesh.n_elems} elements).")
        else:
            vm_metni = ("The peak von Mises stress DID NOT CONVERGE: after "
                        f"{max_rounds + 1} rounds the last difference {_yuzde(rel_change)} % did not fall "
                        f"below the tolerance {_yuzde(tol)} % ({mesh.n_elems} elements) — this "
                        "is NOT the acceptance criterion, only the contour "
                        "peak value must be read with this declaration. In "
                        "a section with a sharp inner corner (root of a "
                        "star point) the peak stress is SINGULAR in linear "
                        "elasticity and keeps growing with the mesh.")
        beyan = f"{kabul} {vm_metni}"

    meta = {
        "_source": "hrma.fea.planar_grain.solve_grain_with_refinement",
        "_basis": ("successive uniform refinement; target quantity max von "
                   "Mises (SPR NODAL field — the peak is at the port "
                   "boundary, the Gauss maximum approaches the boundary "
                   "with O(h) and cannot be the target; measurement in the "
                   f"module docstring), tolerance {tol} relative change, "
                   f"factor {REFINE_FACTOR} (policy shared with structural_axisym); the "
                   "ACCEPTANCE CRITERION (port fibre strain, NASA SP-8073) "
                   "is followed separately and declared in the acceptance "
                   "block"),
        "beyan": beyan,
        "converged": converged,
        "n_elems_final": mesh.n_elems,
        "final_rel_change": rel_change,
        "tol": tol,
        "acceptance": acceptance,
    }

    return GrainRefinementResult(
        result=result,
        mesh=mesh,
        converged=converged,
        history=history,
        final_rel_change=rel_change,
        tol=tol,
        meta=meta,
        acceptance=acceptance,
    )
