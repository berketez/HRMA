"""3.0.7 TANK-GEOMETRİ — doluluğa göre sıvı kütle özellikleri (TANK §C).

Tasarım: ``docs/tasarim/v307/TANK_GEOMETRI_TASARIM.md`` §C (kulvar K3a,
KARTLAR K3 kalem 4). Sözleşme: ``hrma.analysis.slosh_tablo`` (doluluk
ızgarası, sebep kodları, profil nokta sınırı TEK YERDE oradadır; bu modül
yalnız içe aktarır).

Girdi: tank çerçevesinde (r, z) iç profili [m]. z tank simetri ekseni,
sıfır en alt iç nokta, yukarı (buruna doğru) pozitif (sözleşme §F.1).
Profil parçalı doğrusaldır; her parça bir kesik koni. İlk ve son nokta
eksen üzerindedir (r = 0); düz baş, eksene inen yatay bir parçadır.

Büyüklükler (h serbest yüzey yüksekliği, ρ sıvı yoğunluğu):

==============================  ==========================================  =====
Büyüklük                        İfade                                       Derece
==============================  ==========================================  =====
V(h)                            ∫₀ʰ π r(z)² dz                              2
z_km(h)                         (1/V) ∫₀ʰ π r² z dz                          3
I_km,donmuş(h) (enine)          ρ ∫₀ʰ π r² [ r²/4 + (z − z_km)² ] dz         4
I_eksenel,donmuş(h)             ρ ∫₀ʰ π r⁴/2 dz                             4
A_yüzey(h), R_yüzey(h)          π r(h)², r(h)                               —
==============================  ==========================================  =====

Enine eylemsizlik: dz kalınlıklı r yarıçaplı diskin kendi çapına göre
eylemsizliği (1/4) dm r² ile paralel eksen terimi dm (z − z_km)²'nin
toplamı. Eksenel: diskin kendi eksenine göre (1/2) dm r².

Kareleme: her parça 3 noktalı Gauss–Legendre ile alınır. r(z) parça içinde
doğrusal olduğundan integrandların derecesi ≤ 4'tür; n noktalı
Gauss–Legendre 2n − 1 = 5. dereceye kadar TAMDIR (Abramowitz & Stegun 1964,
§25.4.29–25.4.30, Tablo 25.4, n = 3). Bu yüzden sonuç, verilen parçalı
doğrusal profil için kareleme hatası taşımaz; kalan tek hata profilin
gerçek yüzeyi temsil hatasıdır (ağ inceltmesiyle ikinci mertebeden kapanır,
``tests/test_tank_mass_properties.py``).

Doluluk → h: V(h) = doluluk · V_iç denkleminin kökü. V(h) monoton artar;
kök, kökü içeren parçada ikiye bölmeyle bulunur, tolerans 10⁻¹² V_iç
(TANK §C).

Kesit yarıçapı r(h): h bir yatay parçanın (omuz, düz baş) tam üstüne
düşerse r(h) aşağıdan sınır değeridir (h'nin altındaki parçanın üst ucu).
"""

from __future__ import annotations

import math
import numbers

import numpy as np

from hrma.analysis.slosh_tablo import (
    DOLULUK_IZGARASI,
    OKUYUCU_HATA_KODLARI,
    PROFIL_NOKTA_SINIRI,
    SEBEP_KODLARI,
)

# ---------------------------------------------------------------------------
# Kareleme: 3 noktalı Gauss–Legendre, [-1, 1] üzerinde.
# Abramowitz & Stegun (1964) Tablo 25.4, n = 3: düğümler 0, ±√(3/5);
# ağırlıklar 8/9, 5/9. 2n − 1 = 5. dereceye kadar tam.
# ---------------------------------------------------------------------------
GAUSS_DUGUMLERI = np.array([-math.sqrt(3.0 / 5.0), 0.0,
                            math.sqrt(3.0 / 5.0)])
GAUSS_AGIRLIKLARI = np.array([5.0 / 9.0, 8.0 / 9.0, 5.0 / 9.0])

#: Doluluk → h kök bulmasının hacim toleransı, V_iç'e göre bağıl (TANK §C).
DOLULUK_KOK_BAGIL_TOL = 1e-12
#: İkiye bölme adım sınırı. 2⁻²⁰⁰ ≪ çift duyarlık; sınır yalnız sonsuz
#: döngüye karşı korumadır. HRMA seçimi.
DOLULUK_KOK_ADIM_SINIRI = 200


class ProfilHatasi(ValueError):
    """Profil kapısı reddi (TANK §B.4) — makine-okur ayrıntıyla.

    ``sebep``: ``slosh_tablo.SEBEP_KODLARI`` içinden bir kod (kapı reddi)
    ya da ``None``. ``okuma_kodu``: sözleşme okuyucusunun hata türü
    (``SloshTabloHatasi.kod`` sözlüğü: ``BOYUT_SINIRI``, ``DEGER_GECERSIZ``,
    ``TUR_HATASI``) ya da ``None``. İkisinden biri doludur.
    ``ayrinti``: alt neden (metin anahtarının son parçası).
    """

    def __init__(self, mesaj, *, ayrinti, sebep=None, okuma_kodu=None,
                 parametreler=None):
        super().__init__(mesaj)
        if (sebep is None) == (okuma_kodu is None):
            raise TypeError('ProfilHatasi: sebep ya da okuma_kodu, '
                            'yalnız biri verilir')
        if sebep is not None and sebep not in SEBEP_KODLARI:
            raise TypeError(f'ProfilHatasi: sözleşmede olmayan kod {sebep!r}')
        # v307-2 (K6): okuyucu hata türü sözleşmenin adlı sabitlerinden.
        if okuma_kodu is not None and okuma_kodu not in OKUYUCU_HATA_KODLARI:
            raise TypeError(f'ProfilHatasi: sözleşmede olmayan okuyucu hata '
                            f'türü {okuma_kodu!r}')
        self.sebep = sebep
        self.okuma_kodu = okuma_kodu
        self.ayrinti = ayrinti
        self.parametreler = dict(parametreler or {})


def _sayi_kapisi(deger, ad, *, pozitif=False):
    if isinstance(deger, (bool, np.bool_)) or not isinstance(deger,
                                                            numbers.Real):
        raise ValueError(f'{ad}: sayı bekleniyordu ({type(deger).__name__})')
    f = float(deger)
    if not math.isfinite(f):
        raise ValueError(f'{ad}: sonlu olmayan sayı')
    if pozitif and not f > 0.0:
        raise ValueError(f'{ad}: pozitif olmalı ({f!r})')
    return f


