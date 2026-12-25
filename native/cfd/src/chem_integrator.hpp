// chem_integrator.hpp — sabit hacim, sabit iç enerji tepkime adımı (`Reaction`).
//
// Bilinmeyen: Y (ns). T, her aşamada e(T, Y) = e'den Newton ile bulunur; böylece
// enerji korunumu integratör hatasından bağımsızdır (çözüm eğrisi e = sabit
// yüzeyindedir).   dY_s/dt = W_s ω_s / ρ
//   J_sj = (W_s/W_j) ∂ω_s/∂C_j + (W_s/ρ) ∂ω_s/∂T · (−e_j/c_v)
//
// Yöntem: RODAS 4(3), 6 aşama, L-kararlı, katı doğru (stiffly accurate)
// Rosenbrock. Kaynak: E. Hairer, G. Wanner, Solving Ordinary Differential
// Equations II (2. baskı, Springer 1996), Bölüm IV.7 ve RODAS kodu, METH = 1;
// biçim (C_ij/h) KPP Rodas4 (Sandu vd. 1997). Katsayılar bellekten yazıldı,
// kitap elde yok ("kaynak doğrulanmadı"); mertebe koşulları ve yakınsama
// mertebesi sınanır (tests/chemistry/test_integrator.py).
//
// Kabul: ağırlıklı kök-ortalama-kare hata ≤ 1 (türler + sıcaklık). Kabul edilen
// adımdan sonra Y ≥ −1e-12 değilse adım reddedilir ve küçültülür; yuvarlama
// düzeyindeki negatifler sıfırlanır ve SAYILIR. Öğe kütleleri çarpımsal
// izdüşümle Y_s ← Y_s (1 + Σ_e λ_e a_es) başlangıç değerine getirilir; ham
// sapma ölçülür ve kMaxElementDrift'i aşarsa ConvergenceError (izdüşüm hata
// gizlemez).
//
// SOĞUK HÜCRE KISAYOLU: doğrusallaştırılmış sapma için kesin üst sınır
//   ‖δ(t)‖₁,w ≤ ‖f‖₁,w (e^{μt} − 1)/μ,   μ = max_j (J_jj w_j + Σ_{i≠j} |J_ij| w_i)/w_j
// (Söderlind, BIT 46 (2006) 631-652). Ağırlık w_i = 1/(W_i m + rtol Y_i),
// m = atol/max W: radikaller arası dönüşüm mol korur, büyüme sayılmaz; yalnız
// gerçek dallanma μ > 0 verir. Sınır toleransın %1'inin altındaysa tek Euler
// adımı atılır (LU ve aşamalar yok).
#pragma once

#include <cmath>
#include <cstddef>
#include <string>
#include <utility>

#include "chem_equilibrium.hpp"
#include "chem_kinetics.hpp"
#include "chem_mechanism.hpp"
#include "chem_thermo.hpp"
#include "chem_transport.hpp"
#include "fpe.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::chem {

// Varsayılan sıkıdır (doğrulama). CFD için rtol 1e-3, atol 1e-9 + adım ipucu önerilir:
// tutuşma anı kaymıyor, akış adımı başına ~2,5 iç adım (gecikme 40 adıma bölünmüşken) (ölçüm: test_advance.py,
// loose_tolerance; rapor YANMA_KIMYA.md).
struct IntegratorOptions {
    double rtol = 1.0e-6;
    double atol = 1.0e-13;      // kütle kesri
    int max_steps = 100000;
    double fixed_step = 0.0;    // > 0: hata denetimi kapalı (yalnız mertebe ölçümü)
    bool cold_shortcut = true;
};

struct AdvanceReport {
    int accepted = 0;
    int rejected = 0;
    int zeroed = 0;                  // sıfırlanan yuvarlama düzeyi negatif Y
    double element_drift = 0.0;      // izdüşümden önceki en büyük göreli sapma
    double last_step = 0.0;          // s; bir sonraki çağrı için ipucu (0: ipucu yok)
    bool shortcut = false;
};

constexpr double kMaxElementDrift = 1.0e-8;
constexpr double kSmallestStep = 1.0e-24;   // s; bundan küçük adım gerekiyorsa çözüm bırakılır

