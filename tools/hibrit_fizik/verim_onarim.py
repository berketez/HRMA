"""C11 kalem 1: verim bandının bırak-bir-kampanya sınavı (A0-A9) ve kör kampanya.

Ölçüt ve aday tanımları koşudan ÖNCE commit'lendi:
``docs/scofield/raw/OH/V310/hibrit-fizik-onarim/KABUL_OLCUTU.md`` (K1-K3).
Uydurulan her sayı yalnız ÖTEKİ kampanyalardan gelir.
"""

from __future__ import annotations

import json
import math
import statistics as st

import numpy as np

import kayitlar
import yeni_kampanya
from cstar import CStar, pair_name
from hrma.analysis import hybrid_combustion_efficiency as hce
from hrma.analysis import hybrid_regression_models as hrm

NEW = yeni_kampanya.CAMPAIGN


def rows():
    """Verimi ölçülmüş geçerli ateşlemeler ve aday değişkenleri."""
    tables, flames, out = {}, {}, []
    for c in kayitlar.load_cases() + yeni_kampanya.cases():
        if not c["valid"] or not c["of"] or not c["pc"]:
            continue
        name = pair_name(c)
        table = tables.setdefault(name, CStar(name))
        if c["c_star"]:
            eta = c["c_star"] / table(c["of"], c["pc"])
        elif c["eta_c_star"]:
            eta = c["eta_c_star"]
        else:
            continue
        row = {"test_id": c["test_id"], "campaign": c["campaign"], "eta": eta,
               "eta_source": c["eta_c_star"], "of": c["of"], "Pc": c["pc"]}
        if c["mdot_ox"] and c["gox"] and c["length"]:
            d = math.sqrt(4.0 * c["mdot_ox"] / (math.pi * c["gox"]))
            key = (c["fuel"], c["oxidizer"])
            if key not in flames:
                ts = (hrm.FUEL_SURFACE[c["fuel"]].surface_temperature_k
                      if c["fuel"] in hrm.FUEL_SURFACE
                      else hrm.MeltProperties().vaporization_temperature_k)
                flames[key] = hrm.flame_state(
                    c["fuel"], "gox" if c["oxidizer"] == "gox" else "n2o", 2.0e6, ts)
            fl = flames[key]
            l_post = c["l_post"] or (max(c["l_chamber"] - c["length"], 1e-3)
                                     if c["l_chamber"] else None)
            d_c = c["d_outer"] if l_post else None
            m_f = c["mdot_ox"] / c["of"]
            mix = hce.mixing_efficiency(c["mdot_ox"], m_f, d, c["length"], fl.viscosity_pa_s,
                                        lambda z: table.of_z(z, c["pc"]), d_c, l_post)
            volume = math.pi / 4 * (d ** 2 * c["length"]
                                    + (d_c ** 2 * l_post if l_post else 0.0))
            row.update(eta_mix=mix["eta_mixing"], Gox=c["gox"], post=mix["post_chamber_status"],
                       LD=c["length"] / d + (l_post / d_c if l_post else 0.0),
                       tau=hce.residence_time_s(c["pc"], volume, c["mdot_ox"] + m_f,
                                                fl.temperature_k, fl.molecular_weight_kg_kmol))
            if c["d_throat"]:
                row["Lstar"] = volume / (math.pi / 4 * c["d_throat"] ** 2)
            if l_post:
                row["LpostD"] = l_post / d_c
        out.append(row)
    return out


#: aday: (karışma merkezli mi, değişken)
CANDIDATES = {"A0 sabit": (False, None), "A1 karışma": (True, None),
              "A2 Pc": (False, "Pc"), "A3 L*": (False, "Lstar"), "A4 L/D": (False, "LD"),
              "A5 G_ox": (False, "Gox"), "A6 kalma süresi": (False, "tau"),
              "A7 L_art/D": (False, "LpostD"), "A8 karışma+Pc": (True, "Pc"),
              "A9 karışma+G_ox": (True, "Gox")}


def usable(data, mixing, field):
    return [r for r in data if (not mixing or "eta_mix" in r) and (field is None or field in r)]


