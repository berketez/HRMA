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