struct Rodas4 {
    static constexpr int stages = 6;
    static constexpr double gamma = 0.25;
    static constexpr double a[15] = {
        1.544000000000000,
        0.9466785280815826, 0.2557011698983284,
        3.314825187068521, 2.896124015972201, 0.9986419139977817,
        1.221224509226641, 6.019134481288629, 12.53708332932087, -0.6878860361058950,
        1.221224509226641, 6.019134481288629, 12.53708332932087, -0.6878860361058950, 1.0};
    static constexpr double c[15] = {
        -5.668800000000000,
        -2.430093356833875, -0.2063599157091915,
        -0.1073529058151375, -9.594562251023355, -20.47028614809616,
        7.496443313967647, -10.24680431464352, -33.99990352819905, 11.70890893206160,
        8.083246795921522, -7.981132988064893, -31.52159432874371, 16.31930543123136,
        -6.058818238834054};
    static constexpr double m[6] = {1.221224509226641, 6.019134481288629, 12.53708332932087,
                                    -0.6878860361058950, 1.0, 1.0};
    // Gömülü 3. mertebe: hata tahmini son aşama K_6.
};

class Integrator {
public:
    Integrator(const Thermo& thermo, const Kinetics& kinetics)
        : thermo_(&thermo), kinetics_(&kinetics) {
        double w = 0.0;
        for (int s = 0; s < thermo.num_species(); ++s) {
            w = std::fmax(w, thermo.weight()[s]);
        }
        inv_w_max_ = 1.0 / w;
    }

    IntegratorOptions options;

