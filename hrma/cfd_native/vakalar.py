# hrma/cfd_native/vakalar.py — kısa sabit vakalar (duman testi, platform ölçümü, ref ⟷ fast)
"""Üç küçük vaka: 2B lüle, 3B lüle dilimi, tankta çalkantı.

Amaç SINAMA ve SÜRE ÖLÇÜMÜDÜR; ürün sonucu değildir ve ekranda motor sonucu
diye gösterilmez. Paketli uygulamada da koşar: ``tests/`` ya da ``native/``
dizinine dayanmaz, yalnız ``hrma.cfd`` ızgarası ve yüklenen eklenti gerekir.

Geometri çözümlüdür (tek yer aşağıdaki sabitler); gaz, HRMA sıvı örneğinin
odası (5 MPa; γ ve R örnek motorun termokimyasından, tests/cfd_native/
test_ortuk_ortak.py SIVI_GAZ ile aynı sayılar).
"""

from __future__ import annotations

import math
import time

from hrma.constants import G_0

__all__ = ['CaseError', 'nozzle_2d', 'nozzle_3d', 'tank_slosh', 'smoke']

#: Gaz: HRMA sıvı örneği odası.
GAS = dict(P0=5.0e6, T0=3328.4475602858874, gamma=1.2134176416309834,
           R=399.75889134960784)
#: Sınama lülesi (m): giriş, boğaz, çıkış yarıçapı; yakınsak ve ıraksak boy.
R_INLET, R_THROAT, R_EXIT = 0.040, 0.020, 0.040
L_CONVERGENT, L_DIVERGENT = 0.050, 0.100
#: 3B vakanın çıkış basıncı (Pa); çıkış ses üstüdür, değer çözüme girmez.
P_OUTLET = 1000.0
#: Su/hava, 20 °C (CRC Handbook; native/liquid/tools/verification.py ile aynı).
WATER_AIR = dict(rho_l=998.2, rho_g=1.204, mu_l=1.002e-3, mu_g=1.82e-5, sigma=0.0)


class CaseError(RuntimeError):
    """Vaka beklenen sonucu vermedi (yakınsamadı, sonlu değil ...)."""


def _wall(ni):
    """(z, r) duvar düğümleri; boğaz tam düğümde, eğim iki yanda sıfır."""
    import numpy as np
    n1 = max(1, round(ni * L_CONVERGENT / (L_CONVERGENT + L_DIVERGENT)))
    z = np.concatenate([np.linspace(0.0, L_CONVERGENT, n1 + 1),
                        L_CONVERGENT + np.linspace(0.0, L_DIVERGENT, ni - n1 + 1)[1:]])
    con = R_THROAT + (R_INLET - R_THROAT) * 0.5 * (1 + np.cos(np.pi * z / L_CONVERGENT))
    s = np.clip((z - L_CONVERGENT) / L_DIVERGENT, 0.0, 1.0)
    div = R_THROAT + (R_EXIT - R_THROAT) * (1 - np.cos(0.5 * np.pi * s))
    return z, np.where(z <= L_CONVERGENT, con, div)


def _grid_2d(ni, nj):
    from hrma.cfd.grid_axisym import build_grid_from_wall
    z, r = _wall(ni)
    return build_grid_from_wall(z, r, nj)


def _start_2d(grid):
    import numpy as np

    from hrma.cfd.steady import _isentropic_initial_state
    return np.ascontiguousarray(_isentropic_initial_state(
        grid, GAS['P0'], GAS['T0'], GAS['gamma'], GAS['R'])[0])


def _ideal_mass_flow():
    """Boğulmuş ideal debi (kg/s), 1B."""
    g = GAS['gamma']
    return (math.pi * R_THROAT ** 2 * GAS['P0'] * math.sqrt(g / (GAS['R'] * GAS['T0']))
            * (2 / (g + 1)) ** ((g + 1) / (2 * (g - 1))))


def _finite(sozluk):
    kotu = [k for k, v in sozluk.items() if isinstance(v, float) and not math.isfinite(v)]
    if kotu:
        raise CaseError(f'sonlu olmayan sonuç: {kotu}')
    return sozluk


