# -*- coding: utf-8 -*-
"""HRMA sıvı örneğinin nozulu: 3B viskoz dilim ⟷ 2B viskoz çözücü (D1, D2).

    PYTHONPATH=<build>/fast/site:<depo> python native/cfd/tools/ns3d/nozul.py \
        laminer|sa ni nj ilk_hücre_µm T_duvar [derece] [çıktı.json]

Kontur ve gaz: ``/Users/apple/HRMA-calisma/2026-12-22/veri/liquid.json`` yanıtının
``nozzle_contour.points``'i ile aynı sayılar (``test_ortuk_ortak.SIVI_KONTUR``,
``SIVI_GAZ``). Taşınım: HRMA'nın kendi zinciri (``resolve_gas_transport``; kuvvet
yasası).

DUVAR SICAKLIĞI: HRMA'nın bu örnekteki sıcak duvar değeri 800 K'dir (yanıtta
``cooling_system.wall_temperature_hot``; kullanıcı girdisi, çözülmüş duvar değil).
2B çözücü 800 K'de koşamadı (ÖLÇÜLDÜ, 22 Ara 2026: 60–240 istasyon, ilk hücre
10–40 µm; ilk istasyonlarda "i-yüzünde T ≤ 0 (doğrusal yüz kurulumu)": düzlem
istasyonlu ağda komşu merkezlerin ortası, duvar eğriliği yüzünden yüzden bir hücre
kalınlığı kadar kayar ve gradyanlı uzatma soğuk duvarda eksiye taşar). Bu yüzden
yan yana kıyas 2000 K'de yapılır; 800 K yalnız 3B'dedir.
2B ve 3B AYNI (x, r) düğümlerini ve aynı giriş ν̃/ν = 3'ü kullanır.
"""

from __future__ import annotations

import dataclasses
import json
import os
import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[4]))

T_KIYAS = 2000.0

# Sürücü ayarı (algoritma; kökü değiştirmez).
SECENEK = dict(laminer=dict(cfl_max=1.0e6, gmres_max_iterations=30),
               sa=dict(cfl_max=1.0e5, gmres_max_iterations=40))
# Dilimin hücre açısı [°]. ÖLÇÜLDÜ (22 Ara 2026, 60×24×2, viskozite ×100): 1°'de
# eksene komşu hücreler (çevre boyu ~r·Δθ) yüzünden kalıntı 1,6e-5'te takıldı, 5°'de
# 350 çağrıda 1e-8'e indi. Bedeli düz kenarlı kesit: alan sin(5°)/5° → −%0,13.
DERECE = 5.0


def vaka(ni, nj, ilk_um, mu_kat=1.0):
    """(ızgara, gaz, taşınım). ``mu_kat`` ≠ 1 yalnız SINAMA içindir: viskozite
    çarpanı, kalın (kaba ağda çözülen) sınır tabaka verir; motorun sayısı değildir."""
    from hrma.cfd.gas_transport import resolve_gas_transport
    from hrma.cfd.grid_axisym import build_grid_from_wall
    from tests.cfd_native.test_ortuk_ortak import SIVI_GAZ, SIVI_KONTUR
    p = np.array(SIVI_KONTUR)
    z = np.linspace(p[0, 0], p[-1, 0], ni + 1)
    g = build_grid_from_wall(z, np.interp(z, p[:, 0], p[:, 1]), nj, first_cell_m=ilk_um * 1e-6)
    k = dict(SIVI_GAZ)
    tr = resolve_gas_transport(gamma=k['gamma'], T_ref=k['T0'],
                               molecular_weight=8314.462618 / k['R'])
    return g, k, tr if mu_kat == 1.0 else dataclasses.replace(tr, mu_ref=mu_kat * tr.mu_ref)


def sinir_tabakali(g, k, U, T_w, ilk_um, katman=10.0):
    """1B izantropik alana üstel duvar tabakası (yalnız BAŞLANGIÇ alanı): hız 0'a,
    sıcaklık T_w'ye iner; basınç değişmez."""
    U = np.ascontiguousarray(U).copy()
    R = np.asarray(g.R)
    y = 0.5 * (R[1:, -1] + R[:-1, -1])[:, None] - np.asarray(g.r_centers)
    f = 1.0 - np.exp(-y / (katman * ilk_um * 1e-6))
    u = U[..., 1:3] / U[..., :1]
    p = (k['gamma'] - 1) * (U[..., 3] - 0.5 * U[..., 0] * np.sum(u ** 2, -1))
    T = p / (U[..., 0] * k['R'])
    rho = p / (k['R'] * (T_w + (T - T_w) * f))
    u = u * f[..., None]
    U[..., 0], U[..., 1:3] = rho, rho[..., None] * u
    U[..., 3] = p / (k['gamma'] - 1) + 0.5 * rho * np.sum(u ** 2, -1)
    return U


