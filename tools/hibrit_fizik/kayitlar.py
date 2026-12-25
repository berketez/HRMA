"""Hibrit kayıtları yürüyüş girdisine çevirir (kayıt dosyaları değişmez).

Düzeltmeler `tools/hibrit_dogruluk/kayit_denetimi.py`'den aynen kullanılır:
Rezaei gösterge basıncı ve boğazı, Carmicino boğazı, Cardillo port çapı.
"""

from __future__ import annotations

import math
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for p in (str(ROOT), str(ROOT / "tools" / "hibrit_dogruluk")):
    if p not in sys.path:
        sys.path.insert(0, p)

import kayit_denetimi as kd  # noqa: E402
from yasa_sinavi import _NEAT_FUELS, campaign_of  # noqa: E402

INCH = 0.0254
#: Karabeyoglu 2003: grain boyu 33 ya da 45 inç, test bazında yazılı değil.
#: Kabul edilen aday, kaydın kendi ṁ_ox, O/F, r̄ ve çapından geri çıkan boya en
#: yakın olandır (kimlik: ṁ_f = ρ_f·π·D̄·L·r̄).
KARABEYOGLU_LENGTHS_M = (33.0 * INCH, 45.0 * INCH)
#: Rezaei 2018 Tablo 2 (test 26): ρ_f = 983 kg/m³; dış çap yazılmaz, aynı satırın ilk
#: yakıt kütlesinden (847,3 g; L 250,4 mm; D0 37,00 mm) çıkar: 75,8 mm (çıkarım).
REZAEI_FUEL_DENSITY = 983.0
REZAEI_OUTER_DIAMETER_M = math.sqrt(
    0.037 ** 2 + 4.0 * 0.8473 / (math.pi * REZAEI_FUEL_DENSITY * 0.2504))


def _si(record):
    from hrma.validation import record_adapters as ra
    out = {}
    for block in ("inputs", "geometry", "measured"):
        for k, v in ra.convert_block(record.get(block))["si"].items():
            out.setdefault(k, v)
    return out


def _fuel_density(key):
    from hrma.data.propellant_database import HYBRID_FUEL_DENSITY_KG_M3
    return float(HYBRID_FUEL_DENSITY_KG_M3[key])


