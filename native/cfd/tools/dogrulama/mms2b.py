# -*- coding: utf-8 -*-
"""Üretilmiş çözüm (MMS): 2B eksenel simetrik Euler ve viskoz çekirdeğin mertebesi.

YÖNTEM. Kaynak S = ∇·F(U_MS) (eksenel simetrik; r-momentumunda −p/r ve −τ_θθ/r
dahil) sympy ile üretilir; çekirdeğin hal denklemi ya da akı işlevi ÇAĞRILMAZ.
Çekirdeğin kalıntısı R_h(U) = dU/dt = −∇_h·F olduğundan çözülen sistem
R_h(U) + S̄ = 0'dır; S̄ hücre ortalaması (2×2 Gauss, r ağırlıklı).
Çözüm: renkli sonlu fark jakobiyeni + seyrek LU ile sönümlü Newton (çekirdek
kara kutudur, kancası yoktur).

ÜRETİLMİŞ ALAN sınır koşullarını kendisi sağlar:
  * giriş (rezervuar): z = 0'da u_r = 0, T = T0 − u²/2c_p, p = P0 (T/T0)^(γ/(γ−1));
  * eksen: ρ, u_z, p çift; u_r tek (η² ve η çarpanları);
  * kayma duvarı: u_r/u_z = R_w'(z); viskozda u = 0 ve T_w = T_MS(duvar).
``uc``: 'duz' z-türevi iki uçta sıfır (giriş/çıkışın sıfırıncı mertebe dışdeğerlemesi
mertebeyi düşürmez); 'genel' ikisinde de sıfır değil; 'giris' / 'cikis' yalnız o uçta
sıfır değil; 'kontrol' = 'duz' + düz duvar + duvara dik türevi sıfır skalerler
(hiçbir sınır kapanışı mertebe düşürmez: düzeneğin kendisini sınar). '…_pb' ekiyle çıkış basıncı verilir.

Kaynak: Roache, "Code Verification by the Method of Manufactured Solutions",
J. Fluids Eng. 124 (2002); Salari & Knupp SAND2000-1444 — ikisi de bu oturumda
açılmadı: kaynak doğrulanmadı. Yöntem tanımı yukarıda kendi başına yeterlidir.
"""
import argparse
import functools
import time

import numpy as np

from ortak import mertebe, native, yaz

# Boyutlar: L = 0,2 m, R0 = 0,1 m; gaz R = 287, γ = 1,4 (sınama gazı).
L, RAD = 0.2, 0.1
GAM, RG, P0, T0 = 1.4, 287.0, 1.0e6, 1000.0
CP = GAM * RG / (GAM - 1.0)
PR, OMEGA, TREF = 0.7, 0.6, 1000.0
PB = 0.75e6                     # '…_pb' vakalarının çıkış basıncı [Pa]


