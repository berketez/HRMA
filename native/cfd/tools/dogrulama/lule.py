# -*- coding: utf-8 -*-
"""Ağ yakınsaması ve yayımlanmış lüle ölçümleriyle kıyas (kabul: KABUL_2B.md §2–4).

Ağ: boğaz düğümde; giriş–boğaz ve boğaz–çıkış ayrı ayrı düzgün, r = 2 ile iç içe.
Kontur düğümlerde çözümlü (parça parça yay + koni) hesaplanır, ara değerlenmez.
"""
import argparse
import json
import os

import numpy as np

from ortak import KOK, native, oku, yaz

IN = 0.0254
PSIA = 6894.757293168361
QW_SI = 1055.05585262 / 6.4516e-4            # BTU/(s·in²) → W/m²


def konik(r_in, r_i, a_deg, r_th, r_c, d_deg, z_t, z_exit, boru):
    """Boru + giriş yayı + koni + boğaz yayı + koni; r(z) işlevi ve z sınırları (aynı birim)."""
    a, d = np.radians(a_deg), np.radians(d_deg)
    z1, r1 = z_t - r_c * np.sin(a), r_th + r_c * (1 - np.cos(a))
    ra = r_in - r_i * (1 - np.cos(a))
    za = z1 - (ra - r1) / np.tan(a)
    zc = za - r_i * np.sin(a)
    z2, r2 = z_t + r_c * np.sin(d), r_th + r_c * (1 - np.cos(d))

    def r(z):
        z = np.asarray(z, float)
        return np.select(
            [z <= zc, z <= za, z <= z1, z <= z2],
            [np.full_like(z, r_in),
             r_in - r_i + np.sqrt(np.maximum(r_i ** 2 - (z - zc) ** 2, 0)),
             ra - (z - za) * np.tan(a),
             r_th + r_c - np.sqrt(np.maximum(r_c ** 2 - (z - z_t) ** 2, 0))],
            r2 + (z - z2) * np.tan(d))
    return r, zc - boru, z_t, z_exit


def back_kaydi():
    with open(os.path.join(KOK, 'data', 'validation', 'nozzle_back_massier_gier_1964.json'),
              encoding='utf-8') as f:
        return json.load(f)


def cuffel_kaydi():
    with open(os.path.join(KOK, 'data', 'cfd_dogrulama', 'lule_45_15_cuffel.json'),
              encoding='utf-8') as f:
        return json.load(f)


def vaka(ad, egri='polyline'):
    """{r, z0, zt, z1 [m], P0, T0, gamma, R, r_th, bolme}."""
    if ad == 'back':
        G = back_kaydi()['inputs']['geometry']
        Lz = G['nozzle_axial_length_L_in']
        rth = float(np.sqrt(G['throat_area_in2'] / np.pi))
        r, a, t, b = konik(G['nozzle_inlet_radius_R_in'], G['inlet_corner_curvature_radius_in'],
                           G['convergent_half_angle_deg'], rth, G['throat_curvature_radius_in'],
                           G['divergent_half_angle_deg'], G['throat_position_z_over_L'] * Lz, Lz, 0.5)
        gaz = dict(P0=150.6 * PSIA, T0=1484 / 1.8, gamma=1.345, R=287.05)
        return dict(ad=ad, r=lambda z: r(z / IN) * IN, z0=a * IN, zt=t * IN, z1=b * IN,
                    r_th=rth * IN, bolme=(5, 3), alfa=15.0, **gaz)
    if ad == 'cuffel':
        K = cuffel_kaydi()
        G = K['geometry_in']
        r, a, t, b = konik(G['inlet_radius'], G['inlet_corner_radius'], G['convergent_half_angle_deg'],
                           G['throat_radius'], G['throat_curvature_radius'],
                           G['divergent_half_angle_deg'], G['throat_z'], G['exit_z'], 0.5)
        gaz = dict(P0=150.4 * PSIA, T0=1500 / 1.8, gamma=K['gas']['gamma'], R=287.05)
        return dict(ad=ad, r=lambda z: r(z / IN) * IN, z0=a * IN, zt=t * IN, z1=b * IN,
                    r_th=G['throat_radius'] * IN, bolme=(3, 5), alfa=15.0, **gaz)
    if ad == 'sivi':
        # HRMA sıvı örneği konturu (67 nokta); düğümlerde parçalı doğrusal —
        # ürün ucunun kuralı (app._cfd_build_grid) budur, kontur ağla değişmez.
        from tests.cfd_native.test_ortuk_ortak import SIVI_GAZ, SIVI_KONTUR
        k = np.array(SIVI_KONTUR)
        i = int(np.argmin(k[:, 1]))
        # egri='c2': noktalardan geçen düzgün eğri (grid_axisym.wall_radius_at).
        from hrma.cfd.grid_axisym import wall_radius_at
        return dict(ad=ad, r=lambda z: wall_radius_at(k[:, 0], k[:, 1], z, egri), z0=k[0, 0], zt=k[i, 0],
                    z1=k[-1, 0], r_th=k[i, 1], bolme=(2, 6),
                    alfa=float(np.degrees(np.arctan2(k[-1, 1] - k[-2, 1], k[-1, 0] - k[-2, 0]))),
                    **SIVI_GAZ)
    raise ValueError(ad)


