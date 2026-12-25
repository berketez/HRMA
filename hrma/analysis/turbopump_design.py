# -*- coding: utf-8 -*-
"""Turbopompa pompa ön tasarımı — indüser, çark meridyeni + kanat, salyangoz.

``turbopump_sizing.size_pump`` devri, kademe sayısını ve çark çapını verir;
bu modül o noktadan devam eder ve ÇİZİLEBİLİR geometriyi üretir:

    (Q, N, NPSH_a) -> indüser giriş çapı (Brumfield) -> uç kanat açısı,
        helis hatvesi, katılık, boy -> kavitasyon hükmü (iki bağımsız yol)
    (Q, H, D2)     -> çark çıkış genişliği b2, giriş/çıkış hız üçgenleri,
        kanat açıları, meridyen kontur, kanat kamberi
    (Q, H, D2, b2) -> salyangoz kesitleri + koni difüzör

Tasarım belgesi: ``docs/tasarim/kapsam-turbo/B1_tasarim.md`` §1.1-1.3, §1.6.

Kaynaklar (hepsi birincil, sayfa görüntüsünden okundu)
------------------------------------------------------
[SP-8052]  NASA SP-8052, "Liquid Rocket Engine Turbopump Inducers" (1971).
[SP-8107]  NASA SP-8107, "Turbopump Systems for Liquid Rocket Engines" (1974).
[SP-8109]  NASA SP-8109, "Liquid Rocket Engine Centrifugal Flow Turbopumps"
           (1973).
[SP-125]   Huzel & Huang, NASA SP-125 (1967), §6.3.

B1 BELGESİNDEN SAPMALAR (nedeni kaynak erişimi)
-----------------------------------------------
* P2 (b2) ve V1 (salyangoz) için B1, Stepanoff'un K_m2(Ns) ve K_3(Ns)
  grafiklerini ister. Stepanoff (1957) ve Gülich (2014) bu kulvarda elde
  değildi: "kaynak doğrulanmadı". Grafik uydurulmadı; yerine
    - b2: SP-8109 Tablo I (D2, b2) + SP-8107 Tablo II (N, Q, H) verisinden
      en küçük karelerle kurulan b2/D2(Ns) bağıntısı
      (``EXIT_WIDTH_CALIBRATION``; RL10 bilerek dışarıda, sınamadır);
    - salyangoz: SP-8109 §3.4.1.3.1'in önerdiği sabit açısal momentum
      yöntemi (kapalı form); sabit hız yöntemi K_v verilirse kullanılır.
* P4 (Gülich verim korelasyonu) yok; yerine yayımlanmış pompaların verim
  bandı bilgi olarak verilir (``published_efficiency_band``).

Birimler SI. Kullanıcıya görünen metinler İngilizce, çıktı JSON-güvenlidir.
Eksik ya da aralık dışı girdi adıyla reddedilir; hesaplanmayan büyüklük
yayımlanmaz.
"""

import math
from typing import Dict, List, Optional

from hrma.constants import G_0, PA_PER_PSI
from hrma.analysis._input_guards import (
    require_non_negative, require_positive, require_whole_number)
from hrma.analysis.turbopump_sizing import (
    M_PER_FT, M_PER_IN, NSS_NO_INDUCER_MAX_US, m3s_to_gpm, m_to_ft,
    npsh_required_m, size_pump, specific_speed_us)

__all__ = [
    'brumfield_optimum_flow_coefficient',
    'npsh_critical_empirical_ratio',
    'corrected_suction_specific_speed_us',
    'inducer_mean_tip_diameter_from_head',
    'design_inducer',
    'exit_width_ratio',
    'shroud_axial_extent',
    'design_impeller',
    'blade_camber',
    'meridional_profile',
    'meridional_camber',
    'design_volute',
    'design_conical_diffuser',
    'published_efficiency_band',
    'design_pump',
    'size_boosted_pump',
    'NOT_MODELLED',
]

FPS = M_PER_FT  # 1 ft/s -> m/s

# ===========================================================================
# İNDÜSER sabitleri
# ===========================================================================
#: Göbek/uç çap oranı bandı: arkadan tahrik 0,2-0,4 [SP-8052 §3.1.2, s. 50].
INDUCER_HUB_TIP_RATIO_BAND = (0.2, 0.4)
INDUCER_HUB_TIP_RATIO_DEFAULT = 0.30    # bandın ortası
#: Akış katsayısı: tasarımda 0,07'nin çok altına inme [SP-8107 §3.2.2.1;
#: s. 66 "nadiren 0,07'nin altında"]; üst uç 0,20 [SP-125 Tablo 6-5, s. 213].
INDUCER_PHI_BAND = (0.07, 0.20)
#: Hücum/kanat açısı oranı 0,35 (ince) - 0,50 (kalın), tercih 0,425
#: [SP-8052 §3.1.9, s. 57].
INDUCER_INCIDENCE_RATIO_BAND = (0.35, 0.50)
INDUCER_INCIDENCE_RATIO_DEFAULT = 0.425
#: Kanat sayısı 2-5, tercih 3 [SP-8052 §3.1.14, s. 59].
INDUCER_BLADE_COUNT_BAND = (2, 5)
INDUCER_BLADE_COUNT_DEFAULT = 3
#: Düşük başlı indüser katılığı 2,5 [SP-8052 §3.1.15, s. 59].
INDUCER_SOLIDITY_DEFAULT = 2.5
#: Düz plaka (sabit hatve) indüserin azami baş katsayısı [SP-8052 §3.1.10].
INDUCER_PSI_FLAT_PLATE_MAX = 0.075
#: Düşük başlı / yüksek başlı ayrımı [SP-8052 §2, s. 3].
INDUCER_PSI_LOW_HEAD_MAX = 0.15
#: Deneyle ulaşılmış kanat kavitasyon sayısı K* [SP-8052 §2.1.3, s. 12].
BLADE_CAVITATION_NUMBER_DEMONSTRATED = (0.006, 0.010)
#: Çıkışta yerel dolaşım payı: SP-125 örneği 14°30' - 13°3' [s. 217].
INDUCER_EXIT_DEVIATION_DEG = 1.45
#: Kaçaklar: indüser ucu Q'nun %2-6'sı, çark %1-5'i [SP-125 s. 214, s. 207];
#: varsayılanlar bandın ortası.
INDUCER_LEAKAGE_BAND = (0.02, 0.06)
INDUCER_LEAKAGE_DEFAULT = 0.04
IMPELLER_LEAKAGE_BAND = (0.01, 0.05)
IMPELLER_LEAKAGE_DEFAULT = 0.03

INDUCER_SOURCE = (
    'NASA SP-8052 (1971): Brumfield optimum flow coefficient, Eqs. 2-8 and '
    '62-65 (inlet tip diameter from Q, N and NPSH); hub/tip ratio 0.2-0.4 '
    'for rear drive (Sec. 3.1.2); incidence/blade angle ratio 0.425 (Sec. '
    '3.1.9); constant-lead leading edge r*tan(beta) = const with a maximum '
    'head coefficient of about 0.075 (Sec. 3.1.10); three blades (Sec. '
    '3.1.14); solidity 2.5 (Sec. 3.1.15).')
NPSH_EMPIRICAL_SOURCE = (
    'NASA SP-8107 (1974) p. 52, Eqs. 7-8, first term: '
    'NPSH/(c_m^2/2g) = 0.931/phi_t^(4/9), correlated on the J-2, Atlas '
    'sustainer and Thor pumps. The thermodynamic suppression head term is '
    'NOT credited (conservative; equal to the room-temperature water '
    'value).')

# ===========================================================================
# ÇARK sabitleri
# ===========================================================================
#: b2 kalibrasyonu: (ad, N rpm, Q gpm, H_kademe ft, D2 in, b2 in).
#: D2 ve b2: NASA SP-8109 Tablo I (s. 26); N, Q, H: NASA SP-8107 Tablo II
#: (s. 4). Yalnız iki tabloda motor adı BİREBİR aynı olan tek kademeli
#: santrifüj pompalar. RL10A-3-3A ve Titan AJ-5/AJ-7 çiftleri bilerek
#: DIŞARIDA: onlar bağımsız sınama noktasıdır.
EXIT_WIDTH_CALIBRATION = (
    ('F-1 oxidizer (Mark 10)', 5488.0, 25200.0, 3097.0, 19.50, 2.70),
    ('F-1 RP-1 (Mark 10)', 5488.0, 15250.0, 5168.0, 23.40, 1.70),
    ('H-1 RP-1 (Mark 3)', 6680.0, 2130.0, 2719.0, 14.25, 0.85),
    ('J-2 oxidizer (Mark 15-O)', 8753.0, 2920.0, 2185.0, 10.20, 0.74),
    ('LR87-AJ-3 oxidizer', 7949.0, 2600.0, 1510.0, 9.87, 0.94),
    ('LR87-AJ-3 RP-1', 8780.0, 1630.0, 2881.0, 10.99, 0.67),
    ('LR91-AJ-3 oxidizer', 8945.0, 1100.0, 1613.0, 8.33, 0.64),
    ('LR91-AJ-3 RP-1', 25207.0, 659.0, 3024.0, 4.35, 0.40),
)
EXIT_WIDTH_SOURCE = (
    'Impeller exit width ratio b2/D2 as a power law in the stage specific '
    'speed, fitted to eight flown pumps (D2, b2: NASA SP-8109 (1973) Table '
    'I, p. 26; N, Q, H: NASA SP-8107 (1974) Table II, p. 4), all with blade '
    'exit angles of 22.5-25 deg. The RL10 is not in the fit. The Stepanoff '
    'K_m2 chart named in the design document was not available (source not '
    'verified) and is not used.')
