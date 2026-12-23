"""Besleme hattı boru cidarı ve gerilmesi (V35 BESLEME, H1 + H2).

``water_hammer`` verilen cidarı DENETLER; bu modül cidarı BOYUTLANDIRIR.
İkisi ayrı kalır: ince cidar çember (Barlow) anma basıncı burada yeniden
yazılmaz, ``water_hammer`` çıktısından okunur.

Fizik ve kaynaklar
------------------
H1 — iç basınçta düz boru (ASME B31.3 §304.1.2)::

    t = P·D_o / (2·(S·E·W + P·Y))                                     (3a)
    t = P·(d + 2c) / (2·(S·E·W - P·(1 - Y)))                          (3b)
    t_m = t + c

  D_o dış çap, d iç çap, c korozyon/mekanik pay. Hattın iç çapı bilindiği
  için (3b) kullanılır; (3a)'da D_o = d + 2c + 2t yazılınca aynı ifade
  çıkar, yani sabit nokta yinelemesi gerekmez. Geçerlik: t < D_o/6 ve
  P/(S·E) <= 0,385; dışı ayrı inceleme ister, burada REDDEDİLİR.

  İzin gerilmesi S = min(S_y·2/3, S_u/3) (§302.3.2 tabanı). Kodun tablo
  değerleri (östenitikte sıcaklıkta %90 akma istisnası dâhil) KULLANILMAZ.

  KAYNAK DURUMU: B31.3 metni bu çalışmada açılamadı -> "kaynak
  doğrulanmadı". (3a) ve Y = 0,4 yayımlanmış bir çözümlü örnekle (NPS 4
  A106-B), S tabanı ikincil özetlerle eşleşti; (3b), 0,385 sınırı ve Y'nin
  sıcaklık sınırı birincil metinle karşılaştırılmadı.

  Uçuş donanımı ölçütü yan yana verilir: NASA SP-8123 (1977) §2.1.2.2,
  s. 23-24 — ince kabuk kuramı, basınçta çekmeye 1,5 ve akmaya 1,1; dış
  çapı 1 in ve üstü sert hatlarda en az cidar 0,032 in.

H2 — sürekli yük gerilmesi (§320.2 Eş. 23a)::

    S_L = sqrt((|S_a| + S_b)² + (2·S_t)²) <= S_h

  S_a = P·D_o/(4t), S_b = I·M/Z, S_t burulma (burada 0). İki desteği
  ankastre açıklıkta yayılı yük: M = w·l²/12. Dirsekte sürekli yük
  indisi I = max(0,75·i, 1), i = 0,9/h^(2/3), h = t·R/r_ort²
  (kaynak doğrulanmadı: B31.3 Ek D metni açılamadı).

  Isıl esneklik taraması (§319.4.1 Eş. 16)::

    D_o·y/(L - U)² <= 0,03  [in·in/ft²]  =  208,33 [mm·mm/m²]

  y iki ankraj arasının karşılanacak ısıl yer değiştirmesi, L açınım
  boyu, U ankraj uzaklığı. Sabit, S_A/E_a ≈ 0,001 oranını İÇEREN eski
  biçimdir; yeni biçim K₁ = 30·S_A/E_a aynı sayıya iner. Kodun kendi notu
  taramanın her zaman tutucu olmadığını söyler: geçmek ispat değildir.

Tasarım basıncı cidar üstündeki FARK basınçtır. Verilen değer olduğu gibi
alınır, atmosfer çıkarılmaz (uçuşta dış basınç sıfıra iner).

Kullanıcıya görünen metinler İngilizce; geçersiz sayı ValueError, eksik
girdi ``not_computed`` kaydıdır.
"""

import math
from typing import Dict, List, Optional

from hrma.analysis._input_guards import (require_non_negative,
                                         require_positive)
from hrma.analysis.feed_route import not_computed
from hrma.analysis.pressure_vessel import PressureVesselAnalyzer
from hrma.analysis.water_hammer import FLUID_PROPERTIES, WaterHammerAnalyzer
from hrma.constants import G_0, IN_M
from hrma.data.materials_db import canonical_name, get_material

__all__ = [
    'DESIGN_BASES',
    'NOT_MODELLED',
    'allowable_stress',
    'pressure_design_thickness',
    'flight_wall_thickness',
    'design_pressure',
    'pipe_section',
    'bend_characteristic',
    'fixed_span_moment',
    'sustained_stress',
    'thermal_displacement',
    'flexibility_screen',
    'size_pipe_wall',
    'size_wall_with_surge',
    'analyze_pipe_stress',
]

