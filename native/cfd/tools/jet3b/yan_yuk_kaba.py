# -*- coding: utf-8 -*-
"""Yan yük vakasının kararlı kaba çözümü (eksenel simetrik dilim).

    PYTHONPATH=<build>/fast/site python native/cfd/tools/jet3b/yan_yuk_kaba.py \
        euler --out D                 # konturun sınanması (S2)
        sa --attached-to 6 --out D    # ayrılmış akış (S3, S4), başlangıç alanı
        urans --attached-to 6 --start D/yan_yuk_sa_6.npz --dt 2.5e-6 --out D

İki adım (yalnız nozul içi, çıkış durgun ortama açık): `sa` 25 saniyelik yerel
zaman adımlı Newton ile ayrılmış akışı kurar; sonra `urans` (A17 çekirdeği) onu
zaman doğru yürütür. `sa` tek başına yetmiyor: ikinci dilimde SA'nın ν̃'sü çıkış
düzlemindeki girdapta ıraksıyor (CFL 15'te de; ölçüldü, 23 Ara 2026). `urans`
aynı alandan kararlı sürüyor ve ayrılma yeri deneye yürüyor.
"""

import argparse
import json
import pathlib
import time

import numpy as np

import vakalar as v
from hrma.cfd3d import cases_sideload as sl

import hrma_cfd_native as native

pl = v.pl
RT, PA = sl.CASE['throat_radius_m'], sl.ambient_pressure()


def euler(out, budget):
    """Yalnız nozul içi, viskozsuz; duvar basıncı p_w/p0 NPR'den bağımsızdır."""
    c, _ = sl.contour()
    x = np.concatenate([np.linspace(c[0, 0], 0.0, 50)[:-1],
                        np.linspace(0.0, 1.5 * RT, 24)[:-1],
                        np.linspace(1.5 * RT, c[-1, 0], 110)])
    rw = np.interp(x, c[:, 0], c[:, 1])
    r = rw[:, None] * np.linspace(0.0, 1.0, 37) ** 0.9
    mesh = pl.wedge_mesh({'nozzle': (np.broadcast_to(x[:, None], r.shape), r)}, {
        ('nozzle', 'i-'): ('inlet', 'inlet_total'),
        ('nozzle', 'i+'): ('outlet', 'outlet_pressure'),
        ('nozzle', 'j-'): ('axis', 'symmetry'),
        ('nozzle', 'j+'): ('nozzle_wall', 'slip_wall')}, angle_deg=5.0)
    p0, T0 = sl.CASE['p0_pa'], sl.CASE['T0_K']
    for p in mesh['patches']:
        p['params'] = {'inlet_total': {'p0': p0, 'T0': T0}, 'outlet_pressure': {
            'p': 1e-4 * p0, 'T': T0}}.get(p['kind'], {})
    s = native.e3.Euler3D(mesh, gamma=sl.GAMMA, R=sl.R_AIR, boundary_order=2)
    U = [u[:5].copy() for u in sl.start_field(mesh, attached_to=99.0)]
    r_ = s.solve_steady(U, dict(tol_residual=1e-7, settle_tol=1e-6,
                                linear_stall=0.6, freeze_limiter_below=1e-5),
                        time_budget_s=budget)
    s.residual(r_['U'])
    x, p = sl.wall_curve(mesh, s)
    m = sl.measured_pressure(50.0)
    m = m[(m[:, 0] > 1.5) & (m[:, 0] < 8.5)]
    calc = np.interp(m[:, 0] * RT, x, p) / p0
    meas = m[:, 1] / 50.0
    rel = calc / meas - 1.0
    data = {'converged': r_['converged'], 'reason': r_['reason'],
            'residual': r_['residual'], 'x_over_rt': np.round(x / RT, 4).tolist(),
            'pw_p0': p.tolist() and np.round(p / p0, 7).tolist(),
            'ports': {'x_over_rt': m[:, 0].tolist(), 'measured_pw_p0': meas.tolist(),
                      'computed_pw_p0': calc.tolist(), 'relative': rel.tolist()},
            'max_relative': float(np.abs(rel).max()),
            'rms_relative': float(np.sqrt((rel ** 2).mean()))}
    v.dump(out / 'yan_yuk_euler.json', data)
    print({k: data[k] for k in ('converged', 'residual', 'max_relative',
                                'rms_relative')}, np.round(rel, 3))


