"""Cıvatalı flanş birleşimleri: ön kapak ↔ kasa, arka tutucu ↔ kasa ↔ nozul,
sıvıda kafa ve (istenirse) kamara–nozul flanşı (V308 parça FLANS; CAD v2 B1
§3.2; F-CAD-2 flanş kalınlığı, F-CAD-3 cıvata boyutlandırması).

Yöntem (kaynaklar ``SOURCES``ta; denklem numaraları NASA SP-125)
-----------------------------------------------------------------
Yük: ``F_ayırıcı = p_tasarım * (pi/4) * D_conta^2``; conta O-ring yuvasının
DIŞ çapı alınır (basınç yuvayı doldurur). O-ring kendinden sızdırmazdır:
conta oturma terimi F4 = 0. Flanş katsayısı ``n`` (dış kenar teması, Denk.
9-6) cıvata yükünü ``F1 = (F2 + F3 + F4)/(1 - n)`` ile artırır.

Flanş halkası (Denk. 9-11 … 9-18): birim çevre momenti ``M_t`` ile burulan
halka, köşe gerilmesi ``S_z = M_t D^2 z/(2 D_i I)``. Kitaptan iki muhafazakâr
sapma: kesit delik çapı kadar eksiltilir ve boru cidarının halkaya yardımı
sayılmaz. ``M_t`` n küçüldükçe büyüdüğü için n bandının ALT ucuyla, cıvata
yükü kitabın örnek değeriyle hesaplanır.

Boru–flanş geçişi: halka dönmesinin boruya verdiği eğilme (uzun silindir
kabuğu, uçta öteleme yok), basınç genleşmesinin engellenmesi ve eksenel
membran. İki sınır: membran + dönme eğilmesi ``<= 1,5 S`` (ASME VIII-1 Ek 2,
2-8: boyun eksenel gerilmesi; ``S = sigma_y/SF``) ve hepsinin toplamı ``<= 3
S_m`` (ASME VIII-2 Bölüm 5, birincil + ikincil gerilme; ``S_m = min(sigma_u/3,
sigma_y/1,5)``, sabitler deponun ``structural_analysis`` tanımından). İkincil
gerilme akmayla kendini sınırladığı için ikinci sınıra SF ayrıca uygulanmaz.

Düz kapak: ASME VIII-1 UG-34 cıvata momentli terim,
``t = d sqrt(C p/S + 1,9 W h_G/(S d^3))``, C = 0,30 (deponun
``structural_analysis`` tanımında bu terim yoktur). Yayımlanan düz kapak
kalınlığının ALTINA inilmez.

Kafada enjektör kubbesi (L02 / H04) varsa düz kapak yerine kubbenin ağzına
kaynaklı ikinci bir flanş halkası boyutlanır (aynı halka hesabı, kubbe cidarı
ve malzemesiyle). Aynı yol sıvıda nozul giriş flanşında kullanılır.

Nozul tutucu: delikli dairesel plaka (cıvata dairesinde basit mesnet, nozul
oturma konisinin alan ağırlıklı orta yarıçapında halka yükü).

Cıvatalar: Shigley Böl. 8 + NASA-STD-5020A §6.2 ön yük saçılımı
(``bolted_joint``ten ithal rijitlik ve sınıf dayanımları). Ön yük, pul altı
ezilmesi izin vermiyorsa ``0,75 F_p``nin ALTINA çekilir; üyelerden biri
belirgin yumuşaksa (ör. CuCrZr kapak) o yüze öteki üyenin malzemesinden bir
yük yayma halkası konur. Bütün ölçütleri
sağlayan boylar arasında EN HAFİF birleşim seçilir (hibrit ve katı; 3.1.0):
SP-125 s. 363 küçük çaplı, yüksek dayanımlı cıvata ister, çünkü büyük cıvata
çemberi ve flanşı büyütür. 3.1.0'dan önce "dayanımın istediği sayı
sızdırmazlık adımının (``P_s = 2 d + T``, Denk. 9-8) istediğini geçmesin"
koşulu vardı: az sayıda BÜYÜK cıvata seçiyordu (örnek hibrit baş 8 x M22,
flanş 250 mm; aynı ölçütleri 12 x M16 ve 218 mm de sağlar). Üç motor türü de
bu kuralı kullanır (``JOINT_SELECTION``; sıvı 24 Ara 2026'da geçti).

Cıvata sıcaklığı (3.1.0 Y1): halkanın metal sıcaklığı biliniyorsa
(``joint_temperature``) cıvata da o sıcaklıktadır; kanıt, akma ve kopma
gerilmesi onunla düşer. 300 °C üstünde karbon çeliği sınıfları elenir, sıradaki
sınıf Inconel 718'dir (``IN718``); o da yetmiyorsa birleşim nedeniyle birlikte
boyutlandırılmaz. Sıcaklık yayımlanmayan birleşimde sayı değişmez, kayıt bunu
yazar (``bolt_temperature.reason``).

Kullanıcıya görünen metinler İngilizce'dir.
"""

import math
from typing import Dict, List, Optional, Sequence, Tuple

from hrma.analysis import joint_temperature as jt
from hrma.analysis import part_aft_ring as ar
from hrma.analysis import part_retention as pr
from hrma.analysis import bolted_joint as _bj
from hrma.analysis.bolted_joint import (BOLT_AMBIENT_MAX_K,
                                        CLOSURE_JOINT_DEFAULTS,
                                        HOT_BOLT_CLASS, HOT_BOLT_MATERIAL,
                                        PROOF_SF_ACCEPTANCE_LIMIT,
                                        BoltedJointAnalyzer,
                                        bolt_strength_factors,
                                        bolt_temperature_limit_k,
                                        ring_flange_prying)
from hrma.analysis.structural_analysis import (ASME_SHAKEDOWN_MULTIPLIER,
                                               ASME_SM_UTS_DIVISOR,
                                               ASME_SM_YIELD_DIVISOR)
from hrma.data import large_fasteners as ft

#: Baş yatak yüzü ve orta geçme deliği: ``bolted_joint`` (M4-M24) + büyükler.
BOLT_BEARING_FACE_DIAMETER_MM = {**_bj.BOLT_BEARING_FACE_DIAMETER_MM,
                                 **ft.BOLT_BEARING_FACE_DIAMETER_MM}
BOLT_CLEARANCE_HOLE_DIAMETER_MM = {**_bj.BOLT_CLEARANCE_HOLE_DIAMETER_MM,
                                   **ft.BOLT_CLEARANCE_HOLE_DIAMETER_MM}

__all__ = ['size_parts', 'design_joint', 'joint_prying', 'hh_bolt_load', 'hh_ring_moment',
           'hh_ring_stress', 'hh_ring_rotation', 'evaluate_bolts']

GENERATOR_ID = 'hrma.analysis.part_flange_joint.size_parts'

# --- Yöntem katsayıları (kaynaklı) -----------------------------------------
#: Flanş katsayısı n (Denk. 9-6): cıvata yükü için SP-125 örnek 9-1 değeri;
#: halka momenti için bandın (0,1 … 0,8; s. 362) alt ucu.
FLANGE_FACTOR_BOLTS = 0.3
FLANGE_FACTOR_MOMENT = 0.1
#: Kaldıraç seçeneği (``context['flange_prying']``): ``None`` → sabit
#: FLANGE_FACTOR_BOLTS; ``'ring_compatibility'`` → n geometriden
#: (``bolted_joint.ring_flange_prying``), sabitten küçükse sabit geçer.
PRYING_MODELS = (None, 'ring_compatibility')
#: n ↔ boyut yinelemesi: n bu payla durur, en çok bu kadar tur.
PRYING_FACTOR_TOL = 0.005
PRYING_MAX_PASSES = 12
#: ASME VIII-1 UG-34 cıvatalı düz kapak katsayıları.
UG34_C = 0.30
UG34_MOMENT_COEFFICIENT = 1.9
#: Pul altı yük yayılımı: d_wa = d_w + 1,6 h (VDI 2230 Blatt 1).
WASHER_SPREAD_FACTOR = 1.6
#: Boyun eksenel gerilmesi sınırı, S cinsinden (ASME VIII-1 Ek 2, 2-8).
HUB_STRESS_FACTOR = 1.5
#: Cıvata sınıfı merdiveni: beyanlı varsayılan (8.8), yetmezse üst sınıflar.
BOLT_CLASS_LADDER = (CLOSURE_JOINT_DEFAULTS['property_class'], '10.9',
                     '12.9')
#: Bağlantı elemanı malzemesi: Inconel 718 sınıfında dayanım, yoğunluk ve
#: modül aynı kayıttandır (karbon çeliğinde yalnız yoğunluk ve modül).
FASTENER_IN718 = {'key': HOT_BOLT_MATERIAL, 'field': None,
                  'note': 'Inconel 718 bar, AMS 5662/5663 minimum strength'}
#: En büyük cıvata sayısı: ``bolted_joint`` kabul bandı.
BOLT_COUNT_MAX = CLOSURE_JOINT_DEFAULTS['bolt_count_range'][1]

#: Boy seçimi: ``'lightest'`` (en hafif birleşim) | ``'fewest_bolts'`` (3.0.x:
#: dayanım sayısı sızdırmazlık sayısını geçmeyen ilk boy). Hiçbir emniyet
#: ölçütü seçime bağlı değildir.
JOINT_SELECTIONS = ('lightest', 'fewest_bolts')
JOINT_SELECTION = {'hybrid': 'lightest', 'solid': 'lightest',
                   'liquid': 'lightest'}

# --- Uzun cıvata -----------------------------------------------------------
#: ISO 4014 cıvatanın yaygın aralığını (``fastener_tables``, boy <= 10 d) aşan
#: anma boyları [mm]: ISO 888:2012 dizisi, 500'e kadar. ISO 4014:1979 Tablo 1
#: aralığı "popular lengths" diye verir, sınır diye değil; 300 mm'ye kadar her
#: boy tablodadır. Diş boyu aynı bağıntıdan (l > 200: 2 d + 25; M12-M24
#: satırları fasteners.eu tablosuyla aynı). İki metin de standards.iteh.ai
#: örnek sayfalarından okundu (25 Aralık 2026).
LONG_BOLT_LENGTHS_MM = (100, 110, 120, 130, 140, 150, 160, 180, 200) + tuple(
    range(220, 501, 20))
#: Uzun boy yalnız bu çaptan başlar: ISO 4014 küçük çaplarda l > 200 için diş
#: boyu vermez.
LONG_BOLT_MIN_DIAMETER_MM = 12.0
NO_STANDARD_LENGTH = 'no standard bolt length'
TOO_MANY_BOLTS = 'needs more than'
LONG_BOLT_NOTE = ('length from the ISO 888 series, above the popular range of '
                  'ISO 4014 for this diameter: a special order')

# --- Yerleşim kuralları -----------------------------------------------------
#: Cıvata sayısı bunun katıdır (simetri).
BOLT_COUNT_MULTIPLE = 4
#: Anahtar payı: soket et kalınlığı ~ 0,16 s (Hazet s = 32 için dış çap 42,3
#: mm: (42,3 - 32)/2 = 5,15 = 0,161 s), en az 3 mm.
WRENCH_WALL_FRACTION = 0.16
WRENCH_WALL_MIN_MM = 3.0
#: Delik merkezi - dış kenar >= 1,5 d (Shigley §8-12: kenar yırtılmasını
#: önleyen uzaklık) ve pul yarıçapı + 1 mm.
EDGE_DISTANCE_FACTOR = 1.5
WASHER_EDGE_MARGIN_MM = 1.0
#: O-ring kesiti seçimi: conta çapı [mm] üst sınırı -> SP-125 Tablo 9-5
#: satırı. Yalnız YER ayırır (conta S13/H13; F-CAD-6).
SEAL_SECTION_BY_DIAMETER_MM = ((50.0, '1/16'), (150.0, '3/32'),
                               (300.0, '1/8'), (600.0, '3/16'),
                               (math.inf, '1/4'))
#: Nozul çıkışı ile tutucu deliği arasında montaj boşluğu [mm].
NOZZLE_PASS_CLEARANCE_MM = 0.5
#: Nozulun tutucuya oturduğu en küçük radyal genişlik [mm].
NOZZLE_SEAT_MIN_WIDTH_MM = 2.0
#: Kalınlık arama tavanı: delik yarıçapının katı (üstü "sığmıyor" sayılır).
THICKNESS_SEARCH_LIMIT_FACTOR = 3.0

LAYOUT_RULES: Dict[str, Dict] = {
    'BOLT_COUNT_MULTIPLE_RULE': {
        'class': 'layout',
        'constant': 'hrma.analysis.part_flange_joint.BOLT_COUNT_MULTIPLE',
        'text': 'assumed layout: the bolt count is a multiple of 4',
        'parts': ('S14', 'H14', 'L15'), 'replaced_by': None},
    'BOLT_CIRCLE_RULE': {
        'class': 'layout',
        'constant': (
            'hrma.analysis.part_flange_joint.WRENCH_WALL_FRACTION',
            'hrma.analysis.part_flange_joint.WRENCH_WALL_MIN_MM'),
        'text': ('assumed layout: bolt circle = bore + 2 (neck + wrench '
                 'radius), wrench radius = half the across-flats + socket '
                 'wall; not smaller than the seal land needs (groove width '
                 'as margin on both sides of the groove)'),
        'parts': ('S14', 'H14', 'L15'), 'replaced_by': None},
    'FLANGE_EDGE_RULE': {
        'class': 'layout',
        'constant': (
            'hrma.analysis.part_flange_joint.EDGE_DISTANCE_FACTOR',
            'hrma.analysis.part_flange_joint.WASHER_EDGE_MARGIN_MM'),
        'text': ('assumed layout: hole centre to flange edge = larger of '
                 '1.5 x bolt diameter (Shigley 10th ed. sec. 8-12, page not '
                 'verified) and washer radius + 1 mm'),
        'parts': ('S01', 'S02', 'S03', 'H01', 'H02', 'H12', 'L12', 'L16'),
        'replaced_by': None},
    'NOZZLE_PASS_CLEARANCE_RULE': {
        'class': 'layout',
        'constant': ('hrma.analysis.part_flange_joint'
                     '.NOZZLE_PASS_CLEARANCE_MM'),
        'text': ('assumed layout: the retainer bore clears the largest '
                 'nozzle exit outer radius by 0.5 mm so the ring slides on '
                 'from the exit side'),
        'parts': ('S03', 'H12'), 'replaced_by': None},
}