# --- ASME B31.3 -----------------------------------------------------------
#: Eş. (3a)'daki Y katsayısı: sünek metal, yüksek sıcaklık sürünmesi altı.
B313_Y_DUCTILE = 0.4
#: Y = 0,4'ün geçerli olduğu üst sıcaklık [K] (900 °F). Üstünde Tablo
#: 304.1.1 değeri gerekir; tablo taşınmaz, hesap reddedilir.
B313_Y_MAX_TEMPERATURE_K = 755.37
#: Geçerlik sınırları (§304.1.2): t < D_o/6 ve P/(S·E) <= 0,385.
B313_MAX_WALL_TO_OD = 1.0 / 6.0
B313_MAX_PRESSURE_RATIO = 0.385
#: İzin gerilmesi tabanı: akmanın 2/3'ü ve çekmenin 1/3'ü.
B313_YIELD_FRACTION = 2.0 / 3.0
B313_ULTIMATE_FRACTION = 1.0 / 3.0
#: Sürekli yük indisi I = max(0,75·i, 1); i = 0,9/h^(2/3) (düzlem içi).
B313_SUSTAINED_INDEX_FACTOR = 0.75
B313_BEND_SIF_COEFFICIENT = 0.9
B313_SOURCE = (
    'ASME B31.3 para. 304.1.2 Eq. (3a)/(3b), 302.3.2 (allowable stress '
    'basis), 320.2 Eq. (23a), 319.4.1 Eq. (16). PRIMARY TEXT NOT VERIFIED: '
    'the code was not available; Eq. (3a) with Y = 0.4 was checked against a '
    'published worked example (NPS 4, A106-B) only.')

# --- Esneklik taraması ----------------------------------------------------
_FT_M = 12.0 * IN_M
#: 0,03 in·in/ft² (boyutsuz SI karşılığı; oran m·m/m² ile kıyaslanır).
FLEXIBILITY_LIMIT_IN2_PER_FT2 = 0.03
FLEXIBILITY_LIMIT = (FLEXIBILITY_LIMIT_IN2_PER_FT2
                     * IN_M ** 2 / _FT_M ** 2)

# --- NASA SP-8123 ---------------------------------------------------------
SP8123_ULTIMATE_FACTOR = 1.5
SP8123_YIELD_FACTOR = 1.1
SP8123_MIN_WALL_M = 0.032 * IN_M
SP8123_MIN_WALL_OD_M = 1.0 * IN_M
SP8123_SOURCE = (
    'NASA SP-8123 (1977), sec. 2.1.2.2, pp. 23-24: thin-shell wall for the '
    'maximum operating pressure, factors 1.5 on ultimate and 1.1 on yield '
    'for pressure loading; minimum wall 0.032 in. for hard lines 1 in. or '
    'more in diameter. Bend thinning is NOT included here.')

#: Seçilen cidarın dayandığı ölçüt. Varsayılan B1 tasarım kararıdır.
DESIGN_BASES = ('asme_b31_3', 'nasa_sp_8123')

#: ``materials_db`` ısıl genleşmesi 0-100 °C ortalamasıdır; bu başvuru
#: sıcaklığından akışkan sıcaklığına inerken kullanılır.
ASSEMBLY_TEMPERATURE_K = 293.15

NOT_MODELLED = {
    'fatigue_and_vibration': (
        'Fatigue, flow-induced vibration and acoustic loading are NOT '
        'modelled; the displacement stress range is NOT computed.'),
    'cryogenic_properties': (
        'Cryogenic material properties are NOT used: strength is held at '
        'its room-temperature value (conservative) and the 0-100 C mean '
        'expansion coefficient is applied down to the fluid temperature, '
        'which overstates the contraction of metals at cryogenic '
        'temperature.'),
    'external_loads': (
        'Nozzle and anchor reactions, misalignment, gimbal motion and '
        'support settlement are NOT modelled.'),
    'bend_thinning': (
        'Wall thinning at bends is NOT modelled; order the bend wall '
        'separately.'),
    'flexible_joints': (
        'Bellows and flexible hoses (EJMA) are NOT designed. A failed '
        'flexibility screen only says that more flexibility is needed.'),
    'external_pressure': (
        'External collapse pressure is NOT checked.'),
}


