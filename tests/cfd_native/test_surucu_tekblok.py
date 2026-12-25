# -*- coding: utf-8 -*-
"""v3.1 CFD · SÜRÜCÜ — tek blok kararlı lüle çözücüsü (``solver.AxisymSolver``).

ÖLÇÜTLER (görev kartı ve SOZLESME.md; kod koşmadan önce):
  * bileşik kalıntı (Euler [+ viskoz [+ μ_t]]) ⟷ Python kompozisyonu ≤ 1e-12
  * sıvı lüle 60×12 ve 120×24: kalıntı 1e-10'da Python ``solve_steady_axisym``
    ile alan farkı ≤ 1e-8 (değişken başına maks|ΔU|/maks|U|)
  * dönen alan PYTHON kalıntısıyla yeniden ölçülünce de hedefin altında
    (viskoz ve SA-neg için kök ölçütü budur; açık Python koşusu dakikalar sürer)
  * kesilen ve başarısız koşu adıyla biter, dönen alan fizikseldir

Ölçümler alt süreçte koşar (``test_ortuk_ortak.olcum``): ref ve debug.
"""

from __future__ import annotations

import pytest

from tests.cfd_native.test_ortuk_ortak import (YAPILAR, alan_farki, baslangic,
                                               hata_adi, karisik_durum, olcum,
                                               sivi_vaka, soa)

DERIN = dict(tol_residual=1e-10, settle_tol=1e-10, max_steps=1000)


def _tasinim(k):
    from hrma.cfd.gas_transport import resolve_gas_transport
    return resolve_gas_transport(gamma=k['gamma'], T_ref=k['T0'],
                                 molecular_weight=8314.462618 / k['R'])


def _viskoz_ayar(tr, turbulence='none', **ek):
    from hrma.cfd import steady as st
    return dict(T_ref=tr.T_ref, mu_ref=tr.mu_ref, cp=tr.cp, prandtl=tr.prandtl,
                prandtl_turbulent=tr.prandtl_turbulent,
                viscosity_exponent=tr.viscosity_exponent,
                wall_thermal='adiabatic', c_visc=st.DEFAULT_C_VISC,
                turbulence=turbulence, **ek)


def _python_kalinti(g, k, U, tr=None, mu_t=None, Pb=None):
    """steady.py'nin kalıntı kompozisyonu (aynı sınır yüzü verisiyle), sınır
    mertebesi 1. Mertebe 2'nin kâhin kıyası ``test_c1_sinir``dedir; sürücünün
    3.1.0'daki varsayılanı 2'dir (``test_varsayilan_sinir_mertebesi``)."""
    from hrma.cfd import euler_core as ec
    from hrma.cfd import steady as st
    from hrma.cfd.gradients import precompute_gradient_geometry
    from hrma.cfd.viscous import viscous_residual
    gm, R = k['gamma'], k['R']
    geom = ec.precompute_geometry(g)
    r, _ = ec.residual_axisym(U, g, gm, R, k['P0'], k['T0'], Pb=Pb, geom=geom,
                              wall_bc='slip' if tr is None else 'noslip')
    if tr is None:
        return r, None
    gg = precompute_gradient_geometry(g)
    w = ec.cons_to_prim_axisym(U, gm)
    w_in = ec.inlet_state_from_stagnation(w[0], gm, R, k['P0'], k['T0'])
    w_out = ec._outlet_state(w[-1], geom['n_out_hat'], gm, Pb)
    opt = st.ViscousOptions(transport=tr, wall_thermal='adiabatic')
    rv, aux = viscous_residual(g, U, tr, R=R, geom=geom, grad_geom=gg, mu_t=mu_t,
                               inlet_face_primitives=w_in,
                               outlet_face_primitives=w_out,
                               **opt.residual_kwargs())
    return r + rv, dict(aux=aux, geom=geom, gg=gg, w_in=w_in, w_out=w_out)


def _norm(g, k, r_rho):
    import numpy as np
    olcek = (k['P0'] / (k['R'] * k['T0']) * np.sqrt(k['gamma'] * k['R'] * k['T0'])
             / float(g.Z[-1, 0] - g.Z[0, 0]))
    return float(np.sqrt(np.sum(r_rho ** 2 * g.volume) / np.sum(g.volume)) / olcek)