    // T ve Y yerinde güncellenir. step_hint: önceki çağrının last_step değeri (≤ 0: yok).
    AdvanceReport advance(double rho, double e, double* Y, double& T, double dt,
                          double step_hint = 0.0) const {
        const int ns = thermo_->num_species();
        if (!(rho > 0.0) || !(rho <= 1.0e300)) {
            throw CompositionError("yoğunluk pozitif ve sonlu olmalı: " + std::to_string(rho));
        }
        if (!(dt >= 0.0) || !(dt <= 1.0e300)) {
            throw CompositionError("zaman adımı negatif ya da sonsuz: " + std::to_string(dt));
        }
        if (!(options.rtol > 0.0) || !(options.atol > 0.0) || options.max_steps < 1) {
            throw CompositionError("integratör toleransları pozitif olmalı");
        }
        AdvanceReport rep;
        rep.zeroed = thermo_->sanitize_composition(Y);
        T = thermo_->temperature_from_energy(e, Y, T);
        if (dt == 0.0 || kinetics_->num_reactions() == 0) {
            return rep;
        }
        double element0[kMaxElements];
        element_mass(Y, element0);

        Work w;
        double t = 0.0, h = 0.0;
        double T_now = T;
        double f0[kMaxSpecies], sc[kMaxSpecies], y1[kMaxSpecies], ys[kMaxSpecies];
        double K[Rodas4::stages][kMaxSpecies];
        const double* const W = thermo_->weight();
        const double* const iW = thermo_->inv_weight();
        const double* const R = thermo_->species_gas_constant();
        double* const J = w.J;
        double* const A = w.A;
        bool fresh = false;           // J ve f0 bu (Y, T) için geçerli mi
        double cv = 0.0;
        double es[kMaxSpecies];

        while (t < dt) {
            if (rep.accepted + rep.rejected >= options.max_steps) {
                throw ConvergenceError("sert çözücü en çok adım sayısına ulaştı (" +
                                       std::to_string(options.max_steps) + "), t = " +
                                       std::to_string(t) + " s, T = " + std::to_string(T_now) + " K");
            }
            if (!fresh) {
                for (int s = 0; s < ns; ++s) {
                    w.kin.C[s] = rho * Y[s] * iW[s];
                }
                if (!kinetics_->evaluate<true>(T_now, w.kin)) {
                    throw ConvergenceError("hız sabiti temsil edilemiyor (üstel taşma), T = " +
                                           std::to_string(T_now) + " K");
                }
                cv = 0.0;
                for (int s = 0; s < ns; ++s) {
                    cv += Y[s] * R[s] * (w.kin.cp_R[s] - 1.0);
                    es[s] = (w.kin.h_RT[s] - 1.0) * R[s] * T_now;
                }
                for (int s = 0; s < ns; ++s) {
                    f0[s] = W[s] * w.kin.omega[s] / rho;
                    const double fT = -W[s] * w.kin.domega_dT[s] / (rho * cv);
                    const double* const d = w.kin.domega_dC + s * ns;
                    double* const row = J + s * ns;
                    for (int j = 0; j < ns; ++j) {
                        row[j] = W[s] * d[j] * iW[j] + fT * es[j];
                    }
                    sc[s] = options.atol + options.rtol * std::fabs(Y[s]);
                }
                fresh = true;
            }
            const double left = dt - t;
            if (h <= 0.0) {
                double fn = 0.0;
                for (int s = 0; s < ns; ++s) {
                    fn = std::fmax(fn, std::fabs(f0[s]) / sc[s]);
                }
                if (options.fixed_step > 0.0) {
                    h = options.fixed_step;
                } else {
                    if (options.cold_shortcut && left * fn <= 0.01) {
                        double w1[kMaxSpecies], column[kMaxSpecies];
                        double f1 = 0.0, mu = 0.0;
                        for (int s = 0; s < ns; ++s) {
                            w1[s] = 1.0 / (options.atol * W[s] * inv_w_max_ +
                                           options.rtol * std::fabs(Y[s]));
                            f1 += w1[s] * std::fabs(f0[s]);
                            column[s] = 0.0;
                        }
                        for (int i = 0; i < ns; ++i) {
                            const double* const row = J + i * ns;
                            for (int q = 0; q < ns; ++q) {
                                column[q] += w1[i] * (q == i ? row[q] : std::fabs(row[q]));
                            }
                        }
                        for (int q = 0; q < ns; ++q) {
                            mu = std::fmax(mu, column[q] / w1[q]);
                        }
                        const double x = mu * left;
                        const double growth = x < 1.0e-6 ? 1.0 : (x < 600.0 ? std::expm1(x) / x
                                                                            : 1.0e300);
                        if (left * f1 * growth <= 0.01) {
                            for (int s = 0; s < ns; ++s) {
                                const double d = left * f0[s];
                                Y[s] = Y[s] + d < 0.0 ? 0.0 : Y[s] + d;
                            }
                            finish_step(Y, element0, rep);
                            T = thermo_->temperature_from_energy(e, Y, T_now);
                            rep.accepted += 1;
                            rep.shortcut = true;
                            rep.last_step = 0.0;   // ipucu yok: sonraki çağrı kendi ilk adımını seçer
                            return rep;
                        }
                    }
                    if (step_hint > 0.0) {
                        h = step_hint;
                    } else {
                        // İlk adım: çözüm toleransın ~10 katı kadar değişsin.
                        h = fn > 0.0 ? 10.0 / fn : left;
                    }
                }
            }
            h = h < left ? h : left;
            if (left - h < 1.0e-9 * left) {
                h = left;
            }
            if (!(h > 4.0e-16 * t) || !(h > kSmallestStep)) {
                if (T_now > thermo_->t_max() * (1.0 - 1.0e-3)) {
                    throw TemperatureRangeError(
                        "tepkime sıcaklığı ısıl veri aralığının üst sınırına dayandı (" +
                        std::to_string(thermo_->t_max()) + " K)");
                }
                throw ConvergenceError("sert çözücünün adımı sıfıra indi, t = " + std::to_string(t) +
                                       " s, T = " + std::to_string(T_now) + " K");
            }
            // (1/(hγ) I − J) çarpanlaması.
            const double d = 1.0 / (h * Rodas4::gamma);
            for (int i = 0; i < ns * ns; ++i) {
                A[i] = -J[i];
            }
            for (int s = 0; s < ns; ++s) {
                A[s * ns + s] += d;
            }
            if (!lu_factor(A, ns, ns, w.pivot)) {
                reject(h, rep);
                continue;
            }
            bool ok = true;
            double T_stage = T_now;
            int off = 0;
            for (int i = 0; i < Rodas4::stages && ok; ++i) {
                double* const k = K[i];
                if (i == 0) {
                    for (int s = 0; s < ns; ++s) {
                        k[s] = f0[s];
                    }
                } else {
                    const double* const a = Rodas4::a + off;
                    const double* const c = Rodas4::c + off;
                    for (int s = 0; s < ns; ++s) {
                        ys[s] = Y[s];
                    }
                    for (int j = 0; j < i; ++j) {
                        const double* const kj = K[j];
                        const double aj = a[j];
                        if (aj != 0.0) {
                            for (int s = 0; s < ns; ++s) {
                                ys[s] += aj * kj[s];
                            }
                        }
                    }
                    if (!rates(rho, e, ys, T_stage, w.kin, k)) {
                        ok = false;
                        break;
                    }
                    const double ih = 1.0 / h;
                    for (int j = 0; j < i; ++j) {
                        const double* const kj = K[j];
                        const double cj = c[j] * ih;
                        for (int s = 0; s < ns; ++s) {
                            k[s] += cj * kj[s];
                        }
                    }
                    off += i;
                }
                lu_solve(A, ns, ns, w.pivot, k);
            }
            if (!ok) {
                reject(h, rep);
                continue;
            }
            double err2 = 0.0, eT = 0.0, lowest = 0.0;
            bool finite = true;
            for (int s = 0; s < ns; ++s) {
                double y = Y[s];
                for (int i = 0; i < Rodas4::stages; ++i) {
                    y += Rodas4::m[i] * K[i][s];
                }
                y1[s] = y;
                finite = finite && std::fabs(y) <= 10.0;
                lowest = y < lowest ? y : lowest;
                const double big = std::fmax(std::fabs(y), std::fabs(Y[s]));
                const double r = K[5][s] / (options.atol + options.rtol * big);
                err2 += r * r;
                eT += es[s] * K[5][s];
            }
            if (!finite) {
                reject(h, rep);
                continue;
            }
            const double rT = eT / (cv * options.rtol * T_now);
            const double err = std::sqrt((err2 + rT * rT) / (ns + 1));
            const bool fixed = options.fixed_step > 0.0;
            if (!fixed && (!(err <= 1.0) || lowest < -kNegativeTolerance)) {
                double f = err > 0.0 ? 0.9 * std::pow(err, -0.25) : 0.5;
                f = f < 0.5 ? f : 0.5;
                f = f > 0.1 ? f : 0.1;
                h *= f;
                rep.rejected += 1;
                continue;
            }
            for (int s = 0; s < ns; ++s) {
                if (y1[s] < 0.0) {
                    ys[s] = 0.0;
                    rep.zeroed += 1;
                } else {
                    ys[s] = y1[s];
                }
            }
            if (!fixed) {
                finish_step(ys, element0, rep);
            }
            double T_next = T_stage;
            if (!thermo_->try_temperature(e, ys, T_stage, T_next)) {
                reject(h, rep);
                continue;
            }
            t += h;
            if (h == left) {
                t = dt;
            }
            for (int s = 0; s < ns; ++s) {
                Y[s] = ys[s];
            }
            T_now = T_next;
            fresh = false;
            rep.accepted += 1;
            rep.last_step = h;
            if (!fixed) {
                double f = err > 1.0e-10 ? 0.9 * std::pow(err, -0.25) : 6.0;
                f = f > 6.0 ? 6.0 : f;
                h *= f < 0.2 ? 0.2 : f;
                rep.last_step = std::fmax(rep.last_step, h);
            }
        }
        T = T_now;
        return rep;
    }

