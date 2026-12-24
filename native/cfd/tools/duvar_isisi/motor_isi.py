# -*- coding: utf-8 -*-
"""Üç örnek motorda duvar ısı akısı: ürün modülü (`hrma/cfd/wall_heat.py`) ⟷ Bartz, aynı istasyonlarda.

    python native/cfd/tools/duvar_isisi/motor_isi.py sivi kati hibrit

İstek: `istek/{sivi,kati,hibrit}.json`, bugünkü örnek projelerin (`examples/`) ekrandan giden gövdesi
(`ornek_istek.py` yazar). Duvar: sıvıda soğutma hesabının gaz tarafı yüzey eğrisi, katı ve hibritte motor
hesabının Bartz referans duvarı. Kural kapalı olsa da burada ölçmek için açılır (`enabled=True`).
"""
from __future__ import annotations

import json
import os
import sys
import time

import numpy as np

import back as B

ISTEK = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'istek')


def deney_istegi():
    """Koşu 268'in lülesi ürün modülünden: kural aralığının içindeki tek örnek. Duvar, ölçülen T_w'nin
    ortalaması (modül tek sıcaklık alır); q bu yüzden tapalarla kıyaslanmaz."""
    v, _ = B.I.vaka(268, 0.5)
    z = np.linspace(v['z0'], v['z1'], 161)
    z = np.unique(np.append(z, v['zt']))
    e = B.LV.b3(268)
    return dict(nozzle_contour=dict(points=np.stack([z, v['r'](z)], 1).tolist()), P0_Pa=v['P0'], T0_K=v['T0'],
                gamma=v['gamma'], R_J_per_kgK=v['R'], wall_temperature_K=float(np.nanmean(e['T_w'])))


def istek(ad):
    """İstek gövdesi."""
    if ad == 'deney268':
        return deney_istegi()
    with open(os.path.join(ISTEK, ad + '.json'), encoding='utf-8') as f:
        return json.load(f)


def motor(ad):
    """`ince_ag.py` için: viskozsuz vaka sözlüğü."""
    q = istek(ad)
    return dict(P0=q['P0_Pa'], T0=q['T0_K'], gamma=q['gamma'], R=q['R_J_per_kgK']), q


def main():
    from hrma.cfd import wall_heat as W
    mod = B.O.native('fast')
    for ad in sys.argv[1:] or ['sivi', 'kati', 'hibrit']:
        t0, c0 = time.time(), time.process_time()
        y = W.run(istek(ad), native=mod, enabled=True)
        y['measured'] = dict(wall_s=time.time() - t0, cpu_s=time.process_time() - c0, threads=mod.cfd_threads(),
                             load_average=os.getloadavg()[0])
        B.yaz(f'motor_{ad}.json', y)
        if y['status'] != 'ok':
            print(y)
            continue
        for g in y['grids']:
            print(ad, {k: (float(f'{v:.4g}') if isinstance(v, float) else v) for k, v in g.items()}, flush=True)
        print(ad, y['wall_heat_flux_status'], y['wall_heat_flux_reasons'], y['measured'])
        if y['heat_flux_W_m2']:
            q, b, r = (np.array(y[k]) for k in ('heat_flux_W_m2', 'bartz_heat_flux_W_m2', 'r_m'))
            i = int(np.argmin(r))
            print(ad, 'tepe %.2f MW/m², Bartz tepe %.2f; boğaz %.2f ⟷ %.2f (oran %.3f); çıkış %.2f ⟷ %.2f' % (
                q.max() / 1e6, b.max() / 1e6, q[i] / 1e6, b[i] / 1e6, q[i] / b[i], q[-3] / 1e6, b[-3] / 1e6), flush=True)


if __name__ == '__main__':
    main()
