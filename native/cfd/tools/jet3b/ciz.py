# -*- coding: utf-8 -*-
"""Koşu çıktılarından görüntüler (yalnız gerçek alan; eksik koşu çizilmez).

    python native/cfd/tools/jet3b/ciz.py eksen <koşu> <png> [<iz dizini>]
    python native/cfd/tools/jet3b/ciz.py prob  <koşu> <png> <iz dizini>
    python native/cfd/tools/jet3b/ciz.py jet   <koşu> <png>   # sıvı örnek
    python native/cfd/tools/jet3b/ciz.py yanyuk <koşu> <png>

``iz dizini``: ns_sayisallastir.py'nin iz*.npy dosyaları (rapor eğrisinin çizgi
kalınlığı dahil alt ve üst kenarı).
"""

import json
import pathlib
import sys

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

import vakalar as v  # noqa: E402

BLUE, ORANGE, AQUA = '#257de0', '#f47230', '#00b894'    # ilk üç doğrulanmış renk
INK, SOFT, BAND = '#191919', '#666666', '#c9c9c9'
plt.rcParams.update({'font.size': 9, 'axes.edgecolor': SOFT, 'axes.labelcolor': SOFT,
                     'xtick.color': SOFT, 'ytick.color': SOFT, 'text.color': INK,
                     'axes.spines.top': False, 'axes.spines.right': False,
                     'axes.grid': True, 'grid.color': '#ececec', 'grid.linewidth': 0.8,
                     'axes.axisbelow': True, 'legend.frameon': False,
                     'figure.facecolor': 'white'})


def load(p):
    return json.loads(p.read_text('utf-8')) if p.exists() else None


def best(d, case):
    """En ince 3B koşu ve aynı çözünürlükteki 2B."""
    for n3, n2 in ((18, 21), (12, 15), (8, 10)):
        a, b = load(d / f'{case}_n{n3}.json'), load(d / f'{case}_2b_n{n2}.json')
        if a and b and a.get('mean'):
            return a, b
    return None, None


def eksen(d, png, traces=None):
    rows = [('ns_m10_b100', 15, 'Sonik nozul, p$_0$/p$_a$ 3,25'),
            ('ns_m15_b134', 22, 'Mach 1,5 nozul, p$_0$/p$_a$ 4,73'),
            ('ns_m20_b110', 27, 'Mach 2 nozul (aşırı genleşmiş), p$_0$/p$_a$ 3,60')]
    rows = [r for r in rows if best(d, r[0])[0]]
    fig, axes = plt.subplots(len(rows), 1, figsize=(8.2, 2.7 * len(rows)),
                             sharex=True, squeeze=False)
    for ax, (case, page, title) in zip(axes[:, 0], rows):
        a, b = (q['axis'] for q in best(d, case))
        if traces:
            t = np.load(traces / f'iz{page}.npy')
            x = v.pl.port_position(t[:, 0], v.CRITERIA['vakalar'][case]['d_mm'])
            ax.fill_between(x, t[:, 2], t[:, 1], color=BAND, lw=0,
                            label='Deney (Norum–Seiner 1982, delik konumunda)')
        ax.plot(b['x_De'], b['p_pa'], color=ORANGE, lw=2, label='HRMA 2B')
        ax.plot(a['x_De'], a['p_pa'], color=BLUE, lw=1.6, ls=(0, (4, 2)),
                label='HRMA 3B dilim')
        ax.set_xlim(-0.3, 4.6)
        ax.set_title(title, loc='left', fontsize=10)
        ax.set_ylabel('eksen basıncı, p/p$_a$')
    axes[0, 0].legend(loc='upper right', fontsize=8)
    axes[-1, 0].set_xlabel('çıkıştan uzaklık, x/D$_e$')
    fig.tight_layout()
    fig.savefig(png, dpi=140)


