# -*- coding: utf-8 -*-
"""Basınç eğimsiz düz levha: SST-2003m ve SA ⟷ NASA TMR (KABUL.md T7).

    python native/cfd/tools/sst/levha.py --model sst --seviye 0 1 2 --out cikti/levha_sst.json

Vaka: NASA TMR "2D Zero Pressure Gradient Flat Plate", M = 0,2; T = 300 K (540 °R);
Re = 5·10⁶ (L = 1 m), levha 2 m. Çözücü eksenel simetriktir: levha, R = 2 m'lik
borunun duvarıdır (sınır tabakası x = 2 m'de ~0,03 m; eğrilik payı ~%1'in altında
kalır, ölçülür). Giriş hazne koşulu (ön kenar girişte), çıkışta p = p_∞ verilir.
c_f çekirdeğin (eksenin) o kesitteki dinamik basıncıyla bölünür: yer değiştirme
kalınlığı çekirdeği hafifçe hızlandırır.

BAŞVURU (23 Ara 2026'da okundu):
  SST: https://tmbwg.github.io/turbmodels/FlatPlate/SST/cf_plate_sstv.dat (CFL3D,
       545×385; sürüm SST-Vm) — bizim modelimiz SST-2003m'dir (gerilmeli üretim,
       10'luk sınır); TMR sürümlerin bu vakada "nearly identical" olduğunu yazıyor.
  SST serbest akımı: k = 9e-9 a_∞², ω = 1e-6 ρ_∞a_∞²/μ_∞ (μ_t/μ = 0,009).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'dogrulama'))
from ortak import native  # noqa: E402

GAM, R, T, P, M, RE, XL = 1.4, 287.0, 300.0, 101325.0, 0.2, 5.0e6, 2.0
RHO, A = P / (R * T), (GAM * R * T) ** 0.5
UINF = M * A
MU = RHO * UINF / RE
RBORU = 2.0
K_INF, W_INF = 9.0e-9 * A * A, 1.0e-6 * RHO * A * A / MU
#: (x, c_f) CFL3D 545×385, SST-Vm; dosyanın kendi istasyonları.
TMR_SST = [(1.005725339e-01, 3.824240994e-03), (1.999710351e-01, 3.418342443e-03),
           (2.998413146e-01, 3.206710564e-03), (4.019253254e-01, 3.065107390e-03),
           (5.015102029e-01, 2.964085201e-03), (5.978122354e-01, 2.887386829e-03),
           (7.021916509e-01, 2.819682704e-03), (7.968158126e-01, 2.768157050e-03),
           (9.032149911e-01, 2.718514763e-03), (9.700840712e-01, 2.690853551e-03),
           (1.001215577e+00, 2.678780351e-03), (1.205268383e+00, 2.609334653e-03),
           (1.495237947e+00, 2.532187616e-03), (1.795947313e+00, 2.470103791e-03)]
#: Ölçütün istasyonları (KABUL.md T7).
OLCUT_X = (0.3, 0.5, 0.7, 0.97, 1.2, 1.5, 1.8)
#: seviye → (ni, nj, ilk eksenel hücre [m], ilk radyal hücre kalınlığı [m]).
SEVIYE = {0: (34, 32, 8.0e-3, 6.0e-6), 1: (68, 64, 4.0e-3, 3.0e-6),
          2: (136, 96, 2.0e-3, 1.5e-6), 3: (136, 128, 2.0e-3, 1.0e-6)}


def eksenel(ni, d0):
    """0'dan XL'ye geometrik düğümler, ilk aralık d0."""
    lo, hi = 1.0 + 1e-9, 2.0
    for _ in range(200):
        q = 0.5 * (lo + hi)
        lo, hi = (q, hi) if d0 * (q ** ni - 1) / (q - 1) < XL else (lo, q)
    z = np.concatenate([[0.0], np.cumsum(d0 * lo ** np.arange(ni))])
    return z * XL / z[-1]


def ag(seviye):
    from hrma.cfd.grid_axisym import build_grid_from_wall
    ni, nj, dz, dr = SEVIYE[seviye]
    z = eksenel(ni, dz)
    return build_grid_from_wall(z, np.full(ni + 1, RBORU), nj, first_cell_m=dr,
                                stretch='geometric')


def viskoz(model, scheme='upwind1'):
    v = dict(T_ref=T, mu_ref=MU, cp=GAM * R / (GAM - 1), prandtl=0.72, prandtl_turbulent=0.9,
             viscosity_exponent=0.7, wall_thermal='adiabatic', c_visc=4.0, turbulence=model)
    if model == 'sst':
        v.update(sst_k_inf=K_INF, sst_omega_inf=W_INF, sst_scheme=scheme)
    else:
        v.update(sa_scheme=scheme)
    return v


def ara_deger(gk, alan, g, yuz=None):
    """Kaba çözümden ince ağa: (x, duvardan uzaklık logaritması) doğrusal."""
    from scipy.interpolate import RegularGridInterpolator as RI
    f = RI((gk.z_centers[:, 0], np.log(RBORU - gk.r_centers[0])[::-1]), alan[:, ::-1],
           bounds_error=False, fill_value=None)
    x = np.clip(g.z_centers[:, 0], gk.z_centers[0, 0], gk.z_centers[-1, 0])
    y = np.log(np.clip(RBORU - g.r_centers[0], RBORU - gk.r_centers[0, -1],
                       RBORU - gk.r_centers[0, 0]))
    return np.ascontiguousarray(f(np.stack(np.meshgrid(x, y, indexing='ij'), -1)))


def coz(model, seviye, bas=None, sinir=2, scheme='upwind1', budget=240.0, coupled=None,
        options=None, sessiz=False, tol=1e-8):
    from hrma.cfd.euler_core import prim_to_cons_axisym
    mod = native('fast')
    g = ag(seviye)
    b = np.ones((g.ni, g.nj))
    oran = 1.0 + 0.5 * (GAM - 1) * M * M
    U0 = np.ascontiguousarray(prim_to_cons_axisym(RHO * b, UINF * b, 0 * b, P * b, GAM))
    ek = {}
    if bas is not None:
        gk, d = bas
        U0 = np.ascontiguousarray(np.stack([ara_deger(gk, d['U'][..., q], g)
                                            for q in range(4)], -1))
        adlar = ('k', 'omega') if model == 'sst' else ('nu_tilde',)
        for a in adlar:
            x = d[a]
            y = ara_deger(gk, np.log(np.maximum(x, 1e-300)) if a == 'omega' else x, g)
            ek[a] = np.exp(y) if a == 'omega' else np.maximum(y, 0.0)
    s = mod.solver.AxisymSolver(g, gamma=GAM, R=R, P0=P * oran ** (GAM / (GAM - 1)), T0=T * oran,
                                Pb=P, boundary_order=sinir, viscous=viskoz(model, scheme))
    t = time.time()
    d = s.solve(U0, options=options or dict(tol_residual=tol, settle_tol=1e-8,
                                            max_residual_calls=2000000),
                coupled=dict(dict(sa_cfl=1.0e3 if model == 'sst' else 5.0, sa_steps=20,
                                  mean_steps=2, max_cycles=3000,
                                  tol_sa=tol), **(coupled or {})),
                time_budget_s=budget, **ek)
    o = olc(g, d, model)
    o.update(model=model, seviye=seviye, ni=g.ni, nj=g.nj, sinir=sinir, scheme=scheme,
             reason=d['reason'], residual=d['residual'], cevrim=len(d['cycles']),
             sure_s=time.time() - t, son_cevrim=d['cycles'][-1],
             turbulans_kalintisi=[d['k_residual'], d['omega_residual']] if model == 'sst'
             else [d['sa_residual']])
    if not sessiz:
        print(json.dumps({q: v for q, v in o.items() if q not in ('x', 'cf', 'profil')}, default=float),
              flush=True)
    return g, d, o


def olc(g, d, model):
    U = d['U']
    x = 0.5 * (g.Z[1:, -1] + g.Z[:-1, -1])
    q = 0.5 * U[:, 0, 1] ** 2 / U[:, 0, 0]
    cf = d['wall_shear_Pa'] / q
    rho_w = U[:, -1, 0]
    ut = np.sqrt(np.abs(d['wall_shear_Pa']) / rho_w)
    y = RBORU - g.r_centers
    o = dict(x=x.tolist(), cf=cf.tolist(), yplus_maks=float((rho_w * ut * y[:, -1] / MU)[x > 0.1].max()),
             cekirdek_hizlanma=float((U[-1, 0, 1] / U[-1, 0, 0]) / (U[0, 0, 1] / U[0, 0, 0]) - 1.0),
             mu_t_maks=float(d['mu_t'].max() / MU))
    ref = np.array(TMR_SST)
    f = np.interp(OLCUT_X, x, cf)
    o['cf_olcut'] = {f'{a:g}': float(b) for a, b in zip(OLCUT_X, f)}
    o['fark_TMR_SST'] = {f'{a:g}': float(b / c - 1.0) for a, b, c in
                         zip(OLCUT_X, f, np.interp(OLCUT_X, ref[:, 0], ref[:, 1]))}
    o['cf_097'] = float(np.interp(ref[9, 0], x, cf))
    i = int(np.argmin(abs(x - 0.97)))
    # Momentum kalınlığı ve log yasası (x = 0,97'ye en yakın istasyon).
    u = U[i, :, 1] / U[i, :, 0]
    r, ue = U[i, :, 0], u[0]
    dy = np.diff(g.R[i])
    o['Re_theta_097'] = float(np.sum(r / r[0] * u / ue * (1 - u / ue) * dy) * ue * r[0] / MU)
    yp, up = rho_w[i] * ut[i] * y[i] / MU, u / ut[i]
    m = (yp >= 30) & (yp <= 200)
    o['log_yasasi_sapmasi'] = float(np.abs(up[m] / (np.log(yp[m]) / 0.41 + 5.0333908790505579)
                                           - 1).max())
    o['profil'] = dict(y_plus=yp.tolist(), u_plus=up.tolist(), mu_t=(d['mu_t'][i] / MU).tolist())
    if model == 'sst':
        o['profil']['k_plus'] = (d['k'][i] / ut[i] ** 2).tolist()
        o['k_min'], o['omega_min'] = float(d['k'].min()), float(d['omega'].min())
    return o


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--model', choices=('sst', 'sa_neg'), default='sst')
    ap.add_argument('--seviye', type=int, nargs='+', default=[0, 1, 2])
    ap.add_argument('--sinir', type=int, default=2)
    ap.add_argument('--scheme', default='upwind1')
    ap.add_argument('--budget', type=float, default=240.0)
    ap.add_argument('--coupled', type=json.loads, default={})
    ap.add_argument('--out')
    a = ap.parse_args()
    bas, hepsi = None, []
    for s in a.seviye:
        g, d, o = coz(a.model, s, bas, a.sinir, a.scheme, a.budget, a.coupled)
        hepsi.append(o)
        bas = (g, d)
        if a.out:
            with open(a.out, 'w', encoding='utf-8') as f:
                json.dump(hepsi, f, ensure_ascii=False, indent=1, default=float)


if __name__ == '__main__':
    main()
