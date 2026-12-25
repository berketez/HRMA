// sa_neg.hpp — Spalart–Allmaras (SA-noft2 + negatif ν̃ dalı) türbülans
// çekirdeği: kaynak, taşınım, difüzyon, türevler (V31 VİSKOZ kulvarı).
// Kâhin: hrma/cfd/sa_neg.py (main).
//
// BİRİNCİL KAYNAK (metin 22 Ara 2026'da okundu; denklem numaraları onundur):
//   Allmaras, S. R., Johnson, F. T., Spalart, P. R., "Modifications and
//   Clarifications for the Implementation of the Spalart-Allmaras Turbulence
//   Model", ICCFD7-1902, Big Island, Hawaii, 9-13 Temmuz 2012.
//   https://www.iccfd.org/iccfd7/assets/pdf/papers/ICCFD7-1902_paper.pdf
//
// ÇÖZÜLEN DENKLEM (Denk. 9, korunumlu sıkıştırılabilir biçim; f_t2 ≡ 0,
// tetikleme terimi yok):
//   ∂(ρν̃)/∂t + ∇·(ρuν̃) = ρ(P − D) + (1/σ)∇·(ρ(ν + ν̃f_n)∇ν̃)
//                          + (c_b2/σ)ρ|∇ν̃|² − (1/σ)(ν + ν̃f_n)∇ρ·∇ν̃
// Denk. 9 kaynakta pozitif dal için yazılıdır (f_n = 1); negatif dalda f_n'li
// biçim ρ·(Denk. 14) + ν̃·(kütle) cebirinin aynısıdır (kâhinle aynı seçim).
//
//   ν̃ ≥ 0: P = c_b1 S̃ ν̃            D = c_w1 f_w (ν̃/d)²     (Denk. 3, 5, 12)
//   ν̃ < 0: P = c_b1(1 − c_t3)Ω ν̃   D = −c_w1 (ν̃/d)²        (Denk. 22)
//
// f_t2 KALDIRILDIĞI için ν̃ = 0'da kaynağın TÜREVİ sıçrar (büyüklük
// c_b1·c_t3·Ω); kaynağın kendisi süreklidir. Makale s. 6-7 bunu açıkça yazar
// ("either C¹ continuity must be given up or P_n < 0 must be allowed").
// ν̃ < 0 BOZUK DURUM DEĞİLDİR: modelin kendi dalıdır, KIRPILMAZ.
//
// KÂHİNDEN BİLİNÇLİ AYRILMALAR (hepsi fail-closed yönünde; sağlam girdide
// sonuç aynıdır):
//   * fiziksel olmayan ortalama akış → Status/NonphysicalState (kâhin: NaN);
//   * Ω < 0 reddedilir (kâhin sessizce kabul eder; Ω bir büyüklüktür);
//   * yüzde μ ≤ 0 ya da Γ ≤ 0 → Status (kâhin sessizce sürer). μ yüz değeri
//     bir yanlı uzatmayla kurulur, dik gradyanda eksiye düşebilir; o zaman
//     χ = ρν̃/μ işaret değiştirir ve pozitif ν̃'ye negatif dalın f_n'i
//     uygulanırdı.
//
// KAYNAK ÖRTÜKLÜĞÜ: derivative = ∂(P − D)/∂(ρν̃) tam analitik türevdir;
// nokta-örtük köşegen yalnız sönümleyici kısmını taşır: maks(−derivative, 0).
#pragma once

#include <algorithm>
#include <cmath>
#include <limits>
#include <memory>
#include <string>
#include <utility>
#include <vector>

#include "fpe.hpp"
#include "gradients.hpp"
#include "line_implicit.hpp"
#include "transport.hpp"
#include "viscous_flux.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::viscous {

// --- model sabitleri: ICCFD7-1902 §2.1 (s. 2, Denk. 6'nın altı), aksi yazılı ---
namespace sa {
constexpr double cb1 = 0.1355;
constexpr double sigma = 2.0 / 3.0;
constexpr double cb2 = 0.622;
constexpr double kappa = 0.41;
constexpr double cw2 = 0.3;
constexpr double cw3 = 2.0;
constexpr double cv1 = 7.1;
constexpr double ct3 = 1.2;    // yalnız negatif dalın üretiminde (Denk. 22)
constexpr double r_lim = 10.0;
constexpr double cv2 = 0.7;    // Denk. 12'nin altı (s. 4)
constexpr double cv3 = 0.9;    // Denk. 12'nin altı (s. 4)
constexpr double cn1 = 16.0;   // Denk. 21'in altı (s. 6)
constexpr double chi_free_lo = 3.0;  // serbest akım ν̃/ν = 3-5 (Denk. 8)
constexpr double chi_free_hi = 5.0;
// TÜRETİLMİŞ: c_w1 = c_b1/κ² + (1 + c_b2)/σ (aynı sabit listesi). Sayı olarak
// yazılmaz (dergi ekindeki κ dizgi hatası taşınamasın diye).
constexpr double kappa2 = kappa * kappa;
constexpr double cw1 = cb1 / kappa2 + (1.0 + cb2) / sigma;
constexpr double cv1_3 = cv1 * cv1 * cv1;
constexpr double cw3_6 = cw3 * cw3 * cw3 * cw3 * cw3 * cw3;
}  // namespace sa

enum class SaScheme { upwind1, muscl2 };

// --- kapanış işlevleri (saf cebir) -------------------------------------------

/// f_v1 (Denk. 1), χ ≥ 0.
inline double sa_fv1(double x) noexcept {
    const double x3 = x * x * x;
    return x3 / (x3 + sa::cv1_3);
}
/// f_v2 (Denk. 4), χ ≥ 0 (payda ≥ 1).
inline double sa_fv2(double x) noexcept { return 1.0 - x / (1.0 + x * sa_fv1(x)); }

/// f_n (Denk. 21) yalnız χ < 0'da; χ ≥ 0'da 1. Kutup (χ³ = c_n1) o dalda
/// değerlendirilmez.
inline double sa_fn(double x) noexcept {
    if (!(x < 0.0)) {
        return 1.0;
    }
    const double x3 = x * x * x;
    return (sa::cn1 + x3) / (sa::cn1 - x3);
}

/// μ_t = ρν̃ f_v1 (Denk. 1); ν̃ ≤ 0'da tam sıfır (s. 6: "When ν̃ is negative,
/// the eddy viscosity is set to zero").
inline double sa_eddy_viscosity(double rho, double nt, double mu) noexcept {
    const double x = rho * nt / mu;
    return x > 0.0 ? rho * nt * sa_fv1(x) : 0.0;
}

/// Γ = ρ(ν + ν̃f_n) = μ + ρν̃f_n(χ). Denk. 20: her χ için pozitif.
inline double sa_diffusion_coefficient(double rho, double nt, double mu) noexcept {
    return mu + rho * nt * sa_fn(rho * nt / mu);
}

