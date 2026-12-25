// bind_urans3d.cpp — 3B zaman doğru sürücünün Python bağlaması (alt modül `urans3`).
//
//   Urans3D(mesh, gamma=, R=, viscous=None | {…}, limiter=…, …, krylov_vectors=30)
//     viscous=None: Euler (kaymaz duvar yaması reddedilir); sözlük: ns3.NavierStokes3D ile aynı.
//     .start(U, time=, steps=, U_back=, dt_back=, U_older=, dt_older=)
//     .step(dt, options={…}, progress=, time_budget_s=) → adım raporu
//     .state() → ara kaydın tamamı; start(**state) koşuyu bit-aynı sürdürür
//     .set_patch(yama, p= | p0= | T0= | T= | u=)   tⁿ⁺¹ sınır verisi, step'ten ÖNCE
//     .set_external(yama, w, xyz=, nu=, gradient=), .set_source(q | None)
//     .patch_fluxes(), .wall_pressure(yama)        son kabul edilen adımın
//     .residual(U), .local_dt(U, cfl)
//
// `step` biter ya da kesilirse adı rapordadır ('converged', 'max_iterations',
// 'cancelled', 'time_budget', …); yakınsamayan adım kabul EDİLMEZ, durum değişmez.

#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>
#include <pybind11/stl.h>

#include <atomic>
#include <cmath>
#include <cstddef>
#include <memory>
#include <stdexcept>
#include <string>
#include <type_traits>
#include <utility>
#include <vector>

#include "e3_mesh_io.hpp"
#include "e3_metrics.hpp"
#include "e3_solver.hpp"
#include "e3_unsteady.hpp"
#include "e3_viscous.hpp"
#include "e3_viscous_io.hpp"
#include "fpe.hpp"
#include "registry.hpp"

HRMA_FENV_ACCESS_FILE

namespace py = pybind11;

namespace {

namespace e3 = hrma::native::e3;
namespace io = hrma::native::e3::io;
namespace solver = hrma::native::solver;
namespace unsteady = hrma::native::unsteady;
namespace viscous = hrma::native::viscous;
using e3::kVars;
using io::Array;
using io::make_array;
using io::take;

constexpr const char* kWho = "HRMA 3B zamana bağlı";

auto euler_rule() {
    return [](const e3::Patch& p, const std::string& kind, py::dict&, std::size_t) {
        throw e3::MeshError("yama/tur", "yama '" + p.name + "': '" + kind +
                                            "' viskoz çekirdek ister ('viscous' verin)");
    };
}

unsteady::DualTimeSettings dual_settings(const py::dict& given) {
    unsteady::DualTimeSettings s;
    py::dict d(given.attr("copy")());
    take(d, "drop", s.drop);
    take(d, "drop_limit", s.drop_limit);
    take(d, "truncation_factor", s.truncation_factor);
    take(d, "roundoff", s.roundoff);
    take(d, "max_iterations", s.max_iterations);
    take(d, "predictor", s.predictor);
    take(d, "pseudo_cfl", s.pseudo_cfl);
    take(d, "pseudo_cut", s.pseudo_cut);
    take(d, "pseudo_growth", s.pseudo_growth);
    take(d, "pseudo_floor", s.pseudo_floor);
    take(d, "forcing_max", s.forcing_max);
    take(d, "forcing_min", s.forcing_min);
    take(d, "max_relative_change", s.max_relative_change);
    take(d, "line_search_steps", s.line_search_steps);
    take(d, "max_backtracks", s.max_backtracks);
    take(d, "precond_cycles", s.precond_cycles);
    take(d, "refactor_every", s.refactor_every);
    take(d, "freeze_after", s.freeze_after);
    take(d, "freeze_rounds", s.freeze_rounds);
    io::reject_unknown(d, "options");
    s.validate();
    return s;
}

// İki çekirdeğin ortak yüzü.
struct Driver {
    Driver() = default;
    Driver(const Driver&) = delete;
    Driver& operator=(const Driver&) = delete;
    virtual ~Driver() = default;
    virtual std::size_t vars() const = 0;
    virtual const e3::Residual3& inviscid() const = 0;
    virtual void evaluate(const double* U, double* rate) = 0;
    virtual void local_dt(const double* U, double cfl, double* dt) = 0;
    virtual void set_patch(std::size_t q, const e3::PatchParams& p) = 0;
    virtual void set_external(std::size_t q, const double* w, const double* xyz, const double* nt,
                              const double* gradient) = 0;
    virtual void set_source(const double* q) = 0;
    virtual e3::PatchFlux patch_flux(std::size_t q) const = 0;
    virtual e3::Vec3 viscous_force(std::size_t q) const = 0;
    virtual void start(e3::TimeHistory h) = 0;
    virtual const e3::TimeHistory& history() const = 0;
    virtual bool started() const = 0;
    virtual unsteady::StepReport step(double dt, const unsteady::DualTimeSettings& s,
                                      const solver::RunControl& control) = 0;
};

template <class Kernel, class Stepper>
struct DriverOf final : Driver {
    std::unique_ptr<Kernel> kernel;
    Stepper stepper;

