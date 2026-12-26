# -*- coding: utf-8 -*-
"""Gövde borusu ve kanat dayanımı (kesit yüklerinden) — 3.1.0.

Girdi, ``vehicle_loads.from_flight``ın uçuştan çıkardığı kesit yükleridir
(eksenel, kesme, eğilme); çıktı borunun ve kanadın emniyet katsayılarıdır.
Cidar ya da kanat kalınlığı girilmemişse hedefi tutan en küçük kalınlık
bulunur, girilmişse sınanır.

Boru
----
* Birleşik gerilme: halka kesitin kapalı formu (ince cidar kabulü yok);
  çevre boyunca eksenel + eğilme + kesme von Mises'in en büyüğü.
* Kabuk burkulması: NASA/SP-8007-2020/REV 2 (NTRS 20205011530), §4.1.1:
  Eş. 7 (σ = γE/√(3(1−ν²))·t/r), Eş. 9–10 (γ, basma), Eş. 14–15 (γ,
  eğilme), Eş. 16 (uzun kabukta kesitin yassılması), Eş. 34–38 (kesme),
  Eş. 41 (R_c + R_b = 1) ve Eş. 46 (R_c + R_t = 1). r/t ≥ 1500'de
  bağıntıların deney dayanağı yok: ret.
* Akmaya yakın burkulma: SP-8007 Eş. 11 gerilme-gerinim eğrisi ister;
  malzeme veritabanında eğri yok. Yerine Johnson parabolü (orantı sınırı
  akmanın yarısı) kullanılır — ``structural_analysis`` ile aynı seçim.
* Sütun burkulması: serbest uçan gövde, iki ucu momentsiz. Beal (Stanford
  SUDAER 161, 1963, NTRS 19660023496, s. 6 ve 33): yönü denetlenen düzgün
  gövdede kritik itki 25,67 EI/L² (denetimsizde 109,9 EI/L²). Gerçek araçta
  eksenel kuvvet doğrusal değildir; aynı denge denklemi uçuştan gelen kuvvet
  dağılımıyla çözülür. Kısa uçta kabuk burkulmasıyla etkileşim (SP-8007
  s. 25'in istediği) Johnson parabolüyle kurulur.

Kanat
-----
* Eğilme-burulma çırpınması: NACA TN 4197 (Martin, 1958; NTRS 19930085030)
  Eş. 18. Sabit 39,3 psi = 24·ε·γ·p0/π (ε = 0,25; γ = 1,4) olarak türetilir.
  Burulma rijitliği belgenin dolu ince profili için J = c·t³/6'dır (Eş. 10);
  HRMA kanadı sabit kalınlıkta düz levha sayar, orada J iki katıdır ve hız
  √2 kat yüksek çıkardı. Bu pay KULLANILMAZ, çünkü Şekil 2'nin üç deney
  eğrisi (M < 0,8; HRMA okuması) Eş. 18'e çevrilince gerçek sınırın
  hesaplanan hızın 0,77–0,86'sında olduğunu gösterir: iki etki birbirini
  karşılar. Mercek kesitli kanatta karşılamaz (hedef 1,4'ün içinden yer).
* TN 4197'nin hesapladığı sayı sıkıştırılamaz akış hızıdır; ses hızı
  civarını geçen kanatta aynı belgenin Şekil 3'ü (uçmuş ve kopmuş kanatlar)
  V_ç/a'nın bir eşiği aşmasını ister. İki sınama birlikte uygulanır. Hedef
  1,4: belgenin "makul pay" örneği (titanyum, ordinat 0,8e6 psi) bandın
  güvenli kenarına göre hızda tam bu payı verir; JSC-65829 Rev A LD0082'nin
  dinamik basınçta 1,32 (hızda 1,15) payı bunun altındadır.
* Kök eğilmesi: dikdörtgen kesitli konsol levha.

Hedef emniyet katsayısı: NASA-STD-5001B (Change 3), Tablo 1 (metal, kopma
1,4; akma 1,25) ve [FSR 53] (burkulma kopma yüküyle sınanır).
"""

import math

import numpy as np
from scipy.linalg import eigh, null_space

from hrma.analysis.six_dof_trajectory import GAMMA_AIR, _atmosphere_full
from hrma.data import materials_db

# ---------------------------------------------------------------------------
# Sabitler (her biri kaynağıyla)
# ---------------------------------------------------------------------------

#: NASA-STD-5001B W/CHANGE 3, Tablo 1: metal yapı, kopma tasarım katsayısı
#: 1,4 (prototip ve protoflight). [FSR 53]: burkulma tasarım yükü kopma
#: yüküdür. Akma için aynı tablo 1,25 (protoflight) der; HRMA tek hedef
#: gösterir ve akmada da 1,4 kullanır (sıkı taraf).
DESIGN_SAFETY_FACTOR_DEFAULT = 1.4
SAFETY_FACTOR_RANGE = (1.0, 10.0)

#: İmalat alt sınırı (HRMA seçimi, kaynaklı bir kural değil): bundan ince
#: gövde borusu ya da kanat levhası önerilmez.
MANUFACTURING_MIN_THICKNESS_M = 1.0e-3
#: Önerilen kalınlık bu adıma YUKARI yuvarlanır (HRMA seçimi).
THICKNESS_STEP_M = 1.0e-4

#: SP-8007-2020/REV 2 Eş. 10 ve 15: bağıntılar r/t < 1500 için.
SHELL_R_OVER_T_MAX = 1500.0
#: SP-8007-2020/REV 2 s. 25: L/r > 5'te γ deneyle doğrulanmamıştır.
SHELL_L_OVER_R_CAUTION = 5.0
#: Boyutlandırmada denenecek en kalın cidar (dış yarıçapın oranı).
WALL_MAX_FRACTION = 0.4

#: TN 4197 Eş. 18: 39,3 psi = 24·ε·γ·p0/π. Boyutsuz bölüm (yerel basınçla
#: çarpılır): 24·0,25·1,4/π = 2,674; ×14,696 psi = 39,29 psi.
TN4197_EPSILON = 0.25
TN4197_FACTOR = 24.0 * TN4197_EPSILON * GAMMA_AIR / math.pi
#: TN 4197 Şekil 3'ün taralı bandı (300 dpi sayfadan HRMA okuması, beş
#: kesitte): G/(ordinat) = 3,29 (çırpınma kenarı) … 3,82 (güvenli kenar).
#: Karekökü V_ç/a'dır. Güvenli kenar kullanılır.
TN4197_BAND_UNSAFE = math.sqrt(3.29)
TN4197_BAND_SAFE = math.sqrt(3.82)
#: Ses hızı civarı sınamasının başladığı Mach: TN 4197 Şekil 2'de sınır
#: eğrisinin köşegenden ayrıldığı yer (HRMA okuması).
TN4197_TRANSONIC_MACH = 0.8
#: TN 4197 Şekil 3 en az bu Mach'a kadar uçmuş kanatları içerir.
TN4197_CHART_MACH = 1.3
#: TN 4197 Şekil 4: kalınlık oranı ve panel açıklık oranı aralığı.
TN4197_TC_RANGE = (0.01, 0.10)
TN4197_AR_RANGE = (0.5, 3.0)

