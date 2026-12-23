// sst.hpp — Menter SST-2003m kaynak terimleri (3.1 TÜRBÜLANS+JET kulvarı).
// Yalnız cebir: taşınım ve difüzyon BURADA YOK.
//
// KAYNAK (metin 22 Ara 2026'da okundu): NASA Langley Turbulence Modeling
// Resource, "The Menter Shear Stress Transport Turbulence Model",
// https://tmbwg.github.io/turbmodels/sst.html, sürüm SST-2003m. Özgün makale
// (metni OKUNMADI): Menter, F. R., Kuntz, M., Langtry, R., "Ten Years of
// Industrial Experience with the SST Turbulence Model", Turbulence, Heat and
// Mass Transfer 4, 2003, s. 625-632. NASA TM-103975 (1992) FARKLI sürümdür.
//
//   ∂(ρk)/∂t + … = P̃ − β*ρωk
//   ∂(ρω)/∂t + … = (γρ/μ_t)·P̃ − βρω² + 2(1−F1)(ρσ_ω2/ω) ∇k·∇ω
//   P̃ = min(P, 10β*ρωk)   (İKİ denklemde de; SST-1994'te 20 ve yalnız k)
//   P = μ_t S²             ("m": (2/3)ρk δ_ij gerilmede ve üretimde yok sayılır)
//   μ_t = ρ a1 k / maks(a1 ω, S F2),  S = √(2 S_ij S_ij)   (1994: Ω)
//   CD_kω = maks(2ρσ_ω2 ∇k·∇ω/ω, 1e-10)                     (1994: 1e-20)
//
// TMR notu: özgün makalede ω üretimi αρS² basılmıştır; doğrusu α·P̃/ν_t'dir.
// Burada γρP̃/μ_t = γρ·min(S², 10β*ω·maks(a1ω, S F2)/a1) cebirce aynı biçimde
// hesaplanır: k = 0'da 0/0 oluşmaz.
#pragma once

#include <cmath>
#include <stdexcept>
#include <string>

#include "fpe.hpp"
#include "gradients.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::viscous {

namespace sst {  // TMR sst.html, SST-2003 sabitleri
constexpr double beta_star = 0.09;
constexpr double a1 = 0.31;
constexpr double kappa = 0.41;
constexpr double sigma_k1 = 0.85, sigma_w1 = 0.5, beta1 = 0.075, gamma1 = 5.0 / 9.0;
constexpr double sigma_k2 = 1.0, sigma_w2 = 0.856, beta2 = 0.0828, gamma2 = 0.44;
constexpr double production_limit = 10.0;
constexpr double cd_floor = 1.0e-10;
}  // namespace sst

struct SstPoint {
    double rho, k, omega;  // k ≥ 0, ω > 0
    double mu;             // moleküler, > 0
    double strain;         // S ≥ 0 [1/s]
    double cross;          // ∇k·∇ω [1/s³]
    double wall_distance;  // > 0
};

struct SstSource {
    double f1, f2, mu_t;
    double sigma_k, sigma_w;           // difüzyon katsayısı karışımı (F1)
    double production_k, destruction_k;  // [kg/(m s³)]
    double production_w, destruction_w, cross_w;  // [kg/(m³ s²)]
    double diag_k, diag_w;  // nokta örtük pay (≥ 0) [1/s]
};

inline double sst_blend(double f1, double a, double b) noexcept {
    return f1 * a + (1.0 - f1) * b;
}

/// Önkoşul: ρ, ω, μ, d > 0; k, S ≥ 0 (bağlama denetler).
inline SstSource sst_source(const SstPoint& p) noexcept {
    SstSource s{};
    const double nu = p.mu / p.rho;
    const double d2 = p.wall_distance * p.wall_distance;
    const double t1 = std::sqrt(p.k) / (sst::beta_star * p.omega * p.wall_distance);
    const double t2 = 500.0 * nu / (d2 * p.omega);
    const double raw = 2.0 * p.rho * sst::sigma_w2 * p.cross / p.omega;
    const double cd = raw > sst::cd_floor ? raw : sst::cd_floor;
    const double t3 = 4.0 * p.rho * sst::sigma_w2 * p.k / (cd * d2);
    const double m = t1 > t2 ? t1 : t2;
    const double arg1 = m < t3 ? m : t3;
    const double arg2 = 2.0 * t1 > t2 ? 2.0 * t1 : t2;
    // tanh ~20'de çift duyarlıkta 1'dir; büyük argümanın kuvveti taşmasın.
    const double a1c = arg1 < 10.0 ? arg1 : 10.0;
    const double a2c = arg2 < 10.0 ? arg2 : 10.0;
    s.f1 = std::tanh(a1c * a1c * a1c * a1c);
    s.f2 = std::tanh(a2c * a2c);
    const double sf = p.strain * s.f2;
    const double den = sst::a1 * p.omega > sf ? sst::a1 * p.omega : sf;
    s.mu_t = p.rho * sst::a1 * p.k / den;
    s.sigma_k = sst_blend(s.f1, sst::sigma_k1, sst::sigma_k2);
    s.sigma_w = sst_blend(s.f1, sst::sigma_w1, sst::sigma_w2);
    const double beta = sst_blend(s.f1, sst::beta1, sst::beta2);
    const double gamma = sst_blend(s.f1, sst::gamma1, sst::gamma2);
    s.destruction_k = sst::beta_star * p.rho * p.omega * p.k;
    const double pk = s.mu_t * p.strain * p.strain;
    const double cap = sst::production_limit * s.destruction_k;
    s.production_k = pk < cap ? pk : cap;
    const double s2 = p.strain * p.strain;
    const double w_cap = sst::production_limit * sst::beta_star * p.omega * den / sst::a1;
    s.production_w = gamma * p.rho * (s2 < w_cap ? s2 : w_cap);
    s.destruction_w = beta * p.rho * p.omega * p.omega;
    s.cross_w = (1.0 - s.f1) * raw;
    s.diag_k = sst::beta_star * p.omega;
    s.diag_w = 2.0 * beta * p.omega +
               (s.cross_w < 0.0 ? -s.cross_w / (p.rho * p.omega) : 0.0);
    return s;
}

/// Kaynağın nokta örtük adımı (taşınım yok). k ≥ 0 ve ω > 0 cebirden gelir:
///   k⁺ = (k + Δt P̃/ρ)/(1 + Δt β*ω);  ω⁺'nın payı ω + Δt(βω² + P_ω/ρ + maks(C,0)).
/// Kırpma YOK. Taşınımla birlikte kullanan sürücü payı kendi ekler.
inline void sst_point_implicit(SstPoint& p, double dt) noexcept {
    const SstSource s = sst_source(p);
    const double gain = s.production_w + s.destruction_w + (s.cross_w > 0.0 ? s.cross_w : 0.0);
    const double fk = 1.0 + dt * s.diag_k;
    const double fw = 1.0 + dt * s.diag_w;
    p.k = (p.k + dt * (s.production_k / p.rho)) / fk;
    p.omega = (p.omega + dt * (gain / p.rho)) / fw;
}

/// Duvardaki ω: 10·6ν/(β1 Δd1²) (TMR); k = 0.
inline double sst_wall_omega(double nu, double first_cell_distance) {
    if (!finite_bits(nu) || !(nu > 0.0) || !finite_bits(first_cell_distance) ||
        !(first_cell_distance > 0.0)) {
        throw InvalidInput("nu ve ilk hücre duvar uzaklığı > 0 olmalı");
    }
    return 10.0 * 6.0 * nu / (sst::beta1 * first_cell_distance * first_cell_distance);
}

}  // namespace hrma::native::viscous