def ag(v, kat, nj, first_cell_m=None, giris_dz=None, giris_oran=1.2, sik=0.0):
    """``sik`` > 0: boğaza sıklaştırma, z − z_t = ±L·sinh(sik·s)/sinh(sik) (düzgün eşleme; en küçük
    adım düzgün adımın sik/sinh(sik) katı). Boğaz yayı kısa olan konturda düzgün ağ yayı çözmez.

    ``giris_dz``: ilk eksenel hücre [m]; düzgün adıma ``giris_oran`` ile büyür (ön kenar sınaması)."""
    from hrma.cfd.grid_axisym import build_grid_from_wall
    n1, n2 = v['bolme'][0] * kat, v['bolme'][1] * kat
    if sik > 0.0:
        e = lambda n: np.sinh(sik * np.linspace(0.0, 1.0, n + 1)) / np.sinh(sik)
        z = np.concatenate([(v['zt'] - (v['zt'] - v['z0']) * e(n1))[::-1],
                            v['zt'] + (v['z1'] - v['zt']) * e(n2)[1:]])
        z[0], z[-1] = v['z0'], v['z1']
    else:
        z = np.concatenate([np.linspace(v['z0'], v['zt'], n1 + 1), np.linspace(v['zt'], v['z1'], n2 + 1)[1:]])
    if giris_dz is not None:
        dz, bas_, x = z[1] - z[0], [], giris_dz
        while x < dz:
            bas_.append(x)
            x *= giris_oran
        yer = z[0] + np.cumsum(bas_)
        m = int(np.searchsorted(z, yer[-1] + 0.5 * dz))
        z = np.concatenate([[z[0]], yer, z[m:]])
        n1 += len(yer) + 1 - m
    ek = {} if first_cell_m is None else dict(first_cell_m=first_cell_m)
    return build_grid_from_wall(z, v['r'](z), nj, **ek), n1


def ideal_debi(v):
    g = v['gamma']
    return (np.pi * v['r_th'] ** 2 * v['P0'] * np.sqrt(g / (v['R'] * v['T0']))
            * (2 / (g + 1)) ** ((g + 1) / (2 * (g - 1))))


def bir_boyut(v, ar):
    """1B izantropik ses üstü (M, p/p0) — alan oranından, ikiye bölme."""
    g = v['gamma']
    f = lambda m: (2 / (g + 1) * (1 + (g - 1) / 2 * m * m)) ** ((g + 1) / (2 * (g - 1))) / m
    a, b = 1.0, 20.0
    for _ in range(200):
        c = 0.5 * (a + b)
        a, b = (c, b) if f(c) < ar else (a, c)
    return a, (1 + (g - 1) / 2 * a * a) ** (-g / (g - 1))


