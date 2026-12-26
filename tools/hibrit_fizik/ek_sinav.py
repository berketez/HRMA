"""Ek sınavlar: yerel gerileme profili (Y6), oksijen yasaları, karışma merkezli band.

Karışma merkezli band SONRADAN eklendi (ölçüt listesinde yok); yalnız yön gösterir.
"""

from __future__ import annotations

import json
import math
import statistics as st

import numpy as np

import kayitlar
from hrma.analysis import hybrid_regression_models as hrm
from hrma.analysis.hybrid_combustion_efficiency import predictive_band
from hrma.analysis.hybrid_port_march import march_hybrid_port, single_circular_port

#: Rezaei 2018 Eş. 12, kesilen grain, mm/s, ξ = x/L. (A3 belgesi kübik terimi atlamış.)
REZAEI_PROFILE = (0.537, 2.665, -3.968, 1.596)
#: Zilliac & Karabeyoglu 2006 Tablo 2: (ad, yakıt, a, n, akı bandı g/cm²s, P Pa, D m, L/D).
#: D ve L/D aynı bildirinin Tablo 3'ünden; P bandın ortası (HTPB No 2 ve 10'da yazılı değil).
OXYGEN_LAWS = (("HTPB No 2", "htpb", 0.146, 0.681, (3.8, 30.2), 2.0e6, 0.030, 13.3),
               ("HTPB No 4", "htpb", 0.304, 0.527, (6.2, 31.0), 2.0e6, 0.030, 13.3),
               ("HTPB No 10", "htpb", 0.194, 0.670, (17.5, 32.0), 2.0e6, 0.030, 13.3),
               ("HDPE No 7", "pe", 0.132, 0.498, (7.7, 26.1), 1.0e6, 0.0145, 21.0),
               ("PMMA No 6", "pmma", 0.087, 0.615, (3.3, 26.6), 1.45e6, 0.0208, 12.21))


def local_profile():
    xi = (np.arange(60) + 0.5) / 60
    measured = sum(c * xi ** i for i, c in enumerate(REZAEI_PROFILE))
    measured = measured / np.mean(measured)
    out = {}
    ports = single_circular_port(0.0369, kayitlar.REZAEI_OUTER_DIAMETER_M)
    for label, model in (
            ("önerilen çift", hrm.power_law_for_fuel("htpb", "proposed")),
            ("önerilen çift, yerel (G_toplam)", hrm.local_law_from_average(
                hrm.power_law_for_fuel("htpb", "proposed"), 3.78)),
            ("Marxman", hrm.marxman_for_propellants("htpb", "n2o", 2.9e6)),
            ("Marxman + gaz ışınımı", hrm.marxman_for_propellants("htpb", "n2o", 2.9e6, "gas"))):
        res = march_hybrid_port(ports, 0.249, 0.0958, 6.5, kayitlar.REZAEI_FUEL_DENSITY,
                                model, 2.9e6, n_cells=60, validity_gate="warn")
        burned = res["ports"][0]["web_burned_mm"][-1]
        err = 100 * (burned / np.mean(burned) / measured - 1)
        out[label] = {"rms": float(np.sqrt(np.mean(err ** 2))), "max": float(np.max(np.abs(err))),
                      "baş": float(err[0]), "x/L=0,4": float(err[24]), "son": float(err[-1]),
                      "±%10 içindeki boy payı": float(np.mean(np.abs(err) <= 10))}
    return out


def oxygen_laws():
    out = {}
    for name, fuel, a, n, band, p, d, l_over_d in OXYGEN_LAWS:
        g = 10 * math.sqrt(band[0] * band[1])
        law = 1e-3 * a * (g / 10) ** n
        row = {"G_ox": g, "yasa mm/s": 1e3 * law}
        for rad in ("none", "gas"):
            model = hrm.marxman_for_propellants(fuel, "gox", p, rad)
            res = march_hybrid_port(single_circular_port(d, 4 * d), l_over_d * d,
                                    g * math.pi / 4 * d ** 2, 1e-3, model.fuel_density_kg_m3,
                                    model, p, n_steps=2, validity_gate="warn")
            r = 1e-3 * float(np.mean(res["ports"][0]["regression_rate_mm_s"][0]))
            row["Marxman" if rad == "none" else "Marxman + gaz"] = 100 * (r / law - 1)
            row["B"] = model.blowing_number
        out[name] = row
    return out


def mixing_centred_band():
    rows = [r for r in json.loads((kayitlar.HERE / "olcum" / "verim.json").read_text())["rows"]
            if "eta_mix" in r]
    groups = {}
    for r in rows:
        groups.setdefault(r["campaign"], []).append(r["eta"] / r["eta_mix"])
    whole = predictive_band(groups)
    cover = {}
    for held in groups:
        b = predictive_band({k: v for k, v in groups.items() if k != held})
        cover[held] = (len(groups[held]), round(
            sum(b["low"] <= v <= b["high"] for v in groups[held]) / len(groups[held]), 3))
    return {"band (η/η_karışma)": whole, "kapsama": cover,
            "yarı genişlik": 0.5 * (whole["high"] - whole["low"])}


def rezaei_t26():
    """Kaynağın kendi kuramsal c*'ı (Tablo 2, test 26: 1562 m/s, η 0,97) ile karışma hesabı."""
    rows = json.loads((kayitlar.HERE / "olcum" / "verim.json").read_text())["rows"]
    r = next(x for x in rows if x["test_id"] == "hyb-rezaei2018-htpb-n2o-t26")
    return {"kaynak η": 0.97, "HRMA kuramıyla gereken": r["eta"], "η_karışma": r["eta_mix"]}


def main():
    report = {"yerel profil": local_profile(), "oksijen yasaları": oxygen_laws(),
              "karışma merkezli band (sonradan)": mixing_centred_band(), "t26": rezaei_t26()}
    (kayitlar.HERE / "olcum" / "ek_sinav.json").write_text(
        json.dumps(report, indent=1, ensure_ascii=False, default=float) + "\n", encoding="utf-8")
    for k, v in report.items():
        print("==", k)
        for a, b in v.items():
            print("  ", a, {x: round(y, 3) if isinstance(y, float) else y for x, y in b.items()}
                  if isinstance(b, dict) else b)


if __name__ == "__main__":
    main()
