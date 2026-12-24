# -*- coding: utf-8 -*-
"""V310/G2 — elektrikli pompa, açık genleştirici ve çok oda /calculate_liquid'de.

Beklentiler yayımlanmış motorlardan ya da yanıtın dışında kurulan hesaptan:
ölçütler docs/scofield/raw/OH/V310/son-sivi-cevrim/OLCUT.md (A1-A9, C1, O1).
"""
import copy
import math

import pytest

from hrma.analysis import cycle_graph, liquid_orifice
from hrma.constants import G_0

LBF_N = 4.4482216152605

#: Yu, Kwak & Kim 2020 (Tablo 3 ve 5) kümesi, form birimiyle.
YU_2020 = dict(electric_motor_efficiency=98, electric_inverter_efficiency=95,
               electric_motor_power_density=5.3,
               electric_inverter_power_density=60,
               electric_pump_power_density=20, battery_specific_energy=198,
               battery_specific_power=6.95, battery_pack_factor=1.1)

ORTAK = dict(cooling_type='regenerative', chamber_material='cucrzr',
             safety_factor=2.0)
MOTOR = {
    'elektrikli': dict(ORTAK, fuel_type='rp1', oxidizer_type='lox',
                       thrust=25000, chamber_pressure=50, mixture_ratio=2.3,
                       nozzle_expansion_ratio=8, max_burn_duration=30,
                       injector_type='unlike_impinging',
                       engine_cycle='electric_pump', **YU_2020),
    # Rocket Lab Rutherford: 5 600 lbf deniz seviyesi (yayımlanan)
    'rutherford': dict(ORTAK, fuel_type='rp1', oxidizer_type='lox',
                       thrust=5600 * LBF_N, chamber_pressure=55,
                       mixture_ratio=2.5, max_burn_duration=162,
                       injector_type='unlike_impinging',
                       engine_cycle='electric_pump', **YU_2020),
    'sizdirma': dict(ORTAK, fuel_type='lh2', oxidizer_type='lox',
                     thrust=100000, chamber_pressure=36, mixture_ratio=5.5,
                     nozzle_expansion_ratio=11, max_burn_duration=300,
                     injector_type='coaxial', engine_cycle='expander_bleed',
                     turbine_expansion_ratio=8),
    # LE-9 (JAXA/MHI): oda O/F'si motor O/F'si 5,9 ve sızdırma payından
    'le9': dict(ORTAK, fuel_type='lh2', oxidizer_type='lox', thrust=1471000,
                chamber_pressure=100, mixture_ratio=7.184,
                nozzle_expansion_ratio=37, max_burn_duration=300,
                injector_type='coaxial', engine_cycle='expander_bleed',
                design_ambient_mode='vacuum', characteristic_length=1.6,
                bleed_turbine_arrangement='series',
                bleed_coolant_branch='bleed', bleed_turbine_inlet_temp=443,
                bleed_turbine_inlet_pressure=83, bleed_turbine_efficiency=65,
                turbine_expansion_ratio=8.5,
                oxidizer_turbine_expansion_ratio=2.5,
                oxidizer_turbine_efficiency=71,
                oxidizer_pump_discharge_pressure=179,
                fuel_pump_discharge_pressure=191),
}


@pytest.fixture(scope='module')
def uc():
    from hrma.app import app
    istemci, kayit = app.test_client(), {}

    def cagir(ad, **ek):
        anahtar = (ad, tuple(sorted((k, repr(v)) for k, v in ek.items())))
        if anahtar not in kayit:
            govde = {k: v for k, v in dict(MOTOR[ad], **ek).items()
                     if v is not None}
            r = istemci.post('/calculate_liquid', json=govde)
            kayit[anahtar] = (r.status_code, r.get_json())
        return kayit[anahtar]
    return cagir


def cevrim(y):
    return y['detailed_feed_system']['engine_cycle_solution']


def kodlar(y):
    return {w.get('code') for w in cevrim(y).get('warnings') or []}


def test_rutherford_pompa_gucu_ve_batarya(uc):
    kod, y = uc('rutherford')
    assert kod == 200
    c = cevrim(y)
    # Yayımlanan: motor başına iki 37 kW'lık fırçasız motor (74 kW)
    assert c['pump_power_total_W'] == pytest.approx(74e3, rel=0.25)
    # Dokuz motorluk birinci kademe bataryası: OLCUT.md A2 bandı
    assert 0.5e6 < 9 * c['electric_drive']['battery_power_W'] < 1.0e6
    # Batarya gücü = Σ P / (η_motor η_evirici), bağımsız toplam
    assert c['electric_drive']['battery_power_W'] == pytest.approx(
        c['pump_power_total_W'] / (0.98 * 0.95), rel=1e-9)