def sa(out, attached_to, budget, tol, first_cell, cfl, slice_s):
    mesh = sl.coarse_mesh(first_cell=first_cell, nozzle_only=True)
    cells = sum(int(np.prod(np.array(b['nodes'].shape[:3]) - 1))
                for b in mesh['blocks'])
    core = native.ns3.NavierStokes3D(mesh, gamma=sl.GAMMA, R=sl.R_AIR,
                                     viscous=sl.AIR, **sl.SCHEME)
    stem = f'yan_yuk_sa_{attached_to:g}'
    saved = out / f'{stem}.npz'
    if saved.exists():
        with np.load(saved) as z:
            U = [np.ascontiguousarray(z[f'u{b}']) for b in range(len(mesh['blocks']))]
    else:
        U = sl.start_field(mesh, attached_to=attached_to)
    print('hücre', cells, {b['name']: b['nodes'].shape for b in mesh['blocks']},
          flush=True)
    t0, history = time.time(), []

    def note(U):
        core.residual(U)
        x, p = sl.wall_curve(mesh, core)
        xs = sl.separation_point(x, p, PA)
        return x, p, None if xs is None else xs / RT

    # Dilim dilim: her dilimin sonunda ayrılma yeri okunur. CFL tavanı 100
    # (1000'de SA ıraksadı; ölçüldü).
    while budget - (time.time() - t0) > 5:
        r = core.solve_steady(U, dict(
            tol_residual=tol, settle_tol=1.0, cfl_start=min(5.0, cfl),
            cfl_max=cfl, linear_stall=0.6, gmres_max_iterations=40, max_steps=4000,
            max_residual_calls=200000),
            time_budget_s=min(slice_s, budget - (time.time() - t0)))
        U = r['U']
        x, p, xs = note(U)
        history.append({'reason': r['reason'], 'residual': r['residual'],
                        'residual_turbulence': r['residual_turbulence'],
                        'calls': r['residual_calls'], 'x_sep_over_rt': xs,
                        'seconds': r['seconds'], 'rejection': r['last_rejection']})
        print(history[-1], flush=True)
        if r['residual_turbulence'] > 1e3:
            print('SA ıraksıyor: bu dilim saklanmadı', flush=True)
            break
        np.savez_compressed(saved, **{f'u{b}': u for b, u in enumerate(U)})
        if r['converged'] or r['reason'] != 'time_budget':
            break
    wall = [q for q, p_ in enumerate(mesh['patches']) if p_['name'] == 'nozzle_wall']
    yp = np.concatenate([core.wall(q)['y_plus'].ravel() for q in wall])
    f = core.patch_fluxes()
    v.dump(out / f'{stem}.json', {
        'case': sl.CASE['name'], 'cells': cells, 'attached_to': attached_to,
        'first_cell_m': first_cell, 'history': history, 'x_sep_over_rt': xs,
        'converged': bool(r['converged']), 'x_over_rt': np.round(x / RT, 4).tolist(),
        'pw_pa': np.round(p / PA, 6).tolist(),
        'y_plus': [float(yp.min()), float(np.median(yp)), float(yp.max())],
        'patch_mass': {k: q['mass'] for k, q in f.items()}, 'meta': {
            k: q for k, q in mesh['meta'].items() if k != 'validation'}})
    print('x_s/r*', xs, 'y+', yp.min(), np.median(yp), yp.max())


