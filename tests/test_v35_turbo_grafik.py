# -*- coding: utf-8 -*-
"""V35/TURBO — ``cycle_graph``: şema, tablo ve yanıt AYNI sayıyı taşır.

Kilit (B1 §3, G1/G2): kaynak yoluna göre fark 0; tek bitlik oynatma kırmızı.
"""

import copy
import json
import math

import pytest

from hrma.analysis import cycle_graph as cg
from hrma.engines import cycle_power_balance as cpb
from tests.test_v35_turbo_capalar import KABUL


def _yanit():
    """Elle yazılmış küçük GG yanıtı (motor çağrısı yok)."""
    gaz = {'cp_J_kgK': 3000.0, 'gamma': 1.27, 'molecular_weight': 13.0}
    return {
        'chamber_pressure': 50, 'chamber_temperature': 3328.4,
        'throat_diameter': 0.0665, 'expansion_ratio': 8.0, 'thrust': 25000,
        'injector_design': {'injection_pressure_drop_ox_bar': 20.0,
                            'injection_pressure_drop_fuel_bar': 20.0,
                            'number_of_elements': 100},
        'cooling_system': {'coolant_flow_rate': 3.0,
                           'coolant_inlet_temperature': 300.0,
                           'coolant_exit_temperature': 414.6,
                           'cooling_pressure_drop': 5.4,
                           'heat_load_to_regen_coolant': 687.4},
        'detailed_feed_system': {
            'tank_pressure_bar': 3.6,
            'valve_feedline': {
                k: {'budget': {'line_dp_Pa': 4.0e5, 'valve_dp_Pa': 1.0e3,
                               'delivery_pressure_Pa': 7.3e6},
                    'valve': {'capacity': {'kv_required': 129.1}},
                    'line': {'inputs': {'line_id_m': 0.025},
                             'flow': {'velocity_m_s': 8.6}}}
                for k in ('oxidizer_line', 'fuel_line')},
            'turbopump_analysis': {
                'oxidizer_pump': {'rotational_speed': 14237.5,
                                  'impeller_diameter': 0.0956},
                'fuel_pump': {'rotational_speed': 83097.5,
                              'impeller_diameter': 0.0299},
                'turbine': {'mean_diameter_m': None, 'stage_count': 3}},
            'engine_cycle_solution': {
                'cycle_type': 'gas_generator', 'converged': True,
                'pump_stage_split': None,
                'secondary_exhaust_isp_s': 145.2,
                'secondary_exhaust_isp_vac_s': 215.5,
                'shafts': [{
                    'name': 'main', 'pump_power_W': 9.0e4,
                    'turbine_power_W': 9.0e4,
                    'pumps': [
                        {'propellant': 'oxidizer', 'mdot_kg_s': 6.01,
                         'inlet_pressure_bar': 3.6,
                         'discharge_pressure_bar': 72.8, 'power_W': 5.0e4,
                         'efficiency': 0.75},
                        {'propellant': 'fuel', 'mdot_kg_s': 3.19,
                         'inlet_pressure_bar': 3.6,
                         'discharge_pressure_bar': 77.2, 'power_W': 4.0e4,
                         'efficiency': 0.75}],
                    'turbine': {
                        'mdot_kg_s': 0.20, 'inlet_temp_K': 900.0,
                        'inlet_pressure_bar': 63.3, 'pressure_ratio': 4.0,
                        'exit_pressure_bar': 15.8, 'exit_temp_K': 751.7,
                        'efficiency': 0.65, 'power_W': 9.0e4, 'gas': gaz}}],
                'preburners': [{
                    'name': 'gas_generator', 'mode': 'fuel_rich',
                    'of_ratio': 0.05, 'pressure_bar': 63.3,
                    'temperature_K': 900.0, 'mdot_ox_kg_s': 0.01,
                    'mdot_fuel_kg_s': 0.19, 'mdot_total_kg_s': 0.20}],
                'main_chamber': {'mdot_kg_s': 9.0, 'mr': 2.0,
                                 'inlet_streams': [
                                     {'label': 'liquid oxidizer',
                                      'mdot_kg_s': 6.0, 'phase': 'liquid',
                                      'pressure_bar': 70.0},
                                     {'label': 'liquid fuel',
                                      'mdot_kg_s': 3.0, 'phase': 'liquid',
                                      'pressure_bar': 70.0}]}}}}


def _kenarlar(g):
    return {(e['from'], e['to']) for e in g['edges']}


# ===========================================================================
# G1 / G2 — kopya bit-aynı, tablo = şema
# ===========================================================================
def test_yanitla_bit_ayni():
    r = _yanit()
    once = copy.deepcopy(r)
    g = cg.build_cycle_graph(r)
    assert g['status'] == 'drawn' and r == once
    assert KABUL['GRAFIK_fark'] == 0.0
    assert cg.verify_graph(r, g) == []
    for t in cg.component_table(g):
        if t['status'] == 'reported':
            v = cg.resolve_path(r, t['source_path'])
            assert type(v) is type(t['value']) and v == t['value']
        else:
            assert t['value'] is None
    json.dumps(g, allow_nan=False)


