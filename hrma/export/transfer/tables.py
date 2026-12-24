# -*- coding: utf-8 -*-
"""Birimli CSV tabloları (birim sütun adındadır; float64 bit-aynı)."""
import csv
import io
import re

import numpy as np

from hrma.export.transfer import units
from hrma.export.transfer.model import INNER, OUTER
from hrma.export.transfer.numfmt import exact_number
from hrma.export.transfer.textsafe import csv_text

COLUMN_NAME = re.compile(r'[A-Za-z][A-Za-z0-9_]*\Z')


def write_csv(columns, delimiter=','):
    """``[(ad, dizi), ...]`` → CSV metni. ``None`` boş hücredir (değer yok)."""
    names = [name for name, _ in columns]
    series = [list(values) for _, values in columns]
    if not all(COLUMN_NAME.match(n) for n in names):
        raise ValueError(f'invalid column name in {names}')
    if len({len(s) for s in series}) != 1:
        raise ValueError(f'columns of different length: {names}')
    out = io.StringIO()
    writer = csv.writer(out, delimiter=delimiter, lineterminator='\n')
    writer.writerow(names)
    writer.writerows([[_cell(v) for v in row] for row in zip(*series)])
    return out.getvalue()


def _cell(value):
    if value is None:
        return ''
    if isinstance(value, (int, np.integer)) and not isinstance(value, bool):
        return str(int(value))
    if isinstance(value, (float, np.floating)):
        return exact_number(value)
    return csv_text(value)


def _x_cad_mm(model, z):
    """CAD ekseni [mm]; çerçeve ispatsızsa sütun boş kalır."""
    if model.frame != 'cad':
        return [None] * len(z)
    return [units.m_to_mm(v + model.z_offset_m) for v in z]


def wall_columns(model):
    """FEA'nın kullandığı cidar: istasyon başına iç/dış nokta."""
    surf = model.surface_nodes()
    a, b = model.nodes_zr_m[surf[INNER]], model.nodes_zr_m[surf[OUTER]]
    return [('station', range(1, len(a) + 1)),
            ('z_inner_hrma_m', a[:, 0]), ('x_inner_cad_mm', _x_cad_mm(model, a[:, 0])),
            ('r_inner_m', a[:, 1]),
            ('z_outer_hrma_m', b[:, 0]), ('x_outer_cad_mm', _x_cad_mm(model, b[:, 0])),
            ('r_outer_m', b[:, 1])]


def face_load_columns(model):
    """Destedeki yüz yükleri (basınç ya da film), yüz orta noktasıyla."""
    rows = model.pressures or model.films
    mid = np.array([model.nodes_zr_m[list(model.face_nodes(row[0], row[1]))].mean(axis=0)
                    for row in rows])
    head = [('element', [r[0] + 1 for r in rows]), ('face', [r[1] for r in rows]),
            ('z_mid_hrma_m', mid[:, 0]), ('x_mid_cad_mm', _x_cad_mm(model, mid[:, 0])),
            ('r_mid_m', mid[:, 1])]
    if model.pressures:
        return head + [('p_Pa', [r[2] for r in rows])]
    return head + [('T_gas_K', [r[2] for r in rows]), ('h_W_m2K', [r[3] for r in rows])]


def nodal_columns(model, fields):
    """Düğüm sonuç tablosu: ``fields`` = ``[(birimli ad, dizi), ...]``."""
    zr = model.nodes_zr_m
    return [('node', range(1, len(zr) + 1)), ('z_hrma_m', zr[:, 0]),
            ('x_cad_mm', _x_cad_mm(model, zr[:, 0])), ('r_m', zr[:, 1])] + list(fields)
