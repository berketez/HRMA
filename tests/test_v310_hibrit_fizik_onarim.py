"""C11 hibrit fizik onarımı: verim bandı, akı hükmü, web dayanımı, bırakılan web, kuyruk.

Ölçütler: ``docs/scofield/raw/OH/V310/hibrit-fizik-onarim/KABUL_OLCUTU.md`` K1-K13.
"""

import json
import math
import pathlib
import sys

import numpy as np
import pytest
from scipy.integrate import solve_bvp, trapezoid

from hrma.analysis import hybrid_combustion_efficiency as hce
from hrma.analysis import hybrid_grain_sizing as hgs
from hrma.analysis import hybrid_regression_models as hrm
from hrma.analysis import hybrid_web_strength as hws
from hrma.data.propellant_database import (HTPB_RETIRED_REGRESSION_PAIR,
                                           HYBRID_REGRESSION_COEFFICIENTS)

TOOLS = pathlib.Path(__file__).resolve().parents[1] / 'tools' / 'hibrit_fizik'
REQ = dict(oxidizer_flow_kg_s=1.25, of_ratio=6.0, burn_time_s=10.0,
           initial_flux_kg_m2_s=250.0, flux_limit_kg_m2_s=600.0,
           fuel_density_kg_m3=920.0, l_over_d_max=10.0, thrust_n=3000.0)
LAW = hgs.HTPB_LAWS[0]
WAGON = ('wagon_wheel', dict(count=6, fillet_radius_m=3e-3, center_port_ratio=0))
RING = ('circular_ring', dict(count=6, center_port_ratio=1.0))
DOUBLE_D = ('double_d', dict(fillet_radius_m=3e-3))
STAR = ('star', dict(points=6, valley_ratio=0.5, fillet_ratio=0.06))
HELIX = ('helical', dict(starts=1, helix_radius_ratio=1.2, pitch_ratio=3.0))
LOAD = dict(pressure_pa=30e5, gas_temperature_k=3300.0, molecular_weight_kg_kmol=27.7,
            viscosity_pa_s=6.9e-5)


def sized(shape, residual=1e-3, **kw):
    return hgs.size_grain(*shape, hgs.GrainRequirement(**dict(REQ, residual_web_m=residual)),
                          LAW, **kw)


# --- Verim bandı (K1, K2) -------------------------------------------------------

@pytest.fixture(scope='module')
def efficiency():
    sys.path.insert(0, str(TOOLS))
    try:
        import verim_onarim
        yield verim_onarim, verim_onarim.rows()
    finally:
        sys.path.remove(str(TOOLS))


def test_blind_campaign_is_covered_by_the_old_six(efficiency):
    vo, data = efficiency
    old = sorted({r['campaign'] for r in data} - {vo.NEW})
    assert len(old) == 6
    mixed = vo.held_out(data, vo.NEW, *vo.CANDIDATES['A1 karışma'], old)
    fixed = vo.held_out(data, vo.NEW, *vo.CANDIDATES['A0 sabit'], old)
    assert mixed['n'] == 9 and mixed['kapsama'] >= 0.8
    assert mixed['yarı genişlik'] <= fixed['yarı genişlik']


def test_adopted_band_covers_every_left_out_campaign(efficiency):
    vo, data = efficiency
    names = sorted({r['campaign'] for r in data})
    cells = [vo.held_out(data, n, *vo.CANDIDATES['A9 karışma+G_ox']) for n in names]
    fixed = [vo.held_out(data, n, *vo.CANDIDATES['A0 sabit']) for n in names]
    assert len(cells) == 7 and min(c['kapsama'] for c in cells) >= 0.8
    assert min(c['kapsama'] for c in fixed) < 0.5            # bugünkü band Rezaei'de kalıyor
    assert np.mean([c['yarı genişlik'] for c in cells]) < np.mean(
        [c['yarı genişlik'] for c in fixed])


