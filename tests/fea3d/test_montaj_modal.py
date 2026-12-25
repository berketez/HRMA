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


# ---------------------------------------------------------------------------
# V310 MONTAJ FEA (C6)
# ---------------------------------------------------------------------------
def test_merdiven_h_ile_oran_ve_sistematiklik():
    """İnce cidarda N ~ r²: N^(1/3) oranı 1,3 kapısına takılır, h takılmaz."""
    def m(us, h=True):
        return am.assembly_ladder([dict(
            n_cells=int(1000 * r ** us), value=1000 + 40 * r ** -4.0,
            solver_ok=True, residual_rel=1e-9, **({'h': 1 / r} if h else {}))
            for r in (1.0, 1.5, 2.0)])
    a = m(2)
    assert a['gate_open'] and a['p'] == pytest.approx(4.0, abs=0.02)
    assert a['f_ext'] == pytest.approx(1000.0, abs=0.01)
    assert m(2, h=False)['status3d'] == 'refinement_ratio_low'
    for us in (1.0, 4.0):
        with pytest.raises(am.AssemblyModalError, match='sistematik değil'):
            m(us)


def test_K16_yakinsamayan_mod_yayimlanmaz():
    b = {'modes': [{'order': i, 'frequency_low_hz': 1.0 * i,
                    'frequency_high_hz': 2.0 * i} for i in (1, 2, 3)]}
    r = am.publishable_modes(b, {1: -0.004, 2: 0.034})
    assert [x['status'] for x in r] == ['ok', 'not_converged', 'not_converged']
    assert r[0]['frequency_low_hz'] == 1.0 and r[1]['frequency_high_hz'] is None
    assert all(x['label'] == am.UNVERIFIED_LABEL for x in r)


def test_rijitliksiz_kutle_frekansi_dusurur(ceyrek):
    ek = 0.30
    mat = dict(MAT)
    mat[B] = am.lumped_material(MAT[B], ceyrek.volumes_m3[B], ek, 'cıvatalar')
    k = dict(connection='bonded', support='free', symmetry='SS')
    f = [solve_modal(am.build_class_model(ceyrek, BAG, mm, **k), 4)
         for mm in (MAT, mat)]
    assert 4 * (f[1].total_mass[0] - f[0].total_mass[0]) == pytest.approx(
        ek, rel=1e-6)
    assert np.all(f[1].frequencies_hz[1:] < f[0].frequencies_hz[1:])
    assert 'cıvatalar' in mat[B].source
    with pytest.raises(am.AssemblyModalError):
        am.lumped_material(MAT[B], 1.0, -1.0, 'x')


def test_ic_basinc_zinciri(ceyrek):
    """Statik çözüm → K_σ → izleyen basınç; eksenel bileşke = p·alan."""
    p = 50e5
    # iç silindirler + bir ucun halka alın yüzü (eksenel yük için)
    sec = {A: lambda x, r, nx, nr: nr < -0.9,
           B: lambda x, r, nx, nr: (nr < -0.9) | (nx > 0.9) & (r < 0.041)}
    k = dict(connection='bonded', mount=MESNET, symmetry='SS')
    r = am.pressurized_class_modes(ceyrek, BAG, MAT, pressure_pa=p,
                                   selectors=sec, n_modes=3, **k)
    halka = math.pi * (0.040 ** 2 - 0.034 ** 2)
    assert r['axial_resultant_n'] == pytest.approx(-p * halka, rel=2e-3)
    f0 = solve_modal(am.build_class_model(ceyrek, BAG, MAT, support='clamped',
                                          **k), 3).frequencies_hz
    # iç basınç kabuk modunu yükseltir; izleyen terim daha da yükseltir
    assert r['frequencies_dead_load_hz'][0] > f0[0]
    assert r['frequencies_hz'][0] > r['frequencies_dead_load_hz'][0]
    with pytest.raises(am.AssemblyModalError, match='basınç yüzü bulmadı'):
        am.pressurized_class_modes(ceyrek, BAG, MAT, pressure_pa=p, n_modes=1,
                                   selectors={A: lambda x, r, nx, nr: r < 0},
                                   **k)
    with pytest.raises(am.AssemblyModalError, match='pressure_pa'):
        am.pressurized_class_modes(ceyrek, BAG, MAT, pressure_pa=0.0,
                                   selectors=sec, n_modes=1, **k)


def test_civata_bolgesi_yaricaplari_ag_cizgisi(step):
    """interface_radii: r_b ± R her ağda alın yüzünde düğüm halkasıdır ve
    tutulan bölgenin radyal genişliği ağla değişmez."""
    rr = (0.042, 0.050, 0.058)
    gen = []
    for h, nq in ((0.028, 4), (0.012, 8)):
        rm = mesh_revolved(step, (A, B), h_m=h, n_quarter=nq,
                           cut_angle_deg=20.0, interface_radii={(B, A): rr})
        i = rm.interfaces[(A, B)]
        r = rm.node_xr[i, 1]
        assert all(np.min(np.abs(r - v)) < 1e-9 for v in rr)
        t = CIVATA.inside(r, rm.node_theta[i])
        gen.append(np.ptp(r[t]))
        assert '|'.join((B, A)) in rm.mesh.params['interface_radii']
    assert gen == pytest.approx([0.016, 0.016], abs=1e-9)
    with pytest.raises(Exception, match='bilinmeyen parça'):
        mesh_revolved(step, (A, B), h_m=0.028, n_quarter=4,
                      cut_angle_deg=20.0, interface_radii={('x', A): rr})
