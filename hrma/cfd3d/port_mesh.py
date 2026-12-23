# -*- coding: utf-8 -*-
"""Çok portlu hibrit: portlar + art oda + nozul.

* ``layout='circular'``: tek halkada N dairesel port (HRMA'nın port düzeni:
  yanma sonunda birbirine ve cidara teğet). Port kesiti kelebek; art odada
  portun çevresinde merkezinden çıkan ışınlarla dışa/yana/içe blok, ortada
  dilim ışınını ortalayan uçurtma.
* ``layout='wagon'``: göbek çevresinde N halka dilimi port, aralarında kaburga
  (vagon tekeri). Kesit kutupsaldır; göbek bölgesi kelebek dilimleriyle
  kapanır.

Art oda kesiti nozulda ``r_w(x)/R_oda`` ile ölçeklenir: bütün bloklar çıkışa
kadar kesintisiz gider, portların izi (jet karışması) ızgarada kalır.
"""

from __future__ import annotations

import math

import numpy as np

from .mesh3d import MeshError, assemble, make_block, rotate_x
from .nozzle_mesh import (CORE_FRACTION, GROWTH_AXIAL, GROWTH_TARGET, QUARTER,
                          WALL_NORMAL, _bulged_x, _half_cells, _stack,
                          best_count, check_contour, disc_radii, disc_section,
                          disc_spacing, graded, segment_nodes,
                          size_field_nodes, wall_shift, weld)
from .plume_mesh import (CLUSTER_LIMITS, _coons, _finish, _layers, _positive,
                         best_layers)

INLET = ('port_inlet', 'inlet_total')
PORT_WALL = ('port_wall', 'slip_wall')
GRAIN_FACE = ('grain_face', 'slip_wall')
AFT_WALL = ('aft_wall', 'slip_wall')
NOZZLE_WALL = ('nozzle_wall', 'slip_wall')
OUTLET = ('outlet', 'outlet_pressure')
#: Eksen hücresi / port çevresindeki hücre (art oda ve nozul), üst sınır.
AXIAL_STRETCH = 2.0


def _smallest_edge(P):
    return min(float(np.linalg.norm(np.diff(P, axis=a), axis=-1).min())
               for a in (0, 1))


def _disc2d(sec, r, d_wall, growth, centre):
    """Dairenin 2B blokları (kelebek, tam çevre) ve ışınsal hücre sayısı."""
    rw = np.array([r])
    nr, d0 = disc_spacing(sec, rw, d_wall, None, growth)
    radii, _ = disc_radii(sec, rw, d0, nr)
    n = sec['n']
    k = np.arange(-n, n + 1)
    s = np.where(k < 0, -1.0, 1.0)
    a = np.abs(k)
    core = np.stack([r * sec['core'][a[:, None], a[None], 0] * s[:, None],
                     r * sec['core'][a[:, None], a[None], 1] * s[None]], -1)
    ring = np.stack([radii[0][:, a] * sec['cos'][a],
                     radii[0][:, a] * sec['sin'][a] * s], -1)
    ring[0] = core[-1]
    out = {'core': core}
    y, z = ring[..., 0], ring[..., 1]
    for q, (u, v) in enumerate(((y, z), (-z, y), (-y, -z), (z, -y))):
        out[f'o{q}'] = np.stack([u, v], -1)
    return {m: p + np.array(centre) for m, p in out.items()}, float(d0[0])


