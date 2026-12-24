# -*- coding: utf-8 -*-
"""Satır önkoşulunun parça sayısı ⟷ yakınsama: çağrı, GMRES yinelemesi, kök farkı.

    PYTHONPATH=<build>/fast/site:<depo> python native/cfd/tools/hiz/onkosul_parca.py [çıktı.json]

Parça sayısı (``precond_parts``) yalnız önkoşulu değiştirir. Her vaka ürün
toleransıyla sonuna kadar çözülür; ``kok``: parça = 1'in alanına bağıl en büyük fark.
"""
from __future__ import annotations

import json
import os
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[4]))
import numpy as np  # noqa: E402

import hrma_cfd_native as m  # noqa: E402
from hrma.cfd_native import vakalar as v  # noqa: E402
from tests.cfd_native.test_ortuk_ortak import baslangic, sivi_vaka  # noqa: E402
from tests.cfd_native.test_surucu_tekblok import _tasinim, _viskoz_ayar  # noqa: E402

PARCA = (1, 2, 4, 8, 16)


def vakalar():
    for ni, nj in ((60, 12), (120, 24), (240, 48)):
        g, k = sivi_vaka(ni, nj)
        yield f'sivi_euler_{ni}x{nj}', g, k, np.ascontiguousarray(baslangic(g, k)), None, {}
    g = v._grid_2d(120, 24)
    yield 'sok_euler_120x24', g, dict(v.GAS, Pb=0.55 * v.GAS['P0']), v._start_2d(g), None, {}
    for ni, nj in ((60, 24), (120, 48)):
        g, k = sivi_vaka(ni, nj)
        U = np.ascontiguousarray(baslangic(g, k))
        yield f'sivi_laminer_{ni}x{nj}', g, k, U, _viskoz_ayar(_tasinim(k)), {}
    g, k = sivi_vaka(60, 16)
    yield ('sivi_sa_60x16', g, k, np.ascontiguousarray(baslangic(g, k)),
           _viskoz_ayar(_tasinim(k), 'sa_neg'), dict(coupled=dict(sa_cfl=5.0, max_cycles=400)))


def main():
    son = []
    for ad, g, k, U, visk, ek in vakalar():
        kok = None
        for p in PARCA:
            c = m.solver.AxisymSolver(g, boundary_order=1, **k, viscous=visk)
            t = time.perf_counter()
            d = c.solve(U, options=dict(precond_parts=p, max_steps=600, max_residual_calls=60000), **ek)
            sure = time.perf_counter() - t
            a = d['U']
            kok = a if kok is None else kok
            fark = float(max(np.abs(a[..., q] - kok[..., q]).max() / np.abs(kok[..., q]).max()
                             for q in range(4)))
            son.append(dict(vaka=ad, parca=p, neden=d['reason'], cagri=d['residual_calls'],
                            gmres=int(sum(s['gmres_iterations'] for s in d['steps'])), kalinti=d['residual'],
                            kok=fark, sure_s=round(sure, 3), yuk=(round(os.getloadavg()[0], 1) if hasattr(os, 'getloadavg') else None)))
            print(json.dumps(son[-1], ensure_ascii=False), flush=True)
    if len(sys.argv) > 1:
        pathlib.Path(sys.argv[1]).write_text(json.dumps(son, ensure_ascii=False, indent=1) + '\n',
                                             encoding='utf-8')


if __name__ == '__main__':
    main()