# ===========================================================================
# İzin gerilmesi ve basınç tasarımı
# ===========================================================================
def allowable_stress(material: str, temperature_K: float) -> Dict:
    """S = min(2/3·S_y, 1/3·S_u); dayanım sıcaklıkla düşürülür.

    Düşürme ``pressure_vessel`` ile aynı yordamdan gelir (tek kaynak); oda
    sıcaklığının altında dayanım artışı SAYILMAZ.
    """
    temp = require_positive(temperature_K, 'temperature_K', '[K]')
    rec = get_material(material)
    d = PressureVesselAnalyzer()._derate_strength(rec, temp)
    if d['exceeds_max_service_temp']:
        raise ValueError(
            f"{rec['name']} is above its service limit "
            f"({rec['max_service_temp']:g} K) at {temp:g} K; no allowable "
            'stress is published')
    s_y = float(d['derated_yield_strength_Pa'])
    s_u = float(d['derated_ultimate_strength_Pa'])
    akma, cekme = B313_YIELD_FRACTION * s_y, B313_ULTIMATE_FRACTION * s_u
    return {
        'material': canonical_name(material),
        'temperature_K': temp,
        'yield_strength_Pa': s_y,
        'ultimate_strength_Pa': s_u,
        'strength_retention_factor': float(d['strength_retention_factor']),
        'allowable_stress_Pa': min(akma, cekme),
        'governing': 'yield' if akma <= cekme else 'ultimate',
    }


def pressure_design_thickness(design_pressure_Pa: float, allowable_Pa: float,
                              *, inner_diameter_m: Optional[float] = None,
                              outer_diameter_m: Optional[float] = None,
                              corrosion_allowance_m: float = 0.0,
                              quality_factor: float = 1.0,
                              weld_reduction: float = 1.0,
                              y_coefficient: float = B313_Y_DUCTILE) -> Dict:
    """Basınç tasarım kalınlığı [m] — Eş. (3a) ya da (3b).

    İç ve dış çaptan TAM BİRİ verilir. Geçerlik dışı (kalın cidar) hâl
    ValueError'dur; sayı uzatılmaz.
    """
    p = require_positive(design_pressure_Pa, 'design_pressure_Pa', '[Pa]')
    s = require_positive(allowable_Pa, 'allowable_Pa', '[Pa]')
    c = require_non_negative(corrosion_allowance_m, 'corrosion_allowance_m',
                             '[m]')
    e = require_positive(quality_factor, 'quality_factor', '[-]')
    w = require_positive(weld_reduction, 'weld_reduction', '[-]')
    y = require_non_negative(y_coefficient, 'y_coefficient', '[-]')
    if e > 1.0 or w > 1.0:
        raise ValueError('quality_factor and weld_reduction cannot exceed 1')
    if (inner_diameter_m is None) == (outer_diameter_m is None):
        raise ValueError('supply exactly one of inner_diameter_m and '
                         'outer_diameter_m')
    oran = p / (s * e)
    if oran > B313_MAX_PRESSURE_RATIO:
        raise ValueError(
            f'P/(S*E) = {oran:.3g} exceeds {B313_MAX_PRESSURE_RATIO:g}: '
            'thick-wall design needs a separate analysis')
    if inner_diameter_m is not None:
        d = require_positive(inner_diameter_m, 'inner_diameter_m', '[m]')
        t = p * (d + 2.0 * c) / (2.0 * (s * e * w - p * (1.0 - y)))
        d_o = d + 2.0 * (t + c)
    else:
        d_o = require_positive(outer_diameter_m, 'outer_diameter_m', '[m]')
        t = p * d_o / (2.0 * (s * e * w + p * y))
    if not 0.0 < t < d_o * B313_MAX_WALL_TO_OD:
        raise ValueError(
            f'the required wall ({t * 1e3:.3g} mm) is not below one sixth of '
            f'the outer diameter ({d_o * 1e3:.4g} mm): thick-wall design '
            'needs a separate analysis')
    return {'pressure_thickness_m': t, 'required_thickness_m': t + c,
            'outer_diameter_m': d_o, 'pressure_ratio': oran}


def flight_wall_thickness(design_pressure_Pa: float, inner_diameter_m: float,
                          yield_strength_Pa: float,
                          ultimate_strength_Pa: float) -> Dict:
    """NASA SP-8123 ince kabuk cidarı: t = P·r_i / min(S_y/1,1, S_u/1,5)."""
    p = require_positive(design_pressure_Pa, 'design_pressure_Pa', '[Pa]')
    d = require_positive(inner_diameter_m, 'inner_diameter_m', '[m]')
    s_y = require_positive(yield_strength_Pa, 'yield_strength_Pa', '[Pa]')
    s_u = require_positive(ultimate_strength_Pa, 'ultimate_strength_Pa',
                           '[Pa]')
    s = min(s_y / SP8123_YIELD_FACTOR, s_u / SP8123_ULTIMATE_FACTOR)
    t = p * d / (2.0 * s)
    if t >= (d + 2.0 * t) * B313_MAX_WALL_TO_OD:
        raise ValueError(
            f'the thin-shell wall ({t * 1e3:.3g} mm) is not below one sixth '
            'of the outer diameter: thin-shell theory does not hold')
    return {'required_thickness_m': t, 'allowable_stress_Pa': s,
            '_basis': SP8123_SOURCE}


