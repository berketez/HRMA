# -*- coding: utf-8 -*-
"""V31 VİSKOZ — SA-neg alan operatörleri: taşınım, difüzyon, toplam kalıntı.

ÖLÇÜTLER: kâhin hrma/cfd/sa_neg.py (KAHIN_TOL); duvar yasası çözümünün boruda
kapalı artığı (eğrilik terimi); üretilmiş çözümle difüzyon (Denk. 9, değişken
ρ ve μ, sympy) ikinci mertebe; taşınımda upwind1 birinci mertebe, muscl2
tekdüze karesel profilde tam; negatif geçici enerjinin azalması (Denk. 17-18).
"""

from __future__ import annotations

import pytest

from tests.cfd_native.test_sa_kaynak import MAKALE
from tests.cfd_native.test_viskoz_ortak import (FAST_TOL, HIZLI_TOL, KAHIN_TOL, RGAZ,
                                                YAPILAR, _c,
                                                bagil, islemci, izgaralar,
                                                mertebeler, olcum,
                                                puruzsuz_durum, soa, tasinim)


def _sa(g):
    import hrma_cfd_native as nat
    op = islemci(g)
    return op, nat.SaNegOperator(op)


def olc_kahin_farki():
    import numpy as np
    from hrma.cfd import sa_neg as sa
    from hrma.cfd.viscous import viscous_residual
    from hrma.cfd.wall_distance import wall_distance_field
    tablo, hizli = {}, {}
    for ad, g in izgaralar().items():
        op, ops = _sa(g)
        U = puruzsuz_durum(g, tohum=1)
        py_tr, tr = tasinim()
        _, aux = viscous_residual(g, U, py_tr, R=RGAZ,
                                  wall_thermal='adiabatic')
        v = aux['velocity_gradients']
        om = _c(sa.vorticity_magnitude(v['u_z'], v['u_r']))
        _, dv = op.residual(soa(U), tr, R=RGAZ, wall_thermal='adiabatic')
        d = _c(wall_distance_field(g))
        r = np.random.default_rng(4)
        # χ: duvarda küçük, içeride büyük; %15 hücrede negatif dal
        nt = 2.0e-3 * (1.0 - np.exp(-d / (0.1 * d.max()))) \
            * r.uniform(0.7, 1.3, d.shape)
        nt = _c(np.where(r.random(d.shape) < 0.15, -0.2 * nt, nt))
        mf = sa.face_mass_flux(g, U[..., 0], U[..., 1] / U[..., 0],
                               U[..., 2] / U[..., 0])
        mf2 = ops.face_mass_flux(_c(U[..., 0]), _c(U[..., 1] / U[..., 0]),
                                 _c(U[..., 2] / U[..., 0]))
        genel = {'omega': bagil(dv['omega'], om),
                 'kutle_akisi': max(bagil(mf2[0], mf[0]), bagil(mf2[1], mf[1]))}
        for sema in ('upwind1', 'muscl2'):
            for verilen in (False, True):
                for giris in (None, 3.0e-5):
                    ref, ax = sa.sa_residual(
                        g, U, py_tr, R=RGAZ, nu_tilde=nt, omega=om,
                        wall_distance=d, mass_flux=mf if verilen else None,
                        inlet_nu_tilde=giris, scheme=sema)
                    ek = {}
                    if verilen:
                        ek.update(mass_flux_i=_c(mf[0]), mass_flux_j=_c(mf[1]))
                    if giris is not None:
                        ek['inlet_nu_tilde'] = np.full(g.nj, giris)
                    yer, dd = ops.residual(soa(U), tr, R=RGAZ, nu_tilde=nt,
                                           omega=om, wall_distance=d,
                                           scheme=sema, **ek)
                    f = {'toplam': bagil(yer, ref),
                         'tasinim': bagil(dd['convective'], ax['convective']),
                         'difuzyon': bagil(dd['diffusive'], ax['diffusive']),
                         'uretim': bagil(dd['production'],
                                         ax['source'].production),
                         'yok_etme': bagil(dd['destruction'],
                                           ax['source'].destruction),
                         'kosegen': bagil(dd['jacobian_diag'],
                                          ax['source'].jacobian_diag),
                         'mu_t': bagil(dd['mu_t'], ax['mu_t']),
                         'negatif_sayi': float(dd['negative_cell_count']
                                               - ax['negative_cell_count'])}
                    f.update(genel)
                    tablo[f'{ad}/{sema}/mf={verilen}/giris={giris}'] = f
        # Hızlandırılmış süpürme: aynı sabit nokta (ölçüt HIZLI_TOL)
        yer, _ = ops.residual(soa(U), tr, R=RGAZ, nu_tilde=nt, omega=om,
                              wall_distance=d)
        hiz, _ = ops.residual(soa(U), tr, R=RGAZ, nu_tilde=nt, omega=om,
                              wall_distance=d, accelerated=True)
        hizli[ad] = bagil(hiz, yer)
        # Yoğunluk terimi kapalı ve düzeltmesiz yüz gradyanı yolları
        for a, b in ((False, True), (True, False)):
            ref, _ = sa.sa_residual(g, U, py_tr, R=RGAZ, nu_tilde=nt, omega=om,
                                    wall_distance=d, density_correction=a,
                                    corrected=b)
            yer, _ = ops.residual(soa(U), tr, R=RGAZ, nu_tilde=nt, omega=om,
                                  wall_distance=d, density_correction=a,
                                  corrected=b)
            tablo[f'{ad}/rho_terimi={a}/duzeltme={b}'] = {
                'toplam': bagil(yer, ref)}
    return {'kahin': tablo, 'hizli': hizli}


