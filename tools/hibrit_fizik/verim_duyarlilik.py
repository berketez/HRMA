"""Karışma hesabının (M1) duyarlılığı: ağ, sürtünme, soğuk çekirdek, art oda, çekirdek çapı.

Hiçbir değişken kayıtlara bakılarak seçilmez; her satır "bu kabul değişse yanlılık
nereye giderdi" sorusuna cevaptır. Ayrıca kampanya İÇİ sıra korelasyonu yazılır:
model yalnız kampanya ortalamasını mı tutturuyor, yoksa testleri de mi ayırıyor?
"""

from __future__ import annotations

import json
import statistics as st

import numpy as np
from scipy import stats

import cstar
import hrma.analysis.hybrid_combustion_efficiency as hce
import kayitlar
import verim_sinavi as vs


def biases(rows):
    out = {}
    for name in sorted({r["campaign"] for r in rows}):
        geo = [r for r in rows if r["campaign"] == name and "eta_mix" in r]
        err = [100 * (r["eta_mix"] / r["eta"] - 1) for r in geo]
        out[name] = (round(st.fmean(err), 1), round(st.median(map(abs, err)), 1))
    return out


def main():
    base = vs.efficiency_cases()
    report = {"temel": biases(base)}
    print("temel", report["temel"])
    corr = {}
    for name in sorted({r["campaign"] for r in base}):
        geo = [r for r in base if r["campaign"] == name and "eta_mix" in r]
        if len(geo) >= 5:
            rho, p = stats.spearmanr([r["eta_mix"] for r in geo], [r["eta"] for r in geo])
            corr[name] = (len(geo), round(float(rho), 2), round(float(p), 4))
    report["kampanya_ici_sira_korelasyonu"] = corr
    print("kampanya içi Spearman (n, ρ, p):", corr)

    def variant(label, **patch):
        old = {k: getattr(hce, k) for k in patch}
        for k, v in patch.items():
            setattr(hce, k, v)
        try:
            report[label] = biases(vs.efficiency_cases())
        finally:
            for k, v in old.items():
                setattr(hce, k, v)
        print(label, report[label])

    variant("ağ 80 x 480", RADIAL_CELLS=80, AXIAL_STEPS=480)
    variant("sürtünme x0,5 (üfleme kesmesi)", HALF_FRICTION_COEFFICIENT=0.5 * 0.023)
    variant("sürtünme x2", HALF_FRICTION_COEFFICIENT=2 * 0.023)
    # Soğuk çekirdek yerine O/F 70 denge c*'ı
    cold = cstar.CStar.__init__

    def hot_core(self, name):
        cold(self, name)
        self.cold = float(self.values[1][0])
    cstar.CStar.__init__ = hot_core
    try:
        report["çekirdek de tepkir (O/F 70 dengesi)"] = biases(vs.efficiency_cases())
    finally:
        cstar.CStar.__init__ = cold
    print("çekirdek de tepkir (O/F 70 dengesi)", report["çekirdek de tepkir (O/F 70 dengesi)"])
    # Yalnız port (art oda yok sayılır)
    for r in base:
        if "eta_mix" in r:
            r["eta_mix"] = r["eta_mix_port"]
    report["art oda yok"] = biases(base)
    print("art oda yok", report["art oda yok"])
    (kayitlar.HERE / "olcum" / "verim_duyarlilik.json").write_text(
        json.dumps(report, indent=1, ensure_ascii=False, default=float) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
