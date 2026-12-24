"""Yapısal tet10 ağ ilkelleri — silindir sektörü (hex → 6 tet) (F1a kalem 6).

V1 Lamé doğrulamasının ağı ve sonraki kartların (F1c blok ağları) taban
deseni. gmsh'e bağlı DEĞİLDİR (F1d ayrı kart).

YÖNTEM
------
Parametrik (r, θ, z) uzayında n_r × n_θ × n_z düzgün hex hücre. Her hücre
Kuhn (Freudenthal) bölümüyle 6 tet'e ayrılır: (0,0,0) köşesinden (1,1,1)
köşesine eksen permütasyonu sırasıyla giden 6 yol; bütün hücrelerde AYNI
yönelim → yüz köşegenleri komşu hücrelerle çakışır (uyumlu ağ). tet10
düğümleri "iki katlı ızgaranın" noktalarıdır: köşe (2i, 2j, 2k), kenar
ortası iki köşenin ortalaması (hücre kenarı, yüz köşegeni, gövde köşegeni)
— bu yüzden her ızgara noktası tam bir kez kullanılır ve düğüm sayısı
(2n_r+1)(2n_θ+1)(2n_z+1)'dir. Bütün düğümler (orta düğümler DAHİL)
parametrik konumlarından x = r cos θ, y = r sin θ eşlemesiyle yerleşir →
θ yönündeki kenarlar gerçek çember yayını izler (izoparametrik eğri kenar;
düz kiriş değil). Eşlemenin Jakobiyeni r > 0 olduğundan yönelim parametrik
uzaydakiyle aynıdır; tek permütasyonlu yollar iki köşe takasıyla pozitife
çevrilir (orta düğümler takastan SONRA ``TET10_EDGES`` tablosundan kurulur).

GRUPLAR (CalculiX uyumlu adlar)
-------------------------------
yüz: INNER (r = r_i), OUTER (r = r_o), SYM_A (θ = θ0), SYM_B (θ = θ0 + Δ),
Z0 (z = 0), ZL (z = L); düğüm: her yüzün N_ önekli eşi (yüzdeki BÜTÜN
düğümler, orta düğümler dahil); eleman: ALL. Grup üyeliği parametrik tamsayı
indeksten belirlenir — kayan nokta toleransı YOK (T-2 A1 §4: OCC sınır
kutusu toleransı simetri kümesini boş bırakıp rijit cisim çözümü üretmişti).

AYNA SİMETRİK KUHN (V308 FEA3D-F1C kalem 1, ``kuhn='mirror'``)
---------------------------------------------------------------
Varsayılan (``kuhn='uniform'``) bütün hücrelerde aynı yönelimdir; bu ağ
θ → −θ aynasına simetrik DEĞİLDİR (F1b-1 §4: ayna BC ⟷ çevrimsel farkı
ayrıklaştırma düzeyinde, u 1,2e-4). ``kuhn='mirror'`` hücre başına yönelimi
aynalar: (i, j, k) hücresinde yerel eksen a, hücre indeksi tekse ters çevrilir
(f = (i, j, k) mod 2; köşe ofseti o → |o − f|). Sonuç: her hücrenin Kuhn
gövde köşegeni, hücrenin köşe indeksleri ÇİFT-ÇİFT-ÇİFT olan köşesinden
TEK-TEK-TEK olanına gider; her yüz köşegeni yüz içi iki indeksi çift olan
köşeden ikisi tek olana gider. Bu kural yalnız köşe indekslerinin
paritesine bağlıdır → (1) komşu hücreler ortak yüzde aynı köşegeni seçer
(uyumlu ağ), (2) ağ her ızgara düzlemine göre ayna simetriktir (yansıma
indeks paritesini korur: i → 2m − i), (3) hücre sayıları ÇİFT olan bloklar
yönelimden bağımsız birleşir (``hrma.fea3d.blok_aglari``). Tek sayıda ekseni
ters çevrilen hücrede yönelim iki köşe takasıyla pozitife döner (orta
düğümler takastan SONRA kurulur). Ayna BC ⟷ çevrimsel eşitliği için sektör
hücre sayısı θ yönünde çift olmalıdır (sektör kopyaları aynı parite
desenini sürdürsün). Parametre imzaya yalnız ``'mirror'`` seçildiğinde
girer (varsayılan ağların imzası değişmez).

SINIRLAR
--------
0 < θ açıklığı < 2π (tam halka dikiş birleştirmesi ister — F1c); düğüm
sayısı ``max_nodes`` (varsayılan: çözücünün ÖLÇÜLMÜŞ tavanı) aşılırsa ağ
KURULMADAN ``MeshLimitError``.
"""

