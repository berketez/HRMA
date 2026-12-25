// bind_euler3d.cpp — 3B çok bloklu Euler çekirdeğinin Python bağlaması.
//
// Alt modül `e3`. Ağ: SOZLESME_3B.md sözlüğü (`hrma-mesh3d/1`).
//   Euler3D(mesh, gamma=, R=, limiter='minmod', shock_band_flux='hllc',
//           noslip_as_slip=False, reference=None)
//     .residual(U) → (dU/dt listesi, bilgi)        U: blok başına (5, ni, nj, nk)
//     .local_dt(U, cfl), .patch_fluxes(), .wall_flux(yama), .metrics(b)
//     .advance(U, steps, …)      SSP-RK2
//     .solve_steady(U, options)  Newton–Krylov
//     .set_source(q | None), .set_external(yama, w)
//   hllc_flux(wL, wR, n, gamma), hll_flux(…)     satır başına bir yüz
//
// 'noslip_*' yamalar bu Euler çekirdeğinde ÇÖZÜLMEZ: varsayılan adlı ret;
// noslip_as_slip=True çağıranın açık seçimidir. Diziler float64 ve C-bitişik
// olmalı (dönüştürülmez); girdi dizileri değişmez.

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

#include "e3_flux.hpp"
#include "e3_mesh_io.hpp"
#include "e3_metrics.hpp"
#include "e3_residual.hpp"
#include "e3_solver.hpp"
#include "fpe.hpp"
#include "registry.hpp"

HRMA_FENV_ACCESS_FILE

namespace py = pybind11;

namespace {

namespace e3 = hrma::native::e3;
namespace io = hrma::native::e3::io;
namespace implicit = hrma::native::implicit;
namespace solver = hrma::native::solver;
using e3::kVars;
using io::Array;
using io::make_array;

constexpr const char* kWho = "HRMA 3B Euler";

// Euler'de kaymaz duvar: varsayılan adlı ret, açık seçimle kaygan duvar.
auto noslip_rule(bool as_slip) {
    return [as_slip](const e3::Patch& p, const std::string& kind, py::dict& params,
                     std::size_t) {
        if (!as_slip) {
            throw e3::MeshError("yama/tur", "yama '" + p.name + "': '" + kind +
                                                "' viskoz çekirdek ister; Euler'de kaygan "
                                                "sayılsın isteniyorsa noslip_as_slip=True verin");
        }
        params = py::dict();
    };
}

class PyEuler3D {
public:
    PyEuler3D(const py::dict& mesh, double gamma, double R, const std::string& limiter,
              const std::string& band, const std::string& sensor, int boundary_order,
              double limiter_epsilon, bool noslip_as_slip, const py::object& reference)
        : kernel_(io::mesh_from(mesh, noslip_rule(noslip_as_slip)),
                  io::config_from(gamma, R, limiter, band, sensor,
                                  boundary_order, limiter_epsilon)),
          state_(kVars * kernel_.cells(), 0.0),
          rate_(state_.size(), 0.0) {
        reference_ = io::reference_from(kernel_.mesh(), kernel_.config().gas, reference);
    }

    py::tuple residual(const py::sequence& U) {
        const io::BusyLock lock(busy_);
        load(U);
        {
            const py::gil_scoped_release release;
            kernel_.evaluate(state_.data(), rate_.data());
        }
        py::dict info;
        info["sensor_cells"] = kernel_.sensor_cells();
        info["hll_faces"] = kernel_.hll_faces();
        return py::make_tuple(unpack(rate_), info);
    }

    py::list local_dt(const py::sequence& U, double cfl) {
        const io::BusyLock lock(busy_);
        if (!std::isfinite(cfl) || !(cfl > 0.0)) {
            throw py::value_error("cfl sonlu ve pozitif olmalı");
        }
        load(U);
        std::vector<double> dt(kernel_.cells());
        kernel_.load_state(state_.data());
        kernel_.local_dt(cfl, dt.data());
        py::list out;
        for (std::size_t b = 0; b < mesh().blocks().size(); ++b) {
            const e3::Index3& n = mesh().blocks()[b].n;
            Array a = make_array({n[0], n[1], n[2]});
            const double* from = dt.data() + mesh().offset(b);
            std::copy(from, from + mesh().blocks()[b].cells, a.mutable_data());
            out.append(a);
        }
        return out;
    }

    // Son kalıntı çağrısının yama akıları (DIŞA doğru, basınç dahil).
    py::dict patch_fluxes() const {
        py::dict d;
        for (std::size_t q = 0; q < mesh().patches().size(); ++q) {
            const e3::PatchFlux f = kernel_.patch_flux(q);
            py::dict one;
            one["mass"] = f.mass;
            one["momentum"] = py::make_tuple(f.momentum[0], f.momentum[1], f.momentum[2]);
            one["energy"] = f.energy;
            const py::str name(mesh().patches()[q].name);
            if (d.contains(name)) {
                // Aynı adlı yamalar (bloklara bölünmüş duvar) toplanır.
                const py::dict old = d[name].cast<py::dict>();
                const auto m = old["momentum"].cast<e3::Vec3>();
                one["mass"] = f.mass + old["mass"].cast<double>();
                one["energy"] = f.energy + old["energy"].cast<double>();
                one["momentum"] = py::make_tuple(f.momentum[0] + m[0], f.momentum[1] + m[1],
                                                 f.momentum[2] + m[2]);
            }
            d[name] = one;
        }
        return d;
    }