#: Bu Mach'ın üstünde ısınma uyarısı koşulsuz yazılır (alüminyum).
HEATING_MACH = 2.5

#: Eliptik yük dağılımının ağırlık merkezi (açıklığın oranı).
ELLIPTIC_LOAD_CENTROID = 4.0 / (3.0 * math.pi)

#: Bundan kısa boru parçası boru sayılmaz: araç boyu 10 mm'ye yukarı
#: yuvarlandığı için (``flight_vehicle``) burun ile motor arasında kalan
#: artık bir parça değildir.
MIN_TUBE_LENGTH_M = 0.0101

#: Sütun çözümünde eleman sayısı.
COLUMN_ELEMENTS = 100

#: Ekranın kullandığı ad → veritabanı kaydı (veritabanında bu takma ad yok).
MATERIAL_ALIASES = {'al_6061_t6': 'aluminum_6061',
                    '6061-t6': 'aluminum_6061',
                    'al_7075': 'al_7075_t6',
                    'al_2024': 'al_2024_t3'}
MATERIAL_DEFAULT = 'al_6061_t6'

SOURCES = (
    'NASA/SP-8007-2020/REV 2, Buckling of Thin-Walled Circular Cylinders, '
    'Eqs. 7-10, 13-16, 34-38, 41, 46 (NTRS 20205011530)',
    'NASA-STD-5001B with Change 3, Table 1 and 4.5.2',
    'Beal, T. R., Dynamic Stability of a Uniform Free-Free Beam Under a '
    'Gimbaled Thrust, Stanford SUDAER No. 161, 1963 (NTRS 19660023496)',
    'NACA TN 4197, Martin, 1958, Eq. 18 and Fig. 3 (NTRS 19930085030)',
)

#: Yükün kendisinde olmayanlar (rüzgâr hamlesi, paraşüt darbesi, titreşim,
#: gövdenin esnemesi) yük modülünün listesindedir; burada yinelenmez.
NOT_MODELLED = (
    'joints_and_couplers', 'cutouts_and_fasteners', 'nose_cone_strength',
    'fin_attachment', 'panel_and_stall_flutter', 'descent_after_apogee',
)


def _warn(code, severity='warning', **params):
    return {'code': code, 'severity': severity, 'params': params}


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _json(v):
    """Sonlu sayı ya da ``None`` (inf/NaN yanıta girmez)."""
    return _num(v)


#: Yüksüz istasyonun iç hesap değeri; yanıta ``None`` olarak yazılır.
NO_LOAD_FACTOR = 1.0e6


def _sf(v):
    """Emniyet katsayısı; yük yoksa ``None`` (katsayı tanımsızdır)."""
    f = _num(v)
    return None if f is None or f >= 0.99 * NO_LOAD_FACTOR else f


def _round_up(t):
    return math.ceil(t / THICKNESS_STEP_M - 1e-9) * THICKNESS_STEP_M


# ---------------------------------------------------------------------------
# Malzeme
# ---------------------------------------------------------------------------

def resolve_material(name):
    """(kayıt, kanonik ad) ya da (None, neden).

    Yalnız sünek metal ve gövde/kabuk etiketli kayıtlar: gevrek ve ablatif
    kayıtların yön bağımsız bir izin gerilmesi yoktur; karma malzeme için
    veritabanında kaynaklı bir tasarım izni bulunmaz.
    """
    key = str(name or MATERIAL_DEFAULT).strip().lower()
    key = MATERIAL_ALIASES.get(key, key)
    kanonik = materials_db.canonical_name(key)
    if kanonik is None:
        return None, 'material_unknown'
    rec = materials_db.get_material(kanonik)
    etiket = set(rec.get('tags') or ())
    if not {'structural', 'shell'} <= etiket \
            or rec.get('cryogenic_ductility') == 'always_brittle' \
            or rec.get('strength_modes_mixed'):
        return None, 'material_not_supported'
    return rec, kanonik


def available_materials():
    """Gövde ve kanat için seçilebilen kayıtlar: ``[{id, name}]``."""
    out = []
    for ad in materials_db.list_materials():
        rec, _ = resolve_material(ad)
        if rec is not None:
            out.append({'id': ad, 'name': rec['name']})
    return out


def strength_ratio_at(rec, temperature_K):
    """Akma dayanımının sıcaklıktaki oranı (kaydın eğrisi, doğrusal)."""
    egri = rec.get('derating_curve') or {}
    if not egri:
        return None
    t = sorted(egri)
    return float(np.interp(temperature_K - 273.15, t, [egri[k] for k in t]))


# ---------------------------------------------------------------------------
# Boru kesiti ve kabuk burkulması
# ---------------------------------------------------------------------------

def tube_section(diameter_m, wall_m):
    """Halka kesit: alan, atalet momenti, yarıçaplar, kesme katsayısı."""
    ro = 0.5 * diameter_m
    ri = ro - wall_m
    area = math.pi * (ro ** 2 - ri ** 2)
    inertia = 0.25 * math.pi * (ro ** 4 - ri ** 4)
    # τ_max = V·Q/(I·2t), Q = 2(ro³−ri³)/3 (tarafsız eksende)
    shear = (2.0 / 3.0) * (ro ** 3 - ri ** 3) / (inertia * 2.0 * wall_m)
    return {'ro': ro, 'ri': ri, 'r_mid': 0.5 * (ro + ri), 'area': area,
            'inertia': inertia, 'shear_per_force': shear}


def max_von_mises(axial, bending, shear):
    """Çevre boyunca en büyük von Mises (kapalı form, dizi alır).

    Çevre açısında c = cosθ: σ = |σ_a| + σ_b·c, τ = τ_max·√(1−c²).
    σ² + 3τ² c'ye göre ikinci derecedendir; tepe ya uçta (c = 1) ya da
    c* = |σ_a|σ_b/(3τ²−σ_b²) noktasındadır.
    """
    a = np.abs(np.asarray(axial, float))
    b = np.abs(np.asarray(bending, float))
    t2 = 3.0 * np.asarray(shear, float) ** 2
    uc = (a + b) ** 2
    pay = t2 - b ** 2
    with np.errstate(divide='ignore', invalid='ignore'):
        c = np.where(pay > 0.0, a * b / np.where(pay > 0.0, pay, 1.0), 1.0)
    c = np.clip(c, 0.0, 1.0)
    ic = (a + b * c) ** 2 + t2 * (1.0 - c ** 2)
    return np.sqrt(np.maximum(uc, ic))


