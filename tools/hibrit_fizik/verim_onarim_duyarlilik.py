"""Karışma merkezli bandın kapsaması, karışma hesabının kabullerine ne kadar bağlı?

Hüküm vermez: her satırda bir kabul değişir, bant öteki kampanyalardan yeniden kurulur.
"""

import json

import kayitlar
import verim_onarim as vo
from hrma.analysis import hybrid_combustion_efficiency as hce

VARIANTS = {"temel": {}, "sürtünme x0,5": {"HALF_FRICTION_COEFFICIENT": 0.0115},
            "sürtünme x2": {"HALF_FRICTION_COEFFICIENT": 0.046},
            "ağ 80 x 480": {"RADIAL_CELLS": 80, "AXIAL_STEPS": 480}}


def main():
    report = {}
    for label, patch in VARIANTS.items():
        old = {k: getattr(hce, k) for k in patch}
        for k, v in patch.items():
            setattr(hce, k, v)
        try:
            data = vo.rows()
        finally:
            for k, v in old.items():
                setattr(hce, k, v)
        names = sorted({r["campaign"] for r in data})
        row = {}
        for cand in ("A0 sabit", "A1 karışma", "A9 karışma+G_ox"):
            cells = {n: vo.held_out(data, n, *vo.CANDIDATES[cand]) for n in names}
            low = min(cells, key=lambda n: cells[n]["kapsama"])
            row[cand] = {"en düşük kapsama": round(cells[low]["kapsama"], 3), "nerede": low,
                         "kampanya geçen": sum(c["kapsama"] >= 0.8 for c in cells.values()),
                         "ortalama yarı genişlik": round(
                             sum(c["yarı genişlik"] for c in cells.values()) / len(cells), 3)}
        report[label] = row
        print(label, row, flush=True)
    (kayitlar.HERE / "olcum" / "verim_onarim_duyarlilik.json").write_text(
        json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
