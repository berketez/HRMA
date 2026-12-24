# -*- coding: utf-8 -*-
"""V35/SIVI-ÇEVRİM — elektrikli pompa çevrimi (ölçütler E1-E8, OLCUT.md)."""

import json
import math

import pytest

from hrma.constants import G_0
from hrma.engines import electric_pump_cycle as ep
from hrma.engines.cycle_power_balance import CycleSolution, solve_cycle

YU = ep.DRIVE_PARAMETER_SETS['yu_2020']
LBF_N = 4.4482216152605

BASE = dict(pc_bar=55.0, mdot_total=8.0, mr=2.6, fuel='rp1')


def solve(**kw):
    a = dict(BASE, burn_time_s=150.0, drive='yu_2020', isp_main_s=311.0)
    a.update(kw)
    return ep.solve_electric_pump_cycle(
        a.pop('pc_bar'), a.pop('mdot_total'), a.pop('mr'), a.pop('fuel'), **a)


def drive(**kw):
    d = {k: getattr(YU, k) for k in ep.DriveParameters.__dataclass_fields__}
    d.update(kw)
    return d


def test_e1_guc_dengesi_yapraklardan_kapanir():
    s = solve().to_dict()
    assert s['converged'] and s['cycle_type'] == 'electric_pump'
    bus = 0.0
    for sh in s['shafts']:
        p = sh['pumps'][0]
        m = sh['motor']
        hyd = p['mdot_kg_s'] * p['dp_bar'] * 1e5
        rho = {'oxidizer': 1141.0, 'fuel': 810.0}[p['propellant']]
        assert p['power_W'] == pytest.approx(hyd / rho / p['efficiency'],
                                             rel=1e-9)
        back = (m['inverter_input_power_W'] * m['inverter_efficiency']
                * m['efficiency'])
        assert back == pytest.approx(p['power_W'], rel=1e-9)
        bus += m['inverter_input_power_W']
    assert s['electric_drive']['battery_power_W'] == pytest.approx(bus,
                                                                   rel=1e-12)
    assert bus == pytest.approx(s['pump_power_total_W'] / 0.98 / 0.95,
                                rel=1e-9)
    assert s['power_residual_rel'] <= 1e-9
    assert bus > s['pump_power_total_W']


def test_e2_batarya_kutlesi_elle_bagintiyla():
    p = 74200.0
    for t in (20.0, 102.0, 103.0, 150.0, 900.0):
        b = ep.size_battery(p, t, 'yu_2020')
        want = 1.10 * max(p / 6950.0, p * t / (198.0 * 3600.0))
        assert b['mass_kg'] == pytest.approx(want, rel=1e-12)
        assert b['energy_delivered_j'] == pytest.approx(p * t, rel=1e-12)
        # Kapasite hem enerjiyi hem gücü taşır
        assert b['energy_capacity_j'] >= p * t * (1 - 1e-12)


def test_e2_bilesen_kutleleri_yu2020():
    s = solve()
    p = s.pump_power_total_W
    m = s.feed_system_mass
    assert m['pumps_kg'] == pytest.approx(p / 20e3, rel=1e-12)
    assert m['motors_kg'] == pytest.approx(p / 0.98 / 5.3e3, rel=1e-12)
    assert m['inverters_kg'] == pytest.approx(p / 0.98 / 0.95 / 60e3,
                                              rel=1e-12)
    assert m['total_kg'] == pytest.approx(
        m['pumps_kg'] + m['motors_kg'] + m['inverters_kg'] + m['battery_kg'],
        rel=1e-12)


def test_e3_guc_ve_enerji_siniri_gecisi():
    p = 5e4
    t0 = 198.0 * 3600.0 / 6950.0
    b = ep.size_battery(p, t0, 'yu_2020')
    assert b['transition_duration_s'] == pytest.approx(t0, rel=1e-9)
    assert b['power_limited_mass_kg'] == pytest.approx(
        b['energy_limited_mass_kg'], rel=1e-9)
    lo = [ep.size_battery(p, f * t0, 'yu_2020') for f in (0.1, 0.5, 0.999)]
    assert len({x['mass_kg'] for x in lo}) == 1
    assert {x['limited_by'] for x in lo} == {'power'}
    hi = [ep.size_battery(p, f * t0, 'yu_2020') for f in (1.001, 2.0, 8.0)]
    assert {x['limited_by'] for x in hi} == {'energy'}
    ratio = [x['mass_kg'] / x['duration_s'] for x in hi]
    assert max(ratio) == pytest.approx(min(ratio), rel=1e-12)


