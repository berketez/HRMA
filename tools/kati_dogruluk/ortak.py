"""A11 ölçüm betiklerinin ortak yardımcısı: kaydı ürün adaptörüyle koşar, motoru ve eğriyi yakalar."""
import json
import sys
from pathlib import Path

KOK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KOK))
DB = KOK / 'hrma' / 'data' / 'validation_records' / 'solid'
KANIT = KOK / 'docs' / 'scofield' / 'raw' / 'OH' / 'V310' / 'kati-dogruluk'

import hrma.engines.solid_rocket_engine as sre  # noqa: E402
from hrma.validation.record_adapters import adapt_record  # noqa: E402

BATES = ('e1453', 'e1455', 'e1454', 'e1456', 'e1484', 'e1491', 'e1466', 'e1467', 'e1472', 'e1473', 'e1489', 'e1490')
KAPPA = ('kdx002', 'ksb001', 'ksb002')


def kayit(kisa):
    ad = f'sol-nasa1979-bates-{kisa}' if kisa.startswith('e1') else f'sol-nakka2000-kappa-{kisa}'
    return json.loads((DB / f'{ad}.json').read_text(encoding='utf-8'))


def kos(rec):
    """(adaptör sonucu, motor, ham eğri). AN-59 kaydında T_f/γ/M/yanma yasası raporda yok: ``tamamla`` ile koşulur."""
    tutulan = {}
    asil = sre.SolidRocketEngine.calculate_performance

    def sar(self, *a, **k):
        r = asil(self, *a, **k)
        tutulan['motor'], tutulan['sonuc'] = self, r
        return r
    sre.SolidRocketEngine.calculate_performance = sar
    try:
        a = adapt_record(rec)
    finally:
        sre.SolidRocketEngine.calculate_performance = asil
    m = tutulan.get('motor')
    return a, m, (m.calculate_thrust_curve() if m is not None else None), tutulan.get('sonuc')


def tamamla_an59(rec):
    """AN-59: γ, M, T_f AN-25'ten ödünç; c* = ölçülen c*/verim; yanma yasası iki koşunun kendi ölçümünden (YALNIZ süre sınaması)."""
    if rec['propellants'].get('flame_temperature_k') is not None:
        return rec
    b = kayit('e1453')['propellants']
    p = dict(rec['propellants'])
    p.update({k: b[k] for k in ('gamma_equivalent', 'molecular_weight_equivalent_gpmol', 'flame_temperature_k', 'burn_rate_ref_pressure_psia',
                                'burn_rate_exponent', 'burn_rate_ref_cmps')})
    p['c_star_theoretical_mps'] = 1394.0 / 0.928
    p['al2o3_exhaust_mass_fraction'] = b['al2o3_exhaust_mass_fraction']
    return {**rec, 'propellants': p}
