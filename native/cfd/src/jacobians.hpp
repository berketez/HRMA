// jacobians.hpp — örtük SOL TARAFIN 4×4 jakobiyenleri (taşınım, sınır, viskoz).
//
// Kâhin: hrma/cfd/relax_implicit.py (`convective_jacobian`, A± spektral bölme,
// `_primitive_transform`, `_thin_layer_matrix`). Durum U = [ρ, ρu_z, ρu_r, ρE],
// kalorik mükemmel gaz; n birim normal (z, r). Bloklar satır öncelikli 4×4.
//
// HÜKÜM-NÖTRLÜK: buradaki her şey yalnız sol taraftadır. Kararlı kök
// kalıntı = 0 ile tanımlıdır; jakobiyenin yaklaşıklığı köke GİDİŞ YOLUNU
// değiştirir, kökü değiştirmez (docs/mimari/cfd-viskoz-tasarimi.md §4.2).
//
// KAYNAKLAR (künyeler 22 Ara 2026'da Crossref ile doğrulandı; "metin
// okunmadı" denenlerin içeriğine erişilmedi, formül burada TÜRETİLDİ ve
// tests/cfd_native/test_ortuk_jakobiyen.py'de sonlu farkla sınandı):
//   * Spektral bölme A± = ½(A ± λI): Jameson & Yoon, AIAA J. 25(7), 1987,
//     929-935, DOI 10.2514/3.9724 (kâhinin künyesi; metin okunmadı).
//   * Roe ortalaması ve |A|: Roe, J. Comput. Phys. 43(2), 1981, 357-372, DOI
//     10.1016/0021-9991(81)90128-5; donmuş |Â| ile örtük jakobiyen: Batten,
//     Leschziner & Goldberg, J. Comput. Phys. 137(1), 1997, 38-78, DOI
//     10.1006/jcph.1997.5793 (metin okunmadı).
//   * |λ| yuvarlaması (entropi düzeltmesi biçimi): Harten, J. Comput. Phys.
//     49(3), 1983, 357-393, DOI 10.1016/0021-9991(83)90136-5 (metin okunmadı).
//   * İnce tabaka viskoz jakobiyen: kâhin docstring'i (Blazek 3. bs. §6.2.3;
//     kitaba erişilmedi — kaynak doğrulanmadı, sonlu farkla sınandı).
#pragma once

#include <cmath>
#include <cstddef>

#include "fpe.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::implicit {

constexpr int kNv = 4;       // korunum değişkeni sayısı (2B eksenel simetrik)
constexpr std::size_t kBs = 16;  // 4×4 blok

struct Prim {
    double rho, uz, ur, p;
};

// euler_core.cons_to_prim_axisym ile aynı işlem sırası.
inline Prim cons_to_prim(double u0, double u1, double u2, double u3, double g) noexcept {
    Prim w;
    w.rho = u0;
    w.uz = u1 / u0;
    w.ur = u2 / u0;
    w.p = (g - 1.0) * (u3 - 0.5 * u0 * (w.uz * w.uz + w.ur * w.ur));
    return w;
}

inline void prim_to_cons(const Prim& w, double g, double* u) noexcept {
    u[0] = w.rho;
    u[1] = w.rho * w.uz;
    u[2] = w.rho * w.ur;
    u[3] = w.p / (g - 1.0) + 0.5 * w.rho * (w.uz * w.uz + w.ur * w.ur);
}

inline double sound_speed(const Prim& w, double g) noexcept { return std::sqrt(g * w.p / w.rho); }

// A = ∂(F·n)/∂U — kâhin `convective_jacobian` ile aynı işlem sırası.
inline void convective_jacobian(const Prim& w, double nz, double nr, double g, double* A) noexcept {
    const double g1 = g - 1.0;
    const double vn = w.uz * nz + w.ur * nr;
    const double ke = 0.5 * (w.uz * w.uz + w.ur * w.ur);
    const double phi = g1 * ke;
    const double H = g / g1 * w.p / w.rho + ke;
    A[0] = 0.0;
    A[1] = nz;
    A[2] = nr;
    A[3] = 0.0;
    A[4] = phi * nz - w.uz * vn;
    A[5] = vn + (2.0 - g) * w.uz * nz;
    A[6] = w.uz * nr - g1 * w.ur * nz;
    A[7] = g1 * nz;
    A[8] = phi * nr - w.ur * vn;
    A[9] = w.ur * nz - g1 * w.uz * nr;
    A[10] = vn + (2.0 - g) * w.ur * nr;
    A[11] = g1 * nr;
    A[12] = (phi - H) * vn;
    A[13] = H * nz - g1 * w.uz * vn;
    A[14] = H * nr - g1 * w.ur * vn;
    A[15] = g * vn;
}

