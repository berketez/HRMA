// chem_transport.hpp — karışım ortalamalı taşınım: μ, λ, D_km.
//
// Saf tür ve ikili katsayılar kinetik kuramdan (R. J. Kee, M. E. Coltrin,
// P. Glarborg, Chemically Reacting Flow, Wiley 2003, Bölüm 12; aynı bağıntılar:
// Cantera Theory, "Transport Properties"):
//   μ_k  = 5/16 √(π m_k k_B T) / (π σ_k² Ω22*)
//   D_jk = 3/16 √(2π (k_B T)³ / m_jk) / (p π σ_jk² Ω11*)
//   λ_k  = μ_k/W_k (f_trans Cv_trans + f_rot Cv_rot + f_vib Cv_vib)
//   (dönme gevşemesi Parker düzeltmeli, polar–polar olmayan çiftlerde ξ).
// Çarpışma integralleri: Neufeld, Janzen, Aziz, J. Chem. Phys. 57 (1972) 1100;
// polar düzeltme Brokaw (1969): Ω22* += 0,2 δ²/T*, Ω11* += 0,19 δ_jk²/T*.
// Neufeld/Brokaw sabitleri elde olmayan kaynaklardan bellekten yazıldı
// ("kaynak doğrulanmadı"); Cantera'nın Monchick–Mason tablosuna karşı ölçülür.
//
// Sıcak yol: kurulumda her tür/çift için ölçekli ln T'de 6. derece çokterim
// (Chebyshev düğümlerinde en küçük kareler; Kee vd. 4. derece kullanır, 200-6000 K
// aralığında yetmedi): √μ_k/T^¼, T^{3/2}/(p D_jk) ve λ'nın iki düzgün çarpanı
// (λ_k = μ_k R_k [α_k + f_k cv_k/R]; cv çokterimden gelir, böylece ısıl verinin
// 1000 K'deki kırığı uydurmaya girmez). Uydurma hatası kurulumda ölçülür ve kMaxFitError'ı aşarsa
// MechanismError.
//
// Karışım: μ Wilke (Bird biçimi), λ Mathur birleşimi, D_km = (1−Y_k)/(p Σ X_j/D_jk).
// D karışım ortalamalıdır: ΣJ = 0 sağlanması için düzeltme hızı AKIŞ kulvarının işidir.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <string>
#include <vector>

#include "chem_mechanism.hpp"
#include "chem_thermo.hpp"
#include "fpe.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::chem {

constexpr double kBoltzmann = 1.380649e-23;       // J/K (SI 2019, kesin)
constexpr double kAvogadro = 6.02214076e26;       // 1/kmol (SI 2019, kesin)
constexpr double kEpsilon0 = 8.8541878128e-12;    // F/m (CODATA 2018)
constexpr double kPi = 3.14159265358979323846;
constexpr int kFitTerms = 7;
constexpr double kMaxFitError = 0.01;

inline double omega22(double ts, double delta) noexcept {
    return 1.16145 * std::pow(ts, -0.14874) + 0.52487 * std::exp(-0.77320 * ts) +
           2.16178 * std::exp(-2.43787 * ts) + 0.2 * delta * delta / ts;
}
inline double omega11(double ts, double delta) noexcept {
    return 1.06036 * std::pow(ts, -0.15610) + 0.19300 * std::exp(-0.47635 * ts) +
           1.03587 * std::exp(-1.52996 * ts) + 1.76474 * std::exp(-3.89411 * ts) +
           0.19 * delta * delta / ts;
}

class Transport {
public:
    Transport(const MechanismData& m, const Thermo& thermo) : thermo_(&thermo) {
        ns_ = thermo.num_species();
        for (const SpeciesData& s : m.species) {
            if (!s.transport.present) {
                missing_ = s.name;
                return;
            }
            const TransportData& t = s.transport;
            if (!(t.sigma > 0.0) || !(t.eps_k > 0.0) || !(t.dipole >= 0.0) ||
                !(t.polarizability >= 0.0) || !(t.z_rot >= 0.0) || t.geometry < 0 ||
                t.geometry > 2) {
                throw MechanismError("taşınım verisi geçersiz: " + s.name);
            }
        }
        build(m);
        available_ = true;
    }

    bool available() const noexcept { return available_; }
    double max_fit_error() const noexcept { return fit_error_; }