# ---------------------------------------------------------------------------
# Profil kapısı (TANK §B.4, (r, z) profil)
# ---------------------------------------------------------------------------
def profil_dogrula(profil):
    """(r, z) profilini denetler; geçerse (K, 2) float64 dizi döndürür.

    Kurallar (TANK §B.4):
      * en az 3, en çok ``slosh_tablo.PROFIL_NOKTA_SINIRI`` nokta; sonlu
        sayılar; r ≥ 0;
      * uçlar eksende: r[0] = r[-1] = 0 (düz baş, eksene inen yatay
        parçadır); değilse ``YUZEY_KAPALI_DEGIL``;
      * z azalmayan; azalırsa ``PROFIL_TEK_DEGERLI_DEGIL`` (aynı z'de iki iç
        yüzey);
      * iç düğüm eksende değil (r > 0): eksene değen iç düğüm hacmi iki
        parçaya böler;
      * kendini kesmez: z azalmayan bir çoklu çizgide kesişme yalnız aynı z
        düzeyindeki yatay koşuda geri dönüşle olur; yatay koşuda r kesin
        monoton olmalı, sıfır boylu parça olmamalı;
      * H_iç > 0.

    Uçlar dışında hiçbir nokta düzeltilmez, eklenmez, atılmaz.
    """
    try:
        p = np.asarray(profil, dtype=float)
    except (TypeError, ValueError) as exc:
        raise ProfilHatasi(f'profil sayıya çevrilemedi: {exc}',
                           okuma_kodu='TUR_HATASI',
                           ayrinti='profil_sayi_degil') from None
    if p.ndim != 2 or p.shape[1] != 2:
        raise ProfilHatasi('profil (K, 2) biçiminde [r, z] çiftleri olmalı',
                           okuma_kodu='TUR_HATASI', ayrinti='profil_bicimi')
    k = p.shape[0]
    if k > PROFIL_NOKTA_SINIRI:
        raise ProfilHatasi(
            f'profil {k} nokta; sınır {PROFIL_NOKTA_SINIRI}',
            okuma_kodu='BOYUT_SINIRI', ayrinti='profil_nokta_siniri',
            parametreler={'nokta': int(k), 'sinir': PROFIL_NOKTA_SINIRI})
    if k < 3:
        raise ProfilHatasi('profil en az 3 nokta olmalı',
                           okuma_kodu='DEGER_GECERSIZ', ayrinti='profil_az_nokta',
                           parametreler={'nokta': int(k)})
    if not np.all(np.isfinite(p)):
        raise ProfilHatasi('profilde sonlu olmayan sayı var',
                           okuma_kodu='DEGER_GECERSIZ', ayrinti='sonlu_olmayan')
    r, z = p[:, 0], p[:, 1]
    if np.any(r < 0.0):
        i = int(np.argmax(r < 0.0))
        raise ProfilHatasi('profilde negatif yarıçap',
                           okuma_kodu='DEGER_GECERSIZ', ayrinti='negatif_yaricap',
                           parametreler={'satir': i})
    H = float(z[-1] - z[0])
    R_ref = float(r.max())
    if not (H > 0.0 and R_ref > 0.0):
        raise ProfilHatasi('profilin yüksekliği ya da yarıçapı sıfır',
                           okuma_kodu='DEGER_GECERSIZ', ayrinti='boyut_sifir',
                           parametreler={'H_m': H, 'R_ref_m': R_ref})
    if r[0] != 0.0 or r[-1] != 0.0:
        uc = 'alt' if r[0] != 0.0 else 'ust'
        raise ProfilHatasi('profil eksende başlayıp eksende bitmeli',
                           sebep='YUZEY_KAPALI_DEGIL', ayrinti='bas_kapanmiyor',
                           parametreler={'uc': uc})
    dz = np.diff(z)
    if np.any(dz < 0.0):
        i = int(np.argmax(dz < 0.0))
        raise ProfilHatasi('profilde z azalıyor (aynı z düzeyinde iki iç '
                           'yüzey)', sebep='PROFIL_TEK_DEGERLI_DEGIL',
                           ayrinti='z_monoton_degil',
                           parametreler={'satir': i + 1, 'z_m': float(z[i + 1])})
    if np.any(r[1:-1] == 0.0):
        i = 1 + int(np.argmax(r[1:-1] == 0.0))
        raise ProfilHatasi('profilin iç düğümü eksende',
                           sebep='PROFIL_TEK_DEGERLI_DEGIL',
                           ayrinti='ic_dugum_eksende',
                           parametreler={'satir': i, 'z_m': float(z[i])})
    dr = np.diff(r)
    yatay = dz == 0.0
    if np.any(yatay & (dr == 0.0)):
        i = int(np.argmax(yatay & (dr == 0.0)))
        raise ProfilHatasi('profilde sıfır boylu parça (yinelenen nokta)',
                           sebep='PROFIL_TEK_DEGERLI_DEGIL',
                           ayrinti='kendini_kesiyor',
                           parametreler={'satir': i + 1, 'z_m': float(z[i])})
    # Aynı yatay koşuda (ardışık dz == 0 parçaları) dr işareti değişirse
    # çizgi kendi üstüne geri döner.
    isaret = np.sign(dr)
    for i in range(1, len(dz)):
        if yatay[i] and yatay[i - 1] and isaret[i] != isaret[i - 1]:
            raise ProfilHatasi('profil yatay koşuda geri dönüyor (kendini '
                               'kesiyor)', sebep='PROFIL_TEK_DEGERLI_DEGIL',
                               ayrinti='kendini_kesiyor',
                               parametreler={'satir': i + 1,
                                             'z_m': float(z[i])})
    return p.copy()


# ---------------------------------------------------------------------------
# Parça integralleri
# ---------------------------------------------------------------------------
def _parca_karesi(r_a, z_a, r_b, z_b, z_ust):
    """[z_a, min(z_b, z_ust)] aralığında Gauss düğümleri, ağırlıkları ve r.

    Diziler parça boyuncadır (vektörel). Yatay parça (dz = 0) ve aralık
    dışı parça sıfır ağırlık alır.
    """
    dz = z_b - z_a
    z_e = np.minimum(z_b, z_ust)
    gecerli = (dz > 0.0) & (z_e > z_a)
    yarim = np.where(gecerli, 0.5 * (z_e - z_a), 0.0)
    orta = 0.5 * (z_e + z_a)
    zg = orta[:, None] + yarim[:, None] * GAUSS_DUGUMLERI[None, :]
    egim = np.where(dz > 0.0, (r_b - r_a) / np.where(dz > 0.0, dz, 1.0), 0.0)
    rg = r_a[:, None] + egim[:, None] * (zg - z_a[:, None])
    wg = yarim[:, None] * GAUSS_AGIRLIKLARI[None, :]
    return zg, rg, wg


def kesit_yaricapi(profil, h):
    """r(h): h yüksekliğindeki iç kesit yarıçapı (aşağıdan sınır)."""
    p = np.asarray(profil, dtype=float)
    r, z = p[:, 0], p[:, 1]
    dz = np.diff(z)
    adaylar = np.nonzero((dz > 0.0) & (z[:-1] < h) & (h <= z[1:]))[0]
    if adaylar.size == 0:
        raise ValueError(f'h = {h!r} profilin (0, H] aralığında değil')
    j = int(adaylar[-1])
    t = (h - z[j]) / dz[j]
    return float(r[j] + t * (r[j + 1] - r[j]))


def kesit_ozellikleri(profil, rho_kg_m3, h_m):
    """Verilen h için sıvı kütle özellikleri (donmuş sıvı)."""
    p = profil_dogrula(profil)
    rho = _sayi_kapisi(rho_kg_m3, 'rho_kg_m3', pozitif=True)
    h = _sayi_kapisi(h_m, 'h_m', pozitif=True)
    r, z = p[:, 0], p[:, 1]
    H = float(z[-1] - z[0])
    if z[0] != 0.0:
        raise ValueError('profil tank çerçevesinde değil: en alt nokta z = 0 '
                         'olmalı (sözleşme §F.1)')
    if h > H:
        raise ValueError(f'h = {h!r} > H_iç = {H!r}')
    zg, rg, wg = _parca_karesi(r[:-1], z[:-1], r[1:], z[1:], h)
    alan = math.pi * rg * rg
    V = float(np.sum(wg * alan))
    if not V > 0.0:
        raise ValueError(f'h = {h!r} yüksekliğinde sıvı hacmi sıfır')
    z_km = float(np.sum(wg * alan * zg)) / V
    I_km = rho * float(np.sum(wg * alan * (0.25 * rg * rg
                                            + (zg - z_km) ** 2)))
    I_eks = rho * float(np.sum(wg * alan * 0.5 * rg * rg))
    R_yuzey = kesit_yaricapi(p, h)
    return {
        'h_m': h,
        'V_sivi_m3': V,
        'm_sivi_kg': rho * V,
        'z_km_m': z_km,
        'I_km_donmus_kgm2': I_km,
        'I_eksenel_donmus_kgm2': I_eks,
        'A_yuzey_m2': math.pi * R_yuzey * R_yuzey,
        'R_yuzey_m': R_yuzey,
    }


def _birikimli_hacim(p):
    """Düğümlerdeki birikimli hacim V(z_k) (k = 0..K-1)."""
    r, z = p[:, 0], p[:, 1]
    zg, rg, wg = _parca_karesi(r[:-1], z[:-1], r[1:], z[1:], z[-1])
    parca = np.sum(wg * math.pi * rg * rg, axis=1)
    return np.concatenate(([0.0], np.cumsum(parca)))


def ic_hacim(profil):
    """V_iç: profilin eksen etrafında döndürülmesiyle elde edilen hacim."""
    p = profil_dogrula(profil)
    return float(_birikimli_hacim(p)[-1])


def doluluk_yuksekligi(profil, doluluk):
    """V(h) = doluluk · V_iç denkleminin kökü h [m] (ikiye bölme)."""
    p = profil_dogrula(profil)
    f = _sayi_kapisi(doluluk, 'doluluk')
    if not 0.0 < f < 1.0:
        raise ValueError(f'doluluk (0, 1) aralığında olmalı ({f!r})')
    return _kok(p, _birikimli_hacim(p), f)


def _kok(p, birikimli, f):
    r, z = p[:, 0], p[:, 1]
    V_ic = float(birikimli[-1])
    hedef = f * V_ic
    tol = DOLULUK_KOK_BAGIL_TOL * V_ic
    # Hedefi içeren ilk hacimli parça: birikimli[j] < hedef ≤ birikimli[j+1]
    j = int(np.searchsorted(birikimli, hedef, side='left')) - 1
    j = min(max(j, 0), len(z) - 2)
    while z[j + 1] - z[j] <= 0.0:       # yatay parça hacim taşımaz
        j += 1
    ra, za, rb, zb = r[j:j + 1], z[j:j + 1], r[j + 1:j + 2], z[j + 1:j + 2]
    taban = float(birikimli[j])

    def V(zz):
        zg, rg, wg = _parca_karesi(ra, za, rb, zb, zz)
        return taban + float(np.sum(wg * math.pi * rg * rg))

    lo, hi = float(za[0]), float(zb[0])
    for _ in range(DOLULUK_KOK_ADIM_SINIRI):
        orta = 0.5 * (lo + hi)
        v = V(orta)
        if abs(v - hedef) <= tol:
            return orta
        if v < hedef:
            lo = orta
        else:
            hi = orta
        if hi - lo <= 0.0:
            break
    orta = 0.5 * (lo + hi)
    if abs(V(orta) - hedef) <= tol:
        return orta
    raise ArithmeticError(
        f'doluluk {f!r} için h kökü {DOLULUK_KOK_ADIM_SINIRI} adımda '
        f'{DOLULUK_KOK_BAGIL_TOL:g} V_iç toleransına inmedi')