def test_elektrikli_turbin_yok_kutle_kendi_kaleminden(uc):
    _, y = uc('elektrikli')
    c, cm = cevrim(y), y['component_sizing']['component_masses']
    assert not c.get('preburners')
    assert not (c.get('turbine_power_total_W') or 0)
    assert cm['electric_pump_assembly'] == c['feed_system_mass']['total_kg']
    assert 'turbopump_assembly' not in cm
    toplam = sum(v for k, v in cm.items()
                 if v is not None and k != 'total_dry_mass')
    assert cm['total_dry_mass'] == pytest.approx(toplam, rel=1e-12)
    # 13 motorluk bağıntı kapsamıyor: parça toplamı, aralık etiketiyle
    t = y['component_sizing']['engine_total']
    assert t['method'] == 'sum_of_items' and t['relation_not_covering']
    assert t['low_kg'] < cm['total_dry_mass'] < t['high_kg']


def test_batarya_verisi_yoksa_motor_kutlesi_yayimlanmaz(uc):
    kod, y = uc('elektrikli', battery_specific_energy=None)
    assert kod == 200
    assert y['engine_mass_estimate'] is None
    assert y['thrust_to_weight'] is None
    assert y['design_summary']['masses']['engine_mass_kg'] is None
    assert y['component_sizing']['component_masses']['total_dry_mass'] is None
    assert 'warn.cycle.electric_mass_inputs_missing' in kodlar(y)


def test_le9_ucdan_yeniden_cikar(uc):
    kod, y = uc('le9')
    assert kod == 200
    c = cevrim(y)
    t = {tuple(p['propellant'] for p in s['pumps'])[0]: s['turbine']
         for s in c['shafts']}
    assert t['fuel']['mdot_kg_s'] == pytest.approx(9.1, rel=0.15)
    assert t['oxidizer']['mdot_kg_s'] == pytest.approx(8.3, rel=0.15)
    assert t['oxidizer']['inlet_temp_K'] == pytest.approx(318, rel=0.05)
    assert y['isp_vacuum'] == pytest.approx(425, rel=0.03)
    assert c['engine_mr'] == pytest.approx(5.87, rel=0.05)
    assert y['total_mass_flow'] == pytest.approx(354.6, rel=0.05)
    # Motor Isp'si bağımsız: itki / (toplam debi · g0)
    assert y['isp_vacuum'] == pytest.approx(
        1471000 / (y['total_mass_flow'] * G_0), rel=1e-6)


@pytest.mark.parametrize('ad', ['elektrikli', 'sizdirma', 'le9'])
def test_guc_dengesi_yayimlanan_sayilardan_kapanir(uc, ad):
    _, y = uc(ad)
    c = cevrim(y)
    rho = {'oxidizer': y['oxidizer_density'], 'fuel': y['fuel_density']}
    for mil in c['shafts']:
        # P = m·Δp/(ρ·η), yayımlanan debi, basınç ve verimden elle
        pompa = sum(p['mdot_kg_s'] * p['dp_bar'] * 1e5
                    / (rho[p['propellant']] * p['efficiency'])
                    for p in mil['pumps'])
        surucu = (mil['turbine']['power_W'] if mil.get('turbine')
                  else mil['motor']['shaft_power_W'])
        assert surucu == pytest.approx(pompa, rel=1e-9)


def test_sizdirma_enjektorden_gecmez(uc):
    _, y = uc('sizdirma')
    c = cevrim(y)
    yakit = y['injection_system']['circuit_request']['spec']['mdot_fuel']
    assert yakit + c['bleed']['mdot_kg_s'] == pytest.approx(
        y['fuel_flow'], rel=1e-9)
    assert c['regen_jacket']['heat_available_kw'] \
        >= c['regen_jacket']['heat_required_kw'] * (1 - 1e-9)


def test_cok_oda_toplamlar_n_kat_geometri_ayni(uc):
    _, tek = uc('elektrikli', thrust=25000)
    kod, iki = uc('elektrikli', thrust=50000, chamber_count=2)
    assert kod == 200 and iki['chamber_count'] == 2
    for k in ('thrust', 'total_mass_flow', 'oxidizer_flow', 'fuel_flow'):
        assert iki[k] == pytest.approx(2 * tek[k], rel=1e-9), k
    for k in ('throat_diameter_mm', 'exit_diameter_mm',
              'chamber_diameter_mm'):
        assert iki[k] == tek[k], k
    blok = iki['multi_chamber']
    assert blok['n_chambers'] == 2
    # must_resize: pompa ve hat bütün motorun debisiyle boyutlanır
    pompa = iki['detailed_feed_system']['turbopump_analysis']
    assert pompa['oxidizer_pump']['design_flow_rate'] == pytest.approx(
        iki['oxidizer_flow'], rel=1e-9)
    cap = iki['exit_diameter_mm']
    assert blok['minimum_pitch_circle_diameter_mm'] == pytest.approx(
        cap / math.sin(math.pi / 2), rel=1e-6)


@pytest.mark.parametrize('ek,alan', [
    (dict(chamber_count=0), 'chamber_count'),
    (dict(chamber_count=2.5), 'chamber_count'),
    (dict(chamber_count=99), 'chamber_count'),
    (dict(electric_motor_efficiency=140), 'electric_motor_efficiency')])
