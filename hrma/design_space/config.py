"""Tasarım uzayı sabitleri — TEK tanım yeri (CLAUDE.md kural 11).

Fizik sabiti ve motor eşiği BURADA YOKTUR: onlar motor modüllerinden okunur.
Buradakiler yöntem ayarları ve arama aralıklarıdır; aralıkların dayanağı
yanlarındadır.
"""

from hrma.engines.liquid_rocket_engine import OF_OPTIMUM_SCAN_BAND
from hrma.engines.solid_rocket_engine import SOLID_DESIGN_POINT
from hrma.validation.motor_validation import FORM_LIMITS

from hrma.constants import MOTOR_TYPES as MOTOR_CLASSES  # noqa: E402,F401  tek tanım

#: İtki × süre ⟷ toplam itki tutarlılığı (üçü birden verildiğinde).
REQUIREMENT_CONSISTENCY_REL_TOL = 0.01
#: Teslim edilen toplam itkinin gerekene bağıl sapması (OLCUT.md G1).
IMPULSE_REL_TOL = 0.01
#: Ortalama itki ve yanma süresi toleransı. Katıda tane boyutlandırılır:
#: katı motorun kendi tasarım noktası payı (3.1.0 G4: %1). Hibrit ve sıvıda
#: yanma süresi yürüyüşün sonucudur; yöntem seçimi %10 kalır (toplam itki
#: üç sınıfta da %1).
THRUST_TIME_REL_TOL = 0.10
THRUST_TIME_REL_TOL_BY_CLASS = {
    'solid': float(SOLID_DESIGN_POINT['tolerance'])}


def thrust_time_tol(motor_class: str) -> float:
    return THRUST_TIME_REL_TOL_BY_CLASS.get(motor_class, THRUST_TIME_REL_TOL)


#: Görevde uçurulan apojenin hedefe göre kabul aralığı (OLCUT.md G4).
APOGEE_REL_BAND = (0.0, 0.03)
#: Boyutlandırma döngüsünün nişan aldığı apoje fazlası (aralığın ortası).
APOGEE_AIM_REL = 0.015

#: Görevde itki sisteminin (dolu) faydalı yük + gövde kütlesine oranının
#: tavanı. Yöntem seçimi: arama büyüyen motoru sonsuza dek izlemesin diye;
#: aşan aday "tek kademede ulaşılamaz" nedeniyle listelenir.
MISSION_MAX_PROPULSION_RATIO = 100.0

#: Gereken toplam itki kökünün ln(I) toleransı. Kök yalnız bir sonraki motor
#: koşusunun girdisidir; hüküm motorla uçurulan apojedir (±%1).
IMPULSE_ROOT_LOG_TOL = 1e-3

SIZING_MAX_ITER = 14
#: Boyutlandırma döngüsünde tane ölçüsünün alt sınırı [mm]
#: (``SOLID_DESIGN_POINT['min_grain_length']`` = 10 mm).
SOLID_MIN_GRAIN_MM = 1e3 * float(SOLID_DESIGN_POINT['min_grain_length'])
MISSION_MAX_ITER = 10
#: Hedefi kuşatan iki uçuşun toplam itki oranı bunun altına inince kütlenin
#: o itkide basamak atladığı kabul edilir (bkz. ``_size_mission``).
MISSION_STEP_RATIO = 1.03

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
    'contraction_ratio': 0.25,
    'cooling_channel_fill': 0.05,
    'cooling_channel_width_mm': 0.1,
    'liner_thickness_mm': 0.05,
    'coolant_velocity_target_m_s': 10.0,
    'film_cooling_percent': 1.0,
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
        float(FORM_LIMITS['liquid']['chamber_pressure'][0]), 30.0,
        'lower end: the liquid motor page accepts no lower chamber pressure; '
        'upper end: method choice, pressure-fed tank walls grow with Pc; the '
        'engine sizes the tanks, no feasibility is assumed here'),
    'liquid.pump_fed.chamber_pressure_bar': (30.0, 120.0, 'method choice'),
    'liquid.contraction_ratio': (
        2.0, 6.0, 'method choice around the engine estimate '
        '(contraction_ratio_estimate); only cooled chambers search it'),
    'liquid.cooling_channel_fill': (
        0.5, 1.0, 'share of the channel count that fits the throat '
        '(regen_cooling.channel_fit_limit); 1 = the engine fills the throat '
        'itself. More channels than fit cannot be built'),
    'liquid.liner_thickness_mm': (
        0.5, 1.5, 'hot-wall (liner) thickness of a cooled chamber, the engine '
        'input chamber_wall_thickness; its own default is 1 mm. A thin liner '
        'lowers the thermal stress (proportional to q t / k); the RL10 tubes '
        'are thinner still. Method choice'),
    'liquid.cooling_channel_width_mm': (
        0.9, 3.0, 'searched only when the engine accepts a channel width; '
        'upper end = the fixed width of the engine, lower end just above the '
        '0.889 mm minimum of NASA NAS8-98042 (1999, p. 6)'),
    'liquid.film_cooling_percent.rp1': (
        0.0, 20.0, 'share of the fuel injected along the wall of a cooled '
        'LOX/RP-1 chamber; upper end: method choice, the engine accepts more '
        'but the specific impulse falls. HRMA takes no credit for soot on '
        'the wall, so the jacket alone holds the wall only at low chamber '
        'pressure'),
    'liquid.coolant_velocity.lh2': (
        40.0, 300.0, 'searched only when the engine accepts a velocity '
        'target; NASA SP-8087 (1972, p. 62) keeps gaseous coolants below '
        'Mach 0.3; speed of sound of hydrogen at 60 bar and 200 K: '
        '1109 m/s (CoolProp), i.e. 333 m/s; lower end = the engine target'),
    'liquid.coolant_velocity.methane': (
        40.0, 120.0, 'as for hydrogen; speed of sound of methane at 60 bar '
        'and 300 K: 439 m/s (CoolProp), i.e. 132 m/s'),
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

