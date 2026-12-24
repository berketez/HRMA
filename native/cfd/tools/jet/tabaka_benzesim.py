# -*- coding: utf-8 -*-
"""Sıkıştırılabilir karışım tabakasının bağımsız denetimi (SA ve SA-comp).

    python native/cfd/tools/jet/tabaka_benzesim.py 1b çıktı.json
    PYTHONPATH=<build>/fast/site python native/cfd/tools/jet/tabaka_benzesim.py 2b çıktı.json

``1b``: HRMA çekirdeği KULLANILMAZ. Düzlemsel tabaka, sınır tabakası yaklaşımı, sabit
basınç, von Mises değişkeni ψ (∂ψ/∂y = ρu), s = ψ/x, τ = ln x, ν̃ = x·N(s):
  u_τ = s u_s + (ρ²uN u_s)_s
  H_τ = s H_s + (ρ²uN [H_s/Pr_t + (1 − 1/Pr_t) u u_s])_s
  N_τ = s N_s − N + (1/u){c_b1 ρu|u_s| N + (1/σ)[ρu (N ρu N_s)_s + c_b2 (ρu N_s)²]
                      − C5 N² (ρu u_s)²/a²}
Duvardan uzakta (d → ∞) SA'nın yıkım terimi yoktur ve S̃ = |ω|; moleküler terim atılır.
Durağan çözüm benzeşim çözümüdür: her kalınlık x ile doğrusal büyür, y = x∫ds/(ρu).

``2b``: aynı vakalar çok bloklu çekirdekle (``jet_viskoz/tabaka.py``nin düzeni), aynı dört
kalınlık; ayrıca dış akım ν̃/ν, Reynolds ve ölçüm penceresi duyarlılığı.

Çıktı: C = (dδ/dx)·U_c/ΔU. Kalınlıklar: δ_ω (en dik eğim), δ_b10 (%10–90 hız),
δ_s10 (%10–90 kare), δ_θ (momentum). Deneyin sıkıştırılamaz C bantları Goodson ve ark.
2017 (arXiv 1703.08713) Tablo 2'den (:data:`C_EXPERIMENT`).
"""
import json
import os
import pathlib
import sys
import time

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[4]
CB1, CB2, SIGMA, PR_T = 0.1355, 0.622, 2.0 / 3.0, 0.9     # SA 1992; Pr_t: HRMA'nınki
GAMMA, R_AIR, P, T0 = 1.4, 287.0, 1.0e5, 300.0
C5_COMP = 3.5                                             # Spalart, AIAA 2000-2306 (NASA TMR)
C_EXPERIMENT = {'omega': (0.081, 0.091), 'b10': (0.082, 0.100),
                's10': (0.058, 0.084), 'theta': (0.016, 0.018)}
NAMES = tuple(C_EXPERIMENT)
#: (M_c, U2/U1): tabaka.py SWEEP ile aynı hız oranları; 0,05 sıkıştırılamaz sınır.
CASES = ((0.05, .7), (0.3, .7), (0.5, .6), (.75, .5), (1.0, .4), (1.5, .3), (2.0, .25))


def slessor(mc, gamma=GAMMA):
    """Slessor, Zhuang & Dimotakis 2000: Φ = (1 + 4Π_c²)^−½, Π_c = √(γ−1) ΔU/a (en büyüğü).

    Biçim arXiv 1803.09105 ("Instability of Supersonic Cold Streams Feeding Galaxies II")
    Ek B, Şekil B1 yazısından okundu; özgün makale okunmadı. Eşit a'da ΔU/a = 2M_c.
    """
    return (1.0 + 4.0 * (gamma - 1.0) * (2.0 * mc) ** 2) ** -0.5


def dimotakis(mc):
    """Dimotakis 1991: 0,8·exp(−3M_c²) + 0,2 (aynı kaynaktan okundu, Denk. 3.7)."""
    return 0.8 * np.exp(-3.0 * mc * mc) + 0.2


def thicknesses(v, y, rho):
    """v = (u − U2)/ΔU, y ile artan; dört kalınlık."""
    at = lambda q: float(np.interp(q, v, y))                      # noqa: E731
    g = rho * v * (1.0 - v)
    return {'omega': float(1.0 / np.max(np.diff(v) / np.diff(y))),
            'b10': at(0.9) - at(0.1), 's10': at(0.9 ** 0.5) - at(0.1 ** 0.5),
            'theta': float(np.sum(0.5 * (g[1:] + g[:-1]) * np.diff(y)) / rho[-1])}