def coz_2b(g, k, tr, turb, U0, T_w, butce=280.0):
    import hrma_cfd_native as m

    from hrma.cfd import steady as st
    v = dict(T_ref=tr.T_ref, mu_ref=tr.mu_ref, cp=tr.cp, prandtl=tr.prandtl,
             prandtl_turbulent=tr.prandtl_turbulent, viscosity_exponent=tr.viscosity_exponent,
             wall_thermal='isothermal', T_wall=np.full(g.ni, T_w),
             c_visc=st.DEFAULT_C_VISC, turbulence='sa_neg' if turb else 'none')
    s = m.solver.AxisymSolver(g, boundary_order=1, **k, viscous=v)
    d = s.solve(U0,
                options=dict(tol_residual=1e-8, settle_tol=1e-6, max_steps=2000,
                             max_residual_calls=200000),
                coupled=dict(sa_cfl=5.0, max_cycles=400) if turb else {}, time_budget_s=butce)
    ek = dict(nu_tilde=d['nu_tilde']) if turb else {}
    d['debi'] = s.residual(d['U'], **ek)[1]['mass_flow_out_kg_s']
    return d


def dilim(g, derece, T_w, p_cikis, nk=2, sinir='periyodik'):
    """2B (x, r) düğümlerinin nk × ``derece``'lik dilimi (eksende sıfır alanlı yüz)."""
    from tests.cfd_native import test_e3_ortak as o
    ni, nj = g.ni, g.nj
    t = np.radians(derece) * (np.arange(nk + 1) - 0.5 * nk)
    Z, R = np.asarray(g.Z), np.asarray(g.R)
    x = np.stack([np.broadcast_to(Z[..., None], Z.shape + (nk + 1,)),
                  R[..., None] * np.cos(t), R[..., None] * np.sin(t)], -1)
    gaz = dict(P0=5000000.0, T0=3328.4475602858874)
    n = (ni, nj, nk)
    s = o.tek_blok(np.ascontiguousarray(x), {
        'i-': ('inlet_total', dict(p0=gaz['P0'], T0=gaz['T0'])),
        'i+': ('outlet_pressure', dict(p=p_cikis, T=gaz['T0'])), 'j-': ('symmetry', {}),
        'j+': ('noslip_isothermal', dict(T_wall=T_w)),
        **({} if sinir == 'periyodik' else {'k-': ('symmetry', {}), 'k+': ('symmetry', {})})})
    if sinir == 'periyodik':
        s['interfaces'] = [dict(a=dict(block=0, face='k-', range=o.yuz_dilimi(n, 'k-')),
                                b=dict(block=0, face='k+', range=o.yuz_dilimi(n, 'k+')),
                                transform=[1, 2, 3], rotation_deg=float(derece * nk))]
    return s, 0.5 * (t[1:] + t[:-1])


def coz_3b(g, k, tr, turb, U0, T_w, p_cikis, derece, nk=2, sinir='periyodik', butce=280.0, secenek=None, tol=1e-6):
    import hrma_cfd_native as m

    from tests.cfd_native.test_e3_cozucu import cevir
    a, teta = dilim(g, derece, T_w, p_cikis, nk, sinir)
    s = m.ns3.NavierStokes3D(a, gamma=k['gamma'], R=k['R'], viscous=dict(
        law='power', mu_ref=tr.mu_ref, T_ref=tr.T_ref, exponent=tr.viscosity_exponent,
        prandtl=tr.prandtl, prandtl_turbulent=tr.prandtl_turbulent, turbulent=turb))
    U = cevir(U0, teta)
    if turb:
        T = (k['gamma'] - 1) * (U[4] - 0.5 * np.sum(U[1:4] ** 2, 0) / U[0]) / (U[0] * k['R'])
        U = np.ascontiguousarray(np.concatenate([U, 3.0 * tr.mu_ref * (T / tr.T_ref)[None]
                                                 ** tr.viscosity_exponent]))
    o = dict(tol_residual=tol, settle_tol=1e-6, max_steps=5000, max_residual_calls=100000,
             **SECENEK['sa' if turb else 'laminer'])
    o.update(secenek or {})
    v = s.solve_steady([U], options=o, time_budget_s=butce)
    return a, s, v


