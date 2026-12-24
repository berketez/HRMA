# -*- coding: utf-8 -*-
"""PLUM_KABUL.md K1–K3, C++ çok bloklu sürücüyle (``solver.JetSolver``).

    PYTHONPATH=<build>/fast/site python native/cfd/tools/surucu_plum_kabul.py \
        K1 --cells 16 [--until 80] [--out sonuc.json]

Vaka, ızgara, başlangıç, CFL rampası ve ölçüm işlevleri ``mb_plume_run.py``'nin
AYNISIDIR (oradan içe aktarılır); değişen tek şey döngünün C++'ta olmasıdır.
Ölçüt ve tolerans PLUM_KABUL.md §3'tür; sonuç görülmeden kilitlenmiştir ve
burada değiştirilmez.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import numpy as np  # noqa: E402

import mb_plume_run as pr  # noqa: E402
from hrma.cfd import euler_core as ec  # noqa: E402

native = pr.native
#: PLUM_KABUL.md §3 (beklenen, tolerans); 'mutlak' D_e cinsinden.
CRITERIA = {
    'K1': [('x_mach_disk', 2.9, 0.10, 'bağıl')],
    'K2': [('dip1', 0.37, 0.10, 'mutlak'), ('cell1', 1.44, 0.10, 'bağıl'),
           ('cell2', 1.29, 0.10, 'bağıl')],
    'K3': [('cell1', 2.42, 0.15, 'bağıl'), ('cell2', 2.42, 0.15, 'bağıl')],
}


def make_solver(case, cells, band='hllc', backflow='far_field'):
    """(oracle sürücüsü, JetSolver, başlangıç alanı).

    ``backflow='far_field'``: mb_oracle ile aynı çıkış koşulu (kâhin kıyası).
    """
    s, U = pr.build(case, cells)
    c = pr.CASES[case]
    if c['p0'] is None:
        te = pr.T0 / (1 + 0.5 * (pr.G - 1) * c['mach'] ** 2)
        inlet = {'state': (c['pe'] / (pr.R * te),
                           c['mach'] * np.sqrt(pr.G * pr.R * te), 0.0, c['pe'])}
    else:
        inlet = {'R': pr.R, 'P0': c['p0'], 'T0': pr.T0}
    js = native.solver.JetSolver(s.dom, gamma=pr.G, ambient=s.ambient,
                                 inlet=inlet, shock_band_flux=band,
                                 outlet_backflow=backflow)
    U = [np.ascontiguousarray(u) for u in U]
    js.set_state(U)
    return s, js, U


def verdicts(case, rep):
    """Ölçüt başına (ölçülen, beklenen, geçti mi)."""
    value = {'x_mach_disk': rep['x_mach_disk']}
    dips, cells = rep['dips'], rep['cells']
    value['dip1'] = dips[0][0] if dips else None
    value['cell1'] = cells[0] if len(cells) > 0 else None
    value['cell2'] = cells[1] if len(cells) > 1 else None
    out = {}
    for name, want, tol, kind in CRITERIA[case]:
        v = value[name]
        band = tol * (want if kind == 'bağıl' else 1.0)
        out[name] = {'measured': v, 'expected': want, 'tolerance': band,
                     'pass': v is not None and abs(v - want) <= band}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('case', choices=sorted(pr.CASES))
    ap.add_argument('--cells', type=int, default=16)
    ap.add_argument('--cfl', type=float, default=0.7)
    ap.add_argument('--average-from', type=float, default=40.0)
    ap.add_argument('--until', type=float, default=80.0)
    ap.add_argument('--band', default='hllc')
    ap.add_argument('--backflow', default='far_field',
                    choices=('far_field', 'impedance'))
    ap.add_argument('--length', type=float,
                    help='jet boyu / D_e (duyarlılık; varsayılan vakanınki)')
    ap.add_argument('--out', type=pathlib.Path)
    a = ap.parse_args()
    if a.length:
        pr.CASES[a.case]['length'] = a.length
    s, js, _ = make_solver(a.case, a.cells, a.band, a.backflow)
    unit = pr.DE / np.sqrt(pr.G * pr.R * pr.TA)
    history = []
    marks = np.linspace(a.average_from, a.until, 5)
    r = None
    for t in marks:      # ortalamanın oturması dört ara kayıtla izlenir
        r = js.advance(t_end=t * unit, max_steps=10**9, cfl=a.cfl,
                       cfl_start=0.3, ramp_steps=400, first_order_steps=200,
                       average_from=a.average_from * unit)
        w = [ec.cons_to_prim_axisym(u, pr.G) for u in js.state()]
        row = {'t_star': js_time(r, unit), 'steps': r['total_steps'],
               'runtime_s': r['runtime_s'],
               'instant': pr.axis_report(a.case, s, w[1])}
        if r['mean_weight'] > 0.0:
            m = js.mean_sum()[1] / r['mean_weight']
            row['mean'] = pr.axis_report(a.case, s, m)
        history.append(row)
    f = js.residual()
    last = history[-1]
    judged = last['instant'] if a.case == 'K1' else last['mean']
    out = {'case': a.case, 'cells': a.cells, 'band': a.band,
           'backflow': a.backflow,
           'length_over_De': pr.CASES[a.case]['length'],
           'cell_count': int(sum(x.shape[0] * x.shape[1] for x in w)),
           'steps': r['total_steps'],
           'runtime_s': sum(h['runtime_s'] for h in history),
           'mass_in': f['mass_in'], 'mass_exit': f['mass_exit'],
           'flux_defect': list(f['flux_defect']),
           'p_min_over_pa': float(min(x[..., 3].min() for x in w) / pr.PA),
           'verdict': verdicts(a.case, judged), 'history': history,
           'build': native.build_info()['build'], 'load': (os.getloadavg()[0] if hasattr(os, 'getloadavg') else None)}
    out['us_per_cell_step'] = 1e6 * out['runtime_s'] / (
        out['steps'] * out['cell_count'])
    text = json.dumps(out, ensure_ascii=False)
    if a.out:
        a.out.write_text(text, encoding='utf-8')
    print(text)


def js_time(r, unit):
    return r['time'] / unit


if __name__ == '__main__':
    main()