def design_pressure(working_pressure_bar: Optional[float],
                    surge: Optional[Dict] = None) -> Dict:
    """Cidar tasarım basıncı: su koçu tasarım tepesi, yoksa çalışma basıncı.

    ``surge`` ``WaterHammerAnalyzer.analyze`` çıktısıdır; kolon ayrılması
    öngörülüyorsa ``design_peak_pressure_bar`` birleşme tepesini taşır.
    """
    if working_pressure_bar is None:
        return not_computed('no line working pressure was supplied',
                            ['working_pressure_bar'])
    p = require_positive(working_pressure_bar, 'working_pressure_bar',
                         '[bar]')
    if surge is None:
        return {'status': 'computed', 'design_pressure_bar': p,
                'design_pressure_source':
                    'working_pressure (no surge model for this line)'}
    tepe = require_positive(surge.get('design_peak_pressure_bar'),
                            'surge.design_peak_pressure_bar', '[bar]')
    return {'status': 'computed', 'design_pressure_bar': max(p, tepe),
            'design_pressure_source': (
                'water_hammer design peak (column rejoining)'
                if surge.get('column_separation')
                else 'water_hammer design peak')}


# ===========================================================================
# Kesit ve sürekli yük
# ===========================================================================
def pipe_section(inner_diameter_m: float, wall_thickness_m: float) -> Dict:
    """Halka kesit: alanlar, atalet, burulma sabiti, kesit modülü (SI)."""
    d = require_positive(inner_diameter_m, 'inner_diameter_m', '[m]')
    t = require_positive(wall_thickness_m, 'wall_thickness_m', '[m]')
    d_o = d + 2.0 * t
    i = math.pi * (d_o ** 4 - d ** 4) / 64.0
    return {'inner_diameter_m': d, 'outer_diameter_m': d_o,
            'wall_thickness_m': t,
            'metal_area_m2': math.pi * (d_o ** 2 - d ** 2) / 4.0,
            'flow_area_m2': math.pi * d ** 2 / 4.0,
            'second_moment_m4': i, 'torsion_constant_m4': 2.0 * i,
            'section_modulus_m3': 2.0 * i / d_o}


def bend_characteristic(wall_thickness_m: float, bend_radius_m: float,
                        inner_diameter_m: float) -> float:
    """Dirsek esneklik karakteristiği h = t·R/r_ort² [-]."""
    t = require_positive(wall_thickness_m, 'wall_thickness_m', '[m]')
    r_b = require_positive(bend_radius_m, 'bend_radius_m', '[m]')
    d = require_positive(inner_diameter_m, 'inner_diameter_m', '[m]')
    r_ort = (d + t) / 2.0
    return t * r_b / r_ort ** 2


def fixed_span_moment(line_load_N_m: float, span_m: float) -> float:
    """İki ucu ankastre açıklıkta yayılı yükün uç momenti [N·m]: w·l²/12."""
    w = require_non_negative(line_load_N_m, 'line_load_N_m', '[N/m]')
    span = require_non_negative(span_m, 'span_m', '[m]')
    return w * span ** 2 / 12.0


def sustained_stress(section: Dict, pressure_Pa: float,
                     bending_moment_N_m: float,
                     torsion_moment_N_m: float = 0.0,
                     bend_radius_m: Optional[float] = None) -> Dict:
    """Sürekli yük birleşik gerilmesi S_L [Pa] — Eş. (23a)."""
    p = require_non_negative(pressure_Pa, 'pressure_Pa', '[Pa]')
    m = require_non_negative(bending_moment_N_m, 'bending_moment_N_m',
                             '[N.m]')
    mt = require_non_negative(torsion_moment_N_m, 'torsion_moment_N_m',
                              '[N.m]')
    z = section['section_modulus_m3']
    indis = 1.0
    if bend_radius_m is not None:
        h = bend_characteristic(section['wall_thickness_m'], bend_radius_m,
                                section['inner_diameter_m'])
        indis = max(B313_SUSTAINED_INDEX_FACTOR * B313_BEND_SIF_COEFFICIENT
                    / h ** (2.0 / 3.0), 1.0)
    s_a = p * section['outer_diameter_m'] / (4.0
                                             * section['wall_thickness_m'])
    s_b = indis * m / z
    s_t = mt / (2.0 * z)
    return {'axial_stress_Pa': s_a, 'bending_stress_Pa': s_b,
            'torsional_stress_Pa': s_t, 'sustained_index': indis,
            'sustained_stress_Pa': math.hypot(s_a + s_b, 2.0 * s_t)}


