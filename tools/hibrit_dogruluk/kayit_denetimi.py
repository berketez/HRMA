"""Kayıtların kaynak tanımını kaynağın KENDİ denklemiyle sınar (motor koşmaz).

Rezaei 2018 Eş. 4:  c* = ∫Pc·At dt / (mo + mf).  Kayıttaki Pc, ṁ, O/F ve c*
birlikte verildiği için  x = c*·ṁ/At − Pc  her testte hesaplanabilir. Pc mutlak
ve boğaz doğru yazılmışsa x = 0 beklenir. Ölçüm: x her testte aynı sabittir
(0,87 bar), yani raporlanan Pc GÖSTERGE basıncıdır ve sabit, test yerinin
atmosfer basıncıdır. 62 ve sonrası testlerde aynı sabit yalnız D_th = 9,0 mm ile
çıkar; Tablo 6 test 65 için 9,00 mm yazar.

Carmicino 2013 boğazı test bazında yazmaz (s. 4: "either 9.6 or 12-mm");
aynı kimlik hangi lülenin takılı olduğunu ayırır.
"""

from __future__ import annotations

import copy
import math
import statistics as st

REZAEI_THROATS_MM = (8.9, 9.0)
#: Kaynak metinde adıyla geçen iki lüle; 1 kN motorun boğazı metinde YOK,
#: 16,0 mm yalnız c* kimliğinden çıkar (çıkarım, kaynakta yazılı değil).
CARMICINO_THROATS_MM = (9.6, 12.0)
CARMICINO_1KN_THROAT_INFERRED_MM = 16.0
#: Rezaei 2018 Tablo 7: çıkış çapı.
REZAEI_EXIT_DIAMETER_MM = 22.4
#: Rezaei 2018 Tablo 4, test 67: basılı C* = 1587 m/s (kayıtta 1487 yazılı).
REZAEI_T67_PRINTED_C_STAR = 1587.0


def _area(d_mm):
    return math.pi / 4.0 * (d_mm / 1e3) ** 2


def _mdot(record):
    inp, meas = record["inputs"], record["measured"]
    ox = inp.get("mdot_ox_gps")
    ox = ox / 1e3 if ox is not None else inp["mdot_ox_kgps"]
    return ox * (1.0 + 1.0 / meas["of_ratio"])


def pressure_offset_bar(record, throat_mm, c_star=None):
    """x = c*·ṁ/At − Pc [bar]."""
    meas = record["measured"]
    c_star = meas["c_star_mps"] if c_star is None else c_star
    return (c_star * _mdot(record) / _area(throat_mm) / 1e5
            - meas["chamber_pressure_bar"])


def rezaei_offsets(records):
    """Her test için iki boğaz adayının x değeri (kayıtta ne yazıyorsa onunla)."""
    return {r["test_id"]: {d: pressure_offset_bar(r, d) for d in REZAEI_THROATS_MM}
            for r in records if "rezaei2018" in r["test_id"]}


def rezaei_resolution(records):
    """Boğaz ataması + ortam basıncı.

    Ortam basıncı, boğazı makalede test adıyla yazılı iki testten (26: Tablo 2,
    8,9 mm; 65: Tablo 6, 9,00 mm) okunur; atama kalan testlerde bu değere en
    yakın adaydır. Böylece atama kendi kendini doğrulamaz.
    """
    offs = rezaei_offsets(records)
    anchor = st.fmean([offs["hyb-rezaei2018-htpb-n2o-t26"][8.9],
                       offs["hyb-rezaei2018-htpb-n2o-t65"][9.0]])
    out = {}
    for tid, by_d in offs.items():
        d = min(by_d, key=lambda k: abs(by_d[k] - anchor))
        out[tid] = {"throat_mm": d, "offset_bar": by_d[d],
                    "outlier": abs(by_d[d] - anchor) > 0.05}
    good = [v["offset_bar"] for v in out.values() if not v["outlier"]]
    return {"tests": out, "anchor_bar": anchor,
            "ambient_bar": st.fmean(good), "ambient_sd_bar": st.stdev(good),
            "n": len(good)}