def test_tablo_ve_sema_tek_kaynak():
    g = cg.build_cycle_graph(_yanit())
    tablo = {(t['component'], t['quantity']): t['value']
             for t in cg.component_table(g)}
    for grup in ('nodes', 'edges', 'shafts'):
        for x in g[grup]:
            for ad, q in x['quantities'].items():
                assert tablo.pop((x['id'], ad)) == q['value']
    assert not tablo


def test_her_niceligin_tek_bit_oynamasi_yakalanir():
    r = _yanit()
    g = cg.build_cycle_graph(r)
    n = 0
    for grup in ('nodes', 'edges', 'shafts'):
        for x in range(len(g[grup])):
            for ad, q in g[grup][x]['quantities'].items():
                if q['status'] != 'reported':
                    continue
                b = copy.deepcopy(g)
                b[grup][x]['quantities'][ad]['value'] = math.nextafter(
                    float(q['value']), math.inf)
                fark = cg.verify_graph(r, b)
                assert [f['quantity'] for f in fark] == [ad]
                n += 1
    assert n > 60


def test_eksik_alan_adiyla_soylenir():
    r = _yanit()
    del r['cooling_system']['coolant_exit_temperature']
    r['detailed_feed_system']['engine_cycle_solution']['shafts'][0][
        'turbine']['exit_temp_K'] = float('nan')
    g = cg.build_cycle_graph(r)
    n = {x['id']: x['quantities'] for x in g['nodes']}
    q = n['regen_jacket']['exit_temperature']
    assert q['value'] is None and q['status'] == 'absent_in_response'
    assert q['source_path'] == 'cooling_system.coolant_exit_temperature'
    assert n['turbine_0']['mean_diameter']['status'] == 'null_in_response'
    assert n['turbine_0']['exit_temperature'][
        'status'] == 'not_finite_in_response'
    # çap saklıyken termodinamik kalır (OH-D37-T2 dersi)
    assert n['turbine_0']['power']['value'] == 9.0e4
    json.dumps(g, allow_nan=False)


# ===========================================================================
# Topoloji
# ===========================================================================
def test_gg_topolojisi():
    g = cg.build_cycle_graph(_yanit())
    k = _kenarlar(g)
    assert {('tank_fuel', 'pump_fuel'), ('pump_fuel', 'feed_line_fuel'),
            ('feed_line_fuel', 'regen_jacket'), ('regen_jacket', 'injector'),
            ('feed_line_fuel', 'preburner_0'), ('preburner_0', 'turbine_0'),
            ('turbine_0', 'turbine_exhaust_nozzle'),
            ('injector', 'chamber'), ('chamber', 'nozzle')} <= k
    assert ('turbine_0', 'injector') not in k
    assert g['shafts'][0]['members'] == ['pump_oxidizer', 'pump_fuel',
                                         'turbine_0']
    assert g['shaft_architecture'] == 'not_selected'
    assert any('no shaft architecture' in n for n in g['notes'])
    assert not [n for n in g['nodes'] if n['kind'] == 'gearbox']


def test_disli_yalniz_secilince_cizilir():
    from hrma.analysis.rotor_design import resolve_shafts
    r = _yanit()
    r['detailed_feed_system']['turbopump_design'] = {
        'shaft_architecture': resolve_shafts(
            'geared', oxidizer_speed_rpm=14237.5, oxidizer_power_W=5e4,
            fuel_speed_rpm=83097.5, fuel_power_W=4e4)}
    g = cg.build_cycle_graph(r)
    d = [n for n in g['nodes'] if n['kind'] == 'gearbox']
    assert d[0]['quantities']['ratio']['value'] == 83097.5 / 14237.5
    assert not any('no shaft architecture' in n for n in g['notes'])
    assert cg.verify_graph(r, g) == []


CEVRIMLER = {
    'gas_generator': (('rp1', 70.0, 8.0, 2.4), {}),
    'staged_fuel_rich': (('rp1', 150.0, 82.0, 2.7), {}),
    'staged_ox_rich': (('rp1', 150.0, 82.0, 2.7),
                       {'preburner_mode': 'ox_rich'}),
    'full_flow_staged_combustion': (('ch4', 300.0, 670.0, 3.6), {}),
    'expander': (('lh2', 30.0, 15.0, 5.0),
                 {'regen_heat_kw': 6000.0, 'rho_fuel': 70.0}),
    'pressure_fed': (('rp1', 20.0, 8.0, 2.4), {'tank_pressure_bar': 35.0}),
    'tap_off': (('rp1', 70.0, 8.0, 2.4), {}),
}