def olc_surucu_adimi():
    """steady._sa_update'in iki ara ürünü: sürücü sınırlarıyla kütle akısı ve
    satır örtük Δ(ρν̃); ayrıca yoğun matrisle bağımsız çözüm."""
    import numpy as np
    from hrma.cfd import sa_neg as sa
    from hrma.cfd.euler_core import precompute_geometry
    from hrma.cfd.gradients import (BoundaryFaceValues,
                                    precompute_gradient_geometry)
    from hrma.cfd.steady import _sa_line_implicit_delta
    from tests.cfd_native.test_viskoz_ortak import sinir_yuzleri
    cikti = {}
    r = np.random.default_rng(12)
    for ad, g in izgaralar().items():
        op, ops = _sa(g)
        U = puruzsuz_durum(g, tohum=6)
        rho, uz, ur = U[..., 0], U[..., 1] / U[..., 0], U[..., 2] / U[..., 0]
        w_in, w_out = sinir_yuzleri(U)
        s = np.zeros(g.ni)
        mf = sa.face_mass_flux(
            g, rho, uz, ur,
            bc_rho=BoundaryFaceValues(i_lo=w_in[:, 0], i_hi=w_out[:, 0]),
            bc_uz=BoundaryFaceValues(i_lo=w_in[:, 1], i_hi=w_out[:, 1], j_hi=s),
            bc_ur=BoundaryFaceValues(i_lo=w_in[:, 2], i_hi=w_out[:, 2],
                                     j_lo=s, j_hi=s))
        ek = dict(inlet_face_primitives=soa(w_in),
                  outlet_face_primitives=soa(w_out), no_slip_wall=True)
        yer = ops.face_mass_flux(_c(rho), _c(uz), _c(ur), **ek)
        hiz = ops.face_mass_flux(_c(rho), _c(uz), _c(ur), accelerated=True,
                                 **ek)
        f = {'akı': max(bagil(yer[0], mf[0]), bagil(yer[1], mf[1])),
             'duvar_sizintisi': float(np.max(np.abs(yer[1][:, -1]))),
             'akı_hizli': max(bagil(hiz[0], mf[0]), bagil(hiz[1], mf[1]))}
        mu = 8.0e-5 * r.uniform(0.8, 1.2, rho.shape)
        nt = 1.0e-3 * r.uniform(-0.2, 1.0, rho.shape)
        dt = 10.0 ** r.uniform(-8, -4, rho.shape)
        J = 10.0 ** r.uniform(0, 7, rho.shape)
        R = r.uniform(-1, 1, rho.shape) * 1e3
        ref = _sa_line_implicit_delta(nt, rho, mu, dt, J, R, *mf, g,
                                      precompute_geometry(g),
                                      precompute_gradient_geometry(g))
        d = ops.line_implicit_delta(_c(nt), _c(rho), _c(mu), _c(dt), _c(J),
                                    _c(R), _c(mf[0]), _c(mf[1]))
        f['delta'] = bagil(d, ref)
        # Kapalı sınır: Δt → 0'da Δ = Δt·R (taşınım/difüzyon/kaynak düşer)
        k = np.full_like(dt, 1e-22)
        e = ops.line_implicit_delta(_c(nt), _c(rho), _c(mu), k, _c(J), _c(R),
                                    _c(mf[0]), _c(mf[1]))
        f['acik_sinir'] = bagil(e, k * R)
        cikti[ad] = f
    return cikti