/// Değer + ν̃ türevi.
struct Dual {
    double v, d;
};

/// S̃ (Denk. 11-12) ve dS̃/dν̃; ν̃ ≥ 0.
inline Dual sa_modified_vorticity(double omega, double nt, double d, double nu) noexcept {
    const double x = nt / nu;
    const double kd2 = sa::kappa2 * (d * d);
    const double x3 = x * x * x;
    const double den3 = x3 + sa::cv1_3;
    const double fv1 = x3 / den3;
    const double q = 1.0 + x * fv1;
    const double fv2 = 1.0 - x / q;
    const double s_bar = nt * fv2 / kd2;
    // f_v1' = 3χ²c_v1³/(χ³+c_v1³)²,  f_v2' = −(1 − χ²f_v1')/(1 + χf_v1)²
    const double fv1p = 3.0 * (x * x) * sa::cv1_3 / (den3 * den3);
    const double fv2p = -(1.0 - x * x * fv1p) / (q * q);
    const double ds_bar = (fv2 + x * fv2p) / kd2;
    // Dallanma yok: `if` içindeki bölmeyi fast yapısı dalın önüne çekiyor, Ω = 0
    // hücresinde sahte FE_DIVBYZERO kalkıyordu (ölçüldü: 3B SA, 60×24×24). Koruma
    // `seç(koşul, x, 1)` ile de YAZILMAZ: derleyici y/seç(koşul, x, 1)'i
    // seç(koşul, y/x, y) yapıp bölmeyi yine öne çeker (ölçüldü: FE_INVALID).
    // Paydaya 0 ya da 1 eklenir: low iken payda (c_v3 − c_v2)Ω'nın üstünde, bit-aynı.
    const bool low = s_bar < -sa::cv2 * omega;
    const double den = std::fabs((sa::cv3 - 2.0 * sa::cv2) * omega - s_bar) + (low ? 0.0 : 1.0);
    const double num = sa::cv2 * sa::cv2 * omega + sa::cv3 * s_bar;
    const double slope = omega * (sa::cv3 * den + num) / (den * den);
    return Dual{low ? omega + omega * num / den : omega + s_bar, low ? slope * ds_bar : ds_bar};
}

/// r = min(ν̃/(S̃κ²d²), r_lim) (Denk. 5) ve dr/dν̃; kelepçede türev sıfır.
/// S̃ = 0 (Ω = 0 iken mümkün) → r = r_lim.
inline Dual sa_r(double nt, const Dual& s, double d) noexcept {
    const double den = s.v * sa::kappa2 * (d * d);
    // Bölmeden önce kabaca ele: taşma üretmeden kelepçe koluna gidilir. Kelepçede
    // paydaya 1 eklenir (S̃ ≥ 0, payda ≥ 1); nedeni yukarıdaki işlevdedir.
    const bool rough = !(den > 0.0) || nt >= 2.0 * sa::r_lim * den;
    const double raw = nt / (den + (rough ? 1.0 : 0.0));
    const bool clamped = rough || !(raw < sa::r_lim);
    const double slope = (s.v - nt * s.d) / (s.v * den + (clamped ? 1.0 : 0.0));
    return clamped ? Dual{sa::r_lim, 0.0} : Dual{raw, slope};
}

/// f_w (Denk. 5) ve df_w/dr.
inline Dual sa_fw(double r) noexcept {
    const double r2 = r * r;
    const double r5 = r2 * r2 * r;
    const double g = r + sa::cw2 * (r5 * r - r);
    const double g2 = g * g;
    const double den = g2 * g2 * g2 + sa::cw3_6;
    const double h = std::pow((1.0 + sa::cw3_6) / den, 1.0 / 6.0);
    const double dg = 1.0 + sa::cw2 * (6.0 * r5 - 1.0);
    return Dual{g * h, h * sa::cw3_6 / den * dg};
}

struct SaSource {
    double production, destruction;  // ρP, ρD [kg/(m·s²)]
    double derivative;               // ∂(P − D)/∂(ρν̃) [1/s], kırpılmamış
};

/// Hücre kaynağı ve tam analitik türevi. Önkoşul: ρ, μ, d > 0; Ω ≥ 0.
inline SaSource sa_source(double rho, double nt, double mu, double omega,
                          double d) noexcept {
    const double inv_d2 = 1.0 / (d * d);
    // İki dal da hesaplanır, sonra seçilir (yukarıdaki dallanmasızlık notu). Pozitif
    // dalın ν̃'sü 0'da kesilir: negatif ν̃ ile r → −∞ olabilir, ∞·0 sahte FE_INVALID verir.
    const bool negative = nt < 0.0;
    const double v = negative ? 0.0 : nt;
    const Dual s = sa_modified_vorticity(omega, v, d, mu / rho);
    const Dual r = sa_r(v, s, d);
    const Dual f = sa_fw(r.v);
    const double p = rho * sa::cb1 * s.v * v;
    const double q = rho * sa::cw1 * f.v * (v * v) * inv_d2;
    const double dp = sa::cb1 * (s.v + v * s.d);
    const double dq = sa::cw1 * (2.0 * f.v * v + v * v * f.d * r.d) * inv_d2;
    const double pn = rho * sa::cb1 * (1.0 - sa::ct3) * omega * nt;
    const double qn = -rho * sa::cw1 * (nt * nt) * inv_d2;
    const double dn = sa::cb1 * (1.0 - sa::ct3) * omega + 2.0 * sa::cw1 * nt * inv_d2;
    return SaSource{negative ? pn : p, negative ? qn : q, negative ? dn : dp - dq};
}

/// Δ(ρν̃) = Δt·R/(1 + Δt·J⁻), J⁻ = maks(−∂(P−D)/∂(ρν̃), 0).
inline double sa_point_implicit_delta(double dt, double residual, double diag) noexcept {
    return dt * residual / (1.0 + dt * diag);
}

/// Serbest akım/giriş ν̃'si; yayımlanan bant (Denk. 8) dışı oran reddedilir.
inline double sa_freestream_nu_tilde(double nu, double ratio) {
    if (!finite_bits(nu) || !(nu > 0.0)) {
        throw InvalidInput("nu pozitif ve sonlu olmalı; gelen " + std::to_string(nu));
    }
    if (!finite_bits(ratio) || ratio < sa::chi_free_lo || ratio > sa::chi_free_hi) {
        throw InvalidInput("ν̃/ν oranı yayımlanan [3, 5] bandının dışında "
                           "(ICCFD7-1902 Denk. 8): " + std::to_string(ratio));
    }
    return ratio * nu;
}

// --- taşınım -------------------------------------------------------------------