# ===========================================================================
# Isıl yer değiştirme ve esneklik taraması
# ===========================================================================
def thermal_displacement(material: str, fluid_temperature_K: float,
                         length_m: float,
                         assembly_temperature_K: float
                         = ASSEMBLY_TEMPERATURE_K) -> float:
    """İşaretli ısıl boy değişimi [m] (soğumada eksi)."""
    t_f = require_positive(fluid_temperature_K, 'fluid_temperature_K', '[K]')
    t_0 = require_positive(assembly_temperature_K, 'assembly_temperature_K',
                           '[K]')
    boy = require_non_negative(length_m, 'length_m', '[m]')
    alfa = float(get_material(material)['thermal_expansion'])
    return alfa * (t_f - t_0) * boy


def flexibility_screen(outer_diameter_m: float, displacement_m: float,
                       developed_length_m: float,
                       anchor_distance_m: float) -> Dict:
    """Biçimsel esneklik analizi gerekir mi taraması — Eş. (16)."""
    d_o = require_positive(outer_diameter_m, 'outer_diameter_m', '[m]')
    y = require_non_negative(displacement_m, 'displacement_m', '[m]')
    boy = require_positive(developed_length_m, 'developed_length_m', '[m]')
    u = require_non_negative(anchor_distance_m, 'anchor_distance_m', '[m]')
    if u > boy * (1.0 + 1e-9):
        raise ValueError('anchor_distance_m cannot exceed developed_length_m')
    fazla = boy - u
    if fazla <= 1e-9 * boy:
        # Dümdüz hat: ısıl boy değişimini alacak büküm yok.
        oran = 0.0 if y == 0.0 else None
    else:
        oran = d_o * y / fazla ** 2
    gecti = oran is not None and oran <= FLEXIBILITY_LIMIT
    return {
        'ratio': oran,
        'ratio_mm2_per_m2': None if oran is None else oran * 1e6,
        'limit': FLEXIBILITY_LIMIT,
        'limit_mm2_per_m2': FLEXIBILITY_LIMIT * 1e6,
        'status': 'passed' if gecti else 'analysis_required',
        'flexibility_required': not gecti,
        '_basis': ('Do*y/(L-U)^2 <= 0.03 in2/ft2 (208.33 mm2/m2), two-anchor '
                   'line of uniform size, no intermediate restraint, not '
                   'severely cyclic. The code itself warns that the screen '
                   'is not consistently conservative. ' + B313_SOURCE),
    }