def coz(v, g, n1, viscous=None, coupled=None, options=None, U0=None, nu=None, budget=0.0,
        capa='extrapolate', sinir=2, sinirlayici='minmod'):
    from hrma.cfd.steady import _isentropic_initial_state
    mod = native('fast')
    bo = dict(boundary_order=sinir)          # sürücünün varsayılanı 3.1.0'da 2 oldu
    if sinirlayici != 'minmod':
        bo['limiter'] = sinirlayici
    s = mod.solver.AxisymSolver(g, gamma=v['gamma'], R=v['R'], P0=v['P0'], T0=v['T0'],
                                outlet_subsonic_anchor=capa, **bo, **({} if viscous is None else dict(viscous=viscous)))
    if U0 is None:
        U0 = _isentropic_initial_state(g, v['P0'], v['T0'], v['gamma'], v['R'])[0]
    d = s.solve(np.ascontiguousarray(U0),
                options=options or dict(tol_residual=1e-9, settle_tol=1e-9, max_steps=2000),
                coupled=coupled or {}, nu_tilde=nu, time_budget_s=budget)
    d['mon'] = s.residual(d['U'], **({'nu_tilde': d['nu_tilde']} if 'nu_tilde' in d else {}))[1]
    return d


def olc(v, g, n1, d, sinir=1):
    """Debi, C_d, vakum itkisi, boğaz duvar basıncı, duvar ses noktası."""
    U, gm = d['U'], v['gamma']
    rho, uz, ur = U[..., 0], U[..., 1] / U[..., 0], U[..., 2] / U[..., 0]
    p = (gm - 1) * (U[..., 3] - 0.5 * rho * (uz ** 2 + ur ** 2))
    A = g.face_i[-1, :, 0]                                     # 2π dahil
    f = p + rho * uz ** 2
    # İtki = çekirdeğin çıkış yüzü akısı: hayalet son hücrenin kopyası, minmod eğimi sıfır → akı
    # hücre değeriyle. Korunum bu akıya bağlıdır (gözlenen mertebe ~1,9). Son hücreler çıkış
    # yüzü değerini taşıdığından düzleme ayrıca dışdeğerlemek mertebeyi 1'e düşürür (ölçüldü).
    itki = float(np.sum(f[-1] * A))
    itki_d = float(np.sum((1.5 * f[-1] - 0.5 * f[-2]) * A))
    if sinir == 2:
        # boundary_order = 2: çıkış yüzü akısı DIŞDEĞER durumla kurulur (ses üstü çıkış); itki
        # yine çekirdeğin kendi yüz akısıdır. Eski okuma `itki_dis`e taşınır.
        w = np.stack([rho, uz, p], -1)
        b = 1.5 * w[-1] - 0.5 * w[-2]
        itki, itki_d = float(np.sum((b[:, 2] + b[:, 0] * b[:, 1] ** 2) * A)), itki
    ph = p[:, -1]
    pw = 1.5 * p[:, -1] - 0.5 * p[:, -2]                       # duvara doğrusal dışdeğer
    zw = g.z_centers[:, -1]
    orta = lambda q: 0.5 * float(q[n1 - 1] + q[n1])
    mdot = float(d['mon']['mass_flow_out_kg_s'])
    M2 = lambda q: 2 / (gm - 1) * ((q / v['P0']) ** (-(gm - 1) / gm) - 1)
    m = M2(pw)
    k = int(np.argmax(m >= 1.0))
    zs = zw[k - 1] + (1 - m[k - 1]) / (m[k] - m[k - 1]) * (zw[k] - zw[k - 1])
    ar = (g.R[-1, -1] / v['r_th']) ** 2
    Me, pe = bir_boyut(v, ar)
    # 1B ideal: ṁ_ideal, momentum + basınç
    mi = ideal_debi(v)
    Te = v['T0'] / (1 + (gm - 1) / 2 * Me ** 2)
    ue = Me * np.sqrt(gm * v['R'] * Te)
    F1m, F1p = mi * ue, pe * v['P0'] * np.pi * g.R[-1, -1] ** 2
    lam = 0.5 * (1 + np.cos(np.radians(v['alfa'])))
    return dict(ni=g.ni, nj=g.nj, N=g.ni * g.nj, neden=d['reason'], kalinti=d['residual'],
                cagri=d['residual_calls'], sure_s=d['runtime_s'],
                debi=mdot, debi_giris=float(d['mon']['mass_flow_in_kg_s']), Cd=mdot / mi,
                itki=itki, itki_dis=itki_d,
                bogaz_pw=orta(pw) / v['P0'], bogaz_pw_hucre=orta(ph) / v['P0'],
                ses_noktasi=float((v['zt'] - zs) / v['r_th']),
                Isp_orani_2B=(itki / mdot) / ((F1m + F1p) / mi),          # 2B / 1B özgül itki (vakum)
                Isp_orani_1B_lambda=(lam * F1m + F1p) / (F1m + F1p), alfa_deg=v['alfa'], alan_orani=ar)


