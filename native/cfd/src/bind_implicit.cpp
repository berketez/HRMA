// bind_implicit.cpp — örtük zaman ilerletme çekirdeklerinin Python bağlaması.
//
// Alt modül: hrma_cfd_native.implicit. Diziler float64 ve C-bitişik olmak
// ZORUNDADIR (noconvert: float32 ya da bitişik olmayan dizi TypeError; sessiz
// kopya/dönüşüm yok). Biçim uyuşmazlığı ValueError'dır.
//
// Ürüne BAĞLI DEĞİLDİR (SOZLESME.md): hrma/ bu modülü içe aktarmaz.

#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>
#include <pybind11/stl.h>

#include <cstddef>
#include <cstdint>
#include <cstring>
#include <optional>
#include <string>
#include <utility>
#include <vector>

#include "block_tridiag.hpp"
#include "fpe.hpp"
#include "jacobians.hpp"
#include "krylov.hpp"
#include "line_implicit.hpp"
#include "registry.hpp"
#include "span_checked.hpp"
#include "steady_control.hpp"

HRMA_FENV_ACCESS_FILE

namespace py = pybind11;

namespace {

using namespace hrma::native::implicit;
using hrma::native::span_checked;
using Array = py::array_t<double, py::array::c_style>;
using Shape = std::vector<py::ssize_t>;

std::string shape_text(const Shape& s) {
    std::string t = "(";
    for (std::size_t k = 0; k < s.size(); ++k) {
        t += (k ? ", " : "") + std::to_string(s[k]);
    }
    return t + ")";
}

void require_shape(const Array& a, const Shape& want, const char* name) {
    const Shape got(a.shape(), a.shape() + a.ndim());
    if (got != want) {
        throw py::value_error(std::string(name) + ": beklenen biçim " + shape_text(want) +
                              ", gelen " + shape_text(got));
    }
}

void require_finite(const Array& a, const char* name) {
    const double* p = a.data();
    for (py::ssize_t k = 0; k < a.size(); ++k) {
        if (!std::isfinite(p[k])) {
            throw py::value_error(std::string(name) +
                                  " sonlu olmayan değer içeriyor (NaN/Inf); sessizce geçilmez");
        }
    }
}

void require_gamma(double g) {
    if (!std::isfinite(g) || g <= 1.0 || g >= 2.0) {
        throw py::value_error("gamma (1, 2) aralığında olmalı (kalorik mükemmel gaz)");
    }
}

cspan view(const Array& a) { return cspan(a.data(), static_cast<std::size_t>(a.size())); }

py::ssize_t ss(std::size_t n) { return static_cast<py::ssize_t>(n); }

// --- blok üç köşegen -------------------------------------------------------

template <int M>
void tridiag_kernel(std::size_t batch, std::size_t n, const double* lo, const double* di,
                    const double* up, const double* b, double* x) {
    HRMA_FPE_SCOPE(guard, "block_tridiag.solve");
    constexpr std::size_t MM = static_cast<std::size_t>(M) * static_cast<std::size_t>(M);
    constexpr std::size_t Ms = static_cast<std::size_t>(M);
    std::vector<double> lower(n * MM), upper(n * MM), lu(n * MM), cp(n * MM);
    std::vector<std::int32_t> piv(n * Ms);
    std::memcpy(x, b, batch * n * Ms * sizeof(double));
    for (std::size_t s = 0; s < batch; ++s) {
        // Kâhin dizinlemesi (kenar k ↔ satır k+1 / k) → satıra ait dizinleme.
        for (std::size_t e = 0; e < (n - 1) * MM; ++e) {
            lower[MM + e] = lo[s * (n - 1) * MM + e];
            upper[e] = up[s * (n - 1) * MM + e];
        }
        factor_line<M>(n, 1, lower.data(), di + s * n * MM, upper.data(), lu.data(), piv.data(),
                       cp.data(), static_cast<std::ptrdiff_t>(s));
        solve_line<M>(n, 1, lower.data(), lu.data(), piv.data(), cp.data(), x + s * n * Ms);
    }
    guard.finish();
}

Array solve_block_tridiag(const Array& lower, const Array& diag, const Array& upper,
                          const Array& rhs) {
    if (diag.ndim() != 4) {
        throw py::value_error("diag 4 boyutlu olmalı: (satır, N, m, m)");
    }
    const py::ssize_t B = diag.shape(0);
    const py::ssize_t N = diag.shape(1);
    const py::ssize_t m = diag.shape(2);
    if (N < 1) {
        throw py::value_error("en az bir blok satır gerekli (N >= 1)");
    }
    require_shape(diag, {B, N, m, m}, "diag");
    require_shape(lower, {B, N - 1, m, m}, "lower");
    require_shape(upper, {B, N - 1, m, m}, "upper");
    require_shape(rhs, {B, N, m}, "rhs");
    require_finite(diag, "diag");
    require_finite(lower, "lower");
    require_finite(upper, "upper");
    require_finite(rhs, "rhs");
    Array x(Shape{B, N, m});
    const auto b = static_cast<std::size_t>(B);
    const auto n = static_cast<std::size_t>(N);
    if (m == 4) {
        tridiag_kernel<4>(b, n, lower.data(), diag.data(), upper.data(), rhs.data(),
                          x.mutable_data());
    } else if (m == 1) {
        tridiag_kernel<1>(b, n, lower.data(), diag.data(), upper.data(), rhs.data(),
                          x.mutable_data());
    } else {
        throw py::value_error("blok boyutu yalnız 4 (ortalama akış) ya da 1 (SA skaleri) olabilir");
    }
    return x;
}

// --- jakobiyenler ----------------------------------------------------------

Prim prim_at(const Array& w, py::ssize_t k) {
    const double* p = w.data() + 4 * k;
    return Prim{p[0], p[1], p[2], p[3]};
}

void check_prims(const Array& w, const char* name) {
    require_finite(w, name);
    for (py::ssize_t k = 0; k < w.shape(0); ++k) {
        const Prim q = prim_at(w, k);
        if (q.rho <= 0.0 || q.p <= 0.0) {
            throw py::value_error(std::string(name) + ": ρ ve p pozitif olmalı (hücre " +
                                  std::to_string(k) + ")");
        }
    }
}

FluxSplit parse_split(const std::string& s) {
    if (s == "spectral") {
        return FluxSplit::kSpectral;
    }
    if (s == "characteristic") {
        return FluxSplit::kCharacteristic;
    }
    throw py::value_error("split 'spectral' ya da 'characteristic' olmalı; gelen: " + s);
}

void jacobian_kernel(const Array& w, const Array& n, double g, const std::string& kind,
                     double delta, double* out) {
    HRMA_FPE_SCOPE(guard, "jacobians.jacobian");
    for (py::ssize_t k = 0; k < w.shape(0); ++k) {
        const Prim q = prim_at(w, k);
        const double nz = n.data()[2 * k];
        const double nr = n.data()[2 * k + 1];
        const double a = sound_speed(q, g);
        const double vn = q.uz * nz + q.ur * nr;
        double* o = out + 16 * k;
        if (kind == "convective") {
            convective_jacobian(q, nz, nr, g, o);
        } else if (kind == "characteristic") {
            jacobian_function(q, nz, nr, g, vn - a, vn, vn + a, o);
        } else {
            abs_jacobian(q, nz, nr, g, delta, o);
        }
    }
    guard.finish();
}

Array flux_jacobian(const Array& w, const Array& n_hat, double gamma, const std::string& kind,
                    double delta_rel) {
    require_gamma(gamma);
    if (w.ndim() != 2) {
        throw py::value_error("w biçimi (n, 4) olmalı");
    }
    const py::ssize_t n = w.shape(0);
    require_shape(w, {n, 4}, "w");
    require_shape(n_hat, {n, 2}, "n_hat");
    check_prims(w, "w");
    require_finite(n_hat, "n_hat");
    if (kind != "convective" && kind != "characteristic" && kind != "absolute") {
        throw py::value_error("kind 'convective', 'characteristic' ya da 'absolute' olmalı");
    }
    Array out(Shape{n, 4, 4});
    jacobian_kernel(w, n_hat, gamma, kind, delta_rel, out.mutable_data());
    return out;
}

void split_kernel(const Array& lo, const Array& hi, const Array& n, const Array& area, double g,
                  FluxSplit split, double delta, double* ap, double* am) {
    HRMA_FPE_SCOPE(guard, "jacobians.face_split");
    for (py::ssize_t k = 0; k < lo.shape(0); ++k) {
        face_split(prim_at(lo, k), prim_at(hi, k), n.data()[2 * k], n.data()[2 * k + 1],
                   area.data()[k], g, split, delta, ap + 16 * k, am + 16 * k);
    }
    guard.finish();
}

py::tuple flux_split(const Array& lo, const Array& hi, const Array& n_hat, const Array& area,
                     double gamma, const std::string& split, double delta_rel) {
    require_gamma(gamma);
    if (lo.ndim() != 2) {
        throw py::value_error("w_lo biçimi (n, 4) olmalı");
    }
    const py::ssize_t n = lo.shape(0);
    require_shape(lo, {n, 4}, "w_lo");
    require_shape(hi, {n, 4}, "w_hi");
    require_shape(n_hat, {n, 2}, "n_hat");
    require_shape(area, {n}, "area");
    check_prims(lo, "w_lo");
    check_prims(hi, "w_hi");
    require_finite(n_hat, "n_hat");
    require_finite(area, "area");
    Array ap(Shape{n, 4, 4});
    Array am(Shape{n, 4, 4});
    split_kernel(lo, hi, n_hat, area, gamma, parse_split(split), delta_rel, ap.mutable_data(),
                 am.mutable_data());
    return py::make_tuple(ap, am);
}

void wall_kernel(const Array& w, const Array& n, double g, double* p, double* grad) {
    HRMA_FPE_SCOPE(guard, "jacobians.wall_pressure");
    for (py::ssize_t k = 0; k < w.shape(0); ++k) {
        wall_pressure_gradient(prim_at(w, k), n.data()[2 * k], n.data()[2 * k + 1], g, p + k,
                               grad + 4 * k);
    }
    guard.finish();
}

py::tuple wall_pressure_jacobian(const Array& w, const Array& n_hat, double gamma) {
    require_gamma(gamma);
    if (w.ndim() != 2) {
        throw py::value_error("w biçimi (n, 4) olmalı");
    }
    const py::ssize_t n = w.shape(0);
    require_shape(w, {n, 4}, "w");
    require_shape(n_hat, {n, 2}, "n_hat");
    check_prims(w, "w");
    require_finite(n_hat, "n_hat");
    Array p(Shape{n});
    Array grad(Shape{n, 4});
    wall_kernel(w, n_hat, gamma, p.mutable_data(), grad.mutable_data());
    return py::make_tuple(p, grad);
}

void inlet_kernel(const Array& w, double g, double R, double P0, double T0, double* ghost,
                  double* G) {
    HRMA_FPE_SCOPE(guard, "jacobians.inlet_ghost");
    for (py::ssize_t k = 0; k < w.shape(0); ++k) {
        Prim q{};
        inlet_ghost(prim_at(w, k), g, R, P0, T0, &q, G + 16 * k);
        ghost[4 * k] = q.rho;
        ghost[4 * k + 1] = q.uz;
        ghost[4 * k + 2] = q.ur;
        ghost[4 * k + 3] = q.p;
    }
    guard.finish();
}

BoundarySpec make_bc(double R, double P0, double T0, std::optional<double> pb) {
    for (double v : {R, P0, T0}) {
        if (!std::isfinite(v) || v <= 0.0) {
            throw py::value_error("R, P0 ve T0 pozitif ve sonlu olmalı");
        }
    }
    BoundarySpec bc;
    bc.R = R;
    bc.P0 = P0;
    bc.T0 = T0;
    if (pb.has_value()) {
        if (!std::isfinite(*pb) || *pb <= 0.0) {
            throw py::value_error("Pb pozitif ve sonlu olmalı (verilmediyse None)");
        }
        bc.has_pb = true;
        bc.pb = *pb;
    }
    return bc;
}

py::tuple inlet_ghost_jacobian(const Array& w, double gamma, double R, double P0, double T0) {
    require_gamma(gamma);
    make_bc(R, P0, T0, std::nullopt);
    if (w.ndim() != 2) {
        throw py::value_error("w biçimi (n, 4) olmalı");
    }
    const py::ssize_t n = w.shape(0);
    require_shape(w, {n, 4}, "w");
    check_prims(w, "w");
    Array ghost(Shape{n, 4});
    Array G(Shape{n, 4, 4});
    inlet_kernel(w, gamma, R, P0, T0, ghost.mutable_data(), G.mutable_data());
    return py::make_tuple(ghost, G);
}

// --- ızgara + durum girdileri ----------------------------------------------

struct Inputs {
    GridMetrics m;
    std::vector<Prim> w;
};

GridMetrics make_grid(const Array& volume, const Array& area_planar, const Array& face_i,
                      const Array& face_j) {
    if (volume.ndim() != 2 || volume.shape(0) < 2 || volume.shape(1) < 2) {
        throw py::value_error("volume biçimi (ni, nj) olmalı; ni, nj >= 2");
    }
    const py::ssize_t ni = volume.shape(0);
    const py::ssize_t nj = volume.shape(1);
    require_shape(area_planar, {ni, nj}, "area_planar");
    require_shape(face_i, {ni + 1, nj, 2}, "face_i");
    require_shape(face_j, {ni, nj + 1, 2}, "face_j");
    require_finite(volume, "volume");
    require_finite(area_planar, "area_planar");
    require_finite(face_i, "face_i");
    require_finite(face_j, "face_j");
    for (py::ssize_t k = 0; k < volume.size(); ++k) {
        if (volume.data()[k] <= 0.0) {
            throw py::value_error("volume pozitif olmalı (hücre " + std::to_string(k) + ")");
        }
    }
    GridMetrics m;
    m.ni = static_cast<std::size_t>(ni);
    m.nj = static_cast<std::size_t>(nj);
    m.volume = view(volume);
    m.area_planar = view(area_planar);
    m.face_i = view(face_i);
    m.face_j = view(face_j);
    return m;
}

void require_state(const Array& U, const GridMetrics& m, double g) {
    require_shape(U, {4, ss(m.ni), ss(m.nj)}, "U");
    const std::ptrdiff_t bad = first_nonphysical_cell(view(U), m.cells(), g);
    if (bad >= 0) {
        const auto b = static_cast<std::size_t>(bad);
        throw py::value_error("U fiziksel değil (ρ <= 0, p <= 0 ya da sonlu değil): hücre (" +
                              std::to_string(b / m.nj) + ", " + std::to_string(b % m.nj) + ")");
    }
}

void dt_kernel(const Array& U, const GridMetrics& m, double g, double cfl, TimeStepFaces f,
               double* out) {
    HRMA_FPE_SCOPE(guard, "line_implicit.local_time_step");
    std::vector<Prim> w(m.cells());
    load_primitives(view(U), m.cells(), g, w);
    const FaceGeometry geo(m);
    local_time_step(w, m, geo, g, cfl, f, span(out, m.cells()));
    guard.finish();
}

Array local_dt(const Array& U, const Array& volume, const Array& area_planar, const Array& face_i,
               const Array& face_j, double gamma, double cfl, const std::string& faces) {
    require_gamma(gamma);
    const GridMetrics m = make_grid(volume, area_planar, face_i, face_j);
    require_state(U, m, gamma);
    if (!std::isfinite(cfl) || cfl <= 0.0) {
        throw py::value_error("cfl pozitif ve sonlu olmalı");
    }
    if (faces != "all" && faces != "axial") {
        throw py::value_error("faces 'all' ya da 'axial' olmalı");
    }
    Array out(Shape{ss(m.ni), ss(m.nj)});
    dt_kernel(U, m, gamma, cfl,
              faces == "all" ? TimeStepFaces::kAll : TimeStepFaces::kAxialOnly,
              out.mutable_data());
    return out;
}

// Viskoz sol taraf sözlüğü: dizilerin ömrü `keep` ile çağrı boyunca sürer.
struct ViscousHolder {
    std::vector<Array> keep;
    ViscousLineData data;
    bool active = false;
};

double positive_item(const py::dict& d, const char* key) {
    if (!d.contains(key)) {
        throw py::value_error(std::string("viscous['") + key + "'] eksik");
    }
    const double v = d[key].cast<double>();
    if (!std::isfinite(v) || v <= 0.0) {
        throw py::value_error(std::string("viscous['") + key + "'] pozitif ve sonlu olmalı");
    }
    return v;
}

ViscousHolder make_viscous(const py::object& o, const GridMetrics& m) {
    ViscousHolder h;
    if (o.is_none()) {
        return h;
    }
    const py::dict d = o.cast<py::dict>();
    const py::ssize_t ni = ss(m.ni);
    const py::ssize_t nj = ss(m.nj);
    h.keep.reserve(6);
    auto take = [&](const char* key, const Shape& want, bool required, bool strict) -> cspan {
        if (!d.contains(key) || d[key].is_none()) {
            if (required) {
                throw py::value_error(std::string("viscous['") + key + "'] eksik");
            }
            return cspan();
        }
        if (!py::isinstance<Array>(d[key])) {
            throw py::type_error(std::string("viscous['") + key +
                                 "'] float64 C-bitişik dizi olmalı");
        }
        h.keep.push_back(d[key].cast<Array>());
        const Array& a = h.keep.back();
        require_shape(a, want, key);
        require_finite(a, key);
        for (py::ssize_t k = 0; k < a.size(); ++k) {
            if (a.data()[k] < 0.0 || (strict && a.data()[k] == 0.0)) {
                throw py::value_error(std::string("viscous['") + key + "'] " +
                                      (strict ? "pozitif" : "negatif olmayan") + " olmalı");
            }
        }
        return view(a);
    };
    h.data.mu = take("mu", {ni, nj}, true, true);
    h.data.mu_t = take("mu_t", {ni, nj}, false, false);
    h.data.mu_wall = take("mu_wall", {ni}, true, true);
    h.data.d_j = take("d_j", {ni, nj - 1}, true, true);
    h.data.d_wall = take("d_wall", {ni}, true, true);
    h.data.d_i = take("d_i", {ni - 1, nj}, false, true);
    h.data.cp = positive_item(d, "cp");
    h.data.prandtl = positive_item(d, "prandtl");
    h.data.prandtl_t = positive_item(d, "prandtl_turbulent");
    h.data.R = positive_item(d, "R");
    if (!d.contains("wall_thermal")) {
        throw py::value_error("viscous['wall_thermal'] eksik");
    }
    const std::string wt = d["wall_thermal"].cast<std::string>();
    if (wt != "adiabatic" && wt != "isothermal") {
        throw py::value_error("wall_thermal 'adiabatic' ya da 'isothermal' olmalı");
    }
    h.data.adiabatic_wall = wt == "adiabatic";
    h.active = true;
    return h;
}

void copy_blocks(const std::vector<double>& v, Array& out) {
    if (!v.empty()) {
        std::memcpy(out.mutable_data(), v.data(), v.size() * sizeof(double));
    }
}

void line_j_kernel(const Array& U, const Array& dudt, const GridMetrics& m, double g,
                   const Array& dt, const ViscousLineData* visc, StencilBlocks& b, double* out) {
    HRMA_FPE_SCOPE(guard, "line_implicit.line_j");
    const std::size_t n = m.cells();
    std::vector<Prim> w(n);
    load_primitives(view(U), n, g, w);
    const FaceGeometry geo(m);
    assemble_line_j(w, m, geo, g, view(dt), visc, b);
    LineRelaxation relax(m.ni, m.nj);
    const std::vector<double> zero(n, 0.0);
    relax.factor(b, cspan(zero.data(), n), false);
    std::vector<double> x(4 * n);
    const cspan r = view(dudt);
    for (std::size_t c = 0; c < n; ++c) {
        for (std::size_t q = 0; q < 4; ++q) {
            x[4 * c + q] = m.volume[c] * r[q * n + c];
        }
    }
    relax.solve_j_only(b, span(x.data(), x.size()));
    for (std::size_t c = 0; c < n; ++c) {
        for (std::size_t q = 0; q < 4; ++q) {
            out[q * n + c] = x[4 * c + q];
        }
    }
    guard.finish();
}

py::object line_implicit_j(const Array& U, const Array& dudt, const Array& volume,
                           const Array& area_planar, const Array& face_i, const Array& face_j,
                           double gamma, const Array& dt, const py::object& viscous,
                           bool return_blocks) {
    require_gamma(gamma);
    const GridMetrics m = make_grid(volume, area_planar, face_i, face_j);
    require_state(U, m, gamma);
    const py::ssize_t ni = ss(m.ni);
    const py::ssize_t nj = ss(m.nj);
    require_shape(dudt, {4, ni, nj}, "dudt");
    require_shape(dt, {ni, nj}, "dt");
    require_finite(dudt, "dudt");
    require_finite(dt, "dt");
    for (py::ssize_t k = 0; k < dt.size(); ++k) {
        if (dt.data()[k] <= 0.0) {
            throw py::value_error("dt pozitif olmalı");
        }
    }
    const ViscousHolder v = make_viscous(viscous, m);
    StencilBlocks b(m.cells(), false);
    Array out(Shape{4, ni, nj});
    line_j_kernel(U, dudt, m, gamma, dt, v.active ? &v.data : nullptr, b, out.mutable_data());
    if (!return_blocks) {
        return out;
    }
    Array D(Shape{ni, nj, 4, 4});
    Array S(Shape{ni, nj, 4, 4});
    Array N(Shape{ni, nj, 4, 4});
    copy_blocks(b.D, D);
    copy_blocks(b.S, S);
    copy_blocks(b.N, N);
    return py::make_tuple(out, D, S, N);
}

void two_way_kernel(const Array& U, const GridMetrics& m, double g, const BoundarySpec& bc,
                    const SplitOptions& opt, const ViscousLineData* visc, StencilBlocks& b) {
    HRMA_FPE_SCOPE(guard, "line_implicit.assemble_two_way");
    std::vector<Prim> w(m.cells());
    load_primitives(view(U), m.cells(), g, w);
    const FaceGeometry geo(m);
    assemble_two_way(w, m, geo, g, bc, opt, visc, b);
    guard.finish();
}

py::dict assemble_two_way_blocks(const Array& U, const Array& volume, const Array& area_planar,
                                 const Array& face_i, const Array& face_j, double gamma, double R,
                                 double P0, double T0, std::optional<double> Pb,
                                 const std::string& split, double delta_rel,
                                 const py::object& viscous) {
    require_gamma(gamma);
    const GridMetrics m = make_grid(volume, area_planar, face_i, face_j);
    require_state(U, m, gamma);
    const BoundarySpec bc = make_bc(R, P0, T0, Pb);
    SplitOptions opt;
    opt.split = parse_split(split);
    opt.delta_rel = delta_rel;
    const ViscousHolder v = make_viscous(viscous, m);
    StencilBlocks b(m.cells(), true);
    two_way_kernel(U, m, gamma, bc, opt, v.active ? &v.data : nullptr, b);
    py::dict out;
    const std::pair<const char*, const std::vector<double>*> parts[] = {
        {"D", &b.D}, {"S", &b.S}, {"N", &b.N}, {"W", &b.W}, {"E", &b.E}};
    for (const auto& p : parts) {
        Array a(Shape{ss(m.ni), ss(m.nj), 4, 4});
        copy_blocks(*p.second, a);
        out[p.first] = a;
    }
    return out;
}

void relax_kernel(const StencilBlocks& b, std::size_t ni, std::size_t nj, const Array& vdt,
                  const Array& rhs, int cycles, bool i_lines, double* x) {
    HRMA_FPE_SCOPE(guard, "line_implicit.relax");
    LineRelaxation relax(ni, nj);
    relax.factor(b, view(vdt), i_lines);
    relax.apply(b, view(rhs), span(x, 4 * ni * nj), cycles);
    guard.finish();
}

Array relax_two_way(const py::dict& blocks, const Array& vol_over_dt, const Array& rhs, int cycles,
                    bool i_lines) {
    if (vol_over_dt.ndim() != 2) {
        throw py::value_error("vol_over_dt biçimi (ni, nj) olmalı");
    }
    const py::ssize_t ni = vol_over_dt.shape(0);
    const py::ssize_t nj = vol_over_dt.shape(1);
    require_shape(rhs, {ni, nj, 4}, "rhs");
    require_finite(vol_over_dt, "vol_over_dt");
    require_finite(rhs, "rhs");
    if (cycles < 1) {
        throw py::value_error("cycles >= 1 olmalı");
    }
    StencilBlocks b(static_cast<std::size_t>(ni * nj), true);
    const std::pair<const char*, std::vector<double>*> parts[] = {
        {"D", &b.D}, {"S", &b.S}, {"N", &b.N}, {"W", &b.W}, {"E", &b.E}};
    for (const auto& p : parts) {
        if (!blocks.contains(p.first)) {
            throw py::value_error(std::string("blocks['") + p.first + "'] eksik");
        }
        const Array a = blocks[p.first].cast<Array>();
        require_shape(a, {ni, nj, 4, 4}, p.first);
        require_finite(a, p.first);
        std::memcpy(p.second->data(), a.data(), p.second->size() * sizeof(double));
    }
    Array x(Shape{ni, nj, 4});
    relax_kernel(b, static_cast<std::size_t>(ni), static_cast<std::size_t>(nj), vol_over_dt, rhs,
                 cycles, i_lines, x.mutable_data());
    return x;
}

// --- Krylov ----------------------------------------------------------------

py::array vec_copy(const double* p, std::size_t n) {
    Array a(Shape{ss(n)});
    std::memcpy(a.mutable_data(), p, n * sizeof(double));
    return a;
}

void read_vector(const py::object& o, double* dst, std::size_t n, const char* name) {
    if (!py::isinstance<Array>(o)) {
        throw py::type_error(std::string(name) + " float64 C-bitişik dizi döndürmeli");
    }
    const Array a = o.cast<Array>();
    if (static_cast<std::size_t>(a.size()) != n) {
        throw py::value_error(std::string(name) + ": beklenen eleman sayısı " + std::to_string(n) +
                              ", gelen " + std::to_string(a.size()));
    }
    std::memcpy(dst, a.data(), n * sizeof(double));
}

py::tuple gmres_callback(const py::function& matvec, const Array& b, const py::object& precond,
                         double rtol, int max_iterations) {
    if (b.ndim() != 1 || b.size() < 1) {
        throw py::value_error("b biçimi (n,) olmalı");
    }
    const auto n = static_cast<std::size_t>(b.size());
    GmresWorkspace ws(n, max_iterations);
    auto mv = [&](const double* v, double* out) {
        read_vector(matvec(vec_copy(v, n)), out, n, "matvec");
        return true;
    };
    auto pc = [&](const double* v, double* out) {
        if (precond.is_none()) {
            std::memcpy(out, v, n * sizeof(double));
        } else {
            read_vector(precond(vec_copy(v, n)), out, n, "precond");
        }
    };
    Array x(Shape{ss(n)});
    const GmresResult r = fgmres(ws, mv, pc, b.data(), x.mutable_data(), rtol);
    py::dict info;
    info["iterations"] = r.iterations;
    info["relative_residual"] = r.relative_residual;
    info["status"] = gmres_status_name(r.status);
    return py::make_tuple(x, info);
}

// Python kalıntısı: f(U) → R ya da (R, izlenenler). U her çağrıda YENİ
// kopyadır (geri çağırma saklarsa iç bellek açığa çıkmaz).
class PyResidual {
public:
    PyResidual(py::function fn, std::size_t ni, std::size_t nj, std::size_t nmon)
        : fn_(std::move(fn)), ni_(ni), nj_(nj), nmon_(nmon) {}

