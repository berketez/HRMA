// solver_axisym.hpp — TEK BLOK eksenel simetrik lüle çözücüsü (3.1 SÜRÜCÜ).
//
// Dört kulvarı birleştirir; kendi akı/kapanış formülü YOKTUR:
//   kalıntı  R(U) = euler_residual.hpp [+ viscous_flux.hpp (μ_t: sa_neg.hpp)]
//   ilerletme = krylov.hpp (Newton–Krylov ya da iki yönlü satır örtük)
//   hüküm     = steady_control.hpp (kalıntı + debi bandı + boğaz Mach bandı)
// Döngünün tamamı C++'tadır; Python yalnız girdi verir ve sonucu alır.
//
// KÂHİN: hrma/cfd/steady.py (`_viskoz_kalinti`, `_sinir_primitifleri`,
// `_sa_initial_state`, `_sa_update`, `viscous_local_dt`). Viskoz koşuda sınır
// yüzü ilkelleri Euler kalıntısının KENDİ sınır durumlarıdır (boundary.hpp
// inlet_state; çıkışta steady.py ile aynı kural).
//
// TÜRBÜLANS AYRIKTIR (segregated): her dış çevrimde ν̃ donmuş ortalama akışta
// birkaç satır örtük adım atar, sonra ortalama akış donmuş μ_t ile birkaç
// Newton adımı atar. Yakınsama hükmü ÇİFTLİ durumdadır: yeni μ_t ile yeniden
// ölçülen ortalama akış kalıntısı VE SA kalıntısı hedefin altında, izlenen
// büyüklükler son `settle_window` çevrimde bağıl bantta.
//
// SST-2003m (sst_transport.hpp) AYNI ayrık çevrimi kullanır; iki farkla:
//   * μ_t gerilmeye (S) de bağlıdır: her çevrim başında güncel U'nun S'siyle
//     yenilenir ve ortalama akış kalıntısı yeni μ_t ile yeniden ölçülür;
//   * k ve ω'nın ölçekli kalıntısı yıkım terimine göredir (sst_residual_norm);
//     hüküm ikisinin büyüğüne bakar.
//
// KESME (iptal, süre bütçesi): kalıntı çağrısı başına denetlenir. Newton
// sürücüsü U'yu yalnız KABUL EDİLEN adımda değiştirdiği için kesilen koşunun
// döndürdüğü alan son kabul edilmiş, fiziksel durumdur; hüküm adıyla döner.
#pragma once

#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstddef>
#include <functional>
#include <limits>
#include <memory>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include "anderson.hpp"
#include "axisym_view.hpp"
#include "boundary.hpp"
#include "euler_residual.hpp"
#include "fpe.hpp"
#include "krylov.hpp"
#include "line_implicit.hpp"
#include "par.hpp"
#include "sa_neg.hpp"
#include "span_checked.hpp"
#include "sst_transport.hpp"
#include "steady_control.hpp"
#include "transport.hpp"
#include "viscous_flux.hpp"
#include "wall_distance.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::solver {

// --- koşu denetimi (iki çözücü de kullanır) ---------------------------------

struct RunProgress {
    long evaluations = 0;      // kalıntı çağrısı (kararlı) ya da adım (zaman doğru)
    double residual = 0.0;     // son yoğunluk kalıntısı (kararlı); zaman doğruda 0
    double time = 0.0;         // fiziksel zaman [s] (zaman doğru); kararlıda 0
    double elapsed_s = 0.0;    // duvar saati
};

struct RunControl {
    // false → iptal. Boşsa çağrılmaz. GIL ve istisna çağıranın işidir.
    std::function<bool(const RunProgress&)> progress;
    double interval_s = 0.25;
    double time_budget_s = 0.0;  // 0 → sınırsız

    void validate() const {
        if (!std::isfinite(interval_s) || interval_s < 0.0 || !std::isfinite(time_budget_s) ||
            time_budget_s < 0.0) {
            throw std::invalid_argument(
                "progress_interval_s ve time_budget_s sonlu ve >= 0 olmalı");
        }
    }
};

enum class Interruption { kNone, kCancelled, kTimeBudget };

inline const char* interruption_name(Interruption k) noexcept {
    switch (k) {
        case Interruption::kNone: return "none";
        case Interruption::kCancelled: return "cancelled";
        case Interruption::kTimeBudget: return "time_budget";
    }
    return "unknown";
}

class RunClock {
public:
    explicit RunClock(const RunControl& c) : control_(c), start_(Clock::now()), last_(start_) {
        control_.validate();
    }
    double elapsed() const {
        return std::chrono::duration<double>(Clock::now() - start_).count();
    }
    // Kesme isteniyorsa nedeni döner. Maliyet: çağrı başına bir saat okuması.
    Interruption poll(RunProgress p) {
        const auto now = Clock::now();
        p.elapsed_s = std::chrono::duration<double>(now - start_).count();
        if (control_.time_budget_s > 0.0 && p.elapsed_s >= control_.time_budget_s) {
            return Interruption::kTimeBudget;
        }
        if (control_.progress &&
            std::chrono::duration<double>(now - last_).count() >= control_.interval_s) {
            last_ = now;
            if (!control_.progress(p)) {
                return Interruption::kCancelled;
            }
        }
        return Interruption::kNone;
    }

private:
    using Clock = std::chrono::steady_clock;
    RunControl control_;
    Clock::time_point start_;
    Clock::time_point last_;
};

// --- viskoz / türbülans ayarları --------------------------------------------

struct ViscousSettings {
    viscous::GasTransport transport;
    viscous::WallThermal wall = viscous::WallThermal::adiabatic;
    std::vector<double> T_wall;     // ni; yalnız izotermal
    bool accelerated = false;       // kâhin süpürmesi varsayılan (viskoz rapor)
    bool turbulent = false;
    viscous::SaScheme sa_scheme = viscous::SaScheme::upwind1;
    double sa_freestream_ratio = viscous::sa::chi_free_lo;
    double sa_nu_tilde_inf = 0.0;   // > 0: ν̃_∞ doğrudan [m²/s]; 0: girişten ölçülür
    double c_visc = 0.0;            // Δt'nin viskoz katsayısı; > 0 ZORUNLU (çağıran verir)
    bool sst = false;               // turbulent iken: SA yerine SST-2003m
    viscous::SaScheme sst_scheme = viscous::SaScheme::upwind1;
    double sst_k_inf = 0.0;         // giriş/serbest akım k [m²/s²], > 0 (varsayılan yok)
    double sst_omega_inf = 0.0;     // giriş/serbest akım ω [1/s], > 0 (varsayılan yok)
};

