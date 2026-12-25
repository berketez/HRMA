// e3_viscous_io.hpp — viskoz çekirdeğin kurucu verisini Python'dan okuma: kaymaz
// duvar yaması ve gaz/türbülans ayarı. ns3 ve urans3 bağlayıcılarının ortak kodu.
#pragma once

#include <cmath>
#include <cstddef>
#include <string>
#include <vector>

#include "e3_mesh_io.hpp"
#include "e3_viscous.hpp"
#include "fpe.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::e3::io {

// Kaymaz duvar: yama sırasındaki WallSpec doldurulur.
inline auto viscous_noslip_rule(const char* who, std::vector<WallSpec>& walls) {
    return [who, &walls](const Patch& p, const std::string& kind, py::dict& params,
                    std::size_t index) {
        walls.resize(index + 1);
        WallSpec& wall = walls[index];
        if (kind == "noslip_adiabatic") {
            wall.thermal = WallThermal3::kAdiabatic;
            return;
        }
        wall.thermal = WallThermal3::kIsothermal;
        if (!params.contains("T_wall")) {
            throw MeshError("yama/parametre",
                                "yama '" + p.name + "' (" + kind + "): 'T_wall' eksik");
        }
        const py::object T = params["T_wall"];
        params.attr("pop")("T_wall");
        if (py::isinstance<py::float_>(T) || py::isinstance<py::int_>(T)) {
            wall.T = {T.cast<double>()};
        } else {
            const Array a = checked(who, T, {p.at.length(0), p.at.length(1)},
                                        "yama '" + p.name + "' T_wall");
            wall.T.assign(a.data(), a.data() + a.size());
        }
    };
}

inline ViscousConfig viscous_config(const py::dict& given, double gamma, double R) {
    py::dict d(given.attr("copy")());
    const auto need = [&](const char* key) {
        if (!d.contains(key)) {
            throw py::value_error(std::string("viscous['") + key + "'] zorunlu (varsayılan yok)");
        }
        const double v = d[key].cast<double>();
        d.attr("pop")(key);
        return v;
    };
    ViscousConfig c;
    c.gas.gamma = gamma;
    c.gas.cp = gamma * R / (gamma - 1.0);
    c.gas.mu_ref = need("mu_ref");
    c.gas.T_ref = need("T_ref");
    c.gas.prandtl = need("prandtl");
    take(d, "prandtl_turbulent", c.gas.prandtl_turbulent);
    std::string law;
    take(d, "law", law);
    if (law == "sutherland") {
        c.sutherland = true;
        c.S = need("S");
    } else if (law == "power") {
        c.gas.viscosity_exponent = need("exponent");
    } else {
        throw py::value_error("viscous['law'] 'sutherland' ya da 'power' olmalı; gelen '" + law +
                              "'");
    }
    take(d, "turbulent", c.turbulent);
    std::string scheme = "upwind1";
    take(d, "sa_scheme", scheme);
    if (scheme != "upwind1" && scheme != "muscl2") {
        throw py::value_error("sa_scheme 'upwind1' ya da 'muscl2' olmalı; gelen '" + scheme + "'");
    }
    c.sa_scheme = scheme == "muscl2" ? SaScheme::muscl2 : SaScheme::upwind1;
    take(d, "sa_freestream_ratio", c.sa_ratio);
    c.c_visc = 1.5;  // hrma/cfd/steady.py DEFAULT_C_VISC (ölçülen)
    take(d, "c_visc", c.c_visc);
    reject_unknown(d, "viscous");
    return c;
}

}  // namespace hrma::native::e3::io
