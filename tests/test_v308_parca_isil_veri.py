"""Isıl parça testlerinin fikstürü: gerçek motor yanıtlarından kırpıldı
(docs/scofield/raw/OH/V308/parca-isil/fikstur_uret.py). Elle DÜZENLENMEZ."""
import json

SOLID = json.loads(r"""
{"burn_time":2.2770836298925667,"chamber_pressure":40,"chamber_diameter":75,"motor_geometry":{"burn_time":2.2770836298
925667,"chamber_diameter":0.08499999999999999,"chamber_length":0.46399999999999997,"chamber_pressure":40,"exit_diamete
r":0.04781772109380214,"expansion_ratio":6.888141398094979,"grain_design":{"Kn_final":209.88964270829402,"Kn_initial":
221.97766883670081,"burn_profile":"progressive-regressive","burn_profile_source":"detailed_analysis.thrust_profile_ana
lysis.thrust_curve_type (_thrust_shape_report)","burn_profile_status":"classified","burning_surface_final_cm2":547.213
225414643,"burning_surface_initial_cm2":578.7284906810437,"case_free_volume_l":0.7489871045423424,"grain_gap_applies":
true,"grain_gap_mm":2,"grain_gap_source":"user_input","grain_length_mm":360,"grain_type":"bates","inhibitor_config":"o
uter_surface","inner_diameter_mm":32,"number_of_segments":3,"outer_diameter_mm":75,"segment_length_mm":120,"volumetric
_loading":0.808967032967033,"web_available_mm":21.5,"web_basis":"single_sided","web_burnout_mm":21.492784612105048,"we
b_direction":"radial","web_thickness_mm":21.5},"grain_length":0.36,"isp":125.2844504611557,"motor_name":"HRMA_SOLID","
nozzle_angles":{"angles_source":"user_input","convergent_half_angle_deg":45,"convergent_length_basis":"(D_case - d_thr
oat)/(2 tan(convergent half-angle))","convergent_length_mm":33.297733333299085,"convergent_length_status":"computed","
divergent_half_angle_deg":15,"divergent_length_mm":54.88575556718849,"exit_diameter_mm":47.81772109380214,"expansion_r
atio":6.888141398094979,"nozzle_length_mm":88.18348890048757,"nozzle_type":"conical","throat_diameter_mm":18.404533333
401833,"throat_exceeds_case":false},"nozzle_convergent_length":0.033297733333299086,"nozzle_divergent_length":0.054885
75556718849,"nozzle_material":"graphite","port_diameter_final":0.0749855692242101,"port_diameter_initial":0.032,"prope
llant_mass_total":2.4066688885612453,"structural_analysis":{"assembly_integrity":{"closure_joint":{"status":"not_sized
"},"grain_case_bonding":"Inhibited surfaces","joint_reliability_status":"NOT_MODELLED","thermal_barrier_effectiveness"
:96.10226398463473},"case_analysis":{"case_material":"steel","design_mode":"size","design_safety_factor":2.5,"hoop_str
ess_mpa":84.99999999999999,"longitudinal_stress_mpa":42.49999999999999,"material_utilization_percent":33.9999999999999
9,"model_validity_evaluations":{"case_wall_end_of_burn":{"above_derating_curve_data":false,"at_or_above_melting_point"
:false,"derating_curve_last_point_K":973.15,"melting_point_K":1773,"wall_temperature_K":313.5534966741957}},"model_val
idity_limit_exceeded":false,"model_validity_reasons":[],"recommended_wall_thickness_mm":1.6999999999999997,"safety_fac
tor":2.941176470588236,"safety_factor_is_tautological":true,"wall_thickness_at_minimum_clamp":true,"wall_thickness_bel
ow_manufacturing_floor":false,"wall_thickness_hoop_required_mm":1.6999999999999997,"wall_thickness_manufacturing_floor
_mm":2,"wall_thickness_mm":2,"wall_thickness_source":"sized_by_hrma","yield_strength_mpa":250},"end_cap_analysis":{"as
me_ug34_flat_head_thickness":9.311283477587823,"bolt_circle_diameter":135,"bolt_circle_stress":100.00000000000001,"cas
e_material":"steel","design_mode":"size","design_pressure_bar":40,"design_safety_factor_target":2.5,"dished_head_thick
ness":1.7068273092369475,"earned_safety_factor":2.4999999999999996,"flat_head_thickness":9.4413154538973,"governing_co
ndition":"stress","head_safety_factor":2.4999999999999996,"head_safety_factor_by_type":{"dished":2.4999999999999996,"f
lat":0.08170603909107782},"head_stress":100.00000000000001,"head_stress_by_type_MPa":{"dished":100.00000000000001,"fla
t":3059.7493500000005},"head_stress_model":"2:1 ellipsoidal head membrane, inverse of ASME VIII-1 UG-32(d)","head_thic
kness_field_by_type":{"dished":"dished_head_thickness","flat":"flat_head_thickness"},"head_thickness_used_mm":1.706827
3092369475,"head_thickness_used_type":"dished","poisson_ratio":0.29,"recommended_type":"dished","safety_factor_is_taut
ological":true,"safety_factor_reads_back_target":true,"safety_factor_verdict":"PASS","status":"modelled","yield_streng
th_used_MPa":250},"grain_structural":{"allowable_concentration_factor":5.318852871633758,"bore_hoop_stress_mpa":2.1312
92642448829,"bore_radial_stress_mpa":-4,"bore_strain_percent":0.37602092937488474,"case_radial_expansion_mm":0.0140625
,"circular_port_bore_strain_percent":0.37602092937488474,"circular_port_max_grain_stress_mpa":5.3172486882074725,"crac
k_propagation_risk":"capability_not_exceeded","cure_temperature_k":398,"free_thermal_strain":0,"grain_elastic_modulus_
mpa":1000,"grain_poisson_ratio":0.35,"grain_support":"cartridge_loaded","grain_support_source":"user input","grain_the
rmal_expansion_1k":8e-05,"load_set":{"bore_pressure":true,"case_expansion_under_pressure":true,"cure_cooldown_shrinkag
e":false,"section_shape":"circular port (closed form)","stress_concentration_factor":1},"max_grain_stress_mpa":5.31724
86882074725,"pressure_only_bore_strain_percent":0.37602092937488474,"propellant_type":"kndx","small_strain_limit":0.05
,"small_strain_limit_exceeded":false,"storage_temperature_k":298,"strain_capability_percent":2,"strain_margin_of_safet
y":4.318852871633758,"strain_safety_factor":5.318852871633758,"stress_concentration_basis":"circular port: the closed-
form hollow-cylinder solution is the port itself, factor 1","stress_concentration_factor":1,"stress_concentration_stat
us":"circular_port","structural_efficiency":81.19895353125577,"thermal_bore_strain_ratio":0,"thermal_expansion_compati
bility":"thermal_within_capability","thermal_only_bore_strain_percent":0}},"throat_diameter":0.018404533333401835,"thr
ust":1298.539636737809,"total_impulse":2956.883349582305},"cad_design":{"assembly_sequence":{},"case_design":{"design_
pressure_bar":100,"design_safety_factor":2.5,"grain_outer_diameter":75,"inner_diameter":84.99999999999999,"insulation_
thickness":3,"length":463.99999999999994,"material":"steel","outer_diameter":89,"safety_factor":2.5,"surface_finish":"
NOT_DEFINED","thickness_source":"hoop_stress_sized","threads":"NOT_DEFINED","wall_thickness":2,"wall_thickness_at_mini
mum_clamp":true,"wall_thickness_below_manufacturing_floor":false,"wall_thickness_hoop_required_mm":1.6999999999999997,
"wall_thickness_manufacturing_floor_mm":2,"wall_thickness_mm":2,"yield_strength_mpa":250},"grain_geometry":{"burning_s
urfaces":{"core_surface":0.036191147369354415,"end_surfaces":0.02168170169874996,"inhibited_surfaces":0.08482300164692
441,"outer_surface":0},"core_diameter":32,"grain_volume":1300.9021019249974,"length":360,"manufacturing_tolerances":{"
note":"Grain tolerances are NOT_DEFINED by HRMA; set them in your detail drawings."},"outer_diameter":75,"propellant_m
ass":2.4066688885612453,"structural_analysis":{"hoop_stress_mpa":2.131292642448829},"type":"BATES (Cylindrical)","web_
thickness":21.5},"igniter_system":{"electrical_system":{"bridge_wire":"NOT_DEFINED","safety_features":["Continuity tes
t","Arming switch","Safety key"],"status":"NOT_MODELLED"},"igniter_case":{"material":"NOT_DEFINED","status":"NOT_MODEL
LED"},"igniter_grain":{"burn_time_status":"NOT_MODELLED","charge_record":"black_powder","charge_volume_cm3":2.48552558
0621683,"flame_temperature_k":1915.7,"free_volume_l":0.7489871045423424,"gas_mass_fraction":0.44999999999999996,"gas_m
ass_g":1.8455027436115994,"gas_molecular_weight_g_mol":65.411,"ignition_pressure_bar":6,"ignition_pressure_fraction_of
_pc":0.15,"ignition_pressure_source":"igniter_pressure_fraction input","mass":4.1011172080257765,"mass_status":"sized"
,"material":"Black Powder (KNO3/Charcoal/Sulfur)","sizing_module":"hrma.analysis.igniter_sizing.pyrotechnic_charge_mas
s (HRMA 3.0.7)"},"igniter_type":"Pyrotechnic","ignition_energy_and_window":{"ignition_energy":{"missing_inputs":["prop
ellant_specific_heat_J_kg_K","propellant_ignition_temperature_K"],"status":"NOT_MODELLED"},"safe_ignition_window":{"st
atus":"NOT_APPLICABLE"},"status":"NOT_MODELLED","torch_path":{"status":"NOT_APPLICABLE"}},"installation":{"alignment":
"Aimed at grain core center","basis":"Installation practice, not a computed result.","mounting":"Forward closure threa
ded port","wire_routing":"Sealed electrical feedthrough"}},"insulation_system":{"aft_insulation":{"T_recovery_K":1691.
9917622004007,"T_surface_K":2050,"b_prime":0,"blockage_basis":"no blowing: the surface is not ablating, so no pyrolysi
s gas is injected (psi = 1)","blowing_blockage":1,"blowing_gas_fraction":0.5,"blowing_lambda":0.4,"burn_time_s":2.2770
836298925667,"design_margin":1.5,"emissivity":0.9,"emissivity_source":"central materials_db record 'ablative'","flux_b
asis":"surface_energy_balance","function":"Nozzle throat protection","gas_cp_J_kgK":1832.6768236378832,"h_gas_W_m2K":1
8201.951316833623,"heat_flux_kw_m2":18056.185762271693,"material":"Silica-phenolic (MX-2600 class)","model_valid":fals
e,"q_conv_blocked_kw_m2":-6516.4485154537015,"q_net_kw_m2":0,"q_reradiated_kw_m2":901.300662484192,"q_star_mj_kg":8,"r
ecession_rate_mm_s":0,"recession_regime":"no_net_heating","station_radius_m":0.009202266666700917,"station_radius_sour
ce":"throat radius solved by this run","thickness_status":"NOT_MODELLED","total_recession_mm":0},"forward_insulation":
{"T_recovery_K":1695.9617921094164,"T_surface_K":2300,"b_prime":0,"blockage_basis":"no blowing: the surface is not abl
ating, so no pyrolysis gas is injected (psi = 1)","blowing_blockage":1,"blowing_gas_fraction":0.7,"blowing_lambda":0.4
,"burn_time_s":2.2770836298925667,"design_margin":1.5,"emissivity":0.85,"emissivity_source":"default charred-ablative 
emissivity (literature band 0.8-0.9)","flux_basis":"surface_energy_balance","function":"Protect forward closure","gas_
cp_J_kgK":1832.6768236378832,"h_gas_W_m2K":1479.3551477953781,"h_gas_source":"chamber-station Bartz coefficient of thi
s run (_chamber_gas_side)","heat_flux_kw_m2":1473.3812041645754,"material":"EPDM rubber insulation (filled)","model_va
lid":false,"q_conv_blocked_kw_m2":-893.5870323080297,"q_net_kw_m2":0,"q_reradiated_kw_m2":1348.782760619272,"q_star_mj
_kg":4,"recession_rate_mm_s":0,"recession_regime":"no_net_heating","station_radius_m":0.0375,"station_radius_source":"
chamber inner radius of this run","thickness_status":"NOT_MODELLED","total_recession_mm":0},"inhibitor_coating":{"appl
ication":"Brush or spray application","coverage":["Outer grain surface","End faces"],"material":"Silicone rubber","thi
ckness_status":"NOT_MODELLED"},"thermal_barrier":{"application_method":"NOT_DEFINED","density":1200,"layer_order":["pr
opellant_grain","liner","insulation","case"],"liner_thickness":2,"material":"EPDM/phenolic insulation band (SOLID_INSU
LATION)","thermal_conductivity":0.3,"thickness":3,"total_thermal_thickness":5}},"manufacturing_drawings":{"critical_di
mensions":{"status":"NOT_MODELLED"},"drawing_set":{"assembly_drawing":"Overall motor assembly with BOM","case_drawing"
:"Machined case with all dimensions","closure_drawings":"Forward/aft closure details","grain_drawing":"Propellant grai
n geometry","nozzle_drawing":"Nozzle contour and dimensions"},"drawing_standards":{"format":"ANSI Y14.5M-1994","materi
al_callouts":"ASTM standards","revision_control":"Controlled document system","surface_symbols":"ISO 1302","tolerance_
standard":"ISO 2768-1"}},"motor_assembly":{"dry_mass_kg":3.419721408684858,"maximum_diameter":0.089,"overall_length":0
.5521834889004875,"wet_mass_kg":5.826390297246103},"nozzle_design":{"convergent_angle":45,"convergent_length":33.29773
3333299085,"convergent_length_status":"computed","divergent_angle":15,"divergent_length":54.88575556718849,"exit_diame
ter":47.81772109380214,"expansion_ratio":6.888141398094979,"manufacturing":{"machining_method":"CNC turning","status":
"NOT_MODELLED"},"material":"Graphite (isostatic, nozzle insert grade)","material_key":"graphite","performance":{"ambie
nt_pressure":1.01325,"chamber_flame_temperature_k":1695.9672585892881,"erosion_estimate":{"anchor_attributed":false,"b
and_attributed":true,"band_mm_s":[0.0394,0.2017],"chamber_pressure_bar":40,"coefficient_source":"material_record","exp
onent":1,"exponent_attributed":true,"exponent_extrapolated":true,"exponent_valid_pc_bar":[69,450],"material":"graphite
","material_display":"Graphite (isostatic, nozzle insert grade)","nozzle_material_selected":"graphite","rate_mm_s":0.2
017,"status":"computed"},"erosion_rate":"0.202 mm/s","erosion_rate_status":"computed","exit_mach":2.9898521207655158,"
exit_pressure":1.013250056163317,"exit_pressure_basis":"isentropic_area_ratio","exit_temperature_basis":"isentropic st
atic temperature at the exit plane from the same T_c/gamma/M_e set","exit_temperature_k":1172.999986038598,"exit_veloc
ity":1354.3589041472567,"exit_velocity_two_phase_decomposition":{"c_star_delivered_m_s":868.7501711118585,"c_star_rati
o_delivered_over_ideal":0.95,"c_star_single_phase_ideal_m_s":914.4738643282722,"condensed_mass_fraction":0.44,"condens
ed_mass_fraction_source":"kndx","gas_phase_exit_velocity_ms":1425.6409517339546},"nozzle_efficiency":0.95,"throat_gas_
static_temperature_c":1326.3427733634485,"throat_gas_static_temperature_k":1599.4927733634486,"throat_recovery_tempera
ture_c":1418.8417622004008,"throat_recovery_temperature_k":1691.9917622004007,"thrust_coefficient":1.4365945232758703}
,"throat_diameter":18.404533333401833,"throat_exceeds_case":false,"throat_over_case_ratio":0.24539377777869115,"throat
_radius":9.202266666700917,"total_length":88.18348890048757,"total_length_status":"computed","type":"De Laval Nozzle"}
,"quality_control":{"acceptance_criteria":{"dimensional_tolerance":"All dimensions within drawing limits","pressure_te
st":"No leakage or deformation","status":"NOT_MODELLED","surface_finish":"All surfaces meet Ra requirements"},"final_i
nspection":{"documentation":"Complete test records and certificates","status":"NOT_MODELLED"},"in_process_testing":{"a
ssembly_torque":["Torque wrench calibration","Recorded values"],"electrical_continuity":["Resistance measurement","Ins
ulation test"],"thermal_barrier":["Thickness measurement","Adhesion test"]},"incoming_inspection":{"case_material":["M
aterial certification","Hardness test","Surface finish"],"nozzle_components":["Throat diameter","Surface roughness","C
ontour accuracy"],"propellant_grain":["Dimensional check","Density test","Visual inspection"]}},"schema":"hrma.solid.c
ad_design/1"},"nozzle_design":{"convergent_angle":45,"convergent_length":33.297733333299085,"convergent_length_status"
:"computed","divergent_angle":15,"divergent_length":54.88575556718849,"exit_diameter":47.81772109380214,"expansion_rat
io":6.888141398094979,"manufacturing":{"machining_method":"CNC turning","status":"NOT_MODELLED"},"material":"Graphite 
(isostatic, nozzle insert grade)","material_key":"graphite","performance":{"ambient_pressure":1.01325,"chamber_flame_t
emperature_k":1695.9672585892881,"erosion_estimate":{"anchor_attributed":false,"band_attributed":true,"band_mm_s":[0.0
394,0.2017],"chamber_pressure_bar":40,"coefficient_source":"material_record","exponent":1,"exponent_attributed":true,"
exponent_extrapolated":true,"exponent_valid_pc_bar":[69,450],"material":"graphite","material_display":"Graphite (isost
atic, nozzle insert grade)","nozzle_material_selected":"graphite","rate_mm_s":0.2017,"status":"computed"},"erosion_rat
e":"0.202 mm/s","erosion_rate_status":"computed","exit_mach":2.9898521207655158,"exit_pressure":1.013250056163317,"exi
t_pressure_basis":"isentropic_area_ratio","exit_temperature_basis":"isentropic static temperature at the exit plane fr
om the same T_c/gamma/M_e set","exit_temperature_k":1172.999986038598,"exit_velocity":1354.3589041472567,"exit_velocit
y_two_phase_decomposition":{"c_star_delivered_m_s":868.7501711118585,"c_star_ratio_delivered_over_ideal":0.95,"c_star_
single_phase_ideal_m_s":914.4738643282722,"condensed_mass_fraction":0.44,"condensed_mass_fraction_source":"kndx","gas_
phase_exit_velocity_ms":1425.6409517339546},"nozzle_efficiency":0.95,"throat_gas_static_temperature_c":1326.3427733634
485,"throat_gas_static_temperature_k":1599.4927733634486,"throat_recovery_temperature_c":1418.8417622004008,"throat_re
covery_temperature_k":1691.9917622004007,"thrust_coefficient":1.4365945232758703},"throat_diameter":18.404533333401833
,"throat_exceeds_case":false,"throat_over_case_ratio":0.24539377777869115,"throat_radius":9.202266666700917,"total_len
gth":88.18348890048757,"total_length_status":"computed","type":"De Laval Nozzle"},"nozzle_contour":{"points":[[0,0.042
499999999999996],[0.0012806820512807342,0.04237861101700874],[0.0025613641025614684,0.04201621419275117],[0.0038420461
538422024,0.041418094088971555],[0.005122728205122937,0.04059297264363216],[0.006403410256403671,0.039552881985417725]
,[0.007684092307684405,0.038312988978205204],[0.008964774358965139,0.03689137405403566],[0.010245456410245874,0.035308
767559701505],[0.011526138461526607,0.03358824746160959],[0.012806820512807342,0.03175490281706395],[0.014087502564088
075,0.029835467919314667],[0.01536818461536881,0.027857932451361898],[0.016648866666649543,0.025851133333350453],[0.01
7929548717930278,0.02384433421533902],[0.01921023076921101,0.02186679874738625],[0.020490912820491747,0.01994736384963
6957],[0.02177159487177248,0.018114019205091317],[0.023052276923053214,0.016393499106999408],[0.024332958974333945,0.0
1481089261266525],[0.025613641025614683,0.013389277688495701],[0.026894323076895415,0.012149384681283185],[0.028175005
12817615,0.011109294023068752],[0.02945568717945688,0.010284172577729357],[0.03073636923073762,0.009686052473949736],[
0.03201705128201835,0.00932365564969217],[0.033297733333299086,0.009202266666700917],[0.033363464820209236,0.009202881
272576499],[0.03342917332225304,0.009204724875288992],[0.033494835862601456,0.00920779683017076],[0.03356042948049723,
0.009212096063026228],[0.03362593123928379,0.0092176210705075],[0.03369131823442572,0.009224369920640046],[0.033756567
60151791,0.009232340253498273],[0.03382165652428079,0.009241529282030736],[0.03388656224253866,0.009251933793034713],[
0.03395126206017845,0.009263550148279785],[0.03401573335308604,0.009276374285780061],[0.03407995357705742,0.0092904017
21214548],[0.034143900275681885,0.009305627549495231],[0.03420755108819462,0.009322046446482272],[0.08864628243151969,
0.02390886054690107]]},"nozzle_angles":{"angles_source":"user_input","convergent_half_angle_deg":45,"convergent_length
_basis":"(D_case - d_throat)/(2 tan(convergent half-angle))","convergent_length_mm":33.297733333299085,"convergent_len
gth_status":"computed","divergent_half_angle_deg":15,"divergent_length_mm":54.88575556718849,"exit_diameter_mm":47.817
72109380214,"expansion_ratio":6.888141398094979,"nozzle_length_mm":88.18348890048757,"nozzle_type":"conical","throat_d
iameter_mm":18.404533333401833,"throat_exceeds_case":false},"structural_analysis":{"assembly_integrity":{"closure_join
t":{"status":"not_sized"},"grain_case_bonding":"Inhibited surfaces","joint_reliability_status":"NOT_MODELLED","thermal
_barrier_effectiveness":96.10226398463473},"case_analysis":{"case_material":"steel","design_mode":"size","design_safet
y_factor":2.5,"hoop_stress_mpa":84.99999999999999,"longitudinal_stress_mpa":42.49999999999999,"material_utilization_pe
rcent":33.99999999999999,"model_validity_evaluations":{"case_wall_end_of_burn":{"above_derating_curve_data":false,"at_
or_above_melting_point":false,"derating_curve_last_point_K":973.15,"melting_point_K":1773,"wall_temperature_K":313.553
4966741957}},"model_validity_limit_exceeded":false,"model_validity_reasons":[],"recommended_wall_thickness_mm":1.69999
99999999997,"safety_factor":2.941176470588236,"safety_factor_is_tautological":true,"wall_thickness_at_minimum_clamp":t
rue,"wall_thickness_below_manufacturing_floor":false,"wall_thickness_hoop_required_mm":1.6999999999999997,"wall_thickn
ess_manufacturing_floor_mm":2,"wall_thickness_mm":2,"wall_thickness_source":"sized_by_hrma","yield_strength_mpa":250},
"end_cap_analysis":{"asme_ug34_flat_head_thickness":9.311283477587823,"bolt_circle_diameter":135,"bolt_circle_stress":
100.00000000000001,"case_material":"steel","design_mode":"size","design_pressure_bar":40,"design_safety_factor_target"
:2.5,"dished_head_thickness":1.7068273092369475,"earned_safety_factor":2.4999999999999996,"flat_head_thickness":9.4413
154538973,"governing_condition":"stress","head_safety_factor":2.4999999999999996,"head_safety_factor_by_type":{"dished
":2.4999999999999996,"flat":0.08170603909107782},"head_stress":100.00000000000001,"head_stress_by_type_MPa":{"dished":
100.00000000000001,"flat":3059.7493500000005},"head_stress_model":"2:1 ellipsoidal head membrane, inverse of ASME VIII
-1 UG-32(d)","head_thickness_field_by_type":{"dished":"dished_head_thickness","flat":"flat_head_thickness"},"head_thic
kness_used_mm":1.7068273092369475,"head_thickness_used_type":"dished","poisson_ratio":0.29,"recommended_type":"dished"
,"safety_factor_is_tautological":true,"safety_factor_reads_back_target":true,"safety_factor_verdict":"PASS","status":"
modelled","yield_strength_used_MPa":250},"grain_structural":{"allowable_concentration_factor":5.318852871633758,"bore_
hoop_stress_mpa":2.131292642448829,"bore_radial_stress_mpa":-4,"bore_strain_percent":0.37602092937488474,"case_radial_
expansion_mm":0.0140625,"circular_port_bore_strain_percent":0.37602092937488474,"circular_port_max_grain_stress_mpa":5
.3172486882074725,"crack_propagation_risk":"capability_not_exceeded","cure_temperature_k":398,"free_thermal_strain":0,
"grain_elastic_modulus_mpa":1000,"grain_poisson_ratio":0.35,"grain_support":"cartridge_loaded","grain_support_source":
"user input","grain_thermal_expansion_1k":8e-05,"load_set":{"bore_pressure":true,"case_expansion_under_pressure":true,
"cure_cooldown_shrinkage":false,"section_shape":"circular port (closed form)","stress_concentration_factor":1},"max_gr
ain_stress_mpa":5.3172486882074725,"pressure_only_bore_strain_percent":0.37602092937488474,"propellant_type":"kndx","s
mall_strain_limit":0.05,"small_strain_limit_exceeded":false,"storage_temperature_k":298,"strain_capability_percent":2,
"strain_margin_of_safety":4.318852871633758,"strain_safety_factor":5.318852871633758,"stress_concentration_basis":"cir
cular port: the closed-form hollow-cylinder solution is the port itself, factor 1","stress_concentration_factor":1,"st
ress_concentration_status":"circular_port","structural_efficiency":81.19895353125577,"thermal_bore_strain_ratio":0,"th
ermal_expansion_compatibility":"thermal_within_capability","thermal_only_bore_strain_percent":0}},"throat_diameter":18
.404533333401833,"exit_diameter":47.81772109380214,"propellant_type":"kndx","throat_sizing":{"peak_chamber_pressure_ba
r":40.000688162645154}}
""".replace("\n", ""))