    // Saf tür (uydurmasız) değerleri — sınama ve uydurma kaynağı.
    double species_viscosity(int k, double T) const noexcept {
        const auto s = static_cast<std::size_t>(k);
        const double mass = thermo_->weight()[k] / kAvogadro;
        return 5.0 / 16.0 * std::sqrt(kPi * mass * kBoltzmann * T) /
               (kPi * sigma_[s] * sigma_[s] * omega22(T / eps_[s], delta_[s]));
    }
    double binary_diffusion_p(int j, int k, double T) const noexcept {   // D·p, Pa m²/s
        const auto a = static_cast<std::size_t>(j * ns_ + k);
        const double wj = thermo_->weight()[j], wk = thermo_->weight()[k];
        const double mass = wj * wk / (wj + wk) / kAvogadro;
        const double kT = kBoltzmann * T;
        return 3.0 / 16.0 * std::sqrt(2.0 * kPi * kT * kT * kT / mass) /
               (kPi * sigma_jk_[a] * sigma_jk_[a] * omega11(T / eps_jk_[a], delta_jk_[a]));
    }
    // λ_k W_k/(μ_k R_u) = alpha + f · (cv/R): f_vib = f; f_trans ve f_rot alpha'da.
    void conductivity_factors(int k, double T, double& alpha, double& f) const noexcept {
        const auto s = static_cast<std::size_t>(k);
        // Atomda dönme yok; cv'nin 3/2'yi aşan kısmı elektronik uyarılmadır ve f ile taşınır.
        const double cv_rot = geometry_[s] == 0 ? 0.0 : (geometry_[s] == 1 ? 1.0 : 1.5);
        // ρ D_kk / μ : ρ = p W / (R_u T)
        f = thermo_->weight()[k] / (kRu * T) * binary_diffusion_p(k, k, T) / species_viscosity(k, T);
        const double z = z_rot_[s] * parker(298.0 / eps_[s]) / parker(T / eps_[s]);
        const double A = 2.5 - f;
        const double B = z + 2.0 / kPi * (5.0 / 3.0 * cv_rot + f);
        const double c = 2.0 / kPi * A / B;
        const double f_trans = 2.5 * (1.0 - c * cv_rot / 1.5);
        const double f_rot = f * (1.0 + c);
        alpha = f_trans * 1.5 + f_rot * cv_rot - f * (1.5 + cv_rot);
    }

    // SOZLESME_YANMA.md: Pa s, W/(m K), m²/s.
    void evaluate(double T, double p, const double* Y, double& mu, double& lambda,
                  double* D) const {
        if (!available_) {
            throw TransportDataError("taşınım verisi yok: " + missing_);
        }
        thermo_->require_range(T);
        if (!(p > 0.0) || !(p <= 1.0e300)) {
            throw CompositionError("basınç pozitif ve sonlu olmalı: " + std::to_string(p));
        }
        const int n = ns_;
        const double lt = (std::log(T) - fit_mid_) / fit_half_;
        double pw[kFitTerms];
        pw[0] = 1.0;
        for (int t = 1; t < kFitTerms; ++t) {
            pw[t] = pw[t - 1] * lt;
        }
        const double rootT = std::sqrt(T), quarterT = std::sqrt(rootT);
        const double* const iW = thermo_->inv_weight();
        double X[kMaxSpecies], v[kMaxSpecies], iv[kMaxSpecies], lam[kMaxSpecies];
        double sum = 0.0;
        for (int s = 0; s < n; ++s) {
            X[s] = Y[s] * iW[s];
            sum += X[s];
        }
        if (!(sum > 0.0) || !(sum <= 1.0e300)) {
            throw CompositionError("taşınım: bileşim boş ya da sonlu değil");
        }
        for (int s = 0; s < n; ++s) {
            X[s] /= sum;
        }
        double cp_R[kMaxSpecies], h_RT[kMaxSpecies];
        thermo_->cp_h(T, cp_R, h_RT);
        {
            const double* const f = fit_mu_.data();
            const double* const g = fit_alpha_.data();
            const double* const q = fit_factor_.data();
            const double* const R = thermo_->species_gas_constant();
            for (int s = 0; s < n; ++s) {
                v[s] = quarterT * poly(f + s, n, pw);
                iv[s] = 1.0 / v[s];
                lam[s] = v[s] * v[s] * R[s] *
                         (poly(g + s, n, pw) + poly(q + s, n, pw) * (cp_R[s] - 1.0));
            }
        }
        double m = 0.0, up = 0.0, down = 0.0;
        for (int k = 0; k < n; ++k) {
            const double* const c1 = wilke_a_.data() + k * n;
            const double* const c2 = wilke_b_.data() + k * n;
            double d = 0.0;
            for (int j = 0; j < n; ++j) {
                const double q = 1.0 + v[k] * iv[j] * c1[j];
                d += X[j] * c2[j] * q * q;
            }
            m += X[k] * v[k] * v[k] / d;
            up += X[k] * lam[k];
            down += X[k] / lam[k];
        }
        mu = m;
        lambda = 0.5 * (up + 1.0 / down);
        const double scale = T * rootT / p;
        const double* const q0 = fit_inv_d_.data();
        for (int k = 0; k < n; ++k) {
            const double* const q = q0 + static_cast<std::ptrdiff_t>(k) * n * kFitTerms;
            double s = 0.0, self = 0.0;
            for (int j = 0; j < n; ++j) {
                const double d = poly(q + j, n, pw);          // T^{3/2}/(D p)
                const double t = X[j] * d;
                s += t;
                self = j == k ? t : self;
            }
            const double rest = s - self;
            double others = 0.0;
            for (int j = 0; j < n; ++j) {
                others += j == k ? 0.0 : Y[j];
            }
            if (others > 1.0e-14 && rest > 0.0) {
                D[k] = scale * others / rest;
            } else {
                // Saf tür sınırı: öz difüzyon katsayısı (0/0 yerine).
                D[k] = scale / poly(q + k, n, pw);
            }
        }
        if (!std::isfinite(mu) || !std::isfinite(lambda)) {
            throw CompositionError("taşınım: sonlu olmayan sonuç");
        }
    }

private:
    static double poly(const double* c, int n, const double* pw) noexcept {
        return c[0] + c[n] * pw[1] + c[2 * n] * pw[2] + c[3 * n] * pw[3] + c[4 * n] * pw[4] +
               c[5 * n] * pw[5] + c[6 * n] * pw[6];
    }
    static double parker(double ts) noexcept {
        const double r = std::sqrt(1.0 / ts), k = kPi * std::sqrt(kPi);
        return 1.0 + 0.5 * k * r + (0.25 * kPi * kPi + 2.0) / ts + k * r / ts;
    }

