"""Port yürüyüşü: kütle kapanışı, düzgün sınır, kapalı form, ağ, çok port."""

import math

import numpy as np
import pytest

from hrma.analysis import hybrid_port_march as hpm
from hrma.analysis import hybrid_regression_models as hrm
from hrma.analysis.regression_analysis import RegressionAnalyzer

RHO = 920.0
P = 2.0e6
MU = 7.0e-5


def run(port_set, model, length=0.5, mdot=0.6, t=8.0, **kw):
    kw.setdefault('validity_gate', 'warn')
    kw.setdefault('chamber_pressure_pa', None if 'c_star_fn' in kw else P)
    return hpm.march_hybrid_port(port_set, length, mdot, t, RHO, model, **kw)


def total_flux_law(a=1.17e-4, n=0.62):
    return hrm.PowerLawModel(a, n, 'total_flux', flux_basis='total',
                             flux_band_kg_m2_s=(1.0, 5000.0))


class ScalarSquarePort:
    """Sözleşme arayüzünün yalnız SKALER çalışan bir örneği (ofset portu gibi)."""

    name, count, web_max_m = 'square', 1, 0.012

    def __init__(self, side=0.04):
        self.side = side

    def perimeter_m(self, w):
        w = float(w)
        return 4.0 * self.side + 2.0 * math.pi * w

    def area_m2(self, w):
        w = float(w)
        return self.side ** 2 + 4.0 * self.side * w + math.pi * w ** 2

    def hydraulic_diameter_m(self, w):
        return 4.0 * self.area_m2(w) / self.perimeter_m(w)


class ScalarPortSet:
    outer_diameter_m = 0.09

    def __init__(self):
        self.ports = [ScalarSquarePort()]

    def residual_area_m2(self):
        p = self.ports[0]
        return 0.25 * math.pi * self.outer_diameter_m ** 2 - p.area_m2(p.web_max_m)


FOUR_PLUS_ONE = hpm.CircularPortSet(
    [hpm.CircularPort(0.020, 0.010, 4, 'outer'), hpm.CircularPort(0.040, 0.015, 1, 'centre')],
    0.12)


# --- Y1: kütle kapanışı ----------------------------------------------------------

@pytest.mark.parametrize('ports,model,t,extra', [
    (hpm.single_circular_port(0.05, 0.20), hrm.power_law_for_fuel('htpb'), 8.0, {}),
    (hpm.single_circular_port(0.05, 0.20), total_flux_law(), 8.0, {}),
    (hpm.single_circular_port(0.05, 0.062), total_flux_law(), 12.0, {}),       # yanma sonu
    (FOUR_PLUS_ONE, hrm.power_law_for_fuel('htpb', 'proposed'), 9.0, {'viscosity_pa_s': MU}),
    (ScalarPortSet(), total_flux_law(), 6.0, {}),
], ids=['tek', 'toplam_aki', 'yanma_sonu', 'cok_port', 'skaler_port'])
def test_fuel_mass_closes(ports, model, t, extra):
    res = run(ports, model, t=t, **extra)
    assert res['status'] == 'ok'
    assert res['mass_closure_rel'] <= 1e-10
    assert res['fuel_burned_kg'] + res['fuel_remaining_kg'] == pytest.approx(
        res['fuel_initial_kg'], rel=1e-10)
    assert res['port_set_area_gap_rel'] < 1e-9 or ports is FOUR_PLUS_ONE


def test_helical_path_ratio_enters_the_fuel_ledger():
    """Helisel port: çevre eksen metresi başına, akış kesiti dik; hacim = kesit x yol oranı."""
    class Helix(hpm.CircularPort):
        path_ratio = 1.4

        def perimeter_m(self, w):
            return 1.4 * super().perimeter_m(w)

    straight = run(hpm.CircularPortSet([hpm.CircularPort(0.03, 0.02)], 0.2),
                   hrm.power_law_for_fuel('htpb'), t=3.0)
    ports = hpm.CircularPortSet([Helix(0.03, 0.02)], 0.2)
    helix = run(ports, hrm.power_law_for_fuel('htpb'), t=3.0)
    assert helix['mass_closure_rel'] <= 1e-10
    assert helix['fuel_burned_kg'] == pytest.approx(1.4 * straight['fuel_burned_kg'], rel=1e-9)
    assert helix['fuel_flow_scheme_error_rel'] < 1e-4


def test_published_fuel_flow_integrates_to_burned_mass():
    """Bağımsız kontrol: yayımlanan ṁ_f(t) serisi, geometriden eksilen yakıtı vermeli."""
    res = run(hpm.single_circular_port(0.05, 0.20), total_flux_law(), n_steps=400)
    flow, t = res['mdot_fuel_kg_s'], res['time_s']
    integral = float(np.sum(0.5 * (flow[1:] + flow[:-1]) * np.diff(t)))
    assert integral == pytest.approx(res['fuel_burned_kg'], rel=2e-5)
    assert res['fuel_flow_scheme_error_rel'] < 1e-5


