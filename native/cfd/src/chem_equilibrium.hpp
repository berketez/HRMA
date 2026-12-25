// chem_equilibrium.hpp — kimyasal denge (ideal gaz, yalnız gaz fazı).
//
// Yöntem: öğe çarpanları + ln n_j düzeltmeli Newton (S. Gordon, B. J. McBride,
// NASA RP-1311 Part I (1994), Bölüm 2: (p,h) denklem 2.24, 2.26, 2.27; (p,s)
// 2.28; (v,e) 2.45-2.47; sönümleme 3.1-3.3). Bilinmeyenler: π_i, Δln n (yalnız
// sabit basınç), Δln T. Isıl veri ve standart hâl basıncı Thermo'dan gelir;
// aynı mekanizmanın kinetik denge noktasıyla tutarlıdır.
//
// Karışımda bulunmayan öğeyi içeren türler hesaba girmez. Yakınsama ölçütü
// RP-1311'den sıkıdır (düzeltmeler ≤ 1e-12, öğe artığı ≤ 1e-13).
// Yoğuşuk faz YOK: aşırı zengin karışımda kurum (grafit) çıkması gereken yerde
// sonuç gaz dengesidir; bu sınırlama çağırana aittir.
#pragma once

#include <cmath>
#include <cstddef>
#include <string>

#include "chem_mechanism.hpp"
#include "chem_thermo.hpp"
#include "fpe.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::chem {

enum class EquilibriumMode { tp = 0, hp = 1, sp = 2, ev = 3 };

struct EquilibriumState {
    double T = 0.0;       // K
    double p = 0.0;       // Pa
    double rho = 0.0;     // kg/m³
    double h = 0.0;       // J/kg
    double e = 0.0;       // J/kg
    double s = 0.0;       // J/(kg K)
    double W = 0.0;       // kg/kmol
    double cp_eq = 0.0;   // J/(kg K), dengede (bileşim kaymalı)
    double gamma_s = 0.0; // dengede izantropik üs (∂ln p/∂ln ρ)_s
    double a = 0.0;       // m/s, denge ses hızı
    int iterations = 0;
};

class Equilibrium {
public:
    explicit Equilibrium(const Thermo& thermo) : thermo_(&thermo) {}