def similarity(mc, r, c5, n=801, tau=12.0, dtau=2e-3, floor=1e-9):
    from scipy.linalg import solve_banded
    a = np.sqrt(GAMMA * R_AIR * T0)
    du = 2.0 * mc * a
    u1, u2 = du / (1.0 - r), r * du / (1.0 - r)
    r1, cp = P / (R_AIR * T0), GAMMA * R_AIR / (GAMMA - 1.0)
    L = 0.35 * r1 * u1 * du / (0.5 * (u1 + u2))                   # yarı genişlik, ψ/x
    s = np.linspace(-L, L, n)
    h = s[1] - s[0]
    b = 0.5 * (1.0 + np.tanh(s / (0.12 * L)))
    u = u2 + (u1 - u2) * b
    H = cp * T0 + 0.5 * (u2 ** 2 + (u1 ** 2 - u2 ** 2) * b)
    N = 0.004 * du * np.exp(-(s / (0.25 * L)) ** 2) + floor * du
    i = np.arange(1, n - 1)

    def advance(f, D, S, decay):
        """Örtük: f_τ = s f_s + (D f_s)_s + S − decay·f; iki uçta f sabit."""
        m = 0.5 * (D[1:] + D[:-1]) / h ** 2
        A = np.zeros((3, n))
        A[1] = 1.0 + dtau * decay
        drift = s[i] / (2.0 * h)
        A[1, i] += dtau * (m[i] + m[i - 1])
        A[0, i + 1], A[2, i - 1] = -dtau * (m[i] + drift), -dtau * (m[i - 1] - drift)
        A[1, 0] = A[1, -1] = 1.0
        A[0, 1] = A[2, -2] = 0.0
        q = f + dtau * S
        q[0], q[-1] = f[0], f[-1]
        return solve_banded((1, 1), A, q)
    zero = np.zeros(n)
    for _ in range(int(round(tau / dtau))):
        rho = P * cp / (R_AIR * (H - 0.5 * u * u))
        us, Ns = np.gradient(u, h), np.gradient(N, h)
        D, ru = rho ** 2 * u * N, rho * u
        un = advance(u, D, zero, zero)
        Hn = advance(H, D / PR_T, np.gradient(D * (1.0 - 1.0 / PR_T) * u * us, h), zero)
        S = (CB1 * ru * np.abs(us) * N + CB2 / SIGMA * (ru * Ns) ** 2) / u
        # (ρ/σ)(N ρu N_s)_s = (ρNρu/σ N_s)_s − ρ_s N ρu N_s/σ
        S -= np.gradient(rho, h) * N * ru * Ns / SIGMA
        N = np.maximum(advance(N, rho * N * ru / SIGMA, S, 1.0 + c5 * N * (ru * us) ** 2 * rho
                               / (GAMMA * P * u)), floor * du)
        N[0] = N[-1] = floor * du
        u, H = un, Hn
    rho = P * cp / (R_AIR * (H - 0.5 * u * u))
    y = np.concatenate([[0.0], np.cumsum(0.5 * h * (1.0 / (rho * u)[1:] + 1.0 / (rho * u)[:-1]))])
    k = 0.5 * (u1 + u2) / du                                      # eşit a: U_c = (U1 + U2)/2
    d = thicknesses((u - u2) / du, y, rho)
    return dict({q: d[q] * k for q in NAMES}, mc=mc, r=r, c5=c5, n=n,
                mc_check=float(du / (a + a) - mc))


def multiblock(mc, r, c5, length, steps, windows=((.5, .95), (.3, .6), (.6, .95)), **kw):
    sys.path[:0] = [str(ROOT), str(ROOT / 'native/cfd/tools/jet_viskoz')]
    import tabaka as t
    dom, js, info = t.run(mc, r, c5, h=.005, length=length, steps=steps, budget_s=120, **kw)
    z, rr, u = t.profile(dom, js)
    U = js.state()
    shift = U[2].shape[0] - U[1].shape[0]
    rho = np.concatenate([U[1][..., 0], U[2][shift:, :, 0]], 1)
    v = (u - info['U2']) / info['dU']
    rows = []
    for i in range(len(z)):                                       # y dıştan içe artar
        w = np.maximum.accumulate(v[i][::-1])
        rows.append(thicknesses(w + 1e-13 * np.arange(len(w)), rr[-1] - rr[::-1], rho[i][::-1]))
    k, out = info['Uc'] / info['dU'], {}
    for lo, hi in windows:
        m = (z >= lo * z[-1]) & (z <= hi * z[-1])
        out[f'{lo:g}-{hi:g}'] = {q: float(np.polyfit(
            z[m], np.array([w[q] for w in rows])[m], 1)[0] * k) for q in NAMES}
    return dict(windows=out, change=float(info['change']), steps=info['steps'],
                reason=info['reason'], mc=mc, r=r, c5=c5, options=kw,
                mc_check=float(info['dU'] / (2.0 * info['a']) - mc))


RUNS_2D = (('SA', .3, .7, 0., 3.2, 3000, {}), ('SA', 1., .4, 0., 1.6, 2500, {}),
           ('SA-comp', .3, .7, C5_COMP, 3.2, 3000, {}), ('SA-comp', 1., .4, C5_COMP, 1.6, 2500, {}),
           ('SA-comp, nu 0,3', 1., .4, C5_COMP, 1.6, 2500, {'nu_ratio': .3}),
           ('SA-comp, nu 30', 1., .4, C5_COMP, 1.6, 2500, {'nu_ratio': 30.}),
           ('SA-comp, Re x4', 1., .4, C5_COMP, 1.6, 2500, {'reynolds': 1.6e8}))


def main():
    kind, path = sys.argv[1], pathlib.Path(sys.argv[2])
    out = []
    if kind == '1b':
        for c5 in (0.0, C5_COMP):
            for mc, r in CASES:
                q = similarity(mc, r, c5)
                q['phi_experiment'] = {k: q[k] / (0.5 * sum(C_EXPERIMENT[k])) for k in NAMES}
                q['slessor'], q['dimotakis'] = float(slessor(mc)), float(dimotakis(mc))
                out.append(q)
                print(json.dumps(q), flush=True)
    else:
        for name, mc, r, c5, length, steps, kw in RUNS_2D:
            t0 = time.time()
            out.append(dict(multiblock(mc, r, c5, length, steps, **kw), name=name,
                            seconds=time.time() - t0))
            print(name, mc, json.dumps(out[-1]['windows']), flush=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(out, indent=1), encoding='utf-8')
    os.replace(tmp, path)


if __name__ == '__main__':
    main()
