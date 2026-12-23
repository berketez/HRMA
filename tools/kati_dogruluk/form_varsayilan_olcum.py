"""A11 kalem 3: katı sayfası verim varsayılanları — bugün ⟷ kaynaklı zincir. Çıktı: form_varsayilan.json

Kullanım: python tools/kati_dogruluk/form_varsayilan_olcum.py <kati_L*.json dizini>
"""
import json
import os
import sys
from statistics import mean, median

os.environ.setdefault('HRMA_HEADLESS', '1')
from ortak import BATES, KANIT, kayit, kos  # noqa: E402

dizin = sys.argv[1]
from hrma.app import app  # noqa: E402
app.config['TESTING'] = True
ist = app.test_client()
KALDIR = ('nozzle_efficiency', 'cf_efficiency', 'kinetic_efficiency')  # cf_efficiency dolu kalırsa tablo verimi ve iki faz tahmini devreye girmez


def kos_uc(govde):
    j = ist.post('/calculate_solid', json=govde).get_json()
    t = j['detailed_analysis']['performance_metrics']['theoretical_vs_actual_isp']
    return dict(isp_sl=j['isp_sea_level'], isp_vac=j['isp_vacuum'], itki_ort=j['average_thrust'], impuls=j['total_impulse'], tepe_itki=j['max_thrust'],
                bogaz_mm=j['throat_diameter'], itici_kg=j['propellant_mass'], sure=j['burn_time'], kuramsal=t['theoretical_isp'],
                oran=j['isp_sea_level'] / t['theoretical_isp'], iki_faz=j['two_phase_loss'].get('two_phase_correction_status'),
                iki_faz_kayip=j['delivered_performance_basis']['two_phase_loss'].get('applied_loss_percent'))


cik = {'vaka': {}}
for i in (1, 2, 3, 4, 5):
    v = json.load(open(os.path.join(dizin, f'kati_L{i}.json'), encoding='utf-8'))
    g = dict([a for a in v['adimlar'] if 'calculate_solid' in json.dumps(a, ensure_ascii=False)[:400]][0]['govde'])
    once, sonra = kos_uc(g), kos_uc({k: x for k, x in g.items() if k not in KALDIR})
    cik['vaka'][f'kati_L{i}'] = dict(itici=g.get('propellant_type'), form={k: g.get(k) for k in (*KALDIR, 'combustion_efficiency')}, once=once, sonra=sonra,
                                     degisim_yuzde={k: 100 * (sonra[k] / once[k] - 1) for k in ('isp_sl', 'isp_vac', 'itki_ort', 'impuls', 'tepe_itki', 'bogaz_mm', 'itici_kg', 'sure')})
# F2: c* verimi, F3: bırak-bir-itici
ver = {}
for k in BATES:
    n = kayit(k)
    m, not_ = n['measured'], n['notes']
    ver[k] = dict(itici=n['propellants']['propellant'].split(' — ')[0], isp=float(not_.split('Isp verimi %')[1].split(' ')[0].rstrip(',;')) / 100,
                  cstar=m.get('eta_c_star'))
cs = [v['cstar'] for v in ver.values() if v['cstar']]
cik['F2'] = dict(cstar_ortalama=mean(cs), n=len(cs), gecti=abs(mean(cs) - 0.95) <= 0.01)
isp = [v['isp'] for v in ver.values()]
# Yeni zincir BATES ölçeğinde: yanma verimi, tutulmayan iticilerin c* veriminden; nozul 0,985; iki faz = koşunun kendi tahmini
sat = {}
for k in BATES:
    rec = kayit(k)
    if rec['propellants'].get('flame_temperature_k') is None:
        continue
    a, mo, e, s = kos(rec)
    eta = mean(v['cstar'] for v in ver.values() if v['cstar'] and v['itici'] != ver[k]['itici'])
    lf = s['two_phase_loss']['two_phase_loss_pct']
    # c* verimi basıncı da düşürür: burada yalnız verim zinciri kıyaslanır (Isp verimi, tablo tanımı)
    sat[k] = dict(olculen=ver[k]['isp'], yeni=eta * 0.985 * (1 - lf / 100), bugun_sayfa=0.95 * 0.97 * 0.95, eta_disarida=eta)
cik['F3'] = dict(kosu=sat, mah_yeni_puan=100 * mean(abs(v['yeni'] - v['olculen']) for v in sat.values()),
                 mah_bugun_puan=100 * mean(abs(v['bugun_sayfa'] - v['olculen']) for v in sat.values()),
                 yanlilik_yeni=100 * mean(v['yeni'] - v['olculen'] for v in sat.values()),
                 yanlilik_bugun=100 * mean(v['bugun_sayfa'] - v['olculen'] for v in sat.values()))
cik['F3']['gecti'] = cik['F3']['mah_yeni_puan'] < cik['F3']['mah_bugun_puan']
al = [cik['vaka'][f'kati_L{i}']['sonra']['oran'] for i in (2, 3, 4, 5)]
cik['F1'] = dict(oranlar=al, gecti=all(0.890 <= x <= 0.910 for x in al))
cik['bates_isp_verimi'] = dict(ortalama=mean(isp), ortanca=median(isp), en_az=min(isp), en_cok=max(isp), n=len(isp))


def yv(o):
    if isinstance(o, dict):
        return {k: yv(v) for k, v in o.items()}
    if isinstance(o, list):
        return [yv(v) for v in o]
    return round(o, 5) if isinstance(o, float) else o


cik = yv(cik)
(KANIT / 'form_varsayilan.json').write_text(json.dumps(cik, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
for k, v in cik['vaka'].items():
    print(k, v['itici'], v['form'], 'oran', v['once']['oran'], '->', v['sonra']['oran'], 'Isp', v['once']['isp_sl'], '->', v['sonra']['isp_sl'], v['degisim_yuzde'], v['sonra']['iki_faz'], v['sonra']['iki_faz_kayip'])
print(cik['F1'], cik['F2'], cik['bates_isp_verimi']); print({k: v for k, v in cik['F3'].items() if k != 'kosu'})
