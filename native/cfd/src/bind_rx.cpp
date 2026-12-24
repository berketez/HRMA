// bind_rx.cpp — çok türlü tepkimeli akış çözücüsünün Python bağlaması.
//
// DİZİ SÖZLEŞMESİ: U (ni, nj, 4) = [ρ, ρu_z, ρu_r, ρE], rhoY (ni, nj, ns);
// float64, C-bitişik (dönüştürülmez: TypeError). ρE OLUŞUM ENTALPİSİNİ içerir.
// Girdi dizileri değişmez. Yanlış şekil/parametre ValueError; fiziksel olmayan
// durum, bozuk kütle kesri ve kimya hatası adlı istisna (FloatingPointError'dan).
//
// İKİ ÖRNEK, tek şablon (PyRx<Gas, Reaction>):
//   RxTestSolver : SINAMA gazı (rx_testgas.hpp), `gas` ve `reaction` sözlükleri;
//   RxSolver     : gerçek kimya, `chemistry` = hrma_cfd_native.chem.Chemistry.
// Gerçek kimyada hücre tümleyicisinin toleransı BU nesneye aittir (varsayılan
// 1e-3 / 1e-9; YANMA_KIMYA ölçümü: tutuşma anı kaymıyor); paylaşılan Chemistry
// nesnesinin kendi seçenekleri okunmaz ve değişmez.

#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>
#include <pybind11/stl.h>

#include <atomic>
#include <cmath>
#include <cstddef>
#include <initializer_list>
#include <memory>
#include <optional>
#include <stdexcept>
#include <string>
#include <vector>

#include "axisym_view.hpp"
#include "chem_integrator.hpp"
#include "fpe.hpp"
#include "registry.hpp"
#include "rx_residual.hpp"
#include "rx_solver.hpp"
#include "rx_state.hpp"
#include "rx_testgas.hpp"
#include "span_checked.hpp"

HRMA_FENV_ACCESS_FILE

namespace py = pybind11;

