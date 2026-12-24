#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A5 (3B URANS yan yük) koşusunun MALİYET ölçümü: kaba ağ, kısa süre.

Kullanım (derlenmiş eklentiyle):
    PYTHONPATH=native/cfd/build/fast/site <venv>/bin/python tools/cfd3d_a5_kisa.py \
        --cikti <dizin> --sure-s 1150

NE ÖLÇER: fiziksel adım başına iç yineleme / kalıntı çağrısı dağılımı (kilit K2: her
adımda bütün denklemlerde ≥ 2 onluk), Δt duyarlılığı (10 / 5 / 2,5 µs), hücre × çağrı
başına süre; bunlardan asıl koşunun bütçe tablosu.

NE DEĞİLDİR: A5 koşusu ya da doğrulama. Kilitli ölçüte göre iki vakanın da konturu
yok (Baars 2012 TOP: NOT_RECONSTRUCTIBLE; Martelli 2020 TIC: RECONSTRUCTION_PENDING)
ve kontur tahminle doldurulamaz. Burada yalnız MALİYET için, B12'nin yayımladığı uç
sayılara (r* = 19,05 mm, A_e/A* = 38, L/r* = 18,4) oturan bir parabol kullanılır; ara
biçim (yay yarıçapları, θ_n, θ_e, yakınsak bölüm) VARSAYIMDIR. Basınç, ayrılma ve
kuvvet sayıları deneyle kıyaslanmaz, kabul üretmez.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import pathlib
import sys
import time

import numpy as np

KOK = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK))

from hrma.cfd3d import plume_mesh as pm          # noqa: E402
from hrma.cfd3d import unsteady as un            # noqa: E402

GAMMA, R = 1.4, 287.053                          # olcut_a5.json: gamma, R_hava
#: B12 (Baars 2012) s. 9–10: yayımlanan sayılar.
B12 = dict(r_bogaz_m=0.01905, alan_orani=38.0, L_bolu_rt=18.4, T0_k=340.0, p0_pa=932190.0,
           npr=25.0)
#: Maliyet konturunun varsayımları (kaynak değil).
VARSAYIM = dict(theta_n_deg=33.0, theta_e_deg=8.0, yakinsak_yay_rt=1.5, iraksak_yay_rt=0.382,
                giris_yaricapi_rt=2.5, yakinsak_aci_deg=30.0, ortam_sicakligi_k=340.0,
                duvar='adyabatik')
#: Hava: Sutherland (White, Viscous Fluid Flow: μ₀ 1,716e-5 Pa·s, T₀ 273 K, S 111 K; künye
#: bilgisi, kaynak doğrulanmadı). Çıkışta T ≈ 60 K'e iner: yasanın aralığı dışı, maliyeti
#: etkilemez.
HAVA = dict(mu_ref=1.716e-5, T_ref=273.0, S=111.0, prandtl=0.72, prandtl_turbulent=0.9,
            law='sutherland', turbulent=True)
#: C3'ün iç şok ayarı (tools/euler3d/onarim.py SOK_VAN_ALBADA'nın çekirdek seçenekleri).
SEMA = dict(limiter='van_albada', shock_sensor='continuous', shock_band_flux='hll')


def kontur():
    rt, v = B12['r_bogaz_m'], VARSAYIM
    re, L = rt * math.sqrt(B12['alan_orani']), B12['L_bolu_rt'] * rt
    R1, R2 = v['yakinsak_yay_rt'] * rt, v['iraksak_yay_rt'] * rt
    b, tn, te = (math.radians(v[k]) for k in ('yakinsak_aci_deg', 'theta_n_deg', 'theta_e_deg'))
    a = np.linspace(-b, 0.0, 9)
    once = np.c_[R1 * np.sin(a), rt + R1 * (1 - np.cos(a))]
    rc = v['giris_yaricapi_rt'] * rt
    x0 = once[0, 0] - (rc - once[0, 1]) / math.tan(b)
    a = np.linspace(0.0, tn, 9)[1:]
    sonra = np.c_[R2 * np.sin(a), rt + R2 * (1 - np.cos(a))]
    N, E = sonra[-1], np.array([L, re])
    m1, m2 = math.tan(tn), math.tan(te)
    qx = ((E[1] - m2 * E[0]) - (N[1] - m1 * N[0])) / (m1 - m2)
    Q = np.array([qx, N[1] + m1 * (qx - N[0])])
    t = np.linspace(0.0, 1.0, 41)[1:, None]
    return np.r_[[[x0 - rt, rc]], [[x0, rc]], once, sonra,
                 (1 - t) ** 2 * N + 2 * t * (1 - t) * Q + t * t * E]


