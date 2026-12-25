"""Ağ kalite ölçütleri (K3m-4): skewness, orthogonal quality, element quality.

ÖH V31 H2 · ag-uc çekirdeği. Ürün yüzü (uçlar, histogram, panel) bu turda
YOKTUR (A4-4 ikiye bölündü; uçlar H1-b sonrası ayrı kart). Bu modül yalnız
tanımları ve hesaplarını taşır; yeni ölçüt = yeni yayımlanacak sayı olduğu
için kanıt paketi ``tests/test_ag_olcutleri.py`` + rapor
``docs/scofield/raw/OH/V31/fea3d/rapor.md`` §2'dedir.

KAYNAKLAR (iç referans belgesi ``docs/tasarim/ag-gorunumu/A2_ansys_referans.md``,
23 Eylül 2026'da okunan resmî sayfalar; künye kısaltmaları o belgenindir)
--------------------------------------------------------------------------
* **K3** ANSYS Meshing User's Guide 2024 R2, "Skewness":
  - eş-hacim (equilateral-volume) çarpıklığı, YALNIZ üçgen ve tet için:
    ``skew = (optimal_hücre_boyu − hücre_boyu) / optimal_hücre_boyu``;
    optimal boy = AYNI ÇEVREL YARIÇAPLI eşkenar hücrenin alanı/hacmi;
  - normalize eş-açı (normalized equiangular) çarpıklığı, her şekil:
    ``max[(θmax − θe)/(180° − θe), (θe − θmin)/θe]``, kare/küp için θe = 90°;
  - bant tablosu (``SKEWNESS_BANDS``): 0 eşkenar … 1 dejenere.
* **K2** ANSYS Meshing User's Guide 2025 R1, "Orthogonal Quality": hücre için
  her yüz i'de ``A_i·f_i/(|A_i||f_i|)`` ve ``A_i·c_i/(|A_i||c_i|)``
  kosinüslerinin EN KÜÇÜĞÜ (A_i yüz alan vektörü — dışa; f_i hücre
  merkezinden yüz merkezine; c_i hücre merkezinden komşu hücre merkezine);
  aralık 0 (en kötü) … 1 (en iyi). Hex'te ortogonallik; tet / prizma /
  piramitte ``min(ortogonallik, 1 − skewness)``.
* **K1** ANSYS Meshing User's Guide 2024 R2, "Mesh Metric" listesi ve **K9**
  (SimuTech) — "Element Quality": 3B ``C · hacim / sqrt[(Σ kenar²)³]``,
  2B ``C · alan / Σ kenar²``; 1 mükemmel kare/küp, 0 sıfır ya da negatif
  hacim. K11 (Element Quality birincil sayfası) 23 Eylül'de 404 verdi; bu
  yüzden C sabitleri ezberden DEĞİL, "ideal eleman = 1" koşulundan TÜRETİLİR
  (``_EQ_SABITI``): tet 72√3 = 124,7076581, hex 24√3 = 41,56921938, üçgen
  4√3 = 6,92820323, dörtgen 4. Hex/üçgen/dörtgen ANSYS tablosunun 8 haneli
  sabitleriyle aynıdır; tet için ikincil kaynaktaki 124,70765802 ile 1,0e-9
  bağıl fark ölçüldü (yuvarlama ya da aktarım hatası — birincil sayfa
  okunamadı). Esas türetilen değerdir (bekçi testte; sympy çapası).
* İkinci (bağımsız) uygulama: VTK ``vtkMeshQuality`` (Verdict kütüphanesi;
  C. J. Stimpson, C. D. Ernst, P. Knupp, P. P. Pébay, D. Thompson, "The
  Verdict Geometric Quality Library", Sandia SAND2007-1751, 2007; VTK 9.5'te
  ``TetEquivolumeSkew``, ``HexEquiangleSkew``, ``QuadEquiangleSkew``) —
  yalnız testte, kuruluysa. Ürün VTK'ya bağlı değildir.

GERÇEKLEME KARARLARI (beyan)
----------------------------
* İkinci dereceden elemanlar (tri6, quad8, tet10, hex20) KÖŞELERİNDEN
  ölçülür (düz kenarlı eş; ``corner_nodes_only``). Eğri kenarın bozulması
  bu ölçütlerde görünmez; onu tet10 Jakobiyen bekçisi yakalar
  (``hrma.fea3d.elements_tet10``).
* Tet/üçgen çarpıklığı bölme yapmadan yazılır (çevrel yarıçap R = |α|/(12V),
  V/V_eş = 5832 V⁴/(√3 |α|³); üçgende A/A_eş = 64 A³/(3√3 a²b²c²)) — sıfır
  hacimde sıfıra bölme yok, sonuç 1'e gider.
* Hex eş-açı çarpıklığı 6 yüzün 24 köşe açısından alınır (K3 "hücredeki en
  büyük/en küçük açı"; VTK/Verdict ``HexEquiangleSkew`` ile aynı sayı —
  ölçüldü). 3B'de açı işaretsizdir (0-180°); 2B dörtgende içbükey köşe
  işaretli çapraz çarpımla 180°'nin üstünde sayılır.
* Hacim/alan ≤ 0 (ters ya da dejenere) eleman: element quality 0, skewness
  1, orthogonal quality 0 (K1/K3/K2'nin "en kötü" uçları) ve
  ``nonpositive`` maskesinde AYRICA sayılır — sessizce iyi görünmez.
* Hex hacmi ve merkezi üç doğrusal (trilinear) eşlemenin 2×2×2 Gauss
  integralidir (det J her yönde en çok 2. derece, x·det J 3. derece — kesin).
  Dörtgen yüz alan vektörü ½ d₁×d₂ (çift doğrusal yüzeyin kesin vektör
  alanı), yüz merkezi alan ağırlıklı 2×2 Gauss.
* Orthogonal quality yalnız 3B hücrelerde tanımlıdır. 2B yüz (face) tanımı
  K2'de ayrı paragraftır ve A2 belgesine işlenmedi → 2B'de
  ``UnsupportedMetricError`` (uydurulmaz).
* K2'nin "aralık 0-1" ifadesi gereği negatif kosinüs 0'a kırpılır; kırpılan
  hücre sayısı ``orthogonal_quality_clipped`` ile yayımlanır.
"""

