"""Sapmaların kök ayrıştırması — ``olcum/*.json`` üzerinden, motor koşmadan.

    python tools/hibrit_dogruluk/ayristirma.py      -> olcum/ayristirma.json

Oda basıncı için terimler çarpımsaldır, bu yüzden log uzayında TOPLANIR:
    Pc_model/Pc_ölçüm = (1/η_c*) · (C_D,kaynak/C_D,HRMA) · (Ā_t/A_t0)
                        · (Pc,mutlak/Pc,rapor) · (c*_HRMA/c*_kuram,kaynak)
Her terim kaydın bildirdiği sayıdan ya da kaynağın kendi tanımından gelir;
modele geri BESLENMEZ (yalnız teşhis).
"""

from __future__ import annotations

import json
import math
import pathlib
import statistics as st
import sys

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for p in (str(ROOT), str(HERE)):
    if p not in sys.path:
        sys.path.insert(0, p)

import kayit_denetimi as kd  # noqa: E402
import motor_olcumu as mo  # noqa: E402
import yasa_sinavi as ys  # noqa: E402
from kaynaklar import DORAN_2007_HTPB_N2O, product_law  # noqa: E402

G0 = 9.80665


def _records():
    from hrma.validation.experiment_db import load_records
    return {r["test_id"]: r for r in load_records()}


def pct(log_mean):
    return (math.exp(log_mean) - 1.0) * 100.0


def _err(entry, q):
    return 1.0 + entry["scores"][q]["error_pct"] / 100.0


# --- 1. Kapalı form regresyon ortalaması -------------------------------------

def mean_rate_closed_form(mdot_ox, d0, t_burn, a_si, n):
    """dD/dt = 2·a·(4ṁ/π)^n·D^(−2n) yasasının tam çözümünden r̄ = (D_s−D_0)/2t."""
    k = 2.0 * n + 1.0
    d1 = (d0 ** k + 2.0 * k * a_si * (4.0 * mdot_ox / math.pi) ** n
          * t_burn) ** (1.0 / k)
    return (d1 - d0) / (2.0 * t_burn), d1


def mean_rate_average_diameter(mdot_ox, d0, t_burn, a_si, n):
    """Kaynak fitlerin tanımı: Ḡ = 4ṁ/(π·((D_0+D_s)/2)²), D_s kendi içinde tutarlı."""
    d1 = d0
    for _ in range(200):
        dm = 0.5 * (d0 + d1)
        new = d0 + 2.0 * t_burn * a_si * (4.0 * mdot_ox / (math.pi * dm * dm)) ** n
        if abs(new - d1) < 1e-14:
            break
        d1 = new
    return (d1 - d0) / (2.0 * t_burn), d1


def flux_definition(records, base):
    """Motor ⟷ kapalı form farkı ve akı tanımının etkisi (K8)."""
    engine_gap, definition_gap, total_gap = [], [], []
    total = mo.load("toplam_aki")
    for tid in mo.cell(base, "regression_rate"):
        rec = records[tid]
        si = mo._si(rec)
        fuel = rec["propellants"]["hrma_fuel_key"]
        law = product_law(fuel)
        args = (si["mdot_ox"], si["port_diameter_initial"], si["burn_time"],
                law.a_si, law.n)
        exact = mean_rate_closed_form(*args)[0]
        engine_gap.append(base[tid]["predictions"]["regression_rate"] / exact - 1.0)
        definition_gap.append(exact / mean_rate_average_diameter(*args)[0] - 1.0)
        total_gap.append(total[tid]["predictions"]["regression_rate"]
                         / base[tid]["predictions"]["regression_rate"] - 1.0)
    return {
        "engine_vs_closed_form_max_rel": max(abs(v) for v in engine_gap),
        "local_vs_average_diameter_pct": {
            "mean": st.fmean(definition_gap) * 100,
            "max_abs": max(abs(v) for v in definition_gap) * 100},
        "total_flux_lift_pct": {"mean": st.fmean(total_gap) * 100,
                                "min": min(total_gap) * 100,
                                "max": max(total_gap) * 100},
    }


# --- 2. Oda basıncı ----------------------------------------------------------

