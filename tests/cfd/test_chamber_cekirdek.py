"""Oda içi akışın çekirdeği (CFD-R0): ağ, halka girişleri, üfleyen duvar, korunum.

Ölçütler: docs/scofield/raw/OH/V310/oda-akisi/KABUL.md (koşudan önce commit'lendi).
Yerel çekirdek derlenmemişse akış düğümleri nedeniyle atlanır; ağ düğümleri koşar.
"""
import json
import pathlib

import numpy as np
import pytest

from hrma.cfd import chamber_core as cc
from hrma.cfd import chamber_grid as cg

KOK = pathlib.Path(__file__).resolve().parents[2]
VAKA = json.loads((KOK / 'data/cfd_referans/chamber/ornek_motorlar.json').read_text(encoding='utf-8'))


def cekirdek_gerek():
    from hrma.cfd_native import available, reason
    if not available('cfd'):
        pytest.skip(f'yerel çekirdek yok: {reason("cfd")}')


def gaz(**k):
    a = dict(gamma=1.2, R=350.0, T_c=3000.0, p_c=30e5, of_design=2.0, mu_c=9e-5,
             viscosity_exponent=0.6, prandtl=0.8)
    a.update(k)
    return cc.ChamberGas(**a)


def halkalar():
    return [cg.Band('oxidizer', 0.010, 0.30, 40.0, 1e-3, 8), cg.Band('fuel', 0.018, 0.15, 50.0, 1e-3, 8)]


# --- ağ ve bantlar ----------------------------------------------------------
def test_bant_kenarlari_dugum_alan_tam():
    b = cg.place_bands(halkalar(), 0.03)
    r = cg.radial_edges(0.03, b, 1.25e-3, 1e-4)
    assert (np.diff(r) > 0).all() and r[0] == 0.0 and r[-1] == 0.03
    for q in b:
        assert np.abs(r - q.r_in_m).min() < 1e-12 and np.abs(r - q.r_out_m).min() < 1e-12
        assert q.r_out_m - q.r_in_m >= q.d_orifice_m


def test_cakisan_halka_adiyla_reddedilir():
    b = [cg.Band('fuel', 0.0100, 0.1, 40.0, 2e-3), cg.Band('oxidizer', 0.0105, 0.1, 40.0, 2e-3)]
    with pytest.raises(cg.ChamberInputError) as h:
        cg.place_bands(b, 0.03)
    assert h.value.code == 'ring_overlap' and h.value.text_en


def test_metrikler_duzgun_agda_izgara_modulunun_aynisi():
    from hrma.cfd.grid_axisym import build_grid_from_wall
    z, r = np.linspace(0, 1, 6), np.array([1, 1, 0.9, 0.7, 0.6, 0.7])
    a, b = build_grid_from_wall(z, r, 7), cg.build_grid(z, r, np.linspace(0, 1, 8))
    for k in ('Z', 'R', 'volume', 'area_planar', 'face_i', 'face_j', 'z_centers', 'r_centers'):
        np.testing.assert_allclose(getattr(a, k), getattr(b, k), rtol=1e-13, atol=1e-15, err_msg=k)


@pytest.mark.parametrize('tur', ('liquid', 'hybrid'))
def test_motor_yanitindan_debi_ve_geometri(tur):
    m = VAKA[tur]
    geo = cg.liquid_geometry(m) if tur == 'liquid' else cg.hybrid_geometry(m, 0.0)
    b = cg.liquid_bands(m) if tur == 'liquid' else cg.hybrid_bands(m)
    assert geo.z[0] == 0.0 and geo.zones['convergent'][1] == geo.throat_z
    if tur == 'liquid':
        spec = m['injection_system']['circuit_request']['spec']
        for ad, alan in (('oxidizer', 'mdot_ox'), ('fuel', 'mdot_fuel')):
            assert sum(q.mdot_kg_s for q in b if q.stream == ad) == pytest.approx(spec[alan], rel=1e-12)
        assert geo.throat_radius == pytest.approx(0.5e-3 * m['throat_diameter_mm'], rel=1e-6)
    else:
        assert sum(q.mdot_kg_s for q in b) == pytest.approx(m['mdot_ox'], rel=1e-12)
        assert geo.wall(0.3) == pytest.approx(0.5 * m['port_diameter_initial'], rel=1e-9)


def test_eksik_girdi_adiyla_reddedilir():
    m = json.loads(json.dumps(VAKA['liquid']))
    del m['chamber_length_mm']
    with pytest.raises(cg.ChamberInputError, match='chamber_length_mm'):
        cg.liquid_geometry(m)
    m = json.loads(json.dumps(VAKA['hybrid']))
    m['port_count'] = 3
    with pytest.raises(cg.ChamberInputError) as h:
        cg.hybrid_geometry(m)
    assert h.value.code == 'multi_port'


def test_iz_eslemesi_dogrusal_ve_tersinir():
    Z = np.linspace(-0.4, 1.4, 19)
    Y = cc.tagged(Z)
    assert (Y > 0).all()
    np.testing.assert_allclose(Y.sum(-1), 1.0, atol=1e-15)
    np.testing.assert_allclose(cc.ChamberFlow.Z_of(Y), Z, atol=1e-15)