def olc_satir_ortuk_kok():
    """Hüküm-nötrlük: sol taraf yaklaşık da olsa kök residual = 0'dır. Akışsız
    boruda (Ω verili) satır örtük yürüyüş kalıntıyı 1e-8 katına indirir ve
    nokta-örtük yürüyüşle AYNI ν̃'ye varır."""
    import numpy as np
    from hrma.cfd.euler_core import prim_to_cons_axisym
    from hrma.cfd.grid_axisym import build_grid_from_wall
    Rw, nj, ni = 0.05, 10, 2
    g = build_grid_from_wall(np.linspace(0, 0.02, ni + 1),
                             np.full(ni + 1, Rw), nj)
    _, ops = _sa(g)
    tr = tasinim(ussu=0.0, mu_ref=2.0e-3, T_ref=300.0)[1]
    p = np.full((ni, nj), 1.0e5)
    rho = _c(p / (RGAZ * 300.0))
    mu = np.full_like(p, 2.0e-3)
    U = soa(prim_to_cons_axisym(rho, 0 * p, 0 * p, p, 1.4))
    y = _c(Rw - g.r_centers)
    om = np.full_like(p, 400.0)
    mf = dict(mass_flux_i=np.zeros((ni + 1, nj)),
              mass_flux_j=np.zeros((ni, nj + 1)))
    son = {}
    for yol, dt0, adim in (('satir', 1.0, 400), ('nokta', 5.0e-5, 20000)):
        nt = np.full_like(p, 5.0 * 2.0e-3 / float(rho[0, 0]))
        dt = np.full_like(p, dt0)
        ilk = None
        for k in range(adim):
            R, a = ops.residual(U, tr, R=RGAZ, nu_tilde=nt, omega=om,
                                wall_distance=y, **mf)
            n = float(np.max(np.abs(R)))
            ilk = ilk or n
            if n < 1e-9 * ilk:
                break
            if yol == 'satir':
                d = ops.line_implicit_delta(
                    nt, rho, mu, np.full_like(p, min(dt0, 1e-4 * 1.3 ** k)),
                    a['jacobian_diag'], R, *mf.values())
            else:
                d = dt * R / (1.0 + dt * a['jacobian_diag'])
            nt = _c(nt + d / rho)
        son[yol] = {'nt': nt, 'oran': n / ilk, 'adim': k}
    return {'satir': {k: v for k, v in son['satir'].items() if k != 'nt'},
            'nokta': {k: v for k, v in son['nokta'].items() if k != 'nt'},
            'fark': bagil(son['satir']['nt'], son['nokta']['nt']),
            'chi_maks': float((son['satir']['nt'] * rho / mu).max())}


