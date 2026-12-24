// e3_unsteady.hpp — 3B zaman doğru sürücü: BDF2 + ikili zaman adımı.
//
// İç yineleme kararlı çözücünün Newton–Krylov parçalarıdır (e3_solver.hpp
// `Steady`): aynı matrissiz J·v, aynı önkoşul (Euler'de noktasal, viskozda satır
// süpürmesi), aynı adım sınırı. Fark, köşegendir: V/Δt yerine V(1/Δτ + c₀/Δt).
// Zaman terimi doğrusal olduğundan J·v'de sonlu farkla değil TAM girer: `R_`
// yalnız uzamsal kalıntıyı tutar, `dt_` = 1/(1/Δτ + c₀/Δt).
//
// SATIR AĞIRLIĞI: GMRES toplam normu en küçülttüğünden, artığı küçük kalan
// denklem (tipik olarak SA ya da enine momentum) iki onluk düşmeden toplam düşebilir.
// Her denklem adım başındaki kendi normuna bölünür; iç ölçüt de aynı normlara bakar.
//
// DONDURMA: `freeze_after` onluk düşüşten sonra sınırlayıcı seçimi ve φ dondurulur
// (minmod'un iki eğim arasında atlaması Newton'u durdurmasın). Dondurulmuş denklem
// hedefe inince seçim ÇÖZÜLÜR ve CANLI artık ölçülür; o da hedefteyse adım biter,
// değilse yeniden dondurulur (en çok `freeze_rounds`), sonra canlı sürülür. Kabul
// edilen adım daima canlı denklemi sağlar: dondurmanın yapay sönümü olamaz.
//
// DURUM: Uⁿ, Uⁿ⁻¹, Uⁿ⁻² ve son iki Δt. `step` başarısızsa ya da kesilirse bunlar
// DEĞİŞMEZ. Adım yalnız bu durumun, ayarın ve sınır verisinin işlevidir (adımlar
// arası gizli bellek yok): ara kayıttan sürdürülen koşu bit-aynıdır.
//
// SINIR ZAMANA BAĞLIYSA çağıran `step`ten önce tⁿ⁺¹ değerini verir; BDF2
// uzamsal kalıntıyı tⁿ⁺¹'de alır.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <limits>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include "bdf2.hpp"
#include "dualtime.hpp"
#include "e3_solver.hpp"
#include "fpe.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::e3 {

// Zaman geçmişi (ara kaydın tamamı). dt1 = tⁿ−tⁿ⁻¹, dt2 = tⁿ⁻¹−tⁿ⁻²; yoksa 0.
struct TimeHistory {
    std::vector<double> now, back, older;
    double dt1 = 0.0;
    double dt2 = 0.0;
    double time = 0.0;
    long steps = 0;
};

// Başlangıçta verilmesi gereken Krylov ayarı (bellek kurucuda ayrılır).
inline implicit::NewtonOptions unsteady_newton_options(int krylov_vectors) {
    implicit::NewtonOptions o;
    o.gmres_max_iterations = krylov_vectors;
    return o;
}

template <class Kernel, class Sweep>
class Unsteady : private Steady<Kernel, Sweep> {
    using Base = Steady<Kernel, Sweep>;
    using Norms = unsteady::EquationNorms;

public:
    Unsteady(Kernel& kernel, const Reference& ref, int krylov_vectors)
        : Base(kernel, unsteady_newton_options(krylov_vectors), ref),
          U_(this->n_),
          star_(this->n_),
          scratch_(this->n_) {}

    bool started() const noexcept { return !h_.now.empty(); }
    const TimeHistory& history() const noexcept { return h_; }

    // Sınır verisi, kaynak ya da çekirdeğin son çağrısı dışarıdan değişti: R(Uⁿ)
    // bir sonraki adımda yeniden hesaplanır.
    void touch() noexcept { known_ = clean_ = false; }