def ag_kur(n_core, ilk_hucre, jet, uzak, buyume):
    k = kontur()
    # Deney lülesinin çıkış et kalınlığı kaynakta yok: eski ağ seçimi (0,1·r_e)
    # açıkça yazılır; plume_mesh kalınlığı artık kendisi seçmez (karar 23 Ara).
    m = pm.plume_mesh(k, n_core=n_core, first_cell=ilk_hucre, growth=buyume,
                      lip_thickness=0.1 * float(k[-1, 1]),
                      growth_axial=buyume, jet_length=jet, far_radius=uzak, upstream=0.4,
                      check=False)
    pa = B12['p0_pa'] / B12['npr']
    T = VARSAYIM['ortam_sicakligi_k']
    for p in m['patches']:
        if p['kind'] == 'inlet_total':
            p['params'] = dict(p0=B12['p0_pa'], T0=B12['T0_k'])
        elif p['kind'] == 'outlet_pressure':
            p['params'] = dict(p=pa, T=T)
        elif p['kind'] == 'farfield':
            p['params'] = dict(p=pa, T=T, u=0.0, stagnant=True)
        elif p['kind'] == 'slip_wall':
            p['kind'] = 'noslip_adiabatic'
    return m


def _mach(oran, ses_ustu):
    """A/A* → M (ikiye bölme)."""
    f = lambda M: ((1 + 0.2 * M * M) / 1.2) ** 3 / M - oran
    lo, hi = (1.0, 50.0) if ses_ustu else (1e-6, 1.0)
    for _ in range(80):
        q = 0.5 * (lo + hi)
        lo, hi = (q, hi) if (f(q) > 0) != ses_ustu else (lo, q)
    return 0.5 * (lo + hi)


def baslangic(m, ayrilma=0.35):
    """1B izantropik akış p < ``ayrilma``·p_a olana dek, sonrası durgun ortam."""
    c = kontur()
    rt, p0, T0 = B12['r_bogaz_m'], B12['p0_pa'], B12['T0_k']
    pa, Ta = p0 / B12['npr'], VARSAYIM['ortam_sicakligi_k']
    xs = np.linspace(c[0, 0], c[-1, 0], 400)
    M = np.array([_mach(max((np.interp(x, *c.T) / rt) ** 2, 1.0), x > 0) for x in xs])
    p = p0 / (1 + 0.2 * M * M) ** 3.5
    kes = xs[np.flatnonzero((xs > 0) & (p < ayrilma * pa))[0]]
    U = []
    for b in m['blocks']:
        X = b['nodes']
        X = sum(X[i:X.shape[0] - 1 + i, j:X.shape[1] - 1 + j, k:X.shape[2] - 1 + k]
                for i in (0, 1) for j in (0, 1) for k in (0, 1)) / 8.0
        x, r = X[..., 0], np.hypot(X[..., 1], X[..., 2])
        ic = b['name'].startswith('nozzle') & (x < kes)
        Mx, pw = np.interp(x, xs, M), np.where(ic, np.interp(x, xs, p), pa)
        T = np.where(ic, T0 / (1 + 0.2 * Mx * Mx), Ta)
        u = np.where(ic, Mx * np.sqrt(GAMMA * R * T), 0.0)
        # Duvara 1/7 kuvvet profili: ilk adımda sonsuz kesme olmasın.
        u = u * np.clip(1 - r / np.interp(x, *c.T), 1e-4, 1.0) ** (1 / 7)
        rho = pw / (R * T)
        V = np.zeros((6,) + x.shape)
        V[0], V[1], V[4] = rho, rho * u, pw / (GAMMA - 1) + 0.5 * rho * u * u
        V[5] = 3.0 * HAVA['mu_ref'] * (T / HAVA['T_ref']) ** 0.7
        U.append(np.ascontiguousarray(V))
    return U, float(kes)


