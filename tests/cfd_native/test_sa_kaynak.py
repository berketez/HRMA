# -*- coding: utf-8 -*-
"""V31 VİSKOZ — SA-neg nokta büyüklükleri: sabitler, kaynak, türevler.

ÖLÇÜTLERİN KAYNAĞI: Allmaras, Johnson & Spalart, ICCFD7-1902 (2012); metin
22 Ara 2026'da okundu, denklem ve sayfa numaraları onundur.
  * sabit listesi (§2.1 s. 2; Denk. 12 altı s. 4; Denk. 21 altı s. 6);
  * duvar yasası çözümü ν̃ = κu_τy, S̃ = u_τ/(κy) (Denk. 23) ve u⁺ kapalı
    biçimi (Denk. 33, basılı sabitleriyle);
  * negatif dal: P_n − D_n ≥ 0 ve 1 + χf_n > 0 (Denk. 18, 20);
  * "c_n1 ≈ 16,46'da difüzyon katsayısı ilk kez negatif" (s. 6);
  * S̃ ≥ 0,3Ω bölgesinde değişmez, yama noktasında C¹ (Denk. 12), asimptot
    (1 − c_v3)Ω (Denk. 13).
Türev ölçütü: mpmath ile 60 basamakta, denklemlerden YENİDEN yazılmış kaynağın
merkezî farkı (çekirdekten ve kâhinden bağımsız).
"""

from __future__ import annotations

import pytest

from tests.cfd_native.test_viskoz_ortak import KAHIN_TOL, YAPILAR, olcum

#: ICCFD7-1902 §2.1 (s. 2), Denk. 12 altı (s. 4), Denk. 21 altı (s. 6).
MAKALE = {'c_b1': 0.1355, 'sigma': 2.0 / 3.0, 'c_b2': 0.622, 'kappa': 0.41,
          'c_w2': 0.3, 'c_w3': 2.0, 'c_v1': 7.1, 'c_t3': 1.2, 'r_lim': 10.0,
          'c_v2': 0.7, 'c_v3': 0.9, 'c_n1': 16.0}
#: Denk. 33'ün basılı sabitleri (s. 10).
U33 = dict(B=5.0333908790505579, a1=8.148221580024245, b1=7.4600876082527945,
           a2=-6.9287093849022945, b2=7.468145790401841,
           c1=2.5496773539754747, c2=1.3301651588535228,
           c3=3.599459109332379, c4=3.6397531868684494)
#: Türevin 60 basamaklı farka göre bağıl payı (çift duyarlık + zincirdeki
#: sadeleşme: f_v2 + χf_v2' iki O(1) sayının farkıdır).
TUREV_TOL = 1.0e-11


def _rastgele(n, tohum):
    """ρ, ν̃, μ, Ω, d: lüle sınır tabakasının geniş zarfı, iki işaretli χ."""
    import numpy as np
    r = np.random.default_rng([20261222, tohum])
    rho = 10.0 ** r.uniform(-2, 1.5, n)
    mu = 10.0 ** r.uniform(-5.5, -3, n)
    chi = 10.0 ** r.uniform(-3, 4, n) * np.where(r.random(n) < 0.3, -1, 1)
    d = 10.0 ** r.uniform(-7, -1.5, n)
    omega = 10.0 ** r.uniform(0, 8, n)
    omega[:20] = 0.0
    nt = chi * mu / rho
    nt[20:40] = 0.0
    return rho, nt, mu, omega, d


def olc_sabitler_ve_islevler():
    import numpy as np
    import hrma_cfd_native as nat
    c = nat.sa_constants()
    nt3 = 3.0 * nat.sa_f_v1(3.0)
    nt5 = 5.0 * nat.sa_f_v1(5.0)
    x = -np.logspace(-3, 3, 20001)
    fn = np.array([nat.sa_f_n(v) for v in x])
    # Aynı bağıntı c_n1 = 16,46 ile: makalenin eşik iddiası (bağımsız yazım)
    kat = lambda cn: float(np.min(1.0 + x * (cn + x ** 3) / (cn - x ** 3)))
    om, nu = 100.0, 1.0e-5
    s_bar_ist = lambda chi, d: chi * nu * (1 - chi / (1 + chi * chi ** 3 / (
        chi ** 3 + 7.1 ** 3))) / (0.41 ** 2 * d * d)
    # χ = 3'te f_v2 < 0: d ile S̄ süpürülür
    sup = []
    for d in np.logspace(-6, -1, 4001):
        s, _ = nat.sa_modified_vorticity(om, 3.0 * nu, d, nu)
        sup.append((s_bar_ist(3.0, d) / om, s / om))
    sup = np.array(sup)
    dis = sup[:, 0] >= -0.7
    return {
        'sabit': c, 'nut_nu_3': nt3, 'nut_nu_5': nt5,
        'fv1_ref': [3.0 * 27.0 / (27.0 + 7.1 ** 3),
                    5.0 * 125.0 / (125.0 + 7.1 ** 3)],
        'difuzyon_min': float(np.min(1.0 + x * fn)),
        'enerji_min': float(np.min(1.0 + x * (fn - 0.622))),
        'cn_16_40': kat(16.40), 'cn_16_50': kat(16.50),
        'S_tilde_min': float(np.min(sup[:, 1])),
        'S_tilde_dis': float(np.max(np.abs(sup[dis, 1]
                                           - (1.0 + sup[dis, 0])))),
        'yama_en_buyuk': float(np.max(sup[~dis, 1])),
        'asimptot': float(sup[0, 1]),
    }