# --- Y2: düzgün sınır ------------------------------------------------------------

@pytest.mark.parametrize('pair', ['product', 'proposed'])
def test_uniform_limit_matches_product_average(pair):
    model = hrm.power_law_for_fuel('htpb', pair)
    ref = RegressionAnalyzer().analyze_regression_vs_time({
        'fuel_type': 'htpb', 'burn_time': 10.0, 'mdot_ox': 0.7,
        'port_diameter_initial': 0.05, 'grain_length': 0.5,
        'regression_a': model.a, 'regression_n': model.n})
    assert ref['parameters'] == {'a': model.a, 'n': model.n}
    res = run(hpm.single_circular_port(0.05, 0.25), model, mdot=0.7, t=10.0)
    d = res['ports'][0]['hydraulic_diameter_mm'][-1]
    assert np.ptp(d) < 1e-9
    assert d[0] == pytest.approx(ref['port_diameter'][-1], rel=1e-3)
    assert hpm.space_time_average_rate_m_s(res) == pytest.approx(
        (ref['port_diameter'][-1] - 50.0) / 2.0e4, rel=1e-3)


# --- Y3: Karabeyoglu 2007 uzay ortalaması ----------------------------------------

@pytest.mark.parametrize('mdot', [0.15, 0.4, 1.5])
def test_space_average_matches_karabeyoglu_2007(mdot):
    """r = a·G_t^n için dG/dx = (4ρa/D)·G^n'nin kapalı çözümü (JPP 23(4), Eş. 8-15, m = 0)."""
    a, n, d, length = 1.17e-4, 0.62, 0.05, 0.8
    g0 = mdot / (0.25 * math.pi * d ** 2)
    g_exit = (g0 ** (1 - n) + (1 - n) * 4 * RHO * a / d * length) ** (1 / (1 - n))
    exact = (g_exit - g0) * d / (4 * RHO * length)
    res = run(hpm.single_circular_port(d, 0.2), total_flux_law(a, n), length=length,
              mdot=mdot, t=1e-3, n_cells=200, n_steps=2)
    got = 1e-3 * float(np.mean(res['ports'][0]['regression_rate_mm_s'][0]))
    assert got == pytest.approx(exact, rel=1e-3)
    of = mdot / (RHO * math.pi * d * length * exact)
    assert res['of_exit'][0] == pytest.approx(of, rel=1e-3)


@pytest.mark.parametrize('of', [1.5, 3.5, 6.0])
def test_local_law_reproduces_its_parent_average(of):
    """Yerel G_total yasası, çapalandığı O/F'de yayımlanan ortalamayı geri vermeli."""
    law = hrm.power_law_for_fuel('htpb', 'proposed')
    d, mdot = 0.05, 0.3
    mean = law.rate_m_s(mdot / (0.25 * math.pi * d ** 2), 1.0, 1.0, d, P)
    length = mdot / of / (RHO * math.pi * d * mean)
    res = run(hpm.single_circular_port(d, 0.2), hrm.local_law_from_average(law, of),
              length=length, mdot=mdot, t=1e-3, n_cells=200, n_steps=2)
    rate = res['ports'][0]['regression_rate_mm_s'][0]
    assert 1e-3 * float(np.mean(rate)) == pytest.approx(mean, rel=1e-3)
    assert np.all(np.diff(rate) > 0.0)


# --- Y4: ağ yakınsaması ----------------------------------------------------------

def test_grid_refinement_changes_results_below_1e3():
    ports = hpm.single_circular_port(0.05, 0.20)
    coarse = run(ports, total_flux_law(), n_cells=100, n_steps=200)
    fine = run(ports, total_flux_law(), n_cells=200, n_steps=400)
    d = [math.sqrt(np.mean(r['ports'][0]['hydraulic_diameter_mm'][-1] ** 2))
         for r in (coarse, fine)]
    assert d[0] == pytest.approx(d[1], rel=1e-3)
    assert coarse['of_exit'][-1] == pytest.approx(fine['of_exit'][-1], rel=1e-3)
    assert coarse['fuel_remaining_kg'] == pytest.approx(fine['fuel_remaining_kg'], rel=1e-3)


# --- Y5: çok port ----------------------------------------------------------------

