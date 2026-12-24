// bind_euler.cpp — 2B eksenel simetrik Euler çekirdeğinin Python bağlaması.
//
// DİZİ SÖZLEŞMESİ (Python tarafı = kâhin hrma/cfd/euler_core.py):
//   U, dU/dt : (ni, nj, 4) float64, C-bitişik (hücre-önce). C++ içi SoA
//   U[4][ni][nj]'dir; dönüşüm BURADA, tek geçişte yapılır.
//   Eğimler : s_i (ni+2, nj, 4), s_j (nj+2, ni, 4) — residual_axisym'in
//   return_slopes çıktısıyla aynı sıra.
// Yanlış tür/bitişiklik TypeError (dönüştürülmez), yanlış şekil ve geçersiz
// parametre ValueError, fiziksel olmayan durum EulerNonPhysicalStateError
// (FloatingPointError'dan türer). Girdi dizileri DEĞİŞTİRİLMEZ.
//
// Ad öneki 'euler_' / 'Euler': modül ad alanı öteki kulvarlarla ortaktır.

#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>
#include <pybind11/stl.h>

#include <atomic>
#include <cmath>
#include <cstddef>
#include <initializer_list>
#include <optional>
#include <stdexcept>
#include <string>
#include <vector>

#include "axisym_view.hpp"
#include "boundary.hpp"
#include "euler_residual.hpp"
#include "fpe.hpp"
#include "gas.hpp"
#include "muscl.hpp"
#include "registry.hpp"
#include "riemann.hpp"
#include "span_checked.hpp"

HRMA_FENV_ACCESS_FILE

namespace py = pybind11;