@functools.lru_cache(maxsize=None)
def alanlar(viskoz, uc, mu_ref=0.0, cevresel=True):
    """MMS alanları ve kaynak yoğunluğu [∇·F, 4] (lambdify edilmiş)."""
    import sympy as sp
    z, r = sp.symbols('z r', positive=True)
    s = z / L
    # '…_pb': çıkışta p = PB (düzgün); çekirdek Pb ile koşar. Ses altı çıkış hücreleri böylece
    # dışdeğerleme yerine verilen basıncı alır.
    pb, uc = uc.endswith('_pb'), uc.removesuffix('_pb')
    # '…_ince': ses altı duvar tabakası ince (u ∝ 1 − η^16, çekirdek M ≈ 2,2). '…_ince' olmadan
    # tabaka çıkış alanının yarısından fazladır ve kesit AKIŞ YÖNÜNDE ses altı gibi davranır
    # (∫(1 − M²)/M² dA > 0): çıkış basıncı denklemlerden BELİRLENMEZ, dışarıdan verilmelidir.
    ince, uc = uc.endswith('_ince'), uc.removesuffix('_ince')
    # a(0) = 0, a(1) = 1, monoton; uç türevleri vakayı belirler.
    kontrol = uc == 'kontrol'
    a = {'duz': s ** 2 * (3 - 2 * s), 'kontrol': s ** 2 * (3 - 2 * s),
         'genel': s * (sp.Rational(3, 2) - s / 2), 'giris': s * (2 - s), 'cikis': s ** 2}[uc]
    # Duvar: girişte teğeti eksenel (u_r = 0), monoton daralan kanal; kontrolde düz boru.
    b = {'duz': s ** 2 * (3 - 2 * s), 'kontrol': 0 * s, 'giris': s ** 2 * (3 - 2 * s),
         'genel': s ** 2 * (sp.Rational(3, 2) - s / 2), 'cikis': s ** 2 * (sp.Rational(3, 2) - s / 2)}[uc]
    Rw = RAD * (1 - sp.Rational(1, 5) * b)
    e = r / Rw
    # Kontrol vakası: skalerlerin duvara dik türevi de sıfır (e² → e² − e⁴/2); çekirdeğin duvar
    # basıncını hücre merkezinden alması orada mertebe düşürmez.
    e2 = e ** 2 - e ** 4 / 2 if kontrol else e ** 2
    if viskoz:
        # Kaymaz duvar: u ∝ (1 − η²); giriş ses altı, çıkışta çekirdek ses üstü (gerçek lüledeki gibi
        # duvar dibi ses altı kalır).
        uz = 250 * (1 + (3 if ince else 2) * a) * (1 - e ** (16 if ince else 2))
        ur = 20 * e * (1 - e ** 2) * a
    else:
        # Giriş M ≈ 0,33 → çıkış M ≈ 1,6 (ses üstü); duvar teğetliği tam.
        uz = 200 * (1 + sp.Rational(13, 5) * a) * (1 - e2 / 10)
        ur = 20 * e * (1 - e ** 2) * a if kontrol else uz * e * sp.diff(Rw, z)
    q2 = uz ** 2 + ur ** 2
    Tis = T0 - q2 / (2 * CP)
    T = Tis * (1 - a * (sp.Rational(1, 20) + e2 / 10))
    p = P0 * (Tis / T0) ** sp.Float(GAM / (GAM - 1)) * (1 + a * (sp.Rational(1, 20) + e2 / 10))
    if pb:
        p = (1 - a) * P0 * (Tis / T0) ** sp.Float(GAM / (GAM - 1)) + a * PB
    rho = p / (RG * T)
    E = p / (GAM - 1) + rho * q2 / 2
    div = lambda x, y: sp.diff(x, z) + sp.diff(r * y, r) / r
    hoop = p / r if cevresel else 0
    S = [div(rho * uz, rho * ur),
         div(rho * uz ** 2 + p, rho * uz * ur),
         div(rho * uz * ur, rho * ur ** 2 + p) - hoop,
         div((E + p) * uz, (E + p) * ur)]
    ek = {}
    if viskoz:
        mu = mu_ref * (T / TREF) ** sp.Float(OMEGA)
        k = CP * mu / PR
        th = sp.diff(uz, z) + sp.diff(ur, r) + ur / r
        tzz = 2 * mu * sp.diff(uz, z) - sp.Rational(2, 3) * mu * th
        trr = 2 * mu * sp.diff(ur, r) - sp.Rational(2, 3) * mu * th
        ttt = 2 * mu * ur / r - sp.Rational(2, 3) * mu * th
        tzr = mu * (sp.diff(uz, r) + sp.diff(ur, z))
        S[1] -= div(tzz, tzr)
        S[2] -= div(tzr, trr) - ttt / r
        S[3] -= div(tzz * uz + tzr * ur + k * sp.diff(T, z),
                    tzr * uz + trr * ur + k * sp.diff(T, r))
        ek = dict(tzz=tzz, tzr=tzr, trr=trr, qz=-k * sp.diff(T, z), qr=-k * sp.diff(T, r))
    f = lambda x: sp.lambdify((z, r), x, 'numpy', cse=True)
    d = dict(rho=f(rho), uz=f(uz), ur=f(ur), p=f(p), T=f(T), Rw=f(Rw),
             S=[f(x) for x in S])
    d.update({k: f(v) for k, v in ek.items()})
    # Tam debi: çıkıştaki ∫ρu 2πr dr − ∫S_ρ dV girişte ölçülür → girişten.
    d['mdot_in'] = float(sp.Integral((2 * sp.pi * r * rho * uz).subs(z, 0),
                                     (r, 0, RAD)).evalf(15))
    return d


def _bcast(f, z, r):
    return np.broadcast_to(np.asarray(f(z, r), dtype=float), np.shape(z)).copy()


