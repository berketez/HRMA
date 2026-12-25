# -*- coding: utf-8 -*-
"""V31 VİSKOZ — gerilme tensörü, viskoz kalıntı, duvar akıları, viskoz Δt.

ÖLÇÜTLER (koşumdan önce yazıldı):
  * kâhin: hrma/cfd/viscous.py, alanın en büyük değerine göre KAHIN_TOL;
  * kapalı form: katı-cisim genişleme, doğrusal kayma, doğrusal sıcaklık,
    Poiseuille parabolü (ayrık duvar farkının kapalı düzeltmesi dahil);
  * laminer boru: ayrık kararlı çözüm f·Re → 64 (Hagen–Poiseuille) ve
    Nu → 3,6568 (Graetz; değer testte Kummer işlevinin kökünden HESAPLANIR);
  * üretilmiş çözüm (MMS): sympy ile türetilen ∇·F, çekirdeğin hiçbir
    işlevini çağırmadan; iç bölgede ikinci mertebe.
"""

from __future__ import annotations

import pytest

from tests.cfd_native.test_viskoz_ortak import (CP, FAST_TOL, GAMMA, HIZLI_TOL,
                                                KAHIN_TOL, RGAZ,
                                                YAPILAR, _c, aos, bagil,
                                                duvar_sicakligi, islemci, izgaralar,
                                                mertebeler, olcum,
                                                puruzsuz_durum, sinir_yuzleri,
                                                soa, tasinim)

#: Kapalı formda yuvarlama payı: süpürme ölçütü 1e-12'nin bir mertebe üstü.
KAPALI_TOL = 1.0e-11
F_RE = 64.0


# ---------------------------------------------------------------------------
# Kâhin farkı
# ---------------------------------------------------------------------------

DUVAR = {'tau_wall_Pa': 'tau_wall_Pa', 'traction_z_Pa': 'traction_z_Pa',
         'traction_r_Pa': 'traction_r_Pa', 'q_wall_W_m2': 'q_wall_W_m2',
         'T_wall_K': 'T_wall_K', 'T_cell_K': 'T_cell_K',
         'mu_wall_Pa_s': 'mu_wall_Pa_s', 'k_wall_W_mK': 'k_wall_W_mK'}
TOPLAM = ('wall_heat_W', 'axial_friction_force_on_fluid_N',
          'inlet_energy_flux_W', 'outlet_energy_flux_W',
          'inlet_axial_force_N', 'outlet_axial_force_N')


def olc_kahin_farki():
    import numpy as np
    from hrma.cfd.viscous import (viscous_local_dt_limit, viscous_residual,
                                  viscous_spectral_radius)
    tablo = {}
    for ad, g in izgaralar().items():
        op = islemci(g)
        U = puruzsuz_durum(g)
        w_in, w_out = sinir_yuzleri(U)
        r = np.random.default_rng(7)
        mu_t = 5.0e-3 * r.random((g.ni, g.nj))
        Tw = duvar_sicakligi(g)
        for kip in ('isothermal', 'adiabatic'):
            for turb in (False, True):
                for sinir in (False, True):
                    for ussu in (0.6, 0.0):
                        py_tr, tr = tasinim(ussu)
                        ek = dict(R=RGAZ, wall_thermal=kip,
                                  mu_t=mu_t if turb else None)
                        if kip == 'isothermal':
                            ek['T_wall'] = Tw
                        ref, aux = viscous_residual(
                            g, U, py_tr,
                            T_wall_source=('verification_case'
                                           if kip == 'isothermal' else None),
                            inlet_face_primitives=w_in if sinir else None,
                            outlet_face_primitives=w_out if sinir else None,
                            **ek)
                        yer, d = op.residual(
                            soa(U), tr,
                            inlet_face_primitives=soa(w_in) if sinir else None,
                            outlet_face_primitives=soa(w_out) if sinir else None,
                            **ek)
                        yer = aos(yer)
                        f = {f'R{c}': bagil(yer[..., c], ref[..., c])
                             for c in (1, 2, 3)}
                        f['R0_sifir'] = float(np.max(np.abs(yer[..., 0])))
                        for a, b in DUVAR.items():
                            f[a] = bagil(d[a], getattr(aux['wall'], b))
                        for a in TOPLAM:
                            f[a] = abs(d[a] - aux[a]) / max(abs(aux[a]), 1e-300) \
                                if aux[a] != 0.0 else abs(d[a])
                        f['grad'] = max(
                            bagil(d['grad_uz'], aux['velocity_gradients']['u_z']),
                            bagil(d['grad_ur'], aux['velocity_gradients']['u_r']))
                        oran = aux['declaration']['mu_t_over_mu_max']
                        assert (d['mu_t_over_mu_max'] is None) == (oran is None)
                        if turb:
                            f['mu_t_orani'] = abs(d['mu_t_over_mu_max'] / oran - 1)
                        m = mu_t if turb else None
                        f['lambda'] = bagil(
                            op.spectral_radius(soa(U), tr, R=RGAZ, mu_t=m),
                            viscous_spectral_radius(g, U, py_tr, R=RGAZ, mu_t=m))
                        f['dt'] = bagil(
                            op.local_dt_limit(soa(U), tr, R=RGAZ, mu_t=m),
                            viscous_local_dt_limit(g, U, py_tr, R=RGAZ, mu_t=m))
                        tablo[f'{ad}/{kip}/turb={turb}/bc={sinir}/n={ussu}'] = f
    return tablo