def test_identical_port_groups_share_flow_equally():
    twin = hpm.CircularPortSet([hpm.CircularPort(0.03, 0.01, 2, 'a'),
                                hpm.CircularPort(0.03, 0.01, 3, 'b')], 0.14)
    res = run(twin, total_flux_law(), viscosity_pa_s=MU, t=3.0, n_steps=30)
    a, b = (p['mdot_ox_kg_s'] for p in res['ports'])
    assert a == pytest.approx(b, rel=1e-9)
    assert a == pytest.approx(np.full_like(a, 0.6 / 5.0), rel=1e-9)


def test_unequal_ports_reach_equal_pressure_drop():
    res = run(FOUR_PLUS_ONE, total_flux_law(), viscosity_pa_s=MU, t=4.0, n_steps=40)
    assert res['pressure_drop_spread_rel'] <= 1e-6
    total = sum(p['count'] * p['mdot_ox_kg_s'] for p in res['ports'])
    assert total == pytest.approx(res['mdot_ox_kg_s'], rel=1e-12)
    outer, centre = (p['oxidizer_flux_kg_m2_s'][0][0] for p in res['ports'])
    assert outer < centre  # dar port daha çok dirençli: akısı düşük


def test_multi_port_requires_viscosity():
    with pytest.raises(hrm.RegressionInputError):
        run(FOUR_PLUS_ONE, total_flux_law())


# --- Yerel çıktı ve yanma sonu ---------------------------------------------------

def test_local_of_falls_downstream_and_exit_matches_balance():
    res = run(hpm.single_circular_port(0.05, 0.20), total_flux_law())
    of = res['ports'][0]['of_local']
    assert np.all(np.diff(of, axis=1) < 0.0)
    assert of[:, -1] == pytest.approx(res['of_exit'], rel=1e-12)


def test_uneven_burnout_leaves_reported_fuel():
    ports = hpm.single_circular_port(0.05, 0.062)
    full = run(ports, total_flux_law(), t=4.0, n_steps=400)
    first, last = full['web_burnout_first_s'], full['web_burnout_last_s']
    assert first < last
    cut = 0.5 * (first + last)
    res = run(ports, total_flux_law(), t=cut, n_steps=400)
    port = res['ports'][0]
    done = np.isfinite(port['burnout_time_s'])
    assert 0 < done.sum() < done.size          # kuyruk önce biter
    assert done[-1] and not done[0]
    assert res['web_burnout_first_s'] == pytest.approx(first, abs=0.01)
    assert res['web_burnout_last_s'] is None
    assert res['fuel_unburned_web_kg'] > 0.0
    after = port['regression_rate_mm_s'][-1]
    assert np.all(after[port['web_burned_mm'][-1] >= port['web_max_mm']] == 0.0)


def test_fuel_exhaustion_stops_instead_of_extrapolating():
    res = run(hpm.single_circular_port(0.05, 0.056), total_flux_law(), t=20.0)
    assert res['fuel_exhausted_s'] is not None and res['fuel_exhausted_s'] < 20.0
    assert res['fuel_remaining_kg'] == pytest.approx(res['fuel_sliver_kg'], abs=1e-12)
    assert math.isinf(res['of_exit'][-1])


# --- Basınç kapanışı ve kapılar --------------------------------------------------

def test_chamber_pressure_closes_on_the_nozzle():
    a_t, cd, eta = 7.0e-4, 0.98, 0.9
    res = run(hpm.single_circular_port(0.05, 0.20), total_flux_law(), t=2.0, n_steps=20,
              c_star_fn=lambda of, p: 1500.0 + 5.0 * of, c_star_efficiency=eta,
              throat_area_m2=a_t, discharge_coefficient=cd)
    m = res['mdot_ox_kg_s'] + res['mdot_fuel_kg_s']
    hand = m * eta * (1500.0 + 5.0 * res['of_exit']) / (cd * a_t)
    assert res['chamber_pressure_pa'] == pytest.approx(hand, rel=1e-8)
    assert res['chamber_pressure_status'] == 'ok'


def test_out_of_band_model_is_rejected_without_numbers():
    res = run(hpm.single_circular_port(0.05, 0.20), hrm.power_law_for_fuel('htpb'),
              mdot=2.0, validity_gate='reject')
    assert res['status'] == 'rejected'
    assert res['validity']['fraction_out'] > 0.0 and res['warnings'][0]['severity'] == 'critical'
    assert 'ports' not in res and 'fuel_burned_kg' not in res


@pytest.mark.parametrize('field,value', [
    ('length', 0.0), ('mdot', -1.0), ('t', float('nan'))])
def test_bad_scalars_are_refused(field, value):
    with pytest.raises(hrm.RegressionInputError):
        run(hpm.single_circular_port(0.05, 0.2), total_flux_law(), **{field: value})


def test_missing_pressure_is_refused():
    with pytest.raises(hrm.RegressionInputError):
        run(hpm.single_circular_port(0.05, 0.2), total_flux_law(), chamber_pressure_pa=None)
