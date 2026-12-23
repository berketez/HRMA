# tests/chemistry/cantera_bridge.py — HRMA mekanizma JSON'undan Cantera nesnesi.
"""Bağımsız ikinci yol: aynı sayılar, başka çözücü.

HRMA'nın JSON'undaki değerler (kaynak birimlerinde) Cantera YAML'ine yazılır;
birim çevrimi, hız ifadesi, düşüş, denge ve taşınım Cantera'nın kendi kodudur.
HRMA okuyucusu (``hrma.chemistry.reader``) burada yalnız dosyayı açmak için
kullanılır; onun SI çevrimi KULLANILMAZ (çevrim hatası da yakalansın).
"""
from __future__ import annotations

import functools
import json

from hrma.chemistry import load_mechanism


def _fmt(side):
    return ' + '.join((f'{v:g} ' if v != 1 else '') + s for s, v in side.items())


def yaml_text(doc):
    names = [s['name'] for s in doc['species']]
    species = []
    for s in doc['species']:
        t = s['thermo']
        entry = {'name': s['name'], 'composition': s['composition'],
                 'thermo': {'model': t['form'], 'temperature-ranges': t['ranges_K'],
                            'reference-pressure': f"{doc['reference_pressure_Pa']} Pa",
                            'data': t['coefficients']}}
        tr = s.get('transport')
        if tr:
            entry['transport'] = {
                'model': 'gas', 'geometry': tr['geometry'], 'diameter': tr['diameter_A'],
                'well-depth': tr['well_depth_K'], 'dipole': tr['dipole_D'],
                'polarizability': tr['polarizability_A3'], 'rotational-relaxation': tr['z_rot_298']}
        species.append(entry)
    reactions = []
    for r in doc['reactions']:
        m = {'elementary': '', 'three_body': ' + M', 'falloff': ' (+M)'}[r['type']]
        arrow = ' <=> ' if r['reversible'] else ' => '
        e = {'equation': _fmt(r['reactants']) + m + arrow + _fmt(r['products']) + m}
        if r['type'] == 'falloff':
            e.update({'type': 'falloff', 'high-P-rate-constant': r['rate'],
                      'low-P-rate-constant': r['low']})
            if r.get('troe'):
                e['Troe'] = dict(zip(('A', 'T3', 'T1', 'T2'), r['troe']))
        else:
            if r['type'] == 'three_body':
                e['type'] = 'three-body'
            e['rate-constant'] = r['rate']
        if r.get('efficiencies'):
            e['efficiencies'] = r['efficiencies']
        if 'default_efficiency' in r:
            e['default-efficiency'] = r['default_efficiency']
        if r.get('orders'):
            e['orders'] = r['orders']
        if r.get('duplicate'):
            e['duplicate'] = True
        reactions.append(e)
    transport = all('transport' in s for s in doc['species'])
    act = doc['units']['activation']
    return json.dumps({
        'units': {'length': 'cm', 'time': 's', 'quantity': 'mol', 'activation-energy': act},
        'phases': [{'name': 'gas', 'thermo': 'ideal-gas', 'elements':
                    [e['symbol'] for e in doc['elements']], 'species': names,
                    'kinetics': 'gas', 'transport': 'mixture-averaged' if transport else 'none',
                    'state': {'T': 300.0, 'P': '1 atm'}}],
        'species': species, 'reactions': reactions})


def cantera_solution(name):
    import cantera as ct
    return ct.Solution(yaml=_text(name))


@functools.lru_cache(maxsize=None)
def _text(name):
    return yaml_text(load_mechanism(name))
