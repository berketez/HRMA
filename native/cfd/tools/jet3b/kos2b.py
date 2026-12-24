# -*- coding: utf-8 -*-
"""Aynı vakalar 2B eksenel simetrik sürücüyle (``solver.JetSolver``).

    PYTHONPATH=<build>/fast/site python native/cfd/tools/jet3b/kos2b.py \
        ns_m10_b100 --cells 15 --out D

Ağ ve sınırlar ``mb_plume_run.build``'indir; vaka, jet boyu ve ortalama
penceresi 3B koşuyla aynıdır (``vakalar.SETUP``).
"""

import argparse
import pathlib
import time

import numpy as np

import vakalar as v
import mb_plume_run as pr
import surucu_plum_kabul as sp

pl = v.pl


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('case', choices=sorted(v.SETUP))
    ap.add_argument('--cells', type=int, default=15)
    ap.add_argument('--out', type=pathlib.Path, required=True)
    a = ap.parse_args()
    s, (p0, T0, st) = v.SETUP[a.case], v.flow(a.case)
    pr.CASES['A16'] = dict(p0=p0, length=s['length'], far=v.FAR,
                           mach=st and st[0], pe=st and st[1])
    old, js, _ = sp.make_solver('A16', a.cells)
    t0, t1 = s['average']
    start = time.perf_counter()
    r = js.advance(t_end=t1 * v.UNIT, max_steps=10**9, cfl=0.7, cfl_start=0.2,
                   ramp_steps=400, first_order_steps=200,
                   average_from=t0 * v.UNIT)
    m = js.mean_sum()[1] / r['mean_weight']          # jet bloğu, ilkel
    g = old.grids[1]
    x = (g.z_centers[:, 0] - g.Z[0, 0]) / v.DE
    p, mach = m[:, 0, 3] / v.PA, m[:, 0, 1] / np.sqrt(
        v.GAMMA * m[:, 0, 3] / m[:, 0, 0])
    dips, peaks = pl.extrema(x, p, prominence=0.05, x_max=s['length'] - 0.4)
    f = js.residual()
    out = {'case': a.case, 'cells_per_radius': a.cells,
           'steps': r['total_steps'], 'runtime_s': time.perf_counter() - start,
           'mass_in': f['mass_in'], 'mass_exit': f['mass_exit'],
           'mean': {'dips': np.round(dips, 4).tolist(),
                    'peaks': np.round(peaks, 4).tolist(),
                    'cells_dip': np.round(np.diff([q[0] for q in dips]), 4).tolist(),
                    'mach_disk': pl.mach_disk(x, mach)},
           'axis': {'x_De': np.round(x, 5).tolist(),
                    'p_pa': np.round(p, 5).tolist(),
                    'mach': np.round(mach, 5).tolist()}}
    v.dump(a.out / f'{a.case}_2b_n{a.cells}.json', out)
    print(a.case, out['steps'], round(out['runtime_s'], 1), out['mean'])


if __name__ == '__main__':
    main()
