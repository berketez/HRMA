# -*- coding: utf-8 -*-
"""A30 için hazır koşu: TMR "2D Bump-in-channel", SST-2003m ve SA.

    python native/cfd/tools/sst/tumsek.py --model sst --seviye 0 1 2 --out tumsek_sst.json

Vaka (tmbwg.github.io/turbmodels/bump.html, 23 Ara 2026'da okundu): M = 0,2; Re = 3·10⁶
(L = 1 m); duvar x ∈ [0; 1,5], y = 0,05·sin⁴(πx/0,9 − π/3), 0,3 ≤ x ≤ 1,2. Üst sınır
y = 5 simetri. Çözücü eksenel simetriktir: tümsek, R = 10 m'lik borunun İÇ yüzünde
halkadır (kesit daralması 2·0,05/10 = %1, TMR kanalındaki 0,05/5 ile aynı).
Ön kenar girişte; TMR'de ondan önce 25 birim simetri yolu vardır (fark ölçülmeli).

BAŞVURU: Bump/SST/cf_convergence_sst.dat ve cf_bump_sst.dat, CFL3D 1409×641, SSTm.
KABUL ÖLÇÜTÜ BURADA YOKTUR: A30 koşumdan önce yazar.
"""
from __future__ import annotations

import argparse
import json

import numpy as np

import levha as V

XL, RBORU, RE = 1.5, 10.0, 3.0e6
TMR = [(9.934049100e-02, 4.045591224e-03), (1.998037994e-01, 3.516500117e-03),
       (3.011947274e-01, 3.091301769e-03), (3.993840814e-01, 2.524211071e-03),
       (4.999292195e-01, 2.759580500e-03), (6.001648307e-01, 4.374567885e-03),
       (0.6321975, 0.506227138e-02), (6.978118420e-01, 6.088055205e-03),
       (0.75, 0.584823033e-02), (7.984845638e-01, 4.648808390e-03),
       (0.8678025, 0.248941756e-02), (8.998351693e-01, 1.792735304e-03),
       (1.000070810e+00, 1.209868351e-03), (1.100615978e+00, 1.869263477e-03),
       (1.198805213e+00, 2.418610035e-03), (1.300196171e+00, 2.574328799e-03),
       (1.400659561e+00, 2.632095711e-03)]
SEVIYE = {0: (45, 36, 8e-3, 8e-6), 1: (90, 72, 4e-3, 4e-6), 2: (180, 108, 2e-3, 2e-6)}


def tumsek(x):
    y = 0.05 * np.sin(np.pi * x / 0.9 - np.pi / 3.0) ** 4
    return np.where((x >= 0.3) & (x <= 1.2), y, 0.0)


def ag(seviye):
    from hrma.cfd.grid_axisym import build_grid_from_wall
    ni, nj, dz, dr = SEVIYE[seviye]
    z = [0.0]
    h, hmax = dz, 1.5 * XL / ni                       # ön kenarda sık, sonra düzgün
    while z[-1] < XL:
        z.append(z[-1] + h)
        h = min(1.15 * h, hmax)
    z = np.array(z) * XL / z[-1]
    return build_grid_from_wall(z, RBORU - tumsek(z), nj, first_cell_m=dr, stretch='geometric')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--model', choices=('sst', 'sa_neg'), default='sst')
    ap.add_argument('--seviye', type=int, nargs='+', default=[0, 1, 2])
    ap.add_argument('--sinir', type=int, default=2)
    ap.add_argument('--scheme', default='upwind1')
    ap.add_argument('--budget', type=float, default=270.0)
    ap.add_argument('--coupled', type=json.loads, default={})
    ap.add_argument('--out')
    a = ap.parse_args()
    from hrma.cfd.euler_core import prim_to_cons_axisym
    mod = V.native('fast')
    V.MU = V.RHO * V.UINF / RE                         # Re = 3e6: μ ve ω_∞ yeniden kurulur
    V.W_INF = 1.0e-6 * V.RHO * V.A ** 2 / V.MU
    oran = 1.0 + 0.5 * (V.GAM - 1) * V.M ** 2
    doc, bas = [], None
    for sv in a.seviye:
        g = ag(sv)
        b = np.ones((g.ni, g.nj))
        U0 = np.ascontiguousarray(prim_to_cons_axisym(V.RHO * b, V.UINF * b, 0 * b, V.P * b, V.GAM))
        s = mod.solver.AxisymSolver(g, gamma=V.GAM, R=V.R, P0=V.P * oran ** (V.GAM / (V.GAM - 1)),
                                    T0=V.T * oran, Pb=V.P, boundary_order=a.sinir,
                                    viscous=V.viskoz(a.model, a.scheme))
        ek = {}
        if bas is not None:                            # (x, duvardan uzaklık) ara değeri
            gk, d = bas
            uz = lambda q: 0.5 * (q.R[1:, -1] + q.R[:-1, -1])[:, None] - q.r_centers  # noqa: E731
            from scipy.interpolate import RegularGridInterpolator as RI
            yk = np.log(uz(gk)[0])[::-1]
            pts = np.stack([np.clip(g.z_centers, gk.z_centers[0, 0], gk.z_centers[-1, 0]),
                            np.clip(np.log(uz(g)), yk[0], yk[-1])], -1)
            ara = lambda x: np.ascontiguousarray(                                     # noqa: E731
                RI((gk.z_centers[:, 0], yk), x[:, ::-1])(pts))
            U0 = np.ascontiguousarray(np.stack([ara(d['U'][..., q]) for q in range(4)], -1))
            ek = (dict(k=ara(d['k']), omega=np.exp(ara(np.log(d['omega'])))) if a.model == 'sst'
                  else dict(nu_tilde=np.ascontiguousarray(np.maximum(ara(d['nu_tilde']), 0.0))))
        d = s.solve(U0, options=dict(tol_residual=1e-8, max_residual_calls=2000000),
                    coupled=dict(dict(sa_cfl=1e3 if a.model == 'sst' else 5.0, mean_steps=2,
                                      max_cycles=5000), **a.coupled), time_budget_s=a.budget, **ek)
        x = 0.5 * (g.Z[1:, -1] + g.Z[:-1, -1])
        cf = d['wall_shear_Pa'] / (0.5 * V.RHO * V.UINF ** 2)
        r = np.array(TMR)
        fark = np.interp(r[:, 0], x, cf) / r[:, 1] - 1.0
        o = dict(model=a.model, seviye=sv, ni=g.ni, nj=g.nj, reason=d['reason'], residual=d['residual'],
                 turbulans_kalintisi=[d['k_residual'], d['omega_residual']] if a.model == 'sst'
                 else [d['sa_residual']], cevrim=len(d['cycles']), sure_s=d['runtime_s'],
                 fark_TMR={f'{q:.3g}': float(w) for q, w in zip(r[:, 0], fark)})
        print(json.dumps(o), flush=True)
        doc.append(dict(o, x=x.tolist(), cf=cf.tolist(),
                        cp=((d['wall_pressure_Pa'] - V.P) / (0.5 * V.RHO * V.UINF ** 2)).tolist()))
        bas = (g, d)
        if a.out:
            with open(a.out, 'w', encoding='utf-8') as f:
                json.dump(doc, f, ensure_ascii=False, indent=1)


if __name__ == '__main__':
    main()