def _sa_durumu(g, k, U, tr, nu, nu_inf=None):
    """steady._sa_initial_state + verilen ν̃ ve ondan μ_t. ``nu_inf``: koşunun
    başlangıç alanından ölçülmüş ν̃_∞ (Python sürücüsü de oradan ölçer)."""
    import numpy as np

    from hrma.cfd import euler_core as ec
    from hrma.cfd import steady as st
    from hrma.cfd.sa_neg import turbulent_viscosity
    opt = st.ViscousOptions(transport=tr, wall_thermal='adiabatic',
                            turbulence='sa_neg', sa_nu_tilde_inf=nu_inf)
    sa = st._sa_initial_state(g, U, k['gamma'], k['R'], opt)
    w = ec.cons_to_prim_axisym(U, k['gamma'])
    sa['nu_tilde'] = np.array(nu)
    sa['mu_t'] = turbulent_viscosity(
        w[..., 0], sa['nu_tilde'], tr.viscosity(w[..., 3] / (w[..., 0] * k['R'])))
    sa['res_scale'] = _norm(g, k, np.ones_like(g.volume)) ** -1 * sa['nu_tilde_inf']
    return sa, opt


def _sa_normu(g, k, U, tr, sa, opt, ek):
    """Python SA adımı (``_sa_update``) aynı durumda; döndürdüğü kalıntı normu."""
    import numpy as np

    from hrma.cfd import steady as st
    dt = np.full(g.volume.shape, 1e-9)
    assert st._sa_update(sa, U, dt, ek['aux']['velocity_gradients'], g, ek['geom'],
                         ek['gg'], k['gamma'], k['R'], opt, ek['w_in'],
                         ek['w_out'])
    return sa['residual_norm']


def _fark(a, b):
    import numpy as np
    return max(float(np.max(np.abs(a[..., q] - b[..., q]))
                     / np.max(np.abs(b[..., q]))) for q in range(4))


# --- alt süreç ölçümleri ----------------------------------------------------

def olc_kalinti():
    import hrma_cfd_native as mod
    import numpy as np
    S = mod.solver.AxisymSolver
    g, k = sivi_vaka(24, 8)
    tr = _tasinim(k)
    U = np.ascontiguousarray(karisik_durum(g, k))
    s = {'euler': _fark(S(g, **k, boundary_order=1).residual(U)[0], _python_kalinti(g, k, U)[0])}
    pb = 0.4 * k['P0']
    s['euler_pb'] = _fark(S(g, **k, boundary_order=1, Pb=pb).residual(U)[0],
                          _python_kalinti(g, k, U, Pb=pb)[0])
    lam = S(g, **k, boundary_order=1, viscous=_viskoz_ayar(tr))
    s['viskoz'] = _fark(lam.residual(U)[0], _python_kalinti(g, k, U, tr)[0])
    lam_pb = S(g, **k, boundary_order=1, Pb=pb, viscous=_viskoz_ayar(tr))
    s['viskoz_pb'] = _fark(lam_pb.residual(U)[0],
                           _python_kalinti(g, k, U, tr, Pb=pb)[0])
    # SA: rastgele ν̃ (pozitif), μ_t'li kalıntı ve SA kalıntı normu.
    bozuk = 1.0 + 40.0 * np.random.default_rng(5).uniform(size=g.volume.shape)
    sa, opt = _sa_durumu(g, k, U, tr, np.ones_like(bozuk))
    nu = np.ascontiguousarray(sa['nu_tilde_inf'] * bozuk)
    sa, opt = _sa_durumu(g, k, U, tr, nu)
    tur = S(g, **k, boundary_order=1, viscous=_viskoz_ayar(tr, 'sa_neg'))
    bek, ek = _python_kalinti(g, k, U, tr, mu_t=sa['mu_t'])
    s['mu_t_maks'] = float(sa['mu_t'].max())
    s['turbulans'] = _fark(tur.residual(U, nu_tilde=nu)[0], bek)
    n = _sa_normu(g, k, U, tr, sa, opt, ek)
    s['sa_norm'] = abs(tur.sa_residual(U, nu_tilde=nu)[1] / n - 1.0)
    return s


