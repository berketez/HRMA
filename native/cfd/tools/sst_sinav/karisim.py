# -*- coding: utf-8 -*-
"""Karışım tabakası: SA, SA-comp, SST-2003m ve SST + Suzen–Hoffmann düzeltmesi (KABUL.md K1–K5).

    HRMA_NATIVE_SITE=<yamalı yapı>/site python native/cfd/tools/sst_sinav/karisim.py

Düzen, ölçüm ve C_ω bandı `jet_viskoz/tabaka.py`nindir. SST'nin dış akımları A29'daki gibi:
k = 1e-5·ΔU², μ_t/μ = 3 (varsayım). 'sst_comp' yalnız `yama/sst_sikistirilabilirlik.patch`
uygulanmış yapıda vardır; asıl çekirdekte adıyla reddedilir.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

import ortak_sinav as O

O.native('fast')
sys.path.insert(0, os.path.join(O.BURASI, '..', 'jet_viskoz'))
import tabaka as t  # noqa: E402

ASIL = t.vj.ViscousJetSolver


def sst_kurucu(comp, r, k_oran=1.0e-5, mu_oran=3.0):
    def kur(dom, *, transport, inlet, ambient, wall_distance, R, outlet_backflow, **_):
        rho, u1 = inlet['state'][0], inlet['state'][1]
        k = k_oran * (u1 * (1.0 - r)) ** 2
        w = rho * k / (mu_oran * float(transport.viscosity(t.T)))
        ek = dict(compressible=True) if comp else {}
        return ASIL(dom, ambient=ambient, inlet=inlet, transport=transport, R=R, turbulence='sst',
                    wall_distance=wall_distance, outlet_backflow=outlet_backflow,
                    sst=dict(k_inlet=k, omega_inlet=w, k_ambient=k, omega_ambient=w, **ek))
    return kur


def kos(model, mc, r, h, boy, adim, butce):
    t0 = time.time()
    if model.startswith('sst'):
        t.vj.ViscousJetSolver = sst_kurucu(model == 'sst_comp', r)
    try:
        dom, js, info = t.run(mc, r, t.vj.SA_COMP_C5 if model == 'sa_comp' else 0.0, h=h, length=boy,
                              steps=adim, budget_s=butce)
    finally:
        t.vj.ViscousJetSolver = ASIL

    class Sarmal:                                       # measure() ν̃'nün en küçüğünü okur; SST'de k
        state, viscous_rate = js.state, js.viscous_rate
        nu_tilde = js.k if model.startswith('sst') else js.nu_tilde
    d = t.measure(dom, Sarmal(), info)
    d.update(model=model, r=r, sure_s=time.time() - t0)
    print(json.dumps({q: d[q] for q in ('model', 'mc', 'h', 'C_omega_effective', 'phi_mid', 'change', 'steps',
                                        'reason', 'cells_across_end', 'linear_fit_max_dev', 'sure_s')},
                     default=float), flush=True)
    return d


#: (M_c, U2/U1, boy, adım); iki akım da sesüstü (tabaka.py SWEEP ile aynı).
VAKA = {0.3: (0.7, 3.2, 3000), 0.5: (0.6, 2.4, 3000), 0.75: (0.5, 1.6, 2500), 1.0: (0.4, 1.6, 2500),
        1.5: (0.3, 1.6, 2500)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--model', nargs='+', default=['sa', 'sa_comp', 'sst', 'sst_comp'])
    ap.add_argument('--mc', type=float, nargs='+', default=[0.3, 1.0])
    ap.add_argument('--h', type=float, default=0.005)
    ap.add_argument('--butce', type=float, default=60.0)
    ap.add_argument('--ad', default='karisim.json')
    a = ap.parse_args()
    k = O.oku(a.ad) if os.path.exists(os.path.join(O.CIKTI, a.ad)) else []
    for mc in a.mc:
        r, boy, adim = VAKA[mc]
        for m in a.model:
            d = kos(m, mc, r, a.h, boy, int(adim * (0.005 / a.h)), a.butce)
            d = {q: v for q, v in d.items() if q not in ('z', 'delta')}
            k = [q for q in k if (q['model'], q['mc'], q['h']) != (m, mc, a.h)] + [d]
            O.yaz(a.ad, k)


if __name__ == '__main__':
    main()
