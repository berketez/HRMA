// muscl.hpp — minmod MUSCL eğimleri ve JST hücre şok sensörü.
//
// KAYNAKLAR (kâhinle aynı künyeler; kaynak doğrulanmadı — bu oturumda
// yayınlar yeniden açılmadı):
//   * MUSCL + minmod, ilkel değişkenlerde: van Leer, JCP 32 (1979); Toro,
//     3. baskı, §13.4. Kâhin: euler_core.minmod, limited_slopes, _edge_states.
//   * Şok sensörü: Jameson, Schmidt & Turkel, AIAA 81-1259 (1981) basınç
//     anahtarı ν = |p₊ − 2p₀ + p₋| / (p₊ + 2p₀ + p₋), yalnız sıkışmada; eğim
//     çarpanı φ = clamp((θ − ν)/(θ − θ_alt), 0, 1), ν 3×3 komşuluk maks.
//     Eşikler θ = 0,08 ve θ_alt = 0,04 HRMA'nın kendi ölçümüdür (gerekçe
//     euler_core.SHOCK_SENSOR_THRESHOLD(_LOW) yanında); C++ kopyası testle
//     Python sabitine bağlıdır (tests/cfd_native/test_euler_kahin.py).
#pragma once

#include <cmath>
#include <cstddef>
#include <vector>

#include "axisym_view.hpp"
#include "fpe.hpp"
#include "par.hpp"
#include "span_checked.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::euler {

constexpr double kShockSensorThreshold = 0.08;
constexpr double kShockSensorThresholdLow = 0.04;

// Aynı işaretliyse mutlakça küçüğü, değilse 0. a*b çarpımı kurulmaz: çok
// küçük farklarda alt taşma eğimi sessizce sıfırlardı.
inline double minmod(double a, double b) noexcept {
    const double lo = a < b ? a : b;
    const double hi = a < b ? b : a;
    return lo > 0.0 ? lo : (hi < 0.0 ? hi : 0.0);
}

// İkinci farkla normalize basınç anahtarı; yalnız sıkışmada (akış yönünde
// basınç artıyor) sıfırdan farklı. vel = o yöndeki hız bileşeni.
inline double pressure_switch(double p_m, double p_0, double p_p, double vel) noexcept {
    const double nu = std::fabs(p_p - 2.0 * p_0 + p_m) / (p_p + 2.0 * p_0 + p_m);
    const double dp = p_p - p_m;
    // (dp)·sign(vel) > 0; vel = 0 → sign 0 → sıkışma değil.
    const bool compressing = (vel > 0.0 && dp > 0.0) || (vel < 0.0 && dp < 0.0);
    return compressing ? nu : 0.0;
}

// 3×3 komşuluk maksimumu (kenarda kırpık), önce i sonra j. tmp aynı boyda.
inline void max3x3(const axisym::Grid2<double>& nu, const axisym::Grid2<double>& tmp) noexcept {
    const std::size_t ni = nu.rows();
    const std::size_t nj = nu.cols();
    const auto larger = [](double a, double b) noexcept { return a > b ? a : b; };
    par::each(ni, nj, 1.0, [&](std::size_t i) {
        const auto c = nu.row(i);
        const auto lo = nu.row(i > 0 ? i - 1 : i);
        const auto hi = nu.row(i + 1 < ni ? i + 1 : i);
        const auto t = tmp.row(i);
        for (std::size_t j = 0; j < nj; ++j) {
            t[j] = larger(c[j], larger(lo[j], hi[j]));
        }
    });
    par::each(ni, nj, 1.0, [&](std::size_t i) {
        const auto t = tmp.row(i);
        const auto out = nu.row(i);
        for (std::size_t j = 0; j < nj; ++j) {
            const double left = t[j > 0 ? j - 1 : j];
            const double right = t[j + 1 < nj ? j + 1 : j];
            out[j] = larger(t[j], larger(left, right));
        }
    });
}

// ν → φ eğim çarpanı.
inline double slope_factor(double nu, double threshold, double threshold_low) noexcept {
    const double phi = (threshold - nu) / (threshold - threshold_low);
    return phi < 0.0 ? 0.0 : (phi > 1.0 ? 1.0 : phi);
}

}  // namespace hrma::native::euler
