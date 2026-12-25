"""``olcum/*.json`` -> KAYIT_TABLOSU.md (kayıt kayıt, motor koşmadan)."""

from __future__ import annotations

import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE)]

import motor_olcumu as mo  # noqa: E402

COLS = (("chamber_pressure", "Pc"), ("regression_rate", "r"),
        ("port_diameter_final", "D_son"), ("isp", "Isp"), ("c_star", "c*"))


def _fmt(entry, q):
    s = entry["scores"].get(q)
    return "–" if s is None else f"{s['error_pct']:+.1f}".replace(".", ",")


def _class(tid, e):
    if not e["in_scope"]:
        return "kapsam dışı"
    if e["anomaly"]:
        return "anomali"
    if "karabeyoglu2003" in tid:
        return "r: uyarlama verisi; Pc: bağımsız"
    return "bağımsız"


def _rate_error(tid, e, records):
    """Adaptörün 'regression_rate_avg' diye skorlamadığı ölçüm için r hatası."""
    rate = (records[tid].get("measured") or {}).get("regression_rate_avg_mmps")
    if "regression_rate" in e["scores"] or not rate:
        return _fmt(e, "regression_rate")
    err = (e["predictions"]["regression_rate"] * 1e3 / rate - 1.0) * 100.0
    return f"{err:+.1f}".replace(".", ",")


def main():
    from hrma.validation.experiment_db import load_records
    records = {r["test_id"]: r for r in load_records()}
    base, prop = mo.load("taban"), mo.load("oneri")
    out = ["# Kayıt kayıt sapma tablosu", "",
           "Üretim: `python tools/hibrit_dogruluk/tablo.py`. İşaretli hata % = "
           "(tahmin − ölçüm)/ölçüm. `T` bugünkü ürün, `Ö` öneri (Doran katsayısı + "
           "düzeltilmiş Rezaei kayıtları).", "",
           "## Yürütücünün bugün koştuğu 48 kayıt", "",
           "| Kayıt | Küme | " + " | ".join(
               f"{n} T | {n} Ö" for _, n in COLS) + " |",
           "|---|---|" + "---|" * (2 * len(COLS))]
    for tid in sorted(base):
        cells = " | ".join(f"{_fmt(base[tid], q)} | {_fmt(prop[tid], q)}"
                           for q, _ in COLS)
        out.append(f"| {tid[4:]} | {_class(tid, base[tid])} | {cells} |")
    out += ["", "## Bugün koşmayan, bu işte koşulabilir hâle getirilen kampanyalar", "",
            "Carmicino boğazı c* kimliğinden (0,2 kN: 9,6 mm; 1 kN: 16,0 mm), Cardillo "
            "port çapı akı tanımından (15,0 mm) çıkarıldı.", "",
            "| Kayıt | Küme | Pc | r T | r Ö | Isp | c* |", "|---|---|---|---|---|---|---|"]
    ct, co, cd = (mo.load(v) for v in ("carmicino_taban", "carmicino_oneri", "cardillo"))
    for tid in sorted(ct):
        out.append(f"| {tid[4:]} | {_class(tid, ct[tid])} | {_fmt(ct[tid], 'chamber_pressure')} "
                   f"| {_rate_error(tid, ct[tid], records)} | {_rate_error(tid, co[tid], records)} "
                   f"| – | {_fmt(ct[tid], 'c_star')} |")
    for tid in sorted(cd):
        r = _rate_error(tid, cd[tid], records)
        out.append(f"| {tid[4:]} | {_class(tid, cd[tid])} | {_fmt(cd[tid], 'chamber_pressure')} "
                   f"| {r} | {r} | {_fmt(cd[tid], 'isp')} | {_fmt(cd[tid], 'c_star')} |")
    (HERE / "KAYIT_TABLOSU.md").write_text("\n".join(out) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
