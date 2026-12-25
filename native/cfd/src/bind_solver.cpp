// bind_solver.cpp — hrma_cfd_native.solver: tek blok kararlı lüle çözücüsü ve
// çok bloklu zaman doğru lüle + jet çözücüsü (3.1 SÜRÜCÜ).
//
// DİZİ SÖZLEŞMESİ: durumlar ürünün (kâhinin) yerleşimindedir: (ni, nj, 4),
// float64, C-bitişik; C++ içi SoA'ya çeviri buradadır. Tür/bitişiklik hatası
// TypeError, şekil ve ayar hatası ValueError. Girdi dizileri DEĞİŞTİRİLMEZ.
//
// GIL: solve() ve advance() bütün koşu boyunca GIL'i bırakır; `progress` geri
// çağırması için kısa süre geri alır. Geri çağırma tam `False` döndürürse koşu
// "cancelled" adıyla biter, istisnası çağırana aynen geçer. Bir nesne aynı
// anda tek iş parçacığında kullanılır (ikinci çağrı RuntimeError).

#include <pybind11/functional.h>
#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>
#include <pybind11/stl.h>

#include <atomic>
#include <cmath>
#include <cstddef>
#include <initializer_list>
#include <memory>
#include <optional>
#include <string>
#include <utility>
#include <vector>

#include "fpe.hpp"
#include "registry.hpp"
#include "solver_axisym.hpp"
#include "solver_multiblock.hpp"

HRMA_FENV_ACCESS_FILE

namespace py = pybind11;

