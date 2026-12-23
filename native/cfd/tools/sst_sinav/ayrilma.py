# -*- coding: utf-8 -*-
"""Ayrılma yeri, DLR-TIC NPR 25,25: SA ⟷ SST-2003m ⟷ deney (KABUL.md A1–A6).

    python native/cfd/tools/sst_sinav/ayrilma.py --model sst sa_neg --ag 1 2

Kontur ve ölçüm: `data/cfd3d_referans/deney/dlr_tic_2007.json` (Stark & Hagemann 2007, Tablo 3).
Tablo 0,001 R*'a yuvarlıdır; aradan geçen C2 eğri o yuvarlamayı eğriliğe çevirir. Bu yüzden
yumuşatma eğrisi kullanılır, sapması çıktıya yazılır. Gaz N₂: γ = 1,4; μ(T) CoolProp'tan (1 bar).
Hesap alanı nozul çıkışında biter, çıkış basıncı p_a: ortam havasının geri girişi çözülmez.
"""
from __future__ import annotations

import argparse
import json
import os
from dataclasses import replace

import numpy as np

import ortak_sinav as O
import lule_ortak as L
import motor as M

#: Türbülans adımı: bu nozulda k, ω adımı 1000 salınıyor (ölçüldü), 20 iniyor. SA'da 20 iç adım
#: ortalama akışla sınır çevrimine giriyor; 5 iç adım iniyor.
CEVRIM = {'sst': dict(sa_cfl=20.0), 'sa_neg': dict(sa_cfl=5.0, sa_steps=5, mean_steps=2)}
RS = 0.01                                               # R* [m], dosyadan
#: ağ → (eksenel çarpan, nj, ilk hücre [m], en büyük eksenel adım [m])
AG = {0: (0.7, 48, 2.0e-6, 1.0e-3), 1: (1.0, 64, 1.5e-6, 6.0e-4), 2: (1.0, 88, 1.0e-6, 4.0e-4)}


def deney():
    with open(f'{O.KOK}/data/cfd3d_referans/deney/dlr_tic_2007.json', encoding='utf-8') as f:
        return json.load(f)


def vaka():
    from scipy.interpolate import UnivariateSpline
    K = deney()
    k = np.array(K['geometri']['kontur']['noktalar_x_r_bolu_rt'], float)
    x, i = np.unique(k[:, 0], return_index=True)
    r = k[i, 1]
    #: Yumuşatma: Σ(sapma)² ≤ n·σ², σ = 0,001/√12 R* (tablo yuvarlamasının standart sapması).
    e = UnivariateSpline(x, r, k=5, s=len(x) * (0.001 / 12 ** 0.5) ** 2)
    sapma = float(np.abs(e(x) - r).max())
    t = np.linspace(-0.5, 0.5, 20001)
    zt = float(t[np.argmin(e(t))])
    v = dict(r=lambda z: e(np.asarray(z) / RS) * RS, z0=-3.5 * RS, zt=zt * RS, z1=9.0 * RS,
             r_th=float(e(zt)) * RS, P0=K['vaka']['p0']['deger'], T0=K['vaka']['T0']['deger'],
             gamma=1.4, R=8314.462618 / 28.0134)
    return v, K['vaka']['pa']['deger'], K, dict(kontur_sapma_bolu_rt=sapma, bogaz_x_bolu_rt=zt)


def tasinim(v):
    import CoolProp.CoolProp as CP
    from hrma.cfd.gas_transport import resolve_gas_transport
    T = np.linspace(85.0, 283.0, 12)
    mu = np.array([CP.PropsSI('V', 'T', t, 'P', 2.0e4, 'Nitrogen') for t in T])
    n = float(np.polyfit(np.log(T), np.log(mu), 1)[0])
    tr = resolve_gas_transport(gamma=v['gamma'], T_ref=v['T0'], gas_constant=v['R'],
                               mu_ref=float(CP.PropsSI('V', 'T', v['T0'], 'P', 1.0e5, 'Nitrogen')),
                               cp=v['gamma'] * v['R'] / (v['gamma'] - 1.0))
    # Deponun üssü (sıcak gaz için, 0,6) 85–283 K azotuna uymaz: CoolProp eğimi kullanılır.
    return replace(tr, viscosity_exponent=n), tr.viscosity_exponent


