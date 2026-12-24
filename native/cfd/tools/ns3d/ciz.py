# -*- coding: utf-8 -*-
"""Duvar ısı akısı çizimi: 2B çözücü ⟷ 3B dilim ⟷ 3B sektör (ölçüm JSON'larından).

    python native/cfd/tools/ns3d/ciz.py kiyas.json sektor.json çıktı.png

Yalnız dosyadaki hesap sonuçlarını çizer; veri üretmez, düzeltmez.
"""

from __future__ import annotations

import json
import sys

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

RENK = ('#257de0', '#f47230', '#00b894')
YAZI, SOLUK, IZGARA = '#191919', '#666666', '#e6e6e6'


def ciz(kiyas, sektor, cikti):
    k, s = (json.load(open(q)) for q in (kiyas, sektor))
    e, z = k['egri'], s['egri']
    x = np.array(e['x_m']) * 1e3
    fig, (a, b) = plt.subplots(2, 1, figsize=(8.4, 6.2), sharex=True,
                               gridspec_kw=dict(height_ratios=[3, 1], hspace=0.08))
    seri = [('2B çözücü', x, e['q_2b'], '-'), ('3B dilim (aynı düğümler)', x, e['q_3b'], '--'),
            (f'3B sektör, 1/{s["N"]}', np.array(z['x_m']) * 1e3, z['q'], '-')]
    for (ad, xx, q, st), c in zip(seri, RENK):
        a.plot(xx, np.array(q) / 1e6, st, color=c, lw=2, label=ad)
    a.set_ylabel('Duvar ısı akısı [MW/m²]', color=YAZI)
    a.legend(frameon=False, labelcolor=YAZI, loc='upper right')
    a.set_title(f'Sıvı motor nozulu, türbülanslı (SA), duvar {k["T_duvar"]:.0f} K',
                loc='left', color=YAZI, fontsize=12)
    b.fill_between(x, 0, np.array(e['r_m']) * 1e3, color='#efefef', lw=0)
    b.plot(x, np.array(e['r_m']) * 1e3, color=SOLUK, lw=1.5)
    b.set_ylabel('r [mm]', color=YAZI)
    b.set_xlabel('x [mm] (0 = yakınsak kısmın başı)', color=YAZI)
    b.set_ylim(0, None)
    for q in (a, b):
        q.grid(True, color=IZGARA, lw=0.8)
        q.set_axisbelow(True)
        q.tick_params(colors=SOLUK)
        for t in ('top', 'right'):
            q.spines[t].set_visible(False)
        for t in ('left', 'bottom'):
            q.spines[t].set_color(IZGARA)
    a.set_ylim(0, None)
    fig.savefig(cikti, dpi=140, bbox_inches='tight', facecolor='white')


if __name__ == '__main__':
    ciz(*sys.argv[1:4])