# C8 (23 Ara 2026) — bağıntının değişkeni neden b2/D2? Önceki biçim K =
# c_m2/√(2gH) idi; b2 = Q/(π·D2·K·√(2gH)) D2 ile TERS orantılıdır. Uydurma
# pompalarında baş katsayısı ψ = 0,42-0,53 dar banttadır, RL10'da 0,60 ve
# 0,73: aynı baş için küçük çark, eski biçimde geniş ağız demekti (LOX +%35,8,
# yakıt 2 +%27,3). b2/D2(Ns) aynı sekiz pompaya aynı iki katsayıyla uyar.
# Denenip ELENEN: φ2 = c_m2/u2 (Ns) — LOX +%61.
#: Çarkın örtü eksenel boyu: (ad, z_örtü, r_göz, r2) [px, 400 dpi]. NASA
#: SP-8107 (1974) Şekil 1 (J-2), 4 (MA-5 booster), 6 (F-1) kesitlerinden elle
#: okundu (±5 px; F-1 LOX ±12 px). z_örtü: dönen örtünün giriş dudağından
#: çıkıştaki ön yüze eksenel uzaklık. YLR87 (Şekil 5) kullanılmadı: indüserle
#: çark tek gövde ve örtüsüz, göz düzlemi çizimde belirsiz.
IMPELLER_AXIAL_CALIBRATION = (
    ('J-2 oxidizer', 222.0, 371.0, 558.0),
    ('F-1 oxidizer', 108.0, 356.0, 438.0),
    ('F-1 RP-1', 152.0, 365.0, 532.0),
    ('MA-5 booster oxidizer', 140.0, 255.0, 413.0),
    ('MA-5 booster RP-1', 174.0, 216.0, 503.0),
)
IMPELLER_AXIAL_SOURCE = (
    'shroud axial extent z_s/r2 = a*(1 - r_eye/r2)^p, fitted to five '
    'shrouded impellers measured on the section drawings of NASA SP-8107 '
    '(1974) Figs. 1, 4 and 6 (J-2, MA-5 booster, F-1). Checked against '
    'drawings outside the fit: RL10A-3-3 (Fig. 3) and Mark 29 (Fig. 32).')
#: Bağıntının sınandığı (1 - r_göz/r2) aralığı: 0,187-0,571 uydurma; üst uç
#: 0,66 RL10A-3-3 yakıt çarkıyla sınandı.
IMPELLER_AXIAL_RANGE = (0.187, 0.66)
#: Çark kanadının giriş kenarı, göz düzleminden meridyen Bezier parametresinin
#: %4'ü kadar geridedir (ASSUMED; tasarım açıyı gözde verir). Sarım açısı ve
#: çizim (``blade_geometry``) aynı sayıyı kullanır.
IMPELLER_LE_FRACTION = 0.04
#: Yayımlanmış pompa verimleri (SP-8109 Tablo I): (Ns_bep, D2 in, eta).
PUBLISHED_PUMP_EFFICIENCY = (
    (1130, 10.75, 0.72), (1860, 9.42, 0.75), (1750, 4.93, 0.74),
    (1590, 4.75, 0.68), (945, 8.75, 0.62), (980, 10.99, 0.55),
    (1650, 9.87, 0.65), (1864, 4.35, 0.60), (1169, 8.33, 0.65),
    (1440, 6.97, 0.68), (914, 12.25, 0.65), (960, 12.25, 0.70),
    (1000, 12.25, 0.70), (1125, 10.70, 0.66), (760, 14.25, 0.72),
    (2140, 19.5, 0.74), (1200, 23.4, 0.76), (1600, 10.2, 0.81),
    (670, 11.0, 0.67), (1000, 11.5, 0.76))
#: Daralma katsayıları: giriş 0,75-0,90, çıkış 0,85-0,95 [SP-125 s. 209].
CONTRACTION_INLET_BAND = (0.75, 0.90)
CONTRACTION_INLET_DEFAULT = 0.82        # SP-125 örnek 6-7
CONTRACTION_EXIT_BAND = (0.85, 0.95)
#: Kanat tıkanması: girişte serbest alan > %80, çıkışta > %85
#: [SP-8109 §3.3.1.3, s. 67].
FREE_AREA_INLET_MIN = 0.80
FREE_AREA_EXIT_MIN = 0.85
#: Kanat kenarı kalınlığı tipik 0,12 in [SP-125 s. 209].
BLADE_THICKNESS_TYPICAL_M = 0.12 * M_PER_IN
#: Hassas dökümle kanat/cidar alt sınırı 0,030 in: küçük parçada ulaşılabilen
#: en ince duvar [Signicast "Investment Casting Design Guide"; Machine Design,
#: "Getting the Most from Investment Casting": "absolute minimum limit of
#: 0.030 in.", yaygın değer 3/32 in; ikisi de 23 Ara 2026'da okundu]. NASA
#: SP-8109/SP-125 sayısal alt sınır vermez.
BLADE_CASTABLE_MIN_M = 0.030 * M_PER_IN
BLADE_CASTABLE_SOURCE = (
    'smallest investment-cast wall 0.030 in for small parts (Signicast '
    'Investment Casting Design Guide; Machine Design, "Getting the Most '
    'from Investment Casting"); 3/32 in is the common value')
#: Ön hesap kanat kalınlığı [SP-8109 eş. 22, s. 70]: t = 0,087·b2·u2·sinβ2/
#: √σ_izin (in, ft/s, psi; özgül ağırlık ~1). Boyutlu katsayı.
BLADE_LOAD_THICKNESS_COEFF_US = 0.087
#: Kanat açısı bantları [SP-125 s. 208]: beta1 8-30°, beta2 17-28°.
BLADE_ANGLE_INLET_BAND_DEG = (8.0, 30.0)
BLADE_ANGLE_EXIT_BAND_DEG = (17.0, 28.0)
#: Kanat katsayısı e_v = c_u2'/c_u2 bandı [SP-125 s. 207, eş. 6-32].
VANE_COEFFICIENT_BAND = (0.65, 0.75)
#: Uç hızı sınırları [m/s]: SP-8109 §2.3.2-2.3.3 (s. 36-38), §3.3.2.4;
#: SP-8107 §2.2.2 (s. 67). Sıra: kolaydan zora.
TIP_SPEED_LIMITS_M_S = (
    ('cast_shrouded_dense_propellant', 1000.0 * FPS),
    ('cast_shrouded_hydrogen', 1400.0 * FPS),
    ('machined_or_bonded_shrouded', 2200.0 * FPS),
    ('open_face_titanium', 2800.0 * FPS),
)
TIP_SPEED_SOURCE = (
    'NASA SP-8109 (1973) pp. 36-38 (cast shrouded: 1000 ft/s in dense '
    'propellants, 1400 ft/s in LH2; machined or diffusion-bonded shrouded: '
    '2200 ft/s) and NASA SP-8107 (1974) p. 67 (open-face forged titanium: '
    '2800 ft/s).')

# ===========================================================================
# SALYANGOZ sabitleri
# ===========================================================================
#: Dil yarıçapı çark yarıçapından %5-10 büyük [SP-125 s. 220].
VOLUTE_TONGUE_RATIO_BAND = (1.05, 1.10)
VOLUTE_TONGUE_RATIO_DEFAULT = 1.05
#: Salyangoz taban genişliği b3/b2: 2,0 (düşük Ns), 1,6-1,75 (yüksek Ns)
#: [SP-125 s. 221]. SP-125 "düşük/yüksek" için sayı VERMEZ.
VOLUTE_WIDTH_RATIO_BAND = (1.6, 2.0)
VOLUTE_WIDTH_RATIO_DEFAULT = 1.75       # SP-125 örnek 6-8
#: K_v = c3/sqrt(2gH) tipik aralığı [SP-125 eş. 6-70, s. 220].
VOLUTE_KV_BAND = (0.15, 0.55)
#: Koni difüzör tam açısı, dairesel kesit: 7-9° [SP-8109 §3.4.1.3, s. 76].
DIFFUSER_INCLUDED_ANGLE_BAND_DEG = (7.0, 9.0)
DIFFUSER_INCLUDED_ANGLE_DEFAULT_DEG = 8.0
VOLUTE_SOURCE = (
    'NASA SP-8109 (1973) Sec. 2.4.1.3.1 and 3.4.1.3.1 (constant moment of '
    'momentum gives the minimum design-point radial load; the method used '
    'on Titan and J-2S); tongue radius 5-10 % above the impeller radius '
    'and width b3 = 1.6-2.0 b2 from NASA SP-125 pp. 220-221; conical '
    'diffuser included angle 7-9 deg from SP-8109 Sec. 3.4.1.3.')

NOT_MODELLED = {
    'three_dimensional_flow': (
        'Blade-to-blade and hub-to-shroud flow, blade surface loading and '
        'secondary flow are NOT modelled; the meridional contour is a '
        'shape, not a solved stream surface.'),
    'cavitation_dynamics': (
        'Rotating cavitation, inlet backflow, POGO coupling and the '
        'thermodynamic suppression head are NOT modelled.'),
    'seals_and_axial_thrust': (
        'Wear rings, shaft seals, axial thrust balance and the balance '
        'piston are NOT sized; leakage enters only as a flow fraction.'),
    'radial_load': (
        'The volute pressure distribution and the resulting radial load '
        'are NOT computed.'),
    'interstage_passage': (
        'Crossover passages between stages are NOT sized; the volute '
        'belongs to the last stage.'),
}


# ===========================================================================
# Yardımcılar
# ===========================================================================
def _omega(shaft_speed_rpm: float) -> float:
    return shaft_speed_rpm * math.pi / 30.0


def _annulus_velocity(flow, tip, hub):
    return flow / (math.pi / 4.0 * (tip ** 2 - hub ** 2))


def _rms(tip, hub):
    return math.sqrt((tip ** 2 + hub ** 2) / 2.0)


def _deg(x):
    return math.degrees(x)


def _band_note(field, value, band, source, notes, unit=''):
    """Aralık dışı değeri SAYIYI DEĞİŞTİRMEDEN beyan eder."""
    if not (band[0] <= value <= band[1]):
        notes.append({
            'field': field, 'status': 'out_of_published_band',
            'message': (f'{field} = {value:.4g}{unit} lies outside the '
                        f'published band {band[0]:g}-{band[1]:g}{unit} '
                        f'({source}); the value is reported unchanged.')})


# ===========================================================================
# İNDÜSER — I1, I2, I3
# ===========================================================================
#: S's = C * phi^(1/2) * tau^(-3/4). Kaynak 8147 yazar [SP-8052 eş. 3]; sabit
#: burada TANIMDAN kurulur (N√Q/NPSH^0,75 ile Q = φ·u·A, NPSH = τu²/2g).
_BRUMFIELD_C_US = (60.0 / math.pi * math.sqrt(math.pi / 4.0)
                   * (2.0 * G_0 / M_PER_FT) ** 0.75
                   * math.sqrt(m3s_to_gpm(M_PER_FT ** 3)))


