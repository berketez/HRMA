# -*- coding: utf-8 -*-
"""V35/SIVI-ÇEVRİM — çok odalı motor (ölçütler M1-M6, OLCUT.md)."""

import json
import math

import pytest

from hrma.constants import G_0
from hrma.engines import multi_chamber as mc
from hrma.engines.cycle_power_balance import (INJECTOR_DP_FRAC_GAS_DEFAULT,
                                              solve_cycle)
from hrma.engines.electric_pump_cycle import solve_electric_pump_cycle
from hrma.engines.expander_bleed_cycle import solve_expander_bleed_cycle

KGF_CM2_BAR = 0.980665
HP_W = 745.6998715822702

CYCLES = {
    'pressure_fed': dict(a=(20.0, 9.0, 2.3, 'rp1'), k={}),
    'gas_generator': dict(a=(70.0, 120.0, 2.3, 'rp1'), k={}),
    'tap_off': dict(a=(60.0, 90.0, 2.3, 'rp1'), k={}),
    'staged_combustion': dict(a=(150.0, 250.0, 2.6, 'rp1'), k={
        'preburner_mode': 'ox_rich', 'tit_K': 772.0}),
    'full_flow_staged_combustion': dict(a=(200.0, 500.0, 3.6, 'methane'),
                                        k={}),
    'expander': dict(a=(36.0, 31.0, 5.0, 'lh2'),
                     k={'regen_heat_kw': 15000.0}),
}

#: Sutton & Biblarz 9. baskı Tablo 11-3 (s. 408-409; NPO Energomash).
RD170 = {'n': 4, 'flow_kg_s': 2393.0, 'mr': 2.63, 'pc_kgf': 250.0,
         'isp_vac': 337.0, 'isp_sl': 309.0, 'thrust_vac_kgf': 806e3,
         'tit_K': 772.0, 'eta_turbine': 0.79, 'eta_pump': 0.74,
         'turbine_hp': 257360.0, 'turbine_pr': 1.94,
         'ox_discharge_kgf': 614.0, 'fuel_discharge_kgf': 516.0,
         'preburner_kgf': 546.0, 'preburner_flow_kg_s': 2 * 836.0,
         'preburner_of': 54.3, 'throat_mm': 235.5, 'exit_mm': 1430.0,
         'engine_diameter_mm': 3780.0}
#: LiquidRocketEngine c*'ı (LOX/RP-1, 245,17 bar, O/F 2,63; sonuc.json).
RD170_CSTAR = 1817.3064448842952


def rd(n=4, **kw):
    r = RD170
    pc = r['pc_kgf'] * KGF_CM2_BAR
    # Soğutma ΔP'si yayımlanan yakıt pompası basıncından geri kurulur
    # (girdi; kıyas değildir): p = 1,2·Pc + hat (2 bar) + ΔP.
    a = dict(preburner_mode='ox_rich', tit_K=r['tit_K'],
             eta_turbine=r['eta_turbine'], eta_pump_ox=r['eta_pump'],
             eta_pump_fuel=r['eta_pump'], n_preburners=2,
             regen_dp_bar=r['fuel_discharge_kgf'] * KGF_CM2_BAR
             - 1.2 * pc - 2.0, isp_main_s=r['isp_vac'],
             c_star_m_s=RD170_CSTAR, exit_diameter_m=r['exit_mm'] / 1e3)
    a.update(kw)
    return mc.solve_multi_chamber_cycle(n, 'staged_combustion', pc,
                                        r['flow_kg_s'], r['mr'], 'rp1', **a)


@pytest.mark.parametrize('cycle', sorted(CYCLES))
def test_m1_tek_oda_bit_ayni(cycle):
    c = CYCLES[cycle]
    want = solve_cycle(cycle, *c['a'], isp_main_s=330.0, **c['k'])
    got = mc.solve_multi_chamber_cycle(1, cycle, *c['a'], isp_main_s=330.0,
                                       **c['k'])
    assert want.converged
    assert json.dumps(got.to_dict()) == json.dumps(want.to_dict())
    assert got.shafts == want.shafts and got.converged is True
    # Yanıt düzeyi ve ölçekleme de N = 1'de aynı bitleri taşır
    d = want.to_dict()
    assert json.dumps(mc.scale_cycle_solution(d, 1)) == json.dumps(d)
    r = {'detailed_feed_system': {'engine_cycle_solution': d}}
    assert json.dumps(mc.combine_chambers(r, 1)['engine_cycle_solution']) \
        == json.dumps(d)


