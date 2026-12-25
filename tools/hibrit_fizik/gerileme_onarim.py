"""C11 kalem 2 ve 3: parafin adayları (B1-B4) ve Marxman terimlerinin ayrıştırılması.

Ölçütler K4-K6 koşudan önce commit'lendi. Hiçbir katsayı sınandığı kampanyaya
uydurulmaz: B3 ve B4 yalnız öteki kampanyalardan, ötekiler yayından gelir.
"""

from __future__ import annotations

import dataclasses
import json
import math
import statistics as st
import sys
import warnings

import numpy as np

import kayitlar
from ek_sinav import REZAEI_PROFILE
from hrma.analysis import hybrid_regression_models as hrm
from hrma.analysis.hybrid_port_march import march_hybrid_port, single_circular_port
from sinama import ANCHOR

#: Migliorino, Bianchi & Nasuti, Aerospace 8(8) 213, 2021, Eş. 1 ve metni (okundu, web):
#: Δh_erime 169,83 kJ/kg; c 1946,03 J/(kg·K); T_e 343 K; T_0 298,15 K.
MELT_ONLY_HEAT_J_KG = 169.83e3 + 1946.03 * (343.0 - 298.15)


def cell(errors):
    return {"n": len(errors), "yanlılık": st.fmean(errors), "medAPE": st.median(map(abs, errors))}


_CACHE = {}


def march_rate(case, model):
    """Kaydın kendi geometrisinde boy ve zaman ortalamalı hız (20 x 24 ağ: dünkü ağ
    çalışmasında ikinci mertebe; 60 x 120 ile fark ``ağ`` satırında)."""
    key = (case["test_id"], repr(model))
    if key not in _CACHE:
        _CACHE[key] = _march_rate(case, model)
    return _CACHE[key]


def _march_rate(case, model, cells=20, steps=24):
    # Dış çap bilerek geniş: hızlı tahmin gerçek web'e dayanınca hatası küçük görünürdü.
    d_out = case["d0"] + 2 * 15e-3 * case["t_burn"]
    res = march_hybrid_port(single_circular_port(case["d0"], d_out), case["length"],
                            case["mdot_ox"], case["t_burn"], case["rho_fuel"], model, case["pc"],
                            n_cells=cells, n_steps=steps, validity_gate="warn")
    d = res["ports"][0]["hydraulic_diameter_mm"][-1]
    return (1e-3 * math.sqrt(float(np.mean(d ** 2))) - case["d0"]) / (2 * case["t_burn"])


def table(cases, models):
    out = {}
    for label, model in models.items():
        cells = {}
        for name in sorted({c["campaign"] for c in cases}):
            cells[name] = cell([100 * (march_rate(c, model(c)) / c["rate"] - 1)
                                for c in cases if c["campaign"] == name])
        out[label] = {**cells, "ortalama medAPE": st.fmean(v["medAPE"] for v in cells.values()),
                      "en büyük |yanlılık|": max(abs(v["yanlılık"]) for v in cells.values())}
    return out


