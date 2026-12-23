"""Motor kütlesi modeli: SP-8107 turbopompa uyumu, itki odası ve donanım, sınavlar, çift sayım bekçisi."""
import math

import numpy as np
import pytest

from hrma.analysis import engine_mass_model as emm

LB = 0.45359237
HP = 745.69987158227022

ENGINE = dict(thrust_chamber_kg=300.0, oxidizer_pump_w=1.7e6, fuel_pump_w=5.9e6, fuel_type='lh2', oxidizer_flow_kg_s=200.0,
              fuel_flow_kg_s=37.0, oxidizer_density_kg_m3=1141.0, fuel_density_kg_m3=70.8, thrust_vacuum_n=1.023e6,
              oxidizer_pump_rpm=8753.0, fuel_pump_rpm=27130.0)
BASES = emm.TURBOPUMP_BASES


# --- kayıt ------------------------------------------------------------------
def test_sp8107_rows_match_printed_power():
    """Tablo I'in ağırlık x özgül gücü, Tablo II'nin pompa güçleri toplamıyla uyuşur (basılı tabloların çapraz denetimi)."""
    table_ii_hp = {'MB-3': 1830 + 1210, 'H-1': 2340 + 1670, 'MA-5 sustainer': 1018 + 620, 'F-1': 30200 + 22100, 'YLR81-BA-11': 352,
                   'YLR87-AJ-7': 2560 + 2480, 'YLR91-AJ-7': 960 + 1090, 'J-2 oxidizer': 2358, 'J-2 fuel': 7977}
    rows = {r['assembly']: r for r in emm.load_records()['turbopumps']['rows']}
    for name, hp in table_ii_hp.items():
        assert rows[name]['weight_lbm'] * rows[name]['specific_power_hp_lbm'] == pytest.approx(hp, rel=0.05), name


def test_every_published_mass_has_a_source():
    d = emm.load_records()
    for r in d['engines'] + d['components']:
        assert r['source'] and (r.get('dry_mass_kg') or r.get('mass_kg')) > 0


def test_records_cover_the_acceptance_count():
    rows = emm.load_records()['calibration']['rows']
    assert len(rows) >= 12
    assert len({r['engine'] for r in rows}) == len(rows)
    masses = {e['id']: e['dry_mass_kg'] for e in emm.load_records()['engines']}
    assert all(r['dry_mass_kg'] == masses[r['engine']] for r in rows)


# --- turbopompa --------------------------------------------------------------
def test_table_ii_torque_of_a_single_shaft_unit():
    """F-1: iki pompa aynı milde, tork = toplam güç / açısal hız (elle hesap)."""
    row = {r['assembly']: r for r in emm._pump_rows()}['F-1']
    assert row['torque_nm'] == pytest.approx(3150 * 16.6 * HP / (5488 * 2 * math.pi / 60), rel=1e-12)


def test_unprinted_pump_powers_are_split_by_hydraulic_power():
    row = {r['assembly']: r for r in emm._pump_rows()}['LR91-AJ-3']
    hyd = [175.6 * 1613, 74.1 * 3024]
    p = 204 * 7.25 * HP
    expected = sum(p * h / sum(hyd) / (n * 2 * math.pi / 60) for h, n in zip(hyd, (8945, 25207)))
    assert row['torque_nm'] == pytest.approx(expected, rel=1e-12)


def test_turbopump_fit_reproduces_independent_least_squares():
    rows = [r for r in emm.load_records()['turbopumps']['rows'] if r['in_fit']]
    x = np.log([r['weight_lbm'] * r['specific_power_hp_lbm'] * HP for r in rows])
    y = np.log([r['weight_lbm'] * LB for r in rows])
    b, a = np.polyfit(x, y, 1)
    for p in (3e5, 1e6, 2e7):
        assert emm.turbopump_mass(p)['mass_kg'] == pytest.approx(math.exp(a + b * math.log(p)), rel=1e-9)
    assert len(rows) == 12