namespace {

namespace rx = hrma::native::rx;
namespace chem = hrma::native::chem;
namespace axisym = hrma::native::axisym;
using hrma::native::span_checked;
using Array = py::array_t<double, py::array::c_style>;
using Loose = py::array_t<double, py::array::c_style | py::array::forcecast>;

void need_shape(const py::array& a, const char* name, std::initializer_list<std::size_t> want) {
    bool ok = static_cast<std::size_t>(a.ndim()) == want.size();
    std::string text = "(";
    int k = 0;
    for (const std::size_t w : want) {
        text += (k ? ", " : "") + std::to_string(w);
        ok = ok && static_cast<std::size_t>(a.shape(k)) == w;
        ++k;
    }
    if (!ok) {
        std::string got = "(";
        for (py::ssize_t d = 0; d < a.ndim(); ++d) got += (d ? ", " : "") + std::to_string(a.shape(d));
        throw std::invalid_argument(std::string("HRMA yanmalı akış: ") + name + " şekli " + got +
                                    "), beklenen " + text + ")");
    }
}

Array make(std::initializer_list<std::size_t> shape) {
    std::vector<py::ssize_t> s;
    for (const std::size_t n : shape) s.push_back(static_cast<py::ssize_t>(n));
    return Array(s);
}

Array from_vector(const std::vector<double>& v, std::initializer_list<std::size_t> shape) {
    Array a = make(shape);
    if (static_cast<std::size_t>(a.size()) != v.size()) {
        throw std::logic_error("HRMA yanmalı akış: iç dizi boyu tutarsız");
    }
    double* p = a.mutable_data();
    for (std::size_t k = 0; k < v.size(); ++k) p[k] = v[k];
    return a;
}

// Sözlükten okuma: bilinmeyen anahtar HATA (yazım yanlışı sessiz kalmaz).
class Options {
public:
    Options(const py::dict& d, const char* name, std::initializer_list<const char*> known)
        : d_(d), name_(name) {
        for (const auto& item : d) {
            const std::string key = py::cast<std::string>(item.first);
            bool ok = false;
            for (const char* k : known) ok = ok || key == k;
            if (!ok) throw std::invalid_argument("HRMA yanmalı akış: " + name_ + " içinde bilinmeyen anahtar '" + key + "'");
        }
    }
    bool has(const char* k) const { return d_.contains(k) && !d_[k].is_none(); }
    double number(const char* k, std::optional<double> fallback = std::nullopt) const {
        if (!has(k)) {
            if (fallback) return *fallback;
            throw std::invalid_argument("HRMA yanmalı akış: " + name_ + " için '" + k + "' gerekli");
        }
        return py::cast<double>(d_[k]);
    }
    std::string text(const char* k, const char* fallback) const {
        return has(k) ? py::cast<std::string>(d_[k]) : std::string(fallback);
    }
    std::vector<double> array(const char* k) const {
        if (!has(k)) return {};
        const Loose a = Loose::ensure(d_[k]);
        if (!a) throw py::type_error("HRMA yanmalı akış: '" + std::string(k) + "' sayı dizisi olmalı");
        return std::vector<double>(a.data(), a.data() + a.size());
    }

private:
    py::dict d_;
    std::string name_;
};

rx::InletSpec parse_inlet(const py::dict& d) {
    const Options o(d, "inlet", {"kind", "P0", "T0", "G", "T", "p", "uz", "Y"});
    rx::InletSpec s;
    const std::string k = o.text("kind", "");
    using K = rx::InletKind;
    if (k == "reservoir") {
        s.kind = K::kReservoir;
        s.P0 = o.number("P0");
        s.T0 = o.number("T0");
    } else if (k == "mass_flux") s.kind = K::kMassFlux;
    else if (k == "state") s.kind = K::kState;
    else if (k == "extrapolate") s.kind = K::kExtrapolate;
    else if (k == "wall") s.kind = K::kWall;
    else if (k == "periodic") s.kind = K::kPeriodic;
    else throw std::invalid_argument("HRMA yanmalı akış: bilinmeyen giriş türü '" + k + "'");
    s.G = o.array("G");
    s.T = o.array("T");
    s.p = o.array("p");
    s.uz = o.array("uz");
    s.Y = o.array("Y");
    return s;
}

rx::OutletSpec parse_outlet(const py::dict& d) {
    const Options o(d, "outlet", {"kind", "pb", "relax", "G", "T", "Y"});
    rx::OutletSpec s;
    const std::string k = o.text("kind", "");
    using K = rx::OutletKind;
    if (k == "extrapolate") s.kind = K::kExtrapolate;
    else if (k == "pressure") s.kind = K::kPressure;
    else if (k == "characteristic") s.kind = K::kCharacteristic;
    else if (k == "wall") s.kind = K::kWall;
    else if (k == "periodic") s.kind = K::kPeriodic;
    else if (k == "mass_flux") s.kind = K::kMassFlux;
    else throw std::invalid_argument("HRMA yanmalı akış: bilinmeyen çıkış türü '" + k + "'");
    if (s.kind == K::kPressure || s.kind == K::kCharacteristic) s.pb = o.number("pb");
    s.relax = o.number("relax", 1.0);
    s.G = o.array("G");
    s.T = o.array("T");
    s.Y = o.array("Y");
    return s;
}

rx::WallSpec parse_wall(const py::dict& d) {
    const Options o(d, "wall", {"kind", "T", "mdot", "Y", "pb", "relax"});
    rx::WallSpec s;
    const std::string k = o.text("kind", "slip");
    if (k != "slip" && k != "noslip" && k != "open") {
        throw std::invalid_argument("HRMA yanmalı akış: duvar 'slip', 'noslip' ya da 'open' olmalı");
    }
    s.open = k == "open";
    if (s.open) s.pb = o.number("pb");
    s.relax = o.number("relax", 1.0);
    s.noslip = k == "noslip";
    s.T = o.array("T");
    s.isothermal = !s.T.empty();
    s.mdot = o.array("mdot");
    s.blowing = !s.mdot.empty();
    s.Y = o.array("Y");
    return s;
}

rx::ConstCpGas parse_gas(const py::dict& d) {
    const Options o(d, "gas", {"names", "R", "cp", "cp1", "hf", "Sc", "mu0", "T_mu", "n", "Pr", "T_ref",
                               "T_min", "T_max"});
    const auto R = o.array("R"), cp = o.array("cp"), hf = o.array("hf");
    auto Sc = o.array("Sc");
    if (Sc.empty()) Sc.assign(R.size(), 1.0);
    auto cp1 = o.array("cp1");
    if (cp1.empty()) cp1.assign(R.size(), 0.0);
    std::vector<std::string> names;
    if (o.has("names")) names = py::cast<std::vector<std::string>>(d["names"]);
    if (names.empty())
        for (std::size_t s = 0; s < R.size(); ++s) names.push_back("tur" + std::to_string(s));
    if (cp.size() != R.size() || hf.size() != R.size() || Sc.size() != R.size() ||
        cp1.size() != R.size() || names.size() != R.size()) {
        throw std::invalid_argument("HRMA yanmalı akış: gas dizileri aynı boyda olmalı");
    }
    std::vector<rx::ConstCpGas::Species> sp;
    for (std::size_t s = 0; s < R.size(); ++s) sp.push_back({names[s], R[s], cp[s], hf[s], Sc[s], cp1[s]});
    return rx::ConstCpGas(std::move(sp),
                          {o.number("mu0", 0.0), o.number("T_mu", 300.0), o.number("n", 0.0),
                           o.number("Pr", 1.0)},
                          o.number("T_ref", 298.15), o.number("T_min", 1.0),
                          o.number("T_max", 20000.0));
}

// Tepkime var ya da yok: iki şablon örneği yerine tek sınıf.
class TestReaction {
public:
    void set(const rx::ConstCpGas* gas, const py::object& d) {
        if (d.is_none()) return;
        const Options o(py::cast<py::dict>(d), "reaction", {"nu", "order", "A", "Ta", "rtol", "max_steps"});
        rx::OneStepArrhenius::Config c;
        c.nu = o.array("nu");
        c.order = o.array("order");
        c.A = o.number("A");
        c.Ta = o.number("Ta");
        c.rtol = o.number("rtol", 1e-6);
        c.max_steps = static_cast<int>(o.number("max_steps", 100000.0));
        one_.emplace(gas, std::move(c));
    }
    bool active() const noexcept { return one_.has_value(); }
    void production_rates(double rho, double T, const double* Y, double* w) const {
        if (one_) one_->production_rates(rho, T, Y, w);
    }
    int advance(double rho, double e, double* Y, double& T, double dt) const {
        return one_ ? one_->advance(rho, e, Y, T, dt) : 0;
    }

private:
    std::optional<rx::OneStepArrhenius> one_;
};

class Busy {
public:
    explicit Busy(std::atomic_flag& f) : f_(f) {
        if (f_.test_and_set())
            throw std::runtime_error("HRMA yanmalı akış: aynı nesne iki iş parçacığından aynı anda kullanılamaz");
    }
    Busy(const Busy&) = delete;
    Busy& operator=(const Busy&) = delete;
    ~Busy() { f_.clear(); }

private:
    std::atomic_flag& f_;
};

// chem::Chemistry'nin akış tarafındaki yüzü: hücre başına adım ipucu ve CFD
// toleransı. Kayan nokta kapsamı çözücünündür (rx.advance); çağrı başına
// ayrıca açılmaz.
class ChemReaction {
public:
    ChemReaction(const chem::Chemistry* c, double rtol, double atol)
        : c_(c), integrator_(c->thermo, c->kinetics) {
        integrator_.options.rtol = rtol;
        integrator_.options.atol = atol;
    }
    void production_rates(double rho, double T, const double* Y, double* w) const {
        c_->production_rates(rho, T, Y, w);
    }
    int advance_hint(double rho, double e, double* Y, double& T, double dt, double& hint) const {
        const chem::AdvanceReport r = integrator_.advance(rho, e, Y, T, dt, hint);
        hint = r.last_step;
        return r.accepted + r.rejected;
    }

