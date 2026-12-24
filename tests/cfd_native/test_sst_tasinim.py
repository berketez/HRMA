# -*- coding: utf-8 -*-
"""SST-2003m'in 2B taşınımı (sst_transport.hpp) ve tek bloklu çözücüye bağı.

Ölçütler koşumdan önce yazıldı: native/cfd/tools/sst/KABUL.md (T1–T6, T8, T10).
Kâhin: tests/cfd_native/kahin_sst.py. Ölçümler alt süreçte koşar.
"""

from __future__ import annotations

import pytest

from tests.cfd_native.test_viskoz_ortak import (YAPILAR, islemci, izgaralar,
                                                olcum, puruzsuz_durum, soa,
                                                tasinim)

TOL = 1.0e-12
TERIM = ('residual_k', 'residual_omega', 'convective_k', 'convective_omega',
         'diffusive_k', 'diffusive_omega', 'production_k', 'destruction_k',
         'production_omega', 'destruction_omega', 'cross_omega', 'f1', 'mu_t')


def _vaka(ad='lule', tohum=0):
    """Izgara, durum, k-ω alanı ve ürün yolundaki yüz kütle akısı."""
    import hrma_cfd_native as nat
    import numpy as np
    from hrma.cfd.euler_core import cons_to_prim_axisym
    from tests.cfd_native.kahin_sst import gerilme
    from hrma.cfd.gradients import BoundaryFaceValues, green_gauss_gradient
    g = izgaralar()[ad]
    U = puruzsuz_durum(g, tohum)
    w = cons_to_prim_axisym(U, 1.4)
    py, cc = tasinim()
    R = 287.0
    mu = py.viscosity(w[..., 3] / (w[..., 0] * R))
    v = islemci(g)
    op, sa = nat.sst.SstOperator(v), nat.SaNegOperator(v)
    mfi, mfj = sa.face_mass_flux(*(np.ascontiguousarray(w[..., q]) for q in (0, 1, 2)),
                                 no_slip_wall=True)
    r = np.random.default_rng([20261223, tohum])
    rw = 0.5 * (g.R[:-1, -1] + g.R[1:, -1])
    eta = g.r_centers / rw[:, None]
    d = np.maximum(rw[:, None] - g.r_centers, 1e-9)
    n = lambda: 1.0 + 0.05 * r.uniform(-1.0, 1.0, d.shape)  # noqa: E731
    k = 900.0 * (1.0 - eta ** 6) * (0.2 + eta ** 2) * n()
    om = 4.0e4 * (1.0 + 30.0 * eta ** 8) * n()
    sifir = np.zeros(g.ni)
    guz = green_gauss_gradient(g, w[..., 1], bc=BoundaryFaceValues(j_hi=sifir))
    gur = green_gauss_gradient(g, w[..., 2], bc=BoundaryFaceValues(j_hi=sifir))
    S = gerilme(guz, gur, w[..., 2], g.r_centers)
    c = np.ascontiguousarray
    return dict(g=g, U=U, w=w, mu=mu, cc=cc, R=R, op=op, mfi=mfi, mfj=mfj, k=c(k), om=c(om),
                S=c(S), d=c(d), gk=np.full(g.nj, 55.0), gw=np.full(g.nj, 9.0e3))


def _cekirdek(v, sema='upwind1', giris=True, **ek):
    kw = dict(inlet_k=v['gk'], inlet_omega=v['gw']) if giris else {}
    return v['op'].residual(soa(v['U']), v['cc'], R=v['R'], k=v['k'], omega=v['om'],
                            strain=v['S'], wall_distance=v['d'], mass_flux_i=v['mfi'],
                            mass_flux_j=v['mfj'], scheme=sema, **kw, **ek)


def _kahin(v, sema='upwind1', giris=True, **ek):
    from tests.cfd_native.kahin_sst import kalinti
    kw = dict(giris_k=v['gk'], giris_w=v['gw']) if giris else {}
    return kalinti(v['g'], v['w'][..., 0], v['mu'], v['k'], v['om'], v['S'], v['d'],
                   v['mfi'], v['mfj'], sema=sema, **kw, **ek)