def olc_duvar_yasasi():
    """Denk. 23-30: ν̃ = κu_τy ve du⁺/dy⁺ = 1/(1+χf_v1) (Denk. 24) verilince
    S̃ = u_τ/(κy), r = f_w = 1 ve kaynak + difüzyon = 0 (Denk. 25)."""
    import numpy as np
    import hrma_cfd_native as nat
    from scipy.integrate import quad
    nu, ut = 1.3e-5, 7.0
    c = MAKALE
    cw1 = c['c_b1'] / c['kappa'] ** 2 + (1 + c['c_b2']) / c['sigma']
    yp = np.logspace(-1, 4, 60)
    y = yp * nu / ut
    chi = c['kappa'] * yp
    fv1 = np.array([nat.sa_f_v1(v) for v in chi])
    omega = ut ** 2 / nu / (1.0 + chi * fv1)
    s = np.array([nat.sa_modified_vorticity(o, v * nu, d, nu)[0]
                  for o, v, d in zip(omega, chi, y)])
    rho = np.full_like(y, 1.7)
    k = nat.sa_source(rho, chi * nu, rho * nu, omega, y)
    # (1/σ)d/dy[(ν+ν̃)ν̃'] + (c_b2/σ)ν̃'² = (1+c_b2)/σ·(κu_τ)²
    dif = rho * (1 + c['c_b2']) / c['sigma'] * (c['kappa'] * ut) ** 2
    artik = (k['production'] - k['destruction'] + dif) / k['destruction']

    def u33(q):
        a = U33
        return (a['B'] + a['c1'] * np.log((q + a['a1']) ** 2 + a['b1'] ** 2)
                - a['c2'] * np.log((q + a['a2']) ** 2 + a['b2'] ** 2)
                - a['c3'] * np.arctan2(a['b1'], q + a['a1'])
                - a['c4'] * np.arctan2(a['b2'], q + a['a2']))
    f = lambda q: 1.0 / (1.0 + 0.41 * q * nat.sa_f_v1(0.41 * q))
    fark = [abs(quad(f, 0.0, q, epsabs=1e-12, epsrel=1e-12, limit=400)[0]
                / u33(q) - 1.0) for q in (1.0, 5.0, 30.0, 100.0, 1000.0)]
    return {'S_tilde': float(np.max(np.abs(s * c['kappa'] * y / ut - 1.0))),
            'yok_etme': float(np.max(np.abs(
                k['destruction'] / (rho * cw1 * (c['kappa'] * ut) ** 2) - 1))),
            'denge': float(np.max(np.abs(artik))), 'u_arti': fark}


def _mp_kaynak(mp, rho, nt, mu, om, d):
    """(P − D)·ρ, 60 basamak; ICCFD7-1902 Denk. 1-5, 11-12, 22'den yazıldı."""
    m = mp.mpf
    cb1, s, cb2, k = m('0.1355'), m(2) / 3, m('0.622'), m('0.41')
    cw1 = cb1 / k ** 2 + (1 + cb2) / s
    cw2, cw3, cv1, ct3 = m('0.3'), m(2), m('7.1'), m('1.2')
    cv2, cv3, rl = m('0.7'), m('0.9'), m(10)
    if nt < 0:
        return rho * (cb1 * (1 - ct3) * om * nt + cw1 * (nt / d) ** 2)
    x = rho * nt / mu
    f1 = x ** 3 / (x ** 3 + cv1 ** 3)
    f2 = 1 - x / (1 + x * f1)
    sb = nt / (k * d) ** 2 * f2
    S = om + sb if sb >= -cv2 * om else om + om * (
        cv2 ** 2 * om + cv3 * sb) / ((cv3 - 2 * cv2) * om - sb)
    r = rl if S == 0 else min(nt / (S * (k * d) ** 2), rl)
    g = r + cw2 * (r ** 6 - r)
    fw = g * ((1 + cw3 ** 6) / (g ** 6 + cw3 ** 6)) ** (m(1) / 6)
    return rho * (cb1 * S * nt - cw1 * fw * (nt / d) ** 2)


