"""Örnek motor (3 kN, N2O/HTPB): D(x,t) ve O/F(x,t), iki gerileme çiftiyle.

Girdi: ``/Users/apple/HRMA-calisma/2026-12-22/veri/hybrid.json`` (ürünün /calculate
yanıtı). Oksitleyici debisi ürünün kendi tank boşalma serisidir. Yanıtın üssü yayımlanır,
``a`` yayımlanan ilk hızdan çıkar; ürünle birebir kıyas o çiftle yapılır. Grafikler
yürürlükteki HTPB çifti (karar K1) ve 3.0.x'in emekli çiftiyledir.
Grafiklerde yasanın yerel (G_toplam) hâli koşar, yoksa D(x) düz çizgi olur.
"""

from __future__ import annotations

import json
import sys

import numpy as np

import kayitlar
from cstar import CStar
from hrma.analysis import hybrid_combustion_efficiency as hce
from hrma.analysis import hybrid_regression_models as hrm
from hrma.analysis.hybrid_port_march import march_hybrid_port, single_circular_port
from hrma.data.propellant_database import HTPB_RETIRED_REGRESSION_PAIR

DATA = "/Users/apple/HRMA-calisma/2026-12-22/veri/hybrid.json"
INK, INK2, GRID, SURFACE = "#191919", "#666666", "#e7e7e7", "#ffffff"
SEQUENTIAL = ("#84b9f3", "#519ced", "#257de0", "#1b64be", "#0e3d7e")  # açık -> koyu: zaman


def motor():
    return json.load(open(DATA, encoding="utf-8"))["motor"]


def solve(m, model, outer=None, burn_time=None, flow=None, **kw):
    tb = m["tank_blowdown"]
    t, ox = np.array(tb["time_s"]), np.array(tb["mdot_ox_kg_s"])
    table = CStar("htpb-n2o-liquid")
    outer = outer or m["chamber_diameter"]
    kw.setdefault("validity_gate", "warn")
    return march_hybrid_port(
        single_circular_port(m["port_diameter_initial"], outer), m["grain_length"],
        flow or (lambda s: float(np.interp(s, t, ox))), burn_time or m["burn_time"],
        float(hrm.HYBRID_FUEL_DENSITY_KG_M3["htpb"]), model, None,
        c_star_fn=lambda of, p: table(of, p), c_star_efficiency=m["eta_c_star"],
        throat_area_m2=m["throat_area"], discharge_coefficient=0.98,
        n_cells=100, n_steps=kw.pop("n_steps", 300), **kw)


