// rx_testgas.hpp — SINAMA gazı ve tepkimesi (SOZLESME_YANMA.md arayüzü).
//
// Gerçek yakıt/oksitleyici verisi DEĞİLDİR: sabit ya da sıcaklıkla DOĞRUSAL
// c_p'li türler, sabit Prandtl ve Schmidt sayıları, tek adımlı Arrhenius. Bütün sayılar çağırandan gelir;
// bu dosyada fiziksel katsayı yoktur. Gerçek kimya: chem_*.hpp (KİMYA kulvarı).
//
//   c_p,s(T) = c_0 + c_1 θ,  h_s(T) = Δh_f,s + c_0 θ + ½ c_1 θ²,  θ = T − T_ref,
//   e = h − R T;  c_1 = 0 varsayılan (sabit c_p)
//   μ = μ_0 (T/T_μ)^n,  λ = μ c_p/Pr,  D_s = μ/(ρ Sc_s)
//   ω = A Π_s (ρ Y_s)^{a_s} exp(−T_a/T)   [kg yakıt/(m³ s)],  ẇ_s = ν_s ω
//   ν_s: 1 kg yakıt başına kütle katsayısı (yakıtta −1), Σν_s = 0.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdio>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include "fpe.hpp"
#include "rx_state.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::rx {

class ConstCpGas {
public:
    struct Species {
        std::string name;
        double R = 0.0;      // J/(kg K)
        double cp = 0.0;     // J/(kg K)
        double hf = 0.0;     // J/kg, T_ref'te
        double Sc = 1.0;     // D_s = μ/(ρ Sc_s)
        double cp1 = 0.0;    // J/(kg K²): c_p'nin sıcaklık eğimi
    };
    struct Transport {
        double mu0 = 0.0;    // Pa s
        double T_mu = 300.0; // K
        double n = 0.0;      // kuvvet
        double Pr = 1.0;
    };

    ConstCpGas(std::vector<Species> species, Transport transport, double T_ref, double T_min,
               double T_max)
        : sp_(std::move(species)), tr_(transport), T_ref_(T_ref), T_min_(T_min), T_max_(T_max) {
        const auto fail = [](const std::string& t) {
            throw std::invalid_argument("HRMA sınama gazı: " + t);
        };
        if (sp_.empty() || sp_.size() > static_cast<std::size_t>(kMaxSpecies)) {
            fail("tür sayısı 1.." + std::to_string(kMaxSpecies) + " olmalı");
        }
        for (const Species& s : sp_) {
            linear_ = linear_ || s.cp1 != 0.0;
            if (!(std::isfinite(s.R) && std::isfinite(s.cp) && std::isfinite(s.hf) &&
                  std::isfinite(s.Sc) && std::isfinite(s.cp1)) || !(s.cp1 >= 0.0) || !(s.R > 0.0) || !(s.cp > s.R) || !(s.Sc > 0.0)) {
                fail("tür '" + s.name + "': R > 0, cp > R, cp1 ≥ 0, Sc > 0 ve sonlu değerler gerekir");
            }
        }
        if (!(std::isfinite(tr_.mu0) && std::isfinite(tr_.T_mu) && std::isfinite(tr_.n) &&
              std::isfinite(tr_.Pr)) || !(tr_.mu0 >= 0.0) || !(tr_.T_mu > 0.0) ||
            !(tr_.Pr > 0.0)) {
            fail("taşınım: mu0 ≥ 0, T_mu > 0, Pr > 0 gerekir");
        }
        if (!(std::isfinite(T_ref) && std::isfinite(T_min) && std::isfinite(T_max)) ||
            !(T_min > 0.0) || !(T_max > T_min)) {
            fail("0 < T_min < T_max gerekir");
        }
    }

    int num_species() const noexcept { return static_cast<int>(sp_.size()); }
    const char* species_name(int s) const { return sp_.at(static_cast<std::size_t>(s)).name.c_str(); }

