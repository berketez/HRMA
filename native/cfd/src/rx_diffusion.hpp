// rx_diffusion.hpp — viskoz gerilme, ısı iletimi, tür difüzyonu ve entalpi
// taşınımı: hücre gradyanı (en küçük kareler) ve tek yüzün difüzif akısı.
//
// AKILAR (+yüz yönünde fiziksel akı; taşınım akısıyla aynı işarette toplanır):
//   G_mz = −(τ_zz S_z + τ_zr S_r),  G_mr = −(τ_zr S_z + τ_rr S_r)
//   G_s  = J_s·S,   G_E = −(τ·S)·u − λ_eff ∇T·S + Σ_s h_s(T) G_s
// Newton gerilmesi ve Stokes hipotezi: viscous_flux.hpp ile aynı.
//
// TÜR DİFÜZYONU, karışım ortalamalı, mol kesri gradyanıyla ve düzeltme hızıyla:
//   j_s = ρD_s (∇Y_s − Y_s ∇R/R)        [= ρD_s (W_s/W) ∇X_s, R = Σ Y_s R_s]
//   J_s = −j_s + Y_s Σ_k j_k            → Σ_s J_s = Y toplamı 1 iken özdeş 0
// Kaynak: Hirschfelder–Curtiss yaklaşımı + düzeltme hızı, Coffee & Heimerl,
// Combustion and Flame 43 (1981); Kee, Coltrin & Glarborg, Chemically Reacting
// Flow (2003) böl. 12 — kaynak doğrulanmadı (yayınlar açılmadı; Σ J = 0 ve
// analitik çözüm testte ölçülür). Soret, Dufour ve basınç difüzyonu YOK.
//
// TÜRBÜLANS: yalnız μ_t, Pr_t, Sc_t girişi. μ_eff = μ + μ_t,
//   λ_eff = λ + μ_t c_p/Pr_t,  J_s += −(μ_t/Sc_t) ∇Y_s (toplamı 0'a indirgenir:
//   Σ∇Y_s yuvarlama düzeyinde 0 ve aynı düzeltmeye girer). Model burada yoktur.
//
// YÜZ GRADYANI: iki hücre gradyanının ortalaması + merkezleri birleştiren yönde
// doğrudan fark düzeltmesi (Blazek, CFD: Principles and Applications, 3. baskı,
// böl. 5.3.4 — kaynak doğrulanmadı).
#pragma once

#include <cmath>
#include <cstddef>

#include "axisym_view.hpp"
#include "fpe.hpp"
#include "rx_state.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::rx {

constexpr std::size_t kGradFlow = 3;               // u_z, u_r, T
constexpr double kBulk = 2.0 / 3.0;                // Stokes hipotezi

// Bir hücrenin en küçük kareler katsayıları: ∇φ = Σ_k c_k (φ_k − φ_0).
// Komşu sırası: i−1, i+1, j−1, j+1. Atlanan komşunun katsayısı 0'dır.
struct GradientStencil {
    double cz[4] = {0.0, 0.0, 0.0, 0.0};
    double cr[4] = {0.0, 0.0, 0.0, 0.0};
};

inline GradientStencil least_squares(const double (&dz)[4], const double (&dr)[4],
                                     const bool (&use)[4]) noexcept {
    double a = 0.0, b = 0.0, c = 0.0;
    double w[4] = {0.0, 0.0, 0.0, 0.0};
    for (int k = 0; k < 4; ++k) {
        const double d2 = dz[k] * dz[k] + dr[k] * dr[k];
        if (!use[k] || !(d2 > 0.0)) continue;
        w[k] = 1.0 / d2;
        a += w[k] * dz[k] * dz[k];
        b += w[k] * dz[k] * dr[k];
        c += w[k] * dr[k] * dr[k];
    }
    GradientStencil g;
    const double det = a * c - b * b;
    const double scale = (a + c) * (a + c);
    if (scale > 0.0 && det > 1e-12 * scale) {
        for (int k = 0; k < 4; ++k) {
            g.cz[k] = w[k] * (c * dz[k] - b * dr[k]) / det;
            g.cr[k] = w[k] * (a * dr[k] - b * dz[k]) / det;
        }
    } else if (scale > 0.0) {  // tek yönde komşu (1B): o yöndeki türev
        for (int k = 0; k < 4; ++k) {
            g.cz[k] = w[k] * dz[k] / (a + c);
            g.cr[k] = w[k] * dr[k] / (a + c);
        }
    }
    return g;
}