    DriverOf(std::unique_ptr<Kernel> k, const e3::Reference& ref, int krylov)
        : kernel(std::move(k)), stepper(*kernel, ref, krylov) {}

    static constexpr bool kViscous = std::is_same_v<Kernel, e3::NsResidual3>;

    std::size_t vars() const override { return kernel->vars(); }
    const e3::Residual3& inviscid() const override {
        if constexpr (kViscous) {
            return kernel->inviscid();
        } else {
            return *kernel;
        }
    }
    void evaluate(const double* U, double* rate) override {
        stepper.touch();
        kernel->evaluate(U, rate);
    }
    void local_dt(const double* U, double cfl, double* dt) override {
        stepper.touch();
        kernel->load_state(U);
        kernel->local_dt(cfl, dt);
    }
    void set_patch(std::size_t q, const e3::PatchParams& p) override {
        stepper.touch();
        kernel->set_patch_params(q, p);
    }
    void set_external(std::size_t q, const double* w, const double* xyz, const double* nt,
                      const double* gradient) override {
        stepper.touch();
        if constexpr (kViscous) {
            if (xyz == nullptr) {
                throw py::value_error("viskoz çekirdekte 'xyz' (hayalet noktaları) gerekir");
            }
            kernel->set_external(q, w, xyz, nt, gradient);
        } else {
            if (xyz != nullptr || nt != nullptr || gradient != nullptr) {
                throw py::value_error("Euler çekirdeğinde yalnız 'w' verilir");
            }
            kernel->set_external(q, w);
        }
    }
    void set_source(const double* q) override {
        stepper.touch();
        kernel->set_source(q);
    }
    e3::PatchFlux patch_flux(std::size_t q) const override { return kernel->patch_flux(q); }
    e3::Vec3 viscous_force(std::size_t q) const override {
        if constexpr (kViscous) {
            return kernel->viscous().patch_flux(q).momentum;
        } else {
            (void)q;
            return {0.0, 0.0, 0.0};
        }
    }
    void start(e3::TimeHistory h) override { stepper.start(std::move(h)); }
    const e3::TimeHistory& history() const override { return stepper.history(); }
    bool started() const override { return stepper.started(); }
    unsteady::StepReport step(double dt, const unsteady::DualTimeSettings& s,
                              const solver::RunControl& control) override {
        return stepper.step(dt, s, control);
    }
};

class PyUrans3D {
public:
    PyUrans3D(const py::dict& mesh, double gamma, double R, const py::object& visc,
              const std::string& limiter, const std::string& band, const std::string& sensor,
              int boundary_order, double limiter_epsilon, const py::object& reference,
              int krylov_vectors) {
        if (!std::isfinite(gamma) || !(gamma > 1.0) || !std::isfinite(R) || !(R > 0.0)) {
            throw py::value_error("HRMA 3B zamana bağlı: gamma > 1 ve R > 0 olmalı");
        }
        if (krylov_vectors < 1) {
            throw py::value_error("krylov_vectors ≥ 1 olmalı");
        }
        const e3::Config3 c =
            io::config_from(gamma, R, limiter, band, sensor, boundary_order, limiter_epsilon);
        const auto scales = [&](const e3::Mesh& m) {
            reference_ = io::reference_from(m, c.gas, reference);
            reference_.validate();
        };
        if (visc.is_none()) {
            auto k = std::make_unique<e3::Residual3>(io::mesh_from(mesh, euler_rule()), c);
            scales(k->mesh());
            driver_ = std::make_unique<DriverOf<e3::Residual3, e3::Unsteady3>>(
                std::move(k), reference_, krylov_vectors);
        } else {
            std::vector<e3::WallSpec> walls;
            e3::Mesh m = io::mesh_from(mesh, io::viscous_noslip_rule(kWho, walls));
            walls.resize(m.patches().size());
            auto k = std::make_unique<e3::NsResidual3>(std::move(m), c, std::move(walls),
                                                       io::viscous_config(visc.cast<py::dict>(), gamma, R));
            scales(k->mesh());
            driver_ = std::make_unique<DriverOf<e3::NsResidual3, e3::NsUnsteady3>>(
                std::move(k), reference_, krylov_vectors);
        }
        for (const e3::Patch& p : this->mesh().patches()) {
            params_.push_back(p.params);
        }
        state_.assign(driver_->vars() * cells(), 0.0);
        rate_.assign(state_.size(), 0.0);
    }

