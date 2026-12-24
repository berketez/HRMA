# -*- coding: utf-8 -*-
"""Nozul duvar ısısı, Back–Massier–Gier koşu 268 ve 262: SA ⟷ SST-2003m ⟷ deney (KABUL.md I1–I4).

    python native/cfd/tools/sst_sinav/isi.py --test 268 --model sst --ag 0 1 2

Geometri `dogrulama/lule.py` 'back' vakasıdır; önüne deneydeki 18 inçlik soğutulmuş yaklaşım
borusu eklenir (sınır tabaka orada büyür). Duvar: Tablo B-3'ün ölçülen T_w'si; borunun duvarı
ilk tapanın sıcaklığında (ölçüm yok, VARSAYIM). Eksenel adım duvar eğriliğine göre
(`sst/motor.py::egrilikli_ag`), kaba çözüm ince ağa taşınır.
"""
from __future__ import annotations

import argparse
import json
import os

import numpy as np

import ortak_sinav as O
import lule as LL
import lule_ortak as L
import lule_viskoz as LV
import motor as M

#: ağ → (eksenel çarpan, nj, ilk hücre [m], en büyük eksenel adım [m])
AG = {0: (1.0, 40, 6.0e-6, 5.0e-3), 1: (1.0, 56, 2.5e-6, 4.0e-3), 2: (1.0, 80, 1.25e-6, 3.0e-3)}


def vaka(test, boru_in):
    from tests.cfd.test_lule_back import back_test_conditions, transport_air
    v = LL.vaka('back')
    c = back_test_conditions(test)
    v.update(P0=c['P0'], T0=c['T0'], z0=v['z0'] - (boru_in - 0.5) * LL.IN, mdot=c['mdot'])
    return v, transport_air(v['T0'])


def giris_tabakasi(v, g, d, tw):
    """Lüle girişinden 1,25 inç önce θ ve δ* [m] (raporun ölçüm yeri; z = 0 lüle girişi)."""
    i = int(np.argmin(abs(g.z_centers[:, 0] + 1.25 * LL.IN)))
    U = d['U'][i]
    u, r = U[:, 1] / U[:, 0], U[:, 0]
    dy = np.diff(g.R[i])
    ph = r * u / (r[0] * u[0])
    return dict(z_m=float(g.z_centers[i, 0]), theta_m=float(np.sum(ph * (1 - u / u[0]) * dy)),
                delta_yildiz_m=float(np.sum((1 - ph) * dy)))


def duz_tw(z_L, test, sapma_K=15.0):
    """Ölçülen T_w'ye yumuşatılmış kübik eğri (RMS sapma ≤ 15 K, VARSAYIM): kırık çizginin q'daki izini ölçer."""
    from scipy.interpolate import UnivariateSpline
    e = LV.b3(test)
    ok = np.isfinite(e['T_w'])
    x, i = np.unique(e['z_over_L'][ok], return_index=True)
    T = e['T_w'][ok][i]
    return UnivariateSpline(x, T, k=3, s=len(x) * sapma_K ** 2)(np.clip(z_L, x[0], x[-1]))


def tabaka(v, tr, g, d):
    """Duvardan 0,1·R_duvar içinde en büyük μ_t/μ_ref; hızlanma K = ν/u_e²·du_e/dz, u_e: 0,1·R_duvar'da."""
    y = O.duvar_uzakligi(g)
    rw = y[:, 0] + g.r_centers[:, 0]
    mt = np.where(y < 0.1 * rw[:, None], d['mu_t'], 0.0).max(1) / tr.mu_ref
    U, z = d['U'], g.z_centers[:, 0]
    kenar = lambda q: np.array([np.interp(0.1 * rw[i], y[i, ::-1], q[i, ::-1]) for i in range(g.ni)])  # noqa: E731
    re, me, mr, ee = (kenar(U[..., q]) for q in range(4))
    ue = me / re
    T = (v['gamma'] - 1) * (ee / re - 0.5 * (ue ** 2 + (mr / re) ** 2)) / v['R']
    return dict(mu_t_maks=mt.tolist(), K=(tr.viscosity(T) / re / ue ** 2 * np.gradient(ue, z)).tolist())


