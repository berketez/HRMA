// bind_ns3d.cpp — 3B viskoz (laminer / SA) çekirdeğinin Python bağlaması.
//
// Alt modül `ns3`. Ağ: SOZLESME_3B.md sözlüğü (`hrma-mesh3d/1`); 'noslip_adiabatic'
// ve 'noslip_isothermal' (params: T_wall, sayı ya da yüz hücresi başına dizi)
// burada ÇÖZÜLÜR.
//   NavierStokes3D(mesh, gamma=, R=, viscous={…}, limiter='minmod',
//                  shock_band_flux='hllc', reference=None)
//     viscous: mu_ref, T_ref, prandtl (zorunlu); law 'sutherland' (S zorunlu) ya da
//       'power' (exponent zorunlu); prandtl_turbulent; turbulent (bool); sa_scheme
//       'upwind1' | 'muscl2'; sa_freestream_ratio [3, 5]; c_visc
//     U: blok başına (nv, ni, nj, nk); nv = 5, türbülanslıda 6 (son: ρν̃)
//     .residual(U), .viscous_residual(U), .local_dt(U, cfl), .advance(U, steps, …)
//     .solve_steady(U, options), .patch_fluxes(), .wall(yama), .wall_distance(b)
//     .centres(b), .cell_fields(b), .set_source(q), .set_external(yama, w, xyz, nu, gradient)
//
// Ağ okuma, dizi denetimi ve seçenekler: e3_mesh_io.hpp (Euler bağlayıcısıyla ortak).

#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>
#include <pybind11/stl.h>

#include <atomic>
#include <cmath>
#include <cstddef>
#include <functional>
#include <memory>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include "e3_mesh_io.hpp"
#include "e3_metrics.hpp"
#include "e3_solver.hpp"
#include "e3_viscous.hpp"
#include "fpe.hpp"
#include "registry.hpp"

HRMA_FENV_ACCESS_FILE

namespace py = pybind11;

namespace {

namespace e3 = hrma::native::e3;
namespace io = hrma::native::e3::io;
namespace implicit = hrma::native::implicit;
namespace solver = hrma::native::solver;
namespace viscous = hrma::native::viscous;
using e3::kVars;
using io::Array;
using io::make_array;
using io::take;

constexpr const char* kWho = "HRMA 3B viskoz";

// Viskoz çekirdekte kaymaz duvar: yama sırasındaki WallSpec doldurulur.
auto noslip_rule(std::vector<e3::WallSpec>& walls) {
    return [&walls](const e3::Patch& p, const std::string& kind, py::dict& params,
                    std::size_t index) {
        walls.resize(index + 1);
        e3::WallSpec& wall = walls[index];
        if (kind == "noslip_adiabatic") {
            wall.thermal = e3::WallThermal3::kAdiabatic;
            return;
        }
        wall.thermal = e3::WallThermal3::kIsothermal;
        if (!params.contains("T_wall")) {
            throw e3::MeshError("yama/parametre",
                                "yama '" + p.name + "' (" + kind + "): 'T_wall' eksik");
        }
        const py::object T = params["T_wall"];
        params.attr("pop")("T_wall");
        if (py::isinstance<py::float_>(T) || py::isinstance<py::int_>(T)) {
            wall.T = {T.cast<double>()};
        } else {
            const Array a = io::checked(kWho, T, {p.at.length(0), p.at.length(1)},
                                    "yama '" + p.name + "' T_wall");
            wall.T.assign(a.data(), a.data() + a.size());
        }
    };
}

e3::ViscousConfig viscous_config(const py::dict& given, double gamma, double R) {
    py::dict d(given.attr("copy")());
    const auto need = [&](const char* key) {
        if (!d.contains(key)) {
            throw py::value_error(std::string("viscous['") + key + "'] zorunlu (varsayılan yok)");
        }
        const double v = d[key].cast<double>();
        d.attr("pop")(key);
        return v;
    };
    e3::ViscousConfig c;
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
    c.sa_scheme = scheme == "muscl2" ? e3::SaScheme::muscl2 : e3::SaScheme::upwind1;
    take(d, "sa_freestream_ratio", c.sa_ratio);
    // 2B çekirdeğin ÖLÇÜLEN değeri (hrma/cfd/steady.py DEFAULT_C_VISC).
    c.c_visc = 1.5;
    take(d, "c_visc", c.c_visc);
    io::reject_unknown(d, "viscous");
    return c;
}

class PyNavierStokes3D {
public:
    PyNavierStokes3D(const py::dict& mesh, double gamma, double R, const py::dict& visc,
                     const std::string& limiter, const std::string& band,
                     const std::string& sensor, int boundary_order, double limiter_epsilon,
                     const py::object& reference) {
        if (!std::isfinite(gamma) || !(gamma > 1.0) || !std::isfinite(R) || !(R > 0.0)) {
            throw py::value_error("HRMA 3B viskoz: gamma > 1 ve R > 0 olmalı");
        }
        std::vector<e3::WallSpec> walls;
        e3::Mesh m = io::mesh_from(mesh, noslip_rule(walls));
        walls.resize(m.patches().size());
        const e3::Config3 c = io::config_from(gamma, R, limiter, band, sensor,
                                  boundary_order, limiter_epsilon);
        kernel_ = std::make_unique<e3::NsResidual3>(std::move(m), c, std::move(walls),
                                                    viscous_config(visc, gamma, R));
        state_.assign(vars() * kernel_->cells(), 0.0);
        rate_.assign(state_.size(), 0.0);
        reference_ = io::reference_from(kernel_->mesh(), kernel_->config().gas, reference);
    }