    void build(const MechanismData& m) {
        const auto n = static_cast<std::size_t>(ns_);
        const double coulomb = 1.0 / (4.0 * kPi * kEpsilon0);
        std::vector<double> dip(n), alpha(n);
        for (std::size_t s = 0; s < n; ++s) {
            const TransportData& t = m.species[s].transport;
            sigma_.push_back(t.sigma);
            eps_.push_back(t.eps_k);
            geometry_.push_back(t.geometry);
            z_rot_.push_back(t.z_rot);
            dip[s] = t.dipole;
            alpha[s] = t.polarizability;
            delta_.push_back(0.5 * coulomb * t.dipole * t.dipole /
                             (t.eps_k * kBoltzmann * t.sigma * t.sigma * t.sigma));
        }
        sigma_jk_.assign(n * n, 0.0);
        eps_jk_.assign(n * n, 0.0);
        delta_jk_.assign(n * n, 0.0);
        for (std::size_t j = 0; j < n; ++j) {
            for (std::size_t k = 0; k < n; ++k) {
                double xi = 1.0;
                const bool pj = dip[j] > 0.0, pk = dip[k] > 0.0;
                if (pj != pk) {
                    const std::size_t p = pj ? j : k, q = pj ? k : j;   // p polar, q değil
                    const double an = alpha[q] / (sigma_[q] * sigma_[q] * sigma_[q]);
                    const double mu2 = coulomb * dip[p] * dip[p] /
                                       (eps_[p] * kBoltzmann * sigma_[p] * sigma_[p] * sigma_[p]);
                    xi = 1.0 + 0.25 * an * mu2 * std::sqrt(eps_[p] / eps_[q]);
                }
                const std::size_t a = j * n + k;
                eps_jk_[a] = xi * xi * std::sqrt(eps_[j] * eps_[k]);
                sigma_jk_[a] = 0.5 * (sigma_[j] + sigma_[k]) * std::pow(xi, -1.0 / 6.0);
                const double s3 = sigma_jk_[a] * sigma_jk_[a] * sigma_jk_[a];
                delta_jk_[a] = 0.5 * coulomb * dip[j] * dip[k] / (eps_jk_[a] * kBoltzmann * s3);
            }
        }
        // ln T'de Chebyshev düğümleri.
        constexpr int kPoints = 40;
        std::vector<double> T(kPoints), lt(kPoints);
        const double lo = std::log(thermo_->t_min()), hi = std::log(thermo_->t_max());
        for (int i = 0; i < kPoints; ++i) {
            const auto q = static_cast<std::size_t>(i);
            lt[q] = 0.5 * (lo + hi) - 0.5 * (hi - lo) * std::cos(kPi * (i + 0.5) / kPoints);
            T[q] = std::exp(lt[q]);
        }
        fit_mid_ = 0.5 * (lo + hi);
        fit_half_ = 0.5 * (hi - lo);
        std::vector<double> f(kPoints);
        double c[kFitTerms];
        fit_mu_.assign(n * kFitTerms, 0.0);
        fit_alpha_.assign(n * kFitTerms, 0.0);
        fit_factor_.assign(n * kFitTerms, 0.0);
        fit_inv_d_.assign(n * n * kFitTerms, 0.0);
        const auto store = [&](std::vector<double>& out, std::size_t base) {
            fit(lt, f, c);
            for (std::size_t t = 0; t < kFitTerms; ++t) {
                out[base + t * n] = c[t];
            }
        };
        for (int k = 0; k < ns_; ++k) {
            for (std::size_t i = 0; i < f.size(); ++i) {
                f[i] = std::sqrt(species_viscosity(k, T[i])) / std::pow(T[i], 0.25);
            }
            store(fit_mu_, static_cast<std::size_t>(k));
            std::vector<double> factor(f.size());
            for (std::size_t i = 0; i < f.size(); ++i) {
                conductivity_factors(k, T[i], f[i], factor[i]);
            }
            store(fit_alpha_, static_cast<std::size_t>(k));
            f = factor;
            store(fit_factor_, static_cast<std::size_t>(k));
            for (int j = 0; j < ns_; ++j) {
                for (std::size_t i = 0; i < f.size(); ++i) {
                    f[i] = T[i] * std::sqrt(T[i]) / binary_diffusion_p(j, k, T[i]);
                }
                store(fit_inv_d_, static_cast<std::size_t>(k) * n * kFitTerms +
                                      static_cast<std::size_t>(j));
            }
        }
        const double* const W = thermo_->weight();
        for (int k = 0; k < ns_; ++k) {
            for (int j = 0; j < ns_; ++j) {
                wilke_a_.push_back(std::pow(W[j] / W[k], 0.25));
                wilke_b_.push_back(1.0 / std::sqrt(8.0 * (1.0 + W[k] / W[j])));
            }
        }
    }