SOURCES: Dict[str, Dict] = {
    'method:hh_bolt_load': {
        'kind': 'solver',
        'text': 'flange bolt load: separating pressure load on the seal '
                'circle divided by (1 - n), flange factor n = 0.3 (worked '
                'example value; published range 0.1-0.8), self-energised '
                'O-ring (no gasket seating load)',
        'citation': 'NASA SP-125 (Huzel & Huang 1967) eq. 9-1 to 9-7 and '
                    'sample calculation 9-1',
        'page': '362-363', 'confidence': 'page_image'},
    'method:hh_flange_ring': {
        'kind': 'solver',
        'text': 'flange thickness from the twisted-ring stress (net section '
                'at the bolt holes, n = 0.1 low end of the range) and from '
                'the bending the flange rotation puts into the case wall',
        'citation': 'NASA SP-125 (Huzel & Huang 1967) eq. 9-11 to 9-18; '
                    'case wall: long cylindrical shell edge loads (Timoshenko'
                    ' & Woinowsky-Krieger, Theory of Plates and Shells), '
                    'limits 1.5 S (ASME VIII-1 App. 2, 2-8) and 3 S_m (ASME '
                    'VIII-2 Part 5, hrma structural_analysis); the ASME '
                    'pages are not verified',
        'page': '363-365', 'confidence': 'page_image'},
    'method:ug34': {
        'kind': 'solver',
        'text': 'bolted flat head with the bolt-moment term, t = d sqrt(C p/S'
                ' + 1.9 W h_G/(S d^3)), C = 0.30; never thinner than the '
                'published flat closure head',
        'citation': 'ASME BPVC VIII-1 UG-34(c)(2)', 'page': None,
        'confidence': 'page_not_verified'},
    'method:retainer_plate': {
        'kind': 'solver',
        'text': 'nozzle retainer as an annular plate: simply supported at '
                'the bolt circle, full plugged-nozzle pressure load at the '
                'area-mean radius of the conical nozzle seat',
        'citation': "Roark's Formulas for Stress and Strain, Table 11.2; "
                    'Timoshenko & Woinowsky-Krieger, Theory of Plates and '
                    'Shells (axisymmetric plate); plugged load case NASA '
                    'SP-8025 sec. 3.3.5',
        'page': None, 'confidence': 'page_not_verified'},
    'method:bolt_group': {
        'kind': 'solver',
        'text': 'lightest joint whose bolt size and count meet every limit: '
                'proof at 1.25 x preload, no separation '
                'at 0.75 x preload under SF x load, ultimate SF, washer '
                'bearing, pitch between wrench clearance and P_s = 2 d + T',
        'citation': 'Shigley 10th ed. Ch. 8 and NASA-STD-5020A sec. 6.2 (via '
                    'hrma bolted_joint); NASA SP-125 eq. 9-8 p. 363 and its '
                    'preference for small-diameter, high-strength bolts',
        'page': '363', 'confidence': 'page_image'},
    'method:fillet_weld': pr.SOURCES['method:fillet_weld'],
}

# Segmanlı arka birleşimin kuralları ve künyeleri aynı kayıttan yayımlanır.
LAYOUT_RULES.update(ar.RULES)
SOURCES.update(ar.SOURCES)


# ---------------------------------------------------------------------------
# NASA SP-125 §9 flanş bağıntıları (birim bağımsız: tutarlı birim yeter)
# ---------------------------------------------------------------------------
def hh_bolt_load(p: float, d1: float, d2: float, d_centroid: float,
                 n: float, seat_stress: float = 0.0,
                 d3: Optional[float] = None, end_load: float = 0.0) -> Dict:
    """Denk. 9-1 … 9-7: birim çevre kuvvetleri F1…F5 ve toplam cıvata yükü.

    ``d1`` boru/flanş iç çapı, ``d2`` conta iç çapı, ``d3`` conta dış çapı,
    ``d_centroid`` halka ağırlık merkezi dairesi, ``seat_stress`` = S_g.
    """
    f2 = p * d1 ** 2 / (4.0 * d_centroid) + end_load / (math.pi * d_centroid)
    f3 = p * (d2 ** 2 - d1 ** 2) / (4.0 * d_centroid)
    f4 = 0.0 if d3 is None else \
        seat_stress * (d3 ** 2 - d2 ** 2) / (4.0 * d_centroid)
    f1 = (f2 + f3 + f4) / (1.0 - n)
    return {'F1': f1, 'F2': f2, 'F3': f3, 'F4': f4, 'F5': n * f1,
            'W_b': f1 * math.pi * d_centroid}


def hh_ring_moment(forces: Dict, d_centroid: float, d_bolt: float,
                   d_outer: float, d1: float, wall: float, d2: float,
                   d3: Optional[float] = None) -> float:
    """Denk. 9-11 … 9-16: birim çevre burma momenti M_t."""
    y1 = (d_bolt - d_centroid) / 2.0
    y2 = (d_centroid - d1 - wall) / 2.0
    y3 = (2.0 * d_centroid - d2 - d1) / 4.0
    y4 = 0.0 if d3 is None else (2.0 * d_centroid - d3 - d2) / 4.0
    y5 = (d_outer - d_centroid) / 2.0
    return (forces['F1'] * y1 + forces['F2'] * y2 + forces['F3'] * y3
            + forces['F4'] * y4 - forces['F5'] * y5)


def hh_ring_rotation(m_t: float, d_centroid: float, e_modulus: float,
                     inertia: float) -> float:
    """Denk. 9-17: halka dönmesi [rad]."""
    return m_t * d_centroid ** 2 / (4.0 * e_modulus * inertia)


def hh_ring_stress(m_t: float, d_centroid: float, d_inner: float,
                   z: float, inertia: float) -> float:
    """Denk. 9-18: iç köşede çevresel gerilme (z = L1 - L)."""
    return m_t * d_centroid ** 2 * z / (2.0 * d_inner * inertia)


def ug34_thickness(d: float, p: float, s: float, bolt_load: float = 0.0,
                   h_g: float = 0.0) -> float:
    """ASME VIII-1 UG-34 cıvatalı düz kapak kalınlığı."""
    return d * math.sqrt(UG34_C * p / s + UG34_MOMENT_COEFFICIENT
                         * bolt_load * h_g / (s * d ** 3))


def case_wall_junction_stress(p: float, r_bore: float, wall: float,
                              e_modulus: float, nu: float, m_t: float,
                              r_centroid: float, inertia: float) -> Dict:
    """Boru–flanş geçişinde eksenel gerilme (membran + yerel eğilme).

    Uzun silindir kabuğu (``beta^4 = 3 (1 - nu^2)/(R^2 t^2)``), uçta radyal
    öteleme yok. Halka ile kabuk aynı ``theta``yı döner:
    ``M_t R_c = theta (E I/R_c + 2 beta D R_m)``; kabuk momenti
    ``M_0 = 2 beta D theta``. Basınç genleşmesinin engellenmesi:
    ``M_p = p (1 - nu/2)/(2 beta^2)``.
    """
    r_m = r_bore + wall / 2.0
    beta = (3.0 * (1.0 - nu ** 2)) ** 0.25 / math.sqrt(r_m * wall)
    rigid = e_modulus * wall ** 3 / (12.0 * (1.0 - nu ** 2))
    theta = m_t * r_centroid / (e_modulus * inertia / r_centroid
                                + 2.0 * beta * rigid * r_m)
    m_rot = 2.0 * beta * rigid * theta
    m_p = p * (1.0 - nu / 2.0) / (2.0 * beta ** 2)
    membrane = p * r_bore ** 2 / (2.0 * r_m * wall)
    rot, restraint = 6.0 * m_rot / wall ** 2, 6.0 * m_p / wall ** 2
    return {'hub_mpa': membrane + rot, 'total_mpa': membrane + rot
            + restraint, 'membrane_mpa': membrane, 'rotation_mpa': rot,
            'restraint_mpa': restraint, 'rotation_rad': theta}


# ---------------------------------------------------------------------------
# Cıvata grubu
# ---------------------------------------------------------------------------
def select_long_bolt(size: str, grip_mm: float, stack_mm: float) \
        -> Optional[Dict]:
    """Yaygın boy aralığının üstünde ya da M27-M36'da cıvata boyu
    (``LONG_BOLT_LENGTHS_MM``).

    ``ft.select_bolt_length`` ``None`` döndüğünde sorulur; kural aynıdır: en
    kısa anma boyu, düz gövde sıkma boyunu aşmaz."""
    if ft.nominal_diameter_mm(size) < LONG_BOLT_MIN_DIAMETER_MM:
        return None
    for l in LONG_BOLT_LENGTHS_MM:
        b = ft.thread_length_mm(size, l)
        if l >= stack_mm and l - b <= grip_mm:
            out = {'standard': 'ISO 4014', 'length_mm': float(l),
                   'thread_length_mm': float(b)}
            return out if l <= ft.ISO4014_LENGTH_RANGE_MM[size][1] else \
                dict(out, length_note=LONG_BOLT_NOTE)
    return None


def bolt_ladder(temperature_k: Optional[float]) -> Tuple[str, ...]:
    """Denenecek cıvata sınıfları, sırasıyla.

    Sıcaklık bilinmiyorsa ya da oda bandındaysa ISO 898-1 merdiveni aynen.
    Isınan birleşimde yalnız o sıcaklıkta dayanım verisi olan sınıflar kalır
    ve sona Inconel 718 eklenir; hiçbiri yoksa boş döner."""
    if temperature_k is None or temperature_k <= BOLT_AMBIENT_MAX_K:
        return BOLT_CLASS_LADDER
    return tuple(c for c in BOLT_CLASS_LADDER + (HOT_BOLT_CLASS,)
                 if temperature_k <= bolt_temperature_limit_k(c))


def bolt_temperature_refusal(temperature_k: float,
                             property_class: Optional[str] = None) -> str:
    """Cıvata seçilemeyen sıcak birleşimin nedeni (tek cümle)."""
    karbon = max(bolt_temperature_limit_k(c) for c in BOLT_CLASS_LADDER)
    sicak = bolt_temperature_limit_k(HOT_BOLT_CLASS)
    bas = (f'the bolts at this joint are at {temperature_k:.0f} K (taken as '
           'the flange ring temperature)')
    if property_class is not None and temperature_k <= sicak:
        return (f'{bas} and property class {property_class} has no strength '
                f'data above {bolt_temperature_limit_k(property_class):.0f} '
                f'K, so the joint is not sized; class {HOT_BOLT_CLASS} '
                f'(Inconel 718) is usable up to {sicak:.0f} K')
    return (f'{bas}; carbon steel bolts (ISO 898-1) end at {karbon:.0f} K '
            f'and Inconel 718 bolts at {sicak:.0f} K, so no bolt is sized. '
            'Lower the wall temperature at the joint')


def washer_bearing_area_mm2(size: str, ring_mm: float = 0.0) -> float:
    """Üyeye basan halka alanı: pulda dış çap min(d2, d_w + 1,6 h);
    ``ring_mm`` kalınlığında yük yayma halkası varsa + 1,6 h_halka."""
    w = ft.PLAIN_WASHER[size]
    d_out = min(w['d2'], BOLT_BEARING_FACE_DIAMETER_MM[size]
                + WASHER_SPREAD_FACTOR * w['h']) \
        + WASHER_SPREAD_FACTOR * ring_mm
    hole = BOLT_CLEARANCE_HOLE_DIAMETER_MM[size]
    return math.pi / 4.0 * (d_out ** 2 - hole ** 2)


def proof_load_n(size: str, property_class: str,
                 temperature_k: Optional[float] = None) -> float:
    """Cıvatanın kanıt yükü A_t S_p [N] (``bolted_joint`` tablolarından)."""
    a = BoltedJointAnalyzer(size=size, property_class=property_class,
                            bolt_count=1, member_material='steel',
                            temperature_k=temperature_k)
    return a.preload()['proof_load_N']


def load_spreading_ring(size: str, property_class: str, soft_yield: float,
                        hard_yield: float, width_mm: float,
                        temperature_k: Optional[float] = None) \
        -> Optional[float]:
    """Yumuşak üyenin üstüne konacak yük yayma halkasının kalınlığı [mm].

    Koşul: cıvata kanıt yükü (ön yükün üst sınırı) yumuşak üyeyi pul altında
    akıtıyor AMA halkanın kendisini akıtmıyor. Kalınlık yayılma konisinden
    (VDI 2230: çap + 1,6 h) çözülür. Gerekmiyorsa 0,0; halka da akıyorsa ya da
    koni ``width_mm`` halka genişliğine sığmıyorsa ``None``.
    """
    load = proof_load_n(size, property_class, temperature_k)
    base = washer_bearing_area_mm2(size)
    if load <= base * soft_yield:
        return 0.0
    if load > base * hard_yield:
        return None
    hole = BOLT_CLEARANCE_HOLE_DIAMETER_MM[size]
    need = math.sqrt(4.0 * load / (math.pi * soft_yield) + hole ** 2)
    if need > width_mm:
        return None
    d0 = math.sqrt(4.0 * base / math.pi + hole ** 2)
    return pr.ceil_step((need - d0) / WASHER_SPREAD_FACTOR)