HYBRID = json.loads(r"""
{"burn_time":10.414278830711584,"chamber_pressure":30,"chamber_diameter":0.10323023351893838,"chamber_length":0.745340
4326692007,"throat_diameter":0.029986588511227343,"exit_diameter":0.06728953467954998,"chamber_material":"ss_304","noz
zle_material":"graphite","nozzle_geometry":{"estimated_mass":0.6574040022215006,"exit_radius":33.644767339774994,"leng
th_to_diameter_ratio":3.6983312907417383,"nozzle_construction":{"housing":{"density_kg_m3":8000,"design_pressure_bar":
45,"inner_radius_mm":16.568825867288467,"material":"Stainless steel 304 (annealed)","material_key":"ss_304","safety_fa
ctor_target":4,"stress_concentration_factor":2,"thickness_mm":2.7743150317156395},"insert":{"burn_time_s":10.414278830
711584,"density_kg_m3":1800,"erosion_rate_mm_s":0.15128571428571427,"erosion_recession_mm":1.5755316116747953,"materia
l":"Graphite (isostatic, nozzle insert grade)","material_key":"graphite","thickness_mm":1.5755316116747953},"single_wa
ll_rule_thickness_mm":21.59034372808369,"type":"insert_plus_structural_housing"},"surface_area":11011.41265894138,"thr
oat_radius":14.993294255613671,"volume":294053.69080774183,"wall_design_pressure_bar":45,"wall_design_pressure_factor"
:1.5,"wall_material":"graphite","wall_material_density":1800,"wall_material_is_default":false,"wall_material_requested
":"graphite","wall_material_source":"caller","wall_safety_factor":4,"wall_stress_concentration_factor":2,"wall_thickne
ss":4.349846643390435,"wall_thickness_basis":"insert_plus_structural_housing","wall_yield_strength":25000000},"nozzle_
contour":{"convergent":{"chamber_radius":51.61511675946919,"contraction_ratio":11.851128285746995,"length":41.29209340
757536,"throat_curvature_convergent":22.489941383420508},"divergent":{"half_angle":15,"length":69.60824518609343,"type
":"conical"},"length_efficiency":0.95,"points":[[0,0.05161511675946919],[0.0024396483554787332,0.051481609600152016],[
0.0048792967109574665,0.05108303495721531],[0.007318945066436199,0.05042520494646501],[0.009758593421914933,0.04951771
221076202],[0.012198241777393665,0.04837379003768859],[0.014637890132872398,0.04701011938841651],[0.01707753848835113,
0.045446585651731056],[0.019517186843829866,0.04370598867028444],[0.021956835199308595,0.04181371026754923],[0.0243964
8355478733,0.03979734412367717],[0.026836131910266063,0.03768629339750704],[0.029275780265744795,0.035511341962298645]
,[0.03171542862122353,0.033304205507541436],[0.03415507697670226,0.03109706905278422],[0.03659472533218099,0.028922117
617575828],[0.03903437368765973,0.026811066891405694],[0.041474022043138464,0.024794700747533628],[0.04391367039861719
,0.022902422344798418],[0.04635331875409592,0.02116182536335181],[0.04879296710957466,0.019598291626666348],[0.0512326
15465053394,0.018234620977394273],[0.053672263820532126,0.017090698804320837],[0.05611191217601085,0.01618320606861785
3],[0.05855156053148959,0.015525376057867546],[0.06099120888696832,0.015126801414930837],[0.06343085724244706,0.014993
294255613672],[0.06353795384818542,0.014994295635716815],[0.0636450130045782,0.01499729942586548],[0.063751997275375,0
.015002304575699812],[0.06385886925051135,0.015009309335028151],[0.06396559155919003,0.015018311254439044],[0.06407212
6882949,0.015029307186157744],[0.06417843796871071,0.015042293285146922],[0.06428448764180875,0.015057265010451185],[0
.06439023881898706,0.015074217126784965],[0.06449565452136702,0.015093143706363167],[0.06460069788737827,0.01511403813
0973992],[0.06470533218564832,0.015136893094293183],[0.06480952082784679,0.015161700604438895],[0.06491322738147945,0.
015188451986766261],[0.13379313399942158,0.03364476733977499]],"total_length":110.90033859366879},"nozzle_angles":{"co
nvergent_half_angle_deg":30,"divergence_efficiency":0.9829629131445341,"divergence_efficiency_applied_to_cf":true,"div
ergence_efficiency_basis":"contour_geometry","divergent_half_angle_deg":15,"nozzle_type":"conical","thrust_coefficient
_source":"computed_isentropic"},"nozzle_type":"conical","nozzle_material_analysis":{"cooling_assumption":"natural","co
oling_assumption_basis":"uncooled heat-sink / radiation-cooled throat","erosion":{"coupled_to_performance":false,"mode
l":{"a_ref_band_mm_s":[0.069,0.353],"a_ref_mm_s":0.353,"anchor_attributed":false,"band_attributed":true,"exponent":1,"
exponent_attributed":true,"exponent_valid_pc_bar":[69,450],"material":"graphite","material_display":"Graphite (isostat
ic, nozzle insert grade)","model":"r_dot = a_ref*(Pc/70 bar)^1 (empirical)","pc_ref_bar":70,"warnings":[]},"radial_rec
ession_rate_mm_s":0.15128571428571427,"status":"analyzed","throat_area_growth_fraction":0.22120715020558657,"throat_di
ameter_final_mm":33.137651734576934,"throat_diameter_initial_mm":29.986588511227342,"total_radial_recession_mm":1.5755
316116747953},"material":"graphite","material_name":"Graphite (isostatic, nozzle insert grade)","status":"analyzed","t
hroat_thermal":{"allowable_temperature_K":3300,"burn_time_used":false,"gas_properties_basis":{"all_from_caller":true,"
assumed_fields":[],"c_star":{"source":"supplied_by_caller","unit":"m/s","value":1423.4660813865244},"gamma":{"source":
"supplied_by_caller","source_field":"gamma","value":1.1690051112174868},"molecular_weight":{"source":"supplied_by_call
er","unit":"g/mol","value":25.747551775840186}},"gas_recovery_temperature_K":3265.343171416179,"gas_side_reference_wal
l_temperature":2612.2745371329434,"h_g_material":"graphite","status":"analyzed","temperature_kind":"steady_state_equil
ibrium","temperature_margin_K":43.043063841714684,"throat_h_g_W_m2K":9497.587079056959,"throat_heat_flux_MW_m2":6.2607
94530303516,"throat_wall_temperature_K":3256.9569361582853,"utilization":0.9869566473206925,"verdict":"SAFE"},"wall_th
ickness_mm":5.474358261812587,"warnings":[]},"thermal_protection":{"burn_time_s":10.414278830711584,"chamber_liner":{"
T_recovery_K":3265.343171416179,"T_surface_K":2050,"b_prime":0.08434767568248301,"back_face_rise_bound_K":17.5685,"blo
wing_blockage":0.9666403425559015,"blowing_gas_fraction":0.5,"blowing_lambda":0.4,"burn_time_s":10.414278830711584,"co
nduction_allowance_mm":6.251044498108978,"design_margin":1.5,"emissivity":0.9,"emissivity_source":"central materials_d
b record 'ablative'","flux_basis":"surface_energy_balance","h_gas_W_m2K":1579.5578758496295,"heat_flux_kw_m2":3462.932
92297558,"material":"Silica-phenolic (MX-2600 class)","model_valid":true,"q_conv_blocked_kw_m2":1855.664181137623,"q_n
et_kw_m2":954.363518653431,"q_reradiated_kw_m2":901.300662484192,"q_star_mj_kg":8,"recession_allowance_mm":1.331117114
6137295,"recession_rate_mm_s":0.0852110284511992,"recession_regime":"steady_ablation","station_radius_m":0.05161511675
946919,"station_radius_source":"chamber inner radius of this run","thickness":7.582161612722708,"thickness_rule":"rece
ssion x design margin (Level-1 Q*) + conduction allowance","thickness_status":"sized","total_recession_mm":0.887411409
7424863},"nozzle_entry_liner":{"T_recovery_K":3265.343171416179,"T_surface_K":2050,"b_prime":0.1491521718120252,"blowi
ng_blockage":0.9415253229125868,"blowing_gas_fraction":0.5,"blowing_lambda":0.4,"burn_time_s":10.414278830711584,"desi
gn_margin":1.5,"emissivity":0.9,"emissivity_source":"central materials_db record 'ablative'","flux_basis":"surface_ene
rgy_balance","function":"Protect the convergent entry region ahead of the throat","h_gas_W_m2K":11878.876605577212,"he
at_flux_kw_m2":26042.5740103326,"material":"Silica-phenolic (MX-2600 class)","model_valid":false,"q_conv_blocked_kw_m2
":13592.717824682295,"q_net_kw_m2":12691.417162198104,"q_reradiated_kw_m2":901.300662484192,"q_star_mj_kg":8,"recessio
n_rate_mm_s":1.1331622466248306,"recession_regime":"steady_ablation","station_radius_m":0.014993294255613672,"station_
radius_source":"throat radius solved by this run","thickness_status":"NOT_MODELLED","total_recession_mm":11.8010675967
86554},"status":"modelled","wall_temperature_history":{"T_initial_K":293.15}},"structural_analysis":{"buckling_analysi
s":{"applied_axial_stress_MPa":1.6897842445272178,"applied_axial_stress_pressurized_MPa":0,"applied_axial_stress_unpre
ssurized_MPa":1.6897842445272178,"axial_buckling_safety_factor":6158.198619131947,"axial_buckling_safety_factor_unpres
surized":6158.198619131947,"axial_buckling_status":"SAFE","axial_compression_force_N":3000,"buckling_status":"NOT_EVAL
UATED","classical_axial_buckling_stress_MPa":12348.919337364257,"critical_axial_buckling_stress_MPa":10406.02700127843
3,"critical_external_pressure_bar":628.5186424196265,"external_buckling_status":"NOT_EVALUATED","external_pressure_mod
el":"long-cylinder classical form (length-independent); conservative for short cylinders","governing_load_case":"unpre
ssurized","knockdown_factor_gamma":0.8426670153875575,"length_over_radius":14.440351576507133,"pressure_stabilizing_st
ress_MPa":14.14278558991657,"source":"NASA SP-8007 (1968), NTRS 19680026348","stabilizing_pressure_bar":30},"chamber_a
nalysis":{"allowable_stress":53.75,"asme_Sm_MPa":143.33333333333334,"asme_primary_membrane_ratio":0.3124999999999998,"
asme_primary_ok":true,"asme_shakedown_ok":true,"asme_shakedown_ratio":0.10416666666666662,"design_mode":"size","design
_safety_factor_target":4,"diameter":103.23023351893838,"earned_safety_factor":4.8000000000000025,"governing_condition"
:"stress","governing_thermal_scenario":"hot_soak","hoop_safety_factor":4.8000000000000025,"hoop_stress":44.79166666666
664,"lame_peak_pressure_hoop_MPa":44.79166666666664,"length":745.3404326692007,"longitudinal_stress":21.21417838487485
6,"manufacturing_allowance_factor":1.2,"minimum_thickness":4.518336660680998,"model_validity_evaluations":{"cooled_gra
dient":{"above_derating_curve_data":false,"at_or_above_melting_point":false,"derating_curve_last_point_K":1073.15,"mel
ting_point_K":1673,"wall_temperature_K":293.15},"hot_soak":{"above_derating_curve_data":false,"at_or_above_melting_poi
nt":false,"derating_curve_last_point_K":1073.15,"melting_point_K":1673,"wall_temperature_K":293.15}},"model_validity_l
imit_exceeded":false,"model_validity_reasons":[],"pressure_hoop_model":"lame_thick_wall","pressure_hoop_stress":44.791
66666666664,"recommended_thickness":5.474358261812587,"safety_factor_is_tautological":true,"safety_factor_pressure":4.
8000000000000025,"safety_factor_reads_back_target":true,"safety_factor_total":4.8000000000000025,"safety_factor_verdic
t":"PASS","sizing_controlling_case":"hot_soak","sizing_feasible":true,"sizing_load":"pressure_only","sizing_stress_mod
el":"lame_thick_wall","thermal_hoop_stress":0,"thermal_reference_wall_thickness_mm":5.474358261812587,"thermal_scenari
os":{"cooled_gradient":{"delta_T_K":0,"delta_T_at_evaluated_wall_K":0,"derating_temp_K":293.15,"hoop_safety_factor":4.
8000000000000025,"von_mises_safety_factor":5.034987056153827},"hot_soak":{"delta_T_K":0,"delta_T_at_evaluated_wall_K":
0,"derating_temp_K":293.15,"hoop_safety_factor":4.8000000000000025,"von_mises_safety_factor":5.034987056153827}},"thin
_wall_pressure_hoop_MPa":42.42835676974971,"thin_wall_ratio_t_over_r":0.10606114265562083,"thin_wall_valid":false,"von
_mises_safety_factor":5.034987056153827,"von_mises_safety_factor_pressure":5.034987056153827,"von_mises_stress":42.701
20212865775,"von_mises_stress_pressure":42.70120212865775,"wall_delta_T_at_evaluated_wall_K":0,"wall_thickness_source"
:"sized_by_hrma","wall_thickness_used_mm":5.474358261812587,"yield_strength_used_MPa":215},"design_parameters":{"desig
n_pressure":45,"design_pressure_factor":1.5,"material":"ss_304","wall_temperature_K":293.15},"end_cap_analysis":{"asme
_ug34_flat_head_thickness":16.36004747915192,"bolt_circle_diameter":153.23023351893838,"bolt_circle_stress":53.75,"des
ign_mode":"size","design_safety_factor_target":4,"dished_head_thickness":4.357749069748806,"earned_safety_factor":4,"f
lat_head_thickness":16.588515370968494,"governing_condition":"stress","head_safety_factor":4,"head_safety_factor_by_ty
pe":{"dished":4,"flat":0.27603832914170556},"head_stress":53.75,"head_stress_by_type_MPa":{"dished":53.75,"flat":778.8
773416666668},"head_stress_model":"2:1 ellipsoidal head membrane, inverse of ASME VIII-1 UG-32(d)","head_thickness_fie
ld_by_type":{"dished":"dished_head_thickness","flat":"flat_head_thickness"},"head_thickness_used_mm":4.357749069748806
,"head_thickness_used_type":"dished","recommended_type":"dished","safety_factor_is_tautological":true,"safety_factor_r
eads_back_target":true,"safety_factor_verdict":"PASS","yield_strength_used_MPa":215},"fastener_analysis":{"bolt_allowa
ble_stress_MPa":580,"bolt_allowable_stress_basis":"ISO 898-1:2013 Table 3 (class 8.8, d <= 16 mm)","bolt_circle_radius
":76.61511675946919,"bolt_count_adjusted":false,"bolt_count_initial":8,"bolt_layout_interferes":false,"bolt_layout_ok"
:true,"bolt_layout_status":"OK","bolt_min_pitch_factor":2.5,"bolt_pitch_ratio":8.104958748782655,"bolt_property_class"
:"8.8","bolt_safety_factor":4,"bolt_safety_factor_is_design_input":true,"bolt_safety_factor_source":"declared default 
(no user value)","bolt_spacing":60.173371991368164,"design_force_per_bolt_N":18831.556561361776,"design_safety_factor_
target":4,"earned_safety_factor":4.6444349510328085,"external_force_per_bolt_N":4707.889140340444,"fastener_status":"N
OT_EVALUATED","force_per_bolt":4.707889140340444,"governing_condition":"standard_size","num_bolts":8,"recommended_bolt
_size":"M8","required_bolt_diameter":7.424266286414604,"safety_factor_verdict":"PASS","total_force":37.66311312272355,
"warnings":[{"code":"warn.structural.fastener_preload_not_modeled","params":{"module":"bolted_joint"},"severity":"warn
ing"}]},"fatigue_analysis":{"cycle_margin":"Infinite","design_cycles":25,"estimated_cycles":"Infinite","estimated_cycl
es_basis":"predicted life for the computed stress state (Goodman + Basquin); the design target is design_cycles","esti
mated_life":"Infinite","fatigue_limit":175,"fatigue_limit_room_MPa":175,"fatigue_safety_factor":5.8030095759233955,"fa
tigue_status":"SAFE","goodman_utilization":0.17232437529467223,"max_stress":44.79166666666664,"mean_stress":22.3958333
3333332,"model":"Modified Goodman mean-stress correction, R=0 pressure cycle (Shigley 10th ed. Eq. 6-46)","strength_re
tention_factor":1,"stress_amplitude":22.39583333333332,"stress_ratio_R":0,"ultimate_strength":505,"ultimate_strength_r
oom_MPa":505},"inputs_defaulted":{},"material_properties":{"allowable_temperature":1073,"cryogenic_ductility":"cryo_du
ctile","density":8000,"derating_curve":{},"elastic_modulus":193000000000,"emissivity":0.85,"fatigue_limit":175000000,"
max_service_temp":1143,"max_service_temperature":1673,"melting_point":1673,"name":"Stainless steel 304 (annealed)","po
isson_ratio":0.29,"safety_factor":4,"specific_heat":500,"tags":["structural","shell","pipe","bolt"],"thermal_conductiv
ity":16.2,"thermal_expansion":1.72e-05,"ultimate_strength":505000000,"yield_strength":215000000},"model_validity_limit
_exceeded":false,"nozzle_analysis":{"chamber_thickness":4.321265589164862,"design_mode":"verify","design_safety_factor
_target":4,"earned_safety_factor":4.000000004,"governing_condition":"stress","material_key":"ss_304","material_name":"
Stainless steel 304 (annealed)","min_throat_thickness":1.3871575144706623,"nozzle_type":"conical","required_throat_thi
ckness":2.7743150289413245,"safety_factor":4.000000004,"safety_factor_is_tautological":true,"safety_factor_reads_back_
target":true,"safety_factor_verdict":"PASS","shell_inner_radius_mm":16.568825867288467,"stress_concentration_basis":"d
eclared design assumption, not derived from throat fillet geometry","stress_concentration_factor":2,"thickness_sized_b
y_hrma":true,"throat_diameter":29.986588511227342,"throat_stress":53.74999994625,"throat_thickness_used_mm":2.77431503
17156395,"yield_strength_used_MPa":215},"safety_analysis":{"binding_safety_factor_is_tautological":true,"binding_safet
y_factor_reads_back_target":true,"binding_safety_factors":["end_cap"],"derating_wall_temperature_K":293.15,"design_tar
get_assessment":{"design_safety_factor_target":4,"risk_level":"VERY LOW","status":"SAFE","target_derived_minimum_safet
y_factor":4},"exceeds_max_service_temp_peak":false,"explanation":"","max_service_temperature_K":1143,"minimum_safety_f
actor":4,"minimum_safety_factor_is_tautological":true,"model_validity_limit_exceeded":false,"peak_wall_temperature_K":
293.15,"recommendations":[{"code":"warn.structural.thin_wall_invalid","params":{},"severity":"warning"}],"risk_level":
"NOT_EVALUATED","safety_factor_is_tautological":{"buckling_axial":true,"chamber_hoop":true,"chamber_von_mises":true,"e
nd_cap":true,"nozzle":true},"safety_factor_station_sized_by_hrma":{"buckling_axial":true,"chamber_hoop":true,"chamber_
von_mises":true,"end_cap":true,"nozzle":true},"safety_factors":{"buckling_axial":6158.198619131947,"chamber_hoop":4.80
00000000000025,"chamber_von_mises":5.034987056153827,"end_cap":4,"nozzle":4.000000004},"stations_governed_by_minimum_t
hickness":[],"status":"NOT_EVALUATED","thermal_assessment":"evaluated","thermal_margin_ratio":0.25647419072615923,"ver
dict_safety_factor_source":"none (verdict withheld)","verdict_scope":[],"verdict_withheld":true,"verdict_withheld_reas
ons":["no_station_verified"],"verified_stations":[]},"safety_factor":4.8000000000000025,"safety_factor_pressure":4.800
0000000000025,"safety_factor_total":4.8000000000000025,"thermal_analysis":{"evaluated_wall_thickness_mm":5.47435826181
2587,"exceeds_max_service_temp_peak":false,"service_temperature_basis":"peak (inner-wall) metal temperature; strength 
derating uses the section-average temperature","strength_derating":{"above_curve_envelope":false,"below_curve_envelope
":false,"curve_max_temp_C":800,"curve_min_temp_C":20,"derated_ultimate_strength":505000000,"derated_ultimate_strength_
MPa":505,"derated_yield_strength":215000000,"derated_yield_strength_MPa":215,"exceeds_max_service_temp":false,"exceeds
_melting_point":false,"melting_point_K":1673,"room_temp_yield_MPa":215,"strength_retention_factor":1,"wall_temperature
_C":20,"wall_temperature_K":293.15},"thermal_hoop_stress_MPa":0,"thermal_model_ran":true,"thermal_reference_wall_thick
ness_mm":5.474358261812587,"wall_delta_T_K":0,"wall_delta_T_at_evaluated_wall_K":0,"wall_temperature_inner_K":293.15,"
wall_temperature_outer_K":293.15,"wall_temperature_source":"hybrid_chamber_zone_protection"},"weight_analysis":{"chamb
er_weight":11.147452901483948,"chamber_weight_basis":"cylindrical shell volume x material density, using the evaluated
 wall thickness","end_cap_thickness_used_mm":4.357749069748806,"end_cap_thickness_used_type":"dished","end_caps_weight
":0.7139111632285197,"injector_weight":0.19997419916029563,"injector_weight_source":"cad_visualization._estimate_compo
nent_mass(injector): the same plate the CAD mass breakdown weighs","model_validity_limit_exceeded":false,"nozzle_weigh
t":0.6574040022215006,"nozzle_weight_source":"drawn_solid","total_weight":12.718742266094266,"wall_thickness_used_mm":
5.474358261812587,"weight_breakdown":{"chamber_percent":87.645874633382,"end_caps_percent":5.613064155971383,"injector
_percent":1.5722796718146308,"nozzle_percent":5.16878153883198}}},"grain_design":{"L_over_D":6.420175788253567,"fuel_m
ass_residual_kg":0,"fuel_sliver_fraction":0,"grain_length_mm":662.75624585405,"grain_outer_diameter_mm":103.2302335189
3838,"grain_sizing_rule":{"chamber_diameter_source":"derived_from_final_ports","chamber_inner_equals_grain_outer":true
,"final_port_diameter_mm":103.23023351893838,"formula":"grain outer diameter = final port diameter + 2 \u00d7 residual
 web","grain_outer_diameter_mm":103.23023351893838,"layout_factor":1,"liner_insulation_modelled":false,"name":"final_p
ort_envelope","port_count":1,"port_layout":"single_central_port","required_outer_diameter_mm":103.23023351893838,"resi
dual_web_mm":0,"residual_web_source":"default_zero_idealisation"},"grain_type":"cylindrical_bore","inhibitor":"outer_s
urface","port_diameter_final_mm":103.23023351893838,"port_diameter_initial_mm":79.7964856078614,"residual_web_mm":0,"r
esidual_web_source":"default_zero_idealisation","segmentation":"not_modelled","web_thickness_mm":11.71687395553849},"p
re_chamber_length":0.05161511675946919,"post_chamber_length":0.03096907005568148,"expansion_ratio":5.035480632429308,"
oxidizer_inlet_state":{"chamber_temperature_source":"equilibrium","entered_equilibrium":true,"enthalpy_correction_kJ_m
ol":-11.22881204710628,"formation_enthalpy_kJ_mol":70.82118795289372,"gas_reference_formation_enthalpy_kJ_mol":82.05,"
inlet_phase_source":"user input (oxidizer_phase)","inlet_state_source":"default","inlet_temperature_source":"user inpu
t (tank_temperature)","oxidizer":"n2o","phase":"liquid","requested_temperature_K":293.15,"temperature_K":293.15,"tempe
rature_applied":true},"heat_transfer_analysis":{"cooling_analysis":{"coolant_delta_T_K":50,"coolant_flow_rate":0,"cool
ant_fluid":"ambient air (no circulated coolant)","coolant_side_coefficient":25,"coolant_side_coefficient_method":"not_
modelled","cooling_efficiency":0.3,"cooling_type_recognized":true,"design_delta_T_K":50,"heat_sink_delta_T_K":779.85,"
heat_sink_delta_T_basis":"material record allowable_temperature (1073 K) minus initial temperature (293.1 K)","heat_si
nk_initial_temperature_K":293.15,"heat_sink_mass":29.40495367229646,"heat_sink_specific_heat_J_kgK":500,"heat_sink_spe
cific_heat_source":"material_record","heat_sink_temperature_limit_K":1073,"peak_heat_rate":1100.962125851471,"required
_cooling_area":880.7697006811768,"supported_cooling_types":["natural","forced","regenerative"],"total_heat_energy":11.
465726560670197},"design_parameters":{"ambient_temperature":293.15,"cooling_type":"natural","material":"ss_304","wall_
thickness":5.474358261812587},"gas_side_analysis":{"adiabatic_wall_temperature":3265.343171416179,"barrel_heat_rate":8
66041.2802041583,"barrel_wetted_area":0.25008895623077754,"chamber_diameter":0.10323023351893838,"chamber_heat_flux":3
462932.9229755797,"chamber_length":0.7453404326692007,"estimated_wall_temperature":3257.015752122323,"gas_side_coeffic
ient":11798.284740962004,"gas_temperature":3279.1065982467817,"heat_flux":26042574.0103326,"nozzle_heat_rate":234920.8
4564731267,"nozzle_wetted_area":0.026754312436004814,"radiation_composition_source":"caller supplied x_H2O / x_CO2","r
adiation_x_CO2":0.06588592048944032,"radiation_x_H2O":0.1355701325318292,"reference_wall_temperature":1073,"surface_ar
ea":0.2768432686667823,"threshold_ladder":{"allowable_K":1073,"allowable_candidates_K":{"allowable_temperature":1073,"
max_service_temp":1143},"allowable_governed_by":"allowable_temperature","critical_K":1673,"melting_K":1673,"service_K"
:1143},"throat_heat_flux":26042574.0103326,"total_heat_rate":1100962.125851471,"wall_temperature_unphysical":true,"war
nings":[{"bare_wall_severity":"critical","code":"warn.thermal.wall_exceeds_melting","params":{"T_wall":3257,"material"
:"ss_304","melting":1673,"q_MW":26},"severity":"info","superseded_by":"chamber_wall_zones"},{"bare_wall_severity":"cri
tical","code":"warn.thermal.wall_pinned_adiabatic","params":{},"severity":"info","superseded_by":"chamber_wall_zones"}
],"wetted_integral_available":true,"wetted_integral_contour_basis":{"exit_diameter_source":"motor_data['exit_diameter'
]","generic_defaults_used":[],"nozzle_type_source":"nozzle_contour['divergent']['type']","origin":"sampled_from_geomet
ry_fields"},"wetted_integral_stations":41},"heat_transfer_coefficients":{"c_star":1423.4660813865244,"coolant_side":25
,"coolant_side_method":"not_modelled","coolant_side_missing_fields":[null],"gamma":1.1690051112174868,"gas_conductivit
y":0.20386035379670664,"gas_cp":2233.6484214680086,"gas_side":11798.284740962004,"gas_side_reference_wall_temperature"
:1073,"gas_viscosity":7.729884300173013e-05,"nusselt_number":1735.4542120452045,"prandtl_number":0.8469446630328923,"r
eynolds_number":726578.7333368057,"throat_diameter":0.029986588511227343},"material_properties":{"allowable_temperatur
e":1073,"cryogenic_ductility":"cryo_ductile","density":8000,"derating_curve":{},"elastic_modulus":193000000000,"emissi
vity":0.85,"fatigue_limit":175000000,"max_service_temp":1143,"max_service_temperature":1673,"melting_point":1673,"name
":"Stainless steel 304 (annealed)","poisson_ratio":0.29,"safety_factor":4,"specific_heat":500,"tags":["structural","sh
ell","pipe","bolt"],"thermal_conductivity":16.2,"thermal_expansion":1.72e-05,"ultimate_strength":505000000,"yield_stre
ngth":215000000},"safety_analysis":{"combined_stress_MPa":86.3300084104974,"melting_safety_factor":0.5136603956888592,
"pressure_hoop_stress_MPa":28.28557117983314,"risk_level":"HIGH","risk_level_drivers":{"melting_safety_factor":"HIGH",
"stress_safety_factor":"LOW","temperature_safety_factor":"HIGH"},"risk_level_governed_by":["temperature_safety_factor"
,"melting_safety_factor"],"stress_chamber_pressure_bar":30,"stress_chamber_radius_m":0.05161511675946919,"stress_safet
y_factor":2.49044340384724,"stress_safety_factor_scope":"thermal_gradient_plus_pressure_hoop","temperature_safety_fact
or":0.3294426805583658,"thermal_stress":58.04443723066425,"thermal_stress_delta_T_K":24.82922667416051,"thermal_stress
_properties":{"elastic_modulus_GPa":193,"poisson_ratio":0.29,"thermal_expansion_per_K":1.72e-05,"yield_strength_MPa":2
15},"threshold_ladder":{"allowable_K":1073,"allowable_candidates_K":{"allowable_temperature":1073,"max_service_temp":1
143},"allowable_governed_by":"allowable_temperature","melting_K":1673,"service_K":1143},"warnings":[{"bare_wall_severi
ty":"critical","code":"warn.thermal.temp_exceeds_allowable","params":{},"severity":"info","superseded_by":"chamber_wal
l_zones"},{"bare_wall_severity":"critical","code":"warn.thermal.max_temp_exceeds_melting","params":{"T_max":3257,"melt
ing":1673},"severity":"info","superseded_by":"chamber_wall_zones"},{"bare_wall_severity":"critical","code":"warn.therm
al.wall_exceeds_melting","params":{"T_wall":3257,"material":"ss_304","melting":1673,"q_MW":26},"severity":"info","supe
rseded_by":"chamber_wall_zones"},{"bare_wall_severity":"critical","code":"warn.thermal.wall_pinned_adiabatic","params"
:{},"severity":"info","superseded_by":"chamber_wall_zones"}]},"thermal_paths_reconciliation":{"boundary_conditions":{"
equilibrium_outer":"coolant/outer side h = 25 W/m2K (natural)","fea_outer":"adiabatic unless outer_ambient is supplied
"},"burn_time_s":10.414278830711584,"equilibrium_K":3257.015752122323,"fea_status":"not_run_in_this_chain","threshold_
ladder":{"allowable_K":1073,"melting_K":1673,"service_K":1143}},"wall_analysis":{"average_temperature":3244.6011387852
43,"design_heat_flux":26042574.0103326,"equilibrium_heat_flux":73475.91313620406,"inner_temperature":3257.015752122323
,"max_temperature":3257.015752122323,"outer_temperature":3232.1865254481627,"temperature_drops":{"conduction":24.82922
667416066,"convection":2939.0365254481626},"temperature_gradient":4535.550193592843,"thermal_resistance":{"conduction"
:0.00033792334949460417,"convection":0.04,"total":0.040337923349494605},"warnings":[]}},"motor_geometry":{"burn_time":
10.414278830711584,"chamber_diameter":0.10323023351893838,"chamber_length":0.7453404326692007,"chamber_pressure":30,"e
xit_diameter":0.06728953467954998,"expansion_ratio":5.035480632429308,"grain_design":{"L_over_D":6.420175788253567,"fu
el_mass_residual_kg":0,"fuel_sliver_fraction":0,"grain_length_mm":662.75624585405,"grain_outer_diameter_mm":103.230233
51893838,"grain_sizing_rule":{"chamber_diameter_source":"derived_from_final_ports","chamber_inner_equals_grain_outer":
true,"final_port_diameter_mm":103.23023351893838,"formula":"grain outer diameter = final port diameter + 2 \u00d7 resi
dual web","grain_outer_diameter_mm":103.23023351893838,"layout_factor":1,"liner_insulation_modelled":false,"name":"fin
al_port_envelope","port_count":1,"port_layout":"single_central_port","required_outer_diameter_mm":103.23023351893838,"
residual_web_mm":0,"residual_web_source":"default_zero_idealisation"},"grain_type":"cylindrical_bore","inhibitor":"out
er_surface","port_diameter_final_mm":103.23023351893838,"port_diameter_initial_mm":79.7964856078614,"residual_web_mm":
0,"residual_web_source":"default_zero_idealisation","segmentation":"not_modelled","web_thickness_mm":11.71687395553849
},"grain_length":0.66275624585405,"isp":209.7279782241692,"length_units":"m","motor_name":"HRMA_HYBRID","nozzle_angles
":{"convergent_half_angle_deg":30,"divergence_efficiency":0.9829629131445341,"divergence_efficiency_applied_to_cf":tru
e,"divergence_efficiency_basis":"contour_geometry","divergent_half_angle_deg":15,"nozzle_type":"conical","thrust_coeff
icient_source":"computed_isentropic"},"nozzle_convergent_length":0.06343085724244706,"nozzle_divergent_length":0.06960
824518609343,"port_diameter_final":0.10323023351893838,"port_diameter_initial":0.0797964856078614,"propellant_mass_tot
al":15.00043283645913,"throat_diameter":0.029986588511227343,"thrust":3000,"total_impulse":26838.56337344453},"injecto
r_design":{"discharge_coefficient":0.78,"feed_pressure_bar":50.52509283127987,"feed_pressure_source":"n2o_saturation_a
t_tank_temperature","injection_pressure_drop_bar":20.52509283127987,"injection_velocity_m_s":42.66784745875045,"inject
or_type":"showerhead","manifold_diameter_mm":21.799162821803687,"model_injector_type":"showerhead","number_of_orifices
":8,"orifice_diameter_mm":2.4372204961069595,"oxidizer_flow_rate_kg_s":1.250251600669944,"plate_thickness_mm":3,"plate
_thickness_source":"request_value","total_injector_area_mm2":37.322395592916635}}
""".replace("\n", ""))

