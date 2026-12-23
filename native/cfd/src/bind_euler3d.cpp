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
#include <initializer_list>
#include <memory>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include "e3_flux.hpp"
#include "e3_metrics.hpp"
#include "e3_residual.hpp"
#include "e3_solver.hpp"
#include "fpe.hpp"
#include "registry.hpp"

HRMA_FENV_ACCESS_FILE

namespace py = pybind11;

namespace {

namespace e3 = hrma::native::e3;
namespace implicit = hrma::native::implicit;
namespace solver = hrma::native::solver;
using e3::kVars;
using Array = py::array_t<double, py::array::c_style>;

std::string shape_text(const py::array& a) {
    std::string s = "(";
    for (py::ssize_t k = 0; k < a.ndim(); ++k) {
        s += (k ? ", " : "") + std::to_string(a.shape(k));
    }
    return s + ")";
}

// float64 + C-bitişik + istenen şekil; değilse adlı ret (dönüştürme yok).
Array checked(const py::handle& h, const std::vector<std::size_t>& want, const std::string& what) {
    if (!py::isinstance<Array>(h)) {
        throw py::type_error("HRMA 3B Euler: " + what + " C-bitişik float64 dizi olmalı");
    }
    const Array a = py::reinterpret_borrow<Array>(h);
    bool ok = static_cast<std::size_t>(a.ndim()) == want.size();
    std::string text = "(";
    for (std::size_t k = 0; k < want.size(); ++k) {
        ok = ok && static_cast<std::size_t>(a.shape(static_cast<py::ssize_t>(k))) == want[k];
        text += (k ? ", " : "") + std::to_string(want[k]);
    }
    if (!ok) {
        throw py::value_error("HRMA 3B Euler: " + what + " şekli " + shape_text(a) +
                              ", beklenen " + text + ")");
    }
    return a;
}

Array make_array(const std::vector<std::size_t>& shape) {
    std::vector<py::ssize_t> s(shape.begin(), shape.end());
    return Array(s);
}

template <class T>
void take(py::dict& d, const char* key, T& target) {
    if (d.contains(key)) {
        target = d[key].cast<T>();
        d.attr("pop")(key);
    }
}
void reject_unknown(const py::dict& d, const std::string& what) {
    if (!d.empty()) {
        throw py::value_error(what + ": bilinmeyen anahtar " +
                              py::repr(py::list(d.attr("keys")())).cast<std::string>());
    }
}

py::object item(const py::dict& d, const char* key, const std::string& who) {
    if (!d.contains(key)) {
        throw e3::MeshError("sema", who + ": '" + key + "' alanı yok");
    }
    return d[key];
}

int face_from(const std::string& s, const std::string& who) {
    for (int f = 0; f < 6; ++f) {
        if (s == e3::face_name(f)) {
            return f;
        }
    }
    throw e3::MeshError("sema", who + ": yüz adı '" + s + "' tanınmıyor (i- i+ j- j+ k- k+)");
}

std::size_t index_from(const py::handle& h, const std::string& who) {
    const long v = h.cast<long>();
    if (v < 0) {
        throw e3::MeshError("topoloji/aralik", who + ": dizinler negatif olamaz");
    }
    return static_cast<std::size_t>(v);
}

e3::FaceRange range_from(const py::dict& d, const std::string& who) {
    e3::FaceRange r;
    r.block = index_from(item(d, "block", who), who);
    r.face = face_from(item(d, "face", who).cast<std::string>(), who);
    const auto span = item(d, "range", who).cast<std::vector<std::vector<long>>>();
    if (span.size() != 2 || span[0].size() != 2 || span[1].size() != 2) {
        throw e3::MeshError("sema", who + ": 'range' [[lo, hi], [lo, hi]] olmalı");
    }
    for (std::size_t q = 0; q < 2; ++q) {
        for (std::size_t s = 0; s < 2; ++s) {
            r.range[q][s] = index_from(py::int_(span[q][s]), who);
        }
    }
    return r;
}

e3::Patch patch_from(const py::dict& d, std::size_t q, bool noslip_as_slip) {
    e3::Patch p;
    const std::string who = "yama " + std::to_string(q);
    p.name = item(d, "name", who).cast<std::string>();
    p.at = range_from(d, who + " ('" + p.name + "')");
    const std::string kind = item(d, "kind", who).cast<std::string>();
    py::dict given = d.contains("params") && !d["params"].is_none()
                         ? py::dict(d["params"].attr("copy")())
                         : py::dict();
    const auto need = [&](const char* key) {
        if (!given.contains(key)) {
            throw e3::MeshError("yama/parametre", "yama '" + p.name + "' (" + kind + "): '" + key +
                                                      "' eksik");
        }
    };
    if (kind == "inlet_total") {
        p.kind = e3::PatchKind::kInletTotal;
        need("p0");
        need("T0");
        take(given, "p0", p.params.p0);
        take(given, "T0", p.params.T0);
    } else if (kind == "outlet_pressure") {
        p.kind = e3::PatchKind::kOutletPressure;
        need("p");
        take(given, "p", p.params.p);
        p.params.has_T = given.contains("T");
        take(given, "T", p.params.T);
    } else if (kind == "farfield") {
        p.kind = e3::PatchKind::kFarField;
        need("p");
        need("T");
        need("u");
        take(given, "p", p.params.p);
        take(given, "T", p.params.T);
        // u: sayı (+x yönü) ya da üç bileşen.
        const py::object u = given["u"];
        given.attr("pop")("u");
        if (py::isinstance<py::float_>(u) || py::isinstance<py::int_>(u)) {
            p.params.u = {u.cast<double>(), 0.0, 0.0};
        } else {
            p.params.u = u.cast<std::array<double, 3>>();
        }
        take(given, "stagnant", p.params.stagnant);
    } else if (kind == "slip_wall") {
        p.kind = e3::PatchKind::kSlipWall;
    } else if (kind == "symmetry") {
        p.kind = e3::PatchKind::kSymmetry;
    } else if (kind == "external") {
        p.kind = e3::PatchKind::kExternal;
    } else if (kind == "noslip_adiabatic" || kind == "noslip_isothermal") {
        if (!noslip_as_slip) {
            throw e3::MeshError("yama/tur", "yama '" + p.name + "': '" + kind +
                                                "' viskoz çekirdek ister; Euler'de kaygan "
                                                "sayılsın isteniyorsa noslip_as_slip=True verin");
        }
        p.kind = e3::PatchKind::kSlipWall;
        given = py::dict();
    } else {
        throw e3::MeshError("yama/tur", "yama '" + p.name + "': tür '" + kind + "' tanınmıyor");
    }
    reject_unknown(given, "yama '" + p.name + "' params");
    return p;
}

e3::Mesh mesh_from(const py::dict& d, bool noslip_as_slip) {
    const std::string schema = item(d, "schema", "ağ").cast<std::string>();
    if (schema != "hrma-mesh3d/1") {
        throw e3::MeshError("sema", "schema 'hrma-mesh3d/1' olmalı; gelen '" + schema + "'");
    }
    if (item(d, "length_unit", "ağ").cast<std::string>() != "m") {
        throw e3::MeshError("sema", "length_unit 'm' olmalı");
    }
    std::vector<e3::BlockGeometry> blocks;
    for (const py::handle h : item(d, "blocks", "ağ")) {
        const py::dict b = py::reinterpret_borrow<py::dict>(h);
        const std::string name = item(b, "name", "blok").cast<std::string>();
        const py::object nodes = item(b, "nodes", "blok '" + name + "'");
        if (!py::isinstance<Array>(nodes)) {
            throw py::type_error("HRMA 3B ağ: '" + name +
                                 "' düğümleri C-bitişik float64 dizi olmalı");
        }
        const Array x = py::reinterpret_borrow<Array>(nodes);
        if (x.ndim() != 4 || x.shape(3) != 3 || x.shape(0) < 2 || x.shape(1) < 2 ||
            x.shape(2) < 2) {
            throw e3::MeshError("blok/boyut", name + ": düğümler (ni+1, nj+1, nk+1, 3) olmalı; "
                                                     "gelen " + shape_text(x));
        }
        blocks.emplace_back(name,
                            e3::Index3{static_cast<std::size_t>(x.shape(0) - 1),
                                       static_cast<std::size_t>(x.shape(1) - 1),
                                       static_cast<std::size_t>(x.shape(2) - 1)},
                            x.data());
    }
    std::vector<e3::Interface> faces;
    for (const py::handle h : item(d, "interfaces", "ağ")) {
        const py::dict f = py::reinterpret_borrow<py::dict>(h);
        const std::string who = "arayüz " + std::to_string(faces.size());
        e3::Interface q;
        q.a = range_from(item(f, "a", who).cast<py::dict>(), who + ".a");
        q.b = range_from(item(f, "b", who).cast<py::dict>(), who + ".b");
        q.transform = item(f, "transform", who).cast<std::array<int, 3>>();
        q.rotation_deg = f.contains("rotation_deg") ? f["rotation_deg"].cast<double>() : 0.0;
        faces.push_back(q);
    }
    std::vector<e3::Patch> patches;
    for (const py::handle h : item(d, "patches", "ağ")) {
        patches.push_back(
            patch_from(py::reinterpret_borrow<py::dict>(h), patches.size(), noslip_as_slip));
    }
    return e3::Mesh(std::move(blocks), std::move(faces), std::move(patches));
}

e3::Limiter limiter_from(const std::string& s) {
    if (s == "minmod") return e3::Limiter::kMinmod;
    if (s == "none") return e3::Limiter::kNone;
    if (s == "first_order") return e3::Limiter::kFirstOrder;
    throw py::value_error("limiter 'minmod', 'none' ya da 'first_order' olmalı; gelen '" + s + "'");
}

implicit::NewtonOptions newton_options(const py::dict& given) {
    implicit::NewtonOptions o;
    // ÖLÇÜLDÜ (22 Ara 2026, 60×12×6 sıvı lüle dilimi, 1e-10'a kalıntı çağrısı):
    // 1 süpürme çevrimi 733, 2 → 414, 4 → 359; süre 2'de en kısa.
    o.precond_cycles = 2;
    py::dict d(given.attr("copy")());
    take(d, "tol_residual", o.criteria.tol_residual);
    take(d, "settle_tol", o.criteria.settle_tol);
    take(d, "settle_window", o.criteria.settle_window);
    take(d, "max_steps", o.criteria.max_steps);
    take(d, "max_residual_calls", o.criteria.max_residual_calls);
    take(d, "plateau_min_samples", o.criteria.plateau_min_samples);
    take(d, "plateau_rel_tol", o.criteria.plateau_rel_tol);
    take(d, "stall_window", o.criteria.stall_window);
    take(d, "stall_ratio", o.criteria.stall_ratio);
    take(d, "cfl_start", o.cfl.cfl);
    take(d, "cfl_max", o.cfl.max);
    take(d, "cfl_growth", o.cfl.growth);
    take(d, "startup_max_steps", o.startup_max_steps);
    take(d, "startup_drop", o.startup_drop);
    take(d, "startup_slow_steps", o.startup_slow_steps);
    take(d, "startup_cycles", o.startup_cycles);
    take(d, "precond_cycles", o.precond_cycles);
    take(d, "gmres_max_iterations", o.gmres_max_iterations);
    take(d, "forcing_max", o.forcing_max);
    take(d, "forcing_min", o.forcing_min);
    take(d, "max_relative_change", o.max_relative_change);
    take(d, "max_escalations", o.max_escalations);
    std::string method = "newton_krylov";
    take(d, "method", method);
    if (method == "newton_krylov") {
        o.method = implicit::SteadyMethod::kNewtonKrylov;
    } else if (method == "sweep") {
        o.method = implicit::SteadyMethod::kTwoWayLine;  // burada: yalnız süpürme adımı
    } else {
        throw py::value_error("method 'newton_krylov' ya da 'sweep' olmalı; gelen '" + method +
                              "'");
    }
    reject_unknown(d, "options");
    return o;
}

solver::RunControl make_control(const py::object& progress, double interval_s, double budget_s) {
    solver::RunControl c;
    c.interval_s = interval_s;
    c.time_budget_s = budget_s;
    if (!progress.is_none()) {
        const py::handle fn = progress;
        c.progress = [fn](const solver::RunProgress& p) {
            const py::gil_scoped_acquire gil;
            py::dict d;
            d["evaluations"] = p.evaluations;
            d["residual"] = p.residual;
            d["time"] = p.time;
            d["elapsed_s"] = p.elapsed_s;
            const py::object r = fn(d);
            return !(py::isinstance<py::bool_>(r) && !r.cast<bool>());
        };
    }
    c.validate();
    return c;
}

class BusyLock {
public:
    explicit BusyLock(std::atomic_flag& f) : flag_(f) {
        if (flag_.test_and_set()) {
            throw std::runtime_error(
                "HRMA 3B Euler: aynı nesne iki iş parçacığından aynı anda kullanılamaz");
        }
    }
    BusyLock(const BusyLock&) = delete;
    BusyLock& operator=(const BusyLock&) = delete;
    ~BusyLock() { flag_.clear(); }

private:
    std::atomic_flag& flag_;
};

class PyEuler3D {
public:
    PyEuler3D(const py::dict& mesh, double gamma, double R, const std::string& limiter,
              const std::string& band, bool noslip_as_slip, const py::object& reference)
        : kernel_(mesh_from(mesh, noslip_as_slip), config(gamma, R, limiter, band)),
          state_(kVars * kernel_.cells(), 0.0),
          rate_(state_.size(), 0.0) {
        set_reference(reference);
    }

