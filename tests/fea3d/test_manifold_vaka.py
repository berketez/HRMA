"""V310 FEA3D-KANIT — delikli enjektör plakası vakası (ölçütler:
``docs/scofield/raw/OH/V310/fea3d-kanit/OLCUT.md`` K2c, K6)."""

import math

import numpy as np
import pytest

from hrma.fea3d import cases_manifold as cm
from hrma.fea3d.cases_channel_wall import (CaseError, column_linearize,
                                           interpolate_columns)
from hrma.fea3d.model import Material3D

M = Material3D(E=128e9, nu=0.33, source='test:cucrzr')
#: P1'in (uzay motoru yüzü) küçültülmüş eşi: iki halka, en dıştaki kenara
#: yakın; 14 dilim.
KUCUK = cm.PerforatedPlate('kucuk', 0.0592, 0.0071, 2e6, M, (
    cm.HoleRing(28, 2.4e-3, 0.040), cm.HoleRing(28, 2.4e-3, 0.0545)))


@pytest.fixture(scope='module')
def kucuk():
    me = cm.plate_mesh(KUCUK, 3e-3, 0.3, 2)
    return me, cm.solve_plate(KUCUK, me)


def test_K2c_deliksiz_ankastre_plaka():
    a, t, q = 0.06, 0.003, 1e5
    p = cm.PerforatedPlate('K2c', a, t, q, M, (), 8)
    s = cm.solve_plate(p, cm.plate_mesh(p, 2.6e-3, nz=4))['summary']
    nu, D = M.nu, M.E * t**3 / (12 * (1 - M.nu**2))
    assert s['centre_bending_pa'] == pytest.approx(
        3 * (1 + nu) / 8 * q * (a / t)**2, rel=0.01)
    G = M.E / (2 * (1 + nu))
    w = q * a**4 / (64 * D) + q * a**2 / (4 * (5 / 6) * G * t)
    assert s['centre_w_m'] == pytest.approx(w, rel=0.01)
    # kenar momenti (Roark 10b, programın katsayısı 0,75)
    assert s['edge_radial_bending_pa'] == pytest.approx(
        0.75 * q * (a / t)**2, rel=0.01)


def test_K2s_deliksiz_donebilen_kenar():
    """Kenarı dönebilen plaka: merkez eğilmesi 3 (3 + nu)/8 q a²/t² (Roark
    11.2/10a), çökme (5 + nu)/(1 + nu) q a⁴/(64 D) + kayma payı."""
    a, t, q = 0.06, 0.003, 1e5
    p = cm.PerforatedPlate('K2s', a, t, q, M, (), 8)
    s = cm.solve_plate(p, cm.plate_mesh(p, 2.6e-3, nz=4),
                       support='simple')['summary']
    nu, D = M.nu, M.E * t**3 / (12 * (1 - M.nu**2))
    assert s['centre_bending_pa'] == pytest.approx(
        3 * (3 + nu) / 8 * q * (a / t)**2, rel=0.01)
    G = M.E / (2 * (1 + nu))
    w = (5 + nu) / (1 + nu) * q * a**4 / (64 * D) + q * a**2 / (
        4 * (5 / 6) * G * t)
    assert s['centre_w_m'] == pytest.approx(w, rel=0.01)
    assert s['edge_radial_bending_pa'] is None and s['support'] == 'simple'
    assert s['equilibrium_rel_error'] <= 1e-6
    with pytest.raises(CaseError):
        cm.plate_model(p, cm.plate_mesh(p, 6e-3, nz=2), 'baska')


def test_K6_denge_ve_yuk(kucuk):
    me, s = kucuk
    o = s['summary']
    assert o['equilibrium_rel_error'] <= 1e-6
    # basılan alan: dilim eksi delikler (ikinci derece kenarlarla)
    # dilim θ ∈ [0, π/28]: plakanın 1/56'sı
    A = (math.pi * 0.0592**2 - 56 * math.pi * 1.2e-3**2) / 56
    assert o['applied_force_n'] == pytest.approx(2e6 * A, rel=2e-3)


