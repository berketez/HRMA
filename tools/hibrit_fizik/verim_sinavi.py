"""Yanma verimi adaylarının bırak-bir-kampanya sınavı (M0-M4) ve band kapsaması.

Aday tanımları ve ölçüt KABUL_OLCUTU.md'de, bu betik koşulmadan önce yazıldı.
Uydurulan her sayı yalnız ÖTEKİ kampanyalardan gelir.
"""

from __future__ import annotations

import json
import math
import statistics as st

import numpy as np

import kayitlar
from cstar import CStar, pair_name

from hrma.analysis.hybrid_combustion_efficiency import (mixing_efficiency, predictive_band,
                                                        residence_time_s)
from hrma.analysis.hybrid_regression_models import FUEL_SURFACE, MeltProperties, flame_state

MIN_ETA_GAP = 1e-3


def efficiency_cases():
    """η hedefi olan geçerli kayıtlar ve verim adaylarının girdileri."""
    tables, flames, out = {}, {}, []
    for c in kayitlar.load_cases():
        if not c["valid"] or not c["of"] or not c["pc"]:
            continue
        name = pair_name(c)
        table = tables.setdefault(name, CStar(name))
        if c["c_star"]:
            eta, basis = c["c_star"] / table(c["of"], c["pc"]), "c*_ölçüm/c*_HRMA"
        elif c["eta_c_star"]:
            eta, basis = c["eta_c_star"], "kaynağın η_c*'ı"
        else:
            continue
        row = {"test_id": c["test_id"], "campaign": c["campaign"], "eta": eta,
               "basis": basis, "of": c["of"], "pc": c["pc"]}
        # Ortalama port çapı: D0 + r̄t; yoksa akı tanımından.
        if c["mdot_ox"] and c["gox"]:
            d_mean = math.sqrt(4.0 * c["mdot_ox"] / (math.pi * c["gox"]))
            row["d_mean"] = d_mean
        if row.get("d_mean") and c["length"]:
            key = (c["fuel"], c["oxidizer"])
            if key not in flames:
                ts = (FUEL_SURFACE[c["fuel"]].surface_temperature_k if c["fuel"] in FUEL_SURFACE
                      else MeltProperties().vaporization_temperature_k)
                flames[key] = flame_state(c["fuel"], "gox" if c["oxidizer"] == "gox" else "n2o",
                                          2.0e6, ts)
            fl = flames[key]
            l_post = c["l_post"]
            if l_post is None and c["l_chamber"]:
                l_post = max(c["l_chamber"] - c["length"], 1e-3)  # ön oda dahil: üst sınır
            m_f = c["mdot_ox"] / c["of"]
            mix = mixing_efficiency(c["mdot_ox"], m_f, row["d_mean"], c["length"],
                                    fl.viscosity_pa_s, lambda z: table.of_z(z, c["pc"]),
                                    c["d_outer"] if l_post else None, l_post)
            volume = math.pi / 4 * row["d_mean"] ** 2 * c["length"] + (
                math.pi / 4 * c["d_outer"] ** 2 * l_post if l_post else 0.0)
            row.update(eta_mix=mix["eta_mixing"], eta_mix_port=mix["eta_mixing_port_exit"],
                       segregation=mix["segregation"], post=mix["post_chamber_status"],
                       tau=residence_time_s(c["pc"], volume, c["mdot_ox"] + m_f,
                                            fl.temperature_k, fl.molecular_weight_kg_kmol),
                       mix_length=c["length"] / row["d_mean"]
                       + (l_post / c["d_outer"] if l_post else 0.0))
        out.append(row)
    return out


def _predictors(train):
    """Eğitim kayıtlarından her aday için tahmin işlevi (yoksa None)."""
    medians = [st.median(r["eta"] for r in train if r["campaign"] == n)
               for n in sorted({r["campaign"] for r in train})]
    geo = [r for r in train if "eta_mix" in r]
    k = [sum((1 - r["eta"]) * (1 - r["eta_mix"]) for r in geo),
         sum((1 - r["eta_mix"]) ** 2 for r in geo)]

    def log_fit(field):
        a = np.array([[1.0, math.log(r[field])] for r in geo])
        return np.linalg.lstsq(a, np.array([r["eta"] for r in geo]), rcond=None)[0]

    b3, b4 = log_fit("tau"), log_fit("mix_length")
    return {
        "M0": lambda r: st.median(medians),
        "M1": lambda r: r.get("eta_mix"),
        "M2": lambda r: None if "eta_mix" not in r else 1 - k[0] / k[1] * (1 - r["eta_mix"]),
        "M3": lambda r: None if "tau" not in r else b3[0] + b3[1] * math.log(r["tau"]),
        "M4": lambda r: None if "mix_length" not in r
        else b4[0] + b4[1] * math.log(r["mix_length"]),
    }