def _paper_cea():
    d = json.loads((HERE / "sekil_noktalari.json").read_text(encoding="utf-8"))
    p = np.asarray(d["fig13"]["cea_c_star"])

    def f(of):
        # Eğri O/F 3,05'te başlar; 2,93 için uç eğimle uzatılır (ekstrapolasyon).
        if of < p[0, 0]:
            slope = (p[4, 1] - p[0, 1]) / (p[4, 0] - p[0, 0])
            return p[0, 1] + slope * (of - p[0, 0])
        return float(np.interp(of, p[:, 0], p[:, 1]))
    return f


def pressure_terms(records, base):
    """Kampanya başına log-ortalama terimler [%]."""
    out = {}
    cea = _paper_cea()
    res = kd.rezaei_resolution([r for r in records.values()
                                if "rezaei2018" in r["test_id"]])
    rows = {k: [] for k in ("toplam", "verim", "cd", "bogaz", "basinc", "kuram")}
    for tid in mo.cell(base, "chamber_pressure", "rezaei2018"):
        raw, fix = records[tid], kd.corrected_rezaei(records[tid], res)
        of = raw["measured"]["of_ratio"]
        c_meas = fix["measured"]["c_star_mps"]
        c_model = base[tid]["predictions"]["c_star"]
        rows["toplam"].append(math.log(_err(base[tid], "chamber_pressure")))
        rows["verim"].append(math.log(cea(of) / c_meas))
        rows["kuram"].append(math.log(c_model / cea(of)))
        rows["cd"].append(math.log(1.0 / 0.98))
        rows["bogaz"].append(2.0 * math.log(fix["geometry"]["throat_diameter_mm"]
                                            / raw["geometry"]["throat_diameter_mm"]))
        rows["basinc"].append(math.log(fix["measured"]["chamber_pressure_bar"]
                                       / raw["measured"]["chamber_pressure_bar"]))
    out["rezaei2018"] = _terms(rows)

    rows = {k: [] for k in ("toplam", "verim", "cd", "bogaz_ve_kuram")}
    detail = []
    for tid in mo.cell(base, "chamber_pressure", "karabeyoglu2003"):
        rec = records[tid]
        eta = rec["measured"]["c_star_efficiency"]
        total = math.log(_err(base[tid], "chamber_pressure"))
        cd = math.log(mo.KARABEYOGLU_NOZZLE_CD / 0.98)
        rows["toplam"].append(total)
        rows["verim"].append(math.log(1.0 / eta))
        rows["cd"].append(cd)
        rest = total - math.log(1.0 / eta) - cd
        rows["bogaz_ve_kuram"].append(rest)
        detail.append((tid, math.exp(rest)))
    out["karabeyoglu2003"] = _terms(rows)
    out["karabeyoglu2003"]["erosion"] = erosion_check(records, detail)

    carm = mo.load("carmicino_taban")
    rows = {k: [] for k in ("toplam", "verim", "cd", "kuram")}
    for tid in mo.cell(carm, "chamber_pressure"):
        rec = records[tid]
        c_meas = rec["measured"]["c_star_mps"]
        eta = rec["measured"]["c_star_efficiency"]
        rows["toplam"].append(math.log(_err(carm[tid], "chamber_pressure")))
        rows["verim"].append(math.log(1.0 / eta))
        rows["cd"].append(math.log(1.0 / 0.98))
        rows["kuram"].append(math.log(carm[tid]["predictions"]["c_star"]
                                      / (c_meas / eta)))
    out["carmicino2013"] = _terms(rows)
    return out


def _terms(rows):
    named = {k: st.fmean(v) for k, v in rows.items()}
    parts = sum(v for k, v in named.items() if k != "toplam")
    return {"n": len(rows["toplam"]),
            "terms_pct": {k: pct(v) for k, v in named.items()},
            "residual_pct": pct(named["toplam"] - parts),
            "sd_pct": {k: 100.0 * st.stdev(v) for k, v in rows.items()}}


