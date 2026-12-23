// e3_flux.hpp — 3B yüz akıları: HLLC ve HLL (iki teğet bileşen).
//
// Durum herhangi bir dik çerçevede (ρ, u1, u2, u3, p), yüz normali aynı
// çerçevede (n1, n2, n3) verilir; akı o çerçevede döner. Formüller ve işlem
// sırası 2B çekirdeğindir (riemann.hpp; kaynaklar orada: Toro 3. bs. §10.4
// HLLC Denk. 10.26, 10.37, 10.39; §10.3 HLL Denk. 10.21; §10.5.1 Einfeldt
// tipi, Roe ortalamalı dalga hızları). Kitap bu oturumda açılmadı: kaynak
// doğrulanmadı; doğruluk 2B çekirdeğe indirgeme, tam Riemann çözümü (Sod) ve
// bağımsız NumPy kâhiniyle ölçülür.
//
// TEĞET TABANI KURULMAZ: iki teğet hız u_t = u − u_n n̂ vektörünün iki serbest
// bileşenidir ve HLLC'de temas dalgasıyla taşınır:
//     U*_K momentumu = coef · (u_K + (S* − u_n,K) n̂).
// Sonuç (t1, t2) seçiminden bağımsızdır; kâhin açık tabanla yazılmıştır.
//
// ÖNKOŞUL: iki durum da fiziksel (kapı çağıranda).
#pragma once

#include <cmath>
#include <cstddef>

#include "axisym_view.hpp"  // HRMA_FORCE_INLINE
#include "e3_metrics.hpp"
#include "fpe.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::e3 {

struct WaveBounds3 {
    double un_l, un_r;
    double e_l, e_r;
    double s_l, s_r;
};

HRMA_FORCE_INLINE WaveBounds3 einfeldt_roe_bounds(const double (&l)[kVars],
                                                  const double (&r)[kVars], double n1, double n2,
                                                  double n3, double g) noexcept {
    const double gm1 = g - 1.0;
    const double un_l = l[1] * n1 + l[2] * n2 + l[3] * n3;
    const double un_r = r[1] * n1 + r[2] * n2 + r[3] * n3;
    const double a_l = std::sqrt(g * l[4] / l[0]);
    const double a_r = std::sqrt(g * r[4] / r[0]);
    const double e_l =
        l[4] / gm1 + 0.5 * l[0] * (l[1] * l[1] + l[2] * l[2] + l[3] * l[3]);
    const double e_r =
        r[4] / gm1 + 0.5 * r[0] * (r[1] * r[1] + r[2] * r[2] + r[3] * r[3]);
    const double h_l = (e_l + l[4]) / l[0];
    const double h_r = (e_r + r[4]) / r[0];
    const double sq_l = std::sqrt(l[0]);
    const double sq_r = std::sqrt(r[0]);
    const double inv = 1.0 / (sq_l + sq_r);
    const double un_roe = (sq_l * un_l + sq_r * un_r) * inv;
    const double u1 = (sq_l * l[1] + sq_r * r[1]) * inv;
    const double u2 = (sq_l * l[2] + sq_r * r[2]) * inv;
    const double u3 = (sq_l * l[3] + sq_r * r[3]) * inv;
    const double h_roe = (sq_l * h_l + sq_r * h_r) * inv;
    const double a_sq = gm1 * (h_roe - 0.5 * (u1 * u1 + u2 * u2 + u3 * u3));
    const double a_roe = std::sqrt(a_sq > 0.0 ? a_sq : 0.0);
    const double l1 = un_l - a_l;
    const double l2 = un_roe - a_roe;
    const double r1 = un_r + a_r;
    const double r2 = un_roe + a_roe;
    return {un_l, un_r, e_l, e_r, l1 < l2 ? l1 : l2, r1 > r2 ? r1 : r2};
}

// f: birim alan başına akı (ρ, ρu1, ρu2, ρu3, ρE).
HRMA_FORCE_INLINE void hllc_flux(const double (&l)[kVars], const double (&r)[kVars], double n1,
                                 double n2, double n3, double g, double (&f)[kVars]) noexcept {
    const WaveBounds3 b = einfeldt_roe_bounds(l, r, n1, n2, n3, g);
    const double dl = l[0] * (b.s_l - b.un_l);
    const double dr = r[0] * (b.s_r - b.un_r);
    const double s_star = (r[4] - l[4] + b.un_l * dl - b.un_r * dr) / (dl - dr);

    const bool left = (b.s_l >= 0.0) | (s_star >= 0.0);
    const double rho = left ? l[0] : r[0];
    const double u = left ? l[1] : r[1];
    const double v = left ? l[2] : r[2];
    const double w = left ? l[3] : r[3];
    const double p = left ? l[4] : r[4];
    const double un = left ? b.un_l : b.un_r;
    const double e = left ? b.e_l : b.e_r;
    const double s = left ? b.s_l : b.s_r;
    const bool star = left ? (b.s_l < 0.0) : (b.s_r >= 0.0);

    const double denom = s - s_star;
    // s == S* yalnız sıfır genişlikli yıldız bölgesinde (riemann.hpp notu).
    const double safe = std::fabs(denom) < 1e-300 ? 1.0 : denom;
    const double coef = rho * (s - un) / safe;
    const double jump = s_star - un;
    const double e_star = coef * (e / rho + jump * (s_star + p / (rho * (s - un))));

    const double mass = rho * un;
    const double f1 = mass * u + p * n1;
    const double f2 = mass * v + p * n2;
    const double f3 = mass * w + p * n3;
    const double f4 = (e + p) * un;
    f[0] = star ? mass + s * (coef - rho) : mass;
    f[1] = star ? f1 + s * (coef * (u + jump * n1) - rho * u) : f1;
    f[2] = star ? f2 + s * (coef * (v + jump * n2) - rho * v) : f2;
    f[3] = star ? f3 + s * (coef * (w + jump * n3) - rho * w) : f3;
    f[4] = star ? f4 + s * (e_star - e) : f4;
}

inline void hll_flux(const double (&l)[kVars], const double (&r)[kVars], double n1, double n2,
                     double n3, double g, double (&f)[kVars]) noexcept {
    const WaveBounds3 b = einfeldt_roe_bounds(l, r, n1, n2, n3, g);
    const double ul[kVars] = {l[0], l[0] * l[1], l[0] * l[2], l[0] * l[3], b.e_l};
    const double ur[kVars] = {r[0], r[0] * r[1], r[0] * r[2], r[0] * r[3], b.e_r};
    const double ml = l[0] * b.un_l;
    const double mr = r[0] * b.un_r;
    const double fl[kVars] = {ml, ml * l[1] + l[4] * n1, ml * l[2] + l[4] * n2,
                              ml * l[3] + l[4] * n3, (b.e_l + l[4]) * b.un_l};
    const double fr[kVars] = {mr, mr * r[1] + r[4] * n1, mr * r[2] + r[4] * n2,
                              mr * r[3] + r[4] * n3, (b.e_r + r[4]) * b.un_r};
    if (b.s_l >= 0.0 || b.s_r <= 0.0) {
        for (std::size_t v = 0; v < kVars; ++v) {
            f[v] = b.s_l >= 0.0 ? fl[v] : fr[v];
        }
        return;
    }
    const double den = b.s_r - b.s_l;
    for (std::size_t v = 0; v < kVars; ++v) {
        f[v] = (b.s_r * fl[v] - b.s_l * fr[v] + b.s_l * b.s_r * (ur[v] - ul[v])) / den;
    }
}

}  // namespace hrma::native::e3
