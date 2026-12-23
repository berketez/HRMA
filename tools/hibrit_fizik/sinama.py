"""Kayıt kayıt sınama: gerileme, son çap, O/F, oda basıncı, c*, Isp (bugün ⟷ yeni).

Yürüyüş her geçerli kayıtta kaydın kendi geometrisiyle koşar. Basınç ve c* zaman
serisinden kapanır: P = ṁ·η·c*(O/F, P)/(C_d·A_t). η = 1 (kuram), karışma hesabı
(tanı) ve ölçülmüş kampanya bandı ayrı yazılır. Isp yeniden türetilmez: ürünün o
kayıttaki itki katsayısı (Isp·g0/c*) yeni c* ile çarpılır.
"""

from __future__ import annotations

import json
import math
import statistics as st
import warnings

import numpy as np

import kayitlar
import motor_olcumu as mo
from cstar import CStar, pair_name
from hrma.analysis import hybrid_combustion_efficiency as hce
from hrma.analysis import hybrid_regression_models as hrm
from hrma.analysis.hybrid_port_march import march_hybrid_port, single_circular_port

G0 = 9.80665
THROAT_CD = 0.98  # hrma.engines.hybrid_rocket_engine.THROAT_DISCHARGE_COEFFICIENT
#: a_ent çapası: SP-1a yasasının akı bandının geometrik ortası, NASA Ames motorunun
#: grain ortası (45 inç) ve kampanyanın tipik O/F'si. Tek nokta; kayda bakılmaz.
ANCHOR = {"G_ox": math.sqrt(16.0 * 369.0), "of": 2.5, "x_m": 0.5 * 45 * 0.0254, "P_pa": 30e5}


def models_for(case, cache):
    """{ad: model}; kaynaklı girdisi olmayan model listeye girmez."""
    fuel = case["fuel"]
    key = (fuel, pair_name(case))
    if key in cache:
        return cache[key]
    out = {"ürün çifti": hrm.power_law_for_fuel(fuel)}
    if fuel == "htpb":
        out["önerilen çift"] = hrm.power_law_for_fuel(fuel, "proposed")
        out["Marxman"] = hrm.marxman_for_propellants(fuel, "n2o", 20e5, "none")
        out["Marxman + gaz ışınımı"] = hrm.marxman_for_propellants(fuel, "n2o", 20e5, "gas")
    else:
        melt = hrm.MeltProperties()
        flame = hrm.flame_state(fuel, "gox", 30e5, melt.vaporization_temperature_k)
        g = ANCHOR["G_ox"]
        out["sıvılaşan (sürüklenme)"] = hrm.entrainment_from_law(
            flame, case["rho_fuel"], out["ürün çifti"], g, g * (1 + 0.5 / ANCHOR["of"]),
            ANCHOR["x_m"], ANCHOR["P_pa"])
    cache[key] = out
    return out


def motor_level(case, res, table, viscosity):
    """Zaman ortalamalı c*, basınç (η = 1) ve karışma verimi."""
    if not case["d_throat"]:
        return {}
    a_t = math.pi / 4 * case["d_throat"] ** 2
    idx = np.linspace(0, len(res["time_s"]) - 1, 15).astype(int)
    c_star, pressure = [], []
    for i in idx:
        of, m = float(res["of_exit"][i]), float(res["mdot_ox_kg_s"][i] + res["mdot_fuel_kg_s"][i])
        p = case["pc"]
        for _ in range(30):
            c = table(of, p)
            p = m * c / (THROAT_CD * a_t)
        c_star.append(c)
        pressure.append(p)
    out = {"c_star_kuram": st.fmean(c_star), "pc_kuram": st.fmean(pressure)}
    m_f = float(np.mean(res["mdot_fuel_kg_s"]))
    d_mean = 1e-3 * float(np.mean(res["ports"][0]["hydraulic_diameter_mm"]))
    l_post = case["l_post"] or (max(case["l_chamber"] - case["length"], 1e-3)
                                if case["l_chamber"] else None)
    mix = hce.mixing_efficiency(case["mdot_ox"], m_f, d_mean, case["length"], viscosity,
                                lambda z: table.of_z(z, out["pc_kuram"]),
                                case["d_outer"] if l_post else None, l_post)
    out["eta_karisma"] = mix["eta_mixing"]
    return out


