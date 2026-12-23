"""Yanıt kıyası: taban motor dosyası ⟷ bu dal (yayımlanan sayı değişti mi?). Kullanım: python ... <taban solid_rocket_engine.py>"""
import importlib.util
import json
import sys

from ortak import KANIT, sre

spec = importlib.util.spec_from_file_location('sre_taban', sys.argv[1])
taban = importlib.util.module_from_spec(spec)
spec.loader.exec_module(taban)
VAKA = {
    'örnek KNDX Ø75 (sayfa verimleri)': (dict(grain_type='bates', propellant_type='kndx', chamber_diameter=75, grain_length=360, core_diameter=32, chamber_pressure=40),
                                          dict(nozzle_efficiency=.95, kinetic_efficiency=.97, combustion_efficiency=.95)),
    'apcp Ø98': (dict(grain_type='bates', propellant_type='apcp', chamber_diameter=98, grain_length=500, core_diameter=35, chamber_pressure=70), None),
    'apcp Ø98 6000 m': (dict(grain_type='bates', propellant_type='apcp', chamber_diameter=98, grain_length=500, core_diameter=35, chamber_pressure=70), dict(test_altitude=6000.0)),
    'pban Ø150 yıldız': (dict(grain_type='star', propellant_type='pban_ap_al', chamber_diameter=150, grain_length=700, core_diameter=50, chamber_pressure=50), None),
    'knsb Ø56': (dict(grain_type='bates', propellant_type='knsb', chamber_diameter=56, grain_length=386, core_diameter=19, chamber_pressure=60), None),
    'double_base Ø80': (dict(grain_type='bates', propellant_type='double_base', chamber_diameter=80, grain_length=300, core_diameter=30, chamber_pressure=60), None),
    'apcp Ø54 (boğaz < 25,4)': (dict(grain_type='bates', propellant_type='apcp', chamber_diameter=54, grain_length=250, core_diameter=20, chamber_pressure=50), None),
    'apcp Ø54 sayfa verimleri': (dict(grain_type='bates', propellant_type='apcp', chamber_diameter=54, grain_length=250, core_diameter=20, chamber_pressure=50),
                                  dict(nozzle_efficiency=.95, kinetic_efficiency=.97, combustion_efficiency=.95)),
}


def duz(o, y='', c=None):
    c = {} if c is None else c
    if isinstance(o, dict):
        for k, v in o.items():
            duz(v, f'{y}.{k}' if y else str(k), c)
    elif isinstance(o, (list, tuple)):
        for i, v in enumerate(o):
            duz(v, f'{y}[{i}]', c)
    else:
        c[y] = o
    return c


cik = {}
for ad, (k, ov) in VAKA.items():
    e = duz(taban.SolidRocketEngine(overrides=ov, **k).calculate_performance())
    y = duz(sre.SolidRocketEngine(overrides=ov, **k).calculate_performance())
    sayi = [a for a, v in e.items() if isinstance(v, (int, float)) and not isinstance(v, bool)]
    fark = [a for a in sayi if repr(e[a]) != repr(y.get(a))]
    baska = [a for a, v in e.items() if a not in sayi and repr(v) != repr(y.get(a))]
    cik[ad] = dict(sayi_alani=len(sayi), degisen_sayi=len(fark), degisen_baska=len(baska), yeni_alan=len(set(y) - set(e)), kayip_alan=len(set(e) - set(y)),
                   ornek={a: [e[a], y.get(a)] for a in ('isp_sea_level', 'average_thrust', 'total_impulse', 'burn_time', 'throat_diameter', 'propellant_mass')},
                   etki_suresi=y.get('action_time.action_time_s'), damla={a: y.get('particle_nozzle.' + a) for a in ('isp_loss_percent', 'isp_loss_band_percent[0]', 'isp_loss_band_percent[1]', 'particle_diameter_um')},
                   etki_bandi=[y.get('action_time.action_time_band_s[0]'), y.get('action_time.action_time_band_s[1]')], ilk_farklar=fark[:6], baska=baska[:4])
    print(ad, json.dumps(cik[ad], ensure_ascii=False, default=str))
(KANIT / 'taban_kiyas.json').write_text(json.dumps(cik, ensure_ascii=False, indent=1, default=str) + '\n', encoding='utf-8')
