# -*- coding: utf-8 -*-
"""3B gerilme sonuçlarının pakete yazılması (``package`` çağırır)."""
import math

import numpy as np

from hrma.export.transfer import manifest, solid_deck, tables, texts
from hrma.export.transfer.model import TransferInputError
from hrma.export.transfer.solid_deck import FACE_CORNERS
from hrma.mesh.topology import TET10_TO_CCX

#: Desteler arası yük bileşkesi kıyasının bağıl toleransı.
RESULTANT_REL_TOL = 1.0e-9
#: Yayımlanan skaler → (sütun adı, SI değil: birim adda yazar).
SCALAR_COLUMNS = {'stress': 'von_mises_MPa', 'temperature': 'temperature_K',
                  'stress_thermal': 'von_mises_pressure_thermal_MPa',
                  'stress_pressure': 'von_mises_pressure_MPa'}
_ENDPOINT = '/api/stress-jobs'
_FIELDS = ['part', 'level', 'inputs', 'field.nodes', 'field.elements', 'rows']


def _clean(values):
    """float32 → aynı ikiliye dönen en kısa ondalık (float64)."""
    flat = np.asarray(values)
    if flat.dtype != np.float32:
        return flat.astype(float)
    return np.array([float(str(v)) for v in flat.ravel()]).reshape(flat.shape)


def add_solid(pkg, solid):
    """Bir parçanın desteleri, yük tablosu, sınır koşulu ve sonuçları."""
    unit, part, result = pkg.unit, solid.part, solid.result
    base = f'mesh/solid_{part}/{pkg.stem}_{part}'
    origin = (_ENDPOINT, _FIELDS)
    header = _header(solid)
    decks = []
    for case in solid.cases:
        tail = '' if len(solid.cases) == 1 else f'_{case.name}'
        title = f'{pkg.stem} {part} {case.name}'
        deck = solid_deck.build(case, unit, title, header)
        decks.append((case, tail, deck))
        _write_decks(pkg, solid, deck, base + tail, title, origin)
    first = decks[0][2]
    for case, tail, deck in decks:
        if deck.pressures:
            pkg.add(f'loads/solid_{part}{tail}_face_pressure.csv',
                    tables.write_csv(_load_columns(deck, unit)), 'structural_load',
                    'CSV', origin, unit='column name')
    pkg.add(f'loads/solid_{part}_boundary_conditions.json',
            manifest.to_json(_conditions(solid, decks)), 'boundary_conditions',
            'JSON', origin)
    _write_results(pkg, solid, first, origin)
    pkg.limits += [{'text': str(code).replace('_', ' '),
                    'source': f'3D stress {part}: not_modelled'}
                   for code in result.get('not_modelled') or ()]


def _header(solid):
    copies = len(solid.result['field'].get('copies') or [1])
    level = solid.result.get('level')
    return (f'Part: {solid.part}, mesh level: {level}, '
            f'{copies} rotated or mirrored copies make the full part',
            'Linear elastic model solved by HRMA (hrma.fea3d), 10-node tetrahedra')


def _write_decks(pkg, solid, deck, base, title, origin):
    unit = pkg.unit
    outputs = []
    if 'abaqus' in pkg.formats:
        outputs.append((f'{base}.inp', deck.inp, 'Abaqus input (keyword)',
                        ['CalculiX', 'Abaqus/Standard', 'Abaqus/CAE'],
                        dict(verified=texts.SOLID_SOLVED_WITH_CCX)))
    if 'ansys' in pkg.formats:
        outputs.append((f'{base}.cdb', solid_deck.write_cdb(deck, title),
                        'ANSYS MAPDL blocked archive',
                        ['ANSYS Mechanical APDL', 'ANSYS Workbench External Model'],
                        dict(untested=texts.ANSYS_UNTESTED)))
    if 'nastran' in pkg.formats:
        outputs.append((f'{base}.bdf', solid_deck.write_bdf(deck, title),
                        'Nastran bulk data', ['MSC Nastran', 'Simcenter Nastran'],
                        dict(untested=texts.NASTRAN_UNTESTED)))
    expected = deck.resultant()
    scale = float(sum(abs(p) for _, _, p in deck.pressures)) or 1.0
    for path, text, fmt, tools, more in outputs:
        partial = deck.contact and not path.endswith('.inp')
        role = 'solid_mesh' if partial else 'solid_model'
        counts, total = solid_deck.read_back(path, text)
        want = {'nodes': len(deck.nodes), 'elements': len(deck.elems),
                'loaded_faces': 0 if partial else len(deck.pressures)}
        if not deck.contact:
            size = max(float(np.linalg.norm(expected)), 1e-6 * scale)
            if np.linalg.norm(total - expected) > RESULTANT_REL_TOL * size * 1e3:
                raise TransferInputError('readback_mismatch', path,
                                         f'load resultant {total} != {expected}')
            pkg.checks.append({'file': path, 'check': 'load resultant read back [N]',
                               'file_value': total.tolist(),
                               'model_value': expected.tolist()})
        for key, value in want.items():
            # Temaslı .inp'te her adım kendi yük satırlarını yazar.
            if key == 'loaded_faces' and deck.contact:
                continue
            pkg.checks.append({'file': path, 'check': f'{key} read back',
                               'file_count': counts[key], 'model_count': value})
            if counts[key] != value:
                raise TransferInputError('readback_mismatch', path,
                                         f'{key}: {counts[key]} != {value}')
        pkg.add(path, text, role, fmt, origin, tools=tools, counts=counts,
                signature=solid.cases[0].model.mesh_signature_computed,
                frame=f"axis {solid.result['field'].get('axis')}",
                unit=unit.text, **more)
    if deck.contact and ('ansys' in pkg.formats or 'nastran' in pkg.formats):
        pkg.skip('solid_contact', texts.CONTACT_ONLY_INP)