namespace {

namespace euler = hrma::native::euler;
namespace axisym = hrma::native::axisym;
using axisym::Field;
using axisym::Grid2;
using axisym::kNumVars;
using hrma::native::span_checked;
using Array = py::array_t<double, py::array::c_style>;

std::size_t dim(const Array& a, int k) { return static_cast<std::size_t>(a.shape(k)); }

std::string shape_text(const Array& a) {
    std::string s = "(";
    for (py::ssize_t k = 0; k < a.ndim(); ++k) {
        s += (k ? ", " : "") + std::to_string(a.shape(k));
    }
    return s + ")";
}

void require_shape(const Array& a, const char* name, std::initializer_list<std::size_t> want) {
    bool ok = static_cast<std::size_t>(a.ndim()) == want.size();
    std::string expected = "(";
    int k = 0;
    for (const std::size_t w : want) {
        expected += (k ? ", " : "") + std::to_string(w);
        ok = ok && dim(a, k) == w;
        ++k;
    }
    if (!ok) {
        throw std::invalid_argument(std::string("HRMA Euler: ") + name + " şekli " +
                                    shape_text(a) + ", beklenen " + expected + ")");
    }
}

Array make_array(std::initializer_list<std::size_t> shape) {
    std::vector<py::ssize_t> s;
    for (const std::size_t n : shape) {
        s.push_back(static_cast<py::ssize_t>(n));
    }
    return Array(s);
}

// (rows, cols, 4) hücre-önce → SoA alan. transposed: kaynak (cols, rows, 4).
void load_field(const double* src, const Field<double>& dst, bool transposed) {
    const std::size_t rows = dst[0].rows();
    const std::size_t cols = dst[0].cols();
    const span_checked<const double> s(src, kNumVars * rows * cols);
    for (std::size_t i = 0; i < rows; ++i) {
        const auto d0 = dst[0].row(i), d1 = dst[1].row(i);
        const auto d2 = dst[2].row(i), d3 = dst[3].row(i);
        for (std::size_t j = 0; j < cols; ++j) {
            const std::size_t k = kNumVars * (transposed ? j * rows + i : i * cols + j);
            d0[j] = s[k];
            d1[j] = s[k + 1];
            d2[j] = s[k + 2];
            d3[j] = s[k + 3];
        }
    }
}

template <class T>
void store_field(const Field<T>& src, double* dst, bool transposed) {
    const std::size_t rows = src[0].rows();
    const std::size_t cols = src[0].cols();
    const span_checked<double> d(dst, kNumVars * rows * cols);
    for (std::size_t i = 0; i < rows; ++i) {
        const auto s0 = src[0].row(i), s1 = src[1].row(i);
        const auto s2 = src[2].row(i), s3 = src[3].row(i);
        for (std::size_t j = 0; j < cols; ++j) {
            const std::size_t k = kNumVars * (transposed ? j * rows + i : i * cols + j);
            d[k] = s0[j];
            d[k + 1] = s1[j];
            d[k + 2] = s2[j];
            d[k + 3] = s3[j];
        }
    }
}

// Aynı nesnenin eşzamanlı ikinci çağrısını reddeder (çalışma dizileri ortak).
class BusyLock {
public:
    explicit BusyLock(std::atomic_flag& flag) : flag_(flag) {
        if (flag_.test_and_set()) {
            throw std::runtime_error(
                "HRMA Euler: aynı EulerAxisym nesnesi iki iş parçacığından aynı anda "
                "kullanılamaz (iş parçacığı başına ayrı nesne kurun)");
        }
    }
    BusyLock(const BusyLock&) = delete;
    BusyLock& operator=(const BusyLock&) = delete;
    ~BusyLock() { flag_.clear(); }

private:
    std::atomic_flag& flag_;
};

euler::WallBc parse_wall_bc(const std::string& s) {
    if (s == "slip") return euler::WallBc::kSlip;
    if (s == "noslip") return euler::WallBc::kNoSlip;
    throw std::invalid_argument("HRMA Euler: wall_bc '" + s + "' tanımsız — slip | noslip");
}

euler::OutletAnchor parse_anchor(const std::string& s) {
    if (s == "extrapolate") return euler::OutletAnchor::kExtrapolate;
    if (s == "core_pressure") return euler::OutletAnchor::kCorePressure;
    throw std::invalid_argument("HRMA Euler: outlet_subsonic_anchor '" + s +
                                "' tanımsız — extrapolate | core_pressure");
}

euler::Limiter parse_limiter(const std::string& s) {
    if (s == "minmod") return euler::Limiter::kMinmod;
    if (s == "mc") return euler::Limiter::kMc;
    throw std::invalid_argument("HRMA Euler: limiter '" + s + "' tanımsız — minmod | mc");
}

euler::ShockBandFlux parse_band(const std::string& s) {
    if (s == "hllc") return euler::ShockBandFlux::kHllc;
    if (s == "hll") return euler::ShockBandFlux::kHll;
    throw std::invalid_argument("HRMA Euler: shock_band_flux '" + s +
                                "' tanımsız — hllc (kapalı) | hll");
}

axisym::AxisymMeshView mesh_from(const Array& face_i, const Array& face_j, const Array& volume,
                                 const Array& area_planar) {
    if (volume.ndim() != 2) {
        throw std::invalid_argument("HRMA Euler: volume (ni, nj) olmalı, gelen " +
                                    shape_text(volume));
    }
    const std::size_t ni = dim(volume, 0);
    const std::size_t nj = dim(volume, 1);
    require_shape(area_planar, "area_planar", {ni, nj});
    require_shape(face_i, "face_i", {ni + 1, nj, 2});
    require_shape(face_j, "face_j", {ni, nj + 1, 2});
    return axisym::make_mesh_view(ni, nj, face_i.data(), face_j.data(), volume.data(),
                                  area_planar.data());
}

class PyEuler {
public:
    PyEuler(const Array& face_i, const Array& face_j, const Array& volume,
            const Array& area_planar, const euler::EulerConfig& config)
        : kernel_(mesh_from(face_i, face_j, volume, area_planar), config),
          cons_(kNumVars * kernel_.ni() * kernel_.nj(), 0.0),
          rate_(cons_.size(), 0.0) {}