def leaves(node, path=''):
    if isinstance(node, dict):
        for k, v in node.items():
            if k != 'multi_chamber':
                yield from leaves(v, f'{path}.{k}')
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from leaves(v, f'{path}[{i}]')
    else:
        yield path, node


def assert_same_leaves(a, b, rel=1e-9):
    a, b = dict(leaves(a)), dict(leaves(b))
    assert set(a) == set(b)
    for k, v in a.items():
        if k.endswith('iterations') or 'residual' in k:
            continue
        if k.endswith('.note') and v and ' kg/s' in v:
            assert 'quoted for one of' in v          # metin ölçeklenmez
            continue
        if k.endswith('_mw'):
            # Uyarı parametresi 4 basamağa yuvarlanmış yayımlanıyor
            assert b[k] == pytest.approx(v, abs=5e-4), k
            continue
        if isinstance(v, float) and v != 0.0:
            assert b[k] == pytest.approx(v, rel=rel, abs=1e-9), k
        elif not isinstance(v, float):
            assert b[k] == v, k


def _solvers():
    out = {c: (lambda m, _c=c: solve_cycle(
        _c, CYCLES[_c]['a'][0], m * CYCLES[_c]['a'][1], *CYCLES[_c]['a'][2:],
        isp_main_s=330.0, **dict(CYCLES[_c]['k'], **(
            {'regen_heat_kw': 15000.0 * m} if _c == 'expander' else {}))))
        for c in CYCLES}
    out['electric_pump'] = lambda m: solve_electric_pump_cycle(
        55.0, 8.0 * m, 2.6, 'rp1', drive='yu_2020', burn_time_s=300.0,
        battery_segment_fractions=[0.5, 0.5], battery_jettison=True)
    out['expander_bleed'] = lambda m: solve_expander_bleed_cycle(
        36.0, 31.0 * m, 5.0, 'lh2', turbine_pr=3.0, turbine_pr_ox=1.2,
        tit_K=400.0, turbine_arrangement='series', isp_main_s=440.0)
    return out


@pytest.mark.parametrize('name', sorted(_solvers()))
@pytest.mark.parametrize('n', [2, 4])
def test_m2_olcekleme_yeniden_cozumle_ayni(name, n):
    """scale(çöz(ṁ), N) = çöz(N·ṁ): bütün yapraklar, iki bağımsız yol."""
    solve = _solvers()[name]
    one, many = solve(1), solve(n)
    assert one.converged and many.converged
    assert_same_leaves(mc.scale_cycle_solution(one.to_dict(), n),
                       many.to_dict())


def test_m2_oda_basina_itki_sabitken_dogrusal():
    a = [rd(n=n) if n == 4 else mc.solve_multi_chamber_cycle(
        n, 'staged_combustion', 245.0, 600.0 * n, 2.63, 'rp1',
        preburner_mode='ox_rich', tit_K=772.0, isp_main_s=337.0)
        for n in (1, 2, 3)]
    for n, s in zip((1, 2, 3), a):
        assert s.pump_power_total_W == pytest.approx(
            n * a[0].pump_power_total_W, rel=1e-9)
        assert s.turbine_power_total_W == pytest.approx(
            n * a[0].turbine_power_total_W, rel=1e-9)
        assert s.multi_chamber['thrust_total_n'] == pytest.approx(
            n * a[0].multi_chamber['thrust_total_n'], rel=1e-12)
        assert s.multi_chamber['per_chamber']['thrust_n'] == pytest.approx(
            a[0].multi_chamber['thrust_total_n'], rel=1e-9)
        assert s.shafts[0]['turbine']['pressure_ratio'] == pytest.approx(
            a[0].shafts[0]['turbine']['pressure_ratio'], rel=1e-9)
        assert s.preburners[0]['of_ratio'] == pytest.approx(
            a[0].preburners[0]['of_ratio'], rel=1e-9)


def _rd170_values():
    s = rd()
    t, pb = s.shafts[0]['turbine'], s.preburners[0]
    return s, {
        'turbine_hp': t['power_W'] / HP_W, 'turbine_pr': t['pressure_ratio'],
        'ox_discharge_kgf': s.pump_discharge_ox_bar / KGF_CM2_BAR,
        'preburner_kgf': pb['pressure_bar'] / KGF_CM2_BAR,
        'preburner_flow_kg_s': pb['mdot_total_kg_s'],
        'preburner_of': pb['of_ratio']}


