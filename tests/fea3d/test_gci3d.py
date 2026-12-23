"""gci3d — 3B ağ yakınsama kapısı (V7; V308 FEA3D-F2A kalem 3).

Sınıflama ve GCI sayısı ``hrma.utils.gci`` (tek tanım) ile aynı olmalı;
gci3d yalnız seviye geçerlilik kapısı, asimptotik kapı ve adlı 3B sınıfı
ekler. Gerçek vakalar (LE10 ham tepe divergent, LE1/LE10 D kapısı açık)
``test_nafems_le10.py`` / ``test_nafems_le1.py``'de.
"""

import math

import pytest

from hrma.fea3d import gci3d
from hrma.utils.gci import gci as utils_gci

N = (8000, 1000, 125)          # dim 3 → r = 2, 2


def _sev(vals, n=N, ok=True, res=1e-12):
    return [{'n_cells': a, 'value': v, 'solver_ok': ok, 'residual_rel': res}
            for a, v in zip(n, vals)]


def _dizi(p, f_ext=100.0, c=10.0, r=2.0):
    """f_k = f_ext + c·h_k^p, h = 1, r, r² (ince → kaba)."""
    return [f_ext + c * (r ** k) ** p for k in range(3)]


def test_monoton_p2_kapi_acik_ve_tek_tanim():
    v = _dizi(2.0)
    g = gci3d.gci_ladder(_sev(v))
    assert g['status3d'] == 'converged_asymptotic' and g['gate_open']
    assert g['reason'] is None
    assert g['p'] == pytest.approx(2.0, rel=1e-9)
    assert g['f_ext'] == pytest.approx(100.0, rel=1e-12)
    u = utils_gci(N, v, dim=3)
    assert g['utils'] == u                    # aynı sözlük, ikinci formül yok
    assert g['GCI_fine21'] == u['GCI_fine21']
    assert not g['p_above_formal']


def test_sira_serbest():
    v = _dizi(2.0)
    a = gci3d.gci_ladder(_sev(v))
    b = gci3d.gci_ladder(list(reversed(_sev(v))))
    assert a['GCI_fine21'] == b['GCI_fine21'] and a['n_cells'] == b['n_cells']


def test_asimptotik_degil():
    g = gci3d.gci_ladder(_sev(_dizi(0.6)))
    assert g['status3d'] == 'not_asymptotic' and not g['gate_open']
    assert g['p'] == pytest.approx(0.6, rel=1e-9)
    assert 'asimptotik' in g['reason']


def test_esik_tam_sinirda_acik():
    """p = P_MIN_FRACTION·p_formel (1,0) kapıyı açar (≥)."""
    g = gci3d.gci_ladder(_sev(_dizi(1.0)))
    assert g['p'] == pytest.approx(1.0, rel=1e-9)
    assert g['p_min'] == 1.0
    # sayısal p 1,0'ın bir ulp altına düşebilir: eşik kuralı p ≥ p_min
    assert g['gate_open'] == (g['p'] >= g['p_min'])


def test_salinimli_ve_iraksayan():
    g = gci3d.gci_ladder(_sev([100.0, 101.0, 99.5]))
    assert g['status3d'] == 'not_monotonic' and not g['gate_open']
    g = gci3d.gci_ladder(_sev([100.0, 95.0, 93.0]))       # farklar büyüyor
    assert g['status3d'] == 'divergent' and not g['gate_open']
    g = gci3d.gci_ladder(_sev([100.0, 80.0, 90.0]))       # |R| ≥ 1 salınım
    assert g['status3d'] == 'divergent'
    assert 'GCI_fine21' not in g


def test_dejenere_ve_esit_fark():
    g = gci3d.gci_ladder(_sev([5.0, 5.0, 6.0]))
    assert g['status3d'] == 'degenerate' and not g['gate_open']
    g = gci3d.gci_ladder(_sev([100.0, 101.0, 102.0]))     # r eşit, p = 0
    assert g['status3d'] == 'equal_differences' and not g['gate_open']


def test_inceltme_orani_dusuk():
    n = (1000, 800, 600)                                  # r < 1,3
    g = gci3d.gci_ladder(_sev([100.0, 100.5, 101.2], n=n))
    assert g['status3d'] == 'refinement_ratio_low' and not g['gate_open']


@pytest.mark.parametrize('bozuk', [
    {'solver_ok': False}, {'solver_ok': None}, {'residual_rel': None},
    {'residual_rel': float('nan')}, {'residual_rel': True}])
def test_seviye_gecersiz(bozuk):
    s = _sev(_dizi(2.0))
    s[1].update(bozuk)
    g = gci3d.gci_ladder(s)
    assert g['status3d'] == 'level_invalid' and not g['gate_open']
    assert g['level_problems'][0]['level'] == 1


@pytest.mark.parametrize('girdi', [
    _sev(_dizi(2.0))[:2],
    [{'n_cells': 10.5, 'value': 1.0}] * 3,
    _sev([1.0, float('nan'), 2.0]),
    _sev([1.0, 2.0, 3.0], n=(10, 10, 5)),
])
def test_bicim_hatasi(girdi):
    with pytest.raises(gci3d.GCI3DError):
        gci3d.gci_ladder(girdi)


def test_bilinmeyen_nicelik_turu():
    with pytest.raises(gci3d.GCI3DError):
        gci3d.gci_ladder(_sev(_dizi(2.0)), quantity_kind='uydurma')


def test_sabitler():
    assert gci3d.P_FORMAL_BY_KIND == {'stress_tet10': 2.0}
    assert gci3d.P_MIN_FRACTION == 0.5
    assert gci3d.GATE_OPEN_STATUS in gci3d.STATUS3D
    assert math.isclose(gci3d.P_MIN_FRACTION * 2.0, 1.0)


def test_dim_beyani():
    """Düzlem içi inceltilen dilim (LE1) dim = 2 beyan eder: N oranı 4 →
    r = 2 ve p = 2; dim yok sayılıp 3 alınırsa p = 3 olurdu."""
    n2 = (6400, 1600, 400)
    g = gci3d.gci_ladder(_sev(_dizi(2.0), n=n2), dim=2)
    assert g['utils']['r21'] == pytest.approx(2.0, rel=1e-12)
    assert g['p'] == pytest.approx(2.0, rel=1e-9) and g['dim'] == 2
    g3 = gci3d.gci_ladder(_sev(_dizi(2.0), n=n2), dim=3)
    assert g3['p'] == pytest.approx(3.0, rel=1e-9)
