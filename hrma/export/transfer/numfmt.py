# -*- coding: utf-8 -*-
"""Deste sayı biçimleri (alan genişliği kuralları)."""
from hrma.utils.input_guard import finite_number
from hrma.export.transfer.limits import DECK_FIELD_MAX_CHARS, DECK_FLOAT_FORMAT


def deck_number(value):
    """Serbest alanlı deste sayısı; 20 karakteri aşamaz (Abaqus/CalculiX)."""
    text = DECK_FLOAT_FORMAT % _finite(value)
    if len(text) > DECK_FIELD_MAX_CHARS:
        raise ValueError(f'number field too long for the deck: {text}')
    return text


def exact_number(value):
    """float64'ü bit-aynı geri okunan en kısa yazım (tablo, VTU, MatML)."""
    return repr(_finite(value))


def fortran_e21_13e3(value):
    """MAPDL NBLOCK ``e21.13e3`` alanı: 21 karakter, 3 basamaklı üs."""
    mantissa, exponent = ('%.13E' % _finite(value)).split('E')
    return f'{mantissa}E{int(exponent):+04d}'.rjust(21)


def nastran_field(value, width=16):
    """Nastran gerçek sayı alanı: ondalık nokta zorunlu, üs ``E``siz kısa.

    Alana sığan EN YÜKSEK basamak seçilir. Nokta içermeyen sayı Nastran'da
    tamsayı okunur; bu yüzden nokta her durumda yazılır.
    """
    number = _finite(value)
    if number == 0.0:
        return '0.0'
    for digits in range(17, 0, -1):
        text = f'{number:.{digits}g}'
        mantissa, _, exponent = text.partition('e')
        if '.' not in mantissa:
            mantissa += '.'
        mantissa = mantissa.replace('0.', '.', 1) if mantissa.lstrip('-').startswith(
            '0.') else mantissa
        text = mantissa + (f'{int(exponent):+d}' if exponent else '')
        if len(text) <= width:
            return text
    raise ValueError(f'number does not fit a {width}-character field: {number!r}')


def _finite(value):
    number = finite_number(value)
    if number is None:
        raise ValueError(f'deck number is not finite: {value!r}')
    return number