def _load_columns(deck, unit):
    rows = deck.pressures
    mid = np.array([deck.nodes[deck.elems[e - 1][list(FACE_CORNERS[f])]].mean(axis=0)
                    for e, f, _ in rows]) / unit.length
    return [('element', [r[0] for r in rows]), ('face', [r[1] for r in rows]),
            *((f'{a}_mid_m', mid[:, k]) for k, a in enumerate('xyz')),
            ('p_Pa', [r[2] / unit.stress for r in rows])]


def _conditions(solid, decks):
    """Mesnet, simetri bağı ve adımlar; HRMA modelinin kendi adlarıyla."""
    model = solid.cases[0].model
    out = {
        'part': solid.part, 'level': solid.result.get('level'),
        'supports': [{'name': b.name, 'node_group': b.node_group,
                      'dofs': [('ux', 'uy', 'uz')[d] for d in b.dofs],
                      'value_m': b.value} for b in model.bcs],
        'ties': [{'name': m.name, 'type': type(m).__name__} for m in model.mpcs],
        'contact_pairs': int(sum(len(g.pairs) for g in model.gaps)),
        'load_cases': []}
    for case, _, deck in decks:
        out['load_cases'].append({
            'name': case.name,
            'steps': [{'name': s.name, 'loads': list(s.active_loads),
                       'pretension': s.pretension_mode} for s in case.model.steps],
            'pressures_Pa': {y.name: y.pressure for y in case.model.loads
                             if hasattr(y, 'pressure')},
            'temperature': None if case.temperature_K is None else {
                'reference_K': case.reference_K,
                'min_K': float(np.min(case.temperature_K)),
                'max_K': float(np.max(case.temperature_K))},
            'constraint_equations': len(deck.equations)})
    pre = [m for m in model.mpcs if type(m).__name__ == 'Pretension']
    if pre:
        out['bolt_preload_N'] = [m.value for m in pre]
    return out


def _write_results(pkg, solid, deck, origin):
    unit, part = pkg.unit, solid.part
    columns, data = [], []
    X = solid.nodes_m
    if solid.displacement_m is not None:
        u = _clean((solid.displacement_m * 1e3).astype(np.float32))
        columns += [(f'u{a}_mm', u[:, k]) for k, a in enumerate('xyz')]
        data.append(('displacement_mm', u))
    for name, (_, values) in solid.scalars.items():
        column = SCALAR_COLUMNS.get(name, name)
        v = _clean(values)
        columns.append((column, v))
        data.append((column, v))
    pkg.add(f'results/solid_{part}_nodal.csv', tables.write_csv(
        [('node', range(1, len(X) + 1)),
         *((f'{a}_m', X[:, k]) for k, a in enumerate('xyz')), *columns]),
        'result', 'CSV', (_ENDPOINT, ['field']), unit='column name')
    if 'vtu' in pkg.formats:
        elems = np.asarray(solid.elems)[:, list(TET10_TO_CCX)]
        pkg.add(f'results/solid_{part}_result.vtu', solid_deck.write_vtu(
            X * unit.length, elems, data, [('body', np.asarray(
                solid.body_of).astype(int))]), 'result',
            'VTK XML UnstructuredGrid (ASCII)', (_ENDPOINT, ['field']),
            tools=['ParaView'], verified=texts.VTU_READ_BACK,
            unit=f"coordinates {unit.labels['length']}, fields in the array name",
            counts={'nodes': len(X), 'elements': len(elems)})
    r = solid.result
    pkg.add(f'results/solid_{part}_checks.json', manifest.to_json({
        'part': part, 'level': r.get('level'), 'inputs': r.get('inputs'),
        'verdict': r.get('verdict'), 'rows': _finite(r.get('rows')),
        'facts': _finite(r.get('facts')), 'assumptions': _finite(r.get('assumptions')),
        'equilibrium_rel_error': _finite(r.get('equilibrium_rel_error')),
        'materials': r.get('materials')}), 'result', 'JSON', (_ENDPOINT, ['rows']))


def _finite(value):
    """Sonlu olmayan sayı JSON'a yazılmaz (yerine boş)."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {k: _finite(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_finite(v) for v in value]
    return value


def material_names(solid):
    """Çözülen modeldeki malzeme kayıtları (yanıttaki sırayla)."""
    keys = [m.source.split(':')[-1] for m in solid.cases[0].model.materials.values()]
    return list(dict.fromkeys(keys))
