"""V310 PARÇA-FEA — manifold kubbesi + ağız kesişimi (ölçütler:
``docs/scofield/raw/OH/V310/parca-fea/OLCUT.md`` M1–M5, K6)."""

import math

import numpy as np
import pytest

pytest.importorskip('gmsh', reason='gmsh kurulu değil: STEP ağı kurulamaz')
pytest.importorskip('build123d', reason='build123d kurulu değil: katı yok')

from hrma.fea3d import cases_dome as cd                        # noqa: E402
from hrma.fea3d.mesh_gmsh import MM, step_solids               # noqa: E402
from hrma.fea3d.model import Material3D                        # noqa: E402
from hrma.utils.numeric_compat import trapezoid                # noqa: E402

CELIK = Material3D(E=200e9, nu=0.3, source='test')


@pytest.fixture(scope='module')
def kure(tmp_path_factory):
    y = tmp_path_factory.mktemp('kure') / 'k.step'
    cd.solid_to_step(cd.sphere_solid(50.0, 55.0), y, 'SPH')
    return y


DUZLEM = {'SYM_X': (0, 0.0), 'SYM_Y': (1, 0.0), 'SYM_Z': (2, 0.0)}


def test_M1_kure_lame(kure):
    p = 1e6
    me = cd.pressurised_mesh(
        kure, 'SPH', wet=lambda C: np.linalg.norm(C, axis=1) < 52e-3,
        planes=DUZLEM, h_max_m=6 * MM, n_through=1)
    m, r, f, b = cd.solve_pressurised(me, CELIK, p, tuple(
        (k, 'N_SYM_' + k, (i,)) for i, k in enumerate('XYZ')))
    assert b['equilibrium_rel_error'] <= 1e-6
    u = np.array([1.0, 0.9, 1.1]) / np.linalg.norm([1.0, 0.9, 1.1])
    zar, _ = cd.linearize_nodal(
        m, f.nodal, 50.05 * MM * u, 54.95 * MM * u)
    # çift eksenli zar − σ_r ortalaması: von Mises = σ_θ − σ_r (düğüm alanı)
    x = np.linspace(50.05, 54.95, 201) * MM
    st = cd.thick_sphere_hoop(p, 0.050, 0.055, x)
    sr = p * 0.050**3 * (x**3 - 0.055**3) / (x**3 * (0.055**3 - 0.050**3))
    # zar vM: bileşenlerin ortalaması
    assert zar == pytest.approx(np.mean(st) - np.mean(sr), rel=0.01)
    # yük: ıslak yüz projeksiyonu (sekizde bir küre, her eksende πr²/4)
    d = me.groups['N_WET'][1]
    assert np.max(np.linalg.norm(me.nodes[d], axis=1)) == pytest.approx(
        50 * MM, rel=1e-3)


def test_karisik_yuz_ve_bos_duzlem_reddedilir(kure):
    with pytest.raises(cd.DomeCaseError, match='sınıflandırılamadı'):
        cd.pressurised_mesh(kure, 'SPH', wet=lambda C: C[:, 0] < 25e-3,
                            planes=DUZLEM, h_max_m=6 * MM, n_through=1)
    with pytest.raises(cd.DomeCaseError, match='düzlemde CAD yüzü yok'):
        cd.pressurised_mesh(
            kure, 'SPH', wet=lambda C: np.linalg.norm(C, axis=1) < 52e-3,
            planes=dict(DUZLEM, UST=(0, 0.030)), h_max_m=6 * MM, n_through=1)


def test_kalin_kure_dengesi():
    """∫σ_θ 2πr dr = p π r_i² (yarım küre dengesi)."""
    r = np.linspace(0.05, 0.08, 4001)
    s = cd.thick_sphere_hoop(3e6, 0.05, 0.08, r)
    y = s * 2 * math.pi * r
    F = float(np.sum((y[1:] + y[:-1]) / 2 * np.diff(r)))
    assert F == pytest.approx(3e6 * math.pi * 0.05**2, rel=1e-6)


