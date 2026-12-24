# -*- coding: utf-8 -*-
"""İptal gecikmesi: 207 360 hücreli 3B Euler çözümü başka iş parçacığından durdurulur.

    PYTHONPATH=<build>/fast/site:<depo> python native/cfd/tools/hiz/iptal.py <çıktı.json>

Gecikme = bayrağın kalkması → ``solve_steady``'nin dönmesi. Kıyas ölçüsü: aynı
iş parçacığı sayısıyla bir kalıntı süresi ve bildirim aralığı.
"""
import json
import math
import os
import pathlib
import sys
import threading
import time

sys.path[:0] = [str(pathlib.Path(__file__).resolve().parents[4])]

import hrma_cfd_native as m  # noqa: E402
from hrma.cfd_native import vakalar as v  # noqa: E402

ARALIK_S = 0.2


def main():
    ni, nj, nk = 120, 36, 48
    aci = math.radians(1.25) * nk
    U = [v._start_3d(v._grid_2d(ni, nj), nk, aci)]
    c = m.e3.Euler3D(v._wedge(ni, nj, nk, aci), gamma=v.GAS['gamma'], R=v.GAS['R'])
    son = []
    for n in (1, 4, 8):
        m.set_cfd_threads(n)
        kal = []
        for _ in range(6):
            t = time.perf_counter()
            c.residual(U)
            kal.append(time.perf_counter() - t)
        gecik = []
        for bekle in (0.7, 1.1, 1.6):
            dur, an = threading.Event(), [0.0]

            def durdur():
                an[0] = time.perf_counter()
                dur.set()
            z = threading.Timer(bekle, durdur)
            z.start()
            d = c.solve_steady(U, options=dict(max_steps=5000), progress=lambda p: not dur.is_set(),
                               progress_interval_s=ARALIK_S)
            gecik.append(time.perf_counter() - an[0])
            assert d['reason'] == 'cancelled', d['reason']
        son.append(dict(iplik=n, kalinti_ms=round(1e3 * min(kal), 2), aralik_s=ARALIK_S,
                        gecikme_s=[round(x, 3) for x in gecik],
                        sinir_s=round(ARALIK_S + 2.0 * sorted(kal)[3], 3),
                        yuk=(round(os.getloadavg()[0], 1) if hasattr(os, 'getloadavg') else None)))
        print(json.dumps(son[-1], ensure_ascii=False), flush=True)
    pathlib.Path(sys.argv[1]).write_text(json.dumps(son, ensure_ascii=False, indent=1) + '\n',
                                         encoding='utf-8')


if __name__ == '__main__':
    main()