def knockdown_axial(r_over_t):
    """SP-8007-2020/REV 2 Eş. 9–10 (eksenel basma)."""
    phi = math.sqrt(r_over_t) / 16.0
    return 1.0 - 0.901 * (1.0 - math.exp(-phi))


def knockdown_bending(r_over_t):
    """SP-8007-2020/REV 2 Eş. 14–15 (eğilme)."""
    phi = math.sqrt(r_over_t) / 16.0
    return 1.0 - 0.731 * (1.0 - math.exp(-phi))


def inelastic(sigma_elastic, sigma_limit):
    """Elastik burkulma gerilmesini akma tarafından sınırla (Johnson)."""
    if sigma_elastic <= 0.5 * sigma_limit:
        return sigma_elastic
    return sigma_limit * (1.0 - sigma_limit / (4.0 * sigma_elastic))


def torsion_critical_stress(r_mid, wall_m, length_m, E, nu):
    """SP-8007-2020/REV 2 Eş. 34–36, 38: burulmada kritik kesme [Pa]."""
    rt = r_mid / wall_m
    gamma = 0.67 ** (4.0 / 3.0)                                 # Eş. 35
    Z = length_m ** 2 / (r_mid * wall_m) * math.sqrt(1.0 - nu ** 2)
    if gamma * Z > 78.0 * rt ** 2 * (1.0 - nu ** 2):
        return 0.80 * E / (3.0 * math.sqrt(2.0) * (1.0 - nu ** 2) ** 0.75) \
            * rt ** -1.5                                       # Eş. 36, 38
    return 0.747 * 0.67 * E / (rt ** 1.25 * math.sqrt(length_m / r_mid))


def shell_critical_stresses(diameter_m, wall_m, E, nu, yield_strength,
                            length_m):
    """Kabuğun basma, eğilme ve kesme burkulma gerilmeleri [Pa]."""
    r = tube_section(diameter_m, wall_m)['r_mid']
    rt = r / wall_m
    klasik = E / math.sqrt(3.0 * (1.0 - nu ** 2)) / rt          # Eş. 7, γ=1
    g_c, g_b = knockdown_axial(rt), knockdown_bending(rt)
    # Eş. 16 (uzun kabuk, kesit yassılması): M = 0,987·E·r·t²/√(1−ν²);
    # σ = M/(πr²t).
    yassilma = 0.987 * E / (math.pi * math.sqrt(1.0 - nu ** 2)) / rt
    egilme = min(g_b * klasik, yassilma)
    return {'r_over_t': rt, 'classical': klasik, 'gamma_axial': g_c,
            'gamma_bending': g_b, 'collapse_bending': yassilma,
            'axial': inelastic(g_c * klasik, yield_strength),
            'bending': inelastic(egilme, yield_strength),
            'shear': inelastic(torsion_critical_stress(
                r, wall_m, length_m, E, nu), yield_strength / math.sqrt(3.0)),
            'bending_mode': ('section_collapse' if yassilma < g_b * klasik
                             else 'shell_buckling')}


# ---------------------------------------------------------------------------
# Sütun burkulması
# ---------------------------------------------------------------------------

def column_load_factor(x_m, axial_N, length_m, elements=COLUMN_ELEMENTS):
    """Birim EI için elastik sütun yük çarpanı (EI ile doğrusal).

    Serbest uçan kirişte burkulma dengesi EI·g'' + λ·C(x)·g = 0'dır
    (g = eğim, C = basma kuvveti), iki uçta moment sıfır: g' = 0. Kök g =
    sabit (λ = 0) gövdenin dönmesidir ve denetim/kanat işidir; ilk esnek kök
    aranır. Düzgün gövdede C = P·x/L ile Beal'in 25,67·EI/L² değeri çıkar;
    C sabitken π²EI/L². En büyük basma bütün boyda alınınca bulunan
    π²EI/L² her C(x) için alt sınırdır (Rayleigh oranı); dağılım çözümü
    kuramayınca o kullanılır. Basma yoksa ``None``.
    """
    x = np.asarray(x_m, float)
    basma = -np.asarray(axial_N, float)
    tepe = float(np.max(basma)) if basma.size else 0.0
    if not (tepe > 0.0 and length_m > 0.0):
        return None, 'no_compression'
    alt = math.pi ** 2 / (length_m ** 2 * tepe)
    n = int(elements)
    h = length_m / n
    dg = np.linspace(0.0, length_m, n + 1)
    K, G = np.zeros((n + 1, n + 1)), np.zeros((n + 1, n + 1))
    gp, gw = np.polynomial.legendre.leggauss(3)
    s = 0.5 * (gp + 1.0)
    sekil = np.array([1.0 - s, s])
    for i in range(n):
        d = slice(i, i + 2)
        C = np.interp(dg[i] + s * h, x, basma) / tepe
        K[d, d] += np.array([[1.0, -1.0], [-1.0, 1.0]]) / h
        G[d, d] += (sekil * (C * 0.5 * h * gw)) @ sekil.T
    b = G.sum(axis=0)
    if b.sum() <= 1e-9 * length_m:
        return alt, 'pinned_uniform'
    Z = null_space(b[None, :])          # dönme köküne G-dik altuzay
    kz, gz = Z.T @ K @ Z, Z.T @ G @ Z
    mu = float(eigh(0.5 * (gz + gz.T), 0.5 * (kz + kz.T), eigvals_only=True,
                    subset_by_index=[n - 1, n - 1])[0])
    if mu <= 0.0:
        return None, 'no_compression'
    return max(1.0 / (mu * tepe), alt), 'free_flight'


# ---------------------------------------------------------------------------
# Boru sınaması
# ---------------------------------------------------------------------------

