"""Modal doğrulama vakaları M1–M7 (V35; bantlar ölçmeden ÖNCE
``docs/scofield/raw/OH/V35/fea3d-modal/OLCUT.md`` §M'ye yazıldı).

Test ve ölçüm betiği aynı tanımı buradan okur. Birimler SI.
"""

from __future__ import annotations

import math

import numpy as np

from hrma.fea3d.assembly3d import pressure_load
from hrma.fea3d.mesh_primitives import Tet10Mesh, structured_box
from hrma.fea3d.model import (DisplacementBC, Group, Material3D, Model3D,
                              ModelInputs, ModelMeta, NodalForceLoad,
                              PressureLoad, Step)

__all__ = ['E', 'NU', 'RHO', 'SOURCE', 'box_model', 'p_wave_column_model',
           'COLUMN', 'BEAM', 'beam_model', 'PLATE', 'hard_ss_plate_model',
           'fv52_model', 'FV52_REF_HZ', 'FV52_REF_ABAQUS_HZ', 'FV32',
           'FV32_REF_HZ', 'fv32_model', 'STRIP', 'strip_model',
           'strip_wave_number']

GENERATOR_FV32 = 'hrma.fea3d.benchmarks.modal_cases.fv32_model'
#: Doğrulama girdisi (NAFEMS FV serisinin çeliği; ürün malzemesi değil).
E = 200.0e9
NU = 0.3
RHO = 8000.0
SOURCE = 'NAFEMS FV malzemesi (ikincil kaynak: Abaqus/Ansys/Altair kılavuzu)'

#: M1 P dalgası kolonu (L, b, h) [m].
COLUMN = (1.0, 0.2, 0.2)
#: M2/M3 kirişi (L, b (y), h (z)) [m].
BEAM = (1.0, 0.05, 0.08)
#: M4/M5 plaka (a, a, h) [m] — FV52 ölçüleri (Ansys VMC5).
PLATE = (10.0, 10.0, 1.0)
#: M7 şeridi (L, b, h) [m].
STRIP = (1.0, 0.05, 0.1)
#: FV52 hedefi, mod 4–10 [Hz] (Ansys VMC5, Altair OS-V 0455).
FV52_REF_HZ = (45.897, 109.44, 109.44, 167.89, 193.59, 206.19, 206.19)
#: FV52'nin Abaqus kılavuzundaki BAŞKA hedef kümesi [Hz].
FV52_REF_ABAQUS_HZ = (44.092, 106.66, 106.66, 156.23, 193.58, 200.13, 200.13)
#: FV32 (uzunluk, kök genişliği, uç genişliği, kalınlık) [m]; uzunluk ve
#: simetrik daralma okunan metinlerde yok — kaynak doğrulanmadı.
FV32 = (10.0, 5.0, 1.0, 0.05)
FV32_REF_HZ = (44.623, 130.03, 162.70, 246.05, 379.90, 391.44)


def box_model(mesh: Tet10Mesh, bcs, groups_extra=None, loads=(),
              rho=RHO, mpcs=()) -> Model3D:
    groups = {k: Group(*v) for k, v in mesh.groups.items()}
    groups.update(groups_extra or {})
    return Model3D(
        nodes=mesh.nodes, elements=mesh.elems, element_type='tet10',
        groups=groups,
        materials={'m': Material3D(E=E, nu=NU, rho=rho, source=SOURCE)},
        sections={'ALL': 'm'}, bcs=tuple(bcs), loads=tuple(loads),
        mpcs=tuple(mpcs),
        steps=(Step('statik', 'static', tuple(y.name for y in loads),
                    ('displacement',)),),
        meta=ModelMeta(None, None, None),
        inputs=ModelInputs(design_cycles=None),
        mesh_generator=mesh.generator, mesh_params=mesh.params)


def p_wave_column_model(n):
    """M1: yan yüzlerde normal yer değiştirme 0, x = 0'da u_x = 0."""
    m = structured_box(*COLUMN, *n)
    return box_model(m, (
        DisplacementBC('kok', 'N_X0', (0,)),
        DisplacementBC('y0', 'N_Y0', (1,)), DisplacementBC('y1', 'N_Y1', (1,)),
        DisplacementBC('z0', 'N_Z0', (2,)), DisplacementBC('z1', 'N_Z1', (2,))
    ))


