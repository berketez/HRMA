# -*- coding: utf-8 -*-
"""3B çekirdeğin hızı (H1): hücre başına kalıntı, Δt ve kararlı çözüm süreleri.

    PYTHONPATH=<build>/fast/site:<depo> python native/cfd/tools/euler3d/hiz_olc.py [n]

Bükülmüş kutuda (tek blok, n³ hücre, pürüzsüz ve şoklu alan) ``residual`` en iyi
ve ortanca İŞLEMCİ süresi (makine paylaşımlı; duvar saati şişer). Tek iş
parçacığı. Çıktı: JSON satırları (yük ortalaması dahil).
"""

from __future__ import annotations

import json
import os
import pathlib
import statistics
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[4]))

import numpy as np  # noqa: E402

import hrma_cfd_native as m  # noqa: E402
from tests.cfd_native import test_e3_ortak as o  # noqa: E402


def olc(n, atlama, limiter='minmod', tekrar=9):
    n = (n, n, n) if np.isscalar(n) else n
    x = o.izgara_dugumleri(n, o.bukum)
    a = o.tek_blok(x, o.hepsi('farfield', p=2e5, T=600.0, u=[300.0, 90.0, -60.0]))
    s = m.e3.Euler3D(a, **o.HAVA, limiter=limiter, shock_band_flux='hll')
    U = o.karisik_alan(a, o.HAVA, atlama=atlama)
    if not atlama:
        c = o.merkez(x)
        w = np.stack([1.2 + 0.1 * np.sin(c[..., 0]), 300 + 20 * c[..., 1], 90 + 0 * c[..., 0],
                      -60 + 10 * c[..., 2], 2e5 * (1 + 0.05 * np.cos(c[..., 1]))])
        U = [o.cons(w, o.HAVA['gamma'])]
    sure = []
    for _ in range(tekrar):
        t = time.process_time()
        _, b = s.residual(U)
        sure.append(time.process_time() - t)
    N = int(np.prod(n))
    return dict(n=n, hucre=N, atlama=atlama, sinirlayici=limiter, **b,
                en_iyi_ns=1e9 * min(sure) / N, ortanca_ns=1e9 * statistics.median(sure) / N,
                yuk=(os.getloadavg()[0] if hasattr(os, 'getloadavg') else None), yapi=m.build_info()['build'])


if __name__ == '__main__':
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 64
    for boy in ((n, n, n), (2 * n, n, n // 2)):
        for at in (0.0, 0.35):
            print(json.dumps(olc(boy, at)), flush=True)