def evaluate_bolts(size: str, property_class: str, count: int,
                   grip_mm: float, load_n: float,
                   members: Sequence[Tuple[str, float, float]],
                   sf: float, temperature_k: Optional[float] = None) -> Dict:
    """Cıvata grubunun emniyetleri.

    ``members``: sıkılan üyeler ``(materials_db anahtarı, akma [MPa], yük
    yayma halkası [mm])``. Her üye malzemesi için ayrı rijitlik
    (``bolted_joint`` Wileman) kurulur ve en kötüsü alınır. Ön yük
    ``min(0,75 F_p, (A_pul sigma_y - C P)/1,25)``.

    ``temperature_k``: cıvatanın sıcaklığı (verilmezse oda sıcaklığı). Sıcakta
    kanıt ve kopma yükü düşer; cıvata ile üye farklı genleşiyorsa ön yük
    ``ΔF`` kadar değişir (``BoltedJointAnalyzer.thermal_preload``): artış akma
    ve ezilme tarafına, azalış ayrılma tarafına yazılır, sıkma ön yükü artışa
    yer bırakacak kadar küçülür. Ayrılma soğuk (ateşleme) ve sıcak hâllerin
    kötüsüdür.
    """
    rows = []
    crush = min(washer_bearing_area_mm2(size, h) * y
                for _k, y, h in members)
    joints = []
    for key in sorted({k for k, _y, _h in members}):
        a = BoltedJointAnalyzer(size=size, property_class=property_class,
                                bolt_count=count, grip_length_mm=grip_mm,
                                member_material=key,
                                temperature_k=temperature_k)
        joints.append((key, a, a.stiffness()))
    per_bolt = load_n / count
    c_max = max(s['joint_constant_C'] for _k, _a, s in joints)
    a0 = joints[0][1]
    scatter = a0.TORQUE_PRELOAD_UNCERTAINTY
    preload_full = a0.preload()['preload_N']
    preload_bearing = (crush - c_max * per_bolt) / (1.0 + scatter)
    proof_n = a0.A_t_mm2 * a0.props['S_p'] / 1e6
    isil = [a.thermal_preload() for _k, a, _s in joints]
    artis = max(0.0, max(q['change_N'] for q in isil))
    if artis > 0.0:
        preload_bearing -= artis / (1.0 + scatter)
        preload_full = min(preload_full, (proof_n - c_max * per_bolt - artis)
                           / (1.0 + scatter))
    preload = min(preload_full, preload_bearing)
    out = {'preload_n': preload, 'preload_full_n': preload_full,
           'preload_limited_by': ('proof' if preload == preload_full
                                  else 'washer_bearing'),
           'load_per_bolt_n': per_bolt, 'member_crushing_load_n': crush}
    if temperature_k is not None:
        out.update(temperature_k=float(temperature_k),
                   thermal_preload_change_n=[
                       min(q['change_N'] for q in isil),
                       max(q['change_N'] for q in isil)],
                   preload_retained_hot=isil[0]['retained'])
    if preload <= 0.0:
        out.update(ok=False, safety_factors=None)
        return out
    ult_n = a0.A_t_mm2 * a0.props['S_u'] / 1e6
    for (key, _a, s), q in zip(joints, isil):
        c = s['joint_constant_C']
        en_az = (1.0 - scatter) * preload
        en_az = min(en_az, q['retained'] * (en_az + q['change_N']))
        rows.append((
            proof_n / ((1.0 + scatter) * preload + c * per_bolt + artis),
            max(en_az, 0.0) / (per_bolt * (1.0 - c))
            if per_bolt > 0.0 else math.inf))
    bolt_max = (1.0 + scatter) * preload + c_max * per_bolt + artis
    sfs = {'proof_at_max_preload': min(r[0] for r in rows),
           'separation_at_min_preload': min(r[1] for r in rows)
           if per_bolt > 0.0 else None,
           'ultimate': ult_n / per_bolt if per_bolt > 0.0 else None,
           'washer_bearing_yield': crush / bolt_max}
    limits = {'proof_at_max_preload': PROOF_SF_ACCEPTANCE_LIMIT,
              'separation_at_min_preload': sf, 'ultimate': sf,
              'washer_bearing_yield': 1.0}
    out.update(
        safety_factors=sfs, limits=limits,
        joint_constant_c=c_max,
        tightening_torque_nm=a0.K_DRY * preload * a0.d_mm / 1e3,
        ok=all(v is None or v >= limits[k] * (1.0 - 1e-9)
               for k, v in sfs.items()))
    return out


def seal_land(r_face: float) -> Dict:
    """Flanş yüzünde O-ring yuvasına ayrılan bölge (yalnız yer)."""
    row = next(name for limit, name in SEAL_SECTION_BY_DIAMETER_MM
               if 2.0 * r_face <= limit)
    width = ft.ORING_GROOVE_SP125[row]['width_in'] * 25.4
    return {'oring_section_in': row, 'groove_width_mm': width,
            'groove_inner_r_mm': r_face + width,
            'groove_outer_r_mm': r_face + 2.0 * width,
            'land_outer_r_mm': r_face + 3.0 * width}


def wrench_radius_mm(size: str) -> float:
    s = max(ft.HEX_BOLT[size]['s'], ft.HEX_NUT[size]['s'])
    return s / 2.0 + max(WRENCH_WALL_MIN_MM, WRENCH_WALL_FRACTION * s)


def min_pitch_mm(size: str) -> float:
    """Komşu cıvatanın köşesine değmeden anahtar: e/2 + anahtar yarıçapı."""
    s = max(ft.HEX_BOLT[size]['s'], ft.HEX_NUT[size]['s'])
    return max(s / math.sqrt(3.0) + wrench_radius_mm(size),
               ft.PLAIN_WASHER[size]['d2'] + 0.5)


# ---------------------------------------------------------------------------
# Nozul oturma konisi
# ---------------------------------------------------------------------------
def nozzle_seat(chain: Sequence[Tuple[float, float]], x_face: float,
                thickness: float) -> Dict:
    """Tutucu halkanın iç profili: nozul dış konturunu ``x_face``ten
    ``thickness`` boyunca izler, nozul çıkışını geçirecek yarıçapın altına
    inmez. Döner ``{'profile', 'r_rim', 'r_in', 'r_clear', 'load_r',
    'projected_area'}``."""
    pts = [(x, r) for x, r in chain if x >= x_face - 1e-9]
    r_rim = pts[0][1]
    k = min(range(len(pts)), key=lambda i: pts[i][1])
    r_clear = max(r for _x, r in pts[k:]) + NOZZLE_PASS_CLEARANCE_MM
    x_end = x_face + thickness
    prof = [(x_face, r_rim)]
    reached = False
    for (xa, ra), (xb, rb) in zip(pts, pts[1:]):
        if xa >= x_end or reached:
            break
        xc, rc = xb, rb
        if xc > x_end:
            rc = ra + (rb - ra) * (x_end - xa) / (xb - xa)
            xc = x_end
        if rc < r_clear and ra > r_clear:
            xc = xa + (xc - xa) * (ra - r_clear) / (ra - rc)
            rc, reached = r_clear, True
        elif rc < r_clear:
            reached = True
            break
        if xc > prof[-1][0]:
            prof.append((xc, rc))
    r_in = prof[-1][1]
    if prof[-1][0] < x_end:
        prof.append((x_end, r_in))
    area = math.pi * (r_rim ** 2 - r_in ** 2)
    load_r = (2.0 / 3.0 * (r_rim ** 3 - r_in ** 3)
              / (r_rim ** 2 - r_in ** 2)) if r_rim > r_in else r_rim
    return {'profile': prof, 'r_rim': r_rim, 'r_in': r_in,
            'r_clear': r_clear, 'load_r': load_r, 'projected_area': area}


# ---------------------------------------------------------------------------
# Tek birleşimin boyutlandırılması
# ---------------------------------------------------------------------------
def thickness_step_mm(r_bore: float) -> float:
    """Kalınlık arama adımı: 0,5 mm; büyük çapta her 100 mm yarıçap için
    0,5 mm daha (imalat yuvarlaması çapla büyür; yön daima yukarı)."""
    return pr.THICKNESS_STEP_MM * max(1, math.ceil(r_bore / 100.0))


def case_shell(basis: Dict) -> Dict:
    """Flanşın kaynaklandığı boru (kamara/kasa) — halka hesabının girdisi."""
    return {'r_bore': basis['r_bore'], 'wall': basis['wall'],
            'load_wall': basis['load_wall'], 'r_outer': basis['r_tube'],
            'yield': basis['case_yield'], 'props': basis['case_props'],
            'material': basis['case_material'],
            'hub_yield': basis.get('hub_yield')}


def junction_limits(props: Dict, sy: float, s_allow: float) \
        -> Tuple[float, float]:
    """Boru–halka geçişinin iki sınırı [MPa]: ``1,5 S`` (membran + dönme) ve
    ``3 S_m`` (basınç genleşmesinin engellenmesiyle birlikte)."""
    # Kopma dayanımı akmayla aynı oranda sıcaklığa indirgenir.
    s_u = float(props['ultimate_strength']) / 1e6 * min(
        1.0, sy / (float(props['yield_strength']) / 1e6))
    return HUB_STRESS_FACTOR * s_allow, ASME_SHAKEDOWN_MULTIPLIER * min(
        s_u / ASME_SM_UTS_DIVISOR, sy / ASME_SM_YIELD_DIVISOR)


def _flange_thickness(p: float, sf: float, shell: Dict, geo: Dict,
                      t_min: float = 0.0,
                      p_sustained: Optional[float] = None) -> Optional[Dict]:
    """Halka ve boru geçişi ölçütlerini sağlayan, ``t_min``den ince olmayan
    en küçük kalınlık.

    ``p``: bütün yük hâllerinin SF'ye indirgenmiş en büyüğü (açılış darbesi
    ``p_koç / SF``). ``p_sustained``: sürekli çalışma basıncı. İkinci sınır
    (``3 S_m``, birincil + ikincil) SF taşımaz; SF'ye bölünmüş bir basınçla
    kıyaslanınca hedef DÜŞTÜKÇE gerilme artıyor, aynı boruya flanş hedef 4'te
    çiziliyor, 2'de çizilemiyordu. O sınır sürekli basınçla sınanır; gerilme
    basınçla doğru orantılıdır."""
    sy, S = shell['yield'], shell['yield'] / sf
    e_mod = float(shell['props']['elastic_modulus']) / 1e6
    nu = float(shell['props'].get('poisson_ratio') or 0.3)
    d1, wall = 2.0 * shell['r_bore'], shell['wall']
    d_i, d_o = 2.0 * shell['r_outer'], 2.0 * geo['outer_r']
    d_c = 0.5 * (d_i + d_o)
    width = 0.5 * (d_o - d_i) - geo['hole_d']
    if width <= 0.0:
        return None
    forces = hh_bolt_load(p, d1, geo['seal_d'], d_c, FLANGE_FACTOR_MOMENT)
    m_t = hh_ring_moment(forces, d_c, geo['bolt_circle_d'], d_o, d1, wall,
                         geo['seal_d'])
    # Boru geçişi halkanın arkasındaki istasyondadır (``joint_temperature``).
    sy_h = shell.get('hub_yield') or sy
    hub_limit, total_limit = junction_limits(shell['props'], sy_h, sy_h / sf)
    surekli = 1.0 if p_sustained is None else min(1.0, p_sustained / p)
    step = thickness_step_mm(shell['r_bore'])
    t = max(2.0 * step, pr.ceil_step(t_min))
    while t <= THICKNESS_SEARCH_LIMIT_FACTOR * shell['r_bore']:
        inertia = width * t ** 3 / 12.0
        s_z = hh_ring_stress(m_t, d_c, d_i, t / 2.0, inertia)
        junction = case_wall_junction_stress(
            p, shell['r_outer'] - shell['load_wall'], shell['load_wall'],
            e_mod, nu, m_t, d_c / 2.0, inertia)
        junction['total_mpa'] *= surekli
        if s_z <= S and junction['hub_mpa'] <= hub_limit \
                and junction['total_mpa'] <= total_limit:
            return {'thickness_mm': t, 'ring_stress_mpa': s_z,
                    'moment_n_mm_per_mm': m_t, 'junction': junction,
                    'hub_limit_mpa': hub_limit,
                    'total_limit_mpa': total_limit,
                    'rotation_deg': math.degrees(junction['rotation_rad']),
                    'safety_factors': {
                        'flange_ring': sy / s_z,
                        'case_wall_hub_on_limit':
                            hub_limit / junction['hub_mpa'],
                        'case_wall_total_on_limit':
                            total_limit / junction['total_mpa']}}
        t += step
    return None


def _mate_thickness(basis: Dict, geo: Dict, mate: str, load_n: float,
                    context_mate: Optional[Dict],
                    t_min: float = 0.0) -> Dict:
    """Karşı parçanın (kapak / tutucu / kaynaklı flanş) kalınlığı."""
    p = basis['p_mpa']
    if mate == 'given':
        return {'thickness_mm': context_mate['thickness_mm'],
                'material': context_mate['material'],
                'yield_mpa': context_mate['yield_mpa'],
                'method': None, 'safety_factors': {}}
    if mate == 'head':
        d, S = geo['seal_d'], basis['head_allowable']
        h_g = 0.5 * (geo['bolt_circle_d'] - d)
        need = ug34_thickness(d, p, S, load_n, h_g)
        t = max(basis['head_thickness'], pr.ceil_step(max(need, t_min))
                if max(need, t_min) > basis['head_thickness'] else 0.0)
        return {'thickness_mm': t, 'required_mm': need, 'method': 'ug34',
                'without_bolt_moment_mm': ug34_thickness(d, p, S),
                'material': basis['head_material'],
                'yield_mpa': basis['head_yield'],
                'safety_factors': {
                    'closure_bending': basis['sf'] * (t / need) ** 2}}
    if mate == 'retainer':
        nu = float(basis['case_props'].get('poisson_ratio') or 0.3)
        S = basis['case_allowable']
        step = thickness_step_mm(basis['r_bore'])
        t = max(2.0 * step, pr.ceil_step(t_min))
        total = p * math.pi / 4.0 * geo['seal_d'] ** 2
        while t <= THICKNESS_SEARCH_LIMIT_FACTOR * basis['r_bore']:
            seat = nozzle_seat(basis['nozzle_chain'], basis['x_aft'], t)
            if seat['r_rim'] - seat['r_in'] >= NOZZLE_SEAT_MIN_WIDTH_MM:
                plate = pr.annular_plate(
                    geo['outer_r'], seat['r_in'], geo['bolt_circle_d'] / 2.0,
                    t, nu, line_load_n=total, load_r=seat['load_r'])
                shear = total / (2.0 * math.pi * seat['r_rim'] * t)
                if plate['stress_max_mpa'] <= S and \
                        shear <= pr.SHEAR_YIELD_RATIO * S:
                    return {
                        'thickness_mm': t, 'seat': seat,
                        'method': 'retainer_plate',
                        'material': basis['case_material'],
                        'yield_mpa': basis['case_yield'],
                        'plate_stress_mpa': plate['stress_max_mpa'],
                        'safety_factors': {
                            'retainer_bending': basis['case_yield']
                            / plate['stress_max_mpa'],
                            'retainer_shear': pr.SHEAR_YIELD_RATIO
                            * basis['case_yield'] / shear}}
            t += step
        return {'thickness_mm': None}
    # Kaynaklı ikinci flanş: nozul girişi ya da enjektör kubbesi.
    shell = basis['mate_shell']
    ring = _flange_thickness(p, basis['sf'], shell, geo, t_min,
                             basis.get('p_sustained_mpa'))
    if ring is None:
        return {'thickness_mm': None}
    t = ring['thickness_mm']
    x0 = basis['x_fwd'] if mate == 'dome_flange' else basis['x_aft']
    x1 = x0 - t if mate == 'dome_flange' else x0 + t
    prof = contour_between(shell['chain'], x0, x1,
                           shell['r_outer'] - shell['wall'],
                           shell.get('curved', False))
    leg = weld_leg_for(p * math.pi / 4.0 * geo['seal_d'] ** 2,
                       min(r for _x, r in prof),
                       (shell.get('hub_yield') or shell['yield'])
                       / basis['sf'])
    return {'thickness_mm': t, 'method': 'hh_flange_ring',
            'seat': {'profile': prof, 'r_rim': prof[0][1],
                     'r_in': min(r for _x, r in prof)},
            'weld_leg_mm': leg, 'material': shell['material'],
            'yield_mpa': shell['yield'],
            'weld_yield_mpa': shell.get('hub_yield') or shell['yield'],
            'safety_factors': {
                'mate_' + k: v for k, v in ring['safety_factors'].items()}}