def olc_kahin():
    import numpy as np
    from tests.cfd_native.kahin_sst import norm
    s = {}
    for ad in ('boru', 'koni', 'lule', 'motor'):
        v = _vaka(ad)
        for sema in ('upwind1', 'muscl2'):
            for giris in (True, False):
                a, b = _cekirdek(v, sema, giris), _kahin(v, sema, giris)
                f = {t: float(np.max(np.abs(a[t] - b[t])) / np.max(np.abs(b[t])))
                     for t in TERIM}
                f['norm'] = max(abs(a['norm_k'] / norm(v['g'], b['residual_k'],
                                                       b['destruction_k']) - 1.0),
                                abs(a['norm_omega'] / norm(v['g'], b['residual_omega'],
                                                           b['destruction_omega']) - 1.0))
                s[f'{ad}/{sema}/{"giris" if giris else "acik"}'] = f
    # Duvar μ'sü ve ω'sı çağırandan verilince de aynı.
    v = _vaka('lule')
    mw, ow = v['mu'][:, -1] * 0.7, np.full(v['g'].ni, 3.0e7)
    a = _cekirdek(v, mu_wall=np.ascontiguousarray(mw), wall_omega=ow)
    b = _kahin(v, mu_duvar=mw, omega_duvar=ow)
    s['verilen_duvar'] = {t: float(np.max(np.abs(a[t] - b[t])) / np.max(np.abs(b[t])))
                          for t in TERIM}
    return s


def olc_korunum():
    """Σ V·terim = sınır akıları; sınır toplamı kâhinin yüz akılarından."""
    import numpy as np
    s = {}
    for ad in ('koni', 'lule'):
        v = _vaka(ad, 3)
        for sema in ('upwind1', 'muscl2'):
            a, b = _cekirdek(v, sema), _kahin(v, sema)
            for t, sinir in b['_sinir'].items():
                V = v['g'].volume
                s[f'{ad}/{sema}/{t}'] = abs(float(np.sum(a[t] * V)) - sinir) / float(
                    np.sum(np.abs(a[t] * V)))
    return s


def olc_duzgun():
    """Düz boru, düzgün u, k, ω (duvar ω'sı da ω_∞): taşınım + difüzyon = 0."""
    import hrma_cfd_native as nat
    import numpy as np
    from hrma.cfd.euler_core import prim_to_cons_axisym
    g = izgaralar()['boru']
    b = np.ones((g.ni, g.nj))
    rho, u, k, om = 1.3, 250.0, 40.0, 7.0e3
    U = prim_to_cons_axisym(rho * b, u * b, 0 * b, 2.0e5 * b, 1.4)
    v = islemci(g)
    _, cc = tasinim()
    mfi = np.ascontiguousarray(rho * u * g.face_i[..., 0])
    mfj = np.ascontiguousarray(rho * u * g.face_j[..., 0])
    s = {}
    for sema in ('upwind1', 'muscl2'):
        a = nat.sst.SstOperator(v).residual(
            soa(U), cc, R=287.0, k=k * b, omega=om * b, strain=0 * b,
            wall_distance=np.ascontiguousarray(0.005 - g.r_centers), mass_flux_i=mfi,
            mass_flux_j=mfj, inlet_k=np.full(g.nj, k), inlet_omega=np.full(g.nj, om),
            wall_omega=np.full(g.ni, om), scheme=sema)
        ol = rho * u / 0.05
        s[sema] = dict(ct_k=float(np.abs(a['convective_k']).max() / (ol * k)),
                       ct_w=float(np.abs(a['convective_omega']).max() / (ol * om)),
                       # k duvarda 0'dır: duvar hücresi dışında difüzyon 0
                       df_k=float(np.abs(a['diffusive_k'][:, :-2]).max() / (ol * k)),
                       df_w=float(np.abs(a['diffusive_omega']).max() / (ol * om)),
                       uretim=float(np.abs(a['production_k']).max()
                                    + np.abs(a['production_omega']).max()))
    return s


def olc_pozitif():
    """Satır örtük adım: rastgele alan, Δt 1e-9 … 1e3 s; k ≥ 0, ω > 0."""
    import hrma_cfd_native as nat
    import numpy as np
    en_k, en_w, negatif, en_oran = np.inf, np.inf, 0, np.inf
    v = _vaka('lule', 7)
    rng = np.random.default_rng(11)
    for dt in 10.0 ** np.arange(-9.0, 3.1, 1.0):
        k = v['k'] * 10.0 ** rng.uniform(-6, 2, v['k'].shape)
        w = v['om'] * 10.0 ** rng.uniform(-3, 4, v['k'].shape)
        k[rng.random(k.shape) < 0.05] = 0.0
        for _ in range(4):
            v2 = dict(v, k=k, om=w)
            a = _cekirdek(v2)
            yeni = []
            for ad, art, dia, alan in (('k', 'residual_k', 'diag_k', k),
                                       ('omega', 'residual_omega', 'diag_omega', w)):
                dlt = v['op'].line_implicit_delta(
                    ad, rho=np.ascontiguousarray(v['w'][..., 0]), dt=np.full(k.shape, dt),
                    diag=a[dia], residual=a[art], mass_flux_i=v['mfi'], mass_flux_j=v['mfj'])
                negatif += int((alan + dlt < 0.0).sum())
                teta = nat.sst.OMEGA_STEP_FLOOR if ad == 'omega' else 0.0
                yeni.append(nat.sst.positive_update(alan, dlt, teta))
                en_oran = min(en_oran, float((yeni[-1] / alan).min())) if teta else en_oran
            k, w = yeni
            en_k, en_w = min(en_k, float(k.min())), min(en_w, float(w.min()))
    ayni = nat.sst.positive_update(k, np.zeros_like(k))
    # Çok büyük negatif Δ: yuvarlama işareti çeviremez (sıvı lülede √k NaN olmuştu).
    x = 10.0 ** rng.uniform(-12, 12, k.shape)
    for teta in (0.0, 0.1):
        y = nat.sst.positive_update(x, -x * 10.0 ** rng.uniform(-3, 40, k.shape), teta)
        en_k = min(en_k, float(y.min()))
        en_oran = min(en_oran, float((y / x).min())) if teta else en_oran
    kucuk = nat.sst.positive_update(w, -1e-6 * w) / w - (1.0 - 1e-6)
    return dict(k=en_k, w=en_w, en_oran=en_oran, negatife_dusecek=negatif, sabit=bool(np.array_equal(ayni, k)),
                ikinci_mertebe=float(np.abs(kucuk).max()))