/// minmod: işaretler aynıysa mutlakça küçüğü, değilse 0.
inline double sa_minmod(double a, double b) noexcept {
    const double sa_ = a > 0.0 ? 1.0 : (a < 0.0 ? -1.0 : 0.0);
    const double sb_ = b > 0.0 ? 1.0 : (b < 0.0 ? -1.0 : 0.0);
    const double x = std::fabs(a), y = std::fabs(b);
    return 0.5 * (sa_ + sb_) * (x < y ? x : y);
}

/// −Σ_dışa ṁν̃ (hacim integrali; hacme sa_residual böler). Sınır yüzünde
/// dışarıdaki durum: verilmişse yüz değeri, verilmemişse komşu hücre.
/// muscl2: sınıra komşu hücrede eğim sıfırdır (tek yanlı ikinci komşu yok);
/// o yönde 3'ten az hücre varsa birinci mertebedir.
inline void sa_convective(const Geometry& g, ConstField nt, ConstField mfi, ConstField mfj,
                          const FaceBoundary& bc, SaScheme scheme, RowScratches& scratch,
                          Field out) noexcept {
    const Index ni = g.ni(), nj = g.nj();
    const bool hi_i = scheme == SaScheme::muscl2 && ni >= 3;
    const bool hi_j = scheme == SaScheme::muscl2 && nj >= 3;
    const auto slope_i = [&](Index i, Index j) {
        if (!hi_i || i == 0 || i == ni - 1) {
            return 0.0;
        }
        const Index c = i * nj + j;
        return sa_minmod(nt[c] - nt[c - nj], nt[c + nj] - nt[c]);
    };
    const auto slope_j = [&](Index i, Index j) {
        if (!hi_j || j == 0 || j == nj - 1) {
            return 0.0;
        }
        const Index c = i * nj + j;
        return sa_minmod(nt[c] - nt[c - 1], nt[c + 1] - nt[c]);
    };
    const auto flux_i = [&](Index k, Field f) {
        for (Index j = 0; j < nj; ++j) {
            const double m = mfi[k * nj + j];
            double v;
            if (m >= 0.0) {  // yukarı akış: alt hücre
                v = k == 0 ? (bc.i_lo.size() != 0 ? bc.i_lo[j] : nt[j])
                           : nt[(k - 1) * nj + j] + 0.5 * slope_i(k - 1, j);
            } else {
                v = k == ni ? (bc.i_hi.size() != 0 ? bc.i_hi[j] : nt[(ni - 1) * nj + j])
                            : nt[k * nj + j] - 0.5 * slope_i(k, j);
            }
            f[j] = m * v;
        }
    };
    const auto flux_j = [&](Index i, Field f) {
        for (Index j = 0; j <= nj; ++j) {
            const double m = mfj[i * (nj + 1) + j];
            const Index c = i * nj + j;
            double v;
            if (m >= 0.0) {
                v = j == 0 ? (bc.j_lo.size() != 0 ? bc.j_lo[i] : nt[c])
                           : nt[c - 1] + 0.5 * slope_j(i, j - 1);
            } else {
                v = j == nj ? (bc.j_hi.size() != 0 ? bc.j_hi[i] : nt[c - 1])
                            : nt[c] - 0.5 * slope_j(i, j);
            }
            f[j] = m * v;
        }
    };
    par::rows(ni, 15.0 * static_cast<double>(nj), [&](const par::Range& part) {
        RowScratch& rows = scratch.local();
        Field lo = view(rows.a), hi = view(rows.b), row_j = view(rows.c);
        flux_i(part.lo, lo);
        for (Index i = part.lo; i < part.hi; ++i) {
            flux_i(i + 1, hi);
            flux_j(i, row_j);
            for (Index j = 0; j < nj; ++j) {
                out[i * nj + j] = -((hi[j] - lo[j]) + (row_j[j + 1] - row_j[j]));
            }
            std::swap(lo, hi);
        }
    }, kMinRowsPerPart);
}

// --- difüzyon --------------------------------------------------------------------

struct SaWorkspace {
    explicit SaWorkspace(const Geometry& g)
        : grad(g), nt_z(g.cells()), nt_r(g.cells()), rho_z(g.cells()), rho_r(g.cells()),
          mu_z(g.cells()), mu_r(g.cells()), uz(g.cells()), ur(g.cells()), T(g.cells()),
          mu(g.cells()), conv(g.cells()), diff(g.cells()), dist(g.cells()),
          wall_nt(g.ni(), 0.0), zeros(g.ni(), 0.0), axis_nt(g.ni(), 0.0), mfi((g.ni() + 1) * g.nj()),
          mfj(g.ni() * (g.nj() + 1)), rows(g.nj()) {}
    GradientWorkspace grad;
    std::vector<double> nt_z, nt_r, rho_z, rho_r, mu_z, mu_r;
    std::vector<double> uz, ur, T, mu, conv, diff, dist;
    std::vector<double> wall_nt, zeros, axis_nt, mfi, mfj;
    RowScratches rows;
};

/// Yüz satırında Γ·∇ν̃·S/σ. Beklenen yerleşim: f.uz = ν̃, f.ur = ρ, f.T = μ,
/// f.uz_z/uz_r = ∇ν̃. Γ ≤ 0 ya da μ ≤ 0 → durum (Denk. 20 pozitiflik ister).
inline Status sa_diffusive_row(FaceRow& f, ConstField sz, ConstField sr, Index jb, Index n,
                               Index row) noexcept {
    for (Index j = jb; j < n; ++j) {
        if (!(f.T[j] > 0.0)) {
            return Status{Status::Code::bad_face, "yüz viskozitesi pozitif değil", row, j,
                          f.T[j]};
        }
        const double gam = sa_diffusion_coefficient(f.ur[j], f.uz[j], f.T[j]);
        if (!(gam > 0.0)) {
            return Status{Status::Code::bad_face,
                          "SA difüzyon katsayısı pozitif değil (ters difüzyon)", row, j, gam};
        }
        f.fe[j] = gam * (f.uz_z[j] * sz[j] + f.uz_r[j] * sr[j]) / sa::sigma;
    }
    return Status{};
}