// Dış (ayrık) çevrim ayarları — ALGORİTMA ayarı, kökü değiştirmez. sa_* adları
// iki türbülans modelinde de geçerlidir (SST'de k ve ω'nın adımı ve hedefi).
struct CoupledOptions {
    long max_cycles = 200;
    long sa_steps = 20;           // çevrim başına ν̃ satır örtük adımı
    long mean_steps = 5;          // çevrim başına ortalama akış Newton adımı
    double sa_cfl = 1.0;
    double tol_sa = 1.0e-8;
    int sst_sweeps = 2;           // türbülans satır Gauss–Seidel çevrimi (SST; SA'da yalnız 'sweep')
    // SA adımı: 'line' kâhinin satır örtük adımı (i yönü yalnız köşegende, difüzyon
    // katsayısının ve yoğunluk/c_b2 terimlerinin türevi açık); 'sweep' hepsi örtük
    // (sa_neg.hpp sa_sweep_implicit_delta). Kök aynıdır.
    bool sa_sweep = false;
    // Dış çevrimin Anderson hızlandırması (anderson.hpp): saklanan fark sayısı, 0 kapalı.
    // Ortalama akış kalıntısı `anderson_start`ın altına inince devreye girer.
    int anderson = 0;
    double anderson_start = 1.0e-3;
    double anderson_relax = 1.0;  // β (anderson.hpp); 1: sönümsüz

    void validate() const {
        if (sst_sweeps < 1) {
            throw std::invalid_argument("sst_sweeps >= 1 olmalı");
        }
        if (anderson < 0 || anderson > 50 || !std::isfinite(anderson_start) ||
            !(anderson_start > 0.0) || !(anderson_relax > 0.0 && anderson_relax <= 1.0)) {
            throw std::invalid_argument(
                "anderson 0–50, anderson_start > 0, 0 < anderson_relax <= 1 olmalı");
        }
        if (max_cycles < 1 || sa_steps < 1 || mean_steps < 1 || !std::isfinite(sa_cfl) ||
            !(sa_cfl > 0.0) || !std::isfinite(tol_sa) || !(tol_sa > 0.0)) {
            throw std::invalid_argument("SA çevrim seçenekleri geçersiz (aralık dışı)");
        }
    }
};

struct CycleRecord {
    long cycle;
    double mean_residual;   // güncel μ_t ile, yoğunluk L2 (kâhin ölçeği)
    double sa_residual;     // ρν̃ kalıntısı / (ölçek·ν̃_∞); SST'de maks(k, ω)
    double mu_t_over_mu;    // en büyük
    long residual_calls;
};

struct AxisymReport {
    implicit::SteadyReport steady;      // son Newton koşusu
    std::string reason;                 // steady_control adı ya da kesme adı
    bool converged = false;
    long residual_calls = 0;
    double seconds = 0.0;
    double density_residual = std::numeric_limits<double>::quiet_NaN();
    double sa_residual = std::numeric_limits<double>::quiet_NaN();
    double k_residual = std::numeric_limits<double>::quiet_NaN();      // yalnız SST
    double omega_residual = std::numeric_limits<double>::quiet_NaN();  // yalnız SST
    std::vector<CycleRecord> cycles;
};

// Izgara dizileri (AxisymGrid; sahipsiz, kurucuda kopyalanır).
using GridView = viscous::GridPointers;

inline constexpr std::size_t kNumMonitors = 3;  // ṁ_giriş, ṁ_çıkış, M_boğaz

class AxisymSolver {
public:
    AxisymSolver(const GridView& g, const euler::EulerConfig& config,
                 std::unique_ptr<ViscousSettings> visc)
        : ni_(g.ni),
          nj_(g.nj),
          n_(g.ni * g.nj),
          config_(with_wall(config, visc != nullptr)),
          reservoir_(config.gamma, config.R, config.P0, config.T0),
          volume_(g.volume, g.volume + n_),
          area_planar_(g.area_planar, g.area_planar + n_),
          face_i_(g.face_i, g.face_i + 2 * (ni_ + 1) * nj_),
          face_j_(g.face_j, g.face_j + 2 * ni_ * (nj_ + 1)),
          euler_(axisym::make_mesh_view(ni_, nj_, face_i_.data(), face_j_.data(), volume_.data(),
                                        area_planar_.data()),
                 config_),
          rate_(4 * n_, 0.0) {
        if (config_.has_pb && config_.outlet_anchor != euler::OutletAnchor::kExtrapolate) {
            throw std::invalid_argument("Pb verilmişken çekirdek basıncı çapası tanımsız");
        }
        length_ = g.Z[ni_ * (nj_ + 1)] - g.Z[0];
        if (!std::isfinite(length_) || !(length_ > 0.0)) {
            throw std::invalid_argument("lüle boyu (Z_çıkış − Z_giriş) pozitif olmalı");
        }
        find_throat(g);
        if (visc) {
            setup_viscous(g, std::move(visc));
        }
    }

    std::size_t ni() const noexcept { return ni_; }
    std::size_t nj() const noexcept { return nj_; }
    bool viscous() const noexcept { return visc_ != nullptr; }
    bool turbulent() const noexcept { return visc_ && visc_->turbulent; }
    bool sst() const noexcept { return turbulent() && visc_->sst; }
    double residual_scale() const noexcept {
        const double a0 = std::sqrt(config_.gamma * config_.R * config_.T0);
        return config_.P0 / (config_.R * config_.T0) * a0 / length_;
    }
    double nu_tilde_inf() const noexcept { return nu_inf_; }
    const std::vector<double>& nu_tilde() const noexcept { return nu_tilde_; }
    const std::vector<double>& mu_t() const noexcept { return mu_t_; }
    const std::vector<double>& turbulent_k() const noexcept { return sst_k_; }
    const std::vector<double>& turbulent_omega() const noexcept { return sst_w_; }
    const std::vector<double>& wall_omega() const noexcept { return sst_wall_w_; }
    const std::vector<double>& blending_f1() const noexcept { return sst_buf_[11]; }
    const std::vector<double>& wall_tau() const noexcept { return wall_[0]; }
    const std::vector<double>& wall_q() const noexcept { return wall_[3]; }

    // Duvar YÜZÜ basıncı [Pa] (ni): iki komşu hücreden doğrusal dışdeğer. Hücre
    // merkezi değeri duvardan yarım hücre içeridedir ve boğazda ağla O(h) kayar;
    // yayımlanan duvar basıncı budur (boundary_order'dan bağımsız son işlem).
    std::vector<double> wall_pressure(const double* U) const {
        std::vector<double> p(ni_);
        for (std::size_t i = 0; i < ni_; ++i) {
            const std::size_t c = i * nj_ + nj_ - 1;
            p[i] = euler::extrapolate_face(cell(U, c).p, cell(U, c - 1).p);
        }
        return p;
    }
    // Boğaz düğümündeki (en küçük R_duvar) duvar basıncı: iki komşu duvar yüzünün
    // z'ye göre doğrusal ara değeri. Boğaz uç düğümdeyse tanımsız → NaN.
    double throat_wall_pressure(const std::vector<double>& p) const {
        if (throat_node_ == 0 || throat_node_ == ni_) {
            return std::numeric_limits<double>::quiet_NaN();
        }
        const std::size_t k = throat_node_;
        const double t = (wall_node_z_[k] - wall_node_z_[k - 1]) /
                         (wall_node_z_[k + 1] - wall_node_z_[k - 1]);
        return (1.0 - t) * p[k - 1] + t * p[k];
    }

