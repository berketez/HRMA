# -*- coding: utf-8 -*-
"""Yayımlanmış ölçüm ve çözümlerle kıyas; HRMA'nın bugünkü C_D ve λ'sıyla fark.

``lule_euler_{back,cuffel,sivi}.json`` çıktılarını okur, akış çözmez. ``--on c1_``
``boundary_order = 2`` çıktılarını okur ve ``c1_kiyas.json`` yazar.
"""
import json

import numpy as np

import lule as L
from ortak import oku, yaz

#: HRMA'nın bugünkü sabiti (hybrid_rocket_engine.THROAT_DISCHARGE_COEFFICIENT,
#: transient_ballistics.NOZZLE_DISCHARGE_COEFFICIENT, sıvıda CD_throat varsayılanı).
HRMA_CD = 0.98


def sauer_bogaz_basinci(R, g):
    """Boğaz duvarında p/p_t: W = u/a* = 1 + 1/(4R), R = r_c/r_th.

    NACA TM 1147 Denk. 20(b)'deki α ve η'dan türetim (docs LULE-2b/Sauer_1947.md).
    """
    W = 1 + 1 / (4 * R)
    return (1 - (g - 1) / (g + 1) * W * W) ** (g / (g - 1))


def bogaz_serisi(R, g, terim):
    """Boğaz duvarında p/p_t, boğaz geçiş serisinin ilk ``terim`` terimiyle (1/R açılımı).

    u_w = 1 + 1/(4R) − (14γ + 15)/(288R²) + (788γ² + 1383γ + 747)/(27648R³). Katsayılar
    tam potansiyel denklemi, dönmezlik ve duvar koşulundan mertebe mertebe türetildi
    (``bogaz_serisi_turet``); ilk terim Sauer'inkidir. Yöntem Hall 1962'nin (özgün metin
    açılmadı: kaynak doğrulanmadı).
    """
    k = [1 / (4 * R), -(14 * g + 15) / (288 * R ** 2),
         (788 * g * g + 1383 * g + 747) / (27648 * R ** 3)]
    W = 1 + sum(k[:terim])
    return (1 - (g - 1) / (g + 1) * W * W) ** (g / (g - 1))


def bogaz_serisi_turet(terim=3):
    """Serinin duvar katsayıları [u₁, u₂, …](z = 0, y = 1), sembolik (sympy)."""
    import sympy as sp
    g, z, y, e = sp.symbols('gamma z y e', positive=True)
    k = (g + 1) / 2                                  # x = √(k e)·z, v = √(k e)·(…), e = 1/R
    U, V, duvar = [sp.Integer(1)], [], []
    for n in range(1, terim + 1):
        a_b = [(a, b) for a in range(n + 1) for b in range(n - a + 1)]
        cu = [sp.Symbol(f'u{a}_{b}') for a, b in a_b]
        cv = [sp.Symbol(f'v{a}_{b}') for a, b in a_b]
        un = sum(c * z ** a * y ** (2 * b) for c, (a, b) in zip(cu, a_b))
        vn = sum(c * z ** a * y ** (2 * b + 1) for c, (a, b) in zip(cv, a_b))
        u = sum(e ** i * w for i, w in enumerate(U)) + e ** n * un
        v = sum(e ** (i + 1) * w for i, w in enumerate(V)) + e ** n * vn
        a2 = k - (g - 1) / 2 * (u ** 2 + k * e * v ** 2)
        x2 = k * e * z ** 2
        denklemler = (
            (sp.diff(u, y) - sp.diff(v, z), n),
            ((a2 - u ** 2) * sp.diff(u, z) + (a2 - k * e * v ** 2) * k * e * sp.diff(v, y)
             + a2 * k * e * v / y - 2 * u * v * k * e * sp.diff(u, y), n + 1),
            ((v - u * (z * e + x2 * z * e ** 3 / 2)).subs(y, 1 + x2 * e / 2 + x2 ** 2 * e ** 3 / 8), n))
        kosul = []
        for q, d in denklemler:
            q = sp.series(sp.expand(q), e, 0, d + 1).removeO().coeff(e, d)
            kosul += sp.Poly(sp.expand(q), z, y).coeffs()
        s = sp.solve(kosul, cu + cv, dict=True)
        if len(s) > 1:                               # ses altından ses üstüne hızlanan kök
            s = [q for q in s if sp.diff(un.subs(q), z).subs({y: 0, z: 0, g: sp.Rational(7, 5)}) > 0]
        U.append(sp.expand(un.subs(s[0])))
        V.append(sp.expand(vn.subs(s[0])))
        duvar.append(sp.factor(U[-1].subs({z: 0, y: 1})))
    return duvar


