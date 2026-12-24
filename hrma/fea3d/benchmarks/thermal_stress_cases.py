"""Isıl gerilme vakaları S1–S7 (V35; bantlar ölçmeden ÖNCE ``docs/scofield/
raw/OH/V35/fea3d-modal/OLCUT.md`` §S'ye yazıldı). Birimler SI."""

from __future__ import annotations

import math

import numpy as np

from hrma.fea3d.benchmarks.thermal_analytic import cylinder_two_temperatures
from hrma.fea3d.benchmarks.thermal_cases import KELVIN
from hrma.fea3d.constraints3d import coupling_equation
from hrma.fea3d.mesh_primitives import (MeshPrimitiveError, Tet10Mesh,
                                        structured_box,
                                        structured_cylinder_sector)
from hrma.fea3d.model import (DisplacementBC, Group, Material3D, Model3D,
                              ModelInputs, ModelMeta, Step, TemperatureBC,
                              TemperatureField)

__all__ = ['BOX', 'box_thermo_model', 'CYL_TS', 'cylinder_thermo_model',
           'cylinder_stress_components', 'LE11', 'LE11_REF_PA', 'LE11_LEVELS',
           'LE11_ACCEPT_LEVEL', 'le11_mesh', 'le11_model']

#: S1–S3 kutusu ve malzemesi.
BOX = {'size': (0.10, 0.06, 0.04), 'E': 200.0e9, 'nu': 0.3, 'alpha': 12.0e-6,
       'T_ref': 300.0}
#: S4/S5 silindiri.
CYL_TS = {'a': 0.05, 'b': 0.10, 'L': 0.05, 'E': 200.0e9, 'nu': 0.3,
          'alpha': 12.0e-6, 'k': 20.0, 'T_i': 600.0, 'T_o': 300.0,
          'T_ref': 300.0}
#: NAFEMS LE11 geometrisi (r, z) [m]: iç yüz küre r = 1 (0–45°), sonra
#: r = 1/√2 silindir; dış yüz küre R = 1,4, sonra (√(1,4² − ½), 1/√2) →
#: (1; 1/√2 + 0,69) koni, sonra r = 1 silindir, z = 1/√2 + 1,09'da biter.
#: İkincil kaynak: FeenoX ``examples/nafems-le11.geo`` (22 Ara 2026 okundu);
#: birincil NAFEMS TNSB'ye ulaşılamadı.
LE11 = {'r_i': 1.0, 'r_o': 1.4, 'taper': 0.69, 'top': 0.40, 'E': 210.0e9,
        'nu': 0.3, 'alpha': 2.3e-4}
#: σ_zz(A), A = (1; 0; 0) (Abaqus Benchmarks LE11; TNSB Rev. 3, 1990).
LE11_REF_PA = -105.0e6
#: (n_kalınlık, n_θ, (n_küre, n_koni, n_silindir)): ×1, ×1,5, ×2.
LE11_LEVELS = ((2, 6, (4, 4, 2)), (3, 9, (6, 6, 3)), (4, 12, (8, 8, 4)))
LE11_ACCEPT_LEVEL = LE11_LEVELS[-1]


def _model(mesh, mat, bcs, steps, temperature=None, mpcs=(), groups=None):
    g = {k: Group(*v) for k, v in mesh.groups.items()}
    g.update(groups or {})
    return Model3D(
        nodes=mesh.nodes, elements=mesh.elems, element_type='tet10', groups=g,
        materials={'m': mat}, sections={'ALL': 'm'}, bcs=tuple(bcs),
        mpcs=tuple(mpcs), temperature=temperature, steps=tuple(steps),
        meta=ModelMeta(None, None, None),
        inputs=ModelInputs(design_cycles=None),
        mesh_generator=mesh.generator, mesh_params=mesh.params)


_TS = Step('ts', 'thermo_static', (), ('displacement', 'stress'))