    // dU/dt (SoA) + izlenenler. false: durum fiziksel değil (yeri last_error()).
    bool residual(const double* U, double* R, double* monitors) {
        const auto cons = axisym::make_field<const double>(U, ni_, nj_);
        const auto rate = axisym::make_field<double>(R, ni_, nj_);
        try {
            const euler::FluxBudget b = euler_.residual(cons, euler::Slopes::kLive, rate);
            monitors[0] = b.mass_in;
            monitors[1] = b.mass_out;
            monitors[2] = throat_mach(U);
            if (visc_) {
                add_viscous(U, R);
            }
        } catch (const euler::NonPhysicalState& e) {
            last_error_ = e.what();
            return false;
        } catch (const viscous::NonphysicalState& e) {
            last_error_ = e.what();
            return false;
        }
        return true;
    }
    const std::string& last_error() const noexcept { return last_error_; }

    // ν̃ ve μ_t'yi verilen alandan kurar (kâhin _sa_initial_state).
    void initialize_turbulence(const double* U) {
        require_turbulent();
        load_transport(U);
        if (sst()) {
            initialize_sst(U);
            return;
        }
        double nu_in = 0.0;
        for (std::size_t j = 0; j < nj_; ++j) {
            nu_in += mu_[j] / U[j];
        }
        nu_in /= static_cast<double>(nj_);
        nu_inf_ = visc_->sa_nu_tilde_inf > 0.0
                      ? visc_->sa_nu_tilde_inf
                      : viscous::sa_freestream_nu_tilde(nu_in, visc_->sa_freestream_ratio);
        nu_tilde_.assign(n_, nu_inf_);
        inlet_nu_.assign(nj_, nu_inf_);
        update_mu_t(U);
    }
    void set_nu_tilde(const double* nu, const double* U) {
        require_turbulent();
        if (sst()) {
            throw std::invalid_argument("nu_tilde yalnız turbulence='sa_neg' ile verilir");
        }
        initialize_turbulence(U);
        nu_tilde_.assign(nu, nu + n_);
        update_mu_t(U);
    }

    // SST başlangıcı: k ve ω alanları (ni*nj). μ_t, U'nun gradyanlarıyla kurulur.
    void set_sst(const double* k, const double* w, const double* U) {
        if (!sst()) {
            throw std::invalid_argument("k ve omega yalnız turbulence='sst' ile verilir");
        }
        for (std::size_t c = 0; c < n_; ++c) {
            if (!std::isfinite(k[c]) || k[c] < 0.0 || !std::isfinite(w[c]) || !(w[c] > 0.0)) {
                throw std::invalid_argument("SST başlangıcı: k >= 0, omega > 0 ve sonlu olmalı");
            }
        }
        load_transport(U);
        initialize_sst(U);
        sst_k_.assign(k, k + n_);
        sst_w_.assign(w, w + n_);
    }

    // U (SoA) yerinde çözülür.
    AxisymReport solve(double* U, const implicit::NewtonOptions& opt, const CoupledOptions& co,
                       const RunControl& control) {
        AxisymReport rep;
        RunClock clock(control);
        clock_ = &clock;
        calls_ = 0;
        last_residual_ = 0.0;
        last_error_.clear();
        try {
            if (turbulent()) {
                solve_coupled(U, opt, co, rep);
            } else {
                rep.steady = run_mean(U, opt);
                finish_mean(rep);
            }
        } catch (const Interrupt& stop) {
            rep.reason = interruption_name(stop.kind);
            rep.converged = false;
        } catch (...) {
            clock_ = nullptr;
            throw;
        }
        clock_ = nullptr;
        rep.residual_calls = calls_;
        rep.seconds = clock.elapsed();
        // Hüküm sayısı DÖNEN alanda yeniden ölçülür (kesilen koşuda da).
        double mon[kNumMonitors] = {};
        if (residual(U, rate_.data(), mon)) {
            rep.density_residual = density_norm(rate_.data());
        }
        return rep;
    }

    // SA kalıntısı (kâhin _sa_update'in ilk yarısı); ölçekli L2 döner. Önce
    // residual(U) çağrılmış olmalıdır: Ω, viskoz kalıntının KULLANDIĞI
    // gradyanlardan gelir.
    double sa_evaluate(const double* U) {
        require_turbulent();
        load_transport(U);
        viscous::vorticity_magnitude(op_->velocity_gradients(), field(omega_));
        boundary_faces(U);
        sa_mass_flux(U);
        viscous::SaInputs in;
        in.u = viscous::ConsView::from(U, n_);
        in.transport = visc_->transport;
        in.R = config_.R;
        in.nu_tilde = cfield(nu_tilde_);
        in.omega = cfield(omega_);
        in.wall_distance = cfield(distance_);
        in.mass_flux_i = cfield(mfi_);
        in.mass_flux_j = cfield(mfj_);
        in.inlet_nu_tilde = cfield(inlet_nu_);
        in.scheme = visc_->sa_scheme;
        in.sweeps = sweeps();
        const viscous::SaViews out{field(sa_res_), field(sa_conv_), field(sa_diff_),
                                   field(sa_prod_), field(sa_dest_), field(sa_deriv_),
                                   field(sa_mut_)};
        sa_->residual(in, out);
        return implicit::density_residual_norm(sa_res_.data(), volume_.data(), n_,
                                               residual_scale() * nu_inf_);
    }
    // Son sa_evaluate'in kalıntısıyla bir satır örtük ν̃ adımı ve yeni μ_t.
    void sa_advance(const double* U, double cfl) {
        euler_.local_dt(axisym::make_field<const double>(U, ni_, nj_), cfl,
                        axisym::Grid2<double>(dt_.data(), ni_, nj_));
        add_viscous_dt(U, cfl);
        apply_sa_delta(U);
        update_mu_t(U);
    }
    // Aynı kalıntıyla iki yönlü, tam doğrusallaştırılmış ν̃ adımı. ν̃ > 0 hücresinde
    // azaltan adım pozitif kalan biçimde uygulanır (sst.hpp ile aynı kural, θ = 0).
    void sa_advance_sweep(const double* U, double cfl, int gs_sweeps, int gs_parts) {
        euler_.local_dt(axisym::make_field<const double>(U, ni_, nj_), cfl,
                        axisym::Grid2<double>(dt_.data(), ni_, nj_));
        add_viscous_dt(U, cfl);
        for (std::size_t c = 0; c < n_; ++c) {
            sa_diag_[c] = sa_deriv_[c] < 0.0 ? -sa_deriv_[c] : 0.0;
        }
        if (!sa_sweep_) {
            sa_sweep_ = std::make_unique<viscous::SaSweepWorkspace>(op_->geometry());
        }
        viscous::SaSweepInputs in;
        in.nu_tilde = cfield(nu_tilde_);
        in.rho = viscous::ConstField(U, n_);
        in.mu = cfield(mu_);
        in.dt = cfield(dt_);
        in.jacobian_diag = cfield(sa_diag_);
        in.residual = cfield(sa_res_);
        in.mass_flux_i = cfield(mfi_);
        in.mass_flux_j = cfield(mfj_);
        in.sweeps = gs_sweeps;
        in.parts = gs_parts;
        sa_->sweep_delta(in, *sa_sweep_, field(sa_delta_));
        for (std::size_t c = 0; c < n_; ++c) {
            nu_tilde_[c] = nu_tilde_[c] > 0.0
                               ? viscous::sst_positive_update(nu_tilde_[c], sa_delta_[c], 0.0)
                               : nu_tilde_[c] + sa_delta_[c];
        }
        update_mu_t(U);
    }
    const std::vector<double>& sa_residual_field() const noexcept { return sa_res_; }

