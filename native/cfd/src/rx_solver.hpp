// rx_solver.hpp — çok türlü tepkimeli akışın zaman ilerletmesi.
//
// ADIM (Strang bölmesi; Strang, SIAM J. Numer. Anal. 5, 1968):
//     kimya(Δt/2) → taşınım + difüzyon(Δt; SSP-RK2) → kimya(Δt/2)
// Kimya her hücrede sabit ρ ve sabit e ile Reaction::advance'tir (sert iç
// adımlar orada). Δt küresel (zaman doğru) ya da yereldir (kararlı çözüm).
// Yerel Δt'de sabit nokta, bölme hatası kadar (O(Δt²), Δt akustik sınırda)
// kaynaklı ayrık denklemlerden ayrılır; öğe ve toplam enerji için ayrılmaz,
// çünkü kimya onları değiştirmez.
//
// ÇİFT AKI: taşınım adımının başında (γ*, e0*) dondurulur, iki RK aşamasında
// kullanılır; adım sonunda ρE gerçek ısıl bağıntıyla yeniden kurulur
// (arXiv:1704.02637 Denk. 3.7 ve ardından). Korunum kusurunun İKİ kaynağı vardır:
// yüzün iki yanındaki farklı enerji akıları ve bu yeniden kurma. Ayrı bir sayaç
// yoktur; kapalı alanda kusur ΣV·ρE farkıdır ve testte ölçülür (R9).
//
// YAKINSAMA ÖLÇÜSÜ: bir TAM adımdaki değişim, ‖(ρⁿ⁺¹ − ρⁿ)/Δt‖ (hacim ağırlıklı
// L2) ve aynısının enerji ve tür hâlleri. Bölmeli şemada tek bir kalıntı değerlendirmesi
// sabit noktada sıfır olmaz; tam adımın değişimi olur.
//
// KARARLI KİP (steady): sözde zamanlı, isteğe bağlı ön koşullu (rx_precond.hpp),
// bölmesiz. Taşınım çok aşamalı açık (α = 0,1918; 0,4929; 1), kimya hücrede
// nokta örtük: (I − Δτ J) ΔY = Δτ (R_Y + ẇ − Y R_ρ)/ρ. Sabit nokta kaynaklı
// ayrık denklemlerin kendisidir; Δτ'ya ve J'nin doğruluğuna bağlı DEĞİLDİR
// (bölmeli kipten farkı budur). α: B. van Leer, C.-H. Tai, K. Powell, AIAA
// 89-1933 (kaynak doğrulanmadı). Zaman doğru değildir.
// Sözde adımda negatif Y sıfırlanır, büyük ΔT/Δp hücrece küçültülür; ikisi de
// SAYILIR (limited, clipped). Son adımda limited > 0 ise yakınsama ilan edilmez.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdio>
#include <limits>
#include <memory>
#include <stdexcept>
#include <string>
#include <type_traits>
#include <utility>
#include <vector>

#include "fpe.hpp"
#include "rx_line_implicit.hpp"
#include "rx_transport_turb.hpp"
#include "gas.hpp"
#include "rx_residual.hpp"
#include "rx_state.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::rx {

struct AdvanceSettings {
    std::size_t max_steps = 0;
    std::size_t step_offset = 0;
    double cfl_start = 0.4;
    double cfl_max = 0.4;
    std::size_t ramp_steps = 1;
    bool global_dt = false;
    double t_end = -1.0;          // ≥ 0: zaman doğru koşum (global_dt ister)
    bool chemistry = true;
    double tol = 0.0;             // > 0: ρ, ρE ve ρY değişim ölçülerinin ÜÇÜ de altındaysa dur
    double rho_scale = 1.0;       // kg/(m³ s)
    double energy_scale = 1.0;    // W/m³
};

struct AdvanceResult {
    std::size_t steps = 0;
    double time = 0.0;
    bool reached_t_end = false;
    bool converged = false;
    double max_sum_y_error = 0.0; // adım sonunda, düzeltmeden önce
    std::size_t clipped = 0;      // sıfırlanan yuvarlama düzeyi negatif Y
    long long chemistry_steps = 0;
    std::vector<double> rho_change;
    std::vector<double> energy_change;
    std::vector<double> species_change;  // √Σ_s: ısısı küçük alevde tek işaret budur
};

// Hücre başına adım ipucu alan tepkime (ChemReaction): advance_hint(ρ, e, Y, T,
// Δt, ipucu&). Yoksa sözleşmenin advance'i kullanılır.
template <class R, class = void>
struct TakesStepHint : std::false_type {};
template <class R>
struct TakesStepHint<R, std::void_t<decltype(std::declval<const R&>().advance_hint(
                            0.0, 0.0, std::declval<double*>(), std::declval<double&>(), 0.0,
                            std::declval<double&>()))>> : std::true_type {};

// Nokta örtük kaynak: linearize(ρ, T, Y, ẇ, J); source(ρ, T, Y, ẇ).
// ẇ kg/(m³ s); J = ∂(ẇ_s/ρ)/∂Y_j (1/s), sabit p ve sabit h.
template <class R, class = void>
struct HasLinearize : std::false_type {};
template <class R>
struct HasLinearize<R, std::void_t<decltype(std::declval<const R&>().linearize(
                           0.0, 0.0, std::declval<const double*>(), std::declval<double*>(),
                           std::declval<double*>()))>> : std::true_type {};

// Tam türev (satır örtük adım): linearize_full(ρ, T, Y, ẇ, J_Y, J_T);
// J_Y = ∂ẇ_s/∂Y_j (sabit p, T), J_T = ∂ẇ_s/∂T (sabit p), kg/(m³ s) başına.
template <class R, class = void>
struct HasFullLinearize : std::false_type {};
template <class R>
struct HasFullLinearize<R, std::void_t<decltype(std::declval<const R&>().linearize_full(
                               0.0, 0.0, std::declval<const double*>(), std::declval<double*>(),
                               std::declval<double*>(), std::declval<double*>()))>>
    : std::true_type {};