# --- akış -------------------------------------------------------------------
@pytest.fixture(scope='module')
def oda():
    """Küçük oda: iki halka, daralan-genişleyen nozul; ısı bölgesi, SST."""
    cekirdek_gerek()
    z = np.array([0, 0.08, 0.10, 0.12, 0.13, 0.14])
    r = np.array([0.03, 0.03, 0.022, 0.0125, 0.012, 0.0135])
    geo = cg.ChamberGeometry(z, r, 0.03, 0.13, 0.012, {'cylinder': [0, 0.08], 'convergent': [0.08, 0.13]}, 'sınama')
    g, b = cg.grid_for(geo, halkalar(), 'coarse')
    a = cc.ChamberFlow(g, gaz(), b, heat_time=1.5e-4)
    a.run(seconds=60)
    return a


def test_kutle_kapanisi(oda):                                                   # O3
    assert oda.converged, oda.log[-1]
    assert abs(oda.balance()['mass']) <= 1e-6


def test_giris_momentumu_esdeger(oda):                                          # O8
    """Yüzden giren eksenel momentum akısı, ÇÖZÜLEN yüz basıncındaki yoğunlukla, Σ ṁ v'dir."""
    want = sum(q.mdot_kg_s * q.v_axial_m_s for q in oda.bands)
    m, on = oda.G * oda.area, oda.G > 0
    rho = oda.primitives()['p'][0][on] / (oda.gas.R * oda.Tin[on])
    assert float((m[on] * oda.G[on] / rho).sum()) == pytest.approx(want, rel=1e-5)


def test_debi_korunumla_boguluyor(oda):
    """Yüz basıncı, tek boyutlu boğulmuş debinin istediği basıncın yakınında."""
    w = oda.primitives()
    p = float(np.average(w['p'][0], weights=oda.area))
    p1 = oda.mdot * oda.gas.c_star / (np.pi * 0.012 ** 2)
    assert 0.98 < p / p1 < 1.10
    assert (np.hypot(w['uz'][-1], w['ur'][-1]) > np.sqrt(1.2 * w['p'][-1] / w['rho'][-1]))[:-3].all()


def test_isi_bolgesi_durgun_sicakligi_oda_sicakligina_goturur(oda):
    w = oda.primitives()
    T0 = w['T'] + 0.5 * (w['uz'] ** 2 + w['ur'] ** 2) / oda.gas.cp
    son = oda.g.z_centers[:, 0] > 0.10
    core = T0[son][:, : oda.g.nj // 2]
    assert core.min() > 0.93 * oda.gas.T_c and core.max() < 1.005 * oda.gas.T_c
    assert w['T'][0].min() < 0.5 * oda.gas.T_c          # jetler soğuk ve yoğun


def test_ufleyen_silindir_taylor_culick():                                      # O1 (kaba ağ)
    cekirdek_gerek()
    import sys
    sys.path.insert(0, str(KOK / 'native/cfd/tools/oda'))
    import taylor_culick as tc
    _, _, a = tc.coz(20, 10)
    _, _, b = tc.coz(40, 20)
    assert a['yakinsadi'] and b['yakinsadi']
    assert max(b['L2'].values()) <= 0.02
    assert all(b['L2'][k] < 0.6 * a['L2'][k] for k in a['L2'])
    assert abs(b['kutle']) <= 1e-6
    assert b['debi'] == pytest.approx(b['debi_duvar'], rel=1e-6)


def test_turbulans_akisa_gecer(oda):
    """μ_t çözücüye gerçekten verilir: aynı alanda μ_t'siz kalıntı ölçütün çok üstüne çıkar."""
    r = oda.rate(oda.pack())
    mu = oda.mu_t.copy()
    assert mu.max() > 20 * oda.gas.mu_c
    try:
        oda.set_mu_t(np.zeros_like(mu))
        r0 = oda.rate(oda.pack())
    finally:
        oda.set_mu_t(mu)
    V = oda.g.volume[..., None]
    assert np.abs((r0 - r) * V)[..., 1].sum() > 10 * np.abs(r * V)[..., 1].sum()


def test_schmidt_karismayi_degistirir_dengeyi_degistirmez(oda):
    """Aynı akış ve μ_t: küçük Sc_t daha çok karıştırır, Z dengesi her ikisinde kapanır."""
    from hrma.cfd import chamber_post as cp
    from hrma.cfd.mixture_fraction import solve_mixture_fraction
    eta = []
    for sc in (0.5, 0.9):
        a = cc.ChamberFlow(oda.g, oda.gas, oda.bands, heat_time=oda.heat_time, schmidt=sc)
        a.Tin = oda.Tin
        a.use_inlet_Z(a.Zin)
        a.U, a.RY = oda.U, oda.RY
        a.set_mu_t(oda.mu_t)
        Z, b = solve_mixture_fraction(a)
        assert abs(b['balance']) <= 1e-6
        a.sst = None
        eta.append(cp.stations(a, Z)['efficiency'][-1])
    assert eta[0] > eta[1] + 0.005, eta


def test_esit_karisimli_giris_z_yi_korur(oda):                                  # O6
    from hrma.cfd.mixture_fraction import solve_mixture_fraction
    U, RY = oda.U.copy(), oda.RY.copy()
    try:
        Z, _ = solve_mixture_fraction(oda, tol=1e-12, inlet_Z=np.full(oda.g.nj, 0.4))
        assert np.abs(Z - 0.4).max() <= 1e-9
    finally:
        oda.U, oda.RY = U, RY
        oda.use_inlet_Z(oda.Zin)