def ag(m, ni, nj, yigma=1.0):
    """``yigma`` > 1: ilk hücre düzgün hücrenin 1/yigma'sı (tanh; duvar dibinde yassı hücre)."""
    from hrma.cfd.grid_axisym import build_grid_from_wall
    z = np.linspace(0.0, L, ni + 1)
    ek = {} if yigma == 1.0 else dict(first_cell_m=RAD / nj / yigma)
    return build_grid_from_wall(z, _bcast(m['Rw'], z, np.ones_like(z)), nj, **ek)


def kaynak_ortalamasi(m, g):
    """Hücre hacim ortalaması S̄ (2×2 Gauss, çift doğrusal dörtgen, r ağırlıklı)."""
    Z, R = g.Z, g.R
    c = [(Z[:-1, :-1], R[:-1, :-1]), (Z[1:, :-1], R[1:, :-1]),
         (Z[1:, 1:], R[1:, 1:]), (Z[:-1, 1:], R[:-1, 1:])]
    t = 1.0 / np.sqrt(3.0)
    top, hac = [0.0] * 4, 0.0
    for x in (-t, t):
        for y in (-t, t):
            N = [(1 - x) * (1 - y) / 4, (1 + x) * (1 - y) / 4,
                 (1 + x) * (1 + y) / 4, (1 - x) * (1 + y) / 4]
            Nx = [-(1 - y) / 4, (1 - y) / 4, (1 + y) / 4, -(1 + y) / 4]
            Ny = [-(1 - x) / 4, -(1 + x) / 4, (1 + x) / 4, (1 - x) / 4]
            zz = sum(n * q[0] for n, q in zip(N, c))
            rr = sum(n * q[1] for n, q in zip(N, c))
            jac = (sum(n * q[0] for n, q in zip(Nx, c)) * sum(n * q[1] for n, q in zip(Ny, c))
                   - sum(n * q[0] for n, q in zip(Ny, c)) * sum(n * q[1] for n, q in zip(Nx, c)))
            w = 2 * np.pi * rr * jac
            hac = hac + w
            for v in range(4):
                top[v] = top[v] + w * _bcast(m['S'][v], zz, rr)
    assert np.max(np.abs(hac / g.volume - 1.0)) < 1e-10   # ağın hacmiyle aynı
    return np.stack(top, -1) / g.volume[..., None]


def tam_durum(m, g):
    w = np.stack([_bcast(m[k], g.z_centers, g.r_centers) for k in ('rho', 'uz', 'ur', 'p')], -1)
    return w, kons(w)


def kons(w):
    U = np.empty_like(w)
    U[..., 0] = w[..., 0]
    U[..., 1] = w[..., 0] * w[..., 1]
    U[..., 2] = w[..., 0] * w[..., 2]
    U[..., 3] = w[..., 3] / (GAM - 1) + 0.5 * w[..., 0] * (w[..., 1] ** 2 + w[..., 2] ** 2)
    return np.ascontiguousarray(U)


def ilkel(U):
    r, uz, ur = U[..., 0], U[..., 1] / U[..., 0], U[..., 2] / U[..., 0]
    return np.stack([r, uz, ur, (GAM - 1) * (U[..., 3] - 0.5 * r * (uz ** 2 + ur ** 2))], -1)