def _check_tube(diameter_m, wall_m, rec, N, V, M, lam_unit, length_m):
    """Bütün hâl × istasyon için gerilme ve emniyet (diziler).

    Emniyet katsayısı yükün katıdır: bütün yükler s ile çarpılınca sınıra
    gelinir. Eğilme, eksenel basma altında k = 1/(1 − s/λ) kadar büyür
    (λ: sütun yük çarpanı); bu yüzden s, büyüme dahil çözülür.
    """
    E, nu = rec['elastic_modulus'], rec['poisson_ratio']
    Fy, Fu = rec['yield_strength'], rec['ultimate_strength']
    k = tube_section(diameter_m, wall_m)
    cr = shell_critical_stresses(diameter_m, wall_m, E, nu, Fy, length_m)
    sa = N / k['area']
    sb = np.abs(M) * k['ro'] / k['inertia']
    tau = np.abs(V) * k['shear_per_force']
    lam = np.array([np.inf if v is None else v * E * k['inertia']
                    for v in lam_unit], float)[:, None]
    basma = np.maximum(-sa, 0.0)
    vm = max_von_mises(sa, sb, tau)

    def malzeme_sf(F):
        with np.errstate(divide='ignore'):
            ust = np.minimum(np.where(vm > 0, F / np.where(vm > 0, vm, 1.0),
                                      np.inf), lam)
        ust = np.where(np.isfinite(ust), ust, NO_LOAD_FACTOR)
        alt = np.zeros_like(ust)
        if not np.any(np.isfinite(lam)):
            return ust
        for _ in range(40):
            s = 0.5 * (alt + ust)
            b = np.maximum(1.0 - s / lam, 1e-9)
            tasma = max_von_mises(s * sa, s * sb / b, s * tau / b) > F
            ust, alt = np.where(tasma, s, ust), np.where(tasma, alt, s)
        return alt

    # Basma lifinde Eş. 41 (basma + eğilme). Tarafsız eksende eğilme yok,
    # kesme en büyüktür: Eş. 46 (basma + burulma), τ_max çevrede sabit
    # sayılır (sıkı taraf; kaynak enine kesme için ayrı bağıntı vermez).
    Rc = basma / cr['axial']
    Rb, Rt = sb / cr['bending'], tau / cr['shear']
    sonlu = np.isfinite(lam)
    LL = np.where(sonlu, lam, 1.0)

    def burkulma_sf(R):
        # s·Rc + s·R/(1 − s/λ) = 1 → Rc·s² − (λ(Rc+R)+1)·s + λ = 0
        B = LL * (Rc + R) + 1.0
        kok = np.sqrt(np.maximum(B ** 2 - 4.0 * Rc * LL, 0.0))
        top = Rc + R
        return np.where(sonlu, 2.0 * LL / (B + kok), np.where(
            top > 0, 1.0 / np.where(top > 0, top, 1.0), NO_LOAD_FACTOR))

    burk = np.minimum(burkulma_sf(Rb), burkulma_sf(Rt))
    # Sütun: Johnson–Euler, kısa uçta kabuk burkulma gerilmesi.
    tepe = basma.max(axis=1)
    kolon = np.full(tepe.shape, np.inf)
    for i, p in enumerate(tepe):
        if p > 0.0 and np.isfinite(lam[i, 0]):
            kolon[i] = inelastic(lam[i, 0] * p, cr['axial']) / p
    return {'section': k, 'critical': cr, 'axial': sa, 'bending': sb,
            'shear': tau, 'von_mises': vm, 'interaction': Rc + np.maximum(Rb, Rt),
            'sf_yield': malzeme_sf(Fy), 'sf_ultimate': malzeme_sf(Fu),
            'sf_buckling': burk, 'sf_column': kolon, 'lambda': lam[:, 0]}


def _min_sf(c):
    """(en küçük emniyet, yöneten kip, (hâl, istasyon))."""
    aday = []
    for ad, alan in (('yield', 'sf_yield'), ('buckling', 'sf_buckling')):
        i = np.unravel_index(int(np.argmin(c[alan])), c[alan].shape)
        aday.append((float(c[alan][i]), ad, i))
    j = int(np.argmin(c['sf_column']))
    if np.isfinite(c['sf_column'][j]):
        ist = int(np.argmin(c['axial'][j]))
        aday.append((float(c['sf_column'][j]), 'column', (j, ist)))
    return min(aday, key=lambda q: q[0])


def _status(sf, target):
    if sf is None:
        return 'not_evaluated'
    if sf < 1.0:
        return 'fails'
    return 'ok' if sf >= target * (1.0 - 1e-9) else 'below_target'


def _bisect_min(f, lo, hi, tol=1e-7):
    """f(t) True olan en küçük t (f artan yönde True); yoksa ``None``."""
    if f(lo):
        return lo
    if not f(hi):
        return None
    while hi - lo > tol:
        m = 0.5 * (lo + hi)
        if f(m):
            hi = m
        else:
            lo = m
    return hi


def _failed(reason, **ek):
    d = {'status': 'not_evaluated', 'reason': reason}
    d.update(ek)
    return d


def validate_options(geometry, options):
    """Kullanıcı girdilerinin sınırları: ``[{field, reason, minimum, maximum}]``.

    Alan adları istekteki ``structural_loads`` yollarıdır; uç bunları 422
    gövdesine olduğu gibi koyabilir.
    """
    opt = options or {}
    af, fn = opt.get('airframe') or {}, opt.get('fins') or {}
    D = _num((geometry or {}).get('body_diameter_m'))
    hata = []

    def bak(blok, alan, yol, alt, ust):
        ham = blok.get(alan)
        if ham is None or ham == '':
            return
        v = _num(ham)
        if isinstance(ham, bool) or v is None or v < alt \
                or (ust is not None and v > ust):
            hata.append({'field': yol, 'reason': 'out_of_range',
                         'minimum': alt, 'maximum': ust})

    bak(af, 'wall_thickness_mm', 'structural_loads.airframe.wall_thickness_mm',
        0.05, None if not D else round(500.0 * D * 0.98, 3))
    bak(af, 'design_safety_factor',
        'structural_loads.airframe.design_safety_factor',
        *SAFETY_FACTOR_RANGE)
    bak(fn, 'thickness_mm', 'structural_loads.fins.thickness_mm', 0.05, 500.0)
    for blok, yol in ((af, 'airframe'), (fn, 'fins')):
        if resolve_material(blok.get('material'))[0] is None:
            hata.append({'field': 'structural_loads.%s.material' % yol,
                         'reason': resolve_material(blok.get('material'))[1],
                         'minimum': None, 'maximum': None})
    if af.get('load_path') not in (None, '', 'auto', 'airframe',
                                   'motor_case'):
        hata.append({'field': 'structural_loads.airframe.load_path',
                     'reason': 'unknown_choice', 'minimum': None,
                     'maximum': None})
    return hata


