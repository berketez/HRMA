# -*- coding: utf-8 -*-
"""3B modelin (tet10) desteleri: Abaqus/CalculiX, ANSYS MAPDL, Nastran, VTU.

``.inp`` HRMA'nın kendi ikinci yol yazıcısından gelir (``hrma.fea3d.inp3d``;
aynı ağ CalculiX'te de çözülür), burada başlık, yoğunluk ve sıcaklık
kartları eklenir. ``.cdb`` ve ``.bdf`` O METİNDEN okunan sayılarla yazılır:
kısıt elemesi, birim ve yük için ikinci hesap yoktur.

Düğüm sırası dört biçimde aynıdır (5 = 1-2, 6 = 2-3, 7 = 3-1, 8 = 1-4,
9 = 2-4, 10 = 3-4): Abaqus Analysis User's Guide "Three-dimensional solid
element library" C3D10; ANSYS Element Reference SOLID187 (M, N, O, P, Q, R);
Nastran CTETRA (pyNastran 1.4.1 CTETRA10); VTK_QUADRATIC_TETRA. Yüz numarası
Abaqus ve SOLID187'de aynıdır: 1 = 1-2-3, 2 = 1-2-4, 3 = 2-3-4, 4 = 3-1-4.

Nastran PLOAD4'te CTETRA yüzü iki köşeyle verilir: G1 yüzde, G4 yüzde olmayan
köşedir; pozitif basınç içeri doğrudur (Autodesk Nastran Reference PLOAD4,
https://help.autodesk.com/cloudhelp/2018/DEU/NSTRN-Reference/files/
GUID-20BA4D71-F622-4C32-948E-CD17F82EC3E1.htm; 23 Ara 2026 arama özetinden).

ANSYS ve Nastran bu makinede yok: içe aktarma DENENMEDİ. Dosyalar bağımsız
okuyucularla (ansys-mapdl-reader, pyNastran) geri okunarak sınanır.
"""
import re
from dataclasses import dataclass, field, replace
from typing import Dict, List, Optional, Tuple

import numpy as np

from hrma.export.transfer.limits import MAX_ELEMENTS, MAX_NODES
from hrma.export.transfer.mapdl_cdb import _component, mp_lines
from hrma.export.transfer.materials import resolve
from hrma.export.transfer.model import Material, TransferInputError
from hrma.export.transfer.numfmt import (deck_number, exact_number,
                                         fortran_e21_13e3, nastran_field)
from hrma.export.transfer.solid_units import material as material_in
from hrma.export.transfer.solid_units import solid as model_in
from hrma.export.transfer.tables import COLUMN_NAME
from hrma.export.transfer.textsafe import card_name, comment_text

#: Yüz no (1..4) → köşeler (0 tabanlı) ve yüzde olmayan köşe.
FACE_CORNERS = {1: (0, 1, 2), 2: (0, 1, 3), 3: (1, 2, 3), 4: (2, 0, 3)}
OPPOSITE = {1: 3, 2: 2, 3: 0, 4: 1}
VTK_QUADRATIC_TETRA = 24
_AXIS = ('X', 'Y', 'Z')
#: Hiç ulaşılmayan akma sınırı [Pa]. CalculiX 2.23 doğrusal adımda GAPUNI'yi bir
#: kez doğrusallaştırır; ``inp3d`` bu yüzden NLGEOM yazar, o da küçük şekil
#: değiştirmeli HRMA modeline geometrik doğrusal olmama katar (örnek flanşta
#: %0,20). Sınırlı akmalı malzeme aynı yinelemeyi NLGEOM'suz açar: fark %0,03
#: (ölçüm: docs/scofield/raw/OH/V310/bagla-aktarim/olcum.json).
NEVER_YIELDS_PA = 1.0e15
_LOAD_SET, _TEMP_SET, _TEMP_INITIAL_SET = 1, 3, 4