def test_residual_scatter_uses_two_fitted_parameters():
    rows = emm._pump_rows()
    x, y = (np.log([r[k] for r in rows]) for k in ('power_w', 'mass_kg'))
    resid = y - np.polyval(np.polyfit(x, y, 1), x)
    assert emm.turbopump_fit().s == pytest.approx(math.sqrt((resid ** 2).sum() / 10), rel=1e-9)


def test_one_megawatt_value():
    """SP-8107 uyumu 1 MW'ta 97 kg verir (eski kaynaksız bağıntı 208 kg)."""
    assert round(emm.turbopump_mass(1e6)['mass_kg']) == 97


def test_interval_is_a_prediction_interval_not_a_mean_interval():
    r = emm.turbopump_mass(3e6)
    fit = emm.turbopump_fit()
    from scipy.stats import t
    half_new = math.log(r['high_kg'] / r['mass_kg'])
    lever = 1 / fit.n + (math.log(3e6) - fit.x_mean) ** 2 / fit.sxx
    assert half_new == pytest.approx(t.ppf(0.95, fit.n - 2) * fit.s * math.sqrt(1 + lever), rel=1e-9)
    assert half_new > 2.5 * t.ppf(0.95, fit.n - 2) * fit.s * math.sqrt(lever)
    assert r['mass_kg'] / r['low_kg'] == pytest.approx(r['high_kg'] / r['mass_kg'], rel=1e-9)


@pytest.mark.parametrize('basis', BASES)
def test_leave_one_pump_out_coverage(basis):
    s = emm.leave_one_pump_out(basis)
    assert s['count'] == 12 and s['inside'] >= 10


def test_torque_basis_covers_units_the_power_basis_misses():
    """Uydurmaya girmeyen dört birim: tork kipinde en az üçü %90 aralıkta, güç kipinde yalnız RL10."""
    inside = {b: [r['assembly'] for r in emm._pump_rows(False)
                  if emm.turbopump_mass(r['power_w'], r['torque_nm'], b)['low_kg'] <= r['mass_kg']
                  <= emm.turbopump_mass(r['power_w'], r['torque_nm'], b)['high_kg']] for b in BASES}
    assert inside['power'] == ['RL10A-3-3']
    assert inside['torque'] == ['A-7', 'RL10A-3-3', 'SSME HPOTP']


def test_torque_basis_needs_the_shaft_speeds():
    with pytest.raises(ValueError, match='rpm'):
        emm.turbopump_set_mass(1e6, 1e6, 'rp1', basis='torque')
    with pytest.raises(ValueError, match='basis'):
        emm.turbopump_set_mass(1e6, 1e6, 'rp1', basis='thrust')


@pytest.mark.parametrize('power,flag', [(261e3, True), (263e3, False), (38.9e6, False), (39.1e6, True)])
def test_outside_the_pump_data_is_labelled(power, flag):
    r = emm.turbopump_mass(power)
    assert r['extrapolated'] is flag
    assert (r['validity'] == 'within the pump data') is (not flag)


def test_lh2_engines_have_two_pumps_others_one():
    two = emm.turbopump_set_mass(1e6, 3e6, 'lh2')
    one = emm.turbopump_set_mass(1e6, 3e6, 'rp1')
    assert [u['unit'] for u in two['units']] == ['oxidizer', 'fuel'] and [u['unit'] for u in one['units']] == ['single']
    assert two['mass_kg'] == pytest.approx(emm.turbopump_mass(1e6)['mass_kg'] + emm.turbopump_mass(3e6)['mass_kg'])
    assert one['mass_kg'] == pytest.approx(emm.turbopump_mass(4e6)['mass_kg'])


# --- toplam ------------------------------------------------------------------
@pytest.mark.parametrize('basis', BASES)
def test_items_sum_to_the_total(basis):
    r = emm.estimate_engine_mass(**ENGINE, basis=basis)
    assert r['status'] == 'ok'
    assert math.fsum(i['mass_kg'] for i in r['items']) == pytest.approx(r['dry_mass_kg'], rel=1e-12)
    assert r['dry_mass_low_kg'] < r['dry_mass_kg'] < r['dry_mass_high_kg']