def prob(d, png, traces):
    fig, ax = plt.subplots(figsize=(8.2, 4.0))
    t = np.load(traces / 'iz15.npy')
    ax.fill_between(t[:, 0], t[:, 2], t[:, 1], color=BAND, lw=0,
                    label='Deney: probun okuduğu basınç')
    a = load(d / 'ns_m10_b100_2b_n15.json')['axis']
    s = v.pl.PROBE['port_mm'] / 39.82
    ax.plot(np.array(a['x_De']) - s, a['p_pa'], color=SOFT, lw=1.2,
            label='HRMA 2B, prob yok (delik konumundaki basınç)')
    for name, col, mark, lab in (
            ('prob.json', ORANGE, 'o', 'HRMA, prob gövdesi, sürtünmesiz'),
            ('prob_laminer.json', BLUE, 's', 'HRMA, prob gövdesi, laminer sınır tabaka')):
        q = load(d / name)
        rows = sorted((r['tip_over_d'], r['port_p_pa'], r['converged'])
                      for r in (q or {'rows': []})['rows'] if r['with_probe'])
        if rows:
            x, y, c = map(np.array, zip(*rows))
            ax.plot(x, y, color=col, lw=1.6)
            ax.scatter(x, y, marker=mark, s=46, zorder=3, edgecolor=col, lw=1.6,
                       facecolor=[col if k else 'white' for k in c], label=lab)
    ax.set_xlim(-0.15, 1.35)
    ax.set_ylim(0.3, 2.0)
    ax.set_xlabel('prob UCUNUN çıkıştan uzaklığı, x/D$_e$ (raporun ekseni)')
    ax.set_ylabel('okunan basınç, p/p$_a$')
    ax.set_title('İlk çukur: sonik nozul, p$_0$/p$_a$ 3,25 (içi boş işaret: kalıntı '
                 '1e-5\'e inmedi)', loc='left', fontsize=10)
    ax.legend(loc='upper right', fontsize=8)
    fig.tight_layout()
    fig.savefig(png, dpi=140)


def slice_3b(mesh, prims, gamma):
    """θ = 0 düzlemi: blok başına (x, r düğümleri, Mach)."""
    for b, q in zip(mesh['blocks'], prims):
        if b['name'].split('_')[1][0] == 'b':
            continue
        n = b['nodes'][:, :, 0]
        w = q[:, :, :, 0].astype(float)
        yield n[..., 0], n[..., 1], np.sqrt((w[1:4] ** 2).sum(0) * w[0]
                                            / (gamma * w[4]))


def jet(d, png):
    import sivi_jet as sj
    kms = [k for k in (0, 10) if (d / f'sivi_{k}km_3b.npz').exists()]
    fig, axes = plt.subplots(len(kms), 1, figsize=(9.0, 3.6 * len(kms)), squeeze=False)
    c, gas = sj.motor()
    for ax, km in zip(axes[:, 0], kms):
        info = load(d / f'sivi_{km}km_3b.json')
        de, xe, g = info['exit_diameter_m'], float(c[-1, 0]), gas['gamma']
        mesh = v.pl.jet_sector_mesh(c, sector=6, n_core=info['n_core'],
                                    jet_length=sj.LENGTH, far_radius=sj.FAR)
        z = np.load(d / f'sivi_{km}km_3b.npz')
        top = max(4.0, float(np.nanmax(info['axis']['mach'])))
        kw = dict(cmap='viridis', vmin=0.0, vmax=top, rasterized=True)
        for x, r, m in slice_3b(mesh, [z[f'm{i}'] for i in range(len(mesh['blocks']))], g):
            im = ax.pcolormesh((x - xe) / de, r / de, m, **kw)
        q = np.load(d / f'sivi_{km}km_2b.npz')
        x0 = q['Z1'][0, 0]
        for b in range(3):
            ax.pcolormesh((q[f'Z{b}'] - x0) / de, -q[f'R{b}'] / de, q[f'm{b}'][..., 4], **kw)
        ax.plot((c[:, 0] - xe) / de, c[:, 1] / de, color='white', lw=1)
        ax.plot((c[:, 0] - xe) / de, -c[:, 1] / de, color='white', lw=1)
        ax.axhline(0, color='white', lw=0.8)
        ax.set_xlim(-0.9, sj.LENGTH)
        ax.set_ylim(-1.3, 1.3)
        ax.set_aspect('equal')
        ax.grid(False)
        ax.text(0.99, 0.95, '3B dilim', transform=ax.transAxes, ha='right', va='top',
                color='white')
        ax.text(0.99, 0.05, '2B', transform=ax.transAxes, ha='right', color='white')
        ax.set_title(f'HRMA sıvı örneği, {km} km: zaman ortalamalı Mach '
                     '(tek gaz, sürtünmesiz)', loc='left', fontsize=10)
        ax.set_ylabel('r/D$_e$')
        fig.colorbar(im, ax=ax, label='Mach', pad=0.01)
    axes[-1, 0].set_xlabel('x/D$_e$ (çıkıştan)')
    fig.tight_layout()
    fig.savefig(png, dpi=140)


