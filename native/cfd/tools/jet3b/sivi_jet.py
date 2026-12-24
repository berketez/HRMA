# -*- coding: utf-8 -*-
"""HRMA sıvı örnek motorunun jeti: 3B dilim ⟷ 2B, aynı kutu ve pencere.

    PYTHONPATH=<build>/fast/site python native/cfd/tools/jet3b/sivi_jet.py \
        --altitude-km 0 --kind 3b --n-core 12 --out D
    … --kind 2b --cells 15 --out D

Kontur ve gaz `/Users/apple/HRMA-calisma/2026-12-22/veri/liquid.json`den; ortam
`jet_sivi.py` ile aynı kuralla (yoğunluk ve basınç ISA, tek gaz). Euler: karışım,
kimya, ard yanma ve lüle duvarında ayrılma yok (JET_KABUL §2).
"""

import argparse
import json
import pathlib
import time

import numpy as np

import vakalar as v
from hrma import constants as hc
from hrma.cfd3d import nozzle_mesh as nm
from hrma.cfd3d import run3d
from hrma.cfd3d.mesh3d import cell_count

import hrma_cfd_native as native

pl = v.pl
RESPONSE = pathlib.Path('/Users/apple/HRMA-calisma/2026-12-22/veri/liquid.json')
LENGTH = FAR = 5.0                      # D_e; ilk şok hücresi sığar
#: Jet geçiş süresi cinsinden. Yoğun durgun havada (ρ_a/ρ_e ~ 14, 0 km) jetin
#: başı ~u_e/(1 + √14) hızla ilerler: 5 D_e için ~5 geçiş. 4 + 3 denendi, jet
#: başı hâlâ alandaydı (görüntüde); o sonuç kullanılmadı.
SETTLE, AVERAGE = 12.0, 4.0


def motor():
    d = json.loads(RESPONSE.read_text())
    gas = {'gamma': d['gamma'], 'R': hc.R_UNIVERSAL / d['molecular_weight'],
           'P0': d['chamber_pressure'] * 1e5, 'T0': d['chamber_temperature']}
    return np.asarray(nm.contour_from_response(d)), gas


def ambient(altitude_km, gas):
    p = hc.isa_pressure_geometric(altitude_km * 1e3)
    t = hc.isa_temperature_geometric(altitude_km * 1e3)
    rho = p / (hc.R_STAR_ICAO / hc.M_AIR * t)
    return p, p / (rho * gas['R'])


def common(altitude_km):
    c, gas = motor()
    pa, ta = ambient(altitude_km, gas)
    m = float(run3d._station_mach(c, gas['gamma'])[-1])
    te = gas['T0'] / (1.0 + 0.5 * (gas['gamma'] - 1.0) * m * m)
    ue = m * np.sqrt(gas['gamma'] * gas['R'] * te)
    de = 2.0 * float(c[-1, 1])
    return c, gas, pa, ta, de, LENGTH * de / ue, m


def run_3b(a):
    c, gas, pa, ta, de, tf, m_e = common(a.altitude_km)
    g, R = gas['gamma'], gas['R']
    mesh = pl.jet_sector_mesh(c, sector=6, n_core=a.n_core, jet_length=LENGTH,
                              far_radius=FAR)
    pl.set_conditions(mesh, gamma=g, R=R, p_ambient=pa, T_ambient=ta,
                      p0=gas['P0'], T0=gas['T0'])
    mach = run3d._station_mach(c, g)
    slope = np.gradient(c[:, 1], c[:, 0])

    def inside(x, r):
        m = np.interp(x, c[:, 0], mach)
        t = 1.0 + 0.5 * (g - 1.0) * m * m
        p, T = gas['P0'] / t ** (g / (g - 1.0)), gas['T0'] / t
        tan = np.interp(x, c[:, 0], slope) * r / np.interp(x, c[:, 0], c[:, 1])
        u = m * np.sqrt(g * R * T) / np.sqrt(1.0 + tan * tan)
        return p / (R * T), u, u * tan, p
    U = pl.initial_state(mesh, gamma=g, R=R, p_ambient=pa, T_ambient=ta,
                         inside=inside)
    print('hücre', cell_count(mesh), flush=True)
    r = pl.march(native, mesh, U, gamma=g, R=R, t_end=(SETTLE + AVERAGE) * tf,
                 average_from=SETTLE * tf, time_budget_s=a.budget_s,
                 progress=lambda f, n, s: print(f'{f:.3f} adım {n} {s:.0f} s',
                                                flush=True))
    if r['reason'] != 't_end':
        raise SystemExit(f'süre bütçesi bitti (t/t_son = '
                         f'{r["time_s"] / ((SETTLE + AVERAGE) * tf):.2f}): hüküm yok')
    x, p, m = pl.axis_line(mesh, r['mean'], g)
    out = {'kind': '3b', 'cells': int(cell_count(mesh)), 'n_core': a.n_core,
           'steps': r['steps'], 'runtime_s': r['runtime_s'],
           'mass_in_kg_s': 6.0 * r['mass_in_kg_s'],
           'mean': pl.shock_cells(mesh, r['mean'], gamma=g, p_ambient=pa,
                                  prominence=0.1),
           'second_half': pl.shock_cells(mesh, r['second_half_mean'], gamma=g,
                                         p_ambient=pa, prominence=0.1),
           'meta': {k: q for k, q in mesh['meta'].items() if k != 'validation'},
           'azimuth_spread': {b['name']: float(np.ptp(q[4], axis=-1).max() / pa)
                              for b, q in zip(mesh['blocks'], r['mean'])
                              if '_a0' in b['name']}}
    np.savez_compressed(a.out / f'sivi_{a.altitude_km:g}km_3b.npz', **{
        f'{k}{i}': q.astype(np.float32) for i in range(len(U))
        for k, q in (('u', pl.primitive(r['U'][i], g)), ('m', r['mean'][i]))})
    return out, x, p / pa, m


