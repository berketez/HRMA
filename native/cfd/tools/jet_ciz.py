# -*- coding: utf-8 -*-
"""jet_sivi_*.json çıktısının görüntüsü (yalnız dosyadaki veriden).

    python native/cfd/tools/jet_ciz.py cikti/jet_sivi_0km.json cikti/jet_sivi_0km.png

Üç alan paneli (ortalama Mach, anlık Mach, anlık sıcaklık) ve eksen basıncı.
Alt yarı üst yarının aynasıdır (çözüm eksenel simetrik); yeni bilgi taşımaz.
"""

from __future__ import annotations

import json
import pathlib
import sys

import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402

INK, MUTED, GRID = '#0b0b0b', '#52514e', '#e1e0d9'
#: Tek tonlu sıralı ölçekler (açık → koyu).
MACH = LinearSegmentedColormap.from_list(
    'mach', ['#f4f8fd', '#cde2fb', '#86b6ef', '#3987e5', '#1c5cab', '#0d366b',
             '#061a36'])
HEAT = LinearSegmentedColormap.from_list(
    'isi', ['#fdf6f0', '#fbd5bd', '#f5a171', '#eb6834', '#b0410f', '#6e2405',
            '#331002'])


def field(ax, doc, tag, name, cmap, vmax, frame=None):
    de = doc['inputs']['D_exit_m']
    z0 = doc['blocks'][1][tag]['z_nodes_m'][0]
    mesh = None
    for b in doc['blocks']:
        q = b[tag]
        shape = (q['ni'] + 1, q['nj'] + 1)
        z = (np.reshape(q['z_nodes_m'], shape) - z0) / de
        r = np.reshape(q['r_nodes_m'], shape) / de
        v = np.reshape(q[name] if frame is None else q[name][frame],
                       (q['ni'], q['nj']))
        for s in (1.0, -1.0):
            mesh = ax.pcolormesh(z, s * r, v, cmap=cmap, vmin=0.0, vmax=vmax,
                                 rasterized=True)
    return mesh


def main(src, dst):
    doc = json.loads(pathlib.Path(src).read_text(encoding='utf-8'))
    k = doc['inputs']
    length = k['jet_length_over_De']
    # Dosya r ≤ r_maks'a kırpılıdır; ötesi çizilmez.
    half = min(max(doc['blocks'][2][t]['r_nodes_m'][-1] for t in ('mean', 'frames'))
               / k['D_exit_m'], 2.0)
    width = 12.0
    panel = (width - 1.8) * 2.0 * half / (length + 1.0) + 0.35
    plt.rcParams.update({'font.size': 9, 'text.color': INK, 'axes.edgecolor': MUTED,
                         'axes.labelcolor': MUTED, 'xtick.color': MUTED,
                         'ytick.color': MUTED})
    fig, axes = plt.subplots(4, 1, figsize=(width, 3 * panel + 2.8),
                             sharex=True, layout='constrained',
                             height_ratios=(panel, panel, panel, 2.2))
    frames = doc['method']['frame_times_s']
    mach_max = np.ceil(max(max(b['mean']['mach']) for b in doc['blocks']))
    heat_max = np.ceil(k['T0_K'] / 500.0) * 500.0
    panels = (('mean', 'mach', MACH, mach_max, None, 'Mach, zaman ortalaması '
               f"({doc['method']['average_window_s'] * 1e3:.1f} ms)"),
              ('frames', 'mach', MACH, mach_max, -1,
               f'Mach, anlık (t = {frames[-1] * 1e3:.2f} ms)'),
              ('frames', 'T_K', HEAT, heat_max, -1,
               'Sıcaklık [K], anlık (ortam sıcaklığı model değeridir)'))
    for ax, (tag, name, cmap, vmax, frame, title) in zip(axes, panels):
        m = field(ax, doc, tag, name, cmap, vmax, frame)
        ax.set(xlim=(-1.0, length), ylim=(-half, half), ylabel='r / D_e')
        ax.set_aspect('equal', adjustable='box')
        ax.set_title(title, loc='left', fontsize=10, color=INK)
        c = fig.colorbar(m, ax=ax, shrink=0.9, pad=0.01)
        c.outline.set_visible(False)
    ax = axes[-1]
    line = doc['axis_mean']
    ax.plot(line['z_over_De'], line['p_over_pa'], color='#2a78d6', lw=2)
    ax.axhline(1.0, color=MUTED, lw=1)
    ax.grid(color=GRID, lw=0.8)
    ax.set_axisbelow(True)
    for s in ('top', 'right'):
        ax.spines[s].set_visible(False)
    ax.set(xlabel='z / D_e (lüle çıkışından)', ylabel='p / p_ortam')
    ax.set_title('Eksen basıncı, zaman ortalaması', loc='left', fontsize=10,
                 color=INK)
    fig.suptitle(
        f"HRMA sıvı örneği, {k['altitude_km']:g} km: p_e/p_a = "
        f"{k['exit_pressure_1d_Pa'] / k['p_ambient_Pa']:.2f}, çıkış yarıçapında "
        f"{k['cells_per_exit_radius']} hücre. Euler; karışım, ard yanma, ışınım yok.",
        x=0.01, ha='left', fontsize=11, color=INK)
    # Eksen grafiği alan panelleriyle aynı z ölçeğine hizalanır.
    fig.canvas.draw()
    fig.set_layout_engine('none')
    ref, box = axes[0].get_position(), axes[-1].get_position()
    axes[-1].set_position([ref.x0, box.y0, ref.width, box.height])
    fig.savefig(dst, dpi=130, facecolor='#fcfcfb')


if __name__ == '__main__':
    main(*sys.argv[1:3])
