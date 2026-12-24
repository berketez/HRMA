# -*- coding: utf-8 -*-
"""Jetin ilk şok hücresi zaman penceresine ne kadar bağlı? (2B Euler, art arda pencereler.)

    PYTHONPATH=<build>/fast/site python native/cfd/tools/jet/pencere_2b.py sivi --cells 10 --until 400 --out D
    … pencere_2b.py ns_m10_b100 --cells 15 --until 120 --window 20 --out D

``sivi``: HRMA sıvı örneği, 0 km (``jet3b/sivi_jet.py``nin 2B kurulumu); zaman D_e/u_e.
Soğuk hava vakaları ``jet3b/vakalar.py``; zaman D_e/a_a. Her satır bir pencerenin ortalamasıdır.
"""
import argparse
import json
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT), str(ROOT / 'native/cfd/tools/jet3b'), str(ROOT / 'native/cfd/tools')]
import numpy as np  # noqa: E402

import vakalar as v  # noqa: E402

pl = v.pl


def sivi(cells, lip_cells):
    import jet_sivi as jet
    import sivi_jet as sj
    jet.LIP_CELLS = lip_cells
    _, gas, pa, _, _, tf, m_e = sj.common(0.0)
    lam = jet.fully_expanded(dict(gamma=gas['gamma'], P0=gas['P0']), pa, m_e)[2]
    jet.CELLS_IN_JET, jet.FAR_PER_CELL = sj.LENGTH / lam, sj.FAR / lam
    k, dom, js, _, info = jet.build(0.0, cells)

    def axis(m):
        z, mach, p = jet.axis_line(dom, k, [q[..., :6] for q in m], info['D_exit_m'])
        return z, p / pa
    return js, tf / sj.LENGTH, axis, 1.0, 0.1, sj.LENGTH - 0.4


def soguk(case, cells):
    import mb_plume_run as pr
    import surucu_plum_kabul as sp
    s, (p0, _, st) = v.SETUP[case], v.flow(case)
    pr.CASES['G8'] = dict(p0=p0, length=s['length'], far=v.FAR, mach=st and st[0], pe=st and st[1])
    old, js, _ = sp.make_solver('G8', cells)
    g = old.grids[1]
    x = (g.z_centers[:, 0] - g.Z[0, 0]) / v.DE
    return js, v.UNIT, lambda m: (x, m[1][:, 0, 3] / v.PA), 0.0, 0.05, s['length'] - 0.4


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('case')
    ap.add_argument('--cells', type=int, default=10)
    ap.add_argument('--lip-cells', type=int, default=2)
    ap.add_argument('--first', type=float, default=40.0, help='ilk pencerenin başı')
    ap.add_argument('--window', type=float, default=20.0)
    ap.add_argument('--until', type=float, default=400.0)
    ap.add_argument('--out', type=pathlib.Path, required=True)
    a = ap.parse_args()
    js, unit, axis, x_min, prominence, x_max = (
        sivi(a.cells, a.lip_cells) if a.case == 'sivi' else soguk(a.case, a.cells))
    at, w0, before, rows, t0 = a.first, 0.0, None, [], time.time()
    while at < a.until - 1e-9:
        at += a.window
        first = before is None
        r = js.advance(t_end=at * unit, max_steps=10 ** 9, cfl=0.7, cfl_start=0.14 if first else 0.7,
                       ramp_steps=1000 if first else 1, first_order_steps=400 if first else 0,
                       average_from=a.first * unit)
        s, w = [np.array(m) for m in js.mean_sum()], r['mean_weight']
        before = before or [np.zeros_like(m) for m in s]
        x, p = axis([(q - b) / (w - w0) for q, b in zip(s, before)])
        before, w0 = s, w
        dips, peaks = pl.extrema(x, p, prominence=prominence, x_min=x_min, x_max=x_max)
        rows.append({'to': at, 'dips': np.round(dips, 4).tolist(), 'peaks': np.round(peaks, 4).tolist()})
        print(at, rows[-1]['dips'][:2], rows[-1]['peaks'][:2], f'{time.time() - t0:.0f} s', flush=True)
    path = a.out / f'pencere_{a.case}_{a.cells}_{a.lip_cells}.json'
    path.write_text(json.dumps({'case': a.case, 'cells': a.cells, 'lip_cells': a.lip_cells,
                                'window': a.window, 'first': a.first, 'rows': rows}), encoding='utf-8')


if __name__ == '__main__':
    main()