    double gas_constant(const double* Y) const noexcept {
        double r = 0.0;
        for (std::size_t s = 0; s < sp_.size(); ++s) r += Y[s] * sp_[s].R;
        return r;
    }
    double cp(double T, const double* Y) const noexcept {
        double c = 0.0;
        for (std::size_t s = 0; s < sp_.size(); ++s) c += Y[s] * sp_[s].cp;
        return linear_ ? c + slope(Y) * (T - T_ref_) : c;
    }
    double enthalpy_species(int s, double T) const noexcept {
        const Species& q = sp_[static_cast<std::size_t>(s)];
        const double t = T - T_ref_;
        return q.hf + q.cp * t + 0.5 * q.cp1 * t * t;
    }
    double enthalpy(double T, const double* Y) const noexcept {
        if (!linear_) return offset(Y) + cp(T, Y) * T;
        double h = 0.0;
        for (std::size_t s = 0; s < sp_.size(); ++s) h += Y[s] * enthalpy_species(static_cast<int>(s), T);
        return h;
    }
    double temperature_from_energy(double e, const double* Y, double /*T_guess*/) const {
        const double R = gas_constant(Y);
        const double cv = cp(T_ref_, Y) - R;  // T_ref'teki değer
        double T = 0.0;
        if (!linear_) {
            T = (e - offset(Y)) / cv;
        } else {  // ½ c_1 θ² + c_v θ = e + R T_ref − Δh_f (artı kök, yuvarlamaya dayanıklı biçim)
            double c = e + R * T_ref_;
            for (std::size_t s = 0; s < sp_.size(); ++s) c -= Y[s] * sp_[s].hf;
            const double disc = cv * cv + 2.0 * slope(Y) * c;
            T = disc > 0.0 ? T_ref_ + 2.0 * c / (cv + std::sqrt(disc)) : std::nan("");
        }
        if (!std::isfinite(T) || T < T_min_ || T > T_max_) {
            char text[160];
            std::snprintf(text, sizeof(text),
                          "HRMA sınama gazı: sıcaklık aralık dışı: T=%.6g K [%.6g, %.6g]", T,
                          T_min_, T_max_);
            throw NonPhysicalState(text);
        }
        return T;
    }
    void transport(double T, double p, const double* Y, double& mu, double& lambda,
                   double* D) const noexcept {
        mu = tr_.n == 0.0 ? tr_.mu0 : tr_.mu0 * std::pow(T / tr_.T_mu, tr_.n);
        lambda = mu * cp(T, Y) / tr_.Pr;
        const double rho = p / (gas_constant(Y) * T);
        for (std::size_t s = 0; s < sp_.size(); ++s) D[s] = mu / (rho * sp_[s].Sc);
    }

private:
    // h = offset(Y) + c_p T
    double offset(const double* Y) const noexcept {
        double h = 0.0;
        for (std::size_t s = 0; s < sp_.size(); ++s) h += Y[s] * (sp_[s].hf - sp_[s].cp * T_ref_);
        return h;
    }

    double slope(const double* Y) const noexcept {
        double c = 0.0;
        for (std::size_t s = 0; s < sp_.size(); ++s) c += Y[s] * sp_[s].cp1;
        return c;
    }

    std::vector<Species> sp_;
    bool linear_ = false;
    Transport tr_;
    double T_ref_, T_min_, T_max_;
};

// Tepkimesiz akış (arayüzü sağlar, işi yok).
class NoReaction {
public:
    void production_rates(double, double, const double*, double*) const noexcept {}
    int advance(double, double, double*, double&, double) const noexcept { return 0; }
};

