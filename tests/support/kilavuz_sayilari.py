"""Kılavuzun örnek sayıları: hangi cümlede hangi değer durur (V310/G10).

Her satır bir cümlenin iki dildeki kalıbıdır. ``<ad:2>`` yerine ``degerler``
tablosundaki değer iki ondalıkla yazılır; ``m`` eki bağıntı içi yazımdır
(``{,}``), ``'den`` eki Türkçe ünlü uyumuyla kurulur. Kalıp bölümde tam bir kez
geçmelidir. Sınama değeri metinle karşılaştırır (``tests/test_v310_kilavuz_*``),
``docs/user_guide/ornek_sayilari.py`` aynı kalıpla metni yeniler: sayının
yazıldığı ikinci bir yer yoktur.

``sahipsiz`` örnek bölümlerinde ne bir kalıba ne de girdi listesine (``SABIT``)
ait olan sayıları döndürür; yeni cümle yazılınca sayısı ya kalıba bağlanır ya
da girdi olarak adıyla yazılır.
"""
import json
import math
import re
from pathlib import Path

BURASI = Path(__file__).resolve().parent
GOVDE = BURASI / 'kilavuz_govdeleri.json'
ANALIZ = BURASI / 'kilavuz_analizleri.json'
SAYI = r'\d+(?:(?:\\,|\{,\}|\{\.\}|[.,])\d+)*'
YER = re.compile(r"<([\w.]+):(\d)(m?)(?:'(den|de|e|dir))?>")

# ------------------------------------------------------------- sayı yazımı

#: okunuşun son sözcüğüne göre ekler: ayrılma, yönelme, bildirme
_EK = {0: 'dan a dır', 1: 'den e dir', 2: 'den ye dir', 3: 'ten e tür',
       4: 'ten e tür', 5: 'ten e tir', 6: 'dan ya dır', 7: 'den ye dir',
       8: 'den e dir', 9: 'dan a dur', 10: 'dan a dur', 20: 'den ye dir',
       30: 'dan a dur', 40: 'tan a tır', 50: 'den ye dir', 60: 'tan a tır',
       70: 'ten e tir', 80: 'den e dir', 90: 'dan a dır', 100: 'den e dür',
       1000: 'den e dir'}


def ek(yazi, tur):
    """``209,6`` + ``den`` → ``dan`` (altı'dan)."""
    n = int(re.sub(r'\D', '', re.split(r'[,.](?=\d+$)', yazi)[-1]))
    n = (n % 10 or n % 100 or (100 if n % 1000 else 1000)) if n else 0
    if tur == 'de':
        return _EK[n].split()[0][:-1]
    return _EK[n].split()[('den', 'e', 'dir').index(tur)]


def yaz(v, basamak, dil, bagimti=False):
    """TR ondalık virgül, EN nokta; beş basamaktan başlayan grup ``\\,``."""
    tam, _, on = ('%.*f' % (basamak, v)).partition('.')
    if len(tam.lstrip('-')) > 4:
        tam = re.sub(r'\B(?=(\d{3})+$)', r'\\,', tam)
    a = ',' if dil == 'tr' else '.'
    return tam + ((('{%s}' % a) if bagimti else a) + on if on else '')


# ---------------------------------------------------------------- değerler

def _anda(egri, t):
    return min(range(len(egri['time'])), key=lambda i: abs(egri['time'][i] - t))


def katalog_cifti():
    """(a·1e4 [SI], n): r[m/s] = a·G^n; yayımlanan mm/s ⟷ g/cm²·s biçiminden
    çevrilir (1 g/cm²·s = 10 kg/m²·s): a_SI = a_mm · 1e-3 / 10^n."""
    from hrma.data.propellant_database import HYBRID_REGRESSION_COEFFICIENTS
    c = HYBRID_REGRESSION_COEFFICIENTS['htpb']
    a_mm, n = round(c['a'] * 1e3 * 10 ** c['n'], 3), round(c['n'], 3)
    assert abs(c['a'] / (a_mm * 1e-3 / 10 ** n) - 1) < 2e-3
    return c['a'] * 1e4, n


def _hibrit(hesap):
    y = hesap('/calculate')
    h, enj = y['motor'], y['injector']
    yed = hesap('/calculate', of_ratio=7)['motor']
    bos, b = {'regression_a': None, 'regression_n': None}, \
        h['of_shift']['blowdown']
    port = h['port_history']['port_diameter']
    c = h['structural_analysis']['chamber_analysis']
    isi = h['thermal_protection']['wall_temperature_history']
    ast = h['thermal_protection']['chamber_liner']
    bog = h['nozzle_material_analysis']['throat_thermal']
    f, itki = h['oxidizer_feed_phases'], h['thrust_curve']['thrust']
    ri = h['chamber_diameter'] * 500
    assert c['pressure_hoop_model'] == 'thin_wall', (
        'çember gerilmesi cümlesi ve bağıntısı değişmeli: Lamé')
    d = {
        'F': h['thrust'], 'F_son': itki[-1],
        'F_dusus': 100 * (1 - itki[-1] / h['thrust']), 'pc': h['chamber_pressure'],
        'of': h['of_ratio'], 'sure_istenen': h['burn_time_requested_s'],
        'isp': h['isp'], 'cs': h['c_star'], 'cs_kur': h['c_star_theoretical'],
        'eta': 100 * h['eta_c_star'], 'eta_ort': h['c_star_efficiency']['mean'],
        'eta_n': h['c_star_efficiency']['n_tests'], 'cf': h['cf'],
        'It': h['total_impulse'], 'It_k': h['total_impulse'] / 1e3,
        'It_istenen': h['total_impulse_requested_Ns'],
        'm': h['mdot_total'], 'm_ox': h['mdot_ox'], 'm_f': h['mdot_f'],
        'm_ox_son': b['mdot_ox_kg_s'][-1], 'dt': h['throat_diameter'] * 1e3,
        'de': h['exit_diameter'] * 1e3, 'eps': h['expansion_ratio'],
        'pe': h['nozzle_flow_quasi1d']['exit']['pressure_Pa'] / 1e5,
        'Me': h['nozzle_flow_quasi1d']['exit']['mach'],
        'sivi': h['liquid_feed_time_s'], 'kuyruk': h['gas_tail_time_s'],
        'sure': h['burn_time'], 'itici': h['propellant_mass_total'],
        'ox': h['oxidizer_mass'], 'yakit': h['fuel_mass'],
        'ox_kalan': h['oxidizer_mass_residual_kg'],
        'duzey': f['pull_through_height_m'] * 1e3, 'sivi_kalan': f['liquid_left_kg'],
        'L': h['grain_length'] * 1e3, 'D': h['chamber_diameter'] * 1e3,
        'LD': h['grain_length'] / h['chamber_diameter'],
        'port0': port[0] * 1e3, 'port1': port[-1] * 1e3,
        'port_bosluk': (h['chamber_diameter'] - port[-1]) * 500,
        'Gox': h['g_ox_design'], 'Gox_son': h['g_ox_final'],
        'Gox_bosalma': b['mdot_ox_kg_s'][-1] / (math.pi / 4 * port[-1] ** 2),
        'r': h['regression_rate'] * 1e3, 'r_ort': h['regression_rate_avg'] * 1e3,
        'Lst': h['l_star'], 'Lst_ger': h['l_star_achieved'],
        'isp_ort': h['isp_delivered_avg_s'],
        'isp_fark': abs(b['isp_delta_vs_design_pct']), 'of_son': b['of_ratio'][-1],
        'p_tank': enj['injector_inlet_pressure_bar'],
        'n_delik': h['injector_design']['number_of_orifices'],
        'd_delik': h['injector_design']['orifice_diameter_mm'],
        'dp': h['injector_design']['injection_pressure_drop_bar'],
        'v': h['injector_design']['injection_velocity_m_s'],
        'cd': h['injector_design']['discharge_coefficient'],
        'dp_pc': h['injector_design']['injection_pressure_drop_bar']
        / h['chamber_pressure'], 'ld_delik': enj['L_D_ratio'],
        'dp_hedef': enj['pressure_drop_for_target_velocity_bar'],
        'T_ast_sinir': isi['max_service_temp_K'], 'T_ast_son': isi['T_inner_final_K'],
        't_ast': isi['time_to_limit_s'],
        'T_erime': isi['melting_point_K'], 'astar': ast['thickness'],
        'astar_ger': ast['recession_allowance_mm'],
        'astar_ham': ast['total_recession_mm'], 'astar_kat': ast['design_margin'],
        'astar_ilet': ast['conduction_allowance_mm'],
        'sig': c['hoop_stress'], 'sig_izin': c['allowable_stress'],
        'sf': c['earned_safety_factor'], 'cidar': c['wall_thickness_used_mm'],
        'ri': ri, 'ro': ri + c['wall_thickness_used_mm'],
        # yanıtın kendi tasarım basıncı (bar → MPa); katsayı metne yazılmaz
        'p_tas': h['structural_analysis']['design_parameters']['design_pressure'] / 10,
        'sf_hedef': c['design_safety_factor_target'],
        'T_bog': bog['throat_wall_temperature_K'], 'T_izin': bog['allowable_temperature_K'],
        'of_eniyi': h['optimum_of_ratio'],
        'tank_kabuk': h['oxidizer_tank_pressure_vessel']['shell_mass_kg'],
        'isp_7': yed['isp'], 'm_7': yed['mdot_total'], 'cs_7': yed['c_star'],
        'cs_kur_7': yed['c_star_theoretical'], 'L_7': yed['grain_length'] * 1e3,
        'T_bog_7': yed['nozzle_material_analysis']['throat_thermal'][
            'throat_wall_temperature_K'],
        'isp_kazanc': 100 * (yed['isp'] / h['isp'] - 1),
        'isp_vak': h['vacuum_isp'], 'kat_a': katalog_cifti()[0],
        'kat_n': katalog_cifti()[1],
        'f_calk': h['oxidizer_tank_slosh']['slosh']['f1_hz'],
        'm_calk': h['oxidizer_tank_slosh']['slosh']['slosh_mass_kg'],
    }
    for ad, deg in (('k0', {}), ('k1', {'mass_flux_chamber': 350}), ('k2', bos),
                    ('k3', dict(bos, mass_flux_chamber=350)),
                    ('k4', dict(bos, mass_flux_chamber=350, port_count=2))):
        k = hesap('/calculate', **deg)['motor']
        d.update({ad + '.L': k['grain_length'] * 1e3,
                  ad + '.D': k['chamber_diameter'] * 1e3,
                  ad + '.LD': k['grain_length'] / k['chamber_diameter'],
                  ad + '.m': k['design_summary']['key_dimensions'][
                      'dry_mass_estimate_kg'], ad + '.isp': k['isp']})
    d['k_uzama'] = 100 * (d['k2.L'] / d['k0.L'] - 1)
    d['k_isp'] = max(d['k%d.isp' % i] for i in range(5)) - min(
        d['k%d.isp' % i] for i in range(5))
    return d