def _sivi_kos(ni, nj, yontemler):
    import hrma_cfd_native as mod
    import numpy as np

    from hrma.cfd import euler_core as ec
    from hrma.cfd import steady as st
    g, k = sivi_vaka(ni, nj)
    p = st.solve_steady_axisym(g, k['P0'], k['T0'], k['gamma'], k['R'],
                               tol_res=1e-10, settle_tol=1e-10,
                               boundary_order=1)      # Python bileşimi de mertebe 1
    f = p['fields']
    Up = ec.prim_to_cons_axisym(f['rho_kg_m3'], f['u_z_m_s'], f['u_r_m_s'],
                                f['pressure_Pa'], k['gamma'])
    s = {'python': [bool(p['converged']), int(p['iterations']),
                    float(p['runtime_s'])]}
    c = mod.solver.AxisymSolver(g, **k, boundary_order=1)
    U0 = np.ascontiguousarray(baslangic(g, k))
    for y in yontemler:
        d = c.solve(U0, options=dict(DERIN, method=y))
        r, _ = _python_kalinti(g, k, d['U'])
        s[y] = {'neden': d['reason'], 'cagri': d['residual_calls'],
                'sure': d['runtime_s'], 'kalinti': d['residual'],
                'kalinti_kahin': _norm(g, k, r[..., 0]),
                'alan': alan_farki(soa(d['U']), soa(Up))}
    return s


def olc_sivi_60():
    return _sivi_kos(60, 12, ('newton_krylov', 'two_way_line'))


def olc_sivi_120():
    return _sivi_kos(120, 24, ('newton_krylov',))


def olc_viskoz_cozum():
    import hrma_cfd_native as mod
    import numpy as np
    g, k = sivi_vaka(30, 8)
    tr = _tasinim(k)
    U0 = np.ascontiguousarray(baslangic(g, k))
    d = mod.solver.AxisymSolver(g, **k, boundary_order=1, viscous=_viskoz_ayar(tr)).solve(
        U0, options=DERIN)
    r, _ = _python_kalinti(g, k, d['U'], tr)
    s = {'laminer': [d['reason'], _norm(g, k, r[..., 0]), d['residual_calls'],
                     float(np.min(d['wall_shear_Pa']))]}
    t = mod.solver.AxisymSolver(g, **k, boundary_order=1, viscous=_viskoz_ayar(tr, 'sa_neg')).solve(
        U0, options=dict(max_residual_calls=100000),
        coupled=dict(sa_cfl=5.0, max_cycles=400))
    sa, opt = _sa_durumu(g, k, t['U'], tr, t['nu_tilde'],
                         nu_inf=t['nu_tilde_inf'])
    r, ek = _python_kalinti(g, k, t['U'], tr, mu_t=sa['mu_t'])
    s['sa'] = [t['reason'], _norm(g, k, r[..., 0]),
               _sa_normu(g, k, t['U'], tr, sa, opt, ek), t['residual_calls'],
               t['sa_residual'], float(t['mu_t'].max() / tr.mu_ref),
               float(t['nu_tilde'].min())]
    return s


