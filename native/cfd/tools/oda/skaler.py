#!/usr/bin/env python3
"""Z taşınımının analitik sınaması: düz akışta merkez kaynağın yayılması (KABUL O4).

Düzgün hızlı (kaymalı duvar), sabit D'li boruda, girişte r < a için Z = 1:
    Z = a²/R² + Σ_k c_k J₀(λ_k r) e^{m_k z},  J₁(λ_k R) = 0,  m_k = (Pe − √(Pe² + 4λ_k²))/2,
    c_k = [2a J₁(λ_k a)/(λ_k R² J₀²(λ_k R))]/(1 − m_k/Pe),  Pe = U/D   (eksenel difüzyon dahil).
Bölen, çözücünün giriş koşulundan gelir: yüzden giren TOPLAM Z akısı (taşınım + difüzyon)
ρU·Z_giriş'tir (rx_bc.hpp mass_flux), yani Z − (1/Pe)∂Z/∂z = Z_giriş. İlk koşuda yüzde Z'nin
kendisini vermiştim; ince ağda hata 1,8e-3'ten 2,5e-3'e çıktı ve farkı bu ele verdi.
Akış çözücünün kendi düzgün akımıdır; Z ``solve_mixture_fraction`` ile çözülür (ürün yolu).
"""
import argparse
import json
import pathlib
import sys

import numpy as np
from scipy.special import j0, j1, jn_zeros

KOK = pathlib.Path(__file__).resolve().parents[4]
sys.path.insert(0, str(KOK))
from hrma.cfd import chamber_core as cc                          # noqa: E402
from hrma.cfd import chamber_grid as cg                          # noqa: E402
from hrma.cfd.mixture_fraction import solve_mixture_fraction     # noqa: E402

R, L, A, U = 0.02, 0.10, 0.01, 60.0
G, RG, T, P, SC = 1.2, 350.0, 3000.0, 30.0e5, 0.8


def kesin(z, r, D, n=400):
    lam = jn_zeros(1, n) / R
    pe = U / D
    c = 2 * A * j1(lam * A) / (lam * R ** 2 * j0(lam * R) ** 2)
    m = -2 * lam ** 2 / (pe + np.sqrt(pe ** 2 + 4 * lam ** 2))
    c = c / (1.0 - m / pe)
    return (A / R) ** 2 + np.einsum('k,k...,k...->...', c, j0(lam.reshape(-1, 1, 1) * r), np.exp(m.reshape(-1, 1, 1) * z))


def coz(ni, nj, ikinci=True, peclet=60.0):
    """peclet = U R/D."""
    rho = P / (RG * T)
    D = U * R / peclet
    k = cc.ChamberGas(G, RG, T, P, 2.0, rho * D * SC, 0.0, SC)          # Sc = Pr = 0,8: D = μ/(ρ Sc)
    kenar = np.linspace(0, R, nj + 1)
    g = cg.build_grid(np.linspace(0, L, ni + 1), np.full(ni + 1, R), kenar)
    m = rho * U
    b = [cg.Band('fuel', A / 2, m * np.pi * A ** 2, U, A, 1, 0.0, A),
         cg.Band('oxidizer', (A + R) / 2, m * np.pi * (R ** 2 - A ** 2), U, R - A, 1, A, R)]
    akis = cc.ChamberFlow(g, k, b, heat_release='none', turbulence='none', outlet_pressure=P, wall_kind='slip')
    bir = lambda x: np.full((ni, nj), float(x))
    akis.U, akis.RY = akis.solver.state(bir(P), bir(T), bir(U), bir(0.0), np.broadcast_to(cc.tagged(0.25), (ni, nj, 2)).copy())
    Z, bilgi = solve_mixture_fraction(akis, second_order=ikinci)
    e = kesin(g.z_centers, g.r_centers, D)
    i = g.z_centers[:, 0] > 0.1 * L                                      # girişteki basamak hariç
    w = g.volume[i]
    L2 = float(np.sqrt((w * (Z[i] - e[i]) ** 2).sum() / (w * e[i] ** 2).sum()))
    return dict(ni=ni, nj=nj, L2=L2, denge=bilgi['balance'], tasma=bilgi['overshoot'], yineleme=bilgi['iterations'],
                yakinsadi=bilgi['converged']), Z, e, akis


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--out')
    a = ap.parse_args()
    doc = [coz(25 * n, 12 * n)[0] for n in (1, 2, 4)]
    for x, y in zip(doc, doc[1:]):
        y['mertebe'] = float(np.log2(x['L2'] / y['L2']))
    for x in doc:
        print(json.dumps(x))
    if a.out:
        pathlib.Path(a.out).write_text(json.dumps(doc, indent=1))