def _iste(f, tur):
    try:
        f()
    except Exception as e:                                    # noqa: BLE001
        return type(e).__name__ if isinstance(e, tur) else f'{type(e).__name__}: {e}'
    return 'KABUL'


def olc_red():
    import numpy as np
    v = _vaka('boru')
    out = {}
    for alan, deger in (('k', -1e-20), ('om', 0.0), ('S', -1.0), ('d', 0.0), ('k', np.nan)):
        x = v[alan].copy()
        x[2, 3] = deger
        out[f'{alan}={deger}'] = _iste(lambda: _cekirdek(dict(v, **{alan: x})), ValueError)
    out['giris_tek'] = _iste(lambda: _cekirdek(v, giris=False, inlet_k=v['gk']), ValueError)
    out['sema'] = _iste(lambda: _cekirdek(v, 'weno'), ValueError)
    out['bicim'] = _iste(lambda: _cekirdek(dict(v, k=v['k'][:-1])), ValueError)
    return out


# --- tek bloklu çözücü ------------------------------------------------------

def _surucu(ni=30, nj=8):
    from tests.cfd_native.test_ortuk_ortak import baslangic, sivi_vaka
    from tests.cfd_native.test_surucu_tekblok import _tasinim, _viskoz_ayar
    import numpy as np
    g, k = sivi_vaka(ni, nj)
    tr = _tasinim(k)
    U0 = np.ascontiguousarray(baslangic(g, k))
    # Giriş türbülansı: %5 yoğunluk (u = giriş ortalama hızı), μ_t/μ = 10.
    u = float(np.mean(U0[0, :, 1] / U0[0, :, 0]))
    kin = 1.5 * (0.05 * u) ** 2
    win = float(np.mean(U0[0, :, 0])) * kin / (10.0 * tr.mu_ref)
    return g, k, tr, U0, _viskoz_ayar(tr, 'sst', sst_k_inf=kin, sst_omega_inf=win)