def kutle_ozellikleri(profil, rho_kg_m3, doluluklar):
    """Doluluk listesi için sıvı kütle özellikleri tablosu.

    Döndürür: ``{'geometri': {'R_ref_m', 'H_ic_m', 'V_ic_m3'},
    'satirlar': [{'doluluk', 'h_m', 'V_sivi_m3', 'm_sivi_kg', 'z_km_m',
    'I_km_donmus_kgm2', 'I_eksenel_donmus_kgm2', 'A_yuzey_m2',
    'R_yuzey_m'}, ...]}``. Alan adları sözleşmenin
    ``slosh_tablo.SATIR_GEOMETRI`` sütunlarıdır.
    """
    p = profil_dogrula(profil)
    rho = _sayi_kapisi(rho_kg_m3, 'rho_kg_m3', pozitif=True)
    if p[0, 1] != 0.0:
        raise ValueError('profil tank çerçevesinde değil: en alt nokta z = 0 '
                         'olmalı (sözleşme §F.1)')
    if isinstance(doluluklar, (str, bytes)) or not hasattr(doluluklar,
                                                          '__iter__'):
        raise ValueError('doluluklar bir sayı listesi olmalı')
    dl = [_sayi_kapisi(d, 'doluluk') for d in doluluklar]
    if not dl:
        raise ValueError('doluluk listesi boş')
    for d in dl:
        if not 0.0 < d < 1.0:
            raise ValueError(f'doluluk (0, 1) aralığında olmalı ({d!r})')
    birikimli = _birikimli_hacim(p)
    satirlar = []
    for d in dl:
        h = _kok(p, birikimli, d)
        satir = {'doluluk': d}
        satir.update(kesit_ozellikleri(p, rho, h))
        satirlar.append(satir)
    return {
        'geometri': {'R_ref_m': float(p[:, 0].max()),
                     'H_ic_m': float(p[-1, 1] - p[0, 1]),
                     'V_ic_m3': float(birikimli[-1])},
        'satirlar': satirlar,
    }


def kutle_ozellikleri_tablosu(profil, rho_kg_m3):
    """Sözleşmenin 29 noktalı doluluk ızgarasında kütle özellikleri."""
    return kutle_ozellikleri(profil, rho_kg_m3, DOLULUK_IZGARASI)


# ===========================================================================
# 3.1.0 A1 TANK BAŞLIĞI — tek tank tanımı: iç meridyen eğrisi
# ===========================================================================
#
# Kart CV-9 (docs/tasarim/cad-v2/B3_kartlar.md) ve B1 §4: boyutlandırma,
# kütle ve CAD üç ayrı başlık sayıyordu. Bu bölüm tankın TEK geometrisidir;
# boyutlandırma (``liquid_rocket_engine._design_propellant_tanks``), kabuk
# kütlesi, STEP / STL / ağ (``cad_visualization.tank_shell_geometry_mm``)
# ve çalkantı profili aynı eğriyi okur.
#
# İç eğri: silindir (R, L_s) + iki başlık.
#   2:1 elips      yarım elipsoid, iç derinlik h = R/2
#   yarım küre     h = R
#   düz            h = 0
#   profil         kullanıcının (r, z) iç profili (tank geometrisi dosyası)
#
# Başlık hacmi (yarım elipsoid): V_b = (2/3)·π·R²·h.
# Kap boyu: H_iç = L_s + 2h; dış toplam boy = H_iç + 2·t_başlık.
#
# Kabuk hacmi: et iç yüzeye DİKTİR (dış yüz iç eğrinin paralel eğrisi), yani
# UG-32'nin istediği kalınlık her noktada vardır. C1 sürekli dışbükey
# cismin t kadar şişirilmiş hacim farkı Steiner bağıntısıyla TAM:
#     ΔV(t) = A·t + M·t² + (4/3)·π·t³
# A: yüzey alanı, M: ortalama eğriliğin yüzey integrali. Yassı küremsi
# (yarı eksenler R, R, h; h < R):
#     A = 2πR² + (π·h²/e)·ln[(1+e)/(1−e)],  e = √(1 − h²/R²)
#     M = 2π·[ h + R²·arccos(h/R)/√(R² − h²) ]
# A bağıntısı NASA SP-125 (Huzel & Huang 1967) Denk. (8-23), s. 338 (iki uç
# için). M bağıntısı: ortalama eğrilik integrali; küre sınırı h → R'de
# M → 4πR ve A → 4πR² (küre kabuğunun açılımı) verir. İki bağıntı da
# ``tests/test_cv9_tank.py``de gerçek katının hacmiyle sınanır.
# Silindir–elips birleşimi C1'dir (ekvatorda teğet eksene paralel), bu yüzden
# başlık payı ile gövde payı toplanır; aradaki halka iki payda sayılmaz.

from dataclasses import dataclass, field  # noqa: E402  (bölüm bağımsız)
from functools import lru_cache  # noqa: E402

HEAD_FLAT = 'flat'
HEAD_ELLIPSOIDAL = 'ellipsoidal_2_1'
HEAD_HEMISPHERICAL = 'hemispherical'
HEAD_PROFILE = 'profile'
#: Kullanıcının seçebildiği başlıklar. ``ellipsoidal_2_1`` ve
#: ``hemispherical`` adları ``pressure_vessel.HEAD_TYPES`` ile AYNIDIR.
TANK_HEAD_TYPES = (HEAD_ELLIPSOIDAL, HEAD_HEMISPHERICAL, HEAD_FLAT,
                   HEAD_PROFILE)
#: Başlık iç derinliği / iç yarıçap. 2:1 elipste büyük eksen küçük eksenin
#: iki katıdır (ASME VIII-1 UG-32(d) tanımı): h = D/4 = R/2.
HEAD_DEPTH_TO_RADIUS = {HEAD_FLAT: 0.0, HEAD_ELLIPSOIDAL: 0.5,
                        HEAD_HEMISPHERICAL: 1.0}

#: Bir başlık yayının parça sayısı (parametre açısında eşit adım). ÖLÇÜLDÜ
#: (R = 170 mm, L/D = 2,5): 48 parçada çokgen profilin hacmi kapalı biçimden
#: bağıl 3,6e-5 küçük. HRMA seçimi (kabul ölçütü K7: ≤ 1e-4).
HEAD_ARC_SAMPLES = 48

#: ASME VIII-1 UG-32(d): bağıntı ts/L ≥ 0,002 için geçerlidir (L = 0,90·D
#: eşdeğer taç yarıçapı); altında Zorunlu Ek 1-4(f) (dirsek burkulması)
#: ayrıca istenir. HRMA Ek 1-4(f)'yi çözmez, eti bu sınırın üstünde tutar.
#: Kaynak ikincil (kod metninin aktarımları); asıl sayfa doğrulanmadı.
UG32_MIN_T_OVER_L = 0.002
UG32_ELLIPSOIDAL_CROWN_TO_D = 0.90
#: ASME VIII-1 UG-32(f): yarım küre bağıntısı t ≤ 0,356·L için. Sayfa
#: doğrulanmadı.
UG32_HEMI_MAX_T_OVER_L = 0.356


class TankGeometryError(ValueError):
    """Tank geometrisi kurulamadı (adlı neden; fail-closed)."""

    def __init__(self, message, *, reason, field=None):
        super().__init__(message)
        self.reason = reason
        self.field = field


def _oblate_area_m2(a, b):
    e = math.sqrt(1.0 - (b / a) ** 2)
    return (2.0 * math.pi * a * a
            + math.pi * b * b / e * math.log((1.0 + e) / (1.0 - e)))


def _oblate_mean_curvature_m(a, b):
    return 2.0 * math.pi * (b + a * a * math.acos(b / a)
                            / math.sqrt(a * a - b * b))


def head_pair_surface(head_type, radius_m):
    """İki başlığın toplam iç yüzey alanı ve ortalama eğrilik integrali.

    ``(A [m²], M [m])``; düz başlıkta tanımlı değildir (köşe C1 değil).
    """
    R = float(radius_m)
    if head_type == HEAD_HEMISPHERICAL:
        return 4.0 * math.pi * R * R, 4.0 * math.pi * R
    if head_type == HEAD_ELLIPSOIDAL:
        h = HEAD_DEPTH_TO_RADIUS[head_type] * R
        return _oblate_area_m2(R, h), _oblate_mean_curvature_m(R, h)
    raise TankGeometryError(f'no smooth head surface for {head_type!r}',
                            reason='head_type_not_smooth')


