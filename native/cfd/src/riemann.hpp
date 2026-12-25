// riemann.hpp — yüzey-normal çerçevesinde HLLC ve HLL akıları (tek yüz).
//
// KAYNAKLAR (kâhinle aynı künyeler; formüller kâhinden taşındı, kitap bu
// oturumda yeniden açılmadı: kaynak doğrulanmadı — denklem numaraları
// hrma/cfd/riemann.py'nin beyanıdır):
//   * HLLC: Toro, 3. baskı (2009), §10.4: S* Eş. 10.37; U*_K Eş. 10.39;
//     akı seçimi Eş. 10.26 (F = F_K + S_K (U*_K − U_K)).
//   * Dalga hızları: Einfeldt tipi, Roe ortalamalı (Toro §10.5.1, Eş. 10.49-
//     10.54; B. Einfeldt, SIAM J. Numer. Anal. 25(2), 1988):
//       S_L = min(u_L − a_L, ũ − ã),  S_R = max(u_R + a_R, ũ + ã).
//   * HLL: Harten, Lax & van Leer (1983); Toro §10.3 Eş. 10.21.
//     Kâhini gelistirme-c1:hrma/cfd/riemann.py hll_flux.
//
// Kâhin bütün dalları hesaplayıp np.where ile seçer. Burada önce K tarafı
// (sol/sağ) seçilir, yıldız durumu BİR kez kurulur. Seçim ağacı aynıdır:
//   S_L ≥ 0 → F_L;  S_L < 0 ≤ S* → F*_L;  S* < 0 ≤ S_R → F*_R;  değilse F_R.
// İşlem sırası her dalda kâhinle aynıdır (ref'te yuvarlama düzeyi eşitlik).
//
// ÖNKOŞUL: iki durum da fiziksel (sonlu, ρ > 0, p > 0). Kapı çağıranda
// (euler_residual.hpp); bu işlevler denetlemez, kırpmaz.
#pragma once

#include <cmath>

#include "axisym_view.hpp"
#include "fpe.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::euler {

struct FaceState {
    double rho;
    double un;  // yüzey-normal hız
    double ut;  // teğet hız
    double p;
};

struct FaceFlux {
    double mass;
    double mom_n;
    double mom_t;
    double energy;
};

// HLLC ve HLL'nin ORTAK ara büyüklükleri: toplam enerji + dalga hızları.
struct WaveBounds {
    double e_l;
    double e_r;
    double s_l;
    double s_r;
};

HRMA_FORCE_INLINE WaveBounds einfeldt_roe_bounds(const FaceState& l, const FaceState& r,
                                                double g) noexcept {
    const double gm1 = g - 1.0;
    const double a_l = std::sqrt(g * l.p / l.rho);
    const double a_r = std::sqrt(g * r.p / r.rho);
    const double e_l = l.p / gm1 + 0.5 * l.rho * (l.un * l.un + l.ut * l.ut);
    const double e_r = r.p / gm1 + 0.5 * r.rho * (r.un * r.un + r.ut * r.ut);
    const double h_l = (e_l + l.p) / l.rho;
    const double h_r = (e_r + r.p) / r.rho;
    // Roe ortalamaları
    const double sq_l = std::sqrt(l.rho);
    const double sq_r = std::sqrt(r.rho);
    const double inv = 1.0 / (sq_l + sq_r);
    const double un_roe = (sq_l * l.un + sq_r * r.un) * inv;
    const double ut_roe = (sq_l * l.ut + sq_r * r.ut) * inv;
    const double h_roe = (sq_l * h_l + sq_r * h_r) * inv;
    const double a_roe_sq = gm1 * (h_roe - 0.5 * (un_roe * un_roe + ut_roe * ut_roe));
    const double a_roe = std::sqrt(a_roe_sq > 0.0 ? a_roe_sq : 0.0);
    const double l1 = l.un - a_l;
    const double l2 = un_roe - a_roe;
    const double r1 = r.un + a_r;
    const double r2 = un_roe + a_roe;
    return {e_l, e_r, l1 < l2 ? l1 : l2, r1 > r2 ? r1 : r2};
}

