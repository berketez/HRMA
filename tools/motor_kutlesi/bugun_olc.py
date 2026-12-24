"""Bugünkü (3.0.7) motor kütlesini yayımlanmış motorlarda ölçer: POST /calculate_liquid.

Kullanım: python tools/motor_kutlesi/bugun_olc.py CIKTI.json [--kapi-acik] [--cevrim-vekili] [motor adı ...]
--kapi-acik     soğutma devresi çözülemediği için YAYIMLANMAYAN kütleler de okunur (yalnız bu ölçümde; ürün onları göstermez).
--kabuk-mm=2     dış kabuk kalınlığı girdi olarak verilir (keşif; dayanım sağlamaz, yalnız kütle payını gösterir).
--cevrim-vekili çevrimi 3.0.7'de kapanmayan genleştiricili motorlar gaz jeneratörüyle koşulur (yalnız sınav kümesi; uydurmaya girmez).
Ürün koduna yazmaz. Her motor tek istek; itki kaydın tasarım ortamında (vakum ya da deniz seviyesi) verilir.
"""
import contextlib
import io
import json
import os
import sys
import time
from pathlib import Path

os.environ['BROWSER'] = 'echo'
KOK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KOK))
CIKTI = Path(sys.argv[1]).resolve()
os.environ.setdefault('HRMA_PROJECTS_DIR', str(CIKTI.parent / 'projeler'))
Path(os.environ['HRMA_PROJECTS_DIR']).mkdir(parents=True, exist_ok=True)
from hrma.app import app  # noqa: E402
from hrma.engines.liquid_rocket_engine import LiquidRocketEngine  # noqa: E402

KAPI_ACIK, VEKIL = '--kapi-acik' in sys.argv, '--cevrim-vekili' in sys.argv
KABUK_MM = next((float(a.split('=')[1]) for a in sys.argv if a.startswith('--kabuk-mm=')), None)
ADLAR = [a for a in sys.argv[2:] if not a.startswith('--')]
if KAPI_ACIK:
    LiquidRocketEngine._cooling_circuit_publication_gate = lambda self, results: None

TEKIL = ('thrust', 'thrust_vacuum', 'isp_vacuum', 'total_mass_flow', 'oxidizer_flow', 'fuel_flow', 'oxidizer_density',
         'fuel_density', 'throat_diameter_mm', 'exit_diameter_mm', 'chamber_diameter_mm', 'chamber_pressure',
         'expansion_ratio', 'engine_mass_estimate', 'cooling_type')


def govde(m):
    g = {'fuel_type': m['fuel'], 'oxidizer_type': m['oxidizer'], 'engine_cycle': m['cycle'], 'thrust': m['thrust_n'],
         'chamber_pressure': m['chamber_pressure_pa'] / 1e5, 'mixture_ratio': m['mixture_ratio'],
         'nozzle_expansion_ratio': m['expansion_ratio'], 'design_ambient_mode': m['design_ambient']}
    if m.get('preburner'):
        g['preburner_type'] = m['preburner']
    return g


def ozet(j):
    cs = j.get('component_sizing') or {}
    return dict({k: j.get(k) for k in TEKIL}, component_masses=cs.get('component_masses'), mass_method=cs.get('mass_method'),
                pump_power_kw={k: (((j.get('detailed_feed_system') or {}).get('turbopump_analysis') or {}).get(k) or {}).get('design_power')
                               for k in ('oxidizer_pump', 'fuel_pump')},
                pump_speed_rpm={k: (((j.get('detailed_feed_system') or {}).get('turbopump_analysis') or {}).get(k) or {}).get('rotational_speed')
                                for k in ('oxidizer_pump', 'fuel_pump')})


def main():
    kayit = json.loads((KOK / 'hrma/data/engine_mass_records.json').read_text(encoding='utf-8'))
    sonuc = json.loads(CIKTI.read_text(encoding='utf-8')) if CIKTI.exists() else {}
    istemci = app.test_client()
    for m in kayit['engines']:
        if m['id'] in sonuc or (ADLAR and m['id'] not in ADLAR):
            continue
        t = time.time()
        g = govde(m)
        if VEKIL:
            g['engine_cycle'] = 'gas_generator'
        if KABUK_MM is not None:
            g['closeout_thickness'] = KABUK_MM
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            r = istemci.post('/calculate_liquid', json=g, headers={'X-Requested-With': 'test'})
        j = r.get_json(silent=True) or {}
        s = {'http': r.status_code, 'cooling_gate_open': KAPI_ACIK, 'proxy_cycle': VEKIL, 'request': g, 'seconds': round(time.time() - t, 1)}
        s.update(ozet(j) if r.status_code == 200 else {'error': j.get('error'), 'message': str(j.get('message'))[:600]})
        sonuc[m['id']] = s
        CIKTI.write_text(json.dumps(sonuc, ensure_ascii=False, indent=1), encoding='utf-8')
        print(m['id'], r.status_code, s['seconds'], 's', (s.get('component_masses') or {}).get('total_dry_mass'), m['dry_mass_kg'], flush=True)
    print('BITTI')


if __name__ == '__main__':
    main()