from __future__ import annotations

import math

import numpy as np

from hrma.mesh._girdi import (EmptySetError, MeshQualityError,
                              UnsupportedMetricError, baglanti_dizisi,
                              dugum_dizisi)
from hrma.mesh.topology import (CORNER_COUNT, HEX_EDGES, HEX_FACES,
                                LINEAR_KIND, NODES_PER_ELEMENT, QUAD_EDGES,
                                SPATIAL_DIM, TET_EDGES, TET_FACES, TRI_EDGES)

__all__ = [
    'METRICS', 'SKEWNESS_BANDS', 'SKEWNESS_METHOD', 'SOURCES',
    'MeshQualityError', 'UnsupportedMetricError', 'EmptySetError',
    'signed_measure', 'element_quality', 'skewness', 'orthogonal_quality',
    'skewness_band', 'mesh_quality',
]

METRICS = ('skewness', 'orthogonal_quality', 'element_quality')

#: Çarpıklık yöntemi (K3): üçgen/tet eş-hacim, dörtgen/hex normalize eş-açı.
SKEWNESS_METHOD = {'tri3': 'equilateral_volume', 'tet4': 'equilateral_volume',
                   'quad4': 'normalized_equiangle',
                   'hex8': 'normalized_equiangle'}

#: K3 bant tablosu: (üst sınır dahil, etiket). 0 → 'equilateral', ≥ 1 →
#: 'degenerate'. Sınırda kayan nokta gürültüsü ``_BANT_TOL`` ile emilir
#: (ör. Kuhn tet'i tam 0,5'tir; 0,5000000000000001 'fair' sayılmaz).
SKEWNESS_BANDS = ((0.25, 'excellent'), (0.5, 'good'), (0.75, 'fair'),
                  (0.9, 'poor'), (1.0, 'bad'))
_BANT_TOL = 1e-12