def box_thermo_model(n, temperature_of, constrained=False):
    """S1–S3. ``temperature_of(X)`` → (N,) [K]. Serbest cisim izostatik üç
    düğümle tutulur (3-2-1; tepki 0 olmalı); ``constrained``: altı yüzde
    normal yer değiştirme 0."""
    b = BOX
    m = structured_box(*b['size'], *n)
    mat = Material3D(E=b['E'], nu=b['nu'], alpha=b['alpha'],
                     source='V35 S1–S3 girdisi')
    T = TemperatureField(temperature_of(m.nodes), b['T_ref'])
    if constrained:
        bcs = [DisplacementBC(f'{e}{u}', f'N_{e}{u}', (d,))
               for d, e in enumerate('XYZ') for u in (0, 1)]
        return _model(m, mat, bcs, (_TS,), T)

    def dugum(p):
        return np.array([int(np.argmin(np.linalg.norm(m.nodes - p, axis=1)))])
    lx, ly, _ = b['size']
    g = {'P0': Group('node', dugum((0, 0, 0))),
         'PX': Group('node', dugum((lx, 0, 0))),
         'PY': Group('node', dugum((0, ly, 0)))}
    bcs = (DisplacementBC('p0', 'P0', (0, 1, 2)),
           DisplacementBC('px', 'PX', (1, 2)), DisplacementBC('py', 'PY', (2,)))
    return _model(m, mat, bcs, (_TS,), T, groups=g)


def cylinder_thermo_model(n, end='plane_strain', chain=False):
    """S4 (``plane_strain``) / S5 (``free``: z = L yüzü ortak u_z).

    ``chain=False``: düğüm sıcaklığı analitik logaritmik profil (model alanı);
    ``chain=True``: model önce ısıl adım, sonra termostatik adım taşır."""
    c = CYL_TS
    m = structured_cylinder_sector(c['a'], c['b'], c['L'], *n)
    mat = Material3D(E=c['E'], nu=c['nu'], alpha=c['alpha'],
                     conductivity=c['k'], source='V35 S4 girdisi')
    bcs = [DisplacementBC('sa', 'N_SYM_A', (1,)),
           DisplacementBC('sb', 'N_SYM_B', (0,)),
           DisplacementBC('z0', 'N_Z0', (2,))]
    mpcs = []
    if end == 'plane_strain':
        bcs.append(DisplacementBC('zl', 'N_ZL', (2,)))
    elif end == 'free':
        ids = m.groups['N_ZL'][1]
        mpcs.append(coupling_equation('uc', int(ids[0]), ids[1:], (2,)))
    else:
        raise ValueError(end)
    if chain:
        bcs += [TemperatureBC('Ti', 'N_INNER', c['T_i']),
                TemperatureBC('To', 'N_OUTER', c['T_o'])]
        return _model(m, mat, bcs, (Step('isil', 'thermal', (),
                                         ('temperature',)), _TS), mpcs=mpcs)
    r = np.hypot(m.nodes[:, 0], m.nodes[:, 1])
    T = cylinder_two_temperatures(r, c['a'], c['b'], c['T_i'], c['T_o'])
    return _model(m, mat, bcs, (_TS,), TemperatureField(T, c['T_ref']),
                  mpcs=mpcs)


def cylinder_stress_components(nodes, S):
    """Düğüm gerilmesi (N, 6) → (r, σ_r, σ_θ, σ_z)."""
    r = np.hypot(nodes[:, 0], nodes[:, 1])
    c, s = nodes[:, 0] / r, nodes[:, 1] / r
    xx, yy, zz, xy = S[:, 0], S[:, 1], S[:, 2], S[:, 3]
    return (r, xx * c * c + yy * s * s + 2 * xy * s * c,
            xx * s * s + yy * c * c - 2 * xy * s * c, zz)


