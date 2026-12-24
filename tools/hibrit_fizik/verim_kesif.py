"""KEŞİF (ölçüt yazıldıktan ve M0-M4 görüldükten SONRA): karışmadan arta kalan neye bağlı?

Hüküm üretmez. ``η/η_karışma`` artığının kampanya İÇİ sıra korelasyonu ve artığı tek
değişkenle düzelten adayların bırak-bir-kampanya sonucu yazılır.
"""

from __future__ import annotations

import json
import math
import statistics as st

import numpy as np
from scipy import stats

import kayitlar

FIELDS = {"Pc": lambda r: r["pc"], "τ_kalma": lambda r: r["tau"], "O/F": lambda r: r["of"],
          "L/D": lambda r: r["mix_length"]}


def main():
    rows = [r for r in json.loads((kayitlar.HERE / "olcum" / "verim.json").read_text())["rows"]
            if "eta_mix" in r]
    names = sorted({r["campaign"] for r in rows})
    report = {"kampanya içi Spearman ρ (p) — η/η_karışma": {}, "bırak-bir-kampanya": {}}
    for label, f in FIELDS.items():
        cells = {}
        for n in names:
            sub = [r for r in rows if r["campaign"] == n]
            if len(sub) >= 5:
                rho, p = stats.spearmanr([f(r) for r in sub],
                                         [r["eta"] / r["eta_mix"] for r in sub])
                cells[n] = (round(float(rho), 2), round(float(p), 4))
        report["kampanya içi Spearman ρ (p) — η/η_karışma"][label] = cells
        # ln(η/η_karışma) = kampanya sabiti + b·ln(alan); b havuzdan, sabit öteki kampanyalardan
        loco = {}
        for held in names:
            train = [r for r in rows if r["campaign"] != held]
            xs, ys, offs = [], [], {}
            for n in {r["campaign"] for r in train}:
                sub = [r for r in train if r["campaign"] == n]
                x = np.log([f(r) for r in sub])
                y = np.log([r["eta"] / r["eta_mix"] for r in sub])
                offs[n] = (x.mean(), y.mean())
                xs.extend(x - x.mean())
                ys.extend(y - y.mean())
            b = float(np.dot(xs, ys) / np.dot(xs, xs))
            a = st.fmean(y - b * x for x, y in offs.values())
            err = [100 * (r["eta_mix"] * math.exp(a) * f(r) ** b / r["eta"] - 1)
                   for r in rows if r["campaign"] == held]
            loco[held] = (round(st.fmean(err), 1), round(st.median(map(abs, err)), 1), round(b, 3))
        report["bırak-bir-kampanya"][label] = {
            **loco, "ortalama medAPE": round(st.fmean(v[1] for v in loco.values()), 2),
            "en büyük yanlılık": max(abs(v[0]) for v in loco.values())}
    (kayitlar.HERE / "olcum" / "verim_kesif.json").write_text(
        json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    for k, v in report.items():
        print("==", k)
        for a, b in v.items():
            print("  ", a, b)


if __name__ == "__main__":
    main()