    Array wall_pressure(std::size_t patch) const {
        return io::wall_pressure(kernel_, patch,
                                 "wall_pressure: yama kaygan duvar ya da simetri değil");
    }

    py::dict metrics(std::size_t b) const {
        if (b >= mesh().blocks().size()) {
            throw py::index_error("blok numarası geçersiz");
        }
        const e3::BlockGeometry& g = mesh().blocks()[b];
        py::dict d;
        Array v = make_array({g.n[0], g.n[1], g.n[2]});
        std::copy(g.volume.begin(), g.volume.end(), v.mutable_data());
        d["volume"] = v;
        constexpr const char* names[3] = {"face_i", "face_j", "face_k"};
        for (std::size_t k = 0; k < 3; ++k) {
            const e3::FaceSet& f = g.face[k];
            Array s = make_array({f.shape[0], f.shape[1], f.shape[2], 3});
            double* o = s.mutable_data();
            for (std::size_t c = 0; c < f.area.size(); ++c) {
                o[3 * c] = f.nx[c] * f.area[c];
                o[3 * c + 1] = f.ny[c] * f.area[c];
                o[3 * c + 2] = f.nz[c] * f.area[c];
            }
            d[names[k]] = s;
        }
        return d;
    }

    py::dict mesh_report() const {
        py::dict d;
        d["cells"] = mesh().cells();
        d["blocks"] = mesh().blocks().size();
        d["interfaces"] = mesh().interfaces().size();
        d["patches"] = mesh().patches().size();
        d["extent_m"] = mesh().extent();
        d["worst_closure"] = mesh().worst_closure();
        d["worst_node_gap"] = mesh().worst_node_gap();
        return d;
    }

    void set_source(const py::object& q) {
        const io::BusyLock lock(busy_);
        if (q.is_none()) {
            kernel_.set_source(nullptr);
            return;
        }
        std::vector<double> flat(state_.size());
        pack(q.cast<py::sequence>(), "kaynak", flat);
        kernel_.set_source(flat.data());
    }

    void set_external(std::size_t patch, const py::object& w) {
        const io::BusyLock lock(busy_);
        if (patch >= mesh().patches().size()) {
            throw py::index_error("yama numarası geçersiz");
        }
        const e3::FaceRange& r = mesh().patches()[patch].at;
        const Array a = io::checked(kWho, w, {kVars, r.length(0), r.length(1), e3::kGhost}, "hayalet");
        kernel_.set_external(patch, a.data());
    }

