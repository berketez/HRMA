// rx_precond.hpp — düşük Mach: AUSM⁺-up yüz akısı ve Weiss–Smith ön koşullu
// (sözde zamanlı) kararlı ilerletmenin hücre dönüşümü.
//
// NEDEN: açık şemada Δt = Δx/a; portta u ≈ 10 m/s, a ≈ 1000 m/s olduğundan
// akışın bir geçişi yüz binlerce adım ister. Ön koşullama sözde zaman türevini
// değiştirir (akustik hız ~U_r'ye iner), kalıntıyı DEĞİŞTİRMEZ: R = 0 aynıdır.
//
// ÖN KOŞUL (J. M. Weiss, W. A. Smith, "Preconditioning applied to variable and
// constant density flows", AIAA J. 33 (1995) 2050–2057 — kaynak doğrulanmadı:
// makale açılmadı; Γ⁻¹ aşağıda ideal gaz karışımı için türetildi, W1 sınaması
// kararlı çözümün değişmediğini ölçer). Q = (p, u, T, Y), Γ ∂Q/∂τ = R:
//     Y_s,τ = (R_s − Y_s R_ρ)/ρ
//     u,τ   = (R_m − u R_ρ)/ρ
//     Q_h   = R_E − H R_ρ − u·(R_m − u R_ρ) − Σ h_s ρ Y_s,τ
//     p,τ   = U_r² [ R_ρ + Q_h/(c_p T) + (ρ/R) Σ R_s Y_s,τ ]
//     T,τ   = (Q_h + p,τ)/(ρ c_p)
// U_r = a verilince ön koşulsuz denklemlerdir (ρ, ρu, ρE, ρY'nin zincir kuralı).
//
// AKI: M.-S. Liou, "A sequel to AUSM, Part II: AUSM⁺-up for all speeds", JCP 214
// (2006) 137–170; K_p = 0,25, K_u = 0,75, σ = 1, β = 1/8, α = 3/16(−4 + 5 f_a²).
// Katsayılar bellekten yazıldı: kaynak doğrulanmadı; tutarlılık (eşit durumda
// kesin akı) ve bilinen çözümler sınanır. Kesme Mach'ı M_co = U_ref/a.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstddef>

#include "axisym_view.hpp"
#include "fpe.hpp"
#include "rx_flux.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::rx {

constexpr double kAusmKp = 0.25;
constexpr double kAusmKu = 0.75;
constexpr double kAusmBeta = 0.125;

struct AusmFace {
    double mach;   // yüz Mach sayısı (kütle akısı)
    double p;      // yüz basıncı
    double a;      // yüz ses hızı
};

HRMA_FORCE_INLINE AusmFace ausm_up_face(const FaceSide& l, const FaceSide& r,
                                        double u_ref) noexcept {
    const double a = 0.5 * (sound_speed(l) + sound_speed(r));
    const double ml = l.un / a, mr = r.un / a;
    const double mean2 = 0.5 * (ml * ml + mr * mr);
    const double co = u_ref / a;
    const double mo = std::sqrt(std::min(1.0, std::max(mean2, co * co)));
    const double fa = mo * (2.0 - mo);
    const double alpha = 0.1875 * (-4.0 + 5.0 * fa * fa);
    const auto m2 = [](double m, double s) noexcept { return s * 0.25 * (m + s) * (m + s); };
    const auto split_m = [&](double m, double s) noexcept {
        if (std::fabs(m) >= 1.0) return 0.5 * (m + s * std::fabs(m));
        return m2(m, s) * (1.0 - s * 16.0 * kAusmBeta * m2(m, -s));
    };
    const auto split_p = [&](double m, double s) noexcept {
        if (std::fabs(m) >= 1.0) return m * s > 0.0 ? 1.0 : 0.0;
        return m2(m, s) * ((s * 2.0 - m) - s * 16.0 * alpha * m * m2(m, -s));
    };
    const double rho = 0.5 * (l.rho + r.rho);
    const double pl = split_p(ml, 1.0), pr = split_p(mr, -1.0);
    AusmFace f;
    f.a = a;
    f.mach = split_m(ml, 1.0) + split_m(mr, -1.0) -
             kAusmKp / fa * std::max(1.0 - mean2, 0.0) * (r.p - l.p) / (rho * a * a);
    f.p = pl * l.p + pr * r.p - kAusmKu * pl * pr * (l.rho + r.rho) * fa * a * (r.un - l.un);
    return f;
}

// Korunumlu: üst akım tarafının gerçek toplam entalpisi (J/kg) işlevle istenir.
template <class TotalEnthalpy>
HRMA_FORCE_INLINE RxFaceFlux ausm_up_flux(const FaceSide& l, const FaceSide& r, double u_ref,
                                          const TotalEnthalpy& total_enthalpy) {
    const AusmFace f = ausm_up_face(l, r, u_ref);
    const bool left = f.mach >= 0.0;
    const FaceSide& k = left ? l : r;
    const double mass = f.mach * f.a * k.rho;
    const double e = mass * total_enthalpy(left);
    return {mass, mass * k.un + f.p, mass * k.ut, e, e};
}

// U_r²: yerel hız ile U_ref'in büyüğü, ses hızını aşmaz.
HRMA_FORCE_INLINE double reference_speed2(double speed2, double a2, double u_ref,
                                          bool precondition) noexcept {
    return precondition ? std::min(a2, std::max(speed2, u_ref * u_ref)) : a2;
}

// Bir yüz yönündeki en büyük sözde dalga hızı. İkinci terim, AUSM⁺-up'ın
// basınç sönümünün (K_p Δp/(f_a a)) ön koşulla çarpılmış özdeğeridir. Üçüncü
// terim hız sönümünündür (K_u): tek–çift hız kipinde, M → 0 ve iki yüzle
//     du/dτ = −1,5 f_a a u/Δ,   f_a a = U (2 − U/a),  U = max(|u_n|, U_ref).
// ÖLÇÜLDÜ (TUM kamarası, U_r = U_ref = 250 m/s): bu terim yokken duvar dibinde
// u_r hücreden hücreye ±25 m/s işaret değiştiriyordu; CFL 0,7'de söner, 0,8'de
// sürer. K_u U (2 − U/a) ile CFL 0,8'de de söner. Tekdüze durgun gazda kip eski
// adımla da sönüyor; yani bağıntı gerekli sınırın kestirimidir, türetilmiş kesin
// eşiği değildir. Ön koşulsuz kipte (U_r = a) etkisizdir: x(2 − x)a ≤ a.
HRMA_FORCE_INLINE double pseudo_speed(double un, double a2, double ur2, double u_ref) noexcept {
    const double b = ur2 / a2, q = 1.0 - b;
    const double wave =
        0.5 * ((1.0 + b) * std::fabs(un) + std::sqrt(un * un * q * q + 4.0 * ur2));
    const double a = std::sqrt(a2), u = std::min(a, std::max(u_ref, std::fabs(un)));
    return std::max({wave, 0.5 * kAusmKp * ur2 / u, kAusmKu * u * (2.0 - u / a)});
}

}  // namespace hrma::native::rx
