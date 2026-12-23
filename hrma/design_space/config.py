"""Tasarım uzayı sabitleri — TEK tanım yeri (CLAUDE.md kural 11).

Fizik sabiti ve motor eşiği BURADA YOKTUR: onlar motor modüllerinden okunur.
Buradakiler yöntem ayarları ve arama aralıklarıdır; aralıkların dayanağı
yanlarındadır.
"""

from hrma.engines.liquid_rocket_engine import OF_OPTIMUM_SCAN_BAND
from hrma.engines.solid_rocket_engine import SOLID_DESIGN_POINT

from hrma.constants import MOTOR_TYPES as MOTOR_CLASSES  # noqa: E402,F401  tek tanım

#: İtki × süre ⟷ toplam itki tutarlılığı (üçü birden verildiğinde).
REQUIREMENT_CONSISTENCY_REL_TOL = 0.01
#: Teslim edilen toplam itkinin gerekene bağıl sapması (OLCUT.md G1).
IMPULSE_REL_TOL = 0.01
#: Ortalama itki ve yanma süresi toleransı: katı motorun kendi tasarım
#: noktası toleransı (``SOLID_DESIGN_POINT['tolerance']``); yeni sayı değil.
THRUST_TIME_REL_TOL = float(SOLID_DESIGN_POINT['tolerance'])
#: Görevde uçurulan apojenin hedefe göre kabul aralığı (OLCUT.md G4).
APOGEE_REL_BAND = (0.0, 0.03)
#: Boyutlandırma döngüsünün nişan aldığı apoje fazlası (aralığın ortası).
APOGEE_AIM_REL = 0.015

#: Görevde itki sisteminin (dolu) faydalı yük + gövde kütlesine oranının
#: tavanı. Yöntem seçimi: arama büyüyen motoru sonsuza dek izlemesin diye;
#: aşan aday "tek kademede ulaşılamaz" nedeniyle listelenir.
MISSION_MAX_PROPULSION_RATIO = 100.0

SIZING_MAX_ITER = 14
#: Boyutlandırma döngüsünde tane ölçüsünün alt sınırı [mm]
#: (``SOLID_DESIGN_POINT['min_grain_length']`` = 10 mm).
SOLID_MIN_GRAIN_MM = 1e3 * float(SOLID_DESIGN_POINT['min_grain_length'])
MISSION_MAX_ITER = 8

#: Toplam itki sınıfının üst sınırı: SOLID_DESIGN_POINT itki × süre tavanı
#: çok geniş; burada yalnız sayı/taşma koruması yapılır.
MAX_TOTAL_IMPULSE_NS = 1.0e11

#: Tasarım değişkenlerinin çözünürlüğü. İstek gövdesindeki sayı kısa ve
#: tekrarlanabilir olsun diye (aynı aday = aynı istek = aynı sonuç).
RESOLUTION = {
    'chamber_pressure_bar': 0.5,
    'of_ratio': 0.05,
    'expansion_ratio': 0.05,
    'initial_gox_kg_m2_s': 5.0,
    'core_ratio': 0.01,
    'insulation_thickness_mm': 0.5,
    'liftoff_thrust_to_weight': 0.5,
}
#: Hibritte kaba adım: tam motorun süresini yanma tablosu belirler ve tablo
#: (yakıt, Pc, ε) başına bir kez kurulur (ölçüldü: yeni üçlü 5-10 s, aynı
#: üçlüde yeni O/F ya da akı 1-1,5 s). O/F adımı motorun tablo adımının
#: (``OF_PERF_GRID_STEP`` = 0,05) tam katıdır.
RESOLUTION_BY_CLASS = {
    'hybrid': {'chamber_pressure_bar': 2.5, 'expansion_ratio': 0.5,
               'of_ratio': 0.25, 'initial_gox_kg_m2_s': 25.0},
    # Katı ve sıvıda yanma verisi (CEA) Pc başına önbelleklidir.
    'solid': {'chamber_pressure_bar': 2.5},
    'liquid': {'chamber_pressure_bar': 1.0, 'expansion_ratio': 0.25},
}

