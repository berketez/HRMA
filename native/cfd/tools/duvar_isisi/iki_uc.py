# -*- coding: utf-8 -*-
"""2B ⟷ 3B duvar ısısı: aynı (x, r) düğümleri, aynı ilk hücre, SA (KABUL.md D1).

    python native/cfd/tools/duvar_isisi/iki_uc.py laminer:240:64:25:100 sa:240:32:10:1 sa:240:48:1:1

Vaka `ns3d/nozul.py`'nindir (sıvı örneği, 2000 K duvar, 2 × 5° dilim). 2B tarafı: sınır mertebesi 2
(üç noktalı duvar türevi, 3B ile aynı formül), iki yönlü SA adımı ve Anderson. Biçim: tür:ni:nj:µm:μ çarpanı.
"""
from __future__ import annotations

import json
import os
import sys

import numpy as np

import back as B

sys.path.insert(0, os.path.join(B.BURASI, '..', 'ns3d'))
import nozul as N  # noqa: E402


def coz_2b(g, k, tr, turb, U0, T_w, butce=250.0, sinir=2):
    m = B.O.native('fast')
    v = dict(T_ref=tr.T_ref, mu_ref=tr.mu_ref, cp=tr.cp, prandtl=tr.prandtl, c_visc=4.0,
             prandtl_turbulent=tr.prandtl_turbulent, viscosity_exponent=tr.viscosity_exponent,
             wall_thermal='isothermal', T_wall=np.full(g.ni, T_w), turbulence='sa_neg' if turb else 'none')
    s = m.solver.AxisymSolver(g, boundary_order=sinir, **k, viscous=v)
    d = s.solve(U0, options=dict(tol_residual=1e-8, settle_tol=1e-7, max_steps=3000, max_residual_calls=400000),
                coupled=dict(B.CEVRIM, anderson_start=1.0) if turb else {}, time_budget_s=butce)
    d['debi'] = s.residual(d['U'], **(dict(nu_tilde=d['nu_tilde']) if turb else {}))[1]['mass_flow_out_kg_s']
    return d


def main():
    N.coz_2b = coz_2b
    out = []
    for x in sys.argv[1:]:
        tur, ni, nj, um, kat = x.split(':')
        s = N.kiyas(tur, int(ni), int(nj), float(um), mu_kat=float(kat))
        e = np.array(s['egri']['q_3b']) / np.array(s['egri']['q_2b']) - 1.0
        i = s['bogaz_istasyonu']
        w = slice(max(i - 20, 2), i + 20)
        s.update(q_fark_ortanca=float(np.median(np.abs(e[2:-2]))), q_fark_bogaz_bolgesi=float(np.abs(e[w]).max()),
                 q_fark_bogaz=float(e[i]), q_tepe_fark=float(s['q_tepe'][1] / s['q_tepe'][0] - 1.0))
        out.append(s)
        print(json.dumps({q: v for q, v in s.items() if q != 'egri'}, default=float), flush=True)
        B.yaz('iki_uc.json', out)


if __name__ == '__main__':
    main()
