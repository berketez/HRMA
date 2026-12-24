"""3B FEA blok ağları — flanş/cıvata sektörü ve enjektör plakası (V308 FEA3D-F1C).

Plan §3 H2 madde 4: girdi H3'ün parça planıdır (``hrma.export.motor_assembly``
plan v2: aynı profil, ``plan_signature``). gmsh YOKTUR (F1d); ağ kendi yapısal
blok ilkelimizle kurulur.

YÖNTEM
------
* **2B blok:** dört sınır eğrisi (doğru ya da çember yayı) arasında
  transfinite (Coons) eşleme; n_u × n_v hücre.
* **3B:** blok z yönünde dilimlere (z0, z1, n_z) çekilir; her hücre
  ``mesh_primitives.kuhn_grid(..., kuhn='mirror')`` ile 6 tet10'a bölünür.
  Bütün düğümler (orta düğümler dahil) iki katlı ızgaranın eşlenmiş
  konumudur → yay kenarları gerçek çember üstündedir.
* **Birleştirme:** bir gövdenin blokları ortak yüzlerde düğüm paylaşır;
  çakışık düğümler ``BLOCK_MERGE_REL_TOL`` · gövde ölçeği içinde birleştirilir.
  Aynalı Kuhn yüz köşegenini yalnız köşe paritesinden seçtiği için BÜTÜN
  hücre sayıları ÇİFT olan bloklar yönelimden bağımsız uyumludur (kalem 1).
  Uyum DENETLENİR: birleşik ağda bir kez görülen her üçgen yüz etiketli bir
  dış yüzde olmalı, etiketli her dış yüz bir kez görülmeli; değilse
  ``BlockMeshError`` (sessiz delik/çakışma yok).
* **Yönelim:** her tet fiziksel konumda işaretli hacimle denetlenir; bir
  blokta işaret karışıksa blok katlanmıştır → adlı hata; tek işaretliyse
  köşe takasıyla pozitife çevrilir.
* **Gövdeler** (flanş 1, flanş 2, cıvata) düğüm PAYLAŞMAZ; aralarındaki
  bağlar modelde kurulur: flanş ⟷ flanş tek yönlü aralık çifti
  (``GapPairs``, F1b-2), cıvata başı/somun ⟷ flanş bağı (``Equation``,
  kalem 2), cıvata gövdesinde ön yük kesiti (``Pretension``, F1b-2).

SAYI KURALI (B1 §2.1 "sahte veri")
---------------------------------
Bu modül fizik sayısı ÜRETMEZ. Geometri ölçüleri ya plandan
(``*_from_plan``) ya da çağırandan gelir; plan taşımıyorsa adlı ret
(``PlanInputError``, eksik alanlar + DEVİR kartı). Ağ biçim parametreleri
(hücre sayıları, delik çevresi halka yarıçapı oranı, O-ağ çekirdek oranı)
ölçü değil AĞ seçimidir; adları ``params``'ta ve imzadadır. Ön yük girdi
değilse cıvata YÜKLENMEZ ve bu ``info['declared']``'da yazılır.

GRUP ADLARI
-----------
Gövde öneki (``FL1_``, ``FL2_``, ``BOLT_``, ``PLATE_``) + yüz adı; düğüm eşi
``N_`` önekli (ör. ``FL1_N_SYM_A``). Flanş yüzleri: ``INNER`` (delik/bore),
``OUTER``, ``SYM_A`` (θ = −Δ/2), ``SYM_B`` (θ = +Δ/2), ``HOLE`` (cıvata
deliği), ``Z0``/``Z1`` (alt/üst), ``MATE`` (flanş ⟷ flanş yüzü),
``NUT_SEAT``/``HEAD_SEAT`` (somun/baş oturma halkası); düğüm ``N_MID``
(θ = 0 orta düzlemi). Cıvata: ``SHANK``, ``HEAD_BEAR``/``NUT_BEAR`` (oturma
halkası), ``PT_SECTION`` (ön yük kesiti, flanş ara yüzü düzleminde).
Plaka: ``OUTER`` (ankastre kenar), ``SYM_A``/``SYM_B``, ``HOLE``, ``Z0``/
``Z1`` (plan ``MATING_H02`` / ``INNER_PRESSURE``).
"""

from __future__ import annotations

import math
import numbers
from dataclasses import dataclass
from typing import Callable, Optional

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

from hrma.fea3d.constraints3d import MPC_GEOMETRY_REL_TOL
from hrma.fea3d.mesh_primitives import (MeshLimitError, MeshPrimitiveError,
                                        Tet10Mesh, _varsayilan_tavan,
                                        kuhn_grid)
from hrma.mesh.topology import TET_FACES

__all__ = [
    'GENERATOR_FLANGE_SECTOR', 'GENERATOR_FLANGE_RING', 'GENERATOR_PLATE',
    'BLOCK_MERGE_REL_TOL', 'RING_RADIUS_FACTOR', 'CORE_FRACTION',
    'BlockMeshError', 'PlanInputError', 'FlangeGeometry', 'PlateGeometry',
    'flange_bolt_sector', 'flange_arc_cells', 'flange_ring', 'injector_plate_sector',
    'flange_geometry_from_plan', 'plate_geometry_from_plan', 'block_quality',
    'flange_sector_model',
]

GENERATOR_FLANGE_SECTOR = 'hrma.fea3d.blok_aglari.flange_bolt_sector'
GENERATOR_FLANGE_RING = 'hrma.fea3d.blok_aglari.flange_ring'
GENERATOR_PLATE = 'hrma.fea3d.blok_aglari.injector_plate_sector'
#: Çakışık düğüm birleştirme toleransı (bağıl, gövde sınır kutusu
#: köşegenine göre) — MPC geometri kapısıyla AYNI sayı (tek kaynak).
BLOCK_MERGE_REL_TOL = MPC_GEOMETRY_REL_TOL
#: AĞ seçimi (ölçü değil): plakada delik çevresi O-ağ halkasının yarıçapı =
#: bu oran × delik yarıçapı. Flanşta halka yarıçapı yatak yüzü yarıçapıdır
#: (d_w/2; baş/somun oturma halkası), oran kullanılmaz.
RING_RADIUS_FACTOR = 2.0
#: AĞ seçimi: O-ağ çekirdek karesinin köşe yarıçapı / daire yarıçapı
#: (cıvata gövdesi kesiti) ve pasta çekirdeğinin ara nokta oranı (plaka).
CORE_FRACTION = 0.5
_TAKAS = np.array([0, 2, 1, 3, 6, 5, 4, 7, 9, 8])   # v1 ⟷ v2 (tet10)
#: 2B blok hücresinin (dörtgen) kabul edilen en küçük ölçekli Jacobian'ı:
#: Sandia CUBIT 15.9 kullanım kılavuzu, "Metrics for Quadrilateral Elements",
#: Scaled Jacobian satırı, kabul aralığı 0,5–1 (okundu: 24 Ara 2026).
#: Ret sınırı DEĞİL, flanş yerleşimini seçen eşiktir.
MIN_QUAD_SCALED_JACOBIAN = 0.5
#: AĞ seçimi: gözlü yerleşimde gözün yarım boyu / oturma halkası yarıçapı.
GOZ_ORANI = 1.35
#: AĞ seçimi: çeyrek yay için denenen hücre sayıları (aynalı Kuhn çift ister).
ARC_CELL_LADDER = (2, 4, 6, 8)
#: Kalitenin okunduğu iki ızgara: ağın en seyrek hâli ve eşlemenin kendisi.
#: Ağın gerçek hücre sayısı KULLANILMAZ; böylece aynı flanşın kaba ve ince
#: ağı aynı yerleşimi alır (iki ağ kıyası yerleşim değişiminden etkilenmez).
_KALITE_IZGARALARI = (2, 16)


class BlockMeshError(MeshPrimitiveError):
    """Blok ağı kurulamadı (geometri, uyum, katlanma)."""


class PlanInputError(BlockMeshError):
    """Plan, ağın gerektirdiği bir ölçüyü taşımıyor (adlı ret + DEVİR)."""

    def __init__(self, message, missing, handoff):
        super().__init__(message)
        self.missing = list(missing)
        self.handoff = handoff