def olc_turbulansli_boru():
    """Tam gelişmiş TÜRBÜLANSLI boru, R⁺ = 5000: viskoz kalıntı (μ_t taşınır)
    ile SA kalıntısı birlikte köke sürülür; taşınım çekirdeği gerekmez (alan
    z'den bağımsız). Momentum her turda tam çözülür: K(μ_t)u = −G."""
    import dataclasses
    import numpy as np
    from hrma.cfd.euler_core import prim_to_cons_axisym
    from hrma.cfd.grid_axisym import build_grid_from_wall
    from tests.cfd_native.test_sa_kaynak import U33
    Rw, nj, mu0, Rarti = 0.05, 96, 2.0e-5, 5000.0
    rho0 = 1.0e5 / (RGAZ * 300.0)
    ut = Rarti * mu0 / (rho0 * Rw)
    G = 2.0 * rho0 * ut ** 2 / Rw
    # Uzun hücre (Δz = 1 m): satır örtük sol taraftaki i-yönü sönüm payı
    # (Γ/σΔz²) kısa hücrede yakınsamayı boğar. Dik boruda merkez, alan ve
    # hacim kapalı biçimde bilinir; grid_axisym köşe döngüsünü global
    # orijinle aldığı için ince hücrede merkezi yuvarlatır (raporda ölçülü).
    g = build_grid_from_wall(np.linspace(0, 2.0, 3), np.full(3, Rw), nj,
                             first_cell_m=0.6 * mu0 / (rho0 * ut))
    rm = 0.5 * (g.R[:-1, 1:] + g.R[:-1, :-1])
    alan = 1.0 * (g.R[:-1, 1:] - g.R[:-1, :-1])
    g = dataclasses.replace(
        g, r_centers=_c(rm), area_planar=_c(alan),
        volume=_c(2.0 * np.pi * rm * alan),
        z_centers=_c(np.broadcast_to([[0.5], [1.5]], rm.shape)))
    op, ops = _sa(g)
    tr = tasinim(ussu=0.0, mu_ref=mu0, T_ref=300.0)[1]
    p = np.full((2, nj), 1.0e5)
    rho, mu = np.full_like(p, rho0), np.full_like(p, mu0)
    durum = lambda u: soa(prim_to_cons_axisym(rho, u, 0 * p, p, 1.4))
    ek = dict(R=RGAZ, wall_thermal='adiabatic', accelerated=True)
    y = _c(Rw - g.r_centers)
    sifir = (np.zeros((3, nj)), np.zeros((2, nj + 1)))
    # Gauss–Seidel boyaması: K üç-köşegendir, üç prob sütunları ayırır.
    prob = [np.arange(nj) % 3 == k for k in range(3)]

    def momentum(mu_t):
        alt, kos, ust = np.zeros(nj), np.zeros(nj), np.zeros(nj)
        for k, m in enumerate(prob):
            r = op.residual(durum(np.broadcast_to(m.astype(float), p.shape)),
                            tr, mu_t=mu_t, **ek)[0][1][0]
            for j in range(nj):
                for dj, hedef in ((-1, alt), (0, kos), (1, ust)):
                    if 0 <= j + dj < nj and (j + dj) % 3 == k:
                        hedef[j] = r[j]
        A = np.diag(kos) + np.diag(alt[1:], -1) + np.diag(ust[:-1], 1)
        u = np.linalg.solve(A, np.full(nj, -G))
        r, d = op.residual(durum(np.broadcast_to(u, p.shape)), tr, mu_t=mu_t,
                           **ek)
        return u, d, float(np.max(np.abs(r[1] / G + 1.0)))
    nt = _c(0.41 * ut * y * (1.0 - 0.5 * y / Rw))        # başlangıç tahmini
    mu_t = _c(rho * nt * 0.9)
    yp = y * rho0 * ut / mu0
    for k in range(400):
        u, d, m_artik = momentum(mu_t)
        R, a = ops.residual(durum(np.broadcast_to(u, p.shape)), tr, R=RGAZ,
                            nu_tilde=nt, omega=d['omega'], wall_distance=y,
                            mass_flux_i=sifir[0], mass_flux_j=sifir[1],
                            accelerated=True)
        olcek = np.abs(a['production']) + np.abs(a['destruction'])
        sa_artik = float(np.max(np.abs(R) / olcek))
        if sa_artik < 1e-9 and m_artik < 1e-9:
            break
        # Ω momentumdan ANINDA gelir (tam çözüm); tampon tabakada Δt > ~1/Ω
        # bu gecikmeli bağı periyot-2'ye kilitler (ölçüldü: 5/Ω ve 30/Ω).
        dt = _c((1.0 + yp / 100.0) / np.maximum(d['omega'], 1.0))
        nt = _c(nt + ops.line_implicit_delta(
            nt, rho, mu, dt, a['jacobian_diag'], R, *sifir) / rho)
        mu_t = _c(a['mu_t']) if k == 0 else _c(np.maximum(
            rho * nt * (rho * nt / mu) ** 3 / ((rho * nt / mu) ** 3
                                               + 7.1 ** 3), 0.0))
    V = g.volume[0]
    ub = float(np.sum(u * V) / np.sum(V)) / ut
    f = 8.0 / ub ** 2
    # Prandtl'ın pürüzsüz boru yasası: 1/√f = 2 log10(Re√f) − 0,8;
    # Re√f = 2R⁺√8 (yalnız R⁺'ye bağlı, yineleme gerekmez).
    f_pr = (2.0 * np.log10(2.0 * Rarti * np.sqrt(8.0)) - 0.8) ** -2
    yp = yp[0]
    c = U33
    u33 = (c['B'] + c['c1'] * np.log((yp + c['a1']) ** 2 + c['b1'] ** 2)
           - c['c2'] * np.log((yp + c['a2']) ** 2 + c['b2'] ** 2)
           - c['c3'] * np.arctan2(c['b1'], yp + c['a1'])
           - c['c4'] * np.arctan2(c['b2'], yp + c['a2']))
    ic = (yp > 1.0) & (yp < 0.03 * Rarti)
    return {'adim': k, 'sa_artik': sa_artik, 'momentum_artik': m_artik,
            'tau_w': float(np.max(np.abs(d['tau_wall_Pa']
                                         / (rho0 * ut ** 2) - 1.0))),
            'f': f, 'f_prandtl': float(f_pr), 'U_b_arti': ub,
            'u33_sapma': float(np.max(np.abs((u / ut)[ic] / u33[ic] - 1.0))),
            'nokta': int(ic.sum()), 'mu_t_mu': float(mu_t.max() / mu0),
            'y1_arti': float(yp.min())}


