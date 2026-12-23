"""Bağlantı elemanı standart tabloları (V308 parça FLANS; CAD v2 B1 §3.2).

Tek görevi VERİ taşımaktır: ISO 4014 / ISO 4017 cıvata, ISO 4032 somun,
ISO 7089 pul, DIN 472 iç segman ve O-ring yuvası (NASA SP-125 Tablo 9-5).
Hesap ``hrma/analysis/part_*.py`` modüllerindedir.

Tekrar yazılmayan ölçüler (tek tanım ``hrma/analysis/bolted_joint.py``):
diş gerilme alanı, baş yatak yüzü ``d_w`` ve ISO 273 orta geçme deliği.

Kaynak durumu
-------------
Standartların kendisinin yerel kopyası YOKTUR. Değerler üretici/dağıtıcı
tablolarından okundu ve iki bağımsız yolla sınandı (22 Aralık 2026):

* ISO 4014 / 4032 / 7089: fasteners.eu tabloları.
* DIN 472: Aspen Fasteners "Metric DIN 472 spec" (yük sütunlarıyla) ve
  Mädler K43 N79 (d1 <= 110 mm, yuvarlanmamış d2 / m / n). Aspen ölçüleri
  üç anlamlı basamağa yuvarlar (d1 = 100 için d2 = 104; gerçek 103,5);
  Mädler'de olmayan satırlarda d2, tablonun kendi yuva kapasitesinden
  ``F_N = 200 * (pi/4)(d2^2 - d1^2) / 1.2`` ile geri çıkarılan 0,5 mm
  basamağıdır. Bu özdeşlik HER satırda bekçilidir
  (``tests/test_v308_parca_flans_tables.py``). Aspen'in d1 = 82 satırı
  kendi içinde tutarsız olduğu için (s = 3,0 ama m = 2,7) tabloya ALINMADI.
  İki baskı hatası düzeltildi: d1 = 30 segman kapasitesi "137" -> 13,7 kN ve
  d1 = 38 yuva kapasitesi "22,5" -> 20,5 kN (özdeşlik 20,4 verir; komşu
  satırlar 19,8 ve 27,0). d1 = 150 satırının basılı 191 kN'u özdeşliğin
  %4,3 ALTINDADIR; güvenli taraf olduğu için olduğu gibi bırakıldı.

Kullanıcıya görünen metinler İngilizce'dir.
"""

from typing import Dict, Optional, Tuple

__all__ = [
    'BOLT_SIZES', 'THREAD_PITCH_MM', 'HEX_BOLT', 'BOLT_LENGTH_SERIES_MM',
    'ISO4014_LENGTH_RANGE_MM', 'ISO4017_LENGTH_RANGE_MM', 'HEX_NUT',
    'PLAIN_WASHER', 'DIN472', 'ORING_GROOVE_SP125', 'STANDARD_TABLES',
    'nominal_diameter_mm', 'thread_length_mm', 'select_bolt_length',
    'retaining_ring_for_bore',
]

#: Kaba dişli boylar (``bolted_joint.THREAD_STRESS_AREA_MM2`` ile aynı küme;
#: eşitlik bekçilidir).
BOLT_SIZES: Tuple[str, ...] = (
    'M4', 'M5', 'M6', 'M8', 'M10', 'M12', 'M14', 'M16', 'M18', 'M20', 'M22',
    'M24')

#: ISO 261 kaba diş hatvesi P [mm].
THREAD_PITCH_MM: Dict[str, float] = {
    'M4': 0.7, 'M5': 0.8, 'M6': 1.0, 'M8': 1.25, 'M10': 1.5, 'M12': 1.75,
    'M14': 2.0, 'M16': 2.0, 'M18': 2.5, 'M20': 2.5, 'M22': 2.5, 'M24': 3.0}

#: ISO 4014 altıköşe başlı cıvata: anahtar ağzı s (en büyük), baş yüksekliği
#: k (anma) [mm].
HEX_BOLT: Dict[str, Dict[str, float]] = {
    'M4': {'s': 7.0, 'k': 2.8}, 'M5': {'s': 8.0, 'k': 3.5},
    'M6': {'s': 10.0, 'k': 4.0}, 'M8': {'s': 13.0, 'k': 5.3},
    'M10': {'s': 16.0, 'k': 6.4}, 'M12': {'s': 18.0, 'k': 7.5},
    'M14': {'s': 21.0, 'k': 8.8}, 'M16': {'s': 24.0, 'k': 10.0},
    'M18': {'s': 27.0, 'k': 11.5}, 'M20': {'s': 30.0, 'k': 12.5},
    'M22': {'s': 34.0, 'k': 14.0}, 'M24': {'s': 36.0, 'k': 15.0}}

