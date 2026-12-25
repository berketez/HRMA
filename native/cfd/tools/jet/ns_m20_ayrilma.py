# -*- coding: utf-8 -*-
"""P7'nin kökü: Mach 2 nozul p0/p_a 3,601'de içeride ayrılıyor mu, nerede?

Duvar `ns_m20_nozul.py`nin tasarımı (TM-84521 Şekil 4'ün ölçüleri). Çözücü 2B viskoz
(`AxisymSolver`), SST-2003m ve SA; kurulum A30'un ayrılma betiğininki (`sst_sinav`).
Alan nozul çıkışında biter, orada p_a dayatılır: dış jet çözülmez.

    PYTHONPATH=<build>/fast/site python native/cfd/tools/jet/ns_m20_ayrilma.py \
        <nozul.json> <çıktı.json> --model sst --ag 0 1
"""
import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT), str(ROOT / 'native/cfd/tools/sst_sinav'), str(pathlib.Path(__file__).parent)]
import numpy as np  # noqa: E402

import ayrilma as A  # noqa: E402
import lule_ortak as L  # noqa: E402
import motor as M  # noqa: E402
import ortak_sinav as O  # noqa: E402
import ns_m20_nozul as N  # noqa: E402

PA, NPR = 101325.0, 3.601
#: ağ → (eksenel çarpan, nj, ilk hücre [m], en büyük eksenel adım [m])
AG = {0: (0.7, 48, 4.0e-6, 1.6e-3), 1: (1.0, 64, 3.0e-6, 1.0e-3), 2: (1.0, 88, 2.0e-6, 0.7e-3)}


def tasinim(v):
    from dataclasses import replace
    import CoolProp.CoolProp as CP
    from hrma.cfd.gas_transport import resolve_gas_transport
    T = np.linspace(150.0, 293.0, 12)
    mu = np.array([CP.PropsSI('V', 'T', t, 'P', 1.0e5, 'Air') for t in T])
    n = float(np.polyfit(np.log(T), np.log(mu), 1)[0])
    tr = resolve_gas_transport(gamma=v['gamma'], T_ref=v['T0'], gas_constant=v['R'],
                               mu_ref=float(CP.PropsSI('V', 'T', v['T0'], 'P', 1.0e5, 'Air')),
                               cp=v['gamma'] * v['R'] / (v['gamma'] - 1.0))
    return replace(tr, viscosity_exponent=n)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('nozul')
    ap.add_argument('cikti', type=pathlib.Path)
    ap.add_argument('--model', nargs='+', default=['sst'])
    ap.add_argument('--ag', type=int, nargs='+', default=[0, 1])
    ap.add_argument('--butce', type=float, default=120.0)
    ap.add_argument('--tohum', type=float, default=4.2, help='ilk ayrılma tahmini x/r_t')
    ap.add_argument('--npr', type=float, default=NPR)
    a = ap.parse_args()
    q = json.loads(open(a.nozul).read())['q']
    A.RS = N.RT
    v = dict(r=lambda z: N.wall(z, q), z0=-N.INLET_LENGTH, zt=0.0, z1=N.XT, r_th=N.RT,
             P0=a.npr * PA, T0=N.T0, gamma=N.GAMMA, R=N.R_AIR)
    tr = tasinim(v)
    out = json.loads(a.cikti.read_text()) if a.cikti.exists() else []
    for model in a.model:
        vs = ay = None
        for no in a.ag:
            kat, nj, d1, dzm = AG[no]
            g, _ = M.egrilikli_ag(v, nj, d1, dz_maks=dzm, giris_dz=1e-4, kat=kat)
            dv = L.coz(v, tr, g, model, onceki=vs, butce=60.0, coupled=A.CEVRIM[model])
            vs = (g, dv)
            wv = L.duvar(v, tr, g, dv)
            d = L.coz(v, tr, g, model, Pb=PA, onceki=ay or A.tohum(v, PA, *vs, a.tohum),
                      butce=a.butce, coupled=A.CEVRIM[model],
                      options=dict(cfl_max=100.0, residual_growth=10.0, cfl_floor=1.0e-4))
            ay = (g, d)
            w = L.duvar(v, tr, g, d)
            back = np.flatnonzero((w['z'] > 0.02) & (w['tau'] < 0.0))
            xs = A.x_sep(w['z'] / N.RT, w['p'] / PA, wv['z'] / N.RT, wv['p'] / PA, bas_=1.5)
            o = dict(O.kunye(g, d, model, ag=no), npr=a.npr, tohum=a.tohum, seed_over_rt=a.tohum,
                     vakum=O.kunye(g, dv, model),
                     x_sep_m=None if xs is None else xs * N.RT,
                     x_sep_before_exit_De=None if xs is None else (N.XT - xs * N.RT) / N.D,
                     x_tau0_before_exit_De=(N.XT - w['z'][back[0]]) / N.D if len(back) else None,
                     yplus=float(np.interp(0.06, w['z'], w['yplus'])),
                     z=w['z'].tolist(), p_over_pa=(w['p'] / PA).tolist(), tau=w['tau'].tolist(),
                     p_vacuum_over_pa=(wv['p'] / PA).tolist())
            O.bas(o)
            out = [r for r in out if (r['model'], r['ag'], r['npr'], r['tohum']) != (model, no, a.npr, a.tohum)] + [o]
            a.cikti.write_text(json.dumps(out, default=float), encoding='utf-8')
            np.savez(a.cikti.with_name(f'ns_m20_alan_{model}_{no}.npz'), U=d['U'], Z=g.Z, R=g.R)


if __name__ == '__main__':
    main()