def fit(train, mixing, field):
    """(a, b): kampanyalar eşit ağırlıkta en küçük kareler; b yalnız ``field`` varsa."""
    if field is None:
        return 0.0, 0.0
    size = {}
    for r in train:
        size[r["campaign"]] = size.get(r["campaign"], 0) + 1
    w = np.array([1.0 / math.sqrt(size[r["campaign"]]) for r in train])
    x = np.array([math.log(r[field]) for r in train])
    y = np.array([math.log(r["eta"] / (r["eta_mix"] if mixing else 1.0)) for r in train])
    a, b = np.linalg.lstsq(np.c_[w, w * x], w * y, rcond=None)[0]
    return float(a), float(b)


def held_out(data, held, mixing, field, train_names=None):
    """``held`` kampanyasının, ötekilerden kurulan bandla kapsaması."""
    data = usable(data, mixing, field)
    test = [r for r in data if r["campaign"] == held]
    train = [r for r in data if r["campaign"] != held
             and (train_names is None or r["campaign"] in train_names)]
    if not test or len({r["campaign"] for r in train}) < 2:
        return None
    a, b = fit(train, mixing, field)

    def centre(r):
        base = r["eta_mix"] if mixing else 1.0
        return base * (math.exp(a + b * math.log(r[field])) if field else 1.0)
    groups = {}
    for r in train:
        groups.setdefault(r["campaign"], []).append(r["eta"] / centre(r))
    band = hce.predictive_band(groups)
    inside, half, err = [], [], []
    for r in test:
        c = centre(r)
        inside.append(band["low"] * c <= r["eta"] <= band["high"] * c)
        half.append(0.5 * (band["high"] - band["low"]) * c)
        err.append(100.0 * (band["center"] * c / r["eta"] - 1.0))
    return {"n": len(test), "kapsama": sum(inside) / len(inside), "yarı genişlik": st.fmean(half),
            "yanlılık": st.fmean(err), "b": b, "eğitim kampanyası": len(groups),
            "low": band["low"], "high": band["high"]}


def rezaei_split(data):
    """K3: Rezaei'de η'nın iki tabanı ve kapsamaya etkisi (hüküm değil, kök)."""
    curve = np.asarray(json.loads((kayitlar.ROOT / "tools" / "hibrit_dogruluk"
                                   / "sekil_noktalari.json").read_text(encoding="utf-8"))
                       ["fig13"]["cea_c_star"])
    order = np.argsort(curve[:, 0])
    table = CStar("htpb-n2o-liquid")
    out, swapped = [], []
    for r in data:
        if r["campaign"] != "rezaei2018":
            swapped.append(r)
            continue
        hrma = table(r["of"], r["Pc"])
        paper = float(np.interp(r["of"], curve[order, 0], curve[order, 1]))
        out.append((r["eta"], r["eta"] * hrma / paper, hrma / paper))
        swapped.append({**r, "eta": r["eta"] * hrma / paper})
    block = {"HRMA kuramına göre η ortanca": st.median(v[0] for v in out),
             "kaynağın CEA eğrisine göre η ortanca": st.median(v[1] for v in out),
             "HRMA c* / kaynak c* ortanca": st.median(v[2] for v in out)}
    for label in ("A0 sabit", "A1 karışma", "A9 karışma+G_ox"):
        block[f"{label}, kapsama (kaynak tabanı)"] = {
            n: round(held_out(swapped, n, *CANDIDATES[label])["kapsama"], 3)
            for n in sorted({r["campaign"] for r in swapped})}
    return block


def within_campaign(data):
    """Kampanya içi sıra korelasyonu: η_karışma testleri de ayırıyor mu?"""
    from scipy import stats
    out = {}
    for n in sorted({r["campaign"] for r in data}):
        sub = [r for r in data if r["campaign"] == n and "eta_mix" in r]
        if len(sub) >= 5:
            rho, p = stats.spearmanr([r["eta_mix"] for r in sub], [r["eta"] for r in sub])
            out[n] = (len(sub), round(float(rho), 2), round(float(p), 4))
    return out