def olc_secenekler():
    """corrected=False ve sabit süpürme sayısı da kâhinle aynı yolu izler."""
    from hrma.cfd.viscous import viscous_residual
    g = izgaralar()['lule']
    op = islemci(g)
    U = puruzsuz_durum(g, tohum=3)
    py_tr, tr = tasinim()
    cikti = {}
    for duz in (True, False):
        for sup in (None, 0, 2):
            ref, _ = viscous_residual(g, U, py_tr, R=RGAZ,
                                      wall_thermal='adiabatic',
                                      corrected=duz, skew_iters=sup)
            yer, _ = op.residual(soa(U), tr, R=RGAZ, wall_thermal='adiabatic',
                                 corrected=duz, skew_iters=sup)
            cikti[f'{duz}/{sup}'] = bagil(aos(yer), ref)
    return cikti


def olc_hizlandirma():
    """Aynı sabit nokta, daha az süpürme (SweepControl::accelerated)."""
    cikti = {}
    _, tr = tasinim()
    for ad, g in izgaralar().items():
        op = islemci(g)
        U = puruzsuz_durum(g, tohum=2)
        w_in, w_out = sinir_yuzleri(U)
        for kip in ('isothermal', 'adiabatic'):
            for sinir in (False, True):
                ek = dict(R=RGAZ, wall_thermal=kip,
                          inlet_face_primitives=soa(w_in) if sinir else None,
                          outlet_face_primitives=soa(w_out) if sinir else None)
                if kip == 'isothermal':
                    ek['T_wall'] = duvar_sicakligi(g)
                a, da = op.residual(soa(U), tr, **ek)
                b, db = op.residual(soa(U), tr, accelerated=True, **ek)
                cikti[f'{ad}/{kip}/{sinir}'] = max(
                    [bagil(b[c], a[c]) for c in (1, 2, 3)]
                    + [bagil(db[k], da[k]) for k in DUVAR])
    return cikti


# ---------------------------------------------------------------------------
# Tensör cebiri
# ---------------------------------------------------------------------------

def olc_tensor():
    import numpy as np
    import hrma_cfd_native as nat
    from hrma.cfd.viscous_tensor import stress_axisym
    r = np.random.default_rng(11)
    iz = fark = 0.0
    for _ in range(2000):
        a = r.uniform(-1e4, 1e4, 5)
        mu = 10.0 ** r.uniform(-6, 0)
        s = nat.stress_axisym(*a, mu)
        olcek = max(abs(x) for x in s[:4])
        iz = max(iz, abs(s[0] + s[1] + s[3]) / olcek)
        ref = stress_axisym(*a, mu)
        fark = max(fark, max(abs(x - y) for x, y in zip(
            s, (ref.tau_zz, ref.tau_rr, ref.tau_zr, ref.tau_theta,
                ref.theta))) / olcek)
    # Saf kayma ∂u_z/∂r = a: yalnız τ_zr = μa.
    kayma = nat.stress_axisym(0.0, 100.0, 0.0, 0.0, 0.0, 2.0)
    # Katı genişleme u_r = c r: Θ = 2c, τ_rr = τ_θθ = (2/3)μc, τ_zz = −(4/3)μc.
    gen = nat.stress_axisym(0.0, 0.0, 0.0, 3.0, 3.0, 1.0)
    return {'iz': iz, 'fark': fark, 'kayma': kayma, 'genisleme': gen}