    std::size_t vars() const noexcept { return kernel_->vars(); }

    py::tuple residual(const py::sequence& U) {
        const io::BusyLock lock(busy_);
        load(U);
        {
            const py::gil_scoped_release release;
            kernel_->evaluate(state_.data(), rate_.data());
        }
        py::dict info;
        info["sensor_cells"] = kernel_->inviscid().sensor_cells();
        info["hll_faces"] = kernel_->inviscid().hll_faces();
        info["mu_t_over_mu_max"] = eddy_ratio();
        return py::make_tuple(unpack(rate_), info);
    }
    py::list viscous_residual(const py::sequence& U) {
        const io::BusyLock lock(busy_);
        load(U);
        kernel_->evaluate_viscous(state_.data(), rate_.data());
        return unpack(rate_);
    }

    py::list local_dt(const py::sequence& U, double cfl) {
        const io::BusyLock lock(busy_);
        if (!std::isfinite(cfl) || !(cfl > 0.0)) {
            throw py::value_error("cfl sonlu ve pozitif olmalı");
        }
        load(U);
        std::vector<double> dt(kernel_->cells());
        kernel_->load_state(state_.data());
        kernel_->local_dt(cfl, dt.data());
        py::list out;
        for (std::size_t b = 0; b < mesh().blocks().size(); ++b) {
            out.append(scalar(b, dt.data() + mesh().offset(b)));
        }
        return out;
    }

    // Son kalıntının yama akıları, DIŞA (basınç ve viskoz dahil); enerji [W].
    py::dict patch_fluxes() const {
        py::dict d;
        for (std::size_t q = 0; q < mesh().patches().size(); ++q) {
            const e3::PatchFlux f = kernel_->patch_flux(q);
            const e3::PatchFlux v = kernel_->viscous().patch_flux(q);
            const py::str name(mesh().patches()[q].name);
            py::dict one = d.contains(name) ? d[name].cast<py::dict>() : py::dict();
            const auto add = [&](const char* key, double x) {
                one[key] = (one.contains(key) ? one[key].cast<double>() : 0.0) + x;
            };
            const auto add3 = [&](const char* key, const e3::Vec3& x) {
                const e3::Vec3 o =
                    one.contains(key) ? one[key].cast<e3::Vec3>() : e3::Vec3{0.0, 0.0, 0.0};
                one[key] = py::make_tuple(x[0] + o[0], x[1] + o[1], x[2] + o[2]);
            };
            add("mass", f.mass);
            add("energy", f.energy);
            add("turbulence_viscous", kernel_->viscous().patch_turbulence(q));
            add3("momentum", f.momentum);
            add3("viscous_momentum", v.momentum);
            d[name] = one;
        }
        return d;
    }