def le11_mesh(n_s, n_theta, n_t) -> Tet10Mesh:
    """LE11 çeyreği: tek yapısal blok, meridyen eşlemesi üç parçalı.

    Parametre (s, θ, t): s iç → dış yüz, t küre → koni → silindir; parça
    sınırları hücre sınırıdır (orta düğümler parça içinde kalır)."""
    p = LE11
    if len(n_t) != 3:
        raise MeshPrimitiveError('n_t üç parça sayısı olmalı')
    nt = int(sum(n_t))
    box = structured_box(1.0, 1.0, 1.0, n_s, n_theta, nt)
    I = np.rint(box.nodes * [2 * n_s, 2 * n_theta, 2 * nt]).astype(np.int64)
    s, th = I[:, 0] / (2.0 * n_s), 0.5 * math.pi * I[:, 1] / (2.0 * n_theta)
    k45 = p['r_i'] * math.sqrt(0.5)
    r_dis = math.sqrt(p['r_o'] ** 2 - k45 ** 2)
    fi_dis = math.asin(k45 / p['r_o'])
    z1 = k45 + p['taper']
    ic, dis = np.empty((len(s), 2)), np.empty((len(s), 2))
    bas = 0
    for parca, n in enumerate(n_t):
        sec = (I[:, 2] >= bas) & (I[:, 2] <= bas + 2 * n)
        v = (I[sec, 2] - bas) / (2.0 * n)
        if parca == 0:
            f, g = v * math.pi / 4, v * fi_dis
            ic[sec] = p['r_i'] * np.stack([np.cos(f), np.sin(f)], axis=1)
            dis[sec] = p['r_o'] * np.stack([np.cos(g), np.sin(g)], axis=1)
        elif parca == 1:
            z = k45 + v * p['taper']
            ic[sec] = np.stack([np.full_like(v, k45), z], axis=1)
            dis[sec] = np.stack([r_dis + v * (p['r_i'] - r_dis), z], axis=1)
        else:
            z = z1 + v * p['top']
            ic[sec] = np.stack([np.full_like(v, k45), z], axis=1)
            dis[sec] = np.stack([np.full_like(v, p['r_i']), z], axis=1)
        bas += 2 * n
    rz = (1 - s)[:, None] * ic + s[:, None] * dis
    x = np.where(I[:, 1] == 2 * n_theta, 0.0, rz[:, 0] * np.cos(th))
    y = np.where(I[:, 1] == 0, 0.0, rz[:, 0] * np.sin(th))
    ad = {'X0': 'INNER', 'X1': 'OUTER', 'Y0': 'SYM_A', 'Y1': 'SYM_B',
          'Z0': 'BOTTOM', 'Z1': 'TOP'}
    gr = {}
    for k, v in box.groups.items():
        gr['ALL' if k == 'ALL' else
           ('N_' + ad[k[2:]] if k.startswith('N_') else ad[k])] = v
    return Tet10Mesh(
        nodes=np.stack([x, y, rz[:, 1]], axis=1), elems=box.elems, groups=gr,
        generator='hrma.fea3d.benchmarks.thermal_stress_cases.le11_mesh',
        params={'n_s': n_s, 'n_theta': n_theta, 'n_t': list(n_t)},
        info=dict(box.info, grid_index=I))


def le11_model(level):
    """S6: T − T_ref = √(x² + y²) + z [°C]; u_n = 0: x = 0, y = 0, z = 0 ve
    üst yüz. Dönüş (model, A düğümü)."""
    p = LE11
    m = le11_mesh(*level)
    X = m.nodes
    T = TemperatureField(KELVIN + np.hypot(X[:, 0], X[:, 1]) + X[:, 2], KELVIN)
    mat = Material3D(E=p['E'], nu=p['nu'], alpha=p['alpha'],
                     source='NAFEMS LE11 (ikincil: Abaqus, FeenoX)')
    model = _model(m, mat, (
        DisplacementBC('y0', 'N_SYM_A', (1,)),
        DisplacementBC('x0', 'N_SYM_B', (0,)),
        DisplacementBC('z0', 'N_BOTTOM', (2,)),
        DisplacementBC('ust', 'N_TOP', (2,))), (_TS,), T)
    A = np.flatnonzero(np.all(m.info['grid_index'] == 0, axis=1))
    return model, int(A[0])