def _kati(hesap):
    y = hesap('/calculate_solid')
    e, yap = y['thrust_curve'], y['structural_analysis']
    i = _anda(e, 0.8)
    ate = 0.98 * math.pi / 4 * (y['throat_diameter'] / 1e3) ** 2
    kn = [a / ate for a in e['burn_area']]
    rho, kap = y['density'], yap['end_cap_analysis']
    p, bog = y['safety_analysis']['pressure_safety'], y['nozzle_material_analysis']
    tane, kut = yap['grain_structural'], y['design_summary']['masses']
    uy = {w['code'].split('.')[-1]: w.get('params') or {} for w in y['warnings']
          if isinstance(w, dict)}
    cea = {r['quantity']: r['cea'] for r in y['cea_comparison']['rows']}
    # yanan kalınlık: hızın zamana göre toplamı (yamuk kuralı)
    r = [m / (rho * a) for m, a in zip(e['mass_flow'], e['burn_area'])]
    yanan = sum((r[k] + r[k + 1]) / 2 * (e['time'][k + 1] - e['time'][k])
                for k in range(i))
    kas = p['evaluated_case_thickness_mm']
    dis = y['case_bore']['case_inner_diameter_mm'] + 2 * kas
    civ = hesap('/calculate_solid', closure_bolt_count=16)[
        'structural_analysis']['end_cap_analysis']
    d = {'pc': y['chamber_pressure'], 'yanan': yanan * 1e3,
         'web': y['grain_design']['web_thickness_mm'], 'P08': e['pressure'][i],
         'F08': e['thrust'][i], 'Ab08': e['burn_area'][i] * 1e4, 'Kn08': kn[i],
         'Kn0': kn[0], 'Kn1': kn[-1], 'r08': r[i] * 1e3, 'cs': y['c_star'],
         'P_tepe': max(e['pressure']), 'dt': y['throat_diameter'],
         'T': cea['chamber_temperature'], 'M': cea['chamber_molecular_weight'],
         'g': cea['chamber_gamma'], 'cs_cea': cea['c_star'],
         'p_cal': p['max_operating_pressure_bar'], 'p_den': p['proof_pressure_bar'],
         'p_ger': p['required_burst_pressure_bar'], 'p_tas': p['design_pressure_bar'],
         'p_akma': p['yield_pressure_bar'], 'p_pat': p['burst_pressure_bar'],
         'cidar': kas, 'sf': p['safety_factor'],
         **{ad + ek: y['acoustic_modes'][kip][al]
            for ad, kip in (('1T', 'first_tangential_mode'),
                            ('1L', 'first_longitudinal_mode'))
            for ek, al in (('', 'frequency_hz'),
                           ('_sil', 'equivalent_cylinder_frequency_hz'))},
         'sig': yap['case_analysis']['hoop_stress_mpa'],
         'kap_ger': kap['dished_head_thickness'], 'kap_t': kap['closure_thickness_mm'],
         'kap_m': kap['closure_mass_kg'], 'kap_sf': kap['earned_safety_factor'],
         'duz_t': kap['flat_head_thickness'],
         'duz_m': math.pi / 4 * dis ** 2 * kap['flat_head_thickness'] * 1e-9
         * kap['closure_mass_kg'] / kap['closure_volume_mm3'] * 1e9,
         'civ_t': civ['closure_thickness_mm'],
         'ek_sig': kap['closure_junction']['surface_mpa'],
         'ek_sinir': 3 * kap['closure_junction']['allowable_s_mpa'],
         'kuru': kut['dry_mass_kg'], 'birlesim': kut['inert_breakdown']['joint_kg'],
         'T_bog': bog['adiabatic_wall_temperature_k'],
         'T_pay': bog['thermal_margin_k'],
         'alan': uy['rigid_throat_assumption']['estimated_area_growth_percent'],
         'yogus': uy['delivered_isp_excludes_two_phase_loss']['condensed_percent'],
         'tut0': e['regime_boundary_hold'][0]['t_start_s'],
         'tut1': e['regime_boundary_hold'][0]['t_end_s'],
         'tut_p': e['regime_boundary_hold'][0]['pressure_bar'],
         'ger': tane['bore_strain_percent'], 'ger_kap': tane['strain_capability_percent'],
         'ger_sf': tane['strain_safety_factor']}
    for ad, k in (('a', y), ('b', hesap('/calculate_solid', chamber_pressure=50))):
        d.update({ad + '.isp': k['isp_sea_level'], ad + '.vak': k['isp_vacuum'],
                  ad + '.F': k['average_thrust'], ad + '.Fm': k['max_thrust'],
                  ad + '.t': k['burn_time'], ad + '.m': k['propellant_mass'],
                  ad + '.I': k['total_impulse']})
    d['It_artis'] = 100 * (d['b.I'] / d['a.I'] - 1)
    return d


def _dokulme(y):
    """Birikimin döküldüğü yerde sıcak yüz (K)."""
    return y['thermal_protection']['station_march']['carbon_deposit']['band'][
        'conservative']['peak_wall_hot_K']


def _sivi(hesap):
    y = hesap('/calculate_liquid')
    z = hesap('/calculate_liquid', mixture_ratio=2.1)
    bos = hesap('/calculate_liquid', closeout_thickness=None)
    m, s = y['thermal_protection']['station_march'], y['cooling_system']
    mz = z['thermal_protection']['station_march']
    par = y['component_sizing']['component_masses']
    ara, top = y['component_sizing']['mass_ranges'], y['component_sizing']['engine_total']
    kat = y['structural_analysis']['chamber_structure']
    c = list(y['cea_comparison']['rows'])
    # büyük motorların tek ayar katsayısı: aralığı ve motor sayısı hesabın
    # kendi kaydından (engine_mass_model.calibrated_total)
    from hrma.analysis.engine_mass_model import (calibrated_total,
                                                 item_factor_fit)
    ayar = calibrated_total(1.0, y['thrust_vacuum'])
    assert top['method'] == 'sum_of_items' and ayar['weight'] == 0.0, (
        'örnek artık ayarlı toplamla tartılıyor; kütle cümleleri değişmeli')
    dis, dis_bos = (k['structural_analysis']['chamber_structure']['wall_layers'][1]
                    for k in (y, bos))
    # Kılavuz kabuğu HRMA'nın seçtiğini, seçimi astarın yönettiğini söyler;
    # örnek ya da motor değişirse cümle de değişmeli.
    assert dis['thickness_mm'] == dis_bos['thickness_mm'], 'örneğin kabuğu girilmiş'
    assert dis['thickness_mm'] > math.ceil(
        2 * dis_bos['required_thickness_hoop_mm']) / 2, 'kabuğu astar yönetmiyor'
    # O/F 2,0 → 2,1 bölümü payın azaldığını ama erimenin aşılmadığını söyler;
    # soğutucu tarafı da SP-8087 ölçütünün altındadır.
    assert _dokulme(y) < _dokulme(z) < m['material_melting_K'], (
        'erime payı cümlesi değişmeli')
    assert m['peak_coolant_side_wall_temperature_K'] < m['coking_threshold_K']
    tar = y['performance_maps']['mixture_ratio_optimization']
    d = {'F': y['thrust'], 'pc': y['chamber_pressure'], 'of': y['mixture_ratio'],
         'isp': y['isp_sea_level'], 'vak': y['isp_vacuum'],
         'isp_oda': c[2]['hrma'], 'vak_oda': c[1]['hrma'], 'm': y['total_mass_flow'],
         'm_ox': y['oxidizer_flow'], 'm_f': y['fuel_flow'],
         'It': y['total_impulse'],
         'of_tepe': max(zip(tar['isp_vs_mr'], tar['mr_range']))[1],
         'pe': y['nozzle_angles']['exit_pressure_bar'],
         'pe_pa': y['nozzle_angles']['exit_pressure_bar'] / 1.01325,
         'q': s['peak_heat_flux'], 'T_gir': s['coolant_inlet_temperature'],
         'T_cik': s['coolant_exit_temperature'],
         'T_soguk': m['peak_coolant_side_wall_temperature_K'],
         'T_sicak': m['peak_wall_temperature_K'], 'T_izin': m['material_allowable_K'],
         'T_pay': m['material_allowable_K'] - m['peak_wall_temperature_K'],
         'T_dok': _dokulme(y), 'T_erime': m['material_melting_K'],
         'T_birikim': m['coking_warning_threshold_K'],
         'T_olcut': m['coking_threshold_K'], 'T_girilen': s['wall_temperature_limit_K'],
         'Q': s['total_heat_load'],
         'isp_2': z['isp_sea_level'], 'vak_2': z['isp_vacuum'],
         'T_sicak_2': mz['peak_wall_temperature_K'], 'T_dok_2': _dokulme(z),
         'dok_pay': m['material_melting_K'] - _dokulme(y),
         'dok_pay_2': m['material_melting_K'] - _dokulme(z),
         'isp_kazanc': 100 * (z['isp_sea_level'] / y['isp_sea_level'] - 1),
         'kuru': top['mass_kg'], 'kuru_a': top['low_kg'], 'kuru_u': top['high_kg'],
         'pompa': par['turbopump_assembly'], 'hat': par['feed_system'],
         'gimbal': par['gimbal_assembly'],
         'pompa_a': ara['turbopump_assembly']['low_kg'],
         'pompa_u': ara['turbopump_assembly']['high_kg'],
         'bagimti': item_factor_fit()['blend_from_n'] / 1e3,
         'bagimti_tam': item_factor_fit()['blend_to_n'] / 1e3,
         'bagimti_n': ayar['range_check']['count'],
         'bas': y['component_sizing']['head_end_drawn']['mass_kg'],
         'kabuk': dis['thickness_mm'], 'astar': kat['wall_layers'][0]['thickness_mm'],
         'astar_sf': kat['wall_layers'][0]['safety_factor'],
         'sf_hedef': kat['wall_layers'][0]['safety_factor_target'],
         # kabuğun yalnız kendi çember gerilmesi için gereken standart levha
         'kabuk_yeter': math.ceil(2 * dis_bos['required_thickness_hoop_mm']) / 2,
         'kisma': next(w['params']['onset_pct'] for w in y['input_warnings']
                       if w['code'].endswith('throttle_flow_separation')),
         'Lst': y['cooling_system']['l_star']}
    for i, ad in enumerate(('cs', 'v', 'sl', 'T', 'M', 'g')):
        d['c.%s' % ad], d['h.%s' % ad] = c[i]['cea'], c[i]['hrma']
        d['f.%s' % ad] = abs(c[i]['delta_pct'] or 0)
    for t, ad in (('oxidizer_tank', 'ox'), ('fuel_tank', 'ya')):
        k = y['propellant_tanks'][t]['slosh']
        d.update({'f_' + ad: k['f1_hz'], 'mc_' + ad: k['slosh_mass_kg'],
                  'ms_' + ad: k['liquid_mass_kg'], 'boy_' + ad: k['pendulum_length']})
    ret = hesap('/calculate_liquid', nozzle_expansion_ratio=61)
    vak = hesap('/calculate_liquid', nozzle_expansion_ratio=61,
                design_ambient_mode='vacuum')
    d.update({'eps_yapisik': float(re.search(
        r'at sea level is (\d+\.\d+)', ret['message']).group(1)),
        'v61': vak['isp_vacuum'],
        'v61_oda': vak['mass_flow_ledger']['main_chamber_isp_vacuum_s'],
        'pe61': vak['nozzle_angles']['exit_pressure_bar']})
    return d


