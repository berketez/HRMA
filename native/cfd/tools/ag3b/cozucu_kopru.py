# -*- coding: utf-8 -*-
"""Bu kulvarın ağları ⟷ 3B Euler çekirdeği (kulvar ``v35/cfd3b-cekirdek``).

    PYTHONPATH=<hrma_cfd_native bulunan site dizini> \
        python native/cfd/tools/ag3b/cozucu_kopru.py serbest|lule

``serbest``: bütün yamalar aynı duruma sahip uzak alana çevrilir; kalıntı
yalnız arayüz eşlemesi, periyodik dönüş ve metrikler doğruysa sıfırdır.
``lule``: kararlı sıvı nozul; debi ve vakum itkisi 2B çözücüyle kıyaslanır.
Çekirdek bu dalda YOK; betik yalnız iki kulvarın sözleşmede buluştuğunu ölçer.
"""
from __future__ import annotations

import copy
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

import hrma_cfd_native as native  # noqa: E402
import numpy as np  # noqa: E402

from hrma.cfd3d import mesh3d as m3  # noqa: E402
from hrma.cfd3d import nozzle_mesh as nm  # noqa: E402
from hrma.cfd3d import plume_mesh as pm  # noqa: E402
from hrma.cfd3d import port_mesh as po  # noqa: E402
from tests.cfd3d.ortak import KONTUR  # noqa: E402

G, R = 1.4, 287.05


def conserved(w, shape):
    rho, u, p = w[0], np.array(w[1:4]), w[4]
    q = np.array([rho, *(rho * u), p / (G - 1) + 0.5 * rho * u @ u])
    return np.ascontiguousarray(np.broadcast_to(q[:, None, None, None],
                                                (5,) + shape))


def freestream(ad, M, u):
    M = copy.copy(M)
    p, T = 1.0e5, 300.0
    M['patches'] = [dict(q, kind='farfield', params=dict(p=p, T=T, u=list(u)))
                    for q in M['patches']]
    c = native.e3.Euler3D(M, gamma=G, R=R)
    rho = p / (R * T)
    U = [conserved((rho, *u, p), m3.cells(b)) for b in M['blocks']]
    r = c.residual(U)
    r = r[0] if isinstance(r, tuple) else r
    a = np.sqrt(G * R * T)
    # Ölçek: |F| S_max / V her hücrede; kalıntı hacme bölünmüş döner.
    worst = 0.0
    speed = np.linalg.norm(u) + a
    f = np.array([rho * speed, *([rho * speed ** 2] * 3), rho * speed ** 3])
    for b, q in zip(M['blocks'], r):
        X = b['nodes']
        V = m3.cell_volumes(X)
        si, sj, sk = (np.linalg.norm(s, axis=-1) for s in m3.face_vectors(X))
        S = np.maximum.reduce([si[1:], si[:-1], sj[:, 1:], sj[:, :-1],
                               sk[:, :, 1:], sk[:, :, :-1]])
        worst = max(worst, float((np.abs(q) * V / S
                                  / f[:, None, None, None]).max()))
    print(f'{ad:28s} hücre {m3.cell_count(M):8d}  serbest akım kalıntısı '
          f'{worst:.1e} |F|·S_ref', flush=True)


def serbest():
    c = KONTUR['liquid']
    egik, eksen = (250.0, 80.0, -60.0), (250.0, 0.0, 0.0)
    kw, T = dict(check=False), dict(lip_thickness=0.0115)
    freestream('nozul (tam çevre)', nm.nozzle_mesh(c, n_core=12, **kw), egik)
    for N in (2, 3, 6):
        freestream(f'sektör 2π/{N}', nm.nozzle_mesh(c, n_core=12, sector=N, **kw),
                   eksen)
    freestream('tek jet', pm.plume_mesh(c, n_core=12, jet_length=3.0, **T, **kw), egik)
    for N in (2, 3, 5):
        for dilim in (False, True):          # dilimde akış eksen boyunca olmalı
            freestream(f'demet {N}' + ' dilim' * dilim, pm.cluster_mesh(
                c, N, n_core=16, jet_length=1.0, upstream=.5, periodic=dilim,
                **T, **kw), eksen if dilim else egik)
    from tests.cfd3d.test_jet_ve_port_agi import DAIRE, VAGON
    boy = dict(port_length=.05, aft_length=.04)
    freestream('4 port', po.port_mesh(KONTUR['hybrid4'], DAIRE, n_core=16, **boy,
                                      **kw), egik)
    freestream('vagon 6', po.port_mesh(KONTUR['hybrid4'], VAGON, n_core=12, **boy,
                                       **kw), egik)


