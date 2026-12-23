# -*- coding: utf-8 -*-
"""Malzeme dosyaları: nötr CSV, akma koruma eğrisi, Abaqus kartı, MatML 3.1.

Tek değer kaynağı ``hrma.data.materials_db``dir; burada sayı YAZILMAZ.
MatML yapısı ``docs/tasarim/aktarim-paketi/kaynak/matml31.xsd`` şemasına
uyar. ANSYS Engineering Data'nın özellik adı lehçesi doğrulanmadı ve içe
aktarma denenmedi → dosya "experimental" etiketlidir.
"""
import xml.etree.ElementTree as ET

from hrma.data import materials_db
from hrma.export.transfer import solid_units
from hrma.export.transfer.abaqus_inp import material_cards
from hrma.export.transfer.model import Material, TransferInputError
from hrma.export.transfer.numfmt import exact_number
from hrma.export.transfer.textsafe import card_name, note_text

#: materials_db alanı → (paketteki ad, birim, MatML birim çarpanları).
#: Birimler ``materials_db`` modül künyesindeki şemadır.
PROPERTIES = {
    'elastic_modulus': ('Young modulus', 'Pa', (('Pa', 1),)),
    'poisson_ratio': ('Poisson ratio', '-', ()),
    'density': ('Density', 'kg/m^3', (('kg', 1), ('m', -3))),
    'yield_strength': ('Yield strength', 'Pa', (('Pa', 1),)),
    'ultimate_strength': ('Ultimate tensile strength', 'Pa', (('Pa', 1),)),
    'thermal_expansion': ('Coefficient of thermal expansion', '1/K', (('K', -1),)),
    'thermal_conductivity': ('Thermal conductivity', 'W/(m K)',
                             (('W', 1), ('m', -1), ('K', -1))),
    'specific_heat': ('Specific heat', 'J/(kg K)', (('J', 1), ('kg', -1), ('K', -1))),
    'melting_point': ('Melting point', 'K', (('K', 1),)),
    'emissivity': ('Emissivity', '-', ()),
}
#: Sıcaklık eğrileri (yalnız kayıtta varsa): alan → taban özellik.
CURVES = {'k_curve': 'thermal_conductivity', 'cp_curve': 'specific_heat'}
MATML_NAMESPACE = 'http://www.matml.org'
ROOM_TEMPERATURE_NOTE = 'room-temperature record'


def resolve(name):
    """(kanonik anahtar, kayıt) ya da ``None``; yaklaşık eşleşme YOK.

    Uçlar malzemeyi anahtarıyla ya da kaydın görünen adıyla yayımlar
    (iki katmanlı cidar: "CuCrZr (C18150, aged)"); ikisi de TAM eşleşir.
    """
    canonical = materials_db.canonical_name(str(name))
    if canonical is None:
        canonical = next((key for key, rec in materials_db.MATERIALS.items()
                          if rec['name'] == name), None)
    return None if canonical is None else (canonical, materials_db.get_material(canonical))


def record(key):
    """Kayıt; bilinmeyen ad → adlı ret."""
    found = resolve(key)
    if found is None:
        raise TransferInputError('unknown_material', 'material_key', repr(key))
    return found


def table_columns(keys):
    """Uzun biçimli nötr tablo: malzeme × özellik × sıcaklık."""
    rows = []
    for key in keys:
        name, rec = record(key)
        for fld, (label, unit, _) in PROPERTIES.items():
            rows.append((name, rec['name'], label, rec[fld], unit, None,
                         ROOM_TEMPERATURE_NOTE, fld, rec['source']))
        for fld, base in CURVES.items():
            label, unit, _ = PROPERTIES[base]
            for temp, value in sorted((rec.get(fld) or {}).items()):
                rows.append((name, rec['name'], label, value, unit, float(temp),
                             'temperature curve (not used by the HRMA solvers)',
                             fld, rec['source']))
    names = ('material_key', 'name', 'property', 'value', 'unit',
             'temperature_K', 'condition', 'hrma_field', 'source_text')
    return [(n, [row[k] for row in rows]) for k, n in enumerate(names)]