def erosion_check(records, detail):
    """Ölçümden çıkan Ā_t/A_t0 ⟷ ürünün yayımlanmış grafit bandı (K6)."""
    from hrma.analysis import transient_ballistics as tb
    lo, hi = tb.GRAPHITE_A_REF_BAND_MM_S
    rows, x = [], []
    for tid, ratio in detail:
        rec = records[tid]
        si = mo._si(rec)
        d0 = mo.throat_diameter_m(rec) * 1e3
        pc_bar = si["chamber_pressure"] / 1e5
        t = si["burn_time"]
        pred = [mean_area_ratio(a * pc_bar / tb.THROAT_EROSION_PC_REF_BAR, t, d0)
                for a in (lo, hi)]
        rows.append({"test_id": tid, "measured": ratio, "band_low": pred[0],
                     "band_high": pred[1]})
        x.append(pc_bar * t / d0)
    y = [r["measured"] for r in rows]
    return {
        "measured_mean": st.fmean(y), "measured_sd": st.stdev(y),
        "band_low_mean": st.fmean(r["band_low"] for r in rows),
        "band_high_mean": st.fmean(r["band_high"] for r in rows),
        "high_minus_measured_points": {
            "mean": 100 * st.fmean(r["band_high"] - r["measured"] for r in rows),
            "max_abs": 100 * max(abs(r["band_high"] - r["measured"]) for r in rows)},
        "corr_with_pc_t_over_d": float(np.corrcoef(x, y)[0, 1]),
        "rows": rows,
    }


def mean_area_ratio(rate_mm_s, t_s, d0_mm):
    """Sabit yarıçap gerilemesinde zaman-ortalama alan / başlangıç alanı."""
    s = rate_mm_s * t_s / (d0_mm / 2.0)
    return 1.0 + s + s * s / 3.0


def rezaei_erosion(records):
    """Aynı bant Rezaei'de ne öngörür; ölçülen oran 1 (sabit x bunu gösterir)."""
    from hrma.analysis import transient_ballistics as tb
    res = kd.rezaei_resolution([r for r in records.values()
                                if "rezaei2018" in r["test_id"]])
    lo, hi = tb.GRAPHITE_A_REF_BAND_MM_S
    vals = {"low": [], "high": []}
    short, long_ = [], []
    for tid, info in res["tests"].items():
        if info["outlier"]:
            continue
        rec = records[tid]
        pc, t = rec["measured"]["chamber_pressure_bar"], rec["inputs"]["burn_time_s"]
        for key, a in (("low", lo), ("high", hi)):
            vals[key].append(mean_area_ratio(
                a * pc / tb.THROAT_EROSION_PC_REF_BAR, t, info["throat_mm"]))
        (short if t < 2.0 else long_).append(info["offset_bar"])
    return {"ambient_bar": res["ambient_bar"], "ambient_sd_bar": res["ambient_sd_bar"],
            "n": res["n"],
            "offset_short_burn_bar": st.fmean(short), "n_short": len(short),
            "offset_long_burn_bar": st.fmean(long_), "n_long": len(long_),
            "band_low_mean_area_ratio": st.fmean(vals["low"]),
            "band_high_mean_area_ratio": st.fmean(vals["high"])}


# --- 3. Yanma verimi: kampanya dışarıda bırakma (K7) --------------------------

def efficiency_loco(records, base):
    """Pc_model/Pc_ölçüm × η̄_diğer. Rezaei düzeltilmiş kayıtla alınır."""
    fixed, carm = mo.load("kayit_rezaei"), mo.load("carmicino_taban")
    ratio = {
        "rezaei2018": [_err(e, "chamber_pressure") for e in (
            fixed[t] for t in mo.cell(fixed, "chamber_pressure", "rezaei2018"))],
        "karabeyoglu2003": [_err(e, "chamber_pressure") for e in (
            base[t] for t in mo.cell(base, "chamber_pressure", "karabeyoglu2003"))],
        "carmicino2013": [_err(e, "chamber_pressure") for e in (
            carm[t] for t in mo.cell(carm, "chamber_pressure"))],
    }
    # Kampanyanın kendi "gereken çarpanı" (1/oran); LOCO sabiti diğerlerinden.
    need = {c: math.exp(-st.fmean(math.log(v) for v in vals))
            for c, vals in ratio.items()}
    out = {}
    for c, vals in ratio.items():
        const = math.exp(st.fmean(math.log(need[o]) for o in need if o != c))
        errs = [(v * const - 1.0) * 100.0 for v in vals]
        out[c] = {"needed_factor": need[c], "loco_constant": const,
                  "before": ys.summary([(v - 1.0) * 100 for v in vals]),
                  "after": ys.summary(errs)}
    return out