def test_a_drawn_part_is_not_counted_twice():
    base = emm.estimate_engine_mass(**ENGINE)
    drawn = emm.estimate_engine_mass(**ENGINE, drawn_parts_kg={'injector_assembly': 25.0, 'gimbal': 20.0})
    assert drawn['dry_mass_kg'] == pytest.approx(base['dry_mass_kg'], rel=1e-12)
    mass, before = ({i['key']: i['mass_kg'] for i in r['items']} for r in (drawn, base))
    assert mass['thrust_chamber'] == ENGINE['thrust_chamber_kg'] and mass['injector_assembly'] == 25.0
    assert mass['undrawn_hardware'] == pytest.approx(before['undrawn_hardware'] - 45.0, rel=1e-9)


def test_a_wall_heavier_than_the_engine_is_reported_not_added():
    base = emm.estimate_engine_mass(**ENGINE)
    heavy = emm.estimate_engine_mass(**dict(ENGINE, thrust_chamber_kg=1e4))
    assert heavy['dry_mass_kg'] == pytest.approx(base['dry_mass_kg'], rel=1e-12)
    assert [i['key'] for i in heavy['items']] == ['turbopump', 'chamber_and_hardware']
    assert heavy['chamber_and_hardware']['drawn_exceeds'] is True
    assert 'engine_mass.drawn_wall_exceeds_estimate' in [w['code'] for w in heavy['warnings']]


SMALL = dict(ENGINE, thrust_vacuum_n=2.35e4, oxidizer_pump_w=5e4, fuel_pump_w=4e4, fuel_type='rp1', oxidizer_flow_kg_s=5.3,
             fuel_flow_kg_s=2.4, fuel_density_kg_m3=815.0, thrust_chamber_kg=10.0)


def test_below_the_engine_data_only_the_turbopump_is_given():
    r = emm.estimate_engine_mass(**SMALL)
    assert r['status'] == 'not_evaluated' and r['dry_mass_kg'] is None and r['items'] == []
    assert r['turbopump']['mass_kg'] == pytest.approx(emm.turbopump_mass(9e4)['mass_kg'])
    assert r['turbopump']['extrapolated'] is True
    assert {'engine_mass.turbopump_extrapolated', 'engine_mass.outside_engine_data'} == {w['code'] for w in r['warnings']}


def test_thrust_alone_outside_the_data_also_closes_the_total():
    """Debi aralıkta, itki dışarıda: toplam yine verilmez."""
    assert emm.estimate_engine_mass(**ENGINE)['status'] == 'ok'
    for thrust in (6.0e4, 8.0e6):
        assert emm.estimate_engine_mass(**dict(ENGINE, thrust_vacuum_n=thrust))['status'] == 'not_evaluated'


def test_the_relation_really_fails_on_the_published_small_engine():
    """S5.92 (19,6 kN, 75 kg): doğru orantı uzatılırsa kütlenin yarısını bile bulmaz; bu yüzden toplam verilmez."""
    e = emm.load_records()['small_engine_check']
    mdot = e['thrust_vacuum_n'] / (e['isp_vacuum_s'] * 9.80665)
    q = mdot * e['mixture_ratio'] / (1 + e['mixture_ratio']) / 1443.0 + mdot / (1 + e['mixture_ratio']) / 791.0
    pump_w = q * 1.5 * e['chamber_pressure_pa'] / 0.5          # tutucu üst sınır: basma 1,5·Pc, verim 0,5
    total = emm.turbopump_mass(pump_w)['mass_kg'] + emm.chamber_and_hardware_mass(q, mdot, e['thrust_vacuum_n'])['mass_kg']
    assert total < 0.5 * e['dry_mass_kg']