    py::dict advance(const py::sequence& U, long steps, double cfl, const py::object& cfl_start,
                     long ramp_steps, long step_offset, bool global_dt, const py::object& t_end,
                     double residual_tol, const py::object& progress, double interval_s,
                     double budget_s) {
        const io::BusyLock lock(busy_);
        load(U);
        e3::MarchSettings3 s;
        s.max_steps = steps;
        s.cfl = cfl;
        s.cfl_start = cfl_start.is_none() ? cfl : cfl_start.cast<double>();
        s.ramp_steps = ramp_steps;
        s.step_offset = step_offset;
        s.global_dt = global_dt;
        s.t_end = t_end.is_none() ? -1.0 : t_end.cast<double>();
        s.residual_tol = residual_tol;
        const solver::RunControl control = io::make_control(progress, interval_s, budget_s);
        e3::MarchReport3 rep;
        {
            const py::gil_scoped_release release;
            e3::March3 march(kernel_);
            rep = march.run(state_.data(), s, reference_or_unit(), control);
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
        {
            const py::gil_scoped_release release;
            e3::Steady3 steady(kernel_, opt.newton, reference_, opt.freeze,
                                opt.linear_stall);
            rep = steady.run(state_.data(), control);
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
        d["residual"] = rep.steps.empty() ? std::nan("") : rep.steps.back().residual;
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
    const e3::Mesh& mesh() const noexcept { return kernel_.mesh(); }

    e3::Reference reference_or_unit() const noexcept {
        return reference_.rho > 0.0 ? reference_ : e3::Reference{1.0, 1.0, 1.0};
    }
    void pack(const py::sequence& U, const char* what, std::vector<double>& flat) const {
        io::pack(kWho, mesh(), kVars, U, what, flat);
    }
    void load(const py::sequence& U) { pack(U, "U", state_); }
    py::list unpack(const std::vector<double>& flat) const {
        return io::unpack(mesh(), kVars, flat);
    }

    e3::Residual3 kernel_;
    std::vector<double> state_, rate_;
    e3::Reference reference_;
    std::atomic_flag busy_ = ATOMIC_FLAG_INIT;
};

// (m, 5), (m, 5), (m, 3) → (m, 5); birim alan akısı, satır başına bir yüz.
Array face_fluxes(const Array& l, const Array& r, const Array& n, double gamma, bool hllc) {
    const std::size_t m = l.ndim() == 2 ? static_cast<std::size_t>(l.shape(0)) : 0;
    const Array wl = io::checked(kWho, l, {m, kVars}, "wL");
    const Array wr = io::checked(kWho, r, {m, kVars}, "wR");
    const Array nn = io::checked(kWho, n, {m, 3}, "n");
    if (!std::isfinite(gamma) || !(gamma > 1.0)) {
        throw py::value_error("gamma > 1 olmalı");
    }
    Array out = make_array({m, kVars});
    for (std::size_t q = 0; q < m; ++q) {
        double a[kVars];
        double b[kVars];
        double f[kVars];
        for (std::size_t v = 0; v < kVars; ++v) {
            a[v] = wl.data()[kVars * q + v];
            b[v] = wr.data()[kVars * q + v];
        }
        for (const auto* w : {&a, &b}) {
            if (!e3::physical3({(*w)[0], (*w)[1], (*w)[2], (*w)[3], (*w)[4]})) {
                throw hrma::native::euler::NonPhysicalState(
                    "HRMA 3B Euler: fiziksel olmayan yüz durumu (satır " + std::to_string(q) +
                    ")");
            }
        }
        const double* s = nn.data() + 3 * q;
        hllc ? e3::hllc_flux(a, b, s[0], s[1], s[2], gamma, f)
             : e3::hll_flux(a, b, s[0], s[1], s[2], gamma, f);
        std::copy(f, f + kVars, out.mutable_data() + kVars * q);
    }
    return out;
}

void bind_euler3d(py::module_& m) {
    py::module_ s = m.def_submodule("e3", "3B çok bloklu Euler çekirdeği");
    py::register_exception<e3::MeshError>(s, "MeshError", PyExc_ValueError);
    s.attr("MESH_SCHEMA") = "hrma-mesh3d/1";
    s.attr("NUM_VARS") = kVars;
    s.attr("GHOST_LAYERS") = e3::kGhost;
    s.def("hllc_flux",
          [](const Array& l, const Array& r, const Array& n, double g) {
              return face_fluxes(l, r, n, g, true);
          },
          py::arg("wL").noconvert(), py::arg("wR").noconvert(), py::arg("n").noconvert(),
          py::arg("gamma"));
    s.def("hll_flux",
          [](const Array& l, const Array& r, const Array& n, double g) {
              return face_fluxes(l, r, n, g, false);
          },
          py::arg("wL").noconvert(), py::arg("wR").noconvert(), py::arg("n").noconvert(),
          py::arg("gamma"));
    py::class_<PyEuler3D>(s, "Euler3D")
        .def(py::init<const py::dict&, double, double, const std::string&, const std::string&,
                      const std::string&, int, double, bool, const py::object&>(),
             py::arg("mesh"), py::kw_only(), py::arg("gamma"), py::arg("R"),
             py::arg("limiter") = "minmod", py::arg("shock_band_flux") = "hllc",
             py::arg("shock_sensor") = "jst", py::arg("boundary_order") = 1,
             py::arg("limiter_epsilon") = 1.0,
             py::arg("noslip_as_slip") = false, py::arg("reference") = py::none())
        .def("residual", &PyEuler3D::residual, py::arg("U"))
        .def("local_dt", &PyEuler3D::local_dt, py::arg("U"), py::arg("cfl"))
        .def("patch_fluxes", &PyEuler3D::patch_fluxes)
        .def("wall_pressure", &PyEuler3D::wall_pressure, py::arg("patch"))
        .def("metrics", &PyEuler3D::metrics, py::arg("block"))
        .def("mesh_report", &PyEuler3D::mesh_report)
        .def("set_source", &PyEuler3D::set_source, py::arg("source"))
        .def("set_external", &PyEuler3D::set_external, py::arg("patch"), py::arg("w"))
        .def("advance", &PyEuler3D::advance, py::arg("U"), py::arg("steps"), py::kw_only(),
             py::arg("cfl"), py::arg("cfl_start") = py::none(), py::arg("ramp_steps") = 1,
             py::arg("step_offset") = 0, py::arg("global_dt") = false,
             py::arg("t_end") = py::none(), py::arg("residual_tol") = 0.0,
             py::arg("progress") = py::none(), py::arg("progress_interval_s") = 0.25,
             py::arg("time_budget_s") = 0.0)
        .def("solve_steady", &PyEuler3D::solve_steady, py::arg("U"),
             py::arg("options") = py::dict(), py::kw_only(), py::arg("progress") = py::none(),
             py::arg("progress_interval_s") = 0.25, py::arg("time_budget_s") = 0.0)
        .def_property_readonly("reference", &PyEuler3D::reference);
}

}  // namespace

REGISTER_BINDINGS(bind_euler3d)