def load_cases():
    """Her kayıt için sözlük: girdi, ölçüm, hüküm bayrağı. Eksik alan None."""
    from hrma.validation.experiment_db import load_records
    records = [r for r in load_records() if r["motor_type"] == "hybrid"]
    resolution = kd.rezaei_resolution([r for r in records if "rezaei2018" in r["test_id"]])
    cases = []
    for rec in records:
        name = campaign_of(rec)
        prop = rec.get("propellants") or {}
        if name == "rezaei2018":
            rec = kd.corrected_rezaei(rec, resolution)
        elif name == "carmicino2013":
            rec = kd.runnable_carmicino(rec) or rec
        elif name == "cardillo2023":
            rec = kd.runnable_cardillo(rec) or rec
        si = _si(rec)
        meas_raw = rec.get("measured") or {}
        eta = meas_raw.get("c_star_efficiency")
        if eta is None and meas_raw.get("c_star_efficiency_percent") is not None:
            eta = meas_raw["c_star_efficiency_percent"] / 100.0
        d_t = si.get("throat_diameter") or si.get("throat_diameter_initial")
        if d_t is None and si.get("throat_area"):
            d_t = math.sqrt(4.0 * si["throat_area"] / math.pi)
        key = prop.get("hrma_fuel_key")
        case = {
            "test_id": rec["test_id"], "campaign": name, "fuel": key,
            "oxidizer": prop.get("hrma_oxidizer_key") or prop.get("oxidizer"),
            "neat": prop.get("fuel") in _NEAT_FUELS,
            "valid": (not (rec.get("anomaly") or {}).get("flag"))
            and (rec.get("model_scope") or {}).get("in_scope", True)
            and prop.get("fuel") in _NEAT_FUELS,
            "mdot_ox": si.get("mdot_ox"), "t_burn": si.get("burn_time"),
            "d0": si.get("port_diameter_initial"), "length": si.get("grain_length"),
            "d_outer": si.get("grain_od") or si.get("case_id") or si.get("chamber_id"),
            "d_throat": d_t, "l_post": si.get("post_chamber_length"),
            "l_pre": si.get("pre_chamber_length"),
            "l_chamber": si.get("chamber_length"),
            "injector": (rec.get("geometry") or {}).get("injector_type"),
            "of": si.get("of_ratio"), "gox": si.get("gox_avg") or si.get("gox"),
            "rate": si.get("regression_rate") or si.get("regression_rate_avg"),
            "d_final": si.get("port_diameter_final"),
            "pc": si.get("chamber_pressure") or si.get("chamber_pressure_avg"),
            "rho_fuel": _fuel_density(key) if key else None,
            "c_star": si.get("c_star"), "isp": si.get("isp"), "eta_c_star": eta,
        }
        if name == "karabeyoglu2003" and all(case[k] for k in ("mdot_ox", "of", "d0", "rate")):
            d_mean = case["d0"] + case["rate"] * case["t_burn"]
            implied = case["mdot_ox"] / case["of"] / (
                case["rho_fuel"] * math.pi * d_mean * case["rate"])
            case["length"] = min(KARABEYOGLU_LENGTHS_M, key=lambda v: abs(v - implied))
            case["length_implied"] = implied
        if name == "rezaei2018":
            case.update(rho_fuel=REZAEI_FUEL_DENSITY, d_outer=REZAEI_OUTER_DIAMETER_M)
        if case["mdot_ox"] is None and si.get("mdot_fuel") and case["of"]:
            case["mdot_ox"] = si["mdot_fuel"] * case["of"]  # Heydari: O/F tanımı
        if case["d0"] is None and all(case[k] for k in ("mdot_ox", "gox", "rate", "t_burn")):
            # Akı tanımı: D̄ = √(4ṁ/πḠ), D0 = D̄ − r̄·t (kaynakta yazılı değil, çıkarım)
            d0 = kd.initial_port_from_flux({"mdot_ox": case["mdot_ox"], "gox": case["gox"],
                                            "regression_rate": case["rate"],
                                            "burn_time": case["t_burn"]})
            if d0 > 0:
                case.update(d0=d0, d0_inferred=True)
        if case["length"] is None and all(case[k] for k in ("mdot_ox", "of", "d0", "rate")):
            # Battista: boy yok; yakıt kütlesinden çıkar (ṁ_f = ρ·π·D̄·L·r̄)
            d_mean = case["d0"] + case["rate"] * case["t_burn"]
            case.update(length=case["mdot_ox"] / case["of"] / (
                case["rho_fuel"] * math.pi * d_mean * case["rate"]), length_inferred=True)
        cases.append(case)
    return cases


def marchable(case):
    return all(case[k] for k in ("mdot_ox", "t_burn", "d0", "length", "pc", "fuel"))


if __name__ == "__main__":
    from collections import Counter
    cs = load_cases()
    print(len(cs), "kayıt")
    for label, test in (("yürütülebilir", marchable),
                        ("yürütülebilir + geçerli", lambda c: marchable(c) and c["valid"]),
                        ("η_c* ölçülmüş", lambda c: c["eta_c_star"]),
                        ("c* ölçülmüş", lambda c: c["c_star"])):
        print(label, dict(Counter(c["campaign"] for c in cs if test(c))))
    for c in cs:
        if c["campaign"] == "karabeyoglu2003" and c.get("length_implied"):
            print(c["test_id"][20:], round(c["length_implied"], 3), round(c["length"], 3),
                  c["valid"], round(c["d_outer"], 3))
