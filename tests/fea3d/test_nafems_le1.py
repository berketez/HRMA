"""NAFEMS LE1 eliptik membran (V3) — RAPOR §A.2 / §A.2b (V308 FEA3D-F2A).

1. kayıt (commit d4f07fa7b): M3 (18, 36, 1) SPR σ_yy(D) ≤ %2 → TUTMADI
(+%24,54). Kök: D, alan köşesindeki tek hücrenin Kuhn (0,0,0) köşesi; kendi
SPR yaması 6 tet, tek hücrelik ikinci derece fit köşede dış değerleniyor
(ZZ sınır kuralı devreye girmiyor). ``recovery3d.py`` bu kartın değil →
DEVİR; kusur ``xfail(strict=True)`` ile kayıtlı (onarılınca XPASS kırmızı
olur, test güncellenir).
2. kayıt (commit 5ecd7eacb, M4 ölçülmeden önce): M4 (27, 54, 1) hacim
ağırlıklı ortalama σ_yy(D) ≤ %2. ÖLÇÜLDÜ: 92,398 MPa (−%0,33); GCI (M2–M4)
converged_asymptotic, p 1,52, GCI %0,83.
"""

import pytest

from hrma.fea3d import gci3d
from hrma.fea3d.benchmarks import nafems_le1 as le1


@pytest.fixture(scope='module')
def merdiven():
    return [le1.solve_level(*n) for n in le1.LADDER_2]


def test_on_kayit_sabitleri():
    assert le1.REF_SIGMA_YY_D == 92.7e6
    assert le1.BAND_REL == 0.02
    assert le1.LADDER == ((8, 16, 1), (12, 24, 1), (18, 36, 1))
    assert le1.ACCEPT_LEVEL == (18, 36, 1)
    assert le1.ACCEPT_QUANTITY == 'sigma_yy_D_spr_Pa'
    assert le1.LADDER_2 == ((12, 24, 1), (18, 36, 1), (27, 54, 1))
    assert le1.ACCEPT_LEVEL_2 == (27, 54, 1)
    assert le1.ACCEPT_QUANTITY_2 == 'sigma_yy_D_avg_Pa'
    assert le1.GCI_DIM == 2
    assert (le1.E, le1.NU, le1.THICKNESS, le1.OUTWARD_TRACTION) == \
        (210.0e9, 0.3, 0.1, 10.0e6)


def test_ikinci_kayit_kabul_bandi(merdiven):
    kabul = merdiven[-1]
    assert tuple(kabul['level']) == le1.ACCEPT_LEVEL_2
    assert kabul['n_dof'] == 53955
    assert kabul['node_D_xyz'] == pytest.approx(list(le1.POINT_D), abs=1e-15)
    s = kabul[le1.ACCEPT_QUANTITY_2]
    assert abs(s / le1.REF_SIGMA_YY_D - 1.0) <= le1.BAND_REL, s


def test_gci_ortalama_kapisi_acik(merdiven):
    g = gci3d.gci_ladder(
        [{'n_cells': s['n_cells_inplane'], 'value': s['sigma_yy_D_avg_Pa'],
          'solver_ok': True, 'residual_rel': s['residual_rel']}
         for s in merdiven], dim=le1.GCI_DIM)
    assert g['status3d'] == 'converged_asymptotic' and g['gate_open'], g
    # Richardson dışdeğeri referansa bant içinde (bilgi: ölçülen +%0,1)
    assert abs(g['f_ext'] / le1.REF_SIGMA_YY_D - 1.0) <= le1.BAND_REL, g


@pytest.mark.xfail(strict=True, reason=(
    'DEVİR recovery3d: SPR tek hücreye sıkışmış köşe yaması (RAPOR §A.2b); '
    '1. kayıt M3 +%24,54'))
def test_birinci_kayit_spr_D(merdiven):
    s = [x for x in merdiven if tuple(x['level']) == le1.ACCEPT_LEVEL][0]
    assert abs(s[le1.ACCEPT_QUANTITY] / le1.REF_SIGMA_YY_D - 1.0) \
        <= le1.BAND_REL