def leave_one_campaign_out(rows):
    """{aday: {kampanya: {n, bias, medape}}}; adaylar aynı kayıtlarda (geometrisi olan) skorlanır."""
    names = sorted({r["campaign"] for r in rows if "eta_mix" in r})
    result = {}
    for held in names:
        predictors = _predictors([r for r in rows if r["campaign"] != held])
        test = [r for r in rows if r["campaign"] == held and "eta_mix" in r]
        for model, f in predictors.items():
            err = [100.0 * (f(r) / r["eta"] - 1.0) for r in test]
            result.setdefault(model, {})[held] = {
                "n": len(err), "bias": st.fmean(err), "medape": st.median(map(abs, err))}
    return result


def verdicts(loco):
    """V1: ortalama medAPE, kampanya çoğunluğu ve her kampanyada |yanlılık| ≤ 5."""
    base, out = loco["M0"], {}
    for model, cells in loco.items():
        mean = st.fmean(c["medape"] for c in cells.values())
        better = sum(bool(cells[k]["medape"] < base[k]["medape"]) for k in cells)
        worst = max(abs(c["bias"]) for c in cells.values())
        out[model] = {"mean_medape": mean, "better_campaigns": better,
                      "campaigns": len(cells), "worst_bias": worst,
                      "accepted": bool(model != "M0" and better > len(cells) / 2 and worst <= 5.0
                      and mean < st.fmean(c["medape"] for c in base.values()))}
    return out


def band_coverage(rows):
    out = {}
    for held in sorted({r["campaign"] for r in rows}):
        groups = {}
        for r in rows:
            if r["campaign"] != held:
                groups.setdefault(r["campaign"], []).append(r["eta"])
        band = predictive_band(groups)
        test = [r["eta"] for r in rows if r["campaign"] == held]
        out[held] = {"n": len(test), "low": band["low"], "high": band["high"],
                     "inside": sum(band["low"] <= v <= band["high"] for v in test) / len(test)}
    return out


def main():
    rows = efficiency_cases()
    loco = leave_one_campaign_out(rows)
    groups = {}
    for r in rows:
        groups.setdefault(r["campaign"], []).append(r["eta"])
    report = {"rows": rows, "loco": loco, "verdicts": verdicts(loco),
              "coverage": band_coverage(rows), "band": predictive_band(groups),
              "campaigns": {k: [st.median(v), st.stdev(v) if len(v) > 1 else None, len(v)]
                            for k, v in groups.items()}}
    path = kayitlar.HERE / "olcum" / "verim.json"
    path.write_text(json.dumps(report, indent=1, sort_keys=True, ensure_ascii=False, default=float) + "\n",
                    encoding="utf-8")
    print("kampanya (ortanca, ss, n):")
    for k, v in report["campaigns"].items():
        geo = [r for r in rows if r["campaign"] == k and "eta_mix" in r]
        print(f"  {k:17s}", [None if x is None else round(x, 4) for x in v],
              "η_karışma ortanca", round(st.median(r["eta_mix"] for r in geo), 3) if geo else "-",
              "port çıkışı", round(st.median(r["eta_mix_port"] for r in geo), 3) if geo else "-",
              "τ ms", round(1e3 * st.median(r["tau"] for r in geo), 2) if geo else "-",
              "L/D", round(st.median(r["mix_length"] for r in geo), 1) if geo else "-")
    for m, cells in loco.items():
        print(m, {k: (c["n"], round(c["bias"], 1), round(c["medape"], 1)) for k, c in cells.items()})
        print("   ", {k: (round(v, 2) if isinstance(v, float) else v)
                      for k, v in report["verdicts"][m].items()})
    print("band", {k: (round(v, 3) if isinstance(v, float) else v) for k, v in report["band"].items()})
    for k, v in report["coverage"].items():
        print("kapsama", k, {a: round(b, 3) for a, b in v.items()})


if __name__ == "__main__":
    main()
