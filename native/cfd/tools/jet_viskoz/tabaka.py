# -*- coding: utf-8 -*-
"""Kanonik karışım tabakası: ince halka, iki sesüstü akım, SA (KABUL.md §3 K1–K3).

    PYTHONPATH=<build>/fast/site python native/cfd/tools/jet_viskoz/tabaka.py \
        --mc 1.0 --c5 3.5 --out tabaka.json

Düzen: yarıçapı R olan borudan U1, dışından U2; basınç ve sıcaklık eşit. Tabaka
kalınlığı ≪ R olduğu için akış düzlemseldir (oran çıktıda). Büyüme hızı
kararlı alandan δ_ω(x) doğrusunun eğimidir.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT)]

import numpy as np  # noqa: E402

import hrma_cfd_native as native  # noqa: E402

mb, vj = native.multiblock, native.viscous_jet
GAMMA, RGAS = 1.4, 287.0
P, T = 1.0e5, 300.0
#: C_ω: Goodson ve ark. 2017 (arXiv 1703.08713) Tablo 2'nin aktardığı deney
#: bandı (Barone ve ark. 2006; Brown & Roshko 1974).
C_OMEGA = (0.081, 0.091)


def transport(mu, gamma=GAMMA, r=RGAS, prandtl=0.72, exponent=0.0, t_ref=T):
    return native.GasTransport(gamma=gamma, T_ref=t_ref, mu_ref=mu,
                               cp=gamma * r / (gamma - 1.0), prandtl=prandtl,
                               prandtl_turbulent=0.9, viscosity_exponent=exponent)


def pipe_nodes(radius, length, ni, r_nodes):
    z = np.linspace(-length, 0.0, ni + 1)
    Z = np.repeat(z[:, None], len(r_nodes), 1)
    return np.ascontiguousarray(Z), np.ascontiguousarray(
        np.repeat(np.asarray(r_nodes)[None, :] * radius, ni + 1, 0))


def inner_nodes(first, growth):
    """Dudağa (r = 1) kümelenmiş düğümler: son hücre `first`, oran ≤ growth."""
    n = 1
    while first * (growth ** n - 1.0) / (growth - 1.0) < 1.0:
        n += 1
    return 1.0 - np.asarray(mb.geometric_fractions(first, n))[::-1]


def prim_block(dom, b, rho, u, p):
    g = dom.grid(b)
    U = np.zeros((g['ni'], g['nj'], 4))
    U[..., 0], U[..., 1] = rho, rho * u
    U[..., 3] = p / (GAMMA - 1.0) + 0.5 * rho * u * u
    return U


def run(mc, r_velocity=0.4, c5=0.0, h=0.0025, length=1.6, dz_over_h=5.0,
        reynolds=4.0e7, nu_ratio=3.0, steps=6000, cfl=0.7, budget_s=280.0,
        tol=1.0e-7, density_ratio=1.0):
    """Kararlı tabaka. Boylar boru yarıçapı cinsinden (R = 1 m).

    density_ratio = ρ2/ρ1 (dış/iç); basınç eşit olduğundan T1/T2'dir.
    """
    a = np.sqrt(GAMMA * RGAS * T)
    t2 = T / density_ratio
    a2 = np.sqrt(GAMMA * RGAS * t2)
    du = mc * (a + a2)                      # M_c = ΔU/(a1 + a2)
    u1 = du / (1.0 - r_velocity)
    u2 = r_velocity * u1
    rho = P / (RGAS * T)
    nodes = inner_nodes(h, 1.08)
    Z, R = pipe_nodes(1.0, 4 * h * dz_over_h, 4, nodes)
    ni = int(round(length / (h * dz_over_h)))
    far = 0.8
    n_amb = 1
    while h * (1.08 ** n_amb - 1) / 0.08 < far:
        n_amb += 1
    dom = mb.nozzle_plume(Z, R, jet_length=length, far_radius=1.0 + far,
                          lip_thickness=0.0, ni_jet=ni, nj_ambient=n_amb)
    amb = mb.Ambient(P, t2, RGAS, coflow=u2)
    js = vj.ViscousJetSolver(
        dom, ambient=amb, inlet={'state': (rho, u1, 0.0, P)},
        transport=transport(rho * du / reynolds), R=RGAS, turbulence='sa',
        wall_distance=[np.full((dom.grid(b)['ni'], dom.grid(b)['nj']), 1.0e6)
                       for b in range(3)],
        nu_ratio_inlet=nu_ratio, nu_ratio_ambient=nu_ratio,
        compressibility_c5=c5, outlet_backflow='far_field')
    js.set_state([prim_block(dom, b, rho, u1, P) for b in (0, 1)]
                 + [prim_block(dom, 2, rho * density_ratio, u2, P)])
    r = {}
    done = 0
    while done < steps:
        r = js.advance(max_steps=min(500, steps - done), cfl=cfl, ramp_steps=200,
                       first_order_steps=100, local_dt=True, time_budget_s=budget_s)
        done += r['steps']
        budget_s -= r['runtime_s']
        if r['reason'] == 'time_budget' or r['change'] < tol or budget_s <= 0:
            break
    return dom, js, dict(mc=mc, U1=u1, U2=u2, dU=du, a=a, c5=c5, h=h,
                         density_ratio=density_ratio, Uc=(a2 * u1 + a * u2) / (a + a2),
                         steps=done, change=r['change'], reason=r['reason'],
                         runtime_s=r['runtime_s'], reynolds=reynolds,
                         flux_defect=r['flux_defect'])


def profile(dom, js):
    """Jet ve ortam bloklarının u_z alanı tek radyal dizide: z, r, u."""
    U = js.state()
    g1, g2 = dom.grid(1), dom.grid(2)
    r = np.concatenate([g1['r_centers'][0], g2['r_centers'][0]])
    u1, u2 = (x[..., 1] / x[..., 0] for x in (U[1], U[2]))
    shift = u2.shape[0] - u1.shape[0]        # ortam bloğu yukarı akış hücreleri
    return g1['z_centers'][:, 0], r, np.concatenate([u1, u2[shift:]], 1)


def vorticity_thickness(r, u, du):
    slope = np.abs(np.diff(u, axis=1) / np.diff(r)[None, :])
    return du / slope.max(1), 0.5 * (r[1:] + r[:-1])[slope.argmax(1)]


def measure(dom, js, info, window=(0.5, 0.95)):
    z, r, u = profile(dom, js)
    d, rc = vorticity_thickness(r, u, info['dU'])
    lo, hi = window[0] * z[-1], window[1] * z[-1]
    m = (z >= lo) & (z <= hi)
    fit = np.polyfit(z[m], d[m], 1)
    c_eff = float(fit[0] * info['Uc'] / info['dU'])
    k = np.searchsorted(r, rc[m][-1])
    out = dict(info, growth=float(fit[0]), C_omega_effective=c_eff,
               phi=[c_eff / C_OMEGA[1], c_eff / C_OMEGA[0]],
               phi_mid=c_eff / (0.5 * sum(C_OMEGA)),
               thickness_end_over_R=float(d[m][-1]),
               cells_across_end=float(d[m][-1] / (r[k + 1] - r[k])),
               linear_fit_max_dev=float(np.abs(np.polyval(fit, z[m]) / d[m] - 1).max()),
               z=z.tolist(), delta=d.tolist())
    nt = js.nu_tilde()
    out['nu_tilde_min'] = float(min(x.min() for x in nt))
    return out


#: M_c taraması: (M_c, U2/U1, boy, adım). İki akım da sesüstü kalır.
SWEEP = ((0.3, 0.7, 3.2, 3000), (0.5, 0.6, 2.4, 3000), (0.75, 0.5, 1.6, 2500),
         (1.0, 0.4, 1.6, 2500), (1.5, 0.3, 1.6, 2500), (2.0, 0.25, 1.6, 2500))


def sweep():
    out = []
    for mc, r, length, steps in SWEEP:
        for c5 in (0.0, vj.SA_COMP_C5):
            d = measure(*run(mc, r, c5, h=0.005, length=length, steps=steps,
                             budget_s=60.0))
            out.append({q: v for q, v in d.items() if q not in ('z', 'delta')} | {'r': r})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--sweep', action='store_true', help='M_c taraması (SA ve SA-comp)')
    ap.add_argument('--mc', type=float, default=1.0)
    ap.add_argument('--r', type=float, default=0.4)
    ap.add_argument('--c5', type=float, default=0.0)
    ap.add_argument('--density-ratio', type=float, default=1.0, help='ρ_dış/ρ_iç')
    ap.add_argument('--h', type=float, default=0.0025)
    ap.add_argument('--length', type=float, default=1.6)
    ap.add_argument('--steps', type=int, default=6000)
    ap.add_argument('--budget-s', type=float, default=280.0)
    ap.add_argument('--out', type=pathlib.Path)
    a = ap.parse_args()
    if a.sweep:
        text = json.dumps(sweep(), indent=1)
        if a.out:
            a.out.write_text(text, encoding='utf-8')
        print(text)
        return
    dom, js, info = run(a.mc, a.r, a.c5, h=a.h, length=a.length, steps=a.steps,
                        budget_s=a.budget_s, density_ratio=a.density_ratio)
    d = measure(dom, js, info)
    if a.out:
        a.out.write_text(json.dumps(d), encoding='utf-8')
    print(json.dumps({k: v for k, v in d.items() if k not in ('z', 'delta')}))


if __name__ == '__main__':
    main()