    // Kaymaz duvar yamasının çıktıları, (n1, n2): q [W/m²] (> 0 akışkandan
    // duvara), shear [Pa] (3, n1, n2), T_wall, mu_wall, rho_wall, first_height,
    // y_plus (ilk hücre merkezi).
    py::dict wall(std::size_t patch) const {
        if (patch >= mesh().patches().size() ||
            kernel_->viscous().walls()[patch].thermal == e3::WallThermal3::kNone) {
            throw py::value_error("wall: yama kaymaz duvar değil");
        }
        const e3::FaceRange& r = mesh().patches()[patch].at;
        const std::vector<std::size_t> shape{r.length(0), r.length(1)};
        const std::vector<e3::WallFace>& w = kernel_->viscous().wall_faces(patch);
        const auto field = [&](auto&& get) {
            Array a = make_array(shape);
            for (std::size_t m = 0; m < w.size(); ++m) {
                a.mutable_data()[m] = get(w[m]);
            }
            return a;
        };
        py::dict d;
        d["q"] = field([](const e3::WallFace& f) { return f.q; });
        d["T_wall"] = field([](const e3::WallFace& f) { return f.T; });
        d["mu_wall"] = field([](const e3::WallFace& f) { return f.mu; });
        d["rho_wall"] = field([](const e3::WallFace& f) { return f.rho; });
        d["first_height"] = field([](const e3::WallFace& f) { return f.height; });
        d["y_plus"] = field([](const e3::WallFace& f) {
            return f.mu > 0.0 ? f.height * std::sqrt(f.rho * e3::norm(f.shear)) / f.mu : 0.0;
        });
        Array s = make_array({3, shape[0], shape[1]});
        for (std::size_t m = 0; m < w.size(); ++m) {
            for (std::size_t a = 0; a < 3; ++a) {
                s.mutable_data()[a * w.size() + m] = w[m].shear[a];
            }
        }
        d["shear"] = s;
        return d;
    }

    Array wall_pressure(std::size_t patch) const {
        return io::wall_pressure(kernel_->inviscid(), patch,
                                 "wall_pressure: yama duvar ya da simetri değil");
    }

    Array wall_distance(std::size_t b) const {
        check_block(b);
        if (!kernel_->turbulent()) {
            throw py::value_error("wall_distance: yalnız türbülanslı çekirdekte kurulur");
        }
        return scalar(b, kernel_->viscous().distance(b).data());
    }
    // Hücre ağırlık merkezleri (3, ni, nj, nk) [m].
    Array centres(std::size_t b) const {
        check_block(b);
        return padded(b, kernel_->viscous().centres(b), 3, 0);
    }
    // Son çağrının hücre alanları: gradyan (alan, 3, …) alan sırası u, v, w, T
    // [| ρ, ν̃]; μ ve μ_t.
    py::dict cell_fields(std::size_t b) const {
        check_block(b);
        const e3::Index3& n = mesh().blocks()[b].n;
        const std::size_t nf = kernel_->turbulent() ? 6 : 4;
        py::dict d;
        Array g = padded(b, kernel_->viscous().gradients(b), 3 * nf, 0);
        d["gradient"] = g.reshape({static_cast<py::ssize_t>(nf), py::ssize_t{3},
                                   static_cast<py::ssize_t>(n[0]), static_cast<py::ssize_t>(n[1]),
                                   static_cast<py::ssize_t>(n[2])});
        d["mu"] = padded(b, kernel_->viscous().molecular(b), 1, 0).attr("squeeze")(0);
        d["mu_t"] = padded(b, kernel_->viscous().eddy(b), 1, 0).attr("squeeze")(0);
        return d;
    }
    Array volume(std::size_t b) const {
        check_block(b);
        return scalar(b, mesh().blocks()[b].volume.data());
    }

    void set_source(const py::object& q) {
        const io::BusyLock lock(busy_);
        if (q.is_none()) {
            kernel_->set_source(nullptr);
            return;
        }
        std::vector<double> flat(state_.size());
        pack(q.cast<py::sequence>(), "kaynak", flat);
        kernel_->set_source(flat.data());
    }

    // w: (5, n1, n2, 2) taşınım hayaletleri; xyz: (3, n1, n2) 1. katmanın
    // noktaları; nu: (2, n1, n2) iki katmanın ν̃'si (yalnız türbülanslı);
    // gradient: (alan, 3, n1, n2) 1. katmanın hücre gradyanı (isteğe bağlı).
    void set_external(std::size_t patch, const py::object& w, const py::object& xyz,
                      const py::object& nu, const py::object& gradient) {
        const io::BusyLock lock(busy_);
        if (patch >= mesh().patches().size()) {
            throw py::index_error("yama numarası geçersiz");
        }
        const e3::FaceRange& r = mesh().patches()[patch].at;
        const Array a = io::checked(kWho, w, {kVars, r.length(0), r.length(1), e3::kGhost}, "hayalet");
        const Array x = io::checked(kWho, xyz, {3, r.length(0), r.length(1)}, "hayalet noktası");
        if (kernel_->turbulent() == nu.is_none()) {
            throw py::value_error("nu yalnız ve ancak türbülanslı çekirdekte verilir");
        }
        const Array t = nu.is_none() ? Array() : io::checked(kWho, nu, {2, r.length(0), r.length(1)}, "nu");
        const std::size_t nf = kernel_->turbulent() ? 6 : 4;
        const Array g = gradient.is_none()
                            ? Array()
                            : io::checked(kWho, gradient, {nf, 3, r.length(0), r.length(1)}, "gradient");
        kernel_->set_external(patch, a.data(), x.data(), nu.is_none() ? nullptr : t.data(),
                              gradient.is_none() ? nullptr : g.data());
    }

