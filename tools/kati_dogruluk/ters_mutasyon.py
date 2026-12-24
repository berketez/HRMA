"""Ters mutasyon: ağacın GEÇİCİ kopyasında ürün bozulur, bekçi kırmızı olmalı. Kullanım: python ... <kopya kök>  (kopyada hrma/ ve tests/ bulunur)"""
import json
import os
import subprocess
import sys
from pathlib import Path

KOPYA = Path(sys.argv[1]).resolve()
KOK = Path(__file__).resolve().parents[2]
assert KOPYA != KOK and 'scratchpad' in str(KOPYA), 'yalnız geçici kopyada'
M, T = 'hrma/engines/solid_rocket_engine.py', 'hrma/analysis/two_phase_loss.py'
A = 'hrma/validation/record_adapters.py'
D = 'tests/test_v310_kati_dogruluk.py'
BOZMA = [
    ('damla sıcaklık gecikmesi yok', T, "                e_t = exp(-dt / tau_t)\n", "                e_t = 0.0; tau_t = 0.0\n", D, 'donmus'),
    ('momentumda damla payı düşürüldü', T, "((u1 - u0) + phi * (up1 - up))", "((u1 - u0))", D, 'donmus or kucuk_damla or sekil7 or artar'),
    ('Stokes 18 → 1,8', T, "tau_v = rho_s * d * d / (18.0 * mu * f_d)", "tau_v = rho_s * d * d / (1.8 * mu * f_d)", D, 'sekil7 or surekli'),
    ('eşik %10 → %5', M, "SOLID_ACTION_TIME_PRESSURE_FRACTION = 0.10", "SOLID_ACTION_TIME_PRESSURE_FRACTION = 0.05", D, 'ayri_ve_bandi'),
    ('kuyruk hacmi yakıtsız', M, "        v1 = v0 + self._propellant_volume()\n        r_gas = R_UNIVERSAL / float(self.mw_exhaust)", "        v1 = v0\n        r_gas = 3 * R_UNIVERSAL / float(self.mw_exhaust)", D, 'ustel or bandi'),
    # Tür denetimi tek başına bozulunca kesir penceresi (%40) yine keser (eşdeğer bozma; ölçüldü): ikisi birlikte bozulur.
    ('KN-şeker kaybı Isp\'ye uygulanıyor', M, (("                or self._condensed_species_key() != 'al2o3'):", "                ):"),
                                               ("        if (len(ihlal) != 1 or not str(ihlal[0]).startswith('throat_diameter_m=')\n                or alt >= 0.0254):", "        if alt >= 0.0254:")),
     None, D, 'sayfa_yolu or kn_seker'),
    ('küçük boğaz yolu kapalı', M, "            durum = self._small_throat_particle_estimate(blok)", "            durum = None", D, 'kucuk_bogazda'),
    ('port akısı geri konmuyor', M, "            self.mass_flux = eski\n", "            pass\n", D, 'port_akisini'),
    ('deniz seviyesi itkisi tasarım ortamından', M, "float(total_impulse_sea_level / self._last_burn_time)", "float(self._last_total_impulse / self._last_burn_time)", D, 'irtifada'),
    ('etki süresi bayraksız skorlanıyor', A, '"action_time", []).append("in_sample")', '"action_time", [])', 'tests/test_v310_kati_kayit.py', 'in_sample'),
]
cik = []
ortam = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
for ad, dosya, a, b, test, k in BOZMA:
    p = KOPYA / dosya
    asil = (KOK / dosya).read_text(encoding='utf-8')
    yeni = asil
    for eski_m, yeni_m in (a if b is None else ((a, b),)):
        assert yeni.count(eski_m) == 1, (ad, yeni.count(eski_m))
        yeni = yeni.replace(eski_m, yeni_m)
    p.write_text(yeni, encoding='utf-8')
    try:
        r = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-x', '-p', 'no:cacheprovider', test, '-k', k], cwd=KOPYA, env=ortam, capture_output=True, text=True, timeout=240)
    finally:
        p.write_text(asil, encoding='utf-8')
    son = [s for s in r.stdout.splitlines() if 'passed' in s or 'failed' in s or 'error' in s][-1:]
    cik.append(dict(bozma=ad, kirmizi=r.returncode == 1, son=son))
    print(ad, 'KIRMIZI' if r.returncode == 1 else 'YEŞİL (bekçi kör)', son, flush=True)
(KOK / 'docs/scofield/raw/OH/V310/kati-dogruluk/ters_mutasyon.json').write_text(json.dumps(cik, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
print(sum(c['kirmizi'] for c in cik), '/', len(cik))