def _dagilim(rapor):
    a = np.asarray(rapor)
    q = lambda c: [round(float(v), 3) for v in np.percentile(a[:, c], (5, 50, 90, 99, 100))]
    return dict(adim=len(a), ic_yineleme=q(0), kalinti_cagrisi=q(1), gmres=q(2),
                ortalama_cagri=float(a[:, 1].mean()), ortalama_ic=float(a[:, 0].mean()),
                en_kucuk_dusus=float(a[:, 3].min()),
                alt_adimli_aralik=int(np.sum(a[:, 5] > 1)), yuzdelikler=[5, 50, 90, 99, 100],
                ic_bolu_zaman_ortanca=float(np.nanmedian(a[:, 6])))


def olc_ayar(s, durum, dt, secenek, adim):
    """Aynı alandan ``adim`` adım; duvar saati değil işlemci süresi de yazılır."""
    s.start(**durum)
    t0, c0 = time.monotonic(), time.process_time()
    rap = []
    for _ in range(adim):
        r = s.step(dt, secenek)
        rap.append(r)
        if not r['converged']:
            break
    n = len(rap)
    return dict(secenek=secenek, adim=n, neden=rap[-1]['reason'],
                saniye_adim=(time.monotonic() - t0) / n, islemci_adim=(time.process_time() - c0) / n,
                cagri=float(np.mean([r['residual_calls'] for r in rap])),
                ic=float(np.mean([r['iterations'] for r in rap])),
                gmres=float(np.mean([r['gmres_iterations'] for r in rap])),
                en_kucuk_dusus=float(min(r['drop_min'] for r in rap)),
                onkosul_payi=float(sum(r['precond_seconds'] for r in rap)
                                   / sum(r['seconds'] for r in rap)))


