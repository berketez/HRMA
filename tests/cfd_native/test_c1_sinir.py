# tests/cfd_native — C1: sınır kapanışının mertebesi (boundary_order 1 | 2)
"""``boundary_order`` seçeneği: C++ ⟷ Python kâhini ve kapanışların kendisi.

Ölçütler koddan önce yazıldı: native/cfd/tools/dogrulama/KABUL_C1_SINIR.md (B2,
W1, P1). Üretilmiş çözüm mertebeleri tests/cfd/dogrulama_v310/test_mms_2b.py'dedir.
"""

from __future__ import annotations

import numpy as np
import pytest

from hrma.cfd import euler_core as ec
from hrma.cfd import gradients as gr
from hrma.cfd.gas_transport import GasTransport
from hrma.cfd.grid_axisym import build_grid_from_wall
from hrma.cfd.viscous import viscous_residual
from tests.cfd.conftest import (LULE_GAMMA, LULE_P0, LULE_PB, LULE_R, LULE_T0,
                                lule_duvar_yaricapi, lule_gridi)
from tests.cfd_native.test_euler_kahin import (IZGARALAR, KAHIN_TOL, bozulmus_durum,
                                               goreli_fark)
from tests.cfd_native.test_euler_ortak import LULE_GAZ, cekirdek, euler

KIPLER = {
    'kayma': dict(),
    'kayma_pb': dict(Pb=LULE_PB),
    'kaymaz': dict(wall_bc='noslip'),
    'kaymaz_capa': dict(wall_bc='noslip', outlet_subsonic_anchor='core_pressure'),
}


@pytest.mark.parametrize('ag', sorted(IZGARALAR))
@pytest.mark.parametrize('kip', sorted(KIPLER))
@pytest.mark.parametrize('ikinci,sinirlayici', [(True, 'minmod'), (True, 'mc'), (False, 'minmod')])
def test_euler_kalintisi_kahinle_ayni(ag, kip, ikinci, sinirlayici):
    g = IZGARALAR[ag]()
    ayar = KIPLER[kip]
    U = bozulmus_durum(g, ayar.get('Pb'), 0.08, 20261223)
    py, aux = ec.residual_axisym(U, g, LULE_GAMMA, LULE_R, LULE_P0, LULE_T0,
                                 second_order=ikinci, boundary_order=2, limiter=sinirlayici,
                                 **ayar)
    e = euler(g, second_order=ikinci, boundary_order=2, limiter=sinirlayici, **LULE_GAZ, **ayar)
    cc, bx = e.residual(U)
    assert goreli_fark(cc, py) <= KAHIN_TOL
    for k in ('mass_flow_in_kg_s', 'mass_flow_out_kg_s', 'energy_flux_out_W'):
        assert abs(bx[k] / aux[k] - 1.0) <= KAHIN_TOL
    # Seçenek gerçekten başka bir işleç kurar.
    bir, _ = ec.residual_axisym(U, g, LULE_GAMMA, LULE_R, LULE_P0, LULE_T0,
                                second_order=ikinci, boundary_order=1, **ayar)
    assert goreli_fark(py, bir) > 1e-6


def _ses_alti_katmanli(g, tohum=7):
    """Çıkışa doğru duvar dibi ses altı, çekirdeği ses üstü alan (çapa ve Pb dalları)."""
    U = bozulmus_durum(g, None, 0.02, tohum)
    w = ec.cons_to_prim_axisym(U, LULE_GAMMA)
    eta = g.r_centers / g.R[1:, -1:]
    w[..., 1:3] *= (1.0 - 0.9 * eta ** 6)[..., None]
    U = np.ascontiguousarray(ec.prim_to_cons_axisym(*np.moveaxis(w, -1, 0), LULE_GAMMA))
    n = ec.precompute_geometry(g)['n_out_hat']
    M = ec._outlet_normal_mach(ec.extrapolate_face_states(w[-1], w[-2]), n, LULE_GAMMA)
    assert (M < 1.0).any() and (M > 1.0).any()         # iki dal da etkin
    return U


