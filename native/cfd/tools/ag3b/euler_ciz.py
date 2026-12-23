# -*- coding: utf-8 -*-
"""``euler_demet.py`` çıktısının görüntüleri (pyvista, ekransız).

    python native/cfd/tools/ag3b/euler_ciz.py <çözüm dizini> <çıktı dizini> jet|demet3|demet5

Üç görüntü: (1) taban: levha ve dudak alnındaki basınç / ortam basıncı,
arkadan; (2) çıkıştan 1 D_e sonra Mach kesiti; (3) nozul ekseninden ve iki
nozulun ortasından geçen düzlemde Mach. Renk hücre değeridir (ara değer yok);
dilim, bakışımla N kez döndürülerek çizilir.
"""
from __future__ import annotations

import math
import pathlib
import sys

import numpy as np
import pyvista as pv

G = 1.2134176416309834
PA = 10287.47551708835
DE = 2 * 0.11522288604862412


def oku(dizin, ad):
    d = np.load(pathlib.Path(dizin) / f'{ad}.npz')
    out = []
    for i, n in enumerate(d['adlar']):
        X, U = d[f'X{i}'].astype(float), d[f'U{i}'].astype(float)
        p = (G - 1) * (U[4] - 0.5 * (U[1:4] ** 2).sum(0) / U[0])
        m = np.sqrt((U[1:4] ** 2).sum(0)) / U[0] / np.sqrt(G * p / U[0])
        out.append((str(n), X, p, m))
    return out


def yuz(X, i, deger, aci=0.0):
    c, s = math.cos(aci), math.sin(aci)
    P = X[i]
    y, z = c * P[..., 1] - s * P[..., 2], s * P[..., 1] + c * P[..., 2]
    g = pv.StructuredGrid(P[..., 0][:, :, None], y[:, :, None], z[:, :, None])
    g.cell_data['f'] = deger.ravel(order='F')
    return g


def ciz(parcalar, dosya, baslik, clim, bak, olcek, odak, cmap, boy=(1500, 1300)):
    p = pv.Plotter(off_screen=True, window_size=boy)
    p.set_background('white')
    for g in parcalar:
        p.add_mesh(g, scalars='f', cmap=cmap, clim=clim, lighting=False,
                   scalar_bar_args=dict(title=baslik, color='black', n_labels=5,
                                        vertical=True, position_x=0.88,
                                        position_y=0.2, height=0.6, width=0.06,
                                        title_font_size=26, label_font_size=22))
    p.view_vector(*bak)
    p.enable_parallel_projection()
    p.camera.focal_point = odak
    d = np.array(bak[0], float)
    p.camera.position = np.array(odak) + 20 * d
    p.camera.up = bak[1]
    p.camera.parallel_scale = olcek
    p.reset_camera_clipping_range()
    p.screenshot(str(dosya))
    p.close()
    print(dosya)


def main(dizin, cikti, ad):
    B = oku(dizin, ad)
    cikti = pathlib.Path(cikti)
    cikti.mkdir(parents=True, exist_ok=True)
    N = 1 if ad == 'jet' else int(ad[-1])
    acilar = [2 * math.pi * k / N for k in range(N)]
    xe = max(X[..., 0].max() for n, X, *_ in B if n.startswith('nozzle'))
    R = 0.0 if N == 1 else 0.75 * DE / math.sin(math.pi / N)
    # 1. taban: levha (yan blokların i = 0 yüzü) ve dudak alnı
    taban, d = [], []
    for n, X, p, _ in B:
        if n.startswith('side') and 'far' not in n and N > 1:
            taban += [yuz(X, 0, p[0] / PA, a) for a in acilar]
            d.append(p[0].ravel() / PA)
        if n.startswith(('down_ring', 'outer')):
            j = 2                                   # dudakta iki hücre
            taban += [yuz(X[:, :j + 1], 0, p[0, :j] / PA, a) for a in acilar]
            d.append(p[0, :j].ravel() / PA)
    d = np.concatenate(d)
    ciz(taban, cikti / f'{ad}_taban_basinci.png', 'p / p_ortam',
        (float(np.percentile(d, 1)), float(np.percentile(d, 99))),
        ((1, 0, 0), (0, 0, 1)), 1.4 * (R + 0.8 * DE), (xe, 0, -0.25 * DE),
         'viridis')
    # 2. enine kesit, çıkıştan 1 D_e sonra
    kesit = []
    for n, X, _, m in B:
        if n.startswith(('jet', 'down', 'outer')):
            x = X[..., 0].mean(axis=(1, 2)) - xe
            i = int(np.argmin(np.abs(x - DE)))
            r = np.hypot(X[i, ..., 1], X[i, ..., 2]).min(axis=1)
            j = max(2, int((r < R + 1.45 * DE).sum()))     # uzak halka kesilir
            kesit += [yuz(X[:, :j], i, m[min(i, m.shape[0] - 1), :j - 1], a)
                      for a in acilar]
    ciz(kesit, cikti / f'{ad}_mach_1De.png', 'Mach', (0, 6), ((1, 0, 0), (0, 0, 1)),
        1.4 * (R + 1.3 * DE), (xe + DE, 0, -0.25 * DE), 'inferno')
    # 3. boyuna düzlem: üst yarı nozul ekseninden, alt yarı iki nozul arasından
    parca = []
    for n, X, _, m in B:
        g = pv.StructuredGrid(*(np.asfortranarray(X[..., q]) for q in range(3)))
        g.cell_data['f'] = m.ravel(order='F')
        for k, (a, isaret) in enumerate(((1e-4, 1), (math.pi / max(N, 2) - 1e-3, -1))):
            nrm = (0, -math.sin(a), math.cos(a))
            s = g.slice(normal=nrm, origin=(0, 0, 0))
            if s.n_cells == 0:
                continue
            P = s.points.copy()
            r = P[:, 1] * math.cos(a) + P[:, 2] * math.sin(a)
            s.points = np.stack([P[:, 0], isaret * r, 0 * r], -1)
            s = s.clip('y' if isaret < 0 else '-y', origin=(0, 0, 0),
                       invert=True) if N > 1 or k == 0 else None
            if s is not None and s.n_cells:
                parca.append(s)
    ciz(parca, cikti / f'{ad}_mach_boyuna.png', 'Mach', (0, 6),
        ((0, 0, 1), (0, 1, 0)), 1.25 * (R + (1.2 if N > 1 else 2.0) * DE),
        (xe + 1.2 * DE, 0 if N > 1 else 0.6 * DE, 0), 'inferno', (1700, 1200))


if __name__ == '__main__':
    main(*sys.argv[1:4])
