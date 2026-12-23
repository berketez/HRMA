"""Isı iletimi vakaları T1–T9 (V35; bantlar ölçmeden ÖNCE ``docs/scofield/
raw/OH/V35/fea3d-modal/OLCUT.md`` §T'ye yazıldı). Birimler SI; NAFEMS
vakalarının °C hedefleri için ``KELVIN`` kaydırması yalnız mutlak düzeydir
(problem doğrusaldır, fark sıcaklığı değişmez).
"""

from __future__ import annotations

import math

import numpy as np

from hrma.fea3d.mesh_primitives import (structured_box,
                                        structured_cylinder_sector)
from hrma.fea3d.model import (FilmLoad, Group, HeatFluxLoad, Material3D,
                              Model3D, ModelInputs, ModelMeta, Step,
                              TemperatureBC)
from hrma.fea3d.thermal3d import HeatCapacity

__all__ = ['KELVIN', 'thermal_model', 'WALL', 'wall_model', 'CYL',
           'cylinder_film_model', 'cylinder_fixed_model', 'T4', 'T4_REF_C',
           't4_model', 'T3', 'T3_REF_C', 't3_model', 'COOL', 'cooling_model',
           'max_node_error']

#: 0 °C [K] (tanım gereği; SI).
KELVIN = 273.15

#: T2 duvarı: L [m], T_sol, T_sag [K], k₀ [W/(m·K)] (T_sol'da), β [1/K].
WALL = {'L': 0.05, 'b': 0.01, 'T0': 300.0, 'T1': 1000.0, 'k0': 40.0,
        'beta': 1.5e-3}
#: T3s/T8/T9 silindiri.
CYL = {'a': 0.05, 'b': 0.10, 'L': 0.05, 'k': 20.0, 'q': 2.0e5, 'h': 500.0,
       'T_inf': 300.0, 'T_i': 600.0, 'T_o': 300.0,
       'k_table': ((250.0, 15.0), (450.0, 20.0), (700.0, 30.0))}
#: NAFEMS T4 (Ansys VMC6) ve T3 (Abaqus Benchmarks T3); uzunluk 0,1 m T3'te
#: ikincil kaynak özetinden (Altair OS-V 0110 "0.1 m bar").
T4 = {'a': 0.6, 'b': 1.0, 'k': 52.0, 'h': 750.0, 'T1': 100.0, 'c': 0.2}
T4_REF_C = 18.3
T3 = {'L': 0.1, 'w': 0.01, 'k': 35.0, 'cp': 440.5, 'rho': 7200.0,
      'G': 100.0, 't': 32.0, 'x': 0.08}
T3_REF_C = 36.60
#: T6 levhası: Bi = h L / k = 1.
COOL = {'L': 0.02, 'w': 0.005, 'k': 20.0, 'h': 1000.0, 'rho': 8000.0,
        'cp': 500.0, 'T0': 900.0, 'T_inf': 300.0}


def thermal_model(mesh, k, bcs=(), loads=(), rho=None, extra_groups=None,
                  mpcs=()) -> Model3D:
    groups = {a: Group(*v) for a, v in mesh.groups.items()}
    groups.update(extra_groups or {})
    return Model3D(
        nodes=mesh.nodes, elements=mesh.elems, element_type='tet10',
        groups=groups,
        materials={'m': Material3D(E=200e9, nu=0.3, rho=rho, conductivity=k,
                                   source='V35 ısıl doğrulama girdisi')},
        sections={'ALL': 'm'}, bcs=tuple(bcs), loads=tuple(loads),
        mpcs=tuple(mpcs),
        steps=(Step('isil', 'thermal', tuple(y.name for y in loads),
                    ('temperature', 'heat_flux')),),
        meta=ModelMeta(None, None, None),
        inputs=ModelInputs(design_cycles=None),
        mesh_generator=mesh.generator, mesh_params=mesh.params)


def wall_model(n, beta=None):
    """T2: k(T) = k₀(1 + β(T − T₀)), iki satırlık (kesin doğrusal) tablo."""
    w = WALL
    beta = w['beta'] if beta is None else beta
    dT = w['T1'] - w['T0']
    k = w['k0'] if beta == 0.0 else ((w['T0'], w['k0']),
                                     (w['T1'], w['k0'] * (1 + beta * dT)))
    m = structured_box(w['L'], w['b'], w['b'], *n)
    return thermal_model(m, k, (TemperatureBC('sol', 'N_X0', w['T0']),
                                TemperatureBC('sag', 'N_X1', w['T1'])))


def _silindir(n):
    c = CYL
    return structured_cylinder_sector(c['a'], c['b'], c['L'], *n)


def cylinder_film_model(n):
    """T3s/T9: iç yüzde akı, dış yüzde taşınım (sabit k)."""
    c = CYL
    return thermal_model(_silindir(n), c['k'], loads=(
        HeatFluxLoad('ic_aki', 'INNER', c['q']),
        FilmLoad('dis_film', 'OUTER', c['h'], c['T_inf'])))


def cylinder_fixed_model(n, table=True):
    """T8: iki yüzde sıcaklık, k(T) tablosu."""
    c = CYL
    return thermal_model(_silindir(n), c['k_table'] if table else c['k'], (
        TemperatureBC('ic', 'N_INNER', c['T_i']),
        TemperatureBC('dis', 'N_OUTER', c['T_o'])))


def t4_model(n):
    """T4: y = 0'da 100 °C; x = a ve y = b'de taşınım (0 °C); x = 0 yalıtım."""
    c = T4
    m = structured_box(c['a'], c['b'], 0.05, *n)
    return thermal_model(m, c['k'], (
        TemperatureBC('alt', 'N_Y0', KELVIN + c['T1']),), (
        FilmLoad('sag', 'X1', c['h'], KELVIN),
        FilmLoad('ust', 'Y1', c['h'], KELVIN)))


def t3_model(n):
    """T3 modeli, özgül ısı ve zaman işlevi: (model, ısı sığası, işlevler)."""
    c = T3
    m = structured_box(c['L'], c['w'], c['w'], *n)
    model = thermal_model(m, c['k'], (
        TemperatureBC('A', 'N_X0', KELVIN),
        TemperatureBC('B', 'N_X1', KELVIN)), rho=c['rho'])
    hc = {'m': HeatCapacity(c['cp'], 'NAFEMS T3 (ikincil: Abaqus)')}
    return model, hc, {'B': lambda t: KELVIN + c['G'] * math.sin(
        math.pi * t / 40.0)}


def cooling_model(n):
    c = COOL
    m = structured_box(c['L'], c['w'], c['w'], *n)
    model = thermal_model(m, c['k'], loads=(
        FilmLoad('film', 'X1', c['h'], c['T_inf']),), rho=c['rho'])
    return model, {'m': HeatCapacity(c['cp'], 'V35 T6 girdisi')}


def max_node_error(T, T_exact):
    return float(np.max(np.abs(np.asarray(T) - np.asarray(T_exact))))
