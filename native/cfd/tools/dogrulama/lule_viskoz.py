# -*- coding: utf-8 -*-
"""Back lülesinde viskoz koşular: tepe ısı akısının ağ yakınsaması ve Tablo B-3 kıyası.

``laminer``: aynı geometri, durma basıncı 1/100 (boğaz Re_D ~ 2e4): ağ yakınsaması
yalnız ayrıklaştırmayı ölçsün diye (deney karşılığı YOK).
``sa``: koşu 268 koşulu, SA-neg; ölçülen T_w dağılımı duvar koşulu (KABUL_2B.md G5, D7).
Taşınım: ``tests/cfd/test_lule_back.py::transport_air`` (hava, Sutherland μ_ref).
"""
import argparse

import numpy as np

import lule as L
from ortak import yaz


def b3(test):
    from tests.cfd.test_lule_back import b3_si
    return b3_si(test)


def duvar_sicakligi(z, test=268):
    e = b3(test)
    Lz = L.back_kaydi()['inputs']['geometry']['nozzle_axial_length_L_in'] * L.IN
    ok = np.isfinite(e['T_w'])
    s = np.argsort(e['z_over_L'][ok], kind='stable')
    return np.interp(z / Lz, e['z_over_L'][ok][s], e['T_w'][ok][s]), Lz


def kos(tur, kat, nj, d1, budget, sa_cfl=5.0, bas=None, capa='extrapolate', giris_dz=None, giris_oran=1.2,
        sinir=2):
    from tests.cfd.test_lule_back import transport_air
    v = L.vaka('back')
    if tur == 'laminer':
        v['P0'] /= 100.0
    g, n1 = L.ag(v, kat, nj, first_cell_m=d1, giris_dz=giris_dz, giris_oran=giris_oran)
    tr = transport_air(v['T0'])
    Tw, Lz = duvar_sicakligi(0.5 * (g.Z[1:, -1] + g.Z[:-1, -1]))
    vis = dict(T_ref=tr.T_ref, mu_ref=tr.mu_ref, cp=tr.cp, prandtl=tr.prandtl,
               prandtl_turbulent=tr.prandtl_turbulent, viscosity_exponent=tr.viscosity_exponent,
               wall_thermal='isothermal', T_wall=np.ascontiguousarray(Tw), c_visc=4.0,
               turbulence='sa_neg' if tur == 'sa' else 'none')
    ek = dict(U0=None, nu=None)
    if bas is not None:                                    # kaba çözümden başlangıç
        from scipy.interpolate import RegularGridInterpolator as RI
        gk, dk = bas
        zk = gk.z_centers[:, 0]
        ek_ = gk.r_centers / (0.5 * (gk.R[1:, -1] + gk.R[:-1, -1]))[:, None]
        en = g.r_centers / (0.5 * (g.R[1:, -1] + g.R[:-1, -1]))[:, None]
        zn = g.z_centers[:, 0]
        ek0 = ek_[0]
        xi = np.stack([np.clip(np.repeat(zn[:, None], nj, 1), zk[0], zk[-1]), np.clip(en, ek0[0], ek0[-1])], -1)
        ek['U0'] = np.stack([RI((zk, ek0), dk['U'][..., q])(xi) for q in range(4)], -1)
        if tur == 'sa':
            ek['nu'] = np.ascontiguousarray(np.maximum(RI((zk, ek0), dk['nu_tilde'])(xi), 1e-12))
    if tur == 'sa':
        d = L.coz(v, g, n1, viscous=vis, options=dict(tol_residual=1e-6, max_residual_calls=2000000),
                  coupled=dict(sa_cfl=sa_cfl, max_cycles=2000), budget=budget, capa=capa, sinir=sinir, **ek)
    else:
        d = L.coz(v, g, n1, viscous=vis, options=dict(tol_residual=1e-8, settle_tol=1e-8, max_steps=3000),
                  budget=budget, capa=capa, sinir=sinir, **ek)
    k = L.olc(v, g, n1, d, sinir)
    q = d['wall_heat_flux_W_m2']
    zw = 0.5 * (g.Z[1:, -1] + g.Z[:-1, -1])
    # Tepe yalnız boğaz bölgesinde aranır: girişte sınır tabaka sıfır kalınlıkla başlar, oradaki q
    # ağ inceldikçe sınırsız büyür (ön kenar tekilliği).
    bolge = np.where((zw / Lz > 0.35) & (zw / Lz < 0.9), q, -np.inf)
    i = int(np.argmax(bolge))
    # tepe: üç noktadan parabol (yer ve değer ağ adımına yapışmasın)
    a = np.polyfit(zw[i - 1:i + 2] - zw[i], q[i - 1:i + 2], 2)
    x = -a[1] / (2 * a[0])
    k.update(tepe_q=float(np.polyval(a, x)), tepe_z_L=float((zw[i] + x) / Lz), Tw_bogaz=float(Tw[n1]))
    U = d['U']
    p = (v['gamma'] - 1) * (U[:, -1, 3] - 0.5 * (U[:, -1, 1] ** 2 + U[:, -1, 2] ** 2) / U[:, -1, 0])
    mu = tr.viscosity(Tw)
    rhow = p / (v['R'] * Tw)
    y1 = np.hypot(0.5 * (g.R[1:, -1] + g.R[:-1, -1]) - g.r_centers[:, -1], 0.0)
    ut = np.sqrt(np.abs(d['wall_shear_Pa']) / rhow)
    k['yplus_bogaz'] = float((rhow * ut * y1 / mu)[n1])
    k['yplus_maks'] = float((rhow * ut * y1 / mu)[2:-2].max())
    k['ilk_hucre_m'] = d1
    k['son_ret'] = str(d.get('last_rejection', ''))[:160]
    if tur == 'sa':
        k['sa_kalinti'] = d['sa_residual']
        k['mu_t_maks'] = float(d['mu_t'].max() / tr.mu_ref)
    return v, g, d, k, dict(z_L=(zw / Lz).tolist(), q=q.tolist(), tau=d['wall_shear_Pa'].tolist())


