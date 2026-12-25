"""A11 kalem 5: erozif varsayılan (R1) ve kuyruk/kalan tane. Çıktı: erozif_kuyruk.json"""
import json

import numpy as np

from ortak import BATES, KANIT, KAPPA, kayit, kos, sre

cik = {'R1': {}}
rec = kayit('kdx002')
e = rec['measured']['chamber_pressure_curve_mpa']
olc = lambda t: float(np.interp(t, e['time_s'], e['value']))
cik['R1']['olculen'] = dict(P02_P08=olc(0.2) / olc(0.8), P_tepe_mpa=max(e['value']), P035_P08=olc(0.35) / olc(0.8))
asil = sre.SolidRocketEngine.calculate_performance
for ad, kat in (('sifir', 0.0), ('tablo', None), ('bes_kat', 5.0)):
    def sar(self, *a, _k=kat, **k):
        if _k is not None:
            self.erosive_burning_coeff = self.erosive_burning_coeff * _k
        return asil(self, *a, **k)
    sre.SolidRocketEngine.calculate_performance = sar
    try:
        satir = {}
        for kim in ('kdx002', 'ksb002', 'e1453', 'e1473', 'e1490'):
            a, m, c, s = kos(kayit(kim))
            p = lambda t: float(np.interp(t, c['time'], c['pressure'])) / 10
            satir[kim] = dict(tb=float(c['time'][-1]), P_tepe_mpa=float(c['pressure'].max()) / 10, G_bas=float(c['mass_flux'][0]), isp=a['predictions']['isp'],
                              erozif_carpan_bas=float(c['erosive_factor'][0]))
            if kim == 'kdx002':
                satir[kim].update(P02_P08=p(0.2) / p(0.8), P035_P08=p(0.35) / p(0.8))
        cik['R1'][ad] = satir
    finally:
        sre.SolidRocketEngine.calculate_performance = asil
# Kalan tane: ölçülen harcanmayan itici (yüklenen − harcanan) ⟷ HRMA (0)
kal = {}
for k in BATES:
    r = kayit(k)
    y, h = r['inputs']['propellant_mass_kg'], r['measured']['propellant_mass_expended_kg']
    kal[k] = 100 * (y - h) / y
cik['kalan_kutle_yuzde'] = dict(kosu=kal, ortalama=float(np.mean(list(kal.values()))), not_='harcanan kütle astar/cüruf tartımını içerir; HRMA kalan tane 0 varsayar (BATES)')


def yv(o):
    if isinstance(o, dict):
        return {k: yv(v) for k, v in o.items()}
    return round(o, 4) if isinstance(o, float) else o


cik = yv(cik)
(KANIT / 'erozif_kuyruk.json').write_text(json.dumps(cik, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
for k, v in cik['R1'].items():
    print(k, v)
print(cik['kalan_kutle_yuzde'])
