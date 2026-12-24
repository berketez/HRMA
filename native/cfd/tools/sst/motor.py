# -*- coding: utf-8 -*-
"""Nozul duvar akışında SA ⟷ SST-2003m: örnek sıvı motor ve Back–Massier–Gier lülesi.

    python native/cfd/tools/sst/motor.py --kat 1 1.4 --nj 40 56 --d1 4e-6 3e-6 --out motor.json
    python native/cfd/tools/sst/motor.py --vaka back --model sst --kat 1 1.4 --nj 40 56 \
        --d1 4e-6 3e-6 --sinir 2 --out back_isi.json                  # A30: duvar ısısı deneyi
    python native/cfd/tools/sst/motor.py --vaka back --pb-oran 0.3 …   # A30: ayrılmalı lüle

Örnek motorun sayıları yalnız kıyastır; yayımlanmaz (K15).

Kontur ve gaz: `dogrulama/lule.py` 'sivi' vakası (C2 duvar eğrisi, boğaza sık ağ).
Duvar sabit sıcaklıkta: motorun `peak_wall_temperature_K` değeri. Taşınım ürünün
`resolve_gas_transport` zinciridir. 'back' vakası: `dogrulama/lule_viskoz.py`nin ölçülen
T_w dağılımı ve hava taşınımı (koşu 268); ölçülen q ile fark `deney` alanına yazılır.
Ayrılma: boğazdan sonra τ_w'nin işaret değiştirdiği ilk yer (`ayrilma_z_L`, yoksa boş). Giriş türbülansı iki modelde AYNI μ_t/μ = 10'dan
kurulur; SST'nin ayrıca istediği yoğunluk %5'tir (ikisi de VARSAYIM, ölçüm değil).
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'dogrulama'))
import lule as L  # noqa: E402
from ortak import native  # noqa: E402

VERI = '/Users/apple/HRMA-calisma/2026-12-22/veri/liquid.json'
TU, ORAN = 0.05, 10.0


def ara_deger(gk, x, g, ilk=False):
    from scipy.interpolate import RegularGridInterpolator as RI
    duvar = lambda q: 0.5 * (q.R[1:, -1] + q.R[:-1, -1])[:, None]  # noqa: E731
    ek = np.log(1.0 - (gk.r_centers / duvar(gk))[0])[::-1]
    en = np.log(np.maximum(1.0 - g.r_centers / duvar(g), 1e-12))
    zk = gk.z_centers[:, 0]
    pts = np.stack([np.clip(g.z_centers, zk[0], zk[-1]), np.clip(en, ek[0], ek[-1])], -1)
    return np.ascontiguousarray(RI((zk, ek), x[:, ::-1])(pts))


def egrilikli_ag(v, nj, d1, dz_maks=2.5e-3, giris_dz=1.0e-4, buyume=1.2, kat=1.0):
    """Duvar eğriliğine göre eksenel ağ: R''·dz²/4 ≤ d1/2 (kat = 1).

    İki komşu hücre merkezinin ortası i-yüzünün ortasından R''dz²/4 kadar kaçıktır.
    Bu kaçıklık ilk hücre kalınlığına yaklaşınca çekirdeğin doğrusal yüz kurulumu
    soğuk duvarda T ≤ 0 verir ve koşu reddedilir (düzgün ağla ölçüldü: 192×40).
    """
    from hrma.cfd.grid_axisym import build_grid_from_wall
    x = np.linspace(v['z0'], v['z1'], 20001)
    h = x[1] - x[0]
    r2 = np.abs(np.gradient(np.gradient(v['r'](x), h), h))
    dz = np.minimum(dz_maks, np.sqrt(2.0 * d1 / np.maximum(r2, 1e-9))) / kat
    dz[0] = min(dz[0], giris_dz / kat)
    lim = (buyume - 1.0) * h                         # komşu hücre oranı ≤ buyume
    for q in range(1, len(x)):
        dz[q] = min(dz[q], dz[q - 1] + lim)
    for q in range(len(x) - 2, -1, -1):
        dz[q] = min(dz[q], dz[q + 1] + lim)
    N = np.concatenate([[0.0], np.cumsum(0.5 * (1 / dz[1:] + 1 / dz[:-1]) * h)])
    i = int(np.argmin(np.abs(x - v['zt'])))
    n1, n2 = int(np.ceil(N[i])), int(np.ceil(N[-1] - N[i]))
    z = np.concatenate([np.interp(np.linspace(0, N[i], n1 + 1), N, x),
                        np.interp(np.linspace(N[i], N[-1], n2 + 1), N, x)[1:]])
    z[0], z[n1], z[-1] = v['z0'], v['zt'], v['z1']
    return build_grid_from_wall(z, v['r'](z), nj, first_cell_m=d1, stretch='geometric'), n1


def tabakali(g, U, v, tw, delta):
    """Başlangıca duvar tabakası: u → u·f, T → T_w + (T − T_w)f, f = tanh(y/δ); p aynı.

    Soğuk duvarda ilk hücreye ~2600 K'lik sıçrama düşerse çekirdeğin doğrusal yüz
    kurulumu T ≤ 0 verir ve koşu başlamadan reddedilir (ölçüldü). Kökü değiştirmez.
    """
    gm, R = v['gamma'], v['R']
    y = 0.5 * (g.R[1:, -1] + g.R[:-1, -1])[:, None] - g.r_centers
    f = np.tanh(y / delta)
    rho = U[..., 0]
    uz, ur = U[..., 1] / rho, U[..., 2] / rho
    p = (gm - 1) * (U[..., 3] - 0.5 * rho * (uz ** 2 + ur ** 2))
    T = tw[:, None] + (p / (rho * R) - tw[:, None]) * f
    rho, uz, ur = p / (R * T), uz * f, ur * f
    return np.ascontiguousarray(np.stack(
        [rho, rho * uz, rho * ur, p / (gm - 1) + 0.5 * rho * (uz ** 2 + ur ** 2)], -1))


def kos(model, kat, nj, d1, bas=None, sinir=1, budget=270.0, coupled=None, tol=1e-8,
        intensity=TU, ratio=ORAN, vaka='sivi', pb_oran=None,
        cfl_start=5.0, duvar='soguk'):
    from hrma.cfd.gas_transport import resolve_gas_transport
    from hrma.cfd.steady import DEFAULT_C_VISC, _isentropic_initial_state
    mod = native('fast')
    v = L.vaka(vaka, 'c2')
    g, n1 = egrilikli_ag(v, nj, d1, kat=kat)
    if vaka == 'sivi':
        with open(VERI, encoding='utf-8') as f:
            m = json.load(f)
        tw = np.full(g.ni, float(m['thermal_protection']['station_march']['peak_wall_temperature_K']))
        tr = resolve_gas_transport(gamma=v['gamma'], T_ref=v['T0'],
                                   molecular_weight=8314.462618 / v['R'])
    else:
        import lule_viskoz as LV
        from tests.cfd.test_lule_back import transport_air
        tr = transport_air(v['T0'])
        tw = LV.duvar_sicakligi(0.5 * (g.Z[1:, -1] + g.Z[:-1, -1]))[0]
    U0 = np.ascontiguousarray(_isentropic_initial_state(g, v['P0'], v['T0'], v['gamma'], v['R'])[0])
    if duvar == 'adyabatik':                           # T_w: kurtarma sıcaklığı (T0'a yakın)
        tw = np.full(g.ni, v['T0'])
    U0 = tabakali(g, U0, v, tw, 40.0 * d1)
    vis = dict(T_ref=tr.T_ref, mu_ref=tr.mu_ref, cp=tr.cp, prandtl=tr.prandtl,
               prandtl_turbulent=tr.prandtl_turbulent, viscosity_exponent=tr.viscosity_exponent,
               c_visc=DEFAULT_C_VISC,
               turbulence=model)
    vis.update(dict(wall_thermal='adiabatic') if duvar == 'adyabatik'
               else dict(wall_thermal='isothermal', T_wall=np.ascontiguousarray(tw)))
    u_in, rho_in = float(np.mean(U0[0, :, 1] / U0[0, :, 0])), float(np.mean(U0[0, :, 0]))
    if model == 'sst':
        k_in = 1.5 * (intensity * u_in) ** 2
        vis.update(sst_k_inf=k_in, sst_omega_inf=rho_in * k_in / (ratio * tr.mu_ref))
    else:
        # μ_t/μ = χ f_v1(χ) = ratio → χ (ikiye bölme): iki model aynı girdiyi görür.
        lo, hi = 1.0, 1.0e4
        for _ in range(200):
            x = 0.5 * (lo + hi)
            lo, hi = (x, hi) if x * x ** 3 / (x ** 3 + 7.1 ** 3) < ratio else (lo, x)
        vis.update(sa_nu_tilde_inf=lo * tr.mu_ref / rho_in)
    ek = {}
    if bas is not None:
        gk, dk = bas
        U0 = np.stack([ara_deger(gk, dk['U'][..., q], g) for q in range(4)], -1)
        if model == 'sst':
            ek = dict(k=np.maximum(ara_deger(gk, dk['k'], g), 0.0),
                      omega=np.exp(ara_deger(gk, np.log(dk['omega']), g)))
        else:
            ek = dict(nu_tilde=np.maximum(ara_deger(gk, dk['nu_tilde'], g), 1e-12))
    s = mod.solver.AxisymSolver(g, gamma=v['gamma'], R=v['R'], P0=v['P0'], T0=v['T0'],
                                Pb=None if pb_oran is None else pb_oran * v['P0'],
                                boundary_order=sinir, viscous=vis)
    # Levhada iyi olan sa_cfl = 1000 / mean_steps = 2 bu lülede salınıma giriyor (k, ω
    # kalıntısı 90 s'de 2e-4'te kaldı); 20 / 4 ile 130 s'de 5e-6'ya indi (ölçüldü).
    d = s.solve(np.ascontiguousarray(U0), options=dict(tol_residual=tol, settle_tol=1e-8, cfl_start=cfl_start,
                                                      max_residual_calls=2000000),
                coupled=dict(dict(sa_cfl=20.0 if model == 'sst' else 5.0, sa_steps=20,
                                  mean_steps=4, max_cycles=5000,
                                  tol_sa=tol), **(coupled or {})), time_budget_s=budget, **ek)
    if not d['monitors']:
        raise RuntimeError(f"{model} {g.ni}x{g.nj}: ilk adım atılamadı: {d['reason']} {d['last_rejection']}")
    d['mon'] = dict(mass_flow_out_kg_s=d['monitors'][1][-1], mass_flow_in_kg_s=d['monitors'][0][-1])
    o = L.olc(v, g, n1, d, sinir)
    dz, dr = np.diff(g.Z[:, -1]), np.diff(g.R[:, -1])
    boy = np.hypot(dz, dr)
    alan = np.pi * (g.R[1:, -1] + g.R[:-1, -1]) * boy
    tau, q = d['wall_shear_Pa'], d['wall_heat_flux_W_m2']
    zw = 0.5 * (g.Z[1:, -1] + g.Z[:-1, -1])
    y1 = (0.5 * (g.R[1:, -1] + g.R[:-1, -1]) - g.r_centers[:, -1]) * dz / boy
    rho_w = d['wall_pressure_Pa'] / (v['R'] * tw)
    yp = rho_w * np.sqrt(np.abs(tau) / rho_w) * y1 / tr.viscosity(tw)
    bogaz = np.abs(zw - v['zt']) < 0.5 * v['r_th']
    i = int(np.argmax(np.where(bogaz, q, -np.inf)))
    boy_z = zw / (v['z1'] - v['z0'])
    ters = np.flatnonzero((zw > v['zt']) & (tau < 0.0))
    out = dict(vaka=vaka, duvar=duvar, pb_oran=pb_oran, model=model, kat=kat, ni=g.ni, nj=nj, d1_m=d1, sinir=sinir,
               T_wall_K=[float(tw.min()), float(tw.max())],
               ayrilma_z_L=float(boy_z[ters[0]]) if len(ters) else None,
               ayrilma_p_P0=float(d['wall_pressure_Pa'][ters[0]] / v['P0']) if len(ters) else None,
               mu_ref_Pa_s=tr.mu_ref, reason=d['reason'], residual=d['residual'], son_ret=d['last_rejection'][:200],
               turbulans_kalintisi=[d['k_residual'], d['omega_residual']] if model == 'sst'
               else [d['sa_residual']], cevrim=len(d['cycles']), sure_s=d['runtime_s'],
               debi_kg_s=o['debi'], debi_giris_kg_s=d['monitors'][0][-1], Cd=o['Cd'], itki_vakum_N=o['itki'],
               surtunme_N=float(np.sum(tau * dz / boy * alan)), duvar_isisi_W=float(np.sum(q * alan)),
               tepe_q_W_m2=float(q[i]), tepe_q_z_m=float(zw[i]), y_plus_maks=float(yp[2:].max()),
               y_plus_bogaz=float(yp[i]), mu_t_maks=float(d['mu_t'].max() / tr.mu_ref),
               giris=dict(intensity=intensity, mu_t_orani=ratio, u_in_m_s=u_in))
    if vaka == 'back' and pb_oran is None:
        z_L = zw / (L.back_kaydi()['inputs']['geometry']['nozzle_axial_length_L_in'] * L.IN)
        out['deney'] = {q_: w for q_, w in LV.deney_kiyasi(dict(z_L=z_L, q=q)).items()
                        if not isinstance(w, list)}
    return g, d, out, dict(z=zw.tolist(), tau=tau.tolist(), q=q.tolist())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--model', nargs='+', default=['sa_neg', 'sst'])
    ap.add_argument('--kat', type=float, nargs='+', default=[1.0, 1.4],
                    help='eksenel sıklık çarpanı (egrilikli_ag)')
    ap.add_argument('--nj', type=int, nargs='+', default=[40, 56])
    ap.add_argument('--d1', type=float, nargs='+', default=[4e-6, 3e-6])
    ap.add_argument('--sinir', type=int, default=1)
    ap.add_argument('--cfl-start', type=float, default=5.0)
    ap.add_argument('--duvar', choices=('soguk', 'adyabatik'), default='soguk')
    ap.add_argument('--vaka', choices=('sivi', 'back'), default='sivi')
    ap.add_argument('--pb-oran', type=float, default=None, help='geri basınç / P0')
    ap.add_argument('--budget', type=float, default=130.0)
    ap.add_argument('--coupled', type=json.loads, default={})
    ap.add_argument('--out')
    a = ap.parse_args()
    doc = []
    for model in a.model:
        bas = None
        for kat, nj, d1 in zip(a.kat, a.nj, a.d1):
            g, d, o, p = kos(model, kat, nj, d1, bas, a.sinir, a.budget, coupled=a.coupled,
                             vaka=a.vaka, pb_oran=a.pb_oran, cfl_start=a.cfl_start, duvar=a.duvar)
            print(json.dumps(o, default=float), flush=True)
            doc.append(dict(o, profil=p))
            bas = (g, d)
            if a.out:
                with open(a.out, 'w', encoding='utf-8') as f:
                    json.dump(doc, f, ensure_ascii=False, indent=1, default=float)


if __name__ == '__main__':
    main()
