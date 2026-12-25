# -*- coding: utf-8 -*-
"""``manifest.json`` v1: şema, kurucu ve bütünlük toplamları (B1 §1.2)."""
import hashlib
import json

from hrma import __version__ as HRMA_VERSION
from hrma.constants import MOTOR_TYPES
from hrma.export.transfer import solid_units, units
from hrma.export.transfer.limits import MANIFEST_SCHEMA_ID
from hrma.export.transfer.texts import bi

_TEXT = {'type': 'string', 'minLength': 1}
_NULL_TEXT = {'type': ['string', 'null']}
#: Kullanıcıya görünen metin iki dilde taşınır.
_BILINGUAL = {'type': 'object', 'properties': {'tr': _TEXT, 'en': _TEXT},
              'required': ['tr', 'en'], 'additionalProperties': False}
_SHA = {'type': 'string', 'pattern': '^[0-9a-f]{64}$'}


def _obj(properties, optional=(), extra=False):
    return {'type': 'object', 'properties': properties,
            'required': [k for k in properties if k not in optional],
            'additionalProperties': extra}


def _rows(item):
    return {'type': 'array', 'items': item}


#: JSON Schema (2020-12). Pakete ``manifest.schema.json`` olarak yazılır.
MANIFEST_SCHEMA = {
    '$schema': 'https://json-schema.org/draft/2020-12/schema',
    '$id': MANIFEST_SCHEMA_ID,
    'title': 'HRMA engineering transfer package manifest',
    **_obj({
        'schema': {'const': MANIFEST_SCHEMA_ID},
        'hrma': _obj({'version': _TEXT, 'generated_at': _TEXT, 'generator': _TEXT}),
        'motor': _obj({'type': {'enum': list(MOTOR_TYPES)}, 'name': _TEXT}),
        'units': _obj({'cad': _TEXT, 'analysis': {'type': 'object'},
                       'tables': _TEXT, 'conversion_module': _TEXT}),
        'frames': _obj({
            'cad': _TEXT, 'hrma_analysis': _TEXT,
            'mesh_files': {'type': 'object', 'additionalProperties': _TEXT},
            'transform': _obj({
                'formula': _TEXT, 'L_k_m': {'type': ['number', 'null']},
                'L_k_source': _NULL_TEXT, 'reason': _TEXT,
                'check': {'type': 'object'}}, optional=('reason', 'check'))}),
        'files': _rows({
            **_obj({
                'path': {'type': 'string',
                         'pattern': r'^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$'},
                'role': _TEXT, 'format': _TEXT, 'units': _TEXT,
                'frame': _NULL_TEXT, 'target_tools': _rows(_TEXT),
                'source': _obj({'endpoint': _TEXT,
                                'fields': {**_rows(_TEXT), 'minItems': 1}}),
                'mesh_signature': {'type': 'string', 'pattern': '^[0-9a-f]{16}$'},
                'counts': {'type': 'object',
                           'additionalProperties': {'type': 'integer', 'minimum': 0}},
                'derived': _rows({'type': 'object'}),
                'status': {'enum': ['published', 'experimental']},
                'experimental_reason': _BILINGUAL, 'verified': _BILINGUAL,
                'bytes': {'type': 'integer', 'minimum': 1}, 'sha256': _SHA},
                optional=('mesh_signature', 'counts', 'derived',
                          'experimental_reason', 'verified')),
            'if': {'properties': {'status': {'const': 'experimental'}}},
            'then': {'required': ['experimental_reason']}}),
        'not_published': _rows(_obj(
            {'code': _TEXT, 'item': _BILINGUAL, 'reason': _BILINGUAL})),
        'known_model_limits': _rows(_obj({'text': _TEXT, 'source': _TEXT})),
        'consistency': _rows({'type': 'object', 'required': ['check', 'status']}),
        'target_tool_differences': _rows(_obj(
            {'tool': _TEXT, 'topic': _BILINGUAL, 'effect': _BILINGUAL})),
        'related_packages': _rows(_obj({'endpoint': _TEXT, 'content': _TEXT})),
        'tool_scripts': _rows(_TEXT),
        'package_sha256': _SHA,
    }),
}

FRAMES = {
    'cad': 'axis +X, origin x = 0 at the injector face (closure x < 0), mm',
    'hrma_analysis': 'axis z, origin z = 0 at the chamber-nozzle junction '
                     '(convergent inlet), chamber z < 0, m',
    'mesh_files': {
        'abaqus_calculix': 'x = r, y = z_cad, m',
        'mapdl': 'X = r, Y = z_cad (Y is the axis of symmetry), m',
        'vtu': 'x = r, y = z_cad, z = 0, m'},
}

#: 3B desteler HRMA'nın 3B modelinin kendi ekseninde durur (dönüşüm yok).
SOLID_FRAME = ('solid_*: the coordinate system of the HRMA 3D stress model; the '
               'motor axis is given per file')


def frames_for(unit):
    """Çerçeve metinleri; 2B ağ dosyaları seçilen uzunluk biriminde yazılır."""
    length = unit.labels['length']
    mesh = {k: v if k == 'vtu' else v[:-1] + length
            for k, v in FRAMES['mesh_files'].items()}
    return {**FRAMES, 'mesh_files': {**mesh, 'solid': f'{SOLID_FRAME}, {length}'}}