#: ISO 4014 / 4017 boy serisi [mm].
BOLT_LENGTH_SERIES_MM: Tuple[int, ...] = (
    8, 10, 12, 16, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 80, 90, 100,
    110, 120, 130, 140, 150, 160, 180, 200, 220, 240)

#: ISO 4014 (kısmi dişli) boy aralığı [mm]. Aralık sütununun ikinci kaynağı
#: YOK (kaynak doğrulanmadı): seçim bu aralığın dışına düşerse ISO 4017
#: denenir, o da tutmazsa boy REDDEDİLİR.
ISO4014_LENGTH_RANGE_MM: Dict[str, Tuple[int, int]] = {
    'M4': (25, 40), 'M5': (25, 50), 'M6': (30, 60), 'M8': (40, 80),
    'M10': (45, 100), 'M12': (50, 120), 'M14': (60, 140), 'M16': (65, 160),
    'M18': (70, 180), 'M20': (80, 200), 'M22': (90, 220), 'M24': (90, 240)}

#: ISO 4017 (boydan boya dişli) boy aralığı [mm] (kaynak doğrulanmadı).
ISO4017_LENGTH_RANGE_MM: Dict[str, Tuple[int, int]] = {
    'M4': (8, 40), 'M5': (10, 50), 'M6': (12, 60), 'M8': (16, 80),
    'M10': (20, 100), 'M12': (25, 120), 'M14': (30, 140), 'M16': (30, 150),
    'M18': (35, 150), 'M20': (40, 150), 'M22': (45, 150), 'M24': (50, 150)}

#: ISO 4032 altıköşe somun (biçim 1): anahtar ağzı s, en büyük yükseklik m
#: [mm].
HEX_NUT: Dict[str, Dict[str, float]] = {
    'M4': {'s': 7.0, 'm': 3.2}, 'M5': {'s': 8.0, 'm': 4.7},
    'M6': {'s': 10.0, 'm': 5.2}, 'M8': {'s': 13.0, 'm': 6.8},
    'M10': {'s': 16.0, 'm': 8.4}, 'M12': {'s': 18.0, 'm': 10.8},
    'M14': {'s': 21.0, 'm': 12.8}, 'M16': {'s': 24.0, 'm': 14.8},
    'M18': {'s': 27.0, 'm': 15.8}, 'M20': {'s': 30.0, 'm': 18.0},
    'M22': {'s': 34.0, 'm': 19.4}, 'M24': {'s': 36.0, 'm': 21.5}}

#: ISO 7089 düz pul (normal seri): iç çap d1 (en küçük), dış çap d2 (en
#: büyük), anma kalınlığı h [mm].
PLAIN_WASHER: Dict[str, Dict[str, float]] = {
    'M4': {'d1': 4.3, 'd2': 9.0, 'h': 0.8},
    'M5': {'d1': 5.3, 'd2': 10.0, 'h': 1.0},
    'M6': {'d1': 6.4, 'd2': 12.0, 'h': 1.6},
    'M8': {'d1': 8.4, 'd2': 16.0, 'h': 1.6},
    'M10': {'d1': 10.5, 'd2': 20.0, 'h': 2.0},
    'M12': {'d1': 13.0, 'd2': 24.0, 'h': 2.5},
    'M14': {'d1': 15.0, 'd2': 28.0, 'h': 2.5},
    'M16': {'d1': 17.0, 'd2': 30.0, 'h': 3.0},
    'M18': {'d1': 19.0, 'd2': 34.0, 'h': 3.0},
    'M20': {'d1': 21.0, 'd2': 37.0, 'h': 3.0},
    'M22': {'d1': 23.0, 'd2': 39.0, 'h': 3.0},
    'M24': {'d1': 25.0, 'd2': 44.0, 'h': 4.0}}