# ---------------------------------------------------------------------------
# 2B eğriler ve bloklar
# ---------------------------------------------------------------------------
def _dogru(p0, p1):
    p0 = np.asarray(p0, float)
    p1 = np.asarray(p1, float)
    return lambda t: p0[None, :] + np.asarray(t)[:, None] * (p1 - p0)[None, :]


def _yay(merkez, R, a0, a1):
    c = np.asarray(merkez, float)
    return lambda t: c[None, :] + R * np.stack(
        [np.cos(a0 + np.asarray(t) * (a1 - a0)),
         np.sin(a0 + np.asarray(t) * (a1 - a0))], axis=1)


def _kutupsal(r, a):
    return np.array([r * math.cos(a), r * math.sin(a)])


@dataclass
class _Blok2B:
    """alt: v = 0 (u: 0→1), ust: v = 1 (u: 0→1), sol: u = 0 (v: 0→1),
    sag: u = 1 (v: 0→1). ``etiket``: 'u0','u1','v0','v1' → grup adı | None
    (iç yüz). ``tip``: z yüzü etiketi seçimi için blok türü."""
    ad: str
    tip: str
    alt: Callable
    ust: Callable
    sol: Callable
    sag: Callable
    nu: int
    nv: int
    etiket: dict
    orta_u: bool = False    # u = 1/2 çizgisi θ = 0 orta düzleminde mi

    def esle(self, u, v):
        P00 = self.alt(np.array([0.0]))[0]
        P10 = self.alt(np.array([1.0]))[0]
        P01 = self.ust(np.array([0.0]))[0]
        P11 = self.ust(np.array([1.0]))[0]
        u = np.asarray(u, float)
        v = np.asarray(v, float)
        uu, vv = u[:, None], v[:, None]
        return ((1 - vv) * self.alt(u) + vv * self.ust(u)
                + (1 - uu) * self.sol(v) + uu * self.sag(v)
                - ((1 - uu) * (1 - vv) * P00 + uu * (1 - vv) * P10
                   + (1 - uu) * vv * P01 + uu * vv * P11))

    def kose_denetimi(self, tol):
        e = [(self.alt, 0.0, self.sol, 0.0), (self.alt, 1.0, self.sag, 0.0),
             (self.ust, 0.0, self.sol, 1.0), (self.ust, 1.0, self.sag, 1.0)]
        for c1, t1, c2, t2 in e:
            a = c1(np.array([t1]))[0]
            b = c2(np.array([t2]))[0]
            if np.linalg.norm(a - b) > tol:
                raise BlockMeshError(f'{self.ad}: blok köşeleri kapanmıyor '
                                     f'({np.linalg.norm(a - b):.3e} m)')


def _etiketle(blok: _Blok2B, **degis):
    et = dict(blok.etiket)
    et.update(degis)
    return _Blok2B(blok.ad, blok.tip, blok.alt, blok.ust, blok.sol, blok.sag,
                   blok.nu, blok.nv, et, blok.orta_u)


def _dondur2(blok: _Blok2B, aci, etiket_degis=None):
    """Bloğu eksen etrafında ``aci`` döndürür (tam halka kopyaları)."""
    c, s = math.cos(aci), math.sin(aci)
    R = np.array([[c, -s], [s, c]])

    def sar(f):
        return lambda t: f(t) @ R.T
    et = dict(blok.etiket)
    if etiket_degis:
        et = {k: etiket_degis.get(v, v) for k, v in et.items()}
    return _Blok2B(blok.ad, blok.tip, sar(blok.alt), sar(blok.ust),
                   sar(blok.sol), sar(blok.sag), blok.nu, blok.nv, et,
                   blok.orta_u)


# ---------------------------------------------------------------------------
# 2B yerleşimler
# ---------------------------------------------------------------------------
def _halka_bloklari(C, r_ic, r_dis, nq, n_r, v0_etiket, tip, onek):
    """C merkezli halka (r_ic → r_dis), dört çeyrek [φ_k, φ_k + 90°],
    φ_k = −45° + k·90°. u φ yönünde, v dışa."""
    bloklar = []
    for k in range(4):
        a0 = math.radians(-45.0 + 90.0 * k)
        a1 = a0 + math.pi / 2.0
        bloklar.append(_Blok2B(
            f'{onek}{k}', tip, _yay(C, r_ic, a0, a1), _yay(C, r_dis, a0, a1),
            _dogru(C + _kutupsal(r_ic, a0), C + _kutupsal(r_dis, a0)),
            _dogru(C + _kutupsal(r_ic, a1), C + _kutupsal(r_dis, a1)),
            nq, n_r, {'v0': v0_etiket, 'v1': None, 'u0': None, 'u1': None},
            orta_u=(k in (0, 2))))
    return bloklar


def _delikli_sektor(r_in, r_out, span, r_c, r_hole, r_ring, nq, n_ring,
                    n_rad, ic_etiket, dis_etiket, sym=('SYM_A', 'SYM_B')):
    """Halka sektörü θ ∈ [−Δ/2, Δ/2] + (r_c, 0) merkezli delik: 4 halka
    bloğu (delik → r_ring) + 4 dış blok (halka → sektör kenarları)."""
    C = np.array([r_c, 0.0])
    h = span / 2.0
    A = _kutupsal(r_in, -h)
    B = _kutupsal(r_out, -h)
    Cc = _kutupsal(r_out, h)
    D = _kutupsal(r_in, h)

    def Q(fi):
        return C + _kutupsal(r_ring, math.radians(fi))
    bloklar = _halka_bloklari(C, r_hole, r_ring, nq, n_ring, 'HOLE', 'ring',
                              'halka')
    dis = [
        ('dis', -45.0, 45.0, _yay((0, 0), r_out, -h, h), B, Cc, dis_etiket,
         True),
        ('symb', 45.0, 135.0, _dogru(Cc, D), Cc, D, sym[1], False),
        ('ic', 135.0, 225.0, _yay((0, 0), r_in, h, -h), D, A, ic_etiket,
         True),
        ('syma', 225.0, 315.0, _dogru(A, B), A, B, sym[0], False),
    ]
    for ad, f0, f1, ust, K0, K1, et, orta in dis:
        bloklar.append(_Blok2B(
            ad, 'outer', _yay(C, r_ring, math.radians(f0), math.radians(f1)),
            ust, _dogru(Q(f0), K0), _dogru(Q(f1), K1), nq, n_rad,
            {'v0': None, 'v1': et, 'u0': None, 'u1': None}, orta_u=orta))
    return bloklar


def _olcekli_jacobian(b: _Blok2B, n):
    """n × n hücreli bloğun en küçük köşe ölçekli Jacobian'ı; işaret bloğun
    kendi yönüne göredir (katlanan hücre negatif verir)."""
    t = np.linspace(0.0, 1.0, n + 1)
    U, V = np.meshgrid(t, t, indexing='ij')
    P = b.esle(U.ravel(), V.ravel()).reshape(n + 1, n + 1, 2)
    q = np.stack([P[:-1, :-1], P[1:, :-1], P[1:, 1:], P[:-1, 1:]], axis=2)
    a = np.roll(q, -1, axis=2) - q
    c = np.roll(q, 1, axis=2) - q
    boy = np.linalg.norm(a, axis=-1) * np.linalg.norm(c, axis=-1)
    if np.any(boy == 0.0):
        return -1.0
    j = (a[..., 0] * c[..., 1] - a[..., 1] * c[..., 0]) / boy
    return float((j if j.sum() > 0 else -j).min())


def _yerlesim_kalitesi(bloklar):
    return min(_olcekli_jacobian(b, n) for b in bloklar
               for n in _KALITE_IZGARALARI)