def corrected_suction_specific_speed_us(suction_specific_speed_us: float,
                                        hub_tip_ratio: float) -> float:
    """S's = S_s/(1-ν²)^½ — sıfır göbeğe düzeltilmiş [SP-8052 eş. 4]."""
    s = require_positive(suction_specific_speed_us,
                         'suction_specific_speed_us')
    nu = require_non_negative(hub_tip_ratio, 'hub_tip_ratio')
    if nu >= 1.0:
        raise ValueError('hub_tip_ratio must be below 1')
    return s / math.sqrt(1.0 - nu ** 2)


def brumfield_optimum_flow_coefficient(
        corrected_suction_specific_speed: float) -> Dict:
    """Brumfield optimumu: verilen S's için en büyük K ile φ_opt.

    [SP-8052 eş. 62-64]  x/(1-x)^{3/2} = (5055/S's)²,  x = 2φ²_opt,
    K_d = x/(1-x). Sol taraf x ∈ (0,1)'de tekdüze artar → ikiye bölme kesin
    yakınsar. 5055 yuvarlanmış sayısı yerine tanım sabiti kullanılır.
    """
    s = require_positive(corrected_suction_specific_speed,
                         'corrected_suction_specific_speed')
    # τ = K + (1+K)φ² optimumda 3φ²/(1-2φ²) olur; S's = C φ^½ τ^{-3/4}.
    def s_of_x(x):
        phi = math.sqrt(x / 2.0)
        tau = 1.5 * x / (1.0 - x)
        return _BRUMFIELD_C_US * math.sqrt(phi) / tau ** 0.75
    lo, hi = 1e-12, 1.0 - 1e-12         # s_of_x azalan
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if s_of_x(mid) > s:
            lo = mid
        else:
            hi = mid
    x = 0.5 * (lo + hi)
    return {'flow_coefficient': math.sqrt(x / 2.0),
            'blade_cavitation_number': x / (1.0 - x),
            'cavitation_parameter_tau': 1.5 * x / (1.0 - x)}


def npsh_critical_empirical_ratio(flow_coefficient: float) -> float:
    """NPSH_kritik/(c_m²/2g) = 0,931/φ^{4/9} [SP-8107 eş. 7-8, ilk terim]."""
    phi = require_positive(flow_coefficient, 'flow_coefficient')
    return 0.931 / phi ** (4.0 / 9.0)


def inducer_mean_tip_diameter_from_head(head_m: float,
                                        head_coefficient: float,
                                        shaft_speed_rpm: float) -> float:
    """Ortalama uç çapı baştan: u_t = √(gH/ψ) [SP-125 eş. 6-66, 6-65]."""
    h = require_positive(head_m, 'head_m')
    psi = require_positive(head_coefficient, 'head_coefficient')
    n = require_positive(shaft_speed_rpm, 'shaft_speed_rpm')
    return 2.0 * math.sqrt(G_0 * h / psi) / _omega(n)


def design_inducer(*,
                   flow_m3_s: float,
                   shaft_speed_rpm: float,
                   npsh_available_m: float,
                   hub_tip_ratio: float = INDUCER_HUB_TIP_RATIO_DEFAULT,
                   mean_tip_diameter_m: Optional[float] = None,
                   tip_taper_half_angle_deg: float = 0.0,
                   hub_taper_half_angle_deg: float = 0.0,
                   length_to_tip_diameter: Optional[float] = None,
                   blade_count: int = INDUCER_BLADE_COUNT_DEFAULT,
                   solidity: float = INDUCER_SOLIDITY_DEFAULT,
                   incidence_ratio: float = INDUCER_INCIDENCE_RATIO_DEFAULT,
                   blade_angle_inlet_tip_deg: Optional[float] = None,
                   blade_angle_exit_rms_deg: Optional[float] = None,
                   head_m: Optional[float] = None,
                   leakage_fraction: float = INDUCER_LEAKAGE_DEFAULT,
                   impeller_leakage_fraction: float =
                   IMPELLER_LEAKAGE_DEFAULT,
                   density_kg_m3: Optional[float] = None,
                   vapor_pressure_Pa: Optional[float] = None) -> Dict:
    """İndüser ön tasarımı (I1 geometri, I2 kavitasyon, I3 baş payı).

    İki kip:
      * ``mean_tip_diameter_m`` verilmezse giriş uç çapı Brumfield
        optimumundan çözülür (Q, N, NPSH belirli → kanat en yüksek K'da
        çalışır; SP-8052 §3.1.3.1 (A));
      * verilirse geometri o ortalama çaptan ve koniklik açılarından kurulur
        (SP-125 örnek 6-7 yolu); ``hub_tip_ratio`` o zaman ORTALAMA oran.

    ``head_m`` verilmezse indüser başı, çarkın indüsersiz emme kabiliyetini
    karşılayacak kadardır: H = NPSH_çark(Nss=11000) − NPSH_a
    [SP-125 eş. 6-47]; NPSH_a zaten yeterliyse 0.
    """
    q = require_positive(flow_m3_s, 'flow_m3_s')
    n = require_positive(shaft_speed_rpm, 'shaft_speed_rpm')
    npsh = require_positive(npsh_available_m, 'npsh_available_m')
    nu = require_positive(hub_tip_ratio, 'hub_tip_ratio')
    if nu >= 1.0:
        raise ValueError('hub_tip_ratio must be below 1')
    z = require_whole_number(blade_count, 'blade_count')
    if not (INDUCER_BLADE_COUNT_BAND[0] <= z <= INDUCER_BLADE_COUNT_BAND[1]):
        raise ValueError(
            f'blade_count {z} is outside {INDUCER_BLADE_COUNT_BAND} '
            '(NASA SP-8052 Sec. 3.1.14)')
    sol = require_positive(solidity, 'solidity')
    inc = require_positive(incidence_ratio, 'incidence_ratio')
    if inc >= 1.0:
        raise ValueError('incidence_ratio must be below 1')
    leak = require_non_negative(leakage_fraction, 'leakage_fraction')
    leak_imp = require_non_negative(impeller_leakage_fraction,
                                    'impeller_leakage_fraction')
    tip_taper = require_non_negative(tip_taper_half_angle_deg,
                                     'tip_taper_half_angle_deg')
    hub_taper = require_non_negative(hub_taper_half_angle_deg,
                                     'hub_taper_half_angle_deg')
    w = _omega(n)
    notes: List[Dict] = []

    # Kaçaklı debi [SP-125 eş. 6-63]: Q_ind = Q + Q_ee + Q_e/2.
    q_ind = q * (1.0 + leak + 0.5 * leak_imp)

    # --- Emme gereksinimi -------------------------------------------------
    ss = specific_speed_us(n, m3s_to_gpm(q), m_to_ft(npsh))
    if mean_tip_diameter_m is None:
        # İndüserin yuttuğu debi kaçaklı debidir; optimum onunla kurulur.
        ss_ind = specific_speed_us(n, m3s_to_gpm(q_ind), m_to_ft(npsh))
        opt = brumfield_optimum_flow_coefficient(
            corrected_suction_specific_speed_us(ss_ind, nu))
        phi_opt = opt['flow_coefficient']
        phi_des = min(max(phi_opt, 1e-9), INDUCER_PHI_BAND[1])
        if phi_des < phi_opt:
            notes.append({
                'field': 'flow_coefficient', 'status': 'clamped_to_band',
                'message': (
                    f'Brumfield optimum {phi_opt:.3f} exceeds the published '
                    f'design band maximum {INDUCER_PHI_BAND[1]:g} (NASA '
                    'SP-125 Table 6-5); the band edge is used. The suction '
                    'requirement is mild here.')})
        # φ = c_m/u, Q = c_m·π/4·D²(1-ν²)  [SP-8052 eş. 8/65, SI]
        d0t = (8.0 * q_ind / (math.pi * w * phi_des
                              * (1.0 - nu ** 2))) ** (1.0 / 3.0)
        d0h = nu * d0t
        mode = 'brumfield_optimum'
    else:
        dt_mean = require_positive(mean_tip_diameter_m,
                                   'mean_tip_diameter_m')
        if length_to_tip_diameter is None:
            raise ValueError(
                'length_to_tip_diameter is required when '
                'mean_tip_diameter_m is prescribed')
        ax = dt_mean * require_positive(length_to_tip_diameter,
                                        'length_to_tip_diameter')
        d0t = dt_mean + ax * math.tan(math.radians(tip_taper))
        d0h = nu * dt_mean - ax * math.tan(math.radians(hub_taper))
        if d0h <= 0.0:
            raise ValueError('hub taper closes the inlet hub diameter '
                             '(non-positive); reduce hub_taper_half_angle_deg')
        opt = None
        phi_opt = None
        mode = 'prescribed_mean_diameter'

    u0t = w * d0t / 2.0
    cm0 = _annulus_velocity(q_ind, d0t, d0h)
    phi = cm0 / u0t
    nu0 = d0h / d0t
    flow_angle_tip = math.atan(phi)

    # --- Uç kanat açısı: hücum/kanat oranından ya da verilen --------------
    if blade_angle_inlet_tip_deg is None:
        beta0t = flow_angle_tip / (1.0 - inc)
    else:
        beta0t = math.radians(require_positive(
            blade_angle_inlet_tip_deg, 'blade_angle_inlet_tip_deg'))
    d0 = _rms(d0t, d0h)
    # r·tan(beta) = sabit [SP-8052 §3.1.10; SP-125 eş. 6-48a]
    beta0 = math.atan(d0t / d0 * math.tan(beta0t))
    beta0h = math.atan(d0t / d0h * math.tan(beta0t))

    # --- Baş (I3) ---------------------------------------------------------
    npsh_imp = npsh_required_m(n, q, NSS_NO_INDUCER_MAX_US)
    if head_m is None:
        head = max(0.0, npsh_imp - npsh)
        head_basis = (
            'required head = impeller critical NPSH at suction specific '
            f'speed {NSS_NO_INDUCER_MAX_US:.0f} minus the available NPSH '
            '(NASA SP-125 Eq. 6-47)')
    else:
        head = require_non_negative(head_m, 'head_m')
        head_basis = 'caller supplied'

    # --- Boy: katılıktan (ya da verilen L/D) ------------------------------
    if mean_tip_diameter_m is None:
        d_mean = d0t
        pitch = math.pi * d_mean / z
        chord = sol * pitch
        ax = (chord * math.sin(beta0t) if length_to_tip_diameter is None
              else d0t * require_positive(length_to_tip_diameter,
                                          'length_to_tip_diameter'))
        d1t = d0t - 2.0 * ax * math.tan(math.radians(tip_taper))
        d1h = d0h + 2.0 * ax * math.tan(math.radians(hub_taper))
        d_mean = 0.5 * (d0t + d1t)
    else:
        d_mean = dt_mean
        d1t = d_mean - ax * math.tan(math.radians(tip_taper))
        d1h = nu * d_mean + ax * math.tan(math.radians(hub_taper))
        pitch = math.pi * d_mean / z
    if d1h >= d1t:
        raise ValueError('inducer hub and tip tapers cross at the exit')

    # --- Çıkış üçgeni -----------------------------------------------------
    cm1 = _annulus_velocity(q_ind, d1t, d1h)
    d1 = _rms(d1t, d1h)
    u1 = w * d1 / 2.0
    cu1 = G_0 * head / u1
    if cu1 >= u1:
        raise ValueError('inducer head exceeds the Euler limit at the rms '
                         'exit diameter; raise the diameter or lower head_m')
    flow_angle_exit = math.atan2(cm1, u1 - cu1)
    if blade_angle_exit_rms_deg is None:
        # Sabit hatveli kanat (düz plaka) girişteki helisle çıkar; istenen
        # baş daha büyük dönüş isterse çıkış açısı büyütülür (kamburluk).
        # Küçültülmez: hatve daralırsa kanal akışı hızlanır.
        helix = math.atan(d0t * math.tan(beta0t) / d1)
        turning = flow_angle_exit + math.radians(INDUCER_EXIT_DEVIATION_DEG)
        beta1 = max(helix, turning)
        exit_rule = ('constant_lead' if beta1 == helix
                     else 'required_turning')
    else:
        beta1 = math.radians(require_positive(
            blade_angle_exit_rms_deg, 'blade_angle_exit_rms_deg'))
        exit_rule = 'caller_supplied'
    beta1t = math.atan(d1 / d1t * math.tan(beta1))
    beta1h = math.atan(d1 / d1h * math.tan(beta1))
    if mean_tip_diameter_m is not None:
        # Kiriş eksenel boydan geri çözülür [SP-125 s. 217].
        chord = ax / math.sin(0.5 * (beta0t + beta1t))
    solidity_pub = chord / pitch

    ut_mean = w * d_mean / 2.0
    psi = G_0 * head / ut_mean ** 2
    if head <= 0.0:
        head_class = 'no_head_required'
    elif psi <= INDUCER_PSI_FLAT_PLATE_MAX:
        head_class = 'flat_plate_helix'
    elif psi <= INDUCER_PSI_LOW_HEAD_MAX:
        head_class = 'cambered_low_head'
    else:
        head_class = 'high_head_required'
        notes.append({
            'field': 'head_coefficient', 'status': 'out_of_validity',
            'message': (
                f'required inducer head coefficient {psi:.3f} exceeds the '
                f'low-head limit {INDUCER_PSI_LOW_HEAD_MAX:g} (NASA SP-8052 '
                'Sec. 2): a high-head inducer with splitter vanes is '
                'needed, which is NOT designed here.')})

    # --- I2: kavitasyon hükmü --------------------------------------------
    tau_avail = 2.0 * G_0 * npsh / u0t ** 2
    ratio_crit = npsh_critical_empirical_ratio(phi)
    npsh_crit = ratio_crit * cm0 ** 2 / (2.0 * G_0)
    tau_req = 2.0 * G_0 * npsh_crit / u0t ** 2
    # Kanat ucu kavitasyon sayısı K [SP-8052 eş. 2 tersi]
    k_blade = (tau_avail - phi ** 2) / (1.0 + phi ** 2)
    margin = npsh / npsh_crit
    status = 'adequate' if margin >= 1.0 else 'insufficient'

    _band_note('flow_coefficient', phi, INDUCER_PHI_BAND,
               'NASA SP-8107 Sec. 3.2.2.1 and SP-125 Table 6-5', notes)
    _band_note('hub_tip_ratio', nu0, INDUCER_HUB_TIP_RATIO_BAND,
               'NASA SP-8052 Sec. 3.1.2, rear drive', notes)

    impeller_inlet_p = None
    if density_kg_m3 is not None and vapor_pressure_Pa is not None:
        rho = require_positive(density_kg_m3, 'density_kg_m3')
        pv = require_non_negative(vapor_pressure_Pa, 'vapor_pressure_Pa')
        impeller_inlet_p = pv + rho * G_0 * (npsh + head)

    return {
        'sizing_mode': mode,
        'flow_m3_s': q_ind,
        'inlet': {
            'tip_diameter_m': d0t, 'hub_diameter_m': d0h,
            'rms_diameter_m': d0, 'hub_tip_ratio': nu0,
            'tip_speed_m_s': u0t, 'meridional_velocity_m_s': cm0,
            'flow_coefficient': phi,
            'flow_angle_tip_deg': _deg(flow_angle_tip),
            'blade_angle_tip_deg': _deg(beta0t),
            'blade_angle_rms_deg': _deg(beta0),
            'blade_angle_hub_deg': _deg(beta0h),
            'incidence_tip_deg': _deg(beta0t - flow_angle_tip)},
        'outlet': {
            'tip_diameter_m': d1t, 'hub_diameter_m': d1h,
            'rms_diameter_m': d1, 'peripheral_speed_rms_m_s': u1,
            'meridional_velocity_m_s': cm1,
            'tangential_velocity_m_s': cu1,
            'flow_angle_relative_deg': _deg(flow_angle_exit),
            'blade_angle_tip_deg': _deg(beta1t),
            'blade_angle_rms_deg': _deg(beta1),
            'blade_angle_hub_deg': _deg(beta1h),
            'blade_angle_rule': exit_rule},
        'mean_tip_diameter_m': d_mean,
        'axial_length_m': ax,
        'length_to_tip_diameter': ax / d_mean,
        'blade_count': z,
        'blade_pitch_tip_m': pitch,
        'blade_chord_tip_m': chord,
        'solidity_tip': solidity_pub,
        'helix_lead_m': math.pi * d0t * math.tan(beta0t),
        'head_m': head,
        'head_basis': head_basis,
        'head_coefficient': psi,
        'head_class': head_class,
        'impeller_inlet_pressure_Pa': impeller_inlet_p,
        'cavitation': {
            'suction_specific_speed_us': ss,
            'suction_specific_speed_corrected_us':
                corrected_suction_specific_speed_us(ss, nu0),
            'npsh_available_m': npsh,
            'npsh_critical_empirical_m': npsh_crit,
            'npsh_margin_ratio': margin,
            'sigma_available': tau_avail,
            'sigma_required': tau_req,
            'blade_cavitation_number': k_blade,
            'blade_cavitation_number_demonstrated':
                list(BLADE_CAVITATION_NUMBER_DEMONSTRATED),
            'brumfield_optimum_flow_coefficient': phi_opt,
            'status': status,
            '_basis': NPSH_EMPIRICAL_SOURCE},
        'validity': notes,
        '_basis': INDUCER_SOURCE,
    }