def cylinder_length_from_equivalent(head_type, radius_m, equivalent_length_m):
    """Silindirik gövde boyu L_s: iki başlık + gövde, aynı R'de düz uçlu
    L_eş silindirinin hacmini tutar (V = π·R²·L_eş).

    L_s = L_eş − 2·(2/3)·h. Düz başlıkta L_s = L_eş (bit aynı).
    """
    k = HEAD_DEPTH_TO_RADIUS.get(head_type)
    if k is None:
        raise TankGeometryError(f'unknown tank head type {head_type!r}',
                                reason='unknown_head_type')
    if k == 0.0:
        return float(equivalent_length_m)
    Ls = float(equivalent_length_m) - 4.0 / 3.0 * k * float(radius_m)
    if not Ls > 0.0:
        raise TankGeometryError(
            f'the two {head_type} heads already hold more than the required '
            f'volume at this diameter (barrel length {Ls:.4g} m); raise the '
            'length/diameter ratio', reason='no_barrel_length')
    return Ls


@dataclass(frozen=True)
class TankMeridian:
    """Tankın tek geometrisi (SI). ``z``: alt iç kutuptan yukarı (burna).

    ``profile_rz_m`` yalnız ``head_type = 'profile'`` içindir; o durumda
    ``cylinder_length_m`` 0'dır ve et (``wall_m``) her yerde aynıdır.
    """

    head_type: str
    radius_m: float
    cylinder_length_m: float
    wall_m: float
    head_m: float
    profile_rz_m: tuple = field(default=None, repr=False)

    def __post_init__(self):
        if self.head_type not in TANK_HEAD_TYPES:
            raise TankGeometryError(f'unknown tank head type '
                                    f'{self.head_type!r}',
                                    reason='unknown_head_type')
        for ad in ('radius_m', 'wall_m', 'head_m'):
            v = getattr(self, ad)
            if not (math.isfinite(v) and v > 0.0):
                raise TankGeometryError(f'{ad} must be finite and positive '
                                        f'({v!r})', reason='not_positive',
                                        field=ad)
        if self.head_type == HEAD_PROFILE:
            if self.profile_rz_m is None:
                raise TankGeometryError('the profile head type needs the '
                                        'inner (r, z) profile',
                                        reason='profile_missing')
        elif not (math.isfinite(self.cylinder_length_m)
                  and self.cylinder_length_m > 0.0):
            raise TankGeometryError('the cylindrical barrel has no length',
                                    reason='no_barrel_length',
                                    field='cylinder_length_m')

    # --- ölçüler -----------------------------------------------------------
    @property
    def head_depth_m(self):
        return HEAD_DEPTH_TO_RADIUS.get(self.head_type, 0.0) * self.radius_m

    @property
    def inner_length_m(self):
        if self.head_type == HEAD_PROFILE:
            return float(self.profile_rz_m[-1][1] - self.profile_rz_m[0][1])
        return self.cylinder_length_m + 2.0 * self.head_depth_m

    @property
    def inner_volume_m3(self):
        if self.head_type == HEAD_PROFILE:
            return ic_hacim(self.profile_rz_m)
        return (math.pi * self.radius_m ** 2
                * (self.cylinder_length_m + 4.0 / 3.0 * self.head_depth_m))

    @property
    def overall_length_m(self):
        if self.head_type == HEAD_PROFILE:
            z = [p[1] for p in self.outer_profile_rz()]
            return max(z) - min(z)
        return self.inner_length_m + 2.0 * self.head_m

    @property
    def outer_diameter_m(self):
        t = (self.wall_m if self.head_type in (HEAD_FLAT, HEAD_PROFILE)
             else max(self.wall_m, self.head_m))
        return 2.0 * (self.radius_m + t)

    # --- eğriler (r, z) [m] --------------------------------------------------
    def _bas(self, samples, offset):
        """Bir başlık yayı: teğet çizgisinden kutba (r, derinlik) çiftleri."""
        R, h, n = self.radius_m, self.head_depth_m, int(samples)
        out = []
        for i in range(n + 1):
            f = 0.5 * math.pi * i / n
            c = 0.0 if i == n else math.cos(f)
            s = math.sin(f)
            nr, nd = h * c, R * s                # iç elipsin dış normali
            boy = math.hypot(nr, nd)
            out.append((R * c + offset * nr / boy, h * s + offset * nd / boy))
        return out

    def inner_profile_rz(self, samples=HEAD_ARC_SAMPLES):
        """İç profil: alt kutuptan (0, 0) üst kutba (0, H_iç)."""
        if self.head_type == HEAD_PROFILE:
            return [(float(r), float(z)) for r, z in self.profile_rz_m]
        R, h, Ls = self.radius_m, self.head_depth_m, self.cylinder_length_m
        H = self.inner_length_m
        if self.head_type == HEAD_FLAT:
            return [(0.0, 0.0), (R, 0.0), (R, H), (0.0, H)]
        bas = self._bas(samples, 0.0)
        alt = [(r, h - d) for r, d in reversed(bas)]
        ust = [(r, h + Ls + d) for r, d in bas]
        alt[0], ust[-1] = (0.0, 0.0), (0.0, H)
        return alt + ust

    def outer_profile_rz(self, samples=HEAD_ARC_SAMPLES):
        """Dış profil (aynı çerçeve): alt dış kutuptan üst dış kutba."""
        R, h, Ls = self.radius_m, self.head_depth_m, self.cylinder_length_m
        H, t, tb = self.inner_length_m, self.wall_m, self.head_m
        if self.head_type == HEAD_PROFILE:
            return _offset_profile(self.profile_rz_m, t)
        if self.head_type == HEAD_FLAT:
            return [(0.0, -tb), (R + t, -tb), (R + t, H + tb), (0.0, H + tb)]
        bas = self._bas(samples, tb)
        alt = [(r, h - d) for r, d in reversed(bas)]
        ust = [(r, h + Ls + d) for r, d in bas]
        alt[0], ust[-1] = (0.0, -tb), (0.0, H + tb)
        if t != tb:                 # teğet çizgisinde dışa basamak
            alt, ust = alt + [(R + t, h)], [(R + t, h + Ls)] + ust
        return alt + ust

    # --- kabuk hacmi ---------------------------------------------------------
    def shell_volumes_m3(self):
        """``{'barrel', 'heads', 'total'}`` — çizilen katının kapalı biçimi."""
        R, t, tb = self.radius_m, self.wall_m, self.head_m
        if self.head_type == HEAD_PROFILE:
            v = (_revolved_volume(self.outer_profile_rz())
                 - self.inner_volume_m3)
            return {'barrel': None, 'heads': None, 'total': v}
        barrel = math.pi * t * (2.0 * R + t) * self.cylinder_length_m
        if self.head_type == HEAD_FLAT:
            heads = 2.0 * math.pi * (R + t) ** 2 * tb
        else:
            A, M = head_pair_surface(self.head_type, R)
            heads = A * tb + M * tb ** 2 + 4.0 / 3.0 * math.pi * tb ** 3
        return {'barrel': barrel, 'heads': heads, 'total': barrel + heads}


def _revolved_volume(rz):
    """Uçları eksende olan (r, z) çoklu çizgisinin döndürülmüş hacmi."""
    v = 0.0
    for (r1, z1), (r2, z2) in zip(rz, rz[1:]):
        v += math.pi / 3.0 * (z2 - z1) * (r1 * r1 + r1 * r2 + r2 * r2)
    return v


def _offset_profile(profil, t):
    """Kullanıcı profilinin dışa ``t`` paralel eğrisi (shapely, gönyeli).

    Profil eksende aynalanıp kapalı çokgen yapılır, dışa ``t`` şişirilir,
    r ≥ 0 yarısı alınır. Birden çok parçaya bölünürse adıyla reddedilir.
    """
    from shapely.geometry import Polygon, box
    p = [(float(r), float(z)) for r, z in profil]
    halka = p + [(-r, z) for r, z in reversed(p[1:-1])]
    dis = Polygon(halka).buffer(t, join_style=2, mitre_limit=10.0)
    x0, y0, x1, y1 = dis.bounds
    yarim = dis.intersection(box(0.0, y0 - 1.0, x1 + 1.0, y1 + 1.0))
    if yarim.geom_type != 'Polygon' or yarim.interiors:
        raise TankGeometryError('the outer face of the supplied profile is '
                                'not a single closed shell at this wall '
                                'thickness', reason='offset_not_single')
    k = list(yarim.exterior.coords)[:-1]
    eksen = sorted((i for i, q in enumerate(k) if abs(q[0]) < 1e-12),
                   key=lambda i: k[i][1])
    if len(eksen) < 2:
        raise TankGeometryError('the outer face of the supplied profile does '
                                'not reach the axis', reason='offset_open')
    a, b = eksen[0], eksen[-1]
    n = len(k)
    yol1 = [k[(a + i) % n] for i in range((b - a) % n + 1)]
    yol2 = [k[(a - i) % n] for i in range((a - b) % n + 1)]
    yol = yol1 if max(q[0] for q in yol1) > max(q[0] for q in yol2) else yol2
    out = [(max(q[0], 0.0), q[1]) for q in yol]
    out[0], out[-1] = (0.0, out[0][1]), (0.0, out[-1][1])
    return out