// Tek adımlı Arrhenius. Sabit hacim ve iç enerjide bileşim TEK ilerleme
// değişkenine iner: Y = Y⁰ + ν ξ, ξ ∈ [0, ξ_max]. Σν = 0 ve öğe korunumu
// doğrusal olduğu için ξ'nin sayısal hatasından bağımsızdır.
//
// Tümleyici: ode23s'in Rosenbrock çifti (Shampine & Reichelt, SIAM J. Sci.
// Comput. 18(1), 1997, 1–22: d = 1/(2+√2), e32 = 6+√2; L-kararlı 2. mertebe,
// 3. mertebe hata kestirimi) — kaynak doğrulanmadı (katsayılar bellekten;
// mertebesi testte ölçülür).
class OneStepArrhenius {
public:
    struct Config {
        std::vector<double> nu;      // kütle katsayıları (yakıt −1)
        std::vector<double> order;   // a_s: 0 ya da ≥ 1
        double A = 0.0;
        double Ta = 0.0;             // K
        double rtol = 1e-6;          // ξ'nin göreli hatası (ölçek: ξ_max)
        int max_steps = 100000;
    };

    OneStepArrhenius(const ConstCpGas* gas, Config c) : gas_(gas), c_(std::move(c)) {
        const auto fail = [](const char* t) {
            throw std::invalid_argument(std::string("HRMA tek adımlı tepkime: ") + t);
        };
        const auto ns = static_cast<std::size_t>(gas->num_species());
        if (c_.nu.size() != ns || c_.order.size() != ns) fail("nu ve order tür sayısında olmalı");
        double sum = 0.0, scale = 0.0;
        for (std::size_t s = 0; s < ns; ++s) {
            if (!std::isfinite(c_.nu[s]) || !std::isfinite(c_.order[s])) fail("sonlu olmalı");
            if (c_.order[s] != 0.0 && !(c_.order[s] >= 1.0)) fail("mertebe 0 ya da ≥ 1 olmalı");
            if (c_.order[s] != 0.0 && !(c_.nu[s] < 0.0)) fail("mertebeli tür tüketilmeli (nu < 0)");
            if (c_.nu[s] < 0.0 && c_.order[s] == 0.0) fail("tüketilen türün mertebesi ≥ 1 olmalı");
            sum += c_.nu[s];
            scale = std::max(scale, std::fabs(c_.nu[s]));
        }
        if (!(scale > 0.0) || std::fabs(sum) > 1e-14 * scale) fail("Σ nu = 0 olmalı (kütle)");
        if (!std::isfinite(c_.A) || !std::isfinite(c_.Ta) || !(c_.A >= 0.0) || !(c_.Ta >= 0.0))
            fail("A ≥ 0 ve Ta ≥ 0 olmalı");
        if (!std::isfinite(c_.rtol) || !(c_.rtol > 0.0) || c_.max_steps < 1) fail("rtol, max_steps");
    }

    void production_rates(double rho, double T, const double* Y, double* wdot) const noexcept {
        const double w = omega(rho, T, Y);
        for (std::size_t s = 0; s < c_.nu.size(); ++s) wdot[s] = c_.nu[s] * w;
    }