def _moduller(hesap):
    """Yeni hesaplar bölümünün örnekleri: elektrikli pompa, kısma, ağ, tane."""
    from hrma.analysis import hybrid_grain_sizing as g, throttling as t
    from hrma.cfd3d import nozzle_mesh as nm, plume_mesh as pm
    from hrma.engines.electric_pump_cycle import (DRIVE_PARAMETER_SETS,
                                                  solve_electric_pump_cycle)
    y = hesap('/calculate_liquid')
    e = solve_electric_pump_cycle(
        float(y['chamber_pressure']), y['total_mass_flow'],
        y['oxidizer_flow'] / y['fuel_flow'], 'rp1', burn_time_s=100.0,
        drive='yu_2020')
    pompa, kume = e.shafts[0]['pumps'][0], DRIVE_PARAMETER_SETS['yu_2020']
    kume = kume if isinstance(kume, dict) else vars(kume)
    k = t.liquid_throttle(t.liquid_throttle_input(y), method='single_valve')
    kontur = nm.contour_from_response(y)
    ag = nm.nozzle_mesh(kontur)
    demet = pm.cluster_mesh(kontur, 6, lip_thickness=0.0025, periodic=True)
    d = {'e.m': pompa['mdot_kg_s'], 'e.dp': pompa['dp_bar'],
         'e.P': pompa['power_W'] / 1e3,
         'e.t': kume['battery_specific_energy_wh_kg'] * 3.6
         / kume['battery_specific_power_kw_kg'],
         'e.bat': e.battery['mass_kg'], 'e.top': e.feed_system_mass['total_kg'],
         'kis_m': 100 * k['minimum_flow_fraction'],
         'kis_F': 100 * k['minimum_thrust_fraction'],
         'ag.blok': len(ag['blocks']), 'ag.n': ag['meta']['quality']['cells'],
         'ag.aci': ag['meta']['quality']['min_angle_deg'],
         'demet.blok': len(demet['blocks']),
         'demet.n': demet['meta']['quality']['cells']}
    istek, yasa = g.requirement_from_motor(hesap('/calculate'), residual_web_m=0.0)
    for ad, sekil, par in (
            ('t1', 'single_circular', {}),
            ('t2', 'circular_ring', {'count': 4, 'center_port_ratio': 0,
                                     'fillet_radius_m': 0.002}),
            ('t3', 'wagon_wheel', {'count': 4, 'center_port_ratio': 0,
                                   'fillet_radius_m': 0.003})):
        b = g.size_grain(sekil, par, istek, yasa).block
        assert b['status'] == 'ok' and b['fuel_mass_residual_kg'] > -1e-12, ad
        for kisa, alan in (('D', 'outer_diameter_mm'), ('L', 'length_mm'),
                           ('m', 'fuel_mass_loaded_kg'),
                           ('kal', 'fuel_mass_residual_kg'),
                           ('of0', 'of_ratio_initial'), ('of1', 'of_ratio_final')):
            # tek portta kalan πR² − πR² artığıdır; eksi sıfır yazılmaz
            d[ad + '.' + kisa] = abs(b[alan])
    return d


def hesap_kur(govde=None):
    """``f(uç, **değişen)``: örneğin gövdesi, bellekli (fikstürden bağımsız;
    ``docs/user_guide/ornek_sayilari.py`` de bunu kullanır)."""
    from hrma.app import app
    app.config['TESTING'] = True
    c, bellek = app.test_client(), {}
    govde = govde or json.loads(GOVDE.read_text(encoding='utf-8'))
    gonder = {'/calculate': lambda g: c.post('/calculate', json=g),
              '/calculate_solid': lambda g: c.post('/calculate_solid', json=g),
              '/calculate_liquid': lambda g: c.post('/calculate_liquid', json=g)}

    def f(uc, **degisen):
        anahtar = (uc, json.dumps(degisen, sort_keys=True))
        if anahtar not in bellek:
            r = gonder[uc](dict(govde[uc], **degisen))
            y = r.get_json()
            assert r.status_code == 200 or degisen, y
            bellek[anahtar] = y
        return bellek[anahtar]
    return f


def motor_izi(hesap):
    """Analizlere giren motorun ölçüleri; analiz kaydı bununla bayatlar."""
    h = hesap('/calculate')['motor']
    k, s = hesap('/calculate_solid'), hesap('/calculate_liquid')
    return {
        'hibrit': [h['throat_diameter'], h['exit_diameter'], h['chamber_diameter'],
                   h['c_star'], h['burn_time'],
                   h['structural_analysis']['chamber_analysis'][
                       'wall_thickness_used_mm']],
        'kati': [k['throat_diameter'], k['exit_diameter'], k['c_star'],
                 k['burn_time'], k['case_bore']['case_inner_diameter_mm'],
                 k['safety_analysis']['pressure_safety'][
                     'evaluated_case_thickness_mm'],
                 # uçuş kaydı kütleyle değişir
                 k['design_summary']['masses']['dry_mass_kg']],
        'sivi': [s['throat_diameter'], s['exit_diameter_mm'], s['c_star'],
                 s['cooling_system']['coolant_exit_temperature']] + [
                     w['thickness_mm'] for w in s['structural_analysis'][
                         'chamber_structure']['wall_layers']]}


def analiz_degerleri(ekran):
    """Ekranda yazan metinlerden sayılar (Türkçe yazım)."""
    say = lambda t: float(re.search(r'\d+(?:,\d+)?', t.replace('.', '')).group(  # noqa: E731
        0).replace(',', '.'))
    d = {}
    for ad, e in ekran.items():
        tur, an = ad.split('.')
        if an == 'cfd':
            d[tur + '.cfd_mach'] = say(e['sayi'][0])
            d[tur + '.cfd_debi'] = say(e['sayi'][2])
            d[tur + '.cfd_oran'] = say(re.search(
                r'eşiğinin (\S+) katı', e['hukum']).group(1))
        elif an == 'yapisal':
            assert re.search(r'\d', e['sayi'][0]), (
                '%s: ekran katsayı vermedi (%s); kılavuz cümlesi yazılamaz' % (
                    ad, e['hukum']))
            d[tur + '.fea_sf'] = say(e['sayi'][0])
        elif an == 'tarama':
            d[tur + '.tar_isp'] = say(e['sayi'][0])
            d[tur + '.tar_of'] = say(e['alt'][0])
        elif an == 'ucus':
            # kılavuz bu örneğe "Kararlı" der; hüküm değişirse cümle değişmeli
            assert e['hukum'].startswith('Kararlı, tepe'), e['hukum']
            d[tur + '.tepe'] = say(e['hukum'])
            d[tur + '.marj0'], d[tur + '.marj1'] = (
                float(x.replace(',', '.')) for x in re.search(
                    r'dolu (\S+), boş (\S+) kalibre', ' '.join(e['alt'])).groups())
            d[tur + '.mach'] = say(e['mach'])
        else:
            d[tur + '.isil_T'] = say(e['sayi'][0])
    return d


def analiz():
    return json.loads(ANALIZ.read_text(encoding='utf-8'))


def degerler(hesap):
    """``{'h.isp': 209,7…, 'k.…', 's.…', 'a.…'}``; hepsi hesap yanıtından."""
    d = {}
    for on, f in (('h', _hibrit), ('k', _kati), ('s', _sivi), ('x', _moduller)):
        d.update({on + '.' + a: v for a, v in f(hesap).items()})
    if ANALIZ.exists():
        d.update({'a.' + a: v for a, v in analiz()['degerler'].items()})
    return d


# ---------------------------------------------------------------- cümleler

