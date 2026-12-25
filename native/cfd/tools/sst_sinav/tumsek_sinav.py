# -*- coding: utf-8 -*-
"""NASA TMR tümseği: üç iç içe ağ, SA ve SST-2003m (KABUL.md B1–B5).

    python native/cfd/tools/sst_sinav/tumsek_sinav.py --model sst

Düzen `tools/sst/tumsek.py`: tümsek, R = 10 m borunun iç yüzünde halkadır. Duvar x = 1,5'ten
2,5'e uzatılır (çıkışın p = p_∞ koşulu tümsekten uzak dursun; TMR'de orası simetri yoludur).
Kaba ve orta ağ ince ağın düğümlerinden ikişer atlayarak alınır (r = 2, tam iç içe).
"""
from __future__ import annotations

import argparse
import json
import os

import numpy as np

import ortak_sinav as O
import levha as V
import tumsek as T

XC = 2.5
NJ, D1 = 128, 2.0e-6


def eksenel_ince():
    z, h = [0.0], 1.0e-3
    while z[-1] < 1.5:                                  # ön kenarda sık, tümsekte 7,5 mm
        z.append(z[-1] + h)
        h = min(1.10 * h, 7.5e-3)
    while z[-1] < XC:
        z.append(z[-1] + h)
        h *= 1.06
    n = 4 * int(np.ceil((len(z) - 1) / 4))              # iki kez yarıya inebilsin
    s = np.interp(np.linspace(0, 1, n + 1), np.linspace(0, 1, len(z)), z)
    return s * XC / s[-1]


def ag(seviye):
    """0 kaba, 1 orta, 2 ince."""
    from hrma.cfd.grid_axisym import _geometric_spacings, build_grid_from_wall
    m = 2 ** (2 - seviye)
    z = eksenel_ince()[::m]
    dr = np.asarray(_geometric_spacings(NJ, D1 / T.RBORU)[0]) * T.RBORU
    dr = np.sort(dr)
    return build_grid_from_wall(z, T.RBORU - T.tumsek(z), NJ // m,
                                first_cell_m=float(dr[:m].sum()), stretch='geometric')


def kiyas(model, x, cf, cp):
    with open(f'{O.KOK}/data/cfd_dogrulama/tmr_tumsek.json', encoding='utf-8') as f:
        d = json.load(f)
    r = {}
    for ad, y in (('cf', cf), ('cp', cp)):
        t = d[ad][model]
        xr = np.array([q['x'] for q in t])
        o = np.array([0.5 * (q['cfl3d'] + q['fun3d']) for q in t])
        h = np.interp(xr, x, y)
        f = h / o - 1.0 if ad == 'cf' else h - o
        r[ad] = dict(x=xr.tolist(), basvuru=o.tolist(), hesap=h.tolist(), fark=f.tolist(),
                     rms=float(np.sqrt(np.mean(f ** 2))), enbuyuk=float(np.abs(f).max()))
    return r


def kos(model, seviye, onceki, butce, coupled, devam=False):
    from hrma.cfd.euler_core import prim_to_cons_axisym
    mod = O.native('fast')
    V.MU = V.RHO * V.UINF / T.RE
    V.W_INF = 1.0e-6 * V.RHO * V.A ** 2 / V.MU
    g = ag(seviye)
    b = np.ones((g.ni, g.nj))
    U0, ek = np.ascontiguousarray(prim_to_cons_axisym(V.RHO * b, V.UINF * b, 0 * b, V.P * b, V.GAM)), {}
    eski = O.yukle(f'tumsek_{model}_{seviye}') if devam else None
    if eski is not None:
        onceki = (g, eski)
    if onceki is not None:
        U0, ek = O.baslangic(*onceki, g, model)
    oran = 1.0 + 0.5 * (V.GAM - 1) * V.M ** 2
    s = mod.solver.AxisymSolver(g, gamma=V.GAM, R=V.R, P0=V.P * oran ** (V.GAM / (V.GAM - 1)),
                                T0=V.T * oran, Pb=V.P, boundary_order=2, viscous=V.viskoz(model))
    d = s.solve(U0, options=dict(tol_residual=1e-8, settle_tol=1e-8, max_residual_calls=2000000),
                coupled=dict(dict(sa_cfl=1e3 if model == 'sst' else 5.0, sa_steps=20, mean_steps=2,
                                  max_cycles=5000, tol_sa=1e-8), **coupled), time_budget_s=butce, **ek)
    x = 0.5 * (g.Z[1:, -1] + g.Z[:-1, -1])
    q = 0.5 * V.RHO * V.UINF ** 2
    cf, cp = d['wall_shear_Pa'] / q, (d['wall_pressure_Pa'] - V.P) / q
    rho_w = d['wall_pressure_Pa'] / (V.R * V.T)
    yp = rho_w * np.sqrt(np.abs(d['wall_shear_Pa']) / rho_w) * O.duvar_uzakligi(g)[:, -1] / V.MU
    o = O.kunye(g, d, model, seviye=seviye, yplus_maks=float(yp[x > 0.1].max()),
                cf_075=float(np.interp(0.75, x, cf)), cf_100=float(np.interp(1.0, x, cf)),
                kiyas=kiyas(model, x, cf, cp), x=x.tolist(), cf=cf.tolist(), cp=cp.tolist())
    O.sakla(f'tumsek_{model}_{seviye}', d)
    o['cf_rms'], o['cf_enbuyuk'] = o['kiyas']['cf']['rms'], o['kiyas']['cf']['enbuyuk']
    o['cp_enbuyuk'] = o['kiyas']['cp']['enbuyuk']
    O.bas(o)
    return g, d, o


def gci(k):
    from hrma.utils.gci import gci as G
    u = k[::-1]                                         # ince → kaba
    return {a: G([q['ni'] * q['nj'] for q in u], [q[a] for q in u]) for a in ('cf_075', 'cf_100')}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--model', choices=('sst', 'sa_neg'), default='sst')
    ap.add_argument('--seviye', type=int, nargs='+', default=[0, 1, 2])
    ap.add_argument('--butce', type=float, nargs='+', default=[40.0, 80.0, 170.0])
    ap.add_argument('--coupled', type=json.loads, default={})
    ap.add_argument('--devam', action='store_true', help='saklanan durumdan sürdür (A30_DURUM)')
    ap.add_argument('--ad')
    a = ap.parse_args()
    ad_ = a.ad or f'tumsek_{a.model}.json'
    onceki, k = None, []
    if a.devam and os.path.exists(os.path.join(O.CIKTI, ad_)):
        k = O.oku(ad_)['aglar']
    for sv, bt in zip(a.seviye, a.butce):
        g, d, o = kos(a.model, sv, onceki, bt, a.coupled, a.devam)
        onceki = (g, d)
        k = [q for q in k if q['seviye'] != sv] + [o]
        k.sort(key=lambda q: q['seviye'])
        O.yaz(a.ad or f'tumsek_{a.model}.json', dict(aglar=k, coupled=a.coupled))
    if len(k) == 3:
        r = gci(k)
        print(r)
        O.yaz(a.ad or f'tumsek_{a.model}.json', dict(aglar=k, coupled=a.coupled, gci=r))


if __name__ == '__main__':
    main()
