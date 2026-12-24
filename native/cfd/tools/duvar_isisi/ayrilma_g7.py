# -*- coding: utf-8 -*-
"""Ayrılmalı DLR-TIC lülesi, Pb akıya doğrudan yazılan çıkışla (KABUL.md Ç3, Ç4).

    python native/cfd/tools/duvar_isisi/ayrilma_g7.py --model sst --ag 0 1

Vaka, ağ, ölçüm ve x_sep tanımı `sst_sinav/ayrilma.py`'nindir (A30). Fark: `outlet_flux='pressure'`,
ortam sıcaklığı 283 K (VARSAYIM: raporda ortam sıcaklığı yok, besleme gazınınki alındı) ve dış
çevrimin Anderson hızlandırması.
"""
from __future__ import annotations

import argparse
import json

import numpy as np

import back as B
import ayrilma as A
import lule_ortak as L
import motor as M
import ortak_sinav as O


def coz(v, tr, g, model, onceki, butce, Pb, coupled, options, akis='pressure', T_a=283.0):
    """`lule_ortak.coz`un çıkış kipli hâli (adyabatik duvar; başlangıç her zaman verilir)."""
    mod = O.native('fast')
    U0, ek = O.baslangic(*onceki, g, model)
    u_in, rho_in = float(np.mean(U0[0, :, 1] / U0[0, :, 0])), float(np.mean(U0[0, :, 0]))
    vis = dict(T_ref=tr.T_ref, mu_ref=tr.mu_ref, cp=tr.cp, prandtl=tr.prandtl,
               prandtl_turbulent=tr.prandtl_turbulent, viscosity_exponent=tr.viscosity_exponent,
               c_visc=4.0, turbulence=model, wall_thermal='adiabatic')
    if model == 'sst':
        k_in = 1.5 * (L.TU * u_in) ** 2
        vis.update(sst_k_inf=k_in, sst_omega_inf=rho_in * k_in / (L.ORAN * tr.mu_ref))
    else:
        vis.update(sa_nu_tilde_inf=L.nu_tilde_giris(L.ORAN) * tr.mu_ref / rho_in)
    cik = dict(outlet_flux='pressure', outlet_ambient_T0=T_a) if akis == 'pressure' else {}
    s = mod.solver.AxisymSolver(g, gamma=v['gamma'], R=v['R'], P0=v['P0'], T0=v['T0'], Pb=Pb,
                                boundary_order=2, viscous=vis, **cik)
    return s.solve(np.ascontiguousarray(U0), options=options, coupled=coupled, time_budget_s=butce, **ek)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--model', default='sst')
    ap.add_argument('--ag', type=int, nargs='+', default=[0, 1])
    ap.add_argument('--butce', type=float, default=200.0)
    ap.add_argument('--tohum', type=float, default=6.0)
    ap.add_argument('--akis', default='pressure', choices=('pressure', 'riemann'))
    ap.add_argument('--coupled', type=json.loads, default={})
    ap.add_argument('--options', type=json.loads, default={})
    ap.add_argument('--iz', default='')
    a = ap.parse_args()
    v, pa, K, kon = A.vaka()
    tr, _ = A.tasinim(v)
    # Tam akış: Anderson'lı hızlı yol. Ayrılmalı koşu: CFL tavanlı (A30'un ölçümü), hızlandırma açık.
    cv = dict(B.CEVRIM if a.model == 'sa_neg' else dict(B.CEVRIM_SST, sa_cfl=20.0))
    ca = dict(cv, sa_cfl=20.0, sa_steps=5, mean_steps=3, **a.coupled)
    sec = dict(dict(tol_residual=1e-8, settle_tol=1e-8, max_residual_calls=2000000, cfl_max=100.0,
                    residual_growth=10.0, cfl_floor=1e-4), **a.options)
    k, vs, ay = [], None, None
    for no in a.ag:
        kat, nj, d1, dzm = A.AG[no]
        g, _ = M.egrilikli_ag(v, nj, d1, dz_maks=dzm, giris_dz=5e-5, kat=kat)
        dv = L.coz(v, tr, g, a.model, onceki=vs, butce=80.0, coupled=cv, options=B.SECENEK)
        wv = L.duvar(v, tr, g, dv)
        vs = (g, dv)
        O.bas(O.kunye(g, dv, a.model, ag=no, hal='tam akış'))
        d = coz(v, tr, g, a.model, ay or A.tohum(v, pa, *vs, a.tohum), a.butce, pa, ca, sec, a.akis)
        ay = (g, d)
        o = O.kunye(g, d, a.model, ag=no, d1_m=d1, akis=a.akis, **A.olc(v, pa, K, tr, g, d, (
            (wv['z'] / A.RS).tolist(), (wv['p'] / v['P0']).tolist()), a.model))
        O.bas(o)
        print([(c[0], '%.0e' % c[1], '%.0e' % c[2]) for c in o['gecmis'][::4]], flush=True)
        k.append(o)
        B.yaz(f'ayrilma_{a.model}_{a.akis}{a.iz}.json', dict(kontur=kon, coupled=ca, options=sec, aglar=k))


if __name__ == '__main__':
    main()
