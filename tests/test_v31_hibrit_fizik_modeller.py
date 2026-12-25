"""Hibrit gerileme modelleri: denklem, geçerlilik kapısı, sözleşme yüzü."""

import math
import pathlib
import sys

import numpy as np
import pytest

from hrma.analysis import hybrid_regression_models as hrm
from hrma.analysis.regression_analysis import RegressionAnalyzer

ROOT = pathlib.Path(__file__).resolve().parents[1]
P = 2.0e6


@pytest.fixture(scope='module')
def flame():
    pytest.importorskip('cantera')
    return hrm.flame_state('htpb', 'n2o', P, 935.0)


@pytest.fixture(scope='module')
def liquefying():
    pytest.importorskip('cantera')
    fl = hrm.flame_state('paraffin', 'gox', 3.0e6, 727.4)
    law = hrm.power_law_for_fuel('paraffin')
    return hrm.entrainment_from_law(fl, 900.0, law, 76.8, 92.2, 0.57, 3.0e6), law


def marxman(flame, **kw):
    return hrm.MarxmanModel(flame, 920.0, 1.812e6, 935.0, **kw)


# --- F1: güç yasası ürünle aynı -------------------------------------------------

@pytest.mark.parametrize('model', [
    hrm.power_law_for_fuel('htpb'), hrm.power_law_for_fuel('htpb', 'proposed'),
    hrm.power_law_for_fuel('paraffin')], ids=lambda m: m.name)
def test_power_law_matches_product_analyzer(model):
    for g in (20.0, 97.0, 350.0):
        ref = RegressionAnalyzer.regression_rate(model.a, model.n, g, flux_mode='ox')['r_dot']
        assert model.rate_m_s(g, 1.3 * g, 0.2, 0.04, P) == pytest.approx(ref, rel=1e-12)


def test_proposed_htpb_pair_equals_evidence_module():
    sys.path.insert(0, str(ROOT / 'tools' / 'hibrit_dogruluk'))
    try:
        from kaynaklar import DORAN_2007_HTPB_N2O as law
    finally:
        sys.path.pop(0)
    assert hrm.HTPB_PROPOSED_A == pytest.approx(law.a_si, rel=1e-12)
    assert hrm.HTPB_PROPOSED_N == law.n


# --- F2: Marxman denklemi --------------------------------------------------------

def test_marxman_reduces_to_classical_form(flame):
    m = marxman(flame, blocking='curve_fit')
    g, x = 140.0, 0.21
    re_x = g * x / flame.viscosity_pa_s
    hand = 0.036 * g * re_x ** -0.2 * m.blowing_number ** 0.23 / 920.0
    assert m.rate_m_s(100.0, g, x, 0.04, P) == pytest.approx(hand, rel=1e-12)


def test_radiation_coupling_matches_published_35_percent():
    assert 100.0 * (float(hrm.radiation_coupling(1.0)) - 1.0) == pytest.approx(35.0, abs=2.0)
    assert float(hrm.radiation_coupling(0.0)) == 1.0


def test_full_blocking_agrees_with_curve_fit_inside_its_band():
    b = np.array([5.0, 10.0, 20.0, 50.0, 100.0])
    ratio = hrm.blocking_ratio(b, 'full') / hrm.blocking_ratio(b, 'curve_fit')
    assert np.all(np.abs(ratio - 1.0) < 0.15)
    assert float(hrm.blocking_ratio(1e-6, 'full')) == pytest.approx(1.0, abs=1e-5)


def test_blowing_number_comes_from_thermochemistry(flame):
    ratio = flame.enthalpy_drop_j_kg / 1.812e6
    hand = (1.0 + (flame.of_flame + 1.0) * ratio) / flame.of_flame
    assert hrm.blowing_number(flame, 1.812e6) == pytest.approx(hand, rel=1e-12)
    assert 3000.0 < flame.temperature_k < 3500.0


def test_gas_radiation_raises_rate_and_grows_with_pressure(flame):
    plain, rad = marxman(flame), marxman(flame, radiation='gas')
    args = (50.0, 55.0, 0.15, 0.03)
    low, high = rad.rate_m_s(*args, 1.0e6), rad.rate_m_s(*args, 4.0e6)
    assert plain.rate_m_s(*args, P) < low < high


def test_marxman_refuses_fuel_without_sourced_surface_data():
    with pytest.raises(hrm.ModelNotEvaluated):
        hrm.marxman_for_propellants('abs', 'n2o', P)


# --- Sıvılaşan yakıt -------------------------------------------------------------

