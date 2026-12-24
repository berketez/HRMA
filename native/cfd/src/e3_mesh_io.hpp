// e3_mesh_io.hpp — 3B bağlayıcıların ORTAK Python arayüzü: ağ okuma, dizi
// denetimi, sürücü seçenekleri (`e3` ve `ns3` alt modülleri).
//
// TEK KAYNAK: bind_euler3d.cpp ile bind_ns3d.cpp bu işlevleri buradan alır; aynı
// işlevin ikinci tanımı yoktur (bekçi: tests/cfd_native/test_c3_onarim.py). Ağ
// sözlüğü SOZLESME_3B.md `hrma-mesh3d/1`'dir; şemaya, yama türlerine ve
// parametre adlarına eklenen her şey yalnız burada yazılır.
//
// KAYMAZ DUVAR: iki çekirdek 'noslip_*' yamayı farklı yorumlar (Euler: adlı ret
// ya da açık seçimle kaygan; viskoz: WallSpec). Fark `patch_from`a verilen
// `on_noslip` işlevindedir; ortak kısım yamayı taşınımda kütle geçirmez sayar.
//
// Diziler float64 ve C-bitişik olmalı; dönüştürülmez, adlı hatayla reddedilir.
#pragma once

#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>
#include <pybind11/stl.h>

#include <algorithm>
#include <array>
#include <atomic>
#include <cmath>
#include <cstddef>
#include <initializer_list>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include "e3_metrics.hpp"
#include "e3_residual.hpp"
#include "e3_solver.hpp"
#include "fpe.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::e3::io {

namespace py = pybind11;
using Array = py::array_t<double, py::array::c_style>;

inline std::string shape_text(const py::array& a) {
    std::string s = "(";
    for (py::ssize_t k = 0; k < a.ndim(); ++k) {
        s += (k ? ", " : "") + std::to_string(a.shape(k));
    }
    return s + ")";
}

// float64 + C-bitişik + istenen şekil; değilse adlı ret (dönüştürme yok).
// `who`: hata iletisinin öneki ("HRMA 3B Euler" / "HRMA 3B viskoz").
inline Array checked(const char* who, const py::handle& h, const std::vector<std::size_t>& want,
                     const std::string& what) {
    if (!py::isinstance<Array>(h)) {
        throw py::type_error(std::string(who) + ": " + what + " C-bitişik float64 dizi olmalı");
    }
    const Array a = py::reinterpret_borrow<Array>(h);
    bool ok = static_cast<std::size_t>(a.ndim()) == want.size();
    std::string text = "(";
    for (std::size_t k = 0; k < want.size(); ++k) {
        ok = ok && static_cast<std::size_t>(a.shape(static_cast<py::ssize_t>(k))) == want[k];
        text += (k ? ", " : "") + std::to_string(want[k]);
    }
    if (!ok) {
        throw py::value_error(std::string(who) + ": " + what + " şekli " + shape_text(a) +
                              ", beklenen " + text + ")");
    }
    return a;
}

