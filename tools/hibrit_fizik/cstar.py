"""Kuramsal c*(O/F, P) tablosu: HRMA'nın kendi denge çözücüsü, JSON önbellekli."""

from __future__ import annotations

import json
import math
import warnings

import numpy as np

import kayitlar

PATH = kayitlar.HERE / "olcum" / "cstar.json"
#: O/F 0,4 dışarıda: HRMA orada denge kökü bulamayıp ampirik sıcaklığa düşüyor.
OF_GRID = (0.6, 0.8, 1.0, 1.3, 1.6, 2.0, 2.4, 2.8, 3.2, 3.6, 4.0, 4.5, 5.0, 6.0,
           7.0, 8.0, 9.0, 11.0, 14.0, 20.0, 35.0, 70.0)
P_GRID_BAR = (6.0, 15.0, 35.0, 75.0)
PAIRS = {"htpb-n2o-liquid": ("htpb", "n2o", None), "htpb-n2o-gas": ("htpb", "n2o", "gas"),
         "paraffin-gox": ("paraffin", "gox", None),
         "pmma-n2o-liquid": ("pmma", "n2o", None)}
#: Yanmamış oksitleyici çekirdeği, 300 K ideal gaz: (γ, M). NIST WebBook değerleri.
COLD_OXIDIZER = {"n2o": (1.27, 44.013), "gox": (1.40, 31.999)}


def cold_c_star(ox, temperature_k=300.0):
    g, m = COLD_OXIDIZER[ox]
    return math.sqrt(g * 8314.462618 / m * temperature_k) / (
        g * (2.0 / (g + 1.0)) ** ((g + 1.0) / (2.0 * (g - 1.0))))


def build():
    from hrma.engines.combustion_analysis import CombustionAnalyzer
    table = json.loads(PATH.read_text()) if PATH.exists() else {}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for name, (fuel, ox, phase) in PAIRS.items():
            if name in table:
                continue
            solver = CombustionAnalyzer()
            if phase:
                solver.set_oxidizer_inlet_state(phase=phase)
            rows = []
            for p in P_GRID_BAR:
                row = []
                for of in OF_GRID:
                    try:
                        res = solver.analyze_combustion({fuel: 100}, ox, of, p, c_star_only=True)
                        row.append(float(res["performance"]["c_star"]))
                    except Exception as exc:  # çözülemeyen uç: boş bırakılır, yazılır
                        print(name, p, of, type(exc).__name__, str(exc)[:80])
                        row.append(None)
                rows.append(row)
            table[name] = {"of": OF_GRID, "p_bar": P_GRID_BAR, "c_star": rows}
            PATH.parent.mkdir(exist_ok=True)
            PATH.write_text(json.dumps(table) + "\n")
    return table


class CStar:
    """c*(O/F, P) ve c*(Z); O/F > 70'te soğuk oksitleyiciye doğrusal (Z'de) iner."""

    def __init__(self, name):
        data = json.loads(PATH.read_text())[name]
        arr = np.array([[np.nan if v is None else v for v in r] for r in data["c_star"]])
        good = np.all(np.isfinite(arr), axis=0)
        self.z = (1.0 / (1.0 + np.array(data["of"])))[good][::-1]
        self.values = arr[:, good][:, ::-1]
        self.log_p = np.log(np.array(data["p_bar"]))
        self.cold = cold_c_star(PAIRS[name][1])

    def of_z(self, z, p_pa):
        lp = min(max(math.log(p_pa / 1e5), self.log_p[0]), self.log_p[-1])
        i = min(int(np.searchsorted(self.log_p, lp, side="right")) - 1, len(self.log_p) - 2)
        f = (lp - self.log_p[i]) / (self.log_p[i + 1] - self.log_p[i])
        row = (1.0 - f) * self.values[i] + f * self.values[i + 1]
        return float(np.interp(z, np.r_[0.0, self.z], np.r_[self.cold, row]))

    def __call__(self, of, p_pa):
        return self.of_z(1.0 / (1.0 + of), p_pa)


def pair_name(case):
    if case["fuel"] == "paraffin":
        return "paraffin-gox"
    if case["fuel"] == "pmma":
        return "pmma-n2o-liquid"
    return "htpb-n2o-gas" if case["campaign"] == "carmicino2013" else "htpb-n2o-liquid"


if __name__ == "__main__":
    build()
    for n in PAIRS:
        c = CStar(n)
        print(n, [round(c(of, 2e6)) for of in (0.5, 1, 2, 3, 4, 6, 8, 12, 50, 1000)])
