"""A11 kalem 6: üç tutarsızlığın ölçümü (cidar tabanı, tane gerinimi, irtifa). Çıktı: tutarsizlik.json"""
import json

from ortak import KANIT, KOK  # noqa: F401  (yol kurulumu)
from hrma.engines.solid_rocket_engine import SolidRocketEngine
from hrma.analysis.structural_analysis import StructuralAnalyzer
from hrma.fea.bridge import run_planar_grain_fea

cik = {}
ORT = dict(grain_type='bates', propellant_type='apcp', chamber_diameter=98, grain_length=500, core_diameter=35, chamber_pressure=70)

# --- 6a: gereken cidar ----------------------------------------------------
e = SolidRocketEngine(overrides={'case_material': 'aluminum_6061', 'safety_factor': 2.5}, **ORT)
r = e.calculate_performance()
c = r['structural_analysis']['case_analysis']
t_motor = c.get('wall_thickness_hoop_required_mm')
d_ic = e._case_inner_diameter()
sa = StructuralAnalyzer()
kural = lambda sf: max(1.0, 1.5 / sf)
satir = {}
for sf in (1.25, 1.5, 2.0, 2.5, 3.0):
    for ad, f in (('bugun_1.5', 1.5), ('K6_kurali', kural(sf))):
        s = sa.analyze_structure(motor_data={'chamber_pressure': 70.0, 'chamber_diameter': d_ic, 'chamber_length': 0.5, 'throat_diameter': 0.03,
                                             'ambient_temperature': 293.15},
                                 material='aluminum_6061', design_pressure_factor=f, design_safety_factor=sf)
        ch = s['chamber_analysis']
        satir[f'SF {sf} {ad}'] = dict(katsayi=f, gereken_mm=ch['minimum_thickness'], onerilen_mm=ch['recommended_thickness'],
                                      motor_formulu_mm=70e5 * d_ic / 2 / (c['yield_strength_pa'] / sf) * 1e3 if 'yield_strength_pa' in c
                                      else 70e5 * d_ic / 2 / (275e6 / sf) * 1e3)
cik['cidar'] = dict(motor_mm=t_motor, motor_basis=c.get('safety_factor_basis'), kasa_ic_cap_mm=d_ic * 1e3, guverte=satir)
# --- 6b: tane gerinimi --------------------------------------------------------
ger = {}
for destek in ('case_bonded', 'cartridge_loaded'):
    m = SolidRocketEngine(overrides={'grain_support': destek}, **ORT)
    g = m._calculate_grain_structural()
    for ad, u in (('kasa_esnemesi_verildi', g['case_radial_expansion_mm']), ('kasa_esnemesi_verilmedi', None)):
        f = run_planar_grain_fea('bates', 'apcp', ORT['chamber_diameter'], ORT['core_diameter'], ORT['chamber_pressure'], grain_support=destek,
                                 case_radial_expansion_mm=u)
        y = json.dumps({k: v for k, v in f.items() if not isinstance(v, (list,))}, default=str)
        blok = None
        yigin = [f]
        while yigin:
            n = yigin.pop()
            if isinstance(n, dict):
                if 'pressure_at_governing_station' in n:
                    blok = n
                    break
                yigin.extend(n.values())
        ger[f'{destek} / {ad}'] = dict(
            analitik_toplam=g['circular_port_bore_strain_percent'], analitik_basinc=g['pressure_only_bore_strain_percent'],
            analitik_kurlenme=g['thermal_only_bore_strain_percent'], fea_toplam=100 * blok['total_at_governing_station'],
            fea_basinc=100 * blok['pressure_at_governing_station'], fea_kurlenme=100 * blok['thermal_at_governing_station'])
cik['tane_gerinimi_yuzde'] = ger
# --- 6c: irtifa ------------------------------------------------------------------
irt = {}
for h in (0, 6000):
    m = SolidRocketEngine(overrides={'test_altitude': h} if h else None, **ORT)
    s = m.calculate_performance()
    da = s['design_ambient']
    mp = s['propellant_mass'] * 9.80665
    irt[str(h)] = dict(
        ortam_bar=da['pressure_bar'], average_thrust=s['average_thrust'], total_impulse=s['total_impulse'], isp_sea_level=s['isp_sea_level'],
        isp_design_ambient=s['isp_design_ambient'], isp_vacuum=s['isp_vacuum'],
        ozdeslik_tasarim=s['total_impulse'] / (mp * s['isp_design_ambient']) - 1,
        capraz_itki_isp_sl=s['total_impulse'] / (mp * s['isp_sea_level']) - 1,
        design_ambient_anahtar=sorted(da), deniz_ortalama_itki=da.get('average_thrust_sea_level_n'))
cik['irtifa'] = irt


def yv(o):
    if isinstance(o, dict):
        return {k: yv(v) for k, v in o.items()}
    return round(o, 6) if isinstance(o, float) and abs(o) > 1e-6 else o


(KANIT / 'tutarsizlik.json').write_text(json.dumps(yv(cik), ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
print(json.dumps(yv(cik), ensure_ascii=False, indent=1))