    std::size_t vars() const { return driver_->vars(); }
    std::size_t cells() const { return mesh().cells(); }

    void start(const py::sequence& U, double time, long steps, const py::object& back,
               double dt_back, const py::object& older, double dt_older) {
        const io::BusyLock lock(busy_);
        e3::TimeHistory h;
        const auto read = [&](const py::object& a, const char* what, std::vector<double>& out) {
            if (!a.is_none()) {
                out.resize(state_.size());
                io::pack(kWho, mesh(), vars(), a.cast<py::sequence>(), what, out);
            }
        };
        read(U, "U", h.now);
        read(back, "U_back", h.back);
        read(older, "U_older", h.older);
        h.dt1 = dt_back;
        h.dt2 = dt_older;
        h.time = time;
        h.steps = steps;
        driver_->start(std::move(h));
    }

    py::dict state() const {
        need_started();
        const e3::TimeHistory& h = driver_->history();
        const auto field = [&](const std::vector<double>& v, bool have) -> py::object {
            return have ? py::object(io::unpack(mesh(), vars(), v)) : py::object(py::none());
        };
        py::dict d;
        d["U"] = field(h.now, true);
        d["U_back"] = field(h.back, h.dt1 > 0.0);
        d["U_older"] = field(h.older, h.dt2 > 0.0);
        d["dt_back"] = h.dt1;
        d["dt_older"] = h.dt2;
        d["time"] = h.time;
        d["steps"] = h.steps;
        return d;
    }

    py::dict step(double dt, const py::dict& options, const py::object& progress,
                  double interval_s, double budget_s) {
        const io::BusyLock lock(busy_);
        need_started();
        const unsteady::DualTimeSettings s = dual_settings(options);
        const solver::RunControl control = io::make_control(progress, interval_s, budget_s);
        unsteady::StepReport rep;
        {
            const py::gil_scoped_release release;
            rep = driver_->step(dt, s, control);
        }
        const auto norms = [&](const unsteady::EquationNorms& n) {
            return std::vector<double>(n.begin(),
                                       n.begin() + static_cast<std::ptrdiff_t>(vars()));
        };
        py::dict d;
        d["reason"] = rep.reason;
        d["converged"] = rep.converged;
        d["order"] = rep.order;
        d["dt"] = rep.dt;
        d["time"] = rep.time;
        d["iterations"] = rep.iterations;
        d["residual_calls"] = rep.residual_calls;
        d["gmres_iterations"] = rep.gmres_iterations;
        d["factorizations"] = rep.factorizations;
        d["rejections"] = rep.rejections;
        d["freezes"] = rep.freezes;
        d["predicted"] = rep.predicted;
        d["drop_min"] = rep.smallest_drop;
        std::vector<std::size_t> exempt;
        for (std::size_t q = 0; q < vars(); ++q) {
            if (((rep.exempt >> q) & 1u) != 0) {
                exempt.push_back(q);
            }
        }
        d["exempt"] = exempt;
        d["roundoff_floor"] = rep.floor;
        d["norm_start"] = norms(rep.start);
        d["norm_final"] = norms(rep.final);
        d["truncation"] = norms(rep.truncation);
        d["seconds"] = rep.seconds;
        d["residual_seconds"] = rep.residual_seconds;
        d["precond_seconds"] = rep.precond_seconds;
        d["last_rejection"] = rep.last_rejection;
        py::list hist;
        for (const unsteady::InnerRecord& r : rep.history) {
            hist.append(py::make_tuple(norms(r.norms), r.gmres_iterations, r.linear_residual,
                                       r.alpha));
        }
        d["history"] = hist;
        return d;
    }