    std::size_t ni() const noexcept { return kernel_.ni(); }
    std::size_t nj() const noexcept { return kernel_.nj(); }

    py::tuple residual(const Array& U, const py::object& slopes, bool return_slopes) {
        const BusyLock lock(busy_);
        load_state(U);
        const euler::Slopes mode = load_slopes(slopes);
        const euler::FluxBudget b = kernel_.residual(cons_view(), mode, rate_field());
        Array out = make_array({ni(), nj(), kNumVars});
        store_field(rate_field(), out.mutable_data(), false);
        py::dict aux = budget_dict(b);
        if (!return_slopes) {
            return py::make_tuple(out, aux);
        }
        if (mode == euler::Slopes::kLive && !kernel_.config().second_order) {
            return py::make_tuple(out, aux, py::make_tuple(py::none(), py::none()));
        }
        return py::make_tuple(out, aux, slopes_tuple());
    }

    Array local_dt(const Array& U, double cfl) {
        const BusyLock lock(busy_);
        if (!std::isfinite(cfl) || !(cfl > 0.0)) {
            throw std::invalid_argument("HRMA Euler: cfl sonlu ve pozitif olmalı");
        }
        load_state(U);
        Array out = make_array({ni(), nj()});
        kernel_.local_dt(cons_view(), cfl, Grid2<double>(out.mutable_data(), ni(), nj()));
        return out;
    }

    py::dict advance(const Array& U, const euler::AdvanceSettings& settings,
                     const py::object& slopes) {
        const BusyLock lock(busy_);
        load_state(U);
        const euler::Slopes mode = load_slopes(slopes);
        euler::AdvanceResult r;
        {
            const py::gil_scoped_release release;
            r = kernel_.advance(axisym::make_field(cons_.data(), ni(), nj()), mode, settings);
        }
        Array out = make_array({ni(), nj(), kNumVars});
        store_field(cons_view(), out.mutable_data(), false);
        py::dict d;
        d["U"] = out;
        d["steps"] = r.steps;
        d["time"] = r.time;
        d["residual_below_tol"] = r.residual_below_tol;
        d["reached_t_end"] = r.reached_t_end;
        d["residual_norm"] = to_array(r.residual_norm);
        d["mass_flow_in_kg_s"] = to_array(r.mass_in);
        d["mass_flow_out_kg_s"] = to_array(r.mass_out);
        return d;
    }

private:
    Field<const double> cons_view() const noexcept {
        return axisym::make_field<const double>(cons_.data(), ni(), nj());
    }
    Field<double> rate_field() noexcept { return axisym::make_field(rate_.data(), ni(), nj()); }

    void load_state(const Array& U) {
        require_shape(U, "U", {ni(), nj(), kNumVars});
        load_field(U.data(), axisym::make_field(cons_.data(), ni(), nj()), false);
    }

    euler::Slopes load_slopes(const py::object& slopes) {
        if (slopes.is_none()) {
            return euler::Slopes::kLive;
        }
        const bool is_pair = py::isinstance<py::tuple>(slopes) && py::len(slopes) == 2;
        const py::object first = is_pair ? py::object(slopes[py::int_(0)]) : py::none();
        const py::object second = is_pair ? py::object(slopes[py::int_(1)]) : py::none();
        if (!Array::check_(first) || !Array::check_(second)) {
            throw py::type_error(
                "HRMA Euler: slopes (s_i, s_j) float64 C-bitişik dizi çifti (tuple) olmalı");
        }
        const Array si = py::reinterpret_borrow<Array>(first);
        const Array sj = py::reinterpret_borrow<Array>(second);
        require_shape(si, "slopes[0]", {ni() + 2, nj(), kNumVars});
        require_shape(sj, "slopes[1]", {nj() + 2, ni(), kNumVars});
        for (const Array* a : {&si, &sj}) {
            const span_checked<const double> v(a->data(), static_cast<std::size_t>(a->size()));
            for (std::size_t k = 0; k < v.size(); ++k) {
                if (!std::isfinite(v[k])) {
                    throw std::invalid_argument("HRMA Euler: slopes sonlu olmalı");
                }
            }
        }
        load_field(si.data(), kernel_.slopes_i(), false);
        load_field(sj.data(), kernel_.slopes_j(), true);
        return euler::Slopes::kGiven;
    }