def kiyas(tur, ni, nj, ilk_um, T_w=T_KIYAS, derece=DERECE, nk=2, mu_kat=1.0, **k3):
    from tests.cfd_native.test_ortuk_ortak import baslangic
    turb = tur == 'sa'
    g, k, tr = vaka(ni, nj, ilk_um, mu_kat)
    U0 = sinir_tabakali(g, k, baslangic(g, k), T_w, ilk_um)
    d2 = coz_2b(g, k, tr, turb, U0, T_w)
    # 2B çıkışta uzatma yapar (Pb verilmez); 3B yama basınç ister. Ses üstü çekirdek
    # onu okumaz, ses altı duvar tabakası okur: 2B'nin son duvar hücresinin basıncı
    # verilir. (1000 Pa verilince tabaka dudakta genişliyor, son istasyonlarda q
    # %17–94 artıyor ve laminer koşu oturmuyordu — ÖLÇÜLDÜ.)
    son = np.asarray(d2['U'])[-1, -1]
    p_cikis = float((k['gamma'] - 1) * (son[3] - 0.5 * (son[1] ** 2 + son[2] ** 2) / son[0]))
    a, s, v = coz_3b(g, k, tr, turb, U0, T_w, p_cikis, derece, nk, **k3)
    duvar = next(q for q, p in enumerate(a['patches']) if p['kind'].startswith('noslip'))
    w = s.wall(duvar)
    q3, q2 = w['q'].mean(-1), np.asarray(d2['wall_heat_flux_W_m2'])
    t3 = np.sqrt(np.sum(w['shear'] ** 2, 0)).mean(-1)
    t2 = np.abs(np.asarray(d2['wall_shear_Pa']))
    f = s.patch_fluxes()
    tam = 360.0 / (derece * nk)
    debi = next(v_['mass'] for q, v_ in f.items() if q.startswith('outlet')) * tam
    e = q3 / q2 - 1
    zc = 0.5 * (np.asarray(g.Z)[1:, -1] + np.asarray(g.Z)[:-1, -1])
    i_b = int(np.argmin(np.asarray(g.R)[:, -1]))
    return dict(
        tur=tur, p_cikis=p_cikis, T_duvar=T_w, mu_kat=mu_kat, ag=[ni, nj, nk], ilk_hucre_um=ilk_um, derece=derece, yuk=(os.getloadavg()[0] if hasattr(os, 'getloadavg') else None),
        iki_boyut=dict(neden=d2['reason'], cagri=d2['residual_calls'], saniye=d2['runtime_s'],
                       kalinti=d2['residual'], kalinti_sa=d2.get('sa_residual')),
        uc_boyut=dict(neden=v['reason'], cagri=v['residual_calls'], saniye=v['seconds'],
                      kalinti=v['residual'], kalinti_sa=v['residual_turbulence'],
                      red=v['last_rejection'], mu_t_mu=v['mu_t_over_mu_max'],
                      kalinti_s=v['residual_seconds'], onkosul_s=v['precond_seconds']),
        y_plus=[float(w['y_plus'].min()), float(w['y_plus'].max())],
        q_fark_maks_ic=float(np.max(np.abs(e[2:-2]))), q_fark_ic_istasyon=int(np.argmax(np.abs(e[2:-2]))) + 2,
        q_fark_ilk_son=[float(x) for x in (*e[:2], *e[-2:])], q_fark_ort=float(np.mean(e)),
        tau_fark_maks_ic=float(np.max(np.abs(t3 / t2 - 1)[2:-2])),
        q_tepe=[float(q2.max()), float(q3.max())], bogaz_istasyonu=i_b,
        teta_yayilimi=float(np.max(np.ptp(w['q'], axis=-1) / q3)),
        debi=[float(d2['debi']), float(debi)],
        debi_fark=float(debi / d2['debi'] - 1),
        egri=dict(x_m=zc.tolist(), r_m=np.asarray(g.R)[1:, -1].tolist(), q_2b=q2.tolist(),
                  q_3b=q3.tolist(), tau_2b=t2.tolist(), tau_3b=t3.tolist()))


if __name__ == '__main__':
    tur, ni, nj, um = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), float(sys.argv[4])
    T_w = float(sys.argv[5]) if len(sys.argv) > 5 else T_KIYAS
    der = float(sys.argv[6]) if len(sys.argv) > 6 else DERECE
    s = kiyas(tur, ni, nj, um, T_w, der)
    if len(sys.argv) > 7:
        pathlib.Path(sys.argv[7]).write_text(json.dumps(s, ensure_ascii=False, indent=1))
    s.pop('egri')
    print(json.dumps(s, ensure_ascii=False, indent=0).replace('\n', ' '))