# ===========================================================================
# Cidar seçimi
# ===========================================================================
def size_pipe_wall(*, inner_diameter_m: Optional[float] = None,
                   material: Optional[str] = None,
                   design_pressure_bar: Optional[float] = None,
                   temperature_K: Optional[float] = None,
                   design_basis: str = 'asme_b31_3',
                   corrosion_allowance_m: float = 0.0,
                   mill_undertolerance: float = 0.0,
                   quality_factor: float = 1.0) -> Dict:
    """Hesaplanan cidar; iki ölçüt yan yana, seçileni ``design_basis``.

    ``wall_thickness_required_mm`` seçilen ölçütün basınç gereği,
    ``wall_thickness_selected_mm`` onunla SP-8123'ün elleçleme alt sınırının
    büyüğüdür. Standart et merdivenine YUVARLANMAZ.
    """
    eksik = [ad for ad, v in (('inner_diameter_m', inner_diameter_m),
                              ('material', material),
                              ('design_pressure_bar', design_pressure_bar),
                              ('temperature_K', temperature_K)) if v is None]
    if eksik:
        return not_computed('the wall needs a bore, a material, a design '
                            'pressure and a wall temperature', eksik)
    if design_basis not in DESIGN_BASES:
        raise ValueError(f'design_basis must be one of {list(DESIGN_BASES)} '
                         f'(got {design_basis!r})')
    if canonical_name(material) is None:
        return not_computed(f"material '{material}' is not in the material "
                            'database', ['material'])
    d = require_positive(inner_diameter_m, 'inner_diameter_m', '[m]')
    p = require_positive(design_pressure_bar, 'design_pressure_bar',
                         '[bar]') * 1e5
    temp = require_positive(temperature_K, 'temperature_K', '[K]')
    pay = require_non_negative(mill_undertolerance, 'mill_undertolerance',
                               '[-]')
    if pay >= 1.0:
        raise ValueError('mill_undertolerance must be below 1')
    if temp > B313_Y_MAX_TEMPERATURE_K:
        return not_computed(
            f'the wall temperature {temp:g} K is above '
            f'{B313_Y_MAX_TEMPERATURE_K:g} K, where Y = 0.4 and W = 1 no '
            'longer hold; Table 304.1.1 is not carried')
    c = require_non_negative(corrosion_allowance_m, 'corrosion_allowance_m',
                             '[m]')
    try:
        izin = allowable_stress(material, temp)
    except ValueError as exc:
        return not_computed(str(exc))
    # İki ölçüt AYRI hesaplanır: birinin geçerlik dışı kalması ötekini
    # düşürmez, yalnız kendi satırına neden yazar.
    secenek = {}
    for ad, kaynak, hesap in (
            ('asme_b31_3', B313_SOURCE, lambda: pressure_design_thickness(
                p, izin['allowable_stress_Pa'], inner_diameter_m=d,
                corrosion_allowance_m=c, quality_factor=quality_factor)[
                    'required_thickness_m']),
            ('nasa_sp_8123', SP8123_SOURCE, lambda: flight_wall_thickness(
                p, d, izin['yield_strength_Pa'],
                izin['ultimate_strength_Pa'])['required_thickness_m'] + c)):
        try:
            secenek[ad] = {'wall_thickness_required_mm':
                           hesap() / (1.0 - pay) * 1e3, '_basis': kaynak}
        except ValueError as exc:
            secenek[ad] = {'wall_thickness_required_mm': None,
                           'reason': str(exc), '_basis': kaynak}
    if secenek[design_basis]['wall_thickness_required_mm'] is None:
        return not_computed(secenek[design_basis]['reason'],
                            alternatives=secenek)
    gerekli = secenek[design_basis]['wall_thickness_required_mm'] / 1e3
    taban = (SP8123_MIN_WALL_M
             if d + 2.0 * gerekli >= SP8123_MIN_WALL_OD_M else 0.0)
    secilen = max(gerekli, taban)
    uyarilar: List[str] = []
    if 'pipe' not in (get_material(material).get('tags') or ()):
        uyarilar.append(f"material '{material}' is not tagged as pipe stock "
                        'in the material database')
    return {
        'status': 'computed',
        'design_basis': design_basis,
        'design_pressure_bar': p / 1e5,
        'material': izin['material'],
        'temperature_K': temp,
        'allowable_stress_MPa': izin['allowable_stress_Pa'] / 1e6,
        'allowable_stress_governing': izin['governing'],
        'wall_thickness_required_mm': gerekli * 1e3,
        'wall_thickness_selected_mm': secilen * 1e3,
        'wall_thickness_governing': ('handling_minimum' if secilen > gerekli
                                     else 'pressure'),
        'outer_diameter_mm': (d + 2.0 * secilen) * 1e3,
        'corrosion_allowance_mm': c * 1e3,
        'mill_undertolerance': pay,
        'alternatives': secenek,
        'handling_minimum_mm': taban * 1e3,
        'warnings': uyarilar,
    }


#: Cidar ⟷ dalga hızı sabit noktasının durma ölçütü ve tavanı (sayısal).
_SURGE_REL_TOL = 1e-12
_SURGE_MAX_ITER = 100