# ---------------------------------------------------------------------------
# Kapalı formlar (sabit özellikli akışkan)
# ---------------------------------------------------------------------------

MU0 = 1.0e-3
T0 = 300.0


def _sabit(prandtl=0.7):
    return tasinim(ussu=0.0, mu_ref=MU0, T_ref=T0, prandtl=prandtl)[1]


def _durum(uz, ur, T, p=1.0e5):
    import numpy as np
    from hrma.cfd.euler_core import prim_to_cons_axisym
    p = np.full(np.shape(uz), p)
    return soa(prim_to_cons_axisym(p / (RGAZ * T), uz, ur, p, GAMMA))


def _boru(ni, nj, L=0.05, Rw=0.005):
    import numpy as np
    from hrma.cfd.grid_axisym import build_grid_from_wall
    return build_grid_from_wall(np.linspace(0.0, L, ni + 1),
                                np.full(ni + 1, Rw), nj)


def olc_kapali_formlar():
    import numpy as np
    nj, Rw = 12, 0.005
    g = _boru(10, nj, Rw=Rw)
    op, tr = islemci(g), _sabit()
    k = CP * MU0 / 0.7
    rc = g.r_centers
    sifir, T = np.zeros_like(rc), np.full_like(rc, T0)
    iso = dict(R=RGAZ, wall_thermal='isothermal', T_wall=np.full(g.ni, T0))
    ic = (slice(None), slice(0, nj - 2))    # kaymaz duvarın değdiği iki katman
    c = {}
    # durgun düzgün alan
    for kip in (iso, dict(R=RGAZ, wall_thermal='adiabatic')):
        R0, d = op.residual(_durum(sifir, sifir, T), tr, **kip)
        c[f"durgun_{kip['wall_thermal']}"] = float(np.max(np.abs(R0)))
    # u_r = c r → momentum 0 (yüz akısı ile çevresel kaynak sadeleşir),
    # enerji (4/3)μc²
    a = 50.0
    R, _ = op.residual(_durum(sifir, a * rc, T), tr, **iso)
    c['genisleme_momentum'] = float(max(np.max(np.abs(R[1][ic])),
                                        np.max(np.abs(R[2][ic])))
                                    / (MU0 * a / rc.min()))
    e = 4.0 / 3.0 * MU0 * a * a
    c['genisleme_enerji'] = float(np.max(np.abs(R[3][ic] - e))) / e
    # u_z = a r → R_z = μa/r
    a = 1000.0
    R, _ = op.residual(_durum(a * rc, sifir, T), tr, **iso)
    c['kayma'] = float(np.max(np.abs(R[1] * rc / (MU0 * a) - 1.0)[ic]))
    # T = T0 + b r → R_E = kb/r, q_w = −kb
    b = 2000.0
    R, d = op.residual(_durum(sifir, sifir, T0 + b * rc), tr, R=RGAZ,
                       wall_thermal='isothermal',
                       T_wall=np.full(g.ni, T0 + b * Rw))
    c['sicaklik'] = float(np.max(np.abs(R[3] * rc / (k * b) - 1.0)))
    c['q_w'] = float(np.max(np.abs(d['q_wall_W_m2'] / (-k * b) - 1.0)))
    R, d = op.residual(_durum(sifir, sifir, T0 + b * rc), tr, R=RGAZ,
                       wall_thermal='adiabatic')
    c['adyabatik_q'] = float(np.max(np.abs(d['q_wall_W_m2'])))
    # Duvar hücresine yalnız iç yüzden kb(R−h) girer; duvar yüzü SIFIR.
    h = Rw / nj
    e = -k * b * (Rw - h) / ((Rw - 0.5 * h) * h)
    c['adyabatik_enerji'] = float(np.max(np.abs(R[3][:, -1] / e - 1.0)))
    # Düzgün μ_t: k_eff = c_p(μ/Pr + μ_t/Pr_t) içeride; duvar yüzünde μ_t = 0
    # (ν̃_w = 0), yani duvar hücresi kbR − k_eff b(R−h) akı farkını görür.
    mt = 3.0e-3
    ke = CP * (MU0 / 0.7 + mt / 0.9)
    R, d = op.residual(_durum(sifir, sifir, T0 + b * rc), tr, R=RGAZ,
                       wall_thermal='isothermal', mu_t=np.full_like(rc, mt),
                       T_wall=np.full(g.ni, T0 + b * Rw))
    c['turb_ic'] = float(np.max(np.abs(R[3] * rc / (ke * b) - 1.0)[:, :-1]))
    e = (k * b * Rw - ke * b * (Rw - h)) / ((Rw - 0.5 * h) * h)
    c['turb_duvar'] = float(np.max(np.abs(R[3][:, -1] / e - 1.0)))
    c['turb_q_w'] = float(np.max(np.abs(d['q_wall_W_m2'] / (-k * b) - 1.0)))
    # Poiseuille u = U(1 − r²/R²): iç hücrelerde R_z = −4μU/R² TAM; duvar
    # yüzünde tek yanlı fark (0 − u_N)/(h/2) → τ_w = (2μU/R)(1 − 1/(4nj)).
    U = 40.0
    R, d = op.residual(_durum(U * (1.0 - (rc / Rw) ** 2), sifir, T), tr, **iso)
    h = Rw / nj
    ref = -4.0 * MU0 * U / Rw ** 2
    c['poiseuille_ic'] = float(np.max(np.abs(R[1][:, :-1] / ref - 1.0)))
    tau = 2.0 * MU0 * U / Rw * (1.0 - 0.25 / nj)
    c['poiseuille_tau'] = float(np.max(np.abs(d['tau_wall_Pa'] / tau - 1.0)))
    duvar = (-tau * Rw + 2.0 * MU0 * U * (Rw - h) ** 2 / Rw ** 2) \
        / ((Rw - 0.5 * h) * h)
    c['poiseuille_duvar'] = float(np.max(np.abs(R[1][:, -1] / duvar - 1.0)))
    c['poiseuille_radyal'] = float(np.max(np.abs(R[2]))) / abs(ref)
    # Ters akış: τ_w işaret değiştirir (ayrılma ölçütünün dayanağı)
    _, d2 = op.residual(_durum(-U * (1.0 - (rc / Rw) ** 2), sifir, T), tr,
                        **iso)
    c['ters_akis'] = float(np.max(np.abs(d2['tau_wall_Pa']
                                         + d['tau_wall_Pa']))) / tau
    return c


