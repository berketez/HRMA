# -*- coding: utf-8 -*-
"""VTK XML yapılandırılmamış ağ (``.vtu``), ASCII, float64 bit-aynı.

Kaynak: docs.vtk.org "VTK XML File Formats" (UnstructuredGrid); hücre tipi
VTK_QUAD = 9. Nokta (x = r, y = eksenel deste koordinatı, 0) [m].
"""
import numpy as np

from hrma.export.transfer.numfmt import exact_number
from hrma.export.transfer.tables import COLUMN_NAME

VTK_QUAD = 9


def write_vtu(model, point_data, cell_data=()):
    """``point_data`` / ``cell_data``: ``[(birimli ad, sayı dizisi), ...]``.

    Kısmen tanımsız alan NaN ile DOLDURULMAZ; çağıran maskeyi ayrı dizi
    olarak verir (B1 §2.5).
    """
    xy = model.deck_coords()
    pts = np.column_stack([xy, np.zeros(len(xy))])
    n, m = len(pts), len(model.deck_elems)
    out = ['<?xml version="1.0"?>',
           '<VTKFile type="UnstructuredGrid" version="0.1" byte_order="LittleEndian">',
           '<UnstructuredGrid>',
           f'<Piece NumberOfPoints="{n}" NumberOfCells="{m}">', '<PointData>']
    out += [_array(name, values, n) for name, values in point_data]
    out += ['</PointData>', '<CellData>']
    out += [_array(name, values, m) for name, values in cell_data]
    out += ['</CellData>', '<Points>',
            '<DataArray type="Float64" NumberOfComponents="3" format="ascii">',
            '\n'.join(' '.join(exact_number(v) for v in p) for p in pts),
            '</DataArray>', '</Points>', '<Cells>',
            '<DataArray type="Int64" Name="connectivity" format="ascii">',
            '\n'.join(' '.join(map(str, c)) for c in model.deck_elems.tolist()),
            '</DataArray>',
            '<DataArray type="Int64" Name="offsets" format="ascii">',
            ' '.join(str(4 * (k + 1)) for k in range(m)), '</DataArray>',
            '<DataArray type="UInt8" Name="types" format="ascii">',
            ' '.join([str(VTK_QUAD)] * m), '</DataArray>', '</Cells>',
            '</Piece>', '</UnstructuredGrid>', '</VTKFile>']
    return '\n'.join(out) + '\n'


def _array(name, values, length):
    if not COLUMN_NAME.match(name):
        raise ValueError(f'invalid array name: {name!r}')
    arr = np.asarray(values)
    if arr.shape != (length,) or not np.all(np.isfinite(arr.astype(float))):
        raise ValueError(f'{name}: expected {length} finite values')
    integer = arr.dtype.kind in 'iub'
    text = ' '.join(str(int(v)) if integer else exact_number(v) for v in arr)
    return (f'<DataArray type="{"Int64" if integer else "Float64"}" Name="{name}" '
            f'format="ascii">\n{text}\n</DataArray>')
