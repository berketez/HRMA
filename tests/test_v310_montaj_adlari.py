"""Tam motor montajındaki her parçanın iki dilde adı var.

Ekran, sözlükte bulamadığı parçayı ham kimliğiyle yazar ("ox 1 main valve
body"). Aşağıdaki liste örnek hibrit, sıvı ve uzay motorunun tam montajından
(B16, 394 parça) aile başına bir addır; ad kuran işlev ürünün kendi
``static/ui/js/montaj.js`` dosyasından okunur.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

KOK = Path(__file__).resolve().parents[1]
UI = KOK / 'hrma' / 'static' / 'ui'
PARCALAR = """
actuator_1_bracket_lower actuator_1_bracket_upper actuator_1_cylinder
actuator_1_pin_lower actuator_1_pin_upper actuator_1_rod
actuator_1_rod_end_ball_lower actuator_1_rod_end_ball_upper
aft_closure_bolts aft_closure_nuts aft_closure_washers
aft_flange_nozzle_retainer case_aft_flange case_aft_flange_weld
case_forward_flange case_forward_flange_weld case_tube chamber_liner_post
chamber_liner_pre chamber_liner_wall coolant_inlet_manifold cooling_jacket
dome_flange exit_cone_liner forward_closure_bolts forward_closure_nuts
forward_closure_washers fuel_1_engine_clamp fuel_1_engine_clamp_bolts
fuel_1_engine_clamp_cap fuel_1_engine_clamp_nuts
fuel_1_engine_clamp_washers_head fuel_1_engine_clamp_washers_nut
fuel_bolts_casing fuel_bolts_manifold fuel_disc_spacer_1
fuel_gallery_cover_1 fuel_grain fuel_manifold_ring fuel_nozzle_ring
fuel_shaft_nut fuel_stator_3 fuel_supply_diffuser fuel_supply_pipe
fuel_turbine_casing fuel_turbine_disc_1 fuel_turbine_manifold
gimbal_engine_joint_bolts gimbal_engine_joint_nuts
gimbal_engine_joint_washers_head gimbal_engine_joint_washers_nut
gimbal_pin_engine_axis gimbal_pin_vehicle_axis gimbal_ring
gimbal_vehicle_joint_bolts gimbal_vehicle_joint_nuts
gimbal_vehicle_joint_washers_head gimbal_vehicle_joint_washers_nut
gimbal_yoke_engine gimbal_yoke_vehicle head_end_bolts head_end_flange
head_end_flange_weld head_end_nuts head_end_washers igniter igniter_port
injector_face_plate injector_plate mount_gimbal_flange mount_stub
nozzle_entry_liner nozzle_housing oring_head_flange oring_nozzle_flange
oring_nozzle_housing oring_oxidizer_dome ox_1_filter_bolts
ox_1_filter_element ox_1_filter_housing ox_1_filter_inlet ox_1_filter_nuts
ox_1_filter_seal ox_1_filter_washers_head ox_1_filter_washers_nut
ox_1_flex_joint_1_bellows ox_1_flex_joint_1_end_a ox_1_flex_joint_1_end_b
ox_1_flex_joint_1_pin ox_1_interface_bolts ox_1_interface_flange
ox_1_interface_flange_seal ox_1_interface_nuts ox_1_interface_washers_head
ox_1_interface_washers_nut ox_1_main_valve_ball ox_1_main_valve_body
ox_1_pipe_1 ox_1_pressure_port ox_1_supply_flange ox_1_temperature_port
ox_1_valve_inlet_bolts ox_1_valve_inlet_flange ox_1_valve_inlet_flange_seal
ox_1_valve_inlet_nuts ox_1_valve_inlet_washers_head
ox_1_valve_inlet_washers_nut ox_1_valve_outlet_bolts
ox_1_valve_outlet_flange ox_1_valve_outlet_flange_seal
ox_1_valve_outlet_nuts ox_1_valve_outlet_washers_head
ox_1_valve_outlet_washers_nut ox_1_vehicle_clamp ox_1_vehicle_clamp_bolts
ox_1_vehicle_clamp_cap ox_1_vehicle_clamp_nuts
ox_1_vehicle_clamp_washers_head ox_1_vehicle_clamp_washers_nut
ox_bearing_1_balls ox_bearing_1_cage ox_bearing_1_inner_race
ox_bearing_1_outer_race ox_bolts_center ox_bolts_inlet
ox_bolts_stage_2_front ox_bolts_stage_2_volute ox_center_housing
ox_impeller_1 ox_inducer ox_inlet_housing ox_labyrinth_sleeve
ox_pump_discharge_bolts ox_pump_discharge_flange ox_pump_discharge_seal
ox_pump_discharge_washers_head ox_shaft ox_shaft_seal_1 ox_spinner
ox_stage_2_inlet_housing ox_supply_arm_1 ox_supply_tee ox_supply_trunk
ox_volute_housing_1 ox_wear_ring_1 oxidizer_inlet_port
oxidizer_manifold_dome propellant_inlet_fuel_1 propellant_inlet_oxidizer_1
throat_insert_insulator throat_insert_ring_1_of_2 thrust_frame_foot_ring
thrust_frame_leg thrust_frame_plate vehicle_interface_plate
""".split()


@pytest.fixture(scope='module')
def adlar():
    if not shutil.which('node'):
        pytest.skip('node yok')
    kaynak = (UI / 'js' / 'montaj.js').read_text(encoding='utf-8')
    islev = kaynak[kaynak.index('const var_ = k =>'):
                   kaynak.index('const olcuAd = a =>')].replace('export ', '')
    betik = (
        "global.window = global; const D = {}; let L;"
        "global.I18N = {register: d => { for (const l in d)"
        " Object.assign(D[l] = D[l] || {}, d[l]); }, has: k => k in D[L]};"
        + ''.join('require(%s);' % json.dumps(str(p))
                  for p in sorted((UI / 'i18n').glob('i18n_ui*.js')))
        + "const T = k => D[L][k]; const TF = (k, p) =>"
          " T(k).replace(/\\{(\\w+)\\}/g, (_, a) => p[a]);"
        + islev
        + "const R = {}; for (L of ['tr', 'en']) R[L] = %s.map(parcaAd);"
          "process.stdout.write(JSON.stringify(R));" % json.dumps(PARCALAR))
    r = subprocess.run(['node'], input=betik, capture_output=True, text=True,
                       timeout=60)
    assert r.returncode == 0, r.stderr[-600:]
    return json.loads(r.stdout)


def test_her_parcanin_turkce_adi_var(adlar):
    ham = [p for p, a in zip(PARCALAR, adlar['tr']) if a == p.replace('_', ' ')]
    assert ham == []


def test_kaliptan_artik_kalmaz(adlar):
    for a in adlar['tr'] + adlar['en']:
        assert '{' not in a and '  ' not in a and ' :' not in a, a
        assert a == a.strip() and not a.startswith('.'), a


@pytest.mark.parametrize('ad, tr, en', [
    ('ox_1_pipe_1', 'Oksitleyici 1: 1. boru', 'Oxidizer 1: pipe 1'),
    ('ox_shaft', 'Oksitleyici: mil', 'Oxidizer: shaft'),
    ('actuator_1_bracket_lower', 'Eyleyici 1: alt braket',
     'Actuator 1: lower bracket'),
])
def test_ornek_adlar(adlar, ad, tr, en):
    i = PARCALAR.index(ad)
    assert (adlar['tr'][i], adlar['en'][i]) == (tr, en)