// Yüz için Roe ortalaması (ρ_roe = √(ρ_L ρ_R); hız ve H √ρ ağırlıklı), p
// buradan geri kurulur: a² = (γ−1)(H − ke) → p = ρ a²/γ.
inline Prim roe_average(const Prim& l, const Prim& r, double g) noexcept {
    const double sl = std::sqrt(l.rho);
    const double sr = std::sqrt(r.rho);
    const double inv = 1.0 / (sl + sr);
    const double g1 = g - 1.0;
    const double hl = g / g1 * l.p / l.rho + 0.5 * (l.uz * l.uz + l.ur * l.ur);
    const double hr = g / g1 * r.p / r.rho + 0.5 * (r.uz * r.uz + r.ur * r.ur);
    Prim w;
    w.rho = sl * sr;
    w.uz = (sl * l.uz + sr * r.uz) * inv;
    w.ur = (sl * l.ur + sr * r.ur) * inv;
    const double h = (sl * hl + sr * hr) * inv;
    const double a2 = g1 * (h - 0.5 * (w.uz * w.uz + w.ur * w.ur));
    w.p = w.rho * a2 / g;
    return w;
}

// f(A) = f0·I + (f₊−f0)·r₊⊗l₊ + (f₋−f0)·r₋⊗l₋ ; f± = f(vn ± a), f0 = f(vn).
//
// Türetim: akustik sol özvektörler l±·δU = (δp ± a·ρδv_n)/(2a²), δp satırı
// (γ−1)[ke, −u_z, −u_r, 1], ρδv_n satırı [−v_n, n_z, n_r, 0]; sağ özvektörler
// r± = [1, u ± a n, H ± a v_n]. l±·r± = 1, l±·r∓ = 0 (H − ke = a²/(γ−1)). Kalan
// iki boyutlu alt uzayın özdeğeri v_n'dir. Bekçi: f(λ) = λ → analitik A.
inline void jacobian_function(const Prim& w, double nz, double nr, double g, double f_minus,
                              double f_zero, double f_plus, double* out) noexcept {
    const double g1 = g - 1.0;
    const double a = sound_speed(w, g);
    const double vn = w.uz * nz + w.ur * nr;
    const double ke = 0.5 * (w.uz * w.uz + w.ur * w.ur);
    const double H = a * a / g1 + ke;
    const double dp[4] = {g1 * ke, -g1 * w.uz, -g1 * w.ur, g1};
    const double dq[4] = {-vn, nz, nr, 0.0};
    const double half = 0.5 / (a * a);
    const double rp[4] = {1.0, w.uz + a * nz, w.ur + a * nr, H + a * vn};
    const double rm[4] = {1.0, w.uz - a * nz, w.ur - a * nr, H - a * vn};
    const double cp = f_plus - f_zero;
    const double cm = f_minus - f_zero;
    for (int r = 0; r < 4; ++r) {
        for (int c = 0; c < 4; ++c) {
            const double lp = half * (dp[c] + a * dq[c]);
            const double lm = half * (dp[c] - a * dq[c]);
            out[r * 4 + c] = cp * rp[r] * lp + cm * rm[r] * lm + (r == c ? f_zero : 0.0);
        }
    }
}

// Yuvarlanmış |λ|: |λ| ≥ δ → |λ|, yoksa (λ² + δ²)/(2δ) (Harten 1983 biçimi).
inline double smooth_abs(double lam, double delta) noexcept {
    const double m = std::fabs(lam);
    const double safe = delta > 0.0 ? delta : 1.0;  // δ = 0'da bölme öne çekilse de 0'a değil
    return m >= delta ? m : (lam * lam + delta * delta) / (2.0 * safe);
}

