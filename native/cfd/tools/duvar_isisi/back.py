# -*- coding: utf-8 -*-
"""Nozul duvar ısısı, Back–Massier–Gier: yakınsak SA ve SST ⟷ deney (KABUL.md S, I, K).

    python native/cfd/tools/duvar_isisi/back.py --test 268 --model sa_neg --boru 11.0
    python native/cfd/tools/duvar_isisi/back.py --test 268 --model sa_neg --boru_bul

Geometri ve ölçülen T_w `dogrulama/` araçlarındandır (A30 ile aynı). Fark: SA'nın iki yönlü örtük
adımı, dış çevrimin Anderson hızlandırması, giriş borusunun ETKİN boyu (θ ölçümüne bağlı) ve ilk
hücrenin koşu basıncıyla küçülmesi (y⁺ sabit kalsın diye; 268'de A30 ağları).
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np

BURASI = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(BURASI, '..', 'sst_sinav')]
import ortak_sinav as O  # noqa: E402
import isi as I  # noqa: E402
import lule as LL  # noqa: E402
import lule_ortak as L  # noqa: E402
import lule_viskoz as LV  # noqa: E402
import motor as M  # noqa: E402

CIKTI = os.path.join(BURASI, 'cikti')
#: ağ → (eksenel çarpan, nj, koşu 268'de ilk hücre [m], en büyük eksenel adım [m])
AG = {0: (1.0, 40, 6.0e-6, 5.0e-3), 1: (1.0, 56, 2.5e-6, 4.0e-3), 2: (1.0, 80, 1.25e-6, 3.0e-3)}
#: Dış çevrim ayarları (kökü değiştirmez); SA ve SST aynı yolu kullanır.
CEVRIM = dict(sa_implicit='sweep', sa_cfl=1.0e5, sa_steps=10, mean_steps=3, anderson=12)
CEVRIM_SST = dict(sa_cfl=1.0e3, sa_steps=10, mean_steps=3, anderson=12)
SECENEK = dict(tol_residual=1e-9, settle_tol=1e-8)


def yaz(ad, veri):
    os.makedirs(CIKTI, exist_ok=True)
    with open(os.path.join(CIKTI, ad), 'w', encoding='utf-8') as f:
        json.dump(veri, f, ensure_ascii=False, indent=1, default=float)


def oku(ad):
    with open(os.path.join(CIKTI, ad), encoding='utf-8') as f:
        return json.load(f)


def kosul(test):
    from tests.cfd.test_lule_back import _bmg
    return next(q for q in _bmg()['inputs']['selected_test_conditions'] if q['test'] == test)


def tabaka_theta(g, d):
    """Lüle girişinden 1,25 inç önce θ, δ* [m]: boru içi (dönel) ve düzlemsel tanım.

    Boru tanımı: θ'nın taşıdığı momentum eksiği halka alanıyla ölçülür,
    ∫ρu/(ρ_e u_e)(1 − u/u_e)(1 − y/R)dy; kenar = eksendeki hücre.
    """
    U, rc, z = d['U'], g.r_centers, g.z_centers[:, 0]
    u, r = U[..., 1] / U[..., 0], U[..., 0]
    R = 0.5 * (g.R[:-1] + g.R[1:])                      # sütun ortalaması düğümler
    dy, Rw = np.diff(R, axis=1), R[:, -1]
    ph = r * u / (r[:, :1] * u[:, :1])
    eks = ph * (1 - u / u[:, :1]) * dy
    ara = lambda q: float(np.interp(-1.25 * LL.IN, z, q))  # noqa: E731 — istasyona doğrusal ara değer
    return dict(z_m=-1.25 * LL.IN, theta_boru_m=ara(np.sum(eks * rc, 1) / Rw), theta_duz_m=ara(np.sum(eks, 1)),
                delta_yildiz_m=ara(np.sum((1 - ph) * dy * rc, 1) / Rw))


def kos(test, model, no, onceki=None, boru=18.0, butce=280.0, tu=L.TU, oran=L.ORAN, tw_duz=False,
        coupled=None, scheme='upwind1', ag=None):
    v, tr = I.vaka(test, boru)
    kat, nj, d1, dzm = (ag or AG)[no]
    d1 = d1 * (I.vaka(268, boru)[0]['P0'] / v['P0']) ** 0.9 if test != 268 else d1
    g, n1 = M.egrilikli_ag(v, nj, d1, dz_maks=dzm, giris_dz=1e-4, kat=kat)
    zw = 0.5 * (g.Z[1:, -1] + g.Z[:-1, -1])
    tw, Lz = LV.duvar_sicakligi(zw, test)
    if tw_duz:
        tw = I.duz_tw(zw / Lz, test)
    c = dict(CEVRIM if model == 'sa_neg' else CEVRIM_SST, **(coupled or {}))
    d = L.coz(v, tr, g, model, tw=tw, onceki=onceki, butce=butce, coupled=c, options=SECENEK, tu=tu,
              oran=oran, tabaka=40.0 * d1, scheme=scheme)
    w = L.duvar(v, tr, g, d, tw)
    z_L, q = zw / Lz, w['q']
    i = int(np.argmax(np.where((z_L > 0.35) & (z_L < 0.9), q, -np.inf)))
    kiy = LV.deney_kiyasi(dict(z_L=z_L, q=q), test)
    tab = I.tabaka(v, tr, g, d)
    yakinsak = np.asarray(z_L > 0.1) & np.asarray(z_L < 0.603)
    o = O.kunye(g, d, model, test=test, ag=no, d1_m=d1, boru_in=boru, tu=tu, mu_t_oran=oran, tw_duz=tw_duz,
                scheme=scheme, yplus_bogaz=float(w['yplus'][n1]), yplus_maks=float(w['yplus'][z_L > 0.1].max()),
                tepe_q=float(q[i]), tepe_z_L=float(z_L[i]), q_enbuyuk=kiy['enbuyuk'],
                q_ortalama=kiy['ortalama'], q_rms=kiy['rms'],
                debi=float(np.sum(d['U'][n1, :, 1] * g.face_i[n1, :, 0])), debi_deney=v['mdot'],
                K_maks=float(np.max(np.asarray(tab['K'])[yakinsak])), giris=tabaka_theta(g, d), kiyas=kiy,
                z_L=z_L.tolist(), q=q.tolist(), tau=w['tau'].tolist(), p=(w['p'] / v['P0']).tolist())
    return g, d, o


def boru_bul(test, model, no=0, bas=11.0, tur=4, **ek):
    """θ (boru tanımı) ölçülene eşit olacak etkin boru boyu [inç]; q'ya BAKILMAZ."""
    hedef = kosul(test)['theta_in'] * LL.IN
    x, gecmis = bas, []
    for _ in range(tur):
        g, d, o = kos(test, model, no, boru=x, **ek)
        t = o['giris']['theta_boru_m']
        gecmis.append(dict(boru_in=x, theta_m=t, yakinsadi=o['yakinsadi']))
        print(json.dumps(gecmis[-1]), flush=True)
        if abs(t / hedef - 1) < 0.01:
            break
        if len(gecmis) == 1:
            x = x * (hedef / t) ** 1.25                 # türbülanslı tabaka: θ ~ x^0,8
        else:
            a, b = gecmis[-2], gecmis[-1]
            n = np.log(b['theta_m'] / a['theta_m']) / np.log(b['boru_in'] / a['boru_in'])
            x = x * (hedef / t) ** (1.0 / max(n, 0.3))
        x = float(np.clip(x, 1.6, 40.0))
    # Çok ince tabakada (278) θ kaba ağda belli bir boydan sonra inmez: denenenlerin en yakını alınır.
    en = min(gecmis, key=lambda q: abs(q['theta_m'] / hedef - 1))
    return dict(test=test, model=model, hedef_theta_m=hedef, gecmis=gecmis, boru_in=en['boru_in'])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--test', type=int, default=268)
    ap.add_argument('--model', default='sa_neg', choices=('sst', 'sa_neg'))
    ap.add_argument('--ag', type=int, nargs='+', default=[0, 1, 2])
    ap.add_argument('--boru', type=float, help='etkin yaklaşım borusu [inç]')
    ap.add_argument('--boru_bul', action='store_true')
    ap.add_argument('--butce', type=float, default=280.0)
    ap.add_argument('--oran', type=float, default=L.ORAN)
    ap.add_argument('--tu', type=float, default=L.TU)
    ap.add_argument('--tw_duz', action='store_true')
    ap.add_argument('--scheme', default='upwind1')
    ap.add_argument('--coupled', type=json.loads, default={})
    ap.add_argument('--iz', default='')
    a = ap.parse_args()
    ek = dict(oran=a.oran, tu=a.tu, tw_duz=a.tw_duz, coupled=a.coupled, scheme=a.scheme, butce=a.butce)
    b = f'{a.test}_{a.model}{a.iz}'
    if a.boru_bul:
        yaz(f'boru_{b}.json', boru_bul(a.test, a.model, **ek))
        return
    boru = a.boru if a.boru else oku(f'boru_{b}.json')['boru_in']
    onceki, k = None, []
    for no in a.ag:
        g, d, o = kos(a.test, a.model, no, onceki, boru, **ek)
        onceki = (g, d)
        k.append(o)
        O.bas(o)
        print({q: round(x * 1e3, 3) for q, x in o['giris'].items()},
              [(round(z, 3), round(100 * f)) for z, f in zip(o['kiyas']['z_L'], o['kiyas']['fark'])], flush=True)
        yaz(f'isi_{b}.json', dict(coupled=a.coupled, aglar=k))


if __name__ == '__main__':
    main()