def olc_surucu_kalinti():
    """AxisymSolver.sst_residual ⟷ kâhin (S, ω_w, μ_w, ṁ çözücünün kendi yolundan)."""
    import hrma_cfd_native as mod
    import numpy as np
    from hrma.cfd.euler_core import cons_to_prim_axisym
    from hrma.cfd.wall_distance import wall_distance_field
    from tests.cfd_native.kahin_sst import duvar_omega, gerilme, kalinti
    from tests.cfd_native.test_surucu_tekblok import _python_kalinti
    from tests.cfd_native.test_ortuk_ortak import karisik_durum
    g, k, tr, _, ayar = _surucu(24, 10)
    U0 = np.ascontiguousarray(karisik_durum(g, k))      # u_r ≠ 0: S_θθ = u_r/r sınanır
    rng = np.random.default_rng(3)
    kk = np.ascontiguousarray(ayar['sst_k_inf'] * rng.uniform(0.5, 2.0, U0.shape[:2]))
    ww = np.ascontiguousarray(ayar['sst_omega_inf'] * rng.uniform(1.0, 30.0, U0.shape[:2]))
    S = mod.solver.AxisymSolver(g, **k, boundary_order=1, viscous=ayar)
    a = S.sst_residual(U0, kk, ww)
    w = cons_to_prim_axisym(U0, k['gamma'])
    rv, ek = _python_kalinti(g, k, U0, tr, mu_t=np.ascontiguousarray(a['mu_t']))
    vg = ek['aux']['velocity_gradients']
    guz, gur = vg['u_z'], vg['u_r']
    s = gerilme(guz, gur, w[..., 2], g.r_centers)
    from hrma.cfd.gradients import BoundaryFaceValues
    from hrma.cfd.sa_neg import face_mass_flux
    z = np.zeros(g.ni)

    def bc(q):
        return dict(i_lo=ek['w_in'][:, q], i_hi=ek['w_out'][:, q])
    mfi, mfj = face_mass_flux(
        g, w[..., 0], w[..., 1], w[..., 2], grad_geom=ek['gg'],
        bc_rho=BoundaryFaceValues(**bc(0)),
        bc_uz=BoundaryFaceValues(**bc(1), j_hi=z),
        bc_ur=BoundaryFaceValues(**bc(2), j_lo=z, j_hi=z))
    d = wall_distance_field(g)
    mu = tr.viscosity(w[..., 3] / (w[..., 0] * k['R']))
    wall = ek['aux']['wall']
    # ω_w = 60ν_w/(β1Δd1²): ν_w = μ(T_w)·R·T_w/p₁, Δd1 = merkez → duvar yüzü, duvara dik.
    n = g.face_j[:, -1] / np.linalg.norm(g.face_j[:, -1], axis=-1)[:, None]
    yuz = 0.5 * np.stack([g.Z[1:, -1] + g.Z[:-1, -1], g.R[1:, -1] + g.R[:-1, -1]], -1)
    d1 = np.sum((yuz - np.stack([g.z_centers[:, -1], g.r_centers[:, -1]], -1)) * n, axis=-1)
    ow = duvar_omega(tr.viscosity(wall.T_wall_K) * k['R'] * wall.T_wall_K / w[:, -1, 3], d1)
    b = kalinti(g, w[..., 0], mu, kk, ww, s, d, mfi, mfj,
                giris_k=np.full(g.nj, ayar['sst_k_inf']),
                giris_w=np.full(g.nj, ayar['sst_omega_inf']),
                mu_duvar=tr.viscosity(wall.T_wall_K), omega_duvar=ow)
    f = {t: float(np.max(np.abs(a[t] - b[t])) / np.max(np.abs(b[t]))) for t in TERIM}
    f['omega_duvar'] = float(np.max(np.abs(a['wall_omega'] / ow - 1.0)))
    f['ortalama_akis'] = float(np.max(np.abs(a['rate'] - rv)) / np.max(np.abs(rv)))
    return f


def olc_cozum():
    import hrma_cfd_native as mod
    import numpy as np
    from tests.cfd_native.test_surucu_tekblok import _viskoz_ayar
    g, k, tr, U0, ayar = _surucu()
    sec = dict(options=dict(max_residual_calls=100000), coupled=dict(sa_cfl=5.0, max_cycles=400))
    out = {}
    for ad, a in (('sst', ayar), ('sa', _viskoz_ayar(tr, 'sa_neg'))):
        d = mod.solver.AxisymSolver(g, **k, viscous=a).solve(U0, **sec)
        o = dict(reason=d['reason'], cevrim=len(d['cycles']), ortalama=d['residual'],
                 mu_t=float(d['mu_t'].max() / tr.mu_ref), debi=d['monitors'][1],
                 tau=float(d['wall_shear_Pa'].max()))
        if ad == 'sst':
            o.update(k_art=d['k_residual'], w_art=d['omega_residual'], k_min=float(d['k'].min()),
                     w_min=float(d['omega'].min()))
            e = mod.solver.AxisymSolver(g, **k, viscous=a).sst_residual(d['U'], d['k'], d['omega'])
            o['yeniden'] = [e['norm_k'], e['norm_omega']]
        else:
            o['sa_art'] = d['sa_residual']
        out[ad] = o
    # Kararlı kökten yeniden başlatınca alan yerinde kalır.
    s = mod.solver.AxisymSolver(g, **k, viscous=ayar)
    a = s.solve(U0, **sec)
    b = s.solve(np.ascontiguousarray(a['U']), k=a['k'], omega=a['omega'], **sec)
    out['yeniden_baslatma'] = dict(
        cevrim=len(b['cycles']), fark=float(np.abs(b['k'] / a['k'] - 1.0).max()))
    return out


def olc_surucu_red():
    import hrma_cfd_native as mod
    import numpy as np
    g, k, tr, U0, ayar = _surucu()
    S = lambda **e: mod.solver.AxisymSolver(g, **k, viscous=dict(ayar, **e))  # noqa: E731
    eksik = dict(ayar)
    eksik.pop('sst_k_inf')
    one = np.ones(U0.shape[:2])
    return {
        'k_inf_yok': _iste(lambda: mod.solver.AxisymSolver(g, **k, viscous=eksik), ValueError),
        'k_inf_sifir': _iste(lambda: S(sst_k_inf=0.0), ValueError),
        'sema': _iste(lambda: S(sst_scheme='x'), ValueError),
        'nu_tilde_ile': _iste(lambda: S().solve(U0, nu_tilde=one), ValueError),
        'tek_alan': _iste(lambda: S().solve(U0, k=one), ValueError),
        'omega_sifir': _iste(lambda: S().solve(U0, k=one, omega=0 * one), ValueError)}


