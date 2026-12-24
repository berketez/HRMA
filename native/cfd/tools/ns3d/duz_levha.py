# -*- coding: utf-8 -*-
"""Düz levha: Blasius (B1) ve NASA TMR 2DZP, Spalart–Allmaras (T4, T5).

    PYTHONPATH=<build>/fast/site:<depo> python native/cfd/tools/ns3d/duz_levha.py \
        blasius | tmr [duvara dik hücre sayısı]

Üç boyutlu çekirdekte iki hücre kalınlığında, k yüzleri simetri. Çıktı tek satır
JSON. Ölçütler: ``KABUL_NS3D.md``.

TMR: M = 0,2, birim uzunlukta Re = 5e6, levha x = 0…2, öncesi simetri, üst sınır
y = 1 uzak alan (https://tmbwg.github.io/turbmodels/flatplate.html). Başvuru c_f:
FlatPlate/SA/cf_convergence.dat, CFL3D ve FUN3D, 545×385, x = 0,970084071
(depoda ``tests/cfd/test_duz_levha_sa.py`` ile aynı sayılar).
Hava sabitleri: Sutherland μ₀ = 1,716e-5, T₀ = 273,11 K, S = 110,33 K; Pr = 0,72
(TMR "implementrans" sayfası, 491,6 °R ve 198,6 °R).
"""

from __future__ import annotations

import json
import math
import os
import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[4]))

HAVA = dict(gamma=1.4, R=287.05)
SUTH = dict(law='sutherland', mu_ref=1.716e-5, T_ref=273.11, S=110.33, prandtl=0.72)
TMR_X, TMR_CF = 0.970084071, (2.70562153e-3, 2.70540472596778e-3)


def geometrik(boy, ilk, n):
    """İlk aralığı ``ilk`` olan n aralıklı geometrik dizi (0 … boy)."""
    if ilk * n >= boy:
        return np.linspace(0.0, boy, n + 1), 1.0
    lo, hi = 1.0 + 1e-9, 3.0
    for _ in range(200):
        q = 0.5 * (lo + hi)
        lo, hi = (q, hi) if ilk * (q ** n - 1) / (q - 1) < boy else (lo, q)
    s = np.concatenate([[0.0], np.cumsum(ilk * q ** np.arange(n))])
    return s * boy / s[-1], q


def levha_agi(x_on, x_son, n_on, n_arka, dx, yukseklik, ny, dy, uclar, duvar):
    on, _ = geometrik(-x_on, dx, n_on)
    ar, qx = geometrik(x_son, dx, n_arka)
    x = np.concatenate([-on[::-1], ar[1:]])
    y, qy = geometrik(yukseklik, dy, ny)
    z = np.linspace(0.0, 2.0 * (x[-1] - x[0]) / (n_on + n_arka), 3)
    X = np.ascontiguousarray(np.stack(np.meshgrid(x, y, z, indexing='ij'), -1))
    n = (len(x) - 1, ny, 2)

    def yama(ad, tur, yuz, aralik, **p):
        return dict(name=ad, kind=tur, block=0, face=yuz, range=aralik, params=p)
    tam = dict(i=[[0, ny], [0, 2]], j=[[0, n[0]], [0, 2]], k=[[0, n[0]], [0, ny]])
    ps = [yama('giris', uclar['giris'][0], 'i-', tam['i'], **uclar['giris'][1]),
          yama('cikis', uclar['cikis'][0], 'i+', tam['i'], **uclar['cikis'][1]),
          yama('on', 'symmetry', 'j-', [[0, n_on], [0, 2]]),
          yama('levha', duvar, 'j-', [[n_on, n[0]], [0, 2]]),
          yama('ust', uclar['ust'][0], 'j+', tam['j'], **uclar['ust'][1]),
          yama('k0', 'symmetry', 'k-', tam['k']), yama('k1', 'symmetry', 'k+', tam['k'])]
    a = dict(schema='hrma-mesh3d/1', length_unit='m', blocks=[dict(name='levha', nodes=X)],
             interfaces=[], patches=ps, meta={})
    return a, x, y, dict(oran_x=qx, oran_y=qy)


def serbest(Re_birim, mach, T=300.0):
    """Serbest akım: T ve M verilir, basınç birim Re'den."""
    g, R = HAVA['gamma'], HAVA['R']
    c = math.sqrt(g * R * T)
    mu = SUTH['mu_ref'] * (T / SUTH['T_ref']) ** 1.5 * (SUTH['T_ref'] + SUTH['S']) / (T + SUTH['S'])
    u = mach * c
    rho = Re_birim * mu / u
    p = rho * R * T
    t = 1 + 0.5 * (g - 1) * mach ** 2
    return dict(rho=rho, u=u, p=p, T=T, mu=mu, p0=p * t ** (g / (g - 1)), T0=T * t, a=c)