    // dY/dt (1/s); T verilen e'den bulunur. false: T bulunamadı ya da taşma.
    bool rates(double rho, double e, const double* Y, double& T, KineticsWork& w,
               double* dYdt) const noexcept {
        const int ns = thermo_->num_species();
        double Tn = T;
        if (!thermo_->try_temperature(e, Y, T, Tn)) {
            return false;
        }
        T = Tn;
        const double* const W = thermo_->weight();
        const double* const iW = thermo_->inv_weight();
        for (int s = 0; s < ns; ++s) {
            w.C[s] = rho * Y[s] * iW[s];
        }
        if (!kinetics_->evaluate<false>(T, w)) {
            return false;
        }
        for (int s = 0; s < ns; ++s) {
            dYdt[s] = W[s] * w.omega[s] / rho;
        }
        return true;
    }

private:
    struct Work {
        KineticsWork kin;
        double J[kMaxSpecies * kMaxSpecies];
        double A[kMaxSpecies * kMaxSpecies];
        int pivot[kMaxSpecies];
    };

    static void reject(double& h, AdvanceReport& rep) noexcept {
        h *= 0.25;
        rep.rejected += 1;
    }

    // Öğe başına mol/kg (Σ_s a_es Y_s / W_s).
    void element_mass(const double* Y, double* b) const noexcept {
        const int ns = thermo_->num_species(), ne = thermo_->num_elements();
        const double* const a = thermo_->atoms();
        const double* const iW = thermo_->inv_weight();
        for (int e = 0; e < ne; ++e) {
            b[e] = 0.0;
        }
        for (int s = 0; s < ns; ++s) {
            const double n = Y[s] * iW[s];
            for (int e = 0; e < ne; ++e) {
                b[e] += a[s * ne + e] * n;
            }
        }
    }