@dataclass
class SolidDeck:
    """``.inp`` metni ve ondan okunan sayılar (deste birimiyle)."""
    inp: str
    nodes: np.ndarray                            # (N, 3)
    elems: np.ndarray                            # (E, 10), 0 tabanlı
    materials: List[Material]                    # sıra = malzeme numarası
    material_of: np.ndarray                      # (E,), 1 tabanlı
    node_sets: Dict[str, np.ndarray]
    fixed: List[Tuple[int, int]]                 # (düğüm 1.., eksen 1..3), u = 0
    equations: List[List[Tuple[int, int, float]]]
    pressures: List[Tuple[int, int, float]]      # (eleman 1.., yüz 1..4, p)
    forces: List[Tuple[int, int, float]]
    temperature: Optional[np.ndarray] = None
    reference: Optional[float] = None
    contact: bool = False
    header: Tuple[str, ...] = ()
    names: Dict[str, str] = field(default_factory=dict)

    def resultant(self):
        """Yüz basınçlarının ve düğüm kuvvetlerinin bileşkesi [N].

        Yüz alanı köşe üçgenindendir (üç biçimin kıyası için aynı ölçü)."""
        total = np.zeros(3)
        for e, f, p in self.pressures:
            conn = self.elems[e - 1]
            total += face_force(self.nodes[conn[list(FACE_CORNERS[f])]],
                                self.nodes[conn[OPPOSITE[f]]], p)
        for _, axis, value in self.forces:
            total[axis - 1] += value
        return total


def face_force(corners, inside, pressure):
    """Köşe üçgenine etkiyen kuvvet; pozitif basınç gövdeye doğru iter."""
    a, b, c = np.asarray(corners, float)
    n = 0.5 * np.cross(b - a, c - a)
    return pressure * (n if n @ (np.asarray(inside, float) - a) > 0 else -n)


def build(case, unit, title, header=()):
    """Yük hâli (``solid_model.LoadCase``) + birim takımı → ``SolidDeck``."""
    from hrma.fea3d.inp3d import InpError, render_inp
    from hrma.fea3d.model import Step
    source = case.model
    if source.n_nodes > MAX_NODES or source.n_elems > MAX_ELEMENTS:
        raise TransferInputError('mesh_size', 'mesh',
                                 f'{source.n_nodes} nodes / {source.n_elems} elements')
    model = model_in(source, unit)
    if case.temperature_K is not None:
        model = replace(model, temperature=None, steps=tuple(
            Step(s.name, 'static', s.active_loads, ('displacement', 'stress'))
            for s in model.steps))
    try:
        deck = render_inp(model, all_steps=len(model.steps) > 1)
    except InpError as exc:
        raise TransferInputError('deck_not_written', 'inp3d', str(exc)) from exc
    records = {deck.names['materials'][k]: _material(m, unit)
               for k, m in source.materials.items()}
    names = {v: k for kind in deck.names.values() for k, v in kind.items()}
    names.update({k: rec.name for k, rec in records.items()})
    head = (f'Units: {unit.text}',
            f'Mesh signature (metres): {source.mesh_signature_computed}',
            *header)
    text = _decorate(deck.text, records, names, title, head, case,
                     NEVER_YIELDS_PA * unit.stress)
    out = _parse(text)
    out.header, out.names = tuple(head), names
    out.materials = [records[k] for k in sorted(records, key=_number)]
    if case.temperature_K is not None:
        out.temperature = np.asarray(case.temperature_K, float)
        out.reference = float(case.reference_K)
    return out


def _number(name):
    return int(name.rsplit('_', 1)[1])


def _material(m, unit):
    """``Material3D`` → deste malzemesi; yoğunluk ve ısı kaydı veritabanından."""
    key = m.source.split(':')[-1]
    found = resolve(key)
    rec = found[1] if found else {}
    return material_in(Material(
        card_name(found[0] if found else key, 'HRMA_MATERIAL'), E_Pa=m.E, nu=m.nu,
        density_kg_m3=m.rho or rec.get('density'), expansion_1_K=m.alpha,
        conductivity_W_mK=rec.get('thermal_conductivity'),
        specific_heat_J_kgK=rec.get('specific_heat')), unit)


