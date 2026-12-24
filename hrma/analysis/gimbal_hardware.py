"""Gimbal donanımı boyutlandırması (V35 BESLEME, G1-G5).

``gimbal_mount`` yük resultantlarını verir ve gerilme HESAPLAMAZ; bu modül
o yüklerden pim, kulak, montaj halkası kesiti, cıvata ve aktüatör çapını
çıkarır. Yük denklemleri burada yeniden yazılmaz.

Kaynaklar
---------
Kulak ve pim — AFFDL-TR-69-42, "Stress Analysis Manual" (AD0759199),
Böl. 9 (metin 22 Aralık 2026'da okundu; OCR bozuk yerler §9.6 çözümlü
örneğiyle doğrulandı)::

    kulak yatak     P = K·(a/D)·F·D·t       a = e - D/2       (9-1a, 9-3)
    net kesit       P = K_n·F·(w - D)·t                       (9-4, 9-6)
                    F = min(F_tu, 1,304·F_ty)
    pim kesmesi     P = (π/2)·d²·F_su       (çift kesme)      (9-12)
    pim eğilmesi    M = (P/2)·(t1/2 + t2/4 + g)               (9-13)
                    M_u = (π/32)·k_b·d³·F_tu                  (9-14)

  K ve K_n eğrilerden okunur; eğriler sayısallaştırılmadı. Bu yüzden kulak
  biçimi örneğin biçimine SABİTLENİR (e/D = 1,25; w/D = 2,5) ve örnekteki
  tek okuma kullanılır: K = 1,46, K_n = 0,74 (2024-T351). K_n malzemeye
  bağlıdır; başka alaşımda yaklaşıktır.

  Boyutlandırmada pim ELASTİK tutulur (k_b = 1, akmaya göre); kesme
  dayanımı von Mises ile 0,577·S'dir.

Gimbal tipi ve yatak basıncı — Huzel & Huang, NASA SP-125 (1967) §9.6,
s. 379-381 (yerel metinden okundu): halka tipi 20 000 lb itkiye kadar ve
~10 000 psi; haç tipi 200 000 lb'ye kadar ve 15 000-20 000 psi; daha büyük
motorda küresel yuva (24 000-28 000 psi). Pim-kulak modeli küresel yuvayı
TEMSİL ETMEZ; itki 200 000 lb'yi aşınca bu yazılır.

Halka kesiti ve aktüatör silindiri temel mukavemet ve p·A bağıntısıdır.
Aktüatör için NASA SP-8090 açılamadı (KAYNAK DOĞRULANMADI).

Kullanıcıya görünen metinler İngilizcedir; geçersiz sayı ValueError, eksik
girdi ``not_computed`` kaydıdır.
"""

import math
from typing import Dict, List, Optional

from scipy.optimize import brentq

from hrma.analysis._input_guards import (require_non_negative,
                                         require_positive,
                                         require_whole_number)
from hrma.analysis.bolted_joint import (CLOSURE_JOINT_DEFAULTS,
                                        PROOF_SF_ACCEPTANCE_LIMIT,
                                        SEPARATION_SF_ACCEPTANCE_LIMIT,
                                        THREAD_STRESS_AREA_MM2,
                                        BoltedJointAnalyzer)
from hrma.analysis.feed_route import not_computed
from hrma.analysis.gimbal_mount import (analyze_gimbal_mount,
                                        resultant_gimbal_angle_deg)
from hrma.analysis.water_hammer import MAWP_YIELD_SAFETY_FACTOR
from hrma.constants import G_0, LB_KG, PA_PER_PSI
from hrma.data.materials_db import canonical_name, get_material

__all__ = [
    'GIMBAL_BEARING_PRACTICE',
    'LUG_SHAPE',
    'NOT_MODELLED',
    'gimbal_load_cases',
    'lug_design_strength',
    'lug_bearing_capacity',
    'lug_net_section_capacity',
    'pin_shear_capacity',
    'pin_bending_moment',
    'pin_bending_capacity',
    'size_pin_and_lugs',
    'size_mount_ring',
    'select_ring_bolts',
    'size_actuator_envelope',
    'size_gimbal_hardware',
]