struct SteadySettings {
    bool line_implicit = false;   // radyal satır örtük (rx_line_implicit.hpp)
    std::size_t sweeps = 2;       // satır süpürmesi (ileri, geri, …)
    double sa_cfl = 1.0;          // ν̃ adımı; ÖLÇÜLDÜ (levha): 1 söner, 5 ve 20 salınır
    double mu_t_relax = 0.3;      // satır örtükte μ_t güncellemesinin kesri
    bool adaptive = false;        // satır örtükte CFL'yi artışın büyüklüğü belirler
    std::size_t max_steps = 0;
    std::size_t step_offset = 0;
    double cfl_start = 0.6;
    double cfl_max = 0.6;
    std::size_t ramp_steps = 1;
    bool precondition = false;    // karar 22 Ara 21:55: varsayılan kapalı, portta açılır
    double precond_factor = 1.0;  // U_r ≥ katsayı · U_ref (akının U_ref'i değişmez)
    bool chemistry = true;
    std::size_t jacobian_interval = 1;
    double tol = 0.0;
    double rho_scale = 1.0;
    double energy_scale = 1.0;
    bool freeze_diffusion = false;  // difüzyon adımda bir kez (aşama 0)
    double max_change = 0.1;      // aşama başına |ΔT|/T ve |Δp|/p üst sınırı
};

struct SteadyResult {
    std::size_t steps = 0;
    bool converged = false;
    std::size_t clipped = 0;          // son adımda sıfırlanan negatif Y (hücre·tür)
    std::size_t limited = 0;          // son adımda küçültülen hücre
    std::size_t explosive = 0;        // son Jacobian'da Δτ'su küçültülen hücre
    double lowest_y = 0.0;            // son adımda sıfırlanan en negatif Y
    double cfl = 0.0;                 // satır örtük: son adımın CFL'si
    std::size_t rejected = 0;         // satır örtük: küçültülüp yinelenen adım
    std::vector<double> rho_residual, energy_residual, species_residual;
};

template <class Gas, class Reaction>
class RxSolver {
public:
    RxSolver(const axisym::AxisymMeshView& mesh, const Gas* gas, const Reaction* reaction,
             const CoreConfig& cfg, InletSpec inlet, OutletSpec outlet, WallSpec wall)
        : core_(mesh, gas, cfg, std::move(inlet), std::move(outlet), std::move(wall)),
          reaction_(reaction) {
        const std::size_t cells = core_.ni() * core_.nj();
        const std::size_t n = cells * core_.nv();
        cons_.assign(n, 0.0);
        start_.assign(n, 0.0);
        stage_.assign(n, 0.0);
        rate_.assign(n, 0.0);
        dt_.assign(cells, 0.0);
        if (TakesStepHint<Reaction>::value) hint_.assign(cells, 0.0);
        if (cfg.turbulence.spalart_allmaras) {
            sa_ = std::make_unique<SaTransport<Gas>>(core_, cfg.turbulence.inlet_ratio);
        }
    }
    // Taşınan ν̃ (yalnız Spalart–Allmaras); boş vektör: model yok.
    std::vector<double>* nu_tilde() noexcept { return sa_ ? &sa_->nu_tilde() : nullptr; }

    RxCore<Gas>& core() noexcept { return core_; }
    std::vector<double>& cons() noexcept { return cons_; }
    std::vector<double>& rate() noexcept { return rate_; }
    std::vector<double>& dt() noexcept { return dt_; }

    void residual() {
        HRMA_FPE_SCOPE(guard, "rx.residual");
        translate([&] {
            core_.load(view(cons_), "kalıntı girdisi");
            core_.residual(span(rate_));
        }, "kalıntı");
        guard.finish();
    }

    void local_dt(double cfl) {
        HRMA_FPE_SCOPE(guard, "rx.local_dt");
        core_.load(view(cons_), "yerel zaman adımı girdisi");
        core_.local_dt(cfl, span(dt_));
        guard.finish();
    }

    // Hücre başına ẇ_s (kg/m³ s) → out (hücre · ns).
    double sa_change() const noexcept { return sa_change_; }
    void production(const span_checked<double>& out) {
        HRMA_FPE_SCOPE(guard, "rx.production");
        core_.load(view(cons_), "tepkime hızı girdisi");
        const std::size_t ns = core_.ns();
        for (std::size_t v = 0; v < out.size(); ++v) out[v] = 0.0;
        core_.workers().run(core_.ni(), [&](std::size_t from, std::size_t to, int) {
            for (std::size_t i = from; i < to; ++i) {
                for (std::size_t j = 0; j < core_.nj(); ++j) {
                    const CellPrim& w = core_.cell(i, j);
                    reaction_->production_rates(w.rho, w.T, core_.cell_y(i, j),
                                                out.subspan((i * core_.nj() + j) * ns, ns).data());
                }
            }
        });
        guard.finish();
    }

    AdvanceResult advance(const AdvanceSettings& s) {
        HRMA_FPE_SCOPE(guard, "rx.advance");
        check(s);
        AdvanceResult out;
        out.rho_change.reserve(s.max_steps);
        out.energy_change.reserve(s.max_steps);
        out.species_change.reserve(s.max_steps);
        const std::size_t clipped0 = core_.clipped();
        // İpucu çağrılar arasında taşınmaz: aynı girdi aynı sonucu verir.
        std::fill(hint_.begin(), hint_.end(), 0.0);
        const bool timed = s.t_end >= 0.0;
        while (out.steps < s.max_steps && !(timed && out.time >= s.t_end)) {
            const std::size_t step = s.step_offset + out.steps;
            translate([&] { one_step(s, step, timed, out); }, "adım " + std::to_string(step));
            ++out.steps;
            if (s.tol > 0.0 && out.rho_change.back() < s.tol && out.energy_change.back() < s.tol &&
                out.species_change.back() < s.tol) {
                out.converged = true;
                break;
            }
        }
        out.reached_t_end = timed && out.time >= s.t_end;
        core_.load(view(cons_), "koşum sonu");
        out.clipped = core_.clipped() - clipped0;
        guard.finish();
        return out;
    }