def weld_leg_for(force_n: float, r_weld: float, allowable: float) -> float:
    """İmalat yuvarlaması ve en küçük ayakla köşe kaynağı ayağı [mm]."""
    return pr.ceil_step(max(pr.MIN_FILLET_LEG_MM, pr.fillet_leg_mm(
        force_n, 2.0 * r_weld, allowable)))


def contour_between(chain: Sequence[Tuple[float, float]], x0: float,
                    x1: float, r_min: float, curved: bool = False) \
        -> List[Tuple[float, float]]:
    """Kaynaklı flanşın iç profili: dış konturu ``x0``dan ``x1``e (iki yönde
    de) izler; kontur ``r_min``in altına inince o yarıçapta silindirik devam
    eder (halka, cidar kalınlığından fazla içe girmez). ``curved``: komşunun
    gerçek yüzü eğriyse kirişler onun içinde kalır; halka deliği kiriş okuyla
    büyütülür ki iki parça girişmesin."""
    if curved:
        chain = pr.clear_of_curve(chain)
    pts = sorted(chain) if x1 > x0 else sorted(chain, reverse=True)

    def r_at(x):
        for (xa, ra), (xb, rb) in zip(pts, pts[1:]):
            if min(xa, xb) <= x <= max(xa, xb) and xa != xb:
                return ra + (rb - ra) * (x - xa) / (xb - xa)
        return (pts[0] if abs(x - pts[0][0]) < abs(x - pts[-1][0])
                else pts[-1])[1]
    lo, hi = min(x0, x1), max(x0, x1)
    raw = [(x0, r_at(x0))] + [
        (x, r) for x, r in pts if lo + 1e-9 < x < hi - 1e-9] + [
            (x1, r_at(x1))]
    out = [raw[0]]
    for (xa, ra), (xb, rb) in zip(raw, raw[1:]):
        if rb < r_min:
            if ra > r_min:
                out.append((xa + (xb - xa) * (ra - r_min) / (ra - rb),
                            r_min))
            out.append((x1, r_min))
            break
        out.append((xb, rb))
    return out


def joint_prying(basis: Dict, design: Dict, load_factor: float = 1.0) \
        -> Dict:
    """Boyutlanmış birleşimde kaldıraç: Q ve flanş katsayısı n = Q/B.

    Yük kolu SP-125'in F2 (boru cidarı orta yarıçapı) ve F3 (delik ile conta
    arasındaki yüz) bileşkesinden; halkalar delik düşülmüş kesitle. Karşı
    parça (kapak, tutucu) aynı genişlikte serbest halka sayılır: ortasının
    rijitliği yok sayıldığı için Q büyük çıkar (güvenli yan).
    ``load_factor``: ayırıcı yükün katı (dayanım durumu için SF).
    """
    geo = design['geometry']
    p, r_b = basis['p_mpa'], basis['r_bore']
    r_s = geo['seal_d'] / 2.0
    f2 = p * math.pi * r_b ** 2
    f3 = p * math.pi * (r_s ** 2 - r_b ** 2)
    load_r = (f2 * (r_b + basis['wall'] / 2.0) + f3 * (r_s + r_b) / 2.0) \
        / (f2 + f3)
    r_i, r_o = basis['r_tube'], geo['outer_r']
    width = r_o - r_i - geo['hole_d']
    other = design['other']
    e2 = pr._material_data((other.get('material') or {}).get('key'))
    e1 = float(basis['case_props']['elastic_modulus'])
    e2 = float(e2['elastic_modulus']) if e2 else e1
    joint = BoltedJointAnalyzer(
        size=design['size'], property_class=design['property_class'],
        bolt_count=design['count'], grip_length_mm=design['grip_mm'],
        member_material=basis['case_material']['key']).stiffness()
    q = ring_flange_prying(
        load_factor * design['separating_force_n'] / design['count'],
        design['bolts']['preload_n'], joint['k_bolt_N_per_m'],
        joint['k_member_N_per_m'], design['count'], load_r * 1e-3,
        geo['bolt_circle_d'] * 5e-4, r_o * 1e-3,
        [(width * 1e-3, t * 1e-3, e, 5e-4 * (r_o + r_i)) for t, e in (
            (design['flange']['thickness_mm'], e1),
            (other['thickness_mm'], e2))])
    return dict(q, load_factor=load_factor, load_radius_mm=load_r)


def design_joint(basis: Dict, end: str, mate: str,
                 options: Optional[Dict] = None) -> Dict:
    """Birleşimin boyutlandırılması (``_design_joint_selected``).

    Yaygın ölçülerle hiçbir seçenek yoksa arama aynı ölçütlerle genişler:
    önce uzun boylar (``LONG_BOLT_LENGTHS_MM``; bir ölçü yalnız uzunluk
    yüzünden elendiyse), sonra M27-M36 (``ft.LARGE_SIZES``; kullanıcı ölçü
    vermediyse ve bir ölçü sayı ya da uzunluk yüzünden elendiyse). İlk arama
    yeten birleşimde sonuç aynıdır."""
    opt = dict(options or {})
    d = _design_joint_selected(basis, end, mate, opt)

    def elendi(*nedenler):
        return not d['feasible'] and any(
            str(t.get('rejected')).startswith(nedenler)
            for t in d.get('tried') or ())
    if elendi(NO_STANDARD_LENGTH):
        d = _design_joint_selected(basis, end, mate,
                                   dict(opt, long_bolts=True))
    if elendi(NO_STANDARD_LENGTH, TOO_MANY_BOLTS) and not opt.get('size'):
        d = _design_joint_selected(basis, end, mate, dict(
            opt, long_bolts=True, large_bolts=True))
    return d


def _design_joint_selected(basis: Dict, end: str, mate: str,
                           options: Optional[Dict] = None) -> Dict:
    """Tek arama. ``options['selection'] = 'lightest'`` ve
    kullanıcı cıvata boyu ya da sayısı vermediyse her boy KENDİ kaldıraç
    katsayısıyla ayrı boyutlanır, ölçütlerin hepsini sağlayanların en hafifi
    seçilir; bir üst sınıfa (10.9, 12.9) yalnız hiçbir boy yetmezse çıkılır."""
    opt = dict(options or {})
    secim = opt.pop('selection', None) or 'fewest_bolts'
    if secim not in JOINT_SELECTIONS:
        raise ValueError(f'selection must be one of {JOINT_SELECTIONS}; '
                         f'received {secim!r}')
    if secim == 'fewest_bolts' or opt.get('size') or \
            opt.get('count') is not None:
        return _design_joint_prying(basis, end, mate, opt)
    son: Dict = {}
    red = _too_hot_for(basis, opt.get('property_class'))
    if red:
        return red
    for cls in ([opt['property_class']] if opt.get('property_class')
                else bolt_ladder(basis.get('bolt_temperature_k'))):
        denenen, en_hafif = [], None
        for size in ft.BOLT_SIZES + (
                ft.LARGE_SIZES if opt.get('large_bolts') else ()):
            son = _design_joint_prying(basis, end, mate, dict(
                opt, size=size, property_class=cls))
            if not (son['feasible'] and son['bolts']['ok']
                    and son['pitch_ok']):
                denenen += son.get('tried') or [
                    {'size': size, 'rejected': son.get('reason')
                     or 'a bolt limit is not met'}]
                continue
            kg = joint_mass_kg(basis, son)['total']
            denenen.append({'size': size, 'count': son['count'],
                            'mass_kg': kg, 'flange_outer_diameter_mm':
                                2.0 * son['geometry']['outer_r']})
            if en_hafif is None or kg < en_hafif[0]:
                en_hafif = (kg, son)
        if en_hafif:
            return dict(en_hafif[1], tried=denenen, selection=secim)
    return dict(son, tried=denenen,
                reason='no ISO metric size M4-'
                f'{size} of class {cls} satisfies every criterion: ' + '; '.join(
                    f"{t['size']}: {t.get('rejected')}"
                    for t in denenen[-3:]))


def _too_hot_for(basis: Dict, property_class: Optional[str]) \
        -> Optional[Dict]:
    """Birleşimin sıcaklığında istenen (ya da herhangi bir) sınıfın dayanımı
    yoksa boyutlandırılmamış birleşim kaydı; varsa ``None``."""
    T = basis.get('bolt_temperature_k')
    if T is None:
        return None
    if property_class is None:
        if bolt_ladder(T):
            return None
    elif T <= bolt_temperature_limit_k(property_class):
        return None
    sinif = property_class or HOT_BOLT_CLASS
    return {'feasible': False, 'tried': [], 'beyond_bolt_strength': {
        'status': 'beyond_bolt_strength', 'property_class': sinif,
        'limit_k': bolt_temperature_limit_k(sinif),
        'hot_class': HOT_BOLT_CLASS,
        'hot_class_limit_k': bolt_temperature_limit_k(HOT_BOLT_CLASS)},
        'reason': bolt_temperature_refusal(T, property_class)}


def _design_joint_prying(basis: Dict, end: str, mate: str,
                         options: Dict) -> Dict:
    """``_design_joint_grade``; ``prying_model`` verilirse flanş katsayısı n
    geometriden bulunup sabitle (0,3) karşılaştırılır, BÜYÜĞÜ kullanılır."""
    opt = dict(options or {})
    model = opt.pop('prying_model', None)
    if model not in PRYING_MODELS:
        raise ValueError(f'prying_model must be one of {PRYING_MODELS}; '
                         f'received {model!r}')
    red = _too_hot_for(basis, opt.get('property_class'))
    if red:
        return red
    if model is None:
        return _design_joint_grade(basis, end, mate, opt)
    n, denenen = FLANGE_FACTOR_BOLTS, []
    for _ in range(PRYING_MAX_PASSES):
        d = _design_joint_grade(basis, end, mate, dict(opt, flange_factor=n))
        if not d['feasible'] or d['bolts']['preload_n'] <= 0.0:
            return dict(d, prying={'model': model, 'status': 'not_evaluated',
                                   'passes': denenen, 'flange_factor': n})
        q = joint_prying(basis, d, basis['sf'])
        gerek = q['flange_factor'] if q['status'] == 'ok' else 0.0
        denenen.append([n, gerek])
        if gerek <= n + PRYING_FACTOR_TOL:
            return dict(d, prying=dict(
                q, model=model, flange_factor_used=n, passes=denenen,
                governing='constant' if n == FLANGE_FACTOR_BOLTS
                else 'geometry',
                at_design_pressure=joint_prying(basis, d, 1.0)))
        n = gerek
    return {'feasible': False, 'tried': d.get('tried', []), 'end': end,
            'mate': mate, 'separating_force_n': d['separating_force_n'],
            'seal_diameter_mm': d['seal_diameter_mm'],
            'prying': {'model': model, 'status': 'not_converged',
                       'passes': denenen},
            'reason': 'prying factor and joint size did not converge in '
                      f'{PRYING_MAX_PASSES} passes'}


def joint_mass_kg(basis: Dict, design: Dict) -> Dict:
    """Boyutlanmış birleşimin kütlesi [kg]: flanş halkası, karşı parça,
    cıvata + somun + pul, kaynak dikişi. Çizilen katıların hacmi
    (``assembly_mass`` ile aynı biçimler; diş açılmaz) × yoğunluk."""
    geo, n = design['geometry'], design['count']
    r_o, delik = geo['outer_r'], n * math.pi / 4.0 * geo['hole_d'] ** 2
    t1, t2 = design['flange']['thickness_mm'], design['other']['thickness_mm']
    r_t, leg = basis['r_tube'], design['weld_leg_mm']
    rho = float(basis['case_props']['density']) * 1e-9
    out = {'flange': (math.pi * (r_o ** 2 - r_t ** 2) - delik) * t1 * rho,
           # Dik üçgen dikiş: alan h²/2, ağırlık merkezi yarıçapı r + h/3.
           'weld': math.pi * leg ** 2 * (r_t + leg / 3.0) * rho}
    if design['other'].get('method') is not None:
        ic = 0.0
        prof = (design['other'].get('seat') or {}).get('profile') or ()
        for (xa, ra), (xb, rb) in zip(prof, prof[1:]):
            ic += math.pi / 3.0 * abs(xb - xa) * (ra * ra + ra * rb + rb * rb)
        diger = pr._material_data((design['other'].get('material')
                                   or {}).get('key')) or basis['case_props']
        out['mate'] = ((math.pi * r_o ** 2 - delik) * t2 - ic) \
            * float(diger['density']) * 1e-9
    size = design['size']
    d, b, m, w = (ft.nominal_diameter_mm(size), ft.HEX_BOLT[size],
                  ft.HEX_NUT[size], ft.PLAIN_WASHER[size])
    altigen = math.sqrt(3.0) / 2.0
    hacim = (math.pi / 4.0 * d ** 2 * design['bolt']['length_mm']
             + altigen * b['s'] ** 2 * b['k']
             + (altigen * m['s'] ** 2 - math.pi / 4.0 * d ** 2) * m['m']
             + math.pi / 2.0 * (w['d2'] ** 2 - w['d1'] ** 2) * w['h'])
    celik = pr._material_data(
        HOT_BOLT_MATERIAL if design['property_class'] == HOT_BOLT_CLASS
        else pr.FASTENER_STEEL['key'])
    out['fasteners'] = n * hacim * float(celik['density']) * 1e-9
    return dict(out, total=sum(out.values()))


def _design_joint_grade(basis: Dict, end: str, mate: str, opt: Dict) -> Dict:
    """``_design_joint_class``ı varsayılan 8.8 sınıfıyla dener; hiçbir boy
    yetmezse 10.9, sonra 12.9 (ISO 898-1). Çağıran sınıf verdiyse yalnız o."""
    if opt.get('property_class'):
        return _design_joint_class(basis, end, mate, opt)
    design: Dict = {}
    for cls in bolt_ladder(basis.get('bolt_temperature_k')):
        design = _design_joint_class(basis, end, mate,
                                     dict(opt, property_class=cls))
        if design['feasible']:
            return design
    return design