def beam_model(n, clamped=True, end_tension=None, dead_load=False):
    """M2 (ankastre) / M3 (serbest) / M9 (uçta eksenel çekme [Pa]).

    ``dead_load``: aynı çekme tutarlı düğüm kuvveti (ölü yük) olarak verilir;
    ccx'te basınç takip eden yüktür, düğüm kuvveti değildir (EK 1, M9b)."""
    m = structured_box(*BEAM, *n)
    bcs = (DisplacementBC('kok', 'N_X0', (0, 1, 2)),) if clamped else ()
    if end_tension is None:
        return box_model(m, bcs)
    if not dead_load:
        return box_model(m, bcs, loads=(
            PressureLoad('cekme', 'X1', -float(end_tension)),))
    F = pressure_load(m.nodes, m.elems, m.groups['X1'][1],
                      -float(end_tension)).reshape(-1, 3)
    top = float(F[:, 0].sum())
    gruplar, yukler = {}, []
    degerler = np.round(F[:, 0] / top, 12)
    for i, v in enumerate(np.unique(degerler[np.abs(degerler) > 1e-9])):
        gruplar[f'N_YUK{i}'] = Group('node', np.flatnonzero(degerler == v))
        yukler.append(NodalForceLoad(f'cekme{i}', f'N_YUK{i}',
                                     (float(v) * top, 0.0, 0.0)))
    return box_model(m, bcs, gruplar, loads=yukler)


def hard_ss_plate_model(n):
    """M4: x yüzlerinde u_y = u_z = 0, y yüzlerinde u_x = u_z = 0."""
    m = structured_box(*PLATE, *n)
    return box_model(m, (
        DisplacementBC('x0', 'N_X0', (1, 2)),
        DisplacementBC('x1', 'N_X1', (1, 2)),
        DisplacementBC('y0', 'N_Y0', (0, 2)),
        DisplacementBC('y1', 'N_Y1', (0, 2))))


def fv52_model(n):
    """M5: yalnız alt yüzün dört kenar çizgisinde u_z = 0."""
    m = structured_box(*PLATE, *n)
    g = m.groups
    kenar = np.unique(np.concatenate([
        np.intersect1d(g['N_Z0'][1], g[ad][1])
        for ad in ('N_X0', 'N_X1', 'N_Y0', 'N_Y1')]))
    return box_model(m, (DisplacementBC('kenar', 'N_EDGE', (2,)),),
                     {'N_EDGE': Group('node', kenar)})


def fv32_model(n):
    """M6: konik membran, yarım kalınlık + orta düzlem simetrisi."""
    L, b0, b1, t = FV32
    m = structured_box(1.0, 1.0, 0.5 * t, *n)
    X = m.nodes.copy()
    s, v = X[:, 0].copy(), X[:, 1].copy()
    X[:, 0] = L * s
    X[:, 1] = (v - 0.5) * (b0 + (b1 - b0) * s)
    m = Tet10Mesh(nodes=X, elems=m.elems, groups=m.groups,
                  generator=GENERATOR_FV32,
                  params=dict(m.params, fv32=list(FV32)), info=m.info)
    return box_model(m, (DisplacementBC('kok', 'N_X0', (0, 1, 2)),
                         DisplacementBC('orta', 'N_Z0', (2,))))


def strip_model(n):
    """M7: düzlem şekil değiştirme şeridi, uçlarda u_y = u_z = 0."""
    m = structured_box(*STRIP, *n)
    return box_model(m, (
        DisplacementBC('x0', 'N_X0', (1, 2)),
        DisplacementBC('x1', 'N_X1', (1, 2)),
        DisplacementBC('y0', 'N_Y0', (1,)), DisplacementBC('y1', 'N_Y1', (1,))
    ))


def strip_wave_number(n):
    return n * math.pi / STRIP[0]