def carmicino_throat_mm(record):
    """c* kimliğinden boğaz çapı [mm] (Pc mutlak kabulüyle)."""
    meas = record["measured"]
    return 1e3 * math.sqrt(4.0 * meas["c_star_mps"] * _mdot(record)
                           / (math.pi * meas["chamber_pressure_bar"] * 1e5))


def corrected_rezaei(record, resolution):
    """Kaydın düzeltilmiş KOPYASI (mutlak Pc, boğaz, çıkış, ortam, t67 c*)."""
    rec = copy.deepcopy(record)
    info = resolution["tests"][rec["test_id"]]
    d = info["throat_mm"]
    if rec["test_id"].endswith("-t67"):
        rec["measured"]["c_star_mps"] = REZAEI_T67_PRINTED_C_STAR
        d = min(REZAEI_THROATS_MM, key=lambda k: abs(
            pressure_offset_bar(rec, k) - resolution["anchor_bar"]))
    amb = resolution["ambient_bar"]
    rec["geometry"]["throat_diameter_mm"] = d
    rec["geometry"]["expansion_ratio"] = (REZAEI_EXIT_DIAMETER_MM / d) ** 2
    rec["measured"]["chamber_pressure_bar"] += amb
    rec["inputs"]["ambient_pressure_bar"] = amb
    return rec


def runnable_carmicino(record):
    """Boğazı atanmış Carmicino KOPYASI (saf HTPB). Atanamazsa None."""
    rec = copy.deepcopy(record)
    if rec["propellants"]["fuel"] != "htpb":
        return None
    d = carmicino_throat_mm(rec)
    if "-1kn-" in rec["test_id"]:
        nominal = CARMICINO_1KN_THROAT_INFERRED_MM
    else:
        nominal = min(CARMICINO_THROATS_MM, key=lambda k: abs(k - d))
    if abs(d / nominal - 1.0) > 0.03:
        return None
    rec["geometry"]["throat_diameter_mm"] = nominal
    return rec


def initial_port_from_flux(si):
    """Ḡ_ox, r̄, ṁ_ox ve t_b tanımlarından D_0 [m]: D̄ = √(4ṁ/πḠ), D_0 = D̄ − r̄·t."""
    rate = si.get("regression_rate") or si.get("regression_rate_avg")
    gox = si.get("gox_avg") or si.get("gox")
    return math.sqrt(4.0 * si["mdot_ox"] / (math.pi * gox)) - rate * si["burn_time"]


#: Cardillo 2023 başlangıç port çapını YAZMAZ; yukarıdaki kimlik 9 geçerli testte
#: 14,7-15,0 mm verir. Aynı kimlik çapı bilinen 64 testte ortalama %0,4'ten az,
#: en çok %4,6 sapar. Yuvarlak nominal kullanılır (çıkarım, kaynakta yazılı değil).
CARDILLO_PORT_INFERRED_MM = 15.0


def runnable_cardillo(record):
    """Port çapı atanmış Cardillo KOPYASI; boğaz = baş/son ölçüm ortalaması."""
    rec = copy.deepcopy(record)
    geo, meas = rec["geometry"], rec["measured"]
    if not geo.get("throat_diameter_initial_mm") or not meas.get("c_star_mps"):
        return None
    d0 = geo.pop("throat_diameter_initial_mm")
    d1 = meas.get("throat_diameter_final_mm") or d0
    geo["throat_diameter_mm"] = math.sqrt(0.5 * (d0 ** 2 + d1 ** 2))
    geo["expansion_ratio"] = geo["nozzle_expansion_ratio"]
    geo["port_diameter_initial_mm"] = CARDILLO_PORT_INFERRED_MM
    # Adaptör "_avg" ekli ölçümleri tahminle eşlemiyor; aynı büyüklüklerdir.
    for name in ("chamber_pressure", "regression_rate"):
        for key in list(meas):
            if key.startswith(name + "_avg_"):
                meas[key.replace("_avg_", "_")] = meas.pop(key)
    return rec