def _thermal_growth_note(group: Dict) -> str:
    """Elenen boyda ısıl ön yük artışı payı yiyorsa bunu yazar."""
    artis = max(group.get('thermal_preload_change_n') or (0.0,))
    if artis <= 0.0:
        return ''
    return (f' (the hot flange grows more than the bolt: {artis:.0f} N extra '
            'per bolt, while the metal under the washer yields at '
            f"{group['member_crushing_load_n']:.0f} N)")


def _design_joint_class(basis: Dict, end: str, mate: str,
                        opt: Dict) -> Dict:
    """Bir cıvatalı birleşimi boyutlandırır (saf sayı; parça kaydı kurmaz).

    ``end``: ``'fwd'`` | ``'aft'``. ``mate``: ``'head'`` | ``'retainer'`` |
    ``'nozzle_flange'`` | ``'dome_flange'`` | ``'given'``. ``opt``:
    ``count``, ``size``, ``property_class`` (kullanıcı planı),
    ``context_mate``.
    Döner ``{'feasible', 'reason', 'tried', ...}``.
    """
    p, sf = basis['p_mpa'], basis['sf']
    # Kaynak halkanın arkasında, geçiş istasyonunun sıcaklığındadır.
    S = basis['hub_yield'] / sf if basis.get('hub_yield') \
        else basis['case_allowable']
    cls = opt['property_class']
    T_b = basis.get('bolt_temperature_k')
    r_face = basis['r_bore']
    if end == 'aft':
        r_face = max(r_face, next(r for x, r in basis['nozzle_chain']
                                  if x >= basis['x_aft'] - 1e-9))
    if mate == 'dome_flange' and basis.get('mate_shell'):
        # Kubbe flanşında halka kubbe duvarının DIŞINDA başlar; oluk iki
        # parçanın ek yerine değil flanş halkasına açılır.
        r_face = max(r_face, basis['mate_shell']['r_outer'])
    seal = seal_land(r_face)
    seal_d = 2.0 * seal['groove_outer_r_mm']
    separating = p * math.pi / 4.0 * seal_d ** 2
    load_n = separating / (1.0 - opt.get('flange_factor',
                                         FLANGE_FACTOR_BOLTS))
    weld = weld_leg_for(separating, basis['r_tube'], S)
    # Anahtar iki yanda da boynu (boru ya da karşı kabuk + kaynak) geçmeli.
    r_neck = basis['r_tube'] + weld
    shell = basis.get('mate_shell') if mate in ('nozzle_flange',
                                                'dome_flange') else None
    if shell:
        r_neck = max(r_neck, shell['r_outer'] + weld_leg_for(
            separating, shell['r_outer'],
            (shell.get('hub_yield') or shell['yield']) / sf))
    user_count = opt.get('count')
    sizes = (str(opt['size']).strip().upper(),) if opt.get('size') \
        else ft.BOLT_SIZES + (
            ft.LARGE_SIZES if opt.get('large_bolts') else ())
    tried, fallback = [], None
    for size in sizes:
        if size not in ft.THREAD_PITCH_MM:
            tried.append({'size': str(size), 'rejected': 'unknown size'})
            continue
        d = ft.nominal_diameter_mm(size)
        hole = BOLT_CLEARANCE_HOLE_DIAMETER_MM[size]
        r_bc = pr.ceil_step(max(r_neck + wrench_radius_mm(size),
                                seal['land_outer_r_mm'] + hole / 2.0))
        edge = max(EDGE_DISTANCE_FACTOR * d, ft.PLAIN_WASHER[size]['d2'] / 2.0
                   + WASHER_EDGE_MARGIN_MM)
        geo = {'size': size, 'hole_d': hole, 'bolt_circle_d': 2.0 * r_bc,
               'outer_r': r_bc + edge, 'edge_mm': edge, 'seal_d': seal_d}
        round_n = math.pi * 2.0 * r_bc
        p_min = min_pitch_mm(size)
        n_max = min(int(round_n / p_min), BOLT_COUNT_MAX)
        n_max -= n_max % BOLT_COUNT_MULTIPLE
        ring, other, t_min = None, {'thickness_mm': None}, 0.0
        for _ in range(2):
            ring = _flange_thickness(p, sf, case_shell(basis), geo, t_min,
                                     basis.get('p_sustained_mpa'))
            other = _mate_thickness(basis, geo, mate, load_n,
                                    opt.get('context_mate'), t_min)
            if ring is None or other['thickness_mm'] is None or n_max < \
                    BOLT_COUNT_MULTIPLE:
                break
            # Anahtarın izin verdiği en çok cıvatayla bile adım P_s = 2d + T'yi
            # aşıyorsa flanş KALINLAŞTIRILIR (ince flanş aralarda açılır).
            need = round_n / n_max - 2.0 * d
            if min(ring['thickness_mm'], other['thickness_mm']) >= need:
                break
            t_min = need
        if n_max < BOLT_COUNT_MULTIPLE:
            tried.append({'size': size, 'rejected': 'fewer than 4 bolts fit '
                          'the circle'})
            continue
        if ring is None:
            tried.append({'size': size, 'rejected': 'no flange thickness '
                          'satisfies the stress limits'})
            continue
        if other['thickness_mm'] is None:
            tried.append({'size': size, 'rejected': 'no mating-part '
                          'thickness satisfies the stress limits'})
            continue
        t1, t2 = ring['thickness_mm'], other['thickness_mm']
        washer, nut = ft.PLAIN_WASHER[size]['h'], ft.HEX_NUT[size]['m']
        y_case, y_mate = basis['case_yield'], other['yield_mpa']
        spread = {'case': 0.0, 'mate': 0.0}
        soft = 'mate' if y_mate < y_case else 'case'
        spread[soft] = load_spreading_ring(
            size, cls, min(y_case, y_mate), max(y_case, y_mate),
            2.0 * edge, T_b) or 0.0
        grip = t1 + t2 + 2.0 * washer + sum(spread.values())
        bolt = ft.select_bolt_length(
            size, grip, grip + nut + 2.0 * ft.THREAD_PITCH_MM[size])
        if bolt is None and opt.get('long_bolts'):
            bolt = select_long_bolt(
                size, grip, grip + nut + 2.0 * ft.THREAD_PITCH_MM[size])
        if bolt is None:
            tried.append({'size': size, 'rejected': f'{NO_STANDARD_LENGTH} '
                          f'for a {grip:.1f} mm grip'})
            continue
        members = [(basis['case_material']['key'], y_case, spread['case']),
                   (other['material']['key'], y_mate, spread['mate'])]
        p_max = 2.0 * d + min(t1, t2)
        n_tight = max(BOLT_COUNT_MULTIPLE, _multiple(round_n / p_max))
        n_strength = None
        if user_count is None:
            for n in range(BOLT_COUNT_MULTIPLE, n_max + 1,
                           BOLT_COUNT_MULTIPLE):
                if evaluate_bolts(size, cls, n, grip, load_n, members,
                                  sf, T_b)['ok']:
                    n_strength = n
                    break
            if n_strength is None or n_tight > n_max:
                tried.append({'size': size, 'rejected': (
                    f'{TOO_MANY_BOLTS} the {n_max} bolts that fit the '
                    'circle') + _thermal_growth_note(evaluate_bolts(
                        size, cls, n_max, grip, load_n, members, sf, T_b))})
                continue
            count = max(n_strength, n_tight)
        else:
            count = int(user_count)
        group = evaluate_bolts(size, cls, count, grip, load_n, members, sf,
                               T_b)
        pitch = round_n / count
        design = {
            'feasible': True, 'reason': None, 'end': end, 'mate': mate,
            'size': size, 'property_class': cls, 'count': count,
            'count_source': 'user' if user_count is not None else 'sized',
            'count_for_strength': n_strength, 'count_for_tightness': n_tight,
            'geometry': geo, 'seal': seal, 'seal_diameter_mm': seal_d,
            'separating_force_n': separating, 'bolt_load_n': load_n,
            'weld_leg_mm': weld, 'neck_mm': r_neck - basis['r_bore'],
            'flange': ring,
            'other': other, 'spread_ring_mm': spread, 'grip_mm': grip,
            'bolt': bolt, 'bolts': group,
            'pitch_mm': pitch, 'pitch_min_mm': p_min, 'pitch_max_mm': p_max,
            'pitch_ok': p_min * (1.0 - 1e-9) <= pitch
            <= p_max * (1.0 + 1e-9)}
        if user_count is not None:
            design['verified'] = bool(group['ok'] and design['pitch_ok'])
            return dict(design, tried=tried)
        if n_strength <= n_tight:
            return dict(design, tried=tried)
        tried.append({'size': size, 'not_preferred': (
            f'strength needs {n_strength} bolts, tightness only {n_tight}')})
        if fallback is None or count < fallback['count']:
            fallback = design
    if fallback is not None:
        return dict(fallback, tried=tried)
    return {'feasible': False, 'tried': tried, 'end': end, 'mate': mate,
            'separating_force_n': separating, 'seal_diameter_mm': seal_d,
            'reason': ('no ISO metric size M4-' if len(sizes) > 1 else
                       'bolt size ') + f'{sizes[-1]} of class '
                      f'{cls} satisfies every criterion: ' + '; '.join(
                          f"{t['size']}: {t.get('rejected')}"
                          for t in tried[-3:])}


def _multiple(value: float) -> int:
    return int(math.ceil(value / BOLT_COUNT_MULTIPLE - 1e-9)
               * BOLT_COUNT_MULTIPLE)


# ---------------------------------------------------------------------------
# Parça kayıtları
# ---------------------------------------------------------------------------
def add_fasteners(led: 'pr.Ledger', ids: Dict, size: str, cls: str,
                  bolt: Dict, count: int, count_dim: Dict, r_bc: float,
                  x_head: float, x_nut: float, fn: str,
                  group: Dict) -> None:
    """Cıvata + somun + iki pul. ``x_head`` / ``x_nut``: pulların oturduğu
    üye yüzleri; cıvata ekseni kafadan somuna doğrudur."""
    base, prefix = ids['fasteners'][:2]
    axis = 1.0 if x_nut > x_head else -1.0
    direction = '+x' if axis > 0.0 else '-x'
    h, n = ft.HEX_BOLT[size], ft.HEX_NUT[size]
    w = ft.PLAIN_WASHER[size]
    d, l = ft.nominal_diameter_mm(size), bolt['length_mm']
    under = x_head - axis * w['h']             # baş altı düzlemi

    def place(x):
        return {'x_mm': float(x), 'ring_r_mm': float(r_bc), 'count': count,
                'phase_deg': 0.0, 'direction': direction}

    def nominal():
        return led.calc(d, 'bolt_group', fn, 'smallest size meeting '
                        'strength, pitch and wrench clearance')
    hot = cls == HOT_BOLT_CLASS
    steel = FASTENER_IN718 if hot else pr.FASTENER_STAINLESS \
        if str(cls).upper().startswith('A') else pr.FASTENER_STEEL
    note = (f"preload {group['preload_n']:.0f} N, tightening torque "
            f"{group['tightening_torque_nm']:.1f} N m (dry, K = 0.20)"
            if group.get('safety_factors') else
            'no preload satisfies the washer bearing limit')
    led.standard_part(
        ids['fasteners'][-1] if len(ids['fasteners']) == 3 else base,
        f'{prefix}_bolts', bolt['standard'], 'ISO4014',
        f"{bolt['standard']} - {size} x {l:g} - {cls}",
        {'nominal_diameter_mm': d, 'length_mm': l,
         'head_height_mm': h['k'], 'across_flats_mm': h['s']},
        [place(under)],
        {'count': count_dim, 'nominal_diameter_mm': nominal(),
         'length_mm': led.standard(l, 'ISO4014', fn),
         'head_height_mm': led.standard(h['k'], 'ISO4014', fn),
         'across_flats_mm': led.standard(h['s'], 'ISO4014', fn),
         'bolt_circle_diameter_mm': led.rule(2.0 * r_bc,
                                             'BOLT_CIRCLE_RULE')},
        ids['joint'],
        declared=[(f'Inconel 718 bar, AMS 5662/5663; {note}' if hot else
                   f'property class {cls} (ISO 898-1); {note}'),
                  'threads are not modelled as geometry']
        + ([bolt['length_note']] if bolt.get('length_note') else []),
        material=steel,
        extra={'property_class': cls, 'preload_n': group['preload_n'],
               'tightening_torque_nm': group.get('tightening_torque_nm')})
    led.standard_part(
        f'{base}-nuts', f'{prefix}_nuts', 'ISO 4032', 'ISO4032',
        f'ISO 4032 - {size}',
        {'nominal_diameter_mm': d, 'height_mm': n['m'],
         'across_flats_mm': n['s']}, [place(x_nut + axis * w['h'])],
        {'nominal_diameter_mm': nominal(),
         'height_mm': led.standard(n['m'], 'ISO4032', fn),
         'across_flats_mm': led.standard(n['s'], 'ISO4032', fn)},
        ids['joint'], declared=[
            'Inconel 718, same material as the bolt' if hot else
            'property class matching the bolt (ISO 898-2)'], material=steel)
    led.standard_part(
        f'{base}-washers', f'{prefix}_washers', 'ISO 7089', 'ISO7089',
        f'ISO 7089 - {d:g}',
        {'inner_diameter_mm': w['d1'], 'outer_diameter_mm': w['d2'],
         'thickness_mm': w['h']}, [place(under), place(x_nut)],
        {'inner_diameter_mm': led.standard(w['d1'], 'ISO7089', fn),
         'outer_diameter_mm': led.standard(w['d2'], 'ISO7089', fn),
         'thickness_mm': led.standard(w['h'], 'ISO7089', fn)}, ids['joint'],
        material=steel)


