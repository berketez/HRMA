"""Doğrulama vakalarının ortak çözüm adımı (V308 FEA3D-F2A).

Tek yol: ``solve3d.solve_static`` (varsayılan ``method='auto'`` kuralı) →
``recover_stresses`` iki kez (SPR birincil, hacim ağırlıklı ortalama bilgi).
Gauss ve düğüm von Mises AYRI alanlarda raporlanır (§27-9).
"""

from __future__ import annotations

import time

import numpy as np

from hrma.fea3d import solve3d
from hrma.fea3d.elements_tet10 import elasticity_matrix
from hrma.fea3d.recovery3d import recover_stresses

__all__ = ['solve_and_recover', 'raw_peaks']


def solve_and_recover(model, E, nu):
    """(StaticResult3D, SPR alanı, ortalama alanı, süre sözlüğü)."""
    t0 = time.perf_counter()
    r = solve3d.solve_static(model)
    t1 = time.perf_counter()
    _, idx = model.element_materials()
    D = elasticity_matrix(E, nu)[None]
    spr = recover_stresses(model.nodes, model.elements, r.displacement, D, idx,
                           method='spr')
    avg = recover_stresses(model.nodes, model.elements, r.displacement, D, idx,
                           method='average')
    t2 = time.perf_counter()
    return r, spr, avg, {'solve_wall_s': t1 - t0, 'recovery_wall_s': t2 - t1}


def raw_peaks(model, spr):
    """Ham tepe vM: düğüm (SPR) ve Gauss ayrı; değer + konum (bilgi)."""
    k = int(np.argmax(spr.von_mises_nodal))
    e, g = np.unravel_index(int(np.argmax(spr.von_mises_gauss)),
                            spr.von_mises_gauss.shape)
    return {
        'raw_peak_vm_nodal_Pa': float(spr.von_mises_nodal[k]),
        'raw_peak_vm_nodal_xyz': [float(v) for v in model.nodes[k]],
        'raw_peak_vm_gauss_Pa': float(spr.von_mises_gauss[e, g]),
        'raw_peak_vm_gauss_xyz': [float(v) for v in spr.gauss_xyz[e, g]],
    }