    SteadyResult steady(const SteadySettings& s) {
        HRMA_FPE_SCOPE(guard, "rx.steady");
        if (core_.config().flux_form == FluxForm::kDoubleFlux) {
            throw std::invalid_argument("HRMA yanmalı akış: kararlı kip korunumlu akı ister "
                                        "('conservative' ya da 'ausm_up')");
        }
        if (s.precondition && core_.config().flux_form != FluxForm::kAusmUp) {
            throw std::invalid_argument("HRMA yanmalı akış: ön koşullama yalnız 'ausm_up' ile "
                                        "(HLLC sönümü a ile ölçeklenir)");
        }
        if (s.chemistry && !HasLinearize<Reaction>::value) {
            throw std::invalid_argument("HRMA yanmalı akış: kararlı kipte kimya için "
                                        "doğrusallaştırma gerekir (gerçek kimya nesnesi)");
        }
        AdvanceSettings a;
        a.cfl_start = s.cfl_start;
        a.cfl_max = s.cfl_max;
        a.ramp_steps = s.ramp_steps;
        a.tol = s.tol;
        a.rho_scale = s.rho_scale;
        a.energy_scale = s.energy_scale;
        check(a);
        if (!std::isfinite(s.precond_factor) || !(s.precond_factor > 0.0)) {
            throw std::invalid_argument("HRMA yanmalı akış: precond_factor > 0 olmalı");
        }
        if (s.jacobian_interval < 1 || !(s.max_change > 0.0) || !(s.max_change < 1.0)) {
            throw std::invalid_argument("HRMA yanmalı akış: jacobian_interval ≥ 1, 0 < max_change < 1");
        }
        if (s.line_implicit) check_line(s);
        const std::size_t cells = core_.ni() * core_.nj(), ns = core_.ns();
        ur2_.assign(cells, 0.0);
        frozen_.assign(cells * (kFlowVars + ns), 0.0);
        source_.assign(cells * ns, 0.0);
        if (s.chemistry) {
            lu_.assign(cells * ns * ns, 0.0);
            pivot_.assign(cells * ns, 0);
            jacobian_.assign(ns * ns * static_cast<std::size_t>(Workers::kMax), 0.0);
            safe_.assign(cells, 0.0);
        }
        if (s.line_implicit) local_.assign(cells, 1.0);
        SteadyResult out;
        translate([&] {
            core_.load(view(cons_), "kararlı kip girdisi");
            if (core_.config().turbulence.mixing_length || sa_) core_.residual(span(rate_));  // gradyan
            if (sa_) {
                if (*std::max_element(sa_->nu_tilde().begin(), sa_->nu_tilde().end()) <= 0.0) sa_->fill_default();
                sa_->viscosity();
                sa_->publish();
            }
        }, "kararlı kip başı");
        while (out.steps < s.max_steps) {
            const std::size_t step = s.step_offset + out.steps;
            translate([&] { s.line_implicit ? line_step(s, step, out) : steady_step(s, step, out); },
                      "kararlı adım " + std::to_string(step));
            ++out.steps;
            if (s.tol > 0.0 && out.limited == 0 && out.rho_residual.back() < s.tol &&
                out.energy_residual.back() < s.tol && out.species_residual.back() < s.tol) {
                out.converged = true;
                break;
            }
        }
        translate([&] {
            core_.residual(span(rate_));  // sınır bütçesi ve duvar son durumdan
            core_.store(span(cons_));
        }, "kararlı kip sonu");
        guard.finish();
        return out;
    }

    // SINAMA: satır örtük adımın kurulmuş (çarpanlanmamış) blokları, zaman terimi
    // yok sayılacak kadar büyük Δτ ile. diag (hücre, n, n), links (4, hücre, n, n):
    // komşu sırası i−1, i+1, j−1, j+1. Bilinmeyenler (p, u_z, u_r, T, Y).
    void line_blocks(bool chemistry, std::vector<double>& diag, std::vector<double>& links) {
        HRMA_FPE_SCOPE(guard, "rx.line_blocks");
        SteadySettings s;
        s.line_implicit = true;
        s.chemistry = chemistry;
        check_line(s);
        const std::size_t cells = core_.ni() * core_.nj(), ns = core_.ns(), n = kFlowVars + ns;
        ur2_.assign(cells, 0.0);
        source_.assign(cells * ns, 0.0);
        jacobian_.assign(ns * ns * static_cast<std::size_t>(Workers::kMax), 0.0);
        diag.assign(cells * n * n, 0.0);
        links.assign(4 * cells * n * n, 0.0);
        translate([&] {
            core_.load(view(cons_), "satır blokları");
            core_.residual(span(rate_));
            line_->pseudo_dt(1e30, false, core_.config().u_ref, dt_, ur2_);
            line_->assemble(dt_, ur2_, [&](std::size_t c, double* D, double V, int part) {
                line_chemistry(s, c, D, V, part);
            });
            for (std::size_t c = 0; c < cells; ++c) {
                std::copy_n(line_->diagonal(c), n * n, diag.data() + c * n * n);
                for (int k = 0; k < 4; ++k) {
                    line_->link_block(c, k, links.data() + (static_cast<std::size_t>(k) * cells + c) * n * n);
                }
            }
        }, "satır blokları");
        guard.finish();
    }

private:
    // Bir parçanın sayaçları; toplamları iş parçacığı sayısından bağımsızdır.
    struct Tally {
        std::size_t clipped = 0, limited = 0, explosive = 0;
        double lowest_y = 0.0;
    };

