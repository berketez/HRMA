// e3_sa.hpp — Spalart–Allmaras (SA-noft2 + negatif dal) 3B hücre ve yüz terimleri.
//
// MODEL FORMÜLÜ BURADA YOKTUR: kaynak, f_v1, f_n, Γ ve μ_t `sa_neg.hpp`nin
// işlevlerinden çağrılır (birincil kaynağı orada: Allmaras, Johnson & Spalart,
// ICCFD7-1902, 2012). Bu başlık yalnız 3B'nin geometriye bağlı birleştirmesidir:
//
//   ∂(ρν̃)/∂t = −∇·(ρuν̃) + ρ(P − D) + (1/σ)∇·(Γ∇ν̃)
//              + (c_b2/σ)ρ|∇ν̃|² − (1/σ)(Γ/ρ)∇ρ·∇ν̃,   Γ = μ + ρν̃ f_n   (Denk. 9)
//
// TAŞINIM: yüzün kütle akısı ortalama akışın kendi HLLC akısıdır (vekil değil;
// ayrık süreklilikle tam tutarlı), ν̃ yukarı akıştan alınır. Varsayılan birinci
// mertebe (NASA TMR'deki CFL3D ve FUN3D sonuçları da öyle); istenirse minmod
// eğimli ikinci mertebe.
#pragma once

#include <cmath>
#include <cstddef>

#include "fpe.hpp"
#include "sa_neg.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::e3 {

using viscous::SaScheme;

// Yüzdeki yukarı akış ν̃'si; LL, L | R, RR yüzün iki yanındaki hücreler.
inline double sa_face_value(double mass, double ll, double l, double r, double rr,
                            SaScheme scheme) noexcept {
    if (scheme == SaScheme::upwind1) {
        return mass >= 0.0 ? l : r;
    }
    return mass >= 0.0 ? l + 0.5 * viscous::sa_minmod(l - ll, r - l)
                       : r - 0.5 * viscous::sa_minmod(r - l, rr - r);
}

// Γ∇ν̃·n̂/σ, yüz değerlerinden. Γ ≤ 0 olamaz (Denk. 20; μ > 0 iken).
inline double sa_face_diffusion(double rho, double nt, double mu, double dnt_dn) noexcept {
    return viscous::sa_diffusion_coefficient(rho, nt, mu) * dnt_dn / viscous::sa::sigma;
}

struct SaCell {
    double rate;        // hücre içi terimlerin toplamı [kg/(m·s²)]
    double derivative;  // ∂(P − D)/∂(ρν̃) [1/s]
};

// grad2 = |∇ν̃|², cross = ∇ρ·∇ν̃, d: duvara mesafe.
inline SaCell sa_cell(double rho, double nt, double mu, double omega, double d, double grad2,
                      double cross) noexcept {
    const viscous::SaSource s = viscous::sa_source(rho, nt, mu, omega, d);
    const double gam = viscous::sa_diffusion_coefficient(rho, nt, mu);
    return {s.production - s.destruction +
                (viscous::sa::cb2 * rho * grad2 - gam / rho * cross) / viscous::sa::sigma,
            s.derivative};
}

}  // namespace hrma::native::e3
