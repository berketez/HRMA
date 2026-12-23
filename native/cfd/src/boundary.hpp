// boundary.hpp — eksenel simetrik Euler sınır durumları (hayalet hücreler).
//
// KAYNAKLAR (kâhinle aynı künyeler; kaynak doğrulanmadı — bu oturumda
// yayınlar yeniden açılmadı, formüller hrma/cfd/euler_core.py'den taşındı):
//   * Giriş (rezervuar, Riemann değişmezi): Blazek, "Computational Fluid
//     Dynamics: Principles and Applications", 3. baskı §8.4; Whitfield &
//     Janus, AIAA-84-1552 (1984). Kâhin: inlet_state_from_stagnation.
//   * Çıkış: normal Mach ≥ 1 → sıfırıncı mertebe dışdeğerleme; ses-altı ve
//     Pb verilmişse statik basınç Pb. İsteğe bağlı karakteristik biçim ve
//     'core_pressure' çapası (Blazek §8.4 uyumluluk bağıntıları). Kâhin:
//     _outlet_state.
//   * Kayma duvarı yıldız basıncı (iki-genişleme, TRRS): Toro, 3. baskı,
//     §4.3.2 Eş. 4.46'nın simetrik hâli; Lean: HRMA.wallStarTR_pos. Kâhin:
//     wall_star_pressure_trrs.
#pragma once

#include <cmath>
#include <cstddef>

#include "axisym_view.hpp"
#include "fpe.hpp"
#include "gas.hpp"
#include "span_checked.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::euler {

// Tek hücrenin ilkel durumu.
struct PrimState {
    double rho;
    double uz;
    double ur;
    double p;
};

// Rezervuar girişinin satır-sabit katsayıları (γ, R, P0, T0'dan bir kez).
struct Reservoir {
    double gamma;
    double R;
    double P0;
    double T0;
    double a0;     // rezervuar ses hızı
    double k;      // 2/(γ−1)
    double j_min;  // durgun rezervuar ucu: −k·a0
    double j_max;  // vakuma genleşme ucu: a0·√k
    double expo;   // γ/(γ−1)

    Reservoir(double gamma_, double R_, double P0_, double T0_) noexcept
        : gamma(gamma_), R(R_), P0(P0_), T0(T0_),
          a0(std::sqrt(gamma_ * R_ * T0_)),
          k(2.0 / (gamma_ - 1.0)),
          j_min(-k * a0),
          j_max(a0 * std::sqrt(2.0 / (gamma_ - 1.0))),
          expo(gamma_ / (gamma_ - 1.0)) {}
};

// Giden C⁻ değişmezi J⁻ = u − 2a/(γ−1) içeriden; durma entalpisi ve entropi
// rezervuardan. J⁻ fiziksel banda ([−2a0/(γ−1), a0·√(2/(γ−1))]) kırpılır —
// kâhinle aynı beyanlı bant. Bandın vakum ucunda a_b = 0 olur ve durum
// tanımsızdır: kâhin NaN üretir, burada adlı istisna.
inline PrimState inlet_state(const PrimState& interior, const Reservoir& res, std::size_t j) {
    const double g = res.gamma;
    const double a_int = sound_speed(interior.rho, interior.p, g);
    double j_minus = interior.uz - res.k * a_int;
    j_minus = j_minus < res.j_min ? res.j_min : (j_minus > res.j_max ? res.j_max : j_minus);
    const double disc = (g + 1.0) / (g - 1.0) * res.a0 * res.a0 -
                        0.5 * (g - 1.0) * (j_minus * j_minus);
    const double a_b = (g - 1.0) / (g + 1.0) * (-j_minus + std::sqrt(disc));
    const double u_b = j_minus + res.k * a_b;
    const double temp = a_b * a_b / (g * res.R);
    if (!(a_b > 0.0) || !(temp > 0.0)) {
        throw_nonphysical("giriş sınırı: rezervuar vakuma genleşti", 0, j, 0.0, 0.0);
    }
    const double p = res.P0 * std::pow(temp / res.T0, res.expo);
    const double rho = p / (res.R * temp);
    if (!physical(rho, p)) {
        throw_nonphysical("giriş sınırı", 0, j, rho, p);
    }
    return {rho, u_b, 0.0, p};
}

inline double normal_mach(const PrimState& w, double nz, double nr, double g) noexcept {
    return (w.uz * nz + w.ur * nr) / sound_speed(w.rho, w.p, g);
}

// Basıncı p_b'ye imlenen çıkış hayaleti: ρ ve u giden entropi/akustik
// dalgaların uyumluluğundan.
//   ρ_b = ρ_i + (p_b − p_i)/c²,  u_b = u_i + n̂ (p_i − p_b)/(ρ_i c)
inline PrimState outlet_characteristic(const PrimState& w, double nz, double nr, double p_b,
                                       double g, std::size_t i, std::size_t j) {
    const double c = sound_speed(w.rho, w.p, g);
    const double dp = p_b - w.p;
    const double k = -dp / (w.rho * c);
    const PrimState out{w.rho + dp / (c * c), w.uz + k * nz, w.ur + k * nr, p_b};
    if (!physical(out.rho, out.p)) {
        throw_nonphysical("çıkış sınırı (karakteristik)", i, j, out.rho, out.p);
    }
    return out;
}

// Eksen aynası: ρ, u_z, p çift; u_r tek.
inline PrimState mirror_axis(const PrimState& w) noexcept { return {w.rho, w.uz, -w.ur, w.p}; }

// Kayma duvarı aynası: yalnız duvar-normal bileşen yansır.
inline PrimState mirror_wall_slip(const PrimState& w, double nz, double nr) noexcept {
    const double vn = w.uz * nz + w.ur * nr;
    return {w.rho, w.uz - 2.0 * vn * nz, w.ur - 2.0 * vn * nr, w.p};
}

// Kaymaz duvar aynası (viskoz koşunun MUSCL hayaleti): iki bileşen de yansır.
inline PrimState mirror_wall_noslip(const PrimState& w) noexcept {
    return {w.rho, -w.uz, -w.ur, w.p};
}

// p* = p·[1 + (γ−1)M_n/2]^(2γ/(γ−1)); taban ≤ 0 (vakum) → 0.
inline double wall_star_pressure(double p, double mach_n, double g) noexcept {
    const double base = 1.0 + 0.5 * (g - 1.0) * mach_n;
    return base > 0.0 ? p * std::pow(base, 2.0 * g / (g - 1.0)) : 0.0;
}

}  // namespace hrma::native::euler
