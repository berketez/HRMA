"""A11 son adım: boğazı 25,4 mm'den küçük alüminyumlu motorda iki faz kaybı — önce/sonra. Çıktı: kucuk_bogaz.json"""
import json
import time

from ortak import KANIT, sre

VAKA = {
    'Ø54 apcp': dict(propellant_type='apcp', chamber_diameter=54, grain_length=250, core_diameter=20, chamber_pressure=50),
    'Ø75 apcp': dict(propellant_type='apcp', chamber_diameter=75, grain_length=360, core_diameter=32, chamber_pressure=40),
    'Ø75 pban_ap_al': dict(propellant_type='pban_ap_al', chamber_diameter=75, grain_length=360, core_diameter=32, chamber_pressure=40),
    'Ø38 htpb_ap_al': dict(propellant_type='htpb_ap_al', chamber_diameter=38, grain_length=150, core_diameter=13, chamber_pressure=40),
    'Ø100 apcp (boğaz > 25,4)': dict(propellant_type='apcp', chamber_diameter=100, grain_length=500, core_diameter=35, chamber_pressure=40),
    'Ø75 kndx': dict(propellant_type='kndx', chamber_diameter=75, grain_length=360, core_diameter=32, chamber_pressure=40),
    'Ø75 blue_thunder': dict(propellant_type='blue_thunder', chamber_diameter=75, grain_length=360, core_diameter=32, chamber_pressure=40),
}
SAYFA = {'nozzle_efficiency': 0.95, 'kinetic_efficiency': 0.97, 'combustion_efficiency': 0.95}
asil = sre.SolidRocketEngine._small_throat_particle_estimate
cik = {}
for ad, k in VAKA.items():
    satir = {}
    for yol, ov in (('motor', None), ('form_bos', {'combustion_efficiency': 0.95}), ('bugun_sayfa', SAYFA)):
        for durum in ('once', 'sonra'):
            sre.SolidRocketEngine._small_throat_particle_estimate = (lambda self, blok: None) if durum == 'once' else asil
            t = time.time()
            r = sre.SolidRocketEngine(grain_type='bates', overrides=ov, **k).calculate_performance()
            th = r['detailed_analysis']['performance_metrics']['theoretical_vs_actual_isp']['theoretical_isp']
            satir[f'{yol} {durum}'] = dict(isp=r['isp_sea_level'], oran=r['isp_sea_level'] / th, itki=r['average_thrust'], bogaz=r['throat_diameter'],
                                          pmax=max(r['thrust_curve']['pressure']), sure=r['burn_time'], uygulandi=r['two_phase_loss'].get('applied_to_isp'),
                                          verim=r['two_phase_loss'].get('applied_efficiency'), sure_s=time.time() - t)
    cik[ad] = satir
sre.SolidRocketEngine._small_throat_particle_estimate = asil
# Pencere sınırında süreklilik: aynı motor, boğaz 25,4 mm'nin iki yanında
sinir = {}
for d in (24.0, 25.3, 25.5, 27.0):
    m = sre.SolidRocketEngine(grain_type='bates', propellant_type='apcp', chamber_diameter=90, grain_length=400, core_diameter=35, chamber_pressure=40)
    m.pin_throat_area(3.141592653589793 / 4 * (d / 1000) ** 2)
    s = m._two_phase_module_estimate()
    sinir[str(d)] = dict(model=s['model'], kayip=s['loss_percent'])
cik['sinir_mm'] = sinir


def yv(o):
    if isinstance(o, dict):
        return {a: yv(b) for a, b in o.items()}
    return round(o, 5) if isinstance(o, float) else o


cik = yv(cik)
(KANIT / 'kucuk_bogaz.json').write_text(json.dumps(cik, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
for a, v in cik.items():
    if a == 'sinir_mm':
        print(a, v)
        continue
    print(a, 'boğaz', v['motor once']['bogaz'], '| motor Isp', v['motor once']['isp'], '->', v['motor sonra']['isp'], '| form boş oran', v['form_bos once']['oran'], '->',
          v['form_bos sonra']['oran'], '| sayfa', v['bugun_sayfa once']['oran'], '->', v['bugun_sayfa sonra']['oran'], '| pmax aynı', v['motor once']['pmax'] == v['motor sonra']['pmax'], v['motor sonra']['sure_s'])