    // DONMUŞ ortalama akışta yalnız ν̃: ölçekli kalıntı geçmişi (adımın kendisini
    // akış bağlaşımından ayırır). ν̃ önceden kurulmuş olmalıdır.
    std::vector<double> sa_relax_frozen(const double* U, const CoupledOptions& co, int gs_parts) {
        require_turbulent();
        if (sst()) {
            throw std::invalid_argument("sa_relax yalnız turbulence='sa_neg' ile");
        }
        co.validate();
        double mon[kNumMonitors] = {};
        if (!residual(U, rate_.data(), mon)) {
            throw euler::NonPhysicalState(last_error_);
        }
        std::vector<double> history;
        for (long k = 0; k < co.sa_steps; ++k) {
            history.push_back(sa_evaluate(U));
            if (co.sa_sweep) {
                sa_advance_sweep(U, co.sa_cfl, co.sst_sweeps, gs_parts);
            } else {
                sa_advance(U, co.sa_cfl);
            }
        }
        history.push_back(sa_evaluate(U));
        return history;
    }

    // μ_t = μ_t(k, ω, S(U)). Önce residual(U) çağrılmış olmalıdır (gradyanlar);
    // gradyanlar μ_t'den bağımsız olduğundan sonuç sıraya bağlı değildir.
    void sst_refresh_viscosity(const double* U) {
        load_transport(U);
        sst_strain(U);
        update_sst_mu_t(U);
    }
    // k ve ω kalıntıları; ölçekli normların büyüğü. Önce residual(U) çağrılmış
    // olmalıdır (S, duvar μ'sü ve duvar sıcaklığı oradan gelir).
    double sst_evaluate(const double* U) {
        load_transport(U);
        sst_strain(U);
        boundary_faces(U);
        sa_mass_flux(U);
        for (std::size_t i = 0; i < ni_; ++i) {  // ν_w = μ_w R T_w/p₁ (∂p/∂n ≈ 0)
            const std::size_t c = i * nj_ + nj_ - 1;
            sst_wall_w_[i] = viscous::sst_wall_omega(
                wall_[6][i] * config_.R * wall_[4][i] / cell(U, c).p,
                op_->geometry().wall_dist[i]);
        }
        viscous::SstInputs in;
        in.u = viscous::ConsView::from(U, n_);
        in.transport = visc_->transport;
        in.R = config_.R;
        in.k = cfield(sst_k_);
        in.omega = cfield(sst_w_);
        in.strain = cfield(omega_);
        in.wall_distance = cfield(distance_);
        in.mass_flux_i = cfield(mfi_);
        in.mass_flux_j = cfield(mfj_);
        in.inlet_k = cfield(inlet_k_);
        in.inlet_omega = cfield(inlet_w_);
        in.mu_wall = cfield(wall_[6]);
        in.wall_omega = cfield(sst_wall_w_);
        in.scheme = visc_->sst_scheme;
        in.sweeps = sweeps();
        auto& b = sst_buf_;
        sst_->residual(in, {field(b[0]), field(b[1]), field(b[2]), field(b[3]), field(b[4]),
                            field(b[5]), field(b[6]), field(b[7]), field(b[8]), field(b[9]),
                            field(b[10]), field(b[11]), field(b[12]), field(b[13]),
                            field(b[14])});
        sst_norm_[0] = viscous::sst_residual_norm(op_->geometry(), cfield(b[0]), cfield(b[7]));
        sst_norm_[1] = viscous::sst_residual_norm(op_->geometry(), cfield(b[1]), cfield(b[9]));
        return std::fmax(sst_norm_[0], sst_norm_[1]);
    }
    // Son sst_evaluate'in kalıntısıyla bir satır örtük k-ω adımı ve yeni μ_t.
    void sst_advance(const double* U, double cfl, int gs_sweeps, int gs_parts) {
        euler_.local_dt(axisym::make_field<const double>(U, ni_, nj_), cfl,
                        axisym::Grid2<double>(dt_.data(), ni_, nj_));
        add_viscous_dt(U, cfl);
        viscous::SstImplicitInputs in;
        in.rho = viscous::ConstField(U, n_);
        in.dt = cfield(dt_);
        in.mass_flux_i = cfield(mfi_);
        in.mass_flux_j = cfield(mfj_);
        in.sweeps = gs_sweeps;
        in.parts = gs_parts;
        in.diag = cfield(sst_buf_[13]);
        in.residual = cfield(sst_buf_[0]);
        sst_->implicit_delta(in, false, field(sa_delta_));
        in.diag = cfield(sst_buf_[14]);
        in.residual = cfield(sst_buf_[1]);
        sst_->implicit_delta(in, true, field(sa_diag_));
        for (std::size_t c = 0; c < n_; ++c) {
            sst_k_[c] = viscous::sst_positive_update(sst_k_[c], sa_delta_[c], 0.0);
            sst_w_[c] = viscous::sst_positive_update(sst_w_[c], sa_diag_[c],
                                                       viscous::kOmegaStepFloor);
        }
        update_sst_mu_t(U);
    }
    const std::vector<double>& sst_field(std::size_t q) const { return sst_buf_.at(q); }
    const std::array<double, 2>& sst_norms() const noexcept { return sst_norm_; }

private:
    struct Interrupt {
        Interruption kind;
    };

    static euler::EulerConfig with_wall(euler::EulerConfig c, bool viscous) {
        c.wall_bc = viscous ? euler::WallBc::kNoSlip : euler::WallBc::kSlip;
        return c;
    }
    static viscous::Field field(std::vector<double>& v) noexcept {
        return viscous::Field(v.data(), v.size());
    }
    static viscous::ConstField cfield(const std::vector<double>& v) noexcept {
        return viscous::ConstField(v.data(), v.size());
    }
    viscous::SweepControl sweeps() const noexcept {
        viscous::SweepControl s;
        s.accelerated = visc_->accelerated;
        return s;
    }
    void require_turbulent() const {
        if (!turbulent()) {
            throw std::logic_error("türbülans kapalı (turbulence = 'none')");
        }
    }