    int advance(double rho, double e, double* Y, double& T, double dt) const {
        const std::size_t ns = c_.nu.size();
        double y0[kMaxSpecies];
        double xi_max = -1.0;
        for (std::size_t s = 0; s < ns; ++s) {
            y0[s] = Y[s];
            if (c_.nu[s] < 0.0) {
                const double limit = Y[s] / -c_.nu[s];
                xi_max = xi_max < 0.0 || limit < xi_max ? limit : xi_max;
            }
        }
        // Kalan yakıt 1e-30'un altındaysa (çift duyarlıkta hiçbir şeyi değiştirmez)
        // tepkime ilerletilmez; durum olduğu gibi kalır.
        if (!(xi_max > 1e-30) || !(dt > 0.0) || c_.A == 0.0) return 0;
        // Hız, fiziksel aralığa izdüşürülen ξ'de değerlendirilir: reddedilecek
        // bir deneme adımı [0, ξ_max] dışına düşebilir (hata denetimi eler).
        const auto rate = [&](double at, double& temp) {
            const double xi = at > 0.0 ? (at < xi_max ? at : xi_max) : 0.0;
            double y[kMaxSpecies];
            for (std::size_t s = 0; s < ns; ++s) {
                const double v = y0[s] + c_.nu[s] * xi;
                y[s] = v > 0.0 ? v : 0.0;  // yuvarlama
            }
            temp = gas_->temperature_from_energy(e, y, T);
            return omega(rho, temp, y) / rho;
        };
        const double d = 1.0 / (2.0 + std::sqrt(2.0));
        const double e32 = 6.0 + std::sqrt(2.0);
        const double tol = c_.rtol * xi_max;
        double t = 0.0, xi = 0.0, temp = T;
        double f0 = rate(xi, temp);
        if (f0 * dt <= 1e-30 * xi_max) return 0;  // donmuş: değişim çift duyarlığın altında
        double h = std::min(dt, 0.1 * xi_max / f0);
        int steps = 0;
        while (t < dt) {
            if (++steps > c_.max_steps) {
                char text[384];  // en uzun ileti 269 bayt (GCC -Wformat-truncation)
                std::snprintf(text, sizeof(text),
                              "HRMA tek adımlı tepkime: iç adım sınırı aşıldı (rho=%.17g, e=%.17g, "
                              "T=%.17g, dt=%.6g, xi_max=%.17g, xi=%.17g, t=%.17g, h=%.6g)",
                              rho, e, T, dt, xi_max, xi, t, h);
                throw ChemistryError(text);
            }
            if (h > dt - t) h = dt - t;
            double dummy = 0.0;
            const double dx = xi < 0.5 * xi_max ? 1e-7 * xi_max : -1e-7 * xi_max;
            const double J = (rate(xi + dx, dummy) - f0) / dx;
            double W = 1.0 - h * d * J;
            if (!(W > 0.1)) {  // artan hızda (J > 0) kararlılık için adımı küçült
                h = 0.5 / (d * J);
                W = 0.5;
            }
            const double k1 = f0 / W;
            const double f1 = rate(xi + 0.5 * h * k1, dummy);
            const double k2 = (f1 - k1) / W + k1;
            double trial = xi + h * k2;
            const double f2 = rate(trial, temp);
            const double k3 = (f2 - e32 * (k2 - f1) - 2.0 * (k1 - f0)) / W;
            const double err = std::fabs(h / 6.0 * (k1 - 2.0 * k2 + k3)) / tol;
            if (err <= 1.0) {
                t = (h >= dt - t) ? dt : t + h;
                xi = trial > xi_max ? xi_max : (trial > 0.0 ? trial : 0.0);
                f0 = xi == trial ? f2 : rate(xi, temp);
            }
            const double grow = err > 1e-6 ? 0.8 * std::pow(err, -1.0 / 3.0) : 5.0;
            h *= std::min(5.0, std::max(0.2, grow));
        }
        for (std::size_t s = 0; s < ns; ++s) {
            const double v = y0[s] + c_.nu[s] * xi;
            Y[s] = v > 0.0 ? v : 0.0;  // ξ = ξ_max'ta sınırlayıcı türün yuvarlaması
        }
        T = gas_->temperature_from_energy(e, Y, T);
        return steps;
    }

private:
    double omega(double rho, double T, const double* Y) const noexcept {
        double w = c_.A;
        for (std::size_t s = 0; s < c_.order.size(); ++s) {
            const double a = c_.order[s];
            if (a == 0.0) continue;
            const double conc = rho * Y[s];
            if (!(conc > 0.0)) return 0.0;
            w *= a == 1.0 ? conc : std::pow(conc, a);
        }
        const double arg = c_.Ta / T;
        return arg > 700.0 ? 0.0 : w * std::exp(-arg);
    }

    const ConstCpGas* gas_;
    Config c_;
};

}  // namespace hrma::native::rx
