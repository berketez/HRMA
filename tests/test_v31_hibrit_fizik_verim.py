"""Yanma verimi: karışma hesabı, bırak-bir-kampanya hükmü ve band."""

import pathlib
import statistics as st
import sys

import numpy as np
import pytest

from hrma.analysis import hybrid_combustion_efficiency as hce
from hrma.analysis.hybrid_regression_models import RegressionInputError

TOOLS = pathlib.Path(__file__).resolve().parents[1] / 'tools' / 'hibrit_fizik'


def flat(_z):
    return 1500.0


def peaked(z):
    """Stokiyometride tepe yapan, iki uçta düşen temsili c*(Z) (yalnız test işlevi)."""
    return 600.0 + 1000.0 * min(z / 0.13, (1.0 - z) / 0.87)


BASE = dict(mdot_ox_kg_s=0.1, mdot_fuel_kg_s=0.025, port_diameter_m=0.035,
            port_length_m=0.25, viscosity_pa_s=7e-5)


# --- Karışma hesabı --------------------------------------------------------------

def test_fuel_is_conserved_by_the_radial_march():
    out = hce.mixing_efficiency(**BASE, c_star_of_z=peaked, post_chamber_diameter_m=0.07,
                                post_chamber_length_m=0.05)
    assert out['mass_balance_rel'] < 1e-10
    z, mdot = hce._march_mixture(np.zeros(40), 0.1, 0.025, 0.035, 0.25, 7e-5, 100)
    assert mdot == pytest.approx(0.125, rel=1e-12)
    assert float(np.mean(z)) == pytest.approx(0.2, rel=1e-10)
    assert np.all(np.diff(z) > 0.0)            # yakıt duvarda zengin


def test_constant_c_star_gives_unit_efficiency():
    assert hce.mixing_efficiency(**BASE, c_star_of_z=flat)['eta_mixing'] == pytest.approx(
        1.0, abs=1e-12)


def test_longer_port_and_post_chamber_mix_better():
    short = hce.mixing_efficiency(**BASE, c_star_of_z=peaked)
    longer = hce.mixing_efficiency(**{**BASE, 'port_length_m': 1.0}, c_star_of_z=peaked)
    post = hce.mixing_efficiency(**BASE, c_star_of_z=peaked, post_chamber_diameter_m=0.035,
                                 post_chamber_length_m=0.5)
    assert short['segregation'] > longer['segregation'] > 0.0
    assert short['segregation'] > post['segregation']
    assert short['eta_mixing'] < post['eta_mixing'] <= 1.0 + 1e-12
    assert short['post_chamber_status'] == 'not_evaluated'


def test_grid_refinement_is_small(monkeypatch):
    coarse = hce.mixing_efficiency(**BASE, c_star_of_z=peaked)['eta_mixing']
    monkeypatch.setattr(hce, 'RADIAL_CELLS', 80)
    monkeypatch.setattr(hce, 'AXIAL_STEPS', 480)
    fine = hce.mixing_efficiency(**BASE, c_star_of_z=peaked)['eta_mixing']
    assert abs(coarse - fine) < 0.01


@pytest.mark.parametrize('field', sorted(BASE))
def test_mixing_refuses_non_physical_input(field):
    with pytest.raises(RegressionInputError):
        hce.mixing_efficiency(**{**BASE, field: -1.0}, c_star_of_z=flat)


def test_residence_time_is_ideal_gas():
    assert hce.residence_time_s(2e6, 1e-3, 0.5, 3000.0, 25.0) == pytest.approx(
        2e6 * 25.0 / (8314.462618 * 3000.0) * 1e-3 / 0.5, rel=1e-12)


# --- Band ------------------------------------------------------------------------

def test_band_uses_campaigns_not_tests():
    groups = {'a': [0.90] * 50, 'b': [0.80], 'c': [0.85]}
    band = hce.predictive_band(groups)
    assert band['center'] == pytest.approx(0.85) and band['n_campaigns'] == 3
    assert hce.predictive_band({'a': [0.9, 0.8]})['status'] == 'not_evaluated'


def test_published_band_offers_no_point_value():
    band = hce.efficiency_band()
    assert hce.POINT_MODEL_ACCEPTED is False
    assert band['point_value'] is None and band['point_value_status'].startswith('rejected')
    assert 0.6 < band['low'] < band['center'] < band['high_physical'] <= 1.0


@pytest.fixture(scope='module')
def exam():
    pytest.importorskip('cantera')
    for name in ('kayitlar', 'cstar', 'verim_sinavi'):
        sys.modules.pop(name, None)
    sys.path.insert(0, str(TOOLS))
    try:
        import verim_sinavi
        rows = verim_sinavi.efficiency_cases()
    finally:
        sys.path.remove(str(TOOLS))
    return verim_sinavi, rows


def test_measured_campaign_table_is_recomputed_from_records(exam):
    _, rows = exam
    groups = {}
    for r in rows:
        groups.setdefault(r['campaign'], []).append(r['eta'])
    assert set(groups) == set(hce.MEASURED_CAMPAIGNS)
    for name, (median, sd, n) in hce.MEASURED_CAMPAIGNS.items():
        assert len(groups[name]) == n
        assert st.median(groups[name]) == pytest.approx(median, abs=6e-5)
        if sd is not None:
            assert st.stdev(groups[name]) == pytest.approx(sd, abs=6e-5)


def test_leave_one_campaign_out_verdict(exam):
    """Hüküm sayılardan yeniden çıkar: hiçbir aday V1'i geçmiyor, bayrak da öyle diyor."""
    module, rows = exam
    verdicts = module.verdicts(module.leave_one_campaign_out(rows))
    assert not any(v['accepted'] for v in verdicts.values())
    assert hce.POINT_MODEL_ACCEPTED is any(v['accepted'] for v in verdicts.values())
    # Yön bilgisi: ayar sabitsiz karışma hesabı sabit medyandan iyi, ama ±%5'i aşıyor.
    assert verdicts['M1']['mean_medape'] < verdicts['M0']['mean_medape']
    assert verdicts['M1']['worst_bias'] > 5.0


def test_held_out_campaign_never_enters_its_own_fit(exam):
    module, rows = exam
    spoiled = [dict(r, eta=r['eta'] * (0.5 if r['campaign'] == 'cardillo2023' else 1.0))
               for r in rows]
    before = module._predictors([r for r in rows if r['campaign'] != 'cardillo2023'])
    after = module._predictors([r for r in spoiled if r['campaign'] != 'cardillo2023'])
    probe = next(r for r in rows if r['campaign'] == 'cardillo2023')
    for name in before:
        assert before[name](probe) == after[name](probe)