def circular_section(n_port, r_port, ring_radius, r_wall, n_core, *,
                     core_fraction=CORE_FRACTION, growth=GROWTH_TARGET,
                     first_cell=None):
    """N dairesel portlu art oda kesiti, bir dilim: (port blokları, dolgu)."""
    if (not isinstance(n_port, (int, np.integer)) or isinstance(n_port, bool)
            or not 3 <= n_port <= 8):
        raise MeshError('bad_ports', f'N = {n_port!r}; 3…8 desteklenir')
    _positive(r_port=r_port, ring_radius=ring_radius, r_wall=r_wall)
    half, n = math.pi / n_port, _half_cells(n_core)
    if (ring_radius * math.sin(half) <= r_port or ring_radius <= r_port
            or ring_radius + r_port >= r_wall):
        raise MeshError('ports_overlap',
                        f'port yarıçapı {r_port:g}, halka {ring_radius:g}, oda '
                        f'{r_wall:g} m: portlar birbirine, eksene ya da cidara '
                        'değiyor')
    sec = disc_section(n, core_fraction)
    port, d_rim = _disc2d(sec, r_port, first_cell, growth, (ring_radius, 0.0))
    total, step = 4 * n, 0.25 * math.pi / n
    # Q1: dilim ışını ile cidarın kesişimi; oraya giden ışın düğüme yuvarlanır.
    q1 = r_wall * np.array([math.cos(half), math.sin(half)])
    alpha = math.atan2(q1[1], q1[0] - ring_radius)
    k1 = int(round(alpha / step))
    foot = int(round((half + 0.5 * math.pi) / step))
    rim = np.stack([ring_radius + r_port * np.cos(np.arange(total + 1) * step),
                    r_port * np.sin(np.arange(total + 1) * step)], -1)
    best, chosen = None, None
    for n_in in range(2, min(total - k1 - 1, n + 2)):
        k3 = total - n_in
        tt = math.tan(n_in * step)
        r_p = tt * ring_radius / (math.tan(half) + tt)
        if ring_radius - r_p <= r_port:
            break
        psi = np.interp(np.arange(total + 1), [0, k1, k3, total],
                        [0.0, alpha, k3 * step, math.pi])
        s = np.empty(total + 1)
        o = psi[:k1 + 1]
        s[:k1 + 1] = (-ring_radius * np.cos(o)
                      + np.sqrt(r_wall ** 2 - (ring_radius * np.sin(o)) ** 2))
        s[k1:k3 + 1] = (ring_radius * math.sin(half)
                        / np.sin(psi[k1:k3 + 1] - half))
        s[k3 + 1:] = (ring_radius - r_p) / -np.cos(psi[k3 + 1:])
        end = np.stack([ring_radius + s * np.cos(psi), s * np.sin(psi)], -1)
        end[k1] = q1
        end[-1, 1] = 0.0
        bc = end[k3:][::-1]
        cs, sn = math.cos(2 * half), math.sin(2 * half)
        dc = np.stack([cs * bc[:, 0] + sn * bc[:, 1],
                       sn * bc[:, 0] - cs * bc[:, 1]], -1)
        f = (np.arange(n_in + 1.0) / n_in)[:, None]
        kite = _coons(f * bc[0], dc, f * dc[0], bc)
        gap = np.linalg.norm(kite[-1] - kite[-2], axis=-1)[::-1]
        L = np.linalg.norm(end - rim, axis=1)
        c = np.linalg.norm(np.diff(end, axis=0), axis=1)
        along = float(np.maximum(c[1:] / c[:-1], c[:-1] / c[1:]).max() - 1) / 0.5
        old = best
        best = best_layers(best, range(4, 3 * n + 4), L, d_rim, gap, k1, foot,
                           k3, rim, end, along, kite)
        if best is not old:
            chosen = end
    if best is None:
        raise MeshError('ports_too_coarse', 'art oda kesiti kurulamadı; '
                        'n_core artırın')
    _, k1, k3, m, end_gap, L, kite = best
    lay = _layers(m, L, d_rim, end_gap, k1, foot, k3, np.arange(total + 1))
    if lay is None:
        raise MeshError('ports_too_coarse', 'art oda katmanları kurulamadı')
    f, end = lay / L[:, None], chosen
    k = np.arange(-total, total + 1)
    sgn = np.where(k < 0, -1.0, 1.0)[:, None] * np.array([[0.0, 1.0]])
    sgn[:, 0] = 1.0
    a, b = rim[np.abs(k)] * sgn, end[np.abs(k)] * sgn
    P = (a[:, None] + f[np.abs(k)][..., None] * (b - a)[:, None]
         ).transpose(1, 0, 2)
    P[-1] = b
    c = total
    fill = {'ring_out': P[:, c - k1:c + k1 + 1],
            'ring_up': P[:, c + k1:c + k3 + 1], 'ring_dn': P[:, c - k3:c - k1 + 1],
            'ring_in': np.concatenate([P[:, c + k3:], P[:, 1:c - k3 + 1]], 1),
            'kite': kite}
    return port, fill, {'wall': ('ring_out',)}