#: Birleşim -> parça kimlikleri. Kimliğin ``-`` öncesi ``PART_CATALOG``
#: satırıdır; ekler yeni parçalardır (B1 §2.3). Katalog kimliğinin kendisi
#: (S03, S14, H12, H14, L12) ana parçaya verilir ki plandaki "çizilmedi"
#: satırı düşsün; L15 conta kulvarıyla ortak olduğu için ``L15-bolts``tur.
JOINTS = {
    ('solid', 'fwd'): {
        'joint': 'forward_closure', 'mate': 'head',
        'fasteners': ('S14-fwd', 'forward_closure'),
        'case': ('S01-fwd', 'case_forward_flange', 'S01'),
        'other': ('S02', 'forward_closure', 'closure')},
    ('solid', 'aft'): {
        'joint': 'aft_closure', 'mate': 'retainer',
        'fasteners': ('S14', 'aft_closure'),
        'case': ('S01-aft', 'case_aft_flange', 'S01'),
        'other': ('S03', 'aft_closure_nozzle_retainer', 'retainer')},
    ('hybrid', 'fwd'): {
        'joint': 'forward_closure', 'mate': 'head',
        'fasteners': ('H14', 'forward_closure'),
        'case': ('H01-fwd', 'case_forward_flange', 'H01'),
        'other': ('H02', 'forward_closure', 'closure'),
        'dome': ('H04-flange', 'dome_flange', 'flange')},
    ('hybrid', 'aft'): {
        'joint': 'aft_closure', 'mate': 'retainer',
        'fasteners': ('H14-aft', 'aft_closure'),
        'case': ('H01-aft', 'case_aft_flange', 'H01'),
        'other': ('H12', 'aft_flange_nozzle_retainer', 'flange')},
    ('liquid', 'fwd'): {
        'joint': 'head_end', 'mate': 'head',
        'fasteners': ('L15', 'head_end', 'L15-bolts'),
        'case': ('L12', 'head_end_flange', 'L05'),
        'other': ('L16', 'forward_closure', 'closure'),
        'dome': ('L12-dome', 'dome_flange', 'flange')},
    ('liquid', 'aft'): {
        'joint': 'nozzle_end', 'mate': 'nozzle_flange',
        'fasteners': ('L15-nozzle', 'nozzle_end'),
        'case': ('L12-chamber', 'chamber_aft_flange', 'L05'),
        'other': ('L12-nozzle', 'nozzle_end_flange', 'flange')},
}
DOME_IDS = {'hybrid': 'H04', 'liquid': 'L02'}


def _emit(led: 'pr.Ledger', basis: Dict, d: Dict, ids: Dict,
          count_dim: Dict) -> None:
    """Boyutlanmış birleşimin parça kayıtları."""
    fn = 'hrma.analysis.part_flange_joint.design_joint'
    end, geo = d['end'], d['geometry']
    s = 1.0 if end == 'fwd' else -1.0          # kasa tarafının yönü
    x_face = basis['x_fwd'] if end == 'fwd' else basis['x_aft']
    r_bc, r_o, n = geo['bolt_circle_d'] / 2.0, geo['outer_r'], d['count']
    t1, t2 = d['flange']['thickness_mm'], d['other']['thickness_mm']
    r_t, h = basis['r_tube'], d['weld_leg_mm']
    x_hub = x_face + s * t1
    holes = [{'circuit': 'closure_bolts', 'n': n, 'd_mm': geo['hole_d'],
              'ring_r_mm': r_bc, 'count_field': None,
              'diameter_field': 'ISO 273 medium'}]
    pid, name, tube = ids['case']
    # Kesit saat yönü tersi: x artan sırada.
    xa, xb = sorted((x_face, x_hub))
    face_edge, hub_edge = (3, 1) if end == 'fwd' else (1, 3)

    def common():
        return {
            'bolt_circle_diameter_mm': led.rule(2.0 * r_bc,
                                                'BOLT_CIRCLE_RULE'),
            'outer_diameter_mm': led.rule(2.0 * r_o, 'FLANGE_EDGE_RULE'),
            'bolt_hole_diameter_mm': led.standard(geo['hole_d'], 'ISO273',
                                                  fn),
            'bolt_count': dict(count_dim)}
    led.revolve(
        pid, name, '10_case', 'flange', 'pressure_boundary',
        basis['case_material'], pr.rect(xa, xb, r_t, r_o),
        dict(common(), thickness_mm=led.calc(
            t1, 'hh_flange_ring', fn,
            f"ring stress {d['flange']['ring_stress_mpa']:.1f} MPa; case "
            f"wall {d['flange']['junction']['hub_mpa']:.1f} MPa (limit "
            f"{d['flange']['hub_limit_mpa']:.1f}) and with pressure "
            f"restraint {d['flange']['junction']['total_mpa']:.1f} MPa "
            f"(limit {d['flange']['total_limit_mpa']:.1f})")),
        declared=['ring welded over the tube end; its face is flush with the '
                  'tube end face',
                  'O-ring groove is NOT cut here (F-CAD-6); the land '
                  'reserved for it is in checks.joints'],
        holes=holes,
        tags={0: (f'MATING_{tube}',), face_edge: ('GASKET_SEAT',),
              hub_edge: ('BOLT_BEARING',)},
        extra={'joins': tube, 'joint_method': 'fillet_weld',
               'joint': ids['joint']})
    led.weld_bead(f'{pid}-weld', f'{name}_weld', (tube, pid),
                  basis['case_material'], h, x_hub, r_t, int(s), fn,
                  d['separating_force_n'], ids['joint'])

    x_mate = x_face - s * t2                   # karşı parçanın dış yüzü
    if d['other'].get('method') is not None:
        oid, oname, role = ids['dome'] if d['mate'] == 'dome_flange' \
            else ids['other']
        dims = common()
        if d['mate'] == 'head':
            prof = pr.rect(x_mate, x_face, 0.0, r_o)
            dims['thickness_mm'] = led.calc(
                t2, 'ug34', fn, 'required '
                f"{d['other']['required_mm']:.3f} mm with the bolt moment, "
                f"{d['other']['without_bolt_moment_mm']:.3f} mm without it")
            tags = {1: ('GASKET_SEAT',), 3: ('BOLT_BEARING',)}
            declared = ['flat closure extended to the bolt circle; replaces '
                        'the disc of the case outer diameter drawn today']
            extra = {'replaces_plan_part': oid}
        else:
            seat = d['other']['seat']
            inner = [[x, r] for x, r in seat['profile']]
            prof = inner + [[x_mate, r_o], [x_face, r_o]]
            # Saat yönü tersi: ön flanşta iç kontur -x yönünde yazılır.
            k = len(prof)
            tags = {k - 3: ('BOLT_BEARING',), k - 1: ('GASKET_SEAT',)}
            noz = DOME_IDS[led.motor_type] if d['mate'] == 'dome_flange' \
                else pr.NOZZLE_IDS[led.motor_type]
            tags.update({i: (f'MATING_{noz}',)
                         for i in range(len(inner) - 1)})
            dims['bore_diameter_mm'] = led.rule(
                2.0 * seat['r_in'], 'NOZZLE_PASS_CLEARANCE_RULE') \
                if 'r_clear' in seat and abs(
                    seat['r_in'] - seat['r_clear']) < 1e-9 else led.calc(
                        2.0 * seat['r_in'], d['other']['method'], fn,
                        'follows the outer contour of the part it holds')
            dims['thickness_mm'] = led.calc(
                t2, d['other']['method'], fn,
                f"plate stress {d['other']['plate_stress_mpa']:.1f} MPa"
                if 'plate_stress_mpa' in d['other'] else
                'same ring model as the chamber flange')
            if d['mate'] == 'retainer':
                declared = ['inner profile follows the nozzle outer contour: '
                            'the nozzle shoulder seats on this cone',
                            'a second seal is needed at the nozzle seat '
                            '(gas can pass between nozzle and retainer); '
                            'seals are part S13/H13']
                extra = {'retains': noz}
            else:
                declared = ['ring welded over the '
                            + ('dome rim' if d['mate'] == 'dome_flange'
                               else 'nozzle entry')
                            + '; the weld bead follows a curved wall and is '
                            'given as a dimension, not as a solid']
                extra = {'joins': noz, 'joint_method': 'fillet_weld'}
                if d['mate'] == 'dome_flange':
                    extra['interfaces'] = [{
                        'kind': 'fillet_or_full_penetration_weld',
                        'with': noz}]
                dims['weld_leg_mm'] = led.calc(
                    d['other']['weld_leg_mm'], 'fillet_weld', fn,
                    'throat shear under the full separating load')
        led.revolve(oid, oname, '10_case', role, 'pressure_boundary',
                    d['other']['material'], prof, dims, declared=declared,
                    holes=[dict(holes[0])], tags=tags,
                    extra=dict(extra, joint=ids['joint']))
    # Yük yayma halkası (yumuşak üyenin üstünde, öteki üyenin malzemesi).
    x_head, x_nut = x_mate, x_hub
    for side, ring_mm in d['spread_ring_mm'].items():
        if ring_mm <= 0.0:
            continue
        if side == 'mate':
            xs = (x_mate - s * ring_mm, x_mate)
            x_head, mat = x_mate - s * ring_mm, basis['case_material']
        else:
            xs = (x_hub, x_hub + s * ring_mm)
            x_nut, mat = x_hub + s * ring_mm, d['other']['material']
        led.revolve(
            f"{ids['fasteners'][0]}-ring-{side}",
            f"{ids['fasteners'][1]}_load_ring_{side}", '60_fasteners',
            'fastener', 'structural', mat,
            pr.rect(min(xs), max(xs), r_bc - geo['edge_mm']
                    if side == 'mate' else max(
                        r_bc - geo['edge_mm'], r_t + h), r_o),
            {'thickness_mm': led.calc(
                ring_mm, 'bolt_group', fn, 'spreads the bolt proof load so '
                'the softer clamped part does not yield (cone d + 1.6 h)'),
             'bolt_hole_diameter_mm': led.standard(geo['hole_d'], 'ISO273',
                                                   fn),
             'bolt_circle_diameter_mm': led.rule(2.0 * r_bc,
                                                 'BOLT_CIRCLE_RULE')},
            declared=['one-piece load-spreading ring under the washers'],
            holes=[dict(holes[0])], extra={'joint': ids['joint']})
    add_fasteners(led, ids, d['size'], d['property_class'], d['bolt'], n,
                  count_dim, r_bc, x_head, x_nut, fn, d['bolts'])


#: Birleşimin sıcaklığı yayımlanmıyorsa cıvata kaydına yazılan neden.
BOLT_TEMPERATURE_UNKNOWN = (
    'no metal temperature is solved at this joint; the bolts are checked with '
    'their room-temperature strength')


def _unknown_bolt_temperature(basis: Dict, property_class: str) -> Dict:
    """Sıcaklığı çözülmeyen birleşimin kaydı: neden ve eldeki ipuçları.

    Sayı değişmez; ama yanıtta komşu bir sıcaklık varsa (rejeneratif motorda
    ceketten dönen yakıtın kapağı) cıvatanın o sıcaklıkta koruyacağı oran
    yazılır ki okuyan payın ne kadar küçüldüğünü görsün."""
    out = {'status': 'not_evaluated', 'reason': BOLT_TEMPERATURE_UNKNOWN}
    T = basis.get('closure_temperature_k')
    if T is not None and T > BOLT_AMBIENT_MAX_K:
        kalan = bolt_strength_factors(property_class, T)['proof'] \
            if T <= bolt_temperature_limit_k(property_class) else None
        out.update(
            closure_temperature_k=T, strength_factor_at_closure=kalan,
            reason=f'{BOLT_TEMPERATURE_UNKNOWN}. The closure next to them is '
            f'at {T:.0f} K; at that temperature class {property_class} '
            + ('has no strength data' if kalan is None else
               f'keeps {kalan:.2f} of its room-temperature strength'))
    elif (basis.get('metal_temperature') or {}).get(
            'status') == 'not_evaluated':
        out['reason'] = (
            f'{BOLT_TEMPERATURE_UNKNOWN}, while the flange uses the yield '
            'strength of an assumed hot wall. Check the bolts again once the '
            'wall temperature is solved')
    return out


def _bolt_temperature_fields(basis: Dict, d: Dict) -> Dict:
    """Cıvatanın sıcaklığı ve dayanım çarpanı (denetim bloğunun alanları)."""
    T, cls, g = basis.get('bolt_temperature_k'), d['property_class'], d['bolts']
    if T is None:
        return {'bolt_temperature_k': None, 'bolt_strength_factor': None,
                'bolt_temperature': _unknown_bolt_temperature(basis, cls)}
    f = bolt_strength_factors(cls, T)
    return {'bolt_temperature_k': T, 'bolt_strength_factor': f['proof'],
            'bolt_temperature': {
                'status': 'solved', 'property_class': cls,
                'limit_k': bolt_temperature_limit_k(cls),
                'ultimate_factor': f['ultimate'],
                'thermal_preload_change_n': g.get('thermal_preload_change_n'),
                'preload_retained_hot': g.get('preload_retained_hot'),
                'rule': 'bolt temperature = mean temperature of the flange '
                        'ring; preload change from unequal expansion is '
                        'added on the side where it hurts; relaxation and '
                        'creep of the hot bolt are not modelled, so the '
                        'preload must be checked again after a hot firing; '
                        'the chill-down before ignition is not evaluated: a '
                        'flange colder than its bolts loses preload',
                'source': f['source']}}