def _decorate(text, records, names, title, head, case, never_yields):
    """Başlık, ad açıklamaları, yoğunluk ve sıcaklık kartları."""
    out = ['*HEADING', ' ' + comment_text(f'HRMA 3D stress model {title}')]
    out += [f'** {comment_text(line)}' for line in head]
    out += [f'** {k} = {comment_text(v)}' for k, v in sorted(names.items())]
    lines, current, hot = text.splitlines(), None, case.temperature_K is not None
    # İlk iki satır inp3d'nin künyesidir (şema, birim çevrilmiş ağın imzası).
    k, contact = 2, '*STEP, NLGEOM' in lines
    while k < len(lines):
        line = lines[k]
        if line == '*STEP, NLGEOM':
            line = '*STEP'
        if line.startswith('*MATERIAL, NAME='):
            current = records[line.split('=')[1]]
        if line == '*STEP' and case.tied is not None:
            axis, ids = case.tied
            out.append('*EQUATION')
            for n in ids[1:]:
                out += ['2', f'{n + 1}, {axis + 1}, 1, {ids[0] + 1}, {axis + 1}, -1']
        if line == '*STEP' and hot:
            out += ['*INITIAL CONDITIONS, TYPE=TEMPERATURE',
                    f'NALL, {deck_number(case.reference_K)}']
        out.append(line)
        if line == '*ELASTIC':
            k += 1
            out.append(lines[k])
            if contact:
                out += ['** Never reached: this limit only makes CalculiX iterate the',
                        '** contact while the kinematics stay small-displacement.',
                        '*PLASTIC', f'{deck_number(never_yields)}, 0.']
            if current.density_kg_m3:
                out += ['*DENSITY', deck_number(current.density_kg_m3)]
            if hot:
                if not current.expansion_1_K:
                    raise TransferInputError('missing_material_property',
                                             current.name, 'thermal expansion')
                out += [f'*EXPANSION, ZERO={deck_number(case.reference_K)}',
                        deck_number(current.expansion_1_K)]
        if line == '*STATIC' and hot:
            out.append('*TEMPERATURE')
            out += [f'{n}, {deck_number(t)}'
                    for n, t in enumerate(case.temperature_K, start=1)]
        k += 1
    return '\n'.join(out) + '\n'


def _options(line):
    head, *rest = [p.strip() for p in line.split(',')]
    return head.upper(), dict((q.split('=', 1) + [''])[:2] for q in rest)


def _parse(text):
    """``.inp`` → ``SolidDeck``. Yalnız ilk adım; çok adımlı deste temaslıdır."""
    nodes, elems, sets, groups, sections = [], [], {}, {}, []
    fixed, equations, pressures, forces = [], [], [], []
    key, opt, contact, need, steps = '', {}, False, 0, 0
    order = []
    for line in text.splitlines():
        if line.startswith('**') or not line.strip():
            continue
        if line.startswith('*'):
            key, opt = _options(line)
            steps += key == '*STEP'
            contact |= key in ('*GAP', '*CONTROLS') or 'FIXED' in opt
            if key == '*MATERIAL':
                order.append(opt['NAME'])
            if key == '*SOLID SECTION':
                sections.append((opt['ELSET'], opt['MATERIAL']))
            need = 0
            continue
        cells = [c.strip() for c in line.split(',')]
        if key == '*NODE':
            nodes.append([float(c) for c in cells[1:4]])
        elif key == '*ELEMENT' and opt.get('TYPE') == 'C3D10':
            elems.append([int(c) - 1 for c in cells[1:11]])
        elif key == '*NSET':
            sets.setdefault(opt['NSET'], []).extend(int(c) for c in cells if c)
        elif key == '*ELSET':
            groups.setdefault(opt['ELSET'], []).extend(int(c) for c in cells if c)
        elif steps > 1:
            continue
        elif key == '*BOUNDARY':
            ids = sets[cells[0]] if cells[0] in sets else [int(cells[0])]
            if len(cells) > 3 and float(cells[3]) != 0.0:
                contact = True                   # yalnız ön yük kısalması
                continue
            fixed += [(n, d) for n in ids
                      for d in range(int(cells[1]), int(cells[2]) + 1)]
        elif key == '*EQUATION':
            if need == 0:
                need = int(cells[0])
                equations.append([])
                continue
            for i in range(0, len(cells), 3):
                equations[-1].append((int(cells[i]), int(cells[i + 1]),
                                      float(cells[i + 2])))
            if len(equations[-1]) == need:
                need = 0
        elif key == '*DLOAD':
            pressures.append((int(cells[0]), int(cells[1][1:]), float(cells[2])))
        elif key == '*CLOAD':
            ids = sets[cells[0]] if cells[0] in sets else [int(cells[0])]
            forces += [(n, int(cells[1]), float(cells[2])) for n in ids]
    number = {name: k for k, name in enumerate(sorted(order, key=_number), start=1)}
    material_of = np.zeros(len(elems), dtype=int)
    for group, name in sections:
        material_of[np.asarray(groups[group]) - 1] = number[name]
    if np.any(material_of == 0):
        raise TransferInputError('invalid_mesh', 'sections',
                                 'an element has no material')
    contact |= steps > 1
    # Temaslı modelde referans düğümler (ön yük) elemansızdır; .cdb/.bdf ağına
    # girmez. Eşitlik ve kuvvetleri de onlara bağlıdır.
    used = int(np.max(elems)) + 1
    return SolidDeck(
        text, np.asarray(nodes, float)[:used], np.asarray(elems, int), [],
        material_of, {k: np.asarray(v, int) for k, v in sets.items()},
        sorted(set(fixed)), equations, pressures, forces, contact=contact)