    void finish_step(double* Y, const double* target, AdvanceReport& rep) const {
        const int ns = thermo_->num_species(), ne = thermo_->num_elements();
        const double* const a = thermo_->atoms();
        const double* const iW = thermo_->inv_weight();
        for (int pass = 0; pass < 2; ++pass) {
            double b[kMaxElements], defect[kMaxElements];
            element_mass(Y, b);
            double worst = 0.0;
            for (int e = 0; e < ne; ++e) {
                defect[e] = target[e] - b[e];
                if (target[e] > 0.0) {
                    worst = std::fmax(worst, std::fabs(defect[e]) / target[e]);
                }
            }
            if (pass == 0) {
                rep.element_drift = std::fmax(rep.element_drift, worst);
                if (!(worst <= kMaxElementDrift)) {
                    throw ConvergenceError("öğe korunumu bozuldu: göreli sapma " +
                                           std::to_string(worst));
                }
            }
            if (worst <= 4.0e-16) {
                return;
            }
            double G[kMaxElements][kMaxElements] = {};
            for (int s = 0; s < ns; ++s) {
                const double n = Y[s] * iW[s];
                const double* const as = a + s * ne;
                for (int e = 0; e < ne; ++e) {
                    for (int f = 0; f < ne; ++f) {
                        G[e][f] += n * as[e] * as[f];
                    }
                }
            }
            // Simetrik yarı-kesin sistem; bağımlı (ya da bulunmayan) öğe satırı atlanır.
            double lambda[kMaxElements] = {};
            bool used[kMaxElements] = {};
            double diag0[kMaxElements];
            for (int e = 0; e < ne; ++e) {
                diag0[e] = G[e][e];
            }
            for (int e = 0; e < ne; ++e) {
                if (!(G[e][e] > 1.0e-10 * diag0[e]) || !(diag0[e] > 0.0)) {
                    continue;
                }
                used[e] = true;
                for (int f = e + 1; f < ne; ++f) {
                    const double m = G[f][e] / G[e][e];
                    for (int q = e; q < ne; ++q) {
                        G[f][q] -= m * G[e][q];
                    }
                    defect[f] -= m * defect[e];
                }
            }
            for (int e = ne - 1; e >= 0; --e) {
                if (!used[e]) {
                    continue;
                }
                double r = defect[e];
                for (int f = e + 1; f < ne; ++f) {
                    r -= G[e][f] * lambda[f];
                }
                lambda[e] = r / G[e][e];
            }
            for (int s = 0; s < ns; ++s) {
                double c = 0.0;
                for (int e = 0; e < ne; ++e) {
                    c += lambda[e] * a[s * ne + e];
                }
                Y[s] += Y[s] * c;
            }
        }
    }

    const Thermo* thermo_;
    const Kinetics* kinetics_;
    double inv_w_max_ = 0.0;
};

// Akış kulvarının göreceği nesne: SOZLESME_YANMA.md `Gas` + `Reaction` yöntemleri tek
// sınıfta (`template <class Gas, class Reaction>` iki rolde de bunu alabilir).
// Kurulduktan sonra yalnız `integrator.options` değişir; yöntemler const ve iş
// parçacığı güvenlidir (çalışma alanı yığında: advance ~130 KB).
class Chemistry {
public:
    explicit Chemistry(MechanismData m)
        : data(std::move(m)), thermo(data), kinetics(data, thermo), integrator(thermo, kinetics),
          equilibrium(thermo), transport_model(data, thermo) {}
    Chemistry(const Chemistry&) = delete;
    Chemistry& operator=(const Chemistry&) = delete;