inline Array make_array(const std::vector<std::size_t>& shape) {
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
inline void reject_unknown(const py::dict& d, const std::string& what) {
    if (!d.empty()) {
        throw py::value_error(what + ": bilinmeyen anahtar " +
                              py::repr(py::list(d.attr("keys")())).cast<std::string>());
    }
}

inline py::object item(const py::dict& d, const char* key, const std::string& who) {
    if (!d.contains(key)) {
        throw MeshError("sema", who + ": '" + key + "' alanı yok");
    }
    return d[key];
}

inline int face_from(const std::string& s, const std::string& who) {
    for (int f = 0; f < 6; ++f) {
        if (s == face_name(f)) {
            return f;
        }
    }
    throw MeshError("sema", who + ": yüz adı '" + s + "' tanınmıyor (i- i+ j- j+ k- k+)");
}

inline std::size_t index_from(const py::handle& h, const std::string& who) {
    const long v = h.cast<long>();
    if (v < 0) {
        throw MeshError("topoloji/aralik", who + ": dizinler negatif olamaz");
    }
    return static_cast<std::size_t>(v);
}

inline FaceRange range_from(const py::dict& d, const std::string& who) {
    FaceRange r;
    r.block = index_from(item(d, "block", who), who);
    r.face = face_from(item(d, "face", who).cast<std::string>(), who);
    const auto span = item(d, "range", who).cast<std::vector<std::vector<long>>>();
    if (span.size() != 2 || span[0].size() != 2 || span[1].size() != 2) {
        throw MeshError("sema", who + ": 'range' [[lo, hi], [lo, hi]] olmalı");
    }
    for (std::size_t q = 0; q < 2; ++q) {
        for (std::size_t s = 0; s < 2; ++s) {
            r.range[q][s] = index_from(py::int_(span[q][s]), who);
        }
    }
    return r;
}

// Yama; kaymaz duvarda `on_noslip(yama, tür, params, sıra)` çağrılır (başlık notu):
// tanıdığı parametreleri `params`tan alır, kalan anahtar bilinmeyen sayılır.
template <class OnNoslip>
Patch patch_from(const py::dict& d, std::size_t q, OnNoslip&& on_noslip) {
    Patch p;
    const std::string who = "yama " + std::to_string(q);
    p.name = item(d, "name", who).cast<std::string>();
    p.at = range_from(d, who + " ('" + p.name + "')");
    const std::string kind = item(d, "kind", who).cast<std::string>();
    py::dict given = d.contains("params") && !d["params"].is_none()
                         ? py::dict(d["params"].attr("copy")())
                         : py::dict();
    const auto need = [&](const char* key) {
        if (!given.contains(key)) {
            throw MeshError("yama/parametre", "yama '" + p.name + "' (" + kind + "): '" + key +
                                                      "' eksik");
        }
    };
    if (kind == "inlet_total") {
        p.kind = PatchKind::kInletTotal;
        need("p0");
        need("T0");
        take(given, "p0", p.params.p0);
        take(given, "T0", p.params.T0);
    } else if (kind == "outlet_pressure") {
        p.kind = PatchKind::kOutletPressure;
        need("p");
        take(given, "p", p.params.p);
        p.params.has_T = given.contains("T");
        take(given, "T", p.params.T);
    } else if (kind == "farfield") {
        p.kind = PatchKind::kFarField;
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
        p.kind = PatchKind::kSlipWall;
    } else if (kind == "symmetry") {
        p.kind = PatchKind::kSymmetry;
    } else if (kind == "external") {
        p.kind = PatchKind::kExternal;
    } else if (kind == "noslip_adiabatic" || kind == "noslip_isothermal") {
        p.kind = PatchKind::kSlipWall;
        on_noslip(p, kind, given, q);
    } else {
        throw MeshError("yama/tur", "yama '" + p.name + "': tür '" + kind + "' tanınmıyor");
    }
    reject_unknown(given, "yama '" + p.name + "' params");
    return p;
}

template <class OnNoslip>
Mesh mesh_from(const py::dict& d, OnNoslip&& on_noslip) {
    const std::string schema = item(d, "schema", "ağ").cast<std::string>();
    if (schema != "hrma-mesh3d/1") {
        throw MeshError("sema", "schema 'hrma-mesh3d/1' olmalı; gelen '" + schema + "'");
    }
    if (item(d, "length_unit", "ağ").cast<std::string>() != "m") {
        throw MeshError("sema", "length_unit 'm' olmalı");
    }
    std::vector<BlockGeometry> blocks;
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
            throw MeshError("blok/boyut", name + ": düğümler (ni+1, nj+1, nk+1, 3) olmalı; "
                                                     "gelen " + shape_text(x));
        }
        blocks.emplace_back(name,
                            Index3{static_cast<std::size_t>(x.shape(0) - 1),
                                       static_cast<std::size_t>(x.shape(1) - 1),
                                       static_cast<std::size_t>(x.shape(2) - 1)},
                            x.data());
    }
    std::vector<Interface> faces;
    for (const py::handle h : item(d, "interfaces", "ağ")) {
        const py::dict f = py::reinterpret_borrow<py::dict>(h);
        const std::string who = "arayüz " + std::to_string(faces.size());
        Interface q;
        q.a = range_from(item(f, "a", who).cast<py::dict>(), who + ".a");
        q.b = range_from(item(f, "b", who).cast<py::dict>(), who + ".b");
        q.transform = item(f, "transform", who).cast<std::array<int, 3>>();
        q.rotation_deg = f.contains("rotation_deg") ? f["rotation_deg"].cast<double>() : 0.0;
        faces.push_back(q);
    }
    std::vector<Patch> patches;
    for (const py::handle h : item(d, "patches", "ağ")) {
        patches.push_back(
            patch_from(py::reinterpret_borrow<py::dict>(h), patches.size(), on_noslip));
    }
    return Mesh(std::move(blocks), std::move(faces), std::move(patches));
}