_LBF_N = LB_KG * G_0

#: NASA SP-125 §9.6: tip -> (itki üst sınırı [N] ya da None, tasarım yatak
#: basıncı alt ve üst ucu [Pa], izdüşüm alanı başına).
GIMBAL_BEARING_PRACTICE = {
    'ring': (20e3 * _LBF_N, 10e3 * PA_PER_PSI, 10e3 * PA_PER_PSI),
    'cross': (200e3 * _LBF_N, 15e3 * PA_PER_PSI, 20e3 * PA_PER_PSI),
    'socket': (None, 24e3 * PA_PER_PSI, 28e3 * PA_PER_PSI),
}

#: Kulak biçimi ve ona ait katsayılar — AFFDL-TR-69-42 §9.6 dişi kulağı.
#: Biçim ile katsayı AYRILMAZ: katsayılar yalnız bu e/D ve w/D'de okundu.
LUG_SHAPE = {
    'edge_ratio': 1.25,      # e/D (delik merkezinden uca)
    'width_ratio': 2.5,      # w/D
    'bearing_k': 1.46,       # Şekil 9-2 okuması (örnekte verilen)
    'net_section_k': 0.74,   # Şekil 9-4 okuması (örnekte verilen, 2024-T351)
}
#: Akması düşük alaşımda çekme yerine kullanılan sınır: 1,304·F_ty.
LUG_YIELD_CAP = 1.304
#: Örnekteki kulak arası boşluk oranı (0,10 in / 0,75 in pim); varsayılan
#: boşluk kuralı olarak kullanılır, hesap değildir.
LUG_GAP_RATIO = 0.10 / 0.75
#: von Mises kesme oranı.
SHEAR_RATIO = 1.0 / math.sqrt(3.0)
#: Halka kesitinin yükseklik/genişlik oranı (şekil varsayımı, kaynaksız).
RING_HEIGHT_TO_WIDTH = 2.0
#: Silindir gövde boyu = strok + 2·çap (yerleşim varsayımı, kaynaksız).
ACTUATOR_BODY_BORES = 2.0

NOT_MODELLED = {
    'spherical_bearing': (
        'Socket-type (spherical) gimbal bearings are NOT modelled: this is '
        'a pin-and-lug (ring or cross type) sizing.'),
    'lug_oblique_load': (
        'Oblique and transverse lug loading is NOT combined; the full pivot '
        'reaction is applied along the lug axis.'),
    'fatigue_and_wear': (
        'Fatigue, fretting, lubrication, bearing wear and galling are NOT '
        'modelled.'),
    'ring_curvature': (
        'Curved-beam and torsional effects in the mount ring are NOT '
        'modelled: one rectangular section carries the whole ring-plane '
        'load.'),
    'fitting_factor': (
        'No separate fitting factor is applied on top of the safety '
        'factor.'),
    'actuator_details': (
        'Rod area, seals, end fittings, buckling, servo-valve flow and '
        'dynamics of the actuator are NOT modelled.'),
}