    // Boğaz kolonu: duvar yarıçapının (kolon ortalaması) en küçüğü.
    void find_throat(const GridView& g) {
        double best = std::numeric_limits<double>::infinity();
        for (std::size_t i = 0; i < ni_; ++i) {
            const double r = 0.5 * (g.R[i * (nj_ + 1) + nj_] + g.R[(i + 1) * (nj_ + 1) + nj_]);
            if (r < best) {
                best = r;
                throat_ = i;
            }
        }
        wall_node_z_.resize(ni_ + 1);
        for (std::size_t i = 0; i <= ni_; ++i) {
            wall_node_z_[i] = g.Z[i * (nj_ + 1) + nj_];
            if (g.R[i * (nj_ + 1) + nj_] < g.R[throat_node_ * (nj_ + 1) + nj_]) {
                throat_node_ = i;
            }
        }
    }

    // Hacim ağırlıklı kesit Mach'ı (kâhin _section_averages).
    double throat_mach(const double* U) const {
        HRMA_FPE_SCOPE(guard, "solver_axisym.throat_mach");
        const double g = config_.gamma;
        double sum = 0.0;
        double weight = 0.0;
        for (std::size_t c = throat_ * nj_; c < (throat_ + 1) * nj_; ++c) {
            const implicit::Prim w =
                implicit::cons_to_prim(U[c], U[n_ + c], U[2 * n_ + c], U[3 * n_ + c], g);
            sum += std::sqrt(w.uz * w.uz + w.ur * w.ur) / implicit::sound_speed(w, g) * volume_[c];
            weight += volume_[c];
        }
        guard.finish();
        return sum / weight;
    }

    double density_norm(const double* R) const noexcept {
        return implicit::density_residual_norm(R, volume_.data(), n_, residual_scale());
    }

    // --- viskoz -----------------------------------------------------------
    void setup_viscous(const GridView& g, std::unique_ptr<ViscousSettings> visc) {
        visc_ = std::move(visc);
        if (visc_->turbulent && visc_->sst &&
            (!std::isfinite(visc_->sst_k_inf) || !(visc_->sst_k_inf > 0.0) ||
             !std::isfinite(visc_->sst_omega_inf) || !(visc_->sst_omega_inf > 0.0))) {
            throw std::invalid_argument("SST: sst_k_inf ve sst_omega_inf > 0 ve sonlu olmalı "
                                        "(varsayılan yok)");
        }
        visc_->transport.gamma = config_.gamma;
        visc_->transport.validate();
        visc_->transport.check_gas_constant(config_.R);
        if (!std::isfinite(visc_->sa_nu_tilde_inf) || visc_->sa_nu_tilde_inf < 0.0) {
            throw std::invalid_argument("sa_nu_tilde_inf pozitif ve sonlu olmalı");
        }
        if (!std::isfinite(visc_->c_visc) || !(visc_->c_visc > 0.0)) {
            throw std::invalid_argument("c_visc pozitif ve sonlu olmalı (varsayılan yok)");
        }
        op_ = std::make_unique<viscous::ViscousOperator>(g);
        const viscous::Geometry& geo = op_->geometry();
        visc_rate_.assign(4 * n_, 0.0);
        for (auto& w : wall_) {
            w.assign(ni_, 0.0);
        }
        w_in_.assign(4 * nj_, 0.0);
        w_out_.assign(4 * nj_, 0.0);
        mu_.assign(n_, visc_->transport.mu_ref);
        mu_wall_.assign(ni_, visc_->transport.mu_ref);
        // Önkoşulun ince tabaka verisi: merkez aralığının yüz-normal izdüşümü.
        d_j_.resize(ni_ * (nj_ - 1));
        for (std::size_t i = 0; i < ni_; ++i) {
            for (std::size_t j = 1; j < nj_; ++j) {
                d_j_[i * (nj_ - 1) + j - 1] = geo.fj.dn[i * (nj_ + 1) + j];
            }
        }
        d_i_.assign(geo.fi.dn.begin() + static_cast<std::ptrdiff_t>(nj_),
                    geo.fi.dn.begin() + static_cast<std::ptrdiff_t>(ni_ * nj_));
        line_.mu = cfield(mu_);
        line_.mu_wall = cfield(mu_wall_);
        line_.d_j = cfield(d_j_);
        line_.d_wall = cfield(geo.wall_dist);
        line_.d_i = cfield(d_i_);
        line_.cp = visc_->transport.cp;
        line_.prandtl = visc_->transport.prandtl;
        line_.prandtl_t = visc_->transport.prandtl_turbulent;
        line_.R = config_.R;
        line_.adiabatic_wall = visc_->wall == viscous::WallThermal::adiabatic;
        if (visc_->turbulent) {
            setup_turbulence(g);
        }
    }

    void setup_turbulence(const GridView& g) {
        sa_ = std::make_unique<viscous::SaNegOperator>(op_->shared_geometry());
        for (auto* v : {&omega_, &distance_, &sa_res_, &sa_conv_, &sa_diff_, &sa_prod_, &sa_dest_,
                        &sa_deriv_, &sa_mut_, &sa_diag_, &sa_delta_, &dt_, &lambda_, &mu_t_}) {
            v->assign(n_, 0.0);
        }
        mfi_.assign((ni_ + 1) * nj_, 0.0);
        mfj_.assign(ni_ * (nj_ + 1), 0.0);
        std::vector<double> wall_z(ni_ + 1);
        std::vector<double> wall_r(ni_ + 1);
        for (std::size_t i = 0; i <= ni_; ++i) {
            wall_z[i] = g.Z[i * (nj_ + 1) + nj_];
            wall_r[i] = g.R[i * (nj_ + 1) + nj_];
        }
        viscous::point_polyline_distance(viscous::ConstField(g.z_centers, n_),
                                         viscous::ConstField(g.r_centers, n_), cfield(wall_z),
                                         cfield(wall_r), field(distance_));
        line_.mu_t = cfield(mu_t_);
        if (visc_->sst) {
            sst_ = std::make_unique<viscous::SstOperator>(op_->shared_geometry());
            for (auto& b : sst_buf_) {
                b.assign(n_, 0.0);
            }
            sst_wall_w_.assign(ni_, 0.0);
        }
    }