    void steady_step(const SteadySettings& s, std::size_t step, SteadyResult& out) {
        static constexpr double kAlpha[3] = {0.1918, 0.4929, 1.0};
        const std::size_t ns = core_.ns(), nv = core_.nv(), nj = core_.nj(), ni = core_.ni();
        const std::size_t cells = ni * nj, n0 = kFlowVars + ns;
        const Gas& gas = core_.gas();
        const double ramp =
            std::min(1.0, static_cast<double>(step) / static_cast<double>(s.ramp_steps));
        if (core_.config().turbulence.mixing_length) core_.update_mixing_length();
        if (sa_) sa_change_ = sa_->step(s.sa_cfl);
        if (!s.chemistry || out.steps % s.jacobian_interval == 0) out.explosive = 0;
        const bool fresh = !s.chemistry || out.steps % s.jacobian_interval == 0;
        if (fresh) {
            core_.steady_dt(s.cfl_start + (s.cfl_max - s.cfl_start) * ramp, s.precondition,
                            s.precond_factor * core_.config().u_ref, span(dt_), span(ur2_));
        }
        Tally tally[Workers::kMax];
        core_.workers().run(cells, [&](std::size_t from, std::size_t to, int part) {
            double* const J = jacobian_.data() + static_cast<std::size_t>(part) * ns * ns;
            for (std::size_t c = from; c < to; ++c) {
                const CellPrim& w = core_.cell(c / nj, c % nj);
                const double* y = core_.cell_y(c / nj, c % nj);
                double* f = frozen_.data() + c * n0;
                f[0] = w.p;
                f[1] = w.T;
                f[2] = w.uz;
                f[3] = w.ur;
                for (std::size_t q = 0; q < ns; ++q) f[kFlowVars + q] = y[q];
                if constexpr (HasLinearize<Reaction>::value) {
                    if (!s.chemistry) continue;
                    double* wdot = source_.data() + c * ns;
                    if (!fresh) {
                        reaction_->source(w.rho, w.T, y, wdot);
                        continue;
                    }
                    reaction_->linearize(w.rho, w.T, y, wdot, J);
                    factor_cell(c, ns, J, tally[part]);
                } else {
                    (void)J;
                }
            }
        });
        for (const Tally& t : tally) out.explosive += t.explosive;
        out.clipped = out.limited = 0;
        out.lowest_y = 0.0;
        for (int stage = 0; stage < 3; ++stage) {
            core_.residual(span(rate_), 1.0, s.freeze_diffusion && stage > 0);
            if (stage > 0) add_sources(s);
            if (stage == 0) measure_residual(s, cells, out);
            core_.workers().run(cells, [&](std::size_t from, std::size_t to, int part) {
                for (std::size_t c = from; c < to; ++c) {
                    update_cell(s, c, c / nj, c % nj, kAlpha[stage] * dt_[c],
                                rate_.data() + c * nv, gas, tally[part]);
                }
            });
        }
        for (const Tally& t : tally) {
            out.clipped += t.clipped;
            out.limited += t.limited;
            out.lowest_y = std::min(out.lowest_y, t.lowest_y);
        }
    }

    void check_line(const SteadySettings& s) {
        if (core_.config().flux_form != FluxForm::kAusmUp) {
            throw std::invalid_argument("HRMA yanmalı akış: satır örtük adım yalnız 'ausm_up' ile");
        }
        if (s.sweeps < 1 || s.sweeps > 20) {
            throw std::invalid_argument("HRMA yanmalı akış: sweeps 1–20 olmalı");
        }
        if (!(s.mu_t_relax > 0.0) || !(s.mu_t_relax <= 1.0)) {
            throw std::invalid_argument("HRMA yanmalı akış: 0 < mu_t_relax ≤ 1 olmalı");
        }
        if (s.chemistry && !HasFullLinearize<Reaction>::value) {
            throw std::invalid_argument("HRMA yanmalı akış: satır örtük adımda kimya için tam "
                                        "türev gerekir (gerçek kimya nesnesi)");
        }
        if (!line_) line_ = std::make_unique<LineImplicit<Gas>>(core_);
    }

    // Radyal satır örtük tek adım: gerçek kalıntı bir kez, matris her
    // jacobian_interval adımda bir.
    void line_step(const SteadySettings& s, std::size_t step, SteadyResult& out) {
        const std::size_t ns = core_.ns(), nv = core_.nv(), nj = core_.nj(), cells = core_.ni() * nj;
        const Gas& gas = core_.gas();
        const double ramp =
            std::min(1.0, static_cast<double>(step) / static_cast<double>(s.ramp_steps));
        if (core_.config().turbulence.mixing_length) core_.update_mixing_length(s.mu_t_relax);
        if (sa_) sa_change_ = sa_->step(s.sa_cfl);
        core_.residual(span(rate_));
        const bool fresh = out.steps % s.jacobian_interval == 0;
        if (out.steps == 0) out.cfl = s.cfl_start;
        if (!s.adaptive) out.cfl = s.cfl_start * std::pow(s.cfl_max / s.cfl_start, ramp);
        add_sources(s);
        measure_residual(s, cells, out);
        core_.workers().each(cells, [&](std::size_t c) {
            const CellPrim& w = core_.cell(c / nj, c % nj);
            const double* y = core_.cell_y(c / nj, c % nj);
            const double* r = rate_.data() + c * nv;
            double* b = line_->right(c);
            const double V = core_.volume(c);
            const double H = gas.enthalpy(w.T, y) + 0.5 * (w.uz * w.uz + w.ur * w.ur);
            const double mz = r[1] - w.uz * r[0], mr = r[2] - w.ur * r[0];
            double heat = r[3] - H * r[0] - w.uz * mz - w.ur * mr;
            for (std::size_t q = 0; q < ns; ++q) {
                const double v = r[kFlowVars + q] + (s.chemistry ? source_[c * ns + q] : 0.0) - y[q] * r[0];
                heat -= gas.enthalpy_species(static_cast<int>(q), w.T) * v;
                b[kFlowVars + q] = V * v;
            }
            b[0] = V * r[0];
            b[1] = V * mz;
            b[2] = V * mr;
            b[3] = V * heat;
        });
        const std::size_t few = cells / 50;   // %2: tek tük hücre adımı küçültmez
        for (int trial = 0;; ++trial) {
            if (fresh || trial > 0) {
                line_->pseudo_dt(out.cfl, s.precondition, s.precond_factor * core_.config().u_ref,
                                 dt_, ur2_);
                for (std::size_t c = 0; c < cells; ++c) dt_[c] *= local_[c];
                line_->assemble(dt_, ur2_, [&](std::size_t c, double* D, double V, int part) {
                    line_chemistry(s, c, D, V, part);
                });
                line_->factor();
            }
            line_->solve(s.sweeps);
            if (!s.adaptive) break;
            std::size_t part_count[Workers::kMax] = {};
            core_.workers().run(cells, [&](std::size_t from, std::size_t to, int part) {
                for (std::size_t c = from; c < to; ++c) part_count[part] += line_scale(s, c) < 1.0;
            });
            std::size_t large = 0;
            for (const std::size_t v : part_count) large += v;
            if (large <= few || trial == 30) {
                if (2 * large <= few && trial == 0) out.cfl = std::min(s.cfl_max, 1.25 * out.cfl);
                for (std::size_t c = 0; c < cells; ++c) {
                    local_[c] = line_scale(s, c) < 1.0 ? std::max(1e-6, 0.5 * local_[c])
                                                       : std::min(1.0, 1.5 * local_[c]);
                }
                break;
            }
            out.cfl *= 0.5;
            ++out.rejected;
        }
        Tally tally[Workers::kMax];
        core_.workers().run(cells, [&](std::size_t from, std::size_t to, int part) {
            for (std::size_t c = from; c < to; ++c) apply_line(s, c, tally[part]);
        });
        out.clipped = out.limited = 0;
        out.lowest_y = 0.0;
        for (const Tally& t : tally) {
            out.clipped += t.clipped;
            out.limited += t.limited;
            out.lowest_y = std::min(out.lowest_y, t.lowest_y);
        }
    }