# ===========================================================================
# G1 — yük durumları
# ===========================================================================
def gimbal_load_cases(*, thrust_N: Optional[float] = None,
                      gimbal_angle_deg: Optional[float] = None,
                      actuator_arm_m: Optional[float] = None,
                      yaw_angle_deg: Optional[float] = None,
                      engine_inertia_kg_m2: Optional[float] = None,
                      slew_acceleration_deg_s2: Optional[float] = None,
                      **mount_inputs) -> Dict:
    """Nominal, tek eksen, köşe ve savurma yük durumları.

    Pivot tepkisi itki vektörünün büyüklüğü ile aktüatör kuvvetinin
    TOPLAMIDIR (üçgen eşitsizliğinin üst sınırı): aktüatörün doğrultusu
    bilinmediği için vektörel toplam yazılmaz.
    """
    eksik = [ad for ad, v in (('thrust_N', thrust_N),
                              ('gimbal_angle_deg', gimbal_angle_deg),
                              ('actuator_arm_m', actuator_arm_m))
             if v is None]
    if eksik:
        return not_computed('the gimbal loads need the thrust, the gimbal '
                            'angle and the actuator arm', eksik)
    durumlar = [('nominal', 0.0, {}), ('single_axis_max',
                                       gimbal_angle_deg, {})]
    atlanan: List[Dict] = []
    aci = gimbal_angle_deg
    if yaw_angle_deg is None:
        atlanan.append({'name': 'corner', 'reason': 'single-axis gimbal: no '
                        'yaw angle was supplied'})
    else:
        aci = resultant_gimbal_angle_deg(gimbal_angle_deg, yaw_angle_deg)
        durumlar.append(('corner', aci, {}))
    if engine_inertia_kg_m2 is None or slew_acceleration_deg_s2 is None:
        atlanan.append({'name': 'slew', 'reason': 'the engine inertia about '
                        'the pivot and the slew acceleration are both '
                        'needed'})
    else:
        durumlar.append(('slew', aci, {
            'engine_inertia_kg_m2': engine_inertia_kg_m2,
            'slew_acceleration_deg_s2': slew_acceleration_deg_s2}))
    satirlar = []
    for ad, delta, ek in durumlar:
        r = analyze_gimbal_mount(thrust_N=thrust_N, gimbal_angle_deg=delta,
                                 actuator_arm_m=actuator_arm_m,
                                 **mount_inputs, **ek)
        itki = math.hypot(r['thrust']['axial_N'], r['thrust']['side_N'])
        akt = float(r['actuator']['force_total_N'])
        moment_var = not any(v.get('field') == 'bending_moment_N_m'
                             and v.get('status') == 'not_evaluated'
                             for v in r['validity'])
        satirlar.append({
            'name': ad, 'gimbal_angle_deg': float(delta),
            'thrust_axial_N': r['thrust']['axial_N'],
            'side_N': r['thrust']['side_N'],
            'actuator_force_N': akt,
            'actuator_force_each_N': float(r['actuator']['force_each_N']),
            'pivot_reaction_N': itki + akt,
            'ring_axial_N': r['mount_ring']['axial_N'],
            'ring_shear_N': r['mount_ring']['shear_N'],
            'ring_moment_N_m': (r['mount_ring']['bending_moment_N_m']
                                if moment_var else None),
            'max_bolt_tension_N': (
                None if r['bolts'] is None
                else r['bolts']['max_tension_if_axial_is_tensile_N']),
            'stroke_full_travel_m': r['actuator'][
                'stroke_full_travel_arc_m'],
            'moment_budget_N_m': r['moment_budget']['total_N_m']})
    return {'status': 'computed', 'load_cases': satirlar,
            'not_evaluated': atlanan}


# ===========================================================================
# G2 / G3 — kulak ve pim kapasiteleri
# ===========================================================================
def lug_design_strength(ultimate_Pa: float, yield_Pa: float) -> float:
    """F = min(F_tu, 1,304·F_ty)."""
    return min(require_positive(ultimate_Pa, 'ultimate_Pa', '[Pa]'),
               LUG_YIELD_CAP * require_positive(yield_Pa, 'yield_Pa',
                                                '[Pa]'))


def lug_bearing_capacity(diameter_m: float, thickness_m: float,
                         strength_Pa: float) -> float:
    """Kulağın yatak/kesme-yırtılma yükü [N], ``LUG_SHAPE`` biçiminde."""
    a_oran = LUG_SHAPE['edge_ratio'] - 0.5
    return (LUG_SHAPE['bearing_k'] * a_oran * strength_Pa * diameter_m
            * thickness_m)


def lug_net_section_capacity(diameter_m: float, thickness_m: float,
                             strength_Pa: float) -> float:
    """Kulağın net kesit çekme yükü [N], ``LUG_SHAPE`` biçiminde."""
    return (LUG_SHAPE['net_section_k'] * strength_Pa * thickness_m
            * diameter_m * (LUG_SHAPE['width_ratio'] - 1.0))