/// Denk. 9'un difüzyon bloğu, hacim integrali: Σ Γ∇ν̃·S/σ + V[(c_b2/σ)ρ|∇ν̃|²
/// − (1/σ)(Γ/ρ)∇ρ·∇ν̃]. ρ ve μ yüz değerleri kendi gradyanlarıyla, bir yanlı
/// uzatmayla kurulur (kâhinle aynı). density_term = false yalnız ölçüm içindir.
/// nt_z/nt_r (∇ν̃) çağırandan hazır gelir (Neumann ekseni orada kurulur).
inline Status sa_diffusive(const Geometry& g, ConstField nt, ConstField rho, ConstField mu,
                           const FaceBoundary& bc, ConstField nt_z, ConstField nt_r,
                           SaWorkspace& ws, const SweepControl& sweeps, bool corrected,
                           bool density_term,
                           Field out) noexcept {
    const Index ni = g.ni(), nj = g.nj();
    const FaceBoundary open{};
    Field rz = view(ws.rho_z), rr = view(ws.rho_r), mz = view(ws.mu_z), mr = view(ws.mu_r);
    green_gauss_gradient(g, rho, open, rz, rr, ws.grad, sweeps);
    green_gauss_gradient(g, mu, open, mz, mr, ws.grad, sweeps);
    const auto row_i = [&](FaceRow& f, Index k) {
        face_values_i(g, nt, nt_z, nt_r, bc, k, view(f.uz));
        face_values_i(g, rho, rz, rr, open, k, view(f.ur));
        face_values_i(g, mu, mz, mr, open, k, view(f.T));
        face_gradient_i(g, nt, nt_z, nt_r, view(f.uz), k, corrected, view(f.uz_z),
                        view(f.uz_r));
        return sa_diffusive_row(f, view(g.fi.sz).subspan(k * nj, nj),
                                view(g.fi.sr).subspan(k * nj, nj), 0, nj, k);
    };
    const auto row_j = [&](FaceRow& f, Index i) {
        face_values_j(g, nt, nt_z, nt_r, bc, i, view(f.uz));
        face_values_j(g, rho, rz, rr, open, i, view(f.ur));
        face_values_j(g, mu, mz, mr, open, i, view(f.T));
        face_gradient_j(g, nt, nt_z, nt_r, view(f.uz), i, corrected, view(f.uz_z),
                        view(f.uz_r));
        const Status s = sa_diffusive_row(f, view(g.fj.sz).subspan(i * (nj + 1), nj + 1),
                                          view(g.fj.sr).subspan(i * (nj + 1), nj + 1), 1,
                                          nj + 1, i);
        f.fe[0] = 0.0;  // eksen: dönel alan sıfır
        return s;
    };
    return par::first_failure<Status>(ni, 80.0 * static_cast<double>(nj), [&](const par::Range& part) {
        RowScratch& rows = ws.rows.local();
        FaceRow* lo = &rows.lo;
        FaceRow* hi = &rows.hi;
        FaceRow& jj = rows.jj;
        if (const Status s = row_i(*lo, part.lo); !s.ok()) {
            return s;
        }
        for (Index i = part.lo; i < part.hi; ++i) {
            if (const Status s = row_i(*hi, i + 1); !s.ok()) {
                return s;
            }
            if (const Status s = row_j(jj, i); !s.ok()) {
                return s;
            }
            for (Index j = 0; j < nj; ++j) {
                const Index c = i * nj + j;
                const double net =
                    (hi->fe[j] - lo->fe[j]) + (jj.fe[j + 1] - jj.fe[j]);
                const double g2 = nt_z[c] * nt_z[c] + nt_r[c] * nt_r[c];
                double cell = sa::cb2 * rho[c] * g2 / sa::sigma;
                if (density_term) {
                    const double gam = sa_diffusion_coefficient(rho[c], nt[c], mu[c]);
                    cell = cell - (gam / rho[c]) * (rz[c] * nt_z[c] + rr[c] * nt_r[c]) / sa::sigma;
                }
                out[c] = net + cell * g.volume[c];
            }
            std::swap(lo, hi);
        }
        return Status{};
    }, kMinRowsPerPart);
}

/// Yüz kütle akısı vekilinin sınır verisi. Ürün sürücüsü (steady._sa_update)
/// üçünü de verir: kaymaz duvarda yüz hızı sıfırdır ve duvardan ν̃ sızıntısı
/// tam sıfır olur. Boş bırakılan kenar bir yanlı uzatmadır.
struct MassFluxBoundary {
    ConstField inlet;   // 4*nj [ρ|u_z|u_r|p] ya da boş
    ConstField outlet;  // 4*nj ya da boş
    bool no_slip_wall = false;
};

/// Yüz kütle akısı VEKİLİ (sürücü kendi HLLC akısını verebiliyorsa onu
/// vermelidir; kâhin: sa_neg.face_mass_flux).
inline void sa_face_mass_flux(const Geometry& g, ConstField rho, ConstField uz,
                              ConstField ur, const MassFluxBoundary& mb, SaWorkspace& ws,
                              const SweepControl& sweeps, Field mfi, Field mfj) noexcept {
    const Index ni = g.ni(), nj = g.nj();
    FaceBoundary bc_rho, bc_uz, bc_ur;
    if (mb.inlet.size() != 0) {
        bc_rho.i_lo = mb.inlet.subspan(0, nj);
        bc_uz.i_lo = mb.inlet.subspan(nj, nj);
        bc_ur.i_lo = mb.inlet.subspan(2 * nj, nj);
    }
    if (mb.outlet.size() != 0) {
        bc_rho.i_hi = mb.outlet.subspan(0, nj);
        bc_uz.i_hi = mb.outlet.subspan(nj, nj);
        bc_ur.i_hi = mb.outlet.subspan(2 * nj, nj);
    }
    if (mb.no_slip_wall) {
        const ConstField zero(ws.zeros.data(), ni);
        bc_uz.j_hi = zero;
        bc_ur.j_hi = zero;
        bc_ur.j_lo = zero;
    }
    green_gauss_gradient(g, rho, bc_rho, view(ws.rho_z), view(ws.rho_r), ws.grad, sweeps);
    green_gauss_gradient(g, uz, bc_uz, view(ws.mu_z), view(ws.mu_r), ws.grad, sweeps);
    green_gauss_gradient(g, ur, bc_ur, view(ws.conv), view(ws.diff), ws.grad, sweeps);
    par::each(ni + 1, nj, 8.0, [&](Index k) {
        FaceRow& f = ws.rows.local().jj;
        face_values_i(g, rho, view(ws.rho_z), view(ws.rho_r), bc_rho, k, view(f.T));
        face_values_i(g, uz, view(ws.mu_z), view(ws.mu_r), bc_uz, k, view(f.uz));
        face_values_i(g, ur, view(ws.conv), view(ws.diff), bc_ur, k, view(f.ur));
        for (Index j = 0; j < nj; ++j) {
            const Index q = k * nj + j;
            mfi[q] = f.T[j] * (f.uz[j] * g.fi.sz[q] + f.ur[j] * g.fi.sr[q]);
        }
    });
    par::each(ni, nj, 8.0, [&](Index i) {
        FaceRow& f = ws.rows.local().jj;
        face_values_j(g, rho, view(ws.rho_z), view(ws.rho_r), bc_rho, i, view(f.T));
        face_values_j(g, uz, view(ws.mu_z), view(ws.mu_r), bc_uz, i, view(f.uz));
        face_values_j(g, ur, view(ws.conv), view(ws.diff), bc_ur, i, view(f.ur));
        for (Index j = 0; j <= nj; ++j) {
            const Index q = i * (nj + 1) + j;
            mfj[q] = f.T[j] * (f.uz[j] * g.fj.sz[q] + f.ur[j] * g.fj.sr[q]);
        }
    });
}