def hall_cd(R, g):
    """JPL TR 32-654 errata Denk. (4), üç terim."""
    x = 1 / R
    return 1 - (g + 1) * x ** 2 * (1 / 96 - (8 * g + 21) / 4608 * x
                                   + (754 * g * g + 1971 * g + 2007) / 552960 * x * x)


def duvar_kiyasi(prof, z, p_olc, zt=None):
    c = np.interp(z, prof['z_m'], prof['pw'])
    f = c / p_olc - 1
    return dict(p_cfd=c.tolist(), p_olculen=list(map(float, p_olc)), fark=f.tolist(),
                enbuyuk=float(np.abs(f).max()), rms=float(np.sqrt(np.mean(f ** 2))), ortalama=float(f.mean()))


def dis(s, alan):
    """En ince üçlünün dışdeğeri; yoksa en ince ağ değeri. (değer, GCI, mertebe, sınıf)"""
    g = list(s['gci'][alan].values())[-1]
    son = s['aglar'][-1][alan]
    return dict(ince=son, dis=g['dis'] if g['dis'] is not None else None, GCI=g['GCI'], p=g['p'], sinif=g['sinif'])


def lambda_karsilastir(s, v, lam_hrma):
    """2B Euler'in lüle katsayısı kaybı ⟷ HRMA'nın λ'sı (λ yalnız momentum itkisine)."""
    k = s['aglar'][-1]
    ar = k['alan_orani']
    Me, pe = L.bir_boyut(v, ar)
    g = v['gamma']
    # F1m/F1p oranı: momentum/basınç = γ M²
    m = g * Me ** 2 / (1 + g * Me ** 2)
    b2 = dis(s, 'Isp_orani_2B')
    x2 = b2['dis'] or b2['ince']
    lam2 = 1 - (1 - x2) / m                                  # momentuma vurulan eşdeğer λ
    return dict(Isp_2B_1B=b2, lambda_2B_esdeger=lam2, momentum_payi=m,
                lambda_hrma=lam_hrma, lambda_konik=0.5 * (1 + np.cos(np.radians(k['alfa_deg']))),
                alfa_cikis_deg=k['alfa_deg'],
                fark_puan_itki=100 * ((1 - m + m * lam_hrma) - x2))