def pin_shear_capacity(diameter_m: float, shear_strength_Pa: float) -> float:
    """Çift kesmede pimin kesme yükü [N]: (π/2)·d²·F_su."""
    return math.pi / 2.0 * diameter_m ** 2 * shear_strength_Pa


def pin_bending_moment(load_N: float, outer_lug_m: float, inner_lug_m: float,
                       gap_m: float) -> float:
    """Pimdeki en büyük moment [N·m]: (P/2)·(t1/2 + t2/4 + g)."""
    return load_N / 2.0 * (outer_lug_m / 2.0 + inner_lug_m / 4.0 + gap_m)


def pin_bending_capacity(diameter_m: float, strength_Pa: float,
                         outer_lug_m: float, inner_lug_m: float,
                         gap_m: float, plastic_factor: float = 1.0) -> float:
    """Pim eğilmesinin izin verdiği yük [N]; ``plastic_factor`` = k_b."""
    m_u = math.pi / 32.0 * plastic_factor * diameter_m ** 3 * strength_Pa
    return m_u / pin_bending_moment(1.0, outer_lug_m, inner_lug_m, gap_m)


def size_pin_and_lugs(*, pivot_reaction_N: Optional[float] = None,
                      pin_material: Optional[str] = None,
                      lug_material: Optional[str] = None,
                      safety_factor: float = MAWP_YIELD_SAFETY_FACTOR,
                      pins_sharing_load: int = 1,
                      gimbal_type: str = 'cross',
                      bearing_pressure_Pa: Optional[float] = None,
                      lug_gap_mm: Optional[float] = None) -> Dict:
    """Pivot tepkisinden pim çapı ve kulak kalınlıkları.

    Pim çatalda çift kesmededir: iç kulak ``t2``, her dış kulak yükün
    yarısını taşıdığı için ``t1 = t2/2``. Kulak kalınlığı dört koşulun en
    büyüğüdür: yatak-yırtılma, net kesit, düz kesme-yırtılma ve hareketli
    yüzeyin tasarım yatak basıncı (SP-125). Pim çapı kesme ve eğilmenin
    büyüğüdür.

    ``pins_sharing_load`` = 1 tutucudur: eksendeki iki pimden biri bütün
    tepkiyi taşır. Eşit paylaşım biliniyorsa 2 verilir.
    """
    eksik = [ad for ad, v in (('pivot_reaction_N', pivot_reaction_N),
                              ('pin_material', pin_material),
                              ('lug_material', lug_material)) if v is None]
    if eksik:
        return not_computed('the pin and lugs need the pivot reaction and '
                            'both materials', eksik)
    for ad, v in (('pin_material', pin_material),
                  ('lug_material', lug_material)):
        if canonical_name(v) is None:
            return not_computed(f"material '{v}' is not in the material "
                                'database', [ad])
    if gimbal_type not in ('ring', 'cross'):
        return not_computed("only 'ring' and 'cross' gimbals are pin-and-lug "
                            f"designs (got '{gimbal_type}')",
                            ['gimbal_type'])
    r = require_positive(pivot_reaction_N, 'pivot_reaction_N', '[N]')
    sf = require_positive(safety_factor, 'safety_factor', '[-]')
    n = require_whole_number(pins_sharing_load, 'pins_sharing_load', '[-]')
    if n not in (1, 2):
        raise ValueError('pins_sharing_load must be 1 or 2')
    itki_siniri, p_alt, _ = GIMBAL_BEARING_PRACTICE[gimbal_type]
    p_yatak = (p_alt if bearing_pressure_Pa is None
               else require_positive(bearing_pressure_Pa,
                                     'bearing_pressure_Pa', '[Pa]'))
    pim, kulak = get_material(pin_material), get_material(lug_material)
    s_pim = float(pim['yield_strength'])
    f_kulak = lug_design_strength(float(kulak['ultimate_strength']),
                                  float(kulak['yield_strength']))
    yuk = r / n
    kenar = LUG_SHAPE['edge_ratio'] - 0.5

    def ic_kulak(d):
        """Pim çapına göre iç kulak kalınlığı ve yöneten koşul."""
        t = {
            'bearing_tearout': sf * yuk / lug_bearing_capacity(
                d, 1.0, f_kulak),
            'net_section': sf * yuk / lug_net_section_capacity(
                d, 1.0, f_kulak),
            'shear_out': sf * yuk / (2.0 * kenar * d * SHEAR_RATIO
                                     * f_kulak),
            'bearing_pressure': yuk / (p_yatak * d)}
        yoneten = max(t, key=lambda q: t[q])
        return t[yoneten], yoneten

    def bosluk(d):
        return (LUG_GAP_RATIO * d if lug_gap_mm is None
                else require_non_negative(lug_gap_mm, 'lug_gap_mm',
                                          '[mm]') / 1e3)

    def egilme_fazlasi(d):
        t2, _ = ic_kulak(d)
        return pin_bending_capacity(d, s_pim, t2 / 2.0, t2, bosluk(d)) / (
            sf * yuk) - 1.0

    d_kesme = math.sqrt(2.0 * sf * yuk / (math.pi * SHEAR_RATIO * s_pim))
    # Kapasite çapla artar (t2 ∝ 1/d); kök kesme çapından büyütülerek
    # kuşatılır.
    if egilme_fazlasi(d_kesme) >= 0.0:
        d, yoneten = d_kesme, 'shear'
    else:
        ust = 2.0 * d_kesme
        while egilme_fazlasi(ust) < 0.0:
            ust *= 2.0
        d = brentq(egilme_fazlasi, d_kesme, ust, xtol=1e-14, rtol=1e-12)
        yoneten = 'bending'
    t2, kulak_yoneten = ic_kulak(d)
    g = bosluk(d)
    uyarilar = []
    if r > itki_siniri:
        uyarilar.append(
            f'the pivot reaction {r / 1e3:.4g} kN is above the thrust range '
            f'of {gimbal_type}-type gimbals in NASA SP-125 '
            f'({itki_siniri / 1e3:.4g} kN); such engines use a larger '
            'gimbal type')
    return {
        'status': 'computed',
        'load_per_pin_N': yuk,
        'pins_sharing_load': n,
        'safety_factor_required': sf,
        'pin': {
            'diameter_mm': d * 1e3, 'material': canonical_name(pin_material),
            'governing': yoneten,
            'shear_SF': pin_shear_capacity(d, SHEAR_RATIO * s_pim) / yuk,
            'bending_SF': pin_bending_capacity(d, s_pim, t2 / 2.0, t2, g)
            / yuk},
        'lug': {
            'material': canonical_name(lug_material),
            'governing': kulak_yoneten,
            'inner_thickness_mm': t2 * 1e3,
            'outer_thickness_mm': t2 * 1e3 / 2.0,
            'width_mm': LUG_SHAPE['width_ratio'] * d * 1e3,
            'edge_distance_mm': LUG_SHAPE['edge_ratio'] * d * 1e3,
            'gap_mm': g * 1e3,
            'design_strength_MPa': f_kulak / 1e6,
            'bearing_SF': lug_bearing_capacity(d, t2, f_kulak) / yuk,
            'net_section_SF': lug_net_section_capacity(d, t2, f_kulak) / yuk,
            'shear_out_SF': (2.0 * kenar * d * t2 * SHEAR_RATIO * f_kulak
                             / yuk),
            'bearing_pressure_MPa': yuk / (d * t2) / 1e6,
            'bearing_pressure_limit_MPa': p_yatak / 1e6},
        'declared': [
            {'rule': 'lug_shape', 'kind': 'source',
             'basis': ('e/D = 1.25, w/D = 2.5 with the coefficients of the '
                       'worked example in AFFDL-TR-69-42 sec. 9.6; the net '
                       'section factor was read for 2024-T351 and is '
                       'approximate for other alloys')},
            {'rule': 'lug_gap', 'kind': ('assumed' if lug_gap_mm is None
                                         else 'user'),
             'basis': 'gap / pin diameter = 0.133, the ratio of the same '
                      'example'},
            {'rule': 'pins_sharing_load',
             'kind': 'assumed' if n == 1 else 'user',
             'basis': '1 = one pin of the pair carries the whole reaction'}],
        'warnings': uyarilar,
    }