#: (bölüm, Türkçe kalıp, İngilizce kalıp)
SATIR = (
    # --- örnek proje tablosu
    ('sec:kurulum', r"& Isp <h.isp:1>~s (tasarım noktası); teslim $I_t$ <h.It:0>~N·s",
     r"& Isp <h.isp:1>~s (design point); delivered $I_t$ <h.It:0>~N·s"),
    ('sec:kurulum', r"& Isp <k.a.isp:1>~s (deniz seviyesi); tepe itki <k.a.Fm:0>~N; $I_t$ <k.a.I:0>~N·s",
     r"& Isp <k.a.isp:1>~s (sea level); peak thrust <k.a.Fm:0>~N; $I_t$ <k.a.I:0>~N·s"),
    ('sec:kurulum', r"<s.astar:1>~mm CuCrZr astar ve HRMA'nın seçtiği <s.kabuk:1>~mm dış kabuk",
     r"<s.astar:1>~mm CuCrZr liner and a <s.kabuk:1>~mm closeout shell chosen by HRMA"),
    ('sec:kurulum', r"& Motor Isp <s.isp:1>~s (deniz seviyesi), <s.vak:1>~s (vakum); $I_t$ <s.It:0>~N·s",
     r"& Engine Isp <s.isp:1>~s (sea level), <s.vak:1>~s (vacuum); $I_t$ <s.It:0>~N·s"),
    # --- ilk 15 dakika
    ('sec:ilk15', r"\ui{Özgül itki} <h.isp:1>~s, \ui{Toplam impuls} <h.It_k:1>~kN·s, \ui{Toplam debi} <h.m:3>~kg/s, \ui{Boğaz} Ø<h.dt:2>~mm, \ui{Sıvı besleme süresi} <h.sivi:2>~s",
     r"\ui{Specific impulse} <h.isp:1>~s, \ui{Total impulse} <h.It_k:1>~kN·s, \ui{Total mass flow} <h.m:3>~kg/s, \ui{Throat} Ø<h.dt:2>~mm, \ui{Liquid feed time} <h.sivi:2>~s"),
    ('sec:ilk15', r"\ui{toplam <h.sure:2> s}), \ui{İtici kütlesi} <h.itici:2>~kg",
     r"\ui{total <h.sure:2> s}), \ui{Propellant} <h.itici:2>~kg"),
    ('sec:ilk15', r"= <h.F:0>/(<h.isp:1m> \times 9{,}80665) = <h.m:3m>$~kg/s",
     r"= <h.F:0>/(<h.isp:1m> \times 9{.}80665) = <h.m:3m>$~kg/s"),
    ('sec:ilk15', r"itki <h.F:0>~N'dan <h.F_son:0>~N'a iner",
     r"thrust drops from <h.F:0>~N to <h.F_son:0>~N"),
    ('sec:ilk15', r"Özgül itki <h.isp:1'den> <h.isp_7:1>~s'ye çıkar ve boğaz cidarı grafitin izin verilen <h.T_izin:0>~K",
     r"Specific impulse rises from <h.isp:1> to <h.isp_7:1>~s and the throat wall exceeds the <h.T_izin:0>~K"),
    # --- hibrit uygulaması
    ('sec:uyg-hibrit', r"Alanlar boşken yakıtın katalog çifti kullanılır ($a = <h.kat_a:3m>\times10^{-4}$, $n = <h.kat_n:3m>$)",
     r"the catalogue pair of the fuel is used ($a = <h.kat_a:3m>\times10^{-4}$, $n = <h.kat_n:3m>$)"),
    ('sec:uyg-hibrit', r"tank basıncı doyma basıncıdır (<h.p_tank:1>~bar)",
     r"the tank pressure is the saturation pressure (<h.p_tank:1>~bar)"),
    ('sec:uyg-hibrit', r"\subsection{Başarım: özgül itki neden <h.isp:1>~s}",
     r"\subsection{Performance: why the specific impulse is <h.isp:1>~s}"),
    ('sec:uyg-hibrit', r"gerçekleşen $c^*$ <h.cs:1>~m/s, kuramsal $c^*$ <h.cs_kur:1>~m/s, $c^*$ verimi \%<h.eta:1>, itki katsayısı <h.cf:3>",
     r"delivered $c^*$ <h.cs:1>~m/s, theoretical $c^*$ <h.cs_kur:1>~m/s, $c^*$ efficiency <h.eta:1>\%, thrust coefficient <h.cf:3>"),
    ('sec:uyg-hibrit', r"= \frac{<h.cs:1m> \times <h.cf:4m>}{9{,}80665} = <h.isp:1m>~\text{s}",
     r"= \frac{<h.cs:1m> \times <h.cf:4m>}{9{.}80665} = <h.isp:1m>~\text{s}"),
    ('sec:uyg-hibrit', r"HRMA \%<h.eta:0> kullanır: ölçüm penceresi geçerli <h.eta_n:0> ölçülmüş",
     r"HRMA uses <h.eta:0>\%: the median of <h.eta_n:0> measured"),
    ('sec:uyg-hibrit', r"genişleme oranı $\varepsilon = <h.eps:2m>$ ile",
     r"expansion ratio $\varepsilon = <h.eps:2m>$ and"),
    ('sec:uyg-hibrit', r"çıkış basıncı <h.pe:3>~bar, çıkış Mach sayısı <h.Me:2>",
     r"exit pressure <h.pe:3>~bar, exit Mach number <h.Me:2>"),
    ('sec:uyg-hibrit', r"Boğaz / çıkış çapı & <h.dt:1> / <h.de:1>~mm &",
     r"Throat / exit diameter & <h.dt:1> / <h.de:1>~mm &"),
    ('sec:uyg-hibrit', r"Yakıt bloğu & <h.L:1>~mm, Ø<h.D:1>~mm &",
     r"Fuel grain & <h.L:1>~mm, Ø<h.D:1>~mm &"),
    ('sec:uyg-hibrit', r"Port, ateşlemede / sonda & <h.port0:1> / <h.port1:1>~mm & \ui{Yakıt bloğu}. Port gövdeye <h.port_bosluk:1>~mm kala",
     r"Port, at ignition / at burnout & <h.port0:1> / <h.port1:1>~mm & \ui{Fuel grain}. The oxidizer runs out when the port is <h.port_bosluk:1>~mm from"),
    ('sec:uyg-hibrit', r"Oksitleyici akısı & <h.Gox:0> → <h.Gox_son:0>~kg/m",
     r"Oxidizer flux & <h.Gox:0> → <h.Gox_son:0>~kg/m"),
    ('sec:uyg-hibrit', r"akı yanma sonunda <h.Gox_bosalma:0'e> iner",
     r"the flux falls to <h.Gox_bosalma:0> at burnout"),
    ('sec:uyg-hibrit', r"Gerileme hızı & <h.r:2>, ortalama <h.r_ort:2>~mm/s",
     r"Regression rate & <h.r:2>, mean <h.r_ort:2>~mm/s"),
    ('sec:uyg-hibrit', r"L* & <h.Lst:2>~m istenen, <h.Lst_ger:2>~m gerçekleşen",
     r"L* & <h.Lst:2>~m requested, <h.Lst_ger:2>~m achieved"),
    ('sec:uyg-hibrit', r"Debiler & <h.m_ox:3> ve <h.m_f:3>, toplam <h.m:3>~kg/s",
     r"Mass flows & <h.m_ox:3> and <h.m_f:3>, total <h.m:3>~kg/s"),
    ('sec:uyg-hibrit', r"Yüklenen itici & <h.itici:2>~kg & Oksitleyici <h.ox:2>~kg (sıvı ve buhar), yakıt <h.yakit:2>~kg",
     r"Loaded propellant & <h.itici:2>~kg & Oxidizer <h.ox:2>~kg (liquid and vapour), fuel <h.yakit:2>~kg"),
    ('sec:uyg-hibrit', r"Enjektör & <h.n_delik:0> delik, Ø<h.d_delik:2>~mm & \ui{Enjektör}. Basınç düşümü <h.dp:1>~bar, püskürtme hızı <h.v:1>~m/s, boşaltma katsayısı <h.cd:2>",
     r"Injector & <h.n_delik:0> holes, Ø<h.d_delik:2>~mm & \ui{Injector}. Pressure drop <h.dp:1>~bar, injection velocity <h.v:1>~m/s, discharge coefficient <h.cd:2>"),
    ('sec:uyg-hibrit', r"Teslim impuls, süre & <h.It:0>~N·s, <h.sure:2>~s &",
     r"Delivered impulse, time & <h.It:0>~N·s, <h.sure:2>~s &"),
    ('sec:uyg-hibrit', r"\ui{İtki yanma boyunca <h.F:0> → <h.F_son:0> N (−\%<h.F_dusus:0>)}. Teslim edilen değerler aynı çözümdendir: <h.It:0>~N·s, <h.sure:2>~s, yanma boyunca ortalama özgül itki <h.isp_ort:1>~s. İstenen impuls <h.It_istenen:0>~N·s idi",
     r"\ui{Thrust over the burn: <h.F:0> → <h.F_son:0> N (−<h.F_dusus:0>\%)}. The delivered values come from the same solution: <h.It:0>~N·s, <h.sure:2>~s, mean specific impulse over the burn <h.isp_ort:1>~s. The requested impulse was <h.It_istenen:0>~N·s"),
    ('sec:uyg-hibrit', r"Tankta <h.ox_kalan:2>~kg oksitleyici kalır",
     r"<h.ox_kalan:2>~kg of oxidizer remains in the tank"),
    ('sec:uyg-hibrit', r"Sıvı düzeyi <h.duzey:0>~mm'ye indiğinde (tankta <h.sivi_kalan:2>~kg sıvı varken)",
     r"the liquid level has fallen to <h.duzey:0>~mm (with <h.sivi_kalan:2>~kg of liquid"),
    ('sec:uyg-hibrit', r"bu ana kadar geçen <h.sivi:2>~s, \ui{Gaz kuyruğu} kalan <h.kuyruk:2>~s'dir",
     r"is the <h.sivi:2>~s up to that instant and the \ui{Gas tail} the remaining <h.kuyruk:2>~s"),
    ('sec:uyg-hibrit', r"\ui{O/F kayması} bölümü <h.of:2'den> <h.of_son:2'e> inişi ve sonucunu gösterir: ortalama özgül itki tasarım noktasına göre \%<h.isp_fark:1> düşüktür",
     r"\ui{O/F shift} section shows the fall from <h.of:2> to <h.of_son:2> and its result: the mean specific impulse is <h.isp_fark:1>\% below"),
    ('sec:uyg-hibrit', r"oksitleyici debisi <h.m_ox:3'den> <h.m_ox_son:3>~kg/s'ye inerken",
     r"the oxidizer flow falls from <h.m_ox:3> to <h.m_ox_son:3>~kg/s"),
    ('sec:uyg-hibrit', r"astarsız cidar <h.t_ast:1>~s sonra <h.T_ast_sinir:0>~K kullanım sınırını aşar, yanma sonunda <h.T_ast_son:0>~K'e ulaşır; gövdenin erime noktası <h.T_erime:0>~K'dir. HRMA iki oda için <h.astar:2>~mm silika-fenolik astar boyutlandırır: <h.astar_ger:2>~mm gerileme payı (<h.astar_ham:2>~mm gerilemenin <h.astar_kat:1> katı) ve <h.astar_ilet:2>~mm iletim payı",
     r"a bare wall passes its <h.T_ast_sinir:0>~K service limit after <h.t_ast:1>~s and reaches <h.T_ast_son:0>~K at burnout; the melting point of the case is <h.T_erime:0>~K. HRMA sizes a silica-phenolic liner of <h.astar:2>~mm for the two chambers: <h.astar_ger:2>~mm recession allowance (<h.astar_kat:1> times the <h.astar_ham:2>~mm recession) and <h.astar_ilet:2>~mm conduction allowance"),
    ('sec:uyg-hibrit', r"çember gerilmesi <h.sig:1>~MPa, izin verilen <h.sig_izin:1>~MPa, emniyet katsayısı <h.sf:2> (hedef <h.sf_hedef:2>)",
     r"hoop stress <h.sig:1>~MPa, allowable <h.sig_izin:1>~MPa, safety factor <h.sf:2> (target <h.sf_hedef:2>)"),
    ('sec:uyg-hibrit', r"için <h.cidar:2>~mm'lik cidarı HRMA kendisi seçmiştir",
     r"so HRMA selected the <h.cidar:2>~mm wall itself"),
    ('sec:uyg-hibrit', r"yarıçap <h.ri:2>~mm, cidar <h.cidar:2>~mm'dir",
     r"inner radius is <h.ri:2>~mm and the wall <h.cidar:2>~mm"),
    ('sec:uyg-hibrit', r"= <h.p_tas:1m> \times \frac{<h.ri:2m>}{<h.cidar:2m>} = <h.sig:1m>~\text{MPa}",
     r"= <h.p_tas:1m> \times \frac{<h.ri:2m>}{<h.cidar:2m>} = <h.sig:1m>~\text{MPa}"),
    ('sec:uyg-hibrit', r"Düşüm oda basıncının <h.dp_pc:2> katıdır",
     r"The drop is <h.dp_pc:2> times the chamber pressure"),
    ('sec:uyg-hibrit', r"Astarsız cidar kararlı rejimde <h.T_bog:0>~K'e gider; <h.astar:2>~mm astar gerekir",
     r"The bare wall reaches <h.T_bog:0>~K in steady state; a liner of <h.astar:2>~mm is needed"),
    ('sec:uyg-hibrit', r"Delik boyunun çapına oranı (<h.ld_delik:1>) 3--5 bandının",
     r"Hole length-to-diameter ratio (<h.ld_delik:1>) outside the 3--5 band"),
    ('sec:uyg-hibrit', r"Hız, basınç düşümünden çıkar: <h.v:1>~m/s. İstenen 30,0~m/s için <h.dp_hedef:2>~bar",
     r"The velocity follows from the pressure drop: <h.v:1>~m/s. The requested 30.0~m/s needs a drop of <h.dp_hedef:2>~bar"),
    ('sec:uyg-hibrit', r"Örnekte blok <h.L:1>~mm boyunda ve <h.D:1>~mm çapındadır (L/D <h.LD:2>)",
     r"In the example the grain is <h.L:1>~mm long and <h.D:1>~mm in diameter (L/D <h.LD:2>)"),
) + tuple(
    ('sec:uyg-hibrit', tr + ' & <h.k%d.L:1> & <h.k%d.D:1> & <h.k%d.LD:2> & <h.k%d.m:2> & <h.k%d.isp:1> &' % ((i,) * 5),
     en + ' & <h.k%d.L:1> & <h.k%d.D:1> & <h.k%d.LD:2> & <h.k%d.m:2> & <h.k%d.isp:1> &' % ((i,) * 5))
    for i, (tr, en) in enumerate((
        ('Örnek (akı 250)', 'Example (flux 250)'), ('Akı 350', 'Flux 350'),
        ('Gerileme alanları boş (katalog çifti)',
         'Regression fields blank (catalogue pair)'),
        ('Katalog çifti, akı 350', 'Catalogue pair, flux 350'),
        ('Katalog çifti, akı 350, 2 port', 'Catalogue pair, flux 350, 2 ports')))
) + (
    ('sec:uyg-hibrit', r"yavaş geriler; blok \%<h.k_uzama:0> uzar ve",
     r"grain becomes <h.k_uzama:0>\,\% longer and"),
    ('sec:uyg-hibrit', r"satırdan satıra en çok <h.k_isp:1>~s değişir",
     r"changes by at most <h.k_isp:1>~s from row to row"),
    ('sec:uyg-hibrit', r"(silindir ve başlıklar, örnekte <h.tank_kabuk:2>~kg)",
     r"(cylinder and heads, <h.tank_kabuk:2>~kg in the example)"),
    ('sec:uyg-hibrit', r"Özgül itki (tasarım noktası) & <h.isp:1>~s & <h.isp_7:1>~s",
     r"Specific impulse (design point) & <h.isp:1>~s & <h.isp_7:1>~s"),
    ('sec:uyg-hibrit', r"Toplam debi & <h.m:3>~kg/s & <h.m_7:3>~kg/s",
     r"Total mass flow & <h.m:3>~kg/s & <h.m_7:3>~kg/s"),
    ('sec:uyg-hibrit', r"Kuramsal / gerçekleşen $c^*$ & <h.cs_kur:0> / <h.cs:0>~m/s & <h.cs_kur_7:0> / <h.cs_7:0>~m/s",
     r"Theoretical / delivered $c^*$ & <h.cs_kur:0> / <h.cs:0>~m/s & <h.cs_kur_7:0> / <h.cs_7:0>~m/s"),
    ('sec:uyg-hibrit', r"Yakıt bloğu boyu & <h.L:1>~mm & <h.L_7:1>~mm",
     r"Fuel grain length & <h.L:1>~mm & <h.L_7:1>~mm"),
    ('sec:uyg-hibrit', r"Boğaz cidarı (izin verilen <h.T_izin:0>~K) & <h.T_bog:0>~K & <h.T_bog_7:0>~K",
     r"Throat wall (<h.T_izin:0>~K allowed) & <h.T_bog:0>~K & <h.T_bog_7:0>~K"),
    ('sec:uyg-hibrit', r"en iyi ideal özgül itkinin karışım oranı <h.of_eniyi:2'dir>",
     r"the ideal specific impulse peaks at a mixture ratio of <h.of_eniyi:2>"),
    ('sec:uyg-hibrit', r"boğaz cidarı grafitin izin verilen <h.T_izin:0>~K sınırını aşar. Başarımdaki",
     r"the throat wall exceeds the <h.T_izin:0>~K allowed for graphite. The small"),
    ('sec:uyg-hibrit', r"eşiğinin <a.hibrit.cfd_oran:2> katı, çıkışta Mach <a.hibrit.cfd_mach:2>}",
     r"pressure <a.hibrit.cfd_oran:2>× the separation limit, exit Mach <a.hibrit.cfd_mach:2>}"),
    ('sec:uyg-hibrit', r"Bir boyutlu bağıntı çıkışta <h.Me:2> verir",
     r"The one-dimensional relation gives <h.Me:2> at the exit"),
    # --- katı uygulaması
    ('sec:uyg-kati', r"0,80~s'de yanan kalınlık <k.yanan:1>~mm (toplam <k.web:1>~mm), oda basıncı <k.P08:1>~bar, itki <k.F08:0>~N, yanma alanı <k.Ab08:1>~cm\textsuperscript{2} ve Kn <k.Kn08:1'dir>",
     r"At 0.80~s the burnt web is <k.yanan:1>~mm (<k.web:1>~mm in total), the chamber pressure <k.P08:1>~bar, the thrust <k.F08:0>~N, the burning area <k.Ab08:1>~cm\textsuperscript{2} and Kn <k.Kn08:1>"),
    ('sec:uyg-kati', r"ortalama itkiyi (<k.a.F:0>~N, tepe <k.a.Fm:0>~N), özgül itkiyi (<k.a.isp:1>~s, vakum <k.a.vak:1>~s), toplam impulsu (<k.a.I:0>~N·s), yanma süresini (<k.a.t:2>~s), tepe basıncı (<k.P_tepe:1>~bar), boğazı (Ø<k.dt:2>~mm) ve barut kütlesini (<k.a.m:2>~kg)",
     r"average thrust (<k.a.F:0>~N, peak <k.a.Fm:0>~N), specific impulse (<k.a.isp:1>~s, vacuum <k.a.vak:1>~s), total impulse (<k.a.I:0>~N·s), burn time (<k.a.t:2>~s), peak pressure (<k.P_tepe:1>~bar), throat (Ø<k.dt:2>~mm) and propellant mass (<k.a.m:2>~kg)"),
    ('sec:uyg-kati', r"oda sıcaklığı <k.T:0>~K, mol kütlesi <k.M:2>~g/mol, $\gamma$ <k.g:4>, $c^*$ <k.cs_cea:1>~m/s. \%95 yanma verimiyle gerçekleşen $c^*$ <k.cs:1>~m/s'dir",
     r"chamber temperature <k.T:0>~K, molar mass <k.M:2>~g/mol, $\gamma$ <k.g:4>, $c^*$ <k.cs_cea:1>~m/s. With 95\% combustion efficiency the delivered $c^*$ is <k.cs:1>~m/s"),
    ('sec:uyg-kati', r"0,80~s'de $K_n$ <k.Kn08:1>, $r$ <k.r08:2>~mm/s ve $c^*$ <k.cs:1>~m/s ile $P_c$ <k.P08:1>~bar olur. Kn yanma boyunca <k.Kn0:0'den> tepeye çıkar ve <k.Kn1:0'e> iner",
     r"At 0.80~s, $K_n$ <k.Kn08:1>, $r$ <k.r08:2>~mm/s and $c^*$ <k.cs:1>~m/s give $P_c$ <k.P08:1>~bar. During the burn Kn climbs from <k.Kn0:0> to its peak and falls to <k.Kn1:0>"),
    ('sec:uyg-kati', r"çalışma basıncı <k.p_cal:1>, deneme <k.p_den:1>, gereken patlama <k.p_ger:1>, tasarım <k.p_tas:1>, akma <k.p_akma:1> ve öngörülen patlama <k.p_pat:1>~bar. Cidar <k.cidar:2>~mm, çember gerilmesi <k.sig:1>~MPa, çalışma basıncında akmaya göre emniyet <k.sf:2'dir>",
     r"operating pressure <k.p_cal:1>, proof <k.p_den:1>, required burst <k.p_ger:1>, design <k.p_tas:1>, yield <k.p_akma:1> and predicted burst <k.p_pat:1>~bar. The wall is <k.cidar:2>~mm, the hoop stress <k.sig:1>~MPa and the safety factor on yield at the operating pressure <k.sf:2>"),
    ('sec:uyg-kati', r"basınç <k.kap_ger:2>~mm ister, kapak <k.kap_t:1>~mm'lik imalat asgarisiyle çizilir; <k.kap_m:3>~kg, akmaya göre emniyet <k.kap_sf:2>. Düz kapak <k.duz_t:2>~mm ve <k.duz_m:3>~kg'dır",
     r"the pressure needs <k.kap_ger:2>~mm, the closure is drawn at the <k.kap_t:1>~mm manufacturing minimum; <k.kap_m:3>~kg, safety factor on yield <k.kap_sf:2>. The flat closure is <k.duz_t:2>~mm and <k.duz_m:3>~kg"),
    ('sec:uyg-kati', r"(16 adet M8 ile <k.civ_t:1>~mm)", r"(<k.civ_t:1>~mm with 16 M8 bolts)"),
    ('sec:uyg-kati', r"gerilme <k.ek_sig:0>~MPa'dır", r"meets the case is <k.ek_sig:0>~MPa"),
    ('sec:uyg-kati', r"üç katıdır (<k.ek_sinir:0>~MPa)", r"three times the allowable stress (<k.ek_sinir:0>~MPa)"),
    ('sec:uyg-kati', r"Örnekte <k.kuru:2>~kg'dır; bunun <k.birlesim:2>~kg'ı",
     r"In the example it is <k.kuru:2>~kg, of which <k.birlesim:2>~kg"),
    ('sec:uyg-kati', r"en kötü durumda <k.T_bog:0>~K'e çıktığını, grafitin izin verilen 3300~K sınırının <k.T_pay:0>~K altında",
     r"the throat wall rises to <k.T_bog:0>~K in the worst case and stays <k.T_pay:0>~K below the 3300~K limit"),
    ('sec:uyg-kati', r"Alan yaklaşık \%<k.alan:1> büyürdü", r"The area would grow by about <k.alan:1>\%"),
    ('sec:uyg-kati', r"Egzozun yaklaşık \%<k.yogus:0>'ü yoğuşmuş", r"About <k.yogus:0>\% of the exhaust"),
    ('sec:uyg-kati', r"Basınç, <k.tut0:2>--<k.tut1:2>~s arasında <k.tut_p:1>~bar'daki",
     r"Between <k.tut0:2>--<k.tut1:2>~s the pressure is held at the <k.tut_p:1>~bar"),
    ('sec:uyg-kati', r"Özgül itki, deniz seviyesi / vakum & <k.a.isp:1> / <k.a.vak:1>~s & <k.b.isp:1> / <k.b.vak:1>~s",
     r"Specific impulse, sea level / vacuum & <k.a.isp:1> / <k.a.vak:1>~s & <k.b.isp:1> / <k.b.vak:1>~s"),
    ('sec:uyg-kati', r"Ortalama / tepe itki & <k.a.F:0> / <k.a.Fm:0>~N & <k.b.F:0> / <k.b.Fm:0>~N",
     r"Average / peak thrust & <k.a.F:0> / <k.a.Fm:0>~N & <k.b.F:0> / <k.b.Fm:0>~N"),
    ('sec:uyg-kati', r"Yanma süresi & <k.a.t:2>~s & <k.b.t:2>~s", r"Burn time & <k.a.t:2>~s & <k.b.t:2>~s"),
    ('sec:uyg-kati', r"Barut kütlesi & <k.a.m:2>~kg & <k.b.m:2>~kg", r"Propellant mass & <k.a.m:2>~kg & <k.b.m:2>~kg"),
    ('sec:uyg-kati', r"Toplam impuls & <k.a.I:0>~N·s & <k.b.I:0>~N·s", r"Total impulse & <k.a.I:0>~N·s & <k.b.I:0>~N·s"),
    ('sec:uyg-kati', r"aynı oranda (\%<k.It_artis:1>) artar", r"as specific impulse (<k.It_artis:1>\%)"),
    ('sec:uyg-kati', r"delik gerinimini \%<k.ger:3>, gerinim kapasitesini \%<k.ger_kap:1> ve gerinim emniyetini <k.ger_sf:2>",
     r"a bore strain of <k.ger:3>\%, a strain capability of <k.ger_kap:1>\% and a strain safety factor of <k.ger_sf:2>"),
    # --- sıvı uygulaması
    ('sec:uyg-sivi', r"CuCrZr, <s.astar:1>~mm astar & İki katmanlı; dış kabuğun kalınlığı boş, HRMA <s.kabuk:1>~mm seçer; astarın basınca karşı emniyeti <s.astar_sf:2>. <s.kabuk_yeter:1>~mm kabuğa yeterdi ama astarı <s.sf_hedef:1> hedefinin",
     r"CuCrZr, <s.astar:1>~mm liner & Two layers; the closeout thickness is blank and HRMA picks <s.kabuk:1>~mm; liner pressure safety factor <s.astar_sf:2>. <s.kabuk_yeter:1>~mm would hold the shell itself but leave the liner below the target of <s.sf_hedef:1>"),
    ('sec:uyg-sivi', r"kuru motoru <s.kuru:1>~kg verir; tahmin aralığı <s.kuru_a:1>--<s.kuru_u:1>~kg'dır",
     r"gives a dry engine of <s.kuru:1>~kg, with an estimated range of <s.kuru_a:1>--<s.kuru_u:1>~kg"),
    ('sec:uyg-sivi', r"Turbopompa (<s.pompa:1>~kg, aralığı <s.pompa_a:1>--<s.pompa_u:1>~kg), hatlar ve vanalar (<s.hat:1>~kg) ve gimbal (<s.gimbal:1>~kg)",
     r"turbopump (<s.pompa:1>~kg, range <s.pompa_a:1>--<s.pompa_u:1>~kg), the lines and valves (<s.hat:1>~kg) and the gimbal (<s.gimbal:1>~kg)"),
    ('sec:uyg-sivi', r"Vakum itkisi <s.bagimti:1>~kN'un üstündeki motorlarda kalemlerin toplamı, yayımlanmış <s.bagimti_n:0> motorla",
     r"For engines above <s.bagimti:1>~kN of vacuum thrust the sum of the items is multiplied by one factor fitted to <s.bagimti_n:0> published engines"),
    ('sec:uyg-sivi', r"katsayı <s.bagimti_tam:1>~kN'da tam uygulanır", r"applied in full at <s.bagimti_tam:1>~kN"),
    ('sec:uyg-sivi', r"baş taraf ve birleşimler (<s.bas:1>~kg)", r"head end and joints drawn in CAD (<s.bas:1>~kg)"),
    ('sec:uyg-sivi', r"özgül itkisini verir: deniz seviyesinde <s.isp:1>~s, vakumda <s.vak:1>~s",
     r"specific impulse of the engine: <s.isp:1>~s at sea level, <s.vak:1>~s in vacuum"),
    ('sec:uyg-sivi', r"yalnız ana odayı ele alır: deniz seviyesinde <s.isp_oda:1>~s, vakumda <s.vak_oda:1>~s",
     r"covers the main chamber only: <s.isp_oda:1>~s at sea level, <s.vak_oda:1>~s in vacuum"),
    ('sec:uyg-sivi', r"Toplam debi <s.m:2>~kg/s'dir (LOX <s.m_ox:2>, RP-1 <s.m_f:2>~kg/s)",
     r"Total mass flow is <s.m:2>~kg/s (LOX <s.m_ox:2>, RP-1 <s.m_f:2>~kg/s)"),
    ('sec:uyg-sivi', r"$25000/(<s.isp:1m> \times 9{,}80665) = <s.m:2m>$",
     r"$25000/(<s.isp:1m> \times 9{.}80665) = <s.m:2m>$"),
    ('sec:uyg-sivi', r"vakum özgül itkisinin O/F <s.of_tepe:1> dolayında", r"specific impulse peaks near O/F <s.of_tepe:1>"),
    ('sec:uyg-sivi', r"çıkış basıncı ortam basıncının <s.pe_pa:2> katıdır", r"the exit pressure is <s.pe_pa:2> times the ambient"),
    ('sec:uyg-sivi', r"sonra açılır; özgül itki <s.vak:1>~s'ye yaklaşır", r"then opens; the specific impulse approaches <s.vak:1>~s"),
    ('sec:uyg-sivi', r"Akı boğazda <s.q:0>~kW/m\textsuperscript{2} ile tepe", r"The flux peaks at the throat at <s.q:0>~kW/m"),
    ('sec:uyg-sivi', r"soğutucu girişi <s.T_gir:0>~K, çıkışı <s.T_cik:1>~K, cidarın soğutucu tarafı <s.T_soguk:1>~K, astarın sıcak yüzü <s.T_sicak:1>~K, izin verilen <s.T_izin:0>~K (malzemenin sınırı; girilen sınır <s.T_girilen:0>~K). Toplam ısı yükü <s.Q:1>~kW",
     r"coolant inlet <s.T_gir:0>~K, outlet <s.T_cik:1>~K, coolant side of the wall <s.T_soguk:1>~K, hot face of the liner <s.T_sicak:1>~K, allowed <s.T_izin:0>~K (the material limit; the limit entered is <s.T_girilen:0>~K). The total heat load is <s.Q:1>~kW"),
    ('sec:uyg-sivi', r"Sıcak yüz, birikimle & <s.T_sicak:0>~K & İzin verilen <s.T_izin:0>~K'in <s.T_pay:0>~K altında",
     r"Hot face, with deposit & <s.T_sicak:0>~K & <s.T_pay:0>~K below the allowed <s.T_izin:0>~K"),
    ('sec:uyg-sivi', r"Birikimin döküldüğü yerde sıcak yüz & <s.T_dok:0>~K & CuCrZr erime sıcaklığı <s.T_erime:0>~K'in <s.dok_pay:0>~K altında",
     r"Hot face where the deposit has spalled & <s.T_dok:0>~K & <s.dok_pay:0>~K below the <s.T_erime:0>~K melting temperature of CuCrZr"),
    ('sec:uyg-sivi', r"Soğutucu tarafı cidar (RP-1 yüzü) & <s.T_soguk:0>~K & Birikim uyarı düzeyi <s.T_birikim:0>~K; NASA SP-8087 tasarım ölçütü <s.T_olcut:0>~K",
     r"Coolant side of the wall (RP-1 face) & <s.T_soguk:0>~K & Deposit warning level <s.T_birikim:0>~K; NASA SP-8087 design criterion <s.T_olcut:0>~K"),
    ('sec:uyg-sivi', r"<s.T_olcut:0>~K'in altında kalmak", r"Staying below <s.T_olcut:0>~K"),
    ('sec:uyg-sivi', r"$c^*$ & <s.c.cs:0>~m/s & <s.h.cs:0>~m/s & $-$\%<s.f.cs:1> &", r"$c^*$ & <s.c.cs:0>~m/s & <s.h.cs:0>~m/s & $-$<s.f.cs:1>\% &"),
    ('sec:uyg-sivi', r"Özgül itki, vakum & <s.c.v:1>~s & <s.h.v:1>~s & $-$\%<s.f.v:1> &", r"Specific impulse, vacuum & <s.c.v:1>~s & <s.h.v:1>~s & $-$<s.f.v:1>\% &"),
    ('sec:uyg-sivi', r"Özgül itki, deniz seviyesi & <s.c.sl:1>~s & <s.h.sl:1>~s & $-$\%<s.f.sl:1> &", r"Specific impulse, sea level & <s.c.sl:1>~s & <s.h.sl:1>~s & $-$<s.f.sl:1>\% &"),
    ('sec:uyg-sivi', r"Oda sıcaklığı & <s.c.T:1>~K & <s.h.T:1>~K &", r"Chamber temperature & <s.c.T:1>~K & <s.h.T:1>~K &"),
    ('sec:uyg-sivi', r"Ortalama mol kütlesi & <s.c.M:3> & <s.h.M:3> &", r"Mean molar mass & <s.c.M:3> & <s.h.M:3> &"),
    ('sec:uyg-sivi', r"$\gamma$ & <s.c.g:4> & <s.h.g:4> & +\%<s.f.g:1> &", r"$\gamma$ & <s.c.g:4> & <s.h.g:4> & +<s.f.g:1>\% &"),
    ('sec:uyg-sivi', r"deniz seviyesinde <s.isp:1'den> <s.isp_2:1>~s'ye, vakumda <s.vak:1'den> <s.vak_2:1>~s'ye çıkar. Astarın sıcak yüzü <s.T_sicak:0>~K yerine <s.T_sicak_2:0>~K olur",
     r"rises from <s.isp:1> to <s.isp_2:1>~s at sea level and from <s.vak:1> to <s.vak_2:1>~s in vacuum. The hot face of the liner rises from <s.T_sicak:0>~K to <s.T_sicak_2:0>~K"),
    ('sec:uyg-sivi', r"birikimin döküldüğü yerde sıcak cidar <s.T_dok:0> → <s.T_dok_2:0>~K, CuCrZr'nin <s.T_erime:0>~K erime noktasına pay <s.dok_pay:0> → <s.dok_pay_2:0>~K", r"the hot wall where the deposit has spalled goes <s.T_dok:0> → <s.T_dok_2:0>~K and its margin to the <s.T_erime:0>~K melting point of CuCrZr <s.dok_pay:0> → <s.dok_pay_2:0>~K"),
    # --- tasarım akışı bölümünün örnekleri
    ('sec:akis', r"tepeyi işaretler (sıvı örnekte O/F <s.of_tepe:1>)", r"(O/F <s.of_tepe:1> in the liquid example)"),
    ('sec:akis', r"oranını yazar (hibrit örnekte <h.of_eniyi:2>)", r"ideal specific impulse (<h.of_eniyi:2> in the hybrid example)"),
    ('sec:akis', r"motor Isp (deniz seviyesi) <s.isp:1> → <s.isp_2:1>~s; karbon birikiminin döküldüğü yerde sıcak cidar <s.T_dok:0> → <s.T_dok_2:0>~K, CuCrZr erime sıcaklığı <s.T_erime:0>~K",
     r"engine Isp (sea level) <s.isp:1> → <s.isp_2:1>~s; hot wall where the carbon deposit spalls <s.T_dok:0> → <s.T_dok_2:0>~K, CuCrZr melting temperature <s.T_erime:0>~K"),
    ('sec:akis', r"Isp <h.isp:1> → <h.isp_7:1>~s; boğaz denge sıcaklığı <h.T_bog_7:0>~K, grafitin izin sıcaklığı <h.T_izin:0>~K",
     r"Isp <h.isp:1> → <h.isp_7:1>~s; throat equilibrium temperature <h.T_bog_7:0>~K, allowable temperature of graphite <h.T_izin:0>~K"),
    ('sec:akis', r"(sıvıda \%<s.isp_kazanc:1>, hibritte \%<h.isp_kazanc:1>)", r"(<s.isp_kazanc:1>\% in the liquid example, <h.isp_kazanc:1>\% in the hybrid)"),
    ('sec:akis', r"yanma süresi <k.a.t:2'den> <k.b.t:2>~s'ye iner, ortalama itki <k.a.F:0'den> <k.b.F:0>~N'a, deniz seviyesi Isp <k.a.isp:1'den> <k.b.isp:1>~s'ye",
     r"burn time from <k.a.t:2> to <k.b.t:2>~s and raises the average thrust from <k.a.F:0> to <k.b.F:0>~N and the sea-level Isp from <k.a.isp:1> to <k.b.isp:1>~s"),
    ('sec:akis', r"bağıntıdan çözer (örnek: <h.eps:2>)", r"(example: <h.eps:2>)"),
    ('sec:akis', r"$P_e$ = <s.pe:3>~bar)", r"$P_e$ = <s.pe:3>~bar)"),
    ('sec:akis', r"tasarım debisinin \%<s.kisma:1>'inin altındaki", r"below <s.kisma:1>\% of the design mass flow"),
    ('sec:akis', r"Sıvı örneğin L*'ı <s.Lst:1>~m'dir", r"The liquid example uses an L* of <s.Lst:1>~m"),
    ('sec:akis', r"istenen L* <h.Lst:1>~m, ulaşılan <h.Lst_ger:2>~m'dir", r"requested L* is <h.Lst:1>~m and the achieved one <h.Lst_ger:2>~m"),
    ('sec:akis', r"basıncından çıkar (hibrit örnekte <h.dp_pc:2>)", r"chamber pressures (<h.dp_pc:2> in the hybrid example)"),
    # --- analizlerin örnek sonuçları (analiz ekranından)
    ('sec:analiz', r"Hibrit: çıkışta Mach <a.hibrit.cfd_mach:2>, en düşük cidar basıncı eşiğin <a.hibrit.cfd_oran:2> katı. Katı: <a.kati.cfd_mach:2> ve <a.kati.cfd_oran:2>. Sıvı: <a.sivi.cfd_mach:2> ve <a.sivi.cfd_oran:2>",
     r"Hybrid: exit Mach <a.hibrit.cfd_mach:2>, lowest wall pressure <a.hibrit.cfd_oran:2> times the limit. Solid: <a.kati.cfd_mach:2> and <a.kati.cfd_oran:2>. Liquid: <a.sivi.cfd_mach:2> and <a.sivi.cfd_oran:2>"),
    ('sec:analiz', r"Hibrit <a.hibrit.fea_sf:2>; katı <a.kati.fea_sf:2>; sıvı <a.sivi.fea_sf:2> (astar)",
     r"Hybrid <a.hibrit.fea_sf:2>; solid <a.kati.fea_sf:2>; liquid <a.sivi.fea_sf:2> (liner)"),
    ('sec:analiz', r"Hibrit <a.hibrit.isil_T:0>~K, katı <a.kati.isil_T:0>~K; ikisi de", r"Hybrid <a.hibrit.isil_T:0>~K, solid <a.kati.isil_T:0>~K; both"),
    ('sec:analiz', r"Hibrit <h.f_calk:2>~Hz ve <h.m_calk:2>~kg. Sıvı LOX tankı <s.f_ox:2>~Hz ve <s.mc_ox:1>~kg, yakıt tankı <s.f_ya:2>~Hz ve <s.mc_ya:1>~kg",
     r"Hybrid <h.f_calk:2>~Hz and <h.m_calk:2>~kg. Liquid LOX tank <s.f_ox:2>~Hz and <s.mc_ox:1>~kg, fuel tank <s.f_ya:2>~Hz and <s.mc_ya:1>~kg"),
    ('sec:kati', r"Örnek motorda 1T <k.1T:0>~Hz, 1L <k.1L:0>~Hz; silindirde <k.1T_sil:0> ve <k.1L_sil:0>~Hz görünürdü",
     r"In the example 1T is <k.1T:0>~Hz and 1L <k.1L:0>~Hz; the cylinder would put them at <k.1T_sil:0> and <k.1L_sil:0>~Hz"),
    ('sec:guverte', r"örnekler: hibrit <h.cidar:2>~mm, katı <k.cidar:2>~mm, sıvı dış kabuk <s.kabuk:2>~mm",
     r"examples: hybrid <h.cidar:2>~mm, solid <k.cidar:2>~mm, liquid outer shell <s.kabuk:2>~mm"),
    ('sec:guverte', r"oksitleyici tankı: <s.ms_ox:3>~kg LOX", r"oxidizer tank: <s.ms_ox:3>~kg LOX"),
    ('sec:guverte', r"$f_1$ <s.f_ox:4>~Hz, $m_1$ <s.mc_ox:3>~kg, $L_1$ <s.boy_ox:4>~m; yakıt tankı: <s.ms_ya:3>~kg RP-1, $f_1$ <s.f_ya:4>~Hz, $m_1$ <s.mc_ya:3>~kg",
     r"$f_1$ <s.f_ox:4>~Hz, $m_1$ <s.mc_ox:3>~kg, $L_1$ <s.boy_ox:4>~m; fuel tank: <s.ms_ya:3>~kg RP-1, $f_1$ <s.f_ya:4>~Hz, $m_1$ <s.mc_ya:3>~kg"),
    # --- sıvı girdileri: tasarım ortamı
    ('sec:sivi', r"oranı 61 yapılırsa çıkış basıncı <s.pe61:3>~bar olur", r"expansion ratio to 61 gives an exit pressure of <s.pe61:3>~bar"),
    ('sec:sivi', r"en büyük oran <s.eps_yapisik:2'dir>", r"does not separate at sea level is <s.eps_yapisik:2>"),
    ('sec:sivi', r"motor Isp'si <s.v61:1>~s (tasarım ortamı = vakum), ana itki odası Isp'si <s.v61_oda:1>~s",
     r"the engine Isp is <s.v61:1>~s (design ambient = vacuum) and the Isp of the main thrust chamber <s.v61_oda:1>~s"),
    ('sec:sivi', r"basıncı <s.pe61:4>~bar < 0,4053~bar", r"pressure <s.pe61:4>~bar < 0.4053~bar"),
    # --- yeni hesapların örnekleri
    ('sec:hesaplar', r"Tek daire & <x.t1.D:1> & <x.t1.L:1> & <x.t1.m:2> & <x.t1.kal:2> & <x.t1.of0:2> → <x.t1.of1:2>",
     r"Single circle & <x.t1.D:1> & <x.t1.L:1> & <x.t1.m:2> & <x.t1.kal:2> & <x.t1.of0:2> → <x.t1.of1:2>"),
    ('sec:hesaplar', r"Daire halkası, 4 port & <x.t2.D:1> & <x.t2.L:1> & <x.t2.m:2> & <x.t2.kal:2> & <x.t2.of0:2> → <x.t2.of1:2>",
     r"Ring of circles, 4 ports & <x.t2.D:1> & <x.t2.L:1> & <x.t2.m:2> & <x.t2.kal:2> & <x.t2.of0:2> → <x.t2.of1:2>"),
    ('sec:hesaplar', r"Vagon tekerleği, 4 port & <x.t3.D:1> & <x.t3.L:1> & <x.t3.m:2> & <x.t3.kal:2> & <x.t3.of0:2> → <x.t3.of1:2>",
     r"Wagon wheel, 4 ports & <x.t3.D:1> & <x.t3.L:1> & <x.t3.m:2> & <x.t3.kal:2> & <x.t3.of0:2> → <x.t3.of1:2>"),
    ('sec:hesaplar', r"LOX için $\dot m$ <x.e.m:3>~kg/s, $\Delta p$ <x.e.dp:0>~bar", r"For LOX, $\dot m$ <x.e.m:3>~kg/s, $\Delta p$ <x.e.dp:0>~bar"),
    ('sec:hesaplar', r"$P_p$ <x.e.P:1>~kW'tır", r"give $P_p$ <x.e.P:1>~kW"),
    ('sec:hesaplar', r"bu süre yayımlanan 2020 bataryasıyla <x.e.t:1>~s'dir", r"with the published 2020 battery this time is <x.e.t:1>~s"),
    ('sec:hesaplar', r"batarya <x.e.bat:1>~kg, besleme sistemi <x.e.top:1>~kg çıkar", r"the battery is <x.e.bat:1>~kg and the feed system <x.e.top:1>~kg"),
    ('sec:hesaplar', r"debi tasarımın \%<x.kis_m:1>'i, itki \%<x.kis_F:1>'idir", r"mass flow is <x.kis_m:1>\% of the design and the thrust <x.kis_F:1>\%"),
    ('sec:hesaplar', r"ayarla <x.ag.blok:0> blok ve <x.ag.n:0> hücredir, en küçük açısı <x.ag.aci:1>°", r"has <x.ag.blok:0> blocks and <x.ag.n:0> cells, and its smallest angle is <x.ag.aci:1>°"),
    ('sec:hesaplar', r"2,5 mm dudakla <x.demet.blok:0> blok ve <x.demet.n:0> hücredir", r"has <x.demet.blok:0> blocks and <x.demet.n:0> cells with a 2.5 mm lip"),
    ('sec:analiz', r"Hibrit, O/F: özgül itki <a.hibrit.tar_of:2'de> en yüksek, <a.hibrit.tar_isp:1>~s",
     r"Hybrid, O/F: the specific impulse is highest at <a.hibrit.tar_of:2>, <a.hibrit.tar_isp:1>~s"),
    ('sec:analiz', r"\ui{Kararlı}, \ui{tepe <a.kati.tepe:2> km}: statik marj dolu <a.kati.marj0:2> ve boş <a.kati.marj1:2> kalibre, en büyük Mach <a.kati.mach:2>",
     r"\ui{Stable}, \ui{apogee <a.kati.tepe:2> km}: static margin <a.kati.marj0:2> calibres full and <a.kati.marj1:2> empty, peak Mach <a.kati.mach:2>"),
    ('sec:analiz', r"(hibrit örnekte <a.hibrit.cfd_debi:3> ve <h.m:3>~kg/s)", r"(<a.hibrit.cfd_debi:3> and <h.m:3>~kg/s in the hybrid example)"),
    ('sec:analiz', r"Katı örnekte FEA <a.kati.fea_sf:2>, motor hesabı <k.sf:2> verir", r"In the solid example the FEA gives <a.kati.fea_sf:2> and the motor calculation <k.sf:2>"),
)