    // Geçmişi kurar; `back`/`older` boş olabilir (o zaman dt1/dt2 = 0 olmalı).
    void start(TimeHistory h) {
        const auto sized = [&](const std::vector<double>& v) { return v.size() == this->n_; };
        const bool ok = sized(h.now) && (h.back.empty() || sized(h.back)) &&
                        (h.older.empty() || sized(h.older)) && (h.back.empty() == !(h.dt1 > 0.0)) &&
                        (h.older.empty() == !(h.dt2 > 0.0)) && !(h.back.empty() && !h.older.empty()) &&
                        std::isfinite(h.time) && std::isfinite(h.dt1) && std::isfinite(h.dt2) &&
                        h.steps >= 0;
        if (!ok) {
            throw std::invalid_argument("HRMA zamana bağlı: başlangıç geçmişi tutarsız");
        }
        if (!this->usable_state(h.now.data())) {
            throw euler::NonPhysicalState(
                "HRMA zamana bağlı: başlangıç alanı fiziksel değil (ρ > 0, p > 0 olmalı)");
        }
        touch();
        h_ = std::move(h);
        h_.back.resize(this->n_, 0.0);
        h_.older.resize(this->n_, 0.0);
    }

    unsteady::StepReport step(double dt, const unsteady::DualTimeSettings& s,
                              const RunControl& control) {
        s.validate();
        if (!started()) {
            throw std::logic_error("HRMA zamana bağlı: önce start çağrılmalı");
        }
        const unsteady::TimeCoefficients c =
            h_.dt1 > 0.0 ? unsteady::bdf2(dt, h_.dt1) : unsteady::bdf1(dt);
        unsteady::StepReport rep;
        rep.order = c.order;
        rep.dt = dt;
        rep.time = h_.time;
        RunClock clock(control);
        this->clock_ = &clock;
        this->interruption_ = Interruption::kNone;
        this->precond_seconds_ = 0.0;
        this->opt_.precond_cycles = s.precond_cycles;
        this->opt_.max_relative_change = s.max_relative_change;
        work_ = SteadyReport3{};
        work_.steps.push_back({});
        const bool known = known_;
        known_ = false;  // yalnız biten adım R(Uⁿ)'i geçerli bırakır
        try {
            solve(c, s, known, rep);
        } catch (...) {
            this->kernel_.thaw();
            this->clock_ = nullptr;
            throw;
        }
        this->kernel_.thaw();
        this->clock_ = nullptr;
        if (this->interruption_ != Interruption::kNone) {
            rep.reason = solver::interruption_name(this->interruption_);
        }
        rep.converged = rep.reason == "converged";
        if (rep.converged) {
            h_.older.swap(h_.back);
            h_.back.swap(h_.now);
            h_.now = U_;
            h_.dt2 = h_.dt1;
            h_.dt1 = dt;
            h_.time += dt;
            ++h_.steps;
            rep.time = h_.time;
            known_ = true;
        } else {
            clean_ = false;
        }
        rep.residual_calls = work_.residual_calls;
        rep.residual_seconds = work_.residual_seconds;
        rep.precond_seconds = this->precond_seconds_;
        rep.last_rejection = work_.last_rejection;
        rep.seconds = clock.elapsed();
        return rep;
    }

private:
    static constexpr double kRowFloor = 1.0e-4;

    // star = R − zaman terimi; dönen: denklem başına norm (hacim ağırlıklı L2, ölçekli).
    Norms residual_star(const double* U, const double* R, const unsteady::TimeCoefficients& c,
                        double* star) const noexcept {
        Norms out{};
        const std::size_t m = this->cells_;
        const bool two = c.order == 2;
        // Denklem başına bir toplam: bölünme denklemlerde, toplam seri sırada.
        par::each(this->vars_, m, 3.0, [&](std::size_t q) {
            const double is = 1.0 / this->scale_[q];
            double sum = 0.0;
            for (std::size_t k = q * m, e = 0; e < m; ++e, ++k) {
                const double back = two ? h_.now[k] - h_.back[k] : 0.0;
                star[k] = R[k] - c.derivative(U[k], h_.now[k], back);
                const double v = star[k] * is * this->weight_[e];
                sum += v * v;
            }
            out[q] = std::sqrt(sum);
        });
        return out;
    }

