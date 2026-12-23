"""V35 FEA3D-MODAL — CalculiX 2.23 ikinci yolu: modal (M8, M8b, M9b).

Bantlar ``docs/scofield/raw/OH/V35/fea3d-modal/OLCUT.md`` §M ve EK 1–2'de,
ölçmeden önce. ccx yoksa gerekçeli atlama (CI'da kurulu değil).
"""

import numpy as np
import pytest
import scipy.linalg as sla

from hrma.fea3d import binaries, ccx_run
from hrma.fea3d.benchmarks import modal_cases as mc
from hrma.fea3d.benchmarks.modal_ccx import (four_point_mass, read_modal_dat,
                                             render_modal_inp, run_modal_ccx)
from hrma.fea3d.ccx_run import CcxRunError
from hrma.fea3d.modal3d import (prestress_from_result, rigid_body_vectors,
                                solve_modal)
from hrma.fea3d.solve3d import _kisitlar, assemble_model, solve_static

_CCX = binaries.probe_ccx(ccx_run.CCX_PATH)
ccx_gerekli = pytest.mark.skipif(
    _CCX['status'] != 'available',
    reason=f'CalculiX 2.23 bu ortamda yok ({_CCX["reason"]}); ikinci yol '
           'yalnız ccx kurulu makinede koşar')


def test_girdi_metni_ve_okuyucu(tmp_path):
    m = mc.beam_model((2, 1, 1), end_tension=1e6)
    a = render_modal_inp(m, 3)
    assert a.count('*DENSITY') == 1 and '*FREQUENCY\n3\n' in a
    assert '*STATIC' not in a and '*DLOAD' not in a
    b = render_modal_inp(m, 3, prestress_step='statik')
    assert b.index('*STEP, NLGEOM') < b.index('*DLOAD') < \
        b.index('*STEP, PERTURBATION') < b.index('*FREQUENCY')
    y = tmp_path / 'a.dat'
    y.write_text(
        '     E I G E N V A L U E   O U T P U T\n\n MODE NO    EIGENVALUE\n\n'
        '      1   0.4E+01   0.2E+01   0.3183099E+00   0.0E+00\n\n'
        '     E F F E C T I V E   M O D A L   M A S S\n\nMODE NO.   X\n\n'
        '      1   0.1E+01   0.2E+01   0.3E+01   0.4E+01   0.5E+01   0.6E+01'
        '\n\n     T O T A L   E F F E C T I V E   M A S S\n', encoding='ascii')
    w2, f, me = read_modal_dat(str(y))
    assert w2.tolist() == [4.0] and f.tolist() == [0.3183099]
    assert me.tolist() == [[1, 2, 3, 4, 5, 6]]
    y.write_text('yok\n', encoding='ascii')
    with pytest.raises(CcxRunError):
        read_modal_dat(str(y))


@ccx_gerekli
@pytest.mark.parametrize('ad,n_mod', [('kiris', 8), ('plaka', 9)])
def test_M8b_ayni_ayrik_problem(tmp_path, ad, n_mod):
    """ccx C3D10 kütlesi 4 noktalıdır: aynı kütleyle frekans ≤ 1e-5; etkin
    kütle ccx tanımıyla (yalnız serbest DOF), küme toplamında ≤ 1e-4."""
    m = mc.beam_model((12, 2, 2)) if ad == 'kiris' else \
        mc.hard_ss_plate_model((6, 6, 2))
    _, f, me, _ = run_modal_ccx(m, str(tmp_path), ad, n_mod)
    K, M = assemble_model(m)[0], four_point_mass(m)
    s = np.setdiff1d(np.arange(m.n_dof), _kisitlar(m)[0])
    Mf = M[s][:, s].toarray()
    w, V = sla.eigh(K[s][:, s].toarray(), Mf, subset_by_index=[0, n_mod - 1])
    fh = np.sqrt(w) / (2 * np.pi)
    assert np.max(np.abs(f / fh - 1)) <= 1e-5
    R = rigid_body_vectors(m.nodes, (0, 0, 0))[:, :3]
    top = R[:, 0] @ (M @ R[:, 0])
    G = (V.T @ (Mf @ R[s])) ** 2 / top
    kume = np.concatenate([[0], np.cumsum(np.diff(fh) > 1e-4 * fh[1:])])
    for k in range(kume[-1] + 1):
        assert G[kume == k].sum(axis=0) == pytest.approx(
            me[kume == k][:, :3].sum(axis=0) / top, abs=1e-4)


@ccx_gerekli
def test_M8_M9b_urun_cozucusu(tmp_path):
    """Ürün çözücüsü (kesin kütle) ⟷ ccx: ince ağda ≤ 1e-5; ön gerilmeli
    (ölü çekme yükü, NLGEOM + PERTURBATION) ilk 4 mod ≤ 1e-3."""
    m = mc.beam_model((24, 3, 3), end_tension=200e6, dead_load=True)
    _, f, _, _ = run_modal_ccx(m, str(tmp_path), 'M8', 8)
    r = solve_modal(m, 8)
    assert np.max(np.abs(f / r.frequencies_hz - 1)) <= 1e-5
    _, fp, _, _ = run_modal_ccx(m, str(tmp_path), 'M9b', 4,
                                prestress_step='statik')
    rp = solve_modal(m, 4, prestress=prestress_from_result(
        m, solve_static(m)))
    assert np.max(np.abs(fp / rp.frequencies_hz - 1)) <= 1e-3
    assert np.all(rp.frequencies_hz > r.frequencies_hz[:4])
