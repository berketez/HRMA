# -*- coding: utf-8 -*-
"""Çok portlu hibrit: portlar + art oda + nozul.

* ``layout='circular'``: tek halkada N dairesel port (HRMA'nın port düzeni:
  yanma sonunda birbirine ve cidara teğet). Port kesiti kelebek; art odada
  demetle aynı yonca kesiti (:func:`plume_mesh.cluster_section`): portun
  çevresinde halka, ortada uçurtma, cidara kadar ayrı bir dış halka.
* ``layout='wagon'``: göbek çevresinde N halka dilimi port, aralarında kaburga
  (vagon tekeri). Kesit kutupsaldır; göbek bölgesi kelebek dilimleriyle
  kapanır. ``centre_radius`` verilirse göbeğin ortasında dairesel bir port
  daha açılır.
* ``layout='single'``: yalnız merkezde dairesel port (aynı kutupsal kesit).

``sector=True``: çevrenin yalnız bir dilimi (2π/N) kurulur, yan yüzleri dönel
periyodiktir. Eş portların payı orada bakışımdan eşittir, hesaplanmaz.

``first_cell``: port yüzeyinde ve art oda cidarında duvara dik ilk hücre.
Nozulda kesitle birlikte ``r_w(x)/R_oda`` katına iner.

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
                          disc_spacing, graded, segment_nodes, smooth_layers,
                          size_field_nodes, wall_shift, weld)
from .nozzle_mesh import _log_sum_layers
from .plume_mesh import CLUSTER_LIMITS, TIGHT, _finish, _positive, cluster_section

INLET = ('port_inlet', 'inlet_total')
CENTRE_INLET = ('port_inlet_centre', 'inlet_total')
#: Tek portlu kesitte çevre dilimi sayısı (kelebek kesit için; bakışım tam).
SINGLE_WEDGES = 6
PORT_WALL = ('port_wall', 'slip_wall')
GRAIN_FACE = ('grain_face', 'slip_wall')
AFT_WALL = ('aft_wall', 'slip_wall')
NOZZLE_WALL = ('nozzle_wall', 'slip_wall')
OUTLET = ('outlet', 'outlet_pressure')
#: Eksen hücresi / port çevresindeki hücre (art oda ve nozul), üst sınır.
AXIAL_STRETCH = 2.0
#: Eksen hücresi / en ince enine hücre: sıkıştırmasız ağda en-boy eşiği 10,
#: sıkıştırılmışta 1000 (büyüme ve çarpıklığa pay bırakılır). Vagon tekerinde
#: port köşesinde iki enine hücre birden incedir; uzun çubuk hücrede kapanış
#: yuvarlaması boy/en ile büyür (1e-14 sınırı ~100'de aşılır): eksen hücresi
#: ilk hücrenin bu kadar katını geçmez.
AXIAL_OVER_FINE = {False: 7.0, True: 600.0}
AXIAL_OVER_ROD = 50.0
#: Vagon kesitinde açı adımını eşitlemek için eklenebilen hücre.
THETA_EXTRA = 3
#: Port duvarındaki hücre / çekirdek hücresi adayları.
RIM_RATIOS = (1.0, 0.85)


def _smallest_edge(P):
    return min(float(np.linalg.norm(np.diff(P, axis=a), axis=-1).min())
               for a in (0, 1))


def _disc2d(sec, r, d_wall, growth, centre, chosen=False):
    """Dairenin 2B blokları (kelebek, tam çevre) ve ışınsal hücre sayısı."""
    rw = np.array([r])
    nr, d0 = disc_spacing(sec, rw, d_wall, None, growth, chosen)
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
    # Sıkıştırmasız ağda port duvarındaki hücre bir ağ seçimidir: dar aralığa
    # oturmuyorsa birkaç boy denenir, kesit puanı en iyi olan alınır.
    best, last = None, None
    for ratio in (1.0,) if first_cell else RIM_RATIOS:
        d = first_cell or ratio * r_port * float(np.mean(sec['gap']))
        port, d_rim = _disc2d(sec, r_port, d, growth, (ring_radius, 0.0),
                              first_cell is None)
        try:
            fill, info = cluster_section(
                int(n_port), ring_radius, sec, [r_port], d_rim, r_wall, growth,
                d_far=first_cell, open_far=False, axial=None if first_cell else
                0.7 * AXIAL_STRETCH * QUARTER * r_port / n_core)
        except MeshError as e:
            if e.code not in ('cluster_too_coarse', 'bad_spacing'):
                raise
            last = e
            continue
        if best is None or info['section_score'] < best[0]:
            best = info['section_score'], port, fill
        if best[0] <= TIGHT:
            break
    if best is None:
        raise MeshError('ports_too_coarse', 'art oda kesiti kurulamadı; '
                        'n_core artırın') from last
    _, port, fill = best
    return port, fill, {'wall': ('far',)}


def _geometric(L, d, growth):
    """0 … L: ilk hücre d, tek geometrik, komşu oranı ≤ growth."""
    n = max(2, int(math.ceil(math.log1p((growth - 1.0) * L / d)
                             / math.log(growth) - 1e-9)))
    return _log_sum_layers(np.full((1, n), math.log(d)), np.arange(float(n)),
                           np.array([L]))[0][0]


def wagon_section(n_port, r_hub, r_port, web, r_wall, n_core, *,
                  core_fraction=CORE_FRACTION, growth=GROWTH_TARGET,
                  first_cell=None, centre_radius=None, slices=True):
    """Vagon tekeri kesiti, bir dilim: (port blokları, dolgu blokları).

    Dilim kaburga ortasından başlar. ``web``: kaburganın göbekteki
    (r_hub) kalınlığı [m]; port yan yüzleri eksenden geçen ışınlardır.
    ``first_cell``: göbek, port dışı ve oda cidarında ışınsal ilk hücre; yan
    yüzlerde r_port'taki kiriş (içeride r ile orantılı küçülür).
    ``centre_radius``: göbekteki merkez portu; ``slices=False``: dilim yok.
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
    if first_cell is None:
        # Kaburga ile boşluğun açı adımları buluşsun: birkaç hücre fazlası
        # denenir, oranı 1'e en yakın olan alınır.
        def adim(m):
            k = min(m - 1, max(1, int(round(m * beta / half))))
            return abs(math.log(beta / k * (m - k) / (half - beta))), m, k
        _oran, n, nw = min(adim(m) for m in range(n, n + THETA_EXTRA + 1))
        theta = np.concatenate([np.linspace(0, beta, nw + 1),
                                np.linspace(beta, half, n - nw + 1)[1:]])
    else:
        _positive(first_cell=first_cell)
        dt = 2.0 * math.asin(min(1.0, 0.5 * first_cell / r_port))
        if dt >= 0.5 * min(beta, half - beta):
            raise MeshError('bad_first_cell', f'{first_cell:g} m: port yan '
                            'yüzünde en az iki hücre gerekir')
        rib, bay = (_geometric(v, dt, growth) for v in (beta, half - beta))
        theta = np.concatenate([beta - rib[::-1], beta + bay[1:]])
        theta[0], nw = 0.0, len(rib) - 1
        n = len(theta) - 1
    theta[-1] = half
    sec = disc_section(n, core_fraction, 2 * half, theta)
    # --- göbek: uçurtma + iki O; dışta tek kutupsal halka
    r_disc = r_hub if centre_radius is None else float(centre_radius)
    if not 0.0 < r_disc <= r_hub or (centre_radius is not None
                                     and r_disc >= r_hub):
        raise MeshError('ports_overlap', f'merkez portu {r_disc:g} m göbeğin '
                        f'({r_hub:g} m) içinde kalmalı')
    rw = np.array([r_disc])
    nr, d0 = disc_spacing(sec, rw, first_cell, None, growth)
    radii, _ = disc_radii(sec, rw, d0, nr)
    R = radii[0]
    a = np.stack([R * sec['cos'], R * sec['sin']], -1)
    a[0] = r_disc * sec['core'][n]
    m = np.array([[math.cos(2 * half), math.sin(2 * half)],
                  [math.sin(2 * half), -math.cos(2 * half)]])
    fill = {'hub': r_disc * sec['core'], 'hub_a': a,
            'hub_b': (a @ m)[:, ::-1]}
    h = float(d0[0])

    def radial(r0, r1, d):
        if first_cell is not None:             # iki uç da duvar
            m = best_count(np.array([[r1 - r0]]), np.array([[d]]),
                           np.array([[d]]), growth)
            return r0 + smooth_layers(m, np.array(r1 - r0), d, d)[0]
        cells = max(2, best_count(np.array([[r1 - r0]]), np.array([[d]]),
                                  np.array([[d]]), growth))
        e = min(d, (r1 - r0) / cells)
        return r0 + graded(cells, r1 - r0, e, e)[0]
    r0 = np.array([r_hub])
    if centre_radius is not None:
        r0 = radial(r_disc, r_hub, h)
        r0[0], r0[-1] = r_disc, r_hub
        h = float(r0[-1] - r0[-2])
    r1 = radial(r_hub, r_port, h)
    r2 = radial(r_port, r_wall, float(r1[-1] - r1[-2]))
    r1[0], r1[-1], r2[0], r2[-1] = r_hub, r_port, r_port, r_wall
    r = np.concatenate([r0[:-1], r1, r2[1:]])
    if not slices:                  # dilim yok: portun dışı tek halka
        r = radial(r_disc, r_wall, float(d0[0]))
        r[0], r[-1] = r_disc, r_wall
    phi = np.concatenate([theta, 2 * half - theta[-2::-1]])
    ring = np.stack([r[:, None] * np.cos(phi), r[:, None] * np.sin(phi)], -1)
    ring[0] = np.concatenate([a[-1], fill['hub_b'][-1][1:]])
    fill['ring'] = ring
    port, k = {}, len(r0) - 1
    if slices:
        port['port'] = ring[k:k + len(r1), nw:2 * n - nw + 1]
    if centre_radius is not None:
        port.update(hub=fill['hub'], hub_a=fill['hub_a'],
                    hub_b=fill['hub_b'])
    return port, fill, {'wall': ('ring',)}