def tube_carries_to(geometry, loads, options):
    """Borunun yük taşıdığı son istasyon ve gerekçesi.

    Motorun (ya da tankın) dış çapı gövde borusunun içine sığmıyorsa o
    bölgede kesit yükünü motorun kendi cidarı taşır; boru motorun ön
    ucunda biter. ``load_path`` elle verilirse o geçerlidir; yük modülü
    ``engine.carries_airframe_moment`` yayımladıysa o kullanılır.
    """
    L = float(geometry['body_length_m'])
    x0 = _num(geometry.get('engine_x0_m'))
    yol = ((options or {}).get('airframe') or {}).get('load_path') or 'auto'
    motor = (loads or {}).get('engine') or {}
    if x0 is None or x0 >= L:
        return L, 'airframe'
    if yol == 'airframe':
        return L, 'airframe'
    if yol == 'motor_case':
        return x0, 'motor_case'
    if isinstance(motor.get('carries_airframe_moment'), bool):
        tasir = motor['carries_airframe_moment']
    else:
        od, D = _num(geometry.get('engine_od_m')), geometry['body_diameter_m']
        tasir = od is not None and \
            od > float(D) - 2.0 * MANUFACTURING_MIN_THICKNESS_M
    return (x0, 'motor_case') if tasir else (L, 'airframe')


def tube_segments(geometry, loads, options):
    """Borunun yük taşıdığı aralıklar ``[(x0, x1)]`` ve yük yolu.

    Gövdenin kendisi olan tankın (``engine.tanks[].carries_airframe_moment``)
    bulunduğu yerde ayrı boru yoktur; o aralığın dayanımı motor modülünün
    işidir. Yük modülü aralıkları ``tube_spans_m`` ile verirse onlar geçerli.
    """
    burun = _num(geometry.get('nose_length_m')) or 0.0
    son, yol = tube_carries_to(geometry, loads, options)
    verilen = geometry.get('tube_spans_m')
    if isinstance(verilen, (list, tuple)):
        # Yük modülünün çözdüğü aralıklar (tank ve motor kasası çıkarılmış).
        kalan = [(max(float(u), burun), min(float(v), son))
                 for u, v in verilen]
        return [(u, v) for u, v in kalan if v - u >= MIN_TUBE_LENGTH_M], yol
    kalan = [(burun, son)]
    for t in ((loads or {}).get('engine') or {}).get('tanks') or ():
        a, b = _num(t.get('x0_m')), _num(t.get('x1_m'))
        if t.get('carries_airframe_moment') is not True or a is None \
                or b is None:
            continue
        yeni = []
        for p, q in kalan:
            yeni += [(u, v) for u, v in ((p, min(q, a)), (max(p, b), q))
                     if v > u]
        kalan = yeni
    return [(u, v) for u, v in kalan if v - u >= MIN_TUBE_LENGTH_M], yol