def nozzle_2d(native, ni=120, nj=24, *, tol=1e-9, max_steps=2000, time_budget_s=0.0):
    """Eksenel simetrik Euler lülesi, kararlı (Newton–Krylov)."""
    import numpy as np
    grid = _grid_2d(ni, nj)
    s = native.solver.AxisymSolver(grid, **GAS)
    U0 = _start_2d(grid)
    t = time.perf_counter()
    d = s.solve(U0, options=dict(tol_residual=tol, settle_tol=tol, max_steps=max_steps),
                time_budget_s=time_budget_s)
    sure = time.perf_counter() - t
    U = np.asarray(d['U'])
    rho, uz, ur = U[..., 0], U[..., 1] / U[..., 0], U[..., 2] / U[..., 0]
    p = (GAS['gamma'] - 1) * (U[..., 3] - 0.5 * rho * (uz ** 2 + ur ** 2))
    f = grid.face_i[-1]
    un = uz[-1] * f[:, 0] + ur[-1] * f[:, 1]
    m = float(np.sum(rho[-1] * un))
    F = float(np.sum(rho[-1] * uz[-1] * un + p[-1] * f[:, 0]))
    return _finite(dict(
        cells=ni * nj, converged=bool(d['converged']), stop_reason=str(d['reason']),
        residual=float(d['residual']), residual_calls=int(d['residual_calls']),
        wall_time_s=sure, mass_flow_kg_s=m, vacuum_thrust_n=F,
        discharge_ratio=m / _ideal_mass_flow(), wall_exit_pressure_pa=float(p[-1, -1])))


def _wedge(ni, nj, nk, angle):
    """2B ağın x çevresinde ``angle`` radyanlık dilimi (hrma-mesh3d/1 sözlüğü)."""
    import numpy as np
    z, rw = _wall(ni)
    r = rw[:, None] * np.linspace(0.0, 1.0, nj + 1)[None, :]
    t = np.linspace(0.0, angle, nk + 1)
    x = np.ascontiguousarray(np.stack(
        [np.broadcast_to(z[:, None, None], (ni + 1, nj + 1, nk + 1)),
         r[..., None] * np.cos(t), r[..., None] * np.sin(t)], axis=-1))
    ij, ik, jk = [[0, ni], [0, nj]], [[0, ni], [0, nk]], [[0, nj], [0, nk]]

    def patch(name, kind, face, rng, **params):
        return dict(name=name, kind=kind, block=0, face=face, range=rng, params=params)
    return {
        'schema': 'hrma-mesh3d/1', 'length_unit': 'm',
        'blocks': [dict(name='wedge', nodes=x)],
        'interfaces': [dict(a=dict(block=0, face='k-', range=ij),
                            b=dict(block=0, face='k+', range=ij),
                            transform=[1, 2, 3], rotation_deg=math.degrees(angle))],
        'patches': [patch('inlet', 'inlet_total', 'i-', jk, p0=GAS['P0'], T0=GAS['T0']),
                    patch('outlet', 'outlet_pressure', 'i+', jk, p=P_OUTLET),
                    patch('axis', 'symmetry', 'j-', ik), patch('wall', 'slip_wall', 'j+', ik)],
        'meta': {},
    }


def _start_3d(grid, nk, angle):
    import numpy as np
    U2, teta = _start_2d(grid), (np.arange(nk) + 0.5) * angle / nk
    r, mz, mr, e = (U2[..., q, None] for q in range(4))
    bir = np.ones_like(teta)
    return np.ascontiguousarray(np.stack(
        [r * bir, mz * bir, mr * np.cos(teta), mr * np.sin(teta), e * bir]))