    // ẇ (kg/m³ s) ve J = ∂(ẇ_s/ρ)/∂Y_j; sabit p ve h:
    //   dC_i = C_i (dY_i/Y_i + dlnρ),  dlnρ = −dT/T − Σ R_j dY_j/R,  dT = −Σ h_j dY_j/c_p.
    // Yalnız nokta örtük sönüm içindir; kararlı çözüm J'ye bağlı değildir.
    void linearize(double rho, double T, const double* Y, double* w, double* J) const {
        chem::KineticsWork k;
        const int ns = c_->num_species();
        rates<true>(rho, T, Y, w, k);
        const double* const W = c_->thermo.weight();
        const double* const iW = c_->thermo.inv_weight();
        const double* const Rs = c_->thermo.species_gas_constant();
        double R = 0.0, cp = 0.0;
        for (int s = 0; s < ns; ++s) {
            R += Y[s] * Rs[s];
            cp += Y[s] * Rs[s] * k.cp_R[s];
        }
        double dT[chem::kMaxSpecies], dr[chem::kMaxSpecies];
        for (int j = 0; j < ns; ++j) {
            dT[j] = -k.h_RT[j] * Rs[j] * T / cp;
            dr[j] = -dT[j] / T - Rs[j] / R;
        }
        for (int s = 0; s < ns; ++s) {
            const double* const d = k.domega_dC + s * ns;
            double all = 0.0;
            for (int j = 0; j < ns; ++j) all += d[j] * k.C[j];
            const double fT = W[s] * k.domega_dT[s] / rho, fr = W[s] * all / rho;
            for (int j = 0; j < ns; ++j) {
                J[s * ns + j] = W[s] * d[j] * iW[j] + fT * dT[j] + fr * dr[j];
            }
        }
    }
    // Satır örtük adımın türevleri: J_Y = ∂ẇ_s/∂Y_j (sabit p, T), J_T = ∂ẇ_s/∂T
    // (sabit p). Sabit p'de dlnρ = −dT/T − Σ R_j dY_j/R; dC_i = C_i dlnρ + ρ dY_i/W_i.
    void linearize_full(double rho, double T, const double* Y, double* w, double* J,
                        double* JT) const {
        chem::KineticsWork k;
        const int ns = c_->num_species();
        rates<true>(rho, T, Y, w, k);
        const double* const W = c_->thermo.weight();
        const double* const iW = c_->thermo.inv_weight();
        const double* const Rs = c_->thermo.species_gas_constant();
        double R = 0.0;
        for (int s = 0; s < ns; ++s) R += Y[s] * Rs[s];
        for (int s = 0; s < ns; ++s) {
            const double* const d = k.domega_dC + s * ns;
            double all = 0.0;
            for (int j = 0; j < ns; ++j) all += d[j] * k.C[j];
            JT[s] = W[s] * (k.domega_dT[s] - all / T);
            for (int j = 0; j < ns; ++j) {
                J[s * ns + j] = W[s] * (d[j] * rho * iW[j] - all * Rs[j] / R);
            }
        }
    }
    void source(double rho, double T, const double* Y, double* w) const {
        chem::KineticsWork k;
        rates<false>(rho, T, Y, w, k);
    }
    static bool factor(double* a, int n, int* pivot) noexcept { return chem::lu_factor(a, n, n, pivot); }
    static void solve(const double* a, int n, const int* pivot, double* b) noexcept {
        chem::lu_solve(a, n, n, pivot, b);
    }

private:
    template <bool kJacobian>
    void rates(double rho, double T, const double* Y, double* w, chem::KineticsWork& k) const {
        c_->thermo.require_range(T);
        const int ns = c_->num_species();
        for (int s = 0; s < ns; ++s) k.C[s] = rho * Y[s] * c_->thermo.inv_weight()[s];
        if (!c_->kinetics.evaluate<kJacobian>(T, k)) {
            throw chem::ConvergenceError("hız sabiti temsil edilemiyor (üstel taşma), T = " +
                                         std::to_string(T) + " K");
        }
        for (int s = 0; s < ns; ++s) w[s] = c_->thermo.weight()[s] * k.omega[s];
    }

    const chem::Chemistry* c_;
    chem::Integrator integrator_;
};

template <class Gas, class Reaction>
class PyRx {
public:
    using Solver = rx::RxSolver<Gas, Reaction>;