def urans(out, attached_to, budget, dt, first_cell, start=None):
    """Zaman doğru ilerleme; aynı komut yeniden verilirse kaldığı yerden sürer."""
    from yan_yuk import load_core
    nat, un = load_core()
    mesh = sl.coarse_mesh(first_cell=first_cell, nozzle_only=True)
    core = nat.urans3.Urans3D(mesh, gamma=sl.GAMMA, R=sl.R_AIR, viscous=sl.AIR,
                              **sl.SCHEME)
    stem = f'yan_yuk_urans_{attached_to:g}'
    folder, record = out / f'{stem}_ara', out / f'{stem}.json'
    setup = {'attached_to': attached_to, 'first_cell_m': first_cell}
    trace = json.loads(record.read_text())['trace'] if record.exists() else []
    begun, told = time.time(), [0.0]
    left = lambda: max(1.0, budget - (time.time() - begun))

    def note():
        x, p = sl.wall_curve(mesh, core)
        xs = sl.separation_point(x, p, PA)
        trace.append([core.time, None if xs is None else xs / RT,
                      float(np.interp(9.73 * RT, x, p) / PA)])
        return x, p

    def progress(_s, done, _n, d):
        if done % 10 == 0:
            note()
        if time.time() - told[0] > 20.0:
            told[0] = time.time()
            print(f'{time.time() - begun:.0f} s adım {done} t {core.time * 1e3:.4f} ms '
                  f'x_s/r* {trace[-1][1] if trace else None} iç '
                  f'{d["inner_iterations"]}', flush=True)
    if (folder / 'durum.json').exists():
        un.load_checkpoint(folder, core, mesh, setup=setup)
        r = {'reason': 'completed'}
        print(f'sürdürüldü t = {core.time * 1e3:.4f} ms', flush=True)
    else:
        if start is None:
            core.start(sl.start_field(mesh, attached_to=attached_to))
        else:                              # kararlı Newton'un sağlam dilimi
            with np.load(start) as z:
                core.start([np.ascontiguousarray(z['u0'])])
        print('hücre', core.cells, flush=True)
        r = un.ramp(core, mesh, dt_first=dt / 16, dt=dt, hold=4, time_budget_s=left(),
                    progress=progress)
        print('rampa', r['reason'], core.time, r['last_rejection'], flush=True)
    if r['reason'] == 'completed':
        r = un.run(core, mesh, dt=dt, steps=10 ** 6, time_budget_s=left(),
                   progress=progress)
    un.save_checkpoint(folder, core, mesh, setup=setup)
    x, p = note()
    U = core.state()['U']
    np.savez_compressed(out / f'{stem}.npz', **{f'u{b}': u for b, u in enumerate(U)})
    m = sl.measured_pressure(25)
    late = [q[1] for q in trace if q[0] > 0.7 * core.time and q[1] is not None]
    v.dump(record, {
        'case': sl.CASE['name'], 'method': 'URANS-SA, eksenel simetrik dilim, BDF2',
        'cells': core.cells, 'attached_to': attached_to, 'dt_s': dt,
        'first_cell_m': first_cell, 'reason': r['reason'], 'time_s': core.time,
        'steps': int(core.state()['steps']), 'seconds': time.time() - begun,
        'x_sep_over_rt': trace[-1][1],
        'x_sep_last_30_percent': [min(late), float(np.mean(late)), max(late)]
        if late else None, 'trace': trace,
        'x_over_rt': np.round(x / RT, 4).tolist(), 'pw_pa': np.round(p / PA, 6).tolist(),
        'measured': m.tolist(), 'port_difference_pa': np.round(
            np.interp(m[:, 0] * RT, x, p) / PA - m[:, 1], 4).tolist()})
    print('SON', r['reason'], f't {core.time * 1e3:.3f} ms x_s/r*', trace[-1][1],
          [min(late), max(late)] if late else None, flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('kind', choices=('euler', 'sa', 'urans'))
    ap.add_argument('--out', type=pathlib.Path, required=True)
    ap.add_argument('--attached-to', type=float, default=6.0)
    ap.add_argument('--budget-s', type=float, default=280.0)
    ap.add_argument('--dt', type=float, default=1e-5)
    ap.add_argument('--start', type=pathlib.Path, help='urans: başlangıç .npz')
    ap.add_argument('--cfl', type=float, default=100.0)
    ap.add_argument('--slice-s', type=float, default=60.0)
    ap.add_argument('--tol', type=float, default=1e-5)
    ap.add_argument('--first-cell', type=float, default=5e-6)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    if a.kind == 'euler':
        euler(a.out, a.budget_s)
    elif a.kind == 'urans':
        urans(a.out, a.attached_to, a.budget_s, a.dt, a.first_cell, a.start)
    else:
        sa(a.out, a.attached_to, a.budget_s, a.tol, a.first_cell, a.cfl, a.slice_s)


if __name__ == '__main__':
    main()
