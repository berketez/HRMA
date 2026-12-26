# -*- coding: utf-8 -*-
"""Norum–Seiner Mach 2 konturlu nozulu: yayımlanan ölçülerden kurulan duvar.

TM-84521 Şekil 4 (rapor s. 195) yalnız ölçüleri verir: d = 4,989 cm, d_t = 3,848 cm,
boğaz–çıkış x_t = 10,648 cm; metin (s. 3) "çıkışta akış eksene paralel, karakteristikler
yöntemiyle" der. Koordinat YOKTUR. Burada ıraksak duvar iki beşinci derece parçadır
(boğazda eğim 0 ve eğrilik 1/(2 r_t); bükümde (x_i, r_i, θ_i), eğrilik 0; çıkışta eğim ve
eğrilik 0) ve üç serbest sayı, çıkış düzleminde basınç düzgün olacak biçimde sürtünmesiz 2B
çözümle seçilir: tasarım ilkesi raporun, sayılar bizimdir. Yakınsak bölüm VARSAYIMDIR.

    PYTHONPATH=<build>/fast/site python native/cfd/tools/jet/ns_m20_nozul.py <çıktı.json>
"""
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT)]
import numpy as np  # noqa: E402

D, DT, XT = 0.04989, 0.03848, 0.10648            # m; Şekil 4
RE, RT = 0.5 * D, 0.5 * DT
GAMMA, R_AIR, T0 = 1.4, 287.0, 293.0
THROAT_CURVATURE = 1.0 / (2.0 * RT)              # varsayım: boğaz yayı 2 r_t
INLET_RADIUS, INLET_LENGTH = 2.0 * RT, 3.0 * RT  # varsayım


def quintic(x, a, b, fa, fb):
    """[a, b]'de değer, eğim ve eğrilik (fa, fb üçlüleri) tutan 5. derece."""
    h = b - a
    s = (np.asarray(x) - a) / h
    y0, d0, c0 = fa[0], fa[1] * h, fa[2] * h * h
    y1, d1, c1 = fb[0], fb[1] * h, fb[2] * h * h
    A = y1 - y0 - d0 - 0.5 * c0
    B, C = d1 - d0 - c0, c1 - c0
    return (y0 + d0 * s + 0.5 * c0 * s ** 2 + (10 * A - 4 * B + 0.5 * C) * s ** 3
            + (-15 * A + 7 * B - C) * s ** 4 + (6 * A - 3 * B + 0.5 * C) * s ** 5)


def wall(x, q):
    """r(x) [m], x = 0 boğaz. q = (x_i/x_t, (r_i − r_t)/(r_e − r_t), θ_i [°])."""
    xi, ri = q[0] * XT, RT + q[1] * (RE - RT)
    t = np.tan(np.radians(q[2]))
    x = np.asarray(x, float)
    up = quintic(x, -INLET_LENGTH, 0.0, (INLET_RADIUS, 0.0, 0.0), (RT, 0.0, THROAT_CURVATURE))
    mid = quintic(x, 0.0, xi, (RT, 0.0, THROAT_CURVATURE), (ri, t, 0.0))
    end = quintic(x, xi, XT, (ri, t, 0.0), (RE, 0.0, 0.0))
    return np.where(x < 0, up, np.where(x < xi, mid, end))


def grid(q, ni, nj, x_end=XT):
    from hrma.cfd.grid_axisym import build_grid_from_wall
    n0 = int(round(ni * 0.3))
    z = np.concatenate([np.linspace(-INLET_LENGTH, 0.0, n0 + 1),
                        np.linspace(0.0, x_end, ni - n0 + 1)[1:]])
    return build_grid_from_wall(z, wall(z, q), nj)


def euler(q, ni=100, nj=20, U=None, p0=1.0e6):
    import hrma_cfd_native as nat
    from hrma.cfd import euler_core as ec
    from hrma.cfd.steady import _isentropic_initial_state
    g = grid(q, ni, nj)
    if U is None:
        U = _isentropic_initial_state(g, p0, T0, GAMMA, R_AIR)[0]
    s = nat.solver.AxisymSolver(g, gamma=GAMMA, R=R_AIR, P0=p0, T0=T0, boundary_order=2)
    r = s.solve(np.ascontiguousarray(U), options=dict(
        tol_residual=1e-5, settle_tol=1e-5, max_steps=400, max_residual_calls=8000), time_budget_s=20)
    return g, ec.cons_to_prim_axisym(np.asarray(r['U']), GAMMA), r


def cost(q):
    """Çıkış düzleminde basıncın bağıl sapması (RMS) + bükümden sonra duvarda geri sıkışma."""
    if not (0.1 < q[0] < 0.6 and 0.05 < q[1] < 0.8 and 1.5 < q[2] < 15.0):
        return 1.0
    x = np.linspace(0, XT, 400)
    r = wall(x, q)
    if (np.diff(r) < -1e-7).any() or r.max() > RE * 1.0005:
        return 1.0
    try:
        g, w, res = euler(q)
    except Exception:                             # çözülemeyen biçim aday değildir
        return 1.0
    p = w[-1, :, 3]
    return float(np.std(p) / np.mean(p) + np.abs(np.mean(p) / 1.0e6
                 * (1 + 0.2 * 1.9953 ** 2) ** 3.5 - 1.0) * 0.2)


def main():
    from scipy.optimize import minimize
    r = minimize(cost, [0.20, 0.25, 6.0], method='Nelder-Mead',
                 options=dict(initial_simplex=[[.20, .25, 6.], [.28, .33, 6.], [.20, .22, 7.],
                                               [.15, .20, 5.5]], maxfev=140, xatol=1e-3, fatol=1e-5))
    g, w, res = euler(r.x, 200, 40)
    m = np.hypot(w[..., 1], w[..., 2]) / np.sqrt(GAMMA * w[..., 3] / w[..., 0])
    out = dict(q=list(map(float, r.x)), cost=float(r.fun), evaluations=int(r.nfev),
               exit_mach=[float(m[-1].min()), float(m[-1].max())],
               exit_pressure_rms=float(np.std(w[-1, :, 3]) / np.mean(w[-1, :, 3])),
               wall_x_m=g.z_centers[:, -1].tolist(), wall_p_over_p0=(w[:, -1, 3] / 1e6).tolist(),
               converged=bool(res['converged']))
    pathlib.Path(sys.argv[1]).write_text(json.dumps(out, indent=1), encoding='utf-8')
    print({k: v for k, v in out.items() if not k.startswith('wall')})


if __name__ == '__main__':
    main()
