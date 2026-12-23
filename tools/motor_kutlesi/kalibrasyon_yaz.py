"""Ölçülen HRMA yanıtlarından kalibrasyon satırlarını kayda işler (``calibration.rows``).

Kullanım: python tools/motor_kutlesi/kalibrasyon_yaz.py BUGUN.json
Satır yalnız HRMA'nın itki odası kütlesini VE iki pompa gücünü yayımladığı motorlarda oluşur; ötekiler adıyla ``skipped`` altında durur.
"""
import json
import sys
from pathlib import Path

KOK = Path(__file__).resolve().parents[2]
KAYIT = KOK / 'hrma/data/engine_mass_records.json'
#: Uydurmaya girmeyen motorlar (bugun_olc.py'nin ilk koşusunda görülen ret nedenleri).
KAPANMADI = 'HRMA 3.0.7 closes no expander cycle here; kept as an outside exam with a gas generator proxy'
ATLANAN = {'LE-5A': KAPANMADI, 'LE-5B-2': KAPANMADI, 'LE-9': KAPANMADI, 'RL10A-3': KAPANMADI, 'RL10A-4-2': KAPANMADI, 'RL10B-2': KAPANMADI,
           'J-2': 'HRMA 3.0.7 published no pump power (cycle not solved)',
           'MA-5A sustainer': 'HRMA 3.0.7 refused the request: area ratio 25 separates at sea level (Summerfield)'}


def satir(m, s):
    cm = s.get('component_masses') or {}
    pw = s.get('pump_power_kw') or {}
    oda = [cm.get('combustion_chamber'), cm.get('nozzle_assembly')]
    if s.get('http') != 200:
        return None, f"HRMA 3.0.7 refused the request: {s.get('error')}"
    if None in oda:
        return None, 'HRMA 3.0.7 published no chamber or nozzle mass (cycle not closed)'
    if not pw.get('oxidizer_pump') or not pw.get('fuel_pump'):
        return None, 'HRMA 3.0.7 published no pump power'
    q = s['oxidizer_flow'] / s['oxidizer_density'] + s['fuel_flow'] / s['fuel_density']
    return {'engine': m['id'], 'family': m['family'], 'fuel': m['fuel'], 'dry_mass_kg': m['dry_mass_kg'],
            'drawn_thrust_chamber_kg': round(sum(oda), 4), 'oxidizer_pump_w': round(pw['oxidizer_pump'] * 1e3, 1),
            'fuel_pump_w': round(pw['fuel_pump'] * 1e3, 1), 'oxidizer_pump_rpm': round(s['pump_speed_rpm']['oxidizer_pump'], 2),
            'fuel_pump_rpm': round(s['pump_speed_rpm']['fuel_pump'], 2), 'volume_flow_m3_s': round(q, 8),
            'mass_flow_kg_s': round(s['total_mass_flow'], 5), 'thrust_vacuum_n': round(s['thrust_vacuum'], 1)}, None


def main():
    bugun = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    d = json.loads(KAYIT.read_text(encoding='utf-8'))
    rows, skipped = [], []
    for m in d['engines']:
        r, neden = satir(m, bugun[m['id']]) if m['id'] in bugun else (None, None)
        rows.append(r) if r else skipped.append({'engine': m['id'], 'reason': neden or ATLANAN[m['id']]})
    d['calibration'] = {'basis': 'HRMA 3.0.7 POST /calculate_liquid with the published thrust, chamber pressure, area ratio, mixture ratio and '
                                 'cycle: drawn chamber + nozzle mass and pump shaft powers (tools/motor_kutlesi/bugun_olc.py)',
                        'rows': rows, 'skipped': skipped}
    KAYIT.write_text(json.dumps(d, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print(len(rows), 'satır;', 'atlanan', [s['engine'] for s in skipped])


if __name__ == '__main__':
    main()
