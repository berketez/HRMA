# -*- coding: utf-8 -*-
"""3B ağ görüntüleri (pyvista, ekransız): kesitler ve yüzeyler.

    python native/cfd/tools/ag3b/ciz.py <çıktı dizini> [ad ...]

Çizilen her çizgi ağın kendi düğüm çizgisidir; ara değer ya da süs yok.
"""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pyvista as pv  # noqa: E402

from hrma.cfd3d import mesh3d as m3  # noqa: E402
from hrma.cfd3d import nozzle_mesh as nm  # noqa: E402
from hrma.cfd3d import plume_mesh as pm  # noqa: E402
from hrma.cfd3d import port_mesh as po  # noqa: E402
from tests.cfd3d.ortak import KONTUR  # noqa: E402
from tests.cfd3d.test_jet_ve_port_agi import BOY, DAIRE, DUDAK, VAGON  # noqa: E402

RENK = ['#d9e4ee', '#c4d7e8', '#e8dcc8', '#d5e3d0', '#e6d2d6', '#dcd6ea',
        '#cfe0df', '#ece6cf']


def sheet(X):
    return pv.StructuredGrid(*(np.ascontiguousarray(X[..., d][:, :, None])
                               for d in range(3)))


def grup(name):
    """Blok adı → renk: aynı işlevli bloklar aynı renkte, komşular ayrı."""
    return RENK[sum(map(ord, name)) % len(RENK)]


def draw(sheets, out, view, zoom=1.0, focus=None, scale=None, size=(1500, 1500)):
    p = pv.Plotter(off_screen=True, window_size=size)
    p.set_background('white')
    for X, colour in sheets:
        p.add_mesh(sheet(X), color=colour, show_edges=True, edge_color='#30343a',
                   line_width=0.6, lighting=view == 'iso')
    if view == 'yz':
        p.view_vector((1, 0, 0), viewup=(0, 0, 1))
    elif view == 'xy':
        p.view_vector((0, 0, 1), viewup=(0, 1, 0))
    else:
        p.view_vector((1.0, 0.9, 0.7), viewup=(0, 0, 1))
    if view != 'iso':
        p.enable_parallel_projection()
    if focus is not None:
        p.camera.focal_point = focus
        d = np.array(p.camera.position) - np.array(p.camera.focal_point)
        p.camera.position = np.array(focus) + (d if view == 'iso' else
                                               np.linalg.norm(d) * np.array(
            (1, 0, 0) if view == 'yz' else (0, 0, 1)))
    if scale is not None:
        p.camera.parallel_scale = scale
    p.camera.zoom(zoom)
    p.screenshot(out)
    p.close()
    print(out)


def istasyon(M, i, sec=lambda n: True):
    """Blokların i istasyonundaki enine yüzeyi."""
    return [(b['nodes'][i], grup(b['name'].rsplit('_', 1)[-1] if 'o' in
                                 b['name'].split('_')[-1] else b['name']))
            for b in M['blocks'] if sec(b['name'])]


def boylam(M, sec=lambda n: True):
    """z = 0 düzleminin y > 0 yarısı: çekirdeğin ve O0 tipi blokların orta k'sı."""
    out = []
    for b in M['blocks']:
        X = b['nodes']
        k = (X.shape[2] - 1) // 2
        Y = X[:, :, k]
        if sec(b['name']) and np.abs(Y[..., 2]).max() < 1e-12 and Y[..., 1].max() > 0:
            keep = Y[0, :, 1] >= -1e-15
            out.append((Y[:, keep], grup(b['name'])))
    return out


def nozul(out):
    for k, kw in (('solid', {}), ('liquid', {'first_cell': 2e-4})):
        M = nm.nozzle_mesh(KONTUR[k], n_core=24, **kw)
        draw(istasyon(M, M['meta']['throat_index']), out / f'nozul_{k}_kesit.png', 'yz')
        L = KONTUR[k][-1, 0]
        draw(boylam(M), out / f'nozul_{k}_boylam.png', 'xy', size=(1800, 1000),
             zoom=1.3, focus=(L / 2, KONTUR[k][:, 1].max() / 2, 0))
        wall = [(m3.face_nodes(b, 'j+'), '#c4d7e8') for b in M['blocks']
                if b['name'] in ('nozzle_o1', 'nozzle_o2', 'nozzle_o3')]
        draw(wall + istasyon(M, -1), out / f'nozul_{k}_yuzey.png', 'iso',
             size=(1600, 1200))
    M = nm.nozzle_mesh(KONTUR['liquid'], n_core=24, sector=3)
    draw(istasyon(M, -1), out / 'sektor3_kesit.png', 'yz')


def jet(out):
    T = dict(lip_thickness=DUDAK['liquid'])
    M = pm.plume_mesh(KONTUR['liquid'], n_core=16, **T)
    m = M['meta']
    re_, t, xe = m['exit_diameter_m'] / 2, m['lip_thickness_m'], m['x_exit_m']
    draw(boylam(M), out / 'jet_boylam.png', 'xy', size=(2000, 1200),
         focus=(xe + 4.2 * 2 * re_, 3.0 * 2 * re_, 0), scale=3.6 * 2 * re_)
    draw(boylam(M), out / 'jet_dudak.png', 'xy', size=(1600, 1200),
         focus=(xe, re_ + t / 2, 0), scale=0.55 * re_)
    M = pm.plume_mesh(KONTUR['liquid'], n_core=16, first_cell=2e-4,
                      check=False, **T)
    draw(boylam(M), out / 'jet_dudak_sikistirilmis.png', 'xy', size=(1600, 1200),
         focus=(xe, re_ + t / 2, 0), scale=0.2 * re_)


def demet(out):
    for N in (2, 3, 4, 5, 6):
        M = pm.cluster_mesh(KONTUR['liquid'], N, jet_length=1.0, upstream=0.3,
                            lip_thickness=DUDAK['liquid'])
        r = M['meta']['ring_radius_m']
        S = istasyon(M, 0, lambda n: n.startswith(('jet', 'down')))
        draw(S, out / f'demet{N}_kesit.png', 'yz', focus=(0, 0, 0), scale=2.3 * r)
        draw(S, out / f'demet{N}_ic.png', 'yz', focus=(0, 0, 0), scale=0.75 * r)


def port(out):
    orta = dict(DAIRE, port_radius=0.5 * (DAIRE['port_radius']
                                          + DAIRE['ring_radius'] * 2 ** -0.5))
    for ad, d, n in (('daire4', DAIRE, 24), ('daire4_orta', orta, 24),
                     ('vagon6', VAGON, 16)):
        M = po.port_mesh(KONTUR['hybrid4'], d, n_core=n, **BOY)
        draw(istasyon(M, 0, lambda b: b.startswith('aft')),
             out / f'port_{ad}_kesit.png', 'yz')
        yuz = [(m3.face_nodes(b, 'j+'), '#c4d7e8') for b in M['blocks']
               if b['name'].startswith('port_') and 'core' not in b['name']]
        yuz += istasyon(M, 0, lambda b: b.startswith('aft') and 'disc' not in b)
        draw(yuz, out / f'port_{ad}_yuzey.png', 'iso', size=(1600, 1200))


if __name__ == '__main__':
    out = pathlib.Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    for f in sys.argv[2:] or ('nozul', 'jet', 'demet', 'port'):
        globals()[f](out)