# ===========================================================================
# ÇARK — P1, P2, P3, P5
# ===========================================================================
def _fit_power_law(xs, ys):
    """ln y = ln a + b·ln x en küçük kareler; dönüş (a, b, bağıl std)."""
    lx, ly = [math.log(x) for x in xs], [math.log(y) for y in ys]
    m = len(lx)
    mx, my = sum(lx) / m, sum(ly) / m
    b = (sum((x - mx) * (y - my) for x, y in zip(lx, ly))
         / sum((x - mx) ** 2 for x in lx))
    a = math.exp(my - b * mx)
    res = [y - (math.log(a) + b * x) for x, y in zip(lx, ly)]
    return a, b, math.sqrt(sum(r * r for r in res) / (m - 2))


_NS_CAL = [specific_speed_us(n, q, h)
           for _, n, q, h, _d, _b in EXIT_WIDTH_CALIBRATION]
_WR_A, _WR_B, EXIT_WIDTH_REL_STD = _fit_power_law(
    _NS_CAL, [b / d for *_, d, b in EXIT_WIDTH_CALIBRATION])
EXIT_WIDTH_NS_RANGE_US = (min(_NS_CAL), max(_NS_CAL))
_AX_A, _AX_P, IMPELLER_AXIAL_REL_STD = _fit_power_law(
    [1.0 - e / r for _, _z, e, r in IMPELLER_AXIAL_CALIBRATION],
    [z / r for _, z, _e, r in IMPELLER_AXIAL_CALIBRATION])


def exit_width_ratio(specific_speed_stage_us: float) -> float:
    """b2/D2 — sekiz uçmuş pompaya uydurulan üs yasası."""
    ns = require_positive(specific_speed_stage_us, 'specific_speed_stage_us')
    return _WR_A * ns ** _WR_B


def shroud_axial_extent(eye_tip_radius_m: float,
                        exit_radius_m: float) -> float:
    """Örtünün eksenel boyu [m]: r2·a·(1 − r_göz/r2)^p
    (``IMPELLER_AXIAL_SOURCE``)."""
    re_ = require_positive(eye_tip_radius_m, 'eye_tip_radius_m')
    r2 = require_positive(exit_radius_m, 'exit_radius_m')
    if re_ >= r2:
        raise ValueError('eye_tip_radius_m must be below exit_radius_m')
    return r2 * _AX_A * (1.0 - re_ / r2) ** _AX_P


def blade_camber(inlet_radius_m: float, exit_radius_m: float,
                 inlet_angle_deg: float, exit_angle_deg: float,
                 points: int = 41) -> List[List[float]]:
    """Kanat kamberi [(r, θ)]: dθ/dr = 1/(r·tan β(r)), β doğrusal.

    β sabitse kesin çözüm logaritmik spiraldir: θ = ln(r/r1)/tan β.
    Aralık başına Simpson; 41 nokta × 8 alt aralık.
    """
    r1 = require_positive(inlet_radius_m, 'inlet_radius_m')
    r2 = require_positive(exit_radius_m, 'exit_radius_m')
    if r2 <= r1:
        raise ValueError('exit_radius_m must exceed inlet_radius_m')
    b1 = math.radians(require_positive(inlet_angle_deg, 'inlet_angle_deg'))
    b2 = math.radians(require_positive(exit_angle_deg, 'exit_angle_deg'))
    if not (b1 <= math.pi / 2 and b2 <= math.pi / 2):
        raise ValueError('blade angles must not exceed 90 deg')
    m = require_whole_number(points, 'points')
    if m < 3:
        raise ValueError('points must be at least 3')

    def f(r):
        beta = b1 + (b2 - b1) * (r - r1) / (r2 - r1)
        return math.cos(beta) / (r * math.sin(beta))

    sub = 8
    out = [[r1, 0.0]]
    theta = 0.0
    for i in range(1, m):
        a = r1 + (r2 - r1) * (i - 1) / (m - 1)
        b = r1 + (r2 - r1) * i / (m - 1)
        h = (b - a) / sub
        s = f(a) + f(b)
        for k in range(1, sub):
            s += (4.0 if k % 2 else 2.0) * f(a + k * h)
        theta += s * h / 3.0
        out.append([b, theta])
    return out