# --- çok bloklu jet ---------------------------------------------------------

def _jet(t, dom, u, mu, k, w, d=None, **ek):
    import numpy as np
    rho = t.P / (t.RGAS * t.T)
    d = d or [np.full((dom.grid(b)['ni'], dom.grid(b)['nj']), 1e6) for b in range(3)]
    return t.vj.ViscousJetSolver(
        dom, ambient=t.mb.Ambient(t.P, t.T, t.RGAS, coflow=u),
        inlet={'state': (rho, u, 0.0, t.P)}, transport=t.transport(mu), R=t.RGAS,
        turbulence='sst', outlet_backflow='far_field', wall_distance=d,
        sst=dict(dict(k_inlet=k, omega_inlet=w, k_ambient=k, omega_ambient=w), **ek)), rho


def olc_jet_duzgun():
    """Düzgün akım: taşınım + difüzyon 0, yalnız sönüm kalır (−β*ωk, −β2ω²)."""
    import numpy as np
    from tests.cfd_native.test_jet_viskoz import _boru_alani, _tabaka
    t = _tabaka()
    dom = _boru_alani(t)
    u, k, w = 700.0, 30.0, 4.0e3
    s, rho = _jet(t, dom, u, 1e-3, k, w)
    s.set_state([t.prim_block(dom, b, rho, u, t.P) for b in range(3)])
    r = s.viscous_rate()
    h = 1.0 / 24
    return dict(k=max(float(np.abs(x + 0.09 * w * k).max()) for x in r['k_rate']) / (k * u / h),
                w=max(float(np.abs(x + 0.0828 * w * w).max()) for x in r['omega_rate']) / (w * u / h),
                f1=max(float(x.max()) for x in r['f1']))


