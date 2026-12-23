// rx_turb.hpp — karışım uzunluğu türbülans viskozitesi (cebirsel, kararlı akış).
//
//   μ_t = ρ (l D)² |∂u_z/∂n|
//   l   = R [0,14 − 0,08 (1 − y/R)² − 0,06 (1 − y/R)⁴]        (boru; Nikuradse)
//   l   ≤ 0,09 δ                                              (sınır tabaka dış bölgesi)
//   D   = 1 − exp(−y⁺/A⁺),  y⁺ = y √(ρ τ_yerel)/μ,  A⁺ = 26    (van Driest)
// τ_yerel = (μ + μ_t)|∂u_z/∂n| — duvar gerilmesi yerine YEREL gerilme: üfleyen
// duvarda τ duvardan uzaklaştıkça τ_w + ṁ″u kadar büyür ve alt tabaka incelir
// (Patankar & Spalding'in yerel gerilmeli biçimi). μ_t önceki adımdan alınır,
// kararlı durumda denklem kendisiyle tutarlıdır.
//
// KAYNAK: H. Schlichting, Boundary-Layer Theory (7. baskı, 1979) böl. XX,
// Nikuradse bağıntısı; E. R. van Driest, J. Aeronaut. Sci. 23 (1956) 1007;
// dış bölge 0,09 δ: Escudier (1966) / Patankar & Spalding. Hepsi bellekten:
// kaynak doğrulanmadı; P2 sınaması boru sürtünmesini Prandtl–Kármán yasasıyla
// ölçer. EĞRİLİK TERİMİ (isteğe bağlı): karışım uzunluğu, hızın tepe yaptığı yerde
// μ_t = 0 verir. Hibrit portta sıcak tabaka çekirdekten hızlıdır ve hız tepesi tam
// alevin üstüne düşer; orada ısı ve oksitleyici yalnız moleküler taşınır. Prandtl'ın
// kendi düzeltmesi: μ_t = ρ l² √(S² + (l ∂S/∂n)²) (Prandtl 1925 / Schlichting böl.
// XIX — kaynak doğrulanmadı). A⁺ = 26 ve sönüm biçimi: VULCAN-CFD kuram el kitabı Denk. E4 (R. A. Baurle,
// NASA/TM-20220008776, 2022) ile aynı; diğerleri doğrulanmadı. Sınırlar: ayrılmış akış, girdap ve giriş türbülansı YOK; tepkime
// hızları ortalama sıcaklıkla (türbülans–kimya etkileşimi modeli YOK).
#pragma once

#include <cmath>

#include "fpe.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::rx {

constexpr double kVanDriestA = 26.0;
constexpr double kOuterLength = 0.09;

struct TurbulenceModel {
    bool mixing_length = false;
    bool outer_layer = false;  // l ≤ 0,09 δ (gelişen sınır tabaka); kapalıyken yalnız boru
    bool curvature = false;    // kayma yerine √(S² + (l ∂S/∂n)²): hız tepesinde μ_t ≠ 0
};

inline double nikuradse_length(double y, double radius) noexcept {
    const double s = 1.0 - y / radius;
    const double s2 = s * s;
    return radius * (0.14 - 0.08 * s2 - 0.06 * s2 * s2);
}

inline double mixing_length_viscosity(double rho, double mu, double shear, double y,
                                      double radius, double delta, double mu_t_old,
                                      double shear_slope = 0.0) noexcept {
    double l = nikuradse_length(y, radius);
    if (delta > 0.0) l = std::fmin(l, kOuterLength * delta);
    if (shear_slope != 0.0) {
        const double c = l * shear_slope;
        shear = std::sqrt(shear * shear + c * c);
    }
    const double tau = (mu + mu_t_old) * shear;
    const double y_plus = y * std::sqrt(rho * tau) / mu;
    const double damping = y_plus < 700.0 * kVanDriestA ? -std::expm1(-y_plus / kVanDriestA) : 1.0;
    const double ld = l * damping;
    return rho * ld * ld * shear;
}

}  // namespace hrma::native::rx