def olc_boru_ozdeger():
    """Laminer boru, taşınım çekirdeği OLMADAN: viskoz kalıntının u_z ve T'ye
    göre matrisi (bir sütun; z'den bağımsız alan) kurulup kararlı problem
    çözülür. f·Re: K u = −G. Nu: K_T θ = −λ ρ c_p u θ (en küçük λ)."""
    import numpy as np
    from scipy.linalg import eig
    from scipy.optimize import brentq
    from scipy.special import hyp1f1
    # Graetz: u = 2(1−x²), θ = e^{−λ²x²/2}·M(1/2 − λ/4; 1; λx²), θ(1) = 0;
    # Nu = λ₁²/2.
    kok = brentq(lambda s: hyp1f1(0.5 - 0.25 * s, 1.0, s), 2.0, 3.5,
                 xtol=1e-14)
    nu_tam = 0.5 * kok ** 2
    Rw = 0.005
    k = CP * MU0 / 0.7
    f_re, nus = [], []
    for nj in (8, 16, 32, 64):
        g = _boru(3, nj, L=0.003, Rw=Rw)
        op, tr = islemci(g), _sabit()
        iso = dict(R=RGAZ, wall_thermal='isothermal', T_wall=np.full(3, T0))
        s, T = np.zeros((3, nj)), np.full((3, nj), T0)
        K, KT = np.zeros((nj, nj)), np.zeros((nj, nj))
        for j in range(nj):
            e = s.copy()
            e[:, j] = 1.0
            K[:, j] = op.residual(_durum(e, s, T), tr, **iso)[0][1][1]
            KT[:, j] = op.residual(_durum(s, s, T + e), tr, **iso)[0][3][1]
        V = g.volume[1]
        u = np.linalg.solve(K, -np.ones(nj))           # G = 1 N/m³
        ub = float(np.sum(u * V) / np.sum(V))
        tau = 0.5 * Rw                                 # G R/2 (denge)
        f_re.append(8.0 * tau * 2.0 * Rw / (MU0 * ub))
        x = g.r_centers[1] / Rw
        w = 2.0 * (1.0 - x ** 2)                       # u/u_b
        lam = eig(-KT, np.diag(w), right=False)
        lam = float(np.min(np.real(lam[np.real(lam) > 0])))
        nus.append(lam * Rw ** 2 / k)                  # λρu_b c_p D²/(4k)
    return {'f_Re': f_re, 'Nu': nus, 'Nu_tam': nu_tam}