LIQUID = json.loads(r"""
{"burn_time":30,"chamber_pressure":50,"chamber_diameter":133.0479285539574,"chamber_length":266.39332490248455,"throat
_diameter":0.06652396427697871,"exit_diameter":0.23044577209724823,"nozzle_contour":{"points":[[0,0.06652396427697871]
,[0.0022158247317043103,0.0664027056272187],[0.004431649463408621,0.06604069790210289],[0.006647474195112932,0.0654432
1998943388],[0.008863298926817241,0.06461898446258144],[0.011079123658521553,0.06358001053154388],[0.01329494839022586
5,0.06234144877580126],[0.015510773121930173,0.06092136021475048],[0.017726597853634483,0.05934045293737262],[0.019942
422585338793,0.057621780131664996],[0.022158247317043106,0.05579040391724895],[0.024374072048747416,0.0538730298832307
55],[0.02658989678045173,0.0518976176605767],[0.028805721512156036,0.04989297320773403],[0.031021546243860346,0.047888
328754891345],[0.03323737097556465,0.0459129165322373],[0.035453195707268965,0.043995542498219097],[0.0376690204389732
8,0.04216416628380305],[0.039884845170677585,0.04044549347809544],[0.0421006699023819,0.038864586200717574],[0.0443164
9463408621,0.03744449763966679],[0.04653231936579052,0.03620593588392417],[0.04874814409749483,0.035166961952886606],[
0.05096396882919914,0.034342726426034184],[0.05317979356090346,0.03374524851336516],[0.055395618292607765,0.0333832407
8824935],[0.05761144302431207,0.033261982138489354],[0.05808653842452364,0.0332708674374174],[0.05856096936085836,0.03
3297510907307544],[0.05903407229875221,0.03334187528485798],[0.05950518556096706,0.03340389852247511],[0.0599736502530
06126,0.0334834938750528],[0.06043881118463752,0.03358055002129318],[0.06090001778623702,0.03369493121939965],[0.06135
662501866851,0.0338264774969239],[0.06180799427542953,0.03397500487450201],[0.062253494275800264,0.034140305623166084]
,[0.06269250194774664,0.03432214855487212],[0.06312440329934299,0.03452027934583728],[0.06354859427749517,0.0347344208
9223481],[0.06396448161276354,0.03496427369774868],[0.07223495109580545,0.03965438766038135],[0.08057717615101345,0.04
4216242082467654],[0.08899115677838748,0.048649836964007556],[0.09747689297792764,0.05295517230500108],[0.106034384749
63384,0.05713224810544824],[0.11466363209350611,0.06118106436534899],[0.12336463500954446,0.06510162108470338],[0.1321
373934977489,0.06889391826351138],[0.14098190755811937,0.072557955901773],[0.14989817719065596,0.07609373399948825],[0
.15888620239535856,0.07950125255665708],[0.1679459831722273,0.08278051157327956],[0.1770775195212621,0.085931511049355
66],[0.18628081144246295,0.08895425098488537],[0.19555585893582986,0.0918487313798687],[0.2049026620013629,0.094614952
23430566],[0.21432122063906198,0.09725291354819622],[0.22381153484892713,0.09976261532154039],[0.23337360463095835,0.1
0214405755433818],[0.24300742998515565,0.10439724024658961],[0.252713010911519,0.10652216339829466],[0.262490347410048
45,0.1085188270094533],[0.27233943948074396,0.11038723108006558],[0.28226028712360557,0.11212737561013149],[0.29225289
03386332,0.11373926059965098],[0.30231724912582697,0.11522288604862412]]},"nozzle_design":{"performance":{"ambient_pre
ssure":1.01325,"exit_mach":3.448372562842722,"exit_pressure":0.47416005512049736,"exit_state_source":"liquid_rocket_en
gine.calculate_altitude_performance sea-level (altitude = 0 m) row of THIS design","exit_velocity":2908.9162777848487}
,"schema_source":"motor_viz3d.js readNozzleExit contract (nozzle_design.performance), shared with the hybrid engine"},
"nozzle_angles":{"contraction_ratio":4,"convergent_half_angle_deg":30,"divergence_efficiency":0.985,"divergent_half_an
gle_deg":30,"exit_angle_deg":8.5,"exit_diameter_mm":230.44577209724824,"exit_pressure_bar":0.47416005512049736,"exit_p
ressure_status":"SOLVED","expansion_ratio":12,"expansion_ratio_clamp_band":[2.5,1000],"expansion_ratio_matched":6.8129
65951267421,"expansion_ratio_source":"user input (nozzle expansion ratio)","expansion_ratio_unclamped":6.8129659512674
21,"lambda_divergence_applied":0.985,"length_fraction_of_15deg_conical":0.8,"nozzle_contour_modelled":true,"nozzle_len
gth_mm":244.70580610151487,"nozzle_type":"bell_80","throat_diameter_mm":66.5239642769787},"expansion_ratio":12,"coolin
g_type":"regenerative","fuel_type":"rp1","oxidizer_type":"lox","structural_analysis":{"chamber_structure":{"allowable_
stress":426.63866673569635,"allowable_stress_sizing":426.63866673569635,"chamber_diameter":133.0479285539574,"channel_
depth_mm":2,"channel_width_mm":3,"derating_basis":{"above_curve_envelope":false,"below_curve_envelope":false,"curve_ma
x_temp_C":900,"curve_min_temp_C":20},"derating_factor":0.969633333490219,"design_mode":"size","hoop_safety_factor":2.8
6024561668533,"hoop_stress":372.90387252661685,"internal_pressure":50,"manufacturing_floor_changed_plate":false,"mater
ial":"Inconel 718 (aged)","material_key":"inconel_718","model_validity_evaluations":{"closeout":{"above_derating_curve
_data":false,"at_or_above_melting_point":false,"derating_curve_last_point_K":1173.15,"melting_point_K":1533,"wall_temp
erature_K":414.61666603912437},"liner_hot_wall":{"above_derating_curve_data":false,"at_or_above_melting_point":false,"
derating_curve_last_point_K":873.15,"melting_point_K":1349,"wall_temperature_K":614.6033763611531}},"model_validity_li
mit_exceeded":false,"model_validity_reasons":[],"required_wall_thickness":5.179322653052095,"required_wall_thickness_g
overning":"closeout_coolant_hoop","required_wall_thickness_hoop":5.179322653052095,"safety_factor":2.5,"safety_factor_
is_tautological":true,"safety_factor_source":"user input (safety factor)","stress_margin":12.594918932270227,"throat_m
eridional_check":{"status":"not_evaluated"},"wall_layers":[{"allowable_MPa":105.50439471999508,"coolant_pressure_bar":
77.22311086408683,"derating_basis":{"above_curve_envelope":false,"below_curve_envelope":false,"curve_max_temp_C":600,"
curve_min_temp_C":20},"governing_station":{"T_cold_K":564.5728625469574,"T_coolant_K":349.1579098231122,"T_hot_K":579.
3217291582255,"bending_stress_MPa":30.704422598019583,"gas_static_pressure_bar":8.991060646265538,"mean_temperature_K"
:571.9472958525914,"pressure_difference_bar":68.2320502178213,"r_mm":41.48840508673792,"safety_factor":4.2947807977631
065,"shear_stress_MPa":15.35221129900979,"stress_MPa":61.41430709044917,"thermal_stress_MPa":24.65482179794073,"x_mm":
89.98565822660376,"yield_at_mean_temperature_MPa":263.7609867999877},"material":"CuCrZr (C18150, aged)","material_key"
:"cucrzr","material_selection_source":"user input (chamber material)","max_temperature_K":614.6033763611531,"mdp_bar":
76.74895080896296,"mdp_location":{"r_mm":115.22288604862412,"source":"station_march","station":39,"x_mm":365.166487446
0832},"mean_temperature_K":571.9472958525914,"model_validity":{"model_validity_evaluations":{"liner_hot_wall":{"above_
derating_curve_data":false,"at_or_above_melting_point":false,"derating_curve_last_point_K":873.15,"melting_point_K":13
49,"wall_temperature_K":614.6033763611531}},"model_validity_limit_exceeded":false,"model_validity_reasons":[]},"role":
"liner","safety_factor":4.2947807977631065,"safety_factor_target":2.5,"stations_evaluated":40,"stress_MPa":61.41430709
044917,"stress_check_pressure_difference_bar":68.2320502178213,"temperature_source":"solved: RP-1 station march (therm
al_protection.station_march)","thickness_mm":1,"throat_station":{"T_cold_K":565.8795123252237,"T_coolant_K":355.129055
8815576,"T_hot_K":583.6451186298013,"bending_stress_MPa":22.1081533091284,"gas_static_pressure_bar":28.093881288245946
,"mean_temperature_K":574.7623154775125,"pressure_difference_bar":49.12922957584089,"r_mm":33.26198213848935,"safety_f
actor":4.761849933194663,"shear_stress_MPa":11.0540766545642,"stress_MPa":55.23067419000492,"thermal_stress_MPa":29.69
7729941980565,"x_mm":57.61144302431207,"yield_at_mean_temperature_MPa":263.0001822019711},"verdict":"pass","yield_at_t
emperature_MPa":263.7609867999877},{"allowable_MPa":426.63866673569635,"coolant_pressure_bar":77.22311086408683,"derat
ing_basis":{"above_curve_envelope":false,"below_curve_envelope":false,"curve_max_temp_C":900,"curve_min_temp_C":20},"i
nner_radius_mm":118.22288604862412,"material":"Inconel 718 (aged)","material_key":"inconel_718","max_temperature_K":41
4.61666603912437,"mdp_bar":77.22311086408683,"mdp_location":{"source":"feed_budget"},"mean_temperature_K":414.61666603
912437,"model_validity":{"model_validity_evaluations":{"closeout":{"above_derating_curve_data":false,"at_or_above_melt
ing_point":false,"derating_curve_last_point_K":1173.15,"melting_point_K":1533,"wall_temperature_K":414.61666603912437}
},"model_validity_limit_exceeded":false,"model_validity_reasons":[]},"outer_radius_mm":120.72288604862412,"required_th
ickness_hoop_mm":2.1793226530520946,"required_thickness_mm":2.1793226530520946,"requirement_governing":"coolant_hoop",
"role":"closeout","safety_factor":2.86024561668533,"safety_factor_target":2.5,"stress_MPa":372.90387252661685,"tempera
ture_solved":true,"thickness_mm":2.5,"verdict":"pass","yield_at_temperature_MPa":1066.596666839241}],"wall_model":"two
_layer_regenerative","wall_model_basis_key":"liq.wall.model.two_layer_basis","wall_stack_governing_layer":"closeout","
wall_stack_safety_factor":2.86024561668533,"wall_stack_thickness_mm":5.5,"wall_temperature":414.61666603912437,"wall_t
emperature_design_target_K":800,"wall_temperature_solved":true,"wall_temperature_source":"closeout temperature: solved
 - the highest coolant bulk temperature of the station march","wall_thickness":5.5,"yield_strength":1100,"yield_streng
th_at_wall_temp":1066.596666839241},"closure_joint":{"status":"not_sized"},"design_requirements":{"burst_pressure":115
.83466629613025,"code":"nasa_std_5012c","layers":[{"burst_pressure":115.12342621344445,"mdp_bar":76.74895080896296,"md
p_location":{"r_mm":115.22288604862412,"source":"station_march","station":39,"x_mm":365.1664874460832},"proof_pressure
":92.09874097075554,"qualification_test_pressure":115.12342621344445,"role":"liner"},{"burst_pressure":115.83466629613
025,"mdp_bar":77.22311086408683,"mdp_location":{"source":"feed_budget"},"proof_pressure":92.6677330369042,"qualificati
on_test_pressure":115.83466629613025,"role":"closeout"}],"mdp_bar":77.22311086408683,"operating_temperature":3328.4475
602858874,"pressure_bearing_layer":"closeout","proof_pressure":92.6677330369042,"qualification_test_pressure":115.8346
6629613025,"thermal_cycles":10},"end_cap_analysis":{"asme_ug34_flat_head_thickness":28.964099377591527,"bolt_circle_di
ameter":183.0479285539574,"bolt_circle_stress":47.476499999999994,"design_mode":"size","design_pressure_bar":75,"desig
n_safety_factor_target":2.5,"dished_head_thickness":10.677661114728053,"earned_safety_factor":2.5,"flat_head_thickness
":29.546575762229534,"governing_condition":"stress","head_safety_factor":2.5,"head_safety_factor_by_type":{"dished":2.
5,"flat":0.32649607300148437},"head_stress":47.476499999999994,"head_stress_by_type_MPa":{"dished":47.476499999999994,
"flat":363.5304060746249},"head_stress_model":"2:1 ellipsoidal head membrane, inverse of ASME VIII-1 UG-32(d)","head_t
hickness_field_by_type":{"dished":"dished_head_thickness","flat":"flat_head_thickness"},"head_thickness_used_mm":10.67
7661114728053,"head_thickness_used_type":"dished","material":"CuCrZr (C18150, aged)","material_key":"cucrzr","recommen
ded_type":"dished","safety_factor_is_tautological":true,"safety_factor_reads_back_target":true,"safety_factor_verdict"
:"PASS","status":"sized","thickness_source":"sized by the structural analyser","yield_strength_used_MPa":118.691249999
99998}},"thermal_protection":{"chamber_heat_flux":2.877123949600361,"channel_dimensions":"3.0 mm x 2.0 mm","channel_he
ight_auto_sized":false,"coolant_circuit_status":"modelled","coolant_exit_temperature":414.61666603912437,"coolant_exit
_temperature_bulk_estimate_K":400.7082712076022,"coolant_exit_temperature_station_march_K":414.61666603912437,"coolant
_inlet_temperature":300,"coolant_reynolds":23162.032074844712,"coolant_type":"RP1","coolant_velocity":14.2098356287390
86,"coolant_wall_temperature":350,"cooling_channels":47,"cooling_type":"Regenerative","heat_flux":5.316039943262843,"h
eat_flux_station_march_MW_m2":5.684994017464842,"passive_thermal_protection":{"cooling_type_recognised":true,"status":
"NOT_APPLICABLE"},"pressure_drop":5.3681163252194315,"pressure_drop_station_march_bar":6.129989498553386,"temperature_
rise":114.61666603912437,"temperature_rise_bulk_estimate_K":100.70827120760221,"temperature_rise_station_march_K":114.
61666603912437,"total_heat_load_kw":687.3963127897766,"wall_temperature":800,"wall_temperature_source":"user input (ma
x wall temperature)"},"motor_geometry":{"burn_time":30,"chamber_diameter":0.13304792855395742,"chamber_length":0.26639
33249024846,"chamber_pressure":50,"cooling_system":{"cooling_channels":47,"cooling_channels_source":"cooling_system.co
oling_channels of /calculate_liquid (copied for the CAD export)"},"exit_diameter":0.23044577209724823,"expansion_ratio
":12,"injector_design":{"injection_pressure_drop_bar":20,"injector_type":"unlike_impinging","number_of_orifices":100,"
orifice_diameter_mm":1.019998480911263},"isp":254.78596002680555,"motor_name":"HRMA_LIQUID","nozzle_angles":{"contract
ion_ratio":4,"convergent_half_angle_deg":30,"divergence_efficiency":0.985,"divergent_half_angle_deg":30,"exit_angle_de
g":8.5,"exit_diameter_mm":230.44577209724824,"exit_pressure_bar":0.47416005512049736,"exit_pressure_status":"SOLVED","
expansion_ratio":12,"expansion_ratio_clamp_band":[2.5,1000],"expansion_ratio_matched":6.812965951267421,"expansion_rat
io_source":"user input (nozzle expansion ratio)","expansion_ratio_unclamped":6.812965951267421,"lambda_divergence_appl
ied":0.985,"length_fraction_of_15deg_conical":0.8,"nozzle_contour_modelled":true,"nozzle_length_mm":244.70580610151487
,"nozzle_type":"bell_80","throat_diameter_mm":66.5239642769787},"nozzle_convergent_length":0.05761144302431207,"nozzle
_divergent_length":0.24470580610151488,"of_ratio":2,"structural_analysis":{"chamber_structure":{"allowable_stress":426
.63866673569635,"allowable_stress_sizing":426.63866673569635,"chamber_diameter":133.0479285539574,"channel_depth_mm":2
,"channel_width_mm":3,"derating_basis":{"above_curve_envelope":false,"below_curve_envelope":false,"curve_max_temp_C":9
00,"curve_min_temp_C":20},"derating_factor":0.969633333490219,"design_mode":"size","hoop_safety_factor":2.860245616685
33,"hoop_stress":372.90387252661685,"internal_pressure":50,"manufacturing_floor_changed_plate":false,"material":"Incon
el 718 (aged)","material_key":"inconel_718","model_validity_evaluations":{"closeout":{"above_derating_curve_data":fals
e,"at_or_above_melting_point":false,"derating_curve_last_point_K":1173.15,"melting_point_K":1533,"wall_temperature_K":
414.61666603912437},"liner_hot_wall":{"above_derating_curve_data":false,"at_or_above_melting_point":false,"derating_cu
rve_last_point_K":873.15,"melting_point_K":1349,"wall_temperature_K":614.6033763611531}},"model_validity_limit_exceede
d":false,"model_validity_reasons":[],"required_wall_thickness":5.179322653052095,"required_wall_thickness_governing":"
closeout_coolant_hoop","required_wall_thickness_hoop":5.179322653052095,"safety_factor":2.5,"safety_factor_is_tautolog
ical":true,"safety_factor_source":"user input (safety factor)","stress_margin":12.594918932270227,"throat_meridional_c
heck":{"status":"not_evaluated"},"wall_layers":[{"allowable_MPa":105.50439471999508,"coolant_pressure_bar":77.22311086
408683,"derating_basis":{"above_curve_envelope":false,"below_curve_envelope":false,"curve_max_temp_C":600,"curve_min_t
emp_C":20},"governing_station":{"T_cold_K":564.5728625469574,"T_coolant_K":349.1579098231122,"T_hot_K":579.32172915822
55,"bending_stress_MPa":30.704422598019583,"gas_static_pressure_bar":8.991060646265538,"mean_temperature_K":571.947295
8525914,"pressure_difference_bar":68.2320502178213,"r_mm":41.48840508673792,"safety_factor":4.2947807977631065,"shear_
stress_MPa":15.35221129900979,"stress_MPa":61.41430709044917,"thermal_stress_MPa":24.65482179794073,"x_mm":89.98565822
660376,"yield_at_mean_temperature_MPa":263.7609867999877},"material":"CuCrZr (C18150, aged)","material_key":"cucrzr","
material_selection_source":"user input (chamber material)","max_temperature_K":614.6033763611531,"mdp_bar":76.74895080
896296,"mdp_location":{"r_mm":115.22288604862412,"source":"station_march","station":39,"x_mm":365.1664874460832},"mean
_temperature_K":571.9472958525914,"model_validity":{"model_validity_evaluations":{"liner_hot_wall":{"above_derating_cu
rve_data":false,"at_or_above_melting_point":false,"derating_curve_last_point_K":873.15,"melting_point_K":1349,"wall_te
mperature_K":614.6033763611531}},"model_validity_limit_exceeded":false,"model_validity_reasons":[]},"role":"liner","sa
fety_factor":4.2947807977631065,"safety_factor_target":2.5,"stations_evaluated":40,"stress_MPa":61.41430709044917,"str
ess_check_pressure_difference_bar":68.2320502178213,"temperature_source":"solved: RP-1 station march (thermal_protecti
on.station_march)","thickness_mm":1,"throat_station":{"T_cold_K":565.8795123252237,"T_coolant_K":355.1290558815576,"T_
hot_K":583.6451186298013,"bending_stress_MPa":22.1081533091284,"gas_static_pressure_bar":28.093881288245946,"mean_temp
erature_K":574.7623154775125,"pressure_difference_bar":49.12922957584089,"r_mm":33.26198213848935,"safety_factor":4.76
1849933194663,"shear_stress_MPa":11.0540766545642,"stress_MPa":55.23067419000492,"thermal_stress_MPa":29.6977299419805
65,"x_mm":57.61144302431207,"yield_at_mean_temperature_MPa":263.0001822019711},"verdict":"pass","yield_at_temperature_
MPa":263.7609867999877},{"allowable_MPa":426.63866673569635,"coolant_pressure_bar":77.22311086408683,"derating_basis":
{"above_curve_envelope":false,"below_curve_envelope":false,"curve_max_temp_C":900,"curve_min_temp_C":20},"inner_radius
_mm":118.22288604862412,"material":"Inconel 718 (aged)","material_key":"inconel_718","max_temperature_K":414.616666039
12437,"mdp_bar":77.22311086408683,"mdp_location":{"source":"feed_budget"},"mean_temperature_K":414.61666603912437,"mod
el_validity":{"model_validity_evaluations":{"closeout":{"above_derating_curve_data":false,"at_or_above_melting_point":
false,"derating_curve_last_point_K":1173.15,"melting_point_K":1533,"wall_temperature_K":414.61666603912437}},"model_va
lidity_limit_exceeded":false,"model_validity_reasons":[]},"outer_radius_mm":120.72288604862412,"required_thickness_hoo
p_mm":2.1793226530520946,"required_thickness_mm":2.1793226530520946,"requirement_governing":"coolant_hoop","role":"clo
seout","safety_factor":2.86024561668533,"safety_factor_target":2.5,"stress_MPa":372.90387252661685,"temperature_solved
":true,"thickness_mm":2.5,"verdict":"pass","yield_at_temperature_MPa":1066.596666839241}],"wall_model":"two_layer_rege
nerative","wall_model_basis_key":"liq.wall.model.two_layer_basis","wall_stack_governing_layer":"closeout","wall_stack_
safety_factor":2.86024561668533,"wall_stack_thickness_mm":5.5,"wall_temperature":414.61666603912437,"wall_temperature_
design_target_K":800,"wall_temperature_solved":true,"wall_temperature_source":"closeout temperature: solved - the high
est coolant bulk temperature of the station march","wall_thickness":5.5,"yield_strength":1100,"yield_strength_at_wall_
temp":1066.596666839241},"closure_joint":{"status":"not_sized"},"design_requirements":{"burst_pressure":115.8346662961
3025,"code":"nasa_std_5012c","layers":[{"burst_pressure":115.12342621344445,"mdp_bar":76.74895080896296,"mdp_location"
:{"r_mm":115.22288604862412,"source":"station_march","station":39,"x_mm":365.1664874460832},"proof_pressure":92.098740
97075554,"qualification_test_pressure":115.12342621344445,"role":"liner"},{"burst_pressure":115.83466629613025,"mdp_ba
r":77.22311086408683,"mdp_location":{"source":"feed_budget"},"proof_pressure":92.6677330369042,"qualification_test_pre
ssure":115.83466629613025,"role":"closeout"}],"mdp_bar":77.22311086408683,"operating_temperature":3328.4475602858874,"
pressure_bearing_layer":"closeout","proof_pressure":92.6677330369042,"qualification_test_pressure":115.83466629613025,
"thermal_cycles":10},"end_cap_analysis":{"asme_ug34_flat_head_thickness":28.964099377591527,"bolt_circle_diameter":183
.0479285539574,"bolt_circle_stress":47.476499999999994,"design_mode":"size","design_pressure_bar":75,"design_safety_fa
ctor_target":2.5,"dished_head_thickness":10.677661114728053,"earned_safety_factor":2.5,"flat_head_thickness":29.546575
762229534,"governing_condition":"stress","head_safety_factor":2.5,"head_safety_factor_by_type":{"dished":2.5,"flat":0.
32649607300148437},"head_stress":47.476499999999994,"head_stress_by_type_MPa":{"dished":47.476499999999994,"flat":363.
5304060746249},"head_stress_model":"2:1 ellipsoidal head membrane, inverse of ASME VIII-1 UG-32(d)","head_thickness_fi
eld_by_type":{"dished":"dished_head_thickness","flat":"flat_head_thickness"},"head_thickness_used_mm":10.6776611147280
53,"head_thickness_used_type":"dished","material":"CuCrZr (C18150, aged)","material_key":"cucrzr","recommended_type":"
dished","safety_factor_is_tautological":true,"safety_factor_reads_back_target":true,"safety_factor_verdict":"PASS","st
atus":"sized","thickness_source":"sized by the structural analyser","yield_strength_used_MPa":118.69124999999998}},"th
roat_diameter":0.06652396427697871,"thrust":25000},"cooling_system":{"coolant_exit_temperature":414.61666603912437},"i
njector_design":{"injection_pressure_drop_fuel_bar":20,"injection_pressure_drop_ox_bar":20}}
""".replace("\n", ""))