def test_gecersiz_girdi_adiyla_reddedilir(uc, ek, alan):
    kod, y = uc('elektrikli', **ek)
    assert kod == 422
    assert alan in {f.get('field') for f in y['invalid_fields']}


@pytest.mark.parametrize('ad,ek,uyari', [
    ('elektrikli', dict(electric_motor_efficiency=None),
     'warn.cycle.electric_drive_inputs_missing'),
    ('sizdirma', dict(cooling_type='ablative'),
     'warn.cycle.expander_bleed_needs_jacket'),
    ('elektrikli', dict(fuel_pump_discharge_pressure=20), None)])
def test_eksik_ya_da_yetersiz_girdi_500_degil(uc, ad, ek, uyari):
    kod, y = uc(ad, **ek)
    assert kod in (200, 422)
    if uyari:
        assert kod == 422
        assert uyari in {f.get('reason') for f in y['invalid_fields']}


@pytest.mark.parametrize('ad,ek', [
    ('elektrikli', {}), ('sizdirma', {}), ('le9', {}),
    ('elektrikli', dict(thrust=50000, chamber_count=2))])
def test_cevrim_semasi_yanitin_kopyasidir(uc, ad, ek):
    _, y = uc(ad, **ek)
    g = cycle_graph.build_cycle_graph(y)
    assert g['status'] == 'drawn'
    assert cycle_graph.verify_graph(y, g) == []
    # düğümde giren ve çıkan debi eşit (tank, enjektör, oda dışında da)
    for d in g['nodes']:
        gi = [k['quantities']['mass_flow']['value'] for k in g['edges']
              if k['to'] == d['id'] and k['phase'] != 'electric']
        ci = [k['quantities']['mass_flow']['value'] for k in g['edges']
              if k['from'] == d['id'] and k['phase'] != 'electric']
        if gi and ci:
            assert sum(gi) == pytest.approx(sum(ci), rel=1e-6), d['id']


def test_sema_ucu(uc):
    from hrma.app import app
    c = app.test_client()
    _, y = uc('elektrikli')
    r = c.post('/api/cycle-graph', json={'motor_data': y})
    assert r.status_code == 200 and r.get_json()['cycle_type'] \
        == 'electric_pump'
    assert c.post('/api/cycle-graph', json={}).status_code == 400
    bozuk = copy.deepcopy(y)
    cevrim(bozuk)['shafts'][0]['pumps'][0]['propellant'] = 'su'
    assert c.post('/api/cycle-graph',
                  json={'motor_data': bozuk}).status_code == 422


def test_surucu_kumesi_kaynaktan(uc):
    from hrma.app import app
    k = app.test_client().get('/api/electric-drive-sets').get_json()['sets']
    yu = k['yu_2020']['fields']
    assert {a: yu[a] for a in YU_2020} == pytest.approx(YU_2020)
    assert 'Yu' in k['yu_2020']['source']


# --- enjektör delikleri (O1) ------------------------------------------------
def devre(**ek):
    d = dict(flow_model='SPI', orifice_inlet='sharp', delta_p_bar=11.0,
             cd=0.78, velocity_m_s=0.78 * math.sqrt(2 * 11e5 / 1141.7),
             vapor_pressure_bar=1.01325, orifice_d_mm=2.47, l_over_d=4.0)
    d.update(ek)
    return d


def test_delik_hukmu_boydan_bagimsizsa_verilir():
    h = liquid_orifice.circuit_hole_state(devre(), pc_bar=50, mu=1.9e-4,
                                          length_known=False)
    assert (h['status'], h['regime']) == ('any_length', 'full')
    # K = (p1 - pv) / (p1 - p2), elle
    assert h['cavitation_number'] == pytest.approx((61 - 1.01325) / 11)


def test_delik_hukmu_boya_bagliysa_verilmez():
    h = liquid_orifice.circuit_hole_state(
        devre(delta_p_bar=30.0, velocity_m_s=0.78 * math.sqrt(
            2 * 30e5 / 1141.7)), pc_bar=10, mu=1.9e-4, length_known=False)
    assert h['status'] == 'not_evaluated' and h['regime'] is None


def test_delik_kopmasi_boyu_verilince_bulunur():
    # K = (40 - 1,01)/30 = 1,30 < K_crit(L/d = 1) ~ 1,8 → kopar, Cd 0,611
    h = liquid_orifice.circuit_hole_state(
        devre(delta_p_bar=30.0, l_over_d=1.0, velocity_m_s=0.78 * math.sqrt(
            2 * 30e5 / 1141.7)), pc_bar=10, mu=1.9e-4, length_known=True)
    assert h['regime'] == 'flipped'
    assert h['mass_flow_ratio'] == pytest.approx(0.611 / 0.78)


def test_delik_hukmu_doymus_siviyi_reddeder():
    h = liquid_orifice.circuit_hole_state(
        devre(vapor_pressure_bar=52.0), pc_bar=20, mu=6e-5,
        length_known=True)
    assert h['status'] == 'not_evaluated' and 'boils' in h['reason']