    // Giriş/çıkış yüzü ilkelleri (kâhin _sinir_primitifleri).
    void boundary_faces(const double* U) {
        HRMA_FPE_SCOPE(guard, "solver_axisym.boundary_faces");
        const double g = config_.gamma;
        double p_core = 0.0;
        bool has_core = false;
        for (std::size_t j = 0; j < nj_; ++j) {
            const bool linear = config_.boundary_order == 2;
            put_face(w_in_, j,
                     linear ? euler::inlet_state_second(cell(U, j), cell(U, nj_ + j), reservoir_, j)
                            : euler::inlet_state(cell(U, j), reservoir_, j));
            const euler::PrimState last = cell(U, (ni_ - 1) * nj_ + j);
            if (linear) {  // basınç dayatılmamış dışdeğer (boundary.hpp SINIR MERTEBESİ)
                put_face(w_out_, j, euler::extrapolate_face(last, cell(U, (ni_ - 2) * nj_ + j)));
                continue;
            }
            const euler::PrimState& w = last;
            const double sz = face_i_[2 * (ni_ * nj_ + j)];
            const double sr = face_i_[2 * (ni_ * nj_ + j) + 1];
            const double s = std::sqrt(sz * sz + sr * sr);
            const double nz = sz / s;
            const double nr = sr / s;
            const bool subsonic = euler::normal_mach(w, nz, nr, g) < 1.0;
            euler::PrimState face = w;
            if (!subsonic) {
                p_core = w.p;
                has_core = true;
            } else if (config_.has_pb) {
                face = config_.outlet_pb_characteristic
                           ? euler::outlet_characteristic(w, nz, nr, config_.pb, g, ni_ - 1, j)
                           : euler::PrimState{w.rho, w.uz, w.ur, config_.pb};
            } else if (config_.outlet_anchor == euler::OutletAnchor::kCorePressure && has_core) {
                face = euler::outlet_characteristic(w, nz, nr, p_core, g, ni_ - 1, j);
            }
            put_face(w_out_, j, face);
        }
        guard.finish();
    }
    euler::PrimState cell(const double* U, std::size_t c) const noexcept {
        const implicit::Prim w =
            implicit::cons_to_prim(U[c], U[n_ + c], U[2 * n_ + c], U[3 * n_ + c], config_.gamma);
        return {w.rho, w.uz, w.ur, w.p};
    }
    void put_face(std::vector<double>& f, std::size_t j, const euler::PrimState& w) noexcept {
        f[j] = w.rho;
        f[nj_ + j] = w.uz;
        f[2 * nj_ + j] = w.ur;
        f[3 * nj_ + j] = w.p;
    }

    void add_viscous(const double* U, double* R) {
        boundary_faces(U);
        viscous::ViscousInputs in;
        in.u = viscous::ConsView::from(U, n_);
        in.transport = visc_->transport;
        in.R = config_.R;
        in.wall = visc_->wall;
        in.T_wall = cfield(visc_->T_wall);
        if (turbulent()) {
            in.mu_t = cfield(mu_t_);
        }
        in.inlet = cfield(w_in_);
        in.outlet = cfield(w_out_);
        in.sweeps = sweeps();
        in.wall_order = config_.boundary_order;
        const viscous::WallViews wall{field(wall_[0]), field(wall_[1]), field(wall_[2]),
                                      field(wall_[3]), field(wall_[4]), field(wall_[5]),
                                      field(wall_[6]), field(wall_[7])};
        op_->residual(in, field(visc_rate_), wall);
        par::items(4 * n_, 0.5, [&](std::size_t k) { R[k] += visc_rate_[k]; });
        // Önkoşulun μ'sü: son değerlendirilen durum (yalnız sol taraf).
        const std::vector<double>& mu = op_->workspace().mu;
        std::copy(mu.begin(), mu.end(), mu_.begin());
        std::copy(wall_[6].begin(), wall_[6].end(), mu_wall_.begin());
    }

    // --- SA ---------------------------------------------------------------
    void load_transport(const double* U) {
        HRMA_FPE_SCOPE(guard, "solver_axisym.load_transport");
        par::items(n_, 20.0, [&](std::size_t c) {
            const euler::PrimState w = cell(U, c);
            mu_[c] = visc_->transport.viscosity(w.p / (w.rho * config_.R));
        });
        guard.finish();
    }
    void update_mu_t(const double* U) {
        HRMA_FPE_SCOPE(guard, "solver_axisym.update_mu_t");
        par::items(n_, 5.0, [&](std::size_t c) {
            mu_t_[c] = viscous::sa_eddy_viscosity(U[c], nu_tilde_[c], mu_[c]);
        });
        guard.finish();
    }
    // Düzgün k_∞; ω duvara doğru yarı asimptot 6ν/(β1 d²) (Wilcox; TMR'nin ω_w'si
    // bunun Δd1'deki 10 katı) ile yükselir. Yalnız BAŞLANGIÇ: kökü değiştirmez.
    void initialize_sst(const double* U) {
        inlet_k_.assign(nj_, visc_->sst_k_inf);
        inlet_w_.assign(nj_, visc_->sst_omega_inf);
        sst_k_.assign(n_, visc_->sst_k_inf);
        sst_w_.assign(n_, 0.0);
        for (std::size_t c = 0; c < n_; ++c) {
            sst_w_[c] = std::fmax(visc_->sst_omega_inf, 6.0 * (mu_[c] / U[c]) /
                                                            (viscous::sst::beta1 * distance_[c] *
                                                             distance_[c]));
            mu_t_[c] = U[c] * sst_k_[c] / sst_w_[c];  // S bilinmeden: ρk/ω
        }
    }
    void sst_strain(const double* U) {
        HRMA_FPE_SCOPE(guard, "solver_axisym.sst_strain");
        ur_.resize(n_);
        for (std::size_t c = 0; c < n_; ++c) {
            ur_[c] = U[2 * n_ + c] / U[c];
        }
        viscous::strain_magnitude(op_->geometry(), op_->velocity_gradients(), cfield(ur_),
                                  field(omega_));
        guard.finish();
    }
    // μ_t çapraz difüzyona bağlı değildir (F2'de yok): hücre başına cebir.
    void update_sst_mu_t(const double* U) {
        HRMA_FPE_SCOPE(guard, "solver_axisym.update_sst_mu_t");
        par::items(n_, 60.0, [&](std::size_t c) {
            mu_t_[c] = viscous::sst_source({U[c], sst_k_[c], sst_w_[c], mu_[c], omega_[c], 0.0,
                                            distance_[c]})
                           .mu_t;
        });
        guard.finish();
    }
    void sa_mass_flux(const double* U) {
        HRMA_FPE_SCOPE(guard, "solver_axisym.sa_mass_flux");
        uz_.resize(n_);
        ur_.resize(n_);
        par::items(n_, 2.0, [&](std::size_t c) {
            uz_[c] = U[n_ + c] / U[c];
            ur_[c] = U[2 * n_ + c] / U[c];
        });
        const viscous::MassFluxBoundary mb{cfield(w_in_), cfield(w_out_), true};
        viscous::sa_face_mass_flux(op_->geometry(), viscous::ConstField(U, n_), cfield(uz_), cfield(ur_), mb,
                                   sa_->workspace(), sweeps(), field(mfi_), field(mfj_));
        guard.finish();
    }
    // Δt = CFL·V/(Σ taşınım + C_visc·Λ_v) (kâhin viscous_local_dt); dt_'de
    // taşınım Δt'si hazırdır (Σ = CFL·V/Δt).
    void add_viscous_dt(const double* U, double cfl) {
        HRMA_FPE_SCOPE(guard, "solver_axisym.add_viscous_dt");
        const viscous::Status st = viscous::viscous_spectral_radius(
            op_->geometry(), viscous::ConsView::from(U, n_), visc_->transport, config_.R,
            cfield(mu_t_), op_->workspace(), field(lambda_));
        viscous::throw_if_bad(st);
        par::items(n_, 3.0, [&](std::size_t c) {
            const double convective = cfl * volume_[c] / dt_[c];
            dt_[c] = cfl * volume_[c] / (convective + visc_->c_visc * lambda_[c]);
        });
        guard.finish();
    }

