# -*- coding: utf-8 -*-
"""Gösterme kuralının sayıları: `cikti/isi_*.json` → K, K′, K″ hükümleri ve `kural.json` (KABUL.md).

    python native/cfd/tools/duvar_isisi/kural.py
"""
from __future__ import annotations

import json
import math

import numpy as np

import back as B

TAPA_GRUBU = {'D': 'çevre açısı 30–85°'}


def son(ad):
    return B.oku(ad)['aglar'][-1]


def re_bogaz(o):
    """Re_D = 4ṁ/(π D μ(T0)); ṁ hesaptan, μ hava (deney kıyasının taşınımı)."""
    v, tr = B.I.vaka(o['test'], o['boru_in'])
    return 4.0 * o['debi'] / (math.pi * 2.0 * v['r_th'] * tr.mu_ref)


def tw_araligi(o):
    from tests.cfd.test_lule_back import b3_si
    e, v = b3_si(o['test']), B.I.vaka(o['test'], o['boru_in'])[0]
    t = e['T_w'][np.isfinite(e['T_w'])] / v['T0']
    return [float(t.min()), float(t.max())]


def ozet(o, band=None):
    f = np.array(o['kiyas']['fark'])
    s = dict(test=o['test'], ag=[o['ni'], o['nj']], yakinsadi=o['yakinsadi'], yplus_bogaz=o['yplus_bogaz'],
             tepe_z_L=o['tepe_z_L'], tepe_q=o['tepe_q'], enbuyuk=float(np.abs(f).max()),
             ortalama=float(f.mean()), rms=float(np.sqrt((f ** 2).mean())), K_maks=o['K_maks'],
             Re_D=re_bogaz(o), Tw_T0=tw_araligi(o), theta_boru_m=o['giris']['theta_boru_m'], n=len(f))
    if band is not None:
        s['band_icinde'] = float(np.mean(np.abs(f) <= band / 100.0))
    return s


def tapa_gruplari(o):
    """Sapma, tapanın çevre açısına göre (D tapaları tek bir azimut kuşağında)."""
    from tests.cfd.test_lule_back import _bmg
    P = _bmg()['inputs']['geometry']['thermocouple_plug_stations']
    from tests.cfd.test_lule_back import b3_si
    e = b3_si(o['test'])
    ok = np.isfinite(e['q_w']) & ~e['separated'].astype(bool)
    ad = [p['plug'] for p, k in zip(P, ok) if k]
    f = np.array(o['kiyas']['fark'])
    d = np.array([a.startswith('D') for a in ad])
    return dict(D_ortalama=float(f[d].mean()), D_enbuyuk=float(np.abs(f[d]).max()), D_sayi=int(d.sum()),
                oteki_ortalama=float(f[~d].mean()), oteki_enbuyuk=float(np.abs(f[~d]).max()))


def kural(ek):
    """Band 268'den, sınama 278 ve 275'te; ek: '' kırık T_w, '_twduz' yumuşak T_w."""
    a = son(f'isi_268_sa_neg{ek}.json')
    band = 5.0 * math.ceil(20.0 * max(abs(x) for x in a['kiyas']['fark']) - 1e-9)
    s = dict(band_percent=band, kaynak=ozet(a, band), sinama=[], K_sinir=a['K_maks'])
    for t in (278, 275):
        try:
            s['sinama'].append(ozet(son(f'isi_{t}_sa_neg{ek}.json'), band))
        except FileNotFoundError:
            s['sinama'].append(dict(test=t, yok=True))
    s['tuttu'] = all(not q.get('yok') and q['yakinsadi'] and q['band_icinde'] >= 0.9 and q['rms'] <= 0.20
                     and abs(q['ortalama']) <= 0.15 for q in s['sinama']) and band <= 40.0
    return s


def main():
    K = [ozet(son(f'isi_{t}_sa_neg.json')) for t in (268, 262, 278)]
    s = dict(K=dict(kosular=K, tuttu=all(q['rms'] <= 0.20 and abs(q['ortalama']) <= 0.15 for q in K)),
             K1=kural(''), K2=kural('_twduz'))
    s['tapa'] = {str(t): tapa_gruplari(son(f'isi_{t}_sa_neg.json')) for t in (268, 262, 278, 275)}
    try:
        s['alan_disi_262_duz'] = dict(ozet(son('isi_262_sa_neg_twduz.json')),
                                      kiyas=son('isi_262_sa_neg_twduz.json')['kiyas'])
    except FileNotFoundError:
        pass
    B.yaz('kural.json', s)
    print(json.dumps(s, ensure_ascii=False, indent=1, default=float)[:6000])


if __name__ == '__main__':
    main()