def test_band_constants_come_from_the_records(efficiency):
    vo, data = efficiency
    sub = vo.usable(data, True, 'Gox')
    a, b = vo.fit(sub, True, 'Gox')
    assert (a, b) == (pytest.approx(hce.MIXING_BAND_A, rel=1e-6),
                      pytest.approx(hce.MIXING_BAND_B, rel=1e-6))
    for name, (median, sd, n) in hce.MIXING_CAMPAIGNS.items():
        v = [r['eta'] / (r['eta_mix'] * math.exp(a + b * math.log(r['Gox'])))
             for r in sub if r['campaign'] == name]
        assert len(v) == n and float(np.median(v)) == pytest.approx(median, abs=1e-5)
        if sd is not None:
            assert float(np.std(v, ddof=1)) == pytest.approx(sd, abs=1e-5)
    for field, key in (('eta_mix', 'eta_mixing'), ('Gox', 'oxidizer_flux_kg_m2_s')):
        lo, hi = hce.MIXING_BAND_RANGES[key]
        values = [r[field] for r in sub]
        assert lo == pytest.approx(min(values), rel=0.02)
        assert hi == pytest.approx(max(values), rel=0.02)


def test_band_has_no_point_value_and_stops_outside_the_records():
    band = hce.mixing_centred_band(0.83, 190.0)
    assert band['status'] == 'ok' and band['point_value'] is None
    assert band['low'] < 0.83 < band['high'] and band['high_physical'] <= 1.0
    far = hce.mixing_centred_band(0.83, 1500.0)
    assert far['status'] == 'out_of_range' and far['low'] is None and '801' in far['basis']
    with pytest.raises(hrm.RegressionInputError):
        hce.mixing_centred_band(float('nan'), 190.0)


MOTOR = dict(mdot_ox_kg_s=1.25, mdot_fuel_kg_s=0.208, port_diameter_initial_m=0.0798,
             port_diameter_final_m=0.1032, grain_length_m=0.663, chamber_diameter_m=0.1032,
             post_chamber_length_m=0.031, oxidizer_key='n2o')


def test_product_block_agrees_with_the_record_table_and_places_the_efficiency(efficiency):
    from cstar import CStar
    table = CStar('htpb-n2o-liquid')
    block = hce.combustion_efficiency_block(
        c_star_of_ratio=lambda of: table(of, 30e5), eta_c_star_used=0.89, **MOTOR)
    fine = hce.mixing_efficiency(1.25, 0.208, 0.0915, 0.663, hce.DEFAULT_VISCOSITY_PA_S,
                                 lambda z: table.of_z(z, 30e5), 0.1032, 0.031)
    assert block['eta_mixing'] == pytest.approx(fine['eta_mixing'], abs=5e-3)
    assert block['status'] == 'ok' and block['position'] == 'inside' and not block['warnings']
    assert block['eta_mixing_status'] == 'diagnostic' and block['point_value'] is None
    low = hce.combustion_efficiency_block(c_star_of_ratio=lambda of: table(of, 30e5),
                                          eta_c_star_used=0.6, **MOTOR)
    assert low['position'] == 'below'
    w = low['warnings'][0]
    assert '{' not in w['fallback'].format(**w['params'])
    json.dumps(low, allow_nan=False)


def test_product_block_refuses_an_oxidizer_without_sourced_cold_gas():
    block = hce.combustion_efficiency_block(c_star_of_ratio=lambda of: 1500.0,
                                            **dict(MOTOR, oxidizer_key='h2o2'))
    assert block['status'] == 'not_evaluated' and block['low'] is None and 'h2o2' in block['reason']


# --- Akı bandı (K8) --------------------------------------------------------------

@pytest.mark.parametrize('flux, status', [(259.0, 'ok'), (260.0, 'extrapolated'),
                                          (600.0, 'extrapolated'), (601.0, 'rejected')])
def test_htpb_flux_thresholds(flux, status):
    out = hrm.tested_flux_assessment('htpb', flux, 60.0)
    assert out['status'] == status
    assert bool(out['warnings']) == (status != 'ok')
    for w in out['warnings']:
        text = w['fallback'].format(**w['params'])
        assert '{' not in text and str(round(flux)) in text


def test_flux_assessment_reads_the_tail_of_the_burn_and_unknown_fuels():
    assert hrm.tested_flux_assessment('htpb', 200.0, 20.0)['status'] == 'extrapolated'
    assert hrm.tested_flux_assessment('abs', 200.0, 90.0)['status'] == 'not_evaluated'
    spread = hrm.tested_flux_assessment('htpb', 450.0, 90.0)['slope_spread_pct']
    assert spread == pytest.approx(100 * ((450 / 259) ** (0.773 - 0.347) - 1), rel=1e-9)