#: DIN 472 iç segman: delik d1 -> (segman kalınlığı s, radyal genişlik b,
#: yuva çapı d2, yuva genişliği m, en küçük dudak n, yuva kapasitesi F_N
#: [kN, yuva malzemesi akması 200 MPa], segman kapasitesi F_R [kN, keskin
#: köşeli dayama]) [mm].
_DIN472_ROWS = (
    # d1,  s,    b,    d2,    m,    n,   F_N,   F_R
    (20, 1.0, 2.3, 21.0, 1.10, 1.5, 5.4, 7.2),
    (22, 1.0, 2.5, 23.0, 1.10, 1.5, 5.9, 8.0),
    (24, 1.2, 2.6, 25.2, 1.30, 1.8, 7.7, 13.9),
    (25, 1.2, 2.7, 26.2, 1.30, 1.8, 8.0, 14.6),
    (26, 1.2, 2.8, 27.2, 1.30, 1.8, 8.4, 13.9),
    (28, 1.2, 2.9, 29.4, 1.30, 2.1, 10.5, 13.3),
    (30, 1.2, 3.0, 31.4, 1.30, 2.1, 11.3, 13.7),
    (32, 1.2, 3.2, 33.7, 1.30, 2.6, 14.6, 13.8),
    (35, 1.5, 3.4, 37.0, 1.60, 3.0, 18.8, 26.9),
    (37, 1.5, 3.6, 39.0, 1.60, 3.0, 19.8, 27.1),
    (38, 1.5, 3.7, 40.0, 1.60, 3.0, 20.5, 28.2),
    (40, 1.75, 3.9, 42.5, 1.85, 3.8, 27.0, 44.6),
    (42, 1.75, 4.1, 44.5, 1.85, 3.8, 28.4, 44.7),
    (45, 1.75, 4.3, 47.5, 1.85, 3.8, 30.2, 43.1),
    (47, 1.75, 4.4, 49.5, 1.85, 3.8, 31.4, 43.5),
    (50, 2.0, 4.6, 53.0, 2.15, 4.5, 40.5, 60.8),
    (52, 2.0, 4.7, 55.0, 2.15, 4.5, 42.0, 60.3),
    (55, 2.0, 5.0, 58.0, 2.15, 4.5, 44.4, 60.3),
    (58, 2.0, 5.2, 61.0, 2.15, 4.5, 46.7, 60.8),
    (60, 2.0, 5.4, 63.0, 2.15, 4.5, 48.3, 61.0),
    (62, 2.0, 5.5, 65.0, 2.15, 4.5, 49.8, 60.9),
    (65, 2.5, 5.8, 68.0, 2.65, 4.5, 51.8, 121.0),
    (68, 2.5, 6.1, 71.0, 2.65, 4.5, 54.5, 122.0),
    (70, 2.5, 6.2, 73.0, 2.65, 4.5, 56.3, 119.0),
    (72, 2.5, 6.4, 75.0, 2.65, 4.5, 58.0, 119.0),
    (75, 2.5, 6.6, 78.0, 2.65, 4.5, 60.0, 118.0),
    (78, 2.5, 6.8, 81.0, 2.65, 4.5, 62.3, 123.0),
    (80, 2.5, 7.0, 83.5, 2.65, 5.3, 74.6, 121.0),
    (85, 3.0, 7.2, 88.5, 3.15, 5.3, 79.5, 201.0),
    (88, 3.0, 7.4, 91.5, 3.15, 5.3, 82.1, 209.0),
    (90, 3.0, 7.6, 93.5, 3.15, 5.3, 84.0, 199.0),
    (92, 3.0, 7.8, 95.5, 3.15, 5.3, 85.8, 201.0),
    (95, 3.0, 8.1, 98.5, 3.15, 5.3, 88.6, 195.0),
    (98, 3.0, 8.3, 101.5, 3.15, 5.3, 91.3, 191.0),
    (100, 3.0, 8.4, 103.5, 3.15, 5.3, 93.1, 188.0),
    (102, 4.0, 8.5, 106.0, 4.15, 6.0, 109.0, 439.0),
    (105, 4.0, 8.7, 109.0, 4.15, 6.0, 112.0, 436.0),
    (108, 4.0, 8.9, 112.0, 4.15, 6.0, 115.0, 419.0),
    (110, 4.0, 9.0, 114.0, 4.15, 6.0, 117.0, 415.0),
    (112, 4.0, 9.1, 116.0, 4.15, 6.0, 119.0, 418.0),
    (115, 4.0, 9.3, 119.0, 4.15, 6.0, 122.0, 409.0),
    (120, 4.0, 9.7, 124.0, 4.15, 6.0, 127.0, 396.0),
    (125, 4.0, 10.0, 129.0, 4.15, 6.0, 132.0, 385.0),
    (130, 4.0, 10.2, 134.0, 4.15, 6.0, 138.0, 374.0),
    (135, 4.0, 10.5, 139.0, 4.15, 6.0, 143.0, 358.0),
    (140, 4.0, 10.7, 144.0, 4.15, 6.0, 148.0, 350.0),
    (145, 4.0, 10.9, 149.0, 4.15, 6.0, 153.0, 336.0),
    (150, 4.0, 11.2, 155.0, 4.15, 7.5, 191.0, 326.0),
    (155, 4.0, 11.4, 160.0, 4.15, 7.5, 206.0, 324.0),
    (160, 4.0, 11.6, 165.0, 4.15, 7.5, 212.0, 321.0),
    (165, 4.0, 11.8, 170.0, 4.15, 7.5, 219.0, 319.0),
    (170, 4.0, 12.2, 175.0, 4.15, 7.5, 225.0, 349.0),
    (175, 4.0, 12.7, 180.0, 4.15, 7.5, 232.0, 351.0),
    (180, 4.0, 13.2, 185.0, 4.15, 7.5, 238.0, 347.0),
    (185, 4.0, 13.7, 190.0, 4.15, 7.5, 245.0, 349.0),
    (190, 4.0, 13.8, 195.0, 4.15, 7.5, 251.0, 340.0),
    (195, 4.0, 13.8, 200.0, 4.15, 7.5, 258.0, 330.0),
    (200, 4.0, 14.0, 205.0, 4.15, 7.5, 265.0, 325.0),
    (210, 5.0, 14.0, 216.0, 5.15, 9.0, 333.0, 601.0),
    (220, 5.0, 14.0, 226.0, 5.15, 9.0, 349.0, 574.0),
    (230, 5.0, 14.0, 236.0, 5.15, 9.0, 365.0, 549.0),
    (240, 5.0, 14.0, 246.0, 5.15, 9.0, 380.0, 525.0),
    (250, 5.0, 14.0, 256.0, 5.15, 9.0, 396.0, 504.0),
)
DIN472: Dict[int, Dict[str, float]] = {
    r[0]: dict(zip(('d1', 's', 'b', 'd2', 'm', 'n', 'F_N_kN', 'F_R_kN'),
                   (float(v) for v in r)))
    for r in _DIN472_ROWS}