    PyRx(const Array& face_i, const Array& face_j, const Array& volume, const Array& area_planar,
         const Array& Z, const Array& R, std::shared_ptr<const Gas> gas,
         std::unique_ptr<Reaction> reaction, const py::dict& inlet, const py::dict& outlet,
         const py::dict& wall, const rx::CoreConfig& cfg)
        : gas_(std::move(gas)), reaction_(std::move(reaction)) {
        if (volume.ndim() != 2) throw std::invalid_argument("HRMA yanmalı akış: volume (ni, nj) olmalı");
        const auto ni = static_cast<std::size_t>(volume.shape(0));
        const auto nj = static_cast<std::size_t>(volume.shape(1));
        need_shape(face_i, "face_i", {ni + 1, nj, 2});
        need_shape(face_j, "face_j", {ni, nj + 1, 2});
        need_shape(area_planar, "area_planar", {ni, nj});
        need_shape(Z, "Z", {ni + 1, nj + 1});
        need_shape(R, "R", {ni + 1, nj + 1});
        axisym::AxisymMeshView m = axisym::make_mesh_view(ni, nj, face_i.data(), face_j.data(),
                                                          volume.data(), area_planar.data());
        m.Z = axisym::Grid2<const double>(Z.data(), ni + 1, nj + 1);
        m.R = axisym::Grid2<const double>(R.data(), ni + 1, nj + 1);
        solver_ = std::make_unique<Solver>(m, gas_.get(), reaction_.get(), cfg, parse_inlet(inlet),
                                           parse_outlet(outlet), parse_wall(wall));
    }

    std::size_t ni() const { return solver_->core().ni(); }
    std::size_t nj() const { return solver_->core().nj(); }
    std::size_t ns() const { return solver_->core().ns(); }

    void set_mu_t(const Array& mu_t) {
        const Busy lock(busy_);
        need_shape(mu_t, "mu_t", {ni(), nj()});
        auto& v = solver_->core().mu_t();
        const double* p = mu_t.data();
        for (std::size_t k = 0; k < v.size(); ++k) {
            if (!std::isfinite(p[k]) || !(p[k] >= 0.0))
                throw std::invalid_argument("HRMA yanmalı akış: mu_t sonlu ve ≥ 0 olmalı");
        }
        for (std::size_t k = 0; k < v.size(); ++k) v[k] = p[k];
    }

    void set_nu_tilde(const Array& nt) {
        const Busy lock(busy_);
        need_shape(nt, "nu_tilde", {ni(), nj()});
        std::vector<double>* v = solver_->nu_tilde();
        if (v == nullptr) throw std::invalid_argument("HRMA yanmalı akış: nu_tilde yalnız turbulence='sa' ile");
        for (std::size_t k = 0; k < v->size(); ++k) {
            if (!std::isfinite(nt.data()[k]) || !(nt.data()[k] >= 0.0))
                throw std::invalid_argument("HRMA yanmalı akış: nu_tilde sonlu ve ≥ 0 olmalı");
        }
        for (std::size_t k = 0; k < v->size(); ++k) (*v)[k] = nt.data()[k];
    }

    // (p, T, u_z, u_r, Y) → (U, rhoY)
    py::tuple state(const Array& p, const Array& T, const Array& uz, const Array& ur,
                    const Array& Y) const {
        const std::size_t a = ni(), b = nj(), n = ns();
        need_shape(p, "p", {a, b});
        need_shape(T, "T", {a, b});
        need_shape(uz, "uz", {a, b});
        need_shape(ur, "ur", {a, b});
        need_shape(Y, "Y", {a, b, n});
        Array U = make({a, b, 4}), RY = make({a, b, n});
        double* u = U.mutable_data();
        double* ry = RY.mutable_data();
        for (std::size_t c = 0; c < a * b; ++c) {
            const double* y = Y.data() + c * n;
            double sum = 0.0;
            for (std::size_t s = 0; s < n; ++s) {
                if (!std::isfinite(y[s]) || !(y[s] >= 0.0)) rx::throw_species("başlangıç", c / b, c % b, static_cast<int>(s), y[s]);
                sum += y[s];
            }
            if (std::fabs(sum - 1.0) > 1e-12) rx::throw_species("başlangıç ΣY", c / b, c % b, -1, sum);
            const double pp = p.data()[c], tt = T.data()[c];
            if (!std::isfinite(pp) || !std::isfinite(tt) || !(pp > 0.0) || !(tt > 0.0))
                rx::throw_state("başlangıç", c / b, c % b, std::nan(""), pp, tt);
            const double r = gas_->gas_constant(y);
            const double rho = pp / (r * tt);
            const double z = uz.data()[c], q = ur.data()[c];
            u[4 * c] = rho;
            u[4 * c + 1] = rho * z;
            u[4 * c + 2] = rho * q;
            u[4 * c + 3] = rho * (gas_->enthalpy(tt, y) - r * tt) + 0.5 * rho * (z * z + q * q);
            for (std::size_t s = 0; s < n; ++s) ry[c * n + s] = rho * y[s];
        }
        return py::make_tuple(U, RY);
    }

    py::dict primitives(const Array& U, const Array& rhoY) {
        const Busy lock(busy_);
        load(U, rhoY);
        auto& core = solver_->core();
        core.load(span_checked<const double>(solver_->cons().data(), solver_->cons().size()),
                  "ilkel dönüşüm");
        Array rho = make({ni(), nj()}), uz = make({ni(), nj()}), ur = make({ni(), nj()});
        Array p = make({ni(), nj()}), T = make({ni(), nj()}), g = make({ni(), nj()});
        Array Y = make({ni(), nj(), ns()});
        for (std::size_t i = 0; i < ni(); ++i)
            for (std::size_t j = 0; j < nj(); ++j) {
                const std::size_t c = i * nj() + j;
                const rx::CellPrim& w = core.cell(i, j);
                rho.mutable_data()[c] = w.rho;
                uz.mutable_data()[c] = w.uz;
                ur.mutable_data()[c] = w.ur;
                p.mutable_data()[c] = w.p;
                T.mutable_data()[c] = w.T;
                g.mutable_data()[c] = w.gamma;
                for (std::size_t s = 0; s < ns(); ++s) Y.mutable_data()[c * ns() + s] = core.cell_y(i, j)[s];
            }
        py::dict d;
        d["rho"] = rho;
        d["uz"] = uz;
        d["ur"] = ur;
        d["p"] = p;
        d["T"] = T;
        d["gamma"] = g;
        d["Y"] = Y;
        return d;
    }