@pytest.mark.parametrize('ag', ['60x12', '40x16_yaka', '12x70'])
@pytest.mark.parametrize('ayar', [dict(Pb=0.4 * LULE_P0), dict(outlet_subsonic_anchor='core_pressure'),
                                  dict()], ids=['pb', 'capa', 'disdeger'])
def test_ses_alti_cikis_kahinle_ayni(ag, ayar):
    g = IZGARALAR[ag]()
    U = _ses_alti_katmanli(g)
    r = [ec.residual_axisym(U, g, LULE_GAMMA, LULE_R, LULE_P0, LULE_T0, wall_bc='noslip',
                            boundary_order=2, **a)[0] for a in (ayar, {})]
    e = euler(g, wall_bc='noslip', boundary_order=2, **LULE_GAZ, **ayar)
    assert goreli_fark(e.residual(U)[0], r[0]) <= KAHIN_TOL
    if ayar:                                           # basınç koşulu gerçekten işliyor
        assert goreli_fark(r[0], r[1]) > 1e-6


def test_cikis_akisi_ses_gecisinde_surekli():
    """Çıkış hücresi M_n = 1'den geçerken: çapada kalıntı SÜREKLİ; Pb'de sıçrama basınç
    farkıyla küçülür (Pb = p'de sıfır), büyük farkta kalır (ses üstünde Pb yok sayılır)."""
    from scipy.optimize import brentq
    g = lule_gridi(24, 6)
    w0 = ec.cons_to_prim_axisym(bozulmus_durum(g, None, 0.0, 1), LULE_GAMMA)
    a = np.sqrt(LULE_GAMMA * w0[-2:, 3, 3] / w0[-2:, 3, 0])

    def kalinti(M, **ayar):
        w = w0.copy()
        w[-2:, 3, 1], w[-2:, 3, 2] = M * a, 0.0        # çıkıştaki son iki hücre, 4. sıra
        U = np.ascontiguousarray(ec.prim_to_cons_axisym(*np.moveaxis(w, -1, 0), LULE_GAMMA))
        return ec.residual_axisym(U, g, LULE_GAMMA, LULE_R, LULE_P0, LULE_T0,
                                  boundary_order=2, **ayar)[0]
    b = 1.5 * w0[-1, 3] - 0.5 * w0[-2, 3]
    Mk = brentq(lambda M: (1.5 * a[1] - 0.5 * a[0]) * M - np.sqrt(LULE_GAMMA * b[3] / b[0]), 0.5, 2.0,
                xtol=1e-14)                            # yüz durumunun M_n = 1 olduğu hücre Mach'ı
    olcek = np.abs(kalinti(Mk)).max((0, 1))

    def sicrama(**ayar):
        return float((np.abs(kalinti(Mk + 1e-7, **ayar) - kalinti(Mk - 1e-7, **ayar)).max((0, 1))
                      / olcek).max())
    assert sicrama(outlet_subsonic_anchor='core_pressure') < 1e-5
    assert sicrama(Pb=float(b[3])) < 1e-5
    assert sicrama(Pb=1.001 * float(b[3])) < 0.1 * sicrama(Pb=1.02 * float(b[3])) < 0.05


def _viskoz_gaz():
    cp = LULE_GAMMA * LULE_R / (LULE_GAMMA - 1.0)
    return dict(T_ref=LULE_T0, mu_ref=0.4, cp=cp, prandtl=0.72, viscosity_exponent=0.65,
                prandtl_turbulent=0.9)