    // −V ∂ẇ/∂(T, Y) tür satırlarına, +V Σh_s ∂ẇ_s ısı satırına.
    void line_chemistry(const SteadySettings& s, std::size_t c, double* D, double V, int part) {
        if constexpr (HasFullLinearize<Reaction>::value) {
            if (!s.chemistry) return;
            const std::size_t ns = core_.ns(), nj = core_.nj(), n = kFlowVars + ns;
            const CellPrim& w = core_.cell(c / nj, c % nj);
            double* const J = jacobian_.data() + static_cast<std::size_t>(part) * ns * ns;
            double JT[kMaxSpecies];
            reaction_->linearize_full(w.rho, w.T, core_.cell_y(c / nj, c % nj),
                                      source_.data() + c * ns, J, JT);
            for (std::size_t q = 0; q < ns; ++q) {
                const double h = core_.gas().enthalpy_species(static_cast<int>(q), w.T);
                double* const row = D + (kFlowVars + q) * n;
                row[3] -= V * JT[q];
                D[3 * n + 3] += V * h * JT[q];
                for (std::size_t j = 0; j < ns; ++j) {
                    row[kFlowVars + j] -= V * J[q * ns + j];
                    D[3 * n + kFlowVars + j] += V * h * J[q * ns + j];
                }
            }
        } else {
            (void)s;
            (void)c;
            (void)D;
            (void)V;
            (void)part;
        }
    }

    // Artışın uygulanacak kesri: |ΔT|/T ve |Δp|/p ≤ max_change; Y_s, −kUndershoot'un
    // altına inmez (kırpılan tür enerjiyi bozar: ÖLÇÜLDÜ, Y −0,4'e düşünce T denge
    // sıcaklığının 2500 K üstüne çıktı).
    static constexpr double kUndershoot = 1.0e-4;
    double line_scale(const SteadySettings& s, std::size_t c) const {
        const std::size_t ns = core_.ns(), nj = core_.nj();
        auto& core = const_cast<RxCore<Gas>&>(core_);
        const CellPrim& w = core.cell(c / nj, c % nj);
        const double* y = core.cell_y(c / nj, c % nj);
        const double* d = line_->delta(c);
        double scale = 1.0;
        const double worst = std::max(std::fabs(d[3]) / w.T, std::fabs(d[0]) / w.p);
        if (!std::isfinite(worst)) return 0.0;
        if (worst > s.max_change) scale = s.max_change / worst;
        for (std::size_t q = 0; q < ns; ++q) {
            const double v = d[kFlowVars + q];
            if (y[q] + v < -kUndershoot) scale = std::min(scale, (y[q] + kUndershoot) / -v);
        }
        return scale;
    }

    void apply_line(const SteadySettings& s, std::size_t c, Tally& out) {
        const std::size_t ns = core_.ns(), i = c / core_.nj(), j = c % core_.nj();
        const CellPrim w = core_.cell(i, j);
        const double* y = core_.cell_y(i, j);
        const double* d = line_->delta(c);
        const double scale = line_scale(s, c);
        if (!(scale > 0.0)) throw_state("satır örtük artış", i, j, w.rho, w.p, w.T);
        if (scale < 1.0) ++out.limited;
        double yn[kMaxSpecies];
        double sum = 0.0;
        for (std::size_t q = 0; q < ns; ++q) {
            yn[q] = y[q] + scale * d[kFlowVars + q];
            if (yn[q] < 0.0) {
                if (yn[q] < -kNegativeYTol) {
                    ++out.clipped;
                    out.lowest_y = std::min(out.lowest_y, yn[q]);
                }
                yn[q] = 0.0;
            }
            sum += yn[q];
        }
        for (std::size_t q = 0; q < ns; ++q) yn[q] /= sum;
        core_.put(i, j, w.p + scale * d[0], w.T + scale * d[3], w.uz + scale * d[1],
                  w.ur + scale * d[2], yn);
    }