namespace {

using namespace hrma::native::solver;  // NOLINT: yalnız bu çeviri birimi
namespace euler = hrma::native::euler;
namespace implicit = hrma::native::implicit;
namespace viscous = hrma::native::viscous;
namespace mb = hrma::native::mb;
using Array = py::array_t<double, py::array::c_style>;

Array checked(const py::handle& h, std::initializer_list<std::size_t> shape,
              const std::string& name) {
    if (!py::isinstance<Array>(h)) {
        throw py::type_error(name + ": float64 C-bitişik NumPy dizisi olmalı");
    }
    Array a = py::reinterpret_borrow<Array>(h);
    bool ok = static_cast<std::size_t>(a.ndim()) == shape.size();
    std::string want = "(";
    py::ssize_t k = 0;
    for (const std::size_t n : shape) {
        ok = ok && static_cast<std::size_t>(a.shape(k)) == n;
        want += std::to_string(n) + ",";
        ++k;
    }
    if (!ok) {
        throw py::value_error(name + ": beklenen şekil " + want + ")");
    }
    return a;
}

Array make(std::initializer_list<std::size_t> shape) {
    std::vector<py::ssize_t> s;
    for (const std::size_t n : shape) {
        s.push_back(static_cast<py::ssize_t>(n));
    }
    return Array(s);
}

// (ni, nj, nv) → SoA [nv][ni*nj] ve tersi.
void to_soa(const double* src, std::size_t n, double* dst, std::size_t nv = 4) {
    for (std::size_t c = 0; c < n; ++c) {
        for (std::size_t v = 0; v < nv; ++v) {
            dst[v * n + c] = src[nv * c + v];
        }
    }
}
Array to_aos(const std::vector<double>& src, std::size_t ni, std::size_t nj,
             std::size_t nv = 4) {
    Array a = make({ni, nj, nv});
    double* dst = a.mutable_data();
    const std::size_t n = ni * nj;
    for (std::size_t c = 0; c < n; ++c) {
        for (std::size_t v = 0; v < nv; ++v) {
            dst[nv * c + v] = src[v * n + c];
        }
    }
    return a;
}
Array to_array(const std::vector<double>& v, std::initializer_list<std::size_t> shape) {
    Array a = make(shape);
    std::copy(v.begin(), v.end(), a.mutable_data());
    return a;
}

class BusyLock {
public:
    explicit BusyLock(std::atomic_flag& f) : flag_(f) {
        if (flag_.test_and_set()) {
            throw std::runtime_error(
                "HRMA çözücü: aynı nesne iki iş parçacığından aynı anda kullanılamaz");
        }
    }
    BusyLock(const BusyLock&) = delete;
    BusyLock& operator=(const BusyLock&) = delete;
    ~BusyLock() { flag_.clear(); }

private:
    std::atomic_flag& flag_;
};

template <class T>
void take(py::dict& d, const char* key, T& target) {
    if (d.contains(key)) {
        target = d[key].cast<T>();
        d.attr("pop")(key);
    }
}
std::string take_name(py::dict& d, const char* key, const char* fallback) {
    std::string s = fallback;
    take(d, key, s);
    return s;
}
void reject_unknown(const py::dict& d, const char* what) {
    if (!d.empty()) {
        throw py::value_error(std::string(what) + ": bilinmeyen anahtar " +
                              py::repr(py::list(d.attr("keys")())).cast<std::string>());
    }
}

RunControl make_control(const py::object& progress, double interval_s, double budget_s) {
    RunControl c;
    c.interval_s = interval_s;
    c.time_budget_s = budget_s;
    if (!progress.is_none()) {
        const py::handle fn = progress;  // çağıran, çağrı boyunca canlı tutar
        c.progress = [fn](const RunProgress& p) {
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

bool parse_band(const std::string& s) {
    if (s == "hllc") return false;
    if (s == "hll") return true;
    throw py::value_error("shock_band_flux 'hllc' (kapalı) ya da 'hll' olmalı; gelen '" + s + "'");
}

// Newton seçenekleri: bind_implicit.cpp ile AYNI anahtarlar.
implicit::NewtonOptions newton_options(const py::dict& given) {
    implicit::NewtonOptions o;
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
    take(d, "cfl_cut", o.cfl.cut);
    take(d, "cfl_floor", o.cfl.floor);
    take(d, "cfl_short_step", o.cfl.short_step);
    take(d, "startup_max_steps", o.startup_max_steps);
    take(d, "startup_drop", o.startup_drop);
    take(d, "startup_slow_steps", o.startup_slow_steps);
    take(d, "startup_cycles", o.startup_cycles);
    take(d, "max_escalations", o.max_escalations);
    take(d, "max_reliefs", o.max_reliefs);
    take(d, "line_search_steps", o.line_search_steps);
    take(d, "precond_cycles", o.precond_cycles);
    take(d, "precond_parts", o.precond_parts);
    take(d, "gmres_max_iterations", o.gmres_max_iterations);
    take(d, "forcing_max", o.forcing_max);
    take(d, "forcing_min", o.forcing_min);
    take(d, "max_relative_change", o.max_relative_change);
    take(d, "residual_growth", o.residual_growth);
    take(d, "max_backtracks", o.max_backtracks);
    take(d, "delta_rel", o.split.delta_rel);
    const std::string split = take_name(d, "split", "characteristic");
    if (split != "characteristic" && split != "spectral") {
        throw py::value_error("split 'characteristic' ya da 'spectral' olmalı");
    }
    o.split.split = split == "spectral" ? implicit::FluxSplit::kSpectral
                                        : implicit::FluxSplit::kCharacteristic;
    const std::string method = take_name(d, "method", "newton_krylov");
    if (method != "newton_krylov" && method != "two_way_line") {
        throw py::value_error("method 'newton_krylov' ya da 'two_way_line' olmalı");
    }
    o.method = method == "two_way_line" ? implicit::SteadyMethod::kTwoWayLine
                                        : implicit::SteadyMethod::kNewtonKrylov;
    reject_unknown(d, "options");
    o.validate();
    return o;
}

CoupledOptions coupled_options(const py::dict& given) {
    CoupledOptions o;
    py::dict d(given.attr("copy")());
    take(d, "max_cycles", o.max_cycles);
    take(d, "sa_steps", o.sa_steps);
    take(d, "mean_steps", o.mean_steps);
    take(d, "sa_cfl", o.sa_cfl);
    take(d, "tol_sa", o.tol_sa);
    take(d, "sst_sweeps", o.sst_sweeps);
    take(d, "anderson", o.anderson);
    take(d, "anderson_start", o.anderson_start);
    take(d, "anderson_relax", o.anderson_relax);
    const std::string step = take_name(d, "sa_implicit", o.sa_sweep ? "sweep" : "line");
    if (step != "line" && step != "sweep") {
        throw py::value_error("sa_implicit 'line' ya da 'sweep' olmalı; gelen '" + step + "'");
    }
    o.sa_sweep = step == "sweep";
    reject_unknown(d, "coupled");
    o.validate();
    return o;
}

std::unique_ptr<ViscousSettings> viscous_settings(const py::object& given, std::size_t ni) {
    if (given.is_none()) {
        return nullptr;
    }
    auto s = std::make_unique<ViscousSettings>();
    py::dict d(given.cast<py::dict>().attr("copy")());
    for (const char* key : {"T_ref", "mu_ref", "cp", "prandtl", "viscosity_exponent",
                            "wall_thermal", "c_visc"}) {
        if (!d.contains(key)) {
            throw py::value_error(std::string("viscous['") + key + "'] zorunlu (varsayılan yok)");
        }
    }
    take(d, "T_ref", s->transport.T_ref);
    take(d, "mu_ref", s->transport.mu_ref);
    take(d, "cp", s->transport.cp);
    take(d, "prandtl", s->transport.prandtl);
    take(d, "prandtl_turbulent", s->transport.prandtl_turbulent);
    take(d, "viscosity_exponent", s->transport.viscosity_exponent);
    take(d, "c_visc", s->c_visc);
    take(d, "accelerated", s->accelerated);
    take(d, "sa_freestream_ratio", s->sa_freestream_ratio);
    if (d.contains("sa_nu_tilde_inf")) {
        take(d, "sa_nu_tilde_inf", s->sa_nu_tilde_inf);
        if (!(s->sa_nu_tilde_inf > 0.0)) {
            throw py::value_error("sa_nu_tilde_inf pozitif ve sonlu olmalı");
        }
    }
    const std::string wall = take_name(d, "wall_thermal", "");
    if (wall == "isothermal") {
        s->wall = viscous::WallThermal::isothermal;
        if (!d.contains("T_wall")) {
            throw py::value_error("izotermal duvarda viscous['T_wall'] (ni,) zorunlu");
        }
        const Array t = checked(d["T_wall"], {ni}, "T_wall");
        s->T_wall.assign(t.data(), t.data() + ni);
        d.attr("pop")("T_wall");
    } else if (wall != "adiabatic") {
        throw py::value_error("wall_thermal 'isothermal' ya da 'adiabatic' olmalı; gelen '" +
                              wall + "'");
    }
    const std::string turbulence = take_name(d, "turbulence", "none");
    if (turbulence != "none" && turbulence != "sa_neg" && turbulence != "sst") {
        throw py::value_error("turbulence 'none', 'sa_neg' ya da 'sst' olmalı; gelen '" +
                              turbulence + "'");
    }
    s->turbulent = turbulence != "none";
    s->sst = turbulence == "sst";
    if (s->sst) {
        for (const char* key : {"sst_k_inf", "sst_omega_inf"}) {
            if (!d.contains(key)) {
                throw py::value_error(std::string("turbulence='sst': viscous['") + key +
                                      "'] zorunlu (varsayılan yok)");
            }
        }
        take(d, "sst_k_inf", s->sst_k_inf);
        take(d, "sst_omega_inf", s->sst_omega_inf);
        const std::string ks = take_name(d, "sst_scheme", "upwind1");
        if (ks != "upwind1" && ks != "muscl2") {
            throw py::value_error("sst_scheme 'upwind1' ya da 'muscl2' olmalı");
        }
        s->sst_scheme = ks == "muscl2" ? viscous::SaScheme::muscl2 : viscous::SaScheme::upwind1;
    }
    const std::string scheme = take_name(d, "sa_scheme", "upwind1");
    if (scheme != "upwind1" && scheme != "muscl2") {
        throw py::value_error("sa_scheme 'upwind1' ya da 'muscl2' olmalı");
    }
    s->sa_scheme = scheme == "muscl2" ? viscous::SaScheme::muscl2 : viscous::SaScheme::upwind1;
    reject_unknown(d, "viscous");
    return s;
}

// AxisymGrid nitelikleri (diziler çağrı boyunca canlı tutulur).
struct GridArrays {
    explicit GridArrays(const py::object& g)
        : ni(g.attr("ni").cast<std::size_t>()),
          nj(g.attr("nj").cast<std::size_t>()),
          Z(checked(g.attr("Z"), {ni + 1, nj + 1}, "grid.Z")),
          R(checked(g.attr("R"), {ni + 1, nj + 1}, "grid.R")),
          volume(checked(g.attr("volume"), {ni, nj}, "grid.volume")),
          area(checked(g.attr("area_planar"), {ni, nj}, "grid.area_planar")),
          face_i(checked(g.attr("face_i"), {ni + 1, nj, 2}, "grid.face_i")),
          face_j(checked(g.attr("face_j"), {ni, nj + 1, 2}, "grid.face_j")),
          zc(checked(g.attr("z_centers"), {ni, nj}, "grid.z_centers")),
          rc(checked(g.attr("r_centers"), {ni, nj}, "grid.r_centers")) {}
    GridView view() const {
        GridView v;
        v.ni = ni;
        v.nj = nj;
        v.Z = Z.data();
        v.R = R.data();
        v.volume = volume.data();
        v.area_planar = area.data();
        v.face_i = face_i.data();
        v.face_j = face_j.data();
        v.z_centers = zc.data();
        v.r_centers = rc.data();
        return v;
    }
    std::size_t ni, nj;
    Array Z, R, volume, area, face_i, face_j, zc, rc;
};

euler::EulerConfig euler_config(double gamma, double R, double P0, double T0,
                                const std::optional<double>& pb, const std::string& band,
                                const std::string& anchor, int boundary_order,
                                const std::string& limiter, const std::string& outlet_flux,
                                const std::optional<double>& ambient_T0) {
    euler::EulerConfig c;
    if (outlet_flux == "pressure") {
        c.outlet_flux = euler::OutletFlux::kPressure;
    } else if (outlet_flux != "riemann") {
        throw py::value_error("outlet_flux 'riemann' ya da 'pressure' olmalı; gelen '" +
                              outlet_flux + "'");
    }
    if (ambient_T0) {
        if (!std::isfinite(*ambient_T0) || !(*ambient_T0 > 0.0)) {
            throw py::value_error("outlet_ambient_T0 pozitif ve sonlu olmalı [K]");
        }
        c.outlet_ambient_T0 = *ambient_T0;
    }
    c.boundary_order = boundary_order;
    if (limiter == "mc") {
        c.limiter = euler::Limiter::kMc;
    } else if (limiter != "minmod") {
        throw py::value_error("limiter 'minmod' ya da 'mc' olmalı; gelen '" + limiter + "'");
    }
    c.gamma = gamma;
    c.R = R;
    c.P0 = P0;
    c.T0 = T0;
    c.has_pb = pb.has_value();
    c.pb = pb.value_or(0.0);
    c.shock_band_flux = parse_band(band) ? euler::ShockBandFlux::kHll : euler::ShockBandFlux::kHllc;
    if (anchor == "core_pressure") {
        c.outlet_anchor = euler::OutletAnchor::kCorePressure;
    } else if (anchor != "extrapolate") {
        throw py::value_error("outlet_subsonic_anchor 'extrapolate' ya da 'core_pressure' olmalı");
    }
    return c;
}

py::dict monitor_dict(const double* m) {
    py::dict d;
    d["mass_flow_in_kg_s"] = m[0];
    d["mass_flow_out_kg_s"] = m[1];
    d["throat_mach"] = m[2];
    return d;
}

class PyAxisymSolver {
public:
    PyAxisymSolver(const py::object& grid, double gamma, double R, double P0, double T0,
                   std::optional<double> pb, const std::string& band, const std::string& anchor,
                   const py::object& visc, int boundary_order, const std::string& limiter,
                   const std::string& outlet_flux, std::optional<double> ambient_T0)
        : PyAxisymSolver(GridArrays(grid),
                         euler_config(gamma, R, P0, T0, pb, band, anchor, boundary_order,
                                      limiter, outlet_flux, ambient_T0),
                         visc) {}

    py::tuple residual(const Array& U, const py::object& nu_tilde) {
        const BusyLock lock(busy_);
        load(U);
        load_nu(nu_tilde);
        std::vector<double> rate(u_.size());
        double mon[kNumMonitors];
        if (!kernel_.residual(u_.data(), rate.data(), mon)) {
            throw euler::NonPhysicalState(kernel_.last_error());
        }
        return py::make_tuple(to_aos(rate, ni(), nj()), monitor_dict(mon));
    }

    // SA kalıntı alanı ve ölçekli normu (Ω viskoz kalıntının gradyanlarından).
    py::tuple sa_residual(const Array& U, const py::object& nu_tilde) {
        const BusyLock lock(busy_);
        load(U);
        load_nu(nu_tilde);
        std::vector<double> rate(u_.size());
        double mon[kNumMonitors];
        if (!kernel_.residual(u_.data(), rate.data(), mon)) {
            throw euler::NonPhysicalState(kernel_.last_error());
        }
        const double norm = kernel_.sa_evaluate(u_.data());
        return py::make_tuple(to_array(kernel_.sa_residual_field(), {ni(), nj()}), norm);
    }

    // Donmuş akışta yalnız SA: ölçekli kalıntı geçmişi ve son ν̃ (tanı ve test).
    py::tuple sa_relax(const Array& U, const py::object& nu_tilde, const py::dict& coupled) {
        const BusyLock lock(busy_);
        load(U);
        load_nu(nu_tilde);
        const CoupledOptions co = coupled_options(coupled);
        std::vector<double> h;
        {
            const py::gil_scoped_release release;
            h = kernel_.sa_relax_frozen(u_.data(), co, implicit::NewtonOptions{}.precond_parts);
        }
        return py::make_tuple(h, to_array(kernel_.nu_tilde(), {ni(), nj()}));
    }

    // k ve ω kalıntı alanları, bütün terimler ve ölçekli normlar (S, viskoz
    // kalıntının gradyanlarından; μ_t önce güncel S ile yenilenir).
    py::dict sst_residual(const Array& U, const py::object& k, const py::object& omega) {
        const BusyLock lock(busy_);
        load(U);
        load_sst(k, omega);
        std::vector<double> rate(u_.size());
        double mon[kNumMonitors];
        for (int pass = 0; pass < 2; ++pass) {
            if (!kernel_.residual(u_.data(), rate.data(), mon)) {
                throw euler::NonPhysicalState(kernel_.last_error());
            }
            if (pass == 0) {
                kernel_.sst_refresh_viscosity(u_.data());
            }
        }
        kernel_.sst_evaluate(u_.data());
        static constexpr const char* names[viscous::kSstViews] = {
            "residual_k", "residual_omega", "convective_k", "convective_omega", "diffusive_k",
            "diffusive_omega", "production_k", "destruction_k", "production_omega",
            "destruction_omega", "cross_omega", "f1", "mu_t", "diag_k", "diag_omega"};
        py::dict d;
        for (std::size_t q = 0; q < viscous::kSstViews; ++q) {
            d[names[q]] = to_array(kernel_.sst_field(q), {ni(), nj()});
        }
        d["norm_k"] = kernel_.sst_norms()[0];
        d["norm_omega"] = kernel_.sst_norms()[1];
        d["rate"] = to_aos(rate, ni(), nj());
        d["wall_omega"] = to_array(kernel_.wall_omega(), {ni()});
        return d;
    }

    py::dict solve(const Array& U0, const py::dict& options, const py::dict& coupled,
                   const py::object& nu_tilde, const py::object& progress, double interval_s,
                   double budget_s, const py::object& k, const py::object& omega) {
        const BusyLock lock(busy_);
        load(U0);
        if (kernel_.sst() || !k.is_none() || !omega.is_none()) {
            if (!nu_tilde.is_none()) {
                throw py::value_error("nu_tilde yalnız turbulence='sa_neg' ile verilir");
            }
            load_sst(k, omega);
        } else if (kernel_.turbulent() && nu_tilde.is_none()) {
            kernel_.initialize_turbulence(u_.data());
        } else {
            load_nu(nu_tilde);
        }
        const implicit::NewtonOptions opt = newton_options(options);
        const CoupledOptions co = coupled_options(coupled);
        const RunControl control = make_control(progress, interval_s, budget_s);
        AxisymReport rep;
        {
            const py::gil_scoped_release release;
            rep = kernel_.solve(u_.data(), opt, co, control);
        }
        return report(rep);
    }

    std::size_t ni() const noexcept { return kernel_.ni(); }
    std::size_t nj() const noexcept { return kernel_.nj(); }

private:
    PyAxisymSolver(const GridArrays& g, const euler::EulerConfig& c, const py::object& visc)
        : kernel_(g.view(), c, viscous_settings(visc, g.ni)), u_(4 * g.ni * g.nj, 0.0) {}

    void load(const Array& U) {
        const Array a = checked(U, {ni(), nj(), 4}, "U");
        to_soa(a.data(), ni() * nj(), u_.data());
    }
    void load_nu(const py::object& nu) {
        if (nu.is_none()) {
            if (kernel_.turbulent()) {
                kernel_.initialize_turbulence(u_.data());
            }
            return;
        }
        const Array a = checked(nu, {ni(), nj()}, "nu_tilde");
        kernel_.set_nu_tilde(a.data(), u_.data());
    }

    void load_sst(const py::object& k, const py::object& omega) {
        if (k.is_none() != omega.is_none()) {
            throw py::value_error("k ve omega birlikte verilir ya da verilmez");
        }
        if (k.is_none()) {
            kernel_.initialize_turbulence(u_.data());
            return;
        }
        const Array a = checked(k, {ni(), nj()}, "k");
        const Array b = checked(omega, {ni(), nj()}, "omega");
        kernel_.set_sst(a.data(), b.data(), u_.data());
    }

    py::dict report(const AxisymReport& rep) const {
        py::dict d;
        d["U"] = to_aos(u_, ni(), nj());
        d["converged"] = rep.converged;
        d["reason"] = rep.reason;
        d["residual"] = rep.density_residual;
        d["residual_calls"] = rep.residual_calls;
        d["last_rejection"] = kernel_.last_error();  // son reddedilen durum (yeriyle); yoksa ""
        d["runtime_s"] = rep.seconds;
        d["cfl_reliefs"] = rep.steady.reliefs;
        py::list steps;
        for (const implicit::StepRecord& s : rep.steady.steps) {
            py::dict e;
            e["step"] = s.step;
            e["phase"] = s.phase;
            e["residual"] = s.residual;
            e["cfl"] = s.cfl;
            e["alpha"] = s.alpha;
            e["gmres_iterations"] = s.gmres_iterations;
            e["residual_calls"] = s.residual_calls;
            steps.append(e);
        }
        d["steps"] = steps;
        d["monitors"] = rep.steady.monitors;
        // Duvar basıncı duvar YÜZÜNÜN değeridir (hücre merkezi değil).
        const std::vector<double> pw = kernel_.wall_pressure(u_.data());
        d["wall_pressure_Pa"] = to_array(pw, {ni()});
        d["throat_wall_pressure_Pa"] = kernel_.throat_wall_pressure(pw);
        if (kernel_.viscous()) {
            d["wall_shear_Pa"] = to_array(kernel_.wall_tau(), {ni()});
            d["wall_heat_flux_W_m2"] = to_array(kernel_.wall_q(), {ni()});
        }
        if (kernel_.turbulent()) {
            if (kernel_.sst()) {
                d["k_residual"] = rep.k_residual;
                d["omega_residual"] = rep.omega_residual;
                d["k"] = to_array(kernel_.turbulent_k(), {ni(), nj()});
                d["omega"] = to_array(kernel_.turbulent_omega(), {ni(), nj()});
                d["blending_f1"] = to_array(kernel_.blending_f1(), {ni(), nj()});
                d["wall_omega"] = to_array(kernel_.wall_omega(), {ni()});
            } else {
                d["sa_residual"] = rep.sa_residual;
                d["nu_tilde_inf"] = kernel_.nu_tilde_inf();
                d["nu_tilde"] = to_array(kernel_.nu_tilde(), {ni(), nj()});
            }
            d["mu_t"] = to_array(kernel_.mu_t(), {ni(), nj()});
            py::list cycles;
            for (const CycleRecord& c : rep.cycles) {
                cycles.append(py::make_tuple(c.cycle, c.mean_residual, c.sa_residual,
                                             c.mu_t_over_mu, c.residual_calls));
            }
            d["cycles"] = cycles;
        }
        return d;
    }

    AxisymSolver kernel_;
    std::vector<double> u_;
    std::atomic_flag busy_ = ATOMIC_FLAG_INIT;
};

// --- jet -------------------------------------------------------------------

InletSpec inlet_spec(const py::dict& given) {
    InletSpec s;
    py::dict d(given.attr("copy")());
    if (d.contains("state")) {
        const auto w = d["state"].cast<std::array<double, 4>>();
        s.reservoir = false;
        s.fixed = mb::Prim{w[0], w[1], w[2], w[3]};
        d.attr("pop")("state");
    } else {
        for (const char* key : {"R", "P0", "T0"}) {
            if (!d.contains(key)) {
                throw py::value_error("inlet: {'state': (ρ, u_z, u_r, p)} ya da "
                                      "{'R', 'P0', 'T0'} gerekir");
            }
        }
        take(d, "R", s.R);
        take(d, "P0", s.P0);
        take(d, "T0", s.T0);
    }
    reject_unknown(d, "inlet");
    return s;
}

OutletBackflow parse_backflow(const std::string& s) {
    if (s == "impedance") return OutletBackflow::kImpedance;
    if (s == "far_field") return OutletBackflow::kFarField;
    throw py::value_error("outlet_backflow 'impedance' ya da 'far_field' olmalı; gelen '" + s +
                          "'");
}

// Tek durum: (ρ, u_z, u_r, p) → çıkış hayaleti (birim testi için).
std::array<double, 4> outlet_state_py(const std::array<double, 4>& w, const mb::Ambient& ambient,
                                      double nz, double nr, double gamma) {
    HRMA_FPE_SCOPE(guard, "solver_multiblock.outlet_state");
    mb::require_gamma(gamma);
    if (!mb::physical(w)) {
        throw std::invalid_argument("w fiziksel değil");
    }
    const std::array<double, 4> out = outlet_state(w, ambient.state, nz, nr, gamma);
    guard.finish();
    return out;
}

// Tek duvar bloksuz lülenin çıkış yüzü (birim testi için): durum, pay ve F(b).
py::dict outlet_pressure_face_py(const std::array<double, 4>& w, double pb, double T0, double R,
                                 double nz, double nr, double gamma) {
    HRMA_FPE_SCOPE(guard, "boundary.outlet_pressure_face");
    mb::require_gamma(gamma);
    if (!mb::physical(w) || !(pb > 0.0) || !(R > 0.0)) {
        throw std::invalid_argument("w, pb ya da R fiziksel değil");
    }
    const euler::OutletFace f = euler::outlet_pressure_face({w[0], w[1], w[2], w[3]}, nz, nr, pb,
                                                            T0, R, gamma, 0, 0);
    guard.finish();
    py::dict d;
    d["state"] = std::array<double, 4>{f.state.rho, f.state.uz, f.state.ur, f.state.p};
    d["weight"] = f.weight;
    return d;
}

class PyJetSolver {
public:
    PyJetSolver(const mb::MultiBlockDomain& domain, double gamma, const mb::Ambient& ambient,
                const py::dict& inlet, const std::string& band, const std::string& backflow)
        : kernel_(domain, JetConfig{gamma, ambient, inlet_spec(inlet), parse_backflow(backflow),
                                    parse_band(band)}) {}

    void set_state(const py::sequence& U, double time, long step, const py::object& mean,
                   double mean_weight) {
        const BusyLock lock(busy_);
        const std::vector<Array> u = blocks(U, "U");
        std::vector<Array> m;
        if (!mean.is_none()) {
            m = blocks(mean.cast<py::sequence>(), "mean_sum", kMeanFields);
        } else if (mean_weight != 0.0) {
            throw py::value_error("mean_weight yalnız mean_sum ile verilir");
        }
        kernel_.restart(time, step, mean_weight);
        for (std::size_t b = 0; b < kernel_.num_blocks(); ++b) {
            const std::size_t n = kernel_.ni(b) * kernel_.nj(b);
            to_soa(u[b].data(), n, kernel_.state(b).data());
            if (m.empty()) {
                kernel_.mean_buffer(b).assign(kMeanFields * n, 0.0);
            } else {
                to_soa(m[b].data(), n, kernel_.mean_buffer(b).data(), kMeanFields);
            }
        }
    }

    py::list state() {
        const BusyLock lock(busy_);
        py::list out;
        for (std::size_t b = 0; b < kernel_.num_blocks(); ++b) {
            out.append(to_aos(kernel_.state(b), kernel_.ni(b), kernel_.nj(b)));
        }
        return out;
    }
    py::list mean_sum() {
        const BusyLock lock(busy_);
        py::list out;
        for (std::size_t b = 0; b < kernel_.num_blocks(); ++b) {
            out.append(to_aos(kernel_.mean_sum(b), kernel_.ni(b), kernel_.nj(b), kMeanFields));
        }
        return out;
    }

    py::dict residual(bool second_order) {
        const BusyLock lock(busy_);
        if (!kernel_.loaded()) {
            throw std::logic_error("önce set_state çağrılmalı");
        }
        kernel_.residual(false, second_order);
        py::list rate;
        for (std::size_t b = 0; b < kernel_.num_blocks(); ++b) {
            rate.append(to_aos(kernel_.rate(b), kernel_.ni(b), kernel_.nj(b)));
        }
        py::dict d;
        d["rate"] = rate;
        d["flux_defect"] = kernel_.max_flux_defect();
        d["mass_in"] = kernel_.mass_flux_i(0, 0);
        d["mass_exit"] = kernel_.mass_flux_i(0, kernel_.ni(0));
        return d;
    }

    py::dict advance(double t_end, long max_steps, double cfl, std::optional<double> cfl_start,
                     long ramp_steps, long first_order_steps, std::optional<double> average_from,
                     const py::object& progress, double interval_s, double budget_s) {
        const BusyLock lock(busy_);
        MarchSettings s;
        s.t_end = t_end;
        s.max_steps = max_steps;
        s.cfl = cfl;
        s.cfl_start = cfl_start.value_or(cfl);
        s.ramp_steps = ramp_steps;
        s.first_order_steps = first_order_steps;
        if (average_from) {
            s.average_from = *average_from;
        }
        const RunControl control = make_control(progress, interval_s, budget_s);
        MarchReport r;
        {
            const py::gil_scoped_release release;
            r = kernel_.advance(s, control);
        }
        py::dict d;
        d["steps"] = r.steps;
        d["reason"] = r.reason;
        d["runtime_s"] = r.seconds;
        d["dt"] = r.dt_last;
        d["time"] = kernel_.time();
        d["total_steps"] = kernel_.step_count();
        d["mean_weight"] = kernel_.mean_weight();
        d["flux_defect"] = kernel_.max_flux_defect();
        return d;
    }

private:
    std::vector<Array> blocks(const py::sequence& seq, const char* name,
                              std::size_t nv = 4) const {
        if (py::len(seq) != kernel_.num_blocks()) {
            throw py::value_error(std::string(name) + ": blok başına bir dizi gerekir");
        }
        std::vector<Array> out;
        for (std::size_t b = 0; b < kernel_.num_blocks(); ++b) {
            out.push_back(checked(seq[b], {kernel_.ni(b), kernel_.nj(b), nv},
                                  std::string(name) + "[" + std::to_string(b) + "]"));
        }
        return out;
    }

    MultiBlockEuler kernel_;
    std::atomic_flag busy_ = ATOMIC_FLAG_INIT;
};

void bind_solver(py::module_& root) {
    py::module_ m = root.def_submodule(
        "solver", "Birleşik çözücüler: tek blok kararlı lüle; çok blok zaman doğru jet");
    py::class_<PyAxisymSolver>(m, "AxisymSolver")
        .def(py::init<const py::object&, double, double, double, double, std::optional<double>,
                      const std::string&, const std::string&, const py::object&, int,
                      const std::string&, const std::string&, std::optional<double>>(),
             py::arg("grid"), py::kw_only(), py::arg("gamma"), py::arg("R"), py::arg("P0"),
             py::arg("T0"), py::arg("Pb") = py::none(), py::arg("shock_band_flux") = "hllc",
             py::arg("outlet_subsonic_anchor") = "extrapolate", py::arg("viscous") = py::none(),
             // Sürücünün varsayılanı 2 (hrma/cfd/steady.py DEFAULT_BOUNDARY_ORDER ile aynı);
             // alt düzey EulerAxisym ve ViscousOperator 1'de kalır.
             py::arg("boundary_order") = 2, py::arg("limiter") = "minmod",
             py::arg("outlet_flux") = "riemann", py::arg("outlet_ambient_T0") = py::none())
        .def("residual", &PyAxisymSolver::residual, py::arg("U").noconvert(),
             py::arg("nu_tilde") = py::none())
        .def("sa_residual", &PyAxisymSolver::sa_residual, py::arg("U").noconvert(),
             py::arg("nu_tilde") = py::none())
        .def("sa_relax", &PyAxisymSolver::sa_relax, py::arg("U").noconvert(),
             py::arg("nu_tilde") = py::none(), py::kw_only(), py::arg("coupled") = py::dict())
        .def("solve", &PyAxisymSolver::solve, py::arg("U0").noconvert(), py::kw_only(),
             py::arg("options") = py::dict(), py::arg("coupled") = py::dict(),
             py::arg("nu_tilde") = py::none(), py::arg("progress") = py::none(),
             py::arg("progress_interval_s") = 0.25, py::arg("time_budget_s") = 0.0,
             py::arg("k") = py::none(), py::arg("omega") = py::none())
        .def("sst_residual", &PyAxisymSolver::sst_residual, py::arg("U").noconvert(),
             py::arg("k") = py::none(), py::arg("omega") = py::none());
    m.def("outlet_state", &outlet_state_py, py::arg("w"), py::arg("ambient"), py::arg("nz"),
          py::arg("nr"), py::arg("gamma"));
    m.def("outlet_pressure_face", &outlet_pressure_face_py, py::arg("w"), py::kw_only(),
          py::arg("pb"), py::arg("ambient_T0"), py::arg("R"), py::arg("nz") = 1.0,
          py::arg("nr") = 0.0, py::arg("gamma"));
    py::class_<PyJetSolver>(m, "JetSolver")
        .def(py::init<const mb::MultiBlockDomain&, double, const mb::Ambient&, const py::dict&,
                      const std::string&, const std::string&>(),
             py::arg("domain"), py::kw_only(), py::arg("gamma"), py::arg("ambient"),
             py::arg("inlet"), py::arg("shock_band_flux") = "hllc",
             py::arg("outlet_backflow") = "impedance")
        .def("set_state", &PyJetSolver::set_state, py::arg("U"), py::kw_only(),
             py::arg("time") = 0.0, py::arg("step") = 0, py::arg("mean_sum") = py::none(),
             py::arg("mean_weight") = 0.0)
        .def("state", &PyJetSolver::state)
        .def("mean_sum", &PyJetSolver::mean_sum)
        .def("residual", &PyJetSolver::residual, py::kw_only(), py::arg("second_order") = true)
        .def("advance", &PyJetSolver::advance, py::kw_only(), py::arg("t_end"),
             py::arg("max_steps"), py::arg("cfl"), py::arg("cfl_start") = py::none(),
             py::arg("ramp_steps") = 1, py::arg("first_order_steps") = 0,
             py::arg("average_from") = py::none(), py::arg("progress") = py::none(),
             py::arg("progress_interval_s") = 0.25, py::arg("time_budget_s") = 0.0);
}

}  // namespace

REGISTER_BINDINGS(bind_solver)
