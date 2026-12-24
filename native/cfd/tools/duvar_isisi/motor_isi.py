# -*- coding: utf-8 -*-
"""Üç örnek motorda duvar ısı akısı: ürün modülü (`hrma/cfd/wall_heat.py`) ⟷ Bartz, aynı istasyonlarda.

    python native/cfd/tools/duvar_isisi/motor_isi.py sivi kati hibrit

Kontur, gaz, oda koşulu: `/Users/apple/HRMA-calisma/2026-12-22/veri/{liquid,solid,hybrid}.json` (ürünün
kendi yanıtları). Duvar tek sıcaklıkta: sıvıda çözülmüş soğutma duvarı, katı ve hibritte ürünün
Bartz'ı kurduğu referans duvar. Kural kapalı olsa da burada ölçmek için açılır (`enabled=True`).
"""
from __future__ import annotations

import json
import sys

import numpy as np

import back as B

VERI = '/Users/apple/HRMA-calisma/2026-12-22/veri/'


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
    """(istek gövdesi, ham motor yanıtı)."""
    if ad == 'deney268':
        return deney_istegi(), None
    with open(VERI + dict(sivi='liquid', kati='solid', hibrit='hybrid')[ad] + '.json', encoding='utf-8') as f:
        d = json.load(f)
    m = d.get('motor', d)
    if ad == 'kati':
        h = m['heat_transfer_analysis']
        mw, tw = h['bartz_gas_properties']['molecular_weight'], h['wall_analysis']['bartz_reference_wall_temperature_K']
    elif ad == 'sivi':
        mw, tw = m['molecular_weight'], m['cooling_system']['wall_temperature_solved_K']
    else:
        mw, tw = m['molecular_weight'], m['heat_transfer_analysis']['gas_side_analysis']['reference_wall_temperature']
    return dict(nozzle_contour=m['nozzle_contour'], P0_Pa=m['chamber_pressure'] * 1e5, T0_K=m['chamber_temperature'],
                gamma=m['gamma'], R_J_per_kgK=8314.462618 / mw, wall_temperature_K=tw), m


def motor(ad):
    """`ince_ag.py` için: viskozsuz vaka sözlüğü."""
    q = istek(ad)[0]
    return dict(P0=q['P0_Pa'], T0=q['T0_K'], gamma=q['gamma'], R=q['R_J_per_kgK']), q


def main():
    from hrma.cfd import wall_heat as W
    mod = B.O.native('fast')
    for ad in sys.argv[1:] or ['sivi', 'kati', 'hibrit']:
        y = W.run(istek(ad)[0], native=mod, enabled=True,
                  progress=lambda *a: print(ad, a, flush=True))
        B.yaz(f'motor_{ad}.json', y)
        if y['status'] != 'ok':
            print(y)
            continue
        for g in y['grids']:
            print(ad, {k: (float(f'{v:.4g}') if isinstance(v, float) else v) for k, v in g.items()}, flush=True)
        print(ad, y['wall_heat_flux_status'], y['wall_heat_flux_reasons'])
        if y['heat_flux_W_m2']:
            q, b, r = (np.array(y[k]) for k in ('heat_flux_W_m2', 'bartz_heat_flux_W_m2', 'r_m'))
            i = int(np.argmin(r))
            print(ad, 'tepe %.2f MW/m², Bartz tepe %.2f; boğaz %.2f ⟷ %.2f (oran %.3f); çıkış %.2f ⟷ %.2f' % (
                q.max() / 1e6, b.max() / 1e6, q[i] / 1e6, b[i] / 1e6, q[i] / b[i], q[-3] / 1e6, b[-3] / 1e6), flush=True)


if __name__ == '__main__':
    main()