#: Hedef araçta aynı ağın beklenen formülasyon farkı. Sayılar örnek
#: motorlarda ölçüldü: docs/scofield/raw/OH/V35/aktarim/k8d_ucuncu_cozum.json
#: (tepe von Mises, integrasyon noktası; hibrit 64x4, katı 256x4 ağ).
_TET10 = bi('3B parçalar 10 düğümlü dörtyüzlü elemanla yazılır (C3D10, SOLID187, CTETRA)',
            '3D parts use 10-node tetrahedra (C3D10, SOLID187, CTETRA)')
_GAP = bi('cıvatalı flanşta temas ve ön yük', 'contact and preload in the bolted flange')
TARGET_TOOL_DIFFERENCES = [
    {'tool': 'CalculiX 2.23',
     'topic': bi('CAX4 elemanı ±1 derecelik C3D8 kamasına açılır',
                 'CAX4 is expanded to a +/-1 degree C3D8 wedge'),
     'effect': bi('örnek motorlarda ölçüldü, tepe von Mises: hibrit −%0,005, '
                  'katı −%0,11',
                  'measured on the example motors, peak von Mises: hybrid -0.005 %, '
                  'solid -0.11 %')},
    {'tool': 'ANSYS MAPDL',
     'topic': bi('PLANE182 varsayılanı tam integrasyon + B-bar; HRMA düz 2×2 integrasyon '
                 'kullanır', 'PLANE182 default is full integration with B-bar; HRMA uses '
                 'plain 2x2 integration'),
     'effect': bi('MAPDL\'de koşulmadı; aynı destelerin bağımsız B-bar çözümünde tepe von '
                  'Mises: hibrit +%0,08, katı +%1,95',
                  'not run in MAPDL; an independent B-bar solution of the same decks gives '
                  'peak von Mises: hybrid +0.08 %, solid +1.95 %')},
    {'tool': 'Abaqus/Standard',
     'topic': bi('CAX4 seçici indirgenmiş integrasyon kullanır',
                 'CAX4 uses selectively reduced integration'),
     'effect': bi('Abaqus\'te koşulmadı; ölçülmedi', 'not run in Abaqus; not measured')},
    {'tool': 'ANSYS, Nastran, Abaqus', 'topic': _TET10,
     'effect': bi('bu programlarda koşulmadı; ölçülmedi',
                  'not run in these programs; not measured')},
    {'tool': 'CalculiX, Abaqus', 'topic': _GAP,
     'effect': bi('CalculiX teması çok sert bir yayla kurar, HRMA tam sıfır girişimle '
                  'çözer. *GAP satırının son iki değeri yalnız CalculiX içindir. *PLASTIC '
                  'satırındaki sınıra hiç ulaşılmaz; yalnız temas yinelemesini açar',
                  'CalculiX uses a very stiff spring for contact, HRMA solves it with exactly '
                  'zero penetration. The last two values of the *GAP line are for CalculiX '
                  'only. The limit on the *PLASTIC line is never reached; it only turns the '
                  'contact iteration on')},
]
SOLID_TOPICS = (_TET10, _GAP)
RELATED_PACKAGES = [{'endpoint': '/api/export-complete-zip',
                     'content': 'STL, manufacturing drawings (PDF), .eng'}]


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def sums_text(files):
    """``shasum -a 256 -c`` ile doğrulanan liste (yol sıralı)."""
    return ''.join(f'{sha256(data)}  {path}\n' for path, data in sorted(files.items()))


def build(motor_type, motor_name, generated_at, offset_record, rows,
          not_published, limits_rows, consistency, sums, unit=None):
    """Manifest sözlüğü. ``rows`` dosya satırlarıdır (``package`` doldurur)."""
    transform = {'formula': 'z_cad_m = z_hrma_m + L_k_m; x_cad_mm = 1000 * z_cad_m',
                 'L_k_m': None, 'L_k_source': None}
    transform.update(offset_record)
    unit = unit or solid_units.SYSTEMS['m']
    solid = any(row['role'].startswith('solid_') for row in rows)
    flat = any(row['path'].startswith(('mesh/structural', 'mesh/thermal'))
               for row in rows)
    differences = [row for row in TARGET_TOOL_DIFFERENCES
                   if (solid if row['topic'] in SOLID_TOPICS else flat)]
    return {
        'schema': MANIFEST_SCHEMA_ID,
        'hrma': {'version': HRMA_VERSION, 'generated_at': generated_at,
                 'generator': 'hrma.export.transfer.package.build_package'},
        'motor': {'type': motor_type, 'name': motor_name},
        'units': {'cad': units.CAD_LENGTH_UNIT, 'analysis': dict(unit.labels),
                  'tables': 'in the column name (h_g_W_m2K, x_cad_mm)',
                  'conversion_module': 'hrma/export/transfer/units.py'},
        'frames': {**frames_for(unit), 'transform': transform},
        'files': sorted(rows, key=lambda row: row['path']),
        'not_published': not_published,
        'known_model_limits': limits_rows,
        'consistency': consistency,
        'target_tool_differences': differences,
        'related_packages': RELATED_PACKAGES,
        'tool_scripts': [],
        'package_sha256': sha256(sums.encode('utf-8')),
    }


def to_json(value):
    return json.dumps(value, ensure_ascii=False, indent=1, allow_nan=False) + '\n'
