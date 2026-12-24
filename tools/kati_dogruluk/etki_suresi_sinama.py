"""A11 kalem 1: etki süresi modelinin sınaması (ön kayıt E1–E4). Çıktı: etki_suresi.json"""
import json
import re
from statistics import mean, median

import numpy as np

from ortak import BATES, KANIT, kayit, kos, tamamla_an59

IZGARA = [i * 0.0025 for i in range(0, 81)]


def ara(xs, ys, y):
    for a, b, c, d in zip(xs, xs[1:], ys, ys[1:]):
        if (c - y) * (d - y) <= 0 and c != d:
            return a + (y - c) / (d - c) * (b - a)
    return None


koşu = {}
for k in BATES:
    rec = kayit(k)
    m = rec['measured']
    _a, motor, egri, _s = kos(tamamla_an59(rec))
    n = re.findall(r'∫P dt \(t_b\) ([\d.]+) N·s/cm², \(t_a\) ([\d.]+)', rec['notes'])[0]
    tarama = [motor._action_time_model(egri, d) for d in IZGARA]
    t_web = float(egri['time'][-1])
    # Kuyruk süresi (ölçülen) t_a - t_b ⟷ model: diz → %10 eşiği
    sure = [x['tail_off_duration_s'] for x in tarama]
    olc = m['action_time_s'] - m['web_burn_time_s']
    koşu[k] = dict(
        itici=rec['propellants']['propellant'].split(' — ')[0], tb=m['web_burn_time_s'], ta=m['action_time_s'],
        oran_olculen=m['action_time_s'] / m['web_burn_time_s'], kuyruk_olculen_s=olc,
        kuyruk_bosalma_s=sure[0], delta_en_iyi=ara(IZGARA, sure, olc),
        dI_olculen_bar_s=(float(n[1]) - float(n[0])) / 10.0, web_model_s=t_web, _t=tarama)

iticiler = sorted({v['itici'] for v in koşu.values()})
for it in iticiler:
    d = median(v['delta_en_iyi'] for v in koşu.values() if v['itici'] != it)
    for v in koşu.values():
        if v['itici'] == it:
            i = min(range(len(IZGARA)), key=lambda j: abs(IZGARA[j] - d))
            x = v['_t'][i]
            v['delta_disarida'] = d
            # Oran: ölçülen dizden eşiğe / ölçülen t_b ile eş tanım (model dizinden model eşiğine)
            v['oran_model'] = x['action_time_s'] / x['knee_time_s']
            v['oran_sapma_yuzde'] = 100 * (v['oran_model'] / v['oran_olculen'] - 1)
            v['dI_model_bar_s'] = x['tail_off_pressure_integral_bar_s']
            v['dI_sapma_yuzde'] = 100 * (v['dI_model_bar_s'] / v['dI_olculen_bar_s'] - 1)

ortanca = median(v['delta_en_iyi'] for v in koşu.values())
# KDX-002: ölçülen basınç eğrisi, %10 eşiği
rec = kayit('kdx002')
c = rec['measured']['chamber_pressure_curve_mpa']
t, p = np.array(c['time_s']), np.array(c['value'])
es = 0.1 * p.max()
yuk = float(np.interp(es, p[:3], t[:3]))
son = max(i for i in range(len(p)) if p[i] >= es)
in_ = float(t[son] + (p[son] - es) / (p[son] - p[son + 1]) * (t[son + 1] - t[son]))
olc_ta = in_ - yuk
_a, motor, egri, _s = kos(rec)
tar = [motor._action_time_model(egri, d)['action_time_s'] for d in IZGARA]
kdx = dict(olculen_ta_s=olc_ta, model_ta_s=motor._action_time_model(egri, ortanca)['action_time_s'],
           model_ta_bosalma_s=tar[0], web_model_s=float(egri['time'][-1]), delta_en_iyi=ara(IZGARA, tar, olc_ta))
kdx['sapma_yuzde'] = 100 * (kdx['model_ta_s'] / olc_ta - 1)
kdx['web_sapma_yuzde'] = 100 * (kdx['web_model_s'] / olc_ta - 1)
tablo = {k: {a: (round(b, 4) if isinstance(b, float) else b) for a, b in v.items() if a != '_t'} for k, v in koşu.items()}
osap = [abs(v['oran_sapma_yuzde']) for v in koşu.values()]
isap = [abs(v['dI_sapma_yuzde']) for v in koşu.values()]
ozet = dict(
    delta_ortanca=round(ortanca, 4), delta_en_kucuk=round(min(v['delta_en_iyi'] for v in koşu.values()), 4),
    delta_en_buyuk_bates=round(max(v['delta_en_iyi'] for v in koşu.values()), 4),
    E1_bosalma_asmiyor=all(v['kuyruk_bosalma_s'] <= v['kuyruk_olculen_s'] for v in koşu.values()),
    E2_ortalama=round(mean(osap), 2), E2_en_cok=round(max(osap), 2), E2_gecti=mean(osap) <= 2 and max(osap) <= 4,
    oransiz_ortalama=round(mean(abs(100 * (1 / v['oran_olculen'] - 1)) for v in koşu.values()), 2),
    E3_ortalama=round(mean(isap), 1), E3_gecti=mean(isap) <= 35,
    E4_sapma=round(kdx['sapma_yuzde'], 2), E4_gecti=abs(kdx['sapma_yuzde']) <= 5)
# Sabit oran tabanı: tutulmayan iticilerin ölçülen etki/web oranı ortancası (fizik yok)
sab = [100 * (median(w['oran_olculen'] for w in koşu.values() if w['itici'] != v['itici']) / v['oran_olculen'] - 1) for v in koşu.values()]
ozet['sabit_oran_tabani_ortalama'], ozet['sabit_oran_tabani_en_cok'] = round(mean(map(abs, sab)), 2), round(max(map(abs, sab)), 2)
(KANIT / 'etki_suresi.json').write_text(json.dumps(dict(ozet=ozet, kdx002={a: round(b, 4) for a, b in kdx.items()}, kosu=tablo),
                                                   ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
for k, v in tablo.items():
    print(k, v)
print(kdx)
print(ozet)