    py::tuple residual(const py::sequence& U) {
        const BusyLock lock(busy_);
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
        const BusyLock lock(busy_);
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

    // Kütle geçirmez yamada yüz basıncı p* (son kalıntı çağrısı), (n1, n2).
    Array wall_pressure(std::size_t patch) const {
        if (patch >= mesh().patches().size() || !mesh().patches()[patch].closed()) {
            throw py::value_error("wall_pressure: yama kaygan duvar ya da simetri değil");
        }
        const e3::FaceRange& r = mesh().patches()[patch].at;
        const e3::PatchCells& c = mesh().patch_cells()[patch];
        const e3::FaceSet& f = mesh().blocks()[r.block].face[c.dir];
        const std::vector<double>& plane = kernel_.plane_flux(r.block, r.face);
        const std::size_t width = plane.size() / kVars;
        Array out = make_array({r.length(0), r.length(1)});
        double* o = out.mutable_data();
        for (std::size_t m = 0; m < c.face.size(); ++m) {
            const std::size_t e = c.face[m];
            const std::size_t s = c.slot[m];
            // F = p* n̂ |S| → p* = F·n̂ / |S|; sıfır alanlı yüzde tanımsız.
            o[m] = f.area[e] > 0.0 ? (plane[width + s] * f.nx[e] + plane[2 * width + s] * f.ny[e] +
                                      plane[3 * width + s] * f.nz[e]) /
                                         f.area[e]
                                   : std::nan("");
        }
        return out;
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
        const BusyLock lock(busy_);
        if (q.is_none()) {
            kernel_.set_source(nullptr);
            return;
        }
        std::vector<double> flat(state_.size());
        pack(q.cast<py::sequence>(), "kaynak", flat);
        kernel_.set_source(flat.data());
    }

    void set_external(std::size_t patch, const py::object& w) {
        const BusyLock lock(busy_);
        if (patch >= mesh().patches().size()) {
            throw py::index_error("yama numarası geçersiz");
        }
        const e3::FaceRange& r = mesh().patches()[patch].at;
        const Array a = checked(w, {kVars, r.length(0), r.length(1), e3::kGhost}, "hayalet");
        kernel_.set_external(patch, a.data());
    }

    py::dict advance(const py::sequence& U, long steps, double cfl, const py::object& cfl_start,
                     long ramp_steps, long step_offset, bool global_dt, const py::object& t_end,
                     double residual_tol, const py::object& progress, double interval_s,
                     double budget_s) {
        const BusyLock lock(busy_);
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
        const solver::RunControl control = make_control(progress, interval_s, budget_s);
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
        const BusyLock lock(busy_);
        load(U);
        reference_.validate();
        const implicit::NewtonOptions opt = newton_options(options);
        const solver::RunControl control = make_control(progress, interval_s, budget_s);
        e3::SteadyReport3 rep;
        {
            const py::gil_scoped_release release;
            e3::Steady3 steady(kernel_, opt, reference_);
            rep = steady.run(state_.data(), control);
        }
        py::dict d;
        d["U"] = unpack(state_);
        d["converged"] = rep.converged;
        d["reason"] = rep.reason;
        d["residual_calls"] = rep.residual_calls;
        d["rejected_steps"] = rep.rejected_steps;
        d["escalations"] = rep.escalations;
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
    static e3::Config3 config(double gamma, double R, const std::string& limiter,
                              const std::string& band) {
        e3::Config3 c;
        c.gas = {gamma, R};
        c.limiter = limiter_from(limiter);
        if (band != "hllc" && band != "hll") {
            throw py::value_error("shock_band_flux 'hllc' (kapalı) ya da 'hll' olmalı; gelen '" +
                                  band + "'");
        }
        c.shock_band_hll = band == "hll";
        return c;
    }

    const e3::Mesh& mesh() const noexcept { return kernel_.mesh(); }

    // Öncelik: verilen sözlük; değilse ilk giriş (durma hâli); değilse ilk
    // uzak alan; hiçbiri yoksa boş (kararlı çözüm adlı ret verir).
    void set_reference(const py::object& given) {
        const double g = kernel_.config().gas.gamma;
        const double R = kernel_.config().gas.R;
        reference_.length = mesh().extent();
        if (!given.is_none()) {
            py::dict d(given.attr("copy")());
            take(d, "rho", reference_.rho);
            take(d, "a", reference_.a);
            take(d, "length", reference_.length);
            reject_unknown(d, "reference");
            reference_.validate();
            return;
        }
        for (const e3::PatchKind kind : {e3::PatchKind::kInletTotal, e3::PatchKind::kFarField}) {
            for (const e3::Patch& p : mesh().patches()) {
                if (p.kind != kind) {
                    continue;
                }
                const bool inlet = kind == e3::PatchKind::kInletTotal;
                const double T = inlet ? p.params.T0 : p.params.T;
                reference_.rho = (inlet ? p.params.p0 : p.params.p) / (R * T);
                reference_.a = std::sqrt(g * R * T);
                return;
            }
        }
    }
    e3::Reference reference_or_unit() const noexcept {
        return reference_.rho > 0.0 ? reference_ : e3::Reference{1.0, 1.0, 1.0};
    }

    void pack(const py::sequence& U, const char* what, std::vector<double>& flat) const {
        const std::size_t total = kernel_.cells();
        if (static_cast<std::size_t>(py::len(U)) != mesh().blocks().size()) {
            throw py::value_error(std::string("HRMA 3B Euler: ") + what +
                                  " blok başına bir dizi olmalı");
        }
        for (std::size_t b = 0; b < mesh().blocks().size(); ++b) {
            const e3::BlockGeometry& g = mesh().blocks()[b];
            const py::object one = U[b];
            const Array a = checked(one, {kVars, g.n[0], g.n[1], g.n[2]},
                                    std::string(what) + "[" + std::to_string(b) + "]");
            for (std::size_t v = 0; v < kVars; ++v) {
                const double* from = a.data() + v * g.cells;
                std::copy(from, from + g.cells, flat.data() + v * total + mesh().offset(b));
            }
        }
    }
    void load(const py::sequence& U) { pack(U, "U", state_); }

    py::list unpack(const std::vector<double>& flat) const {
        py::list out;
        const std::size_t total = kernel_.cells();
        for (std::size_t b = 0; b < mesh().blocks().size(); ++b) {
            const e3::BlockGeometry& g = mesh().blocks()[b];
            Array a = make_array({kVars, g.n[0], g.n[1], g.n[2]});
            for (std::size_t v = 0; v < kVars; ++v) {
                const double* from = flat.data() + v * total + mesh().offset(b);
                std::copy(from, from + g.cells, a.mutable_data() + v * g.cells);
            }
            out.append(a);
        }
        return out;
    }

    e3::Residual3 kernel_;
    std::vector<double> state_, rate_;
    e3::Reference reference_;
    std::atomic_flag busy_ = ATOMIC_FLAG_INIT;
};

// (m, 5), (m, 5), (m, 3) → (m, 5); birim alan akısı, satır başına bir yüz.
Array face_fluxes(const Array& l, const Array& r, const Array& n, double gamma, bool hllc) {
    const std::size_t m = l.ndim() == 2 ? static_cast<std::size_t>(l.shape(0)) : 0;
    const Array wl = checked(l, {m, kVars}, "wL");
    const Array wr = checked(r, {m, kVars}, "wR");
    const Array nn = checked(n, {m, 3}, "n");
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
                      bool, const py::object&>(),
             py::arg("mesh"), py::kw_only(), py::arg("gamma"), py::arg("R"),
             py::arg("limiter") = "minmod", py::arg("shock_band_flux") = "hllc",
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