// --- toplam kalıntı ------------------------------------------------------------

struct SaInputs {
    ConsView u;
    GasTransport transport;
    double R = 0.0;
    ConstField nu_tilde;       // ni*nj, negatif olabilir
    ConstField omega;          // ni*nj, Ω ≥ 0 (viskoz kalıntının gradyanlarından)
    ConstField wall_distance;  // ni*nj, d > 0
    ConstField mass_flux_i;    // (ni+1)*nj ya da boş (vekil kurulur)
    ConstField mass_flux_j;    // ni*(nj+1) ya da boş
    ConstField inlet_nu_tilde;  // nj ya da boş (dışdeğerleme)
    SaScheme scheme = SaScheme::upwind1;
    SweepControl sweeps;
    bool corrected = true;
    bool density_term = true;
};

/// Çıktı görünümleri (hepsi ni*nj). residual = convective + diffusive +
/// (production − destruction); birimi kg/(m·s²).
struct SaViews {
    Field residual, convective, diffusive, production, destruction, derivative, mu_t;
};

struct SaSummary {
    double axis_neumann_update = 0.0;
    Index negative_cells = 0;
};

inline Status sa_residual(const Geometry& g, const SaInputs& in, SaWorkspace& ws,
                          const SaViews& out, SaSummary& sum) noexcept {
    const Index n = g.cells();
    const auto fail = [&](const Status& s) {
        for (const Field* f : {&out.residual, &out.convective, &out.diffusive, &out.production,
                               &out.destruction, &out.derivative, &out.mu_t}) {
            for (Index c = 0; c < n; ++c) {
                (*f)[c] = std::numeric_limits<double>::quiet_NaN();
            }
        }
        return s;
    };
    Field T = view(ws.T), mu = view(ws.mu), uz = view(ws.uz), ur = view(ws.ur);
    if (const Status s = primitives(g, in.u, in.transport.gamma, in.R, uz, ur, T); !s.ok()) {
        return fail(s);
    }
    viscosity_field(in.transport, T, mu, n);
    const ConstField nt = in.nu_tilde, rho = in.u.rho;

    ConstField mfi = in.mass_flux_i, mfj = in.mass_flux_j;
    if (mfi.size() == 0) {
        sa_face_mass_flux(g, rho, uz, ur, MassFluxBoundary{}, ws, in.sweeps, view(ws.mfi),
                          view(ws.mfj));
        mfi = ConstField(ws.mfi.data(), ws.mfi.size());
        mfj = ConstField(ws.mfj.data(), ws.mfj.size());
    }
    // Sınır: duvarda ν̃ = 0, simetri ekseninde ∂ν̃/∂n = 0 (Denk. 7); çıkış
    // dışdeğerleme; giriş verilirse Dirichlet.
    FaceBoundary bc;
    bc.i_lo = in.inlet_nu_tilde;
    bc.j_hi = ConstField(ws.wall_nt.data(), g.ni());
    Field gz = view(ws.nt_z), gr = view(ws.nt_r);
    sum.axis_neumann_update = gradient_with_neumann(g, nt, bc, view(ws.axis_nt), Field{}, gz,
                                                    gr, ws.grad, in.sweeps);
    sa_convective(g, nt, mfi, mfj, bc, in.scheme, ws.rows, out.convective);
    if (const Status s = sa_diffusive(g, nt, rho, mu, bc, gz, gr, ws, in.sweeps,
                                      in.corrected, in.density_term, out.diffusive);
        !s.ok()) {
        return fail(s);
    }
    Index negative[par::kMaxParts] = {};
    par::rows(n, 40.0, [&](const par::Range& part) {
        Index count = 0;
        for (Index c = part.lo; c < part.hi; ++c) {
            const SaSource s = sa_source(rho[c], nt[c], mu[c], in.omega[c], in.wall_distance[c]);
            out.convective[c] = out.convective[c] / g.volume[c];
            out.diffusive[c] = out.diffusive[c] / g.volume[c];
            out.production[c] = s.production;
            out.destruction[c] = s.destruction;
            out.derivative[c] = s.derivative;
            out.residual[c] =
                out.convective[c] + out.diffusive[c] + (s.production - s.destruction);
            out.mu_t[c] = sa_eddy_viscosity(rho[c], nt[c], mu[c]);
            count += nt[c] < 0.0 ? 1 : 0;
        }
        negative[part.part] = count;
    });
    sum.negative_cells = 0;
    for (const Index k : negative) {
        sum.negative_cells += k;
    }
    return Status{};
}

// --- satır örtük güncelleme ------------------------------------------------------

struct SaImplicitInputs {
    ConstField nu_tilde, rho, mu;      // ni*nj
    ConstField dt;                     // ni*nj, > 0
    ConstField jacobian_diag;          // ni*nj, J⁻ = maks(−∂(P−D)/∂(ρν̃), 0)
    ConstField residual;               // ni*nj, d(ρν̃)/dt
    ConstField mass_flux_i, mass_flux_j;
};

