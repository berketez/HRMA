# native/liquid/tools/plot_tank.py — engine_tanks.py çıktısından kareler ve seriler
"""python plot_tank.py <çıktı dizini>  → her <tank>_<iş>.npz için bir PNG

Bütün çizilen değerler .npz dosyalarındaki çözücü çıktısıdır.

Boşalma karelerinde çöküntünün önce HALKA olması (eksende küçük tümsek)
çizim ya da eksen hatası değildir: yüzeyde eksen üstü durgun noktadır, yüzey
hızı r > 0'da en büyüktür ve Bernoulli orada en çok çöker.
"""

from __future__ import annotations

import json
import pathlib
import sys

import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402

BLUE, ORANGE, INK, MUTED, GRID, BASE = ('#257de0', '#f47230', '#191919', '#666666',
                                        '#e7e7e7', '#c2c2c2')
LIQUID = LinearSegmentedColormap.from_list('liquid', ['#f4f6f8', '#6aabf1'])
SOLID = '#c9ccd1'

plt.rcParams.update({'font.size': 9, 'font.family': 'DejaVu Sans',
                     'axes.edgecolor': BASE, 'axes.labelcolor': MUTED,
                     'xtick.color': MUTED, 'ytick.color': MUTED,
                     'axes.titlesize': 9, 'axes.titlecolor': INK, 'text.color': INK,
                     'axes.spines.top': False, 'axes.spines.right': False,
                     'axes.grid': True, 'grid.color': GRID, 'grid.linewidth': 0.6,
                     'axes.axisbelow': True, 'figure.dpi': 130})


def field(ax, c, theta, dx, y0=0.0, mirror=False):
    c = np.where(theta > 0, c, np.nan)
    if mirror:
        c = np.concatenate([c[:, ::-1], c], 1)
        x0 = -theta.shape[1] * dx
    else:
        x0 = 0.0
    ny, nx = c.shape
    ext = [1e3 * x0, 1e3 * (x0 + nx * dx), -1e3 * y0, 1e3 * (ny * dx - y0)]
    ax.set_facecolor(SOLID)
    ax.imshow(c, origin='lower', extent=ext, cmap=LIQUID, vmin=0, vmax=1,
              interpolation='nearest', aspect='equal')
    xc = ext[0] + (np.arange(nx) + 0.5) * dx * 1e3
    yc = ext[2] + (np.arange(ny) + 0.5) * dx * 1e3
    ax.contour(xc, yc, np.nan_to_num(c, nan=0.0), levels=[0.5], colors=[INK],
               linewidths=0.9)
    ax.grid(False)
    for sp in ax.spines.values():
        sp.set_visible(False)
    ax.tick_params(length=2)
    ax.xaxis.set_major_locator(matplotlib.ticker.MaxNLocator(3, prune='both'))


def slosh(out, name):
    z = np.load(out / f'{name}.npz')
    res = json.loads((out / f'{name}.json').read_text(encoding='utf-8'))
    dx = float(z['spacing'][0])
    fig = plt.figure(figsize=(11, 6.8))
    gs = fig.add_gridspec(3, 6, height_ratios=[0.85, 1, 1], hspace=0.38, wspace=0.3)
    pick = np.arange(5, 11)  # uyarının sonu: en büyük dalga
    for q, i in enumerate(pick):
        ax = fig.add_subplot(gs[0, q])
        field(ax, z['fc'][i], z['theta'], dx)
        half = 0.5 * z['theta'].shape[1] * dx
        ax.set_ylim(1e3 * (float(z['level']) - 0.85 * half), None)
        ax.set_title(f't = {z["ft"][i]:.2f} s')
        if q:
            ax.set_yticklabels([])
        else:
            ax.set_ylabel('yükseklik [mm]')
    lev = float(z['level'])
    ax = fig.add_subplot(gs[1, :])
    ax.plot(z['t'], 1e3 * (z['right'] - lev), color=BLUE, lw=1.8, label='sağ duvar')
    ax.plot(z['t'], 1e3 * (z['left'] - lev), color=ORANGE, lw=1.8, label='sol duvar')
    ax.axhline(0, color=BASE, lw=0.8)
    ax.set_ylabel('dalga yüksekliği [mm]')
    ax.legend(frameon=False, ncol=2, loc='upper right')
    ax2 = fig.add_subplot(gs[2, :], sharex=ax)
    ax2.plot(z['ht'], z['fx'], color=BLUE, lw=1.8, label='sıvı CFD (3B)')
    ax2.plot(z['ht'], z['fx_model'], color=ORANGE, lw=1.4, ls='--',
             label='HRMA eşdeğer kütle modeli (doğrusal)')
    ax2.axhline(0, color=BASE, lw=0.8)
    ax2.set_ylabel('yanal kuvvet [N]')
    ax2.set_xlabel('süre [s]')
    ax2.legend(frameon=False, ncol=2, loc='upper right')
    fig.suptitle(f'{res["propellant"]} tankında yanal çalkantı, 1 g: f₁ = {res["f_cfd_hz"]:.3f} Hz (CFD), '
                 f'{res["f1_hrma_hz"]:.3f} Hz (HRMA)', x=0.01, ha='left', fontsize=11)
    fig.savefig(out / f'{name}.png', bbox_inches='tight')
    plt.close(fig)


