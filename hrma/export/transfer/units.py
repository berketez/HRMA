# -*- coding: utf-8 -*-
"""Birim çevrimi — paketin TEK çevrim yeri (B1 F5).

Desteler SI'dır (m, N, Pa, kg, s, K, W, J). Tablolarda birim sütun adında
yazar. Çevrim katsayıları SI ön ekleridir (tanım gereği tam).
"""
from hrma.utils.input_guard import finite_number

_TO_SI = {
    # uzunluk
    'm': 1.0, 'mm': 1.0e-3,
    # ısı akısı ve film katsayısı
    'W/m^2': 1.0, 'MW/m^2': 1.0e6,
    'W/(m^2 K)': 1.0,
    # sıcaklık
    'K': 1.0,
}


def to_si(value, unit):
    """``value`` [unit] → SI. Bilinmeyen birim ya da sonlu olmayan sayı → ret."""
    if unit not in _TO_SI:
        raise ValueError(f'unknown unit: {unit!r}')
    number = finite_number(value)
    if number is None:
        raise ValueError(f'value is not finite: {value!r}')
    return number * _TO_SI[unit]


def m_to_mm(value_m):
    """Metre → milimetre (CAD çerçevesi)."""
    return float(value_m) / _TO_SI['mm']


#: Paket belgesinde beyan edilen birim takımı.
DECK_UNITS = {
    'system': 'SI', 'length': 'm', 'force': 'N', 'stress': 'Pa',
    'mass': 'kg', 'time': 's', 'temperature': 'K', 'power': 'W',
    'energy': 'J',
}
CAD_LENGTH_UNIT = 'mm'