    py::dict residual(const Array& U, const Array& rhoY) {
        const Busy lock(busy_);
        load(U, rhoY);
        {
            const py::gil_scoped_release release;
            solver_->residual();
        }
        py::dict d = split(solver_->rate(), "dU", "drhoY");
        add_diagnostics(d);
        if (solver_->core().config().viscous) {
            const std::size_t nq = rx::kGradFlow + ns();
            d["diffusive_i"] = from_vector(solver_->core().diffusive_i(), {ni() + 1, nj(), nq});
            d["diffusive_j"] = from_vector(solver_->core().diffusive_j(), {ni(), nj() + 1, nq});
        }
        return d;
    }

    Array local_dt(const Array& U, const Array& rhoY, double cfl) {
        const Busy lock(busy_);
        if (!std::isfinite(cfl) || !(cfl > 0.0)) throw std::invalid_argument("HRMA yanmalı akış: cfl > 0 olmalı");
        load(U, rhoY);
        solver_->local_dt(cfl);
        return from_vector(solver_->dt(), {ni(), nj()});
    }

    Array production(const Array& U, const Array& rhoY) {
        const Busy lock(busy_);
        load(U, rhoY);
        Array out = make({ni(), nj(), ns()});
        solver_->production(span_checked<double>(out.mutable_data(), static_cast<std::size_t>(out.size())));
        return out;
    }

    py::dict advance(const Array& U, const Array& rhoY, const rx::AdvanceSettings& s) {
        const Busy lock(busy_);
        load(U, rhoY);
        rx::AdvanceResult r;
        {
            const py::gil_scoped_release release;
            r = solver_->advance(s);
        }
        py::dict d = split(solver_->cons(), "U", "rhoY");
        d["steps"] = r.steps;
        d["time"] = r.time;
        d["reached_t_end"] = r.reached_t_end;
        d["converged"] = r.converged;
        d["max_sum_y_error"] = r.max_sum_y_error;
        d["clipped_y"] = r.clipped;
        d["chemistry_steps"] = r.chemistry_steps;
        d["rho_change"] = from_vector(r.rho_change, {r.rho_change.size()});
        d["energy_change"] = from_vector(r.energy_change, {r.energy_change.size()});
        d["species_change"] = from_vector(r.species_change, {r.species_change.size()});
        add_diagnostics(d);
        return d;
    }

    py::dict steady(const Array& U, const Array& rhoY, const rx::SteadySettings& s) {
        const Busy lock(busy_);
        load(U, rhoY);
        rx::SteadyResult r;
        {
            const py::gil_scoped_release release;
            r = solver_->steady(s);
        }
        py::dict d = split(solver_->cons(), "U", "rhoY");
        d["steps"] = r.steps;
        d["converged"] = r.converged;
        d["clipped_y"] = r.clipped;
        d["explosive_cells"] = r.explosive;
        d["lowest_y"] = r.lowest_y;
        d["limited_cells"] = r.limited;
        d["cfl"] = r.cfl;
        d["rejected_steps"] = r.rejected;
        d["rho_residual"] = from_vector(r.rho_residual, {r.rho_residual.size()});
        d["energy_residual"] = from_vector(r.energy_residual, {r.energy_residual.size()});
        d["species_residual"] = from_vector(r.species_residual, {r.species_residual.size()});
        d["mu_t"] = from_vector(solver_->core().mu_t(), {ni(), nj()});
        if (const auto* nt = solver_->nu_tilde()) {
            d["nu_tilde"] = from_vector(*nt, {ni(), nj()});
            d["nu_tilde_change"] = solver_->sa_change();
        }
        add_diagnostics(d);
        return d;
    }

    py::tuple line_blocks(const Array& U, const Array& rhoY, bool chemistry) {
        const Busy lock(busy_);
        load(U, rhoY);
        std::vector<double> diag, links;
        solver_->line_blocks(chemistry, diag, links);
        const std::size_t n = 4 + ns(), cells = ni() * nj();
        return py::make_tuple(from_vector(diag, {cells, n, n}), from_vector(links, {4, cells, n, n}));
    }

    void set_threads(int n) {
        const Busy lock(busy_);
        solver_->core().set_threads(n);
    }
    int threads() const { return solver_->core().threads(); }

    void set_blowing(const std::vector<double>& mdot) {
        const Busy lock(busy_);
        solver_->core().set_blowing(mdot);
    }

private:
    void load(const Array& U, const Array& rhoY) {
        need_shape(U, "U", {ni(), nj(), 4});
        need_shape(rhoY, "rhoY", {ni(), nj(), ns()});
        const std::size_t nv = 4 + ns();
        solver_->core().forget_temperature();
        auto& c = solver_->cons();
        for (std::size_t k = 0; k < ni() * nj(); ++k) {
            for (std::size_t v = 0; v < 4; ++v) c[k * nv + v] = U.data()[4 * k + v];
            for (std::size_t s = 0; s < ns(); ++s) c[k * nv + 4 + s] = rhoY.data()[ns() * k + s];
        }
    }
    py::dict split(const std::vector<double>& a, const char* flow, const char* species) const {
        const std::size_t nv = 4 + ns();
        Array U = make({ni(), nj(), 4}), RY = make({ni(), nj(), ns()});
        for (std::size_t k = 0; k < ni() * nj(); ++k) {
            for (std::size_t v = 0; v < 4; ++v) U.mutable_data()[4 * k + v] = a[k * nv + v];
            for (std::size_t s = 0; s < ns(); ++s) RY.mutable_data()[ns() * k + s] = a[k * nv + 4 + s];
        }
        py::dict d;
        d[flow] = U;
        d[species] = RY;
        return d;
    }
    // Sınır bütçesi ve duvar istasyonları (advance: son adımın iki aşama ortalaması).
    void add_diagnostics(py::dict& d) const {
        const char* names[3] = {"flux_in", "flux_out", "flux_wall"};
        const std::vector<double>& all = solver_->core().budget();
        const auto nv = static_cast<std::ptrdiff_t>(4 + ns());
        for (std::ptrdiff_t side = 0; side < 3; ++side) {
            const std::vector<double> f(all.begin() + side * nv, all.begin() + (side + 1) * nv);
            d[names[side]] = from_vector(f, {f.size()});
        }
        const auto& st = solver_->core().wall_stations();
        std::vector<double> tau, q, Tw, pw, vw;
        for (const auto& s : st) {
            tau.push_back(s.tau);
            q.push_back(s.q);
            Tw.push_back(s.T_w);
            pw.push_back(s.p_w);
            vw.push_back(s.v_w);
        }
        py::dict w;
        w["tau_Pa"] = from_vector(tau, {ni()});
        w["q_W_m2"] = from_vector(q, {ni()});
        w["T_K"] = from_vector(Tw, {ni()});
        w["p_Pa"] = from_vector(pw, {ni()});
        w["v_blow_m_s"] = from_vector(vw, {ni()});
        w["Y"] = from_vector(solver_->core().wall_composition(), {ni(), ns()});
        d["wall"] = w;
    }