#: F_N sütununun geçerli olduğu yuva malzemesi akma dayanımı [MPa] (DIN 472
#: tablo başlığı; Mädler: "minimum material strength ReL = 200 MPa").
DIN472_GROOVE_REFERENCE_YIELD_MPA = 200.0
#: Tablodaki yuva kapasitesinin akma bağıntısındaki yük katsayısı q
#: (F_N = sigma_y * A_N / q; dudak/derinlik n/t = 3 için 1,2). Tablonun
#: kendisiyle sınanır; basılı kaynağı doğrulanmadı.
DIN472_GROOVE_LOAD_FACTOR_Q = 1.2

#: Elastomer O-ring yüz yuvası — NASA SP-125 Tablo 9-5 (basılı s. 366),
#: inç: kesit anma ölçüsü -> (gerçek kesit, yuva derinliği a, yuva genişliği
#: b). Bu kulvar yalnız YER AYIRIR; conta parçası S13/H13'tür (F-CAD-6).
ORING_GROOVE_SP125: Dict[str, Dict[str, float]] = {
    '1/16': {'section_in': 0.070, 'depth_in': 0.045, 'width_in': 3 / 32},
    '3/32': {'section_in': 0.103, 'depth_in': 0.075, 'width_in': 9 / 64},
    '1/8': {'section_in': 0.139, 'depth_in': 0.105, 'width_in': 3 / 16},
    '3/16': {'section_in': 0.210, 'depth_in': 0.170, 'width_in': 9 / 32},
    '1/4': {'section_in': 0.275, 'depth_in': 0.225, 'width_in': 3 / 8}}

