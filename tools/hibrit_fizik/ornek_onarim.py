"""C11: örnek 3 kN N₂O/HTPB motorda web dayanımı, bırakılan web, O/F tabanı, kuyruk, verim bandı.

Girdi ``/Users/apple/HRMA-calisma/2026-12-22/veri/hybrid.json`` (3.1.0 sayı hattından önceki
/calculate yanıtı; yasa olarak yürürlükteki çift verilir). Gaz: stokiyometrik alev levhası.
"""

from __future__ import annotations

import json
import math

import numpy as np

import kayitlar
from cstar import CStar
from hrma.analysis import hybrid_combustion_efficiency as hce
from hrma.analysis import hybrid_grain_sizing as hgs
from hrma.analysis import hybrid_regression_models as hrm
from hrma.analysis import hybrid_web_strength as hws
from hrma.analysis.hybrid_port_march import march_hybrid_port

DATA = "/Users/apple/HRMA-calisma/2026-12-22/veri/hybrid.json"
SHAPES = {"tek dairesel": ("single_circular", {}),
          "4 daire": ("circular_ring", {"count": 4, "center_port_ratio": 0}),
          "6 + merkez": ("circular_ring", {"count": 6, "center_port_ratio": 1.0}),
          "vagon 6": ("wagon_wheel", {"count": 6, "center_port_ratio": 0,
                                      "fillet_radius_m": 3e-3}),
          "vagon 6 + merkez": ("wagon_wheel", {"count": 6, "center_port_ratio": 1.0,
                                               "fillet_radius_m": 3e-3}),
          "çift D": ("double_d", {"fillet_radius_m": 3e-3}),
          "helis": ("helical", {"starts": 1, "helix_radius_ratio": 1.2, "pitch_ratio": 3.0})}


def required_web(shape, params, req, law, load_for, cstar):
    """Emniyet 1'i yanma sonuna dek sağlayan en küçük bırakılan web [mm] (ikiye bölme)."""
    from dataclasses import replace

    def ok(e):
        s = hgs.size_grain(shape, params, replace(req, residual_web_m=e), law, cstar,
                           web_load=load_for)
        return s.block["web_structural"]["safety_factor"] >= 1.0
    lo, hi = 0.0, 0.04
    if not ok(hi):
        return None
    for _ in range(14):
        mid = 0.5 * (lo + hi)
        lo, hi = (lo, mid) if mid > 0 and ok(mid) else (mid, hi)
    return 1e3 * hi