def _gozlu_sektor(r_in, r_out, span, r_c, r_hole, r_ring, nq, n_ring, n_rad,
                  ic_etiket, dis_etiket, sym=('SYM_A', 'SYM_B')):
    """Cıvata çevresi kareye yakın bir göz, çevresi düz halka dilimleri.

    ``_delikli_sektor`` deliği doğrudan sektörün dört köşesine bağlar; sık
    cıvatada (uzun ince dilim), seyrek cıvatada (yayvan dilim) ve dar kenar
    payında yan bloklar oturma halkasının üstünden geçip katlanır. Burada
    göz halkanın çevresinde kalır: yarım boyu her yönde ``GOZ_ORANI`` ×
    oturma yarıçapı ya da (daha azsa) komşu dilime / kenara kalan yer; geri
    kalan yer en çok sekiz düz dilimle dolar. Gözde halka dışına daima 2
    hücre konur."""
    w = r_c * math.sin(span / 2.0)
    c = min(w, GOZ_ORANI * r_ring)

    def yarim(pay):          # göz payın beşte birinden ince artık bırakmaz
        return pay if pay - c < 0.2 * c else c
    ct = yarim(w)
    r1, r2 = r_c - yarim(r_c - r_in), r_c + yarim(r_out - r_c)
    hc, h = math.asin(ct / r_c) if ct < w else span / 2.0, span / 2.0
    ic, dis, yan = r1 > r_in, r2 < r_out, ct < w
    bl = _delikli_sektor(r1, r2, 2.0 * hc, r_c, r_hole, r_ring, nq, n_ring,
                         2, None if ic else ic_etiket,
                         None if dis else dis_etiket,
                         (None, None) if yan else sym)
    satir = [(r1, r2, nq, None if ic else ic_etiket,
              None if dis else dis_etiket, False)]
    if ic:
        satir.append((r_in, r1, n_rad, ic_etiket, None, True))
    if dis:
        satir.append((r2, r_out, n_rad, None, dis_etiket, True))
    sutun = [(-hc, hc, True, (None, None) if yan else sym)]
    if yan:
        sutun += [(-h, -hc, False, (sym[0], None)),
                  (hc, h, False, (None, sym[1]))]
    for ra, rb, nv, ea, eb, orta_satir in satir:
        for a0, a1, orta, (e0, e1) in sutun:
            if orta and not orta_satir:
                continue                         # gözün kendisi
            bl.append(_Blok2B(
                'dilim', 'outer', _yay((0, 0), ra, a0, a1),
                _yay((0, 0), rb, a0, a1),
                _dogru(_kutupsal(ra, a0), _kutupsal(rb, a0)),
                _dogru(_kutupsal(ra, a1), _kutupsal(rb, a1)), nq, nv,
                {'v0': ea, 'v1': eb, 'u0': e0, 'u1': e1}, orta_u=orta))
    return bl


def _pasta(R, span, n, rho_m, rho_g, sym=('SYM_A', 'SYM_B'),
           yay_etiket='OUTER'):
    """Eksenden R'ye pasta dilimi θ ∈ [−Δ/2, Δ/2]: 3 dörtgen (çekirdek +
    iki yay bloğu); yay ortası θ = 0. Bütün kenarlar n hücre."""
    h = span / 2.0
    O = np.zeros(2)
    MA = _kutupsal(rho_m, -h)
    MB = _kutupsal(rho_m, h)
    G = _kutupsal(rho_g, 0.0)
    A = _kutupsal(R, -h)
    B = _kutupsal(R, h)
    M = _kutupsal(R, 0.0)
    return [
        _Blok2B('cekirdek', 'core', _dogru(O, MA), _dogru(MB, G),
                _dogru(O, MB), _dogru(MA, G), n, n,
                {'v0': sym[0], 'u0': sym[1], 'v1': None, 'u1': None}),
        _Blok2B('yay_a', 'core', _dogru(MA, A), _dogru(G, M), _dogru(MA, G),
                _yay((0, 0), R, -h, 0.0), n, n,
                {'v0': sym[0], 'u1': yay_etiket, 'v1': None, 'u0': None}),
        _Blok2B('yay_b', 'core', _dogru(MB, G), _yay((0, 0), R, h, 0.0),
                _dogru(MB, B), _dogru(G, M), n, n,
                {'u0': sym[1], 'v1': yay_etiket, 'v0': None, 'u1': None}),
    ]


def _disk_bloklari(C, r_s, nq, n_core, rho):
    """C merkezli dolu daire (r_s): kare çekirdek (köşeler ρ·r_s, φ = 45° +
    k·90°) + 4 halka bloğu (kare kenarı → yay)."""
    def S(fi):
        return C + _kutupsal(rho * r_s, math.radians(fi))
    kare = _Blok2B('kare', 'disc', _dogru(S(225), S(315)),
                   _dogru(S(135), S(45)), _dogru(S(225), S(135)),
                   _dogru(S(315), S(45)), nq, nq,
                   {'u0': None, 'u1': None, 'v0': None, 'v1': None},
                   orta_u=False)
    bloklar = [kare]
    for k in range(4):
        f0 = -45.0 + 90.0 * k
        f1 = f0 + 90.0
        bloklar.append(_Blok2B(
            f'disk{k}', 'disc', _dogru(S(f0), S(f1)),
            _yay(C, r_s, math.radians(f0), math.radians(f1)),
            _dogru(S(f0), C + _kutupsal(r_s, math.radians(f0))),
            _dogru(S(f1), C + _kutupsal(r_s, math.radians(f1))),
            nq, n_core, {'v1': 'SHANK', 'v0': None, 'u0': None, 'u1': None},
            orta_u=(k in (0, 2))))
    return bloklar


# ---------------------------------------------------------------------------
# 3B: blok → tet10, gövde birleştirme
# ---------------------------------------------------------------------------
_YAN = {'u0': (0, 0), 'u1': (0, 1), 'v0': (1, 0), 'v1': (1, 1),
        'w0': (2, 0), 'w1': (2, 1)}


def _blok3b(b: _Blok2B, z0, z1, nz, z_etiket):
    n = (b.nu, b.nv, nz)
    Idx, E, V = kuhn_grid(b.nu, b.nv, nz, kuhn='mirror')
    xy = b.esle(Idx[:, 0] / (2.0 * b.nu), Idx[:, 1] / (2.0 * b.nv))
    z = z0 + Idx[:, 2] * ((z1 - z0) / (2.0 * nz))
    X = np.column_stack([xy, z])
    P = X[E[:, :4]]
    vol = np.einsum('ij,ij->i', np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]),
                    P[:, 3] - P[:, 0])
    if np.any(vol > 0) and np.any(vol < 0):
        raise BlockMeshError(f'{b.ad}: blok katlanmış (karışık işaretli tet '
                             'hacmi) — geometri bu ağ yerleşimini taşımıyor')
    if np.any(vol == 0.0):
        raise BlockMeshError(f'{b.ad}: sıfır hacimli tet')
    if vol[0] < 0:
        E = E[:, _TAKAS]
        V = V[:, [0, 2, 1, 3], :]
    et = dict(b.etiket)
    et['w0'], et['w1'] = z_etiket
    yuzler, dugumler = {}, {}
    for yan, ad in et.items():
        if ad is None:
            continue
        eksen, taraf = _YAN[yan]
        deger = 0 if taraf == 0 else 2 * n[eksen]
        parca = []
        for f, kose in enumerate(TET_FACES):
            e = np.nonzero(np.all(V[:, list(kose), eksen] == deger,
                                  axis=1))[0]
            parca.append(np.stack([e, np.full_like(e, f)], axis=1))
        yuzler.setdefault(ad, []).append(np.concatenate(parca))
        dugumler.setdefault(ad, []).append(
            np.nonzero(Idx[:, eksen] == deger)[0])
    if b.orta_u:
        dugumler.setdefault('MID', []).append(
            np.nonzero(Idx[:, 0] == b.nu)[0])
    return X, E, yuzler, dugumler