def test_dogrusallastirma_ornek_alan(kure):
    """σ = M + B·(1 − 2ξ) alanında zar ve eğilme geri okunur."""
    me = cd.pressurised_mesh(
        kure, 'SPH', wet=lambda C: np.linalg.norm(C, axis=1) < 52e-3,
        planes=DUZLEM, h_max_m=6 * MM, n_through=1)
    from types import SimpleNamespace
    m = SimpleNamespace(nodes=me.nodes, elements=me.elems)
    u = np.array([1.0, 0.0, 0.0])
    e = np.array([0.0, 1e-9, 1e-9])
    N = np.zeros((len(me.nodes), 6))
    x = (me.nodes[:, 0] - 50e-3) / 5e-3               # yalnız eksen üstünde
    N[:, 1] = 100 + 40 * (1 - 2 * x)
    zar, zeg = cd.linearize_nodal(m, N, 50e-3 * u + e, 55e-3 * u + e)
    assert zar == pytest.approx(100, rel=1e-6)
    assert zeg == pytest.approx(140, rel=1e-6)
    assert cd.linearize_nodal(m, N, 40e-3 * u + e, 55e-3 * u + e) is None


@pytest.fixture(scope='module')
def motor():
    from tests.test_cad_plan_v2 import _Yanitlar
    return cd.dome_case_from_engine(_Yanitlar()['liquid'], 'ornek')


def test_motor_kubbesi_step_ve_program(motor, tmp_path):
    """Kendi STEP'i: hacim, tasarım sayıları ve UG-37 defteri."""
    c, ms = motor
    from hrma.analysis.part_manifold import head_stress_per_pa
    assert c.program['stress_pa'] == pytest.approx(c.pressure_pa
                                                   * head_stress_per_pa(
        2e3 * c.radius_m, 1e3 * c.thickness_m))
    assert c.program['ug37_ok'] is True
    y = cd.write_dome_step(c, ms, tmp_path / 'd.step')
    k = step_solids(y)
    assert [q['name'] for q in k] == ['DOME']
    # çeyrek hacim: kubbe + 2 giriş + flanş (delikler ve ortak hacim düşer)
    V = sum(float(abs(trapezoid(*_pappus(ms[i])))) * n for i, n in (
        ('L02', 1),))
    assert 0.25 * V < k[0]['volume_m3'] < 4e-4


def _pappus(m):
    P = np.asarray(m.record['geometry']['profile_rz_mm'], float) * MM
    return math.pi * P[:, 1]**2, P[:, 0]


@pytest.mark.slow
def test_K6_M4_motor_kubbesi_hukmu(motor, tmp_path):
    """Kaba ağ: ağız kenarı UG-32 sayısının üstünde, akmanın altında.

    Tavan ürünün ölçülmüş tavanı (``SOLVER_LIMITS``, 110 349): 60 000 sınamanın
    kendi sınırıydı ve Linux'ta aynı ağ 60 522 bilinmeyenle ona takıldı."""
    c, ms = motor
    y = cd.write_dome_step(c, ms, tmp_path / 'd.step')
    s = cd.solve_dome(c, y, h_max_m=8 * MM, h_min_m=3 * MM, n_through=1,
                      phis=(120, 150, 180), max_dof=110000)['summary']
    assert s['equilibrium_rel_error'] <= 1e-6
    assert s['membrane_max']['membrane_vm_pa'] < c.allowable_pa
    assert s['mb_vs_program_pct'] > 20.0
    assert s['yield_sf_mb'] > 2.0
    assert len(s['scl']) == 3 * 2 * 3


def test_uc_agizli_ya_da_eksik_motor_reddedilir():
    with pytest.raises(cd.DomeCaseError):
        cd.dome_case_from_engine({}, 'bos')