    // Y0: öğe içeriğini veren bileşim. first: tp→T, hp→h, sp→s, ev→e.
    // second: tp/hp/sp → p (Pa), ev → ρ (kg/m³). Y çıkışı denge bileşimi.
    EquilibriumState solve(EquilibriumMode mode, double first, double second, const double* Y0,
                           double T_guess, double* Y) const {
        const int ns = thermo_->num_species(), ne = thermo_->num_elements();
        const double* const a = thermo_->atoms();
        const double* const iW = thermo_->inv_weight();
        if (!std::isfinite(first) || !(second > 0.0) || !(second <= 1.0e300)) {
            throw CompositionError("denge girdisi sonlu/pozitif değil");
        }
        const bool volume = mode == EquilibriumMode::ev;
        const bool fixed_T = mode == EquilibriumMode::tp;
        double b0[kMaxElements] = {};
        for (int s = 0; s < ns; ++s) {
            for (int e = 0; e < ne; ++e) {
                b0[e] += a[s * ne + e] * Y0[s] * iW[s];
            }
        }
        int el[kMaxElements], nel = 0;
        double b0_sum = 0.0;
        for (int e = 0; e < ne; ++e) {
            if (b0[e] > 0.0) {
                el[nel++] = e;
                b0_sum += b0[e];
            }
        }
        if (nel == 0 || !std::isfinite(b0_sum)) {
            throw CompositionError("denge: öğe içeriği boş ya da sonlu değil");
        }
        bool active[kMaxSpecies];
        int nact = 0;
        for (int s = 0; s < ns; ++s) {
            active[s] = true;
            for (int e = 0; e < ne; ++e) {
                if (a[s * ne + e] > 0.0 && !(b0[e] > 0.0)) {
                    active[s] = false;
                }
            }
            nact += active[s] ? 1 : 0;
        }
        // Başlangıç (RP-1311 §3.2): n = 0,1 kmol/kg, n_j = 0,1/NS; T = 3800 K. Mekanizmanın
        // geçerli aralığına ve verilen tahmine göre daraltılır.
        double T = fixed_T ? first : (T_guess > 0.0 ? T_guess : 3800.0);
        if (fixed_T) {
            thermo_->require_range(T);
        }
        T = std::fmin(std::fmax(T, thermo_->t_min()), thermo_->t_max());
        double ln_n = std::log(0.1);
        double ln_nj[kMaxSpecies], n[kMaxSpecies];
        for (int s = 0; s < ns; ++s) {
            ln_nj[s] = std::log(0.1 / nact);
            n[s] = active[s] ? 0.1 / nact : 0.0;
        }
        const double pref = thermo_->reference_pressure();
        double cp[kMaxSpecies], h[kMaxSpecies], sR[kMaxSpecies], mu[kMaxSpecies];
        bool converged = false;
        int it = 0;
        int at_limit = 0;
        for (; it < 500 && !converged; ++it) {
            thermo_->cp_h_s(T, cp, h, sR);
            const double ln_press = volume ? std::log(second * kRu * T / pref)
                                           : std::log(second / pref);
            double sum_n = 0.0;
            for (int s = 0; s < ns; ++s) {
                if (!active[s]) {
                    continue;
                }
                sum_n += n[s];
                mu[s] = h[s] - sR[s] + ln_nj[s] + ln_press - (volume ? 0.0 : ln_n);
            }
            // Sistem: [π (nel)] [Δln n] [Δln T]
            constexpr int kN = kMaxElements + 2;
            double A[kN * kN] = {};
            double x[kN] = {};
            const int in = volume ? -1 : nel;
            const int iT = fixed_T ? -1 : nel + (volume ? 0 : 1);
            const int m = nel + (volume ? 0 : 1) + (fixed_T ? 0 : 1);
            const double n_total = std::exp(ln_n);
            double b[kMaxElements] = {};
            for (int s = 0; s < ns; ++s) {
                if (!active[s]) {
                    continue;
                }
                const double ns_ = n[s];
                const double q = volume ? h[s] - 1.0 : h[s];       // U/RT ya da H/RT
                const double cq = volume ? cp[s] - 1.0 : cp[s];
                // Enerji satırının ağırlığı: hp → H, ev → U, sp → S.
                double z = q;
                if (mode == EquilibriumMode::sp) {
                    z = sR[s] - ln_nj[s] + ln_n - ln_press;
                }
                for (int i = 0; i < nel; ++i) {
                    const double ai = a[s * ne + el[i]] * ns_;
                    b[i] += ai;
                    for (int k = 0; k < nel; ++k) {
                        A[i * kN + k] += ai * a[s * ne + el[k]];
                    }
                    if (in >= 0) {
                        A[i * kN + in] += ai;
                        A[in * kN + i] += ai;
                    }
                    if (iT >= 0) {
                        A[i * kN + iT] += ai * q;
                        A[iT * kN + i] += ai * z;
                    }
                    x[i] += ai * mu[s];
                }
                if (in >= 0) {
                    x[in] += ns_ * mu[s];
                }
                if (iT >= 0) {
                    if (in >= 0) {
                        A[in * kN + iT] += ns_ * q;
                        A[iT * kN + in] += ns_ * z;
                    }
                    A[iT * kN + iT] += ns_ * (cq + z * q);
                    x[iT] += ns_ * z * mu[s];
                }
            }
            for (int i = 0; i < nel; ++i) {
                x[i] += b0[el[i]] - b[i];
            }
            if (in >= 0) {
                A[in * kN + in] = sum_n - n_total;
                x[in] += n_total - sum_n;
            }
            double energy_defect = 0.0;
            if (iT >= 0) {
                double total = 0.0, scale = 0.0;
                for (int s = 0; s < ns; ++s) {
                    if (!active[s]) {
                        continue;
                    }
                    double z = volume ? h[s] - 1.0 : h[s];
                    if (mode == EquilibriumMode::sp) {
                        z = sR[s] - ln_nj[s] + ln_n - ln_press;
                    }
                    total += n[s] * z;
                    scale += n[s] * std::fabs(z);
                }
                const double target =
                    mode == EquilibriumMode::sp ? first / kRu : first / (kRu * T);
                x[iT] += target - total;
                if (mode == EquilibriumMode::sp) {
                    x[iT] += n_total - sum_n;
                }
                energy_defect = std::fabs(target - total) / (scale + sum_n);
            }
            int pivot[kN];
            // Öğeler bağımlıysa (ör. yalnız H2O: H ve O oranı sabit) matris tekildir;
            // köşegene öğe satırında yuvarlama düzeyinde katkı yeterli.
            for (int i = 0; i < nel; ++i) {
                A[i * kN + i] *= 1.0 + 1.0e-14;
            }
            if (!lu_factor(A, m, kN, pivot)) {
                throw ConvergenceError("denge matrisi tekil (T = " + std::to_string(T) + " K)");
            }
            lu_solve(A, m, kN, pivot, x);
            const double dn = in >= 0 ? x[in] : 0.0;
            const double dT = iT >= 0 ? x[iT] : 0.0;
            double dln[kMaxSpecies];
            double biggest = 5.0 * std::fmax(std::fabs(dT), std::fabs(dn));
            double lambda2 = 1.0;
            double size = 0.0;
            const double ln_ref = volume ? std::log(sum_n) : ln_n;
            for (int s = 0; s < ns; ++s) {
                if (!active[s]) {
                    continue;
                }
                double d = dn - mu[s] + (volume ? h[s] - 1.0 : h[s]) * dT;
                for (int i = 0; i < nel; ++i) {
                    d += a[s * ne + el[i]] * x[i];
                }
                dln[s] = d;
                const double lx = ln_nj[s] - ln_ref;
                if (lx > -18.420681) {
                    biggest = std::fmax(biggest, std::fabs(d));
                } else if (d > 0.0) {
                    const double q = std::fmax(std::fabs(d - dn), 1.0e-300);
                    lambda2 = std::fmin(lambda2, std::fabs(-lx - 9.2103404) / q);
                }
                size = std::fmax(size, std::fabs(n[s] * d) / sum_n);
            }
            if (!(biggest <= 1.0e300)) {
                throw ConvergenceError("denge çözümü ıraksadı (T = " + std::to_string(T) + " K)");
            }
            // Bölen ≥ 2: koşullu 2/biggest yazımı fast yapısında biggest = 0 iken peşin
            // hesaplanıp sahte FE_DIVBYZERO kaldırıyordu (ölçüldü, 22 Ara 2026).
            double lambda = 2.0 / std::fmax(biggest, 2.0);
            lambda = std::fmin(lambda, lambda2);
            double defect = 0.0;
            for (int i = 0; i < nel; ++i) {
                defect = std::fmax(defect, std::fabs(b0[el[i]] - b[i]) / b0[el[i]]);
            }
            converged = size <= 1.0e-12 && std::fabs(dT) <= 1.0e-12 && std::fabs(dn) <= 1.0e-12 &&
                        defect <= 1.0e-13 * 10.0 && energy_defect <= 1.0e-12;
            for (int s = 0; s < ns; ++s) {
                if (active[s]) {
                    ln_nj[s] += lambda * dln[s];
                    n[s] = ln_nj[s] > -700.0 ? std::exp(ln_nj[s]) : 0.0;
                }
            }
            ln_n += lambda * dn;
            if (iT >= 0) {
                T *= std::exp(lambda * dT);
                if (T > thermo_->t_max() || T < thermo_->t_min()) {
                    T = T > thermo_->t_max() ? thermo_->t_max() : thermo_->t_min();
                    converged = false;
                    if (++at_limit > 60) {
                        throw TemperatureRangeError(
                            "denge sıcaklığı ısıl veri aralığının dışında kalıyor [" +
                            std::to_string(thermo_->t_min()) + ", " +
                            std::to_string(thermo_->t_max()) + "] K");
                    }
                }
            }
        }
        if (!converged) {
            throw ConvergenceError("denge çözümü 500 yinelemede yakınsamadı (T = " +
                                   std::to_string(T) + " K)");
        }
        EquilibriumState st;
        st.iterations = it;
        double sum = 0.0, sn = 0.0;
        for (int s = 0; s < ns; ++s) {
            Y[s] = active[s] ? n[s] / iW[s] : 0.0;
            sum += Y[s];
            sn += n[s];
        }
        // Σ(n_j W_j) = 1 kg; sapma öğe artığı düzeyindedir (≤ 1e-12).
        for (int s = 0; s < ns; ++s) {
            Y[s] /= sum;
            n[s] /= sum;
        }
        sn /= sum;
        thermo_->cp_h_s(T, cp, h, sR);
        st.T = T;
        st.W = 1.0 / sn;
        st.p = volume ? second * sn * kRu * T : second;
        st.rho = volume ? second : second / (sn * kRu * T);
        const double lp = std::log(st.p / pref);
        for (int s = 0; s < ns; ++s) {
            st.h += n[s] * h[s];
            if (n[s] > 0.0) {
                st.s += n[s] * (sR[s] - std::log(n[s] / sn) - lp);
            }
        }
        st.h *= kRu * T;
        st.s *= kRu;
        st.e = st.h - sn * kRu * T;
        derivatives(st, n, cp, h, sn, el, nel);
        return st;
    }

private:
    // Dengede cp, γ_s ve ses hızı (RP-1311 Part I, denklem 2.50-2.75: (∂ln V/∂ln T)_p,
    // (∂ln V/∂ln p)_T doğrusal sistemlerinden).
    void derivatives(EquilibriumState& st, const double* n, const double* cp, const double* h,
                     double sn, const int* el, int nel) const {
        const int ns = thermo_->num_species(), ne = thermo_->num_elements();
        const double* const a = thermo_->atoms();
        constexpr int kN = kMaxElements + 1;
        double A[kN * kN] = {}, xT[kN] = {}, xp[kN] = {};
        const int m = nel + 1;
        for (int s = 0; s < ns; ++s) {
            for (int i = 0; i < nel; ++i) {
                const double ai = a[s * ne + el[i]] * n[s];
                for (int k = 0; k < nel; ++k) {
                    A[i * kN + k] += ai * a[s * ne + el[k]];
                }
                A[i * kN + nel] += ai;
                A[nel * kN + i] += ai;
                xT[i] -= ai * h[s];
                xp[i] += ai;
            }
            xT[nel] -= n[s] * h[s];
            xp[nel] += n[s];
        }
        for (int i = 0; i < nel; ++i) {
            A[i * kN + i] *= 1.0 + 1.0e-14;
        }
        int pivot[kN];
        if (!lu_factor(A, m, kN, pivot)) {
            throw ConvergenceError("denge türev matrisi tekil");
        }
        lu_solve(A, m, kN, pivot, xT);
        lu_solve(A, m, kN, pivot, xp);
        const double dlnn_dlnT = xT[nel], dlnn_dlnp = xp[nel];
        double c = 0.0;
        for (int s = 0; s < ns; ++s) {
            double d = h[s] + dlnn_dlnT;
            for (int i = 0; i < nel; ++i) {
                d += a[s * ne + el[i]] * xT[i];
            }
            c += n[s] * (cp[s] + h[s] * d);
        }
        const double dlnV_dlnT = 1.0 + dlnn_dlnT;
        const double dlnV_dlnp = -1.0 + dlnn_dlnp;
        st.cp_eq = c * kRu;
        const double cv = st.cp_eq + sn * kRu * dlnV_dlnT * dlnV_dlnT / dlnV_dlnp;
        st.gamma_s = -(st.cp_eq / cv) / dlnV_dlnp;
        st.a = std::sqrt(st.gamma_s * st.p / st.rho);
    }

    const Thermo* thermo_;
};

}  // namespace hrma::native::chem