/// Δ(ρν̃): j yönünde skaler üç-köşegen sistem (kâhin:
/// steady._sa_line_implicit_delta). Sol taraf:
///   difüzyon  c_f = Γ_f|S|/(σ d_n), Γ_f komşu hücre Γ'larının ortalaması;
///             duvarda ν̃ = 0 olduğundan Γ_w = μ ve terim yalnız köşegende;
///   taşınım   birinci mertebe yukarı akış bölmesi (ṁ⁺, ṁ⁻);
///   kaynak    V·J⁻;
///   i yüzleri yalnız köşegen sönümü: ½(|ṁ|_alt+|ṁ|_üst)/ρ + (c_alt+c_üst)/ρ.
/// Sol taraf yaklaşıktır, kökü DEĞİŞTİRMEZ (kök: residual = 0). Köşegen
/// baskınlık kurulumdan gelir (Γ > 0, J⁻ ≥ 0, V/Δt > 0): pivot aranmaz;
/// yine de pozitif olmayan pivot Status döndürür.
inline Status sa_line_implicit_delta(const Geometry& g, const SaImplicitInputs& in,
                                     SaWorkspace& ws, Field out) noexcept {
    const Index ni = g.ni(), nj = g.nj();
    Field gam = view(ws.diff);
    par::items(g.cells(), 5.0, [&](Index c) {
        gam[c] = sa_diffusion_coefficient(in.rho[c], in.nu_tilde[c], in.mu[c]);
    });
    // Yüzün difüzyon iletkenliği; sınır i-yüzlerinde pay yok (kâhinle aynı).
    const auto cond_i = [&](Index k, Index j) {
        if (k == 0 || k == ni) {
            return 0.0;
        }
        const Index q = k * nj + j;
        return 0.5 * (gam[q - nj] + gam[q]) * g.fi.area[q] / (sa::sigma * g.fi.dn[q]);
    };
    // Satırlar bağımsız: i yönü yalnız köşegendedir.
    return par::first_failure<Status>(ni, 30.0 * static_cast<double>(nj), [&](const par::Range& part) {
        RowScratch& rows = ws.rows.local();
        Field cp = view(rows.a), dp = view(rows.b), cf = view(rows.c);
        for (Index i = part.lo; i < part.hi; ++i) {
            const Index c0 = i * nj, s0 = i * (nj + 1);
            cf[0] = 0.0;
            for (Index j = 1; j < nj; ++j) {
                cf[j] = 0.5 * (gam[c0 + j - 1] + gam[c0 + j]) * g.fj.area[s0 + j] /
                        (sa::sigma * g.fj.dn[s0 + j]);
            }
            cf[nj] = in.mu[c0 + nj - 1] * g.wall_area[i] / (sa::sigma * g.wall_dist[i]);
            for (Index j = 0; j < nj; ++j) {
                const Index c = c0 + j;
                const double inv_rho = 1.0 / in.rho[c];
                const double lo = in.mass_flux_j[s0 + j], hi = in.mass_flux_j[s0 + j + 1];
                const double lo_minus = lo < 0.0 ? lo : 0.0, hi_plus = hi > 0.0 ? hi : 0.0;
                const double mi = std::fabs(in.mass_flux_i[c]);
                const double me = std::fabs(in.mass_flux_i[c + nj]);
                const double v = g.volume[c];
                double pivot = v / in.dt[c] + v * in.jacobian_diag[c] +
                               inv_rho * (cf[j] + cf[j + 1] + hi_plus - lo_minus +
                                          cond_i(i, j) + cond_i(i + 1, j) + 0.5 * (mi + me));
                double rhs = v * in.residual[c];
                if (j > 0) {
                    const double lo_plus = lo > 0.0 ? lo : 0.0;
                    const double lower = (-lo_plus - cf[j]) * (1.0 / in.rho[c - 1]);
                    pivot = pivot - lower * cp[j - 1];
                    rhs = rhs - lower * dp[j - 1];
                }
                if (!(pivot > 0.0)) {
                    return Status{Status::Code::bad_cell, "SA satır örtük köşegeni pozitif değil",
                                  i, j, pivot};
                }
                if (j + 1 < nj) {
                    const double hi_minus = hi < 0.0 ? hi : 0.0;
                    cp[j] = (hi_minus - cf[j + 1]) * (1.0 / in.rho[c + 1]) / pivot;
                }
                dp[j] = rhs / pivot;
            }
            out[c0 + nj - 1] = dp[nj - 1];
            for (Index j = nj - 1; j-- > 0;) {
                out[c0 + j] = dp[j] - cp[j] * out[c0 + j + 1];
            }
        }
        return Status{};
    });
}

// --- iki yönlü örtük güncelleme (tam doğrusallaştırma) ---------------------------

struct SaSweepInputs {
    ConstField nu_tilde, rho, mu;      // ni*nj
    ConstField dt;                     // ni*nj, > 0
    ConstField jacobian_diag;          // ni*nj, J⁻ = maks(−∂(P−D)/∂(ρν̃), 0)
    ConstField residual;               // ni*nj, d(ρν̃)/dt
    ConstField mass_flux_i, mass_flux_j;
    ConstField nt_z, nt_r;             // ∇ν̃ (kalıntının kullandığı)
    ConstField rho_z, rho_r;           // ∇ρ (difüzyon bloğunun kullandığı)
    bool inlet_dirichlet = true;       // girişte ν̃ verilmişse yarım hücre iletkenliği köşegende
    int sweeps = 2;                    // simetrik satır Gauss–Seidel çevrimi (≥ 1)
    int parts = 1;                     // süpürmenin SABİT parça sayısı
};

/// Çalışma dizileri (yalnız iki yönlü adımda ayrılır).
struct SaSweepWorkspace {
    explicit SaSweepWorkspace(const Geometry& g)
        : gam(g.cells()), slope(g.cells()), qz(g.cells()), qr(g.cells()), extra(g.cells()),
          edge(2 * implicit::LineRelaxation::kMaxSweepParts * g.nj()) {}
    std::vector<double> gam, slope, qz, qr, extra, edge;
};

/// dΓ/dν̃ = ρ(f_n + χ f_n'); f_n' = 6c_n1χ²/(c_n1 − χ³)² yalnız χ < 0'da.
inline double sa_diffusion_slope(double rho, double nt, double mu) noexcept {
    const double x = rho * nt / mu;
    if (!(x < 0.0)) {
        return rho;
    }
    const double x3 = x * x * x;
    const double den = sa::cn1 - x3;
    return rho * ((sa::cn1 + x3) / den + x * 6.0 * sa::cn1 * x * x / (den * den));
}