#: Ölçüt M3'ün TUTMAYAN üç kalemi (bant ±%15; sonuç görüldükten sonra
#: gevşetilmedi). Kök: ``_turbine_specific_work`` mükemmel gazdır; 509 bar ve
#: 772 K'de oksijenin sıkıştırılabilirliği 1,16'dır, gerçek gaz işi %11 fazla
#: çıkar (docs/.../V310/sivi-cevrim/yama_ox_zengin_gercek_gaz.patch).
_IDEAL_GAS = pytest.mark.xfail(strict=True, reason='mükemmel gaz türbin işi '
                               'yüksek basınçlı oksijende düşük kalıyor')


@pytest.mark.parametrize('key,rel', [
    ('turbine_hp', 0.15), ('preburner_flow_kg_s', 0.10),
    ('preburner_of', 0.15),
    pytest.param('turbine_pr', 0.15, marks=_IDEAL_GAS),
    pytest.param('ox_discharge_kgf', 0.15, marks=_IDEAL_GAS),
    pytest.param('preburner_kgf', 0.15, marks=_IDEAL_GAS)])
def test_m3_rd170(key, rel):
    s, got = _rd170_values()
    assert s.converged and s.power_residual_rel <= 1e-9
    assert got[key] == pytest.approx(RD170[key], rel=rel)


def test_on_yakici_birimleri():
    s = rd()
    unit = s.multi_chamber['preburners_per_unit'][0]
    assert unit['units'] == 2
    assert unit['mdot_total_kg_s'] * 2 == pytest.approx(
        s.preburners[0]['mdot_total_kg_s'], rel=1e-12)


def test_m4_rd170_bogaz_ve_yerlesim():
    s = rd()
    b = s.multi_chamber
    assert b['per_chamber']['throat_diameter_m'] * 1e3 == pytest.approx(
        RD170['throat_mm'], rel=0.02)
    assert b['thrust_total_n'] == pytest.approx(
        RD170['thrust_vac_kgf'] * 9.80665, rel=0.01)
    # Dört lüle ağzı değerek dizilir: çember 1430/sin 45°; motorun
    # yayımlanan çapından (3780 mm) küçük olmak zorunda
    pcd = b['minimum_pitch_circle_diameter_m'] * 1e3
    assert pcd == pytest.approx(1430.0 * math.sqrt(2.0), rel=1e-12)
    assert pcd + 1430.0 < RD170['engine_diameter_mm']


def test_m5_rd180():
    """Sutton & Biblarz 9. baskı s. 374: 933 klbf vakum, 337,8 s, 3868 psi."""
    f = 933e3 * 4.4482216152605
    pc = 3868.0 / 14.503773773
    s = mc.solve_multi_chamber_cycle(
        2, 'staged_combustion', pc, f / (337.8 * G_0), 2.72, 'rp1',
        preburner_mode='ox_rich', tit_K=772.0, eta_turbine=0.79,
        eta_pump_ox=0.74, eta_pump_fuel=0.74, isp_main_s=337.8)
    assert s.converged
    per = s.multi_chamber['per_chamber']['thrust_n']
    assert per == pytest.approx(RD170['thrust_vac_kgf'] * 9.80665 / 4,
                                rel=0.10)


@pytest.mark.parametrize('n', [0, -2, 2.0, 2.5, True, '4', None,
                               float('nan')])
def test_m6_gecersiz_oda_sayisi(n):
    with pytest.raises(ValueError):
        mc.solve_multi_chamber_cycle(n, 'gas_generator', 70.0, 120.0, 2.3,
                                     'rp1')
    with pytest.raises(ValueError):
        mc.combine_chambers({}, n)
    with pytest.raises(ValueError):
        mc.scale_cycle_solution({'converged': True}, n)


def test_oda_dokumu_toplama_kapanir():
    s = rd()
    d = s.to_dict()['multi_chamber']
    per = d['per_chamber']
    assert 4 * per['mdot_kg_s'] == pytest.approx(2393.0, rel=1e-12)
    assert sum(x['mdot_kg_s'] for x in per['inlet_streams']) == \
        pytest.approx(per['mdot_kg_s'], rel=1e-12)
    assert 'hot_gas_duct_pressure_loss' in d['not_modelled']


def test_acik_cevrimde_egzoz_itkisi_ayri():
    s = mc.solve_multi_chamber_cycle(2, 'gas_generator', 70.0, 240.0, 2.3,
                                     'rp1', isp_main_s=330.0)
    b = s.multi_chamber
    want = s.turbine_mdot_total_kg_s * s.secondary_exhaust_isp_s * G_0
    assert b['turbine_exhaust_thrust_n'] == pytest.approx(want, rel=1e-9)
    assert 2 * b['per_chamber']['thrust_n'] + want == pytest.approx(
        b['thrust_total_n'], rel=1e-12)


