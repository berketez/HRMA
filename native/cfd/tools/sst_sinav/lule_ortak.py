# -*- coding: utf-8 -*-
"""Nozul duvar akışı için ortak kurulum: DLR-TIC (ayrılma) ve Back (duvar ısısı).

İki model AYNI giriş türbülansını görür: μ_t/μ_giriş = 10; SST ayrıca %5 yoğunluk ister. İkisi de
VARSAYIMDIR (deney raporlarında giriş türbülansı yok). ν̃, SA'nın kendi bağıntısından
(μ_t = ρ ν̃ f_v1) aynı μ_t'yi verecek biçimde bulunur.
"""
from __future__ import annotations

import numpy as np

import ortak_sinav as O
import motor as M

TU, ORAN = 0.05, 10.0


def nu_tilde_giris(oran):
    lo, hi = 1.0, 1.0e4
    for _ in range(200):
        x = 0.5 * (lo + hi)
        lo, hi = (x, hi) if x ** 4 / (x ** 3 + 7.1 ** 3) < oran else (lo, x)
    return lo


def coz(v, tr, g, model, tw=None, Pb=None, onceki=None, butce=120.0, coupled=None, options=None,
        tu=TU, oran=ORAN, tabaka=None, sinir=2, scheme='upwind1', geri_T0=None):
    """tw None → adyabatik duvar. onceki = (g, d): kaba çözüm. Dönen: ham çözüm sözlüğü."""
    from hrma.cfd.steady import _isentropic_initial_state
    mod = O.native('fast')
    U0 = np.ascontiguousarray(_isentropic_initial_state(g, v['P0'], v['T0'], v['gamma'], v['R'])[0])
    u_in, rho_in = float(np.mean(U0[0, :, 1] / U0[0, :, 0])), float(np.mean(U0[0, :, 0]))
    vis = dict(T_ref=tr.T_ref, mu_ref=tr.mu_ref, cp=tr.cp, prandtl=tr.prandtl,
               prandtl_turbulent=tr.prandtl_turbulent, viscosity_exponent=tr.viscosity_exponent,
               c_visc=4.0, turbulence=model)
    vis.update(dict(wall_thermal='adiabatic') if tw is None
               else dict(wall_thermal='isothermal', T_wall=np.ascontiguousarray(tw)))
    if model == 'sst':
        k_in = 1.5 * (tu * u_in) ** 2
        vis.update(sst_k_inf=k_in, sst_omega_inf=rho_in * k_in / (oran * tr.mu_ref), sst_scheme=scheme)
    else:
        vis.update(sa_nu_tilde_inf=nu_tilde_giris(oran) * tr.mu_ref / rho_in, sa_scheme=scheme)
    ek = {}
    if onceki is not None:
        U0, ek = O.baslangic(*onceki, g, model)
    else:
        U0 = M.tabakali(g, U0, v, np.full(g.ni, v['T0']) if tw is None else tw,
                        tabaka or 0.03 * v['r_th'])
    # outlet_backflow_T0 yalnız `yama/cikis_geri_akis.patch` uygulanmış yapıda vardır.
    geri = {} if geri_T0 is None else dict(outlet_backflow_T0=geri_T0)
    s = mod.solver.AxisymSolver(g, gamma=v['gamma'], R=v['R'], P0=v['P0'], T0=v['T0'], Pb=Pb,
                                boundary_order=sinir, viscous=vis, **geri)
    return s.solve(np.ascontiguousarray(U0),
                   options=dict(dict(tol_residual=1e-8, settle_tol=1e-8, max_residual_calls=2000000),
                                **(options or {})),
                   coupled=dict(dict(sa_cfl=1000.0 if model == 'sst' else 50.0, sa_steps=20, mean_steps=4,
                                     max_cycles=5000, tol_sa=1e-8), **(coupled or {})),
                   time_budget_s=butce, **ek)


def duvar(v, tr, g, d, tw=None):
    """Duvar dizileri: z, p_w, τ, q, y⁺ (ilk hücre merkezi)."""
    z = 0.5 * (g.Z[1:, -1] + g.Z[:-1, -1])
    dz, dr = np.diff(g.Z[:, -1]), np.diff(g.R[:, -1])
    y1 = O.duvar_uzakligi(g)[:, -1] * dz / np.hypot(dz, dr)
    p, tau = d['wall_pressure_Pa'], d['wall_shear_Pa']
    U = d['U'][:, -1]
    T = (tw if tw is not None else
         (v['gamma'] - 1) * (U[:, 3] - 0.5 * (U[:, 1] ** 2 + U[:, 2] ** 2) / U[:, 0]) / (U[:, 0] * v['R']))
    rho = p / (v['R'] * T)
    yp = rho * np.sqrt(np.abs(tau) / rho) * y1 / tr.viscosity(T)
    return dict(z=z, p=p, tau=tau, q=d['wall_heat_flux_W_m2'], yplus=yp)