def olc_duvar_yasasi_boruda():
    """ν̃ = κu_τy, Ω Denk. 24'ten. Düzlemde Denk. 25 artığı sıfırdır; boruda
    yalnız eğrilik terimi kalır: −(1/σ)ρ(ν+ν̃)κu_τ/r. Doğrusal ν̃'de ayrık
    operatör bu artığı TAM verir (Γ doğrusal, r·Γ farkı karesel)."""
    import numpy as np
    from hrma.cfd.euler_core import prim_to_cons_axisym
    from hrma.cfd.grid_axisym import build_grid_from_wall
    Rw, c = 0.05, MAKALE
    g = build_grid_from_wall(np.linspace(0, 0.02, 5), np.full(5, Rw), 40,
                             first_cell_m=2.0e-6)
    _, ops = _sa(g)
    tr = tasinim(ussu=0.0, mu_ref=2.0e-5, T_ref=300.0)[1]
    p = np.full((4, 40), 1.0e5)
    rho = p / (RGAZ * 300.0)
    nu = 2.0e-5 / rho
    U = prim_to_cons_axisym(rho, np.zeros_like(p), np.zeros_like(p), p, 1.4)
    ut = 5.0
    y = Rw - g.r_centers
    nt = c['kappa'] * ut * y
    chi = nt / nu
    om = ut ** 2 / nu / (1 + chi * chi ** 3 / (chi ** 3 + c['c_v1'] ** 3))
    sifir = (np.zeros((5, 40)), np.zeros((4, 41)))
    yer, d = ops.residual(soa(U), tr, R=RGAZ, nu_tilde=_c(nt), omega=_c(om),
                          wall_distance=_c(y), mass_flux_i=sifir[0],
                          mass_flux_j=sifir[1])
    tam = -rho * (nu + nt) * c['kappa'] * ut / (c['sigma'] * g.r_centers)
    olcek = np.abs(d['destruction']) + np.abs(tam)
    # ν̃ = κu_τ(R − r) eksende köşelidir; çekirdek orada ∂ν̃/∂n = 0 dayatır.
    # Bu uyuşmazlık çarpıklık düzeltmesiyle içeri geometrik söner (ölçüldü:
    # hücre başına ~1/70; j = 0: 2,6e-2, 4: 1e-9, 7: 1e-14). İlk sekiz hücre
    # dışarıda; kalan bölge y⁺ = 0,3 … 3400'dür.
    ic = slice(8, None)
    yp = (y * ut / nu)[:, ic]
    return {'artik': float(np.max((np.abs(yer - tam) / olcek)[:, ic])),
            'y_arti': [float(yp.min()), float(yp.max())]}


def _mms():
    import sympy as sp
    z, r = sp.symbols('z r', positive=True)
    L, R0 = sp.Rational(1, 10), sp.Rational(1, 100)
    Rwz = R0 * (1 + sp.Rational(1, 5) * sp.sin(2 * sp.pi * z / L))
    e = r / Rwz
    c = {k: sp.nsimplify(v) for k, v in MAKALE.items()}
    nt = sp.Rational(1, 1000) * (1 - e ** 2) * (
        1 + sp.Rational(3, 10) * sp.cos(2 * sp.pi * z / L))
    rho = 2 * (1 + sp.Rational(4, 10) * sp.sin(2 * sp.pi * z / L)
               * sp.cos(sp.pi * e ** 2 / 2))
    mu = sp.Rational(1, 2000) * (1 + sp.Rational(2, 10) * e ** 2)
    gam = mu + rho * nt
    div = lambda a, b: sp.diff(a, z) + sp.diff(r * b, r) / r
    nz, nr = sp.diff(nt, z), sp.diff(nt, r)
    Q = (div(gam * nz, gam * nr) + c['c_b2'] * rho * (nz ** 2 + nr ** 2)
         - gam / rho * (sp.diff(rho, z) * nz + sp.diff(rho, r) * nr)) \
        / c['sigma']
    f = lambda x: sp.lambdify((z, r), x, 'numpy', cse=True)
    return {'nt': f(nt), 'rho': f(rho), 'mu': f(mu), 'Q': f(Q), 'Rw': f(Rwz)}