    // Kesme hatası tahmini τ'nun denklem başına normu; geçmiş yetmiyorsa NaN.
    Norms truncation(const double* U, const unsteady::TimeCoefficients& c) const noexcept {
        Norms out;
        out.fill(std::numeric_limits<double>::quiet_NaN());
        const unsteady::TruncationWeights w =
            unsteady::truncation_weights(c.order, c.dt, h_.dt1, h_.dt2);
        if (!w.available) {
            return out;
        }
        const std::size_t m = this->cells_;
        par::each(this->vars_, m, 3.0, [&](std::size_t q) {
            const double is = 1.0 / this->scale_[q];
            double sum = 0.0;
            for (std::size_t k = q * m, e = 0; e < m; ++e, ++k) {
                double t = w.a * (U[k] - h_.now[k]) + w.b * (h_.now[k] - h_.back[k]);
                if (w.c != 0.0) {
                    t += w.c * (h_.back[k] - h_.older[k]);
                }
                const double v = t * is * this->weight_[e];
                sum += v * v;
            }
            out[q] = std::sqrt(sum);
        });
        return out;
    }

    // Dengelenmiş toplam norm: her denklem kendi başlangıç normuna bölünür.
    double balanced(const Norms& n) const noexcept {
        double s = 0.0;
        for (std::size_t q = 0; q < this->vars_; ++q) {
            s += n[q] * row_[q] * n[q] * row_[q];
        }
        return std::sqrt(s);
    }

    // Sözde zaman terimiyle denenen durumun ölçüsü ‖R*(U_t) − (U_t−U)/Δτ‖.
    double merit(const double* Ut, const double* Rt, const unsteady::TimeCoefficients& c,
                 Norms& norms) {
        norms = residual_star(Ut, Rt, c, scratch_.data());
        if (pseudo_.empty()) {
            return balanced(norms);
        }
        const std::size_t m = this->cells_;
        double s = 0.0;
        for (std::size_t q = 0; q < this->vars_; ++q) {
            const double f = row_[q] / this->scale_[q];
            for (std::size_t k = q * m, e = 0; e < m; ++e, ++k) {
                const double v = (scratch_[k] - (Ut[k] - U_[k]) * pseudo_[e]) * f * this->weight_[e];
                s += v * v;
            }
        }
        return std::sqrt(s);
    }

    // İlkelleri U_'da olan çekirdekten önkoşul; dt_ = 1/(1/Δτ + c₀/Δt).
    bool factor_dual(double pseudo_cfl, const unsteady::TimeCoefficients& c) {
        const std::size_t m = this->cells_;
        const double lead = c.lead / c.dt;
        if (pseudo_cfl > 0.0) {
            pseudo_.resize(m);
            this->kernel_.local_dt(pseudo_cfl, pseudo_.data());
            par::items(m, 1.0, [&](std::size_t e) { pseudo_[e] = 1.0 / pseudo_[e]; });
        } else {
            pseudo_.clear();
        }
        par::items(m, 2.0, [&](std::size_t e) {
            const double inv = lead + (pseudo_.empty() ? 0.0 : pseudo_[e]);
            this->dt_[e] = 1.0 / inv;
            this->vdt_[e] = this->volume_[e] * inv;
        });
        const double t0 = this->clock_->elapsed();
        const bool ok = this->sweep_.factor(this->vdt_.data());
        this->precond_seconds_ += this->clock_->elapsed() - t0;
        return ok;
    }