def derating_columns(key):
    """Akma koruma oranı (kayıttaki anahtar °C'dir)."""
    curve = sorted(record(key)[1]['derating_curve'].items())
    return [('temperature_C', [float(t) for t, _ in curve]),
            ('yield_retention_ratio', [float(v) for _, v in curve])]


def abaqus_include(keys, unit=None):
    """``*INCLUDE`` ile alınabilen ``*MATERIAL`` blokları (``unit``: takım)."""
    unit = unit or solid_units.SYSTEMS['m']
    out = [f"** HRMA material cards, {unit.labels['system']} units, "
           'room-temperature records.',
           '** Yield strength is NOT written as *PLASTIC: no stress-strain curve',
           '** is published. See materials.csv.']
    for key in keys:
        name, rec = record(key)
        out += material_cards(solid_units.material(Material(
            card_name(name, 'HRMA_MATERIAL'), E_Pa=rec['elastic_modulus'],
            nu=rec['poisson_ratio'], density_kg_m3=rec['density'],
            expansion_1_K=rec['thermal_expansion'],
            conductivity_W_mK=rec['thermal_conductivity'],
            specific_heat_J_kgK=rec['specific_heat']), unit))
    return '\n'.join(out) + '\n'


def matml(keys):
    """MatML 3.1 belgesi (UTF-8 metin)."""
    ET.register_namespace('', MATML_NAMESPACE)
    root = ET.Element(_q('MatML_Doc'))
    ids = {fld: f'pr{n}' for n, fld in enumerate(PROPERTIES, start=1)}
    ids['derating_curve'] = f'pr{len(ids) + 1}'
    for key in keys:
        name, rec = record(key)
        bulk = _sub(_sub(root, 'Material', id=f'mat_{name}'), 'BulkDetails')
        _sub(bulk, 'Name', name)
        for fld in PROPERTIES:
            data = _sub(bulk, 'PropertyData', property=ids[fld])
            _sub(data, 'Data', exact_number(rec[fld]), format='float')
            _sub(data, 'Notes', ROOM_TEMPERATURE_NOTE)
        curve = sorted(rec['derating_curve'].items())
        data = _sub(bulk, 'PropertyData', property=ids['derating_curve'])
        _sub(data, 'Data', ','.join(exact_number(v) for _, v in curve),
             format='float')
        temp = _sub(data, 'ParameterValue', parameter='pa1', format='float')
        _sub(temp, 'Data', ','.join(exact_number(t) for t, _ in curve))
        _sub(bulk, 'Notes', f"{note_text(rec['name'])} | {note_text(rec['source'])}")
    meta = _sub(root, 'Metadata')
    param = _sub(meta, 'ParameterDetails', id='pa1')
    _sub(param, 'Name', 'Temperature')
    _units(param, (('degC', 1),))
    for fld, pid in ids.items():
        label, _, factors = PROPERTIES.get(
            fld, ('Yield strength retention ratio', '-', ()))
        detail = _sub(meta, 'PropertyDetails', id=pid)
        _sub(detail, 'Name', label)
        _units(detail, factors)
    ET.indent(root)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            + ET.tostring(root, encoding='unicode') + '\n')


def _q(tag):
    return f'{{{MATML_NAMESPACE}}}{tag}'


def _sub(parent, tag, text=None, **attributes):
    node = ET.SubElement(parent, _q(tag), attributes)
    node.text = text
    return node


def _units(parent, factors):
    if not factors:
        _sub(parent, 'Unitless')
        return
    units = _sub(parent, 'Units')
    for name, power in factors:
        unit = _sub(units, 'Unit', **({} if power == 1 else {'power': str(power)}))
        _sub(unit, 'Name', name)
