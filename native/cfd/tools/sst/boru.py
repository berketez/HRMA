# -*- coding: utf-8 -*-
"""Tam gelişmiş boru (Re_τ = 1000): log yasası (KABUL.md T6).

    python native/cfd/tools/sst/boru.py --out cikti/boru.json

`jet_viskoz/kanal.py`den farkı: k ve ω'nın difüzyonu, duvar koşulu ve örtük adımı
C++ taşınım işlecinindir (SstOperator, silindirik), betikte ayrık denklem yoktur.
Boyutsuz: ρ = 1, u_τ = 1, R = 1, ν = 1/Re_τ. Momentum bir kez integre edilmiştir:
(ν + ν_t) du/dy = r/R = 1 − y (boruda ve kanalda aynı).
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'dogrulama'))
from ortak import native  # noqa: E402

KAPPA, B = 0.41, 5.0333908790505579      # ICCFD7-1902 Denk. 33


def coz(nj=120, y1_plus=0.4, re_tau=1000.0, adim=20000, tol=1e-9):
    from hrma.cfd.grid_axisym import build_grid_from_wall
    mod = native('fast')
    nu, ni = 1.0 / re_tau, 4
    g = build_grid_from_wall(np.linspace(0.0, 1.0, ni + 1), np.ones(ni + 1), nj,
                             first_cell_m=y1_plus * nu, stretch='geometric')
    c = np.ascontiguousarray
    y = c(1.0 - g.r_centers)
    bir = np.ones((ni, nj))
    gam, R = 1.4, 287.0
    U = np.stack([bir, 0 * bir, 0 * bir, 1.0e5 / (gam - 1) * bir])
    v = mod.ViscousOperator(*(c(getattr(g, a)) for a in (
        'Z', 'R', 'volume', 'area_planar', 'face_i', 'face_j', 'z_centers', 'r_centers')))
    op = mod.sst.SstOperator(v)
    tr = mod.GasTransport(gamma=gam, T_ref=300.0, mu_ref=nu, cp=gam * R / (gam - 1), prandtl=0.72,
                          prandtl_turbulent=0.9, viscosity_exponent=0.0)
    mfi, mfj = np.zeros((ni + 1, nj)), np.zeros((ni, nj + 1))
    nut = KAPPA * y * (1.0 - 0.5 * y) * (1.0 - np.exp(-y / nu / 26.0)) ** 2
    k, w = c(3.0 * bir), c(np.maximum(1.0 / (0.3 * 0.41 * y), 6 * nu / (0.075 * y ** 2)))
    for it in range(adim):
        S = c((1.0 - y) / (nu + nut))
        a = op.residual(U, tr, R=R, k=k, omega=w, strain=S, wall_distance=y, mass_flux_i=mfi,
                        mass_flux_j=mfj)
        if it > 5 and max(a['norm_k'], a['norm_omega']) < tol and degisim < tol:
            break
        o = dict(rho=bir, dt=np.full(bir.shape, 0.05), mass_flux_i=mfi, mass_flux_j=mfj, sweeps=1)
        dk = op.line_implicit_delta('k', diag=a['diag_k'], residual=a['residual_k'], **o)
        dw = op.line_implicit_delta('omega', diag=a['diag_omega'], residual=a['residual_omega'], **o)
        k = mod.sst.positive_update(k, dk)
        w = mod.sst.positive_update(w, dw, mod.sst.OMEGA_STEP_FLOOR)
        yeni = op.residual(U, tr, R=R, k=k, omega=w, strain=S, wall_distance=y, mass_flux_i=mfi,
                           mass_flux_j=mfj)['mu_t']
        degisim = float(np.abs(yeni - nut).max() / yeni.max())
        nut = 0.5 * (nut + yeni)
    yy, nn = y[1][::-1], nut[1][::-1]                      # duvardan eksene
    yn = 1.0 - g.R[1][::-1]
    yuz = (1.0 - yn) / (nu + np.concatenate([[0.0], 0.5 * (nn[1:] + nn[:-1]), [nn[-1]]]))
    u = np.cumsum(np.concatenate([[yuz[0] * yy[0]], yuz[1:-1] * np.diff(yy)]))
    yp = yy / nu
    m = (yp >= 30.0) & (yp <= 200.0)
    r2 = np.diff(-(1.0 - yn) ** 2)
    return dict(nj=nj, y1_plus=y1_plus, adim=it, norm_k=a['norm_k'], norm_omega=a['norm_omega'],
                log_yasasi_sapmasi=float(np.abs(u[m] / (np.log(yp[m]) / KAPPA + B) - 1).max()),
                ortalama_u_plus=float(np.sum(u * r2) / np.sum(r2)), eksen_u_plus=float(u[-1]),
                k_min=float(k.min()), omega_min=float(w.min()), k_plus_tepe=float(k.max()),
                y_plus=yp.tolist(), u_plus=u.tolist(), k_plus=k[1][::-1].tolist())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out')
    a = ap.parse_args()
    doc = [coz(120, 0.4), coz(240, 0.2)]
    for d in doc:
        print(json.dumps({q: v for q, v in d.items() if not isinstance(v, list)}))
    if a.out:
        with open(a.out, 'w', encoding='utf-8') as f:
            json.dump(doc, f)


if __name__ == '__main__':
    main()
