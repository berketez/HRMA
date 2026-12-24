// plic.hpp — parçalı doğrusal arayüz (PLIC) geometrisi, birim küpte.
//
// Sıvı bölgesi n·x <= alpha, x ∈ [0,1]^3 (n sıvıdan gaza bakar).
// Bağıntılar: Scardovelli & Zaleski, "Analytical relations connecting linear
// interfaces and volume fractions in rectangular grids", J. Comput. Phys.
// 164 (2000) 228–237. Katsayı yok, yalnız geometri; ters işlev ⟷ düz işlev ve
// Monte Carlo karşılaştırması tests/liquid_native/test_plic.py'dedir.
// Normal: Aulisa, Manservisi, Scardovelli & Zaleski, J. Comput. Phys. 225
// (2007) 2301–2319 (karma Youngs–merkezî, MYC).
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <utility>

#include "fpe.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::liquid {

using Vec3 = std::array<double, 3>;

// Birim küpte n·x <= alpha hacmi.
inline double plane_volume(const Vec3& n, double alpha) noexcept {
    const double sum = std::fabs(n[0]) + std::fabs(n[1]) + std::fabs(n[2]);
    double al = alpha;
    for (int d = 0; d < 3; ++d) al += std::max(0.0, -n[d]);
    if (al <= 0.0) return 0.0;
    if (al >= sum) return 1.0;
    if (sum < 1.0e-12) return 0.0;
    double m[3] = {std::fabs(n[0]) / sum, std::fabs(n[1]) / sum,
                   std::fabs(n[2]) / sum};
    if (m[0] > m[1]) std::swap(m[0], m[1]);
    if (m[1] > m[2]) std::swap(m[1], m[2]);
    if (m[0] > m[1]) std::swap(m[0], m[1]);
    al = std::clamp(al / sum, 0.0, 1.0);
    const double a = std::min(al, 1.0 - al);
    const double m1 = m[0], m2 = m[1], m3 = m[2];
    const double m12 = m1 + m2;
    const double mm = std::min(m12, m3);
    const double pr = std::max(6.0 * m1 * m2 * m3, 1.0e-50);
    double v = 0.0;
    if (a < m1) {
        v = a * a * a / pr;
    } else if (a < m2) {
        v = 0.5 * a * (a - m1) / (m2 * m3) + m1 * m1 / (6.0 * m2 * m3);
    } else if (a < mm) {
        v = (a * a * (3.0 * m12 - a) + m1 * m1 * (m1 - 3.0 * a) +
             m2 * m2 * (m2 - 3.0 * a)) / pr;
    } else if (m12 <= m3) {
        v = (a - 0.5 * m12) / m3;
    } else {
        v = (a * a * (3.0 - 2.0 * a) + m1 * m1 * (m1 - 3.0 * a) +
             m2 * m2 * (m2 - 3.0 * a) + m3 * m3 * (m3 - 3.0 * a)) / pr;
    }
    v = std::clamp(v, 0.0, 0.5);
    return al <= 0.5 ? v : 1.0 - v;
}

// plane_volume'un tersi: verilen hacim kesri c için alpha.
inline double plane_alpha(const Vec3& n, double c) noexcept {
    const double sum = std::fabs(n[0]) + std::fabs(n[1]) + std::fabs(n[2]);
    if (sum < 1.0e-12) return c > 0.5 ? 1.0 : -1.0;
    double m[3] = {std::fabs(n[0]) / sum, std::fabs(n[1]) / sum,
                   std::fabs(n[2]) / sum};
    if (m[0] > m[1]) std::swap(m[0], m[1]);
    if (m[1] > m[2]) std::swap(m[1], m[2]);
    if (m[0] > m[1]) std::swap(m[0], m[1]);
    const double m1 = m[0], m2 = m[1], m3 = m[2];
    const double m12 = m1 + m2;
    const double pr = std::max(6.0 * m1 * m2 * m3, 1.0e-50);
    const double v1 = m1 * m1 / std::max(6.0 * m2 * m3, 1.0e-50);
    const double v2 = v1 + 0.5 * (m2 - m1) / m3;
    double mm = m12;
    double v3 = 0.5 * m12 / m3;
    if (m3 < m12) {
        mm = m3;
        v3 = (m3 * m3 * (3.0 * m12 - m3) + m1 * m1 * (m1 - 3.0 * m3) +
              m2 * m2 * (m2 - 3.0 * m3)) / pr;
    }
    const double cc = std::clamp(c, 0.0, 1.0);
    const double ch = std::min(cc, 1.0 - cc);
    double a = 0.0;
    if (ch < v1) {
        a = std::cbrt(pr * ch);
    } else if (ch < v2) {
        a = 0.5 * (m1 + std::sqrt(m1 * m1 + 8.0 * m2 * m3 * (ch - v1)));
    } else if (ch < v3) {
        const double p12 = std::sqrt(2.0 * m1 * m2);
        const double q = 3.0 * (m12 - 2.0 * m3 * ch) / (4.0 * p12);
        const double cs = std::cos(std::acos(std::clamp(q, -1.0, 1.0)) / 3.0);
        a = p12 * (std::sqrt(3.0 * std::max(0.0, 1.0 - cs * cs)) - cs) + m12;
    } else if (m12 <= m3) {
        a = m3 * ch + 0.5 * mm;
    } else {
        const double p = std::max(m1 * (m2 + m3) + m2 * m3 - 0.25, 1.0e-300);
        const double p12 = std::sqrt(p);
        const double q = 1.5 * m1 * m2 * m3 * (0.5 - ch) / (p * p12);
        const double cs = std::cos(std::acos(std::clamp(q, -1.0, 1.0)) / 3.0);
        a = p12 * (std::sqrt(3.0 * std::max(0.0, 1.0 - cs * cs)) - cs) + 0.5;
    }
    if (cc > 0.5) a = 1.0 - a;
    double alpha = a * sum;
    for (int d = 0; d < 3; ++d) alpha += std::min(0.0, n[d]);
    return alpha;
}