# ---------------------------------------------------------------------------
# Üretilmiş çözüm (MMS)
# ---------------------------------------------------------------------------

def _mms():
    """(alanlar, ∇·F) sayısal işlevleri; sympy, çekirdekten bağımsız."""
    import sympy as sp
    z, r = sp.symbols('z r', positive=True)
    L, R0 = sp.Rational(1, 10), sp.Rational(1, 100)
    Rwz = R0 * (1 + sp.Rational(1, 5) * sp.sin(2 * sp.pi * z / L))
    e = r / Rwz
    uz = 50 * (1 - e ** 2) * (1 + sp.Rational(3, 10) * sp.sin(2 * sp.pi * z / L))
    ur = 8 * e * (1 - e ** 2) * sp.cos(2 * sp.pi * z / L)
    T = 1000 * (1 + sp.Rational(3, 20) * sp.cos(sp.pi * e ** 2)
                * sp.cos(2 * sp.pi * z / L))
    mu = sp.Rational(1, 100) * (T / 1000) ** sp.Rational(3, 5)
    k = sp.Float(CP) * mu / sp.Rational(7, 10)
    th = sp.diff(uz, z) + sp.diff(ur, r) + ur / r
    tzz = 2 * mu * sp.diff(uz, z) - sp.Rational(2, 3) * mu * th
    trr = 2 * mu * sp.diff(ur, r) - sp.Rational(2, 3) * mu * th
    ttt = 2 * mu * ur / r - sp.Rational(2, 3) * mu * th
    tzr = mu * (sp.diff(uz, r) + sp.diff(ur, z))
    div = lambda a, b: sp.diff(a, z) + sp.diff(r * b, r) / r
    Rz = div(tzz, tzr)
    Rr = div(tzr, trr) - ttt / r
    Re = div(tzz * uz + tzr * ur + k * sp.diff(T, z),
             tzr * uz + trr * ur + k * sp.diff(T, r))
    f = lambda x: sp.lambdify((z, r), x, 'numpy', cse=True)
    return {'uz': f(uz), 'ur': f(ur), 'T': f(T), 'Rw': f(Rwz),
            'R': [f(Rz), f(Rr), f(Re)], 'tzr': f(tzr), 'tzz': f(tzz),
            'trr': f(trr), 'qz': f(-k * sp.diff(T, z)),
            'qr': f(-k * sp.diff(T, r))}


