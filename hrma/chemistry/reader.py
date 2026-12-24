# hrma/chemistry/reader.py — mekanizma JSON okuyucusu (biçim: hrma-kimya-1).
"""Mekanizma dosyasını doğrular ve SI birimlerine çevirir.

Dosyadaki sayılar kaynaktaki birim ve basamaklarla durur; çevrim yalnız
burada yapılır:

* A: (cm³/mol)^(n−1)/s → (m³/kmol)^(n−1)/s, çarpan (1e-3)^(n−1); n tepkimenin
  toplam mertebesidir (üçüncü cisim dahil).
* Ea: cal/mol (ısıl kimya kalorisi 4,184 J, kesin) ya da doğrudan E/R (K).
* ``extended_lower_K`` / ``extended_upper_K``: kaynağın aralığı dışına AÇIKÇA beyan
  edilmiş uzatma (gerekçe üreteçte: native/cfd/tools/kimya/mekanizma_uret.py).
* Lennard-Jones çapı Å → m, dipol debye → C m, kutuplanabilirlik Å³ → m³.

Bozuk dosya, bilinmeyen alan/birim/tür ve kaynaksız satır ``MechanismFileError``.
"""
from __future__ import annotations

import json
import math
import pathlib

DATA_DIR = pathlib.Path(__file__).resolve().parent / 'data'
FORMAT = 'hrma-kimya-1'

GAS_CONSTANT = 8.31446261815324          # J/(mol K); N_A k_B, SI 2019 (kesin)
CALORIE = 4.184                          # J; ısıl kimya kalorisi (tanım)
DEBYE = 3.33564095198152e-30             # C m; 1e-21/c (c = 299792458 m/s, kesin)
ANGSTROM = 1.0e-10                       # m

_GEOMETRY = {'atom': 0, 'linear': 1, 'nonlinear': 2}
_TYPE = {'elementary': 0, 'three_body': 1, 'falloff': 2}
_REACTION_KEYS = {
    'equation', 'reactants', 'products', 'reversible', 'type', 'rate', 'low', 'troe',
    'default_efficiency', 'efficiencies', 'orders', 'pressure_exponent',
    'pressure_reference_Pa', 'duplicate', 'source', 'source_id', 'note'}


class MechanismFileError(ValueError):
    """Mekanizma dosyası bozuk, eksik ya da kaynaksız."""


def available_mechanisms():
    """Paketle gelen mekanizma adları (sıralı)."""
    return sorted(p.stem for p in DATA_DIR.glob('*.json'))


def load_mechanism(name_or_path):
    """JSON'u okur ve yapısını doğrular; dosyadaki birimlerle sözlük döndürür."""
    path = pathlib.Path(name_or_path)
    if path.suffix != '.json':
        path = DATA_DIR / f'{name_or_path}.json'
    try:
        doc = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        raise MechanismFileError(f'mekanizma dosyası yok: {path}') from None
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise MechanismFileError(f'mekanizma dosyası okunamadı: {path}: {exc}') from exc
    _validate(doc)
    return doc


def _validate(doc):
    if not isinstance(doc, dict) or doc.get('format') != FORMAT:
        raise MechanismFileError(f'dosya biçimi {FORMAT!r} değil')
    for key in ('name', 'license', 'sources', 'units', 'elements', 'species', 'reactions',
                'reference_pressure_Pa'):
        if key not in doc:
            raise MechanismFileError(f'zorunlu alan yok: {key}')
    u = doc['units']
    if u.get('length') != 'cm' or u.get('quantity') != 'mol' or u.get('time') != 's' or (
            u.get('activation') not in ('cal/mol', 'K')):
        raise MechanismFileError(f'desteklenmeyen birim takımı: {u}')
    sources = doc['sources']
    symbols = [e['symbol'] for e in doc['elements']]
    names = [s['name'] for s in doc['species']]
    if len(set(symbols)) != len(symbols) or len(set(names)) != len(names):
        raise MechanismFileError('yinelenen öğe ya da tür adı')

    def cite(row, what):
        if row.get('source') not in sources:
            raise MechanismFileError(f'kaynaksız satır: {what}')

    for e in doc['elements']:
        cite(e, e['symbol'])
    for s in doc['species']:
        t = s['thermo']
        cite(t, s['name'] + ' ısıl')
        width = {'NASA7': 7, 'NASA9': 9}.get(t.get('form'))
        if width is None:
            raise MechanismFileError(f"bilinmeyen ısıl biçim: {s['name']}")
        if len(t['ranges_K']) != len(t['coefficients']) + 1 or any(
                len(c) != width for c in t['coefficients']):
            raise MechanismFileError(f"ısıl katsayı boyutu bozuk: {s['name']}")
        if not (0.0 < t.get('extended_lower_K', t['ranges_K'][0]) <= t['ranges_K'][0]
                and t['ranges_K'][-1] <= t.get('extended_upper_K', t['ranges_K'][-1]) < math.inf):
            raise MechanismFileError(f"aralık uzatması geçersiz: {s['name']}")
        unknown = set(s['composition']) - set(symbols)
        if unknown or not s['composition']:
            raise MechanismFileError(f"tür bileşimi bozuk: {s['name']} {sorted(unknown)}")
        if 'transport' in s:
            cite(s['transport'], s['name'] + ' taşınım')
            if s['transport']['geometry'] not in _GEOMETRY:
                raise MechanismFileError(f"bilinmeyen geometri: {s['name']}")
    for r in doc['reactions']:
        cite(r, r.get('equation', '?'))
        extra = set(r) - _REACTION_KEYS
        if extra or r.get('type') not in _TYPE:
            raise MechanismFileError(f"bilinmeyen alan/tür: {r.get('equation')} {sorted(extra)}")
        for side in ('reactants', 'products', 'orders', 'efficiencies'):
            bad = set(r.get(side, {})) - set(names)
            if bad:
                raise MechanismFileError(f"bilinmeyen tür {sorted(bad)}: {r['equation']}")