def test_e4_batarya_atma():
    p, t = 5e4, 600.0
    one = ep.size_battery(p, t, 'yu_2020')
    three = ep.size_battery(p, t, 'yu_2020', [1 / 3] * 3, jettison=True)
    assert three['mass_kg'] == pytest.approx(one['mass_kg'], rel=1e-9)
    assert three['mass_at_burnout_kg'] == pytest.approx(one['mass_kg'] / 3,
                                                        rel=1e-9)
    # Parça süresi geçişin (102,6 s) altına inince güç sınırı her parçayı
    # ayrı ayrı büyütür
    ten = ep.size_battery(p, t, 'yu_2020', [0.1] * 10, jettison=True)
    assert ten['limited_by'] == 'power'
    assert ten['mass_kg'] > one['mass_kg'] * 1.5
    kept = ep.size_battery(p, t, 'yu_2020', [1 / 3] * 3)
    assert kept['jettisoned_mass_kg'] == 0.0


def test_e4_atma_faydali_kutleyi_artirir_ve_dv_tutar():
    kw = dict(isp_main_s=343.0, drive='yu_2020', turbopump_mass='sp8107',
              initial_twr=0.9, ambient_pressure_bar=1e-6)
    a = ep.compare_with_gas_generator(25800.0, 330.0, 55.0, 2.6, 'rp1', **kw)
    b = ep.compare_with_gas_generator(
        25800.0, 330.0, 55.0, 2.6, 'rp1', battery_jettison=True,
        battery_segment_fractions=[1 / 3] * 3, **kw)
    assert b['useful_mass_gain_kg'] > a['useful_mass_gain_kg']
    # Atmalı uçuşun ΔV'si parça parça yeniden kurulur
    ve, md = 343.0 * G_0, 25800.0 / (343.0 * G_0)
    m, dv, tb = b['initial_mass_kg'], 0.0, b['electric'][
        'burn_time_at_delta_v_s']
    seg = ep.size_battery(b['electric']['battery_power_w'], tb, 'yu_2020',
                          [1 / 3] * 3, True)['segments']
    for i in range(3):
        e = m - md * tb / 3
        dv += ve * math.log(m / e)
        m = e - (seg[i]['mass_kg'] if i < 2 else 0.0)
    assert dv == pytest.approx(b['delta_v_m_s'], rel=1e-9)
    assert a['electric']['burn_time_at_delta_v_s'] == pytest.approx(330.0,
                                                                    rel=1e-9)


def test_e5_rutherford():
    """Electron Payload User's Guide v7.0 s. 12: 5600 lbf, 311 s (deniz).

    Oda basıncı (55 bar) ve motor gücü (2 × 37 kW) İKİNCİL kaynak.
    Karışım oranı yayımlanmamış; 2,3-2,7 aralığının iki ucu da sınanır.
    """
    f = 5600.0 * LBF_N
    for mr in (2.3, 2.7):
        s = solve(mdot_total=f / (311.0 * G_0), mr=mr)
        assert s.pump_power_total_W == pytest.approx(74e3, rel=0.25)
        stage = 9 * s.electric_drive['battery_power_W']
        assert 0.5e6 <= stage <= 1.0e6


MAP = dict(isp_main_s=330.0, turbopump_mass='sp8107',
           ambient_pressure_bar=1e-6)
F_AX, T_AX = [5e3, 25e3, 1e5], [10.0, 60.0, 150.0, 400.0, 1200.0]