# ===========================================================================
# G4a — montaj halkası ve cıvatalar
# ===========================================================================
def _ring_stress(b: float, n: float, v: float, m: float,
                 h: Optional[float] = None):
    h = RING_HEIGHT_TO_WIDTH * b if h is None else h
    alan = b * h
    s = n / alan + 6.0 * m / (b * h * h)
    tau = 1.5 * v / alan
    # Eğilme uçta, kayma ortada en büyüktür; ikisi tutucu olarak birlikte.
    return math.sqrt(s * s + 3.0 * tau * tau)


def size_mount_ring(*, axial_N: float, shear_N: float,
                    moment_N_m: Optional[float], material: Optional[str],
                    safety_factor: float = MAWP_YIELD_SAFETY_FACTOR,
                    max_width_mm: Optional[float] = None) -> Dict:
    """Montaj halkasının dikdörtgen kesiti (h = 2b). ``max_width_mm``: yer
    bundan geniş kesite yetmiyorsa genişlik ona sabitlenir, yükseklik aynı
    emniyeti verecek kadar artar.

    Halka düzlemindeki bütün N, V, M TEK kesite yüklenir; halkanın iki
    koldan taşıması sayılmaz (tutucu).
    """
    eksik = [ad for ad, d in (('ring_offset_m', moment_N_m),
                              ('ring_material', material)) if d is None]
    if eksik:
        return not_computed('the ring section needs the ring moment (ring '
                            'offset from the pivot) and a material', eksik)
    if canonical_name(material) is None:
        return not_computed(f"material '{material}' is not in the material "
                            'database', ['ring_material'])
    n = require_positive(axial_N, 'axial_N', '[N]')
    v = require_non_negative(shear_N, 'shear_N', '[N]')
    m = require_non_negative(moment_N_m, 'moment_N_m', '[N.m]')
    sf = require_positive(safety_factor, 'safety_factor', '[-]')
    s = float(get_material(material)['yield_strength']) / sf
    b0 = math.sqrt(n / (RING_HEIGHT_TO_WIDTH * s))
    ust = 2.0 * b0
    while _ring_stress(ust, n, v, m) > s:
        ust *= 2.0
    b = (b0 if _ring_stress(b0, n, v, m) <= s else
         brentq(lambda q: _ring_stress(q, n, v, m) / s - 1.0, b0, ust,
                xtol=1e-14, rtol=1e-12))
    if max_width_mm is not None and b * 1e3 > max_width_mm > 0.0:
        w, h0 = max_width_mm / 1e3, RING_HEIGHT_TO_WIDTH * b
        ust = 2.0 * h0
        while _ring_stress(w, n, v, m, ust) > s:
            ust *= 2.0
        h = brentq(lambda q: _ring_stress(w, n, v, m, q) / s - 1.0, h0, ust,
                   xtol=1e-14, rtol=1e-12)
        return {
            'status': 'computed', 'material': canonical_name(material),
            'width_mm': w * 1e3, 'height_mm': h * 1e3,
            'von_mises_MPa': _ring_stress(w, n, v, m, h) / 1e6,
            'yield_SF': s * sf / _ring_stress(w, n, v, m, h),
            '_basis': ('one rectangular section as wide as the free land of '
                       'the mating face carries the whole ring-plane axial '
                       'load, shear and moment; its height is found from the '
                       'same peak stress'),
        }
    return {
        'status': 'computed', 'material': canonical_name(material),
        'width_mm': b * 1e3, 'height_mm': RING_HEIGHT_TO_WIDTH * b * 1e3,
        'von_mises_MPa': _ring_stress(b, n, v, m) / 1e6,
        'yield_SF': s * sf / _ring_stress(b, n, v, m),
        '_basis': ('one rectangular section (h = 2b, assumed) carries the '
                   'whole ring-plane axial load, shear and moment; peak '
                   'bending and peak shear stress are combined'),
    }