@pytest.mark.parametrize('termal', ['isothermal', 'adiabatic'])
@pytest.mark.parametrize('ag', ['60x12', '40x16_yaka'])
@pytest.mark.parametrize('mertebe', [1, 2])
def test_viskoz_kalinti_kahinle_ayni(termal, ag, mertebe):
    """Birleşik (Euler + viskoz) kalıntı: sürücü ⟷ kâhinin iki işlevi."""
    g = IZGARALAR[ag]()
    U = bozulmus_durum(g, None, 0.03, 20261224)
    gaz = _viskoz_gaz()
    Tw = np.linspace(0.5, 0.7, g.ni) * LULE_T0
    s = cekirdek().solver.AxisymSolver(
        g, boundary_order=mertebe, outlet_subsonic_anchor='core_pressure',
        viscous=dict(wall_thermal=termal, c_visc=4.0, **gaz,
                     **({'T_wall': Tw} if termal == 'isothermal' else {})), **LULE_GAZ)
    cc, _ = s.residual(U)
    geom = ec.precompute_geometry(g)
    w = ec.cons_to_prim_axisym(U, LULE_GAMMA)
    gi, ci = ec.viscous_face_states(w, LULE_GAMMA, LULE_R, LULE_P0, LULE_T0, None,
                                     geom['n_out_hat'], 'core_pressure', mertebe)
    r, _ = ec.residual_axisym(U, g, LULE_GAMMA, LULE_R, LULE_P0, LULE_T0, wall_bc='noslip',
                              outlet_subsonic_anchor='core_pressure', boundary_order=mertebe)
    tr = GasTransport(gamma=LULE_GAMMA, sources={'viscosity': 'verification_case'}, **gaz)
    v, aux = viscous_residual(
        g, U, tr, R=LULE_R, wall_thermal=termal,
        T_wall=Tw if termal == 'isothermal' else None,
        T_wall_source='verification_case' if termal == 'isothermal' else None,
        inlet_face_primitives=gi, outlet_face_primitives=ci, boundary_order=mertebe)
    assert goreli_fark(cc, r + v) <= KAHIN_TOL
    d = s.solve(U, time_budget_s=1e-9)
    assert goreli_fark(d['wall_shear_Pa'][:, None], aux['wall'].tau_wall_Pa[:, None]) <= KAHIN_TOL
    if termal == 'isothermal':
        assert goreli_fark(d['wall_heat_flux_W_m2'][:, None],
                           aux['wall'].q_wall_W_m2[:, None]) <= KAHIN_TOL


def _duvar_gradyani(g, f, fz, fr, mertebe):
    """Tam alandan duvar yüzü gradyanı (ni, 2) ve analitik değer."""
    geo = gr.precompute_gradient_geometry(g)
    m = geo['mid_j'][:, -1]
    phi = f(g.z_centers, g.r_centers)
    grad = np.stack([np.broadcast_to(fz(g.z_centers, g.r_centers), phi.shape),
                     np.broadcast_to(fr(g.z_centers, g.r_centers), phi.shape)], -1)
    fw = f(m[:, 0], m[:, 1])
    if mertebe == 2:
        st = gr.wall_gradient_geometry(g, geo)
        q = gr.wall_gradient_second(st, phi, grad, fw, gr.wall_arc_derivative(st, fw))
    else:
        q = gr.face_gradients(g, phi, grad=grad, geom=geo, bc=gr.BoundaryFaceValues(j_hi=fw))[1][:, -1]
    tam = np.stack([np.broadcast_to(fz(m[:, 0], m[:, 1]), fw.shape),
                    np.broadcast_to(fr(m[:, 0], m[:, 1]), fw.shape)], -1)
    return q, tam


def test_duvar_gradyani_dogrusal_ve_parabolde_tam():
    """Konide doğrusal alan, düz boruda parabol: her ağda yuvarlamaya kadar tam."""
    z = np.linspace(0.0, 0.1, 8)
    q, tam = _duvar_gradyani(build_grid_from_wall(z, 0.02 + 0.3 * z, 5),
                             lambda z, r: 3.0 - 7.0 * z + 11.0 * r,
                             lambda z, r: -7.0, lambda z, r: 11.0, 2)
    assert np.allclose(q, tam, atol=1e-9)
    q, tam = _duvar_gradyani(build_grid_from_wall(z, np.full(8, 0.04), 6),
                             lambda z, r: 2.0 + 5.0 * r - 90.0 * r * r,
                             lambda z, r: 0.0, lambda z, r: 5.0 - 180.0 * r, 2)
    assert np.allclose(q, tam, atol=1e-9)


