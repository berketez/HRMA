#!/usr/bin/env python3
"""Üfleyen silindir (Taylor–Culick): kapalı baş, duvardan düzgün üfleme (KABUL O1–O3).

ÇÖZÜM (türetim): sıkıştırılamaz, sürtünmesiz, eksenel simetrik, u_z = z f(r). Akı işlevi
ψ = V_w R z sin(π r²/2R²): u_r = −(V_w R/r) sin(π r²/2R²), u_z = (π V_w z/R) cos(π r²/2R²).
Duvarda u_r = −V_w ve u_z = 0 (kaymama), eksende düzgün; süreklilik özdeş sağlanır.
ω_θ/r = (π²/R⁴) ψ yalnız ψ'nin işlevidir: dönel, sürtünmesiz denklem kesin çözülür.
Bu vakada Re_w = ρV_wR/μ = 1000 ve çıkışta M ≈ 0,08: viskoz ve sıkışma payı ≤ ~%0,5.
"""
import argparse
import json
import pathlib
import sys
import time

import numpy as np

KOK = pathlib.Path(__file__).resolve().parents[4]
sys.path.insert(0, str(KOK))
from hrma.cfd import chamber_core as cc                          # noqa: E402
from hrma.cfd import chamber_grid as cg                          # noqa: E402

GAMMA, R_GAS, T0, P0 = 1.2, 350.0, 3000.0, 30.0e5
RADIUS, LENGTH = 0.02, 0.16


def kur(ni, nj, v_w=2.8, re_w=1000.0):
    rho = P0 / (R_GAS * T0)
    gaz = cc.ChamberGas(GAMMA, R_GAS, T0, P0, 2.0, rho * v_w * RADIUS / re_w, 0.0, 0.8)
    kenar = np.linspace(0, RADIUS, nj + 1)
    g = cg.build_grid(np.linspace(0, LENGTH, ni + 1), np.full(ni + 1, RADIUS), kenar)
    akis = cc.ChamberFlow(g, gaz, [], wall_mdot=np.full(ni, rho * v_w), wall_Z=gaz.Z_t, wall_T=T0,
                          heat_release='none', turbulence='none', outlet_pressure=P0)
    z, r = g.z_centers, g.r_centers
    s = 0.5 * np.pi * (r / RADIUS) ** 2
    a = np.ascontiguousarray
    U0 = dict(uz=2 * v_w * z / RADIUS, ur=-v_w * r / RADIUS)   # kesin çözüm DEĞİL: düzgün profil
    Y = np.broadcast_to(cc.tagged(gaz.Z_t), (ni, nj, 2)).copy()
    akis.U, akis.RY = akis.solver.state(np.full((ni, nj), P0), np.full((ni, nj), T0), a(U0['uz']), a(U0['ur']), Y)
    kesin = dict(uz=np.pi * v_w * z / RADIUS * np.cos(s), ur=-v_w * RADIUS / r * np.sin(s))
    return akis, kesin


def hata(akis, kesin, w):
    g = akis.g
    z = g.z_centers[:, 0] / LENGTH
    out = {}
    for q in (0.3, 0.5, 0.7, 0.9):
        i = int(np.argmin(abs(z - q)))
        wgt = g.r_centers[i] * np.diff(g.R[i])
        out[q] = float(np.sqrt((wgt * (w['uz'][i] - kesin['uz'][i]) ** 2).sum() / (wgt * kesin['uz'][i] ** 2).sum()))
    return out


def coz(ni, nj, v_w=2.8, sure=120.0):
    """Üründeki yolun kendisi: ``ChamberFlow.run`` (Newton), türbülanssız."""
    akis, kesin = kur(ni, nj, v_w)
    t0 = time.time()
    akis.run(seconds=sure, tol=1e-6, cfl_start=50.0)
    w, d = akis.primitives(), akis.last
    return akis, w, dict(ni=ni, nj=nj, v_w=v_w, adim=akis.steps, sure_s=round(time.time() - t0, 1),
                         yakinsadi=akis.converged, kutle=akis.balance()['mass'], kalinti=akis.log[-1]['residual'],
                         debi=float(d['flux_out'][0]), debi_duvar=akis.m_wall,
                         mach_cikis=float((w['uz'][-1] / np.sqrt(GAMMA * w['p'][-1] / w['rho'][-1])).max()),
                         L2={str(k): v for k, v in hata(akis, kesin, w).items()})


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--ag', type=int, nargs='+', default=[1, 2, 4])
    ap.add_argument('--out')
    ap.add_argument('--sure', type=float, default=120.0)
    a = ap.parse_args()
    doc = []
    for k in a.ag:
        akis, w, s = coz(20 * k, 10 * k, sure=a.sure)
        doc.append(s)
        print(json.dumps(doc[-1]), flush=True)
    # O2: üfleme iki kat (orta ağ); biçim u_z/u_eksen, z/L = 0,7
    k = a.ag[min(1, len(a.ag) - 1)]
    bir, w1, _ = coz(20 * k, 10 * k, sure=a.sure)
    iki, w2, s2 = coz(20 * k, 10 * k, v_w=5.6, sure=a.sure)
    i = int(0.7 * 20 * k)
    f1, f2 = (w['uz'][i] / w['uz'][i, 0] for w in (w1, w2))
    doc.append(dict(vaka='ufleme_2_kat', profil_farki=float(np.abs(f2 - f1).max()), mach_cikis=s2['mach_cikis'],
                    debi_orani_hatasi=float(iki.last['flux_out'][0] / bir.last['flux_out'][0] / 2 - 1)))
    print(json.dumps(doc[-1]), flush=True)
    if a.out:
        pathlib.Path(a.out).write_text(json.dumps(doc, indent=1))
