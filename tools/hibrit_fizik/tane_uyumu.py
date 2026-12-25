"""Başka dalda yazılan ``hybrid_port_geometry.py`` ile sözleşme uyumu (salt okur).

    python tools/hibrit_fizik/tane_uyumu.py <hybrid_port_geometry.py yolu>
"""

from __future__ import annotations

import importlib.util
import json
import sys

import kayitlar
from hrma.analysis import hybrid_regression_models as hrm
from hrma.analysis.hybrid_port_march import march_hybrid_port


def main(path):
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("hybrid_port_geometry", path)
    geo = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = geo
    spec.loader.exec_module(geo)
    law = hrm.local_law_from_average(hrm.power_law_for_fuel("htpb", "proposed"), 6.0)
    shapes = {
        "tek daire": geo.single_circular(0.05, 0.10),
        "6 + 1 daire": geo.circular_ring(6, 0.022, 0.040, 0.13, 0.030),
        "vagon 6 + merkez": geo.wagon_wheel(6, 0.055, 0.012, 0.022, 0.003, 0.13, 0.020),
        "çift D": geo.double_d(0.040, 0.016, 0.004, 0.11),
        "yıldız 5": geo.star(5, 0.030, 0.016, 0.003, 0.09),
        "helis": geo.helical(0.030, 0.012, 0.12, 0.10),
    }
    out = {}
    for name, ports in shapes.items():
        area = ports.initial_flow_area_m2()
        mdot = 150.0 * area  # başlangıç G_ox = 150 kg/(m²·s)
        res = march_hybrid_port(ports, 0.5, mdot, 60.0, 920.0, law, 2.0e6, n_cells=40,
                                n_steps=300, viscosity_pa_s=6.9e-5, validity_gate="warn")
        out[name] = {
            "durum": res["status"], "kütle kapanışı": res["mass_closure_rel"],
            "kalan kesit farkı": res["port_set_area_gap_rel"],
            "ilk web sonu s": res["web_burnout_first_s"], "son web sonu s": res["web_burnout_last_s"],
            "kalan yakıt payı": res["fuel_remaining_kg"] / res["fuel_initial_kg"],
            "basınç düşümü artığı": res["pressure_drop_spread_rel"],
            "port başına debi payı (t=0)": [round(float(p["mdot_ox_kg_s"][0] / mdot), 4)
                                            for p in res["ports"]],
            "G_ox (t=0)": [round(float(p["oxidizer_flux_kg_m2_s"][0][0]), 1)
                           for p in res["ports"]],
        }
        print(name, out[name])
    (kayitlar.HERE / "olcum" / "tane_uyumu.json").write_text(
        json.dumps(out, indent=1, ensure_ascii=False, default=float) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1])
