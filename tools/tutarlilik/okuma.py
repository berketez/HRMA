"""Metinden sayı okuma: değer, birim, görünen basamak; SI'ye çevirme.

Ekran sayıyı ``cekirdek.js nf`` ile yazar: ondalık ayırıcı dile göredir,
binlik ayırıcı dar boşluktur. Dosyalar İngilizce biçimdedir (nokta).
"""
import re

#: birim -> (boyut, SI çarpanı). Boyutsuzlar '' ile durur.
BIRIM = {
    'kN·s': ('Ns', 1e3), 'N·s': ('Ns', 1.0), 'N.s': ('Ns', 1.0),
    'N⋅s': ('Ns', 1.0), 'N-s': ('Ns', 1.0), 'kg/kmol': ('g/mol', 1.0), 'kg/m3': ('kg/m3', 1.0),
    'kN': ('N', 1e3), 'MN': ('N', 1e6), 'N': ('N', 1.0),
    'bar': ('Pa', 1e5), 'MPa': ('Pa', 1e6), 'kPa': ('Pa', 1e3), 'Pa': ('Pa', 1.0),
    'mm/s': ('m/s', 1e-3), 'm/s²': ('m/s2', 1.0), 'm/s': ('m/s', 1.0),
    'kg/m²s': ('kg/m2s', 1.0), 'kg/m²·s': ('kg/m2s', 1.0), 'kg/m³': ('kg/m3', 1.0),
    'kg/s': ('kg/s', 1.0), 'g/s': ('kg/s', 1e-3), 'kg': ('kg', 1.0),
    'MW/m²': ('W/m2', 1e6), 'kW/m²': ('W/m2', 1e3), 'W/m²K': ('W/m2K', 1.0),
    'mm²': ('m2', 1e-6), 'cm²': ('m2', 1e-4), 'm²': ('m2', 1.0),
    'cm³': ('m3', 1e-6), 'mm³': ('m3', 1e-9), 'm³': ('m3', 1.0), 'L': ('m3', 1e-3),
    'km': ('m', 1e3), 'mm': ('m', 1e-3), 'µm': ('m', 1e-6), 'cm': ('m', 1e-2), 'm': ('m', 1.0),
    'kW': ('W', 1e3), 'MW': ('W', 1e6), 'W': ('W', 1.0), 'kJ': ('J', 1e3), 'MJ': ('J', 1e6), 'J': ('J', 1.0),
    'kHz': ('Hz', 1e3), 'Hz': ('Hz', 1.0), 'rpm': ('rpm', 1.0), 'ms': ('s', 1e-3), 's': ('s', 1.0),
    'K': ('K', 1.0), '°C': ('degC', 1.0), '°': ('deg', 1.0), 'deg': ('deg', 1.0), '%': ('', .01), 'g/mol': ('g/mol', 1.0),
}
_B = '|'.join(sorted((re.escape(b) for b in BIRIM), key=len, reverse=True))
_BOS = '\u202f\u2009\u00a0'
_SAYI = re.compile(
    r'(?<![^\W\dØ]|[\d.,/])(%%?)?([−-]?\d+(?:[%s]\d{3})*(?:[.,]\d+)?(?:[eE][+-]?\d+)?)[ %s]*(%s)?(?![\w²³])'
    % (_BOS, _BOS, _B))
#: SI birimlerinin imperyal karşılığı: imperyal -> (boyut, SI çarpanı)
#: (NIST SP 811 Ek B.8 kesin tanımları)
IMPERYAL = {'lbf': ('N', 4.4482216152605), 'psi': ('Pa', 6894.757293168361),
            'in': ('m', 0.0254), 'ft': ('m', 0.3048), 'lb': ('kg', 0.45359237),
            'lbf·s': ('Ns', 4.4482216152605), 'ft/s': ('m/s', 0.3048),
            'lb/s': ('kg/s', 0.45359237)}


def sayilar(metin):
    """``[{'deger', 'si', 'boyut', 'birim', 'ondalik', 'yari'}]``.

    ``yari``: son basamağın yarısı (SI). Biçim iki dilde de okunur; binlik
    ayırıcı yalnız dar boşluktur, bu yüzden virgül ve nokta ondalıktır.
    """
    o = []
    for m in _SAYI.finditer(metin):
        yuzde, ham, birim = m.groups()
        t = re.sub('[%s]' % _BOS, '', ham).replace('−', '-').replace(',', '.')
        try:
            v = float(t)
        except ValueError:
            continue
        birim = '%' if yuzde and not birim else birim
        boyut, k = BIRIM.get(birim, (None, 1.0)) if birim else (None, 1.0)
        taban = re.split('[eE]', t)
        on = len(taban[0].split('.')[1]) if '.' in taban[0] else 0
        us = int(taban[1]) if len(taban) > 1 else 0
        o.append({'deger': v, 'si': v * k, 'boyut': boyut, 'birim': birim,
                  'ondalik': on, 'yari': .5 * 10 ** (us - on) * k, 'ham': ham})
    return o


def ayni(a, b):
    """İki gösterim yuvarlama içinde aynı mı? (OLCUT.md yuvarlama sınırı)"""
    return abs(a['si'] - b['si']) <= (a['yari'] + b['yari']) * (1 + 1e-9)
