# -*- coding: utf-8 -*-
"""jet.py çıktısı: viskozsuz (üst yarı) ⟷ viskoz + SA (alt yarı), tek figürde.

    python ciz.py <dizin> --altitude-km 0 --cells 16 --out jet_0km.png

Yalnız .npz'deki zaman ortalamalarını çizer; yumuşatma yok.
"""

from __future__ import annotations

import argparse
import json
import pathlib

import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap, LogNorm  # noqa: E402

from tabaka_olc import shear_layer  # noqa: E402

INK, MUTED, GRID = '#0b0b0b', '#52514e', '#e1e0d9'
MACH = LinearSegmentedColormap.from_list(
    'mach', ['#f4f8fd', '#cde2fb', '#86b6ef', '#3987e5', '#1c5cab', '#0d366b', '#061a36'])
HEAT = LinearSegmentedColormap.from_list(
    'isi', ['#fdf6f0', '#fbd5bd', '#f5a171', '#eb6834', '#b0410f', '#6e2405', '#331002'])
NAMES = {'euler': 'viskozsuz', 'sa': 'SA', 'sa_comp': 'SA-comp'}
COLORS = {'euler': '#52514e', 'sa': '#eb6834', 'sa_comp': '#1c5cab'}


def half(ax, d, value, sign, **kw):
    m = None
    z0 = float(d['Z1'][0, 0])
    for b in range(3):
        m = ax.pcolormesh((d[f'Z{b}'] - z0) / d['de'], sign * d[f'R{b}'] / d['de'],
                          value(d, b), rasterized=True, **kw)
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('dir', type=pathlib.Path)
    ap.add_argument('--altitude-km', required=True)
    ap.add_argument('--cells', type=int, required=True)
    ap.add_argument('--out', type=pathlib.Path, required=True)
    ap.add_argument('--rmax', type=float, default=1.6)
    a = ap.parse_args()
    runs = {}
    for m in NAMES:
        stem = a.dir / f'jet_{a.altitude_km}km_n{a.cells}_{m}'
        if stem.with_suffix('.npz').exists():
            runs[m] = (np.load(stem.with_suffix('.npz')),
                       json.loads(stem.with_suffix('.json').read_text(encoding='utf-8')))
    if 'euler' not in runs or 'sa_comp' not in runs:
        raise SystemExit(f'eksik koşu: {sorted(runs)}')
    e, v = runs['euler'][0], runs['sa_comp'][0]
    info = runs['sa_comp'][1]['inputs']
    zmax = info['jet_length_over_De']
    plt.rcParams.update({'font.size': 9, 'text.color': INK, 'axes.edgecolor': MUTED,
                         'axes.labelcolor': MUTED, 'xtick.color': MUTED,
                         'ytick.color': MUTED})
    # Renk çubukları ayrı sütunda: beş panelin z ekseni üst üste gelsin. Alan
    # panellerinin yüksekliği iki eksende aynı ölçeği (yaklaşık) verir.
    field = 9.4 * 2.0 * a.rmax / (zmax + 1.0)
    fig, grid = plt.subplots(5, 2, figsize=(11, 3 * field + 6.2), constrained_layout=True,
                             gridspec_kw={'height_ratios': [field] * 3 + [2.0, 2.0],
                                          'width_ratios': [1.0, 0.012]})
    ax, bar = grid[:, 0], grid[:, 1]
    for x in bar[3:]:
        x.axis('off')
    top = max(float(x['m1'][..., 4].max()) for x in (e, v))
    panels = [
        ('Mach', lambda d, b: d[f'm{b}'][..., 4], dict(cmap=MACH, vmin=0, vmax=top), 'M'),
        ('Statik sıcaklık (tek gaz modeli)',
         lambda d, b: d[f'm{b}'][..., 5] / float(d['Rs']),
         dict(cmap=HEAT, vmin=200, vmax=info['T0_K']), 'T [K]')]
    for x, c, (title, f, kw, unit) in zip(ax, bar, panels):
        half(x, e, f, 1.0, **kw)
        m = half(x, v, f, -1.0, **kw)
        fig.colorbar(m, cax=c, label=unit)
        x.set_title(f'{title}: üst yarı viskozsuz, alt yarı viskoz + SA-comp',
                    loc='left', fontsize=10)
    mu = max(float(v[f'm{b}'][..., 6].max()) for b in range(3))
    m = half(ax[2], v, lambda d, b: np.maximum(d[f'm{b}'][..., 6], 1e-12), -1.0,
             cmap=MACH, norm=LogNorm(mu * 1e-4, mu))
    half(ax[2], v, lambda d, b: np.maximum(d[f'm{b}'][..., 6], 1e-12), 1.0,
         cmap=MACH, norm=LogNorm(mu * 1e-4, mu))
    fig.colorbar(m, cax=bar[2], label='μ_t [Pa·s]')
    ax[2].set_title('Türbülanslı viskozite μ_t (SA-comp; iki yarı aynı çözüm)',
                    loc='left', fontsize=10)
    for x in ax[:3]:
        x.set(xlim=(-1.0, zmax), ylim=(-a.rmax, a.rmax), ylabel='r / D_e')
    for m, (d, _) in runs.items():
        ax[3].plot(d['axis_z'], d['axis_p'] / d['pa'], color=COLORS[m], lw=1.6,
                   label=NAMES[m])
        q = shear_layer(d)
        s = q[:, 0] < zmax
        ax[4].plot(q[s, 0], q[s, 1], color=COLORS[m], lw=1.6, label=NAMES[m])
    ax[3].axhline(1.0, color=GRID, lw=1, zorder=0)
    ax[3].set(yscale='log', ylabel='eksen p / p_a')
    ax[4].set(ylabel='δ_ω / D_e', xlabel='z / D_e (lüle çıkışından)', ylim=(0, None))
    for x in ax[3:]:
        x.set_xlim(-1.0, zmax)
        x.grid(color=GRID, lw=0.6)
        x.legend(frameon=False, ncol=3)
        x.spines[['top', 'right']].set_visible(False)
    fig.suptitle(f'HRMA sıvı örneği, {a.altitude_km} km: çıkış yarıçapında {a.cells} hücre, '
                 f'zaman ortalaması', x=0.01, ha='left', fontsize=12)
    fig.savefig(a.out, dpi=130)


if __name__ == '__main__':
    main()