// |Â| — `delta_rel`: δ = delta_rel·(|v_n| + a). 0 → tam |A|.
inline void abs_jacobian(const Prim& w, double nz, double nr, double g, double delta_rel,
                         double* out) noexcept {
    const double a = sound_speed(w, g);
    const double vn = w.uz * nz + w.ur * nr;
    const double d = delta_rel * (std::fabs(vn) + a);
    jacobian_function(w, nz, nr, g, smooth_abs(vn - a, d), smooth_abs(vn, d),
                      smooth_abs(vn + a, d), out);
}

enum class FluxSplit {
    kSpectral,        // kâhin: ½(A ± λI), λ = max(|v_n|+a)
    kCharacteristic,  // ½(A ± |Â_Roe|): HLLC'ye daha yakın, bağlaşım daha keskin
};

// Yüz akısının iki yan türevi, |S| ile çarpılı:
//   a_plus = ∂F/∂U_lo·|S|,  a_minus = ∂F/∂U_hi·|S|  (n: lo → hi).
inline void face_split(const Prim& lo, const Prim& hi, double nz, double nr, double area, double g,
                       FluxSplit split, double delta_rel, double* a_plus,
                       double* a_minus) noexcept {
    double al[16];
    double ah[16];
    convective_jacobian(lo, nz, nr, g, al);
    convective_jacobian(hi, nz, nr, g, ah);
    if (split == FluxSplit::kSpectral) {
        const double sl = std::fabs(lo.uz * nz + lo.ur * nr) + sound_speed(lo, g);
        const double sh = std::fabs(hi.uz * nz + hi.ur * nr) + sound_speed(hi, g);
        const double lam = sl > sh ? sl : sh;
        for (int e = 0; e < 16; ++e) {
            const double id = (e % 5 == 0) ? lam : 0.0;
            a_plus[e] = 0.5 * (al[e] + id) * area;
            a_minus[e] = 0.5 * (ah[e] - id) * area;
        }
        return;
    }
    double ab[16];
    abs_jacobian(roe_average(lo, hi, g), nz, nr, g, delta_rel, ab);
    for (int e = 0; e < 16; ++e) {
        a_plus[e] = 0.5 * (al[e] + ab[e]) * area;
        a_minus[e] = 0.5 * (ah[e] - ab[e]) * area;
    }
}

// Kayma duvarı: p* = p·τ^m, τ = 1 + (γ−1)/2·M_n, m = 2γ/(γ−1) (kâhin
// euler_core.wall_star_pressure_trrs; Toro 3. bs. §4.3.2). grad = ∂p*/∂U.
// τ ≤ 0 (vakum) → p* = 0 ve türev 0 (kalıntının kendi dalı).
inline void wall_pressure_gradient(const Prim& w, double nz, double nr, double g, double* p_star,
                                   double* grad) noexcept {
    const double g1 = g - 1.0;
    const double a = sound_speed(w, g);
    const double un = w.uz * nz + w.ur * nr;
    const double mn = un / a;
    const double tau = 1.0 + 0.5 * g1 * mn;
    if (tau <= 0.0) {
        *p_star = 0.0;
        grad[0] = grad[1] = grad[2] = grad[3] = 0.0;
        return;
    }
    const double m = 2.0 * g / g1;
    const double tm = std::pow(tau, m);
    *p_star = w.p * tm;
    const double ke = 0.5 * (w.uz * w.uz + w.ur * w.ur);
    const double dp[4] = {g1 * ke, -g1 * w.uz, -g1 * w.ur, g1};
    const double dun[4] = {-un / w.rho, nz / w.rho, nr / w.rho, 0.0};
    const double k = w.p * m * tm / tau * 0.5 * g1;
    for (int c = 0; c < 4; ++c) {
        // δM_n = δu_n/a − M_n·½(δp/p − δρ/ρ)
        const double dmn =
            dun[c] / a - 0.5 * mn * (dp[c] / w.p - (c == 0 ? 1.0 / w.rho : 0.0));
        grad[c] = tm * dp[c] + k * dmn;
    }
}

