// bdf2.hpp — değişken adımlı ikinci mertebe geri fark (BDF2) katsayıları.
//
//     dU/dt|ₙ₊₁ ≈ [c₀Uⁿ⁺¹ + c₁Uⁿ + c₂Uⁿ⁻¹]/Δt,   r = Δt/Δt₋,
//     c₀ = (1+2r)/(1+r),  c₁ = −(1+r),  c₂ = r²/(1+r)        (r = 1: 3/2, −2, 1/2)
// Türetim: tⁿ⁺¹, tⁿ, tⁿ⁻¹'den geçen parabolün tⁿ⁺¹'deki eğimi. c₀+c₁+c₂ = 0
// olduğundan kod FARKLARLA yazılır: c₀(Uⁿ⁺¹−Uⁿ) − c₂(Uⁿ−Uⁿ⁻¹). Böylece durağan
// alanın zaman terimi tam sıfırdır ve büyük sayıların farkı alınmaz.
//
// İLK ADIM: önceki alan yoksa BDF1 (geri Euler). Tek adımın yerel hatası O(Δt²)
// olduğundan koşunun ikinci mertebesi bozulmaz (ölçülür: tests/cfd_native/test_bdf2.py).
//
// KESME HATASI: parabolün eğim hatası
//     τ = Δt(Δt+Δt₋)·U[tⁿ⁺¹,tⁿ,tⁿ⁻¹,tⁿ⁻²]   (dördü eşit aralıklıysa Δ³U/(3Δt) = Δt²U‴/3)
// ile kestirilir; U[…] üçüncü bölünmüş farktır. BDF1'de τ = Δt·U[tⁿ⁺¹,tⁿ,tⁿ⁻¹].
//
// KARARLILIK: değişken adımlı BDF2 r < 1+√2 iken sıfır-kararlıdır (Grigorieff,
// Numer. Math. 42, 1983, 359–377; künye bilgisi, metin okunmadı: kaynak doğrulanmadı).
// Daha büyük oran adlı istisnadır.
#pragma once

#include <cmath>
#include <stdexcept>

#include "fpe.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::unsteady {

struct TimeCoefficients {
    int order = 1;
    double dt = 0.0;
    double lead = 1.0;   // c₀
    double trail = 0.0;  // c₂

    // [c₀Uⁿ⁺¹ + c₁Uⁿ + c₂Uⁿ⁻¹]/Δt; back = Uⁿ − Uⁿ⁻¹.
    double derivative(double next, double now, double back) const noexcept {
        return (lead * (next - now) - trail * back) / dt;
    }
};

inline double largest_step_ratio() noexcept { return 1.0 + std::sqrt(2.0); }

inline TimeCoefficients bdf1(double dt) {
    if (!std::isfinite(dt) || !(dt > 0.0)) {
        throw std::invalid_argument("HRMA zamana bağlı: Δt sonlu ve pozitif olmalı");
    }
    return {1, dt, 1.0, 0.0};
}
inline TimeCoefficients bdf2(double dt, double previous) {
    TimeCoefficients c = bdf1(dt);
    if (!std::isfinite(previous) || !(previous > 0.0)) {
        throw std::invalid_argument("HRMA zamana bağlı: önceki Δt sonlu ve pozitif olmalı");
    }
    const double r = dt / previous;
    if (!(r < largest_step_ratio())) {
        throw std::invalid_argument(
            "HRMA zamana bağlı: Δt bir adımda 1+√2 kattan fazla büyüyemez (BDF2 kararlılığı)");
    }
    c.order = 2;
    c.lead = (1.0 + 2.0 * r) / (1.0 + r);
    c.trail = r * r / (1.0 + r);
    return c;
}

// Kesme hatası tahmininin çarpanları: τ = a·(Uⁿ⁺¹−Uⁿ) + b·(Uⁿ−Uⁿ⁻¹) + c·(Uⁿ⁻¹−Uⁿ⁻²).
struct TruncationWeights {
    bool available = false;
    double a = 0.0, b = 0.0, c = 0.0;
};
// h0 = Δt, h1 = tⁿ−tⁿ⁻¹, h2 = tⁿ⁻¹−tⁿ⁻² (bilinmiyorsa 0).
inline TruncationWeights truncation_weights(int order, double h0, double h1, double h2) noexcept {
    TruncationWeights w;
    if (order == 1) {
        if (h1 > 0.0) {  // Δt·[(d0/h0 − d1/h1)/(h0+h1)]
            w = {true, 1.0 / (h0 + h1), -h0 / (h1 * (h0 + h1)), 0.0};
        }
        return w;
    }
    if (h1 > 0.0 && h2 > 0.0) {
        // s01 = (d0/h0 − d1/h1)/(h0+h1), s12 = (d1/h1 − d2/h2)/(h1+h2),
        // U[4] = (s01 − s12)/(h0+h1+h2), τ = h0(h0+h1)U[4].
        const double f = h0 * (h0 + h1) / (h0 + h1 + h2);
        w.available = true;
        w.a = f / (h0 * (h0 + h1));
        w.b = -f / h1 * (1.0 / (h0 + h1) + 1.0 / (h1 + h2));
        w.c = f / (h2 * (h1 + h2));
    }
    return w;
}

}  // namespace hrma::native::unsteady