#: ``motor_assembly.STANDARD_TABLES`` biçiminde künyeler (anahtar =
#: ``source.table``). Birleştirme kartı bunları o sözlüğe ekler.
STANDARD_TABLES: Dict[str, Dict[str, Optional[str]]] = {
    'ISO4014': {
        'text': 'hexagon head bolt (head across flats, head height, thread '
                'length); fully threaded lengths per ISO 4017',
        'citation': 'ISO 4014 / ISO 4017; values read from the fasteners.eu '
                    'table',
        'page': None, 'confidence': 'secondary_table'},
    'ISO4032': {
        'text': 'hexagon nut, style 1 (across flats, height)',
        'citation': 'ISO 4032; values read from the fasteners.eu table',
        'page': None, 'confidence': 'secondary_table'},
    'ISO7089': {
        'text': 'plain washer, normal series (inner / outer diameter, '
                'thickness)',
        'citation': 'ISO 7089; values read from the fasteners.eu table',
        'page': None, 'confidence': 'secondary_table'},
    'ISO273': {
        'text': 'clearance hole, medium series',
        'citation': 'ISO 273; hrma.analysis.bolted_joint.'
                    'BOLT_CLEARANCE_HOLE_DIAMETER_MM',
        'page': None, 'confidence': 'repository_table'},
    'DIN472': {
        'text': 'internal retaining ring, normal type (ring, groove, edge '
                'margin, groove and ring load capacity)',
        'citation': 'DIN 472; Aspen Fasteners metric DIN 472 table and '
                    'Maedler K43 N79, every row checked against F_N = '
                    'sigma_y (pi/4)(d2^2 - d1^2)/1.2',
        'page': None, 'confidence': 'two_secondary_tables'},
}


def nominal_diameter_mm(size: str) -> float:
    """``'M8'`` -> 8.0; tabloda olmayan boy ``ValueError``."""
    if size not in THREAD_PITCH_MM:
        raise ValueError(f'unknown bolt size {size!r}; available: '
                         f'{list(BOLT_SIZES)}')
    return float(size[1:])


def thread_length_mm(size: str, length_mm: float) -> float:
    """ISO 4014 anma diş boyu b: 2d + 6 (l <= 125), 2d + 12 (125 < l <= 200),
    2d + 25 (l > 200) [mm]."""
    d = nominal_diameter_mm(size)
    if length_mm <= 125.0:
        return 2.0 * d + 6.0
    if length_mm <= 200.0:
        return 2.0 * d + 12.0
    return 2.0 * d + 25.0


def select_bolt_length(size: str, grip_mm: float, stack_mm: float) \
        -> Optional[Dict]:
    """Sıkma boyuna uyan en kısa standart cıvata.

    ``grip_mm``: baş altı ile somun yüzü arası (flanşlar + pullar).
    ``stack_mm``: gereken en kısa boy (sıkma + somun + iki hatve çıkıntı).

    Kısmi dişli ISO 4014 boyunda düz gövde (l − b) sıkma boyunu AŞMAMALIDIR;
    aşarsa somun dişe oturmaz ve boydan boya dişli ISO 4017 seçilir. Uygun
    boy yoksa ``None`` döner (boy uydurulmaz).
    """
    for l in BOLT_LENGTH_SERIES_MM:
        if l < stack_mm:
            continue
        lo, hi = ISO4014_LENGTH_RANGE_MM[size]
        if lo <= l <= hi:
            b = thread_length_mm(size, l)
            if l - b <= grip_mm:
                return {'standard': 'ISO 4014', 'length_mm': float(l),
                        'thread_length_mm': float(b)}
        lo, hi = ISO4017_LENGTH_RANGE_MM[size]
        if lo <= l <= hi:
            return {'standard': 'ISO 4017', 'length_mm': float(l),
                    'thread_length_mm': float(l)}
    return None


def retaining_ring_for_bore(min_bore_mm: float) -> Optional[Dict[str, float]]:
    """``min_bore_mm``den küçük olmayan en küçük DIN 472 satırı; tablo
    dışındaysa ``None``."""
    for d1 in sorted(DIN472):
        if d1 >= min_bore_mm:
            return dict(DIN472[d1])
    return None