# --- 4. İtki katsayısı -------------------------------------------------------

def thrust_coefficient(variants=("taban", "eps_rezaei", "eps_ortam_rezaei",
                                 "kayit_rezaei")):
    out = {}
    for name in variants:
        res = mo.load(name)
        errs = []
        for tid in mo.cell(res, "isp", "rezaei2018"):
            e = res[tid]
            errs.append((_err(e, "isp") / _err(e, "c_star") - 1.0) * 100.0)
        out[name] = {"c_f": ys.summary(errs), "isp": ys.summary(
            [s["error_pct"] for s in mo.cell(res, "isp", "rezaei2018").values()])}
    return out


def thrust_coefficient_at_measured_pressure(records):
    """C_F'yi modelin değil ÖLÇÜLEN (mutlak) basınca taşır.

    Düşük genişleme oranlı motorda model Pc'si yüksek çıkınca (η_c* = 1) C_F de
    yükselir; bu, C_F modelinin hatası değildir. Ekli akışta C_F = C_F,vak − ε·Pa/Pc
    olduğundan fark kapalı formdur.
    """
    from hrma.constants import NOZZLE_FRICTION_LOSS_FRACTION_DEFAULT
    eta_f = 1.0 - NOZZLE_FRICTION_LOSS_FRACTION_DEFAULT

    def shifted(entry, eps, pa_bar, pc_bar):
        cf = entry["predictions"]["isp"] * G0 / entry["predictions"]["c_star"]
        pm = entry["predictions"]["chamber_pressure"] / 1e5
        return cf - eta_f * eps * pa_bar * (1.0 / pc_bar - 1.0 / pm)

    out = {}
    card = mo.load("cardillo")
    errs = []
    for tid in mo.cell(card, "isp"):
        rec = records[tid]
        cf = shifted(card[tid], rec["geometry"]["nozzle_expansion_ratio"], 1.0,
                     rec["measured"]["chamber_pressure_avg_bar"])
        errs.append((cf / rec["measured"]["thrust_coefficient"] - 1.0) * 100.0)
    out["cardillo2023"] = ys.summary(errs)
    fixed = mo.load("kayit_rezaei")
    res = kd.rezaei_resolution([r for r in records.values()
                                if "rezaei2018" in r["test_id"]])
    errs = []
    for tid in mo.cell(fixed, "isp", "rezaei2018"):
        rec = kd.corrected_rezaei(records[tid], res)
        cf = shifted(fixed[tid], rec["geometry"]["expansion_ratio"],
                     rec["inputs"]["ambient_pressure_bar"],
                     rec["measured"]["chamber_pressure_bar"])
        meas = rec["measured"]["isp_s"] * G0 / rec["measured"]["c_star_mps"]
        errs.append((cf / meas - 1.0) * 100.0)
    out["rezaei2018"] = ys.summary(errs)
    return out


# --- 5. Hücreler: uyarlama verisi / bağımsız ----------------------------------

def cells():
    out = {}
    quantities = ("c_star", "chamber_pressure", "isp", "port_diameter_final",
                  "regression_rate")
    for name in ("taban", "oneri"):
        res = mo.load(name)
        out[name] = {}
        for q in quantities:
            block = {}
            for camp in (None, "rezaei2018", "karabeyoglu2003"):
                errs = [s["error_pct"] for s in mo.cell(res, q, camp).values()]
                if errs:
                    block[camp or "hepsi"] = ys.summary(errs)
            out[name][q] = block
    card = mo.load("cardillo")
    out["cardillo"] = {q: ys.summary([s["error_pct"]
                                      for s in mo.cell(card, q).values()])
                       for q in ("c_star", "chamber_pressure", "isp",
                                 "regression_rate")}
    for name in ("carmicino_taban", "carmicino_oneri"):
        res = mo.load(name)
        out[name] = {q: ys.summary([s["error_pct"] for s in mo.cell(res, q).values()])
                     for q in ("c_star", "chamber_pressure")}
        recs = _records()
        # Adaptör 'regression_rate_avg' anahtarını tahminle eşlemiyor; burada
        # aynı tahmin kaydın ölçümüyle doğrudan kıyaslanır.
        out[name]["regression_rate"] = ys.summary([
            (res[t]["predictions"]["regression_rate"] * 1e3
             / recs[t]["measured"]["regression_rate_avg_mmps"] - 1.0) * 100.0
            for t in sorted(res)])
    return out