def kos(test, model, no, onceki, butce, coupled, options, boru, tu, oran, scheme, devam=False, iz='', tw_duz=False):
    v, tr = vaka(test, boru)
    kat, nj, d1, dzm = AG[no]
    g, n1 = M.egrilikli_ag(v, nj, d1, dz_maks=dzm, giris_dz=1e-4, kat=kat)
    zw = 0.5 * (g.Z[1:, -1] + g.Z[:-1, -1])
    tw, Lz = LV.duvar_sicakligi(zw, test)
    if tw_duz:
        tw = duz_tw(zw / Lz, test)
    ad = f'isi_{test}_{model}_{no}{iz}'
    eski = O.yukle(ad) if devam else None
    if eski is not None:
        onceki = (g, eski)
    d = L.coz(v, tr, g, model, tw=tw, onceki=onceki, butce=butce, coupled=coupled, options=options,
              tu=tu, oran=oran, tabaka=40.0 * d1, scheme=scheme)
    O.sakla(ad, d)
    w = L.duvar(v, tr, g, d, tw)
    z_L, q = zw / Lz, w['q']
    m = np.where((z_L > 0.35) & (z_L < 0.9), q, -np.inf)
    i = int(np.argmax(m))
    kiy = LV.deney_kiyasi(dict(z_L=z_L, q=q), test)
    mdot = float(np.sum(d['U'][n1, :, 1] * g.face_i[n1, :, 0]))
    o = O.kunye(g, d, model, test=test, ag=no, d1_m=d1, boru_in=boru, tu=tu, mu_t_oran=oran,
                yplus_bogaz=float(w['yplus'][n1]), yplus_maks=float(w['yplus'][z_L > 0.1].max()),
                tepe_q=float(q[i]), tepe_z_L=float(z_L[i]), debi=mdot, debi_deney=v['mdot'],
                q_enbuyuk=kiy['enbuyuk'], q_ortalama=kiy['ortalama'], q_rms=kiy['rms'],
                giris=giris_tabakasi(v, g, d, tw), kiyas=kiy, tabaka=tabaka(v, tr, g, d), z_L=z_L.tolist(), q=q.tolist(),
                tau=w['tau'].tolist(), p=(w['p'] / v['P0']).tolist())
    O.bas(o)
    return g, d, o


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--test', type=int, default=268)
    ap.add_argument('--model', default='sst', choices=('sst', 'sa_neg'))
    ap.add_argument('--ag', type=int, nargs='+', default=[0, 1, 2])
    ap.add_argument('--butce', type=float, nargs='+', default=[40.0, 80.0, 160.0])
    ap.add_argument('--boru', type=float, default=18.0)
    ap.add_argument('--tu', type=float, default=L.TU)
    ap.add_argument('--oran', type=float, default=L.ORAN)
    ap.add_argument('--tw_duz', action='store_true', help='T_w tapalar arasında yumuşatılır (duyarlılık)')
    ap.add_argument('--scheme', default='upwind1')
    ap.add_argument('--coupled', type=json.loads, default={})
    ap.add_argument('--options', type=json.loads, default={})
    ap.add_argument('--devam', action='store_true', help='saklanan durumdan sürdür (A30_DURUM)')
    ap.add_argument('--iz', default='', help='duyarlılık koşusunun dosya eki')
    ap.add_argument('--ad')
    a = ap.parse_args()
    ad_ = a.ad or f'isi_{a.test}_{a.model}{a.iz}.json'
    onceki, k = None, []
    if a.devam and os.path.exists(os.path.join(O.CIKTI, ad_)):
        k = O.oku(ad_)['aglar']
    for no, b in zip(a.ag, a.butce):
        g, d, o = kos(a.test, a.model, no, onceki, b, a.coupled, a.options, a.boru, a.tu, a.oran, a.scheme,
                      a.devam, a.iz, a.tw_duz)
        onceki = (g, d)
        k = sorted([q for q in k if q['ag'] != no] + [o], key=lambda q: q['ag'])
        O.yaz(ad_, dict(coupled=a.coupled, options=a.options, aglar=k))


if __name__ == '__main__':
    main()