def select_ring_bolts(*, bolt_tension_N: Optional[float],
                      bolt_count: Optional[int],
                      grip_length_mm: Optional[float],
                      member_material: Optional[str],
                      property_class: str
                      = CLOSURE_JOINT_DEFAULTS['property_class']) -> Dict:
    """En yüklü cıvataya göre en küçük standart boy (``bolted_joint``)."""
    eksik = [ad for ad, v in (('bolt_tension_N', bolt_tension_N),
                              ('bolt_count', bolt_count),
                              ('grip_length_mm', grip_length_mm),
                              ('member_material', member_material))
             if v is None]
    if eksik:
        return not_computed('the bolts need the bolt circle loads, the bolt '
                            'count, the grip length and the clamped '
                            'material', eksik)
    f = require_non_negative(bolt_tension_N, 'bolt_tension_N', '[N]')
    n = require_whole_number(bolt_count, 'bolt_count', '[-]')
    for boy in sorted(THREAD_STRESS_AREA_MM2,
                      key=lambda q: THREAD_STRESS_AREA_MM2[q]):
        # Bütün cıvatalar en yüklüsü kadar yüklü sayılır.
        r = BoltedJointAnalyzer(
            size=boy, property_class=property_class, bolt_count=n,
            grip_length_mm=grip_length_mm,
            member_material=member_material).analyze(
                external_axial_load_n=f * n)
        sf = r['safety_factors']
        akma, acilma = sf['proof_SF_min'], sf['separation_factor_n0_min']
        if (akma >= PROOF_SF_ACCEPTANCE_LIMIT
                and acilma >= SEPARATION_SF_ACCEPTANCE_LIMIT):
            return {'status': 'computed', 'size': boy,
                    'property_class': property_class, 'bolt_count': n,
                    'bolt_tension_N': f, 'proof_SF_min': akma,
                    # Çekme yoksa ayrılma sayısı sonsuzdur; JSON'a yazılmaz.
                    'separation_SF_min': (acilma if math.isfinite(acilma)
                                          else None),
                    '_basis': ('smallest ISO coarse-thread size that passes '
                               'the bolted_joint proof and separation '
                               'checks with every bolt at the highest bolt '
                               'load; bolt shear is not included')}
    return not_computed('no size from M4 to M24 passes the proof and '
                        'separation checks: use more bolts or a higher '
                        'property class', ['bolt_count'])