    std::shared_ptr<const Gas> gas_;
    std::unique_ptr<Reaction> reaction_;
    std::unique_ptr<Solver> solver_;
    std::atomic_flag busy_ = ATOMIC_FLAG_INIT;
};

int guarded_chemistry(const rx::ConstCpGas& g, const TestReaction& r, double rho, double* Y,
                      double& T, double dt) {
    HRMA_FPE_SCOPE(guard, "rx.test_advance");
    const double e = g.enthalpy(T, Y) - g.gas_constant(Y) * T;
    const int n = r.advance(rho, e, Y, T, dt);
    guard.finish();
    return n;
}

// Tek hücrede sabit (ρ, e) kimyası: tümleyicinin kendi testi için.
py::tuple test_advance(const py::dict& gas, const py::dict& reaction, double rho, double T,
                       std::vector<double> Y, double dt) {
    const rx::ConstCpGas g = parse_gas(gas);
    TestReaction r;
    r.set(&g, reaction);
    if (Y.size() != static_cast<std::size_t>(g.num_species()))
        throw std::invalid_argument("HRMA yanmalı akış: Y tür sayısında olmalı");
    const int n = guarded_chemistry(g, r, rho, Y.data(), T, dt);
    return py::make_tuple(T, Y, n);
}

using TestSolver = PyRx<rx::ConstCpGas, TestReaction>;
using RealSolver = PyRx<chem::Chemistry, ChemReaction>;

rx::CoreConfig parse_config(const std::string& flux_form, bool second_order, bool shock_sensor,
                            bool low_mach_fix, bool viscous, double Pr_t, double Sc_t,
                            double u_ref, const std::string& turbulence, const std::string& limiter,
                            double sa_inlet_ratio) {
    rx::CoreConfig c;
    if (limiter != "minmod" && limiter != "van_albada" && limiter != "sharp_contact") {
        throw std::invalid_argument("HRMA yanmalı akış: limiter 'minmod', 'van_albada' ya da "
                                    "'sharp_contact' olmalı");
    }
    c.sharp_contact = limiter == "sharp_contact";
    c.van_albada = limiter == "van_albada";
    c.u_ref = u_ref;
    if (turbulence == "mixing_length" || turbulence == "mixing_length_bl" ||
        turbulence == "mixing_length_bl_curv" || turbulence == "mixing_length_bl_p0") {
        c.turbulence.mixing_length = true;
        c.turbulence.outer_layer = turbulence != "mixing_length";
        c.turbulence.total_pressure = turbulence == "mixing_length_bl_p0";
        c.turbulence.curvature = turbulence == "mixing_length_bl_curv";
    } else if (turbulence == "sa") {
        c.turbulence.spalart_allmaras = true;
        c.turbulence.inlet_ratio = sa_inlet_ratio;
    } else if (turbulence != "none") {
        throw std::invalid_argument("HRMA yanmalı akış: turbulence 'none', 'mixing_length', "
                                    "'mixing_length_bl', 'mixing_length_bl_curv' ya da "
                                    "'mixing_length_bl_p0' ya da 'sa' olmalı");
    }
    if (flux_form == "double_flux") c.flux_form = rx::FluxForm::kDoubleFlux;
    else if (flux_form == "conservative") c.flux_form = rx::FluxForm::kConservative;
    else if (flux_form == "ausm_up") c.flux_form = rx::FluxForm::kAusmUp;
    else throw std::invalid_argument("HRMA yanmalı akış: flux_form 'double_flux', 'conservative' ya da 'ausm_up' olmalı");
    c.second_order = second_order;
    c.shock_sensor = shock_sensor;
    c.low_mach_fix = low_mach_fix;
    c.viscous = viscous;
    c.turb.Pr_t = Pr_t;
    c.turb.Sc_t = Sc_t;
    return c;
}

template <class S>
void bind_methods(py::class_<S>& cls) {
    cls.def_property_readonly("ni", &S::ni)
        .def_property_readonly("nj", &S::nj)
        .def_property_readonly("ns", &S::ns)
        .def("set_mu_t", &S::set_mu_t, py::arg("mu_t").noconvert())
        .def("set_nu_tilde", &S::set_nu_tilde, py::arg("nu_tilde").noconvert(), "Spalart–Allmaras alanı (m²/s)")
        .def("state", &S::state, py::arg("p").noconvert(), py::arg("T").noconvert(),
             py::arg("uz").noconvert(), py::arg("ur").noconvert(), py::arg("Y").noconvert(),
             "(p, T, u_z, u_r, Y) → (U, rhoY)")
        .def("primitives", &S::primitives, py::arg("U").noconvert(), py::arg("rhoY").noconvert())
        .def("residual", &S::residual, py::arg("U").noconvert(), py::arg("rhoY").noconvert())
        .def("local_dt", &S::local_dt, py::arg("U").noconvert(), py::arg("rhoY").noconvert(), py::arg("cfl"))
        .def("production", &S::production, py::arg("U").noconvert(), py::arg("rhoY").noconvert())
        .def("advance",
             [](S& self, const Array& U, const Array& rhoY, std::size_t max_steps,
                double cfl, std::optional<double> cfl_start, std::size_t ramp_steps,
                std::size_t step_offset, bool global_dt, std::optional<double> t_end,
                bool chemistry, double tol, double rho_scale, double energy_scale) {
                 rx::AdvanceSettings s;
                 s.max_steps = max_steps;
                 s.cfl_max = cfl;
                 s.cfl_start = cfl_start.value_or(cfl);
                 s.ramp_steps = ramp_steps;
                 s.step_offset = step_offset;
                 s.global_dt = global_dt;
                 if (t_end) {
                     if (!std::isfinite(*t_end) || !(*t_end >= 0.0))
                         throw std::invalid_argument("HRMA yanmalı akış: t_end sonlu ve ≥ 0 olmalı");
                     s.t_end = *t_end;
                 }
                 s.chemistry = chemistry;
                 s.tol = tol;
                 s.rho_scale = rho_scale;
                 s.energy_scale = energy_scale;
                 return self.advance(U, rhoY, s);
             },
             py::arg("U").noconvert(), py::arg("rhoY").noconvert(), py::arg("max_steps"),
             py::kw_only(), py::arg("cfl") = 0.4, py::arg("cfl_start") = py::none(),
             py::arg("ramp_steps") = 1, py::arg("step_offset") = 0, py::arg("global_dt") = false,
             py::arg("t_end") = py::none(), py::arg("chemistry") = true, py::arg("tol") = 0.0,
             py::arg("rho_scale") = 1.0, py::arg("energy_scale") = 1.0,
             "Strang bölmeli SSP-RK2 ilerletme (GIL serbest); uzun koşumu dilimleyin.")
        .def("line_blocks", &S::line_blocks, py::arg("U").noconvert(), py::arg("rhoY").noconvert(),
             py::arg("chemistry") = true, "Satır örtük adımın blokları (sınama): (köşegen, komşular)")
        .def("set_threads", &S::set_threads, py::arg("n"),
             "Hücre ve yüz döngülerini n iş parçacığına böler (1–16); sonuç n'den bağımsızdır.")
        .def_property_readonly("threads", &S::threads)
        .def("set_blowing", &S::set_blowing, py::arg("mdot"), "Üfleme akısını (ni, kg/m² s) değiştirir")
        .def("steady",
             [](S& self, const Array& U, const Array& rhoY, std::size_t max_steps, double cfl,
                std::optional<double> cfl_start, std::size_t ramp_steps, std::size_t step_offset,
                bool precondition, bool chemistry, std::size_t jacobian_interval, double tol,
                double rho_scale, double energy_scale, double max_change, double precond_factor,
                bool freeze_diffusion, double sa_cfl, const std::string& implicit, std::size_t sweeps, bool adaptive,
                double mu_t_relax) {
                 rx::SteadySettings s;
                 if (implicit != "none" && implicit != "radial_line") {
                     throw std::invalid_argument("HRMA yanmalı akış: implicit 'none' ya da 'radial_line' olmalı");
                 }
                 s.line_implicit = implicit == "radial_line";
                 if (!std::isfinite(sa_cfl) || !(sa_cfl > 0.0)) throw std::invalid_argument("HRMA yanmalı akış: sa_cfl > 0 olmalı");
                 s.sa_cfl = sa_cfl;
                 s.sweeps = sweeps;
                 s.adaptive = adaptive;
                 s.mu_t_relax = mu_t_relax;
                 s.max_steps = max_steps;
                 s.cfl_max = cfl;
                 s.cfl_start = cfl_start.value_or(cfl);
                 s.ramp_steps = ramp_steps;
                 s.step_offset = step_offset;
                 s.precondition = precondition;
                 s.chemistry = chemistry;
                 s.jacobian_interval = jacobian_interval;
                 s.tol = tol;
                 s.rho_scale = rho_scale;
                 s.energy_scale = energy_scale;
                 s.max_change = max_change;
                 s.precond_factor = precond_factor;
                 s.freeze_diffusion = freeze_diffusion;
                 return self.steady(U, rhoY, s);
             },
             py::arg("U").noconvert(), py::arg("rhoY").noconvert(), py::arg("max_steps"),
             py::kw_only(), py::arg("cfl") = 0.6, py::arg("cfl_start") = py::none(),
             py::arg("ramp_steps") = 1, py::arg("step_offset") = 0, py::arg("precondition") = false,
             py::arg("chemistry") = true, py::arg("jacobian_interval") = 1, py::arg("tol") = 0.0,
             py::arg("rho_scale") = 1.0, py::arg("energy_scale") = 1.0, py::arg("max_change") = 0.1,
             py::arg("precond_factor") = 1.0, py::arg("freeze_diffusion") = false,
             py::arg("sa_cfl") = 1.0, py::arg("implicit") = "none", py::arg("sweeps") = 2, py::arg("adaptive") = false, py::arg("mu_t_relax") = 0.3,
             "Sözde zamanlı kararlı ilerletme (nokta örtük kimya, isteğe bağlı ön koşullama).");
}

void bind_rx(py::module_& m) {
    py::register_local_exception<rx::NonPhysicalState>(m, "RxNonPhysicalStateError", PyExc_FloatingPointError);
    py::register_local_exception<rx::SpeciesError>(m, "RxSpeciesError", PyExc_FloatingPointError);
    py::register_local_exception<rx::ChemistryError>(m, "RxChemistryError", PyExc_FloatingPointError);
    m.def("rx_test_reaction_advance", &test_advance, py::arg("gas"), py::arg("reaction"),
          py::arg("rho"), py::arg("T"), py::arg("Y"), py::arg("dt"));

    py::class_<TestSolver> test(m, "RxTestSolver", py::module_local(),
                                "Çok türlü tepkimeli 2B eksenel simetrik çözücü, SINAMA gazıyla "
                                "(sabit cp, tek adımlı Arrhenius).");
    test.def(py::init([](const Array& face_i, const Array& face_j, const Array& volume,
                         const Array& area_planar, const Array& Z, const Array& R,
                         const py::dict& gas, const py::object& reaction, const py::dict& inlet,
                         const py::dict& outlet, const py::dict& wall, const std::string& flux_form,
                         bool second_order, bool shock_sensor, bool low_mach_fix, bool viscous,
                         double Pr_t, double Sc_t, double u_ref, const std::string& turbulence,
                         const std::string& limiter, double sa_inlet_ratio) {
                 auto g = std::make_shared<const rx::ConstCpGas>(parse_gas(gas));
                 auto r = std::make_unique<TestReaction>();
                 r->set(g.get(), reaction);
                 return new TestSolver(face_i, face_j, volume, area_planar, Z, R, std::move(g),
                                       std::move(r), inlet, outlet, wall,
                                       parse_config(flux_form, second_order, shock_sensor,
                                                    low_mach_fix, viscous, Pr_t, Sc_t, u_ref, turbulence, limiter, sa_inlet_ratio));
             }),
             py::arg("face_i").noconvert(), py::arg("face_j").noconvert(),
             py::arg("volume").noconvert(), py::arg("area_planar").noconvert(),
             py::arg("Z").noconvert(), py::arg("R").noconvert(), py::kw_only(), py::arg("gas"),
             py::arg("reaction") = py::none(), py::arg("inlet"), py::arg("outlet"),
             py::arg("wall") = py::dict(), py::arg("flux_form") = "double_flux",
             py::arg("second_order") = true, py::arg("shock_sensor") = true,
             py::arg("low_mach_fix") = false, py::arg("viscous") = false, py::arg("Pr_t") = 0.9,
             py::arg("Sc_t") = 0.9, py::arg("u_ref") = 0.0, py::arg("turbulence") = "none",
             py::arg("limiter") = "minmod", py::arg("sa_inlet_ratio") = 3.0);
    bind_methods(test);

    py::class_<RealSolver> real(m, "RxSolver", py::module_local(),
                                "Çok türlü tepkimeli 2B eksenel simetrik çözücü, gerçek kimyayla "
                                "(hrma_cfd_native.chem.Chemistry).");
    real.def(py::init([](const Array& face_i, const Array& face_j, const Array& volume,
                         const Array& area_planar, const Array& Z, const Array& R,
                         const chem::Chemistry& chemistry, const py::dict& inlet,
                         const py::dict& outlet, const py::dict& wall, const std::string& flux_form,
                         bool second_order, bool shock_sensor, bool low_mach_fix, bool viscous,
                         double Pr_t, double Sc_t, double u_ref, const std::string& turbulence,
                         const std::string& limiter, double sa_inlet_ratio, double rtol, double atol) {
                 if (viscous && !chemistry.transport_model.available()) {
                     throw std::invalid_argument(
                         "HRMA yanmalı akış: viskoz koşu taşınım verisi ister, mekanizmada yok");
                 }
                 if (!std::isfinite(rtol) || !std::isfinite(atol) || !(rtol > 0.0) || !(atol > 0.0)) {
                     throw std::invalid_argument("HRMA yanmalı akış: rtol ve atol pozitif olmalı");
                 }
                 // Sahiplik Python'dadır (keep_alive); shared_ptr burada silmez.
                 std::shared_ptr<const chem::Chemistry> g(&chemistry, [](const chem::Chemistry*) {});
                 auto r = std::make_unique<ChemReaction>(&chemistry, rtol, atol);
                 return new RealSolver(face_i, face_j, volume, area_planar, Z, R, std::move(g),
                                       std::move(r), inlet, outlet, wall,
                                       parse_config(flux_form, second_order, shock_sensor,
                                                    low_mach_fix, viscous, Pr_t, Sc_t, u_ref, turbulence, limiter, sa_inlet_ratio));
             }),
             py::keep_alive<1, 8>(), py::arg("face_i").noconvert(), py::arg("face_j").noconvert(),
             py::arg("volume").noconvert(), py::arg("area_planar").noconvert(),
             py::arg("Z").noconvert(), py::arg("R").noconvert(), py::kw_only(),
             py::arg("chemistry"), py::arg("inlet"), py::arg("outlet"),
             py::arg("wall") = py::dict(), py::arg("flux_form") = "double_flux",
             py::arg("second_order") = true, py::arg("shock_sensor") = true,
             py::arg("low_mach_fix") = false, py::arg("viscous") = false, py::arg("Pr_t") = 0.9,
             py::arg("Sc_t") = 0.9, py::arg("u_ref") = 0.0, py::arg("turbulence") = "none",
             py::arg("limiter") = "minmod", py::arg("sa_inlet_ratio") = 3.0,
             py::arg("rtol") = 1.0e-3, py::arg("atol") = 1.0e-9);
    bind_methods(real);
}

}  // namespace

REGISTER_BINDINGS(bind_rx)