def olc_jet_capraz():
    """Jet + ortam blokları ⟷ tek bloklu işleç (birleşik ağ); arayüz içeride."""
    import hrma_cfd_native as nat
    import numpy as np
    from hrma.cfd.grid_axisym import build_grid_from_wall
    from tests.cfd_native.kahin_sst import kaynak
    from tests.cfd_native.test_jet_viskoz import _boru_alani, _tabaka
    t = _tabaka()
    dom = _boru_alani(t)
    mu = 1.0e-3
    kf = lambda r: 25.0 + 12.0 * np.cos(1.4 * r)                      # noqa: E731
    wf = lambda r: 3.0e3 + 1.1e3 * np.cos(1.1 * r + 0.3)              # noqa: E731
    g0 = [dom.grid(b) for b in range(3)]
    d = [np.ascontiguousarray(2.05 - g['r_centers']) for g in g0]
    s, rho = _jet(t, dom, 100.0, mu, 20.0, 2.0e3, d)
    U = []
    for g in g0:
        x = np.zeros((g['ni'], g['nj'], 4))
        uz = 80.0 * g['r_centers'] ** 2
        x[..., 0], x[..., 1] = rho, rho * uz
        x[..., 3] = t.P / (t.GAMMA - 1) + 0.5 * rho * uz ** 2
        U.append(x)
    c = np.ascontiguousarray
    s.set_state(U, k=[c(kf(g['r_centers'])) for g in g0], omega=[c(wf(g['r_centers'])) for g in g0])
    a = s.viscous_rate()
    G = build_grid_from_wall(np.linspace(0.0, 1.0, 7), np.full(7, 2.0), 48)
    op = nat.sst.SstOperator(islemci(G))
    r = c(G.r_centers)
    V = np.stack([rho + 0 * r, rho * 80 * r ** 2, 0 * r,
                  t.P / (t.GAMMA - 1) + 0.5 * rho * (80 * r ** 2) ** 2])
    b = op.residual(V, t.transport(mu), R=t.RGAS, k=c(kf(r)), omega=c(wf(r)), strain=c(160.0 * r),
                    wall_distance=c(2.05 - r), mass_flux_i=np.zeros((7, 48)),
                    mass_flux_j=np.zeros((6, 49)))
    # Kaynak kâhini: hücre merkezli merkezi farkla ∇k·∇ω.
    m = slice(2, -3)
    out = {}
    for ad in ('k', 'omega'):
        x = np.concatenate([a[ad + '_rate'][1][15], a[ad + '_rate'][2][20]])
        y = b['residual_' + ad][3] / rho
        out[ad] = float(np.abs(x - y)[m].max() / np.abs(y[m]).max())
    x = np.concatenate([a['mu_t'][1][15], a['mu_t'][2][20]])
    q = kaynak(rho + 0 * r, kf(r), wf(r), mu + 0 * r, 160.0 * r, 0 * r, 2.05 - r)
    out['mu_t'] = float(np.abs(x / b['mu_t'][3] - 1.0)[m].max())
    out['mu_t_kahin'] = float(np.abs(x / q['mu_t'][3] - 1.0)[m].max())
    # İki yönlü alan, durgun akış, 0 < F1 < 1: arayüzde taşınan gradyan ve kapanış.
    kf2 = lambda z, r: 25.0 + 9.0 * np.cos(1.4 * r) + 4.0 * np.sin(1.3 * z) * r           # noqa: E731
    wf2 = lambda z, r: 3.0e3 + 8.0e2 * np.cos(1.1 * r + 0.3) - 3.0e2 * np.cos(1.7 * z)    # noqa: E731
    df = lambda r: 0.025 * (1.0 + 0.2 * r)                                                # noqa: E731
    dom = _boru_alani(t, eksen_boyu=2.5)                # Δz borununkiyle aynı: düzgün ağ
    g0 = [dom.grid(j) for j in range(3)]
    s, rho = _jet(t, dom, 0.0, mu, 20.0, 2.0e3, [c(df(g['r_centers'])) for g in g0])
    s.set_state([t.prim_block(dom, j, rho, 0.0, t.P) for j in range(3)],
                k=[c(kf2(g['z_centers'], g['r_centers'])) for g in g0],
                omega=[c(wf2(g['z_centers'], g['r_centers'])) for g in g0])
    a = s.viscous_rate()
    G = build_grid_from_wall(np.linspace(0.0, 2.5, 31), np.full(31, 2.0), 48)
    z, r = c(G.z_centers), c(G.r_centers)
    V = np.stack([rho + 0 * r, 0 * r, 0 * r, t.P / (t.GAMMA - 1) + 0 * r])
    b = nat.sst.SstOperator(islemci(G)).residual(
        V, t.transport(mu), R=t.RGAS, k=c(kf2(z, r)), omega=c(wf2(z, r)), strain=0 * r,
        wall_distance=c(df(r)), mass_flux_i=np.zeros((31, 48)), mass_flux_j=np.zeros((30, 49)))
    for j in (1, 2):
        assert np.abs(g0[j]['z_centers'][:, 0] - z[:, 0]).max() < 1e-9
    for ad in ('k', 'omega'):
        x = np.concatenate([a[ad + '_rate'][1][15], a[ad + '_rate'][2][15]])
        y = b['residual_' + ad][15] / rho
        out[ad + '_iki_yon'] = float(np.abs(x - y)[m].max() / np.abs(y[m]).max())
    f1 = b['f1'][15][20:28]                             # arayüz j = 23|24
    out['f1_ara'] = 0.0 if 0.02 < f1.min() and f1.max() < 0.98 else float('inf')
    return out


def olc_jet_arayuz():
    """Boru | jet arayüzünden geçen taşınım: k z'de ikinci derece, düzgün ağ.

    Yukarı akış yüzü φ + ½(φ − φ_önceki) olduğundan k_rate + β*ωk satır boyunca
    DOĞRUSALDIR; ikinci farkı arayüz satırında da 0 olmalı. Arayüzde k'nın gradyanı
    taşınmazsa jetin ilk satırı yanlış eğimle beslenir ve ikinci fark sıçrar.
    """
    import numpy as np
    from tests.cfd_native.test_jet_viskoz import _boru_alani, _tabaka
    t = _tabaka()
    dom = _boru_alani(t, eksen_boyu=2.5)
    kf = lambda z: 1.0e-6 * (1.0 + 0.3 * (z + 1.1) + 0.2 * (z + 1.1) ** 2)      # noqa: E731
    g = [dom.grid(b) for b in range(3)]
    s, rho = _jet(t, dom, 700.0, 1e-9, 1e-6, 1.0)
    c = np.ascontiguousarray
    s.set_state([t.prim_block(dom, b, rho, 700.0, t.P) for b in range(3)],
                k=[c(kf(x['z_centers'])) for x in g], omega=[np.ones_like(x['z_centers']) for x in g])
    a = s.viscous_rate()['k_rate']
    z = np.concatenate([g[b]['z_centers'][:, 5] for b in (0, 1)])
    x = np.concatenate([a[b][:, 5] for b in (0, 1)]) + 0.09 * kf(z)
    d2 = np.abs(np.diff(x[2:-2], 2)) / np.abs(x).max()
    return dict(ikinci_fark=float(d2.max()), adim=float(np.ptp(np.diff(z))), taban=float(np.abs(x).max()))