#: Katı aday, yeni bir katı projenin formundaki kayıplarla hesaplanır
#: (``templates/solid.html`` varsayılanları; bekçi
#: ``tests/test_v310_inceleme_aksam.py`` iki kaynağı karşılaştırır). İstekte
#: yoksa motor bu kayıpları 1,0 sayar: katılar hibrit ile sıvının yanında
#: olduğundan iyi görünür (örnek motorda Isp 125,3 yerine 140,0 s).
SOLID_FORM_EFFICIENCIES = {
    'combustion_efficiency': 0.95, 'nozzle_efficiency': 0.95,
    'cf_efficiency': 0.98, 'overall_efficiency': 0.92,
    'kinetic_efficiency': 0.97}
#: Vakumda (p_a = 0) p_e/p_a tanımsızdır; ε doğrudan aranır.
VACUUM_EXPANSION_BAND = (20.0, 120.0)

#: Ambiyans basıncı bandı [bar]: 0 (vakum) ile deniz seviyesi üstü.
AMBIENT_PRESSURE_BAND_BAR = (0.0, 1.1)

#: Değerlendirme bütçesi, SAYI olarak (duvar saatiyle kesmek aynı girdinin
#: iki koşuda farklı sonuç vermesine yol açar). İki aşama:
#: ``wide`` — geniş tarama: motor sınıfı başına toplam, bütün mimariler;
#: ``deep`` — derin arama: SEÇİLEN mimari başına.
#: ``repair``: uygun noktası çıkmamış mimarilere ek bütçe; ``full``: taramadan
#: tam motora giden aday. Hibritte tarama yürüyüşsüzdür; katıda (3.1.0 G4)
#: performans aynıdır, yalnız kuru kütle kestirimdir ve son listedekiler
#: çizilen motordan tartılır (``/calculate_solid`` ile aynı sayı).
BUDGETS = {
    'wide': {
        'hybrid': {'screen': 60, 'full': 5},
        'solid': {'screen': 40, 'full': 14},
        'liquid': {'screen': 84, 'full': 0, 'repair': 40}},
    'deep': {
        'hybrid': {'screen': 90, 'full': 8},
        'solid': {'screen': 90, 'full': 10, 'repair': 20},
        'liquid': {'screen': 90, 'full': 0, 'repair': 20}},
}
#: Görevde her aday kendi toplam itkisini uçuşla arar (aday başına 2-4 motor
#: koşusu); aynı süre için bütçe küçüktür.
BUDGETS_MISSION = {
    'wide': {
        'hybrid': {'screen': 30, 'full': 4},
        'solid': {'screen': 30, 'full': 10},
        'liquid': {'screen': 60, 'full': 0, 'repair': 24}},
    'deep': {
        'hybrid': {'screen': 60, 'full': 6},
        'solid': {'screen': 60, 'full': 8, 'repair': 16},
        'liquid': {'screen': 60, 'full': 0, 'repair': 16}},
}
STAGES = tuple(BUDGETS)
#: Derin aramada en çok seçilebilen mimari (karar 22 Ara 21:25).
DEEP_MAX_ARCHITECTURES = 3
POPULATION = 15
#: Onarım (CMA-ES) ayarları: uygun noktası çıkmamış mimaride toplam ihlali
#: azaltır; mimari başına en çok nesil × nüfus değerlendirme.
REPAIR_SIGMA = 0.15
REPAIR_POPSIZE = 6
REPAIR_MAX_GENERATIONS = 4
#: Bütçenin mimarilere eşit bölünen (katmanlı örnekleme) payı.
STRATIFIED_FRACTION = 0.6
#: Erken eleme: onarımda ilk nesilden sonra ihlali bu değerin üstünde kalan
#: mimariye ek bütçe verilmez (kalan, uyguna yakın olana gider).
REPAIR_GIVE_UP_VIOLATION = 1.5
#: Erken eleme: ilk noktalarının (ısıl başlangıçlar + orta) hepsi bu ihlalin
#: üstünde olan mimaride rastgele örnekleme yapılmaz; bütçesi sonraki
#: aşamaya kalır. Mimari onarım sırasında yine denenir.
EARLY_DROP_VIOLATION = 2.5
#: Erken eleme (görev): motorun uçuştan bağımsız kısıtları ilk boyutlamada
#: bu kadar bozuksa aday uçurulmaz; nedeni satırda yazılıdır.
MISSION_EARLY_EXIT_VIOLATION = 0.5
#: Kanal sayısı kestirimindeki pay: boğaz çapı ideal itki katsayısıyla
#: kestirilir (``candidates.channel_count_for``).
CHANNEL_FIT_MARGIN = 0.97
#: Kritik uyarı uzaklığının tabanı ve tavanı (yalnız arama içi).
CRITICAL_BASE = 0.05
CRITICAL_DISTANCE_CAP = 3.0
DEFAULT_SEED = 20261222

#: Aday uygun değilken çok-amaçlı sıralamaya giren ceza (yalnız arama içi;
#: yayımlanan hiçbir sayıya girmez).
NOT_SCORED_PENALTY = 1.0e3