def cekirdek(g, m, viskoz, mu_ref, mod, ikinci=True, Pb=None, capa='extrapolate', sinir=1,
             sinirlayici='minmod'):
    """R_h(U) işlevi (C++). ``ikinci=False`` yalnız Euler'de: birinci mertebe (ters mutasyon).

    ``sinir``: çekirdeğin ``boundary_order``'ı (1 | 2). Değişiklikten önceki yapıya karşı da
    koşabilsin diye 1'de anahtar GEÇİRİLMEZ.
    """
    bo = {} if sinir == 1 else dict(boundary_order=sinir)
    if sinirlayici != 'minmod':
        bo['limiter'] = sinirlayici
    if viskoz:
        zw = 0.5 * (g.Z[:-1, -1] + g.Z[1:, -1])
        rw = 0.5 * (g.R[:-1, -1] + g.R[1:, -1])
        # Duvar yüzünün orta noktası kirişte; T_w eğri duvarın aynı z'sinden.
        Tw = _bcast(m['T'], zw, _bcast(m['Rw'], zw, rw))
        s = mod.solver.AxisymSolver(g, gamma=GAM, R=RG, P0=P0, T0=T0, Pb=Pb,
                                    outlet_subsonic_anchor=capa, **bo, viscous=dict(
            T_ref=TREF, mu_ref=mu_ref, cp=CP, prandtl=PR, viscosity_exponent=OMEGA,
            wall_thermal='isothermal', c_visc=4.0, T_wall=np.ascontiguousarray(Tw)))
        return lambda U: s.residual(U)[0], s
    if ikinci:
        s = mod.solver.AxisymSolver(g, gamma=GAM, R=RG, P0=P0, T0=T0, Pb=Pb, **bo)
        return lambda U: s.residual(U)[0], s
    e = mod.EulerAxisym(g.face_i, g.face_j, g.volume, g.area_planar, gamma=GAM, R=RG,
                              P0=P0, T0=T0, second_order=False, **bo)
    def f(U):
        y = e.residual(U)
        return np.array(y[0] if isinstance(y, tuple) else y)
    return f, e


def jakobiyen(f, U, olcek):
    """Renkli sonlu fark jakobiyeni (5×5 kalıp, 100 çağrı), seyrek (n, n)."""
    import scipy.sparse as sps
    ni, nj = U.shape[:2]
    ii, jj = np.meshgrid(np.arange(ni), np.arange(nj), indexing='ij')
    satir, sutun, deger = [], [], []
    for ci in range(5):
        for cj in range(5):
            sec = (ii % 5 == ci) & (jj % 5 == cj)
            # her hücrenin 5×5 komşuluğundaki TEK etkin hücre
            pi = ii - ((ii - ci + 2) % 5 - 2)
            pj = jj - ((jj - cj + 2) % 5 - 2)
            gec = (pi >= 0) & (pi < ni) & (pj >= 0) & (pj < nj)
            s_, k_ = np.nonzero(gec)
            for v in range(4):
                d = 1e-7 * olcek[v]
                Up, Um = U.copy(), U.copy()
                Up[sec, v] += d
                Um[sec, v] -= d
                dF = (f(Up) - f(Um)) / (2 * d)
                for q in range(4):
                    satir.append(4 * (s_ * nj + k_) + q)
                    sutun.append(4 * (pi[gec] * nj + pj[gec]) + v)
                    deger.append(dF[s_, k_, q])
    satir, sutun, deger = map(np.concatenate, (satir, sutun, deger))
    nz = deger != 0
    return sps.csc_matrix((deger[nz], (satir[nz], sutun[nz])), shape=(4 * ni * nj,) * 2)


