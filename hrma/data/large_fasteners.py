"""M27, M30 ve M36 bağlantı elemanları (3.1.0 Y1): ``fastener_tables``in üstü.

``fastener_tables.BOLT_SIZES`` M24'te biter ve onu montaj flanşı, hat flanşları
ve turbopompa da okur; o küme değişmez. Buradaki boylar yalnız M4–M24'le hiçbir
seçeneği kalmayan kapak ve nozul flanşında denenir (``part_flange_joint``).

Bu modül ``fastener_tables`` ile aynı adları verir; sözlükler iki kümenin
birleşimidir (``BOLT_SIZES`` M24'te kalır, büyükler ``LARGE_SIZES``).

Kaynak durumu (25 Aralık 2026'da okundu):

* Gerilme alanı: ISO 898-1:1999 Tablo 6 (IS 1367-3:2002 metni): 459, 561, 817.
* Baş yatak yüzü d_w: Böllhoff / Misumi DIN 931 – ISO 4014 tabloları.
* s, k (ISO 4014), s, m (ISO 4032), d1, d2, h (ISO 7089): fasteners.eu.
* Orta geçme deliği (ISO 273): M27 30 ve M30 33 mm bir delik çizelgesinden;
  M36 39 mm kaynak doğrulanmadı.
"""

from typing import Dict, Tuple

from hrma.data import fastener_tables as _ft
from hrma.data.fastener_tables import (BOLT_LENGTH_SERIES_MM, BOLT_SIZES,
                                       ORING_GROOVE_SP125, STANDARD_TABLES)

__all__ = ['LARGE_SIZES', 'BOLT_SIZES', 'THREAD_PITCH_MM', 'HEX_BOLT',
           'HEX_NUT', 'PLAIN_WASHER', 'ORING_GROOVE_SP125',
           'STANDARD_TABLES', 'BOLT_LENGTH_SERIES_MM',
           'ISO4014_LENGTH_RANGE_MM',
           'THREAD_STRESS_AREA_MM2', 'BOLT_BEARING_FACE_DIAMETER_MM',
           'BOLT_CLEARANCE_HOLE_DIAMETER_MM', 'nominal_diameter_mm',
           'thread_length_mm', 'select_bolt_length']

LARGE_SIZES: Tuple[str, ...] = ('M27', 'M30', 'M36')

#: Yalnız büyük boylar (``bolted_joint`` kendi tablosunda bulamazsa okur).
THREAD_STRESS_AREA_MM2: Dict[str, float] = {
    'M27': 459.0, 'M30': 561.0, 'M36': 817.0}
BOLT_BEARING_FACE_DIAMETER_MM: Dict[str, float] = {
    'M27': 38.0, 'M30': 42.75, 'M36': 51.11}
BOLT_CLEARANCE_HOLE_DIAMETER_MM: Dict[str, float] = {
    'M27': 30.0, 'M30': 33.0, 'M36': 39.0}

THREAD_PITCH_MM: Dict[str, float] = {
    **_ft.THREAD_PITCH_MM, 'M27': 3.0, 'M30': 3.5, 'M36': 4.0}
HEX_BOLT: Dict[str, Dict[str, float]] = {
    **_ft.HEX_BOLT, 'M27': {'s': 41.0, 'k': 17.0},
    'M30': {'s': 46.0, 'k': 18.7}, 'M36': {'s': 55.0, 'k': 22.5}}
HEX_NUT: Dict[str, Dict[str, float]] = {
    **_ft.HEX_NUT, 'M27': {'s': 41.0, 'm': 23.8},
    'M30': {'s': 46.0, 'm': 25.6}, 'M36': {'s': 55.0, 'm': 31.0}}
PLAIN_WASHER: Dict[str, Dict[str, float]] = {
    **_ft.PLAIN_WASHER, 'M27': {'d1': 28.0, 'd2': 50.0, 'h': 4.0},
    'M30': {'d1': 31.0, 'd2': 56.0, 'h': 4.0},
    'M36': {'d1': 37.0, 'd2': 66.0, 'h': 5.0}}

#: Yaygın boy aralığı [mm] (büyüklerinki kaynak doğrulanmadı; yalnız "özel
#: sipariş" notunu belirler, hiçbir boyu elemez).
ISO4014_LENGTH_RANGE_MM: Dict[str, Tuple[int, int]] = {
    **_ft.ISO4014_LENGTH_RANGE_MM, 'M27': (100, 260), 'M30': (110, 300),
    'M36': (140, 360)}


def nominal_diameter_mm(size: str) -> float:
    """``'M30'`` -> 30.0; iki kümede de olmayan boy ``ValueError``."""
    if size in LARGE_SIZES:
        return float(size[1:])
    return _ft.nominal_diameter_mm(size)


def thread_length_mm(size: str, length_mm: float) -> float:
    """ISO 4014 anma diş boyu (``fastener_tables`` ile aynı bağıntı)."""
    d = nominal_diameter_mm(size)
    return 2.0 * d + (6.0 if length_mm <= 125.0 else
                      12.0 if length_mm <= 200.0 else 25.0)


def select_bolt_length(size: str, grip_mm: float, stack_mm: float):
    """M4–M24: ``fastener_tables``. Büyük boyun yaygın aralığı burada
    tutulmaz; ``None`` döner ve ISO 888 dizisi denenir."""
    if size in LARGE_SIZES:
        return None
    return _ft.select_bolt_length(size, grip_mm, stack_mm)