def x_sep(x, p, x_vak, p_vak, bas_=2.0):
    """Teğet kesişimi: x > bas_ içinde en dik artışın teğeti ⨯ tam akış profili. x: X/R*."""
    m = np.flatnonzero(x > bas_)
    s = np.diff(p[m]) / np.diff(x[m])
    i = m[int(np.argmax(s))]
    e, xo, po = float(s.max()), 0.5 * (x[i] + x[i + 1]), 0.5 * (p[i] + p[i + 1])
    t = np.linspace(xo - 2.0, xo, 20001)
    f = po + e * (t - xo) - np.interp(t, x_vak, p_vak)
    k = np.flatnonzero(f <= 0.0)
    return float(t[k[-1]]) if len(k) else None


def tohum(v, pa, g, d, x0):
    """Başlangıç tahmini: x > x0'da duvar ile r = R_duvar(x0) arasına durgun, p = p_a, T = T0 gaz.

    Yalnız tahmindir (şok çıkıştan içeri yavaş yürüyor, ölçüldü); kök x0'a bağlı mı, iki tohumla sınanır.
    """
    U = d['U'].copy()
    r0 = float(v['r'](x0 * RS))
    f = 0.5 * (1.0 + np.tanh((g.r_centers - r0) / (0.05 * RS))) * (g.z_centers > x0 * RS)
    rho, uz, ur = U[..., 0], U[..., 1] / U[..., 0], U[..., 2] / U[..., 0]
    gm = v['gamma']
    p = (gm - 1) * (U[..., 3] - 0.5 * rho * (uz ** 2 + ur ** 2))
    T = p / (rho * v['R'])
    p, T = p + f * (pa - p), T + f * (v['T0'] - T)
    uz, ur, rho = uz * (1 - f), ur * (1 - f), p / (v['R'] * T)
    dy = dict(d)
    dy['U'] = np.ascontiguousarray(np.stack(
        [rho, rho * uz, rho * ur, p / (gm - 1) + 0.5 * rho * (uz ** 2 + ur ** 2)], -1))
    return g, dy


def sst_tohumu(v, tr, no):
    """SA'ya başlangıç: saklanan SST çözümünün U'su; ν̃, aynı μ_t = ρk/ω'yi verecek biçimde (f_v1 bağıntısı)."""
    d = O.yukle(f'ayrilma_sst_{no}')
    if d is None:
        return None
    U = d['U']
    T = (v['gamma'] - 1) * (U[..., 3] / U[..., 0] - 0.5 * (U[..., 1] ** 2 + U[..., 2] ** 2) / U[..., 0] ** 2) / v['R']
    mu = tr.viscosity(T)
    x = np.logspace(-4, 6, 4001)
    ki = np.interp(U[..., 0] * d['k'] / d['omega'] / mu, x ** 4 / (x ** 3 + 7.1 ** 3), x)
    return dict(U=np.ascontiguousarray(U), nu_tilde=np.ascontiguousarray(ki * mu / U[..., 0]))