def paraffin(cases):
    cases = [c for c in cases if c["fuel"] == "paraffin"]
    law = hrm.power_law_for_fuel("paraffin")
    melt = hrm.MeltProperties()
    flame = hrm.flame_state("paraffin", "gox", 30e5, melt.vaporization_temperature_k)
    g, rho = ANCHOR["G_ox"], cases[0]["rho_fuel"]
    anchored = hrm.entrainment_from_law(flame, rho, law, g, g * (1 + 0.5 / ANCHOR["of"]),
                                        ANCHOR["x_m"], ANCHOR["P_pa"])
    melt_only = hrm.MarxmanModel(flame, rho, MELT_ONLY_HEAT_J_KG, melt.vaporization_temperature_k)
    out = table(cases, {"SP-1a güç yasası": lambda c: law,
                        "sürüklenme, tek noktaya bağlı (dün)": lambda c: anchored,
                        "B2 erime sınırı": lambda c: melt_only,
                        "B2 erime sınırı + gaz ışınımı":
                        lambda c: dataclasses.replace(melt_only, radiation="gas")})
    out["bilgi"] = {"dünkü a_ent": anchored.a_ent, "B (erime sınırı)": melt_only.blowing_number}
    sourced = hrm.sourced_entrainment_model(rho, flame=flame)
    out.update(table(cases, {
        "B1 kaynaklı a_ent, yoğunluk taşıması yok":
        lambda c: dataclasses.replace(sourced, reference_density_kg_m3=None),
        "B5 kaynaklı a_ent, (ρ_ref/ρ)^1,5": lambda c: sourced,
        "B5 duyarlılık: ρ film sıcaklığında":
        lambda c: dataclasses.replace(sourced, density_temperature="film")}))
    # B3, B4: kampanya dışarıda bırakılarak, kaydın ortalama akısı ve çapıyla
    rows = []
    for c in cases:
        d = c["d0"] + c["rate"] * c["t_burn"]
        g_tot = (c["gox"] or 4 * c["mdot_ox"] / (math.pi * d ** 2)) * (1 + 0.5 / c["of"])
        rows.append((c["campaign"], g_tot, d, c["rate"], c["rho_fuel"]))
    names = sorted({r[0] for r in rows})

    def loco(features, target, predict):
        cells, coef = {}, {}
        for held in names:
            tr = [r for r in rows if r[0] != held]
            size = {n: sum(r[0] == n for r in tr) for n in names}
            w = np.array([1 / math.sqrt(size[r[0]]) for r in tr])
            m = np.array([features(r) for r in tr])
            sol = np.linalg.lstsq(m * w[:, None], w * np.array([target(r) for r in tr]),
                                  rcond=None)[0]
            coef[held] = [float(v) for v in sol]
            cells[held] = cell([100 * (predict(sol, r) / r[3] - 1) for r in rows if r[0] == held])
        return {**cells, "ortalama medAPE": st.fmean(v["medAPE"] for v in cells.values()),
                "en büyük |yanlılık|": max(abs(v["yanlılık"]) for v in cells.values()),
                "katsayılar": coef}

    def group(r):
        return (r[1] * r[2] / flame.viscosity_pa_s) ** -0.2
    out["B3 ρr/G = C·Re_D^-0,2"] = loco(
        lambda r: [1.0], lambda r: math.log(r[4] * r[3] / r[1] / group(r)),
        lambda s, r: math.exp(s[0]) * group(r) * r[1] / r[4])
    out["B4 r = C·G^0,62·D^-m"] = loco(
        lambda r: [1.0, math.log(r[2])], lambda r: math.log(r[3] / r[1] ** 0.62),
        lambda s, r: math.exp(s[0] + s[1] * math.log(r[2])) * r[1] ** 0.62)
    return out


def marxman(cases):
    cases = [c for c in cases if c["fuel"] == "htpb"]
    base = hrm.marxman_for_propellants("htpb", "n2o", 20e5)
    k = hrm.pyrolysis_reynolds_exponent("htpb")
    variants = {
        "taban (düz levha, full engelleme)": {},
        "T1 giriş bölgesi": {"entrance_effect": True},
        "T2 boru kökeni (Re_D)": {"boundary_layer": "pipe"},
        "T3 boru + piroliz üssü": {"boundary_layer": "pipe", "pipe_reynolds_exponent": k},
        "T4 engelleme B^-0,77": {"blocking": "curve_fit"},
        "T5 gaz ışınımı": {"radiation": "gas"},
        "T1+T2+T3 (Zilliac 2006'nın tamamı)": {
            "boundary_layer": "pipe", "pipe_reynolds_exponent": k, "entrance_effect": True},
        "T1+T2+T3+T5": {"boundary_layer": "pipe", "pipe_reynolds_exponent": k,
                        "entrance_effect": True, "radiation": "gas"}}
    models = {"güç yasası 0,417·G^0,347": lambda c: hrm.power_law_for_fuel("htpb")}
    for label, kw in variants.items():
        models[label] = (lambda c, m=dataclasses.replace(base, **kw): dataclasses.replace(
            m, fuel_density_kg_m3=c["rho_fuel"]))
    out = table(cases, models)
    out["bilgi"] = {"B": base.blowing_number, "k (Eş. 23)": k,
                    "ürün çifti": [hrm.power_law_for_fuel("htpb").a,
                                   hrm.power_law_for_fuel("htpb").n]}
    # Yerel üs: ölçülen hızın akıya ve çapa göre eğimi hangi terimde?
    slope = {}
    for name in ("rezaei2018", "carmicino2013"):
        sub = [c for c in cases if c["campaign"] == name and c["gox"]]
        x = np.log([c["gox"] for c in sub])
        slope[name] = {"ölçülen": float(np.polyfit(x, np.log([c["rate"] for c in sub]), 1)[0])}
        for label, model in models.items():
            slope[name][label] = float(np.polyfit(
                x, np.log([march_rate(c, model(c)) for c in sub]), 1)[0])
    out["akı üssü n"] = slope
    return out, base


