# -*- coding: utf-8 -*-
"""Tam gelişmiş düz kanalda SST-2003m ⟷ SA, yan yana (KABUL.md S6, S7).

    PYTHONPATH=<build>/fast/site python native/cfd/tools/jet_viskoz/kanal.py --out kanal.json

Boyutsuz: ρ = 1, u_τ = 1, yarı yükseklik 1, ν = 1/Re_τ. Momentum bir kez
integre edilir: (ν + ν_t) du/dy = 1 − y. Kaynak terimleri C++'tan (sst.source,
sa_source); difüzyon bu betikte, örtük ve hücre merkezlidir. Kararlı hâl sahte
zamanla bulunur. Bu bir kaynak terimi sınamasıdır, 2B taşınım sınaması DEĞİLDİR.
"""

from __future__ import annotations

import argparse
import json
import pathlib

import numpy as np
from scipy.linalg import solve_banded

import hrma_cfd_native as native

KAPPA, B = 0.41, 5.0333908790505579      # ICCFD7-1902 Denk. 33


def grid(n, first):
    """0 (duvar) → 1 (eksen); ilk hücre `first`, geometrik."""
    return np.asarray(native.multiblock.geometric_fractions(first, n))


def diffuse(yn, yc, coef, value, dt, diag, rhs, wall):
    """(1 + dt·diag)Δ − dt·∂(coef ∂Δ) = dt·rhs + …; duvarda Dirichlet, eksende 0 akı."""
    n = len(yc)
    h = np.diff(yn)
    c = np.zeros(n + 1)
    c[1:-1] = coef[1:-1] / np.diff(yc)
    c[0] = coef[0] / yc[0]
    a = np.zeros((3, n))
    a[1] = 1.0 + dt * diag + dt * (c[1:] + c[:-1]) / h
    a[0, 1:] = -dt * c[1:-1] / h[:-1]
    a[2, :-1] = -dt * c[1:-1] / h[1:]
    b = value * (1.0 + dt * diag) + dt * rhs
    b[0] += dt * c[0] * wall / h[0]
    return solve_banded((1, 1), a, b)


def solve(model, re_tau=1000.0, n=120, y1_plus=0.2, dt=0.02, steps=20000, tol=1e-10):
    nu = 1.0 / re_tau
    yn = grid(n, y1_plus * nu)
    yc = 0.5 * (yn[1:] + yn[:-1])
    one = np.ones(n)
    nut = KAPPA * yc * (1.0 - 0.5 * yc) * (1.0 - np.exp(-yc / nu / 26.0)) ** 2
    k, w, nt = 3.0 * one, one / (0.3 * 0.41 * yc), nut.copy()
    wall_w = native.sst.wall_omega(nu, float(yc[0]))
    f = lambda q: np.concatenate([[q[0]], 0.5 * (q[1:] + q[:-1]), [q[-1]]])  # noqa: E731
    for it in range(steps):
        nf = f(nut)
        nf[0] = 0.0
        s = (1.0 - yc) / (nu + nut)
        old = nut
        if model == 'sst':
            dk = np.gradient(k, yc)
            dw = np.gradient(w, yc)
            q = native.sst.source(one, k, w, nu * one, s, dk * dw, yc)
            k = diffuse(yn, yc, nu + f(q['sigma_k'] * nut), k, dt, q['diag_k'],
                        q['production_k'] - q['destruction_k'], 0.0)
            w = diffuse(yn, yc, nu + f(q['sigma_w'] * nut), w, dt, q['diag_w'],
                        q['production_w'] - q['destruction_w'] + q['cross_w'], wall_w)
            if k.min() < 0.0 or w.min() <= 0.0:
                raise FloatingPointError(f'k ya da ω eksiye düştü (adım {it})')
            nut = native.sst.source(one, k, w, nu * one, s, dk * dw, yc)['mu_t']
        else:
            q = native.sa_source(one, nt, nu * one, s, yc)
            c = native.sa_constants()
            g = np.gradient(nt, yc)
            nt = diffuse(yn, yc, (nu + f(nt)) / c['sigma'], nt, dt, q['jacobian_diag'],
                         q['production'] - q['destruction'] + c['c_b2'] / c['sigma'] * g * g, 0.0)
            if nt.min() < 0.0:
                raise FloatingPointError(f'ν̃ eksiye düştü (adım {it})')
            nut = np.array([x * native.sa_f_v1(x / nu) for x in nt])
        change = float(np.abs(nut - old).max() / nut.max())
        nut = 0.5 * (nut + old)
        if change < tol:
            break
    face = (1.0 - yn) / (nu + np.concatenate([[0.0], 0.5 * (nut[1:] + nut[:-1]), [nut[-1]]]))
    u = np.cumsum(np.concatenate([[face[0] * yc[0]], face[1:-1] * np.diff(yc)]))
    out = dict(model=model, n=n, steps=it + 1, change=change, y_plus=yc / nu, u_plus=u,
               nu_t_over_nu=nut / nu, bulk_u_plus=float((u * np.diff(yn)).sum()))
    if model == 'sst':
        out.update(k_plus=k, omega=w, k_min=float(k.min()), omega_min=float(w.min()))
    else:
        out.update(nu_tilde_min=float(nt.min()))
    return out


def log_law_error(r):
    y, u = r['y_plus'], r['u_plus']
    m = (y >= 30.0) & (y <= 200.0)
    return float(np.abs(u[m] / (np.log(y[m]) / KAPPA + B) - 1.0).max())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', type=pathlib.Path)
    ap.add_argument('--re-tau', type=float, default=1000.0)
    a = ap.parse_args()
    doc = {}
    for m in ('sa', 'sst'):
        coarse, fine = solve(m, a.re_tau), solve(m, a.re_tau, n=240, y1_plus=0.1)
        doc[m] = dict(log_law_error=log_law_error(fine),
                      log_law_error_coarse=log_law_error(coarse),
                      bulk_u_plus=[coarse['bulk_u_plus'], fine['bulk_u_plus']],
                      centre_u_plus=float(fine['u_plus'][-1]),
                      steps=[coarse['steps'], fine['steps']], change=fine['change'],
                      profile={q: v.tolist() for q, v in fine.items()
                               if isinstance(v, np.ndarray)},
                      minimums={q: v for q, v in fine.items() if q.endswith('_min')})
    if a.out:
        a.out.write_text(json.dumps(doc), encoding='utf-8')
    print(json.dumps({m: {q: v for q, v in d.items() if q != 'profile'}
                      for m, d in doc.items()}))


if __name__ == '__main__':
    main()
