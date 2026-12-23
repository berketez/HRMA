"""MD-2 — montaj titreşimi: M1, M2, M4–M8 (küçük iki parçalı flanşlı boru).

Bantlar ``docs/scofield/raw/OH/V310/montaj-titresim/OLCUT.md``'de, ölçmeden
önce. Gerçek katı örnek motorun sayıları aynı dizindeki ``olcum/`` JSON'ları.
"""

import math

import numpy as np
import pytest

gmsh = pytest.importorskip('gmsh', reason='gmsh kurulu değil: köprü koşamaz')

from hrma.fea3d import binaries, ccx_run                       # noqa: E402
from hrma.fea3d import assembly_modal as am                    # noqa: E402
from hrma.fea3d.benchmarks.modal_ccx import run_modal_ccx      # noqa: E402
from hrma.fea3d.mesh_gmsh import mesh_revolved                 # noqa: E402
from hrma.fea3d.modal3d import solve_modal                     # noqa: E402

_CCX = binaries.probe_ccx(ccx_run.CCX_PATH)
A, B = 'solid_1', 'solid_2'
CIVATA = am.BoltPattern(8, 0.050, 0.008)
BAG = [am.Joint(A, B, 'bolted', CIVATA)]
MAT = {p: am.default_material('steel', p) for p in (A, B)}
MESNET = (A, 0.0)


@pytest.fixture(scope='module')
def step(tmp_path_factory):
    y = tmp_path_factory.mktemp('m') / 'flansli.step'
    gmsh.initialize(interruptible=False)
    gmsh.option.setNumber('General.Terminal', 0)
    try:
        o = gmsh.model.occ
        for x0, xf in ((0, 100), (112, 112)):
            boru = o.addCylinder(x0, 0, 0, 112, 0, 0, 40)
            fl = o.addCylinder(xf, 0, 0, 12, 0, 0, 60)
            ic = o.addCylinder(x0, 0, 0, 112, 0, 0, 34)
            g, _ = o.fuse([(3, boru)], [(3, fl)])
            o.cut(g, [(3, ic)])
        o.synchronize()
        gmsh.write(str(y))
    finally:
        gmsh.finalize()
    return y


@pytest.fixture(scope='module')
def ceyrek(step):
    return mesh_revolved(step, (A, B), h_m=0.028, n_quarter=4,
                         cut_angle_deg=20.0)


@pytest.fixture(scope='module')
def bant(ceyrek):
    return am.joint_band(ceyrek, BAG, MAT, support='free', n_modes=10)


def test_M1_M2_M6_M7_M8_serbest_bant(bant, ceyrek):
    assert bant['n_rigid'] == 6 and bant['label'] == am.UNVERIFIED_LABEL
    f = np.array([[m['frequency_low_hz'], m['frequency_high_hz']]
                  for m in bant['modes']])
    assert f.shape == (10, 2) and np.all(f[:, 0] <= f[:, 1] * (1 + 1e-6))
    assert np.max(1 - f[:, 0] / f[:, 1]) > 0.01       # uçlar gerçekten ayrı
    for s in ('bolt_only', 'bonded'):
        r = bant[s]
        # rijit modlar bütün öteleme kütlesini taşır, esnekler taşımaz
        assert np.allclose(r.effective_mass_ratio[:6, :3].sum(axis=0), 1,
                           atol=1e-6)
        assert np.max(r.effective_mass_ratio[6:, :3]) <= 1e-6
        assert r.label == am.UNVERIFIED_LABEL
    V = math.pi * ((.04 ** 2 - .034 ** 2) * .224 + (.06 ** 2 - .04 ** 2) * .024)
    assert bant['total_mass_kg'] == pytest.approx(MAT[A].rho * V, rel=1e-3)


@pytest.mark.parametrize('baglanti', ['bonded', 'bolt_only'])
@pytest.mark.parametrize('mesnet,n_rijit', [('free', 6), ('gimbal', 2),
                                            ('clamped', 0)])
def test_M5_ceyrek_ve_tam_cember_ayni(step, ceyrek, baglanti, mesnet, n_rijit):
    if mesnet == 'clamped' and baglanti == 'bonded':
        pytest.skip('aynı yol; süre bütçesi')
    tam = mesh_revolved(step, (A, B), h_m=0.028, n_quarter=4,
                        cut_angle_deg=20.0, quadrants=4)
    k = dict(connection=baglanti, support=mesnet, n_modes=10,
             mount=None if mesnet == 'free' else MESNET)
    c = am.assembly_modes(ceyrek, BAG, MAT, **k)
    t = am.assembly_modes(tam, BAG, MAT, **k)
    assert c.n_rigid == t.n_rigid == n_rijit
    assert np.max(np.abs(c.elastic_hz / t.elastic_hz - 1)) <= 1e-6
    # etkin kütle: katlı modlar kendi içinde dönebilir → birikimli toplam
    a = c.effective_mass_ratio.sum(axis=0)
    b = t.effective_mass_ratio.sum(axis=0)
    assert a == pytest.approx(b, abs=1e-5)


@pytest.mark.skipif(_CCX['status'] != 'available',
                    reason=f'CalculiX yok ({_CCX["reason"]})')
def test_M4_calculix_ikinci_yol(ceyrek, tmp_path):
    m = am.build_class_model(ceyrek, BAG, MAT, connection='bolt_only',
                             support='gimbal', mount=MESNET, symmetry='SS')
    _, f, _, _ = run_modal_ccx(m, str(tmp_path), 'montaj', 5)
    r = solve_modal(m, 5)
    assert r.n_rigid == 0
    assert np.max(np.abs(f / r.frequencies_hz - 1)) <= 5e-3


def test_retler(ceyrek):
    with pytest.raises(am.AssemblyModalError, match='türü verilmeyen'):
        am.connect(ceyrek, [], 'bonded')
    with pytest.raises(am.AssemblyModalError, match='iki kez'):
        am.connect(ceyrek, BAG + BAG, 'bonded')
    with pytest.raises(am.AssemblyModalError, match='4\'ün katı'):
        am.BoltPattern(6, 0.05, 0.008)
    with pytest.raises(am.AssemblyModalError, match='düğümü yok'):
        am.connect(ceyrek, [am.Joint(A, B, 'bolted', am.BoltPattern(
            8, 0.050, 1e-5))], 'bolt_only')
    with pytest.raises(am.AssemblyModalError, match='düzleminde yüz yok'):
        am.build_class_model(ceyrek, BAG, MAT, connection='bonded',
                             support='gimbal', mount=(A, 0.05), symmetry='SS')
    with pytest.raises(am.AssemblyModalError, match='hiçbir yerden'):
        am.joint_band(ceyrek, [am.Joint(A, B, 'open')], MAT, support='free',
                      n_modes=4)
    with pytest.raises(am.AssemblyModalError, match='simetri sınıfı ister'):
        am.build_class_model(ceyrek, BAG, MAT, connection='bonded',
                             support='free')


def test_yakinsama_merdiveni_kapisi():
    def m(c, p):
        return am.assembly_ladder([
            {'n_cells': n, 'value': 1000 + c * n ** (-p / 3),
             'solver_ok': True, 'residual_rel': 1e-9}
            for n in (1000, 8000, 64000)])
    iyi, kotu = m(5e5, 4.0), m(5e2, 1.0)
    assert iyi['gate_open'] and iyi['p'] == pytest.approx(4.0, abs=0.01)
    assert iyi['f_ext'] == pytest.approx(1000, rel=1e-6)
    assert not kotu['gate_open']
