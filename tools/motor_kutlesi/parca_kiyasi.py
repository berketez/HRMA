"""Yayımlanmış parça kütlesi ⟷ HRMA 3.0.7'nin aynı kalemi.

Kullanım: python tools/motor_kutlesi/parca_kiyasi.py OLCUM_13.json OLCUM_VEKIL.json CIKTI.json
"""
import json
import sys
from pathlib import Path

KOK = Path(__file__).resolve().parents[2]


def main():
    o = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    o.update(json.loads(Path(sys.argv[2]).read_text(encoding='utf-8')))
    d = json.loads((KOK / 'hrma/data/engine_mass_records.json').read_text(encoding='utf-8'))
    parca, out = {}, []
    for c in d['components']:
        ad = 'turbopump' if c['item'].startswith('turbopump') else c['item'].replace('_upper_bound', '')
        parca.setdefault((c['engine'], ad), []).append(c['mass_kg'])
    kuru = {e['id']: e['dry_mass_kg'] for e in d['engines']}
    for (motor, ad), m in sorted(parca.items()):
        cm = (o.get(motor) or {}).get('component_masses') or {}
        h = {'thrust_chamber': None if cm.get('nozzle_assembly') is None else cm['combustion_chamber'] + cm['nozzle_assembly'],
             'turbopump': cm.get('turbopump_assembly'), 'gimbal': None}[ad]
        if h == 8.0:       # pompa gücü yayımlanmadı: sabit pay tek başına kalmış
            h = None
        out.append({'motor': motor, 'kalem': ad, 'yayimlanan_kg': sum(m), 'hrma_kg': h, 'hata': None if h is None else h / sum(m) - 1})
    kalan = []
    for motor in sorted(kuru):
        bilinen = {ad: sum(m) for (e, ad), m in parca.items() if e == motor}
        if {'thrust_chamber', 'turbopump'} <= set(bilinen) or (motor == 'RS-27A'):
            tp = bilinen.get('turbopump') or sum(parca[('H-1', 'turbopump')])      # RS-27 pompası H-1 ailesinden
            artik = kuru[motor] - bilinen['thrust_chamber'] - tp - bilinen.get('gimbal', 0.0)
            kalan.append({'motor': motor, 'kuru_kg': kuru[motor], 'itki_odasi_kg': bilinen['thrust_chamber'], 'turbopompa_kg': tp, 'gimbal_kg': bilinen.get('gimbal'),
                          'kalan_kg': artik, 'hrma_hat_vana_kg': o[motor]['component_masses']['feed_system'], 'hata': o[motor]['component_masses']['feed_system'] / artik - 1})
    Path(sys.argv[3]).write_text(json.dumps({'parcalar': out, 'kalan': kalan}, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    for r in out + kalan:
        print({k: (round(v, 2) if isinstance(v, float) else v) for k, v in r.items()})


if __name__ == '__main__':
    main()