def olc_denetim():
    import threading
    import time

    import hrma_cfd_native as mod
    import numpy as np
    S = mod.solver.AxisymSolver
    g, k = sivi_vaka(60, 12)
    U0 = np.ascontiguousarray(baslangic(g, k))
    once = U0.copy()
    c = S(g, **k)
    s = {}

    def fiziksel(U):
        ke = 0.5 * (U[..., 1] ** 2 + U[..., 2] ** 2) / U[..., 0]
        return bool(np.isfinite(U).all() and (U[..., 0] > 0).all()
                    and (U[..., 3] > ke).all())

    gorulen = []

    def iptal(d):
        gorulen.append(dict(d))
        return len(gorulen) < 40
    d = c.solve(U0, progress=iptal, progress_interval_s=0.0)
    s['iptal'] = [d['reason'], d['converged'], fiziksel(d['U']), len(gorulen),
                  not np.array_equal(d['U'], U0)]
    s['ilerleme'] = [gorulen[-1]['evaluations'] > gorulen[0]['evaluations'],
                     gorulen[-1]['residual'] > 0.0]
    d = c.solve(U0, time_budget_s=1e-9)
    s['butce'] = [d['reason'], d['converged'], bool(np.array_equal(d['U'], U0))]
    s['none_devam'] = c.solve(U0, progress=lambda q: None,
                              progress_interval_s=0.0)['reason']
    s['istisna'] = hata_adi(c.solve, U0, progress=lambda q: 1 / 0,
                            progress_interval_s=0.0)
    a, b = c.solve(U0), S(g, **k).solve(U0)
    s['belirlenimci'] = bool(np.array_equal(a['U'], b['U']))
    s['sonra_yakinsak'] = a['reason']            # iptal nesneyi bozmaz
    s['girdi_ayni'] = bool(np.array_equal(U0, once))
    # GIL: çözüm sürerken başka Python iş parçacığı ilerler; aynı nesnenin
    # ikinci çağrısı reddedilir.
    sayac, ret, dur = [0], [], [False]

    def say():
        while not dur[0]:
            sayac[0] += 1
            if not ret and sayac[0] > 5:
                h = hata_adi(c.residual, U0)
                if h[0] == 'RuntimeError':
                    ret.append(h[0])
            time.sleep(0)
    t = threading.Thread(target=say)
    t.start()
    c.solve(U0, options=dict(DERIN, tol_residual=1e-13, max_steps=150))
    dur[0] = True
    t.join()
    s['gil'] = [sayac[0] > 5, ret]
    kotu = U0.copy()
    kotu[4, 2, 3] = -1.0
    d = c.solve(kotu)
    s['kotu'] = [d['reason'], bool(np.array_equal(d['U'], kotu))]
    s['kotu_kalinti'] = hata_adi(c.residual, kotu)
    tr = _viskoz_ayar(_tasinim(k))
    # Hücreler fiziksel ama viskoz yüz sıcaklığı değil (T'de hücreden hücreye
    # e^±4 sıçrama): neden ve yer döner, alan değişmez.
    from hrma.cfd import euler_core as ec
    w = ec.cons_to_prim_axisym(U0, k['gamma'])
    w[..., 0] *= np.exp(np.random.default_rng(2).uniform(-4, 4, w.shape[:2]))
    V = np.ascontiguousarray(
        ec.prim_to_cons_axisym(*(w[..., q] for q in range(4)), k['gamma']))
    d = S(g, **k, boundary_order=1, viscous=tr).solve(V)
    s['yuz'] = [d['reason'], d['last_rejection'], bool(np.array_equal(d['U'], V))]
    eksik = {q: v for q, v in tr.items() if q != 'c_visc'}
    s['ret'] = {
        'sekil': hata_adi(c.solve, U0[:-1].copy()),
        'tur': hata_adi(c.solve, U0.astype(np.float32)),
        'secenek': hata_adi(c.solve, U0, options=dict(yok=1)),
        'aralik': hata_adi(c.solve, U0, options=dict(forcing_max=2.0)),
        'gamma': hata_adi(S, g, **dict(k, gamma=1.0)),
        'viskoz_eksik': hata_adi(S, g, **k, viscous=eksik),
        'viskoz_fazla': hata_adi(S, g, **k, viscous=dict(tr, yok=1)),
        'cp': hata_adi(S, g, **k, viscous=dict(tr, cp=1.1 * tr['cp'])),
        'T_duvar': hata_adi(S, g, **k,
                            viscous=dict(tr, wall_thermal='isothermal')),
        'bant': hata_adi(S, g, **k, shock_band_flux='yok')}
    return s


# --- düğümler ---------------------------------------------------------------

@pytest.mark.parametrize('cfg', YAPILAR)
def test_bilesik_kalinti_python_kompozisyonuyla_ayni(cfg):
    s = olcum(cfg, 'test_surucu_tekblok', 'olc_kalinti')
    assert s['mu_t_maks'] > 0.0, 'μ_t sıfır: türbülans vakası boş'
    for ad in ('euler', 'euler_pb', 'viskoz', 'viskoz_pb', 'turbulans', 'sa_norm'):
        assert s[ad] <= 1e-12, (ad, s)