from __future__ import annotations

import itertools
import math
import numbers
from dataclasses import dataclass, field

import numpy as np

from hrma.mesh.topology import TET10_EDGES, TET_FACES

__all__ = ['GENERATOR_CYLINDER_SECTOR', 'GENERATOR_BOX', 'MeshPrimitiveError',
           'MeshLimitError', 'Tet10Mesh', 'structured_cylinder_sector',
           'structured_box', 'structured_counts', 'KUHN_PATTERNS',
           'kuhn_grid']

#: Hücre içi Kuhn yönelim desenleri (kalem 1): ``'uniform'`` F1a'nın ağı
#: (varsayılan, bit-nötr), ``'mirror'`` hücre başına aynalı (modül belgesi).
KUHN_PATTERNS = ('uniform', 'mirror')

GENERATOR_CYLINDER_SECTOR = 'hrma.fea3d.mesh_primitives.structured_cylinder_sector'
GENERATOR_BOX = 'hrma.fea3d.mesh_primitives.structured_box'


class MeshPrimitiveError(ValueError):
    """Ağ ilkeli girdisi geçersiz."""


class MeshLimitError(MeshPrimitiveError):
    """İstenen ağ düğüm tavanını aşıyor (dev ağ kurulmaz)."""


@dataclass(frozen=True)
class Tet10Mesh:
    """Ağ + gruplar + üretici künyesi (imza girdisi)."""
    nodes: np.ndarray
    elems: np.ndarray
    groups: dict
    generator: str
    params: dict
    info: dict = field(default_factory=dict)


def _poz_tamsayi(x, ad):
    if isinstance(x, bool) or not isinstance(x, numbers.Integral) or x < 1:
        raise MeshPrimitiveError(f'{ad} ≥ 1 tamsayı olmalı: {x!r}')
    return int(x)


def _poz_gercel(x, ad):
    if isinstance(x, bool) or not isinstance(x, numbers.Real) or \
            not math.isfinite(float(x)) or not float(x) > 0.0:
        raise MeshPrimitiveError(f'{ad} > 0 sonlu olmalı: {x!r}')
    return float(x)


def structured_counts(n1: int, n2: int, n3: int):
    """(düğüm, eleman) sayısı — ağ kurulmadan (tavan denetimi için)."""
    return ((2 * n1 + 1) * (2 * n2 + 1) * (2 * n3 + 1), 6 * n1 * n2 * n3)


def _varsayilan_tavan():
    from hrma.fea3d.solve3d import SOLVER_MAX_DOF
    return max(SOLVER_MAX_DOF.values()) // 3


def _kuhn_yollari():
    """6 yol: yerel köşe ofsetleri (6, 4, 3), pozitif yönelimli."""
    yollar = []
    for perm in itertools.permutations(range(3)):
        p = np.zeros(3, dtype=np.int64)
        yol = [p.copy()]
        for ax in perm:
            p[ax] = 1
            yol.append(p.copy())
        yol = np.array(yol)
        if np.linalg.det((yol[1:] - yol[0]).astype(float)) < 0.0:
            yol = yol[[0, 2, 1, 3]]
        yollar.append(yol)
    return np.array(yollar)


def _tavan_denetimi(n1, n2, n3, max_nodes):
    n_dugum, n_eleman = structured_counts(n1, n2, n3)
    tavan = _varsayilan_tavan() if max_nodes is None else \
        _poz_tamsayi(max_nodes, 'max_nodes')
    if n_dugum > tavan:
        raise MeshLimitError(
            f'ağ {n_dugum} düğüm (DOF {3 * n_dugum}) — tavan {tavan} düğüm; '
            'ağ sınırı aşıldı, kaba ağa SESSİZCE düşülmez')
    return n_dugum, n_eleman


def _kuhn_deseni(kuhn):
    if kuhn not in KUHN_PATTERNS:
        raise MeshPrimitiveError(f'kuhn {kuhn!r}; izinli {KUHN_PATTERNS}')
    return kuhn