# --- Marxman terimleri ve sürüklenme ---------------------------------------------

@pytest.fixture(scope='module')
def flame():
    return hrm.FlameState(3300.0, 8.0e6, 7e-5, 27.7, 0.25, 0.1, 9.0, 2100.0)


def test_default_marxman_is_unchanged_and_pipe_form_matches_the_source(flame):
    m = hrm.MarxmanModel(flame, 920.0, 1.812e6, 935.0)
    b, g, x, d = m.blowing_number, 200.0, 0.2, 0.05
    flat = 0.03 * g * (g * x / 7e-5) ** -0.2 * b * float(hrm.blocking_ratio(b)) / 920.0
    assert m.rate_m_s(150.0, g, x, d, 3e6) == pytest.approx(flat, rel=1e-14)
    assert m.role == 'diagnostic' and hrm.power_law_for_fuel('htpb').role == 'design'
    pipe = hrm.MarxmanModel(flame, 920.0, 1.812e6, 935.0, boundary_layer='pipe',
                            entrance_effect=True)
    re_d = g * d / 7e-5
    hand = (0.021 * re_d ** -0.2 / (935.0 / 2100.0) ** 0.29 * g * (8.0e6 / 1.812e6)
            * 1.03 * (b / 1.22) ** -0.77 / 920.0
            * (1 + 2.0 * re_d ** -0.22 * math.exp(-0.4 * x / d)))
    assert pipe.rate_m_s(150.0, g, x, d, 3e6) == pytest.approx(hand, rel=1e-12)
    assert hrm.pyrolysis_reynolds_exponent('htpb') == pytest.approx(
        -0.005 * 203e3 / (8.314462618 * 935.0) - 0.08, rel=1e-12)


def test_march_says_when_a_diagnostic_model_was_used(flame):
    from hrma.analysis.hybrid_port_march import march_hybrid_port, single_circular_port
    args = (single_circular_port(0.05, 0.1), 0.5, 0.4, 5.0, 920.0)
    kw = dict(n_cells=10, n_steps=10, validity_gate='warn')
    m = hrm.MarxmanModel(flame, 920.0, 1.812e6, 935.0)
    assert march_hybrid_port(*args, m, 3e6, **kw)['model_role'] == 'diagnostic'
    law = hrm.power_law_for_fuel('htpb')
    assert march_hybrid_port(*args, law, 3e6, **kw)['model_role'] == 'design'


def test_sourced_entrainment_scales_with_gas_density(flame):
    m = hrm.sourced_entrainment_model(900.0, flame=flame)
    assert m.role == 'diagnostic' and m.beta == 1.5 and 'Di Martino' in m.a_ent_basis
    for p in (1e6, 4e6):
        r_v, r_ent, _ = (float(v) for v in m.components(250.0, 0.5, p))
        rho = p * 27.7 / (8314.462618 * 3300.0)
        assert r_ent == pytest.approx(
            2.1e-13 * (1.62 / rho) ** 1.5 * 250.0 ** 3 / (r_v + r_ent) ** 1.5, rel=1e-9)
    assert m.rate_m_s(200.0, 250.0, 0.5, 0.1, 1e6) > m.rate_m_s(200.0, 250.0, 0.5, 0.1, 4e6)


# --- Web dayanımı (K9, K10) --------------------------------------------------------

def independent_strip(b, t, p, e, nu):
    """Aynı denklem, bağımsız sayısal çözüm (scipy sınır değer çözücüsü, süreklilikle)."""
    d = e / (1 - nu ** 2) * t ** 3 / 12
    full = p * b ** 4 / (d * t)
    s, y, par = np.linspace(0, 1, 101), np.zeros((5, 101)), [0.0]
    for part in np.linspace(0.05, 1, 12):
        sol = solve_bvp(lambda x, y, n: np.vstack([y[1], y[2], y[3], n[0] * y[2] + full * part,
                                                   y[1] ** 2]),
                        lambda ya, yb, n: np.array([ya[0], ya[1], yb[0], yb[1], ya[4],
                                                    n[0] - 6.0 * yb[4]]),
                        s, y, p=par, tol=1e-6, max_nodes=50000)
        assert sol.success
        s, y, par = sol.x, sol.y, sol.p
    return par[0] * d / b ** 2, d * t / b ** 2 * abs(y[2, 0])


