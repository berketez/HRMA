"""Örnek katı motor (examples/Example Solid KNDX BATES 75mm) uçtan: yeni bloklar. Çıktı: ornek_motor.json"""
import json
import os

os.environ.setdefault('HRMA_HEADLESS', '1')
from ortak import KANIT, KOK  # noqa: E402
from hrma.app import app  # noqa: E402

app.config['TESTING'] = True
d = json.loads((KOK / 'examples' / 'Example Solid KNDX BATES 75mm.hrma').read_text(encoding='utf-8'))
# Katalog kipindeki termokimya/katsayı kutuları sayfadan GÖNDERİLMEZ (solid.html termo(), katsayi()); boş alan da gitmez.
GITMEZ = {'flame_temp', 'molecular_weight', 'gamma', 'char_velocity', 'erosive_k', 'temp_coeff', 'burn_rate_a', 'burn_rate_n', 'yield_strength'}
g = {k: v for k, v in d['inputs']['fields'].items() if v != '' and k not in GITMEZ and not k.endswith(('_source', '_filter', '_goal')) and not k.startswith(('traj_', 'mc_', 'grainfea'))}
j = app.test_client().post('/calculate_solid', json=g).get_json()
eski = json.load(open('/Users/apple/HRMA-calisma/2026-12-22/veri/solid.json'))
alan = ('isp_sea_level', 'average_thrust', 'total_impulse', 'burn_time', 'throat_diameter', 'propellant_mass')
o = dict(kiyas={a: [eski.get(a), j.get(a)] for a in alan}, action_time=j.get('action_time'), particle_nozzle=j.get('particle_nozzle'),
         design_ambient={k: v for k, v in j['design_ambient'].items() if 'sea_level' in k or 'fields' in k})
(KANIT / 'ornek_motor.json').write_text(json.dumps(o, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
print(json.dumps(o['kiyas']))
print({k: v for k, v in (o['action_time'] or {}).items() if isinstance(v, (int, float, list))})
print({k: v for k, v in (o['particle_nozzle'] or {}).items() if isinstance(v, (int, float, list))})
