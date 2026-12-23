"""V310 FEA3D-KANIT — gimbal kulağı vakası (ölçütler:
``docs/scofield/raw/OH/V310/fea3d-kanit/OLCUT.md`` K2d, K6)."""

import math

import numpy as np
import pytest

from hrma.fea3d import cases_gimbal as cg
from hrma.fea3d.cases_channel_wall import CaseError
from hrma.fea3d.model import Material3D

M = Material3D(E=200e9, nu=0.29, source='test:in718')


def kulak(aci, **ek):
    d = dict(name='G1', width_m=0.04, thickness_m=0.012, hole_m=0.016,
             root_length_m=0.05, load_n=1e4, angle_deg=aci, material=M)
    d.update(ek)
    return cg.Lug(**d)


@pytest.mark.parametrize('dw', [0.2, 0.5])
def test_K2d_delikli_serit(dw):
    r = cg.strip_with_hole(0.05, 0.05 * dw, 0.05 * dw * 0.03, 0.075, 1e8, M,
                           5e-3, 0.03)
    assert r['ktn'] == pytest.approx(r['closed'], rel=0.01)
    assert abs(abs(r['angle_deg']) - 90) < 8


def test_kapali_form_uclari():
    assert cg.howland_ktn(1e-9) == pytest.approx(3.004, abs=1e-3)   # Kirsch
    k = kulak(0)
    f = cg.lug_closed_form(k)
    assert f['net_pa'] == pytest.approx(1e4 / (0.024 * 0.012))
    assert f['bearing_pa'] == pytest.approx(1e4 / (0.016 * 0.012))
    with pytest.raises(CaseError, match='aralığında'):
        cg.lug_ktn(0.9)


@pytest.mark.parametrize('aci', [0.0, 172.0])
def test_pim_yuku_bileskesi_ve_denge(aci):
    k = kulak(aci)
    s = cg.solve_lug(k, cg.lug_mesh(k, 5e-3, 0.12, 2))['summary']
    F = np.array(s['applied_force_n'])
    yon = np.array([math.cos(math.radians(aci)),
                    math.sin(math.radians(aci)), 0])
    # 24 parçalı basınç: bileşke p0 cos φ bileşkesinin %0,3 yakınında
    assert np.linalg.norm(F - 1e4 * yon) <= 3e-3 * 1e4
    assert s['equilibrium_rel_error'] <= 1e-6
    if aci == 0.0:
        assert s['hole_hoop_max_pa'] / cg.lug_closed_form(k)['net_pa'] \
            == pytest.approx(3.43, rel=0.02)
        assert abs(abs(s['hole_hoop_angle_deg']) - 90) < 15


def test_reddedilen_girdiler():
    with pytest.raises(CaseError):
        kulak(0, hole_m=0.05)
    with pytest.raises(CaseError):
        kulak(0, root_length_m=0.006)


# --- V310 PARÇA-FEA: doğru başvuru ve pim teması ----------------------------
def test_kesin_duzlem_cozum():
    """Sonsuz plakada 3; Howland 1930 tablosu (Peterson Çiz. 4.1 eğrisi) ile
    ≤ %1; d/W = 0,5'te eğri kesin çözümün ALTINDA (dünkü %1,1–1,2'nin kökü)."""
    r = cg.strip_exact_ktn(0.02)
    assert r['ktn'] / (1 - 0.02) == pytest.approx(3.0, rel=2e-3)
    for x in (0.1, 0.3, 0.5):
        k = cg.strip_exact_ktn(x)
        assert k['residual'] < 1e-3 and k['angle_deg'] == pytest.approx(90)
        assert k['ktn'] == pytest.approx(cg.howland_ktn(x), rel=0.01)
        assert k['ktn'] == pytest.approx(cg.strip_exact_ktn(
            x, n_terms=26)['ktn'], rel=1e-4)
    assert cg.howland_ktn(0.5) / k['ktn'] - 1 < -0.005
    with pytest.raises(CaseError):
        cg.strip_exact_ktn(1.0)


def test_T2_kalinlik_ortalamasi_kesin_cozume_esit():
    r = cg.strip_with_hole(0.05, 0.025, 0.0025, 0.075, 1e8, M, 6e-3, 0.03)
    assert r['ktn_thickness_mean'] == pytest.approx(
        r['exact_plane_stress'], rel=0.01)
    assert r['ktn_mid'] > r['ktn_face']          # 3B etki: orta düzlem yüksek


def pim(**ek):
    d = dict(name='P', width_m=0.0267, outer_m=0.0102, pin_m=0.0107,
             height_m=0.022, gap_m=0.0014, inner_m=0.0204, load_n=7519.0,
             material=M, yield_pa=1.1e9)
    d.update(ek)
    return cg.PinJoint(**d)


KABA = dict(h_hole_rel=0.16, nz=2, n_arc=8)


@pytest.fixture(scope='module')
def temas():
    return {q: cg.solve_pin_joint(pim(clearance_m=c), pin_bending=e, **KABA)[
        'summary'] for q, c, e in (('duz', 0.0, False), ('egik', 0.0, True),
                                   ('bosluk', 4e-5, True))}


def test_G1_G3_temas_dengesi(temas):
    for s in temas.values():
        assert abs(s['applied_rel_error']) <= 1e-9
        assert abs(s['contact_resultant_rel_error']) <= 1e-6
        assert s['min_contact_force_n'] >= -1e-6
        assert s['min_gap_m'] >= -1e-12


def test_pim_egilmesi_ve_bosluk_yonu(temas):
    """Pim eğilince yük kulağın iç kenarına yığılır; boşluk yayı daraltır."""
    assert temas['egik']['hole_vm_max_pa'] > 2 * temas['duz'][
        'hole_vm_max_pa']
    assert temas['egik']['hole_vm_z_over_t'] == pytest.approx(1.0)
    assert temas['duz']['bearing_inner_quarter_share'] == pytest.approx(
        0.25, abs=0.06)
    assert temas['egik']['bearing_inner_quarter_share'] > 0.5
    assert temas['bosluk']['contact_half_angle_deg'] < temas['egik'][
        'contact_half_angle_deg']


def test_bosluksuz_temas_yukle_orantili():
    a, b = (cg.solve_pin_joint(pim(load_n=f), pin_bending=False, **KABA)[
        'summary']['hole_vm_max_pa'] for f in (1e3, 3e3))
    assert b / a == pytest.approx(3.0, rel=1e-6)


def test_hesaplanmamis_gimbal_reddedilir():
    with pytest.raises(CaseError, match='hesaplanmadı'):
        cg.pin_joint_from_design({'status': 'not_computed', 'reason': 'x'})