    // I − Δτ J çarpanlaması. Patlayan kimya kipi (λ > 0) için Δτ λ ≤ ~½ gerekir:
    // Δτ λ → 1'de matris tekildir, ötesinde artış işaret değiştirir (ÖLÇÜLDÜ:
    // tutuşan düzgün gazda Y −5e-3'e düştü, alev söndü). λ, ters matrisin kuvvet
    // yinelemesiyle sezilir (1/(1 − Δτ λ) ≥ 2 ya da eksi); sezgi yalnız
    // ½ ≤ Δτ λ < 2'de çalıştığı için Δτ hep ALTTAN, ikişer kat büyütülerek
    // aranır: ilk adımda 2^−24'ten tarama, sonra önceki güvenli adımın iki katı.
    // Yalnız sözde zamanı etkiler.
    void factor_cell(std::size_t c, std::size_t ns, const double* J, Tally& out) {
        const double target = dt_[c];
        const bool first = !(safe_[c] > 0.0);
        double h = first ? target * 0x1p-24 : std::min(target, 2.0 * safe_[c]);
        if (first) {
            double good = 0.0;
            while (factor_at(c, ns, J, h)) {
                good = h;
                if (h >= target) break;
                h = std::min(target, 2.0 * h);
            }
            h = good > 0.0 ? good : h;
        }
        for (int trial = 0; !factor_at(c, ns, J, h); ++trial) {
            if (trial == 60) throw ChemistryError("nokta örtük kimya: sözde adım 60 kez yarılandı");
            h *= 0.5;
        }
        if (h < target) ++out.explosive;
        dt_[c] = safe_[c] = h;
    }

    // false: matris tekil ya da patlayan kip Δτ'ya göre hızlı.
    bool factor_at(std::size_t c, std::size_t ns, const double* J, double h) {
        if constexpr (HasLinearize<Reaction>::value) {
            const int n = static_cast<int>(ns);
            double* A = lu_.data() + c * ns * ns;
            int* pivot = pivot_.data() + c * ns;
            for (std::size_t q = 0; q < ns * ns; ++q) A[q] = -h * J[q];
            for (std::size_t q = 0; q < ns; ++q) A[q * ns + q] += 1.0;
            if (!Reaction::factor(A, n, pivot)) return false;
            double v[kMaxSpecies], before[kMaxSpecies];
            for (std::size_t q = 0; q < ns; ++q) v[q] = q % 2 == 0 ? 1.0 : 0.7;
            for (int k = 0; k < 6; ++k) {
                double n0 = 0.0, n1 = 0.0, dot = 0.0;
                for (std::size_t q = 0; q < ns; ++q) before[q] = v[q];
                Reaction::solve(A, n, pivot, v);
                for (std::size_t q = 0; q < ns; ++q) {
                    n0 += before[q] * before[q];
                    n1 += v[q] * v[q];
                    dot += v[q] * before[q];
                }
                if (k >= 2 && !(n1 <= 4.0 * n0 && dot >= 0.0)) return false;
                const double scale = n1 > 0.0 ? 1.0 / std::sqrt(n1) : 1.0;
                for (std::size_t q = 0; q < ns; ++q) v[q] *= scale;
            }
            return true;
        } else {
            (void)c;
            (void)ns;
            (void)J;
            (void)h;
            return true;
        }
    }

    void add_sources(const SteadySettings& s) {
        if constexpr (HasLinearize<Reaction>::value) {
            if (!s.chemistry) return;
            const std::size_t ns = core_.ns(), nj = core_.nj();
            core_.workers().run(core_.ni() * nj, [&](std::size_t from, std::size_t to, int) {
                for (std::size_t c = from; c < to; ++c) {
                    const CellPrim& w = core_.cell(c / nj, c % nj);
                    reaction_->source(w.rho, w.T, core_.cell_y(c / nj, c % nj), source_.data() + c * ns);
                }
            });
        } else {
            (void)s;
        }
    }

    // Gerçek kalıntı (ön koşulsuz, kaynaklı): iki kipte aynı ölçü.
    void measure_residual(const SteadySettings& s, std::size_t cells, SteadyResult& out) const {
        const std::size_t ns = core_.ns(), nv = core_.nv();
        double volume = 0.0, sr = 0.0, se = 0.0, sy = 0.0;
        for (std::size_t c = 0; c < cells; ++c) {
            const double v = core_.volume(c);
            const double* r = rate_.data() + c * nv;
            volume += v;
            sr += r[0] * r[0] * v;
            se += r[3] * r[3] * v;
            for (std::size_t q = 0; q < ns; ++q) {
                const double d = r[kFlowVars + q] + (s.chemistry ? source_[c * ns + q] : 0.0);
                sy += d * d * v;
            }
        }
        out.rho_residual.push_back(std::sqrt(sr / volume) / s.rho_scale);
        out.energy_residual.push_back(std::sqrt(se / volume) / s.energy_scale);
        out.species_residual.push_back(std::sqrt(sy / volume) / s.rho_scale);
    }