def main():
    motor = json.load(open(DATA, encoding="utf-8"))
    m, table = motor["motor"], CStar("htpb-n2o-liquid")
    pc = 1e5 * m["chamber_pressure"]
    flame = hrm.flame_state("htpb", "n2o", pc,
                            hrm.FUEL_SURFACE["htpb"].surface_temperature_k)
    law = hgs.HTPB_LAWS[0]

    def cstar(of):
        return table(of, pc)
    report = {"gaz": {"T_K": flame.temperature_k, "M": flame.molecular_weight_kg_kmol,
                      "μ_Pa_s": flame.viscosity_pa_s}, "şekiller": {}}
    for label, (shape, params) in SHAPES.items():
        row = {}
        for e_mm in (0.0, 1.0, 3.0):
            req, _ = hgs.requirement_from_motor(motor, residual_web_m=1e-3 * e_mm)
            cell = {}
            for fuel in ("htpb", "paraffin"):
                load = hgs.WebLoad(fuel, pc, flame.temperature_k,
                                   flame.molecular_weight_kg_kmol, flame.viscosity_pa_s,
                                   axial_acceleration_g=5.0)
                s = hgs.size_grain(shape, params, req, law, cstar, web_load=load)
                w = s.block["web_structural"]
                cell[f"web {fuel}"] = {k: w.get(k) for k in (
                    "status", "verdict", "governing_mode", "safety_factor",
                    "safety_factor_high", "time_s", "first_unsafe_time_s", "web_thickness_mm",
                    "web_span_mm", "required_web_thickness_mm", "stress_mpa", "regime",
                    "cross_web_pressure_kpa", "reason")}
            tail = hgs.burn_tail(s, req, law, cstar)
            cell["kuyruk"] = {k: tail.get(k) for k in (
                "fuel_at_tail_start_kg", "duration_s", "detached_fuel_kg", "impulse_ns",
                "thrust_drop_at_start_pct", "mass_closure_rel")}
            hist = tail["history"]
            if hist is not None:
                below = np.flatnonzero(hist["thrust_ratio"] < 0.5 * tail["thrust_ratio_before"])
                cell["kuyruk"]["itki yarıya iner s"] = (
                    float(hist["time_s"][below[0]]) if below.size else None)
            cell["çap mm"], cell["boy mm"] = (s.block["outer_diameter_mm"], s.block["length_mm"])
            cell["O/F tabanları"] = s.block["of_basis_comparison"]
            cell["kalan yakıt %"] = 100 * s.block["residual_fuel_fraction"]
            row[f"bırakılan web {e_mm:g} mm"] = cell
        if shape in hgs.SHAPES_WITH_INTERNAL_WEBS:
            req, _ = hgs.requirement_from_motor(motor, residual_web_m=0.0)
            row["gereken bırakılan web mm (parafin dayanımıyla)"] = required_web(
                shape, params, req, law, hgs.WebLoad(
                    "paraffin", pc, flame.temperature_k, flame.molecular_weight_kg_kmol,
                    flame.viscosity_pa_s, axial_acceleration_g=5.0), cstar)
            row["gereken bırakılan web mm (HTPB dayanımıyla)"] = required_web(
                shape, params, req, law, hgs.WebLoad(
                    "htpb", pc, flame.temperature_k, flame.molecular_weight_kg_kmol,
                    flame.viscosity_pa_s, axial_acceleration_g=5.0), cstar)
        report["şekiller"][label] = row
    # Tasarımdan gelen port farkı (yürüyüş) ⟷ dayanımda kullanılan üst sınır
    rho = pc * flame.molecular_weight_kg_kmol / (8314.462618 * flame.temperature_k)
    local = hrm.local_law_from_average(hrm.power_law_for_fuel("htpb"), m["of_ratio"])
    report["tasarım basınç farkı"] = {}
    for ratio in (0.7, 1.0, 1.3):
        for shape, extra in (("circular_ring", {}), ("wagon_wheel", {"fillet_radius_m": 3e-3})):
            req, _ = hgs.requirement_from_motor(motor, residual_web_m=1e-3)
            s = hgs.size_grain(shape, {"count": 6, "center_port_ratio": ratio, **extra}, req, law)
            for port in s.port_set.ports:
                port.web_max_m = s.webs_m[port.name]
            res = march_hybrid_port(s.port_set, s.length_m, req.oxidizer_flow_kg_s,
                                    0.99 * req.burn_time_s, req.fuel_density_kg_m3, local, pc,
                                    n_cells=60, n_steps=60, viscosity_pa_s=flame.viscosity_pa_s,
                                    validity_gate="warn")
            report["tasarım basınç farkı"][f"{shape}, merkez oranı {ratio:g}"] = (
                hws.cross_web_pressure_from_march(res, flame.viscosity_pa_s, rho))
    # Verim bandı: önce (sabit) / sonra (karışma merkezli)
    d_mean = 0.5 * (m["port_diameter_initial"] + m["port_diameter_final"])
    mix = hce.mixing_efficiency(m["mdot_ox"], m["mdot_f"], d_mean, m["grain_length"],
                                flame.viscosity_pa_s, lambda z: table.of_z(z, pc),
                                m["chamber_diameter"], m["post_chamber_length"])
    flux = m["mdot_ox"] / (math.pi / 4 * d_mean ** 2)
    fixed, centred = hce.efficiency_band(), hce.mixing_centred_band(mix["eta_mixing"], flux)
    report["verim"] = {"η_karışma": mix["eta_mixing"], "ortalama akı": flux,
                       "sabit band": [fixed["low"], fixed["high"]],
                       "karışma merkezli band": [centred["low"], centred["high"]],
                       "form değeri": m["eta_c_star"]}
    report["akı hükmü"] = {str(g): hrm.tested_flux_assessment("htpb", g, m["g_ox_final"])
                           for g in (m["g_ox_initial"], 350.0, 450.0)}
    (kayitlar.HERE / "olcum" / "ornek_onarim.json").write_text(
        json.dumps(report, indent=1, ensure_ascii=False, default=float) + "\n", encoding="utf-8")
    for label, row in report["şekiller"].items():
        print("==", label)
        for k, c in row.items():
            if not isinstance(c, dict):
                print("  ", k, c)
                continue
            print("  ", k, f"çap {c['çap mm']:.1f} boy {c['boy mm']:.1f} kalan %{c['kalan yakıt %']:.1f}",
                  "O/F tabanı boy", {a: round(b["length_mm"], 1) for a, b in c["O/F tabanları"].items()},
                  "kuyruk", {a: None if b is None else round(b, 4) for a, b in c["kuyruk"].items()})
            for f in ("web htpb", "web paraffin"):
                print("      ", f, {a: round(b, 3) if isinstance(b, float) else b
                                    for a, b in c[f].items()})
    print(json.dumps({k: report[k] for k in ("gaz", "verim", "tasarım basınç farkı")}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