    // İlk tahmin: geçmişin polinom ekstrapolasyonu. Fiziksel değilse ya da
    // artığı Uⁿ'inkinden büyükse Uⁿ kullanılır (U_, R_ zaten odur).
    void predict(const unsteady::TimeCoefficients& c, int order, unsteady::StepReport& rep,
                 Norms& now) {
        const bool second = order >= 2 && h_.dt2 > 0.0;
        if (order < 1 || !(h_.dt1 > 0.0)) {
            return;
        }
        const double h0 = c.dt, h1 = h_.dt1, h2 = h_.dt2;
        double a = h0 / h1, b = 0.0;
        if (second) {  // Newton biçimi: + h0(h0+h1)·U[tⁿ,tⁿ⁻¹,tⁿ⁻²]
            const double f = h0 * (h0 + h1) / (h1 + h2);
            a += f / h1;
            b = -f / h2;
        }
        par::items(this->n_, 1.0, [&](std::size_t k) {
            double v = h_.now[k] + a * (h_.now[k] - h_.back[k]);
            if (second) {
                v += b * (h_.back[k] - h_.older[k]);
            }
            this->Ut_[k] = v;
        });
        clean_ = false;
        if (!this->usable_state(this->Ut_.data()) ||
            !this->evaluate(this->Ut_.data(), this->Rt_.data(), work_)) {
            return;
        }
        const Norms n = residual_star(this->Ut_.data(), this->Rt_.data(), c, scratch_.data());
        if (balanced(n) < balanced(now)) {
            U_.swap(this->Ut_);
            this->R_.swap(this->Rt_);
            star_.swap(scratch_);
            now = n;
            clean_ = true;
            rep.predicted = true;
        }
    }

    // `known`: R_ = R(Uⁿ) önceki adımdan geçerli (aynı girdiyle bit-aynı yeniden
    // hesaplanırdı; ara kayıttan sürdürmede hesaplanır).
    void solve(const unsteady::TimeCoefficients& c, const unsteady::DualTimeSettings& s,
               bool known, unsteady::StepReport& rep) {
        U_ = h_.now;
        row_.fill(1.0);
        if (!known) {
            clean_ = true;
            if (!this->evaluate(U_.data(), this->R_.data(), work_)) {
                rep.reason = "nonphysical_boundary";  // Uⁿ fizikseldi: yeni sınır verisi bozuyor
                return;
            }
        }
        Norms now = residual_star(U_.data(), this->R_.data(), c, star_.data());
        const double floor =
            s.roundoff * (c.lead * this->ref_.length / (this->ref_.a * c.dt) + 1.0);
        const unsteady::InnerCriterion criterion(this->vars_, s.drop, s.drop_limit, floor, now);
        // Başlangıç artığı (neredeyse) sıfır olan denklem sonsuz ağırlık alamaz: J·v'nin
        // sonlu fark gürültüsü (~1e-7) onu büyütüp GMRES'i ele geçirir (ÖLÇÜLDÜ:
        // düzlemsel girdapta ve kanal akustiğinde dik momentum; Newton adımı 1/16–
        // 1/64'e kırpılıp iç yineleme duruyordu). Ağırlık en büyük artığın 1e-4'üyle
        // sınırlıdır; ölçüt (iki onluk) o denklemden yine istenir.
        double largest = 0.0;
        for (std::size_t q = 0; q < this->vars_; ++q) {
            largest = std::max(largest, now[q]);
        }
        for (std::size_t q = 0; q < this->vars_; ++q) {
            const double r = std::max(now[q], kRowFloor * largest);
            row_[q] = r > 0.0 ? 1.0 / r : 1.0;
        }
        rep.start = now;
        rep.floor = floor;
        predict(c, s.predictor, rep, now);
        if (this->interruption_ != Interruption::kNone) {
            return;
        }
        const double u_norm = this->state_norm(U_.data());
        double pseudo = s.pseudo_cfl;
        bool fresh = false;  // önkoşul geçerli mi
        rep.history.push_back({now, 0, 0.0, 0.0});
        for (;;) {
            Norms limit = truncation(U_.data(), c);
            rep.truncation = limit;
            for (double& v : limit) {
                v = s.truncation_factor > 0.0 ? s.truncation_factor * v
                                              : std::numeric_limits<double>::quiet_NaN();
            }
            double worst = criterion.worst(now, limit);
            if (worst <= 1.0 && this->kernel_.frozen()) {
                // Dondurulmuş kök bulundu: CANLI artık da sağlanıyor mu.
                this->kernel_.thaw();
                if (!this->evaluate(U_.data(), this->R_.data(), work_)) {
                    return;
                }
                clean_ = true;
                now = residual_star(U_.data(), this->R_.data(), c, star_.data());
                worst = criterion.worst(now, limit);
                if (worst > 1.0 && rep.freezes < s.freeze_rounds) {
                    freeze(c, now, rep);
                }
            }
            rep.final = now;
            rep.smallest_drop = criterion.smallest_drop(now);
            rep.exempt = 0;
            for (std::size_t q = 0; q < this->vars_; ++q) {
                rep.exempt |= criterion.exempt(q, now[q]) ? 1u << q : 0u;
            }
            work_.steps.back().residual = worst;  // ilerleme: en kötü denklem / hedef
            if (worst <= 1.0) {
                if (!clean_ && !this->evaluate(U_.data(), this->R_.data(), work_)) {
                    return;  // yama akıları ve duvar çıktıları kabul edilen alanın olsun
                }
                clean_ = true;
                rep.reason = "converged";
                return;
            }
            if (rep.iterations >= s.max_iterations) {
                rep.reason = "max_iterations";
                return;
            }
            if (s.freeze_after > 0.0 && !this->kernel_.frozen() && rep.freezes == 0 &&
                criterion.smallest_drop(now) >= s.freeze_after) {
                freeze(c, now, rep);
            }
            if (!iterate(c, s, worst, u_norm, pseudo, fresh, now, rep)) {
                return;
            }
        }
    }