def _govde(bloklar_z, max_nodes, ic=()):
    """``bloklar_z``: [(blok, z0, z1, nz, (w0_etiket, w1_etiket))]. Döner
    (X, E, gruplar{ad: (tür, ids)}, bilgi). ``ic``: İÇ yüz olan etiketler
    (ön yük kesiti); uyum denetiminde dış yüz sayılmaz."""
    Xs, Es, Ys, Ds, kim = [], [], [], [], []
    taban_d = taban_e = 0
    for i, (b, z0, z1, nz, ze) in enumerate(bloklar_z):
        X, E, Y, D = _blok3b(b, z0, z1, nz, ze)
        Xs.append(X)
        Es.append(E + taban_d)
        Ys.append({k: [y + [taban_e, 0] for y in v] for k, v in Y.items()})
        Ds.append({k: [d + taban_d for d in v] for k, v in D.items()})
        kim.append(np.full(X.shape[0], i))
        taban_d += X.shape[0]
        taban_e += E.shape[0]
    X = np.concatenate(Xs)
    E = np.concatenate(Es)
    kim = np.concatenate(kim)
    olcek = float(np.linalg.norm(X.max(axis=0) - X.min(axis=0))) or 1.0
    tol = BLOCK_MERGE_REL_TOL * olcek
    ciftler = np.array(sorted(cKDTree(X).query_pairs(tol)), dtype=np.int64)
    N0 = X.shape[0]
    if ciftler.size:
        if np.any(kim[ciftler[:, 0]] == kim[ciftler[:, 1]]):
            raise BlockMeshError('bir blokta iki düğüm çakışıyor (dejenere '
                                 'geometri)')
        G = coo_matrix((np.ones(len(ciftler)), (ciftler[:, 0], ciftler[:, 1])),
                       shape=(N0, N0))
        _, etiket = connected_components(G, directed=False)
    else:
        etiket = np.arange(N0)
    temsil = np.full(etiket.max() + 1, N0, dtype=np.int64)
    np.minimum.at(temsil, etiket, np.arange(N0))
    kalan = np.unique(temsil)
    yeni = -np.ones(N0, dtype=np.int64)
    yeni[kalan] = np.arange(kalan.size)
    harita = yeni[temsil[etiket]]
    X = X[kalan]
    E = harita[E]
    if X.shape[0] > max_nodes:
        raise MeshLimitError(f'blok ağı {X.shape[0]} düğüm (DOF '
                             f'{3 * X.shape[0]}) — tavan {max_nodes} düğüm; '
                             'kaba ağa SESSİZCE düşülmez')
    gruplar = {}
    adlar = set()
    for Y in Ys:
        adlar |= set(Y)
    for ad in sorted(adlar):
        f = np.concatenate([y for Y in Ys for y in Y.get(ad, [])])
        gruplar[ad] = ('face', f[np.lexsort((f[:, 1], f[:, 0]))])
    adlar = set()
    for D in Ds:
        adlar |= set(D)
    for ad in sorted(adlar):
        d = np.concatenate([x for D in Ds for x in D.get(ad, [])])
        gruplar['N_' + ad] = ('node', np.unique(harita[d]))
    _uyum_denetimi(E, {k: v for k, v in gruplar.items() if k not in ic})
    return X, E, gruplar, {'n_merged': int(N0 - X.shape[0]),
                           'merge_tol_m': tol}


def _yuz_anahtar(E, ef):
    k = np.array(TET_FACES)[ef[:, 1]]
    return np.sort(E[ef[:, 0][:, None], k], axis=1)


def _uyum_denetimi(E, gruplar):
    ef = np.stack([np.repeat(np.arange(E.shape[0]), 4),
                   np.tile(np.arange(4), E.shape[0])], axis=1)
    F = _yuz_anahtar(E, ef)
    u, c = np.unique(F, axis=0, return_counts=True)
    if c.max() > 2:
        raise BlockMeshError('üç ya da daha çok tet aynı yüzü paylaşıyor '
                             '(çakışan bloklar)')
    sinir = {tuple(r) for r in u[c == 1]}
    etiketli = set()
    for ad, (tur, ids) in gruplar.items():
        if tur == 'face':
            etiketli |= {tuple(r) for r in _yuz_anahtar(E, ids)}
    if sinir != etiketli:
        raise BlockMeshError(
            f'blok ara yüzü uyumsuz: {len(sinir - etiketli)} etiketsiz sınır '
            f'yüzü, {len(etiketli - sinir)} etiketli iç yüz (köşegen ya da '
            'düğüm dağılımı eşleşmiyor)')


def _birlestir(govdeler, generator, params, info):
    """Gövdeleri (düğüm paylaşmadan) tek ağa koyar; gruplar önekli."""
    Xs, Es, gr = [], [], {}
    taban_d = taban_e = 0
    govde_bilgi = {}
    for onek, (X, E, g, bilgi) in govdeler:
        Xs.append(X)
        Es.append(E + taban_d)
        for ad, (tur, ids) in g.items():
            ids = np.asarray(ids)
            if tur == 'node':
                ids = ids + taban_d
            else:
                ids = ids + np.array([taban_e, 0])
            gr[f'{onek}{ad}'] = (tur, ids)
        gr[f'{onek}ALL'] = ('element', np.arange(E.shape[0]) + taban_e)
        govde_bilgi[onek.rstrip('_')] = {'n_nodes': int(X.shape[0]),
                                         'n_elems': int(E.shape[0]), **bilgi}
        taban_d += X.shape[0]
        taban_e += E.shape[0]
    X = np.concatenate(Xs)
    E = np.concatenate(Es)
    gr['ALL'] = ('element', np.arange(E.shape[0]))
    info = dict(info)
    info.update({'n_nodes': int(X.shape[0]), 'n_elems': int(E.shape[0]),
                 'n_dof': 3 * int(X.shape[0]), 'bodies': govde_bilgi})
    return Tet10Mesh(nodes=X, elems=E, groups=gr, generator=generator,
                     params=params, info=info)


# ---------------------------------------------------------------------------
# Girdi kapıları
# ---------------------------------------------------------------------------
def _poz(x, ad):
    if isinstance(x, bool) or not isinstance(x, numbers.Real) or \
            not math.isfinite(float(x)) or not float(x) > 0.0:
        raise BlockMeshError(f'{ad} > 0 sonlu olmalı: {x!r}')
    return float(x)


def _cift(x, ad):
    if isinstance(x, bool) or not isinstance(x, numbers.Integral) or \
            x < 2 or x % 2:
        raise BlockMeshError(f'{ad} ≥ 2 ÇİFT tamsayı olmalı (aynalı Kuhn '
                             f'blok uyumu): {x!r}')
    return int(x)


def _tavan(max_nodes):
    if max_nodes is None:
        return _varsayilan_tavan()
    if isinstance(max_nodes, bool) or not isinstance(
            max_nodes, numbers.Integral) or max_nodes < 1:
        raise BlockMeshError('max_nodes ≥ 1 tamsayı olmalı')
    return int(max_nodes)


@dataclass(frozen=True)
class FlangeGeometry:
    """Cıvatalı flanş bağlantısı ölçüleri [m] (hepsi ZORUNLU; varsayılan yok).

    ``n_bolts`` N_b; sektör açısı 2π/N_b. ``bolt_circle_radius`` r_b;
    ``bolt_diameter`` d (gövde, nominal); ``hole_diameter`` d_h (geçiş
    deliği); ``bearing_diameter`` d_w (baş/somun oturma yüzü dış çapı);
    ``inner_radius`` / ``outer_radius`` flanş iç/dış yarıçapı;
    ``thickness_1`` / ``thickness_2`` iki flanşın kalınlığı;
    ``head_height`` / ``nut_height`` baş ve somun yüksekliği.
    ``sources``: alan → künye (plan alanı, standart tablo, doğrulama girdisi).
    """
    n_bolts: int
    bolt_circle_radius: float
    bolt_diameter: float
    hole_diameter: float
    bearing_diameter: float
    inner_radius: float
    outer_radius: float
    thickness_1: float
    thickness_2: float
    head_height: float
    nut_height: float
    sources: tuple = ()

    def __post_init__(self):
        if isinstance(self.n_bolts, bool) or not isinstance(
                self.n_bolts, numbers.Integral) or self.n_bolts < 3:
            raise BlockMeshError(f'n_bolts ≥ 3 tamsayı olmalı: {self.n_bolts!r}')
        for ad in ('bolt_circle_radius', 'bolt_diameter', 'hole_diameter',
                   'bearing_diameter', 'inner_radius', 'outer_radius',
                   'thickness_1', 'thickness_2', 'head_height', 'nut_height'):
            object.__setattr__(self, ad, _poz(getattr(self, ad), ad))
        if not self.bolt_diameter < self.hole_diameter < self.bearing_diameter:
            raise BlockMeshError('d < d_h < d_w olmalı (gövde deliğe girer, '
                                 'baş deliği örter)')
        rw = self.bearing_diameter / 2.0
        rb = self.bolt_circle_radius
        if not self.inner_radius < rb - rw or not rb + rw < self.outer_radius:
            raise BlockMeshError('oturma halkası flanşın içinde kalmalı: '
                                 'r_i < r_b − d_w/2 ve r_b + d_w/2 < r_o')
        if not rw < rb * math.sin(math.pi / self.n_bolts):
            raise BlockMeshError('oturma halkası sektöre sığmıyor: d_w/2 < '
                                 'r_b·sin(π/N_b) olmalı (komşu cıvatalar '
                                 'çakışır)')

    @property
    def span(self):
        return 2.0 * math.pi / self.n_bolts