# ---------------------------------------------------------------- eşleme

def bolum_araligi(metin, etiket):
    m = re.search(r'\\section\{[^\n]*\}\\label\{%s\}' % re.escape(etiket), metin)
    assert m, 'bölüm yok: ' + etiket
    s = re.compile(r'\n\\(?:section\{|part\*|appendix)').search(metin, m.end())
    return m.start(), s.start() if s else len(metin)


def _ifade(kalip):
    """Sayıları joker, boşlukları esnek düzenli ifade."""
    def duz(s):
        return r'\s+'.join(re.escape(q) for q in re.split(r'\s+', s))
    p, son = '', 0
    for m in YER.finditer(kalip):
        p += duz(kalip[son:m.start()]) + '(' + SAYI + (
            r"'[a-zçğıöşü]+" if m.group(4) else '') + ')'
        son = m.end()
    return re.compile(p + duz(kalip[son:]))


def _yazimlar(kalip, dil, d):
    cikti = []
    for ad, basamak, bag, e in YER.findall(kalip):
        t = yaz(d[ad], int(basamak), dil, bool(bag))
        cikti.append(t + ("'" + ek(t, e) if e else ''))
    return cikti


def adlar():
    """Kalıpların istediği bütün değer adları."""
    return {m[0] for x in SATIR for k in x[1:] for m in YER.findall(k)}