def test_sicak_gaz_borusu_turbini_zorlar():
    a, b = rd(), rd(hot_gas_duct_dp_bar=10.0)
    p = 245.16625 * (1 + INJECTOR_DP_FRAC_GAS_DEFAULT) + 10.0
    assert b.shafts[0]['turbine']['exit_pressure_bar'] == pytest.approx(
        p, rel=1e-9)
    assert (b.shafts[0]['turbine']['pressure_ratio']
            > a.shafts[0]['turbine']['pressure_ratio'])
    assert b.pump_power_total_W > a.pump_power_total_W
    assert 'hot_gas_duct_pressure_loss' not in b.multi_chamber['not_modelled']
    with pytest.raises(ValueError):
        mc.solve_multi_chamber_cycle(2, 'gas_generator', 70.0, 240.0, 2.3,
                                     'rp1', hot_gas_duct_dp_bar=5.0)


def test_kapanmayan_cevrimde_oda_dokumu_yok():
    s = mc.solve_multi_chamber_cycle(4, 'staged_combustion', 600.0, 2393.0,
                                     2.63, 'rp1', preburner_mode='ox_rich')
    assert s.converged is False
    assert s.multi_chamber['per_chamber'] is None
    with pytest.raises(ValueError):
        mc.scale_cycle_solution(s.cycle.to_dict(), 4)


def test_baska_cozucu_takilir():
    s = mc.solve_multi_chamber_cycle(
        2, None, 55.0, 16.0, 2.6, 'rp1', solver=solve_electric_pump_cycle,
        drive='yu_2020', burn_time_s=150.0, isp_main_s=311.0)
    d = s.to_dict()
    assert d['cycle_type'] == 'electric_pump' and s.battery['status'] == 'ok'
    assert d['multi_chamber']['per_chamber']['thrust_n'] == pytest.approx(
        8.0 * 311.0 * G_0, rel=1e-12)


def _response(n):
    cyc = solve_cycle('gas_generator', 70.0, 120.0 * n, 2.3, 'rp1',
                      isp_main_s=330.0)
    return {
        'thrust': 3.8e5 * n, 'total_mass_flow': 120.0 * n,
        'throat_diameter_mm': 200.0, 'exit_diameter_mm': 900.0,
        'injector_design': {'number_of_elements': 300},
        'cooling_system': {'coolant_flow_rate': 36.0,
                           'heat_load_to_regen_coolant': 9000.0},
        'propellant_tanks': {'x': 1},
        'detailed_feed_system': {'engine_cycle_solution': cyc.to_dict(),
                                 'turbopump_analysis': {'n': 1}}}


def test_yanit_duzeyi_birlestirme():
    r = _response(1)
    before = json.dumps(r)
    c = mc.combine_chambers(r, 3)
    assert json.dumps(r) == before                   # girdi değişmez
    assert c['status'] == 'ok'
    assert c['per_chamber']['injector']['element_count'] == 300
    assert c['per_chamber']['cooling']['heat_load_kw'] == 9000.0
    assert c['engine_totals']['coolant_heat_load_kw'] == 27000.0
    assert c['engine_totals']['thrust_n'] == pytest.approx(3 * 3.8e5)
    direct = solve_cycle('gas_generator', 70.0, 360.0, 2.3, 'rp1',
                         isp_main_s=330.0).to_dict()
    assert_same_leaves(c['engine_cycle_solution'], direct)
    # Doğrusal ölçeklenmeyen bloklar adıyla söylenir, kopyalanmaz
    assert c['must_resize'] == ['detailed_feed_system.turbopump_analysis',
                                'propellant_tanks']
    assert 'fuel_flow' in c['absent_in_response']
    assert c['per_chamber']['geometry']['chamber_diameter_mm'] is None
    assert mc.combine_chambers({}, 2)['status'] == 'not_converged'


def test_tek_oda_istegi():
    q = {'thrust': 7.9e6, 'chamber_pressure': 245.0}
    assert mc.single_chamber_request(q, 4) == dict(q, thrust=7.9e6 / 4)
    assert mc.single_chamber_request(q, 1) == q
    with pytest.raises(ValueError):
        mc.single_chamber_request({'chamber_pressure': 1.0}, 2)
