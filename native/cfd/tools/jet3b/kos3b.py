# -*- coding: utf-8 -*-
"""3B dilim jet koşusu (soğuk hava vakaları).

    PYTHONPATH=<build>/fast/site python native/cfd/tools/jet3b/kos3b.py \
        ns_m10_b100 --n-core 12 --out D [--budget-s 280]
"""

import argparse
import os
import pathlib

import numpy as np

import vakalar as v
from hrma.cfd3d.mesh3d import cell_count

import hrma_cfd_native as native

pl = v.pl


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('case', choices=sorted(v.SETUP))
    ap.add_argument('--n-core', type=int, default=12)
    ap.add_argument('--sector', type=int, default=6)
    ap.add_argument('--budget-s', type=float, default=1500.0)
    ap.add_argument('--out', type=pathlib.Path, required=True)
    a = ap.parse_args()
    mesh, U = v.build(a.case, a.n_core, a.sector)
    t0, t1 = (q * v.UNIT for q in v.SETUP[a.case]['average'])
    r = pl.march(native, mesh, U, gamma=v.GAMMA, R=v.R_AIR, t_end=t1,
                 average_from=t0, time_budget_s=a.budget_s,
                 progress=lambda f, n, s: print(f'{f:.3f} adım {n} {s:.0f} s',
                                                flush=True))
    kw = dict(gamma=v.GAMMA, p_ambient=v.PA)
    now = [pl.primitive(u, v.GAMMA) for u in r['U']]
    out = {'case': a.case, 'n_core': a.n_core, 'sector': a.sector,
           'cells': int(cell_count(mesh)), 'meta': {
               k: q for k, q in mesh['meta'].items() if k != 'validation'},
           'reason': r['reason'], 't_star': r['time_s'] / v.UNIT,
           'steps': r['steps'], 'runtime_s': r['runtime_s'],
           'average_t_star': [t0 / v.UNIT, r['time_s'] / v.UNIT],
           'mass_in_kg_s': r['mass_in_kg_s'], 'patch_flux': r['patch_flux'],
           'instant': pl.shock_cells(mesh, now, **kw),
           'build': native.build_info()['build'], 'load': (os.getloadavg()[0] if hasattr(os, 'getloadavg') else None)}
    if r['mean'] is not None and r['reason'] == 't_end':
        out['mean'] = pl.shock_cells(mesh, r['mean'], **kw)
        out['second_half'] = pl.shock_cells(mesh, r['second_half_mean'], **kw)
        x, p, m = pl.axis_line(mesh, r['mean'], v.GAMMA)
        out['axis'] = {'x_De': np.round(x, 5).tolist(),
                       'p_pa': np.round(p / v.PA, 5).tolist(),
                       'mach': np.round(m, 5).tolist()}
        # Çevresel yayılım: aynı (i, j) halkasında ortalama basıncın genliği.
        out['azimuth_spread'] = {
            b['name']: float(np.ptp(q[4], axis=-1).max() / v.PA)
            for b, q in zip(mesh['blocks'], r['mean']) if '_a0' in b['name']}
    stem = f'{a.case}_n{a.n_core}'
    v.dump(a.out / f'{stem}.json', out)
    np.savez_compressed(a.out / f'{stem}.npz', **{
        f'{k}{i}': q.astype(np.float32) for i in range(len(now))
        for k, q in (('u', now[i]), ('m', (r['mean'] or now)[i]))})
    print({k: out[k] for k in ('case', 'cells', 'reason', 'steps', 'runtime_s')},
          out.get('mean', out['instant']))


if __name__ == '__main__':
    main()