def newton(f, U, S, tol=1e-10, maks=30, yaz_=None, dt1=None, ptc_maks=150):
    """R(U) + S = 0; renkli sonlu fark jakobiyeni + SuperLU, çizgi aramalı Newton.

    minmod'un iki farkı sınır hücresinde (özellikle girişte) hemen hemen eşittir; iki dal
    arasında gidip gelen Newton artığın yerel en küçüğünde DÖNGÜYE girer (ölçüldü: 'genel'
    12×6, artık 1,2e-3; aynı ayrık denklemin çözümü vardır ve kararlıdır). ``dt1`` (U → CFL = 1
    yerel Δt) verilirse o durumda sahte zaman sürdürmesine geçilir: (1/Δt − J)δ = R + S, CFL
    artık düştükçe büyür. Çözülen denklem aynıdır; yalnız köke gidiş yolu değişir.
    """
    import scipy.sparse as sps
    import scipy.sparse.linalg as spl
    ni, nj = U.shape[:2]
    n = 4 * ni * nj
    olcek = np.max(np.abs(U), axis=(0, 1))
    fo = np.max(np.abs(S), axis=(0, 1)) + 1e-300
    norm = lambda q: float(np.sqrt(np.mean((q / fo) ** 2)))
    sol, sag = sps.diags(np.tile(1.0 / fo, ni * nj)), sps.diags(np.tile(olcek, ni * nj))
    F = f(U) + S
    gecmis, cfl, tavan = [norm(F)], None, 1e9
    en_iyi, en_iyi_norm = U, gecmis[0]
    for it in range(maks + (0 if dt1 is None else ptc_maks)):
        J = jakobiyen(f, U, olcek)
        if cfl is not None:
            J = J - sps.diags(np.repeat((1.0 / dt1(U)).ravel() / cfl, 4))
        dU = -spl.splu((sol @ J @ sag).tocsc()).solve((F / fo).ravel()).reshape(U.shape) * olcek

        def dene(al):
            try:
                y = f(np.ascontiguousarray(U + al * dU)) + S
                return y, norm(y)
            except Exception:                      # fiziksel olmayan deneme adımı
                return None, np.inf
        al = 1.0
        if cfl is None:
            for _ in range(8):
                Fn, nn = dene(al)
                if nn < gecmis[-1]:
                    break
                al *= 0.5
            else:                                  # iniş yok: sahte zamana geç
                if dt1 is None:
                    break
                cfl = 5.0
                continue
            if al < 0.2 and dt1 is not None and it > 2:
                cfl = 5.0                          # adım boyu çöküyor: aynı döngü
        else:
            while al > 1e-3:
                Fn, nn = dene(al)
                if np.isfinite(nn):
                    break
                al *= 0.5
            else:
                break
            if nn > 3.0 * gecmis[-1]:              # büyük CFL yine dal değiştirtti: tavanı indir
                tavan = max(0.1 * cfl, 5.0)
            tavan = min(1.1 * tavan, 1e9)
            cfl = float(np.clip(cfl * np.clip(gecmis[-1] / nn, 0.5, 2.0), 2.0, tavan))
        U = np.ascontiguousarray(U + al * dU)
        F = Fn
        gecmis.append(nn)
        if nn < en_iyi_norm:
            en_iyi, en_iyi_norm = U, nn
        if yaz_:
            print(f'    {it + 1}: {nn:.2e} (alfa {al:g}, CFL {cfl or np.inf:g})', flush=True)
        if nn < tol:
            break
    gecmis.append(en_iyi_norm)
    return en_iyi, gecmis


def kesme_ic(uc, ni, nj, cevresel=True, cfg='fast'):
    """Euler: tam alanda R_h(U) + S̄'nin iç bölge L2'si, bileşen başına (çözüm gerekmez)."""
    m = alanlar(False, uc, 0.0, True)
    g = ag(m, ni, nj)
    S = kaynak_ortalamasi(alanlar(False, uc, 0.0, cevresel), g)
    f, _ = cekirdek(g, m, False, 0.0, native(cfg))
    # Ölçek her iki durumda da DOĞRU kaynaktan (silinen terim eksende 1/r büyüyüp normu bozar).
    t = (f(tam_durum(m, g)[1]) + S) / np.max(np.abs(kaynak_ortalamasi(m, g)), axis=(0, 1))
    return np.sqrt(np.mean(t[bolgeler(ni, nj)['ic']] ** 2, axis=0))