def nozzle_3d(native, ni=60, nj=12, nk=6, *, cell_deg=7.5, tol=1e-8, max_steps=400,
              time_budget_s=0.0):
    """Aynı lülenin periyodik dilimi, 3B Euler, kararlı (debi ve itki tam çevreye)."""
    import numpy as np
    angle = math.radians(cell_deg) * nk
    grid = _grid_2d(ni, nj)
    s = native.e3.Euler3D(_wedge(ni, nj, nk, angle), gamma=GAS['gamma'], R=GAS['R'])
    U0 = _start_3d(grid, nk, angle)
    t = time.perf_counter()
    d = s.solve_steady([U0], options=dict(tol_residual=tol, settle_tol=1e-9,
                                          max_steps=max_steps, max_residual_calls=20000),
                       time_budget_s=time_budget_s)
    sure = time.perf_counter() - t
    s.residual(d['U'])
    tam, akis = 2 * math.pi / angle, s.patch_fluxes()
    U, S = np.asarray(d['U'][0])[:, -1], s.metrics(0)['face_i'][-1]
    u = U[1:4] / U[0]
    p = (GAS['gamma'] - 1) * (U[4] - 0.5 * U[0] * np.sum(u ** 2, axis=0))
    un = np.sum(np.moveaxis(u, 0, -1) * S, axis=-1)
    m = float(akis['outlet']['mass']) * tam
    return _finite(dict(
        cells=ni * nj * nk, converged=d['reason'] == 'converged', stop_reason=str(d['reason']),
        residual=float(d['residual']), residual_calls=int(d['residual_calls']),
        wall_time_s=sure, mass_flow_kg_s=m,
        vacuum_thrust_n=float(np.sum(U[0] * u[0] * un + p * S[..., 0])) * tam,
        discharge_ratio=m / _ideal_mass_flow(),
        mass_imbalance=float(-akis['inlet']['mass'] / akis['outlet']['mass'] - 1)))


def tank_slosh(liquid, n=48, *, t_end=2.0, amplitude_m=0.005):
    """1 m × 1 m kapalı tankta birinci çalkantı kipi (su/hava, 1 g), 2B."""
    import numpy as np
    h = 1.0 / n
    cm = np.ones((1, n, n))
    fx, fy = np.ones((1, n, n + 1)), np.ones((1, n + 1, n))
    fx[..., 0] = fx[..., -1] = 0.0
    fy[:, 0] = fy[:, -1] = 0.0
    x = (np.arange(n) + 0.5) * h
    yuzey = 0.5 + amplitude_m * np.cos(np.pi * x)
    c0 = np.clip(yuzey[None] / h - np.arange(n)[:, None], 0.0, 1.0)[None]
    s = liquid.LiquidSolver(
        spacing=(h, h, 1.0), cm=cm, fm=[fx, fy], c0=np.ascontiguousarray(c0),
        fluids=WATER_AIR, accel=np.array([[0.0, 0.0, -G_0, 0.0]]), openings=[],
        controls=dict(dt_max=0.005), geometry='cartesian', depth=1.0)
    v0, t = float(s.liquid_volume()), time.perf_counter()
    s.advance(t_end)
    sure, g = time.perf_counter() - t, s.history()
    return _finite(dict(
        cells=n * n, steps=int(len(g['t'])), wall_time_s=sure, t_end_s=float(g['t'][-1]),
        cg_x_final_m=float(g['cg_x'][-1]), force_x_max_n=float(np.max(np.abs(g['force_x']))),
        volume_drift=float(s.liquid_volume()) / v0 - 1.0))


def smoke(cores=('cfd', 'liquid')) -> dict:
    """Paket duman testi: yükle + tek adım. Kalıntı sonlu ve sıfırdan büyük olmalı.

    ``hrma.cfd_native.NotAvailable`` ya da ``CaseError`` fırlatır; sessiz geçiş yok.
    """
    import numpy as np

    from hrma.cfd_native import load
    sonuc = {}

    def kaydet(ad, kalinti):
        if not (math.isfinite(kalinti) and kalinti > 0.0):
            raise CaseError(f'{ad}: tek adım kalıntısı {kalinti!r} (sonlu ve > 0 olmalı)')
        sonuc[ad] = kalinti
    if 'cfd' in cores:
        native = load('cfd')
        g = _grid_2d(24, 6)
        d = native.solver.AxisymSolver(g, **GAS).solve(
            _start_2d(g), options=dict(tol_residual=1e-12, settle_tol=1e-12, max_steps=1))
        kaydet('nozzle_2d_residual', float(d['residual']))
        aci = math.radians(15.0) * 3
        s = native.e3.Euler3D(_wedge(24, 6, 3, aci), gamma=GAS['gamma'], R=GAS['R'])
        v = s.advance([_start_3d(g, 3, aci)], 1, cfl=0.4)
        kaydet('nozzle_3d_residual', float(np.sqrt(np.mean(np.asarray(
            s.residual(v['U'])[0][0])[0] ** 2))))
    if 'liquid' in cores:
        r = tank_slosh(load('liquid'), 8, t_end=0.02)
        kaydet('tank_force_n', r['force_x_max_n'])
    return sonuc