def satirlar(dil, etiketler=None):
    for etiket, tr, en in SATIR:
        if etiketler is None or etiket in etiketler:
            yield etiket, (tr if dil == 'tr' else en)


def esle(metin, dil, etiketler=None):
    """Her kalıbın metindeki yeri; (bölüm, kalıp, eşleşme ya da neden)."""
    aralik = {}
    for etiket, kalip in satirlar(dil, etiketler):
        a, b = aralik.setdefault(etiket, bolum_araligi(metin, etiket))
        bulunan = list(_ifade(kalip).finditer(metin, a, b))
        yield etiket, kalip, bulunan[0] if len(bulunan) == 1 else (
            'cümle bölümde %d kez geçiyor' % len(bulunan))


def yanlislar(metin, dil, d, etiketler=None):
    """[(bölüm, yazan, hesaplanan)]; boşsa kılavuz bugünkü motoru anlatıyor."""
    kotu = []
    for etiket, kalip, m in esle(metin, dil, etiketler):
        if isinstance(m, str):
            kotu.append((etiket, m, kalip))
            continue
        for eski, yeni in zip(m.groups(), _yazimlar(kalip, dil, d)):
            if eski != yeni:
                kotu.append((etiket, eski, yeni))
    return kotu


def yenile(metin, dil, d):
    """(yeni metin, değişenler, bulunamayan cümleler)."""
    yama, sorun = {}, []
    for etiket, kalip, m in esle(metin, dil):
        if isinstance(m, str):
            sorun.append((etiket, m, kalip))
            continue
        for k, yeni in enumerate(_yazimlar(kalip, dil, d), 1):
            if m.group(k) != yeni:
                yama[m.span(k)] = (etiket, m.group(k), yeni)
    for (a, b), (_, _, yeni) in sorted(yama.items(), reverse=True):
        metin = metin[:a] + yeni + metin[b:]
    return metin, [yama[k] for k in sorted(yama)], sorun