def olc_jet_kos():
    """Kesme tabakasında ilerletme: k ≥ 0, ω > 0, sonlu; ν̃ yolu kapalı."""
    import numpy as np
    from tests.cfd_native.test_jet_viskoz import _boru_alani, _tabaka
    t = _tabaka()
    dom = _boru_alani(t, nj=16, eksen_boyu=2.0)
    s, rho = _jet(t, dom, 150.0, 5e-3, 5.0, 500.0, k_inlet=50.0)
    s.set_state([t.prim_block(dom, b, rho, 500.0 if b < 2 else 150.0, t.P) for b in range(3)])
    r = s.advance(t_end=1.0, max_steps=200, cfl=0.6, average_from=0.0)
    k, w = s.k(), s.omega()
    ort = s.mean_sum()
    return dict(adim=r['steps'], neden=r['reason'], k=min(float(x.min()) for x in k),
                k_maks=max(float(x.max()) for x in k), w=min(float(x.min()) for x in w),
                sonlu=all(bool(np.isfinite(x).all()) for x in k + w + s.state()),
                ort_k=float(ort[1][..., 7].max() / r['mean_weight']),
                red=[_iste(lambda: s.set_state(s.state(), nu_tilde=k), ValueError),
                     _iste(lambda: s.set_state(s.state(), k=k), ValueError),
                     _iste(lambda: _jet(t, dom, 1.0, 1e-3, 0.0, 1.0), ValueError),
                     _iste(lambda: _jet(t, dom, 1.0, 1e-3, 1.0, 1.0, fazla=1.0), ValueError)])


# --- mertebe, boru, düz levha -----------------------------------------------

def _arac(ad):
    """tools/sst betiği; araçlar YÜKLÜ yapıyı kullanır (yoksa 'fast'ı ararlar)."""
    import importlib
    import os
    import sys

    import hrma_cfd_native as nat
    from tests.cfd_native import NATIVE
    os.environ['HRMA_NATIVE_SITE'] = os.path.dirname(os.path.abspath(nat.__file__))
    for y in (NATIVE / 'tools' / 'sst', NATIVE / 'tools' / 'dogrulama'):
        if str(y) not in sys.path:
            sys.path.insert(0, str(y))
    return importlib.import_module(ad)


def olc_mms():
    import hrma_cfd_native as nat
    m = _arac('mms_sst')
    ag = ((16, 8), (32, 16), (64, 32))
    if nat.build_info()['build'] != 'debug':
        # Bu ağda giriş iletkenliği örtük değilken sahte zaman ıraksıyordu.
        ag += ((128, 64),)
    out = {}
    for sema in ('muscl2', 'upwind1'):
        d = m.dizi(sema, ag)
        out[sema] = dict(k=d['mertebe_L2_k'], omega=d['mertebe_L2_omega'],
                         artik=[x['artik'] for x in d['aglar']],
                         dal=max(max(x['dal']['mu_t'], x['dal']['uretim'], x['dal']['f1_sapma'])
                                 for x in d['aglar']))
    return out


def olc_boru():
    return {q: v for q, v in _arac('boru').coz(120, 0.4).items() if not isinstance(v, list)}


def olc_levha():
    """Kaba iki ağ (34×32, 68×64); ölçütün kendisi en ince ağda, kanıt dizininde."""
    import hrma_cfd_native as nat
    if nat.build_info()['build'] == 'debug':                 # ASan'da dakikalar
        return None
    m = _arac('levha')
    g, d, a = m.coz('sst', 0, sessiz=True, budget=0.0)
    _, _, b = m.coz('sst', 1, (g, d), sessiz=True, budget=0.0)
    return [dict(reason=x['reason'], cf=x['cf_097'], fark=x['fark_TMR_SST'], residual=x['residual'],
                 turb=x['turbulans_kalintisi'], log=x['log_yasasi_sapmasi']) for x in (a, b)]


# --- ölçütler ----------------------------------------------------------------

@pytest.mark.parametrize('cfg', YAPILAR)
def test_t1_kalinti_kahinle_ayni(cfg):
    d = olcum(cfg, __name__, 'olc_kahin')
    assert max(max(f.values()) for f in d.values()) <= TOL, d


@pytest.mark.parametrize('cfg', YAPILAR)
def test_t1_surucunun_kalintisi_kahinle_ayni(cfg):
    d = olcum(cfg, __name__, 'olc_surucu_kalinti')
    assert max(d.values()) <= TOL, d


@pytest.mark.parametrize('cfg', YAPILAR)
def test_t2_duzgun_akim(cfg):
    for sema, d in olcum(cfg, __name__, 'olc_duzgun').items():
        assert d.pop('uretim') == 0.0, sema
        assert max(d.values()) <= TOL, (sema, d)


@pytest.mark.parametrize('cfg', YAPILAR)
def test_t3_korunum(cfg):
    d = olcum(cfg, __name__, 'olc_korunum')
    assert max(d.values()) <= TOL, d