    void apply_sa_delta(const double* U) {
        for (std::size_t c = 0; c < n_; ++c) {
            sa_diag_[c] = sa_deriv_[c] < 0.0 ? -sa_deriv_[c] : 0.0;
        }
        viscous::SaImplicitInputs in;
        in.nu_tilde = cfield(nu_tilde_);
        in.rho = viscous::ConstField(U, n_);
        in.mu = cfield(mu_);
        in.dt = cfield(dt_);
        in.jacobian_diag = cfield(sa_diag_);
        in.residual = cfield(sa_res_);
        in.mass_flux_i = cfield(mfi_);
        in.mass_flux_j = cfield(mfj_);
        sa_->implicit_delta(in, field(sa_delta_));
        for (std::size_t c = 0; c < n_; ++c) {
            nu_tilde_[c] += sa_delta_[c] / U[c];
        }
    }

    // --- sürücü -----------------------------------------------------------
    bool evaluate(const double* U, double* R, double* monitors) {
        if (clock_ != nullptr) {
            RunProgress p;
            p.evaluations = calls_;
            p.residual = last_residual_;
            const Interruption k = clock_->poll(p);
            if (k != Interruption::kNone) {
                throw Interrupt{k};
            }
        }
        ++calls_;
        const bool ok = residual(U, R, monitors);
        if (ok) {
            last_residual_ = density_norm(R);
        }
        return ok;
    }

    implicit::SteadyReport run_mean(double* U, const implicit::NewtonOptions& opt) {
        implicit::SteadyProblem pb;
        pb.grid.ni = ni_;
        pb.grid.nj = nj_;
        pb.grid.volume = implicit::cspan(volume_.data(), volume_.size());
        pb.grid.area_planar = implicit::cspan(area_planar_.data(), area_planar_.size());
        pb.grid.face_i = implicit::cspan(face_i_.data(), face_i_.size());
        pb.grid.face_j = implicit::cspan(face_j_.data(), face_j_.size());
        pb.gamma = config_.gamma;
        pb.bc.R = config_.R;
        pb.bc.P0 = config_.P0;
        pb.bc.T0 = config_.T0;
        pb.bc.has_pb = config_.has_pb;
        pb.bc.pb = config_.pb;
        pb.length = length_;
        pb.num_monitors = kNumMonitors;
        pb.visc = visc_ ? &line_ : nullptr;
        auto fn = [this](const double* u, double* r, double* m) { return evaluate(u, r, m); };
        implicit::NewtonKrylovSolver<decltype(fn)> solver(pb, opt, fn);
        return solver.run(U);
    }

    static void finish_mean(AxisymReport& rep) {
        rep.reason = implicit::stop_reason_name(rep.steady.reason);
        rep.converged = rep.steady.reason == implicit::StopReason::kConverged;
    }

    double max_mu_ratio() const noexcept {
        double m = 0.0;
        for (std::size_t c = 0; c < n_; ++c) {
            m = std::fmax(m, mu_t_[c] / mu_[c]);
        }
        return m;
    }

    // --- hızlandırmanın durum vektörü ---------------------------------------
    // Ortalama akış rezervuar ölçekleriyle (ρ₀, ρ₀a₀, ρ₀a₀, P₀), ν̃ ve k giriş
    // değerleriyle, ω logaritmasıyla: bileşenler aynı büyüklüktedir ve ω > 0 kalır.
    std::size_t coupled_size() const noexcept { return (sst() ? 6 : 5) * n_; }
    std::array<double, 5> coupled_scales() const noexcept {
        const double r0 = config_.P0 / (config_.R * config_.T0);
        const double a0 = std::sqrt(config_.gamma * config_.R * config_.T0);
        return {r0, r0 * a0, r0 * a0, config_.P0, sst() ? a0 * a0 : turbulence_peak_};
    }
    void pack(const double* U, std::vector<double>& x) {
        const std::vector<double>& t = sst() ? sst_k_ : nu_tilde_;
        turbulence_peak_ = turbulence_peak_ > 0.0 ? turbulence_peak_
                                                  : *std::max_element(t.begin(), t.end());
        const std::array<double, 5> s = coupled_scales();
        x.resize(coupled_size());
        for (std::size_t q = 0; q < 4; ++q) {
            for (std::size_t c = 0; c < n_; ++c) {
                x[q * n_ + c] = U[q * n_ + c] / s[q];
            }
        }
        for (std::size_t c = 0; c < n_; ++c) {
            x[4 * n_ + c] = t[c] / s[4];
        }
        for (std::size_t c = 0; sst() && c < n_; ++c) {
            x[5 * n_ + c] = std::log(sst_w_[c]);
        }
    }
    void unpack(const std::vector<double>& x, double* U) {
        std::vector<double>& t = sst() ? sst_k_ : nu_tilde_;
        const std::array<double, 5> s = coupled_scales();
        for (std::size_t q = 0; q < 4; ++q) {
            for (std::size_t c = 0; c < n_; ++c) {
                U[q * n_ + c] = x[q * n_ + c] * s[q];
            }
        }
        for (std::size_t c = 0; c < n_; ++c) {
            // Dışdeğer pozitif alanı eksiye çevirirse o hücre düz çevrimin yarısında kalır.
            const double v = x[4 * n_ + c] * s[4];
            t[c] = v > 0.0 || !(t[c] > 0.0) ? v : 0.5 * t[c];
        }
        for (std::size_t c = 0; sst() && c < n_; ++c) {
            sst_w_[c] = std::exp(x[5 * n_ + c]);
        }
        if (sst()) {
            for (double& k : sst_k_) {
                k = k > 0.0 ? k : 0.0;
            }
        }
        load_transport(U);
        if (!sst()) {
            update_mu_t(U);
        }
    }
    bool admissible(const std::vector<double>& x) const {
        const std::array<double, 5> s = coupled_scales();
        std::vector<double> u(4 * n_);
        for (std::size_t q = 0; q < 4; ++q) {
            for (std::size_t c = 0; c < n_; ++c) {
                u[q * n_ + c] = x[q * n_ + c] * s[q];
            }
        }
        for (const double v : x) {
            if (!std::isfinite(v)) {
                return false;
            }
        }
        return implicit::first_nonphysical_cell(implicit::cspan(u.data(), u.size()), n_,
                                                config_.gamma) < 0;
    }