// d yönünde + yüzeye (side = +1) ya da − yüzeye (side = −1) bitişik, s
// kalınlığındaki dilimdeki sıvı hacmi (hücre hacminin kesri).
inline double slab_volume(const Vec3& n, double alpha, int d, int side,
                          double s) noexcept {
    if (s <= 0.0) return 0.0;
    Vec3 q = n;
    double al = alpha;
    q[d] = n[d] * s;
    if (side > 0) al -= n[d] * (1.0 - s);
    // Dilimde normal sıfıra düşerse (tüm n o yöndeyse ve s küçükse) hacim
    // yalnız al işaretine bağlıdır.
    const double sum = std::fabs(q[0]) + std::fabs(q[1]) + std::fabs(q[2]);
    if (sum < 1.0e-12) return al > 0.0 ? s : 0.0;
    return s * plane_volume(q, al);
}

// Karma Youngs–merkezî (MYC) normal. c: 3x3x3 (z,y,x) hacim kesri; dim = 2
// iken yalnız k = 1 katmanı kullanılır. Dönüş |n|_1 = 1, sıvıdan gaza.
inline Vec3 myc_normal(const double c[3][3][3], int dim) noexcept {
    auto at = [&](int d, int a, int e1, int o1, int e2, int o2) {
        int ix[3] = {1, 1, 1};
        ix[d] += a;
        ix[e1] += o1;
        ix[e2] += o2;
        return c[ix[2]][ix[1]][ix[0]];
    };
    const int other[3][2] = {{1, 2}, {0, 2}, {0, 1}};
    // Merkezî sütunlar: her yön için bir aday; |n_d| en büyük olan seçilir.
    Vec3 best{0.0, 0.0, 0.0};
    double best_comp = -1.0;
    int best_dir = 0;
    for (int d = 0; d < dim; ++d) {
        Vec3 m{0.0, 0.0, 0.0};
        double lo = 0.0, hi = 0.0;
        const int e1 = other[d][0];
        const int e2 = other[d][1];
        for (int o1 = -1; o1 <= 1; ++o1) {
            for (int o2 = -1; o2 <= 1; ++o2) {
                if (dim == 2 && o2 != 0) continue;
                lo += at(d, -1, e1, o1, e2, o2);
                hi += at(d, +1, e1, o1, e2, o2);
            }
        }
        m[d] = lo >= hi ? 1.0 : -1.0;
        for (int q = 0; q < 2; ++q) {
            const int e = other[d][q];
            if (e >= dim) continue;
            const int f = other[d][1 - q];
            double hm = 0.0, hp = 0.0;
            for (int a = -1; a <= 1; ++a) {
                hm += at(d, a, e, -1, f, 0);
                hp += at(d, a, e, +1, f, 0);
            }
            m[e] = 0.5 * (hm - hp);
        }
        const double s = std::fabs(m[0]) + std::fabs(m[1]) + std::fabs(m[2]);
        for (double& v : m) v /= s;
        if (std::fabs(m[d]) > best_comp) {
            best_comp = std::fabs(m[d]);
            best = m;
            best_dir = d;
        }
    }
    // Youngs: ağırlıklı 3x3(x3) fark.
    Vec3 y{0.0, 0.0, 0.0};
    for (int d = 0; d < dim; ++d) {
        const int e1 = other[d][0];
        const int e2 = other[d][1];
        for (int o1 = -1; o1 <= 1; ++o1) {
            for (int o2 = -1; o2 <= 1; ++o2) {
                if (dim == 2 && o2 != 0) continue;
                const double w = (o1 == 0 ? 2.0 : 1.0) * (o2 == 0 ? 2.0 : 1.0);
                y[d] += w * (at(d, -1, e1, o1, e2, o2) -
                             at(d, +1, e1, o1, e2, o2));
            }
        }
    }
    const double ys = std::fabs(y[0]) + std::fabs(y[1]) + std::fabs(y[2]);
    if (ys < 1.0e-14) return best;
    for (double& v : y) v /= ys;
    const double ymax =
        std::max({std::fabs(y[0]), std::fabs(y[1]), std::fabs(y[2])});
    return std::fabs(best[best_dir]) < ymax ? best : y;
}

}  // namespace hrma::native::liquid
