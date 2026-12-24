# -*- coding: utf-8 -*-
"""P7: ayrılma yerinin jetin şok hücrelerine etkisi (2B Euler, zaman ortalaması).

Üç koşu, aynı ağ boyu ve pencere: (a) nozul tam (sürtünmesiz çözüm ayrılamaz), (b, c) nozul
sürtünmeli çözümün ayrılma yerinde kesilmiş: akış oradan serbest jet olarak çıkar. Konumlar
hep GERÇEK çıkıştan. Kesme bir yaklaşıklıktır: ayrılan jetin çevresindeki duvar ve sınır tabakanın
kalınlığı yoktur; yalnız "şokun kökü yukarı kayınca hücreler ne kadar kayar"ı ölçer.

    PYTHONPATH=<build>/fast/site python native/cfd/tools/jet/ns_m20_jet.py <nozul.json> <çıktı.json> \
        --cut 0 0.297 0.379 --cells 15
"""
import argparse
import json
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT), str(ROOT / 'native/cfd/tools'), str(ROOT / 'native/cfd/tools/jet3b'),
                str(pathlib.Path(__file__).parent)]
import numpy as np  # noqa: E402

import hrma_cfd_native as native  # noqa: E402
import mb_plume_run as pr  # noqa: E402
import ns_m20_nozul as N  # noqa: E402
import vakalar as v  # noqa: E402
from hrma.cfd3d.run3d import isentropic_mach  # noqa: E402

mb, pl = native.multiblock, v.pl
G, R, PA, TA = N.GAMMA, N.R_AIR, 101325.0, 293.0
#: Deney (olcut_plume3d.json, prob ucu) → ölçüm deliği konumu.
KAYMA = pl.PROBE['port_mm'] / 49.89


def deney():
    c = v.CRITERIA['vakalar']['ns_m20_b110']
    return {'peaks': [q + KAYMA for q in c['tepeler_uc'][:2]],
            'dips': [q + KAYMA for q in c['dipler_uc'][:2]]}


def run(q, cut, cells, npr, window, length=4.5):
    x_e = N.XT - cut * N.D
    re_ = float(N.wall(x_e, q))
    h = re_ / cells
    ni = int(round((x_e + N.INLET_LENGTH) / (1.3 * h)))
    z = np.linspace(-N.INLET_LENGTH, x_e, ni + 1)
    rw = N.wall(z, q)
    Z = np.repeat(z[:, None], cells + 1, axis=1)
    s = np.linspace(0.0, 1.0, cells + 1)
    L, far, up = length * N.D, 5.0 * N.D, 1.0 * N.D
    dz = z[-1] - z[-2]
    dom = mb.nozzle_plume(
        np.ascontiguousarray(Z), np.ascontiguousarray(rw[:, None] * s), jet_length=L,
        far_radius=far, lip_thickness=2 * h, nj_lip=2, upstream_length=up,
        ni_jet=int(round(L / dz)), nj_ambient=pr.count_for(h, far - re_ - 2 * h, 1.05),
        ni_upstream=pr.count_for(dz, up, 1.15))
    p0 = npr * PA
    js = native.solver.JetSolver(dom, gamma=G, ambient=mb.Ambient(PA, TA, R),
                                 inlet={'R': R, 'P0': p0, 'T0': N.T0}, shock_band_flux='hllc',
                                 outlet_backflow='far_field')
    U = []
    for b in range(3):
        g = dom.grid(b)
        one = np.ones((g['ni'], g['nj']))
        rho, u, p = PA / (R * TA) * one, 0 * one, PA * one
        if b == 0:
            zc = g['z_centers']
            ratio = np.maximum((N.wall(zc, q) / N.RT) ** 2, 1.0)
            m = np.where(zc < 0, isentropic_mach(ratio, G, False), isentropic_mach(ratio, G, True))
            t = 1 + 0.5 * (G - 1) * m * m
            p, T = p0 / t ** (G / (G - 1)), N.T0 / t
            rho, u = p / (R * T), m * np.sqrt(G * R * T)
        U.append(np.ascontiguousarray(np.stack([rho, rho * u, 0 * u, p / (G - 1) + 0.5 * rho * u * u], -1)))
    js.set_state(U)
    unit = N.D / np.sqrt(G * R * TA)
    t0 = time.time()
    r = js.advance(t_end=window[1] * unit, max_steps=10 ** 9, cfl=0.7, cfl_start=0.2, ramp_steps=400,
                   first_order_steps=200, average_from=window[0] * unit)
    m = js.mean_sum()[1] / r['mean_weight']
    g = dom.grid(1)
    x = (np.asarray(g['z_centers'])[:, 0] - N.XT) / N.D
    p = m[:, 0, 3] / PA
    dips, peaks = pl.extrema(x, p, prominence=0.05, x_max=length - cut - 0.4)
    d = deney()
    ucu = dict(peaks=[a for a, _ in peaks if a > 0][:2], dips=[a for a, _ in dips if a > 0][:2])
    fark = {k: [round(a - b, 4) for a, b in zip(ucu[k], d[k])] for k in d}
    return dict(cut_De=cut, cells=cells, npr=npr, exit_radius_m=re_, steps=r['total_steps'],
                seconds=time.time() - t0, peaks=np.round(peaks, 4).tolist(), dips=np.round(dips, 4).tolist(),
                minus_experiment_De=fark, x_De=np.round(x, 4).tolist(), p_pa=np.round(p, 4).tolist())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('nozul')
    ap.add_argument('cikti', type=pathlib.Path)
    ap.add_argument('--cut', type=float, nargs='+', default=[0.0])
    ap.add_argument('--cells', type=int, default=15)
    ap.add_argument('--npr', type=float, default=3.601)
    ap.add_argument('--window', type=float, nargs=2, default=(15.0, 30.0))
    a = ap.parse_args()
    q = json.loads(open(a.nozul).read())['q']
    out = json.loads(a.cikti.read_text()) if a.cikti.exists() else []
    for cut in a.cut:
        o = run(q, cut, a.cells, a.npr, a.window)
        out.append(o)
        a.cikti.write_text(json.dumps(out, default=float), encoding='utf-8')
        print({k: o[k] for k in ('cut_De', 'peaks', 'dips', 'minus_experiment_De', 'steps', 'seconds')}, flush=True)


if __name__ == '__main__':
    main()
