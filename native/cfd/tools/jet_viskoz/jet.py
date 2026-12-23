# -*- coding: utf-8 -*-
"""Sıvı örnek motorun jeti: viskozsuz ⟷ viskoz + SA, AYNI ağ, AYNI pencere.

    PYTHONPATH=<build>/fast/site python native/cfd/tools/jet_viskoz/jet.py \
        --altitude-km 0 --cells 12 --out-dir <dizin>

Ağ, ortam ve başlangıç alanı `jet_sivi.build`'den gelir (tek kaynak). Taşınım:
`resolve_gas_transport` (Bartz zinciri, γ ve R ile; referans T0). Ölçütler
KABUL.md §3 J satırları. Ham alanlar .npz, özet .json; görüntü ciz.py.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve()
ROOT = HERE.parents[4]
sys.path[:0] = [str(ROOT), str(HERE.parents[1]), str(HERE.parent)]

import numpy as np  # noqa: E402

import hrma_cfd_native as native  # noqa: E402
import jet_sivi as jet  # noqa: E402
from tabaka_olc import shear_layer  # noqa: E402
from hrma.cfd import euler_core as ec  # noqa: E402
from hrma.cfd.gas_transport import resolve_gas_transport  # noqa: E402

vj = native.viscous_jet


def gas_transport(k):
    t = resolve_gas_transport(gamma=k['gamma'], T_ref=k['T0'], gas_constant=k['R'],
                              cp=k['gamma'] * k['R'] / (k['gamma'] - 1.0))
    return t, native.GasTransport(
        gamma=t.gamma, T_ref=t.T_ref, mu_ref=t.mu_ref, cp=t.cp, prandtl=t.prandtl,
        prandtl_turbulent=t.prandtl_turbulent, viscosity_exponent=t.viscosity_exponent)


def wall_distance(dom):
    """Lüle duvarına (iç kontur + dış silindir + dudak) en kısa uzaklık."""
    g0, g2 = dom.grid(0), dom.grid(2)
    z_e = float(g0['Z'][-1, -1])
    r_e = float(g0['R'][-1, -1])
    lip = float(g2['R'][0, 0])
    outer = np.linspace(float(g2['Z'][0, 0]), z_e, 200)
    pts = np.concatenate([
        np.stack([g0['Z'][:, -1], g0['R'][:, -1]], 1),
        np.stack([outer, np.full_like(outer, lip)], 1),
        np.stack([np.full(20, z_e), np.linspace(r_e, lip, 20)], 1)])
    out = []
    for b in range(dom.num_blocks):
        g = dom.grid(b)
        z, r = g['z_centers'].ravel(), g['r_centers'].ravel()
        d2 = np.full(z.shape, np.inf)
        for a, c in zip(pts[:-1], pts[1:]):      # doğru parçaları
            e = c - a
            n2 = float(e @ e)
            if n2 == 0.0 or n2 > (2.0 * r_e) ** 2:
                continue
            t = np.clip(((z - a[0]) * e[0] + (r - a[1]) * e[1]) / n2, 0.0, 1.0)
            d2 = np.minimum(d2, (z - a[0] - t * e[0]) ** 2 + (r - a[1] - t * e[1]) ** 2)
        out.append(np.ascontiguousarray(np.sqrt(d2).reshape(g['z_centers'].shape)))
    return out


def march(js, viscous, t_flow, a):
    """Oturma + ortalama. Dönen: ortalama blok listesi, son bilgi."""
    t0 = a.settle * t_flow
    t1 = t0 + a.average * t_flow
    extra = {} if viscous else dict(cfl_start=0.2 * a.cfl)
    start = time.perf_counter()
    r = js.advance(t_end=t1, max_steps=10**9, cfl=a.cfl, ramp_steps=1000,
                   first_order_steps=400, average_from=t0,
                   time_budget_s=a.budget_s, **extra)
    if r['reason'] != 't_end':
        print(json.dumps({'uyarı': 'süre bütçesi bitti', 't': r['time'], 't_hedef': t1,
                          'ağırlık_s': r['mean_weight'], 'adım': r['total_steps']},
                         ensure_ascii=False), file=sys.stderr)
        if r['mean_weight'] <= 0.25 * a.average * t_flow:
            raise SystemExit('ortalama penceresinin dörtte biri bile dolmadı: çıktı yazılmadı')
    mean = [m / r['mean_weight'] for m in js.mean_sum()]
    return mean, dict(r, wall_s=time.perf_counter() - start, t_settle=t0, t_target=t1,
                      average_flow_times=r['mean_weight'] / t_flow)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--altitude-km', type=float, required=True)
    ap.add_argument('--cells', type=int, required=True)
    ap.add_argument('--model', choices=('euler', 'sa', 'sa_comp'), required=True)
    ap.add_argument('--out-dir', type=pathlib.Path, required=True)
    ap.add_argument('--cfl', type=float, default=0.7)
    ap.add_argument('--settle', type=float, default=5.0)
    ap.add_argument('--average', type=float, default=5.0)
    ap.add_argument('--budget-s', type=float, default=600.0)
    a = ap.parse_args()
    k, dom, euler, steady, info = jet.build(a.altitude_km, a.cells)
    m_e = info['exit_mach_1d']
    t_e = k['T0'] / (1 + 0.5 * (k['gamma'] - 1) * m_e ** 2)
    u_e = m_e * np.sqrt(k['gamma'] * k['R'] * t_e)
    t_flow = info['jet_length_over_De'] * info['D_exit_m'] / u_e
    U0 = euler.state()
    source, tr = gas_transport(k)
    if a.model == 'euler':
        js = euler
    else:
        js = vj.ViscousJetSolver(
            dom, ambient=native.multiblock.Ambient(info['p_ambient_Pa'],
                                                   info['T_ambient_model_K'], k['R']),
            inlet={'R': k['R'], 'P0': k['P0'], 'T0': k['T0']}, transport=tr, R=k['R'],
            turbulence='sa', wall_distance=wall_distance(dom),
            compressibility_c5=vj.SA_COMP_C5 if a.model == 'sa_comp' else 0.0)
        js.set_state(U0)
    mean, r = march(js, a.model != 'euler', t_flow, a)
    mon = js.residual() if a.model == 'euler' else js.euler_monitors()
    flux = abs(mon['mass_exit'])
    scale = [flux, flux * u_e, flux * u_e,
             flux * k['gamma'] / (k['gamma'] - 1) * k['R'] * k['T0']]
    z, mach, p = jet.axis_line(dom, k, [m[..., :6] for m in mean], info['D_exit_m'])
    doc = dict(model=a.model, inputs=info, exit_velocity_1d_m_s=float(u_e),
               flow_time_s=float(t_flow), march={q: v for q, v in r.items()},
               J1v_flux_defect_rel=max(d / s for d, s in zip(mon['flux_defect'], scale)),
               J3v_mass_in_out_rel=abs(mon['mass_exit'] / mon['mass_in'] - 1.0),
               axis_pressure_extrema=jet.cell_marks(z, p, info['p_ambient_Pa']),
               transport=dict(mu_ref=source.mu_ref, T_ref=source.T_ref,
                              prandtl=source.prandtl, exponent=source.viscosity_exponent,
                              sources=source.sources),
               load=(os.getloadavg()[0] if hasattr(os, 'getloadavg') else None))
    raw = {f'm{b}': m for b, m in enumerate(mean)}
    raw.update({f'{a_}{b}': dom.grid(b)[a_] for b in range(3) for a_ in 'ZR'})
    layer = shear_layer(dict(raw, de=info['D_exit_m'], gamma=k['gamma']))
    if a.model != 'euler':
        nt = js.nu_tilde()
        doc['J6_nu_tilde_min'] = float(min(x.min() for x in nt))
        mu = [source.mu_ref
              * (m[..., 5] / k['R'] / source.T_ref) ** source.viscosity_exponent for m in mean]
        ratio = [m[..., 6] / q for m, q in zip(mean, mu)]
        doc['mu_t_over_mu_max'] = float(max(x[..., :].max() for x in ratio))
        doc['J6_finite'] = bool(all(np.isfinite(m).all() for m in mean))
    a.out_dir.mkdir(parents=True, exist_ok=True)
    stem = f'jet_{a.altitude_km:g}km_n{a.cells}_{a.model}'
    np.savez_compressed(a.out_dir / f'{stem}.npz', layer=layer, axis_z=z, axis_mach=mach,
                        axis_p=p, pa=info['p_ambient_Pa'], de=info['D_exit_m'],
                        gamma=k['gamma'], Rs=k['R'], **raw)
    (a.out_dir / f'{stem}.json').write_text(
        json.dumps(doc, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print(json.dumps({q: doc[q] for q in doc if q not in ('transport', 'inputs')},
                     ensure_ascii=False, default=str))


if __name__ == '__main__':
    main()