# ---------------------------------------------------------------------------
# ANSYS MAPDL
# ---------------------------------------------------------------------------
def write_cdb(deck, title):
    """SOLID187 blok arşivi. Temaslı modelde yalnız ağ, malzeme ve kümeler."""
    n, m = len(deck.nodes), len(deck.elems)
    out = [f'/COM, HRMA 3D stress model {comment_text(title)}']
    out += [f'/COM, {comment_text(line)}' for line in deck.header]
    out += [f'/COM, material {k} = {rec.name}'
            for k, rec in enumerate(deck.materials, start=1)]
    out += ['/COM, Written by HRMA, not by MAPDL CDWRITE; import not tested.']
    if deck.contact:
        out += ['/COM, MESH AND MATERIALS ONLY: contact, bolt preload, symmetry ties',
                '/COM, supports and loads are NOT in this file (see README). The bolt',
                '/COM, is split at its preload section (coincident node pairs).']
    out += ['/PREP7', 'ET,        1,187',
            f'NBLOCK,6,SOLID,{n:10d},{n:10d}', '(3i9,6e21.13e3)']
    out += [f'{i:9d}{0:9d}{0:9d}' + ''.join(map(fortran_e21_13e3, p))
            for i, p in enumerate(deck.nodes.tolist(), start=1)]
    out += ['N,R5.3,LOC,       -1,', f'EBLOCK,19,SOLID,{m:10d},{m:10d}', '(19i10)']
    for k, conn in enumerate(deck.elems.tolist()):
        head = (int(deck.material_of[k]), 1, 1, 1, 0, 0, 0, 0, 10, 0, k + 1)
        ids = [c + 1 for c in conn]
        out.append(''.join(f'{v:10d}' for v in (*head, *ids[:8])))
        out.append(''.join(f'{v:10d}' for v in ids[8:]))
    out.append(f'{-1:10d}')
    for name, ids in deck.node_sets.items():
        out += _component('N_' + card_name(deck.names.get(name, name), 'SET'),
                          'NODE', np.sort(ids))
    for k, rec in enumerate(deck.materials, start=1):
        out += mp_lines(rec, k)
    if not deck.contact:
        out += [f'D,{i},U{_AXIS[d - 1]},0.0' for i, d in deck.fixed]
        for k, terms in enumerate(deck.equations, start=1):
            for i in range(0, len(terms), 3):
                out.append(f'CE,{k},0.0,' + ','.join(
                    f'{a},U{_AXIS[d - 1]},{deck_number(c)}'
                    for a, d, c in terms[i:i + 3]))
        out += [f'SFE,{e:10d},{f},PRES,0,{deck_number(p)}'
                for e, f, p in deck.pressures]
        out += [f'F,{i},F{_AXIS[d - 1]},{deck_number(v)}' for i, d, v in deck.forces]
        if deck.temperature is not None:
            out.append(f'TREF,{deck_number(deck.reference)}')
            out += [f'BF,{i},TEMP,{deck_number(t)}'
                    for i, t in enumerate(deck.temperature, start=1)]
    return _ascii(out + ['/GO', 'FINISH'])