    py::dict advance(const py::sequence& U, long steps, double cfl, bool global_dt,
                     const py::object& t_end, double budget_s) {
        const io::BusyLock lock(busy_);
        load(U);
        e3::MarchSettings3 s;
        s.max_steps = steps;
        s.cfl = s.cfl_start = cfl;
        s.global_dt = global_dt;
        s.t_end = t_end.is_none() ? -1.0 : t_end.cast<double>();
        const solver::RunControl control = io::make_control(py::none(), 0.25, budget_s);
        e3::MarchReport3 rep;
        {
            const py::gil_scoped_release release;
            e3::March<e3::NsResidual3> march(*kernel_);
            const e3::Reference ref =
                reference_.rho > 0.0 ? reference_ : e3::Reference{1.0, 1.0, 1.0};
            rep = march.run(state_.data(), s, ref, control);
        }
        py::dict d;
        d["U"] = unpack(state_);
        d["reason"] = rep.reason;
        d["steps"] = rep.steps;
        d["time"] = rep.time;
        d["seconds"] = rep.seconds;
        d["residual"] = rep.residual;
        return d;
    }

    py::dict solve_steady(const py::sequence& U, const py::dict& options,
                          const py::object& progress, double interval_s, double budget_s) {
        const io::BusyLock lock(busy_);
        load(U);
        reference_.validate();
        const io::SteadyOptions opt = io::newton_options(options);
        const solver::RunControl control = io::make_control(progress, interval_s, budget_s);
        e3::SteadyReport3 rep;
        double mean = 0.0, turb = 0.0;
        {
            const py::gil_scoped_release release;
            {
                e3::NsSteady3 steady(*kernel_, opt.newton, reference_, opt.freeze,
                                opt.linear_stall);
                rep = steady.run(state_.data(), control);
            }
            // Duvar çıktıları dönen alanın olsun; iki kalıntı ayrı raporlanır.
            kernel_->evaluate(state_.data(), rate_.data());
            mean = e3::density_norm(mesh(), rate_.data(), reference_);
            turb = kernel_->turbulent()
                       ? e3::turbulence_norm(*kernel_, rate_.data(), reference_)
                       : 0.0;
        }
        py::dict d;
        d["U"] = unpack(state_);
        d["converged"] = rep.converged;
        d["reason"] = rep.reason;
        d["residual_calls"] = rep.residual_calls;
        d["rejected_steps"] = rep.rejected_steps;
        d["escalations"] = rep.escalations;
        d["limiter_freezes"] = rep.freezes;
        d["linear_backoffs"] = rep.linear_backoffs;
        d["residual_live"] = rep.freezes > 0 ? py::object(py::float_(rep.live_residual)) : py::none();
        d["seconds"] = rep.seconds;
        d["residual_seconds"] = rep.residual_seconds;
        d["precond_seconds"] = rep.precond_seconds;
        d["last_rejection"] = rep.last_rejection;
        d["residual"] = mean;
        d["residual_turbulence"] = kernel_->turbulent() ? py::object(py::float_(turb)) : py::none();
        d["mu_t_over_mu_max"] = eddy_ratio();
        py::list hist;
        for (const implicit::StepRecord& r : rep.steps) {
            hist.append(py::make_tuple(r.step, r.phase, r.residual, r.residual_total, r.cfl,
                                       r.alpha, r.gmres_iterations, r.residual_calls,
                                       r.rejections));
        }
        d["steps"] = hist;
        d["monitors"] = rep.monitors;
        return d;
    }