def olc_mms():
    import numpy as np
    from hrma.cfd.gradients import face_midpoints
    from hrma.cfd.grid_axisym import build_grid_from_wall
    m = _mms()
    tr = tasinim(ussu=0.6, mu_ref=0.01, T_ref=1000.0, prandtl=0.7)[1]
    ic_hata, duvar_hata = [], []
    for n in (10, 20, 40, 80):
        z = np.linspace(0.0, 0.1, 2 * n + 1)
        g = build_grid_from_wall(z, m['Rw'](z, 1.0) * np.ones_like(z), n)
        zc, rc = g.z_centers, g.r_centers
        mi, mj = face_midpoints(g)
        p = 1.0e5

        def yuz(zz, rr):
            T = m['T'](zz, rr)
            return _c(np.stack([p / (RGAZ * T), m['uz'](zz, rr),
                                m['ur'](zz, rr), np.full_like(T, p)]))
        zw, rw = mj[:, -1, 0], mj[:, -1, 1]
        op = islemci(g)
        U = _durum(m['uz'](zc, rc), m['ur'](zc, rc), m['T'](zc, rc), p)
        yer, d = op.residual(
            U, tr, R=RGAZ, wall_thermal='isothermal',
            T_wall=_c(m['T'](zw, m['Rw'](zw, 1.0) * np.ones_like(zw))),
            inlet_face_primitives=yuz(mi[0, :, 0], mi[0, :, 1]),
            outlet_face_primitives=yuz(mi[-1, :, 0], mi[-1, :, 1]))
        eta = rc / m['Rw'](zc, 1.0)
        ic = (eta > 0.2) & (eta < 0.8) & (zc > 0.02) & (zc < 0.08)
        ic_hata.append([
            float(np.sqrt(np.mean((yer[c + 1] - m['R'][c](zc, rc))[ic] ** 2)
                          / np.mean(m['R'][c](zc, rc)[ic] ** 2)))
            for c in range(3)])
        w = op.wall_geometry()
        nz, nr = w['n_z'], w['n_r']
        rt = m['Rw'](zw, 1.0) * np.ones_like(zw)
        fz = m['tzz'](zw, rt) * nz + m['tzr'](zw, rt) * nr
        fr = m['tzr'](zw, rt) * nz + m['trr'](zw, rt) * nr
        tau = -(fz * nr - fr * nz)
        q = m['qz'](zw, rt) * nz + m['qr'](zw, rt) * nr
        s = (zw > 0.02) & (zw < 0.08)
        duvar_hata.append([
            float(np.sqrt(np.mean((d[a] - b)[s] ** 2) / np.mean(b[s] ** 2)))
            for a, b in (('tau_wall_Pa', tau), ('q_wall_W_m2', q))])
    return {'ic': ic_hata, 'duvar': duvar_hata,
            'ic_mertebe': [mertebeler([h[c] for h in ic_hata])
                           for c in range(3)],
            'duvar_mertebe': [mertebeler([h[c] for h in duvar_hata])
                              for c in range(2)]}


def olc_butce():
    """Σ_hücre R·V teleskoplar: yalnız sınır akıları (ve çevresel kaynak)."""
    import numpy as np
    cikti = {}
    for ad, g in izgaralar().items():
        op = islemci(g)
        U = puruzsuz_durum(g, tohum=5)
        w_in, w_out = sinir_yuzleri(U)
        _, tr = tasinim()
        # Adyabatik kipte wall_heat_W = 0: eğik duvarda artık ısı akısı
        # kalırsa bütçe açılır (dik duvarda kendiliğinden sıfırdır).
        for kip in ('isothermal', 'adiabatic'):
            yer, d = op.residual(
                soa(U), tr, R=RGAZ, wall_thermal=kip,
                T_wall=duvar_sicakligi(g) if kip == 'isothermal' else None,
                inlet_face_primitives=soa(w_in),
                outlet_face_primitives=soa(w_out))
            for c, a, duvar in ((3, 'energy_flux_W', -d['wall_heat_W']),
                                (1, 'axial_force_N',
                                 d['axial_friction_force_on_fluid_N'])):
                toplam = float(np.sum(yer[c] * g.volume))
                sinir = d['outlet_' + a] - d['inlet_' + a] + duvar
                olcek = float(np.sum(np.abs(yer[c] * g.volume)))
                cikti[f'{ad}/{kip}/{a}'] = abs(toplam - sinir) / olcek
    return cikti


def olc_yuz_sicakligi():
    """Hücreler fiziksel, doğrusal yüz kurulumu T < 0: adlı istisna (kâhin bu
    durumda NaN döndürür — SOZLESME.md gereği bilinçli ayrılma)."""
    import numpy as np
    import hrma_cfd_native as nat
    from hrma.cfd.viscous import viscous_residual
    g = izgaralar()['kumeli']
    py_tr, tr = tasinim()
    s = np.zeros((g.ni, g.nj))
    T = np.full_like(s, 3000.0)
    T[:, -1] = 30.0
    U = aos(_durum(s, s, T))
    Tw = np.full(g.ni, 30.0)
    ref, _ = viscous_residual(g, U, py_tr, R=RGAZ, wall_thermal='isothermal',
                              T_wall=Tw, T_wall_source='verification_case')
    try:
        islemci(g).residual(soa(U), tr, R=RGAZ, wall_thermal='isothermal',
                            T_wall=Tw)
        ileti = ''
    except nat.ViscousNonphysicalStateError as e:
        ileti = str(e)
    return {'kahin_nan': bool(np.all(np.isnan(ref[..., 1:]))), 'ileti': ileti}