def olc(v, pa, K, tr, g, d, vak, model):
    w = L.duvar(v, tr, g, d)
    x, p = w['z'] / RS, w['p'] / v['P0']
    xv, pv = vak
    e = np.array([[q['x_bolu_rt'], q['pw_bolu_p0']] for q in K['olcumler']['duvar_basinci']['noktalar']])
    h = np.interp(e[:, 0], x, p)
    on = e[:, 0] <= 6.0
    f = h[on] / e[on, 1] - 1.0
    ters = np.flatnonzero((x > 0.5) & (w['tau'] < 0.0))
    xs = x_sep(x, p, xv, pv)
    return dict(x_sep=xs, x_sep_port=x_sep(e[:, 0], h, xv, pv), x_sep_deney=6.6,
                x_sep_fark=None if xs is None else xs / 6.6 - 1.0,
                x_tau_sifir=float(x[ters[0]]) if len(ters) else None,
                en_dusuk_p=[float(x[x > 1][np.argmin(p[x > 1])]), float(p[x > 1].min())],
                p_geri_maks=float(p[x > 7.0].max() * v['P0'] / pa),
                on_enbuyuk=float(np.abs(f).max()), on_rms=float(np.sqrt(np.mean(f ** 2))),
                T_maks_T0=float(((v['gamma'] - 1) * (d['U'][..., 3] - 0.5 * (d['U'][..., 1] ** 2 + d['U'][..., 2] ** 2)
                                 / d['U'][..., 0]) / (d['U'][..., 0] * v['R'])).max() / v['T0']),
                yplus_bogaz=float(np.interp(0.0, x, w['yplus'])),
                yplus_ayrilma=float(np.interp(6.0, x, w['yplus'])),
                x=x.tolist(), p=p.tolist(), tau=w['tau'].tolist(), x_vak=list(xv), p_vak=list(pv))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--model', nargs='+', default=['sst', 'sa_neg'])
    ap.add_argument('--ag', type=int, nargs='+', default=[1, 2])
    ap.add_argument('--butce_vak', type=float, default=60.0)
    ap.add_argument('--butce', type=float, nargs='+', default=[110.0])
    ap.add_argument('--tohum', type=float, default=6.0, help="ilk ayrılma tahmini X/R*")
    ap.add_argument('--geri_T0', action='store_true',
                    help='çıkıştan giren gaz T0 = 283 K (yama/cikis_geri_akis.patch; ortam sıcaklığı VARSAYIM)')
    ap.add_argument('--sst_tohumu', action='store_true', help='SA koşusunu saklanan SST çözümünden başlat')
    ap.add_argument('--coupled', type=json.loads, default={})
    # Ayrılmalı koşuda CFL tavanı şart: sınırsız Newton 8e-3'te 'cfl_floor' ile durdu (ölçüldü).
    ap.add_argument('--options', type=json.loads,
                    default=dict(cfl_max=100.0, residual_growth=10.0, cfl_floor=1.0e-4))
    ap.add_argument('--devam', action='store_true', help='saklanan durumdan sürdür (A30_DURUM)')
    ap.add_argument('--iz', default='', help='duyarlılık koşusunun dosya eki')
    ap.add_argument('--ad')
    a = ap.parse_args()
    v, pa, K, kon = vaka()
    tr, n = tasinim(v)
    print(json.dumps(dict(kon, mu_ref=tr.mu_ref, us=tr.viscosity_exponent, us_depo=n)), flush=True)
    for model in a.model:
        cev = dict(CEVRIM[model], **a.coupled)
        ad_ = a.ad or f'ayrilma_{model}{a.iz}.json'
        k, vs, ay = [], None, None
        if a.devam and os.path.exists(os.path.join(O.CIKTI, ad_)):
            k = O.oku(ad_)['aglar']
        for no, butce in zip(a.ag, a.butce * (len(a.ag) if len(a.butce) == 1 else 1)):
            kat, nj, d1, dzm = AG[no]
            g, n1 = M.egrilikli_ag(v, nj, d1, dz_maks=dzm, giris_dz=5e-5, kat=kat)
            ev = O.yukle(f'vakum_{model}_{no}') if a.devam else None
            ea = O.yukle(f'ayrilma_{model}_{no}{a.iz}') if a.devam else None
            vs, ay = (g, ev) if ev else vs, (g, ea) if ea else ay
            dv = L.coz(v, tr, g, model, onceki=vs, butce=a.butce_vak, coupled=cev)
            wv = L.duvar(v, tr, g, dv)
            vs = (g, dv)
            O.sakla(f'vakum_{model}_{no}', dv)
            O.bas(O.kunye(g, dv, model, ag=no, hal='tam akış'))
            if a.sst_tohumu and model == 'sa_neg' and ay is None:
                st = sst_tohumu(v, tr, no)
                ay = (g, st) if st else None
            d = L.coz(v, tr, g, model, Pb=pa, onceki=ay or tohum(v, pa, *vs, a.tohum), butce=butce,
                      coupled=cev, options=a.options, geri_T0=v['T0'] if a.geri_T0 else None)
            ay = (g, d)
            O.sakla(f'ayrilma_{model}_{no}{a.iz}', d)
            o = O.kunye(g, d, model, ag=no, d1_m=d1, **olc(v, pa, K, tr, g, d,
                        ((wv['z'] / RS).tolist(), (wv['p'] / v['P0']).tolist()), model))
            o['vakum'] = O.kunye(g, dv, model)
            O.bas(o)
            k = sorted([q for q in k if q['ag'] != no] + [o], key=lambda q: q['ag'])
            O.yaz(ad_, dict(kontur=kon, coupled=cev, options=a.options, tohum=a.tohum, aglar=k))


if __name__ == '__main__':
    main()
