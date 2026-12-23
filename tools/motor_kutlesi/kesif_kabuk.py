"""KEŞİF (ölçüt değil): dış kabuk 2 mm olsaydı ilk biçim (çizilen hacim + turbopompa + k·X) çalışır mıydı?

Kullanım: python tools/motor_kutlesi/kesif_kabuk.py OLCUM_KABUK2.json CIKTI.json
2 mm dayanım sağlamaz (güvenlik katsayısı < 1); yalnız kök nedenin kütledeki payını gösterir.
"""
import json
import sys
from pathlib import Path

import numpy as np

KOK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KOK))
from hrma.analysis import engine_mass_model as emm  # noqa: E402


def main():
    o = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    satir = []
    for r in emm._calibration_rows():
        cm = (o.get(r['engine']) or {}).get('component_masses') or {}
        if cm.get('nozzle_assembly') is not None:
            satir.append(dict(r, oda=cm['combustion_chamber'] + cm['nozzle_assembly']))
    s = {'n': len(satir), 'motorlar': [r['engine'] for r in satir]}
    for kip in emm.TURBOPUMP_BASES:
        temel = {r['engine']: r['oda'] + emm._row_turbopump(r, kip) for r in satir}
        for v in emm.SCALING_VARIABLES:
            hata = {}
            for r in satir:
                tr = [q for q in satir if q['family'] != r['family']]
                b, x, m = (np.array([f(q) for q in tr]) for f in (lambda q: temel[q['engine']], lambda q: q[v], lambda q: q['dry_mass_kg']))
                k = np.concatenate([[0.0], np.geomspace(1e-6, 5.0, 4000)]) * float((m / x).max())
                k = float(k[int(np.argmin([(np.log((b + kk * x) / m) ** 2).sum() for kk in k]))])
                hata[r['engine']] = (temel[r['engine']] + k * r[v]) / r['dry_mass_kg'] - 1
            e = np.array(list(hata.values()))
            s[f'{kip}/{v}'] = {'medyan_mutlak': float(np.median(np.abs(e))), 'medyan': float(np.median(e)), 'ln_sd': float(np.std(np.log1p(e), ddof=1)), 'hata': hata}
            print(kip, v, {a: round(b, 3) for a, b in s[f'{kip}/{v}'].items() if a != 'hata'}, {a: round(b, 2) for a, b in hata.items()})
    Path(sys.argv[2]).write_text(json.dumps(s, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