def test_hukum_formul_statik_guvenli_tepe_degil(kucuk):
    """Köprü ortalaması ve kenar formülün ALTINDA; en dış delik kenarındaki
    tepe formülün ÜSTÜNDE."""
    o = kucuk[1]['summary']
    pr = cm.program_plate_stress(KUCUK)
    assert o['ligament_max']['mb_vm_pa'] < pr['stress_pa']
    assert o['edge_radial_bending_pa'] < pr['stress_pa']
    assert o['hole_peak_vm_pa'] > pr['stress_pa']
    adlar = [b['name'] for b in o['ligaments']]
    assert any(x.startswith('0-1') for x in adlar)      # radyal köprü
    assert any(x.startswith('1-1') for x in adlar)      # çevresel köprü


def test_program_formulu_ayni_islev():
    pr = cm.program_plate_stress(KUCUK)
    p = math.sqrt(math.pi * 0.0592**2 / 56)
    eta = (p - 2.4e-3) / p
    assert pr['ligament_efficiency'] == pytest.approx(eta, abs=5e-5)
    assert pr['stress_pa'] == pytest.approx(
        0.75 * 2e6 * (0.0592 / 0.0071)**2 / eta, rel=1e-4)


def test_sutun_dogrusallastirma_kesin(kucuk):
    """σ = A + B·(2ζ/t) alanında zar = A, eğilme = B (z-normal hariç)."""
    me, _ = kucuk
    t = KUCUK.thickness_m
    z = me.nodes[:, 2]
    A = np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0])
    B = np.array([7.0, -8.0, 9.0, 10.0, 11.0, 12.0])
    S = A + np.outer(2 * (z - t / 2) / t, B)
    Mz, Bz = column_linearize(me, S)
    assert np.allclose(Mz, A, atol=1e-10)
    assert np.allclose(Bz[:, [0, 1, 3]], B[[0, 1, 3]], atol=1e-10)
    assert np.all(Bz[:, [2, 4, 5]] == 0)
    # kesit yorumu 2. dereceyi kesin verir
    xy = me.nodes[me.info['_columns'][:, 0], :2]
    f = 1 + 2 * xy[:, 0] - xy[:, 1] + 30 * xy[:, 0] * xy[:, 1]
    q = np.array([[0.02, 0.001], [0.047, 0.003]])
    g = 1 + 2 * q[:, 0] - q[:, 1] + 30 * q[:, 0] * q[:, 1]
    assert np.allclose(interpolate_columns(me, f, q), g, atol=1e-6)
    with pytest.raises(CaseError):
        interpolate_columns(me, f, [[0.04, 0.0]])       # delik merkezi


def test_ayna_ortalamasi():
    s = np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0])
    r = cm._ayna_ortalamasi(s, [1.0, 0.0])
    assert np.allclose(r, [1, 2, 3, 0, 0, 6])


def test_reddedilen_girdiler():
    with pytest.raises(CaseError, match='kenarını kesiyor'):
        cm.PerforatedPlate('x', 0.05, 0.005, 1e6, M, (
            cm.HoleRing(8, 4e-3, 0.0485),))
    ince = cm.PerforatedPlate('x', 0.05, 0.005, 1e6, M, (
        cm.HoleRing(60, 10.2e-3, 0.03),))
    with pytest.raises(CaseError, match='değerlendirmiyor'):
        cm.program_plate_stress(ince)


# --- V310 PARÇA-FEA: eğik delik ve kademeli plaka ---------------------------
def _blok(aci, **ek):
    d = dict(thickness=4e-3, x0=-8e-3, x1=8e-3, half_pitch=8e-3, h=2.5e-3,
             h_hole_rel=0.13, nz=6)
    d.update(ek)
    return cm.tilted_block([cm.TiltedHole(0.0, 1e-3, aci)], **d)


@pytest.fixture(scope='module')
def bloklar():
    return {a: _blok(a) for a in (0.0, 30.0)}


def test_egik_delik_geometrisi_tam(bloklar):
    """Delik düğümleri ekseni θ eğik, yarıçapı d/2 silindirin üstünde."""
    for a, b in bloklar.items():
        X = b['nodes'][b['hole_nodes']]
        q = math.radians(a)
        n = np.array([math.sin(q), 0.0, math.cos(q)])
        r = np.linalg.norm(np.cross(X, n), axis=1)
        assert np.max(np.abs(r - 0.5e-3)) <= 1e-12