#: Örnek bölümlerinde hesaptan gelmeyen sayılar: örneğin girdileri, sınırlar,
#: eşikler ve kaynak değerleri. İki dilde ortaktır, ondalık ayırıcı noktadır.
SABIT = {
    'sec:ilk15': '3.00 4 9 9.80665 15 6 7 3',
    # 10.12: aynı örneğin tank içi sıvı hesabı (tek seferlik koşu, 3.1.0)
    'sec:uyg-hibrit': '0 1 2 3 4 5 6 6.0 7 7.0 10 10.12 30 30.0 250 350 920 3000'
                      ' 6.399 0.554 293.15 1.0 0.888 0.770 0.990 0.5 1.5'
                      ' 0.405 0.40',
    'sec:uyg-kati': '0 1 2 3 5 16 32 35 40 50 65 69 75 95 120 360 450 1400 1850'
                    ' 3300 8073 0.80 0.95 0.97 0.98',
    # 19.6: S5.92'nin itkisi (kütle bağıntısının kaynak kümesi); 75 yayımlanan,
    # 56 HRMA'nın bulduğu kütlesi (``kucuk_motor_kg``)
    'sec:uyg-sivi': '1 3 4 12 19.6 20 25 25000 30 50 56 75 80 97 100 300 900'
                    ' 0.7'
                    ' 2.0 2.1 1.77 3.32 4.1 13.8 2862 8087 9.80665',
}