def coz(a, s, turb, tol, secenek=None, butce=240.0, **vis):
    import hrma_cfd_native as m
    k = m.ns3.NavierStokes3D(a, **HAVA, viscous=dict(SUTH, turbulent=turb, **vis),
                             reference=dict(rho=s['rho'], a=s['a'], length=1.0))
    n = tuple(q - 1 for q in a['blocks'][0]['nodes'].shape[:3])
    U = np.empty((6 if turb else 5,) + n)
    U[0], U[1], U[2], U[3] = s['rho'], s['rho'] * s['u'], 0.0, 0.0
    U[4] = s['p'] / 0.4 + 0.5 * s['rho'] * s['u'] ** 2
    if turb:
        U[5] = 3.0 * s['mu']
    o = dict(tol_residual=tol, settle_tol=1e-6, max_steps=400, max_residual_calls=20000,
             cfl_start=5.0, cfl_max=1e6)
    o.update(secenek or {})
    v = k.solve_steady([U], options=o, time_budget_s=butce)
    return k, v


def ozet(v):
    return dict(neden=v['reason'], cagri=v['residual_calls'], saniye=round(v['seconds'], 1),
                kalinti=v['residual'], kalinti_sa=v['residual_turbulence'],
                adim=len(v['steps']) - 1, yuk=(round(os.getloadavg()[0], 1) if hasattr(os, 'getloadavg') else None))


def blasius(ny=48, tol=1e-9):
    """Re_L = 1e6 (L = 1), M = 0,2; c_f ⟷ 0,664/√Re_x."""
    s = serbest(1.0e6, 0.2)
    u = dict(giris=('inlet_total', dict(p0=s['p0'], T0=s['T0'])),
             cikis=('outlet_pressure', dict(p=s['p'], T=s['T'])),
             ust=('farfield', dict(p=s['p'], T=s['T'], u=s['u'])))
    a, x, _, b = levha_agi(-0.5, 1.0, ny // 2, 3 * ny // 2, 1.0e-3 * 48 / ny, 0.5, ny,
                           1.0e-4 * 48 / ny, u, 'noslip_adiabatic')
    k, v = coz(a, s, False, tol)
    w = k.wall(3)
    xc = 0.5 * (x[1:] + x[:-1])[-w['q'].shape[0]:]
    cf = w['shear'][0].mean(-1) / (0.5 * s['rho'] * s['u'] ** 2)
    re = 1.0e6 * xc
    e = cf / (0.664 / np.sqrt(re)) - 1
    m = (re >= 2e4) & (re <= 8e5)
    return dict(ozet(v), ny=ny, hucre=int(np.prod(v['U'][0].shape[1:])), **b,
                fark_maks=float(np.max(np.abs(e[m]))), fark_ort=float(np.mean(e[m])),
                ornek=[[float(np.interp(q, re, re)), float(np.interp(q, re, e))]
                       for q in (2e4, 5e4, 1e5, 2e5, 4e5, 8e5)])


def tmr(ny=96, tol=1e-8, sema='upwind1', dy=None):
    s = serbest(5.0e6, 0.2)
    u = dict(giris=('inlet_total', dict(p0=s['p0'], T0=s['T0'])),
             cikis=('outlet_pressure', dict(p=s['p'], T=s['T'])),
             ust=('farfield', dict(p=s['p'], T=s['T'], u=s['u'])))
    a, x, y, b = levha_agi(-1.0 / 3.0, 2.0, ny // 4, 3 * ny // 4, 2.0e-3 * 96 / ny, 1.0, ny,
                           dy or 4.0e-6 * 96 / ny, u, 'noslip_adiabatic')
    k, v = coz(a, s, True, tol, sa_scheme=sema)
    w = k.wall(3)
    xc = 0.5 * (x[1:] + x[:-1])[-w['q'].shape[0]:]
    q = 0.5 * s['rho'] * s['u'] ** 2
    cf = w['shear'][0].mean(-1) / q
    c = float(np.interp(TMR_X, xc, cf))
    # Log bölgesi, TMR istasyonunda.
    i = int(np.argmin(np.abs(xc - TMR_X))) + (len(x) - 1 - len(xc))
    U = v['U'][0]
    ux = (U[1] / U[0])[i].mean(-1)
    j = i - (len(x) - 1 - len(xc))
    ut = math.sqrt(w['shear'][0].mean(-1)[j] / w['rho_wall'].mean(-1)[j])
    yc = np.moveaxis(k.centres(0), 0, -1)[i, :, 0, 1]
    yp = yc * ut * w['rho_wall'].mean(-1)[j] / w['mu_wall'].mean(-1)[j]
    lg = (yp > 30) & (yp < 400)
    sap = ux / ut - (np.log(yp) / 0.41 + 5.0)
    return dict(ozet(v), ny=ny, hucre=int(np.prod(U.shape[1:])), sema=sema, **b, cf=c,
                tmr_oran=c / TMR_CF[0] - 1, y_plus_ilk=float(w['y_plus'].mean(-1)[j]),
                log_sapma_maks=float(np.max(np.abs(sap[lg]))), log_sapma_ort=float(np.mean(sap[lg])),
                mu_t_mu=v['mu_t_over_mu_max'],
                cf_egri=[[float(q * 5e6), float(np.interp(q, xc, cf))]
                         for q in (0.5, 0.6, 0.8, 1.0, 1.2, 1.36)])


if __name__ == '__main__':
    n = [int(q) for q in sys.argv[2:3]]
    print(json.dumps(dict(blasius=blasius, tmr=tmr)[sys.argv[1]](*n), ensure_ascii=False))