def _bezier2(p0, p1, p2, t):
    a, b, c = (1 - t) ** 2, 2 * t * (1 - t), t ** 2
    return [a * p0[0] + b * p1[0] + c * p2[0],
            a * p0[1] + b * p1[1] + c * p2[1]]


def meridional_profile(eye_tip_radius_m: float, eye_hub_radius_m: float,
                       exit_radius_m: float, exit_width_m: float,
                       points: int = 25,
                       shroud_axial_extent_m: Optional[float] = None
                       ) -> Dict:
    """Meridyen kontur (r, z): örtü ve göbek, ikinci derece Bezier.

    Örtünün eksenel boyu yayımlanmış çarklara uydurulan
    ``shroud_axial_extent`` bağıntısındandır (verilirse o kullanılır).
    ŞEKİL KURALI (ASSUMED): eğriler girişte eksenel, çıkışta radyaldir. Orta
    noktadaki geçit alanı eksenel boydan BAĞIMSIZDIR; akış çözümü değildir.
    """
    re_ = require_positive(eye_tip_radius_m, 'eye_tip_radius_m')
    rh = require_positive(eye_hub_radius_m, 'eye_hub_radius_m')
    r2 = require_positive(exit_radius_m, 'exit_radius_m')
    b2 = require_positive(exit_width_m, 'exit_width_m')
    if not (rh < re_ < r2):
        raise ValueError(
            'meridional radii must satisfy hub < eye tip < exit '
            f'(got {rh:.5f}, {re_:.5f}, {r2:.5f} m)')
    m = require_whole_number(points, 'points')
    zs = (shroud_axial_extent(re_, r2) if shroud_axial_extent_m is None
          else require_positive(shroud_axial_extent_m,
                                'shroud_axial_extent_m'))
    zh = zs + b2
    shroud, hub, area = [], [], []
    for i in range(m):
        t = i / (m - 1)
        s = _bezier2((re_, 0.0), (re_, zs), (r2, zs), t)
        h = _bezier2((rh, 0.0), (rh, zh), (r2, zh), t)
        shroud.append(s)
        hub.append(h)
        area.append(math.pi * (s[0] + h[0])
                    * math.hypot(s[0] - h[0], s[1] - h[1]))
    return {'shroud_rz_m': shroud, 'hub_rz_m': hub,
            'passage_area_m2': area, 'axial_extent_m': zh,
            'shroud_axial_extent_m': zs,
            '_basis': (
                IMPELLER_AXIAL_SOURCE + ' Contour shape (ASSUMED): quadratic '
                'Bezier curves, axial at the eye and radial at the exit; '
                'not a solved stream surface')}


def meridional_camber(eye_radius_m: float, exit_radius_m: float,
                      axial_extent_m: float, inlet_angle_deg: float,
                      exit_angle_deg: float,
                      leading_edge_fraction: float = IMPELLER_LE_FRACTION,
                      points: int = 41) -> Dict:
    """Ortalama akış çizgisinde kanat kamberi: dθ/dm = 1/(r·tan β(m)).

    Akış çizgisi (r_göz, 0) -> (r2, z) Bezier'idir; β, kanadın meridyen boyu
    m boyunca DOĞRUSALdır. Kanat Bezier parametresinin
    ``leading_edge_fraction`` kesrinde başlar. Sarım açısı buradan gelir:
    yalnız radyal yolu sayan ``blade_camber`` kanadın eksenel bölümünü atlar
    ve aynı sarımı uzun yolda tutturmak kanat açısını ortada şişirir.
    """
    r1 = require_positive(eye_radius_m, 'eye_radius_m')
    r2 = require_positive(exit_radius_m, 'exit_radius_m')
    if r2 <= r1:
        raise ValueError('exit_radius_m must exceed eye_radius_m')
    ze = require_positive(axial_extent_m, 'axial_extent_m')
    b1 = math.radians(require_positive(inlet_angle_deg, 'inlet_angle_deg'))
    b2 = math.radians(require_positive(exit_angle_deg, 'exit_angle_deg'))
    if not (b1 <= math.pi / 2 and b2 <= math.pi / 2):
        raise ValueError('blade angles must not exceed 90 deg')
    f0 = require_non_negative(leading_edge_fraction, 'leading_edge_fraction')
    if f0 >= 1.0:
        raise ValueError('leading_edge_fraction must be below 1')
    n = require_whole_number(points, 'points')
    if n < 3:
        raise ValueError('points must be at least 3')
    sub = 50
    N = (n - 1) * sub
    pts = [_bezier2((r1, 0.0), (r1, ze), (r2, ze), f0 + (1.0 - f0) * i / N)
           for i in range(N + 1)]
    m = [0.0]
    for (ra, za), (rb, zb) in zip(pts, pts[1:]):
        m.append(m[-1] + math.hypot(rb - ra, zb - za))
    M = m[-1]

    def f(i):
        beta = b1 + (b2 - b1) * m[i] / M
        return 1.0 / (pts[i][0] * math.tan(beta))
    th, out = 0.0, [[pts[0][0], 0.0]]
    for i in range(1, N + 1):
        th += 0.5 * (f(i) + f(i - 1)) * (m[i] - m[i - 1])
        if i % sub == 0:
            out.append([pts[i][0], th])
    return {'r_theta': out, 'wrap_rad': th, 'meridional_length_m': M,
            'z_m': [pts[i * sub][1] for i in range(n)],
            'leading_edge_radius_m': pts[0][0]}


def _blade_numbers(d1, d2, beta1, beta2):
    """Kanat sayısı: Pfleiderer (yan sütun) ve SP-125 eş. 6-44."""
    return {
        'pfleiderer': 6.5 * (d2 + d1) / (d2 - d1)
        * math.sin(0.5 * (beta1 + beta2)),
        'pfleiderer_basis': (
            'z = 6.5*(D2+D1)/(D2-D1)*sin((beta1+beta2)/2); textbook formula, '
            'primary source (Pfleiderer) not available - source not '
            'verified, reported for comparison only'),
        'sp125': _deg(beta2) / 3.0,
        'sp125_basis': 'z = beta2/3 (NASA SP-125 Eq. 6-44, p. 209)'}


def _slip_models(z, beta2, phi2, axial_ratio, diameter_ratio):
    """c_u2/c_u2∞ oranları — yalnız karşılaştırma; D2'yi DEĞİŞTİRMEZ."""
    ideal = 1.0 - phi2 / math.tan(beta2)
    sp8109 = 1.0 + ((1.37 + 0.23 * math.sin(beta2)) * (phi2 + 0.05) ** 0.6
                    / (0.5 * z * axial_ratio ** 0.6
                       * (1.0 + axial_ratio / 2.0)
                       * (1.0 - 0.12 * diameter_ratio)))
    return {
        'stodola': (ideal - math.pi * math.sin(beta2) / z) / ideal,
        'wiesner': (ideal - math.sqrt(math.sin(beta2)) / z ** 0.7) / ideal,
        'nasa_sp8109_eq17': 1.0 / sp8109,
        'sp125_vane_coefficient_band': list(VANE_COEFFICIENT_BAND),
        '_basis': (
            'ratio of actual to infinite-blade exit whirl. Stodola: the '
            'model the engine pump chain already uses. Wiesner (ASME J. '
            'Eng. Power 89, 1967): paper not available, formula quoted from '
            'textbooks - source not verified. NASA SP-8109 (1973) Eq. 17, '
            'p. 31. NASA SP-125 Eq. 6-32: 0.65-0.75. Comparison only; none '
            'of them changes the impeller diameter.')}


