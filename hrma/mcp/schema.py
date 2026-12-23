"""Araç girdi şemaları için küçük, bağımlılıksız JSON Schema denetleyicisi.

Neden sunucuda: Gemini CLI şemadan ``additionalProperties``'i SİLER
(ARASTIRMA C5); istemcinin denetlediği varsayılamaz. Desteklenen alt küme
yalnız araç şemalarımızın kullandığı anahtarlardır; tanımadığı anahtarda
denetleyici SESSİZCE geçmez, :class:`SchemaDefinitionError` yükseltir
(fail-closed; testte yakalanır).

Desteklenen: type (dizi ya da tek), enum, const, required, properties,
additionalProperties (bool ya da şema), propertyNames, maxProperties,
minLength, maxLength, pattern, minimum, maximum, items, maxItems,
description, title, default ve examples (yalnız belge; denetlenmez).
"""
from __future__ import annotations

import math
import re
from typing import Any, List

_TANINAN = {
    'type', 'enum', 'const', 'required', 'properties', 'additionalProperties',
    'propertyNames', 'maxProperties', 'minLength', 'maxLength', 'pattern',
    'minimum', 'maximum', 'items', 'maxItems', 'description', 'title',
    'default', 'examples',
}


class SchemaDefinitionError(Exception):
    """Şemanın kendisi desteklenmeyen anahtar taşıyor (geliştirici hatası)."""


def _tur_uyar(value: Any, tur: str) -> bool:
    if tur == 'object':
        return isinstance(value, dict)
    if tur == 'array':
        return isinstance(value, list)
    if tur == 'string':
        return isinstance(value, str)
    if tur == 'boolean':
        return isinstance(value, bool)
    if tur == 'null':
        return value is None
    if tur == 'integer':
        return isinstance(value, int) and not isinstance(value, bool)
    if tur == 'number':
        return (isinstance(value, (int, float)) and not isinstance(value, bool)
                and math.isfinite(value))
    raise SchemaDefinitionError(f'unknown type {tur!r}')


def validate(value: Any, schema: dict, path: str = '$') -> List[str]:
    """Hata listesi döner (boş = geçerli). Her hata yolu adıyla taşır."""
    bilinmeyen = set(schema) - _TANINAN
    if bilinmeyen:
        raise SchemaDefinitionError(f'{path}: unsupported schema keys {sorted(bilinmeyen)}')
    hatalar: List[str] = []
    if 'type' in schema:
        turler = schema['type'] if isinstance(schema['type'], list) else [schema['type']]
        if not any(_tur_uyar(value, t) for t in turler):
            ad = type(value).__name__
            if isinstance(value, float) and not math.isfinite(value):
                ad = 'non-finite number'
            return [f'{path}: expected {"/".join(turler)}, got {ad}']
    if 'const' in schema and value != schema['const']:
        hatalar.append(f'{path}: must be {schema["const"]!r}')
    if 'enum' in schema and value not in schema['enum']:
        hatalar.append(f'{path}: must be one of {schema["enum"]}')
    if isinstance(value, str):
        if 'minLength' in schema and len(value) < schema['minLength']:
            hatalar.append(f'{path}: shorter than {schema["minLength"]} characters')
        if 'maxLength' in schema and len(value) > schema['maxLength']:
            hatalar.append(f'{path}: longer than {schema["maxLength"]} characters')
        if 'pattern' in schema and not re.search(schema['pattern'], value):
            hatalar.append(f'{path}: does not match pattern {schema["pattern"]}')
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if 'minimum' in schema and value < schema['minimum']:
            hatalar.append(f'{path}: below minimum {schema["minimum"]}')
        if 'maximum' in schema and value > schema['maximum']:
            hatalar.append(f'{path}: above maximum {schema["maximum"]}')
    if isinstance(value, list):
        if 'maxItems' in schema and len(value) > schema['maxItems']:
            hatalar.append(f'{path}: more than {schema["maxItems"]} items')
        if 'items' in schema:
            for i, item in enumerate(value):
                hatalar.extend(validate(item, schema['items'], f'{path}[{i}]'))
    if isinstance(value, dict):
        props = schema.get('properties', {})
        for ad in schema.get('required', []):
            if ad not in value:
                hatalar.append(f'{path}: missing required property {ad!r}')
        if 'maxProperties' in schema and len(value) > schema['maxProperties']:
            hatalar.append(f'{path}: more than {schema["maxProperties"]} properties')
        ek = schema.get('additionalProperties', True)
        for ad, alt in value.items():
            if 'propertyNames' in schema:
                for h in validate(ad, schema['propertyNames'], f'{path} key {ad[:40]!r}'):
                    hatalar.append(h)
            if ad in props:
                hatalar.extend(validate(alt, props[ad], f'{path}.{ad}'))
            elif ek is False:
                hatalar.append(f'{path}: unexpected property {ad[:40]!r}')
            elif isinstance(ek, dict):
                hatalar.extend(validate(alt, ek, f'{path}.{ad[:40]}'))
    return hatalar
