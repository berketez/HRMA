"""Çekirdek kavram listesi ve kıyas kuralı.

Her kavram: kimlik, SI boyutu, yanıttan beklenen değer (SI) ve ekranda/dosyada
hangi AD ile göründüğü (TR ve EN düzenli ifade). Ad eşleşen her gösterim
beklenen değerle yuvarlama içinde aynı olmalıdır; değer yanlışsa ya sayı
yanlıştır ya da ad eksiktir. Kavram en az iki ayrı yerde okunmalıdır.
Beklenen değer yalnız yanıttan okunur: burada sayı üretilmez (istisna:
``son_aki``, yanıtın iki dizisinden bölme).
"""
import math
import re

from tools.tutarlilik.liste import satirlar

MM, KN, BAR = 1e-3, 1e3, 1e5


def yol(o, y):
    for k in y.split('.'):
        if isinstance(o, list) and k.lstrip('-').isdigit():
            o = o[int(k)] if o else None
        else:
            o = o.get(k) if isinstance(o, dict) else None
        if o is None:
            return None
    return o


def A(y, k=1.0):
    """Yanıt alanı -> SI değeri."""
    return lambda r: (lambda v: v * k if isinstance(v, (int, float)) else None)(yol(r, y))


def ilk(*f):
    return lambda r: next((v for v in (g(r) for g in f) if v is not None), None)


def son_aki(r):
    b = yol(r, 'motor.tank_blowdown') or {}
    if b.get('status') != 'modelled':
        return None
    d, n = b['port_diameter_m'][-1], yol(r, 'motor.port_count') or 1
    return b['mdot_ox_kg_s'][-1] / (n * math.pi * d * d / 4)


def K(kimlik, boyut, beklenen, tr, en, y=None, yer=''):
    """``y``: kayıt türü süzgeci (alt/dl/...); ``yer``: yer süzgeci."""
    return {'id': kimlik, 'boyut': boyut, 'beklenen': beklenen, 'tr': tr,
            'en': en, 'y': y, 'yer': yer}