def lule():
    from hrma.cfd import euler_core as ec
    from tests.cfd_native.test_ortuk_ortak import (SIVI_KONTUR, baslangic,
                                                   sivi_vaka)
    c = np.array(SIVI_KONTUR)

    def sol2(ni, nj):
        g, k = sivi_vaka(ni, nj)
        s = native.solver.AxisymSolver(g, boundary_order=1, **k).solve(
            np.ascontiguousarray(baslangic(g, k)),
            options=dict(tol_residual=1e-10, settle_tol=1e-10, max_steps=2000,
                         max_residual_calls=100000))
        assert s['converged'], s['reason']
        w = ec.cons_to_prim_axisym(np.asarray(s['U']), k['gamma'])
        un = np.sum(w[-1, :, 1:3] * g.face_i[-1], -1)
        rho, uz, p = w[-1, :, 0], w[-1, :, 1], w[-1, :, 3]
        return g, k, np.asarray(s['U']), float((rho * un).sum()), float(
            (rho * uz * un + p * g.face_i[-1, :, 0]).sum())
    g, k, U2, m2, F2 = sol2(240, 48)
    print(f'2B 240×48: debi {m2:.5f} kg/s, vakum itkisi {F2:.2f} N')
    for n, wn in ((8, 0.5), (16, 0.5), (16, 0.0), (32, 0.5), (32, 0.0)):
        M = nm.nozzle_mesh(c, n_core=n, wall_normal=wn, check=False,
                           growth_axial=nm.GROWTH_AXIAL ** (16 / n))
        for q in M['patches']:
            q['params'] = ({'p0': k['P0'], 'T0': k['T0']}
                           if q['kind'] == 'inlet_total' else {})
            if q['kind'] == 'outlet_pressure':
                q['params'] = {'p': 1.0}
        t = time.perf_counter()
        e = native.e3.Euler3D(M, gamma=k['gamma'], R=k['R'])
        U, zc, rw = [], g.z_centers[:, 0], g.R[:, -1]
        for b in M['blocks']:
            X = b['nodes']
            m = sum(X[a:X.shape[0] - 1 + a, d:X.shape[1] - 1 + d,
                      f:X.shape[2] - 1 + f] for a in (0, 1) for d in (0, 1)
                    for f in (0, 1)) / 8.0
            r = np.hypot(m[..., 1], m[..., 2])
            i = np.clip(np.searchsorted(zc, m[..., 0]), 0, g.ni - 1)
            j = np.clip((r / np.interp(m[..., 0], g.Z[:, -1], rw) * g.nj)
                        .astype(int), 0, g.nj - 1)
            w = U2[i, j]
            U.append(np.ascontiguousarray(np.stack(
                [w[..., 0], w[..., 1], w[..., 2] * m[..., 1] / r,
                 w[..., 2] * m[..., 2] / r, w[..., 3]])))
        s = e.solve_steady(U, options=dict(tol_residual=1e-7, settle_tol=1e-7,
                                           max_steps=300,
                                           max_residual_calls=20000),
                           time_budget_s=50.0)
        e.residual(s['U'])
        fl = e.patch_fluxes()
        out = sum(v['mass'] for a, v in fl.items() if a.startswith('outlet'))
        inn = sum(v['mass'] for a, v in fl.items() if a.startswith('inlet'))
        F = 0.0
        for q in M['patches']:
            if q['kind'] != 'outlet_pressure':
                continue
            V = s['U'][q['block']][:, -1]
            S = m3.face_vectors(M['blocks'][q['block']]['nodes'][-2:])[0][-1]
            u = V[1:4] / V[0]
            p = (k['gamma'] - 1) * (V[4] - 0.5 * V[0] * (u * u).sum(0))
            F += float((V[1] * (np.moveaxis(u, 0, -1) * S).sum(-1)
                        + p * S[..., 0]).sum())
        print(f'3B n_core {n}, wall_normal {wn}: {m3.cell_count(M)} hücre, '
              f'{s["reason"]}, {s["residual_calls"]} çağrı, '
              f'{time.perf_counter() - t:.0f} s; debi {out / m2 - 1:+.3%}, itki '
              f'{F / F2 - 1:+.3%}, giren+çıkan {(inn + out) / out:+.1e}',
              flush=True)


if __name__ == '__main__':
    {'serbest': serbest, 'lule': lule}[sys.argv[1]]()