@pytest.mark.parametrize('twr', [None, 0.05])
def test_e6_harita_uclari(twr):
    best = drive(battery_specific_energy_wh_kg=1e9,
                 battery_specific_power_kw_kg=1e9,
                 motor_power_density_kw_kg=1e9,
                 inverter_power_density_kw_kg=1e9)
    m = ep.crossover_map(F_AX, T_AX, 55.0, 2.6, 'rp1', drive=best,
                         initial_twr=twr, **MAP)
    assert m['electric_better_fraction'] == 1.0
    worst = drive(battery_specific_energy_wh_kg=1e-3)
    m = ep.crossover_map(F_AX, T_AX, 55.0, 2.6, 'rp1', drive=worst, **MAP)
    assert m['electric_better_fraction'] == 0.0


def test_e6_gecis_egrisinde_fark_sifir():
    d = drive(battery_specific_energy_wh_kg=450.0,
              motor_power_density_kw_kg=12.0)
    m = ep.crossover_map(F_AX, T_AX, 55.0, 2.6, 'rp1', drive=d, **MAP)
    n = 0
    for f, roots in zip(m['thrust_n'], m['crossover_burn_times_s']):
        for t in roots:
            c = ep.compare_with_gas_generator(f, t, 55.0, 2.6, 'rp1',
                                              drive=d, **MAP)
            tp = c['gas_generator']['turbopump_kg']
            assert abs(c['ignition_mass_saving_kg']) <= 1e-6 * tp
            n += 1
    assert n >= 1


def test_e6_basabas_ozgul_enerji_farki_sifirlar():
    kw = dict(MAP, gg_kwargs={'eta_turbine': 0.35})
    c = ep.compare_with_gas_generator(5e3, 400.0, 55.0, 2.6, 'rp1',
                                      drive=drive(
                                          motor_power_density_kw_kg=12.0),
                                      **kw)
    e = c['break_even']['specific_energy_wh_kg']
    assert c['break_even']['status'] == 'ok' and e > 0
    again = ep.compare_with_gas_generator(
        5e3, 400.0, 55.0, 2.6, 'rp1', drive=drive(
            motor_power_density_kw_kg=12.0, battery_specific_energy_wh_kg=e),
        **kw)
    assert abs(again['ignition_mass_saving_kg']) < 1e-9


def test_e6_gaz_jeneratoru_kolu_cozucunun_kendisi():
    c = ep.compare_with_gas_generator(25e3, 150.0, 55.0, 2.6, 'rp1',
                                      drive='yu_2020', **MAP)
    gg = solve_cycle('gas_generator', 55.0, 1.0, 2.6, 'rp1',
                     isp_main_s=330.0, ambient_pressure_bar=1e-6)
    want = 25e3 * 150.0 / G_0 * (1 / gg.isp_engine_s - 1 / 330.0)
    assert c['gas_generator']['extra_propellant_kg'] == pytest.approx(
        want, rel=1e-9)
    assert want > 0


def test_e6_kiyasin_elektrikli_kolu_cozucunun_kendisi():
    f, t = 25e3, 150.0
    c = ep.compare_with_gas_generator(f, t, 55.0, 2.6, 'rp1',
                                      drive='yu_2020', **MAP)['electric']
    s = solve(mdot_total=f / (330.0 * G_0), burn_time_s=t, isp_main_s=330.0)
    assert c['battery_power_w'] == pytest.approx(
        s.electric_drive['battery_power_W'], rel=1e-9)
    assert c['battery_kg'] == pytest.approx(s.battery['mass_kg'], rel=1e-9)
    assert c['feed_system_kg'] == pytest.approx(
        s.feed_system_mass['total_kg'], rel=1e-9)


def test_e6_basabas_guc_sinirinin_altinda_reddedilir():
    """Kalan kütle güç sınırlı bataryadan azsa özgül enerji çözüm değildir."""
    kw = dict(MAP, drive='yu_2020')
    c = ep.compare_with_gas_generator(5e3, 60.0, 55.0, 2.6, 'rp1', **kw)
    b, el = c['break_even'], c['electric']
    assert el['battery_limited_by'] == 'power'
    assert 0.0 < b['battery_mass_kg'] < el['battery_kg']
    assert b['status'] == 'rejected' and b['specific_energy_wh_kg'] is None


