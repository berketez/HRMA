# -*- coding: utf-8 -*-
"""En ince ağda viskozsuz Newton: takılınca CFL tavanını indirip sürdürme (KABUL.md N1, N2).

    python native/cfd/tools/duvar_isisi/ince_ag.py --indirme 3 --vaka back cuffel sivi kati

Ağlar C1'in takılan ağlarıdır (`dogrulama/lule.py`); katı: ürünün ağ kuralı, 240×48.
"""
from __future__ import annotations

import argparse
import json

import numpy as np

import back as B
import motor_isi as MI
import lule as LL

VAKA = dict(back=('polyline', 0.0), cuffel=('polyline', 0.0), sivi=('c2', 3.0))


def kos(ad, kat, indirme, butce):
    from hrma.cfd.steady import _isentropic_initial_state
    mod = B.O.native('fast')
    if ad == 'kati':
        from hrma.cfd.grid_axisym import build_grid_from_wall, nozzle_axial_stations
        with open(MI.VERI + 'solid.json', encoding='utf-8') as f:
            p = np.array(json.load(f)['nozzle_contour']['points'], float)
        v = MI.motor('kati')[0]
        z, r = nozzle_axial_stations(p[:, 0], p[:, 1], 60 * kat, wall_curve='c2')
        g = build_grid_from_wall(z, r, 12 * kat)
    else:
        egri, sik = VAKA[ad]
        v = LL.vaka(ad, egri)
        g, _ = LL.ag(v, 8 * kat, 12 * kat, sik=sik)
    s = mod.solver.AxisymSolver(g, gamma=v['gamma'], R=v['R'], P0=v['P0'], T0=v['T0'], boundary_order=2)
    U = np.ascontiguousarray(_isentropic_initial_state(g, v['P0'], v['T0'], v['gamma'], v['R'])[0])
    d = s.solve(U, options=dict(tol_residual=1e-8, settle_tol=1e-8, max_steps=4000, max_residual_calls=100000,
                                max_reliefs=indirme), time_budget_s=butce)
    p = (v['gamma'] - 1) * (d['U'][..., 3] - 0.5 * (d['U'][..., 1] ** 2 + d['U'][..., 2] ** 2) / d['U'][..., 0])
    w = np.stack([d['U'][..., 0], d['U'][..., 1] / d['U'][..., 0], p], -1)
    b = 1.5 * w[-1] - 0.5 * w[-2]
    itki = float(np.sum((b[:, 2] + b[:, 0] * b[:, 1] ** 2) * g.face_i[-1, :, 0]))
    return dict(vaka=ad, ni=g.ni, nj=g.nj, max_reliefs=indirme, neden=d['reason'], kalinti=d['residual'],
                indirme=d['cfl_reliefs'], cagri=d['residual_calls'], sure_s=d['runtime_s'],
                # izleme penceresi boşsa debi de boş
                debi=float(d['monitors'][1][-1]) if len(d['monitors'][1]) else None, itki=itki,
                son_ret=d['last_rejection'][:120])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--vaka', nargs='+', default=['back', 'cuffel', 'sivi', 'kati'])
    ap.add_argument('--kat', type=int, nargs='+', default=[4, 8], help='×(64, 12); katı ×(60, 12)')
    ap.add_argument('--indirme', type=int, nargs='+', default=[0, 3])
    ap.add_argument('--butce', type=float, default=200.0)
    a = ap.parse_args()
    k = []
    for ad in a.vaka:
        for kat in a.kat:
            if ad == 'kati' and kat > 4:
                continue
            for r in a.indirme:
                if r == 0 and kat == 8:
                    continue                        # C1 ölçtü (c1_lule_euler_*.json): takılıyor
                k.append(kos(ad, kat, r, a.butce))
                print(json.dumps(k[-1]), flush=True)
                B.yaz('ince_ag.json', k)


if __name__ == '__main__':
    main()
