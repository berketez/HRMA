# -*- coding: utf-8 -*-
"""İş parçacığı ölçeklenmesi: 1/2/4/8, kısa pencereler.

    PYTHONPATH=<build>/fast/site:<depo> python native/cfd/tools/hiz/olcekle.py <çıktı.json> [vaka...]

Yöntem: her turda bütün iş parçacığı sayıları ART ARDA birer kez ölçülür (aynı
yük altında), ``TUR`` tur yinelenir; yayımlanan süre en küçüğüdür, ortanca ve
yük ortalaması yanında yazılır. Makine paylaşımlıysa hızlanma ALT SINIRDIR:
en küçük süre bile başka işlerle paylaşılmış çekirdeklerde alınmıştır.
"""

from __future__ import annotations

import json
import math
import os
import pathlib
import statistics
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[4]))

import numpy as np  # noqa: E402

import hrma_cfd_native as m  # noqa: E402
from hrma.cfd_native import vakalar as v  # noqa: E402

IPLIK = (1, 2, 4, 8)
TUR = int(os.environ.get('HRMA_OLCEK_TUR', '12'))


def euler_2b(ni, nj, adim):
    g = v._grid_2d(ni, nj)
    U = v._start_2d(g)
    c = m.EulerAxisym(g.face_i, g.face_j, g.volume, g.area_planar, **v.GAS)
    # Bir SSP-RK2 adımı = iki kalıntı + bir Δt.
    return lambda: c.advance(U, adim, cfl_start=0.2, cfl_max=0.2), ni * nj * adim * 2


def ortuk_2b(ni, nj, viskoz=False, parca=1):
    from tests.cfd_native.test_surucu_tekblok import _tasinim, _viskoz_ayar
    g = v._grid_2d(ni, nj)
    U = v._start_2d(g)
    c = m.solver.AxisymSolver(g, boundary_order=1, **v.GAS, viscous=_viskoz_ayar(_tasinim(v.GAS), 'sa_neg')
                              if viskoz else None)
    ek = dict(precond_parts=parca) if hasattr(m, 'set_cfd_threads') else {}   # seri taban bilmez
    sec = dict(options=dict(ek, max_steps=3, startup_max_steps=0))
    if viskoz:
        sec = dict(options=dict(ek, startup_max_steps=0), coupled=dict(max_cycles=1, sa_cfl=5.0))
    return lambda: c.solve(U, **sec), ni * nj


def euler_3b(ni, nj, nk, kip):
    aci = math.radians(1.25) * nk
    g = v._grid_2d(ni, nj)
    U = [v._start_3d(g, nk, aci)]
    c = m.e3.Euler3D(v._wedge(ni, nj, nk, aci), gamma=v.GAS['gamma'], R=v.GAS['R'])
    if kip == 'kalinti':
        return lambda: c.residual(U), ni * nj * nk
    return (lambda: c.solve_steady(U, options=dict(max_steps=1, startup_max_steps=0,
                                                   gmres_max_iterations=6)), ni * nj * nk)


def viskoz_3b(ni, nj, nk):
    aci = math.radians(1.25) * nk
    g = v._grid_2d(ni, nj)
    U = v._start_3d(g, nk, aci)
    a = v._wedge(ni, nj, nk, aci)
    for p in a['patches']:
        if p['name'] == 'wall':
            p.update(kind='noslip_adiabatic', params={})
        if p['name'] == 'outlet':
            p['params']['T'] = 1000.0
    mu = 1.0e-4
    c = m.ns3.NavierStokes3D(a, gamma=v.GAS['gamma'], R=v.GAS['R'],
                             viscous=dict(law='power', mu_ref=mu, T_ref=v.GAS['T0'], exponent=0.6,
                                          prandtl=0.72, turbulent=True))
    U = [np.ascontiguousarray(np.concatenate([U, np.full((1,) + U.shape[1:], 3.0 * mu)]))]
    return lambda: c.residual(U), ni * nj * nk