_M = 'motor.'
HIBRIT = [
    K('itki', 'N', A(_M + 'thrust'), 'İtki|İtki, tasarım ortamı|En Yüksek İtki',
      'Thrust|Thrust, design ambient|Maximum Thrust|Max(imum)? thrust', 'dl dosya', r'^(?!calisma/zaman:son|sonuc/zaman)'),
    K('itki_vakum', 'N', A(_M + 'thrust_altitude_analysis.vacuum_thrust'), 'İtki', 'Thrust', 'alt'),
    K('isp', 's', A(_M + 'isp'), 'Özgül itki|Isp|Tasarım noktasında Isp|Isp \\(tasarım noktası.*|Özgül İtki \\(Isp.*', 'Specific impulse|Isp|Isp at the design point|Isp \\(design point.*|Specific Impulse.*', 'dl dosya'),
    K('isp_vakum', 's', A(_M + 'vacuum_isp'), 'Özgül itki', 'Specific impulse', 'alt'),
    K('isp_ort', 's', A(_M + 'tank_blowdown.isp_delivered_avg_s'), 'Yanma boyunca ortalama Isp', 'Mean Isp over the burn'),
    K('impuls', 'Ns', A(_M + 'total_impulse'), 'Toplam impuls|Toplam İmpuls', 'Total [iI]mpulse', 'dl dosya'),
    K('impuls_istenen', 'Ns', A(_M + 'total_impulse_requested_Ns'), 'İstenen impuls', 'Requested impulse'),
    K('cstar', 'm/s', A(_M + 'c_star'), 'c\\*|Karakteristik hız c\\*|c\\*, gerçekleşen|Karakteristik Hız( \\(C\\*\\))?', 'c\\*|Characteristic velocity c\\*|c\\* delivered|Characteristic Velocity( \\(C\\*\\))?', 'dl'),
    K('cstar_ideal', 'm/s', A(_M + 'c_star_theoretical'), 'c\\*, kuramsal|Karakteristik hız c\\* \\| HRMA', 'c\\* theoretical|Characteristic velocity c\\* \\| HRMA'),
    K('debi', 'kg/s', A(_M + 'mdot_total'), 'Toplam debi|Ana debi|(Toplam )?Kütle Debisi', 'Total (mass )?flow|Main mass flow|(Total )?Mass Flow( Rate)?', 'dl dosya'),
    K('oks_debi', 'kg/s', A(_M + 'mdot_ox'), 'Oksitleyici debisi|Oksitleyici Kütle Debisi', 'Oxidizer flow|Oxidizer Mass Flow Rate', 'dl'),
    K('bogaz', 'm', A(_M + 'throat_diameter'), 'Boğaz|Çap|Boğaz [çÇ]apı|; throat diameter|Throat diameter', 'Throat|Diameter|Throat [dD]iameter|; throat diameter', 'dl dosya', '^(?!analiz/tarama)'),
    K('cikis_cap', 'm', A(_M + 'exit_diameter'), 'Çıkış [çÇ]apı|Exit diameter', 'Exit [dD]iameter', 'dl dosya'),
    K('oda_cap', 'm', A(_M + 'chamber_diameter'), 'Oda Çapı|İç çap|Sızdırmazlık çapı|Chamber inner diameter|Plaka çapı \\(kamara çapı\\)', 'Chamber Diameter|Inner diameter|Seal diameter|Chamber inner diameter|Plate diameter.*', 'dl dosya', '^(calisma/parca:(on|arka)|sonuc/(rapor|cidar|civata)|dosya)'),
    K('oda_boy', 'm', A(_M + 'chamber_length'), 'Oda Uzunluğu|Chamber length', 'Chamber [lL]ength', 'dl dosya'),
    K('pc', 'Pa', A(_M + 'chamber_pressure', BAR), 'Pc|Oda [bB]asıncı|Cidar kalınlığı', 'Pc|Chamber [pP]ressure|Wall thickness', 'dl alt dosya', '^(?!calisma/zaman:son)'),
    K('of', None, A(_M + 'of_ratio'), 'O/F|Tasarım O/F|O/F oranı', 'O/F|Design O/F|O/F [rR]atio', 'dl dosya', '^(calisma/zaman:bas|sonuc/of|dosya)'),
    K('eps', None, A(_M + 'expansion_ratio'), 'Genişleme [oO]ranı|Expansion ratio', 'Expansion [rR]atio|Area ratio', 'dl dosya'),
    K('tc', 'K', A(_M + 'chamber_temperature'), 'Alev sıcaklığı|Oda sıcaklığı \\| HRMA|Sıcaklık \\| Oda', 'Flame temperature|Chamber temperature \\| HRMA|Temperature \\| Chamber'),
    K('me', None, A(_M + 'nozzle_flow_quasi1d.exit.mach'), 'Çıkış Mach', 'Exit Mach', 'dl'),
    K('pe', 'Pa', A(_M + 'nozzle_flow_quasi1d.exit.pressure_Pa'), 'Çıkış basıncı', 'Exit pressure', 'dl'),
    K('te', 'K', A(_M + 'nozzle_flow_quasi1d.exit.temperature_K'), 'Çıkış gaz sıcaklığı', 'Exit gas temperature'),
    K('sure', 's', A(_M + 'burn_time'), 'Yanma [sS]üresi|Sıvının bittiği an', 'Burn [tT]ime|.*[lL]iquid .*(out|depleted|ends).*', 'dl dosya'),
    K('itici', 'kg', A(_M + 'propellant_mass_loaded_kg'), 'İtici kütlesi|Toplam İtici Kütlesi \\(yüklü\\)', 'Propellant|Total Propellant Mass \\(loaded\\)', 'dl', '^(?!analiz)'),
    K('yakit_yuklu', 'kg', A(_M + 'fuel_mass_loaded'), 'Yüklenen yakıt|Yüklenen yakıt kütlesi.*', 'Fuel loaded|Loaded fuel( mass.*)?|Fuel mass loaded.*'),
    K('yakit_harcanan', 'kg', A(_M + 'fuel_mass_consumed_kg'), 'Harcanan yakıt', 'Fuel (burned|consumed)'),
    K('oks_harcanan', 'kg', A(_M + 'oxidizer_mass_consumed_kg'), 'Harcanan oksitleyici', 'Oxidizer (used|consumed)'),
    K('oks_kalan', 'kg', A(_M + 'oxidizer_mass_residual_kg'), 'Tankta kalan oksitleyici|Artık \\(kullanılmayan\\) oksitleyici kütlesi', 'Oxidizer left in the tank|Residual \\(unused\\) oxidizer mass'),
    K('port_bas', 'm', A(_M + 'port_diameter_initial'), 'Ateşlemede port|Başlangıç Port Çapı|Port diameter \\(initial\\)', 'Port at ignition|Initial Port Diameter|Port diameter \\(initial\\)', 'dl dosya'),
    K('port_son', 'm', A(_M + 'tank_blowdown.port_diameter_m.-1'), 'Yanma sonunda port', 'Port at burnout', 'dl'),
    K('tane_boy', 'm', A(_M + 'grain_length'), 'Blok boyu|Yakıt Bloğu Uzunluğu|Grain length', 'Grain [lL]ength', 'dl dosya'),
    K('tane_dis', 'm', A(_M + 'grain_design.grain_outer_diameter_mm', MM), 'Blok dış çapı|Yakıt Bloğu Dış Çapı', 'Grain [oO]uter [dD]iameter'),
    K('gox_bas', 'kg/m2s', A(_M + 'g_ox_initial'), 'Ateşlemede oksitleyici akısı', 'Oxidizer flux at ignition'),
    K('gox_son_tank', 'kg/m2s', son_aki, 'Yanma sonu akısı, tank boşalırken', 'Burnout flux, tank draining'),
    K('gox_son_sabit', 'kg/m2s', A(_M + 'g_ox_final'), 'Yanma sonu akısı, sabit debiyle', 'Burnout flux, constant flow'),
    K('r_bas', 'm/s', A(_M + 'regression_rate'), 'Ateşlemede gerileme hızı|Regresyon Hızı', 'Regression rate at ignition|Regression Rate'),
    K('lstar', 'm', A(_M + 'l_star_achieved'), 'Gerçekleşen L\\*', 'Achieved L\\*|L\\* achieved'),
    K('sf', None, A(_M + 'structural_analysis.chamber_analysis.hoop_safety_factor'), 'Emniyet katsayısı|Emniyet Katsayısı \\(yalnız basınç\\)|Safety factor at the drawn wall', 'Safety factor|Safety Factor \\(pressure only\\)|Safety factor at the drawn wall', 'dl dosya', '^(?!sonuc/(tank|yapi))'),
    K('cidar', 'm', A(_M + 'structural_analysis.chamber_analysis.wall_thickness_used_mm', MM), 'Cidar kalınlığı|Değerlendirilen Kamara Cidar Kalınlığı|Chamber wall thickness', 'Wall thickness|Evaluated Chamber Wall Thickness|Chamber wall thickness', 'dl dosya', '^(?!sonuc/tank|cad/parca:(?!case_tube)|analiz/isil)'),
    K('kapak', 'm', A(_M + 'structural_analysis.end_cap_analysis.flat_head_thickness', MM), 'Kapak kalınlığı', 'Closure thickness'),
    K('astar', 'm', A(_M + 'thermal_protection.chamber_liner.thickness', MM), 'Astar kalınlığı', 'Liner thickness'),
    K('bogaz_T', 'K', A(_M + 'nozzle_material_analysis.throat_thermal.throat_wall_temperature_K'), 'Boğaz cidarı', 'Throat wall'),
    K('delik_dp', 'Pa', A(_M + 'injector_design.injection_pressure_drop_bar', BAR), 'Enjektör basınç düşümü( \\| Tasarım.*)?|Basınç Düşümü|Injector pressure drop', 'Injector pressure drop( \\| Design.*)?|Pressure Drop', 'dl tablo dosya'),
    K('delik_cap', 'm', A(_M + 'injector_design.orifice_diameter_mm', MM), 'Delik|Delik çapı \\| Tasarım.*|Delik Çapı', 'Holes|Hole [dD]iameter( \\| Design.*)?', 'dl tablo'),
    K('tank_ic', 'm', A(_M + 'oxidizer_tank_slosh.tank_diameter_m'), 'İç çap|Tank iç çapı', 'Inner diameter|Tank inner diameter', 'dl', '^(sonuc/tank|sonuc/calkanti|analiz/calkanti)'),
    K('toplam_boy', 'm', A(_M + 'design_summary.key_dimensions.total_length_with_closure_mm', MM), 'Toplam boy|Ön Kapak Dahil Toplam Uzunluk.*', 'Overall length|Total Length incl. forward closure.*', 'dl', '^(cad|sonuc)'),
]
KATI = [
    K('itki', 'N', A('average_thrust'), 'Ortalama itki', 'Average thrust', 'dl'),
    K('itki_tepe', 'N', A('max_thrust'), 'Tepe itki|İtki, tasarım ortamı|En Yüksek İtki', 'Peak thrust|Thrust, design ambient|Maximum Thrust', 'dl dosya'),
    K('isp', 's', A('isp_sea_level'), 'Özgül itki|Deniz seviyesi', 'Specific impulse|Sea level', 'dl dosya'),
    K('isp_vakum', 's', A('isp_vacuum'), 'Vakum', 'Vacuum', 'dl'),
    K('isp_vakum_alt', 's', A('isp_vacuum'), 'Özgül itki', 'Specific impulse', 'alt'),
    K('impuls', 'Ns', A('total_impulse'), 'Toplam impuls|Toplam İmpuls', 'Total [iI]mpulse', 'dl dosya'),
    K('cstar', 'm/s', A('c_star'), 'C\\*', 'C\\*', 'dl'),
    K('sure', 's', A('burn_time'), 'Yanma süresi|Toplam impuls|Yanma Süresi.*', 'Burn time|Total impulse|Burn Time.*', 'dl alt dosya'),
    K('pc', 'Pa', A('chamber_pressure', BAR), 'Tepe basınç|Oda [bB]asıncı|Cidar kalınlığı', 'Peak pressure|Chamber [pP]ressure|Wall thickness', 'dl alt dosya'),
    K('bogaz', 'm', A('throat_diameter', MM), 'Boğaz|Boğaz [çÇ]apı|; throat diameter|Throat diameter', 'Throat|Throat [dD]iameter|; throat diameter', 'dl dosya'),
    K('cikis_cap', 'm', A('exit_diameter', MM), 'Çıkış [çÇ]apı|Exit diameter', 'Exit [dD]iameter', 'dl dosya'),
    K('oda_cap', 'm', A('motor_geometry.chamber_diameter'), 'Oda Çapı|Chamber inner diameter', 'Chamber Diameter|Chamber inner diameter', 'dl dosya'),
    K('oda_boy', 'm', A('motor_geometry.chamber_length'), 'Oda Uzunluğu|Chamber length|Boy', 'Chamber [lL]ength|Length', 'dl dosya', '^(dosya|sonuc/kararlilik|cad/parca:case_tube)'),
    K('eps', None, A('expansion_ratio'), 'Genişleme [oO]ranı|Expansion ratio|En uygun ε \\| HRMA', 'Expansion [rR]atio|Area ratio|Optimum ε \\| HRMA'),
    K('tc', 'K', A('chamber_temperature'), 'Alev sıcaklığı|Oda sıcaklığı.* \\| HRMA', 'Flame temperature|Chamber temp(erature|\\.).* \\| HRMA'),
    K('itici', 'kg', A('propellant_mass'), 'Barut kütlesi|İtici Kütlesi', 'Propellant [mM]ass', 'dl dosya'),
    K('sf', None, A('structural_analysis.case_analysis.safety_factor'), 'Emniyet katsayısı|MEOP’ta akma emniyeti|Safety factor at the drawn wall', 'Safety factor|Yield safety factor at MEOP|Safety factor at the drawn wall', 'dl dosya'),
    K('cidar', 'm', A('structural_analysis.case_analysis.wall_thickness_mm', MM), 'Cidar|Et kalınlığı|Cidar kalınlığı|Gövde Cidar Kalınlığı|Chamber wall thickness', 'Wall|Wall thickness|Case Wall Thickness|Chamber wall thickness', 'dl dosya', '^(?!cad/parca:(?!case_tube)|analiz/isil)'),
    K('cember', 'Pa', A('structural_analysis.case_analysis.hoop_stress_mpa', 1e6), 'Çember gerilmesi|Çevresel Gerilme.*', 'Hoop [sS]tress.*'),
    K('akma', 'Pa', A('structural_analysis.case_analysis.yield_strength_mpa', 1e6), 'Akma dayanımı', 'Yield strength'),
    K('kapak_cizilen', 'm', A('head_geometry.cad_model.thickness_mm', MM), 'CAD’de çizilen|Boy', 'Drawn in CAD|Length', 'dl', '^(sonuc/yapi|calisma/parca:kapak|cad/parca:forward_closure)'),
    K('kapak_oneri', 'm', A('structural_analysis.end_cap_analysis.head_thickness_used_mm', MM), 'Önerilen tipin kalınlığı', 'Thickness of the recommended type'),
    K('asinma', 'm/s', A('nozzle_design.performance.erosion_estimate.rate_mm_s', MM), 'Aşınma tahmini, tepe basınçta', 'Erosion estimate, at peak pressure'),
    K('kuru', 'kg', A('design_summary.masses.dry_mass_kg'), 'Kuru kütle, hesap|; inert mass used', 'Dry mass, calculated|; inert mass used'),
    K('tane_dis', 'm', A('grain_design.outer_diameter_mm', MM), 'Dış çap', 'Outer diameter', 'dl', '^(calisma/parca:tane|cad/parca:grain_segment)'),
    K('web', 'm', A('grain_design.web_thickness_mm', MM), 'Web|Et kalınlığı', 'Web|Wall thickness', 'dl', '^(calisma/parca:tane|cad/parca:grain_segment)'),
    K('toplam_boy', 'm', A('design_summary.key_dimensions.total_length_with_closure_mm', MM), 'Toplam boy', 'Overall length', 'dl', '^(cad|sonuc)'),
]
_S = 'structural_analysis.chamber_structure.'
SIVI = [
    K('itki', 'N', A('thrust'), 'İtki|En Yüksek İtki', 'Thrust|Maximum Thrust', 'dl dosya'),
    K('itki_vakum', 'N', A('thrust_vacuum'), 'İtki', 'Thrust', 'alt'),
    K('isp', 's', A('isp_sea_level'), 'Özgül itki|Isp|Motor, deniz seviyesi', 'Specific impulse|Isp|Engine, sea level', 'dl dosya'),
    K('isp_vakum', 's', A('isp_vacuum'), 'Motor, vakum|Teslim, vakum', 'Engine, vacuum|Delivered, vacuum'),
    K('isp_vakum_alt', 's', A('isp_vacuum'), 'Özgül itki', 'Specific impulse', 'alt'),
    K('cstar', 'm/s', A('c_star'), 'c\\*|Karakteristik hız c\\*.*(\\| HRMA)?', 'c\\*|Characteristic velocity c\\*.*(\\| HRMA)?', 'dl'),
    K('debi', 'kg/s', A('total_mass_flow'), 'Toplam debi|Kütle Debisi', 'Total flow|Mass Flow( Rate)?', 'dl dosya'),
    K('oks_debi', 'kg/s', A('oxidizer_flow'), 'Oksitleyici debisi', 'Oxidizer flow'),
    K('oks_debi_tablo', None, A('oxidizer_flow'), 'Debi, kg/s \\| Oksitleyici (pompası|hattı)', 'Flow, kg/s \\| Oxidizer (pump|line)'),
    K('yak_debi_tablo', None, A('fuel_flow'), 'Debi, kg/s \\| Yakıt (pompası|hattı)', 'Flow, kg/s \\| Fuel (pump|line)'),
    K('bogaz', 'm', A('throat_diameter_mm', MM), 'Boğaz|Çap|Boğaz [çÇ]apı|; throat diameter|Throat diameter', 'Throat|Diameter|Throat [dD]iameter|; throat diameter', 'dl dosya', '^(?!sonuc/imalat)'),
    K('cikis_cap', 'm', A('exit_diameter_mm', MM), 'Çıkış [çÇ]apı|Exit diameter', 'Exit [dD]iameter', 'dl dosya'),
    K('oda_cap', 'm', A('chamber_diameter_mm', MM), 'Oda [çÇ]apı|İç çap|Chamber inner diameter', 'Chamber [dD]iameter|Inner diameter|Chamber inner diameter', 'dl dosya', '^(calisma/parca:oda|sonuc/kararlilik|dosya)'),
    K('oda_boy', 'm', A('chamber_length_mm', MM), 'Silindirik boy|Oda Uzunluğu|Chamber length|Boy', 'Cylindrical length|Chamber [lL]ength|Length', 'dl dosya', '^(calisma/parca:oda|dosya|sonuc/kararlilik|cad/parca:chamber_liner)'),
    K('pc', 'Pa', A('chamber_pressure', BAR), 'Oda [bB]asıncı|Cidar kalınlığı|Oda', 'Chamber( [pP]ressure)?|Wall thickness', 'dl alt dosya'),
    K('tc', 'K', A('chamber_temperature'), 'Gaz sıcaklığı|Oda sıcaklığı.* \\| HRMA', 'Gas temperature|Chamber temperature.* \\| HRMA', 'dl tablo', '^(calisma/parca:oda|sonuc)'),
    K('eps', None, A('expansion_ratio'), 'Genişleme [oO]ranı|Expansion ratio', 'Expansion [rR]atio|Area ratio', 'dl dosya'),
    K('me', None, A('altitude_performance.0.exit_mach_number'), 'Çıkış Mach', 'Exit Mach', 'dl'),
    K('sure', 's', A('burn_time'), 'Yanma [sS]üresi', 'Burn [tT]ime', 'dl dosya'),
    K('sf', None, A(_S + 'hoop_safety_factor'), 'Emniyet katsayısı|Dış kabuk \\| Emniyet katsayısı|Safety factor at the drawn wall', 'Safety factor|(Outer shell|Closeout) \\| Safety factor|Safety factor at the drawn wall', 'dl tablo dosya', '^(?!sonuc/yapi$|analiz)'),
    K('sf_kabuk', None, A(_S + 'wall_layers.1.safety_factor'), 'Dış kabuk \\| Emniyet katsayısı', '(Outer shell|Closeout|Outer jacket) \\| Safety factor', 'tablo'),
    K('sf_astar', None, A(_S + 'wall_layers.0.safety_factor'), 'Astar \\| Emniyet katsayısı|Astar.* emniyet.*', 'Liner \\| Safety factor|Liner.* safety.*', 'dl tablo'),
    K('cember', 'Pa', A(_S + 'hoop_stress', 1e6), 'Çember gerilmesi|Çevresel Gerilme.*', 'Hoop [sS]tress.*', 'dl tablo dosya'),
    K('astar_T', 'K', A(_S + 'model_validity_evaluations.liner_hot_wall.wall_temperature_K'), 'Astar sıcak yüzü|Sıcak yüz|Sıcak cidar sıcaklığı, ÇÖZÜLEN.*', 'Liner hot face|Hot face|Hot wall temperature, SOLVED.*', 'dl dosya'),
    K('cidar_izin', 'K', A('thermal_protection.station_march.material_allowable_K'), 'İzin verilen cidar|Malzeme sınırı|Astar malzemesi izin verilen sıcaklık', 'Allowed wall temperature|Material limit|Liner material allowable temperature', 'dl dosya'),
    K('cidar_hedef', 'K', A('cooling_system.wall_temperature_limit_K'), 'Girdiğiniz cidar sınırı|Sıcak cidar sıcaklığı HEDEFİ.*', 'Wall limit you entered|Hot wall temperature TARGET.*', 'dl dosya'),
    K('tepe_aki', 'W/m2', A('cooling_system.peak_heat_flux', 1e3), 'Tepe ısı akısı', 'Peak heat flux', 'dl tablo'),
    K('cidar', 'm', A(_S + 'wall_stack_thickness_mm', MM), 'Cidar kalınlığı|Kalınlık|Oda Cidar Kalınlığı|Chamber wall thickness|Et kalınlığı', 'Wall thickness|Thickness|Chamber Wall Thickness|Chamber wall thickness', 'dl dosya', '^(analiz/yapisal|dosya|cad/parca:chamber_liner)'),
    K('kapak', 'm', A('structural_analysis.end_cap_analysis.flat_head_thickness', MM), 'Kapak kalınlığı|CAD’de çizilen, düz|Boy', 'Closure thickness|Drawn in CAD, flat|Length', 'dl', '^(calisma/parca:enj|sonuc/yapi|cad/parca:forward_closure)'),
    K('kuru', 'kg', A('engine_mass_estimate'), 'Kuru kütle, hesap|; inert mass used', 'Dry mass, calculated|; inert mass used'),
    K('itki_agirlik', None, A('thrust_to_weight'), 'İtki/ağırlık', 'Thrust/weight', 'dl'),
    K('eleman', None, ilk(A('injector_design.number_of_elements'), A('injection_system.number_of_elements')), 'Eleman( sayısı)?', 'Elements|Number of elements|Element count', 'dl dosya', '^(calisma/parca:enj|sonuc/enjektor|dosya)'),
    K('enj_dp', 'Pa', A('injector_design.injection_pressure_drop_fuel_bar', BAR), 'Basınç düşümü|(Yakıt|Oksitleyici) enjektörü basınç düşümü|Injector pressure drop', 'Pressure drop|(Fuel|Oxidizer) injector pressure drop|Injector pressure drop', 'dl dosya', '^(calisma/parca:enj|dosya)'),
    K('itici_yuklu', 'kg', A('propellant_tanks.system_summary.total_propellant_mass'), 'Yüklenen itici', 'Propellant loaded|Loaded propellant'),
    K('tank_kutle', 'kg', A('propellant_tanks.system_summary.total_tank_mass'), 'Tank kütlesi', 'Tank mass', 'dl'),
    K('toplam_boy', 'm', A('design_summary.key_dimensions.overall_length_with_closure_mm', MM), 'Toplam boy', 'Overall length', 'dl', '^(cad|sonuc)'),
]
LISTE = {'hybrid': HIBRIT, 'solid': KATI, 'liquid': SIVI, 'space': SIVI}