def olc_varsayilan():
    import hrma_cfd_native as mod
    import numpy as np

    from hrma.cfd import steady as st
    g, k = sivi_vaka(24, 8)
    U = np.ascontiguousarray(karisik_durum(g, k))
    r = [mod.solver.AxisymSolver(g, **k, **a).residual(U)[0]
         for a in ({}, dict(boundary_order=1), dict(boundary_order=2))]
    return dict(python=int(st.DEFAULT_BOUNDARY_ORDER),
                ayni={1: bool(np.array_equal(r[0], r[1])),
                      2: bool(np.array_equal(r[0], r[2]))})


def test_varsayilan_sinir_mertebesi():
    """SAYI 10: C++ sürücüsü ile Python koşucusunun varsayılanı aynı (2)."""
    s = olcum('ref', 'test_surucu_tekblok', 'olc_varsayilan')
    ayni = {int(q): v for q, v in s['ayni'].items()}
    assert s['python'] == 2 and ayni == {1: False, 2: True}, s


@pytest.mark.parametrize('cfg', YAPILAR)
def test_sivi_lule_60x12_ayni_kok(cfg):
    s = olcum(cfg, 'test_surucu_tekblok', 'olc_sivi_60')
    assert s['python'][0], s
    for y in ('newton_krylov', 'two_way_line'):
        assert s[y]['neden'] == 'converged', s
        assert s[y]['kalinti'] < 1e-10 and s[y]['alan'] <= 1e-8, s
        assert s[y]['kalinti'] == pytest.approx(s[y]['kalinti_kahin'], rel=1e-6)
    print('BİLGİ 60×12:', s)


def test_sivi_lule_120x24_ayni_kok():
    s = olcum('ref', 'test_surucu_tekblok', 'olc_sivi_120')
    n = s['newton_krylov']
    assert s['python'][0] and n['neden'] == 'converged', s
    assert n['kalinti'] < 1e-10 and n['alan'] <= 1e-8, s
    print('BİLGİ 120×24:', s)


@pytest.mark.parametrize('cfg', YAPILAR)
def test_viskoz_ve_sa_koku_python_kalintisiyla_dogrulanir(cfg):
    s = olcum(cfg, 'test_surucu_tekblok', 'olc_viskoz_cozum')
    neden, kahin, _, tau = s['laminer']
    assert neden == 'converged' and kahin < 1e-9 and tau > 0.0, s
    neden, ortalama, sa, _, bildirilen, mu_orani, _ = s['sa']
    assert neden == 'converged' and ortalama < 1e-8 and sa < 1e-8, s
    assert sa == pytest.approx(bildirilen, rel=1e-6), s
    assert mu_orani > 1.0, s                 # türbülans gerçekten açık


@pytest.fixture(scope='module', params=YAPILAR)
def denetim(request):
    return olcum(request.param, 'test_surucu_tekblok', 'olc_denetim')


def test_kesme_adiyla_biter_ve_alan_fizikseldir(denetim):
    neden, yakinsadi, fiziksel, cagri, ilerledi = denetim['iptal']
    assert neden == 'cancelled' and not yakinsadi and fiziksel and ilerledi
    assert cagri == 40                      # iptalden sonra çağrılmaz
    assert denetim['ilerleme'] == [True, True]
    assert denetim['butce'] == ['time_budget', False, True]
    assert denetim['none_devam'] == 'converged'
    assert denetim['istisna'][0] == 'ZeroDivisionError'


def test_nesne_yeniden_kullanilir_girdi_degismez(denetim):
    assert denetim['belirlenimci'] and denetim['girdi_ayni']
    assert denetim['sonra_yakinsak'] == 'converged'


def test_gil_birakilir_ayni_nesne_kilitlidir(denetim):
    assert denetim['gil'] == [True, ['RuntimeError']]


def test_fail_closed(denetim):
    assert denetim['kotu'] == ['nonphysical_initial_state', True]
    neden, ileti, ayni = denetim['yuz']
    assert ayni and neden == 'residual_nonfinite' and 'T ≤ 0' in ileti and 'i=' in ileti
    ad, ileti = denetim['kotu_kalinti']
    assert ad == 'EulerNonPhysicalStateError' and 'i=4, j=2' in ileti
    ret = denetim['ret']
    assert ret.pop('tur')[0] == 'TypeError'
    for anahtar, (ad, ileti) in ret.items():
        assert ad == 'ValueError' and ileti, (anahtar, ad, ileti)