# ---------------------------------------------------------------------------
# Nastran
# ---------------------------------------------------------------------------
def _large(name, *cells):
    """Büyük alanlı kart: satır başına dört 16'lık alan, ``*`` devam işareti."""
    cells = [str(c) for c in cells]
    if any(len(c) > 16 for c in cells):
        raise ValueError(f'{name}: field does not fit the 16-character format')
    cells += [''] * (-len(cells) % 8)
    rows = [cells[i:i + 4] for i in range(0, len(cells), 4)]
    return [(f'{name + "*" if k == 0 else "*":<8s}'
             + ''.join(f'{c:>16s}' for c in row)
             + ('*' if k < len(rows) - 1 else '')).rstrip()
            for k, row in enumerate(rows)]


def _small(name, *cells):
    return f'{name:<8s}' + ''.join(f'{c:>8}' for c in cells)


def write_bdf(deck, title):
    """SOL 101 destesi (CTETRA 10). Temaslı modelde yalnız ağ ve malzeme."""
    hot = deck.temperature is not None and not deck.contact
    out = [f'$ HRMA 3D stress model {comment_text(title, 40)}']
    out += [f'$ {comment_text(line, 70)}' for line in deck.header]
    out += [f'$ material {k} = {rec.name}'
            for k, rec in enumerate(deck.materials, start=1)]
    out += ['$ Import into Nastran was not tested.']
    if deck.contact:
        out += ['$ MESH AND MATERIALS ONLY: contact, bolt preload, symmetry ties,',
                '$ supports and loads are NOT in this file (see README). The bolt is',
                '$ split at its preload section (coincident node pairs).']
    out += ['SOL 101', 'CEND', 'DISPLACEMENT = ALL', 'STRESS = ALL']
    if not deck.contact:
        out += ['SPCFORCES = ALL', 'SPC = 1', f'LOAD = {_LOAD_SET}']
        out += ['MPC = 1'] if deck.equations else []
        out += [f'TEMPERATURE(INITIAL) = {_TEMP_INITIAL_SET}',
                f'TEMPERATURE(LOAD) = {_TEMP_SET}'] if hot else []
    out.append('BEGIN BULK')
    for i, p in enumerate(deck.nodes.tolist(), start=1):
        out += _large('GRID', i, '', *map(nastran_field, p))
    for k, conn in enumerate(deck.elems.tolist()):
        ids = [c + 1 for c in conn]
        out += [_small('CTETRA', k + 1, int(deck.material_of[k]), *ids[:6]),
                _small('', *ids[6:])]
    for k, m in enumerate(deck.materials, start=1):
        out.append(_small('PSOLID', k, k))
        out += _large('MAT1', k, nastran_field(m.E_Pa), '', nastran_field(m.nu),
                      nastran_field(m.density_kg_m3) if m.density_kg_m3 else '',
                      nastran_field(m.expansion_1_K) if m.expansion_1_K else '',
                      nastran_field(deck.reference) if hot else '')
    if not deck.contact:
        out += _nastran_loads(deck, hot)
    return _ascii(out + ['ENDDATA'])


