# -*- coding: utf-8 -*-
"""Kanonik karışım tabakası, SST-2003m (KABUL.md T11).

    PYTHONPATH=<build>/fast/site python native/cfd/tools/sst/tabaka_sst.py --out cikti/tabaka.json

Düzen ve ölçüm `jet_viskoz/tabaka.py`nindir (SA'nın K1'i); yalnız türbülans modeli
değişir. Dış akımların k ve ω'sı: k = 1e-5·ΔU², μ_t/μ = 3 (varsayım; serbest kesmede
SST k-ε kolunda çalıştığından büyüme hızının buna duyarlılığı ayrıca ölçülür).
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'jet_viskoz')]
import tabaka as t  # noqa: E402

ASIL = t.vj.ViscousJetSolver


def kos(mc, r=0.7, k_oran=1.0e-5, mu_oran=3.0, **ek):
    def sst(dom, *, transport, inlet, ambient, wall_distance, R, outlet_backflow, **_):
        rho, u1 = inlet['state'][0], inlet['state'][1]
        k = k_oran * (u1 * (1.0 - r)) ** 2
        w = rho * k / (mu_oran * float(transport.viscosity(t.T)))
        return ASIL(dom, ambient=ambient, inlet=inlet, transport=transport, R=R,
                    turbulence='sst', wall_distance=wall_distance, outlet_backflow=outlet_backflow,
                    sst=dict(k_inlet=k, omega_inlet=w, k_ambient=k, omega_ambient=w))
    t.vj.ViscousJetSolver = sst
    try:
        dom, js, info = t.run(mc, r, 0.0, **ek)
    finally:
        t.vj.ViscousJetSolver = ASIL

    class Sarmal:                       # measure() ν̃'nün en küçüğünü de okur: SST'de k
        state, nu_tilde, viscous_rate = js.state, js.k, js.viscous_rate
    d = t.measure(dom, Sarmal(), info)
    d['k_min'] = d.pop('nu_tilde_min', None)
    d.update(model='SST-2003m', k_oran=k_oran, mu_oran=mu_oran,
             omega_min=min(float(x.min()) for x in js.omega()))
    return d


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--budget', type=float, default=60.0)
    ap.add_argument('--out')
    a = ap.parse_args()
    doc = []
    for kw in (dict(mc=0.3, length=3.2, steps=3000), dict(mc=0.3, length=3.2, steps=3000, k_oran=1e-4),
               dict(mc=0.3, length=3.2, steps=6000, h=0.0025), dict(mc=1.0, r=0.4, steps=1500)):
        d = kos(**dict(dict(h=0.005, budget_s=a.budget), **kw))
        doc.append({q: v for q, v in d.items() if not isinstance(v, list) or len(v) < 5})
        print(json.dumps({q: d[q] for q in ('mc', 'h', 'k_oran', 'C_omega_effective', 'phi_mid', 'change',
                                            'cells_across_end', 'k_min', 'omega_min', 'steps', 'reason',
                                            'linear_fit_max_dev') if q in d}), flush=True)
        if a.out:
            with open(a.out, 'w', encoding='utf-8') as f:
                json.dump(doc, f, ensure_ascii=False, indent=1, default=float)


if __name__ == '__main__':
    main()