def describe(res):
    p = res["ports"][0]
    d, of = p["hydraulic_diameter_mm"], p["of_local"]
    return {
        "status": res["status"], "süre_s": float(res["time_s"][-1]),
        "D_son_baş_mm": float(d[-1][0]), "D_son_kuyruk_mm": float(d[-1][-1]),
        "D_son_en_küçük_mm": float(d[-1].min()),
        "OF_çıkış_ilk": float(res["of_exit"][0]), "OF_çıkış_son": float(res["of_exit"][-1]),
        "OF_x=L/2_ilk": float(of[0][len(of[0]) // 2]),
        "Pc_ilk_bar": float(res["chamber_pressure_pa"][0]) / 1e5,
        "Pc_son_bar": float(res["chamber_pressure_pa"][-1]) / 1e5,
        "yanan_yakıt_kg": res["fuel_burned_kg"], "kalan_web_yakıtı_kg": res["fuel_unburned_web_kg"],
        "web_biter_ilk_s": res["web_burnout_first_s"], "web_biter_son_s": res["web_burnout_last_s"],
        "kütle_kapanışı": res["mass_closure_rel"], "bant_dışı_pay": res["validity"]["fraction_out"],
    }


def draw(results, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.family": "Helvetica", "font.size": 10, "text.color": INK,
                         "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
                         "axes.edgecolor": "#c2c2c2", "axes.spines.top": False,
                         "axes.spines.right": False, "axes.grid": True, "grid.color": GRID,
                         "grid.linewidth": 0.8, "axes.axisbelow": True})
    fig, axes = plt.subplots(2, len(results), figsize=(5.2 * len(results), 7.6), dpi=140,
                             sharex=True, sharey="row", squeeze=False)
    for col, (label, res) in enumerate(results.items()):
        port, t, x = res["ports"][0], res["time_s"], 1e3 * res["x_m"]
        picks = np.linspace(0, len(t) - 1, 5).astype(int)
        for row, series in ((0, port["hydraulic_diameter_mm"]), (1, port["of_local"])):
            ax = axes[row][col]
            for color, i in zip(SEQUENTIAL, picks):
                ax.plot(x, series[i], color=color, lw=2, solid_capstyle="round",
                        label=f"t = {t[i]:.1f} s".replace(".", ","))
            ax.tick_params(length=0)
        axes[0][col].axhline(port["hydraulic_diameter_mm"][0][0] + 2 * port["web_max_mm"],
                             color=INK2, lw=1.5, ls=(0, (6, 4)))
        axes[0][col].set_title(label, loc="left", fontsize=11, fontweight="bold")
        axes[1][col].set_yscale("log")
        axes[1][col].set_yticks([5, 10, 20, 50, 100, 200, 500, 1000])
        axes[1][col].get_yaxis().set_major_formatter(matplotlib.ticker.FuncFormatter(
            lambda v, _: f"{v:g}"))
        axes[1][col].minorticks_off()
        axes[1][col].set_xlabel("Eksenel konum x (mm), enjektör yüzünden")
    outer = results[next(iter(results))]["ports"][0]
    top = outer["hydraulic_diameter_mm"][0][0] + 2 * outer["web_max_mm"]
    axes[0][0].set_ylim(top=top + 2.2)
    axes[0][0].text(5, top + 0.4, f"yakıt bloğu dış çapı {top:.1f} mm".replace(".", ","),
                    color=INK2, fontsize=9, va="bottom")
    axes[0][0].set_ylabel("Port çapı D (mm)")
    axes[1][0].set_ylabel("Yerel O/F (log ölçek)")
    handles, labels = axes[0][0].get_legend_handles_labels()
    if len(results) == 1 or all(np.isclose(r["time_s"][-1], next(iter(results.values()))[
            "time_s"][-1]) for r in results.values()):
        fig.legend(handles, labels, loc="lower center", ncol=5, frameon=False)
    else:
        for col in range(len(results)):
            axes[1][col].legend(frameon=False, fontsize=9)
    fig.suptitle("Örnek hibrit motor (3 kN, N$_2$O/HTPB): port çapı ve yerel O/F", x=0.02,
                 ha="left", fontsize=13, fontweight="bold")
    fig.tight_layout(rect=(0, 0.045, 1, 0.965))
    fig.savefig(path, facecolor=SURFACE)
    plt.close(fig)


def main():
    m = motor()
    n = m["of_shift"]["regulated"]["regression_exponent_n"]
    own = hrm.PowerLawModel(m["regression_rate"] / m["g_ox_initial"] ** n, n, "yanıtın çifti",
                            flux_band_kg_m2_s=hrm.HTPB_TESTED_BAND)
    old = HTPB_RETIRED_REGRESSION_PAIR
    retired = hrm.PowerLawModel(old["a"], old["n"], "retired",
                                flux_band_kg_m2_s=hrm.HTPB_TESTED_BAND)
    pairs = {label: hrm.local_law_from_average(law, m["of_ratio"])
             for label, law in (("Ürün çifti (3.1.0): 0,417·G^0,347",
                                 hrm.power_law_for_fuel("htpb")),
                                ("Eski çift (3.0.x): 0,132·G^0,555", retired))}
    out_dir = kayitlar.HERE / "grafik"
    out_dir.mkdir(exist_ok=True)
    results = {k: solve(m, v) for k, v in pairs.items()}
    draw(results, out_dir / "ornek_motor_D_OF.png")
    report = {k: describe(r) for k, r in results.items()}
    # Ürünün kendi serisiyle doğrudan kıyas (yanıtın kendi çifti, ortalama yasa)
    first = solve(m, own)
    report["yanıtın çiftiyle"] = {"a_SI": own.a, "n": own.n, **describe(first)}
    d_mean = 1e-3 * np.mean(first["ports"][0]["hydraulic_diameter_mm"], axis=1)
    product = np.interp(first["time_s"], m["port_history"]["time"],
                        m["port_history"]["port_diameter"])
    report["ürün serisiyle en büyük D farkı"] = float(np.max(np.abs(d_mean / product - 1)))
    report["ürün"] = {"D_son_mm": 1e3 * m["port_diameter_final"], "OF_son":
                      m["tank_blowdown"]["of_ratio_final"],
                      "yanan_yakıt_kg": m["fuel_mass_consumed_kg"]}
    # Karışma hesabı (tanı) ve band
    table = CStar("htpb-n2o-liquid")
    for label, res in results.items():
        d_bar = 1e-3 * float(np.mean(res["ports"][0]["hydraulic_diameter_mm"]))
        m_f = res["fuel_burned_kg"] / res["time_s"][-1]
        m_ox = float(np.mean(res["mdot_ox_kg_s"]))
        mix = hce.mixing_efficiency(m_ox, m_f, d_bar, m["grain_length"], 6.9e-5,
                                    lambda z: table.of_z(z, 27e5), m["chamber_diameter"],
                                    m["post_chamber_length"])
        report[label]["η_karışma (tanı)"] = mix["eta_mixing"]
    band = hce.efficiency_band()
    report["η_c* bandı"] = [band["low"], band["high_physical"]]
    (kayitlar.HERE / "olcum" / "ornek_motor.json").write_text(
        json.dumps(report, indent=1, ensure_ascii=False, default=float) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=1, ensure_ascii=False, default=float))


if __name__ == "__main__":
    sys.exit(main())