def main():
    a = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    a.add_argument('--cikti', required=True)
    a.add_argument('--sure-s', type=float, default=1150.0, help='toplam süre sınırı')
    a.add_argument('--n-core', type=int, default=6, help='çeyrek çevredeki hücre')
    a.add_argument('--ilk-hucre', type=float, default=2.0e-5)
    a.add_argument('--jet', type=float, default=3.0, help='jet boyu / D_e')
    a.add_argument('--uzak', type=float, default=2.0)
    a.add_argument('--buyume', type=float, default=1.2)
    a.add_argument('--dt-baslangic', type=float, default=1.0e-6)
    a.add_argument('--dt', type=float, nargs='+', default=[1.0e-5, 5.0e-6, 2.5e-6])
    a.add_argument('--baslangic-payi', type=float, default=0.4)
    a.add_argument('--ayar-taramasi', action='store_true')
    a.add_argument('--secenek', type=json.loads, default={},
                   help='iç yineleme ayarı (JSON); boş: çekirdeğin varsayılanı')
    s = a.parse_args()
    import hrma_cfd_native as nat
    bas = time.monotonic()
    kalan = lambda: s.sure_s - (time.monotonic() - bas)
    out = pathlib.Path(s.cikti)
    out.mkdir(parents=True, exist_ok=True)
    m = ag_kur(s.n_core, s.ilk_hucre, s.jet, s.uzak, s.buyume)
    core = nat.urans3.Urans3D(m, gamma=GAMMA, R=R, viscous=HAVA, **SEMA)
    U, kes = baslangic(m)
    duvar = [q for q, p in enumerate(m['patches']) if p['name'] == 'nozzle_wall']
    belge = dict(sema='hrma.cfd3d.a5.maliyet/1', b12=B12, varsayim=VARSAYIM, hava=HAVA,
                 cekirdek=SEMA, hucre=core.cells, N_theta=4 * s.n_core, ayar=vars(s),
                 baslangic_kesme_x_m=kes, yuk_ortalamasi_basta=(os.getloadavg() if hasattr(os, 'getloadavg') else ()),
                 kabul='YOK: maliyet ölçümü; deneyle kıyas yapılamaz (kontur yayımlanmamış)')
    yaz = lambda: (out / 'maliyet.json').write_text(
        json.dumps(belge, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'hücre {core.cells}, N_theta {4 * s.n_core}', flush=True)

    def ilerle(ad, done, total, d):
        if done % 20 == 0 or done == total:
            print(f'{time.monotonic() - bas:7.0f} s  {done:5d}  t = {d["time_s"] * 1e3:.4f} ms  '
                  f'iç {d["inner_iterations"]}', flush=True)
    # 1) Başlangıç geçişi: Δt basamakla büyür (BDF2 oranı ≤ 2).
    core.start(U)
    sinir = s.baslangic_payi * s.sure_s
    dt, rapor, ilk = s.dt_baslangic / 8, [], un.Recorder(m, duvar)
    for adim in (10, 10, 20, 10 ** 6):
        r = un.run(core, m, dt=dt, steps=adim, recorder=ilk, progress=ilerle, options=s.secenek,
                   time_budget_s=max(1.0, min(sinir - (time.monotonic() - bas), kalan())))
        rapor.append({k: r[k] for k in ('reason', 'intervals_done', 'dt_s', 'time_s', 'seconds')})
        print('başlangıç', rapor[-1], r['last_rejection'], flush=True)
        if r['reason'] != 'completed':
            break
        dt *= 2
    belge['baslangic'] = rapor
    durum = core.state()
    un.save_checkpoint(out / 'ara_kayit', core, m)
    c = np.concatenate([d.ravel() for d in core.local_dt(durum['U'], 1.0)])
    belge['cfl'] = {f'{h:g}': [float(v) for v in np.percentile(h / c, (50, 90, 99, 100))]
                    for h in s.dt}
    yaz()
    # 2) Ayar taraması (aynı alan, en büyük olmayan Δt).
    if s.ayar_taramasi:
        belge['tarama'] = []
        for k in (dict(), dict(precond_cycles=2), dict(refactor_every=3), dict(forcing_min=0.03),
                  dict(forcing_min=0.1), dict(predictor=1), dict(predictor=0),
                  dict(freeze_after=1.0)):
            belge['tarama'].append(olc_ayar(core, durum, s.dt_baslangic, k, 4))
            print(belge['tarama'][-1], flush=True)
            yaz()
    # 3) Δt duyarlılığı: hepsi aynı alandan, aynı fiziksel süreye kadar.
    belge['dt'] = []
    pay = kalan() / len(s.dt)
    for h in s.dt:
        core.start(**durum)
        kayit = un.Recorder(m, duvar)
        # Δt'ye 2'şer katla çıkılır; ölçüm nominal Δt'dedir.
        g, t0 = durum['dt_back'], time.monotonic()
        while g * 2 < h:
            g *= 2
            un.run(core, m, dt=g, steps=2, time_budget_s=pay, options=s.secenek)
        t1 = core.time
        r = un.run(core, m, dt=h, steps=10 ** 6, recorder=kayit, progress=ilerle, options=s.secenek,
                   time_budget_s=max(1.0, pay - (time.monotonic() - t0)))
        k = kayit.arrays()
        if r['intervals_done'] < 2:
            belge['dt'].append(dict(dt_s=h, neden=r['reason'], red=r['last_rejection'], adim=0))
            continue
        d = _dagilim(k['inner'])
        yan = np.hypot(*kayit.map.side_force_from_mode(k['modes'][..., 1]).T)
        d.update(dt_s=h, neden=r['reason'], red=r['last_rejection'], baslangic_s=t1,
                 sure_fiziksel_s=core.time - t1,
                 saniye_adim=r['solver_seconds'] / r['intervals_done'],
                 us_hucre_cagri=1e6 * r['solver_seconds'] / core.cells / k['inner'][:, 1].sum(),
                 itki_yuzeyi_kuvveti_n=[float(v) for v in k['force'][[0, -1]][:, duvar].sum(1)[:, 0]],
                 yan_kuvvet_son_n=float(yan[-1]), yan_kuvvet_en_buyuk_n=float(yan.max()))
        belge['dt'].append(d)
        np.savez(out / f'seri_{h * 1e6:g}us.npz', **k, ortalama=kayit.mean)
        print('Δt', d, flush=True)
        yaz()
    belge['yuk_ortalamasi_sonda'] = (os.getloadavg() if hasattr(os, 'getloadavg') else ())
    belge['toplam_sure_s'] = time.monotonic() - bas
    yaz()


if __name__ == '__main__':
    main()