def design_impeller(*,
                    flow_m3_s: float,
                    stage_head_m: float,
                    shaft_speed_rpm: float,
                    impeller_diameter_m: float,
                    eye_tip_diameter_m: float,
                    eye_hub_diameter_m: float,
                    blade_exit_angle_deg: float,
                    blade_count: int,
                    hydraulic_efficiency: float,
                    inlet_tangential_velocity_m_s: float = 0.0,
                    inducer_head_m: float = 0.0,
                    vane_coefficient: Optional[float] = None,
                    exit_contraction: Optional[float] = None,
                    inlet_contraction: float = CONTRACTION_INLET_DEFAULT,
                    leakage_fraction: float = IMPELLER_LEAKAGE_DEFAULT,
                    blade_thickness_m: Optional[float] = None,
                    blade_allowable_stress_Pa: Optional[float] = None
                    ) -> Dict:
    """Santrifüj çark: b2, hız üçgenleri, kanat açıları, kontur, kamber.

    ``impeller_diameter_m`` GİRDİDİR (motor zincirinin tek D2'si); burada
    değiştirilmez. ``blade_exit_angle_deg``, ``blade_count`` ve
    ``hydraulic_efficiency`` motorun sabitleridir, varsayılanı yoktur.

    b2 yolu: ``vane_coefficient`` verilmezse yayımlanmış pompalara uydurulan
    b2/D2(Ns) bağıntısı; verilirse SP-125 eş. 6-31/6-32/6-28 zinciri
    (e_v'ye çok duyarlı — küçük fark kaybı büyütür, bu yüzden varsayılan
    değil).

    Kanat girişten çıkışa kalınlaşır (``blade_thickness_m`` verilirse tek
    kalınlık). ``blade_allowable_stress_Pa`` verilirse SP-8109 eş. 22'nin ön
    hesap kalınlığı da yayımlanır.
    """
    q = require_positive(flow_m3_s, 'flow_m3_s')
    h = require_positive(stage_head_m, 'stage_head_m')
    n = require_positive(shaft_speed_rpm, 'shaft_speed_rpm')
    d2 = require_positive(impeller_diameter_m, 'impeller_diameter_m')
    d1t = require_positive(eye_tip_diameter_m, 'eye_tip_diameter_m')
    d1h = require_positive(eye_hub_diameter_m, 'eye_hub_diameter_m')
    beta2 = math.radians(require_positive(blade_exit_angle_deg,
                                          'blade_exit_angle_deg'))
    if beta2 >= math.pi / 2:
        raise ValueError('blade_exit_angle_deg must be below 90 deg '
                         '(backswept impellers only)')
    z = require_whole_number(blade_count, 'blade_count')
    if z < 2:
        raise ValueError('blade_count must be at least 2')
    eta_h = require_positive(hydraulic_efficiency, 'hydraulic_efficiency')
    if eta_h > 1.0:
        raise ValueError('hydraulic_efficiency must not exceed 1')
    cu1 = require_non_negative(inlet_tangential_velocity_m_s,
                               'inlet_tangential_velocity_m_s')
    h_ind = require_non_negative(inducer_head_m, 'inducer_head_m')
    leak = require_non_negative(leakage_fraction, 'leakage_fraction')
    eps1 = require_positive(inlet_contraction, 'inlet_contraction')
    if not (d1h < d1t):
        raise ValueError('eye hub diameter must be below the eye tip')
    if not (d1t < d2):
        raise ValueError(
            f'eye tip diameter {d1t * 1e3:.2f} mm is not below the impeller '
            f'diameter {d2 * 1e3:.2f} mm: no radial impeller exists at this '
            'speed, flow and head (specific speed too high for a centrifugal '
            'stage). Lower the shaft speed or raise the stage head.')
    notes: List[Dict] = []
    w = _omega(n)
    u2 = w * d2 / 2.0
    q_imp = q * (1.0 + leak)
    ns = specific_speed_us(n, m3s_to_gpm(q), m_to_ft(h))

    # --- Giriş üçgeni (P1/P3) --------------------------------------------
    cm1 = _annulus_velocity(q_imp, d1t, d1h)
    d1 = _rms(d1t, d1h)

    def inlet_angle(d):
        u = w * d / 2.0
        # serbest girdap: c_u·r = sabit
        cu = cu1 * d1 / d
        return math.atan2(cm1, u - cu)

    b1_tip, b1_mean, b1_hub = (inlet_angle(d) for d in (d1t, d1, d1h))
    b1_width = q_imp / (math.pi * d1 * cm1 * eps1)

    # --- Çıkış (P2) -------------------------------------------------------
    u1 = w * d1 / 2.0
    # Çarkın vereceği kuramsal baş: (H/η_h − H_ind) [SP-125 eş. 6-31, 6-34]
    h_theory = h / eta_h - h_ind
    if h_theory <= 0.0:
        raise ValueError('inducer head exceeds the theoretical stage head')
    cu2 = (G_0 * h_theory + u1 * cu1) / u2
    if cu2 >= u2:
        raise ValueError(
            'required exit whirl exceeds the impeller tip speed: the given '
            'impeller diameter cannot develop this head')
    if vane_coefficient is None:
        b2 = d2 * exit_width_ratio(ns)
        method = 'nasa_pump_table_fit'
        if not (EXIT_WIDTH_NS_RANGE_US[0] <= ns
                <= EXIT_WIDTH_NS_RANGE_US[1]):
            notes.append({
                'field': 'exit_width', 'status': 'extrapolated',
                'message': (
                    f'stage specific speed {ns:.0f} lies outside the '
                    'calibration range '
                    f'{EXIT_WIDTH_NS_RANGE_US[0]:.0f}-'
                    f'{EXIT_WIDTH_NS_RANGE_US[1]:.0f} of the exit-width '
                    'correlation; the value is an extrapolation.')})
        cm2_net = None
    else:
        ev = require_positive(vane_coefficient, 'vane_coefficient')
        cu2_ideal = cu2 / ev
        if cu2_ideal >= u2:
            raise ValueError(
                'vane_coefficient is too low: the ideal exit whirl would '
                'exceed the tip speed')
        cm2_net = (u2 - cu2_ideal) * math.tan(beta2)
        if exit_contraction is None:
            raise ValueError('exit_contraction is required with '
                             'vane_coefficient')
        b2 = q_imp / (math.pi * d2 * cm2_net
                      * require_positive(exit_contraction,
                                         'exit_contraction'))
        method = 'sp125_vane_coefficient'

    # --- Kanat kalınlığı: girişten çıkışa doğrusal ------------------------
    t_exit_max = ((1.0 - FREE_AREA_EXIT_MIN) * math.pi * d2
                  * math.sin(beta2) / z)
    t_inlet_max = ((1.0 - FREE_AREA_INLET_MIN) * math.pi * d1
                   * math.sin(b1_mean) / z)
    if blade_thickness_m is None:
        t_exit = min(BLADE_THICKNESS_TYPICAL_M, t_exit_max)
        t_inlet = min(t_exit, t_inlet_max)
        thickness_basis = (
            'grows linearly along the meridional length: at the inlet the '
            'thickness that leaves 80 % free area, at the exit the smaller '
            'of the 0.12 in typical edge (NASA SP-125 p. 209) and the '
            'thickness that leaves 85 % free area (NASA SP-8109 Sec. '
            '3.3.1.3); not a stress result')
    else:
        t_exit = t_inlet = require_positive(blade_thickness_m,
                                            'blade_thickness_m')
        thickness_basis = 'caller supplied, constant'
        if t_inlet > min(t_exit_max, t_inlet_max):
            notes.append({
                'field': 'blade_thickness', 'status': 'blockage_exceeded',
                'message': (
                    'the supplied blade thickness leaves less free area '
                    'than NASA SP-8109 Sec. 3.3.1.3 recommends (80 % at the '
                    'inlet, 85 % at the exit).')})
    if t_inlet < BLADE_CASTABLE_MIN_M:
        notes.append({
            'field': 'blade_thickness', 'status': 'below_castable_minimum',
            'message': (
                f'the impeller blade is {t_inlet * 1e3:.2f} mm thick at the '
                f'inlet and {t_exit * 1e3:.2f} mm at the exit; the inlet is '
                f'thinner than the {BLADE_CASTABLE_MIN_M * 1e3:.2f} mm that '
                'investment casting can hold on a small part. It needs '
                'machining or additive manufacture, or fewer blades. '
                f'({BLADE_CASTABLE_SOURCE})')})
    load_t = None
    if blade_allowable_stress_Pa is not None:
        s_psi = require_positive(blade_allowable_stress_Pa,
                                 'blade_allowable_stress_Pa') / PA_PER_PSI
        load_t = (BLADE_LOAD_THICKNESS_COEFF_US * b2 * (u2 / FPS)
                  * math.sin(beta2) / math.sqrt(s_psi))
        if t_inlet < load_t:
            notes.append({
                'field': 'blade_thickness',
                'status': 'below_pressure_load_estimate',
                'message': (
                    f'NASA SP-8109 Eq. 22 asks for about {load_t * 1e3:.2f} '
                    f'mm; the blade is {t_inlet * 1e3:.2f} mm at the inlet '
                    'edge.')})
    free_inlet = 1.0 - z * t_inlet / (math.pi * d1 * math.sin(b1_mean))
    free_exit = 1.0 - z * t_exit / (math.pi * d2 * math.sin(beta2))
    eps2 = (free_exit if exit_contraction is None
            else require_positive(exit_contraction, 'exit_contraction'))
    if cm2_net is None:
        cm2_net = q_imp / (math.pi * d2 * b2 * eps2)
    phi2 = cm2_net / u2

    profile = meridional_profile(d1t / 2.0, d1h / 2.0, d2 / 2.0, b2)
    x_l = (profile['axial_extent_m'] - 0.5 * b2) / d2
    # Ortalama (rms) akış çizgisi: göbek ile örtü arasında alan ağırlıklı
    s_rms = (d1 - d1h) / (d1t - d1h)
    camber = meridional_camber(
        d1 / 2.0, d2 / 2.0,
        profile['axial_extent_m'] - s_rms * b2, _deg(b1_mean), _deg(beta2))
    x_ax = 1.0 - d1t / d2
    if not IMPELLER_AXIAL_RANGE[0] <= x_ax <= IMPELLER_AXIAL_RANGE[1]:
        notes.append({
            'field': 'axial_extent', 'status': 'extrapolated',
            'message': (
                f'1 - D_eye/D2 = {x_ax:.2f} lies outside the '
                f'{IMPELLER_AXIAL_RANGE[0]:g}-{IMPELLER_AXIAL_RANGE[1]:g} '
                'range of the impellers behind the axial length rule; the '
                'axial length is an extrapolation.')})
    slip = _slip_models(z, beta2, phi2, x_l, d1t / d2)
    slip['implied_by_required_head'] = cu2 / (
        u2 - cm2_net / math.tan(beta2))
    if slip['implied_by_required_head'] > max(slip['stodola'],
                                              slip['nasa_sp8109_eq17']):
        notes.append({
            'field': 'exit_whirl', 'status': 'not_reachable_with_blading',
            'message': (
                'the required exit whirl is '
                f"{slip['implied_by_required_head']:.2f} of the "
                'infinite-blade value, above both slip models '
                f"({slip['stodola']:.2f} Stodola, "
                f"{slip['nasa_sp8109_eq17']:.2f} NASA SP-8109 Eq. 17): this "
                'diameter needs a steeper exit angle, more blades or more '
                'tip speed to make the head.')})

    _band_note('blade_angle_inlet_mean', _deg(b1_mean),
               BLADE_ANGLE_INLET_BAND_DEG, 'NASA SP-125 p. 208', notes,
               ' deg')
    _band_note('blade_angle_exit', _deg(beta2), BLADE_ANGLE_EXIT_BAND_DEG,
               'NASA SP-125 p. 208, backward-curved blades', notes, ' deg')

    construction = None
    for name, limit in TIP_SPEED_LIMITS_M_S:
        if u2 <= limit:
            construction = name
            break
    if construction is None:
        notes.append({
            'field': 'impeller_tip_speed', 'status': 'out_of_validity',
            'message': (
                f'impeller tip speed {u2:.0f} m/s exceeds every published '
                'construction limit; add a stage or lower the head per '
                'stage. ' + TIP_SPEED_SOURCE)})

    return {
        'specific_speed_stage_us': ns,
        'impeller_flow_m3_s': q_imp,
        'eye': {'tip_diameter_m': d1t, 'hub_diameter_m': d1h,
                'rms_diameter_m': d1,
                'meridional_velocity_m_s': cm1,
                'tangential_velocity_m_s': cu1,
                'vane_inlet_width_m': b1_width,
                'diameter_ratio': d1t / d2},
        'exit': {'diameter_m': d2, 'width_m': b2,
                 'width_ratio': b2 / d2,
                 'width_band_m': [b2 / math.exp(EXIT_WIDTH_REL_STD),
                                  b2 * math.exp(EXIT_WIDTH_REL_STD)]
                 if method == 'nasa_pump_table_fit' else None,
                 'width_method': method,
                 'tip_speed_m_s': u2,
                 'meridional_velocity_m_s': cm2_net,
                 'tangential_velocity_m_s': cu2,
                 'absolute_velocity_m_s': math.hypot(cu2, cm2_net),
                 'flow_coefficient': phi2,
                 'flow_angle_absolute_deg': _deg(math.atan2(cm2_net, cu2)),
                 'flow_angle_relative_deg': _deg(
                     math.atan2(cm2_net, u2 - cu2)),
                 'contraction_factor': eps2},
        'blade': {'angle_inlet_tip_deg': _deg(b1_tip),
                  'angle_inlet_mean_deg': _deg(b1_mean),
                  'angle_inlet_hub_deg': _deg(b1_hub),
                  'angle_exit_deg': _deg(beta2),
                  'count_used': z,
                  'count_estimates': _blade_numbers(d1, d2, b1_mean, beta2),
                  # 'thickness_m' en ince yer (giriş): indüser ve denetimler
                  'thickness_m': t_inlet,
                  'thickness_inlet_m': t_inlet,
                  'thickness_exit_m': t_exit,
                  'thickness_basis': thickness_basis,
                  'thickness_castable_min_m': BLADE_CASTABLE_MIN_M,
                  'thickness_pressure_load_m': load_t,
                  'free_area_inlet': free_inlet,
                  'free_area_exit': free_exit,
                  'camber_r_theta': camber['r_theta'],
                  'camber_z_m': camber['z_m'],
                  'meridional_length_m': camber['meridional_length_m'],
                  'wrap_angle_deg': _deg(camber['wrap_rad']),
                  'wrap_basis': (
                      'integral of dm/(r*tan(beta)) along the mean '
                      'meridional streamline from the leading edge to D2, '
                      'blade angle linear in the meridional length')},
        'slip': slip,
        'meridional_profile': profile,
        'minimum_construction_class': construction,
        'construction_limits_m_s': {k: v for k, v in TIP_SPEED_LIMITS_M_S},
        'validity': notes,
        '_basis': (
            'inlet blade angle equals the relative flow angle at the eye '
            '(NASA SP-125 p. 208, Eq. 6-36); exit whirl from the Euler '
            'head (Eqs. 6-31, 6-34). '
            + (EXIT_WIDTH_SOURCE if method == 'nasa_pump_table_fit'
               else 'Exit width from NASA SP-125 Eqs. 6-28, 6-32, 6-43.')),
    }