def yanyuk(d, png):
    from hrma.cfd3d import cases_sideload as sl
    rt = sl.CASE['throat_radius_m']
    m = sl.measured_pressure(25)
    e, s = load(d / 'yan_yuk_euler.json'), load(d / 'yan_yuk_urans_6.json')
    fig, (a, b) = plt.subplots(2, 1, figsize=(8.4, 6.6), sharex=True,
                               gridspec_kw={'height_ratios': [1.35, 1]})
    a.scatter(m[:, 0], m[:, 1], s=30, facecolor='white', edgecolor=INK, lw=1.2, zorder=4,
              label='Deney, p$_0$/p$_a$ 25 (Baars ve ark. 2012, Şekil 6a)')
    if e:
        a.plot(e['x_over_rt'], np.array(e['pw_p0']) * 25, color=ORANGE, lw=1.6,
               label='HRMA sürtünmesiz (ayrılmaz)')
    if s:
        a.plot(s['x_over_rt'], s['pw_pa'], color=BLUE, lw=2,
               label=f'HRMA eksenel simetrik SA, t = {s["time_s"] * 1e3:.1f} ms')
    a.set_ylim(0.0, 1.3)
    a.set_ylabel('duvar basıncı, p$_w$/p$_a$')
    a.set_title('Yan yük vakasının başlangıç alanı: ayrılmış akış (basınç daha '
                'oturmadı)', loc='left', fontsize=10)
    a.legend(loc='center left', bbox_to_anchor=(0.51, 0.44), fontsize=7.5)
    c, _ = sl.contour()
    q = d / 'yan_yuk_urans_6.npz'
    if q.exists() and s:
        mesh = sl.coarse_mesh(first_cell=s['first_cell_m'], nozzle_only=True)
        with np.load(q) as z:
            for i, blk in enumerate(mesh['blocks']):
                w = v.pl.primitive(z[f'u{i}'][:5, :, :, 0], sl.GAMMA)
                mach = np.sqrt((w[1:4] ** 2).sum(0) * w[0] / (sl.GAMMA * w[4]))
                n = blk['nodes'][:, :, 1]
                im = b.pcolormesh(n[..., 0] / rt, np.hypot(n[..., 1], n[..., 2]) / rt,
                                  mach, cmap='viridis', vmin=0, vmax=6, rasterized=True)
        fig.colorbar(im, ax=[a, b], label='Mach', pad=0.01)
    b.plot(c[:, 0] / rt, c[:, 1] / rt, color='white', lw=1.2)
    st = sl.stations()['dynamic']
    b.scatter(np.array(st['x_m']) / rt, np.array(st['r_m']) / rt, s=34, color=ORANGE,
              edgecolor='white', zorder=4)
    b.text(13.2, 4.6, 'dinamik sondalar', color='white', ha='center', fontsize=8)
    b.grid(False)
    b.set_xlim(-4, 19)
    b.set_ylim(0, 6.6)
    b.set_xlabel('boğazdan uzaklık, x/r*')
    b.set_ylabel('r/r*')
    fig.savefig(png, dpi=140, bbox_inches='tight')


if __name__ == '__main__':
    kind, run, png = sys.argv[1], pathlib.Path(sys.argv[2]), sys.argv[3]
    extra = [pathlib.Path(q) for q in sys.argv[4:5]]
    {'eksen': eksen, 'prob': prob, 'jet': jet, 'yanyuk': yanyuk}[kind](run, png, *extra)