def _evaluate_tube(geometry, loads, options, uyari):
    af = (options or {}).get('airframe') or {}
    rec, ad = resolve_material(af.get('material'))
    if rec is None:
        return _failed(ad, material=af.get('material'))
    D = _num(geometry.get('body_diameter_m'))
    L = _num(geometry.get('body_length_m'))
    burun = _num(geometry.get('nose_length_m')) or 0.0
    if not (D and L and D > 0 and L > 0 and 0 <= burun < L):
        return _failed('geometry_missing')
    loads = loads or {}
    alanlar = [loads.get(k) if isinstance(loads.get(k), dict) else {}
               for k in ('axial_N', 'shear_N', 'moment_Nm')]
    x = loads.get('x_m')
    x = np.asarray([] if x is None else x, float)
    haller = list(loads.get('cases') or ())
    # Bir hâlin dizisi eksikse sessizce atlanmaz: en ağır hâl o olabilir.
    if not all(np.size(d.get(c.get('id'), ())) == x.size
               for c in haller for d in alanlar):
        return _failed('loads_missing')
    if not haller or x.size < 3:
        return _failed(loads.get('reason') or 'loads_missing')
    parca, yol = tube_segments(geometry, loads, options)
    if not parca:
        return _failed('no_tube_between_nose_and_engine', load_path=yol)
    son = parca[-1][1]
    boy = sum(b - a for a, b in parca)
    en_uzun = max(b - a for a, b in parca)
    ist = np.concatenate([np.concatenate([[a], x[(x > a) & (x < b)], [b]])
                          for a, b in parca])
    kimlik = [c['id'] for c in haller]

    Nt, Vt, Mt = (np.array([np.asarray(d[k], float) for k in kimlik])
                  for d in alanlar)
    if not (np.isfinite(Nt).all() and np.isfinite(Vt).all()
            and np.isfinite(Mt).all()):
        return _failed('loads_not_finite')
    N, V, M = (np.array([np.interp(ist, x, s) for s in d])
               for d in (Nt, Vt, Mt))
    lam_unit, sutun_kip = [], None
    for s in Nt:
        lam, kip = column_load_factor(x, s, L)
        lam_unit.append(lam)
        if lam is not None:
            sutun_kip = kip
    hedef = _num(af.get('design_safety_factor')) or DESIGN_SAFETY_FACTOR_DEFAULT

    def bak(t):
        return _check_tube(D, t, rec, N, V, M, lam_unit, en_uzun)

    t_alt = 0.5 * D / (SHELL_R_OVER_T_MAX - 0.5 + 1e-6)
    t_ust = 0.5 * D * WALL_MAX_FRACTION
    gereken = _bisect_min(lambda t: _min_sf(bak(t))[0] >= hedef, t_alt, t_ust)
    girilen = _num(af.get('wall_thickness_mm'))
    if girilen is not None:
        t, kaynak = girilen * 1e-3, 'entered'
        if not 0.0 < t < 0.49 * D:
            return _failed('wall_out_of_range')
        if (0.5 * D - 0.5 * t) / t >= SHELL_R_OVER_T_MAX:
            return _failed('wall_too_thin_for_shell_data',
                           wall_thickness_mm=girilen,
                           minimum_wall_mm=_json(t_alt * 1e3))
    else:
        kaynak = 'sized'
        if gereken is None:
            return dict(_failed('target_not_reachable'), status='fails',
                        target=hedef, material=af.get('material') or
                        MATERIAL_DEFAULT, material_name=rec['name'])
        t = _round_up(max(gereken, MANUFACTURING_MIN_THICKNESS_M))
        # Kaynağın r/t sınırı da alt sınırdır (yalnız çok büyük çap).
    c = bak(t)
    sf, yonet, (ih, ix) = _min_sf(c)
    if gereken is None:
        neden = None
    elif gereken <= MANUFACTURING_MIN_THICKNESS_M:
        neden = 'manufacturing'
    else:
        neden = ('strength' if _min_sf(bak(gereken))[1] == 'yield'
                 else 'buckling')
    cr = c['critical']
    # --- bölmeler ---------------------------------------------------------
    fin = geometry.get('fins') or {}
    ic_sinir = [v for v in (_num(geometry.get('engine_x0_m')),
                            _num(fin.get('position_m'))) if v is not None]
    adim = max(boy / 10.0, 0.1 * D)
    aralik = []
    for p, q in parca:
        kes = sorted({p, q} | {v for v in ic_sinir
                               if p + 1e-6 < v < q - 1e-6})
        for a, b in zip(kes[:-1], kes[1:]):
            m = max(1, int(round((b - a) / adim)))
            aralik += [(a + (b - a) * k / m, a + (b - a) * (k + 1) / m)
                       for k in range(m)]
    en_az = np.minimum(c['sf_yield'], c['sf_buckling'])
    kolon_sf = float(np.min(c['sf_column']))
    bolme = []
    for a, b in aralik:
        ic = np.where((ist >= a - 1e-9) & (ist <= b + 1e-9))[0]
        if ic.size == 0:
            ic = np.array([int(np.argmin(np.abs(ist - 0.5 * (a + b))))])
        alt = en_az[:, ic]
        i, j = np.unravel_index(int(np.argmin(alt)), alt.shape)
        j = ic[j]
        lam = c['lambda'][i]
        bolme.append({
            'x0_m': _json(a), 'x1_m': _json(b), 'x_m': _json(ist[j]),
            'case': kimlik[i],
            'axial_stress_MPa': _json(c['axial'][i, j] / 1e6),
            'bending_stress_MPa': _json(c['bending'][i, j] / 1e6),
            'shear_stress_MPa': _json(c['shear'][i, j] / 1e6),
            'von_mises_MPa': _json(c['von_mises'][i, j] / 1e6),
            'yield_safety_factor': _sf(c['sf_yield'][i, j]),
            'ultimate_safety_factor': _sf(c['sf_ultimate'][i, j]),
            'buckling': {
                'critical_axial_MPa': _json(cr['axial'] / 1e6),
                'critical_bending_MPa': _json(cr['bending'] / 1e6),
                'critical_shear_MPa': _json(cr['shear'] / 1e6),
                'interaction': _json(c['interaction'][i, j]),
                'safety_factor': _sf(c['sf_buckling'][i, j])},
            'column_safety_factor': _sf(kolon_sf),
            'moment_amplification': _json(
                1.0 / (1.0 - 1.0 / lam) if np.isfinite(lam) and lam > 1.0
                else (1.0 if not np.isfinite(lam) else None))})
    kutle = rec['density'] * c['section']['area'] * boy
    r = c['section']['r_mid']
    if en_uzun / r > SHELL_L_OVER_R_CAUTION:
        uyari.append(_warn('shell_length_ratio_unverified', 'info',
                           length_over_radius=round(en_uzun / r, 1),
                           limit=SHELL_L_OVER_R_CAUTION))
    od, ex0 = _num(geometry.get('engine_od_m')), _num(
        geometry.get('engine_x0_m'))
    if od is not None and ex0 is not None and son > ex0 + 1e-6 \
            and 2.0 * t > D - od + 1e-5:
        uyari.append(_warn('tube_overlaps_engine', 'warning',
                           wall_mm=round(t * 1e3, 3),
                           room_mm=round(500.0 * (D - od), 3)))
    if len(parca) > 1 or any(
            t.get('carries_airframe_moment') is True for t in
            (loads.get('engine') or {}).get('tanks') or ()):
        uyari.append(_warn('tank_walls_carry_loads', 'info'))
    if yol == 'motor_case':
        uyari.append(_warn('motor_case_carries_loads', 'info',
                           tube_end_m=round(son, 3)))
    durum = _status(sf, hedef)
    if kaynak == 'entered' and gereken is not None and durum != 'ok':
        uyari.append(_warn('wall_below_required', 'critical'
                           if durum == 'fails' else 'warning',
                           entered_mm=girilen,
                           required_mm=round(max(
                               _round_up(gereken),
                               MANUFACTURING_MIN_THICKNESS_M) * 1e3, 3)))
    return {
        'status': durum, 'reason': None,
        'material': af.get('material') or MATERIAL_DEFAULT,
        'material_key': ad, 'material_name': rec['name'],
        'wall_thickness_mm': round(t * 1e3, 6), 'wall_source': kaynak,
        'required_wall_mm': None if gereken is None else _json(gereken * 1e3),
        'minimum_wall_reason': neden,
        'manufacturing_minimum_mm': MANUFACTURING_MIN_THICKNESS_M * 1e3,
        'load_path': yol, 'x0_m': _json(parca[0][0]), 'x1_m': _json(son),
        'segments': [{'x0_m': _json(a), 'x1_m': _json(b)} for a, b in parca],
        'radius_over_thickness': _json(cr['r_over_t']),
        'knockdown': {'axial': _json(cr['gamma_axial']),
                      'bending': _json(cr['gamma_bending']),
                      'bending_mode': cr['bending_mode']},
        'column': {'end_condition': sutun_kip or 'no_compression',
                   'load_factor': _json(np.min(c['lambda']))},
        'sections': bolme,
        'minimum_safety_factor': _sf(sf), 'governing': yonet,
        'governing_x_m': _json(ist[ix]), 'governing_case': kimlik[ih],
        'case': kimlik[ih],
        'yield_safety_factor': _sf(np.min(c['sf_yield'])),
        'ultimate_safety_factor': _sf(np.min(c['sf_ultimate'])),
        'buckling_safety_factor': _sf(np.min(c['sf_buckling'])),
        'column_safety_factor': _sf(kolon_sf),
        'target': _json(hedef), 'tube_mass_kg': _json(kutle),
        'mass_check': None}


# ---------------------------------------------------------------------------
# Kanat: çırpınma ve kök eğilmesi
# ---------------------------------------------------------------------------

def flutter_parameter_X(aspect_ratio, thickness_ratio, pressure_Pa):
    """TN 4197 Eş. 19'un X'i, yerel basınçla [Pa]: X·p/p0."""
    A, tc = aspect_ratio, thickness_ratio
    return TN4197_FACTOR * pressure_Pa * A ** 3 / (tc ** 3 * (A + 2.0))


def flutter_mach(shear_modulus_Pa, aspect_ratio, taper, thickness_ratio,
                 pressure_Pa):
    """TN 4197 Eş. 18: hesaplanan çırpınma hızı / ses hızı (V_ç/a)."""
    payda = flutter_parameter_X(aspect_ratio, thickness_ratio, pressure_Pa) \
        * 0.5 * (taper + 1.0)
    return np.sqrt(shear_modulus_Pa / payda)