ABLATIVE_50BAR = json.loads(r"""
{"burn_time":30.0,"chamber_pressure":50,"chamber_diameter":133.08038964502808,"chamber_length":266.3851255313799,"thro
at_diameter":0.06654019482251404,"exit_diameter":0.23050199635625176,"nozzle_material":"cucrzr","nozzle_contour":{"poi
nts":[[0.0,0.06654019482251404],[0.0022163653495793443,0.0664189065880163],[0.004432730699158689,0.06605681054009938],
[0.006649096048738033,0.06545918685451117],[0.008865461398317377,0.06463475023031894],[0.011081826747896721,0.06359552
280997295],[0.013298192097476066,0.06235665886939823],[0.015514557447055408,0.06093622383452701],[0.017730922796634754
,0.05935493084670883],[0.019947288146214097,0.057635838718467794],[0.022163653495793443,0.05580401568409201],[0.024380
018845372785,0.053886173848328896],[0.02659638419495213,0.051910279663747595],[0.028812749544531474,0.0499051461168855
3],[0.031029114894110817,0.047900012570023465],[0.03324548024369016,0.04592411838544217],[0.03546184559326951,0.044006
27654967905],[0.03767821094284885,0.042174453515303266],[0.039894576292428194,0.04045536138706223],[0.0421109416420075
36,0.03887406839924405],[0.044327306991586886,0.037453633364372824],[0.04654367234116623,0.036214769423798115],[0.0487
6003769074557,0.03517554200345214],[0.050976403040324914,0.034351105379259894],[0.05319276838990426,0.0337534816936716
9],[0.055409133739483606,0.03339138564575476],[0.05762549908906295,0.03327009741125702],[0.05810071040325545,0.0332789
8487802413],[0.05857525709145492,0.03330563484839958],[0.05904847545720788,0.033350010049990005],[0.05951970366183991,
0.033412048420063435],[0.05998828265009687,0.03349166319234962],[0.06045355707189327,0.03358874301839049],[0.060914876
198878615,0.03370315212327106],[0.06137159483453987,0.03383473049551292],[0.0618230742165671,0.033983294110864745],[0.
062268682910220335,0.03414863518967688],[0.06270779769144812,0.034330522487499925],[0.06313980441852275,0.034528701618
501044],[0.06356409889097299,0.03474289541124554],[0.06398008769461304,0.03497280429634618],[0.07225257501037136,0.039
66406255500907],[0.08059683540525124,0.04422702998030749],[0.08901286887925268,0.04866170657224141],[0.097500675432375
69,0.05296809233081086],[0.10606025506462025,0.05714618725601585],[0.11469160777598635,0.06119599134785633],[0.1233947
3356647404,0.06511750460633237],[0.1321696324360833,0.0689107270314439],[0.14101630438481408,0.07257565862319096],[0.1
4993474941266646,0.07611229938157354],[0.15892496751964036,0.07952064930659165],[0.16798695870573588,0.082800708398245
27],[0.1771207229709529,0.08595247665653442],[0.1863262603152915,0.0889759540814591],[0.19560357073875168,0.0918711406
7301928],[0.20495265424133338,0.09463803643121503],[0.21437351082303668,0.09727664135604625],[0.22386614048386153,0.09
978695544751301],[0.23343054322380793,0.10216897870561528],[0.24306671904287588,0.10442271113035309],[0.25277466794106
546,0.10654815272172644],[0.26255438991837654,0.10854530347973528],[0.27240588497480916,0.11041416340437964],[0.282329
15311036344,0.11215473249565955],[0.2923241943250392,0.11376701075357495],[0.3023910086188365,0.11525099817812588]]},"
nozzle_geometry":{"wall_thickness":1.0},"nozzle_design":{"performance":{"ambient_pressure":1.01325,"exit_mach":3.44837
2562842722,"exit_pressure":0.47416005512049736,"exit_state_source":"liquid_rocket_engine.calculate_altitude_performanc
e sea-level (altitude = 0 m) row of THIS design","exit_velocity":2908.9162777848487},"schema_source":"motor_viz3d.js r
eadNozzleExit contract (nozzle_design.performance), shared with the hybrid engine"},"nozzle_angles":{"contraction_rati
o":4.0,"convergent_half_angle_deg":30.0,"divergence_efficiency":0.985,"divergent_half_angle_deg":30.0,"exit_angle_deg"
:8.5,"exit_diameter_mm":230.50199635625177,"exit_pressure_bar":0.47416005512049736,"exit_pressure_status":"SOLVED","ex
pansion_ratio":12.0,"expansion_ratio_clamp_band":[2.5,1000.0],"expansion_ratio_matched":6.812965951267421,"expansion_r
atio_source":"user input (nozzle expansion ratio)","expansion_ratio_unclamped":6.812965951267421,"lambda_divergence_ap
plied":0.985,"length_fraction_of_15deg_conical":0.8,"nozzle_contour_modelled":true,"nozzle_length_mm":244.765509529773
57,"nozzle_type":"bell_80","throat_diameter_mm":66.54019482251404},"expansion_ratio":12.0,"cooling_type":"ablative","f
uel_type":"rp1","oxidizer_type":"lox","structural_analysis":{"chamber_structure":{"allowable_stress":47.47649999999999
4,"allowable_stress_sizing":47.476499999999994,"chamber_diameter":133.08038964502808,"derating_basis":{"above_curve_en
velope":false,"below_curve_envelope":false,"curve_max_temp_C":600.0,"curve_min_temp_C":20.0},"derating_factor":0.38287
499999999997,"design_mode":"verify","hoop_safety_factor":0.356750533468052,"hoop_stress":332.70097411257024,"internal_
pressure":50.0,"manufacturing_floor_changed_plate":false,"material":"CuCrZr (C18150, aged)","material_key":"cucrzr","m
aterial_selection_source":"user input (chamber material)","model_validity_evaluations":{"chamber_hot_wall":{"above_der
ating_curve_data":false,"at_or_above_melting_point":false,"derating_curve_last_point_K":873.15,"melting_point_K":1349,
"wall_temperature_K":800.0}},"model_validity_limit_exceeded":false,"model_validity_reasons":[],"required_wall_thicknes
s":7.007698000327958,"required_wall_thickness_governing":"chamber_hoop","required_wall_thickness_hoop":7.0076980003279
58,"required_wall_thickness_throat":2.539156151885758,"safety_factor":2.5,"safety_factor_is_tautological":false,"safet
y_factor_source":"user input (safety factor)","stress_margin":-600.7698000327957,"throat_meridional_check":{"constant_
pc_meridional_force_downstream_kn":191.25848312907155,"constant_pc_meridional_force_upstream_kn":17.387134829915595,"c
onstant_pc_to_isentropic_equivalent_ratio":8.36536016124567,"contraction_ratio":4.0,"equivalent_stress":120.5502470450
0416,"expansion_ratio":12.0,"gamma":1.2134176416309834,"governing_free_body":"downstream","meridional_force_downstream
_kn":8.90456148148597,"meridional_force_upstream_kn":20.697290711532407,"required_wall_thickness":2.539156151885758,"s
afety_factor":0.9845790689727068,"status":"evaluated","throat_radius_mm":33.27009741125702,"throat_static_pressure_bar
":28.093881288245942},"wall_temperature":800.0,"wall_temperature_design_target_K":800.0,"wall_temperature_solved":fals
e,"wall_temperature_source":"ASSUMPTION - your design target (max_wall_temp), NOT solved","wall_thickness":1.0,"wall_t
hickness_source":"user input (chamber wall thickness)","yield_strength":310.0,"yield_strength_at_wall_temp":118.691249
99999998},"closure_joint":{"status":"not_sized"},"design_requirements":{"burst_pressure":75.0,"code":"nasa_std_5012c",
"mdp_bar":50.0,"operating_temperature":3328.4475602858874,"pressure_bearing_layer":"chamber_wall","proof_pressure":60.
0,"qualification_test_pressure":75.0,"thermal_cycles":10},"end_cap_analysis":{"asme_ug34_flat_head_thickness":28.97116
6051066977,"bolt_circle_diameter":183.0803896450281,"bolt_circle_stress":47.476499999999994,"design_mode":"size","desi
gn_pressure_bar":75.0,"design_safety_factor_target":2.5,"dished_head_thickness":10.680266255098399,"earned_safety_fact
or":2.5,"flat_head_thickness":29.553784548544872,"governing_condition":"stress","head_safety_factor":2.5,"head_safety_
factor_by_type":{"dished":2.5,"flat":0.3264960730014843},"head_stress":47.476499999999994,"head_stress_by_type_MPa":{"
dished":47.476499999999994,"flat":363.530406074625},"head_stress_model":"2:1 ellipsoidal head membrane, inverse of ASM
E VIII-1 UG-32(d)","head_thickness_field_by_type":{"dished":"dished_head_thickness","flat":"flat_head_thickness"},"hea
d_thickness_used_mm":10.680266255098399,"head_thickness_used_type":"dished","material":"CuCrZr (C18150, aged)","materi
al_key":"cucrzr","recommended_type":"dished","safety_factor_is_tautological":true,"safety_factor_reads_back_target":tr
ue,"safety_factor_verdict":"PASS","status":"sized","thickness_source":"sized by the structural analyser","yield_streng
th_used_MPa":118.69124999999998}},"thermal_protection":{"chamber_heat_flux":10.456263734902405,"coolant_circuit_status
":"no_cooling_channels","coolant_wall_temperature":500.0,"cooling_channels":0,"cooling_type":"Ablative","heat_flux":35
.4733523373868,"material":"CuCrZr (C18150, aged)","material_service_limit_K":773.0,"material_temperature_ladder_K":{"a
llowable_K":773.0,"melting_K":1349.0,"service_K":773.0},"passive_thermal_protection":{"burn_time_s":30.0,"burn_time_so
urce":"user input (max burn duration)","chamber_liner":{"T_recovery_K":3328.4475602858874,"T_surface_K":2050.0,"b_prim
e":0.13318900228099645,"blowing_blockage":0.9476703166671014,"blowing_gas_fraction":0.5,"blowing_lambda":0.4,"burn_tim
e_s":30.0,"design_margin":1.5,"emissivity":0.9,"emissivity_source":"central materials_db record 'ablative'","flux_basi
s":"surface_energy_balance","function":"Protect the chamber wall, which sees combustion gas directly for the whole bur
n","gas_cp_J_kgK":2144.74676373829,"h_gas_W_m2K":4135.44812996641,"heat_flux_kw_m2":10456.263734902406,"material":"Sil
ica-phenolic (MX-2600 class)","model_valid":false,"q_conv_blocked_kw_m2":5010.288966202642,"q_net_kw_m2":4108.98830371
845,"q_reradiated_kw_m2":901.300662484192,"q_star_mj_kg":8.0,"recession_rate_mm_s":0.36687395568914727,"recession_regi
me":"steady_ablation","station_radius_m":0.06654019482251404,"station_radius_source":"chamber inner radius solved by t
his run (L* and contraction ratio chain)","thickness_rule":"recession x design margin (Level-1 Q*)","thickness_status"
:"NOT_MODELLED","total_recession_mm":11.006218670674418},"cooling_type":"ablative","liner_sizing_status":"NOT_SIZED","
liner_stations_not_sized":["chamber_liner","nozzle_entry_liner"],"nozzle_entry_liner":{"T_recovery_K":3328.44756028588
74,"T_surface_K":2050.0,"b_prime":0.15251783115242679,"blowing_blockage":0.9402331832225206,"blowing_gas_fraction":0.5
,"blowing_lambda":0.4,"burn_time_s":30.0,"design_margin":1.5,"emissivity":0.9,"emissivity_source":"central materials_d
b record 'ablative'","flux_basis":"surface_energy_balance","function":"Protect the convergent entry and the throat, th
e highest flux station of the engine","gas_cp_J_kgK":2144.74676373829,"h_gas_W_m2K":14029.696678137114,"h_gas_source":
"Bartz throat coefficient of this run (cooling result 'bartz_coefficient')","heat_flux_kw_m2":35473.3523373868,"materi
al":"Silica-phenolic (MX-2600 class)","model_valid":false,"q_conv_blocked_kw_m2":16864.240028591135,"q_net_kw_m2":1596
2.939366106943,"q_reradiated_kw_m2":901.300662484192,"q_star_mj_kg":8.0,"recession_rate_mm_s":1.4252624434024055,"rece
ssion_regime":"steady_ablation","station_radius_m":0.03327009741125702,"station_radius_source":"throat radius solved b
y this run (the same D_t the Bartz correlation is evaluated at)","thickness_rule":"recession x design margin (Level-1 
Q*)","thickness_status":"NOT_MODELLED","total_recession_mm":42.75787330207217},"status":"modelled","wall_temperature_h
istory":{}},"total_heat_load_kw":2567.458895871217,"wall_temperature":800.0,"wall_temperature_source":"user input (max
 wall temperature)"},"motor_geometry":{"burn_time":30.0,"chamber_diameter":0.13308038964502808,"chamber_length":0.2663
8512553137994,"chamber_pressure":50.0,"exit_diameter":0.23050199635625176,"expansion_ratio":12.0,"injector_design":{"i
njection_pressure_drop_bar":20.0,"injector_type":"unlike_impinging","number_of_orifices":100,"orifice_diameter_mm":1.0
202473405811627},"isp":254.86521534744162,"motor_name":"HRMA_LIQUID","nozzle_angles":{"contraction_ratio":4.0,"converg
ent_half_angle_deg":30.0,"divergence_efficiency":0.985,"divergent_half_angle_deg":30.0,"exit_angle_deg":8.5,"exit_diam
eter_mm":230.50199635625177,"exit_pressure_bar":0.47416005512049736,"exit_pressure_status":"SOLVED","expansion_ratio":
12.0,"expansion_ratio_clamp_band":[2.5,1000.0],"expansion_ratio_matched":6.812965951267421,"expansion_ratio_source":"u
ser input (nozzle expansion ratio)","expansion_ratio_unclamped":6.812965951267421,"lambda_divergence_applied":0.985,"l
ength_fraction_of_15deg_conical":0.8,"nozzle_contour_modelled":true,"nozzle_length_mm":244.76550952977357,"nozzle_type
":"bell_80","throat_diameter_mm":66.54019482251404},"nozzle_convergent_length":0.05762549908906295,"nozzle_divergent_l
ength":0.24476550952977358,"of_ratio":2.0,"structural_analysis":{"chamber_structure":{"allowable_stress":47.4764999999
99994,"allowable_stress_sizing":47.476499999999994,"chamber_diameter":133.08038964502808,"derating_basis":{"above_curv
e_envelope":false,"below_curve_envelope":false,"curve_max_temp_C":600.0,"curve_min_temp_C":20.0},"derating_factor":0.3
8287499999999997,"design_mode":"verify","hoop_safety_factor":0.356750533468052,"hoop_stress":332.70097411257024,"inter
nal_pressure":50.0,"manufacturing_floor_changed_plate":false,"material":"CuCrZr (C18150, aged)","material_key":"cucrzr
","material_selection_source":"user input (chamber material)","model_validity_evaluations":{"chamber_hot_wall":{"above
_derating_curve_data":false,"at_or_above_melting_point":false,"derating_curve_last_point_K":873.15,"melting_point_K":1
349,"wall_temperature_K":800.0}},"model_validity_limit_exceeded":false,"model_validity_reasons":[],"required_wall_thic
kness":7.007698000327958,"required_wall_thickness_governing":"chamber_hoop","required_wall_thickness_hoop":7.007698000
327958,"required_wall_thickness_throat":2.539156151885758,"safety_factor":2.5,"safety_factor_is_tautological":false,"s
afety_factor_source":"user input (safety factor)","stress_margin":-600.7698000327957,"throat_meridional_check":{"const
ant_pc_meridional_force_downstream_kn":191.25848312907155,"constant_pc_meridional_force_upstream_kn":17.38713482991559
5,"constant_pc_to_isentropic_equivalent_ratio":8.36536016124567,"contraction_ratio":4.0,"equivalent_stress":120.550247
04500416,"expansion_ratio":12.0,"gamma":1.2134176416309834,"governing_free_body":"downstream","meridional_force_downst
ream_kn":8.90456148148597,"meridional_force_upstream_kn":20.697290711532407,"required_wall_thickness":2.53915615188575
8,"safety_factor":0.9845790689727068,"status":"evaluated","throat_radius_mm":33.27009741125702,"throat_static_pressure
_bar":28.093881288245942},"wall_temperature":800.0,"wall_temperature_design_target_K":800.0,"wall_temperature_solved":
false,"wall_temperature_source":"ASSUMPTION - your design target (max_wall_temp), NOT solved","wall_thickness":1.0,"wa
ll_thickness_source":"user input (chamber wall thickness)","yield_strength":310.0,"yield_strength_at_wall_temp":118.69
124999999998},"closure_joint":{"status":"not_sized"},"design_requirements":{"burst_pressure":75.0,"code":"nasa_std_501
2c","mdp_bar":50.0,"operating_temperature":3328.4475602858874,"pressure_bearing_layer":"chamber_wall","proof_pressure"
:60.0,"qualification_test_pressure":75.0,"thermal_cycles":10},"end_cap_analysis":{"asme_ug34_flat_head_thickness":28.9
71166051066977,"bolt_circle_diameter":183.0803896450281,"bolt_circle_stress":47.476499999999994,"design_mode":"size","
design_pressure_bar":75.0,"design_safety_factor_target":2.5,"dished_head_thickness":10.680266255098399,"earned_safety_
factor":2.5,"flat_head_thickness":29.553784548544872,"governing_condition":"stress","head_safety_factor":2.5,"head_saf
ety_factor_by_type":{"dished":2.5,"flat":0.3264960730014843},"head_stress":47.476499999999994,"head_stress_by_type_MPa
":{"dished":47.476499999999994,"flat":363.530406074625},"head_stress_model":"2:1 ellipsoidal head membrane, inverse of
 ASME VIII-1 UG-32(d)","head_thickness_field_by_type":{"dished":"dished_head_thickness","flat":"flat_head_thickness"},
"head_thickness_used_mm":10.680266255098399,"head_thickness_used_type":"dished","material":"CuCrZr (C18150, aged)","ma
terial_key":"cucrzr","recommended_type":"dished","safety_factor_is_tautological":true,"safety_factor_reads_back_target
":true,"safety_factor_verdict":"PASS","status":"sized","thickness_source":"sized by the structural analyser","yield_st
rength_used_MPa":118.69124999999998}},"throat_diameter":0.06654019482251404,"thrust":25000.0},"cooling_system":{"coola
nt_exit_temperature":300.0},"injector_design":{"injection_pressure_drop_fuel_bar":20.0,"injection_pressure_drop_ox_bar
":20.0}}
""".replace("\n", ""))

