# -*- coding: utf-8 -*-
"""SST sınavının grafikleri: yalnız `cikti/*.json` okunur, sayı üretilmez.

    python native/cfd/tools/sst_sinav/ciz.py

Yakınsamamış koşu kesikli çizilir ve adına "yakınsamadı" yazılır; dosyası olmayan grafik çizilmez.
"""
from __future__ import annotations

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

import ortak_sinav as O  # noqa: E402

RENK = {'sa_neg': '#257de0', 'sa': '#257de0', 'sst': '#f47230', 'sa_comp': '#6aabf1', 'sst_comp': '#00b894'}
AD = {'sa_neg': 'SA', 'sst': 'SST-2003m'}
METIN, SOLUK, IZGARA = '#191919', '#666666', '#e6e6e6'
plt.rcParams.update({'font.size': 10, 'axes.edgecolor': SOLUK, 'axes.labelcolor': METIN, 'text.color': METIN,
                     'xtick.color': SOLUK, 'ytick.color': SOLUK, 'axes.spines.top': False,
                     'axes.spines.right': False, 'axes.grid': True, 'grid.color': IZGARA,
                     'grid.linewidth': 0.8, 'lines.linewidth': 2.0, 'axes.titlesize': 11,
                     'axes.titlelocation': 'left', 'legend.frameon': False, 'figure.dpi': 130})


def var(ad):
    return os.path.exists(os.path.join(O.CIKTI, ad))


def cizgi(o, ad=None):
    t = ad or AD[o['model']]
    return dict(color=RENK[o['model']], ls='-' if o['yakinsadi'] else (0, (5, 2)),
                label=f"{t}, {o['ni']}×{o['nj']}" + ('' if o['yakinsadi'] else ' (yakınsamadı)'))


def kaydet(f, ad):
    f.tight_layout()
    f.savefig(os.path.join(O.CIKTI, ad))
    plt.close(f)
    print(ad)


def tumsek():
    f, a = plt.subplots(1, 2, figsize=(12, 4.4))
    for m in ('sa_neg', 'sst'):
        if not var(f'tumsek_{m}.json'):
            continue
        o = O.oku(f'tumsek_{m}.json')['aglar'][-1]
        x = np.array(o['x'])
        s = (x > 0.03) & (x < 1.5)
        for ax, q, c in ((a[0], 'cf', 1e3), (a[1], 'cp', 1.0)):
            ax.plot(x[s], c * np.array(o[q])[s], **cizgi(o))
            k = o['kiyas'][q]
            ax.plot(k['x'], c * np.array(k['basvuru']), ls='', marker='o' if m == 'sa_neg' else 's', ms=6,
                    mfc='white', mec=RENK[m], mew=1.4, label=f'NASA TMR, {AD[m]}')
    a[0].set(title='Duvar sürtünme katsayısı', xlabel='x [m]', ylabel='$c_f$ × 10³', ylim=(0, 7.5))
    a[1].set(title='Basınç katsayısı', xlabel='x [m]', ylabel='$c_p$')
    a[1].invert_yaxis()
    a[0].legend(fontsize=8.5)
    a[1].legend(fontsize=8.5)
    kaydet(f, 'tumsek.png')


def ayrilma():
    f, a = plt.subplots(1, 2, figsize=(12, 4.6))
    import ayrilma as A
    e = np.array([[q['x_bolu_rt'], q['pw_bolu_p0']] for q in
                  A.deney()['olcumler']['duvar_basinci']['noktalar']])
    vak = False
    for m, iz, renk in (('sa_neg', '', RENK['sa_neg']), ('sst', '', RENK['sst']), ('sst', '_geri', '#00b894')):
        if not var(f'ayrilma_{m}{iz}.json'):
            continue
        k = O.oku(f'ayrilma_{m}{iz}.json')['aglar']
        o = next((q for q in k[::-1] if q['yakinsadi']), k[-1])   # yakınsayan en ince ağ, yoksa en ince ağ
        x = np.array(o['x'])
        if not vak:
            a[0].semilogy(o['x_vak'], o['p_vak'], color=SOLUK, lw=1.2, label='tam akış (geri basınçsız)')
            vak = True
        bicim = dict(cizgi(o, AD[m] + (', çıkış yamalı' if iz else '')), color=renk)
        a[0].semilogy(x, o['p'], **bicim)
        a[1].plot(x, np.array(o['tau']) / 1e3, **bicim)
        a[0].axvline(o['x_sep'], color=renk, lw=1.0, ls=':')
    a[0].semilogy(e[:, 0], e[:, 1], ls='', marker='o', ms=5.5, color=METIN, label='deney (Stark & Hagemann 2007)')
    a[0].axvline(6.6, color=METIN, lw=1.0, ls=':')
    a[0].set(title='DLR-TIC, NPR 25,25: duvar basıncı', xlabel='x / R*', ylabel='p_duvar / p₀',
             xlim=(0, 9), ylim=(6e-3, 0.6))
    a[1].axhline(0, color=SOLUK, lw=1)
    a[1].set(title='Duvar kayması', xlabel='x / R*', ylabel='τ [kPa]', xlim=(3, 9), ylim=(-0.8, 1.0))
    a[0].legend(fontsize=8.5, loc='lower left')
    kaydet(f, 'ayrilma.png')