def flutter_required_mach(mach):
    """V_ç/a'nın aşması gereken değer: uçuş Mach'ı; ses hızı civarı ve
    üstünde ayrıca TN 4197 Şekil 3 bandının güvenli kenarı."""
    M = np.asarray(mach, float)
    return np.where(M >= TN4197_TRANSONIC_MACH,
                    np.maximum(M, TN4197_BAND_SAFE), M)


def single_fin_force(total_force_N, count):
    """Yük düzlemine dik duran tek kanadın normal kuvveti.

    Kanat i'nin kuvveti sinφ_i ile, düzleme katkısı sin²φ_i ile gider;
    n ≥ 3 eşit aralıklı kanatta Σsin²φ = n/2, en yüklü kanat F·2/n. İki
    kanatta ikisi de dikse F/2; yuvarlanma açısı bilinmediği için F.
    """
    return abs(total_force_N) * 2.0 / max(int(count), 2)


def fin_spanwise_centroid(span_m, taper):
    """Yükün kökten uzaklığı: alan merkezi ile eliptik dağılımın büyüğü."""
    alan = (1.0 + 2.0 * taper) / (3.0 * (1.0 + taper))
    return span_m * max(alan, ELLIPTIC_LOAD_CENTROID)


def _ascent(options):
    """(Mach, irtifa) yükseliş dilimi (tepe dahil); yoksa ``None``."""
    def dizi(v):
        return np.atleast_1d(np.asarray([] if v is None else v, float))
    m = dizi((options or {}).get('mach'))
    h = dizi((options or {}).get('altitude_m'))
    if m.size == 0 or m.size != h.size:
        return None
    n = int(np.argmax(np.where(np.isfinite(h), h, -np.inf))) + 1
    m, h = m[:n], h[:n]
    iyi = np.isfinite(m) & np.isfinite(h)
    return (m[iyi], h[iyi]) if iyi.any() else None


def _fin_force(loads):
    """(en büyük kanat kuvveti [N], hâl) — kesit yüklerinin hava kalemi."""
    en, hal = None, None
    for c in (loads or {}).get('cases') or ():
        for a in c.get('aero') or ():
            f = _num(a.get('force_N'))
            if a.get('part') == 'fins' and f is not None \
                    and (en is None or abs(f) > en):
                en, hal = abs(f), c.get('id')
    return en, hal


def _evaluate_fins(geometry, loads, options, uyari):
    fn = (options or {}).get('fins') or {}
    f = geometry.get('fins') or None
    if not f or not _num(f.get('count')) or int(f['count']) < 1:
        return _failed('no_fins')
    rec, ad = resolve_material(fn.get('material'))
    if rec is None:
        return _failed(ad, material=fn.get('material'))
    n = int(f['count'])
    cr, ct = _num(f.get('root_chord_m')), _num(f.get('tip_chord_m'))
    s = _num(f.get('span_m'))
    if not (cr and s and cr > 0 and s > 0 and ct is not None and ct >= 0):
        return _failed('geometry_missing')
    ucus = _ascent(options)
    if ucus is None:
        return _failed('flight_series_missing')
    M, h = ucus
    atm = [_atmosphere_full(v) for v in h]
    p = np.array([q[2] for q in atm])
    a_ses = np.array([q[1] for q in atm])
    taper = ct / cr
    A = 2.0 * s / (cr + ct)                    # tek açık panel: s²/alan
    c_uzun = max(cr, ct)
    G = rec['elastic_modulus'] / (2.0 * (1.0 + rec['poisson_ratio']))
    af = (options or {}).get('airframe') or {}
    hedef = _num(af.get('design_safety_factor')) or DESIGN_SAFETY_FACTOR_DEFAULT
    kuvvet, hal = _fin_force(loads)
    kol = fin_spanwise_centroid(s, taper)
    tek = None if kuvvet is None else single_fin_force(kuvvet, n)
    gerek = flutter_required_mach(M)
    ucan = M > 1e-6

    def bak(t):
        # Sabit kalınlıklı levha: t/c en uzun veterde en küçüktür (sıkı).
        N = flutter_mach(G, A, taper, t / c_uzun, p)
        oran = np.where(ucan, N / np.where(ucan, gerek, 1.0), np.inf)
        i = int(np.argmin(oran))
        hiz = float(np.min(np.where(ucan, N / np.where(ucan, M, 1.0),
                                    np.inf)))
        kok = None if tek is None else 6.0 * tek * kol / (cr * t ** 2)
        kok_sf = None if not kok else rec['yield_strength'] / kok
        return {'sf': float(oran[i]), 'i': i, 'N': float(N[i]),
                'speed_ratio': hiz, 'root': kok, 'root_sf': kok_sf}

    def en_az(b):
        return min(b['sf'], b['root_sf'] if b['root_sf'] else math.inf)

    gereken = _bisect_min(lambda t: en_az(bak(t)) >= hedef, 1e-5, 0.25 * cr)
    girilen = _num(fn.get('thickness_mm'))
    if girilen is not None:
        t, kaynak = girilen * 1e-3, 'entered'
        if not 0.0 < t < cr:
            return _failed('thickness_out_of_range')
    elif gereken is None:
        return dict(_failed('target_not_reachable'), status='fails',
                    target=hedef)
    else:
        t, kaynak = _round_up(max(gereken, MANUFACTURING_MIN_THICKNESS_M)), \
            'sized'
    b = bak(t)
    i = b['i']
    egilme_yok = b['root_sf'] is None
    sf = en_az(b)
    durum = _status(sf, hedef)
    if tek is None:
        uyari.append(_warn('fin_force_missing', 'warning'))
        if durum == 'ok':
            durum = 'not_evaluated'
    if not TN4197_TC_RANGE[0] <= t / c_uzun <= TN4197_TC_RANGE[1] or \
            not TN4197_AR_RANGE[0] <= A <= TN4197_AR_RANGE[1]:
        uyari.append(_warn('flutter_outside_chart_range', 'warning',
                           thickness_ratio=round(t / c_uzun, 4),
                           aspect_ratio=round(A, 3)))
    if kaynak == 'entered' and durum in ('fails', 'below_target') \
            and gereken is not None:
        uyari.append(_warn('fin_thickness_below_required', 'critical'
                           if durum == 'fails' else 'warning',
                           entered_mm=girilen,
                           required_mm=round(max(
                               _round_up(gereken),
                               MANUFACTURING_MIN_THICKNESS_M) * 1e3, 3)))
    if M.size < 2:
        uyari.append(_warn('flutter_single_instant', 'warning',
                           mach=round(float(M[0]), 2)))
    if float(np.max(M)) >= TN4197_TRANSONIC_MACH:
        uyari.append(_warn('flutter_screening_only', 'info',
                           boundary_low=round(TN4197_BAND_UNSAFE, 2),
                           boundary_high=round(TN4197_BAND_SAFE, 2)))
    alan = 0.5 * (cr + ct) * s
    return {
        'status': durum,
        'reason': 'fin_force_missing' if tek is None else None,
        'material': fn.get('material') or MATERIAL_DEFAULT,
        'material_key': ad, 'material_name': rec['name'],
        'flutter_speed_m_s': _json(b['N'] * a_ses[i]),
        'flutter_safety_factor': _json(b['sf']),
        'flutter_speed_ratio': _json(b['speed_ratio']),
        'flutter_governing': ('transonic_chart' if gerek[i] > M[i]
                              else 'speed'),
        'flutter_at': {'mach': _json(M[i]), 'altitude_m': _json(h[i]),
                       'speed_m_s': _json(M[i] * a_ses[i]),
                       'calculated_flutter_mach': _json(b['N']),
                       'required_flutter_mach': _json(gerek[i])},
        'single_fin_force_N': _json(tek), 'root_case': hal, 'case': hal,
        'load_arm_m': _json(kol),
        'root_bending_MPa': None if egilme_yok else _json(b['root'] / 1e6),
        'root_safety_factor': _json(b['root_sf']),
        'minimum_safety_factor': _sf(sf),
        'governing': ('root_bending' if b['root_sf'] and
                      b['root_sf'] < b['sf'] else 'flutter'),
        'target': _json(hedef),
        'thickness_mm': round(t * 1e3, 6), 'thickness_source': kaynak,
        'required_thickness_mm': None if gereken is None
        else _json(gereken * 1e3),
        'manufacturing_minimum_mm': MANUFACTURING_MIN_THICKNESS_M * 1e3,
        'aspect_ratio': _json(A), 'taper_ratio': _json(taper),
        'thickness_ratio': _json(t / c_uzun),
        'mass_kg': _json(n * alan * t * rec['density'])}