def _nastran_loads(deck, hot):
    out = []
    by_node = {}
    for i, d in deck.fixed:
        by_node.setdefault(i, set()).add(d)
    out += [_small('SPC1', 1, ''.join(map(str, sorted(ds))), i)
            for i, ds in sorted(by_node.items())]
    for terms in deck.equations:
        cells = [1]
        for k, (i, d, c) in enumerate(terms):
            # Satır başına iki terim: SID/boş, G, C, A | G, C, A, boş.
            if k and k % 2 == 0:
                cells += ['', '']
            cells += [i, d, nastran_field(c)]
        out += _large('MPC', *cells)
    for e, f, p in deck.pressures:
        conn = deck.elems[e - 1]
        out += _large('PLOAD4', _LOAD_SET, e, nastran_field(p), '', '', '',
                      conn[FACE_CORNERS[f][0]] + 1, conn[OPPOSITE[f]] + 1)
    for i, d, v in deck.forces:
        out += _large('FORCE', _LOAD_SET, i, '', nastran_field(v),
                      *('1.0' if k == d else '0.0' for k in (1, 2, 3)))
    if hot:
        out += _large('TEMPD', _TEMP_INITIAL_SET, nastran_field(deck.reference))
        for i, t in enumerate(deck.temperature, start=1):
            out += _large('TEMP', _TEMP_SET, i, nastran_field(t))
    return out


# ---------------------------------------------------------------------------
# VTU
# ---------------------------------------------------------------------------
def write_vtu(nodes, elems_vtk, point_data, cell_data=()):
    """Tet10 sonuç dosyası (ASCII). ``point_data``: ``[(ad, (N,) | (N, 3))]``."""
    n, m = len(nodes), len(elems_vtk)

    def array(name, values, count):
        if not COLUMN_NAME.match(name):
            raise ValueError(f'invalid array name: {name!r}')
        v = np.asarray(values)
        if v.shape[0] != count or not np.all(np.isfinite(v.astype(float))):
            raise ValueError(f'{name}: expected {count} finite rows')
        whole, width = v.dtype.kind in 'iu', 1 if v.ndim == 1 else v.shape[1]
        body = ' '.join(str(int(x)) if whole else exact_number(x)
                        for x in v.ravel().tolist())
        return (f'<DataArray type="{"Int64" if whole else "Float64"}" Name="{name}" '
                f'NumberOfComponents="{width}" format="ascii">\n{body}\n</DataArray>')
    out = ['<?xml version="1.0"?>',
           '<VTKFile type="UnstructuredGrid" version="0.1" byte_order="LittleEndian">',
           '<UnstructuredGrid>',
           f'<Piece NumberOfPoints="{n}" NumberOfCells="{m}">', '<PointData>',
           *(array(k, v, n) for k, v in point_data), '</PointData>', '<CellData>',
           *(array(k, v, m) for k, v in cell_data), '</CellData>', '<Points>',
           array('Points', nodes, n), '</Points>', '<Cells>',
           array('connectivity', np.asarray(elems_vtk).reshape(-1), 10 * m),
           array('offsets', 10 * np.arange(1, m + 1), m),
           array('types', np.full(m, VTK_QUADRATIC_TETRA), m).replace(
               'type="Int64"', 'type="UInt8"', 1),
           '</Cells>', '</Piece>', '</UnstructuredGrid>', '</VTKFile>']
    return '\n'.join(out) + '\n'


def _ascii(lines):
    text = '\n'.join(lines) + '\n'
    text.encode('ascii')
    return text


# ---------------------------------------------------------------------------
# Geri okuma (yazıcıları kullanmaz)
# ---------------------------------------------------------------------------
def read_back(name, text):
    """Dosyadan sayılanlar: düğüm, eleman, yüklü yüz ve yük bileşkesi [N]."""
    ext = name.rsplit('.', 1)[-1]
    nodes, elems, faces, forces = {'inp': _read_inp, 'cdb': _read_cdb,
                                   'bdf': _read_bdf}[ext](text.splitlines())
    total = np.zeros(3)
    for e, corners, inside, p in faces:
        total += face_force([nodes[c] for c in corners], nodes[inside], p)
    for axis, v in forces:
        total[axis] += v
    return {'nodes': len(nodes), 'elements': len(elems),
            'loaded_faces': len(faces)}, total


