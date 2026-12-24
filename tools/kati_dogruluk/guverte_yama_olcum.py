"""A11 kalem 6a: güverte cidar yamasının ucta ölçümü. Kullanım: python ... <app.py yolu> <etiket>  (çıktı: guverte_yama.json'a eklenir)"""
import importlib.util
import json
import os
import sys

os.environ.setdefault('HRMA_HEADLESS', '1')
from ortak import KANIT  # noqa: E402

spec = importlib.util.spec_from_file_location('hrma.app', sys.argv[1])
mod = importlib.util.module_from_spec(spec)
sys.modules['hrma.app'] = mod
spec.loader.exec_module(mod)
mod.app.config['TESTING'] = True
c = mod.app.test_client()
sonuc = {}
for sf in (1.25, 2.5):
    j = c.post('/analyze_structural_safety', json=dict(chamber_pressure=70, chamber_diameter=0.104, chamber_length=0.6, throat_diameter=0.0365, material='aluminum_6061',
                                                       safety_factor=sf, burn_time=5, motor_type='solid')).get_json()
    duz = {}

    def gez(o, y=''):
        if isinstance(o, dict):
            for k, v in o.items():
                gez(v, f'{y}.{k}' if y else k)
        elif isinstance(o, (int, float, str)) and not isinstance(o, bool):
            duz[y] = o
    gez(j)
    sonuc[f'EK {sf}'] = duz
yol = KANIT / 'guverte_yama.json'
hepsi = json.loads(yol.read_text(encoding='utf-8')) if yol.exists() else {}
hepsi[sys.argv[2]] = sonuc
if {'once', 'sonra'} <= set(hepsi):
    hepsi['fark'] = {ek: {k: [v, hepsi['sonra'][ek].get(k)] for k, v in hepsi['once'][ek].items()
                          if hepsi['sonra'][ek].get(k) != v and isinstance(v, (int, float))} for ek in hepsi['once']}
    hepsi = {'fark': hepsi['fark'], 'durum': {t: {ek: {k: v for k, v in hepsi[t][ek].items() if k.endswith(('status', 'risk_level', 'minimum_thickness'))} for ek in hepsi[t]}
                                              for t in ('once', 'sonra')}}
yol.write_text(json.dumps(hepsi, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
print(json.dumps(hepsi, ensure_ascii=False)[:3500] if 'fark' in hepsi else 'yazıldı')