    py::list residual(const py::sequence& U) {
        const io::BusyLock lock(busy_);
        io::pack(kWho, mesh(), vars(), U, "U", state_);
        driver_->evaluate(state_.data(), rate_.data());
        return io::unpack(mesh(), vars(), rate_);
    }

    py::list local_dt(const py::sequence& U, double cfl) {
        const io::BusyLock lock(busy_);
        if (!std::isfinite(cfl) || !(cfl > 0.0)) {
            throw py::value_error("cfl sonlu ve pozitif olmalı");
        }
        io::pack(kWho, mesh(), vars(), U, "U", state_);
        std::vector<double> dt(cells());
        driver_->local_dt(state_.data(), cfl, dt.data());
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

    // Yalnız verilen anahtarlar değişir; tür için anlamsız anahtar adlı ret.
    void set_patch(std::size_t q, const py::kwargs& given) {
        const io::BusyLock lock(busy_);
        const e3::Patch& p = patch(q);
        e3::PatchParams next = params_[q];
        py::dict d(given.attr("copy")());
        if (p.kind == e3::PatchKind::kInletTotal) {
            take(d, "p0", next.p0);
            take(d, "T0", next.T0);
        } else if (p.kind == e3::PatchKind::kOutletPressure ||
                   p.kind == e3::PatchKind::kFarField) {
            take(d, "p", next.p);
            next.has_T = next.has_T || d.contains("T");
            take(d, "T", next.T);
            if (p.kind == e3::PatchKind::kFarField) {
                take(d, "u", next.u);
            }
        }
        io::reject_unknown(d, "yama '" + p.name + "' verisi");
        driver_->set_patch(q, next);
        params_[q] = next;
    }

    void set_external(std::size_t q, const py::object& w, const py::object& xyz,
                      const py::object& nu, const py::object& gradient) {
        const io::BusyLock lock(busy_);
        const e3::FaceRange& r = patch(q).at;
        const std::size_t n1 = r.length(0), n2 = r.length(1), nf = vars() == 6 ? 6 : 4;
        const auto read = [&](const py::object& a, std::vector<std::size_t> shape,
                              const char* what) {
            return a.is_none() ? Array() : io::checked(kWho, a, std::move(shape), what);
        };
        const Array a = read(w, {kVars, n1, n2, e3::kGhost}, "hayalet");
        const Array x = read(xyz, {3, n1, n2}, "hayalet noktası");
        const Array t = read(nu, {2, n1, n2}, "nu");
        const Array g = read(gradient, {nf, 3, n1, n2}, "gradient");
        if (w.is_none() || (vars() == 6) == nu.is_none()) {
            throw py::value_error("'w' zorunlu; 'nu' yalnız ve ancak SA'lı çekirdekte verilir");
        }
        driver_->set_external(q, a.data(), xyz.is_none() ? nullptr : x.data(),
                              nu.is_none() ? nullptr : t.data(),
                              gradient.is_none() ? nullptr : g.data());
    }

    void set_source(const py::object& q) {
        const io::BusyLock lock(busy_);
        if (q.is_none()) {
            driver_->set_source(nullptr);
            return;
        }
        std::vector<double> flat(state_.size());
        io::pack(kWho, mesh(), vars(), q.cast<py::sequence>(), "kaynak", flat);
        driver_->set_source(flat.data());
    }

    // Yama başına DIŞA akış (birim zamanda) ve kuvvet: momentum basınç ve viskoz
    // payı içerir; duvarda akışkanın duvara uyguladığı kuvvettir [N].
    py::list patch_fluxes() const {
        py::list out;
        for (std::size_t q = 0; q < mesh().patches().size(); ++q) {
            const e3::PatchFlux f = driver_->patch_flux(q);
            const e3::Vec3 v = driver_->viscous_force(q);
            py::dict d;
            d["name"] = mesh().patches()[q].name;
            d["mass"] = f.mass;
            d["momentum"] = py::make_tuple(f.momentum[0], f.momentum[1], f.momentum[2]);
            d["viscous_momentum"] = py::make_tuple(v[0], v[1], v[2]);
            d["energy"] = f.energy;
            out.append(d);
        }
        return out;
    }

    Array wall_pressure(std::size_t q) const {
        return io::wall_pressure(driver_->inviscid(), q,
                                 "wall_pressure: yama duvar ya da simetri değil");
    }

    py::dict reference() const {
        py::dict d;
        d["rho"] = reference_.rho;
        d["a"] = reference_.a;
        d["length"] = reference_.length;
        return d;
    }
    double time() const {
        need_started();
        return driver_->history().time;
    }
    long steps() const {
        need_started();
        return driver_->history().steps;
    }

private:
    const e3::Mesh& mesh() const { return driver_->inviscid().mesh(); }
    const e3::Patch& patch(std::size_t q) const {
        if (q >= mesh().patches().size()) {
            throw py::index_error("yama numarası geçersiz");
        }
        return mesh().patches()[q];
    }
    void need_started() const {
        if (!driver_->started()) {
            throw std::logic_error("HRMA 3B zamana bağlı: önce start(U) çağrılmalı");
        }
    }

    std::unique_ptr<Driver> driver_;
    std::vector<e3::PatchParams> params_;
    std::vector<double> state_, rate_;
    e3::Reference reference_;
    std::atomic_flag busy_ = ATOMIC_FLAG_INIT;
};

void bind_urans3d(py::module_& m) {
    py::module_ s = m.def_submodule("urans3", "3B zaman doğru (BDF2 + ikili zaman) sürücü");
    s.def(
        "bdf_coefficients",
        [](double dt, double previous) {
            const unsteady::TimeCoefficients c =
                previous > 0.0 ? unsteady::bdf2(dt, previous) : unsteady::bdf1(dt);
            return py::make_tuple(c.lead, -c.lead - c.trail, c.trail);
        },
        py::arg("dt"), py::arg("previous") = 0.0);
    py::class_<PyUrans3D>(s, "Urans3D")
        .def(py::init<const py::dict&, double, double, const py::object&, const std::string&,
                      const std::string&, const std::string&, int, double, const py::object&,
                      int>(),
             py::arg("mesh"), py::kw_only(), py::arg("gamma"), py::arg("R"),
             py::arg("viscous") = py::none(), py::arg("limiter") = "minmod",
             py::arg("shock_band_flux") = "hllc", py::arg("shock_sensor") = "jst",
             py::arg("boundary_order") = 1, py::arg("limiter_epsilon") = 1.0,
             py::arg("reference") = py::none(), py::arg("krylov_vectors") = 30)
        .def("start", &PyUrans3D::start, py::arg("U"), py::kw_only(), py::arg("time") = 0.0,
             py::arg("steps") = 0, py::arg("U_back") = py::none(), py::arg("dt_back") = 0.0,
             py::arg("U_older") = py::none(), py::arg("dt_older") = 0.0)
        .def("step", &PyUrans3D::step, py::arg("dt"), py::arg("options") = py::dict(),
             py::kw_only(), py::arg("progress") = py::none(),
             py::arg("progress_interval_s") = 0.25, py::arg("time_budget_s") = 0.0)
        .def("state", &PyUrans3D::state)
        .def("residual", &PyUrans3D::residual, py::arg("U"))
        .def("local_dt", &PyUrans3D::local_dt, py::arg("U"), py::arg("cfl"))
        .def("set_patch", &PyUrans3D::set_patch, py::arg("patch"))
        .def("set_external", &PyUrans3D::set_external, py::arg("patch"), py::arg("w"),
             py::arg("xyz") = py::none(), py::arg("nu") = py::none(),
             py::arg("gradient") = py::none())
        .def("set_source", &PyUrans3D::set_source, py::arg("source"))
        .def("patch_fluxes", &PyUrans3D::patch_fluxes)
        .def("wall_pressure", &PyUrans3D::wall_pressure, py::arg("patch"))
        .def_property_readonly("vars", &PyUrans3D::vars)
        .def_property_readonly("cells", &PyUrans3D::cells)
        .def_property_readonly("time", &PyUrans3D::time)
        .def_property_readonly("steps", &PyUrans3D::steps)
        .def_property_readonly("reference", &PyUrans3D::reference);
}

}  // namespace

REGISTER_BINDINGS(bind_urans3d)
