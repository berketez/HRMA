// wall_output.hpp — duvar dizilerinden türeyen büyüklükler: y⁺, kurtarma
// sıcaklığı, h_g, sürtünme itki kaybı (V31 VİSKOZ kulvarı).
// Kâhin: hrma/cfd/wall_output.py, y⁺ için hrma/cfd/steady.py
// (_viscous_output_block), kurtarma için hrma/flow/boundary_layer.py (main).
//
// Yalnız SAYI üretir. Kaynak imi, künye, "çözülmemiş duvar" hükmü ve Türkçe
// beyan metinleri Python'da kalır (tek yer).
#pragma once

#include <cmath>
#include <string>

#include "fpe.hpp"
#include "gradients.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::viscous {

/// Kurtarma faktörü üsleri: r = Pr^(1/2) laminer, Pr^(1/3) türbülanslı.
/// Künye (kâhinin verdiği): Sutton & Biblarz, 9. baskı, Böl. 8. Bu turda
/// sayfa/denklem numarası DOĞRULANMADI. Python ile eşitlik testte denetlenir.
constexpr double kRecoveryLaminar = 0.5;
constexpr double kRecoveryTurbulent = 1.0 / 3.0;

inline double recovery_factor(double prandtl, bool turbulent) {
    if (!finite_bits(prandtl) || !(prandtl > 0.0)) {
        throw InvalidInput("Prandtl sayısı pozitif ve sonlu olmalı; gelen " +
                           std::to_string(prandtl));
    }
    return std::pow(prandtl, turbulent ? kRecoveryTurbulent : kRecoveryLaminar);
}

/// T_aw = T_e(1 + r(γ−1)/2·M_e²) (enerji denkleminin kendisi; r tanımıyla).
inline double recovery_temperature(double T_e, double mach, double gamma,
                                   double r) noexcept {
    return T_e * (1.0 + r * 0.5 * (gamma - 1.0) * (mach * mach));
}

/// y⁺ = ρ_w u_τ y/μ_w, u_τ = √(|τ_w|/ρ_w), y = duvar-normal ilk hücre merkezi
/// uzaklığı, ρ_w = p_hücre/(R·T_w) (∂p/∂n ≈ 0: sınır tabakası yaklaşımı).
inline void wall_y_plus(const Geometry& g, ConstField p_cell, ConstField T_wall,
                        ConstField tau, ConstField mu_wall, double R, Field out) {
    const Index ni = g.ni();
    require_size(p_cell, ni, "p_cell");
    require_size(T_wall, ni, "T_wall");
    require_size(tau, ni, "tau_wall");
    require_size(mu_wall, ni, "mu_wall");
    require_positive(p_cell, "p_cell");
    require_positive(T_wall, "T_wall");
    require_positive(mu_wall, "mu_wall");
    require_finite(tau, "tau_wall");
    if (!finite_bits(R) || !(R > 0.0)) {
        throw InvalidInput("R pozitif ve sonlu olmalı");
    }
    for (Index i = 0; i < ni; ++i) {
        const double rho_w = p_cell[i] / (R * T_wall[i]);
        const double u_tau = std::sqrt(std::fabs(tau[i]) / rho_w);
        out[i] = rho_w * u_tau * g.wall_dist[i] / mu_wall[i];
    }
}

/// h_g = q_w/(T_aw − T_w). T_aw ≤ T_w ya da h_g ≤ 0 → InvalidInput (tanımsız
/// ya da ters işaretli değer yayımlanmaz; adyabatik koşu burada düşer).
inline void heat_transfer_coefficient(ConstField q, ConstField T_aw, ConstField T_wall,
                                      Field out) {
    const Index n = q.size();
    require_size(T_aw, n, "T_aw");
    require_size(T_wall, n, "T_wall");
    require_finite(q, "q_wall");
    require_positive(T_aw, "T_aw");
    require_positive(T_wall, "T_wall");
    for (Index i = 0; i < n; ++i) {
        const double dT = T_aw[i] - T_wall[i];
        if (!(dT > 0.0)) {
            throw InvalidInput("T_aw ≤ T_w (istasyon " + std::to_string(i) +
                               "): h_g = q_w/(T_aw − T_w) tanımsız");
        }
        const double h = q[i] / dT;
        if (!(h > 0.0)) {
            throw InvalidInput("h_g ≤ 0 (istasyon " + std::to_string(i) +
                               "): ısı akısı akışkandan duvara değil");
        }
        out[i] = h;
    }
}

struct FrictionLoss {
    double traction_N;             // ∮(τ·n̂)_z dA, itkiyi AZALTAN yönde pozitif
    double tangential_N;           // ∮τ_w(t̂·ê_z) dA (yalnız kayma)
    double momentum_thrust_N;      // çıkış düzlemi Σρu_z(u·S)
    double exit_pressure_force_N;  // Σ p S_z (mutlak basınç)
    double exit_mass_flow_kg_s;
    double loss_fraction;          // traction / momentum_thrust
};

/// Duvar sürtünmesinin itki kaybı. exit_prim: 4*nj [ρ|u_z|u_r|p], çıkış
/// düzlemi: boundary_order = 1'de son hücreler, 2'de yüze dışdeğer durum
/// (euler::extrapolate_face). τ_w ve çekiş viskoz kalıntının kendi duvar
/// akısıdır; duvar türevinin mertebesi orada seçilir (viscous_flux.hpp).
inline FrictionLoss friction_thrust_loss(const Geometry& g, ConstField tau,
                                         ConstField traction_z, ConstField exit_prim) {
    const Index ni = g.ni(), nj = g.nj();
    require_size(tau, ni, "tau_wall");
    require_size(traction_z, ni, "traction_z");
    require_size(exit_prim, 4 * nj, "exit_prim");
    require_finite(tau, "tau_wall");
    require_finite(traction_z, "traction_z");
    require_finite(exit_prim, "exit_prim");
    FrictionLoss f{};
    for (Index i = 0; i < ni; ++i) {
        f.traction_N -= traction_z[i] * g.wall_area[i];
        f.tangential_N += tau[i] * g.wall_nr[i] * g.wall_area[i];
    }
    for (Index j = 0; j < nj; ++j) {
        const Index q = ni * nj + j;
        const double uz = exit_prim[nj + j], ur = exit_prim[2 * nj + j];
        const double m = exit_prim[j] * (uz * g.fi.sz[q] + ur * g.fi.sr[q]);
        f.exit_mass_flow_kg_s += m;
        f.momentum_thrust_N += m * uz;
        f.exit_pressure_force_N += exit_prim[3 * nj + j] * g.fi.sz[q];
    }
    if (!(f.momentum_thrust_N > 0.0)) {
        throw InvalidInput("çıkış momentum akısı pozitif değil: kayıp kesri tanımsız");
    }
    f.loss_fraction = f.traction_N / f.momentum_thrust_N;
    return f;
}

}  // namespace hrma::native::viscous