def _check_block(basis: Dict, d: Dict, ids: Dict) -> Dict:
    geo, g = d['geometry'], d['bolts']
    sf = dict(d['flange']['safety_factors'])
    sf.update(d['other']['safety_factors'])
    sf['weld_throat'] = pr.weld_capacity_n(
        d['weld_leg_mm'], 2.0 * basis['r_tube'],
        basis.get('hub_yield') or basis['case_yield']) \
        / d['separating_force_n']
    if 'weld_leg_mm' in d['other']:
        sf['mate_weld_throat'] = pr.weld_capacity_n(
            d['other']['weld_leg_mm'], 2.0 * d['other']['seat']['r_in'],
            d['other']['weld_yield_mpa']) / d['separating_force_n']
    s = 1.0 if d['end'] == 'fwd' else -1.0
    x_face = basis['x_fwd'] if d['end'] == 'fwd' else basis['x_aft']
    w, nut = ft.PLAIN_WASHER[d['size']]['h'], ft.HEX_NUT[d['size']]['m']
    mate_t = d['other']['thickness_mm'] + d['spread_ring_mm']['mate']
    x_a = x_face - s * (mate_t + w + ft.HEX_BOLT[d['size']]['k'])
    x_b = x_face + s * max(
        d['flange']['thickness_mm'] + d['weld_leg_mm'],
        d['bolt']['length_mm'] - mate_t - w,
        d['flange']['thickness_mm'] + d['spread_ring_mm']['case'] + w + nut)
    target = basis['sf']
    structural_ok = all(v >= (1.0 if k.endswith('_on_limit') else target)
                        * (1.0 - 1e-9) for k, v in sf.items())
    out = {
        'joint': ids['joint'], 'mate': d['mate'],
        'designation': f"{d['count']} x {d['size']} x "
        f"{d['bolt']['length_mm']:g} - {d['property_class']}",
        'bolt_count_source': d['count_source'],
        'count_for_strength': d['count_for_strength'],
        'count_for_tightness': d['count_for_tightness'],
        'design_pressure_bar': basis['p_mpa'] * 10.0,
        'target_safety_factor': target,
        'design_factor': basis.get('factor'),
        'seal_diameter_mm': d['seal_diameter_mm'],
        'seal_land_mm': {k: v for k, v in d['seal'].items()},
        'separating_force_n': d['separating_force_n'],
        'bolt_load_with_prying_n': d['bolt_load_n'],
        'preload_n': g['preload_n'],
        'preload_limited_by': g['preload_limited_by'],
        'bolt_circle_diameter_mm': geo['bolt_circle_d'],
        'flange_outer_diameter_mm': 2.0 * geo['outer_r'],
        'bolt_hole_diameter_mm': geo['hole_d'],
        'tightening_torque_nm': g.get('tightening_torque_nm'),
        'bolt_safety_factors': g['safety_factors'],
        'bolt_limits': g.get('limits'),
        'structural_safety_factors': sf,
        'flange_rotation_deg': d['flange']['rotation_deg'],
        'flange_thickness_over_wall': d['flange']['thickness_mm']
        / basis['load_wall'],
        'load_spreading_ring_mm': d['spread_ring_mm'],
        'grip_mm': d['grip_mm'],
        **_bolt_temperature_fields(basis, d),
        **({'bolt_length_note': d['bolt']['length_note']}
           if d['bolt'].get('length_note') else {}),
        'occupied_x_mm': sorted((x_a, x_b)),
        'occupied_r_max_mm': geo['outer_r'],
        'sizes_tried': d['tried'],
        'ok': bool(g['ok'] and structural_ok and d['pitch_ok'])}
    if 'prying' in d:
        out['prying'] = d['prying']
    seat = d['other'].get('seat')
    if seat and 'projected_area' in seat:
        out['nozzle_seat'] = {
            'projected_bearing_stress_mpa': basis['p_mpa'] * math.pi
            * seat['r_rim'] ** 2 / seat['projected_area'],
            'seat_width_mm': seat['r_rim'] - seat['r_in'],
            'note': 'compare with the nozzle housing compressive strength '
                    '(the nozzle is sized by its own part)'}
    return out


def _roll_up(led: 'pr.Ledger', designs: Dict[str, Dict]) -> None:
    """B1 §2.6 denetim adları: ``bolt_pitch``, ``edge_distance``,
    ``weld_throat``."""
    rows = {k: d for k, d in designs.items() if d.get('feasible')}
    if not rows:
        return
    led.checks['bolt_pitch'] = {
        'evaluated': True, 'ok': all(d['pitch_ok'] for d in rows.values()),
        'joints': {k: {'pitch_mm': d['pitch_mm'],
                       'min_mm': d['pitch_min_mm'],
                       'max_mm': d['pitch_max_mm'], 'ok': d['pitch_ok']}
                   for k, d in rows.items()}}
    led.checks['edge_distance'] = {
        'evaluated': True, 'ok': True, 'joints': {k: {
            'edge_mm': d['geometry']['edge_mm'],
            'min_mm': EDGE_DISTANCE_FACTOR
            * ft.nominal_diameter_mm(d['size'])} for k, d in rows.items()}}
    led.checks['weld_throat'] = {
        'evaluated': True, 'ok': all(
            led.checks['joints'][k]['structural_safety_factors']
            ['weld_throat'] >= led.checks['joints'][k]
            ['target_safety_factor'] * (1.0 - 1e-9) for k in rows),
        'joints': {k: {'throat_mm': math.sqrt(0.5) * d['weld_leg_mm']}
                   for k, d in rows.items()}}


def _context_mate(basis: Dict, motor_type: str) -> Dict:
    """Ön birleşimin karşı parçası öteki kulvarların kayıtlarından.

    * kayıt ``dims.flange_thickness_mm`` taşıyorsa (ör. L17 gövdesi) o flanş
      aynen kullanılır (``given``);
    * enjektör kubbesi (L02 / H04) varsa ağzına flanş halkası kaynaklanır
      (``dome_flange``);
    * yoksa düz kapak (``head``). Sıvıda plaka çiziliyorsa kapağın arkası
      manifolddur: birleşim oda basıncıyla değil, plakanın gördüğü manifold
      basıncıyla (marş ve vana koçu dahil) boyutlanır (3.1.0, D10: film 10 kN
      motorda plaka 61 ve 300 bar'la, kapağı 50 bar'la hesaplanıyordu).
    """
    skip = (pr.CASE_IDS[motor_type], pr.NOZZLE_IDS[motor_type],
            pr.HEAD_IDS[motor_type])
    dome = None
    for pid, part in sorted(basis['context_parts'].items()):
        if pid in skip:
            continue
        key = (part.get('material') or {}).get('key')
        props = pr._material_data(key)
        if props is None:
            continue
        # Kaydın kendi emniyet bloğu dayanımı veriyorsa o; yoksa oda
        # sıcaklığı değeri (kubbe itici tarafındadır, gaz tarafı kapağın
        # sıcaklıkla indirgenmiş akması ona uygulanmaz).
        safety = part.get('safety') or {}
        y = pr.positive(safety.get('yield_strength_MPa')) or \
            float(props['yield_strength']) / 1e6
        t = pr.positive((((part.get('dims') or {}).get(
            'flange_thickness_mm')) or {}).get('value'))
        if t is not None:
            return {'mate': 'given', 'part': pid, 'thickness_mm': t,
                    'material': part['material'], 'yield_mpa': y}
        prof = pr.profile_points(part.get('geometry'))
        if pid == DOME_IDS.get(motor_type) and prof:
            chain = pr._outer_chain(prof)
            r_o = max(chain, key=lambda q: q[0])[1]
            wall = r_o - basis['r_bore']
            if wall > 0.0:
                # Kubbenin içi manifold basıncındadır; birleşim onu ayırır.
                # Her yük hâli kendi hedefiyle SF'ye indirgenir (ör. açılış
                # darbesi hedef 1,0: p * 1/SF).
                cases = _case_pressures(safety, basis['sf'], 'pressure_bar')
                surekli = pr.positive(((safety.get('load_cases') or {}).get(
                    'steady') or {}).get('pressure_bar'))
                dome = {'mate': 'dome_flange', 'part': pid,
                        'p_mpa': max(cases + [basis['p_mpa']]),
                        'p_sustained_mpa': None if surekli is None else max(
                            surekli / 10.0, basis['p_mpa']), 'shell': {
                    'r_bore': basis['r_bore'], 'wall': wall,
                    'load_wall': wall, 'r_outer': r_o, 'yield': y,
                    'props': props, 'material': part['material'],
                    'chain': chain,
                    'curved': pr.is_curved(part['geometry'])}}
    if dome is not None:
        return dome
    kapak = {'mate': 'head', 'part': None}
    plaka = basis['context_parts'].get('L01') if motor_type == 'liquid' \
        else None
    yuk = ((plaka or {}).get('safety') or {}).get('load_cases') or {}
    dolu = pr.positive((yuk.get('start_shutdown') or {}).get('load_bar'))
    if dolu is not None:
        # Plaka kabuğun iç çapını doldurur. Marş/kesme yükü (P_man - 0) dolu
        # manifoldun kendi basıncıdır: sürekli hâl odur. Koç kısa yüktür,
        # hedefi 1,0'dır.
        kapak.update(
            p_mpa=max(_case_pressures(plaka['safety'], basis['sf'],
                                      'load_bar') + [basis['p_mpa']]),
            p_sustained_mpa=max(dolu / 10.0, basis['p_mpa']))
    return kapak


def _case_pressures(safety: Dict, sf: float, field: str) -> List[float]:
    """Yük hâllerinin basınçları [MPa], her biri kendi hedefiyle ``sf``ye
    indirgenmiş (ör. hedefi 1,0 olan açılış darbesi: p * 1/SF)."""
    return [pr.positive(c.get(field)) * float(
        pr.positive(c.get('target')) or sf) / sf / 10.0
        for c in (safety.get('load_cases') or {}).values()
        if isinstance(c, dict) and pr.positive(c.get(field))]


#: Baş tarafa sıcak gaz (ön yakıcı ürünü) giren çevrimler: kapağın sıcaklığı
#: bilinmez. Genleşmeli çevrim burada değildir (3.1.0, D10): baş tarafa ceketten
#: çıkıp türbinde soğuyan yakıt girer; ceket çıkış sıcaklığı üst sınırdır.
HOT_HEAD_CYCLES = ('staged_combustion', 'full_flow_staged')
#: Kapağın en düşük hesap sıcaklığı [K]: kriyojenik iticinin soğukta artan
#: dayanımı sayılmaz.
CLOSURE_MIN_TEMPERATURE_K = 300.0
_COOLANT_EXIT = 'cooling_system.coolant_exit_temperature'


def closure_metal_temperature(motor_data) -> Dict:
    """Sıvıda enjektör plakasının arkasındaki düz kapağın sıcaklığı.

    Tek katmanlı cidarda motorun yayımladığı ``head_closure`` kaydı
    (``joint_temperature``). Rejeneratif cidarda o blok yoktur: kapağı ıslatan
    en sıcak sıvı ceketten dönen yakıttır, hesap sıcaklığı onun ceket çıkış
    sıcaklığıdır (conta hesabıyla aynı alan). ``status`` ``'solved'`` değilse
    ``reason`` doludur; dayanım yayımlanan (sıcak cidar) değerde kalır."""
    blok = (motor_data.get('structural_analysis') or {}).get(
        'joint_metal_temperature')
    if isinstance(blok, dict):
        return dict(blok.get('head_closure') or {
            'status': 'not_evaluated',
            'reason': 'no closure temperature in this result'})
    cevrim = pr.lookup_raw(motor_data, 'detailed_feed_system.engine_cycle')
    T, _f = pr.lookup(motor_data, (_COOLANT_EXIT,))
    if cevrim is None or T is None:
        return {'status': 'not_evaluated', 'reason': 'this result does not '
                'carry ' + ('detailed_feed_system.engine_cycle'
                            if cevrim is None else _COOLANT_EXIT)}
    if cevrim in HOT_HEAD_CYCLES:
        return {'status': 'not_evaluated', 'reason': 'hot gas enters the '
                'head in this cycle; the closure temperature is not solved'}
    return {'status': 'solved',
            'temperature_k': max(T, CLOSURE_MIN_TEMPERATURE_K),
            'source': _COOLANT_EXIT + ': the hottest liquid that wets the '
            'head is the fuel returning from the cooling jacket'}


def closure_at_own_temperature(basis: Dict, motor_data) -> tuple:
    """Düz kapağın dayanımı kendi sıcaklığında: ``(taban, kayıt)``.

    Yayımlanan kapak kalınlığı motorun en sıcak cidar noktasındaki akmayla
    boyutlanmıştır; aynı bağıntı (t ∝ 1/√σ) kendi sıcaklığına taşınır.
    Plaka çizilmiyorsa kapağı gaz görür: hiçbir şey değişmez."""
    kayit = closure_metal_temperature(motor_data)
    if kayit.get('status') != 'solved':
        return basis, kayit
    if 'L01' not in basis['context_parts']:
        return basis, {'status': 'not_evaluated', 'reason': 'no injector '
                       'plate is drawn, so the chamber gas reaches the '
                       'closure'}
    T, props = kayit['temperature_k'], basis['head_props']
    sinir = jt.beyond_data(props, T)
    eski, _f = pr.lookup(motor_data, pr.HEAD_YIELD_FIELDS)
    if sinir is not None or eski is None:
        return basis, dict(kayit, status='not_evaluated', reason=(
            f'{T:.0f} K is beyond the strength data of the closure material'
            if sinir is not None else pr.HEAD_YIELD_FIELDS[0] + ' missing'))
    yeni = jt.yield_mpa(props, T)
    if yeni < eski:
        # Kapak cidardan sıcak olamaz; veri böyle diyorsa düşük değer kalır.
        return basis, dict(kayit, yield_mpa=eski, hot_wall_yield_mpa=eski)
    alan = 'part_flange_joint.closure_metal_temperature'
    return dict(basis, head_yield=yeni, head_allowable=yeni / basis['sf'],
                head_thickness=pr.ceil_step(
                    basis['head_thickness'] * math.sqrt(eski / yeni)),
                fields=dict(basis['fields'], head_yield=alan)), dict(
        kayit, yield_mpa=yeni, hot_wall_yield_mpa=eski,
        published_thickness_mm=basis['head_thickness'])


def _closure_without_flange(led: 'pr.Ledger', basis: Dict, ids: Dict,
                            kayit: Dict) -> Dict:
    """Baş flanşı boyutlanamayan motorda düz kapak (L16) kaydı.

    Cıvata yükü yoktur: UG-34'ün basınç terimi ve yayımlanan kapağın kendi
    sıcaklığına taşınmış eti, büyüğü. Döner denetim kaydı."""
    d, p = 2.0 * basis['r_bore'], basis['p_mpa']
    need = ug34_thickness(d, p, basis['head_allowable'])
    t = max(basis['head_thickness'], pr.ceil_step(need))
    oid, oname, role = ids['other']
    x = basis['x_fwd']
    led.revolve(
        oid, oname, '10_case', role, 'pressure_boundary',
        basis['head_material'], pr.rect(x - t, x, 0.0, basis['r_tube']),
        {'thickness_mm': led.calc(
            t, 'ug34', 'hrma.analysis.part_flange_joint'
            '._closure_without_flange', f'required {need:.3f} mm at '
            f"{kayit['temperature_k']:.0f} K; no bolt moment")},
        declared=['disc of the case outer diameter: the head flange could '
                  'not be sized, so how the closure is held is not drawn'],
        extra={'replaces_plan_part': oid})
    return {'part': oid, 'thickness_mm': t, 'required_mm': need,
            'unsupported_diameter_mm': d, 'design_pressure_bar': p * 10.0,
            'yield_mpa': basis['head_yield'],
            'target_safety_factor': basis['sf'],
            'safety_factor': basis['sf'] * (t / need) ** 2}


