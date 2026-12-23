"""A11 kalem 2: damlacıklı nozulun sınaması (ön kayıt S1–S6). Çıktı: damla_nozul.json"""
import json
import math
from statistics import mean

from ortak import BATES, KANIT, KAPPA, kayit, kos
from hrma.analysis import two_phase_loss as tp

cik = {}
# --- S1: sınırlar ---------------------------------------------------------
B = dict(chamber_pressure_pa=80e5, chamber_temperature_k=1700.0, condensed_mass_fraction=0.44, throat_diameter_m=0.0126,
         expansion_ratio=11.0, gamma_gas=1.22, molecular_weight_gas=23.7, particle_density_kg_m3=1800.0,
         particle_specific_heat=tp.K2CO3_LIQUID_CP_J_KG_K, ambient_pressure_pa=1.01325e5, inlet_area_ratio=20.0)
kucuk = tp.solve_particle_nozzle(particle_diameter_um=0.02, **B)
buyuk = tp.solve_particle_nozzle(particle_diameter_um=1e5, **B)
# Donmuş damla sınırı: damla giriş hızında ve sıcaklığında kalır; gaz kendi γ'sıyla genleşir (giriş durumu denge karışımınınki).
b, g, rg = B['condensed_mass_fraction'], B['gamma_gas'], 8314.462618 / B['molecular_weight_gas']
gm, rm, _ = tp._equilibrium_mixture(b, g, rg, B['particle_specific_heat'])
mi = tp._isentropic_mach(B['inlet_area_ratio'], gm, False)
ti = B['chamber_temperature_k'] / (1 + 0.5 * (gm - 1) * mi * mi)
ui = mi * math.sqrt(gm * rm * ti)
pi_ = B['chamber_pressure_pa'] * (ti / B['chamber_temperature_k']) ** (gm / (gm - 1))
mg = ui / math.sqrt(g * rg * ti)
t0g = ti * (1 + 0.5 * (g - 1) * mg * mg)
p0g = pi_ * (t0g / ti) ** (g / (g - 1))
gaz = tp._no_lag_performance(p0g, t0g, g, rg, B['expansion_ratio'], 0.0)
isp_donmus = ((1 - b) * gaz['exit_velocity'] + b * ui
              + (gaz['exit_pressure_pa'] - B['ambient_pressure_pa']) * B['expansion_ratio'] / (p0g / gaz['c_star'] / (1 - b))) / 9.80665
cik['S1'] = dict(kucuk_sinir_kayip_yuzde=kucuk['isp_loss_pct'], buyuk_isp_s=buyuk['isp_lagged_s'], donmus_analitik_isp_s=isp_donmus,
                 buyuk_sapma_yuzde=100 * (buyuk['isp_lagged_s'] / isp_donmus - 1),
                 enerji_artigi=max(kucuk['energy_residual'], buyuk['energy_residual']))
cik['S1']['gecti'] = abs(kucuk['isp_loss_pct']) <= .5 and abs(cik['S1']['buyuk_sapma_yuzde']) <= .5 and cik['S1']['enerji_artigi'] <= 1e-5
# Ağ bağımsızlığı
cik['ag'] = {str(n): tp.solve_particle_nozzle(particle_diameter_um=3.0, stations=n, **B)['isp_loss_pct'] for n in (210, 420, 840)}
# --- S2: SP-8039 Şekil 7 koşulu ---------------------------------------------
sek7 = {}
for beta in (0.28, 0.30, 0.34, 0.38):
    al = tp.CONDENSED_PHASE_PROPERTIES['al2o3']
    # Karışım γ 1,13 / M(1/n) 29 (APCP CEA mertebesi; duyarlılık aşağıda)
    for gmix in (1.12, 1.15, 1.18):
        rmix = 8314.462618 / 29.0
        cpg = (gmix / (gmix - 1) * rmix - beta * al['specific_heat_j_kg_k']) / (1 - beta)
        mgaz = 29.0 * (1 - beta)
        ggaz = cpg / (cpg - 8314.462618 / mgaz)
        r = tp.solve_particle_nozzle(44.816e5, 3400.0, beta, 2.8, 2 * 0.4725 * 0.0254, 8.0, ggaz, mgaz, al['density_kg_m3'],
                                     al['specific_heat_j_kg_k'], ambient_pressure_pa=0.0)
        sek7[f'beta {beta} gamma {gmix}'] = round(r['isp_loss_pct'], 3)
cik['S2'] = dict(kayip_yuzde=sek7, kaynak_yuzde='3-5 (Şekil 7), metin: en çok 5, yaygın 1,5-2,5',
                 gecti=all(2 <= v <= 6 for v in sek7.values()))