# ---------------------------------------------------------------------------
# Düğümler
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('cfg', YAPILAR)
def test_kalinti_ve_duvar_kahinle_ayni(cfg):
    t = olcum(cfg, __name__, 'olc_kahin_farki')
    kotu = {k: {a: x for a, x in v.items() if x > KAHIN_TOL}
            for k, v in t.items() if max(v.values()) > KAHIN_TOL}
    assert not kotu, (len(kotu), dict(list(kotu.items())[:6]))
    print(f'BİLGİ {cfg} viskoz ⟷ kâhin en büyük bağıl fark: '
          f'{max(max(v.values()) for v in t.values()):.3e} ({len(t)} vaka)')


def test_fast_yapilandirmasi_bandi():
    t = olcum('fast', __name__, 'olc_kahin_farki')
    enb = max(max(v.values()) for v in t.values())
    assert enb < FAST_TOL, enb
    print(f'BİLGİ fast viskoz ⟷ kâhin en büyük bağıl fark: {enb:.3e}')


@pytest.mark.parametrize('cfg', YAPILAR)
def test_secenek_yollari_kahinle_ayni(cfg):
    t = olcum(cfg, __name__, 'olc_secenekler')
    assert max(t.values()) <= KAHIN_TOL, t


@pytest.mark.parametrize('cfg', YAPILAR)
def test_hizlandirilmis_yol_ayni_kokte(cfg):
    t = olcum(cfg, __name__, 'olc_hizlandirma')
    assert max(t.values()) < HIZLI_TOL, t


@pytest.mark.parametrize('cfg', YAPILAR)
def test_gerilme_tensoru(cfg):
    s = olcum(cfg, __name__, 'olc_tensor')
    assert s['iz'] < 1e-14 and s['fark'] < 1e-15, s
    assert s['kayma'] == [0.0, 0.0, 200.0, 0.0, 0.0]
    for x, y in zip(s['genisleme'], (-4.0, 2.0, 0.0, 2.0, 6.0)):
        assert abs(x - y) < 1e-14, s


@pytest.mark.parametrize('cfg', YAPILAR)
def test_kapali_formlar(cfg):
    s = olcum(cfg, __name__, 'olc_kapali_formlar')
    assert s.pop('durgun_isothermal') == 0.0
    assert s.pop('durgun_adiabatic') == 0.0
    assert s.pop('adyabatik_q') == 0.0
    assert max(s.values()) < KAPALI_TOL, s


@pytest.mark.parametrize('cfg', YAPILAR)
def test_laminer_boru_f_Re_ve_Nu(cfg):
    s = olcum(cfg, __name__, 'olc_boru_ozdeger')
    assert abs(s['Nu_tam'] - 3.6568) < 5e-5, s     # Shah & London 1978 değeri
    for dizi, tam in ((s['f_Re'], F_RE), (s['Nu'], s['Nu_tam'])):
        hata = [abs(x / tam - 1.0) for x in dizi]
        assert mertebeler(hata)[-1] > 1.8, s
        assert hata[-1] < 1e-3, s
    print(f"BİLGİ {cfg} f·Re {s['f_Re']} (64), Nu {s['Nu']} "
          f"({s['Nu_tam']:.6f})")


@pytest.mark.parametrize('cfg', YAPILAR)
def test_uretilmis_cozum_mertebesi(cfg):
    s = olcum(cfg, __name__, 'olc_mms')
    for m in s['ic_mertebe']:
        assert m[-1] > 1.8, s
    # Duvar akısı tek yanlı kompakt farktır: en az birinci mertebe.
    for m in s['duvar_mertebe']:
        assert m[-1] > 0.9, s
    print(f"BİLGİ {cfg} MMS mertebe iç {s['ic_mertebe']} duvar "
          f"{s['duvar_mertebe']}")


@pytest.mark.parametrize('cfg', YAPILAR)
def test_korunum_butcesi_teleskoplar(cfg):
    t = olcum(cfg, __name__, 'olc_butce')
    assert max(t.values()) < 1e-12, t


@pytest.mark.parametrize('cfg', YAPILAR)
def test_negatif_yuz_sicakligi_adli_istisna(cfg):
    s = olcum(cfg, __name__, 'olc_yuz_sicakligi')
    assert s['kahin_nan'], s
    assert 'yüzünde T ≤ 0' in s['ileti'], s