#: Arama aralıkları [alt, üst] ve dayanakları.
SEARCH_BANDS = {
    'hybrid.chamber_pressure_bar': (
        15.0, 42.0,
        'upper end: N2O saturation pressure at the engine default tank '
        'temperature (50.5 bar at 293.15 K) divided by 1.2, i.e. room for the '
        '0.20 injector dP/Pc the engine recommends; lower end: method choice'),
    'hybrid.initial_gox_kg_m2_s': (
        100.0, 600.0,
        'upper end: OX_FLUX_FLOODING_WARN_KG_M2S of the hybrid engine; lower '
        'end: method choice'),
    'solid.chamber_pressure_bar': (15.0, 80.0, 'method choice'),
    'solid.insulation_thickness_mm': (0.0, 10.0, 'method choice'),
    'solid.core_ratio': (
        0.20, 0.75, 'core / outer diameter of the grain; method choice, the '
        'port-to-throat verdict of the engine cuts the low end'),
    'liquid.pressure_fed.chamber_pressure_bar': (
        7.0, 30.0, 'method choice: pressure-fed tank walls grow with Pc; the '
        'engine sizes the tanks, no feasibility is assumed here'),
    'liquid.pump_fed.chamber_pressure_bar': (30.0, 120.0, 'method choice'),
}

#: Sıvı O/F arama aralığı çift başına; motorun kendi tarama bandının
#: (``OF_OPTIMUM_SCAN_BAND``) içinde tutulur.
LIQUID_OF_BANDS = {
    ('rp1', 'lox'): (1.6, 3.0),
    ('methane', 'lox'): (2.0, 3.8),
    ('lh2', 'lox'): (3.5, 7.0),
    ('ethanol', 'lox'): (0.9, 1.9),
    ('mmh', 'n2o4'): (1.2, 2.4),
    ('udmh', 'n2o4'): (1.6, 3.0),
}
for _cift, (_alt, _ust) in LIQUID_OF_BANDS.items():
    if not (OF_OPTIMUM_SCAN_BAND[0] <= _alt < _ust <= OF_OPTIMUM_SCAN_BAND[1]):
        raise RuntimeError(f'O/F band of {_cift} leaves the engine scan band')

#: Genişleme oranı doğrudan değil, çıkış basıncı oranı p_e/p_a üstünden
#: aranır (Pc değişince anlamlı aralık kayar). ε yalnız ARAMA değişkenini
#: kurmak için sabit γ ile izentropik bağıntıdan bulunur; performans gerçek
#: motordan gelir. Alt uç motorun Summerfield sınırının (0,4) hemen üstü.
EXIT_PRESSURE_RATIO_BAND = (0.45, 1.6)
EXPANSION_SEARCH_GAMMA = 1.2
#: Vakumda (p_a = 0) p_e/p_a tanımsızdır; ε doğrudan aranır.
VACUUM_EXPANSION_BAND = (20.0, 120.0)

#: Ambiyans basıncı bandı [bar]: 0 (vakum) ile deniz seviyesi üstü.
AMBIENT_PRESSURE_BAND_BAR = (0.0, 1.1)

#: Değerlendirme bütçesi (motor sınıfı başına, SAYI olarak; duvar saatiyle
#: kesmek aynı girdinin iki koşuda farklı sonuç vermesine yol açar).
DEFAULT_BUDGET = {
    'hybrid': {'screen': 60, 'full': 5},
    'solid': {'screen': 40, 'full': 0},
    'liquid': {'screen': 60, 'full': 0, 'repair': 40},
}
#: Görevde her aday kendi toplam itkisini uçuşla arar (aday başına 2-4 motor
#: koşusu); aynı süre için bütçe küçüktür.
DEFAULT_BUDGET_MISSION = {
    'hybrid': {'screen': 30, 'full': 4},
    'solid': {'screen': 30, 'full': 0},
    'liquid': {'screen': 44, 'full': 0, 'repair': 16},
}
POPULATION = 15
#: Onarım (CMA-ES) ayarları: uygun noktası çıkmamış mimaride toplam ihlali
#: azaltır; mimari başına en çok nesil × nüfus değerlendirme.
REPAIR_SIGMA = 0.2
REPAIR_POPSIZE = 5
REPAIR_MAX_GENERATIONS = 4
#: Bütçenin mimarilere eşit bölünen (katmanlı örnekleme) payı.
STRATIFIED_FRACTION = 0.55
DEFAULT_SEED = 20261222

#: Aday uygun değilken çok-amaçlı sıralamaya giren ceza (yalnız arama içi;
#: yayımlanan hiçbir sayıya girmez).
NOT_SCORED_PENALTY = 1.0e3