@dataclass(frozen=True)
class PlateGeometry:
    """Ankastre enjektör plakası [m]: yarıçap a (= kamara deliği), kalınlık
    t, delik devresi (n_holes, hole_diameter, ring_radius) ya da deliksiz
    (n_holes = 0). ``sources``: alan → künye."""
    radius: float
    thickness: float
    n_holes: int = 0
    hole_diameter: Optional[float] = None
    ring_radius: Optional[float] = None
    sources: tuple = ()

    def __post_init__(self):
        object.__setattr__(self, 'radius', _poz(self.radius, 'radius'))
        object.__setattr__(self, 'thickness', _poz(self.thickness,
                                                   'thickness'))
        n = self.n_holes
        if isinstance(n, bool) or not isinstance(n, numbers.Integral) or \
                n < 0 or n in (1, 2):
            raise BlockMeshError('n_holes 0 ya da ≥ 3 tamsayı olmalı (sektör '
                                 '2π/n)')
        if n:
            dh = _poz(self.hole_diameter, 'hole_diameter')
            rr = _poz(self.ring_radius, 'ring_radius')
            r_halka = RING_RADIUS_FACTOR * dh / 2.0
            if not (rr - r_halka > 0.0 and rr + r_halka < self.radius
                    and r_halka < rr * math.sin(math.pi / n)):
                raise BlockMeshError(
                    'delik çevresi ağ halkası (RING_RADIUS_FACTOR × d/2) '
                    'plakaya/sektöre sığmıyor; bu delik planı bu yerleşimle '
                    'ağlanamaz')
            object.__setattr__(self, 'hole_diameter', dh)
            object.__setattr__(self, 'ring_radius', rr)


# ---------------------------------------------------------------------------
# Flanş + cıvata sektörü
# ---------------------------------------------------------------------------
def _flans_bloklari(g: FlangeGeometry, nq, n_ring, n_rad, tam_halka=False):
    """Yerleşim yalnız ölçülerden seçilir: doğrudan yerleşimin 2B kalitesi
    ``MIN_QUAD_SCALED_JACOBIAN`` altındaysa ve gözlü yerleşim daha iyiyse o
    kullanılır. Katlanan blok ``_blok3b``de adıyla reddedilir."""
    olcu = (g.inner_radius, g.outer_radius, g.span, g.bolt_circle_radius,
            g.hole_diameter / 2.0, g.bearing_diameter / 2.0, nq, n_ring,
            n_rad, 'INNER', 'OUTER')
    bl = _delikli_sektor(*olcu)
    kalite = _yerlesim_kalitesi(bl)
    if kalite < MIN_QUAD_SCALED_JACOBIAN:
        gozlu = _gozlu_sektor(*olcu)
        if _yerlesim_kalitesi(gozlu) > kalite:
            bl = gozlu
    if not tam_halka:
        return bl
    tum = []
    for k in range(g.n_bolts):
        tum += [_dondur2(b, k * g.span, {'SYM_A': None, 'SYM_B': None})
                for b in bl]
    return tum


def flange_arc_cells(geom: FlangeGeometry, n_ring=2, n_rad=2):
    """Çeyrek yay başına gereken en az (çift) hücre sayısı.

    Oturma halkasıyla komşu dilim arasındaki boşluk darsa kaba yayın
    kabarıklığı (r(1 − cos δ/2)) hücreden kalın olur ve karesel eleman
    tersine döner. Burada kesit tek katlı ağlanıp tet10'un kendi Jacobian
    kapısı (``check_jacobians``) okunur; 24 × M8, ⌀137 mm dizilişte 4 çıkar."""
    from hrma.fea3d.elements_tet10 import (NonPositiveJacobianError,
                                           check_jacobians)
    z = geom.bearing_diameter / 4.0
    for nq in ARC_CELL_LADDER:
        try:
            for b in _flans_bloklari(geom, nq, n_ring, n_rad):
                X, E, _, _ = _blok3b(b, 0.0, z, 2, (None, None))
                check_jacobians(X[E])
        except NonPositiveJacobianError:
            continue
        return nq
    raise BlockMeshError('oturma halkasıyla komşu cıvata dilimi arasındaki '
                         f'boşluk çok dar: çeyrek yayda {ARC_CELL_LADDER[-1]} '
                         'hücreyle de eleman tersine dönüyor')


def _flans_z(bl, z0, z1, nz, alt, ust):
    """Halka blokları (tip 'ring') alt/üst yüzde oturma etiketi alır."""
    out = []
    for b in bl:
        a = alt if not isinstance(alt, dict) else alt.get(b.tip, alt['*'])
        u = ust if not isinstance(ust, dict) else ust.get(b.tip, ust['*'])
        out.append((b, z0, z1, nz, (a, u)))
    return out