def tank_meridian(head_type, *, radius_m, wall_m, head_m=None,
                  equivalent_length_m=None, profile_rz_m=None):
    """Boyutlandırmanın R ve eşdeğer boyundan tek tank geometrisi."""
    if head_type == HEAD_PROFILE:
        p = profil_dogrula(profile_rz_m)
        p[:, 1] -= p[0, 1]
        return TankMeridian(HEAD_PROFILE, float(p[:, 0].max()), 0.0,
                            float(wall_m), float(wall_m),
                            tuple((float(r), float(z)) for r, z in p))
    return TankMeridian(
        head_type, float(radius_m),
        cylinder_length_from_equivalent(head_type, radius_m,
                                        equivalent_length_m),
        float(wall_m), float(wall_m if head_m is None else head_m))


# ---------------------------------------------------------------------------
# Başlık kalınlığı
# ---------------------------------------------------------------------------
HEAD_THICKNESS_BASIS = {
    HEAD_ELLIPSOIDAL: (
        'separate head plate, 2:1 ellipsoidal; the largest of (1) ASME '
        'VIII-1 UG-32(d) t = P D / (2 S E - 0.2 P) at the relief-valve set '
        'pressure with the allowable stress of the pressure-vessel module, '
        '(2) the same relation at the operating pressure with S = yield / '
        'your safety factor, (3) the ts/L >= 0.002 range of UG-32(d), L = '
        '0.90 D (knuckle buckling of Appendix 1-4(f) is not solved, so the '
        'head is kept inside the range), (4) the minimum manufacturing '
        'gauge. The code pages were not verified'),
    HEAD_HEMISPHERICAL: (
        'separate head plate, hemispherical; the largest of (1) ASME VIII-1 '
        'UG-32(f) t = P L / (2 S E - 0.2 P) at the relief-valve set pressure '
        'with the allowable stress of the pressure-vessel module, (2) the '
        'same relation at the operating pressure with S = yield / your '
        'safety factor, (3) the minimum manufacturing gauge. The code pages '
        'were not verified'),
    HEAD_FLAT: (
        "separate flat plate; Roark's Formulas for Stress and Strain, Table "
        '11.2 case 10a (simply supported circular plate, uniform pressure) '
        'solved for t: the largest of (1) the relief-valve set pressure with '
        'the allowable stress of the pressure-vessel module, (2) the '
        'operating pressure with S = yield / your safety factor, (3) the '
        'minimum manufacturing gauge. Page not verified'),
    HEAD_PROFILE: (
        'the supplied inner profile has no code closure form, so one wall '
        'thickness (the hoop thickness at the largest radius) is used '
        'everywhere and the strength of its heads is NOT evaluated'),
}


def head_thickness(head_type, *, diameter_m, operating_pressure_pa,
                   qualification_pressure_pa, material_key, safety_factor,
                   min_gauge_m, wall_m=None):
    """Başlık eti ve hangi koşulun yönettiği.

    Döner: ``{'thickness_m', 'governed_by', 'candidates_mm', 'basis'}``.
    UG-32 bağıntısı kopyalanmaz: ``PressureVesselAnalyzer._head_thicknesses``
    (tek tanım); izin verilen gerilme aynı çözümleyicinin seçtiğidir.
    """
    from hrma.analysis.pressure_vessel import PressureVesselAnalyzer
    from hrma.data.materials_db import get_material_safe
    D = _sayi_kapisi(diameter_m, 'diameter_m', pozitif=True)
    P = _sayi_kapisi(operating_pressure_pa, 'operating_pressure_pa',
                     pozitif=True)
    Q = _sayi_kapisi(qualification_pressure_pa, 'qualification_pressure_pa',
                     pozitif=True)
    SF = _sayi_kapisi(safety_factor, 'safety_factor', pozitif=True)
    g = _sayi_kapisi(min_gauge_m, 'min_gauge_m', pozitif=True)
    basis = HEAD_THICKNESS_BASIS.get(head_type)
    if basis is None:
        raise TankGeometryError(f'unknown tank head type {head_type!r}',
                                reason='unknown_head_type')
    if head_type == HEAD_PROFILE:
        t = _sayi_kapisi(wall_m, 'wall_m', pozitif=True)
        return {'thickness_m': t, 'governed_by': 'barrel wall',
                'candidates_mm': {'barrel_wall': t * 1e3}, 'basis': basis}
    mat, _k = get_material_safe(material_key)
    sy = float(mat['yield_strength'])
    if head_type == HEAD_FLAT:
        from hrma.analysis.pressure_vessel import (AIAA_BURST_FACTOR,
                                                   AIAA_PROOF_FACTOR)
        nu = float(mat['poisson_ratio'])
        S = min(sy / AIAA_PROOF_FACTOR,
                float(mat['ultimate_strength']) / AIAA_BURST_FACTOR)

        def gerek(p, s):
            return 0.5 * D * math.sqrt(3.0 * (3.0 + nu) * p / (8.0 * s))
        kod, kullanici = gerek(Q, S), gerek(P, sy / SF)
        ad = 'flat plate (Roark 11.2 case 10a) at the relief setting'
    else:
        pv = PressureVesselAnalyzer()
        try:
            r = pv.analyze(meop_bar=Q / 1e5, inner_diameter_mm=D * 1e3,
                           material=material_key, wall_thickness_mm=g * 1e3,
                           head_type=head_type)
        except ValueError as exc:
            raise TankGeometryError(
                f'the head cannot be sized at this pressure: {exc}',
                reason='head_relation_rejected') from None
        kod = float(r['head_thickness_selected_mm']) / 1e3
        kullanici = float(pv._head_thicknesses(P, D, sy / SF, 1.0)[head_type])
        ad = 'ASME VIII-1 UG-32 at the relief setting'
    aday = {ad: kod, 'your safety factor on yield': kullanici,
            'minimum manufacturing gauge': g}
    if head_type == HEAD_ELLIPSOIDAL:
        aday['UG-32(d) range ts/L >= 0.002'] = (
            UG32_MIN_T_OVER_L * UG32_ELLIPSOIDAL_CROWN_TO_D * D)
    if not all(math.isfinite(v) and v > 0.0 for v in aday.values()):
        raise TankGeometryError(
            'the head relation has no finite positive thickness at this '
            'pressure and material', reason='head_thickness_not_finite')
    # Eşitlikte asgari imalat eti adıyla yazılır (gövde kuralıyla aynı yön).
    yon = max(aday, key=lambda k: (aday[k], k.startswith('minimum')))
    t = aday[yon]
    if (head_type == HEAD_HEMISPHERICAL
            and t > UG32_HEMI_MAX_T_OVER_L * 0.5 * D):
        raise TankGeometryError(
            'the hemispherical head is thicker than the 0.356 L range of '
            'UG-32(f)', reason='outside_code_range')
    return {'thickness_m': t, 'governed_by': yon,
            'candidates_mm': {k: v * 1e3 for k, v in aday.items()},
            'basis': basis}


def head_stress_pa(head_type, *, pressure_pa, diameter_m, thickness_m,
                   poisson_ratio):
    """Çizilen başlığın gerilmesi [Pa]: boyutlandıran bağıntının tersi.

    2:1 elips: S = P·(D + 0,2t)/(2t); yarım küre: S = P·(R + 0,2t)/(2t)
    (UG-32 (d), (f), E = 1); düz: Roark 11.2 10a. Profilde ``None``.
    """
    D, t, P = float(diameter_m), float(thickness_m), float(pressure_pa)
    if head_type == HEAD_ELLIPSOIDAL:
        return P * (D + 0.2 * t) / (2.0 * t)
    if head_type == HEAD_HEMISPHERICAL:
        return P * (0.5 * D + 0.2 * t) / (2.0 * t)
    if head_type == HEAD_FLAT:
        oran = 0.5 * D / t
        return 3.0 * (3.0 + float(poisson_ratio)) / 8.0 * P * oran * oran
    return None


