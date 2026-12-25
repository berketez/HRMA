// gas.hpp — kalorik mükemmel gaz: korunumlu ⟷ ilkel dönüşüm ve durum kapısı.
//
// KAYNAK: ρE = p/(γ−1) + ρ(u_z² + u_r²)/2 (kalorik mükemmel gaz; Toro,
// "Riemann Solvers and Numerical Methods for Fluid Dynamics", 3. baskı, §1.1-
// 1.2). Kâhin: hrma/cfd/euler_core.py prim_to_cons_axisym, cons_to_prim_axisym
// (işlem sırası aynı).
//
// KÂHİNDEN BİLEREK AYRILAN YER (SOZLESME.md, fail-closed): Python çekirdeği
// ρ ≤ 0 ya da p ≤ 0 için NaN üretir ve bunu sürücünün yakalamasına bırakır.
// Burada fiziksel olmayan durum hesaptan ÖNCE NonPhysicalState ile durur
// (hücre dizini ve değerler iletide). Kırpma/taban yoktur.
#pragma once

#include <cmath>
#include <cstddef>
#include <cstdio>
#include <stdexcept>
#include <string>

#include "axisym_view.hpp"
#include "fpe.hpp"
#include "span_checked.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::euler {

// Fiziksel olmayan durum: NaN/Inf, ρ ≤ 0 ya da p ≤ 0. Bağlama bunu Python'da
// FloatingPointError'dan türeyen adlı istisnaya çevirir.
class NonPhysicalState : public std::runtime_error {
public:
    using std::runtime_error::runtime_error;
};

inline double sound_speed(double rho, double p, double gamma) noexcept {
    return std::sqrt(gamma * p / rho);
}

// Sıralama karşılaştırması NaN'da FE_INVALID kaldırır (debug tuzağı süreci
// öldürür); bu yüzden sonluluk HER ZAMAN önce sorulur.
inline bool physical(double rho, double p) noexcept {
    return std::isfinite(rho) && std::isfinite(p) && rho > 0.0 && p > 0.0;
}

[[noreturn]] inline void throw_nonphysical(const char* where, std::size_t i, std::size_t j,
                                           double rho, double p) {
    char text[256];
    std::snprintf(text, sizeof(text),
                  "HRMA Euler: fiziksel olmayan durum (%s; i=%zu, j=%zu): "
                  "rho=%.6g kg/m^3, p=%.6g Pa", where, i, j, rho, p);
    throw NonPhysicalState(text);
}

using axisym::kNumVars;
using ConstRows = std::array<span_checked<const double>, kNumVars>;
using Rows = std::array<span_checked<double>, kNumVars>;

template <class T>
inline std::array<span_checked<T>, kNumVars> rows_of(const axisym::Field<T>& f,
                                                     std::size_t i) noexcept {
    return {f[0].row(i), f[1].row(i), f[2].row(i), f[3].row(i)};
}

// U → W, bir satır (n hücre). Kapı sırası: sonluluk → ρ > 0 → bölme → p > 0.
inline void cons_to_prim_row(const ConstRows& u, const Rows& w, std::size_t n, double gamma,
                             std::size_t i, const char* where) {
    unsigned bad = 0;
    for (std::size_t j = 0; j < n; ++j) {
        bad |= static_cast<unsigned>(!std::isfinite(u[0][j])) |
               static_cast<unsigned>(!std::isfinite(u[1][j])) |
               static_cast<unsigned>(!std::isfinite(u[2][j])) |
               static_cast<unsigned>(!std::isfinite(u[3][j]));
    }
    if (bad == 0) {
        for (std::size_t j = 0; j < n; ++j) {
            bad |= static_cast<unsigned>(!(u[0][j] > 0.0));
        }
    }
    if (bad != 0) {
        for (std::size_t j = 0; j < n; ++j) {
            const bool finite = std::isfinite(u[0][j]) && std::isfinite(u[1][j]) &&
                                std::isfinite(u[2][j]) && std::isfinite(u[3][j]);
            if (!finite || !(u[0][j] > 0.0)) {
                throw_nonphysical(where, i, j, u[0][j], std::nan(""));  // p hesaplanamaz
            }
        }
    }
    const double gm1 = gamma - 1.0;
    for (std::size_t j = 0; j < n; ++j) {
        const double rho = u[0][j];
        const double uz = u[1][j] / rho;
        const double ur = u[2][j] / rho;
        w[0][j] = rho;
        w[1][j] = uz;
        w[2][j] = ur;
        w[3][j] = gm1 * (u[3][j] - 0.5 * rho * (uz * uz + ur * ur));
    }
    for (std::size_t j = 0; j < n; ++j) {
        bad |= static_cast<unsigned>(!std::isfinite(w[3][j]));
    }
    if (bad == 0) {
        for (std::size_t j = 0; j < n; ++j) {
            bad |= static_cast<unsigned>(!(w[3][j] > 0.0));
        }
    }
    if (bad != 0) {
        for (std::size_t j = 0; j < n; ++j) {
            if (!physical(w[0][j], w[3][j])) {
                throw_nonphysical(where, i, j, w[0][j], w[3][j]);
            }
        }
    }
}

// W → U, bir satır.
inline void prim_to_cons_row(const ConstRows& w, const Rows& u, std::size_t n, double gamma,
                             std::size_t i, const char* where) {
    const double gm1 = gamma - 1.0;
    for (std::size_t j = 0; j < n; ++j) {
        const double rho = w[0][j];
        const double uz = w[1][j];
        const double ur = w[2][j];
        const double p = w[3][j];
        if (!physical(rho, p) || !std::isfinite(uz) || !std::isfinite(ur)) {
            throw_nonphysical(where, i, j, rho, p);
        }
        u[0][j] = rho;
        u[1][j] = rho * uz;
        u[2][j] = rho * ur;
        u[3][j] = p / gm1 + 0.5 * rho * (uz * uz + ur * ur);
    }
}

}  // namespace hrma::native::euler