# ===========================================================================
# G5 — aktüatör zarfı
# ===========================================================================
def size_actuator_envelope(*, force_N: Optional[float],
                           stroke_m: Optional[float],
                           supply_pressure_bar: Optional[float] = None
                           ) -> Dict:
    """Hidrolik silindir iç çapı: p·A = F. Kuvvet ya da basınç yoksa çap YOK."""
    eksik = [ad for ad, v in (('force_N', force_N), ('stroke_m', stroke_m),
                              ('actuator_supply_pressure_bar',
                               supply_pressure_bar)) if v is None]
    if eksik:
        return not_computed('the actuator bore needs the force, the stroke '
                            'and a hydraulic supply pressure', eksik,
                            bore_mm=None)
    f = require_non_negative(force_N, 'force_N', '[N]')
    strok = require_non_negative(stroke_m, 'stroke_m', '[m]')
    p = require_positive(supply_pressure_bar, 'actuator_supply_pressure_bar',
                         '[bar]') * 1e5
    if f == 0.0:
        return not_computed('the moment budget is empty, so the actuator '
                            'force is zero and no bore can be sized',
                            ['thrust_offset_m'], bore_mm=None)
    cap = math.sqrt(4.0 * f / (math.pi * p))
    return {
        'status': 'computed', 'force_N': f, 'bore_mm': cap * 1e3,
        'stroke_mm': strok * 1e3,
        'cylinder_length_mm': (strok + ACTUATOR_BODY_BORES * cap) * 1e3,
        '_basis': ('full supply pressure on the full bore area (no rod '
                   'area, no pressure margin): the smallest possible bore. '
                   'Body length = stroke + 2 bores is a layout assumption'),
    }


