"""Regresyon yasalarını kayıtlara karşı MOTOR KOŞUSU OLMADAN sınar.

r_tahmin = a * Ḡ_ox**n; Ḡ_ox kaydın bildirdiği yanma-ortalama akıdır (kaynak
fitlerin tanımıyla aynı taban). Yürütücü boğaz çapı eksik kayıtları koşamadığı
için bağımsız kampanyaların çoğu orada hiç görünmüyor; bu sınav onları da kullanır.
"""

from __future__ import annotations

import math
import statistics as st

from hrma.validation import record_adapters as ra
from hrma.validation.experiment_db import load_records

#: Kaynağında katkısız olan yakıt adları (metal/karbon yüklüler ayrı tutulur).
_NEAT_FUELS = {"htpb", "paraffin_sp1a", "paraffin_sasol0907_blend"}


def campaign_of(record):
    return record["test_id"].split("-")[1]


def regression_points(fuel_key, oxidizers):
    """Kayıtlardan (kampanya, test, Ḡ_ox, r_ölçüm, hükme_girer_mi) listesi."""
    rows = []
    for rec in load_records():
        prop = rec.get("propellants") or {}
        if rec["motor_type"] != "hybrid" or prop.get("hrma_fuel_key") != fuel_key:
            continue
        ox = str(prop.get("hrma_oxidizer_key") or prop.get("oxidizer") or "")
        if not ox.startswith(oxidizers):
            continue
        meas = ra.convert_block(rec.get("measured"))["si"]
        rate = meas.get("regression_rate") or meas.get("regression_rate_avg")
        gox = meas.get("gox_avg") or meas.get("gox")
        if not rate or not gox:
            continue
        flagged = bool((rec.get("anomaly") or {}).get("flag"))
        in_scope = (rec.get("model_scope") or {}).get("in_scope", True)
        rows.append({
            "campaign": campaign_of(rec), "test_id": rec["test_id"],
            "gox_gpcm2s": gox / 10.0, "rate_mmps": rate * 1e3,
            "neat": prop.get("fuel") in _NEAT_FUELS,
            "valid": (not flagged) and in_scope and prop.get("fuel") in _NEAT_FUELS,
        })
    return rows


def errors_pct(points, law):
    return [(law.rate_mmps(p["gox_gpcm2s"]) / p["rate_mmps"] - 1.0) * 100.0
            for p in points]


def summary(errors):
    return {
        "n": len(errors),
        "bias_pct": st.fmean(errors),
        "medape_pct": st.median(abs(e) for e in errors),
        "rms_pct": math.sqrt(st.fmean(e * e for e in errors)),
        "sd_pct": st.stdev(errors) if len(errors) > 1 else None,
    }


def campaign_interval(campaign_means, confidence=0.95):
    """Kampanya ortalamalarından t-aralığı (gözlem birimi kampanyadır, test değil)."""
    from scipy import stats
    k = len(campaign_means)
    if k < 2:
        return None
    mean = st.fmean(campaign_means)
    half = (stats.t.ppf(0.5 + confidence / 2.0, k - 1)
            * st.stdev(campaign_means) / math.sqrt(k))
    return mean, mean - half, mean + half


def by_campaign(points, law):
    out = {}
    for name in sorted({p["campaign"] for p in points}):
        out[name] = summary(errors_pct(
            [p for p in points if p["campaign"] == name], law))
    return out