# ---------------------------------------------------------------------------
# Serbest yüzey ve çalkantı — aynı meridyenle
# ---------------------------------------------------------------------------
#: Boyutsuz profil anahtarının yuvarlanma basamağı: aynı biçimdeki iki tank
#: (farklı R) kayan nokta artığı yüzünden ayrı çözülmesin.
SHAPE_KEY_DECIMALS = 12
#: SE satırında yarıçapla ölçeklenen uzunluklar ve dalga sayıları.
_SE_UZUNLUK = ('L1_m', 'z1_m', 'z_aski_m', 'z0_m', 'z2_m')
_SE_DALGA_SAYISI = ('kappa1_1m', 'kappa2_1m')


def _shape_key(prof):
    """(boyutsuz profil demeti, R_ref): profil / R_ref, yuvarlanmış."""
    R = float(prof[:, 0].max())
    q = np.round(prof / R, SHAPE_KEY_DECIMALS) + 0.0
    return tuple(map(tuple, q.tolist())), R


@lru_cache(maxsize=512)
def _unit_slosh_row(shape, fill_fraction):
    """R = 1 m, ρ = 1 kg/m³ tankta bir doluluğun SE satırı (önbellekli).

    Doğrusal çalkantının eşdeğer modeli yalnız BİÇİME ve doluluğa bağlıdır
    (κ·R, m1/m, z/R boyutsuz; Dodge 2000 Ek A varyasyon ilkesinde R tek uzunluk
    ölçeğidir). ÖLÇÜLDÜ (23 Ara): 29 satırlık tablo tank başına 5,6 s; bütün
    2:1 elips tanklar aynı L/D ile aynı biçimdir, bu yüzden biçim bir kez
    çözülür. Sonuç önbellekten bağımsızdır (her zaman birim tanktan).
    """
    from hrma.analysis import slosh_fem_axisym as _se
    p = np.array(shape, dtype=float)
    k = kutle_ozellikleri(p, 1.0, [fill_fraction])
    try:
        return _se.se_satiri(p, k['satirlar'][0], k['geometri'], 1.0)
    except _se.SloshSEHatasi as exc:
        if exc.kod not in _se.SE_SATIR_RET_ESLEMESI:
            raise
        return _se.se_ret_satiri(k['satirlar'][0], exc)


def scaled_slosh_row(prof, mass_row):
    """Gerçek tankın SE satırı: kütle alanları gerçek profilden, model alanları
    birim tanktan ölçeklenmiş (uzunluk × R, dalga sayısı / R)."""
    sekil, R = _shape_key(prof)
    b = _unit_slosh_row(sekil, float(mass_row['doluluk']))
    satir = dict(mass_row)
    for k, v in b.items():
        if k in mass_row:
            continue
        if v is not None and k in _SE_UZUNLUK:
            v = v * R
        elif v is not None and k in _SE_DALGA_SAYISI:
            v = v / R
        elif k == 'ek':
            v = {a: (c * R if a in ('D_r_m', 'D_z_m') and c is not None
                     else c) for a, c in v.items()}
        elif isinstance(v, list):
            v = list(v)
        satir[k] = v
    if satir.get('m1_oran') is not None:
        # z0 kütle merkezi dengesinden, gerçek satırın z_km'siyle.
        m1 = satir['m1_oran']
        satir['z0_m'] = ((satir['z_km_m'] - m1 * satir['z1_m'])
                         / (1.0 - m1))
    return satir


#: Motorun kendi tankından kurulan tablonun kaynak metni bununla başlar
#: (``slosh_motor_baglanti``); kullanıcının yüklediği geometri başlamaz.
MOTOR_TANK_SOURCE_PREFIX = 'motor tasarımı'


def barrel_of_motor_tank(geometry):
    """Motorun başlıklı tankının silindirik gövdesi ``(z_alt, z_ust)`` ya da
    ``None`` (düz silindir, yüklenen geometri, gövdesiz profil).

    Silindir için kurulmuş bağıntıların (çeper ve halka sönümü, SP-8009
    yükleri) bu tankta kullanılıp kullanılamayacağının tek kapısı.
    """
    from hrma.analysis import slosh_analysis as _sa
    from hrma.analysis import slosh_tablo as _tablo
    if (geometry.get('tur') != _tablo.GEOMETRI_PROFIL
            or not str(geometry.get('kaynak') or '').startswith(
                MOTOR_TANK_SOURCE_PREFIX)
            or not geometry.get('profil_rz_m')):
        return None
    return _sa._silindir_bolumu(np.asarray(geometry['profil_rz_m'],
                                           dtype=float))


def equivalent_depth_m(geometry, fill_fraction):
    """h_eş = V_sıvı/(π·R²): aynı R'de düz tabanlı silindirin derinliği."""
    return (float(fill_fraction) * float(geometry['V_ic_m3'])
            / (math.pi * float(geometry['R_ref_m']) ** 2))


def slosh_table_for_profile(tank_id, profile_rz_m, fluid, source):
    """29 satırlık çalkantı tablosu — ``slosh_fem_axisym.se_tablosu`` ile aynı
    sözleşme ve künye, satırlar :func:`scaled_slosh_row`'dan (hızlı yol)."""
    from hrma.analysis import slosh_fem_axisym as _se
    from hrma.analysis import slosh_tablo as _tablo
    p = profil_dogrula(profile_rz_m)
    rho = _sayi_kapisi(fluid['rho_kg_m3'], 'rho_kg_m3', pozitif=True)
    kutle = kutle_ozellikleri_tablosu(p, rho)
    geo = kutle['geometri']
    satirlar = [scaled_slosh_row(p, s) for s in kutle['satirlar']]
    kunye = [
        'Yöntem: slosh_fem_axisym (sonlu eleman, m = 1); biçim R = 1 m '
        'tankta çözülüp yarıçapla ölçeklendi (boyutsuz κR, m1/m, z/R)',
        'Geometri: motorun tank meridyeni (tank_mass_properties.'
        'TankMeridian): boyutlandırma, kütle ve CAD ile aynı eğri',
        f'Yakınsama: {_se.SE_AG_DUZEY_SAYISI} düzey; kabul κ1, m1 bağıl ≤ '
        f'{_se.SE_YAKINSAMA_BAGIL_TOL:g}, z1 ≤ '
        f'{_se.SE_YAKINSAMA_Z_TOL_ORANI:g} R_ref',
        'Kütle özellikleri: tank_mass_properties (TANK §C)',
        'Çeper ve halka sönümü ile yük bağıntıları (Dodge 2000; SP-8009) '
        'silindirik gövde içindir: gövde yarıçapıyla, eşdeğer derinlik '
        'V/(πR²) ile kullanılır; yüzey üst başlıktayken de aynı bağıntı '
        '(beyan)',
    ]
    return _tablo.tablo_olustur(
        tank_id,
        {'tur': _tablo.GEOMETRI_PROFIL, 'R_ref_m': geo['R_ref_m'],
         'H_ic_m': geo['H_ic_m'], 'V_ic_m3': geo['V_ic_m3'],
         'kaynak': source, 'profil_rz_m': p.tolist()},
        {'ad': fluid['ad'], 'rho_kg_m3': rho,
         'sigma_N_m': fluid.get('sigma_N_m'),
         'nu_m2_s': fluid.get('nu_m2_s')},
        _tablo.YONTEM_SAYISAL_SE, satirlar, kunye=kunye)


def slosh_at_fill(meridian, fill_fraction, density_kg_m3, g_eff_m_s2,
                  samples=HEAD_ARC_SAMPLES):
    """Tasarım doluluğunda serbest yüzey ve birinci mod, gerçek profille.

    Kaynak yok: çözücü ``slosh_fem_axisym`` (sonlu eleman, m = 1) ve kütle
    ``kesit_ozellikleri``. ``free_surface_region``: 'barrel' | 'upper_head'
    | 'lower_head'. Üst başlıkta silindir formülü (κ·R = 1,8412) geçersizdir
    (``slosh_analysis.kubbe_bolgesi_degerlendir`` aynı kuralla reddeder);
    frekans bu yüzden sayısal çözümden yayımlanır.
    """
    from hrma.analysis import slosh_fem_axisym as _se
    p = meridian.inner_profile_rz(samples)
    prof = profil_dogrula(p)
    tablo = kutle_ozellikleri(prof, density_kg_m3, [fill_fraction])
    satir = tablo['satirlar'][0]
    h = satir['h_m']
    alt, ust = meridian.head_depth_m, (meridian.inner_length_m
                                        - meridian.head_depth_m)
    bolge = ('not_classified' if meridian.head_type == HEAD_PROFILE else
             'upper_head' if h > ust else 'lower_head' if h < alt
             else 'barrel')
    out = {'fill_fraction': float(fill_fraction), 'fill_height_m': h,
           'free_surface_radius_m': satir['R_yuzey_m'],
           'free_surface_region': bolge,
           'liquid_volume_m3': satir['V_sivi_m3'],
           'liquid_centroid_height_m': satir['z_km_m'],
           'profile_points': int(prof.shape[0]),
           'profile_volume_m3': tablo['geometri']['V_ic_m3']}
    try:
        s = scaled_slosh_row(prof, satir)
    except _se.SloshSEHatasi as exc:
        out.update({'status': 'not_evaluated', 'f1_hz': None,
                    'reason': f'{exc.kod}: {exc}'})
        return out
    if s.get('kappa1_1m') is None:
        out.update({'status': 'not_evaluated', 'f1_hz': None,
                    'reason': ', '.join(s.get('sebep') or [])})
        return out
    k1 = s['kappa1_1m']
    out.update({
        'status': 'ok', 'kappa1_1m': k1,
        'omega1_rad_s': math.sqrt(k1 * float(g_eff_m_s2)),
        'f1_hz': math.sqrt(k1 * float(g_eff_m_s2)) / (2.0 * math.pi),
        'slosh_mass_ratio': s['m1_oran'], 'pendulum_length_m': s['L1_m'],
        'slosh_mass_height_m': s['z1_m'],
        'mesh_converged': not s['sebep']})
    return out