def olc_difuzyon_mms():
    import numpy as np
    from hrma.cfd.gradients import face_midpoints
    from hrma.cfd.grid_axisym import build_grid_from_wall
    m = _mms()
    hata, eksik = [], []
    for n in (10, 20, 40, 80):
        z = np.linspace(0.0, 0.1, 2 * n + 1)
        g = build_grid_from_wall(z, m['Rw'](z, 1.0) * np.ones_like(z), n)
        _, ops = _sa(g)
        zc, rc = g.z_centers, g.r_centers
        mi, mj = face_midpoints(g)
        kenar = dict(i_lo=_c(m['nt'](mi[0, :, 0], mi[0, :, 1])),
                     i_hi=_c(m['nt'](mi[-1, :, 0], mi[-1, :, 1])),
                     j_lo=_c(m['nt'](mj[:, 0, 0], mj[:, 0, 1])),
                     j_hi=np.zeros(g.ni))
        tam = m['Q'](zc, rc)
        eta = rc / m['Rw'](zc, 1.0)
        ic = (eta > 0.2) & (eta < 0.8) & (zc > 0.02) & (zc < 0.08)
        for terim, kova in ((True, hata), (False, eksik)):
            q = ops.diffusive(_c(m['nt'](zc, rc)), _c(m['rho'](zc, rc)),
                              _c(m['mu'](zc, rc)), density_correction=terim,
                              **kenar) / g.volume
            kova.append(float(np.sqrt(np.mean((q - tam)[ic] ** 2)
                                      / np.mean(tam[ic] ** 2))))
    return {'hata': hata, 'mertebe': mertebeler(hata), 'terimsiz': eksik}


def olc_tasinim():
    import numpy as np
    from hrma.cfd.grid_axisym import build_grid_from_wall
    L = 0.05

    def hata(ni, sema, f, ft, isaret=1.0):
        g = build_grid_from_wall(np.linspace(0, L, ni + 1),
                                 np.full(ni + 1, 0.005), 4)
        _, ops = _sa(g)
        mi, mj = ops.face_mass_flux(np.full((ni, 4), 1.2),
                                    np.full((ni, 4), isaret * 100.0),
                                    np.zeros((ni, 4)))
        q = ops.convective(_c(f(g.z_centers)), mi, mj,
                           i_lo=np.full(4, f(0.0)), i_hi=np.full(4, f(L)),
                           scheme=sema) / g.volume
        tam = -isaret * 120.0 * ft(g.z_centers)
        return float(np.sqrt(np.mean((q - tam)[2:-2] ** 2))
                     / np.max(np.abs(tam)))
    s = lambda z: 1e-5 * (2.0 + np.sin(2 * np.pi * z / L))
    st = lambda z: 1e-5 * (2 * np.pi / L) * np.cos(2 * np.pi * z / L)
    k = lambda z: 1e-5 * (1.0 + 2.0 * z / L) ** 2
    kt = lambda z: 4e-5 / L * (1.0 + 2.0 * z / L)
    h = [hata(n, 'upwind1', s, st) for n in (20, 40, 80, 160)]
    m = [hata(n, 'muscl2', s, st) for n in (20, 40, 80, 160)]
    # Yön: basamakta yalnız akışın ardındaki hücre etkilenir
    g = build_grid_from_wall(np.linspace(0, L, 9), np.full(9, 0.005), 4)
    _, ops = _sa(g)
    b = np.zeros((8, 4))
    b[5:] = 1.0
    yon = {}
    for sema in ('upwind1', 'muscl2'):
        for i in (1.0, -1.0):
            q = ops.convective(b, np.full((9, 4), i), np.zeros((8, 5)),
                               scheme=sema)
            yon[f'{sema}/{i}'] = np.flatnonzero(
                np.any(np.abs(q) > 1e-15, axis=1)).tolist()
    return {'upwind_mertebe': mertebeler(h), 'muscl_mertebe': mertebeler(m),
            'muscl_karesel': [hata(20, 'muscl2', k, kt, i) for i in (1., -1.)],
            'upwind_karesel': hata(20, 'upwind1', k, kt), 'yon': yon,
            'oran': h[-1] / m[-1]}