@pytest.mark.parametrize('field', ['thrust_chamber_kg', 'oxidizer_pump_w', 'fuel_flow_kg_s', 'fuel_density_kg_m3', 'thrust_vacuum_n'])
@pytest.mark.parametrize('bad', [0.0, -1.0, float('nan'), float('inf'), None, True, 'x'])
def test_bad_input_is_refused(field, bad):
    with pytest.raises(ValueError):
        emm.estimate_engine_mass(**dict(ENGINE, **{field: bad}))


# --- yanıt yolu --------------------------------------------------------------
def _response(**over):
    """LE-7 ölçeğinde bir yanıt (sınav aralığının içinde)."""
    r = {'detailed_feed_system': {'feed_system_type': 'turbopump', 'turbopump_analysis': {
            'oxidizer_pump': {'design_power': 3800.0, 'rotational_speed': 18300.0}, 'fuel_pump': {'design_power': 13500.0, 'rotational_speed': 41600.0}}},
         'component_sizing': {'component_masses': {'combustion_chamber': 80.0, 'nozzle_assembly': 500.0, 'injector_assembly': None}},
         'fuel_type': 'lh2', 'oxidizer_flow': 212.8, 'fuel_flow': 35.5, 'oxidizer_density': 1141.7, 'fuel_density': 70.85,
         'thrust_vacuum': 1.08e6}
    r.update(over)
    return r


def test_results_path_equals_direct_call():
    a = emm.estimate_from_results(_response())
    b = emm.estimate_engine_mass(thrust_chamber_kg=580.0, oxidizer_pump_w=3.8e6, fuel_pump_w=13.5e6, fuel_type='lh2',
                                 oxidizer_flow_kg_s=212.8, fuel_flow_kg_s=35.5, oxidizer_density_kg_m3=1141.7, fuel_density_kg_m3=70.85,
                                 thrust_vacuum_n=1.08e6, oxidizer_pump_rpm=18300.0, fuel_pump_rpm=41600.0)
    assert a['dry_mass_kg'] == pytest.approx(b['dry_mass_kg'], rel=1e-12)


def test_weighed_injector_plate_does_not_raise_the_total():
    masses = {'combustion_chamber': 80.0, 'nozzle_assembly': 500.0, 'injector_assembly': 40.0}
    with_plate = emm.estimate_from_results(_response(component_sizing={'component_masses': masses}))
    assert with_plate['dry_mass_kg'] == pytest.approx(emm.estimate_from_results(_response())['dry_mass_kg'], rel=1e-12)
    assert 'injector_assembly' in [i['key'] for i in with_plate['items']]


def test_pressure_fed_and_incomplete_results_are_not_evaluated():
    r = emm.estimate_from_results(_response(detailed_feed_system={'feed_system_type': 'pressure_fed'}))
    assert r['status'] == 'not_evaluated' and r['dry_mass_kg'] is None and 'pressure_fed' in r['basis']
    r = emm.estimate_from_results(_response(fuel_density=None))
    assert r['status'] == 'not_evaluated' and 'fuel_density' in r['basis']


# --- sınav -------------------------------------------------------------------
@pytest.mark.parametrize('basis', BASES)
def test_family_exam_never_trains_on_the_tested_family(basis):
    rows = emm._calibration_rows()
    exam = {r['engine']: r for r in emm.leave_one_family_out(basis)['rows']}
    assert set(exam) == {r['engine'] for r in rows}
    for r in rows[:4]:
        train = [q for q in rows if q['family'] != r['family']]
        e = exam[r['engine']]
        assert e['coefficient'] == pytest.approx(emm._fit_k(train, e['variable'], basis), rel=1e-9)


def test_the_exam_criteria_that_were_locked_first():
    """OLCUT.md K1, K2, K3: tork kipi (toplamın kipi) tutar; güç kipi K1'i tutmaz ve öyle kayıtlıdır."""
    assert emm.ENGINE_BASIS_DEFAULT == 'torque' and emm.TURBOPUMP_BASIS_DEFAULT == 'power'
    t, p = emm.leave_one_family_out('torque'), emm.leave_one_family_out('power')
    assert t['median_abs_error'] <= 0.25 and abs(t['median_error']) <= 0.10
    assert p['median_abs_error'] > 0.25
