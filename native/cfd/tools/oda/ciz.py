#!/usr/bin/env python3
"""``solve_chamber`` sonucunun alan görüntüsü (bütün değerler çözümden; süsleme yok).

    python ciz.py SONUC.pkl CIKTI.png "başlık"
"""
import pickle
import sys

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt                                  # noqa: E402
import numpy as np                                               # noqa: E402


def ciz(d, dosya, baslik):
    a, s = d['fields'], d['summary']
    Z, R = 1e3 * a['z_nodes_m'], 1e3 * a['r_nodes_m']
    zt = 1e3 * d['geometry']['throat_z_m']
    uz = a['velocity_z_m_s']
    zc = 0.25 * (Z[1:, 1:] + Z[:-1, 1:] + Z[1:, :-1] + Z[:-1, :-1])
    rc = 0.25 * (R[1:, 1:] + R[:-1, 1:] + R[1:, :-1] + R[:-1, :-1])
    oda = zc[:, 0] < zt
    fig, ax = plt.subplots(5, 1, figsize=(11, 13.5), constrained_layout=True,
                           gridspec_kw=dict(height_ratios=[1, 1, 1, 1, 0.9]))
    zn = 1e3 * d['geometry']['zones_m']['convergent'][0]
    tepe = float(1.15 * uz[zc[:, 0] < zn].max())             # renk ölçeği nozul girişine kadar
    alanlar = [(a['mixture_fraction'], 'karışım kesri Z (1 = yakıt)', 'viridis', 0, 1),
               (a['temperature_eq_k'], 'denge sıcaklığı T(Z), K  (gri: CEA aralığı dışı)', 'inferno', None, None),
               (uz, 'eksenel hız, m/s  (beyaz çizgi: u_z = 0; nozulda ölçek dışı)', 'cividis', None, tepe),
               (a['temperature_flow_k'], 'akışın sıcaklığı (ısı bölgesi), K', 'inferno', None, None)]
    for e, (q, ad, harita, alt, ust) in zip(ax[:4], alanlar):
        e.set_facecolor('0.8')
        if q is not None:
            m = e.pcolormesh(Z, R, np.ma.masked_invalid(q), cmap=harita, vmin=alt, vmax=ust)
            fig.colorbar(m, ax=e, pad=0.01)
        e.set_title(ad, fontsize=10, loc='left')
        e.set_ylabel('r, mm')
        e.set_ylim(0, 1.05 * R.max())
        for b in d['rings']:
            renk = {'oxidizer': '#2b6cb0', 'fuel': '#c05621'}.get(b['stream'], 'k')
            e.plot([0, 0], [b['r_mm'] - b['width_mm'] / 2, b['r_mm'] + b['width_mm'] / 2], color=renk, lw=5,
                   solid_capstyle='butt', clip_on=False)
    if (uz[oda] < 0).any():
        ax[2].contour(zc, rc, uz, levels=[0.0], colors='white', linewidths=0.8)
    e = ax[4]
    etiket = {'separate': 'ayrı akımlar (halka düzeyi)', 'element': 'eleman içi karışma verilmiş'}
    for k, v in d['mixing_cases'].items():
        e.plot(1e3 * d['stations']['z'], v['efficiency'], lw=1.8, label=etiket[k])
    e.axhline(s['mixing_target'], color='0.5', lw=0.8, ls='--')
    e.axvline(zt, color='0.5', lw=0.8)
    e.text(zt, 0.03, ' boğaz', color='0.35', fontsize=9)
    e.set(xlim=(0, Z.max()), ylim=(0, 1.02), xlabel='enjektör yüzünden uzaklık, mm', ylabel='karışım verimi η')
    e.legend(frameon=False, fontsize=9, loc='upper left', bbox_to_anchor=(0.0, 0.9))
    fig.suptitle(baslik, fontsize=12, x=0.01, ha='left')
    fig.savefig(dosya, dpi=110)
    plt.close(fig)


if __name__ == '__main__':
    with open(sys.argv[1], 'rb') as f:
        ciz(pickle.load(f), sys.argv[2], sys.argv[3])