def olc_negatif_enerji():
    """Akışsız kutuda rastgele NEGATİF ν̃: E = Σ½ρν̃²V her adımda azalır,
    μ_t tam sıfırdır, değer kırpılmaz."""
    import numpy as np
    from hrma.cfd.euler_core import prim_to_cons_axisym
    from hrma.cfd.grid_axisym import build_grid_from_wall
    g = build_grid_from_wall(np.linspace(0, 0.02, 9), np.full(9, 0.005), 8)
    op, ops = _sa(g)
    tr = tasinim(ussu=0.0, mu_ref=2.0e-5, T_ref=300.0)[1]
    p = np.full((8, 8), 1.0e5)
    rho = p / (RGAZ * 300.0)
    U = soa(prim_to_cons_axisym(rho, 0 * p, 0 * p, p, 1.4))
    d = op.wall_distance(_c(g.Z), _c(g.R))
    nu = 2.0e-5 / rho
    nt = _c(-nu * np.random.default_rng(8).uniform(0.1, 8.0, p.shape))
    om = np.full_like(p, 2.0e3)
    mf = dict(mass_flux_i=np.zeros((9, 8)), mass_flux_j=np.zeros((8, 9)))
    h = min(0.02 / 8, 0.005 / 8)
    E, mut = [], 0.0
    for _ in range(200):
        E.append(float(np.sum(0.5 * rho * nt ** 2 * g.volume)))
        r, a = ops.residual(U, tr, R=RGAZ, nu_tilde=nt, omega=om,
                            wall_distance=d, **mf)
        mut = max(mut, float(np.max(a['mu_t'])))
        gam = float(np.max(nu + np.abs(nt)))
        dt = 0.1 * h * h / gam
        nt = _c(nt + dt * r / rho / (1.0 + dt * a['jacobian_diag']))
    return {'azaldi': bool(np.all(np.diff(E) < 0.0)), 'oran': E[-1] / E[0],
            'mu_t': mut, 'en_buyuk': float(nt.max()) / float(nu.max())}


def olc_duzgun_ve_kapilar():
    import numpy as np
    g = izgaralar()['boru']
    op, ops = _sa(g)
    k = {a: np.full(n, 4e-5) for a, n in
         (('i_lo', g.nj), ('i_hi', g.nj), ('j_lo', g.ni), ('j_hi', g.ni))}
    s = np.full((g.ni, g.nj), 4e-5)
    dif = ops.diffusive(s, np.full_like(s, 1.2), np.full_like(s, 2e-5), **k)
    _, tr = tasinim()
    U = soa(puruzsuz_durum(g))
    d = op.wall_distance(_c(g.Z), _c(g.R))
    ek = dict(nu_tilde=s, omega=np.ones_like(s), wall_distance=d)

    def tur(**kw):
        q = dict(ek)
        q.update(kw)
        try:
            ops.residual(U, tr, R=RGAZ, **q)
        except Exception as e:
            return type(e).__name__
        return None
    neg = d.copy()
    neg[0, 0] = 0.0
    nan = s.copy()
    nan[1, 1] = np.nan
    return {'duzgun': float(np.max(np.abs(dif))), 'saglam': tur(),
            'red': {'d_sifir': tur(wall_distance=neg), 'nan': tur(nu_tilde=nan),
                    'omega_neg': tur(omega=-np.ones_like(s)),
                    'sema': tur(scheme='kuick'),
                    'tek_aki': tur(mass_flux_i=np.zeros((g.ni + 1, g.nj)))}}


@pytest.mark.parametrize('cfg', YAPILAR)
def test_sa_kalintisi_kahinle_ayni(cfg):
    t = olcum(cfg, __name__, 'olc_kahin_farki')['kahin']
    kotu = {k: {a: x for a, x in v.items() if abs(x) > KAHIN_TOL}
            for k, v in t.items() if max(map(abs, v.values())) > KAHIN_TOL}
    assert not kotu, (len(kotu), dict(list(kotu.items())[:6]))
    print(f'BİLGİ {cfg} SA kalıntısı ⟷ kâhin en büyük bağıl fark: '
          f'{max(max(v.values()) for v in t.values()):.3e} ({len(t)} vaka)')


def test_sa_fast_yapilandirmasi_bandi():
    t = olcum('fast', __name__, 'olc_kahin_farki')['kahin']
    enb = max(max(v.values()) for v in t.values())
    assert enb < FAST_TOL, enb
    print(f'BİLGİ fast SA kalıntısı ⟷ kâhin en büyük bağıl fark: {enb:.3e}')


@pytest.mark.parametrize('cfg', YAPILAR)
def test_sa_hizlandirilmis_yol_ayni_kokte(cfg):
    t = olcum(cfg, __name__, 'olc_kahin_farki')['hizli']
    assert max(t.values()) < HIZLI_TOL, t


