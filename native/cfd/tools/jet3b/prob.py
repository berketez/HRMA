# -*- coding: utf-8 -*-
"""Statik basınç probunun sayısal deneyi (olcut_plume3d.json P5).

Prob (NASA TM-84521 Şekil 2) sonik jetin eksenine konur, ucu adım adım
gezdirilir; ölçüm deliğinin (uçtan 4,890 mm) okuduğu yüzey basıncı UÇ konumuna
göre yazılır, raporun grafiği gibi. Euler: prob sınır tabakası yok; alan 1,6 d
uzunlukta ve kararlı çözülür (ilk hücre; karışım tabakası burada kararsız değil).

    PYTHONPATH=<build>/fast/site python native/cfd/tools/jet3b/prob.py \
        --tips -0.2,0.1,0.4 --out D/prob.json [--no-probe]
"""

import argparse
import json
import pathlib
import time

import numpy as np

import vakalar as v
from hrma.cfd3d import cases_sideload as sl

import hrma_cfd_native as native

pl = v.pl


#: Laminer prob koşusu: duvar hücresi [m]. Uca 5 mm uzaklıkta laminer tabaka
#: ~0,07 mm (δ = 5x/√Re, Re ≈ 3e5): 10'dan çok hücre.
H_WALL_LAMINAR = 4.0e-6


def run(tip_d, d_m, npr, with_probe, tol, budget, laminar=False):
    g, R = v.GAMMA, v.R_AIR
    contour = pl.sonic_contour(0.5 * d_m)
    extra = dict(h_wall=H_WALL_LAMINAR, growth=1.2) if laminar else {}
    mesh = pl.probe_mesh(contour, tip_d * d_m, with_probe=with_probe, **extra)
    p0 = npr * v.PA
    pl.set_conditions(mesh, gamma=g, R=R, p_ambient=v.PA, T_ambient=v.TA,
                      p0=p0, T0=v.TA)
    t = v.TA / 1.05
    p = p0 / pl.pressure_ratio(0.5, g)
    U = pl.initial_state(mesh, gamma=g, R=R, p_ambient=v.PA, T_ambient=v.TA,
                         inside=lambda x, r: (p / (R * t), 0.5 * np.sqrt(
                             g * R * t), 0.0, p))
    port = tip_d * d_m + pl.PROBE['port_mm'] * 1e-3
    ref = {'rho': v.PA / (R * v.TA), 'a': float(np.sqrt(g * R * v.TA)),
           'length': d_m}

    def reading(U):
        line = pl.inner_line(mesh, [pl.primitive(u, g) for u in U], g)
        return line, float(np.interp(port, line[0], line[1]) / v.PA)

    # Açık adımla başlangıç geçicisi, birinci mertebe Newton, sonra ikinci.
    first = native.e3.Euler3D(mesh, gamma=g, R=R, limiter='first_order',
                              reference=ref)
    U = first.advance(U, 1000, cfl=0.5, cfl_start=0.1, ramp_steps=300)['U']
    base = dict(settle_tol=1.0, linear_stall=0.6)
    r1 = first.solve_steady(U, dict(base, cfl_max=1e4, tol_residual=1e-3,
                                    max_steps=400, max_residual_calls=8000),
                            time_budget_s=90.0)
    if laminar:
        # Yalnız prob yüzeyi kaymaz; nozul duvarı Euler koşusundaki gibi kaygan.
        for patch in mesh['patches']:
            if patch['name'] == 'probe':
                patch['kind'], patch['params'] = 'noslip_adiabatic', {}
        air = {k: q for k, q in sl.AIR.items() if k != 'prandtl_turbulent'}
        core = native.ns3.NavierStokes3D(
            mesh, gamma=g, R=R, viscous=dict(air, turbulent=False),
            limiter='van_albada', shock_sensor='continuous', reference=ref)
    else:
        core = native.e3.Euler3D(mesh, gamma=g, R=R, limiter='van_albada',
                                 shock_sensor='continuous', reference=ref)
    r2 = core.solve_steady(r1['U'], dict(
        base, cfl_max=1e3, tol_residual=tol, gmres_max_iterations=60,
        max_steps=900, max_residual_calls=30000), time_budget_s=budget)
    line, p_port = reading(r2['U'])
    return mesh, line, {'port_p_pa': p_port, 'first_order_p_pa': reading(r1['U'])[1],
                        'converged': bool(r2['converged']), 'reason': r2['reason'],
                        'residual': float(r2['residual']),
                        'residual_calls': int(r2['residual_calls'])}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tips', required=True)
    ap.add_argument('--case', default='ns_m10_b100')
    ap.add_argument('--no-probe', action='store_true')
    ap.add_argument('--laminar', action='store_true')
    ap.add_argument('--tol', type=float, default=1e-5)
    ap.add_argument('--budget-s', type=float, default=120.0)
    ap.add_argument('--out', type=pathlib.Path, required=True)
    a = ap.parse_args()
    c = v.CRITERIA['vakalar'][a.case]
    d = c['d_mm'] * 1e-3
    data = json.loads(a.out.read_text()) if a.out.exists() else {
        'case': a.case, 'npr': c['npr'], 'd_mm': c['d_mm'], 'rows': []}
    for tip in map(float, a.tips.split(',')):
        t0 = time.time()
        mesh, line, sol = run(tip, d, c['npr'], not a.no_probe, a.tol,
                              a.budget_s, a.laminar)
        row = {'tip_over_d': tip, 'with_probe': not a.no_probe,
               'laminar': a.laminar,
               'port_over_d': tip + c['d_mm'] ** -1 * pl.PROBE['port_mm'],
               **sol,
               'cells': mesh['meta']['cells_plane'], 'seconds': time.time() - t0,
               'line': {'x_d': np.round(line[0] / d, 5).tolist(),
                        'p_pa': np.round(line[1] / v.PA, 5).tolist(),
                        'mach': np.round(line[2], 5).tolist()}}
        data['rows'].append(row)
        v.dump(a.out, data)
        print({k: row[k] for k in ('tip_over_d', 'with_probe', 'port_p_pa',
                                   'converged', 'residual', 'seconds')}, flush=True)


if __name__ == '__main__':
    main()