def size_wall_with_surge(*, fluid: Optional[str] = None,
                         line_length_m: Optional[float] = None,
                         inner_diameter_m: Optional[float] = None,
                         working_pressure_bar: Optional[float] = None,
                         flow_velocity_m_s: Optional[float] = None,
                         material: Optional[str] = None,
                         temperature_K: Optional[float] = None,
                         valve_closure_time_ms: Optional[float] = None,
                         working_pressure_reference: Optional[str] = None,
                         **wall_options) -> Dict:
    """Cidarı su koçu tasarım tepesine göre boyutlandırır.

    Tepe cidara bağlıdır: kalın cidar dalgayı hızlandırır, dalga hızı ΔP'yi
    artırır. Sabit nokta aranır; dalga hızı rijit boru değeriyle sınırlı
    olduğu için artan dizi yakınsar. Akışkan ``water_hammer`` tablosunda
    yoksa tasarım basıncı çalışma basıncına düşer ve bu ADIYLA yazılır.

    Kapanma süresi verilmezse tepe tam Joukowsky değeridir (üst sınır).
    Verilirse Michaud indirimi uygulanır; orifis yasalı vanada bu indirim
    emniyetsiz olabilir ve ``warnings`` bunu söyler.
    """
    eksik = [ad for ad, v in (('fluid', fluid),
                              ('line_length_m', line_length_m),
                              ('inner_diameter_m', inner_diameter_m),
                              ('working_pressure_bar', working_pressure_bar),
                              ('flow_velocity_m_s', flow_velocity_m_s),
                              ('material', material),
                              ('temperature_K', temperature_K)) if v is None]
    if eksik:
        return not_computed('the surge-based wall needs the line, the fluid '
                            'and the material', eksik)
    basinc = design_pressure(working_pressure_bar)
    wall = size_pipe_wall(
        inner_diameter_m=inner_diameter_m, material=material,
        design_pressure_bar=basinc['design_pressure_bar'],
        temperature_K=temperature_K, **wall_options)
    if wall['status'] != 'computed':
        # Çalışma basıncı bile taşınamıyor; su koçuna hiç gelinmedi.
        return {**wall, 'design_pressure_source':
                'working_pressure (surge not reached)', 'surge': None}
    if str(fluid).lower() not in FLUID_PROPERTIES:
        return {**wall, 'design_pressure_source':
                basinc['design_pressure_source'], 'surge': None}
    surge = None
    for adim in range(1, _SURGE_MAX_ITER + 1):
        t_mm = wall['wall_thickness_selected_mm']
        surge = WaterHammerAnalyzer().analyze(
            fluid=fluid, line_length_m=line_length_m,
            line_id_mm=float(inner_diameter_m) * 1e3,
            wall_thickness_mm=t_mm,
            working_pressure_bar=working_pressure_bar,
            flow_velocity_m_s=flow_velocity_m_s,
            valve_closure_time_ms=valve_closure_time_ms,
            pipe_material=material,
            working_pressure_reference=working_pressure_reference)
        basinc = design_pressure(working_pressure_bar, surge)
        wall = size_pipe_wall(
            inner_diameter_m=inner_diameter_m, material=material,
            design_pressure_bar=basinc['design_pressure_bar'],
            temperature_K=temperature_K, **wall_options)
        if wall['status'] != 'computed':
            return {**wall, 'design_pressure_source':
                    basinc['design_pressure_source'], 'surge': None}
        if (abs(wall['wall_thickness_selected_mm'] - t_mm)
                <= _SURGE_REL_TOL * t_mm):
            if surge['closure_regime'] == 'slow':
                wall['warnings'].append(
                    'the design pressure uses the linear slow-closure '
                    'reduction, which assumes the velocity falls linearly. '
                    'With an orifice-type valve the rise can be several '
                    'times larger: check water_hammer_moc, or size the wall '
                    'for instantaneous closure (no closure time)')
            return {**wall, 'design_pressure_source':
                    basinc['design_pressure_source'],
                    'surge_iterations': adim, 'surge': surge}
    return not_computed('the wall-thickness and wave-speed iteration did not '
                        f'converge in {_SURGE_MAX_ITER} steps')