def olc_turev():
    import mpmath
    import numpy as np
    import hrma_cfd_native as nat
    n = 1500
    rho, nt, mu, om, d = _rastgele(n, 1)
    yer = nat.sa_source(rho, nt, mu, om, d)
    mp = mpmath.mp.clone()
    mp.dps = 60
    en_buyuk = kaynak = 0.0
    atlanan = 0
    for i in range(40, n):                      # ν̃ = 0 kırığı ayrı ölçülür
        a = [mp.mpf(float(v[i])) for v in (rho, nt, mu, om, d)]
        h = abs(a[1]) * mp.mpf(10) ** -20
        f = lambda v: _mp_kaynak(mp, a[0], v, a[2], a[3], a[4])
        f0, fp, fm = f(a[1]), f(a[1] + h), f(a[1] - h)
        sol, sag = (f0 - fm) / h, (fp - f0) / h
        t = (fp - fm) / (2 * h) / a[0]
        if abs(sol - sag) > abs(t * a[0]) * mp.mpf(10) ** -8:
            atlanan += 1                        # r kelepçesinin tam köşesi
            continue
        # Ölçek: üretim ve yok etme türevlerinin büyüklüğü (farkları
        # sadeleştiği yerde toplam türeve göre bağıl hata anlamsızdır).
        P, D = yer['production'][i], yer['destruction'][i]
        olcek = max(abs(float(t)), (abs(P) + abs(D)) / abs(rho[i] * nt[i]))
        en_buyuk = max(en_buyuk, abs(yer['derivative'][i] - float(t)) / olcek)
        kaynak = max(kaynak, abs(P - D - float(f0)) / (abs(P) + abs(D)))
    kirik = nat.sa_source(*(np.array([v, v]) if k != 1 else
                            np.array([-1e-14, 1e-14]) for k, v in
                            enumerate((1.0, 0.0, 1e-5, 250.0, 1e-3))))
    return {'turev': en_buyuk, 'kaynak': kaynak, 'atlanan': atlanan,
            'kirik': float(kirik['derivative'][1] - kirik['derivative'][0]),
            'diag_kurali': bool(np.array_equal(
                yer['jacobian_diag'], np.maximum(-yer['derivative'], 0.0)))}


def olc_kahin():
    import numpy as np
    import hrma_cfd_native as nat
    from hrma.cfd import sa_neg as sa
    a = _rastgele(20000, 2)
    yer, ref = nat.sa_source(*a), sa.sa_source_terms(*a)
    olcek = np.abs(ref.production) + np.abs(ref.destruction)
    olcek = np.where(olcek > 0, olcek, 1.0)
    rho, nt = a[0], a[1]
    o2 = np.maximum(np.abs(ref.jacobian_diag),
                    olcek / np.where(nt == 0, np.inf, np.abs(rho * nt)))
    o2 = np.where(o2 > 0, o2, 1.0)
    return {
        'uretim': float(np.max(np.abs(yer['production'] - ref.production)
                               / olcek)),
        'yok_etme': float(np.max(np.abs(yer['destruction'] - ref.destruction)
                                 / olcek)),
        'kosegen': float(np.max(np.abs(yer['jacobian_diag']
                                       - ref.jacobian_diag) / o2)),
        'delta': abs(nat.sa_point_implicit_delta(1e-3, 5.0, 2e4)
                     / float(sa.sa_point_implicit_delta(1e-3, 5.0, 2e4)) - 1)}