    // Aynı durumda dondurulmuş ve canlı kalıntı eşittir; `now` değişmez.
    void freeze(const unsteady::TimeCoefficients& c, Norms& now, unsteady::StepReport& rep) {
        this->kernel_.freeze(U_.data(), this->R_.data());
        ++work_.residual_calls;
        ++rep.freezes;
        clean_ = true;
        now = residual_star(U_.data(), this->R_.data(), c, star_.data());
    }

    // Bir Newton adımı (reddedilirse sözde CFL küçülerek yeniden). false: koşu durur.
    bool iterate(const unsteady::TimeCoefficients& c, const unsteady::DualTimeSettings& s,
                 double worst, double u_norm, double& pseudo, bool& fresh, Norms& now,
                 unsteady::StepReport& rep) {
        const std::size_t m = this->cells_;
        const double total = balanced(now);
        // Doğrusal hedef: kalan yolun yarısı; aşırı çözmeden tek adımda bitirmeye yeter.
        const double eta = std::min(s.forcing_max, std::max(s.forcing_min, 0.5 / worst));
        for (;;) {
            if (!fresh || rep.iterations % s.refactor_every == 0) {
                if (!clean_) {
                    this->kernel_.load_state(U_.data());
                    clean_ = true;
                }
                ++rep.factorizations;
                fresh = factor_dual(pseudo, c);
                if (!fresh) {
                    work_.last_rejection = "önkoşulun köşegen bloğu tersinir değil";
                    ++rep.rejections;
                    if (!shrink(pseudo, s, c)) {
                        rep.reason = "singular";
                        return false;
                    }
                    continue;
                }
            }
            for (std::size_t q = 0; q < this->vars_; ++q) {
                const double f = row_[q] / this->scale_[q];
                par::items(m, 0.5, [&](std::size_t e) {
                    const std::size_t k = q * m + e;
                    this->rhs_[k] = star_[k] * this->weight_[e] * f;
                });
            }
            clean_ = false;
            const implicit::GmresResult lin = implicit::fgmres(
                this->gmres_,
                [&](const double* z, double* out) {
                    if (!this->matvec(U_.data(), z, out, u_norm, work_)) {
                        return false;
                    }
                    scale_rows(out, out, false);
                    return true;
                },
                [&](const double* r, double* z) {
                    scale_rows(r, scratch_.data(), true);
                    this->precondition(scratch_.data(), z, s.precond_cycles);
                },
                this->rhs_.data(), this->dx_.data(), eta);
            rep.gmres_iterations += lin.iterations;
            if (this->interruption_ != Interruption::kNone) {
                return false;
            }
            double a = this->step_limit(U_.data(), this->dx_.data());
            const bool finite_step =
                std::isfinite(a) && lin.status != implicit::GmresStatus::kNonfinite;
            double best = std::numeric_limits<double>::infinity();
            double best_alpha = 0.0;
            int failures = 0;
            int searched = 0;
            bool last_is_best = false;
            while (finite_step) {
                this->trial(U_.data(), this->dx_.data(), a);
                const bool ok = this->usable_state(this->Ut_.data()) &&
                                this->evaluate(this->Ut_.data(), this->Rt_.data(), work_);
                if (this->interruption_ != Interruption::kNone) {
                    return false;
                }
                Norms n{};
                const double t = ok ? merit(this->Ut_.data(), this->Rt_.data(), c, n)
                                    : std::numeric_limits<double>::infinity();
                last_is_best = false;
                if (t < best && t <= 2.0 * total) {
                    best = t;
                    best_alpha = a;
                    this->Ub_.swap(this->Ut_);
                    this->Rb_.swap(this->Rt_);
                    last_is_best = true;
                }
                if (std::isfinite(t) && t <= 2.0 * total) {
                    if (t < total || searched >= s.line_search_steps) {
                        break;
                    }
                    ++searched;
                } else if (++failures > s.max_backtracks) {
                    break;
                }
                a *= 0.5;
            }
            if (best_alpha > 0.0) {
                U_.swap(this->Ub_);
                this->R_.swap(this->Rb_);
                now = residual_star(U_.data(), this->R_.data(), c, star_.data());
                clean_ = last_is_best;
                ++rep.iterations;
                rep.history.push_back({now, lin.iterations, lin.relative_residual, best_alpha});
                if (pseudo > 0.0 && best_alpha == 1.0 && best < total) {
                    pseudo *= s.pseudo_growth;
                }
                return true;
            }
            ++rep.rejections;
            fresh = false;
            if (!shrink(pseudo, s, c)) {
                rep.reason = "pseudo_cfl_floor";
                return false;
            }
        }
    }