@pytest.mark.parametrize('case', [(0.04, 0.004, 2e4, 512e6, 0.33), (0.04, 0.004, 2e4, 2.8e6, 0.495),
                                  (0.05, 0.01, 5e3, 2.8e6, 0.495)])
def test_strip_matches_an_independent_solver(case):
    out = hws.clamped_strip(*case)
    tension, moment = independent_strip(*case)
    assert out['tension_n_m'] == pytest.approx(tension, rel=1e-3)
    assert out['edge_moment_n'] == pytest.approx(moment, rel=1e-3)
    b, t, p = case[:3]
    assert out['shear_stress_pa'] * t / 1.5 * 2 == pytest.approx(p * b, rel=1e-12)  # kuvvet
    # Moment dengesi (yarım açıklık): p·b²/8 = M_uç + M_orta + N·w_orta.
    rigidity = case[3] / (1 - case[4] ** 2) * t ** 3 / 12
    u = 0.5 * b * math.sqrt(out['tension_n_m'] / rigidity)
    middle = p * (0.5 * b) ** 2 * (1 - u / math.sinh(u)) / u ** 2
    assert out['edge_moment_n'] + middle + out['tension_n_m'] * out['deflection_m'] \
        == pytest.approx(p * b ** 2 / 8, rel=1e-9)


def test_stiff_strip_reduces_to_the_beam_formula():
    out = hws.clamped_strip(0.04, 0.008, 1e3, 512e6, 0.33)
    assert out['stress_max_pa'] == pytest.approx(1e3 * 0.04 ** 2 / (2 * 0.008 ** 2), rel=1e-5)
    assert out['regime'] == 'small_deflection'
    assert hws.clamped_strip(0.04, 0.002, 2e4, 2.8e6, 0.495)['regime'] == 'large_deflection'


def test_strengths_carry_a_source_and_unknown_fuels_are_not_evaluated():
    for row in hws.FUEL_STRENGTH.values():
        assert row.source and row.source_status and row.tensile_low_pa < row.tensile_high_pa
    s = sized(WAGON)
    out = hws.evaluate_web(s.port_set, s.webs_m, s.length_m, 'abs', 920.0, 1e4, 1e4)
    assert out['status'] == 'not_evaluated' and out['stress_mpa'] is None and 'abs' in out['reason']


@pytest.mark.parametrize('shape', [WAGON, RING, DOUBLE_D])
def test_required_web_is_the_thickness_where_the_factor_reaches_one(shape):
    s = sized(shape)
    out = hws.evaluate_web(s.port_set, s.webs_m, s.length_m, 'paraffin', 900.0, 8e3, 8e3,
                           axial_acceleration_g=5.0)
    assert out['verdict'] == 'fails_at_bound' and out['warnings']
    assert out['web_thickness_mm'] == pytest.approx(1.0, abs=1e-6)
    assert out['required_web_thickness_mm'] > out['web_thickness_mm']
    again = hws.clamped_strip(1e-3 * out['web_span_mm'], 1e-3 * out['required_web_thickness_mm'],
                              8e3, 512e6, 0.33)
    assert again['stress_max_pa'] == pytest.approx(0.94e6, rel=1e-6)
    assert out['safety_factor'] < out['safety_factor_high']


def test_web_block_follows_the_burn():
    s = sized(WAGON, 3e-3, web_load=hgs.WebLoad('htpb', **LOAD))
    w = s.block['web_structural']
    assert w['status'] == 'ok' and w['acceleration_status'] == 'not_supplied'
    t = w['history']['web_thickness_mm']
    assert all(a > b for a, b in zip(t, t[1:])) and t[-1] == pytest.approx(3.0, abs=1e-6)
    p = w['history']['cross_web_pressure_kpa']
    assert p[0] > p[-1] > 0.0
    known = sized(WAGON, 3e-3, web_load=hgs.WebLoad('htpb', cross_web_pressure_pa=200.0, **LOAD))
    k = known.block['web_structural']
    assert (w['load_basis'], k['load_basis']) == ('upper_bound', 'supplied')
    assert w['verdict'].endswith('_at_bound') and k['verdict'] == 'ok_at_load'
    assert k['safety_factor'] > w['safety_factor']
    single = sized(('single_circular', {}), web_load=hgs.WebLoad('htpb', **LOAD))
    assert single.block['web_structural']['status'] == 'not_applicable'
    json.dumps(s.block, allow_nan=False, default=float)