def wagon_section(n_port, r_hub, r_port, web, r_wall, n_core, *,
                  core_fraction=CORE_FRACTION, growth=GROWTH_TARGET):
    """Vagon tekeri kesiti, bir dilim: (port blokları, dolgu blokları).

    Dilim kaburga ortasından başlar. ``web``: kaburganın göbekteki
    (r_hub) kalınlığı [m]; port yan yüzleri eksenden geçen ışınlardır.
    """
    if (not isinstance(n_port, (int, np.integer)) or isinstance(n_port, bool)
            or not 3 <= n_port <= 12):
        raise MeshError('bad_ports', f'N = {n_port!r}; 3…12 desteklenir')
    _positive(r_hub=r_hub, r_port=r_port, web=web, r_wall=r_wall)
    n = _half_cells(n_core)
    half = math.pi / n_port
    beta = 0.5 * web / r_hub                     # kaburganın yarı açısı
    if not (r_hub < r_port < r_wall) or beta >= 0.9 * half:
        raise MeshError('ports_overlap', f'göbek {r_hub:g} < port dışı '
                        f'{r_port:g} < oda {r_wall:g} m ve kaburga dilimden '
                        'dar olmalı')
    nw = min(n - 1, max(1, int(round(n * beta / half))))
    theta = np.concatenate([np.linspace(0, beta, nw + 1),
                            np.linspace(beta, half, n - nw + 1)[1:]])
    theta[-1] = half
    sec = disc_section(n, core_fraction, 2 * half, theta)
    # --- göbek: uçurtma + iki O; dışta tek kutupsal halka
    rw = np.array([r_hub])
    nr, d0 = disc_spacing(sec, rw, None, None, growth)
    radii, _ = disc_radii(sec, rw, d0, nr)
    R = radii[0]
    a = np.stack([R * sec['cos'], R * sec['sin']], -1)
    a[0] = r_hub * sec['core'][n]
    m = np.array([[math.cos(2 * half), math.sin(2 * half)],
                  [math.sin(2 * half), -math.cos(2 * half)]])
    fill = {'hub': r_hub * sec['core'], 'hub_a': a, 'hub_b': (a @ m)[:, ::-1]}
    h = float(d0[0])

    def radial(r0, r1, d):
        cells = max(2, best_count(np.array([[r1 - r0]]), np.array([[d]]),
                                  np.array([[d]]), growth))
        e = min(d, (r1 - r0) / cells)
        return r0 + graded(cells, r1 - r0, e, e)[0]
    r1 = radial(r_hub, r_port, h)
    r2 = radial(r_port, r_wall, float(r1[-1] - r1[-2]))
    r1[0], r1[-1], r2[0], r2[-1] = r_hub, r_port, r_port, r_wall
    r = np.concatenate([r1, r2[1:]])
    phi = np.concatenate([theta, 2 * half - theta[-2::-1]])
    ring = np.stack([r[:, None] * np.cos(phi), r[:, None] * np.sin(phi)], -1)
    ring[0] = np.concatenate([a[-1], fill['hub_b'][-1][1:]])
    fill['ring'] = ring
    port = {'port': ring[:len(r1), nw:2 * n - nw + 1]}
    return port, fill, {'wall': ('ring',)}


