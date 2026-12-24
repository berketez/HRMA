"""Yeni HTPB katsayısının örnek motorda değiştirdiği çıktılar (RAPOR §6).

Örnek: 3 kN, N₂O/HTPB, O/F 6,5, Pc 30 bar, 10 s, η_c* 0,89 (ürün varsayılanı).
"""

import pathlib
import sys
import warnings

HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE)]

import motor_olcumu as mo  # noqa: E402

KEYS = ("regression_rate_avg", "grain_length", "chamber_length",
        "port_diameter_final", "chamber_diameter", "fuel_mass", "of_ratio_final",
        "isp", "c_star", "mdot_total")


def run():
    from hrma.engines.hybrid_rocket_engine import HybridRocketEngine
    return HybridRocketEngine(
        thrust=3000, burn_time=10, of_ratio=6.5, chamber_pressure=30,
        fuel_type="htpb", oxidizer_type="n2o", eta_c_star=0.89,
        track_performance=False).calculate()


if __name__ == "__main__":
    warnings.simplefilter("ignore")
    old = run()
    with mo._htpb_doran():
        new = run()
    for k in KEYS:
        print(f"{k:22s} {old[k]:.6g} -> {new[k]:.6g}  {100 * (new[k] / old[k] - 1):+.2f} %")