    // En küçük kareler (göreli ağırlıklı), t = (ln T − orta)/yarı ∈ [−1, 1].
    void fit(const std::vector<double>& x, const std::vector<double>& f, double* c) {
        double A[kFitTerms * kFitTerms] = {};
        for (int r = 0; r < kFitTerms; ++r) {
            c[r] = 0.0;
        }
        for (std::size_t i = 0; i < x.size(); ++i) {
            const double t = (x[i] - fit_mid_) / fit_half_, w = 1.0 / (f[i] * f[i]);
            double p[kFitTerms];
            p[0] = 1.0;
            for (int r = 1; r < kFitTerms; ++r) {
                p[r] = p[r - 1] * t;
            }
            for (int r = 0; r < kFitTerms; ++r) {
                for (int q = 0; q < kFitTerms; ++q) {
                    A[r * kFitTerms + q] += w * p[r] * p[q];
                }
                c[r] += w * p[r] * f[i];
            }
        }
        int pivot[kFitTerms];
        if (!lu_factor(A, kFitTerms, kFitTerms, pivot)) {
            throw MechanismError("taşınım uydurması tekil");
        }
        lu_solve(A, kFitTerms, kFitTerms, pivot, c);
        for (std::size_t i = 0; i < x.size(); ++i) {
            const double t = (x[i] - fit_mid_) / fit_half_;
            double v = 0.0;
            for (int r = kFitTerms - 1; r >= 0; --r) {
                v = v * t + c[r];
            }
            const double r = std::fabs(v / f[i] - 1.0);
            fit_error_ = std::max(fit_error_, r);
            if (!(r <= kMaxFitError)) {
                throw MechanismError("taşınım uydurma hatası %1'i aşıyor: " + std::to_string(r));
            }
        }
    }

    const Thermo* thermo_;
    int ns_ = 0;
    bool available_ = false;
    std::string missing_;
    double fit_error_ = 0.0;
    double fit_mid_ = 0.0, fit_half_ = 1.0;
    std::vector<double> sigma_, eps_, delta_, z_rot_;
    std::vector<int> geometry_;
    std::vector<double> sigma_jk_, eps_jk_, delta_jk_;
    std::vector<double> fit_mu_, fit_alpha_, fit_factor_, fit_inv_d_;   // [terim][tür] / [k][terim][j]
    std::vector<double> wilke_a_, wilke_b_;
};

}  // namespace hrma::native::chem