ABLATIVE_12BAR = json.loads(r"""
{"burn_time":30.0,"chamber_pressure":12,"chamber_diameter":133.13783324621468,"chamber_length":266.3706158094888,"thro
at_diameter":0.06656891662310734,"exit_diameter":0.11530074579603833,"nozzle_material":"cucrzr","nozzle_contour":{"poi
nts":[[0.0,0.06656891662310734],[0.002217322034539199,0.06644757603504355],[0.004434644069078398,0.0660853236898613],[
0.006651966103617597,0.06548744204247463],[0.008869288138156796,0.06466264955361464],[0.011086610172695995,0.063622973
55503985],[0.013303932207235193,0.06238357486395594],[0.015521254241774392,0.060962526704161704],[0.017738576276313592
,0.05938055115774873],[0.019955898310852788,0.057660716990482405],[0.02217322034539199,0.055828103257250745],[0.024390
54237993119,0.053909433592971],[0.026607864414470387,0.05193268652181619],[0.028825186449009586,0.04992668746733051],[
0.031042508483548784,0.047920688412844824],[0.03325983051808798,0.04594394134169001],[0.035477152552627185,0.044025271
677410265],[0.037694474587166384,0.042192657944178605],[0.039911796621705575,0.04047282377691228],[0.04212911865624478
,0.038890848230499306],[0.04434644069078398,0.03746980007070508],[0.04656376272532318,0.03623040137962116],[0.04878108
475986238,0.035190725381046374],[0.050998406794401575,0.03436593289218639],[0.053215728828940774,0.033768051244799716]
,[0.05543305086347998,0.03340579889961748],[0.05765037289801917,0.03328445831155367],[0.058125789335215026,0.033293349
61455915],[0.05860054085953478,0.03332001108828437],[0.059073963488043134,0.03336440544424749],[0.05954539509638571,0.
033426470592927436],[0.060014176344829896,0.03350611973060164],[0.060479651600411036,0.03360324146074893],[0.060941169
853894445,0.03371769994984765],[0.06139808563027066,0.03384933511735108],[0.061849759891510626,0.0339979628595746],[0.
06229556093031818,0.03416337530718131],[0.06273486525362978,0.034345341115906106],[0.06316705845462597,0.0345436057901
11565],[0.06359153607203488,0.03475789203872308],[0.06400770443552592,0.03498790016304551],[0.06636339094725907,0.0363
2477871298644],[0.06873490110245403,0.03762443766427049],[0.0711222349011108,0.03888687701689763],[0.0735253923432294,
0.040112096770867876],[0.0759443734288098,0.041300096926181244],[0.07837917815785199,0.0424508774828377],[0.0808298065
3035605,0.04356443844083728],[0.08329625854632189,0.04464077980017994],[0.08577853420574956,0.04567990156086573],[0.08
827663350863904,0.04668180372289461],[0.0907905564549903,0.047646486286266596],[0.09332030304480343,0.0485739492509817
],[0.09586587327807836,0.049464192617039895],[0.09842726715481509,0.05031721638444121],[0.10100448467501363,0.05113302
055318563],[0.10359752583867401,0.05191160512327315],[0.10620639064579618,0.05265297009470377],[0.10883107909638016,0.
0533571154674775],[0.11147159119042596,0.05402404124159434],[0.11412792692793361,0.05465374741705429],[0.1168000863089
0305,0.055246233993857335],[0.1194880693333343,0.055801500972003495],[0.12219187600122736,0.05631954835149274],[0.1249
1150631258224,0.05680037613232512],[0.12764696026739894,0.05724398431450059],[0.13039823786567745,0.057650372898019164
]]},"nozzle_geometry":{"wall_thickness":1.0},"nozzle_design":{"performance":{"ambient_pressure":1.01325,"exit_mach":2.
3878514583710557,"exit_pressure":0.7981373660117974,"exit_state_source":"liquid_rocket_engine.calculate_altitude_perfo
rmance sea-level (altitude = 0 m) row of THIS design","exit_velocity":2386.5475564752624},"schema_source":"motor_viz3d
.js readNozzleExit contract (nozzle_design.performance), shared with the hybrid engine"},"nozzle_angles":{"contraction
_ratio":4.0,"convergent_half_angle_deg":30.0,"divergence_efficiency":0.985,"divergent_half_angle_deg":30.0,"exit_angle
_deg":8.5,"exit_diameter_mm":115.30074579603833,"exit_pressure_bar":0.7981373660117974,"exit_pressure_status":"SOLVED"
,"expansion_ratio":3.0,"expansion_ratio_clamp_band":[2.5,1000.0],"expansion_ratio_matched":2.5485658934445685,"expansi
on_ratio_source":"user input (nozzle expansion ratio)","expansion_ratio_unclamped":2.5485658934445685,"lambda_divergen
ce_applied":0.985,"length_fraction_of_15deg_conical":0.8,"nozzle_contour_modelled":true,"nozzle_length_mm":72.74786496
765829,"nozzle_type":"bell_80","throat_diameter_mm":66.56891662310734},"expansion_ratio":3.0,"cooling_type":"ablative"
,"fuel_type":"rp1","oxidizer_type":"lox","structural_analysis":{"chamber_structure":{"allowable_stress":47.47649999999
9994,"allowable_stress_sizing":47.476499999999994,"chamber_diameter":133.13783324621468,"derating_basis":{"above_curve
_envelope":false,"below_curve_envelope":false,"curve_max_temp_C":600.0,"curve_min_temp_C":20.0},"derating_factor":0.38
287499999999997,"design_mode":"verify","hoop_safety_factor":1.4858192083851138,"hoop_stress":79.8826999477288,"interna
l_pressure":12.0,"manufacturing_floor_changed_plate":false,"material":"CuCrZr (C18150, aged)","material_key":"cucrzr",
"material_selection_source":"user input (chamber material)","model_validity_evaluations":{"chamber_hot_wall":{"above_d
erating_curve_data":false,"at_or_above_melting_point":false,"derating_curve_last_point_K":873.15,"melting_point_K":134
9,"wall_temperature_K":800.0}},"model_validity_limit_exceeded":false,"model_validity_reasons":[],"required_wall_thickn
ess":2.0,"required_wall_thickness_governing":"manufacturing_floor","required_wall_thickness_hoop":1.6825734826225358,"
required_wall_thickness_throat":0.5544160541114375,"safety_factor":2.5,"safety_factor_is_tautological":false,"safety_f
actor_source":"user input (safety factor)","stress_margin":-68.25734826225356,"throat_meridional_check":{"constant_pc_
meridional_force_downstream_kn":8.3530311549586,"constant_pc_meridional_force_upstream_kn":4.1765155774793,"constant_p
c_to_isentropic_equivalent_ratio":2.6282633211632858,"contraction_ratio":4.0,"equivalent_stress":26.321733793021657,"e
xpansion_ratio":3.0,"gamma":1.1918341748505947,"governing_free_body":"downstream","meridional_force_downstream_kn":1.3
146566275002338,"meridional_force_upstream_kn":4.962182505847028,"required_wall_thickness":0.5544160541114375,"safety_
factor":4.509248932206247,"status":"evaluated","throat_radius_mm":33.28445831155367,"throat_static_pressure_bar":6.792
801883379743},"wall_temperature":800.0,"wall_temperature_design_target_K":800.0,"wall_temperature_solved":false,"wall_
temperature_source":"ASSUMPTION - your design target (max_wall_temp), NOT solved","wall_thickness":1.0,"wall_thickness
_source":"user input (chamber wall thickness)","yield_strength":310.0,"yield_strength_at_wall_temp":118.69124999999998
},"closure_joint":{"status":"not_sized"},"design_requirements":{"burst_pressure":18.0,"code":"nasa_std_5012c","mdp_bar
":12.0,"operating_temperature":3208.7991918267326,"pressure_bearing_layer":"chamber_wall","proof_pressure":14.39999999
9999999,"qualification_test_pressure":18.0,"thermal_cycles":10},"end_cap_analysis":{"asme_ug34_flat_head_thickness":14
.199041128840765,"bolt_circle_diameter":183.13783324621468,"bolt_circle_stress":47.476499999999994,"design_mode":"size
","design_pressure_bar":18.0,"design_safety_factor_target":2.5,"dished_head_thickness":2.5334654767602935,"earned_safe
ty_factor":2.5,"flat_head_thickness":14.484587937468698,"governing_condition":"stress","head_safety_factor":2.5,"head_
safety_factor_by_type":{"dished":2.5,"flat":0.07648172952555601},"head_stress":47.476499999999994,"head_stress_by_type
_MPa":{"dished":47.476499999999994,"flat":1551.8902453734372},"head_stress_model":"2:1 ellipsoidal head membrane, inve
rse of ASME VIII-1 UG-32(d)","head_thickness_field_by_type":{"dished":"dished_head_thickness","flat":"flat_head_thickn
ess"},"head_thickness_used_mm":2.5334654767602935,"head_thickness_used_type":"dished","material":"CuCrZr (C18150, aged
)","material_key":"cucrzr","recommended_type":"dished","safety_factor_is_tautological":true,"safety_factor_reads_back_
target":true,"safety_factor_verdict":"PASS","status":"sized","thickness_source":"sized by the structural analyser","yi
eld_strength_used_MPa":118.69124999999998}},"thermal_protection":{"chamber_heat_flux":3.173302327759053,"coolant_circu
it_status":"no_cooling_channels","coolant_wall_temperature":500.0,"cooling_channels":0,"cooling_type":"Ablative","heat
_flux":10.789286428293263,"material":"CuCrZr (C18150, aged)","material_service_limit_K":773.0,"material_temperature_la
dder_K":{"allowable_K":773.0,"melting_K":1349.0,"service_K":773.0},"passive_thermal_protection":{"burn_time_s":30.0,"b
urn_time_source":"user input (max burn duration)","chamber_liner":{"T_recovery_K":3208.7991918267326,"T_surface_K":205
0.0,"b_prime":0.059725893117961074,"blowing_blockage":0.9762998852373503,"blowing_gas_fraction":0.5,"blowing_lambda":0
.4,"burn_time_s":30.0,"design_margin":1.5,"emissivity":0.9,"emissivity_source":"central materials_db record 'ablative'
","flux_basis":"surface_energy_balance","function":"Protect the chamber wall, which sees combustion gas directly for t
he whole burn","gas_cp_J_kgK":2137.009179781811,"h_gas_W_m2K":1317.379355874224,"heat_flux_kw_m2":3173.302327759053,"m
aterial":"Silica-phenolic (MX-2600 class)","model_valid":true,"q_conv_blocked_kw_m2":1490.3980559720053,"q_net_kw_m2":
589.0973934878132,"q_reradiated_kw_m2":901.300662484192,"q_star_mj_kg":8.0,"recession_rate_mm_s":0.05259798156141189,"
recession_regime":"steady_ablation","station_radius_m":0.06656891662310735,"station_radius_source":"chamber inner radi
us solved by this run (L* and contraction ratio chain)","thickness":2.366909170263535,"thickness_rule":"recession x de
sign margin (Level-1 Q*)","thickness_status":"sized","total_recession_mm":1.5779394468423567},"cooling_type":"ablative
","liner_sizing_status":"PARTIALLY_SIZED","liner_stations_not_sized":["nozzle_entry_liner"],"nozzle_entry_liner":{"T_r
ecovery_K":3208.7991918267326,"T_surface_K":2050.0,"b_prime":0.12055341383311446,"blowing_blockage":0.9525536143686427
,"blowing_gas_fraction":0.5,"blowing_lambda":0.4,"burn_time_s":30.0,"design_margin":1.5,"emissivity":0.9,"emissivity_s
ource":"central materials_db record 'ablative'","flux_basis":"surface_energy_balance","function":"Protect the converge
nt entry and the throat, the highest flux station of the engine","gas_cp_J_kgK":2137.009179781811,"h_gas_W_m2K":4479.1
14101707713,"h_gas_source":"Bartz throat coefficient of this run (cooling result 'bartz_coefficient')","heat_flux_kw_m
2":10789.286428293262,"material":"Silica-phenolic (MX-2600 class)","model_valid":false,"q_conv_blocked_kw_m2":4944.128
375290241,"q_net_kw_m2":4042.827712806049,"q_reradiated_kw_m2":901.300662484192,"q_star_mj_kg":8.0,"recession_rate_mm_
s":0.36096676007196865,"recession_regime":"steady_ablation","station_radius_m":0.03328445831155367,"station_radius_sou
rce":"throat radius solved by this run (the same D_t the Bartz correlation is evaluated at)","thickness_rule":"recessi
on x design margin (Level-1 Q*)","thickness_status":"NOT_MODELLED","total_recession_mm":10.82900280215906},"status":"m
odelled","wall_temperature_history":{}},"total_heat_load_kw":597.5370565898395,"wall_temperature":800.0,"wall_temperat
ure_source":"user input (max wall temperature)"},"motor_geometry":{"burn_time":30.0,"chamber_diameter":0.1331378332462
147,"chamber_length":0.26637061580948884,"chamber_pressure":12.0,"exit_diameter":0.11530074579603833,"expansion_ratio"
:3.0,"injector_design":{"injection_pressure_drop_bar":20.0,"injector_type":"unlike_impinging","number_of_orifices":100
,"orifice_diameter_mm":0.5020175090844052},"isp":214.82935456429493,"motor_name":"HRMA_LIQUID","nozzle_angles":{"contr
action_ratio":4.0,"convergent_half_angle_deg":30.0,"divergence_efficiency":0.985,"divergent_half_angle_deg":30.0,"exit
_angle_deg":8.5,"exit_diameter_mm":115.30074579603833,"exit_pressure_bar":0.7981373660117974,"exit_pressure_status":"S
OLVED","expansion_ratio":3.0,"expansion_ratio_clamp_band":[2.5,1000.0],"expansion_ratio_matched":2.5485658934445685,"e
xpansion_ratio_source":"user input (nozzle expansion ratio)","expansion_ratio_unclamped":2.5485658934445685,"lambda_di
vergence_applied":0.985,"length_fraction_of_15deg_conical":0.8,"nozzle_contour_modelled":true,"nozzle_length_mm":72.74
786496765829,"nozzle_type":"bell_80","throat_diameter_mm":66.56891662310734},"nozzle_convergent_length":0.057650372898
01917,"nozzle_divergent_length":0.07274786496765828,"of_ratio":2.0,"structural_analysis":{"chamber_structure":{"allowa
ble_stress":47.476499999999994,"allowable_stress_sizing":47.476499999999994,"chamber_diameter":133.13783324621468,"der
ating_basis":{"above_curve_envelope":false,"below_curve_envelope":false,"curve_max_temp_C":600.0,"curve_min_temp_C":20
.0},"derating_factor":0.38287499999999997,"design_mode":"verify","hoop_safety_factor":1.4858192083851138,"hoop_stress"
:79.8826999477288,"internal_pressure":12.0,"manufacturing_floor_changed_plate":false,"material":"CuCrZr (C18150, aged)
","material_key":"cucrzr","material_selection_source":"user input (chamber material)","model_validity_evaluations":{"c
hamber_hot_wall":{"above_derating_curve_data":false,"at_or_above_melting_point":false,"derating_curve_last_point_K":87
3.15,"melting_point_K":1349,"wall_temperature_K":800.0}},"model_validity_limit_exceeded":false,"model_validity_reasons
":[],"required_wall_thickness":2.0,"required_wall_thickness_governing":"manufacturing_floor","required_wall_thickness_
hoop":1.6825734826225358,"required_wall_thickness_throat":0.5544160541114375,"safety_factor":2.5,"safety_factor_is_tau
tological":false,"safety_factor_source":"user input (safety factor)","stress_margin":-68.25734826225356,"throat_meridi
onal_check":{"constant_pc_meridional_force_downstream_kn":8.3530311549586,"constant_pc_meridional_force_upstream_kn":4
.1765155774793,"constant_pc_to_isentropic_equivalent_ratio":2.6282633211632858,"contraction_ratio":4.0,"equivalent_str
ess":26.321733793021657,"expansion_ratio":3.0,"gamma":1.1918341748505947,"governing_free_body":"downstream","meridiona
l_force_downstream_kn":1.3146566275002338,"meridional_force_upstream_kn":4.962182505847028,"required_wall_thickness":0
.5544160541114375,"safety_factor":4.509248932206247,"status":"evaluated","throat_radius_mm":33.28445831155367,"throat_
static_pressure_bar":6.792801883379743},"wall_temperature":800.0,"wall_temperature_design_target_K":800.0,"wall_temper
ature_solved":false,"wall_temperature_source":"ASSUMPTION - your design target (max_wall_temp), NOT solved","wall_thic
kness":1.0,"wall_thickness_source":"user input (chamber wall thickness)","yield_strength":310.0,"yield_strength_at_wal
l_temp":118.69124999999998},"closure_joint":{"status":"not_sized"},"design_requirements":{"burst_pressure":18.0,"code"
:"nasa_std_5012c","mdp_bar":12.0,"operating_temperature":3208.7991918267326,"pressure_bearing_layer":"chamber_wall","p
roof_pressure":14.399999999999999,"qualification_test_pressure":18.0,"thermal_cycles":10},"end_cap_analysis":{"asme_ug
34_flat_head_thickness":14.199041128840765,"bolt_circle_diameter":183.13783324621468,"bolt_circle_stress":47.476499999
999994,"design_mode":"size","design_pressure_bar":18.0,"design_safety_factor_target":2.5,"dished_head_thickness":2.533
4654767602935,"earned_safety_factor":2.5,"flat_head_thickness":14.484587937468698,"governing_condition":"stress","head
_safety_factor":2.5,"head_safety_factor_by_type":{"dished":2.5,"flat":0.07648172952555601},"head_stress":47.4764999999
99994,"head_stress_by_type_MPa":{"dished":47.476499999999994,"flat":1551.8902453734372},"head_stress_model":"2:1 ellip
soidal head membrane, inverse of ASME VIII-1 UG-32(d)","head_thickness_field_by_type":{"dished":"dished_head_thickness
","flat":"flat_head_thickness"},"head_thickness_used_mm":2.5334654767602935,"head_thickness_used_type":"dished","mater
ial":"CuCrZr (C18150, aged)","material_key":"cucrzr","recommended_type":"dished","safety_factor_is_tautological":true,
"safety_factor_reads_back_target":true,"safety_factor_verdict":"PASS","status":"sized","thickness_source":"sized by th
e structural analyser","yield_strength_used_MPa":118.69124999999998}},"throat_diameter":0.06656891662310734,"thrust":5
000.0},"cooling_system":{"coolant_exit_temperature":300.0},"injector_design":{"injection_pressure_drop_fuel_bar":20.0,
"injection_pressure_drop_ox_bar":20.0}}
""".replace("\n", ""))