def isi():
    vakalar = [t for t in (268, 262) if any(var(f'isi_{t}_{m}.json') for m in ('sa_neg', 'sst'))]
    if not vakalar:
        return
    f, a = plt.subplots(1, len(vakalar), figsize=(6.2 * len(vakalar), 4.6), squeeze=False)
    for ax, t in zip(a[0], vakalar):
        for m in ('sa_neg', 'sst'):
            if not var(f'isi_{t}_{m}.json'):
                continue
            o = O.oku(f'isi_{t}_{m}.json')['aglar'][-1]
            z = np.array(o['z_L'])
            ax.plot(z[z > 0], np.array(o['q'])[z > 0] / 1e3, **cizgi(o))
            k = o['kiyas']
        q = np.array(k['q_olculen']) / 1e3
        ax.errorbar(k['z_L'], q, yerr=0.08 * q, fmt='o', ms=5, color=METIN, lw=1, capsize=2,
                    label='deney (JPL TR 32-415), ±%8')
        ax.axvline(0.603, color=SOLUK, lw=1, ls=':')
        ax.set(title=f'Back–Massier–Gier, koşu {t}: duvar ısı akısı', xlabel='z / L (boğaz 0,603)',
               ylabel='q [kW/m²]', xlim=(0, 1), ylim=(0, None))
        ax.legend(fontsize=8.5)
    kaydet(f, 'isi.png')


def tabaka():
    """Koşu 268'de SST'nin yakınsak bölümde sönmesi: tabakadaki en büyük μ_t ve hızlanma K."""
    f, a = plt.subplots(1, 2, figsize=(12, 4.2))
    for m in ('sa_neg', 'sst'):
        if var(f'isi_268_{m}.json'):
            o = O.oku(f'isi_268_{m}.json')['aglar'][-1]
            z = np.array(o['z_L'])
            a[0].plot(z, o['tabaka']['mu_t_maks'], **cizgi(o))
            if m == 'sst':
                s = z > -0.2
                a[1].plot(z[s], 1e6 * np.array(o['tabaka']['K'])[s], color=METIN)
    a[0].set(title='Sınır tabakada en büyük türbülans viskozitesi', xlabel='z / L (boğaz 0,603)',
             ylabel='$\\mu_t/\\mu_{ref}$', xlim=(-0.6, 1), ylim=(0, None))
    a[1].set(title='Hızlanma parametresi K = ν/u² · du/dz', xlabel='z / L (boğaz 0,603)', ylabel='K × 10⁶',
             xlim=(-0.2, 1))
    a[0].legend(fontsize=8.5)
    kaydet(f, 'tabaka.png')


def karisim():
    if not var('karisim.json'):
        return
    k = [q for q in O.oku('karisim.json') if q['h'] == 0.005]
    f, ax = plt.subplots(figsize=(7.2, 4.6))
    ad = {'sa': 'SA', 'sa_comp': 'SA + düzeltme', 'sst': 'SST-2003m', 'sst_comp': 'SST + düzeltme (yama)'}
    ax.fill_between([0.8, 1.6], 0.10, 0.35, color='#efefef', zorder=0, label='kabul bandı (Papamoschou–Roshko düzlüğü)')
    for m in ('sa', 'sst', 'sa_comp', 'sst_comp'):
        q = sorted((q['mc'], q['phi_mid']) for q in k if q['model'] == m)
        if q:
            ax.plot(*zip(*q), marker='o', ms=7, mec='white', mew=1.2, color=RENK[m], label=ad[m])
    ax.set(title='Karışım tabakasının büyüme hızı', xlabel='taşınım Mach sayısı $M_c$',
           ylabel='Φ = büyüme / sıkıştırılamaz büyüme', xlim=(0.2, 1.6), ylim=(0, 1.1))
    ax.legend(fontsize=8.5, loc='lower left')
    kaydet(f, 'karisim.png')


if __name__ == '__main__':
    for is_ in (tumsek, ayrilma, isi, tabaka, karisim):
        try:
            is_()
        except (FileNotFoundError, KeyError, UnboundLocalError) as e:
            print(is_.__name__, 'çizilmedi:', repr(e))
