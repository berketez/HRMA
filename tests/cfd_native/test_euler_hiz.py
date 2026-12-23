# tests/cfd_native — EULER kulvarı: Python ⟷ C++ hız ölçümü
"""Ölçüm betiği (test DEĞİL; süre iddiası yüklü makinede kararsızdır):

    HRMA_EULER_YAPI=fast /opt/anaconda3/bin/python -m tests.cfd_native.test_euler_hiz

Python tarafı kâhinin kendisidir (numba kuruluysa derlenmiş akı çekirdeği;
``HRMA_CFD_DISABLE_NUMBA=1`` saf NumPy). "Adım" = SSP-RK2: iki kalıntı + yerel
Δt. Süre, 1 s'lik pencerede en iyi tekrar. Şoklu lüle, 300 adım ısıtılmış alan.
"""

from __future__ import annotations

import os
import time

import numpy as np

from hrma.cfd import euler_core as ec
from hrma.cfd import kernels
from tests.cfd.conftest import LULE_PB_SOK, lule_gridi
from tests.cfd_native.test_euler_ortak import LULE_GAZ, cekirdek, euler, lule_baslangici

IZGARALAR = ((60, 12), (240, 48))
C_ADIM = 20


def en_iyi(f, pencere=1.0):
    f()
    en, bas = float('inf'), time.perf_counter()
    while time.perf_counter() - bas < pencere:
        t = time.perf_counter()
        f()
        en = min(en, time.perf_counter() - t)
    return en


def python_adimi(U, grid, geom):
    g = LULE_GAZ['gamma']
    ayar = (g, LULE_GAZ['R'], LULE_GAZ['P0'], LULE_GAZ['T0'])
    r1, _ = ec.residual_axisym(U, grid, *ayar, Pb=LULE_PB_SOK, geom=geom)
    dt = ec.local_dt_axisym(U, grid, g, 0.9, geom['area_i'], geom['area_j'])[..., None]
    u1 = U + dt * r1
    r2, _ = ec.residual_axisym(u1, grid, *ayar, Pb=LULE_PB_SOK, geom=geom)
    return 0.5 * (U + u1 + dt * r2)


def olc():
    arka = 'numba' if kernels.NUMBA_AVAILABLE else 'NumPy'
    yapi = cekirdek().build_info()['build']
    print(f"yük {(os.getloadavg() if hasattr(os, 'getloadavg') else ())}, NUMBA_NUM_THREADS={os.environ.get('NUMBA_NUM_THREADS')}")
    for ni, nj in IZGARALAR:
        grid = lule_gridi(ni, nj)
        geom = ec.precompute_geometry(grid)
        U, _ = lule_baslangici(grid, LULE_PB_SOK)
        e = euler(grid, **LULE_GAZ, Pb=LULE_PB_SOK)
        U = e.advance(U, 300, cfl_start=0.5, cfl_max=0.9, ramp_steps=400)['U']
        py = en_iyi(lambda: python_adimi(U, grid, geom))
        cc = en_iyi(lambda: e.advance(U, C_ADIM, cfl_start=0.9, cfl_max=0.9)) / C_ADIM
        print(f'{ni}×{nj}: Python/{arka} {py * 1e6:.0f} µs/adım, C++/{yapi} {cc * 1e6:.0f} '
              f'µs/adım ({cc / (ni * nj) * 1e9:.0f} ns/hücre) → {py / cc:.1f}×')


def test_olcum_duzenegi_ayni_isi_yapar():
    """Karşılaştırılan iki adım aynı sayıyı üretir (hız kıyası anlamlı)."""
    grid = lule_gridi(24, 6)
    U, _ = lule_baslangici(grid, LULE_PB_SOK)
    p = python_adimi(U, grid, ec.precompute_geometry(grid))
    c = euler(grid, **LULE_GAZ, Pb=LULE_PB_SOK).advance(U, 1, cfl_start=0.9, cfl_max=0.9)['U']
    olcek = np.max(np.abs(p), axis=(0, 1))
    assert np.max(np.abs(c - p) / olcek) <= 1e-12


if __name__ == '__main__':
    olc()