    // Tek hücre, tek aşama: rx_precond.hpp başlığındaki Γ⁻¹ R.
    void update_cell(const SteadySettings& s, std::size_t c, std::size_t i, std::size_t j,
                     double dt, const double* r, const Gas& gas, Tally& out) {
        const std::size_t ns = core_.ns();
        const CellPrim w = core_.cell(i, j);
        const double* y = core_.cell_y(i, j);
        const double* q0 = frozen_.data() + c * (kFlowVars + ns);
        double dy[kMaxSpecies];
        for (std::size_t q = 0; q < ns; ++q) {
            const double src = s.chemistry ? source_[c * ns + q] : 0.0;
            dy[q] = (r[kFlowVars + q] + src - y[q] * r[0]) / w.rho;
        }
        if constexpr (HasLinearize<Reaction>::value) {
            if (s.chemistry) {
                Reaction::solve(lu_.data() + c * ns * ns, static_cast<int>(ns),
                                pivot_.data() + c * ns, dy);
            }
        }
        const double R = gas.gas_constant(y);
        const double cp = gas.cp(w.T, y);
        const double H = gas.enthalpy(w.T, y) + 0.5 * (w.uz * w.uz + w.ur * w.ur);
        const double mz = r[1] - w.uz * r[0], mr = r[2] - w.ur * r[0];
        double heat = r[3] - H * r[0] - w.uz * mz - w.ur * mr;
        double gas_rate = 0.0;
        for (std::size_t q = 0; q < ns; ++q) {
            heat -= gas.enthalpy_species(static_cast<int>(q), w.T) * w.rho * dy[q];
            gas_rate += core_.species_constant(q) * dy[q];
        }
        const double dp = ur2_[c] * (r[0] + heat / (cp * w.T) + w.rho * gas_rate / R);
        const double dT = (heat + dp) / (w.rho * cp);
        double scale = 1.0;
        const double worst = std::max(std::fabs(dT) / q0[1], std::fabs(dp) / q0[0]) * dt;
        if (worst > s.max_change) {
            scale = s.max_change / worst;
            ++out.limited;
        }
        const double h = scale * dt;
        double yn[kMaxSpecies];
        double sum = 0.0;
        for (std::size_t q = 0; q < ns; ++q) {
            yn[q] = q0[kFlowVars + q] + h * dy[q];
            if (yn[q] < 0.0) {
                if (yn[q] < -kNegativeYTol) {
                    ++out.clipped;
                    out.lowest_y = std::min(out.lowest_y, yn[q]);
                }
                yn[q] = 0.0;
            }
            sum += yn[q];
        }
        for (std::size_t q = 0; q < ns; ++q) yn[q] /= sum;
        core_.put(i, j, q0[0] + h * dp, q0[1] + h * dT, q0[2] + h * mz / w.rho,
                  q0[3] + h * mr / w.rho, yn);
    }

    static span_checked<double> span(std::vector<double>& v) noexcept {
        return span_checked<double>(v.data(), v.size());
    }
    static span_checked<const double> view(const std::vector<double>& v) noexcept {
        return span_checked<const double>(v.data(), v.size());
    }

    // Adlı istisnaya adım bilgisi ekler; euler sınır işlevlerinin istisnası da
    // bu çekirdeğin adıyla çıkar.
    template <class F>
    static void translate(const F& f, const std::string& where) {
        try {
            f();
        } catch (const euler::NonPhysicalState& e) {
            throw NonPhysicalState(std::string(e.what()) + " [" + where + "]");
        } catch (const NonPhysicalState& e) {
            throw NonPhysicalState(std::string(e.what()) + " [" + where + "]");
        } catch (const SpeciesError& e) {
            throw SpeciesError(std::string(e.what()) + " [" + where + "]");
        } catch (const ChemistryError& e) {
            throw ChemistryError(std::string(e.what()) + " [" + where + "]");
        } catch (const std::runtime_error& e) {  // gazın kendi istisnası (ör. taşınım verisi)
            throw NonPhysicalState(std::string(e.what()) + " [" + where + "]");
        }
    }

    static void check(const AdvanceSettings& s) {
        const auto fail = [](const char* t) {
            throw std::invalid_argument(std::string("HRMA yanmalı akış ilerletme: ") + t);
        };
        if (!std::isfinite(s.cfl_start) || !std::isfinite(s.cfl_max) || !(s.cfl_start > 0.0) ||
            !(s.cfl_max > 0.0)) fail("CFL sonlu ve pozitif olmalı");
        if (s.ramp_steps < 1) fail("ramp_steps ≥ 1 olmalı");
        if (!std::isfinite(s.t_end)) fail("t_end sonlu olmalı");
        if (s.t_end >= 0.0 && !s.global_dt) fail("t_end zaman doğru koşumdur; global_dt gerekir");
        if (!std::isfinite(s.tol) || !(s.tol >= 0.0)) fail("tol ≥ 0 olmalı");
        if (!std::isfinite(s.rho_scale) || !std::isfinite(s.energy_scale) ||
            !(s.rho_scale > 0.0) || !(s.energy_scale > 0.0)) fail("ölçekler pozitif olmalı");
    }

    void chemistry(double fraction, AdvanceResult& out, bool loaded, const char* where) {
        if (!loaded) core_.load(view(cons_), where);
        long long steps[Workers::kMax] = {};
        core_.workers().run(core_.ni(), [&](std::size_t from, std::size_t to, int part) {
            steps[part] = chemistry_rows(fraction, where, from, to);
        });
        for (const long long n : steps) out.chemistry_steps += n;
    }

    long long chemistry_rows(double fraction, const char* where, std::size_t from, std::size_t to) {
        const std::size_t ns = core_.ns(), nv = core_.nv(), nj = core_.nj();
        const auto u = span(cons_);
        long long total = 0;
        for (std::size_t i = from; i < to; ++i) {
            for (std::size_t j = 0; j < nj; ++j) {
                const std::size_t c = i * nj + j;
                CellPrim& w = core_.cell(i, j);
                double* y = core_.cell_y(i, j);
                const auto cell = u.subspan(c * nv, nv);
                const double e = (cell[3] - 0.5 * w.rho * (w.uz * w.uz + w.ur * w.ur)) / w.rho;
                double T = w.T;
                int inner = 0;
                try {
                    if constexpr (TakesStepHint<Reaction>::value) {
                        inner = reaction_->advance_hint(w.rho, e, y, T, fraction * dt_[c], hint_[c]);
                    } else {
                        inner = reaction_->advance(w.rho, e, y, T, fraction * dt_[c]);
                    }
                } catch (const std::exception& ex) {  // kimyanın kendi istisnası: hücre eklenir
                    char text[512];
                    std::snprintf(text, sizeof(text), "%s [%s; i=%zu, j=%zu, rho=%.6g, T=%.6g]",
                                  ex.what(), where, i, j, w.rho, w.T);
                    throw ChemistryError(text);
                }
                if (inner == 0) continue;  // sözleşme: 0 iç adım = bileşim değişmedi
                total += inner;
                w.T = T;                   // sonraki ters çözümün tahmini
                for (std::size_t s = 0; s < ns; ++s) cell[kFlowVars + s] = w.rho * y[s];
            }
        }
        return total;
    }

