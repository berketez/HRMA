"""Portun duvar ısısına H₂O/CO₂ gaz ışınımının payı: kayıtlı CFD alanından, geri beslemesiz.

Duvardan içeri katmanlı levha: q_r = Σ_k [ε(0→y_{k+1}) − ε(0→y_k)] σ T_k⁴, ışın boyu 1,8 y
(ince levhanın yarım küre ortalaması; en çok 0,9 D). ε(0→y): Leckner, yol ortalaması T ve
kısmi basınçla (Curtis–Godson benzeri); işlev ürünün kendisidir
(hrma/analysis/heat_transfer_analysis.py HeatTransferAnalyzer._gas_emissivity).
KURUM YOK; Leckner 2500 K üstünde uzatmadır (ürün kodundaki beyan), cidar siyah: ÜST tahmin.
Işınımlı gerileme: ṙ/ṙ_t = exp(−q_r/q_t) + q_r/q_t (Marxman 1967 birleşimi; Sutton & Biblarz
9. baskı böl. 16 — kaynak doğrulanmadı).

    python port_isinim.py KAYIT.npz [KAYIT.json]
"""

import json
import pathlib
import sys

import numpy as np

import gercek_ortak as go
import gercek_port as gp
from hrma.analysis.heat_transfer_analysis import HeatTransferAnalyzer

SIGMA = 5.670374419e-8


def radiative_flux(T, x_w, x_c, y_yuz, p_bar, D, eps):
    """T, x: duvardan içeri hücre değerleri; y_yuz: hücre yüzleri (0 = duvar)."""
    dy = np.diff(y_yuz)
    q, onceki = 0.0, 0.0
    L = np.minimum(1.8 * y_yuz[1:], 0.9 * D)
    top = np.cumsum(dy)
    Tm, wm, cm = (np.cumsum(a * dy) / top for a in (T, x_w, x_c))
    for k in range(len(dy)):
        e = max(eps(Tm[k], p_bar, L[k], wm[k], cm[k]), onceki)
        q += (e - onceki) * SIGMA * T[k] ** 4
        onceki = e
    return q, onceki


def main():
    k = np.load(sys.argv[1])
    mw = np.array([go.cantera_gaz(gp.MEK).molecular_weights[s] for s in range(k['Y'].shape[2])])
    X = k['Y'] / mw
    X /= X.sum(axis=2, keepdims=True)
    _, ad = go.mekanizma(gp.MEK)
    eps = HeatTransferAnalyzer()._gas_emissivity
    z, sonuc = k['zc'][:, 0], []
    qt = k['mdot'] * gp.H_V
    for i in range(len(z)):
        y = gp.YARICAP - k['R'][i, ::-1]
        q, e = radiative_flux(k['T'][i, ::-1], X[i, ::-1, ad.index('H2O')], X[i, ::-1, ad.index('CO2')], y, gp.P0 / 1e5, 2 * gp.YARICAP, eps)
        a = q / qt[i]
        sonuc.append((z[i], qt[i] / 1e6, q / 1e6, e, np.exp(-a) + a))
    s = np.array(sonuc)
    w = np.diff(k['Z'][:, 0]) / gp.BOY
    r = 1e3 * k['mdot'] / gp.RHO_F
    oz = dict(q_tasinim_ort_MW_m2=float(s[:, 1] @ w), q_isinim_ort_MW_m2=float(s[:, 2] @ w), eps_ort=float(s[:, 3] @ w),
              rdot_ort_mm_s=float(r @ w), rdot_isinimli_ort_mm_s=float((r * s[:, 4]) @ w), rdot_yasa_mm_s=1e3 * gp.A_MOTOR * gp.G_OX ** gp.N_MOTOR,
              uyari='geri beslemesiz üst tahmin; kurum yok')
    print(json.dumps(oz, indent=1, ensure_ascii=False))
    if len(sys.argv) > 2:
        pathlib.Path(sys.argv[2]).write_text(json.dumps(dict(oz, z_m=s[:, 0].tolist(), q_isinim_MW_m2=s[:, 2].tolist()), indent=1, ensure_ascii=False), encoding='utf-8')


if __name__ == '__main__':
    main()