def main():
    data = rows()
    names = sorted({r["campaign"] for r in data})
    old = [n for n in names if n != NEW]
    report = {"rows": data, "kampanya": {}, "kör (K1)": {}, "LOCO (K2)": {}}
    for n in names:
        sub = [r for r in data if r["campaign"] == n]
        mix = [r for r in sub if "eta_mix" in r]
        src = [r["eta_source"] for r in sub if r["eta_source"]]
        report["kampanya"][n] = {
            "n": len(sub), "η ortanca": st.median(r["eta"] for r in sub),
            "kaynağın η'sı ortanca": st.median(src) if src else None,
            "η_karışma ortanca": st.median(r["eta_mix"] for r in mix) if mix else None,
            "oran ortanca": st.median(r["eta"] / r["eta_mix"] for r in mix) if mix else None}
    for label, (mixing, field) in CANDIDATES.items():
        report["kör (K1)"][label] = held_out(data, NEW, mixing, field, old)
        report["LOCO (K2)"][label] = {n: held_out(data, n, mixing, field) for n in names}
    verdict = {}
    width0 = {n: c["yarı genişlik"] for n, c in report["LOCO (K2)"]["A0 sabit"].items()}
    for label, cells in report["LOCO (K2)"].items():
        got = {n: c for n, c in cells.items() if c}
        verdict[label] = {
            "sınanan kampanya": len(got), "en düşük kapsama": min(c["kapsama"] for c in got.values()),
            "nerede": min(got, key=lambda n: got[n]["kapsama"]),
            "ortalama yarı genişlik": st.fmean(c["yarı genişlik"] for c in got.values()),
            "aynı kampanyalarda A0": st.fmean(width0[n] for n in got),
            "benimsenir": bool(len(got) == len(names)
                               and all(c["kapsama"] >= 0.8 for c in got.values())
                               and st.fmean(c["yarı genişlik"] for c in got.values())
                               <= st.fmean(width0[n] for n in got))}
    report["hüküm"] = verdict
    report["kök (K3)"] = rezaei_split(data)
    report["kampanya içi Spearman (n, ρ, p)"] = within_campaign(data)
    a, b = fit(usable(data, True, "Gox"), True, "Gox")
    groups = {}
    for r in usable(data, True, "Gox"):
        groups.setdefault(r["campaign"], []).append(
            r["eta"] / (r["eta_mix"] * math.exp(a + b * math.log(r["Gox"]))))
    report["bütün kampanyalar, A9"] = {"a": a, "b": b, **hce.predictive_band(groups)}
    report["A9 kampanya istatistiği"] = {
        n: [st.median(v), st.stdev(v) if len(v) > 1 else None, len(v)] for n, v in groups.items()}
    report["A9 b (kampanya dışarıda)"] = {
        n: c["b"] for n, c in report["LOCO (K2)"]["A9 karışma+G_ox"].items()}
    (kayitlar.HERE / "olcum" / "verim_onarim.json").write_text(
        json.dumps(report, indent=1, ensure_ascii=False, default=float) + "\n", encoding="utf-8")
    for n, v in report["kampanya"].items():
        print(n, {k: round(x, 3) if isinstance(x, float) else x for k, x in v.items()})
    for key in ("kök (K3)", "kampanya içi Spearman (n, ρ, p)", "bütün kampanyalar, A9",
                "A9 kampanya istatistiği", "A9 b (kampanya dışarıda)"):
        print("--", key)
        for k, v in report[key].items():
            print("  ", k, v)
    print("-- kör kampanya", NEW)
    for k, v in report["kör (K1)"].items():
        print(f"  {k:18s}", None if v is None else {a: round(b, 3) for a, b in v.items()})
    print("-- bırak-bir-kampanya: kapsama")
    for k, v in report["LOCO (K2)"].items():
        print(f"  {k:18s}", {n[:6]: None if c is None else (c["n"], round(c["kapsama"], 2),
                                                            round(c["yarı genişlik"], 3))
                             for n, c in v.items()})
        print(" " * 20, {a: round(b, 3) if isinstance(b, float) else b
                         for a, b in verdict[k].items()})


if __name__ == "__main__":
    main()