@pytest.mark.parametrize('mertebe,bant', [(1, (0.8, 1.2)), (2, (1.9, 2.3))])
def test_duvar_gradyani_mertebesi(mertebe, bant):
    """W1: verilen TAM alanda, eğri duvarda duvar gradyanının mertebesi (L2)."""
    f = lambda z, r: np.sin(20.0 * z) * np.exp(-30.0 * r) + 40.0 * r * r
    fz = lambda z, r: 20.0 * np.cos(20.0 * z) * np.exp(-30.0 * r)
    fr = lambda z, r: -30.0 * np.sin(20.0 * z) * np.exp(-30.0 * r) + 80.0 * r
    e = []
    for k in (1, 2, 4):
        z = np.linspace(0.0, 0.2, 16 * k + 1)
        g = build_grid_from_wall(z, 0.05 * (1.0 + 0.25 * np.sin(12.0 * z)), 8 * k)
        q, tam = _duvar_gradyani(g, f, fz, fr, mertebe)
        e.append(np.sqrt(np.mean((q - tam) ** 2)))
    assert bant[0] <= np.log2(e[1] / e[2]) <= bant[1], e


def test_giris_disdegeri_degismezi_tasir():
    """J⁻ doğrusal değişiyorsa yüz durumu TAM; durum rezervuar izantropu üstünde."""
    g, R, P0, T0 = LULE_GAMMA, LULE_R, LULE_P0, LULE_T0
    a0, k = np.sqrt(g * R * T0), 2.0 / (g - 1.0)

    def durum(u):
        a = np.sqrt(a0 ** 2 - 0.5 * (g - 1.0) * u * u)
        T = a * a / (g * R)
        p = P0 * (T / T0) ** (g / (g - 1.0))
        return np.array([p / (R * T), u, 0.0, p]), u - k * a
    b = durum(200.0)
    j2 = durum(260.0)[1]
    j1 = (2.0 * b[1] + j2) / 3.0                       # yüzde doğrusal dışdeğer = b
    from scipy.optimize import brentq
    u1 = brentq(lambda u: durum(u)[1] - j1, 100.0, 400.0, xtol=1e-12)
    y = ec.inlet_state_from_stagnation(durum(u1)[0][None], g, R, P0, T0,
                                       w_next=durum(260.0)[0][None])
    assert np.allclose(y[0], b[0], rtol=1e-10)


def test_disdeger_pozitif_ve_surekli():
    """Hayalet/yüz sınırı w₂ = 2w₁'de sürekli, daima pozitif."""
    w1 = np.ones((3, 4))
    w2 = np.array([2.0 - 1e-9, 2.0, 50.0])[:, None] * np.ones((1, 4))
    b = ec.extrapolate_face_states(w1, w2)
    assert np.allclose(b[:, 0], [0.5, 0.5, 0.5], atol=1e-8) and np.all(b[:, 3] > 0)
    assert b[2, 1] == 1.5 - 25.0                       # hız sınırlanmaz


@pytest.mark.parametrize('kotu', [0, 3, True, '2'])
def test_gecersiz_mertebe_adiyla_reddedilir(kotu):
    g = lule_gridi(12, 6)
    U = bozulmus_durum(g, None, 0.0, 1)
    with pytest.raises(ValueError, match='boundary_order'):
        ec.residual_axisym(U, g, LULE_GAMMA, LULE_R, LULE_P0, LULE_T0, boundary_order=kotu)
    if kotu in (0, 3) and not isinstance(kotu, bool):
        with pytest.raises(ValueError, match='boundary_order'):
            euler(g, boundary_order=kotu, **LULE_GAZ)


def test_yayimlanan_duvar_basinci_duvar_yuzunundur():
    g = lule_gridi(24, 6)
    U = bozulmus_durum(g, None, 0.02, 3)
    s = cekirdek().solver.AxisymSolver(g, boundary_order=2, **LULE_GAZ)
    d = s.solve(U, time_budget_s=1e-9)
    p = ec.cons_to_prim_axisym(d['U'], LULE_GAMMA)[..., 3]
    beklenen = np.maximum(1.5 * p[:, -1] - 0.5 * p[:, -2], 0.5 * p[:, -1])
    assert np.allclose(d['wall_pressure_Pa'], beklenen, rtol=1e-13)
    k = int(np.argmin(g.R[:, -1]))
    z = g.Z[:, -1]
    t = (z[k] - z[k - 1]) / (z[k + 1] - z[k - 1])
    assert d['throat_wall_pressure_Pa'] == pytest.approx(
        (1 - t) * beklenen[k - 1] + t * beklenen[k], rel=1e-12)