    // --- Gas ---
    int num_species() const { return thermo.num_species(); }
    const char* species_name(int s) const { return thermo.species_name(s); }
    double gas_constant(const double* Y) const { return thermo.gas_constant(Y); }
    double cp(double T, const double* Y) const { return thermo.cp(T, Y); }
    double enthalpy(double T, const double* Y) const { return thermo.enthalpy(T, Y); }
    double enthalpy_species(int s, double T) const { return thermo.enthalpy_species(s, T); }
    double temperature_from_energy(double e, const double* Y, double T_guess) const {
        return thermo.temperature_from_energy(e, Y, T_guess);
    }
    void transport(double T, double p, const double* Y, double& mu, double& lambda,
                   double* D) const {
        transport_model.evaluate(T, p, Y, mu, lambda, D);
    }

    // --- Reaction ---
    void production_rates(double rho, double T, const double* Y, double* wdot) const {
        check_finite(rho, T, Y, 0.0);
        rates_guarded(rho, T, Y, wdot);
    }
    int advance(double rho, double e, double* Y, double& T, double dt) const {
        const AdvanceReport r = advance_report(rho, e, Y, T, dt, 0.0);
        return r.accepted + r.rejected;
    }

    // Sözleşme dışı: adım ipucu ve rapor (hücre başına `last_step` saklayan sürücü için).
    AdvanceReport advance_report(double rho, double e, double* Y, double& T, double dt,
                                 double step_hint) const {
        check_finite(rho, T, Y, dt);
        if (!std::isfinite(e) || !std::isfinite(step_hint)) {
            throw CompositionError("iç enerji ya da adım ipucu sonlu değil");
        }
        return advance_guarded(rho, e, Y, T, dt, step_hint);
    }

    MechanismData data;
    Thermo thermo;
    Kinetics kinetics;
    Integrator integrator;
    Equilibrium equilibrium;
    Transport transport_model;

private:
    // Tuzak kapsamından ÖNCE: debug'da NaN'la karşılaştırma FE_INVALID tuzağına düşer ve adlı
    // istisna yerine süreç ölür; std::isfinite bit düzeyindedir.
    void check_finite(double rho, double T, const double* Y, double dt) const {
        if (!std::isfinite(rho) || !(rho > 0.0)) {
            throw CompositionError("yoğunluk pozitif ve sonlu olmalı: " + std::to_string(rho));
        }
        if (!std::isfinite(T)) {
            throw TemperatureRangeError("sıcaklık sonlu değil");
        }
        if (!std::isfinite(dt) || dt < 0.0) {
            throw CompositionError("zaman adımı negatif ya da sonsuz: " + std::to_string(dt));
        }
        for (int s = 0; s < num_species(); ++s) {
            if (!std::isfinite(Y[s]) || Y[s] < -kNegativeTolerance || Y[s] > 1.0 + 1.0e-8) {
                throw CompositionError(std::string("kütle kesri geçersiz: ") + species_name(s) +
                                       " = " + std::to_string(Y[s]));
            }
        }
    }
    void rates_guarded(double rho, double T, const double* Y, double* wdot) const {
        HRMA_FPE_SCOPE(guard, "chem.production_rates");
        thermo.require_range(T);
        KineticsWork w;
        const int ns = num_species();
        for (int s = 0; s < ns; ++s) {
            w.C[s] = rho * Y[s] * thermo.inv_weight()[s];
        }
        if (!kinetics.evaluate<false>(T, w)) {
            throw ConvergenceError("hız sabiti temsil edilemiyor (üstel taşma), T = " +
                                   std::to_string(T) + " K");
        }
        for (int s = 0; s < ns; ++s) {
            wdot[s] = thermo.weight()[s] * w.omega[s];
        }
        guard.finish();
    }
    AdvanceReport advance_guarded(double rho, double e, double* Y, double& T, double dt,
                                  double step_hint) const {
        HRMA_FPE_SCOPE(guard, "chem.advance");
        const AdvanceReport r = integrator.advance(rho, e, Y, T, dt, step_hint);
        guard.finish();
        return r;
    }
};

}  // namespace hrma::native::chem