@pytest.mark.parametrize('cfg', YAPILAR)
def test_t5_guncelleme_pozitif_ve_kok_degismez(cfg):
    d = olcum(cfg, __name__, 'olc_pozitif')
    assert d['negatife_dusecek'] > 50           # ölçüt gerçekten sınandı
    assert d['k'] >= 0.0 and d['w'] > 0.0 and d['sabit'], d
    assert d['ikinci_mertebe'] < 1.1e-12, d
    assert 0.1 * (1.0 - 1e-12) <= d['en_oran'] < 0.2, d     # ω tek adımda en çok 10 kat düşer


@pytest.mark.parametrize('cfg', YAPILAR)
def test_t8_cozum_sa_ile_ayni_duzeye_iner(cfg):
    d = olcum(cfg, __name__, 'olc_cozum')
    s = d['sst']
    assert s['reason'] == 'converged' and d['sa']['reason'] == 'converged', d
    assert s['ortalama'] <= 1e-8 and s['k_art'] <= 1e-8 and s['w_art'] <= 1e-8, s
    assert max(s['yeniden']) <= 2e-8 and s['k_min'] >= 0.0 and s['w_min'] > 0.0, s
    assert s['mu_t'] > 1.0 and s['tau'] > 0.0, s
    assert d['yeniden_baslatma']['cevrim'] <= 5 and d['yeniden_baslatma']['fark'] < 1e-6, d


@pytest.mark.parametrize('cfg', YAPILAR)
def test_tanim_disi_girdi_reddedilir(cfg):
    for ad in ('olc_red', 'olc_surucu_red'):
        d = olcum(cfg, __name__, ad)
        assert set(d.values()) == {'ValueError'}, d


@pytest.mark.parametrize('cfg', YAPILAR)
def test_t4_uretilmis_cozum_mertebesi(cfg):
    d = olcum(cfg, __name__, 'olc_mms')
    for ad in ('k', 'omega'):
        assert min(d['muscl2'][ad]) >= 1.8, d
        assert min(d['upwind1'][ad]) >= 0.8, d
    for x in d.values():
        assert max(x['artik']) < 1e-11 and x['dal'] < 1e-12, d


@pytest.mark.parametrize('cfg', YAPILAR)
def test_t6_boru_log_yasasi(cfg):
    d = olcum(cfg, __name__, 'olc_boru')
    assert d['log_yasasi_sapmasi'] <= 0.05 and max(d['norm_k'], d['norm_omega']) <= 1e-8, d
    assert d['k_min'] >= 0.0 and d['omega_min'] > 0.0, d


def test_t7_duz_levha_kaba_aglar():
    """Kaba ağ hatası biliniyor (%5,8 → %2,9); en ince ağın sayısı kanıtta."""
    a, b = olcum('ref', __name__, 'olc_levha')
    for x in (a, b):
        assert x['reason'] == 'converged' and max(x['turb'] + [x['residual']]) <= 1e-8, x
    assert max(abs(v) for v in a['fark'].values()) <= 0.065, a
    assert max(abs(v) for v in b['fark'].values()) <= 0.032, b
    assert abs(b['cf'] / 0.269085355e-02 - 1) < abs(a['cf'] / 0.269085355e-02 - 1)


@pytest.mark.parametrize('cfg', YAPILAR)
def test_t10_jet_duzgun_akim(cfg):
    d = olcum(cfg, __name__, 'olc_jet_duzgun')
    assert d['f1'] < 1e-12 and max(d['k'], d['w']) <= TOL, d


@pytest.mark.parametrize('cfg', YAPILAR)
def test_t10_jet_tek_blok_isleciyle_ayni(cfg):
    d = olcum(cfg, __name__, 'olc_jet_capraz')
    assert max(d.values()) <= TOL, d


@pytest.mark.parametrize('cfg', YAPILAR)
def test_t10_jet_ilerler_ve_pozitif_kalir(cfg):
    d = olcum(cfg, __name__, 'olc_jet_kos')
    assert d['adim'] == 200 and d['sonlu'] and d['k'] >= 0.0 and d['w'] > 0.0, d
    # Giriş k'sı 50, ortamınki 5: ikisi de aşılıyorsa üretim ve ortalama çalışıyor.
    assert d['k_maks'] > 55.0 and d['ort_k'] > 5.0, d
    assert set(d['red']) == {'ValueError'}, d


@pytest.mark.parametrize('cfg', YAPILAR)
def test_t10_jet_arayuzden_gecen_tasinim(cfg):
    d = olcum(cfg, __name__, 'olc_jet_arayuz')
    assert d['adim'] < 1e-9 and d['taban'] > 1e-5 and d['ikinci_fark'] < 1e-6, d