# --- S3: BATES ----------------------------------------------------------------
bat = {}
for k in BATES:
    rec = kayit(k)
    if rec['propellants'].get('flame_temperature_k') is None:
        continue
    a, m, e, s = kos(rec)
    p = s['particle_nozzle']
    el = json.loads(json.dumps(rec['notes']))
    eisp = float(el.split('Isp verimi %')[1].split(' ')[0].rstrip(',;'))
    ecs = float(el.split('c* verimi %')[1].split(' ')[0].rstrip('.,;'))
    # Tablodaki c* verimi 1'i aşan koşu (E-1467 '100.6 ?') ayrıştırılamaz
    olc = eisp / ecs if ecs <= 100 else None
    bat[k] = dict(d_um=p['particle_diameter_um'], kayip=p['isp_loss_percent'], bant=p['isp_loss_band_percent'], cstar_pay=p['c_star_loss_percent'],
                  baginti_kayip=s['two_phase_loss']['two_phase_loss_pct'], olculen_nozul_verimi=olc, olculen_cstar_verimi=ecs / 100, olculen_isp_verimi=eisp / 100,
                  model_nozul_verimi=0.985 * (1 - p['isp_loss_percent'] / 100))
fark = [100 * (v['model_nozul_verimi'] - v['olculen_nozul_verimi']) for v in bat.values() if v['olculen_nozul_verimi']]
cik['S3'] = dict(kosu=bat, ortalama_fark_puan=mean(fark), en_buyuk_fark_puan=max(fark, key=abs), ortalama_kayip=mean(v['kayip'] for v in bat.values()),
                 gecti=abs(mean(fark)) <= 2)
# --- S4-S6: Kappa ---------------------------------------------------------------
kap = {}
for k in KAPPA:
    a, m, e, s = kos(kayit(k))
    p = s['particle_nozzle']
    isp0, olc = a['predictions']['isp'], a['measured_si']['isp']
    kap[k] = dict(isp_bugun=isp0, isp_olculen=olc, sapma_bugun=100 * (isp0 / olc - 1), d_um=p['particle_diameter_um'], kayip=p['isp_loss_percent'],
                  bant=p['isp_loss_band_percent'], cstar_pay=p['c_star_loss_percent'], cf_pay=p['thrust_coefficient_loss_percent'],
                  sapma_modelle=100 * (isp0 * (1 - p['isp_loss_percent'] / 100) / olc - 1),
                  sapma_bant=[100 * (isp0 * (1 - x / 100) / olc - 1) for x in p['isp_loss_band_percent']])
    kap[k]['_m'] = (m, s)
gereken = 100 * (1 - kap['kdx002']['isp_olculen'] / kap['kdx002']['isp_bugun'])
# S6: KDX-002'yi kapatan çap (tek kampanya) → KSB
import hrma.analysis.two_phase_loss as tpm


def kayip_carpanla(k, c):
    m, s = kap[k]['_m']
    eski = tpm.TwoPhaseLoss.HERMSEN_COEFF
    try:
        tpm.TwoPhaseLoss.HERMSEN_COEFF = eski * c
        return m._particle_nozzle_report(s['throat_diameter'] / 1000, s['expansion_ratio'])['isp_loss_percent']
    finally:
        tpm.TwoPhaseLoss.HERMSEN_COEFF = eski


lo, hi = 0.5, 40.0
for _ in range(30):
    mid = math.sqrt(lo * hi)
    if kayip_carpanla('kdx002', mid) < gereken:
        lo = mid
    else:
        hi = mid
carpan = math.sqrt(lo * hi)
s6 = {k: 100 * (kap[k]['isp_bugun'] * (1 - kayip_carpanla(k, carpan) / 100) / kap[k]['isp_olculen'] - 1) for k in ('ksb001', 'ksb002')}
for v in kap.values():
    v.pop('_m')
cik['S4_S5'] = dict(kosu=kap, S4_gecti=abs(kap['kdx002']['sapma_modelle']) <= 5,
                    S5_gecti=all(abs(kap[k]['sapma_modelle']) <= 10 for k in ('ksb001', 'ksb002')))
cik['S6'] = dict(gereken_kayip_kdx=gereken, cap_carpani=carpan, gereken_cap_um=carpan * kap['kdx002']['d_um'], ksb_sapma=s6,
                 gecti=all(abs(v) <= 10 for v in s6.values()))


def yuvarla(o):
    if isinstance(o, dict):
        return {k: yuvarla(v) for k, v in o.items()}
    if isinstance(o, list):
        return [yuvarla(v) for v in o]
    return round(o, 5) if isinstance(o, float) else o


cik = yuvarla(cik)
(KANIT / 'damla_nozul.json').write_text(json.dumps(cik, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
for k, v in cik.items():
    print(k, json.dumps(v, ensure_ascii=False))