def test_design_pressure_difference_between_unequal_ports_stays_below_the_bound():
    from hrma.analysis.hybrid_port_march import march_hybrid_port
    law = hrm.power_law_for_fuel('htpb')
    rho = 30e5 * 27.7 / (8314.462618 * 3300.0)

    def march(ratio):
        s = sized(('circular_ring', dict(count=6, center_port_ratio=ratio)))
        for port in s.port_set.ports:
            port.web_max_m = s.webs_m[port.name]
        return s, march_hybrid_port(s.port_set, s.length_m, 1.25, 9.0, 920.0, law, 30e5,
                                    n_cells=60, n_steps=40, viscosity_pa_s=6.9e-5,
                                    validity_gate='warn')
    _s, same = march(1.0)
    assert hws.cross_web_pressure_from_march(same, 6.9e-5, rho)['max_difference_pa'] \
        == pytest.approx(0.0, abs=1.0)
    s, other = march(1.3)
    out = hws.cross_web_pressure_from_march(other, 6.9e-5, rho)
    outer = s.port_set.ports[0]
    bound = hws.port_pressure_drop_bound_pa(
        1.17 * s.history['oxidizer_flux_kg_m2_s'][outer.name][0], s.length_m,
        outer.free_hydraulic_diameter_m(0.0), 30e5, 3300.0, 27.7, 6.9e-5)['pressure_drop_pa']
    assert 0.0 < out['max_difference_pa'] < 0.2 * bound
    # Portlar art odada aynı basınca iner: çıkıştaki artık düşümün küçük bir payıdır.
    assert out['exit_mismatch_pa'] < 0.01 * out['port_drop_pa']
    single = {'ports': same['ports'][:1], 'x_m': same['x_m'], 'time_s': same['time_s']}
    assert hws.cross_web_pressure_from_march(single, 6.9e-5, rho)['status'] == 'identical_ports'


def test_burned_through_web_is_not_given_a_number():
    s = sized(WAGON, 0.0)
    out = hws.evaluate_web(s.port_set, s.webs_m, s.length_m, 'htpb', 920.0, 1e4, 1e4)
    assert out['status'] == 'not_evaluated' and out['safety_factor'] is None


# --- Bırakılan web, O/F tabanı, yasa adları (K11) -----------------------------------

@pytest.mark.parametrize('shape', [WAGON, RING, DOUBLE_D])
def test_multi_port_shapes_ask_for_the_residual_web(shape):
    with pytest.raises(hgs.GrainSizingError, match='residual_web_required'):
        hgs.size_grain(*shape, hgs.GrainRequirement(**REQ), LAW)
    assert sized(shape, 0.0).block['status'] == 'ok'       # 0 yazılabilir
    assert sized(shape, 2e-3).block['residual_web_mm'] == pytest.approx(2.0)


@pytest.mark.parametrize('shape', [('single_circular', {}), STAR, HELIX])
def test_single_port_shapes_default_to_zero(shape):
    assert hgs.size_grain(*shape, hgs.GrainRequirement(**REQ), LAW).block['status'] == 'ok'


def test_both_of_bases_are_published_and_consistent():
    average = sized(WAGON).block
    initial = hgs.size_grain(*WAGON, hgs.GrainRequirement(
        **dict(REQ, residual_web_m=1e-3, of_basis='initial')), LAW).block
    cmp_ = average['of_basis_comparison']
    assert average['of_basis'] == 'average'
    assert cmp_['initial']['length_mm'] == pytest.approx(initial['length_mm'], rel=1e-12)
    assert cmp_['initial']['of_ratio_initial'] == pytest.approx(6.0, rel=1e-12)
    assert cmp_['average']['of_ratio_average'] == pytest.approx(6.0, rel=1e-9)
    assert cmp_['initial']['of_ratio_average'] == pytest.approx(initial['of_ratio_average'],
                                                                rel=1e-12)