def profil(v, g, d):
    U, gm = d['U'], v['gamma']
    rho = U[..., 0]
    p = (gm - 1) * (U[..., 3] - 0.5 * (U[..., 1] ** 2 + U[..., 2] ** 2) / rho)
    return g.z_centers[:, -1], (1.5 * p[:, -1] - 0.5 * p[:, -2]) / v['P0'], p[:, -1] / v['P0']


def gci_ozet(k, alan):
    from hrma.utils.gci import gci
    s = {}
    for a in range(len(k) - 2):
        u = k[a:a + 3][::-1]                                   # ince → kaba
        r = gci([q['N'] for q in u], [q[alan] for q in u])
        s[f"{u[0]['ni']}x{u[0]['nj']}"] = dict(
            sinif=r['status'], p=r.get('p'), dis=r.get('f_ext'), GCI=r.get('GCI_fine21'),
            GCI_Fs3=None if r.get('GCI_fine21') is None else r['GCI_fine21'] * 3 / 1.25,
            fark=abs(u[1][alan] / u[0][alan] - 1))
    return s


ALANLAR = ('debi', 'Cd', 'itki', 'itki_dis', 'bogaz_pw', 'bogaz_pw_hucre', 'ses_noktasi', 'Isp_orani_2B')


def euler_dizisi(ad, katlar, nj0, cikti=None, sinir=2, egri='polyline', sinirlayici='minmod',
                 sik=0.0):
    v = vaka(ad, egri)
    k, prof = [], None
    for kat in katlar:
        g, n1 = ag(v, kat, nj0 * kat // katlar[0], sik=sik)
        d = coz(v, g, n1, sinir=sinir, sinirlayici=sinirlayici)
        k.append(olc(v, g, n1, d, sinir))
        q = k[-1]
        print(f"{ad} {q['ni']}x{q['nj']} {q['neden']} kal {q['kalinti']:.1e} Cd {q['Cd']:.5f} F {q['itki']:.4f} "
              f"pw {q['bogaz_pw']:.5f} ({q['bogaz_pw_hucre']:.5f}) ses {q['ses_noktasi']:.4f} "
              f"Isp2B/1B {q['Isp_orani_2B']:.5f} λ1B {q['Isp_orani_1B_lambda']:.5f} {q['sure_s']:.1f} s", flush=True)
        prof = [x.tolist() for x in profil(v, g, d)]
    s = dict(vaka=ad, boundary_order=sinir, wall_curve=egri, limiter=sinirlayici, bogaz_sik=sik, aglar=k, gci={a: gci_ozet(k, a) for a in ALANLAR},
             profil_ince=dict(z_m=prof[0], pw=prof[1], pw_hucre=prof[2]))
    for a in ALANLAR:
        for ag_, r in s['gci'][a].items():
            print(f"  GCI {a:15s} {ag_:9s} {r['sinif']:12s} p {r['p'] or float('nan'):.2f} "
                  f"GCI {100 * (r['GCI'] or float('nan')):.4f} % dış {r['dis'] or float('nan'):.6g}")
    yaz(cikti or ('' if sinir == 1 else 'c1_') + f'lule_euler_{ad}' + ('_c2' if egri == 'c2' else '')
        + ('_mc' if sinirlayici == 'mc' else '') + ('_sik' if sik > 0 else '') + '.json', s)
    return s


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    a.add_argument('ad')
    a.add_argument('--kat', default='8,16,32,64')
    a.add_argument('--nj', type=int, default=12)
    a.add_argument('--cikti', default=None)
    a.add_argument('--sinir', type=int, default=2, choices=[1, 2], help='boundary_order')
    a.add_argument('--egri', default='polyline', choices=['polyline', 'c2'])
    a.add_argument('--sinirlayici', default='minmod', choices=['minmod', 'mc'])
    a.add_argument('--sik', type=float, default=0.0, help='boğaza sıklaştırma (sinh eşleme katsayısı)')
    o = a.parse_args()
    euler_dizisi(o.ad, [int(x) for x in o.kat.split(',')], o.nj, o.cikti, o.sinir, o.egri,
                 o.sinirlayici, o.sik)