/// Δν̃ (ρ, μ donmuş): beş noktalı birinci mertebe sistem; j satırı tam çözülür, i
/// bağlaşımı artan ve azalan süpürmeyle. Eski satır adımından (yukarıdaki) farkı,
/// DENKLEMİN ν̃'YE BAĞLI ÜÇ PARÇASINI DA SOL TARAFA ALMASIDIR:
///   * difüzyon katsayısının türevi: yüzde Γ'(∇ν̃·S)/σ·Δν̃_f. Taşınım gibi
///     davranır; kütle akısına −Γ'(∇ν̃·S)/σ olarak eklenir ve yukarı akışlanır;
///   * (c_b2/σ)ρ|∇ν̃|² → 2(c_b2/σ)ρ∇ν̃·∇Δν̃ ve −(1/σ)(Γ/ρ)∇ρ·∇Δν̃: q·∇Δν̃, yüzde
///     maks(q·S, 0) ile yukarı akışlı (SST'nin çapraz difüzyonuyla aynı kural);
///   * −(1/σ)(Γ'/ρ)(∇ρ·∇ν̃)Δν̃'nin sönümleyici kısmı köşegende.
/// Log bölgesinde ν̃ ≈ κu_τd olduğundan bu üç parça tutulan difüzyonla AYNI
/// büyüklüktedir; açık bırakılınca büyük Δt'de adım sınır çevrimine girer (ölçüm:
/// tools/duvar_isisi). Köşegen Σ maks(çıkan, giren): satır baskın M-matris.
/// Sol taraf yaklaşıktır, kökü değiştirmez (kök: residual = 0).
inline Status sa_sweep_implicit_delta(const Geometry& g, const SaSweepInputs& in, SaWorkspace& ws,
                                      SaSweepWorkspace& sw, Field out) noexcept {
    const Index ni = g.ni(), nj = g.nj();
    par::items(g.cells(), 20.0, [&](Index c) {
        const double gam = sa_diffusion_coefficient(in.rho[c], in.nu_tilde[c], in.mu[c]);
        const double slope = sa_diffusion_slope(in.rho[c], in.nu_tilde[c], in.mu[c]);
        const double a = 2.0 * sa::cb2 * in.rho[c] / sa::sigma;
        const double b = gam / (in.rho[c] * sa::sigma);
        sw.gam[c] = gam;
        sw.slope[c] = slope;
        sw.qz[c] = a * in.nt_z[c] - b * in.rho_z[c];
        sw.qr[c] = a * in.nt_r[c] - b * in.rho_r[c];
        const double e = slope / (in.rho[c] * sa::sigma) *
                         (in.rho_z[c] * in.nt_z[c] + in.rho_r[c] * in.nt_r[c]);
        sw.extra[c] = e > 0.0 ? e : 0.0;
        out[c] = 0.0;
    });
    const auto plus = [](double x) { return x > 0.0 ? x : 0.0; };
    // Yüz iletkenliği ve difüzyon türevinin yüz "akısı" (S yönünde).
    const auto cond_i = [&](Index k, Index j) {
        const Index q = k * nj + j;
        if (k == ni || (k == 0 && !in.inlet_dirichlet)) {
            return 0.0;
        }
        const double gam = k == 0 ? sw.gam[j] : 0.5 * (sw.gam[q - nj] + sw.gam[q]);
        return gam * g.fi.area[q] / (sa::sigma * g.fi.dn[q]);
    };
    const auto carry_i = [&](Index k, Index j) {
        if (k == 0 || k == ni) {
            return 0.0;
        }
        const Index q = k * nj + j;
        return 0.5 * (sw.slope[q - nj] + sw.slope[q]) * (in.nu_tilde[q] - in.nu_tilde[q - nj]) *
               g.fi.area[q] / (sa::sigma * g.fi.dn[q]);
    };
    const auto cross = [&](Index c, const FaceFamily& f, Index s, double sign) {
        return plus(sign * (sw.qz[c] * f.sz[s] + sw.qr[c] * f.sr[s]));
    };
    const auto line = [&](Index i, const double* west, const double* east) -> Status {
        RowScratch& rows = ws.rows.local();
        Field cp = view(rows.a), dp = view(rows.b);
        const Index c0 = i * nj, s0 = i * (nj + 1);
        const auto cond_j = [&](Index j) {
            if (j == 0) {
                return 0.0;
            }
            if (j == nj) {  // duvarda ν̃ = 0: Γ_w = μ
                return in.mu[c0 + nj - 1] * g.wall_area[i] / (sa::sigma * g.wall_dist[i]);
            }
            return 0.5 * (sw.gam[c0 + j - 1] + sw.gam[c0 + j]) * g.fj.area[s0 + j] /
                   (sa::sigma * g.fj.dn[s0 + j]);
        };
        const auto carry_j = [&](Index j) {
            if (j == 0 || j == nj) {
                return 0.0;
            }
            return 0.5 * (sw.slope[c0 + j - 1] + sw.slope[c0 + j]) *
                   (in.nu_tilde[c0 + j] - in.nu_tilde[c0 + j - 1]) * g.fj.area[s0 + j] /
                   (sa::sigma * g.fj.dn[s0 + j]);
        };
        double gs = cond_j(0), as = carry_j(0);
        for (Index j = 0; j < nj; ++j) {
            const Index c = c0 + j;
            const double gn = cond_j(j + 1), an = carry_j(j + 1);
            const double gw = cond_i(i, j), ge = cond_i(i + 1, j);
            const double js = in.mass_flux_j[s0 + j] - as, jn = in.mass_flux_j[s0 + j + 1] - an;
            const double iw = in.mass_flux_i[c] - carry_i(i, j);
            const double ie = in.mass_flux_i[c + nj] - carry_i(i + 1, j);
            const double inflow = plus(js) + plus(-jn) + plus(iw) + plus(-ie);
            const double outflow = plus(-js) + plus(jn) + plus(-iw) + plus(ie);
            const double v = g.volume[c];
            const double xs = cross(c, g.fj, s0 + j, -1.0), xn = cross(c, g.fj, s0 + j + 1, 1.0);
            const double xw = cross(c, g.fi, c, -1.0), xe = cross(c, g.fi, c + nj, 1.0);
            double pivot = v * (in.rho[c] * (1.0 / in.dt[c] + in.jacobian_diag[c]) + sw.extra[c]) +
                           (inflow > outflow ? inflow : outflow) + gs + gn + gw + ge +
                           (xs + xn + xw + xe);
            double rhs = v * in.residual[c];
            if (west != nullptr) {
                rhs += (plus(iw) + gw + xw) * west[j];
            }
            if (east != nullptr) {
                rhs += (plus(-ie) + ge + xe) * east[j];
            }
            if (j > 0) {
                const double lower = -(plus(js) + gs + xs);
                pivot = pivot - lower * cp[j - 1];
                rhs = rhs - lower * dp[j - 1];
            }
            if (!(pivot > 0.0)) {
                return Status{Status::Code::bad_cell, "SA iki yönlü adımın köşegeni pozitif değil",
                              i, j, pivot};
            }
            if (j + 1 < nj) {
                cp[j] = -(plus(-jn) + gn + xn) / pivot;
            }
            dp[j] = rhs / pivot;
            gs = gn;
            as = an;
        }
        out[c0 + nj - 1] = dp[nj - 1];
        for (Index j = nj - 1; j-- > 0;) {
            out[c0 + j] = dp[j] - cp[j] * out[c0 + j + 1];
        }
        return Status{};
    };
    using implicit::LineRelaxation;
    const Index parts = LineRelaxation::sweep_parts(ni, static_cast<Index>(in.parts));
    const auto row = [&](Index i) noexcept { return out.data() + i * nj; };
    const auto edge = [&](Index part, Index side) noexcept {
        return sw.edge.data() + (2 * part + side) * nj;
    };
    for (int s = 0; s < 2 * in.sweeps; ++s) {
        const bool backward = s % 2 == 1;
        for (Index p = 0; p < parts; ++p) {
            const par::Range r = par::part_range(ni, parts, p);
            if (r.lo > 0) {
                std::copy(row(r.lo - 1), row(r.lo), edge(p, 0));
            }
            if (r.hi < ni) {
                std::copy(row(r.hi), row(r.hi) + nj, edge(p, 1));
            }
        }
        Status found[LineRelaxation::kMaxSweepParts];
        par::for_parts(ni, parts, [&](const par::Range& r) noexcept {
            for (Index k = r.lo; k < r.hi && found[r.part].ok(); ++k) {
                const Index i = backward ? r.hi - 1 - (k - r.lo) : k;
                found[r.part] = line(
                    i, i == 0 ? nullptr : (i == r.lo ? edge(r.part, 0) : row(i - 1)),
                    i + 1 == ni ? nullptr : (i + 1 == r.hi ? edge(r.part, 1) : row(i + 1)));
            }
        });
        for (const Status& e : found) {
            if (!e.ok()) {
                return e;
            }
        }
    }
    return Status{};
}