def sahipsiz(metin, dil, etiket):
    """Ne bir kalıpta ne ``SABIT``te olan sayılar, bağlamıyla."""
    a, b = bolum_araligi(metin, etiket)
    dolu = [m.span(k) for e, _, m in esle(metin, dil, (etiket,))
            if not isinstance(m, str) for k in range(1, len(m.groups()) + 1)]
    sabit, cikti = set(SABIT[etiket].split()), []
    govde = re.sub(
        r'\\(?:label|ref|ekran|kod|begin|end)\{[^}]*\}|p\{[^{}]*cm\}|\[[^\]]*\]'
        r'|\\text(?:super|sub)script\{[^}]*\}|\{fig:[^}]*\}|[ctC]\^\*',
        lambda m: ' ' * len(m.group(0)), metin[a:b])
    for m in re.finditer(r'(?<![\w.,\\])' + SAYI, govde):
        s, t = a + m.start(), a + m.end()
        duz = m.group(0).replace('{,}', '.').replace('{.}', '.').replace(
            '\\,', '')
        duz = duz.replace(',', '.') if dil == 'tr' else duz
        if duz in sabit or any(x <= s and t <= y for x, y in dolu):
            continue
        cikti.append((duz, ' '.join(metin[s - 40:t + 25].split())))
    return cikti


def ayni_motor(a, b, pay=1e-6):
    """Analiz kaydının motoru bugünkü motor mu (bağıl ``pay``)."""
    return set(a) == set(b) and all(
        len(a[t]) == len(b[t]) and all(
            abs(x - y) <= pay * abs(y) for x, y in zip(a[t], b[t])) for t in a)