def campaign_level():
    """Bağımsız kampanya ortalamaları ve t-aralığı (gözlem birimi: kampanya)."""
    records = _records()
    base, prop = mo.load("taban"), mo.load("oneri")
    fixed, carm = mo.load("kayit_rezaei"), mo.load("carmicino_taban")
    carm_new, card = mo.load("carmicino_oneri"), mo.load("cardillo")

    def mean(res, q, camp=None):
        vals = [s["error_pct"] for s in mo.cell(res, q, camp).values()]
        return st.fmean(vals)

    def mean_rate(res):
        return st.fmean(
            (e["predictions"]["regression_rate"] * 1e3
             / records[t]["measured"]["regression_rate_avg_mmps"] - 1.0) * 100.0
            for t, e in res.items() if not e["anomaly"])

    sets = {
        "regression_rate_bugun": {
            "rezaei2018": mean(base, "regression_rate", "rezaei2018"),
            "carmicino2013": mean_rate(carm),
            "cardillo2023": mean(card, "regression_rate")},
        "regression_rate_oneri": {
            "rezaei2018": mean(prop, "regression_rate", "rezaei2018"),
            "carmicino2013": mean_rate(carm_new),
            "cardillo2023": mean(card, "regression_rate")},
        "chamber_pressure_bugun_kayitla": {
            "rezaei2018": mean(base, "chamber_pressure", "rezaei2018"),
            "karabeyoglu2003": mean(base, "chamber_pressure", "karabeyoglu2003"),
            "carmicino2013": mean(carm, "chamber_pressure"),
            "cardillo2023": mean(card, "chamber_pressure")},
        "chamber_pressure_duzeltilmis_kayitla": {
            "rezaei2018": mean(fixed, "chamber_pressure", "rezaei2018"),
            "karabeyoglu2003": mean(base, "chamber_pressure", "karabeyoglu2003"),
            "carmicino2013": mean(carm, "chamber_pressure"),
            "cardillo2023": mean(card, "chamber_pressure")},
    }
    return {k: {"campaign_means_pct": v,
                "mean_and_t95": ys.campaign_interval(list(v.values()))}
            for k, v in sets.items()}


def law_level():
    out = {}
    for fuel, oxs, laws in (
            ("htpb", ("n2o",), (product_law("htpb"), DORAN_2007_HTPB_N2O)),
            ("paraffin", ("gox",), (product_law("paraffin"),))):
        pts = [p for p in ys.regression_points(fuel, oxs) if p["valid"]]
        for law in laws:
            per = ys.by_campaign(pts, law)
            indep = [c for c in per if not (fuel == "paraffin"
                                            and c == "karabeyoglu2003")]
            ho = [p for p in pts if p["campaign"] in indep]
            out[law.key] = {
                "by_campaign": per,
                "independent_pool": ys.summary(ys.errors_pct(ho, law)),
                "independent_campaign_t95": ys.campaign_interval(
                    [per[c]["bias_pct"] for c in indep]),
            }
    return out


def main():
    records = _records()
    base = mo.load("taban")
    result = {
        "cells": cells(),
        "law_level": law_level(),
        "flux_definition": flux_definition(records, base),
        "pressure_terms": pressure_terms(records, base),
        "rezaei_pressure_basis_and_erosion": rezaei_erosion(records),
        "efficiency_loco": efficiency_loco(records, base),
        "thrust_coefficient": thrust_coefficient(),
        "thrust_coefficient_at_measured_pressure":
            thrust_coefficient_at_measured_pressure(records),
        "campaign_level": campaign_level(),
        "cd_unity_pressure_shift_pct": st.fmean(
            mo.load("cd_bir")[t]["predictions"]["chamber_pressure"]
            / base[t]["predictions"]["chamber_pressure"] - 1.0
            for t in mo.cell(base, "chamber_pressure")) * 100.0,
    }
    (mo.OUT_DIR / "ayristirma.json").write_text(
        json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return result


if __name__ == "__main__":
    print(json.dumps(main(), indent=1, ensure_ascii=False))