# ===========================================================================
# Uçtan uca
# ===========================================================================
def analyze_pipe_stress(*, wall: Optional[Dict] = None,
                        inner_diameter_m: Optional[float] = None,
                        fluid_density_kg_m3: Optional[float] = None,
                        fluid_temperature_K: Optional[float] = None,
                        route: Optional[Dict] = None,
                        user_wall_thickness_mm: Optional[float] = None,
                        transverse_load_factor_g: float = 1.0) -> Dict:
    """Güzergâh boyunca sürekli gerilme, ısıl yer değiştirme ve tarama.

    ``wall`` ``size_pipe_wall`` / ``size_wall_with_surge`` çıktısı, ``route``
    ``feed_route`` çıktısıdır. Kullanıcı cidarı verilirse hesap ONUNLA
    yapılır, gereken cidar yanında durur. ``transverse_load_factor_g`` boruya
    dik TOPLAM yük çarpanıdır (yerçekimi dâhil); 1,0 beyanlı varsayılandır.

    Açıklık = iki köşe arası boy, uçları ankastre: dirseklerde destek
    varsayımı. Desteksiz bir hatta moment bundan büyüktür; ``support``
    alanı bunu söyler.
    """
    eksik = [ad for ad, v in (('wall', wall),
                              ('inner_diameter_m', inner_diameter_m),
                              ('fluid_density_kg_m3', fluid_density_kg_m3),
                              ('fluid_temperature_K', fluid_temperature_K),
                              ('route', route)) if v is None]
    if eksik:
        return not_computed('the sustained stress needs a sized wall, the '
                            'fluid and a route', eksik)
    for ad, blok in (('wall', wall), ('route', route)):
        if blok.get('status') != 'computed':
            return not_computed(f"the {ad} was not computed: "
                                f"{blok.get('reason')}", [ad])
    d = require_positive(inner_diameter_m, 'inner_diameter_m', '[m]')
    rho = require_positive(fluid_density_kg_m3, 'fluid_density_kg_m3',
                           '[kg/m^3]')
    n_g = require_non_negative(transverse_load_factor_g,
                               'transverse_load_factor_g', '[g]')
    if user_wall_thickness_mm is None:
        t, kaynak = wall['wall_thickness_selected_mm'] / 1e3, 'computed'
    else:
        t = require_positive(user_wall_thickness_mm,
                             'user_wall_thickness_mm', '[mm]') / 1e3
        kaynak = 'user_input'
    p = wall['design_pressure_bar'] * 1e5
    s_h = wall['allowable_stress_MPa'] * 1e6
    kesit = pipe_section(d, t)
    rec = get_material(wall['material'])
    m_boru = rec['density'] * kesit['metal_area_m2']
    m_sivi = rho * kesit['flow_area_m2']
    w = (m_boru + m_sivi) * n_g * G_0

    r_b = route['bend_radius_m'] if route['elbow_count'] else None
    koseler = route['corners_m']
    aciklik = [math.dist(a, b) for a, b in zip(koseler[:-1], koseler[1:])]
    cevre = p * d / (2.0 * t)
    istasyonlar: List[Dict] = []
    for i, (boy, seg) in enumerate(zip(
            aciklik, [g for g in route['segments']
                      if g['kind'] == 'straight'])):
        r = sustained_stress(kesit, p, fixed_span_moment(w, boy),
                             bend_radius_m=r_b)
        istasyonlar.append({
            'leg': i + 1, 's0_m': seg['s0_m'], 'span_m': boy,
            'hoop_MPa': cevre / 1e6,
            'bending_MPa': r['bending_stress_Pa'] / 1e6,
            'sustained_MPa': r['sustained_stress_Pa'] / 1e6,
            'sustained_SF': s_h / r['sustained_stress_Pa']})
    en_kotu = min(istasyonlar, key=lambda q: q['sustained_SF'])

    boy = route['length_m']
    u = route['anchor_distance_m']
    y = abs(thermal_displacement(wall['material'], fluid_temperature_K, u))
    tarama = flexibility_screen(kesit['outer_diameter_m'], y, boy, u)
    uyarilar = list(wall.get('warnings') or ())
    if t * 1e3 < wall['wall_thickness_required_mm'] * (1.0 - 1e-9):
        uyarilar.append(
            f'the supplied wall {t * 1e3:.3g} mm is thinner than the '
            f"required {wall['wall_thickness_required_mm']:.3g} mm")
    if en_kotu['sustained_SF'] < 1.0:
        uyarilar.append('sustained stress exceeds the allowable on leg '
                        f"{en_kotu['leg']}")
    if tarama['flexibility_required']:
        uyarilar.append('the flexibility screen failed: a formal flexibility '
                        'analysis, a longer loop or a flexible joint is '
                        'needed (not designed here)')
    return {
        'status': 'computed',
        'wall_thickness_mm': t * 1e3,
        'wall_thickness_source': kaynak,
        'wall_thickness_required_mm': wall['wall_thickness_required_mm'],
        'outer_diameter_mm': kesit['outer_diameter_m'] * 1e3,
        'design_pressure_bar': p / 1e5,
        'design_pressure_source': wall.get('design_pressure_source',
                                           'supplied by the caller'),
        'allowable_stress_MPa': s_h / 1e6,
        'hoop_stress_MPa': cevre / 1e6,
        'sustained_stress_MPa': en_kotu['sustained_MPa'],
        'sustained_SF': en_kotu['sustained_SF'],
        'governing_leg': en_kotu['leg'],
        'stations': istasyonlar,
        'line_mass_kg_m': {'pipe': m_boru, 'fluid': m_sivi},
        'transverse_load_factor_g': n_g,
        'support': ('each corner-to-corner leg is treated as a span built in '
                    'at both ends, i.e. a support at every elbow (layout '
                    'assumption). Without those supports the bending moment '
                    'is larger.'),
        'thermal_displacement_mm': y * 1e3,
        'thermal_length_change_mm': 1e3 * thermal_displacement(
            wall['material'], fluid_temperature_K, boy),
        'flexibility_screen': tarama,
        'warnings': uyarilar,
        'not_modelled': dict(NOT_MODELLED),
        '_basis': B313_SOURCE,
    }