def test_liquefying_model_satisfies_its_own_equations(liquefying):
    model, _ = liquefying
    g, x = 180.0, 0.4
    r_v, r_ent, b_g = (float(v) for v in model.components(g, x, 3.0e6))
    r, melt, fl = r_v + r_ent, model.melt, model.flame
    assert r_ent == pytest.approx(model.a_ent * g ** 3 / r ** 2, rel=1e-9)
    ch0 = 0.03 * (g * x / fl.viscosity_pa_s) ** -0.2
    block = 2.0 / (2.0 + 1.25 * b_g ** 0.75)
    assert b_g * block == pytest.approx(900.0 * r_v / (g * ch0), rel=1e-9)
    rho_g = 3.0e6 * fl.molecular_weight_kg_kmol / (8314.462618 * fl.bulk_temperature_k)
    rough = 1.0 + 14.1 * rho_g ** 0.4 / (
        g ** 0.8 * (fl.bulk_temperature_k / melt.vaporization_temperature_k) ** 0.2)
    ratio = fl.enthalpy_drop_j_kg / melt.gasification
    heat = rough * ch0 * block * g * fl.enthalpy_drop_j_kg * hrm.flame_velocity_ratio(
        fl.of_flame, ratio)
    need = 900.0 * (r_v * melt.gasification + r_ent * (
        melt.total_heat_of_melting + melt.liquid_heating * r_v / r))
    assert need == pytest.approx(heat, rel=1e-8)


def test_entrainment_coefficient_is_declared_as_anchored(liquefying):
    model, law = liquefying
    assert model.rate_m_s(76.8, 92.2, 0.57, 0.1, 3.0e6) == pytest.approx(
        law.rate_m_s(76.8, 92.2, 0.57, 0.1, 3.0e6), rel=1e-6)
    assert 'not an independent constant' in model.a_ent_basis


def test_entrainment_adds_to_pure_vaporization(liquefying):
    model, _ = liquefying
    dry = hrm.LiquefyingFuelModel(model.flame, 900.0, 0.0, model.melt)
    assert dry.rate_m_s(100, 120, 0.4, 0.1, P) < model.rate_m_s(100, 120, 0.4, 0.1, P)


# --- F5: geçerlilik kapısı -------------------------------------------------------

def test_validity_gate_names_the_reason(flame, liquefying):
    law = hrm.power_law_for_fuel('htpb', 'proposed')
    assert law.validity(100, 110, 0.1, 0.04, P) == {'status': 'ok', 'reason': '', 'reasons': []}
    for model, args, code in (
            (law, (5, 6, 0.1, 0.04, P), 'flux_band'),
            (law, (700, 750, 0.1, 0.04, P), 'high_flux'),
            (marxman(flame), (1.0, 1.1, 0.1, 0.04, P), 'not_turbulent'),
            (marxman(flame), (100, 110, 3.0, 0.04, P), 'fully_developed'),
            (marxman(flame, blocking='curve_fit'), (100, 110, 0.1, 0.04, P), 'blowing_number'),
            (marxman(flame, radiation='gas'), (15, 16, 0.1, 0.05, 6e6), 'radiation_dominated'),
            (liquefying[0], (5, 6, 0.2, 0.2, P), 'flux_band'),
            (hrm.PowerLawModel(1e-4, 0.5), (100, 110, 0.1, 0.04, P), 'no_published_band')):
        got = model.validity(*args)
        assert got['status'] != 'ok' and got['reason'] and code in got['reasons']


@pytest.mark.parametrize('bad', [0.0, -1.0, float('nan'), float('inf'), None, 'x'])
def test_non_physical_input_never_returns_a_number(bad):
    law = hrm.power_law_for_fuel('htpb')
    good = [100.0, 110.0, 0.1, 0.04, P]
    for i in range(5):
        args = list(good)
        args[i] = bad
        with pytest.raises(hrm.RegressionInputError):
            law.rate_m_s(*args)
        assert law.validity(*args)['status'] == 'not_evaluated'


def test_high_flux_limit_is_read_from_the_engine():
    from hrma.engines.hybrid_rocket_engine import OX_FLUX_FLOODING_WARN_KG_M2S
    assert hrm.high_flux_limit_kg_m2_s() == OX_FLUX_FLOODING_WARN_KG_M2S
    assert hrm.flux_regime(OX_FLUX_FLOODING_WARN_KG_M2S + 1)['regime'] == 'high_flux'
    assert hrm.flux_regime(80.0, 1.6)['regime'] == 'radiation'
    assert hrm.flux_regime(80.0, 0.2)['regime'] == 'diffusion'


def test_array_and_scalar_faces_agree(flame, liquefying):
    g = np.array([40.0, 90.0, 220.0])
    for model in (hrm.power_law_for_fuel('htpb'), marxman(flame, radiation='gas'),
                  liquefying[0]):
        arr = model.rate_array(g, 1.2 * g, 0.2, 0.05, P)
        one = [model.rate_m_s(v, 1.2 * v, 0.2, 0.05, P) for v in g]
        assert arr == pytest.approx(one, rel=1e-9)
        assert math.isfinite(arr.sum())
