// transport.hpp — gaz taşınım özellikleri: μ(T), k_eff (V31 VİSKOZ kulvarı).
// Kâhin: hrma/cfd/gas_transport.py (main).
//
//     μ(T)  = μ_ref · (T/T_ref)^n
//     k_eff = cp · (μ/Pr + μ_t/Pr_t)
//
// YENİ YASA YOK: μ_ref, cp, Pr ve üs n ÇÖZÜLMÜŞ değer olarak Python
// sarmalayıcısından (resolve_gas_transport) gelir. Bartz bağıntısının üssü ve
// katsayısı burada ikinci kez YAZILMAZ (tek kaynak
// hrma/analysis/heat_transfer_analysis.py).
#pragma once

#include <cmath>
#include <string>

#include "fpe.hpp"
#include "gradients.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::viscous {

/// Türbülanslı Prandtl sayısı (model sabiti).
/// Birincil kaynak: Allmaras, Johnson & Spalart, ICCFD7-1902 (2012), §2.1,
/// s. 2: "Turbulent heat transfer obeys a turbulent Prandtl number equal to
/// 0.9" (metin 22 Ara 2026'da okundu). Python ile eşitliği testte denetlenir.
constexpr double kPrandtlTurbulent = 0.90;

/// cp = γR/(γ−1) özdeşliğinin bağıl toleransı (viscous.GAS_CONSISTENCY_TOL).
constexpr double kGasConsistencyTol = 1.0e-9;

struct GasTransport {
    double gamma = 0.0;
    double T_ref = 0.0;
    double mu_ref = 0.0;
    double cp = 0.0;
    double prandtl = 0.0;
    double prandtl_turbulent = kPrandtlTurbulent;
    double viscosity_exponent = 0.0;

    /// Tanım alanı denetimi; kusurlu alan ADIYLA reddedilir.
    void validate() const {
        const auto one = [](double v, double lower, const char* name) {
            if (!finite_bits(v) || !(v > lower)) {
                throw InvalidInput(std::string("GasTransport.") + name + " > " +
                                   (lower == 1.0 ? "1" : "0") +
                                   " ve sonlu olmalı; gelen " + std::to_string(v));
            }
        };
        one(gamma, 1.0, "gamma");  // γ = 1'de cp = γR/(γ−1) tanımsız
        one(T_ref, 0.0, "T_ref");
        one(mu_ref, 0.0, "mu_ref");
        one(cp, 0.0, "cp");
        one(prandtl, 0.0, "prandtl");
        one(prandtl_turbulent, 0.0, "prandtl_turbulent");
        if (!finite_bits(viscosity_exponent)) {
            throw InvalidInput("GasTransport.viscosity_exponent sonlu olmalı");
        }
    }

    /// İki ayrı gaz modeliyle koşmayı engeller: cp = γR/(γ−1).
    void check_gas_constant(double R) const {
        if (!finite_bits(R) || !(R > 0.0)) {
            throw InvalidInput("R pozitif ve sonlu olmalı; gelen " + std::to_string(R));
        }
        const double expected = gamma * R / (gamma - 1.0);
        const double diff = std::fabs(cp - expected) / expected;
        if (diff > kGasConsistencyTol) {
            throw InvalidInput("gaz modeli tutarsız: cp = " + std::to_string(cp) +
                               ", γR/(γ−1) = " + std::to_string(expected) +
                               " J/(kg·K)");
        }
    }

    /// μ(T) [Pa·s]; T > 0 çağıranın sorumluluğudur (çekirdek önce denetler).
    double viscosity(double T) const noexcept {
        return mu_ref * std::pow(T / T_ref, viscosity_exponent);
    }

    /// k_eff [W/(m·K)] (μ_t = 0 → laminer; bit düzeyinde aynı ifade).
    double conductivity(double mu, double mu_t) const noexcept {
        return cp * (mu / prandtl + mu_t / prandtl_turbulent);
    }
};

/// Bir satırın viskozitesi; üs 0 ise (sabit özellikli akışkan) pow çağrılmaz.
inline void viscosity_row(const GasTransport& tr, ConstField T, Field mu,
                          Index n) noexcept {
    if (tr.viscosity_exponent == 0.0) {
        for (Index j = 0; j < n; ++j) {
            mu[j] = tr.mu_ref;
        }
        return;
    }
    for (Index j = 0; j < n; ++j) {
        mu[j] = tr.viscosity(T[j]);
    }
}
/// Bütün alan (hücre başına bir üs alma: ~15 ns).
inline void viscosity_field(const GasTransport& tr, ConstField T, Field mu, Index n) noexcept {
    par::rows(n, 15.0, [&](const par::Range& r) {
        viscosity_row(tr, T.subspan(r.lo, r.hi - r.lo), mu.subspan(r.lo, r.hi - r.lo),
                      r.hi - r.lo);
    });
}

}  // namespace hrma::native::viscous