def _coz(ad):
    (yakit, pc, m, mr), kw = CEVRIMLER[ad]
    tip = 'staged_combustion' if ad.startswith('staged') else ad
    sol = cpb.solve_cycle(tip, pc, m, mr, yakit, 'lox', **kw)
    return {'detailed_feed_system': {'engine_cycle_solution':
                                     sol.to_dict()}}


@pytest.mark.parametrize('ad', sorted(CEVRIMLER))
def test_gercek_cevrim_cozumu(ad):
    r = _coz(ad)
    g = cg.build_cycle_graph(r)
    assert g['status'] == 'drawn'
    assert cg.verify_graph(r, g) == []
    # yetim düğüm yok
    uc = {x for e in g['edges'] for x in (e['from'], e['to'])}
    assert uc == {n['id'] for n in g['nodes']}
    assert len({e['id'] for e in g['edges']}) == len(g['edges'])
    # bütün debiler çözümden; süreklilik çözücünün kendi artığı mertebesinde
    assert all(e['quantities']['mass_flow']['status'] == 'reported'
               for e in g['edges'])
    art = {x['node']: x['relative'] for x in cg.continuity_residuals(g)}
    assert 'injector' in art
    if ad != 'tap_off':
        assert max(abs(v) for v in art.values()) < 1e-9
    acik = ad in ('gas_generator', 'tap_off')
    assert (('turbine_0', 'turbine_exhaust_nozzle') in _kenarlar(g)) == acik


def test_tap_off_debisi_pompada_kapanir_enjektorde_ayrisir():
    """v310/model-kalemleri tap-off debisini düzeltti: pompalar odadan çekilen
    gazı da basar, besleme hatları kapanır. Grafiğin enjektör → oda kenarı ise
    hâlâ çekilen gaz HARİÇ akışı taşır; fark türbin debisi kadar enjektöre ve
    odaya taşındı (``cycle_graph`` yaması bağlamada)."""
    r = _coz('tap_off')
    g = cg.build_cycle_graph(r)
    art = {x['node']: x['residual_kg_s']
           for x in cg.continuity_residuals(g)}
    m = r['detailed_feed_system']['engine_cycle_solution'][
        'turbine_mdot_total_kg_s']
    assert art['chamber'] == pytest.approx(-m, rel=1e-9)
    assert art['injector'] == pytest.approx(m, rel=1e-9)
    assert abs(art['feed_line_oxidizer']) + abs(art['feed_line_fuel']) < 1e-12
    assert any('tapped' in n for n in g['notes'])


def test_kademeli_yanma_boost_kolu():
    g = cg.build_cycle_graph(_coz('staged_fuel_rich'))
    e = {x['id']: x['quantities'] for x in g['edges']}
    b = e['pump_oxidizer->preburner_0']
    assert b['pressure']['source_path'].endswith('boost_stage_discharge_bar')
    assert (b['pressure']['value']
            > e['pump_oxidizer->feed_line_oxidizer']['pressure']['value'])


def test_ffsc_turbinleri_dogru_yakiciya_bagli():
    g = cg.build_cycle_graph(_coz('full_flow_staged_combustion'))
    k = _kenarlar(g)
    assert {('preburner_0', 'turbine_0'), ('preburner_1', 'turbine_1'),
            ('turbine_0', 'injector'), ('turbine_1', 'injector')} <= k
    assert ('preburner_1', 'turbine_0') not in k


def test_acik_cevrim_kumesi_motorla_ayni():
    assert set(cg.OPEN_CYCLES) == set(cpb.OPEN_CYCLE_TYPES)


# ===========================================================================
# Fail-closed
# ===========================================================================
def test_cozum_yoksa_bos_grafik():
    assert cg.build_cycle_graph({})['status'] == 'no_cycle_solution'
    r = _yanit()
    r['detailed_feed_system']['engine_cycle_solution']['converged'] = False
    g = cg.build_cycle_graph(r)
    assert g['status'] == 'cycle_not_converged'
    assert g['nodes'] == [] and g['edges'] == []
    with pytest.raises(ValueError):
        cg.build_cycle_graph(None)


@pytest.mark.parametrize('yol, deger, ileti', [
    (('main_chamber', 'inlet_streams', 0, 'label'), 'mystery', 'mystery'),
    (('shafts', 0, 'pumps', 0, 'propellant'), 'coolant', 'coolant')])
def test_bilinmeyen_etiket_ret(yol, deger, ileti):
    r = _yanit()
    x = r['detailed_feed_system']['engine_cycle_solution']
    for p in yol[:-1]:
        x = x[p]
    x[yol[-1]] = deger
    with pytest.raises(ValueError, match=ileti):
        cg.build_cycle_graph(r)
