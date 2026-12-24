"""C11 ek adaylar: T6 (sabit ışınım akısı), K14 (ikinci kör kampanya), jet değme yeri.

Üçü de ``KABUL_OLCUTU.md`` ekinde koşudan önce tanımlandı.
"""

from __future__ import annotations

import dataclasses
import json
import math
import statistics as st
import warnings
from dataclasses import dataclass

import numpy as np
from scipy import optimize, stats

import cstar
import kayitlar
from gerileme_onarim import cell, march_rate
from hrma.analysis import hybrid_combustion_efficiency as hce
from hrma.analysis import hybrid_regression_models as hrm


@dataclass(frozen=True)
class ConstantRadiation(hrm.MarxmanModel):
    """Taban Marxman + her yerde aynı ışınım akısı ``q_w_m2``."""

    q_w_m2: float = 0.0

    def radiation_ratio(self, G_total, x_m, D_h_m, P_pa):
        return self.q_w_m2 / (self.convective_mass_flux(G_total, x_m, D_h_m)
                              * self.heat_of_gasification_j_kg)


def constant_radiation():
    cases = [c for c in kayitlar.load_cases() if c["valid"] and kayitlar.marchable(c)
             and c["rate"] and c["fuel"] == "htpb"]
    base = hrm.marxman_for_propellants("htpb", "n2o", 20e5)
    model = ConstantRadiation(**{f.name: getattr(base, f.name)
                                 for f in dataclasses.fields(base)})
    names = sorted({c["campaign"] for c in cases})

    def errors(sub, q):
        return [math.log(march_rate(c, dataclasses.replace(
            model, q_w_m2=q, fuel_density_kg_m3=c["rho_fuel"])) / c["rate"]) for c in sub]
    out = {}
    for held in names:
        groups = [[c for c in cases if c["campaign"] == n] for n in names if n != held]

        def loss(q):
            return sum(st.fmean(e * e for e in errors(g, q)) for g in groups)
        q = float(optimize.minimize_scalar(loss, bounds=(0.0, 6e6), method="bounded",
                                           options={"xatol": 1e3}).x)
        test = [c for c in cases if c["campaign"] == held]
        err = errors(test, q)
        out[held] = {"Q_r MW/m²": 1e-6 * q, **cell([100 * (math.exp(e) - 1) for e in err])}
        sub = [c for c in test if c["gox"]]
        if len(sub) > 5:
            rate = [march_rate(c, dataclasses.replace(
                model, q_w_m2=q, fuel_density_kg_m3=c["rho_fuel"])) for c in sub]
            x = np.log([c["gox"] for c in sub])
            out[held]["akı üssü model/ölçüm"] = [
                float(np.polyfit(x, np.log(rate), 1)[0]),
                float(np.polyfit(x, np.log([c["rate"] for c in sub]), 1)[0])]
    q = [v["Q_r MW/m²"] for v in out.values()]
    out["ortalama medAPE"] = st.fmean(out[n]["medAPE"] for n in names)
    out["en büyük |yanlılık|"] = max(abs(out[n]["yanlılık"]) for n in names)
    out["Q_r yayılımı %"] = 100 * (max(q) / min(q) - 1)
    return out


def second_blind_campaign():
    rec = json.loads((kayitlar.ROOT / "hrma" / "data" / "validation_records" / "hybrid"
                      / "hyb-whitmore2020-abs-gox-stats13.json").read_text(encoding="utf-8"))
    g, m = rec["geometry"], rec["measured"]
    cstar.PAIRS["abs-gox"] = ("abs", "gox", None)
    cstar.build()
    table = cstar.CStar("abs-gox")
    of, pc = m["of_ratio_mu"], 1e3 * m["chamber_pressure_mu_kpa"]
    total = 1e-3 * m["mdot_total_mu_gps"]
    m_ox, m_f = total * of / (1 + of), total / (1 + of)
    length, d0 = 1e-2 * g["grain_length_cm"], 1e-2 * g["port_diameter_initial_cm"]
    rho = 1e3 * rec["propellants"]["fuel_print_density_gpcm3"]
    d1 = math.sqrt(d0 ** 2 + 4 * m_f * 8.0 / (math.pi * rho * length))   # 8 s toplam ömür
    d = 0.5 * (d0 + d1)
    flux = m_ox / (math.pi / 4 * d ** 2)
    rest = 1e-2 * (g["case_length_cm"] - g["grain_length_cm"])           # ön + art: üst sınır
    # ABS için kaynaklı yüzey sıcaklığı yok; viskozite için HTPB'ninki (935 K) alınır.
    mu = hrm.flame_state("abs", "gox", pc, 935.0).viscosity_pa_s
    out = {}
    for label, post in (("artık boyun tamamı art oda", rest), ("yalnız port", None)):
        mix = hce.mixing_efficiency(m_ox, m_f, d, length, mu, lambda z: table.of_z(z, pc),
                                    1e-2 * g["case_diameter_cm"] if post else None, post)
        eta_mix = mix["eta_mixing"]
        centre = eta_mix * math.exp(hce.MIXING_BAND_A + hce.MIXING_BAND_B * math.log(flux))
        rows = hce.MIXING_CAMPAIGNS.values()
        band = hce._band_from_stats([r[0] for r in rows], [r[1] for r in rows if r[1]], 82, 0.9)
        low, high = band["low"] * centre, band["high"] * centre
        eta, sd = (m[k] / table(of, pc) for k in ("c_star_mu_mps", "c_star_sigma_mps"))
        out[label] = {"η_karışma": eta_mix, "band": [low, high], "η ölçülen": eta, "ss": sd,
                      "kaynağın η'sı": m["combustion_efficiency_mu"],
                      "ortalama içeride": bool(low <= eta <= high),
                      "tek ateşleme payı (normal)": float(stats.norm.cdf((high - eta) / sd)
                                                          - stats.norm.cdf((low - eta) / sd))}
    out["akı, ortalama çap mm"] = [flux, 1e3 * d]
    return out


def jet_impingement():
    """Eksenel jetin 8° ile duvara değdiği yer (x/L, grain başından)."""
    length, d0, burned = 0.249, 0.0369, 2 * 0.00096 * 6.5
    peak = 0.4678954862333182   # gerileme_onarim.py çıktısı (Eş. 12'nin tepesi)
    out = {}
    for label, d in (("D0", d0), ("yanma ortalaması D", d0 + 0.5 * burned)):
        out[label] = {f"r_jet {r:g} mm": (0.5 * d - 1e-3 * r) / math.tan(math.radians(8.0))
                      / length - 0.025 / length for r in (0.0, 3.0)}
    values = [v for row in out.values() for v in row.values()]
    out["ölçülen tepe"] = peak
    out["±%20 içinde kalan durum"] = f"{sum(abs(v / peak - 1) <= 0.2 for v in values)}/{len(values)}"
    return out


def main():
    warnings.simplefilter("ignore")
    report = {"T6 sabit ışınım akısı": constant_radiation(),
              "K14 Whitmore ABS/GOX": second_blind_campaign(), "jet değme yeri": jet_impingement()}
    (kayitlar.HERE / "olcum" / "ek_adaylar.json").write_text(
        json.dumps(report, indent=1, ensure_ascii=False, default=float) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=1, ensure_ascii=False, default=float))


if __name__ == "__main__":
    main()