def olc_negatif_dal_ve_serbest_akim():
    import numpy as np
    import hrma_cfd_native as nat
    rho, nt, mu, om, d = _rastgele(20000, 3)
    nt = -np.abs(nt)
    s = nat.sa_source(rho, nt, mu, om, d)
    # Ω = 0, ν̃/ν = 3: üretim 0 ama YOK ETME ≠ 0 (r = r_lim).
    y, nu = 0.5, 1.5e-5
    f = nat.sa_source(*(np.array([v]) for v in (1.0, 3 * nu, nu, 0.0, y)))
    c = MAKALE
    cw1 = c['c_b1'] / c['kappa'] ** 2 + (1 + c['c_b2']) / c['sigma']
    g = 10.0 + 0.3 * (10.0 ** 6 - 10.0)
    fw = g * ((1 + 64.0) / (g ** 6 + 64.0)) ** (1 / 6)
    red = {}
    for oran in (1.0, 2.999, 5.001):
        try:
            nat.sa_freestream_nu_tilde(nu, oran)
            red[str(oran)] = None
        except ValueError:
            red[str(oran)] = 'ValueError'
    return {'P_n_min': float(np.min(s['production'])),
            'D_n_max': float(np.max(s['destruction'])),
            'serbest_P': float(f['production'][0]),
            'serbest_D': float(f['destruction'][0] / (cw1 * fw * (3 * nu / y) ** 2)
                               - 1.0),
            'bant_ici': nat.sa_freestream_nu_tilde(nu, 3.0) / nu, 'red': red}


@pytest.mark.parametrize('cfg', YAPILAR)
def test_sabitler_ve_islevler_makaleyle_ayni(cfg):
    s = olcum(cfg, __name__, 'olc_sabitler_ve_islevler')
    c = s['sabit']
    assert {k: c[k] for k in MAKALE} == MAKALE, c
    cw1 = 0.1355 / 0.41 ** 2 + (1.0 + 0.622) / (2.0 / 3.0)
    assert abs(c['c_w1'] / cw1 - 1.0) < 1e-15, c
    assert c['freestream_chi_band'] == [3.0, 5.0]
    # Denk. 8: ν̃/ν = 3-5 ⇒ ν_t/ν ≈ 0,2-1,3
    assert round(s['nut_nu_3'], 1) == 0.2 and round(s['nut_nu_5'], 1) == 1.3, s
    for a, b in zip((s['nut_nu_3'], s['nut_nu_5']), s['fv1_ref']):
        assert abs(a / b - 1.0) < 1e-14
    # Denk. 18, 20 ve s. 6'daki c_n1 ≈ 16,46 eşiği
    assert s['difuzyon_min'] > 0.0 and s['enerji_min'] > 0.0, s
    assert s['cn_16_40'] > 0.0 > s['cn_16_50'], s
    # Denk. 12-13
    assert s['S_tilde_dis'] < 1e-12, s
    assert s['yama_en_buyuk'] <= 0.3 + 1e-12 and s['S_tilde_min'] > 0.1, s
    assert abs(s['asimptot'] - 0.1) < 1e-3, s


@pytest.mark.parametrize('cfg', YAPILAR)
def test_duvar_yasasi_analitik_cozumu(cfg):
    s = olcum(cfg, __name__, 'olc_duvar_yasasi')
    assert s['S_tilde'] < 1e-12 and s['yok_etme'] < 1e-11, s
    assert s['denge'] < 1e-11, s
    assert max(s['u_arti']) < 1e-10, s


@pytest.mark.parametrize('cfg', YAPILAR)
def test_kaynak_turevi_tam_analitik(cfg):
    s = olcum(cfg, __name__, 'olc_turev')
    assert s['kaynak'] < 1e-13, s
    assert s['turev'] < TUREV_TOL, s
    assert s['atlanan'] < 5 and s['diag_kurali'], s
    # f_t2 ≡ 0'ın bedeli: ν̃ = 0'da türev c_b1·c_t3·Ω kadar sıçrar (s. 6-7).
    assert abs(s['kirik'] / (0.1355 * 1.2 * 250.0) - 1.0) < 1e-6, s


@pytest.mark.parametrize('cfg', YAPILAR)
def test_kaynak_kahinle_ayni(cfg):
    s = olcum(cfg, __name__, 'olc_kahin')
    assert max(s.values()) <= KAHIN_TOL, s
    print(f'BİLGİ {cfg} SA kaynağı ⟷ kâhin: {s}')


@pytest.mark.parametrize('cfg', YAPILAR)
def test_negatif_dal_ve_serbest_akim(cfg):
    s = olcum(cfg, __name__, 'olc_negatif_dal_ve_serbest_akim')
    assert s['P_n_min'] >= 0.0 and s['D_n_max'] <= 0.0, s     # Denk. 18, 22
    assert s['serbest_P'] == 0.0 and abs(s['serbest_D']) < 1e-13, s
    assert abs(s['bant_ici'] - 3.0) < 1e-14
    assert set(s['red'].values()) == {'ValueError'}, s
