# -*- coding: utf-8 -*-
"""PLUM_KABUL K2/K3 (soğuk hava deneyleri) viskoz + SA ile.

    PYTHONPATH=<build>/fast/site python native/cfd/tools/jet_viskoz/plum.py K2 --cells 16

Vaka, ağ, başlangıç, ölçüm ve ÖLÇÜTLER `mb_plume_run.py` ile
`surucu_plum_kabul.py`'nindir (önceden kilitli); burada yalnız çözücü değişir.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve()
sys.path[:0] = [str(HERE.parents[4]), str(HERE.parents[1]), str(HERE.parent)]

import numpy as np  # noqa: E402

import surucu_plum_kabul as sp  # noqa: E402
from hrma.cfd.gas_transport import resolve_gas_transport  # noqa: E402
from jet import wall_distance  # noqa: E402

pr, native = sp.pr, sp.native
vj = native.viscous_jet


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('case', choices=('K2', 'K3'))
    ap.add_argument('--cells', type=int, default=16)
    ap.add_argument('--model', choices=('sa', 'sa_comp'), default='sa_comp')
    ap.add_argument('--average-from', type=float, default=40.0)
    ap.add_argument('--until', type=float, default=60.0)
    ap.add_argument('--budget-s', type=float, default=280.0)
    ap.add_argument('--out', type=pathlib.Path)
    a = ap.parse_args()
    s, _, U = sp.make_solver(a.case, a.cells)
    c = pr.CASES[a.case]
    if c['p0'] is None:
        te = pr.T0 / (1 + 0.5 * (pr.G - 1) * c['mach'] ** 2)
        inlet = {'state': (c['pe'] / (pr.R * te),
                           c['mach'] * float(np.sqrt(pr.G * pr.R * te)), 0.0, c['pe'])}
    else:
        inlet = {'R': pr.R, 'P0': c['p0'], 'T0': pr.T0}
    t = resolve_gas_transport(gamma=pr.G, T_ref=pr.TA, gas_constant=pr.R,
                              cp=pr.G * pr.R / (pr.G - 1.0))
    js = vj.ViscousJetSolver(
        s.dom, ambient=s.ambient, inlet=inlet, R=pr.R, turbulence='sa',
        transport=native.GasTransport(
            gamma=t.gamma, T_ref=t.T_ref, mu_ref=t.mu_ref, cp=t.cp, prandtl=t.prandtl,
            prandtl_turbulent=t.prandtl_turbulent,
            viscosity_exponent=t.viscosity_exponent),
        wall_distance=wall_distance(s.dom), outlet_backflow='far_field',
        compressibility_c5=vj.SA_COMP_C5 if a.model == 'sa_comp' else 0.0)
    js.set_state(U)
    unit = pr.DE / np.sqrt(pr.G * pr.R * pr.TA)
    history, left = [], a.budget_s
    for q in (0.5, 1.0):          # iki yarı: oturma göstergesi
        r = js.advance(t_end=(a.average_from + q * (a.until - a.average_from)) * unit,
                       max_steps=10**9, cfl=0.7, ramp_steps=400, first_order_steps=200,
                       average_from=a.average_from * unit, time_budget_s=left)
        left -= r['runtime_s']
        if r['reason'] != 't_end':
            raise SystemExit(f"süre bütçesi bitti (t* = {r['time'] / unit:.1f}): hüküm yok")
        history.append(pr.axis_report(a.case, s, js.mean_sum()[1][..., :4]
                                      / r['mean_weight']))
    out = dict(case=a.case, model=a.model, cells=a.cells, steps=r['total_steps'],
               runtime_s=a.budget_s - left, verdict=sp.verdicts(a.case, history[-1]),
               history=history, flux_defect=r['flux_defect'], mu_ref=t.mu_ref)
    text = json.dumps(out, ensure_ascii=False)
    if a.out:
        a.out.write_text(text, encoding='utf-8')
    print(text)


if __name__ == '__main__':
    main()