def test_hukum_satiri_iki_soruyu_ayirir():
    a = cd.verdict_row('dome', 78.3e6, 123.4e6, 310e6, 2.5)
    assert a['safe_side'] is False and a['meets_target'] is True
    assert a['difference_pct'] == pytest.approx(57.6, abs=0.1)
    b = cd.verdict_row('plate', 100.4e6, 83.3e6, 310e6, 4.0)
    assert b['safe_side'] is True and b['meets_target'] is False
    assert 'TUTMUYOR' in b['text']['tr'] and 'NOT met' in b['text']['en']
    for q in (float('nan'), 0.0, -1.0):
        with pytest.raises(cd.DomeCaseError):
            cd.verdict_row('dome', 1.0, q, 1.0, 1.0)


def test_M2_elipsoidal_kubbe_zar_kurami():
    """Taban ile kutup arasında üç yer: meridyen gerilmesi ≤ %1. Kürede
    (a = b'ye denk R1 = R2) bağıntı p r_i²/(r_o² − r_i²)'ye iner."""
    from hrma.fea3d.model import (DisplacementBC, MirrorSymmetry, Model3D,
                                  ModelInputs, ModelMeta, PressureLoad, Step)
    from hrma.fea3d.solve3d import solve_static
    from hrma.fea3d.elements_tet10 import elasticity_matrix
    from hrma.fea3d.recovery3d import recover_stresses
    a, t, p, h = 50e-3, 0.5e-3, 1e5, 0.5e-3
    # tepede R1 = R2 = 2a: küre dengesi
    s0 = cd.ellipsoid_membrane(a, t, p, 1e-9)
    assert s0[0] == pytest.approx(p * (2 * a)**2 / ((2 * a + t)**2
                                                    - (2 * a)**2), rel=1e-5)
    assert s0[1] == pytest.approx(s0[0], rel=1e-5)
    me, be = cd.ellipsoid_wedge(a, t, h, 1.5e-3)
    m = Model3D(
        nodes=me.nodes, elements=me.elems, element_type='tet10',
        groups=me.groups, materials={'c': CELIK}, sections={'E_BODY': 'c'},
        steps=(Step('s', 'static', ('p',), ('displacement', 'stress')),),
        meta=ModelMeta(None, None, None), inputs=ModelInputs(None),
        mesh_generator=me.generator, mesh_params=me.params,
        bcs=(DisplacementBC('b', 'N_BASE', (0,)),
             DisplacementBC('s', 'N_Z0', (2,))),
        loads=(PressureLoad('p', 'F_WET', p),),
        mpcs=(MirrorSymmetry('m', 'N_Z1', np.zeros(3), np.array(
            [0.0, -math.sin(be), math.cos(be)])),))
    r = solve_static(m)
    f = recover_stresses(m.nodes, m.elements, r.displacement,
                         elasticity_matrix(CELIK.E, CELIK.nu)[None],
                         np.zeros(m.n_elems, dtype=int), method='average')
    k = np.abs(m.nodes[:, 2]) < 1e-12
    X, S = m.nodes[k], f.nodal[k]
    for oran in (0.45, 0.6, 0.75):
        fi = math.acos(oran)
        n = np.array([-math.sin(fi), 0.5 * math.cos(fi)])
        n /= np.linalg.norm(n)
        te = np.array([-n[1], n[0]])
        d = X[:, :2] - np.array([-a / 2 * math.sin(fi), a * oran])
        s = np.abs(d @ te) < 1.2 * h
        sf = S[s, 0] * te[0]**2 + S[s, 1] * te[1]**2 + 2 * S[s, 3] * te[0] \
            * te[1]
        w = np.column_stack([np.ones(s.sum()), d[s] @ n / t - 0.5,
                             d[s] @ te / t])
        z = np.linalg.lstsq(w, sf, rcond=None)[0][0]
        assert z == pytest.approx(cd.ellipsoid_membrane(a, t, p, a * oran)[
            0], rel=0.01)
