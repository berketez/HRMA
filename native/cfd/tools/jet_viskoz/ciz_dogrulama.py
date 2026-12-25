# -*- coding: utf-8 -*-
"""Doğrulama görüntüsü: Φ(M_c) (tabaka.py --sweep) ve düz kanal u⁺ (kanal.py).

    python ciz_dogrulama.py tarama.json kanal.json dogrulama.png
"""

from __future__ import annotations

import json
import pathlib
import sys

import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

INK, MUTED, GRID = '#0b0b0b', '#52514e', '#e1e0d9'
BLUE, ORANGE = '#1c5cab', '#eb6834'


def main(sweep, channel, dst):
    rows = json.loads(pathlib.Path(sweep).read_text(encoding='utf-8'))
    ch = json.loads(pathlib.Path(channel).read_text(encoding='utf-8'))
    plt.rcParams.update({'font.size': 9, 'text.color': INK, 'axes.edgecolor': MUTED,
                         'axes.labelcolor': MUTED, 'xtick.color': MUTED,
                         'ytick.color': MUTED})
    fig, (a, b) = plt.subplots(1, 2, figsize=(11.5, 4.4), constrained_layout=True)
    a.fill_between([1.0, 2.0], 0.10, 0.35, color='#cde2fb', lw=0,
                   label='K2/K3 bandı (Papamoschou–Roshko düzlüğü ± 0,10)')
    x = np.linspace(0.2, 2.0, 100)
    a.plot(x, 0.8 * np.exp(-3 * x * x) + 0.2, color=MUTED, ls='--', lw=1.2,
           label='Dimotakis 1991 eğrisi (kaynak doğrulanmadı)')
    for c5, color, name in ((0.0, ORANGE, 'SA'), (3.5, BLUE, 'SA-comp')):
        q = [r for r in rows if r['c5'] == c5]
        mc = np.array([r['mc'] for r in q])
        lo, hi = np.array([r['phi'] for r in q]).T
        mid = np.array([r['phi_mid'] for r in q])
        a.errorbar(mc, mid, yerr=[mid - lo, hi - mid], color=color, marker='o', ms=5,
                   lw=1.6, capsize=3, label=name)
    a.set(xlabel='taşınım Mach sayısı M_c', ylabel='Φ = δ_ω′ / δ_ω′ (sıkıştırılamaz deney)',
          ylim=(0, 1.25), xlim=(0.2, 2.1))
    a.set_title('Karışım tabakası büyümesi', loc='left', fontsize=10)
    y = np.logspace(np.log10(0.1), 3, 200)
    log = y >= 10
    b.plot(y[log], np.log(y[log]) / 0.41 + 5.0333908790505579, color=MUTED, ls='--', lw=1.2,
           label='log yasası (κ = 0,41, B = 5,033)')
    for m, color, name in (('sa', ORANGE, 'SA'), ('sst', BLUE, 'SST-2003m')):
        q = ch[m]['profile']
        b.plot(q['y_plus'], q['u_plus'], color=color, lw=1.6, label=name)
    b.axvspan(30, 200, color='#f1f0ea', zorder=0)
    b.text(33, 1.0, 'S6 aralığı', color=MUTED)
    b.set(xscale='log', xlabel='y⁺', ylabel='u⁺', xlim=(0.1, 1000), ylim=(0, 24))
    b.set_title('Düz kanal, Re_τ = 1000', loc='left', fontsize=10)
    for q in (a, b):
        q.grid(color=GRID, lw=0.6)
        q.set_axisbelow(True)
        q.spines[['top', 'right']].set_visible(False)
        q.legend(frameon=False, fontsize=8, loc='upper right' if q is a else 'upper left')
    fig.savefig(dst, dpi=140)


if __name__ == '__main__':
    main(*sys.argv[1:4])