def run():
    cache, tables, rows = {}, {}, []
    base = {**mo.load("taban"), **mo.load("carmicino_taban"), **mo.load("cardillo")}
    warnings.simplefilter("ignore")
    for case in kayitlar.load_cases():
        if not (case["valid"] and kayitlar.marchable(case) and case["rate"]):
            continue
        d_out = case["d_outer"]
        d_out = max(d_out or 0.0, 1.05 * (case["d0"] + 2 * 3e-3 * case["t_burn"]))
        name = pair_name(case)
        table = tables.setdefault(name, CStar(name))
        row = {k: case[k] for k in ("test_id", "campaign", "fuel", "rate", "d_final", "of",
                                    "pc", "c_star", "isp", "eta_c_star", "gox")}
        row["models"] = {}
        for label, model in models_for(case, cache).items():
            res = march_hybrid_port(single_circular_port(case["d0"], d_out), case["length"],
                                    case["mdot_ox"], case["t_burn"], case["rho_fuel"], model,
                                    case["pc"], n_cells=60, n_steps=120, validity_gate="warn")
            m_f = res["fuel_burned_kg"] / case["t_burn"]
            d_end = math.sqrt(float(np.mean(res["ports"][0]["hydraulic_diameter_mm"][-1] ** 2)))
            entry = {"rate": (1e-3 * d_end - case["d0"]) / (2 * case["t_burn"]),
                     "d_final": 1e-3 * d_end, "of": case["mdot_ox"] / m_f,
                     "bant_disi": res["validity"]["fraction_out"],
                     "nedenler": res["validity"]["reasons"], "kapanis": res["mass_closure_rel"]}
            if label in ("ürün çifti", "önerilen çift"):
                mu = 6.9e-5 if case["fuel"] == "htpb" else 7.4e-5  # flame_state çıktısı
                entry.update(motor_level(case, res, table, mu))
            row["models"][label] = entry
        old = base.get(case["test_id"], {}).get("predictions") or {}
        row["bugun"] = {q: old.get(q) for q in ("regression_rate", "port_diameter_final",
                                                "chamber_pressure", "c_star", "isp")}
        rows.append(row)
    return rows


def cell(errors):
    return (None if not errors else
            {"n": len(errors), "bias": st.fmean(errors), "medape": st.median(map(abs, errors))})


def summarise(rows):
    out = {}
    for name in sorted({r["campaign"] for r in rows}):
        sub = [r for r in rows if r["campaign"] == name]
        block = {"gerileme": {}, "son çap": {}, "O/F": {}}
        for label in dict.fromkeys(k for r in sub for k in r["models"]):
            m = [(r, r["models"][label]) for r in sub if label in r["models"]]
            block["gerileme"][label] = cell([100 * (e["rate"] / r["rate"] - 1) for r, e in m])
            block["son çap"][label] = cell([100 * (e["d_final"] / r["d_final"] - 1)
                                           for r, e in m if r["d_final"]])
            block["O/F"][label] = cell([100 * (e["of"] / r["of"] - 1) for r, e in m if r["of"]])
        best = "önerilen çift" if sub[0]["fuel"] == "htpb" else "ürün çifti"
        band = hce.efficiency_band()
        for field, measured, today, theory in (
                ("oda basıncı", "pc", "chamber_pressure", "pc_kuram"),
                ("c*", "c_star", "c_star", "c_star_kuram"), ("Isp", "isp", "isp", None)):
            now, ideal, mixed, inside = [], [], [], []
            for r in sub:
                e = r["models"][best]
                if not r[measured] or "c_star_kuram" not in e:
                    continue
                if r["bugun"][today]:
                    now.append(100 * (r["bugun"][today] / r[measured] - 1))
                if theory:
                    value = e[theory]
                elif r["bugun"]["isp"] and r["bugun"]["c_star"]:
                    value = r["bugun"]["isp"] / r["bugun"]["c_star"] * e["c_star_kuram"]
                else:
                    continue
                ideal.append(100 * (value / r[measured] - 1))
                mixed.append(100 * (value * e["eta_karisma"] / r[measured] - 1))
                inside.append(band["low"] <= r[measured] / value <= band["high"])
            block[field] = {"bugün": cell(now), "yeni, η=1": cell(ideal),
                            "yeni, karışma (tanı)": cell(mixed),
                            "band içinde": (sum(inside) / len(inside) if inside else None)}
        out[name] = block
    return out


def main():
    rows = run()
    summary = summarise(rows)
    (kayitlar.HERE / "olcum" / "sinama.json").write_text(
        json.dumps({"rows": rows, "ozet": summary}, indent=1, ensure_ascii=False, default=float)
        + "\n", encoding="utf-8")

    def show(c):
        return "-" if c is None else f"{c['bias']:+6.1f} / {c['medape']:5.1f} (n{c['n']})"
    for name, block in summary.items():
        print("==", name)
        for q in ("gerileme", "son çap", "O/F"):
            for label, c in block[q].items():
                if c:
                    out = st.fmean(r["models"][label]["bant_disi"] for r in rows
                                   if r["campaign"] == name)
                    print(f"  {q:9s} {label:24s} {show(c)}"
                          + (f"  bant dışı pay {out:.2f}" if q == "gerileme" else ""))
        for q in ("oda basıncı", "c*", "Isp"):
            b = block[q]
            if b["yeni, η=1"]:
                print(f"  {q:11s} bugün {show(b['bugün'])} | η=1 {show(b['yeni, η=1'])} | karışma "
                      f"{show(b['yeni, karışma (tanı)'])} | band içinde {b['band içinde']:.2f}")
    print("en büyük kütle kapanışı", max(e["kapanis"] for r in rows for e in r["models"].values()))


if __name__ == "__main__":
    main()