def kimya(ni, nj, kim=True):
    from hrma.chemistry import native_mechanism
    from tests.cfd_native import test_rx_ortak as r
    ch = m.chem.Chemistry(native_mechanism('n2o_c2h4_skeletal21'))
    ad = [ch.species_name(q) for q in range(ch.num_species)]
    ag = r.eksenel_ag(np.linspace(0.0, 0.04, ni + 1), np.linspace(0.0, 0.01, nj + 1))
    Yf, Yo = np.zeros(len(ad)), np.zeros(len(ad))
    Yf[ad.index('C2H4')] = Yo[ad.index('N2O')] = 1.0
    x = ag.zc / 0.04
    f = 0.06 * (1.0 + 0.8 * np.sin(2 * np.pi * x))
    Y = f[..., None] * Yf + (1.0 - f[..., None]) * Yo
    c = m.RxSolver(*ag.metrikler, chemistry=ch, flux_form='conservative', **r.PERIYODIK)
    U, RY = r.durum(c, ag, 1e6, 1500.0 + 300.0 * x, 20.0, 0.0, Y)
    return lambda: c.advance(U, RY, 2, cfl=0.4, chemistry=kim), ni * nj * 2


VAKALAR = {
    'euler2b_240x48': lambda: euler_2b(240, 48, 10),
    'euler2b_480x96': lambda: euler_2b(480, 96, 4),
    'ortuk2b_240x48': lambda: ortuk_2b(240, 48),
    'ortuk2b_240x48_parca8': lambda: ortuk_2b(240, 48, parca=8),
    'ortuk2b_480x96_parca8': lambda: ortuk_2b(480, 96, parca=8),
    'ortuk2b_sa_240x48_parca8': lambda: ortuk_2b(240, 48, True, 8),
    'euler3b_kalinti_207360': lambda: euler_3b(120, 36, 48, 'kalinti'),
    'euler3b_newton_207360': lambda: euler_3b(120, 36, 48, 'newton'),
    'viskoz3b_sa_kalinti_207360': lambda: viskoz_3b(120, 36, 48),
    'kimya21_96x32': lambda: kimya(96, 32),
    'tasinim21_96x32': lambda: kimya(96, 32, False),
}


def olc(ad):
    is_, hucre = VAKALAR[ad]()
    is_()                                             # ısınma: önbellek, havuz
    sure = {n: [] for n in IPLIK}
    yuk0 = (os.getloadavg()[0] if hasattr(os, 'getloadavg') else None)
    for _ in range(TUR):
        for n in IPLIK:
            if hasattr(m, 'set_cfd_threads'):
                m.set_cfd_threads(n)
            t = time.perf_counter()
            is_()
            sure[n].append(time.perf_counter() - t)
    en = {n: min(x) for n, x in sure.items()}
    return dict(vaka=ad, yapi=m.build_info()['build'], tur=TUR,
                en_iyi_ms={n: round(1e3 * x, 3) for n, x in en.items()},
                ortanca_ms={n: round(1e3 * statistics.median(x), 3) for n, x in sure.items()},
                ns_hucre_1=round(1e9 * en[1] / hucre, 1),
                hizlanma={n: round(en[1] / x, 2) for n, x in en.items()},
                hizlanma_ortanca={n: round(statistics.median(sure[1]) / statistics.median(x), 2)
                                  for n, x in sure.items()},
                yuk_1dk=(None if yuk0 is None else [round(yuk0, 1), round(os.getloadavg()[0], 1)]))


if __name__ == '__main__':
    son = []
    for ad in sys.argv[2:] or VAKALAR:
        son.append(olc(ad))
        print(json.dumps(son[-1], ensure_ascii=False), flush=True)
    pathlib.Path(sys.argv[1]).write_text(json.dumps(son, ensure_ascii=False, indent=1) + '\n',
                                         encoding='utf-8')