inline Limiter limiter_from(const std::string& s) {
    if (s == "minmod") return Limiter::kMinmod;
    if (s == "none") return Limiter::kNone;
    if (s == "first_order") return Limiter::kFirstOrder;
    if (s == "van_albada") return Limiter::kVanAlbada;
    throw py::value_error(
        "limiter 'minmod', 'van_albada', 'none' ya da 'first_order' olmalı; gelen '" + s + "'");
}

struct SteadyOptions {
    implicit::NewtonOptions newton;
    FreezeOptions freeze;
    double linear_stall = 0.0;  // 0: kapalı (e3_solver.hpp, sahte zaman ⟷ doğrusal çözüm)
};
inline SteadyOptions newton_options(const py::dict& given) {
    SteadyOptions all;
    implicit::NewtonOptions& o = all.newton;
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
    take(d, "freeze_limiter_below", all.freeze.below);
    take(d, "freeze_rounds", all.freeze.rounds);
    take(d, "linear_stall", all.linear_stall);
    if (!std::isfinite(all.linear_stall) || all.linear_stall < 0.0) {
        throw py::value_error("linear_stall ≥ 0 olmalı");
    }
    if (!std::isfinite(all.freeze.below) || all.freeze.below < 0.0 || all.freeze.rounds < 1) {
        throw py::value_error("freeze_limiter_below ≥ 0 ve freeze_rounds ≥ 1 olmalı");
    }
    reject_unknown(d, "options");
    return all;
}