def test_law_names_match_their_numbers():
    now, old = hgs.HTPB_LAWS
    assert (now.a_si, now.n) == tuple(HYBRID_REGRESSION_COEFFICIENTS['htpb'][k] for k in 'an')
    assert (old.a_si, old.n) == tuple(HTPB_RETIRED_REGRESSION_PAIR[k] for k in 'an')
    for law in hgs.HTPB_LAWS:
        a, n = law.name.split()[1], law.name.split('^')[1]
        assert law.rate_m_s(10.0) == pytest.approx(1e-3 * float(a), rel=2e-3)
        assert law.n == float(n)


# --- Kuyruk ve helis (K12, K13) -------------------------------------------------------

def test_single_port_without_residual_web_has_no_tail():
    s = sized(('single_circular', {}), 0.0)
    tail = hgs.burn_tail(s, hgs.GrainRequirement(**dict(REQ, residual_web_m=0.0)), LAW)
    assert tail['duration_s'] == 0.0 and tail['impulse_ns'] == 0.0


@pytest.mark.parametrize('shape', [WAGON, RING, DOUBLE_D, STAR, HELIX])
@pytest.mark.parametrize('residual', [0.0, 1e-3])
def test_tail_burns_exactly_the_fuel_that_was_left(shape, residual):
    s = sized(shape, residual)
    req = hgs.GrainRequirement(**dict(REQ, residual_web_m=residual))
    tail = hgs.burn_tail(s, req, LAW)
    left = s.block['fuel_mass_residual_kg']
    assert tail['fuel_burned_kg'] == pytest.approx(left, rel=1e-3)
    assert tail['mass_closure_rel'] <= 1e-3
    h = tail['history']
    assert np.all(np.diff(h['fuel_left_kg']) <= 1e-12) and np.all(h['thrust_ratio'] > 0.0)
    assert tail['impulse_ns'] == pytest.approx(
        float(trapezoid(3000.0 * h['thrust_ratio'], h['time_s'])), rel=1e-12)
    if residual:                     # web hâlâ sağlam: tasarım sonuyla kuyruk başı süreklidir
        assert tail['fuel_flow_after_kg_s'] == pytest.approx(tail['fuel_flow_before_kg_s'],
                                                             rel=5e-3)
        assert abs(tail['thrust_drop_at_start_pct']) < 0.1
    cut = hgs.burn_tail(s, req, LAW, oxidizer_time_s=0.5)
    assert cut['duration_s'] == pytest.approx(0.5)
    assert cut['fuel_burned_kg'] < tail['fuel_burned_kg']


def test_helical_void_curve_matches_the_tube_before_it_breaks_through():
    p = sized(HELIX, 0.0).port_set
    port = p.ports[0]
    d, void = hgs.helical_void_curve(p)
    for w in np.array([0.1, 0.5, 0.95]) * port.web_max_m:
        exact = math.pi * (port.rho + w) ** 2 * port.path_ratio
        assert np.interp(port.rho + w, d, void) == pytest.approx(exact, rel=1e-3)
    assert void[-1] == pytest.approx(math.pi * p.outer_radius_m ** 2, rel=1e-9)


def test_helical_gain_stays_out_of_the_rate_outside_its_band():
    s = sized(HELIX, 0.0, gas=hgs.PortGas(7e-5, 3.0))
    block = s.block['helical']
    assert block['regression_model'] == 'none' and len(block['published_gains']) == 3
    assert all(g['source'] for g in block['published_gains'])
    for end in ('initial', 'final'):
        row = block[end]
        assert (row['total_gain_estimate'] is None) == (row['status'] != 'ok')
        group = row['reynolds'] * row['diameter_ratio'] ** 2
        assert row['curved_pipe_friction_ratio'] == pytest.approx(group ** 0.05, rel=1e-12)
        assert row['curved_pipe_gain_estimate'] == pytest.approx(
            1 + (group ** 0.05 - 1) / 0.75, rel=1e-12)
    with pytest.raises(hgs.GrainSizingError, match='helical_gain_outside_range'):
        sized(HELIX, 0.0, gas=hgs.PortGas(7e-5, 3.0), helical_regression='skin_friction')