// Yüzün iki yanındaki difüzyon değişkenleri. q = [u_z, u_r, T, Y_0…].
struct DiffusionSide {
    const double* q;
    const double* gz;
    const double* gr;
    double p;
    double mu_t;
};

struct FaceGeometry {
    double sz, sr;    // yüzey vektörü
    double dz, dr;    // sol → sağ merkez farkı
    double inv_d2;    // 1/|d|²
    double inv_r;     // 1/r_yüz (düzlemsel ağda ya da eksende 0)
};

struct TurbulenceNumbers {
    double Pr_t = 0.9;
    double Sc_t = 0.9;
};

// Yüzdeki ortak hesap; flux = [G_mz, G_mr, G_E, G_s…]. Dönüş: yüzdeki λ_eff.
template <class Gas>
inline double diffusive_face_flux(const Gas& gas, const double* species_R, int ns,
                                  const DiffusionSide& l, const DiffusionSide& r,
                                  const FaceGeometry& f, const TurbulenceNumbers& turb,
                                  double* flux) {
    double q[kGradFlow + kMaxSpecies] = {};  // GCC -Wmaybe-uninitialized; döngü nq'ya kadar yazar
    double gz[kGradFlow + kMaxSpecies];
    double gr[kGradFlow + kMaxSpecies];
    const int nq = static_cast<int>(kGradFlow) + ns;
    for (int v = 0; v < nq; ++v) {
        q[v] = 0.5 * (l.q[v] + r.q[v]);
        const double mz = 0.5 * (l.gz[v] + r.gz[v]);
        const double mr = 0.5 * (l.gr[v] + r.gr[v]);
        const double fix = ((r.q[v] - l.q[v]) - (mz * f.dz + mr * f.dr)) * f.inv_d2;
        gz[v] = mz + fix * f.dz;
        gr[v] = mr + fix * f.dr;
    }
    const double* Y = q + kGradFlow;
    const double* Yz = gz + kGradFlow;
    const double* Yr = gr + kGradFlow;
    const double T = q[2];
    const double p = 0.5 * (l.p + r.p);
    double mu = 0.0, lambda = 0.0;
    double D[kMaxSpecies];
    gas.transport(T, p, Y, mu, lambda, D);
    double R = 0.0, Rz = 0.0, Rr = 0.0;
    for (int s = 0; s < ns; ++s) {
        R += Y[s] * species_R[s];
        Rz += Yz[s] * species_R[s];
        Rr += Yr[s] * species_R[s];
    }
    const double rho = p / (R * T);
    const double mu_t = 0.5 * (l.mu_t + r.mu_t);
    const double mu_eff = mu + mu_t;
    const double lam = lambda + (mu_t > 0.0 ? mu_t * gas.cp(T, Y) / turb.Pr_t : 0.0);

    const double theta = gz[0] + gr[1] + q[1] * f.inv_r;
    const double sph = kBulk * mu_eff * theta;
    const double tzz = 2.0 * mu_eff * gz[0] - sph;
    const double trr = 2.0 * mu_eff * gr[1] - sph;
    const double tzr = mu_eff * (gr[0] + gz[1]);
    const double fz = tzz * f.sz + tzr * f.sr;
    const double fr = tzr * f.sz + trr * f.sr;
    double energy = -(fz * q[0] + fr * q[1]) - lam * (gz[2] * f.sz + gr[2] * f.sr);

    double j[kMaxSpecies];
    double sum = 0.0;
    const double Rn = (Rz * f.sz + Rr * f.sr) / R;
    const double turb_d = mu_t / turb.Sc_t;
    for (int s = 0; s < ns; ++s) {
        const double yn = Yz[s] * f.sz + Yr[s] * f.sr;
        j[s] = rho * D[s] * (yn - Y[s] * Rn) + turb_d * yn;
        sum += j[s];
    }
    // ΣY_yüz yuvarlama düzeyinde 1'dir; Σ J = 0 için aynı toplamla bölünür.
    double y_sum = 0.0;
    for (int s = 0; s < ns; ++s) y_sum += Y[s];
    const double corr = sum / y_sum;
    for (int s = 0; s < ns; ++s) {
        const double J = -j[s] + Y[s] * corr;
        flux[kGradFlow + static_cast<std::size_t>(s)] = J;
        energy += J * gas.enthalpy_species(s, T);
    }
    flux[0] = -fz;
    flux[1] = -fr;
    flux[2] = energy;
    return lam;
}

}  // namespace hrma::native::rx