def flange_bolt_sector(geom: FlangeGeometry, nq=4, n_ring=2, n_rad=4,
                       n_core=2, n_gap=2, nz_flange=2, nz_head=2,
                       max_nodes=None) -> Tet10Mesh:
    """1 cıvata sektörü (360°/N_b): iki flanş + cıvata (gövde, baş, somun).

    Eksen z (motor ekseni); flanş 1 z ∈ [0, t1], flanş 2 z ∈ [t1, t1 + t2];
    somun z ∈ [−m, 0], baş z ∈ [t1 + t2, t1 + t2 + k]. Cıvata ekseni
    (r_b, 0). Gövdeler düğüm PAYLAŞMAZ (bağlar modelde). Hücre sayıları
    ÇİFT olmalı. Ön yük kesiti ``BOLT_PT_SECTION``: gövde kesitinin z = t1
    düzlemi (flanş ara yüzü), A yanı alttaki elemanlar.
    """
    if not isinstance(geom, FlangeGeometry):
        raise BlockMeshError('geom bir FlangeGeometry olmalı')
    nq, n_ring, n_rad = (_cift(nq, 'nq'), _cift(n_ring, 'n_ring'),
                         _cift(n_rad, 'n_rad'))
    n_core, n_gap = _cift(n_core, 'n_core'), _cift(n_gap, 'n_gap')
    nzf, nzh = _cift(nz_flange, 'nz_flange'), _cift(nz_head, 'nz_head')
    tavan = _tavan(max_nodes)
    t1, t2 = geom.thickness_1, geom.thickness_2
    bl = _flans_bloklari(geom, nq, n_ring, n_rad)
    fl1 = _govde(_flans_z(bl, 0.0, t1, nzf, {'ring': 'NUT_SEAT', '*': 'Z0'},
                          'MATE'), tavan)
    fl2 = _govde(_flans_z(bl, t1, t1 + t2, nzf, 'MATE',
                          {'ring': 'HEAD_SEAT', '*': 'Z1'}), tavan)
    C = np.array([geom.bolt_circle_radius, 0.0])
    rs, rh, rw = (geom.bolt_diameter / 2.0, geom.hole_diameter / 2.0,
                  geom.bearing_diameter / 2.0)
    disk = _disk_bloklari(C, rs, nq, n_core, CORE_FRACTION)
    ic_halka = _halka_bloklari(C, rs, rh, nq, n_gap, None, 'annulus_in', 'ai')
    dis_halka = _halka_bloklari(C, rh, rw, nq, n_ring, None, 'annulus_bear',
                                'ab')
    for b in dis_halka:              # dış çevre: başın/somunun yan yüzü
        b.etiket['v1'] = 'SIDE'
    # baş/somun bölgesinde gövde yüzü (r = r_s) İÇ yüzdür (halkaya bağlı)
    disk_ic = [_etiketle(b, v1=None) for b in disk]
    zm, zh = -geom.nut_height, t1 + t2 + geom.head_height
    parca = []
    # somun bölgesi (disk + iki halka): alt yüz NUT_END, üst yüz: disk iç,
    # iç halka serbest (deliğin altı), dış halka NUT_BEAR (flanş 1 altına)
    for b in disk_ic:
        parca.append((b, zm, 0.0, nzh, ('NUT_END', None)))
    for b in ic_halka:
        parca.append((b, zm, 0.0, nzh, ('NUT_END', 'NUT_FREE')))
    for b in dis_halka:
        parca.append((b, zm, 0.0, nzh, ('NUT_END', 'NUT_BEAR')))
    # gövde: flanş 1 boyu + flanş 2 boyu (ara yüz z = t1 ızgara düzlemi)
    for b in disk:
        parca.append((b, 0.0, t1, nzf, (None, 'PT_SECTION')))
        parca.append((b, t1, t1 + t2, nzf, (None, None)))
    # baş bölgesi
    for b in disk_ic:
        parca.append((b, t1 + t2, zh, nzh, (None, 'HEAD_END')))
    for b in ic_halka:
        parca.append((b, t1 + t2, zh, nzh, ('HEAD_FREE', 'HEAD_END')))
    for b in dis_halka:
        parca.append((b, t1 + t2, zh, nzh, ('HEAD_BEAR', 'HEAD_END')))
    civata = _govde(parca, tavan, ic=('PT_SECTION', 'N_PT_SECTION'))
    params = _geom_params(geom)
    params.update({'nq': nq, 'n_ring': n_ring, 'n_rad': n_rad,
                   'n_core': n_core, 'n_gap': n_gap, 'nz_flange': nzf,
                   'nz_head': nzh, 'kuhn': 'mirror',
                   'core_fraction': CORE_FRACTION})
    info = {'span_rad': geom.span, 'layout': 'flange_bolt_sector',
            'declared': [
                'nut modelled as one body with the bolt (thread contact not '
                'modelled)',
                'bolt shank does not touch the hole wall (clearance; no '
                'contact pairs there)',
                'head/nut bearing ring tied to the flange (Equation tie); '
                'flange-to-flange face uses one-sided gap pairs']}
    total = sum(x[0].shape[0] for x in (fl1, fl2, civata))
    if total > tavan:
        raise MeshLimitError(f'flanş sektörü {total} düğüm (DOF {3 * total})'
                             f' — tavan {tavan} düğüm')
    return _birlestir((('FL1_', fl1), ('FL2_', fl2), ('BOLT_', civata)),
                      GENERATOR_FLANGE_SECTOR, params, info)


def _geom_params(geom):
    p = {k: getattr(geom, k) for k in (
        'n_bolts', 'bolt_circle_radius', 'bolt_diameter', 'hole_diameter',
        'bearing_diameter', 'inner_radius', 'outer_radius', 'thickness_1',
        'thickness_2', 'head_height', 'nut_height')}
    p['sources'] = [list(x) for x in geom.sources]
    return p


def flange_ring(geom: FlangeGeometry, nq=4, n_ring=2, n_rad=4, nz_flange=2,
                which=1, max_nodes=None, full=True) -> Tet10Mesh:
    """Tek flanşın (cıvatasız) sektörü ya da TAM halkası — V4 (sektör ⟷ tam
    halka) için. Tam halka sektör bloklarının N_b döndürülmüş kopyasıdır
    (aynı düğüm konumları; dikişte birleşir)."""
    if not isinstance(geom, FlangeGeometry):
        raise BlockMeshError('geom bir FlangeGeometry olmalı')
    nq, n_ring, n_rad = (_cift(nq, 'nq'), _cift(n_ring, 'n_ring'),
                         _cift(n_rad, 'n_rad'))
    nzf = _cift(nz_flange, 'nz_flange')
    tavan = _tavan(max_nodes)
    if which not in (1, 2):
        raise BlockMeshError('which 1 ya da 2')
    z0 = 0.0 if which == 1 else geom.thickness_1
    t = geom.thickness_1 if which == 1 else geom.thickness_2
    bl = _flans_bloklari(geom, nq, n_ring, n_rad, tam_halka=full)
    alt = {'ring': 'NUT_SEAT', '*': 'Z0'} if which == 1 else 'MATE'
    ust = 'MATE' if which == 1 else {'ring': 'HEAD_SEAT', '*': 'Z1'}
    fl = _govde(_flans_z(bl, z0, z0 + t, nzf, alt, ust), tavan)
    params = _geom_params(geom)
    params.update({'nq': nq, 'n_ring': n_ring, 'n_rad': n_rad,
                   'nz_flange': nzf, 'which': which, 'full_ring': bool(full),
                   'kuhn': 'mirror'})
    return _birlestir(((f'FL{which}_', fl),), GENERATOR_FLANGE_RING, params,
                      {'span_rad': geom.span, 'layout': 'flange_ring'})


def flange_sector_model(mesh: Tet10Mesh, flange_material, bolt_material,
                        preload_force=None, bcs=(), loads=(), step_loads=(),
                        plan_signature=None):
    """``flange_bolt_sector`` ağından model İSKELETİ (``Model3D``).

    Kurulanlar (kinematik bağlar; sayı üretmez):
    * iki flanşta çevrimsel simetri (SYM_A → SYM_B, R(2π/N_b), eksen z);
    * flanşların θ = 0 orta düzleminde ayna (eksen dönmesi; yük θ = 0'a
      göre simetrik olmalı — bu sektörde öyle);
    * flanş ⟷ flanş ``MATE`` yüzünde tek yönlü aralık çiftleri (g0 = 0,
      n = +z, KESİN Signorini; F1b-2);
    * cıvata başı ⟷ flanş 2, somun ⟷ flanş 1 oturma halkası bağı
      (``Equation``, kalem 2);
    * ``preload_force`` [N] verilirse cıvata gövdesinde ön yük kesiti
      (``Pretension``, kuvvet kipi). Verilmezse cıvata YÜKLENMEZ ve
      ``declared``'a yazılır (B1 §2.1 "sahte veri").
    Malzemeler ``Material3D`` olarak ÇAĞIRANDAN gelir (varsayılan yok).
    ``bcs`` / ``loads`` / ``step_loads`` çağıranın (ör. destek ve basınç).
    Dönüş ``(model, declared)``.
    """
    from hrma.fea3d.constraints3d import (cyclic_pairs_by_geometry,
                                          tie_equation, tie_pairs_by_geometry)
    from hrma.fea3d.model import (CyclicSymmetry, GapPairs, Group,
                                  Material3D, MirrorSymmetry, Model3D,
                                  ModelInputs, ModelMeta, Pretension, Step)
    if mesh.generator != GENERATOR_FLANGE_SECTOR:
        raise BlockMeshError('model iskeleti flange_bolt_sector ağı ister')
    for ad, m in (('flange_material', flange_material),
                  ('bolt_material', bolt_material)):
        if not isinstance(m, Material3D):
            raise BlockMeshError(f'{ad} bir Material3D olmalı (varsayılan '
                                 'malzeme yok)')
    X = mesh.nodes
    G = mesh.groups

    def ids(ad):
        return np.asarray(G[ad][1])
    n_b = int(mesh.params['n_bolts'])
    eksen_n, eksen_y = (0.0, 0.0, 0.0), (0.0, 0.0, 1.0)
    mpcs = []
    for f in ('FL1', 'FL2'):
        ciftler = cyclic_pairs_by_geometry(X, ids(f'{f}_N_SYM_A'),
                                           ids(f'{f}_N_SYM_B'), n_b, eksen_n,
                                           eksen_y)
        mpcs.append(CyclicSymmetry(f'{f.lower()}_cevrimsel', ciftler, n_b,
                                   eksen_n, eksen_y))
        mpcs.append(MirrorSymmetry(f'{f.lower()}_orta', f'{f}_N_MID',
                                   eksen_n, (0.0, 1.0, 0.0)))
    mpcs.append(tie_equation('bas_bagi', tie_pairs_by_geometry(
        X, ids('BOLT_N_HEAD_BEAR'), ids('FL2_N_HEAD_SEAT'))))
    mpcs.append(tie_equation('somun_bagi', tie_pairs_by_geometry(
        X, ids('BOLT_N_NUT_BEAR'), ids('FL1_N_NUT_SEAT'))))
    declared = list(mesh.info.get('declared', ()))
    if preload_force is None:
        declared.append('bolt not preloaded: no preload input (the bolt is '
                        'modelled and tied, but carries no preload)')
    else:
        mpcs.append(Pretension('on_yuk', 'BOLT_PT_SECTION', 'force',
                               preload_force))
    # Dikiş: SYM_B düğümleri çevrimsel kısıtla SYM_A'nın döndürülmüşüdür
    # (aynı fiziksel düğüm). Aralık çifti iki kopyada da kurulursa satırlar
    # doğrusal bağımlı olur ve dikişteki temas kuvveti iki kez sayılır
    # (ölçüldü: ContactError 'temas kuvveti belirsiz'); çift yalnız SYM_A
    # kopyasında kurulur.
    mate1 = np.setdiff1d(ids('FL1_N_MATE'), ids('FL1_N_SYM_B'))
    mate2 = np.setdiff1d(ids('FL2_N_MATE'), ids('FL2_N_SYM_B'))
    gaps = (GapPairs('ara_yuz', tie_pairs_by_geometry(X, mate1, mate2),
                     (0.0, 0.0, 1.0), 0.0),)
    model = Model3D(
        nodes=X, elements=mesh.elems, element_type='tet10',
        groups={k: Group(*v) for k, v in G.items()},
        materials={'flans': flange_material, 'civata': bolt_material},
        sections={'FL1_ALL': 'flans', 'FL2_ALL': 'flans',
                  'BOLT_ALL': 'civata'},
        bcs=tuple(bcs), loads=tuple(loads), mpcs=tuple(mpcs), gaps=gaps,
        steps=(Step('on_yuk', 'static', tuple(step_loads),
                    ('displacement', 'stress', 'reaction'),
                    active_gaps=True),),
        meta=ModelMeta(plan_signature, None, None),
        inputs=ModelInputs(None), mesh_generator=mesh.generator,
        mesh_params=mesh.params)
    return model, declared