    bool operator()(const double* U, double* R, double* mon) {
        const std::size_t n = 4 * ni_ * nj_;
        Array u(Shape{4, ss(ni_), ss(nj_)});
        std::memcpy(u.mutable_data(), U, n * sizeof(double));
        py::object out = fn_(u);
        if (out.is_none()) {
            return false;  // geri çağırma: "bu durum değerlendirilemedi"
        }
        if (nmon_ > 0) {
            const py::tuple t = out.cast<py::tuple>();
            if (t.size() != 2) {
                throw py::value_error("residual (R, izlenenler) döndürmeli");
            }
            read_vector(t[1], mon, nmon_, "izlenenler");
            out = t[0];
        }
        if (!py::isinstance<Array>(out)) {
            throw py::type_error("residual float64 C-bitişik (4, ni, nj) dizi döndürmeli");
        }
        const Array r = out.cast<Array>();
        require_shape(r, {4, ss(ni_), ss(nj_)}, "residual çıktısı");
        std::memcpy(R, r.data(), n * sizeof(double));
        return true;
    }

private:
    py::function fn_;
    std::size_t ni_;
    std::size_t nj_;
    std::size_t nmon_;
};

template <class T>
void take_option(py::dict& d, const char* key, T& target) {
    if (d.contains(key)) {
        target = d[key].cast<T>();
        d.attr("pop")(key);
    }
}

NewtonOptions parse_options(const py::dict& given) {
    NewtonOptions o;
    py::dict d(given.attr("copy")());
    take_option(d, "tol_residual", o.criteria.tol_residual);
    take_option(d, "settle_tol", o.criteria.settle_tol);
    take_option(d, "settle_window", o.criteria.settle_window);
    take_option(d, "max_steps", o.criteria.max_steps);
    take_option(d, "max_residual_calls", o.criteria.max_residual_calls);
    take_option(d, "plateau_min_samples", o.criteria.plateau_min_samples);
    take_option(d, "plateau_rel_tol", o.criteria.plateau_rel_tol);
    take_option(d, "stall_window", o.criteria.stall_window);
    take_option(d, "stall_ratio", o.criteria.stall_ratio);
    take_option(d, "cfl_start", o.cfl.cfl);
    take_option(d, "cfl_max", o.cfl.max);
    take_option(d, "cfl_growth", o.cfl.growth);
    take_option(d, "cfl_cut", o.cfl.cut);
    take_option(d, "cfl_floor", o.cfl.floor);
    take_option(d, "cfl_short_step", o.cfl.short_step);
    take_option(d, "startup_max_steps", o.startup_max_steps);
    take_option(d, "startup_drop", o.startup_drop);
    take_option(d, "startup_slow_steps", o.startup_slow_steps);
    take_option(d, "max_escalations", o.max_escalations);
    take_option(d, "line_search_steps", o.line_search_steps);
    take_option(d, "startup_cycles", o.startup_cycles);
    take_option(d, "precond_cycles", o.precond_cycles);
    take_option(d, "precond_parts", o.precond_parts);
    take_option(d, "gmres_max_iterations", o.gmres_max_iterations);
    take_option(d, "forcing_max", o.forcing_max);
    take_option(d, "forcing_min", o.forcing_min);
    take_option(d, "max_relative_change", o.max_relative_change);
    take_option(d, "residual_growth", o.residual_growth);
    take_option(d, "max_backtracks", o.max_backtracks);
    take_option(d, "delta_rel", o.split.delta_rel);
    if (d.contains("split")) {
        o.split.split = parse_split(d["split"].cast<std::string>());
        d.attr("pop")("split");
    }
    if (d.contains("method")) {
        const auto name = d["method"].cast<std::string>();
        if (name == "newton_krylov") {
            o.method = SteadyMethod::kNewtonKrylov;
        } else if (name == "two_way_line") {
            o.method = SteadyMethod::kTwoWayLine;
        } else {
            throw py::value_error("method 'newton_krylov' ya da 'two_way_line' olmalı; gelen: " +
                                  name);
        }
        d.attr("pop")("method");
    }
    if (!d.empty()) {
        throw py::value_error("bilinmeyen seçenek: " +
                              py::str(d.attr("keys")()).cast<std::string>());
    }
    o.validate();
    return o;
}

py::dict solve_steady(const py::function& residual, const Array& U0, const Array& volume,
                      const Array& area_planar, const Array& face_i, const Array& face_j,
                      double gamma, double R, double P0, double T0, std::optional<double> Pb,
                      double length, std::size_t num_monitors, const py::dict& options,
                      const py::object& viscous) {
    require_gamma(gamma);
    SteadyProblem pb;
    pb.grid = make_grid(volume, area_planar, face_i, face_j);
    pb.gamma = gamma;
    pb.bc = make_bc(R, P0, T0, Pb);
    if (!std::isfinite(length) || length <= 0.0) {
        throw py::value_error("length pozitif ve sonlu olmalı");
    }
    pb.length = length;
    pb.num_monitors = num_monitors;
    const py::ssize_t ni = ss(pb.grid.ni);
    const py::ssize_t nj = ss(pb.grid.nj);
    require_shape(U0, {4, ni, nj}, "U0");
    const ViscousHolder v = make_viscous(viscous, pb.grid);
    pb.visc = v.active ? &v.data : nullptr;
    const NewtonOptions opt = parse_options(options);
    PyResidual fn(residual, pb.grid.ni, pb.grid.nj, num_monitors);
    NewtonKrylovSolver<PyResidual> solver(pb, opt, fn);
    Array U(Shape{4, ni, nj});
    std::memcpy(U.mutable_data(), U0.data(), static_cast<std::size_t>(U0.size()) * sizeof(double));
    const SteadyReport rep = solver.run(U.mutable_data());

    py::list steps;
    for (const StepRecord& s : rep.steps) {
        py::dict e;
        e["step"] = s.step;
        e["phase"] = s.phase == 0 ? "initial" : (s.phase == 1 ? "line_relaxation" : "newton_krylov");
        e["residual"] = s.residual;
        e["residual_total"] = s.residual_total;
        e["cfl"] = s.cfl;
        e["alpha"] = s.alpha;
        e["gmres_iterations"] = s.gmres_iterations;
        e["gmres_relative_residual"] = s.gmres_relative_residual;
        e["residual_calls"] = s.residual_calls;
        e["rejections"] = s.rejections;
        steps.append(e);
    }
    py::dict out;
    out["U"] = U;
    out["converged"] = rep.reason == StopReason::kConverged;
    out["reason"] = stop_reason_name(rep.reason);
    out["residual_calls"] = rep.residual_calls;
    out["rejected_steps"] = rep.rejected_steps;
    out["cfl_escalations"] = rep.escalations;
    out["callback_seconds"] = rep.callback_seconds;
    out["kernel_seconds"] = rep.kernel_seconds;
    out["steps"] = steps;
    out["monitors"] = rep.monitors;
    out["plateau_reason"] = rep.plateau.reason;
    out["bad_cell"] = rep.bad_cell;
    return out;
}

// --- yakınsama denetimi ----------------------------------------------------

py::dict plateau_verdict_py(const std::vector<long>& iters, const std::vector<double>& values,
                            double tol, double rel_tol, std::size_t min_samples, long min_span) {
    const PlateauVerdict v = plateau_verdict(iters, values, tol, rel_tol, min_samples, min_span);
    py::dict d;
    d["detected"] = v.detected;
    d["plateau_residual"] = v.plateau_residual;
    d["relative_spread"] = v.relative_spread;
    d["window_iterations"] = v.window_iterations;
    d["reason"] = v.reason;
    return d;
}

std::string monitor_verdict(const std::vector<double>& residuals,
                            const std::vector<std::vector<double>>& monitors, long residual_calls,
                            const py::dict& options) {
    const NewtonOptions o = parse_options(options);
    SteadyMonitor mon(o.criteria, monitors.size());
    for (const auto& h : monitors) {
        if (h.size() != residuals.size()) {
            throw py::value_error("izlenen büyüklük geçmişi kalıntı geçmişiyle aynı uzunlukta olmalı");
        }
    }
    if (residuals.empty()) {
        throw py::value_error("en az bir kayıt gerekli");
    }
    std::vector<double> row(monitors.size());
    for (std::size_t k = 0; k < residuals.size(); ++k) {
        for (std::size_t q = 0; q < monitors.size(); ++q) {
            row[q] = monitors[q][k];
        }
        mon.record(static_cast<long>(k), residuals[k], row.data());
    }
    return stop_reason_name(mon.verdict(residual_calls));
}

double density_norm(const Array& R, const Array& volume, double scale) {
    if (volume.ndim() != 2) {
        throw py::value_error("volume biçimi (ni, nj) olmalı");
    }
    require_shape(R, {4, volume.shape(0), volume.shape(1)}, "R");
    if (!std::isfinite(scale) || scale <= 0.0) {
        throw py::value_error("scale pozitif ve sonlu olmalı");
    }
    return density_residual_norm(R.data(), volume.data(), static_cast<std::size_t>(volume.size()),
                                 scale);
}

void bind_implicit(py::module_& root) {
    py::module_ m = root.def_submodule(
        "implicit", "Örtük zaman ilerletme: blok üç köşegen, satır örtük, Newton–Krylov");
    py::register_exception<SingularBlockError>(m, "SingularBlockError", PyExc_ArithmeticError);

    m.def("solve_block_tridiag", &solve_block_tridiag, py::arg("lower").noconvert(),
          py::arg("diag").noconvert(), py::arg("upper").noconvert(), py::arg("rhs").noconvert());
    m.def("flux_jacobian", &flux_jacobian, py::arg("w").noconvert(), py::arg("n_hat").noconvert(),
          py::arg("gamma"), py::arg("kind") = "convective", py::arg("delta_rel") = 0.0);
    m.def("flux_split", &flux_split, py::arg("w_lo").noconvert(), py::arg("w_hi").noconvert(),
          py::arg("n_hat").noconvert(), py::arg("area").noconvert(), py::arg("gamma"),
          py::arg("split"), py::arg("delta_rel") = 0.0);
    m.def("wall_pressure_jacobian", &wall_pressure_jacobian, py::arg("w").noconvert(),
          py::arg("n_hat").noconvert(), py::arg("gamma"));
    m.def("inlet_ghost_jacobian", &inlet_ghost_jacobian, py::arg("w").noconvert(),
          py::arg("gamma"), py::arg("R"), py::arg("P0"), py::arg("T0"));
    m.def("local_dt", &local_dt, py::arg("U").noconvert(), py::arg("volume").noconvert(),
          py::arg("area_planar").noconvert(), py::arg("face_i").noconvert(),
          py::arg("face_j").noconvert(), py::arg("gamma"), py::arg("cfl"), py::arg("faces"));
    m.def("line_implicit_j", &line_implicit_j, py::arg("U").noconvert(),
          py::arg("dudt").noconvert(), py::arg("volume").noconvert(),
          py::arg("area_planar").noconvert(), py::arg("face_i").noconvert(),
          py::arg("face_j").noconvert(), py::arg("gamma"), py::arg("dt").noconvert(),
          py::arg("viscous") = py::none(), py::arg("return_blocks") = false);
    m.def("assemble_two_way", &assemble_two_way_blocks, py::arg("U").noconvert(),
          py::arg("volume").noconvert(), py::arg("area_planar").noconvert(),
          py::arg("face_i").noconvert(), py::arg("face_j").noconvert(), py::arg("gamma"),
          py::arg("R"), py::arg("P0"), py::arg("T0"), py::arg("Pb") = py::none(),
          py::arg("split") = "characteristic", py::arg("delta_rel") = 0.0,
          py::arg("viscous") = py::none());
    m.def("relax_two_way", &relax_two_way, py::arg("blocks"), py::arg("vol_over_dt").noconvert(),
          py::arg("rhs").noconvert(), py::arg("cycles"), py::arg("i_lines") = true);
    m.def("gmres", &gmres_callback, py::arg("matvec"), py::arg("b").noconvert(),
          py::arg("precond") = py::none(), py::arg("rtol") = 1.0e-10,
          py::arg("max_iterations") = 50);
    m.def("solve_steady", &solve_steady, py::arg("residual"), py::arg("U0").noconvert(),
          py::arg("volume").noconvert(), py::arg("area_planar").noconvert(),
          py::arg("face_i").noconvert(), py::arg("face_j").noconvert(), py::arg("gamma"),
          py::arg("R"), py::arg("P0"), py::arg("T0"), py::arg("Pb") = py::none(),
          py::arg("length"), py::arg("num_monitors") = 0, py::arg("options") = py::dict(),
          py::arg("viscous") = py::none());
    m.def("settle_band", &settle_band, py::arg("history"), py::arg("window"));
    m.def("plateau_verdict", &plateau_verdict_py, py::arg("iterations"), py::arg("values"),
          py::arg("tol"), py::arg("rel_tol"), py::arg("min_samples"), py::arg("min_span"));
    m.def("cfl_ramp", &cfl_ramp, py::arg("it"), py::arg("start"), py::arg("max"),
          py::arg("ramp_iters"));
    m.def("monitor_verdict", &monitor_verdict, py::arg("residuals"), py::arg("monitors"),
          py::arg("residual_calls") = 0, py::arg("options") = py::dict());
    m.def("density_residual_norm", &density_norm, py::arg("R").noconvert(),
          py::arg("volume").noconvert(), py::arg("scale"));
}

REGISTER_BINDINGS(bind_implicit)

}  // namespace
