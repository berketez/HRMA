"""Çizilen nozul neden ağır: dış kabuk (closeout) kalınlığının payı.

Kullanım: python tools/motor_kutlesi/kabuk_payi.py CIKTI.json
Aynı motor, yalnız ``closeout_thickness`` girdisi değiştirilerek koşulur (``None``: 3.0.7'nin kendi boyutlandırması). Soğutma yayım kapısı ölçümde açıktır.
"""
import json
import re
import sys
from pathlib import Path

CIKTI = Path(sys.argv[1]).resolve()
sys.argv = [sys.argv[0], str(CIKTI), '--kapi-acik']
sys.path.insert(0, str(Path(__file__).resolve().parent))
import bugun_olc as b  # noqa: E402

DURUM = [('LE-7', None), ('LE-7', 2.0), ('RS-27A', None), ('RS-27A', 2.0)]


def main():
    d = json.loads((b.KOK / 'hrma/data/engine_mass_records.json').read_text(encoding='utf-8'))
    motor = {m['id']: m for m in d['engines']}
    yay = {c['engine']: c['mass_kg'] for c in d['components'] if c['item'] == 'thrust_chamber'}
    istemci, s = b.app.test_client(), []
    for ad, t in DURUM:
        g = b.govde(motor[ad])
        if t is not None:
            g['closeout_thickness'] = t
        with b.contextlib.redirect_stdout(b.io.StringIO()), b.contextlib.redirect_stderr(b.io.StringIO()):
            r = istemci.post('/calculate_liquid', json=g, headers={'X-Requested-With': 'test'})
        j = r.get_json(silent=True) or {}
        cm = (j.get('component_sizing') or {}).get('component_masses') or {}
        kat = ((j.get('structural_analysis') or {}).get('chamber_structure') or {}).get('wall_layers') or []
        co = next((k for k in kat if k.get('role') == 'closeout'), {})
        s.append({'motor': ad, 'girdi_kabuk_mm': t, 'http': r.status_code, 'kabuk_mm': co.get('thickness_mm'), 'kabuk_guvenlik': co.get('safety_factor'),
                  'kabuk_dayanak': re.sub(r'\\s+', ' ', str(co.get('radius_basis') or ''))[:200], 'hazne_kg': cm.get('combustion_chamber'), 'nozul_kg': cm.get('nozzle_assembly'),
                  'yayimlanan_itki_odasi_kg': yay[ad], 'hata': str(j.get('error'))[:200] if r.status_code != 200 else None,
                  'katman_alanlari': sorted(co)[:40]})
        print({k: v for k, v in s[-1].items() if k != 'katman_alanlari'}, flush=True)
        CIKTI.write_text(json.dumps(s, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