    void one_step(const AdvanceSettings& s, std::size_t step, bool timed, AdvanceResult& out) {
        const std::size_t nv = core_.nv(), ns = core_.ns();
        const std::size_t cells = core_.ni() * core_.nj();
        const bool frozen = core_.config().flux_form == FluxForm::kDoubleFlux;
        const auto u = span(cons_);
        const auto u0 = span(start_);
        const auto u1 = span(stage_);
        const auto r = span(rate_);
        const auto h = span(dt_);
        core_.load(view(cons_), "adım başı");
        const double ramp =
            std::min(1.0, static_cast<double>(step) / static_cast<double>(s.ramp_steps));
        core_.local_dt(s.cfl_start + (s.cfl_max - s.cfl_start) * ramp, h);
        if (s.global_dt) {
            double dt = std::numeric_limits<double>::max();
            for (std::size_t c = 0; c < cells; ++c) dt = std::min(dt, h[c]);
            const bool last = timed && dt >= s.t_end - out.time;
            if (last) dt = s.t_end - out.time;
            for (std::size_t c = 0; c < cells; ++c) h[c] = dt;
            out.time = last ? s.t_end : out.time + dt;
        }
        const Workers& workers = core_.workers();
        workers.each(u.size(), [&](std::size_t k) { u0[k] = u[k]; });

        if (s.chemistry) {
            chemistry(0.5, out, true, "1. kimya yarım adımı");
            core_.load(view(cons_), "taşınım başı");
        }
        // SSP-RK2 (Gottlieb & Shu 1998). Çift akıda γ*, e0* bu yüklemeden donar.
        core_.residual(r);
        workers.each(cells, [&](std::size_t c) {
            for (std::size_t v = 0; v < nv; ++v)
                u1[c * nv + v] = u[c * nv + v] + h[c] * r[c * nv + v];
        });
        if (frozen) core_.load_frozen(view(stage_), "2. aşama");
        else core_.load(view(stage_), "2. aşama");
        core_.residual(r, 0.5);
        workers.each(cells, [&](std::size_t c) {
            for (std::size_t v = 0; v < nv; ++v)
                u[c * nv + v] = 0.5 * (u[c * nv + v] + u1[c * nv + v] + h[c] * r[c * nv + v]);
        });
        normalize(u, ns, nv, cells, out);
        if (frozen) reset_energy(u, nv);
        if (s.chemistry) chemistry(0.5, out, false, "2. kimya yarım adımı");
        measure(s, u, u0, h, nv, cells, out);
    }

    // ΣρY_s = ρ: sapma yuvarlamadır (ölçülür); sınırı aşarsa adlı istisna.
    void normalize(const span_checked<double>& u, std::size_t ns, std::size_t nv,
                   std::size_t cells, AdvanceResult& out) const {
        double worst[Workers::kMax] = {};
        core_.workers().run(cells, [&](std::size_t from, std::size_t to, int part) {
            for (std::size_t c = from; c < to; ++c) {
                const auto cell = u.subspan(c * nv, nv);
                double sum = 0.0;
                for (std::size_t s = 0; s < ns; ++s) sum += cell[kFlowVars + s];
                const double ratio = sum / cell[0];
                const double err = std::fabs(ratio - 1.0);
                if (!std::isfinite(err) || err > kSumYTol) {
                    throw_species("ΣY = 1 bozuldu", c / core_.nj(), c % core_.nj(), -1, ratio);
                }
                worst[part] = std::max(worst[part], err);
                for (std::size_t s = 0; s < ns; ++s) cell[kFlowVars + s] /= ratio;
            }
        });
        for (const double e : worst) out.max_sum_y_error = std::max(out.max_sum_y_error, e);
    }

    void reset_energy(const span_checked<double>& u, std::size_t nv) {
        core_.load_frozen(view(cons_), "taşınım sonu");
        core_.workers().each(core_.ni(), [&](std::size_t i) {
            for (std::size_t j = 0; j < core_.nj(); ++j) {
                const std::size_t c = i * core_.nj() + j;
                const CellPrim& w = core_.cell(i, j);
                const double* y = core_.cell_y(i, j);
                const double R = core_.gas().gas_constant(y);
                const double e = core_.gas().enthalpy(w.T, y) - R * w.T;
                u[c * nv + 3] = w.rho * e + 0.5 * w.rho * (w.uz * w.uz + w.ur * w.ur);
            }
        });
    }

    void measure(const AdvanceSettings& s, const span_checked<double>& u,
                 const span_checked<double>& u0, const span_checked<double>& h, std::size_t nv,
                 std::size_t cells, AdvanceResult& out) const {
        double volume = 0.0, sr = 0.0, se = 0.0, sy = 0.0;
        for (std::size_t c = 0; c < cells; ++c) {
            const double v = core_.volume(c);
            const double dr = (u[c * nv] - u0[c * nv]) / h[c];
            const double de = (u[c * nv + 3] - u0[c * nv + 3]) / h[c];
            volume += v;
            sr += dr * dr * v;
            se += de * de * v;
            for (std::size_t q = kFlowVars; q < nv; ++q) {
                const double dy = (u[c * nv + q] - u0[c * nv + q]) / h[c];
                sy += dy * dy * v;
            }
        }
        out.rho_change.push_back(std::sqrt(sr / volume) / s.rho_scale);
        out.energy_change.push_back(std::sqrt(se / volume) / s.energy_scale);
        out.species_change.push_back(std::sqrt(sy / volume) / s.rho_scale);
    }

    RxCore<Gas> core_;
    const Reaction* reaction_;
    std::vector<double> cons_, start_, stage_, rate_, dt_;
    std::vector<double> ur2_, frozen_, source_, lu_, jacobian_, safe_;  // kararlı kip
    std::vector<double> local_;                                         // satır örtük: hücre Δτ çarpanı
    std::unique_ptr<SaTransport<Gas>> sa_;
    double sa_change_ = 0.0;
    std::unique_ptr<LineImplicit<Gas>> line_;  // yalnız satır örtük kip istenince
    std::vector<int> pivot_;
    std::vector<double> hint_;  // s, hücre başına (yalnız TakesStepHint)
};

}  // namespace hrma::native::rx