HRMA_FORCE_INLINE FaceFlux hllc_flux(const FaceState& l, const FaceState& r, double g) noexcept {
    const WaveBounds b = einfeldt_roe_bounds(l, r, g);
    const double dl = l.rho * (b.s_l - l.un);
    const double dr = r.rho * (b.s_r - r.un);
    const double s_star = (r.p - l.p + l.un * dl - r.un * dr) / (dl - dr);

    // K tarafı: S_L ≥ 0 ya da S* ≥ 0 → sol.
    const bool left = (b.s_l >= 0.0) | (s_star >= 0.0);
    const double rho = left ? l.rho : r.rho;
    const double un = left ? l.un : r.un;
    const double ut = left ? l.ut : r.ut;
    const double p = left ? l.p : r.p;
    const double e = left ? b.e_l : b.e_r;
    const double s = left ? b.s_l : b.s_r;
    // Yıldız kolu etkin mi (değilse salt fiziksel akı F_K).
    const bool star = left ? (b.s_l < 0.0) : (b.s_r >= 0.0);

    const double denom = s - s_star;
    // s == S* yalnız sıfır genişlikli yıldız bölgesinde olur (kâhinle aynı
    // güvenli payda; o durumda U* = coef·… çarpımı coef = 0 verir).
    const double safe = std::fabs(denom) < 1e-300 ? 1.0 : denom;
    const double coef = rho * (s - un) / safe;
    const double e_star =
        coef * (e / rho + (s_star - un) * (s_star + p / (rho * (s - un))));

    const double f_mass = rho * un;
    const double f_mn = rho * un * un + p;
    const double f_mt = rho * un * ut;
    const double f_e = (e + p) * un;
    return {star ? f_mass + s * (coef - rho) : f_mass,
            star ? f_mn + s * (coef * s_star - rho * un) : f_mn,
            star ? f_mt + s * (coef * ut - rho * ut) : f_mt,
            star ? f_e + s * (e_star - e) : f_e};
}

inline FaceFlux hll_flux(const FaceState& l, const FaceState& r, double g) noexcept {
    const WaveBounds b = einfeldt_roe_bounds(l, r, g);
    const FaceFlux fl{l.rho * l.un, l.rho * l.un * l.un + l.p, l.rho * l.un * l.ut,
                      (b.e_l + l.p) * l.un};
    const FaceFlux fr{r.rho * r.un, r.rho * r.un * r.un + r.p, r.rho * r.un * r.ut,
                      (b.e_r + r.p) * r.un};
    if (b.s_l >= 0.0) {
        return fl;
    }
    if (b.s_r <= 0.0) {
        return fr;
    }
    // Buraya s_l < 0 < s_r ile gelinir: payda kesin pozitif.
    const double den = b.s_r - b.s_l;
    const auto mix = [&](double f_l, double f_r, double u_l, double u_r) noexcept {
        return (b.s_r * f_l - b.s_l * f_r + b.s_l * b.s_r * (u_r - u_l)) / den;
    };
    return {mix(fl.mass, fr.mass, l.rho, r.rho),
            mix(fl.mom_n, fr.mom_n, l.rho * l.un, r.rho * r.un),
            mix(fl.mom_t, fr.mom_t, l.rho * l.ut, r.rho * r.ut),
            mix(fl.energy, fr.energy, b.e_l, b.e_r)};
}

// Akı işlevlerinin nesne biçimi (şablon argümanı olarak satır içine alınır).
struct Hllc {
    HRMA_FORCE_INLINE FaceFlux operator()(const FaceState& l, const FaceState& r,
                                          double g) const noexcept {
        return hllc_flux(l, r, g);
    }
};
struct Hll {
    HRMA_FORCE_INLINE FaceFlux operator()(const FaceState& l, const FaceState& r,
                                          double g) const noexcept {
        return hll_flux(l, r, g);
    }
};

}  // namespace hrma::native::euler