def drain(out, name):
    z = np.load(out / f'{name}.npz')
    res = json.loads((out / f'{name}.json').read_text(encoding='utf-8'))
    dx, y0, hit = float(z['dx']), float(z['y0']), float(z['hit'])
    t = z['ft']
    fig = plt.figure(figsize=(11, 5.0))
    gs = fig.add_gridspec(2, 6, height_ratios=[1, 1.15], hspace=0.4, wspace=0.08)
    want = [0.0, 0.6 * hit, 0.9 * hit, hit - 0.03, hit, t[-1]]
    for q, tw in enumerate(want):
        i = int(np.argmin(np.abs(t - tw)))
        ax = fig.add_subplot(gs[0, q])
        field(ax, z['fc'][i], z['theta'], dx, y0, mirror=True)
        ax.set_title(f't = {t[i]:.2f} s')
        ax.set_ylim(None, 1.18e3 * res['start_level_m'])
        if q:
            ax.set_yticklabels([])
        else:
            ax.set_ylabel('yükseklik [mm]')
    rec = z['rec']
    ax = fig.add_subplot(gs[1, :])
    ax.plot(rec[:, 0], 1e3 * rec[:, 1], color=BLUE, lw=1.8, 
            label='r ≈ 0,6 R' if res['dome_height_m'] else 'duvar yakını')
    ax.plot(rec[:, 0], 1e3 * rec[:, 2], color=ORANGE, lw=1.8, label='eksen (çıkış üstü)')
    ax.axvline(hit, color=INK, lw=0.9, ls=':')
    ax.annotate(f'gaz emme {hit:.2f} s', (hit, ax.get_ylim()[1] * 0.93), xytext=(-6, 0),
                textcoords='offset points', ha='right')
    off = res.get('hrma_burnout_s', np.inf) - res['hrma_time_at_start_s']
    if 0.0 < off < rec[-1, 0]:
        ax.axvline(off, color=INK, lw=0.9, ls='--')
        ax.annotate(f'yanma sonu {off:.2f} s: tankta {res["hrma_liquid_at_burnout_kg"]:.1f} kg',
                    (off, 0.1 * ax.get_ylim()[1]), xytext=(6, 0), textcoords='offset points')
    ax.set_xlabel('süre [s] (t = 0: HRMA koşusunda '
                  f'{res["hrma_time_at_start_s"]:.2f} s)')
    ax.set_ylabel('sıvı yüksekliği [mm]')
    ax.legend(frameon=False, loc='upper right', bbox_to_anchor=(0.8, 1.0))
    fig.suptitle(f'{res["propellant"]} tankının boşalması ({"2:1 elips dip" if res["dome_height_m"] else "düz dip"}, '
                 f'{res["g_m_s2"] / 9.80665:.1f} g): '
                 f'gaz emme anında {res["residual_mass_kg"]:.2f} kg sıvı tankta kalıyor',
                 x=0.01, ha='left', fontsize=11)
    fig.savefig(out / f'{name}.png', bbox_inches='tight')
    plt.close(fig)


if __name__ == '__main__':
    d = pathlib.Path(sys.argv[1])
    for f in sorted(d.glob('*.npz')):
        (slosh if '_slosh' in f.stem else drain)(d, f.stem)