def port_mesh(contour, layout, *, port_length, aft_length, n_core=24,
              growth=GROWTH_TARGET, growth_axial=GROWTH_AXIAL,
              core_fraction=CORE_FRACTION, wall_normal=WALL_NORMAL,
              first_cell=None, h_port=None, h_max=None, check=True, limits=None):
    """Portlar (x < 0), art oda (0 … aft_length) ve nozul (kontur) ağı.

    layout: ``{'kind': 'circular', 'n': N, 'port_radius': r, 'ring_radius': R}``
    ya da ``{'kind': 'wagon', 'n': N, 'hub_radius': a, 'port_radius': b,
    'web': t}``. Oda yarıçapı konturun giriş yarıçapıdır. h_port: port
    girişindeki eksen hücresi; None: art odadakinin en çok üç katı. h_max:
    nozulda eksen hücresi tavanı.
    """
    contour = check_contour(contour)
    _positive(port_length=port_length, aft_length=aft_length)
    _half_cells(n_core)
    r_wall = float(contour[0, 1])
    lay = dict(layout) if isinstance(layout, dict) else {}
    kind = lay.pop('kind', None)
    try:
        if kind == 'circular':
            port, fill, info = circular_section(
                lay.pop('n'), lay.pop('port_radius'), lay.pop('ring_radius'),
                r_wall, n_core, core_fraction=core_fraction, growth=growth,
                first_cell=first_cell)
            scale = float(layout['port_radius'])
        elif kind == 'wagon':
            if first_cell is not None:
                raise MeshError('unsupported', 'vagon tekerinde duvara '
                                'sıkıştırma yok')
            scale = float(layout['port_radius'])
            port, fill, info = wagon_section(
                lay.pop('n'), lay.pop('hub_radius'), lay.pop('port_radius'),
                lay.pop('web'), r_wall, n_core, core_fraction=core_fraction,
                growth=growth)
        else:
            raise MeshError('bad_ports', f'layout türü {kind!r}')
    except KeyError as e:
        raise MeshError('bad_ports', f'layout alanı eksik: {e}') from e
    if lay:
        raise MeshError('bad_ports', f'bilinmeyen layout alanı: {sorted(lay)}')
    N = int(layout['n'])
    h0 = QUARTER * scale / n_core
    if kind == 'wagon':
        h0 = min(h0, 2 * math.pi * scale / (N * n_core))
    fine, fine_port = (min(_smallest_edge(P) for P in d.values())
                       for d in ({**fill, **port}, port))
    # En-boy eşiği 10; büyüme ve kesit çarpıklığına pay.
    ha = min(AXIAL_STRETCH * h0, 6.0 * fine)
    h0 = min(h0, ha)
    # Kesit nozulda r_w/R ile küçülür; eksen hücresi de onunla küçülür.
    fit = ha / r_wall
    it0 = int(np.argmin(contour[:, 1]))

    def size(x):
        r = fit * np.interp(x, contour[:, 0], contour[:, 1])
        return r if h_max is None else np.minimum(r, h_max)
    hp = (max(h0, min(3.0 * h0, 8.0 * fine_port)) if h_port is None
          else h_port)
    _positive(h_port=hp)
    x_port = -segment_nodes(port_length, h0, hp, growth_axial, max(hp, h0))[::-1]
    x_port[-1] = 0.0
    x_aft = segment_nodes(aft_length, h0, ha, growth_axial, ha)
    parts = [size_field_nodes(a, b, size, growth_axial) for a, b in
             ((contour[0, 0], contour[it0, 0]), (contour[it0, 0], contour[-1, 0]))]
    it = len(parts[0]) - 1
    x_noz = np.concatenate([parts[0], parts[1][1:]])
    rw = np.interp(x_noz, contour[:, 0], contour[:, 1])
    x_noz = aft_length + (x_noz - x_noz[0])
    na = len(x_aft) - 1
    shift = wall_shift(np.concatenate([x_aft[:-1], x_noz]),
                       np.concatenate([np.full(na, r_wall), rw]), wall_normal,
                       fixed_to=na)
    shift = None if shift is None else shift[na:]
    wedge, tags1 = [], {}

    def put(name, section, x, ratio=None, sh=None, **faces):
        ratio = np.ones(len(x)) if ratio is None else ratio
        y = ratio[:, None, None] * section[..., 0]
        z = ratio[:, None, None] * section[..., 1]
        xx = _bulged_x(x, sh, ratio * r_wall, y, z)
        wedge.append((name, _stack(xx, y, z)))
        tags1.update({(name, f.replace('_m', '-').replace('_p', '+')): t
                      for f, t in faces.items()})
    for name, P in port.items():
        side = {}
        if name == 'port':
            side = dict(j_m=PORT_WALL, j_p=PORT_WALL, k_m=PORT_WALL,
                        k_p=PORT_WALL)
        elif name != 'core':
            side = dict(j_p=PORT_WALL)
        put(f'port_{name}', P, x_port, i_m=INLET, **side)
    down = dict(fill) if kind == 'wagon' else dict(
        fill, **{f'disc_{k}': v for k, v in port.items()})
    for name, P in down.items():
        wall = name in info['wall']
        face = {} if name.startswith('disc_') else dict(i_m=GRAIN_FACE)
        put(f'aft_{name}', P, x_aft, **face, **(dict(j_p=AFT_WALL) if wall else {}))
        put(f'noz_{name}', P, x_noz, rw / r_wall, shift, i_p=OUTLET,
            **(dict(j_p=NOZZLE_WALL) if wall else {}))
    blocks, tags = [], {}
    for m in range(N):
        for name, nodes in wedge:
            blocks.append(make_block(f'{name}_{m}', nodes if m == 0 else
                                     rotate_x(nodes, 360.0 * m / N)))
        tags.update({(f'{n}_{m}', f): t for (n, f), t in tags1.items()})
    moved = weld(blocks)
    mesh = assemble(blocks, tags, meta=dict(
        topology=f'ports-{kind}-{N}', layout=dict(layout),
        n_core=int(n_core), n_port_axial=len(x_port) - 1,
        n_aft=len(x_aft) - 1, n_axial=len(x_noz) - 1,
        port_length_m=float(port_length), aft_length_m=float(aft_length),
        x_throat_m=float(x_noz[it]), r_throat_m=float(rw[it]),
        weld_shift_max_m=moved, wall_normal=float(wall_normal)))
    return _finish(mesh, check, first_cell, dict(CLUSTER_LIMITS, **(limits or {})))