def published_efficiency_band(specific_speed_stage_us: float,
                              relative_window: float = 0.25) -> Dict:
    """Aynı özgül devir komşuluğundaki uçmuş/geliştirme pompalarının verimi.

    Korelasyon DEĞİL, veri: SP-8109 Tablo I'de Ns'i ±%25 içinde kalan
    pompaların en düşük/ortanca/en yüksek en iyi verimi. Çevrim verimini
    değiştirmez (P4, bilgi).
    """
    ns = require_positive(specific_speed_stage_us, 'specific_speed_stage_us')
    win = require_positive(relative_window, 'relative_window')
    eta = sorted(e for s, _, e in PUBLISHED_PUMP_EFFICIENCY
                 if abs(s / ns - 1.0) <= win)
    base = {'count': len(eta), '_basis': (
        'best-efficiency-point values of the pumps in NASA SP-8109 (1973) '
        'Table I within the given window of stage specific speed; data, not '
        'a correlation')}
    if not eta:
        return dict(base, status='no_published_pump_in_window',
                    minimum=None, median=None, maximum=None)
    m = len(eta)
    med = eta[m // 2] if m % 2 else 0.5 * (eta[m // 2 - 1] + eta[m // 2])
    return dict(base, status='available', minimum=eta[0], median=med,
                maximum=eta[-1])


# ===========================================================================
# SALYANGOZ + DİFÜZÖR — V1, V2
# ===========================================================================
def design_volute(*,
                  flow_m3_s: float,
                  stage_head_m: float,
                  impeller_diameter_m: float,
                  impeller_exit_width_m: float,
                  exit_tangential_velocity_m_s: float,
                  exit_flow_angle_deg: float,
                  velocity_coefficient: Optional[float] = None,
                  tongue_count: int = 1,
                  tongue_ratio: float = VOLUTE_TONGUE_RATIO_DEFAULT,
                  width_ratio: float = VOLUTE_WIDTH_RATIO_DEFAULT,
                  sections: int = 13) -> Dict:
    """Salyangoz kesitleri (dairesel) ve boğaz alanı.

    Varsayılan yöntem sabit açısal momentum (c_u·r = c_u2·r2). Dış çemberi
    r3'e teğet, a yarıçaplı dairede ∫dA/r = 2π(r_c − √(r_c²−a²)), r_c =
    r3 + a olduğundan kesit yarıçapı kapalı formdadır:

        k(θ) = Q·(θ/2π) / (2π·c_u2·r2),   a(θ) = k + √(2·r3·k)

    ``velocity_coefficient`` (K_v) verilirse sabit hız yöntemi: c3 =
    K_v·√(2gH), A(θ) = Q·(θ/2π)/c3 [SP-125 eş. 6-69, 6-70].

    ``tongue_count`` = 2: karşılıklı iki dilli salyangoz; her dil akışın
    yarısını 180°'de toplar [SP-125 s. 221-222].
    """
    q = require_positive(flow_m3_s, 'flow_m3_s')
    h = require_positive(stage_head_m, 'stage_head_m')
    r2 = require_positive(impeller_diameter_m, 'impeller_diameter_m') / 2.0
    b2 = require_positive(impeller_exit_width_m, 'impeller_exit_width_m')
    cu2 = require_positive(exit_tangential_velocity_m_s,
                           'exit_tangential_velocity_m_s')
    alpha2 = require_positive(exit_flow_angle_deg, 'exit_flow_angle_deg')
    k_t = require_positive(tongue_ratio, 'tongue_ratio')
    if k_t <= 1.0:
        raise ValueError('tongue_ratio must exceed 1')
    wr = require_positive(width_ratio, 'width_ratio')
    tongues = require_whole_number(tongue_count, 'tongue_count')
    if tongues not in (1, 2):
        raise ValueError('tongue_count must be 1 or 2')
    m = require_whole_number(sections, 'sections')
    if m < 2:
        raise ValueError('sections must be at least 2')
    notes: List[Dict] = []
    r3 = k_t * r2
    v_ref = math.sqrt(2.0 * G_0 * h)
    sweep = 2.0 * math.pi / tongues
    use_kv = velocity_coefficient is not None
    if use_kv:
        kv = require_positive(velocity_coefficient, 'velocity_coefficient')
        c3 = kv * v_ref
        method = 'constant_mean_velocity'
    else:
        method = 'constant_moment_of_momentum'

    out = []
    for i in range(m):
        th = sweep * i / (m - 1)
        q_th = q * th / (2.0 * math.pi)
        if use_kv:
            area = q_th / c3
            a = math.sqrt(area / math.pi)
        else:
            k = q_th / (2.0 * math.pi * cu2 * r2)
            a = k + math.sqrt(2.0 * r3 * k)
            area = math.pi * a * a
        out.append({'theta_deg': _deg(th), 'section_radius_m': a,
                    'area_m2': area, 'center_radius_m': r3 + a,
                    'outer_radius_m': r3 + 2.0 * a})
    a_th = out[-1]['area_m2'] * tongues
    c3_pub = q / a_th
    kv_pub = c3_pub / v_ref
    _band_note('volute_velocity_coefficient', kv_pub, VOLUTE_KV_BAND,
               'NASA SP-125 Eq. 6-70, p. 220', notes)
    _band_note('tongue_ratio', k_t, VOLUTE_TONGUE_RATIO_BAND,
               'NASA SP-125 p. 220', notes)
    _band_note('width_ratio', wr, VOLUTE_WIDTH_RATIO_BAND,
               'NASA SP-125 p. 221', notes)
    # Daire kesit salyangoz girişinden (b3) dar kalıyorsa taban düzdür.
    return {
        'method': method,
        'tongue_count': tongues,
        'tongue_radius_m': r3,
        'tongue_angle_deg': alpha2,
        'inlet_width_m': wr * b2,
        'sections': out,
        'section_shape': 'circle',
        'throat_area_m2': a_th,
        'throat_equivalent_diameter_m': math.sqrt(4.0 * a_th / math.pi),
        'throat_velocity_m_s': c3_pub,
        'velocity_coefficient': kv_pub,
        'outer_diameter_m': 2.0 * out[-1]['outer_radius_m'],
        'validity': notes,
        '_basis': VOLUTE_SOURCE,
    }


def design_conical_diffuser(*,
                            inlet_diameter_m: float,
                            flow_m3_s: float,
                            outlet_diameter_m: Optional[float] = None,
                            length_m: Optional[float] = None,
                            included_angle_deg: float =
                            DIFFUSER_INCLUDED_ANGLE_DEFAULT_DEG) -> Dict:
    """Salyangoz çıkış konisi: çıkış çapı YA DA boy verilir."""
    d_in = require_positive(inlet_diameter_m, 'inlet_diameter_m')
    q = require_positive(flow_m3_s, 'flow_m3_s')
    ang = require_positive(included_angle_deg, 'included_angle_deg')
    if (outlet_diameter_m is None) == (length_m is None):
        raise ValueError('give exactly one of outlet_diameter_m and '
                         'length_m')
    t = math.tan(math.radians(ang) / 2.0)
    notes: List[Dict] = []
    if length_m is not None:
        ln = require_positive(length_m, 'length_m')
        d_out = d_in + 2.0 * ln * t
        status = 'sized'
    else:
        d_out = require_positive(outlet_diameter_m, 'outlet_diameter_m')
        if d_out <= d_in:
            status = 'no_diffuser_line_not_larger_than_throat'
            ln = 0.0
            notes.append({
                'field': 'outlet_diameter_m', 'status': 'not_a_diffuser',
                'message': (
                    f'discharge line {d_out * 1e3:.1f} mm is not larger '
                    f'than the volute throat {d_in * 1e3:.1f} mm: the flow '
                    'would accelerate, no diffuser is drawn. The volute '
                    'velocity head is then not recovered.')})
        else:
            status = 'sized'
            ln = (d_out - d_in) / (2.0 * t)
    _band_note('included_angle', ang, DIFFUSER_INCLUDED_ANGLE_BAND_DEG,
               'NASA SP-8109 Sec. 3.4.1.3, circular section', notes, ' deg')

    def vel(d):
        return q / (math.pi / 4.0 * d * d)
    return {'status': status, 'inlet_diameter_m': d_in,
            'outlet_diameter_m': d_out, 'length_m': ln,
            'included_angle_deg': ang, 'inlet_velocity_m_s': vel(d_in),
            'outlet_velocity_m_s': vel(d_out), 'validity': notes,
            '_basis': VOLUTE_SOURCE}


# ===========================================================================
# Pompa bütünü
# ===========================================================================
def _cavitation_agreement(sized: Dict, inducer: Dict) -> Dict:
    """İki kavitasyon hükmü: Nss bandı (size_pump) ⟷ σ(φ) (indüser)."""
    nss_ok = sized['npsh']['margin_ratio'] >= 1.0
    sig_ok = inducer['cavitation']['status'] == 'adequate'
    return {
        'suction_specific_speed_verdict': 'adequate' if nss_ok
        else 'insufficient',
        'flow_coefficient_verdict': 'adequate' if sig_ok
        else 'insufficient',
        'agree': nss_ok == sig_ok,
        '_basis': (
            'the suction-specific-speed margin of the sizing module and the '
            'phi-based critical NPSH (NASA SP-8107 p. 52) are independent; '
            'the inducer geometry is published only when both verdicts '
            'agree')}


def design_pump(sized_pump: Dict, *,
                blade_exit_angle_deg: float,
                blade_count: int,
                hydraulic_efficiency: float,
                impeller_diameter_m: Optional[float] = None,
                discharge_line_diameter_m: Optional[float] = None,
                hub_tip_ratio: float = INDUCER_HUB_TIP_RATIO_DEFAULT,
                volute_velocity_coefficient: Optional[float] = None,
                tongue_count: int = 1) -> Dict:
    """``size_pump`` çıktısından tam pompa geometrisi.

    ``impeller_diameter_m`` verilmezse ``size_pump``'ın baş katsayılı çapı
    kullanılır; motor bağlamasında Euler-Stodola çapı verilmelidir (tek D2).

    Çark gözü indüser çıkışıdır. İndüser gerekmiyorsa göz yine aynı Brumfield
    çapıyla boyutlanır (kanatlar çark gözünde, eksenel boy yok) ve bu beyan
    edilir.
    """
    if not isinstance(sized_pump, dict):
        raise ValueError('sized_pump must be the dictionary returned by '
                         'turbopump_sizing.size_pump')
    try:
        pump = sized_pump['pump']
        n = sized_pump['shaft_speed']['selected_rpm']
        npsh = sized_pump['npsh']['available_m']
        q = pump['volumetric_flow_m3_s']
        h_stage = pump['stage_head_m']
        rho = sized_pump['inputs']['density_kg_m3']
        pv = sized_pump['inputs']['vapor_pressure_Pa']
        ind_status = pump['inducer']['status']
        stages = pump['stage_count']
        d2_psi = pump['impeller_diameter_m']
    except (KeyError, TypeError) as exc:
        raise ValueError(
            f'sized_pump is missing the field {exc}; pass the unmodified '
            'result of turbopump_sizing.size_pump') from None
    d2 = d2_psi if impeller_diameter_m is None else require_positive(
        impeller_diameter_m, 'impeller_diameter_m')

    inducer = design_inducer(
        flow_m3_s=q, shaft_speed_rpm=n, npsh_available_m=npsh,
        hub_tip_ratio=hub_tip_ratio, density_kg_m3=rho,
        vapor_pressure_Pa=pv)
    agree = _cavitation_agreement(sized_pump, inducer)
    result = {
        'status': 'designed',
        'stage_count': int(stages),
        'fluid': {'density_kg_m3': rho, 'flow_m3_s': q},
        'impeller_diameter_source': (
            'head coefficient estimate of turbopump_sizing'
            if impeller_diameter_m is None else 'caller supplied'),
        'cavitation_verdicts': agree,
        'efficiency_info': published_efficiency_band(
            pump['specific_speed_per_stage_us']),
        'not_modelled': dict(NOT_MODELLED),
    }
    if not agree['agree']:
        # B1 §4.4: iki hüküm zıtsa geometri YAYIMLANMAZ.
        result.update({
            'status': 'withheld_contradictory_cavitation_verdicts',
            'inducer': None, 'impeller': None, 'volute': None,
            'diffuser': None,
            'withheld_reason': (
                'the suction-specific-speed verdict is '
                f"{agree['suction_specific_speed_verdict']} while the "
                'flow-coefficient verdict is '
                f"{agree['flow_coefficient_verdict']}; no pump geometry is "
                'published on contradictory cavitation verdicts')})
        return result

    needs_inducer = ind_status != 'not_required'
    h_ind = inducer['head_m'] if needs_inducer else 0.0
    cu1 = (inducer['outlet']['tangential_velocity_m_s']
           if needs_inducer else 0.0)
    try:
        impeller = design_impeller(
            flow_m3_s=q, stage_head_m=h_stage, shaft_speed_rpm=n,
            impeller_diameter_m=d2,
            eye_tip_diameter_m=inducer['outlet']['tip_diameter_m'],
            eye_hub_diameter_m=inducer['outlet']['hub_diameter_m'],
            blade_exit_angle_deg=blade_exit_angle_deg,
            blade_count=blade_count,
            hydraulic_efficiency=hydraulic_efficiency,
            inlet_tangential_velocity_m_s=cu1, inducer_head_m=h_ind)
    except ValueError as exc:
        result.update({
            'status': 'no_radial_impeller', 'inducer': inducer,
            'impeller': None, 'volute': None, 'diffuser': None,
            'withheld_reason': str(exc)})
        return result
    volute = design_volute(
        flow_m3_s=q, stage_head_m=h_stage, impeller_diameter_m=d2,
        impeller_exit_width_m=impeller['exit']['width_m'],
        exit_tangential_velocity_m_s=impeller['exit'][
            'tangential_velocity_m_s'],
        exit_flow_angle_deg=impeller['exit']['flow_angle_absolute_deg'],
        velocity_coefficient=volute_velocity_coefficient,
        tongue_count=tongue_count)
    if discharge_line_diameter_m is None:
        diffuser = {'status': 'not_sized',
                    'reason': 'no discharge line diameter was supplied'}
    else:
        diffuser = design_conical_diffuser(
            inlet_diameter_m=volute['throat_equivalent_diameter_m'],
            outlet_diameter_m=discharge_line_diameter_m, flow_m3_s=q)
    result.update({
        'inducer': (inducer if needs_inducer else None),
        'inducer_note': (None if needs_inducer else (
            'no inducer is required by the suction specific speed; the '
            'impeller eye uses the same optimum inlet diameter')),
        'impeller': impeller, 'volute': volute, 'diffuser': diffuser})
    return result


def size_boosted_pump(*, enabled: bool = False,
                      boost_pressure_ratio: Optional[float] = None,
                      **pump_inputs) -> Dict:
    """Boost (düşük basınç) pompası seçeneği — B1 §1.6; varsayılan KAPALI.

    Kapalıyken ``main`` alanı ``size_pump(**pump_inputs)`` ile BİT-AYNIDIR.
    Açıkken boost pompası tank NPSH'inde basıncı ``boost_pressure_ratio``
    katına çıkarır; ana pompa girişi o basınçtan, kalan başla yeniden
    boyutlanır. Mimari: NASA SP-8107 §2.1.1.2 ve SP-8109 §3.2.1.2 ("giriş
    basıncı yetmiyorsa düşük devirli besleme pompası kullan").
    """
    if not isinstance(enabled, bool):
        raise ValueError('enabled must be a boolean')
    if not enabled:
        if boost_pressure_ratio is not None:
            raise ValueError('boost_pressure_ratio was given while the '
                             'boost pump is disabled')
        return {'boost_enabled': False, 'boost': None,
                'main': size_pump(**pump_inputs)}
    if boost_pressure_ratio is None:
        raise ValueError('boost_pressure_ratio is required when the boost '
                         'pump is enabled')
    pr = require_positive(boost_pressure_ratio, 'boost_pressure_ratio')
    if pr <= 1.0:
        raise ValueError('boost_pressure_ratio must exceed 1')
    if 'shaft_speed_rpm' in pump_inputs:
        raise ValueError('shaft_speed_rpm cannot be shared by the boost and '
                         'the main pump; omit it so both are suction sized')
    p_in = (require_positive(pump_inputs.get('tank_pressure_Pa'),
                             'tank_pressure_Pa')
            - require_non_negative(
                pump_inputs.get('line_pressure_drop_Pa', 0.0),
                'line_pressure_drop_Pa'))
    dp_total = require_positive(pump_inputs.get('pressure_rise_Pa'),
                                'pressure_rise_Pa')
    dp_boost = p_in * (pr - 1.0)
    if dp_boost >= dp_total:
        raise ValueError('the boost pump alone would exceed the required '
                         'pressure rise; lower boost_pressure_ratio')
    boost = size_pump(**dict(pump_inputs, pressure_rise_Pa=dp_boost))
    main = size_pump(**dict(pump_inputs,
                            pressure_rise_Pa=dp_total - dp_boost,
                            tank_pressure_Pa=p_in + dp_boost,
                            line_pressure_drop_Pa=0.0))
    return {
        'boost_enabled': True, 'boost_pressure_ratio': pr,
        'boost': boost, 'main': main,
        '_basis': (
            'low-speed boost pump at tank NPSH, main pump sized from the '
            'boost discharge pressure (architecture: NASA SP-8107 (1974) '
            'Sec. 2.1.1.2; NASA SP-8109 (1973) Sec. 3.2.1.2). Interconnecting '
            'duct loss is NOT included; the boost drive is NOT sized.')}