    py::dict reference() const {
        py::dict d;
        d["rho"] = reference_.rho;
        d["a"] = reference_.a;
        d["length"] = reference_.length;
        return d;
    }

private:
    const e3::Mesh& mesh() const noexcept { return kernel_->mesh(); }
    void check_block(std::size_t b) const {
        if (b >= mesh().blocks().size()) {
            throw py::index_error("blok numarası geçersiz");
        }
    }
    double eddy_ratio() const noexcept {
        double best = 0.0;
        for (std::size_t b = 0; b < mesh().blocks().size(); ++b) {
            const e3::BlockGeometry& g = mesh().blocks()[b];
            for (std::size_t c = 0; c < g.cells; ++c) {
                const std::size_t k = c % g.n[2], j = c / g.n[2] % g.n[1], i = c / g.n[2] / g.n[1];
                const std::size_t p = g.pad(i, j, k);
                best = std::max(best, kernel_->viscous().eddy(b)[p] /
                                          kernel_->viscous().molecular(b)[p]);
            }
        }
        return best;
    }
    Array scalar(std::size_t b, const double* from) const {
        const e3::Index3& n = mesh().blocks()[b].n;
        Array a = make_array({n[0], n[1], n[2]});
        std::copy(from, from + mesh().blocks()[b].cells, a.mutable_data());
        return a;
    }
    // Dolgulu SoA'nın iç hücreleri: (count, ni, nj, nk).
    Array padded(std::size_t b, const std::vector<double>& v, std::size_t count,
                 std::size_t first) const {
        const e3::BlockGeometry& g = mesh().blocks()[b];
        Array a = make_array({count, g.n[0], g.n[1], g.n[2]});
        double* o = a.mutable_data();
        for (std::size_t q = 0; q < count; ++q) {
            for (std::size_t i = 0; i < g.n[0]; ++i) {
                for (std::size_t j = 0; j < g.n[1]; ++j) {
                    for (std::size_t k = 0; k < g.n[2]; ++k) {
                        *o++ = v[(first + q) * g.padded + g.pad(i, j, k)];
                    }
                }
            }
        }
        return a;
    }

    void pack(const py::sequence& U, const char* what, std::vector<double>& flat) const {
        io::pack(kWho, mesh(), vars(), U, what, flat);
    }
    void load(const py::sequence& U) { pack(U, "U", state_); }
    py::list unpack(const std::vector<double>& flat) const {
        return io::unpack(mesh(), vars(), flat);
    }

    std::unique_ptr<e3::NsResidual3> kernel_;
    std::vector<double> state_, rate_;
    e3::Reference reference_;
    std::atomic_flag busy_ = ATOMIC_FLAG_INIT;
};

void bind_ns3d(py::module_& m) {
    py::module_ s = m.def_submodule("ns3", "3B çok bloklu viskoz (laminer / SA) çekirdek");
    py::class_<PyNavierStokes3D>(s, "NavierStokes3D")
        .def(py::init<const py::dict&, double, double, const py::dict&, const std::string&,
                      const std::string&, const std::string&, int, double, const py::object&>(),
             py::arg("mesh"), py::kw_only(), py::arg("gamma"), py::arg("R"), py::arg("viscous"),
             py::arg("limiter") = "minmod", py::arg("shock_band_flux") = "hllc",
             py::arg("shock_sensor") = "jst", py::arg("boundary_order") = 1,
             py::arg("limiter_epsilon") = 1.0,
             py::arg("reference") = py::none())
        .def("residual", &PyNavierStokes3D::residual, py::arg("U"))
        .def("viscous_residual", &PyNavierStokes3D::viscous_residual, py::arg("U"))
        .def("local_dt", &PyNavierStokes3D::local_dt, py::arg("U"), py::arg("cfl"))
        .def("patch_fluxes", &PyNavierStokes3D::patch_fluxes)
        .def("wall", &PyNavierStokes3D::wall, py::arg("patch"))
        .def("wall_pressure", &PyNavierStokes3D::wall_pressure, py::arg("patch"))
        .def("wall_distance", &PyNavierStokes3D::wall_distance, py::arg("block"))
        .def("centres", &PyNavierStokes3D::centres, py::arg("block"))
        .def("cell_fields", &PyNavierStokes3D::cell_fields, py::arg("block"))
        .def("volume", &PyNavierStokes3D::volume, py::arg("block"))
        .def("set_source", &PyNavierStokes3D::set_source, py::arg("source"))
        .def("set_external", &PyNavierStokes3D::set_external, py::arg("patch"), py::arg("w"),
             py::arg("xyz"), py::arg("nu") = py::none(), py::arg("gradient") = py::none())
        .def("advance", &PyNavierStokes3D::advance, py::arg("U"), py::arg("steps"), py::kw_only(),
             py::arg("cfl"), py::arg("global_dt") = false, py::arg("t_end") = py::none(),
             py::arg("time_budget_s") = 0.0)
        .def("solve_steady", &PyNavierStokes3D::solve_steady, py::arg("U"),
             py::arg("options") = py::dict(), py::kw_only(), py::arg("progress") = py::none(),
             py::arg("progress_interval_s") = 0.25, py::arg("time_budget_s") = 0.0)
        .def_property_readonly("vars", &PyNavierStokes3D::vars)
        .def_property_readonly("reference", &PyNavierStokes3D::reference);
}

}  // namespace

REGISTER_BINDINGS(bind_ns3d)