def port_mesh(contour, layout, *, port_length, aft_length, n_core=24,
              growth=GROWTH_TARGET, growth_axial=GROWTH_AXIAL,
              core_fraction=CORE_FRACTION, wall_normal=WALL_NORMAL,
              first_cell=None, h_port=None, h_max=None, check=True, limits=None,
              sector=False, nozzle_stretch=1.0):
    """Portlar (x < 0), art oda (0 … aft_length) ve nozul (kontur) ağı.

    layout: ``{'kind': 'circular', 'n': N, 'port_radius': r, 'ring_radius': R}``
    ya da ``{'kind': 'wagon', 'n': N, 'hub_radius': a, 'port_radius': b,
    'web': t[, 'centre_radius': c]}`` ya da ``{'kind': 'single',
    'port_radius': b}``. ``sector``: tek dilim (modül künyesi).
    ``nozzle_stretch``: nozulda eksen hücresini büyüten çarpan. Oda yarıçapı konturun giriş yarıçapıdır. h_port: port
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
            scale = float(layout['port_radius'])
            port, fill, info = wagon_section(
                lay.pop('n'), lay.pop('hub_radius'), lay.pop('port_radius'),
                lay.pop('web'), r_wall, n_core, core_fraction=core_fraction,
                growth=growth, first_cell=first_cell,
                centre_radius=lay.pop('centre_radius', None))
        elif kind == 'single':
            # Aynı kutupsal kesit, dilimsiz: göbek ve port dışı yalnız ızgara
            # halkalarıdır (portun duvarı ile oda cidarı arası üçe bölünür).
            scale = float(lay.pop('port_radius'))
            lay.pop('n', None)
            layout = dict(layout, n=SINGLE_WEDGES)
            gap = (r_wall - scale) / 3.0
            if gap <= 0.0:
                raise MeshError('ports_overlap', 'port oda cidarına değiyor')
            port, fill, info = wagon_section(
                SINGLE_WEDGES, scale + gap, scale + 2.0 * gap,
                0.5 * (scale + gap), r_wall, n_core,
                core_fraction=core_fraction, growth=growth,
                first_cell=first_cell, centre_radius=scale, slices=False)
        else:
            raise MeshError('bad_ports', f'layout türü {kind!r}')
    except KeyError as e:
        raise MeshError('bad_ports', f'layout alanı eksik: {e}') from e
    if lay:
        raise MeshError('bad_ports', f'bilinmeyen layout alanı: {sorted(lay)}')
    N = int(layout['n'])
    h0 = QUARTER * scale / n_core
    if kind != 'circular':
        h0 = min(h0, 2 * math.pi * scale / (N * n_core))
    fine, fine_port = (min(_smallest_edge(P) for P in d.values())
                       for d in ({**fill, **port}, port))
    # En-boy eşiği 10; büyüme ve kesit çarpıklığına pay.
    slack = AXIAL_OVER_FINE[first_cell is not None]
    if kind == 'wagon' and first_cell is not None:
        slack = AXIAL_OVER_ROD * first_cell / fine
    ha = min(AXIAL_STRETCH * h0, slack * fine)
    h0 = min(h0, ha)
    # Kesit nozulda r_w/R ile küçülür; eksen hücresi de onunla küçülür.
    fit = nozzle_stretch * ha / r_wall
    it0 = int(np.argmin(contour[:, 1]))

    def size(x):
        r = fit * np.interp(x, contour[:, 0], contour[:, 1])
        # Kısa art odada eksen hücresi hedefe varamadan nozul başlar: boy
        # art odanın son hücresinden sürer, arayüzde sıçramaz.
        r = np.minimum(r, last_aft + (growth_axial - 1.0) * (x - contour[0, 0]))
        return r if h_max is None else np.minimum(r, h_max)
    hp = (max(h0, min(3.0 * h0, slack / 0.75 * fine_port)) if h_port is None
          else h_port)
    _positive(h_port=hp)
    x_port = -segment_nodes(port_length, h0, hp, growth_axial, max(hp, h0))[::-1]
    x_port[-1] = 0.0
    x_aft = segment_nodes(aft_length, h0, ha, growth_axial, ha)
    last_aft = float(x_aft[-1] - x_aft[-2] if len(x_aft) > 1 else ha)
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
        elif name not in ('core', 'hub'):
            side = dict(j_p=PORT_WALL)
        put(f'port_{name}', P, x_port, i_m=CENTRE_INLET
            if name.startswith('hub') else INLET, **side)
    down = dict(fill) if kind != 'circular' else dict(
        fill, **{f'disc_{k}': v for k, v in port.items()})
    for name, P in down.items():
        wall = name in info['wall']
        face = {} if name.startswith('disc_') or name in port \
            else dict(i_m=GRAIN_FACE)
        put(f'aft_{name}', P, x_aft, **face, **(dict(j_p=AFT_WALL) if wall else {}))
        put(f'noz_{name}', P, x_noz, rw / r_wall, shift, i_p=OUTLET,
            **(dict(j_p=NOZZLE_WALL) if wall else {}))
    blocks, tags = [], {}
    for m in range(1 if sector else N):
        for name, nodes in wedge:
            blocks.append(make_block(f'{name}_{m}', nodes if m == 0 else
                                     rotate_x(nodes, 360.0 * m / N)))
        tags.update({(f'{n}_{m}', f): t for (n, f), t in tags1.items()})
    moved = weld(blocks)
    mesh = assemble(blocks, tags, rotation_deg=360.0 / N if sector else None,
                    meta=dict(
        sector=N if sector else None,
        topology=f'ports-{kind}-{N}', layout=dict(layout),
        n_core=int(n_core), n_port_axial=len(x_port) - 1,
        n_aft=len(x_aft) - 1, n_axial=len(x_noz) - 1,
        port_length_m=float(port_length), aft_length_m=float(aft_length),
        x_throat_m=float(x_noz[it]), r_throat_m=float(rw[it]),
        first_cell_m=None if first_cell is None else float(first_cell),
        weld_shift_max_m=moved, wall_normal=float(wall_normal)))
    return _finish(mesh, check, first_cell, dict(CLUSTER_LIMITS, **(limits or {})))