def _kuhn_izgara(n1, n2, n3, kuhn='uniform'):
    """İki katlı ızgara indeksleri (N, 3), tet10 bağlantısı (E, 10) ve
    köşelerin iki katlı indeksleri (E, 4, 3)."""
    _kuhn_deseni(kuhn)
    N1, N2, N3 = 2 * n1 + 1, 2 * n2 + 1, 2 * n3 + 1

    def nid(I, J, K):
        return (I * N2 + J) * N3 + K

    I, J, K = np.meshgrid(np.arange(N1), np.arange(N2), np.arange(N3),
                          indexing='ij')
    Idx = np.stack([I.ravel(), J.ravel(), K.ravel()], axis=1)
    ci, cj, ck = np.meshgrid(np.arange(n1), np.arange(n2), np.arange(n3),
                             indexing='ij')
    hucre = np.stack([ci.ravel(), cj.ravel(), ck.ravel()], axis=1)
    Y = _kuhn_yollari()[None, :, :, :]
    if kuhn == 'mirror':
        f = (hucre % 2)[:, None, None, :]
        Y = np.abs(Y - f)
        tek = (f.sum(axis=3) % 2 == 1)[:, :, 0]          # (C, 1)
        Y = np.where(tek[:, :, None, None], Y[:, :, [0, 2, 1, 3], :], Y)
    V = 2 * (hucre[:, None, None, :] + Y)
    V = V.reshape(-1, 4, 3)
    sutunlar = [nid(V[:, m, 0], V[:, m, 1], V[:, m, 2]) for m in range(4)]
    for i, j in TET10_EDGES:
        M = (V[:, i] + V[:, j]) // 2
        sutunlar.append(nid(M[:, 0], M[:, 1], M[:, 2]))
    return Idx, np.stack(sutunlar, axis=1).astype(np.int64), V


def kuhn_grid(n1, n2, n3, kuhn='uniform'):
    """Yapısal hex → 6 tet10 ızgarası (parametrik, tamsayı): ``(Idx, elems,
    V)`` — iki katlı ızgara indeksleri (N, 3), bağlantı (E, 10), köşelerin
    iki katlı indeksleri (E, 4, 3). Blok ağları (``blok_aglari``) bunu
    fiziksel eşlemeyle konumlar; yönelim fiziksel konumda yeniden denetlenir."""
    n1 = _poz_tamsayi(n1, 'n1')
    n2 = _poz_tamsayi(n2, 'n2')
    n3 = _poz_tamsayi(n3, 'n3')
    return _kuhn_izgara(n1, n2, n3, kuhn)


def _gruplar(Idx, V, n_eleman, n, adlar):
    """Altı sınır yüzü (eksen başına alt/üst) + ALL; tamsayı indeksten."""
    groups = {}
    for eksen in range(3):
        for taraf, deger in enumerate((0, 2 * n[eksen])):
            ad = adlar[2 * eksen + taraf]
            yuzler = []
            for f, kose in enumerate(TET_FACES):
                e = np.nonzero(np.all(V[:, list(kose), eksen] == deger,
                                      axis=1))[0]
                yuzler.append(np.stack([e, np.full_like(e, f)], axis=1))
            yuz = np.concatenate(yuzler, axis=0)
            groups[ad] = ('face', yuz[np.lexsort((yuz[:, 1], yuz[:, 0]))])
            groups['N_' + ad] = ('node',
                                 np.nonzero(Idx[:, eksen] == deger)[0])
    groups['ALL'] = ('element', np.arange(n_eleman, dtype=np.int64))
    return groups


def _en_uzun_kenar(nodes, elems):
    kose = nodes[elems[:, :4]]
    return max(float(np.max(np.linalg.norm(kose[:, i] - kose[:, j], axis=1)))
               for i, j in TET10_EDGES)


def structured_box(lx, ly, lz, nx, ny, nz, origin=(0.0, 0.0, 0.0),
                   max_nodes=None, kuhn='uniform') -> Tet10Mesh:
    """[0, lx]×[0, ly]×[0, lz] (+ ``origin``) kutusu; düz kenarlı tet10.

    Gruplar: X0, X1, Y0, Y1, Z0, Z1 (yüz + ``N_`` düğüm eşleri), ALL.
    Yama testleri, rijit cisim ve hacim bekçileri içindir.
    """
    a = _poz_gercel(lx, 'lx')
    b = _poz_gercel(ly, 'ly')
    c = _poz_gercel(lz, 'lz')
    n1 = _poz_tamsayi(nx, 'nx')
    n2 = _poz_tamsayi(ny, 'ny')
    n3 = _poz_tamsayi(nz, 'nz')
    try:
        o = np.array(origin, dtype=float).reshape(3)
    except (TypeError, ValueError) as exc:
        raise MeshPrimitiveError('origin 3 bileşenli olmalı') from exc
    if not np.all(np.isfinite(o)):
        raise MeshPrimitiveError('origin sonlu olmalı')
    _kuhn_deseni(kuhn)
    n_dugum, n_eleman = _tavan_denetimi(n1, n2, n3, max_nodes)
    Idx, elems, V = _kuhn_izgara(n1, n2, n3, kuhn)
    nodes = o + Idx * np.array([a / (2 * n1), b / (2 * n2), c / (2 * n3)])
    groups = _gruplar(Idx, V, n_eleman, (n1, n2, n3),
                      ('X0', 'X1', 'Y0', 'Y1', 'Z0', 'Z1'))
    params = {'lx': a, 'ly': b, 'lz': c, 'nx': n1, 'ny': n2, 'nz': n3,
              'origin': o.tolist()}
    if kuhn != 'uniform':
        params['kuhn'] = kuhn
    info = {'n_nodes': n_dugum, 'n_elems': n_eleman, 'n_dof': 3 * n_dugum,
            'h_cell': max(a / n1, b / n2, c / n3),
            'max_tet_edge': _en_uzun_kenar(nodes, elems)}
    return Tet10Mesh(nodes=nodes, elems=elems, groups=groups,
                     generator=GENERATOR_BOX, params=params, info=info)