def bolgeler(ni, nj):
    b = {'ic': np.zeros((ni, nj), bool)}
    b['ic'][ni // 5:-(ni // 5), nj // 5:-(nj // 5)] = True
    for ad, sec in (('giris', np.s_[0, 1:-1]), ('cikis', np.s_[-1, 1:-1]),
                    ('eksen', np.s_[ni // 5:-(ni // 5), 0]),
                    ('duvar', np.s_[ni // 5:-(ni // 5), -1])):
        x = np.zeros((ni, nj), bool)
        x[sec] = True
        b[ad] = x
    b['hepsi'] = np.ones((ni, nj), bool)
    return b


def kos(viskoz, uc, aglar, mu_ref=0.0, ikinci=True, cevresel=True, cfg='fast', sessiz=False,
        kapanis=None, yigma=1.0, sinir=1, sinirlayici='minmod'):
    mod = native(cfg)
    m = alanlar(viskoz, uc, mu_ref, True)
    mS = m if cevresel else alanlar(viskoz, uc, mu_ref, False)
    kayit = []
    for ni, nj in aglar:
        t = time.time()
        g = ag(m, ni, nj, yigma)
        S = kaynak_ortalamasi(mS, g)
        w, U = tam_durum(m, g)
        f, s = cekirdek(g, m, viskoz, mu_ref, mod, ikinci,
                        PB if uc.endswith('_pb') and kapanis is None else None, kapanis or 'extrapolate',
                        sinir, sinirlayici)
        tau = f(U) + S                                     # kesme hatası
        if kayit and (2 * onceki.shape[0], 2 * onceki.shape[1]) == (ni, nj):
            # iç içe ağ: kaba ağın hatası yarıya inmiş olarak başlangıca eklenir (yalnız tahmin)
            U0 = kons(w + 0.5 * np.repeat(np.repeat(onceki, 2, 0), 2, 1))
        else:
            U0 = U
        zaman = mod.EulerAxisym(g.face_i, g.face_j, g.volume, g.area_planar, gamma=GAM, R=RG,
                                P0=P0, T0=T0)
        Uh, gec = newton(f, U0, S, yaz_=None if sessiz else True,
                         dt1=lambda q: zaman.local_dt(q, 1.0))
        onceki = ilkel(Uh) - w
        # minmod dallanması Newton'u durdurabilir. Cebirsel kalıntı, kesme hatasının (tam alanda
        # ölçülen kalıntı) binde birinden küçükse çözüm hatasını etkilemez; büyükse vaka düşer.
        fo = np.max(np.abs(S), axis=(0, 1))
        kn = float(np.sqrt(np.mean((tau / fo) ** 2)))
        if gec[-1] > 1e-3 * kn:
            raise RuntimeError(f'{ni}x{nj}: ayrık denklem çözülmedi (kalıntı {gec[-1]:.1e}, kesme {kn:.1e})')
        wh = ilkel(Uh)
        olc = np.max(np.abs(w), axis=(0, 1))
        olc[2] = olc[1]                                    # u_r, u_z ölçeğiyle
        hata = np.abs(wh - w) / olc
        so = np.max(np.abs(S), axis=(0, 1))
        k = dict(ni=ni, nj=nj, h=1.0 / nj, newton=gec, kesme_normu=kn, sure_s=time.time() - t, hata={}, kesme={})
        for ad, b in bolgeler(ni, nj).items():
            v = g.volume[b][:, None]
            k['hata'][ad] = dict(L2=np.sqrt(np.sum(hata[b] ** 2 * v, 0) / v.sum()).tolist(),
                                 Linf=hata[b].max(0).tolist())
            q = np.abs(tau[b]) / so
            k['kesme'][ad] = dict(L2=np.sqrt(np.sum(q ** 2 * v, 0) / v.sum()).tolist(),
                                  Linf=q.max(0).tolist())
        zw = 0.5 * (g.Z[:-1, -1] + g.Z[1:, -1])
        rw = _bcast(m['Rw'], zw, zw)
        if viskoz:
            # Duvar çıktıları çekirdeğin kendi dizileri: bütçesi sıfıra yakın solve() durumu
            # değiştirmeden son değerlendirmeyi döndürür (test_surucu_tekblok 'butce').
            d = s.solve(Uh, time_budget_s=1e-9)
            assert np.array_equal(d['U'], Uh)
            tz, tr = g.Z[1:, -1] - g.Z[:-1, -1], g.R[1:, -1] - g.R[:-1, -1]
            b = np.hypot(tz, tr)
            nz, nr = -tr / b, tz / b
            al = {k_: _bcast(m[k_], zw, rw) for k_ in ('tzz', 'tzr', 'trr', 'qz', 'qr')}
            q_ = al['qz'] * nz + al['qr'] * nr
            t_ = -((al['tzz'] * nz + al['tzr'] * nr) * nr - (al['tzr'] * nz + al['trr'] * nr) * nz)
            for ad, a_, b_ in (('duvar_q_L2', d['wall_heat_flux_W_m2'], q_),
                               ('duvar_tau_L2', d['wall_shear_Pa'], t_)):
                k[ad] = float(np.sqrt(np.mean((a_ - b_) ** 2) / np.mean(b_ ** 2)))
                sec = np.s_[ni // 5:-(ni // 5)]             # uç sütunlar hariç
                k[ad + '_ic'] = float(np.sqrt(np.mean((a_ - b_)[sec] ** 2) / np.mean(b_[sec] ** 2)))
        else:
            pw = _bcast(m['p'], zw, rw)
            # sinir = 2: YAYIMLANAN duvar yüzü değeri (doğrusal dışdeğer); 1: hücre değeri (dünkü)
            pd = wh[:, -1, 3] if sinir == 1 else np.maximum(1.5 * wh[:, -1, 3] - 0.5 * wh[:, -2, 3],
                                                            0.5 * wh[:, -1, 3])
            k['duvar_p_L2'] = float(np.sqrt(np.mean((pd / pw - 1.0) ** 2)))
        mon = s.residual(Uh)[1] if hasattr(s, 'residual') and ikinci else None
        if mon is not None:
            k['mdot_giris_hata'] = abs(mon['mass_flow_in_kg_s'] / m['mdot_in'] - 1.0)
        kayit.append(k)
        if not sessiz:
            print(f"  {ni}x{nj} newton {gec[0]:.1e}->{gec[-1]:.1e} ({len(gec) - 1}) "
                  f"L2 {np.array(k['hata']['hepsi']['L2'])} Linf {np.array(k['hata']['hepsi']['Linf'])} "
                  f"{k['sure_s']:.1f} s", flush=True)
    h = [k['h'] for k in kayit]
    ozet = {}
    for tur in ('hata', 'kesme'):
        for ad in kayit[0][tur]:
            for no in ('L2', 'Linf'):
                ozet[f'{tur}/{ad}/{no}'] = [
                    mertebe(h, [k[tur][ad][no][v] for k in kayit]) for v in range(4)]
    for a in ('duvar_p_L2', 'mdot_giris_hata', 'duvar_q_L2', 'duvar_q_L2_ic', 'duvar_tau_L2',
              'duvar_tau_L2_ic'):
        if a in kayit[0]:
            ozet[a] = mertebe(h, [k[a] for k in kayit])
    return dict(viskoz=viskoz, uc=uc, mu_ref=mu_ref, ikinci=ikinci, cevresel=cevresel, kapanis=kapanis, yigma=yigma,
                boundary_order=sinir, limiter=sinirlayici,
                degiskenler=['rho', 'u_z', 'u_r', 'p'], aglar=kayit, mertebe=ozet)


def goster(s):
    for a in ('hata/hepsi/L2', 'hata/hepsi/Linf', 'hata/ic/Linf', 'hata/giris/Linf', 'hata/cikis/Linf',
              'hata/eksen/Linf', 'hata/duvar/Linf', 'duvar_p_L2', 'mdot_giris_hata',
              'duvar_q_L2', 'duvar_q_L2_ic', 'duvar_tau_L2', 'duvar_tau_L2_ic'):
        if a in s['mertebe']:
            x = s['mertebe'][a]
            print(f'  {a:20s}', [round(q[-1], 2) if isinstance(q, list) else round(q, 2) for q in x])


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    a.add_argument('vaka', choices=['euler', 'viskoz'])
    a.add_argument('uc', choices=['duz', 'genel', 'giris', 'cikis', 'kontrol', 'duz_pb', 'kontrol_pb', 'genel_pb',
                                   'duz_ince_pb', 'genel_ince_pb'])
    a.add_argument('--ag', default='12x6,24x12,48x24,96x48')
    a.add_argument('--mu', type=float, default=1.0)
    a.add_argument('--birinci', action='store_true')
    a.add_argument('--cevreselsiz', action='store_true')
    a.add_argument('--kapanis', default=None, choices=['extrapolate', 'core_pressure'],
                   help="'…_pb' alanında Pb VERMEDEN koş: ses altı çıkış hücresinin kapanışı")
    a.add_argument('--yigma', type=float, default=1.0)
    a.add_argument('--sinir', type=int, default=2, choices=[1, 2], help='boundary_order')
    a.add_argument('--sinirlayici', default='minmod', choices=['minmod', 'mc'])
    a.add_argument('--ad', default=None)
    o = a.parse_args()
    aglar = [tuple(map(int, x.split('x'))) for x in o.ag.split(',')]
    s = kos(o.vaka == 'viskoz', o.uc, aglar, o.mu if o.vaka == 'viskoz' else 0.0,
            ikinci=not o.birinci, cevresel=not o.cevreselsiz, kapanis=o.kapanis, yigma=o.yigma,
            sinir=o.sinir, sinirlayici=o.sinirlayici)
    goster(s)
    yaz((o.ad or ('' if o.sinir == 1 else 'c1_') + f'mms_{o.vaka}_{o.uc}'
         + (f'_{o.kapanis}' if o.kapanis else '')
         + ('_mc' if o.sinirlayici == 'mc' else '')) + '.json', s)
