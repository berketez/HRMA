import numpy as np
# ÖH D26 / OH-D25-14: ``np.trapz`` NumPy 2.0'da ad alanından
# KALDIRILDI (np.trapezoid); ad TEK YERDE çözülür.
from hrma.utils.numeric_compat import trapezoid as _trapezoid
from typing import Dict
from scipy.optimize import fminbound, minimize_scalar, brentq
from hrma.engines.combustion_analysis import (
    CombustionAnalyzer, OPERATING_POINT_DESIGN)
from hrma.engines.nozzle_design import (
    NozzleDesigner, sample_nozzle_inner_contour,
    NOZZLE_FRICTION_EFFICIENCY_DEFAULT)
from hrma.analysis.heat_transfer_analysis import HeatTransferAnalyzer
# ÖH D17 / P15B2-08: hibrit yakıt yoğunlukları TEK KAYNAK.
from hrma.data.propellant_database import (
    HYBRID_FUEL_DENSITY_KG_M3 as _FUEL_RHO)
from hrma.analysis.structural_analysis import StructuralAnalyzer
from hrma.analysis.regression_analysis import (
    RegressionAnalyzer, fuel_mass_flow_kg_s,
    grain_length_for_fuel_mass_flow_m)
# Yayımlanan eğrilerin tepeyi koruyan seyreltmesi — katı ile AYNI algoritma,
# TEK tanım noktası (bkz. hrma/analysis/curve_sampling.py: ölçülen kusur
# port 5 mm + t_b 50 s -> 17 317 nokta / 1,29 MB idi).
from hrma.analysis.curve_sampling import (
    decimate_curve_indices as _ortak_seyreltme_indeksleri,
    sampling_block as _ornekleme_blogu,
)
from hrma.analysis.uncertainty import DEFAULT_UQ_MODELS
from hrma.data.external_data_fetcher import data_fetcher
from hrma.data.propellant_database import (
    HYBRID_REGRESSION_COEFFICIENTS,
    # ÖH D33-3 / OH-D33-46: G_ox-fit katsayının G_total kapanışı altında
    # getirdiği sistematik yükseltme bandı. Sayı orada YAŞAR, buraya
    # kopyalanmaz (CLAUDE.md kural 11).
    HYBRID_GOX_FIT_UNDER_GTOTAL_LIFT_PCT,
    # ÖH D31 / OH-D21-04: ödünç alınmış (a, n) çiftini ADIYLA bildirmek için
    # künye tablosu TEK KAYNAKTAN okunur; buraya kopyalanmaz.
    ABS_RETIRED_REGRESSION_PAIR,
    HTPB_N2O_SECOND_PUBLISHED_FIT,
    HTPB_RETIRED_REGRESSION_PAIR,
    HYBRID_REGRESSION_SOURCES,
    htpb_oxygen_fit_spread_pct,
    hybrid_regression_pair,
    N2O_LIQUID_DENSITY_SAT_25C,
)
from hrma.constants import (G_0, LAMBDA_BELL, LAMBDA_PARABOLIC,
                            LAMBDA_CONICAL_15DEG, C_STAR_PLAUSIBLE_BAND_MPS,
                            C_STAR_BAND_DEFAULT_MPS, R_UNIVERSAL, PA_PER_BAR,
                            AMBIENT_TEMPERATURE_BAND_K, BAR_PER_PA,
                            P_SEA_LEVEL_PA)
# Ayrılma eşiği TEK tanım noktasından gelir (magic-number yasağı): aynı 0,40
# hrma/flow/separation.py ve engines/nozzle_design.py içinde de bu addan
# türetilir. Buraya sayı KOPYALANMAZ.
from hrma.flow.separation import SUMMERFIELD_FACTOR_DEFAULT
# Kullanıcı Cd bandı TEK tanım noktasından (bkz. USER_CD_RANGE künyesi):
# hibrit ve sıvı motor kullanıcıya farklı kapı açamaz. Sayı KOPYALANMAZ.
from hrma.engines.injector_design import USER_CD_RANGE
# ÖH D26 / P14M2-05(+b): enjektör ΔP/Pc TASARIM oranı TEK tanım noktasından
# gelir (hrma/analysis/acoustic_modes.CHUG_DP_RATIO_RECOMMENDED). Buraya sayı
# KOPYALANMAZ — kopya, eşik değiştiğinde kullanıcıya ESKİ sayıyla boyutlanmış
# bir enjektör vermeye devam ederdi. ÖLÇÜLDÜ (once.json/P14M2-05): eşik
# koşum sırasında 0,40'a da 0,02'ye de çekildiğinde ΔP 4,0 barda (0,2·Pc)
# çakılı kaldı; türetme İKİ YÖNDE de yoktu.
from hrma.analysis.acoustic_modes import CHUG_DP_RATIO_RECOMMENDED
from hrma.utils import input_guard
import warnings

#: ÖH D21 / P15B1-04 — manşet Isp'sinin künyesi (kullanıcıya dönük: İngilizce).
_ISP_HEADLINE_BASIS = (
    'DELIVERED specific impulse at the design point, sea level: '
    'Isp = CF * c_star / g0 with the headline thrust coefficient, which '
    'carries the divergence efficiency of THIS contour and the same loss set '
    'the nozzle panel applies (friction x two-phase x kinetic). This is the '
    'number the screen, the report and the AI export all show. The other Isp '
    'leaves of this response are DIFFERENT QUANTITIES, not competing answers '
    'to one question: nozzle_design.performance.kinetic.isp_shifting_s / '
    'isp_frozen_s / isp_predicted_s are the ideal shifting and frozen '
    'expansion limits and the kinetic blend between them; '
    'combustion_analysis.performance.isp is the ideal equilibrium value of '
    'the combustion solver; nozzle_design.performance.specific_impulse is '
    'the nozzle module\'s own coefficient times its OWN single-gamma '
    'characteristic velocity, so it differs from this field by the c_star '
    'definition (measured 1.00075x on the default hybrid run) and, away from '
    'adapted expansion, by where the divergence factor multiplies the '
    'pressure-thrust term - both gaps are quantified in '
    'thrust_coefficient_cross_check.')

# --- Kamara boyu bölümlendirme katsayıları (v2.5.2 L* modeli) ---
# Ön-yanma odası boyu = PRE_CHAMBER_D_FACTOR · D_kamara (sabit oran).
# Art-yanma odası boyu L* hacminden çözülür; aşağıdaki oranlarla
# kelepçelenir (çok kısa = yanma tamamlanmaz, çok uzun = ölü ağırlık).
# Kaynak: Sutton & Biblarz 9. baskı Böl. 8/16; Chiaverini & Kuo (2007).
# Yanma integrasyonu adım sayısı ÜST SINIRI (2026-07-23 kararlılık denetimi).
# Adım sayısı t_b ve port çapından türetiliyor ve tavansızdı: uç girdilerde
# (burn_time=1e12 -> 5.6 trilyon adım) süreç fiilen kilitleniyor, dakikalarca
# dönüp megabaytlarca uyarı günlüğü üretiyordu. Geçerli tasarım aralığının en
# kötü hâli ~17 000 adımdır; bu tavan onun on katından fazla olduğu için
# meşru hesapların çözünürlüğünü ETKİLEMEZ, yalnız kilitlenmeyi keser.
MAX_BURN_INTEGRATION_STEPS = 200_000

# Kullanıcının gönderdiği regresyon katsayısının "aslında katalog değeri"
# sayılacağı bağıl tolerans. Arayüz alanı katalog değeriyle ÖN-DOLDURULUYOR
# ve bir tur sonra ekranda 3.680e-05 gibi yuvarlanmış hâlde gösteriliyor
# (advanced.html:3062); kullanıcı hiçbir şey yapmadan bu yuvarlanmış değer
# geri gönderilebiliyor. %1 bandında katsayı fiilen yerleşik katsayıdır, bu
# yüzden yerleşik katsayının ölçülen sapma uyarısı bu bantta da geçerlidir.
REGRESSION_COEFF_CATALOG_MATCH_RTOL = 0.01

PRE_CHAMBER_D_FACTOR = 0.5
POST_CHAMBER_D_FACTOR_MIN = 0.3
POST_CHAMBER_D_FACTOR_MAX = 3.0

# --- Grain/kamara narinlik (L/D) uyarı eşiği (v2.6.27, yol haritası A10) ---
# ÖLÇÜLDÜ (bu depo, 2026-08-03): varsayılan girdiler (1000 N, 10 s, O/F 2,5,
# Pc 20 bar, tek port, G_ox = 350 kg/m²·s) grain L/D = 18,9 ve kamara
# L/D = 19,7 üretiyor — 80 mm çapında 1,58 m'lik bir boru — ve HİÇBİR uyarı
# çıkmıyordu. Düşük O/F'de daha da kötü: O/F = 2,0'de L/D = 26,3 ölçüldü.
# Tek-port hibrit pratiğinde bu narinlikte grain'ler çok-porta geçirilir
# (Sutton & Biblarz 9. baskı Böl. 16 — çok portlu grain gerekçesi;
# Chiaverini & Kuo 2007 — hacimsel verim/port yerleşimi). Eşik bir mühendislik
# pratiği bandıdır, tek bir yayımlanmış sabit değildir; TEK yerde tanımlanır
# ve uyarı parametresi olarak aynen yayımlanır (kopya eşik yasak). Aynı koşuda
# port_count = 4 seçilince L/D 8,6'ya düşüyor — öneri metninin dayanağı budur.
# v3.0.1 kulvar P — ÖLÇÜM YENİLENDİ: yukarıdaki sayılar kaynaksız
# 1,5·√N·D_son kuralının şişirdiği kamara çapıyla ölçülmüştü. Grain dış
# çapı artık yanma sonu port zarfıdır (bkz. GRAIN_RESIDUAL_WEB_DEFAULT_MM);
# grain boyu DEĞİŞMEDİ (1,53 m), çap 80,6 -> 53,8 mm indi, yani narinlik
# eskiden GİZLENİYORDU. Aynı görev (kamara L/D): N = 1 -> 29,3; N = 4 ->
# 10,5; N = 5 -> 9,2; N = 6 -> 8,1. Öneri metni ("port sayısını artırın")
# aynen geçerli; eşik değişmedi.
GRAIN_LD_WARN_THRESHOLD = 10.0

# Port oksitleyici kütle akısının FLOODING eşiği [kg/m²·s] (D15/P1B1-06).
# Bu sayı iki ayrı yerde ÇIPLAK LİTERAL olarak yazılıydı (kurucudaki
# ``initial_gox`` denetimi ve ``_design_fuel_grain`` içindeki başlangıç akısı
# denetimi); ikisi de aynı fiziği söylüyor, ikisi de ayrı ayrı değişebiliyordu.
# Tek kaynak buraya alındı ve hüküm defterinde (``design_gate_checks``) sayı
# olarak yayımlanır.
#
# KÜNYE VE GEREKÇE (KU-K4, 6 Eki 2026; 600 DEĞİŞMEDİ): eski yorum "Sutton &
# Biblarz 9. baskı Böl. 16 — flooding ~600-700 kg/m²·s'te başlar" diyordu.
# Sutton 9 s. 600-601 (Şekil 16-6) flooding sınırını yalnız NİTEL anlatır,
# SAYI VERMEZ (metin araması); aynı sayfadaki tek akı sayısı oksijenli
# hibritin TİPİK çalışma akısıdır (0,3-0,67 lbm/(s·in²) ≈ 211-471 kg/m²·s),
# sınır değil. 600 için KAYNAKLI bir eşik YOKTUR: literatürde 500-700
# kg/m²·s "pratik tasarım tavanı" olarak anılır (Fraters & Cervone, J.
# Propul. Power 32 (2016) 958-966, doi 10.2514/1.B35485, giriş bölümü;
# yazarlar bu değerlerin çoğunun türetimini ikna edici bulmaz). 600 o
# pratiğin içinde seçilmiş bir ERKEN UYARI eşiğidir. "Üstünde alev söner"
# gerekçesi de deneyle çelişir: aynı çalışma N₂O-PMMA'da 1370 kg/m²·s'e
# kadar sönme (blow-off) BULMADI; gözlenen etki yanma kararsızlığı ve c*
# veriminin düşmesidir. Yani bu eşik bir flooding/sönme sınırı DEĞİL,
# kararsızlık/verim kaybı riski için pratik tavandır. (Kullanıcıya giden
# 'basis' dizgeleri bu kulvarın satır bölgesi dışında — devir listesinde.)
OX_FLUX_FLOODING_WARN_KG_M2S = 600.0

# --- ÖH D17 / B1-11 (Fable-D15 ŞARTI) · ODA BASINCI YER TUTUCUSU [bar] -----
# Bu sayı bir TASARIM DEĞERİ DEĞİLDİR: ``chamber_pressure`` hiç verilmediğinde
# hesabın yürüyebilmesi için konan yer tutucudur ve kullanıldığı her koşuda
# ``_defaults_used`` / ``defaults_applied`` künyesiyle BEYAN EDİLİR (ÖK-19).
#
# ÖLÇÜLDÜ (a1/once.json, ``B1_11``): aynı yer tutucu ÇIPLAK LİTERAL olarak
# 10 ayrı yerde yazılıydı — motorda 2 (kurucu imzası + kapı yedeği), uç
# katmanında 8. Sayı hiçbir yerden okunmuyordu; her site kendi 20,0'ını
# taşıyordu ve birini değiştiren diğerlerini sessizce ayırıyordu.
# TEK KAYNAK BURASIDIR; ``hrma/app.py::_CALCULATE_PC_DEFAULT_BAR`` bunu
# içe aktarır.
#
# SAYI DEĞİŞTİRİLMEDİ — bu kalem bir TEKİLLEŞTİRMEDİR, fizik değişikliği
# değil. Değeri ileride değiştirmek isteyen tek satırı değiştirir; motor,
# uç ve künye üçü birden aynı sayıyı söyler.
CHAMBER_PRESSURE_PLACEHOLDER_BAR = 20.0

#: V307/TEK-TANIM kalem 6 (ana model kararı b): tasarım ortam basıncı
#: istekte yoksa ISA deniz seviyesi (US Standard Atmosphere 1976) —
#: sayı ``hrma.constants.P_SEA_LEVEL_PA``'dan, burada yalnız bar'a
#: çevrilir. /calculate, Optimumu Bul, belirsizlik, kurucu (ORTAM-TEK),
#: /api/quick-geometry, /api/transient-analysis okur (eski kaynaksız 1,0).
HYBRID_DEFAULT_AMBIENT_BAR = P_SEA_LEVEL_PA * BAR_PER_PA


def bind_design_row_isp_to_headline(rows, pressure_key, pressure_to_pa,
                                    isp_key, design_ambient_pa, headline_isp):
    """Tasarım ortamının irtifa satırı Isp'si = BAŞLIK Isp'si (tek hesap).

    V307/ORTAM-TEK kalem 4. İrtifa tabloları (``altitude_performance``,
    ``thrust_altitude_analysis``) ve İrtifa Profili satır Isp'sini
    F(h)/(ṁ·g0) ile (Sutton & Biblarz 9. bs. Denk. 2-5), başlık Isp'yi
    C_F·c*/g0 ile kurar (Denk. 3-32). Tasarım ortamının satırında
    F(h) = F_tasarım (p_a = p_tasarım), yani iki sayı AYNI büyüklüktür ve
    yalnız işlem sırası yüzünden son basamakta ayrışıyordu (ölçüldü, ISA
    tasarımı: başlık 195.47482623442536 ⟷ 0 m satırı ...534;
    docs/scofield/raw/OH/V307/ortam-tek/olcum/k4_once.json). O satırın
    Isp'si başlığın kendisi yazılır. Satır seçimi tablonun kendi tasarım
    satırı ölçütüyle aynıdır (|p_a − p_tas| ≤ 1e-12·max(p_tas, 1) Pa);
    sayısız (ayrılmış) satıra dokunulmaz. Dönüş: bağlanan satırların listesi.
    """
    p_tas = float(design_ambient_pa)
    bagli = []
    for satir in rows or []:
        if headline_isp is None or not isinstance(satir, dict) or satir.get(isp_key) is None:
            continue
        p_a = float(satir[pressure_key]) * pressure_to_pa
        if abs(p_a - p_tas) <= 1e-12 * max(p_tas, 1.0):
            satir[isp_key] = float(headline_isp)
            bagli.append(satir)
    return bagli

#: V307/HİBRİT-ORTAM — ``design_ambient`` bloğunun dayanağı (kullanıcıya
#: dönük, İngilizce). Sıvının ``DESIGN_AMBIENT_BASIS`` metninin hibrit
#: karşılığıdır; ölçüt ve sabit aynı tek tanımdan (Summerfield k).
HYBRID_DESIGN_AMBIENT_BASIS = (
    'The thrust you enter is the motor thrust at the design ambient '
    'pressure p_a (atmospheric_pressure, bar; the hybrid page fills it from '
    'the altitude field with the ISA / US Standard Atmosphere 1976 pressure, '
    'or takes the measured site pressure you type). The thrust coefficient, '
    'the specific impulse, the propellant flow and the throat are solved at '
    'that ambient. The flow separation check (Summerfield criterion, P_e < '
    f'{SUMMERFIELD_FACTOR_DEFAULT:g} x p_a; Summerfield, Foster & Swan, Jet '
    'Propulsion 24(9), 1954) is applied at the design ambient and, '
    'separately, at sea level (design_ambient.sea_level).')
#: Deniz seviyesi durumunun (yer testi bilgisi) dayanağı.
HYBRID_DESIGN_AMBIENT_SEA_LEVEL_BASIS = (
    'sea-level state of THIS nozzle (same expansion ratio, same chamber '
    'pressure, same propellant flow) at 1.01325 bar: the exit pressure is '
    'the exit pressure of the nozzle at its design point (independent of '
    'ambient), the flow is attached when P_e >= '
    f'{SUMMERFIELD_FACTOR_DEFAULT:g} x 1.01325 bar (Summerfield criterion on '
    'the one-dimensional exit pressure, the same test as the design point), '
    'and thrust / Isp come from the 0 m row of the altitude performance '
    'table (same-nozzle identity F(0) = F_design + (p_design - p_sl)*A_e, '
    'Sutton & Biblarz 9th ed., Eq. 2-14 / 3-29). They are published only '
    'for attached flow. When the design ambient is sea level the sea-level '
    'state is the design point itself.')

# c* (yanma) veriminin fiziksel bandı (D15/P1B1-06). Eşik çifti kurucudaki
# denetimde çıplak literal olarak duruyordu; hüküm defteri aynı sayıyı
# yayımladığı için TEK kaynağa alındı. Ölçülen hibrit c* verimi tipik olarak
# 0,90-0,97'dir (Chiaverini & Kuo 2007, Böl. 1 ve 10; Sutton & Biblarz 9.
# baskı Eş. 3-31); bant, ölçüm saçılımı ve düşük verimli deneysel motorlar
# için genişletilmiş savunulabilir aralıktır.
ETA_C_STAR_PHYSICAL_BAND = (0.5, 1.05)

# ---------------------------------------------------------------------------
# V301/H-PANEL (NK-15 / NK-20) — c* (yanma) veriminin KAYNAKLI varsayılanı
# ---------------------------------------------------------------------------
# ÖLÇÜLDÜ (taban 52165c557, örnek 3 kN N2O/HTPB): hibrit formunda c* verimi
# girdisi YOKTU; /calculate η = 1,00 (kuramsal denge c*) ile boyutlandırıyor,
# aynı uygulamanın belirsizlik modeli ise η_c* dağılımının ortalamasını 0,93
# alıyordu — manşet c* 1596,6 m/s / Isp 235,9 s, belirsizlik bandının
# (P5-P95) ÜSTÜNDE kalıyordu. Sıvı %97, katı %95 verimle hesaplıyor.
#
# Varsayılan, ürünün KENDİ doğrulama veritabanındaki ÖLÇÜLMÜŞ hibrit c*
# verimlerinden gelir (yeni bir sayı uydurulmadı; kayıtlar
# hrma/data/validation_records/hybrid/, her biri kaynak tablosuyla):
#   * Heydari & Ghadiri Massoom, Int. J. Aerospace Eng. 2017, Art. 3174140
#     (doi 10.1155/2017/3174140), Tablo 2 ve 4-6: sıvı N2O/HTPB, 10 ateşleme,
#     η_c* 0,77-0,99;
#   * Scaramuzzino, Carmicino ve ark., 5. EUCASS 2013, Ek Tablo A1/A2 (s. 15):
#     gaz N2O / saf HTPB, 16 ateşleme, η_c* 0,79-0,99.
# 26 ölçümün ORTANCASI 0,89 (aralık 0,77-0,99). Bekçi
# (tests/test_v301_hibrit_panel.py) sayının kayıtlardan yeniden
# hesaplandığında aynı çıktığını sınar; kayıt eklenirse kırmızıya döner.
# V306/HİBRİT-MODEL (M-HIBRIT-25): eski "başka çiftte ideal c* (1,00)"
# kolu KALDIRILDI — LOX/HTPB ve oksijen/parafin çiftleri kendi ölçülmüş
# kayıtlarından, ölçümü olmayan çiftler BEYANLI genel varsayılandan
# (``HYBRID_ETA_C_STAR_GENERAL``) alır; kaynaksız bir "tipik" verim yine
# uygulanmaz.
HYBRID_ETA_C_STAR_MEASURED = {
    ('n2o', 'htpb'): {
        'eta_c_star': 0.89,
        'statistic': 'median',
        'n_tests': 26,
        'measured_band': (0.77, 0.99),
        # V301/PANEL (C-6): aynı 26 kaydın ÖRNEK standart sapması (n − 1),
        # 4 basamağa yuvarlanmış (0,057389…). Belirsizlik analizi kaynaklı
        # varsayılanda η_c* dağılımını bu σ ve ``measured_band`` kesmesiyle
        # kurar; eski σ 0,03 gözlenen saçılımın yarısıydı. Bekçi sayıyı
        # kayıtlardan yeniden hesaplar (test_v301_panel_eta_bandi.py).
        'sample_stdev': 0.0574,
        # V306/HİBRİT-MODEL (M-HIBRIT-25, 4 Kas): aynı geçerli kayıtların
        # aritmetik ortalaması, 4 basamak — yanıtta ortancanın YANINDA
        # yayımlanır (varsayılan ortancadır). Bekçi yeniden hesaplar.
        'mean': 0.8885,
        'record_prefixes': ('hyb-heydari2017-htpb-n2o-',
                            'hyb-carmicino2013-htpb-n2ogas-'),
        'sources': (
            'Heydari & Ghadiri Massoom, Int. J. Aerospace Eng. 2017, '
            'Art. 3174140 (doi:10.1155/2017/3174140), Tables 2 and 4-6: '
            '10 liquid-N2O/HTPB firings, eta_c* 0.77-0.99',
            'Scaramuzzino, Carmicino et al., 5th EUCASS 2013, Appendix '
            'Tables A1/A2 (p. 15): 16 gaseous-N2O / pure-HTPB firings, '
            'eta_c* 0.79-0.99'),
    },
    # V306/HİBRİT-MODEL (M-HIBRIT-25, 3 Kas): kural BÜTÜN çiftlerde aynı —
    # çiftin doğrulama kayıtlarındaki ÖLÇÜLMÜŞ η_c*'ların ortancası.
    # ÖLÇÜLDÜ (docs/scofield/raw/OH/V306/hibrit-model/olcum/hibrit_once.json):
    # LOX/HTPB ve parafin çiftlerinde η = 1,00 (ideal) uygulanıyordu; aynı
    # depoda o çiftlerin ölçülmüş verimleri vardı (HPDP 0,787-0,976, Sims
    # 1,00; Karabeyoğlu/Battista parafin-GOX 0,77-0,94). Oksijenin iki fazı
    # (GOX/LOX) N2O/HTPB'deki sıvı/gaz birleşimiyle AYNI kuralla tek çifttir
    # (oksitleyici kimyası aynı; faz beyanda yazılır). Seçim kuralı N2O/HTPB
    # ile aynı: önekteki ve ölçülmüş c* verimi taşıyan her kayıt (yüzde
    # alanı ``c_star_efficiency_percent`` ise /100). Bekçi sayıları
    # kayıtlardan yeniden hesaplar (tests/test_v306_hibrit_model.py).
    # 4 Kas — ÖLÇÜM PENCERESİ KURALI (``HYBRID_ETA_C_STAR_WINDOW_DECISIONS``)
    # uygulandıktan sonraki GEÇERLİ kayıtlar: HPDP M1T1 ve M2T2 dışlandı
    # (kararlı pencere belirlenemedi). Eski (pencere kuralı yok): 0,935,
    # n 5, aralık 0,787-1,00, σ 0,0893.
    ('lox', 'htpb'): {
        'eta_c_star': 0.976,
        'statistic': 'median',
        'n_tests': 3,
        'measured_band': (0.849, 1.0),
        'sample_stdev': 0.0811,
        'mean': 0.9417,
        'record_prefixes': ('hyb-hpdp2003-htpb-lox-',
                            'hyb-sims1998-htpb-lox-'),
        'sources': (
            'Story, Zoladz, Arves et al., Hybrid Propulsion Demonstration '
            'Program 250K Hybrid Motor, AIAA 2003-5198 (NTRS 20030068416), '
            'Table 2: 4 LOX/HTPB firings, c* efficiency 78.7-97.6 %',
            'Sims & Coleman, Results of a 24-inch Hybrid Motor Performance '
            'Uncertainty Analysis, AIAA-98-4021 (NTRS 19980236002): 1 '
            'LOX/HTPB firing, c* efficiency 100.0 %'),
    },
    # 4 Kas — pencere kuralından sonra: Karabeyoğlu 4L-06, 4L-07, 4L-11 ve
    # ST dışlandı; 4F-1A/4F-4/4F-5 (lüle erozyonu, kaynak Ek Denk. A7 ORTALAMA
    # lüle alanıyla düzeltir) ve 4L-12 (tutarsızlık yalnız başlangıç port
    # çapında, c* hesabına girmez) GİRER. Eski: 0,85, n 26, σ 0,0486.
    ('lox', 'paraffin'): {
        'eta_c_star': 0.85,
        'statistic': 'median',
        'n_tests': 22,
        'measured_band': (0.77, 0.94),
        'sample_stdev': 0.0465,
        'mean': 0.8527,
        'record_prefixes': ('hyb-karabeyoglu2003-paraffin-gox-',
                            'hyb-battista2019-paraffin-gox-'),
        'oxidizer_phase_pooled': (
            'gaseous-oxygen firings: same oxidizer chemistry as LOX, phases '
            'pooled by the same rule as the N2O/HTPB record (liquid and '
            'gaseous N2O firings in one median)'),
        'sources': (
            'Karabeyoglu, Zilliac, Castellucci et al., Scale-up Tests of '
            'High Regression Rate Liquefying Hybrid Rocket Fuels, AIAA '
            '2003-1162: 21 valid paraffin/GOX firings, eta_c* 0.77-0.91',
            'Battista, Cardillo, Fragiacomo et al., Design and Testing of a '
            'Paraffin-Based 1000 N HRE Breadboard, Aerospace 6(8):89, 2019: '
            '1 paraffin/GOX firing with a measured eta_c* (0.94)'),
    },
}

#: V306/HİBRİT-MODEL (M-HIBRIT-25) — ÖLÇÜLMÜŞ verimi olmayan çiftlerin
#: BEYANLI GENEL varsayılanı: HRMA doğrulama veritabanındaki BÜTÜN hibrit
#: ateşlemelerinin (her çift, her faz) ölçülmüş c* verimlerinin ortancası.
#: İdeal c* (η = 1) artık yalnız kullanıcı açıkça 100 girerse uygulanır.
#: Bekçi sayıyı kayıtlardan yeniden hesaplar; kayıt eklenirse kırmızıya
#: döner.
#: 4 Kas — pencere kuralı bütün çiftlerde aynı uygulandıktan sonra 60
#: geçerli kayıt (6 dışlandı). Eski: 0,87, n 66, σ 0,0588.
HYBRID_ETA_C_STAR_GENERAL = {
    'eta_c_star': 0.88,
    'statistic': 'median',
    'n_tests': 60,
    'measured_band': (0.77, 1.0),
    'sample_stdev': 0.0558,
    'mean': 0.8791,
    'record_dir': 'hrma/data/validation_records/hybrid',
    'sources': (
        'all hybrid firings in HRMA\'s validation records that carry a '
        'measured c* efficiency (N2O/HTPB and additive-loaded HTPB: '
        'Heydari 2017, Carmicino 2013; LOX/HTPB: HPDP 2003, Sims 1998; '
        'paraffin/GOX: Karabeyoglu 2003, Battista 2019)',),
}

# ---------------------------------------------------------------------------
# V306/HİBRİT-MODEL (M-HIBRIT-25, 4 Kas — ana model kararı, bağımsız
# danışman görüşüyle inceltilmiş) — ÖLÇÜM PENCERESİ KURALI
# ---------------------------------------------------------------------------
# Varsayılan η_c* türetiminde bir kaydı dışlayan ölçüt olay türü DEĞİL,
# kaydın η_c* ÖLÇÜM PENCERESİNİN (c*'ın ortalandığı aralık) geçerliliğidir:
#   * anomali pencerenin DIŞINDA kaldıysa ya da pencerede ölçümü bozmayacak
#     biçimde düzeltilmişse kayıt GİRER;
#   * anomali pencereyi bozduysa (pencerede sert ateşleme, düzeltilmemiş
#     boğaz aşınması, yanmamış yakıt kütlesi, kısa yanma/veri arızası)
#     kayıt GİRMEZ;
#   * kaynağın ve kaydın notu pencereyi ayırt etmeye yetmiyorsa kayıt
#     GİRMEZ, gerekçe "pencere belirlenemedi";
#   * düşük ama doğru ölçülmüş verim "anomali" denerek dışlanmaz.
# Ölçülmüş c* verimi ve anomali notu taşıyan HER kaydın kararı aşağıdadır
# (bekçi: tests/test_v306_hibrit_model.py — kararı yazılmamış yeni bir
# anomali kaydı varsayılana giremez, kırmızıya döner). Kural bütün çiftlerde
# ve genel varsayılanda aynıdır. Kayıt kayıt gerekçe ve önce/sonra:
# docs/scofield/raw/OH/V306/hibrit-model/RAPOR.md §2.
# ``window_valid``: kayıt girer mi; ``reason_code``: kısa gerekçe kodu
# (manşet bunu dile çevirir); ``reason``: kaynağa dayalı gerekçe (EN).
HYBRID_ETA_C_STAR_WINDOW_DECISIONS = {
    'hyb-hpdp2003-htpb-lox-250k-m1t1': {
        'label': 'HPDP 2003 250K M1T1', 'window_valid': False,
        'reason_code': 'window_not_determinable',
        'reason': ('unstable combustion and an external TEA/TEB fire, test '
                   'terminated early; the c* efficiency is a burn average '
                   '(average Pc) and neither the record nor the source '
                   'table separates a stable window from the unstable '
                   'period')},
    'hyb-hpdp2003-htpb-lox-250k-m2t2': {
        'label': 'HPDP 2003 250K M2T2', 'window_valid': False,
        'reason_code': 'window_not_determinable',
        'reason': ('large-amplitude pressure oscillation reported; the c* '
                   'efficiency is a burn average (average Pc) and the '
                   'timing of the oscillation relative to that window is '
                   'not given')},
    'hyb-karabeyoglu2003-paraffin-gox-t4l-06': {
        'label': 'Karabeyoglu 2003 4L-06', 'window_valid': False,
        'reason_code': 'unburned_fuel_mass_in_window',
        'reason': ('fuel port structural failure during the burn: the '
                   'source attributes the excessive fuel mass generation '
                   'to port disintegration and cites the low efficiency as '
                   'evidence (p. 5-6); the fuel mass in Eq. A7 then '
                   'includes unburned fuel')},
    'hyb-karabeyoglu2003-paraffin-gox-t4l-07': {
        'label': 'Karabeyoglu 2003 4L-07', 'window_valid': False,
        'reason_code': 'unburned_fuel_mass_in_window',
        'reason': ('fuel port structural failure during the burn (same '
                   'source statement as 4L-06, p. 5-6)')},
    'hyb-karabeyoglu2003-paraffin-gox-t4l-11': {
        'label': 'Karabeyoglu 2003 4L-11', 'window_valid': False,
        'reason_code': 'burn_too_short_for_data_reduction',
        'reason': ('control system terminated the GOX flow prematurely; '
                   'the source states the burn time is not adequate for '
                   'accurate data reduction (p. 6)')},
    'hyb-karabeyoglu2003-paraffin-gox-tst': {
        'label': 'Karabeyoglu 2003 ST', 'window_valid': False,
        'reason_code': 'window_not_determinable',
        'reason': ('cracked fuel grain (source Table 2); whether the crack '
                   'shed unburned fuel inside the measurement window is '
                   'not stated')},
    'hyb-karabeyoglu2003-paraffin-gox-t4f-1a': {
        'label': 'Karabeyoglu 2003 4F-1A', 'window_valid': True,
        'reason_code': 'erosion_corrected_in_window',
        'reason': ('nozzle erosion, "Good test" in the source; the c* '
                   'efficiency (Appendix Eq. A7) divides by the AVERAGE '
                   'nozzle area, so the throat growth is accounted for')},
    'hyb-karabeyoglu2003-paraffin-gox-t4f-4': {
        'label': 'Karabeyoglu 2003 4F-4', 'window_valid': True,
        'reason_code': 'erosion_corrected_in_window',
        'reason': ('nozzle erosion, "Good test" in the source; Eq. A7 uses '
                   'the average nozzle area')},
    'hyb-karabeyoglu2003-paraffin-gox-t4f-5': {
        'label': 'Karabeyoglu 2003 4F-5', 'window_valid': True,
        'reason_code': 'erosion_corrected_in_window',
        'reason': ('nozzle erosion, "Good test" in the source; Eq. A7 uses '
                   'the average nozzle area')},
    'hyb-karabeyoglu2003-paraffin-gox-t4l-12': {
        'label': 'Karabeyoglu 2003 4L-12', 'window_valid': True,
        'reason_code': 'anomaly_outside_c_star_terms',
        'reason': ('"Successful Test" in the source; the inconsistency '
                   'HRMA found is in the initial port diameter only, which '
                   'is not a term of the c* efficiency (Eq. A6/A7: '
                   'pressure integral, oxidizer and fuel masses, average '
                   'nozzle area)')},
}

#: Varsayılanın kurulması için gereken en az GEÇERLİ kayıt sayısı. HRMA
#: SEÇİMİ, PRATİK KAPI — istatistiksel yeterlilik ölçütü DEĞİLDİR: tek
#: kaydın "ortancası" o kaydın kendisidir, varsayılan değil. Altında kalan
#: çiftte varsayılan kurulmaz, kullanıcıdan η_c* istenir (adlı ret); ideal
#: c*'a (η = 1) DÜŞÜLMEZ.
HYBRID_ETA_C_STAR_MIN_VALID_RECORDS = 2
HYBRID_ETA_C_STAR_MIN_VALID_RECORDS_BASIS = (
    'HRMA practical gate, not a statistical sufficiency criterion: the '
    'median of a single firing is that firing, not a default')


class HybridCStarDefaultUnavailable(input_guard.InputError):
    """Çiftin geçerli kayıt sayısı pratik kapının altında: varsayılan yok,
    kullanıcıdan η_c* istenir (adlı ret)."""

    reason_code = 'too_few_valid_measured_firings'


def _eta_pencere_kararlari(record_prefixes=None):
    """Çiftin (ya da ``None`` ile bütün hibrit kayıtlarının) pencere
    kararları: (dışlananlar, anomaliye rağmen girenler)."""
    disla, gir = [], []
    for tid in sorted(HYBRID_ETA_C_STAR_WINDOW_DECISIONS):
        if record_prefixes is not None and not any(
                tid.startswith(p) for p in record_prefixes):
            continue
        k = HYBRID_ETA_C_STAR_WINDOW_DECISIONS[tid]
        kayit = {'test_id': tid, 'label': k['label'],
                 'reason_code': k['reason_code'], 'reason': k['reason']}
        (gir if k['window_valid'] else disla).append(kayit)
    return disla, gir


def _eta_varsayilan_cozumu(kayit, kapsam, ox, fu, disla, gir, alt, ust):
    """Kaynaklı varsayılanın TEK biçimi (çift ya da genel)."""
    n = int(kayit['n_tests'])
    cift = f"{ox.upper() or '?'}/{fu.upper() or '?'}"
    if n < HYBRID_ETA_C_STAR_MIN_VALID_RECORDS:
        raise HybridCStarDefaultUnavailable(
            f"No sourced c* efficiency default for {cift}: after excluding "
            f"{len(disla)} firing(s) whose measurement window is not valid, "
            f"{n} valid measured firing(s) remain (HRMA requires at least "
            f"{HYBRID_ETA_C_STAR_MIN_VALID_RECORDS}; practical gate, not a "
            f"statistical criterion). Enter the c* efficiency (%) of this "
            f"motor.")
    eta = float(kayit['eta_c_star'])
    lo, hi = kayit['measured_band']
    disla_metin = (
        f"; {len(disla)} firing(s) excluded because their measurement "
        f"window is not valid: "
        + '; '.join(f"{d['label']} ({d['reason']})" for d in disla)
        if disla else '')
    gir_metin = (
        f"; {len(gir)} firing(s) with an anomaly note kept because the "
        f"anomaly does not invalidate the measurement window: "
        + '; '.join(f"{d['label']} ({d['reason']})" for d in gir)
        if gir else '')
    faz = kayit.get('oxidizer_phase_pooled')
    if kapsam == 'propellant_pair':
        bas = (f"not supplied: {kayit['statistic']} of {n} valid measured "
               f"c* efficiencies for {cift} in HRMA's validation records")
    else:
        bas = (f"not supplied, and HRMA's validation records hold no "
               f"measured c* efficiency for {cift}: the general hybrid "
               f"default is applied - {kayit['statistic']} of all {n} "
               f"valid measured hybrid c* efficiencies in those records, "
               f"every propellant pair")
    cozum = {
        'eta_c_star': eta, 'percent': eta * 100.0, 'eta_engine': eta,
        'source': 'sourced_default',
        'scope': kapsam,
        'statistic': kayit['statistic'],
        'n_tests': n,
        'mean': float(kayit['mean']),
        'measured_band': list(kayit['measured_band']),
        'sample_stdev': kayit['sample_stdev'],
        'sources': list(kayit['sources']),
        'basis': (
            bas + f" (mean {kayit['mean']:.4f}, measured range "
            f"{lo:.3f}-{hi:.3f}"
            + (f"; {faz}" if faz else '') + ')'
            + disla_metin + gir_metin
            + "; delivered c* = eta_c* x theoretical equilibrium c*."
            + (" Enter 100 % to use the ideal (theoretical) c*."
               if kapsam == 'all_hybrid_pairs' else '')),
        'accepted_band_percent': [alt, ust],
    }
    # Dışlanan kayıtlar yalnız VARSA yayımlanır (boş liste her koşuda aynı
    # sabit yaprak olurdu: tests/test_field_wiring_layer_b.py).
    if disla:
        cozum['excluded_records'] = [
            {k: d[k] for k in ('test_id', 'label', 'reason_code')}
            for d in disla]
    return cozum


#: Form alanının adı ve birimi (yüzde). Sıvı sayfasıyla aynı ad
#: (``combustion_efficiency``); kabul bandı ``ETA_C_STAR_PHYSICAL_BAND``.
C_STAR_EFFICIENCY_FIELD = 'combustion_efficiency'


def resolve_hybrid_c_star_efficiency(oxidizer_type, fuel_type,
                                     supplied_pct=None):
    """Hibrit c* veriminin TEK çözümleyicisi (uç, geçici analiz, belirsizlik).

    Döner: ``{'eta_c_star', 'percent', 'source', 'basis', ...}``.
    ``source``: ``'user_input'`` | ``'sourced_default'``.
    ``scope`` (yalnız kaynaklı varsayılanda): ``'propellant_pair'`` (çiftin
    kendi ölçümleri, ``HYBRID_ETA_C_STAR_MEASURED``) ya da
    ``'all_hybrid_pairs'`` (çiftin ölçümü yok: ``HYBRID_ETA_C_STAR_GENERAL``).
    ``eta_engine``: motora geçecek değer.

    V306/HİBRİT-MODEL (M-HIBRIT-25): eski üçüncü kol ("kaynaksız çiftte ideal
    c*, verim uygulanmadı") kalktı; aynı varsayım bütün çiftlerde aynı
    kuralla uygulanır. İdeal c* yalnız kullanıcı 100 % girerse uygulanır.
    4 Kas: varsayılan, ÖLÇÜM PENCERESİ geçerli kayıtların ortancasıdır
    (``HYBRID_ETA_C_STAR_WINDOW_DECISIONS``); yanıtta ortalama, aralık,
    kayıt sayısı ve dışlanan kayıtlar (ad + gerekçe kodu) yanında durur.

    Raises:
        input_guard.InputError: verilen değer sayı değil, sonlu değil ya da
            ``ETA_C_STAR_PHYSICAL_BAND`` (yüzde olarak) dışında.
        HybridCStarDefaultUnavailable: değer verilmedi ve çiftin geçerli
            kayıt sayısı ``HYBRID_ETA_C_STAR_MIN_VALID_RECORDS``'un altında.
    """
    alt = ETA_C_STAR_PHYSICAL_BAND[0] * 100.0
    ust = ETA_C_STAR_PHYSICAL_BAND[1] * 100.0
    ox = str(oxidizer_type or '').strip().lower()
    fu = str(fuel_type or '').strip().lower()
    ham = {C_STAR_EFFICIENCY_FIELD: supplied_pct}
    deger = input_guard.num(ham, C_STAR_EFFICIENCY_FIELD, unit='%')
    if deger is not None:
        if not (alt <= deger <= ust):
            raise input_guard.InputError(
                f"'{C_STAR_EFFICIENCY_FIELD}' = {deger:g} % is outside the "
                f"accepted band {alt:g}-{ust:g} % (c* efficiency "
                f"{ETA_C_STAR_PHYSICAL_BAND[0]}-"
                f"{ETA_C_STAR_PHYSICAL_BAND[1]}). It is not clipped; leave "
                f"the field empty to use the sourced default.")
        eta = deger / 100.0
        return {
            'eta_c_star': eta, 'percent': deger, 'eta_engine': eta,
            'source': 'user_input',
            'basis': ('c* efficiency entered by the user; delivered c* = '
                      'eta_c* x theoretical equilibrium c*.'),
            'accepted_band_percent': [alt, ust],
        }
    kayit = HYBRID_ETA_C_STAR_MEASURED.get((ox, fu))
    if kayit is not None:
        disla, gir = _eta_pencere_kararlari(kayit['record_prefixes'])
        return _eta_varsayilan_cozumu(kayit, 'propellant_pair', ox, fu,
                                      disla, gir, alt, ust)
    disla, gir = _eta_pencere_kararlari(None)
    return _eta_varsayilan_cozumu(HYBRID_ETA_C_STAR_GENERAL,
                                  'all_hybrid_pairs', ox, fu, disla, gir,
                                  alt, ust)


def hybrid_c_star_efficiency_band(oxidizer_type, fuel_type):
    """V306/HİBRİT-SAYI (M-HIBRIT-12) — çiftin ÖLÇÜLMÜŞ η_c* bandı.

    Kaynaklı varsayılanla AYNI kayıt (``HYBRID_ETA_C_STAR_MEASURED``; çiftin
    ölçümü yoksa ``HYBRID_ETA_C_STAR_GENERAL``): ölçüm penceresi geçerli
    ateşlemelerin aralığı. Doğrulayıcının c* uyarısı bu bandı kullanır —
    kullanıcının η_c*'ı HRMA'nın kendi ölçülmüş aralığındaysa uyarı yoktur.
    Döner: ``{'band': (lo, hi), 'scope', 'n_tests', 'median'}``.
    """
    ox = str(oxidizer_type or '').strip().lower()
    fu = str(fuel_type or '').strip().lower()
    kayit = HYBRID_ETA_C_STAR_MEASURED.get((ox, fu))
    kapsam = 'propellant_pair'
    if kayit is None:
        kayit, kapsam = HYBRID_ETA_C_STAR_GENERAL, 'all_hybrid_pairs'
    lo, hi = kayit['measured_band']
    return {'band': (float(lo), float(hi)), 'scope': kapsam,
            'n_tests': int(kayit['n_tests']),
            'median': float(kayit['eta_c_star'])}


# ---------------------------------------------------------------------------
# V306/HİBRİT-SAYI (M-HIBRIT-23) — O/F BANDININ TEK KAYNAĞI
# ---------------------------------------------------------------------------
# ÖLÇÜLDÜ (docs/scofield/raw/OH/V306/hibrit-sayi/olcum/sayi_once.json, L3
# LOX/parafin @30 bar): "Optimumu Bul" O/F 2,48 buldu, Hesapla aynı O/F'ye
# "kullanılabilir 4-12 aralığının dışında" dedi. İki kök:
#   (1) doğrulayıcı tablosunda olmayan çift SESSİZCE 'n2o_htpb'ye düşüyordu
#       (app.py: ``combo = 'n2o_htpb'``) — LOX/parafin N2O'nun bandını aldı;
#   (2) optimum (1-10, gerekirse stokiyometriğe genişler) ve uyarı (çift
#       tablosu, yoksa 0,5-8) iki AYRI aralık tanımıydı.
# Artık tek tanım: çiftin kaynaklı kullanılabilir bandı varsa optimum O
# BANDDA aranır ve uyarı aynı bandı kullanır; yoksa optimum varsayılan
# arama bandında aranır ve uyarı, koşunun kendi ``optimum_analysis.
# of_range_searched`` bandını (stokiyometriğe genişlemiş hâli dahil) okur.
# Tarama bandın dışını aramadığı için optimum oraya DÜŞEMEZ.
#
# N2O bandı (4,0-12,0) — ÖH D33-3 / OH-D33-11 Berke kararı (16 Eyl 2026),
# literatür: N2O'nun Isp'si O/F 7-8'de tepe yapar, ~4-12'de yüksek/düz
# kalır (EUCASS 2019-0488; kanıt docs/scofield/raw/OH/D33-3/
# OH-D33-11_kanit_taslagi.md). Sayılar validation_system'den TAŞINDI
# (değişmedi).
HYBRID_OF_USABLE_BAND = {
    ('n2o', 'htpb'): (4.0, 12.0),
    ('n2o', 'paraffin'): (4.0, 12.0),
}
HYBRID_OF_USABLE_BAND_SOURCE = (
    'N2O Isp peaks at O/F 7-8 and stays high/flat over about 4-12 '
    '(EUCASS 2019-0488; HRMA decision OH-D33-11, '
    'docs/scofield/raw/OH/D33-3/OH-D33-11_kanit_taslagi.md)')
#: Kaynaklı bandı olmayan çiftlerde optimumun arama bandı —
#: ``CombustionAnalyzer.find_optimum_of_ratio`` varsayılanıyla AYNI (HRMA
#: seçimi; Isp tepesi stokiyometriğin altında kalır, sınırda kalırsa bant
#: stokiyometriğe genişler: Sutton & Biblarz 9. bs. Böl. 5).
HYBRID_OF_SEARCH_BAND_DEFAULT = (1.0, 10.0)


def hybrid_of_band(oxidizer_type, fuel_type):
    """Çiftin O/F bandı (optimum araması + doğrulayıcı uyarısı, TEK kaynak).

    Döner: ``{'band': (lo, hi), 'kind': 'usable' | 'search', 'basis'}``.
    ``kind='usable'``: kaynaklı kullanılabilir bant; ``'search'``: çiftin
    kaynaklı bandı yok, optimumun arandığı varsayılan bant.
    """
    ox = str(oxidizer_type or '').strip().lower()
    fu = str(fuel_type or '').strip().lower()
    bant = HYBRID_OF_USABLE_BAND.get((ox, fu))
    if bant is not None:
        return {'band': (float(bant[0]), float(bant[1])), 'kind': 'usable',
                'basis': HYBRID_OF_USABLE_BAND_SOURCE}
    lo, hi = HYBRID_OF_SEARCH_BAND_DEFAULT
    return {'band': (float(lo), float(hi)), 'kind': 'search',
            'basis': ('no sourced usable O/F band is held for this '
                      'propellant pair; this is the band in which HRMA '
                      'searches the Isp-optimal O/F (widened to the '
                      'stoichiometric ratio if the maximum sits on its '
                      'upper edge)')}

# --- O/F -> performans ızgarası (v2.6.27, yol haritası A9) ------------------
# Hibritte yakıt regresyonu r = a·G_ox^n olduğundan port büyüdükçe akı düşer,
# yakıt debisi değişir ve O/F YANMA BOYUNCA KAYAR. Bu yüzden c* ve Isp her
# zaman adımında yeniden çözülmelidir. Her adımda Cantera dengesi çözmek
# pahalıdır (varsayılan koşuda 200 adım, uzun yanmalarda on binlerce), bu
# yüzden denge çözümü SABİT bir O/F ızgarasının düğümlerinde bir kez
# hesaplanır ve ara değerler ARA DEĞERLEMEYLE bulunur.
#
# ÖLÇÜLDÜ (bu depo, 2026-08-04, HTPB/N2O, Pc = 20 bar): önceki kod ara değeri
# EN YAKIN düğüme YUVARLIYORDU ve bu yaklaşımın hatası hiçbir yerde beyan
# edilmiyordu. Aynı O/F noktalarında c* hatası:
#     O/F = 2,42 -> en yakın düğüm  -0,2367 %    doğrusal  +0,0010 %
#     O/F = 2,47 -> en yakın düğüm  -0,2394 %    doğrusal  +0,0015 %
#     O/F = 2,53 -> en yakın düğüm  +0,2487 %    doğrusal  +0,0024 %
#     O/F = 2,58 -> en yakın düğüm  +0,2568 %    doğrusal  +0,0031 %
# Yuvarlama, ızgara adımının yarısı kadar (±0,025) O/F hatası demektir;
# c*'ta ±%0,26'ya varan sıçrama üretir ve Isp(t) eğrisinde ızgara geçişlerinde
# BASAMAK olarak görünür. Doğrusal ara değerleme AYNI düğüm sayısıyla (aynı
# denge çözümü maliyeti) hatayı iki mertebe düşürür.
OF_PERF_GRID_STEP = 0.05
# Ara değerleme hatası için BEYAN EDİLEN üst sınır [%]. Ölçülen en kötü değer
# (%0,004) bunun bir mertebe altındadır; sınır ölçüme DEĞİL, ölçümün rahatça
# altında kaldığı bir beyana bağlanır — böylece ızgara, yakıt ya da yanma
# çözücüsü değişince bekçi kusuru kilitlemez (bir kalem gerçekten modellenince
# sayı değişebilir, bekçi sabit sayıya bağlanmaz).
OF_PERF_INTERP_ERROR_BOUND_PCT = 0.05
# Hata ölçümü için düğümler ARASI (doğrusal ara değerlemenin en kötü konumu:
# aralık ortası) örnek sayısı. Her örnek bir EK denge çözümüdür (ölçüldü:
# ~20 ms/çözüm); 5 örnek ~0,1 s ek maliyet demektir.
OF_PERF_ERROR_PROBE_COUNT = 5
# Izgaranın alt ucu: O/F -> 0 kimyasal dengede anlamsızdır (yakıt yok). Eski
# kod aynı korumayı `max(of_key, 0.1)` ile satır içinde yapıyordu; burada adlı
# sabit olur (CLAUDE.md kural 11 — tek tanım yeri).
OF_PERF_MIN = 0.1

# --- O/F kayması uyarı eşiği (v2.6.27, yol haritası A9) --------------------
# O/F(t) tasarım O/F'sinden bu ORANDAN fazla saparsa kullanıcı uyarılır:
# manşetteki "tasarım Isp"si artık yanmanın tamamını temsil etmiyordur.
#
# Eşik bir MÜHENDİSLİK PRATİĞİ bandıdır, yayımlanmış tek bir sabit değildir
# (GRAIN_LD_WARN_THRESHOLD ile aynı dürüstlük); TEK yerde tanımlanır ve uyarı
# parametresi olarak aynen yayımlanır. Gerekçesi ölçülmüştür (bu depo,
# 2026-08-04, HTPB/N2O, Pc = 20 bar):
#   * c*'ın O/F duyarlılığı d ln c*/d ln(O/F): O/F = 2,5'te +0,304;
#     4,0'da +0,206; optimum 6,8 civarında -0,059; 8,0'de -0,093.
#     Yani eğrinin yalın (lean) tarafında %15 O/F sapması ~%4,6 c* (ve Isp)
#     demektir — lüle + kinetik kayıp bütçesinin tamamıyla aynı mertebe.
#     Optimum düzlüğünde aynı sapma %1'in altında kalır, orada uyarı gürültü
#     olurdu; sabit O/F bandı bu iki durumu birlikte karşılar.
#   * Ölçülen kaymalar: varsayılan koşu (regüleli besleme) +%3,83;
#     aynı koşunun blowdown beslemesi -%7,22; 30 s yanma +%7,74;
#     n = 0,75'e çıkarılmış regresyon üssü +%37,6 (ortalama Isp tasarım
#     Isp'sinden +%8,0 farklı). Eşik bu bandın neresinde durduğunu ayırır.
OF_SHIFT_WARN_FRACTION = 0.15

# --- N2O tank blowdown bloğu sabitleri (v2.6.27, yol haritası A1) ---
# Doluluk oranı: tank_blowdown/transient_ballistics imzalarındaki 0,85 ile
# aynı değer, ama burada ADLI sabit olarak beyan edilir ve bloğa açıkça
# geçirilir (hibrit sayfasında henüz doluluk girdisi yok; varsayılan
# kullanıldığı sonuçta beyan edilir). Adım sayısı: t_b/200 çözünürlük 10 s
# yanmada 50 ms'dir; blok danışma amaçlıdır, tasarım noktası sayılarını
# DEĞİŞTİRMEZ. Nokta sayısı tavanı port_history'deki ~200 örnekleme
# deseniyle aynı gerekçeyle yanıt boyutunu sınırlar.
TANK_FILL_FRACTION_DEFAULT = 0.85
TANK_BLOWDOWN_N_STEPS = 200
TANK_BLOWDOWN_MAX_POINTS = 240
# Enjektör modülüyle AYNI doymuş depolama varsayımı (bkz. _compile_results
# içindeki inj_spec['T_ox_K'] dalı): kullanıcı tank sıcaklığı vermezse iki
# modül de aynı 293,15 K değerini kullanır — tek kaynak, iki kopya sayı yok.
TANK_TEMPERATURE_DEFAULT_K = 293.15
# ÖH D37 A2 hibrit · YB-04 — ``injector_design.feed_pressure_source``un
# kendinden basınçlı N₂O değeri (tek tanım; bloğu kuran dal ve 7. turun
# ``tank_pressure_not_used_warning``ı bu addan okur).
FEED_PRESSURE_SOURCE_N2O_SAT = 'n2o_saturation_at_tank_temperature'
# ÖH D37 A2 hibrit · 7. tur YB-04 (ana model kararı, karar dosyası §28-25):
# kendinden basınçlı N₂O kipinde istekteki ``tank_pressure`` devreye GİRMEZ
# (P₁ = P_sat(T_tank)). İstek reddedilmez (kayıtlı projeler ve form alanı
# gönderiyor; geriye uyum); değer P_sat'tan bu paydan fazla saparsa adlı
# uyarı basılır. Pay HRMA SEÇİMİDİR — literatür değeri yok. Bağlam (künye
# değil, ölçüm): 293 K'de N₂O için d(ln P_sat)/dT ≈ %2,3/K, yani pay kabaca
# 1 K'lik tank sıcaklığı farkının basınç karşılığıdır (rapor 7. tur YB-04).
TANK_PRESSURE_PSAT_REL_TOL = 0.02

#: V306/HİBRİT-MODEL (M-HIBRIT-10) — GAZ FAZLI BESLEME: ne modellenir, ne
#: modellenmez. Faz seçimi yanmaya giren reaktan entalpisini değiştirir
#: (B16; modellenir) ve tank basıncı kapısı gaz için doğru denetimi yapar.
#: Besleme zinciri ise SIVI besleme modelidir: enjektör devresi delikleri
#: sıkıştırılamaz / iki fazlı sıvı bağıntılarıyla (SPI, Dyer NHNE, sıvı
#: yoğunluğu) boyutlar; tank blokları sıvı dolu bir tankı boyutlar. Gaz
#: besleme sıkıştırılabilir (boğulmalı) orifis modeli ve besleme deposunun
#: hâlini ister; hibritte ikisi de yok. Bu yüzden gaz fazda delik planı,
#: tank hacmi, çalkantı, tank kabı ve boşalma geçmişi YAYIMLANMAZ (sıvı
#: modelinin sayısı gaz için yanlış olurdu); adlı gerekçe bu metin.
GAS_PHASE_FEED_NOT_MODELLED = (
    'gaseous oxidizer feed (oxidizer_phase = gas): the hybrid feed chain is '
    'a LIQUID-feed model - the injector circuit sizes its orifices with '
    'incompressible / two-phase liquid relations (SPI, Dyer NHNE, liquid '
    'density) and the oxidizer tank blocks size a liquid-filled tank. A '
    'gaseous feed needs a compressible (choked) orifice model and the '
    'storage state of the supply, which HRMA does not model for the '
    'hybrid, so no orifice plan, tank volume, slosh, tank vessel or '
    'blowdown history is published for this feed. The combustion uses the '
    'gaseous oxidizer inlet enthalpy and the performance, grain, chamber '
    'and nozzle results are published.')


class GasPhaseFeedNotModelled(ValueError):
    """Gaz fazlı beslemede sıvı besleme modelinin sayı üretmesini durdurur
    (``GAS_PHASE_FEED_NOT_MODELLED``; enjektör devresi 'not_analyzed')."""

# --- A2/A5 modül bağlama sabitleri (v2.6.27, yol haritası) ------------------
# Oksitleyici tankı boy/çap oranı. Sıvı motordaki TANK_LD_RATIO ile AYNI
# değerdir; çapraz import bilinçli olarak yapılmaz (bkz. yukarıdaki durum
# sözlüğü notu: motor dosyaları birbirinin import zincirini çekmez). İki
# kopyanın eşit kaldığı bekçiyle denetlenir:
#   tests/test_hibrit_baglama_a5a8a2.py::test_tank_ld_orani_sivi_motorla_ayni
OX_TANK_LD_RATIO = 2.5
#: En yüksek tank sıcaklığı girdisinin kabul bandı [K]: alt sınır N₂O'nun üçlü
#: noktasının üstünde yuvarlak bir sayı, üst sınır 80 °C (güneşte kapalı araç
#: içi ve sıcak hava sahası dahil). HRMA seçimi; dışı birim hatasıdır
#: (°C yazılmış kelvin).
MAX_TANK_TEMPERATURE_RANGE_K = (200.0, 353.15)
#: Tank başlığı ve gövdesi için asgari imalat eti [m]: sıvı motorun
#: ``TANK_WALL_MIN_THICKNESS_M``i ile AYNI değer (motor dosyaları birbirini
#: ithal etmez; eşitlik ``tests/test_cv9_tank.py``de sınanır).
OX_TANK_WALL_MIN_THICKNESS_M = 0.003
OX_TANK_LD_RATIO_BASIS = (
    'length/diameter ratio L/D = 2.5, a structural-efficiency design choice '
    'for a cylindrical tank (the same declared value the liquid engine uses '
    'as TANK_LD_RATIO); NOT optimised against buckling or vehicle packaging '
    '- neither is modelled here. The tank diameter and length follow from '
    'this ratio and the required volume')
# Hibrit kamara yalıtım astarı varsayılan malzemesi. thermal_protection
# modülünün tanıdığı üç ablatiften biri; silika-fenolik, hibrit/katı kamara
# yalıtımında yaygın seçimdir (NASA SP-8093 sınıfı bant, modül tablosu).
# TASARIM SEÇİMİDİR, çözüm değildir — çıktıda adıyla beyan edilir.
LINER_MATERIAL_DEFAULT = 'silica_phenolic'
# Cidar sıcaklık geçmişi örnekleme tavanı: port_history'deki ~200 nokta
# deseniyle aynı gerekçe (yanıt boyutu sınırlanır, son nokta korunur).
WALL_HISTORY_MAX_POINTS = 200

# ---------------------------------------------------------------------------
# V306/HİBRİT-MODEL (M-HIBRIT-11, 3 Kas) — ASTAR KALINLIĞI = GERİLEME PAYI +
# İLETİM PAYI (TEK kural, iki rejimde aynı).
#
# ÖLÇÜLDÜ (docs/scofield/raw/OH/V306/hibrit-model/olcum/hibrit_once.json,
# Carmicino t01 kıyas koşusu, Pc 8,52 bar): Seviye-1 Q* modeli "NET ISINMA
# YOK" (yüzey ablasyon sıcaklığında yeniden ışıma > engellenmemiş taşınım)
# deyip kalınlık yayımlamıyordu; bölge kararı astarı "boyutlandırılmadı"
# sayıp ÇIPLAK CİDAR 2713 K KRİTİK, yapı UNSAFE veriyordu. Aynı motor 20
# bar'da (daha sıcak) "ASTAR GEREKİR" ile korunmuş sayılıyordu: ısı yükü
# azaldıkça hüküm KÖTÜLEŞİYORDU. Kök: astar yalnız gerilemeyle
# boyutlanıyordu; gerileme sıfırken bile astarın asıl işi olan YALITIM
# (iletim) hiç hesaplanmıyordu (modülün kendi notu: "sıfır gerilemede
# astar kasa/bağ hattı sıcaklık sınırıyla boyutlanır, geçici iletim —
# NASA SP-8093 uygulaması — bu modül modellemez").
#
# Kural (iki rejimde aynı): kalınlık = gerileme × tasarım payı (Q*) +
# iletim payı. İletim payı: arka yüzü yalıtılmış (adyabatik, kasa ısı
# yutucusu yok sayılır — muhafazakâr) düzlem levhanın sıcak yüzü yanma
# boyunca SABİT yüzey sıcaklığında tutulduğunda arka yüz sıcaklık
# artışının yüzey-başlangıç farkının ``LINER_BACK_FACE_RISE_FRACTION``
# kesrini aşmadığı en küçük kalınlık. Kesin çözüm (görüntü serisi; Carslaw
# & Jaeger, Conduction of Heat in Solids, 2. bs. §3.3; Incropera & DeWitt
# 6. bs. §5.5 düzlem cidar):
#     θ_arka(Fo) = 2·Σ_{n≥0} (−1)^n·erfc((2n+1)/(2·√Fo)),  Fo = α·t/L²
# θ_arka(Fo*) = kesir → L = √(α·t_yanma / Fo*). Yüzey sıcaklığı sabit
# varsayımı iki rejimde de üst sınırdır (taşınım/ışıma direnci ve ablasyon
# soğutması yok sayılır); kesir göreli olduğundan kalınlık yüzey
# sıcaklığına bağlı değildir, arka yüz artışının ÜST SINIRI yanıtta
# yayımlanır. Malzeme ısıl özellikleri (k, c_p) astar malzemesinin merkezi
# materials_db kaydından (silika-fenolik → 'ablative'), yoğunluk Q*
# modelinin kullandığı aynı yoğunluk.
#: Arka yüz artışı / (yüzey − başlangıç) üst sınırı. HRMA SEÇİMİ (kaynaklı
#: bir bağ hattı sınırı depoda yok): %1 — ısıl nüfuz derinliğinin olağan
#: tanımı (sıcaklık artışının yüzey artışının %1'ine düştüğü derinlik);
#: yapısal zincirin açık bölgelerde kasayı BAŞLANGIÇ sıcaklığında alma
#: varsayımını (``OPEN_ZONE_LINER_ASSUMPTION``) bu sınır içinde doğru kılar.
LINER_BACK_FACE_RISE_FRACTION = 0.01
LINER_BACK_FACE_RISE_FRACTION_BASIS = (
    'HRMA choice (no sourced bond-line limit is held in this repository): '
    'the liner back face may rise by at most 1 % of the surface-to-initial '
    'temperature difference by the end of the burn - the usual thermal '
    'penetration-depth convention. Within this bound the structural chain '
    'takes the case under the liner at the initial temperature.')


def _slab_back_face_rise(fourier):
    """Sabit yüzey sıcaklıklı, arka yüzü yalıtılmış levhada arka yüzün
    boyutsuz sıcaklık artışı θ = (T_arka − T_0)/(T_s − T_0).

    Görüntü serisi (Carslaw & Jaeger §3.3): kesin; Fo küçükken birkaç terim
    yeter, terimler mutlak değerce azalır ve işaret değiştirir.
    """
    import math
    fo = float(fourier)
    if not fo > 0.0:
        return 0.0
    kok = 2.0 * math.sqrt(fo)
    toplam = 0.0
    for n in range(0, 200):
        terim = math.erfc((2 * n + 1) / kok)
        toplam += terim if n % 2 == 0 else -terim
        if terim < 1e-17:
            break
    return 2.0 * toplam


def _slab_fourier_for_back_face_rise(kesir):
    """θ_arka(Fo*) = kesir sağlayan Fo* (θ, Fo ile kesin monoton artar)."""
    return float(brentq(lambda fo: _slab_back_face_rise(fo) - kesir,
                        1e-6, 50.0, xtol=1e-15, rtol=1e-14, maxiter=500))


#: ``LINER_BACK_FACE_RISE_FRACTION``ı sağlayan Fourier sayısı (tek hesap).
LINER_CONDUCTION_FOURIER = _slab_fourier_for_back_face_rise(
    LINER_BACK_FACE_RISE_FRACTION)
LINER_CONDUCTION_BASIS = (
    'conduction allowance: smallest liner thickness whose insulated back '
    'face rises by at most LINER_BACK_FACE_RISE_FRACTION of the surface-to-'
    'initial temperature difference when the hot face is held at a constant '
    'temperature for the burn time - exact slab solution, theta_back(Fo) = '
    '2*sum((-1)^n*erfc((2n+1)/(2*sqrt(Fo)))), L = sqrt(alpha*t_burn/Fo*) '
    '(Carslaw & Jaeger, Conduction of Heat in Solids, 2nd ed., Sec. 3.3; '
    'Incropera & DeWitt 6th ed. Sec. 5.5). Conservative: constant surface '
    'temperature, no gas-side resistance, no re-radiation, no ablation '
    'cooling, no case heat sink. Thermal conductivity and specific heat '
    'from the central materials_db record of the liner material, density '
    'the one the Q* model used.')


def hybrid_liner_sizing(analyzer, *, q_net_W_m2, burn_time_s, material,
                        T_initial_K=None, **ablative_kwargs):
    """Hibrit kamara/lüle girişi astarının TEK boyutlandırması (M-HIBRIT-11).

    ``ThermalProtectionAnalyzer.ablative_thickness`` (Seviye-1 Q*) aynen
    çağrılır; sonucuna iletim payı eklenir. Hibrit motor
    (``_thermal_protection_block``) ve termal güverte ucunun ablatif astar
    yolu (``heat_transfer_analysis._apply_chamber_liner``) bu işlevi çağırır
    — iki ayrı astar kalınlığı doğmaz.

    Q* modelinin zarf kapısı (geometri / gerileme hızı tavanı) bir
    kalınlığı kestiyse sonuç AYNEN döner (NOT_MODELLED, sayı uydurulmaz).
    "NET ISINMA YOK" dalında gerileme sıfırdır ve kalınlık yalnız iletim
    payıdır (astar yalıtır; "kalınlık yayımlanmadı" ≠ "astarsız").
    """
    sizing = analyzer.ablative_thickness(
        q_net_W_m2=q_net_W_m2, burn_time_s=burn_time_s, material=material,
        **ablative_kwargs)
    out = dict(sizing)
    q_star_kalinlik_mm = sizing.get('required_thickness_mm')
    rejim = sizing.get('recession_regime')
    not_ = sizing.get('validity_note') or ''
    net_isinma_yok = (rejim == 'no_net_heating'
                      and q_star_kalinlik_mm is None
                      and not_.startswith('NO NET HEATING'))
    if q_star_kalinlik_mm is None and not net_isinma_yok:
        # Zarf kapısı (geometri / gerileme hızı tavanı): aynen.
        out['conduction_allowance_mm'] = None
        return out
    from hrma.analysis.thermal_protection import (
        ABLATIVE_MATERIALS, _resolve_ablative)
    from hrma.data.materials_db import get_material
    kayit_adi = ABLATIVE_MATERIALS[_resolve_ablative(material)].get(
        'db_record')
    alpha = None
    if kayit_adi is not None:
        mat = get_material(kayit_adi)
        try:
            alpha = (float(mat['thermal_conductivity'])
                     / (float(sizing['density_kg_m3'])
                        * float(mat['specific_heat'])))
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            alpha = None
    if not (alpha is not None and np.isfinite(alpha) and alpha > 0.0):
        out.update(
            required_thickness_m=None, required_thickness_mm=None,
            thickness_status='NOT_MODELLED', model_valid=False,
            conduction_allowance_mm=None,
            validity_note=(
                'the conduction allowance of the liner needs the thermal '
                'conductivity and specific heat of the liner material in '
                'the central materials database; the record '
                f'{kayit_adi!r} does not carry them, so no thickness is '
                'published' + (f' ({not_})' if not_ else '')))
        return out
    t_b = float(sizing['burn_time_s'])
    iletim_m = float(np.sqrt(alpha * t_b / LINER_CONDUCTION_FOURIER))
    gerileme_m = (0.0 if net_isinma_yok
                  else float(sizing['required_thickness_m']))
    toplam_m = gerileme_m + iletim_m
    T_s = sizing.get('T_surface_K')
    T_r = sizing.get('T_recovery_K')
    if T_s is not None and T_r is not None:
        T_ust = min(float(T_s), float(T_r))
    else:
        T_ust = None if T_s is None else float(T_s)
    artis_ust = (None if (T_ust is None or T_initial_K is None)
                 else LINER_BACK_FACE_RISE_FRACTION
                 * max(T_ust - float(T_initial_K), 0.0))
    out.update({
        'q_star_thickness_mm': q_star_kalinlik_mm,
        'q_star_validity_note': sizing.get('validity_note'),
        'recession_allowance_mm': gerileme_m * 1e3,
        'conduction_allowance_mm': iletim_m * 1e3,
        'thermal_diffusivity_m2_s': alpha,
        'conduction_fourier_number': LINER_CONDUCTION_FOURIER,
        'back_face_rise_fraction': LINER_BACK_FACE_RISE_FRACTION,
        'back_face_rise_fraction_basis': LINER_BACK_FACE_RISE_FRACTION_BASIS,
        'surface_temperature_bound_K': T_ust,
        'back_face_rise_bound_K': artis_ust,
        'initial_temperature_K': (None if T_initial_K is None
                                  else float(T_initial_K)),
        'conduction_basis': LINER_CONDUCTION_BASIS,
        'thickness_rule': ('recession x design margin (Level-1 Q*) + '
                           'conduction allowance'),
    })
    r_ist = sizing.get('station_radius_m')
    if r_ist is not None and toplam_m >= float(r_ist):
        out.update(
            required_thickness_m=None, required_thickness_mm=None,
            thickness_status='NOT_MODELLED', model_valid=False,
            validity_note=(
                f'MODEL OUT OF ENVELOPE: the liner thickness '
                f'{toplam_m * 1e3:.2f} mm (recession allowance '
                f'{gerileme_m * 1e3:.2f} mm + conduction allowance '
                f'{iletim_m * 1e3:.2f} mm) reaches the station radius '
                f'{float(r_ist) * 1e3:.2f} mm: the liner would close the '
                f'passage it lines. No thickness is published.'))
        return out
    out.update(required_thickness_m=toplam_m,
               required_thickness_mm=toplam_m * 1e3,
               thickness_status='sized', model_valid=True,
               validity_note=None)
    if net_isinma_yok:
        out['no_net_heating_note'] = (
            'NO NET HEATING at the steady ablation temperature: the '
            'recession is zero, so the liner thickness is the conduction '
            'allowance alone - the liner still insulates the case.')
    return out

# ---------------------------------------------------------------------------
# v3.0.1 (V301/H-termal, Berke onaylı ÖNEMLİ fizik, 26 Eki) — KAMARA CİDARI
# ÜÇ BÖLGEDİR. Isı modülü (heat_transfer_analysis) kamara cidarını bütünüyle
# sıcak gaza AÇIK, soğutmasız ve kararlı sayıyordu; ölçüldü (örnek hibrit
# 3 kN, ss_304): denge cidarı 3313 K ⟷ erime 1673 K, 12 lüle/soğutma/cidar
# bileşiminin HEPSİNDE "cidar eriyor" ve bundan türeyen yorulma CRITICAL,
# emniyet UNSAFE. Hibritte yakıt bloğu boyu (L_grain) boyunca kasanın önünde
# yanan yakıt durur; gaza açık olan yalnız ön ve son yanma odalarıdır
# (L_pre_chamber, L_post_chamber). Bölge hükmü ``_chamber_wall_zones_block``.
# ---------------------------------------------------------------------------
CHAMBER_ZONE_GRAIN = 'grain_section'
CHAMBER_ZONE_PRE = 'pre_chamber'
CHAMBER_ZONE_POST = 'post_chamber'
#: Yakıt bloğu altındaki bölge yanma boyunca korunur (beyanlı model).
ZONE_VERDICT_PROTECTED = 'PROTECTED_DURING_BURN'
#: Yakıt bloğu koşulu sağlanmadı (geometri/sıcaklık okunamadı): koruma YOK.
ZONE_VERDICT_NOT_PROTECTED = 'NOT_PROTECTED'
#: Açık bölge: çıplak cidar sınırı aşıyor, HRMA'nın boyutlandırdığı astar
#: gerekir (önem ``warning``).
ZONE_VERDICT_LINER_REQUIRED = 'LINER_REQUIRED'
#: Açık bölge: çıplak cidar sınırı aşıyor ve astar boyutlandırması KOŞMADI
#: (fail-closed: ısı modülünün kritik hükmü AYNEN kalır).
ZONE_VERDICT_BARE_WALL_CRITICAL = 'BARE_WALL_CRITICAL'
#: Açık bölge: çıplak cidarın kararlı kontrolünde kritik kayıt yok.
ZONE_VERDICT_BARE_WALL_OK = 'BARE_WALL_WITHIN_LIMIT'
#: Bölge boyu sıfır (ör. kamara boyu ezmesinde son oda kalmadı).
ZONE_VERDICT_ABSENT = 'NOT_PRESENT'
#: Isı modülünün ÇIPLAK CİDAR kararlı kontrolünden gelen kritik kodlar —
#: bölge hükmü bunların yerini ancak bütün bölgeler korunduğunda alır.
#: Tanım kodların sahibi olan ısı modülündedir (tek kaynak).
from hrma.analysis.heat_transfer_analysis import (  # noqa: E402
    BARE_WALL_CRITICAL_CODES)
#: Yapısal zincirin kasa sıcaklığı kaynağı (structural_analysis
#: ``thermal_analysis.wall_temperature_source`` alanına yazılır).
CASING_TEMPERATURE_SOURCE_ZONES = 'hybrid_chamber_zone_protection'
#: Yakıt bloğu koruma modelinin beyanı (kullanıcıya EN; TR i18n'de).
GRAIN_PROTECTION_DECLARATION = (
    'MODEL, declared: the fuel grain covers the case over the grain length '
    'for the whole burn (the burn is stopped before the web reaches the '
    'case - grain envelope gate), so the case under the grain is not '
    'exposed to combustion gas and is held at the initial (ambient) '
    'temperature during the pressurised burn. NOT modelled: the heat wave '
    'inside the grain and the post-burn heat soak (no sourced fuel thermal '
    'diffusivity exists for this fuel: hrma/stability/fuel_thermal.py '
    'declares the HTPB conductivity a MissingProperty).')
#: Kaynak beyanı — birincil kaynak doğrulanamadı; destekleyen (kanıtlamayan)
#: iki ölçüm raporu adıyla (docs/scofield/raw/OH/V301/hibrit-termal/RAPOR.md).
GRAIN_PROTECTION_SOURCE = (
    'HRMA choice - common engineering practice, primary source not '
    'verified (Sutton & Biblarz 9th ed. Ch. 16 was searched and does not '
    'state it). Supporting, not establishing: Hansen & Edwards 2012, '
    'O-class paraffin/HTPB-N2O motor (University of Washington SARP): "A '
    'grade C ablative phenolic liner and the high heat capacity of the '
    'paraffin fuel reduces heat transfer to the aluminum chamber wall", '
    'with phenolic PRE and POST combustor liner inserts; Palacz & Cieslik, '
    'Aerospace 10(8) 727 (2023), doi 10.3390/aerospace10080727: the fuel '
    'grains "provide thermal insulation".')
#: Açık bölgelerde astarın kasayı ortam sıcaklığında tuttuğu VARSAYIMI.
OPEN_ZONE_LINER_ASSUMPTION = (
    'BOUNDED: the insulation liner HRMA sized for the pre/post-combustion '
    'chambers (thermal_protection.chamber_liner: Level-1 Q* recession '
    'allowance + conduction allowance) keeps its insulated back face within '
    '1 % of the surface-to-initial temperature difference by the end of the '
    'burn (conservative constant-surface-temperature slab solution; the '
    'bound in kelvin is chamber_liner.back_face_rise_bound_K), so the case '
    'is taken at the initial (ambient) temperature within that bound.')

# --- A3 bağlama sabiti (v2.6.27 Dalga 6): oksitleyici tankı malzemesi ------
# Sıvı motorun tank boyutlandırmasındaki varsayılan tank malzemesiyle AYNI
# kayıt (liquid_rocket_engine._size_tank: 'al_2024_t3'); iki motor aynı
# adı taşıyan parçaya iki farklı malzeme ilan edemez. TASARIM SEÇİMİDİR,
# hesap DEĞİLDİR: hibrit sayfasında henüz tank malzemesi alanı yoktur ve
# değer çıktıda adıyla + kaynağıyla beyan edilir (kamara malzemesiyle
# KARIŞTIRILMAZ — kullanıcının seçtiği chamber_material kamaranındır).
OX_TANK_MATERIAL_DEFAULT = 'al_2024_t3'

# --- A4 bağlama sabitleri: kapak cıvata birleşimi --------------------------
# Katı motordaki SOLID_CLOSURE_JOINT_DEFAULTS ile aynı sözleşme: bunlar
# HESAP DEĞİL, kullanıcı girdisi verilmediğinde kullanılan beyanlı
# değerlerdir. Cıvata SAYISI'nın varsayılanı YOKTUR — sayı verilmezse
# birleşim boyutlandırılmaz (uydurma cıvata sayısı yasak).
#
# ÖH D18 (kalem P15B2-09) — SÖZLEŞME ARTIK BURADA YAZILI DEĞİL, İTHAL.
# Aynı dört alan üç motor dosyasında üç kez yazılıydı ve eşitliği sınayan
# bekçi yoktu (ölçüm: docs/scofield/raw/OH/D18/hibrit/a1/once.json,
# P15B2_09 — kopya sayısı 3, ortak alan 3, bugün ayrışan 0). Tek tanım
# noktası birleşimi ÇÖZEN modüldedir (hrma/analysis/bolted_joint.py), yani
# değerleri kullanan yerle aynı yerde; motor dosyaları birbirini import
# etmez (mevcut doktrin), ortak çözümleyiciyi ise zaten import ediyorlar.
from hrma.analysis.bolted_joint import (  # noqa: E402
    closure_joint_warning,
    CLOSURE_JOINT_DEFAULTS as _BOLTED_JOINT_CLOSURE_DEFAULTS,
    CLOSURE_JOINT_MEMBER_MATERIAL_DEFAULT as _BOLTED_JOINT_MEMBER_MATERIAL,
)

CLOSURE_JOINT_DEFAULTS = dict(
    _BOLTED_JOINT_CLOSURE_DEFAULTS,
    # Üye malzemesi: hibritte henüz kullanıcı kanalı yok, beyanlı varsayılan
    # tek kaynaktan gelir (katı motor bunu bilerek kullanmaz — bkz. modül
    # notu ve D15/P2B2-12).
    member_material=_BOLTED_JOINT_MEMBER_MATERIAL,
)

# --- Yarı-1B lüle akışı bağlaması (hrma.flow) ------------------------------
# İstasyon dizisi yanıt boyutu tavanı (port_history/blowdown deseni).
NOZZLE_FLOW_MAX_POINTS = 120

# --- Chug atalet kapıları (F2b hibrit ayağı, parti 28 ikizi) ---------------
# Anahtar adları hibritin YAYIMLANMIŞ adlarıdır (feed_water_hammer bloğunun
# required_inputs listesi bu adları 2026-08-05'ten beri duyuruyor):
# feed_line_length_m + feed_line_inner_diameter_mm. Sıvı motorun aynı kanalı
# feed_line_diameter_mm adını taşır — AD AYRIŞMASI bilinçli olarak korunur
# (yayımlanmış sözleşme kırılmaz; birleştirme ayrı bir karar, bkz. defter).
# Bantlar sıvıdaki _override_val çağrılarıyla BİREBİR aynıdır
# (liquid_rocket_engine._feed_line_inertance_inputs: 0,05-50 m; 0,5-500 mm);
# çapraz eşitlik bekçisi tests/test_stability_hibrit_chug.py içindedir.
FEED_LINE_LENGTH_RANGE_M = (0.05, 50.0)
FEED_LINE_INNER_DIAMETER_RANGE_MM = (0.5, 500.0)


# ---------------------------------------------------------------------------
# TASARIM ÖZETİ DURUM SÖZLÜĞÜ (Faz 4B, bulgu B1/B2/A3)
#
# Aynı sözlük üç motor dosyasında da BİREBİR tanımlıdır (hybrid / liquid /
# solid). Çapraz import bilinçli olarak YAPILMAZ: katı ve sıvı motor, hibridin
# Cantera'ya kadar uzanan import zincirini çekmek zorunda kalmamalıdır. Üç
# dosyadaki değerlerin aynı kaldığı makinece denetlenir:
#   tests/test_faz4_motor_kapilari.py::test_durum_sozlugu_uc_motorda_ayni
#
# Kötüden iyiye sıra — aynı koşuda birden çok durum geçerliyse EN KÖTÜSÜ yazılır:
#   NOT_CONVERGED > UNVALIDATED_ESTIMATE > TARGET_NOT_MET
#   > ESTIMATED_WITH_DEFAULTS > CALCULATED > OPTIMIZED
#
# Anlamlar:
#   OPTIMIZED               gerçek bir eniyileme çağrıldı ve BAŞARIYLA döndü
#   CALCULATED              kullanıcı girdisinden deterministik çözüm; eniyileme
#                           çalışmadı ama uydurulan girdi de yok
#   ESTIMATED_WITH_DEFAULTS kritik bir girdi verilmedi, yerleşik varsayılanla
#                           dolduruldu (bkz. _defaults_used)
#   TARGET_NOT_MET          çözüm yakınsadı ama istenen tasarım hedefi
#                           (ör. yanma süresi) tutturulamadı
#   UNVALIDATED_ESTIMATE    bu girdi çifti için fizik modellenmiyor; sayılar
#                           yer tutucudur, mühendislik değeri yoktur
#   NOT_CONVERGED           sayısal çözüm yakınsamadı; sonuç kullanılamaz
#
# ÖLÇÜM (2 Ağustos 2026, HEAD a7ff1e7) — sözlüğün var oluş sebebi: hibrit motor
# itki/süre verilmeden koşturulduğunda _defaults_used listesi
# ['nozzle_material', 'thrust', 'burn_time'] doluyor, buna rağmen
# design_summary.status koşulsuz 'OPTIMIZED' yazıyordu ve liste sonuç
# JSON'unda HİÇ görünmüyordu (14 append, 0 okuma, 0 yayım).
# ---------------------------------------------------------------------------
DESIGN_STATUS_OPTIMIZED = 'OPTIMIZED'
DESIGN_STATUS_CALCULATED = 'CALCULATED'
DESIGN_STATUS_ESTIMATED_WITH_DEFAULTS = 'ESTIMATED_WITH_DEFAULTS'
DESIGN_STATUS_TARGET_NOT_MET = 'TARGET_NOT_MET'
DESIGN_STATUS_UNVALIDATED_ESTIMATE = 'UNVALIDATED_ESTIMATE'
DESIGN_STATUS_NOT_CONVERGED = 'NOT_CONVERGED'

DESIGN_STATUS_SEVERITY = {
    DESIGN_STATUS_OPTIMIZED: 0,
    DESIGN_STATUS_CALCULATED: 1,
    DESIGN_STATUS_ESTIMATED_WITH_DEFAULTS: 2,
    DESIGN_STATUS_TARGET_NOT_MET: 3,
    DESIGN_STATUS_UNVALIDATED_ESTIMATE: 4,
    DESIGN_STATUS_NOT_CONVERGED: 5,
}


def _worst_design_status(*statuses):
    """Verilen durumların EN KÖTÜSÜNÜ döndürür.

    Bilinmeyen bir etiket gelirse en kötü kabul edilir: sözlüğe yeni bir durum
    eklenip sıralamaya yazılmadığında sonuç iyimser tarafa kayamaz.
    """
    en_kotu = DESIGN_STATUS_OPTIMIZED
    bilinmeyen = len(DESIGN_STATUS_SEVERITY)
    for durum in statuses:
        if durum is None:
            continue
        if (DESIGN_STATUS_SEVERITY.get(durum, bilinmeyen)
                > DESIGN_STATUS_SEVERITY.get(en_kotu, bilinmeyen)):
            en_kotu = durum
    return en_kotu


def _w(code: str, severity: str = "warning", **params) -> Dict:
    """i18n uyarısı: dile bağlı sabit metin YERİNE yapısal kayıt.

    Sözleşme solid_rocket_engine.py::_w ile BİREBİR aynıdır:
    ``{"code", "params", "severity"}``, severity ∈ {critical, warning, info}.
    Kod adlandırması: ``warn.hybrid.<slug>``.

    v2.6.2 GEREKÇE (Codex denetim bulgusu): hibrit motorda kullanıcıya uyarı
    ULAŞTIRAN KANAL YOKTU — her uyarı ``warnings.warn`` ile sunucu konsoluna
    gidiyordu. Enjektör modülü çöküp basit Bernoulli hesabına düşse bile
    kullanıcı bunu göremiyordu. Artık tüm uyarılar sonuç sözlüğündeki
    ``warnings`` listesine de konur (katı/sıvı motorlarla aynı sözleşme).

    ÖH D32 fix-35d: parametreler JSON'un KENDİ tipleriyle yayımlanır
    (:func:`hrma.engines.warning_records.json_native_params`). Demet JSON'da
    yoktur; gövde gidiş-dönüşte liste olarak geri geldiği için yayımlanan
    kayıt ile istemcinin okuduğu kayıt AYNI NESNE DEĞİLDİ (ölçüldü,
    ``docs/scofield/raw/OH/D32/fix35/d/hibrit_once.json``). Sayı, alan adı
    ve alan sayısı DEĞİŞMEZ — yalnız kap tipi indirgenir.
    """
    return {"code": code, "params": _json_yerli_params(params),
            "severity": severity}


def tank_pressure_not_used_warning(tank_pressure_bar, injector_design_block):
    """İstekteki ``tank_pressure`` kullanılan besleme basıncından sapıyorsa uyarı.

    ÖH D37 A2 hibrit · 7. tur YB-04 (ana model kararı, karar dosyası §28-25;
    Astra danışması 4). ÖLÇÜLDÜ (rapor YB-04): kendinden basınçlı N₂O
    kipinde enjektör devresi P₁ = P_sat(T_tank) alır; isteğin
    ``tank_pressure`` alanı devreye GİRMEZ (50 → 80 bar: devre, plaka, ΔP,
    chug bit-aynı). Kullanıcı 80 bar senaryosunu hesapladığını sanmasın diye
    değer P_sat'tan ``TANK_PRESSURE_PSAT_REL_TOL``dan fazla saparsa adlı
    uyarı (``warn.hybrid.tank_pressure_not_used``) döner; istek REDDEDİLMEZ
    (kayıtlı projeler ve form alanı gönderiyor; geriye uyum). Beyan
    ``injector_design.feed_pressure_basis`` yerinde kalır.

    Yalnız ``feed_pressure_source`` ``FEED_PRESSURE_SOURCE_N2O_SAT`` iken
    ölçülür: o kipte fiziksel tank basıncı doyma basıncıdır ve kıyas
    anlamlıdır. Değer sonlu pozitif sayı değilse, blok yoksa ya da başka
    kipteyse ``None`` döner — uyarı uydurulmaz. Uyarıyı /calculate yanıtının
    motor uyarı kanalına uç katmanı ekler (motor bu alanı almaz).
    """
    if not isinstance(injector_design_block, dict) or (
            injector_design_block.get('feed_pressure_source')
            != FEED_PRESSURE_SOURCE_N2O_SAT):
        return None
    try:
        p_tank = float(tank_pressure_bar)
        p_sat = float(injector_design_block.get('feed_pressure_bar'))
    except (TypeError, ValueError):
        return None
    if not (np.isfinite(p_tank) and np.isfinite(p_sat)
            and p_tank > 0.0 and p_sat > 0.0):
        return None
    sapma = (p_tank - p_sat) / p_sat
    if abs(sapma) <= TANK_PRESSURE_PSAT_REL_TOL:
        return None
    return _w('warn.hybrid.tank_pressure_not_used', 'warning',
              tank_pressure_bar=round(p_tank, 3),
              feed_pressure_bar=round(p_sat, 3),
              deviation_pct=round(sapma * 100.0, 1),
              tol_pct=int(round(TANK_PRESSURE_PSAT_REL_TOL * 100)))


# Uyarı kaydının TEKİLLİK anahtarı — TANIM BURADA DEĞİL (ÖH D30/OH-Z3-04).
# Eski docstring "sözleşme solid_rocket_engine.py::_warning_identity ile
# BİREBİR aynıdır (iki motor dosyası birbirini ithal etmez)" diyordu; iki
# kopyanın eşitliği yorumla korunuyordu, kodla değil. İki motor da artık
# tek tanım noktasını (``hrma.engines.warning_records``) ithal eder — o
# modül hiçbir motoru ithal etmediği için döngüsel bağımlılık doğmaz.
from hrma.engines.warning_records import (  # noqa: E402
    json_native_params as _json_yerli_params,
    warning_identity as _warning_identity)


def _critical_thermal_verdicts(*blocks):
    """Termal blokların ürettiği ``severity: critical`` hükümlerin listesi.

    NEDEN VAR (ÖH P16S1-07): motor katmanı ``severity: critical`` termal
    hükümler üretiyor, iki dile de çevrilmiş durumdalar, ama hiçbiri
    kullanıcıya ULAŞMIYORDU. Ölçüldü (5 kN hibrit, VARSAYILAN girdiler):
    ``heat_transfer_analysis`` içinde ``warn.thermal.wall_exceeds_melting``
    (T_wall 3283 K ⟷ steel_4130 erime 1705 K) ve
    ``warn.thermal.wall_pinned_adiabatic`` kritikleri duruyor; alüminyum lüle
    seçilirse buna ``warn.hybrid.nozzle_material_over_temp`` ekleniyor. Üst
    düzey ``warnings`` listesinde ise SIFIR kritik vardı — ekran katmanı
    (``app.js`` ``displayWarnings``) yalnız o listeyi okur.

    İşlev hükmü ÜRETMEZ, YENİDEN YAZMAZ, ÖZETLEMEZ: bloklardan gelen kaydın
    ta kendisini (kod + parametre + ciddiyet) taşır. Kapsam bilinçli olarak
    ``critical`` ile sınırlıdır; daha düşük ciddiyetteki termal notlar kendi
    bloklarında kalır (tüketicileri ilgili panellerdir).
    """
    found, seen = [], set()

    def _gez(node, depth=0):
        if depth > 3 or not isinstance(node, dict):
            return
        for record in (node.get('warnings') or []):
            if isinstance(record, dict):
                critical = str(record.get('severity', '')).lower() == 'critical'
            elif isinstance(record, str):
                critical = record.strip().upper().startswith('CRITICAL')
            else:
                continue
            if not critical:
                continue
            key = _warning_identity(record)
            if key in seen:
                continue
            seen.add(key)
            found.append(record)
        for value in node.values():
            if isinstance(value, dict):
                _gez(value, depth + 1)

    for block in blocks:
        _gez(block)
    return found


# Regresyon katsayısı tablosunun (hrma/data/propellant_database.py ->
# HYBRID_REGRESSION_COEFFICIENTS) her satırının HANGİ OKSİTLEYİCİ ile
# ölçüldüğü. Sayısal değil, kaynak/kapsam meta verisidir; o dosyadaki atıf
# yorumlarından birebir okunur:
#   htpb    -> N2O  (Doran et al., AIAA 2007-5352); oksijenle yanan HTPB'nin
#              ayrı çifti var: propellant_database.hybrid_regression_pair
#   abs     -> N2O  (Whitmore & Peterson, JPP 29(3) 2013)
#   paraffin-> GOX  (Karabeyoglu et al., JPP 20(6) 2004 SP-1a;
#                    Zilliac & Karabeyoglu AIAA 2006-4504 Tablo 2)
#   pe      -> O2   (HDPE/O2, Zilliac & Karabeyoglu Tablo 2)
#   pmma    -> O2   (Greiner & Frederick verisi, aynı tablo)
# v2.6.2 fizik denetimi bulgusu F020: kod bugüne dek oksitleyiciyi HİÇ
# kullanmıyordu; N2O katsayılarını LOX/GOX motorlarına sessizce uyguluyordu.
# Hibrit regresyon oksitleyiciye kuvvetle bağlıdır (alev sıcaklığı, blowing
# parametresi ve radyasyon payı farklıdır; HTPB/GOX ile HTPB/N2O arasında a
# tipik olarak 2 kata varan fark gösterir) — Sutton & Biblarz 9. baskı Böl. 16;
# Chiaverini & Kuo, AIAA Progress Vol. 218 (2007).
REGRESSION_COEFF_OXIDIZER_BASIS = {
    'htpb': 'n2o',
    'abs': 'n2o',
    'paraffin': 'gox',
    'pe': 'o2',
    'pmma': 'o2',
}

# Aynı tabloda "yayınlanmış, hakemli bir korelasyon bulunamadı" notuyla
# DOĞRULANMAMIŞ olarak korunan yakıtlar. Tasarım için kullanılmamalıdır;
# kullanıcı bunu görmeliydi ama hiçbir yerde söylenmiyordu (F020 eki).
UNVALIDATED_REGRESSION_FUELS = ('pla', 'carbon', 'aluminum', 'al2o3')

# HTPB katsayısının doğrulama veritabanına karşı ÖLÇÜLEN sapması.
#
# 3.1.0 (karar K1): katsayı 0,132·G^0,555'ten 0,417·G^0,347'ye düzeltildi
# (mm/s, g/cm²·s). Eski çift bu kayıtlarda ortalama −%47,6 düşük öngörüyordu
# (F019'un −%39,5 / %46,6'sı toplam akı kapanışıyla ölçülmüştü ve 43 kayıtlık
# havuzu yeniden kurulamadı). Yeni sayılar
# ``tools/hibrit_dogruluk/yasa_sinavi.py`` ile, kayıtların BİLDİRDİĞİ Ḡ_ox
# üzerinden, saf HTPB/N₂O kayıtlarının hepsinde ölçülür (Rezaei 29 +
# Carmicino 16 = 45 nokta; metal/karbon katkılı 9 kayıt dışarıda) ve
# ``tests/test_v310_htpb_baglama.py`` onları her koşuda yeniden hesaplar.
# Yanlılık ORTALAMA hatadır, medyan değildir.
#
# YÖN: artı = gerileme FAZLA öngörülür. Yakıt debisi fazla sanılır, yakıt
# bloğu kısa boyutlandırılır; motor tasarımdan yüksek O/F ile çalışır.
HTPB_COEFF_DB_BIAS_PCT = 6.1
HTPB_COEFF_DB_MEDAPE_PCT = 6.2

# ---------------------------------------------------------------------------
# ÖH D31 / OH-B1-05 — TEK YANLILIK SAYISI TEK BAŞINA YAYIMLANMAZ
# ---------------------------------------------------------------------------
# ÖLÇÜLDÜ (D31 hibrit a1 ``once.json`` K3): uyarı yalnız iki alan taşıyordu
# (``bias_pct=-39,5``, ``medape_pct=46,6``) ve bu tek sayı, BAĞIMSIZ ölçümün
# kampanya gövdesinin DIŞINDA duruyordu — en hafif kampanya −%41,8, yani
# 2,3 puanlık uzlaştırılmamış bir fark. Kullanıcı tek bir sayı görüyor ve
# onu kesinmiş sanıyordu: kazanılmamış bir kesinlik iddiası.
#
# Onarım katsayıya DOKUNMAZ (o bir fizik/veri kararıdır ve kaynak eşleşmesi
# yoktur; aşağıdaki nota bak). Onarım, kazanılmamış kesinlik iddiasını
# KALDIRIR: ürün kendi 43 kayıtlı ölçümünü yayımlarken bağımsız ölçümün ÜÇ
# HTPB/N₂O kampanyasını da ADIYLA ve uzlaşmadığını SÖYLEYEREK yayımlar.
#
# KAYNAK: docs/arastirma/fizik/A3-hibrit-regresyon.md (2026-08-22),
#   :187-192 kampanya bazında HRMA yanlılığı,
#   :288-293 46 noktalı havuz (üç kampanya, saf HTPB, anomali bayraklı ve
#            metal/karbon yüklü grainler hariç).
# 3.1.0: aynı kampanyalar ve aynı ayıklama, yeni katalog çiftiyle yeniden
# ölçüldü (``tools/hibrit_dogruluk/yasa_sinavi.py``); yukarıdaki satırlar eski
# çiftin sayılarıdır. Burada yeni bir fit yapılmadı.
#
# ASTRA UYARISI (14 Eylül 2026) — BU SAYILAR KATSAYIYI DEĞİŞTİRMEZ:
# A3'ün aynı tablosundaki Zilliac & Karabeyoglu 2006 Tablo 2 satırları
# OKSİJEN (GOX/LOX) deneyleridir; HTPB/N₂O katsayısını (Doran et al., AIAA
# 2007-5352) tek başına ÇÜRÜTEMEZ. Oksitleyici eşleşmediği için o satırlar
# bu beyanda KULLANILMAZ ve hiçbir yerde "doğrulandı" denmez. Yayımlanan üç
# kampanyanın üçü de HTPB/N₂O'dur.
#: Bağımsız (ürün kodundan bağımsız) HTPB/N₂O kampanyaları — A3:187-192.
HTPB_INDEPENDENT_CAMPAIGNS = (
    {'campaign': 'Rezaei 2018', 'oxidizer': 'n2o', 'points': 29,
     'bias_pct': 5.1, 'medape_pct': 5.9},
    {'campaign': 'Carmicino 2013', 'oxidizer': 'n2o', 'points': 16,
     'bias_pct': 8.0, 'medape_pct': 9.1},
    {'campaign': 'Heydari 2017', 'oxidizer': 'n2o', 'points': 1,
     'bias_pct': 18.7, 'medape_pct': None},
)
#: Üç kampanyanın GÖVDESİ (en hafif ... en ağır) — A3:187-192.
HTPB_INDEPENDENT_CAMPAIGN_BIAS_BAND_PCT = (5.1, 18.7)
#: 46 noktalı birleşik havuz — A3:288-293.
HTPB_INDEPENDENT_POOL_POINTS = 46
HTPB_INDEPENDENT_POOL_BIAS_PCT = 6.4
HTPB_INDEPENDENT_POOL_MEDAPE_PCT = 6.3
#: Ürünün KENDİ ölçümünün havuzu (carmicino2013 + rezaei2018, saf HTPB).
HTPB_OWN_POOL_POINTS = 45
#: Tek tek ateşlemelerin hata aralığı (46 nokta): kampanya ortalaması küçük
#: diye tek motorun hatası küçük sanılmasın.
HTPB_INDEPENDENT_TEST_ERROR_RANGE_PCT = (-20.4, 41.8)
#: Yanlılık bu sınırı aşarsa bildirim UYARI, altındaysa BİLGİ olur. Sınır yeni
#: bir sayı değildir: belirsizlik modelinin gerileme çarpanına verdiği 1σ'dır
#: (kaynakları ``DEFAULT_UQ_MODELS['hybrid']['regression_lambda']``te).
HTPB_BIAS_WARNING_LIMIT_PCT = 100.0 * float(
    DEFAULT_UQ_MODELS['hybrid']['regression_lambda'].sigma)
#: Yayımlanan yanlılık gövdesinin OKSİTLEYİCİ ZARFI — elle yazılmaz,
#: kampanya kayıtlarından TÜRETİLİR (doktrin 4). Kampanya listesine başka
#: oksitleyicili bir satır eklenirse zarf kendiliğinde büyür.
#:
#: ÖH D32 / OH-B1-05 — ASTRA KAYNAK EŞLEŞMESİ ŞARTININ ÜRÜN AYAĞI.
#: ÖLÇÜLDÜ (D32 hibrit a1 ``once.json`` C, taban ``dd1dcddc``): uyarı
#: ``oxidizer_type`` ne olursa olsun AYNI gövdeyle ateşleniyordu —
#:     n2o  -> bias_var=True   (kampanyalar n2o, EŞLEŞİYOR)
#:     lox  -> bias_var=True   (kampanyalar n2o, EŞLEŞMİYOR)
#:     h2o2 -> bias_var=True   (kampanyalar n2o, EŞLEŞMİYOR)
#: Yani N₂O ile ÖLÇÜLMÜŞ bir yanlılık bandı, LOX/H₂O₂ koşusunda da o koşuya
#: aitmiş gibi yayımlanıyordu. Yukarıdaki ASTRA UYARISI bunu ZATEN yasaklıyor
#: ("oksitleyici eşleşmediği için ... KULLANILMAZ"), fakat kural yalnız
#: yorumda duruyordu, kodda kapısı yoktu. Katsayıya DOKUNULMAZ ve bant
#: DEĞİŞMEZ; eklenen tek şey, bandın hangi zarfta ölçüldüğünün ve bu koşunun
#: o zarfın İÇİNDE olup olmadığının makine-okur SÖYLENMESİDİR.
HTPB_INDEPENDENT_CAMPAIGN_OXIDIZERS = tuple(sorted(
    {k['oxidizer'] for k in HTPB_INDEPENDENT_CAMPAIGNS}))
#: Yanlılık sayılarının BU KOŞUYA neden tam uymadığı — açık kalan gerekçeler.
#:
#: ÖH D33-3 / OH-D33-46: gerekçe nesir değil ``{code, params, severity}``
#: kaydıdır (dil JS'in işidir); band
#: ``propellant_database.HYBRID_GOX_FIT_UNDER_GTOTAL_LIFT_PCT``ten okunur.
#:
#: 3.1.0 — HAVUZ GEREKÇESİ KALKTI, ÇÜNKÜ İKİ ÖLÇÜM UZLAŞTI. Eski kayıt "43
#: ürün noktası ⟷ 46 bağımsız nokta, uzlaşmadı" diyordu (−%39,5 ⟷ −%47,6).
#: Aynı yasa ve aynı akı tanımıyla (bildirilen Ḡ_ox) ölçülünce iki havuz
#: yalnız Heydari 2017'nin tek noktasıyla ayrılıyor: 45 nokta +%6,1, 46 nokta
#: +%6,4 (bekçi: tests/test_v310_htpb_baglama.py). Açık kalan tek gerekçe,
#: G_ox uyarlamasının toplam akı kipinde kullanılmasıdır.
HTPB_BIAS_UNRECONCILED_REASONS = (
    {'code': 'warn.hybrid.htpb_bias_unreconciled_flux_closure',
     'severity': 'info',
     'params': {'lift_low_pct': HYBRID_GOX_FIT_UNDER_GTOTAL_LIFT_PCT[0],
                'lift_high_pct': HYBRID_GOX_FIT_UNDER_GTOTAL_LIFT_PCT[1],
                'source': 'propellant_database.py'}},
)


def htpb_bias_unreconciled_reasons(flux_mode):
    """Bu koşu için GEÇERLİ uzlaşmama gerekçeleri (V306/HİBRİT-ÇAPRAZ-2 ek tur).

    ÖLÇÜLDÜ (``docs/scofield/raw/OH/V306/hibrit-capraz-2/olcum/
    kp2_aki_tabani.json``): ürün yolu ``regression_flux_mode = 'ox'``
    (``regression_analysis.DEFAULT_FLUX_MODE``, F018). Akı kapanışı gerekçesi
    ("G_ox ile uyarlanmış katsayı G_total kapanışında, regresyon %10-18
    yükselir") koşulsuz basılıyordu; G_ox yolunda bu iddia yanlıştır. Gerekçe
    yalnız koşu GERÇEKTEN toplam akı kipindeyse (``flux_mode == 'total'``)
    yayımlanır.
    """
    aki_kodu = 'warn.hybrid.htpb_bias_unreconciled_flux_closure'
    return tuple(g for g in HTPB_BIAS_UNRECONCILED_REASONS
                 if g['code'] != aki_kodu or flux_mode == 'total')


def htpb_bias_severity(scope_match, open_reasons=()):
    """Yanlılık bildiriminin önemi: ``info`` ya da ``warning``.

    BİLGİ yalnız üç koşul birlikte sağlanınca: koşunun oksitleyicisi
    kampanyaların zarfında, açık gerekçe yok, iki havuzun yanlılığı belirsizlik
    modelinin 1σ'sı içinde. Bildirim hiçbir durumda SUSMAZ: tek ateşleme
    −%20…+%42 sapabiliyor ve çiftin asıl makalesi okunmadı.
    """
    buyuk = max(abs(HTPB_COEFF_DB_BIAS_PCT), abs(HTPB_INDEPENDENT_POOL_BIAS_PCT))
    return ('info' if scope_match and not open_reasons
            and buyuk <= HTPB_BIAS_WARNING_LIMIT_PCT else 'warning')


def _cift_eslesiyor(a, n, cift):
    """(a, n) verilen çiftle katalog toleransında aynı mı?"""
    return bool(
        np.isclose(float(a), float(cift['a']),
                   rtol=REGRESSION_COEFF_CATALOG_MATCH_RTOL)
        and np.isclose(float(n), float(cift['n']),
                       rtol=REGRESSION_COEFF_CATALOG_MATCH_RTOL))


#: ÖH D33-3 / OH-D33-46 — KAMPANYA SATIRLARI EKRANDA HAM JSON'DU.
#: ÖLÇÜLDÜ (aynı koşu): ``independent_campaigns`` ekrana
#: ``{"campaign":"Rezaei 2018","oxidizer":"n2o","points":29,...}`` diye
#: basılıyordu — hem TR hem EN arayüzde. Sebep mekanik: ``warnToText``
#: ``code`` TAŞIMAYAN bir sözlüğü ``JSON.stringify`` ile yazıya döküyor.
#: Kayıtlar artık kodlarını taşıyor, yani okunur bir cümleye çevriliyorlar.
#:
#: DÜZ ALANLAR YERİNDE KALIR: ``campaign`` / ``oxidizer`` / ``points`` /
#: ``bias_pct`` / ``medape_pct`` makine tüketicilerinin (PDF eki, ``app.py``
#: JSON yükü, ``tests/test_d31_hibrit_a1.py``) okuduğu sözleşmedir ve
#: DEĞİŞMEZ; eklenen tek şey aynı satırın ÇEVRİLEBİLİR kabıdır. ``params``
#: aynı beş alanın kopyası değil, aynı sözlükten TÜRETİLİR — iki yerde iki
#: ayrı sayı tutulmaz.
#:
#: ``medape_pct`` yayımlamayan kampanya (Heydari 2017, tek nokta) AYRI bir
#: kod alır: "medyan mutlak hata %None" basmaktansa "bildirilmedi" demek
#: fail-closed davranıştır ve o alan params'a hiç konmaz.
HTPB_CAMPAIGN_ENTRY_CODE = 'warn.hybrid.htpb_campaign_entry'
HTPB_CAMPAIGN_ENTRY_CODE_NO_MEDAPE = 'warn.hybrid.htpb_campaign_entry_no_medape'


def _htpb_kampanya_kaydi(kampanya):
    """Kampanya satırını HEM makine alanlarıyla HEM çeviri kaydıyla verir."""
    params = {ad: deger for ad, deger in kampanya.items() if deger is not None}
    kod = (HTPB_CAMPAIGN_ENTRY_CODE if kampanya.get('medape_pct') is not None
           else HTPB_CAMPAIGN_ENTRY_CODE_NO_MEDAPE)
    return dict(kampanya, code=kod, severity='info', params=params)


#: Yayımlanan kampanya gövdesi — TÜRETİLİR, elle yazılmaz (doktrin 4).
HTPB_INDEPENDENT_CAMPAIGN_RECORDS = tuple(
    _htpb_kampanya_kaydi(k) for k in HTPB_INDEPENDENT_CAMPAIGNS)

#: Uyarı yükündeki İKİLİ (bool) alanların arayüzdeki SÖZCÜK karşılıkları.
#:
#: ÖH D33-3 / OH-D33-46. ÖLÇÜLDÜ: Türkçe panelde "uzlaştırıldı mı: false" ve
#: "zarf eşleşmesi: true" yazıyordu — ham JSON ikilisi, iki dilde de
#: kullanıcıya basılamaz. Çeviri ``i18n_common.js``teki ``I18N.tf``
#: sarmalayıcısında yapılır (dil JS'in işidir), fakat HANGİ anahtarların
#: kullanılacağı burada yazılıdır: ikili alanı YAYIMLAYAN taraf burasıdır ve
#: ``tests/test_i18n_common.py`` kullanım taraması sözlük dosyalarının
#: DIŞINI tarar — anahtar yalnız sözlükte kalsaydı "ölü çeviri" sayılırdı.
#: Bekçisi: ``tests/test_d33_htpb_beyani.py``.
#:
#: Bu modülün üç uyarısı ikili alan yayımlar: ``htpb_coeff_bias``
#: (``reconciled``, ``campaign_scope_match``), ``cooling_channels_assumed``
#: (``geometry_modelled``), ``regression_coeff_borrowed``
#: (``independent_fit``).
WARNING_BOOL_I18N_KEYS = {True: 'common.bool.true', False: 'common.bool.false'}

# --- GRAIN DIŞ ZARFI ⟷ YANMA SONU PORTLARI (v3.0.1, kulvar P, Ayberk tur 1) ---
# Ayberk: "End of burn port neden yanma odası çapına eşit olmuyor da daha
# önce bitiyor?"
#
# ÖLÇÜLDÜ (docs/scofield/raw/OH/V301/ayberk1/port-kamara/once.json): kamara
# çapı verilmeyince ``D_ch = 1,5·√N·D_port_son`` uygulanıyordu ve 1,5
# katsayısının KAYNAĞI YOKTU. Varsayılan hibritte (1 kN, 10 s, Pc 20 bar,
# O/F 2,5, HTPB/N2O) D_port_son 53,76 mm iken kamara 80,64 mm çıkıyor,
# yüklenen 5,579 kg yakıtın yalnız 1,579 kg'ı yanıyordu: yakıtın %71,7'si
# ölü ağırlık olarak uçuyordu. √N terimi yalnız toplam port ALANINI korur,
# N portu bir zarfa SIĞDIRMAZ (geometrik özdeşlik; çember içine çember
# yerleşimi değildir). Kullanıcı kamara çapı verdiğinde ise başka bir
# kaynaksız oran (port <= 0,8·D_ch/√N) yanmayı kırpıyordu.
#
# YENİ KURAL (ana model kararı; Astra danışması):
#   N = 1 :  D_grain_dış = D_port_son + 2·t_artık
#   N >= 2:  D_grain_dış = D_port_son·(1 + 1/sin(π/N)) + 2·t_artık
# N >= 2 tek halka dizilimidir: N son port birbirine ve dış cidara teğettir
# (merkezler R = D_port_son/(2·sin(π/N)) çemberinde). Bu bir geometrik
# özdeşliktir; N = 2..6 için tek halka en sıkı dizilimdir, N >= 7'de geçerli
# ama en sıkı değildir (örnek: N = 7'de merkez port + 6'lı halka 3,0·D verir,
# tek halka 3,305·D). Portlar arası ara bölgelerde yakıt KALIR — çok portta
# artık yakıt doğaldır ve gerçek alanlardan hesaplanıp yayımlanır.
#
# DAYANAK (birincil metinde doğrulandı, yerel PDF + pdftotext, 19 Eki 2026):
#   Karabeyoglu, Cantwell & Zilliac, "Development of Scalable Space-Time
#   Averaged Regression Rate Expressions for Hybrid Rockets", JPP 23(4) 2007,
#   doi 10.2514/1.19226, §VI.B "Discussion of Results", s. 745: "each burn
#   time corresponds to a different motor with the grain outside diameter
#   (or motor case inside diameter) matched to the port diameter at the exit
#   plane"; aynı paragraf tek dairesel portun artık yakıt kesrinin "much
#   smaller ... compared with a multiport system" olduğunu söyler.
#   Sutton & Biblarz 9. baskı s. 610 (Böl. 16, dairesel portlu büyük hibrit
#   örneği): sliver kesri "1 minus fuel consumed divided by fuel loaded"
#   (HRMA'nın ``fuel_sliver_fraction`` tanımı) ~%30; "some web must be
#   designed to remain between ports at the end of the burn" — artık et
#   gerçek bir tasarım payıdır, bu yüzden isteğe bağlı GİRDİDİR.
#
# t_artık VARSAYILANI 0 BİR İDEALİZASYONDUR (HRMA seçimi — literatürde evrensel
# bir hibrit artık et değeri yok): nominal artık yakıt sıfır; ısıl koruma
# (astar/yalıtım) ve regresyon belirsizliği DAHİL DEĞİL. "Korumasız gövdeye
# kadar yak" izni değildir. HRMA portu eksenel olarak düzgün (uzay-ortalamalı
# regresyon) modeller; yerel port büyümesi arka uçta ortalamayı aşabilir
# (aynı makale Şekil 10-11) — artık et bu pay içindir.
#
# Kamara iç çapı = grain dış çapı; astar/yalıtım bu zarfta MODELLENMEZ.
# TEK TANIM YERİ (CLAUDE.md kural 11): otomatik boyutlandırma, kullanıcı
# kamara çapının sığma kapısı ve yayımlanan künye aşağıdaki üç fonksiyondan
# beslenir.
GRAIN_RESIDUAL_WEB_DEFAULT_MM = 0.0

#: Yayımlanan künyenin kaynak cümlesi (kullanıcıya dönük: İngilizce).
GRAIN_SIZING_RULE_BASIS = (
    'grain outer diameter = final port envelope. Single port: '
    'D_grain_outer = D_port_final + 2*t_residual (Karabeyoglu, Cantwell & '
    'Zilliac, JPP 23(4) 2007, doi 10.2514/1.19226, Sec. VI.B p. 745: "the '
    'grain outside diameter (or motor case inside diameter) matched to the '
    'port diameter at the exit plane"). N >= 2 ports: single ring, the N '
    'final ports tangent to each other and to the outer wall, '
    'D_grain_outer = D_port_final*(1 + 1/sin(pi/N)) + 2*t_residual '
    '(geometric identity; the densest layout for N = 2..6, valid but not '
    'the densest for N >= 7). Fuel left between the ports is real residual '
    'fuel (Sutton & Biblarz 9th ed. p. 610). The port is modelled as '
    'axially uniform (space-averaged regression); local growth near the aft '
    'end can exceed it (Karabeyoglu et al., Figs. 10-11). Chamber inner '
    'diameter = grain outer diameter; liner/insulation is NOT modelled in '
    'this envelope.')

#: t_artık = 0 olduğunda künyeye giren idealizasyon beyanı.
GRAIN_ZERO_RESIDUAL_WEB_DECLARATION = (
    'zero nominal residual fuel; thermal protection and regression '
    'uncertainty not included. This is an idealised sizing default, not '
    'permission to burn against an unprotected case: supply '
    'residual_web_thickness (mm) to keep a residual web.')

#: Kaldırılan kuralın adı — künyede tarihçe olarak yayımlanır.
GRAIN_SUPERSEDED_RULE = (
    'D_ch = 1.5*sqrt(N)*D_port_final (no source; removed in v3.0.1) and, '
    'with a user chamber diameter, port <= 0.8*D_ch/sqrt(N) burn clipping '
    '(no source; replaced by the envelope fit gate in v3.0.1)')


class GrainEnvelopeError(ValueError):
    """Grain dış zarfı (kullanıcı kamara çapı / artık et) reddi.

    ``ValueError`` alt sınıfıdır: üst katman onu İSTEMCİ reddi sayar.
    ``invalid_fields`` yapılı künyedir (uç onu 422 gövdesine aynen koyar);
    ``field``/``reason`` genel hata dalının kopyaladığı künyelerdir.
    """

    def __init__(self, message, invalid_fields):
        super().__init__(message)
        self.invalid_fields = list(invalid_fields)
        ilk = self.invalid_fields[0] if self.invalid_fields else {}
        self.field = ilk.get('field')
        self.reason = ilk.get('reason')


def grain_port_layout_factor(port_count):
    """k(N): son port çapı başına grain dış çapı (artık et hariç).

    N = 1 tek merkezi port: k = 1. N >= 2 tek halka, son portlar birbirine
    ve dış cidara teğet: k = 1 + 1/sin(π/N) (N = 2 -> 2, N = 3 -> 2,1547,
    N = 4 -> 2,4142, N = 6 -> 3). Geometrik özdeşlik; künye
    ``GRAIN_SIZING_RULE_BASIS``.
    """
    n = int(port_count)
    if n < 1:
        raise ValueError(f'port_count must be a positive integer, given {n}')
    if n == 1:
        return 1.0
    return 1.0 + 1.0 / float(np.sin(np.pi / n))


def grain_outer_diameter_for_ports_m(port_diameter_final_m, port_count,
                                     residual_web_m):
    """Yanma sonu portlarını saran en küçük grain dış çapı [m]."""
    return (grain_port_layout_factor(port_count) * float(port_diameter_final_m)
            + 2.0 * float(residual_web_m))


def max_port_diameter_in_envelope_m(grain_outer_diameter_m, port_count,
                                    residual_web_m):
    """Verilen grain dış zarfına sığan en büyük (tek) port çapı [m]."""
    return ((float(grain_outer_diameter_m) - 2.0 * float(residual_web_m))
            / grain_port_layout_factor(port_count))


def residual_web_upper_bound_mm():
    """Artık et üst sınırı [mm] — YENİ EŞİK DEĞİL.

    Grain dış çapı kamara çapıdır ve 2·t_artık o çapın içinde kalmak
    zorundadır; kamara çapının tek kanonik bandı
    ``CANONICAL_LIMITS['chamber_diameter']`` (üst uç 5,0 m). Sınır o bandın
    yarısıdır (``bolted_joint.seal_diameter_max_mm`` ile aynı desen: sayı
    deponun kendi tablosundan okunur, burada yazılmaz).
    """
    from hrma.validation.motor_validation import CANONICAL_LIMITS
    return float(CANONICAL_LIMITS['chamber_diameter']['max']) * 1e3 / 2.0


def resolve_residual_web_input(raw, field='residual_web_thickness'):
    """İsteğe bağlı artık et girdisini (mm) çözer: (t_artık [m], kaynak).

    ``None`` / boş dize -> VERİLMEDİ: ``GRAIN_RESIDUAL_WEB_DEFAULT_MM``
    (idealizasyon, kaynak ``'default_zero_idealisation'``). Verildiyse JSON
    sayısı olmalı (``bool``, dize, liste, sözlük reddedilir —
    ``input_guard.is_json_number`` kanonu), sonlu, >= 0 ve
    ``residual_web_upper_bound_mm()`` altında. Sessiz kırpma, sessiz yedek
    YOK: aykırı değer ``GrainEnvelopeError`` ile ADIYLA reddedilir.
    """
    if raw is None or (isinstance(raw, str) and raw.strip() == ''):
        return GRAIN_RESIDUAL_WEB_DEFAULT_MM / 1e3, 'default_zero_idealisation'
    ust = residual_web_upper_bound_mm()
    kunye = {'field': field, 'unit': 'mm',
             'accepted_range': [0.0, ust],
             'submitted': (raw if input_guard.is_json_number(raw)
                           and np.isfinite(float(raw))
                           else str(raw)[:80])}
    if not input_guard.is_json_number(raw):
        kunye['reason'] = 'not_a_json_number'
    elif not np.isfinite(float(raw)):
        kunye['reason'] = 'not_finite'
    elif float(raw) < 0.0:
        kunye['reason'] = 'negative'
    elif float(raw) >= ust:
        kunye['reason'] = 'above_chamber_diameter_band'
    else:
        return float(raw) / 1e3, 'user_input'
    raise GrainEnvelopeError(
        f"'{field}' must be a finite number of millimetres, at least 0 and "
        f'below {ust:g} mm (half of the chamber diameter band); given '
        f'{kunye["submitted"]!r} ({kunye["reason"]}). It is the fuel web '
        'kept between the final ports and the grain outer surface; no value '
        'was assumed in its place.', [kunye])

#: FIRLATMA SAHASI GİRDİ BANTLARI (D15/P1B2-06). TEK TANIM YERİ
#: (CLAUDE.md kural 11): ``_launch_site_block`` kapısı yalnız buradan okur.
#:
#: Rakım [m]: bir fırlatma sahası Dünya'nın KATI YÜZEYİNDE durur. Alt uç
#: kara üzerindeki en alçak nokta olan Lut Gölü kıyısıdır (≈ −430 m,
#: yuvarlanarak −500 m); üst uç en yüksek zirvenin (8849 m) üstüdür.
#: Bandın dışı bir saha değil, bir girdi hatasıdır: ölçüldü (a3/once.json
#: B2_06) −100 km rakım ortam basıncını 50,1 MPa'ya çıkarıp itkiyi
#: −175 193,63 N yapıyordu.
#: ÖH D19 / P4B3-18 — TEK KAYNAK: aynı bant artık saha fiziğinin sahibi
#: olan ``hrma.analysis.launch_site``ta tanımlıdır ve ``resolve_launch_site``
#: kullanıcının verdiği ``elevation_m``i o bantla reddeder. Burada yalnız
#: içe aktarılır; iki tanım tutulmaz.
from hrma.analysis.launch_site import (  # noqa: E402
    SITE_ELEVATION_RANGE_M as LAUNCH_SITE_ELEVATION_RANGE_M,
)

#: Saha yüzey sıcaklığı [K]: WMO'nun tanıdığı Dünya yüzey hava sıcaklığı
#: uçları — Vostok −89,2 °C = 183,95 K ve Furnace Creek 56,7 °C = 329,85 K
#: — tam dereceye genişletilmiştir. Negatif mutlak sıcaklık (ölçülen:
#: temperature_k = −300 aynen yayımlanıyordu) fizikte yoktur.
LAUNCH_SITE_TEMPERATURE_RANGE_K = (180.0, 340.0)

# Tasarım noktasında grain BOYU ile regresyon hızı arasındaki sabit-nokta
# iterasyonunun durdurma ölçütleri (v2.6.2 fizik denetimi, bulgu F133).
# TEK TANIM YERİ (CLAUDE.md kural 11). Bağıl tolerans, iç (r_dot) çözücünün
# 1e-6 bağıl toleransından belirgin biçimde gevşek TUTULMAZ ama onun sayısal
# gürültüsünün altına da inilmez: 1e-8, iki mertebe altında kalıp iç çözücünün
# adım-sayısı sıçramalarından etkilenmeyecek güvenli aralıktır.
GRAIN_LENGTH_FIXED_POINT_TOL = 1e-8
GRAIN_LENGTH_FIXED_POINT_MAX_ITER = 60


#: Arayüzdeki "Include Cooling Channels" seçeneklerinin ısı transferi
#: modelindeki soğutma tipine eşlemesi (v2.6.25).
#:
#: HeatTransferAnalyzer._coolant_side_coefficient üç sınıf tanır ve her birine
#: bir soğutucu-tarafı film katsayısı verir: doğal taşınım 25, zorlanmış hava
#: 100, sıvı rejeneratif 20 000 W/(m²·K) (Huzel & Huang Böl. 4). Arayüz ise
#: kanal GEOMETRİSİ soruyor (radyal / sarmal). Her iki geometri de cidara
#: sıvı soğutucu dolaştırır, yani ikisi de rejeneratif sınıfa girer;
#: aralarındaki fark bu modelin çözünürlüğünün altındadır (kanal en-boy oranı,
#: hız ve basınç düşüşü girdi olarak alınmıyor).
#:
#: Bu yüzden kanal seçildiğinde ayrıca warn.hybrid.cooling_channels_assumed
#: uyarısı verilir: film katsayısı literatür aralığından ALINMIŞTIR, soğutucu
#: debisi ve kaynama marjı DOĞRULANMAMIŞTIR.
COOLING_CHANNEL_TO_TYPE = {
    'none': 'natural',
    'radial': 'regenerative',
    'spiral': 'regenerative',
    # Doğrudan ısı-transferi terimleri de kabul edilir (API çağrıları)
    'natural': 'natural',
    'forced': 'forced',
    'regenerative': 'regenerative',
}

# ---------------------------------------------------------------------------
# ÖH D31 / OH-D26-04 — KANAL GEOMETRİSİ MODELLENMİYOR, BU ADIYLA SÖYLENİR
# ---------------------------------------------------------------------------
# ÖLÇÜLDÜ (D26 sivi a1, ``radial_spiral.json``; D31 hibrit a1 ``once.json`` K1):
# ``cooling_channels='radial'`` ile ``'spiral'`` gönderen iki koşu motorun
# 8.337 ortak yaprağının 8.335'inde BİREBİR aynı; ayrışan 2 yaprak yalnızca
# uyarının kullanıcı kelimesini geri okuduğu ``params.geometry`` alanıdır
# (``/calculate`` gövdesinde aynı echo 6 yaprak eder — openrocket/trajectory
# kopyalarıyla). FİZİK yaprağı farkı: 0.
#
# Kök sebep ürünün kendi çözünürlüğüdür, bir kaçak değil:
# ``HeatTransferAnalyzer._coolant_side_coefficient`` SINIF düzeyinde çalışır
# (doğal / zorlanmış / rejeneratif film katsayısı), menü ise GEOMETRİ düzeyinde
# seçenek sunar. Radyal ile sarmal kanalı ayıran fizik (eğrilik kaynaklı Dean
# girdapları; Manlapaz & Churchill 1980, Schmidt 1967 sarmal boru Nusselt
# düzeltmesi) sarmal çapı, hidrolik çap, soğutucu hızı ve debisini GİRDİ olarak
# ister — bu dördü üründe hiçbir uçta toplanmıyor. Girdisi olmayan bir düzeltme
# katsayısı üretmek sayı uydurmak olurdu (doktrin 1/6), o yüzden yapılmadı:
# fark MODELLENMİYOR ve yanıt bunu makine-okur biçimde SÖYLÜYOR.
#
# NOT (kaynak eşleşmesi): Zilliac & Karabeyoglu tarzı kanal-geometrisi
# korelasyonları bu ürünün sınıf modeline bağlanamaz; eşleşmeyen kaynakla
# "doğrulandı" denmesi yasaktır.
#
# Aşağıdaki iki yapı ELLE YAZILMAZ, eşlemeden TÜRETİLİR (doktrin 4): menüye
# yeni bir geometri eklenip aynı sınıfa düşerse beyan kendiliğinden büyür.

#: Menüde GEOMETRİ olarak sunulan seçimler (adı ısı-transferi sınıfının
#: kendisi olmayan anahtarlar).
COOLING_CHANNEL_GEOMETRY_SELECTIONS = tuple(
    sorted(k for k, v in COOLING_CHANNEL_TO_TYPE.items() if k != v))

#: Isı-transferi sınıfı -> o sınıfa düşen geometri seçimleri. Bir sınıfta
#: birden çok seçim varsa o seçimler BİRBİRİNDEN AYIRT EDİLMİYOR demektir.
COOLING_GEOMETRY_EQUIVALENCE = {
    sinif: tuple(sorted(k for k in COOLING_CHANNEL_GEOMETRY_SELECTIONS
                        if COOLING_CHANNEL_TO_TYPE[k] == sinif))
    for sinif in sorted(set(COOLING_CHANNEL_TO_TYPE.values()))
}
COOLING_GEOMETRY_EQUIVALENCE = {
    k: v for k, v in COOLING_GEOMETRY_EQUIVALENCE.items() if v}

#: Geometri farkının modellenmesi için ürünün TOPLAMADIĞI girdiler.
COOLING_GEOMETRY_MISSING_INPUTS = (
    'coil_diameter', 'channel_hydraulic_diameter', 'coolant_velocity',
    'coolant_mass_flow')

#: Cidar kalınlığı için kabul edilen aralık [m]. Arayüz mm gönderir; dönüşüm
#: app.py'de yapılır. 0.5 mm altı imal edilemez, 100 mm üstü bu sınıf motorda
#: girdi hatasıdır (birim karışıklığının işareti).
# Kullanıcının GİRDİĞİ cidar kalınlığı için kabul alt sınırı [m].
# Sıvı motordaki WALL_THICKNESS_MANUFACTURING_MIN_M ile KARIŞTIRILMAMALI:
# o, hesaplanan kalınlığın altına inemeyeceği İMALAT tabanıdır (2 mm);
# bu ise kullanıcının elle girebileceği en ince değerdir (0.5 mm).
# İkisi farklı kavram olduğu için ayrı adlandırıldı (aynı ad iki
# dosyada iki farklı anlamda kullanılıyordu).
WALL_THICKNESS_INPUT_MIN_M = 0.0005
#: HRMA'nın BOYUTLANDIRDIĞI hibrit cidarının imalat tabanı [m] (H3). Katı
#: kasada ve sıvı haznede olan taban hibritte yoktu: 100 N / 5 bar'da 0,09 mm
#: çiziliyordu. Değer sıvı motorun ``WALL_THICKNESS_MANUFACTURING_MIN_M``i ve
#: katının ``SOLID_CASE_DESIGN['min_wall_thickness_m']``i ile aynıdır (motor
#: dosyaları birbirini içe aktarmaz; eşitlik testte). Yalnız HRMA'nın seçtiği
#: cidara uygulanır; kullanıcının girdiği cidar olduğu gibi kalır.
WALL_THICKNESS_SIZED_MIN_M = 0.002
WALL_THICKNESS_MAX_M = 0.100

#: Kamara cidarı sabit-nokta boyutlandırması (bebek-Scofield F5-1).
#: Kullanıcı cidar VERMEDİĞİNDE cidarın tek kaynağı yapısal boyutlandırmadır
#: ve ısı zinciri onu TÜKETİR: ısı(t) -> cidar sıcaklıkları -> dayanım
#: derating'i -> boyutlandırılan t. İki zincir bit-eşitliğe (ya da aşağıdaki
#: bağıl kalıntıya) oturana kadar yinelenir. ÖLÇÜLDÜ (örnek 3 kN N2O/HTPB
#: motoru): 2. adımda bit-eşit yakınsıyor (doğal soğutmada cidar adyabatik
#: sıcaklığa kenetlendiği için derating doyuyor). Tavan, doyumsuz
#: (rejeneratif) durumlar için paylıdır; adım maliyeti ölçüldü ~22 ms.
WALL_SIZING_MAX_ITERS = 8
#: Bit-eşitlik yakalanamazsa kabul edilen bağıl kalıntı; üstünde kalırsa
#: warn.hybrid.wall_sizing_not_converged uyarısı verilir ve kalıntı
#: chamber_wall_policy bloğunda BEYAN edilir (sessiz kabul yok).
WALL_SIZING_REL_TOL = 1e-6

#: Boğaz debi katsayısı C_D — TEK SÖZLEŞME (bebek-Scofield F3-1): debiyi
#: C_D taşır (ṁ = C_D·Pc·At/c*), boğaz alanı GEOMETRİKTİR ve boyutlandırma
#: At = ṁ·c*/(Pc·C_D) ile kurulur. Debiden Pc GERİ OKUYAN her satır aynı
#: sabiti kullanmak ZORUNDADIR: Pc = ṁ·c*/(C_D·At). Eskiden thrust_curve
#: geri okuması C_D'siz yapılıyordu ve t=0 basıncı tasarımın tam 0,98 katı
#: çıkıyordu (ölçüldü: 29,40 / 30,00 bar). 0,98 keskin kenarlı boğaz için
#: tipik değerdir (Sutton & Biblarz 9. baskı, Böl. 3).
#: NOT: hrma/analysis/transient_ballistics.py::NOZZLE_DISCHARGE_COEFFICIENT
#: aynı sözleşmenin öteki ucudur (o dosyanın sahibi bu partide ayrı ajan;
#: iki adın TEK tanıma indirilmesi ana modele bildirildi). İki sabitin
#: eşitliği bekçilidir: tests/test_scofield_hibrit.py::
#: test_cd_sozlesmesi_iki_uc_ayni_sayi — biri kayarsa test kırmızıya döner.
THROAT_DISCHARGE_COEFFICIENT = 0.98

# --- ÖH D20 / B1-12 · KAYIP KÜMESİ SABİT NOKTA YİNELEMESİ -----------------
# Manşet C_F kinetik verimi de uygular; kinetik verim boğaz çapına, boğaz
# çapı manşet C_F'e bağlı olduğu için zincir sabit noktaya yinelenir.
# Tavan cömerttir (ölçülen yakınsama 3 geçiş); yakınsamazsa FAIL-CLOSED.
HYBRID_LOSS_SIZING_MAX_PASSES = 12
# Bağıl boğaz çapı toleransı. Platform float sözleşmesi gereği gürültü
# tabanının (1e-12) üstünde, ürün anlamının (mikron altı) altında.
HYBRID_LOSS_SIZING_TOL = 1e-11

# --- ÖH D22 / OH-D21-03 · GERÇEKLEŞEN L* SABİT NOKTA YİNELEMESİ -----------
# Kinetik verim kalış süresinden, kalış süresi GERÇEKLEŞEN karakteristik
# boydan (L*_ach = V_c_actual / A_t) gelir; gerçekleşen boy ise
# boyutlandırmanın sonucudur. Zincir bu yüzden sabit noktaya yinelenir.
# Ölçülen daralma çarpanı ~1/680 (girdideki %67 fark çıktıda %0,098),
# yani birkaç geçişte kapanır; tavan yine de cömert tutulur.
HYBRID_KINETIC_LSTAR_MAX_PASSES = 12
# Bağıl L* toleransı: platform float gürültü tabanının (1e-12) üstünde,
# ürün anlamının (mikron altı kamara hacmi) altında.
HYBRID_KINETIC_LSTAR_TOL = 1e-11
# Manşet/panel C_F çapraz denetiminin bandı [%]. Kayıp kümesi D20'de
# birleştirildikten sonra GERİYE KALAN fark ölçülmüştür (en büyüğü
# -%0,4879, eps=40): bandı bunun altına çekmek yanlış "pass" üretir,
# üstüne çekmek kusuru gizler. Kalan farkın kökleri ``remaining_causes``
# alanında adıyla yazılıdır.
HYBRID_CF_CROSS_CHECK_TOL_PCT = 0.001

#: τ_c ↔ kalış süresi çaprazının HİBRİT kalıntı gerekçesi (v2.6.27 parti 31).
#: Ortak alan biçimi liquid_rocket_engine.tau_c_vs_residence_time_field'dan
#: gelir; motora ÖZGÜ olan yalnız bu cümledir.
#:
#: ÖH D37 A2 hibrit · F-09 (= OH-D31-09) — KALINTI ARTIK ÖLÇÜLÜR, İDDİA
#: EDİLMEZ. Eski metin "beklenen artık TAM OLARAK 1/C_D" diyordu; ÖLÇÜLDÜ
#: (docs/scofield/raw/OH/A2/hibrit/a1/once/ozet.json K3, taban koşusu
#: thrust 1000 N / Pc 20 bar / O/F 2,5): oran 1,028589, 1/C_D = 1,020408 —
#: geriye %0,80 kalıyordu ve o kalan sıvı motorun ZATEN adlandırdığı ikinci
#: terimdi: R·T özdeşliğinin tüketicide kırılması, (c*Γ)²/((R_u/MW)·T_c) =
#: 1,008017 (Ornek-H1'de 1,001257). İki terimin çarpımı oranı 1e-14
#: bağıl hassasiyetle yeniden üretir (``unexplained_pct`` ≈ 0); C_D terimi
#: dışarıda bırakılırsa %2,04 açıklanamaz kalır (karar tablosu raporda).
#: Sayılar METNE KOPYALANMAZ: terimler ``residual_decomposition`` alanında
#: her koşunun KENDİ sayılarından yayımlanır (``_tau_c_residual_terms``).
HYBRID_TAU_C_RESIDUAL = (
    'NOT an unexplained inconsistency: it factorises into two named terms, '
    'published in residual_decomposition. (1) The throat discharge '
    'coefficient: the hybrid chain sizes the throat with '
    f'C_D = {THROAT_DISCHARGE_COEFFICIENT:g} (mdot = C_D*Pc*A_t/c*), while '
    'the identity above assumes the ideal choked throat (C_D = 1), so the '
    'ratio carries a factor 1/C_D. (2) The R*T identity break at the '
    'CONSUMER: the residence time builds rho_gas from (R_universal/MW)*T_c '
    'of this run, whereas tau_c builds the same quantity from c* through '
    'R*T = (c*Gamma)^2; the two must agree and do not exactly. Their '
    'product reproduces the published ratio; the leftover is published as '
    'unexplained_pct, not silently absorbed.')

#: Tasarım emniyet katsayısı için kabul edilen aralık. Arayüz 2-6 sunar;
#: API daha geniş kabul eder ama 1.05 altı (fiilen emniyet payı yok) ve
#: 10 üstü (kütle cezası anlamsız) girdi hatasıdır.
SAFETY_FACTOR_MIN = 1.05
SAFETY_FACTOR_MAX = 10.0
#: Kullanıcı hedef vermediğinde hibritin akma katsayısı hedefi (karar, 24 Ara
#: 2026). HRMA varsayılanıdır, malzeme kaydının değeri değil; katı ve sıvı
#: formun açılış değeriyle ve sıvı motorun ``SAFETY_FACTOR_DEFAULT``ıyla
#: aynıdır (motor dosyaları birbirini içe aktarmaz; eşitlik testte).
#: 3.0.x'te kaydın 4,0'ı geçiyordu: aynı basınç ve malzemede hibrit kasa katı
#: motorunkinden %60 kalın çıkıyordu (5 kN çelik motor 199 kg).
SAFETY_FACTOR_DEFAULT = 2.5
#: ``design_safety_factor_source`` değerleri.
SAFETY_FACTOR_SOURCE_USER = 'user_supplied'
SAFETY_FACTOR_SOURCE_DEFAULT = 'hrma_default'
#: ``design_safety_factor_basis`` (EN; TR i18n_common.js SUNUCU_METNI_TR'de).
SAFETY_FACTOR_BASIS = {
    SAFETY_FACTOR_SOURCE_USER: 'your design safety factor',
    SAFETY_FACTOR_SOURCE_DEFAULT: (
        'HRMA default, used because no design safety factor was given; the '
        'solid and liquid forms open with the same value. It is not a '
        'property of the material.')}

#: Hibritin tasarım basıncı katsayısı: işletme (oda) basıncı, ek çarpan yok.
HYBRID_DESIGN_PRESSURE_FACTOR = 1.0
#: ``design_parameters.design_pressure_factor_basis`` (EN; TR karşılığı
#: i18n_common.js SUNUCU_METNI_TR'de).
HYBRID_DESIGN_MARGIN_BASIS = (
    'design pressure = chamber pressure. One factor covers yield: the larger '
    'of your design safety factor and 1.5 (the proof factor). The two are '
    'not multiplied.')


#: ``wall_thickness_policy.policy``: cidarı gerilme değil imalat belirledi.
WALL_SOURCE_MINIMUM = 'manufacturing_minimum'
#: ``wall_thickness_policy.wall_set_by``: seçilen cidarın nedeni.
WALL_SET_BY_USER = 'user'
WALL_SET_BY_STRESS = 'stress'
WALL_SET_BY_FLOOR = 'manufacturing_floor'
WALL_SET_BY_FLANGE = 'front_flange'
#: ``chamber_analysis.safety_factor_basis``, cidarı ön flanş belirlediğinde.
FRONT_FLANGE_WALL_BASIS = (
    'the pressure needs a thinner wall, but the front flange cannot be welded '
    'to it at this safety target; the case is drawn at the thinnest wall that '
    'holds the flange, and the safety factor is computed at the drawn wall')
#: ``chamber_analysis.safety_factor_basis``, o cidarda (EN; TR i18n_charts.js).
MINIMUM_WALL_BASIS = (
    'the pressure needs a thinner wall than the manufacturing minimum of the '
    'case, so the case is drawn at that minimum; the safety factor is '
    'computed at the drawn wall')


def structural_design_margin(safety_factor=None):
    """Hibrit basınç parçalarının TEK emniyet kuralı (karar K6, 22 Ara 2026).

    1,5 kanıt katsayısı (``STRUCTURAL_DESIGN_PRESSURE_FACTOR``) ile
    kullanıcının akma katsayısı ÇARPILMAZ; büyük olan geçer ve işletme
    basıncına uygulanır. 3.0.x'te hazne cidarı, kapak ve nozul gövdesi
    ``1,5 x Pc`` basıncında ayrıca SF'ye bölünüyordu: hedef 4 iken işletmede
    6 aranıyordu. Flanş (``part_flange_joint.single_design_factor``) ve katı
    motor kasası aynı kuralı kullanır.

    Dönüş ``(design_pressure_factor, design_safety_factor)``. Hedef
    verilmediyse ``SAFETY_FACTOR_DEFAULT`` geçer; malzeme kaydının katsayısı
    okunmaz (bekçi: ``tests/test_v310_hibrit_hedef.py``).
    """
    from hrma.analysis.structural_analysis import (
        STRUCTURAL_DESIGN_PRESSURE_FACTOR)
    return HYBRID_DESIGN_PRESSURE_FACTOR, max(
        float(safety_factor or SAFETY_FACTOR_DEFAULT),
        STRUCTURAL_DESIGN_PRESSURE_FACTOR)


def safety_factor_source(safety_factor=None):
    """Hedefin kaynağı: kullanıcının değeri mi, HRMA varsayılanı mı."""
    return (SAFETY_FACTOR_SOURCE_USER if safety_factor
            else SAFETY_FACTOR_SOURCE_DEFAULT)

#: Lüle (boğaz) malzemesinin soğutma varsayımı. Arayüzün KENDİ etiketi
#: "Copper (Regeneratively Cooled)" olduğu için bakır rejeneratif soğutmalı
#: kabul edilir; grafit/tungsten/C-C soğutmasız (ısı emici + ışıma) çalışır.
#: Bu bir modelleme kararı değil, arayüzün beyanının okunmasıdır.
#: V306/HİBRİT-MODEL (M-HIBRIT-22) — BASINÇ KABUĞU OLMAYAN lüle
#: malzemeleri: lüle = bu malzemeden EK + kamara malzemesinden YAPISAL
#: GÖVDE. Ölçüt malzeme kaydının KENDİ beyanı (materials_db 'graphite':
#: "brittle, not a pressure-shell material", etiket 'insert') ve bir erozyon
#: bandının varlığı (``ThroatErosionModel``); C-C (100 MPa yapısal
#: kompozit, erozyon bandı yok) ve metaller listede değildir.
NOZZLE_INSERT_ONLY_MATERIALS = ('graphite',)
NOZZLE_CONSTRUCTION_INSERT_HOUSING = 'insert_plus_structural_housing'
#: Yapısal gövde kalınlığının boyutlandırma kuralının (``nozzle_throat_wall_
#: sizing``) üstüne YUKARI yuvarlanma payı (bağıl). SAYISAL KORUMA, fizik
#: değil: boyutlandırılan gövde yapısal denetimde YENİDEN değerlendirilir
#: (``_analyze_nozzle_structure`` doğrulama kipi, mm ⟷ m gidiş-dönüşü);
#: tam hedefte boyutlanan kalınlık orada kayan noktada 1 ulp ALTINA
#: düşebiliyor. ÖLÇÜLDÜ (4 Kas, tur L5, LOX/HTPB, SF 2): gövde SF'si
#: 1,9999999999999998 → merdivende 2,0'ın altı → motor yapı hükmü
#: UNSAFE/HIGH (taban MARGINAL/MEDIUM, SF tam 2,0). 1e-9 bağıl pay
#: (metre ölçeğinde nanometre altı; ekranda görünmez) yeniden
#: değerlendirmenin hedefi alttan değil üstten okumasını sağlar.
NOZZLE_HOUSING_SIZING_ROUND_UP_REL = 1e-9
NOZZLE_INSERT_HOUSING_BASIS = (
    'the selected nozzle material is a throat INSERT material, not a '
    'pressure shell (its materials_db record: brittle, not a pressure-shell '
    'material); the nozzle is an insert sized by the throat erosion '
    'allowance seated in a structural housing of the chamber material that '
    'carries the pressure (Sutton & Biblarz 9th ed. Ch. 15, nozzle '
    'components). The drawn wall is insert + housing.')
NOZZLE_MATERIAL_COOLING = {
    'graphite': 'natural',
    'tungsten': 'natural',
    'carbon_carbon': 'natural',
    'molybdenum_tzm': 'natural',
    'niobium_c103': 'natural',
    'copper': 'regenerative',
    'cucrzr': 'regenerative',
}
#: V306/HİBRİT-NOZUL (kalem 3) — lüle boğazı ısıl hükmünün künyesi
#: (``nozzle_material_analysis.throat_thermal``). ÖLÇÜLDÜ (CI-FİZİK, 27 Eki;
#: docs/scofield/raw/OH/V301/ci-fizik/RAPOR.md kalem 1): örnek O/F 7'de ana
#: zincir 3304 K ile aşım verirken termal FEA 3,33 s yanmanın sonunda
#: 3244 K buluyordu; iki zincirin farklı soruları yanıtladığı (denge ⟷
#: geçici) yanıtta yazmıyordu.
THROAT_THERMAL_TEMPERATURE_KIND = 'steady_state_equilibrium'
THROAT_THERMAL_VERDICT_BASIS = (
    'The verdict compares the steady-state equilibrium wall temperature at '
    'the throat station (heat_transfer_analysis.analyze_axial_profile '
    'T_wall_eq: surface energy balance with the declared cooling and the '
    'wall-temperature-coupled Bartz h_g) with the allowable temperature of '
    'the nozzle material. The burn time is not used: this is the '
    'temperature the wall approaches when the burn lasts long enough, so '
    'it is a conservative upper bound of the transient wall temperature. '
    'The transient wall temperature over the burn is solved by the thermal '
    'FEA (thermal_paths_reconciliation compares the two).')

#: Arayüz enjektör tipi -> ``engines/injector_design.py`` sözcüğü.
#: İki modül aynı kavram için farklı ad kullanıyor; eşleme olmadan devre
#: modeli ValueError atıyor ve motor uydurma yedeğe düşüyordu.
#:  - 'impingement': arayüz tek akışkanlı (yalnız oksitleyici) çarpışmalı
#:    enjektör sunar; modülün karşılığı 'like_impinging' (benzer-akışkan
#:    doublet). 'impinging_doublet' FARKLI-akışkan çarpışmasıdır ve hibritte
#:    yakıt sıvı olmadığı için uygulanamaz.
#:
#: 'coaxial' BİLEREK eşlenmemiştir: devre modeli hibritte koaksiyel
#: desteklemiyor ("'coax_swirl' hibritte desteklenmez (tek akışkan)";
#: 'gas_gas_coaxial' yalnız sıvı kademeli yanma motorları için). Zorlama bir
#: eşleme kullanıcıya "gas_gas_coaxial yalnız sıvı motor içindir" gibi
#: sormadığı bir tipe dair hata gösterirdi. Bu tipte devre ayrıntısı
#: üretilmez ve nedeni söylenir; enjektörün kendisi ``utils/injector_design``
#: içindeki tek akışkanlı koaksiyel modelle (iç jet + dış anülüs) yine
#: boyutlandırılır, yani kullanıcı sonuçsuz kalmaz.
INJECTOR_TYPE_TO_MODULE = {
    'impingement': 'like_impinging',
}

#: Devre modeli sözcüğü -> ``injector_pattern.pattern_type`` sözcüğü
#: (motor_viz3d.js readInjectorPattern sözleşmesi; v2.6.27 B2). viz
#: sözleşmesi 'imping*' önekini çarpışma çizgileri, 'swirl' sözcüğünü sprey
#: konisi için özel işler; kalan tipler yalnız veri olarak taşınır.
#: Eşlenmeyen tip için blok YAYIMLANMAZ — sözlüğe uydurma sözcük girmez.
INJECTOR_PATTERN_WORD = {
    'showerhead': 'showerhead',
    'like_impinging': 'impinging',
    'impinging_doublet': 'impinging',
    'impinging_triplet': 'impinging',
    'pintle': 'pintle',
    'swirl': 'swirl',
    'coax_swirl': 'swirl',
    'gas_gas_coaxial': 'coaxial',
}

#: Lüle termal profilinde kullanılan istasyon sayısı. Boğaz istasyonunun
#: çözünürlüğü için 20 yeterli (ölçüldü: 12 ve 20 istasyonda boğaz denge
#: cidar sıcaklığı aynı, 2971 K).
NOZZLE_THERMAL_STATIONS = 20
#: Lüle cidar kalınlığı verilmediğinde kullanılan pay: boğaz insertinde
#: et kalınlığı kamara cidarıyla aynı mertebededir; ayrı bir girdi
#: olmadığı için kamara cidarı kullanılır ve rapor bunu AÇIKÇA yazar.


#: V306/HİBRİT-NOZUL (kalem 4) — I = F·t_b'nin yer tutucuları. HRMA seçimi
#: (kaynaksız, beyanlı): yalnız motor sınıfı doğrudan, eksik girdiyle
#: kurulduğunda devreye girer ve ``_defaults_used`` ile ADIYLA yazılır. Uç
#: katmanı (``app.py::_hibrit_itki_sure_kapisi``) üçünden en az ikisi yoksa
#: motoru bu yer tutucularla TASARLAMAZ (422).
IMPULSE_PLACEHOLDER_THRUST_N = 1000
IMPULSE_PLACEHOLDER_BURN_TIME_S = 10

#: Öncelik kuralının yanıttaki künyesi (``impulse_input_resolution.
#: priority_basis``); metin değişmedi, tek yere taşındı.
IMPULSE_PRIORITY_BASIS = (
    'I = F * t_b is one equation in three quantities, so at most '
    'two of {thrust, burn_time, total_impulse} can be independent. '
    'Priority: total_impulse + thrust win and the burn time is '
    'derived; if thrust is absent, total_impulse + burn_time win '
    'and thrust is derived. Rationale: total impulse is a mission '
    'requirement and thrust is a feed-system limit — both are '
    'imposed from outside, whereas the burn time is their '
    'consequence.')


def resolve_impulse_inputs(thrust=None, burn_time=None, total_impulse=None):
    """I = F · t_b öncelik kuralı — TEK tanım (V306/HİBRİT-NOZUL kalem 4).

    ÖLÇÜLDÜ (docs/scofield/raw/OH/V306/hibrit-nozul/olcum/once.json,
    ``ornek_dosya``): kural motor kurucusunda yaşıyor, uç katmanında
    (``app.py``) iki yardımcı onu "aynı sırayla kopyalanmış" hâlde
    taşıyordu; üç ayrı yazım üç ayrı yerde değişebilirdi. Kural artık
    burada; motor ve uç katmanı bu işlevi çağırır.

    Girdiler sayı ya da ``None`` ("verilmedi"); sonluluk/pozitiflik kapısı
    ÇAĞIRANINDIR (motor 0 ve negatifi adıyla reddeder, uç ``None``a çevirir).
    Öncelik (``IMPULSE_PRIORITY_BASIS``):

      1) total_impulse + thrust     -> burn_time = I / F
      2) total_impulse + burn_time  -> thrust = I / t_b (itki verilmemişse)
      3) total_impulse tek başına   -> t_b = yer tutucu, thrust = I / t_b
      4) total_impulse yok          -> F ve t_b doğrudan (eksikse yer tutucu)

    Dönüş: ``thrust_N``, ``burn_time_s``, ``total_impulse_Ns`` (sayılar
    hesaplandığı türde; motorun eski yolu bit-aynı), ``independent_inputs``
    (demet), ``derived_quantity`` ve ``placeholders`` (yer tutucuya düşen
    alanlar).
    """
    yer_tutucu = []
    if total_impulse is not None:
        impuls = total_impulse
        if thrust is not None:
            itki, sure = thrust, total_impulse / thrust
            bagimsiz, turetilen = ('total_impulse', 'thrust'), 'burn_time'
        elif burn_time is not None:
            sure, itki = burn_time, total_impulse / burn_time
            bagimsiz, turetilen = ('total_impulse', 'burn_time'), 'thrust'
        else:
            sure = IMPULSE_PLACEHOLDER_BURN_TIME_S
            itki = total_impulse / IMPULSE_PLACEHOLDER_BURN_TIME_S
            bagimsiz, turetilen = ('total_impulse',), 'thrust'
            yer_tutucu.append('burn_time')
    else:
        if thrust is None:
            yer_tutucu.append('thrust')
        if burn_time is None:
            yer_tutucu.append('burn_time')
        itki = (thrust if thrust is not None
                else IMPULSE_PLACEHOLDER_THRUST_N)
        sure = (burn_time if burn_time is not None
                else IMPULSE_PLACEHOLDER_BURN_TIME_S)
        impuls = itki * sure
        bagimsiz, turetilen = ('thrust', 'burn_time'), 'total_impulse'
    return {'thrust_N': itki, 'burn_time_s': sure,
            'total_impulse_Ns': impuls, 'independent_inputs': bagimsiz,
            'derived_quantity': turetilen, 'placeholders': yer_tutucu}


class HybridRocketEngine:
    def __init__(self, thrust=None, burn_time=None, total_impulse=None, of_ratio=1.0,
                 chamber_pressure=CHAMBER_PRESSURE_PLACEHOLDER_BAR,
                 atmospheric_pressure=HYBRID_DEFAULT_AMBIENT_BAR, chamber_temperature=None,
                 gamma=1.15, gas_constant=None, l_star=1.0,
                 expansion_ratio=0, nozzle_type='conical',
                 thrust_coefficient=0, regression_a=None,
                 regression_n=None, fuel_density=None, 
                 combustion_type='infinite', chamber_diameter_input=0,
                 residual_web_thickness=None,
                 contraction_ratio=0,
                 fuel_type='htpb', motor_name='', motor_description='',
                 initial_gox=None, flux_mode='ox', track_performance=True,
                 oxidizer_type='n2o', uq_mode=False, combustion_analyzer=None,
                 eta_c_star=None, precomputed_optimum_of=None,
                 injector_type='showerhead', initial_port_diameter=None,
                 tank_temperature=None, port_count=1,
                 throat_erosion_rate=None, tank_pressure_source=None,
                 chamber_material=None, wall_thickness=None,
                 cooling_type='natural', tank_pressure=None,
                 safety_factor=None, chamber_length_override=None,
                 nozzle_material=None, ambient_temperature=None,
                 plate_thickness=None, orifice_inlet=None,
                 launch_site=None, closure_bolt_count=None,
                 feed_line_length_m=None, feed_line_inner_diameter_mm=None,
                 discharge_coefficient=None, oxidizer_phase=None,
                 max_tank_temperature_k=None, tank_head_type=None,
                 port_layout=None):
        
        # Tasarım uyarıları (v2.6.2): kullanıcıya ULAŞAN kanal. Liste her
        # şeyden ÖNCE kurulur; aksi hâlde erken üretilen uyarılar kaybolur
        # (katı motorda aynı tuzağa düşülmüştü, bkz. solid __init__ yorumu).
        self.design_warnings = []
        # ÖH D15 / P1B1-06 — MAKULLÜK KAPILARININ HÜKÜM DEFTERİ.
        #
        # Bölgedeki 8 ``warnings.warn`` noktasının yalnız 2'si bir ``_w()``
        # kaydıyla eşleşiyordu; kalan 6'sı SUNUCU KONSOLUNA gidiyordu ve
        # kullanıcıya HİÇ ulaşmıyordu (ölçüldü, a2/once.json B1-06:
        # ``of_ratio=1.0`` -> konsolda "Anormal c* değeri: 941 m/s", yanıtın
        # ``warnings`` listesinde o kod YOK; ``initial_gox=900`` ve
        # ``eta_c_star=0.30`` için de aynı). Modülün kendi künyesi (:277)
        # "artık TÜM uyarılar sonuç sözlüğüne de konur" diyordu — tutulmamış
        # bir sözdü.
        #
        # Kanal neden ``_w()`` DEĞİL: ``_w()`` kayıtları çeviri sözlüğüne
        # (``hrma/static/js/i18n_common.js``) bağlıdır ve o dosya bu iş
        # kaleminde yazılamaz kapsamdadır (yeni kod + sözlük girdisi olmadan
        # ``tests/test_engine_warning_i18n.py`` haklı olarak kırmızıya döner:
        # kullanıcı ham anahtar görürdü). Bu yüzden hükümler ÇEVİRİSİZ,
        # makine-okur bir VERİ ALANI olarak yayımlanır: her kayıt ölçülen
        # sayıyı, bandı ve hükmü kendi taşır — metin değil, sayı.
        #
        # Biçim: ``{'gate', 'status', 'quantity', 'value', 'band'|'limit',
        # 'unit', 'basis'}``; ``status`` ∈ {'pass', 'out_of_band', 'clamped',
        # 'fallback'}.
        # ÖH D17 / OH-Z5-02: hazne dengesinden okunan ışıyan tür mol
        # kesirleri; ``_calculate_c_star`` doldurur. None = denge henüz
        # çözülmedi (ısı modülüne gönderilmez).
        self.x_H2O_chamber = None
        self.x_CO2_chamber = None
        self.design_gate_checks = []
        # ÖH D20 / B1-06 (Fable-D17 ŞARTI) — her hükmün EVRESİ.
        # 'construction' = kullanıcının GİRDİSİNE ait, koşumdan
        # bağımsız; 'run' = bu ``calculate()`` koşumunun hükmü.
        # Evre kaydı yanıta GİRMEZ (defterin şekli değişmez), yalnız
        # koşum başında hangi kayıtların düşeceğini belirler.
        self._defter_evreleri = {}
        self._defter_evresi = 'construction'
        # Varsayılan/eksik girdiyle mi çalışıldı? design_summary.status bu
        # bayrağı okur — eksik girdiyle "OPTIMIZED" demek yanlıştır.
        self._defaults_used = []
        # Bir alt modül çöküp yedek (fallback) yola düşüldü mü?
        self._fallback_used = []

        # --- Termal sınır koşulları (v2.6.25'te bağlandı) -------------------
        # Bunlar önceden analyze_heat_transfer çağrısında sabit yazılıydı;
        # kullanıcının seçtiği malzeme/kalınlık/soğutma termal modele hiç
        # ulaşmıyordu. Ayrıntılı gerekçe o çağrının başındaki yorumda.
        self.chamber_material = self._resolve_chamber_material(chamber_material)
        # v2.6.26 — KURUCU VARSAYILANI "KULLANICI GİRDİSİ" SAYILMAZ.
        # v2.6.27 (bebek-Scofield F5-1) — CİDARIN TEK KAYNAĞI VARDIR.
        # Eski durumda değer verilmediğinde ısı zinciri SESSİZCE 0,005 m ile
        # koşuyor, yapısal/CAD zinciri ise kendi boyutlandırdığı cidarı
        # (ölçülen örnekte 18,79 mm) çiziyordu: aynı motorda iki cidar, ve
        # "çizilen cidarda SF" ısı zincirinin HİÇ GÖRMEDİĞİ bir cidara
        # aitti. Yeni sözleşme:
        #   * Kullanıcı AÇIKÇA bir cidar verdiyse o kazanır; yapısal taraf
        #     DOĞRULAMA kipine geçer (verify).
        #   * Verilmediyse cidarı yapısal boyutlandırma üretir ve ısı zinciri
        #     onu TÜKETİR (calculate() içindeki sabit-nokta bloğu). Sessiz
        #     5 mm YOK; boyutlandırma çökerse hesap BEYANLI reddedilir.
        # Hangi yolun seçildiği chamber_wall_policy bloğunda ADIYLA yayımlanır.
        # _resolve_wall_thickness geçersiz/aralık dışı girdiyi UYARIP None'a
        # düşürür — eskiden aralık dışı girdi 0,005 m'ye düşüyor ve üstelik
        # "kullanıcı verdi" bayrağı düşüşten ÖNCE hesaplandığı için 5 mm
        # kullanıcının cidarıymış gibi DOĞRULANIYORDU (app.py
        # _motor_structural_design_basis ölçümü).
        self.wall_thickness = self._resolve_wall_thickness(wall_thickness)
        self.wall_thickness_user_supplied = self.wall_thickness is not None
        #: calculate() doldurur: {'policy', 'wall_thickness_m', ...} beyanı.
        self.wall_thickness_policy = None
        #: ÖH D31 / OH-D26-04 — kanal geometrisi beyanı; _resolve_cooling_type
        #: doldurur, calculate() yayımlar.
        self._cooling_geometry_block = None
        self.cooling_type = self._resolve_cooling_type(cooling_type)

        # --- v2.6.26'da bağlanan üç ölü girdi ---------------------------------
        # Üçü de arayüzde VARDI, kullanıcı değerini giriyordu ve hiçbiri
        # hiçbir hesaba ulaşmıyordu (Katman A taraması: 0 yaprak değişimi).
        #   safety_factor          -> yapısal analizin tasarım SF hedefi
        #   chamber_length_override-> L* ile türetilen kamara boyunu ezer
        #   nozzle_material        -> boğaz termal + erozyon değerlendirmesi
        self.design_safety_factor = self._resolve_safety_factor(safety_factor)
        self.chamber_length_override = self._resolve_chamber_length_override(
            chamber_length_override)
        self.nozzle_material = self._resolve_nozzle_material(nozzle_material)

        # --- v2.6.26 ikinci tur: iki sözleşme girdisi -----------------------
        # ambient_temperature [K]: ısı ve yapısal modüller AYNI ortam
        #   sıcaklığını görmelidir. Verilmezse None kalır ve ısı modülünün
        #   kendi varsayılanı tek kaynak olur (buradan sayı uydurulmaz).
        # plate_thickness [m]: enjektör plaka kalınlığı. Orifis L/D = t/d
        #   oranı deşarj katsayısını (Cd) belirler; verilmezse devre çözücüsü
        #   kendi beyan edilen L/D varsayımında kalır.
        self.ambient_temperature = self._resolve_ambient_temperature(
            ambient_temperature)
        self.injector_plate_thickness = self._resolve_plate_thickness(
            plate_thickness)
        self.injector_orifice_inlet = self._resolve_orifice_inlet(
            orifice_inlet)

        # --- Kapak cıvata sayısı (v2.6.27 Dalga 6, yol haritası A4) --------
        # Katı/sıvı motorda bu değer overrides sözlüğünden okunuyor
        # (``closure_bolt_count``); hibrit motorun overrides kanalı yoktur,
        # bu yüzden kurucu parametresi olarak alınır. VARSAYILANI YOKTUR:
        # verilmezse birleşim boyutlandırılmaz ve closure_joint bloğu
        # NOT_MODELLED beyanıyla eksik girdinin ADINI söyler.
        self.closure_bolt_count = self._resolve_closure_bolt_count(
            closure_bolt_count)

        # --- 3.1.0 A1: oksitleyici tankının başlığı ve en yüksek sıcaklığı --
        # max_tank_temperature_k [K]: tankın dolumdan ateşlemeye kadar göreceği
        #   en yüksek sıcaklık. VARSAYILANI YOKTUR (karar 22 Ara 20:43): N₂O
        #   tankının tamamen sıvıyla dolup dolmadığı bununla sınanır,
        #   verilmezse dolma sıcaklığı yine yayımlanır ve uyarı istenir.
        # tank_head_type: 'ellipsoidal_2_1' | 'hemispherical' | 'flat';
        #   verilmezse sıvı motorla AYNI varsayılan
        #   (``tank_mass_properties.TANK_HEAD_TYPE_DEFAULT``).
        self.max_tank_temperature_k = self._resolve_max_tank_temperature(
            max_tank_temperature_k)
        self.tank_head_type = self._resolve_tank_head_type(tank_head_type)

        # --- Besleme hattı atalet kapıları (v2.6.27, F2b hibrit chug) ------
        # Sıvıdaki karar 5'in ikizi: hat uzunluğu/çapı ÇÖZÜLMEZ ve
        # VARSAYILANI YOKTUR. İkisi de verilirse chug çevrimi ikinci mertebe
        # (hat ataletli) forma geçer; verilmezse ataletsiz koşar ve bunu
        # beyan eder (uydurma yerleşim yasak). Anahtar adları hibritin
        # yayımlanmış adlarıdır — gerekçe FEED_LINE_LENGTH_RANGE_M yorumunda.
        self.feed_line_length_m = self._resolve_feed_line_length(
            feed_line_length_m)
        self.feed_line_inner_diameter_mm = \
            self._resolve_feed_line_inner_diameter(feed_line_inner_diameter_mm)

        # --- Kullanıcının ölçtüğü deşarj katsayısı (v2.6.27 parti 31) -------
        # Defter kalemi: AD ÇAKIŞMASI. Kullanıcı 0,70 gönderirken yanıttaki
        # injector_design.discharge_coefficient 0,78 yazıyordu — çünkü o alan
        # devre çözücüsünün GEOMETRİDEN seçtiği Cd'ydi ve kullanıcının değeri
        # hibrit motora HİÇ ulaşmıyordu (ayrı bir blokta, 'injector' altında
        # duruyordu). Değer artık motora girer ve devre çözücüsüne GİRDİ
        # olarak verilir; verilmezse alan yine tablodan gelir ve gerekçesi
        # (cd_basis) bunu söyler. Sıvı motorla AYNI band (USER_CD_RANGE).
        self.injector_cd_input = self._resolve_discharge_coefficient(
            discharge_coefficient)

        # --- Fırlatma sahası girdisi (v2.6.27, yol haritası A8) -------------
        # resolve_launch_site() çıktısı ya da en az {'elevation_m'} veya
        # {'latitude_deg','longitude_deg'} taşıyan bir sözlük beklenir.
        # Verilmezse None kalır ve launch_site_performance bloğu gerekçesiyle
        # boş döner (sayı uydurulmaz). Sözlük OLMAYAN girdi sessizce
        # yutulmaz: ham hâliyle saklanır ve bloğun NOT_MODELLED gerekçesi
        # kullanıcıya neyin kullanılamadığını söyler (kullanıcıya ULAŞAN
        # kanal bloğun kendisidir; yeni bir warn.* kodu gerektirmez).
        if isinstance(launch_site, dict) and launch_site:
            self.launch_site_input = dict(launch_site)
            self._launch_site_raw_invalid = None
        else:
            self.launch_site_input = None
            self._launch_site_raw_invalid = (
                None if launch_site is None else str(launch_site)[:80])

        # --- Girdi kapısı (bebek-Scofield F4-3): 0 ≠ "verilmedi" -------------
        # Deponun kendi sözleşmesi (hrma/utils/input_guard.py): yalnız None
        # ve '' varsayılana düşer. Eski satır ``thrust if thrust else 1000``
        # tam da input_guard'ın ÖRNEK olarak verdiği hataydı: thrust=0
        # sessizce 1000 N oluyor, üstelik yanıt supplied=['thrust'] diyerek
        # atılan değeri "kullanıcı verdi" diye raporluyordu (ölçüldü).
        # 0 burada fiziksel olarak da geçersizdir (ṁ = F/(g0·Isp) = 0 →
        # A_t = 0 → bölme hatası); sessizce atılmaz, ADIYLA reddedilir.
        # input_guard.num() '' ve None'ı varsayılana düşürür, sayı olmayanı
        # ve NaN/Inf'i InputError (ValueError alt sınıfı → HTTP 400) yapar.
        _itki_ham = {'thrust': thrust, 'burn_time': burn_time,
                     'total_impulse': total_impulse}
        thrust = input_guard.num(_itki_ham, 'thrust', unit='N')
        burn_time = input_guard.num(_itki_ham, 'burn_time', unit='s')
        total_impulse = input_guard.num(_itki_ham, 'total_impulse',
                                        unit='N*s')
        for _ad, _deger in (('thrust', thrust), ('burn_time', burn_time),
                            ('total_impulse', total_impulse)):
            if _deger is not None and _deger <= 0.0:
                raise input_guard.InputError(
                    f"'{_ad}' must be a positive number; got {_deger:g}. "
                    f"Zero or negative is physically meaningless here and "
                    f"is NOT treated as 'not supplied' - omit the field "
                    f"entirely to use the declared placeholder design "
                    f"point instead.")

        # --- İtki / süre / toplam impuls: AŞIRI BELİRLENMİŞ GİRDİ ------------
        # I = F · t_b üç bilinmeyenli TEK denklemdir: ikisi verilince üçüncüsü
        # ÇÖZÜLÜR. Kullanıcı üçünü birden gönderirse biri mutlaka ezilir.
        #
        # ÖLÇÜLDÜ (v2.6.27 B1 öncesi, bu dosya değişmeden):
        #   {thrust: 500,  burn_time: 20, total_impulse: 7500}  -> t_b = 15,00 s
        #   {thrust: 1000, burn_time: 20, total_impulse: 15000} -> t_b = 15,00 s
        #   {thrust: 500,  burn_time: 20, total_impulse: yok}   -> t_b = 20,00 s
        # İlk iki koşuda kullanıcının 20 s'i SESSİZCE yok oluyordu: uyarı yok,
        # ``defaults_used`` boş, sonuçta hiçbir iz yok. Sayı doğruydu (7500/500
        # gerçekten 15 s eder), YOK OLAN kullanıcının niyetiydi.
        #
        # Bu blok sayıyı DEĞİŞTİRMEZ — önceliği YAZILI hâle getirir ve ezilen
        # girdiyi beyan eder. Öncelik sırası ve gerekçesi:
        #   1) total_impulse + thrust  -> t_b çözülür.  Toplam impuls bir GÖREV
        #      gereksinimidir (ΔV bütçesinden gelir), itki ise besleme/enjektör
        #      donanımının sınırıdır; ikisi de dışarıdan dayatılır, süre ise
        #      bunların SONUCUDUR.
        #   2) total_impulse + burn_time -> F çözülür (itki verilmemişse).
        #   3) total_impulse tek başına -> yer tutucu 10 s (beyanlı varsayılan).
        #   4) total_impulse yok        -> F ve t_b doğrudan kullanılır.
        # Uç katmanındaki beyan (app.py::_CALCULATE_SOLVER_OWNED_FIELDS) bu
        # mantığın SONUCUNU kullanıcıya söyler; buradaki kayıt ise motorun
        # kendi çıktısında da iz bırakır (uç kullanılmadan da görünür olsun).
        if total_impulse is None:
            # Bu dalda eksik girdi yerine sabit yer tutucu (1000 N / 10 s)
            # kullanılır; kullanıcı bunun bir TASARIM olmadığını bilmelidir.
            if thrust is None:
                self._defaults_used.append('thrust')
            if burn_time is None:
                self._defaults_used.append('burn_time')
        elif thrust is None and burn_time is None:
            self._defaults_used.append('burn_time')

        verilen = [ad for ad, deger in (('thrust', thrust),
                                        ('burn_time', burn_time),
                                        ('total_impulse', total_impulse))
                   if deger is not None]
        # V306/HİBRİT-NOZUL (kalem 4): öncelik kuralı TEK yerde
        # (``resolve_impulse_inputs``); uç katmanının iki yardımcısı
        # (app.py ``_turetilen_buyukluk_ihlali``, ``_hibrit_dogrulama_
        # gorunumu``) aynı işlevi çağırır. Sayılar ve türleri değişmedi.
        _itki_cozumu = resolve_impulse_inputs(thrust, burn_time,
                                              total_impulse)
        self.F = _itki_cozumu['thrust_N']
        self.t_b = _itki_cozumu['burn_time_s']
        self.I_total = _itki_cozumu['total_impulse_Ns']
        bagimsiz = _itki_cozumu['independent_inputs']
        turetilen = _itki_cozumu['derived_quantity']

        self.impulse_input_resolution = {
            'supplied': verilen,
            'independent_inputs': list(bagimsiz),
            'derived_quantity': turetilen,
            'thrust_N': float(self.F),
            'burn_time_s': float(self.t_b),
            'total_impulse_Ns': float(self.I_total),
            'priority_basis': IMPULSE_PRIORITY_BASIS,
        }
        # Kullanıcı üçünü birden verdiyse ve verdiği süre çözülenle
        # uyuşmuyorsa: ezme SESSİZ KALMAZ.
        if len(verilen) == 3 and burn_time is not None:
            if not np.isclose(float(burn_time), float(self.t_b), rtol=1e-9):
                self.impulse_input_resolution['overridden'] = {
                    'field': 'burn_time',
                    'submitted_s': float(burn_time),
                    'used_s': float(self.t_b),
                }
                self.design_warnings.append(_w(
                    'warn.hybrid.burn_time_overridden_by_impulse', 'warning',
                    submitted_s=round(float(burn_time), 3),
                    used_s=round(float(self.t_b), 3),
                    thrust_N=round(float(self.F), 1),
                    total_impulse_Ns=round(float(self.I_total), 1)))


        self.OF = of_ratio
        # --- D15/P1B1-11 · KAMARA BASINCI KAPISI --------------------------
        # ÖLÇÜLDÜ (a3/once.json, B1_11): motorun KENDİ kapısı yoktu.
        #   chamber_pressure=0   -> ham ``ZeroDivisionError: float division
        #                            by zero`` (ValueError DEĞİL, yani rota
        #                            katmanı 400'e çeviremez, 500 olur)
        #   chamber_pressure=-20 -> ValueError ama mesaj boğaz tıkanmasını
        #                            anlatıyor; kullanıcı hangi ALANI
        #                            düzelteceğini mesajın gövdesinden
        #                            çıkarmak zorunda.
        # Kardeş kanal (thrust/burn_time/total_impulse) kapısı zaten bu
        # dosyada ve ADIYLA reddediyor; aynı sözleşme buraya da uygulanır:
        # 0 ve negatif "verilmedi" DEĞİLDİR, ADIYLA reddedilir. Sayısal bant
        # ([1, 500] bar) uç katmanının işidir (validation/motor_validation.py,
        # tek kaynak); motor yalnız FİZİKSEL olanaksızı (P_c <= 0 ve
        # NaN/Inf) keser — iki yerde iki bant tutulmaz.
        self.P_c = input_guard.num(
            {'chamber_pressure': chamber_pressure}, 'chamber_pressure',
            unit='bar', default=None)
        if self.P_c is None:
            # ÖH D17 / B1-11 ŞARTI: yer tutucu TEK sabitten okunur.
            self.P_c = CHAMBER_PRESSURE_PLACEHOLDER_BAR
            self._defaults_used.append('chamber_pressure')
        elif self.P_c <= 0.0:
            raise input_guard.InputError(
                f"'chamber_pressure' must be a positive number (bar); got "
                f"{self.P_c:g}. Zero or negative chamber pressure is "
                f"physically meaningless (the throat cannot choke and the "
                f"mass flow divides by it) and is NOT treated as 'not "
                f"supplied' - omit the field entirely to use the declared "
                f"placeholder design point instead.")
        self.P_a = atmospheric_pressure  # bar
        self.fuel_type = fuel_type  # Set fuel_type early
        self.oxidizer_type = oxidizer_type  # 'n2o' | 'lox' | 'h2o2' ...

        # Regresyon akı tabanı (H-7 / KARS-YP B12, 6 Eki 2026). VARSAYILAN
        # 'ox' (imza varsayılanı ve regression_analysis.DEFAULT_FLUX_MODE):
        # r = a·G_ox^n. Depodaki (a, n) çiftleri G_ox tabanlı fitlerdir; G_ox
        # fitini G_total ile beslemek yakıt akısını İKİ KEZ sayar (F018,
        # ölçüldü: O/F 6'da +%9,8, O/F 2'de +%32,6). 'total' (Marxman
        # G_total = G_ox + G_fuel) yalnız G_total tabanlı fitlerle anlamlıdır.
        # Künye: Karabeyoglu, Cantwell & Zilliac, J. Propul. Power 23(4)
        # 2007, §III.A-B (iki taban ayrı türetilir; katsayı hangi tabanda
        # fit edildiyse o tabanla kullanılır); Sutton 9 Eş. 16-2 s. 602;
        # Mishra Eş. 9.13 s. 320. (Eski yorum 'total'ı VARSAYILAN, 'ox'u
        # "geriye uyum" diye anlatıyordu — F018'den beri yanlıştı.)
        #
        # Fail-closed: dize girdi TEK çözücüden geçer (resolve_flux_mode:
        # kırpma + küçük harf + tanınmayanı UnresolvedFluxMode ile RET).
        # Eskiden 'OX', 'G_ox' gibi her tanınmayan dize sessizce 'total'a
        # düşüyordu (KARS-YP ölçümü, varsayılan nokta: ṙ₀ +%25,3, tane boyu
        # −%20,1). Web ucu zaten reddediyordu; değişen yalnız Python API.
        # None da varsayılandır ('ox'); eski yedek 'total' idi (V310/A10).
        if flux_mode is not None:
            from hrma.analysis.regression_analysis import resolve_flux_mode
            flux_mode = resolve_flux_mode(flux_mode)
        self.flux_mode = flux_mode if flux_mode in ('total', 'ox') else 'ox'
        # O/F kayması -> anlık c*/Isp izleme (denetim bulgusu #2). False ise
        # performans tasarım O/F'sinde donar (eski hızlı davranış).
        self.track_performance = bool(track_performance)
        # Anlık O/F->c* tablo önbelleği: anahtar IZGARA DÜĞÜM İNDİSİ (tam
        # sayı), değer teslim edilen c* [m/s]. Isp saklanmaz — CF ile
        # türetildiği için sonradan değişen bir CF'yle tutarsız kalabilirdi.
        self._perf_cache = {}
        # Yanma boyunca GERÇEKTEN katedilen O/F aralığı: ara değerleme hatası
        # yalnız bu aralıkta ölçülür (uğranmamış bantta hata beyanı anlamsız).
        self._perf_of_min = float('inf')
        self._perf_of_max = float('-inf')
        # Denge çözücüsü bir düğümde çöküp tasarım c*'ına düşüldü mü?
        # Teşhis bloğu bunu beyan eder (sessiz yedeğe düşme yasak).
        self._perf_solver_failed = False
        
        # Use None as marker for default values to be set by fuel type
        self.T_c = chamber_temperature  # K
        self.gamma = gamma
        self.R = gas_constant  # J/kg·K
        # --- D15/P1B1-09 · KARAKTERİSTİK BOY L* KAPISI --------------------
        # ÖLÇÜLDÜ (a3/once.json, B1_09): l_star hiç denetlenmiyordu ve
        # V_c = L*·A_t (bu dosyada, kamara boyu bloğunda) doğrudan dışarı
        # çıkıyordu: l_star=-1,0 -> chamber_volume = chamber_volume_m3 =
        # -6,963969e-04 m³; l_star=-1e6 -> -696,397 m³. Dördünde de TAM
        # sonuç sözlüğü 200 ile dönüyor, tek uyarı yok, ``defaults_used``
        # boş, ``design_gate_checks`` boş. NEGATİF HACİM fiziksel olarak
        # yoktur; "kullanıcı böyle istedi" diye yayımlanamaz.
        #
        # Kapı FAIL-CLOSED'dır ve kardeş kapılarla (thrust/burn_time/
        # total_impulse, yukarıda) AYNI sözleşmeyi kullanır: yalnız None ve
        # '' "verilmedi" sayılır ve imza varsayılanına düşer; 0 ve negatif
        # ADIYLA reddedilir (0 ≠ 'verilmedi', hrma/utils/input_guard.py).
        # Üst bant KONULMADI: hibritte L* tasarıma göre çok geniş bir
        # aralıkta gezer ve uydurma bir tavan, gerçekleşen L*'ı zaten
        # yayımlayan (l_star_achieved / l_star_note) dürüst kanalı bozar.
        self.L_star = self._resolve_l_star(l_star)  # m
        self.epsilon = expansion_ratio if expansion_ratio > 0 else None
        # V306/HİBRİT-SAYI (M-HIBRIT-5): kullanıcının ε'su — calculate()
        # ε'yi eşleşik lüleden doldurmadan ÖNCE. Optimum O/F'nin tanımı buna
        # bağlıdır (sabit lüle ⟷ her O/F'de P_e = P_a).
        self._epsilon_user = self.epsilon
        self.nozzle_type = nozzle_type
        self.CF = thrust_coefficient if thrust_coefficient > 0 else None
        # D15/P1B1-02: λ (diverjans verimi) lülenin GEOMETRİK özelliğidir ve
        # C_F'in kim tarafından verildiğinden bağımsızdır; bu yüzden burada,
        # ``_calculate_thrust_coefficient`` çağrılsa da çağrılmasa da çözülür.
        # ``self.CF_source`` C_F'in kaynağını söyler: kullanıcı bir C_F
        # dayattığında yayımlanan λ o sayının İÇİNDE olmayabilir ve yanıtın
        # bunu susması, kullanıcının λ'yı uygulanmış sanmasına yol açar.
        self.lambda_eff = self._resolve_divergence_efficiency()
        self.CF_source = ('user_supplied' if self.CF is not None
                          else 'computed_isentropic')
        self.a = regression_a
        self.n = regression_n
        self.rho_f = fuel_density  # kg/m³
        self.combustion_type = combustion_type
        # v2.6.26: kullanıcının kontraksiyon oranı girdisi. Eskiden motora
        # HİÇ geçirilmiyordu (app.py /calculate bu anahtarı okumuyordu bile),
        # dolayısıyla arayüzdeki alan tamamen ölüydü.
        self.contraction_ratio_input = contraction_ratio
        self.chamber_diameter_input = chamber_diameter_input / 1000 if chamber_diameter_input > 0 else 0  # Convert mm to m
        # v3.0.1 kulvar P — artık et (residual web) [mm -> m]: son portlarla
        # grain dış yüzeyi arasında bırakılan yakıt payı. Verilmezse 0
        # (idealizasyon, beyanlı); aykırı değer adıyla reddedilir. Tanım ve
        # dayanak: ``GRAIN_RESIDUAL_WEB_DEFAULT_MM`` künyesi.
        (self.residual_web,
         self.residual_web_source) = resolve_residual_web_input(
            residual_web_thickness)
        self.motor_name = motor_name
        self.motor_description = motor_description

        # Başlangıç port oksitleyici kütle akısı G_ox [kg/m²·s] — TASARIM
        # parametresidir (denetim bulgusu #1): port kesit alanı bu akıdan
        # boyutlandırılır (A_port = mdot_ox / G_ox). Enjektör orifis akısıyla
        # KARIŞTIRILMAZ. Tipik N2O/HTPB başlangıç değeri 100-500 kg/m²·s,
        # flooding sınırı ~600-700 kg/m²·s (Sutton & Biblarz, Rocket Propulsion
        # Elements 9. baskı, Böl. 16 — hibrit itki).
        if initial_gox is not None and initial_gox > 0:
            self.G_ox_design = float(initial_gox)
            if self.G_ox_design > OX_FLUX_FLOODING_WARN_KG_M2S:
                warnings.warn(
                    f"G_ox = {self.G_ox_design:.0f} kg/m²·s flooding sınırına "
                    "(~600-700 kg/m²·s) yakın/üstünde — Sutton & Biblarz 9. baskı, Böl. 16"
                )
                # D15/P1B1-06: konsol yetmez — hüküm yanıta da girer.
                self._hukum_kaydet({
                    'gate': 'oxidizer_flux_flooding',
                    'status': 'out_of_band',
                    'quantity': 'G_ox_design',
                    'value': float(self.G_ox_design),
                    'limit': float(OX_FLUX_FLOODING_WARN_KG_M2S),
                    'unit': 'kg/m^2.s',
                    'source': 'initial_gox (design flux you supplied)',
                    'basis': ('Sutton & Biblarz 9th ed. Ch.16: hybrid port '
                              'flooding sets in around 600-700 kg/m^2.s; '
                              'above it the flame is blown off the fuel '
                              'surface and the regression correlation no '
                              'longer describes the motor.'),
                })
        else:
            self.G_ox_design = 350.0  # kg/m²·s — tipik tasarım orta noktası

        # --- v2.5.2 kullanıcı girdisi bağlantıları (UI sözleşmesi) ---
        # Eskiden bu üç büyüklük hesap zincirinde SABİT gömülüydü: enjektör
        # her zaman 'showerhead' tasarlanıyor, N2O tank sıcaklığı hep 293.15 K
        # varsayılıyor ve başlangıç port çapı yalnızca G_ox tasarım akısından
        # türetiliyordu. Kullanıcı arayüzde bunları değiştirse bile sonuç
        # değişmiyordu (kullanıcı şikayeti).
        self.injector_type = (injector_type or 'showerhead').lower()
        # Başlangıç port çapı [m]: verilirse A_port doğrudan bundan gelir ve
        # G_ox_design türetmesi devre dışı kalır (bkz. _design_fuel_grain).
        if initial_port_diameter is not None and float(initial_port_diameter) > 0:
            self.initial_port_diameter = float(initial_port_diameter)
        else:
            self.initial_port_diameter = None
        # Oksitleyici tank sıcaklığı [K]: N2O doyma özellikleri (Dyer NHNE)
        # buna bağlıdır. None ise enjektör modülü varsayılanı kullanılır.
        # ÖH D29 / P16B1-44 — ÇIPLAK ``float()`` HAM PYTHON HATASI SIZDIRIYORDU.
        # ÖLÇÜLDÜ (``a2/once.json`` K5, taban ``4dc63c11``): ``/calculate``a
        # ``oxidizer_temp = [1, 2]`` gönderildiğinde HTTP 500 + gövdede
        # "float() argument must be a string or a real number, not 'list'".
        # Alan adı yok, ne yapılacağı yok — sunucu arızası gibi görünüyordu.
        # Kural İCAT EDİLMEDİ: değer katmanının tek kaynağı
        # ``input_guard.finite_number``dır (bu dosya onu zaten içe aktarıyor).
        if tank_temperature is None:
            self.tank_temperature = None
        else:
            _T_tank = input_guard.finite_number(tank_temperature)
            if _T_tank is None:
                raise ValueError(
                    'tank_temperature must be a finite number in kelvin (K), '
                    f'given: {type(tank_temperature).__name__} '
                    f'{str(tank_temperature)[:40]!r}. No temperature is '
                    'assumed in its place: the oxidizer saturation state '
                    'that feeds the injector is read at this temperature.')
            self.tank_temperature = _T_tank
        # V306/HİBRİT-MODEL (M-HIBRIT-10): giriş fazı tank basıncı kapısından
        # ÖNCE çözülür — kapı faza göre farklı denetim yapar (gaz N₂O doyma
        # basıncının ALTINDA olmak zorundadır, sıvı ÜSTÜNDE).
        from hrma.engines.oxidizer_inlet import normalize_inlet_phase
        self._oxidizer_phase_given = oxidizer_phase is not None
        self.oxidizer_phase = normalize_inlet_phase(oxidizer_phase)
        _tank_basinci_kaynagini_kur(self, tank_pressure_source, tank_pressure)
        # Kitap uyum B16 (Ö-1, §28) — OKSİTLEYİCİ GİRİŞ FAZI GİRDİ OLDU.
        # N₂O'nun HP dengesine giren reaktan entalpisi giriş durumuna
        # (sıcaklık = ``tank_temperature``, faz = bu alan) bağlıdır:
        # 'liquid' (varsayılan, kendinden basınçlı hibritte enjektöre giren
        # doymuş sıvı) ya da 'gas' (298,15 K standart hâl — kalem öncesi
        # davranış, BİT-ÖZDEŞ). Bilinmeyen ad burada ADIYLA reddedilir; sıvı
        # sıcaklığının zarf kapısı (üçlü nokta ≤ T < kritik nokta) ilk yanma
        # çağrısında uygulanır (``_sync_oxidizer_inlet_state``). Alan
        # yalnız N₂O'da hesaba girer; diğer oksitleyiciler sabit referans
        # hâliyle yakılır ve yanıttaki ``oxidizer_inlet_state`` bunu söyler.
        # (Faz çözümü V306'da tank basıncı kapısının önüne taşındı.)

        # --- Port sayısı N (v2.6.2 fizik denetimi, bulgu F046) ---
        # Eskiden model TÜM grain'leri tek dairesel port varsayıyordu; port
        # sayısı ne girdi ne çıktıydı. N portlu grain'de her portun akısı
        # G_ox = mdot_ox/(N·A_tek_port), yanma çevresi ise N·π·D'dir. Tek-port
        # varsayımı N portlu geometride G_ox'u N kat büyütür, çevreyi N kat
        # küçültür: r ∝ N^n, mdot_f ∝ N^(n−1) (n=0.347, N=4 için r ~1.6 kat
        # yüksek, mdot_f ~%60 düşük). Doğrulama DB'sinde çok portlu kayıt VAR
        # (hyb-amroc1993-htpb-lox-dm01-*), bunlar tek-port modeliyle koşuluyordu.
        # Kaynak: Sutton & Biblarz 9. baskı Böl. 16 (çok portlu grain akı
        # dağılımı); Story, "Large-Scale Hybrid Motor Testing", NTRS 20060047689.
        # D15/P1B1-10 — AYNI DEĞER TİPİNE GÖRE İKİ FARKLI HÜKÜM ALAMAZ.
        # ÖLÇÜLDÜ (a3/once.json, B1_10): eski satır
        # ``int(port_count) if port_count else 1`` idi; ``0`` Python'da
        # falsy olduğu için altındaki "positive integer" dalı sıfır için
        # ERİŞİLEMEZDİ. Sonuç: 0 (int) ve 0.0 SESSİZCE 1 oluyordu (uyarı
        # yok, defaults_used'da iz yok), ama AYNI değer HTML formundan
        # geldiği gibi '0' dizgisiyle gelince ValueError ile REDDEDİLİYORDU.
        # Ayrıca 2.7 sessizce 2'ye kırpılıyordu (kullanıcı 3 port sandığı
        # geometriyi 2 portla alıyordu). Depo sözleşmesi
        # (hrma/utils/input_guard.py) bu iki davranışı da yasaklıyor:
        # yalnız None ve '' "verilmedi"dir; 0 ADIYLA reddedilir; kesirli
        # değer sessizce yuvarlanmaz. ``input_guard.integer`` tam olarak
        # bu sözleşmedir ve tip farkını ortadan kaldırır (0 da '0' da
        # float'a çevrilip aynı kapıdan geçer).
        _port_ham = input_guard.integer({'port_count': port_count},
                                        'port_count', lo=1, default=None)
        if _port_ham is None:
            self.port_count = 1
        else:
            self.port_count = int(_port_ham)
        # V310 G3 — SEÇİLEN PORT DÜZENİ. Verilmezse (ya da tek dairesel port
        # seçilirse) aşağıdaki zincir eski hâliyle, bit-aynı koşar. Şekli
        # daire olmayan ya da artık duvarı istenen düzende çevre, alan ve
        # hidrolik çap ``hybrid_port_layout``tan okunur.
        self.port_grain = None
        self.port_layout_request = self._resolve_port_layout(port_layout)
        #: Formun port sayısı: kullanıcı port ÇAPI verdiyse akış alanı ondan.
        self._form_port_count = self.port_count
        self.port_layout_echo = None
        if self.port_layout_request is not None:
            istek = self.port_layout_request
            self.port_count = 1         # çok portta sayı düzenle birlikte gelir
            self.port_layout_echo = istek.echo()
            if istek.residual_web_m is not None:
                self.residual_web = istek.residual_web_m
                self.residual_web_source = 'user_input'
            if istek.shape == 'single_circular':
                self.port_layout_request = None
        if self.port_count > 1:
            # Çok portlu grain'de portlar arası etkileşim, kanat (web) kalınlığı
            # ve merkezi port yerleşimi modellenmiyor: N eşdeğer dairesel port
            # varsayılır. Bu, alan/çevre ölçeklemesini DOĞRU yapar ama port
            # birleşmesini (burn-through) yakalamaz.
            self.design_warnings.append(_w(
                'warn.hybrid.multi_port_equivalent_model', 'info',
                port_count=self.port_count))

        # --- Boğaz erozyonu [m/s, YARIÇAP artış hızı] (bulgu F047) ---
        # Hibritte grafit/fenolik boğaz oksitleyici-zengin akışta erozyona
        # uğrar; At büyüdükçe Pc = mdot·c*/At düşer, CF ve Isp düşer. Katı
        # motor modülünde erozyon modeli var, hibritte YOKTU ve tasarım noktası
        # sabit-Pc raporladığı için kullanıcı bu düşüşü hiç görmüyordu.
        #
        # DURUM BEYANI (H-7 / KARS-YP K17, 6 Eki 2026): bu girdi ÇÖZÜME
        # BAĞLI DEĞİLDİR. Kabul edilip saklanır ama depoda (hrma/ altı) onu
        # okuyan hiçbir hesap yok; app.py de geçirmiyor. Eski yorumdaki
        # "None/0 => modellenmiyor (açık uyarı üretilir)" iddiası yanlıştı:
        # hibritte öyle bir uyarı kodu yoktu. Bağlama kararı açık (KC-9;
        # zaman çözümlü erozyon yalnız transient_ballistics'te, varsayılan
        # KAPALI). Kullanıcı sıfırdan farklı bir değer verirse hüküm
        # defterine 'not_coupled' kaydı düşer — sayı değişmez, yalnız
        # girdinin kullanılmadığı söylenir.
        if throat_erosion_rate is None:
            self.throat_erosion_rate = 0.0
        else:
            self.throat_erosion_rate = max(0.0, float(throat_erosion_rate))
        if (np.isfinite(self.throat_erosion_rate)
                and self.throat_erosion_rate > 0.0):
            self._hukum_kaydet({
                'gate': 'throat_erosion_rate_input',
                'status': 'not_coupled',
                'quantity': 'throat_erosion_rate',
                'value': float(self.throat_erosion_rate),
                'unit': 'm/s',
                'source': 'throat_erosion_rate (input you supplied)',
                'applied': False,
                'basis': ('this input is accepted but NOT used: no '
                          'design-point or burn-time result of this engine '
                          'reads it, so every published number is computed '
                          'with a rigid (non-eroding) throat. Time-resolved '
                          'throat erosion exists only in the transient '
                          'analysis, where it is off by default.'),
            })

        self.g0 = G_0  # m/s^2 (BIPM standart, hrma.constants)

        # --- UQ modu (v2.5.0, ARGE spec 2.3/6.2) ---
        # uq_mode=True: danışma amaçlı find_optimum_of_ratio araması (profilde
        # ~%70 süre) ve irtifa/itki-irtifa tabloları ATLANIR — ana çıktılar
        # (Isp, c*, CF, geometri, grain, kütleler) bire bir aynı kalır (bu
        # eşdeğerlik test kilidi altındadır). Varsayılan False: nominal
        # davranış değişmez.
        self.uq_mode = bool(uq_mode)
        # Nominal koşudan enjekte edilebilir optimum-O/F sonucu: uq_mode'da
        # arama atlanınca çıktı sözleşmesindeki optimum_of alanını doldurmak
        # için (None ise alan atlanır ve nota düşülür).
        self._precomputed_optimum_of = precomputed_optimum_of
        # c* (yanma) verimi: None => teorik denge c*'ı (mevcut davranış).
        # Verilirse teslim edilen c* = eta_c_star * c*_teorik tüm performans
        # zincirine (Isp, mdot, boğaz) uygulanır. Tipik hibrit 0.85-0.95
        # (Sutton & Biblarz 9. baskı, Böl. 5/16; Chiaverini & Kuo 2007).
        self.eta_c_star = None if eta_c_star is None else float(eta_c_star)
        if (self.eta_c_star is not None
                and not (ETA_C_STAR_PHYSICAL_BAND[0] <= self.eta_c_star
                         <= ETA_C_STAR_PHYSICAL_BAND[1])):
            warnings.warn(
                f"eta_c_star = {self.eta_c_star:.3f} fiziksel bandın "
                f"({ETA_C_STAR_PHYSICAL_BAND[0]}-"
                f"{ETA_C_STAR_PHYSICAL_BAND[1]}) dışında — yine de uygulanacak"
            )
            # D15/P1B1-06: bu hüküm konsolda kalıyordu. Bant dışı bir verim
            # TESLİM EDİLEN c*'ı doğrudan ölçekler (ölçüldü: eta = 0,300 ->
            # teslim c* = 398,46 m/s, teorik 1328,19) ve o sayı Isp'ye, ṁ'ye,
            # boğaz alanına gider. Kullanıcı bant dışında olduğunu bilmeli.
            self._hukum_kaydet({
                'gate': 'c_star_efficiency_band',
                'status': 'out_of_band',
                'quantity': 'eta_c_star',
                'value': float(self.eta_c_star),
                'band': [float(ETA_C_STAR_PHYSICAL_BAND[0]),
                         float(ETA_C_STAR_PHYSICAL_BAND[1])],
                'unit': '',
                'applied': True,
                'basis': ('measured hybrid c* efficiency is typically '
                          '0.90-0.97 (Chiaverini & Kuo 2007 Ch.1/10; Sutton & '
                          'Biblarz 9th ed. Eq. 3-31). The value you supplied '
                          'is outside the physically defensible band but is '
                          'APPLIED as given - it scales the delivered c*, and '
                          'through it Isp, mass flow and throat area.'),
            })

        # Initialize advanced analysis modules
        # combustion_analyzer enjeksiyonu (UQ): örnekler arası paylaşılan
        # memoizasyonlu CombustionAnalyzer geçirilebilir; None ise her motor
        # kendi analizörünü kurar (mevcut davranış).
        self.combustion_analyzer = (combustion_analyzer
                                    if combustion_analyzer is not None
                                    else CombustionAnalyzer())
        self.nozzle_designer = NozzleDesigner()
        self.heat_transfer_analyzer = HeatTransferAnalyzer()
        self.structural_analyzer = StructuralAnalyzer()
        self.structural_analyzer.chamber_minimum_thickness_m = (
            WALL_THICKNESS_SIZED_MIN_M)
        # Kapak da aynı imalat tabanını paylaşır (T18).
        self.structural_analyzer.head_minimum_thickness_m = (
            WALL_THICKNESS_SIZED_MIN_M)
        
        # Set fuel-specific properties
        self._set_fuel_properties()

        # Kurucu bitti: bundan sonra yazılan her hüküm KOŞUM hükmüdür.
        self._defter_evresi = 'run'

    def _resolve_port_layout(self, raw):
        """``port_layout`` girdisi. Bozuksa ret ``calculate()`` başında
        yükselir: uçlar tane retlerini 422 künyesine orada çevirir."""
        from hrma.analysis import hybrid_port_layout as hpl
        self._port_layout_error = None
        try:
            return hpl.parse(raw)
        except hpl.PortLayoutError as exc:
            self._port_layout_error = GrainEnvelopeError(
                str(exc), [exc.record()])
            return None

    # --- ÖH D17 / B1-06 (Fable-D15 ŞARTI) · HÜKÜM DEFTERİ TEKİLLEŞTİRMESİ ---
    # Defter D15'te ``list.append`` ile yazılıyordu ve HİÇ sıfırlanmıyordu.
    # ÖLÇÜLDÜ (a1/once.json, ``B1_06``): aynı örnek üzerinde ``calculate()``
    # iki kez koşunca ``c_star_plausibility`` kaydı 1 → 2 oluyordu. Aynı
    # kapının aynı büyüklük için İKİ hükmü yan yana yayımlanıyor, üstelik
    # ikisi ayrışabiliyordu (arada bir alan değiştiyse birincisi BAYAT).
    # Defter "bu koşunun hükümleri" diye okunduğu için bu, sayıyı değil
    # ANLAMI bozuyordu.
    #
    # ŞART iki şık veriyordu: (a) ``calculate()`` başında sıfırla, (b)
    # ``gate``+``quantity`` anahtarıyla tekilleştir. (b) seçildi, çünkü (a)
    # kurucu-zamanı hükümlerini (``oxidizer_flux_flooding``/``G_ox_design``,
    # ``c_star_efficiency_band``) siler — onlar ``__init__`` içinde yazılır ve
    # kullanıcının GİRDİSİNE aittir, koşuya değil.
    #
    # Anahtar (gate, quantity) ÇİFTİDİR; ``gate`` tek başına YETMEZ: aynı
    # dosyada ``oxidizer_flux_flooding`` iki ayrı büyüklük için yazılıyor
    # (``G_ox_design`` kullanıcının verdiği akı, ``G_ox_initial`` port
    # çapından türeyen akı) ve ikisi de meşru, ayrı hükümlerdir.
    #
    # SON YAZAN KAZANIR: ikinci koşum birincinin sayısını taşır, sıra korunur
    # (kayıt YERİNDE güncellenir, listenin sonuna taşınmaz) — böylece defterin
    # okuma sırası koşumdan koşuma oynamaz.
    def _hukum_kaydet(self, kayit):
        """Tasarım kapısı hükmünü deftere (gate, quantity) anahtarıyla yazar."""
        anahtar = (kayit.get('gate'), kayit.get('quantity'))
        # ÖH D20 / B1-06: hükmün evresi ayrı bir sözlükte tutulur. Yeni bir
        # koşum-zamanı kapısı eklendiğinde LİSTEYE eklenmesi gerekmez —
        # ``__init__`` dışında yazılan her hüküm tanım gereği 'run'dur.
        self._defter_evreleri[anahtar] = getattr(
            self, '_defter_evresi', 'run')
        for i, mevcut in enumerate(self.design_gate_checks):
            if (mevcut.get('gate'), mevcut.get('quantity')) == anahtar:
                self.design_gate_checks[i] = kayit
                return kayit
        self.design_gate_checks.append(kayit)
        return kayit

    # --- ÖH D20 / B1-06 · KOŞUM HÜKÜMLERİ KOŞUM BAŞINDA DÜŞER -------------
    # D17 tekilleştirmesi (gate, quantity) anahtarını getirdi ve aynı kapının
    # iki kaydını bitirdi, ama KOŞULLU bir hükmün BAYATLAMASINI bitirmedi:
    # ÖLÇÜLDÜ (D20 a1/once.json ``B1_06``) — t_b = 3e5 ile koşulunca defterde
    # ``burn_integration_steps/clamped`` yazılıyor, aynı örnek t_b = 10 ile
    # yeniden koşulunca kırpma OLMADIĞI hâlde o kayıt DEFTERDE KALIYORDU.
    # Defter "bu koşunun hükümleri" diye okunur; kalan kayıt yalan söyler.
    #
    # ŞARTIN birinci şıkkı uygulandı: ``calculate()`` başında YALNIZ
    # koşum-zamanı kayıtları düşer. Kurucu-zamanı hükümleri
    # (``oxidizer_flux_flooding``/``G_ox_design``, ``c_star_efficiency_band``)
    # kullanıcının GİRDİSİNE aittir, koşuya değil — onlar KORUNUR.
    # Ayırt etme kapı ADINA göre değil YAZILDIĞI EVREYE göre yapılır, yani
    # yeni bir koşum kapısı eklendiğinde burada bir liste güncellemek
    # gerekmez (unutulan kapı = bayat hüküm tuzağı kapanır).
    def _kosum_hukumlerini_dus(self):
        """Önceki koşumun hükümlerini defterden siler; kurucununkiler kalır."""
        evreler = getattr(self, '_defter_evreleri', None)
        if evreler is None:
            self._defter_evreleri = evreler = {}
        kalan = []
        for kayit in list(getattr(self, 'design_gate_checks', []) or []):
            anahtar = (kayit.get('gate'), kayit.get('quantity'))
            if evreler.get(anahtar, 'run') == 'construction':
                kalan.append(kayit)
            else:
                evreler.pop(anahtar, None)
        self.design_gate_checks = kalan

    def _head_feed_pressure_bar(self):
        """Enjektörün önündeki basınç [bar]; devre çözülmüyorsa ``None``.

        Yapı, enjektörden ÖNCE çözülür; burada devrenin P₁ kuralı aynı
        işlevlerle okunur (kullanıcı tankı, N2O doyması ya da P_c + ΔP).
        Yayımlanan ``injector_design.feed_pressure_bar`` ile eşitliğinin
        bekçisi: ``tests/test_v310_hibrit_kapak_basinci.py``.
        """
        if getattr(self, 'oxidizer_phase', None) == 'gas':
            return None
        if self._user_tank_feed is not None:
            return float(self._user_tank_feed['injector_inlet_pressure_bar'])
        if (self.oxidizer_type or 'n2o').lower() == 'n2o':
            from hrma.engines.injector_design import _SAT
            return float(_SAT.psat(
                self.tank_temperature if self.tank_temperature is not None
                else TANK_TEMPERATURE_DEFAULT_K)) / PA_PER_BAR
        dp = getattr(self, '_inj_delta_P', None)
        return float(self.P_c) + float(dp) if dp else None

    def _set_fuel_properties(self):
        """Set fuel-specific regression rate parameters and density

        Regresyon katsayıları (a, n) merkezi tablodan gelir:
        hrma/data/propellant_database.py -> HYBRID_REGRESSION_COEFFICIENTS
        (SI birimler: r [m/s] = a * (G_ox [kg/m²·s])^n; kaynak atıfları orada).
        """
        # Default properties for different fuel types
        fuel_properties = {
            'htpb': {
                'density': _FUEL_RHO['htpb'],  # kg/m³
                'combustion_temp': 3200,  # K
                'gas_constant': 415  # J/kg·K
            },
            'pe': {  # Polyethylene (HDPE)
                # ÖH D17 / P15B2-08: yoğunluk TEK KAYNAKTAN
                # (propellant_database.HYBRID_FUEL_DENSITY_KG_M3). Buradaki
                # çıplak 950 kaynaksızdı ve merkezi kayıttan (960)
                # ayrışıyordu; rho_f -> m_f -> O/F -> c* -> Isp zincirine
                # %1,05 giriyordu.
                'density': _FUEL_RHO['pe'],
                'combustion_temp': 3100,
                'gas_constant': 420
            },
            'pmma': {  # PMMA
                'density': _FUEL_RHO['pmma'],
                'combustion_temp': 2900,
                'gas_constant': 380
            },
            'paraffin': {
                'density': _FUEL_RHO['paraffin'],
                'combustion_temp': 3000,
                'gas_constant': 450
            },
            'abs': {
                # ÖH D17 / P15B2-08 (aynı kök): 1040 diğer üç sitede
                # 1050'ydi; merkezi kayıt kazandı.
                'density': _FUEL_RHO['abs'],
                'combustion_temp': 2800,
                'gas_constant': 390
            },
            'pla': {
                # ÖH D20 / OH-D19-10: çıplak 1250 kaynaksızdı ve yanma
                # çözücüsünün 1240'ıyla ayrışıyordu (rho_f -> m_f -> O/F ->
                # c* -> Isp). Merkezi kaynaklı kayıt kazandı.
                'density': _FUEL_RHO['pla'],
                'combustion_temp': 2700,
                'gas_constant': 370
            },
            'carbon': {
                'density': 2200,
                'combustion_temp': 3500,
                'gas_constant': 350
            },
            'aluminum': {
                'density': 2700,
                'combustion_temp': 3800,
                'gas_constant': 320
            },
            'al2o3': {
                'density': 3950,
                'combustion_temp': 3400,
                'gas_constant': 300
            }
        }

        # Get properties for selected fuel type (default to HTPB if not found)
        fuel_key = self.fuel_type.lower()
        # v2.6.2: bilinmeyen yakıt SESSİZCE HTPB'ye düşüyordu. Kullanıcı
        # "PLA seçtim" sanırken HTPB regresyon katsayılarıyla koşuyordu;
        # design_summary.status bunu 'OPTIMIZED' diye rapor ediyordu.
        if fuel_key not in fuel_properties:
            self._defaults_used.append(f'fuel_properties({fuel_key}->htpb)')
        if (fuel_key not in HYBRID_REGRESSION_COEFFICIENTS
                and (self.a is None or self.n is None)):
            # (a, n) kullanıcıdan gelmediyse ve tabloda karşılığı yoksa
            # HTPB katsayısı KULLANILIYOR demektir — sessiz kalmak yasak.
            self._defaults_used.append(f'regression_coefficients({fuel_key}->htpb)')
            self.design_warnings.append(_w(
                'warn.hybrid.fuel_regression_fallback', 'warning',
                fuel=fuel_key))
        # v2.6.2 (F020 eki): UNVALIDATED_REGRESSION_FUELS listesi tanımlıydı ama
        # HİÇ OKUNMUYORDU. Tabloda karşılığı OLAN ama hakemli kaynağı OLMAYAN
        # yakıtlar (pla/carbon/aluminum/al2o3) sessizce tasarım için
        # kullanılıyor, kullanıcı katsayının doğrulanmamış olduğunu hiçbir
        # yerde görmüyordu.
        if (fuel_key in UNVALIDATED_REGRESSION_FUELS
                and (self.a is None or self.n is None)):
            self.design_warnings.append(_w(
                'warn.hybrid.unvalidated_regression_fuel', 'warning',
                fuel=fuel_key))
        # v2.6.2 (F019): HTPB katsayısının doğrulama veritabanına karşı ÖLÇÜLEN
        # sapması kullanıcıya bildirilir (sayılar: HTPB_COEFF_DB_BIAS_PCT).
        #
        # v2.6.27 B1 — KAPI ÜRÜNDE ÖLÜYDÜ. Eski koşul ``self.a is None or
        # self.n is None`` idi; oysa advanced.html regresyon alanlarını
        # katalog çiftiyle (o gün 0.0000368 / 0.555) ÖNCEDEN DOLDURUYOR ve her
        # istekte gönderiyor. Yani a/n hiçbir zaman None değil
        # ve uyarı hiç ateşlenmiyordu. ÖLÇÜLDÜ (Flask test istemcisi,
        # 2026-08-11, bu değişiklikten önce):
        #     a/n gönderilmeden -> warn.hybrid.htpb_coeff_bias VAR
        #     a/n gönderilerek  -> uyarı YOK
        # Ürünün gerçek akışı ikinci satırdır. Kullanıcı "regresyon oranı çok
        # yüksek" derken, ürünün KENDİ ölçtüğü sapmayı kendisine
        # söylememesinden şikâyetçiydi.
        #
        # Yeni kapı: kullanıcı a/n gönderse bile gönderdiği değer katalog
        # değerine EŞİTSE (yani fiilen kendi katsayısını seçmemiş, formun
        # ön-dolgusunu geri göndermiş) sapma bildirilir. Gerçekten kendi
        # katsayısını girmişse bu uyarı susar — çünkü artık yerleşik katsayı
        # kullanılmıyor — ama sapmanın YÖNÜ ve BÜYÜKLÜĞÜ ayrıca bildirilir.
        # 3.1.0 (T18): çift yakıt + OKSİTLEYİCİDEN okunur. HTPB oksijenle
        # yanıyorsa N2O satırı değil, yayımlanmış HTPB/oksijen bağıntısı.
        _oks_adi = str(getattr(self, 'oxidizer_type', '') or '').lower()
        katalog_kat = (hybrid_regression_pair(fuel_key, _oks_adi)
                       if fuel_key in HYBRID_REGRESSION_COEFFICIENTS else None)
        kullanici_verdi = self.a is not None and self.n is not None
        katalogla_ayni = bool(
            kullanici_verdi and katalog_kat
            and np.isclose(float(self.a), float(katalog_kat['a']),
                           rtol=REGRESSION_COEFF_CATALOG_MATCH_RTOL)
            and np.isclose(float(self.n), float(katalog_kat['n']),
                           rtol=REGRESSION_COEFF_CATALOG_MATCH_RTOL))
        # ÖH D18 (kalem B1-13) — KAPI ARTIK YAKIT ADINA DEĞİL, FİİLEN
        # KULLANILAN KATSAYIYA BAKIYOR. Eski koşul ``fuel_key in
        # ('htpb', 'abs')`` elle yazılmış bir AD listesiydi; oysa iki satır
        # aşağıdaki ``HYBRID_REGRESSION_COEFFICIENTS.get(fuel_key,
        # ...['htpb'])`` tabloda karşılığı OLMAYAN HER yakıtı aynı HTPB
        # katsayısına düşürüyor. ÖLÇÜLDÜ (once.json, B1_13; taban 9071a64):
        #   htpb    -> a=3,680e-05 n=0,5550, HTPB katsayısı EVET, uyarı EVET
        #   abs     -> a=3,680e-05 n=0,5550, HTPB katsayısı EVET, uyarı EVET
        #   sorbitol-> a=3,680e-05 n=0,5550, HTPB katsayısı EVET, uyarı YOK
        #   wax_xyz -> a=3,680e-05 n=0,5550, HTPB katsayısı EVET, uyarı YOK
        #   pla/paraffin/pmma/pe -> kendi katsayısı, uyarı YOK (doğru)
        # `sorbitol` ürünün KENDİ geçerli hibrit yakıt listesindedir
        # (hrma/validation/motor_validation.py). Aynı katsayı, aynı ölçülen
        # −%39,5 sapma, farklı beyan. Ölçüt artık türetiliyor: uyarı, motorun
        # FİİLEN koştuğu (a, n) çiftinin HTPB katalog satırı olmasına bağlı.
        # Böylece tabloya yeni yakıt eklendiğinde/çıkarıldığında liste
        # çürümez (elle-liste çürümesi sınıfı).
        _htpb_kat = HYBRID_REGRESSION_COEFFICIENTS['htpb']
        _yururlukteki = katalog_kat or hybrid_regression_pair('htpb', _oks_adi)
        _oksijen_cifti = bool(_yururlukteki['fit_oxidizer'])
        htpb_katsayisi_yururlukte = bool(
            np.isclose(float(_yururlukteki['a']), float(_htpb_kat['a']),
                       rtol=REGRESSION_COEFF_CATALOG_MATCH_RTOL)
            and np.isclose(float(_yururlukteki['n']), float(_htpb_kat['n']),
                           rtol=REGRESSION_COEFF_CATALOG_MATCH_RTOL))
        # Tabloda karşılığı olmayan yakıtta kullanıcı a/n gönderse bile
        # "katalogla aynı" ölçütünün dayanağı HTPB satırıdır (fiilen o
        # kullanılıyor), yoksa uyarı yine sessiz kalırdı.
        if not katalog_kat and kullanici_verdi:
            katalogla_ayni = _cift_eslesiyor(self.a, self.n, _yururlukteki)
        # Bu yakıtın N2O ile ölçülmüş satırı (oksijende yanlış çift odur).
        _n2o_kat = (HYBRID_REGRESSION_COEFFICIENTS['abs']
                    if fuel_key == 'abs' else _htpb_kat)
        if _oksijen_cifti and fuel_key == 'abs':
            self._report_abs_oxygen_pair(
                _yururlukteki, _n2o_kat, not kullanici_verdi or katalogla_ayni)
        elif _oksijen_cifti:
            self._report_htpb_oxygen_pair(
                _yururlukteki, _htpb_kat, not kullanici_verdi or katalogla_ayni)
        if htpb_katsayisi_yururlukte and (not kullanici_verdi
                                          or katalogla_ayni):
            # ÖH D31 / OH-B1-05 — TEK SAYI TEK BAŞINA ÇIKMAZ. Ürünün kendi
            # kayıtlı ölçümünün yanında ÜÇ HTPB/N₂O kampanyası ADIYLA ve tek
            # tek ateşlemelerin hata aralığı yayımlanır.
            # ÖH D32 / OH-B1-05 — BANDIN OKSİTLEYİCİ ZARFI ADIYLA ÇIKAR.
            # Kampanyaların üçü de HTPB/N₂O'dur; koşu başka bir oksitleyici
            # ile yapılıyorsa bant BU KOŞUYA AİT DEĞİLDİR. Bant susturulmaz
            # (yürürlükteki katsayı yine HTPB katalog satırıdır ve yanlılığı
            # ölçülmüştür), fakat "eşleşiyor" diye okunması ENGELLENİR:
            # tüketici ``campaign_scope_match`` alanına bakarak bandı bu
            # koşuya uygulayıp uygulayamayacağını bilir. Sayı uydurulmaz,
            # yeni bant türetilmez (doktrin 1/6).
            _kosum_oks = str(getattr(self, 'oxidizer_type', '') or '').lower()
            _zarf_icinde = _kosum_oks in HTPB_INDEPENDENT_CAMPAIGN_OXIDIZERS
            _acik_gerekceler = htpb_bias_unreconciled_reasons(self.flux_mode)
            _aki = float(self.G_ox_design)
            _ikinci = HTPB_N2O_SECOND_PUBLISHED_FIT
            _ikinci_fark = (
                _ikinci['a'] * _aki ** _ikinci['n']
                / (float(_htpb_kat['a']) * _aki ** float(_htpb_kat['n']))
                - 1.0) * 100.0
            self.design_warnings.append(_w(
                'warn.hybrid.htpb_coeff_bias',
                htpb_bias_severity(_zarf_icinde, _acik_gerekceler),
                run_oxidizer=_kosum_oks,
                campaign_oxidizer_scope=HTPB_INDEPENDENT_CAMPAIGN_OXIDIZERS,
                campaign_scope_match=_zarf_icinde,
                campaign_scope_reason=(
                    None if _zarf_icinde else
                    'The published bias body was measured on HTPB/%s '
                    'campaigns only; this run uses %r, which is outside that '
                    'envelope. The band is reported for the coefficient in '
                    'force, NOT as a validated bias for this oxidizer. No '
                    'bias was extrapolated.' % (
                        '/'.join(HTPB_INDEPENDENT_CAMPAIGN_OXIDIZERS),
                        _kosum_oks or None)),
                bias_pct=HTPB_COEFF_DB_BIAS_PCT,
                medape_pct=HTPB_COEFF_DB_MEDAPE_PCT,
                own_pool_points=HTPB_OWN_POOL_POINTS,
                # ÖH D33-3 / OH-D33-46: aynı üç satır, aynı beş alan —
                # üstüne çevrilebilir kabı (``code``/``params``) takılmış
                # hâli. Ekranda ham JSON yerine cümle çıkar.
                independent_campaigns=HTPB_INDEPENDENT_CAMPAIGN_RECORDS,
                independent_campaign_bias_band_pct=(
                    HTPB_INDEPENDENT_CAMPAIGN_BIAS_BAND_PCT),
                independent_pool_points=HTPB_INDEPENDENT_POOL_POINTS,
                independent_pool_bias_pct=HTPB_INDEPENDENT_POOL_BIAS_PCT,
                independent_pool_medape_pct=(
                    HTPB_INDEPENDENT_POOL_MEDAPE_PCT),
                test_error_range_pct=HTPB_INDEPENDENT_TEST_ERROR_RANGE_PCT,
                flux_kg_m2_s=round(_aki, 1),
                second_fit_rate_diff_pct=round(_ikinci_fark, 1),
                second_fit_citation=_ikinci['citation'],
                source='tools/hibrit_dogruluk/RAPOR.md'))
            # Açık gerekçe kendi uyarı satırıdır. (3.0.x'in ``reconciled`` ve
            # ``unreconciled_reasons`` alanları kalktı: iki ölçüm uzlaştı.)
            self.design_warnings.extend(dict(g) for g in _acik_gerekceler)
        elif (kullanici_verdi and htpb_katsayisi_yururlukte
              and _cift_eslesiyor(self.a, self.n,
                                  HTPB_RETIRED_REGRESSION_PAIR)):
            # 3.1.0 (karar K1) — ESKİ PROJE ESKİ ÇİFTİ TAŞIR. Kayıtlı dosyadaki
            # sayı KORUNUR ve sonuç eski sürümün sonucudur; fakat bunu yazan
            # kullanıcı değil, eski formun ön dolgusudur. "Kendi katsayınızı
            # girdiniz" demek yanlış olurdu: neyin değiştiği adıyla söylenir.
            _aki = float(self.G_ox_design)
            _yeni_hiz = float(_htpb_kat['a']) * _aki ** float(_htpb_kat['n'])
            _eski_hiz = float(self.a) * _aki ** float(self.n)
            self.design_warnings.append(_w(
                'warn.hybrid.htpb_retired_pair', 'warning',
                a_used=float(self.a), n_used=float(self.n),
                a_catalogue=float(_htpb_kat['a']),
                n_catalogue=float(_htpb_kat['n']),
                replaced_in=HTPB_RETIRED_REGRESSION_PAIR['replaced_in'],
                retired_bias_pct=HTPB_RETIRED_REGRESSION_PAIR['bias_pct'],
                retired_bias_points=HTPB_RETIRED_REGRESSION_PAIR['points'],
                flux_kg_m2_s=round(_aki, 1),
                rate_change_pct=round(
                    (_yeni_hiz / _eski_hiz - 1.0) * 100.0, 1)))
        elif (kullanici_verdi and fuel_key == 'abs' and not katalogla_ayni
              and _cift_eslesiyor(self.a, self.n,
                                  ABS_RETIRED_REGRESSION_PAIR)):
            # 3.1.0 (karar K12) — aynı kural ABS için: kayıtlı sayı korunur,
            # neyin değiştiği adıyla söylenir. Depoda saf N2O/ABS ateşlemesi
            # yok; eski çiftin "sapması" diye bir sayı yayımlanmaz.
            _aki = float(self.G_ox_design)
            _yeni_hiz = float(katalog_kat['a']) * _aki ** float(
                katalog_kat['n'])
            _eski_hiz = float(self.a) * _aki ** float(self.n)
            self.design_warnings.append(_w(
                'warn.hybrid.abs_retired_pair', 'warning',
                a_used=float(self.a), n_used=float(self.n),
                a_catalogue=float(katalog_kat['a']),
                n_catalogue=float(katalog_kat['n']),
                citation=HYBRID_REGRESSION_SOURCES['abs']['citation'],
                replaced_in=ABS_RETIRED_REGRESSION_PAIR['replaced_in'],
                flux_kg_m2_s=round(_aki, 1),
                rate_change_pct=round(
                    (_yeni_hiz / _eski_hiz - 1.0) * 100.0, 1)))
        elif kullanici_verdi and not katalogla_ayni and not (
                _oksijen_cifti and any(
                    _cift_eslesiyor(self.a, self.n, c)
                    for c in (HTPB_RETIRED_REGRESSION_PAIR, _n2o_kat))):
            # Kullanıcı yerleşik katsayıyı GERÇEKTEN ezdi: ne kadar ezdiğini
            # görmeli. Sapma hesaplanır, yorum yapılmaz (kullanıcının kendi
            # static-fire verisi katalogdan iyi olabilir).
            # ÖH D18 (B1-13 eki): dayanak artık YÜRÜRLÜKTEKİ satırdır. Eski
            # koşuldaki ``and katalog_kat`` tabloda karşılığı OLMAYAN yakıtı
            # (sorbitol/wax_xyz) bu daldan da düşürüyordu: kullanıcı kendi
            # a/n'sini girse bile ne bias uyarısı ne de override bilgisi
            # çıkıyordu — sapma hiçbir yerde görünmüyordu.
            self.design_warnings.append(_w(
                'warn.hybrid.regression_coeff_user_override', 'info',
                fuel=fuel_key,
                a_pct=round(float((float(self.a) / float(_yururlukteki['a'])
                                   - 1.0) * 100.0), 1),
                n_pct=round(float((float(self.n) / float(_yururlukteki['n'])
                                   - 1.0) * 100.0), 1)))
        # ÖH D31 / OH-D21-04 — KENDİ ÖLÇÜMÜ OLMAYAN KATSAYI SÖYLENİR.
        # Katalogda aynı çifti taşıyan, künyesi bağımsız başka bir yakıt varsa
        # çift ondan ÖDÜNÇTÜR; veren yakıt elle yazılmaz, katalogdan
        # türetilir. 3.1.0'dan beri böyle bir yakıt yok; kural durur.
        # ``UNVALIDATED_REGRESSION_FUELS`` kendi uyarısını yukarıda verir.
        _kunye = HYBRID_REGRESSION_SOURCES.get(fuel_key)
        if (katalog_kat and _kunye and not _kunye.get('independent')
                and fuel_key not in UNVALIDATED_REGRESSION_FUELS
                and (not kullanici_verdi or katalogla_ayni)):
            _verenler = tuple(sorted(
                ad for ad, c in HYBRID_REGRESSION_COEFFICIENTS.items()
                if ad != fuel_key
                and (c['a'], c['n']) == (katalog_kat['a'], katalog_kat['n'])
                and HYBRID_REGRESSION_SOURCES.get(ad, {}).get('independent')))
            if _verenler:
                self.design_warnings.append(_w(
                    'warn.hybrid.regression_coeff_borrowed', 'warning',
                    fuel=fuel_key,
                    borrowed_from=_verenler,
                    citation=_kunye.get('citation'),
                    basis=_kunye.get('basis'),
                    independent_fit=False))
        # 3.1.0 (karar K12): ABS'nin çifti artık yayımlanmış N2O/ABS
        # uyarlamasıdır, ama ikincil bir derlemeden okundu ve tablo akı
        # aralığı vermiyor. Her ABS koşusunda söylenir. Çift N2O içindir:
        # başka oksitleyicide bildirim uyarıya yükselir.
        if (fuel_key == 'abs' and not _oksijen_cifti
                and (not kullanici_verdi or katalogla_ayni)):
            _aki = float(self.G_ox_design)
            _cift = float(katalog_kat['a']) * _aki ** float(katalog_kat['n'])
            _eski = float(ABS_RETIRED_REGRESSION_PAIR['a']) * _aki ** float(
                ABS_RETIRED_REGRESSION_PAIR['n'])
            _uyarlama_oks = REGRESSION_COEFF_OXIDIZER_BASIS['abs']
            _kosum_oks = str(getattr(self, 'oxidizer_type', '') or '').lower()
            self.design_warnings.append(_w(
                'warn.hybrid.regression_coeff_secondary_source',
                'info' if _kosum_oks == _uyarlama_oks else 'warning',
                fuel=fuel_key,
                fit_oxidizer=_uyarlama_oks, run_oxidizer=_kosum_oks,
                a_used=float(katalog_kat['a']),
                n_used=float(katalog_kat['n']),
                citation=_kunye['citation'],
                flux_kg_m2_s=round(_aki, 1),
                replaced_in=ABS_RETIRED_REGRESSION_PAIR['replaced_in'],
                previous_rate_diff_pct=round(
                    (_cift / _eski - 1.0) * 100.0, 1)))

        props = fuel_properties.get(fuel_key, fuel_properties['htpb'])
        regression = _yururlukteki

        # Set properties - use fuel-specific values if user didn't provide them
        if self.rho_f is None:
            self.rho_f = props['density']
        if self.a is None:
            self.a = regression['a']
        if self.n is None:
            self.n = regression['n']
        if self.T_c is None:
            self.T_c = props['combustion_temp']
        if self.R is None:
            self.R = props['gas_constant']
        
    def _report_abs_oxygen_pair(self, pair, n2o_pair, catalogue_used):
        """ABS + oksijen: kullanılan çiftin kaynağı ve bandı (3.1.0, T18-K02).

        N2O/ABS çifti oksijende 2-4 kat YAVAŞ yakar: 3 kN, 10 s'lik motorun
        yakıt eti ölçülen hızla 4 s'de bitiyordu. Girilen N2O çifti korunur,
        fark yazılır.
        """
        flux = float(self.G_ox_design)
        rate = float(pair['a']) * flux ** float(pair['n'])
        if catalogue_used:
            lo, hi = pair['flux_band_kg_m2_s']
            self.design_warnings.append(_w(
                'warn.hybrid.abs_oxygen_pair',
                'info' if lo <= flux <= hi else 'warning',
                a_used=float(pair['a']), n_used=float(pair['n']),
                tests=pair['tests'], citation=pair['citation'],
                hi=round(hi), flux_kg_m2_s=round(flux, 1)))
        elif _cift_eslesiyor(self.a, self.n, n2o_pair):
            self.design_warnings.append(_w(
                'warn.hybrid.abs_n2o_pair_with_oxygen', 'warning',
                a_used=float(self.a), n_used=float(self.n),
                a_catalogue=float(pair['a']), n_catalogue=float(pair['n']),
                flux_kg_m2_s=round(flux, 1),
                rate_ratio=round(
                    rate / (float(self.a) * flux ** float(self.n)), 1)))

    def _report_htpb_oxygen_pair(self, pair, n2o_pair, catalogue_used):
        """HTPB + oksijen: kullanılan çiftin kaynağını ve kapsamını söyler.

        Katalog çifti kullanılıyorsa: küçük motorda, gaz oksijenle ölçüldüğü ve
        öteki yayımlanmış bağıntıların bu akıda verdiği aralık. Girilen çift
        eski ürün çifti ya da N2O çiftiyse sayı KORUNUR, fark yazılır.
        """
        flux = float(self.G_ox_design)
        rate = float(pair['a']) * flux ** float(pair['n'])
        if catalogue_used:
            low, high = htpb_oxygen_fit_spread_pct(flux)
            self.design_warnings.append(_w(
                'warn.hybrid.htpb_oxygen_pair',
                'info' if max(abs(low), abs(high)) <= HTPB_BIAS_WARNING_LIMIT_PCT
                else 'warning',
                a_used=float(pair['a']), n_used=float(pair['n']),
                tests=pair['tests'], citation=pair['citation'],
                lo=round(pair['flux_band_kg_m2_s'][0]),
                hi=round(pair['flux_band_kg_m2_s'][1]),
                flux_kg_m2_s=round(flux, 1),
                spread_low_pct=round(low), spread_high_pct=round(high)))
            return
        retired = _cift_eslesiyor(self.a, self.n, HTPB_RETIRED_REGRESSION_PAIR)
        degisim = round((rate / (float(self.a) * flux ** float(self.n)) - 1.0)
                        * 100.0, 1)
        if retired:
            self.design_warnings.append(_w(
                'warn.hybrid.htpb_oxygen_retired_pair',
                'warning', a_used=float(self.a), n_used=float(self.n),
                a_catalogue=float(pair['a']), n_catalogue=float(pair['n']),
                replaced_in=HTPB_RETIRED_REGRESSION_PAIR['replaced_in'],
                flux_kg_m2_s=round(flux, 1), rate_change_pct=degisim))
        elif _cift_eslesiyor(self.a, self.n, n2o_pair):
            self.design_warnings.append(_w(
                'warn.hybrid.htpb_n2o_pair_with_oxygen',
                'warning', a_used=float(self.a), n_used=float(self.n),
                a_catalogue=float(pair['a']), n_catalogue=float(pair['n']),
                flux_kg_m2_s=round(flux, 1), rate_change_pct=degisim))

    def _resolve_chamber_material(self, name):
        """Malzeme adını KANONİK materials_db anahtarına çözer; verilmediyse ya da
        tanınmıyorsa HYBRID_CHAMBER_MATERIAL_DEFAULT'a düşer (tanınmayanda UYARIR).

        Sessiz yedeğe düşmek yasak: kullanıcı Inconel seçip çelik sonucu
        görürse bunu fark etmesinin hiçbir yolu olmaz.

        D15/P10B3-08 — TAKMA AD DEĞİL KANONİK AD YAYIMLANIR.
        ÖLÇÜLDÜ (docs/scofield/raw/OH/D15/hibrit/a1/once.json): arayüz
        (advanced.html:2249) 'steel_304' gönderiyor; bu ad materials_db'de
        bir ALIAS'tır ('steel_304' -> 'ss_304'). Eski kod aday adı OLDUĞU
        GİBİ saklıyordu ve aynı motorun malzemesi tek yanıtta İKİ ADLA
        dolaşıyordu:
            structural_analysis.design_parameters.material    = 'steel_304'
            heat_transfer_analysis.design_parameters.material = 'ss_304'
        Panel malzemeyi BİRİNCİ yoldan okuyor (analysis_dock.js:1068
        CHAMBER_MATERIAL_PATHS.hybrid) ve select'inin seçenek listesi
        KANONİK adlardan kurulu (structural_panel.js:23 MATERIALS ->
        'ss_304'). Listede olmayan bir değer atanınca select sessizce ilk
        seçenekte (steel_4130) kalıyordu: aynı oda için SF 0,2841 (ss_304,
        GÜVENSİZ) yerine 0,9593 (4130) gösteriliyordu — 3,3768 kat iyimser.
        Çözüm ADI tek kaynağa bağlamaktır; ekranı uyarı basarak idare etmek
        değil. Ham istek ``chamber_material_requested``ta görünür kalır.
        """
        from hrma.data.materials_db import get_material_safe
        aday = str(name or '').strip() or HYBRID_CHAMBER_MATERIAL_DEFAULT
        self.chamber_material_requested = aday
        try:
            _rec, kanonik = get_material_safe(aday)
            self.chamber_material_resolution = (
                'exact' if kanonik == aday.lower() else 'alias')
            return kanonik
        except (KeyError, ValueError):
            self.chamber_material_resolution = 'unknown_fell_back'
            self.design_warnings.append(_w(
                'warn.hybrid.chamber_material_unknown', 'warning',
                requested=aday, used=HYBRID_CHAMBER_MATERIAL_DEFAULT))
            return get_material_safe(HYBRID_CHAMBER_MATERIAL_DEFAULT)[1]

    def _resolve_wall_thickness(self, value):
        """Kamara cidarını [m] doğrular. None = 'kullanıcı vermedi'.

        F5-1 (bebek-Scofield): eskiden her geçersiz/boş değer SESSİZCE
        0,005 m oluyordu ve ısı zinciri bu 5 mm ile koşarken yapısal/CAD
        zinciri kendi boyutlandırdığı cidarı çiziyordu — aynı motorda iki
        cidar. Artık buradan sayı uydurulmaz: geçerli bir kullanıcı değeri
        yoksa None döner ve cidarı calculate() içindeki yapısal
        boyutlandırma üretir (ısı zinciri onu tüketir). Geçersiz ve aralık
        dışı girdiler UYARIYLA düşer — sessiz düşüş yok.
        """
        if value is None or value == '':
            return None
        try:
            t = float(value)
        except (TypeError, ValueError):
            self.design_warnings.append(_w(
                'warn.hybrid.wall_thickness_invalid', 'warning',
                requested=str(value)[:40]))
            return None
        if not (WALL_THICKNESS_INPUT_MIN_M <= t <= WALL_THICKNESS_MAX_M):
            self.design_warnings.append(_w(
                'warn.hybrid.wall_thickness_out_of_range', 'warning',
                requested_mm=round(t * 1000.0, 3),
                min_mm=WALL_THICKNESS_INPUT_MIN_M * 1000.0,
                max_mm=WALL_THICKNESS_MAX_M * 1000.0))
            return None
        return t

    def _resolve_cooling_type(self, value):
        """Arayüzün kanal seçimini ısı transferi soğutma tipine çevirir.

        Kanal seçildiğinde film katsayısının literatürden alındığını ve
        soğutucu debisinin doğrulanmadığını AÇIKÇA bildirir.
        """
        ham = str(value or 'none').strip().lower()
        tip = COOLING_CHANNEL_TO_TYPE.get(ham)
        if tip is None:
            self.design_warnings.append(_w(
                'warn.hybrid.cooling_type_unknown', 'warning',
                requested=ham, used='natural'))
            self._cooling_geometry_block = self._cooling_geometry_beyani(
                None, 'natural')
            return 'natural'
        # ÖH D31 / OH-D26-04: seçim hangi sınıfa düştüğünü ve o sınıfta
        # KENDİSİNDEN AYIRT EDİLEMEYEN başka seçimler olup olmadığını
        # yayımlar. Beyan sonucun kendi bloğunda durur (uyarıya gömülü
        # değil), çünkü onu tüketen arayüz uyarı listesini ayrıştırmak
        # zorunda kalmamalı.
        self._cooling_geometry_block = self._cooling_geometry_beyani(ham, tip)
        if tip == 'regenerative':
            esler = COOLING_GEOMETRY_EQUIVALENCE.get(tip, ())
            self.design_warnings.append(_w(
                'warn.hybrid.cooling_channels_assumed', 'warning',
                geometry=ham, h_coolant=20000,
                # OH-D26-04: kelimeyi geri okuyan alanın YANINDA, o kelimenin
                # hiçbir sayıya girmediği MAKİNE-OKUR biçimde durur.
                geometry_modelled=False,
                resolved_class=tip,
                indistinguishable_from=tuple(
                    x for x in esler if x != ham)))
        return tip

    def _cooling_geometry_beyani(self, secim, sinif):
        """Kanal geometrisinin modellenip modellenmediğini yayımlar.

        ÖH D31 / OH-D26-04. Menü geometri (radyal/sarmal) soruyor, ısı
        transferi modeli SINIF (doğal/zorlanmış/rejeneratif) çözüyor. Aynı
        sınıfa düşen iki geometri seçimi BİREBİR aynı sayıları üretir
        (ölçüldü: 8.337 yaprağın 8.335'i aynı, fark yalnız kelimenin echo'su).
        Bu blok o gerçeği söyler; bir düzeltme katsayısı UYDURMAZ.
        """
        esler = COOLING_GEOMETRY_EQUIVALENCE.get(sinif, ())
        ayirt_edilemeyen = tuple(x for x in esler if x != secim)
        return {
            'requested': secim,
            'resolved_class': sinif,
            # Sınıfta tek seçim varsa ayırt edilecek bir şey yoktur.
            'modelled': not ayirt_edilemeyen,
            'status': ('NOT_MODELLED' if ayirt_edilemeyen else 'CLASS_ONLY'),
            'indistinguishable_from': ayirt_edilemeyen,
            'equivalence_classes': {
                k: list(v) for k, v in COOLING_GEOMETRY_EQUIVALENCE.items()},
            'missing_inputs_for_geometry_model': list(
                COOLING_GEOMETRY_MISSING_INPUTS),
            'reason': (
                'The coolant-side film coefficient is resolved at CLASS level '
                '(natural / forced / regenerative). Channel geometry '
                '(radial vs spiral) would need a curvature correlation '
                '(Dean-number based, e.g. Manlapaz & Churchill 1980) whose '
                'inputs - coil diameter, channel hydraulic diameter, coolant '
                'velocity and mass flow - are not collected anywhere in this '
                'product. No enhancement factor is applied; selections that '
                'fall in the same class return identical numbers.'),
        }

    def _resolve_safety_factor(self, value):
        """Tasarım emniyet katsayısını doğrular; aralık dışıysa UYARIR.

        None döndürmek 'kullanıcı vermedi' demektir; o durumda hedef
        ``SAFETY_FACTOR_DEFAULT``tır (:func:`structural_design_margin`) ve
        yanıt kaynağını ``design_safety_factor_source``ta söyler: kullanıcının
        girdiği ile HRMA'nın varsaydığı ayrılır.
        """
        if value is None or value == '':
            return None
        try:
            sf = float(value)
        except (TypeError, ValueError):
            self.design_warnings.append(_w(
                'warn.hybrid.safety_factor_invalid', 'warning',
                requested=str(value), default_value=SAFETY_FACTOR_DEFAULT))
            return None
        if not (SAFETY_FACTOR_MIN <= sf <= SAFETY_FACTOR_MAX):
            self.design_warnings.append(_w(
                'warn.hybrid.safety_factor_out_of_range', 'warning',
                requested=round(sf, 3), default_value=SAFETY_FACTOR_DEFAULT,
                min_value=SAFETY_FACTOR_MIN, max_value=SAFETY_FACTOR_MAX))
            return None
        return sf

    def _resolve_ambient_temperature(self, value):
        """Ortam sıcaklığını [K] doğrular; geçersizse None döner.

        None = 'kullanıcı vermedi'. O durumda ısı transferi modülünün kendi
        varsayılanı kullanılır ve AYNI değer yapısal modüle geri okunur —
        iki modülün farklı ortam sıcaklığı varsayması bu sürümde kapatılan
        kusur sınıfıdır (ölçüldü: ısı 293,15 K, yapısal 300,0 K).
        """
        if value is None or value == '':
            return None
        try:
            T = float(value)
        except (TypeError, ValueError):
            self._defaults_used.append(f'ambient_temperature(invalid:{value!r})')
            return None
        # Fiziksel zarf: Dünya yüzeyi çalışma bandının cömert bir üst kümesi
        # (Vostok -89 °C ... Ölüm Vadisi +57 °C). Dışı birim karışıklığının
        # işaretidir (kullanıcı °C girmiş olabilir).
        # ÖH D29 / P16B1-44 — SAYI BURADAN ALINDI, DEĞİŞMEDİ: aynı zarfı
        # artık değer kapısı da (``validation.motor_validation``) okuyor,
        # yani iki yerde iki sayı duramaz (Doktrin 4).
        _zarf_alt, _zarf_ust = AMBIENT_TEMPERATURE_BAND_K
        if not (_zarf_alt <= T <= _zarf_ust):
            self._defaults_used.append(
                f'ambient_temperature(out_of_range:{T:.2f}K)')
            return None
        return T

    def _resolve_plate_thickness(self, value):
        """Enjektör plaka kalınlığını [m] doğrular; geçersizse None döner."""
        if value is None or value == '':
            return None
        try:
            t = float(value)
        except (TypeError, ValueError):
            self._defaults_used.append(f'plate_thickness(invalid:{value!r})')
            return None
        if not (0.0002 <= t <= 0.1):   # 0,2 mm - 100 mm
            self._defaults_used.append(
                f'plate_thickness(out_of_range:{t * 1000.0:.3f}mm)')
            return None
        return t

    def _resolve_orifice_inlet(self, value):
        """Orifis giriş tipini ('sharp'/'radiused') doğrular; yoksa None."""
        if value is None or value == '':
            return None
        aday = str(value).strip().lower()
        if aday in ('sharp', 'radiused'):
            return aday
        self._defaults_used.append(f'orifice_inlet(unknown:{aday})')
        return None

    def _resolve_closure_bolt_count(self, value):
        """Kapak cıvata sayısını doğrular; verilmezse/geçersizse None.

        Katı motorun ``_override_val('closure_bolt_count', 1, 200)``
        kapısıyla aynı bant. None dönmesi bir hata değil, bir BEYAN
        sebebidir: birleşim boyutlandırılmaz.
        """
        if value is None or value == '':
            return None
        try:
            n = int(float(value))
        except (TypeError, ValueError):
            self._defaults_used.append(f'closure_bolt_count(invalid:{value!r})')
            return None
        lo, hi = CLOSURE_JOINT_DEFAULTS['bolt_count_range']
        if not (lo <= n <= hi):
            self._defaults_used.append(
                f'closure_bolt_count(out_of_range:{n})')
            return None
        return n

    def _resolve_max_tank_temperature(self, value):
        """En yüksek tank sıcaklığı [K]; verilmezse/geçersizse None (beyanlı)."""
        if value is None or value == '':
            return None
        try:
            t = float(value)
        except (TypeError, ValueError):
            t = float('nan')
        lo, hi = MAX_TANK_TEMPERATURE_RANGE_K
        if not (np.isfinite(t) and lo <= t <= hi):
            self._defaults_used.append(
                f'max_tank_temperature_k(invalid:{value!r})')
            return None
        return t

    def _resolve_tank_head_type(self, value):
        """Tank başlığı seçimi; tanınmayan değer beyanla düşürülür."""
        if value is None or value == '':
            return None
        from hrma.analysis.tank_mass_properties import TANK_HEAD_TYPES
        aday = str(value).strip().lower()
        if aday in TANK_HEAD_TYPES[:3]:
            return aday
        self._defaults_used.append(f'tank_head_type(unknown:{aday[:32]})')
        return None

    def _resolve_feed_line_length(self, value):
        """Besleme hattı uzunluğunu [m] doğrular; verilmezse/geçersizse None.

        None dönmesi hata değil BEYAN sebebidir: chug çevrimi ataletsiz
        koşar ve bunu söyler. Bant dışı değer sessizce kırpılmaz —
        ``_defaults_used`` kaydıyla düşürülür (closure_bolt_count deseni).
        """
        if value is None or value == '':
            return None
        try:
            length = float(value)
        except (TypeError, ValueError):
            self._defaults_used.append(
                f'feed_line_length_m(invalid:{value!r})')
            return None
        lo, hi = FEED_LINE_LENGTH_RANGE_M
        if not (np.isfinite(length) and lo <= length <= hi):
            self._defaults_used.append(
                f'feed_line_length_m(out_of_range:{length!r})')
            return None
        return length

    def _resolve_feed_line_inner_diameter(self, value):
        """Besleme hattı iç çapını [mm] doğrular; verilmezse/geçersizse None.

        Akış kesiti bu çaptan DAİRESEL kesitle türetilir; dairesel olmayan
        kanal için ikinci bir alan (m²) BİLEREK açılmadı (sıvıdaki
        feed_line_area_m2 kanalının hibritte açılmaması ayrı karardır).
        """
        if value is None or value == '':
            return None
        try:
            d_mm = float(value)
        except (TypeError, ValueError):
            self._defaults_used.append(
                f'feed_line_inner_diameter_mm(invalid:{value!r})')
            return None
        lo, hi = FEED_LINE_INNER_DIAMETER_RANGE_MM
        if not (np.isfinite(d_mm) and lo <= d_mm <= hi):
            self._defaults_used.append(
                f'feed_line_inner_diameter_mm(out_of_range:{d_mm!r})')
            return None
        return d_mm

    def _resolve_discharge_coefficient(self, value):
        """Kullanıcının Cd'sini doğrular; verilmezse/geçersizse None.

        None dönmesi hata değildir: devre çözücüsü Cd'yi giriş geometrisi +
        L/D tablosundan seçer ve gerekçesini (``cd_basis``) yazar. Bant dışı
        değer sessizce KIRPILMAZ — ``_defaults_used`` kaydıyla düşürülür
        (feed_line_* kapılarının deseni). Band sıvı motorunkiyle AYNI
        nesneden okunur (injector_design.USER_CD_RANGE).
        """
        if value is None or value == '':
            return None
        try:
            cd = float(value)
        except (TypeError, ValueError):
            self._defaults_used.append(
                f'discharge_coefficient(invalid:{value!r})')
            return None
        lo, hi = USER_CD_RANGE
        if not (np.isfinite(cd) and lo <= cd <= hi):
            self._defaults_used.append(
                f'discharge_coefficient(out_of_range:{cd!r})')
            return None
        return cd

    def _resolve_l_star(self, value):
        """Karakteristik boy L* [m] kapısı (D15/P1B1-09).

        FAIL-CLOSED. ``None``/``''`` "verilmedi" sayılır ve imza
        varsayılanı (1,0 m) beyanla kullanılır; ``0`` ve negatif ADIYLA
        reddedilir. Gerekçe: kamara hacmi V_c = L*·A_t doğrudan bu sayıdan
        gelir ve negatif L* NEGATİF HACİM yayımlar (ölçüm: a3/once.json
        ``B1_09_l_star_kapisi``). Kardeş kapılar (thrust / burn_time /
        total_impulse) aynı sözleşmeyi kullanır.
        """
        cozulen = input_guard.num({'l_star': value}, 'l_star', unit='m',
                                  default=None)
        if cozulen is None:
            self._defaults_used.append('l_star')
            return 1.0
        if cozulen <= 0.0:
            raise input_guard.InputError(
                f"'l_star' must be a positive number (m); got {cozulen:g}. "
                f"The chamber volume is V_c = L* x A_throat, so a zero or "
                f"negative characteristic length publishes a zero or "
                f"negative chamber volume. Zero is NOT treated as 'not "
                f"supplied' - omit the field entirely to use the declared "
                f"placeholder value instead.")
        return float(cozulen)

    def _resolve_chamber_length_override(self, value):
        """Kullanıcının kamara boyu ezmesini [m] doğrular.

        Geometrik tutarlılık (override >= L_grain + L_pre) burada
        BİLİNEMEZ — grain daha hesaplanmamıştır. Bu yüzden burada yalnız
        işaret/birim kontrolü yapılır; geometrik kapı geometri kurulduktan
        sonra _apply_chamber_length_override'da uygulanır.
        """
        if value is None or value == '':
            return None
        try:
            L = float(value)
        except (TypeError, ValueError):
            self.design_warnings.append(_w(
                'warn.hybrid.chamber_length_override_invalid', 'warning',
                requested=str(value)))
            return None
        if L <= 0:
            return None  # 0/boş = otomatik (L* ile türet) — uyarı gerekmez
        if L > 20.0:
            # 20 m üstü bu sınıf motorda birim karışıklığının işareti
            # (kullanıcı mm yerine m girmiş olabilir).
            self.design_warnings.append(_w(
                'warn.hybrid.chamber_length_override_out_of_range', 'warning',
                requested_m=round(L, 3), max_m=20.0))
            return None
        return L

    def _resolve_nozzle_material(self, name):
        """Lüle/boğaz malzemesini KANONİK ada çözer; tanınmıyorsa varsayılana
        (HYBRID_NOZZLE_MATERIAL_DEFAULT, modül sonu) düşer + UYARIR.
        None döndürmez; varsayılan _defaults_used ile işaretlenir. v3.0.1 M:
        takma ad kanonik ada çözülür (cu_cr_zr -> cucrzr); eskiden ham ad
        dönüyor ve NOZZLE_MATERIAL_COOLING / erozyon tablosu ıskalanıyordu.
        """
        from hrma.data.materials_db import get_material_safe
        if name is None or str(name).strip() == '':
            self._defaults_used.append('nozzle_material')
            return HYBRID_NOZZLE_MATERIAL_DEFAULT
        aday = str(name).strip().lower().replace(' ', '_')
        try:
            _kayit, kanonik = get_material_safe(aday)
            return kanonik
        except (KeyError, ValueError):
            self.design_warnings.append(_w(
                'warn.hybrid.nozzle_material_unknown', 'warning',
                requested=aday, used=HYBRID_NOZZLE_MATERIAL_DEFAULT))
            return HYBRID_NOZZLE_MATERIAL_DEFAULT

    def _kinetic_efficiency(self, combustion_results,
                            throat_diameter=None,
                            characteristic_length=None):
        """(η_kinetik, teşhis) — sonlu-hız kimyası (rekombinasyon) kaybı.

        v2.6.26 — ÇAPRAZ-MOTOR TUTARSIZLIĞI KAPATILDI. Aynı fiziksel kayıp
        SIVI motorda gerçekten hesaplanıyordu
        (``liquid_rocket_engine._kinetic_efficiency`` ->
        ``hrma.analysis.kinetic_efficiency.KineticEfficiency``), hibritte ise
        ``design_nozzle`` imza varsayılanı olan SABİT 0,995 geçiyordu — 18/18
        koşuda hiç değişmedi. Oysa modelin iki girdisi (donmuş ve kayan denge
        Isp'si) hibritin kendi yanma çözümünde ZATEN üretiliyor
        (``combustion_analysis`` performance.isp_frozen / isp_shifting).

        Gerçek lüle akışı donmuş (ODF) ile kayan denge (ODE) arasındadır;
        harman kesri Damköhler benzeri bir parametreden gelir (oda kalış
        süresi t_res = L*·ρ_c·c*/P_c, Sutton & Biblarz 9. baskı Eş. 8-9;
        üç-cisimli rekombinasyon zamanı ∝ P^-2, Bray 1959). Buradaki hiçbir
        katsayı bu görevde ayarlanmadı — modül bu görevden ÖNCE yazılmış ve
        kaynaklandırılmıştır.

        Donmuş/kayan çift çözülemezse η = 1,0 ve 'not_modelled' döner:
        uydurma bir kayıp uygulanmaz (sıvı yolun sözleşmesiyle aynı).

        ÖH D22 / OH-D21-03 — ``characteristic_length`` ARGÜMANI. Kalış süresi
        t_res = V_c·ρ_c/ṁ = L*·ρ_c·c*/P_c bağıntısındaki L*, kamaranın
        GERÇEKLEŞEN karakteristik boyudur. Hibritte port hacmi çoğu zaman
        istenen L*'ın gerektirdiği hacmi tek başına aşar; o rejimde kamara
        küçültülemez ve gerçekleşen L* istenenden büyüktür. Argüman
        verilmezse (motor dışı çağrılar) istenen L* okunur — çağıranın kendi
        sözleşmesi korunur.
        """
        perf = (combustion_results or {}).get('performance') or {}
        isp_frozen = perf.get('isp_frozen')
        isp_shifting = perf.get('isp_shifting')
        if (not isp_frozen or not isp_shifting
                or isp_frozen >= isp_shifting):
            return 1.0, {
                'model': 'not_modelled',
                'note': ('frozen/shifting expansion pair unavailable; the '
                         'finite-rate (kinetic) loss is not resolved and no '
                         'loss is applied.')}
        try:
            from hrma.analysis.kinetic_efficiency import KineticEfficiency
            res = KineticEfficiency().evaluate(
                combustion_results=combustion_results,
                fidelity='engineering',
                chamber_pressure=float(self.P_c),
                characteristic_length=float(
                    characteristic_length if characteristic_length is not None
                    else self.L_star),
                throat_diameter=(
                    float(throat_diameter) if throat_diameter
                    else (float(getattr(self, 'd_t', 0.0)) or None)))
            eta = float(res['isp_predicted']) / float(isp_shifting)
        except Exception as exc:  # korelasyon kurulamadı -> kayıp uygulanmaz
            return 1.0, {'model': 'not_modelled',
                         'note': f'kinetic correlation unavailable ({exc})'}
        return eta, {
            'model': 'kinetic_efficiency (engineering, JANNAF-style blend)',
            'isp_shifting_s': float(isp_shifting),
            'isp_frozen_s': float(isp_frozen),
            'isp_predicted_s': float(res['isp_predicted']),
            'kinetic_loss_pct': float(res['kinetic_loss_pct']),
            'loss_band_pct': list(res['loss_band_pct']),
            'damkohler': res['diagnostics'].get('damkohler'),
            'note': res['model_note'],
        }

    def _nozzle_wall_target(self):
        """Nozulun akma katsayısı (:func:`structural_design_margin`)."""
        return structural_design_margin(self.design_safety_factor)[1]

    def _nozzle_designer_safety_factor(self):
        """``NozzleDesigner`` cidarı ``Pc x 1,5 x SF`` ile boyutlandırır (sıvı
        motor da onu kullanır). Çarpımın hibritin tek katsayısını vermesi için
        geçirilen SF 1,5'e bölünür; yayımlanan alanlar
        :meth:`_publish_nozzle_wall_margin` ile işletme basıncına çevrilir."""
        from hrma.analysis.structural_analysis import (
            STRUCTURAL_DESIGN_PRESSURE_FACTOR)
        return (self._nozzle_wall_target() * HYBRID_DESIGN_PRESSURE_FACTOR
                / STRUCTURAL_DESIGN_PRESSURE_FACTOR)

    def _publish_nozzle_wall_margin(self, nozzle_results):
        """Tek parça nozulun cidar künyesi: işletme basıncı ve tek katsayı."""
        geo = nozzle_results.get('geometry') if isinstance(
            nozzle_results, dict) else None
        if not isinstance(geo, dict) or 'wall_safety_factor' not in geo:
            return
        geo['wall_safety_factor'] = self._nozzle_wall_target()
        if geo.get('wall_design_pressure_bar') is None:
            return
        geo['wall_design_pressure_factor'] = HYBRID_DESIGN_PRESSURE_FACTOR
        geo['wall_design_pressure_bar'] = (
            float(self.P_c) * HYBRID_DESIGN_PRESSURE_FACTOR)
        geo['wall_sizing_rule'] = (
            'structural_analysis.nozzle_throat_wall_sizing: t = SCF x '
            'p_design x r_t x SF / sigma_y (thin-wall hoop, Sutton & '
            'Biblarz Ch. 8 / Roark Ch. 13); ' + HYBRID_DESIGN_MARGIN_BASIS)

    def _apply_nozzle_insert_housing(self, nozzle_results):
        """V306/HİBRİT-MODEL (M-HIBRIT-22) — grafit lüle: EK + YAPISAL GÖVDE.

        ÖLÇÜLDÜ (docs/scofield/raw/OH/V306/hibrit-model/olcum/
        hibrit_once.json, L3 N2O/parafin 10 kN, Pc 30 bar): grafit lüle
        cidarı basınç kabuğu kuralıyla (t = SCF·p·r_t·SF/σ, grafit σ = 25
        MPa) 39,5 mm boyutlanıyor, yakınsak girişte kamara çapına dışa
        ekleniyor ve motor zarfı kasa dış çapından %27 geniş çıkıyordu
        (318,6 ⟷ 250,9 mm); 6-DOF bu zarfla gövdeyi reddediyordu. Grafitin
        kendi malzeme kaydı "gevrek, basınç kabuğu malzemesi değil, boğaz
        eki" der; katı/hibrit motorlarda grafit boğaz eki basıncı taşıyan
        yapısal bir gövdeye oturur (Sutton & Biblarz 9. bs. Böl. 15, lüle
        bileşenleri). Kural:

        * EK (seçilen lüle malzemesi): kalınlık = yanma boyunca toplam radyal
          boğaz gerilemesi (``ThroatErosionModel``, ölçülmüş bandın ÜST ucu:
          Thakre & Yang 2008 / Geisler 1978), imalat tabanı
          ``NozzleDesigner._MIN_WALL_THICKNESS_M``.
        * GÖVDE (kamaranın yapısal malzemesi — HRMA seçimi, beyanlı):
          ``nozzle_throat_wall_sizing`` (aynı boğaz kuralı, aynı tasarım
          basıncı ve SF) gövdenin İÇ yarıçapında (r_t + ek); taban aynı.
        * Çizilen cidar = ek + gövde (zarf, STEP/STL profili); kütle iki
          malzemenin yoğunluğuyla (``drawn_nozzle_insert_housing_mass_kg``).

        Modellenmeyenler adıyla: ekin ısıl gerilmesi ve ek-gövde arası
        yalıtım; gövdenin ek arkasındaki sıcaklığı (lüle yapısal denetimi
        oda sıcaklığı dayanımıyla — mevcut boğaz denetimiyle aynı taban).
        Erozyon modeli olmayan malzemede (yalnız grafit listede) yol
        çalışmaz; eski tek parça cidar aynen kalır.
        """
        mal = getattr(self, 'nozzle_material', None)
        geo = nozzle_results.get('geometry') if isinstance(
            nozzle_results, dict) else None
        if mal not in NOZZLE_INSERT_ONLY_MATERIALS or not isinstance(
                geo, dict):
            return
        if not (self.P_c is not None and float(self.P_c) > 0.0):
            return
        from hrma.analysis.structural_analysis import nozzle_throat_wall_sizing
        from hrma.analysis.transient_ballistics import ThroatErosionModel
        from hrma.data.materials_db import get_material
        t_yanma = float(_isil_maruziyet_suresi_s(
            self, getattr(self, 't_burn_effective', 0.0)
            or getattr(self, 't_b', 0.0) or 0.0))
        if not t_yanma > 0.0:
            return
        model = ThroatErosionModel.for_material(mal)
        hiz_mm_s = float(model.rate_mm_s(float(self.P_c)))
        gerileme_m = hiz_mm_s * t_yanma / 1000.0
        taban_m = float(NozzleDesigner._MIN_WALL_THICKNESS_M)
        t_ek = max(taban_m, gerileme_m)
        r_t = float(self.d_t) / 2.0
        r_gov = r_t + t_ek
        gov_mal = self.chamber_material
        gov_kayit = get_material(gov_mal)
        p_katsayi, sf = structural_design_margin(self.design_safety_factor)
        p_tasarim_pa = float(self.P_c) * 1e5 * p_katsayi
        boyut = nozzle_throat_wall_sizing(
            p_tasarim_pa, r_gov, float(gov_kayit['yield_strength']), sf,
            self.nozzle_type)
        t_gov = max(taban_m, float(boyut['required_throat_thickness_m'])
                    * (1.0 + NOZZLE_HOUSING_SIZING_ROUND_UP_REL))
        ek_kayit = get_material(mal)
        eski_mm = geo.get('wall_thickness')
        geo['nozzle_construction'] = {
            'type': NOZZLE_CONSTRUCTION_INSERT_HOUSING,
            'basis': NOZZLE_INSERT_HOUSING_BASIS,
            'insert': {
                'material_key': mal,
                'material': ek_kayit.get('name', mal),
                'density_kg_m3': float(ek_kayit['density']),
                'thickness_mm': t_ek * 1000.0,
                'erosion_rate_mm_s': hiz_mm_s,
                'erosion_recession_mm': gerileme_m * 1000.0,
                'burn_time_s': t_yanma,
                'thickness_basis': (
                    'total radial throat recession over the burn at the TOP '
                    'of the measured erosion band (ThroatErosionModel: '
                    + str(model.describe().get('band_source') or '')
                    + '), floored at the nozzle manufacturing minimum '
                    f'{taban_m * 1000.0:g} mm; thermal stress of the insert '
                    'and the insulation between insert and housing are NOT '
                    'modelled'),
            },
            'housing': {
                'material_key': gov_mal,
                'material': gov_kayit.get('name', gov_mal),
                'density_kg_m3': float(gov_kayit['density']),
                'thickness_mm': t_gov * 1000.0,
                # T27: bu blok nozul çizilmeden önceki ölçüdür; çizilen
                # gövde ``nozzle_construction.drawn``dadır.
                'required_thickness_mm':
                    float(boyut['required_throat_thickness_m']) * 1000.0,
                'thickness_source': 'stress_rule_at_throat',
                'inner_radius_mm': r_gov * 1000.0,
                'design_pressure_bar': p_tasarim_pa / 1e5,
                'safety_factor_target': sf,
                'stress_concentration_factor':
                    boyut['stress_concentration_factor'],
                'thickness_basis': (
                    'structural_analysis.nozzle_throat_wall_sizing at the '
                    'housing inner radius (throat radius + insert): t = SCF '
                    'x p_design x r x SF / sigma_y, the chamber material '
                    '(HRMA choice: the housing is the aft structural '
                    'continuation of the case), room-temperature yield as '
                    'the nozzle structural check uses'),
            },
            'single_wall_rule_thickness_mm': eski_mm,
        }
        geo['wall_thickness'] = (t_ek + t_gov) * 1000.0
        geo['wall_thickness_basis'] = NOZZLE_CONSTRUCTION_INSERT_HOUSING
        # Tek parça kuralın künye alanları bu çizilen ete AİT DEĞİL: gövde
        # bloğu kendi künyesini taşır; frustum kütlesi tek malzemeyle
        # kurulmuştu, iki parçalı lülede yayımlanmaz.
        geo['wall_sizing_rule'] = (
            'insert (erosion allowance) + structural housing '
            '(structural_analysis.nozzle_throat_wall_sizing at the housing '
            'inner radius); see nozzle_construction')
        geo['wall_safety_factor'] = sf
        geo['estimated_mass'] = None
        geo['estimated_mass_basis'] = (
            'not computed by the nozzle designer for an insert + housing '
            'nozzle; the drawn two-material mass replaces it')

    def _analyze_nozzle_material(self, heat_transfer_results=None):
        """Seçilen lüle/boğaz malzemesinin termal ve erozyon değerlendirmesi.

        v2.6.26 — arayüzdeki 'Nozzle Material' seçicisi bu sürüme kadar
        hiçbir hesaba girmiyordu (grafit / tungsten / bakır seçmek hiçbir
        çıktıyı değiştirmiyordu). Bu fonksiyon o alanı iki gerçek çıktıya
        bağlar:

        1) **Boğaz cidar sıcaklığı ve malzeme sınırı.** Bartz tabanlı eksenel
           profil BOĞAZ istasyonunda çözülür; profil LÜLE malzemesiyle
           koşulur (kamara malzemesiyle değil — ikisi farklı parçadır).
           Soğutma varsayımı arayüzün kendi beyanından gelir
           (NOZZLE_MATERIAL_COOLING; "Copper (Regeneratively Cooled)").
           Denge cidar sıcaklığı malzemenin izin verilen sıcaklığıyla
           karşılaştırılır.

        2) **Erozyon.** Yayımlanmış katsayı bandı OLAN malzemeler için
           (grafit, C-C) ThroatErosionModel ile gerileme hızı ve yanma
           süresince toplam boğaz büyümesi hesaplanır. Bandı olmayan
           malzemede (tungsten) katsayı UYDURULMAZ; 'no published data'
           denir. Soğutmasız metal boğaz için modelin geçerli olmadığı
           açıkça bildirilir.

        Ölçüm gerekçesi: aynı motorda grafit 2971 K denge sıcaklığında
        3300 K sınırının altında kalırken tungsten (2473 K) ve soğutmasız
        bakır (1000 K) sınırı aşar — yani seçim sonucu gerçekten değiştirir.
        """
        from hrma.data.materials_db import get_material

        material = self.nozzle_material
        cooling = NOZZLE_MATERIAL_COOLING.get(material)
        if cooling is None:
            # Tabloda yoksa soğutmasız kabul edilir (konservatif) ve bu
            # varsayım raporda görünür.
            cooling = 'natural'
        try:
            mat = get_material(material)
        except (KeyError, ValueError):
            return {'status': 'not_analyzed',
                    'reason': f"material '{material}' not in materials_db"}

        result = {
            'status': 'analyzed',
            'material': material,
            'material_name': mat.get('name', material),
            'cooling_assumption': cooling,
            'cooling_assumption_basis': (
                'regeneratively cooled (declared by the material selection)'
                if cooling == 'regenerative'
                else 'uncooled heat-sink / radiation-cooled throat'),
            'wall_thickness_mm': self.wall_thickness * 1000.0,
            'wall_thickness_basis': (
                'chamber wall thickness - single source: the user input if '
                'one was supplied, otherwise the structural sizing the '
                'thermal chain consumed (see chamber_wall_policy). The '
                'drawn throat insert and nozzle housing are listed in '
                'nozzle_geometry.nozzle_construction.drawn.'),
            'warnings': [],
        }

        # --- 1. Boğaz termal durumu -----------------------------------------
        # V306/HİBRİT-NOZUL (FİZİK-2 DEVİR 1, S1) — PROFİL MOTORUN GAZIYLA.
        # ÖLÇÜLDÜ (docs/scofield/raw/OH/V306/hibrit-nozul/olcum/once.json,
        # taban 700a67586): bu çağrı yalnız sekiz geometri/akış alanı
        # gönderiyordu; γ, MW, c* ve ışıyan tür kesirleri GİTMİYORDU. Isı
        # modülü bulamadığını kendi genel varsayılanından alıyordu (γ 1,20,
        # MW 24 g/mol, ideal c*, x_H2O 0,25 / x_CO2 0,15) ve profilin kendi
        # künyesi (``gas_properties_basis.assumed_fields``) bunu söylüyordu:
        # yani boğaz hükmü bu motorun değil jenerik bir gazın hükmüydü. Aynı
        # dosyadaki kamara ısı zinciri (``ht_input``) bu alanları v2.6.26'dan
        # beri geçiriyor; lüle zinciri aynı gaz alanlarını AYNI kaynaktan
        # (motorun denge çözümü: ``self.gamma``, ``self.R``, ``self.C_star``,
        # ``x_H2O_chamber``/``x_CO2_chamber``) alır. Molekül ağırlığı ve
        # kesirler yalnız çözüm onları verdiyse gider — uydurma sayı yok;
        # gitmeyen alan profilin künyesinde ADIYLA kalır.
        profil_girdisi = {
            'chamber_pressure': self.P_c,
            'chamber_temperature': self.T_c,
            'chamber_diameter': self.D_ch,
            'chamber_length': self.L,
            'burn_time': _isil_maruziyet_suresi_s(self, self.t_b),
            'mdot_total': self.mdot_total,
            'throat_diameter': self.d_t,
            'nozzle_type': self.nozzle_type,
            'throat_area': self.At,
            'c_star': self.C_star,
            'gamma': self.gamma,
        }
        if getattr(self, 'R', None):
            profil_girdisi['molecular_weight'] = R_UNIVERSAL / self.R
        _x_h2o = getattr(self, 'x_H2O_chamber', None)
        _x_co2 = getattr(self, 'x_CO2_chamber', None)
        if _x_h2o is not None and _x_co2 is not None:
            profil_girdisi['x_H2O'] = float(_x_h2o)
            profil_girdisi['x_CO2'] = float(_x_co2)
        # Ortam sıcaklığı kamara zinciriyle aynı kural: kullanıcı verdiyse o,
        # vermediyse ısı modülünün KENDİ varsayılanı (ikinci sayı yok).
        profil_kwargs = {}
        if self.ambient_temperature is not None:
            profil_kwargs['ambient_temp'] = float(self.ambient_temperature)
        try:
            profile = self.heat_transfer_analyzer.analyze_axial_profile(
                profil_girdisi,
                n_stations=NOZZLE_THERMAL_STATIONS,
                material=material,
                wall_thickness=self.wall_thickness,
                cooling_type=cooling,
                **profil_kwargs,
            )
            i = int(profile['throat_index'])
            t_wall = float(profile['T_wall_eq'][i])
            q_throat = float(profile['q_MW'][i])
            t_recovery = float(profile['T_recovery'][i])
            h_g_bogaz = float(profile['h_g'][i])
            # Bartz σ düzeltmesinin referans soğutulmuş cidarı — profilin
            # h_g dizisini kurduğu TEK tanım (``_design_reference_wall_
            # temperature``: lüle malzemesinin izin sıcaklığı, 0,8·T_aw ve
            # ortam sıcaklığıyla sınırlı). Kamara zincirinin aynı adlı alanı
            # (``heat_transfer_coefficients.gas_side_reference_wall_
            # temperature``) kamara malzemesinindir; ikisi ayrı cidardır.
            # İzin sıcaklığı kayıtta yoksa referans cidar YAYIMLANMAZ (ısı
            # modülünün iç yedeği buraya kopyalanmaz); ortam sıcaklığı
            # verilmediyse profil çağrısının KENDİ varsayılanı imzadan okunur.
            _pmat = self.heat_transfer_analyzer.materials.get(
                profile.get('material')) or {}
            _izin_ref = _pmat.get('allowable_temperature')
            import inspect as _inspect
            _ortam_ref = profil_kwargs.get('ambient_temp', _inspect.signature(
                HeatTransferAnalyzer.analyze_axial_profile).parameters[
                    'ambient_temp'].default)
            h_g_ref_cidar = (
                float(HeatTransferAnalyzer._design_reference_wall_temperature(
                    _izin_ref, t_recovery, _ortam_ref))
                if _izin_ref else None)
        except Exception as exc:  # profil çözülemezse sessiz kalınmaz
            self._fallback_used.append('nozzle_thermal_profile')
            result['throat_thermal'] = {
                'status': 'not_analyzed',
                'reason': f'axial thermal profile failed: {exc}'}
        else:
            # ÖH D37 A2-1 / F-01 + M2 (patch/motor_m2.patch): lüle malzeme
            # eşiği TEK fonksiyondan — merdivenin İZİN basamağı
            # min(allowable_temperature, max_service_temp). Eski okuma alan
            # ADINA bakıyordu (allowable, yoksa max_service_temp); graphite'te
            # 3300 = 3300 (sayı bit-aynı), 4130'da 1000 → 811 olurdu.
            from hrma.data.materials_db import temperature_limits
            allowable = temperature_limits(mat)['allowable_K']
            thermal = {
                'status': 'analyzed',
                'throat_wall_temperature_K': t_wall,
                'gas_recovery_temperature_K': t_recovery,
                'throat_heat_flux_MW_m2': q_throat,
                'allowable_temperature_K': (float(allowable)
                                            if allowable else None),
                # V306/HİBRİT-NOZUL (FİZİK-2 DEVİR 1): LÜLE malzemesiyle
                # kurulmuş boğaz gaz-tarafı katsayısı. Termal FEA köprüsünün
                # h(z) makullük kapısı ağ lüle malzemesiyle çözüldüğünde
                # çapasını buradan okur (kamara malzemesiyle kurulmuş
                # ``heat_transfer_coefficients.gas_side`` lüle cidarını
                # anlatmaz: Bartz σ referans cidara bağlıdır).
                # V306/HİBRİT-NOZUL (kalem 3, CI-FİZİK DEVAM): hükmün HANGİ
                # sıcaklıktan verildiği künyede. Sayı kararlı hâl dengesidir
                # (t → ∞); yanma süresi girmez; geçici cidar sıcaklığının
                # (termal FEA) tutucu üst sınırıdır. Kullanıcıya görünen
                # aşım uyarısı aynı cümleyi EN/TR taşır.
                'temperature_kind': THROAT_THERMAL_TEMPERATURE_KIND,
                'burn_time_used': False,
                'verdict_basis': THROAT_THERMAL_VERDICT_BASIS,
                'throat_h_g_W_m2K': h_g_bogaz,
                'h_g_material': profile.get('material'),
                'gas_side_reference_wall_temperature': h_g_ref_cidar,
                'gas_properties_basis': profile.get('gas_properties_basis'),
                'throat_h_g_basis': (
                    'Bartz gas-side coefficient at the throat station of the '
                    'nozzle axial profile (heat_transfer_analysis.'
                    'analyze_axial_profile h_g), solved with the NOZZLE '
                    "material's design reference cooled wall "
                    "(gas_side_reference_wall_temperature) and the motor's "
                    'own gas (gamma, molecular weight, c* and radiating '
                    'species from the equilibrium solution; origin in '
                    'gas_properties_basis). The chamber chain coefficient '
                    '(heat_transfer_analysis.heat_transfer_coefficients.'
                    'gas_side) belongs to the chamber material and is a '
                    'different wall.'),
            }
            if allowable:
                allowable = float(allowable)
                thermal['temperature_margin_K'] = allowable - t_wall
                thermal['utilization'] = (t_wall / allowable
                                         if allowable > 0 else None)
                thermal['verdict'] = ('SAFE' if t_wall <= allowable
                                      else 'EXCEEDS_ALLOWABLE')
                if t_wall > allowable:
                    result['warnings'].append(_w(
                        'warn.hybrid.nozzle_material_over_temp', 'critical',
                        material=result['material_name'],
                        wall_K=round(t_wall),
                        allowable_K=round(allowable),
                        cooling=cooling))
            else:
                thermal['verdict'] = 'NOT_EVALUATED'
                thermal['reason'] = (
                    'no allowable temperature in the material record')
            result['throat_thermal'] = thermal

        # --- 2. Erozyon ------------------------------------------------------
        from hrma.analysis.transient_ballistics import ThroatErosionModel
        try:
            model = ThroatErosionModel.for_material(material)
        except ValueError as exc:
            # Yayımlanmış bant yok (tungsten) veya soğutmasız metal için
            # model geçersiz (çelik/bakır). Katsayı UYDURULMAZ.
            result['erosion'] = {
                'status': 'no_published_data',
                'reason': str(exc),
                'assumption': 'rigid throat (no erosion applied)',
            }
        else:
            rate_mm_s = model.rate_mm_s(self.P_c)
            recession_mm = rate_mm_s * _isil_maruziyet_suresi_s(self, self.t_b)
            r0 = self.d_t / 2.0
            r1 = r0 + recession_mm / 1000.0
            area_growth = (r1 / r0) ** 2 - 1.0 if r0 > 0 else 0.0
            result['erosion'] = {
                'status': 'analyzed',
                'radial_recession_rate_mm_s': rate_mm_s,
                'total_radial_recession_mm': recession_mm,
                'throat_diameter_initial_mm': self.d_t * 1000.0,
                'throat_diameter_final_mm': 2.0 * r1 * 1000.0,
                'throat_area_growth_fraction': area_growth,
                'coupled_to_performance': False,
                'coupling_note': (
                    'Reported only; the steady-state performance solution '
                    'assumes a rigid throat. Use the transient solver for '
                    'erosion-coupled thrust and pressure histories.'),
                'model': model.describe(),
            }
            if model.warnings:
                result['erosion']['material_warnings'] = list(model.warnings)
        return result

    def _apply_chamber_length_override(self, L_auto, L_grain, L_pre):
        """Kamara boyu ezmesini geometrik kapıdan geçirerek uygular.

        Döndürür: (L_kullanılan, L_post_kullanılan). Ezme yoksa otomatik
        değerler aynen döner.

        Fiziksel alt sınır L_grain + L_pre'dir: yakıt grain'i ve ön-yanma
        odası kamaranın İÇİNDE olmak zorundadır. Altında bir değer verilirse
        sessizce kırpmak yerine ezme REDDEDİLİR ve neden söylenir — çünkü
        kırpılmış bir değer kullanıcının girdiğinden farklı bir motor demektir
        ve kullanıcı bunu ekranda göremez.
        """
        if self.chamber_length_override is None:
            return L_auto, L_auto - L_grain - L_pre
        L_user = self.chamber_length_override
        L_min = L_grain + L_pre
        if L_user < L_min:
            self.design_warnings.append(_w(
                'warn.hybrid.chamber_length_override_too_short', 'warning',
                requested_mm=round(L_user * 1000.0, 1),
                min_mm=round(L_min * 1000.0, 1),
                grain_mm=round(L_grain * 1000.0, 1),
                pre_mm=round(L_pre * 1000.0, 1)))
            return L_auto, L_auto - L_grain - L_pre
        # Ezme kabul edildi: art-yanma odası kalan boydan gelir.
        return L_user, L_user - L_grain - L_pre

    def _gate_choked_throat(self):
        """Boğazın TIKANIK olduğunu doğrular; değilse sayı üretilmez.

        D15/P1B1-04 — TIKANMAMIŞ REJİMDE TAM TASARIM YAYIMLANIYORDU.
        Boğaz ancak Pc/Pa >= ((γ+1)/2)^(γ/(γ−1)) iken tıkanır. Bu koşulun
        altında hem At = ṁ·c*/(Pc·C_D) (calculate() içindeki boyutlandırma)
        hem de C_F için kullanılan alan-Mach bağıntısı (Sutton & Biblarz
        9. baskı Eş. 3-30) TANIMSIZDIR: boğazda M = 1 yoktur, süpersonik
        ıraksak kısım kurulmaz.

        ÖLÇÜLDÜ (docs/scofield/raw/OH/D15/hibrit/a1/once.json, Pa = 1,0 bar,
        γ ≈ 1,136 → kritik oran 1,7322): Pc = 1,0 bar'da ε = 250,000
        (TAVANA dayanmış), d_t = 272,8 mm, d_e = 4313,1 mm — yani 1 kN'luk
        bir motora 4,3 m çıkış çapı — ve TEK uyarı yok. ε(Pc) monoton bile
        değildi (250,000 → 1,2432 → 1,0214 → 1,0100 → 1,0143 → 1,1624),
        oysa eşlenik genişleme oranı Pc/Pa ile monoton artmak zorundadır.
        Bu geometri doğrudan STL/STEP/DXF ihracına ve atölyeye gidiyordu.

        Erişim ürünün KENDİ izin verdiği banttadır: motor_validation.py
        chamber_pressure için [1, 500] bar kabul ediyor, atmospheric_pressure
        için hiçbir bant yok ve varsayılan Pa = 1,0 bar. Bu yüzden kapı
        burada, sayının doğduğu yerde kurulur. Uyarı basıp tasarımı yine
        yayımlamak beyandır, çözüm değildir: yayımlanan çap yanlıştır.
        """
        try:
            gamma = float(self.gamma)
            p_c = float(self.P_c)
            p_a = float(self.P_a)
        except (TypeError, ValueError):
            return
        if not (np.isfinite(gamma) and gamma > 1.0):
            return
        if not np.isfinite(p_a) or p_a <= 0.0:
            # Vakum (Pa = 0): oran sonsuz, boğaz her zaman tıkanık.
            return
        kritik_oran = ((gamma + 1.0) / 2.0) ** (gamma / (gamma - 1.0))
        self.choked_pressure_ratio_required = float(kritik_oran)
        self.choked_pressure_ratio = float(p_c / p_a)
        if self.choked_pressure_ratio >= kritik_oran:
            self.throat_choked = True
            return
        self.throat_choked = False
        raise ValueError(
            f'The nozzle throat is not choked at this operating point, so no '
            f'supersonic nozzle can be sized for it: the chamber pressure is '
            f'{p_c:.4f} bar against an ambient pressure of {p_a:.4f} bar '
            f'(pressure ratio {p_c / p_a:.4f}), but choking requires '
            f'Pc/Pa >= ((gamma+1)/2)^(gamma/(gamma-1)) = {kritik_oran:.4f} '
            f'for gamma = {gamma:.4f}. Below that ratio the throat area '
            f'relation At = mdot*c_star/(Pc*Cd) and the area-Mach thrust '
            f'coefficient (Sutton & Biblarz 9th ed. Eq. 3-30) are undefined, '
            f'so the throat and exit diameters would not be physical. Raise '
            f'chamber_pressure above {kritik_oran * p_a:.4f} bar or lower '
            f'atmospheric_pressure (analyse the motor at altitude).')

    def calculate(self):
        if self._port_layout_error is not None:
            raise self._port_layout_error
        # ÖH D20 / B1-06 (Fable-D17 ŞARTI): önceki koşumun hükümleri düşer.
        self._kosum_hukumlerini_dus()
        self._tank_blowdown_erken = None  # V306/HİBRİT-ÇAPRAZ-2: koşu başına

        # Calculate characteristic velocity
        self.C_star = self._calculate_c_star()

        # Boğaz tıkanma kapısı — buradan SONRAKİ her geometri bağıntısı
        # tıkanık boğaz varsayar (bkz. _gate_choked_throat künyesi).
        self._gate_choked_throat()

        # Calculate expansion ratio if not provided
        if self.epsilon is None:
            self.epsilon = self._calculate_expansion_ratio()
        # ÖH D21 / P15B1-04: λ geometriden gelir ve geometri ε'yi bekler.
        # Kurucuda ε yoksa katalog sabiti künyeli yedek olarak konmuştu;
        # ε çözüldüğü an λ da lüle panelinin kaynağından yeniden çözülür.
        self.lambda_eff = self._resolve_divergence_efficiency()
        
        # Advanced combustion analysis with Cantera (kendi yanma çözücümüz)
        fuel_composition = {self.fuel_type: 100.0}  # Simplified for now
        ox = getattr(self, 'oxidizer_type', None) or 'N2O'
        # v2.6.26 — GENİŞLEME ORANI ARTIK GEÇİRİLİYOR.
        # `analyze_combustion` bu argümanı ZATEN destekliyordu; verilmediğinde
        # çıkış basıncını ISA deniz seviyesine (1,01325 bar) çapalıyor ve bunu
        # `exit_pressure_basis: 'sea_level_default'` ile dürüstçe bildiriyor.
        # Ama hibrit çağrısı hiç göndermediği için "İrtifa Performansı" paneli
        # her zaman "deniz seviyesinde tam genişlemiş nozul" varsayıyordu:
        # ölçüldü, ε 2/4/8/16 süpürüldüğünde sea_level_isp ve vacuum_isp 15
        # hane boyunca SABİT kaldı (191,976 / 211,809 s) ve ε=16'da motor
        # paneli Isp 125,8 s derken irtifa paneli 192,0 s gösteriyordu (%53).
        # Kullanıcı nozul genişlemesini büyütüp irtifa kazancını göremiyordu.
        self._sync_oxidizer_inlet_state()  # B16: giriş durumu yanmaya gider
        combustion_results = self.combustion_analyzer.analyze_combustion(
            fuel_composition, ox, self.OF, self.P_c, None,
            eta_c_star=self.eta_c_star,
            expansion_ratio=self.epsilon,
            # ÖH D24 / P15B1-05: bu ağaç TASARIM noktasıdır (self.OF).
            # Yanıtta kardeşi 'optimum_analysis.analysis' danışma amaçlı
            # OPTİMUM O/F'de duruyor; ikisi artık adıyla ayrılıyor.
            operating_point=OPERATING_POINT_DESIGN,
        )
        # B16: beyanın dürüstlüğü — giriş entalpisi YALNIZ denge (HP) yolunda
        # oda sıcaklığına girer; ampirik zarfa düşülmüşse (ör. yakıtın Hf'si
        # yok) beyan bunu söyler.
        self._combustion_temperature_source = (
            (combustion_results.get('conditions') or {}).get('chamber') or {}
        ).get('temperature_source')

        # Gerçek termodinamik değerler CombustionAnalyzer denge çözümünden alınır.
        # DİKKAT: gamma/MW/sıcaklık 'compositions'->'chamber' altındadır
        # ('conditions'->'chamber' yalnızca {'P','T'} içerir; eski kod yanlış
        # anahtara baktığı için bu güncelleme hiç çalışmıyordu).
        if 'compositions' in combustion_results and 'chamber' in combustion_results['compositions']:
            chamber_data = combustion_results['compositions']['chamber']
            if 'gamma' in chamber_data:
                self.gamma = chamber_data['gamma']  # shifting-equilibrium isentropik üs
            if 'molecular_weight' in chamber_data:
                self.R = self.combustion_analyzer.R_universal / chamber_data['molecular_weight']
            if 'temperature' in chamber_data:
                self.T_c = chamber_data['temperature']  # HP dengesinden alev sıcaklığı

        # --- ÖH D20 / B1-12 · TEK KAYIP KÜMESİ, İKİ GEÇİŞLİ BOYUTLANDIRMA ---
        # ÖLÇÜLDÜ (docs/scofield/raw/OH/D20/fizik/a1/once.json): aynı yanıtta
        # aynı lüle için İKİ C_F ve İKİ Isp yayımlanıyordu ve manşet DAİMA
        # iyimser olandı. Kök sebep ayrılma modeli DEĞİL (D15 iki tarafın
        # ayrılmayı 16 hane özdeş çözdüğünü ölçmüştü) KAYIP KÜMESİYDİ:
        #   manşet C_F  -> yalnız diverjans verimi lambda
        #   lüle paneli -> lambda x eta_friction x eta_2phase x eta_kinetic
        # Ölçülen fark (Pc=30 bar, HTPB/N2O, O/F=6): eps=6,5 +%1,860;
        # eps=12 +%1,794; eps=40 +%2,010; eps=otomatik +%1,872 — manşet Isp
        # sırasıyla 241,16 / 231,24 / 231,24 / 242,45 s.
        #
        # Onarım: manşet C_F artık AYNI kayıp kümesini uygular. Kinetik verim
        # (sonlu-hız kimyası) boğaz çapına bağlıdır, boğaz çapı ise manşet
        # C_F'ten türer; zincir bu yüzden SABİT NOKTAYA yinelenir. Yineleme
        # yalnız (eta_kinetik -> C_F -> Isp -> mdot -> At -> d_t) çekirdeğini
        # kapsar; geometri/uyarı üreten bloklar bir kez, yakınsamış d_t ile
        # koşar. Kayıpsız C_F d_t'den BAĞIMSIZ olduğu için bir kez çözülür
        # (ayrılma uyarısı da böylece bir kez üretilir).
        #
        # Kaynak: Sutton & Biblarz 9. baskı Böl. 3 (düzeltme çarpanları:
        # diverjans, sürtünme, iki-faz, kinetik ayrı ayrı ve ÇARPIM olarak
        # uygulanır); NASA SP-8120. Sıvı motorda aynı küme zaten tek yerden
        # uygulanıyor.
        # --- ÖH D22 / OH-D21-03 · η_kin GERÇEKLEŞEN L* İLE BESLENİR ------
        # ÖLÇÜLDÜ (docs/scofield/raw/OH/D22/hibrit/a1/once.json): kinetik
        # verim İSTENEN L*'ı okuyordu, gerçekleşeni değil. Hibritte port
        # hacmi çoğu zaman istenen L*'ın gerektirdiği hacmi TEK BAŞINA aşar
        # (``chamber_length_source == 'grain_limited'``); o rejimde kamara
        # küçültülemez, yani istenen L* FİİLEN UYGULANMAZ — ama sayı yine de
        # kalış süresine giriyor ve geometriyi oynatıyordu:
        #   l_star = 1 / 2 / 3 m  ->  d_t = 21,8410 / 21,8055 / 21,7836 mm
        #                             L   = 0,69122 / 0,69012 / 0,68944 m
        #                     L*_achieved = 3,55036 / 3,54686 / 3,54470 m
        # Üç koşunun üçü de aynı kamarayı boyutlandırıyor; fark yalnızca
        # ULAŞILAMAYAN bir L*'ın kayıp modeline sızmasından geliyordu
        # (hayalî geometri). Kalış süresi tanımı gereği GERÇEK hacimden
        # gelir: t_res = V_c·ρ_c/ṁ = (V_c/A_t)·ρ_c·c*/P_c = L*_ach·ρ_c·c*/P_c
        # (Sutton & Biblarz 9. baskı Eş. 8-9).
        #
        # Gerçekleşen L* boyutlandırmanın SONUCUDUR (V_c_actual / A_t) ve
        # kayıp kümesi üzerinden boyutlandırmayı besler; zincir bu yüzden
        # SABİT NOKTAYA yinelenir. Yineleme daralmalıdır (ölçülen daralma
        # çarpanı ~1/680: girdideki %67'lik fark çıktıda %0,098'e iniyor),
        # bu yüzden birkaç geçişte kapanır. Yakınsamazsa FAIL-CLOSED.
        #
        # Yan etki disiplini: her geçiş uyarı/hüküm üretebilir. Hüküm defteri
        # (gate, quantity) anahtarıyla ÜZERİNE YAZAR (``_hukum_kaydet``), bu
        # yüzden kendiliğinden son geçişi tutar. ``design_warnings`` düz bir
        # listedir; ara geçişlerin ekledikleri SİLİNİR, yalnız yakınsayan
        # geçişin uyarıları kalır (kullanıcıya giden kanal budur).
        _cf_kullanici_girdisi = self.CF
        _l_star_kin = float(self.L_star)
        _ls_yakinsadi = False
        _ls_onceki_fark = None
        for _ls_gecis in range(1, HYBRID_KINETIC_LSTAR_MAX_PASSES + 1):
            _uyari_isareti = len(self.design_warnings)
            self.CF = _cf_kullanici_girdisi
            eta_friction_manset = NOZZLE_FRICTION_EFFICIENCY_DEFAULT
            # Hibrit egzozu gaz fazıdır: yoğuşmuş faz kesri 0 -> eta_2phase = 1,0.
            # Sayı UYDURULMAZ; panelin kullandığı kesirle aynı kaynaktan gelir.
            eta_two_phase_manset = 1.0
            kayip_yineleme = {
                'friction_efficiency': float(eta_friction_manset),
                'two_phase_efficiency': float(eta_two_phase_manset),
            }
            if self.CF is None:
                cf_kayipsiz = self._calculate_thrust_coefficient()
                d_t_tahmin = None
                eta_kin = 1.0
                kin_diag = None
                yakinsadi = False
                for _gecis in range(1, HYBRID_LOSS_SIZING_MAX_PASSES + 1):
                    eta_kin, kin_diag = self._kinetic_efficiency(
                        combustion_results, throat_diameter=d_t_tahmin,
                    characteristic_length=_l_star_kin)
                    eta_kayip = (eta_friction_manset * eta_two_phase_manset
                                 * float(eta_kin))
                    cf_yeni = float(cf_kayipsiz) * eta_kayip
                    isp_yeni = cf_yeni * self.C_star / self.g0
                    mdot_yeni = self.F / (self.g0 * isp_yeni)
                    at_yeni = (mdot_yeni * self.C_star
                               / (self.P_c * 1e5 * THROAT_DISCHARGE_COEFFICIENT))
                    d_t_yeni = 2.0 * np.sqrt(at_yeni / np.pi)
                    if d_t_tahmin is not None and abs(
                            d_t_yeni / d_t_tahmin - 1.0) <= HYBRID_LOSS_SIZING_TOL:
                        d_t_tahmin = d_t_yeni
                        yakinsadi = True
                        break
                    d_t_tahmin = d_t_yeni
                if not yakinsadi:
                    # FAIL-CLOSED: yakınsamayan bir boyutlandırma yayımlanmaz.
                    raise ValueError(
                        f'The hybrid sizing loop that resolves the kinetic '
                        f'efficiency together with the throat diameter did not '
                        f'converge in {HYBRID_LOSS_SIZING_MAX_PASSES} passes '
                        f'(relative throat-diameter change still above '
                        f'{HYBRID_LOSS_SIZING_TOL:g}); no thrust coefficient is '
                        f'published for this operating point.')
                self.CF_lossless = float(cf_kayipsiz)
                self.CF = float(cf_kayipsiz) * (
                    eta_friction_manset * eta_two_phase_manset * float(eta_kin))
                kayip_yineleme.update({
                    'kinetic_efficiency': float(eta_kin),
                    'thrust_coefficient_lossless': float(cf_kayipsiz),
                    'loss_product': float(eta_friction_manset
                                          * eta_two_phase_manset * float(eta_kin)),
                    'passes': int(_gecis),
                    'converged': True,
                    'throat_diameter_m': float(d_t_tahmin),
                    'basis': (
                        'headline thrust coefficient = lossless CF (Sutton & '
                        'Biblarz 9th ed. Eq. 3-30 with the divergence factor on '
                        'the momentum term, Eq. 3-34) times the SAME loss set the '
                        'nozzle panel applies (friction x two-phase x kinetic). '
                        'The kinetic efficiency depends on the throat diameter, '
                        'which depends on the headline coefficient, so the pair '
                        'is iterated to a fixed point; the loop does not '
                        'converge silently - it raises'),
                })
            else:
                # Kullanıcı C_F verdiyse o sayı OLDUĞU GİBİ kullanılır (kayıp
                # kümesi ikinci kez uygulanmaz); kinetik verim yine de panel için
                # çözülür ve künyede kaynağı yazılır.
                eta_kin, kin_diag = self._kinetic_efficiency(
                combustion_results,
                characteristic_length=_l_star_kin)
                self.CF_lossless = None
                kayip_yineleme.update({
                    'kinetic_efficiency': float(eta_kin),
                    'thrust_coefficient_lossless': None,
                    'loss_product': None,
                    'passes': 0,
                    'converged': True,
                    'throat_diameter_m': None,
                    'basis': ('user-supplied thrust coefficient: the loss set is '
                              'NOT applied a second time on top of it'),
                })
            self.headline_loss_set = kayip_yineleme
            self.kinetic_efficiency_headline = float(eta_kin)
            self.kinetic_diagnostics_headline = kin_diag

            # Calculate specific impulse FIRST (before mass flow)
            self.Isp = self.CF * self.C_star / self.g0
        
            # Calculate mass flow rates using correct rocket equation
            # F = mdot * g0 * Isp => mdot = F / (g0 * Isp)
            self.mdot_total = self.F / (self.g0 * self.Isp)
        
            # Split mass flow between oxidizer and fuel
            self.mdot_ox = self.mdot_total * self.OF / (1 + self.OF)
            self.mdot_f = self.mdot_total / (1 + self.OF)
        
            # Calculate throat geometry using correct formula
            # At = mdot * C* / (Pc * CD) — C_D sözleşmesinin boyutlandırma ucu
            # (tanım ve tek kaynak: THROAT_DISCHARGE_COEFFICIENT künyesi).
            CD = THROAT_DISCHARGE_COEFFICIENT
            self.At = self.mdot_total * self.C_star / (self.P_c * 1e5 * CD)  # m²
            self.d_t = 2 * np.sqrt(self.At / np.pi)
        
            # Calculate exit geometry
            self.Ae = self.At * self.epsilon
            self.d_e = 2 * np.sqrt(self.Ae / np.pi)
        
            # Calculate chamber volume
            self.V_c = self.L_star * self.At
        
            # Design fuel grain
            self._design_fuel_grain()
        
            # Calculate chamber dimensions
            if self.chamber_diameter_input > 0:
                # Kullanıcının kamara çapı KORUNUR; son portların bu zarfa
                # sığdığı ``_design_fuel_grain`` içindeki kapıda sınandı
                # (sığmıyorsa GrainEnvelopeError -> 422). Artık yakıt
                # aşağıda gerçek alanlardan yayımlanır.
                self.D_ch = self.chamber_diameter_input
            else:
                # v3.0.1 kulvar P — grain dış çapı = yanma sonu port zarfı
                # (N = 1: D_son + 2·t; N >= 2: tek halka). Eski kaynaksız
                # 1,5·√N·D_son kuralı SÖKÜLDÜ; gerekçe, ölçüm ve dayanak
                # ``GRAIN_RESIDUAL_WEB_DEFAULT_MM`` künyesinde.
                self.D_ch = self._grain_outer_diameter_m()
            # v2.5.2 (Codex bulgusu hybrid:827) — SON kapı: grain portu sarmalı.
            # Yüklenen yakıt kütlesi (π/4)·(D_ch² − D_port_ilk²)·L_grain ile
            # hesaplandığından D_ch <= D_port_ilk durumunda NEGATİF kütle çıkar.
            # Time-marching girişindeki doğrulama bunu zaten reddeder; burası
            # kullanıcı kamara çapı vermeyip portun beklenmedik biçimde büyüdüğü
            # yolları da kapatır. Sessiz kırpma YOK — açık hata.
            if self.D_ch <= self.D_port_initial:
                raise ValueError(
                    f"Chamber diameter {self.D_ch * 1000:.1f} mm is not larger "
                    f"than the initial port diameter "
                    f"{self.D_port_initial * 1000:.1f} mm; the fuel grain would "
                    f"have negative volume. Increase the chamber diameter or "
                    f"reduce the port diameter / oxidizer mass flux."
                )
            # --- Kamara boyu (v2.5.2 L* modeli) ---
            # ESKİ MODEL: L = max(4·V_c/(π·D_ch²), L_grain). Hibritte grain boyu
            # neredeyse her zaman baskın olduğundan max(...) daima L_grain'i
            # seçiyor ve L* girdisi geometriyi HİÇ değiştirmiyordu (kullanıcı
            # şikayeti: "L* geometriyi değiştirmiyor").
            #
            # YENİ MODEL — hibrit kamara üç bölümden oluşur:
            #     L = L_grain + L_pre + L_post
            #   L_pre  : ön-yanma odası (pre-combustion chamber). Enjektör
            #            püskürtmesinin gelişmesi ve akışın düzelmesi için
            #            standart mühendislik ölçüsü ~0.5·D_ch.
            #   L_post : art-yanma odası (post-combustion chamber). Karışmamış
            #            yakıt/oksitleyicinin yanmasını tamamlaması için gereken
            #            EK hacimden gelir: L* karakteristik boyu toplam kamara
            #            hacmini (V_c = L*·At) belirler; portun içerdiği hacim
            #            düşülünce kalan hacim art-yanma odasına verilir.
            # Böylece L* ARTTIKÇA kamara boyu ölçülebilir biçimde artar.
            # Kaynak: Sutton & Biblarz 9. baskı Böl. 8/16; Chiaverini & Kuo,
            # "Fundamentals of Hybrid Rocket Combustion and Propulsion" (2007),
            # ön/art-yanma odası boyutlandırma pratiği.
            A_ch = np.pi / 4.0 * self.D_ch ** 2
            L_pre = PRE_CHAMBER_D_FACTOR * self.D_ch
            D_port_avg = 0.5 * (self.D_port_initial + self.D_port_final)
            # Bütün portlar: eskiden N portlu tanede tek portun hacmi sayılıyordu
            # (ulaşılan L* ve art oda boyu yanlış çıkıyordu; N = 1'de bit-aynı).
            V_port_avg = self.port_count * (
                np.pi / 4.0 * D_port_avg ** 2 * self.L_grain)
            if self.port_grain is not None:     # yarı yanmış kesit, bütün portlar
                V_port_avg = self.port_grain.flow_area_m2(0.5) * self.L_grain
            L_post_raw = (self.V_c - V_port_avg) / A_ch if A_ch > 0 else 0.0
            L_post = float(np.clip(L_post_raw,
                                   POST_CHAMBER_D_FACTOR_MIN * self.D_ch,
                                   POST_CHAMBER_D_FACTOR_MAX * self.D_ch))
            L_auto = self.L_grain + L_pre + L_post
            # v2.6.26: "Chamber Length Override (mm)" alanı bu sürüme kadar
            # tamamen ölüydü (arayüzde vardı, hiçbir yere gitmiyordu). Artık
            # L* ile türetilen boyu ezer; geometrik alt sınır kapısı
            # _apply_chamber_length_override içinde.
            self.L, L_post = self._apply_chamber_length_override(
                L_auto, self.L_grain, L_pre)
            self.L_pre_chamber = L_pre
            self.L_post_chamber = L_post
            self.chamber_length_auto = L_auto
            # v2.6.26 — ETİKET ÜÇÜNCÜ DURUMU DA SÖYLÜYOR.
            # Eskiden yalnız iki değer vardı ve ezme yoksa her koşuda
            # 'l_star_derived' yazıyordu. Oysa hibritte port hacmi çoğu zaman
            # istenen L*'ın gerektirdiği hacmi TEK BAŞINA aşar; o durumda art-yanma
            # odası geometrik alt sınıra kelepçelenir ve kamara boyu fiilen
            # GRAIN UZUNLUĞUNDAN gelir, L*'tan değil. Ölçüldü: varsayılan koşuda
            # L_post/D_ch tam 0,3000 (alt sınırın kendisi) çıkarken etiket hâlâ
            # "L* ile türetildi" diyordu. l_star_note bu durumu zaten dürüstçe
            # anlatıyordu ama makinece okunan alan yanlış cevap veriyordu.
            if abs(self.L - L_auto) > 1e-9:
                self.chamber_length_source = 'user_override'
            elif abs(L_post - POST_CHAMBER_D_FACTOR_MIN * self.D_ch) < 1e-9:
                self.chamber_length_source = 'grain_limited'
            elif abs(L_post - POST_CHAMBER_D_FACTOR_MAX * self.D_ch) < 1e-9:
                self.chamber_length_source = 'post_chamber_clamped_high'
            else:
                self.chamber_length_source = 'l_star_derived'

            # GERÇEKLEŞEN L*: hibritte port hacmi tek başına büyük olduğundan
            # istenen L* çoğu zaman geometrik alt sınırın ALTINDA kalır; bu
            # durumda kamara küçültülemez ve gerçekleşen L* istenenden büyüktür.
            # Sessiz kalmak yerine dürüstçe raporlanır (kullanıcı "L* hiçbir şeyi
            # değiştirmiyor" derken tam olarak bu kelepçeyi görüyordu).
            V_chamber_actual = V_port_avg + (L_pre + L_post) * A_ch
            self.V_c_actual = V_chamber_actual
            self.L_star_achieved = (V_chamber_actual / self.At
                                    if self.At > 0 else self.L_star)
            # Not: bu durum hibritlerde KURALDIR (port hacmi büyüktür), bu yüzden
            # her koşuda uyarı üretmek gürültü olur; bilgi sonuç sözlüğüne not
            # olarak konur ve arayüz gösterir.
            if self.L_star_achieved > self.L_star * 1.02:
                self.l_star_clamped_high = False
                self.l_star_note = (
                    f"Requested L* = {self.L_star:.2f} m is below the volume the "
                    f"grain port geometry already provides; achieved L* is "
                    f"{self.L_star_achieved:.2f} m. Increase L* above that value "
                    f"to lengthen the post-combustion chamber."
                )
            elif self.L_star_achieved < self.L_star * 0.98:
                # --- ÖH D23 / OH-D22-01 · ÜST TARAFTA DA NOT YAZILIR ------
                # Kırpma İKİ yönde de oluyordu ama not YALNIZ küçük tarafta
                # yazılıyordu: büyük tarafta kullanıcının sayısı yanıt
                # ağacının üç yerinde yankılanıp not BOŞ kalıyordu (ölçüldü:
                # l_star = 1e3 ve 1e9 -> achieved 6,385 m, note ""). Boş
                # beyan, beyanın hiç olmamasıdır. Tavan bir literatür bandı
                # DEĞİL, bu kamaranın kendi geometrisidir: art-yanma odası
                # POST_CHAMBER_D_FACTOR_MAX x D_ch'te kelepçelenir.
                self.l_star_clamped_high = True
                self.l_star_note = (
                    f"Requested L* = {self.L_star:.2f} m is above the volume "
                    f"this chamber can enclose: the post-combustion chamber "
                    f"is clamped at {POST_CHAMBER_D_FACTOR_MAX:g} x the "
                    f"chamber diameter ({self.D_ch * 1000.0:.1f} mm), so the "
                    f"achieved L* is {self.L_star_achieved:.2f} m. The "
                    f"requested value was NOT applied."
                )
            else:
                self.l_star_clamped_high = False
                self.l_star_note = ''

            _l_star_ach = float(self.L_star_achieved)
            _ls_fark = (abs(_l_star_ach / _l_star_kin - 1.0)
                        if _l_star_kin > 0.0 else 0.0)
            if _ls_fark <= HYBRID_KINETIC_LSTAR_TOL:
                _ls_yakinsadi = True
                # BİT-KARARLILIK. Tolerans karşılandıktan sonra da, sayı
                # değişmeyi bırakana kadar yinelenir. Sebep ölçüldü: aynı
                # geometrik tabana çarpan iki koşum (l_star = 1 ⟷ 2 m) 1e-11
                # toleransında durunca kamara boyunda 4,5e-15 m'lik bir YOL
                # FARKI bırakıyordu (0,6891707442737663 ⟷ ...618). Fark
                # gürültü tabanının (1e-12) altındadır ama iki koşum AYNI
                # kamarayı boyutlandırdığı için aynı sayıyı vermelidir.
                # İlerleme durursa (son-bit salınımı) döngü yine kapanır.
                if (_l_star_ach == _l_star_kin
                        or (_ls_onceki_fark is not None
                            and _ls_fark >= _ls_onceki_fark)):
                    break
            del self.design_warnings[_uyari_isareti:]
            _ls_onceki_fark = _ls_fark
            _l_star_kin = _l_star_ach
        if not _ls_yakinsadi:
            # FAIL-CLOSED: kapanmayan bir kamara/kayıp zinciri yayımlanmaz.
            raise ValueError(
                f'The hybrid sizing loop that resolves the achieved '
                f'characteristic length L* together with the kinetic '
                f'efficiency did not converge in '
                f'{HYBRID_KINETIC_LSTAR_MAX_PASSES} passes (relative L* '
                f'change still above {HYBRID_KINETIC_LSTAR_TOL:g}); no '
                f'chamber geometry is published for this operating point.')
        self.l_star_kinetic_passes = int(_ls_gecis)
        self.l_star_kinetic_input_m = float(_l_star_kin)

        # --- Grain/kamara narinlik (L/D) uyarısı (v2.6.27, yol haritası) ---
        # TEŞHİS KANITI: varsayılan girdiler L/D ≈ 19,7'lik bir boru üretiyor
        # ve kullanıcıya hiçbir uyarı çıkmıyordu (ölçüm GRAIN_LD_WARN_THRESHOLD
        # sabitinin başındaki yorumda). Kamara L/D her zaman grain L/D'den
        # büyüktür (L = L_grain + ön + art oda); ikisi de raporlanır ki
        # kullanıcı hangi büyüklüğün eşiği aştığını görsün.
        #
        # Uyarı kodu 'warn.' önekiyle sözlük sözleşmesine bağlıdır: EN/TR
        # karşılıkları hrma/static/js/i18n_common.js'te durur (ilk sürümde
        # sözlük dosyası başka bir değişikliğin kapsamındayken geçici bir
        # 'fallback' metniyle ve motor önekiyle yayımlanmıştı; 2026-08-04'te
        # sözlük kayıtları eklendi, kod warn. önekine taşındı, fallback
        # kaldırıldı).
        grain_ld = (self.L_grain / self.D_ch) if self.D_ch > 0 else 0.0
        chamber_ld = (self.L / self.D_ch) if self.D_ch > 0 else 0.0
        if max(grain_ld, chamber_ld) > GRAIN_LD_WARN_THRESHOLD:
            ld_uyari = _w('warn.hybrid.grain_slenderness_high', 'warning',
                          grain_ld=round(float(grain_ld), 1),
                          chamber_ld=round(float(chamber_ld), 1),
                          threshold=GRAIN_LD_WARN_THRESHOLD)
            self.design_warnings.append(ld_uyari)

        self._internal_web_warning()
        # Calculate propellant masses
        self.m_ox = self.mdot_ox * self.t_b
        # Yakıt kütlesi grain geometrisinden (denetim bulgusu #6):
        # m_f = rho_f · (π/4) · (D_final² − D_initial²) · L_grain.
        # Eski mdot_f·t_b değeri grain'in fiilen ürettiği kütleyle
        # eşitlenmiyordu (3-4 kat tutarsızlık).
        self.m_f = self.m_f_grain
        self.m_total = self.m_ox + self.m_f
        # OPUS DENETİM DÜZELTMESİ (major): m_f YANAN yakıttır; grain dış
        # çapı kamara iç çapına kadar döküldüğünden YÜKLENEN yakıt daha
        # büyüktür (yanmayan sliver kalır). İkisi ayrı raporlanır ki araç
        # kütle bütçesi (yüklenen) ile performans bütçesi (yanan)
        # karıştırılmasın.
        # D15/P1B1-01: PORT SAYISI. Yanan kütle (``m_f_grain``) N'i
        # kullanıyordu, yüklenen kütle KULLANMIYORDU — aynı fonksiyon
        # çiftinde N bir kez var bir kez yoktu. N portlu grain'de kamara
        # kesitinden N tane port kesiti düşülür:
        #     m_f_loaded = rho_f · (π/4) · (D_ch² − N·D_port_ilk²) · L_grain
        # N=1'de ifade eskisiyle BİREBİR aynıdır.
        # Ölçülen sapma (F=3 kN, t_b=8 s, O/F=2,5, Pc=25 bar, D_i=30 mm):
        # N=2 +%10,47 · N=4 +%20,46 · N=7 +%28,29 — sayı
        # ``fuel_mass_loaded`` ve ``key_dimensions.total_mass_kg`` ile
        # YAYIMLANIYORDU.
        # v3.0.1 kulvar P — ARTIK YAKIT GERÇEK ALANDAN, FARKTAN DEĞİL:
        #     m_artık = rho_f · (π/4) · (D_o² − N·D_son²) · L_grain
        # Yanan kütle (``m_f_grain``) ve yüklenen kütle ayrı ayrı alan
        # ifadelerinden geldiği için yüklenen = yanan + artık DENKLİĞİ bir
        # sınamadır, tanım değildir (bekçi tests/test_v301_port_kamara_*).
        # Terimlerin pozitifliği zarf kapısıyla garantidir: son portlar
        # D_o'ya sığar (N = 1: D_son + 2t <= D_o; N >= 2: k(N)·D_son + 2t
        # <= D_o ve k(N) > √N olduğundan N·D_son² < D_o²). Otomatik
        # boyutlandırmada N = 1, t = 0 için D_o = D_son bit-özdeş olduğundan
        # artık kütle TAM 0 çıkar.
        D_o = self.D_ch
        self.m_f_loaded = self.rho_f * np.pi / 4.0 * (
            D_o ** 2 - self.port_count * self.D_port_initial ** 2
        ) * self.L_grain
        self.m_f_residual = self.rho_f * np.pi / 4.0 * (
            D_o ** 2 - self.port_count * self.D_port_final ** 2
        ) * self.L_grain
        if self.port_grain is not None:
            self.m_f_loaded = self.port_grain.fuel_loaded_kg()
            self.m_f_residual = self.port_grain.fuel_residual_kg()
        self.fuel_sliver_fraction = (
            self.m_f_residual / self.m_f_loaded
            if self.m_f_loaded > 0 else 0.0)
        
        # ÖH D20 / B1-12: yanma çözümü ve gerçek (gamma, R, T_c) aktarımı
        # BOYUTLANDIRMANIN ÖNÜNE alındı (yukarı taşındı) — manşet C_F'in
        # kayıp kümesi kinetik verimi içerdiği için o verim boğaz
        # çapından ÖNCE çözülmek zorunda. ``combustion_results`` bu
        # noktada zaten hazırdır.
        
        # Advanced nozzle design — gerçek yanma değerlerini (gamma, R, T_c)
        # geçir; aksi halde design_nozzle eski hardcoded 1.25/300/3000'e düşer
        # ve CF/Isp motorun geri kalanıyla tutarsız olur (entegrasyon gap fix).
        # v2.6.26 — İKİ ÖLÇÜLMÜŞ KOPUKLUK burada kapatıldı:
        #
        # 1) contraction_area_ratio geçirilmiyordu: lüle tasarımcısı kendi
        #    varsayılanına (A_c/A_t = 2.25) düşüyor, kullanıcının daralma
        #    oranı yakınsak kontura hiç ulaşmıyordu. Aynı yanıtta iki farklı
        #    daralma oranı görünüyordu.
        # 2) wall_material geçirilmiyordu: cidar kalınlığı/kütlesi ne seçilirse
        #    seçilsin ÇELİKTEN (7850 kg/m³, 250 MPa) hesaplanıyordu. Kullanıcı
        #    tungsten seçtiğinde sonuçta 'nozzle_material: tungsten' yazarken
        #    lüle kütlesi çelik yoğunluğundan çıkıyordu. nozzle_design.py:730
        #    bu hatayı kendi yorumunda tarif etmiş ama çağıran düzeltilmemişti.
        #
        # 3) (v2.6.26, ikinci tur) wall_safety_factor ve kinetic_efficiency
        #    geçirilmiyordu:
        #    - Lüle cidarı DAİMA malzeme kaydının kendi emniyet katsayısıyla
        #      (çelikte 4,0) boyutlanıyordu; kullanıcının 'Safety Factor'
        #      girdisi hazne cidarına uygulanırken lüleye hiç ulaşmıyordu.
        #      ÖLÇÜLDÜ: safety_factor=2,0 ile wall_safety_factor 4,0 kaldı.
        #    - Kinetik (sonlu-hız kimyası) verimi imza varsayılanı 0,995'te
        #      sabitti; oysa AYNI büyüklük sıvı motorda gerçekten hesaplanıyor
        #      (liquid_rocket_engine._kinetic_efficiency -> KineticEfficiency).
        _cr, _ = self._resolve_contraction_ratio()
        # ÖH D20 / B1-12: kinetik verim İKİNCİ kez çözülmez — manşet kayıp
        # kümesinin sabit-nokta yinelemesinde çözülen değer TEK kaynaktır
        # (yakınsamış boğaz çapıyla hesaplanmıştır). Sürtünme verimi de aynı
        # tanım noktasından geçirilir, imza varsayılanına bırakılmaz.
        eta_kin = self.kinetic_efficiency_headline
        kin_diag = self.kinetic_diagnostics_headline
        nozzle_results = self.nozzle_designer.design_nozzle(
            self.At, self.epsilon, self.P_c, self.P_a, self.nozzle_type,
            gamma=self.gamma, R_specific=self.R, T_chamber=self.T_c,
            contraction_area_ratio=_cr,
            wall_material=getattr(self, 'nozzle_material', None),
            wall_safety_factor=self._nozzle_designer_safety_factor(),
            kinetic_efficiency=eta_kin,
            friction_efficiency=NOZZLE_FRICTION_EFFICIENCY_DEFAULT,
        )
        self._publish_nozzle_wall_margin(nozzle_results)
        # Kinetik verimin NEREDEN geldiği çıktıda taşınır (sıvı motordaki
        # 'kinetic' teşhis bloğuyla aynı sözleşme). Çözülemediğinde eta=1,0
        # ve 'not_modelled' denir — sessizce 0,995 uydurulmaz.
        try:
            nozzle_results['performance']['kinetic'] = kin_diag
        except (KeyError, TypeError):
            pass
        # V306/HİBRİT-MODEL (M-HIBRIT-22): basınç kabuğu olmayan lüle
        # malzemesinde (grafit) lüle = EK (ısıl/erozyon) + YAPISAL GÖVDE.
        # V306/HİBRİT-ÇAPRAZ-2 ek tur: boşalma çözümü ısıl zincirden ÖNCE.
        self._tank_blowdown_erken = _tank_blowdown_solution(self)
        self._apply_nozzle_insert_housing(nozzle_results)

        # --- ÖH D20 / B1-12 · AYNI LÜLENİN İKİ C_F'İ: ARTIK TEK KAYIP KÜMESİ
        # D15 kalemin ilk yarısını (iki BAĞIMSIZ ayrılma modeli) çürütmüştü:
        # iki taraf ayrılmayı 16 hane özdeş çözüyor. Ayakta kalan yarı KAYIP
        # KÜMESİYDİ ve D20'de kapatıldı — manşet C_F artık lüle panelinin
        # uyguladığı kümenin AYNISINI uygular (yukarıdaki sabit-nokta
        # yinelemesi). Ölçülen etki (Pc=30 bar, HTPB/N2O, O/F=6):
        #   eps      manşet/panel farkı        manşet Isp [s]
        #   6,5      +%1,8601 -> -%0,0652      241,162 -> 236,616
        #   12       +%1,7940 -> -%0,2454      231,239 -> 226,620
        #   40       +%2,0102 -> -%0,2454      231,239 -> 226,144
        #   otomatik +%1,8716 -> +%0,0038      242,452 -> 238,017
        # Manşet artık iyimser olan DEĞİL, kötümser olan taraftır.
        #
        # GERİYE KALAN fark ölçülmüş ve adlandırılmıştır (kayıt aşağıda):
        #  1) lambda'nın UYGULAMA YERİ. Sutton & Biblarz 9. baskı Denk. 3-34
        #     diverjans çarpanını YALNIZ momentum itkisine uygular
        #     (F = lambda*mdot*v2 + (p2-p3)*A2); manşet böyle yapar, lüle
        #     paneli lambda'yı basınç-itki terimi DÂHİL tüm C_F ile çarpar.
        #     Ölçülen: -%0,0690 (eps=6,5), -%0,2818 (12), -%0,4879 (40),
        #     0 (adapte genleşme; basınç terimi zaten sıfır).
        #  2) lambda'nın KAYNAĞI. Manşet katalog sabitini (konik 0,983),
        #     panel konturun geometrik değerini ((1+cos15°)/2 = 0,9829629)
        #     kullanır: +%0,0038.
        #  3) Ayrılmış bantta iki tarafın ayrılma-istasyonu C_F'ini kuruş
        #     biçimi (eps_sep ile eps_effective) son hanelerde ayrışır.
        # Bunların üçü de nozzle_design.py'nin sahasıdır ve bu aşamada
        # AÇILMADI; kayıt sayıyı yayımlar, ÇÖZDÜĞÜNÜ İDDİA ETMEZ.
        try:
            _np = nozzle_results.get('performance') or {}
            _cf_panel = _np.get('thrust_coefficient_actual')
            _cf_manset = getattr(self, 'CF', None)
            if (_cf_panel is not None and _cf_manset is not None
                    and float(_cf_panel) > 0.0):
                _kume_panel = 1.0
                for _ad_k in ('friction_efficiency', 'two_phase_efficiency',
                              'kinetic_efficiency'):
                    _v = _np.get(_ad_k)
                    if _v is not None and float(_v) > 0.0:
                        _kume_panel *= float(_v)
                _kume_manset = (self.headline_loss_set or {}).get(
                    'loss_product')
                _lam_h = float(getattr(self, 'lambda_eff', 0.0) or 0.0)
                _lam_p = float(_np.get('divergence_efficiency') or 0.0)
                _bagil = 100.0 * (float(_cf_manset) / float(_cf_panel) - 1.0)
                self.thrust_coefficient_cross_check = ({
                    'gate': 'thrust_coefficient_loss_set_consistency',
                    'status': ('pass' if abs(_bagil)
                               <= HYBRID_CF_CROSS_CHECK_TOL_PCT
                               else 'out_of_band'),
                    'tolerance_percent': float(
                        HYBRID_CF_CROSS_CHECK_TOL_PCT),
                    # --- ÖH D25 / OH-Z5-02 · EŞİĞİN KAYNAĞI ADIYLA -------
                    # Bu sayı kapının SÖZLEŞMESİDİR, bir hesabın sonucu
                    # değil: girdiyle oynamaması beklenen davranıştır.
                    # Tek tanım noktası HYBRID_CF_CROSS_CHECK_TOL_PCT
                    # (bu dosya, :597) ve ölçülen büyüklük kardeş
                    # 'relative_gap_percent' alanıdır — o CANLIDIR
                    # (Katman B sarsımında sabit yaprak listesinde YOK).
                    'tolerance_percent_basis': (
                        'declared gate threshold, not a computed result: '
                        'single definition point '
                        'hybrid_rocket_engine.HYBRID_CF_CROSS_CHECK_TOL_PCT. '
                        'The measured quantity this gate judges is the '
                        'sibling relative_gap_percent.'),
                    'quantity': 'thrust_coefficient',
                    'value': float(_cf_manset),
                    'panel_value': float(_cf_panel),
                    'relative_gap_percent': _bagil,
                    'unit': '-',
                    'source': ('headline cf (this motor chain) vs '
                               'nozzle_design.performance.'
                               'thrust_coefficient_actual (nozzle module)'),
                    'loss_set_headline': _kume_manset,
                    'loss_set_panel': float(_kume_panel),
                    'loss_sets_identical': (
                        _kume_manset is not None
                        and abs(float(_kume_manset) / float(_kume_panel) - 1.0)
                        <= 1e-12),
                    'divergence_efficiency_headline': _lam_h or None,
                    'divergence_efficiency_panel': _np.get(
                        'divergence_efficiency'),
                    'divergence_efficiencies_identical': (
                        _lam_h > 0.0 and _lam_p > 0.0
                        and abs(_lam_h / _lam_p - 1.0) <= 1e-12),
                    # ÖH D23 / P15B1-04 — KAPANDI. Kalan iki kök de ölçüldü
                    # ve kapatıldı; kapanan kökü "kalan" diye yayımlamak
                    # yalan olurdu, bu yüzden liste ARTIK BOŞ olabilir ve
                    # kapanan kökler ayrı bir alanda kayıt altındadır.
                    # Eşik YENİ SAYI DEĞİLDİR: kapının kendi toleransının
                    # binde biri (1e-6 %, yani 1e-8 bağıl). Ölçülen kayan
                    # nokta tabanı 1e-11 bağıl mertebesinde, en küçük GERÇEK
                    # model farkı ise %0,0458 idi - eşik ikisinin arasında
                    # dört kat büyüklük payıyla durur.
                    'remaining_causes': (
                        [] if abs(_bagil) <= HYBRID_CF_CROSS_CHECK_TOL_PCT * 1e-3
                        else [
                        'unresolved: the two chains no longer differ by any '
                        'named model term; a gap above the floating-point '
                        'floor means one of the two sides was changed without '
                        'the other',
                    ]),
                    'closed_causes': [
                        'divergence factor application point (Sutton & '
                        'Biblarz 9th ed. Eq. 3-34: lambda on the momentum '
                        'thrust alone, never on the pressure thrust) - the '
                        'nozzle panel used to apply it to the FULL '
                        'coefficient; closed in D23/P15B1-04. Measured gap '
                        'before: -0.0458% (eps=4), +0.0883% (6.5), +0.2827% '
                        '(12), +0.4733% (40), +0.5793% (100).',
                        'divergence factor SOURCE (headline read a catalogue '
                        'constant, panel read the contour geometry); closed '
                        'in D21/P15B1-04, measured +0.0038%.',
                        'loss set (friction x two-phase x kinetic) carried by '
                        'the headline only; closed in D20/B1-12, measured '
                        'up to +2.0102%.',
                        'separated band: the two sides build the '
                        'separation-station coefficient from their own area '
                        'ratio solution - measured identical to the '
                        'floating-point floor once the application point was '
                        'unified (2.2e-16 absolute at eps = 12, 40, 100).',
                    ],
                    'basis': (
                        'Both numbers describe the SAME nozzle of this run, '
                        'both solve flow separation identically (measured '
                        'identical to 16 digits), both apply the SAME loss '
                        'set (friction x two-phase x kinetic, since D20) and '
                        'both now read the SAME divergence efficiency from '
                        'the contour geometry (since D21 / P15B1-04: the '
                        'headline used to read a catalogue constant that did '
                        'not move with the expansion ratio; measured 24 of 24 '
                        '(type, eps) points diverging, up to 2.0253%). Since D23 '
                        'both also apply the divergence factor at the SAME '
                        'place (momentum thrust only, Eq. 3-34), so the two '
                        'coefficients agree to the floating-point floor; what '
                        'has been closed is listed in closed_causes and '
                        'anything still open in remaining_causes. Neither '
                        'side is the optimistic one any more.'),
                })
        except (TypeError, ValueError, ZeroDivisionError):
            pass

        # Altitude performance — uq_mode'da atlanır (danışma tablosu; ana
        # çıktıları beslemez, MC örneğinde gereksiz maliyet — ARGE spec 6.2)
        altitude_performance = None
        if not self.uq_mode:
            altitudes = [0, 1000, 5000, 10000, 15000, 20000]  # m
            altitude_performance = self.combustion_analyzer.calculate_altitude_performance(
                {
                    'chamber_pressure': self.P_c,
                    'gas_constants': combustion_results['performance']['gas_constants'],
                    'conditions': combustion_results['conditions'],
                    'performance': combustion_results['performance'],
                    # ÖH D22 / B3-13(c): doğru addan okunur (üretici artık
                    # 'chamber_gamma' yayımlıyor); anahtar adı irtifa
                    # tablosunun kendi sözleşmesidir, orada değişmedi.
                    'gamma_avg': combustion_results['performance'][
                        'chamber_gamma'],
                    'mdot_total': self.mdot_total,
                    # T33 (2026-08-03): irtifa tablosu artık motorun TESLİM
                    # ETTİĞİ deniz seviyesi itkisine çapalanır. Bu alan
                    # olmadan tablo lüle kayıplarını hiç uygulamıyor ve
                    # 0 km'de manşetin 1000 N'u yerine ideal 1033,02 N
                    # yazıyordu (%3,45; Isp'de 192,04 s ↔ manşet 185,90 s).
                    'thrust_sea_level': self.F,
                    # V307/TEK-TANIM kalem 5: satır C_F'i başlıkla TEK tanım
                    # (F/(P_c·A_t)); eski F/(ṁ·c*_ideal) = C_F·η_c* idi.
                    'thrust_coefficient': self.CF,
                    # V306/HİBRİT-MODEL kalem 6 (UÇUŞ-2 devri): TEK çıkış
                    # alanı — lülenin geometrisi (A_e = ε·A_t, yanıttaki
                    # ``exit_area``); çapa teslim itkisinin ait olduğu
                    # TASARIM ortam basıncı (``atmospheric_pressure``),
                    # 101 325 Pa değil. Böylece F_vak = F + p_tasarım·A_e
                    # ve ``nozzle_loss_model.exit_area_m2`` = ``exit_area``.
                    'exit_area_m2': float(self.Ae),
                    'thrust_reference_pressure_pa': float(self.P_a) * 1e5,
                    # V307/HİBRİT-ORTAM (S1): satır başına ayrılma ölçütü
                    # motorun aşırı genişleme denetimiyle AYNI çıkış
                    # basıncından (İrtifa Profili de bunu okur).
                    'separation_exit_pressure_bar':
                        self._separation_exit_pressure_bar(
                            combustion_results),
                },
                altitudes
            )

        # Optimum O/F ratio — oksitleyiciyi 'ox' (self.oxidizer_type) ile geçir
        # (denetim bulgusu #294). Eski 'N2O' sabiti LOX/H2O2 motorlarında yanlış
        # kimya/stokiyometri kullanıp optimum O/F'yi ve max Isp'yi kaydırıyordu
        # (HTPB stok. O/F: N2O~7-8, LOX~2). combustion analyzer adı .lower() ile
        # normalize ettiğinden n2o motorlarında sonuç değişmez (test güvenli).
        # uq_mode'da bu DANIŞMA amaçlı arama atlanır (profilde tek hesabın
        # ~%70'i); nominal koşudan enjekte edilen sonuç varsa o kullanılır.
        if self.uq_mode:
            optimum_of = self._precomputed_optimum_of
        else:
            # v2.6.26 — GENİŞLEME ORANI OPTİMUM O/F ARAMASINA DA GEÇİYOR.
            # Ana çağrı (yukarıda) ε'yi alıyordu ama bu arama almıyordu:
            # her O/F noktası çıkış istasyonunu ISA deniz seviyesine
            # çapalıyor, dolayısıyla ε=16 seçen kullanıcının optimum O/F
            # tablosu hâlâ ε≈1 koşullarında hesaplanıyordu. ÖLÇÜLDÜ
            # (HTPB/N2O, Pc=20 bar): ε yokken O/F* = 6,845 ve çıkış basıncı
            # 1,01325 bar SABİT; ε=4 -> O/F* = 6,661 / 0,9567 bar;
            # ε=16 -> O/F* = 7,841 / 0,1613 bar. Aynı yanıtta iki çelişkili
            # genişleme varsayımı vardı.
            # B16: arama motorun giriş durumuyla koşar. Modül düzeyi optimum
            # önbelleğinin anahtarı giriş imzasını TAŞIR (2. tur Ş-5:
            # ``CombustionAnalyzer.optimum_of_inlet_signature``); 1. turdaki
            # önbelleği geçici boşaltan yalıtım bağlamı eşzamanlı isteklerde
            # yarışa açıktı ve kaldırıldı.
            self._sync_oxidizer_inlet_state()
            # V306/HİBRİT-SAYI (M-HIBRIT-5 + M-HIBRIT-23): optimumun TEK
            # tanımı (``combustion_analysis.OPTIMUM_OF_DEFINITION_BASIS``) —
            # tasarım ortamındaki ideal Isp, kullanıcının ε'su (yoksa her
            # O/F'de P_e = P_a); arama bandı çiftin tek O/F bandı
            # (``hybrid_of_band``). "Optimumu Bul" ucu aynı çağrıyı yapar.
            optimum_of = self.combustion_analyzer.find_optimum_of_ratio(
                fuel_composition, ox, self.P_c,
                of_range=hybrid_of_band(ox, self.fuel_type)['band'],
                expansion_ratio=self._epsilon_user,
                ambient_pressure=float(self.P_a),
            )

        # Total impulse to thrust at altitudes — uq_mode'da atlanır (danışma)
        thrust_altitude_analysis = None
        if not self.uq_mode and hasattr(self, 'I_total') and self.I_total > 0:
            altitudes_thrust = [0, 1000, 5000, 10000, 15000, 20000]  # m
            thrust_altitude_analysis = self.combustion_analyzer.calculate_thrust_at_altitudes(
                self.I_total, {
                    'performance': combustion_results['performance'],
                    'conditions': combustion_results['conditions'],
                    'chamber_pressure': self.P_c,
                    'burn_time': self.t_b,
                    # T33: debi ARTIK Isp'den türetilmiyor, çözücüden geliyor
                    # (eski türetme 0,5312 kg/s veriyordu, çözücününki
                    # 0,548540 kg/s — aynı motor için iki farklı kütle akışı).
                    'mdot_total': self.mdot_total,
                    # V306/HİBRİT-MODEL kalem 6: kardeş tabloyla aynı alan
                    # ve aynı çapa (tek tanım).
                    'exit_area_m2': float(self.Ae),
                    'thrust_reference_pressure_pa': float(self.P_a) * 1e5,
                    'separation_exit_pressure_bar':
                        self._separation_exit_pressure_bar(
                            combustion_results),
                }, altitudes_thrust
            )

        # V307/ORTAM-TEK kalem 4: tasarım ortamının satırı başlığın KENDİSİ
        # (iki tablo; 0 m satırıysa tablonun ``sea_level_isp``ı da).
        for _tablo, _anahtar in ((altitude_performance, 'altitude_performance'),
                                 (thrust_altitude_analysis,
                                  'thrust_altitude_data')):
            if not isinstance(_tablo, dict):
                continue
            for _satir in bind_design_row_isp_to_headline(
                    _tablo.get(_anahtar), 'pressure', PA_PER_BAR, 'isp',
                    float(self.P_a) * PA_PER_BAR, self.Isp):
                if (float(_satir.get('altitude', float('nan'))) == 0.0
                        and 'sea_level_isp' in _tablo):
                    _tablo['sea_level_isp'] = _satir['isp']

        return self._with_front_flange_wall(
            combustion_results, nozzle_results, altitude_performance,
            optimum_of, thrust_altitude_analysis)

    def _with_front_flange_wall(self, *cozum):
        """Cidarı HRMA seçtiyse ön flanşın çizilebildiği cidara çıkarır.

        3.1.0 (T4, karar 3). Önce bugünkü kural koşar; çizilen montajda ön
        flanş yoksa ``hybrid_front_flange.thinnest_wall`` en ince uygun cidarı
        bulur ve ısı–yapı–sonuç adımı O cidarla yeniden koşar (tek cidar:
        ısı, yapı, kütle ve CAD aynı sayıyı okur). Üst sınır gerilme kuralının
        istediği etin ``WALL_LIMIT_FACTOR`` katıdır; aşılırsa cidar değişmez,
        ``warn.hybrid.head_joint_not_in_dry_mass`` uyarısı kalır ve flanşı
        tutacak cidar ``front_flange.needed_wall_mm``de yazar (kullanıcı o
        değeri kendisi girebilir).
        """
        defter = ('design_warnings', '_fallback_used', 'design_gate_checks')
        once = {ad: list(getattr(self, ad, None) or []) for ad in defter}
        evreler = dict(getattr(self, '_defter_evreleri', None) or {})
        self._front_flange_wall_m = None
        if self.uq_mode or self.wall_thickness_user_supplied:
            return self._solve_wall_and_compile(*cozum)
        import copy
        from hrma.analysis import hybrid_front_flange as hff
        # Sonuç adımı nozul sözlüğünü yerinde günceller; ikinci geçiş ilk
        # hâliyle başlar.
        ilk = copy.deepcopy(cozum)
        sonuc = self._solve_wall_and_compile(*cozum)
        cidar_mm = float(self.wall_thickness) * 1000.0
        kural_mm = self.wall_thickness_policy['required_wall_thickness_mm']
        try:
            aranan = hff.thinnest_wall(sonuc, cidar_mm,
                                       kural_mm * hff.WALL_LIMIT_FACTOR)
        except (ValueError, KeyError, TypeError, ArithmeticError,
                AttributeError, IndexError, StopIteration):
            return sonuc    # montaj kurulamadı: nedeni kütle adımında yazılır
        if aranan is None:
            return sonuc
        if aranan['wall_mm'] is None:
            sonuc['chamber_wall_policy']['front_flange'] = dict(
                aranan, drawable=False)
            if aranan['needed_wall_mm'] is not None and isinstance(
                    sonuc.get('warnings'), list):
                sonuc['warnings'].append(_w(
                    'warn.hybrid.front_flange_needs_wall', 'info',
                    needed_mm=aranan['needed_wall_mm'],
                    wall_mm=round(cidar_mm, 2)))
            return sonuc
        for ad, deger in once.items():
            setattr(self, ad, deger)
        self._defter_evreleri = evreler
        self._front_flange_wall_m = aranan['wall_mm'] / 1000.0
        sonuc = self._solve_wall_and_compile(*ilk)
        sonuc['chamber_wall_policy']['front_flange'] = dict(
            aranan, drawable=True, wall_without_flange_mm=cidar_mm)
        return sonuc

    def _solve_wall_and_compile(self, combustion_results, nozzle_results,
                                altitude_performance, optimum_of,
                                thrust_altitude_analysis):
        """Isı–yapı–cidar sabit noktası ve sonuç sözlüğü."""
        self.structural_analyzer.chamber_minimum_thickness_m = max(
            WALL_THICKNESS_SIZED_MIN_M, self._front_flange_wall_m or 0.0)
        # Isı transferi analizi
        #
        # v2.6.25 DÜZELTMESİ — ÜÇ KULLANICI GİRDİSİ BURAYA HİÇ ULAŞMIYORDU.
        # Bu çağrıda malzeme 'steel_4130', cidar 5 mm ve soğutma 'natural'
        # SABİT YAZILMIŞTI. Hibrit sayfasındaki "Chamber Material",
        # "Wall Thickness" ve "Include Cooling Channels" seçicileri
        # serileştirilip sunucuya gidiyor, ama termal model onları hiç
        # görmüyordu: kullanıcı Inconel 718 + 8 mm cidar + radyal kanal seçse
        # bile hesap 5 mm 4130 çelik ve soğutmasız yapılıyordu.
        #
        # Sonucu sessiz değildi, YANLIŞTI: soğutucu tarafı film katsayısı
        # doğal taşınımda 25 W/m²K'dır, yani ısıyı dışarı atacak yol yok
        # sayılır. Denge cidar sıcaklığı adyabatik alev sıcaklığına yapışıyor
        # (warn.thermal.wall_pinned_adiabatic) ve GERÇEKÇİ HER TASARIM
        # "cidar eriyor" kritiği veriyordu. Kullanıcı soğutma ekleyerek bunu
        # düzeltmeye çalıştığında ekranda hiçbir şey değişmiyordu.
        #
        # Not: arayüzün 'steel_304' değeri materials_db'de yoktu (kayıt adı
        # 'ss_304'); takma ad v2.6.25'te eklendi, aksi hâlde varsayılan
        # malzeme seçimi burada çözülemezdi.
        # v2.6.26 — SÖZLEŞME BOŞLUĞU KAPATILDI. Bu çağrı yalnız altı anahtar
        # gönderiyordu; ısı modülü bulamadığı büyüklükleri KENDİ genel
        # varsayılanlarından türetiyordu ve motorun gerçek çözümüyle
        # çelişiyordu (ölçüldü, aynı koşu):
        #     c*     motor 1325,00 m/s  <-> ısı modülü 1251,38 m/s  (-%5,6)
        #     boğaz  motor   48,69 mm   <-> ısı modülü   46,85 mm   (-%3,8)
        #     gamma  motor    1,2378    <-> ısı modülü    1,20      (varsayılan)
        #     MW     motor   20,94 g/mol<-> ısı modülü   24,0       (varsayılan)
        # Bileşik Bartz etkisi ~%20 h_g sapması; ayrıca termal panelin
        # gösterdiği boğaz çapı nozul panelininkiyle çelişiyordu.
        # Aynı dosyadaki _analyze_nozzle_material çağrısı boğaz çapını ZATEN
        # doğru geçiriyordu — yani sözleşme bir çağrıda kurulu, diğerinde
        # atlanmıştı.
        ht_input = {
            'chamber_pressure': self.P_c,
            'chamber_temperature': self.T_c,
            'chamber_diameter': self.D_ch,
            'chamber_length': self.L,
            'burn_time': _isil_maruziyet_suresi_s(self, self.t_b),
            'mdot_total': self.mdot_total,
            'throat_diameter': self.d_t,
            'throat_area': self.At,
            'c_star': self.C_star,
            'gamma': self.gamma,
        }
        # V306/TERMAL-KONTUR DEVİR: ıslak alan integrali konturun TAMAMI
        # üzerinde alınır; çıkış çapı ve lüle tipi verilmezse ısı modülü
        # örnekleyicinin JENERİK lülesine düşer (generic_defaults_used =
        # ['exit_diameter', 'nozzle_type']) ve PDF 'Cooling Requirement'
        # güvertenin motor konturlu ısı gücünden ayrışır. Ölçüldü (örnek
        # hibrit, konik): exit_diameter + nozzle_type ile ıslak lüle alanı
        # yayımlanan konturla 1e-16 bağılda aynı.
        if getattr(self, 'd_e', None):
            ht_input['exit_diameter'] = float(self.d_e)
        if isinstance(getattr(self, 'nozzle_type', None), str) and self.nozzle_type:
            ht_input['nozzle_type'] = self.nozzle_type
            # 3.0.6 ana model (9 Kas): örnekleyici kontur açılarını
            # ``nozzle_angles``tan okur; yayımlanan blokla aynı açılar
            # (_lule_aci_blogu) — çan/parabolik hibritte ısı zinciri ile
            # güvertenin ıslak alanı ancak böyle aynı konturdan çıkar.
            ht_input['nozzle_angles'] = _lule_aci_blogu(self.nozzle_type)
        # Tasarımcının kontur bloğu (yakınsak/ıraksak parametreleri; Rao çan
        # ve parabolik açıları ε'a bağlı). ``points`` bilerek GEÇİRİLMEZ:
        # yayımlanan kontur _compile_results'ta aynı örnekleyiciyle aynı
        # alanlardan kurulur; ısı modülü de aynı canlı örneklemeyi yapar.
        # Ölçüldü (9 Kas): çap + açı + bu blok → üç lüle tipinde yayımlanan
        # kontur noktalarıyla 1e-12 içinde AYNI; blok olmadan çan/parabolik
        # farklıydı (ıslak lüle alanı 0,0230 ⟷ 0,0207 m²).
        _tasarimci_kontur = (nozzle_results or {}).get('contour')
        if isinstance(_tasarimci_kontur, dict):
            ht_input['nozzle_contour'] = {
                k: v for k, v in _tasarimci_kontur.items() if k != 'points'}
        # Molekül ağırlığı: R spesifikten türetilir (M = R_evrensel/R).
        # Yoksa GÖNDERİLMEZ — ısı modülü kendi Bartz tahminine düşer ve bunu
        # kendi içinde beyan eder; buradan uydurma bir sayı geçirmek yasak.
        if getattr(self, 'R', None):
            ht_input['molecular_weight'] = R_UNIVERSAL / self.R
        # ÖH D17 / OH-Z5-02: ışıyan tür mol kesirleri (yukarıdaki denge
        # çözümünden). Çözüm kurulamadıysa GÖNDERİLMEZ — ısı modülü kendi
        # varsayılanına düşer ve bunu ``radiation_composition_source``
        # alanında beyan eder. İkisi birlikte geçer ya da hiçbiri geçmez:
        # tek kesirle Leckner çifti eksik kalır.
        _x_h2o = getattr(self, 'x_H2O_chamber', None)
        _x_co2 = getattr(self, 'x_CO2_chamber', None)
        if _x_h2o is not None and _x_co2 is not None:
            ht_input['x_H2O'] = float(_x_h2o)
            ht_input['x_CO2'] = float(_x_co2)
        # v2.6.26 — ORTAM SICAKLIĞI TEK KAYNAK. Kullanıcı bir değer verdiyse
        # o geçirilir; vermediyse ısı modülünün KENDİ varsayılanı kullanılır
        # (buradan ikinci bir sayı uydurulmaz). Aşağıda yapısal modüle
        # geçirilen değer, ısı modülünün fiilen kullandığı sayıdan geri
        # okunur — eskiden burada 300,0 K SABİT yazılıydı ve tek motor
        # sonucunda iki farklı ortam sıcaklığı (293,15 K ısı / 300 K yapısal)
        # dolaşıyordu.
        ht_kwargs = {}
        if self.ambient_temperature is not None:
            ht_kwargs['ambient_temp'] = float(self.ambient_temperature)

        # v3.0.1 (V301/H-termal): son yapısal girdinin kasa koruması
        # kullanıp kullanmadığı (``_yapisal_kosumu`` künyeyi buna göre yazar).
        kasa_korumasi = {'uygulandi': False, 'basis': None}

        def _isi_kosumu(cidar_m):
            """Isı zincirini VERİLEN cidarla koşar (tek çağrı noktası)."""
            return self.heat_transfer_analyzer.analyze_heat_transfer(
                ht_input,
                material=self.chamber_material,
                wall_thickness=float(cidar_m),
                cooling_type=self.cooling_type,
                **ht_kwargs
            )

        def _yapisal_girdi(isi_sonucu, isi_cidar_m=None):
            """Yapısal analiz girdisini kurar; ısı sonucu varsa cidar
            sıcaklıkları ve FİİLEN kullanılan ortam sıcaklığı ondan okunur.

            chamber_temperature GEÇİLMELİ; aksi halde structural modülü
            ortam (300 K) varsayıp termal gerilme=0 ve mukavemet
            deratingi=yok ile çalışır, emniyet faktörünü tehlikeli şekilde
            yüksek gösterir (entegrasyon gap fix). Isı sonucu yoksa T_c'den
            konservatif tahmin devrede kalır — o dal artık yalnız cidar
            boyutlandırmasının TOHUM adımında kullanılır.
            """
            girdi = {
                'chamber_pressure': self.P_c,
                'chamber_temperature': self.T_c,
                'chamber_diameter': self.D_ch,
                'chamber_length': self.L,
                'throat_diameter': self.d_t,
                'nozzle_type': self.nozzle_type,
                'burn_time': _isil_maruziyet_suresi_s(self, self.t_b),
                # v2.6.26: EKSENEL İTKİ YÜKÜ. structural_analysis.py:523
                # burkulma kontrolü bunu `motor_data['thrust']` diye okuyor;
                # anahtar eksikken her motorda 0 N geliyor ve NASA SP-8007
                # burkulma kontrolü fiilen kapalı kalıyordu.
                'thrust': self.F,
            }
            # Ortam sıcaklığı ısı modülünün FİİLEN kullandığı değerden geri
            # okunur (tek kaynak; eskiden burada 300,0 K SABİT yazılıydı ve
            # tek motor sonucunda iki farklı ortam sıcaklığı dolaşıyordu).
            ortam = None
            try:
                ortam = float(
                    isi_sonucu['design_parameters']['ambient_temperature'])
            except (KeyError, TypeError, ValueError):
                ortam = self.ambient_temperature
            if ortam is not None:
                girdi['ambient_temperature'] = float(ortam)
            # 3.1.0 (T18): ön kapak, çizilen oksitleyici kubbesiyle aynı
            # basıncı tutar (enjektörün önündeki besleme basıncı).
            _p_kapak = self._head_feed_pressure_bar()
            if _p_kapak is not None:
                girdi['head_pressure_bar'] = _p_kapak
            # v3.0.1 (V301/H-termal) — KAMARA BÖLGELERİ. Bütün bölgeler
            # korunuyorsa (yakıt bloğu altı: beyanlı koruma; ön/son yanma
            # odası: HRMA'nın boyutlandırdığı astar) yapısal zincirin kasa
            # sıcaklığı bölgelerin BEYANLI sıcaklığıdır; çıplak cidarın
            # kararlı adyabatik sıcaklığı akma/yorulmayı DÜŞÜRMEZ. Koşul
            # sağlanmazsa aşağıdaki eski yol AYNEN çalışır (fail-closed).
            kasa_korumasi['uygulandi'] = False
            if isi_sonucu is not None:
                bolgeler = self._chamber_wall_zones_block(
                    isi_sonucu,
                    self._thermal_protection_block(
                        isi_sonucu, yalniz_kamara_astari=True)
                    .get('chamber_liner'))
                if bolgeler.get('all_zones_protected'):
                    T_kasa = float(
                        bolgeler['structural_casing_temperature_K'])
                    girdi['wall_temperature_hot'] = T_kasa
                    girdi['wall_temperature_cold'] = T_kasa
                    # Referans cidar sözleşmesi (V3 yapi-sf Ş2) korunur:
                    # gradyan sıfırdır, ölçekleme sonucu değiştirmez.
                    if isi_cidar_m is not None:
                        girdi['wall_temperature_reference_thickness'] = \
                            float(isi_cidar_m)
                    kasa_korumasi['uygulandi'] = True
                    kasa_korumasi['basis'] = bolgeler[
                        'structural_casing_temperature_basis']
                    return girdi
            # ISI -> YAPISAL ZİNCİR (Dalga 0, 2026-07-14): ısı analizinin
            # hesapladığı GERÇEK iç/dış cidar sıcaklıkları geçirilir;
            # structural_analysis._estimate_wall_delta_T bunları birinci
            # öncelikle okur.
            try:
                cidar = isi_sonucu['wall_analysis']
                t_hot = float(cidar['inner_temperature'])
                t_cold = float(cidar['outer_temperature'])
                if np.isfinite(t_hot) and np.isfinite(t_cold) and t_hot > 0:
                    girdi['wall_temperature_hot'] = t_hot
                    girdi['wall_temperature_cold'] = max(t_cold, 0.0)
                    # V3 yapi-sf: sıcaklıkların HESAPLANDIĞI cidar. Yapısal
                    # boyutlandırma ısıl gradyanı (sabit akı, ΔT ∝ t) bu
                    # cidardan boyutlandırdığı cidara ölçekler; böylece
                    # "kalınlaşan cidar daha büyük ısıl gerilme taşır"
                    # boyutlandırmanın İÇİNDE hesaba katılır.
                    if isi_cidar_m is not None:
                        girdi['wall_temperature_reference_thickness'] = \
                            float(isi_cidar_m)
            except (KeyError, TypeError, ValueError):
                pass
            return girdi

        # V301 CAD-2 / KABUL K4 (27 Eki) — YAPISAL LÜLE = ÇİZİLEN LÜLE.
        # ÖLÇÜLDÜ (örnek hibrit, ``docs/scofield/raw/OH/V301/bilinen/cad2/
        # once_sf.json``): yapısal analiz boğazı KAMARA malzemesiyle
        # (ss_304, 215 MPa) boyutlandırıp 2,5063 mm ve totolojik SF 4,0
        # yayımlıyordu; çizilen, tartılan ve dışa aktarılan lüle ise grafit
        # ve 7,1846 mm (``nozzle_geometry.wall_thickness``). İmalat kapısı
        # beş dışa aktarımı ``sf_wall_mismatch`` ile reddediyordu. Yapısal
        # analiz artık ÇİZİLEN lüleyi (kendi malzemesi + yayımlanan eti)
        # DOĞRULAR; et yayımlanmamışsa eski boyutlandırma yolu aynen kalır.
        _luleyi_dogrula = {}
        try:
            _lule_et_mm = float(nozzle_results['geometry']['wall_thickness'])
        except (KeyError, TypeError, ValueError):
            _lule_et_mm = float('nan')
        _yapim = (nozzle_results.get('geometry') or {}).get(
            'nozzle_construction')
        if isinstance(_yapim, dict) and _yapim.get('type') == \
                NOZZLE_CONSTRUCTION_INSERT_HOUSING:
            # V306/HİBRİT-MODEL (M-HIBRIT-22): basıncı GÖVDE taşır; yapısal
            # analiz gövdeyi kendi malzemesi, kalınlığı ve iç yarıçapıyla
            # doğrular (grafit ek basınç kabuğu olarak değerlendirilmez).
            _gov = _yapim['housing']
            _luleyi_dogrula = {
                'actual_throat_thickness': _gov['thickness_mm'] / 1000.0,
                'actual_throat_thickness_source': (
                    'nozzle_geometry.nozzle_construction.housing.thickness_mm '
                    '(the pressure-bearing structural housing outside the '
                    'graphite insert; the insert is not a pressure shell)'),
                'nozzle_material': _gov['material_key'],
                'nozzle_shell_inner_radius': (
                    _gov['inner_radius_mm'] / 1000.0),
                # V306/HİBRİT-ÇAPRAZ (kalem 2): gövdeyi HRMA boyutlandırdı
                # (gerilme kuralı ya da imalat tabanı); denetim kazanılmış
                # SF'yi hesaplar, kullanıcı doğrulaması saymaz.
                'nozzle_thickness_sized_by_hrma': True,
                'nozzle_minimum_thickness': float(
                    NozzleDesigner._MIN_WALL_THICKNESS_M),
            }
        elif np.isfinite(_lule_et_mm) and _lule_et_mm > 0:
            _luleyi_dogrula = {
                'actual_throat_thickness': _lule_et_mm / 1000.0,
                'actual_throat_thickness_source': (
                    'nozzle_geometry.wall_thickness (the drawn nozzle wall, '
                    'basis: ' + str(nozzle_results['geometry'].get(
                        'wall_thickness_basis')) + ')'),
                'nozzle_material': self.nozzle_material,
                # Çizilen eti lüle tasarımcısı boyutlandırdı (HRMA).
                'nozzle_thickness_sized_by_hrma': True,
                'nozzle_minimum_thickness': float(
                    NozzleDesigner._MIN_WALL_THICKNESS_M),
            }

        def _yapisal_kosumu(isi_sonucu, gercek_cidar_m, isi_cidar_m=None):
            """Yapısal analizi koşar (tek çağrı noktası).

            v2.6.26 — iki kopukluk burada kapalı kalır: kullanıcının kamara
            malzemesi ve tasarım SF hedefi her koşuda geçirilir;
            ``actual_wall_thickness`` verilirse modül DOĞRULAMA (verify)
            kipinde, verilmezse BOYUTLANDIRMA (size) kipindedir.
            """
            # Karar K6: tek katsayı, işletme basıncında (nozulla aynı kural).
            p_katsayi, sf_hedef = structural_design_margin(
                self.design_safety_factor)
            sonuc = self.structural_analyzer.analyze_structure(
                _yapisal_girdi(isi_sonucu, isi_cidar_m),
                material=self.chamber_material,
                design_pressure_factor=p_katsayi,
                design_safety_factor=sf_hedef,
                actual_wall_thickness=gercek_cidar_m,
                **_luleyi_dogrula,
            )
            _dp = sonuc.get('design_parameters') if isinstance(
                sonuc, dict) else None
            if isinstance(_dp, dict):
                _dp['design_pressure_factor_basis'] = \
                    HYBRID_DESIGN_MARGIN_BASIS
                _dp['design_safety_factor'] = sf_hedef
                _dp['design_safety_factor_source'] = safety_factor_source(
                    self.design_safety_factor)
            # v3.0.1 (V301/H-termal): sıcaklığın KAYNAĞI adıyla — modül
            # çağıranın verdiği çifti 'heat_transfer_module' diye etiketler;
            # burada çift bölge beyanından geldi, ısı modülünden değil.
            ta = sonuc.get('thermal_analysis') if isinstance(
                sonuc, dict) else None
            if kasa_korumasi['uygulandi'] and isinstance(ta, dict):
                ta['wall_temperature_source'] = \
                    CASING_TEMPERATURE_SOURCE_ZONES
                ta['casing_temperature_basis'] = kasa_korumasi['basis']
            return sonuc

        # --- CİDAR SÖZLEŞMESİ (bebek-Scofield F5-1): TEK KAYNAK -------------
        # Eski akış ısı zincirini sessiz 0,005 m ile koşuyor, yapısal zincir
        # ise kendi boyutlandırdığı cidarı (ölçülen örnekte 18,79 mm)
        # çiziyordu; "çizilen cidarda SF = 2,152" ısı zincirinin hiç
        # görmediği bir cidara aitti. Ölçülen gerçek: aynı örnekte çizilen
        # cidar KENDİ termal durumuyla değerlendirilince SF_total 0,941'e
        # düşüyor — eski çift-cidar durumu tehlikeyi MASKELİYORDU.
        if self.wall_thickness_user_supplied:
            # YOL A — kullanıcının AÇIKÇA verdiği cidar kazanır: ısı zinciri
            # onunla koşar, yapısal taraf DOĞRULAMA kipine geçer.
            heat_transfer_results = _isi_kosumu(self.wall_thickness)
            structural_results = _yapisal_kosumu(heat_transfer_results,
                                                 self.wall_thickness,
                                                 self.wall_thickness)
            self.wall_thickness_policy = {
                'policy': 'user_supplied',
                'wall_thickness_m': float(self.wall_thickness),
                'wall_thickness_mm': float(self.wall_thickness) * 1000.0,
                'sizing_iterations': None,
                'sizing_residual_rel': None,
                'converged': True,
                'wall_set_by': WALL_SET_BY_USER,
            }
        else:
            # YOL B — cidarın TEK kaynağı yapısal boyutlandırmadır ve ısı
            # zinciri onu TÜKETİR. İki zincir birbirine bağlıdır (ısı(t) →
            # cidar sıcaklıkları → dayanım derating'i → boyutlandırılan t),
            # bu yüzden sabit noktaya YİNELENİR. Sessiz 5 mm yok.
            #
            # Tohum: ısı verisi OLMADAN boyutlandırma (yapısal modülün kendi
            # beyanlı konservatif T_c tahmini). Tohum yalnız ilk ısı
            # koşumunun cidarını verir; yayımlanan sonuç döngünün son
            # (ısı, yapısal) çiftidir.
            tohum = _yapisal_kosumu(None, None)
            try:
                cidar_m = float(
                    tohum['chamber_analysis']['recommended_thickness']) / 1000.0
            except (KeyError, TypeError, ValueError):
                cidar_m = float('nan')
            if not (np.isfinite(cidar_m) and cidar_m > 0):
                # BEYANLI RET: boyutlandırma yoksa ısı zinciri 0,005 m'ye
                # düşmez — bir cidar uydurmak bu bulgunun ta kendisiydi.
                raise ValueError(
                    'chamber wall thickness could not be determined: no '
                    'wall_thickness was supplied and the structural sizing '
                    'did not produce a usable thickness. Supply '
                    'wall_thickness (m) explicitly; the thermal chain does '
                    'NOT fall back to a silent 5 mm default.')
            yineleme = 0
            kalinti_rel = None
            heat_transfer_results = None
            structural_results = None
            for yineleme in range(1, WALL_SIZING_MAX_ITERS + 1):
                heat_transfer_results = _isi_kosumu(cidar_m)
                structural_results = _yapisal_kosumu(heat_transfer_results,
                                                     None, cidar_m)
                cidar_yeni_m = float(
                    structural_results['chamber_analysis']
                    ['recommended_thickness']) / 1000.0
                if not (np.isfinite(cidar_yeni_m) and cidar_yeni_m > 0):
                    raise ValueError(
                        'chamber wall sizing produced a non-physical '
                        f'thickness ({cidar_yeni_m!r} m) at iteration '
                        f'{yineleme}; the run is rejected instead of '
                        'falling back to an assumed wall.')
                kalinti_rel = abs(cidar_yeni_m - cidar_m) / cidar_m
                if cidar_yeni_m == cidar_m:
                    # Bit-eşit sabit nokta: yayımlanan ısı ve yapısal
                    # cidarları AYNI sayıdır (ölçüldü: örnek motor 2. adımda
                    # bit-eşit oturuyor).
                    break
                cidar_m = cidar_yeni_m
            if kalinti_rel is not None and kalinti_rel > WALL_SIZING_REL_TOL:
                # Sessiz kabul yok: kalıntı beyan edilir ve uyarılır.
                self.design_warnings.append(_w(
                    'warn.hybrid.wall_sizing_not_converged', 'warning',
                    residual_rel=float(kalinti_rel),
                    iterations=int(yineleme),
                    wall_mm=round(cidar_m * 1000.0, 3)))
            # 3.1.0 (H3, H8): kasanın imalat asgarisi boyutlandırma kuralının
            # İÇİNDEDİR (``chamber_minimum_thickness_m``); ısı ve yapı aynı
            # cidarla oturur. Tek katsayılı kural küçük motorda 0,09–1,4 mm
            # veriyordu; o boruya hiçbir ön flanş kaynaklanamıyordu.
            _ch = structural_results['chamber_analysis']
            _kural_mm = _ch.get('stress_rule_thickness_mm')
            neden = (WALL_SET_BY_STRESS if _kural_mm is None
                     else WALL_SET_BY_FLANGE if self._front_flange_wall_m
                     else WALL_SET_BY_FLOOR)
            _ch['wall_set_by'] = neden
            if _kural_mm is not None:
                _ch.update(
                    wall_thickness_sized_by=(
                        WALL_SET_BY_FLANGE if neden == WALL_SET_BY_FLANGE
                        else WALL_SOURCE_MINIMUM),
                    safety_factor_basis=(
                        FRONT_FLANGE_WALL_BASIS if neden == WALL_SET_BY_FLANGE
                        else MINIMUM_WALL_BASIS),
                    manufacturing_floor_mm=(
                        WALL_THICKNESS_SIZED_MIN_M * 1000.0))
            # Tek sayı: ısı zincirinin tükettiği / yapısalın boyutlandırdığı
            # cidar bundan sonra motorun cidarıdır (lüle termal profili,
            # heat-sink bloğu ve CAD hepsi bunu okur).
            self.wall_thickness = cidar_m
            if neden == WALL_SET_BY_FLANGE:
                self.design_warnings.append(_w(
                    'warn.hybrid.wall_raised_for_front_flange', 'info',
                    wall_mm=round(cidar_m * 1000.0, 2),
                    rule_mm=round(float(_kural_mm), 2)))
            elif neden == WALL_SET_BY_FLOOR:
                self.design_warnings.append(_w(
                    'warn.hybrid.wall_at_manufacturing_floor', 'info',
                    floor_mm=WALL_THICKNESS_SIZED_MIN_M * 1000.0,
                    rule_mm=round(float(_kural_mm), 2)))
            self.wall_thickness_policy = {
                'policy': {WALL_SET_BY_STRESS: 'sized_by_structural_analysis',
                           WALL_SET_BY_FLOOR: WALL_SOURCE_MINIMUM,
                           WALL_SET_BY_FLANGE: WALL_SET_BY_FLANGE}[neden],
                'wall_set_by': neden,
                'required_wall_thickness_mm': (
                    cidar_m * 1000.0 if _kural_mm is None
                    else float(_kural_mm)),
                'minimum_wall_thickness_mm': (
                    WALL_THICKNESS_SIZED_MIN_M * 1000.0),
                'wall_thickness_m': float(cidar_m),
                'wall_thickness_mm': float(cidar_m) * 1000.0,
                'sizing_iterations': int(yineleme),
                'sizing_residual_rel': (float(kalinti_rel)
                                        if kalinti_rel is not None else None),
                'converged': bool(kalinti_rel == 0.0),
            }
        self.wall_thickness_policy['basis'] = (
            'SINGLE-SOURCE wall contract (F5-1): the chamber wall thickness '
            'has exactly one owner. If the user supplies wall_thickness, '
            'that value wins - the thermal chain runs with it and the '
            'structural module verifies it (design_mode=verify). If not, '
            'the structural sizing is the source and the thermal chain '
            'CONSUMES it: heat(t) -> wall temperatures -> strength derating '
            '-> sized t, iterated to a fixed point, so the published '
            'thermal, structural and CAD walls are the same number. The '
            'former silent 0.005 m thermal default is gone; if the sizing '
            'cannot produce a wall, the run is rejected with this reason '
            'and no substitute wall is assumed.')

        # Lüle/boğaz malzemesinin termal + erozyon değerlendirmesi (v2.6.26'da
        # bağlanan üçüncü ölü girdi).
        nozzle_material_results = self._analyze_nozzle_material(
            heat_transfer_results)

        return self._compile_results(combustion_results, nozzle_results,
                                   altitude_performance, optimum_of, thrust_altitude_analysis,
                                   heat_transfer_results, structural_results,
                                   nozzle_material_results)
    
    def _calculate_c_star(self):
        """Karakteristik hızı (c*) KENDİ yanma çözücümüzle hesaplar.

        Hibrit motor termokimyası CombustionAnalyzer (Cantera gri30 dengesi +
        shifting-equilibrium isentropik üs) ile çözülür. NASA CEA'ya BAĞLI
        DEĞİLDİR — kod kendi kimyasal dengesini kurar; CEA yalnızca bağımsız
        doğrulama referansıdır. Bu çözücünün c*'ı N2O/LOX/H2O2 ile HTPB,
        paraffin, PE, PMMA, ABS, PLA için NASA CEA'ya %0-1.5 içinde doğrulanmıştır
        (tasarım O/F bandı, Pc=20 bar). Eski sürüm RocketCEA'yı doğrudan çağırıp
        sonucu c* olarak alıyordu (CEA bağımlılığı) — bu kaldırıldı.
        """
        fuel_composition = {self.fuel_type: 100.0}
        ox = getattr(self, 'oxidizer_type', None) or 'n2o'

        # T_c=None geçilir ki CombustionAnalyzer adyabatik alev sıcaklığını
        # KENDİ HP dengesinden hesaplasın (sabit tablo değeri yerine).
        self._sync_oxidizer_inlet_state()  # B16: giriş durumu yanmaya gider
        results = self.combustion_analyzer.analyze_combustion(
            fuel_composition, ox, self.OF, self.P_c, None
        )
        perf = results['performance']
        chamber = results['compositions']['chamber']

        # Gerçek denge değerlerini sınıfa aktar (shifting-eq. gamma, doğru T_c, MW)
        self.gamma = chamber['gamma']
        self.R = self.combustion_analyzer.R_universal / chamber['molecular_weight']
        self.T_c = chamber['temperature']

        # --- ÖH D17 / OH-Z5-02 (radyasyon ayağı) · IŞIYAN TÜR KESİRLERİ ----
        # ``heat_transfer_analysis`` gaz radyasyonunu (Leckner) H2O ve CO2 mol
        # kesirlerinden çözer ve sözleşmesini modül künyesinde ilan eder:
        # "RocketCEA / Cantera kompozisyonu motor_data['x_H2O'] / ['x_CO2']
        # ile geçilirse bu varsayımlar devre dışı kalır" (:79-81).
        #
        # KANAL VARDI, KAPI YOKTU. Motor dengeyi ZATEN bu satırda çözüyor ama
        # kesirleri ısı modülüne HİÇ göndermiyordu; modül her koşuda kendi
        # DEFAULT_X_H2O=0,25 / DEFAULT_X_CO2=0,15 sabitlerine düşüyor ve
        # yanıtta ``radiation_composition_source`` alanına "module default
        # (hydrocarbon/N2O class) — no x_H2O/x_CO2 was supplied" yazıyordu.
        # ÖLÇÜLDÜ (a1/once.json, ``OH_Z5_02``): HTPB/N2O O/F=6,0 dengesinde
        # gerçek kesirler x_H2O = 0,128582 ve x_CO2 = 0,061211 — yani modülün
        # kullandığı sabitlerin sırasıyla 1/1,94'ü ve 1/2,45'i. Radyasyon
        # terimi tasarım ısı akısının İÇİNE girdiği için bu, beyan kusuru
        # değil SAYI kusuruydu: yayımlanan akı, bu motorun gazının değil
        # bir sınıf ortalamasının ışımasını içeriyordu.
        #
        # FAIL-CLOSED: kesirler yalnız denge çözümü onları GERÇEKTEN
        # verdiğinde saklanır. Tür listede yoksa (mol kesri 1e-10 eşiğinin
        # altında kalıp elenmişse) o tür 0,0 ile geçer — bu bir uydurma
        # değil, çözücünün ölçtüğü değerdir. Çözüm hiç kurulamazsa alan
        # None kalır ve ısı modülüne GÖNDERİLMEZ; modül kendi varsayılanına
        # düşer ve bunu kendi künyesinde beyan eder (buradan sahte bir sayı
        # geçirmek yasak).
        _turler = chamber.get('species') or {}
        if _turler:
            self.x_H2O_chamber = float(
                (_turler.get('H2O') or {}).get('mole_fraction', 0.0) or 0.0)
            self.x_CO2_chamber = float(
                (_turler.get('CO2') or {}).get('mole_fraction', 0.0) or 0.0)
        else:
            self.x_H2O_chamber = None
            self.x_CO2_chamber = None

        c_star = perf['c_star']

        # c* validasyonu — oksitleyici-farkında fiziksel bant (v2.5.0 G4).
        # Eski tek bant (1000-1900) N2O-merkezliydi: GOX/LOX'ta meşru ~1830
        # değerler tavana dayanıyor, N2O'da 1700+ gerçek anomaliler kaçıyordu.
        band = C_STAR_PLAUSIBLE_BAND_MPS.get(str(ox).lower(),
                                             C_STAR_BAND_DEFAULT_MPS)
        if not (band[0] < c_star < band[1]):
            warnings.warn(
                f"Anormal c* değeri: {c_star:.0f} m/s "
                f"({ox} için beklenen bant {band[0]:.0f}-{band[1]:.0f} m/s)")

        # c* verimi (v2.5.0 UQ): teslim edilen c* = eta * c*_teorik. Teorik
        # değer ayrıca saklanır (raporlama). eta None ise davranış değişmez.
        self.C_star_theoretical = c_star
        # ÖH D18 fizik-a1 / F1: kayan-denge c*'ın yanında tek-γ kapalı-form
        # değeri de saklanır. Yarı-1B lüle çözücüsü kalorik mükemmel gazla
        # çalıştığı için ṁ'si P_c·A_t/c*_tek-γ'dır; iki gaz modelini
        # karşılaştıran çapraz denetimin BİLİNEN defter terimi bu orandır.
        _c_star_1g = perf.get('c_star_single_gamma')
        self.C_star_single_gamma = (float(_c_star_1g)
                                    if isinstance(_c_star_1g, (int, float))
                                    else None)
        if self.eta_c_star is not None:
            c_star = self.eta_c_star * c_star

        # D15/P1B1-06 — KAPI SIRASI. Makullük bandı yukarıda TEORİK c*'a
        # uygulanıyordu; oysa motorun geri kalanına (Isp, ṁ, boğaz alanı,
        # port çapı) giden sayı TESLİM EDİLEN c*'tır. Ölçüldü
        # (``eta_c_star=0.30``): teslim edilen c* = 398,46 m/s — bandın çok
        # altında — ve HİÇBİR kapıdan geçmiyor, tek uyarı çıkmıyordu, çünkü
        # bandı gören tek denetim η uygulanmadan ÖNCE çalışıyordu. Hüküm
        # artık iki değeri de taşır ve her koşuda yayımlanır ('pass' dâhil):
        # geçtiğini görmek, geçip geçmediğini bilmemekten farklıdır.
        self._hukum_kaydet({
            'gate': 'c_star_plausibility',
            'status': ('pass' if band[0] < c_star < band[1]
                       else 'out_of_band'),
            'quantity': 'c_star_delivered',
            'value': float(c_star),
            'c_star_theoretical': float(self.C_star_theoretical),
            'eta_c_star': (None if self.eta_c_star is None
                           else float(self.eta_c_star)),
            'band': [float(band[0]), float(band[1])],
            'unit': 'm/s',
            'oxidizer': str(ox).lower(),
            'basis': ('oxidiser-aware plausibility band for the characteristic '
                      'velocity. The band is checked on the DELIVERED c* '
                      '(after the c* efficiency), because that is the number '
                      'the rest of the motor is sized from.'),
        })

        return c_star

    # ------------------------------------------------------------------
    # Kitap uyum B16 (Ö-1, §28) — oksitleyici GİRİŞ DURUMU
    # ------------------------------------------------------------------
    def _oxidizer_inlet_request(self):
        """(sıcaklık [K], faz) — yanma çözücüsüne giden giriş durumu.

        TEK KAYNAK: sıcaklık ``self.tank_temperature``dır; verilmemişse
        ``TANK_TEMPERATURE_DEFAULT_K`` (enjektör, tank blowdown ve geçici
        çözücünün okuduğu AYNI sabit). Zaman çözümlü blowdown kipinde bu
        sıcaklık İLK tank sıcaklığıdır; giriş entalpisi yanma boyunca sabit
        tutulur (zamanla değişen giriş entalpisi bu kalemin işi değil —
        devir listesinde).
        """
        T = (float(self.tank_temperature)
             if getattr(self, 'tank_temperature', None) is not None
             else TANK_TEMPERATURE_DEFAULT_K)
        return T, getattr(self, 'oxidizer_phase', None)

    def _oxidizer_inlet_cache_key(self):
        """Önbellek anahtarı için giriş durumu imzası (N₂O dışında sabit)."""
        ox = (getattr(self, 'oxidizer_type', None) or 'n2o').lower()
        if ox != 'n2o':
            return ('fixed_reference', ox)
        from hrma.engines.oxidizer_inlet import inlet_state_signature
        T, faz = self._oxidizer_inlet_request()
        return inlet_state_signature(T, faz)

    def _sync_oxidizer_inlet_state(self):
        """Motorun giriş durumunu yanma çözücüsüne iletir (her çağrıdan önce).

        Analizör UQ'da örnekler arasında PAYLAŞILABİLDİĞİ için durum her
        yanma çağrısından hemen önce yeniden ayarlanır (aynıysa maliyetsiz).
        Geçersiz giriş (ör. kritik nokta üstü sıvı) ``ValueError`` ile
        ADIYLA reddedilir; yaklaşık değer üretilmez.
        """
        ox = (getattr(self, 'oxidizer_type', None) or 'n2o').lower()
        if ox != 'n2o':
            return
        T, faz = self._oxidizer_inlet_request()
        try:
            self.combustion_analyzer.set_oxidizer_inlet_state(T, faz)
        except ValueError as exc:
            raise ValueError(
                f'tank_temperature = {T:.2f} K cannot be used as the N2O '
                f'inlet state: {exc}') from None

    def apply_oxidizer_inlet_state_to(self, analyzer):
        """Motorun giriş durumunu BAĞIMSIZ bir analizöre iletir (2. tur Ş-7).

        Aynı istekte motorun yanında kendi ``CombustionAnalyzer``ını kuran
        yan çözümler (``/calculate`` yanma grafiği ve O/F taraması) motorla
        AYNI giriş durumunu kullanmalıdır; aksi hâlde grafik ana sonuçtan
        ayrışır. Tek kaynak ``_oxidizer_inlet_request``tır. N₂O dışında
        hiçbir şey yapılmaz.

        Returns:
            bool — analizörün durumu varsayılan DIŞINA ayarlandı mı (çağıran,
            modül düzeyi önbellekli yolları yalnız bu durumda atlar).
        """
        ox = (getattr(self, 'oxidizer_type', None) or 'n2o').lower()
        if ox != 'n2o':
            return False
        T, faz = self._oxidizer_inlet_request()
        analyzer.set_oxidizer_inlet_state(T, faz)
        return not analyzer.oxidizer_inlet_is_default()

    def _oxidizer_inlet_state_block(self):
        """Yanıttaki ``oxidizer_inlet_state`` beyanı (B16)."""
        ox = (getattr(self, 'oxidizer_type', None) or 'n2o').lower()
        self._sync_oxidizer_inlet_state()
        blok = dict(self.combustion_analyzer.oxidizer_inlet_state(ox))
        kaynak = getattr(self, '_combustion_temperature_source', None)
        blok['chamber_temperature_source'] = kaynak
        blok['entered_equilibrium'] = kaynak == 'equilibrium'
        if kaynak != 'equilibrium':
            blok['note'] = (
                'the chamber temperature of this run did not come from the '
                'enthalpy-balanced equilibrium (source: %s), so the inlet '
                'enthalpy declared here did not enter it.' % (kaynak,))
        if ox == 'n2o':
            blok['inlet_temperature_source'] = (
                'user input (tank_temperature)'
                if getattr(self, 'tank_temperature', None) is not None
                else f'default {TANK_TEMPERATURE_DEFAULT_K} K saturated-'
                     f'storage assumption (same default the injector and '
                     f'tank blowdown use)')
            blok['inlet_phase_source'] = ('user input (oxidizer_phase)'
                                    if self._oxidizer_phase_given
                                    else 'default (saturated liquid)')
        return blok

    def _combustion_efficiency_band(self):
        """C11 — ``hybrid_combustion_efficiency.combustion_efficiency_block``."""
        from hrma.analysis.hybrid_combustion_efficiency import (
            combustion_efficiency_block)
        self._sync_oxidizer_inlet_state()
        ox = (getattr(self, 'oxidizer_type', None) or 'n2o').lower()

        def kuramsal_c_star(of):
            return float(self.combustion_analyzer.analyze_combustion(
                {self.fuel_type: 100.0}, ox, of, self.P_c, None,
                c_star_only=True)['performance']['c_star'])
        ox_akis, yakit, n_port = self.mdot_ox, self.mdot_f, self.port_count
        if self.port_grain is not None:
            # Karışma hesabı dairesel port ister: hidrolik çapı ve akısı
            # düzeninkiyle aynı olan TEK daireye taşınır.
            d = 0.5 * (self.D_port_initial + self.D_port_final)
            pay = np.pi / 4.0 * d ** 2 / self.port_grain.flow_area_m2(0.5)
            ox_akis, yakit, n_port = ox_akis * pay, yakit * pay, 1
        return combustion_efficiency_block(
            ox_akis, yakit, self.D_port_initial, self.D_port_final,
            self.L_grain, kuramsal_c_star, ox,
            1.0 if self.eta_c_star is None else self.eta_c_star, self.D_ch,
            getattr(self, 'L_post_chamber', None) or None,
            port_count=n_port)

    def _perf_grid_c_star(self, node):
        """O/F ızgarasının ``node`` düğümündeki teslim edilen c* [m/s].

        Düğüm başına TEK denge çözümü yapılır ve sonuç düğüm İNDİSİYLE
        (tam sayı) önbelleğe alınır. Anahtarın tam sayı olması bilinçlidir:
        kayan noktalı O/F anahtarı 2.3000000000000003 gibi ikizler üretip aynı
        düğümü iki kez çözdürebiliyordu.

        Denge çözülemezse tasarım noktası c*'ına düşülür ve bu düşüş
        ``_perf_solver_failed`` ile kaydedilir; ara değerleme teşhis bloğu bunu
        beyan eder (sessiz yedeğe düşme yasak).
        """
        # Kitap uyum B16: anahtar GİRİŞ DURUMUNU da taşır. Düğüm c*'ı reaktan
        # entalpisine bağlıdır; tank sıcaklığı ya da faz değişirse eski
        # düğüm değeri BAYATTIR ve geri verilmez (bekçi:
        # tests/test_kitap_p1a.py).
        self._sync_oxidizer_inlet_state()
        anahtar = (self._oxidizer_inlet_cache_key(), node)
        cached = self._perf_cache.get(anahtar)
        if cached is not None:
            return cached
        of_node = max(node * OF_PERF_GRID_STEP, OF_PERF_MIN)
        try:
            results = self.combustion_analyzer.analyze_combustion(
                {self.fuel_type: 100.0},
                getattr(self, 'oxidizer_type', None) or 'n2o',
                of_node, self.P_c, None, c_star_only=True  # V301/B7 hız
            )
            c_node = float(results['performance']['c_star'])
            # c* verimi tasarım noktasıyla tutarlı uygulanır (v2.5.0 UQ)
            if self.eta_c_star is not None:
                c_node = self.eta_c_star * c_node
        except Exception:
            c_node = float(getattr(self, 'C_star', None) or 1500.0)
            self._perf_solver_failed = True
        self._perf_cache[anahtar] = c_node
        return c_node

    def _instantaneous_performance(self, of_ratio):
        """Anlık O/F'den anlık (c*, Isp) döndürür (denetim bulgusu #2; A9).

        O/F kayması performansa yansıtılır: yanma çözücü her O/F için c*'ı
        verir; Isp ise mevcut CF (nozul geometrisi sabit) ile c*'tan ölçeklenir
        (Isp = CF · c* / g0). CF burada O/F ile küçük değiştiği için tasarım
        CF'si kullanılır (oda basıncı etkisini çağıran ``_cf_over_design`` ile
        katar) — bu, c*'taki (çok daha büyük) O/F duyarlılığını
        yakalamak için yeterlidir ve nozul yeniden çözümünden kaçınır. Bu sınır
        ``of_shift`` bloğunun kendi beyanında yazılıdır.

        YÖNTEM (v2.6.27, A9): c*(O/F) tablosu ``OF_PERF_GRID_STEP`` adımlı
        düzgün bir ızgarada TEK KEZ çözülür, ara değer o aralığın iki düğümü
        arasında DOĞRUSAL ARA DEĞERLEMEYLE bulunur. Önceki sürüm en yakın
        düğüme yuvarlıyordu: aynı düğüm sayısıyla (aynı maliyetle) c*'ta
        ±%0,26'ya varan hata ve Isp(t) eğrisinde ızgara geçişlerinde basamak
        üretiyordu (ölçüm OF_PERF_GRID_STEP yorumunda). Ara değerleme hatası
        UYDURULMAZ, ölçülür: ``_of_interpolation_diagnostics``.

        c* düğümlerde saklanır, Isp saklanmaz: Isp = CF·c*/g0 olduğundan
        önbelleğe alınmış bir Isp, sonradan değişen bir CF ile tutarsız
        kalabilirdi.
        """
        of = float(of_ratio)
        if not np.isfinite(of):
            of = float(self.OF)
        of = max(of, OF_PERF_MIN)

        # Katedilen O/F aralığı: ara değerleme hatası TAM BU aralıkta ölçülür
        # (hiç uğranmamış bir O/F bandında hata beyan etmek anlamsızdır).
        if of < self._perf_of_min:
            self._perf_of_min = of
        if of > self._perf_of_max:
            self._perf_of_max = of

        lo_node = int(np.floor(of / OF_PERF_GRID_STEP))
        c_lo = self._perf_grid_c_star(lo_node)
        c_hi = self._perf_grid_c_star(lo_node + 1)
        w = (of - lo_node * OF_PERF_GRID_STEP) / OF_PERF_GRID_STEP
        cstar_inst = c_lo + (c_hi - c_lo) * w

        # CF tasarım değeri (calculate() önce CF'yi hesaplar); yoksa nominal.
        cf = getattr(self, 'CF', None)
        if cf is None or not np.isfinite(cf):
            cf = 1.5  # tipik hibrit deniz seviyesi CF (Sutton & Biblarz 9th ed.)
        return cstar_inst, cf * cstar_inst / self.g0

    def _of_interpolation_diagnostics(self):
        """c*(O/F) ara değerlemesinin ÖLÇÜLEN hatası (yol haritası A9-2).

        Yöntem: katedilen O/F aralığındaki ızgara aralıklarının ORTASINDA
        (doğrusal ara değerlemenin en kötü konumu) tam denge çözümü yapılır ve
        ara değerlemeyle karşılaştırılır. Hata beyan edilen sınırla birlikte
        yayımlanır; sınır aşılırsa durum açıkça 'exceeds_declared_bound' olur.

        Hiç anlık performans değerlendirilmediyse (track_performance kapalı)
        ölçülecek bir şey yoktur: sayı UYDURULMAZ, NOT_MODELLED döner.
        """
        basis = (
            'measured, not assumed: the equilibrium c*(O/F) table is solved on '
            'a uniform O/F grid of step {step} and read back by piecewise-'
            'linear interpolation; Isp(t) = CF(Pc(t)) * c*(t) / g0. The error '
            'reported here is the relative difference between the interpolated '
            'c* and a full equilibrium solution at the mid-point of grid '
            'intervals (the worst position for linear interpolation), sampled '
            'inside the O/F range the burn actually traverses.'
        ).format(step=OF_PERF_GRID_STEP)
        lo = self._perf_of_min
        hi = self._perf_of_max
        if not (np.isfinite(lo) and np.isfinite(hi)):
            return {
                'status': 'NOT_MODELLED',
                'basis': basis,
                'reason': ('no instantaneous performance point was evaluated '
                           'in this run (track_performance is off), so there '
                           'is no interpolation to measure.'),
                'grid_step_of': OF_PERF_GRID_STEP,
                'error_bound_pct': OF_PERF_INTERP_ERROR_BOUND_PCT,
            }

        node_lo = int(np.floor(lo / OF_PERF_GRID_STEP))
        node_hi = int(np.floor(hi / OF_PERF_GRID_STEP))
        aralikar = list(range(node_lo, max(node_hi, node_lo) + 1))
        if len(aralikar) > OF_PERF_ERROR_PROBE_COUNT:
            adim = len(aralikar) / float(OF_PERF_ERROR_PROBE_COUNT)
            aralikar = [aralikar[int(k * adim)]
                        for k in range(OF_PERF_ERROR_PROBE_COUNT)]

        hatalar = []
        for node in aralikar:
            of_probe = (node + 0.5) * OF_PERF_GRID_STEP
            if of_probe < OF_PERF_MIN:
                continue
            try:
                self._sync_oxidizer_inlet_state()  # B16
                results = self.combustion_analyzer.analyze_combustion(
                    {self.fuel_type: 100.0},
                    getattr(self, 'oxidizer_type', None) or 'n2o',
                    of_probe, self.P_c, None, c_star_only=True  # V301/B7
                )
                c_exact = float(results['performance']['c_star'])
            except Exception:
                continue
            if self.eta_c_star is not None:
                c_exact = self.eta_c_star * c_exact
            if not np.isfinite(c_exact) or c_exact <= 0:
                continue
            c_interp = 0.5 * (self._perf_grid_c_star(node)
                              + self._perf_grid_c_star(node + 1))
            hatalar.append(abs(c_interp / c_exact - 1.0) * 100.0)

        if not hatalar:
            return {
                'status': 'NOT_MODELLED',
                'basis': basis,
                'reason': ('the equilibrium solver could not be evaluated at '
                           'any probe point, so the interpolation error was '
                           'not measured; it is not estimated either.'),
                'grid_step_of': OF_PERF_GRID_STEP,
                'of_range_traversed': [float(lo), float(hi)],
                'error_bound_pct': OF_PERF_INTERP_ERROR_BOUND_PCT,
            }

        en_buyuk = float(max(hatalar))
        return {
            'status': 'modelled',
            'basis': basis,
            'method': ('piecewise-linear interpolation of the equilibrium '
                       'c*(O/F) table on a uniform grid'),
            'grid_step_of': OF_PERF_GRID_STEP,
            'grid_nodes_solved': len(self._perf_cache),
            'of_range_traversed': [float(lo), float(hi)],
            'error_probe_count': len(hatalar),
            'error_max_pct': en_buyuk,
            'error_mean_pct': float(sum(hatalar) / len(hatalar)),
            'error_bound_pct': OF_PERF_INTERP_ERROR_BOUND_PCT,
            'within_declared_bound': bool(
                en_buyuk <= OF_PERF_INTERP_ERROR_BOUND_PCT),
            'error_status': ('within_declared_bound'
                             if en_buyuk <= OF_PERF_INTERP_ERROR_BOUND_PCT
                             else 'exceeds_declared_bound'),
            'equilibrium_solver_fallback_used': bool(
                getattr(self, '_perf_solver_failed', False)),
        }


    def _calculate_expansion_ratio(self):
        """Calculate optimal expansion ratio using correct isentropic formula

        D15/P1B1-08 — VAKUM KAPISI. Bu fonksiyon ``P_e = P_a`` eşleşmesini
        çözer; ``P_a = 0`` iken eşleşen genişleme oranı SINIRSIZDIR (bir
        vakum lülesi hiçbir sonlu ε'da tam genişlemez), yani çözülecek bir
        sayı yoktur. Eski kod bunu ``ZeroDivisionError`` ile bildiriyordu:
        istisna ``ValueError`` olmadığı için girdi hatası sınıfına düşmüyor
        ve kullanıcı hiçbir alan adı geçmeyen "float division by zero"
        mesajını görüyordu. Aynı koşuda motorun öteki yarısı
        (``_apply_separation_limit``) vakumu ADIYLA işliyor
        ("separation is undefined at zero ambient pressure") — yani model
        vakumu tanıyor, yalnız bu kapı yoktu.

        Uydurulmuş bir tavan (ör. ε = 250) YAZILMAZ: fail-closed, alan adıyla
        reddedilir. Kullanıcı ``expansion_ratio`` verdiğinde bu fonksiyon
        zaten çağrılmaz, dolayısıyla vakum tasarımı yapılabilir hâlde kalır
        (ölçüldü: P_a=0 + ε=8 -> C_F=1,6692, Isp=226,07 s).
        """
        if not (self.P_a is not None and np.isfinite(self.P_a)
                and self.P_a > 0.0):
            raise ValueError(
                "'expansion_ratio' is required when 'atmospheric_pressure' is "
                f"{self.P_a} bar: the pressure-matched expansion ratio solves "
                "P_e = P_a, and that ratio grows without bound as the ambient "
                "pressure goes to zero, so there is no optimum to compute. "
                "Enter the nozzle area ratio you want to design for (a vacuum "
                "nozzle is sized by mass and envelope, not by pressure "
                "matching), or give a positive ambient pressure.")
        pressure_ratio = self.P_c / self.P_a  # Pc/Pe
        gamma = self.gamma
        
        # Correct isentropic formula: optimal expansion for Pe = Pa
        # Calculate Mach number from pressure ratio: Pc/Pe = [1 + (γ-1)/2 * Me²]^(γ/(γ-1))
        # Then area ratio: ε = (1/Me) * [(2/(γ+1)) * (1 + (γ-1)/2 * Me²)]^((γ+1)/(2*(γ-1)))
        
        # Iterative solution: find Mach number
        from scipy.optimize import fsolve
        
        def pressure_mach_relation(M):
            return (1 + (gamma - 1) / 2 * M**2)**(gamma / (gamma - 1)) - pressure_ratio
        
        # Initial guess: high Mach number
        M_exit_guess = np.sqrt(2 / (gamma - 1) * (pressure_ratio**((gamma - 1) / gamma) - 1))
        M_exit = fsolve(pressure_mach_relation, max(1.1, M_exit_guess))[0]
        
        # Calculate area ratio (correct isentropic formula)
        epsilon = (1 / M_exit) * ((2 / (gamma + 1)) * (1 + (gamma - 1) / 2 * M_exit**2))**((gamma + 1) / (2 * (gamma - 1)))
        
        # Eslenik (matched, Pe = Pa) genlesme orani oldugu gibi kullanilir
        # (denetim bulgusu #8): eski max(4, ...) tabani, Pc/Pa orani kucuk
        # motorlarda nozulu tasarim noktasinda asiri genlesmis hale getiriyordu.
        # Alt sinir yalnizca matematiksel gecerlilik icindir (suporsonik nozul
        # icin Ae/At > 1); ust sinir 250 vakum nozullari icin pratik limittir.
        # Kullanici epsilon verirse bu fonksiyon zaten cagrilmaz (calculate()).
        return max(1.01, min(epsilon, 250))

    def _resolve_divergence_efficiency(self, epsilon=None):
        """Diverjans (yarım açı) verimi λ — TEK tanım noktası.

        Diverjans duzeltme faktorleri (hrma.constants'tan):
            bell      -> 0.985 (Rao optimize)
            parabolic -> 0.975
            conical   -> 0.983 (15 deg, (1+cos(15°))/2 = 0.98296)
        Onceki kodda conical icin 0.955 yaziliyordu; bu 30 deg'lik kabaca bir
        degerdi ve (1+cos(15°))/2 formuluyle uyumsuzdu. Sutton & Biblarz 9th
        ed. Tablo 3-3 ile uyumlu olarak 0.983 kullanilir.

        D15/P1B1-02 — bu fonksiyonun VAR OLMA SEBEBİ. λ eskiden yalnız
        ``_calculate_thrust_coefficient`` gövdesinde türetiliyordu ve
        ``self.lambda_eff`` orada atanıyordu. Kullanıcı ``thrust_coefficient``
        verdiğinde ``calculate()`` o fonksiyonu ATLIYOR (``if self.CF is
        None``), dolayısıyla ``self.lambda_eff`` hiç var olmuyordu ve
        ``_compile_results`` (``nozzle_angles.divergence_efficiency``)
        ``AttributeError`` fırlatıyordu. Ölçüldü: CF ∈ {1,2; 1,4; 1,6; 1,8;
        2,0} beşte beş çöküyor, ``isinstance(exc, ValueError)`` False olduğu
        için kullanıcı hiçbir alan adı geçmeyen bir mesaj görüyordu — oysa
        alan ``PARAMETRIC_NON_NEGATIVE_PARAMS`` üyesidir, yani
        ``/parametric-analysis`` bu parametreyi süpürmeye açıkça izin verir.
        λ artık kurucuda çözülür; lülenin geometrik verimi, C_F'in nereden
        geldiğinden BAĞIMSIZ bir donanım özelliğidir.
        """
        # --- ÖH D21 / P15B1-04 · λ'NIN TEK KAYNAĞI ---------------------
        # Buradaki üç katalog sabiti (LAMBDA_BELL / LAMBDA_PARABOLIC /
        # LAMBDA_CONICAL_15DEG) aynı lülenin İKİNCİ λ'sıydı: lüle paneli
        # λ'yı konturun kendi açısından hesaplıyor (Rao %80 tablosu, ε'ye
        # bağlı), manşet ise ε'den bağımsız sabiti okuyordu. ÖLÇÜLDÜ
        # (docs/scofield/raw/OH/D21/hibrit/a1/once_lambda.json): 3 tip × 8 ε
        # = 24 noktanın 24'ü ayrışıyor, en büyük bağıl fark %2,0253; uçtan
        # uca 4 koşumun 4'ünde ``thrust_coefficient_loss_set_consistency``
        # kapısı ``out_of_band`` (bant %0,001, ölçülen %0,0038…%0,2880) ve
        # manşet Isp ile panel Isp'si %0,0712…%0,3627 ayrışıyordu.
        # λ artık panelin kullandığı AYNI geometrik kaynaktan gelir.
        #
        # ε bu noktada henüz çözülmemiş olabilir (kurucuda çağrılıyor,
        # ``expansion_ratio`` verilmediyse ``self.epsilon`` None). O durumda
        # geometri sorulamaz; katalog sabiti KÜNYELİ yedek olarak kalır ve
        # ε çözülür çözülmez λ yeniden çözülür (calculate() içinde).
        tip = (self.nozzle_type if self.nozzle_type in ('bell', 'parabolic')
               else 'conical')
        eps = self.epsilon if epsilon is None else epsilon
        try:
            eps = float(eps)
        except (TypeError, ValueError):
            eps = None
        if eps is not None and np.isfinite(eps) and eps > 1.0:
            self.lambda_basis = 'contour_geometry'
            return NozzleDesigner.divergence_efficiency_from_expansion(
                tip, eps)
        self.lambda_basis = 'catalogue_constant_expansion_ratio_unresolved'
        if tip == 'bell':
            return LAMBDA_BELL
        if tip == 'parabolic':
            return LAMBDA_PARABOLIC
        return LAMBDA_CONICAL_15DEG

    def _calculate_thrust_coefficient(self, epsilon=None, chamber_pressure=None):
        """Calculate thrust coefficient using isentropic nozzle flow (Sutton Eq. 3-30).

        Exit Mach number is solved from the area-Mach relation via Brent's method,
        then Pe is computed from isentropic pressure relation.  The old code set
        Pe = Pa (perfect expansion) which zeroed out the pressure thrust term.

        v2.6.2 (bulgu F047): epsilon / chamber_pressure DIŞARIDAN verilebilir.
        Boğaz erozyonu At'yi büyüttüğünde geometri (Ae sabit) ε'yi ve kütle
        dengesi Pc'yi değiştirir; CF bu yeni noktada YENİDEN hesaplanmalıdır.
        Argüman verilmezse tasarım noktası (self.epsilon, self.P_c) kullanılır
        ve davranış birebir eskisiyle aynı kalır.
        """
        # D15/P1B1-02: λ artık BURADA türetilmiyor; tek kaynak
        # ``_resolve_divergence_efficiency`` (kurucuda da çağrılır, böylece
        # kullanıcı CF verip bu fonksiyon hiç çalışmadığında da
        # ``self.lambda_eff`` vardır).
        lambda_eff = self._resolve_divergence_efficiency()

        gamma = self.gamma
        eps = self.epsilon if epsilon is None else float(epsilon)
        P_c = self.P_c if chamber_pressure is None else float(chamber_pressure)

        # --- Step 1: Solve exit Mach number from area-Mach relation ---
        # A/A* = (1/Me) * [ (2/(gamma+1)) * (1 + (gamma-1)/2 * Me^2) ]^((gamma+1)/(2*(gamma-1)))
        gp1 = gamma + 1
        gm1 = gamma - 1
        exponent = gp1 / (2.0 * gm1)

        def area_mach_residual(M):
            """Returns A/A*(M) - epsilon.  Root at M = Me (supersonic branch)."""
            return (1.0 / M) * ((2.0 / gp1) * (1.0 + 0.5 * gm1 * M**2))**exponent - eps

        # Supersonic root lies in (1, ~large).  Upper bound from epsilon.
        # For very high expansion ratios the Mach number can be large;
        # eps < 250 (clamped elsewhere) so Me < ~25 is safe.
        try:
            Me = brentq(area_mach_residual, 1.0 + 1e-6, 50.0, xtol=1e-10, maxiter=200)
        except ValueError:
            # Fallback: if brentq fails (e.g. epsilon < 1), use subsonic solution
            try:
                Me = brentq(area_mach_residual, 1e-4, 1.0 - 1e-6, xtol=1e-10, maxiter=200)
            except ValueError:
                Me = 1.0  # sonic -- degenerate case

        # --- Step 2: Exit pressure from isentropic relation ---
        # Pe = Pc * (1 + (gamma-1)/2 * Me^2) ^ (-gamma/(gamma-1))
        # D15/P1B1-05: BURADA ``P_c`` (yerel) okunur, ``self.P_c`` DEĞİL.
        # Yerel değer 2577'de yazılıyor ama üç bağıntının hiçbiri onu
        # okumuyordu (AST: 1 yazma / 0 okuma), yani ``chamber_pressure=``
        # argümanı hem ölü hem bozuktu: docstring'in vaat ettiği boğaz
        # erozyonu eşlemesi bağlandığı gün CF sessizce tasarım noktasının
        # değerini verecekti (ölçüldü: Pc 20→5 bar süpürmesinde ürün CF
        # 1,41327 sabit, el hesabı 1,3728→0,7656; sapma %2,95→%84,60).
        Pe = P_c * (1.0 + 0.5 * gm1 * Me**2) ** (-gamma / gm1)

        # --- Step 3: Thrust coefficient (Sutton Eq. 3-30) ---
        # CF = lambda * sqrt( (2*gamma^2/(gamma-1)) * (2/(gamma+1))^((gamma+1)/(gamma-1))
        #                      * (1 - (Pe/Pc)^((gamma-1)/gamma)) )
        #      + (Pe - Pa) * epsilon / Pc
        gamma_term = 2.0 * gamma**2 / gm1
        isentropic_term = (2.0 / gp1) ** (gp1 / gm1)
        pressure_ratio_term = 1.0 - (Pe / P_c) ** (gm1 / gamma)

        CF_momentum = lambda_eff * np.sqrt(gamma_term * isentropic_term * pressure_ratio_term)
        CF_pressure = (Pe - self.P_a) * eps / P_c

        CF_ekli = CF_momentum + CF_pressure
        return self._apply_separation_limit(CF_ekli, eps, Pe, lambda_eff,
                                            chamber_pressure=P_c)

    # ------------------------------------------------------------------
    # Aşırı genişleme / akış ayrılması (v2.6.27 B1, kalem 3)
    # ------------------------------------------------------------------
    @staticmethod
    def _mach_from_pressure_ratio(p_over_p0, gamma):
        """İzentropik p/p0 -> Mach (kapalı form, kök arama YOK).

        M = sqrt( 2/(γ-1) · ((p0/p)^((γ-1)/γ) − 1) ).  p/p0 ∈ (0, 1] dışıysa
        akış tanımsızdır; NaN üretmek yerine None döner (çağıran karar verir).
        """
        if not (p_over_p0 > 0.0) or p_over_p0 > 1.0:
            return None
        return float(np.sqrt(2.0 / (gamma - 1.0)
                             * ((1.0 / p_over_p0) ** ((gamma - 1.0) / gamma)
                                - 1.0)))

    @staticmethod
    def _area_ratio_from_mach(M, gamma):
        """Süpersonik dal alan oranı A/A* (kapalı form)."""
        if M is None or not (M > 0.0):
            return None
        return float((1.0 / M)
                     * ((2.0 / (gamma + 1.0))
                        * (1.0 + 0.5 * (gamma - 1.0) * M * M))
                     ** ((gamma + 1.0) / (2.0 * (gamma - 1.0))))

    def _cf_attached(self, eps, gamma, lambda_eff, chamber_pressure=None):
        """Verilen ε'da EKLİ AKIŞ C_F'i ve çıkış basıncı — tek formül noktası.

        D15/P1B1-05: ``chamber_pressure`` verilirse oda basıncı O NOKTADAN
        alınır (boğaz erozyonu eşlemesi). Verilmezse tasarım noktası
        (``self.P_c``) kullanılır ve davranış birebir eskisiyle aynıdır.
        """
        pr = self._pressure_ratio_at_area_ratio(eps, gamma)
        if pr is None:
            return None, None
        P_c = self.P_c if chamber_pressure is None else float(chamber_pressure)
        Pe = P_c * pr
        mom = lambda_eff * np.sqrt(
            2.0 * gamma ** 2 / (gamma - 1.0)
            * (2.0 / (gamma + 1.0)) ** ((gamma + 1.0) / (gamma - 1.0))
            * (1.0 - pr ** ((gamma - 1.0) / gamma)))
        return float(mom + (Pe - self.P_a) * eps / P_c), float(Pe)

    def _pressure_ratio_at_area_ratio(self, eps, gamma):
        """ε -> süpersonik dal P_e/P_c (kök arama; başarısızsa None)."""
        if not (eps and np.isfinite(eps) and eps > 1.0):
            return None
        gp1, gm1 = gamma + 1.0, gamma - 1.0
        ust = gp1 / (2.0 * gm1)

        def kalinti(M):
            return (1.0 / M) * ((2.0 / gp1) * (1.0 + 0.5 * gm1 * M * M)) ** ust - eps

        try:
            Me = brentq(kalinti, 1.0 + 1e-9, 100.0, xtol=1e-12, maxiter=300)
        except ValueError:
            return None
        return float((1.0 + 0.5 * gm1 * Me * Me) ** (-gamma / gm1))

    def _apply_separation_limit(self, cf_attached, eps, Pe, lambda_eff,
                                chamber_pressure=None):
        """Ekli-akış C_F'ini GEÇERLİLİK ARALIĞI ile sınırlar.

        SORUN (ölçüldü, v2.6.27 B1 öncesi; Pc = 20 bar, deniz seviyesi,
        HTPB/N2O):
            ε=8  -> C_F=1,2677  Isp=171,3 s
            ε=20 -> C_F=0,7615  Isp=102,9 s
            ε=30 -> C_F=0,2948  Isp= 39,8 s
            ε=35 -> C_F=0,0564  Isp=  7,6 s   (HTTP 200 dönüyordu)
            ε=36 -> C_F=0,0084  Isp=  1,1 s   -> ardından NaN -> anlamsız 400
            ε=40 -> C_F=-0,1840             (NEGATİF itki katsayısı)
        Bu sayılar Sutton Eş. 3-30'un doğru aritmetiğidir; yanlış olan
        formülün GEÇERLİ OLMADIĞI yerde uygulanmasıdır. Aşırı genişlemiş
        lülede sınır tabaka ayrılır: akış çıkışa kadar dolu akmaz, ayrılma
        istasyonundan sonrası ortam basıncını görür ve itkiye katkı vermez.
        Ayrılmış lülenin gerçek C_F'i, aynı lülenin AYRILMA İSTASYONUNDA
        kesilmiş hâlinin C_F'inden AŞAĞI inemez — çünkü genişleyen kısmın
        kalanı fiilen yoktur. Dolayısıyla ekli-akış değeri o noktadan sonra
        fiziksel ALT SINIRIN altına düşen bir tahmindir.

        UYGULANAN SINIR: P_e < k·P_a ise (Summerfield, k = 0,40 — tek tanım
        noktası hrma/flow/separation.SUMMERFIELD_FACTOR_DEFAULT) ayrılma
        öngörülür; ε_sep, P_e = k·P_a veren alan oranıdır ve C_F, ε_sep'teki
        değere taban yapılır. Ayrılma öngörülmeyen tasarımlarda (ε ≤ ε_sep)
        HİÇBİR SAYI DEĞİŞMEZ — eski davranışla bit-özdeştir.

        Kaynak: Sutton & Biblarz, Rocket Propulsion Elements 9. baskı, Böl.
        3.4 (aşırı genişleme ve ayrılma); Summerfield, Foster & Swan, Jet
        Propulsion 1954. Sıvı motorda aynı ölçüt yalnız UYARI üretiyor
        (liquid_rocket_engine.NOZZLE_SEPARATION_PRESSURE_RATIO); hibritte
        uyarı da verilir, ayrıca ekli-akış değeri sınırlanır — çünkü hibrit
        zincirinde C_F doğrudan Isp'ye, oradan ṁ ve port çapına gidiyor ve
        sınırsız C_F ölçülebilir saçmalık üretiyordu (port çapı ε=35'te
        243 mm'ye fırlıyordu).
        """
        gamma = self.gamma
        # D15/P1B1-05: ekranın ve ε_sep'in oda basıncı, C_F'in hesaplandığı
        # NOKTANIN basıncıdır (erozyon eşlemesinde tasarım noktası değil).
        P_c = self.P_c if chamber_pressure is None else float(chamber_pressure)
        self.cf_attached_flow = float(cf_attached)
        self.cf_separation_limited = False
        ekran = {
            'expansion_ratio': float(eps),
            'exit_pressure_bar': float(Pe),
            'ambient_pressure_bar': float(self.P_a),
            'summerfield_factor': float(SUMMERFIELD_FACTOR_DEFAULT),
            'cf_attached_flow': float(cf_attached),
            'criterion': 'summerfield',
            'basis': (
                'over-expansion screen: the attached-flow thrust coefficient '
                '(Sutton Eq. 3-30) is only valid while the nozzle flows full. '
                'Summerfield predicts boundary-layer separation once '
                'P_e < k*P_a with k = '
                f'{SUMMERFIELD_FACTOR_DEFAULT} (source of the constant: '
                'hrma/flow/separation.py). Beyond that station the divergent '
                'section no longer contributes thrust, so the attached-flow '
                'value is BELOW what the hardware can physically deliver and '
                'is floored at the separation-station value.'),
        }

        # Vakumda (P_a = 0) ayrılma tanımsızdır — ölçüt uygulanmaz.
        if not (self.P_a and self.P_a > 0.0):
            ekran['separation_predicted'] = False
            ekran['not_applicable_reason'] = (
                'separation is undefined at zero ambient pressure (vacuum)')
            ekran['cf_used'] = float(cf_attached)
            self.nozzle_expansion_screen = ekran
            return self._gate_finite_cf(cf_attached, ekran)

        p_sep = SUMMERFIELD_FACTOR_DEFAULT * self.P_a          # bar
        ekran['separation_pressure_bar'] = float(p_sep)

        # ε_sep: P_e = p_sep veren alan oranı (kapalı form, kök arama yok).
        M_sep = self._mach_from_pressure_ratio(p_sep / P_c, gamma)
        eps_sep = self._area_ratio_from_mach(M_sep, gamma)
        ekran['separation_limit_expansion_ratio'] = (
            float(eps_sep) if eps_sep else None)

        if Pe >= p_sep or eps_sep is None or not (eps > eps_sep):
            ekran['separation_predicted'] = False
            ekran['cf_used'] = float(cf_attached)
            self.nozzle_expansion_screen = ekran
            return self._gate_finite_cf(cf_attached, ekran)

        # Ayrılma öngörüldü: uyar (sayı değişmese bile kullanıcı bilmeli).
        ekran['separation_predicted'] = True
        self.design_warnings.append(_w(
            'warn.hybrid.nozzle_flow_separation', 'critical',
            eps=round(float(eps), 2),
            eps_separation_limit=round(float(eps_sep), 2),
            pe_bar=round(float(Pe), 4),
            pa_bar=round(float(self.P_a), 4),
            factor=float(SUMMERFIELD_FACTOR_DEFAULT)))

        cf_sep, pe_sep = self._cf_attached(eps_sep, gamma, lambda_eff,
                                           chamber_pressure=P_c)
        ekran['cf_at_separation_limit'] = (
            float(cf_sep) if cf_sep is not None else None)
        if cf_sep is None or not np.isfinite(cf_sep):
            ekran['cf_used'] = float(cf_attached)
            ekran['floor_applied'] = False
            ekran['floor_not_applied_reason'] = (
                'the separation-station area ratio could not be solved, so no '
                'floor is applied; the attached-flow value is published as '
                'is and the separation warning stands')
            self.nozzle_expansion_screen = ekran
            return self._gate_finite_cf(cf_attached, ekran)

        if cf_attached < cf_sep:
            self.cf_separation_limited = True
            ekran['floor_applied'] = True
            ekran['cf_used'] = float(cf_sep)
            ekran['cf_shortfall_pct'] = float(
                (cf_attached / cf_sep - 1.0) * 100.0)
            self.nozzle_expansion_screen = ekran
            return self._gate_finite_cf(cf_sep, ekran)

        ekran['floor_applied'] = False
        ekran['cf_used'] = float(cf_attached)
        self.nozzle_expansion_screen = ekran
        return self._gate_finite_cf(cf_attached, ekran)

    def _publish_design_ambient(self, results, combustion_results=None):
        """``design_ambient`` bloğu ve ``isp_design_ambient`` — V307/HİBRİT-ORTAM.

        Hibritin tasarım ortamı ``atmospheric_pressure`` girdisidir (bar):
        girilen itki o ortamdaki itkidir; C_F, Isp, ṁ ve boğaz o ortamda
        çözülür. Blok bunu TEK yerde, sıvı/katı ile ORTAK anahtar adlarıyla
        söyler (``pressure_bar``, ``pressure_kpa``, ``altitude_m``,
        ``source``, ``is_sea_level``, ``isp_design_ambient_s``,
        ``isp_sea_level_s``, ``sea_level_flow_separated``; ``mode`` sıvının
        kip adlarıyla: ``sea_level`` / ``pressure`` / ``vacuum``).

        Deniz seviyesi durumu aynı lülenin irtifa tablosundaki 0 m
        satırıdır (ISA 1,01325 bar; F(0) = F_tas + (p_tas − p_ds)·A_e).
        Ayrılma ölçütü motorun tasarım noktası denetimiyle aynıdır
        (Summerfield, P_e < k·p_a). Lüle deniz seviyesinde ayrılıyorsa
        deniz seviyesi itkisi ve Isp YAYIMLANMAZ (``None``) ve nedeni adıyla
        yazılır. Tasarım ortamı deniz seviyesiyse deniz seviyesi durumu
        tasarım noktasının kendisidir (motor orada kendi ayrılma tabanını
        uygular; sayılar başlık sayılarıyla aynıdır).
        """
        k = float(SUMMERFIELD_FACTOR_DEFAULT)
        p_a = float(self.P_a)
        p_ds = float(P_SEA_LEVEL_PA * BAR_PER_PA)     # ISA 0 m, bar
        ds = bool(p_a == p_ds)
        kip = ('sea_level' if ds else 'vacuum' if p_a == 0.0
               else 'pressure')
        pe = self._separation_exit_pressure_bar(combustion_results)
        ekran = getattr(self, 'nozzle_expansion_screen', None)
        ekran = ekran if isinstance(ekran, dict) else {}

        def _sonlu(v):
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                return None
            return float(v) if np.isfinite(v) else None

        isp_tas = _sonlu(results.get('isp'))
        itki_tas = _sonlu(results.get('thrust'))
        ap = results.get('altitude_performance')
        satirlar = (ap.get('altitude_performance')
                    if isinstance(ap, dict) else None) or []
        satir0 = next((r for r in satirlar if isinstance(r, dict)
                       and float(r.get('altitude', float('nan'))) == 0.0),
                      None)
        ayrik_ds = None if pe is None else bool(pe < k * p_ds)
        if ds:
            # Tasarım noktası deniz seviyesidir. Sayılar yanıtın üst
            # düzey ``sea_level_isp``ıyla AYNI bitler olsun diye 0 m
            # satırından okunur (satır tasarım noktasıdır; başlık sayısıyla
            # en son basamakta ayrışabilir); satır yoksa başlık sayıları.
            if satir0 is not None and satir0.get('thrust') is not None:
                itki_ds = _sonlu(satir0.get('thrust'))
                isp_ds = _sonlu(satir0.get('isp'))
            else:
                itki_ds, isp_ds = itki_tas, isp_tas
            durum = 'design_point'
            neden = None
        elif satir0 is None:
            itki_ds = isp_ds = None
            durum = 'not_evaluated'
            neden = ('the altitude performance table was not computed for '
                     'this run, so the sea-level state is not evaluated')
        elif satir0.get('flow_separated'):
            itki_ds = isp_ds = None
            durum = 'separated'
            neden = (
                'the nozzle separates at sea level by the Summerfield '
                f'criterion (P_e = {pe:.4f} bar < {k:g} x 1.01325 bar = '
                f'{k * p_ds:.4f} bar): attached-flow relations do not hold '
                'there and separated nozzle flow is NOT modelled, so no '
                'sea-level thrust or Isp is published. The test uses the '
                'one-dimensional exit pressure: a contoured nozzle whose '
                'wall pressure at the exit is higher than that value can '
                'stay attached, and the wall pressure distribution is not '
                'solved here.')
        else:
            itki_ds = _sonlu(satir0.get('thrust'))
            isp_ds = _sonlu(satir0.get('isp'))
            durum = ('not_evaluated' if ayrik_ds is None else 'attached')
            neden = (None if ayrik_ds is not None else
                     'the nozzle exit pressure could not be resolved, so '
                     'the separation check was not applied')

        results['design_ambient'] = {
            'mode': kip,
            'source': 'entered_pressure',
            'pressure_bar': p_a,
            'pressure_kpa': p_a * 100.0,
            'altitude_m': None,
            'is_sea_level': ds,
            'thrust_design_ambient_N': itki_tas,
            'isp_design_ambient_s': isp_tas,
            'isp_sea_level_s': isp_ds,
            'sea_level_flow_separated': ayrik_ds,
            'design_point': {
                'exit_pressure_bar': pe,
                'separation_pressure_bar': k * p_a,
                'separation_pressure_ratio': k,
                'flow_separated': ekran.get('separation_predicted'),
                'separation_floor_applied': bool(
                    ekran.get('floor_applied') is True),
            },
            'sea_level': {
                'ambient_pressure_bar': p_ds,
                'exit_pressure_bar': pe,
                'separation_pressure_bar': k * p_ds,
                'separation_pressure_ratio': k,
                'flow_separated': ayrik_ds,
                'status': durum,
                'thrust_N': itki_ds,
                'isp_s': isp_ds,
                'not_published_reason': neden,
                'basis': HYBRID_DESIGN_AMBIENT_SEA_LEVEL_BASIS,
            },
            'basis': HYBRID_DESIGN_AMBIENT_BASIS,
        }
        results['isp_design_ambient'] = isp_tas

    def _separation_exit_pressure_bar(self, combustion_results=None):
        """Ayrılma ölçütünün çıkış basıncı [bar] — V307/HİBRİT-ORTAM.

        Önce motorun aşırı genişleme denetiminin (``nozzle_expansion_screen``)
        çıkış basıncı: tasarım noktasının ayrılma hükmü ve İrtifa Profili
        aynı sayıyı okur. Kullanıcı C_F verdiğinde denetim koşmaz; o zaman
        irtifa taramasının kendi bağıntısındaki çıkış basıncı (denge
        çözümünün çıkış istasyonu) kullanılır. İkisi de yoksa ``None``
        (ölçüt uygulanamaz; ``design_ambient.sea_level.status`` bunu
        ``not_evaluated`` diye yazar).
        """
        ekran = getattr(self, 'nozzle_expansion_screen', None)
        adaylar = []
        if isinstance(ekran, dict):
            adaylar.append(ekran.get('exit_pressure_bar'))
        try:
            adaylar.append(combustion_results['conditions']['exit']['P'])
        except (KeyError, TypeError):
            pass
        for aday in adaylar:
            if isinstance(aday, bool) or not isinstance(aday, (int, float)):
                continue
            if np.isfinite(aday) and aday > 0.0:
                return float(aday)
        return None

    @staticmethod
    def _gate_finite_cf(cf, ekran):
        """C_F sonluluk/pozitiflik kapısı — NaN aşağı akmaz.

        ÖLÇÜLDÜ: ε ≥ 36'da C_F sıfıra yaklaşıp negatife geçiyor, Isp ile
        bölünen ṁ patlıyor ve çözüm ilerideki bir ``int(NaN)`` çağrısında
        ``cannot convert float NaN to integer`` diye ölüyordu — kullanıcıya
        giden 400 mesajı sorunun ne olduğu hakkında hiçbir şey söylemiyordu.
        Kapı burada, sayının doğduğu yerde kurulur ve NEDENİ söyler.
        """
        if cf is not None and np.isfinite(cf) and cf > 0.0:
            return float(cf)
        eps = ekran.get('expansion_ratio')
        pe = ekran.get('exit_pressure_bar')
        pa = ekran.get('ambient_pressure_bar')
        eps_lim = ekran.get('separation_limit_expansion_ratio')
        oneri = (f' At this chamber pressure the flow separation limit is '
                 f'eps <= {eps_lim:.2f}.' if eps_lim else '')
        raise ValueError(
            f'The nozzle is so heavily over-expanded that the thrust '
            f'coefficient is not physical (C_F = {cf}): with an expansion '
            f'ratio of {eps:.2f} the exit pressure is {pe:.4f} bar against an '
            f'ambient pressure of {pa:.4f} bar, so the nozzle would be pushed '
            f'backwards rather than forwards.{oneri} Reduce the expansion '
            f'ratio, raise the chamber pressure, or analyse the motor at '
            f'altitude.')

    def _get_oxidizer_density(self):
        """Sıvı oksitleyici besleme yoğunluğu [kg/m³] — self.oxidizer_type'a göre.

        Faz, O/F oranından DEĞİL besleme (tank) koşulundan belirlenir
        (denetim bulgusu #2): sıvı-faz besleme varsayılır. Yoğunluk enjeksiyon
        hızına (v=√(2ΔP/ρ)) ve orifis alanına (A=mdot/(Cd·√(2ρΔP))) beslendiği
        için oksitleyiciye göre DOĞRU değer kullanılmalıdır (denetim bulgusu
        #550): eski kod her oksitleyicide N2O yoğunluğu döndürüp LOX/H2O2
        enjektör hız/orifis boyutunu ~%20-30 hatalı veriyordu.

        - N2O: self-pressurized, KULLANICININ tank sıcaklığındaki doygun
          sıvı. Kaynak, tank blowdown bloğunun okuduğu AYNI doygunluk
          modelidir (``hrma.analysis.tank_blowdown.N2OSaturation``);
          erişilemezse external_data_fetcher, o da yoksa
          N2O_LIQUID_DENSITY_SAT_25C (≈745 kg/m³, NIST WebBook,
          Lemmon & Span 2006).
        - LOX / H2O2 / diğer: merkezi oksitleyici tablosundan
          (PropellantDatabase) işletme sıvı yoğunluğu (LOX≈1141 kg/m³ @ 90 K,
          H2O2 %98 =1438,1 kg/m³ @ 293,15 K — 28 Ağu düzeltmesi; buradaki eski
          "≈1450 @ 25°C" %100 SAF H₂O₂'nin değeriydi, %98'in değil).
          fetch_nist_oxidizer_properties bu
          akışkanları desteklemeyip sessizce N2O'ya düştüğünden (ve LOX 25°C'de
          kritik-üstü/gaz olacağından) tek doğruluk kaynağı olarak merkezi
          tablo okunur — magic-number tekrarından da kaçınılır.
        """
        ox_name = (getattr(self, 'oxidizer_type', None) or 'n2o').lower()

        if ox_name == 'n2o':
            # D15/P1B1-03 — TANK SICAKLIĞI ENJEKTÖR ZİNCİRİNE BAĞLANDI.
            # ÖLÇÜLDÜ (docs/scofield/raw/OH/D15/hibrit/a1/once.json): burada
            # ``T_tank = 298.15`` SABİT yazılıydı ve self.tank_temperature
            # hiç okunmuyordu. tank_temperature = None/280/293,15/305 K'nin
            # DÖRDÜNDE de enjektör 742,933 kg/m³ görüyordu (ayrık yoğunluk
            # sayısı = 1), oysa AYNI yanıttaki blowdown bloğu sırasıyla
            # 785,10 / 870,44 / 785,10 / 661,16 kg/m³ yayımlıyordu — 280 K'de
            # %14,65 fark. Modülün kendi künyesi (bkz. yukarıdaki
            # TANK_TEMPERATURE_DEFAULT_K yorumu) "iki modül de aynı 293,15 K
            # değerini kullanır — tek kaynak" diyordu; kod tersini yapıyordu.
            # Artık sıcaklık kullanıcıdan gelir ve yoğunluk, tank bloğunun
            # okuduğu AYNI doygunluk modelinden çözülür: tek kaynak, tek sayı.
            T_tank = (float(self.tank_temperature)
                      if getattr(self, 'tank_temperature', None) is not None
                      else TANK_TEMPERATURE_DEFAULT_K)
            try:
                from hrma.analysis.tank_blowdown import N2OSaturation
                rho = float(N2OSaturation().rho_l(T_tank))
                if np.isfinite(rho) and rho > 0.0:
                    return rho
            except ImportError:
                pass
            except ValueError:
                # Doyma zarfının dışı (kritik nokta üstü / üçlü nokta altı).
                # Burada sayı UYDURULMAZ: doygun sıvı N2O yoktur, dolayısıyla
                # self-pressurized besleme varsayımı da yoktur. Fail-closed —
                # hata çağıranın kapısına kadar çıkar ve alanı adıyla söyler.
                raise ValueError(
                    f'tank_temperature = {T_tank:.2f} K is outside the '
                    f'saturated-liquid envelope of N2O, so there is no '
                    f'liquid feed density to size the injector with. Supply '
                    f'a tank temperature between the triple point and the '
                    f'critical point (182.33 K < T < 309.52 K, NIST '
                    f'WebBook).')
            # ÖH D18 (kalem OH-Z1-06) — ESKİ GEREKÇE BAYATTI, YENİDEN
            # TÜRETİLDİ. Buradaki yorum şunu diyordu: "doygunluk basıncının
            # üzerinde besleme basıncı ver ki SIVI DAL çözülsün". O gerekçe
            # Z1 onarımından (2026-08-27) önce doğruydu: fetch_nist_oxidizer_
            # properties o zaman CoolProp'a PropsSI(T, P) soruyordu ve P
            # doyma basıncının altına düşerse BUHAR dalı çözülüyordu (ölçülen
            # 434 katlık faz sızıntısı). Z1'den beri yoğunluk sorulan
            # SICAKLIKTAKİ DOYMUŞ SIVI değeridir ve basınç argümanı çözüme
            # HİÇ GİRMEZ — bu bloğun 1,2·Pc / 60 bar seçimi artık hiçbir dalı
            # açmıyor. ÖLÇÜLDÜ (once.json, OH_Z1_06; taban 9071a64,
            # T=293,15 K): pressure = 1 / 30 / 60 / 200 / 1e6 bar için
            # yoğunluk BİREBİR 785,1039703874175 kg/m³ (benzersiz değer 1).
            # Değer imza uyumluluğu için korunur ve bu fonksiyondan DIŞARI
            # ÇIKMAZ (çağıran yalnız props['density'] okur); künyeye giren
            # 'pressure' yankısı da bu yerel çağrının içinde kalır.
            # Bağımsızlık bekçisi: tests/test_d18_hibrit_a1.py::
            # TestOHZ106BasincYogunluguEtkilemiyor.
            P_kunye_bar = max(1.2 * self.P_c, 60.0)  # bar — yalnız imza dolgusu
            try:
                props = data_fetcher.fetch_nist_oxidizer_properties(
                    'n2o', temperature=T_tank, pressure=P_kunye_bar
                )
                rho = float(props.get('density', 0.0))
                # Sıvı faz makulluk penceresi: doygun sıvı N2O 25°C'de ~745,
                # 20°C'de ~785 kg/m³ (NIST WebBook). Pencere dışı → fallback.
                if 500.0 < rho < 1000.0:
                    return rho
            except Exception:
                pass
            return N2O_LIQUID_DENSITY_SAT_25C  # NIST WebBook (Lemmon & Span 2006)

        # LOX / H2O2 / diğer: merkezi tablodan işletme sıvı yoğunluğu.
        try:
            from hrma.data.propellant_database import PropellantDatabase
            props = PropellantDatabase().get_propellant_properties(ox_name)
            if props and props.get('density'):
                rho = float(props['density'])
                if 300.0 < rho < 2000.0:  # sıvı oksitleyici makulluk penceresi
                    return rho
        except Exception:
            pass

        warnings.warn(
            f"Bilinmeyen/erişilemeyen oksitleyici yoğunluğu '{ox_name}' — "
            "N2O değerine düşürüldü; enjektör boyutlandırması yaklaşık olabilir"
        )
        # D15/P1B1-06: SESSİZ YEDEK OLMAZ. Bu dal başka bir itici için N₂O'nun
        # yoğunluğunu kullanıyor ve o sayı enjektör orifis alanına, akış
        # hızına ve atomizasyona giriyor; hüküm konsolda kalırsa kullanıcı
        # kendi oksitleyicisinin boyutlandırıldığını sanır.
        self._hukum_kaydet({
            'gate': 'oxidizer_density_resolution',
            'status': 'fallback',
            'quantity': 'oxidizer_liquid_density',
            'requested': str(ox_name),
            'value': float(N2O_LIQUID_DENSITY_SAT_25C),
            'used_instead': 'n2o',
            'unit': 'kg/m^3',
            'basis': ('the density of the oxidiser you selected could not be '
                      'resolved from the propellant database, so the saturated '
                      'N2O value at 25 C was used. Injector orifice area, '
                      'injection velocity and atomisation are sized from this '
                      'number and therefore describe N2O, not the selected '
                      'oxidiser.'),
        })
        return N2O_LIQUID_DENSITY_SAT_25C

    def _grain_port_layout_name(self):
        return ('single_central_port' if int(self.port_count) == 1
                else 'single_ring_tangent_at_burnout')

    def _grain_sizing_formula(self):
        if int(self.port_count) == 1:
            return ('grain outer diameter = final port diameter + '
                    '2 × residual web')
        return ('grain outer diameter = final port diameter × '
                '(1 + 1/sin(π/N)) + 2 × residual web')

    def _raise_grain_envelope_exceeded(self, max_port, t_asim):
        """Kullanıcı kamara çapı son portları taşıyamıyor: adlı ret.

        v3.0.1 kulvar P (ana model kararı). Yalnız ``chamber_diameter_input``
        verildiğinde çağrılır; sayılar bu koşunun kendi yürüyüşünden gelir.
        """
        n = int(self.port_count)
        d_o = float(self.chamber_diameter_input)
        t = float(self.residual_web)
        d_son = float(self.D_port_final)
        gereken = grain_outer_diameter_for_ports_m(d_son, n, t)
        # Gereken en küçük çap 0,1 mm'ye YUKARI yuvarlanır (mesajdaki sayı
        # girildiğinde kapıdan geçsin diye; aşağı yuvarlama sığmayan bir
        # sayı önerirdi).
        gereken_mm = float(np.ceil(gereken * 1e4 - 1e-9) / 10.0)
        if n == 1 and t > 0.0 and d_son <= d_o:
            neye = ('into the residual web you declared (the port itself '
                    'stays inside the case)')
        elif n == 1:
            neye = 'into the chamber wall (case)'
        else:
            neye = ('into the neighbouring ports and/or the chamber wall '
                    '(single-ring layout)')
        # Eyleme dönük sayı (gereken en küçük çap) cümlenin BAŞINDADIR:
        # ölçüldü (Playwright, 19 Eki) arayüz sunucu cümlesini ~300 karakterde
        # kesiyor; sona konan öneri ekranda görünmüyordu.
        mesaj = (
            f'No design was published: the chamber diameter '
            f'{d_o * 1e3:.1f} mm is below the {gereken_mm:.1f} mm minimum '
            f'that the final fuel port(s) of this {float(self.t_b):g} s burn '
            f'need ({n} x {d_son * 1e3:.1f} mm, '
            f'{self._grain_sizing_formula()}, residual web {t * 1e3:g} mm). '
            f'The burn would reach {neye} at t = {float(t_asim):.3f} s. '
            f'Enter at least {gereken_mm:.1f} mm, leave the field at 0 so '
            f'HRMA sizes the grain to the final ports, or reduce the burn '
            f'time, the port count or the residual web; the burn is not '
            f'clipped and no smaller motor is substituted.')
        raise GrainEnvelopeError(mesaj, [{
            'field': 'chamber_diameter_input',
            'reason': 'grain_envelope_too_small_for_final_ports',
            'submitted': d_o * 1e3,
            'required_min': gereken_mm,
            'unit': 'mm',
            'port_count': n,
            'port_layout': self._grain_port_layout_name(),
            'final_port_diameter_mm': d_son * 1e3,
            'max_final_port_diameter_mm': float(max_port) * 1e3,
            'residual_web_mm': t * 1e3,
            'residual_web_source': self.residual_web_source,
            'envelope_reached_at_s': float(t_asim),
            'burn_time_requested_s': float(self.t_b),
            'sizing_rule': self._grain_sizing_formula(),
            'message': mesaj,
        }])

    def _grain_sizing_rule_block(self):
        """Grain dış zarfı künyesi — ``grain_design`` ve üst düzeyde AYNI."""
        if self.port_grain is not None:
            return self._port_layout_sizing_rule()
        n = int(self.port_count)
        t = float(getattr(self, 'residual_web', 0.0))
        d_son = float(getattr(self, 'D_port_final', 0.0) or 0.0)
        kullanici = bool(self.chamber_diameter_input > 0)
        blok = {
            'name': ('user_chamber_diameter_kept' if kullanici
                     else 'final_port_envelope'),
            'formula': self._grain_sizing_formula(),
            'port_count': n,
            'port_layout': self._grain_port_layout_name(),
            'layout_factor': grain_port_layout_factor(n),
            'final_port_diameter_mm': d_son * 1e3,
            'required_outer_diameter_mm': (
                grain_outer_diameter_for_ports_m(d_son, n, t) * 1e3),
            'grain_outer_diameter_mm': float(self.D_ch) * 1e3,
            'chamber_diameter_source': ('user_input' if kullanici
                                        else 'derived_from_final_ports'),
            'residual_web_mm': t * 1e3,
            'residual_web_source': getattr(self, 'residual_web_source',
                                           'default_zero_idealisation'),
            'chamber_inner_equals_grain_outer': True,
            'liner_insulation_modelled': False,
            'basis': GRAIN_SIZING_RULE_BASIS,
            'superseded_rule': GRAIN_SUPERSEDED_RULE,
        }
        if t == 0.0:
            blok['idealisation'] = GRAIN_ZERO_RESIDUAL_WEB_DECLARATION
        if kullanici:
            blok['fit_gate'] = (
                'the final ports must fit the chamber diameter you supplied: '
                + self._grain_sizing_formula()
                + ' <= chamber diameter, otherwise the request is rejected '
                '(HTTP 422, grain_envelope_too_small_for_final_ports); the '
                'fuel left outside the final ports is published as residual '
                'fuel (fuel_mass_residual_kg, fuel_sliver_fraction)')
        if n >= 7:
            blok['layout_note'] = (
                'for N >= 7 the single ring is a valid layout but not the '
                'densest one (N = 7: a centre port plus a ring of six needs '
                '3.0 x D_port_final, the single ring 3.305 x); HRMA sizes the '
                'single ring')
        return blok

    def _design_fuel_grain(self):
        """Design fuel grain geometry using correct hybrid rocket equations.

        Port oksitleyici akısı G_ox = mdot_ox / A_port bir TASARIM
        parametresidir ve enjektör orifis akısından (rho·v_enjeksiyon)
        tamamen ayrıdır (denetim bulgusu #1). Grain boyu, yakıt üretim
        kapanışından çözülür: mdot_f = rho_f · π · D_port · L · r_dot
        (Sutton & Biblarz 9. baskı, Böl. 16, yakıt üretim denklemi).
        """
        # --- Enjektör parametreleri (YALNIZ enjektör tasarımı için) ---
        # ÖH D26 / P14M2-05(+b): oran ÇIPLAK 0,2 literaliydi; artık chug
        # kararlılık ölçütünün TEK kaynağından türetiliyor (NASA SP-8089
        # tavsiyesi ΔP/Pc >= %20 — aynı sayı ürünün uyarı/karar zincirinde
        # zaten CHUG_DP_RATIO_RECOMMENDED adıyla yaşıyor). Sayı bugün AYNI
        # (0,20), değişen tek şey KAYNAĞI: eşik kıpırdadığında enjektör de
        # kıpırdar. Sutton & Biblarz 9. baskı Böl. 8 aynı %20 mertebesini
        # tipik tasarım düşümü olarak verir.
        delta_P = CHUG_DP_RATIO_RECOMMENDED * self.P_c  # bar
        rho_ox = self._get_oxidizer_density()  # kg/m³ — oxidizer_type'a göre sıvı besleme yoğunluğu
        # Bernoulli: v = sqrt(2·ΔP/ρ) — yoğunluk, akan akışkanın yoğunluğuyla
        # TUTARLI (denetim bulgusu #3; eski kodda 1220 hardcoded idi)
        injection_velocity = np.sqrt(2 * delta_P * 1e5 / rho_ox)  # m/s

        # Store injector parameters for results output
        self._inj_delta_P = delta_P          # bar
        self._inj_velocity = injection_velocity  # m/s
        self._inj_rho_ox = rho_ox            # kg/m³

        # --- Port boyutlandırma ---
        # Öncelik (v2.5.2): kullanıcı başlangıç port ÇAPINI verdiyse geometri
        # doğrudan ondan gelir; G_ox tasarım akısı bu durumda SONUÇtur
        # (G_ox = mdot_ox / A_port), girdi değil. Çap verilmediyse eski yol:
        # G_ox = mdot_ox / A_port  =>  A_port = mdot_ox / G_ox_design
        # (bulgu #1 düzeltmesi; G_ox_design varsayılanı 350 kg/m²·s).
        # v2.6.2 (F046): N portlu grain. D_port TEK portun çapıdır; akı toplam
        # port alanından hesaplanır: G_ox = mdot_ox / (N · A_tek).
        if self.port_layout_request is not None:
            return self._design_port_layout_grain()
        N_port = self.port_count
        if self.initial_port_diameter is not None:
            self.D_port_initial = self.initial_port_diameter
            A_single_initial = np.pi * (self.D_port_initial / 2.0) ** 2
            A_port_initial = N_port * A_single_initial
            G_ox_initial = self.mdot_ox / A_port_initial
            self.G_ox_design = G_ox_initial
            if G_ox_initial > OX_FLUX_FLOODING_WARN_KG_M2S:
                self._port_flux_flooding_record(G_ox_initial)
                warnings.warn(
                    f"G_ox = {G_ox_initial:.0f} kg/m²·s flooding sınırına "
                    "(~600-700 kg/m²·s) yakın/üstünde — başlangıç port çapını "
                    "büyütün (Sutton & Biblarz 9. baskı, Böl. 16)"
                )
        else:
            G_ox_initial = self.G_ox_design  # kg/m²·s
            A_port_initial = self.mdot_ox / G_ox_initial   # TOPLAM port alanı
            A_single_initial = A_port_initial / N_port
            self.D_port_initial = 2 * np.sqrt(A_single_initial / np.pi)

        # --- Regresyon hızı: akı tabanı self.flux_mode (H-7, 6 Eki 2026) ---
        # VARSAYILAN 'ox': r = a·G_ox^n — depodaki katsayılar G_ox tabanlı
        # fitlerdir (Karabeyoglu ve ark. 2007 §III.A; Sutton 9 Eş. 16-2
        # s. 602; Mishra Eş. 9.13 s. 320). 'total' seçilirse Marxman biçimi
        # r = a·G_total^n, G_total = G_ox + G_fuel (Marxman & Gilbert 1963)
        # koşar; G_fuel r'ye bağlı olduğundan iteratif kapanış yapılır. Eski
        # yorumun "yalnız G_ox r'yi DÜŞÜK tahmin eder, güvenli olmayan yön"
        # gerekçesi F018'de ÇÜRÜTÜLDÜ: G_ox fitini G_total ile beslemek çift
        # sayımdır (regression_analysis modül başlığı).
        # Not: ilk grain boyu tahmini gerektiğinden, L_grain'i önce mdot_f
        # hedefinden (tasarım O/F) türetip sonra Marxman ile tutarlılaştırırız.
        # Başlangıç L_grain tahmini (yalnız G_ox ile, alt sınır):
        # N portlu grain'de yanma çevresi N·π·D'dir (F046).
        r_dot_ox_only = self.a * G_ox_initial ** self.n
        # ÖH D23 / OH-D21-08: bağıntı TEK TANIM NOKTASINDAN
        # (regression_analysis) çözülür; elle yazılmış kopya yok.
        self.L_grain = grain_length_for_fuel_mass_flow_m(
            self.mdot_f, self.rho_f, self.D_port_initial,
            r_dot_ox_only, port_count=N_port)

        # --- Grain boyu <-> regresyon hızı SABİT-NOKTA kapanışı ---
        # v2.6.2 fizik denetimi, bulgu F133: flux_mode='total' iken L_grain ile
        # r_dot KARŞILIKLI bağımlıdır — L → mdot_f → G_fuel → G_total → r → L.
        # Eski kod bu çevrimi TEK GEÇİŞ yapıyordu: r_dot yalnız-G_ox ile
        # kurulan (daha uzun) başlangıç L'sinde bir kez hesaplanıyor, ardından
        # L bu r ile yeniden çözülüyor ama r GERİ GÜNCELLENMİYORDU. Sonuçta
        # saklanan (r_dot_initial, G_total_initial) ikilisi saklanan L_grain
        # ile tutarsız kalıyor, yakıt üretim kapanışı
        # mdot_f = rho_f·N·π·D·L·r_dot bozuluyordu.
        # Çevrim şu haritanın sabit noktasıyla kapatılır:
        #     L_{k+1} = mdot_f / (rho_f · N · π · D · r(L_k))
        # Harita büzülmedir: d ln r / d ln L = n·φ/(1 − n·φ) (φ = G_fuel/G_total,
        # tasarım noktasında φ ≈ (sf/OF)/(1 + sf/OF), O/F=6 için ~0.08), yani
        # eğim |−x| « 1 ve birkaç adımda yakınsar.
        # flux_mode='ox' iken r, L'den bağımsızdır: harita ilk adımda sabit
        # noktaya oturur, eski davranış BİREBİR korunur (etki sıfır).
        # Kaynak: iç tutarlılık gereği (yakıt üretim kapanışı, Sutton & Biblarz
        # 9. baskı Böl. 16) — harici katsayı/korelasyon eklenmemiştir.
        L_iter = self.L_grain
        reg0 = None
        grain_iterations = 0
        grain_converged = False
        for grain_iterations in range(1, GRAIN_LENGTH_FIXED_POINT_MAX_ITER + 1):
            reg0 = RegressionAnalyzer.regression_rate(
                self.a, self.n, G_ox_initial,
                rho_f=self.rho_f, port_diameter=self.D_port_initial,
                grain_length=L_iter, flux_mode=self.flux_mode
            )
            L_next = grain_length_for_fuel_mass_flow_m(
                self.mdot_f, self.rho_f, self.D_port_initial,
                reg0['r_dot'], port_count=N_port)
            rel_change = abs(L_next - L_iter) / max(abs(L_next), 1e-12)
            L_iter = L_next
            if rel_change < GRAIN_LENGTH_FIXED_POINT_TOL:
                grain_converged = True
                break

        self.L_grain = L_iter
        # Yakınsanan L ile SON değerlendirme: saklanan r_dot/G_total artık
        # saklanan L_grain'in tam karşılığıdır (tutarsızlık kalmaz).
        reg0 = RegressionAnalyzer.regression_rate(
            self.a, self.n, G_ox_initial,
            rho_f=self.rho_f, port_diameter=self.D_port_initial,
            grain_length=self.L_grain, flux_mode=self.flux_mode
        )
        self.r_dot_initial = reg0['r_dot']
        self.r_dot = self.r_dot_initial  # For compatibility
        self.G_total_initial = reg0['G_total']
        self._grain_length_iterations = grain_iterations
        self._grain_length_converged = bool(grain_converged)
        if not grain_converged:
            # Sessiz yakınsamama yasak: son iterat kullanılıyorsa kullanıcı
            # bunu bilmeli (aynı sözleşme regression_analysis.py'de de var).
            warnings.warn(
                f"Grain boyu <-> regresyon hızı sabit-nokta iterasyonu "
                f"{GRAIN_LENGTH_FIXED_POINT_MAX_ITER} adımda yakınsamadı "
                f"(n={self.n}, son bağıl değişim {rel_change:.2e}); son "
                f"iterat kullanılıyor.",
                RuntimeWarning
            )
            self.design_warnings.append(_w(
                'warn.hybrid.grain_length_not_converged', 'warning',
                max_iter=GRAIN_LENGTH_FIXED_POINT_MAX_ITER,
                n=round(float(self.n), 3),
                rel_change=float(f"{rel_change:.3e}")))

        # --- Euler time-marching (denetim bulgusu #5 düzeltmesi) ---
        # Sabit 10 adım yerine dt = t_b/200 taban çözünürlüğü; ek olarak ilk
        # adımdaki çap artışı başlangıç çapının %1'ini geçmeyecek şekilde adım
        # sayısı artırılır (ilk adım sıçraması koruması).
        # ÜST SINIR ZORUNLU (2026-07-23 kararlılık denetimi): bu ifade tavansızdı
        # ve uç girdilerde programı fiilen kilitliyordu — burn_time=1e12 için
        # 5.6 TRİLYON adım, thrust=1e-9 için 56 milyon adım hesaplanıyor, süreç
        # dakikalarca dönüp megabaytlarca hata günlüğü üretiyordu (paketli
        # uygulamada bu, kullanıcının Belgeler klasörüne akıyor).
        # 200 000 adım, geçerli tasarım aralığının en kötü hâlinin (~17 000)
        # on katından fazlasıdır; sayısal çözünürlük kaybı yok, kilitlenme yok.
        # Sınıra dayanılırsa sessiz geçilmez: uyarı üretilir.
        num_steps = max(
            200,
            int(np.ceil(self.t_b * 2 * self.r_dot_initial / (0.01 * self.D_port_initial)))
        )
        if num_steps > MAX_BURN_INTEGRATION_STEPS:
            warnings.warn(
                f"Yanma integrasyonu {num_steps:,} adım isteyecekti; "
                f"{MAX_BURN_INTEGRATION_STEPS:,} adımda sınırlandırıldı. "
                "Bu, girdilerin (yanma süresi / itki / port çapı) fiziksel "
                "aralık dışında olduğunu gösterir; sonuçlar güvenilir değildir."
            )
            # D15/P1B1-06: "sonuçlar güvenilir değildir" cümlesi SUNUCU
            # KONSOLUNDA kalıyordu — yani kullanıcı, çözünürlüğü kırpılmış bir
            # integrasyonun sonuçlarını hiçbir işaret görmeden okuyordu.
            self._hukum_kaydet({
                'gate': 'burn_integration_steps',
                'status': 'clamped',
                'quantity': 'integration_steps',
                'requested': int(num_steps),
                'value': int(MAX_BURN_INTEGRATION_STEPS),
                'limit': int(MAX_BURN_INTEGRATION_STEPS),
                'unit': 'steps',
                'basis': ('the time step is chosen so the first port-diameter '
                          'increment stays below 1% of the initial diameter. '
                          'Needing more steps than the cap means the inputs '
                          '(burn time / thrust / port diameter) are outside '
                          'the physical range; the integration was clamped, so '
                          'the burn history is under-resolved.'),
            })
            num_steps = MAX_BURN_INTEGRATION_STEPS
        dt = self.t_b / num_steps
        D_port = self.D_port_initial

        # --- v3.0.1 kulvar P · ZARF KAPISI (kullanıcı kamara çapı) ---------
        # ESKİ KURAL (kaynaksız): kullanıcı kamara çapı verdiyse port çapı
        # 0,8·D_ch/√N'de KIRPILIYOR, yanma erken bitiyor ve tasarım
        # TARGET_NOT_MET ile yayımlanıyordu. 0,8 oranının ne kodda ne
        # literatürde kaynağı vardı; √N yalnız toplam alanı korur, portları
        # zarfa sığdırmaz.
        # YENİ KURAL (ana model kararı): zarfın taşıyabileceği en büyük son
        # port GEOMETRİDEN gelir (``max_port_diameter_in_envelope_m``: N = 1
        # D_o − 2t; N >= 2 tek halka (D_o − 2t)/(1 + 1/sin(π/N))). İstenen
        # yanma süresi bunu aşan bir port gerektiriyorsa yanma gövdeye /
        # komşu porta / beyan edilen artık ete geçerdi — tasarım YAYIMLANMAZ,
        # adlı gerekçeyle reddedilir (GrainEnvelopeError -> uçta 422).
        # Kırpma YOK: yürüyüş istenen süreye kadar sürer ki ret, gereken
        # en küçük kamara çapını ve zarfın aşıldığı anı SAYIYLA söylesin.
        # Kullanıcı kamara çapı vermediyse zarf son portlardan türetilir
        # (``calculate``), kapı kendiliğinden sağlanır.
        if self.chamber_diameter_input > 0:
            max_port = max_port_diameter_in_envelope_m(
                self.chamber_diameter_input, N_port, self.residual_web)
        else:
            max_port = np.inf
        t_zarf_asimi = 0.0 if self.D_port_initial >= max_port else None

        # O/F kayması izleme: anlık mdot_f / O/F / c* / Isp her adımda.
        # Anlık c*/Isp, anlık O/F'den combustion analyzer ile hesaplanır
        # (denetim bulgusu #2): O/F kayması performansa YANSITILIR; eski kod
        # c*/Isp'yi tasarım O/F'sinde donduruyordu. Pahalı denge çözümünü her
        # adımda tekrarlamamak için O/F->c*/Isp tablosu önbelleğe alınır
        # (track_performance=True ise).
        self._of_history = []
        self._cstar_history = []
        self._isp_history = []
        self._time_history = []
        # Port çapı zaman serisi: 3D yanma animasyonu D_port(t)'yi buradan okur
        # (track_performance'dan bağımsız tutulur — geometri her zaman lazım)
        self._port_time_history = []
        self._port_diameter_history = []
        # v2.6.26 — İTKİ-ZAMAN EĞRİSİ. Katı motorda bu eğri vardı, hibritte
        # YOKTU; oysa zaman-adımlı çözücü gereken her şeyi zaten hesaplıyordu
        # (anlık yakıt debisi, anlık c*, anlık Isp) ve yalnızca dışarı
        # vermiyordu. Eğri UYDURULMAZ: her nokta bu döngünün kendi
        # durumundan gelir.
        #     ṁ_toplam(t) = ṁ_ox + ṁ_yakıt(t)          (süreklilik)
        #     F(t)        = ṁ_toplam(t)·Isp(t)·g0       (itki tanımı)
        #     Pc(t)       = ṁ_toplam(t)·c*(t)/(C_D·At)  (debi C_D taşır)
        # Hibritte ṁ_ox sabit, ṁ_yakıt port çapıyla değişir; eğrinin
        # regresif/progresif biçimi bu fizikten çıkar, elle çizilmez.
        self._mdot_total_history = []
        self._thrust_history = []
        self._pc_history = []
        # A9: anlık YAKIT debisi ayrıca saklanır. Bu koşuda ṁ_ox sabit
        # olduğundan ṁ_f = ṁ_toplam − ṁ_ox çıkarılabilirdi; ama O/F bloğu
        # ṁ_ox'un DEĞİŞTİĞİ blowdown durumuyla aynı sözleşmeyi kullanır ve
        # orada böyle bir çıkarma yanlış olurdu. İki durum aynı alan adlarını
        # taşısın diye seri burada da açıkça tutulur.
        self._mdot_f_history = []

        for i in range(num_steps):
            t_now = i * dt
            self._port_time_history.append(t_now)
            self._port_diameter_history.append(D_port)
            A_port = N_port * np.pi * (D_port / 2)**2   # TOPLAM port alanı
            G_ox = self.mdot_ox / A_port  # kg/m²·s oksitleyici akış yoğunluğu

            # Marxman regresyon hızı: r = a · G_total^n (G_total iteratif).
            reg = RegressionAnalyzer.regression_rate(
                self.a, self.n, G_ox,
                rho_f=self.rho_f, port_diameter=D_port,
                grain_length=self.L_grain, flux_mode=self.flux_mode
            )
            r_dot = reg['r_dot']  # m/s

            # Anlık yakıt üretimi ve O/F (kayma izleme) — N portun toplamı
            mdot_f_inst = fuel_mass_flow_kg_s(
                self.rho_f, D_port, self.L_grain, r_dot,
                port_count=N_port)
            of_inst = self.mdot_ox / mdot_f_inst if mdot_f_inst > 0 else self.OF

            # Anlık c*/Isp (O/F shift -> performans, bulgu #2). Tablo
            # önbelleği ile (track_performance açıkken).
            if self.track_performance:
                self._record_performance_sample(t_now, mdot_f_inst, of_inst)

            # Port yarıçapını artır (çap artışı = 2 · yarıçap artışı)
            D_port += 2 * r_dot * dt

            # v3.0.1 kulvar P: zarfın aşıldığı İLK an kaydedilir; kırpma
            # YOK (gerekçe yukarıdaki zarf kapısı yorumunda).
            if t_zarf_asimi is None and D_port > max_port:
                t_zarf_asimi = t_now + dt

        self.D_port_final = D_port
        if t_zarf_asimi is not None:
            self._raise_grain_envelope_exceeded(max_port, t_zarf_asimi)
        # Kırpma kalktığı için yürüyüş daima istenen süreyi tamamlar.
        t_end = self.t_b
        self.t_burn_effective = t_end
        self._port_time_history.append(t_end)
        self._port_diameter_history.append(D_port)

        # Final oxidizer flux hesaplama (TOPLAM port alanı, F046)
        A_port_final = N_port * np.pi * (self.D_port_final / 2)**2
        self.G_ox_final = self.mdot_ox / A_port_final
        self._assess_tested_flux(G_ox_initial)

        # Yanma sonu Marxman regresyonu ve anlık yakıt debisi / O/F (bulgu #6)
        reg_final = RegressionAnalyzer.regression_rate(
            self.a, self.n, self.G_ox_final,
            rho_f=self.rho_f, port_diameter=self.D_port_final,
            grain_length=self.L_grain, flux_mode=self.flux_mode
        )
        r_dot_final = reg_final['r_dot']
        self.G_total_final = reg_final['G_total']
        self.mdot_f_final = fuel_mass_flow_kg_s(
            self.rho_f, self.D_port_final, self.L_grain,
            r_dot_final, port_count=N_port)
        self.OF_final = self.mdot_ox / self.mdot_f_final if self.mdot_f_final > 0 else self.OF

        # --- Zaman serisinin SON NOKTASI (v2.6.27 B1, kalem 4) -------------
        # Döngü t_now = i·dt'yi adımı ATMADAN ÖNCE kaydediyor, bu yüzden itki/
        # basınç/O-F serileri son adımın BAŞINDA bitiyordu. ÖLÇÜLDÜ (t_b = 20 s,
        # kırpılma yok): thrust_curve son t = 19,9 s, port_history son t = 20,0 s
        # — aynı koşunun iki serisi yanma süresi konusunda anlaşmıyordu ve
        # kullanıcı hangisinin doğru olduğunu bilemiyordu. Port serisi zaten
        # son noktayı ekliyordu (yukarıda); performans serileri eklemiyordu.
        # Son nokta UYDURULMAZ: yanma sonu durumu (D_port_final -> G_ox_final ->
        # ṁ_f_final -> O/F_final) bu noktanın hemen üstünde ZATEN çözülmüştür.
        if self.track_performance and self._time_history:
            self._record_performance_sample(t_end, self.mdot_f_final,
                                            self.OF_final)

        # --- Ortalama regresyon hızı (v2.6.2 FİZİK DENETİMİ, bulgu F045) ---
        # ESKİ TANIM: uç noktaların ARİTMETİK ORTALAMA AKISINDA değerlendirilen
        # ANLIK regresyon (r = a·G_ort^n). Bu, deneysel literatürün ve
        # doğrulama veritabanının measured.regression_rate_avg alanının
        # raporladığı büyüklük DEĞİLDİR; oradaki büyüklük UZAY-ZAMAN
        # ORTALAMASIDIR: r̄ = (D_final − D_initial)/(2·t_b).
        # İki tanım aynı değildir: (i) r = a·G^n, n<1 için G'de içbükeydir,
        # Jensen eşitsizliği gereği a·ort(G)^n >= ort(a·G^n); (ii) G_ox(t) ∝ D⁻²
        # azalan-dışbükey olduğundan uç nokta aritmetik ortalaması gerçek zaman
        # ortalamasının üstündedir. Sonuç: eski tanım modelin gerçek sapmasını
        # sistematik olarak MASKELİYORDU.
        # DOĞRULAMA: veritabanında hem r̄ hem D_i/D_f/t_b veren 4 kayıtta
        # (D_f−D_i)/(2·t_b) ile yayımlanan r̄ arasındaki medAPE %0.11 —
        # yani ölçülen büyüklüğün tanımı budur, tartışmaya yer yok.
        # Model D_final'ı ZATEN hesapladığı için bu tanım bedelsiz ve tam
        # tutarlıdır (aynı zamanda m_f_grain ile birebir uyumludur).
        # Kaynak: Chiaverini & Kuo, "Fundamentals of Hybrid Rocket Combustion
        # and Propulsion", AIAA Progress Vol. 218 (2007), Böl. 2; Karabeyoglu
        # et al., JPP 20(6) 2004 — veri indirgeme (çap ölçümü) bölümü.
        # Web erken tükendiyse GERÇEK yanma süresi kullanılır (aksi hâlde
        # ortalama, hiç yaşanmamış bir süreye bölünürdü).
        self.r_dot_avg = ((self.D_port_final - self.D_port_initial)
                          / (2.0 * t_end)) if t_end > 0 else self.r_dot_initial
        # Akı-ortalama tanımı da şeffaflık için saklanır (eski çıktı; hangi
        # tanımın raporlandığı karşılaştırılabilsin diye).
        G_ox_avg = (G_ox_initial + self.G_ox_final) / 2
        reg_avg = RegressionAnalyzer.regression_rate(
            self.a, self.n, G_ox_avg,
            rho_f=self.rho_f, port_diameter=(self.D_port_initial + self.D_port_final) / 2,
            grain_length=self.L_grain, flux_mode=self.flux_mode
        )
        self.r_dot_at_avg_flux = reg_avg['r_dot']

        # Grain'in fiilen ürettiği yakıt kütlesi (denetim bulgusu #6):
        # m_f = rho_f · N · (V_port_final − V_port_initial)
        #     = rho_f · N · (π/4) · (D_final² − D_initial²) · L_grain
        self.m_f_grain = (
            self.rho_f * N_port * (np.pi / 4.0)
            * (self.D_port_final**2 - self.D_port_initial**2)
            * self.L_grain
        )
        # v3.0.1 kulvar P: kararlı tasarım yolunda web ERKEN TÜKENMEZ — zarfı
        # aşan istek yukarıda reddedildi. Bayrak tüketiciler (tasarım özeti,
        # ısıl blok) için False olarak yayımlanır; sözleşme alanları
        # (burn_time_clipped vb.) korunur ve daima "kırpılmadı" der.
        self._web_exhausted = False

        # Store for results
        self.G_ox_initial = G_ox_initial
    
    def _assess_tested_flux(self, G_ox_initial):
        # C11 — SINANAN AKI BANDI: gerileme yasasının sınandığı akı aralığının
        # dışına çıkan motor bunu söyler (hız DEĞİŞMEZ). Eşik ve band tek yerden
        # okunur; pratik üst sınırın üstünü mevcut 'oxidizer_flux_flooding'
        # hükmü taşır, burada ikinci kez yazılmaz. Yalnız katalog çiftinde koşar:
        # kullanıcının kendi çiftinin sınandığı aralık bilinmez.
        # 3.1.0 (zorlama Z3): taşma sınırının üstü yalnız kapı defterine
        # yazılıyordu; 5000 kg/m²·s'de ekranda hiç uyarı yoktu.
        if G_ox_initial > OX_FLUX_FLOODING_WARN_KG_M2S:
            self.design_warnings.append(_w(
                'warn.hybrid.oxidizer_flux_flooding', 'critical',
                flux=round(float(G_ox_initial)),
                limit=round(float(OX_FLUX_FLOODING_WARN_KG_M2S))))
        from hrma.analysis.hybrid_regression_models import tested_flux_assessment
        _oks = str(getattr(self, 'oxidizer_type', '') or '').lower()
        _kat = (hybrid_regression_pair(self.fuel_type, _oks)
                if self.fuel_type in HYBRID_REGRESSION_COEFFICIENTS else None)
        if _kat is not None and np.isclose(self.a, _kat['a'], rtol=1e-3) \
                and np.isclose(self.n, _kat['n'], rtol=1e-3):
            _akis = tested_flux_assessment(self.fuel_type, G_ox_initial,
                                           self.G_ox_final, _oks)
            if _akis['status'] == 'extrapolated':
                self.design_warnings.extend(
                    _w('warn.hybrid.flux_outside_tested_band_htpb'
                       if u['code'] == 'warn.hybrid.flux_outside_tested_band_htpb'
                       else 'warn.hybrid.flux_outside_tested_band',
                       u['severity'], **u['params'])
                    for u in _akis['warnings'])

    def _cf_over_design(self, chamber_pressure_bar):
        """Anlık oda basıncında C_F'in tasarım C_F'ine oranı (3.1.0, Z3 S1-2).

        Sabit nozulda C_F(P_c) = C_F,vakum − ε·P_a/P_c (Sutton Eş. 3-30).
        Regüleli eğri tasarım C_F'ini sabit tutuyordu: port açılırken basınç
        düştüğü için impuls hep fazlaydı (ölçülen: 40 kN/50 s motorda +%0,7,
        200 s'de +%1,5). Tank boşalması yolu bu bağıntıyı zaten kullanır;
        akış ayrılmışsa aynı taban (ayrılma kesitindeki C_F) uygulanır.
        Kayıp çarpanı iki durumda ortaktır, oranda sadeleşir. Genişleme
        oranı çözülemediyse oran 1'dir (C_F sabit kalır).
        """
        P = float(chamber_pressure_bar)
        eps = getattr(self, 'epsilon', None)
        lam = getattr(self, 'lambda_eff', None)
        P_a = float(self.P_a or 0.0)
        if not (np.isfinite(P) and P > 0.0 and eps and lam) or P_a <= 0.0:
            return 1.0
        anahtar = (float(eps), float(self.gamma), float(lam), P_a,
                   float(self.P_c))
        memo = getattr(self, '_cf_oran_memo', None)
        if memo is None or memo[0] != anahtar:
            cf0, pe0 = self._cf_attached(*anahtar[:3])
            memo = (anahtar, None if cf0 is None else (
                cf0 + eps * P_a / self.P_c, pe0 / self.P_c))
            self._cf_oran_memo = memo
        if memo[1] is None:
            return 1.0
        cf_vakum, pe_orani = memo[1]

        def cf(p):
            ekli = cf_vakum - eps * P_a / p
            esik = SUMMERFIELD_FACTOR_DEFAULT * P_a
            if pe_orani * p < esik:
                m = self._mach_from_pressure_ratio(esik / p, self.gamma)
                e_ayr = (self._area_ratio_from_mach(m, self.gamma)
                         if m and m > 1.0 else None)
                if e_ayr and e_ayr > 1.0:
                    ayrik = self._cf_attached(e_ayr, self.gamma, lam, p)[0]
                    ekli = ekli if ayrik is None else max(ekli, ayrik)
            return max(ekli, 0.0)
        taban = cf(float(self.P_c))
        return cf(P) / taban if taban > 0.0 else 1.0

    def _record_performance_sample(self, t, mdot_f, of):
        """O/F, c*, Isp, itki ve oda basıncı serilerine bir an ekler.

        İtki katsayısı o anın oda basıncındadır (``_cf_over_design``).

        İtki ve oda basıncı o anın KENDİ durumundan türer. At hesaplanmıştır
        (calculate() sırası: At -> _design_fuel_grain); yoksa Pc uydurulmaz.
        Pc BAR cinsindendir (katı motorun thrust_curve sözleşmesi) ve C_D
        SÖZLEŞMESİYLE okunur: boyutlandırma At = ṁ·c*/(Pc·C_D) olduğundan
        geri okuma Pc = ṁ·c*/(C_D·At) olmak zorundadır (F3-1; ölçüldü: C_D'siz
        okuma t = 0'da 30,00 yerine 29,40 bar veriyordu).
        """
        cstar, isp = self._instantaneous_performance(of)
        at = getattr(self, 'At', None)
        pc_bar = ((self.mdot_ox + mdot_f) * cstar
                  / (THROAT_DISCHARGE_COEFFICIENT * at) / 1e5
                  if at and at > 0 else float('nan'))
        isp *= self._cf_over_design(pc_bar)
        self._of_history.append(of)
        self._cstar_history.append(cstar)
        self._isp_history.append(isp)
        self._time_history.append(t)
        mdot_total = self.mdot_ox + mdot_f
        self._mdot_total_history.append(mdot_total)
        self._mdot_f_history.append(mdot_f)
        self._thrust_history.append(mdot_total * isp * self.g0)
        self._pc_history.append(pc_bar)

    def _port_flux_flooding_record(self, flux, source=None):
        """D15/P1B1-06: port çapından ya da port düzeninden TÜREYEN akı."""
        self._hukum_kaydet({
            'gate': 'oxidizer_flux_flooding',
            'status': 'out_of_band',
            'quantity': 'G_ox_initial',
            'value': float(flux),
            'limit': float(OX_FLUX_FLOODING_WARN_KG_M2S),
            'unit': 'kg/m^2.s',
            'source': source or ('derived from the initial port diameter you '
                                 'supplied'),
            'port_diameter_m': float(self.D_port_initial),
            'basis': ('Sutton & Biblarz 9th ed. Ch.16: above roughly '
                      '600-700 kg/m^2.s the hybrid port floods, the '
                      'flame lifts off the fuel surface and the '
                      'regression correlation stops describing the '
                      'motor. Enlarge the initial port diameter.'),
        })

    def _port_split_viscosity(self):
        """Farklı çaplı portların debi bölüşümü için gaz viskozitesi (bir kez)."""
        if getattr(self, '_port_gas', None) is None:
            from hrma.analysis.hybrid_port_layout import port_gas_viscosity
            self._port_gas = port_gas_viscosity(
                self.fuel_type, (self.oxidizer_type or 'n2o').lower(),
                self.P_c * 1e5)
        return self._port_gas

    def _port_layout_sizing_rule(self):
        """Seçilen düzende dış zarfın künyesi (``layout_factor`` tanımsızdır)."""
        g = self.port_grain
        kullanici = bool(self.chamber_diameter_input > 0)
        return {
            'name': ('user_chamber_diameter_kept' if kullanici
                     else 'final_port_envelope'),
            'formula': 'grain outer diameter = outermost reach of the final '
                       'ports + 2 × residual web',
            'port_count': int(self.port_count),
            'port_layout': g.port_set.shape,
            'layout_factor': None,
            'final_port_diameter_mm': float(self.D_port_final) * 1e3,
            'required_outer_diameter_mm': g.required_outer_diameter_m * 1e3,
            'grain_outer_diameter_mm': float(self.D_ch) * 1e3,
            'chamber_diameter_source': ('user_input' if kullanici
                                        else 'derived_from_final_ports'),
            'residual_web_mm': float(self.residual_web) * 1e3,
            'residual_web_source': self.residual_web_source,
            'chamber_inner_equals_grain_outer': True,
            'liner_insulation_modelled': False,
            'basis': (
                'selected fuel port layout: every port recedes normal to its '
                'surface for the whole burn; the residual web is left between '
                'neighbouring ports and to the chamber wall (section geometry '
                'of hrma/analysis/hybrid_port_geometry.py)'),
        }

    def _design_port_layout_grain(self):
        """Seçilen port düzeniyle tane: kesit, boy, yanma geçmişi, kütleler.

        Çevre, alan ve hidrolik çap port nesnesinden gelir
        (``hybrid_port_layout`` / ``hybrid_grain_sizing``). Kural eski tanenin
        aynısı: toplam akış alanı tasarım akısından, boy t = 0'daki O/F'den
        (ya da istenirse yanma ortalamasından); kamara verilmediyse tane dış
        çapı son portlar + bırakılan duvar. Port ÇAPI girildiyse formun port
        sayısıyla birlikte akış ALANINI verir, düzen o alanla kurulur.
        """
        from hrma.analysis import hybrid_port_layout as hpl
        if self.initial_port_diameter is not None:
            self.G_ox_design = self.mdot_ox / (
                self._form_port_count * np.pi
                * (self.initial_port_diameter / 2.0) ** 2)
        G0 = float(self.G_ox_design)
        try:
            grain = hpl.size_for_motor(
                self.port_layout_request, oxidizer_flow_kg_s=self.mdot_ox,
                of_ratio=self.mdot_ox / self.mdot_f, burn_time_s=self.t_b,
                initial_flux_kg_m2_s=G0, fuel_density_kg_m3=self.rho_f,
                regression_a=float(self.a), regression_n=float(self.n),
                regression_source='regression pair of this motor',
                flux_mode=self.flux_mode,
                chamber_diameter_m=self.chamber_diameter_input or None,
                viscosity=self._port_split_viscosity, thrust_n=float(self.F),
                cstar_of=lambda of: self._instantaneous_performance(of)[0],
                l_over_d_max=GRAIN_LD_WARN_THRESHOLD)
        except hpl.PortLayoutError as exc:
            raise GrainEnvelopeError(str(exc), [exc.record()]) from None
        self.port_grain = grain
        self.port_count = grain.port_count
        h = grain.sizing.history
        self.L_grain = grain.length_m
        # Kesiti daire olmayan portta "port çapı" hidrolik çaptır (4A/P).
        self.D_port_initial = grain.hydraulic_diameter_m(0.0)
        self.D_port_final = grain.hydraulic_diameter_m(1.0)
        self.G_ox_initial = G0
        self.G_ox_final = self.mdot_ox / grain.flow_area_m2(1.0)
        en_yuksek = max(float(np.max(g))
                        for g in h['oxidizer_flux_kg_m2_s'].values())
        if en_yuksek > OX_FLUX_FLOODING_WARN_KG_M2S:
            self._port_flux_flooding_record(
                en_yuksek, 'highest port flux of the selected port layout')
        yuzey = [self.rho_f * self.L_grain * grain.burning_perimeter_m(x)
                 for x in (0.0, 1.0)]
        self.r_dot_initial = float(h['fuel_flow_kg_s'][0]) / yuzey[0]
        self.r_dot = self.r_dot_initial
        self.mdot_f_final = float(h['fuel_flow_kg_s'][-1])
        self.OF_final = self.mdot_ox / self.mdot_f_final
        # Akı tabanı yakıtı da sayıyorsa (``total``) boy ortalaması: yarısı.
        yari = 0.5 if self.flux_mode != 'ox' else 0.0
        self.G_total_initial = G0 + yari * float(
            h['fuel_flow_kg_s'][0]) / grain.flow_area_m2(0.0)
        self.G_total_final = self.G_ox_final + yari * self.mdot_f_final \
            / grain.flow_area_m2(1.0)
        self._grain_length_iterations = grain.sizing.block['solver'][
            'web_passes']
        self._grain_length_converged = True
        self._assess_tested_flux(G0)

        for ad in ('_of_history', '_cstar_history', '_isp_history',
                   '_time_history', '_mdot_total_history', '_thrust_history',
                   '_pc_history', '_mdot_f_history'):
            setattr(self, ad, [])
        zaman = [float(t) for t in h['time_s']]
        self._port_time_history = zaman
        self._port_diameter_history = [
            float(v) for v in grain.path.hydraulic]
        self._port_web_history = {
            ad: [max(float(v), 0.0) for v in w] for ad, w in h['web_m'].items()}
        if self.track_performance:
            for t, mf in zip(zaman, h['fuel_flow_kg_s']):
                self._record_performance_sample(t, float(mf),
                                                self.mdot_ox / float(mf))
        self.t_burn_effective = self.t_b
        agirlik = {p.name: p.count * p.free_perimeter_m(0.0)
                   for p in grain.port_set.ports}
        self.r_dot_avg = sum(agirlik[a] * grain.webs_m[a] for a in agirlik) \
            / sum(agirlik.values()) / self.t_b
        self.r_dot_at_avg_flux = float(self.a) * (
            0.5 * (G0 + self.G_ox_final)) ** float(self.n)
        self.m_f_grain = grain.fuel_burned_kg()
        self._web_exhausted = False

    # -- tanenin zarfı ve hacmi: tek dairesel, N daire ya da seçilen düzen --
    def _grain_outer_diameter_m(self):
        """Yanma sonu portlarını saran en küçük tane dış çapı [m]."""
        if self.port_grain is not None:
            return self.port_grain.required_outer_diameter_m
        return grain_outer_diameter_for_ports_m(
            self.D_port_final, self.port_count, self.residual_web)

    def _wall_to_case_final_m(self):
        """Yanma sonunda kasaya kalan et [m]."""
        if self.port_grain is not None:
            return self.port_grain.wall_to_case_m()
        return 0.5 * (float(self.D_ch)
                      - grain_port_layout_factor(self.port_count)
                      * float(self.D_port_final))

    def _burning_surface_m2(self):
        """Yanan yakıt yüzeyi, t = 0, bütün portlar [m²]."""
        if self.port_grain is not None:
            return self.port_grain.burning_perimeter_m(0.0) * self.L_grain
        return float(self.port_count) * np.pi * float(self.D_port_initial) \
            * float(self.L_grain)

    def _internal_web_warning(self):
        """Portlar arasındaki duvar yanma sonunda bitiyorsa ayrı uyarı.

        Eski N daireli düzende duvar, CAD'in çizdiği eşit aralıktan okunur
        (``motor_assembly._coklu_port``): kamara son portlara tam oturuyorsa
        ve artık et yoksa portlar birbirine değer.
        """
        from hrma.analysis import hybrid_port_geometry as hpg
        grain = self.port_grain
        if grain is not None:
            duvar = grain.wall_between_ports_m()
            kopuk = grain.unsupported_fuel_kg
        elif self.port_count > 1:
            n, s = self.port_count, float(np.sin(np.pi / self.port_count))
            r_o, d1 = 0.5 * float(self.D_ch), float(self.D_port_final)
            r_p = (r_o + 0.5 * d1) / (1.0 + 2.0 * s)
            duvar = 2.0 * r_p * s - d1

            def kopuk():
                ps = hpg.circular_ring(n, float(self.D_port_initial), r_p,
                                       2.0 * r_o)
                w = 0.5 * (d1 - float(self.D_port_initial))
                return self.rho_f * self.L_grain * float(sum(ps.state(
                    w * (1.0 + 1e-6)).detached_fuel_areas_m2))
        else:
            return
        from hrma.analysis.hybrid_port_layout import WEB_GONE_M
        if duvar is None or duvar > WEB_GONE_M:
            return
        self.design_warnings.append(_w(
            'warn.hybrid.wall_between_ports_gone', 'warning',
            port_count=int(self.port_count),
            mass_kg=round(float(kopuk()), 3)))

    def _resolve_contraction_ratio(self):
        """(A_c/A_t, kaynak) — daralma oranının TEK tanım noktası.

        Kullanıcı bir değer verdiyse o geçerlidir; vermediyse oda kesiti grain
        dış zarfından bilindiği için geometriden türetilir.

        v2.6.26: bu çözüm yalnız `_finite_area_combustor` içinde duruyordu ve
        lüle tasarımcısına HİÇ geçirilmiyordu. Ölçüldü: kullanıcı 4.0
        girdiğinde yanıtın bir yerinde `finite_area_combustor.contraction_ratio
        = 4.0 (user input)` yazarken lüle konturunda
        `convergent.contraction_ratio = 2.25` kalıyor ve yakınsak koni boyu hiç
        değişmiyordu — tek sonuçta iki çelişkili daralma oranı. Tek kaynağa
        indirildi.
        """
        cr_user = getattr(self, 'contraction_ratio_input', None)
        cr_geom = None
        if getattr(self, 'D_ch', 0) and getattr(self, 'd_t', 0):
            cr_geom = (self.D_ch / self.d_t) ** 2
        kullanici_verdi = bool(cr_user and float(cr_user) > 1.0)
        cr = float(cr_user) if kullanici_verdi else cr_geom
        if not cr or cr <= 1.0:
            return None, None
        return cr, ('user input' if kullanici_verdi else 'chamber geometry')

    def _finite_area_combustor(self):
        """Sonlu alanlı yanma odası: kontraksiyon oranından basınç kaybı.

        v2.6.26 — ÖLÜ ALAN DÜZELTMESİ. Arayüzdeki ``combustion_type``
        seçicisi ve ``contraction_ratio`` alanı ölçümde çıktının HİÇBİR
        yaprağını değiştirmiyordu: ``self.combustion_type`` sınıfta yalnız
        bir kez ATANIYOR, hiç okunmuyordu; ``contraction_ratio`` ise motora
        hiç geçirilmiyordu. Kullanıcı bir yanma modeli seçtiğini sanıyordu.

        Fizik (Sutton & Biblarz, Roket Tahrik Elemanları, Böl. 3; Huzel &
        Huang, NASA SP-125, Böl. 4): sonsuz alanlı oda varsayımında odadaki
        akış hızı sıfır kabul edilir ve enjektör yüzü basıncı ile nozul
        durgunluk basıncı eşittir. Gerçek odada kesit sonludur; akış boğaza
        doğru hızlanır, odada sonlu bir Mach sayısı oluşur ve enjektör
        yüzündeki basınç nozul girişindekinden YÜKSEKTİR. Oda Mach sayısı,
        izentropik alan bağıntısının ses altı kökünden gelir:

            A_c/A_t = (1/M)·[ (2/(g+1))·(1 + (g-1)/2·M²) ]^((g+1)/(2(g-1)))

        Enjektör yüzü / nozul durgunluk basıncı oranı ise sıkıştırılabilir
        akışın durgunluk bağıntısıdır:

            p_inj/p_c = (1 + (g-1)/2·M_c²)^(g/(g-1))

        CR büyüdükçe M_c -> 0 ve oran -> 1; yani sonsuz alan çözümü bu
        modelin limit hâlidir. Bu, bir uydurma düzeltme katsayısı DEĞİL,
        aynı denklemin sonlu kesit için çözülmüş hâlidir.

        Döndürür: ``None`` (model uygulanmadı) veya sonuç sözlüğü.
        """
        if str(getattr(self, 'combustion_type', 'infinite')).lower() != 'finite':
            return None
        gamma = float(getattr(self, 'gamma', 1.2) or 1.2)
        if not (1.0 < gamma < 2.0):
            return None

        # Kontraksiyon oranı TEK KAYNAKTAN (_resolve_contraction_ratio):
        # eskiden bu blok yalnız buradaydı ve lüle konturu aynı sayıyı
        # görmüyordu — aynı yanıtta iki farklı daralma oranı çıkıyordu.
        cr, source = self._resolve_contraction_ratio()
        if not cr:
            return None

        # İzentropik alan bağıntısının SES ALTI kökü (ikiye bölme; A/A* alan
        # oranı M<1 bölgesinde M ile monoton azalır, kök tektir).
        exponent = (gamma + 1.0) / (2.0 * (gamma - 1.0))

        def area_ratio(mach):
            return (1.0 / mach) * ((2.0 / (gamma + 1.0))
                                   * (1.0 + 0.5 * (gamma - 1.0) * mach ** 2)) ** exponent

        lo, hi = 1e-6, 1.0
        for _ in range(200):
            mid = 0.5 * (lo + hi)
            if area_ratio(mid) > cr:
                lo = mid
            else:
                hi = mid
        mach_c = 0.5 * (lo + hi)

        stagnation_ratio = (1.0 + 0.5 * (gamma - 1.0) * mach_c ** 2) ** (
            gamma / (gamma - 1.0))
        injector_face_bar = self.P_c * stagnation_ratio

        # Çok küçük kontraksiyonda oda tıkanmaya yaklaşır — uyar, kırpma.
        if cr < 2.0:
            self.design_warnings.append(_w(
                'warn.hybrid.contraction_ratio_low', 'warning',
                contraction_ratio=round(cr, 2),
                chamber_mach=round(mach_c, 3)))

        return {
            'model': 'finite-area combustor',
            'contraction_ratio': round(cr, 3),
            'contraction_ratio_source': source,
            'chamber_mach': round(mach_c, 4),
            'injector_face_pressure_bar': round(injector_face_bar, 3),
            'stagnation_pressure_ratio': round(stagnation_ratio, 5),
            'pressure_loss_percent': round((stagnation_ratio - 1.0) * 100.0, 3),
            'basis': ('Isentropic area-Mach relation (subsonic root) plus the '
                      'compressible stagnation relation; Sutton & Biblarz Ch.3, '
                      'Huzel & Huang NASA SP-125 Ch.4. The infinite-area '
                      'assumption is the CR -> infinity limit of this model.'),
        }

    def _tank_blowdown_block(self):
        """N₂O kendinden-basınçlı tank blowdown bloğu (yol haritası A1).

        hrma/analysis/tank_blowdown.py bu sürüme kadar motor sonucuna HİÇ
        bağlı değildi (yalnız injector_design N2OSaturation'ı ve app.py'nin
        ayrı transient uç noktası kullanıyordu); hibrit sayfası regülatörlü
        (sabit ṁ_ox) beslemeyi sessizce varsayıyordu. Oysa N₂O hibritlerin
        büyük bölümü regülatörsüz uçar: tank basıncı yanma boyunca düşer,
        ṁ_ox ve itki onunla düşer — hibritin en karakteristik davranışı.

        Blok, ÇÖZÜCÜNÜN GERÇEK değerlerinden kurulur (m_ox, ṁ_ox, Pc, At,
        grain geometrisi) ve TransientBallistics'in blowdown modunu kullanır:
        denge iki-faz N₂O tankı (Whitmore & Chandler, JPP 27(4) 2011) +
        tasarım noktasında kalibre edilmiş SPI enjektör orifisi + yarı-kararlı
        kamara kapanışı. Şekil verilmez, eğri uydurulmaz.

        Girdi eksik ya da model uygulanamazsa (N₂O dışı oksitleyici, tank
        sıcaklığı model bandı dışı, Pc ≥ tank basıncı, uq_mode) blok sayı
        İÇERMEZ: status NOT_MODELLED + gerekçe döner. Sahte eğri, eğrisizlikten
        kötüdür.
        """
        basis = (
            'equilibrium two-phase N2O tank blowdown '
            '(hrma/analysis/tank_blowdown.N2OTankBlowdown; Whitmore & '
            'Chandler, JPP 27(4) 2011) coupled by '
            'hrma/analysis/transient_ballistics.TransientBallistics: an SPI '
            'injector orifice (mdot = K*sqrt(2*rho_l*dP)) calibrated to '
            'deliver the solver design mdot_ox at the real initial tank '
            'pressure, and a quasi-steady chamber '
            'Pc = mdot_total*c*(O/F)/(Cd*At) with the port regressing per '
            'Marxman. All inputs (m_ox, mdot_ox, Pc, At, grain geometry) are '
            'the solver values of THIS run. Tank wall is adiabatic; throat '
            'erosion is off in this block. The headline design '
            'numbers (thrust, Isp, Pc) remain the design point (the t = 0 '
            'state of this curve) and are NOT re-rated by this block; the '
            'DELIVERED impulse, burn time, average Isp and consumed '
            'propellant of the motor are taken from it (delivered_source).')
        # V306/HİBRİT-ÇAPRAZ (kalem 1): blok artık TESLİM büyüklüklerinin
        # kaynağıdır; belirsizlik analizinin yürüyüşlü seviyesi
        # (track_performance) teslim impulsunu örneklediği için blok orada
        # da koşar — UQ nominali manşetle aynı sayıdır. Yürüyüşsüz UQ
        # örneği teslim büyüklüğü yayımlamaz (uq_adapters NR-5): yürüyüş
        # (``tb.solve()``) aşağıda atlanır. V306/UÇUŞ-KÜTLE (ana model iletisi
        # 9 Kas): tankın ATEŞLEME envanteri yine okunur — kütle bütçesi
        # donanımdır, analiz seviyesine bağlı değildir (yüklü ox = sıvı +
        # ullage buharı; ölçüldü: buhar 0,1346 kg yürüyüşsüz örnekte yoktu,
        # oxidizer_mass 3,7907 ⟷ nominal 3,9253 kg). Tank nesnesinin kurulması
        # ~0,13 ms; yürüyüş koşmaz.
        _yuruyussuz_uq = bool(self.uq_mode and not self.track_performance)
        if getattr(self, 'oxidizer_phase', None) == 'gas':
            # V306/HİBRİT-MODEL (M-HIBRIT-10): sıvı çekişli iki fazlı tank
            # modeli gaz beslemeye uygulanmaz.
            return {'status': 'NOT_MODELLED', 'basis': basis,
                    'reason': GAS_PHASE_FEED_NOT_MODELLED,
                    'reason_code': 'gas_phase_feed_not_modelled'}
        ox = (getattr(self, 'oxidizer_type', None) or '').lower()
        if ox != 'n2o':
            return {
                'status': 'NOT_MODELLED',
                'basis': basis,
                'reason': (
                    f'the self-pressurised blowdown model in '
                    f'hrma/analysis/tank_blowdown.py is N2O-specific '
                    f'(N2O saturation table / CoolProp N2O EOS); no tank '
                    f'model exists for oxidizer "{ox}". The design point '
                    f'assumes a regulated (constant mdot_ox) feed.'),
            }
        if self.tank_temperature is not None:
            t_tank = float(self.tank_temperature)
            t_tank_source = 'user input (tank_temperature)'
        else:
            t_tank = TANK_TEMPERATURE_DEFAULT_K
            t_tank_source = (
                f'default {TANK_TEMPERATURE_DEFAULT_K} K saturated-storage '
                f'assumption (same default the injector module uses)')
        try:
            # Ertelenmiş import: transient_ballistics kendisi bu modülü
            # import eder (motor tipine bakmadan); modül seviyesinde çapraz
            # import döngüsü kurmamak için _analyze_nozzle_material'daki
            # ThroatErosionModel deseniyle aynı yol izlenir.
            from hrma.analysis.hybrid_port_layout import transient_solver
            tb = transient_solver(
                self, feed_mode='blowdown',
                tank_temperature=t_tank,
                liquid_fill_fraction=TANK_FILL_FRACTION_DEFAULT,
                n_steps=TANK_BLOWDOWN_N_STEPS)
            # V306/HİBRİT-ÇAPRAZ: tankın BAŞLANGIÇ envanteri (sıvı + ullage
            # buharı) yürüyüşten ÖNCE okunur; yayımlanan seri son adımı bu
            # envanterle kapatır (``blowdown_published_series``).
            _tank_m0 = (float(tb.tank.liquid_mass) + float(tb.tank.vapor_mass)
                        if getattr(tb, 'tank', None) is not None else None)
            # V306/HİBRİT-KÜTLE (kalem 4): ateşleme anındaki envanterin iki
            # fazı ayrı okunur (kütle bütçesi: yüklenen ox = sıvı + buhar).
            _tank_m0_sivi = (float(tb.tank.liquid_mass)
                             if getattr(tb, 'tank', None) is not None
                             else None)
            _tank_m0_buhar = (float(tb.tank.vapor_mass)
                              if getattr(tb, 'tank', None) is not None
                              else None)
            # V307/ÇALKANTI-KARARLILIK: ateşleme anındaki tank sıcaklığı
            # (sıvı yoğunluğu serisinin t = 0 noktası).
            _tank_T0 = (float(tb.tank.T)
                        if getattr(tb, 'tank', None) is not None else None)
            if _yuruyussuz_uq:
                return {
                    'status': 'NOT_MODELLED',
                    'basis': basis,
                    'reason': ('skipped in uq_mode without the time march '
                               '(the delivered quantities are not sampled '
                               'at this analysis level); run the nominal '
                               'design for the blowdown curve. The tank '
                               'inventory at ignition is still read: the '
                               'loaded oxidizer is hardware, not a '
                               'delivered quantity.'),
                    'initial_temperature_K': t_tank,
                    'initial_temperature_source': t_tank_source,
                    'oxidizer_inventory': {
                        'tank_initial_kg': _tank_m0,
                        'tank_initial_liquid_kg': _tank_m0_sivi,
                        'tank_initial_vapour_kg': _tank_m0_buhar,
                        'basis': ('N2O the tank holds at ignition (liquid + '
                                  'ullage vapour) read from the tank model '
                                  'of this run before any time march; the '
                                  'march is skipped at this analysis '
                                  'level.'),
                    },
                }
            sol = tb.solve()
        except Exception as exc:
            # Tipik meşru sebepler: Pc >= Psat(T_tank) (blowdown beslemesi
            # fiziksel olarak imkânsız) ya da tank sıcaklığı 240-306 K model
            # bandı dışında. Hesap zinciri KIRILMAZ; blok gerekçeyle boş kalır.
            return {
                'status': 'NOT_MODELLED',
                'basis': basis,
                'reason': (f'the blowdown model could not run for this '
                           f'design: {exc}'),
                'initial_temperature_K': t_tank,
                'initial_temperature_source': t_tank_source,
            }
        n = len(sol['time'])
        if n == 0:
            return {
                'status': 'NOT_MODELLED',
                'basis': basis,
                'reason': (f'the blowdown solver stopped before the first '
                           f'step (end event: {sol["end_event"]}); no curve '
                           f'exists to publish.'),
                'end_event': sol['end_event'],
                'initial_temperature_K': t_tank,
                'initial_temperature_source': t_tank_source,
            }

        # V306/HİBRİT-ÇAPRAZ (UÇUŞ-2 DEVİR 1c): seri t = 0'daki ateşleme
        # durumundan başlar, her adım bir kez integre edilir (künye:
        # ``BLOWDOWN_PUBLICATION_BASIS``). Tankın son envanteri çözücünün
        # kendi nesnesinden (sıvı + buhar) okunur.
        _tank_m_son = (float(tb.tank.liquid_mass) + float(tb.tank.vapor_mass)
                       if getattr(tb, 'tank', None) is not None else None)
        _yayin = blowdown_published_series(sol, tb.dt, _tank_m0, _tank_m_son)
        # V307/ÇALKANTI-MOTOR: tankın SIVI kütlesi serisi (adım sınırları;
        # çalkantı bağlantısının m_t'si). Tankın KENDİ adım kaydından.
        _sivi_seri = tank_liquid_mass_series(
            getattr(getattr(tb, 'tank', None), '_history', None), tb.dt,
            _tank_m0_sivi, sol.get('end_event'), len(sol['time']),
            _yayin['time_s'][-1])
        # V307/ÇALKANTI-KARARLILIK: aynı sınırlarda sıvı yoğunluğu ρ_l(T)
        # (çalkantı bağlantısının doluluğu hacimden kursun diye).
        _sivi_yogunluk = (tank_liquid_density_series(
            getattr(getattr(tb, 'tank', None), '_history', None), _tank_T0,
            getattr(getattr(getattr(tb, 'tank', None), 'props', None),
                    'use_coolprop', True)) if _sivi_seri else None)
        _kaynak = _yayin['source_index']
        _m_yayin = len(_kaynak)
        # ~TANK_BLOWDOWN_MAX_POINTS noktaya seyreltme (port_history deseni):
        # yanıt boyutu sınırlanır, son nokta daima korunur. Bugünkü
        # sabitlerde (en çok 1,6·200 + 2 nokta) seyreltme devreye girmez;
        # girerse de integraller YAYIMLANAN seriden alınır (tek kaynak).
        stride = max(1, _m_yayin // TANK_BLOWDOWN_MAX_POINTS)
        _secilen = list(range(0, _m_yayin, stride))
        if _secilen[-1] != _m_yayin - 1:
            _secilen.append(_m_yayin - 1)
        idx = [_kaynak[i] for i in _secilen]
        _zaman_yayin = [float(_yayin['time_s'][i]) for i in _secilen]

        def _pick(arr, scale=1.0):
            return [float(arr[i]) * scale for i in idx]

        def _pick_etiket(arr):
            """Seyreltme, SAYISAL OLMAYAN seri için (ÖH D26 / OH-B4-04).

            Faz bir etikettir; ``float()`` süzgecinden geçirilemez. Aynı
            ``idx`` kullanılır ki zaman ekseniyle nokta nokta hizalı kalsın.
            """
            return [str(arr[i]) for i in idx] if arr else []

        # Tankın KENDİ zarf uyarıları (bant kenetlenmesi, ideal-gaz kuyruğu,
        # üçlü nokta tabanı) solve() uyarılarına dahil değildir — burada
        # birleştirilir ki zarf ihlali kullanıcıdan saklanmasın.
        blok_uyarilari = list(sol.get('warnings') or [])
        for tank_uyari in (getattr(tb.tank, 'warnings', None) or []):
            if tank_uyari not in blok_uyarilari:
                blok_uyarilari.append(tank_uyari)

        f0 = float(sol['thrust'][0])
        f_son = float(sol['thrust'][-1])

        # --- A9: bu bloğun KENDİ O/F kayması --------------------------------
        # Regüleli tasarım noktasında ṁ_ox sabittir ve O/F yalnız port
        # büyümesiyle kayar. Blowdown'da ṁ_ox da düşer, yani O/F'yi İKİ etki
        # birden sürükler. Bu blok zaten ṁ_ox(t) ve ṁ_yakıt(t) serilerini
        # çözüyordu ama yalnız ṁ_ox'u yayımlıyordu; O/F(t) dışarı hiç
        # çıkmıyordu. Değerler çözücünün KENDİ dizilerinden gelir — of_shift
        # bloğu bunları yeniden hesaplamaz, BURADAN okur (tek kaynak).
        of_dizi = np.asarray(sol['of_ratio'], dtype=float)
        mdot_f_dizi = np.asarray(sol['mdot_fuel'], dtype=float)
        mdot_ox_dizi = np.asarray(sol['mdot_ox'], dtype=float)
        of_tasarim = float(self.OF)
        of_min = float(np.min(of_dizi))
        of_max = float(np.max(of_dizi))
        of_sapma = max(abs(of_min / of_tasarim - 1.0),
                       abs(of_max / of_tasarim - 1.0)) if of_tasarim > 0 else None
        # Teslim edilen ortalama Isp: toplam impuls / (harcanan itici · g0)
        # — anlık Isp'nin zaman ortalaması DEĞİL. İmpuls ve harcanan kütle
        # AYNI yayımlanan seriden, AYNI kuralla (yamuk) alınır; uçuşun
        # ``normalize_thrust_curve`` integrali de bu seridir. Başka bir
        # yerden kütle ya da impuls getirilirse I = Isp·m·g0 özdeşliği ve
        # uçan ⟷ yayımlanan eşitliği bozulurdu.
        _t_yayin = np.asarray(_zaman_yayin, dtype=float)
        _f_yayin = _pick(sol['thrust'])
        _mox_yayin = np.asarray(_pick(sol['mdot_ox']), dtype=float)
        _mf_yayin = np.asarray(_pick(sol['mdot_fuel']), dtype=float)
        impuls_yayin = float(_trapezoid(_f_yayin, _t_yayin))
        m_ox_harcanan = float(_trapezoid(_mox_yayin, _t_yayin))
        m_f_harcanan = float(_trapezoid(_mf_yayin, _t_yayin))
        m_harcanan = float(_trapezoid(_mox_yayin + _mf_yayin, _t_yayin))
        isp_teslim = (impuls_yayin / (m_harcanan * self.g0)
                      if m_harcanan > 0 else None)
        # Kesilen kuyruk uyarısının yüzdesi aynı paydan (yayımlanan impuls):
        # çözücü metni kendi (t = Δt'den başlayan) integraline göre yazar;
        # alan ile metin tek sayı söylesin diye yalnız o parça yenilenir.
        _artik_i = sol['residual_impulse_at_cutoff_rate_Ns']
        _eski_oran = sol.get('residual_impulse_fraction_at_cutoff_rate')
        if (_artik_i is not None and _eski_oran is not None
                and impuls_yayin > 0):
            _eski = f"{float(_eski_oran) * 100:.1f} % of the impulse"
            _yeni = f"{float(_artik_i) / impuls_yayin * 100:.1f} % of the impulse"
            blok_uyarilari = [
                (u.replace(_eski, _yeni, 1)
                 if isinstance(u, str) and u.startswith('TRUNCATED TAIL-OFF')
                 else u) for u in blok_uyarilari]

        return {
            'status': 'modelled',
            'basis': basis,
            'feed_mode': 'blowdown',
            'tank_volume_m3': float(tb.tank.V),
            'tank_volume_basis': (
                'tank volume sized from the solver oxidizer mass: '
                'V = (m_ox / rho_l(T_tank)) / liquid fill fraction; m_ox and '
                'rho_l are solver/EOS values of this run, not assumptions'),
            'liquid_fill_fraction': TANK_FILL_FRACTION_DEFAULT,
            'liquid_fill_fraction_basis': (
                'declared default (ullage margin for liquid thermal '
                'expansion); the hybrid page has no tank fill input yet'),
            'initial_temperature_K': t_tank,
            'initial_temperature_source': t_tank_source,
            'initial_pressure_bar': float(sol['tank_pressure'][0]) / 1e5,
            'initial_pressure_basis': (
                'N2O saturation pressure at the initial tank temperature '
                '(CoolProp / embedded Span-Wagner saturation table)'),
            # Yayımlama kuralı: BLOWDOWN_PUBLICATION_BASIS (modül sonu);
            # ekran künyesi motor.thrust_curve.basis'tedir (EN/TR).
            'time_s': _zaman_yayin,
            'tank_pressure_bar': _pick(sol['tank_pressure'], 1e-5),
            'tank_temperature_K': _pick(sol['tank_temperature']),

            # --- ÖH D26 / OH-B4-04: FAZ KANALI ALAN OLARAK ----------------
            # ÖLÇÜLEN KUSUR (once.json/OH-B4-04): 36 anahtarlık bu blokta
            # 'phase'/'tail_off'/'vapor_transition' desenine uyan TEK alan
            # yoktu; tankın fazı (two_phase | vapor) yalnız geçiş anında
            # doğan bir uyarı METNİNE ("IDEAL-GAS TAIL-OFF") gömülüydü.
            # Programatik tüketici kuyruk fazının nerede başladığını
            # okuyamıyor, ekran da eğrinin hangi bölümünün ideal-gaz kuyruğu
            # olduğunu gösteremiyordu. Değerler ÇÖZÜCÜNÜN kendi adım
            # kaydından gelir; burada yeniden türetilmez (tek kaynak).
            'tank_phase': _pick_etiket(sol.get('tank_phase')),
            'tank_phase_final': sol.get('tank_phase_final'),
            # V306/HİBRİT-ÇAPRAZ: sıvının bittiği an yayımlanan serinin
            # bitişidir (son adım tank envanteriyle kapatıldı). Çözücünün
            # ham değeri kayıt etiketinden bir adım kayıktı (yanma sonundan
            # Δt sonra); yanma başka sebeple bittiyse alan None kalır.
            'vapor_onset_s': (_zaman_yayin[-1]
                              if sol.get('end_event') == 'oxidizer_depleted'
                              and sol.get('vapor_onset_s') is not None
                              else None),
            'tank_phase_basis': (
                'the phase of the N2O tank at each published sample, read '
                'from the same solver step that produced the pressure and '
                'temperature above ("two_phase" = saturated liquid + vapour, '
                '"vapor" = the liquid is gone). "tank_phase_final" is the '
                'tank state AFTER the last step: "vapor" means the burn '
                'ended because the liquid ran out, which is also why '
                'end_event reads "oxidizer_depleted". "vapor_onset_s" is the '
                'instant the liquid was exhausted; it is null when the run '
                'ended for another reason, and no substitute time is given for that '
                'case. Beyond the onset the ideal-gas tail-off warning '
                'applies and the curve is an order-of-magnitude estimate '
                'only — that limit is stated in "warnings", this field says '
                'WHERE it starts.'),

            # --- ÖH D27 / P13B4-04: MODEL ZARFI BAYRAĞI ALAN OLARAK -------
            # ÖLÇÜLEN KUSUR (``docs/scofield/raw/OH/D27/hibrit/a1/once.json``,
            # taban ``709a235e``): tankın adım durumu (``_pack_state``, 8
            # anahtar) ``vapor_model_valid`` üretiyor, bu blok 40 anahtar
            # yayımlıyordu ve bayrak İÇLERİNDE YOKTU. Çözücü dürüst bir zarf
            # bayrağı kuruyor, serileştirici onu düşürüyordu: programatik
            # tüketici yayımlanan P(t)/T(t) örneklerinin fiziksel çözüm mü
            # yoksa kenetlenmiş zarf kenarı mı olduğunu HİÇBİR alandan
            # okuyamıyordu (bilgi yalnız uyarı METNİNDEYDİ).
            #
            # İKİ AYRI ZARF ÖLÇÜLDÜ, İKİSİ DE DEĞER OLARAK YAYIMLANIR
            # (``once.json`` + ``zarf_taramasi``): ``vapor_model_valid`` bu
            # blokta YAPISAL OLARAK True'dur (yürüyüş sıvı bitince durur,
            # buhar adımı hiç integre edilmez) ve bu, gizlenmesi değil
            # SÖYLENMESİ gereken bir şeydir — künye bunu ADIYLA yazar; asıl
            # ateşlenebilen zarf, doygunluk bandı kenetlenmesidir
            # (8 bar / 245 K: 208 örneğin 70'i kenetli, ölçüldü).
            #
            # Değerler tankın KENDİ nesnesinden okunur — burada yeniden
            # türetilmez (tek kaynak; ``warnings`` birleşimiyle aynı nesne).
            'vapor_model_valid': bool(tb.tank.vapor_model_valid),
            'tank_saturation_band_clamped': bool(tb.tank.out_of_band),
            #
            # ÖH D27 fix-27a — KÜNYE METNİNDE TAAHHÜT DİLİ KULLANILMAZ.
            # Bu künyeyi ``d44f9548`` (ÖH D27 hibrit a1, defter P13B4-04)
            # getirdi ve ``vapor_model_valid`` bayrağını bir TAAHHÜT gibi
            # anlatan bir cümle taşıyordu. ``tools/iddia_lint.py``ın garanti
            # dili kuralı o satırı KAYITSIZ isabet saydı ve üç kapıyı birden
            # kırmızıya çevirdi. Satır kayıt defterine yazılarak
            # susturulabilirdi; YAZILMADI. Sebep: cümlenin söylediği şey bir
            # taahhüt değil, HANGİ KOD YOLUNUN koştuğunun beyanıdır —
            # yürüyüş sıvı bitince durur, bu yüzden buhar adımı hiç integre
            # edilmez. Kod yolu bir gün değişirse taahhüt dili metni yalan
            # kılardı, olgu dili kılmaz. Anlam korundu, yalnız kip değişti.
            'tank_model_envelope_basis': (
                'whether the tank states published above are physical '
                'solutions or clamped envelope edges. Two separate limits '
                'exist and this block reports both as VALUES, not only as '
                'warning text. (1) "vapor_model_valid" is false when the '
                'vapour tail-off ran below the N2O triple point (182.33 K / '
                '87.84 kPa, NIST WebBook), where the adiabatic ideal-gas '
                'expansion is no longer valid and pressure and temperature '
                'are clamped there. In THIS block the march stops the '
                'instant the liquid is exhausted (end_event '
                '"oxidizer_depleted"), so no vapour step is ever integrated '
                '("vapor_phase_integrated" is the measured statement of that, '
                'not an assumption) and the flag reads true for every curve '
                'this block publishes: it records which code path ran (no sample '
                'above is a triple-point-clamped value) rather than '
                'raising a live alarm. What the stop COSTS is published as numbers '
                'rather than left to the reader: "residual_oxidizer_kg" is '
                'the oxidiser still in the tank when the march stops, and '
                '"residual_impulse_at_cutoff_rate_Ns" values it at the '
                'oxidiser-specific impulse (F / mdot_ox) of the last '
                'integrated step, so the identity I = integral of '
                '(F/mdot_ox)*mdot_ox dt is applied with the cutoff rate '
                'frozen; tail-off dynamics are not modelled. '
                '"residual_impulse_fraction_at_cutoff_rate" is that number '
                'over the impulse reported above (measured in this '
                'repository: 0.53 kg and 14.1 % for a 1 kN / 20 bar / '
                '293.15 K design). The reason the tail-off is not integrated '
                'is itself a decidable question and is answered in '
                '"vapor_tail_off_leaves_model_envelope": the adiabatic '
                'vapour path depends only on the remaining mass ratio '
                'r = m/m0 (P/P0 = r^gamma, T/T0 = r^(gamma-1)), so the triple '
                'point is reached at a fixed r while the flow can only stop '
                'when the tank falls to ambient pressure at another fixed r. '
                'True means the tail-off would leave the validity envelope of '
                'the tank model before the flow could stop, i.e. integrating '
                'it would publish thrust from a model that is out of envelope '
                '(measured: true in six of six scenarios). '
                '(2) "tank_saturation_band_clamped" is the limit '
                'that CAN fire here: true means at least one published '
                'sample was clamped to the edge of the 240-306 K '
                'saturation-table band (CoolProp / embedded Span-Wagner '
                'data; N2O critical point 309.52 K, NIST WebBook) and its '
                'pressure and temperature are band-edge values rather than a '
                'physical solution. Measured in this repository: a 20 bar '
                'chamber on a 293.15 K tank clamps no sample, while an 8 bar '
                'chamber on a 245 K tank clamps 70 of its 208 published '
                'samples. The clamp also raises a text warning in '
                '"warnings"; this field is the programmatic gate for it.'),

            # --- ÖH D28 / OH-D27-09: KESİLEN PAYIN DEĞER KANALI -----------
            # ÖLÇÜLEN KUSUR (``docs/scofield/raw/OH/D28/hibrit/a1/once.json``,
            # taban ``7cd08bcc``): 43 anahtarlık bu blokta kesmenin BOYUNU
            # veren tek alan yoktu — altı senaryonun altısında da integre
            # edilen buhar adımı 0, ``vapor_model_valid`` altısında da True,
            # ve tankta kalan oksitleyici (nominal 0,529 kg = yayımlanan
            # impulsun %14,1'i) hiçbir kanaldan okunamıyordu. Kesme bir ürün
            # kararıdır (kuyruk modeli kendi zarfını terk ediyor), ama SESSİZ
            # olamaz. Değerler çözücünün KENDİ dönüşünden okunur — burada
            # yeniden türetilmez (tek kaynak).
            'vapor_phase_integrated': bool(sol['vapor_phase_integrated']),
            'residual_oxidizer_kg': sol['residual_oxidizer_kg'],
            'residual_impulse_at_cutoff_rate_Ns':
                sol['residual_impulse_at_cutoff_rate_Ns'],
            # Pay, çözücünün kesilen impulsu / BU blokta yayımlanan impuls
            # (tek sayı; uyarı metni de aynı paydan, aşağıda).
            'residual_impulse_fraction_at_cutoff_rate': (
                float(sol['residual_impulse_at_cutoff_rate_Ns'])
                / impuls_yayin
                if sol['residual_impulse_at_cutoff_rate_Ns'] is not None
                and impuls_yayin > 0 else None),
            'vapor_tail_off_leaves_model_envelope':
                sol['vapor_tail_off_leaves_model_envelope'],

            'mdot_ox_kg_s': _pick(sol['mdot_ox']),
            # V306/HİBRİT-ÇAPRAZ: port çapı aynı adımlardan (3B yanma
            # zaman çizgisi teslim eğrisiyle aynı anda biter).
            'port_diameter_m': _pick(sol['port_diameter']),
            **({} if self.port_grain is None else {'port_web_mm': {
                ad: _pick(w, 1e3) for ad, w in sol['port_web_m'].items()}}),
            'thrust_N': _pick(sol['thrust']),
            'chamber_pressure_bar': _pick(sol['chamber_pressure'], 1e-5),
            'thrust_initial_N': f0,
            'thrust_final_N': f_son,
            'thrust_decay_fraction': (1.0 - f_son / f0) if f0 > 0 else None,
            'burn_duration_s': _zaman_yayin[-1],
            'total_impulse_Ns': impuls_yayin,
            'end_event': sol['end_event'],
            'warnings': blok_uyarilari,

            # --- A9: O/F kayması (bu bloğun kendi çözümünden) --------------
            'mdot_fuel_kg_s': _pick(sol['mdot_fuel']),
            'of_ratio': _pick(sol['of_ratio']),
            'of_ratio_basis': (
                'O/F(t) = mdot_ox(t) / mdot_fuel(t) taken from THIS blowdown '
                'solution: the oxidiser flow follows the falling tank '
                'pressure and the fuel flow follows the regressing port, so '
                'both drivers of the shift are present. The design point '
                'assumes a regulated feed and therefore only sees the port '
                'driver.'),
            'of_ratio_design': of_tasarim,
            'of_ratio_initial': float(of_dizi[0]),
            'of_ratio_final': float(of_dizi[-1]),
            'of_ratio_min': of_min,
            'of_ratio_max': of_max,
            'of_shift_fraction': of_sapma,
            'propellant_consumed_kg': m_harcanan,
            'oxidizer_consumed_kg': m_ox_harcanan,
            'fuel_consumed_kg': m_f_harcanan,
            'isp_delivered_avg_s': isp_teslim,
            'isp_delivered_avg_basis': (
                'burn-averaged delivered specific impulse of THIS blowdown '
                'run: total impulse divided by the propellant actually '
                'consumed in the same solution (I = Isp * m * g0 holds '
                'exactly; not a time average of the instantaneous Isp). '
                'Impulse and consumed mass are the trapezoidal integrals of '
                'the published series above (time_basis). It is NOT the '
                'design-point Isp.'),
            # V306/HİBRİT-ÇAPRAZ: harcanan ⟷ tank envanteri mutabakatı.
            # Tank tarafı çözücünün KENDİ tank nesnesinden (başlangıç ve son
            # sıvı + buhar kütlesi); yayımlanan taraf serinin integrali.
            'oxidizer_inventory': {
                'tank_initial_kg': _tank_m0,
                'tank_initial_liquid_kg': _tank_m0_sivi,
                'tank_initial_vapour_kg': _tank_m0_buhar,
                'tank_final_kg': _tank_m_son,
                'tank_delivered_kg': _yayin['oxidizer_tank_delivered_kg'],
                'published_consumed_kg': m_ox_harcanan,
                'difference_kg': (
                    m_ox_harcanan - _yayin['oxidizer_tank_delivered_kg']
                    if _yayin['oxidizer_tank_delivered_kg'] is not None
                    else None),
                'last_step_fraction': _yayin['last_step_fraction'],
                # V307/ÇALKANTI-MOTOR: sıvı kütlesi serisi (yeni anahtarlar;
                # künyesi TANK_LIQUID_MASS_SERIES_BASIS).
                'liquid_mass_time_s': (_sivi_seri[0] if _sivi_seri
                                       else None),
                'liquid_mass_kg': (_sivi_seri[1] if _sivi_seri else None),
                'liquid_mass_basis': TANK_LIQUID_MASS_SERIES_BASIS,
                # V307/ÇALKANTI-KARARLILIK: aynı sınırlarda sıvı yoğunluğu.
                'liquid_density_kg_m3': _sivi_yogunluk,
                'liquid_density_basis': TANK_LIQUID_DENSITY_SERIES_BASIS,
                'basis': (
                    'tank_initial_kg is the N2O the tank holds at ignition '
                    '(liquid plus ullage vapour, solver tank object), '
                    'tank_final_kg what is left when the march stops; '
                    'published_consumed_kg is the integral of the published '
                    'oxidiser flow. When the liquid runs out inside the last '
                    'step that step is shortened to the delivered mass '
                    '(last_step_fraction); the remaining difference is the '
                    'trapezoidal representation of that shortened step, '
                    'bounded by dt/4 x |change of the oxidiser flow over the '
                    'last step|, and it vanishes with the step size. For '
                    'other end events the last step ran in full and any '
                    'difference is reported here as a number.'),
            },
        }

    def _of_shift_block(self, blowdown_block=None):
        """O/F'nin yanma boyunca kayması ve bunun performansa bedeli (A9).

        NEDEN VAR
        ---------
        Hibritte yakıt regresyon hızı r = a·G_ox^n olduğundan port çapı
        büyüdükçe G_ox düşer, yakıt debisi değişir ve O/F yanma boyunca KAYAR.
        Bu, hibridin en karakteristik davranışıdır — katı ve sıvı motorda
        karşılığı yoktur. Çözücü O/F(t), c*(t) ve Isp(t) serilerini zaten
        üretiyordu ama kullanıcıya yalnız dizi olarak veriyordu: "tasarım
        Isp'si" ile "yanma boyunca GERÇEKLEŞEN ortalama Isp" arasındaki farkı
        kimse hesaplamıyordu. Bu blok o farkı açıkça yayımlar.

        İKİ BESLEME DURUMU
        ------------------
        * ``regulated``: tasarım noktası çözümü — ṁ_ox SABİT, O/F'yi yalnız
          port büyümesi sürükler. Manşetteki sayılar (itki, Isp, Pc) bu
          durumun tasarım noktasıdır.
        * ``blowdown``: kendinden-basınçlı besleme — ṁ_ox da düşer, O/F'yi
          iki etki birden sürükler. Diziler ``tank_blowdown`` bloğundan
          OKUNUR, burada yeniden çözülmez (tek kaynak); blok modellenmemişse
          bu durum gerekçesiyle boş kalır ve sayı uydurulmaz.

        FARK NASIL ÖLÇÜLÜR
        ------------------
        Toplam impuls, zaman-adımlı çözümün KENDİ noktalarından trapez
        kuralıyla toplanır. v2.6.27'den ÖNCE seriler son adımın BAŞINDA
        bitiyordu (ölçüldü: itki serisi 19,9 s, port serisi 20,0 s) ve trapez
        gerçekten son dt'yi düşürüyordu; o eksiklik sol-Riemann toplamıyla
        telafi ediliyordu. Şimdi yanma sonu noktası da kaydedildiği için
        aralık [0, t_burn_effective] tam kapanıyor ve doğru integral trapez.
        Teslim edilen ortalama Isp aynı eğrinin harcadığı kütleden alınır ki
        I = Isp·m·g0 özdeşliği tutsun.
        """
        basis = (
            'the hybrid O/F shift: r = a*G_ox^n, so as the port grows G_ox '
            'falls, the fuel flow changes and O/F drifts through the burn. '
            'Every number here comes from the time-marching solution of THIS '
            'run (port regression, instantaneous fuel flow, equilibrium '
            'c*(O/F) table); nothing is shaped or assumed. Two limits are '
            'declared rather than hidden: (1) the thrust coefficient is held '
            'at its design value, so only the (much larger) c* sensitivity to '
            'O/F is captured, and (2) c* is read from an interpolated '
            'equilibrium grid whose measured error is published in the '
            '"interpolation" field. The headline design numbers are NOT '
            're-rated by this block.')

        zaman = list(getattr(self, '_time_history', []) or [])
        of_gecmis = list(getattr(self, '_of_history', []) or [])
        isp_gecmis = list(getattr(self, '_isp_history', []) or [])
        cstar_gecmis = list(getattr(self, '_cstar_history', []) or [])
        itki_gecmis = list(getattr(self, '_thrust_history', []) or [])
        mdot_gecmis = list(getattr(self, '_mdot_total_history', []) or [])
        mdot_f_gecmis = list(getattr(self, '_mdot_f_history', []) or [])

        tasarim = {
            'of_ratio': float(self.OF),
            'isp_s': float(getattr(self, 'Isp', float('nan'))),
            'c_star_m_s': float(getattr(self, 'C_star', float('nan'))),
            'burn_time_s': float(self.t_b),
            'total_impulse_Ns': float(self.F) * float(self.t_b),
            'basis': ('the design point: performance evaluated once at the '
                      'design O/F with a regulated (constant) oxidiser flow. '
                      'These are the numbers the headline panels show.'),
        }

        def _sapma_yuzde(gercek, referans):
            if gercek is None or referans in (None, 0) or not np.isfinite(referans):
                return None
            return float((gercek / referans - 1.0) * 100.0)

        if not (of_gecmis and isp_gecmis and itki_gecmis):
            # Regüleli seri yoksa blok TAMAMEN susmaz: blowdown durumu
            # bağımsız çözülmüştür ve ṁ_ox(t) oradan gelir. Susmak, var olan
            # bir hesabı kullanıcıdan saklamak olurdu.
            regulated = {
                'status': 'NOT_MODELLED',
                'reason': ('the instantaneous performance history is empty '
                           '(track_performance is off), so the regulated '
                           'O/F(t), Isp(t) and burn-averaged performance were '
                           'not computed; they are not estimated either. Run '
                           'with track_performance=True.'),
            }
            blowdown = self._of_shift_blowdown_case(
                blowdown_block, tasarim, _sapma_yuzde)
            var_mi = blowdown.get('status') != 'NOT_MODELLED'
            blok = {
                'status': 'modelled' if var_mi else 'NOT_MODELLED',
                'basis': basis,
                'design_point': tasarim,
                'regulated': regulated,
                'blowdown': blowdown,
                'interpolation': self._of_interpolation_diagnostics(),
            }
            if var_mi:
                self._emit_of_shift_warning(blok)
            return blok

        n_ornek = len(itki_gecmis)
        t_son = float(getattr(self, 't_burn_effective', self.t_b))
        # v2.6.27 B1 (kalem 4): seriler artık yanma sonu noktasını DA taşıyor
        # (t = 0, dt, ..., t_son). Eskiden son adım hiç kaydedilmiyordu ve
        # bu yüzden trapez kuralı gerçekten son dt'yi düşürüyordu; o eksikliği
        # kapatmak için sol-Riemann toplamı (Σ F_i·dt) kullanılıyordu. Aralık
        # artık tam kapandığı için doğru integral trapezdir ve iki seri (itki
        # ve port) aynı süre üzerinde tanımlıdır. Zaman dizisi ÖLÇÜLEN
        # noktalardan gelir; eşit aralık VARSAYILMAZ.
        if len(zaman) == n_ornek and n_ornek > 1:
            toplam_impuls = float(_trapezoid(itki_gecmis, zaman))
            harcanan_kutle = (float(_trapezoid(mdot_gecmis, zaman))
                              if len(mdot_gecmis) == n_ornek else 0.0)
        else:
            # Zaman dizisi eşleşmiyorsa (beklenmedik durum) tek tip adım
            # varsayımıyla sol-Riemann'a düşülür ve bu AÇIKÇA yazılır.
            dt = t_son / n_ornek if n_ornek else 0.0
            toplam_impuls = float(sum(itki_gecmis) * dt)
            harcanan_kutle = float(sum(mdot_gecmis) * dt) if mdot_gecmis else 0.0
        # V306/HİBRİT-ÇAPRAZ-2 ek tur (UÇUŞ-KÜTLE DEVİR 1): HARCANAN İTİCİ
        # TEK SAYI — ``_regule_harcanan_itici_kg`` künyesi. Eğrinin ∫ṁ dt'si
        # adıyla ayrı bir tanılama alanında kalır.
        egri_debi_integrali = harcanan_kutle
        harcanan_kutle = _regule_harcanan_itici_kg(self, t_son,
                                                   harcanan_kutle)
        isp_kutle_ort = (toplam_impuls / (harcanan_kutle * self.g0)
                         if harcanan_kutle > 0 else None)
        isp_zaman_ort = float(np.mean(isp_gecmis))
        cstar_zaman_ort = float(np.mean(cstar_gecmis)) if cstar_gecmis else None

        of_tasarim = float(self.OF)
        of_min = float(min(of_gecmis))
        of_max = float(max(of_gecmis))

        regulated = {
            'feed_basis': ('regulated feed: the oxidiser mass flow is held at '
                           'the design value, so the O/F drift comes purely '
                           'from the regressing port geometry.'),
            'of_ratio_design': of_tasarim,
            'of_ratio_initial': float(of_gecmis[0]),
            'of_ratio_final': float(of_gecmis[-1]),
            'of_ratio_min': of_min,
            'of_ratio_max': of_max,
            'of_shift_fraction': (
                max(abs(of_min / of_tasarim - 1.0),
                    abs(of_max / of_tasarim - 1.0))
                if of_tasarim > 0 else None),
            'of_shift_basis': (
                'O/F(t) = mdot_ox / mdot_fuel(t) with mdot_fuel(t) = rho_f * '
                'N_port * pi * D_port(t) * L_grain * r_dot(t) from the '
                'time-marching solution. Because mdot_fuel scales as '
                'D^(1-2n), the drift direction follows the regression '
                'exponent: O/F rises for n > 0.5, falls for n < 0.5 and is '
                'flat at n = 0.5.'),
            'regression_exponent_n': float(self.n),
            'burn_time_effective_s': t_son,
            'samples': n_ornek,

            'isp_time_avg_s': isp_zaman_ort,
            'isp_mass_avg_s': isp_kutle_ort,
            'isp_mass_avg_basis': (
                'delivered burn-averaged Isp: total impulse of the curve '
                'divided by the propellant the same curve consumes '
                '(I = Isp * m * g0 holds exactly). This is the number to '
                'compare against a static-fire result; isp_time_avg_s is the '
                'unweighted time average of the instantaneous curve.'),
            'c_star_time_avg_m_s': cstar_zaman_ort,
            'total_impulse_Ns': toplam_impuls,
            'total_impulse_basis': (
                'I = trapz(F(t), t) over the time-marching samples. The '
                'series now carry the end-of-burn sample as well, so the '
                'interval [0, t_burn_effective] is fully covered and the '
                'trapezoidal rule no longer drops the final step. (Before '
                'v2.6.27 the thrust series stopped one step short of the port '
                'series — measured 19.9 s against 20.0 s on the same run — '
                'and a left-Riemann sum was used to compensate.)'),
            'propellant_consumed_kg': harcanan_kutle,
            'propellant_consumed_basis': REGULATED_PROPELLANT_CONSUMED_BASIS,
            'mass_flow_curve_integral_kg': egri_debi_integrali,
            'mass_flow_curve_integral_basis': (
                MASS_FLOW_CURVE_INTEGRAL_BASIS),

            'isp_delta_vs_design_pct': _sapma_yuzde(isp_kutle_ort,
                                                    tasarim['isp_s']),
            'isp_time_avg_delta_vs_design_pct': _sapma_yuzde(
                isp_zaman_ort, tasarim['isp_s']),
            'c_star_delta_vs_design_pct': _sapma_yuzde(
                cstar_zaman_ort, tasarim['c_star_m_s']),
            'total_impulse_delta_vs_design_pct': _sapma_yuzde(
                toplam_impuls, tasarim['total_impulse_Ns']),
            'delta_basis': (
                'each delta is (realised - design) / design x 100 with the '
                'design values in the design_point field. A non-zero delta is '
                'the cost of the O/F shift, not an error: the design point is '
                'a single instant, the realised value is the whole burn.'),
        }

        blowdown = self._of_shift_blowdown_case(
            blowdown_block, tasarim, _sapma_yuzde)

        blok = {
            'status': 'modelled',
            'basis': basis,
            'design_point': tasarim,
            'regulated': regulated,
            'blowdown': blowdown,
            'interpolation': self._of_interpolation_diagnostics(),
            'series_location': (
                'the full regulated O/F(t), c*(t) and Isp(t) series are '
                'published under of_shift_performance; this block carries the '
                'summary, the blowdown case and the interpolation diagnosis '
                'so the series are not duplicated in the response.'),
        }
        self._emit_of_shift_warning(blok)
        return blok

    @staticmethod
    def _of_shift_blowdown_case(blowdown_block, design_point, delta_pct):
        """Blowdown besleme durumunun O/F özeti — ``tank_blowdown``dan OKUNUR.

        Diziler burada YENİDEN ÇÖZÜLMEZ: ṁ_ox(t), ṁ_yakıt(t) ve O/F(t) aynı
        koşunun blowdown çözümünden gelir. İki blokta iki farklı ṁ_ox dolaşması
        (aynı motor için iki gerçeklik) bu sürümde kapatılan hata sınıfının ta
        kendisidir. Blok modellenmemişse gerekçesi taşınır, eğri uydurulmaz.
        """
        if not (isinstance(blowdown_block, dict)
                and blowdown_block.get('status') == 'modelled'
                and blowdown_block.get('of_ratio')):
            gerekce = 'no blowdown solution exists for this design'
            if isinstance(blowdown_block, dict):
                gerekce = blowdown_block.get('reason') or gerekce
            return {
                'status': 'NOT_MODELLED',
                'reason': (
                    f'the blowdown O/F history is not available: {gerekce}. '
                    f'A blowdown curve is not estimated from the regulated '
                    f'one.'),
            }
        bd_isp = blowdown_block.get('isp_delivered_avg_s')
        return {
            'feed_basis': (
                'self-pressurised (blowdown) feed: mdot_ox(t) comes from the '
                'tank_blowdown block of THIS run — the same arrays, not a '
                'second solution — so the falling tank pressure and the '
                'regressing port drive the O/F together.'),
            'source_block': 'tank_blowdown',
            'time_s': list(blowdown_block.get('time_s') or []),
            'of_ratio': list(blowdown_block['of_ratio']),
            'mdot_ox_kg_s': list(blowdown_block.get('mdot_ox_kg_s') or []),
            'mdot_fuel_kg_s': list(blowdown_block.get('mdot_fuel_kg_s') or []),
            'of_ratio_design': blowdown_block.get('of_ratio_design'),
            'of_ratio_initial': blowdown_block.get('of_ratio_initial'),
            'of_ratio_final': blowdown_block.get('of_ratio_final'),
            'of_ratio_min': blowdown_block.get('of_ratio_min'),
            'of_ratio_max': blowdown_block.get('of_ratio_max'),
            'of_shift_fraction': blowdown_block.get('of_shift_fraction'),
            'isp_delivered_avg_s': bd_isp,
            'total_impulse_Ns': blowdown_block.get('total_impulse_Ns'),
            'burn_duration_s': blowdown_block.get('burn_duration_s'),
            'end_event': blowdown_block.get('end_event'),
            'isp_delta_vs_design_pct': delta_pct(bd_isp,
                                                 design_point['isp_s']),
            'total_impulse_delta_vs_design_pct': delta_pct(
                blowdown_block.get('total_impulse_Ns'),
                design_point['total_impulse_Ns']),
        }

    def _emit_of_shift_warning(self, of_shift_block):
        """O/F kayması eşiği aşılırsa kullanıcıya ULAŞAN uyarıyı üretir (A9-4).

        Eşik ``OF_SHIFT_WARN_FRACTION`` TEK yerde tanımlıdır ve uyarı
        parametresi olarak aynen yayımlanır (kopya eşik yasak). Uyarı motorun
        TESLİM eğrisini anlatır: tank kendi basıncıyla boşalıyorsa (bağlı
        çözüm varsa) boşalma, yoksa regüleli yürüyüş. İkisinin en kötüsü
        seçilince boşalan tanklı motorda uyarı "regulated" deyip O/F kayması
        ekranından, itki eğrisinden ve ortalama Isp'den başka sayı basıyordu.

        ``_compile_results`` birden çok kez çağrılabildiği için aynı uyarı
        iki kez eklenmez.

        Bir besleme durumu ancak Isp sapmasını da SAYIYLA verebiliyorsa aday
        olur: sözlük metni ``{isp_delta_pct}`` yer tutucusunu taşıdığından
        sayısız bir uyarı ekranda "%None" basardı. Hiçbir aday kalmazsa uyarı
        üretilmez ve nedeni bloğa yazılır — sessizce yutulmaz.
        """
        kod = 'warn.hybrid.of_shift_large'
        mevcut = getattr(self, 'design_warnings', None)
        if mevcut is None:
            return
        if any(k.get('code') == kod for k in mevcut):
            return

        en_kotu = None
        eksik_isp = []
        bosalma = of_shift_block.get('blowdown')
        teslim = ('blowdown' if isinstance(bosalma, dict)
                  and bosalma.get('of_shift_fraction') is not None
                  else 'regulated')
        for ad in (teslim,):
            durum = of_shift_block.get(ad)
            if not isinstance(durum, dict):
                continue
            oran = durum.get('of_shift_fraction')
            if oran is None or not np.isfinite(oran):
                continue
            if oran <= OF_SHIFT_WARN_FRACTION:
                continue
            isp_sapma = durum.get('isp_delta_vs_design_pct')
            if isp_sapma is None:
                isp_sapma = durum.get('isp_time_avg_delta_vs_design_pct')
            if isp_sapma is None or not np.isfinite(isp_sapma):
                eksik_isp.append(ad)
                continue
            if en_kotu is None or oran > en_kotu[1]:
                en_kotu = (ad, float(oran), durum, float(isp_sapma))

        if en_kotu is None:
            if eksik_isp:
                of_shift_block['warning_suppressed_reason'] = (
                    'the O/F excursion exceeds the threshold in '
                    f'{", ".join(eksik_isp)}, but the burn-averaged Isp of '
                    'that case could not be computed, so the warning would '
                    'have carried an empty performance figure. The excursion '
                    'itself is reported in this block.')
            return

        ad, oran, durum, isp_sapma = en_kotu
        # Kod BURADA sabit yazılır (yukarıdaki `kod` değişkeni yalnız
        # yinelenme denetimi içindir): yayın kapısı ham metin uyarı avında
        # `_w`nin ilk argümanını STATİK olarak okur ve yerel değişkeni
        # izleyemez, izlemesi de istenmez — değişken üzerinden geçmek
        # denetimi kör eder (test_v262_release_gate.TestWarningContract).
        mevcut.append(_w(
            'warn.hybrid.of_shift_large', 'warning',
            feed_mode=ad,
            of_design=round(float(self.OF), 2),
            of_min=round(float(durum.get('of_ratio_min', self.OF)), 2),
            of_max=round(float(durum.get('of_ratio_max', self.OF)), 2),
            shift_pct=round(oran * 100.0, 1),
            threshold_pct=round(OF_SHIFT_WARN_FRACTION * 100.0, 1),
            isp_delta_pct=round(isp_sapma, 2)))

    def _thermal_protection_block(self, heat_transfer_results,
                                  yalniz_kamara_astari=False):
        """Kamara yalıtım astarı + çıplak cidar ısı-yutucu geçmişi (A5).

        ``yalniz_kamara_astari=True`` (v3.0.1 V301/H-termal): yalnız kamara
        astarı istasyonu boyutlandırılır ve blok orada döner — yapısal
        zincirin bölge kararı (``_chamber_wall_zones_block``) cidar
        boyutlandırma döngüsünün İÇİNDE bunu okur. Aynı ``_liner`` çağrısıdır
        (ikinci bir boyutlandırma yolu yok); uq_mode'da da koşar, çünkü
        yapısal kasa sıcaklığı ona bağlıdır ve UQ örnekleri nominal koşuyla
        aynı kuralı izlemelidir.

        FİZİK KÜNYESİ
        -------------
        * Astar boyutlandırma: Seviye-1 Q* (ablasyon ısısı) modeli,
          ṡ = q_net/(ρ·Q*), gereken kalınlık = toplam çekilme × tasarım payı
          (NASA SP-8093 sınıfı; Sutton & Biblarz 9. baskı Böl. 8.5) —
          hrma.analysis.thermal_protection.ThermalProtectionAnalyzer.
          ablative_thickness. Katı motorun kapak yalıtımı bağlanma deseniyle
          AYNI şema (alan adları solid _ablative_liner_sizing ile birebir).
        * Cidar sıcaklık geçmişi: 1B explicit FD ısı-yutucu çözümü
          (Incropera & DeWitt 6. baskı §5.10; Sutton & Biblarz Böl. 8.4) —
          aynı modülün heat_sink_transient'i, store_history=True.

        GİRDİLER MOTORUN KENDİ ZİNCİRİNDEN GELİR: kamara/boğaz ısı akıları,
        kurtarma sıcaklığı ve referans cidar sıcaklığı analyze_heat_transfer
        sonucundan (Bartz + Leckner), yanma süresi zaman-adımlı çözücünün
        etkin süresi, cidar kalınlığı/malzemesi kullanıcının termal modele
        giden değerleridir. Girdi eksikse blok SAYI İÇERMEZ: status
        NOT_MODELLED + gerekçe döner (sahte kalınlık, kalınlıksızlıktan
        kötüdür).
        """
        basis = (
            'chamber insulation liner sized with the Level-1 Q* ablation '
            'model (hrma/analysis/thermal_protection.py, NASA SP-8093-class '
            'band; Sutton & Biblarz 9th ed. Ch. 8.5) and a bare-wall 1-D '
            'explicit-FD heat-sink temperature history (same module, '
            'Incropera & DeWitt 6th ed. Sec. 5.10). All driving inputs are '
            'THIS run\'s solver values: Bartz+Leckner chamber/throat design '
            'fluxes, the recovery temperature and the reference wall '
            'temperature from the heat transfer analysis, the effective '
            'time-marching burn time, and the user wall thickness/material. '
            'The liner sizing and the wall history are NOT coupled: the '
            'history is the UNPROTECTED wall (no liner credit) and shows '
            'why the liner is needed.')
        if self.uq_mode and not yalniz_kamara_astari:
            return {
                'status': 'NOT_MODELLED',
                '_basis': basis,
                'reason': ('skipped in uq_mode (advisory block, same policy '
                           'as the blowdown and altitude tables); run the '
                           'nominal design for the thermal protection '
                           'sizing.'),
            }
        gs = (heat_transfer_results or {}).get('gas_side_analysis') or {}
        q_chamber = gs.get('chamber_heat_flux')      # W/m²
        q_throat = gs.get('throat_heat_flux')        # W/m²
        taw = gs.get('adiabatic_wall_temperature')   # K
        tw_ref = gs.get('reference_wall_temperature')  # K
        t_burn = float(_isil_maruziyet_suresi_s(
            self, getattr(self, 't_burn_effective', 0.0)
            or getattr(self, 't_b', 0.0) or 0.0))
        eksik = [ad for ad, deger in (
            ('chamber_heat_flux', q_chamber), ('throat_heat_flux', q_throat),
            ('adiabatic_wall_temperature', taw),
            ('reference_wall_temperature', tw_ref)) if not (
                deger is not None and np.isfinite(float(deger))
                and float(deger) > 0)]
        if eksik or t_burn <= 0:
            return {
                'status': 'NOT_MODELLED',
                '_basis': basis,
                'reason': (
                    'the thermal protection sizing needs the heat transfer '
                    'analysis (Bartz fluxes / recovery temperature) and a '
                    'positive burn time; missing or non-physical in this '
                    'run: ' + ', '.join(eksik + (
                        ['burn_time'] if t_burn <= 0 else []))),
            }
        q_chamber = float(q_chamber)
        q_throat = float(q_throat)
        taw = float(taw)
        tw_ref = float(tw_ref)
        try:
            from hrma.analysis.thermal_protection import (
                ThermalProtectionAnalyzer)
            analyzer = ThermalProtectionAnalyzer()
        except Exception as exc:                       # pragma: no cover
            return {
                'status': 'NOT_MODELLED',
                '_basis': basis,
                'reason': f'thermal protection module unavailable: {exc}',
            }

        # --- İSTASYON GİRDİLERİ: gaz tarafı katsayısı + yarıçap ------------
        # (v2.6.27 ablasyon teşhisi — sıvı motorla AYNI şema.) Astar artık
        # çağıranın soğuk-cidar akısıyla değil YÜZEY ENERJİ DENGESİYLE
        # boyutlandırılır. Katsayılar bu koşunun kendi akılarından CEBİRSEL
        # geri çözümdür (ikinci bir Bartz hesabı yapılmaz; ısı-yutucu geçmişi
        # de aynı kamara katsayısını kullanır — tek istasyon, tek h_g):
        #   h_kamara = q_kamara/(T_aw − T_cidar_ref)
        #   h_boğaz  = q_boğaz /(T_aw − T_cidar_ref)
        # Sürücü sıcaklık: T_aw (ısı analizinin kendi kurtarma sıcaklığı).
        # Yarıçaplar geometrik kapı içindir: kamara için hazne iç yarıçapı,
        # lüle girişi için boğaz yarıçapı — giriş kesiti boğazdan geniştir,
        # yani kapı MUHAFAZAKÂR alt sınırla denetler (akı beyanıyla tutarlı:
        # o da boğaz akısıyla ÜST sınırdan boyutlar). Sürücü fark pozitif
        # değilse parametreler HİÇ geçilmez (çekirdek yarım çifti kabul
        # etmez) ve eski yol beyanlı biçimde korunur.
        def _pozitif(deger, olcek=1.0):
            try:
                v = float(deger)
            except (TypeError, ValueError):
                return None
            return v * olcek if np.isfinite(v) and v > 0 else None

        _fark = taw - tw_ref
        h_kamara = _pozitif(q_chamber / _fark) if _fark > 0 else None
        h_bogaz = _pozitif(q_throat / _fark) if _fark > 0 else None
        r_kamara = _pozitif(getattr(self, 'D_ch', None), 0.5)
        r_bogaz = _pozitif(getattr(self, 'd_t', None), 0.5)
        # v2.6.27 blokaj denetimi: kenar gazı c_p'si, akıları üreten AYNI
        # ısı transferi analizinin kendi gaz özelliklerinden gelir (B'yi
        # bölen c_p ile h_g'yi üreten c_p aynı olmak zorunda — parametre
        # tutarlılığı). Yoksa çekirdek psi = 1 (blokajsız, konservatif)
        # kullanır ve blockage_basis'te beyan eder.
        cp_gaz = _pozitif(((heat_transfer_results or {})
                           .get('heat_transfer_coefficients') or {})
                          .get('gas_cp'))
        # V306/HİBRİT-MODEL (M-HIBRIT-11): iletim payının arka yüz artış
        # sınırı, ısı analizinin KULLANDIĞI başlangıç (ortam) sıcaklığına
        # göre yayımlanır (bölge kararının T0'ı ile aynı alan).
        T_baslangic = _pozitif(((heat_transfer_results or {})
                                .get('design_parameters') or {})
                               .get('ambient_temperature'))

        def _liner(station, function, q_W_m2, station_note,
                   h_gas, h_gas_source, radius_m, radius_source):
            """Tek istasyon astar boyutu — sıvı/katı ile AYNI alan adları.

            ``h_gas`` verilirse çekirdek yüzey enerji dengesini çözer ve
            geçerlilik kapısı bağlayıcıdır (NOT_MODELLED hükmü AYNEN taşınır,
            sayı uydurulmaz); verilmezse eski yol birebir korunur.
            """
            ek = {}
            if h_gas is not None:
                # Çift HALİNDE geçilir: yarım geçiş çekirdekte ValueError.
                ek['h_gas_W_m2K'] = h_gas
                ek['T_recovery_K'] = taw
                if cp_gaz is not None:
                    ek['gas_cp_J_kgK'] = cp_gaz
            if radius_m is not None:
                ek['station_radius_m'] = radius_m
            try:
                # V306/HİBRİT-MODEL (M-HIBRIT-11): TEK astar kuralı —
                # gerileme × pay (Q*) + iletim payı (``hybrid_liner_sizing``).
                sizing = hybrid_liner_sizing(
                    analyzer,
                    q_net_W_m2=q_W_m2,
                    burn_time_s=t_burn,
                    material=LINER_MATERIAL_DEFAULT,
                    T_initial_K=T_baslangic,
                    **ek)
            except Exception as exc:
                return {
                    'material': LINER_MATERIAL_DEFAULT,
                    'thickness': None,
                    'thickness_status': 'NOT_MODELLED',
                    'function': function,
                    'basis': f'Ablative sizing failed at the {station}: {exc}',
                }
            enerji_dengesi = (
                sizing['flux_basis'] == 'surface_energy_balance')
            kalinlik_mm = sizing['required_thickness_mm']
            if kalinlik_mm is None:
                # Çekirdeğin kapısı kalınlığı kesti: hüküm 'sized'a
                # çevrilmez, gerekçe kullanıcıya aynen taşınır.
                yaricap_ifadesi = (
                    'no station radius was available, so only the recession '
                    'rate ceiling was checked' if radius_m is None else
                    f'station radius {radius_m * 1e3:.1f} mm '
                    f'({radius_source})')
                liner_basis = (
                    f'Level-1 Q* ablation sizing was RUN at the {station} '
                    f'but published NO thickness. '
                    f"{sizing['validity_note']} "
                    f'Inputs are this run\'s solver values: gas-side '
                    f'coefficient {h_gas:.0f} W/m2K ({h_gas_source}), '
                    f'recovery temperature {taw:.0f} K (the heat transfer '
                    f'analysis of this run), burn time {t_burn:.2f} s, '
                    f'{yaricap_ifadesi}. ' + station_note)
            else:
                _iletim = sizing.get('conduction_allowance_mm')
                _gerileme = sizing.get('recession_allowance_mm')
                liner_basis = (
                    f"Liner sizing at the {station}: required thickness = "
                    f"recession allowance {_gerileme:.2f} mm (Level-1 Q* "
                    f"ablation: total recession x design margin "
                    f"{sizing['design_margin']:g}) + conduction allowance "
                    f"{_iletim:.2f} mm (insulated back face rises by at most "
                    f"{100 * LINER_BACK_FACE_RISE_FRACTION:g} % of the "
                    f"surface-to-initial temperature difference over "
                    f"{t_burn:.2f} s; exact slab solution, Carslaw & Jaeger "
                    f"Sec. 3.3). "
                    + (sizing.get('no_net_heating_note', '') + ' '
                       if sizing.get('no_net_heating_note') else '')
                    + ((
                        f'The net surface flux is SOLVED here from an energy '
                        f'balance at the {sizing["T_surface_K"]:.0f} K steady '
                        f'ablation temperature (blowing blockage '
                        f'{sizing["blowing_blockage"]:g} x convection minus '
                        f're-radiation at emissivity '
                        f'{sizing["emissivity"]:g}), driven by this run\'s '
                        f'gas-side coefficient {h_gas:.0f} W/m2K '
                        f'({h_gas_source}) and recovery temperature '
                        f'{taw:.0f} K. The cold-wall design flux '
                        f'({q_W_m2 / 1e3:.0f} kW/m2) is reported for '
                        f'COMPARISON only, it is not what sized this liner. ')
                       if enerji_dengesi else (
                        f'Heat flux ({q_W_m2 / 1e3:.0f} kW/m2) is this run\'s '
                        f'solver value and is used AS GIVEN: no surface '
                        f'energy balance was solved for this station. '))
                    + (f'Burn time ({t_burn:.2f} s) is the delivered burn of '
                       f'this run (self-pressurised N2O tank blowdown '
                       f'solution: the duration of thrust_curve and of the '
                       f'flight). ' if _isil_maruziyet_bosalmadan_mi(self)
                       else f'Burn time ({t_burn:.2f} s) is this run\'s '
                       f'effective time-marching value. ')
                    + f"Liner material "
                    f"'{LINER_MATERIAL_DEFAULT}' is a declared design "
                    f'choice, not a solved selection. ' + station_note)
            return {
                'material': sizing['material_name'],
                'thickness': (None if kalinlik_mm is None
                              else float(kalinlik_mm)),           # mm
                'thickness_status': sizing['thickness_status'],
                'function': function,
                'total_recession_mm': float(sizing['total_recession_mm']),
                'recession_rate_mm_s': float(sizing['recession_rate_mm_s']),
                'design_margin': float(sizing['design_margin']),
                'q_star_mj_kg': float(sizing['q_star_MJ_kg']),
                # Çağıranın (soğuk cidar) akısı — yeni yolda karşılaştırma
                # değeridir, boyutlandıran değer değildir.
                'heat_flux_kw_m2': q_W_m2 / 1e3,
                'burn_time_s': t_burn,
                'flux_basis': sizing['flux_basis'],
                'recession_regime': sizing['recession_regime'],
                'q_net_kw_m2': float(sizing['q_mean_W_m2']) / 1e3,
                'q_conv_blocked_kw_m2': (
                    None if sizing['q_conv_blocked_W_m2'] is None
                    else float(sizing['q_conv_blocked_W_m2']) / 1e3),
                'q_reradiated_kw_m2': (
                    None if sizing['q_reradiated_W_m2'] is None
                    else float(sizing['q_reradiated_W_m2']) / 1e3),
                'h_gas_W_m2K': sizing['h_gas_W_m2K'],
                'h_gas_source': h_gas_source if h_gas is not None else None,
                'T_recovery_K': sizing['T_recovery_K'],
                'T_surface_K': sizing['T_surface_K'],
                'emissivity': sizing['emissivity'],
                'emissivity_source': sizing['emissivity_source'],
                # v2.6.27 blokaj denetimi: psi artık sabit değil, B'den
                # çözülür; c_p bu bağlamada henüz geçilmediği için çekirdek
                # psi = 1 (blokajsız, konservatif) kullanır ve bunu
                # blockage_basis'te beyan eder.
                'blowing_blockage': sizing['blowing_blockage'],
                'b_prime': sizing['b_prime'],
                'blowing_lambda': sizing['blowing_lambda'],
                'blowing_gas_fraction': sizing['blowing_gas_fraction'],
                'blockage_basis': sizing['blockage_basis'],
                'station_radius_m': sizing['station_radius_m'],
                'station_radius_source': (None if radius_m is None
                                          else radius_source),
                'model_valid': bool(sizing['model_valid']),
                'validity_note': sizing['validity_note'],
                # V306/HİBRİT-MODEL (M-HIBRIT-11): kalınlığın iki payı ve
                # iletim payının dayanağı (``hybrid_liner_sizing``).
                'thickness_rule': sizing.get('thickness_rule'),
                'recession_allowance_mm': sizing.get(
                    'recession_allowance_mm'),
                'conduction_allowance_mm': sizing.get(
                    'conduction_allowance_mm'),
                # Girdiye tepki vermeyen sabitler (kesir, malzemenin ısıl
                # yayınımı) /calculate yanıtında yaprak olarak YAYIMLANMAZ
                # (tests/test_field_wiring_layer_b.py sabit çıktı bekçisi);
                # dayanakları conduction_basis metninde, sayıları tek tanım
                # yerinde (LINER_BACK_FACE_RISE_FRACTION, materials_db).
                'back_face_rise_bound_K': sizing.get('back_face_rise_bound_K'),
                'conduction_basis': sizing.get('conduction_basis'),
                'q_star_validity_note': sizing.get('q_star_validity_note'),
                'basis': liner_basis,
                'model_note': sizing['model_note'],
                'source': sizing['source'],
                'surface_source': sizing['surface_source'],
            }

        chamber_liner = _liner(
            'pre/post-combustion chamber wall',
            'Protect the chamber sections whose wall sees combustion gas '
            'directly (pre- and post-combustion chambers)',
            q_chamber,
            'Over the grain itself the FUEL is the ablator; this liner '
            'covers the chamber sections not shielded by fuel. Flux is the '
            'Bartz CHAMBER-station design flux of this run.',
            h_kamara,
            'chamber coefficient of this run, recovered from the chamber '
            'design flux: h_g = q_chamber/(T_aw - T_wall_ref)',
            r_kamara,
            'chamber inner radius of this run')
        if yalniz_kamara_astari:
            return {'status': 'modelled', '_basis': basis,
                    'burn_time_s': t_burn, 'chamber_liner': chamber_liner}
        nozzle_entry_liner = _liner(
            'aft mixing chamber / nozzle entry',
            'Protect the convergent entry region ahead of the throat',
            q_throat,
            'Flux is the Bartz THROAT design flux: the nozzle-entry flux is '
            'below the throat value, so this thickness is a conservative '
            'UPPER bound, not a station-resolved value (same declaration '
            'the solid engine makes for its closures). The geometric gate '
            'uses the THROAT radius, a conservative lower bound of the '
            'entry passage.',
            h_bogaz,
            'throat coefficient of this run, recovered from the throat '
            'design flux: h_g = q_throat/(T_aw - T_wall_ref)',
            r_bogaz,
            'throat radius solved by this run')

        # --- Çıplak cidar ısı-yutucu sıcaklık geçmişi ----------------------
        # Sürücü katsayı, ısı modülünün KENDİ kamara tasarım akısından geri
        # çözülür: h_eff = q_kamara/(Taw − Tw_ref). Bu, Leckner gaz
        # radyasyonunu da taşınım katsayısına KATLANMIŞ hâlde taşır ve öyle
        # beyan edilir (ikinci bir Bartz hesabı YAPILMAZ — tek kaynak).
        wall_history = None
        if taw - tw_ref <= 0:
            wall_history = {
                'status': 'NOT_MODELLED',
                'reason': ('recovery temperature does not exceed the '
                           'reference wall temperature; no positive driving '
                           'potential exists to reconstruct h_eff from.'),
            }
        else:
            h_eff = q_chamber / (taw - tw_ref)
            # Ortam/başlangıç sıcaklığı ısı modülünün FİİLEN kullandığı
            # değerden okunur (tek kaynak; iki modül iki farklı ortam
            # varsayamaz). Yoksa parametre hiç GEÇİLMEZ ve modülün kendi
            # varsayılanı geçerli olur — buradan ikinci sayı uydurulmaz.
            hs_kwargs = {}
            t_initial_source = ('thermal_protection module default '
                                '(no ambient value was available from the '
                                'heat transfer analysis)')
            try:
                t0 = float(heat_transfer_results['design_parameters']
                           ['ambient_temperature'])
                if np.isfinite(t0) and t0 > 0:
                    hs_kwargs['T_initial_K'] = t0
                    t_initial_source = (
                        'the ambient temperature the heat transfer analysis '
                        'actually used (single source)')
            except (KeyError, TypeError, ValueError):
                pass
            try:
                hs = analyzer.heat_sink_transient(
                    h_gas_W_m2K=h_eff,
                    T_recovery_K=taw,
                    burn_time_s=t_burn,
                    wall_thickness_m=float(self.wall_thickness),
                    wall_material=self.chamber_material,
                    store_history=True,
                    **hs_kwargs)
            except Exception as exc:
                wall_history = {
                    'status': 'NOT_MODELLED',
                    'reason': f'heat-sink transient could not run: {exc}',
                }
            else:
                # ~WALL_HISTORY_MAX_POINTS noktaya seyreltme (port_history
                # deseni): son nokta daima korunur.
                hist = hs.get('history') or {}
                t_list = list(hist.get('t_s') or [])
                tw_list = list(hist.get('T_inner_K') or [])
                idx = []
                if t_list:
                    stride = max(1, len(t_list) // WALL_HISTORY_MAX_POINTS)
                    idx = list(range(0, len(t_list), stride))
                    if idx[-1] != len(t_list) - 1:
                        idx.append(len(t_list) - 1)
                wall_history = {
                    'status': 'modelled',
                    'wall_material': hs['wall_material'],
                    'material_name': hs['material_name'],
                    'wall_thickness_m': hs['wall_thickness_m'],
                    'h_eff_W_m2K': float(h_eff),
                    'h_eff_basis': (
                        'effective gas-side coefficient reconstructed from '
                        'the heat transfer analysis of this run: h_eff = '
                        'chamber design flux / (T_recovery - T_wall_ref). '
                        'It therefore LUMPS the Leckner gas-radiation share '
                        'into a convection coefficient; no second Bartz '
                        'evaluation is made (single source).'),
                    'T_recovery_K': hs['T_recovery_K'],
                    'T_initial_K': hs['T_initial_K'],
                    'T_initial_source': t_initial_source,
                    'time_s': [float(t_list[i]) for i in idx],
                    'wall_inner_temperature_K': [float(tw_list[i])
                                                 for i in idx],
                    'T_inner_final_K': hs['T_inner_K'],
                    'T_outer_final_K': hs['T_outer_K'],
                    'max_service_temp_K': hs['max_service_temp_K'],
                    'exceeds_limit': hs['exceeds_limit'],
                    'time_to_limit_s': hs['time_to_limit_s'],
                    'melting_point_K': hs['melting_point_K'],
                    'exceeds_melting': hs['exceeds_melting'],
                    'time_to_melting_s': hs['time_to_melting_s'],
                    'model_valid': hs['model_valid'],
                    'validity_note': hs['validity_note'],
                    'model_note': hs['model_note'],
                    'basis': (
                        'UNPROTECTED (bare) structural wall heat-sink '
                        'history — no liner credit, gas side directly on '
                        'the wall. It bounds the no-liner case and shows '
                        'why the liner sized above is needed; liner '
                        'ablation and wall conduction are NOT coupled.'),
                }

        return {
            'status': 'modelled',
            '_basis': basis,
            'burn_time_s': t_burn,
            'burn_time_source': (
                THERMAL_EXPOSURE_BLOWDOWN_SOURCE
                if _isil_maruziyet_bosalmadan_mi(self)
                else 'effective time-marching burn time (web/oxidizer limited)'
                if getattr(self, '_web_exhausted', False)
                else 'design burn time (time-marching completed the full '
                     'requested burn)'),
            'chamber_liner': chamber_liner,
            'nozzle_entry_liner': nozzle_entry_liner,
            'wall_temperature_history': wall_history,
        }

    def _chamber_wall_zones_block(self, heat_transfer_results, chamber_liner):
        """Kamara cidarının üç bölgesi ve bölge hükümleri (v3.0.1 H-termal).

        Bölgeler: yakıt bloğu altı (``L_grain``), ön yanma odası
        (``L_pre_chamber``), son yanma odası (``L_post_chamber``).

        * Yakıt bloğu altı: yanma boyunca kalan et > 0 olduğundan (zarf
          kapısı yanmayı ete gelmeden durdurur) kasa gaza açık değildir;
          kasa sıcaklığı başlangıç/ortam sıcaklığıdır — BEYANLI model
          (``GRAIN_PROTECTION_DECLARATION``, kaynak
          ``GRAIN_PROTECTION_SOURCE``). Koşul okunamazsa koruma VERİLMEZ.
        * Açık bölgeler: ısı modülünün çıplak cidar kararlı kontrolü SAYI
          olarak kalır; tasarım hükmü ``_thermal_protection_block``un
          boyutlandırdığı kamara astarıyla verilir (``LINER_REQUIRED``,
          önem ``warning``). Astar boyutlandırması koşmadıysa kritik hüküm
          AYNEN kalır (``BARE_WALL_CRITICAL``, fail-closed).
        * Yapısal zincirin kasa sıcaklığı ancak BÜTÜN bölgeler korunuyorsa
          beyanlı sıcaklıktır (``all_zones_protected``); aksi hâlde çıplak
          cidar sıcaklıkları eskisi gibi kullanılır.

        Sayı üretmez: ortam sıcaklığı ısı modülünün fiilen kullandığı
        değerdir (tek kaynak), astar kalınlığı ``chamber_liner``dan,
        çıplak cidar sıcaklığı ``wall_analysis.max_temperature``dan okunur.
        """
        ht = (heat_transfer_results
              if isinstance(heat_transfer_results, dict) else {})
        if not ht:
            return {
                'status': 'NOT_MODELLED',
                'reason': ('no heat transfer analysis in this run; the zone '
                           'verdicts need its bare-wall check and ambient '
                           'temperature'),
                'all_zones_protected': False,
            }

        def _sonlu(deger):
            try:
                v = float(deger)
            except (TypeError, ValueError):
                return None
            return v if np.isfinite(v) else None

        T0 = _sonlu((ht.get('design_parameters') or {})
                    .get('ambient_temperature'))
        if T0 is not None and T0 <= 0:
            T0 = None
        T_bare = _sonlu((ht.get('wall_analysis') or {}).get('max_temperature'))
        T_aw = _sonlu((ht.get('gas_side_analysis') or {})
                      .get('adiabatic_wall_temperature'))
        bare_kodlar = sorted({
            w.get('code') for w in _critical_thermal_verdicts(ht)
            if isinstance(w, dict)
            and w.get('code') in BARE_WALL_CRITICAL_CODES})

        L_grain = _sonlu(getattr(self, 'L_grain', None))
        L_pre = _sonlu(getattr(self, 'L_pre_chamber', None))
        L_post = _sonlu(getattr(self, 'L_post_chamber', None))
        t_b = _sonlu(_isil_maruziyet_suresi_s(
            self, getattr(self, 't_burn_effective', None)
            or getattr(self, 't_b', None)))
        # Yanma sonunda kasaya kalan et: D_ch = k(N)·D_son + 2·t zarfının
        # tersi (aynı ``grain_port_layout_factor``; yeni geometri yok).
        try:
            web_m = _sonlu(self._wall_to_case_final_m())
        except (AttributeError, TypeError, ValueError):
            web_m = None

        eksik = [ad for ad, deger in (
            ('L_grain', L_grain), ('final_web_to_case', web_m),
            ('ambient_temperature', T0), ('burn_time', t_b))
            if deger is None]
        if L_grain is not None and L_grain <= 0:
            eksik.append('L_grain>0')
        if web_m is not None and web_m < 0:
            eksik.append('final_web_to_case>=0')
        if t_b is not None and t_b <= 0:
            eksik.append('burn_time>0')
        blok_korur = not eksik

        if blok_korur:
            web_mm = web_m * 1e3
            not_kaydi = (
                {'code': 'warn.hybrid.zone_residual_web_zero',
                 'severity': 'info', 'params': {}}
                if web_m <= 0 else
                {'code': 'warn.hybrid.zone_residual_web', 'severity': 'info',
                 'params': {'web_mm': round(web_mm, 2)}})
            grain = {
                'zone': CHAMBER_ZONE_GRAIN,
                'length_m': L_grain,
                'length_mm': L_grain * 1e3,
                'verdict': ZONE_VERDICT_PROTECTED,
                'severity': 'info',
                'casing_temperature_K': T0,
                'casing_temperature_source': (
                    'the initial (ambient) temperature the heat transfer '
                    'analysis actually used (design_parameters.'
                    'ambient_temperature) - DECLARED by the grain '
                    'protection model, not computed'),
                'final_web_mm': web_mm,
                'final_web_basis': (
                    'web left between the end-of-burn port(s) and the case: '
                    '(D_ch - k(N)*D_port_final)/2 with the grain layout '
                    'factor k(N) of the envelope rule; the grain envelope '
                    'gate rejects any design in which it would fall below '
                    'residual_web_thickness' if self.port_grain is None else
                    'thinnest fuel left between the final ports of the '
                    'selected layout and the case'),
                'notes': [not_kaydi],
                'declaration': GRAIN_PROTECTION_DECLARATION,
                'source': GRAIN_PROTECTION_SOURCE,
            }
        else:
            grain = {
                'zone': CHAMBER_ZONE_GRAIN,
                'length_m': L_grain,
                'length_mm': (None if L_grain is None else L_grain * 1e3),
                'verdict': ZONE_VERDICT_NOT_PROTECTED,
                'severity': 'critical' if bare_kodlar else 'info',
                'casing_temperature_K': T_bare,
                'casing_temperature_source': (
                    'bare-wall equilibrium of the heat transfer analysis '
                    '(grain protection NOT granted, fail-closed)'),
                'not_protected_reason': (
                    'grain protection needs a positive grain length, a '
                    'non-negative end-of-burn web, the ambient temperature '
                    'of the heat analysis and a positive burn time; missing '
                    'or not satisfied: ' + ', '.join(eksik)),
                'notes': [],
                'declaration': GRAIN_PROTECTION_DECLARATION,
                'source': GRAIN_PROTECTION_SOURCE,
            }

        astar = chamber_liner if isinstance(chamber_liner, dict) else {}
        astar_mm = _sonlu(astar.get('thickness'))
        astar_hazir = bool(
            astar.get('thickness_status') == 'sized'
            and astar.get('model_valid') is True
            and astar_mm is not None and astar_mm > 0
            and T0 is not None)

        def _acik_bolge(ad, L):
            kayit = {'zone': ad, 'length_m': L,
                     'length_mm': None if L is None else L * 1e3,
                     'bare_wall_temperature_K': T_bare,
                     'bare_wall_codes': list(bare_kodlar)}
            if L is None or L <= 0:
                kayit.update(verdict=ZONE_VERDICT_ABSENT, severity='info',
                             casing_temperature_K=None)
            elif not bare_kodlar:
                kayit.update(
                    verdict=ZONE_VERDICT_BARE_WALL_OK, severity='info',
                    casing_temperature_K=T_bare,
                    casing_temperature_source=(
                        'bare-wall equilibrium of the heat transfer analysis '
                        '(no critical bare-wall record in this run)'))
            elif astar_hazir:
                kayit.update(
                    verdict=ZONE_VERDICT_LINER_REQUIRED, severity='warning',
                    liner_thickness_mm=astar_mm,
                    liner_material=astar.get('material'),
                    liner_source=('thermal_protection.chamber_liner - sized '
                                  'by HRMA (Level-1 Q* recession allowance '
                                  '+ conduction allowance)'),
                    # V306/HİBRİT-MODEL (M-HIBRIT-11): kasa sıcaklığı
                    # varsayımının SINIRI adıyla (K).
                    liner_back_face_rise_bound_K=astar.get(
                        'back_face_rise_bound_K'),
                    casing_temperature_K=T0,
                    casing_temperature_source=OPEN_ZONE_LINER_ASSUMPTION)
            else:
                kayit.update(
                    verdict=ZONE_VERDICT_BARE_WALL_CRITICAL,
                    severity='critical',
                    casing_temperature_K=T_bare,
                    casing_temperature_source=(
                        'bare-wall equilibrium of the heat transfer analysis '
                        '(no liner credit: the liner sizing did not run, '
                        'fail-closed)'),
                    liner_not_sized_reason=(
                        astar.get('validity_note') or astar.get('basis')
                        or ('no chamber liner sizing in this run'
                            if not astar else
                            'chamber liner thickness not published')))
            return kayit

        pre = _acik_bolge(CHAMBER_ZONE_PRE, L_pre)
        post = _acik_bolge(CHAMBER_ZONE_POST, L_post)
        korunan = (ZONE_VERDICT_PROTECTED, ZONE_VERDICT_LINER_REQUIRED,
                   ZONE_VERDICT_ABSENT)
        hepsi_korunur = bool(
            bare_kodlar and blok_korur
            and all(z['verdict'] in korunan for z in (grain, pre, post)))
        return {
            'status': 'modelled',
            'zones': [grain, pre, post],
            'all_zones_protected': hepsi_korunur,
            'structural_casing_temperature_K': T0 if hepsi_korunur else T_bare,
            'structural_casing_temperature_source': (
                CASING_TEMPERATURE_SOURCE_ZONES if hepsi_korunur
                else 'heat_transfer_module'),
            'structural_casing_temperature_basis': (
                ('the hoop stress, fatigue, safety and structural design '
                 'basis use the DECLARED case temperature of the zones: the '
                 'grain protection model under the grain and, in the open '
                 'zones, the liner assumption (' + OPEN_ZONE_LINER_ASSUMPTION
                 + '). The steady bare-wall temperature is NOT used to '
                 'derate strength or fatigue.')
                if hepsi_korunur else
                ('not every zone is protected (or the bare wall has no '
                 'critical record), so the structural chain keeps the '
                 'bare-wall equilibrium temperatures of the heat transfer '
                 'analysis, as before (fail-closed).')),
            'bare_wall_check': {
                'temperature_K': T_bare,
                'recovery_temperature_K': T_aw,
                'codes': list(bare_kodlar),
                'superseded_by_zone_verdicts': hepsi_korunur,
                'basis': (
                    'steady bare-wall equilibrium of the heat transfer '
                    'analysis: no grain, no liner, the specified cooling '
                    'class, evaluated at the module design station (throat '
                    'conditions, M = 1). Kept as a NUMBER; when every zone '
                    'is protected its critical records are published with '
                    'severity info and superseded_by = chamber_wall_zones.'),
            },
            'liner_assumption': OPEN_ZONE_LINER_ASSUMPTION,
            'declaration': GRAIN_PROTECTION_DECLARATION,
            'source': GRAIN_PROTECTION_SOURCE,
        }

    def _apply_chamber_zone_verdicts(self, zones, heat_transfer_results):
        """Bölge hükmünü yanıta işler (v3.0.1 H-termal).

        Bütün bölgeler korunuyorsa ısı modülünün ÇIPLAK CİDAR kritik
        kayıtları silinmez: ``severity: info`` ile, ``superseded_by`` ve
        ``bare_wall_severity`` künyeleriyle yayımlanır (sayı kalır, hüküm
        bölgelere geçer). Koruma yoksa hiçbir kayıt değişmez (fail-closed).
        Bölge kayıtları ``design_warnings``e eklenir.
        """
        if not isinstance(zones, dict) or zones.get('status') != 'modelled':
            return
        if zones.get('all_zones_protected') and isinstance(
                heat_transfer_results, dict):
            def _cevir(node, depth=0):
                if depth > 3 or not isinstance(node, dict):
                    return
                liste = node.get('warnings')
                if isinstance(liste, list):
                    node['warnings'] = [
                        dict(w, severity='info',
                             superseded_by='chamber_wall_zones',
                             bare_wall_severity='critical')
                        if (isinstance(w, dict)
                            and w.get('code') in BARE_WALL_CRITICAL_CODES
                            and str(w.get('severity', '')).lower()
                            == 'critical')
                        else w for w in liste]
                for deger in node.values():
                    if isinstance(deger, dict):
                        _cevir(deger, depth + 1)
            _cevir(heat_transfer_results)

        bolge = {z['zone']: z for z in zones.get('zones') or []}
        grain = bolge.get(CHAMBER_ZONE_GRAIN) or {}
        if grain.get('verdict') == ZONE_VERDICT_PROTECTED:
            self.design_warnings.append(_w(
                'warn.hybrid.chamber_grain_protected', 'info',
                grain_mm=round(float(grain['length_mm']), 1),
                T_case_K=round(float(grain['casing_temperature_K']), 2)))
            self.design_warnings.extend(dict(n) for n in grain['notes'])
        astarli = [bolge[ad] for ad in (CHAMBER_ZONE_PRE, CHAMBER_ZONE_POST)
                   if (bolge.get(ad) or {}).get('verdict')
                   == ZONE_VERDICT_LINER_REQUIRED]
        if astarli:
            uzun = {z['zone']: z['length_mm'] for z in astarli}
            self.design_warnings.append(_w(
                'warn.hybrid.chamber_liner_required', 'warning',
                liner_mm=round(float(astarli[0]['liner_thickness_mm']), 2),
                pre_mm=round(float(uzun.get(CHAMBER_ZONE_PRE) or 0.0), 1),
                post_mm=round(float(uzun.get(CHAMBER_ZONE_POST) or 0.0), 1),
                bare_K=round(float(astarli[0]['bare_wall_temperature_K']))))
        if zones.get('all_zones_protected'):
            self.design_warnings.append(_w(
                'warn.hybrid.structural_casing_temperature_declared', 'info',
                T_case_K=round(float(
                    zones['structural_casing_temperature_K']), 2)))

    def _launch_site_block(self):
        """Fırlatma sahası rakım/ortam düzeltmesi (yol haritası A8).

        FİZİK KÜNYESİ
        -------------
        * Saha atmosferi: USSA 1976 (hrma.constants ISA yardımcıları,
          hrma.analysis.launch_site.atmosphere_at üzerinden — sıvı/katı
          irtifa tablolarının kullandığı AYNI tek kaynak).
        * Yerel yerçekimi: WGS84 Somigliana + serbest-hava açılımı
          (NIMA TR8350.2 Denk. 4-1/4-3, launch_site.local_gravity).
        * İtki düzeltmesi: F = ṁ·v_e + (P_e − P_a)·A_e (Sutton & Biblarz
          9. baskı Denk. 2-14). Ortam basıncı yalnız basınç-itki terimine
          girer; ṁ, Pc, c* kamara büyüklükleridir ve değişmez. Dolayısıyla
          F_saha − F_tasarım = (P_a,tasarım − P_a,saha)·A_e — genişleme
          oranı kullanıcı vermiş olsun olmasın geçerli bir özdeşliktir.

        KRİTİK AYRIM (launch_site modülünün sözleşmesi): Isp ZİNCİRİ
        STANDART g0 = 9.80665 İLE KALIR. Yerel g yalnız ağırlık/T-W
        büyüklüklerine girer; burada hiçbir Isp yerel g ile bölünmez.

        Saha girdisi yoksa blok sayı içermez (status NOT_MODELLED).
        """
        basis = (
            'site ambient correction of the delivered design point using '
            'hrma/analysis/launch_site.py (USSA 1976 atmosphere via the '
            'same central ISA helpers the liquid/solid altitude tables '
            'use; WGS84 normal gravity, NIMA TR8350.2). Thrust correction '
            'is the pressure-thrust identity F_site = F_design + '
            '(P_a_design - P_a_site) * A_e (Sutton & Biblarz 9th ed. '
            'Eq. 2-14): ambient pressure enters ONLY the pressure-thrust '
            'term; mdot, Pc and c* are chamber quantities and unchanged. '
            'Isp is reported with STANDARD g0 = 9.80665 m/s2 regardless '
            'of the site (Isp is an engine property, not a site property); '
            'local gravity is published separately for weight/T-W use.')
        if self.uq_mode:
            return {
                'status': 'NOT_MODELLED',
                '_basis': basis,
                'reason': ('skipped in uq_mode (advisory block, same policy '
                           'as the blowdown and altitude tables).'),
            }
        site = self.launch_site_input
        if not site:
            gecersiz = getattr(self, '_launch_site_raw_invalid', None)
            if gecersiz is not None:
                sebep = (
                    f'the launch_site input was not a usable dict '
                    f'(got {gecersiz!r}); expected a resolve_launch_site() '
                    f'result or at least elevation_m or latitude_deg + '
                    f'longitude_deg. The design point keeps the constructor '
                    f'ambient pressure P_a as-is.')
            else:
                sebep = ('no launch site was supplied (launch_site input '
                         'absent); the design point keeps the constructor '
                         'ambient pressure P_a as-is.')
            return {
                'status': 'NOT_MODELLED',
                '_basis': basis,
                'reason': sebep,
            }
        ae = getattr(self, 'Ae', None)
        mdot = getattr(self, 'mdot_total', None)
        if not (ae and np.isfinite(float(ae)) and float(ae) > 0
                and mdot and np.isfinite(float(mdot)) and float(mdot) > 0):
            return {
                'status': 'NOT_MODELLED',
                '_basis': basis,
                'reason': ('the nozzle exit area / mass flow are not solved '
                           'yet; run calculate() before the site '
                           'correction.'),
            }
        try:
            from hrma.analysis.launch_site import (
                atmosphere_at, local_gravity, resolve_launch_site)
        except Exception as exc:                       # pragma: no cover
            return {
                'status': 'NOT_MODELLED',
                '_basis': basis,
                'reason': f'launch_site module unavailable: {exc}',
            }

        def _num(anahtar):
            deger = site.get(anahtar)
            try:
                deger = float(deger)
            except (TypeError, ValueError):
                return None
            return deger if np.isfinite(deger) else None

        lat = _num('latitude_deg')
        lon = _num('longitude_deg')
        elev = _num('elevation_m')
        p_site_pa = _num('pressure_pa')
        t_site_k = _num('temperature_k')
        g_local = _num('gravity_local_m_s2')

        # --- D15/P1B2-06 · SAHA GİRDİSİ KAPISI ---------------------------
        # ÖLÇÜLDÜ (a3/once.json, B2_06): bu blokta HİÇBİR girdi kapısı
        # yoktu; kurucu yalnız "boş olmayan sözlük mü" diye bakıyordu.
        # Sonuç, hepsi status='modelled' ve tek uyarısız:
        #   elevation_m = -100000 -> ambient 50 137 275,8 Pa,
        #                            thrust_site_N = -175 193,63 N,
        #                            isp_site_s   = -14 171,99 s
        #   pressure_pa = 1e9     -> thrust_site_N = -3 557 861,59 N,
        #                            isp_site_s   = -287 807,14 s
        #   pressure_pa = -50000  -> ambient_pressure_pa = -50 000,0 ile
        #                            F_site = 3534,18 N (tasarımdan yüksek)
        #   temperature_k = -300  -> aynen yayımlanıyor
        #   latitude_deg = 400    -> sessizce kutba kelepçelenip
        #                            g_local = 9,832185 üretiliyor
        # NEGATİF İTKİ ve NEGATİF ÖZGÜL İMPULS fiziksel olarak yoktur.
        # Kardeş kanallar (closure_bolt_count, feed_line_length_m) bandı
        # aşan girdiyi zaten reddedip ``_defaults_used``'a
        # ``alan(out_of_range:değer)`` iziyle yazıyor; desen depoda VAR,
        # bu kanala uygulanmamıştı.
        #
        # Bantların TEK KAYNAĞI: yeni sayı UYDURULMAZ.
        #   * rakım      -> LAUNCH_SITE_ELEVATION_RANGE_M (aşağıda, kaynaklı)
        #   * basınç     -> AYNI atmosfer modelinin o rakım bandındaki
        #                   kendi değerleri (atmosphere_at ile türetilir)
        #   * sıcaklık   -> LAUNCH_SITE_TEMPERATURE_RANGE_K (WMO uçları)
        #   * enlem/boylam -> geometrik tanım ([-90,90] / [-180,180])
        #   * yerel g    -> WGS84 normal yerçekiminin kendi uçları
        #                   (normal_gravity(0) .. normal_gravity(90))
        _el_lo, _el_hi = LAUNCH_SITE_ELEVATION_RANGE_M
        _t_lo, _t_hi = LAUNCH_SITE_TEMPERATURE_RANGE_K
        try:
            _p_hi = float(atmosphere_at(_el_lo)['pressure_pa'])
            _p_lo = float(atmosphere_at(_el_hi)['pressure_pa'])
            _g_lo = float(local_gravity(0.0, _el_hi))
            _g_hi = float(local_gravity(90.0, _el_lo))
        except Exception as exc:                       # pragma: no cover
            return {
                'status': 'NOT_MODELLED',
                '_basis': basis,
                'reason': ('the launch-site input bands could not be '
                           f'derived from the atmosphere model: {exc}'),
            }
        _kapilar = (
            ('elevation_m', elev, _el_lo, _el_hi, 'm',
             'a launch site stands on the solid surface of the Earth; the '
             'band spans the lowest dry land (Dead Sea shore) to above the '
             'highest summit'),
            ('pressure_pa', p_site_pa, _p_lo, _p_hi, 'Pa',
             'the band is the SAME USSA 1976 atmosphere used by this block, '
             'evaluated at the two ends of the elevation band - no separate '
             'pressure limit is assumed'),
            ('temperature_k', t_site_k, _t_lo, _t_hi, 'K',
             'WMO-recognised extremes of surface air temperature on Earth '
             '(Vostok 184.0 K, Furnace Creek 329.9 K), widened to whole '
             'degrees'),
            ('latitude_deg', lat, -90.0, 90.0, 'deg',
             'geometric definition of geodetic latitude'),
            ('longitude_deg', lon, -180.0, 180.0, 'deg',
             'geometric definition of longitude'),
            ('gravity_local_m_s2', g_local, _g_lo, _g_hi, 'm/s2',
             'WGS84 normal gravity spans equator to pole; nothing on Earth '
             'lies outside it'),
        )
        for _ad, _deger, _lo, _hi, _birim, _dayanak in _kapilar:
            if _deger is None:
                continue
            if not (_lo <= _deger <= _hi):
                self._defaults_used.append(
                    f'launch_site.{_ad}(out_of_range:{_deger:g})')
                return {
                    'status': 'NOT_MODELLED',
                    '_basis': basis,
                    'reason': (
                        f"launch_site.{_ad} = {_deger:g} {_birim} is outside "
                        f"the physically possible band [{_lo:g}, {_hi:g}] "
                        f"{_birim}, so no site correction is published for "
                        f"this run ({_dayanak}). Correct the field or omit "
                        f"it; the site thrust and specific impulse are NOT "
                        f"extrapolated outside the band."),
                    'rejected_field': f'launch_site.{_ad}',
                    'rejected_value': float(_deger),
                    'accepted_band': [float(_lo), float(_hi)],
                    'accepted_band_unit': _birim,
                }
        # Ham sözlükte sayıya çevrilemeyen anahtar varsa sessizce
        # yutulmaz: alan adıyla bildirilir (0 veya '' bir SAYI DEĞİLDİR
        # ama None ile aynı anlama da gelmez).
        for _ad in ('elevation_m', 'pressure_pa', 'temperature_k',
                    'latitude_deg', 'longitude_deg', 'gravity_local_m_s2'):
            if _ad in site and site.get(_ad) is not None \
                    and _num(_ad) is None:
                self._defaults_used.append(
                    f'launch_site.{_ad}(invalid:{site.get(_ad)!r})')
                return {
                    'status': 'NOT_MODELLED',
                    '_basis': basis,
                    'reason': (
                        f"launch_site.{_ad} = {site.get(_ad)!r} is not a "
                        f"finite number, so no site correction is published "
                        f"for this run. Correct the field or omit it."),
                    'rejected_field': f'launch_site.{_ad}',
                }
        try:
            if p_site_pa is not None and t_site_k is not None:
                site_source = ('caller-resolved site dict '
                               '(resolve_launch_site schema: pressure and '
                               'temperature taken as given)')
                if elev is None:
                    elev = 0.0
                    site_source += ('; elevation_m was not supplied and is '
                                    'reported as 0')
            elif elev is not None:
                atm = atmosphere_at(elev)
                p_site_pa = atm['pressure_pa']
                t_site_k = atm['temperature_k']
                site_source = ('ISA (USSA 1976) standard-day atmosphere at '
                               'the supplied site elevation')
            elif lat is not None and lon is not None:
                cozum = resolve_launch_site(lat, lon, use_online=False)
                elev = float(cozum['elevation_m'])
                p_site_pa = float(cozum['pressure_pa'])
                t_site_k = float(cozum['temperature_k'])
                if g_local is None:
                    g_local = float(cozum['gravity_local_m_s2'])
                site_source = (
                    'resolve_launch_site(lat, lon) offline: '
                    f"elevation source '{cozum['elevation_source']}', "
                    f"atmosphere source '{cozum['atmosphere_source']}'")
            else:
                return {
                    'status': 'NOT_MODELLED',
                    '_basis': basis,
                    'reason': (
                        'the launch_site dict carries none of the usable '
                        'key sets: {pressure_pa, temperature_k}, '
                        '{elevation_m} or {latitude_deg, longitude_deg}.'),
                }
            if g_local is None and lat is not None:
                g_local = float(local_gravity(lat, elev or 0.0))
        except Exception as exc:
            return {
                'status': 'NOT_MODELLED',
                '_basis': basis,
                'reason': f'the site could not be resolved: {exc}',
            }

        p_design_pa = float(self.P_a) * 1e5
        ae = float(ae)
        mdot = float(mdot)
        thrust_delta = (p_design_pa - float(p_site_pa)) * ae
        f_site = float(self.F) + thrust_delta
        isp_site = f_site / (mdot * self.g0)
        return {
            'status': 'modelled',
            '_basis': basis,
            'site_source': site_source,
            'elevation_m': float(elev) if elev is not None else None,
            'latitude_deg': lat,
            'longitude_deg': lon,
            'ambient_pressure_pa': float(p_site_pa),
            'ambient_pressure_bar': float(p_site_pa) / 1e5,
            'ambient_temperature_k': float(t_site_k),
            'design_ambient_pressure_bar': float(self.P_a),
            'design_ambient_pressure_basis': (
                'the constructor atmospheric_pressure input the nozzle was '
                'expanded against; the delta below is measured from it'),
            'thrust_design_N': float(self.F),
            'thrust_site_N': float(f_site),
            'thrust_delta_N': float(thrust_delta),
            'thrust_change_percent': (100.0 * thrust_delta / float(self.F)
                                      if self.F else None),
            'isp_design_s': float(self.Isp),
            'isp_site_s': float(isp_site),
            'gravity_standard_m_s2': float(self.g0),
            'gravity_local_m_s2': (float(g_local) if g_local is not None
                                   else None),
            'gravity_basis': (
                'Isp and the ideal delta-v chain use STANDARD g0 = 9.80665 '
                'm/s2 at every site (BIPM definition; the launch_site '
                'module contract). gravity_local_m_s2 is the WGS84 '
                'Somigliana + free-air value for weight and thrust-to-'
                'weight use only'
                + ('' if g_local is not None else
                   '; it is None because no latitude was supplied and '
                   'local gravity is latitude-dependent — it is not '
                   'assumed')),
            'not_modelled': [
                'nozzle flow separation is not re-assessed at the site '
                'ambient pressure; the nozzle design block carries its own '
                'separation check at the design ambient',
                'range safety / trajectory coupling of the site is the '
                'launch-site page, not this block',
            ],
        }

    def _oxidizer_tank_slosh_block(self, blowdown_block=None):
        """Oksitleyici tankı çalkantı (slosh) analizi (yol haritası A2).

        FİZİK KÜNYESİ
        -------------
        Dik dairesel silindirik tankta doğrusal serbest yüzey çalkantısı:
        ω₁² = (λ₁·g/R)·tanh(λ₁·h/R), kütle oranı SP-106 eşdeğer mekanik
        modeli, Miles (1958) halka bafl sönümleme kestirimi — NASA SP-106
        (Abramson 1966) / Dodge 2000 / NASA SP-8009;
        hrma.analysis.slosh_analysis.analyze_slosh (app.py'nin
        /api/slosh-analysis ucuyla AYNI çözücü ve şema).

        GİRDİLER: tank hacmi ve doluluk oranı blowdown bloğundan (aynı
        tank için iki farklı hacim OLAMAZ; blowdown koşamadıysa aynı
        boyutlandırma formülü beyanla uygulanır), sıvı kütlesi çözücünün
        m_ox'u, tank çapı beyanlı L/D tasarım oranından. g_eff SABİT 1 g'dir
        ve öyle beyan edilir — uçuş ivmesiyle (g_eff(t)) bağlaşım
        6-DOF panelinin çalkantı alt bölümündedir (g_eff_basis notu).
        """
        basis = (
            'linear free-surface slosh of the oxidizer liquid in an upright '
            'rigid circular-cylindrical tank '
            '(hrma/analysis/slosh_analysis.py: NASA SP-106 / Dodge 2000 '
            'modal relations, Miles 1958 ring-baffle damping estimate; the '
            'same solver and schema as the /api/slosh-analysis endpoint). '
            'Tank volume and fill fraction come from the tank_blowdown '
            'block of THIS run (one tank, one volume); the tank diameter '
            'follows from the declared L/D design ratio; the liquid mass '
            'is the solver m_ox. g_eff is the constant standard 1-g value '
            '(see g_eff_basis).')
        if self.uq_mode:
            return {
                'status': 'NOT_MODELLED',
                '_basis': basis,
                'reason': ('skipped in uq_mode (advisory block, same policy '
                           'as the blowdown and altitude tables).'),
            }
        if getattr(self, 'oxidizer_phase', None) == 'gas':
            # V306/HİBRİT-MODEL (M-HIBRIT-10): gaz beslemede serbest sıvı
            # yüzeyi ve tank hacmi bu modelle tanımlı değil.
            return {'status': 'NOT_MODELLED', '_basis': basis,
                    'reason': GAS_PHASE_FEED_NOT_MODELLED,
                    'reason_code': 'gas_phase_feed_not_modelled'}
        m_ox = getattr(self, 'm_ox', None)
        if not (m_ox and np.isfinite(float(m_ox)) and float(m_ox) > 0):
            return {
                'status': 'NOT_MODELLED',
                '_basis': basis,
                'reason': ('the oxidizer mass is not solved yet; run '
                           'calculate() before the slosh block.'),
            }
        m_ox = float(m_ox)

        # --- Tank hacmi: blowdown bloğu tek doğruluk kaynağı ---------------
        blowdown = blowdown_block or {}
        v_tank = None
        fill = None
        rho_kunyesi = None
        if blowdown.get('status') == 'modelled':
            try:
                v_tank = float(blowdown['tank_volume_m3'])
                fill = float(blowdown['liquid_fill_fraction'])
            except (KeyError, TypeError, ValueError):
                v_tank = None
        if v_tank and v_tank > 0 and fill and 0 < fill <= 1:
            v_liquid = v_tank * fill
            # V307/CI-KIRMIZI: ρ_l(T0) boşalma envanterinin t = 0 noktasından
            # (tek hesap; m_ox/V_sıvı Linux'ta son basamakta ayrışıyordu).
            _rs = (blowdown.get('oxidizer_inventory') or {}).get(
                'liquid_density_kg_m3') or [None]
            rho_liquid = (float(_rs[0]) if isinstance(_rs[0], (int, float))
                          and np.isfinite(_rs[0]) and _rs[0] > 0
                          else m_ox / v_liquid)
            volume_source = (
                'tank_blowdown block of this run (one tank, one volume); '
                'the liquid density is the value implied by that sizing '
                '(m_ox / liquid volume, i.e. the N2O EOS rho_l at the tank '
                'temperature)')
        elif getattr(self, '_user_tank_feed', None) is not None:
            # v3.0.1 (V301/H1): kullanıcı tank basıncı kipi — AYNI formül,
            # sıvı yoğunluğu tankın kendi hâlinde ρ(P_tank, T); N₂O'da
            # enjektör devresinin giriş hâli yoğunluğuyla AYNI işlev (hat
            # kaybı yok: P₁ = P_tank). Kip dışında bu dal ÇALIŞMAZ.
            rho_liquid, rho_kunyesi = user_tank_liquid_density(self)
            fill = TANK_FILL_FRACTION_DEFAULT
            v_liquid = m_ox / rho_liquid
            v_tank = v_liquid / fill
            volume_source = USER_TANK_VOLUME_SOURCE
        else:
            # Blowdown koşamadı (ör. N2O dışı oksitleyici): AYNI formül,
            # çözücünün besleme sıvı yoğunluğuyla — V = (m_ox/rho_l)/doluluk.
            rho_liquid = getattr(self, '_inj_rho_ox', None)
            try:
                rho_liquid = float(rho_liquid)
            except (TypeError, ValueError):
                rho_liquid = None
            if not (rho_liquid and np.isfinite(rho_liquid)
                    and rho_liquid > 0):
                rho_liquid = float(self._get_oxidizer_density())
            fill = TANK_FILL_FRACTION_DEFAULT
            v_liquid = m_ox / rho_liquid
            v_tank = v_liquid / fill
            volume_source = (
                'the blowdown model did not run for this design, so the '
                'SAME sizing formula is applied directly: V = (m_ox / '
                'rho_l) / liquid fill fraction, with the feed liquid '
                'density the solver used for injector sizing and the '
                'declared default fill fraction')

        # --- Tank geometrisi: beyanlı L/D oranından ------------------------
        # V = (π/4)·D²·L = (π/4)·D³·(L/D)  →  D = (4V/(π·(L/D)))^(1/3)
        # (sıvı motorun tank boyutlandırmasıyla AYNI şema).
        d_tank = (4.0 * v_tank / (np.pi * OX_TANK_LD_RATIO)) ** (1.0 / 3.0)
        l_tank = d_tank * OX_TANK_LD_RATIO
        r_tank = d_tank / 2.0
        # V307/TEK-TANIM (CI-KIRMIZI K1): h = fill·V_iç/(πR²), çalkantı
        # tablosunun satırıyla AYNI işlev; fill tablo ızgara düğümüyse
        # motor kartının f1'i tablonun düğüm satırıyla tek hesap.
        from hrma.analysis.slosh_analysis import silindir_dolu_yukseklik
        h_fill = silindir_dolu_yukseklik(r_tank, l_tank, fill)

        # 3.1.0 A1 (CV-9): tankın başlığı — sıvı motorla AYNI kural ve AYNI
        # meridyen eğrisi. Hacim ve çap değişmez; boy başlıklarla uzar.
        from hrma.analysis import tank_mass_properties as _tmp
        bas_tipi = (getattr(self, 'tank_head_type', None)
                    or _tmp.TANK_HEAD_TYPE_DEFAULT)
        meridyen = None
        if bas_tipi is not None:
            try:
                # Cidar burada yer tutucudur (1 m): iç eğri ondan bağımsız.
                meridyen = _tmp.tank_meridian(
                    bas_tipi, radius_m=r_tank, equivalent_length_m=l_tank,
                    wall_m=1.0)
            except ValueError as exc:
                return {'status': 'NOT_MODELLED', '_basis': basis,
                        'reason': f'the tank geometry could not be built: '
                                  f'{exc}',
                        'tank_volume_m3': float(v_tank),
                        'tank_volume_source': volume_source}

        try:
            from hrma.analysis.slosh_analysis import analyze_slosh
            slosh = analyze_slosh(radius=r_tank, fill_height=h_fill,
                                  g_eff=self.g0, liquid_mass=m_ox)
            if meridyen is not None:
                slosh = _tmp.slosh_card_with_profile(
                    slosh, meridyen, fill, rho_liquid, self.g0)
        except Exception as exc:
            return {
                'status': 'NOT_MODELLED',
                '_basis': basis,
                'reason': f'the slosh model could not run: {exc}',
                'tank_volume_m3': float(v_tank),
                'tank_volume_source': volume_source,
            }

        blok = {
            'status': 'modelled',
            '_basis': basis,
            'tank_volume_m3': float(v_tank),
            'tank_volume_source': volume_source,
            'tank_diameter_m': float(d_tank),
            'tank_length_m': float(l_tank),
            'tank_ld_ratio': OX_TANK_LD_RATIO,
            'tank_ld_ratio_basis': OX_TANK_LD_RATIO_BASIS,
            'liquid_fill_fraction': float(fill),
            'fill_height_m': float(h_fill),
            'liquid_mass_kg': m_ox,
            'liquid_mass_basis': 'the solver oxidizer mass of this run',
            'liquid_density_kg_m3': float(rho_liquid),
            'g_eff_m_s2': float(self.g0),
            'g_eff_basis': (
                'constant standard 1-g axial acceleration (ground / hover '
                'condition): this motor card is evaluated at 1 g. Coupling '
                'to the flight acceleration (g_eff(t) = the axial specific '
                'force during boost, which raises the slosh frequency as '
                'sqrt(g_eff)) is in the 6-DOF panel, Stability: slosh '
                'subsection, once the tank location is entered; the '
                'fill_sweep here covers the draining level at 1 g only.'),
            'slosh': slosh,
        }
        if rho_kunyesi is not None:   # yalnız kullanıcı tank kipi (H1)
            blok['liquid_density_basis'] = rho_kunyesi
        if meridyen is not None:
            blok.update({
                'tank_length_m': float(meridyen.inner_length_m),
                'tank_length_basis': _tmp.TANK_LENGTH_BASIS,
                'tank_ld_ratio_basis': (_tmp.TANK_EQUIVALENT_LD_BASIS + '. '
                                        + OX_TANK_LD_RATIO_BASIS),
                'head_type': bas_tipi,
                'tank_cylinder_length_m': float(meridyen.cylinder_length_m),
                'tank_head_depth_m': float(meridyen.head_depth_m),
            })
            prof = slosh.get('tank_profile') or {}
            if prof.get('fill_height_m') is not None:
                blok['fill_height_m'] = float(prof['fill_height_m'])
        return blok

    def _oxidizer_tank_fill_check_block(self, blowdown_block=None):
        """N₂O tankı ısınınca tamamen sıvıyla dolar mı? (karar 22 Ara 20:43)

        Yalnız kendinden basınçlı N₂O tankında; dolum hâli boşalma bloğunun
        sıcaklığı ve doluluğudur. Hesap ``tank_mass_properties.
        nitrous_tank_full_check``. Uyarı tasarım uyarılarına da yazılır.
        """
        from hrma.analysis.tank_mass_properties import (
            NITROUS_FULL_SOURCE, nitrous_tank_full_check)
        b = blowdown_block or {}
        bos = {'status': 'not_evaluated', 'warnings': [],
               'source': NITROUS_FULL_SOURCE}
        if self.uq_mode or b.get('status') != 'modelled':
            return dict(bos, basis=(
                'no self-pressurised N2O tank state was solved for this '
                'design (reason in the tank_blowdown block)'))
        try:
            r = nitrous_tank_full_check(
                float(b['liquid_fill_fraction']),
                float(b['initial_temperature_K']),
                getattr(self, 'max_tank_temperature_k', None))
        except (KeyError, TypeError, ValueError) as exc:
            return dict(bos, basis=f'the tank state could not be used: {exc}')
        for w in r['warnings']:
            self.design_warnings.append(_w(
                'warn.hybrid.n2o_tank_liquid_full'
                if w['code'] == 'n2o_tank.liquid_full_below_max_temperature'
                else 'warn.hybrid.n2o_tank_max_temperature_not_given',
                w['severity'],
                **{k: ('-' if v is None else v)
                   for k, v in w['params'].items()}))
        return r

    # ======================================================================
    # v2.6.27 Dalga 6 — yazılı ama bağlanmamış modüllerin motor akışına
    # bağlanması (A3 basınçlı kap, A4 cıvata birleşimi, A6 su koçu, akustik
    # modlar, yarı-1B lüle akışı + ayrılma, ateşleyici boyutlandırma).
    #
    # ORTAK SÖZLEŞME (bu dalganın tek kuralı): modüle giden HER girdi
    # çözücünün GERÇEK hesabından gelir. Girdi yoksa modül ÇAĞRILMAZ ve blok
    # sayı İÇERMEDEN, eksik girdinin ADIYLA birlikte NOT_MODELLED döner.
    # Varsayılan/literatür değeri uydurup modülü "çalışır" göstermek yasaktır.
    # ======================================================================

    def _tank_basligi(self, slosh, vessel, meop_bar, d_inner, t_design):
        """Başlık eti, asgari imalat eti ve kabuk kütlesi (3.1.0 A1, CV-9).

        Sıvı motorun kuralı: et = en büyük(basınç, asgari imalat eti); başlık
        AYRI sacdan, kendi bağıntısıyla. Hibrit formunda tank emniyet
        katsayısı girdisi yok: kullanıcı koşulu olarak kabın kendi kabul
        (proof) çarpanı 1,5 kullanılır. Basınç MEOP'tur (emniyet vanası
        modellenmiyor). Kap seçilen etlerle YENİDEN denetlenir.
        """
        from hrma.analysis import tank_mass_properties as _tmp
        from hrma.analysis.pressure_vessel import (AIAA_PROOF_FACTOR,
                                                   PressureVesselAnalyzer)
        from hrma.data.materials_db import get_material_safe
        tip = slosh['head_type']
        t_p = float(vessel['wall_thickness_used_mm']) / 1000.0
        t_g = max(t_p, OX_TANK_WALL_MIN_THICKNESS_M)
        p = float(meop_bar) * 1e5
        kart = _tmp.tank_card(
            tip, diameter_m=d_inner,
            equivalent_length_m=float(slosh['tank_volume_m3'])
            / (np.pi * (d_inner / 2.0) ** 2),
            wall_m=t_g, operating_pressure_pa=p, qualification_pressure_pa=p,
            material_key=OX_TANK_MATERIAL_DEFAULT,
            density_kg_m3=float(get_material_safe(
                OX_TANK_MATERIAL_DEFAULT)[0]['density']),
            safety_factor=AIAA_PROOF_FACTOR,
            min_gauge_m=OX_TANK_WALL_MIN_THICKNESS_M,
            head_type_source=('user input (tank head type)'
                              if getattr(self, 'tank_head_type', None)
                              else 'HRMA default (2:1 ellipsoidal head)'))
        res = PressureVesselAnalyzer().analyze(
            meop_bar=meop_bar, inner_diameter_mm=d_inner * 1000.0,
            material=OX_TANK_MATERIAL_DEFAULT, wall_thickness_mm=t_g * 1000.0,
            temperature_K=t_design,
            head_thickness_mm=kart['head']['thickness_m'] * 1000.0,
            **({} if tip == 'flat' else {'head_type': tip}))
        if tip == 'flat':
            g = kart['head']['candidates_mm'][
                'flat plate (Roark 11.2 case 10a) at the relief setting']
            res = dict(res, head_type='flat', head_thickness_selected_mm=g,
                       head_margin=kart['head']['thickness_m'] * 1000.0 / g)
        kart['wall_governed_by'] = (
            'pressure sizing' if t_p > OX_TANK_WALL_MIN_THICKNESS_M
            else 'minimum manufacturing gauge')
        kart['wall_pressure_sized_mm'] = t_p * 1000.0
        return kart, res

    def _isinmis_tank_hali(self, blowdown):
        """(basınç [bar], sıcaklık [K]) en yüksek tank sıcaklığında ya da None."""
        tm = getattr(self, 'max_tank_temperature_k', None)
        if tm is None:
            return None
        from hrma.analysis.tank_mass_properties import nitrous_tank_full_check
        r = nitrous_tank_full_check(
            float(blowdown['liquid_fill_fraction']),
            float(blowdown['initial_temperature_K']), tm)
        p = r['pressure_at_max_temperature_bar']
        return None if p is None else (float(p), float(tm))

    def _oxidizer_tank_vessel_block(self, blowdown_block=None,
                                    slosh_block=None):
        """Oksitleyici tankı basınçlı kap analizi (yol haritası A3).

        FİZİK KÜNYESİ
        -------------
        hrma/analysis/pressure_vessel.py — AIAA S-080A-2018 metalik basınçlı
        kap modu: proof = 1,5 x MEOP, burst = 2,0 x MEOP, ortalama yarıçap
        membran hoop formundan gerekli kalınlık; gerçek kopma basıncı
        min(Faupel kalın cidar, ince cidar plastik limiti). Katı motorun
        emniyet panelinin ve sıvı motorun tank kartının kullandığı
        ÇÖZÜCÜNÜN AYNISI (solid ``_calculate_safety_analysis`` /
        liquid ``_tank_pressure_vessel_analysis``).

        GİRDİ ENVANTERİ (kod okunarak çıkarıldı — hangileri GERÇEKTEN
        hesaplanıyor):
          * MEOP: blowdown bloğunun tank basınç serisinin MAKSİMUMU —
            N2O doyma basıncından gelen GERÇEK değer. Blowdown koşmadıysa
            (N2O dışı oksitleyici, uq_mode, model bandı dışı) hibritte tank
            basıncını hesaplayan BAŞKA bir yol YOKTUR -> NOT_MODELLED.
          * İç çap: slosh bloğunun tank geometrisi (aynı tank hacmi + beyanlı
            L/D). İki blok aynı tank için iki farklı çap yayımlayamaz.
          * Cidar tasarım sıcaklığı: blowdown tank sıcaklık serisinin
            MAKSİMUMU (dayanım derating'i sıcakta kötüleşir).
          * Malzeme: OX_TANK_MATERIAL_DEFAULT — beyanlı TASARIM SEÇİMİ,
            hesap değil (hibrit sayfasında tank malzemesi alanı yok).
          * Cidar kalınlığı: hibritte HİÇBİR YERDE hesaplanmıyor -> modül
            BOYUTLANDIRMA modunda çalışır (wall_thickness_mm=None) ve
            GEREKLİ kalınlığı kendisi çözer; doğrulanacak bir cidar
            olmadığı 'auto_sized' alanıyla modülün kendisi tarafından
            beyan edilir.
        """
        basis = (
            'oxidizer tank pressure-vessel sizing by '
            'hrma/analysis/pressure_vessel.py (AIAA S-080A-2018 metallic '
            'vessel mode: proof = 1.5 x MEOP, burst = 2.0 x MEOP, mean-radius '
            'membrane hoop thickness; actual burst = min(Faupel thick-wall, '
            'thin-wall plastic limit)) — the same analyser the solid motor '
            'safety panel and the liquid tank card use. MEOP and the wall '
            'design temperature are the maxima of the tank_blowdown solution '
            'of THIS run; the diameter is the tank geometry the '
            'oxidizer_tank_slosh block publishes (one tank, one geometry). '
            'No wall thickness is computed anywhere in the hybrid solver, so '
            'the module runs in SIZING mode and returns the REQUIRED '
            'thickness — there is no as-built wall here to verify.')
        blowdown = blowdown_block or {}
        slosh = slosh_block or {}
        if getattr(self, 'oxidizer_phase', None) == 'gas':
            # V306/HİBRİT-MODEL (M-HIBRIT-10): gaz beslemenin deposu
            # (hacim, işletme hâli) modellenmiyor.
            return {'status': 'NOT_MODELLED', '_basis': basis,
                    'reason': GAS_PHASE_FEED_NOT_MODELLED,
                    'reason_code': 'gas_phase_feed_not_modelled'}
        # v3.0.1 (V301/H1): kullanıcı tank basıncı kipinde MEOP = P_tank
        # (basınçla beslenen tankın tanım gereği işletme basıncı) ve cidar
        # tasarım sıcaklığı tankın kendi hâlinden; kap AYNI analizörden,
        # AYNI çağrıyla geçer (aşağıda). Kip dışında ``None``: yol bit-aynı.
        kullanici = user_tank_vessel_state(self)
        if kullanici is not None:
            basis = kullanici['basis']

        eksik = []
        if kullanici is not None and kullanici['design_temperature_K'] is None:
            eksik.append('oxidizer tank wall design temperature: '
                         + kullanici['fields']['design_temperature_source'])
        if kullanici is None and blowdown.get('status') != 'modelled':
            eksik.append(
                'oxidizer tank operating pressure (MEOP): with the default '
                'tank pressure source the hybrid solver obtains a tank '
                'pressure only from the self-pressurised N2O blowdown model, '
                'and that model did not run for this design (reason in the '
                'tank_blowdown block). For a pressure-fed tank select '
                "tank_pressure_source = 'user' and give the tank pressure: "
                'the vessel is then sized at MEOP = that pressure')
        if slosh.get('status') != 'modelled' or not slosh.get(
                'tank_diameter_m'):
            eksik.append(
                'oxidizer tank inner diameter: it follows from the tank '
                'volume and the declared L/D ratio in the '
                'oxidizer_tank_slosh block, which did not produce a geometry '
                'for this design')
        if eksik:
            return {
                'status': 'NOT_MODELLED',
                '_basis': basis,
                'reason': ('the vessel analysis was not run and no numbers '
                           'are published; missing input(s): '
                           + ' | '.join(eksik)),
            }

        try:
            if kullanici is not None:
                meop_bar = kullanici['meop_bar']
                t_design = kullanici['design_temperature_K']
            else:
                p_seri = [float(p) for p in (
                    blowdown.get('tank_pressure_bar') or [])]
                t_seri = [float(t) for t in (
                    blowdown.get('tank_temperature_K') or [])]
                meop_bar = max(p_seri) if p_seri else float(
                    blowdown['initial_pressure_bar'])
                t_design = (max(t_seri) if t_seri
                            else float(blowdown['initial_temperature_K']))
            d_inner = float(slosh['tank_diameter_m'])
            # 3.1.0 A1: kullanıcı en yüksek tank sıcaklığını verdiyse kap o
            # hâldeki basınçta boyutlanır (doyma ya da sıkışmış sıvı).
            isinma = (self._isinmis_tank_hali(blowdown)
                      if kullanici is None else None)
            if isinma is not None and isinma[0] > meop_bar:
                meop_bar, t_design = isinma
        except (KeyError, TypeError, ValueError) as exc:
            return {
                'status': 'NOT_MODELLED',
                '_basis': basis,
                'reason': (f'the tank state published by this run could not '
                           f'be read: {exc}'),
            }

        try:
            from hrma.analysis.pressure_vessel import PressureVesselAnalyzer
            vessel = PressureVesselAnalyzer().analyze(
                meop_bar=meop_bar,
                inner_diameter_mm=d_inner * 1000.0,
                material=OX_TANK_MATERIAL_DEFAULT,
                wall_thickness_mm=None,
                temperature_K=t_design)
            bas = None
            if slosh.get('head_type') is not None:
                bas, vessel = self._tank_basligi(
                    slosh, vessel, meop_bar, d_inner, t_design)
        except Exception as exc:
            return {
                'status': 'NOT_MODELLED',
                '_basis': basis,
                'reason': (f'the pressure-vessel analyser rejected the tank '
                           f'inputs: {exc}'),
                'meop_bar': float(meop_bar),
                'inner_diameter_m': float(d_inner),
            }

        blok = {
            'status': 'modelled',
            '_basis': basis,
            'meop_bar': float(meop_bar),
            'meop_source': (
                'maximum tank pressure of the tank_blowdown solution of this '
                'run (N2O saturation pressure at the tank temperature). '
                'NOT_MODELLED: a thermal soak / solar heating case that '
                'could raise the storage pressure above this value is not '
                'computed anywhere in HRMA'),
            'inner_diameter_m': float(d_inner),
            'inner_diameter_source': (
                'oxidizer_tank_slosh block of this run (tank volume from the '
                'blowdown sizing, diameter from the declared L/D ratio) - '
                'one tank, one geometry'),
            'design_temperature_K': float(t_design),
            'design_temperature_source': (
                'maximum tank temperature of the blowdown solution (strength '
                'derating is worst at the hottest wall state)'),
            'material': OX_TANK_MATERIAL_DEFAULT,
            'material_source': (
                'DECLARED DESIGN CHOICE, not a computed result and not a '
                'user input: the hybrid page has no oxidizer-tank material '
                'field yet. The same record the liquid engine uses as its '
                'default tank material. It is NOT the chamber material you '
                'selected - that one belongs to the combustion chamber'),
            'wall_thickness_source': (
                'not supplied and not computed anywhere in the hybrid '
                'solver, so the module ran in sizing mode: '
                'required_thickness_mm is what the code form demands and '
                'wall_thickness_used_mm is what the analyser sized to meet '
                'the burst margin. Nothing here verifies an as-built wall'),
            'pressure_vessel': vessel,
        }
        if bas is not None:
            blok.update({
                'dimensions': dict(
                    bas['dimensions'], diameter=d_inner * 1000.0,
                    volume=float(slosh['tank_volume_m3']) * 1000.0,
                    wall_thickness=float(vessel['wall_thickness_used_mm']),
                    wall_thickness_governed_by=bas['wall_governed_by'],
                    wall_thickness_pressure_sized_mm=bas[
                        'wall_pressure_sized_mm']),
                'shell_mass_kg': bas['shell_mass_kg'],
                'shell_mass_breakdown_kg': bas['shell_mass_breakdown_kg'],
                'wall_thickness_source': (
                    'sized by the analyser for the burst margin and not less '
                    'than the 3 mm minimum manufacturing gauge; the head is a '
                    'separate plate sized by its own relation. The vessel is '
                    'then checked with these thicknesses'),
            })
        if kullanici is not None:   # yalnız kullanıcı tank kipi (H1)
            blok.update(kullanici['fields'])
        elif isinma is not None and meop_bar == isinma[0]:
            blok['meop_source'] = blok['design_temperature_source'] = (
                'the highest tank temperature you gave: pressure of the '
                'filled closed tank at that temperature '
                '(oxidizer_tank_fill_check block)')
        return blok

    def set_hardware_inputs(self, **fields):
        """Donanım girdileri (plaka, cıvata, hat, ateşleyici); hepsi isteğe
        bağlı.

        Uç (``/calculate``) kurucudan sonra, ``calculate``ten önce çağırır
        (``pintle_geometry_inputs`` deseni). Bantlar
        ``hybrid_hardware_bands``tan okunur. Bant dışı ya da okunamayan sayı
        kırpılmaz: düşürülür, ``_defaults_used``a yazılır ve ilgili blok onu
        eksik girdi olarak adıyla söyler.
        """
        bant = hybrid_hardware_bands()
        self.hardware_inputs = {}
        for ad, v in fields.items():
            if ad not in HYBRID_HARDWARE_TEXT_FIELDS and ad not in bant:
                raise TypeError(f'unknown hardware input: {ad}')
            if v is None or (isinstance(v, str) and not v.strip()):
                continue
            if ad in HYBRID_HARDWARE_TEXT_FIELDS:
                self.hardware_inputs[ad] = str(v).strip()
                continue
            try:
                x = float(v) if not isinstance(v, bool) else np.nan
            except (TypeError, ValueError):
                x = np.nan
            lo, hi = bant[ad]
            if not np.isfinite(x):
                self._defaults_used.append(f'{ad}(invalid:{v!r})')
            elif not lo <= x <= hi:
                self._defaults_used.append(f'{ad}(out_of_range:{x!r})')
            else:
                self.hardware_inputs[ad] = x

    def _hardware(self, ad):
        return (getattr(self, 'hardware_inputs', None) or {}).get(ad)

    def _injector_plate_block(self, basic_results):
        """Enjektör plakası (H03): çizilen plakayla tek hesap, yanıtta tek
        kalınlık (V310, kart CV-H9b2).

        Kalınlık ``part_injector_plate``ten boyutlanır: gerçek delik deseni,
        ortadaki ateşleyici tapası, çalışma / marş / koç yük durumları, bir
        üst standart levha. ``plate_thickness_source = 'user'`` beyanıyla
        gelen kalınlık boyutlandırılmaz, olduğu gibi denetlenir. Beyansız
        gelen kalınlık (eski sayfanın 3 mm'lik ön dolgusunu taşıyan proje)
        orifis boyu olarak kalır; plakanın eti olarak kullanılmaz ve bu
        yanıtta yazar. Malzeme: istekteki enjektör malzemesi, yoksa ön
        kapağınki (künyeli). Plaka hesaplanamıyorsa neden yazılır.

        Pintle'da plakanın tek deliği anülüstür (3.1.0'dan beri burada; eskiden
        ekran 10,1 mm, montaj 25 mm diyordu). Eleman gövdesi yayımlanmayan
        tiplerde (swirl, koaksiyel) blok yoktur; onların denetimi uçtadır.

        ``uq_mode``da atlanır (danışma; örnek başına desen araması).
        """
        blok = basic_results.get('injector_design')
        if self.uq_mode or not isinstance(blok, dict) or \
                blok.get('status') == 'not_analyzed':
            return
        from hrma.analysis import part_injector_plate as pp
        if (basic_results.get('injector_design_detail') or {}).get(
                'injector_type') not in pp.DRILLED_TYPES + ('pintle',):
            return
        istek_mm = (None if self.injector_plate_thickness is None
                    else self.injector_plate_thickness * 1000.0)
        beyanli = istek_mm is not None and str(
            self._hardware('plate_thickness_source') or '').lower() == \
            pp.PLATE_SOURCE_USER
        gecici = dict(blok)
        malzeme = self._hardware('injector_material')
        if malzeme:
            gecici['plate_material_key'] = malzeme
        if beyanli:
            gecici.update(plate_thickness_mm=istek_mm,
                          plate_thickness_source=pp.PLATE_SOURCE_USER)
        plaka = pp.published_plate(
            dict(basic_results, injector_design=gecici), 'hybrid')
        plaka['material_source'] = (
            'injector_material' if malzeme else
            'inherited_from_the_head_closure_or_chamber_material')
        if istek_mm is not None and not beyanli:
            plaka['request_plate_thickness_mm'] = istek_mm
            plaka['request_plate_thickness_basis'] = (
                'the request carried a plate thickness without '
                "plate_thickness_source = 'user'. It is used as the ORIFICE "
                'length (it sets L/D and the discharge coefficient); the '
                'plate behind it is sized for strength and counterbored from '
                "the back. Send plate_thickness_source = 'user' to check "
                'that thickness as the plate instead')
        blok['plate_structural'] = plaka
        if plaka['status'] == 'analyzed':
            blok.update(plate_thickness_mm=plaka['plate_thickness_mm'],
                        plate_thickness_source=plaka[
                            'plate_thickness_source'],
                        plate_thickness_basis=plaka['plate_thickness_basis'],
                        plate_material_key=plaka['material_key'])

    def _closure_joint_block(self, basic_results=None):
        """Kapak cıvata birleşimi — hrma.analysis.bolted_joint (A4).

        Katı ve sıvı motordaki ``_closure_joint_analysis`` deseninin hibrit
        karşılığı: ayırıcı yük = kamara basıncı x sızdırmazlık alanı
        (sızdırmazlık çapı KAMARA İÇ ÇAPI), emniyet katsayıları
        Shigley Böl. 8 / ISO 898-1 / NASA-STD-5020A ön-yük saçılımıyla.

        Basınç ve çap çözücünün GERÇEK değerleridir; cıvata SAYISI hiçbir
        yerde hesaplanmaz (bir tasarım kararıdır) ve varsayılanı YOKTUR —
        verilmezse birleşim boyutlandırılmaz.
        """
        basis = (
            'closure-bolt joint sized by hrma/analysis/bolted_joint.py '
            '(Shigley 10th ed. Ch. 8 member/bolt stiffness + ISO 898-1 proof '
            'strength + NASA-STD-5020A preload scatter) - the same analyser '
            'the solid and liquid engines call for their closure joints and '
            'the /api/bolted-joint endpoint serves. The separating load is '
            'the chamber pressure of THIS design acting on the chamber inner '
            'diameter.')
        count = getattr(self, 'closure_bolt_count', None)
        if not count:
            return {
                'status': 'NOT_MODELLED',
                '_basis': basis,
                'reason': (
                    'the joint is not sized and no bolt plan is assumed; '
                    'missing input: closure_bolt_count (number of closure '
                    'bolts). It is a design decision, not a computed '
                    'quantity - the solver derives it nowhere. The sealing '
                    'diameter (chamber inner diameter) and the sealed '
                    'pressure (chamber pressure) ARE available.'),
                'required_inputs': ['closure_bolt_count'],
            }
        d_seal_mm = float(self.D_ch) * 1000.0
        # Boy ve sınıf sıvı motorun alan adlarıyla (``closure_bolt_size``,
        # ``closure_bolt_class``) gelebilir; verilmezse beyanlı varsayılan.
        boy = (self._hardware('closure_bolt_size')
               or CLOSURE_JOINT_DEFAULTS['size']).upper()
        sinif = (self._hardware('closure_bolt_class')
                 or CLOSURE_JOINT_DEFAULTS['property_class'])
        try:
            from hrma.analysis.bolted_joint import analyze_bolted_joint
            res = analyze_bolted_joint(
                pressure_bar=float(self.P_c),
                seal_diameter_mm=d_seal_mm,
                bolt_count=int(count),
                size=boy,
                property_class=sinif,
                member_material=CLOSURE_JOINT_DEFAULTS['member_material'])
        except Exception as exc:
            return {
                'status': 'NOT_MODELLED',
                '_basis': basis,
                'reason': f'the bolted-joint analyser rejected the inputs: {exc}',
                'bolt_count': int(count),
            }
        sf = res.get('safety_factors') or {}
        sep = res.get('separation') or {}
        tq = res.get('torque') or {}
        flans = (None if basic_results is None else
                 hybrid_closure_flange_joint(
                     basic_results, int(count), boy, sinif))
        return {
            'status': 'modelled',
            '_basis': basis,
            'bolt_count': int(count),
            'bolt_size': boy,
            'property_class': sinif,
            'member_material': CLOSURE_JOINT_DEFAULTS['member_material'],
            **({} if flans is None else {
                'joint_ok': flans.get('joint_ok'), 'flange_joint': flans}),
            'hardware_source': (
                'user input: closure_bolt_count, and closure_bolt_size / '
                'closure_bolt_class where they were given; the rest are '
                'DECLARED DEFAULTS'
                if (self._hardware('closure_bolt_size')
                    or self._hardware('closure_bolt_class')) else
                'DECLARED DEFAULTS (bolt size, property class, member '
                'material), not computed and not user inputs: the hybrid '
                'page carries no closure-bolt hardware fields. Only the bolt '
                'COUNT is taken from the caller. The same declared set the '
                'solid engine uses (SOLID_CLOSURE_JOINT_DEFAULTS)'),
            'seal_diameter_mm': d_seal_mm,
            'seal_diameter_source': (
                'chamber inner diameter of this design (the area the chamber '
                'pressure pushes the closure off with)'),
            'pressure_bar': float(self.P_c),
            'tightening_torque_nm': tq.get('recommended_torque_Nm'),
            'nut_factor_K': tq.get('K_nut_factor'),
            'preload_scatter_percent': tq.get('preload_uncertainty_pct'),
            'proof_safety_factor': sf.get('proof_SF_min'),
            'separation_factor': sf.get('separation_factor_n0_min'),
            'overload_factor': sf.get('overload_factor_nL_min'),
            'separated': sep.get('separated'),
            'governing_basis': sf.get('governing_basis'),
            'assumptions': res.get('assumptions'),
            'warnings': res.get('warnings'),
            'source': res.get('source'),
        }

    def _feed_water_hammer_block(self, basic_results=None):
        """Oksitleyici besleme hattı su koçu (yol haritası A6).

        V310: hat uzunluğu, iç çapı ve cidarı girildiyse blok hesaplanır
        (``hybrid_line_hammer``); biri eksikse aşağıdaki beyan döner.

        Sıvı motordaki ``_feed_water_hammer_analysis`` deseni hibritte
        UYGULANAMIYOR ve bunun sebebi sayı uydurarak gizlenmez.

        Sıvı motor su koçunu çözebiliyor çünkü orada hat çapı ve hat hızı
        GERÇEKTEN hesaplanıyor (``_calculate_line_diameter`` /
        ``_line_pressure_drops``: A = ṁ/(ρ·v)) ve hat uzunluğu tek tanımlı
        bir yerleşim varsayımı olarak beyan ediliyor. Hibrit çözücüde bu
        zincirin HİÇBİR halkası yoktur: 2026-08-05 taraması, bu dosyada
        besleme hattı çapı/hızı/uzunluğu HESAPLAYAN tek bir satır
        bulmamıştır. Cidar kalınlığı ve vana kapanma süresi sıvı motorda
        bile KULLANICI GİRDİSİDİR ve hibrit sayfasında böyle bir alan
        yoktur.

        ÖH D19 (kalem B2-08 artığı): bu docstring ve aşağıdaki ``reason``
        metni "çözülen tek besleme öğesi enjektör orifis planıdır" diyordu.
        Aynı cümle D18'de ``_not_modelled_declarations()['feed_system']``
        beyanından KALDIRILMIŞTI (çözülen ikinci öğe var: kullanıcı
        feed_line_length_m / feed_line_inner_diameter_mm verdiğinde chug
        döngüsünün TOPAKLANMIŞ hat ataleti), ama kardeş blokta bir kopyası
        kalmıştı ve o kopya da ürün yanıtına giriyordu. ÖLÇÜLDÜ (once.json,
        D18_DEVRI.B2_08; taban 60cd341): daraltılmış beyanda cümle YOK
        (False) ama dosyada 1 kopya duruyor (True), aynı yanıtta
        chug_loop.tau_f_s = 0,002473428029274475 s ve chug_loop.feed_line
        çözülü. Cümle o yüzden burada da düzeltildi; ``reason``ın kalan
        iddiası (HESAPLANAN hat geometrisi yok, dolayısıyla dalga hızı /
        Joukowsky basınç sıçraması / kapanma rejimi yok) ölçümle uyumludur.
        """
        hat = {'feed_line_length_m': self.feed_line_length_m,
               'feed_line_inner_diameter_mm':
                   self.feed_line_inner_diameter_mm,
               'feed_line_wall_thickness_mm':
                   self._hardware('feed_line_wall_thickness_mm')}
        if basic_results is not None and all(
                v is not None for v in hat.values()):
            return hybrid_line_hammer(self, basic_results, hat)
        return {
            'status': 'NOT_MODELLED',
            '_basis': (
                'Joukowsky/Allievi lumped-parameter water hammer + Michaud '
                'slow closure + column-separation check '
                '(hrma/analysis/water_hammer.py, served by /api/water-hammer '
                'and wired to the liquid engine feed lines). It is NOT '
                'evaluated for the hybrid oxidizer feed line on this run '
                'because the line was not given - no value is assumed.'),
            'reason': (
                'the hybrid solver sizes no feed line at all: no line '
                'diameter, no line velocity and no line length are computed '
                'anywhere. Without a line there is no wave speed, no '
                'Joukowsky pressure rise and no closure regime to report. '
                'The feed elements that ARE solved are the injector orifice '
                'plan (injector_design_detail) and - when the user supplies '
                'feed_line_length_m and feed_line_inner_diameter_mm - the '
                'lumped inertance of that one line inside the chug loop '
                '(combustion_stability.chug_loop); water hammer also needs '
                'its wall thickness (feed_line_wall_thickness_mm). The valve '
                'closure time (valve_closure_time_ms) adds the pressure '
                'history; without it the closure is taken as instantaneous.'),
            'required_inputs': [
                'feed_line_length_m',
                'feed_line_inner_diameter_mm',
                'feed_line_wall_thickness_mm',
                'valve_closure_time_ms',
            ],
            'oxidizer_line': {
                'status': 'NOT_MODELLED',
                'reason': (
                    'same as above - the oxidizer line geometry is not part '
                    'of the hybrid design solution. Use /api/water-hammer '
                    'with your own line geometry, or the liquid engine, for '
                    'a transient estimate.'),
            },
        }

    def _acoustic_modes_block(self, basic_results):
        """Kamara akustik modları + chug marjı (hrma.analysis.acoustic_modes).

        Modülün giriş sözleşmesi ZATEN hibrit sonuç şemasına göre yazılmıştı
        (``analyze_from_engine_result``: chamber_temperature, gamma,
        molecular_weight, chamber_diameter, chamber_length,
        chamber_pressure) ama motor onu hiç çağırmıyordu; hibrit sonucu
        bunun yerine "akustik mod analizi YOK" diye beyan ediyordu. Beyan bu
        bağlamayla ÇÜRÜDÜ ve _not_modelled_declarations'tan kaldırıldı.

        Chug oranı için enjektör basınç düşümü çözücünün GERÇEK değeridir
        (injector_design bloğu); enjektör çözülemediyse oran verilmez ve
        modül chug hükmünü 'NOT_EVALUATED' bırakır (uydurma oran yok).
        """
        basis = (
            'chamber acoustic eigenfrequencies and the classical feed-'
            'coupled (chug) margin from hrma/analysis/acoustic_modes.py: '
            'rigid-wall closed-closed cylindrical cavity modes '
            'f_mnq = (a/2pi)*sqrt((2*alpha_mn/D)^2 + (q*pi/L)^2) with '
            'a = sqrt(gamma*R*T_c) (Kinsler & Frey Ch. 9; NASA SP-194 Ch. 3; '
            'Sutton & Biblarz 9th ed. Ch. 9). Chamber temperature, gamma and '
            'molecular weight are the combustion-equilibrium values of THIS '
            'run, the diameter and length are the solved chamber geometry, '
            'and the chug ratio uses the injector pressure drop the injector '
            'circuit model actually computed. The module reports WHERE the '
            'modes lie, NOT whether combustion drives them (see '
            'not_modelled.combustion_response inside the block).')
        eksik = [ad for ad in ('chamber_temperature', 'gamma',
                               'molecular_weight', 'chamber_diameter',
                               'chamber_length')
                 if not basic_results.get(ad)]
        if eksik:
            return {
                'status': 'NOT_MODELLED',
                '_basis': basis,
                'reason': ('the acoustic analysis was not run and no '
                           'frequencies are published; missing solver '
                           f'output(s): {eksik}'),
            }

        inj = basic_results.get('injector_design') or {}
        dp_bar = inj.get('injection_pressure_drop_bar')
        try:
            dp_bar = float(dp_bar)
        except (TypeError, ValueError):
            dp_bar = None
        if dp_bar is not None and not (np.isfinite(dp_bar) and dp_bar > 0):
            dp_bar = None

        try:
            from hrma.analysis.acoustic_modes import analyze_from_engine_result
            res = analyze_from_engine_result(
                basic_results, injector_pressure_drop_bar=dp_bar)
        except Exception as exc:
            return {
                'status': 'NOT_MODELLED',
                '_basis': basis,
                'reason': (f'the acoustic-mode analyser rejected the '
                           f'chamber state: {exc}'),
            }

        res = dict(res)
        res.update({
            'status': 'modelled',
            '_basis': basis,
            'injector_dp_source': (
                'injection_pressure_drop_bar of the injector_design block '
                '(the circuit model solution of this run)' if dp_bar
                else 'the injector circuit did not produce a pressure drop '
                     'for this design, so no chug ratio is formed - the chug '
                     'verdict stays NOT_EVALUATED rather than being guessed'),
            'geometry_source': (
                'solved chamber inner diameter and total chamber length '
                '(grain + pre-combustion + post-combustion sections). The '
                'cavity is idealised as a plain closed-closed cylinder: the '
                'fuel port, the grain step and the nozzle convergent volume '
                'are NOT part of the acoustic model'),
        })
        return res

    # ------------------------------------------------------------------
    # F2b-1 — yanma kararlılığı bağlaması (hrma/stability çekirdeği)
    # ------------------------------------------------------------------
    def _pure_longitudinal_modes(self, acoustic_block):
        """Akustik blok tablosundan SAF BOYUNA modlar (m = n = 0, q >= 1).

        Neden yalnız boyuna: bağlanan iki kapalı form da boyuna modda
        türetilmiştir — lüle sönümü ψ_n = cos(nπz/L) ve ψ_n²(L) = 1 ile
        (Culick & Yang 1990, Denk. 100 yarı-kararlı limiti; modülün kendi
        ``mode_dependence`` alanı bunu yazıyor) ve tepki kazancı aynı mod
        şekliyle. Enine/karma modlarda ne lüle admitans integrali ne de
        yanma yüzeyi üstündeki ⟨ψ²⟩ bu kapanışla geçerlidir; o modlar
        eşik tablosuna KONMAZ ve gerekçesiyle listelenir (uydurma yok).
        """
        modlar = []
        for mod in (acoustic_block.get('modes') or []):
            idx = mod.get('indices') or {}
            if (idx.get('tangential_m') == 0 and idx.get('radial_n') == 0
                    and int(idx.get('longitudinal_q') or 0) >= 1):
                modlar.append(mod)
        return modlar

    @staticmethod
    def _mode_shape_mean_square(q, cavity_length_m, z_start_m, z_end_m):
        """⟨ψ²⟩: cos²(qπz/L)'nin [z1, z2] penceresindeki TAM ortalaması.

        Kapalı-kapalı kavitede mod şekli ψ_q = cos(qπz/L)'dir (akustik
        modülün kendi tablosu). Yanma yüzeyi kavitenin TAMAMINI kaplamıyorsa
        (hibritte yakıt portu ön/art yanma odalarını kapsamaz) kazanç
        integralindeki ortalama 1/2 DEĞİLDİR; kapalı formu:

            ⟨ψ²⟩ = 1/2 + L·[sin(2qπz2/L) − sin(2qπz1/L)] / (4qπ(z2 − z1))

        Pencere tüm kaviteyse (z1 = 0, z2 = L) sonuç tam olarak 1/2'dir —
        yani çekirdeğin varsayılanı bu formülün özel hâlidir, ikinci bir
        tanım değil. Uydurma yok: pencere çözücünün YAYIMLADIĞI ön/art
        yanma odası boylarından gelir.
        """
        length = float(cavity_length_m)
        z1 = float(z_start_m)
        z2 = float(z_end_m)
        if not (length > 0 and z2 > z1):
            return None
        span = z2 - z1
        katsayi = length / (4.0 * np.pi * int(q) * span)
        deger = 0.5 + katsayi * (np.sin(2.0 * np.pi * int(q) * z2 / length)
                                 - np.sin(2.0 * np.pi * int(q) * z1 / length))
        deger = float(deger)
        if not (np.isfinite(deger) and 0.0 < deger <= 1.0):
            return None
        return deger

    def _hybrid_lfi_block(self, basic_results):
        """Hibrit alçak frekans kararsızlığı (LFI) — Karabeyoglu ve ark. 2005.

        ÇÖZÜCÜ YENİ GİRDİ İSTEMEZ (ölçüldü, bu koşunun kendi yayınından):
        ``g_ox_initial`` [kg/(m²·s)], ``grain_length`` [m],
        ``chamber_pressure`` [bar], ``of_ratio_initial`` ve motorun
        ``oxidizer_type``'ı. Beşi de tasarım anının (t = 0) büyüklükleridir;
        akı ile O/F aynı ANDAN alınır, karışık bir çift kurulmaz.

        R·T_av KORELASYONUN KALİBRE SABİTİDİR (tasarım kararı 2): çözücünün
        kendi R·T_c'si YERİNE KONMAZ, yalnızca tanı oranı olarak yanında
        yayımlanır. Desteklenmeyen oksitleyicide (H₂O₂, N₂O₄, nytrox...)
        sabit UYDURULMAZ: blok NOT_EVALUATED döner ve nedenini söyler.

        HÜKÜM ÇEKİRDEKTEN GELDİĞİ GİBİ TAŞINIR: motor katmanı yeniden
        hükümleştirmez. Çekirdek kapsam etiketli 'marginal' verir (mekanizma
        VARLIĞI + frekansı modellenir, GENLİĞİ modellenmez) — bu, kaynağın
        kendi sonuçlarının okumasıdır, burada gevşetilemez.
        """
        basis = (
            'Hybrid low-frequency instability from hrma/stability/'
            'hybrid_lfi.py: the TCG-coupled universal scaling law of '
            'Karabeyoglu, De Zilwa, Cantwell & Zilliac, "Modeling of Hybrid '
            'Rocket Low Frequency Instabilities", J. Propulsion and Power '
            '21(6), 2005, Eq. 15, fitted to 43 motor tests. Every input is a '
            'quantity THIS run already publishes at its design instant '
            '(t = 0): initial oxidizer port flux g_ox_initial, grain_length, '
            'chamber_pressure, of_ratio_initial and the motor oxidizer type. '
            'The verdict is carried verbatim from the core; the engine layer '
            'does not re-judge it.')
        gerekli = {
            'grain_length': basic_results.get('grain_length'),
            'chamber_pressure': basic_results.get('chamber_pressure'),
            'g_ox_initial': basic_results.get('g_ox_initial'),
            'of_ratio_initial': basic_results.get('of_ratio_initial'),
        }
        eksik = [ad for ad, deger in gerekli.items()
                 if not (isinstance(deger, (int, float))
                         and np.isfinite(float(deger)) and float(deger) > 0)]
        ox = getattr(self, 'oxidizer_type', None)
        if not (isinstance(ox, str) and ox.strip()):
            eksik.append('oxidizer_type')
        if eksik:
            return {
                'status': 'NOT_EVALUATED',
                'missing_inputs': eksik,
                '_basis': basis,
                'reason': ('no low-frequency mode is reported and no '
                           'frequency is published; missing solver '
                           f'output(s): {eksik}'),
            }

        # Tanı oranı için çözücünün kendi R·T_c'si (varsa). Korelasyona
        # GİRMEZ — çekirdek onu ayrı alanda tanı olarak taşır. Evrensel gaz
        # sabiti akustik modülün TEK tanımından gelir (sayı kopyalanmaz).
        from hrma.analysis.acoustic_modes import R_UNIVERSAL_J_KMOL_K
        rt_thermo = None
        mw = basic_results.get('molecular_weight')
        t_c = basic_results.get('chamber_temperature')
        try:
            if (mw and t_c and float(mw) > 0 and float(t_c) > 0):
                rt_thermo = (R_UNIVERSAL_J_KMOL_K / float(mw)) * float(t_c)
        except (TypeError, ValueError):
            rt_thermo = None

        # 1L akustik mod (varsa): ayrışma dekadı için. Akustik blok
        # çözülmediyse alan hiç kurulmaz (uydurma frekans yok).
        f_1l = None
        akustik = basic_results.get('acoustic_modes') or {}
        for mod in self._pure_longitudinal_modes(akustik):
            if int((mod.get('indices') or {}).get('longitudinal_q') or 0) == 1:
                f_1l = float(mod.get('frequency_hz') or 0.0) or None
                break

        try:
            from hrma.stability import assess_hybrid_lfi
            sonuc = assess_hybrid_lfi(
                oxidizer_type=ox,
                grain_length_m=float(gerekli['grain_length']),
                chamber_pressure_Pa=float(gerekli['chamber_pressure']) * 1e5,
                oxidizer_flux_kg_m2_s=float(gerekli['g_ox_initial']),
                of_ratio=float(gerekli['of_ratio_initial']),
                rt_thermo_m2_s2=rt_thermo,
                acoustic_first_longitudinal_hz=f_1l)
        except ValueError as exc:
            return {
                'status': 'NOT_EVALUATED',
                'missing_inputs': [f'calibrated R*Tav for oxidizer {ox!r}'],
                '_basis': basis,
                'reason': (f'the hybrid LFI correlation refused this operating '
                           f'point: {exc}'),
            }

        sonuc = dict(sonuc)
        sonuc['status'] = 'modelled'
        sonuc['_basis'] = basis
        sonuc['input_source'] = (
            'g_ox_initial / grain_length / chamber_pressure / '
            'of_ratio_initial of this run (design instant t = 0) and the '
            'motor oxidizer_type; the first longitudinal acoustic frequency '
            'comes from the acoustic_modes block of the SAME run, so the two '
            'blocks cannot disagree about where 1L sits.')
        return sonuc

    def _acoustic_response_threshold_block(self, basic_results):
        """Mod başına KRİTİK YANMA TEPKİSİ eşiği R_crit (HÜKÜM YOK).

        Tasarım belgesi §3.0'ın F2 omurgası: sönüm tarafı hesaplanır, kazanç
        tarafı TERS ÇEVRİLİR — "bu mod nötr olsun diye basınç kuplajlı yanma
        tepkisi NE KADAR olmalıydı?". Tepki fonksiyonu ölçülür (T-burner),
        türetilmez; HRMA'nın elinde o ölçüm yoktur, bu yüzden bu yolda
        hüküm YASAKTIR ve blok ``forbid_verdict_key`` ile taranır.

        BÜYÜKLÜKLERİN KAYNAĞI (hepsi bu koşunun kendi çözümünden):
          * ā, mod tablosu: acoustic_modes bloğu (ikinci bir tablo üretilmez),
          * ρ_c = P_c/(R·T_c), R = R_u/MW: akustik bloğun kullandığı AYNI çift,
          * M_N = ṁ_toplam/(ρ_c·ā·S_c) — Culick'in M_N'i zaten kütle-akısı
            oranıdır (M_b·S_b/S_c), yani bu bir yeniden tanım değil özdeşlik,
          * M_b = ṁ_yakıt/(ρ_c·ā·S_b): kazanç YALNIZ yanan yüzeyden giren
            kütleye aittir. Hibritte oksitleyici baş taraftan girer, yakıt
            port cidarından gelir; toplam debiyi kazanca koymak tepkiyi
            (1 + O/F) katı abartırdı.

        ÖLÇÜLEN ÖZDEŞLİK: yalnız lüle sönümü modellendiğinde
        R_crit = ((γ+1)/γ)·(ṁ_toplam/ṁ_yakıt)·(1/2)/⟨ψ²⟩ — kavite
        idealleştirmesi (S_c) pay ve paydada birlikte gittiği için eşikten
        DÜŞER. Eksik kayıp terimleri (partikül, viskoz, yapısal) eşiği
        KÖTÜMSER yapar; yön beyan alanındadır.
        """
        basis = (
            'Per-mode critical combustion response threshold R_crit from '
            'hrma/stability: the quasi-steady short-nozzle damping of Culick '
            '& Yang (AIAA Progress in Astronautics and Aeronautics Vol. 143, '
            '1990, Eq. 100) is inverted against the pressure-coupled driving '
            'gain of their Eq. 99, giving the response the combustion WOULD '
            'have to deliver for the mode to be neutral. This is a threshold, '
            'never a verdict: HRMA does not measure the response function '
            '(design doc section 3.0), so no stability judgement is issued on '
            'this path and the block is scanned for a forbidden "verdict" '
            'key. Sound speed and the mode table are read from the '
            'acoustic_modes block of this run; the mean-flow group M_N is the '
            'mass-flux ratio mdot/(rho*a*S_c) — Culick\'s own definition of '
            'M_N = M_b*S_b/S_c — and the driving gain uses the FUEL mass flow '
            'only, because in a hybrid the oxidizer does not enter through '
            'the responding surface.')
        akustik = basic_results.get('acoustic_modes') or {}
        eksik = []
        if akustik.get('status') != 'modelled':
            eksik.append('acoustic_modes (mode table and sound speed)')
        alanlar = {
            'chamber_length': basic_results.get('chamber_length'),
            'chamber_diameter': basic_results.get('chamber_diameter'),
            'gamma': basic_results.get('gamma'),
            'molecular_weight': basic_results.get('molecular_weight'),
            'chamber_temperature': basic_results.get('chamber_temperature'),
            'chamber_pressure': basic_results.get('chamber_pressure'),
            'mdot_total': basic_results.get('mdot_total'),
            'mdot_f': basic_results.get('mdot_f'),
            'port_diameter_initial': basic_results.get('port_diameter_initial'),
            'grain_length': basic_results.get('grain_length'),
            # ÖH D18 (kalem B2-07): yanma yüzeyi PORT SAYISINI görmek
            # zorunda; aşağıdaki S_b bu alandan kurulur. Yayımlanan
            # port_count okunur (kapıdan geçmiş, çıktıda görünen değerle
            # AYNI sayı — tek kaynak).
            'port_count': basic_results.get('port_count'),
        }
        for ad, deger in alanlar.items():
            if not (isinstance(deger, (int, float))
                    and np.isfinite(float(deger)) and float(deger) > 0):
                eksik.append(ad)
        if eksik:
            return {
                'status': 'NOT_MODELLED',
                'missing_inputs': eksik,
                '_basis': basis,
                'reason': ('no damping budget and no critical response '
                           'threshold are reported; missing solver '
                           f'output(s): {eksik}'),
            }

        from hrma.analysis.acoustic_modes import R_UNIVERSAL_J_KMOL_K
        from hrma.stability import (
            critical_response_real,
            damping_budget,
            forbid_verdict_key,
            nozzle_damping_quasi_steady,
            response_gain_uniform_chamber,
        )
        from hrma.stability.damping import DAMPING_NOT_MODELLED

        a_ses = float(akustik.get('sound_speed_m_s') or 0.0)
        l_kamara = float(alanlar['chamber_length'])
        d_kamara = float(alanlar['chamber_diameter'])
        gamma = float(alanlar['gamma'])
        r_gaz = R_UNIVERSAL_J_KMOL_K / float(alanlar['molecular_weight'])
        rho_c = (float(alanlar['chamber_pressure']) * 1e5
                 / (r_gaz * float(alanlar['chamber_temperature'])))
        s_c = np.pi * d_kamara ** 2 / 4.0
        # ÖH D18 (kalem B2-07) — S_b ARTIK N PORTU GÖRÜYOR.
        # Eski satır ``np.pi * D_port * L_grain`` idi: tek port varsayıyordu.
        # Çözücünün kendisi anlık yakıt debisini N·π·D·L·ṙ ile hesaplıyor
        # (bkz. _design_fuel_grain / zaman yürüyüşü), yani N bu blokta
        # DÜŞÜRÜLMÜŞTÜ. ÖLÇÜLDÜ (once.json, B2_07; taban 9071a64, 3 kN
        # N2O/HTPB): fiziksel N·π·D·L / yayımlanan S_b oranı N=1'de 1,0000 ·
        # N=2'de 2,0000 · N=4'te 4,0000 · N=7'de 7,0000 — yani sapma tam N
        # katıydı ve M_b = ṁ_f/(ρ·a·S_b) aynı çarpanla şişiyordu
        # (N=7: 0,00030951 yerine 0,00236076, 7,00 kat).
        # R_crit'in KENDİSİ etkilenmez (S_b hem kazançta hem sönümde
        # sadeleşir), ama bloğun kullanıcıyı çağırdığı VARSAYIM DENETİMİ
        # (mach_basis: "M_N is published so that assumption can be checked
        # against this motor") tam da bu sayılarla yapılıyor.
        n_port_akustik = float(alanlar['port_count'])
        s_b = n_port_akustik * np.pi \
            * float(alanlar['port_diameter_initial']) \
            * float(alanlar['grain_length'])
        if self.port_grain is not None:
            s_b = self._burning_surface_m2()
        if not (a_ses > 0 and rho_c > 0 and s_c > 0 and s_b > 0):
            return {
                'status': 'NOT_MODELLED',
                'missing_inputs': ['chamber gas state'],
                '_basis': basis,
                'reason': ('the chamber gas state produced a non-physical '
                           'density or cavity area, so no damping budget is '
                           'formed'),
            }
        mach_n = float(alanlar['mdot_total']) / (rho_c * a_ses * s_c)
        mach_b = float(alanlar['mdot_f']) / (rho_c * a_ses * s_b)

        try:
            lule = nozzle_damping_quasi_steady(a_ses, l_kamara, gamma, mach_n)
            butce = damping_budget([lule])
        except ValueError as exc:
            return {
                'status': 'NOT_MODELLED',
                'missing_inputs': [],
                '_basis': basis,
                'reason': (f'the damping core rejected this chamber state: '
                           f'{exc}'),
            }

        z1 = float(basic_results.get('pre_chamber_length') or 0.0)
        z2 = z1 + float(alanlar['grain_length'])
        boyuna = self._pure_longitudinal_modes(akustik)
        boyuna_etiketleri = {mod.get('label') for mod in boyuna}
        satirlar = []
        atlanan = []
        esik_beyanlari = {}
        for mod in boyuna:
            q = int((mod.get('indices') or {}).get('longitudinal_q') or 0)
            psi2 = self._mode_shape_mean_square(q, l_kamara, z1, z2)
            if psi2 is None:
                atlanan.append({
                    'label': mod.get('label'),
                    'reason': ('the mean square of the mode shape over the '
                               'fuel port window is not a usable average for '
                               'this mode (non-positive or non-finite), so no '
                               'threshold is published for it'),
                })
                continue
            try:
                kazanc = response_gain_uniform_chamber(
                    a_ses, l_kamara, s_b, s_c, mach_b, gamma,
                    mode_shape_mean_square=psi2)
                satir = critical_response_real(butce['total_damping_1_s'],
                                               kazanc['gain_1_s'])
            except ValueError as exc:
                atlanan.append({'label': mod.get('label'),
                                'reason': f'the response core refused: {exc}'})
                continue
            # Uzun beyan metinleri blok düzeyinde TEK KEZ taşınır (satır
            # başına tekrarlanmaz): aynı cümle mod sayısı kadar kopyalanırsa
            # yanıt şişer ve tek kaynak ilkesi bozulur. Metin KAYBOLMAZ —
            # çekirdeğin sözlüğü olduğu gibi bloğa taşınır.
            esik_beyanlari.update(satir.pop('not_modelled', None) or {})
            satir.pop('interpretation_basis', None)
            satir['label'] = mod.get('label')
            satir['frequency_hz'] = float(mod.get('frequency_hz'))
            satir['mode_shape_mean_square'] = psi2
            satir['damping'] = dict(butce['terms'])
            satirlar.append(satir)

        if not satirlar:
            # Tek bir eşik satırı bile kurulamadıysa blok SAYI TAŞIMAZ:
            # "NOT_MODELLED ama sayılar var" hâli tutarsızdır.
            return {
                'status': 'NOT_MODELLED',
                'missing_inputs': [],
                '_basis': basis,
                'reason': ('no longitudinal mode produced a usable threshold '
                           f'on this run: {atlanan}'),
            }
        blok = {
            'status': 'modelled',
            '_basis': basis,
            'model': 'nozzle_damping_budget_inverted_to_critical_response',
            'interpretation': 'threshold_not_verdict',
            'interpretation_basis': (
                'R_crit is the response the combustion WOULD have to deliver '
                'for the mode to be neutral — a comparison yardstick, never a '
                'stability verdict. No verdict key exists anywhere on this '
                'path (structurally enforced by '
                'hrma.stability.forbid_verdict_key).'),
            'sound_speed_m_s': a_ses,
            'chamber_gas_density_kg_m3': float(rho_c),
            'acoustic_cavity_area_m2': float(s_c),
            'burning_surface_area_m2': float(s_b),
            'mean_flow_mach_M_N': float(mach_n),
            'surface_mach_M_b': float(mach_b),
            'mach_basis': (
                'M_N = mdot_total/(rho_c*a*S_c) and M_b = mdot_fuel/'
                '(rho_c*a*S_b) are mass-flux ratios, which is exactly how '
                'Culick & Yang define them (their M_N = M_b*S_b/S_c). S_c is '
                'the cross-section of the SAME idealised cylinder the mode '
                'table uses (chamber inner diameter), because the mode-shape '
                'normalisation E_n^2 = S_c*L/2 must match the published '
                'modes; the real gas cross-section is the fuel port, which is '
                'smaller. That idealisation cancels out of R_crit (it divides '
                'both the damping and the gain) but it does NOT cancel out of '
                'the individual alpha and gain values printed here. The '
                'quasi-steady short-nozzle limit assumes a small mean-flow '
                'Mach number; M_N is published so that assumption can be '
                'checked against this motor.'),
            'burning_surface_basis': ((
                'S_b = port_count * pi * initial port diameter * grain '
                'length, the fuel port wall at the design instant summed '
                'over ALL ports of the grain (the same N * pi * D * L the '
                'grain solver integrates for the instantaneous fuel mass '
                f'flow; this run uses port_count = {int(n_port_akustik)}). '
                if self.port_grain is None else
                'S_b = burning perimeter of the selected port layout * grain '
                'length at the design instant '
                '(grain_design.port_layout.burning_area_initial_m2). ')
                + 'Only the FUEL mass flow is injected through it (mdot_f), '
                'so the driving gain uses mdot_f while the nozzle damping '
                'uses the total mdot.'),
            'mode_shape_basis': (
                'The pressure-coupled gain integrates the mode shape over the '
                'BURNING surface. The fuel port does not span the whole '
                'acoustic cavity (pre- and post-combustion chambers are gas '
                'only), so <psi^2> is the exact mean of cos^2(q*pi*z/L) over '
                'the published port window [pre_chamber_length, '
                'pre_chamber_length + grain_length] rather than the '
                'full-length value 1/2. It is mode dependent, so R_crit is '
                'too.'),
            'damping': {
                'terms': dict(butce['terms']),
                'total_damping_1_s': butce['total_damping_1_s'],
                'total_loss_1_s': butce['total_loss_1_s'],
                'sign_convention': butce['sign_convention'],
                'bias_basis': butce['bias_basis'],
                'nozzle_term': {
                    'damping_1_s': lule['damping_1_s'],
                    'admittance_real': lule['admittance_real'],
                    'basis': lule['basis'],
                },
                'not_modelled': dict(DAMPING_NOT_MODELLED),
            },
            'modes': satirlar,
            'modes_not_evaluated': atlanan,
            'transverse_modes_not_evaluated': [
                mod.get('label') for mod in (akustik.get('modes') or [])
                if mod.get('label') not in boyuna_etiketleri],
            'transverse_modes_basis': (
                'Only pure longitudinal modes carry a threshold: both closed '
                'forms bound here (nozzle admittance integral and the '
                'burning-surface gain) are derived for psi = cos(q*pi*z/L). '
                'For tangential/radial modes neither the nozzle integral nor '
                'the mean square over the burning surface holds, and no '
                'number is published for them.'),
            'not_modelled': esik_beyanlari,
        }
        return forbid_verdict_key(
            blok, 'hybrid combustion_stability.acoustic_response_threshold')

    def _feed_line_inertance_inputs(self, basic_results):
        """Besleme hattı ataleti girdileri — sıvıdaki KARAR 5'in hibrit ikizi.

        Hat uzunluğu ve iç çapı ÇÖZÜLMEZ; kullanıcı ikisini de verirse chug
        çevrimi ikinci mertebe (ataletli) forma geçer, vermezse ataletsiz
        koşar ve bunu beyan eder. Hiçbir yerleşim varsayımı buraya
        KOPYALANMAZ — uydurma varsayılan yasağı.

        Sıvıdan İKİ bilinçli fark:
          * debi TOPLAM değil OKSİTLEYİCİ debisidir — hibritte hattan yalnız
            oksitleyici akar, yakıt katıdır ve grenden gelir;
          * feed_line_area_m2 kanalı AÇILMAZ (sıvıda API kanalı olarak var);
            kesit iç çaptan dairesel kesitle türetilir.

        Returns:
            (tau_f_s veya None, beyan sözlüğü veya None)
        """
        length = self.feed_line_length_m
        d_mm = self.feed_line_inner_diameter_mm
        if length is None or d_mm is None:
            return None, None
        area = np.pi * (float(d_mm) / 1000.0) ** 2 / 4.0
        mdot_ox = basic_results.get('mdot_ox')
        inj = basic_results.get('injector_design') or {}
        dp_bar = inj.get('injection_pressure_drop_bar')
        try:
            dp_bar = float(dp_bar)
        except (TypeError, ValueError):
            dp_bar = None
        if not (mdot_ox and np.isfinite(mdot_ox) and mdot_ox > 0) or \
                not (dp_bar and np.isfinite(dp_bar) and dp_bar > 0):
            return None, None
        from hrma.stability.chug import feed_inertance_time_constant
        tau_f = feed_inertance_time_constant(
            line_length_m=float(length), line_area_m2=float(area),
            mass_flow_kg_s=float(mdot_ox), dp_injector_Pa=dp_bar * 1e5)
        return tau_f, {
            'line_length_m': float(length),
            'line_inner_diameter_mm': float(d_mm),
            'line_area_m2': float(area),
            'mass_flow_kg_s': float(mdot_ox),
            'dp_injector_Pa': dp_bar * 1e5,
            '_basis': (
                'Feed line length and inner diameter supplied by the caller '
                '(published hybrid input names feed_line_length_m / '
                'feed_line_inner_diameter_mm; no layout default exists). The '
                'flow area is the circular section of that diameter. The '
                'mass flow is the OXIDIZER flow of this run — in a hybrid '
                'only the oxidizer travels through a feed line, the fuel is '
                'solid — and the pressure drop is the injector circuit drop '
                'of the SAME run, consistent with the ratio J the chug '
                'report uses.'),
        }

    def _chamber_gas_density(self, basic_results):
        """Oda gazı yoğunluğu ρ = P_c/(R·T_c) [kg/m³] — TEK tanım noktası.

        İdeal gaz, denge özellikleriyle: R = R_evrensel/MW. Yayımlanmış üç
        alandan (chamber_pressure [bar], chamber_temperature [K],
        molecular_weight [g/mol]) okunur; biri eksik/geçersizse SAYI
        UYDURULMAZ, None döner ve çağıran beyanına düşer.

        Bu fonksiyon v2.6.27 parti 31'de ``_oxidizer_atomisation_time``
        içinden ÇIKARILDI: kalış süresi çaprazı aynı yoğunluğu istiyordu ve
        formülün ikinci bir kopyası iki alanı sessizce ayrıştırabilirdi.
        """
        mw = basic_results.get('molecular_weight')
        t_c = basic_results.get('chamber_temperature')
        p_c = basic_results.get('chamber_pressure')
        try:
            rho_gas = (float(p_c) * PA_PER_BAR
                       / ((R_UNIVERSAL / float(mw)) * float(t_c)))
        except (TypeError, ValueError, ZeroDivisionError):
            return None
        if not (rho_gas and np.isfinite(rho_gas) and rho_gas > 0):
            return None
        return float(rho_gas)

    def _tau_c_residual_terms(self, basic_results, tau_c, residence_s):
        """τ_c ↔ kalış süresi oranının ADLI çarpanları — ya tam sözlük ya None.

        ÖH D37 A2 hibrit · F-09 (= OH-D31-09). Cebir (Lean:
        ``formal/LeanLab/HRMAInjector.lean`` ``tauC_ratio_factorises``):
        ṁ = C_D·Pc·A_t/c*, ρ = Pc/(R·T), τ_c = L*/(c*·Γ²), L* = V/A_t ⇒

            (ρ·V/ṁ) / τ_c = (1/C_D) · (c*·Γ)² / (R·T)

        Terim 1 boğaz debi katsayısı (``THROAT_DISCHARGE_COEFFICIENT``,
        boğazı kuran AYNI sabit); terim 2 R·T özdeşliğinin tüketicide
        kırılması — ρ_gaz ``_chamber_gas_density`` ile (R_u/MW)·T_c'den,
        τ_c ise c*'tan kurulur. İkisinin çarpımı ``explained_ratio``;
        ``unexplained_pct`` geriye kalandır ve SIFIRKEN DE yayımlanır
        (kapanış: explained·(1 + unexplained/100) = ratio, Lean
        ``residual_decomposition_closes``). Anahtar kümesi ve künye sıvı
        motorunkiyle AYNI (``TAU_C_RESIDUAL_DECOMPOSITION_BASIS`` tek tanım);
        girdi eksikse None (alan konmaz, oran yine yayımlanır).

        ÖLÇÜLDÜ (once K3): oran 1,028589 = 1,020408 (1/C_D) × 1,008017
        (R·T kırığı); C_D terimi olmadan %2,04 açıklanamaz kalırdı.
        """
        try:
            from hrma.stability.chamber import rt_from_cstar
            from hrma.engines.liquid_rocket_engine import (
                TAU_C_RESIDUAL_DECOMPOSITION_BASIS,
            )
            _cd = float(THROAT_DISCHARGE_COEFFICIENT)
            _rt_cstar = float(rt_from_cstar(float(tau_c['c_star_m_s']),
                                            float(tau_c['gamma'])))
            _rt_direct = float(
                (R_UNIVERSAL / float(basic_results['molecular_weight']))
                * float(basic_results['chamber_temperature']))
            _oran = float(residence_s) / float(tau_c['tau_c_s'])
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            return None
        if not (_cd > 0 and _rt_direct > 0 and _rt_cstar > 0
                and np.isfinite(_oran)):
            return None
        _cd_terim = 1.0 / _cd
        _rt_terim = _rt_cstar / _rt_direct
        _aciklanan = _cd_terim * _rt_terim
        return {
            'discharge_coefficient_term': _cd_terim,
            'throat_discharge_coefficient': _cd,
            'rt_identity_term': _rt_terim,
            'rt_from_cstar_m2_s2': _rt_cstar,
            'rt_from_cea_m2_s2': _rt_direct,
            'rt_identity_break_pct': (_rt_direct - _rt_cstar) / _rt_cstar
            * 100.0,
            'explained_ratio': _aciklanan,
            'unexplained_pct': (_oran - _aciklanan) / _aciklanan * 100.0,
            '_basis': TAU_C_RESIDUAL_DECOMPOSITION_BASIS,
        }

    def _chamber_residence_time(self, basic_results):
        """Kalış süresi τ = ρ_gaz·V_c/ṁ [s] — τ_c'nin İKİNCİ yolu.

        Hacim GERÇEKLEŞEN serbest hacimdir (``chamber_volume_actual_m3``,
        yani L*_achieved'in hesaplandığı hacim) — tasarım hedefi V_c değil;
        aksi hâlde çapraz kendi kendini doğrulayan bir özdeşliğe dönerdi.
        Debi TOPLAM debidir (ox + gerileme kaynaklı yakıt): odayı dolduran
        kütle akışı odur.

        Girdilerden biri yoksa None döner (uydurma sayı yasağı).
        """
        rho_gas = self._chamber_gas_density(basic_results)
        v_c = basic_results.get('chamber_volume_actual_m3')
        mdot = basic_results.get('mdot_total')
        if rho_gas is None:
            return None
        try:
            v_c = float(v_c)
            mdot = float(mdot)
        except (TypeError, ValueError):
            return None
        if not (np.isfinite(v_c) and v_c > 0 and np.isfinite(mdot)
                and mdot > 0):
            return None
        return float(v_c * rho_gas / mdot)

    def _oxidizer_atomisation_time(self, basic_results):
        """(t_atomizasyon [s] | None, gerekçe) — sıvıdaki ikincil parçalanma ikizi.

        Duyarlı zaman gecikmesi τ için hibrit çözümünde MEVCUT olan zaman
        ölçeği, enjektör devre çözümünün kendi jetinden türeyen ikincil
        (aerodinamik) parçalanma süresidir:

            t_b = T*·d_jet/v_jet·√(ρ_sıvı/ρ_gaz)

        Sıvı motordaki ``_atomisation_time`` ile AYNI bağıntı ve AYNI sabit
        (T* = DROPLET_BREAKUP_TIME_CONST, Pilch & Erdman 1987; Nicholls
        1972) — sabit oradan İTHAL edilir, ikinci bir kopya yazılmaz.
        Jet çapı/hızı enjektör tasarım modelinin KENDİ çözümünden gelir;
        çözüm yoksa süre uydurulmaz, None döner ve çağıran NOT_EVALUATED
        beyanına düşer.
        """
        inj = basic_results.get('injector_design') or {}
        d_jet_mm = inj.get('orifice_diameter_mm')
        v_jet = inj.get('injection_velocity_m_s')
        if not d_jet_mm or not v_jet:
            return None, ('not_modelled: the injector circuit did not solve '
                          'a jet diameter/velocity on this run, so the '
                          'atomisation time scale is not resolved')
        rho_l = getattr(self, '_inj_rho_ox', None)
        if not (rho_l and np.isfinite(rho_l) and rho_l > 0):
            return None, 'not_modelled: liquid oxidizer density unavailable'
        rho_gas = self._chamber_gas_density(basic_results)
        if rho_gas is None:
            return None, ('not_modelled: the chamber gas state (P_c, T_c, '
                          'MW) did not produce a usable gas density')
        from hrma.engines.liquid_rocket_engine import (
            DROPLET_BREAKUP_TIME_CONST,
        )
        t_b = (DROPLET_BREAKUP_TIME_CONST * (float(d_jet_mm) * 1e-3)
               / float(v_jet) * np.sqrt(float(rho_l) / rho_gas))
        return float(t_b), (
            f'secondary (aerodynamic) breakup time t = T*·d_jet/v_jet·'
            f'sqrt(rho_l/rho_gas) with T* = {DROPLET_BREAKUP_TIME_CONST:g} '
            f'(Pilch & Erdman 1987; Nicholls 1972 — the same constant the '
            f'liquid engine imports, not a second copy); d_jet = '
            f'{float(d_jet_mm):.3f} mm and v_jet = {float(v_jet):.1f} m/s '
            f'come from the injector circuit solution of THIS run, the '
            f'liquid density is the oxidizer injection density and the gas '
            f'density is P_c/(R*T_c) of the same run')

    def _chug_tau_candidates(self, basic_results):
        """({ad: τ [s]}, arama kaydı) — çevrime verilecek İKİNCİ zaman ölçeği.

        ÖH D33-2 · **OH-D32-07** (defter P6B4-03 / OH-D31-08 hibrit ayağı).
        Sıvı motorda çevrim, aynı yanıtta yayımlanan İKİNCİ karışım zaman
        ölçeğini (``injection_system.mixing_residence_time``) aday olarak
        alır ve ``tau_choice_sensitivity`` bloğunu üretir. Hibrit ayağında
        ``assess_chug`` ``alternative_taus`` HİÇ almıyordu ve blok sessizce
        yok oluyordu: tüketici, alanın yokluğunu "ölçüldü, duyarsız" diye
        okuyabiliyordu.

        ÖLÇÜLDÜ (``docs/scofield/raw/OH/D33-2/motorlar/a1/once.json``,
        OH-D32-07; 1 kN / 20 bar HTPB-N2O): yanıtın TAMAMINDA
        ``tau_choice_sensitivity`` **0** kez, ``mixing_residence_time``
        **0** kez geçiyor. Yani hibrit enjektör bloğu bugün ikinci bir
        karışma zaman ölçeği YAYIMLAMIYOR.

        Bu yüzden burada ikinci bir ölçek ÜRETİLMEZ (sayı uydurma yasağı);
        aranan kaynaklar tek tek yoklanır ve her REDDİN gerekçesi kayda
        geçer. Çağıran, geçerli aday çıkmadıysa bunu ADIYLA yayımlar —
        alanın yokluğu sessiz kalmaz.

        Aday OLMAYANLAR da bilerek kayda geçer:

        * ``combustion_stability.lfi.boundary_layer_delay_s`` — hibrit LFI'nin
          yakıt buharlaşma ısıl gecikmesi. AYRI bir mekanizmadır
          (``mechanism_scope``: bu çevrim oksitleyici besleme hattı +
          enjektör üzerinden kapanır, LFI yakıt sınır tabakası üzerinden);
          onu bu çevrime τ adayı yapmak iki mekanizmayı ÇİFT SAYMAK olurdu.
        * ``chug_loop.tau_c_vs_residence_time.residence_time_s`` — odanın
          kalış süresi. O, τ_c'nin İKİNCİ YOLUDUR (ρ·V_c/ṁ), yanma
          gecikmesi değil; τ adayı yapmak τ ile τ_c'yi aynı büyüklüğe
          indirir.
        """
        adaylar = {}
        arama = []
        inj = basic_results.get('injector_design') or {}
        ms = inj.get('mixing_residence_time')
        saniye = None
        if ms is not None:
            try:
                saniye = float(ms) / 1000.0     # ms -> s (blok ms yayımlar)
            except (TypeError, ValueError):
                saniye = None
            if saniye is not None and not (np.isfinite(saniye)
                                           and saniye > 0.0):
                saniye = None
        if saniye is not None:
            adaylar['mixing_residence_time'] = saniye
            arama.append(
                'injector_design.mixing_residence_time: accepted as a '
                'candidate (read from the injector block of THIS run, not '
                'recomputed here)')
        else:
            arama.append(
                'injector_design.mixing_residence_time: NOT published by the '
                'hybrid injector block on this run, so there is no second '
                'mixing time scale to compare against; none is assumed')
        arama.append(
            'combustion_stability.lfi.boundary_layer_delay_s: deliberately '
            'NOT a candidate - it belongs to the fuel-vaporisation LFI '
            'mechanism, which this loop explicitly does not cover '
            '(mechanism_scope); using it here would double count two '
            'separate mechanisms')
        arama.append(
            'chug_loop.tau_c_vs_residence_time.residence_time_s: '
            'deliberately NOT a candidate - it is the SECOND ROUTE to the '
            'chamber time constant tau_c (rho*V_c/mdot), not a combustion '
            'delay')
        return adaylar, arama

    def _chug_loop_block(self, basic_results):
        """Gerçek chug çevrimi (hrma.stability.chug) + oran kuralıyla İLİŞKİ.

        Sıvı motordaki ``_chug_loop_block`` deseninin hibrit ikizi. Oran
        kuralı (ΔP/Pc eşiği, acoustic_modes.stability_report.chug — TEK
        KAYNAK, burada tekrarlanmaz) yalnız enjektör kazancına bakar;
        gecikmeyi (τ) ve kamara zaman sabitini (τ_c) HİÇ görmez. Çevrim
        üçünü birden kullanır. İkisi çeliştiğinde HRMA birini diğerine
        EZDİRMEZ: ikisi de yayımlanır ve ilişki ``rule_vs_loop`` alanında
        ölçülür.

        J değeri oran kuralının KENDİ ölçtüğü orandır (aynı sözlükten
        okunur): kural ile çevrim aynı büyüklüğe iki ayrı sayı veremez.
        """
        rule = ((basic_results.get('acoustic_modes') or {})
                .get('stability_report') or {}).get('chug') or {}
        missing = []
        dp_pc = rule.get('injector_dp_ratio') if rule.get('evaluated') else None
        if not (dp_pc and np.isfinite(dp_pc) and dp_pc > 0):
            dp_pc = None
            missing.append('injector_dp_over_pc (J = dP_inj/Pc, from '
                           'acoustic_modes.stability_report.chug)')
        tau, tau_basis = self._oxidizer_atomisation_time(basic_results)
        if tau is None:
            missing.append(f'sensitive time lag tau ({tau_basis})')
        l_star = basic_results.get('l_star_achieved')
        if not (l_star and np.isfinite(l_star) and l_star > 0):
            missing.append('l_star_achieved')
            l_star = None
        c_star = basic_results.get('c_star')
        if not (c_star and np.isfinite(c_star) and c_star > 0):
            missing.append('c_star_m_s')
            c_star = None
        gamma = basic_results.get('gamma')
        if not (gamma and np.isfinite(gamma) and 1.0 < gamma < 2.0):
            missing.append('gamma')
            gamma = None
        if missing:
            return {
                'status': 'NOT_EVALUATED',
                'missing_inputs': missing,
                '_basis': (
                    'The oxidizer feed-coupled chug loop needs J, the '
                    'sensitive time lag tau, L* and c*. One or more were not '
                    'solved on this run, so no loop result is published.'),
            }

        from hrma.stability.chamber import chamber_time_constant
        from hrma.stability.chug import assess_chug

        try:
            tau_c = chamber_time_constant(l_star_m=float(l_star),
                                          c_star_m_s=float(c_star),
                                          gamma=float(gamma))
            tau_f, feed_echo = self._feed_line_inertance_inputs(basic_results)
            # ÖH D33-2 · OH-D32-07 — SEÇİMİN BEDELİ HİBRİTTE DE ÖLÇÜLÜR.
            # Sıvı ayağındaki desenin ikizi: yanıtta MEVCUT olan ikinci
            # zaman ölçeği çevrime ADAY olarak verilir; çekirdek her adayı
            # AYNI çevrimle fiilen koşar. Fail-closed: aday çözülemezse
            # liste boş kalır, alan HİÇ konmaz ve yokluğun gerekçesi
            # aşağıda ADIYLA yayımlanır (uydurma aday yok).
            aday_taular, aday_arama = self._chug_tau_candidates(basic_results)
            loop = assess_chug(dp_ratio_j=float(dp_pc), tau_s=tau,
                               tau_c_s=tau_c['tau_c_s'], tau_f_s=tau_f,
                               feed_line=feed_echo,
                               alternative_taus=(aday_taular or None))
        except Exception as exc:
            return {
                'status': 'NOT_EVALUATED',
                'reason': f'the chug loop rejected the inputs: {exc}',
                '_basis': ('No number is published when the core refuses an '
                           'input.'),
            }

        loop = dict(loop)
        loop['status'] = 'modelled'
        # ÖH D33-2 · OH-D32-07 — ALANIN YOKLUĞU SESSİZ KALMAZ.
        # ``tau_choice_sensitivity`` yalnız GEÇERLİ bir alternatif aday
        # varken konur. Yokluğunda tüketici bunu "ölçüldü, duyarsız" diye
        # okuyamamalı: hangi kaynakların yoklandığı ve her REDDİN gerekçesi
        # yayımlanır. "Ölçülmedi" ile "duyarsız" aynı şey değildir
        # (aynı doktrin: chug.frequency_span_not_resolved_reason).
        if 'tau_choice_sensitivity' not in loop:
            loop['tau_choice_not_measured'] = {
                'reason': (
                    'The tau-choice sensitivity block is NOT published: this '
                    'run resolved no SECOND time scale that belongs to this '
                    'mechanism, so there was nothing to run the loop '
                    'against. This is "not measured", NOT "measured and '
                    'insensitive" - the single published tau_s carries its '
                    'full uncertainty into verdict, frequency_hz and '
                    'growth_rate_1_s.'),
                'candidate_sources_examined': aday_arama,
                'liquid_engine_cross_reference': (
                    'The liquid engine publishes tau_choice_sensitivity '
                    'because its injector block publishes a second scale '
                    '(mixing_residence_time); the hybrid injector block does '
                    'not. The two responses differ because the INPUTS '
                    'differ, not because the hybrid verdict is better '
                    'determined.'),
            }
        loop['chamber_time_constant'] = tau_c
        loop['tau_c_source'] = (
            'tau_c = L*/(c* Gamma^2) with the ACHIEVED L* of this run '
            '(l_star_achieved = actual free chamber volume / throat area, '
            'the volume the lumped chamber balance actually fills), the '
            'delivered c* and the equilibrium gamma of the same run.')
        loop['tau_source'] = (
            'atomisation (secondary breakup) time of this run\'s OXIDIZER '
            'injector solution, used as the sensitive time lag; its own '
            'uncertainty propagates DIRECTLY into the verdict. This is a '
            'CONSERVATIVE choice with a known direction: the sensitive lag '
            'is only the pressure-sensitive part of the total delay, while '
            'the breakup time is the full time scale, so substituting it '
            'can only move the verdict toward "unstable", never away from '
            'it (Crocco & Cheng, AGARDograph 8, 1956). ' + tau_basis)
        # --- τ_c'nin İKİNCİ yolu: bu koşunun kendi kalış süresi -------------
        # Sıvı ayağındaki çaprazın hibrit İKİZİ (v2.6.27 parti 31). Alan
        # biçimi ORTAK yardımcıdan gelir (tau_c_vs_residence_time_field) —
        # ikinci bir sözlük tanımı yazılmaz; motora ÖZGÜ olan yalnız kalıntı
        # gerekçesidir. Girdi eksikse alan HİÇ konmaz.
        residence_s = self._chamber_residence_time(basic_results)
        if residence_s is not None:
            from hrma.engines.liquid_rocket_engine import (
                tau_c_vs_residence_time_field,
            )
            # ÖH D37 A2 hibrit · F-09 (= OH-D31-09): kalıntı iki adlı terime
            # AYRIŞTIRILIR (sıvı ayağının ikizi); terimler çözülemezse alan
            # HİÇ konmaz (uydurma yok), oran yine yayımlanır.
            loop['tau_c_vs_residence_time'] = tau_c_vs_residence_time_field(
                tau_c['tau_c_s'], residence_s, HYBRID_TAU_C_RESIDUAL,
                residual_terms=self._tau_c_residual_terms(
                    basic_results, tau_c, residence_s))
        # --- LFI ile ÇİFT SAYIM YOK beyanı (mekanizma kapsamı) -------------
        loop['mechanism_scope'] = (
            'oxidizer feed-coupled chug; the fuel-vaporisation LFI '
            'mechanism is assessed separately in combustion_stability.lfi')
        loop['mechanism_scope_basis'] = (
            'Two DIFFERENT low-frequency mechanisms are published side by '
            'side and neither includes the other: this loop closes through '
            'the oxidizer feed line and injector (delta_mdot_ox responding '
            'to delta_Pc through the orifice gain 1/(2J)), while the hybrid '
            'LFI of Karabeyoglu et al. closes through the thermal lag of '
            'fuel vaporisation in the port boundary layer and involves no '
            'feed-line quantity. Both verdicts are scope-labelled so '
            'neither can be read as covering the other mechanism.')
        # --- oran kuralı ile çevrimin İLİŞKİSİ (ölçülür, varsayılmaz) ------
        rule_status = rule.get('status')
        rule_says_safe = rule_status in ('OK', 'MARGINAL')
        loop_says_stable = loop.get('verdict') == 'stable'
        loop['rule_vs_loop'] = {
            'ratio_rule_status': rule_status,
            'ratio_rule_source': 'acoustic_modes.stability_report.chug '
                                 '(single source; not repeated here)',
            'loop_verdict': loop.get('verdict'),
            'agreement': ('agree' if rule_says_safe == loop_says_stable
                          else 'disagree'),
            'interpretation': (
                'The classical ratio rule tests ONLY the injector gain '
                'J = dP_inj/Pc; it is blind to the sensitive time lag tau '
                'and to the chamber time constant tau_c, so it cannot '
                'distinguish a fast-burning large chamber from a '
                'slow-burning small one. The loop uses all three. Where the '
                'two disagree, HRMA publishes BOTH and lets neither '
                'override the other: the loop is the model with more '
                'physics, but its verdict is only as good as tau (an '
                'atomisation correlation, not a measurement), while the '
                'rule is an engineering rule of thumb with decades of '
                'practice behind it and no explicit validity envelope.'),
        }
        return loop

    def _combustion_stability_block(self, basic_results):
        """Yanma kararlılığı bloğu (F2b-1 hibrit ayağı) — üç yol, tek çekirdek.

        Ayaklar birbirinden YAPISAL olarak farklıdır ve bu ayrım tasarım
        belgesi §3.0'ın kendisidir:

          * ``lfi`` — çevrimin KAPANDIĞI yer: gecikme de kazanç da çözücünün
            kendi büyüklüklerinden gelir, bu yüzden burada HÜKÜM verilir
            (kapsam etiketiyle, çekirdekten olduğu gibi taşınarak).
          * ``chug_loop`` — çevrimin KAPANDIĞI ikinci yer (v2.6.27, sıvı
            ayağının ikizi): oksitleyici besleme kuplajı; hüküm kapsam
            etiketlidir ve LFI'den AYRI bir mekanizmayı bağlar
            (``mechanism_scope`` beyanı çift sayımı reddeder).
          * ``acoustic_response_threshold`` — çevrimin kapanMADIĞI yer: yanma
            tepki fonksiyonu ölçülür, HRMA'da yok. Bu yolda yalnız EŞİK
            vardır ve 'verdict' anahtarı yapısal olarak yasaktır.

        CHUG ÇEVRİMİ BAĞLANDI (v2.6.27, sıvı ayağının ikizi): klasik
        enjektör basınç düşümü oranı marjı ``acoustic_modes.
        stability_report.chug`` içinde kalır ve TEK KAYNAK odur; buradaki
        ``chug_loop`` o oranı AYNI sözlükten okuyarak konsantre-parametreli
        çevrimi (τ, τ_c, J birlikte — hrma.stability.chug) kurar. Aynı
        büyüklük iki blokta iki ayrı tanımla yayımlanmaz; kural ile
        çevrimin ilişkisi ``chug_loop.rule_vs_loop`` alanında ölçülür.
        """
        from hrma.stability import STABILITY_NOT_MODELLED

        return {
            'model': 'hrma.stability F2b hybrid binding',
            '_basis': (
                'Combustion stability binding of the hrma/stability core to '
                'the hybrid solver. The mode table itself is NOT reproduced '
                'here: it stays in the acoustic_modes block and is read from '
                'there. Two paths with different epistemic status are '
                'published side by side: a VERDICT where the feedback loop '
                'closes from solver quantities (hybrid LFI and the oxidizer '
                'feed-coupled chug loop) and a THRESHOLD where it does not '
                '(acoustic critical response). The classical chug RATIO RULE '
                'is not repeated here; it stays in '
                'acoustic_modes.stability_report.chug (single source) and '
                'chug_loop reads its ratio from that very dictionary — the '
                'relation between rule and loop is measured in '
                'chug_loop.rule_vs_loop.'),
            'operating_point': 'design_instant_t0',
            'operating_point_basis': (
                'Both paths are evaluated at the design instant (t = 0): the '
                'initial oxidizer flux with the initial O/F, the ignition '
                'chamber geometry and the design chamber pressure. The port '
                'grows during the burn, so both the LFI frequency and the '
                'damping budget move with it; no time history is claimed.'),
            'lfi': self._hybrid_lfi_block(basic_results),
            'acoustic_response_threshold':
                self._acoustic_response_threshold_block(basic_results),
            # Oksitleyici besleme kuplajlı chug çevrimi (sıvı ayağının
            # ikizi). Oran KURALI burada tekrarlanmaz — çevrim, kuralın
            # kendi ölçtüğü J'yi acoustic_modes.stability_report.chug
            # sözlüğünden okur ve ilişkiyi rule_vs_loop ile ölçer.
            'chug_loop': self._chug_loop_block(basic_results),
            'not_modelled': {
                ad: STABILITY_NOT_MODELLED[ad] for ad in (
                    'detailed_flame_dynamics', 'vortex_shedding', 'pogo',
                    'injection_coupled_hf', 'three_dimensional_acoustics',
                    'damping_devices')
            },
            'not_modelled_basis': (
                'Scope-level declarations carried verbatim from '
                'hrma.stability.STABILITY_NOT_MODELLED. Limits that belong to '
                'a single mechanism (oscillation amplitude, nonlinear '
                'triggering, the missing response measurement, the damping '
                'terms that are not in the budget) are declared INSIDE the '
                'sub-block they belong to and are not repeated here.'),
        }

    def _nozzle_flow_block(self, basic_results):
        """Yarı-1B lüle iç akışı + ayrılma denetimi (hrma.flow).

        hrma/flow/quasi1d.py (rejim sınıflandırması, izantropik dallar, lüle
        içi normal şok konumu — Anderson 3. baskı Böl. 3/5) ve
        hrma/flow/separation.py (Summerfield / Schmucker / Kalt-Badal
        ayrılma kriterleri) motor zincirine HİÇ bağlı değildi: paket
        docstring'i bunu "bağlama sonraki dalganın işidir" diye yazıyordu.

        GİRDİLER — hepsi bu koşunun gerçek çözümünden:
          * alan profili: ekrandaki 2B kesitin, 3B sahnenin ve STL/STEP
            çıktısının kullandığı AYNI örnekleyiciden
            (nozzle_design.sample_nozzle_inner_contour) A(x) = pi*r(x)^2,
          * P0/T0: kamara basıncı ve denge kamara sıcaklığı,
          * gamma ve R: yanma dengesinin kamara kaydından (R = R_u/MW) —
            akustik blokla AYNI çift, iki blok aynı gaz için iki farklı
            özellik kullanamaz,
          * geri basınç: tasarım ortam basıncı.

        Kütle debisi çapraz denetimi yayımlanır: yarı-1B boğulmuş debi ile
        çözücünün ṁ_toplam'ı AYNI olmak zorunda değildir (biri kalorik
        mükemmel gaz, diğeri denge c* + c* verimi) ve fark GİZLENMEZ.
        """
        basis = (
            'quasi-one-dimensional compressible nozzle flow (hrma/flow/'
            'quasi1d.py: isentropic area-Mach solution with back-pressure '
            'regime classification and in-nozzle normal-shock location, '
            'Anderson "Modern Compressible Flow" 3rd ed. Ch. 3 and 5) plus '
            'the boundary-layer separation screen (hrma/flow/separation.py: '
            'Summerfield / Schmucker / Kalt-Badal criteria with declared '
            'validity bands). The area profile A(x) = pi*r(x)^2 is sampled '
            'from the SAME inner-contour sampler the 2D section, the 3D '
            'scene and the STL/STEP exports consume, so the flow solution '
            'and the drawn hardware cannot diverge. P0/T0 are the chamber '
            'pressure and equilibrium chamber temperature of this run; gamma '
            'and R = R_u/MW come from the combustion chamber record (the '
            'same pair the acoustic block uses); the back pressure is the '
            'design ambient pressure.')

        gamma = basic_results.get('gamma')
        mw = basic_results.get('molecular_weight')
        t_c = basic_results.get('chamber_temperature')
        eksik = []
        if not (gamma and 1.0 < float(gamma) < 2.0):
            eksik.append('chamber gamma')
        if not (mw and float(mw) > 0):
            eksik.append('chamber molecular_weight (needed for R = R_u/MW)')
        if not (t_c and float(t_c) > 0):
            eksik.append('chamber_temperature')
        if not (self.P_c and float(self.P_c) > 0):
            eksik.append('chamber_pressure')
        if eksik:
            return {
                'status': 'NOT_MODELLED',
                '_basis': basis,
                'reason': ('the nozzle flow was not solved and no regime is '
                           'assumed; missing solver output(s): '
                           + ', '.join(eksik)),
            }

        try:
            pts_mm, _meta = sample_nozzle_inner_contour(basic_results)
            x_m = np.asarray([float(z) / 1000.0 for z, _r in pts_mm])
            r_m = np.asarray([float(r) / 1000.0 for _z, r in pts_mm])
            area = np.pi * r_m ** 2
        except Exception as exc:
            return {
                'status': 'NOT_MODELLED',
                '_basis': basis,
                'reason': (f'the nozzle inner contour could not be sampled '
                           f'for this design, so no area profile exists to '
                           f'solve: {exc}'),
            }

        p0 = float(self.P_c) * 1e5              # bar -> Pa
        pb = float(self.P_a) * 1e5              # bar -> Pa
        gamma = float(gamma)
        # ÖH D24 / P10B3-10: tek kaynak (hrma.constants.R_UNIVERSAL,
        # :28'de ithal). SAYI AYNI (8 314,462618).
        r_specific = R_UNIVERSAL / float(mw)    # J/(kg*K)

        try:
            from hrma.flow import assess_separation, solve_nozzle
            sol = solve_nozzle(x_m, area, P0=p0, T0=float(t_c), gamma=gamma,
                               R=r_specific, Pb=pb)
        except Exception as exc:
            return {
                'status': 'NOT_MODELLED',
                '_basis': basis,
                'reason': (f'the quasi-1D solver rejected this nozzle: '
                           f'{exc}'),
            }

        n = len(sol['x_m'])
        stride = max(1, n // NOZZLE_FLOW_MAX_POINTS)
        idx = list(range(0, n, stride))
        if idx[-1] != n - 1:
            idx.append(n - 1)

        def _pick(dizi, olcek=1.0):
            return [float(dizi[i]) * olcek for i in idx]

        sok = sol.get('shock')
        sok_blok = None
        if isinstance(sok, dict):
            sok_blok = {
                'x_m': float(sok['x_m']),
                'area_ratio': float(sok['area_ratio']),
                'mach_upstream': float(sok['mach_upstream']),
                'mach_downstream': float(sok['mach_downstream']),
                'stagnation_pressure_ratio': float(sok['p02_p01']),
                'stagnation_pressure_downstream_Pa': float(
                    sok['stagnation_pressure_downstream_Pa']),
                '_basis': (
                    'Rankine-Hugoniot jump; the shock station is the one '
                    'whose downstream subsonic diffusion matches the back '
                    'pressure at the exit (Anderson Ch. 5.4)'),
            }

        mdot_flow = float(sol['mass_flow_kg_s'])
        mdot_solver = float(getattr(self, 'mdot_total', 0.0) or 0.0)
        # D15/P1B2-05: beklenen kalıntının payı. eta_c* verilmediyse 1,0'dır
        # (c* verimi uygulanmamış demektir), uydurma bir sayı KONULMAZ.
        _eta_cs = (1.0 if getattr(self, 'eta_c_star', None) is None
                   else float(self.eta_c_star))

        # --- D16/OH-Z5-07 · ÇAPRAZ DENETİMİN ÇÖZÜNÜRLÜĞÜ VE HÜKMÜ ---------
        # ÖLÇÜLDÜ (a2/once.json): `mass_flow_rel_diff` beş çalışma noktasında
        # da eta_c*/C_D - 1 ile 13+ hane örtüşüyor (fark 1,2e-16 ... 3,4e-16),
        # yani TEK BAŞINA totolojiktir — yaprağın kendisi bunu söylemeliydi,
        # söylemiyordu (yalnız uzun `mass_flow_check_basis` metni söylüyordu).
        # ÖLÇÜLDÜ (a2/once.json, totoloji_sinamasi): artık yaprağı ise CANLI —
        # gamma %5 kaydırılınca 0,0178, %5 düşürülünce -0,0186, MW %5
        # kaydırılınca 0,0252 oluyor. Yani "izlenecek sayı" gerçekten bir
        # sensördür; ama İZLEYEN YOKTU (kanal var, kapı yok).
        # ÖLÇÜLDÜ: çözücünün KENDİ kütle korunum artığı 2,6e-14 ... 1,0e-12,
        # yani gaz-modeli artığından 2-4 kat büyüklük mertebesi BÜYÜK. Bu
        # yüzden eski künyedeki "sıfırdan her sapma gerçek bir ayrışmadır"
        # cümlesi FAZLA İDDİALIYDI: çözücünün kendi sayısal gürültüsünün
        # altındaki bir sapma ayırt edilemez. Çözünürlük tabanı UYDURULMAZ,
        # çözücünün kendi yayımladığı artıktan okunur (tek kaynak).
        #
        # --- ÖH D18 fizik-a1 / F1 · c* GAZ-MODELİ ORANI defterin parçasıdır -
        # D18'e kadar yayımlanan c* tek-γ kapalı formundan geliyordu ve
        # yarı-1B çözücü de aynı (γ, R, T_c) üçlüsünü kullandığından
        # mdot_flow ≡ P_c·A_t/c*_tek-γ oluyordu — yani "artık" YAPI GEREĞİ
        # sıfırdı. F1'den sonra manşet c* kayan-denge boğaz istasyonundan
        # geliyor (B3-05), dolayısıyla iki zincir arasında BİLİNEN bir
        # model oranı var: c*_denge/c*_tek-γ. ÖLÇÜLDÜ (bu depoda, D15
        # sağlıklı koşum motoru): oran 1,003868, artık 3,946e-03 —
        # kapının 'divergent' demesine yeten ama TAMAMEN AÇIKLANABİLİR bir
        # fark. Beklenen kalıntı bu oranı da içerir; geriye kalan sayı
        # yine gerçek ayrışmanın sensörüdür (D15 ölçümü: γ %5 kayınca
        # 0,0178). Oran okunamıyorsa (ampirik yol) 1,0 alınır ve bu
        # 'mass_flow_c_star_model_ratio' alanıyla görülür.
        _c_star_eq = getattr(self, 'C_star_theoretical', None)
        _c_star_1g = getattr(self, 'C_star_single_gamma', None)
        _c_star_orani = (
            float(_c_star_eq) / float(_c_star_1g)
            if (isinstance(_c_star_eq, (int, float))
                and isinstance(_c_star_1g, (int, float))
                and float(_c_star_1g) > 0.0)
            else 1.0)
        _mdot_rel = ((mdot_flow - mdot_solver) / mdot_solver
                     if mdot_solver > 0 else None)
        _mdot_beklenen = ((_eta_cs * _c_star_orani
                           / THROAT_DISCHARGE_COEFFICIENT - 1.0)
                          if mdot_solver > 0 else None)
        _mdot_artik = (None if (_mdot_rel is None or _mdot_beklenen is None)
                       else _mdot_rel - _mdot_beklenen)
        _cozunurluk = abs(float(sol['mass_conservation_rel_residual']))
        if _mdot_artik is None:
            _capraz_hukum = 'not_applicable'
        elif abs(_mdot_artik) > _cozunurluk:
            _capraz_hukum = 'divergent'
        else:
            _capraz_hukum = 'pass'
        blok = {
            'status': 'modelled',
            '_basis': basis,
            'regime': sol['regime'],
            'regime_basis': (
                'back-pressure classification against the three critical '
                'exit pressures of this area ratio (choked-subsonic, '
                'shock-at-exit, fully supersonic); the numeric thresholds '
                'are in critical_pressures'),
            'critical_pressures': {
                k: float(v) for k, v in (sol['critical_pressures'] or {}).items()
                if isinstance(v, (int, float))},
            'throat': {
                'x_m': float(sol['throat']['x_m']),
                'area_m2': float(sol['throat']['area_m2']),
                'choked': bool(sol['throat']['choked']),
            },
            'shock': sok_blok,
            'exit': {
                'mach': float(sol['exit']['mach']),
                'pressure_Pa': float(sol['exit']['pressure_Pa']),
                'temperature_K': float(sol['exit']['temperature_K']),
                'velocity_m_s': float(sol['exit']['velocity_m_s']),
                'back_pressure_match': bool(
                    sol['exit']['back_pressure_match']),
            },
            'stations': {
                'x_m': _pick(sol['x_m']),
                'area_m2': _pick(sol['area_m2']),
                'mach': _pick(sol['mach']),
                'pressure_Pa': _pick(sol['pressure_Pa']),
                'temperature_K': _pick(sol['temperature_K']),
                '_basis': (
                    'stations of the sampled inner contour (thinned to at '
                    f'most ~{NOZZLE_FLOW_MAX_POINTS} points, last station '
                    'always kept)'),
            },
            'mass_flow_kg_s': mdot_flow,
            'mass_flow_solver_kg_s': mdot_solver,
            'mass_flow_rel_diff': _mdot_rel,
            # D16/OH-Z5-07: yaprağın KENDİ künyesi. Bu sayıyı tek başına
            # okuyan bir tüketici onu "çapraz denetim" sanıyordu; oysa
            # YAPISI GEREĞİ SABİTTİR ve hiçbir girdiyle oynamaz.
            'mass_flow_rel_diff_basis': (
                'STRUCTURALLY CONSTANT, not an independent comparison. Both '
                'mass flows are built from the same chamber state, so this '
                'ratio reduces identically to eta_c*/C_D - 1 '
                '(mass_flow_expected_rel_diff) and stays there whatever the '
                'thrust, chamber pressure, expansion ratio or propellant. '
                'Measured across five unrelated design points it agreed with '
                'that identity to 13+ digits. The number that actually '
                'compares the two gas models is '
                'mass_flow_gas_model_rel_residual, and the verdict on it is '
                'in mass_flow_cross_check.'),
            # --- D15/P1B2-05 · ÇAPRAZ DENETİMİN GERÇEK KALINTISI ----------
            # ÖLÇÜLDÜ (a3/once.json, B2_05): eski gerekçe farkı "kalorik
            # mükemmel gaz <-> denge c* zinciri"ne bağlıyordu. Üç TAMAMEN
            # farklı tasarımda (F=3000/Pc=30/eps=4/HTPB, F=800/Pc=15/
            # eps=2,5/HTPB, F=12000/Pc=45/eps=12/parafin) mass_flow_rel_diff
            # ALTI HANE aynı çıktı: %2,0408163 = 1/C_D - 1; eta_c*=0,92 ile
            # %-6,1224490 = eta/C_D - 1. Gaz modelinin katkısı ölçülen
            # 1,8e-16 (yani SIFIR). Yani eski beyan yanlıştı ve çapraz
            # denetim KÖRDÜ: gerçek bir gaz-modeli ayrışması sabit %2,04
            # kaymanın içinde görünmezdi.
            #
            # Artık üç sayı ayrı ayrı yayımlanır:
            #   * beklenen kalıntı  = eta_c*/C_D - 1  (tanım gereği)
            #   * kalan (ARTIK) kalıntı = ölçülen - beklenen  -> gaz modeli
            #     ayrışmasının GERÇEK göstergesi; sıfırdan uzaklaşırsa
            #     gerçekten iki gaz modeli ayrışmıştır.
            # Aynı dosya doğrusunu zaten biliyordu: HYBRID_TAU_C_RESIDUAL
            # künyesi "the expected residual is exactly 1/C_D" diyor.
            'mass_flow_expected_rel_diff': _mdot_beklenen,
            # ÖH D18 F1: beklenen kalıntının İKİNCİ defter terimi. 1,0'dan
            # farkı, kayan-denge c* ile tek-γ kapalı formu arasındaki gaz
            # modeli farkıdır (B3-05); ampirik yolda 1,0 kalır.
            'mass_flow_c_star_model_ratio': float(_c_star_orani),
            'mass_flow_c_star_model_ratio_basis': (
                'c_star (shifting-equilibrium throat station, RP-1311 eq. '
                '6.11) divided by c_star_single_gamma (calorically perfect '
                'closed form built from the chamber gamma, R and T). The '
                'quasi-1D solver runs the same calorically perfect gas, so '
                'this ratio is bookkeeping between the two gas models, not '
                'a divergence.'),
            'mass_flow_gas_model_rel_residual': _mdot_artik,
            # D16/OH-Z5-07 — KAPI. Artık yaprağı D15'te yayımlanmıştı ama
            # hiçbir hüküm ona bağlı değildi. Çözünürlük tabanı çözücünün
            # KENDİ kütle korunum artığıdır (yeni sabit doğmaz); bu tabanın
            # altındaki bir sapma sayısal gürültüden ayırt EDİLEMEZ, o yüzden
            # 'pass' hükmü "ayrışma yok" değil "ayırt edilebilir ayrışma yok"
            # demektir ve künyesi bunu böyle söyler.
            'mass_flow_cross_check': {
                'status': _capraz_hukum,
                'residual': _mdot_artik,
                'resolution': _cozunurluk,
                'resolution_source': (
                    'mass_conservation_rel_residual of this same quasi-1D '
                    'solution: the solver\'s own relative mass-flow '
                    'inconsistency. A gas-model residual below it cannot be '
                    'told apart from the integration noise.'),
                'basis': (
                    'PASS means no gas-model divergence is resolvable at this '
                    'run\'s numerical resolution - it is not a claim that the '
                    'two models agree exactly. DIVERGENT means the residual '
                    'left after removing the eta_c*/C_D bookkeeping exceeds '
                    'the solver\'s own mass-conservation residual, so the '
                    'quasi-1D calorically perfect gas and the equilibrium c* '
                    'chain really are describing different gases and the '
                    'nozzle flow stations should not be read as the same gas '
                    'as the chamber record.'),
            },
            'mass_flow_check_basis': (
                'CROSS-CHECK, not a correction. The whole of the expected '
                'difference is BOOKKEEPING, not physics: the quasi-1D solver '
                'integrates the geometric throat area with no discharge '
                'coefficient, while the headline mdot_total carries both the '
                'throat discharge coefficient C_D = '
                f'{THROAT_DISCHARGE_COEFFICIENT:g} and the c* efficiency '
                f'eta_c* = {_eta_cs:g}. The expected residual is therefore '
                'exactly eta_c*/C_D - 1 (mass_flow_expected_rel_diff), the '
                'same identity HYBRID_TAU_C_RESIDUAL states for the chamber '
                'time constant. The gas model (calorically perfect gamma, R '
                'against the equilibrium c* chain) contributes only what is '
                'LEFT OVER after that identity is removed: that leftover is '
                'mass_flow_gas_model_rel_residual and it is the number to '
                'watch - measured at the 1e-16 level on this build. It is '
                'watched by mass_flow_cross_check, whose threshold is this '
                'solution\'s own mass_conservation_rel_residual rather than '
                'zero: the solver\'s integration noise sits two to four '
                'orders of magnitude above the leftover, so a departure '
                'smaller than that floor is not resolvable and is not '
                'reported as a divergence.'),
            'mass_conservation_rel_residual': float(
                sol['mass_conservation_rel_residual']),
            'inputs': {
                'P0_Pa': p0,
                'T0_K': float(t_c),
                'gamma': gamma,
                'R_J_kgK': r_specific,
                'Pb_Pa': pb,
                'back_pressure_source': (
                    'design ambient pressure of this run (atmospheric_'
                    'pressure input, bar)'),
                'gas_property_source': (
                    'combustion equilibrium chamber record: gamma directly, '
                    'R = 8314.462618 / molecular_weight'),
            },
            'not_modelled': {
                'wall_friction': (
                    'NOT_MODELLED: wall friction and the boundary layer are '
                    'ignored (inviscid core); the wall pressure is taken as '
                    'the isentropic core pressure.'),
                'heat_loss': (
                    'NOT_MODELLED: the flow is adiabatic, T0 is constant; '
                    'heat loss to the wall is not coupled here (the heat '
                    'transfer block solves that separately).'),
                'two_dimensional_effects': (
                    'NOT_MODELLED: uniform one-dimensional stations only - '
                    'streamline curvature, oblique shocks, shock/boundary-'
                    'layer interaction and lambda-shock structure are '
                    'absent.'),
                'real_gas': (
                    'NOT_MODELLED: calorically perfect gas with frozen '
                    'composition (constant gamma and R); the equilibrium '
                    'composition shift along the nozzle is not solved here.'),
                'external_adaptation': (
                    'NOT_MODELLED: outside the exit plane nothing is solved '
                    '- the oblique-shock (overexpanded) or expansion-fan '
                    '(underexpanded) adaptation happens beyond this model.'),
            },
        }

        # --- Ayrılma denetimi: aynı profil, aynı gamma ---------------------
        try:
            sep = assess_separation(p0, pb, gamma, x=x_m, area=area)
        except Exception as exc:
            blok['separation'] = {
                'status': 'NOT_MODELLED',
                'reason': (f'the separation criteria rejected these exit '
                           f'conditions: {exc}'),
            }
            return blok

        kriterler = {}
        for ad, kayit in (sep.get('criteria') or {}).items():
            kriterler[ad] = {
                'separated': bool(kayit.get('separated')),
                'wall_pressure_sep_Pa': kayit.get('wall_pressure_sep_Pa'),
                'pressure_ratio_threshold': kayit.get(
                    'pressure_ratio_threshold'),
                'mach_sep': kayit.get('mach_sep'),
                'area_ratio_sep': kayit.get('area_ratio_sep'),
                'x_sep_m': kayit.get('x_sep_m'),
                'outside_validity_band': bool(kayit.get('validity_warning')),
            }
        # ÖH D20 / OH-D17-05 — ``separated`` ÜÇ DEĞERLİDİR.
        # Ayrılma modülü hükmü KAZANAMADIĞINDA (boğaz boğulmamış: üç ölçüt de
        # aşırı genleşmiş SES-ÜSTÜ duvar sınır tabakası deneylerinden
        # kalibreli, ses-altı rejimde tanımsız) ``separated=None`` döndürür ve
        # gerekçesini ``not_applicable_reason`` ile söyler. Buradaki
        # ``bool(...)`` o None'ı FALSE'a çeviriyordu, yani "hüküm verilmedi"
        # ekrana "AYRILMA YOK" diye çıkıyordu — hüküm kazanılmadan yayım
        # (P6B3-01 sınıfı). Artık None AYNEN taşınır; ``status`` zaten
        # 'not_applicable' diyor ve gerekçe de birlikte yayımlanır.
        blok['separation'] = {
            'status': ('not_applicable' if sep.get('not_applicable_reason')
                       else 'modelled'),
            'separated': (None if sep.get('separated') is None
                          else bool(sep.get('separated'))),
            'not_applicable_reason': sep.get('not_applicable_reason'),
            'separated_verdict_basis': (
                'null means the separation criteria were NOT APPLICABLE on '
                'this run (see not_applicable_reason) - it does NOT mean '
                '"no separation". false means the criteria were evaluated '
                'and none of them predicts separation.'),
            'separated_criteria': list(sep.get('separated_criteria') or []),
            'controlling_criterion': sep.get('controlling_criterion'),
            'x_sep_m': sep.get('x_sep_m'),
            'area_ratio_sep': sep.get('area_ratio_sep'),
            'full_flow_exit_mach': (sep.get('full_flow_exit') or {}).get(
                'mach'),
            'criteria': kriterler,
            '_basis': (
                'three published separation correlations evaluated against '
                'the full-flowing isentropic wall pressure of THIS contour; '
                'the criterion that predicts separation furthest upstream '
                '(smallest A/A_t) controls (conservative choice). '
                '"outside_validity_band" flags a criterion evaluated outside '
                'its derivation band - the bands themselves are documented '
                'in hrma/flow/separation.py. NOT_MODELLED: separation side '
                'loads, free/restricted shock separation (FSS/RSS) '
                'distinction, the boundary-layer state itself and ignition/ '
                'shutdown separation hysteresis.'),
        }
        if sep.get('not_applicable_reason'):
            # ÖH D16 / P6B3-01 — GEREKÇE ARTIK SABİT CÜMLE DEĞİL. Buraya
            # "vakumda tanımsız" metni GÖMÜLÜYDÜ; modülün 'not applicable'
            # dalı o gün tek daldı. Modüle boğulmamış-rejim dalı eklenince
            # (hrma/flow/separation.py) sabit cümle YALAN söyleyecekti:
            # boğulmamış bir lüleye "vakum" gerekçesi basılırdı. Gerekçe
            # artık vakaya göre seçilir ve modülün KENDİ metni
            # not_applicable_basis ile yanında taşınır (ikinci gerçek kaynağı
            # olmasın diye).
            blok['separation']['not_applicable_reason'] = (
                'separation is undefined in vacuum (Pa = 0): the criteria '
                'are all defined against an ambient pressure'
                if pb <= 0.0 else
                'the throat is NOT choked at this back pressure, so there '
                'is no supersonic core anywhere in the nozzle; the three '
                'criteria are calibrated for over-expanded SUPERSONIC wall '
                'boundary layers and do not apply here. No separation '
                'verdict and no full-flowing supersonic exit state are '
                'published')
            blok['separation']['not_applicable_basis'] = (
                sep['not_applicable_reason'])
        return blok

    def _igniter_sizing_block(self, basic_results):
        """Ateşleyici boyutlandırma (hrma.analysis.igniter_sizing).

        Modül torç ve piroteknik ateşleyiciyi boyutlandırır ve sert başlangıç
        (hard start) penceresini denetler. Hibritte ÇAĞRILAMIYOR ve sebebi
        gizlenmiyor: modülün zorunlu girdilerinin çoğu bu çözücüde YOK.

        VAR OLANLAR: kamara serbest hacmi (V_c_actual — portun sardığı gerçek
        serbest hacim), ana kütle debisi (mdot_total), kamara basıncı, alev
        sıcaklığı ve gaz molekül ağırlığı.
        YOK OLANLAR: ateşleme penceresi (tasarım girdisi — sayfada alan yok),
        iticinin özgül ısısı ve TUTUŞMA SICAKLIĞI (hibrit yakıt tablosu
        yalnız yoğunluk, yanma sıcaklığı ve gaz sabiti taşır), torç ısı
        salımı ya da piroteknik şarj gaz özellikleri.

        V310: ``ignition_window_s`` girildiyse piroteknik ateşleyici
        serbest hacim ölçütüyle boyutlanır ve sert başlangıç penceresi
        denetlenir (``hybrid_pyrotechnic_igniter``); enerji yine tutuşma
        sıcaklığı ister ve onsuz boştur.
        """
        pencere = self._hardware('ignition_window_s')
        if pencere is not None:
            return hybrid_pyrotechnic_igniter(self, basic_results, pencere)
        return {
            'status': 'NOT_MODELLED',
            '_basis': (
                'igniter sizing core (hrma/analysis/igniter_sizing.py): '
                'sensible-heat ignition energy, torch propellant flow, '
                'pyrotechnic charge mass from free-volume pressurisation and '
                'the constant-volume hard-start window (Sutton & Biblarz 9th '
                'ed. Ch. 8/15; NASA SP-8051). It is NOT evaluated here - the '
                'inputs it requires are not computed by the hybrid solver '
                'and no values are assumed for them.'),
            'reason': (
                'the hybrid solver has no ignition model and no propellant '
                'ignition data: the fuel property table carries density, '
                'combustion temperature and gas constant only - no specific '
                'heat and no ignition temperature. No ignition window was '
                'given either; with ignition_window_s the pyrotechnic '
                'charge, its plug and the hard-start window are computed, '
                'while the ignition energy still needs the ignition '
                'temperature.'),
            'required_inputs': [
                'ignition_window_s',
                'propellant_specific_heat_J_kg_K',
                'propellant_ignition_temperature_K',
                'torch_heat_release_J_kg (torch) or charge gas properties '
                '(pyrotechnic)',
            ],
            'available_inputs': {
                'chamber_free_volume_m3': basic_results.get(
                    'chamber_volume_actual_m3'),
                'main_mass_flow_kg_s': basic_results.get('mdot_total'),
                'chamber_pressure_bar': basic_results.get('chamber_pressure'),
                'main_flame_temperature_K': basic_results.get(
                    'chamber_temperature'),
                'main_gas_molecular_weight_g_mol': basic_results.get(
                    'molecular_weight'),
                '_basis': (
                    'the inputs the solver DOES compute, listed so the gap '
                    'is auditable: only the propellant ignition data and the '
                    'ignition window are missing.'),
            },
        }

    def _not_modelled_declarations(self):
        """Modellenmeyen fizik kalemlerinin AÇIK beyanı (yol haritası A10).

        Sıvı motor 50'den fazla, katı motor onlarca beyan taşırken hibrit
        4 beyanla geziyordu: kullanıcı hibritte sessiz varsayımlarla
        karşılaşıyordu. Buradaki HER kalem iki koşulu birden sağlar:

          1. Sıvı/katı motorun beyan ettiği (ya da bağladığı) ve hibritte de
             fiziksel olarak geçerli bir kalemdir;
          2. Hibrit çözücüde o hesabın GERÇEKTEN var olmadığı kod okunarak
             doğrulanmıştır (2026-08-03 taraması: bu dosyada ignit*/valve/
             feed_line/acoustic için sıfır eşleşme; 2026-08-04 A5/A2
             bağlamalarıyla liner/ablat*/insulat* ve slosh beyanları
             ÇÜRÜDÜ ve kaldırıldı/daraltıldı — bkz. _thermal_protection_block
             ve _oxidizer_tank_slosh_block).

        Beyan uydurulmaz: modellenen bir şeyi "modellenmiyor" ilan etmek de
        yalandır (sıvı motorda min_throttle beyanı böyle çürümüştü). Bu
        yüzden yalnız yokluğu doğrulanan kalemler listelenir; zaten kendi
        bloğunda beyanlı olanlar (boğaz erozyonu 'rigid throat', kinetik
        verim 'not_modelled' teşhisi, çok-port eşdeğer modeli uyarısı,
        slosh bloğunun sabit-1g beyanı, astar bloğunun kuple olmayan cidar
        geçmişi beyanı) BURADA TEKRARLANMAZ — tek kaynak ilkesi.
        """
        return {
            # ÖH D18 (kalem B2-08) — BEYAN DARALDI.
            # Eski metin "the oxidizer feed system (feed lines, ...) is not
            # modelled anywhere in the hybrid solver; the only feed element
            # solved is the injector orifice plan" diyordu. ÖLÇÜLDÜ
            # (once.json, B2_08; taban 9071a64, feed_line_length_m=1,5 /
            # feed_line_inner_diameter_mm=12,0): AYNI yanıtta
            # combustion_stability.chug_loop.tau_f_s = 0,00286859921673454 s
            # ve chug_loop.feed_line = {line_length_m: 1,5,
            # line_inner_diameter_mm: 12,0, line_area_m2: 1,1309733552923255e-4,
            # mass_flow_kg_s: 1,1049407340402102, dp_injector_Pa: 2554335,85}
            # çözülüyordu. Bu bloğun KENDİ kuralı (yukarıdaki docstring)
            # bunu yasaklıyor: "modellenen bir şeyi 'modellenmiyor' ilan
            # etmek de yalandır". Doğru cümle aynı dosyada zaten vardı
            # (_feed_water_hammer_block reason metni) — beyan şimdi onunla
            # aynı sınırı çiziyor: TOPAKLANMIŞ ATALET çözülür, HAT/DONANIM
            # çözülmez.
            'feed_system': (
                'NOT_MODELLED: the oxidizer feed system as a plumbing system '
                '(valves, regulator, line routing and sizing, '
                'instrumentation) is not modelled; component and sensor '
                'counts cannot be derived without a P&ID model, so none are '
                'published — the liquid engine declares the same limit. The '
                'feed elements that ARE solved, and the only ones, are the '
                'injector orifice plan (injector_design_detail) and — when '
                'the user supplies feed_line_length_m and '
                'feed_line_inner_diameter_mm — the LUMPED INERTANCE of that '
                'one line inside the chug loop '
                '(combustion_stability.chug_loop.feed_line, feed time '
                'constant tau_f_s). Those two user numbers give no line '
                'pressure drop, no wave speed, no wall thickness and no '
                'valve closure law, which is why water hammer stays '
                'NOT_MODELLED (feed_water_hammer).'),
            'ignition_startup_transient': (
                'NOT_MODELLED: no igniter is sized on this run (it needs '
                'ignition_window_s) and there is no start-up '
                'ramp; the time-marching burn and the published thrust_curve '
                'start at the design operating point at t=0. Ignition delay, '
                'flame spreading over the grain and the chamber-filling '
                'pressurisation transient are absent.'),
            'shutdown_transient': (
                'NOT_MODELLED: there is no commanded shutdown (oxidizer '
                'valve closing) model; the simulated burn ends only at fuel '
                'web or oxidizer exhaustion. The blowdown vapour tail-off in '
                'the tank_blowdown block carries its own order-of-magnitude '
                'declaration.'),
            # v2.6.27 Dalga 6 bağlaması: 'combustion_stability_acoustics'
            # beyanı KALDIRILDI — kamara akustik modları ve chug marjı artık
            # acoustic_modes bloğunda GERÇEKTEN hesaplanıyor (modülün giriş
            # sözleşmesi zaten hibrit şemasına göre yazılmıştı). Kalan sınır
            # (yanma tepki fonksiyonu / Rayleigh ölçütü modellenmiyor,
            # sönümleme yok) bloğun KENDİ not_modelled sözlüğündedir — tek
            # kaynak ilkesi; hibride özgü düşük frekanslı (sınır tabaka
            # kuplajlı) kararsızlık ise aşağıdaki ayrı kalemde beyanlıdır.
            # v2.6.27 F2b-1 bağlaması: bu beyan DARALDI. Hibride özgü alçak
            # frekanslı mod artık KONUMLANIYOR (combustion_stability.lfi:
            # Karabeyoglu ve ark. 2005 Denk. 15, kalibre sabitle) — eski
            # metnin ilk cümlesi ("modellenmiyor") o bağlamayla YALAN hâline
            # gelirdi. Geriye ÖLÇÜLMÜŞ bir yokluk kalıyor: yakıt sınır
            # tabakasının yanma TEPKİ FONKSİYONU hâlâ hiçbir yerde
            # çözülmüyor, dolayısıyla büyüme oranı ve genlik yok.
            'hybrid_boundary_layer_instability': (
                'NOT_MODELLED: the combustion RESPONSE FUNCTION of the fuel '
                'boundary layer (thermal lag of the regressing surface) is '
                'not solved anywhere in this solver, so neither a growth rate '
                'nor an oscillation amplitude is reported for the hybrid '
                'low-frequency instability. What IS modelled is where the '
                'mode sits: combustion_stability.lfi predicts its frequency '
                'from the calibrated scaling law of Karabeyoglu et al. (2005) '
                'and carries that correlation\'s own scope-limited verdict, '
                'while acoustic_modes locates the chamber acoustic modes and '
                'screens the classical feed-coupled chug ratio. The missing '
                'piece is the measured response that would turn those '
                'frequencies into a growth rate; the critical response '
                'THRESHOLD published beside them is a yardstick, not that '
                'measurement.'),
            # v2.6.27 A5 bağlaması: 'thermal_protection_liner' beyanı
            # KALDIRILDI — astar boyutlandırma ve cidar sıcaklık geçmişi
            # artık thermal_protection bloğunda GERÇEKTEN hesaplanıyor;
            # çürümüş beyan taşımak beyansızlıktan kötüdür (bu bloğun kendi
            # ilkesi). Kalan sınırlar (astar-cidar kuplajı yok, malzeme
            # seçimi tasarım kararı) bloğun KENDİ beyanlarındadır.
            # v2.6.27 Dalga 6 (A3): beyan DARALDI — cidar boyutlandırması
            # artık oxidizer_tank_pressure_vessel bloğunda GERÇEKTEN
            # hesaplanıyor. Kalan yokluk tank KÜTLESİ ve bağlantı yapısıdır.
            'oxidizer_tank_structural_mass': (
                'NOT_MODELLED: the mounting hardware of the oxidizer tank '
                '(skirts, brackets, weld lands, insulation, valves) has no '
                'mass here, and the tank material is not selected: the '
                'pressure-vessel block sizes the tank for a DECLARED '
                'material. The bare shell (cylinder and heads) IS sized and '
                'weighed in oxidizer_tank_pressure_vessel and is part of the '
                'dry mass; slosh is modelled in oxidizer_tank_slosh and the '
                'tank contents in tank_blowdown.'),
            'throttle_response_restart': (
                'NOT_MODELLED: no throttle response model and no restart '
                'capability model; oxidizer flow-control hardware does not '
                'exist in this solver. The liquid engine declares the same '
                'items in its transient_not_modelled list.'),
        }

    def _compile_results(self, combustion_results=None, nozzle_results=None,
                        altitude_performance=None, optimum_of=None, thrust_altitude_analysis=None,
                        heat_transfer_results=None, structural_results=None,
                        nozzle_material_results=None):
        """Compile all results into a comprehensive dictionary"""

        # --- GERÇEK yanma süresi ve teslim edilen impuls (v2.6.27 B1) -------
        # ÖLÇÜLDÜ (B1 öncesi): yakıt web'i istenen süreden önce tükendiğinde
        # çözücü GERÇEK süreyi (``t_burn_effective``) hesaplıyor ama manşete
        # HİÇ bağlamıyordu. Aynı yanıtta ``burn_time = 20`` ve
        # ``total_impulse = 100000 Ns`` yayımlanırken
        # ``of_shift.regulated.burn_time_effective_s = 14,3`` ve eğrinin kendi
        # impulsu 71529 Ns yazıyordu — doğru sayı yanıtın İÇİNDEYDİ, manşete
        # bağlanmamıştı. Kullanıcı manşete bakar.
        #
        # SÖZLEŞME: ``burn_time`` ve ``total_impulse`` TESLİM EDİLEN değerdir.
        # Kırpılma yoksa (t_eff == t_b) sayılar eskisiyle BİREBİR aynıdır —
        # normal koşuda hiçbir şey değişmez. Kırpılma varsa istenen değerler
        # ``*_requested`` alanlarında ayrıca durur, yani ikisi de görünür.
        t_istenen = float(self.t_b)
        t_etkin = float(getattr(self, 't_burn_effective', self.t_b) or t_istenen)
        kirpildi = t_etkin < t_istenen * (1.0 - 1e-9)
        itki_gecmisi = list(getattr(self, '_thrust_history', []) or [])
        zaman_gecmisi = list(getattr(self, '_time_history', []) or [])
        if (len(itki_gecmisi) == len(zaman_gecmisi) and len(itki_gecmisi) > 1):
            impuls_teslim = float(_trapezoid(itki_gecmisi, zaman_gecmisi))
            impuls_temeli = ('trapz(F(t), t) of this run\'s own thrust curve '
                             'over [0, burn_time_effective_s]')
        else:
            impuls_teslim = float(self.F) * t_etkin
            impuls_temeli = ('design thrust times the effective burn time; '
                             'no time-marching thrust curve was available in '
                             'this run (track_performance is off)')
        # Oksitleyici tankı İSTENEN süreye göre yüklenir (m_ox = ṁ_ox·t_b) ve
        # bu BİLİNÇLİDİR: tank donanımdır, grain tükendi diye küçülmez. Ama
        # kırpılan yanmada bir kısmı harcanmadan kalır; iki büyüklük ayrı ayrı
        # yayımlanmazsa kütle bütçesi (yüklenen) ile performans bütçesi
        # (harcanan) sessizce karışır. Karar artık YAZILI.
        mdot_ox = float(getattr(self, 'mdot_ox', 0.0) or 0.0)
        ox_harcanan = mdot_ox * t_etkin
        ox_yuklenen = float(getattr(self, 'm_ox', mdot_ox * t_istenen))
        ox_artik = max(0.0, ox_yuklenen - ox_harcanan)

        # --- ÖH D24 / OH-D23-18 · TESLİM EDİLEN Isp ÜST SEVİYEDE YAYIMLANIR
        #
        # ÖLÇÜLDÜ (taban ``88a29d3``, ``once.json`` A_OH_D23_18; F = 1000 N,
        # t_b = 10 s, N2O/HTPB, Pc = 20 bar):
        #   O/F = 1,0 -> isp 132,485521 s ⟷ bütçeden 134,098453 s (%1,2028)
        #   O/F = 3,0 -> isp 195,301343 s ⟷ bütçeden 196,939864 s (%0,8320)
        #   O/F = 6,0 -> isp 226,077783 s ⟷ bütçeden 226,028833 s (%0,0217)
        # Yanma boyunca port büyüdükçe O/F kayıyor (1,000 -> 1,039), c* ve
        # dolayısıyla Isp değişiyor; yani ``isp`` (tasarım ANI) ile motorun
        # kendi ``total_impulse`` / ``propellant_mass_total`` bütçesinden
        # türeyen ORTALAMA Isp aynı sayı DEĞİLDİR. İkisi de doğrudur, ama
        # yanıt ikincisini HİÇ yayımlamıyordu: tüketici (yörünge çözücüsü,
        # ihracat, yapay zekâ özeti) bütçeyi ``isp`` ile kapatmaya çalışınca
        # iki tarif çelişiyor ve fail-closed kapı O/F = 1,0 kolunda
        # ``/calculate`` yörüngesini ADIYLA "hesaplanamadı" yapıyordu.
        #
        # Sayı UYDURULMAZ ve İKİNCİ KEZ TANIMLANMAZ: aşağıdaki değer, motorun
        # KENDİ yayımladığı iki alandan (``total_impulse_delivered_Ns`` ve
        # ``propellant_mass_total``) tam olarak yörünge çözücüsünün kullandığı
        # işlemle (I / (m · g0), aynı ``hrma.constants.G_0``) türetilir; yani
        # özdeşlik bit düzeyinde kapanır ve tüketicinin ayrıca hesap yapması
        # gerekmez. Tasarım noktası kümesi (thrust, mdot_total, c_star, cf,
        # isp) DOKUNULMADAN kalır — o küme de kendi içinde kapalıdır.
        # ``of_shift.regulated.isp_mass_avg_s`` AYNI büyüklüğü çözücünün
        # trapez ile entegre ettiği harcanan kütleden hesaplar; iki paydanın
        # farkı aynı ṁ'nin kapalı-biçim toplamı ile sayısal karesi
        # arasındaki farktır ve ``propellant_mass_consumed_kg`` alanında
        # görünür.
        _m_toplam = float(getattr(self, 'm_total', 0.0) or 0.0)
        isp_teslim_ort = None
        isp_tasarim_sapma_pct = None
        if _m_toplam > 0.0 and np.isfinite(impuls_teslim) and impuls_teslim > 0.0:
            isp_teslim_ort = impuls_teslim / (_m_toplam * self.g0)
            _isp_tasarim = float(getattr(self, 'Isp', float('nan')))
            if isp_teslim_ort > 0.0 and np.isfinite(_isp_tasarim):
                isp_tasarim_sapma_pct = (
                    (_isp_tasarim / isp_teslim_ort - 1.0) * 100.0)

        # Basic performance and geometry
        basic_results = {
            # --- ÖH D15 / harita H1a · BİRİM BEYANI, TAHMİN DEĞİL --------
            # ÖLÇÜLDÜ (once.json, taban d6575f1, HYBRID_BASE tek alan
            # sarsımı): hibrit motor sonucu uzunluk BİRİMİNİ beyan etmiyordu.
            # Dışa aktarım katmanı bu yüzden BÜYÜKLÜKTEN çıkarım yapıyor
            # (``motor_geometry.length_in_meters``, eşik LENGTH_SI_MAX_M =
            # 5 m): 5 m'yi aşan bir uzunluk "demek ki milimetredir" sayılıp
            # 1000'e BÖLÜNÜYORDU. Uzun grain'li ama tamamen geçerli
            # tasarımlarda kamara boyu 5 m'yi aşıyor ve çıkarım ters dönüyor:
            #   of_ratio 1,25   -> L = 6,733 m   -> okundu 6,7 mm
            #   fuel_density 460-> L = 6,897 m   -> okundu 6,9 mm
            #   regression_n 0,2775 -> L = 17,318 m -> okundu 17,3 mm
            # Sonuç zinciri: .eng RASP başlığı 142,4 x 17,3 mm zarfı yazmaya
            # çalışıyor, 27,623 kg itici o zarfa 100.082 kg/m3 bulk yoğunluk
            # ima ediyor, P9B3-11 kapısı (doğru olarak) reddediyor ve
            # /calculate'in TAMAMI HTTP 400 dönüyordu; aynı yanlış okuma
            # CAD'i de "chamber length 0,0173 m band [0,02; 5] dışında"
            # diye düşürüyordu. Motorun kendi sayısı DOĞRUYDU (17,318 m;
            # L/D = 130 zaten warn.hybrid ile bildiriliyor) — kaybolan tek
            # şey BİRİMDİ.
            # Çözüm çıkarımı iyileştirmek değil, ÜRETİCİNİN BEYAN ETMESİ:
            # aşağıdaki tüm uzunluk alanları (chamber_length, grain_length,
            # chamber_diameter, throat_diameter, exit_diameter,
            # port_diameter_initial/final) METREdir. Beyan varken
            # ``motor_geometry.resolve_length_m`` 'declared:m' yolunu seçer
            # ve büyüklük eşiğine hiç bakmaz.
            'length_units': 'm',
            # Performance
            'thrust': self.F,
            # --- D15/P1B2-03 · 'TESLİM EDİLEN' ALAN TESLİM EDİLENİ TAŞIR --
            # ÖLÇÜLDÜ (a3/once.json, B2_03): eski satır
            # ``impuls_teslim if kirpildi else self.I_total`` idi, yani
            # KIRPILMAYAN koşuda alan İSTENEN impulsü taşıyordu; hemen
            # altındaki künye ise birebir "total_impulse is the DELIVERED
            # impulse" diyordu. Ölçüm (F=3000 N / t=20 s / D0=50 mm):
            # total_impulse = 60000,0000 Ns iken eğrinin kendi impulsü
            # total_impulse_delivered_Ns = 59999,9998 Ns. İki sayı aynı
            # yanıtta duruyordu ve MANŞETE (design_summary.performance
            # .total_impulse_Ns -> arayüz tablosu ve yapay zekâ özeti)
            # yanlış olan gidiyordu. Bugünkü sapma küçüktür (bu taban
            # koşusunda %3,6e-07..%4,9e-06); kusur BÜYÜKLÜKTE değil
            # SÖZLEŞMEDE: alan adı ve künyesi teslim edileni vaat ediyor.
            # İstenen değer kaybolmaz, adıyla yanında durur.
            'total_impulse': impuls_teslim,
            'total_impulse_requested_Ns': float(self.I_total),
            'total_impulse_delivered_Ns': impuls_teslim,
            'total_impulse_basis': (
                'total_impulse is the DELIVERED impulse of this run in EVERY '
                'case: it is always the same number as '
                'total_impulse_delivered_Ns, never the requested value. '
                'total_impulse_requested_Ns carries the design intent '
                '(thrust x requested burn time) and the two differ whenever '
                'the thrust curve is not perfectly flat (O/F shift as the '
                'port opens). Delivered basis: ' + impuls_temeli + '.'),
            'burn_time_requested_s': t_istenen,
            'burn_time_effective_s': t_etkin,
            'burn_time_clipped': bool(kirpildi),
            # v3.0.1 kulvar P: kırpma yolu kalktı (zarfı aşan istek 422 ile
            # reddediliyor); künye artık BUGÜNKÜ sözleşmeyi söyler.
            'burn_time_basis': (
                'burn_time is the burn the motor actually sustains. The '
                'steady hybrid design never clips the burn: the grain outer '
                'diameter is sized to the final ports, and a chamber '
                'diameter too small for the requested burn is rejected by '
                'name (grain_envelope_too_small_for_final_ports) instead of '
                'publishing a shorter burn. burn_time therefore equals '
                'burn_time_requested_s and burn_time_clipped is false in '
                'every published design.'),
            'oxidizer_mass_consumed_kg': ox_harcanan,
            'oxidizer_mass_residual_kg': ox_artik,
            'oxidizer_mass_basis': (
                'oxidizer_mass is the LOADED mass: the tank is sized for the '
                'REQUESTED burn time (m_ox = mdot_ox x burn_time_requested_s) '
                'because the tank is hardware and does not shrink when the '
                'grain runs out early. oxidizer_mass_consumed_kg is what the '
                'burn actually uses and oxidizer_mass_residual_kg is the '
                'unburnt remainder that flies as dead weight. The mass budget '
                'must use the loaded value, the performance budget the '
                'consumed one.'),
            'impulse_input_resolution': getattr(
                self, 'impulse_input_resolution', None),
            'nozzle_expansion_screen': getattr(
                self, 'nozzle_expansion_screen', None),
            'isp': self.Isp,
            # ÖH D24 / OH-D23-18 — bkz. yukarıdaki türetim notu. Çözülemezse
            # (kütle ya da impuls yoksa) ALAN None kalır; sayı uydurulmaz.
            'isp_delivered_avg_s': isp_teslim_ort,
            'isp_design_point_delta_pct': isp_tasarim_sapma_pct,
            'isp_delivered_avg_basis': (
                'DELIVERED burn-averaged specific impulse of THIS run: '
                'total_impulse_delivered_Ns / (propellant_mass_total * g0) '
                'with the BIPM standard gravity. The identity '
                'I = Isp * m * g0 closes exactly against the two fields '
                'named here, so a consumer never has to choose between two '
                'descriptions of the same burn. It is NOT the same quantity '
                'as the headline isp: that one is the design-point instant '
                '(CF * c_star / g0) and belongs to the closed design set '
                '(thrust, mdot_total, c_star, cf, isp). The two differ '
                'because the O/F of a hybrid drifts as the port regresses; '
                'isp_design_point_delta_pct reports that cost as a '
                'percentage, and of_shift.regulated carries the whole '
                'history. of_shift.regulated.isp_mass_avg_s is this same '
                'burn-averaged quantity taken over the solver trapezoid mass '
                '(propellant_mass_consumed_kg) instead of the published '
                'propellant_mass_total.'),
            'c_star': self.C_star,
            'cf': self.CF,
            'mdot_total': self.mdot_total,
            'mdot_ox': self.mdot_ox,
            'mdot_f': self.mdot_f,
            
            # Geometry
            'throat_area': self.At,
            'throat_diameter': self.d_t,
            'exit_area': self.Ae,
            'exit_diameter': self.d_e,
            'expansion_ratio': self.epsilon,
            # FAZ 5 / H4-9 — "chamber_volume" adı depoda ÜÇ farklı büyüklüğü
            # ve İKİ farklı birimi taşıyor. Ölçüm (aynı hibrit motor):
            #   motor.chamber_volume         0,00073161 m³ =  731,6 cm³
            #       -> L*_istenen x A_t, yani TASARIM HEDEFİ
            #   motor.chamber_volume_actual  0,00322147 m³ = 3221,5 cm³
            #       -> portun sardığı GERÇEK serbest hacim (4,4 kat büyük)
            #   cad_design...geometry_summary.chamber_volume  8011,58 cm³
            #       -> pi/4·D²·L BRÜT silindir (grain'i hiç saymıyor)
            # Adın kendisi hangi büyüklük olduğunu söylemediği için tüketiciler
            # (panel, CAD, rapor) farklı sayıları aynı etiketle gösteriyordu.
            # Motor tarafı artık birimini ve TANIMINI açıkça yayımlar; eski
            # anahtarlar geriye uyum için aynen korunur.
            'chamber_volume': self.V_c,
            'chamber_volume_m3': self.V_c,
            'chamber_volume_basis': (
                'DESIGN TARGET chamber volume in m^3: requested L* times '
                'throat area (L* x A_t). NOT the free volume of the built '
                'chamber and NOT the gross cylinder swept by the case.'),
            'chamber_diameter': self.D_ch,
            'chamber_length': self.L,
            # L* modeli (v2.5.2): kamara boyu = grain + ön-yanma + art-yanma.
            'pre_chamber_length': getattr(self, 'L_pre_chamber', 0.0),
            'post_chamber_length': getattr(self, 'L_post_chamber', 0.0),
            # D15/P1B1-12 — aynı lülenin iki C_F'i: ayrışım kaydı.
            'thrust_coefficient_cross_check': getattr(
                self, 'thrust_coefficient_cross_check', None),
            'l_star': self.L_star,
            'l_star_achieved': getattr(self, 'L_star_achieved', self.L_star),
            # D15/P1B1-10: port sayısı BU SÜRÜME KADAR yayımlanmıyordu
            # (yalnız warn.hybrid.multi_port_equivalent_model parametresinde
            # görünüyordu). Kullanılan N ekranda görünmediği için kapıdan
            # geçen değerin gerçekten kullanılan değer olduğu doğrulanamıyordu.
            'port_count': int(self.port_count),
            'port_count_basis': (
                'number of equivalent circular combustion ports actually used '
                'by the grain model of this run. It is the value the port '
                'gate accepted: zero, negative and fractional inputs are '
                'rejected by name rather than silently rounded, and an '
                'omitted input means one port.'),
            'l_star_note': getattr(self, 'l_star_note', ''),
            # ÖH D23 / OH-D22-01: istenen L*'ın FİİLEN uygulanıp
            # uygulanmadığı MAKİNECE okunur olmalı; uç kapısı bu alanı
            # okur ve bir literatür bandı yerine modelin kendi tavanına
            # dayanır.
            'l_star_clamped_high': bool(getattr(self, 'l_star_clamped_high',
                                                False)),
            'l_star_ceiling_basis': (
                'the post-combustion chamber length is clamped to '
                f'[{POST_CHAMBER_D_FACTOR_MIN:g}, {POST_CHAMBER_D_FACTOR_MAX:g}]'
                ' x chamber diameter, so the achievable L* of a hybrid is set '
                'by the grain port volume and that clamp - NOT by the liquid '
                'engine literature band. l_star_achieved is the value this '
                'run actually built.'),
            # v2.6.26: kamara boyunun kullanıcı ezmesinden mi L*'dan mı
            # geldiği görünür olmalı (ezme kabul edilmediyse kullanıcı bunu
            # uyarıdan ve bu alandan anlar).
            'chamber_length_source': getattr(self, 'chamber_length_source',
                                             'l_star_derived'),
            'chamber_length_auto': getattr(self, 'chamber_length_auto',
                                           self.L),
            'design_safety_factor_input': self.design_safety_factor,
            # Hesaba giren hedef ve kaynağı (kullanıcı ya da HRMA varsayılanı).
            'design_safety_factor': structural_design_margin(
                self.design_safety_factor)[1],
            'design_safety_factor_source': safety_factor_source(
                self.design_safety_factor),
            'design_safety_factor_basis': SAFETY_FACTOR_BASIS[
                safety_factor_source(self.design_safety_factor)],
            'nozzle_material': self.nozzle_material,
            'chamber_volume_actual': getattr(self, 'V_c_actual', self.V_c),
            'chamber_volume_actual_m3': getattr(self, 'V_c_actual', self.V_c),
            'chamber_volume_actual_basis': (
                'ACTUAL free volume in m^3 enclosed by the fuel port plus the '
                'pre/post-combustion chambers at the design instant; this is '
                'what L*_achieved is computed from.'),
            
            # Fuel grain
            'port_diameter_initial': self.D_port_initial,
            'port_diameter_final': self.D_port_final,
            'regression_rate': self.r_dot,
            'regression_rate_avg': self.r_dot_avg,
            'g_ox_initial': self.G_ox_initial,
            'g_ox_final': self.G_ox_final,
            
            # Propellant
            'propellant_mass_total': self.m_total,
            'oxidizer_mass': self.m_ox,
            'fuel_mass': self.m_f,                      # YANAN yakıt (performans bütçesi)
            'fuel_mass_loaded': getattr(self, 'm_f_loaded', self.m_f),  # yüklenen (kütle bütçesi)
            'fuel_sliver_fraction': getattr(self, 'fuel_sliver_fraction', 0.0),
            # v3.0.1 kulvar P: artık yakıt GERÇEK alandan (yüklenen = yanan +
            # artık denkliği sınanabilir), artık et ve boyutlandırma kuralı.
            'fuel_mass_residual_kg': getattr(self, 'm_f_residual', None),
            'residual_web_mm': float(self.residual_web) * 1000,
            'grain_sizing_rule': self._grain_sizing_rule_block(),
            
            # Operating conditions
            'chamber_pressure': self.P_c,
            'chamber_temperature': self.T_c,
            # TESLİM EDİLEN süre (bkz. burn_time_basis). Kırpılma yoksa
            # self.t_b ile birebir aynıdır.
            'burn_time': t_etkin if kirpildi else self.t_b,
            'of_ratio': self.OF,

            # O/F kayması (denetim bulgusu #6): port büyüdükçe mdot_f değişir;
            # başlangıç O/F tasarım değeridir, yanma sonu O/F time-marching
            # içindeki anlık mdot_f'den gelir.
            'of_ratio_initial': self.OF,
            'of_ratio_final': self.OF_final,
            'fuel_mass_flow_final': self.mdot_f_final,
            'grain_length': self.L_grain,
            'g_ox_design': self.G_ox_design,

            # Marxman toplam akı (denetim bulgusu #1): regresyon G_total ile
            # hesaplanır; G_ox-only'ye göre düşük-O/F rejiminde daha yüksek
            # (konservatif) r verir.
            'regression_flux_mode': self.flux_mode,
            'g_total_initial': getattr(self, 'G_total_initial', self.G_ox_initial),
            'g_total_final': getattr(self, 'G_total_final', self.G_ox_final),
        }

        # gamma + molecular_weight ÜST SEVİYEDE (Dalga 0, 2026-07-14):
        # Bartz ve lüle tüketicileri artık compositions->chamber'a inmek
        # ya da varsayılana (gamma=1.20, MW=24) düşmek zorunda kalmaz.
        # Öncelik: yanma dengesinin chamber kaydı; yoksa sınıf değerleri
        # (self.gamma, MW = R_evrensel / self.R).
        gamma_top = self.gamma
        mw_top = None
        if getattr(self, 'R', None):
            mw_top = self.combustion_analyzer.R_universal / self.R  # g/mol
        if combustion_results:
            chamber_comp = combustion_results.get(
                'compositions', {}).get('chamber', {})
            gamma_top = chamber_comp.get('gamma', gamma_top)
            mw_top = chamber_comp.get('molecular_weight', mw_top)
        basic_results['gamma'] = gamma_top
        basic_results['molecular_weight'] = mw_top
        # D15/P1B1-07: ÖZGÜL GAZ SABİTİ artık üst seviyede de yayımlanır.
        # ``gamma`` ve ``molecular_weight`` yankılanıyordu, R yankılanmıyordu;
        # oysa R kurucuda bir GİRDİ adı taşıyor (``gas_constant``) ve çözücü
        # tarafından koşulsuz eziliyor. Yankı olmadan uç katmanı "gönderilen
        # ⟷ kullanılan" karşılaştırmasını yapamıyor, dolayısıyla kullanıcıya
        # "bu alan okunmadı" diyemiyordu. Sayı uydurulmuyor: R = R_evrensel /
        # MW, MW yukarıdaki denge kaydının kendi molekül ağırlığıdır.
        basic_results['gas_constant'] = (
            self.combustion_analyzer.R_universal / mw_top
            if mw_top else getattr(self, 'R', None))

        # D15/P1B1-06 — MAKULLÜK KAPILARININ HÜKÜM DEFTERİ yanıta girer.
        # Bkz. __init__ içindeki gerekçe: bu bölgedeki 8 uyarı noktasının
        # 6'sı yalnız ``warnings.warn`` ile sunucu konsoluna gidiyordu.
        # Kayıtlar çevirisizdir (sayı + bant + hüküm) — i18n sözlüğü bu iş
        # kaleminde yazılamaz kapsamdadır ve ham anahtar göstermek
        # çeviriden de kötüdür.
        basic_results['design_gate_checks'] = list(
            getattr(self, 'design_gate_checks', []) or [])

        # --- UQ modu izleri (v2.5.0): atlanan danışma blokları dürüstçe not
        # edilir; ana çıktılar uq_mode'dan ETKİLENMEZ (test kilidi altında).
        if self.uq_mode:
            basic_results['uq_mode'] = True
            if optimum_of is None:
                basic_results['optimum_of_note'] = (
                    'optimum O/F search skipped in uq_mode (advisory output); '
                    'inject precomputed_optimum_of from the nominal run to '
                    'populate optimum_analysis/optimum_of_ratio.'
                )
        # c* verimi raporu: teslim edilen c* basic_results['c_star'] içindedir;
        # teorik değer ayrıca verilir ki verim varsayımı şeffaf kalsın.
        if self.eta_c_star is not None:
            basic_results['eta_c_star'] = self.eta_c_star
            basic_results['c_star_theoretical'] = getattr(
                self, 'C_star_theoretical', self.C_star)
        # C11 — ölçülmüş verimlerin bu motorun port ve art oda ölçüsüyle verdiği
        # band. Kullanılan η DEĞİŞMEZ; band onun nerede durduğunu söyler.
        if not getattr(self, 'uq_mode', False):
            basic_results['combustion_efficiency_band'] = (
                self._combustion_efficiency_band())

        # --- Yayın seyreltmesi (B2-4) --------------------------------------
        # Ölçülen kusur: port 5 mm + t_b 50 s -> thrust_curve 17 317 nokta /
        # 1,29 MB + of_shift_performance 17 317 nokta / 1,28 MB (yanıtın
        # %94'ü). Çözücü adımı DEĞİŞMEZ; yalnız yayımlanan diziler inceltilir
        # ve TEK indeks kümesi iki seriye birden uygulanır — thrust_curve ile
        # of_shift_performance aynı zaman tabanında kalır (seri tutarsızlığı
        # kusuru 8. partide kapatılmıştı, yeniden açılamaz). Zorunlu taşınan
        # örnekler: itki tepesi + tepe basınç (ortak modül) ve O/F ile Isp'nin
        # uç değerleri (aşağıda) — kaymanın zarfı grafikte kaybolmaz.
        # Ortalamalar ve türetilmiş sayılar TAM çözünürlükten hesaplanır.
        _yayin_idx = None
        _yayin_n = 0
        _cozucu_adim_s = None
        if getattr(self, '_thrust_history', None):
            _yayin_n = len(self._thrust_history)
            _zaman_dizisi = np.asarray(self._time_history, dtype=float)
            if _zaman_dizisi.size > 1:
                # Adım beyanı seriden ÖLÇÜLÜR (ayrı bir sabitten kopyalanmaz).
                _cozucu_adim_s = float(np.median(np.diff(_zaman_dizisi)))
            _zorunlu = []
            if self.track_performance and getattr(self, '_of_history', None):
                for _dizi in (self._of_history, self._isp_history):
                    _d = np.asarray(_dizi, dtype=float)
                    if _d.size == _yayin_n and bool(np.isfinite(_d).any()):
                        _m = np.isfinite(_d)
                        _zorunlu.append(int(np.nanargmax(
                            np.where(_m, _d, -np.inf))))
                        _zorunlu.append(int(np.nanargmin(
                            np.where(_m, _d, np.inf))))
            _yayin_idx = _ortak_seyreltme_indeksleri(
                self._thrust_history, pressure=self._pc_history,
                keep=_zorunlu)

        def _seyrelt(dizi):
            # Yalnız itki dizisiyle AYNI uzunluktaki seriler seyreltilir;
            # farklı uzunluk = farklı taban, dokunulmaz (hizalama uydurulmaz).
            if _yayin_idx is None or len(dizi) != _yayin_n:
                return [float(x) for x in dizi]
            return [float(dizi[i]) for i in _yayin_idx]

        # O/F kaymasının performansa etkisi (denetim bulgusu #2): time-marching
        # boyunca anlık O/F'den hesaplanan c*/Isp dizileri ve zaman-ortalamaları.
        if self.track_performance and getattr(self, '_cstar_history', None):
            cstar_hist = self._cstar_history
            isp_hist = self._isp_history
            basic_results['of_shift_performance'] = {
                'time': _seyrelt(self._time_history),
                'of_ratio': _seyrelt(self._of_history),
                'c_star': _seyrelt(cstar_hist),
                'isp': _seyrelt(isp_hist),
                # Ortalamalar TAM çözünürlüklü geçmişten — seyreltmeden ÖNCE.
                'c_star_time_avg': float(np.mean(cstar_hist)) if cstar_hist else self.C_star,
                'isp_time_avg': float(np.mean(isp_hist)) if isp_hist else self.Isp,
                'c_star_design_of': self.C_star,
                'isp_design_of': self.Isp,
                'sampling': _ornekleme_blogu(
                    len(_seyrelt(self._time_history)), _yayin_n or
                    len(self._time_history), _cozucu_adim_s,
                    'the O/F-ratio extremes and the specific-impulse extremes',
                    'time-averaged c*, time-averaged Isp, O/F shift statistics'),
            }

        # İtki-zaman eğrisi (v2.6.26). Katı motorla AYNI sözleşme
        # ({time, thrust, pressure, mass_flow}) kullanılır ki üç sayfa aynı
        # çizim kodunu paylaşabilsin. Değerlerin tamamı zaman-adımlı
        # çözücünün kendi durumundan gelir; şekil verilmez.
        if getattr(self, '_thrust_history', None):
            basic_results['thrust_curve'] = {
                'time': _seyrelt(self._time_history),
                'thrust': _seyrelt(self._thrust_history),
                'pressure': _seyrelt(self._pc_history),
                'mass_flow': _seyrelt(self._mdot_total_history),
                'basis': ('time-marching solution: F = mdot_total(t)*Isp(t)*g0, '
                          'Pc = mdot_total(t)*c_star(t)/(Cd*At) with the same '
                          'throat discharge coefficient the throat was sized '
                          'with (single C_D contract: the mass flow carries '
                          'Cd, the throat area is geometric); the thrust '
                          'coefficient is taken at Pc(t); oxidiser flow '
                          'is constant, fuel flow follows the regressing '
                          'port'),
                'sampling': _ornekleme_blogu(
                    len(_seyrelt(self._time_history)), _yayin_n,
                    _cozucu_adim_s,
                    'the O/F-ratio extremes and the specific-impulse extremes',
                    'total impulse, burn time, average thrust, O/F shift '
                    'statistics, warnings'),
            }

        # Port çapı zaman serisi (3D yanma animasyonu için, metre + saniye).
        # Yanıt boyutunu sınırlamak için ~200 noktaya seyreltilir.
        if getattr(self, '_port_diameter_history', None):
            pt = self._port_time_history
            pd = self._port_diameter_history
            stride = max(1, len(pt) // 200)
            idx = list(range(0, len(pt), stride))
            if idx[-1] != len(pt) - 1:
                idx.append(len(pt) - 1)
            basic_results['port_history'] = {
                'time': [float(pt[i]) for i in idx],
                'port_diameter': [float(pd[i]) for i in idx],
            }
            if self.port_grain is not None:
                # Kesitin animasyonu her portun kendi kalınlığından çizilir.
                basic_results['port_history']['web_mm'] = {
                    ad: [1e3 * w[i] for i in idx]
                    for ad, w in self._port_web_history.items()}

        # --- 1. Nozzle Angles ---
        nozzle_type = self.nozzle_type
        basic_results['nozzle_angles'] = {
            # 3.0.6: açılar ısı zinciriyle TEK kuraldan (_lule_aci_blogu).
            **_lule_aci_blogu(nozzle_type),
            'divergence_efficiency': self.lambda_eff,
            # D15/P1B1-02 — λ'nın C_F'e UYGULANIP UYGULANMADIĞI. Kullanıcı
            # kendi itki katsayısını verirse motor λ'yı hesaba KATMAZ (C_F
            # olduğu gibi kullanılır); λ yine yayımlanır çünkü çizilen lülenin
            # geometrik verimidir, ama iki alan aynı sayıya ait değildir.
            'thrust_coefficient_source': self.CF_source,
            'divergence_efficiency_applied_to_cf': (
                self.CF_source == 'computed_isentropic'),
            # ÖH D21 / P15B1-04 — λ'NIN NEREDEN GELDİĞİ. 'contour_geometry' =
            # lüle panelinin okuduğu AYNI kaynak (bu konturun kendi açısı;
            # bell/parabolikte Rao %80 tablosuyla genişleme oranına bağlı).
            # 'catalogue_constant_expansion_ratio_unresolved' = genişleme
            # oranı hiç çözülemediği için geometri sorulamadı ve katalog
            # sabitine düşüldü; bu düşüş SESSİZ DEĞİLDİR, alan onu söyler.
            'divergence_efficiency_basis': getattr(
                self, 'lambda_basis', None),
        }

        # --- 2. Grain Design ---
        # Grain boyu yakıt üretim kapanışından gelir (denetim bulgusu #6),
        # kamara boyundan DEĞİL: mdot_f = rho_f·π·D_port·L_grain·r_dot
        fuel_length = self.L_grain
        chamber_diameter = self.D_ch
        basic_results['grain_design'] = {
            'grain_type': 'cylindrical_bore',
            'web_thickness_mm': (
                (self.D_port_final - self.D_port_initial) / 2 * 1000
                if self.port_grain is None
                else max(self.port_grain.webs_m.values()) * 1000),
            'port_diameter_initial_mm': self.D_port_initial * 1000,
            'port_diameter_final_mm': self.D_port_final * 1000,
            'grain_length_mm': fuel_length * 1000,
            'grain_outer_diameter_mm': chamber_diameter * 1000,
            # v3.0.1 kulvar P — grain dış zarfı ⟷ son port ⟷ artık yakıt
            # aynı blokta: dış çap NEREDEN geldi (kural + dayanak), artık et
            # ne kadar ve kimin seçimi, yanmadan kalan yakıt ne kadar.
            'residual_web_mm': float(self.residual_web) * 1000,
            'residual_web_source': self.residual_web_source,
            'grain_sizing_rule': self._grain_sizing_rule_block(),
            'fuel_mass_residual_kg': float(self.m_f_residual),
            'fuel_sliver_fraction': float(self.fuel_sliver_fraction),
            # ÖH D37 A2 hibrit · K-8 (CAD B1 H07) — SEGMENT SAYISI UYDURULMAZ.
            # Eskiden 'number_of_segments': max(1, int(L/0,3 m)) yayımlanıyordu:
            # kaynaksız bir 0,3 m kuralı; fiziğe (gerileme, kalış süresi, Kn)
            # hiç girmiyor, ama rapor/CAD/STEP onu "n parçalı tane" diye
            # okuyordu. ÖLÇÜLDÜ (docs/scofield/raw/OH/A2/hibrit/a1/once/
            # ozet.json K3: L = 1520 mm → 5 "segment"; K1 Ornek-H1 511 mm → 1).
            # Hibrit çözücü tek parça, tek portlu tane modeller; segmentleme
            # MODELLENMEZ → alan yayımlanmaz, yokluğu adıyla beyan edilir.
            # Tüketiciler fail-closed: step_export._grain_segment_plan → None
            # (tek parça + künye, artık doğru), app.js reportNum → '—',
            # cad_visualization → NOT_AVAILABLE_SPEC, visualization → 1.
            'segmentation': 'not_modelled',
            'segmentation_basis': (
                'the hybrid solver models one continuous single-port grain; '
                'it does not size grain segments, so no number_of_segments / '
                'segment_length_mm is published. The former segment count '
                'max(1, int(L/0.3 m)) had no source and entered no physics.'),
            'inhibitor': 'outer_surface',
            'L_over_D': fuel_length / chamber_diameter if chamber_diameter > 0 else 0,
        }
        if self.port_layout_echo is not None:
            # V310 G3: istenen düzen (proje ve ekran geri okur) ve — kesit tek
            # daire değilse — çözülen kesit. Ölçüler port nesnesinindir.
            basic_results['grain_design']['port_layout'] = (
                self.port_grain.block() if self.port_grain is not None else
                {'status': 'ok', 'request': dict(self.port_layout_echo),
                 'shape': 'single_circular'})
        if self.port_grain is not None:
            basic_results['grain_design'].update(
                grain_type='port_layout',
                segmentation_basis=(
                    'the hybrid solver models one continuous grain with the '
                    'selected port layout; it does not size grain segments, '
                    'so no number_of_segments / segment_length_mm is '
                    'published.'))
            # Sözleşme adı: boyutlandırmanın bütün bloğu (ekranda "Yakıt şekli").
            basic_results['grain_geometry'] = dict(
                self.port_grain.sizing.block,
                outer_diameter_mm=self.port_grain.outer_diameter_m * 1e3)
            basic_results['port_count_basis'] = (
                'number of fuel ports of the selected port layout '
                '(grain_design.port_layout).')
            basic_results['port_diameter_basis'] = (
                'hydraulic diameter 4 A / P of all ports of the selected '
                'layout; the flow area and the burning perimeter are in '
                'grain_design.port_layout')

        # --- 3. Injector Design ---
        # Gerçek tasarım: injector_design modülü (docs/10_Enjektor_ARGE.md).
        # N2O'da Dyer NHNE iki-faz debisi, Cd gerekçesi, delik planı, SMD,
        # chug/flip kontrolleri. Modül hata verirse eski basit Bernoulli
        # hesabına düşülür (hesap zinciri kırılmaz).
        delta_P_inj = self._inj_delta_P  # bar (stored from _design_fuel_grain)
        rho_ox = self._inj_rho_ox        # kg/m³
        try:
            if getattr(self, 'oxidizer_phase', None) == 'gas':
                # V306/HİBRİT-MODEL (M-HIBRIT-10): devre sıvı besleme
                # modelidir; gaz için delik planı üretilmez (aşağıdaki
                # 'not_analyzed' yolu, adlı gerekçe).
                raise GasPhaseFeedNotModelled(GAS_PHASE_FEED_NOT_MODELLED)
            from hrma.engines.injector_design import (
                design_injector, PINTLE_EQUIVALENT_ORIFICE_PLAN_BASIS,
                COAXIAL_EQUIVALENT_ORIFICE_PLAN_BASIS)
            inj_spec = {
                'motor_type': 'hybrid',
                # v2.5.2: kullanıcının seçtiği enjektör tipi (eskiden sabit
                # 'showerhead' idi, seçim sonucu hiç etkilemiyordu)
                # v2.6.26: ARAYÜZ SÖZCÜĞÜ İLE MODÜL SÖZCÜĞÜ AYRIYDI. Arayüz
                # 'impingement' / 'coaxial' gönderiyor, bu modül
                # 'like_impinging' / 'gas_gas_coaxial' bekliyor. Eşleme
                # olmadığı için beş enjektör tipinin İKİSİNDE çağrı
                # ValueError atıyor ve aşağıdaki yedek yola düşülüyordu —
                # yedek yol da 12 delikli showerhead SABİTİ üretiyordu.
                # Yani pintle-dışı iki tipte kullanıcı, seçtiği tipin
                # etiketini taşıyan uydurma bir showerhead sonucu görüyordu.
                'injector_type': INJECTOR_TYPE_TO_MODULE.get(
                    self.injector_type, self.injector_type),
                'mdot_ox': self.mdot_ox,
                'rho_ox': rho_ox,
                'Pc_bar': self.P_c,
                # ÖH D26 / P14M2-05: yedek dal da ÇIPLAK 0,20 taşıyordu —
                # aynı sayının ikinci kopyası. Tek kaynaktan okunur.
                'dp_ratio_ox': (delta_P_inj / self.P_c if self.P_c > 0
                                else CHUG_DP_RATIO_RECOMMENDED),
            }
            # V301/E1 — PINTLE EZMELERİ DEVRE ÇÖZÜCÜSÜNE GİRDİ. Kullanıcının
            # sabitlediği ölçüler (D_p, anülüs boşluğu, delik sayısı/çapı,
            # L_s, gövde dış çapı, ikincil delik kipi, teğet açı) KANON
            # geometrinin tek çözücüsüne (``resolve_pintle_geometry``) gider;
            # ekran bloğu ayrıca türetmez. Uç (``/calculate``) onları motor
            # kurulduktan sonra ``pintle_geometry_inputs`` özniteliğine koyar
            # (kurucu imzası bu kulvarda değişmedi). Yoksa anahtar konmaz ve
            # çözücü akıştan boyutlandırır (varsayılan yol bit-aynı).
            self.pintle_geometry_error = None
            self.injector_element_error = None
            if (inj_spec['injector_type'] == 'pintle'
                    and getattr(self, 'pintle_geometry_inputs', None)):
                inj_spec['pintle'] = dict(self.pintle_geometry_inputs)
            # v2.6.26 — DEŞARJ KATSAYISI ARTIK GEOMETRİDEN GELİYOR.
            # Devre çözücüsü Cd'yi discharge_coefficient(giriş, L/D) ile
            # ZATEN seçiyordu, ama hibrit sözlüğü ne 'inlet_ox' ne
            # 'orifice_length_m' anahtarını taşıdığı için her koşuda
            # giriş='sharp', L/D=4,0 varsayımına düşülüyor ve Cd 0,78'de
            # SABİT kalıyordu (17/17 koşu). Cd doğrudan delik alanına girer
            # (A = ṁ/(Cd·√(2ρΔP))): tablonun 0,63-0,92 bandı uçtan uca
            # ~%46 alan farkı demektir. Plaka kalınlığı arayüzde ZATEN var.
            # V310: bu sayı ORİFİS boyudur. Kalın plakada orifis arkadan
            # havşayla bu boyda bırakılır; plakanın eti ayrıca boyutlanır
            # (``_injector_plate_block``).
            if self.injector_plate_thickness:
                inj_spec['orifice_length_m'] = self.injector_plate_thickness
            if self.injector_orifice_inlet:
                inj_spec['inlet_ox'] = self.injector_orifice_inlet
            # v2.6.27 parti 31 — KULLANICININ Cd'si devre çözücüsüne GİRDİ.
            # Verilmezse anahtar hiç konmaz (çözücü tabloyu kullanır ve
            # gerekçesini yazar); verilirse ṁ = Cd·A·√(2ρΔP) cebri Cd'yi
            # doğrudan alır, sonradan ölçekleme YAPILMAZ. Plaka kalınlığı da
            # verilmişse L/D yinelemesi devre dışı kalır: kullanıcının ölçtüğü
            # Cd, tablodan türetilen Cd'yi EZER (ölçüm > korelasyon) ve bu
            # 'user_cd' beyanıyla görünür olur.
            if self.injector_cd_input is not None:
                inj_spec['cd'] = self.injector_cd_input
            ox_name = (getattr(self, 'oxidizer_type', None) or 'n2o').lower()
            if ox_name == 'n2o':
                # Tank sıcaklığı v2.5.2'de motor girdisi; verilmezse doymuş
                # depolama varsayımı — tank_blowdown bloğuyla AYNI adlı
                # sabitten (v2.6.27: 293,15 literali merkezileşti; iki modül
                # farklı varsayılan sıcaklık kullanamaz).
                inj_spec['fluid_ox'] = 'n2o'
                inj_spec['T_ox_K'] = (self.tank_temperature
                                      if self.tank_temperature is not None
                                      else TANK_TEMPERATURE_DEFAULT_K)
            # v3.0.1 (kulvar T) — KULLANICI TANK BASINCI DEVREYE BAĞLANDI.
            # P₁ = P_tank − ΔP_hat (hat kaybı modellenmiyor → P₁ = P_tank,
            # beyanlı) devre çözücüsüne ``p_feed_bar`` olarak gider; ΔP_enj =
            # P₁ − P_c çözücüde kurulur. Takviyeli N₂O'da giriş aşırı
            # soğutulmuştur: sıvı yoğunluğu (P₁, T) sıkıştırılmış sıvı hâlinde
            # sorulur (``n2o_inlet_liquid_density``). Kendinden basınçlı /
            # tasarım-ΔP kiplerinde bu dal ÇALIŞMAZ (bit-aynı).
            _rho_giris_kunyesi = None
            if self._user_tank_feed is not None:
                inj_spec['p_feed_bar'] = float(
                    self._user_tank_feed['injector_inlet_pressure_bar'])
                if ox_name == 'n2o':
                    inj_spec['rho_ox'], _rho_giris_kunyesi = \
                        n2o_inlet_liquid_density(inj_spec['T_ox_K'],
                                                 inj_spec['p_feed_bar'])
            # Oda gazı yoğunluğu (SMD için): T_c ve MW = R_evrensel/R_spesifik
            if getattr(self, 'T_c', None) and getattr(self, 'R', None):
                inj_spec['T_c_K'] = self.T_c
                inj_spec['mw_gas'] = R_UNIVERSAL / self.R
            # V301/E2 — PİNTLE DIŞI ELEMAN GİRDİLERİ DEVREYE GİRDİ. Çarpışmalı
            # (çift sayısı, delik çapı, açı) ve swirl (hedef yarı açı, oda
            # çapı, teğet giriş sayısı) girdileri uç (/calculate) tarafından
            # ``injector_element_inputs`` özniteliğine konur; benzer-akışkan
            # çift planı her zaman ÇİFT sayıda deliktir (modül sonu).
            detail = eleman_girdileriyle_tasarla(
                inj_spec, getattr(self, 'injector_element_inputs', None))
            if detail.get('status') != 'success':
                raise ValueError(detail.get('error', 'enjektör tasarım hatası'))
            oxc = detail['ox_circuit']
            basic_results['injector_design'] = {
                # Kullanıcının SEÇTİĞİ ad birincil; modülün iç sözcüğü ayrı
                # alanda verilir (eşleme yapıldığında kullanıcı 'impingement'
                # seçip sonuçta 'like_impinging' görmemeli).
                'injector_type': self.injector_type,
                'model_injector_type': detail['injector_type'],
                # V301/E1: pintle'da KANON geometri (devre çözücüsünün
                # ``pintle_geometry``si) özet blokta da durur; aşağıdaki
                # delik sayısı/çapı devrenin EŞDEĞER düz orifis planıdır
                # (Cd ve toplam alan onunla çözülür) ve beyanı yanındadır.
                # Pintle dışı tiplerde anahtar HİÇ konmaz (yanıt bit-aynı).
                **({'pintle_geometry': dict(detail['pintle_geometry']),
                    'orifice_plan_basis': PINTLE_EQUIVALENT_ORIFICE_PLAN_BASIS}
                   if detail.get('pintle_geometry') is not None else {}),
                # V301/H2: koaksiyelde de kanon geometri özet blokta; delik
                # planı devrenin eşdeğer düz orifis planıdır (beyanlı).
                **({'coaxial_geometry': dict(detail['coaxial_geometry']),
                    'orifice_plan_basis':
                        COAXIAL_EQUIVALENT_ORIFICE_PLAN_BASIS}
                   if detail.get('coaxial_geometry') is not None else {}),
                'oxidizer_flow_rate_kg_s': self.mdot_ox,
                'injection_velocity_m_s': oxc['velocity_m_s'],
                'number_of_orifices': oxc['n_orifices'],
                'orifice_diameter_mm': oxc['orifice_d_mm'],
                'injection_pressure_drop_bar': oxc['delta_p_bar'],
                'manifold_diameter_mm': oxc['manifold']['d_mm'],
                'discharge_coefficient': oxc['cd'],
                # v2.6.26 — ÖZET BLOK SAYIYI GEREKÇESİZ KOPYALIYORDU.
                # Aynı yanıtta injector_design_detail.ox_circuit.cd_basis
                # Cd'nin nereden geldiğini (giriş geometrisi + L/D tablosu)
                # zaten yazıyor; özet blok yalnız sayıyı taşıyordu ve orada
                # 0,78 gerekçesiz bir sabit gibi duruyordu. Metin YENİDEN
                # YAZILMAZ, TEK kaynaktan (devre çözücüsü) okunur — iki yerde
                # iki farklı gerekçe olamaz.
                'discharge_coefficient_basis': oxc.get('cd_basis'),
                # v2.6.27 parti 31 — AD ÇAKIŞMASININ kapanış beyanı.
                # Kullanıcı Cd göndermediyse None (uydurma beyan yok);
                # gönderdiyse {'value','applied','basis'} ile UYGULANDI mı
                # sorusunu adıyla yanıtlar. Sözlük devre çözücüsünden
                # OLDUĞU GİBİ taşınır — motor tarafında ikinci bir gerekçe
                # metni YAZILMAZ (tek kaynak).
                'discharge_coefficient_input': detail.get('user_cd'),
                'total_injector_area_mm2': oxc['total_area_mm2'],
                # ÖH D37 A2 hibrit · YB-04 (OH-ON-01 §6) — BESLEME BASINCININ
                # KAYNAĞI BEYANLI. ÖLÇÜLDÜ (docs/scofield/raw/OH/A2/hibrit/a1/
                # once/ozet.json K2/K4): N₂O devresi P₁ = P_sat(T_tank) alır;
                # isteğin ``tank_pressure`` alanı bu devreye HİÇ girmez
                # (50 → 80 bar: enjektör yaprakları bit-aynı, yalnız yankı
                # alanları değişir). ``p_feed_bar`` verilseydi Ornek-H1'de
                # ΔP 30,543 → 30,000 bar, d 2,1115 → 2,1201 mm olurdu —
                # yayımlanan sayı değişir → Berke kararı (Sunum 2). Bugün
                # sayı DEĞİŞMEZ; P₁ = Pc + ΔP özdeşliğiyle okunur ve kaynağı
                # adıyla söylenir (sessiz yok sayma biter).
                'feed_pressure_bar': (float(self.P_c)
                                      + float(oxc['delta_p_bar'])),
                # v3.0.1 (kulvar T): kullanıcı tank basıncı kipinde kaynak
                # ve gerekçe o kipin kendi beyanıdır; diğer iki kipin değeri
                # ve metni bayt bayt aynı kalır.
                'feed_pressure_source': (
                    FEED_PRESSURE_SOURCE_USER_TANK
                    if self._user_tank_feed is not None else
                    FEED_PRESSURE_SOURCE_N2O_SAT
                    if inj_spec.get('fluid_ox') == 'n2o'
                    else FEED_PRESSURE_SOURCE_DESIGN_DP),
                'feed_pressure_basis': (
                    user_tank_feed_basis(self._user_tank_feed, ox_name)
                    if self._user_tank_feed is not None else
                    'P_1 = P_c + delta_p of the injector circuit solution. '
                    + ('For self-pressurised N2O the circuit takes P_1 = '
                       'P_sat(T_tank) from the saturation table; '
                       if inj_spec.get('fluid_ox') == 'n2o' else
                       'The circuit takes P_1 = P_c*(1 + dp_ratio) from the '
                       'design pressure-drop ratio; ')
                    + 'the request\'s tank_pressure field is NOT an input '
                    'of this circuit (measured: changing it leaves the '
                    'injector solution bit-identical). Feeding an externally '
                    'supplied tank pressure into the circuit would change '
                    'the published pressure drop and orifice plan, so it is '
                    'not done silently here.'),
            }
            if self._user_tank_feed is not None:
                basic_results['injector_design'].update(
                    user_tank_feed_fields(self._user_tank_feed, oxc,
                                          inj_spec, _rho_giris_kunyesi))
            # V301/E2: benzer-akışkan çift planının künyesi (yalnız o tipte).
            if detail.get('element_plan') is not None:
                basic_results['injector_design']['element_plan'] = dict(
                    detail['element_plan'])
            basic_results['injector_design_detail'] = detail
        except Exception as _inj_err:
            # v2.6.26 — UYDURMA YEDEK KALDIRILDI.
            #
            # Eski yedek yol, devre modeli hata verdiğinde şu SABİTLERİ
            # üretiyordu: n_orifices = 12 ("typical showerhead pattern"),
            # Cd = 0.65 ve manifold çapı = 2 x başlangıç port çapı. Bu
            # sayıların hiçbiri kullanıcının seçtiği enjektör tipinden
            # gelmiyordu; yine de sonuç ``injector_type`` alanında
            # kullanıcının seçimiyle ETİKETLENİYORDU. Yani pintle/swirl
            # dışındaki iki tipte kullanıcı, "coaxial" yazan bir 12 delikli
            # showerhead görüyordu. Uyarı yalnız ``warnings.warn`` ile
            # sunucu günlüğüne gidiyordu; ekranda hiçbir iz yoktu.
            #
            # Yeni sözleşme: delik planı üretilemiyorsa ÜRETİLMEZ. Blok
            # 'status: not_analyzed' ile ve nedeniyle döner, uyarı
            # kullanıcıya ULAŞIR. Geometri uydurmak, geometri vermemekten
            # daha kötüdür — kullanıcı bu sayıları imalata götürüyor.
            # V301/E1: kullanıcının pintle ölçüsü geçersiz/tutarsızsa hata
            # adlı alanlarıyla saklanır; uç onu 422'ye çevirir (motor bloğu
            # yine 'not_analyzed' olur, sayı uydurulmaz).
            from hrma.engines.injector_design import (
                PintleGeometryInputError, ElementPlanInputError)
            if isinstance(_inj_err, PintleGeometryInputError):
                self.pintle_geometry_error = _inj_err
            if isinstance(_inj_err, ElementPlanInputError):
                self.injector_element_error = _inj_err
            self._fallback_used.append('injector_design_detail')
            if isinstance(_inj_err, GasPhaseFeedNotModelled):
                self.design_warnings.append(_w(
                    'warn.hybrid.gas_phase_feed_not_modelled', 'warning'))
            else:
                self.design_warnings.append(_w(
                    'warn.hybrid.injector_detail_unavailable', 'warning',
                    injector_type=self.injector_type,
                    reason=str(_inj_err)[:200]))
            basic_results['injector_design'] = {
                'status': 'not_analyzed',
                'injector_type': self.injector_type,
                'reason': (f'the detailed injector circuit model could not '
                           f'size this injector: {_inj_err}'),
                # Cozucunun GERCEKTEN hesapladiklari korunur; uydurulan
                # (delik sayisi, delik capi, manifold capi, Cd) verilmez.
                'oxidizer_flow_rate_kg_s': self.mdot_ox,
                'injection_pressure_drop_bar': delta_P_inj,
            }

        # --- 4. Design Summary ---
        # Total motor length estimate: chamber + convergent + divergent sections
        conv_half_angle = basic_results['nozzle_angles']['convergent_half_angle_deg']
        div_half_angle = basic_results['nozzle_angles']['divergent_half_angle_deg']
        L_conv = (chamber_diameter / 2 - self.d_t / 2) / np.tan(np.radians(conv_half_angle))
        # D15/P1B2-02 — YAYIMLANAN IRAKSAK BOY, ÇİZİLEN KONTURUN BOYUDUR.
        # ÖLÇÜLDÜ (docs/scofield/raw/OH/D15/hibrit/a1/once.json; 3 kN,
        # Pc = 30 bar, ε = 8, yalnız nozzle_type değişiyor):
        #   conical   102,5423 ⟷ kontur 102,5423 mm   (%0,00)
        #   bell      141,1969 ⟷ kontur  84,3150 mm   (+%67,46)
        #   parabolic 141,9794 ⟷ kontur  87,5476 mm   (+%62,17)
        # Kök: L_div burada SABİT yarı açıdan türetiliyordu ve o açı
        # bell/parabolik için 11,0° yazılıydı (nozzle_angles satırı), oysa
        # konturun kendi kaydı throat_angle = 23,5° / exit_angle = 14,0°.
        # Bell konturunda "yarı açı" diye tek bir sayı YOKTUR; açıdan boy
        # türetmek tanım gereği yanlış. Sonuç: design_summary 141,20 mm
        # yayımlarken STL/STEP/DXF, 2B kesit, 3B sahne ve Bartz istasyonları
        # 84,32 mm'lik konturu kullanıyordu — atölyeye giden boy ile ihraç
        # edilen katı 56,88 mm ayrışıyordu.
        # Artık ÇÖZÜCÜNÜN konturu tek kaynaktır; kontur yoksa koni bağıntısı
        # kullanılır ve kaynağı ADIYLA beyan edilir (uydurma yedek yok).
        L_div_kontur_mm = None
        if isinstance(nozzle_results, dict):
            _kont = (nozzle_results.get('contour') or {})
            _div = (_kont.get('divergent') or {}) if isinstance(_kont, dict) else {}
            try:
                _v = float(_div.get('length'))
                if np.isfinite(_v) and _v > 0.0:
                    L_div_kontur_mm = _v
            except (TypeError, ValueError):
                L_div_kontur_mm = None
        if L_div_kontur_mm is not None:
            L_div = L_div_kontur_mm / 1000.0
            L_div_source = 'solver (nozzle_contour.divergent.length)'
        else:
            L_div = (self.d_e / 2 - self.d_t / 2) / np.tan(np.radians(div_half_angle))
            L_div_source = (
                f'derived from the published divergent half angle '
                f'({div_half_angle:.1f} deg) because the nozzle solver did '
                f'not return a contour in this run; exact for a cone, an '
                f'approximation for contoured nozzles')
        total_motor_length = self.L + L_conv + L_div
        # Total mass estimate: propellant + dry mass (~25% of propellant for small motors)
        # v2.6.26 — KURU KÜTLE ARTIK GEOMETRİDEN HESAPLANIYOR.
        #
        # Burada `dry_mass_est = 0.25 * m_total` yazıyordu: itergaç kütlesinin
        # dörtte biri alınan bir başparmak kuralı. Kullanıcının cidar
        # kalınlığından, malzemesinden ve motorun kendi geometrisinden
        # TAMAMEN kopuktu — ölçüldü: cidar 3 mm'den 20 mm'ye çıkarıldığında
        # bu sayı 1,366 kg'da SABİT kaldı, malzeme değişimi de etkilemedi.
        # Aynı koşuda CAD kütle dökümü gerçek geometri × yoğunlukla
        # 32,02 kg veriyordu; iki sayı 23 KAT farklıydı ve ikisi de "kuru
        # kütle" adıyla kullanıcıya gösteriliyordu. İtki/ağırlık oranı bu
        # sayıdan çıktığı için uçuş bütçesi de yanlış oluyordu.
        #
        # Yeni davranış: yapısal analizin hesapladığı GERÇEK kamara kütlesi
        # kullanılır. Yapısal sonuç yoksa sayı UYDURULMAZ — None döner ve
        # nedeni beyan edilir (0 yazmak "kütlesiz motor" demek olurdu).
        dry_mass_est = None
        dry_mass_basis = 'structural analysis not available'
        try:
            weight = (structural_results or {}).get('weight_analysis') or {}
            for key in ('total_mass', 'total_weight', 'total_structural_mass'):
                candidate = weight.get(key)
                if candidate is not None and np.isfinite(float(candidate)):
                    dry_mass_est = float(candidate)
                    # FAZ 5 / H4-7 — bu metin motorun kuru kütlesinin
                    # KAPSAMINI yanlış anlatıyordu ("real geometry" diyor ama
                    # lüle payı %30 başparmak kuralı, enjektör ise hiç yok).
                    # Ölçüm (2 kN N2O/HTPB hibrit): aynı yanıtta İKİ ayrı
                    # "kuru kütle" var ve %22,8 ayrışıyorlar:
                    #   structural...weight_analysis.total_weight  16,8366 kg
                    #       kamara + kapaklar + %30-kuralı lüle, ENJEKTÖR YOK
                    #   cad_design...mass_breakdown.total_dry_mass 13,7130 kg
                    #       kamara + ÇİZİLEN lüle + enjektör, KAPAKLAR YOK
                    # OTORİTE burada BEYAN edilir: uçuş zinciri (.eng dosyası,
                    # yörünge, T/W) yapısal analizin toplamını kullanır, çünkü
                    # kapakları ve kullanıcının gerçek cidar kalınlığını içeren
                    # tek toplam odur. Lüle KÜTLESİ için otorite ise çizilen
                    # katıdır (bkz. openrocket_integration.dry_mass_
                    # reconciliation) — %30 kuralı kaynağında "ESTIMATE"
                    # olarak beyanlıdır.
                    dry_mass_basis = (
                        'AUTHORITATIVE dry mass for the flight chain (.eng, '
                        'trajectory, T/W): structural_analysis.weight_analysis'
                        '.total_weight = chamber shell (real wall thickness x '
                        'material density) + end closures + nozzle. SCOPE '
                        'LIMITS: the nozzle share is a 30%-of-chamber rule of '
                        'thumb (see nozzle_weight_basis), and the injector is '
                        'NOT included. The CAD mass breakdown '
                        '(cad_design.performance_summary.mass_breakdown.'
                        'total_dry_mass) is a DIFFERENT total: it uses the '
                        'as-drawn nozzle and the injector but omits the '
                        'closures, so the two do not agree.')
                    break
        except (TypeError, ValueError, AttributeError):
            dry_mass_est = None
        # F3-2 (bebek-Scofield): KÜTLE bütçesi YÜKLENEN değerlerle kurulur.
        # Eski satır self.m_total (= yüklenen oksitleyici + YANAN yakıt)
        # kullanıyordu: yanmayan sliver (grain'in kamara cidarına dökülen ama
        # web tükenince yanmadan kalan kısmı) araçta UÇAR ama toplam kütlede
        # SAYILMIYORDU — ölçüldü (örnek 3 kN motor): 97,2327 kg yayımlanırken
        # gerçek yüklü kütle 102,4798 kg (fark 5,247 kg = sliver, %5,1).
        # Aynı yanıtın oxidizer_mass_basis alanı kuralı zaten yazıyordu:
        # "The mass budget must use the loaded value, the performance budget
        # the consumed one." dry_mass_basis bu alanı uçuş zinciri (T/W, araç
        # bütçesi) için YETKİLİ ilan ettiğinden yüklenen taraf seçildi;
        # yanan-yakıt bütçesi fuel_mass / propellant_mass_total alanlarında
        # ayrıca durur.
        _m_f_yuklu = float(getattr(self, 'm_f_loaded', self.m_f))
        total_mass = (float(self.m_ox) + _m_f_yuklu + dry_mass_est
                      if dry_mass_est is not None else None)

        # --- T60 kalıntısı (v2.6.27): "toplam motor boyu" İKİ tanımla
        # geziyordu. total_motor_length (yukarıda) kamara + yakınsak +
        # ıraksak toplamıdır ve ÖN KAPAĞI İÇERMEZ; 3B görünümün "L" etiketi
        # ise kapak DAHİL ölçer (motor_viz3d.js: zExit + capT). Aynı ad
        # altında iki tanım, atölyede yanlış boy demektir. İki büyüklük de
        # AÇIK adla ve beyanla yayımlanır; eski alan geriye uyum için kalır.
        # Kapak boyu UYDURULMAZ: yapısal kapak analizinin gerçekten
        # boyutlandırdığı eksenel kalınlık (head_thickness_used_mm) yoksa
        # kapaklı boy None kalır ve beyanı nedenini söyler.
        #
        # V301 CAD-2 kalem 7 (NK-6, NK-6 ek, 27 Eki) — TEK TANIM: toplam boy
        # = ÇİZİLEN ön kapak + kamara + yakınsak + ıraksak. ÖLÇÜLDÜ (örnek
        # hibrit, docs/scofield/raw/OH/V301/bilinen/cad2/once_k7.json): kapak
        # head_thickness_used_mm'den (önerilen DİŞLİ kapağın cidar kalınlığı,
        # 3,58 mm — eksenel boy bile değil) alınıyordu; CAD/STEP/STL ve 3B
        # sahne DÜZ kapak çizer (flat_head_thickness 13,63 mm), Motor Kesiti
        # kendi kesrini (min(max(1,6·t, 8), 0,3·r + 8)) çiziyordu: aynı motor
        # 1163,8 / 1173,8 / kesit sayısı. Kapak artık ÇİZİLEN düz kapaktır
        # (end_cap_analysis.head_thickness_field_by_type['flat'] -> düz kapak
        # kalınlığı; çizim katmanları aynı alanı okur).
        cap_len_m = None
        try:
            _ec = (structural_results or {}).get('end_cap_analysis') or {}
            _alanlar = _ec.get('head_thickness_field_by_type') or {}
            _duz_alan = (_alanlar.get('flat') if isinstance(_alanlar, dict)
                         else None) or 'flat_head_thickness'
            _cap_mm = _ec.get(str(_duz_alan).rsplit('.', 1)[-1])
            if _cap_mm is not None and np.isfinite(float(_cap_mm)) \
                    and float(_cap_mm) > 0:
                cap_len_m = float(_cap_mm) / 1000.0
        except (TypeError, ValueError, AttributeError):
            cap_len_m = None
        total_motor_length_with_caps = (
            total_motor_length + cap_len_m if cap_len_m is not None else None)

        # --- Tasarım durumu: beyan kanalını OKUYAN kapı (Faz 4B, bulgu B1) ---
        # Burada koşulsuz 'OPTIMIZED' yazıyordu. Kurucudaki :223-227 yorumu
        # "design_summary.status bu bayrağı okur" diyordu ama okuyan yoktu:
        # ölçüldü (2 Ağustos 2026), itki/süre verilmeden koşulan hibritte
        # _defaults_used = ['nozzle_material', 'thrust', 'burn_time'] dolu,
        # status yine 'OPTIMIZED'. Aynı ölü kanal :1930'da bir kez daha
        # bildirilmişti (erken web tükenmesi de status'a girmiyordu).
        #
        # Hibritte GERÇEK bir tasarım eniyileyicisi ÇALIŞMAZ: find_optimum_of_ratio
        # yalnız danışma amaçlıdır, sonucu 'optimum_analysis' olarak raporlanır ve
        # tasarım O/F'sini DEĞİŞTİRMEZ (bkz. bu fonksiyonda optimum_of'un tek
        # kullanımı: :2568 civarı rapor alanları). Bu yüzden hibrit motorun en iyi
        # durumu 'CALCULATED'tir; 'OPTIMIZED' hiçbir koşulda üretilmez.
        durum_gerekce = []
        durum = DESIGN_STATUS_CALCULATED
        defaults_used = list(getattr(self, '_defaults_used', []) or [])
        fallbacks_used = list(getattr(self, '_fallback_used', []) or [])
        if defaults_used:
            durum = _worst_design_status(
                durum, DESIGN_STATUS_ESTIMATED_WITH_DEFAULTS)
            durum_gerekce.append(
                'critical inputs were not supplied and fall back to built-in '
                'defaults: ' + ', '.join(defaults_used))
        if fallbacks_used:
            # Alt modül çöküp yedek yola düşmek de "tam çözüm" değildir.
            durum = _worst_design_status(
                durum, DESIGN_STATUS_ESTIMATED_WITH_DEFAULTS)
            durum_gerekce.append(
                'a sub-model failed and a fallback path was used: '
                + ', '.join(fallbacks_used))
        if getattr(self, '_web_exhausted', False):
            # Port çapı sınırına yanma süresi dolmadan ulaşıldı: istenen
            # yanma süresi TUTTURULAMADI (bkz. :1930 yorumu).
            durum = _worst_design_status(durum, DESIGN_STATUS_TARGET_NOT_MET)
            durum_gerekce.append(
                f'the fuel web was exhausted at '
                f'{float(getattr(self, "t_burn_effective", self.t_b)):.3f} s, '
                f'before the requested burn time of {float(self.t_b):.3f} s')

        # Listeler ÜST DÜZEYDE de yayımlanır: arayüz ve dış tüketiciler
        # (PDF/CAD/export) design_summary'ye inmeden bakabilsin.
        basic_results['defaults_used'] = defaults_used
        basic_results['fallbacks_used'] = fallbacks_used

        basic_results['design_summary'] = {
            'title': f'{self.motor_name or "Hybrid Motor"} - Design Summary',
            'status': durum,
            # Durumun NEDEN o etiket olduğu okunabilir olmalı; etiketin tek
            # başına gezinmesi bu bulgunun ta kendisiydi.
            'status_basis': (durum_gerekce if durum_gerekce else
                             ['all critical inputs were supplied by the user; '
                              'no optimiser is applied to a hybrid design, so '
                              'the best attainable status is '
                              + DESIGN_STATUS_CALCULATED]),
            'defaults_used': defaults_used,
            'fallbacks_used': fallbacks_used,
            'key_dimensions': {
                'chamber_diameter_mm': chamber_diameter * 1000,
                'chamber_length_mm': self.L * 1000,
                'nozzle_throat_diameter_mm': self.d_t * 1000,
                'nozzle_exit_diameter_mm': self.d_e * 1000,
                'total_motor_length_mm': total_motor_length * 1000,
                # T60: eski alanın kapsamı adında görünmüyordu; iki açık ad.
                'total_motor_length_chamber_nozzle_mm':
                    total_motor_length * 1000,
                'total_motor_length_with_caps_mm': (
                    total_motor_length_with_caps * 1000
                    if total_motor_length_with_caps is not None else None),
                'forward_closure_length_mm': (
                    cap_len_m * 1000 if cap_len_m is not None else None),
                'total_motor_length_basis': (
                    'total_motor_length_chamber_nozzle_mm (= the legacy '
                    'total_motor_length_mm) is chamber + convergent + '
                    'divergent nozzle sections and EXCLUDES the forward '
                    'closure (end cap). total_motor_length_with_caps_mm '
                    'is THE total motor length: forward closure + chamber + '
                    'convergent + divergent, where the forward closure is '
                    'the FLAT head the drawings draw (STEP/STL/DXF, Motor '
                    'Cross-Section, 3D view), its thickness '
                    'end_cap_analysis.flat_head_thickness from the '
                    'structural end-cap analysis (when the analysis '
                    'recommends a dished head, the drawn flat head is still '
                    'what this length counts); the aft end of a hybrid is '
                    'the nozzle itself, no separate aft cap length exists.'
                    + ('' if cap_len_m is not None else
                       ' with_caps is None because the structural end-cap '
                       'analysis is unavailable in this run; the length is '
                       'not estimated.')),
                'total_mass_kg': total_mass,
                # F3-2: kütle bütçesi tanımı ADIYLA — tüketici (T/W, araç
                # bütçesi, rapor) hangi kütleyi okuduğunu bilmek zorunda.
                'total_mass_basis': (
                    'LOADED lift-off mass: dry mass + LOADED oxidizer '
                    '(oxidizer_mass) + LOADED fuel grain (fuel_mass_loaded, '
                    'which includes the unburnt sliver that flies as dead '
                    'weight). The mass budget uses loaded values; the '
                    'performance budget uses the consumed ones (fuel_mass, '
                    'oxidizer_mass_consumed_kg) - same rule as '
                    'oxidizer_mass_basis.'),
                'dry_mass_estimate_kg': dry_mass_est,
                # Kütlenin nereden geldiği görünür olmalı: eskiden bu alan
                # bir başparmak kuralıydı ve kullanıcı bunu bilmiyordu.
                'dry_mass_basis': dry_mass_basis,
            },
            # D15/P1B2-01 — ÖZET MANŞETLE AYNI SAYIYI YAYIMLAR.
            # ÖLÇÜLDÜ (docs/scofield/raw/OH/D15/hibrit/a1/once.json; 3 kN
            # N2O/HTPB, burn_time = 40 s, port 50 mm, kamara 70 mm):
            # burn_time_clipped = True iken üst düzey burn_time = 2,8000 s
            # ⟷ design_summary.performance.burn_time_s = 40,0000 s
            # (+%1328,57); üst düzey total_impulse = 8391,7 Ns ⟷ özet
            # 120000,0 Ns (+%1329,98 = 14,3 kat). Aynı yanıt
            # status = TARGET_NOT_MET diyor ve warn.hybrid.web_exhausted_early
            # taşıyordu; özet bloğunda tek bir *_basis alanı yoktu. Panelin
            # "Design Summary" tablosu (app.js designSummarySection) BU
            # bloktan besleniyor, aynı sayfadaki itki-zaman eğrisi ise 2,8
            # s'de bitiyordu — tek ekranda iki süre.
            #
            # Kök: blok self.t_b / self.I_total (İSTENEN) okuyordu; manşet
            # v2.6.27'de TESLİM EDİLEN değere bağlanmış ama özet bloğu
            # bağlanmamıştı. Artık iki uç AYNI değişkenden beslenir —
            # basic_results'ın kendisinden okunur ki bir daha ayrışamasın.
            'performance': {
                'thrust_N': self.F,
                'specific_impulse_s': self.Isp,
                # ÖH D21 / P15B1-04 — HANGİ SAYININ TESLİM EDİLEN OLDUĞU.
                # Kalem, aynı yanıtta tasarım noktası Isp'si iddia eden
                # birden çok yaprak bulunduğunu ve hiçbirinin "teslim edilen
                # bu" demediğini ölçmüştü. Manşet artık kendini tanımlar;
                # yanındaki diğer Isp yaprakları AYNI SORUNUN İKİNCİ CEVABI
                # DEĞİL, farklı büyüklüklerdir ve burada adlarıyla anılır.
                # (Kullanıcıya dönük alan -> İngilizce.)
                'specific_impulse_basis': _ISP_HEADLINE_BASIS,
                'burn_time_s': basic_results['burn_time'],
                'total_impulse_Ns': basic_results['total_impulse'],
                'burn_time_requested_s': basic_results[
                    'burn_time_requested_s'],
                'burn_time_effective_s': basic_results[
                    'burn_time_effective_s'],
                'burn_time_clipped': basic_results['burn_time_clipped'],
                'total_impulse_requested_Ns': basic_results[
                    'total_impulse_requested_Ns'],
                'total_impulse_delivered_Ns': basic_results[
                    'total_impulse_delivered_Ns'],
                'burn_time_basis': basic_results['burn_time_basis'],
                'total_impulse_basis': basic_results['total_impulse_basis'],
                'characteristic_velocity_m_s': self.C_star,
                'thrust_coefficient': self.CF,
            },
            'nozzle': {
                'convergent_length_mm': L_conv * 1000,
                'divergent_length_mm': L_div * 1000,
                # D15/P1B2-02: bu boyun NEREDEN geldiği alan adıyla taşınır —
                # 'solver (...)' ile başlıyorsa çizilen/ihraç edilen konturun
                # ta kendisidir, 'derived ...' ile başlıyorsa türetmedir.
                'divergent_length_source': L_div_source,
            },
            # v2.6.26 (bulgu B1): metin "Optimised design ..." diyordu; hibritte
            # hiçbir tasarım eniyileyicisi çalışmadığı için bu iddia yanlıştı.
            # Boyutlandırma yapılır, eniyileme yapılmaz.
            'recommendation': ('Design sized for the given parameters. Nozzle '
                               'angles and grain geometry are sized to the '
                               'design point; no design optimiser is applied.'),
        }

        # Add advanced analysis results if available
        if combustion_results:
            basic_results['combustion_analysis'] = combustion_results
            basic_results['stoichiometric_of'] = combustion_results['stoichiometric_of']
            basic_results['equivalence_ratio'] = combustion_results['equivalence_ratio']
            basic_results['mass_fractions'] = combustion_results['compositions']
        
        if nozzle_results:
            basic_results['nozzle_design'] = nozzle_results
            basic_results['nozzle_geometry'] = nozzle_results['geometry']
            basic_results['nozzle_contour'] = nozzle_results['contour']

        # V301 CAD-2 kalem 7 (NK-6) — TOPLAM BOY ÇİZİLEN GEOMETRİDEN. ÖLÇÜLDÜ
        # (örnek hibrit, once_k7.json): oda + yakınsak + ıraksak çözücü
        # boylarıyla 1160,19 mm idi; STEP/STL/DXF/kesit/3B sahnenin TEK kontur
        # örnekleyicisi (``sample_nozzle_inner_contour``) konik lülede Rao
        # boğaz yayıyla çıkışa 0,75 mm daha ileride varır (1160,94 mm).
        # Toplam boy artık çizilen lülenin boyudur (aynı örnekleyici, aynı
        # gövde); çözücünün ıraksak boyu ``design_summary.nozzle`` altında
        # kendi adıyla durur. Örnekleyici çözülemezse eski toplam kalır ve
        # künye bunu söyler (sayı uydurulmaz).
        _lule_hata = 'the sampled exit station is not a finite number'
        try:
            from hrma.engines.nozzle_design import sample_nozzle_inner_contour
            from hrma.export.motor_geometry import normalise_export_geometry
            _md_n, _rap = normalise_export_geometry(basic_results)
            _pts, _meta = sample_nozzle_inner_contour(_md_n)
            _lule_cizilen_mm = float(_meta['z_exit'])
        except Exception as _hata:  # noqa: BLE001 — künyeye adıyla yazılır
            _lule_cizilen_mm = None
            _lule_hata = f'{type(_hata).__name__}: {_hata}'
        _kd = basic_results['design_summary']['key_dimensions']
        if _lule_cizilen_mm is not None and np.isfinite(_lule_cizilen_mm):
            _oda_lule_mm = self.L * 1000.0 + _lule_cizilen_mm
            _kd['total_motor_length_mm'] = _oda_lule_mm
            _kd['total_motor_length_chamber_nozzle_mm'] = _oda_lule_mm
            _kd['nozzle_drawn_length_mm'] = _lule_cizilen_mm
            if _kd.get('forward_closure_length_mm') is not None:
                _kd['total_motor_length_with_caps_mm'] = (
                    _oda_lule_mm + float(_kd['forward_closure_length_mm']))
            _kd['total_motor_length_basis'] += (
                ' The nozzle length in both totals is the DRAWN nozzle '
                '(nozzle_drawn_length_mm: convergent inlet to exit plane of '
                'the one contour sampler the STEP/STL/DXF, the Motor '
                'Cross-Section and the 3D view use); for a conical nozzle '
                'the throat arc moves the exit plane beyond the solver '
                'divergent length design_summary.nozzle.divergent_length_mm.')
        else:
            _kd['total_motor_length_basis'] += (
                ' The drawn nozzle length could not be resolved ('
                + _lule_hata + '), so the totals use the solver nozzle '
                'section lengths.')

        if altitude_performance:
            basic_results['altitude_performance'] = altitude_performance
            basic_results['sea_level_isp'] = altitude_performance['sea_level_isp']
            basic_results['vacuum_isp'] = altitude_performance['vacuum_isp']
        
        if optimum_of:
            basic_results['optimum_analysis'] = optimum_of
            basic_results['optimum_of_ratio'] = optimum_of['optimum_of_ratio']
            basic_results['maximum_isp'] = optimum_of['maximum_isp']
        
        if thrust_altitude_analysis:
            basic_results['thrust_altitude_analysis'] = thrust_altitude_analysis

        # V307/HİBRİT-ORTAM kalem 2: tasarım ortamı TEK blokta, sıvı/katı ile
        # ortak anahtar adlarıyla (güverte okuyucuları aynı bloğu okur).
        self._publish_design_ambient(basic_results, combustion_results)
        
        if heat_transfer_results:
            basic_results['heat_transfer_analysis'] = heat_transfer_results
        
        if structural_results:
            basic_results['structural_analysis'] = structural_results

        # F5-1 (bebek-Scofield): cidarın TEK kaynağı ve seçilen yol ADIYLA
        # yayımlanır — ısı, yapısal ve CAD zincirleri hangi cidarı
        # paylaşıyor, kim seçti, boyutlandırma kaç adımda oturdu.
        if getattr(self, 'wall_thickness_policy', None):
            basic_results['chamber_wall_policy'] = dict(
                self.wall_thickness_policy)

        # ÖH D31 / OH-D26-04: soğutma KANAL GEOMETRİSİ menüde sorulup modelde
        # çözülmediği için, hangi seçimin hangi sınıfa düştüğü ve o sınıfta
        # kendisinden ayırt EDİLEMEYEN başka seçim olup olmadığı ADIYLA
        # yayımlanır. Beyan bir düzeltme katsayısının yerini TUTMAZ; eksik
        # olanı gizlemez.
        if getattr(self, '_cooling_geometry_block', None):
            basic_results['cooling_channel_geometry'] = dict(
                self._cooling_geometry_block)

        if nozzle_material_results:
            basic_results['nozzle_material_analysis'] = nozzle_material_results

        # --- A1 (yol haritası): N₂O kendinden-basınçlı tank blowdown bloğu.
        # Çözücünün gerçek değerlerinden kurulur; uygulanamazsa NOT_MODELLED
        # gerekçesiyle boş döner (ayrıntı _tank_blowdown_block docstring'i).
        # v3.0.1 (kulvar T): takviyeli (kullanıcı tank basıncı) N₂O'da
        # kendinden basınçlı boşalma bloğu GEÇERSİZ — yalnız tasarım noktası
        # yayımlanır (``user_tank_blowdown_block``). Kapı çağrı yerindedir:
        # ``_tank_blowdown_block`` gövdesinin satırları Lean çapalarının
        # (formal/registry.json) üstünde kalır, satır nötr.
        basic_results['tank_blowdown'] = (
            getattr(self, '_tank_blowdown_erken', None)
            or _tank_blowdown_solution(self))
        # Kitap uyum B16: HP dengesine giren oksitleyici giriş durumu
        # (sıcaklık, faz, oluşum entalpisi [kJ/mol], yöntem, kaynak).
        basic_results['oxidizer_inlet_state'] = (
            self._oxidizer_inlet_state_block())

        # --- A5 (yol haritası): kamara yalıtım astarı + çıplak cidar sıcaklık
        # geçmişi — ısı transferi sonucunun gerçek akı/sıcaklıklarıyla beslenir;
        # girdi yoksa NOT_MODELLED gerekçesiyle boş döner.
        basic_results['thermal_protection'] = self._thermal_protection_block(
            heat_transfer_results)
        # v3.0.1 (V301/H-termal): kamara cidarının üç bölgesi. Astar,
        # yukarıdaki bloğun kamara astarıdır; blok onu yayımlamadıysa (ör.
        # uq_mode) yapısal zincirin okuduğu AYNI kamara istasyonu çağrısı
        # kullanılır — iki zincir aynı hükmü okur.
        _tp = basic_results['thermal_protection']
        _kamara_astari = (_tp.get('chamber_liner')
                          if isinstance(_tp, dict) else None)
        if _kamara_astari is None and heat_transfer_results:
            _kamara_astari = self._thermal_protection_block(
                heat_transfer_results,
                yalniz_kamara_astari=True).get('chamber_liner')
        basic_results['chamber_wall_zones'] = self._chamber_wall_zones_block(
            heat_transfer_results, _kamara_astari)
        self._apply_chamber_zone_verdicts(basic_results['chamber_wall_zones'],
                                          heat_transfer_results)

        # --- A8 (yol haritası): fırlatma sahası rakım/ortam düzeltmesi —
        # yalnız kullanıcı bir saha verdiyse; verilmediyse beyanla boş.
        basic_results['launch_site_performance'] = self._launch_site_block()

        # --- A2 (yol haritası): oksitleyici tankı slosh analizi — tank hacmi
        # blowdown bloğundan (tek tank, tek hacim), g_eff sabit-1g beyanıyla.
        basic_results['oxidizer_tank_slosh'] = self._oxidizer_tank_slosh_block(
            basic_results['tank_blowdown'])
        # 3.1.0 A1: ısınan N₂O tankının tamamen sıvıyla dolması (güvenlik).
        basic_results['oxidizer_tank_fill_check'] = \
            self._oxidizer_tank_fill_check_block(basic_results['tank_blowdown'])

        # --- A9 (yol haritası): O/F kayması ve tasarım noktasıyla farkı.
        # ṁ_ox(t) blowdown bloğu modellendiyse ORADAN okunur (tek kaynak);
        # okunamıyorsa blowdown durumu gerekçesiyle boş kalır. Uyarı bu çağrı
        # içinde üretildiği için design_warnings anlık görüntüsünden ÖNCE
        # yapılmalıdır (aşağıdaki warnings_list satırı).
        basic_results['of_shift'] = self._of_shift_block(
            basic_results['tank_blowdown'])
        # v3.0.1 (V301/H1): kullanıcı tank kipinde O/F kaymasının hangi
        # durumunun bu tasarıma ait olduğu ve neyin modellenmediği adıyla.
        if self._user_tank_feed is not None:
            user_tank_of_shift_declaration(basic_results['of_shift'])
        # ÖH D24 / OH-D23-18 — EĞRİNİN KENDİ HARCADIĞI KÜTLE ÜST SEVİYEDE.
        # ``isp_delivered_avg_basis`` bu alanın adını anıyor; alan yoksa künye
        # olmayan bir şeyi işaret ederdi. Sayı BURADA HESAPLANMAZ, yalnız
        # blokta zaten çözülmüş olandan okunur (tek kaynak). Blok
        # modellenmemişse alan None kalır — uydurma yok.
        _reg_ozet = basic_results['of_shift'].get('regulated')
        basic_results['propellant_mass_consumed_kg'] = (
            _reg_ozet.get('propellant_consumed_kg')
            if isinstance(_reg_ozet, dict) else None)
        # V306/HİBRİT-ÇAPRAZ (kalem 1): N₂O kendinden basınçlı tankta TESLİM
        # büyüklükleri boşalma çözümünden (tek büyüklük, tek sayı; modül
        # sonundaki ``_apply_blowdown_delivery``).
        _apply_blowdown_delivery(self, basic_results)
        # 3.1.0 (karar K9): manşet süre sıvı beslemedir; toplam süre
        # (``burn_time``) ve hesaba giren hiçbir sayı değişmez.
        basic_results.update(oxidizer_feed_phases(
            basic_results.get('tank_blowdown'),
            basic_results.get('oxidizer_tank_slosh'),
            basic_results.get('burn_time'), self.g0))
        # V306/HİBRİT-KÜTLE (kalem 4, HİBRİT-SAYI AÇIK KALANLAR): TEK TABANLI
        # itici toplamı — YÜKLENEN oksitleyici (N₂O tankında sıvı + buhar)
        # + YÜKLENEN yakıt tanesi (yanmayan şerit dahil). Tasarım Raporu
        # "Toplam İtici Kütlesi (yüklü)" satırı bunu okur; karışık tabanlı
        # ``propellant_mass_total`` (yüklenen ox + YANAN yakıt) adıyla ayrı
        # durur. Kalkış kütlesi = kuru + bu toplam.
        _ox_y = basic_results.get('oxidizer_mass')
        _f_y = basic_results.get('fuel_mass_loaded',
                                 getattr(self, 'm_f_loaded', None))
        if (isinstance(_ox_y, (int, float)) and isinstance(_f_y, (int, float))
                and np.isfinite(_ox_y) and np.isfinite(_f_y)):
            basic_results['propellant_mass_loaded_kg'] = (float(_ox_y)
                                                          + float(_f_y))
            basic_results['propellant_mass_loaded_basis'] = (
                'LOADED propellant: oxidizer_mass (loaded; in a '
                'self-pressurised N2O tank liquid + ullage vapour) + '
                'fuel_mass_loaded (the cast grain, unburnt sliver included). '
                'propellant_mass_total is a different total: loaded '
                'oxidizer + BURNED fuel (fuel_mass).')
        # Eski tüketiciler (motor_viz3d.js of_shift_performance okuyor) için
        # farklar aynı blokta da yayımlanır; DİZİLER İKİ KEZ TAŞINMAZ.
        of_perf = basic_results.get('of_shift_performance')
        # V306/HİBRİT-ÇAPRAZ-2: boşalma kipinde regüle seri sabit debili
        # bütçededir; teslim serisi kendi özetini (of_shift.blowdown) taşır.
        if (isinstance(of_perf, dict)
                and of_perf.get('feed_mode') == 'blowdown'):
            of_perf = (basic_results.get('constant_oxidizer_flow_budget')
                       or {}).get('of_shift_performance')
        reg_ozet = basic_results['of_shift'].get('regulated')
        if isinstance(of_perf, dict) and isinstance(reg_ozet, dict):
            of_perf['of_ratio_design'] = reg_ozet['of_ratio_design']
            of_perf['isp_mass_avg'] = reg_ozet['isp_mass_avg_s']
            of_perf['isp_delta_vs_design_pct'] = \
                reg_ozet['isp_delta_vs_design_pct']
            of_perf['c_star_delta_vs_design_pct'] = \
                reg_ozet['c_star_delta_vs_design_pct']
            of_perf['total_impulse_Ns'] = reg_ozet['total_impulse_Ns']
            of_perf['total_impulse_delta_vs_design_pct'] = \
                reg_ozet['total_impulse_delta_vs_design_pct']
            of_perf['summary_block'] = 'of_shift'

        # --- A10 (yol haritası): modellenmeyen fizik açıkça beyan edilir.
        basic_results['not_modelled'] = self._not_modelled_declarations()
        basic_results['not_modelled_basis'] = (
            'explicit declarations of physics this hybrid solver does NOT '
            'compute (roadmap A10; the pattern the liquid and solid engines '
            'already follow). Every entry was verified against the code: the '
            'named computation exists nowhere in the hybrid chain, and items '
            'already declared at their own source (rigid-throat erosion, '
            'kinetic-efficiency diagnosis, multi-port equivalent-model '
            'warning) are not duplicated here. A missing value is declared as '
            'missing, not replaced by a number.')

        # v2.6.26: hibrit motor uyarıları TOPLUYOR ama sonuç sözlüğüne HİÇ
        # koymuyordu; ``self.design_warnings`` listesi nesneyle birlikte
        # ölüyordu. Ölçüldü: chamber_material='ZIRVAAA' gönderilen bir istek
        # HTTP 200 dönüyor, sessizce steel_4130 kullanılıyor ve kullanıcıya
        # HİÇBİR uyarı ulaşmıyordu — yani "sessiz yedeğe düşme yasak" diyen
        # _resolve_chamber_material'ın uyarısı fiilen yok hükmündeydi.
        # Katı motorda olduğu gibi iki adla birden verilir: arayüz panelleri
        # 'warnings', dış tüketiciler 'design_warnings' okuyor.
        finite_area = self._finite_area_combustor()
        if finite_area:
            basic_results['finite_area_combustor'] = finite_area

        warnings_list = list(getattr(self, 'design_warnings', []) or [])
        # ÖH P16S1-07 — TERMAL HÜKMÜN TESLİM KANALI. Termal blokların
        # ürettiği ``severity: critical`` hükümler (lüle malzemesi boğaz
        # aşımı + ısı transferi zincirinin erime/servis aşımı hükümleri)
        # kendi bloklarında KALIYORDU. Ekran katmanı yalnız bu listeyi
        # okuduğu için hüküm hiçbir yerde görünmüyordu; hüküm burada
        # yeniden yazılmaz, kaydın ta kendisi taşınır ve kimliğine göre
        # yinelenmez (aynı kayıt gas_side + safety_analysis'te iki kez var).
        _mevcut = {_warning_identity(w) for w in warnings_list}
        warnings_list += [
            w for w in _critical_thermal_verdicts(
                basic_results.get('nozzle_material_analysis'),
                basic_results.get('heat_transfer_analysis'))
            if _warning_identity(w) not in _mevcut]
        basic_results['design_warnings'] = warnings_list
        basic_results['warnings'] = warnings_list

        # D15/P10B3-08 — MALZEME ADININ KÜNYESİ. Motor artık her yerde
        # KANONİK materials_db anahtarını kullanıyor (bkz.
        # _resolve_chamber_material); kullanıcının yazdığı ham ad burada
        # görünür kalır ki "ben steel_304 seçmiştim, ekran ss_304 diyor"
        # sorusunun cevabı yanıtın içinde olsun. Alan düzeni
        # /analyze_structural_safety'nin `material_resolution` bloğuyla
        # birebir aynıdır (tek sözleşme, iki uç).
        basic_results['chamber_material'] = self.chamber_material
        basic_results['chamber_material_resolution'] = {
            'field': 'chamber_material',
            'requested': getattr(self, 'chamber_material_requested', None),
            'resolved_to': self.chamber_material,
            'resolution': getattr(self, 'chamber_material_resolution', None),
        }

        # --- v2.6.27 (B3): lüle iç konturu TEK kaynaktan yayımlanır --------
        # motor_viz3d.js selectNozzleContour bu bloğu okur; blok yoksa sahne
        # yerel üretime düşer ve bunu çipiyle beyan eder. Örnekleyici, 2B
        # kesit / 3B sahne / STL-STEP dışa aktarımının kullandığı fonksiyonun
        # AYNISIDIR (nozzle_design.sample_nozzle_inner_contour) — ekrandaki
        # kontur ile imalata giden kontur ayrışamaz. Hibrit sonuç sözlüğü üst
        # düzeyde METRE taşıdığı için örnekleyiciye doğrudan verilir; çağrı,
        # 'nozzle_contour' (NozzleDesigner) ve 'design_summary.nozzle'
        # yerleştirildikten SONRA yapılır ki ıraksak boy çözücüden okunsun.
        #
        # ORİJİN SÖZLEŞMESİ (doğrulandı): örnekleyicinin ilk noktası
        # konverjan GİRİŞİDİR (kamara-lüle birleşimi) — s=0'da
        # r = rt + (rc-rt)·(0.5+0.5·cos 0) = rc, z = 0; z çıkışa doğru artar.
        # viz3d bu varsayımla çizer; boğaz-orijinli bir seri yayımlamak lüleyi
        # yanlış konumlandırır. Bekçi: tests/test_motor_geometri_yayimi.py.
        # Örnekleyici başarısız olursa blok yayımlanmaz (uydurma kontur yok);
        # NozzleDesigner bloğu points'siz aynen kalır.
        try:
            pts_mm, kontur_meta = sample_nozzle_inner_contour(basic_results)
            onceki_kontur = basic_results.get('nozzle_contour')
            kontur_blok = (dict(onceki_kontur)
                           if isinstance(onceki_kontur, dict) else {})
            kontur_blok['points'] = [
                [float(z) / 1000.0, float(r) / 1000.0] for z, r in pts_mm]
            kontur_blok['_basis'] = (
                'sampled inner flow-path contour from hrma.engines.'
                'nozzle_design.sample_nozzle_inner_contour — the same sampler '
                'the 2D cross-section, the 3D scene and the STL/STEP exports '
                'consume. points are [z_m, r_m] pairs in metres; the FIRST '
                'point is the convergent inlet (chamber-nozzle junction, '
                'z = 0, r = chamber radius) and z increases toward the nozzle '
                'exit. Divergent length source: '
                + str(kontur_meta.get('divergent_length_source')))
            basic_results['nozzle_contour'] = kontur_blok
        except Exception:
            # Fail-closed: kontur üretilemiyorsa ÜRETİLMEZ; viz yerel üretime
            # düşer ve kaynağı 'kontur: yerel üretim' çipiyle beyan eder.
            pass

        # --- V3 yapi-sf (7 Eki 2026): LÜLE KÜTLESİ TEK KAYNAK ------------
        # ÖLÇÜLDÜ (main 393960ce, örnek 3 kN hibrit): aynı yanıtta üç lüle
        # kütlesi vardı — 0,4275 kg (cad_design dökümü: çizilen katı),
        # 0,3248 kg (nozzle_geometry.estimated_mass: lüle tasarımcısının
        # KENDİ yakınsak konisi, ≈1,5·r_boğaz kamara yarıçapıyla — çizilen
        # lüle DEĞİL) ve 24,78 kg (weight_analysis.nozzle_weight: kamara
        # kütlesinin %30'u; kalın kamara cidarı 82,61 kg verdiği için).
        # Kuru kütle (108,21 kg; .eng, T/W) %30 kuralını taşıyordu.
        # Tek kaynak: ÇİZİLEN katı — yukarıdaki örnekleyicinin aynı
        # konturu, yayımlanan lüle eti, seçilen lüle malzemesi. Kütle
        # dökümü ve estimated_mass ondan türer; kesik koni yaklaşımı
        # açık adla ayrı alanda kalır. Kontur/et/malzeme yoksa dokunulmaz
        # (eski beyanlı yol sürer, sayı uydurulmaz).
        # 2. tur (denetim bloklamayan not 1): değerler ÖNCE hesaplanır,
        # SONRA birlikte atanır — hesap yarıda bir istisnayla kesilirse döküm
        # ile kuru kütle sessizce ayrışmaz (ya hepsi ya hiçbiri).
        _plan = None
        try:
            from hrma.analysis.structural_analysis import (
                drawn_nozzle_shell_mass_kg, DRAWN_NOZZLE_MASS_BASIS,
                FRUSTUM_APPROXIMATION_MASS_BASIS, DRY_MASS_BASIS_DRAWN_NOZZLE,
                DRY_MASS_BASIS_DRAWN_NOZZLE_OUTSIDE_VALIDITY)
            from hrma.data.materials_db import get_material
            _ng = basic_results.get('nozzle_geometry')
            _yap = basic_results.get('structural_analysis')
            _mal = (basic_results.get('nozzle_material')
                    or basic_results.get('throat_material'))
            _et_mm = (float(_ng.get('wall_thickness'))
                      if isinstance(_ng, dict)
                      and _ng.get('wall_thickness') is not None else None)
            if (_mal and _et_mm is not None and np.isfinite(_et_mm)
                    and _et_mm > 0 and isinstance(_yap, dict)
                    and isinstance(_yap.get('weight_analysis'), dict)):
                _rho = float(get_material(str(_mal))['density'])
                _pts, _meta = sample_nozzle_inner_contour(basic_results)
                _yapim_k = _ng.get('nozzle_construction')
                _iki_parca = (isinstance(_yapim_k, dict) and _yapim_k.get(
                    'type') == NOZZLE_CONSTRUCTION_INSERT_HOUSING)
                if _iki_parca:
                    # V306/HİBRİT-MODEL (M-HIBRIT-22): iki malzemeli lüle
                    # (ek + gövde) — CAD kütle dökümüyle AYNI işlev.
                    from hrma.analysis.structural_analysis import (
                        DRAWN_NOZZLE_INSERT_HOUSING_MASS_BASIS,
                        drawn_nozzle_insert_housing_mass_kg)
                    _m_lule = drawn_nozzle_insert_housing_mass_kg(
                        _pts, _yapim_k)
                    if _m_lule is None:
                        raise ValueError('insert/housing mass unresolved')
                else:
                    _m_lule = drawn_nozzle_shell_mass_kg(
                        _pts, _et_mm / 1000.0, _rho)
                if np.isfinite(_m_lule) and _m_lule > 0:
                    _yeni_w = self.structural_analyzer.apply_drawn_nozzle_mass(
                        _yap['weight_analysis'], _m_lule,
                        DRAWN_NOZZLE_MASS_BASIS)
                    _kuru = float(_yeni_w['total_weight'])
                    _gecersiz = bool(
                        _yeni_w.get('model_validity_limit_exceeded'))
                    _plan = {
                        'yap': _yap, 'w': _yeni_w, 'ng': _ng,
                        'm_lule': _m_lule, 'kuru': _kuru,
                        # V306/HİBRİT-KÜTLE (kalem 4): yüklenen ox
                        # YAYIMLANAN değerdir (N₂O kendinden basınçlı
                        # tankta sıvı + ullage buharı).
                        'kalkis': (float(basic_results.get('oxidizer_mass',
                                                           self.m_ox))
                                   + float(getattr(self, 'm_f_loaded',
                                                   self.m_f))
                                   + _kuru),
                        'gecersiz': _gecersiz,
                        'kuru_taban': (
                            DRY_MASS_BASIS_DRAWN_NOZZLE_OUTSIDE_VALIDITY
                            if _gecersiz else DRY_MASS_BASIS_DRAWN_NOZZLE),
                        'frustum_taban': (
                            _ng.get('estimated_mass_basis') if _iki_parca
                            else FRUSTUM_APPROXIMATION_MASS_BASIS),
                        'lule_taban': (
                            DRAWN_NOZZLE_INSERT_HOUSING_MASS_BASIS
                            if _iki_parca else DRAWN_NOZZLE_MASS_BASIS),
                    }
        except Exception:
            # Fail-closed: yeniden tartım kurulamazsa eski beyanlı döküm
            # (nozzle_weight_source = rule_of_thumb_fraction_of_chamber)
            # aynen kalır; sayı uydurulmaz.
            _plan = None
        _kd = (basic_results.get('design_summary') or {}).get(
            'key_dimensions')
        if _plan is not None:
            _ng = _plan['ng']
            _m_lule = _plan['m_lule']
            _plan['yap']['weight_analysis'] = _plan['w']
            if isinstance(_ng, dict):
                _ng['frustum_approximation_mass_kg'] = \
                    _ng.get('estimated_mass')
                _ng['frustum_approximation_mass_basis'] = \
                    _plan['frustum_taban']
                _ng['estimated_mass'] = _m_lule
                _ng['estimated_mass_basis'] = _plan['lule_taban']
            # Kuru kütle ve kalkış kütlesi aynı dökümden yeniden.
            if isinstance(_kd, dict) and np.isfinite(_plan['kuru']):
                _kd['dry_mass_estimate_kg'] = _plan['kuru']
                _kd['total_mass_kg'] = _plan['kalkis']
                _kd['dry_mass_basis'] = _plan['kuru_taban']
        # V3 yapi-sf 2. tur (karar §28-24 (C)): kuru kütlenin geçerlilik
        # bayrağı makine-okur (uçuş zinciri tüketicileri için); kaynak
        # yapısal kütle dökümünün kendi bayrağı.
        _w_son = ((basic_results.get('structural_analysis') or {})
                  .get('weight_analysis'))
        if isinstance(_kd, dict) and isinstance(_w_son, dict):
            _kd['dry_mass_model_validity_limit_exceeded'] = bool(
                _w_son.get('model_validity_limit_exceeded'))

        # --- V306/HİBRİT-MODEL (M-HIBRIT-22): MOTOR ZARFI ANA SAYFADA ------
        # Zarf (kasa dış çapı ile çizilen lüle dış profilinin büyüğü) yalnız
        # 6-DOF reddinin metninde görünüyordu. Sayı uçuş aracının KULLANDIĞI
        # tek tanımdan okunur (``flight_vehicle.normalize`` →
        # ``engine_od_m``; ikinci bir zarf kuralı yazılmaz). uq_mode'da
        # atlanır (danışma; örnek başına profil örneklemesi).
        if isinstance(_kd, dict) and not self.uq_mode:
            try:
                from hrma.analysis.flight_vehicle import normalize as _fv_n
                _arac = _fv_n('hybrid', basic_results)
                _zarf_m = _arac.get('engine_od_m')
                if (_zarf_m is not None and np.isfinite(float(_zarf_m))
                        and float(_zarf_m) > 0):
                    _kd['motor_envelope_diameter_mm'] = float(_zarf_m) * 1e3
                    _kd['motor_envelope_basis'] = (
                        'largest outer diameter of the motor: the case/'
                        'chamber outer diameter or the drawn nozzle outer '
                        'profile, whichever is larger - the same number the '
                        'flight vehicle and the 6-DOF airframe check use '
                        '(flight_vehicle engine_od_m; source: '
                        + str(_arac.get('engine_od_unit_source') or '')
                        + ')')
            except Exception:
                # Zarf kurulamazsa yayımlanmaz (sayı uydurulmaz).
                pass

        # --- v2.6.27 (B2): enjektör delik deseni — yalnız GERÇEK çözümden --
        # motor_viz3d.js readInjectorPattern sözleşmesi: {n_holes,
        # hole_diameter_m, pattern_type, impingement_angle_deg?, _basis}.
        # Kaynak devre modelinin başarılı çözümüdür (injector_design_detail);
        # 'not_analyzed' yolunda blok YOKTUR — delik planı üretilemeyen
        # tasarıma desen çizdirilmez. n_rings hiçbir yerde hesaplanmadığı
        # için hiçbir koşulda yayımlanmaz (hesaplanmayan alan konmaz).
        detay = basic_results.get('injector_design_detail')
        if isinstance(detay, dict) and detay.get('status') == 'success':
            oxc = detay.get('ox_circuit') or {}
            desen_sozcugu = INJECTOR_PATTERN_WORD.get(
                str(detay.get('injector_type') or '').lower())
            n_delik = int(oxc.get('n_orifices') or 0)
            d_delik_mm = float(oxc.get('orifice_d_mm') or 0.0)
            if desen_sozcugu and n_delik >= 1:
                desen = {
                    'n_holes': n_delik,
                    'pattern_type': desen_sozcugu,
                    '_basis': (
                        'oxidizer-circuit orifice plan from the injector '
                        'design model (injector_design_detail.ox_circuit): a '
                        'hybrid injects only the oxidizer, so the face '
                        'pattern is the single oxidizer circuit. n_rings is '
                        'not computed by any solver and is therefore not '
                        'published.'),
                }
                if d_delik_mm > 0:
                    desen['hole_diameter_m'] = d_delik_mm / 1000.0
                # Açı yalnız GERÇEKTEN çözülen/ilan edilen yerden gelir:
                #  - çarpışmalı: pattern.impingement.half_angle_deg (SP-8089
                #    tasarım seçimi; temeli modülün kendi beyanında),
                #  - swirl: atomization.spray_cone_half_angle_deg (çözülür).
                # Sözleşme İKİ JET ARASINDAKİ TAM açıyı taşır (viz yarılar).
                yarim_aci = None
                if desen_sozcugu == 'impinging':
                    yarim_aci = ((detay.get('pattern') or {})
                                 .get('impingement') or {}).get('half_angle_deg')
                elif desen_sozcugu == 'swirl':
                    yarim_aci = (detay.get('atomization') or {}).get(
                        'spray_cone_half_angle_deg')
                if yarim_aci is not None and np.isfinite(float(yarim_aci)) \
                        and float(yarim_aci) > 0:
                    desen['impingement_angle_deg'] = 2.0 * float(yarim_aci)
                basic_results['injector_pattern'] = desen

        # ==================================================================
        # v2.6.27 Dalga 6 — YAZILMIŞ AMA BAĞLANMAMIŞ ALTI MODÜLÜN BAĞLANMASI
        #
        # Bu altı üretici metot dosyada tanımlıydı ama sonuç sözlüğüne hiç
        # konmuyordu: yani ölü koddu — kullanıcı ne sonucu ne de yokluk
        # beyanını görüyordu. Bağlama burada, sonuç sözlüğünün SONUNDA
        # yapılır çünkü iki bağımlılık zinciri vardır:
        #   * A3 basınçlı kap, tank_blowdown (A1) ve oxidizer_tank_slosh (A2)
        #     bloklarının ÇÖZÜLMÜŞ hâlini okur (tek tank, tek durum);
        #   * yarı-1B lüle akışı, birkaç satır yukarıda yayımlanan iç kontur
        #     kaynağının AYNISINI örnekler, yani design_summary.nozzle ve
        #     nozzle_contour yerleştirildikten sonra çağrılmalıdır.
        #
        # ORTAK SÖZLEŞME: girdi yoksa blok sayı İÇERMEDEN NOT_MODELLED döner
        # ve eksik girdinin ADINI söyler (metotların kendi kapıları). Hiçbiri
        # itki/Isp/geometri sonucuna geri beslenmez — hepsi rapor katmanıdır.
        # ==================================================================

        # A3 — oksitleyici tankı basınçlı kap boyutlandırması. MEOP ve cidar
        # tasarım sıcaklığı blowdown çözümünün MAKSİMUMLARI, çap slosh
        # bloğunun tank geometrisi.
        basic_results['oxidizer_tank_pressure_vessel'] = \
            self._oxidizer_tank_vessel_block(
                basic_results.get('tank_blowdown'),
                basic_results.get('oxidizer_tank_slosh'))
        # 3.1.0 (A1 karar 2): boyutlandırılan tankın kabuğu kuru kütlede.
        apply_oxidizer_tank_to_dry_mass(basic_results)
        declare_main_parts_mass(basic_results)

        # V310 (CV-H9b2): enjektör plakasının eti gerçek delik deseninden.
        self._injector_plate_block(basic_results)

        # A4 — kapak cıvata birleşimi. Sızdırmazlık çapı ve basınç çözücünün
        # gerçek değerleri; cıvata SAYISI tasarım kararıdır ve varsayılanı
        # yoktur, verilmediyse blok kendi eksik girdisini adıyla beyan eder.
        basic_results['closure_joint'] = self._closure_joint_block(
            basic_results)
        uyari = closure_joint_warning(basic_results['closure_joint'])
        if uyari:
            basic_results['warnings'].append(uyari)

        # A6 — oksitleyici besleme hattı su koçu. Hibrit çözücüde besleme
        # hattı GEOMETRİSİ hiç yoktur; blok bunu sayı uydurmadan beyan eder.
        # Beyanın kendisi bir sonuçtur: kullanıcı boşluğu görebilmelidir.
        basic_results['feed_water_hammer'] = self._feed_water_hammer_block(
            basic_results)

        # Kamara akustik modları + chug marjı. Bu bağlama, A10 listesindeki
        # 'combustion_stability_acoustics' beyanını ÇÜRÜTTÜ; beyan
        # _not_modelled_declarations'tan kaldırıldı (bkz. oradaki not).
        basic_results['acoustic_modes'] = self._acoustic_modes_block(
            basic_results)

        # F2b-1 — yanma kararlılığı (hrma/stability çekirdeği). Akustik
        # bloktan SONRA çağrılır: hem LFI'nin ayrışma dekadı hem de kritik
        # tepki eşiği o bloğun mod tablosunu ve ses hızını okur (ikinci bir
        # mod tablosu üretilmez). Bu blok da rapor katmanıdır: itki, Isp ya
        # da geometri sonucuna geri BESLENMEZ.
        basic_results['combustion_stability'] = \
            self._combustion_stability_block(basic_results)

        # Yarı-1B lüle iç akışı (rejim, şok konumu) + ayrılma denetimi.
        # Ayrılma sonucu bloğun İÇİNDE ('separation') taşınır; katı motorun
        # iki ayrı anahtarının (nozzle_flow_quasi1d / nozzle_flow_separation)
        # aksine burada tek blok yayımlanır — aynı veri iki kez taşınmaz.
        basic_results['nozzle_flow_quasi1d'] = self._nozzle_flow_block(
            basic_results)

        # D16/OH-Z5-07 — çapraz denetim hükmü TASARIM KAPISI DEFTERİNE de
        # düşer. Defter yukarıda (design_gate_checks) zaten yayımlandı ve
        # bu blok ondan SONRA çözülüyor, o yüzden kayıt doğrudan yayımlanan
        # listeye eklenir; `self.design_gate_checks`e eklemek bu koşuda geç
        # kalırdı (ölçüldü: defter anlık görüntüsü daha önce alınıyor).
        # Yalnız AYIRT EDİLEBİLİR ayrışma deftere girer — 'pass' hükmü
        # bloğun içinde durur, uyarı üretmez.
        _capraz = (basic_results['nozzle_flow_quasi1d'] or {}).get(
            'mass_flow_cross_check') or {}
        if _capraz.get('status') == 'divergent':
            basic_results.setdefault('design_gate_checks', []).append({
                'gate': 'nozzle_flow_gas_model_agreement',
                'status': 'out_of_band',
                'quantity': 'mass_flow_gas_model_rel_residual',
                'value': float(_capraz.get('residual')),
                'limit': float(_capraz.get('resolution')),
                'unit': '',
                'source': ('quasi-1D nozzle solution against the equilibrium '
                           'c* chain of the same run'),
                'basis': _capraz.get('basis'),
            })

        # Ateşleyici boyutlandırma. Modülün zorunlu girdilerinin çoğu bu
        # çözücüde yoktur; blok neyin VAR neyin YOK olduğunu denetlenebilir
        # biçimde listeler (available_inputs / required_inputs).
        basic_results['igniter_sizing'] = self._igniter_sizing_block(
            basic_results)
        # Hesaplanan blok "modellenmiyor" diye beyan edilmez.
        narrow_hardware_declarations(basic_results)
        self._warn_unmeasured_feed(basic_results)
        self._warn_wall_below_target(basic_results)

        return basic_results

    def _warn_wall_below_target(self, basic_results):
        """Girilen oda cidarı akıyor ya da hedefi tutmuyorsa uyarı (3.1.0).

        Katıdaki ``warn.solid.case_yields``in eşi: 0,5 mm cidarda emniyet 0,69
        iken hibritte kritik uyarı yoktu. Sayı yapısal bloğundur; cidarı HRMA
        boyutlandırdıysa hedef zaten tutar, uyarı çıkmaz.
        """
        yap = basic_results.get('structural_analysis')
        c = yap.get('chamber_analysis') if isinstance(yap, dict) else None
        uyarilar = basic_results.get('warnings')
        if (not isinstance(c, dict) or not isinstance(uyarilar, list)
                or c.get('design_mode') != 'verify'):
            return
        sf = c.get('hoop_safety_factor')
        hedef = c.get('design_safety_factor_target')
        if not all(isinstance(v, (int, float)) and np.isfinite(v)
                   for v in (sf, hedef)) or sf >= hedef * (1.0 - 1e-9):
            return
        uyarilar.append(_w(
            'warn.hybrid.chamber_wall_yields' if sf < 1.0
            else 'warn.hybrid.chamber_wall_below_target',
            'critical' if sf < 1.0 else 'warning',
            pressure_bar=round(float(self.P_c), 1),
            wall_mm=round(float(c['wall_thickness_used_mm']), 2),
            safety_factor=round(float(sf), 2), target=round(float(hedef), 2)))

    def _warn_unmeasured_feed(self, basic_results):
        """Besleme yolunun itkiye girmeyen iki belirsizliği (3.1.0, uyarı).

        Sayı DEĞİŞMEZ.
        * Kısa delik (DC12-K03): kaynayan N2O'da denge debisinin sınandığı en
          kısa delik L/d = 2,7'dir (``liquid_orifice.EQUILIBRIUM_LD``). Altında
          buhar oluşmayabilir ve debi üst sınıra (SPI) yaklaşır. Oda basıncının
          üst ucu o debiyle kapanan kütle dengesidir: P_c ~ m_ox + m_f, m_f ~
          m_ox^n, enjektör payı P_c yükseldikçe azalır.
        * Hat kaybı (DA27-E02): girilen hattın sürtünme kaybı enjektör giriş
          basıncından düşülmez. Darcy, çekme boru pürüzü 1,5 µm; dirsek ve
          vana yok, yani alt sınır.
        """
        uyarilar = basic_results.get('warnings')
        devre = (basic_results.get('injector_design_detail')
                 or {}).get('ox_circuit')
        if not isinstance(uyarilar, list) or not isinstance(devre, dict):
            return
        from hrma.analysis.liquid_orifice import EQUILIBRIUM_LD
        dp, ld = devre.get('delta_p_bar'), devre.get('l_over_d')
        ns = devre.get('nhne') or {}
        alt, ust = ns.get('mdot_hem_kg_s'), ns.get('mdot_spi_kg_s')
        sayi = (lambda *v: all(isinstance(x, (int, float)) and np.isfinite(x)
                               and x > 0.0 for x in v))
        if (devre.get('flow_model') == 'NHNE' and sayi(dp, ld, alt, ust)
                and ld < EQUILIBRIUM_LD and ust > self.mdot_ox):
            def artik(p):      # kütle dengesi: üretilen − boğazdan geçen
                ox = ust * np.sqrt(max(self.P_c + dp - p, 0.0) / dp)
                yakit = self.mdot_f * (ox / self.mdot_ox) ** float(self.n)
                return (ox + yakit) / (self.mdot_ox + self.mdot_f) \
                    - p / self.P_c
            tepe = brentq(artik, self.P_c, self.P_c + dp)
            uyarilar.append(_w(
                'warn.hybrid.injector_short_orifice', 'warning',
                l_over_d=round(float(ld), 2), limit=EQUILIBRIUM_LD,
                low=round(float(alt), 2), high=round(float(ust), 2),
                used=round(float(self.mdot_ox), 2),
                pressure_bar=round(float(tepe), 1)))
        L, d = self.feed_line_length_m, self.feed_line_inner_diameter_mm
        if sayi(dp, L, d):
            from hrma.analysis.regen_cooling import (darcy_weisbach_dp,
                                                     haaland_friction_factor)
            from hrma.engines.injector_design import liquid_viscosity
            try:
                rho = float(self._get_oxidizer_density())
                mu = float(liquid_viscosity(self.oxidizer_type)[0])
                cap = float(d) / 1e3
                hiz = 4.0 * self.mdot_ox / (np.pi * cap ** 2 * rho)
                kayip = float(darcy_weisbach_dp(
                    haaland_friction_factor(rho * hiz * cap / mu,
                                            FEED_LINE_ROUGHNESS_M / cap),
                    float(L), cap, rho, hiz)) / 1e5
            except (TypeError, ValueError, ZeroDivisionError):
                return
            if kayip > FEED_LINE_LOSS_WARN_FRACTION * dp:
                uyarilar.append(_w(
                    'warn.hybrid.feed_line_loss_not_in_thrust', 'warning',
                    loss_bar=round(kayip, 1),
                    share_percent=round(100.0 * kayip / dp),
                    velocity_m_s=round(float(hiz), 1)))


# ---------------------------------------------------------------------------
# v3.0.1 (Ayberk tur 1, kulvar M) — MALZEME SEÇİM EKRANININ TEK KAYNAĞI.
# Bu blok da BİLEREK modül sonundadır (Lean çapaları 7470/7482 kaymasın);
# aşağıdaki 10. tur bloğundan ÖNCE durur ki modül sonuna yapılan başka
# eklemelerle aynı birleşme parçasına düşmesin.
#
# Ayberk'in maddesi: "Material seçim ekranı olmalı hem yanma odası hem
# enjektör hem nozzle için." Ölçülen durum (docs/scofield/raw/OH/V301/
# ayberk1/malzeme/once.json S1): üç seçici de ilk hesaptan önce GİZLİ
# panelde (#designConfigPanel) duruyordu ve seçenekleri şablonda elle
# yazılmıştı — lülede motorun tanıdığı yedi malzemenin (NOZZLE_MATERIAL_COOLING)
# yalnız üçü vardı. Seçenek listesi artık buradan, motorun kendi
# tablolarından türetilir; şablon ve uç aynı kaydı okur.
# ---------------------------------------------------------------------------
#: Lüle (boğaz) malzemesi istekte verilmediğinde kullanılan ad. Değer
#: DEĞİŞMEDİ: ``_resolve_nozzle_material`` içinde üç kez satır içi 'graphite'
#: olarak yazılıydı (varsayılan + iki düşüş). Hibrit sayfasının malzeme
#: panelinde seçili gösterilen seçenek de bu addan basılır (iki varsayılan
#: yok, CLAUDE.md §11).
HYBRID_NOZZLE_MATERIAL_DEFAULT = 'graphite'

#: Malzeme rolleri — hangi malzeme hangi seçicide sunulur ve hesap o
#: malzemeden HANGİ özellikleri okur.
#:
#: Seçim kuralı (HRMA seçimi; gerekçe RAPOR.md "KARAR M-1"):
#:  * chamber_material  — materials_db ``'structural'`` etiketi ("basınçlı
#:    gövde / yapısal analiz adayı", materials_db.py başlık belgesi). Hibrit
#:    analiz güvertesinin yapısal/güvenlik/ısıl panelleri kamara malzemesini
#:    yanıttan okuyup KENDİ seçicilerine basar (analysis_dock.js
#:    CHAMBER_MATERIAL_PATHS.hybrid); o seçicilerin listesi de bu etiketin
#:    16 kaydıdır (structural_panel.js MATERIALS). Listede olmayan bir ad
#:    seçicide sessizce ilk seçeneğe düşüyordu (D15/P10B3-08: SF 3,38 kat
#:    iyimser) — aynı etiket bu kusurun geri gelmesini engeller.
#:  * nozzle_material   — motorun KENDİ lüle tablosu
#:    (``NOZZLE_MATERIAL_COOLING``): soğutma varsayımı tanımlı yedi malzeme.
#:  * injector_material — ``'structural'`` + ``'pipe'`` (besleme hattı
#:    basınçlı tesisatı) etiketleri. Plaka denetimi akma dayanımına dayalı
#:    sünek plaka modelidir (Roark Tablo 11.2 durum 10b); v3.0.0 formunun
#:    pirinç seçeneği (brass_c360) yalnız 'pipe' etiketlidir ve eski
#:    projeler onu taşır.
#:
#: ``properties``: (kimlik, birim, ölçek, ondalık). Her kimlik hesapta o rol
#: için GERÇEKTEN okunan alandır (tüketiciler RAPOR.md "Tüketici haritası"):
#:  yield_strength        yapısal akma (structural_analysis._derate_strength;
#:                        enjektör: utils/injector_design.injector_plate_structural)
#:  ultimate_strength     yapısal çekme (_derate_strength)
#:  density               kamara kütlesi (structural_analysis._calculate_weight);
#:                        enjektör plaka kütlesi
#:  thermal_conductivity  cidar iletimi (heat_transfer_analysis
#:                        _analyze_wall_temperature / analyze_axial_profile)
#:  emissivity            boğaz ışınımı (analyze_axial_profile)
#:  allowable_temperature_K  materials_db.temperature_limits(rec)['allowable_K']
#:                        — ısıl hükmün eşiği (kamara: _analyze_gas_side_heat_
#:                        transfer; lüle: _analyze_nozzle_material)
#: Ölçek yalnız birim çevirisidir (Pa -> MPa); sayı uydurulmaz, alan kayıtta
#: yoksa satır yayımlanmaz.
HYBRID_MATERIAL_ROLES = {
    'chamber_material': {
        'tags': ('structural',),
        'properties': (
            ('yield_strength', 'MPa', 1e-6, 0),
            ('ultimate_strength', 'MPa', 1e-6, 0),
            ('density', 'kg/m³', 1.0, 0),
            ('thermal_conductivity', 'W/(m·K)', 1.0, 1),
            ('allowable_temperature_K', 'K', 1.0, 0),
        ),
    },
    'nozzle_material': {
        'tags': None,
        'properties': (
            ('thermal_conductivity', 'W/(m·K)', 1.0, 1),
            ('emissivity', '', 1.0, 2),
            ('allowable_temperature_K', 'K', 1.0, 0),
        ),
    },
    'injector_material': {
        'tags': ('structural', 'pipe'),
        'properties': (
            ('yield_strength', 'MPa', 1e-6, 0),
            ('density', 'kg/m³', 1.0, 0),
        ),
    },
}


def hybrid_material_default(field):
    """Rolün istekte verilmediğinde kullanılan malzeme ADI (ya da None).

    Enjektörde varsayılan YOKTUR: alan gelmezse plaka yapısal denetimi hiç
    koşmaz (app.py ``_injector_plate_report`` çağrısı alanın varlığına
    bağlı). Sayfa bunu "seçilmedi" seçeneğiyle gösterir; varsayılan bir
    malzeme seçili gibi gösterilmez.
    """
    if field == 'chamber_material':
        return HYBRID_CHAMBER_MATERIAL_DEFAULT
    if field == 'nozzle_material':
        return HYBRID_NOZZLE_MATERIAL_DEFAULT
    return None


def hybrid_nozzle_material_key(name):
    """Lüle malzemesi adını motorun çözdüğü kayda eşler; çözülmezse None.

    Normalleştirme ``HybridRocketEngine._resolve_nozzle_material`` ile
    birebirdir (boşluk kırpma, küçük harf, boşluk -> alt çizgi, materials_db
    takma adları). Uç kapısı (app.py) bu işlevle karar verir: motorun kabul
    ettiği hiçbir ad uçta reddedilmez, motorun düşeceği ad uçta ADLI 422
    alır. Dize olmayan değer (bool, sayı, liste, sözlük) ad değildir: None.
    """
    if not isinstance(name, str):
        return None
    aday = name.strip().lower().replace(' ', '_')
    if not aday:
        return None
    from hrma.data.materials_db import canonical_name
    return canonical_name(aday)


def _hybrid_material_property(rec, ozellik, olcek):
    """Kayıttan sonlu-pozitif özellik değeri (birim ölçekli) ya da None."""
    if ozellik == 'allowable_temperature_K':
        from hrma.data.materials_db import temperature_limits
        deger = temperature_limits(rec).get('allowable_K')
    else:
        deger = rec.get(ozellik)
    if isinstance(deger, bool) or not isinstance(deger, (int, float)):
        return None
    deger = float(deger)
    if not np.isfinite(deger) or deger <= 0.0:
        return None
    return deger * olcek


def hybrid_material_role_options(field):
    """Bir malzeme rolünün sunulan seçenekleri (motorun kendi kaydından).

    Dönen liste materials_db kayıt sırasını (lülede NOZZLE_MATERIAL_COOLING
    sırasını) korur. Her öğe::

        {'material_key': kanonik ad, 'name': kaydın görünen adı (EN),
         'i18n_key': 'adv.mat.<kanonik ad>',
         'properties': [{'id', 'value', 'unit', 'digits'}, ...],
         'source': kaydın kaynak metni,
         # yalnız lüle:
         'cooling_assumption': 'natural' | 'regenerative',
         'erosion_model': 'published_band' | 'no_published_data'}

    Kayıtta bulunmayan özellik satırı YAYIMLANMAZ (sahte veri yok).
    Bilinmeyen rol ``KeyError``.
    """
    from hrma.data.materials_db import MATERIALS, get_material_safe
    rol = HYBRID_MATERIAL_ROLES[field]
    if rol['tags'] is None:
        anahtarlar = list(NOZZLE_MATERIAL_COOLING)
    else:
        anahtarlar = [k for k, rec in MATERIALS.items()
                      if set(rec.get('tags') or ()) & set(rol['tags'])]
    secenekler = []
    for anahtar in anahtarlar:
        rec, kanonik = get_material_safe(anahtar)
        ozellikler = []
        for ozellik, birim, olcek, ondalik in rol['properties']:
            deger = _hybrid_material_property(rec, ozellik, olcek)
            if deger is None:
                continue
            ozellikler.append({'id': ozellik, 'value': deger, 'unit': birim,
                               'digits': ondalik})
        oge = {'material_key': kanonik, 'name': rec.get('name', kanonik),
               'i18n_key': 'adv.mat.' + kanonik, 'properties': ozellikler,
               'source': rec.get('source')}
        if field == 'nozzle_material':
            oge['cooling_assumption'] = NOZZLE_MATERIAL_COOLING[kanonik]
            # Motorun KENDİ kararı: _analyze_nozzle_material aynı çağrıyla
            # erozyonu ya hesaplar ya 'no_published_data' der.
            from hrma.analysis.transient_ballistics import ThroatErosionModel
            try:
                ThroatErosionModel.for_material(kanonik)
            except ValueError:
                oge['erosion_model'] = 'no_published_data'
            else:
                oge['erosion_model'] = 'published_band'
        secenekler.append(oge)
    return secenekler


# ---------------------------------------------------------------------------
# ÖH D37 A2 hibrit · 10. tur — kamara malzemesinin TEK varsayılanı.
# Bu blok BİLEREK modül sonundadır: yukarıdaki satır numaraları
# ``formal/registry.json`` Lean çapalarıdır (7470, 7482).
# ---------------------------------------------------------------------------
#: Kamara malzemesi istekte verilmediğinde (ya da tanınmadığında) kullanılan
#: TEK varsayılan. ÖLÇÜLDÜ (KAB 14 Eki, ``docs/kabul/kanit_2026-10-14``):
#: ``/calculate`` alan yokken ``steel_4130`` kullanıyor ve beyan etmiyordu;
#: hibrit sayfasının malzeme seçicisi ise ``steel_304``'ü (AISI 304) seçili
#: GÖSTERİYORDU — iki ayrı varsayılan (CLAUDE.md §11). Ana model kararı
#: (10. tur): değer ekranda görünen seçenek; motor, uç künyesi, şablonun
#: seçili seçeneği (``advanced.html``) ve örnek proje bu addan okur.
#: Ad materials_db'de ``ss_304``ün takma adıdır; motor kanonik ada çözer.
HYBRID_CHAMBER_MATERIAL_DEFAULT = 'steel_304'


# ===========================================================================
# v3.0.1 (Ayberk tur 1 · kulvar T) — TANK BASINCI KAYNAĞI
# Bu blok BİLEREK modül sonundadır (yukarıdaki kamara malzemesi bloğuyla aynı
# gerekçe): sınıf gövdesindeki satır numaraları ``formal/registry.json`` Lean
# çapalarıdır (7470, 7482) ve o dosya bu kulvarın değildir. Sınıf bu adları
# yalnız yöntem gövdelerinde (çağrı anında) okur; modül yüklenirken
# çözülmeleri gerekmez.
# ===========================================================================
# v3.0.1 (Ayberk tur 1 · kulvar T) — TANK BASINCI KAYNAĞI KULLANICIYA AÇIK.
# Ana model kararı (Astra danışması; brif T.md). Üç kip, TEK tanım; uç
# katmanı (app.py ``tank_pressure_source`` alanı) ve ön yüz bu adları okur:
#   self_pressurised     — N₂O varsayılanı: P₁ = P_sat(T_tank) (bugünkü yol,
#                          bit-aynı);
#   design_pressure_drop — LOX/H₂O₂ varsayılanı: P₁ = P_c·(1 + ΔP/P_c)
#                          (tasarım ΔP oranı; bugünkü yol, bit-aynı);
#   user                 — kullanıcının verdiği tank basıncı (He/N₂ ile
#                          takviyeli N₂O, basınçla beslenen LOX/H₂O₂):
#                          P₁ = P_tank − ΔP_hat devre çözücüsüne p_feed_bar
#                          olarak gider.
#: Hat kaybı uyarısı: çekme boru pürüzü [m] (Moody, 0,0015 mm) ve uyarının
#: eşiği (enjektör payının kesri; HRMA seçimi, kaynaklı sınır değildir).
FEED_LINE_ROUGHNESS_M = 1.5e-6
FEED_LINE_LOSS_WARN_FRACTION = 0.05
TANK_PRESSURE_SOURCE_SELF_PRESSURISED = 'self_pressurised'
TANK_PRESSURE_SOURCE_DESIGN_DP = 'design_pressure_drop'
TANK_PRESSURE_SOURCE_USER = 'user'
TANK_PRESSURE_SOURCES = (TANK_PRESSURE_SOURCE_SELF_PRESSURISED,
                         TANK_PRESSURE_SOURCE_DESIGN_DP,
                         TANK_PRESSURE_SOURCE_USER)
# İstekte 'default' = "oksitleyicinin varsayılan kipi" (ön yüzün seçim
# kutusundaki değerin AYNISI; alanın hiç gönderilmemesiyle bit-aynı çözülür).
TANK_PRESSURE_SOURCE_DEFAULT = 'default'
TANK_PRESSURE_SOURCE_REQUEST_VALUES = ((TANK_PRESSURE_SOURCE_DEFAULT,)
                                       + TANK_PRESSURE_SOURCES)
# ``injector_design.feed_pressure_source``un diğer iki değeri (tek tanım).
# İlki bugüne dek bloğu kuran dalda çıplak dize olarak yazılıydı; değer
# DEĞİŞMEDİ, yalnız adı oldu.
FEED_PRESSURE_SOURCE_DESIGN_DP = 'chamber_pressure_plus_design_pressure_drop'
FEED_PRESSURE_SOURCE_USER_TANK = 'user_tank_pressure'


class TankPressureSourceError(ValueError):
    """Tank basıncı kaynağının ya da kullanıcı tank basıncının ADLI reddi.

    ``invalid_fields`` uç sözleşmesinin kayıtlarıdır (alan, reason, sayılar,
    birim); ``error_code`` makine kodu, ``message`` insan cümlesi (EN — ucun
    diğer 422 cümleleriyle aynı dil sözleşmesi). /calculate kapısı (HTTP
    422) ve motor kurucusu (Python API) AYNI kaydı üretir — iki yerde iki
    metin yoktur. ``ValueError`` alt sınıfıdır: istemci reddidir, sunucu
    arızası değil.
    """

    def __init__(self, error_code, message, invalid_fields):
        super().__init__(message)
        self.error_code = str(error_code)
        self.message = str(message)
        self.invalid_fields = [dict(k) for k in invalid_fields]
        # app.py'nin genel istisna dalı ``field``/``reason`` künyelerini
        # OLDUĞU GİBİ taşır (Python API yolu da adıyla reddeder).
        self.field = (self.invalid_fields[0].get('field')
                      if self.invalid_fields else None)
        self.reason = (self.invalid_fields[0].get('reason')
                       if self.invalid_fields else None)

    def body(self):
        """HTTP 422 gövdesi (uç katmanının kullandığı tek biçim).

        Üst düzey ``field`` ön yüzün hata özetine alan adını ekler
        (``app.js::sunucuHataMetni`` ``[alan]`` son ekini bu anahtardan
        kurar)."""
        govde = {'status': 'invalid_input', 'error': self.error_code,
                 'message': self.message,
                 'invalid_fields': [dict(k) for k in self.invalid_fields]}
        if self.field:
            govde['field'] = self.field
        return govde


def _ox_key(oxidizer_type):
    """Motorun KENDİ oksitleyici anahtarı: ``(oxidizer_type or 'n2o').lower()``
    (``_compile_results`` enjektör dalı ve ``_get_oxidizer_density`` ile aynı
    ifade — kip kapısı ile çözücü aynı akışkanı görür)."""
    return str(oxidizer_type or 'n2o').lower()


def default_tank_pressure_source(oxidizer_type):
    """Oksitleyicinin bugünkü (varsayılan) kipi — iki yol da BİT-AYNI kalır."""
    return (TANK_PRESSURE_SOURCE_SELF_PRESSURISED
            if _ox_key(oxidizer_type) == 'n2o'
            else TANK_PRESSURE_SOURCE_DESIGN_DP)


def resolve_tank_pressure_source(source, oxidizer_type):
    """İstekteki ``tank_pressure_source`` → (kip, None) ya da (None, ret kaydı).

    Alan yoksa (``None``/boş dize) ya da ``'default'`` ise oksitleyicinin
    varsayılanı döner — bugünkü istekler aynen çözülür. Bilinmeyen ad SESSİZCE varsayılana düşmez;
    oksitleyiciyle uyuşmayan kip de reddedilir: kendinden basınçlı model
    N₂O'ya özgüdür (doyma tablosu), N₂O devresinin de tasarım-ΔP-oranı yolu
    yoktur (P₁ ya P_sat'tır ya kullanıcının basıncı).
    """
    if source is None or (isinstance(source, str) and not source.strip()):
        return default_tank_pressure_source(oxidizer_type), None
    kabul = list(TANK_PRESSURE_SOURCE_REQUEST_VALUES)
    if not isinstance(source, str):
        return None, {
            'field': 'tank_pressure_source', 'reason': 'not_a_string',
            'submitted': repr(source)[:60], 'accepted_values': kabul}
    kip = source.strip().lower()
    if kip not in TANK_PRESSURE_SOURCE_REQUEST_VALUES:
        return None, {
            'field': 'tank_pressure_source', 'reason': 'unknown_value',
            'submitted': source[:60], 'accepted_values': kabul}
    if kip == TANK_PRESSURE_SOURCE_DEFAULT:
        return default_tank_pressure_source(oxidizer_type), None
    ox = _ox_key(oxidizer_type)
    if kip == TANK_PRESSURE_SOURCE_SELF_PRESSURISED and ox != 'n2o':
        return None, {
            'field': 'tank_pressure_source',
            'reason': 'not_applicable_to_oxidizer', 'submitted': kip,
            'oxidizer_type': ox,
            'accepted_values': [TANK_PRESSURE_SOURCE_DESIGN_DP,
                                TANK_PRESSURE_SOURCE_USER],
            'basis': ('the self-pressurised feed model (P_1 = P_sat(T_tank)) '
                      'is N2O-specific; LOX and H2O2 are not '
                      'self-pressurising at their storage temperature')}
    if kip == TANK_PRESSURE_SOURCE_DESIGN_DP and ox == 'n2o':
        return None, {
            'field': 'tank_pressure_source',
            'reason': 'not_applicable_to_oxidizer', 'submitted': kip,
            'oxidizer_type': ox,
            'accepted_values': [TANK_PRESSURE_SOURCE_SELF_PRESSURISED,
                                TANK_PRESSURE_SOURCE_USER],
            'basis': ('the N2O injector circuit has no design pressure-drop '
                      'ratio path: its inlet pressure is either the '
                      'saturation pressure at the tank temperature or the '
                      'user-supplied tank pressure')}
    return kip, None


def user_tank_pressure_state(tank_pressure, chamber_pressure_bar,
                             oxidizer_type, tank_temperature,
                             oxidizer_phase=None):
    """Kullanıcı tank basıncı kipinin besleme durumu ve fizik kapıları.

    Döner: ``(durum, ret_kayitlari)``. Ret listesi boş değilse durum
    yayımlanmaz (``None``); kayıtların hepsi ``tank_pressure`` alanınındır.

    * Değer katmanı: JSON sayısı (``bool`` ve dize sayı değildir —
      ``input_guard.is_json_number``), sonlu ve pozitif.
    * P₁ = P_tank − ΔP_hat. Hat kaybı MODELLENMİYOR: hibritte
      ``feed_line_length_m`` / ``feed_line_inner_diameter_mm`` yalnız chug
      çevriminin topaklanmış ataletini verir; sürtünme kaybı, vana/regülatör
      düşümü yoktur (bkz. ``_not_modelled_declarations`` 'feed_system').
      Kayıp UYDURULMAZ: P₁ = P_tank alınır ve "besleme hattı kaybı dahil
      değil" beyanı durumda taşınır (``feed_line_loss_included: False``).
    * ΔP_enj = P₁ − P_c ≤ 0 → ret (akış yok; sayılarla).
    * N₂O doyma şartı: P_tank < P_sat(T_tank)·(1 − TANK_PRESSURE_PSAT_REL_TOL)
      → ret. Varsayılan başlangıç hâli DENGE hâlidir: sıvı N₂O T_tank'ta doyma
      basıncının altında dengede tutulamaz; yarı-kararlı (metastable) sıvı
      vardır ama modellenmez (Waxman ve ark., AIAA 2013-3636, §III.A ve Ek B
      — Astra danışması 7). P_sat devrenin NHNE'ye verdiği P_v'nin TA
      KENDİSİDİR (``injector_design.n2o_vapor_pressure_bar``). Sıcaklık doyma
      zarfı dışındaysa bu kapı sayı uydurmaz; sıcaklığı motorun kendi zarf
      kapısı adıyla reddeder.

    ``tank_temperature``: motor kurucusunun aldığı HAM değer (``None`` →
    ``TANK_TEMPERATURE_DEFAULT_K``, devrenin ve blowdown bloğunun kullandığı
    aynı varsayılan).

    V306/HİBRİT-MODEL (M-HIBRIT-10): ``oxidizer_phase = 'gas'`` iken N₂O
    doyma kapısı GAZ fazın denetimini yapar. ÖLÇÜLDÜ (Carmicino 2013 t01,
    gaz N₂O, 16 bar besleme): sıvı-denge kapısı "P_tank < P_sat(293 K) =
    50,37 bar" diye reddediyordu; oysa gaz N₂O TAM OLARAK doyma basıncının
    altında vardır. Gaz için koşul ters yöndedir: P_tank >
    P_sat(T_tank)·(1 + pay) ise o sıcaklıkta gaz yoğuşur ve besleme gaz
    olamaz → ret (aynı pay ``TANK_PRESSURE_PSAT_REL_TOL``).
    """
    alan = 'tank_pressure'
    if tank_pressure is None or (isinstance(tank_pressure, str)
                                 and not tank_pressure.strip()):
        return None, [{
            'field': alan, 'reason': 'required_for_user_tank_pressure_source',
            'unit': 'bar',
            'message': (
                "tank_pressure_source = 'user' takes the injector feed "
                "pressure from 'tank_pressure' (bar, absolute), which was "
                "not supplied. No server default is used in this mode.")}]
    if not input_guard.is_json_number(tank_pressure):
        return None, [{
            'field': alan, 'reason': 'not_a_json_number',
            'submitted': repr(tank_pressure)[:60], 'unit': 'bar'}]
    p_tank = input_guard.finite_positive(tank_pressure)
    if p_tank is None:
        return None, [{
            'field': alan, 'reason': 'not_a_positive_finite_number',
            'submitted': repr(tank_pressure)[:60], 'unit': 'bar'}]
    pc = float(chamber_pressure_bar)
    ox = _ox_key(oxidizer_type)
    p1 = p_tank   # hat kaybı modellenmiyor — kayıp düşülmez, beyan edilir
    durum = {
        'tank_pressure_bar': p_tank,
        'feed_line_loss_bar': None,
        'feed_line_loss_included': False,
        'feed_line_loss_basis': (
            'NOT INCLUDED: the hybrid solver has no feed-line pressure-loss '
            'model (no friction, valve or regulator drop). feed_line_length_m '
            '/ feed_line_inner_diameter_mm only give the lumped inertance of '
            'the chug loop. The injector inlet pressure is therefore taken '
            'equal to the tank pressure, P_1 = P_tank; a real feed line '
            'lowers P_1 and the injector pressure drop.'),
        'injector_inlet_pressure_bar': p1,
        'chamber_pressure_bar': pc,
        'injector_pressure_drop_bar': p1 - pc,
    }
    ret = []
    if not (p1 - pc > 0.0):
        ret.append({
            'field': alan, 'reason': 'injector_pressure_drop_not_positive',
            'submitted': p_tank, 'unit': 'bar',
            'feed_line_loss_bar': None, 'feed_line_loss_included': False,
            'injector_inlet_pressure_bar': p1, 'chamber_pressure_bar': pc,
            'minimum_exclusive_bar': pc,
            'message': (
                f'Injector pressure drop dP = P_1 - P_c = {p1:g} - {pc:g} = '
                f'{p1 - pc:g} bar is not positive (P_1 = P_tank = {p_tank:g} '
                f'bar; feed line loss not included). No oxidizer flow can be '
                f'delivered: raise the tank pressure above the chamber '
                f'pressure.')})
    if ox == 'n2o':
        if tank_temperature is None:
            T = TANK_TEMPERATURE_DEFAULT_K
            T_kaynak = 'default'
        else:
            T = input_guard.finite_number(tank_temperature)
            T_kaynak = 'user input (tank_temperature)'
        p_sat = None
        if T is not None:
            try:
                from hrma.engines.injector_design import (
                    n2o_vapor_pressure_bar)
                p_sat = n2o_vapor_pressure_bar(T)
            except (ValueError, TypeError):
                p_sat = None
        gaz = (str(oxidizer_phase or '').strip().lower() == 'gas')
        if p_sat is not None and np.isfinite(p_sat) and gaz:
            p_max = p_sat * (1.0 + TANK_PRESSURE_PSAT_REL_TOL)
            durum.update({
                'tank_temperature_K': float(T),
                'tank_temperature_source': T_kaynak,
                'saturation_pressure_bar': p_sat,
                'oxidizer_phase': 'gas',
                'superheat_pressure_margin_bar': p_sat - p1,
            })
            if p_tank > p_max:
                ret.append({
                    'field': alan,
                    'reason': 'above_n2o_saturation_pressure_gas_phase',
                    'submitted': p_tank, 'unit': 'bar',
                    'saturation_pressure_bar': p_sat,
                    'tank_temperature_K': float(T),
                    'relative_tolerance': TANK_PRESSURE_PSAT_REL_TOL,
                    'maximum_bar': p_max,
                    'message': (
                        f'Gaseous N2O feed at {p_tank:g} bar is above the '
                        f'N2O saturation pressure at the tank temperature, '
                        f'P_sat({float(T):g} K) = {p_sat:.4g} bar (HRMA '
                        f'tolerance {TANK_PRESSURE_PSAT_REL_TOL * 100:g} %): '
                        f'at that temperature N2O condenses above P_sat, so '
                        f'the feed cannot be gaseous. Lower the supply '
                        f'pressure to at most {p_max:.4g} bar, raise the '
                        f'temperature, or select the liquid phase.')})
        elif p_sat is not None and np.isfinite(p_sat):
            p_min = p_sat * (1.0 - TANK_PRESSURE_PSAT_REL_TOL)
            durum.update({
                'tank_temperature_K': float(T),
                'tank_temperature_source': T_kaynak,
                'saturation_pressure_bar': p_sat,
                'subcooling_pressure_margin_bar': p1 - p_sat,
            })
            if p_tank < p_min:
                ret.append({
                    'field': alan, 'reason': 'below_n2o_saturation_pressure',
                    'submitted': p_tank, 'unit': 'bar',
                    'saturation_pressure_bar': p_sat,
                    'tank_temperature_K': float(T),
                    'relative_tolerance': TANK_PRESSURE_PSAT_REL_TOL,
                    'minimum_bar': p_min,
                    'message': (
                        f'Tank pressure {p_tank:g} bar is below the N2O '
                        f'saturation pressure at the tank temperature, '
                        f'P_sat({float(T):g} K) = {p_sat:.4g} bar (HRMA '
                        f'tolerance {TANK_PRESSURE_PSAT_REL_TOL * 100:g} %). '
                        f'This is inconsistent with the default equilibrium '
                        f'initial state: liquid N2O at T_tank cannot be held '
                        f'in equilibrium below its saturation pressure (a '
                        f'metastable liquid is not modelled). Raise the tank '
                        f'pressure to at least {p_min:.4g} bar or lower the '
                        f'tank temperature.')})
    return (None if ret else durum), ret


def self_pressurised_tank_refusal(chamber_pressure_bar, oxidizer_type,
                                  tank_temperature, oxidizer_phase=None):
    """Kendinden basınçlı N₂O tankı odayı besleyemiyorsa ret kaydı (yoksa None).

    Ölçüldü (26 Ara 2026, zorlama Z3; örnek hibrit): tank 0 °C'ye inince
    P_sat 31,2 bar, oda 30 bar. Boşalma çözücüsü ilk adımda duruyor, motor
    sessizce sabit oksitleyici debili tasarım eğrisine dönüyor ve toplam
    impuls 27,4'ten 30,0 kN·s'ye ÇIKIYORDU; -5 °C'de (tank oda basıncının
    altında) aynı 30,0 kN·s yayımlanıyordu. O eğri bu tankın eğrisi değildir.

    Koşul çözücünün kendi durma sınırıdır (tek tanım
    ``transient_ballistics.DP_RATIO_UNSTABLE``): (P_sat − P_c)/P_c. Kullanıcı
    tank basıncı, gaz besleme ve N₂O dışı oksitleyici bu kapıya girmez.
    Kapı hesap uçlarındadır (``app._tank_basinci_kaynagi_kapisi``); Python
    motoru zinciri kırmaz, boşalma bloğunu NOT_MODELLED ve nedeniyle verir."""
    from hrma.analysis.transient_ballistics import DP_RATIO_UNSTABLE
    from hrma.engines.injector_design import n2o_vapor_pressure_bar
    if (_ox_key(oxidizer_type) != 'n2o'
            or str(oxidizer_phase or '').strip().lower() == 'gas'):
        return None
    pc = input_guard.finite_positive(chamber_pressure_bar)
    T = (TANK_TEMPERATURE_DEFAULT_K if tank_temperature is None
         else input_guard.finite_number(tank_temperature))
    if pc is None or T is None:
        return None
    try:
        p_sat = n2o_vapor_pressure_bar(T)
    except (ValueError, TypeError):
        return None          # zarf dışı sıcaklığı motorun kendi kapısı reddeder
    if not np.isfinite(p_sat) or p_sat >= pc * (1.0 + DP_RATIO_UNSTABLE):
        return None
    en_cok = p_sat / (1.0 + DP_RATIO_UNSTABLE)
    return {
        'field': 'chamber_pressure',
        'reason': 'self_pressurised_tank_cannot_feed_chamber',
        'submitted': pc, 'unit': 'bar', 'maximum_bar': en_cok,
        'saturation_pressure_bar': p_sat, 'tank_temperature_K': float(T),
        'minimum_pressure_drop_ratio': DP_RATIO_UNSTABLE,
        'message': (
            f'The self-pressurised N2O tank cannot feed this chamber: it '
            f'holds {p_sat:.4g} bar at {float(T):g} K, the chamber needs '
            f'{pc:g} bar plus an injector pressure drop of at least '
            f'{DP_RATIO_UNSTABLE * 100:g} % of it. Lower the chamber '
            f'pressure to at most {en_cok:.4g} bar, warm the tank, or '
            f'pressurise the tank yourself.')}


def user_tank_pressure_error(ret_kayitlari):
    """Ret kayıtlarından tek ``TankPressureSourceError`` kurar (ilk kayıt
    makine kodunu belirler; bütün kayıtların cümleleri birleşir)."""
    ilk = ret_kayitlari[0]
    neden = ilk.get('reason')
    metin = ' '.join(k.get('message') or '' for k in ret_kayitlari).strip()
    if not metin:
        metin = (f"'{ilk.get('field')}' was rejected "
                 f"({ilk.get('reason')}); no design was published.")
    return TankPressureSourceError(
        {'self_pressurised_tank_cannot_feed_chamber':
             'self_pressurised_tank_cannot_feed_chamber',
         'below_n2o_saturation_pressure': 'tank_pressure_below_saturation',
         'above_n2o_saturation_pressure_gas_phase':
             'tank_pressure_above_saturation_gas_phase',
         'injector_pressure_drop_not_positive':
             'tank_pressure_not_above_chamber_pressure',
         'required_for_user_tank_pressure_source': 'tank_pressure_required',
         }.get(neden, 'invalid_tank_pressure'),
        metin, ret_kayitlari)


def tank_pressure_source_error(kayit):
    """``resolve_tank_pressure_source`` ret kaydından ``TankPressureSourceError``."""
    return TankPressureSourceError(
        ('tank_pressure_source_not_applicable'
         if kayit.get('reason') == 'not_applicable_to_oxidizer'
         else 'invalid_tank_pressure_source'),
        (f"'tank_pressure_source' was rejected ({kayit.get('reason')}); "
         f"accepted values: {kayit.get('accepted_values')}. "
         + (kayit.get('basis') or '')).strip(),
        [kayit])


def n2o_inlet_liquid_density(T_K, p1_bar):
    """Takviyeli (aşırı soğutulmuş) N₂O girişinin sıvı yoğunluğu (P₁, T).

    Döner ``(rho [kg/m³], basis)``. Astra danışması 7: özellikler enjektör
    GİRİŞ hâlinde (P₁, T₁) değerlendirilir, otomatik olarak doyma hâlinde
    değil. Kendinden basınçlı kipin yoğunluğu doymuş sıvıdır
    (``N2OSaturation().rho_l(T)``, CoolProp — Lemmon & Span 2006); burada
    AYNI denklem (CoolProp N₂O EOS) sıkıştırılmış sıvı hâlinde, P₁ > P_sat
    iken sorulur: P₁ = P_sat'ta iki değer özdeştir. P₁ ≤ P_sat (pay içi)
    ya da CoolProp yoksa doymuş sıvı yoğunluğu kullanılır ve künye bunu
    söyler (sessiz yedek yok).
    """
    from hrma.analysis.tank_blowdown import COOLPROP_AVAILABLE, N2OSaturation
    T = float(T_K)
    rho_sat = float(N2OSaturation().rho_l(T))
    if not COOLPROP_AVAILABLE:
        return rho_sat, (
            'saturated-liquid density at T_tank (N2O saturation table); the '
            'compressed-liquid correction for P_1 > P_sat was NOT applied '
            'because CoolProp is not available in this installation')
    from CoolProp.CoolProp import PropsSI
    p_sat_eos = float(PropsSI('P', 'T', T, 'Q', 0, 'N2O'))
    p1 = float(p1_bar) * 1e5
    if not p1 > p_sat_eos:
        return rho_sat, (
            f'saturated-liquid density at T_tank = {T:g} K (CoolProp N2O EOS, '
            f'Lemmon & Span 2006): P_1 = {p1_bar:g} bar is not above the EOS '
            f'saturation pressure {p_sat_eos / 1e5:.4g} bar')
    rho = float(PropsSI('D', 'T', T, 'P', p1, 'N2O'))
    if not (np.isfinite(rho) and rho > 0.0):
        return rho_sat, (
            'saturated-liquid density at T_tank: the compressed-liquid EOS '
            'query did not return a finite density')
    return rho, (
        f'compressed (subcooled) liquid density at the injector inlet state '
        f'(P_1 = {p1_bar:g} bar, T = {T:g} K), CoolProp N2O EOS (Lemmon & '
        f'Span 2006); saturated-liquid value at T would be {rho_sat:.4g} '
        f'kg/m^3')


def user_tank_feed_basis(durum, ox_name):
    """Kullanıcı tank basıncı kipinin ``feed_pressure_basis`` metni."""
    metin = (
        f"P_1 = P_tank - feed line loss, with the user-supplied tank pressure "
        f"(tank_pressure_source = 'user'). The feed line loss is NOT included "
        f"(the hybrid solver has no line-loss model), so P_1 = P_tank = "
        f"{float(durum['tank_pressure_bar']):g} bar enters the injector "
        f"circuit as its feed pressure and the injector pressure drop is "
        f"dP = P_1 - P_c from the circuit solution (P_1 = P_c + delta_p "
        f"holds). ")
    if _ox_key(ox_name) == 'n2o':
        metin += (
            'N2O: with P_1 above P_sat(T_tank) the inlet is subcooled '
            '(supercharged tank); the liquid density is evaluated at the '
            'inlet state (see inlet_state). The Dyer NHNE blend (AIAA '
            '2007-5702) is used, with kappa = sqrt((P_1-P_2)/(P_v-P_2)) '
            'evaluated only while P_2 < P_v; otherwise the flow is '
            'single-phase SPI. NHNE alone is not generally sufficient for '
            'subcooled critical flow (Zimmerman et al., AIAA 2013-4045, '
            'Sec. II.B), so the subcooled N2O flow area is an estimate. '
            'Pressurant (He/N2) dissolution, ullage expansion and the tank '
            'pressure history are not modelled: only the design point is '
            'published (tank_blowdown).')
    else:
        metin += ('The inlet is single-phase liquid (SPI orifice relation); '
                  'the tank pressure history is not modelled - only the '
                  'design point is published.')
    return metin


def user_tank_feed_fields(durum, oxc, inj_spec, rho_basis):
    """Kullanıcı tank basıncı kipinde ``injector_design``a eklenen alanlar.

    Yalnız bu kipte eklenir: varsayılan kiplerin yanıtı anahtar düzeyinde
    de BİT-AYNI kalır. Sayılar çözücünün kendi yapraklarından okunur
    (``oxc``), ikinci bir hesap yapılmaz.
    """
    alanlar = {
        'tank_pressure_source': TANK_PRESSURE_SOURCE_USER,
        'tank_pressure_bar': float(durum['tank_pressure_bar']),
        'feed_line_loss_included': False,
        'feed_line_loss_bar': None,
        'feed_line_loss_basis': durum['feed_line_loss_basis'],
    }
    if inj_spec.get('fluid_ox') == 'n2o':
        p1 = float(inj_spec['p_feed_bar'])
        p_v = float(oxc.get('vapor_pressure_bar'))
        alanlar['inlet_state'] = {
            'injector_inlet_pressure_bar': p1,
            'tank_temperature_K': float(inj_spec['T_ox_K']),
            'vapor_pressure_bar': p_v,
            'subcooling_pressure_margin_bar': p1 - p_v,
            'subcooled': bool(p1 > p_v),
            'liquid_density_kg_m3': float(inj_spec['rho_ox']),
            'liquid_density_basis': rho_basis,
            'flow_model': oxc.get('flow_model'),
        }
    return alanlar


def _tank_basinci_kaynagini_kur(motor, tank_pressure_source, tank_pressure):
    """Kurucunun tank basıncı kaynağı adımı (``HybridRocketEngine.__init__``).

    Alan verilmezse oksitleyicinin bugünkü kipi (N₂O: P_sat(T_tank);
    LOX/H₂O₂: tasarım ΔP oranı) — yol BİT-AYNI, motor bu kiplerde
    ``tank_pressure`` değerini OKUMAZ (eskiden olduğu gibi). 'user' kipinde
    değer ve fizik kapıları (ΔP > 0, N₂O doyma şartı) burada adıyla
    reddedilir; uç katmanı (/calculate) aynı işlevlerle önce 422 döner, bu
    kapı Python API'si için ikinci savunma hattıdır (tek tanım:
    ``user_tank_pressure_state``). Kurucuda ``P_c``, ``oxidizer_type`` ve
    ``tank_temperature`` çözüldükten SONRA çağrılır.
    """
    kip, ret = resolve_tank_pressure_source(tank_pressure_source,
                                            motor.oxidizer_type)
    if ret is not None:
        raise tank_pressure_source_error(ret)
    motor.tank_pressure_source = kip
    motor._user_tank_feed = None
    if kip == TANK_PRESSURE_SOURCE_USER:
        durum, retler = user_tank_pressure_state(
            tank_pressure, motor.P_c, motor.oxidizer_type,
            motor.tank_temperature,
            oxidizer_phase=getattr(motor, 'oxidizer_phase', None))
        if retler:
            raise user_tank_pressure_error(retler)
        motor._user_tank_feed = durum


#: V306/HİBRİT-KÜTLE (kalem 6) — enjektör plakası dahil kuru kütle künyesi
#: (EN; TR karşılığı i18n_charts.js'te tam eşleşme).
DRY_MASS_BASIS_WITH_INJECTOR = (
    'AUTHORITATIVE dry mass for the flight chain (.eng, trajectory, T/W): '
    'structural_analysis.weight_analysis.total_weight = chamber shell (real '
    'wall thickness x material density) + end closures + the DRAWN nozzle '
    '(same number as cad_design.performance_summary.mass_breakdown.'
    'nozzle_mass) + the injector plate (weight_analysis.injector_weight, the '
    'same number as cad_design.performance_summary.mass_breakdown.'
    'injector_mass). The CAD mass breakdown total (cad_design.'
    'performance_summary.mass_breakdown.total_dry_mass) counts the DRAWN '
    'parts only; the end closures are not drawn, so it is smaller by exactly '
    'weight_analysis.end_caps_weight.')


#: 3.1.0 (A1 karar 2) — enjektör ve oksitleyici tankı kabuğu dahil kuru kütle
#: künyesi (EN; TR karşılığı i18n_common.js SUNUCU_METNI_TR'de).
DRY_MASS_BASIS_WITH_INJECTOR_AND_TANK = (
    'AUTHORITATIVE dry mass for the flight chain (.eng, trajectory, T/W): '
    'structural_analysis.weight_analysis.total_weight = chamber shell (real '
    'wall thickness x material density) + end closures + the DRAWN nozzle '
    '(same number as cad_design.performance_summary.mass_breakdown.'
    'nozzle_mass) + the injector plate (weight_analysis.injector_weight) + '
    'the oxidizer tank shell, cylinder and heads '
    '(weight_analysis.oxidizer_tank_weight, the same number as '
    'oxidizer_tank_pressure_vessel.shell_mass_kg). Tank valves, mounts, '
    'skirts and insulation are not included. The CAD mass breakdown total '
    '(cad_design.performance_summary.mass_breakdown.total_dry_mass) counts '
    'the DRAWN motor parts only, so it is smaller by '
    'weight_analysis.end_caps_weight + weight_analysis.oxidizer_tank_weight.')
#: Enjektörü tartılmamış koşu (Python API; uç /calculate enjektörü sonra ekler).
DRY_MASS_BASIS_TANK_ADDED = (
    ' The oxidizer tank shell, cylinder and heads '
    '(weight_analysis.oxidizer_tank_weight, the same number as '
    'oxidizer_tank_pressure_vessel.shell_mass_kg), is included as well; the '
    'CAD total does not count it.')
#: Tankı kendi buharı basınçlandırmayan motor (3.1.0, AKD2-B06).
DRY_MASS_BASIS_PRESSURANT_ADDED = (
    ' The pressurant bottle and its gas '
    '(weight_analysis.pressurant_bottle_weight and '
    'weight_analysis.pressurant_gas_weight) are included as well.')
#: ``weight_analysis.pressurant_basis``.
PRESSURANT_IN_DRY_MASS_BASIS = (
    'helium bottle that holds the oxidizer tank at your tank pressure until '
    'the tank is empty: one spherical titanium bottle at 200 bar '
    '(hrma.design_space.mass_items, the same model as the liquid engine). The '
    'vapour pressure of the oxidizer is not credited; valves and the '
    'regulator are not included. A tank pressurised from the ground does not '
    'carry this mass')
#: Tankı boyutlandırmayan koşu: künye eksik olduğunu söyler, sayı uydurulmaz.
DRY_MASS_BASIS_TANK_MISSING = (
    ' The oxidizer tank is NOT included: this run does not size the tank.')
#: ``key_dimensions.oxidizer_tank_shell_mass_basis``: tank kütlede mi, neden.
OXIDIZER_TANK_IN_DRY_MASS_BASIS = (
    'the oxidizer tank shell (cylinder and heads) is part of the dry mass '
    'and of the lift-off mass; tank valves, mounts, skirts and insulation are '
    'not')
OXIDIZER_TANK_NOT_IN_DRY_MASS_BASIS = (
    'the oxidizer tank is NOT part of the dry mass: this run does not size '
    'the tank (the reason is in the oxidizer tank block), and no mass is '
    'guessed for it')


#: 3.1.0 (B29) — çizilen bütün parçalardan kuru kütle künyesi (EN; TR
#: karşılığı i18n_common.js SUNUCU_METNI_TR'de).
DRY_MASS_BASIS_DRAWN_ASSEMBLY = (
    'AUTHORITATIVE dry mass for the flight chain (.eng, trajectory, T/W): '
    'structural_analysis.weight_analysis.total_weight = every drawn part of '
    'the complete motor, the same parts and masses as the full CAD assembly '
    '(case tube, flanges, retainer, bolts, nuts, washers, injector plate and '
    'dome, nozzle housing, inserts, liners, igniter)')
#: Aynı yanıttaki CAD özeti: tank dışında aynı sayı.
DRY_MASS_BASIS_CAD_SAME = (
    ' cad_design.performance_summary.mass_breakdown.total_dry_mass is the '
    'same number without the oxidizer tank.')
DRY_MASS_BASIS_DRAWN_WITH_TANK = (
    DRY_MASS_BASIS_DRAWN_ASSEMBLY + ' + the oxidizer tank shell '
    '(weight_analysis.oxidizer_tank_weight, the same number as '
    'oxidizer_tank_pressure_vessel.shell_mass_kg). Tank valves, mounts, '
    'skirts and insulation are not included.' + DRY_MASS_BASIS_CAD_SAME)
DRY_MASS_BASIS_DRAWN_NO_TANK = (
    DRY_MASS_BASIS_DRAWN_ASSEMBLY + '.' + DRY_MASS_BASIS_CAD_SAME
    + DRY_MASS_BASIS_TANK_MISSING)
#: Montaj kalemi -> ``weight_analysis`` alanı.
DRAWN_WEIGHT_FIELDS = {
    'case': 'chamber_weight', 'closure': 'end_caps_weight',
    'injector': 'injector_weight', 'nozzle': 'nozzle_weight',
    'joints': 'joint_weight', 'insulation': 'insulation_weight',
    'igniter': 'igniter_weight', 'other': 'other_weight'}
DRAWN_WEIGHT_BASIS = {
    'chamber_weight_basis': 'the drawn case tube (part H01)',
    'end_caps_weight_basis': (
        'the drawn head closure: oxidizer dome and inlet port (parts H04, '
        'H05), or the flat closure (H02) where no dome is drawn. Its flange '
        'and bolts are in joint_weight'),
    'injector_weight_source': 'the drawn injector plate (part H03)',
    'nozzle_weight_basis': (
        'every drawn nozzle part: housing, throat insert rings and their '
        'insulator, entry and exit cone liners (parts H10, H11, H09c). '
        'cad_design.performance_summary.mass_breakdown.nozzle_mass and '
        'nozzle_geometry.estimated_mass are the same number'),
    'joint_weight_basis': (
        'case flanges, dome flange, nozzle retainer, weld beads, bolts, nuts '
        'and washers as drawn (parts H01-fwd, H01-aft, H04-flange, H12, H14)'),
    'insulation_weight_basis': 'chamber liners as drawn (parts H09a, H09b)',
    'igniter_weight_basis': 'the drawn igniter (part H15)'}


#: Çizilen montaj tartılmadan önceki döküm (EN; TR i18n_common.js'te).
DRY_MASS_BASIS_MAIN_PARTS_ONLY = (
    ' Flanges, bolts, the nozzle housing, liners and the igniter are NOT in '
    'this mass: the complete motor has not been drawn in this run.')
#: Kuru kütlede eksik kalabilen çizilmiş parçalar -> uyarı kodu. Birleşim
#: parçalarının cıvata, somun ve kaynağı da aynı birleşimle birlikte düşer.
DRAWN_MASS_GAPS = {
    'H01-fwd': ('head_joint', 'warn.hybrid.head_joint_not_in_dry_mass'),
    'H12': ('aft_joint', 'warn.motor.joint_not_in_dry_mass'),
    'H11': ('throat_insert', 'warn.hybrid.throat_insert_not_in_dry_mass')}


def declare_main_parts_mass(results):
    """Motorun kendi koşusunun kuru kütlesi TAM DEĞİLDİR; adıyla yazılır.

    3.1.0 (H8). ``calculate()`` kasa, kapak ve çizilen nozulu tartar; flanş,
    cıvata ve nozul gövdesi yalnız montaj kurulunca
    (:func:`apply_drawn_assembly_mass`) kütleye girer. İki sayı arasındaki
    fark küçük motorda iki katı aşar; hangi sayının hangisi olduğu
    ``weight_analysis.mass_source``ta durur."""
    yap = results.get('structural_analysis')
    w = yap.get('weight_analysis') if isinstance(yap, dict) else None
    kd = (results.get('design_summary') or {}).get('key_dimensions')
    if not isinstance(w, dict) or not isinstance(kd, dict):
        return
    yap['weight_analysis'] = dict(w, mass_source='main_parts_estimate')
    kd['dry_mass_complete'] = False
    if kd.get('dry_mass_estimate_kg') is not None:
        kd['dry_mass_basis'] = (str(kd.get('dry_mass_basis') or '')
                                + DRY_MASS_BASIS_MAIN_PARTS_ONLY)


def _drawn_mass_gaps(drawn):
    """Çizilemeyen ya da tartılamayan metal parçalar: ``[{'item', 'part',
    'code', 'reason'}]``. O-ring kütlesi (H13) burada sayılmaz."""
    var = {p['id'] for p in drawn['parts']}
    neden = {n['id']: n.get('reason') for n in drawn['not_weighed']}
    return [{'item': ad, 'part': pid, 'code': kod,
             'reason': str(neden.get(pid) or
                           'the part is not in the drawn motor')}
            for pid, (ad, kod) in DRAWN_MASS_GAPS.items()
            if pid not in var and (pid != 'H11' or pid in neden)]


def apply_drawn_assembly_mass(results, fuel_type=None):
    """Hibrit motorun kuru kütlesi: çizilen bütün parçalar + tank kabuğu.

    3.1.0 (B29). ``weight_analysis`` kalemleri montajın parçalarından yeniden
    yazılır (``assembly_weights.drawn_motor_mass``); toplam, uçuş zincirinin
    okuduğu tek sayıdır. Tank kabuğu motorun montajında çizilmez, kendi
    kaleminde kalır. Montaj kurulamazsa önceki döküm kalır ve
    ``weight_analysis.drawn_assembly`` nedenini söyler.

    ``fuel_type``: uç, yakıt kimliğini yanıta bu adımdan SONRA yazar; tanenin
    ağırlık merkezi (uçuşun okuduğu ölçü) onsuz tartılamaz.
    """
    yap = results.get('structural_analysis')
    w = yap.get('weight_analysis') if isinstance(yap, dict) else None
    kd = (results.get('design_summary') or {}).get('key_dimensions')
    if not (isinstance(w, dict) and isinstance(kd, dict)
            and isinstance(w.get('total_weight'), (int, float))
            and isinstance(kd.get('dry_mass_estimate_kg'), (int, float))):
        return False
    from hrma.export.assembly_weights import (drawn_motor_mass,
                                              strength_warnings)
    from hrma.export.nozzle_body import use_drawn_body
    m = drawn_motor_mass(
        dict(results, fuel_type=fuel_type) if fuel_type else results,
        'hybrid')
    # T27: nozulun eti ve emniyeti çizilen ve tartılan gövdeninkidir.
    use_drawn_body(results, m.pop('nozzle_body', None))
    w = dict(w, drawn_assembly=m)
    yap['weight_analysis'] = w
    if m['status'] != 'drawn':
        w['mass_source'] = 'main_parts_estimate'
        if isinstance(results.get('warnings'), list):
            results['warnings'].append(_w(
                'warn.hybrid.dry_mass_main_parts_only', 'warning',
                reason=str(m.get('reason') or '')[:240]))
        return False
    onceki = float(w['total_weight'])
    # Çizilemeyen parça 0 kg değildir: toplam alt sınırdır, eksik adıyla durur.
    w['mass_gaps'] = bosluk = _drawn_mass_gaps(m)
    kd['dry_mass_complete'] = not bosluk
    w['mass_source'] = 'drawn_assembly'
    for ad, alan in DRAWN_WEIGHT_FIELDS.items():
        if m['items_kg'][ad] > 0.0 or alan in w:
            w[alan] = m['items_kg'][ad]
    w.update(DRAWN_WEIGHT_BASIS)
    w['nozzle_weight_source'] = 'drawn_assembly'
    if m['items_kg']['joints'] <= 0.0:
        w['joint_weight'] = None
    if isinstance(results.get('warnings'), list):
        results['warnings'] += [_w(b['code'], 'warning') for b in bosluk]
        # Hedefini tutturmayan parça yalnız maliyet sayfasında yazıyordu.
        results['warnings'] += strength_warnings(m.get('open_strength'))
    tank = float(w.get('oxidizer_tank_weight') or 0.0)
    gaz = sum(float(w.get(a) or 0.0) for a in (
        'pressurant_bottle_weight', 'pressurant_gas_weight'))
    w['total_weight'] = m['dry_mass_kg'] + tank + gaz
    w['weight_breakdown'] = _dry_mass_breakdown_percent(w)
    fark = w['total_weight'] - onceki
    kd['dry_mass_estimate_kg'] = w['total_weight']
    # 3.1.0: uçan aracın çapı çizilen en geniş parçadandır (flanş dahil;
    # ``flight_vehicle._apply_drawn_stations``). Zarf satırı kasada kalmıştı:
    # örnek hibritte 114 mm yazıyor, araç 222 mm uçuyordu.
    zarf, cap = kd.get('motor_envelope_diameter_mm'), m['envelope_diameter_mm']
    if isinstance(zarf, (int, float)) and cap is not None and cap > zarf:
        kd['motor_envelope_diameter_mm'] = cap
        kd['motor_envelope_basis'] = (
            f"widest part of the complete motor as drawn (part "
            f"{m['envelope_part']}; flanges included) - the same number the "
            'flight vehicle and the 6-DOF airframe check use (flight_vehicle '
            'engine_od_m)')
    if isinstance(kd.get('total_mass_kg'), (int, float)):
        kd['total_mass_kg'] = float(kd['total_mass_kg']) + fark
    from hrma.analysis.structural_analysis import (
        DRY_MASS_BASIS_DRAWN_NOZZLE,
        DRY_MASS_BASIS_DRAWN_NOZZLE_OUTSIDE_VALIDITY)
    kd['dry_mass_basis'] = (
        DRY_MASS_BASIS_DRAWN_WITH_TANK if tank > 0.0
        else DRY_MASS_BASIS_DRAWN_NO_TANK) + (
            DRY_MASS_BASIS_PRESSURANT_ADDED if gaz > 0.0 else '') + (
            DRY_MASS_BASIS_DRAWN_NOZZLE_OUTSIDE_VALIDITY[
                len(DRY_MASS_BASIS_DRAWN_NOZZLE):]
            if kd.get('dry_mass_model_validity_limit_exceeded') else '')
    ng = results.get('nozzle_geometry')
    if isinstance(ng, dict) and ng.get('estimated_mass') is not None:
        ng['single_shell_mass_kg'] = ng['estimated_mass']
        ng['single_shell_mass_basis'] = ng.get('estimated_mass_basis')
        ng['estimated_mass'] = m['items_kg']['nozzle']
        ng['estimated_mass_basis'] = DRAWN_WEIGHT_BASIS['nozzle_weight_basis']
    return True


def _dry_mass_breakdown_percent(w):
    """Kuru kütle kalemlerinin yüzdeleri; olmayan kalem yazılmaz."""
    adlar = (('chamber_percent', 'chamber_weight'),
             ('nozzle_percent', 'nozzle_weight'),
             ('end_caps_percent', 'end_caps_weight'),
             ('injector_percent', 'injector_weight'),
             ('joint_percent', 'joint_weight'),
             ('insulation_percent', 'insulation_weight'),
             ('igniter_percent', 'igniter_weight'),
             ('other_percent', 'other_weight'),
             ('oxidizer_tank_percent', 'oxidizer_tank_weight'),
             ('pressurant_bottle_percent', 'pressurant_bottle_weight'),
             ('pressurant_gas_percent', 'pressurant_gas_weight'))
    return {ad: w[alan] / w['total_weight'] * 100
            for ad, alan in adlar if w.get(alan) is not None}


def apply_oxidizer_tank_to_dry_mass(results):
    """Oksitleyici tankının kabuğunu motorun kuru kütlesine ekler.

    3.1.0 (A1 karar 2). Tank kabuğu 3.0.x'te hiçbir kütleye girmiyordu: ne
    motorun kuru kütlesine ne kalkış kütlesine ne uçuşa; oysa oksitleyici
    ``total_mass_kg``de sayılıyor ve tankın içinde uçuyor. Sıvı motorda tank
    yapısı zaten uçan kütlededir. Enjektör plakasıyla aynı yol
    (:func:`apply_injector_to_dry_mass`): sayı yapısal kütle dökümüne ve kuru
    kütleye birlikte yazılır, uçuş zinciri (.eng, yörünge, T/W, 6-DOF) onu tek
    yerden okur.

    Kabuk kütlesi tankı boyutlandıran bloğun kendisindendir
    (``oxidizer_tank_pressure_vessel.shell_mass_kg``). Blok boyutlandırmadıysa
    (basınç kaynağı verilmemiş LOX, gaz besleme, uq_mode) sayı UYDURULMAZ:
    kütle değişmez, ``oxidizer_tank_shell_mass_basis`` eksik olduğunu söyler.
    """
    yap = results.get('structural_analysis')
    w = yap.get('weight_analysis') if isinstance(yap, dict) else None
    kd = (results.get('design_summary') or {}).get('key_dimensions')
    if not isinstance(kd, dict):
        return False
    kap = results.get('oxidizer_tank_pressure_vessel')
    m = kap.get('shell_mass_kg') if isinstance(kap, dict) else None
    tamam = (isinstance(m, (int, float)) and np.isfinite(m) and m > 0.0
             and isinstance(w, dict)
             and isinstance(w.get('total_weight'), (int, float))
             and isinstance(kd.get('dry_mass_estimate_kg'), (int, float)))
    kd['oxidizer_tank_shell_mass_kg'] = float(m) if tamam else None
    kd['oxidizer_tank_shell_mass_basis'] = (
        OXIDIZER_TANK_IN_DRY_MASS_BASIS if tamam
        else OXIDIZER_TANK_NOT_IN_DRY_MASS_BASIS)
    if not tamam:
        if kd.get('dry_mass_estimate_kg') is not None:
            kd['dry_mass_basis'] = (str(kd.get('dry_mass_basis') or '')
                                    + DRY_MASS_BASIS_TANK_MISSING)
            # Künye yetmez: hafif kalan roketin irtifası manşette okunur
            # (karar, 23 Ara 2026). Kütle ve irtifa DEĞİŞMEZ.
            if isinstance(results.get('warnings'), list):
                results['warnings'].append(_w(
                    'warn.hybrid.tank_mass_missing_altitude', 'warning'))
        return False
    m = float(m)
    w = dict(w)
    # Basınçlandırma şişesi ve gazı (3.1.0, AKD2-B06): tank basıncını
    # kullanıcı veriyorsa onu tutan gaz roketle uçar. LOX/HTPB 20 kN, 20 s
    # motorda ~40 kg eksikti ve künye "kuru kütle tam" diyordu.
    gaz = _pressurant_mass(kap)
    if gaz is not None:
        w.update(gaz, pressurant_basis=PRESSURANT_IN_DRY_MASS_BASIS)
        ek = sum(gaz.values())
        w['total_weight'] = float(w['total_weight']) + ek
        kd['dry_mass_estimate_kg'] = float(kd['dry_mass_estimate_kg']) + ek
        if isinstance(kd.get('total_mass_kg'), (int, float)):
            kd['total_mass_kg'] = float(kd['total_mass_kg']) + ek
    w['oxidizer_tank_weight'] = m
    w['total_weight'] = float(w['total_weight']) + m
    w['weight_breakdown'] = _dry_mass_breakdown_percent(w)
    yap['weight_analysis'] = w
    kd['dry_mass_estimate_kg'] = float(kd['dry_mass_estimate_kg']) + m
    if isinstance(kd.get('total_mass_kg'), (int, float)):
        kd['total_mass_kg'] = float(kd['total_mass_kg']) + m
    kd['dry_mass_basis'] = (str(kd.get('dry_mass_basis') or '')
                            + DRY_MASS_BASIS_TANK_ADDED
                            + (DRY_MASS_BASIS_PRESSURANT_ADDED
                               if gaz is not None else ''))
    return True


def _pressurant_mass(kap):
    """Basınçlandırma şişesi ve gazı: ``weight_analysis`` alanları [kg] | None.

    Yalnız tank basıncını kullanıcı verdiyse (``tank_pressure_source ==
    'user'``) sayılır: kendinden basınçlı N2O'da gaz yoktur. Hacim, tankın
    boyutlandırılan boşluğudur (silindir + iki 2:1 başlık); şişe ve gaz
    modeli sıvı motorunkidir (``design_space.mass_items``).
    """
    if kap.get('tank_pressure_source') != TANK_PRESSURE_SOURCE_USER:
        return None
    from hrma.analysis.pressurant_sizing import (DEFAULT_STORAGE_PRESSURE,
                                                 regulated_pressurant)
    from hrma.design_space.mass_items import bottle_shell_kg
    try:
        o = kap['dimensions']
        cap = float(o['diameter']) / 1e3
        hacim = np.pi / 4.0 * cap ** 2 * (
            float(o['cylinder_length_mm'])
            + 4.0 / 3.0 * float(o['head_depth_mm'])) / 1e3
        depo = regulated_pressurant(hacim, float(kap['meop_bar']) * 1e5,
                                    gas='helium')['storage']
        sise = bottle_shell_kg(float(depo['bottle_water_volume_m3']),
                               DEFAULT_STORAGE_PRESSURE)
        sonuc = {'pressurant_bottle_weight': float(sise['mass_kg']),
                 'pressurant_gas_weight': float(depo['stored_mass_kg'])}
    except (KeyError, TypeError, ValueError, ArithmeticError):
        return None
    return sonuc if all(np.isfinite(v) and v > 0.0
                        for v in sonuc.values()) else None


def apply_injector_to_dry_mass(results, injector_mass_kg, source,
                               fuel_type=None):
    """``/calculate``in kuru kütle adımı: enjektör plakası, sonra çizilen
    motorun tamamı (:func:`apply_drawn_assembly_mass`). Uçuş aracı, yörünge,
    ``.eng`` ve CAD bu çağrıdan SONRA okur."""
    plaka = _add_injector_plate(results, injector_mass_kg, source)
    return apply_drawn_assembly_mass(results, fuel_type) or plaka


def _add_injector_plate(results, injector_mass_kg, source):
    """Enjektör plakasını motorun kuru kütlesine ekler (TEK kuru kütle).

    V306/HİBRİT-KÜTLE (kalem 6, S1; ÖLÇÜT gözlem 2). ÖLÇÜLDÜ (taban
    bab5ba0b9, ``docs/scofield/raw/OH/V306/hibrit-kutle/olcum_once.json``):
    aynı yanıtta iki "kuru kütle" vardı — ``design_summary.key_dimensions.
    dry_mass_estimate_kg`` (kamara + uç kapakları + çizilen nozul; ENJEKTÖR
    YOK) ⟷ ``cad_design...mass_breakdown.total_dry_mass`` (kamara + nozul +
    enjektör; KAPAK YOK): L1 0,2994 ⟷ 0,2888, örnek 12,4919 ⟷ 11,9790,
    L2 4,3789 ⟷ 4,5200, L4 88,42 ⟷ 96,89 kg. Enjektör plakası motorla
    uçar; uçuş zincirinin kuru kütlesi (.eng, yörünge, T/W, 6-DOF) onu
    içermiyordu. Artık motorun kuru kütlesi kamara + kapaklar + nozul +
    enjektördür; CAD toplamı ÇİZİLEN parçaları sayar ve farkı tam olarak
    çizilmeyen uç kapaklarıdır (künyede adıyla).

    ``injector_mass_kg``: CAD kütle dökümünün AYNI işlevi
    (``MotorCADDesigner._estimate_component_mass('injector', ...)``);
    koşuda enjektör yoksa 0 → hiçbir şey değişmez (sayı uydurulmaz).
    """
    try:
        m = float(injector_mass_kg)
    except (TypeError, ValueError):
        return False
    if not (np.isfinite(m) and m > 0.0):
        return False
    yap = results.get('structural_analysis')
    w = yap.get('weight_analysis') if isinstance(yap, dict) else None
    kd = (results.get('design_summary') or {}).get('key_dimensions')
    if not (isinstance(w, dict) and isinstance(kd, dict)
            and isinstance(w.get('total_weight'), (int, float))
            and isinstance(kd.get('dry_mass_estimate_kg'), (int, float))):
        return False
    w = dict(w)
    w['injector_weight'] = m
    w['injector_weight_source'] = source
    w['total_weight'] = float(w['total_weight']) + m
    w['weight_breakdown'] = _dry_mass_breakdown_percent(w)
    yap['weight_analysis'] = w
    kd['dry_mass_estimate_kg'] = float(kd['dry_mass_estimate_kg']) + m
    if isinstance(kd.get('total_mass_kg'), (int, float)):
        kd['total_mass_kg'] = float(kd['total_mass_kg']) + m
    from hrma.analysis.structural_analysis import (
        DRY_MASS_BASIS_DRAWN_NOZZLE, DRY_MASS_BASIS_DRAWN_NOZZLE_OUTSIDE_VALIDITY)
    ek_tani = DRY_MASS_BASIS_DRAWN_NOZZLE_OUTSIDE_VALIDITY[
        len(DRY_MASS_BASIS_DRAWN_NOZZLE):]
    kd['dry_mass_basis'] = (
        (DRY_MASS_BASIS_WITH_INJECTOR_AND_TANK
         if 'oxidizer_tank_weight' in w else DRY_MASS_BASIS_WITH_INJECTOR
         + (DRY_MASS_BASIS_TANK_MISSING
            if 'oxidizer_tank_shell_mass_kg' in kd else ''))
        + (ek_tani if kd.get('dry_mass_model_validity_limit_exceeded')
           else ''))
    return True


def user_tank_blowdown_block():
    """Kullanıcı tank basıncı kipinde ``tank_blowdown`` bloğu (yalnız N₂O).

    ``_tank_blowdown_block`` denge iki-faz SAF N₂O tankını çözer (tank
    basıncı = P_sat(T)); kullanıcı tank basıncı kipinde tank He/N₂ ile
    takviyelidir ve basınç bir başka gazdan gelir. Saf N₂O eğrisini o tanka
    yayımlamak başka bir tankın geçmişini göstermek olurdu: blok sayı
    İÇERMEZ, yalnız tasarım noktası yayımlanır (Astra danışması 9 — kapsam
    kararı). v3.0.1 (V301/H1): tasarım noktası tüketicileri bu bloğun
    geçmişine değil tankın kendi hâline (P_tank, T) bağlıdır — slosh ve kap
    blokları ``user_tank_liquid_density`` / ``user_tank_vessel_state``ten
    okur; O/F kaymasının blowdown durumu (geçmiş ister) NOT_MODELLED kalır
    (``user_tank_of_shift_declaration``).
    """
    return {
        'status': 'NOT_MODELLED',
        'basis': (
            'equilibrium two-phase N2O tank blowdown '
            '(hrma/analysis/tank_blowdown.N2OTankBlowdown; Whitmore & '
            'Chandler, JPP 27(4) 2011) - NOT APPLIED in this mode'),
        'tank_pressure_source': TANK_PRESSURE_SOURCE_USER,
        'reason': (
            'user-supplied (supercharged) tank pressure: the '
            'self-pressurised equilibrium N2O blowdown model does not apply '
            'to a pressurant-charged tank, so no tank pressure, temperature '
            'or mass-flow history is published. Only the design point is '
            'published.'),
        'not_modelled': [
            'pressurant (He/N2) ullage expansion and its energy balance',
            'pressurant dissolution into / desorption from the liquid N2O '
            '(flagged by Waxman et al., AIAA 2013-3636, Sec. III.A)',
            'liquid-vapour phase exchange and wall heat transfer in the '
            'ullage',
            'regulator inflow (if a regulated feed is used)',
        ],
        'not_modelled_basis': (
            'a transient model of a pressurant-charged tank needs pressurant '
            'species conservation, ullage expansion, energy balances, phase '
            'exchange and wall heat transfer (Zimmerman et al., AIAA '
            '2013-4045, Secs. II.A, II.C, IV); HRMA does not solve it.'),
    }


# ---------------------------------------------------------------------------
# v3.0.1 (V301/H1) — KULLANICI TANK KİPİNDE TANK KABI, SLOSH, O/F KAYMASI
#
# ÖLÇÜLDÜ (docs/scofield/raw/OH/V301/bilinen/hibrit/once.json, taban
# 6369bf037): ``tank_pressure_source = 'user'`` kipinde kap bloğu
# NOT_MODELLED'dı ("MEOP yalnız blowdown modelinden gelir; basınçla beslenen
# tank girdisi yok" — kulvar T'den beri yanlış cümle); slosh bloğu doymuş
# sıvı yoğunluğuyla (785,10 kg/m³) boyutlanıyordu, oysa aynı yanıttaki
# enjektör devresi 60 bar'da sıkıştırılmış sıvı (803,03 kg/m³) kullanıyor ve
# tank hacmi 60 ⟷ 80 bar arasında bit-aynı kalıyordu.
#
# Ana model kararı (brif H1): kullanıcı tank kipinde MEOP = P_tank — basınçla
# beslenen tankın işletme basıncı tanım gereği budur. Kap hesabı P_sat
# kipiyle AYNI işlevden (``_oxidizer_tank_vessel_block`` →
# ``PressureVesselAnalyzer.analyze``, aynı malzeme, aynı boyutlandırma kipi)
# geçer; bu işlevler yalnız GİRDİ hâlini ve künyesini verir.
# ---------------------------------------------------------------------------
USER_TANK_VOLUME_SOURCE = (
    "user tank pressure mode (tank_pressure_source = 'user'): the SAME "
    'sizing formula as the self-pressurised tank, V = (m_ox / rho_l) / liquid '
    'fill fraction, with the liquid density at the tank state rho_l(P_tank, '
    'T) (see liquid_density_basis) and the declared default fill fraction '
    '(ullage margin). The blowdown history does not exist in this mode; the '
    'tank state is the design point')

USER_TANK_VESSEL_BASIS = (
    'oxidizer tank pressure-vessel sizing by '
    'hrma/analysis/pressure_vessel.py (AIAA S-080A-2018 metallic vessel '
    'mode: proof = 1.5 x MEOP, burst = 2.0 x MEOP, mean-radius membrane hoop '
    'thickness; actual burst = min(Faupel thick-wall, thin-wall plastic '
    'limit)) - the same analyser and the same call as the self-pressurised '
    "tank. In user tank pressure mode (tank_pressure_source = 'user') MEOP "
    'is the user-supplied tank pressure and the wall design temperature is '
    'the tank liquid temperature of this design (no tank history exists in '
    'this mode); the diameter is the tank geometry the oxidizer_tank_slosh '
    'block publishes (one tank, one geometry). No wall thickness is '
    'computed anywhere in the hybrid solver, so the module runs in SIZING '
    'mode and returns the REQUIRED thickness - there is no as-built wall '
    'here to verify.')

USER_TANK_OF_SHIFT_BASIS = (
    "user tank pressure mode (tank_pressure_source = 'user', pressure-fed "
    'tank): if the tank pressure is held at its set value (regulated '
    'pressurant), the oxidiser flow stays at the design value and the '
    "'regulated' case above IS this design's O/F shift (driven by the "
    'regressing port only). An unregulated pressurant tank whose pressure '
    'decays also drives O/F through a falling oxidiser flow; that case needs '
    'the ullage pressure history (see tank_blowdown.not_modelled) and is '
    'NOT_MODELLED.')

USER_TANK_OF_SHIFT_BLOWDOWN_REASON = (
    'user tank pressure mode: an O/F history for a decaying (unregulated) '
    'pressurant tank needs the tank pressure history - pressurant ullage '
    'expansion and energy balance, pressurant dissolution, phase exchange '
    'and wall heat transfer - which HRMA does not solve (tank_blowdown.'
    'not_modelled; Zimmerman et al., AIAA 2013-4045, Secs. II.A, II.C, IV). '
    'The self-pressurised N2O blowdown curve does not apply to this tank. '
    'No blowdown O/F curve is estimated.')


def _kullanici_tank_sicakligi(motor):
    """Kullanıcı tank kipinde tank sıvısının sıcaklığı [K] + künyesi.

    N₂O: enjektör devresinin ``T_ox_K`` ifadesinin AYNISI (kullanıcı
    ``oxidizer_temp``i ya da ``TANK_TEMPERATURE_DEFAULT_K``). Diğer
    oksitleyiciler: çözücünün sıvı yoğunluğunun AİT OLDUĞU referans durum
    (``external_data_fetcher.OXIDIZER_REFERENCE_STATE``: LOX 90,19 K NIST SRD
    69, H₂O₂ 293,15 K AFRPL-TR-67-144). Tabloda yoksa ``(None, gerekçe)`` —
    sıcaklık uydurulmaz.
    """
    ox = _ox_key(getattr(motor, 'oxidizer_type', None))
    if ox == 'n2o':
        if motor.tank_temperature is not None:
            return float(motor.tank_temperature), (
                'tank temperature of this design (user input oxidizer_temp), '
                'the same value the injector circuit uses')
        return float(TANK_TEMPERATURE_DEFAULT_K), (
            f'default {TANK_TEMPERATURE_DEFAULT_K} K storage temperature '
            f'(the same default the injector circuit uses)')
    from hrma.data.external_data_fetcher import OXIDIZER_REFERENCE_STATE
    kayit = OXIDIZER_REFERENCE_STATE.get(ox)
    if not kayit:
        return None, (f'no reference liquid state is defined for oxidizer '
                      f'"{ox}", so no tank temperature exists for it')
    return float(kayit[0]), (
        f'reference liquid state of the solver {ox} density '
        f'({float(kayit[0]):g} K; {kayit[1]}) - the hybrid solver has no '
        f'separate {ox} tank temperature')


def user_tank_liquid_density(motor):
    """Kullanıcı tank kipinde tank sıvı yoğunluğu ρ(P_tank, T) + künyesi.

    N₂O: ``n2o_inlet_liquid_density`` (enjektör devresinin giriş hâli
    yoğunluğunu veren işlevin AYNISI; hat kaybı modellenmediği için
    P₁ = P_tank ve iki hâl özdeştir — aynı sayı). Diğer oksitleyiciler:
    çözücünün besleme sıvı yoğunluğu (devrenin kullandığı sayı); bu
    akışkanlar için basınç (sıkıştırılmış sıvı) düzeltmesi modellenmez ve
    künye bunu söyler.
    """
    p_tank = float(motor._user_tank_feed['tank_pressure_bar'])
    ox = _ox_key(getattr(motor, 'oxidizer_type', None))
    if ox == 'n2o':
        T, _ = _kullanici_tank_sicakligi(motor)
        rho, kunye = n2o_inlet_liquid_density(T, p_tank)
        return float(rho), (
            f'tank liquid at the tank state (P_tank = {p_tank:g} bar, T = '
            f'{T:g} K) - the same state and the same function as the '
            f'injector inlet (P_1 = P_tank, no feed-line loss is modelled): '
            + kunye)
    rho = getattr(motor, '_inj_rho_ox', None)
    try:
        rho = float(rho)
    except (TypeError, ValueError):
        rho = None
    if not (rho and np.isfinite(rho) and rho > 0):
        rho = float(motor._get_oxidizer_density())
    _T, T_kunye = _kullanici_tank_sicakligi(motor)
    return rho, (
        f'the {ox} feed liquid density the solver uses for this design '
        f'({rho:.6g} kg/m^3, the same value as the injector circuit; '
        f'{T_kunye}). No compressed-liquid (pressure) correction is '
        f'modelled for {ox}, so the tank pressure does not change it')


def user_tank_vessel_state(motor):
    """Kullanıcı tank kipinde kap bloğunun tasarım hâli; kip dışında ``None``.

    Döner ``{'meop_bar', 'design_temperature_K', 'basis', 'fields'}``.
    MEOP = P_tank (tanım gereği işletme basıncı); regülatör kilitlenmesi ve
    ısıl sapma MODELLENMEZ (künyede). Sıcaklık ``_kullanici_tank_sicakligi``
    (tanımsızsa ``None`` — kap bloğu analizörün ret dalından adıyla düşer,
    sıcaklık uydurulmaz).
    """
    durum = getattr(motor, '_user_tank_feed', None)
    if durum is None:
        return None
    p_tank = float(durum['tank_pressure_bar'])
    T, T_kunye = _kullanici_tank_sicakligi(motor)
    return {
        'meop_bar': p_tank,
        'design_temperature_K': T,
        'basis': USER_TANK_VESSEL_BASIS,
        'fields': {
            'tank_pressure_source': TANK_PRESSURE_SOURCE_USER,
            'meop_source': (
                f"user-supplied tank pressure (tank_pressure_source = "
                f"'user'): a pressure-fed tank operates at its set pressure "
                f"by definition, so MEOP = P_tank = {p_tank:g} bar. "
                f'NOT_MODELLED: regulator lock-up (creep above the set '
                f'point) and thermal excursion (soak / solar heating of the '
                f'liquid and the pressurant) that could raise the tank '
                f'pressure above this value; no relief or set-point margin '
                f'is added'),
            'inner_diameter_source': (
                'oxidizer_tank_slosh block of this run (tank volume V = '
                '(m_ox / rho_l(P_tank, T)) / fill fraction, diameter from '
                'the declared L/D ratio) - one tank, one geometry'),
            'design_temperature_source': (
                T_kunye + '; in this mode no tank temperature history '
                'exists (the tank state is the design point)'),
        },
    }


def user_tank_of_shift_declaration(of_shift_block):
    """Kullanıcı tank kipinde ``of_shift`` beyanı (blok YERİNDE güncellenir).

    Regüleli durum (ṁ_ox sabit) bu kipte basınç tutulan tankın O/F
    kaymasıdır ve zaten çözülüyor; blowdown durumu tank basınç geçmişi ister
    ve NOT_MODELLED kalır — gerekçesi bu kipin kendi cümlesidir (saf N₂O
    blowdown eğrisi bu tanka ait değildir). Sayı eklenmez.
    """
    if not isinstance(of_shift_block, dict):
        return of_shift_block
    of_shift_block['user_tank_pressure_basis'] = USER_TANK_OF_SHIFT_BASIS
    bd = of_shift_block.get('blowdown')
    if isinstance(bd, dict) and bd.get('status') == 'NOT_MODELLED':
        bd['reason'] = USER_TANK_OF_SHIFT_BLOWDOWN_REASON
    return of_shift_block


def eleman_girdileriyle_tasarla(inj_spec, eleman_girdileri):
    """Hibrit devre çağrısı — pintle dışı eleman girdileriyle (V301/E2).

    ``eleman_girdileri``: ``{'impingement': {...}, 'swirl': {...}}`` — anahtar
    adları ``injector_design.ELEMENT_REQUEST_FIELDS`` sözlüğündeki devre
    adlarıdır (uç çevirir ve ``element_clean_inputs`` kapısından geçirir).
    Benzer-akışkan çarpışmalı tip HER ZAMAN ``design_like_doublet``ten geçer
    (çift sayıda delik), swirl tipi ``design_swirl_element``ten (girdi yoksa
    ``design_injector`` ile aynı devre + ``element_plan`` künyesi). Duş
    başlığında kullanıcının delik sayısı ve imalat bandı planlayıcıya gider
    (``n_orifices_ox`` / ``orifice_constraints``); verilmezse çağrı
    ``design_injector(inj_spec)``le birebir aynıdır.
    """
    from hrma.engines.injector_design import (design_coaxial_element,
                                              design_injector,
                                              design_like_doublet,
                                              design_swirl_element)
    girdi = eleman_girdileri if isinstance(eleman_girdileri, dict) else {}
    tip = inj_spec.get('injector_type')
    if tip == 'coaxial':
        # V301/H2: tek akışkanlı koaksiyel eleman devrede (iç jet payı
        # ``girdi['coaxial']``; yoksa devrenin beyanlı varsayılanı).
        if girdi.get('coaxial'):
            inj_spec['coaxial'] = dict(girdi['coaxial'])
        return design_coaxial_element(inj_spec)
    if tip == 'like_impinging':
        if girdi.get('impingement'):
            inj_spec['impingement'] = dict(girdi['impingement'])
        return design_like_doublet(inj_spec)
    if tip == 'swirl':
        if girdi.get('swirl'):
            inj_spec['swirl'] = dict(girdi['swirl'])
        return design_swirl_element(inj_spec)
    if tip == 'showerhead' and girdi.get('showerhead'):
        sh = girdi['showerhead']
        if sh.get('n_holes') is not None:
            inj_spec['n_orifices_ox'] = int(sh['n_holes'])
        bant = {a: sh[b] for a, b in (('d_min_mm', 'd_min_mm'),
                                      ('d_max_mm', 'd_max_mm')) if b in sh}
        if bant:
            inj_spec['orifice_constraints'] = bant
    return design_injector(inj_spec)


# ---------------------------------------------------------------------------
# V306/HİBRİT-ÇAPRAZ (kalem 1, UÇUŞ-2 DEVİR 1c) — YAYIMLANAN BOŞALMA SERİSİ
# ---------------------------------------------------------------------------
# ÖLÇÜLDÜ (taban 700a67586, d24 HIBRIT_YUK 1000 N / 10 s / N2O-HTPB):
# ``tank_blowdown.time_s`` 0,05 s'de başlıyordu. Kök çözücünün kayıt
# düzenindedir (``TransientBallistics.solve``): adım k'nın durumu (k·Δt
# anındaki tank, port, Pc, ṁ, F) hesaplanır, ``t += Δt`` YAPILDIKTAN SONRA
# kaydedilir; yani her örnek, uygulandığı aralığın SONUNA etiketlenir ve
# t = 0 durumu (ateşleme anı: dolu tank, ilk port, tasarım itkisi) seride
# hiç görünmez. Motorun ∫F dt'si [0, Δt] aralığını içermiyor (8 983,42 N·s),
# uçuş ise örtük ateşleme kuralıyla (0, F[0]) ekleyip 9 033,42 N·s uçuruyordu;
# harcanan kütlenin yamuk integrali de aynı aralığı kaçırıyordu.
#
# Çözücü açık (explicit) Euler yürüyüşüdür: adım k'nın değeri
# [k·Δt, (k+1)·Δt) aralığında SABİT uygulanır (tank ``step(ṁ_k, Δt)``,
# yakıt ``ṁ_f,k·Δt``). Yayımlanan seri bu modeli birebir taşır:
#   * t = 0'da adım 0'ın durumu (modelin ateşleme koşulu — uydurulmuş bir
#     başlangıç değil, çözücünün ilk çözdüğü durum);
#   * her adımın değeri kendi aralığının ORTASINDA ((k + ½)·Δt);
#   * son örnek yanmanın bittiği anda, son adımın değeriyle.
# Bu parçalı doğrusal eğrinin yamuk integrali her akı için TAM OLARAK
# Σ değer_k·Δt'dir: her adım bir kez ve yalnız bir kez integre edilir, ilk
# aralık dâhil. Böylece impuls, oksitleyici ve yakıt aynı kuralla (modelin
# kendi Euler toplamı) yayımlanır ve uçuşun ``normalize_thrust_curve``
# yamuk integrali motorun sayısıyla aynı sayıdır.
#
# SON ADIM: sıvı son adımın İÇİNDE biterse tank ``ṁ·Δt`` yerine kalan sıvıyı
# verir (``N2OTankBlowdown.step``: dm = m_l). Son aralığın süresi, tankın
# KENDİ envanterinden (başlangıç − son toplam N₂O kütlesi) okunan gerçek
# teslimle kısaltılır: f = teslim_son / (ṁ_son·Δt); yanma o anda biter.
# Kısalan son aralıkta orta nokta düzeni eşit aralıklı değildir; yamuk
# integrali Euler toplamından (Δt − f·Δt)·(ṁ_son − ṁ_önceki)/4 kadar
# ayrışır (ölçüldü: d24 1000 N / 10 s, 1,0e-6 kg / 3,19 kg). Fark
# ``oxidizer_inventory.difference_kg``de SAYIYLA yayımlanır ve Δt ile söner.
# YAKIT son adımın içinde biterse (``web_exhausted``) aynı kural yakıta
# uygulanır: f = (yüklenen − önceki adımlarda yanan)/(ṁ_f,son·Δt). ÖLÇÜLDÜ
# (3.1.0, yeni HTPB çifti): 10 ve 20 kN motorda yanan yakıt yüklenenden %0,36
# ve %0,25 FAZLA yayımlanıyordu; eski çiftte yanma hep oksitleyiciyle
# bittiği için görünmüyordu. Yüklenen yakıt çözücünün ``fuel_available_kg``
# alanından okunur; alan yoksa f = 1 kalır.
# Başka bitişlerde (enjektör kararsızlığı, kamara basıncı ortamın altına)
# son adım tam uygulanmıştır, f = 1; tankın envanteriyle fark varsa SAYIYLA
# yayımlanır (sessiz kabul yok).
BLOWDOWN_PUBLICATION_BASIS = (
    'Published blowdown series (HRMA rule, V306): the solver is an explicit '
    'Euler march - the state of step k (tank, port, Pc, mass flows, thrust) '
    'is computed at t = k*dt and held over [k*dt, (k+1)*dt). The series '
    'starts at t = 0 with the state of step 0 (the ignition condition the '
    'model solved: full tank, initial port, design-point thrust), carries '
    'each step value at the middle of its own interval and ends at the end '
    'of the burn with the last step value. The trapezoidal integral of this '
    'curve equals sum(value_k * dt) for every flow, so each step - the '
    'first one included - is integrated exactly once and impulse, '
    'oxidiser and fuel follow the same rule. If the liquid runs out inside '
    'the last step the tank delivers only the liquid left; that step is '
    'shortened to the delivered mass read from the tank inventory and the '
    'burn ends there; the published oxidiser then equals what the tank gave '
    'to within dt/4 x |change of the oxidiser flow over the last step| '
    '(trapezoidal representation of the shortened step, reported in '
    'oxidizer_inventory.difference_kg).')

#: Son adım kesrinin kabul payı (kayan nokta artığı; fizik değil).
BLOWDOWN_LAST_STEP_FRACTION_REL_TOL = 1e-9
#: Teslim eğrisinin ekran künyesi (EN; TR karşılığı i18n_charts.js).
BLOWDOWN_THRUST_CURVE_BASIS = (
    'Self-pressurised N2O tank blowdown solution of this run: tank pressure, '
    'oxidiser flow, chamber pressure and thrust fall during the burn. This '
    'is the delivered curve the flight integrates; its trapezoidal integral '
    'is the published total impulse. The curve starts at t = 0 with the '
    'ignition state and each solver step is integrated once. The '
    'constant-oxidiser-flow design curve is published separately for '
    'comparison.')


def blowdown_published_series(sol, dt, tank_mass_initial_kg=None,
                              tank_mass_final_kg=None):
    """``TransientBallistics.solve`` sonucundan yayımlanan seriyi kurar.

    Dönüş: ``{'source_index', 'time_s', 'last_step_fraction',
    'oxidizer_tank_delivered_kg', 'oxidizer_euler_kg', 'basis'}``.
    ``source_index[i]`` yayımlanan i. örneğin çözücü adımıdır; her seri
    ``[dizi[j] for j in source_index]`` ile yayımlanır (tek eşleme, bütün
    seriler aynı zaman eksenine hizalı). Ayrıntı modülün bu bölümündeki
    künyede (``BLOWDOWN_PUBLICATION_BASIS``).
    """
    n = len(sol['time'])
    dt = float(dt)
    mdot_ox = [float(x) for x in sol['mdot_ox']]
    euler_ox = dt * sum(mdot_ox)
    teslim = None
    kesir = 1.0
    if (tank_mass_initial_kg is not None and tank_mass_final_kg is not None):
        teslim = float(tank_mass_initial_kg) - float(tank_mass_final_kg)
        if (sol.get('end_event') == 'oxidizer_depleted' and n >= 1
                and mdot_ox[-1] > 0.0):
            onceki = dt * sum(mdot_ox[:-1])
            aday = (teslim - onceki) / (mdot_ox[-1] * dt)
            if 0.0 < aday <= 1.0 + BLOWDOWN_LAST_STEP_FRACTION_REL_TOL:
                kesir = min(aday, 1.0)
    yakit = sol.get('fuel_available_kg')
    if (sol.get('end_event') == 'web_exhausted' and yakit is not None
            and n >= 1 and float(sol['mdot_fuel'][-1]) > 0.0):
        mdot_f = [float(x) for x in sol['mdot_fuel']]
        aday = (float(yakit) - dt * sum(mdot_f[:-1])) / (mdot_f[-1] * dt)
        if 0.0 < aday < 1.0:
            kesir = aday
    son_bas = (n - 1) * dt
    son_boy = kesir * dt
    zaman = [0.0]
    kaynak = [0]
    for k in range(n - 1):
        zaman.append((k + 0.5) * dt)
        kaynak.append(k)
    orta_son = son_bas + 0.5 * son_boy
    bitis = son_bas + son_boy
    if orta_son > zaman[-1] and bitis > orta_son:
        zaman.append(orta_son)
        kaynak.append(n - 1)
    zaman.append(bitis)
    kaynak.append(n - 1)
    return {
        'source_index': kaynak,
        'time_s': zaman,
        'last_step_fraction': kesir,
        'oxidizer_tank_delivered_kg': teslim,
        'oxidizer_euler_kg': euler_ox,
        'basis': BLOWDOWN_PUBLICATION_BASIS,
    }


#: V307/ÇALKANTI-MOTOR — tank SIVI kütlesi serisinin künyesi (yalnız
#: ``oxidizer_inventory.liquid_mass_*``; bloğun öbür alanları değişmedi).
TANK_LIQUID_MASS_SERIES_BASIS = (
    'Liquid N2O left in the tank at the step boundaries of THIS blowdown '
    'solution, read from the tank model of this run step by step (the '
    'equilibrium liquid/vapour split of N2OTankBlowdown, Whitmore & Chandler '
    '2011): t = 0 is the ignition state (tank_initial_liquid_kg), t = '
    '(k+1)*dt the state after step k; when the liquid runs out inside the '
    'last step that boundary is the end of the shortened step (the end of '
    'the published burn) and the liquid there is 0. The liquid falls faster '
    'than the oxidiser flow alone: part of it evaporates to keep the ullage '
    'at saturation pressure, so liquid left differs from tank_initial_liquid_kg '
    'minus the oxidiser delivered. Vapour is not liquid and is not in this '
    'series. Consumer: the slosh connection of the 6-DOF tank list '
    '(hrma/analysis/slosh_motor_baglanti.py).')


def tank_liquid_mass_series(history, dt, m_liquid_0, end_event,
                            n_samples, end_time_s,
                            max_points=TANK_BLOWDOWN_MAX_POINTS):
    """Tankın sıvı kütlesi adım sınırlarında: ``(zaman_s, kütle_kg)``.

    V307/ÇALKANTI-MOTOR (CALKANTI §A.2): çalkantı bağlantısı tankın SIVI
    kütlesini ister. Çözücünün tank nesnesi her adımın sonundaki durumu
    (``N2OTankBlowdown._pack_state``: ``m_liquid``) kaydeder; seri buradan
    okunur, yeniden türetilmez. ``m_liquid_0 − ∫ṁ_ox dt`` KULLANILMAZ:
    sıvının bir kısmı ullage'ı doyma basıncında tutmak için buharlaşır
    (ölçüldü, örnek hibrit: sıvı 12,502 kg biterken teslim edilen
    oksitleyici 11,328 kg).

    Zaman ekseni yayımlanan serinin (``blowdown_published_series``) adım
    sınırlarıdır: 0, dt, 2dt, … Sıvı son adımın içinde bittiyse
    (``end_event == 'oxidizer_depleted'`` ve tank her örnek için bir kez
    ilerledi) son sınır kısaltılmış adımın sonudur (``end_time_s``) ve
    sıvı orada 0'dır. Yanma başka sebeple bittiyse (ör. ``web_exhausted``)
    tank son örnekte ilerletilmemiştir; seri tankın son ilerlediği sınırda
    biter (dışdeğerleme yok). Kayıt yoksa ``None``.
    """
    if not history or m_liquid_0 is None:
        return None
    zaman = [0.0]
    kutle = [float(m_liquid_0)]
    for k, durum in enumerate(history):
        zaman.append((k + 1) * float(dt))
        kutle.append(float(durum['m_liquid']))
    if (end_event == 'oxidizer_depleted' and len(history) == int(n_samples)
            and end_time_s is not None and float(end_time_s) > zaman[-2]):
        zaman[-1] = float(end_time_s)
    stride = max(1, len(zaman) // int(max_points))
    secilen = list(range(0, len(zaman), stride))
    if secilen[-1] != len(zaman) - 1:
        secilen.append(len(zaman) - 1)
    return ([zaman[i] for i in secilen], [kutle[i] for i in secilen])


#: V307/ÇALKANTI-KARARLILIK — tank SIVI yoğunluğu serisinin künyesi (yalnız
#: ``oxidizer_inventory.liquid_density_kg_m3``).
TANK_LIQUID_DENSITY_SERIES_BASIS = (
    'Saturated-liquid density of the N2O in the tank at the same step '
    'boundaries as liquid_mass_kg (time axis liquid_mass_time_s): rho_l(T) '
    'of the tank temperature recorded by the tank model of THIS run at each '
    'boundary, evaluated with the same saturation model the tank uses '
    '(hrma.analysis.tank_blowdown.N2OSaturation). The tank cools as it '
    'empties, so the liquid becomes denser during the burn; liquid volume = '
    'liquid_mass_kg / liquid_density_kg_m3. null where the saturation model '
    'has no liquid state at the recorded temperature. Consumer: the slosh '
    'connection of the 6-DOF tank list (hrma/analysis/slosh_motor_baglanti.py).')


def tank_liquid_density_series(history, T_0, use_coolprop=True,
                               max_points=TANK_BLOWDOWN_MAX_POINTS):
    """Tank sıvısının doyma yoğunluğu ρ_l(T) adım sınırlarında [kg/m³].

    V307/ÇALKANTI-KARARLILIK (CALKANTI §A.2, karar 16 Kas): kendinden
    basınçlı N₂O tankı boşalırken soğur ve sıvı yoğunlaşır (örnek hibrit:
    293,15 → 273,64 K, 785,1 → 904,6 kg/m³). Çalkantı doluluğu hacimden
    kurulur: V_sıvı = m_sıvı/ρ_l(T). Sınırlar ve seyreltme
    :func:`tank_liquid_mass_series` ile AYNIDIR (t = 0 ateşleme durumu
    ``T_0``; sonra her adımın sonundaki tank sıcaklığı
    ``N2OTankBlowdown._pack_state['T']``). Yoğunluk tankın kullandığı doyma
    modelinin AYRI bir örneğinden okunur (tankın kenetleme defteri
    değişmesin). Doyma modelinin sıvı hâli vermediği sıcaklıkta ``None``.
    Kayıt yoksa ``None``.
    """
    if not history or T_0 is None:
        return None
    from hrma.analysis.tank_blowdown import N2OSaturation
    ozellik = N2OSaturation(use_coolprop=use_coolprop)
    sicaklik = [float(T_0)] + [float(durum['T']) for durum in history]
    stride = max(1, len(sicaklik) // int(max_points))
    secilen = list(range(0, len(sicaklik), stride))
    if secilen[-1] != len(sicaklik) - 1:
        secilen.append(len(sicaklik) - 1)
    out = []
    for i in secilen:
        try:
            rho = float(ozellik.rho_l(sicaklik[i]))
        except (ValueError, ArithmeticError):
            rho = None
        out.append(rho if rho is not None and np.isfinite(rho) and rho > 0.0
                   else None)
    return out


#: V306/HİBRİT-ÇAPRAZ (kalem 1) — teslim büyüklüklerinin kaynağı.
DELIVERY_SOURCE_BLOWDOWN = 'tank_blowdown'
DELIVERY_SOURCE_REGULATED = 'regulated_design_curve'
CONSTANT_OXIDIZER_FLOW_BUDGET_BASIS = (
    'The same design with a CONSTANT oxidizer flow (regulated feed): the '
    'thrust curve of the design point integrated over the requested burn '
    '(port regression only). The self-pressurised N2O tank does not hold '
    'its pressure: tank pressure, oxidizer flow and thrust fall during the '
    'burn, so the delivered impulse, burn time and propellant above come '
    'from the tank blowdown solution and this budget is shown only for '
    'comparison.')


#: V306/HİBRİT-ÇAPRAZ-2 (kalem 1) — boşalma kipinde O/F kayması serilerinin
#: künyesi ve ``of_shift.series_location`` metni.
BLOWDOWN_OF_SHIFT_SERIES_BASIS = (
    'Delivered O/F(t), c*(t) and Isp(t) of THIS run on the time axis of the '
    'delivered thrust curve (thrust_curve.time; the self-pressurised N2O '
    'tank blowdown solution, tank_blowdown): O/F is the blowdown solution '
    'of_ratio (tank_blowdown.of_ratio); c* = Pc * C_D * A_t / mdot_total and '
    'Isp = F / (mdot_total * g0) of the same sample (the definitions; the '
    'chamber closure solves Pc so that this c* equals the equilibrium '
    'c*(O/F) at that O/F to within its 1 Pa root tolerance), so '
    'mdot = C_D * Pc * A_t / c* and thrust = Isp * mdot_total * g0 hold at '
    'every sample. Time averages are trapezoidal over this curve divided by the '
    'burn time; isp_mass_avg is the delivered burn-averaged Isp '
    '(isp_delivered_avg_s). The constant-oxidiser-flow (regulated) series '
    'are published in constant_oxidizer_flow_budget.of_shift_performance.')
OF_SHIFT_SERIES_LOCATION_BLOWDOWN = (
    'the delivered (self-pressurised N2O tank blowdown) O/F(t), c*(t) and '
    'Isp(t) series are published under of_shift_performance on the time '
    'axis of thrust_curve; the regulated (constant oxidiser flow) series '
    'under constant_oxidizer_flow_budget.of_shift_performance. This block '
    'carries the summary, the blowdown case and the interpolation '
    'diagnosis so the series are not duplicated in the response.')


def _blowdown_of_shift_performance(self, tb, zaman, debi, sampling,
                                   of_shift_block):
    """Boşalma kipinde ``of_shift_performance``: teslim eğrisinin ekseninde.

    ÖLÇÜLDÜ (taban 78dbb287e, ``docs/scofield/raw/OH/V306/hibrit-capraz-2/
    olcum/k1_once.json``): HİBRİT-ÇAPRAZ ``thrust_curve`` ve
    ``port_history``yi boşalma çözümüne taşıdı, ``of_shift_performance``
    regüle yürüyüşte kaldı. Uç girdide eğri 0 → 50,986 s (206 örnek), O/F
    serisi 0 → 50,0 s (398 örnek); B2-4'ün "tek indeks kümesi iki seriye"
    sözleşmesi kırıldı. 3B görünümün HUD'u (motor_viz3d.js ``ofShift``)
    itki ve port çapını boşalmadan, O/F ve Isp(t)'yi regüle yürüyüşten aynı
    t'de okuyordu: aynı anda iki farklı fiziğin sayısı yan yana.

    Değerler BU koşunun boşalma çözümünden gelir, şekil verilmez: O/F
    ``tank_blowdown.of_ratio``; c* = Pc·C_D·A_t/ṁ ve Isp = F/(ṁ·g0) aynı
    örnekten (tanımlar; tek C_D sözleşmesi, ṁ = C_D·Pc·A_t/c* ve itki =
    Isp·ṁ·g0 her örnekte yuvarlama içinde tutar). Kapanış Pc'yi bu c* denge
    c*(O/F)'ye 1 Pa kök toleransıyla eşit olacak biçimde çözer; ÖLÇÜLDÜ
    (``olcum/k1_cstar_OF_kalinti.txt``): c*(O/F) ile kurulan özdeşliğin
    kalıntısı ≤ 2,3e-7 (1 Pa / Pc mertebesi). Yayımlanan seri
    seyreltilmemiş tam çözümdür; zaman ortalamaları bu eğrinin yamuk
    integrali / yanma süresi. Seri kurulamazsa (eksik ya da
    hizasız dizi, sonlu olmayan değer) ``None`` döner ve çağıran regüle
    seriye dokunmaz — sayı uydurulmaz.
    """
    of = tb.get('of_ratio')
    F = tb.get('thrust_N')
    n = len(zaman)
    if not (isinstance(of, list) and isinstance(F, list) and n > 1
            and len(of) == n and len(F) == n and len(debi) == n):
        return None
    g0 = self.g0
    Pc = tb.get('chamber_pressure_bar')
    At = float(getattr(self, 'At', float('nan')))
    if not (isinstance(Pc, list) and len(Pc) == n and np.isfinite(At)
            and At > 0.0
            and all(np.isfinite(m) and m > 0.0 for m in debi)):
        return None
    cd_at = THROAT_DISCHARGE_COEFFICIENT * At
    cstar = [float(p) * 1e5 * cd_at / float(m) for p, m in zip(Pc, debi)]
    isp = [float(f) / (float(m) * g0) for f, m in zip(F, debi)]
    if not (all(np.isfinite(cstar)) and all(np.isfinite(isp))):
        return None
    t = np.asarray(zaman, dtype=float)
    t_son = float(t[-1])
    if not t_son > 0.0:
        return None
    cstar_ort = float(_trapezoid(cstar, t)) / t_son
    isp_ort = float(_trapezoid(isp, t)) / t_son
    c_tasarim = float(getattr(self, 'C_star', float('nan')))
    blok = {
        'time': list(zaman),
        'of_ratio': [float(o) for o in of],
        'c_star': cstar,
        'isp': isp,
        'c_star_time_avg': cstar_ort,
        'isp_time_avg': isp_ort,
        'c_star_design_of': self.C_star,
        'isp_design_of': self.Isp,
        'feed_mode': 'blowdown',
        'basis': BLOWDOWN_OF_SHIFT_SERIES_BASIS,
        'sampling': dict(sampling),
    }
    bd = (of_shift_block or {}).get('blowdown') if isinstance(
        of_shift_block, dict) else None
    if isinstance(bd, dict) and bd.get('status') != 'NOT_MODELLED':
        blok['of_ratio_design'] = bd.get('of_ratio_design')
        blok['isp_mass_avg'] = bd.get('isp_delivered_avg_s')
        blok['isp_delta_vs_design_pct'] = bd.get('isp_delta_vs_design_pct')
        blok['c_star_delta_vs_design_pct'] = (
            (cstar_ort / c_tasarim - 1.0) * 100.0
            if np.isfinite(c_tasarim) and c_tasarim > 0 else None)
        blok['total_impulse_Ns'] = bd.get('total_impulse_Ns')
        blok['total_impulse_delta_vs_design_pct'] = bd.get(
            'total_impulse_delta_vs_design_pct')
        blok['summary_block'] = 'of_shift.blowdown'
    return blok


#: V306/HİBRİT-ÇAPRAZ-2 ek tur (DEVİR 1, ana model kararı 9 Kas) — ısıl
#: maruziyet süresinin kaynağı (``thermal_protection.burn_time_source``).
THERMAL_EXPOSURE_BLOWDOWN_SOURCE = (
    'delivered burn time of this run: the self-pressurised N2O tank '
    'blowdown solution (tank_blowdown.burn_duration_s = burn_time = the '
    'duration of thrust_curve and of the flight); the chamber is exposed to '
    'the combustion gas for this long')


def _tank_blowdown_solution(motor):
    """``tank_blowdown`` bloğu — TEK çağrı noktası (erken ve yayımlanan).

    Kullanıcı tank basınçlı N₂O'da kendinden basınçlı boşalma geçersizdir
    (``user_tank_blowdown_block``); öteki her durumda motorun kendi
    ``_tank_blowdown_block`` çözümü. ``calculate`` bunu ısıl zincirden ÖNCE
    bir kez çağırır (``_tank_blowdown_erken``) ve ``_compile_results`` aynı
    nesneyi yayımlar: ısıl zincirin kullandığı süre ile yayımlanan teslim
    süresi aynı çözümdür.
    """
    if (motor._user_tank_feed is not None
            and _ox_key(getattr(motor, 'oxidizer_type', None)) == 'n2o'):
        return user_tank_blowdown_block()
    return motor._tank_blowdown_block()


def _isil_maruziyet_bosalmadan_mi(motor):
    """Isıl maruziyet süresi boşalma çözümünden mi geliyor? (tek kural)."""
    return _blowdown_delivery_applies(
        getattr(motor, '_tank_blowdown_erken', None))


def _lule_aci_blogu(nozzle_type):
    """Lülenin kontur açıları — TEK KURAL (3.0.6 ana model, 9 Kas).

    Yayımlanan ``nozzle_angles`` bloğu (``_compile_results``) ile ısı
    zincirinin girdisi (``ht_input``) AYNI açıları taşır; kontur örnekleyicisi
    (``nozzle_design.sample_nozzle_inner_contour``) açıları bu bloktan okur.
    Isı girdisi açı taşımadığında örnekleyici kendi varsayılan açısına
    düşüyordu: çan/parabolik hibritte ısı zincirinin lüle ıslak alanı
    0,0275 m² ⟷ yayımlanan konturla güverte 0,0207 m² (ölçüldü; konikte
    açılar varsayılanla örtüştüğü için fark yoktu). Açıların kendisi
    DEĞİŞMEDİ (konik 30°/15°, çan ve parabolik 45°/11°).
    """
    konik = (nozzle_type == 'conical')
    return {
        'convergent_half_angle_deg': 30.0 if konik else 45.0,
        'divergent_half_angle_deg': 15.0 if konik else 11.0,
        'nozzle_type': nozzle_type,
    }


def _isil_maruziyet_suresi_s(motor, varsayilan):
    """Isıl maruziyet süresi [s] — TEK KURAL (V306/HİBRİT-ÇAPRAZ-2 ek tur).

    Ana model kararı (9 Kas, DEVİR 1): ısıl maruziyet süresi GERÇEK yanma
    süresidir. ÖLÇÜLDÜ (taban 78dbb287e, ``docs/scofield/raw/OH/V306/
    hibrit-capraz-2/olcum/k4_astar_sure.json``): N₂O kendinden basınçlı
    tankta ``burn_time`` = ``burn_time_effective_s`` = 10,414 s (boşalma
    çözümü, itki eğrisinin ve uçuşun süresi) iken motorun ısıl zinciri
    (astar, ısı zinciri, bölgeler, lüle ısıl/erozyon, yapısal girdi) regüle
    yürüyüşün 10,0 s'sini kullanıyordu; Isıl panel aynı motoru 10,414 s ile
    boyutlayıp başka astar buluyordu (7,404 ⟷ 7,582 mm). Boşalma teslimi
    uygulanıyorsa (``_blowdown_delivery_applies``) süre o çözümün
    ``burn_duration_s``idir; değilse çağıranın kendi süresi (``varsayilan``)
    AYNEN döner — regüle / kullanıcı tank / N₂O dışı kip bit-aynı.
    """
    tb = getattr(motor, '_tank_blowdown_erken', None)
    if _blowdown_delivery_applies(tb):
        return float(tb['burn_duration_s'])
    return varsayilan


#: V306/HİBRİT-ÇAPRAZ-2 ek tur (UÇUŞ-KÜTLE DEVİR 1) — regüle bütçenin
#: harcanan itici tanımı ve eğri integralinin künyesi.
REGULATED_PROPELLANT_CONSUMED_BASIS = (
    'propellant consumed by the regulated (constant oxidiser flow) burn: '
    'oxidiser delivered (mdot_ox x burn time) + fuel removed from the grain '
    '(rho_f x N x pi/4 x (D_port_final^2 - D_port_initial^2) x L_grain, the '
    'port geometry of the same time march). It is the same number as the '
    'mass budget (propellant_mass_total) and the denominator of '
    'isp_delivered_avg_s, the specific impulse the flight and the .eng file '
    'use: I = Isp x m x g0 closes on one mass.')
MASS_FLOW_CURVE_INTEGRAL_BASIS = (
    'trapezoidal integral of the published total mass-flow series of the '
    'regulated time march. It is a numerical diagnostic, not a second '
    'consumed mass: the explicit Euler march records the fuel flow at the '
    'start of each step (rho_f x N x pi x D_k x L x rdot_k) while the port '
    'grows by 2 x rdot_k x dt, so the grain loses exactly sum(rho_f x N x '
    'pi x L x rdot_k^2 x dt^2) more than the step sum of the recorded flow '
    '(measured to round-off); the trapezoidal integral of the published '
    'series differs from the grain loss by the same order, and the gap '
    'vanishes with the step size.')


def _regule_harcanan_itici_kg(motor, t_yanma_s, egri_integrali):
    """Regüle yürüyüşün harcadığı itici — TEK SAYI (V306/HİBRİT-ÇAPRAZ-2).

    ÖLÇÜLDÜ (taban, ``docs/scofield/raw/OH/V306/hibrit-capraz-2/olcum/
    ek_kutle_once.json``): regüle kipte motor iki "harcanan" yayımlıyordu —
    ``propellant_mass_consumed_kg`` (eğrinin ∫ṁ dt'si; L3 118,10409 kg,
    ``of_shift.regulated.isp_mass_avg_s`` 233,404 s) ⟷ teslim bütçesi
    ``propellant_mass_total`` (118,17560 kg; ``isp_delivered_avg_s`` 233,263 s,
    uçuşun ve .eng'in kullandığı). Fark yakıttadır ve AYRIKLAŞTIRMADIR: açık
    Euler yürüyüşü ṁ_f'yi adım başındaki çapla kaydeder, port 2·ṙ·Δt büyür;
    tane geometrisinin çıkardığı kütle ile Euler toplamının farkı tam
    Σ ρ_f·N·π·L·ṙ_k²·Δt² (d24 AYRIŞAN: 3,198466e-3 ⟷ 3,198466e-3 kg). Aynı
    büyüklüğün iki sayısal okuması → tek sayı: korunan kütle (teslim edilen
    oksitleyici ṁ_ox·t + taneden çıkan yakıt ``m_f_grain``). Eğri integrali
    ``mass_flow_curve_integral_kg`` adıyla tanılama olarak kalır.

    Gerekli alanlar yoksa ya da sonlu değilse çağıranın eğri integrali AYNEN
    döner (sayı uydurulmaz).
    """
    try:
        m_ox = float(motor.mdot_ox) * float(t_yanma_s)
        m_f = float(motor.m_f_grain)
    except (AttributeError, TypeError, ValueError):
        return egri_integrali
    if not (np.isfinite(m_ox) and np.isfinite(m_f) and m_ox >= 0.0
            and m_f >= 0.0):
        return egri_integrali
    return m_ox + m_f


def _blowdown_delivery_applies(tb):
    """Boşalma çözümü teslim büyüklüklerinin kaynağı mı? (UÇUŞ-2 kuralı)."""
    return (isinstance(tb, dict) and tb.get('status') == 'modelled'
            and tb.get('feed_mode') == 'blowdown'
            and isinstance(tb.get('total_impulse_Ns'), float)
            and tb['total_impulse_Ns'] > 0.0
            and isinstance(tb.get('propellant_consumed_kg'), float)
            and tb['propellant_consumed_kg'] > 0.0)


def _yuklu_oksitleyici_envanteri(basic_results, tb, ox_yuklu):
    """Yüklü oksitleyici = tankın ateşleme envanteri (sıvı + ullage buharı).

    V306/HİBRİT-KÜTLE kalem 4 kuralı TEK yerde: nominal yol
    (:func:`_apply_blowdown_delivery`) ve yürüyüşsüz uq_mode örneği
    (envanter ``tank_blowdown.oxidizer_inventory``de, eğri yok) aynı işlevi
    çağırır. Envanter yoksa (N₂O dışı, gaz besleme, tank modeli
    kurulamadı) hiçbir alan değişmez. Dönüş: güncel yüklü ox [kg].
    """
    # --- V306/HİBRİT-KÜTLE (kalem 4, S1; HİBRİT-ÇAPRAZ DEVİR 1) ---------
    # TEK KÜTLE BÜTÇESİ: kendinden basınçlı tankta yüklenen oksitleyici
    # tankın ateşleme anındaki envanteridir = sıvı + ullage buharı. ÖLÇÜLDÜ
    # (taban bab5ba0b9, ``docs/scofield/raw/OH/V306/hibrit-kutle/
    # olcum_once.json``): ``oxidizer_mass`` yalnız sıvıyı sayıyordu; buhar
    # (d24 0,1252 kg = %3,55, örnek 0,4433 kg) kalkış kütlesinde, tankta
    # kalanda ve uçuşun taşıdığı kütlede yoktu, ama yanma sonunda tankta
    # kalıp araçla uçuyordu. Sıvı ve buhar çözücünün KENDİ tank nesnesinden
    # (``oxidizer_inventory``); sıvı, tankın boyutlandırıldığı m_ox ile aynı
    # sayıdır. ``propellant_mass_total`` aynı kimliği korur
    # (= oxidizer_mass + fuel_mass); kalkış kütlesi aynı buharla artar.
    _envanter = ((tb.get('oxidizer_inventory') if isinstance(tb, dict)
                  else None) or {})
    _sivi0 = _envanter.get('tank_initial_liquid_kg')
    _buhar0 = _envanter.get('tank_initial_vapour_kg')
    if (isinstance(_sivi0, float) and isinstance(_buhar0, float)
            and np.isfinite(_sivi0) and np.isfinite(_buhar0)
            and _buhar0 >= 0.0
            and abs(_sivi0 - ox_yuklu) <= 1e-9 * max(1.0, ox_yuklu)):
        ox_yuklu = _sivi0 + _buhar0
        basic_results['oxidizer_liquid_loaded_kg'] = _sivi0
        basic_results['oxidizer_ullage_vapour_kg'] = _buhar0
        basic_results['oxidizer_mass'] = ox_yuklu
        _pmt = basic_results.get('propellant_mass_total')
        if isinstance(_pmt, (int, float)) and np.isfinite(_pmt):
            basic_results['propellant_mass_total'] = float(_pmt) + _buhar0
        _kd4 = (basic_results.get('design_summary') or {}).get(
            'key_dimensions')
        if isinstance(_kd4, dict) and isinstance(
                _kd4.get('total_mass_kg'), (int, float)):
            _kd4['total_mass_kg'] = float(_kd4['total_mass_kg']) + _buhar0
        basic_results['oxidizer_mass_inventory_basis'] = (
            'LOADED oxidizer = the N2O the self-pressurised tank holds at '
            'ignition: liquid (oxidizer_liquid_loaded_kg, the m_ox the tank '
            'is sized from) + ullage vapour (oxidizer_ullage_vapour_kg), '
            'both read from the tank model of this run '
            '(tank_blowdown.oxidizer_inventory). The vapour is not burnt; it '
            'stays in the tank and flies as dead weight, so it is part of '
            'the lift-off mass and of the residual.')
    return ox_yuklu


#: 3.1.0 (karar K9) — sıvı besleme süresinin künyesi (EN; TR karşılığı
#: i18n_common.js SUNUCU_METNI_TR'de).
OXIDIZER_FEED_PHASES_BASIS = (
    'The liquid feed ends when gas is first drawn into the tank outlet: the '
    'liquid level falls to the pull-through height H = 0.69 x [Q^2 x rho_l / '
    '(g x (rho_l - rho_g))]^(1/5) (Lubin and Springer 1967; the full text was '
    'not read, the coefficient was checked by derivation), with the flow, '
    'temperature and liquid mass of the tank blowdown of this run, the tank '
    'bottom it draws and 1 g. The rest of the burn time is the gas tail. The '
    'correlation assumes a point outlet and a liquid at rest: on the example '
    'hybrid the tank CFD of HRMA gives a liquid feed 1.5 to 2 percent longer '
    'with 21 to 33 percent less liquid left, while one of two published tanks '
    'left far more liquid than the correlation predicts. '
    'The thrust and total impulse of this run still assume liquid flow until '
    'the liquid is gone, so they are an upper bound in the gas tail.')
OXIDIZER_FEED_PHASES_REASONS = {
    'feed_not_self_pressurised': (
        'the liquid feed time is computed only for the self-pressurised N2O '
        'tank; this run has no tank emptying solution, so the total burn time '
        'is shown'),
    'tank_series_missing': (
        'the tank emptying solution of this run publishes no liquid mass '
        'series or tank geometry, so the liquid feed time is not computed'),
}


def _liquid_level_m(head_type, diameter_m, equivalent_length_m, volumes_m3):
    """Dik tankta sıvı düzeyleri [m] (alt iç kutuptan), verilen hacimlerde.

    Tankın kendi meridyeni ve hacim kökü kullanılır (``tank_mass_properties``;
    çalkantı kartıyla aynı iç eğri). Başlık tipi yoksa düz dip.
    """
    from hrma.analysis import tank_mass_properties as _tmp
    m = _tmp.tank_meridian(head_type or _tmp.HEAD_FLAT,
                           radius_m=0.5 * diameter_m, wall_m=1.0,
                           equivalent_length_m=equivalent_length_m)
    profil = m.inner_profile_rz()
    ic = _tmp.ic_hacim(profil)
    return [0.0 if v <= 0.0 else _tmp.doluluk_yuksekligi(
        profil, min(v / ic, 1.0 - 1e-12)) for v in volumes_m3]


def oxidizer_feed_phases(tb, slosh, burn_time_s, g0):
    """Sıvı besleme süresi ve gaz kuyruğu (karar K9, 22 Ara 2026).

    ``burn_time`` boşalma çözümünün sıvı BİTENE kadar geçen süresidir (örnek
    hibrit 10,41 s). Oysa dipteki sıvı azalınca çıkıştan gaz emilir (tank içi
    sıvı CFD: aynı motor, düz dip 9,62 s, 0,72 kg sıvı kalırken); o andan sonra
    besleme sıvı değildir. Manşet bu ana kadarki süredir; toplam ve kuyruk
    ayrı yayımlanır:

        liquid_feed_time_s + gas_tail_time_s = burn_time

    Hesaba giren süre, itki ve impuls DEĞİŞMEZ. Kendinden basınçlı N₂O tankı
    çözülmemişse alanlar ``None`` ve neden adıyla yazılır (sayı uydurulmaz).
    """
    def _bos(kod):
        return {'liquid_feed_time_s': None, 'gas_tail_time_s': None,
                'oxidizer_feed_phases': {
                    'status': 'NOT_EVALUATED', 'reason_code': kod,
                    'reason': OXIDIZER_FEED_PHASES_REASONS[kod]}}

    if not _blowdown_delivery_applies(tb) or burn_time_s is None:
        return _bos('feed_not_self_pressurised')
    env = tb.get('oxidizer_inventory') or {}
    t, m_l, rho = (env.get(k) for k in (
        'liquid_mass_time_s', 'liquid_mass_kg', 'liquid_density_kg_m3'))
    slosh = slosh if isinstance(slosh, dict) else {}
    d, l_es = slosh.get('tank_diameter_m'), slosh.get('tank_length_m')
    if (not t or not m_l or not rho or None in rho or not d or not l_es
            or not len(t) == len(m_l) == len(rho)):
        return _bos('tank_series_missing')
    from hrma.analysis.nitrous_feed_coupling import gas_pull_through_height_m
    from hrma.analysis.tank_blowdown import N2OSaturation
    doyma = N2OSaturation()
    try:
        # Tankın eşdeğer boyu: V/(πR²); başlıklı tankta yayımlanan iç boy
        # başlıkları da saydığı için hacimden geri kurulur.
        l_es = float(slosh['tank_volume_m3']) / (np.pi * (0.5 * d) ** 2)
        duzey = _liquid_level_m(slosh.get('head_type'), float(d), l_es,
                                [a / b for a, b in zip(m_l, rho)])
        T = np.interp(t, tb['time_s'], tb['tank_temperature_K'])
        debi = np.interp(t, tb['time_s'], tb['mdot_ox_kg_s'])
        kritik = [gas_pull_through_height_m(q / r, r, float(doyma.rho_v(x)),
                                            g0)
                  for q, r, x in zip(debi, rho, T)]
    except (KeyError, TypeError, ValueError, ArithmeticError):
        return _bos('tank_series_missing')
    toplam = float(burn_time_s)
    fark = [a - b for a, b in zip(duzey, kritik)]
    i = next((k for k, x in enumerate(fark) if x <= 0.0), None)
    if i is None:       # yanma, düzey kritik yüksekliğe inmeden bitti
        t_sivi, w, j = toplam, 1.0, len(t) - 1
    elif i == 0:        # ateşlemede bile düzey kritik yüksekliğin altında
        t_sivi, w, j = 0.0, 0.0, 1
    else:
        j = i
        w = fark[i - 1] / (fark[i - 1] - fark[i])
        t_sivi = min(float(t[i - 1] + w * (t[i] - t[i - 1])), toplam)

    def ara(x):
        return float(x[j - 1] + w * (x[j] - x[j - 1])) if j else float(x[0])
    return {
        'liquid_feed_time_s': t_sivi,
        'gas_tail_time_s': toplam - t_sivi,
        'oxidizer_feed_phases': {
            'status': 'modelled',
            'liquid_feed_time_s': t_sivi,
            'gas_tail_time_s': toplam - t_sivi,
            'total_burn_time_s': toplam,
            'gas_reaches_outlet': i is not None,
            'pull_through_height_m': ara(kritik),
            'liquid_level_m': ara(duzey),
            'liquid_left_kg': ara(m_l),
            'tank_bottom': slosh.get('head_type') or 'flat',
            'acceleration_m_s2': float(g0),
            'basis': OXIDIZER_FEED_PHASES_BASIS,
        }}


def _apply_blowdown_delivery(self, basic_results):
    """Kalem 1 kararı (ana model, 4 Kas; bağımsız danışmanla teyitli).

    ÖLÇÜLDÜ (taban 700a67586, d24 AYRIŞAN_YUK parafin O/F 2,0): uçuş
    (``flight_vehicle.motor_flight_thrust``, UÇUŞ-2 kuralı) boşalma eğrisini
    uçuruyor ve 150,218 s Isp ile entegre ediyordu; motor ise sabit
    oksitleyici debili tasarım eğrisinin bütçesinden 152,861 s
    ``isp_delivered_avg_s`` ve 9 830,66 N·s ``total_impulse`` yayımlıyordu
    (uçan 8 842,85 N·s). Aynı büyüklüğe iki sayı.

    Kural: boşalma çözümü modellenmişse (``tank_blowdown.status ==
    'modelled'``, ``feed_mode == 'blowdown'``) motorun yayımladığı TESLİM
    büyüklükleri — toplam impuls, ortalama teslim Isp, harcanan itici,
    yanma süresi — O çözümden gelir; uçuşun uçurduğu sayıyla birebir
    aynıdır. Sabit oksitleyici debili bütçe silinmez, adıyla ve farkın
    nedeniyle ``constant_oxidizer_flow_budget`` içinde durur. Regüle /
    kullanıcı tank basıncı / N₂O dışı kipte hiçbir alan değişmez
    (bit-aynı); yalnız ``delivered_source`` eklenir.

    Tasarım noktası kümesi (thrust, isp, mdot_total, c_star, cf) ve kütle
    bütçesi (yüklenen ``oxidizer_mass``, ``fuel_mass``,
    ``propellant_mass_total``) DEĞİŞMEZ: ilki ateşleme anının çözümüdür
    (boşalma serisinin t = 0 değeri), ikincisi donanımdır.
    """
    tb = basic_results.get('tank_blowdown')
    if not _blowdown_delivery_applies(tb):
        basic_results['delivered_source'] = DELIVERY_SOURCE_REGULATED
        # V306/UÇUŞ-KÜTLE (ana model iletisi 9 Kas): yürüyüşsüz uq_mode
        # örneği teslim büyüklüğü yayımlamaz ama KÜTLE BÜTÇESİ donanımdır;
        # tank envanteri blokta varsa (yalnız o kip) aynı kural uygulanır.
        _yuklu_oksitleyici_envanteri(
            basic_results, tb,
            float(basic_results.get('oxidizer_mass') or 0.0))
        if ('oxidizer_ullage_vapour_kg' in basic_results
                and isinstance(basic_results.get('oxidizer_mass_basis'), str)):
            basic_results['oxidizer_mass_basis'] += (
                ' The loaded oxidizer also holds the ullage vapour at '
                'ignition (oxidizer_mass_inventory_basis).')
        return
    g0 = self.g0
    regule = {
        'total_impulse_Ns': basic_results.get('total_impulse_delivered_Ns'),
        'isp_delivered_avg_s': basic_results.get('isp_delivered_avg_s'),
        'burn_time_s': basic_results.get('burn_time'),
        'propellant_consumed_kg': basic_results.get(
            'propellant_mass_consumed_kg'),
        'oxidizer_consumed_kg': basic_results.get(
            'oxidizer_mass_consumed_kg'),
        'basis': CONSTANT_OXIDIZER_FLOW_BUDGET_BASIS,
    }
    impuls = float(tb['total_impulse_Ns'])
    m_harc = float(tb['propellant_consumed_kg'])
    m_ox_harc = float(tb.get('oxidizer_consumed_kg') or 0.0)
    t_yanma = float(tb['burn_duration_s'])
    # I / (m · g0): yörünge çözücüsünün türetimiyle AYNI işlem sırası.
    isp_ort = impuls / (m_harc * g0)
    isp_tasarim = float(getattr(self, 'Isp', float('nan')))
    # Tek itki eğrisi (UÇUŞ-2 kuralı): motorun yayımladığı teslim eğrisi
    # uçuşun uçurduğu boşalma eğrisidir; ∫F dt = total_impulse (aynı dizi,
    # aynı yamuk). Regüle tasarım eğrisi sabit debili bütçede adıyla durur.
    if isinstance(basic_results.get('thrust_curve'), dict):
        regule['thrust_curve'] = basic_results['thrust_curve']
    _zaman = list(tb['time_s'])
    _debi = [float(a) + float(b) for a, b in zip(tb['mdot_ox_kg_s'],
                                                 tb['mdot_fuel_kg_s'])]
    basic_results['thrust_curve'] = {
        'time': _zaman,
        'thrust': list(tb['thrust_N']),
        'pressure': list(tb['chamber_pressure_bar']),
        'mass_flow': _debi,
        # Ekranda SRV ile basılır: metin i18n_charts.js'te EN/TR (tam eşleşme).
        'basis': BLOWDOWN_THRUST_CURVE_BASIS,
        # Seyreltme yok (en çok 1,6·200 + 2 nokta < tavan): yayımlanan dizi
        # çözücünün adımları + t = 0 ve yanma sonu noktalarıdır.
        'sampling': {
            'points_published': len(_zaman),
            'points_computed': len(_zaman),
            'decimated': False,
            'solver_time_step_s': (2.0 * float(_zaman[1])
                                   if len(_zaman) > 1 else None),
            'max_points': None,
            'cap_exceeded': False,
        },
    }
    if isinstance(basic_results.get('port_history'), dict) and isinstance(
            tb.get('port_diameter_m'), list):
        regule['port_history'] = basic_results['port_history']
        basic_results['port_history'] = {
            'time': list(_zaman),
            'port_diameter': list(tb['port_diameter_m']),
        }
        if tb.get('port_web_mm'):
            basic_results['port_history']['web_mm'] = {
                ad: list(w) for ad, w in tb['port_web_mm'].items()}
    # V306/HİBRİT-ÇAPRAZ-2 (kalem 1): O/F, c* ve Isp serileri de teslim
    # eğrisinin zaman ekseninde (``_blowdown_of_shift_performance`` künyesi).
    # Regüle seri sabit debili bütçede adıyla durur.
    _ofp_bd = _blowdown_of_shift_performance(
        self, tb, _zaman, _debi, basic_results['thrust_curve']['sampling'],
        basic_results.get('of_shift'))
    if (_ofp_bd is not None
            and isinstance(basic_results.get('of_shift_performance'), dict)):
        regule['of_shift_performance'] = basic_results['of_shift_performance']
        basic_results['of_shift_performance'] = _ofp_bd
        _ofs = basic_results.get('of_shift')
        if isinstance(_ofs, dict) and 'series_location' in _ofs:
            _ofs['series_location'] = OF_SHIFT_SERIES_LOCATION_BLOWDOWN
    basic_results['constant_oxidizer_flow_budget'] = regule
    basic_results['delivered_source'] = DELIVERY_SOURCE_BLOWDOWN
    basic_results['total_impulse'] = impuls
    basic_results['total_impulse_delivered_Ns'] = impuls
    basic_results['isp_delivered_avg_s'] = isp_ort
    basic_results['isp_design_point_delta_pct'] = (
        (isp_tasarim / isp_ort - 1.0) * 100.0
        if np.isfinite(isp_tasarim) and isp_ort > 0 else None)
    basic_results['burn_time'] = t_yanma
    basic_results['burn_time_effective_s'] = t_yanma
    basic_results['burn_time_clipped'] = False
    basic_results['propellant_mass_consumed_kg'] = m_harc
    basic_results['oxidizer_mass_consumed_kg'] = m_ox_harc
    basic_results['fuel_mass_consumed_kg'] = tb.get('fuel_consumed_kg')
    # Teslim eğrisi yakıtın tamamını yakmayabilir (sıvı N2O önce biter):
    # kalan, yüklenen eksi yanandır; boyutlandırmanın artık etinden (tek
    # portta 0) okunursa eksik görünür.
    _yanan = basic_results['fuel_mass_consumed_kg']
    _yuklu = basic_results.get('fuel_mass_loaded')
    if _yanan is not None and _yuklu:
        _kalan = max(0.0, float(_yuklu) - float(_yanan))
        for _kap in (basic_results, basic_results.get('grain_design')):
            if isinstance(_kap, dict) and 'fuel_mass_residual_kg' in _kap:
                _kap['fuel_mass_residual_kg'] = _kalan
                _kap['fuel_sliver_fraction'] = _kalan / float(_yuklu)
    ox_yuklu = float(basic_results.get('oxidizer_mass') or 0.0)
    # V306/HİBRİT-KÜTLE kalem 4 kuralı: tek yerde (_yuklu_oksitleyici_envanteri).
    ox_yuklu = _yuklu_oksitleyici_envanteri(basic_results, tb, ox_yuklu)
    basic_results['oxidizer_mass_residual_kg'] = max(0.0, ox_yuklu - m_ox_harc)
    _kaynak = (
        'DELIVERED quantities come from the N2O self-pressurised tank '
        'blowdown solution of this run (tank_blowdown; the same curve the '
        'flight is integrated with): ')
    basic_results['total_impulse_basis'] = (
        'total_impulse is the DELIVERED impulse of this run in EVERY case: '
        'it is always the same number as total_impulse_delivered_Ns. '
        + _kaynak + 'total_impulse = total_impulse_delivered_Ns = '
        'tank_blowdown.total_impulse_Ns. total_impulse_requested_Ns carries '
        'the design intent; constant_oxidizer_flow_budget carries the '
        'regulated-feed budget of the same design for comparison.')
    basic_results['burn_time_basis'] = (
        _kaynak + 'burn_time = tank_blowdown.burn_duration_s (the march ends '
        + ('when the fuel web has burned through'
           if tb.get('end_event') == 'web_exhausted' else
           'when the liquid N2O runs out')
        + ', end_event in tank_blowdown); '
        'burn_time_requested_s is the requested design burn.')
    basic_results['isp_delivered_avg_basis'] = (
        _kaynak + 'isp_delivered_avg_s = total_impulse_delivered_Ns / '
        '(propellant_mass_consumed_kg * g0) with the BIPM standard gravity; '
        'the identity I = Isp * m * g0 closes exactly on these three '
        'fields. It is not a time average of the instantaneous Isp. The '
        'headline isp is the design-point instant (CF * c_star / g0), i.e. '
        'the t = 0 state of the blowdown curve; isp_design_point_delta_pct '
        'reports the gap.')
    basic_results['oxidizer_mass_basis'] = (
        ('oxidizer_mass is the LOADED N2O of the tank: liquid (m_ox = '
         'mdot_ox x burn_time_requested_s, the tank is sized from it) + '
         'ullage vapour at ignition (oxidizer_mass_inventory_basis); '
         if 'oxidizer_ullage_vapour_kg' in basic_results else
         'oxidizer_mass is the LOADED mass of liquid N2O (m_ox = mdot_ox x '
         'burn_time_requested_s, the tank is sized from it); ')
        + 'oxidizer_mass_consumed_kg is what the blowdown burn takes out of '
        'the tank and oxidizer_mass_residual_kg = loaded - consumed flies as '
        'dead weight (tank_blowdown.oxidizer_inventory reconciles it with '
        'the tank model, ullage vapour included).')
    ds = basic_results.get('design_summary')
    perf = ds.get('performance') if isinstance(ds, dict) else None
    if isinstance(perf, dict):
        for anahtar, deger in (
                ('burn_time_s', t_yanma), ('total_impulse_Ns', impuls),
                ('burn_time_effective_s', t_yanma),
                ('burn_time_clipped', False),
                ('total_impulse_delivered_Ns', impuls),
                ('burn_time_basis', basic_results['burn_time_basis']),
                ('total_impulse_basis', basic_results['total_impulse_basis'])):
            perf[anahtar] = deger
        perf['delivered_source'] = DELIVERY_SOURCE_BLOWDOWN



#: Çözücü dönüşünde adım başına bir değer taşıyan seriler (zaman ekseniyle
#: hizalı). ``publish_blowdown_solution`` bunları yayımlanan eksene taşır.
BLOWDOWN_STEP_SERIES = (
    'time', 'chamber_pressure', 'thrust', 'mdot_ox', 'mdot_fuel', 'of_ratio',
    'port_diameter', 'throat_diameter', 'tank_pressure', 'tank_temperature',
    'tank_phase')


def publish_blowdown_solution(sol, dt, tank_mass_initial_kg,
                              tank_mass_final_kg):
    """Boşalma çözümünü ``/api/transient-analysis`` için yayımlar.

    "Tank Boşalması" bloğu (``_tank_blowdown_block``) ile Zaman Çözümlü
    paneli AYNI çözücüyü AYNI adımla koşar; iki panel aynı sayıyı vermek
    için aynı yayımlama kuralını (``blowdown_published_series``) kullanır:
    seri t = 0'dan başlar, impuls yayımlanan eğrinin yamuk integralidir.
    Dönüş yeni bir sözlüktür; ``sol`` değiştirilmez.
    """
    yayin = blowdown_published_series(sol, dt, tank_mass_initial_kg,
                                      tank_mass_final_kg)
    kaynak = yayin['source_index']
    n = len(sol['time'])
    out = dict(sol)
    for ad in BLOWDOWN_STEP_SERIES:
        dizi = sol.get(ad)
        if dizi is None or len(dizi) != n:
            continue
        if ad == 'tank_phase':
            out[ad] = [str(dizi[j]) for j in kaynak]
        else:
            out[ad] = np.asarray([float(dizi[j]) for j in kaynak], dtype=float)
    if sol.get('port_web_m'):       # port düzeni: her portun yanan kalınlığı
        out['port_web_m'] = {ad: [float(w[j]) for j in kaynak]
                             for ad, w in sol['port_web_m'].items()}
    out['time'] = np.asarray(yayin['time_s'], dtype=float)
    impuls = float(_trapezoid(out['thrust'], out['time']))
    t_son = float(out['time'][-1])
    out['total_impulse'] = impuls
    out['burn_duration'] = t_son
    out['average_thrust'] = impuls / t_son if t_son > 0 else 0.0
    if (sol.get('end_event') == 'oxidizer_depleted'
            and sol.get('vapor_onset_s') is not None):
        out['vapor_onset_s'] = t_son
    artik_i = sol.get('residual_impulse_at_cutoff_rate_Ns')
    out['residual_impulse_fraction_at_cutoff_rate'] = (
        float(artik_i) / impuls if artik_i is not None and impuls > 0
        else None)
    out['last_step_fraction'] = yayin['last_step_fraction']
    return out


# ---------------------------------------------------------------------------
# V310 / HİBRİT DONANIM (23 Ara 2026) — kapak cıvatası, oksitleyici hattı su
# koçu, ateşleyici. Üçü de 3.0.7'de "NOT_MODELLED" beyanıydı; girdisi
# gelince ortak modüllerle hesaplanır, gelmeyince beyan aynen kalır. Hiçbiri
# itkiye, Isp'ye ya da geometriye geri beslenmez. Kanıt:
# ``docs/scofield/raw/OH/V310/hibrit-plaka/``.
# ---------------------------------------------------------------------------
#: Metin girdileri. Cıvata adları katı ve sıvı motorunkilerdir.
HYBRID_HARDWARE_TEXT_FIELDS = ('injector_material', 'plate_thickness_source',
                               'closure_bolt_size', 'closure_bolt_class')
#: Ateşleme penceresi kabul bandı [s]: yazım hatası kapısı (ms ile s
#: karışması), tasarım sınırı değildir. Tasarım hükmü sert başlangıçtan gelir.
IGNITION_WINDOW_RANGE_S = (1.0e-3, 10.0)
#: Yayımlanan basınç geçmişinin en çok nokta sayısı.
HAMMER_HISTORY_POINTS = 121


def hybrid_hardware_bands():
    """Sayısal donanım girdilerinin bantları (hat ve vana: sıvı motorunki)."""
    from hrma.engines.liquid_rocket_engine import LIQUID_INPUT_BANDS as b
    return {'feed_line_wall_thickness_mm': b['feed_line_wall_thickness'][:2],
            'valve_closure_time_ms': b['valve_closure_time_ms'][:2],
            'ignition_window_s': IGNITION_WINDOW_RANGE_S}


def _module_refusal(exc, basis):
    """Parça modülünün adlı reddi -> yanıt bloğu (sayı yok)."""
    return {'status': 'NOT_MODELLED', '_basis': basis,
            'reason': getattr(exc, 'reason', None) or str(exc),
            'reason_code': getattr(exc, 'code', type(exc).__name__),
            'required_inputs': list(getattr(exc, 'fields', ()) or ())}


def hybrid_closure_flange_joint(results, count, size, property_class):
    """Baş flanşının cıvata birleşimi, istenen sayıyla (``part_flange_joint``).

    Yük, çizilen motordakinin aynısıdır: enjektör kubbesi flanşla kapanır ve
    birleşimi oda değil MANİFOLD basıncı açar (conta O-ring yuvasının dışında,
    flanş katsayısıyla). İki soruya cevap verir: beyan edilen boy ve sınıf bu
    sayıyla yeter mi (``as_declared``), yetmiyorsa bu sayıyla yeten en küçük
    standart cıvata hangisi (``smallest_that_passes``).
    """
    basis = ('head flange joint of the drawn motor '
             '(hrma/analysis/part_flange_joint.py): NASA SP-125 sec. 9.4 '
             'flange ring, Shigley Ch. 8 bolts, NASA-STD-5020A preload '
             'scatter. The injector dome is closed by this joint, so the '
             'separating pressure is the manifold pressure, acting on the '
             'outer diameter of the O-ring groove')
    from hrma.analysis import (part_flange_joint as pf, part_manifold as pm,
                               part_retention as pr)
    from hrma.data import fastener_tables as ft
    try:
        kubbe = pm.size_parts(results, 'hybrid')
        b = pr.design_basis(results, 'hybrid', {'parts': kubbe['parts']})
    except (ValueError, KeyError, TypeError, ZeroDivisionError) as exc:
        return dict(_module_refusal(exc, basis), joint_ok=None)
    if b['missing']:
        return {'status': 'not_evaluated', '_basis': basis, 'joint_ok': None,
                'reason': 'the head flange joint cannot be sized; missing: '
                          + '; '.join(b['missing']),
                'required_inputs': list(b['missing'])}
    es = pf._context_mate(b, 'hybrid')
    # Sürekli basınç da eşten: ikincil sınır onunla (``part_flange_joint``);
    # yokken ekrandaki öneri çizilen flanştan 2 mm kalın çıkıyordu.
    b.update(mate_shell=es.get('shell'), p_mpa=es.get('p_mpa') or b['p_mpa'],
             p_sustained_mpa=es.get('p_sustained_mpa'))
    kimlik = pf.JOINTS[('hybrid', 'fwd')]
    alan = ('designation', 'target_safety_factor', 'design_pressure_bar',
            'seal_diameter_mm', 'separating_force_n',
            'bolt_load_with_prying_n', 'preload_n', 'tightening_torque_nm',
            'bolt_safety_factors', 'bolt_limits', 'structural_safety_factors',
            'bolt_circle_diameter_mm', 'flange_outer_diameter_mm', 'grip_mm',
            'ok')

    # Çizilen birleşimin (``size_full_motor``) seçenekleri: aynı kaldıraç
    # modeli ve aynı boy seçimi; ekrandaki öneri çizilen flanştır.
    ortak = {'context_mate': es, 'prying_model': 'ring_compatibility',
             'selection': pf.JOINT_SELECTION['hybrid']}

    def dene(boy, sinif):
        d = pf.design_joint(b, 'fwd', es['mate'], dict(
            ortak, count=count, size=boy, property_class=sinif))
        if not d['feasible']:
            return {'ok': False, 'size': boy, 'property_class': sinif,
                    'reason': '; '.join(q['rejected'] for q in d['tried']
                                        if q.get('rejected')) or d['reason']}
        k = pf._check_block(b, d, kimlik)
        out = {a: k.get(a) for a in alan}
        out.update(pitch_mm=d['pitch_mm'], pitch_min_mm=d['pitch_min_mm'],
                   pitch_max_mm=d['pitch_max_mm'],
                   flange_thickness_mm=d['flange']['thickness_mm'])
        if not k['ok']:
            sf, lim = k['bolt_safety_factors'] or {}, k['bolt_limits'] or {}
            neden = [f'{a} {sf[a]:.3g} < {lim[a]:.3g}' for a in sf
                     if sf[a] is not None and sf[a] < lim[a]]
            if not sf:
                neden.append('no preload is left after washer bearing')
            if not d['pitch_ok']:
                neden.append(f"bolt pitch {d['pitch_mm']:.4g} mm outside "
                             f"{d['pitch_min_mm']:.4g}-"
                             f"{d['pitch_max_mm']:.4g} mm")
            out['reason'] = '; '.join(neden) or (
                'a structural safety factor of the joint is below target')
        return out
    beyan = dene(size, property_class)
    yeten = None
    for boy in ft.BOLT_SIZES:
        for sinif in pf.BOLT_CLASS_LADDER:
            k = dene(boy, sinif)
            if k['ok']:
                yeten = dict(k, size=boy, property_class=sinif)
                break
        if yeten:
            break
    serbest = pf.design_joint(b, 'fwd', es['mate'], ortak)
    out = {'status': 'ok', '_basis': basis, 'mate': es['mate'],
           'joint_ok': bool(beyan['ok']), 'as_declared': beyan,
           'smallest_that_passes': yeten,
           'unconstrained_design': (
               pf._check_block(b, serbest, kimlik)['designation']
               if serbest['feasible'] else None)}
    if yeten is None:
        out['reason'] = (f'no ISO metric bolt M4-M24 up to class 12.9 '
                         f'satisfies this joint with {count} bolts')
    return out


def _history_points(t, p, n=HAMMER_HISTORY_POINTS):
    """Geçmişi seyrelt; tepe ve dip noktaları her zaman kalır."""
    i = np.unique(np.concatenate((
        np.linspace(0, len(t) - 1, n - 2).round().astype(int),
        [int(np.argmax(p)), int(np.argmin(p))])))
    return i


#: ``WaterHammerAnalyzer``in vanası tanımsız hatta kurduğu iki cümlenin başı ve
#: hibritteki karşılıkları (vana ve enjektör düşümü motorda bilinir).
HAMMER_FULL_RISE_ASKS = 'The closure is slower than 2L/a but the valve is not'
HAMMER_FULL_RISE_KEPT = (
    'The valve closes slower than 2L/a, but the full Joukowsky rise is kept as '
    'the upper bound: the reduction for slow closure needs the injector to '
    'follow the orifice law, which is not shown for an oxidizer that boils in '
    'the injector. The pressure history below uses the valve and injector '
    'drops of this motor.')
HAMMER_NO_TIME_ASKS = 'No closure time can be recommended without the valve'
HAMMER_NO_TIME = (
    'No closure time is recommended, because the full Joukowsky rise is kept '
    'as the upper bound for every closure time. Raise the pipe rating to the '
    'full Joukowsky peak.')


def hybrid_line_hammer(engine, results, line):
    """Oksitleyici hattı, vana su koçu: kapalı form + karakteristikler, güvenli
    hüküm.

    * ``WaterHammerAnalyzer`` (Joukowsky / Michaud, kolon ayrılması, boru
      basınç sınıfı) sıvı motorla aynı çağrıdır; yoğunluk ve buhar basıncı bu
      motorun tank hâlinden gelir. Doymuş N2O'da buhar basıncı tank
      basıncının kendisidir: aşağı salınım sıvı sütununu her zaman koparır ve
      hüküm birleşme tepesiyle (Joukowsky'nin iki katı) verilir.
    * Vana süresi girildiyse ``water_hammer_moc`` orifis yasalı vanayla
      (tam açık K = ``FEED_K_MAIN_VALVE``) ve arkasındaki enjektör direnciyle
      zaman geçmişini çözer. Michaud indirgemesi bu yasada üst sınır
      değildir; MOC artışı onu bant dışında aşarsa hüküm ani kapanmanın
      (tam Joukowsky) hükmüdür.
    """
    from hrma.analysis import water_hammer as wh, water_hammer_moc as moc
    from hrma.engines.liquid_rocket_engine import (FEED_FLUID_PROPERTY_KEY,
                                                   FEED_K_MAIN_VALVE)
    basis = ('Joukowsky/Allievi water hammer with the Michaud slow-closure '
             'reduction, column-separation check and pipe rating '
             '(hrma/analysis/water_hammer.py), and the method-of-'
             'characteristics history of the same line '
             '(hrma/analysis/water_hammer_moc.py). Line geometry: user '
             'input; flow, density and pressures: this design')
    ad = str(engine.oxidizer_type or '').lower()
    # Sıvı motorun ad eşlemesi N2O'yu taşımaz; tablo anahtarı adın kendisi.
    anahtar = FEED_FLUID_PROPERTY_KEY.get(ad) or (
        ad if ad in wh.FLUID_PROPERTIES else None)
    enj = results.get('injector_design') or {}
    p1, dp = enj.get('feed_pressure_bar'), \
        enj.get('injection_pressure_drop_bar')
    if getattr(engine, 'oxidizer_phase', None) == 'gas' or anahtar is None \
            or p1 is None or dp is None:
        return {'status': 'NOT_MODELLED', '_basis': basis,
                'reason': ('the oxidizer is fed as a gas: liquid-column '
                           'water hammer does not apply'
                           if getattr(engine, 'oxidizer_phase', None) == 'gas'
                           else f"oxidizer '{ad}' is not in the water-hammer "
                           'fluid table' if anahtar is None else
                           'the injector circuit published no feed pressure '
                           'on this run'),
                'required_inputs': [] if anahtar else ['oxidizer_type']}
    kayit = wh.FLUID_PROPERTIES[anahtar]
    rho = float(engine._inj_rho_ox)
    d_mm, L = line['feed_line_inner_diameter_mm'], line['feed_line_length_m']
    A = np.pi / 4.0 * (d_mm * 1e-3) ** 2
    v = float(engine.mdot_ox) / (rho * A)
    p_v, p_v_kaynak = kayit.get('vapor_pressure_Pa'), \
        'fluid table of water_hammer'
    if anahtar == 'n2o':
        from hrma.engines.injector_design import n2o_vapor_pressure_bar
        T = (engine.tank_temperature if engine.tank_temperature is not None
             else TANK_TEMPERATURE_DEFAULT_K)
        p_v = float(n2o_vapor_pressure_bar(T)) * PA_PER_BAR
        p_v_kaynak = f'N2O saturation pressure at the tank ({float(T):g} K)'
    ortak = dict(fluid=anahtar, line_length_m=L, line_id_mm=d_mm,
                 wall_thickness_mm=line['feed_line_wall_thickness_mm'],
                 working_pressure_bar=float(p1), flow_velocity_m_s=v,
                 density_kg_m3=rho, vapor_pressure_Pa=p_v,
                 working_pressure_reference='absolute')
    t_ms = engine._hardware('valve_closure_time_ms')
    try:
        cozum = wh.WaterHammerAnalyzer()
        ani = cozum.analyze(**ortak)
        yavas = ani if t_ms is None else cozum.analyze(
            valve_closure_time_ms=t_ms, **ortak)
    except ValueError as exc:
        return _module_refusal(exc, basis)
    secilen, neden = yavas, (
        'no valve closure time was given, so the closure is taken as '
        'instantaneous (full Joukowsky rise, upper bound)'
        if t_ms is None else 'closed-form result for the given closure time')
    gecmis = {'status': 'not_evaluated', 'reason': 'the pressure history '
              'needs the valve closure time',
              'required_inputs': ['valve_closure_time_ms']}
    if t_ms is not None:
        dp_v = FEED_K_MAIN_VALVE * 0.5 * rho * v * v
        try:
            girdi = dict(
                length_m=L, diameter_m=d_mm * 1e-3, density_kg_m3=rho,
                wave_speed_m_s=ani['wave_speed_m_s'], friction_factor=0.0,
                initial_velocity_m_s=v,
                upstream_pressure_Pa=float(p1) * PA_PER_BAR,
                valve_pressure_drop_Pa=dp_v,
                series_pressure_drop_Pa=float(dp) * PA_PER_BAR,
                closure_law='linear', closure_time_s=t_ms * 1e-3)
            h = moc.solve_reservoir_pipe_valve(**girdi)
            kaba = moc.solve_reservoir_pipe_valve(
                reaches=h['reaches'] // 2, **girdi)
        except ValueError as exc:
            gecmis = {'status': 'not_evaluated', 'reason': str(exc)}
            h = None
        if h is not None:
            p = h['p_valve_Pa']
            artis = float(p.max() - p[0])
            kapali = yavas['applied_pressure_rise_Pa']
            oran = artis / kapali
            i = _history_points(h['t_s'], p)
            gecmis = {
                'status': 'ok', 'pressure_rise_bar': artis / PA_PER_BAR,
                'rise_over_closed_form': oran,
                'closed_form_is_upper_bound': bool(
                    oran <= 1.0 + moc.CLOSED_FORM_BAND),
                'grid_change': float(abs(
                    (kaba['p_valve_Pa'].max() - kaba['p_valve_Pa'][0])
                    / artis - 1.0)) if artis > 0.0 else 0.0,
                't_s': h['t_s'][i].tolist(),
                'p_valve_bar': (p[i] / PA_PER_BAR).tolist(),
                'valve_pressure_drop_bar': dp_v / PA_PER_BAR,
                'closure_law': 'linear opening, orifice-law valve',
                '_basis': (
                    'method of characteristics, frictionless line (no '
                    'damping: conservative), fully open valve loss K = '
                    f'{FEED_K_MAIN_VALVE:g} and the injector pressure drop '
                    'behind it. Liquid only: vapour cavities are not '
                    'simulated, so the low-pressure part of the history is '
                    'not physical below the vapour pressure')}
            if oran > 1.0 + moc.CLOSED_FORM_BAND:
                secilen, neden = ani, (
                    f'the characteristics solution rises {oran:.3g} times '
                    'the closed-form slow-closure value, so that value is '
                    'not an upper bound for this valve; the verdict uses the '
                    'instantaneous (full Joukowsky) result')
    artis_bar = max(secilen['applied_pressure_rise_bar'],
                    gecmis.get('pressure_rise_bar') or 0.0)
    boru = secilen['pipe']

    def motorun_cumlesi(metin):
        """Çözümleyicinin "vana ve düşümü verin" sözü: bu motorda ikisi de
        bilinir (``pressure_history`` onları kullanır); indirgeme bilerek
        uygulanmaz. Sayı değişmez (E8 karar 3)."""
        metin = dogru_sicaklik(metin)
        for bas, cumle in ((HAMMER_FULL_RISE_ASKS, HAMMER_FULL_RISE_KEPT),
                           (HAMMER_NO_TIME_ASKS, HAMMER_NO_TIME)):
            if metin.startswith(bas):
                return cumle + (metin.split('peak.', 1)[1]
                                if bas == HAMMER_NO_TIME_ASKS else '')
        return metin

    def dogru_sicaklik(metin):
        # Çözümleyici buhar basıncının yanına akışkan tablosunun sıcaklığını
        # yazar; burada verilen basınç tank sıcaklığındadır.
        return metin if anahtar != 'n2o' else str(metin).replace(
            f" at {kayit.get('vapor_pressure_ref_K')} K", f' at {T:g} K')
    hat = {
        'status': 'ok', 'fluid': anahtar, 'verdict': secilen['status'],
        'verdict_basis': neden,
        'pressure_rise_bar': artis_bar,
        'design_peak_pressure_bar': max(
            secilen['design_peak_pressure_bar'], float(p1) + artis_bar),
        'working_pressure_bar': float(p1),
        'flow_velocity_m_s': v, 'wave_speed_m_s': ani['wave_speed_m_s'],
        'critical_closure_time_ms': ani['critical_closure_time_ms'],
        'joukowsky_pressure_rise_bar': ani['joukowsky_pressure_rise_bar'],
        'closed_form_pressure_rise_bar': yavas['applied_pressure_rise_bar'],
        'closed_form_verdict': yavas['status'],
        'instantaneous_verdict': ani['status'],
        'valve_closure_time_ms': t_ms,
        'recommended_closure_time_ms': secilen['recommended_closure_time_ms'],
        'column_separation': secilen['column_separation'],
        'vapor_pressure_bar': None if p_v is None else p_v / PA_PER_BAR,
        'vapor_pressure_source': p_v_kaynak,
        'pipe_material': boru['material'],
        'pipe_material_source': 'DECLARED DEFAULT (no line material input)',
        'pipe_mawp_bar': boru['mawp_effective_bar'],
        'pipe_yield_pressure_bar': boru['hoop_yield_pressure_bar'],
        'density_kg_m3': rho,
        'bulk_modulus_confidence': kayit.get('confidence'),
        'recommendation': motorun_cumlesi(secilen['recommendation']),
        'pressure_history': gecmis,
        'warnings': [motorun_cumlesi(u) for u in secilen['warnings']]}
    return {'status': 'modelled', '_basis': basis,
            'inputs': dict(line, valve_closure_time_ms=t_ms),
            'oxidizer_line': hat}


def hybrid_pyrotechnic_igniter(engine, results, window_s):
    """Piroteknik ateşleyici ve ateşleme penceresi.

    Şarj, sepet ve tapa ``part_igniter``inkidir (SP-8051 serbest hacim
    ölçütü); tapa plakanın ortasındadır ve dişi plakadaki deliktir
    (``part_injector_plate.igniter_hole``). Pencere hükmü
    (``igniter_sizing.safe_ignition_window_s``): gecikme boyunca biriken
    itici sabit hacimde bir anda yanarsa ulaşılan basınç kamara basıncını
    aşmasın; kamaradaki hava da ısınır ve paydan düşülür. Ateşleme enerjisi
    yakıtın tutuşma sıcaklığını ister; kayıtta yoktur, alan boştur.
    """
    from hrma.analysis import (igniter_sizing as ign, part_igniter as pg,
                               part_injector_plate as pp)
    from hrma.analysis.part_manifold import (ROOM_TEMPERATURE_K, Body,
                                             Missing)
    basis = ('pyrotechnic igniter on the injector plate axis: charge from '
             'the free-volume criterion (NASA SP-8051 p. 60), perforated '
             'basket and threaded plug (SP-8051 p. 38, 74-76; '
             'hrma/analysis/part_igniter.py); hard-start window from the '
             'constant-volume bound (hrma/analysis/igniter_sizing.py)')
    body = Body(results, 'hybrid')
    t_p = body.num('injector_design.plate_thickness_mm')[0] or 0.0
    try:
        s = pg.charge(body)
        delik = pp.igniter_hole(body, t_p)
    except Missing as exc:
        return _module_refusal(exc, basis)
    pc = float(engine.P_c) * PA_PER_BAR
    V = float(results['chamber_volume_actual_m3'])
    T0 = float(engine.ambient_temperature
               if engine.ambient_temperature is not None
               else ROOM_TEMPERATURE_K)
    ortak = dict(main_mass_flow_kg_s=float(results['mdot_total']),
                 free_volume_m3=V,
                 gas_molecular_weight_g_mol=float(
                     results['molecular_weight']),
                 flame_temperature_K=float(results['chamber_temperature']))
    # Boş kamaradaki hava: tasarım ortamı (vakumda hava yoktur).
    p_a = float(engine.P_a) * PA_PER_BAR
    hava = {} if p_a <= 0.0 else {'chamber_initial_pressure_Pa': p_a,
                                  'chamber_initial_temperature_K': T0}
    pencere = {'requested_window_s': window_s,
               'allowable_pressure_bar': pc / PA_PER_BAR,
               'initial_chamber_pressure_bar': p_a / PA_PER_BAR,
               'initial_chamber_temperature_K': T0,
               'constant_volume_pressure_bar': ign.hard_start_pressure(
                   ignition_delay_s=window_s, **ortak, **hava) / PA_PER_BAR,
               '_basis': ign.HARD_START_SOURCE + ' The accumulated '
               'propellant is the full oxidizer flow plus the fuel that '
               'would burn with it (upper bound: the fuel is solid until '
               'ignition); the air already in the chamber is counted.'}
    uyari = []
    try:
        t_max = ign.safe_ignition_window_s(
            allowable_pressure_Pa=pc
            * ign.HARD_START_PRESSURE_FRACTION_DEFAULT, **ortak, **hava)
        pencere.update(status='ok', max_delay_s=t_max,
                       margin_ratio=t_max / window_s,
                       verdict='within_window' if window_s <= t_max
                       else 'exceeds_window')
        if window_s > t_max:
            uyari.append(
                f'the requested ignition window ({window_s * 1e3:.0f} ms) '
                f'exceeds the hard-start bound ({t_max * 1e3:.0f} ms): '
                'shorten it, or fire the igniter before the main oxidizer '
                'valve opens')
    except ign.HardStartAllowanceExceeded as exc:
        pencere.update(status='ok', max_delay_s=None, margin_ratio=None,
                       verdict='no_safe_window', reason=str(exc))
        uyari.append(str(exc))
    k = delik['design']
    tapa = {'mount': delik['mount'],
            'hole_diameter_mm': delik['diameter_mm']}
    if k is None:
        tapa.update(status='not_evaluated', reason=delik['reason'],
                    required_inputs=['igniter_flange_bolt_count'])
    else:
        tapa.update(
            status='ok', thread=f"M{k['thread_mm']:g}x"
                                f'{pg.ISO_261_PITCH_MM:g}',
            basket_outer_diameter_mm=k['basket_od_mm'],
            basket_length_mm=k['basket_length_mm'],
            basket_wall_mm=k['basket_wall_mm'],
            basket_safety_factor=k['basket_sf'],
            head_diameter_mm=k['head_diameter_mm'],
            head_height_mm=k['head_height_mm'],
            plug_thickness_required_mm=k['plug_required_mm'],
            target_safety_factor=k['sf_target'],
            material=k['material']['key'],
            strength_temperature_K=k['temperature_K'])
    return {
        'status': 'modelled', '_basis': basis,
        'igniter_type': 'pyrotechnic',
        'location': 'injector_plate_axis',
        'charge': {
            'mass_g': s['mass_g'], 'volume_cm3': s['volume_mm3'] / 1e3,
            'ignition_pressure_bar': s['pressure_bar'],
            'free_volume_l': s['free_volume_l'],
            'mean_burn_rate_g_s': s['mass_g'] / window_s,
            'basis': 'charge record of the solid engine (same igniter '
                     'charge); mean rate = charge mass over the ignition '
                     'window'},
        'hardware': tapa, 'safe_window': pencere,
        'required_energy_kJ': None,
        'ignition_energy': {
            'status': 'not_evaluated',
            'reason': 'the ignition temperature of the solid fuel is not in '
                      'the fuel record and no value is assumed; the charge '
                      'above meets the pressurisation criterion only',
            'required_inputs': ['propellant_ignition_temperature_K']},
        'inputs': {'ignition_window_s': window_s},
        'available_inputs': {
            'chamber_free_volume_m3': V,
            'main_mass_flow_kg_s': results.get('mdot_total'),
            'chamber_pressure_bar': results.get('chamber_pressure'),
            'main_flame_temperature_K': results.get('chamber_temperature'),
            'main_gas_molecular_weight_g_mol': results.get(
                'molecular_weight')},
        'warnings': uyari}


def narrow_hardware_declarations(results):
    """Hesaplanan donanım bloklarını ``not_modelled`` beyanlarından çıkarır.

    Beyan cümlesi yalnız ilgili blok bu koşuda çözüldüyse değişir."""
    b = results.get('not_modelled')
    if not isinstance(b, dict):
        return
    if (results.get('igniter_sizing') or {}).get('status') == 'modelled':
        b['ignition_startup_transient'] = (
            'NOT_MODELLED: the igniter itself is sized (igniter_sizing), but '
            'there is no start-up ramp; the time-marching burn and the '
            'published thrust_curve start at the design operating point at '
            't=0. Ignition delay, flame spreading over the grain and the '
            'chamber-filling pressurisation transient are absent.')
    if (results.get('feed_water_hammer') or {}).get('status') == 'modelled' \
            and isinstance(b.get('feed_system'), str):
        b['feed_system'] = b['feed_system'].split(
            ' Those two user numbers give')[0] + (
            ' With the wall thickness and valve time that were also given, '
            'the pressure transient of that line is evaluated in '
            'feed_water_hammer; the line is still not routed or sized here.')