def native_mechanism(name_or_doc):
    """Yerel (C++) çekirdeğin ``chem.Chemistry`` kurucusu için SI sözlüğü."""
    doc = name_or_doc
    if not isinstance(doc, dict):
        doc = load_mechanism(name_or_doc)
    else:
        _validate(doc)
    symbols = [e['symbol'] for e in doc['elements']]
    weights = [float(e['weight']) for e in doc['elements']]
    index = {s['name']: i for i, s in enumerate(doc['species'])}
    activation = 1.0 if doc['units']['activation'] == 'K' else CALORIE / GAS_CONSTANT

    species = []
    for s in doc['species']:
        atoms = [float(s['composition'].get(e, 0.0)) for e in symbols]
        t = s['thermo']
        coeff = [([0.0, 0.0] + [float(x) for x in c]) if t['form'] == 'NASA7'
                 else [float(x) for x in c] for c in t['coefficients']]
        tr = s.get('transport')
        species.append({
            'name': s['name'], 'atoms': atoms,
            'weight': math.fsum(a * w for a, w in zip(atoms, weights)),
            'limits': [float(t.get('extended_lower_K', t['ranges_K'][0]))]
            + [float(x) for x in t['ranges_K'][1:-1]]
            + [float(t.get('extended_upper_K', t['ranges_K'][-1]))], 'coefficients': coeff,
            'transport': None if tr is None else {
                'geometry': _GEOMETRY[tr['geometry']],
                'sigma': tr['diameter_A'] * ANGSTROM, 'eps_k': tr['well_depth_K'],
                'dipole': tr['dipole_D'] * DEBYE,
                'polarizability': tr['polarizability_A3'] * ANGSTROM**3,
                'z_rot': tr['z_rot_298']}})

    def rate(k, order):
        return [float(k['A']) * 1.0e-3 ** (order - 1.0), float(k['b']),
                float(k['Ea']) * activation]

    def side(d):
        return [(index[n], float(v)) for n, v in d.items()]

    reactions = []
    for r in doc['reactions']:
        orders = r.get('orders', {})
        n = math.fsum((orders or r['reactants']).values())
        kind = r['type']
        reactions.append({
            'equation': r['equation'], 'type': _TYPE[kind], 'reversible': bool(r['reversible']),
            'reactants': side(r['reactants']), 'products': side(r['products']),
            'orders': side(orders), 'efficiencies': side(r.get('efficiencies', {})),
            'default_efficiency': float(r.get('default_efficiency', 1.0)),
            'rate': rate(r['rate'], n + (1.0 if kind == 'three_body' else 0.0)),
            'low': rate(r['low'], n + 1.0) if kind == 'falloff' else None,
            'troe': [float(x) for x in r.get('troe', [])],
            'pressure_exponent': float(r.get('pressure_exponent', 0.0)),
            'pressure_reference': float(r.get('pressure_reference_Pa', 1.0e5))})
    return {'reference_pressure': float(doc['reference_pressure_Pa']), 'elements': symbols,
            'element_weights': weights, 'species': species, 'reactions': reactions}
