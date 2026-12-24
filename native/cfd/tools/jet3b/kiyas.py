# -*- coding: utf-8 -*-
"""Koşu çıktılarını ölçütlerle kıyaslar (olcut_plume3d.json) ve tabloyu yazar.

    python native/cfd/tools/jet3b/kiyas.py <koşu dizini> [sonuc.json]
"""

import json
import pathlib
import sys

import numpy as np

import vakalar as v

pl, C = v.pl, v.CRITERIA


def load(d, name):
    p = d / name
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else None


def main():
    d = pathlib.Path(sys.argv[1])
    out, row = {}, []

    def judge(key, what, value, target, limit, note=''):
        ok = None if value is None or target is None else abs(value - target) <= limit
        row.append(dict(olcut=key, nicelik=what, deger=value, hedef=target,
                        sinir=limit, gecti=ok, not_=note))

    for case, n3 in (('ns_m10_b100', 12), ('ns_m15_b134', 12), ('ns_m20_b110', 12),
                     ('love_m10_p10', 12), ('love_m20_p4', 12)):
        if not (d / f'{case}_n{n3}.json').exists():
            n3 = 8                      # süre için kaba dilim; 2B de aynı çözünürlükte
        a = load(d, f'{case}_n{n3}.json')
        b = load(d, f'{case}_2b_n{ {12: 15, 8: 10}[n3]}.json')
        c = C['vakalar'][case]
        if a is None or 'mean' not in a:
            row.append(dict(olcut='P1', nicelik=case, deger=None, hedef=None,
                            sinir=None, gecti=None, not_='3B koşu yok ya da eksik'))
            continue
        m3, m2 = a['mean'], b['mean']
        f = a['patch_flux']
        if case.startswith('ns'):
            for k in (0, 1):
                judge('P1', f'{case} dip {k + 1} 3B-2B [D_e]', m3['dips'][k][0],
                      m2['dips'][k][0], 0.10)
            judge('P1', f'{case} ilk hücre 3B-2B [D_e]', m3['cells_dip'][0],
                  m2['cells_dip'][0], 0.05 * m2['cells_dip'][0])
            s = lambda x: float(pl.port_position(x, c['d_mm']))
            if case == 'ns_m10_b100':
                judge('P3', 'ana dip, delik koordinatı', m3['dips'][0][0],
                      s(c['ilk_cukur_ikinci_dibi_uc']), 0.10)
                judge('P3', 'ikinci dip, delik koordinatı', m3['dips'][1][0],
                      s(c['dipler_uc'][1]), 0.10)
                judge('P3e', 'ilk dip, prob ucu koordinatı (eski ölçüt)',
                      m3['dips'][0][0], 0.37, 0.10)
            elif case == 'ns_m15_b134':
                judge('P6', 'ilk dip, delik koordinatı', m3['dips'][0][0],
                      s(c['dipler_uc'][0]), 0.10)
                judge('bilgi', 'ikinci dip, delik koordinatı', m3['dips'][1][0],
                      s(c['dipler_uc'][1]), 0.10)
            else:
                for k in (0, 1):
                    judge('P7', f'tepe {k + 1}, delik koordinatı', m3['peaks'][k][0],
                          s(c['tepeler_uc'][k]), 0.10)
                    judge('P7', f'dip {k + 1}, delik koordinatı', m3['dips'][k][0],
                          s(c['dipler_uc'][k]), 0.10)
        else:
            judge('P1', f'{case} Mach diski 3B-2B', m3['mach_disk'], m2['mach_disk'],
                  0.10)
            judge('P4', f'{case} Mach diski ⟷ Love', m3['mach_disk'],
                  c['l_mach_diski'], 0.10 * c['l_mach_diski'])
        out[case] = {'n_core': n3, '3b': m3, '2b': m2, 'cells': a['cells'], 'steps': a['steps'],
                     'azimuth_spread': a.get('azimuth_spread')}
        # Nozul çıkışından geçen kütle: giriş ⟷ jet bloğu ilk düzlemi (son an).
        z = np.load(d / f'{case}_n{n3}.npz')
        mesh, _ = v.build(case, n3)
        from hrma.cfd3d.mesh3d import face_vectors
        q = 0.0
        for ib, blk in enumerate(mesh['blocks']):
            if blk['name'].startswith('nozzle'):
                w = z[f'u{ib}'][:, -1].astype(float)
                S = face_vectors(blk['nodes'][-2:])[0][-1]
                q += float((w[0] * (np.moveaxis(w[1:4], 0, -1) * S).sum(-1)).sum())
        judge('P8', f'{case} nozul giriş-çıkış kütle farkı (hücre değeri)',
              q / a['mass_in_kg_s'], 1.0, 0.01)
    for lo, hi in ((8, 12), (12, 18)):
        a, b = (load(d, f'ns_m10_b100_n{n}.json') for n in (lo, hi))
        if a and b and 'mean' in a and 'mean' in b:
            judge('P2', f'ilk hücre boyu, n_core {lo} → {hi}', a['mean']['cells_dip'][0],
                  b['mean']['cells_dip'][0], 0.05 * b['mean']['cells_dip'][0])
    q = load(d, 'prob.json')
    if q:
        r = sorted((k['tip_over_d'], k['port_p_pa']) for k in q['rows']
                   if k['with_probe'])
        x, p = map(np.array, zip(*r))
        dips = sum(1 for i in range(1, len(p) - 1) if p[i] < p[i - 1] and p[i] < p[i + 1])
        judge('P5', 'sürtünmesiz prob: ilk çukurdaki dip sayısı', float(dips), 2.0, 0.0,
              f'{len(p)} uç konumu')
        out['prob'] = q['rows'] and [{k: v_ for k, v_ in w.items() if k != 'line'}
                                     for w in q['rows']]
        lam = load(d, 'prob_laminer.json')
        out['prob_laminer'] = lam and [{k: v_ for k, v_ in w.items() if k != 'line'}
                                       for w in lam['rows']]
    out['tablo'] = row
    for r in row:
        x = lambda q: '—' if q is None else f'{q:.4f}'
        print(r['olcut'].ljust(6), r['nicelik'].ljust(52), x(r['deger']), x(r['hedef']),
              '±', x(r['sinir']), {True: 'geçti', False: 'KALDI', None: '—'}[r['gecti']],
              r['not_'])
    if len(sys.argv) > 2:
        v.dump(sys.argv[2], out)


if __name__ == '__main__':
    main()