    void solve_coupled(double* U, const implicit::NewtonOptions& opt, const CoupledOptions& co,
                       AxisymReport& rep) {
        using implicit::StopReason;
        co.validate();
        opt.validate();
        if (implicit::first_nonphysical_cell(implicit::cspan(U, 4 * n_), n_, config_.gamma) >= 0) {
            rep.reason = implicit::stop_reason_name(StopReason::kNonphysicalInitial);
            return;
        }
        if (sst() ? sst_k_.empty() : nu_tilde_.empty()) {
            initialize_turbulence(U);
        }
        implicit::NewtonOptions inner = opt;
        inner.criteria.max_steps = co.mean_steps;
        std::vector<std::vector<double>> history(kNumMonitors);
        double mon[kNumMonitors] = {};
        AndersonMixer mixer(coupled_size(), co.anderson, co.anderson_relax);
        turbulence_peak_ = 0.0;
        std::vector<double> x, gx, next;
        bool mixed = false;  // çevrimin girdisi hızlandırılmış (denetlenmemiş) durum
        for (long cycle = 0;; ++cycle) {
            bool ok = evaluate(U, rate_.data(), mon);
            if (!ok && mixed) {  // hızlandırılmış durum fiziksel değil: düz çevrimin sonucuna dön
                unpack(gx, U);
                mixer.reset();
                ok = evaluate(U, rate_.data(), mon);
            }
            mixed = false;
            if (!ok) {
                rep.reason = implicit::stop_reason_name(StopReason::kResidualNonfinite);
                return;
            }
            if (sst()) {  // μ_t S'ye bağlı: yenile, kalıntıyı yeni μ_t ile ölç
                sst_refresh_viscosity(U);
                if (!evaluate(U, rate_.data(), mon)) {
                    rep.reason = implicit::stop_reason_name(StopReason::kResidualNonfinite);
                    return;
                }
            }
            const double mean = density_norm(rate_.data());
            const double sa = sst() ? sst_evaluate(U) : sa_evaluate(U);
            rep.sa_residual = sa;
            if (sst()) {
                rep.k_residual = sst_norm_[0];
                rep.omega_residual = sst_norm_[1];
            }
            rep.cycles.push_back({cycle, mean, sa, max_mu_ratio(), calls_});
            bool settled = true;
            for (std::size_t k = 0; k < kNumMonitors; ++k) {
                history[k].push_back(mon[k]);
                const double band = implicit::settle_band(history[k], opt.criteria.settle_window);
                settled = settled && std::isfinite(band) && band < opt.criteria.settle_tol;
            }
            if (mean < opt.criteria.tol_residual && sa < co.tol_sa && settled) {
                rep.reason = implicit::stop_reason_name(StopReason::kConverged);
                rep.converged = true;
                return;
            }
            if (cycle >= co.max_cycles) {
                rep.reason = "max_cycles";
                return;
            }
            if (calls_ >= opt.criteria.max_residual_calls) {
                rep.reason = implicit::stop_reason_name(StopReason::kMaxResidualCalls);
                return;
            }
            const bool accelerate = mixer.enabled() && mean <= co.anderson_start;
            if (accelerate) {
                pack(U, x);
            } else {
                mixer.reset();
            }
            for (long k = 0; sst() && k < co.sa_steps; ++k) {
                if (k > 0) {
                    sst_evaluate(U);
                }
                sst_advance(U, co.sa_cfl, co.sst_sweeps, opt.precond_parts);
            }
            for (long k = 0; !sst() && k < co.sa_steps; ++k) {
                if (k > 0) {
                    sa_evaluate(U);
                }
                if (co.sa_sweep) {
                    sa_advance_sweep(U, co.sa_cfl, co.sst_sweeps, opt.precond_parts);
                } else {
                    sa_advance(U, co.sa_cfl);
                }
            }
            rep.steady = run_mean(U, inner);
            const StopReason r = rep.steady.reason;
            if (r == StopReason::kCflFloor || r == StopReason::kNonphysicalInitial ||
                r == StopReason::kResidualNonfinite) {
                rep.reason = implicit::stop_reason_name(r);
                return;
            }
            inner.startup_max_steps = 0;
            if (!rep.steady.steps.empty()) {
                inner.cfl.cfl = std::clamp(rep.steady.steps.back().cfl, inner.cfl.floor,
                                           inner.cfl.max);
            }
            if (accelerate) {
                pack(U, gx);
                if (mixer.mix(x, gx, next) && admissible(next)) {
                    unpack(next, U);
                    mixed = true;
                }
            }
        }
    }

    std::size_t ni_;
    std::size_t nj_;
    std::size_t n_;
    euler::EulerConfig config_;
    euler::Reservoir reservoir_;
    std::vector<double> volume_, area_planar_, face_i_, face_j_;
    euler::EulerAxisym euler_;
    std::vector<double> rate_;
    double length_ = 0.0;
    std::size_t throat_ = 0;
    std::size_t throat_node_ = 0;       // en küçük duvar yarıçaplı DÜĞÜM
    std::vector<double> wall_node_z_;   // ni+1
    // viskoz (yalnız visc_ doluyken)
    std::unique_ptr<ViscousSettings> visc_;
    std::unique_ptr<viscous::ViscousOperator> op_;
    implicit::ViscousLineData line_;
    std::vector<double> visc_rate_, w_in_, w_out_, mu_, mu_wall_, d_j_, d_i_;
    std::array<std::vector<double>, 8> wall_;  // WallViews sırası
    // SA (yalnız türbülanslıyken)
    std::unique_ptr<viscous::SaNegOperator> sa_;
    std::unique_ptr<viscous::SaSweepWorkspace> sa_sweep_;
    std::vector<double> nu_tilde_, mu_t_, inlet_nu_, omega_, distance_, uz_, ur_, dt_, lambda_;
    std::vector<double> sa_res_, sa_conv_, sa_diff_, sa_prod_, sa_dest_, sa_deriv_, sa_mut_;
    std::vector<double> sa_diag_, sa_delta_, mfi_, mfj_;
    double nu_inf_ = 0.0;
    double turbulence_peak_ = 0.0;  // Anderson ölçeği (çözüm başına bir kez)
    // SST (yalnız turbulence = 'sst'; omega_ dizisi burada S'yi taşır)
    std::unique_ptr<viscous::SstOperator> sst_;
    std::vector<double> sst_k_, sst_w_, inlet_k_, inlet_w_, sst_wall_w_;
    std::array<std::vector<double>, viscous::kSstViews> sst_buf_;  // SstViews sırası
    std::array<double, 2> sst_norm_{};
    // koşu
    RunClock* clock_ = nullptr;
    long calls_ = 0;
    double last_residual_ = 0.0;
    std::string last_error_;
};

}  // namespace hrma::native::solver