def calistir(on=''):
    s = {}
    J = L.back_kaydi()
    B = J['expected_outputs']['wall_static_pressure_tables_B2']
    Lz = J['inputs']['geometry']['nozzle_axial_length_L_in'] * L.IN
    sb, vb = oku(on + 'lule_euler_back.json'), L.vaka('back')
    R = J['inputs']['geometry']['throat_curvature_radius_in'] * L.IN / vb['r_th']
    d1 = {}
    for t in (268, 262):
        q = [x for x in B[f'test_{t}'] if 5 <= x['tap'] <= 29 and x['p_over_pt'] is not None]
        assert not any(x.get('flow_separation_at_tap') for x in q)
        d1[str(t)] = dict(delik=[x['tap'] for x in q], **duvar_kiyasi(
            sb['profil_ince'], np.array([x['z_over_L'] for x in q]) * Lz, np.array([x['p_over_pt'] for x in q])))
        d1[str(t)]['okuma_payi'] = 'tablo, üç hane (±0,0005)'
    s['D1_back_duvar_p'] = d1
    pw = dis(sb, 'bogaz_pw')
    s['D2_sauer'] = dict(R=R, sauer=sauer_bogaz_basinci(R, vb['gamma']), cfd=pw,
                         fark=pw['ince'] / sauer_bogaz_basinci(R, vb['gamma']) - 1,
                         seri={n: bogaz_serisi(R, vb['gamma'], n) for n in (1, 2, 3)},
                         fark_seri3=pw['ince'] / bogaz_serisi(R, vb['gamma'], 3) - 1)
    cb = dis(sb, 'Cd')
    s['D3_hall'] = dict(hall=hall_cd(R, 1.35), cfd=cb, fark=cb['ince'] - hall_cd(R, 1.35))
    sc, vc = oku(on + 'lule_euler_cuffel.json'), L.vaka('cuffel')
    K = L.cuffel_kaydi()
    cc = dis(sc, 'Cd')
    s['D4_cuffel'] = dict(olculen=K['discharge_coefficient']['measured'], vnap2=K['discharge_coefficient']['vnap2_inviscid'],
                          cfd=cc, fark_olcum=cc['ince'] - K['discharge_coefficient']['measured'],
                          fark_vnap2=cc['ince'] - K['discharge_coefficient']['vnap2_inviscid'])
    W = K['wall_pressure_fig4']
    z = np.array(W['z_in'])
    p = np.array(W['p_over_pt'])
    s['bilgi_cuffel_duvar_p'] = dict(**duvar_kiyasi(sc['profil_ince'], z * L.IN, p), z_in=W['z_in'],
                                     okuma_payi_p=W['okuma_payi_p'], okuma_payi_z_in=W['okuma_payi_z_in'])
    dpdz = np.abs(np.gradient(sc['profil_ince']['pw'], np.array(sc['profil_ince']['z_m']) / L.IN))
    pay = W['okuma_payi_p'] + np.interp(z * L.IN, sc['profil_ince']['z_m'], dpdz) * W['okuma_payi_z_in']
    s['bilgi_cuffel_duvar_p']['okuma_payi_toplam'] = pay.tolist()
    s['bilgi_cuffel_duvar_p']['pay_icinde'] = int(np.sum(np.abs(
        np.array(s['bilgi_cuffel_duvar_p']['p_cfd']) - p) <= pay))
    s['D5_ses'] = dict(back=dict(cfd=dis(sb, 'ses_noktasi'), olculen=[0.15, 0.16]),
                       cuffel=dict(cfd=dis(sc, 'ses_noktasi'), olculen=K['sonic_point_xi_over_rth']['measured_range']))
    si, vs = oku(on + 'lule_euler_sivi.json'), L.vaka('sivi')
    h = {}
    for ad, q, v, lam in (('back', sb, vb, 0.5 * (1 + np.cos(np.radians(15)))),
                          ('cuffel', sc, vc, 0.5 * (1 + np.cos(np.radians(15)))),
                          ('sivi_ornek', si, vs, 0.985)):
        c = dis(q, 'Cd')
        h[ad] = dict(Cd_2B=c, Cd_hrma=HRMA_CD, Cd_fark_puan=100 * ((c['dis'] or c['ince']) - HRMA_CD),
                     itki_lambda=lambda_karsilastir(q, v, lam))
    s['hrma_kiyas'] = h
    yaz(on + 'kiyas.json', s)
    return s


if __name__ == '__main__':
    import sys
    s = calistir(sys.argv[2] if sys.argv[1:2] == ['--on'] else '')
    for t, q in s['D1_back_duvar_p'].items():
        print('D1', t, f"enbüyük {q['enbuyuk']:.4f} rms {q['rms']:.4f} ort {q['ortalama']:+.4f}")
        print('   ', [(d, round(100 * f, 1)) for d, f in zip(q['delik'], q['fark'])])
    for a in ('D2_sauer', 'D3_hall', 'D4_cuffel', 'D5_ses'):
        print(a, json.dumps(s[a], ensure_ascii=False))
    q = s['bilgi_cuffel_duvar_p']
    print('45-15 duvar p', [(z, round(c, 3), p, round(o, 3)) for z, c, p, o in zip(
        q['z_in'], q['p_cfd'], q['p_olculen'], q['okuma_payi_toplam'])], 'pay içinde', q['pay_icinde'], '/', len(q['z_in']))
    for a, q in s['hrma_kiyas'].items():
        print(a, json.dumps(q, ensure_ascii=False))