// Ses altı rezervuar girişi: hayalet durum ve ∂U_hayalet/∂U_iç (rank-1).
// Kâhin euler_core.inlet_state_from_stagnation: J⁻ = u_z − 2a/(γ−1) içeriden,
// h0 ve entropi rezervuardan. Kırpma etkinse türev 0 (kâhinin kendi dalı).
inline void inlet_ghost(const Prim& w, double g, double R, double P0, double T0, Prim* ghost,
                        double* G) noexcept {
    const double g1 = g - 1.0;
    const double k = 2.0 / g1;
    const double a0 = std::sqrt(g * R * T0);
    const double a = sound_speed(w, g);
    const double j_raw = w.uz - k * a;
    const double j_min = -k * a0;
    const double j_max = a0 * std::sqrt(k);
    const bool clipped = j_raw < j_min || j_raw > j_max;
    const double j = j_raw < j_min ? j_min : (j_raw > j_max ? j_max : j_raw);
    const double root = std::sqrt((g + 1.0) / g1 * a0 * a0 - 0.5 * g1 * j * j);
    const double ab = g1 / (g + 1.0) * (-j + root);
    const double ub = j + k * ab;
    const double T = ab * ab / (g * R);
    const double p = P0 * std::pow(T / T0, g / g1);
    const double rho = p / (R * T);
    ghost->rho = rho;
    ghost->uz = ub;
    ghost->ur = 0.0;
    ghost->p = p;
    if (G == nullptr) {
        return;
    }
    if (clipped) {
        for (int e = 0; e < 16; ++e) {
            G[e] = 0.0;
        }
        return;
    }
    const double dab = g1 / (g + 1.0) * (-1.0 - 0.5 * g1 * j / root);
    const double dub = 1.0 + k * dab;
    const double drho = rho * k * dab / ab;
    const double dpb = p * g * k * dab / ab;
    const double dU[4] = {drho, drho * ub + rho * dub, 0.0,
                          dpb / g1 + 0.5 * ub * ub * drho + rho * ub * dub};
    const double ke = 0.5 * (w.uz * w.uz + w.ur * w.ur);
    const double dp[4] = {g1 * ke, -g1 * w.uz, -g1 * w.ur, g1};
    for (int c = 0; c < 4; ++c) {
        const double duz = c == 0 ? -w.uz / w.rho : (c == 1 ? 1.0 / w.rho : 0.0);
        const double da = 0.5 * a * (dp[c] / w.p - (c == 0 ? 1.0 / w.rho : 0.0));
        const double dj = duz - k * da;
        for (int r = 0; r < 4; ++r) {
            G[r * 4 + c] = dU[r] * dj;
        }
    }
}

// ∂(u_z, u_r, T)/∂U, 3×4 (kâhin `_primitive_transform`).
inline void primitive_transform(const Prim& w, double g, double R, double* P) noexcept {
    const double g1 = g - 1.0;
    const double ir = 1.0 / w.rho;
    const double irr = ir / R;
    const double T = w.p * irr;
    const double ke = 0.5 * (w.uz * w.uz + w.ur * w.ur);
    for (int e = 0; e < 12; ++e) {
        P[e] = 0.0;
    }
    P[0] = -w.uz * ir;
    P[1] = ir;
    P[4] = -w.ur * ir;
    P[6] = ir;
    P[8] = (g1 * ke / R - T) * ir;
    P[9] = -g1 * w.uz * irr;
    P[10] = -g1 * w.ur * irr;
    P[11] = g1 * irr;
}

// (|S|/d)·G·P: ince tabaka viskoz akının tek yan türevi (kâhin
// `_thin_layer_matrix`; 1/3 = 1 − 2/3, Stokes hipotezi). uz_f, ur_f yüz hızı.
inline void thin_layer_block(double nz, double nr, double mu, double k, double uz_f, double ur_f,
                             double s_over_d, const double* P, double* B) noexcept {
    constexpr double c = 1.0 / 3.0;
    const double gzz = mu * (1.0 + c * nz * nz);
    const double gzr = mu * (c * nz * nr);
    const double grr = mu * (1.0 + c * nr * nr);
    const double G[12] = {0.0, 0.0, 0.0, gzz, gzr, 0.0, gzr, grr, 0.0,
                          uz_f * gzz + ur_f * gzr, uz_f * gzr + ur_f * grr, k};
    for (int r = 0; r < 4; ++r) {
        for (int q = 0; q < 4; ++q) {
            double s = 0.0;
            for (int m = 0; m < 3; ++m) {
                s += G[r * 3 + m] * P[m * 4 + q];
            }
            B[r * 4 + q] = s_over_d * s;
        }
    }
}

}  // namespace hrma::native::implicit
