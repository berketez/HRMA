"""C11 kalem 4 (K7): yüksek akıda gerileme üssü, Fraters & Cervone 2016 (N₂O/PMMA).

Hız, kaynağın yakıt debisinden çıkar (port çapı 2,67 s boyunca çözülür; ``yeni_kampanya``).
Üs ``r ∝ G^n`` eğiminin %95 t aralığıdır. Karşılaştırılanlar: Muzzy 1972 kinetik biçimi
n = 0,3 (whitmore_primer Eş. 30) ve PMMA/O₂ yasası n = 0,615 (Zilliac & Karabeyoglu 2006).
"""

from __future__ import annotations

import json

import numpy as np
from scipy import stats

import kayitlar
import yeni_kampanya
from hrma.analysis import hybrid_regression_models as hrm


def slope(x, y):
    fit = stats.linregress(np.log(x), np.log(y))
    half = stats.t.ppf(0.975, len(x) - 2) * fit.stderr
    return {"n": float(fit.slope), "alt": float(fit.slope - half), "üst": float(fit.slope + half),
            "r²": float(fit.rvalue ** 2), "nokta": len(x)}


def main():
    cases = yeni_kampanya.cases()
    rate = np.array([c["rate"] for c in cases])
    mean, start = (np.array([c[k] for c in cases]) for k in ("gox", "gox_initial"))
    law = hrm.power_law_for_fuel("pmma")
    predicted = np.array([law.a * g ** law.n for g in mean])
    out = {"ortalama akı ile": slope(mean, rate), "başlangıç akısı ile": slope(start, rate),
           "akı aralığı (ortalama)": [float(mean.min()), float(mean.max())],
           "hız aralığı mm/s": [1e3 * float(rate.min()), 1e3 * float(rate.max())],
           "ölçülen / PMMA-O₂ yasası": [float(v) for v in rate / predicted],
           "ölçülen hız belirsizliği (kaynak)": "yakıt debisi en çok %29"}
    ci = out["ortalama akı ile"]
    out["K7: 0,3 içeride"] = bool(ci["alt"] <= 0.3 <= ci["üst"])
    out["K7: 0,615 dışarıda"] = bool(not ci["alt"] <= 0.615 <= ci["üst"])
    out["HTPB örnekleri"] = {str(g): {k: v for k, v in hrm.tested_flux_assessment(
        "htpb", g, 90.0).items() if k in ("status", "fit_spread_pct", "slope_spread_pct")}
        for g in (250, 350, 450, 550, 650)}
    (kayitlar.HERE / "olcum" / "yuksek_aki.json").write_text(
        json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(out, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