    py::tuple slopes_tuple() {
        Array si = make_array({ni() + 2, nj(), kNumVars});
        Array sj = make_array({nj() + 2, ni(), kNumVars});
        store_field(kernel_.slopes_i(), si.mutable_data(), false);
        store_field(kernel_.slopes_j(), sj.mutable_data(), true);
        return py::make_tuple(si, sj);
    }

    static Array to_array(const std::vector<double>& v) {
        Array a = make_array({v.size()});
        const span_checked<double> out(a.mutable_data(), v.size());
        for (std::size_t k = 0; k < v.size(); ++k) {
            out[k] = v[k];
        }
        return a;
    }

    static py::dict budget_dict(const euler::FluxBudget& b) {
        py::dict d;
        d["mass_flow_in_kg_s"] = b.mass_in;
        d["mass_flow_out_kg_s"] = b.mass_out;
        d["energy_flux_in_W"] = b.energy_in;
        d["energy_flux_out_W"] = b.energy_out;
        d["wall_mass_flux_kg_s"] = b.wall_mass;
        d["shock_sensor_columns"] = b.sensor_columns;
        d["shock_sensor_cells"] = b.sensor_cells;
        d["shock_sensor_columns_live"] = b.live_columns;
        d["shock_sensor_cells_live"] = b.live_cells;
        d["shock_band_hll_faces"] = b.hll_faces;
        return d;
    }