inline solver::RunControl make_control(const py::object& progress, double interval_s, double budget_s) {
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

// Çekirdeğin sayısal seçenekleri (iki sınıfın ortak kurucu argümanları).
inline Config3 config_from(double gamma, double R, const std::string& limiter,
                           const std::string& band, const std::string& sensor,
                           int boundary_order, double limiter_epsilon) {
    Config3 c;
    c.gas = {gamma, R};
    c.limiter = limiter_from(limiter);
    if (band != "hllc" && band != "hll") {
        throw py::value_error("shock_band_flux 'hllc' (kapalı) ya da 'hll' olmalı; gelen '" + band +
                              "'");
    }
    c.shock_band_hll = band == "hll";
    if (sensor != "jst" && sensor != "continuous" && sensor != "off") {
        throw py::value_error("shock_sensor 'jst', 'continuous' ya da 'off' olmalı; gelen '" +
                              sensor + "'");
    }
    c.shock_sensor = sensor == "jst" ? ShockSensor::kJst
                     : sensor == "off" ? ShockSensor::kOff
                                       : ShockSensor::kContinuous;
    if (c.shock_sensor == ShockSensor::kOff && c.shock_band_hll) {
        throw py::value_error("shock_band_flux='hll' şok sensörü ister ('off' ile verilemez)");
    }
    c.boundary_order = boundary_order;
    c.limiter_epsilon = limiter_epsilon;
    return c;
}

// Başvuru ölçekleri. Öncelik: verilen sözlük; değilse ilk giriş (durma hâli);
// değilse ilk uzak alan; hiçbiri yoksa boş (kararlı çözüm adlı ret verir).
inline Reference reference_from(const Mesh& mesh, const Gas& gas, const py::object& given) {
    Reference out;
    out.length = mesh.extent();
    if (!given.is_none()) {
        py::dict d(given.attr("copy")());
        take(d, "rho", out.rho);
        take(d, "a", out.a);
        take(d, "length", out.length);
        reject_unknown(d, "reference");
        out.validate();
        return out;
    }
    for (const PatchKind kind : {PatchKind::kInletTotal, PatchKind::kFarField}) {
        for (const Patch& p : mesh.patches()) {
            if (p.kind != kind) {
                continue;
            }
            const bool inlet = kind == PatchKind::kInletTotal;
            const double T = inlet ? p.params.T0 : p.params.T;
            out.rho = (inlet ? p.params.p0 : p.params.p) / (gas.R * T);
            out.a = std::sqrt(gas.gamma * gas.R * T);
            return out;
        }
    }
    return out;
}

// Blok başına (vars, ni, nj, nk) dizileri ⟷ düz SoA [vars][N].
inline void pack(const char* who, const Mesh& mesh, std::size_t vars, const py::sequence& U,
                 const char* what, std::vector<double>& flat) {
    const std::size_t total = mesh.cells();
    if (static_cast<std::size_t>(py::len(U)) != mesh.blocks().size()) {
        throw py::value_error(std::string(who) + ": " + what + " blok başına bir dizi olmalı");
    }
    for (std::size_t b = 0; b < mesh.blocks().size(); ++b) {
        const BlockGeometry& g = mesh.blocks()[b];
        const py::object one = U[b];
        const Array a = checked(who, one, {vars, g.n[0], g.n[1], g.n[2]},
                                std::string(what) + "[" + std::to_string(b) + "]");
        for (std::size_t v = 0; v < vars; ++v) {
            const double* from = a.data() + v * g.cells;
            std::copy(from, from + g.cells, flat.data() + v * total + mesh.offset(b));
        }
    }
}
inline py::list unpack(const Mesh& mesh, std::size_t vars, const std::vector<double>& flat) {
    py::list out;
    const std::size_t total = mesh.cells();
    for (std::size_t b = 0; b < mesh.blocks().size(); ++b) {
        const BlockGeometry& g = mesh.blocks()[b];
        Array a = make_array({vars, g.n[0], g.n[1], g.n[2]});
        for (std::size_t v = 0; v < vars; ++v) {
            const double* from = flat.data() + v * total + mesh.offset(b);
            std::copy(from, from + g.cells, a.mutable_data() + v * g.cells);
        }
        out.append(a);
    }
    return out;
}

// Kütle geçirmez yamada yüz basıncı p* (son kalıntı çağrısı), (n1, n2).
// F = p* n̂ |S| → p* = F·n̂ / |S|; sıfır alanlı yüzde tanımsız (NaN).
inline Array wall_pressure(const Residual3& kernel, std::size_t patch, const char* refusal) {
    const Mesh& mesh = kernel.mesh();
    if (patch >= mesh.patches().size() || !mesh.patches()[patch].closed()) {
        throw py::value_error(refusal);
    }
    const FaceRange& r = mesh.patches()[patch].at;
    const PatchCells& c = mesh.patch_cells()[patch];
    const FaceSet& f = mesh.blocks()[r.block].face[c.dir];
    const std::vector<double>& plane = kernel.plane_flux(r.block, r.face);
    const std::size_t width = plane.size() / kVars;
    Array out = make_array({r.length(0), r.length(1)});
    double* o = out.mutable_data();
    for (std::size_t m = 0; m < c.face.size(); ++m) {
        const std::size_t e = c.face[m];
        const std::size_t s = c.slot[m];
        o[m] = f.area[e] > 0.0 ? (plane[width + s] * f.nx[e] + plane[2 * width + s] * f.ny[e] +
                                  plane[3 * width + s] * f.nz[e]) /
                                     f.area[e]
                               : std::nan("");
    }
    return out;
}

}  // namespace hrma::native::e3::io