def _faces(elems, rows):
    return [(e, [elems[e][c] for c in FACE_CORNERS[f]], elems[e][OPPOSITE[f]], p)
            for e, f, p in rows]


def _read_inp(lines):
    nodes, elems, rows, forces, key, steps, tet = {}, {}, [], [], '', 0, False
    sets, name = {}, ''
    for line in lines:
        if line.startswith('**'):
            continue
        if line.startswith('*'):
            key = line.split(',')[0]
            steps += key == '*STEP'
            tet = 'C3D10' in line
            if key == '*NSET':
                name = line.split('=')[1]
                sets[name] = []
            continue
        c = [q.strip() for q in line.split(',')]
        if key == '*NODE':
            nodes[int(c[0])] = np.array([float(v) for v in c[1:4]])
        elif key == '*ELEMENT' and tet:
            elems[int(c[0])] = [int(v) for v in c[1:]]
        elif key == '*NSET':
            sets[name] += [v for v in c if v]
        elif key == '*DLOAD':
            rows.append((int(c[0]), int(c[1][1]), float(c[2])))
        elif key == '*CLOAD':
            forces += [(int(c[1]) - 1, float(c[2]))] * len(sets.get(c[0], [0]))
    used = {n for e in elems.values() for n in e}
    if steps > 1:                               # ön yük referans düğümü yük değildir
        forces = []
    return {k: v for k, v in nodes.items() if k in used}, elems, _faces(
        elems, rows), forces


def _read_cdb(lines):
    nodes, elems, rows, forces, key, k = {}, {}, [], [], '', 0
    while k < len(lines):
        line = lines[k]
        if line.startswith(('NBLOCK', 'EBLOCK')):
            key = line[0]
            k += 2
            continue
        if line.startswith('N,R5') or line.strip() == '-1':
            key = ''
        elif key == 'N':
            nodes[int(line[:9])] = np.array(
                [float(line[27 + 21 * j:48 + 21 * j]) for j in range(3)])
        elif key == 'E':
            v = [int(line[10 * j:10 * j + 10]) for j in range(19)]
            k += 1
            elems[v[10]] = v[11:] + [int(q) for q in lines[k].split()]
        elif line.startswith('SFE,'):
            c = line.split(',')
            rows.append((int(c[1]), int(c[2]), float(c[5])))
        elif line.startswith('F,'):
            c = line.split(',')
            forces.append(('XYZ'.index(c[2][1]), float(c[3])))
        k += 1
    return nodes, elems, _faces(elems, rows), forces


_EXPONENT = re.compile(r'(?<=[0-9.])([+-][0-9]+)\Z')


def _real(text):
    return float(_EXPONENT.sub(r'e\1', text.strip()))


def _read_bdf(lines):
    nodes, elems, faces, forces, k = {}, {}, [], [], 0
    while k < len(lines):
        name = lines[k][:8].strip()
        if name.endswith('*'):
            cells = []
            while True:
                row = lines[k].ljust(73)
                cells += [row[8 + 16 * j:24 + 16 * j].strip() for j in range(4)]
                if row[72] != '*':
                    break
                k += 1
            if name == 'GRID*':
                nodes[int(cells[0])] = np.array([_real(c) for c in cells[2:5]])
            elif name == 'PLOAD4*':
                e, g1, g4 = int(cells[1]), int(cells[6]), int(cells[7])
                corners = [c for c in elems[e][:4] if c != g4]
                if g1 not in corners:
                    raise ValueError('PLOAD4: G1 is not on the loaded face')
                faces.append((e, corners, g4, _real(cells[2])))
            elif name == 'FORCE*':
                v = [_real(c) for c in cells[4:7]]
                forces.append((int(np.argmax(np.abs(v))), _real(cells[3])))
        elif name == 'CTETRA':
            row = lines[k][8:] + lines[k + 1][8:]
            v = [int(row[8 * j:8 * j + 8]) for j in range(12)]
            elems[v[0]] = v[2:]
            k += 1
        k += 1
    return nodes, elems, faces, forces