# ---------------------------------------------------------------------------
# N₂O tankı: ısınınca tamamen sıvıyla dolma (karar 22 Ara 2026, 20:43)
# ---------------------------------------------------------------------------
NITROUS_FULL_SOURCE = (
    'mass balance of a closed rigid tank on the N2O saturation curve '
    '(CoolProp / Lemmon & Span 2006, tank_blowdown.N2OSaturation): the tank '
    'becomes liquid-full when rho_liquid(T) = fill x rho_liquid(T_fill) + '
    '(1 - fill) x rho_vapour(T_fill)')
#: Kök aramanın sıcaklık toleransı [K]. HRMA seçimi (yayım 0,1 K duyarlı).
NITROUS_FULL_T_TOL_K = 1e-6


def nitrous_tank_full_check(liquid_fill_fraction, fill_temperature_k,
                            max_tank_temperature_k=None, *,
                            use_coolprop=True):
    """Kapalı N₂O tankı hangi sıcaklıkta tamamen sıvıyla dolar?

    Isınan doymuş N₂O'nun sıvı yoğunluğu hızla düşer; buhar boşluğu bitince
    tank sıkışan sıvıyla dolar ve basınç dakikalar içinde tasarım basıncını
    aşar. ``max_tank_temperature_k``: tankın göreceği en yüksek sıcaklık
    (kullanıcı girdisi; varsayılan UYDURULMAZ). Tankın kendi genleşmesi
    sayılmaz (güvenli yön).

    Döner (sözleşme alanları ``status``, ``basis``, ``warnings``,
    ``source`` + ``liquid_full_temperature_k``, ``temperature_margin_k``,
    ``max_fill_fraction_at_max_temperature``,
    ``pressure_at_max_temperature_bar``, ``mean_density_kg_m3``).
    """
    from hrma.analysis import tank_blowdown as _tb
    f = _sayi_kapisi(liquid_fill_fraction, 'liquid_fill_fraction')
    T0 = _sayi_kapisi(fill_temperature_k, 'fill_temperature_k', pozitif=True)
    if not 0.0 < f <= 1.0:
        raise ValueError(f'liquid_fill_fraction must be in (0, 1] ({f!r})')
    Tm = (None if max_tank_temperature_k is None else _sayi_kapisi(
        max_tank_temperature_k, 'max_tank_temperature_k', pozitif=True))
    if Tm is not None and Tm < T0:
        raise ValueError('max_tank_temperature_k is below the filling '
                         f'temperature ({Tm:.2f} K < {T0:.2f} K)')
    sat = _tb.N2OSaturation(use_coolprop=use_coolprop)
    if not sat.use_coolprop:
        sat.require_table_band(T0)
    ust = (_tb.N2O_T_CRIT - 1e-3 if sat.use_coolprop
           else _tb.SAT_TABLE_T_MAX)
    rho_l0, rho_v0 = float(sat.rho_l(T0)), float(sat.rho_v(T0))
    rho = f * rho_l0 + (1.0 - f) * rho_v0
    out = {
        'status': 'ok', 'warnings': [], 'source': NITROUS_FULL_SOURCE,
        'basis': ('closed rigid tank, liquid and vapour in equilibrium, no '
                  'venting; the thermal expansion of the tank itself is not '
                  'counted (safe side)'),
        'liquid_fill_fraction': f, 'fill_temperature_k': T0,
        'max_tank_temperature_k': Tm, 'mean_density_kg_m3': rho,
        'liquid_full_temperature_k': None, 'temperature_margin_k': None,
        'max_fill_fraction_at_max_temperature': None,
        'pressure_at_max_temperature_bar': None,
        'pressure_at_max_temperature_status': 'not_evaluated'}
    if f == 1.0 or float(sat.rho_l(T0)) <= rho:
        T_dolu = T0
    elif float(sat.rho_l(ust)) >= rho:
        T_dolu = None            # kritik noktaya kadar buhar boşluğu kalır
    else:
        lo, hi = T0, ust
        while hi - lo > NITROUS_FULL_T_TOL_K:
            o = 0.5 * (lo + hi)
            lo, hi = (o, hi) if float(sat.rho_l(o)) > rho else (lo, o)
        T_dolu = 0.5 * (lo + hi)
    out['liquid_full_temperature_k'] = T_dolu
    if T_dolu is None:
        out['liquid_full_status'] = (
            'the vapour space survives up to the critical temperature at '
            'this fill level')
    if Tm is None:
        if T_dolu is not None:
            out['warnings'].append({
                'code': 'n2o_tank.max_temperature_not_given',
                'severity': 'warning',
                'params': {'full_c': round(T_dolu - 273.15, 1),
                           'fill_pct': round(100.0 * f, 1),
                           'fill_c': round(T0 - 273.15, 1)},
                'fallback': (
                    f'A tank filled to {100.0 * f:.0f}% liquid at '
                    f'{T0 - 273.15:.1f} °C is completely full of liquid at '
                    f'{T_dolu - 273.15:.1f} °C; above that the pressure rises '
                    'steeply. Enter the highest tank temperature so this can '
                    'be checked.')})
        return out
    if T_dolu is not None:
        out['temperature_margin_k'] = T_dolu - Tm
    if Tm <= ust:
        rho_m = float(sat.rho_l(Tm))
        out['max_fill_fraction_at_max_temperature'] = min(
            1.0, max(0.0, (rho_m - rho_v0) / (rho_l0 - rho_v0)))
    tasti = T_dolu is not None and Tm >= T_dolu
    if not tasti and Tm <= ust:
        out['pressure_at_max_temperature_bar'] = float(sat.psat(Tm)) / 1e5
        out['pressure_at_max_temperature_status'] = 'saturation pressure'
    elif sat.use_coolprop:
        try:
            p = float(_tb.PropsSI('P', 'T', Tm, 'D', rho, 'N2O')) / 1e5
            if math.isfinite(p) and p > 0.0:
                out['pressure_at_max_temperature_bar'] = p
                out['pressure_at_max_temperature_status'] = (
                    'compressed liquid at constant tank volume' if tasti
                    else 'supercritical fluid at constant tank volume')
        except ValueError as exc:
            out['pressure_at_max_temperature_status'] = (
                f'not_evaluated: {str(exc)[:160]}')
    else:
        out['pressure_at_max_temperature_status'] = (
            'not_evaluated: the equation of state is not installed')
    if tasti:
        out['status'] = 'rejected'
        pb = out['pressure_at_max_temperature_bar']
        fm = out['max_fill_fraction_at_max_temperature']
        out['warnings'].append({
            'code': 'n2o_tank.liquid_full_below_max_temperature',
            'severity': 'critical',
            'params': {'full_c': round(T_dolu - 273.15, 1),
                       'max_c': round(Tm - 273.15, 1),
                       'fill_pct': round(100.0 * f, 1),
                       'fill_c': round(T0 - 273.15, 1),
                       'pressure_bar': None if pb is None else round(pb, 1),
                       'max_fill_pct': (None if fm is None
                                        else round(100.0 * fm, 1))},
            'fallback': (
                f'The tank is completely full of liquid N2O at '
                f'{T_dolu - 273.15:.1f} °C, below the highest tank '
                f'temperature you gave ({Tm - 273.15:.1f} °C). There is no '
                'vapour space left'
                + ('' if pb is None else
                   f' and the pressure reaches {pb:.0f} bar')
                + '. ' + (
                    'Lower the fill level or keep the tank cooler.'
                    if fm is None else
                    f'At this filling temperature do not fill above '
                    f'{100.0 * fm:.0f}%, or keep the tank cooler.'))})
    return out