def deney_kiyasi(prof, test=268):
    e = b3(test)
    ok = np.isfinite(e['q_w']) & ~e['separated'].astype(bool)
    c = np.interp(e['z_over_L'][ok], prof['z_L'], prof['q'])
    f = c / e['q_w'][ok] - 1
    return dict(z_L=e['z_over_L'][ok].tolist(), q_olculen=e['q_w'][ok].tolist(), q_cfd=c.tolist(),
                fark=f.tolist(), enbuyuk=float(np.abs(f).max()), ortalama=float(f.mean()),
                rms=float(np.sqrt((f ** 2).mean())),
                deney_tepe_z_L=float(e['z_over_L'][ok][np.argmax(e['q_w'][ok])]))


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    a.add_argument('tur', choices=['laminer', 'sa'])
    a.add_argument('--ag', required=True, help='kat:nj:ilk_hucre_um[:giris_um:oran],…')
    a.add_argument('--butce', type=float, default=60.0)
    a.add_argument('--sa_cfl', type=float, default=5.0)
    a.add_argument('--capa', default='extrapolate', choices=['extrapolate', 'core_pressure'])
    a.add_argument('--ad', default=None)
    a.add_argument('--sinir', type=int, default=2, choices=[1, 2], help='boundary_order')
    a.add_argument('--giris_dz_um', type=float, default=None)
    o = a.parse_args()
    k, bas = [], None
    for x in o.ag.split(','):
        kat, nj, d1, *gir = x.split(':')               # isteğe bağlı: :giris_um:oran
        g_dz = float(gir[0]) if gir else o.giris_dz_um
        g_or = float(gir[1]) if len(gir) > 1 else 1.2
        v, g, d, r, prof = kos(o.tur, int(kat), int(nj), float(d1) * 1e-6, o.butce, o.sa_cfl, bas, o.capa,
                             None if g_dz is None else g_dz * 1e-6, g_or, o.sinir)
        bas = (g, d)
        k.append(r)
        print({q: (float(f'{w:.5g}') if isinstance(w, float) else w) for q, w in r.items() if q in (
            'ni', 'nj', 'neden', 'kalinti', 'cagri', 'sure_s', 'Cd', 'itki', 'bogaz_pw', 'tepe_q', 'tepe_z_L',
            'yplus_bogaz', 'yplus_maks', 'sa_kalinti', 'mu_t_maks', 'son_ret')}, flush=True)
    s = dict(tur=o.tur, aglar=k, profil_ince=prof)
    if len(k) >= 3:
        s['gci'] = {q: L.gci_ozet(k, q) for q in ('debi', 'itki', 'bogaz_pw', 'tepe_q')}
        for q, w in s['gci'].items():
            for ag_, r in w.items():
                print(f"  GCI {q:9s} {ag_} {r['sinif']} p {r['p']} GCI {r['GCI']} dış {r['dis']}")
    if o.tur == 'sa':
        s['deney'] = deney_kiyasi(prof)
        print({q: w for q, w in s['deney'].items() if not isinstance(w, list)})
    s['boundary_order'] = o.sinir
    yaz(o.ad or ('' if o.sinir == 1 else 'c1_') + f'lule_viskoz_{o.tur}.json', s)