#: Kaynak künyeleri (makine okunur; ``mesh_quality`` yanıtına girer).
SOURCES = {
    'skewness': ('ANSYS Meshing User\'s Guide 2024 R2, Skewness '
                 '(equilateral-volume: triangles/tetrahedra; normalized '
                 'equiangular: all shapes, θe = 90° quad/hex)'),
    'orthogonal_quality': ('ANSYS Meshing User\'s Guide 2025 R1, Orthogonal '
                           'Quality (min face cosine of A·f and A·c; tet: '
                           'min(orthogonality, 1 − skewness))'),
    'element_quality': ('ANSYS Meshing User\'s Guide 2024 R2, Mesh Metric → '
                        'Element Quality (C·V/sqrt[(ΣL²)³], C·A/ΣL²); C '
                        'derived from the ideal element = 1'),
}

#: Element quality sabiti C — "ideal eleman = 1" koşulundan türetilir:
#: tet: a kenarlı düzgün tet V = a³/(6√2), ΣL² = 6a² → C = (6a²)^{3/2}/V = 72√3
#: hex: küp V = a³, ΣL² = 12a² → C = 12^{3/2} = 24√3
#: üçgen: A = √3a²/4, ΣL² = 3a² → C = 4√3;  dörtgen: A = a², ΣL² = 4a² → C = 4
_EQ_SABITI = {'tet4': 72.0 * math.sqrt(3.0), 'hex8': 24.0 * math.sqrt(3.0),
              'tri3': 4.0 * math.sqrt(3.0), 'quad4': 4.0}
_KENARLAR = {'tet4': TET_EDGES, 'hex8': HEX_EDGES, 'tri3': TRI_EDGES,
             'quad4': QUAD_EDGES}

_SQRT3 = math.sqrt(3.0)
_G2 = 1.0 / math.sqrt(3.0)              # 2 noktalı Gauss koordinatı (ağırlık 1)
_HEX_ISARET = np.array([[-1, -1, -1], [1, -1, -1], [1, 1, -1], [-1, 1, -1],
                        [-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1]],
                       dtype=float)
_QUAD_ISARET = np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]], dtype=float)


# ---------------------------------------------------------------------------
# Girdi
# ---------------------------------------------------------------------------
def _hazirla(nodes, elems, kind):
    """(köşe koordinatları (E, k, d), doğrusal tür, köşe bağlantısı)."""
    if kind not in NODES_PER_ELEMENT:
        raise MeshQualityError(
            f'bilinmeyen eleman türü {kind!r}; bilinenler: '
            f'{sorted(NODES_PER_ELEMENT)}')
    d = SPATIAL_DIM[kind]
    X = dugum_dizisi(nodes, MeshQualityError, boyutlar=(d,))
    E = baglanti_dizisi(elems, NODES_PER_ELEMENT[kind], X.shape[0],
                        repr(kind), MeshQualityError)
    C = np.ascontiguousarray(E[:, :CORNER_COUNT[kind]])
    return X[C], LINEAR_KIND[kind], C, X


# ---------------------------------------------------------------------------
# Ölçü (alan / hacim) ve merkez
# ---------------------------------------------------------------------------
def _capraz2(u, v):
    return u[..., 0] * v[..., 1] - u[..., 1] * v[..., 0]


def _hex_gauss(P):
    """Hex 2×2×2 Gauss: (hacim (E,), merkez (E,3)) — trilinear için kesin."""
    V = np.zeros(P.shape[0])
    M = np.zeros((P.shape[0], 3))
    for sx in (-_G2, _G2):
        for sy in (-_G2, _G2):
            for sz in (-_G2, _G2):
                s = _HEX_ISARET
                N = 0.125 * (1 + sx * s[:, 0]) * (1 + sy * s[:, 1]) * (1 + sz * s[:, 2])
                dN = np.empty((8, 3))
                dN[:, 0] = 0.125 * s[:, 0] * (1 + sy * s[:, 1]) * (1 + sz * s[:, 2])
                dN[:, 1] = 0.125 * s[:, 1] * (1 + sx * s[:, 0]) * (1 + sz * s[:, 2])
                dN[:, 2] = 0.125 * s[:, 2] * (1 + sx * s[:, 0]) * (1 + sy * s[:, 1])
                J = np.einsum('ak,eai->eki', dN, P)          # (E, 3ξ, 3x)
                detJ = np.linalg.det(J)
                V += detJ
                M += detJ[:, None] * np.einsum('a,eai->ei', N, P)
    with np.errstate(divide='ignore', invalid='ignore'):
        merkez = np.where(np.abs(V)[:, None] > 0.0, M / V[:, None],
                          P.mean(axis=1))
    return V, merkez