def test_e7_duyarlilik_yonleri():
    m = lambda **k: solve(**k).battery['mass_kg']          # noqa: E731
    assert m(pc_bar=80.0) > m() > m(pc_bar=30.0)
    assert m(eta_pump_ox=0.85, eta_pump_fuel=0.85) < m()
    assert m(drive=drive(motor_efficiency=0.99)) < m()
    assert m(drive=drive(inverter_efficiency=0.90)) > m()
    rich = drive(battery_specific_energy_wh_kg=300.0)
    assert m(drive=rich) < m()                             # enerji sınırlı
    assert m(drive=rich, burn_time_s=30.0) == m(burn_time_s=30.0)  # güç
    assert m(regen_dp_bar=20.0) > m()


def test_e8_eksik_girdide_sayi_yok():
    s = solve(drive=None)
    assert s.converged is False
    assert s.power_residual_rel is None
    assert s.battery['status'] == 'not_evaluated'
    assert s.battery['mass_kg'] is None
    assert set(s.electric_drive['missing_inputs']) == {
        'motor_efficiency', 'inverter_efficiency'}
    assert s.warnings[0]['fallback']
    s = solve(burn_time_s=None)
    assert s.converged and s.battery['missing_inputs'] == ['burn_time_s']
    assert s.feed_system_mass['total_kg'] is None
    s = solve(drive=drive(battery_specific_power_kw_kg=None))
    assert s.battery['mass_kg'] is None
    assert s.battery['missing_inputs'] == ['battery_specific_power_kw_kg']
    c = ep.compare_with_gas_generator(25e3, 150.0, 55.0, 2.6, 'rp1',
                                      isp_main_s=330.0, drive='yu_2020')
    assert c['status'] == 'not_evaluated'
    assert c['missing_inputs'] == ['turbopump_mass']


@pytest.mark.parametrize('kw', [
    {'pc_bar': 0.0}, {'mdot_total': float('nan')}, {'mr': True},
    {'burn_time_s': -1.0}, {'drive': 'yok'}, {'drive': {'eta': 1}},
    {'drive': {'motor_efficiency': 1.2}},
    {'drive': {'battery_specific_energy_wh_kg': float('inf')}},
    {'battery_segment_fractions': [0.5, 0.4]},
    {'eta_pump_ox': 5.0}])
def test_e8_gecersiz_girdi_adli_ret(kw):
    with pytest.raises(ValueError):
        solve(**kw)


def test_pompa_olanaksizsa_cozum_kapanmaz():
    s = solve(pump_inlet_ox_bar=500.0)
    assert s.converged is False
    assert s.infeasible_pumps[0]['propellant'] == 'oxidizer'


def test_o1_alanlar_cyclesolution_ust_kumesi_ve_json():
    s = solve().to_dict()
    assert set(CycleSolution('x').to_dict()) <= set(s)
    json.dumps(s, allow_nan=False)
    # Pompa zinciri gaz jeneratörü dalıyla aynı bağıntı
    gg = solve_cycle('gas_generator', 55.0, 8.0, 2.6, 'rp1')
    assert s['pump_discharge_ox_bar'] == gg.pump_discharge_ox_bar
    assert s['pump_discharge_fuel_bar'] == gg.pump_discharge_fuel_bar
    assert s['isp_loss_s'] == 0.0 and s['isp_engine_s'] == 311.0


def test_sp8107_kutle_uyumu():
    """Tablo I'in iki ucu: F-1 (3150 lbm) ve Agena (60,5 lbm)."""
    for name, lbm, spec in ep.SP8107_TABLE_I:
        r = ep.turbopump_mass_sp8107(lbm * spec * 745.6998715822702)
        assert r['extrapolated'] is False
        assert 0.3 < r['mass_kg'] / (lbm * 0.45359237) < 2.5, name
    assert ep.turbopump_mass_sp8107(7e4)['extrapolated'] is True
    assert 0.0 < ep.turbopump_mass_sp8107(1e6)['exponent'] < 1.0
