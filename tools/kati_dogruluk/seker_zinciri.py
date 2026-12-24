"""Kappa ateşlemeleri: bugünkü sayfa verim zinciri ⟷ kutular boş (Isp sapması %). Çıktı: seker_zinciri.json"""
import json

from ortak import KANIT, KAPPA, kayit, kos, sre

asil, cik = sre.SolidRocketEngine.__init__, {}
for ad, ov in (('bugunku_sayfa', dict(nozzle_efficiency=.95, kinetic_efficiency=.97, combustion_efficiency=.95)), ('kutular_bos', dict(combustion_efficiency=.95))):
    def yeni(self, *a, _ov=ov, **k):
        k['overrides'] = {**(k.get('overrides') or {}), **_ov}
        asil(self, *a, **k)
    sre.SolidRocketEngine.__init__ = yeni
    try:
        for k in KAPPA:
            a, _m, _e, _s = kos(kayit(k))
            cik.setdefault(k, {})[ad] = round(100 * (a['predictions']['isp'] / a['measured_si']['isp'] - 1), 2)
    finally:
        sre.SolidRocketEngine.__init__ = asil
(KANIT / 'seker_zinciri.json').write_text(json.dumps(cik, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
print(cik)