def _quad_gauss(P):
    """Dörtgen 2×2 Gauss: (işaretli alan, alan merkezi) — çift doğrusal kesin."""
    A = np.zeros(P.shape[0])
    M = np.zeros((P.shape[0], 2))
    s = _QUAD_ISARET
    for sx in (-_G2, _G2):
        for sy in (-_G2, _G2):
            N = 0.25 * (1 + sx * s[:, 0]) * (1 + sy * s[:, 1])
            dN = np.empty((4, 2))
            dN[:, 0] = 0.25 * s[:, 0] * (1 + sy * s[:, 1])
            dN[:, 1] = 0.25 * s[:, 1] * (1 + sx * s[:, 0])
            J = np.einsum('ak,eai->eki', dN, P)
            detJ = J[:, 0, 0] * J[:, 1, 1] - J[:, 0, 1] * J[:, 1, 0]
            A += detJ
            M += detJ[:, None] * np.einsum('a,eai->ei', N, P)
    with np.errstate(divide='ignore', invalid='ignore'):
        merkez = np.where(np.abs(A)[:, None] > 0.0, M / A[:, None],
                          P.mean(axis=1))
    return A, merkez


def _olcu(P, lin):
    """İşaretli alan/hacim (E,)."""
    if lin == 'tri3':
        return 0.5 * _capraz2(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
    if lin == 'quad4':
        return 0.5 * _capraz2(P[:, 2] - P[:, 0], P[:, 3] - P[:, 1])
    if lin == 'tet4':
        a, b, c = P[:, 1] - P[:, 0], P[:, 2] - P[:, 0], P[:, 3] - P[:, 0]
        return np.einsum('ei,ei->e', a, np.cross(b, c)) / 6.0
    return _hex_gauss(P)[0]


def _merkez(P, lin):
    if lin in ('tri3', 'tet4'):
        return P.mean(axis=1)
    if lin == 'quad4':
        return _quad_gauss(P)[1]
    return _hex_gauss(P)[1]


def signed_measure(nodes, elems, kind) -> np.ndarray:
    """Elemanın işaretli alanı (2B) / hacmi (3B), köşelerden [m² / m³]."""
    P, lin, _, _ = _hazirla(nodes, elems, kind)
    return _olcu(P, lin)


# ---------------------------------------------------------------------------
# Element quality (K1/K9)
# ---------------------------------------------------------------------------
def _eq(P, lin, olcu):
    kenar = _KENARLAR[lin]
    ii = np.array([k[0] for k in kenar])
    jj = np.array([k[1] for k in kenar])
    L2 = np.sum((P[:, jj] - P[:, ii]) ** 2, axis=(1, 2))
    C = _EQ_SABITI[lin]
    with np.errstate(divide='ignore', invalid='ignore'):
        if SPATIAL_DIM[lin] == 3:
            q = C * olcu / (L2 * np.sqrt(L2))
        else:
            q = C * olcu / L2
    return np.where((olcu > 0.0) & (L2 > 0.0), q, 0.0)


def element_quality(nodes, elems, kind) -> np.ndarray:
    """ANSYS Element Quality (0..1; 1 = düzgün tet / küp / eşkenar / kare)."""
    P, lin, _, _ = _hazirla(nodes, elems, kind)
    return _eq(P, lin, _olcu(P, lin))


# ---------------------------------------------------------------------------
# Skewness (K3)
# ---------------------------------------------------------------------------
def _skew_tet(P, V):
    a, b, c = P[:, 1] - P[:, 0], P[:, 2] - P[:, 0], P[:, 3] - P[:, 0]
    alfa = (np.sum(a * a, axis=1)[:, None] * np.cross(b, c)
            + np.sum(b * b, axis=1)[:, None] * np.cross(c, a)
            + np.sum(c * c, axis=1)[:, None] * np.cross(a, b))
    na = np.linalg.norm(alfa, axis=1)
    with np.errstate(divide='ignore', invalid='ignore'):
        oran = 5832.0 * V ** 4 / (_SQRT3 * na ** 3)       # V / V_eş
    oran = np.where((V > 0.0) & (na > 0.0), oran, 0.0)
    return np.clip(1.0 - oran, 0.0, 1.0)


def _skew_tri(P, A):
    a2 = np.sum((P[:, 1] - P[:, 0]) ** 2, axis=1)
    b2 = np.sum((P[:, 2] - P[:, 1]) ** 2, axis=1)
    c2 = np.sum((P[:, 0] - P[:, 2]) ** 2, axis=1)
    payda = 3.0 * _SQRT3 * a2 * b2 * c2
    with np.errstate(divide='ignore', invalid='ignore'):
        oran = 64.0 * A ** 3 / payda                       # A / A_eş
    oran = np.where((A > 0.0) & (payda > 0.0), oran, 0.0)
    return np.clip(1.0 - oran, 0.0, 1.0)


def _kose_acilari(P, cevrimler, isaretli2b):
    """Her çevrimin (yüz köşe sırası) köşe açıları [derece] (E, Σk)."""
    acilar = []
    for cev in cevrimler:
        n = len(cev)
        for k in range(n):
            o = P[:, cev[k]]
            u = P[:, cev[(k + 1) % n]] - o
            v = P[:, cev[(k - 1) % n]] - o
            nokta = np.einsum('ei,ei->e', u, v)
            if isaretli2b:
                capraz = _capraz2(u, v)
                aci = np.degrees(np.arctan2(capraz, nokta)) % 360.0
            else:
                capraz = np.linalg.norm(np.cross(u, v), axis=1)
                aci = np.degrees(np.arctan2(capraz, nokta))
            sifir = (np.einsum('ei,ei->e', u, u) == 0.0) | \
                    (np.einsum('ei,ei->e', v, v) == 0.0)
            acilar.append(np.where(sifir, np.nan, aci))
    return np.stack(acilar, axis=1)


def _skew_esaci(P, lin, olcu, theta_e=90.0):
    if lin == 'quad4':
        acilar = _kose_acilari(P, ((0, 1, 2, 3),), isaretli2b=True)
    else:
        acilar = _kose_acilari(P, HEX_FACES, isaretli2b=False)
    tmax = np.max(acilar, axis=1)
    tmin = np.min(acilar, axis=1)
    s = np.maximum((tmax - theta_e) / (180.0 - theta_e),
                   (theta_e - tmin) / theta_e)
    gecersiz = ~np.isfinite(s) | (olcu <= 0.0)
    return np.where(gecersiz, 1.0, np.clip(s, 0.0, 1.0))


def _skew(P, lin, olcu):
    if lin == 'tet4':
        return _skew_tet(P, olcu)
    if lin == 'tri3':
        return _skew_tri(P, olcu)
    with np.errstate(invalid='ignore'):
        return _skew_esaci(P, lin, olcu)


def skewness(nodes, elems, kind) -> np.ndarray:
    """ANSYS Skewness (0 = eşkenar … 1 = dejenere); yöntem ``SKEWNESS_METHOD``."""
    P, lin, _, _ = _hazirla(nodes, elems, kind)
    return _skew(P, lin, _olcu(P, lin))


def skewness_band(values) -> np.ndarray:
    """K3 bant etiketleri (``SKEWNESS_BANDS``; sınır üst bantta dahil)."""
    v = np.asarray(values, dtype=float)
    if not np.all(np.isfinite(v)):
        raise MeshQualityError('skewness değerleri sonlu olmalı')
    out = np.full(v.shape, 'degenerate', dtype=object)
    atandi = v >= 1.0 - _BANT_TOL
    for ust, etiket in reversed(SKEWNESS_BANDS):
        maske = v <= ust + _BANT_TOL
        out[maske] = etiket
    out[np.abs(v) <= _BANT_TOL] = 'equilateral'
    out[atandi] = 'degenerate'
    return out


# ---------------------------------------------------------------------------
# Orthogonal quality (K2) — yalnız 3B hücre
# ---------------------------------------------------------------------------
def _yuz_vektorleri(P, lin):
    """Dış alan vektörleri (E, F, 3) ve yüz merkezleri (E, F, 3)."""
    if lin == 'tet4':
        A, M = [], []
        for a, b, c in TET_FACES:
            # topology: köşe sırası İÇE bakar -> dış normal = −½ (b−a)×(c−a)
            A.append(-0.5 * np.cross(P[:, b] - P[:, a], P[:, c] - P[:, a]))
            M.append((P[:, a] + P[:, b] + P[:, c]) / 3.0)
        return np.stack(A, axis=1), np.stack(M, axis=1)
    A, M = [], []
    for yuz in HEX_FACES:
        Q = P[:, list(yuz)]                                  # (E, 4, 3)
        A.append(-0.5 * np.cross(Q[:, 2] - Q[:, 0], Q[:, 3] - Q[:, 1]))
        agirlik = np.zeros(P.shape[0])
        topl = np.zeros((P.shape[0], 3))
        s = _QUAD_ISARET
        for sx in (-_G2, _G2):
            for sy in (-_G2, _G2):
                N = 0.25 * (1 + sx * s[:, 0]) * (1 + sy * s[:, 1])
                dNx = 0.25 * s[:, 0] * (1 + sy * s[:, 1])
                dNy = 0.25 * s[:, 1] * (1 + sx * s[:, 0])
                tx = np.einsum('a,eai->ei', dNx, Q)
                ty = np.einsum('a,eai->ei', dNy, Q)
                w = np.linalg.norm(np.cross(tx, ty), axis=1)
                agirlik += w
                topl += w[:, None] * np.einsum('a,eai->ei', N, Q)
        with np.errstate(divide='ignore', invalid='ignore'):
            M.append(np.where(agirlik[:, None] > 0.0, topl / agirlik[:, None],
                              Q.mean(axis=1)))
    return np.stack(A, axis=1), np.stack(M, axis=1)


def _komsular(C, lin):
    """(E, F) komşu eleman indeksi (sınırda −1). Manifold olmayan → hata."""
    yuzler = TET_FACES if lin == 'tet4' else HEX_FACES
    E = C.shape[0]
    F = len(yuzler)
    anahtar = np.stack([np.sort(C[:, list(y)], axis=1) for y in yuzler],
                       axis=1).reshape(E * F, -1)
    sira = np.lexsort(anahtar.T[::-1])
    s = anahtar[sira]
    esit = np.all(s[1:] == s[:-1], axis=1)
    if esit.size > 1 and np.any(esit[1:] & esit[:-1]):
        raise MeshQualityError(
            'manifold olmayan ağ: aynı yüz üç ya da daha fazla elemanda')
    komsu = np.full(E * F, -1, dtype=np.int64)
    i = np.nonzero(esit)[0]
    a, b = sira[i], sira[i + 1]
    komsu[a] = b // F
    komsu[b] = a // F
    return komsu.reshape(E, F)


def _kos(u, v):
    nu = np.linalg.norm(u, axis=-1)
    nv = np.linalg.norm(v, axis=-1)
    with np.errstate(divide='ignore', invalid='ignore'):
        k = np.einsum('...i,...i->...', u, v) / (nu * nv)
    return np.where((nu > 0.0) & (nv > 0.0), k, -np.inf)


def _oq(P, lin, C, olcu, skew):
    if SPATIAL_DIM[lin] != 3:
        raise UnsupportedMetricError(
            'orthogonal quality yalnız 3B hücrelerde tanımlı (K2 2B yüz '
            'paragrafı A2 belgesine işlenmedi — uydurulmaz)')
    A, Mf = _yuz_vektorleri(P, lin)
    merkez = _merkez(P, lin)
    komsu = _komsular(C, lin)
    kf = _kos(A, Mf - merkez[:, None, :])                     # (E, F)
    cn = merkez[np.where(komsu >= 0, komsu, 0)]               # (E, F, 3)
    kc = _kos(A, cn - merkez[:, None, :])
    kc = np.where(komsu >= 0, kc, np.inf)                     # sınır: yalnız f
    orto = np.min(np.minimum(kf, kc), axis=1)
    if lin == 'tet4':
        orto = np.minimum(orto, 1.0 - skew)
    kirpilan = (orto < 0.0) & (olcu > 0.0)
    oq = np.where(olcu > 0.0, np.clip(orto, 0.0, 1.0), 0.0)
    return oq, int(np.count_nonzero(kirpilan))


def orthogonal_quality(nodes, elems, kind) -> np.ndarray:
    """ANSYS Orthogonal Quality (0 en kötü … 1 en iyi); yalnız 3B."""
    P, lin, C, _ = _hazirla(nodes, elems, kind)
    olcu = _olcu(P, lin)
    skew = _skew(P, lin, olcu) if lin == 'tet4' else None
    return _oq(P, lin, C, olcu, skew)[0]


# ---------------------------------------------------------------------------
# Toplu rapor
# ---------------------------------------------------------------------------
def _istatistik(v, daha_iyi):
    v = np.asarray(v, dtype=float)
    en_kotu = int(np.argmin(v) if daha_iyi == 'higher' else np.argmax(v))
    return {'min': float(v.min()), 'max': float(v.max()),
            'mean': float(v.mean()), 'std': float(v.std()),
            'worst_element': en_kotu, 'worst_value': float(v[en_kotu]),
            'better': daha_iyi}


def mesh_quality(nodes, elems, kind) -> dict:
    """Üç ölçütün değerleri + istatistik + en kötü eleman + künye.

    Dönüş alanları: ``kind``, ``linear_kind``, ``corner_nodes_only``,
    ``n_elems``, ``measure`` (işaretli alan/hacim), ``nonpositive`` (bool
    maske), ``n_nonpositive``, ``metrics{ad: {values, stats, method,
    source}}``, ``skewness_band_counts``, ``orthogonal_quality_clipped``
    (3B), ``worst_centroid`` (ölçüt başına en kötü elemanın köşe ortalaması,
    m). 2B türlerde ``orthogonal_quality`` anahtarı YOKTUR ve
    ``unsupported`` listesi nedeni taşır.
    """
    P, lin, C, _ = _hazirla(nodes, elems, kind)
    olcu = _olcu(P, lin)
    skew = _skew(P, lin, olcu)
    eq = _eq(P, lin, olcu)
    metrics = {
        'skewness': {'values': skew, 'stats': _istatistik(skew, 'lower'),
                     'method': SKEWNESS_METHOD[lin],
                     'source': SOURCES['skewness']},
        'element_quality': {'values': eq, 'stats': _istatistik(eq, 'higher'),
                            'method': 'C*measure/edge_sum',
                            'source': SOURCES['element_quality']},
    }
    out = {'kind': kind, 'linear_kind': lin,
           'corner_nodes_only': kind != lin, 'n_elems': int(P.shape[0]),
           'measure': olcu, 'nonpositive': olcu <= 0.0,
           'n_nonpositive': int(np.count_nonzero(olcu <= 0.0)),
           'metrics': metrics, 'unsupported': []}
    if SPATIAL_DIM[lin] == 3:
        oq, kirpilan = _oq(P, lin, C, olcu, skew if lin == 'tet4' else None)
        metrics['orthogonal_quality'] = {
            'values': oq, 'stats': _istatistik(oq, 'higher'),
            'method': ('min(orthogonality, 1-skewness)' if lin == 'tet4'
                       else 'orthogonality'),
            'source': SOURCES['orthogonal_quality']}
        out['orthogonal_quality_clipped'] = kirpilan
    else:
        out['unsupported'].append(
            {'metric': 'orthogonal_quality',
             'reason': '2B yüz tanımı kaynaktan işlenmedi (K2 2B paragrafı)'})
    etiket, sayi = np.unique(skewness_band(skew), return_counts=True)
    out['skewness_band_counts'] = {str(e): int(s) for e, s in zip(etiket, sayi)}
    out['worst_centroid'] = {
        ad: P[m['stats']['worst_element']].mean(axis=0).tolist()
        for ad, m in metrics.items()}
    return out