def profile(base):
    """K6: ölçülen eksenel profilin tepesi ve modelin başa/kuyruğa göre biçimi."""
    xi = (np.arange(60) + 0.5) / 60
    c = REZAEI_PROFILE
    measured = sum(v * xi ** i for i, v in enumerate(c))
    peak = float(np.roots([3 * c[3], 2 * c[2], c[1]]).min())
    out = {"ölçülen tepe x/L": peak}
    length, d0 = 0.249, 0.0369
    ports = single_circular_port(d0, kayitlar.REZAEI_OUTER_DIAMETER_M)
    k = hrm.pyrolysis_reynolds_exponent("htpb")
    for label, kw in (("taban", {}), ("giriş bölgesi", {"entrance_effect": True}),
                      ("boru + giriş", {"boundary_layer": "pipe", "pipe_reynolds_exponent": k,
                                        "entrance_effect": True}),
                      ("boru, giriş yok", {"boundary_layer": "pipe"})):
        res = march_hybrid_port(ports, length, 0.0958, 6.5, kayitlar.REZAEI_FUEL_DENSITY,
                                dataclasses.replace(base, **kw), 2.9e6, n_cells=60,
                                validity_gate="warn")
        b = res["ports"][0]["web_burned_mm"][-1]
        err = 100 * (b / b.mean() / (measured / measured.mean()) - 1)
        out[label] = {"rms": float(np.sqrt(np.mean(err ** 2))), "baş": float(err[0]),
                      "son": float(err[-1]), "±%10 içindeki boy": float(np.mean(abs(err) <= 10))}
    d_mean = 1e-3 * float(np.mean(res["ports"][0]["hydraulic_diameter_mm"]))
    out["yeniden yapışma x = 2·D"] = {
        "D0 ile x/L": 2 * d0 / length, "ortalama D ile x/L": 2 * d_mean / length,
        "ölçülen tepe x/D (ortalama D)": peak * length / d_mean,
        "±%20 içinde": bool(abs(2 * d_mean / length / peak - 1) <= 0.2)}
    return out


def main(part):
    warnings.simplefilter("ignore")
    cases = [c for c in kayitlar.load_cases()
             if c["valid"] and kayitlar.marchable(c) and c["rate"]]
    path = kayitlar.HERE / "olcum" / "gerileme_onarim.json"
    report = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if part == "marxman":
        mx, base = marxman(cases)
        c = next(c for c in cases if c["test_id"].endswith("rezaei2018-htpb-n2o-t26"))
        mx["ağ"] = {"20x24 / 60x120 hız oranı": _march_rate(c, base)
                    / _march_rate(c, base, 60, 120)}
        report.update({"Marxman": mx, "profil": profile(base)})
    else:
        report["parafin"] = paraffin(cases)
    path.write_text(json.dumps(report, indent=1, ensure_ascii=False, default=float) + "\n",
                    encoding="utf-8")
    for key, block in report.items():
        print("==", key)
        for label, row in block.items():
            if isinstance(row, dict) and "ortalama medAPE" in row:
                print(f"  {label:40s}", {
                    n[:6]: f"{v['yanlılık']:+.1f}/{v['medAPE']:.1f}(n{v['n']})"
                    for n, v in row.items() if isinstance(v, dict) and "n" in v},
                    round(row["ortalama medAPE"], 1))
                if "katsayılar" in row:
                    print(" " * 42, row["katsayılar"])
            else:
                print("  ", label, row)


if __name__ == "__main__":
    main(sys.argv[1])  # marxman | parafin
