# -*- coding: utf-8 -*-
"""HRMA'nın Bartz bağıntısı ⟷ ölçülen ısı akısı (JPL TR 32-415, Tablo B-3; koşu 268, 278, 275).

    python native/cfd/tools/duvar_isisi/bartz_deney.py

Akış çözülmez. Bağıntı ürünün kendi işleviyle (`wall_heat.bartz_stations`), her tapada ölçülen T_w ve deneyin
ölçülen debisinden c* ile hesaplanır. 2B çözümün aynı tapalardaki farkı `cikti/isi_*_sa_neg_twduz.json`dandır.
"""
from __future__ import annotations

import json

import numpy as np

import back as B


def kiyas(test):
    from hrma.cfd import wall_heat as W
    from tests.cfd.test_lule_back import back_test_conditions, transport_air
    tr, e = transport_air(back_test_conditions(test)['T0']), B.LV.b3(test)
    v, _ = B.I.vaka(test, 0.5)
    z = np.linspace(v['z0'], v['z1'], 4001)
    r = v['r'](z)
    i_t = int(np.argmin(r))
    case = dict(P0=v['P0'], T0=v['T0'], gamma=v['gamma'], R=v['R'], contour=np.stack([z, r], 1), throat=i_t)
    with open(B.CIKTI + f'/isi_{test}_sa_neg_twduz.json', encoding='utf-8') as f:
        a = json.load(f)['aglar'][-1]
    zL, q = np.array(a['kiyas']['z_L']), np.array(a['kiyas']['q_olculen'])
    zL_tablo, T_w = np.array(e['z_over_L'], float), np.array(e['T_w'], float)
    T_w = np.array([T_w[int(np.argmin(np.abs(zL_tablo - x)))] for x in zL])     # aynı tapanın T_w'si
    z_t = zL * z[-1]                    # lüle girişi z = 0, çıkışı z[-1] (vaka tanımı)
    r_t = np.interp(z_t, z, r)
    c_star = case['P0'] * np.pi * r[i_t] ** 2 / a['debi_deney']
    q_b = np.empty(len(zL))
    for i, (x, y, T) in enumerate(zip(z_t, r_t, T_w)):    # bartz_stations boğazı en küçük yarıçapta arar
        yol = np.array([y, r[i_t], y]) if x < z[i_t] else np.array([1.01 * r[i_t], r[i_t], y])
        q_b[i] = W.bartz_stations(case, tr, yol, [T, T, T], c_star)[1][0 if x < z[i_t] else 2]
    return dict(test=test, z_L=zL.tolist(), q_olculen=q.tolist(), q_bartz=q_b.tolist(), T_w=T_w.tolist(),
                fark_bartz=(100.0 * (q_b / q - 1.0)).tolist(), fark_2b=(100.0 * np.array(a['kiyas']['fark'])).tolist())


if __name__ == '__main__':
    sonuc = [kiyas(t) for t in (268, 278, 275)]
    B.yaz('bartz_deney.json', sonuc)
    for ad in ('fark_bartz', 'fark_2b'):
        f = np.concatenate([s[ad] for s in sonuc])
        print(ad, 'tapa %d, en küçük %.1f, en büyük %.1f, ortalama %.1f, RMS %.1f %%' % (
            len(f), f.min(), f.max(), f.mean(), np.sqrt(np.mean(f ** 2))))
    for s in sonuc:
        print(s['test'], ' '.join('%.2f:%+.0f/%+.0f' % q for q in zip(s['z_L'], s['fark_bartz'], s['fark_2b'])))