# ---------------------------------------------------------------------------
# Motorun tank kartı — boyutlandırma, kütle ve CAD'in ORTAK kaydı
# ---------------------------------------------------------------------------
#: Kullanıcı başlık seçmediğinde kullanılan başlık (kart CV-9; B1 §4.3 (b)):
#: 2:1 elipsoidal. Basınçlı kap analizi bu başlığı zaten değerlendiriyordu;
#: boyutlandırma, kütle ve CAD artık aynı başlığı anlatır. YAYIMLANAN SAYI
#: DEĞİŞİR (tank boyu +%6,6, tank kütlesi −%3,6; önce/sonra tablosu
#: ``docs/scofield/raw/OH/V310/tank-baslik/ONCE_SONRA.md``). ``None``: 3.0.7'nin
#: düz uçlu boyutlandırma modeli (eski sayılar bit-aynı).
TANK_HEAD_TYPE_DEFAULT = HEAD_ELLIPSOIDAL

TANK_LENGTH_BASIS = (
    'inner length of the propellant cavity from pole to pole (barrel + both '
    'head depths); overall_length_mm adds the two head thicknesses')
TANK_EQUIVALENT_LD_BASIS = (
    'length/diameter ratio of the flat-ended cylinder with the same volume '
    'and diameter; the real tank with its heads is longer (see '
    'cylinder_length_mm, head_depth_mm and overall_length_mm)')
TANK_SHELL_MASS_BASIS = (
    'closed-form volume of the drawn shell (barrel ring + two heads of '
    'constant thickness normal to the inner surface; Steiner formula) x '
    'material density; the CAD solid of the same geometry has the same mass')
#: Etek / bağlantı halkası: HRMA'da yük hesabı yok, bu yüzden çizilmez.
TANK_SKIRT_STATUS = (
    'not_evaluated: no skirt or attachment-ring load case exists in the '
    'solver (vehicle axial and bending loads on the tank are not an input), '
    'so none is sized, weighed or drawn')


def tank_ports(internals, meridian, head_record, stub_ld, stub_wall_m,
               required_head_m):
    """Eksendeki tank ağızları: motorun kendi ağız çapından çizim planı.

    Çap ``internal_structures`` ağız yapılandırmasından, boru boyu ve cidarı
    kütlesi zaten sayılan borulama modelinden (``stub_ld`` × çap,
    ``stub_wall_m``) gelir. Delik açılan başlık alan yerine koymayla
    denetlenir (ASME VIII-1 UG-37: d·t_r ≤ d·(t − t_r), nozul cidarının
    katkısı sayılmaz; sayfa doğrulanmadı). Yeri eksende yayımlanmayan ağız
    ya da pekiştirme isteyen ağız ÇİZİLMEZ, nedeni yazılır.
    """
    out = []
    for ad, blok in (('inlet', 'inlet_configuration'),
                     ('outlet', 'outlet_configuration')):
        b = internals.get(blok) if isinstance(internals.get(blok), dict) else {}
        d = float(b.get('diameter') or 0.0) / 1e3
        yer = str(b.get('position') or '')
        k = {'name': ad, 'position': yer, 'inner_diameter_mm': d * 1e3,
             'wall_mm': stub_wall_m * 1e3, 'length_mm': stub_ld * d * 1e3,
             'end': ('top' if yer.lower().startswith('top') else 'bottom'),
             'drawn': False, 'reason': None}
        if not d > 0.0:
            k['reason'] = 'the port diameter is not sized (no flow)'
        elif 'center' not in yer.lower():
            k['reason'] = ('the engine publishes this port as "' + yer
                           + '" without coordinates')
        elif required_head_m is None:
            k['reason'] = 'the head strength is not evaluated for this shape'
        elif d + 2.0 * stub_wall_m > meridian.radius_m:
            k['reason'] = ('the port is wider than half the tank diameter '
                           '(outside the opening rule)')
        elif head_record['thickness_m'] < 2.0 * required_head_m:
            k['reason'] = ('the head has too little excess thickness for an '
                           'opening of this size without a reinforcing pad')
        else:
            k['drawn'] = True
        out.append(k)
    return out


def tank_card(head_type, *, diameter_m, equivalent_length_m, wall_m,
              operating_pressure_pa, qualification_pressure_pa, material_key,
              density_kg_m3, safety_factor, min_gauge_m, head_type_source,
              profile_rz_m=None):
    """Bir tankın ortak kaydı: geometri, başlık eti, kabuk kütlesi, alanlar.

    Döner ``{'meridian', 'head', 'dimensions', 'shell_mass_kg'}``;
    ``dimensions`` yalnız YENİ alanları ve ``length``i taşır (mm, litre).
    """
    if head_type == HEAD_PROFILE:
        diameter_m = 2.0 * float(profil_dogrula(profile_rz_m)[:, 0].max())
    bas = head_thickness(
        head_type, diameter_m=diameter_m,
        operating_pressure_pa=operating_pressure_pa,
        qualification_pressure_pa=qualification_pressure_pa,
        material_key=material_key, safety_factor=safety_factor,
        min_gauge_m=min_gauge_m, wall_m=wall_m)
    m = tank_meridian(head_type, radius_m=0.5 * diameter_m, wall_m=wall_m,
                      head_m=bas['thickness_m'],
                      equivalent_length_m=equivalent_length_m,
                      profile_rz_m=profile_rz_m)
    kabuk = m.shell_volumes_m3()
    rho = float(density_kg_m3)
    prof = head_type == HEAD_PROFILE
    dims = {
        'length': m.inner_length_m * 1000,
        'length_basis': TANK_LENGTH_BASIS,
        'head_type': head_type, 'head_type_source': head_type_source,
        'head_depth_mm': None if prof else m.head_depth_m * 1000,
        'cylinder_length_mm': None if prof else m.cylinder_length_m * 1000,
        'head_thickness_mm': m.head_m * 1000,
        'head_thickness_governed_by': bas['governed_by'],
        'head_thickness_candidates_mm': bas['candidates_mm'],
        'head_thickness_basis': bas['basis'],
        'overall_length_mm': m.overall_length_m * 1000,
        'overall_diameter_mm': m.outer_diameter_m * 1000,
        'skirt_status': TANK_SKIRT_STATUS,
    }
    if prof:
        dims['profile_rz_mm'] = [[r * 1000, z * 1000]
                                 for r, z in m.profile_rz_m]
    return {'meridian': m, 'head': bas, 'dimensions': dims,
            'shell_mass_kg': kabuk['total'] * rho,
            'shell_mass_breakdown_kg': {
                'barrel': None if prof else kabuk['barrel'] * rho,
                'heads': None if prof else kabuk['heads'] * rho}}


def slosh_card_with_profile(slosh, meridian, fill_fraction, density_kg_m3,
                            g_eff_m_s2):
    """Çalkantı kartına gerçek profilin birinci modunu yazar.

    Kartın öbür alanları eşdeğer silindirindir (h_eş = V/(πR²)); birinci
    frekans, kütle oranı ve sarkaç boyu gerçek profilin sayısal çözümünden
    gelir, silindirin değerleri ``equivalent_cylinder`` altında kalır.
    """
    if not isinstance(slosh, dict) or slosh.get('status') not in (
            'computed', 'modelled', None):
        return slosh
    if meridian.head_type == HEAD_FLAT:
        return slosh
    p = slosh_at_fill(meridian, fill_fraction, density_kg_m3, g_eff_m_s2)
    out = dict(slosh)
    out['tank_profile'] = p
    out['equivalent_cylinder'] = {
        k: slosh.get(k) for k in ('fill_height', 'omega1', 'f1_hz',
                                  'slosh_mass_ratio', 'slosh_mass_kg',
                                  'pendulum_length')}
    out['equivalent_cylinder_basis'] = (
        'flat-bottomed cylinder of the same radius with the equivalent depth '
        'h = V_liquid / (pi R^2); fill_sweep, higher modes and baffle '
        'damping stay on this model')
    if p['status'] != 'ok':
        for k in ('omega1', 'f1_hz', 'slosh_mass_ratio', 'slosh_mass_kg',
                  'pendulum_length'):
            out[k] = None
        return out
    m_l = slosh.get('liquid_mass_kg')
    out.update({
        'omega1': p['omega1_rad_s'], 'f1_hz': p['f1_hz'],
        'slosh_mass_ratio': p['slosh_mass_ratio'],
        'slosh_mass_kg': (None if m_l is None
                          else p['slosh_mass_ratio'] * m_l),
        'pendulum_length': p['pendulum_length_m'],
        'f1_basis': (
            'first lateral mode of the liquid in the real inner profile '
            '(barrel + heads) by the axisymmetric finite-element slosh '
            'solver, at the design fill level; free surface in the '
            + p['free_surface_region'].replace('_', ' '))})
    if isinstance(out.get('modes'), list) and out['modes']:
        m0 = dict(out['modes'][0], omega=p['omega1_rad_s'], f_hz=p['f1_hz'])
        out['modes'] = [m0] + list(out['modes'][1:])
    return out