    // Sözde CFL'i küçült; Δτ = ∞ ise fiziksel adımın yerel CFL'inin en büyüğünden başla.
    bool shrink(double& pseudo, const unsteady::DualTimeSettings& s,
                const unsteady::TimeCoefficients& c) {
        if (!(pseudo > 0.0)) {
            this->kernel_.load_state(U_.data());
            clean_ = true;
            scratch_dt_.resize(this->cells_);
            this->kernel_.local_dt(1.0, scratch_dt_.data());
            const double smallest = *std::min_element(scratch_dt_.begin(), scratch_dt_.end());
            pseudo = std::max(1.0, c.dt / smallest);
            return true;
        }
        pseudo *= s.pseudo_cut;
        return pseudo >= s.pseudo_floor;
    }

    // r → r·row (ileri) ya da r/row (geri).
    void scale_rows(const double* in, double* out, bool inverse) const noexcept {
        const std::size_t m = this->cells_;
        for (std::size_t q = 0; q < this->vars_; ++q) {
            const double f = inverse ? 1.0 / row_[q] : row_[q];
            par::items(m, 0.4, [&](std::size_t e) { out[q * m + e] = in[q * m + e] * f; });
        }
    }

    TimeHistory h_;
    std::vector<double> U_, star_, scratch_, pseudo_, scratch_dt_;
    Norms row_{};
    bool clean_ = false;  // çekirdeğin ilkelleri ve akıları U_'ya mı ait
    bool known_ = false;  // R_ = R(Uⁿ) mi
    SteadyReport3 work_;
};
using Unsteady3 = Unsteady<Residual3, SymmetricSweep>;
using NsUnsteady3 = Unsteady<NsResidual3, LineSweep>;

}  // namespace hrma::native::e3