def test_D1_dik_delik_iki_eksenli_cekme(bloklar):
    """Lamé: iki eksenli çekmede K = 2, kalınlıktan bağımsız (σ_z = 0)."""
    c = cm.combine_block(bloklar[0.0], 1.0, 1.0, method='average')
    assert c['k_vm'] == pytest.approx(2.0, rel=0.02)


def test_egik_delik_tepeyi_yukseltir(bloklar):
    for yuk in ((1.0, 1.0), (0.0, 1.0)):
        k = [cm.combine_block(bloklar[a], *yuk, method='average')['k_vm']
             for a in (0.0, 30.0)]
        assert k[1] > 1.05 * k[0]
    # tepe yüzde (dar kenar), delik ekseni düzleminde
    z = cm.combine_block(bloklar[30.0], 0.0, 1.0)['vm_xyz']
    assert abs(z[1]) < 1e-4 and min(z[2], 4e-3 - z[2]) < 6e-4


def test_blok_girdi_kapilari():
    with pytest.raises(CaseError, match='kenarı kesiyor'):
        _blok(0.0, x0=-0.4e-3)
    with pytest.raises(CaseError, match='dışında'):
        _blok(0.0, x1=0.4e-3)


@pytest.fixture(scope='module')
def kademeli():
    from tests.test_cad_plan_v2 import _Yanitlar
    return cm.stepped_plate_from_engine(_Yanitlar()['liquid'])


def test_kademeli_plaka_hukmu(kademeli):
    """Örnek sıvının plakası: program iki mesnet sınırında da güvenli tarafta.

    Kalınlık sabit yazılmaz; elle hesapla sınanır: delikli dolu bölümün
    eğilmesi σ = k·q·R²/(η·t²), hedefi sağlayan et R·√(k·q·SF/(η·σ_y)).
    (30 mm bakır kabuklu başın sayısıydı; 79f41d104'ten beri baş, ceketin
    dış kabuğunun malzemesinden, plaka daha ince.)"""
    p = kademeli
    q, s0 = p.program, p.pressure_pa
    assert len(p.galleries) == 2
    t = q['effective_thickness_m']
    assert 0.0 < t < p.thickness_m
    oran = q['coefficient'] * s0 * p.radius_m**2 / q['efficiency']
    gerek = math.sqrt(oran * q['target'] / p.yield_pa)
    assert t >= gerek
    # Programın gerilmesi aynı formül (0,5 µm yuvarlama payıyla).
    assert q['stress_pa'] == pytest.approx(oran / t**2, rel=1e-3)
    me = cm.stepped_plate_mesh(p, 4e-3)
    s = {m: cm.solve_stepped_plate(p, me, m)['summary']
         for m in ('clamped', 'simple')}
    for q in s.values():
        assert q['equilibrium_rel_error'] <= 1e-6
        assert q['net_vs_program_pct'] < 0.0
        assert q['yield_sf_net'] > p.program['target']
    assert s['simple']['net_max']['net_vm_pa'] > \
        s['clamped']['net_max']['net_vm_pa']
    with pytest.raises(CaseError, match='mesnet'):
        cm.solve_stepped_plate(p, me, 'free')


def test_galerisiz_ince_plaka_kapali_form():
    """Küçük delikli ince ankastre plaka: kenar eğilmesi 0,75 q a²/t²."""
    p = cm.SteppedPlate('ince', 0.06, 0.004, 0.0015, (), (), 1e5, 0.0, M,
                        1e9, {'stress_pa': 1.0, 'efficiency': 1.0})
    with pytest.raises(CaseError, match='h_gallery'):
        cm.stepped_plate_mesh(p, 2e-3)
    s = cm.solve_stepped_plate(p, cm.stepped_plate_mesh(p, 1.3e-3, 1e-3),
                               'clamped')['summary']
    k = [q for q in s['profile'] if q['where'].startswith('rim')]
    assert max(abs(q['sigma_r_pa']) for q in k) == pytest.approx(
        0.75 * 1e5 * (0.06 / 0.004)**2, rel=0.02)