def run_2b(a):
    import jet_sivi as jet
    _, gas, pa, _, de, tf, m_e = common(a.altitude_km)
    k0 = dict(gamma=gas['gamma'], P0=gas['P0'])
    lam = jet.fully_expanded(k0, pa, m_e)[2]
    jet.CELLS_IN_JET, jet.FAR_PER_CELL = LENGTH / lam, FAR / lam
    k, dom, js, _, info = jet.build(a.altitude_km, a.cells)
    t0 = time.perf_counter()
    r = js.advance(t_end=(SETTLE + AVERAGE) * tf, max_steps=10**9, cfl=0.7,
                   cfl_start=0.14, ramp_steps=1000, first_order_steps=400,
                   average_from=SETTLE * tf, time_budget_s=a.budget_s)
    if r['reason'] != 't_end':
        raise SystemExit('süre bütçesi bitti: hüküm yok')
    mean = [m[..., :6] / r['mean_weight'] for m in js.mean_sum()]
    z, mach, p = jet.axis_line(dom, k, mean, info['D_exit_m'])
    dips, peaks = pl.extrema(z, p / pa, prominence=0.1, x_max=LENGTH - 0.4)
    np.savez_compressed(a.out / f'sivi_{a.altitude_km:g}km_2b.npz', **{
        f'{q}{b}': dom.grid(b)[q] for b in range(3) for q in 'ZR'}, **{
        f'm{b}': m.astype(np.float32) for b, m in enumerate(mean)})
    out = {'kind': '2b', 'cells': info['cells_total'], 'cells_per_radius': a.cells,
           'steps': r['total_steps'], 'runtime_s': time.perf_counter() - t0,
           'mass_in_kg_s': js.residual()['mass_in'],
           'mean': {'dips': np.round(dips, 4).tolist(),
                    'peaks': np.round(peaks, 4).tolist(),
                    'mach_disk': pl.mach_disk(z, mach)}}
    return out, z, p / pa, mach


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--altitude-km', type=float, required=True)
    ap.add_argument('--kind', choices=('2b', '3b'), required=True)
    ap.add_argument('--n-core', type=int, default=12)
    ap.add_argument('--cells', type=int, default=15)
    ap.add_argument('--budget-s', type=float, default=900.0)
    ap.add_argument('--out', type=pathlib.Path, required=True)
    a = ap.parse_args()
    out, x, p, m = (run_3b if a.kind == '3b' else run_2b)(a)
    _, gas, pa, ta, de, tf, m_e = common(a.altitude_km)
    out.update(altitude_km=a.altitude_km, p_ambient_pa=pa, T_ambient_model_K=ta,
               exit_diameter_m=de, exit_mach_1d=m_e, gas=gas,
               flow_time_s=tf, window_flow_times=[SETTLE, SETTLE + AVERAGE],
               axis={'x_De': np.round(x, 5).tolist(), 'p_pa': np.round(p, 5).tolist(),
                     'mach': np.round(m, 5).tolist()})
    v.dump(a.out / f'sivi_{a.altitude_km:g}km_{a.kind}.json', out)
    print({k: out[k] for k in ('kind', 'altitude_km', 'cells', 'steps',
                               'runtime_s', 'mass_in_kg_s')}, out['mean'])


if __name__ == '__main__':
    main()