def _catalog_rows(motor_type: str):
    return {
        'solid': (('S03', 'aft_closure_nozzle_retainer', '10_case',
                   'retainer', 'pressure_boundary'),
                  ('S14', 'closure_bolts', '60_fasteners', 'fastener',
                   'fastener')),
        'hybrid': (('H12', 'aft_flange_nozzle_retainer', '10_case', 'flange',
                    'pressure_boundary'),
                   ('H14', 'closure_bolts', '60_fasteners', 'fastener',
                    'fastener')),
        'liquid': (('L12', 'head_and_nozzle_flanges', '10_case', 'flange',
                    'pressure_boundary'),
                   ('L15', 'oring_seals_and_bolts', '60_fasteners',
                    'fastener', 'fastener'))}[motor_type]


def single_design_factor(basis: Dict, motor_data) -> Dict:
    """Karar K6: iki katsayı ÇARPILMAZ, büyüğü geçer.

    Tasarım basıncı, işletme basıncının (``chamber_pressure``) kural katsayısı
    katıdır (hibrit ve sıvıda 1,5); aynı parça ayrıca kullanıcının SF'siyle
    akmaya indirgeniyordu → toplam SF × 1,5. Burada hesap işletme basıncında,
    izin verilen gerilme ``sigma_y / max(SF, kural)`` ile yapılır. Dönüş:
    değişmiş taban + ``factor`` kaydı. İşletme basıncı yanıtta yoksa taban
    aynen kalır (``status = 'not_evaluated'``)."""
    meop, field = pr.lookup(motor_data, ('chamber_pressure',))
    p_d = basis['p_mpa'] * 10.0
    kayit = {'user_target': basis['sf'], 'design_pressure_bar': p_d,
             'operating_pressure_bar': meop, 'operating_pressure_field': field,
             'rule': 'total factor = max(user target, rule pressure factor); '
                     'the two are not multiplied'}
    if meop is None or p_d < meop * (1.0 - 1e-9):
        return dict(basis, factor=dict(
            kayit, status='not_evaluated', rule_factor=None,
            total=basis['sf'], reason='chamber_pressure is missing or above '
            'the published design pressure'))
    kural = p_d / meop
    toplam = max(basis['sf'], kural)
    return dict(basis, p_mpa=meop / 10.0, sf=toplam,
                case_allowable=basis['case_yield'] / toplam,
                head_allowable=(basis['head_yield'] or 0.0) / toplam or None,
                factor=dict(kayit, status='ok', rule_factor=kural,
                            total=toplam, governing='user target'
                            if basis['sf'] >= kural else 'rule factor'))


def size_parts(motor_data, motor_type: str,
               context: Optional[Dict] = None) -> Dict:
    """Cıvatalı birleşimlerin parça kayıtları (tek imza).

    ``context`` (isteğe bağlı): ``parts`` öteki parçaların kayıtları;
    ``bolt_property_class``; ``forward_closure_joint`` ve
    ``aft_closure_joint`` (katı; ``'retaining_ring'`` | ``'bolted'``);
    ``chamber_nozzle_joint`` = ``'bolted'`` | ``'integral'`` (sıvı; verilmezse
    rejeneratif iki katmanlı cidarda ``'integral'``: soğutma kanalları cıvatalı
    birleşimi kesintisiz geçemez); ``flange_prying`` = ``None`` |
    ``'ring_compatibility'`` (``PRYING_MODELS``).
    """
    led = pr.Ledger(motor_type, dict(pr.SOURCES, **SOURCES),
                    dict(pr.LAYOUT_RULES, **LAYOUT_RULES), GENERATOR_ID)
    ctx = context if isinstance(context, dict) else {}
    basis = pr.design_basis(motor_data, motor_type, context)
    rows = _catalog_rows(motor_type)
    if basis['missing']:
        return pr.skip_all(led, rows, basis)
    basis = single_design_factor(basis, motor_data)
    led.checks['design_factor'] = basis['factor']
    led.checks['joints'] = {}
    kapak = None
    if motor_type == 'liquid':
        basis, kapak = closure_at_own_temperature(basis, motor_data)
        if kapak.get('status') == 'solved':
            basis = dict(basis, closure_temperature_k=kapak['temperature_k'])
        led.checks['closure_temperature'] = kapak
    user_plan = pr.published_bolt_plan(motor_data)
    designs: Dict[str, Dict] = {}
    mate_id, _n, mate_group, mate_role, mate_cls = rows[0]

    ends = ['fwd', 'aft']
    if motor_type == 'solid':
        choice = pr.forward_retention_choice(basis, ctx, user_plan)
        led.checks['forward_closure_joint_type'] = choice['type']
        if choice['type'] == 'retaining_ring':
            ends.remove('fwd')
    if motor_type == 'liquid':
        joint = ctx.get('chamber_nozzle_joint')
        if joint not in (None, 'bolted', 'integral'):
            raise ValueError("context['chamber_nozzle_joint'] must be "
                             "'bolted' or 'integral'")
        wall_model = pr.lookup_raw(
            motor_data, 'structural_analysis.chamber_structure.wall_model')
        if joint is None:
            joint = ('integral' if wall_model == 'two_layer_regenerative'
                     else 'bolted')
            why = (f'wall_model = {wall_model!r}: the regenerative channels '
                   'run through the chamber-nozzle plane, a bolted joint '
                   'would cut them; the chamber and nozzle are one welded '
                   'body')
        else:
            why = 'requested by the caller'
        if joint == 'integral':
            ends.remove('aft')
            led.skip('L12-nozzle', 'nozzle_end_flange', '10_case', 'flange',
                     'pressure_boundary', 'not_applicable',
                     'no chamber-nozzle flange in this configuration: ' + why
                     + "; pass chamber_nozzle_joint = 'bolted' to size one")
    if basis.get('nozzle_chain') is None and 'aft' in ends:
        ends.remove('aft')
        led.skip(mate_id if motor_type != 'liquid' else 'L12-nozzle',
                 rows[0][1] if motor_type != 'liquid' else
                 'nozzle_end_flange', mate_group, mate_role, mate_cls,
                 'field_missing', 'the nozzle outer contour is not placed, so '
                 'the aft joint has no seat to size', fields=[
                     'throat_diameter', 'exit_diameter'])

    common_basis = basis
    segmanli = False
    for end in ends:
        ids = JOINTS[(motor_type, end)]
        # ``closure_bolt_count`` kapak birleşimini tarif eder (çözücü onu oda
        # iç çapındaki kapağa uygular); arka birleşim burada boyutlanır.
        plan = user_plan if end == 'fwd' else {}
        opts = {'property_class': ctx.get('bolt_property_class')
                or plan.get('property_class')}
        if plan:
            opts.update(count=plan['count'], size=plan['size'])
        if ctx.get('flange_prying') is not None:
            opts['prying_model'] = ctx['flange_prying']
        opts['selection'] = JOINT_SELECTION[motor_type]
        mate, partner = ids['mate'], None
        basis = dict(common_basis)
        # Ablatif kabuk iki ucunda farklıdır (ön bilezik, nozul ağzına
        # kalınlaşan arka uç): her birleşim kaynaklandığı kesiti okur.
        kesit = (basis['context_parts'].get(pr.CASE_IDS[motor_type])
                 or {}).get({'fwd': 'front_shell_r_mm',
                             'aft': 'aft_shell_r_mm'}[end])
        if kesit:
            basis.update(r_bore=kesit[0], r_tube=kesit[1],
                         wall=kesit[1] - kesit[0],
                         load_wall=kesit[1] - kesit[0])
        if end == 'fwd':
            partner = _context_mate(basis, motor_type)
            mate = partner['mate']
            opts['context_mate'] = partner
            basis['mate_shell'] = partner.get('shell')
            basis['p_mpa'] = partner.get('p_mpa') or basis['p_mpa']
            basis['p_sustained_mpa'] = partner.get('p_sustained_mpa')
        elif mate == 'nozzle_flange':
            wall = min(basis['load_wall'], basis.get('nozzle_wall')
                       or basis['load_wall'])
            basis['mate_shell'] = dict(
                case_shell(basis), chain=basis['nozzle_chain'],
                curved=basis.get('nozzle_curved', False),
                r_outer=basis['nozzle_chain'][0][1], load_wall=wall,
                follows_case=True)
        if mate == 'retainer':
            seat = nozzle_seat(basis['nozzle_chain'], basis['x_aft'],
                               basis['r_bore'])
            if seat['r_rim'] - seat['r_clear'] < NOZZLE_SEAT_MIN_WIDTH_MM:
                led.skip(mate_id, rows[0][1], mate_group, mate_role, mate_cls,
                         'fit_failed',
                         f"the nozzle exit (outer radius with clearance "
                         f"{seat['r_clear']:.2f} mm) does not pass through a "
                         'ring that still holds the nozzle entry shoulder '
                         f"(outer radius {seat['r_rim']:.2f} mm): this "
                         'nozzle needs a flange of its own; missing input: '
                         'a metallic nozzle housing with an entry flange',
                         fields=['nozzle_geometry.nozzle_construction'
                                 '.housing'])
                if motor_type == 'solid':
                    led.checks['aft_closure_joint'] = {
                        'type': None, 'reason_code': 'exit_does_not_pass',
                        'reason': led.not_modelled[-1]['reason'],
                        'request_rejected': None}
                continue
        # V310/T3: tek katmanlı sıvı cidarında flanş, motorun en sıcak
        # noktasında değil kendi istasyonundadır (``joint_temperature``).
        if end == 'fwd' and basis.get('closure_temperature_k') and \
                jt.station(motor_data, end) is None:
            # Rejeneratif: baş cıvataları ceketten dönen yakıtın ıslattığı
            # kapakla aynı sıcaklıkta sayılır.
            basis['bolt_temperature_k'] = basis['closure_temperature_k']
        d, basis = jt.design_at_station(
            basis, jt.station(motor_data, end) if motor_type == 'liquid'
            else None, lambda b: design_joint(b, end, mate, opts))
        surekli = basis.get('p_sustained_mpa')
        if not d['feasible'] and end == 'fwd' and motor_type == 'liquid' \
                and surekli and basis['p_mpa'] > surekli * (1.0 + 1e-9):
            d = dict(d, reason=d['reason'] + (
                f'. The start ram ({basis["p_mpa"] * basis["sf"] * 10.0:.0f} '
                'bar, four times the supply pressure, no yielding allowed) '
                'sets this joint'))
        if motor_type == 'solid' and end == 'aft':
            # 3.1.0 (G4): ölçütleri tutan en hafif arka birleşim; kullanıcı
            # tipi seçebilir. Segmanlı birleşim ``part_aft_ring``dedir.
            istek, taninmayan = ar.requested_type(motor_data, ctx)
            secim = ar.choose_aft_joint(
                basis, d, joint_mass_kg(basis, d)['total']
                if d['feasible'] else None, istek)
            led.checks['aft_closure_joint'] = {
                'type': secim['type'], 'reason': secim['reason'],
                'reason_code': secim['reason_code'],
                'requested_type': istek, 'request_not_recognised': taninmayan,
                'request_rejected': secim['request_rejected'],
                'bolted_mass_kg': secim['bolted_mass_kg'],
                'retaining_ring_mass_kg': ((secim['design'] or {}).get(
                    'mass_kg') or {}).get('total')}
            if secim['type'] == 'retaining_ring':
                led.checks['joints'][ids['joint']] = ar.check_block(
                    basis, secim['design'], secim)
                ar.emit(led, basis, secim['design'])
                segmanli = True
                continue
        designs[ids['joint']] = d
        if not d['feasible']:
            pid = ids['other'][0] if end == 'aft' else ids['case'][0]
            # Sıcaklık yüzünden boyutlanmayan birleşim "yerine sığmıyor"
            # değildir: Türkçe ekran nedeni bu koddan okur.
            sicak = d.get('beyond_bolt_strength') or d.get(
                'beyond_strength_data')
            led.skip(pid, ids['other'][1] if end == 'aft' else
                     ids['case'][1], '10_case', 'flange',
                     'pressure_boundary', 'calc_status_not_sized' if sicak
                     else 'fit_failed', d['reason'],
                     extra={'evaluated': d})
            led.checks['joints'][ids['joint']] = {
                'joint': ids['joint'], 'ok': False, 'reason': d['reason'],
                **({'bolt_temperature_k': basis['bolt_temperature_k'],
                    'bolt_strength_factor': None,
                    'bolt_temperature': d['beyond_bolt_strength']}
                   if d.get('beyond_bolt_strength') else {}),
                **({'metal_temperature': basis['metal_temperature']}
                   if basis.get('metal_temperature') else {})}
            if mate == 'head' and kapak and kapak.get('yield_mpa'):
                led.checks['joints'][ids['joint']]['closure'] = \
                    _closure_without_flange(led, basis, ids, kapak)
            continue
        count_dim = led.field(d['count'], f"{plan['field']}.bolt_count",
                              'user') if plan else led.calc(
            d['count'], 'bolt_group',
            'hrma.analysis.part_flange_joint.design_joint',
            f"strength needs {d['count_for_strength']}, tight pitch needs "
            f"{d['count_for_tightness']}")
        block = _check_block(basis, d, ids)
        if basis.get('metal_temperature'):
            block['metal_temperature'] = basis['metal_temperature']
        led.checks['joints'][ids['joint']] = block
        if partner is not None and partner['part']:
            led.checks['joints'][ids['joint']]['mate_part'] = partner['part']
        _emit(led, basis, d, ids, count_dim)
        # Komşu parçalar (manifold, ceket) bu kutunun dışında kalmalı:
        # cıvata, somun ve anahtar payı dahil.
        next(p for p in led.parts if p['id'] == ids['case'][0])[
            'keep_out_mm'] = {
                'x_mm': block['occupied_x_mm'],
                'r_mm': [basis['r_tube'], block['occupied_r_max_mm']]}
    listed = {r['id'].split('-')[0] for r in led.parts + led.not_modelled}
    for pid, name, group, role, cls in rows:
        if pid not in listed and segmanli:
            led.skip(pid, name, group, role, cls, 'not_applicable',
                     'the nozzle is held by a retaining ring in this motor, '
                     'so there are no closure bolts')
        elif pid not in listed:
            led.skip(pid, name, group, role, cls, 'fit_failed',
                     'no bolted joint could be sized in this motor; see '
                     'checks.joints')
    _roll_up(led, designs)
    rapor = (motor_data or {}).get(ar.REPORT_KEY) if isinstance(
        motor_data, dict) else None
    if motor_type == 'solid' and isinstance(rapor, list):
        rapor.append(led.checks)
    return led.result()