@pytest.mark.parametrize('cfg', YAPILAR)
def test_surucu_adimi_kahinle_ayni(cfg):
    t = olcum(cfg, __name__, 'olc_surucu_adimi')
    for ad, f in t.items():
        assert f['akı'] <= KAHIN_TOL and f['delta'] <= KAHIN_TOL, (ad, f)
        assert f['akı_hizli'] < HIZLI_TOL, (ad, f)
        assert f['duvar_sizintisi'] == 0.0, (ad, f)
        assert f['acik_sinir'] < 1e-9, (ad, f)


@pytest.mark.parametrize('cfg', YAPILAR)
def test_satir_ortuk_koku_degistirmez(cfg):
    s = olcum(cfg, __name__, 'olc_satir_ortuk_kok')
    assert s['satir']['oran'] < 1e-8 and s['nokta']['oran'] < 1e-8, s
    assert s['fark'] < 1e-6 and s['satir']['adim'] < s['nokta']['adim'] / 10, s
    assert s['chi_maks'] > 5.0, s       # türbülanslı kök (sıfır çözüm değil)


@pytest.mark.parametrize('cfg', YAPILAR)
def test_turbulansli_boru_surtunmesi(cfg):
    """Ölçütler koşumdan önce yazıldı. f: Prandtl yasasına ±%6 (yasanın deney
    bandı ~%2 + SA'nın düz levha kalibrasyonu). u⁺: Denk. 33'e ±%3; o çözüm
    SABİT gerilme varsayar, boruda gerilme y/R kadar düşer ve pencere
    y/R < 0,03'tür."""
    s = olcum(cfg, __name__, 'olc_turbulansli_boru')
    print(f'BİLGİ {cfg} türbülanslı boru: {s}')
    assert s['sa_artik'] < 1e-8 and s['momentum_artik'] < 1e-8, s
    assert s['tau_w'] < 1e-8, s                      # kuvvet dengesi GR/2
    assert s['y1_arti'] < 1.0 and s['nokta'] >= 15, s
    assert abs(s['f'] / s['f_prandtl'] - 1.0) < 0.06, s
    assert s['u33_sapma'] < 0.03, s


@pytest.mark.parametrize('cfg', YAPILAR)
def test_duvar_yasasi_cozumu_ayrik_operatorde(cfg):
    s = olcum(cfg, __name__, 'olc_duvar_yasasi_boruda')
    assert s['y_arti'][0] < 1.0 and s['y_arti'][1] > 1000.0, s
    assert s['artik'] < 1e-9, s


@pytest.mark.parametrize('cfg', YAPILAR)
def test_difuzyon_uretilmis_cozum_ikinci_mertebe(cfg):
    s = olcum(cfg, __name__, 'olc_difuzyon_mms')
    assert s['mertebe'][-1] > 1.8, s
    # Denk. 9'un ∇ρ terimi atılırsa çözülen denklem başkadır: YAKINSAMAZ.
    assert s['terimsiz'][-1] > 0.9 * s['terimsiz'][-2] > 10 * s['hata'][-1], s


@pytest.mark.parametrize('cfg', YAPILAR)
def test_tasinim_mertebe_ve_yon(cfg):
    s = olcum(cfg, __name__, 'olc_tasinim')
    assert 0.9 < s['upwind_mertebe'][-1] < 1.1, s
    assert s['muscl_mertebe'][-1] > 1.4, s     # minmod ekstremumu kırpar
    assert max(s['muscl_karesel']) < 1e-11 < 1e-3 < s['upwind_karesel'], s
    assert s['yon'] == {'upwind1/1.0': [5], 'upwind1/-1.0': [4],
                        'muscl2/1.0': [5], 'muscl2/-1.0': [4]}, s


@pytest.mark.parametrize('cfg', YAPILAR)
def test_negatif_gecici_enerjisi_azalir(cfg):
    s = olcum(cfg, __name__, 'olc_negatif_enerji')
    assert s['azaldi'] and s['oran'] < 0.9 and s['mu_t'] == 0.0, s


@pytest.mark.parametrize('cfg', YAPILAR)
def test_duzgun_alan_ve_girdi_kapilari(cfg):
    s = olcum(cfg, __name__, 'olc_duzgun_ve_kapilar')
    assert s['duzgun'] == 0.0 and s['saglam'] is None, s
    assert set(s['red'].values()) == {'ValueError'}, s