    euler::EulerAxisym kernel_;
    std::vector<double> cons_;
    std::vector<double> rate_;
    std::atomic_flag busy_ = ATOMIC_FLAG_INIT;
};

// --- tekil çekirdekler (kâhin fark testleri ve sonraki kartlar) -----------

void check_gamma(double gamma) {
    if (!std::isfinite(gamma) || !(gamma > 1.0)) {
        throw std::invalid_argument("HRMA Euler: gamma sonlu ve > 1 olmalı");
    }
}

// (…, 4) dizinin hücre sayısı.
std::size_t cells_of(const Array& a, const char* name) {
    if (a.ndim() < 1 || a.shape(a.ndim() - 1) != static_cast<py::ssize_t>(kNumVars)) {
        throw std::invalid_argument(std::string("HRMA Euler: ") + name +
                                    " son ekseni 4 olmalı, gelen " + shape_text(a));
    }
    return static_cast<std::size_t>(a.size()) / kNumVars;
}

template <class RowKernel>
Array convert_state(const Array& in, double gamma, const char* name, const RowKernel& kernel) {
    check_gamma(gamma);
    const std::size_t n = cells_of(in, name);
    std::vector<double> src(kNumVars * n), dst(kNumVars * n);
    const Field<double> s = axisym::make_field(src.data(), std::size_t{1}, n);
    const Field<double> d = axisym::make_field(dst.data(), std::size_t{1}, n);
    load_field(in.data(), s, false);
    kernel(euler::rows_of(axisym::make_field<const double>(src.data(), 1, n), 0),
           euler::rows_of(d, 0), n);
    Array out(std::vector<py::ssize_t>(in.shape(), in.shape() + in.ndim()));
    store_field(d, out.mutable_data(), false);
    return out;
}

void prim_row(const euler::ConstRows& u, const euler::Rows& w, std::size_t n, double gamma) {
    HRMA_FPE_SCOPE(guard, "euler.cons_to_prim");
    euler::cons_to_prim_row(u, w, n, gamma, 0, "cons_to_prim");
    guard.finish();
}

void cons_row(const euler::ConstRows& w, const euler::Rows& u, std::size_t n, double gamma) {
    HRMA_FPE_SCOPE(guard, "euler.prim_to_cons");
    euler::prim_to_cons_row(w, u, n, gamma, 0, "prim_to_cons");
    guard.finish();
}

Array cons_to_prim(const Array& U, double gamma) {
    return convert_state(U, gamma, "U",
                         [gamma](const euler::ConstRows& s, const euler::Rows& d, std::size_t n) {
                             prim_row(s, d, n, gamma);
                         });
}

Array prim_to_cons(const Array& W, double gamma) {
    return convert_state(W, gamma, "W",
                         [gamma](const euler::ConstRows& s, const euler::Rows& d, std::size_t n) {
                             cons_row(s, d, n, gamma);
                         });
}

template <class Riemann>
void flux_rows(const span_checked<const double>& l, const span_checked<const double>& r,
               const span_checked<double>& f, std::size_t n, double gamma,
               const Riemann& riemann) {
    HRMA_FPE_SCOPE(guard, "euler.riemann");
    for (std::size_t k = 0; k < n; ++k) {
        const euler::FaceState a{l[4 * k], l[4 * k + 1], l[4 * k + 2], l[4 * k + 3]};
        const euler::FaceState b{r[4 * k], r[4 * k + 1], r[4 * k + 2], r[4 * k + 3]};
        for (const euler::FaceState* s : {&a, &b}) {
            if (!euler::physical(s->rho, s->p) || !std::isfinite(s->un) || !std::isfinite(s->ut)) {
                euler::throw_nonphysical("Riemann girdisi", 0, k, s->rho, s->p);
            }
        }
        const euler::FaceFlux q = riemann(a, b, gamma);
        f[4 * k] = q.mass;
        f[4 * k + 1] = q.mom_n;
        f[4 * k + 2] = q.mom_t;
        f[4 * k + 3] = q.energy;
    }
    guard.finish();
}

// Yüzey-normal çerçevesinde (ρ, u_n, u_t, p) durumları, (n, 4).
template <class Riemann>
Array riemann_flux(const Array& left, const Array& right, double gamma, const Riemann& riemann) {
    check_gamma(gamma);
    const std::size_t n = cells_of(left, "left");
    require_shape(left, "left", {n, kNumVars});
    require_shape(right, "right", {n, kNumVars});
    Array out = make_array({n, kNumVars});
    flux_rows(span_checked<const double>(left.data(), 4 * n),
              span_checked<const double>(right.data(), 4 * n),
              span_checked<double>(out.mutable_data(), 4 * n), n, gamma, riemann);
    return out;
}

Array hllc_flux(const Array& left, const Array& right, double gamma) {
    return riemann_flux(left, right, gamma, euler::Hllc{});
}

Array hll_flux(const Array& left, const Array& right, double gamma) {
    return riemann_flux(left, right, gamma, euler::Hll{});
}

void inlet_rows(const span_checked<const double>& w, const span_checked<double>& out,
                std::size_t n, const euler::Reservoir& res) {
    HRMA_FPE_SCOPE(guard, "euler.inlet_state");
    for (std::size_t j = 0; j < n; ++j) {
        const euler::PrimState s{w[4 * j], w[4 * j + 1], w[4 * j + 2], w[4 * j + 3]};
        if (!euler::physical(s.rho, s.p) || !std::isfinite(s.uz)) {
            euler::throw_nonphysical("giriş sınırı girdisi", 0, j, s.rho, s.p);
        }
        const euler::PrimState b = euler::inlet_state(s, res, j);
        out[4 * j] = b.rho;
        out[4 * j + 1] = b.uz;
        out[4 * j + 2] = b.ur;
        out[4 * j + 3] = b.p;
    }
    guard.finish();
}

Array inlet_state(const Array& w_int, double gamma, double R, double P0, double T0) {
    check_gamma(gamma);
    for (const double x : {R, P0, T0}) {
        if (!std::isfinite(x) || !(x > 0.0)) {
            throw std::invalid_argument("HRMA Euler: R, P0, T0 sonlu ve pozitif olmalı");
        }
    }
    const std::size_t n = cells_of(w_int, "w_int");
    require_shape(w_int, "w_int", {n, kNumVars});
    Array out = make_array({n, kNumVars});
    inlet_rows(span_checked<const double>(w_int.data(), 4 * n),
               span_checked<double>(out.mutable_data(), 4 * n), n,
               euler::Reservoir(gamma, R, P0, T0));
    return out;
}

double wall_star_pressure(double p, double mach_n, double gamma) {
    check_gamma(gamma);
    if (!std::isfinite(p) || !std::isfinite(mach_n)) {
        throw std::invalid_argument("HRMA Euler: p ve mach_n sonlu olmalı");
    }
    return euler::wall_star_pressure(p, mach_n, gamma);
}

double minmod(double a, double b) {
    if (!std::isfinite(a) || !std::isfinite(b)) {
        throw std::invalid_argument("HRMA Euler: minmod girdileri sonlu olmalı");
    }
    return euler::minmod(a, b);
}

void bind_euler(py::module_& m) {
    py::register_local_exception<euler::NonPhysicalState>(m, "EulerNonPhysicalStateError",
                                                          PyExc_FloatingPointError);

    py::dict constants;
    constants["shock_sensor_threshold"] = euler::kShockSensorThreshold;
    constants["shock_sensor_threshold_low"] = euler::kShockSensorThresholdLow;
    m.attr("euler_constants") = constants;

    m.def("euler_cons_to_prim", &cons_to_prim, py::arg("U").noconvert(), py::arg("gamma"),
          "(…, 4) U = [ρ, ρu_z, ρu_r, ρE] → W = [ρ, u_z, u_r, p]");
    m.def("euler_prim_to_cons", &prim_to_cons, py::arg("W").noconvert(), py::arg("gamma"),
          "(…, 4) W = [ρ, u_z, u_r, p] → U = [ρ, ρu_z, ρu_r, ρE]");
    m.def("euler_hllc_flux", &hllc_flux, py::arg("left").noconvert(),
          py::arg("right").noconvert(), py::arg("gamma"),
          "HLLC akısı, yüzey-normal çerçevesi: (n, 4) [ρ, u_n, u_t, p] → "
          "(n, 4) [ρu_n, ρu_n²+p, ρu_n u_t, (ρE+p)u_n]");
    m.def("euler_hll_flux", &hll_flux, py::arg("left").noconvert(), py::arg("right").noconvert(),
          py::arg("gamma"), "HLL akısı; sözleşmesi euler_hllc_flux ile aynı");
    m.def("euler_minmod", &minmod, py::arg("a"), py::arg("b"));
    m.def("euler_inlet_state", &inlet_state, py::arg("w_int").noconvert(), py::arg("gamma"),
          py::arg("R"), py::arg("P0"), py::arg("T0"),
          "Rezervuar girişi hayaleti (Riemann değişmezi): (nj, 4) → (nj, 4)");
    m.def("euler_wall_star_pressure", &wall_star_pressure, py::arg("p"), py::arg("mach_n"),
          py::arg("gamma"), "Kayma duvarı iki-genişleme yıldız basıncı");

    py::class_<PyEuler>(m, "EulerAxisym", py::module_local(),
                        "2B eksenel simetrik Euler çekirdeği (HLLC + MUSCL/minmod). Izgara "
                        "metrikleri kopyalanır; nesne tek iş parçacığında kullanılır.")
        .def(py::init([](const Array& face_i, const Array& face_j, const Array& volume,
                         const Array& area_planar, double gamma, double R, double P0, double T0,
                         std::optional<double> Pb, bool second_order, const std::string& wall_bc,
                         const std::string& anchor, bool pb_characteristic,
                         const std::string& shock_band_flux, int boundary_order,
                         const std::string& limiter) {
                 euler::EulerConfig c;
                 c.boundary_order = boundary_order;
                 c.limiter = parse_limiter(limiter);
                 c.gamma = gamma;
                 c.R = R;
                 c.P0 = P0;
                 c.T0 = T0;
                 c.has_pb = Pb.has_value();
                 c.pb = Pb.value_or(0.0);
                 c.second_order = second_order;
                 c.wall_bc = parse_wall_bc(wall_bc);
                 c.outlet_anchor = parse_anchor(anchor);
                 c.outlet_pb_characteristic = pb_characteristic;
                 c.shock_band_flux = parse_band(shock_band_flux);
                 return new PyEuler(face_i, face_j, volume, area_planar, c);
             }),
             py::arg("face_i").noconvert(), py::arg("face_j").noconvert(),
             py::arg("volume").noconvert(), py::arg("area_planar").noconvert(), py::kw_only(),
             py::arg("gamma"), py::arg("R"), py::arg("P0"), py::arg("T0"),
             py::arg("Pb") = py::none(), py::arg("second_order") = true,
             py::arg("wall_bc") = "slip", py::arg("outlet_subsonic_anchor") = "extrapolate",
             py::arg("outlet_pb_characteristic") = false, py::arg("shock_band_flux") = "hllc",
             py::arg("boundary_order") = 1, py::arg("limiter") = "minmod")
        .def_property_readonly("ni", &PyEuler::ni)
        .def_property_readonly("nj", &PyEuler::nj)
        .def("residual", &PyEuler::residual, py::arg("U").noconvert(),
             py::arg("slopes") = py::none(), py::arg("return_slopes") = false,
             "dU/dt ve akı bütçesi; residual_axisym ile aynı işaret ve sıra")
        .def("local_dt", &PyEuler::local_dt, py::arg("U").noconvert(), py::arg("cfl"))
        .def("advance",
             [](PyEuler& self, const Array& U, std::size_t max_steps, double cfl_start,
                double cfl_max, std::size_t ramp_steps, std::size_t step_offset,
                double residual_scale, double residual_tol, bool global_dt,
                std::optional<double> t_end, const py::object& slopes) {
                 euler::AdvanceSettings s;
                 s.max_steps = max_steps;
                 s.step_offset = step_offset;
                 s.cfl_start = cfl_start;
                 s.cfl_max = cfl_max;
                 s.ramp_steps = ramp_steps;
                 s.residual_scale = residual_scale;
                 s.residual_tol = residual_tol;
                 s.global_dt = global_dt;
                 if (t_end.has_value()) {
                     if (!std::isfinite(*t_end) || !(*t_end >= 0.0)) {
                         throw std::invalid_argument("HRMA Euler: t_end sonlu ve ≥ 0 olmalı");
                     }
                     s.t_end = *t_end;
                 }
                 return self.advance(U, s, slopes);
             },
             py::arg("U").noconvert(), py::arg("max_steps"), py::kw_only(),
             py::arg("cfl_start"), py::arg("cfl_max"), py::arg("ramp_steps") = 1,
             py::arg("step_offset") = 0, py::arg("residual_scale") = 1.0,
             py::arg("residual_tol") = 0.0, py::arg("global_dt") = false,
             py::arg("t_end") = py::none(), py::arg("slopes") = py::none(),
             "SSP-RK2 ilerletme (GIL serbest). Uzun koşumu dilimleyerek çağırın "
             "(step_offset CFL rampasını sürdürür): iptal ve ilerleme sorgusu "
             "dilim aralarında yapılır.");
}

}  // namespace

REGISTER_BINDINGS(bind_euler)