# ---------------------------------------------------------------------------
# Enjektör plakası
# ---------------------------------------------------------------------------
def injector_plate_sector(geom: PlateGeometry, n=4, nq=None, n_ring=2,
                          n_rad=4, nz=2, span=None, plan_signature=None,
                          max_nodes=None) -> Tet10Mesh:
    """Ankastre plaka sektörü: deliksizse pasta dilimi (``span``, varsayılan
    90°: çeyrek, ayna BC'li); delikliyse 2π/n_holes sektör, delik θ = 0'da
    halka yarıçapında (pasta çekirdeği + delikli sektör). Eksen z: plaka
    z ∈ [0, t]; ``Z0`` plan ``MATING_H02`` (kapak yüzü), ``Z1`` plan
    ``INNER_PRESSURE`` (kamara yüzü)."""
    if not isinstance(geom, PlateGeometry):
        raise BlockMeshError('geom bir PlateGeometry olmalı')
    n = _cift(n, 'n')
    nz = _cift(nz, 'nz')
    tavan = _tavan(max_nodes)
    a, t = geom.radius, geom.thickness
    if geom.n_holes == 0:
        sp = math.pi / 2.0 if span is None else _poz(span, 'span')
        if not sp <= math.pi / 2.0 + 1e-15:
            raise BlockMeshError('deliksiz pasta dilimi ≤ 90° olmalı')
        bl = _pasta(a, sp, n, CORE_FRACTION * a, CORE_FRACTION * a)
        layout = 'plate_pie'
    else:
        if span is not None:
            raise BlockMeshError('delikli plakada sektör 2π/n_holes; span '
                                 'verilmez')
        sp = 2.0 * math.pi / geom.n_holes
        nq = 2 * n if nq is None else _cift(nq, 'nq')
        if nq != 2 * n:
            raise BlockMeshError('nq = 2n olmalı (pasta yayı iki blokta n '
                                 'hücre)')
        n_ring, n_rad = _cift(n_ring, 'n_ring'), _cift(n_rad, 'n_rad')
        rh = geom.hole_diameter / 2.0
        rr = RING_RADIUS_FACTOR * rh
        r1 = CORE_FRACTION * (geom.ring_radius - rr)
        bl = _pasta(r1, sp, n, CORE_FRACTION * r1, CORE_FRACTION * r1,
                    yay_etiket=None)
        bl += _delikli_sektor(r1, a, sp, geom.ring_radius, rh, rr, nq,
                              n_ring, n_rad, None, 'OUTER')
        layout = 'plate_hole_sector'
    govde = _govde([(b, 0.0, t, nz, ('Z0', 'Z1')) for b in bl], tavan)
    params = {'radius': a, 'thickness': t, 'n_holes': geom.n_holes,
              'hole_diameter': geom.hole_diameter,
              'ring_radius': geom.ring_radius, 'span': sp, 'n': n, 'nq': nq,
              'n_ring': n_ring, 'n_rad': n_rad, 'nz': nz, 'kuhn': 'mirror',
              'core_fraction': CORE_FRACTION,
              'ring_radius_factor': RING_RADIUS_FACTOR,
              'sources': [list(x) for x in geom.sources]}
    if plan_signature is not None:
        params['plan_signature'] = plan_signature
    return _birlestir((('PLATE_', govde),), GENERATOR_PLATE, params,
                      {'span_rad': sp, 'layout': layout})


# ---------------------------------------------------------------------------
# Plandan girdi (adlı ret + DEVİR)
# ---------------------------------------------------------------------------
_CIVATA_PID = {'hybrid': 'H14', 'liquid': 'L15', 'solid': 'S14'}
_FLANS_PID = {'hybrid': 'H12', 'liquid': 'L12', 'solid': 'S03'}
_PLAKA_PID = {'hybrid': 'H03', 'liquid': 'L01'}


def _plan_parcasi(plan, pid):
    for p in plan.get('parts') or ():
        if p.get('id') == pid:
            return 'drawn', p
    for p in plan.get('not_modelled') or ():
        if p.get('id') == pid:
            return 'not_modelled', p
    return None, None


def _motor_tipi(plan):
    for pid, m in (('H01', 'hybrid'), ('L05', 'liquid'), ('S01', 'solid')):
        if _plan_parcasi(plan, pid)[0] is not None:
            return m
    raise PlanInputError('plan motor tipi tanınmadı (H01/L05/S01 yok)',
                         ['parts'], 'CV-1')