inline void check_inputs(const Geometry& g, const SaImplicitInputs& in) {
    const Index n = g.cells();
    const auto one = [&](ConstField a, const char* name, bool positive) {
        require_size(a, n, name);
        if (positive) {
            require_positive(a, name);
        } else {
            require_finite(a, name);
        }
    };
    one(in.nu_tilde, "nu_tilde", false);
    one(in.rho, "rho", true);
    one(in.mu, "mu", true);
    one(in.dt, "dt", true);
    one(in.jacobian_diag, "jacobian_diag", false);
    one(in.residual, "residual", false);
    for (Index c = 0; c < n; ++c) {
        if (in.jacobian_diag[c] < 0.0) {
            throw InvalidInput("jacobian_diag negatif olamaz (yalnız sönümleyici kısım)");
        }
    }
    require_size(in.mass_flux_i, (g.ni() + 1) * g.nj(), "mass_flux_i");
    require_size(in.mass_flux_j, g.ni() * (g.nj() + 1), "mass_flux_j");
    require_finite(in.mass_flux_i, "mass_flux_i");
    require_finite(in.mass_flux_j, "mass_flux_j");
}

inline void check_inputs(const Geometry& g, const SaInputs& in) {
    in.transport.validate();
    in.transport.check_gas_constant(in.R);
    require_size(in.nu_tilde, g.cells(), "nu_tilde");
    require_finite(in.nu_tilde, "nu_tilde");
    require_size(in.omega, g.cells(), "omega");
    require_finite(in.omega, "omega");
    for (Index c = 0; c < g.cells(); ++c) {
        if (in.omega[c] < 0.0) {
            throw InvalidInput("omega negatif olamaz: girdaplılık BÜYÜKLÜĞÜDÜR (dizin " +
                               std::to_string(c) + ")");
        }
    }
    require_size(in.wall_distance, g.cells(), "wall_distance");
    require_positive(in.wall_distance, "wall_distance");
    if ((in.mass_flux_i.size() == 0) != (in.mass_flux_j.size() == 0)) {
        throw InvalidInput("mass_flux_i ve mass_flux_j birlikte verilir ya da verilmez");
    }
    if (in.mass_flux_i.size() != 0) {
        require_size(in.mass_flux_i, (g.ni() + 1) * g.nj(), "mass_flux_i");
        require_size(in.mass_flux_j, g.ni() * (g.nj() + 1), "mass_flux_j");
        require_finite(in.mass_flux_i, "mass_flux_i");
        require_finite(in.mass_flux_j, "mass_flux_j");
    }
    if (in.inlet_nu_tilde.size() != 0) {
        require_size(in.inlet_nu_tilde, g.nj(), "inlet_nu_tilde");
        require_finite(in.inlet_nu_tilde, "inlet_nu_tilde");
    }
    if (in.sweeps.sweeps < kAdaptiveSweeps) {
        throw InvalidInput("skew_sweeps ≥ 0 ya da −1 (yakınsayana dek) olmalı");
    }
}

class SaNegOperator {
public:
    explicit SaNegOperator(std::shared_ptr<const Geometry> g)
        : geom_(std::move(g)), ws_(*geom_) {}
    const Geometry& geometry() const noexcept { return *geom_; }
    SaWorkspace& workspace() noexcept { return ws_; }

    SaSummary residual(const SaInputs& in, const SaViews& out) {
        check_inputs(*geom_, in);
        SaSummary sum;
        const Status s = run(in, out, sum);
        throw_if_bad(s);
        return sum;
    }

    /// Satır örtük Δ(ρν̃).
    void implicit_delta(const SaImplicitInputs& in, Field out) {
        check_inputs(*geom_, in);
        throw_if_bad(run_implicit(in, out));
    }

    /// İki yönlü Δν̃. SON residual()'ın ∇ν̃ ve ∇ρ'sunu kullanır: aradan başka işlem geçmemeli.
    void sweep_delta(SaSweepInputs in, SaSweepWorkspace& sw, Field out) {
        in.nt_z = view(std::as_const(ws_.nt_z));
        in.nt_r = view(std::as_const(ws_.nt_r));
        in.rho_z = view(std::as_const(ws_.rho_z));
        in.rho_r = view(std::as_const(ws_.rho_r));
        const Index n = geom_->cells();
        require_size(in.nu_tilde, n, "nu_tilde");
        require_size(in.mu, n, "mu");
        require_size(in.rho, n, "rho");
        require_positive(in.rho, "rho");
        require_size(in.dt, n, "dt");
        require_positive(in.dt, "dt");
        require_size(in.residual, n, "residual");
        require_finite(in.residual, "residual");
        if (in.sweeps < 1 || in.parts < 1) {
            throw InvalidInput("SA satır süpürmesi ve parça sayısı >= 1 olmalı");
        }
        throw_if_bad(run_sweep(in, sw, out));
    }

private:
    Status run_sweep(const SaSweepInputs& in, SaSweepWorkspace& sw, Field out) {
        HRMA_FPE_SCOPE(guard, "sa_neg.sweep_implicit");
        const Status s = sa_sweep_implicit_delta(*geom_, in, ws_, sw, out);
        if (s.ok()) {
            guard.finish();
        }
        return s;
    }
    Status run_implicit(const SaImplicitInputs& in, Field out) {
        HRMA_FPE_SCOPE(guard, "sa_neg.line_implicit");
        const Status s = sa_line_implicit_delta(*geom_, in, ws_, out);
        if (s.ok()) {
            guard.finish();
        }
        return s;
    }
    Status run(const SaInputs& in, const SaViews& out, SaSummary& sum) {
        HRMA_FPE_SCOPE(guard, "sa_neg.residual");
        const Status s = sa_residual(*geom_, in, ws_, out, sum);
        if (s.ok()) {
            guard.finish();
        }
        return s;
    }
    std::shared_ptr<const Geometry> geom_;
    SaWorkspace ws_;
};

}  // namespace hrma::native::viscous