# ===========================================================================
# Uçtan uca
# ===========================================================================
def size_gimbal_hardware(*, pin_material: Optional[str] = None,
                         lug_material: Optional[str] = None,
                         ring_material: Optional[str] = None,
                         safety_factor: float = MAWP_YIELD_SAFETY_FACTOR,
                         pins_sharing_load: int = 1,
                         gimbal_type: str = 'cross',
                         bearing_pressure_Pa: Optional[float] = None,
                         lug_gap_mm: Optional[float] = None,
                         bolt_grip_length_mm: Optional[float] = None,
                         bolt_property_class: str
                         = CLOSURE_JOINT_DEFAULTS['property_class'],
                         actuator_supply_pressure_bar: Optional[
                             float] = None,
                         **load_inputs) -> Dict:
    """Yük durumlarından donanım ölçülerine tam zincir.

    ``load_inputs`` :func:`gimbal_load_cases`'e gider (itki, açı, kol, halka
    uzaklığı, cıvata dairesi, moment kaynakları). Bir kalemin girdisi
    eksikse yalnız o kalem ``not_computed`` olur.
    """
    yukler = gimbal_load_cases(**load_inputs)
    if yukler['status'] != 'computed':
        return yukler
    satirlar = yukler['load_cases']

    def en_kotu(alan):
        dolu = [q for q in satirlar if q[alan] is not None]
        return max(dolu, key=lambda q: q[alan]) if dolu else None

    pivot = en_kotu('pivot_reaction_N')
    pim = size_pin_and_lugs(
        pivot_reaction_N=pivot['pivot_reaction_N'],
        pin_material=pin_material, lug_material=lug_material,
        safety_factor=safety_factor, pins_sharing_load=pins_sharing_load,
        gimbal_type=gimbal_type, bearing_pressure_Pa=bearing_pressure_Pa,
        lug_gap_mm=lug_gap_mm)
    # Halka: her durum ayrı boyutlanır, en geniş kesit seçilir (N ve M aynı
    # durumda en büyük olmayabilir).
    halkalar = [(q['name'], size_mount_ring(
        axial_N=q['ring_axial_N'], shear_N=q['ring_shear_N'],
        moment_N_m=q['ring_moment_N_m'], material=ring_material,
        safety_factor=safety_factor)) for q in satirlar]
    hesaplanan = [h for h in halkalar if h[1]['status'] == 'computed']
    if hesaplanan:
        ad, halka = max(hesaplanan, key=lambda h: h[1]['width_mm'])
        halka = {**halka, 'load_case': ad}
    else:
        halka = halkalar[-1][1]
    civata = en_kotu('max_bolt_tension_N')
    civatalar = select_ring_bolts(
        bolt_tension_N=None if civata is None
        else civata['max_bolt_tension_N'],
        bolt_count=load_inputs.get('bolt_count'),
        grip_length_mm=bolt_grip_length_mm, member_material=ring_material,
        property_class=bolt_property_class)
    akt = en_kotu('actuator_force_N')
    zarf = size_actuator_envelope(
        force_N=akt['actuator_force_each_N'],
        stroke_m=max(q['stroke_full_travel_m'] for q in satirlar),
        supply_pressure_bar=actuator_supply_pressure_bar)
    return {
        'status': 'computed',
        'load_cases': satirlar,
        'load_cases_not_evaluated': yukler['not_evaluated'],
        'governing_pivot_case': pivot['name'],
        'pin_and_lugs': pim,
        'mount_ring': halka,
        'bolts': civatalar,
        'actuator': zarf,
        'warnings': list(pim.get('warnings') or ()),
        'not_modelled': dict(NOT_MODELLED),
    }
