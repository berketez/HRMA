"""Uygulama U1'in görüntüsü: hesaplanan alan (npz) → png. Veri üretmez.

Kullanım: python port_ciz.py <hibrit_port çıktı dizini> <png> [ad …]
İlk ad alanı çizilen koşudur; sağ altta bütün adların duvar ısısı karşılaştırılır.
"""

import json
import pathlib
import sys

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LinearSegmentedColormap

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import hibrit_port as hp  # noqa: E402

MURE, IKINCIL, ZEMIN = '#191919', '#666666', '#ffffff'
RENK = ('#257de0', '#f47230', '#00b894', '#6a4ce2')
ISI_RAMPASI = LinearSegmentedColormap.from_list('isi', ['#ffffff', '#fbd9c2', '#f47230', '#a8420f', '#4a1a04'])


def eksen(ax, baslik, x, y):
    ax.set_title(baslik, loc='left', fontsize=10, color=MURE)
    ax.set_xlabel(x, color=IKINCIL, fontsize=9)
    ax.set_ylabel(y, color=IKINCIL, fontsize=9)
    ax.tick_params(colors=IKINCIL, labelsize=8, length=0)
    for k in ('top', 'right'):
        ax.spines[k].set_visible(False)
    for k in ('left', 'bottom'):
        ax.spines[k].set_color('#cccccc')


def main():
    dizin, png, adlar = pathlib.Path(sys.argv[1]), sys.argv[2], sys.argv[3:]
    k = np.load(dizin / f'{adlar[0]}.npz')
    ozet = json.loads((dizin / f'{adlar[0]}.json').read_text(encoding='utf-8'))
    R = ozet['yaricap_m']
    z, y = 1e3 * k['zc'], 1e3 * (R - k['rc'])
    Z = k['Y'][..., 0] + k['Y'][..., 2] / (1 + hp.S)
    fig = plt.figure(figsize=(10.5, 7.4), facecolor=ZEMIN, constrained_layout=True)
    g = fig.add_gridspec(2, 2, height_ratios=[1.0, 1.05])
    ax = fig.add_subplot(g[0, :])
    renk = ax.pcolormesh(1e3 * k['Z'], 1e3 * (R - k['R']), k['T'], cmap=ISI_RAMPASI, shading='flat',
                         vmin=hp.T_E, vmax=k['T'].max())
    ax.contour(z, y, Z, levels=[hp.Z_ST], colors=[RENK[0]], linewidths=2)
    ax.contour(z, y, k['uz'] / k['uz'].max(axis=1, keepdims=True), levels=[0.5], colors=[MURE],
               linewidths=1, linestyles='--')
    ax.set_ylim(0, 3.0)
    ax.set_xlim(0, 1e3 * hp.BOY)
    eksen(ax, 'Sıcaklık alanı; mavi: alev (Z = Z_st), kesikli: u = 0,5 u_e. '
          f'Sınama gazı, R = {1e3 * R:.0f} mm, {ozet["nz"]}×{ozet["nr"]} hücre',
          'eksenel konum z (mm); akış →', 'duvardan uzaklık (mm)')
    cb = fig.colorbar(renk, ax=ax, pad=0.01)
    cb.outline.set_visible(False)
    cb.ax.tick_params(colors=IKINCIL, labelsize=8, length=0)
    cb.set_label('T (K)', color=IKINCIL, fontsize=9)

    i = int(np.argmin(np.abs(z[:, 0] - 35.0)))
    ax = fig.add_subplot(g[1, 0])
    for n, ad in enumerate(adlar[:4]):
        q = np.load(dizin / f'{ad}.npz')
        o = json.loads((dizin / f'{ad}.json').read_text(encoding='utf-8'))
        s = [t for t in o['istasyonlar'] if abs(1e3 * t['z_m'] - 35) < 1.5][0]
        Zi = q['Y'][i, :, 0] + q['Y'][i, :, 2] / (1 + hp.S)
        ic = Zi > 0.005 * s['Z_w']              # alev/sınır tabaka bölgesi
        ax.plot(q['uz'][i][ic] / s['u_e'], Zi[ic] / s['Z_w'], '-o', color=RENK[n], lw=2, ms=4,
                label=f"R = {1e3 * o['yaricap_m']:.0f} mm, ısı {o['isi_J_kg'] / 1e6:g} MJ/kg, Re_x = {s['Re_x']:.2g}")
        ax.plot([s['u_flame_ratio']], [hp.Z_ST / s['Z_w']], 'D', color=RENK[n], ms=9, mec=ZEMIN, mew=2)
    ax.plot([0, 1], [1, 0], '--', color=MURE, lw=1.2, label='Marxman benzerliği 1 − u/u_e')
    ax.set_xlim(0, 1.05)
    ax.set_ylim(0, 1.05)
    ax.legend(fontsize=8, frameon=False, labelcolor=IKINCIL)
    eksen(ax, 'z = 35 mm: karışım kesri ⟷ hız (elmas: alev)', 'u / u_e', 'Z / Z_w')

    ax = fig.add_subplot(g[1, 1])
    s = ozet['istasyonlar']
    x = [1e3 * t['z_m'] for t in s]
    ic = z[:, 0] > 5
    ax.plot(z[ic, 0], 1e-3 * k['q'][ic], '-', color=RENK[0], lw=2, label='çözüm')
    ax.plot(x, [1e-3 * t['q_w_marxman'] for t in s], 's', color=RENK[1], ms=8, label='Marxman, B = ṁ″u_e/τ_w')
    ax.plot(x, [1e-3 * t['q_w_kutle'] for t in s], '^', color=RENK[2], ms=8, label='Marxman, B = Z_w/(1 − Z_w)')
    ax.set_ylim(0, None)
    ax.grid(axis='y', color='#e8e8e8', lw=0.8)
    ax.set_axisbelow(True)
    ax.legend(fontsize=8, frameon=False, labelcolor=IKINCIL)
    eksen(ax, f"Duvara iletilen ısı (R = {1e3 * R:.0f} mm, yakıt ısısı {ozet['isi_J_kg'] / 1e6:g} MJ/kg)", 'z (mm)', 'q_w (kW/m²)')
    fig.savefig(png, dpi=130, facecolor=ZEMIN)


if __name__ == '__main__':
    main()
