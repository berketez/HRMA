"""A11 EK (ön kaydı YOK, sonradan): gecikmenin c* payı basınca verilirse BATES sapmaları ne olur? Çıktı: cstar_payi_ek.json

Bugün iki faz kaybı yalnız itki katsayısına girer. Akış çözümü kaybın c*'a (debiye) düştüğünü, C_F'nin ise arttığını söyler.
Deney: teorik c* × (1 − c* payı), itki katsayısı × (1 − C_F payı) ⟷ bugünkü zincir. Ayar yok.
"""
import copy
import json
from statistics import mean

from ortak import BATES, KANIT, kayit, kos

sat = {}
for k in BATES:
    rec = kayit(k)
    if rec['propellants'].get('flame_temperature_k') is None:
        continue
    a, m, e, s = kos(rec)
    p = s['particle_nozzle']
    yeni = copy.deepcopy(rec)
    yeni['propellants']['c_star_theoretical_mps'] *= 1 - p['c_star_loss_percent'] / 100
    b, m2, e2, s2 = kos(yeni)
    bag = s2['two_phase_loss']['two_phase_loss_pct'] / 100
    kat = (1 - p['thrust_coefficient_loss_percent'] / 100) / (1 - bag)   # bağıntı çarpanını çıkar, C_F payını koy
    f = lambda r, ad: 100 * (r['predictions'][ad] / r['measured_si'][ad] - 1)
    sat[k] = dict(P_ort=[f(a, 'chamber_pressure_avg'), f(b, 'chamber_pressure_avg')], P_tepe=[f(a, 'chamber_pressure_peak'), f(b, 'chamber_pressure_peak')],
                  sure_web=[f(a, 'web_burn_time'), f(b, 'web_burn_time')],
                  isp=[f(a, 'isp'), 100 * (b['predictions']['isp'] * kat / b['measured_si']['isp'] - 1)],
                  cstar_verimi=[1.0, 1 - p['c_star_loss_percent'] / 100, rec['measured'].get('eta_c_star')])
oz = {ad: dict(bugun_ort=mean(v[ad][0] for v in sat.values()), deney_ort=mean(v[ad][1] for v in sat.values()),
               bugun_mah=mean(abs(v[ad][0]) for v in sat.values()), deney_mah=mean(abs(v[ad][1]) for v in sat.values()))
      for ad in ('P_ort', 'P_tepe', 'sure_web', 'isp')}
yv = lambda o: {k: yv(v) for k, v in o.items()} if isinstance(o, dict) else [yv(x) for x in o] if isinstance(o, list) else round(o, 3) if isinstance(o, float) else o
(KANIT / 'cstar_payi_ek.json').write_text(json.dumps(yv(dict(on_kayitli=False, ozet=oz, kosu=sat)), ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
for a, v in yv(oz).items():
    print(a, v)
for a, v in yv(sat).items():
    print(a, v)
