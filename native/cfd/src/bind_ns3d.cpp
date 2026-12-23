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
// Ağ okuma ve dizi denetimi bind_euler3d.cpp'dekinin eşidir (o dosyanın adsız
// ad alanında olduğu için burada yinelenir; bağlamada ortak başlığa alınmalı).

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

#include "e3_metrics.hpp"
#include "e3_solver.hpp"
#include "e3_viscous.hpp"
#include "fpe.hpp"
#include "registry.hpp"

HRMA_FENV_ACCESS_FILE

namespace py = pybind11;

namespace {

namespace e3 = hrma::native::e3;
namespace implicit = hrma::native::implicit;
namespace solver = hrma::native::solver;
namespace viscous = hrma::native::viscous;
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
        throw py::type_error("HRMA 3B viskoz: " + what + " C-bitişik float64 dizi olmalı");
    }
    const Array a = py::reinterpret_borrow<Array>(h);
    bool ok = static_cast<std::size_t>(a.ndim()) == want.size();
    std::string text = "(";
    for (std::size_t k = 0; k < want.size(); ++k) {
        ok = ok && static_cast<std::size_t>(a.shape(static_cast<py::ssize_t>(k))) == want[k];
        text += (k ? ", " : "") + std::to_string(want[k]);
    }
    if (!ok) {
        throw py::value_error("HRMA 3B viskoz: " + what + " şekli " + shape_text(a) +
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

// Yama + (varsa) kaymaz duvar kaydı. Kaymaz duvar taşınımda kütle geçirmez
// yüzdür (Mesh'te kSlipWall); viskoz pay WallSpec'ten kurulur.
e3::Patch patch_from(const py::dict& d, std::size_t q, e3::WallSpec& wall) {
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
        p.kind = e3::PatchKind::kSlipWall;
        if (kind == "noslip_adiabatic") {
            wall.thermal = e3::WallThermal3::kAdiabatic;
        } else {
            wall.thermal = e3::WallThermal3::kIsothermal;
            need("T_wall");
            const py::object T = given["T_wall"];
            given.attr("pop")("T_wall");
            if (py::isinstance<py::float_>(T) || py::isinstance<py::int_>(T)) {
                wall.T = {T.cast<double>()};
            } else {
                const Array a = checked(T, {p.at.length(0), p.at.length(1)},
                                        "yama '" + p.name + "' T_wall");
                wall.T.assign(a.data(), a.data() + a.size());
            }
        }
    } else {
        throw e3::MeshError("yama/tur", "yama '" + p.name + "': tür '" + kind + "' tanınmıyor");
    }
    reject_unknown(given, "yama '" + p.name + "' params");
    return p;
}

e3::Mesh mesh_from(const py::dict& d, std::vector<e3::WallSpec>& walls) {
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
        walls.emplace_back();
        patches.push_back(
            patch_from(py::reinterpret_borrow<py::dict>(h), patches.size(), walls.back()));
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
    reject_unknown(d, "viscous");
    return c;
}

class PyNavierStokes3D {
public:
    PyNavierStokes3D(const py::dict& mesh, double gamma, double R, const py::dict& visc,
                     const std::string& limiter, const std::string& band,
                     const py::object& reference) {
        if (!std::isfinite(gamma) || !(gamma > 1.0) || !std::isfinite(R) || !(R > 0.0)) {
            throw py::value_error("HRMA 3B viskoz: gamma > 1 ve R > 0 olmalı");
        }
        std::vector<e3::WallSpec> walls;
        e3::Mesh m = mesh_from(mesh, walls);
        e3::Config3 c;
        c.gas = {gamma, R};
        c.limiter = limiter_from(limiter);
        if (band != "hllc" && band != "hll") {
            throw py::value_error("shock_band_flux 'hllc' (kapalı) ya da 'hll' olmalı; gelen '" +
                                  band + "'");
        }
        c.shock_band_hll = band == "hll";
        kernel_ = std::make_unique<e3::NsResidual3>(std::move(m), c, std::move(walls),
                                                    viscous_config(visc, gamma, R));
        state_.assign(vars() * kernel_->cells(), 0.0);
        rate_.assign(state_.size(), 0.0);
        set_reference(reference);
    }

    std::size_t vars() const noexcept { return kernel_->vars(); }

    py::tuple residual(const py::sequence& U) {
        const BusyLock lock(busy_);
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
        const BusyLock lock(busy_);
        load(U);
        kernel_->evaluate_viscous(state_.data(), rate_.data());
        return unpack(rate_);
    }

    py::list local_dt(const py::sequence& U, double cfl) {
        const BusyLock lock(busy_);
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
        if (patch >= mesh().patches().size() || !mesh().patches()[patch].closed()) {
            throw py::value_error("wall_pressure: yama duvar ya da simetri değil");
        }
        const e3::FaceRange& r = mesh().patches()[patch].at;
        const e3::PatchCells& c = mesh().patch_cells()[patch];
        const e3::FaceSet& f = mesh().blocks()[r.block].face[c.dir];
        const std::vector<double>& plane = kernel_->inviscid().plane_flux(r.block, r.face);
        const std::size_t width = plane.size() / kVars;
        Array out = make_array({r.length(0), r.length(1)});
        for (std::size_t m = 0; m < c.face.size(); ++m) {
            const std::size_t e = c.face[m];
            const std::size_t s = c.slot[m];
            out.mutable_data()[m] =
                f.area[e] > 0.0 ? (plane[width + s] * f.nx[e] + plane[2 * width + s] * f.ny[e] +
                                   plane[3 * width + s] * f.nz[e]) /
                                      f.area[e]
                                : std::nan("");
        }
        return out;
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
        const BusyLock lock(busy_);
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
        const BusyLock lock(busy_);
        if (patch >= mesh().patches().size()) {
            throw py::index_error("yama numarası geçersiz");
        }
        const e3::FaceRange& r = mesh().patches()[patch].at;
        const Array a = checked(w, {kVars, r.length(0), r.length(1), e3::kGhost}, "hayalet");
        const Array x = checked(xyz, {3, r.length(0), r.length(1)}, "hayalet noktası");
        if (kernel_->turbulent() == nu.is_none()) {
            throw py::value_error("nu yalnız ve ancak türbülanslı çekirdekte verilir");
        }
        const Array t = nu.is_none() ? Array() : checked(nu, {2, r.length(0), r.length(1)}, "nu");
        const std::size_t nf = kernel_->turbulent() ? 6 : 4;
        const Array g = gradient.is_none()
                            ? Array()
                            : checked(gradient, {nf, 3, r.length(0), r.length(1)}, "gradient");
        kernel_->set_external(patch, a.data(), x.data(), nu.is_none() ? nullptr : t.data(),
                              gradient.is_none() ? nullptr : g.data());
    }

    py::dict advance(const py::sequence& U, long steps, double cfl, bool global_dt,
                     const py::object& t_end, double budget_s) {
        const BusyLock lock(busy_);
        load(U);
        e3::MarchSettings3 s;
        s.max_steps = steps;
        s.cfl = s.cfl_start = cfl;
        s.global_dt = global_dt;
        s.t_end = t_end.is_none() ? -1.0 : t_end.cast<double>();
        const solver::RunControl control = make_control(py::none(), 0.25, budget_s);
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
        const BusyLock lock(busy_);
        load(U);
        reference_.validate();
        const implicit::NewtonOptions opt = newton_options(options);
        const solver::RunControl control = make_control(progress, interval_s, budget_s);
        e3::SteadyReport3 rep;
        double mean = 0.0, turb = 0.0;
        {
            const py::gil_scoped_release release;
            {
                e3::NsSteady3 steady(*kernel_, opt, reference_);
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

    // Öncelik Euler3D ile aynı: verilen; ilk giriş (durma hâli); ilk uzak alan.
    void set_reference(const py::object& given) {
        const double g = kernel_->config().gas.gamma;
        const double R = kernel_->config().gas.R;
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

    void pack(const py::sequence& U, const char* what, std::vector<double>& flat) const {
        const std::size_t total = kernel_->cells();
        if (static_cast<std::size_t>(py::len(U)) != mesh().blocks().size()) {
            throw py::value_error(std::string("HRMA 3B viskoz: ") + what +
                                  " blok başına bir dizi olmalı");
        }
        for (std::size_t b = 0; b < mesh().blocks().size(); ++b) {
            const e3::BlockGeometry& g = mesh().blocks()[b];
            const py::object one = U[b];
            const Array a = checked(one, {vars(), g.n[0], g.n[1], g.n[2]},
                                    std::string(what) + "[" + std::to_string(b) + "]");
            for (std::size_t v = 0; v < vars(); ++v) {
                const double* from = a.data() + v * g.cells;
                std::copy(from, from + g.cells, flat.data() + v * total + mesh().offset(b));
            }
        }
    }
    void load(const py::sequence& U) { pack(U, "U", state_); }

    py::list unpack(const std::vector<double>& flat) const {
        py::list out;
        const std::size_t total = kernel_->cells();
        for (std::size_t b = 0; b < mesh().blocks().size(); ++b) {
            const e3::BlockGeometry& g = mesh().blocks()[b];
            Array a = make_array({vars(), g.n[0], g.n[1], g.n[2]});
            for (std::size_t v = 0; v < vars(); ++v) {
                const double* from = flat.data() + v * total + mesh().offset(b);
                std::copy(from, from + g.cells, a.mutable_data() + v * g.cells);
            }
            out.append(a);
        }
        return out;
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
                      const std::string&, const py::object&>(),
             py::arg("mesh"), py::kw_only(), py::arg("gamma"), py::arg("R"), py::arg("viscous"),
             py::arg("limiter") = "minmod", py::arg("shock_band_flux") = "hllc",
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