def flange_geometry_from_plan(plan) -> FlangeGeometry:
    """Plan v2'den flanş + cıvata ölçüleri.

    Kaynak sırası (brif kalem 3): N_b ve cıvata boyu planın
    ``bolt_plan_published`` bloğundan; nominal çap boy adından (``M8`` →
    8 mm, ``bolted_joint`` ile aynı kural); geçiş deliği ve oturma yüzü
    çapı ``bolted_joint`` tablolarından (ISO 273 orta / ISO 4014 d_w min);
    iç yarıçap kasa profilinden. Flanş kalınlığı, flanş dış yarıçapı (kenar
    payı) ve baş/somun yüksekliği bugünkü planda YOKTUR (kalem 0): eksik
    her alan adıyla ``PlanInputError``'a girer; bulunanlar
    ``err.available``'da (DEVİR CV-3 / F-CAD-2 / F-CAD-3). Plan dışı sayı
    UYDURULMAZ.
    """
    if not isinstance(plan, dict) or plan.get('schema') != \
            'hrma.cad_assembly.v2':
        raise PlanInputError("plan şeması 'hrma.cad_assembly.v2' olmalı",
                             ['schema'], 'CV-1')
    from hrma.analysis.bolted_joint import (BOLT_BEARING_FACE_DIAMETER_MM,
                                            BOLT_CLEARANCE_HOLE_DIAMETER_MM)
    m = _motor_tipi(plan)
    eksik, var = [], {}
    pid = _CIVATA_PID[m]
    _d, civata = _plan_parcasi(plan, pid)
    bp = (civata or {}).get('bolt_plan_published') or {}
    nb = bp.get('num_bolts')
    if isinstance(nb, numbers.Integral) and not isinstance(nb, bool):
        var['n_bolts'] = (int(nb), f'plan:{pid}.bolt_plan_published.'
                          f'num_bolts ({bp.get("num_bolts_field")})')
    else:
        eksik.append(f'{pid}.bolt_plan_published.num_bolts')
    boy = bp.get('recommended_bolt_size')
    if isinstance(boy, str) and boy in BOLT_CLEARANCE_HOLE_DIAMETER_MM:
        var['bolt_diameter'] = (float(boy[1:]) * 1e-3,
                                f'plan:{pid}.recommended_bolt_size={boy}')
        var['hole_diameter'] = (BOLT_CLEARANCE_HOLE_DIAMETER_MM[boy] * 1e-3,
                                'standard:bolted_joint.BOLT_CLEARANCE_HOLE_'
                                f'DIAMETER_MM[{boy}] (ISO 273 medium)')
        var['bearing_diameter'] = (BOLT_BEARING_FACE_DIAMETER_MM[boy] * 1e-3,
                                   'standard:bolted_joint.BOLT_BEARING_FACE_'
                                   f'DIAMETER_MM[{boy}] (ISO 4014 d_w min)')
    else:
        eksik.append(f'{pid}.bolt_plan_published.recommended_bolt_size')
    rb = (bp.get('bolt_circle_radius_mm') or {})
    if isinstance(rb.get('value'), numbers.Real):
        kaynak = rb.get('source') or {}
        var['bolt_circle_radius'] = (float(rb['value']) * 1e-3,
                                     f"plan:{kaynak.get('kind')}:"
                                     f"{kaynak.get('rule') or kaynak.get('field')}")
    else:
        eksik.append(f'{pid}.bolt_plan_published.bolt_circle_radius_mm')
    kasa = {'hybrid': 'H01', 'liquid': 'L05', 'solid': 'S01'}[m]
    _k, kp = _plan_parcasi(plan, kasa)
    prof = np.asarray(((kp or {}).get('geometry') or {}).get(
        'profile_rz_mm') or [], dtype=float)
    if prof.ndim == 2 and prof.shape[1] == 2 and prof.size:
        var['inner_radius'] = (float(prof[:, 1].min()) * 1e-3,
                               f'plan:{kasa}.geometry.profile_rz_mm (bore)')
    else:
        eksik.append(f'{kasa}.geometry.profile_rz_mm')
    fd, _f = _plan_parcasi(plan, _FLANS_PID[m])
    if fd != 'drawn':
        eksik += [f'{_FLANS_PID[m]} flange thickness_1 / thickness_2 (not '
                  'sized: F-CAD-2)',
                  f'{_FLANS_PID[m]} flange outer_radius (edge margin: '
                  'checks.edge_distance not evaluated)']
    eksik.append('head_height / nut_height (STANDARD_TABLES empty: no '
                 'ISO 4014 k / ISO 4032 m rows)')
    hata = PlanInputError(
        'the assembly plan does not carry the flange/bolt dimensions this '
        f'block mesh needs ({m}): ' + '; '.join(eksik), eksik,
        'CV-3 / F-CAD-2 (flange thickness + edge margin), F-CAD-3 (bolt '
        'drawing), CV-F16 (STANDARD_TABLES: head/nut height)')
    hata.available = var
    raise hata


def plate_geometry_from_plan(plan) -> PlateGeometry:
    """Plan v2'den enjektör plakası: yarıçap ve kalınlık parça profilinden
    (``revolve`` dikdörtgeni), delikler ``geometry.holes``'tan (tek devre).
    Çizilmemiş plaka ya da çok devreli delik planı adlı ret."""
    if not isinstance(plan, dict) or plan.get('schema') != \
            'hrma.cad_assembly.v2':
        raise PlanInputError("plan şeması 'hrma.cad_assembly.v2' olmalı",
                             ['schema'], 'CV-1')
    m = _motor_tipi(plan)
    if m not in _PLAKA_PID:
        raise PlanInputError(f'{m} motorda enjektör plakası yok',
                             ['injector_plate'], '-')
    durum, p = _plan_parcasi(plan, _PLAKA_PID[m])
    if durum != 'drawn':
        raise PlanInputError(
            f'{_PLAKA_PID[m]} is not drawn in the plan '
            f"({(p or {}).get('reason_code')}: {(p or {}).get('reason')})",
            [f'{_PLAKA_PID[m]}.thickness'],
            (p or {}).get('replaced_by') or 'CV-H9')
    g = p.get('geometry') or {}
    prof = np.asarray(g.get('profile_rz_mm'), dtype=float)
    if g.get('kind') != 'revolve' or prof.shape != (4, 2):
        raise PlanInputError(f'{_PLAKA_PID[m]}: dikdörtgen revolve profili '
                             'bekleniyor', ['geometry.profile_rz_mm'], 'CV-2')
    x0, x1 = prof[:, 0].min(), prof[:, 0].max()
    r0, r1 = prof[:, 1].min(), prof[:, 1].max()
    if r0 != 0.0:
        raise PlanInputError(f'{_PLAKA_PID[m]}: merkez delikli (pintle) plaka '
                             'bu yerleşimde yok', ['geometry.profile_rz_mm'],
                             'F1d (gmsh)')
    delikler = g.get('holes') or []
    kaynak = (('radius', f'plan:{_PLAKA_PID[m]}.geometry.profile_rz_mm'),
              ('thickness', f'plan:{_PLAKA_PID[m]}.geometry.profile_rz_mm'))
    if not delikler:
        return PlateGeometry(r1 * 1e-3, (x1 - x0) * 1e-3, sources=kaynak)
    if len(delikler) != 1:
        raise PlanInputError(f'{_PLAKA_PID[m]}: {len(delikler)} devreli delik '
                             'planı; sektör ağı tek devre ister',
                             ['geometry.holes'], 'F1d (gmsh)')
    h = delikler[0]
    rs = h.get('ring_source') or {}
    kaynak += (('n_holes', f"plan:{h.get('count_field')}"),
               ('hole_diameter', f"plan:{h.get('diameter_field')}"),
               ('ring_radius', f"plan:{rs.get('kind')}:{rs.get('rule') or ''}"
                f"{rs.get('field') or ''}"))
    return PlateGeometry(r1 * 1e-3, (x1 - x0) * 1e-3, int(h['n']),
                         float(h['d_mm']) * 1e-3, float(h['ring_r_mm']) * 1e-3,
                         sources=kaynak)


# ---------------------------------------------------------------------------
# Kalite + imza
# ---------------------------------------------------------------------------
def block_quality(mesh: Tet10Mesh, plan_signature=None) -> dict:
    """K3m-4 ölçütleri (skewness / orthogonal quality / element quality,
    ``hrma.mesh.quality_metrics``; köşe düğümleriyle) + ağ imzası
    (``hrma.fea3d.signature3d``; ``plan_signature`` bağıyla)."""
    from hrma.fea3d.signature3d import model_mesh_signature
    from hrma.mesh.quality_metrics import mesh_quality
    q = mesh_quality(mesh.nodes, mesh.elems, 'tet10')
    imza = model_mesh_signature(mesh.nodes, mesh.elems, mesh.groups,
                                generator=mesh.generator, params=mesh.params,
                                plan_signature=plan_signature)
    return {
        'n_nodes': int(mesh.nodes.shape[0]), 'n_elems': int(
            mesh.elems.shape[0]), 'n_nonpositive': q['n_nonpositive'],
        'metrics': {ad: {k: m['stats'][k] for k in ('min', 'max', 'mean')}
                    | {'method': m['method']}
                    for ad, m in q['metrics'].items()},
        'skewness_band_counts': q['skewness_band_counts'],
        'mesh_signature': imza.signature, 'plan_signature': plan_signature,
        'generator': mesh.generator}