def structured_cylinder_sector(r_inner, r_outer, length, n_r, n_theta, n_z,
                               theta_span=math.pi / 2.0, theta0=0.0,
                               max_nodes=None, kuhn='uniform') -> Tet10Mesh:
    """Kalın cidarlı silindir sektörü tet10 ağı.

    Args:
        r_inner, r_outer: iç/dış yarıçap [m] (0 < r_i < r_o).
        length: eksenel boy [m], z ∈ [0, L].
        n_r, n_theta, n_z: hücre sayıları (≥ 1).
        theta_span: sektör açısı [rad], 0 < Δ < 2π (varsayılan çeyrek).
        theta0: başlangıç açısı [rad].
        max_nodes: düğüm tavanı (varsayılan: yöntemlerin ölçülmüş DOF
            tavanlarının en büyüğü / 3).
        kuhn: ``'uniform'`` (varsayılan) ya da ``'mirror'`` (hücre başına
            aynalı Kuhn; modül belgesi).
    """
    ri = _poz_gercel(r_inner, 'r_inner')
    ro = _poz_gercel(r_outer, 'r_outer')
    L = _poz_gercel(length, 'length')
    if not ro > ri:
        raise MeshPrimitiveError(f'r_outer > r_inner olmalı ({ro} ≤ {ri})')
    span = _poz_gercel(theta_span, 'theta_span')
    if not span < 2.0 * math.pi:
        raise MeshPrimitiveError('theta_span < 2π olmalı (tam halka dikiş '
                                 'birleştirmesi bu ilkelde yok)')
    if isinstance(theta0, bool) or not isinstance(theta0, numbers.Real) or \
            not math.isfinite(float(theta0)):
        raise MeshPrimitiveError('theta0 sonlu olmalı')
    th0 = float(theta0)
    nr = _poz_tamsayi(n_r, 'n_r')
    nt = _poz_tamsayi(n_theta, 'n_theta')
    nz = _poz_tamsayi(n_z, 'n_z')
    _kuhn_deseni(kuhn)
    n_dugum, n_eleman = _tavan_denetimi(nr, nt, nz, max_nodes)

    Idx, elems, V = _kuhn_izgara(nr, nt, nz, kuhn)
    r = ri + Idx[:, 0] * ((ro - ri) / (2 * nr))
    th = th0 + Idx[:, 1] * (span / (2 * nt))
    z = Idx[:, 2] * (L / (2 * nz))
    nodes = np.stack([r * np.cos(th), r * np.sin(th), z], axis=1)
    groups = _gruplar(Idx, V, elems.shape[0], (nr, nt, nz),
                      ('INNER', 'OUTER', 'SYM_A', 'SYM_B', 'Z0', 'ZL'))

    params = {'r_inner': ri, 'r_outer': ro, 'length': L, 'n_r': nr,
              'n_theta': nt, 'n_z': nz, 'theta_span': span, 'theta0': th0}
    if kuhn != 'uniform':
        params['kuhn'] = kuhn
    h_r = (ro - ri) / nr
    h_t = ro * span / nt
    h_z = L / nz
    info = {'n_nodes': n_dugum, 'n_elems': n_eleman, 'n_dof': 3 * n_dugum,
            'h_r': h_r, 'h_theta_outer': h_t, 'h_z': h_z,
            'h_cell': max(h_r, h_t, h_z),
            'max_tet_edge': _en_uzun_kenar(nodes, elems)}
    return Tet10Mesh(nodes=nodes, elems=elems, groups=groups,
                     generator=GENERATOR_CYLINDER_SECTOR, params=params,
                     info=info)