# ---------------------------------------------------------------------------
# Aerodinamik ısınma ve kütle karşılaştırması
# ---------------------------------------------------------------------------

def _heating(options, kayitlar, uyari):
    """Toplama sıcaklığı ⟷ malzeme sınırı. Cidar sıcaklığı HESAPLANMAZ."""
    ucus = _ascent(options)
    if ucus is None:
        return None
    M, h = ucus
    T0 = np.array([_atmosphere_full(v)[3] for v in h]) \
        * (1.0 + 0.5 * (GAMMA_AIR - 1.0) * M ** 2)
    i = int(np.argmax(T0))
    cikti = {'max_total_temperature_K': _json(T0[i]), 'mach': _json(M[i]),
             'altitude_m': _json(h[i]), 'max_mach': _json(np.max(M)),
             'parts': []}
    for parca, ad in kayitlar:
        rec = materials_db.get_material(ad)
        sinir = materials_db.temperature_limits(rec)['allowable_K']
        oran = strength_ratio_at(rec, float(T0[i]))
        cikti['parts'].append({'part': parca, 'material_limit_K': sinir,
                               'yield_ratio_at_total_temperature':
                               _json(oran)})
        asti = sinir is not None and T0[i] > sinir
        if asti or (np.max(M) > HEATING_MACH and 'luminum' in rec['name']):
            uyari.append(_warn(
                'aero_heating_above_material_limit' if asti
                else 'aero_heating_not_evaluated', 'warning', part=parca,
                material=rec['name'], total_temperature_K=round(float(T0[i])),
                limit_K=sinir, mach=round(float(M[i]), 2),
                yield_ratio=None if oran is None else round(oran, 2)))
    return cikti


def evaluate(geometry, loads, options):
    """Gövde borusu ve kanat dayanımı.

    Args:
        geometry: ``body_diameter_m, body_length_m, nose_length_m, fins,
            engine_x0_m, engine_od_m, entered_airframe_mass_kg`` (SI).
        loads: ``vehicle_loads.from_flight`` sözlüğü (``cases, x_m,
            axial_N, shear_N, moment_Nm`` ve varsa ``engine``).
            Eksenel kuvvet basmada eksi.
        options: ``{'airframe': {...}, 'fins': {...}, 'mach': [...],
            'altitude_m': [...]}``; irtifa deniz seviyesinden.
    """
    geometry, options = geometry or {}, options or {}
    uyari = []
    gecersiz = validate_options(geometry, options)
    if gecersiz:
        d = _failed('invalid_input', invalid_fields=gecersiz)
        return {'airframe': d, 'fins': dict(d), 'heating': None,
                'warnings': [], 'not_modelled': [], 'sources': list(SOURCES)}
    if (loads or {}).get('status') == 'not_evaluated':
        d = _failed(loads.get('reason') or 'loads_missing')
        boru, kanat = d, dict(d)
    else:
        boru = _evaluate_tube(geometry, loads, options, uyari)
        kanat = _evaluate_fins(geometry, loads, options, uyari)
    kayit = [(p, d['material_key']) for p, d in
             (('airframe', boru), ('fins', kanat)) if d.get('material_key')]
    for ad in dict.fromkeys(a for _, a in kayit):
        rec = materials_db.get_material(ad)
        uyari.append(_warn('typical_material_strength', 'info',
                           material=rec['name'],
                           yield_MPa=rec['yield_strength'] / 1e6,
                           ultimate_MPa=rec['ultimate_strength'] / 1e6))
    isi = _heating(options, kayit, uyari)
    girilen = _num(geometry.get('entered_airframe_mass_kg'))
    if boru.get('tube_mass_kg') is not None:
        toplam = boru['tube_mass_kg'] + (kanat.get('mass_kg') or 0.0)
        ok = None if girilen is None else bool(girilen >= toplam)
        boru['mass_check'] = {
            'entered_airframe_kg': _json(girilen),
            'tube_kg': boru['tube_mass_kg'],
            'fins_kg': _json(kanat.get('mass_kg')), 'ok': ok}
        if ok is False:
            # Uçan araç bu yapıyla kurulamaz: yükler ve tepe irtifası hafif
            # aracındır.
            uyari.append(_warn('airframe_mass_below_structure', 'critical',
                               entered_kg=round(girilen, 3),
                               tube_kg=round(boru['tube_mass_kg'], 3),
                               fins_kg=round(kanat.get('mass_kg') or 0.0, 3)))
    return {'airframe': boru, 'fins': kanat, 'heating': isi,
            'warnings': uyari,
            'not_modelled': [{'code': k} for k in NOT_MODELLED],
            'sources': list(SOURCES)}
