# -*- coding: utf-8 -*-
"""HRMA'nın 1B lüle modeli (``NozzleFlow1D``, değiştirilmeden) aynı üç lülede: λ ve sürtünme payı."""
import lule as L
from ortak import yaz

RU = 8314.462618


def kos(ad):
    from hrma.analysis.nozzle_flow_1d import NozzleFlow1D
    v = L.vaka(ad)
    n = NozzleFlow1D(chamber_pressure=v['P0'], chamber_temperature=v['T0'], gamma=v['gamma'],
                     molecular_weight=RU / v['R'], throat_diameter=2 * v['r_th'],
                     exit_diameter=2 * float(v['r'](v['z1'])), ambient_pressure=0.0)
    r = n.solve(include_bartz=False)
    return r


if __name__ == '__main__':
    s = {}
    for ad in ('back', 'cuffel', 'sivi'):
        try:
            r = kos(ad)
        except Exception as e:                       # noqa: BLE001 — neden yazılır
            s[ad] = dict(hata=f'{type(e).__name__}: {e}')
            print(ad, s[ad])
            continue
        k = next((r[a] for a in ('losses', 'loss_model', 'loss_breakdown') if a in r), None)
        if k is None:
            k = next((x['losses'] for x in r.values() if isinstance(x, dict) and 'losses' in x), {})
        s[ad] = {a: b for a, b in k.items() if isinstance(b, (int, float, str)) and len(str(b)) < 80}
        print(ad, s[ad])
    yaz('hrma_1b.json', s)
