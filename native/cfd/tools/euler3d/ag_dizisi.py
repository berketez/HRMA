# -*- coding: utf-8 -*-
"""Kaba ağdan ince ağa başlatma (ağ dizisi) ölçümü: tam çevre O-H lülesi.

    PYTHONPATH=<build>/fast/site:<depo> python native/cfd/tools/euler3d/ag_dizisi.py \
        [kaba_tol] ni:nc:nr ni:nc:nr …      (her ağ öncekinin tam iki katı)

Her düzeyin çözümü bir sonrakine hücre hücre (parçalı sabit) taşınır; son ağ
1B izantropik başlangıçla da çözülür. Yazılan: kalıntı çağrısı ve işlemci süresi.
"""

from __future__ import annotations

import json
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[4]))

import numpy as np  # noqa: E402

from tests.cfd_native import test_e3_cozucu as t  # noqa: E402
from tests.cfd_native import test_e3_ortak as o  # noqa: E402

INCE_TOL = 1e-8


def izantropik(ni, nc, nr, a, k):
    """1B izantropik başlangıç (test_e3_cozucu.oh_kos ile aynı kural)."""
    from tests.cfd_native.test_ortuk_ortak import baslangic, sivi_vaka
    nj = nc // 2 + nr
    ilk = baslangic(sivi_vaka(ni, nj)[0], k)
    _, rw = o.sivi_duvar(ni)
    U = []
    for b in a['blocks']:
        m = o.merkez(b['nodes'])
        r = np.hypot(m[..., 1], m[..., 2])
        j = np.minimum((r / (0.5 * (rw[1:] + rw[:-1]))[:, None, None] * nj).astype(int), nj - 1)
        q = ilk[np.arange(ni)[:, None, None], j]
        U.append(np.ascontiguousarray(np.stack(
            [q[..., 0], q[..., 1], q[..., 2] * m[..., 1] / r, q[..., 2] * m[..., 2] / r,
             q[..., 3]])))
    return U


def coz(ag, U, k, tol, **ek):
    a = o.lule_oh(*ag)
    c = t._cekirdek(a, gamma=k['gamma'], R=k['R'])
    U = izantropik(*ag, a, k) if U is None else U
    s = time.process_time()
    v = c.solve_steady(U, options=dict(tol_residual=tol, settle_tol=max(tol, 1e-8), max_steps=400,
                                       max_residual_calls=40000, **ek))
    s = time.process_time() - s
    print(json.dumps(dict(ag=ag, hucre=c.mesh_report()['cells'], tol=tol, neden=v['reason'],
                          cagri=v['residual_calls'], islemci_s=round(s, 2), **ek)), flush=True)
    return v['U'], s


if __name__ == '__main__':
    kaba = float(sys.argv[1])
    aglar = [tuple(int(q) for q in x.split(':')) for x in sys.argv[2:]]
    gaz = dict(t.lule_2b.__globals__['HAVA'], **o.SIVI_GAZ)
    U, toplam = None, 0.0
    for m, ag in enumerate(aglar):
        son = m == len(aglar) - 1
        ek = dict(startup_max_steps=0) if m and son else {}
        for secenek in ([{}, ek] if ek else [{}]):
            V, s = coz(ag, U, gaz, INCE_TOL if son else kaba, **secenek)
        toplam += s
        U = [np.ascontiguousarray(u.repeat(2, 1).repeat(2, 2).repeat(2, 3)) for u in V]
    print('dizi toplam işlemci s (son seçenekle)', round(toplam, 2))
    coz(aglar[-1], None, gaz, INCE_TOL)
