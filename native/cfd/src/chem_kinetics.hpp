// chem_kinetics.hpp — tepkime hızları ve analitik Jacobian.
//
// Tepkime r için  q = β (k_f Π C^ν' − k_r Π C^ν''),  k_f = A T^b exp(−Ta/T):
//   * temel                β = 1
//   * üçüncü cisim         β = M_r = Σ ε_s C_s
//   * düşüş (falloff)      β = Pr/(1+Pr) F,  Pr = k_0 M_r / k_∞
//       Lindemann F = 1;  Troe:
//       log10 F = log10 Fc / {1 + [(log10 Pr + c)/(n − 0.14 (log10 Pr + c))]²}
//       c = −0.4 − 0.67 log10 Fc,  n = 0.75 − 1.27 log10 Fc
//       Fc = (1−a) e^{−T/T3} + a e^{−T/T1} + e^{−T2/T}
//       Kaynak: R. G. Gilbert, K. Luther, J. Troe, Ber. Bunsenges. Phys. Chem.
//       87 (1983) 169-177; biçim: CHEMKIN (R. J. Kee vd., Sandia SAND96-8216).
//   * geri hız k_r = k_f / K_c,  K_c = exp(−ΔG°/RT) (p°/(R_u T))^Δν.
//   * açık mertebeli küresel adım (tersinmez): q = k_f (p/p_ref)^m Π C^n.
//
// KÜÇÜK DERİŞİM DÜZENLİLEŞTİRMESİ (yalnız mertebesi 1'den küçük küresel adımlar):
// C^n'in türevi C → 0'da sonsuzdur ve sonlu zamanda negatife geçirir. C <
// kOrderCutoff altında C^n yerine aynı değerden geçen doğru C·C_s^{n−1}
// kullanılır. Eşik 1e-10 kmol/m³ (1 bar, 3000 K'de mol kesri 2,5e-8).
//
// Çalışma alanı `KineticsWork` çağıranındır (yığın); sınıf const ve paylaşılır.
#pragma once

#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <string>
#include <utility>
#include <vector>

#include "chem_mechanism.hpp"
#include "chem_thermo.hpp"
#include "fpe.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::chem {

constexpr int kMaxReactions = 512;
constexpr int kMaxOrder = 4;             // kütle etkisi yasasında bir yanın toplam mertebesi
constexpr double kOrderCutoff = 1.0e-10;  // kmol/m³
constexpr double kExpLimit = 700.0;

// Yerinde vektör üstel. |x| > 700 kırpılır; x > 700 görülürse false döner
// (hız sabiti temsil edilemez ⇒ çağıran adlı hataya çevirir). Alt taşma
// (x < −700) 1e-304 düzeyinde sıfır sayılır.
// Yöntem: x = n ln2 + r, |r| ≤ ln2/2, e^r 13. dereceden Taylor (kesme < 1e-17);
// ln2 iki parçaya bölünmüş (fdlibm e_exp.c sabitleri).
inline bool vexp(double* x, int n) noexcept {
    constexpr double kShift = 6755399441055744.0;  // 1.5·2^52
    constexpr double kInvLn2 = 1.44269504088896338700e+00;
    constexpr double kLn2Hi = 6.93147180369123816490e-01;
    constexpr double kLn2Lo = 1.90821492927058770002e-10;
    double worst = 0.0;
    for (int i = 0; i < n; ++i) {
        const double raw = x[i];
        worst = raw > worst ? raw : worst;
        double v = raw > kExpLimit ? kExpLimit : raw;
        v = v < -kExpLimit ? -kExpLimit : v;
        const double t = v * kInvLn2 + kShift;
        const double m = t - kShift;
        const double r = (v - m * kLn2Hi) - m * kLn2Lo;
        double p = 1.0 / 6227020800.0;
        p = p * r + 1.0 / 479001600.0;
        p = p * r + 1.0 / 39916800.0;
        p = p * r + 1.0 / 3628800.0;
        p = p * r + 1.0 / 362880.0;
        p = p * r + 1.0 / 40320.0;
        p = p * r + 1.0 / 5040.0;
        p = p * r + 1.0 / 720.0;
        p = p * r + 1.0 / 120.0;
        p = p * r + 1.0 / 24.0;
        p = p * r + 1.0 / 6.0;
        p = p * r + 0.5;
        p = p * r + 1.0;
        p = p * r + 1.0;
        std::uint64_t bits;
        std::memcpy(&bits, &t, sizeof bits);
        bits = (bits + 1023u) << 52;
        double scale;
        std::memcpy(&scale, &bits, sizeof scale);
        x[i] = p * scale;
    }
    return worst <= kExpLimit;
}

struct KineticsWork {
    double cp_R[kMaxSpecies], h_RT[kMaxSpecies], s_R[kMaxSpecies], g_RT[kMaxSpecies];
    double C[kMaxSpecies];                       // kmol/m³
    double omega[kMaxSpecies];                   // kmol/(m³ s)
    double domega_dT[kMaxSpecies];               // kmol/(m³ s K), sabit C
    double domega_dC[kMaxSpecies * kMaxSpecies]; // 1/s, [s*ns + j]
    double common[kMaxSpecies];
    double k[6 * kMaxReactions];                 // k_f | k_r | düşüş terimleri (üstel öncesi: ln)
};

class Kinetics {
public:
    Kinetics(const MechanismData& m, const Thermo& thermo) : thermo_(&thermo) {
        const int ns = thermo.num_species();
        nr_ = static_cast<int>(m.reactions.size());
        if (nr_ > kMaxReactions) {
            throw MechanismError("tepkime sayısı üst sınırı aşıyor: " + std::to_string(nr_));
        }
        for (const ReactionData& r : m.reactions) {
            Reaction q;
            q.type = r.type;
            q.reversible = r.reversible;
            q.global = !r.orders.empty();
            q.pressure_exponent = r.pressure_exponent;
            q.ln_pressure_reference = std::log(r.pressure_reference);
            ln_A_.push_back(std::log(r.rate.A));
            b_.push_back(r.rate.b);
            Ta_.push_back(r.rate.Ta);
            if (q.global) {
                q.ord_n = static_cast<int>(r.orders.size());
                for (int i = 0; i < q.ord_n; ++i) {
                    const auto k = static_cast<std::size_t>(i);
                    q.ord_s[k] = r.orders[k].first;
                    q.ord_v[k] = r.orders[k].second;
                }
            } else {
                q.nf = expand(r.reactants, q.f, r.equation);
            }
            if (r.reversible) {
                q.nr = expand(r.products, q.r, r.equation);
                q.rev = static_cast<int>(rev_.size());
                rev_.push_back(static_cast<int>(reactions_.size()));
            }
            // Net katsayılar.
            std::vector<double> nu(static_cast<std::size_t>(ns), 0.0);
            for (const auto& [s, n] : r.reactants) {
                nu[static_cast<std::size_t>(s)] -= n;
            }
            for (const auto& [s, n] : r.products) {
                nu[static_cast<std::size_t>(s)] += n;
            }
            q.net_begin = static_cast<int>(net_s_.size());
            for (int s = 0; s < ns; ++s) {
                const double v = nu[static_cast<std::size_t>(s)];
                if (v != 0.0) {
                    net_s_.push_back(s);
                    net_v_.push_back(v);
                    q.dn += v;
                }
            }
            q.net_end = static_cast<int>(net_s_.size());
            if (r.type != ReactionType::elementary) {
                q.eff_default = r.default_efficiency;
                q.eff_begin = static_cast<int>(eff_s_.size());
                for (const auto& [s, e] : r.efficiencies) {
                    eff_s_.push_back(s);
                    eff_v_.push_back(e - r.default_efficiency);
                }
                q.eff_end = static_cast<int>(eff_s_.size());
            }
            if (r.type == ReactionType::falloff) {
                q.low = static_cast<int>(low_ln_A_.size());
                low_.push_back(static_cast<int>(reactions_.size()));
                low_ln_A_.push_back(std::log(r.low.A));
                low_b_.push_back(r.low.b);
                low_Ta_.push_back(r.low.Ta);
                q.troe = r.troe;
                if (r.troe != 0) {
                    q.troe_a = r.troe_parameters[0];
                    if (!(std::fabs(r.troe_parameters[1]) > 1e-30) ||
                        !(std::fabs(r.troe_parameters[2]) > 1e-30)) {
                        throw MechanismError("Troe T3/T1 sıfır olamaz: " + r.equation);
                    }
                    q.troe_iT3 = 1.0 / r.troe_parameters[1];
                    q.troe_iT1 = 1.0 / r.troe_parameters[2];
                    q.troe_T2 = r.troe_parameters[3];
                }
            }
            reactions_.push_back(q);
        }
    }

    int num_reactions() const noexcept { return nr_; }

    // omega (ve istenirse türevler) hesaplanır. w.C dolu olmalı. T aralıkta olmalı.
    // progress != nullptr ise tepkime başına net, ileri ve geri hız yazılır.
    template <bool WithJacobian>
    bool evaluate(double T, KineticsWork& w, double* progress = nullptr) const noexcept {
        const int ns = thermo_->num_species();
        thermo_->cp_h_s(T, w.cp_R, w.h_RT, w.s_R);
        for (int s = 0; s < ns; ++s) {
            w.g_RT[s] = w.h_RT[s] - w.s_R[s];
        }
        const double iT = 1.0 / T, lnT = std::log(T);
        const double lnC0 = std::log(thermo_->reference_pressure() / (kRu * T));
        double* const kf = w.k;
        double* const kr = w.k + nr_;
        const int nrev = static_cast<int>(rev_.size());
        const int nlow = static_cast<int>(low_.size());
        // [k_0/k_∞ | e^{−T/T3} | e^{−T/T1} | e^{−T2/T}], her biri nlow uzunlukta.
        double* const fall = kr + nrev;
        {
            const double* const a = ln_A_.data();
            const double* const b = b_.data();
            const double* const e = Ta_.data();
            for (int r = 0; r < nr_; ++r) {
                kf[r] = a[r] + b[r] * lnT - e[r] * iT;
            }
        }
        for (int i = 0; i < nrev; ++i) {
            const int r = rev_[static_cast<std::size_t>(i)];
            const Reaction& q = reactions_[static_cast<std::size_t>(r)];
            double dg = 0.0;
            for (int k = q.net_begin; k < q.net_end; ++k) {
                dg += net_v_[static_cast<std::size_t>(k)] *
                      w.g_RT[net_s_[static_cast<std::size_t>(k)]];
            }
            kr[i] = kf[r] + dg - q.dn * lnC0;
        }
        double ln_k0_over_kinf[kMaxReactions];
        for (int i = 0; i < nlow; ++i) {
            const auto k = static_cast<std::size_t>(i);
            ln_k0_over_kinf[i] = low_ln_A_[k] + low_b_[k] * lnT - low_Ta_[k] * iT - kf[low_[k]];
            const Reaction& q = reactions_[static_cast<std::size_t>(low_[k])];
            fall[i] = ln_k0_over_kinf[i];
            fall[nlow + i] = -T * q.troe_iT3;
            fall[2 * nlow + i] = -T * q.troe_iT1;
            fall[3 * nlow + i] = -q.troe_T2 * iT;
        }
        if (!vexp(w.k, nr_ + nrev + 4 * nlow)) {
            return false;
        }
        double total = 0.0;
        for (int s = 0; s < ns; ++s) {
            total += w.C[s];
            w.omega[s] = 0.0;
        }
        if constexpr (WithJacobian) {
            for (int s = 0; s < ns; ++s) {
                w.domega_dT[s] = 0.0;
                w.common[s] = 0.0;
            }
            for (int i = 0; i < ns * ns; ++i) {
                w.domega_dC[i] = 0.0;
            }
        }
        for (int r = 0; r < nr_; ++r) {
            const Reaction& q = reactions_[static_cast<std::size_t>(r)];
            // --- üçüncü cisim / düşüş çarpanı ---
            double beta = 1.0, dbeta_dM = 0.0, dbeta_dT = 0.0;
            if (q.type != ReactionType::elementary) {
                double M = q.eff_default * total;
                for (int k = q.eff_begin; k < q.eff_end; ++k) {
                    M += eff_v_[static_cast<std::size_t>(k)] * w.C[eff_s_[static_cast<std::size_t>(k)]];
                }
                if (q.type == ReactionType::three_body) {
                    beta = M;
                    dbeta_dM = 1.0;
                } else {
                    falloff<WithJacobian>(q, fall + q.low, nlow, iT, M, ln_k0_over_kinf[q.low],
                                          Ta_[static_cast<std::size_t>(r)],
                                          b_[static_cast<std::size_t>(r)], beta, dbeta_dM,
                                          dbeta_dT);
                }
            }
            // --- ileri ve geri hız (β hariç) ---
            double rf = kf[r], rr = 0.0;
            double ord_dC[kMaxSides];
            if (q.global) {
                if (q.pressure_exponent != 0.0) {
                    rf *= total > 0.0 ? std::exp(q.pressure_exponent *
                                                 (std::log(total * kRu * T) -
                                                  q.ln_pressure_reference))
                                      : 0.0;
                }
                double value[kMaxSides];
                for (int i = 0; i < q.ord_n; ++i) {
                    order_factor(w.C[q.ord_s[static_cast<std::size_t>(i)]],
                                 q.ord_v[static_cast<std::size_t>(i)], value[i], ord_dC[i]);
                }
                for (int i = 0; i < q.ord_n; ++i) {
                    for (int j = 0; j < q.ord_n; ++j) {
                        if (j != i) {
                            ord_dC[i] *= value[j];
                        }
                    }
                    ord_dC[i] *= rf;
                }
                for (int i = 0; i < q.ord_n; ++i) {
                    rf *= value[i];
                }
            } else {
                for (int i = 0; i < q.nf; ++i) {
                    rf *= w.C[q.f[static_cast<std::size_t>(i)]];
                }
            }
            if (q.reversible) {
                rr = kr[q.rev];
                for (int i = 0; i < q.nr; ++i) {
                    rr *= w.C[q.r[static_cast<std::size_t>(i)]];
                }
            }
            const double net = rf - rr;
            const double rate = beta * net;
            for (int k = q.net_begin; k < q.net_end; ++k) {
                w.omega[net_s_[static_cast<std::size_t>(k)]] +=
                    net_v_[static_cast<std::size_t>(k)] * rate;
            }
            if (progress != nullptr) {
                progress[3 * r] = rate;
                progress[3 * r + 1] = beta * rf;
                progress[3 * r + 2] = beta * rr;
            }
            if constexpr (WithJacobian) {
                const double dlnkf =
                    (b_[static_cast<std::size_t>(r)] + Ta_[static_cast<std::size_t>(r)] * iT) * iT;
                double dqdT = beta * rf * dlnkf + dbeta_dT * net;
                if (q.reversible) {
                    double dh = 0.0;
                    for (int k = q.net_begin; k < q.net_end; ++k) {
                        dh += net_v_[static_cast<std::size_t>(k)] *
                              w.h_RT[net_s_[static_cast<std::size_t>(k)]];
                    }
                    dqdT -= beta * rr * (dlnkf - (dh - q.dn) * iT);
                }
                double all = dbeta_dM * net * q.eff_default;
                if (q.pressure_exponent != 0.0) {
                    dqdT += rate * q.pressure_exponent * iT;
                    all += rate * q.pressure_exponent / (total > 0.0 ? total : 1.0);
                }
                for (int k = q.net_begin; k < q.net_end; ++k) {
                    const int s = net_s_[static_cast<std::size_t>(k)];
                    const double v = net_v_[static_cast<std::size_t>(k)];
                    w.domega_dT[s] += v * dqdT;
                    w.common[s] += v * all;
                }
                const double dM = dbeta_dM * net;
                for (int k = q.eff_begin; k < q.eff_end; ++k) {
                    add_column(w, ns, q, eff_s_[static_cast<std::size_t>(k)],
                               dM * eff_v_[static_cast<std::size_t>(k)]);
                }
                if (q.global) {
                    for (int i = 0; i < q.ord_n; ++i) {
                        add_column(w, ns, q, q.ord_s[static_cast<std::size_t>(i)],
                                   beta * ord_dC[i]);
                    }
                } else {
                    add_products(w, ns, q, q.f, q.nf, beta * kf[r]);
                }
                if (q.reversible) {
                    add_products(w, ns, q, q.r, q.nr, -beta * kr[q.rev]);
                }
            }
        }
        if constexpr (WithJacobian) {
            for (int s = 0; s < ns; ++s) {
                const double c = w.common[s];
                if (c != 0.0) {
                    double* const row = w.domega_dC + s * ns;
                    for (int j = 0; j < ns; ++j) {
                        row[j] += c;
                    }
                }
            }
        }
        return true;
    }

private:
    struct Reaction {
        ReactionType type = ReactionType::elementary;
        bool reversible = false;
        bool global = false;
        int nf = 0, nr = 0, rev = -1, low = -1, troe = 0, ord_n = 0;
        int net_begin = 0, net_end = 0, eff_begin = 0, eff_end = 0;
        std::array<int, kMaxOrder> f{};
        std::array<int, kMaxOrder> r{};
        std::array<int, kMaxSides> ord_s{};
        std::array<double, kMaxSides> ord_v{};
        double dn = 0.0;
        double eff_default = 0.0;
        double pressure_exponent = 0.0, ln_pressure_reference = 0.0;
        double troe_a = 0.0, troe_iT3 = 0.0, troe_iT1 = 0.0, troe_T2 = 0.0;
    };

    static int expand(const std::vector<std::pair<int, double>>& side,
                      std::array<int, kMaxOrder>& out, const std::string& eq) {
        int n = 0;
        for (const auto& [s, v] : side) {
            const int c = static_cast<int>(v);
            if (static_cast<double>(c) != v || n + c > kMaxOrder) {
                throw MechanismError(
                    "kütle etkisi yasası tam sayı katsayı ve toplam mertebe ≤ 4 ister: " + eq);
            }
            for (int i = 0; i < c; ++i) {
                out[static_cast<std::size_t>(n++)] = s;
            }
        }
        return n;
    }

    static void order_factor(double C, double n, double& value, double& derivative) noexcept {
        if (n < 1.0 && C < kOrderCutoff) {
            derivative = std::pow(kOrderCutoff, n - 1.0);
            value = C * derivative;
        } else if (n == 1.0) {
            value = C;
            derivative = 1.0;
        } else if (C > 0.0) {
            value = std::pow(C, n);
            derivative = n * value / C;
        } else {
            value = 0.0;
            derivative = 0.0;
        }
    }

    void add_column(KineticsWork& w, int ns, const Reaction& q, int j, double v) const noexcept {
        for (int k = q.net_begin; k < q.net_end; ++k) {
            w.domega_dC[net_s_[static_cast<std::size_t>(k)] * ns + j] +=
                net_v_[static_cast<std::size_t>(k)] * v;
        }
    }
    void add_products(KineticsWork& w, int ns, const Reaction& q,
                      const std::array<int, kMaxOrder>& idx, int n, double k) const noexcept {
        for (int i = 0; i < n; ++i) {
            double v = k;
            for (int j = 0; j < n; ++j) {
                if (j != i) {
                    v *= w.C[idx[static_cast<std::size_t>(j)]];
                }
            }
            add_column(w, ns, q, idx[static_cast<std::size_t>(i)], v);
        }
    }

    template <bool WithJacobian>
    void falloff(const Reaction& q, const double* fall, int nlow, double iT, double M,
                 double ln_ratio, double Ta_inf, double b_inf, double& beta, double& dbeta_dM,
                 double& dbeta_dT) const noexcept {
        if (!(M > 0.0)) {
            // M ≤ 0 yalnız deneme durumlarında; β = (k0/k∞) M doğrusal ucu.
            beta = fall[0] * M;
            dbeta_dM = fall[0];
            dbeta_dT = 0.0;
            return;
        }
        const double pr = fall[0] * M;
        const double lind = pr / (1.0 + pr);
        double F = 1.0, dlnF_dlnPr = 0.0, dlnF_dT_fc = 0.0;
        if (q.troe != 0) {
            constexpr double kLn10 = 2.302585092994045684;
            const double ln_pr = ln_ratio + std::log(M);
            const double e3 = (1.0 - q.troe_a) * fall[nlow];
            const double e1 = q.troe_a * fall[2 * nlow];
            const double e2 = q.troe == 4 ? fall[3 * nlow] : 0.0;
            double fc = e3 + e1 + e2;
            fc = fc > 1.0e-300 ? fc : 1.0e-300;
            const double L = std::log(fc) / kLn10;
            const double c = -0.4 - 0.67 * L, n = 0.75 - 1.27 * L;
            const double x = ln_pr / kLn10 + c;
            const double den = n - 0.14 * x;
            const double u = x / den;
            const double s = 1.0 / (1.0 + u * u);
            F = std::exp(kLn10 * L * s);
            if constexpr (WithJacobian) {
                const double g = -2.0 * L * u * s * s / (den * den);
                dlnF_dlnPr = g * n;
                const double dfc = -e3 * q.troe_iT3 - e1 * q.troe_iT1 + e2 * q.troe_T2 * iT * iT;
                dlnF_dT_fc = (s + g * (-0.67 * n + 1.27 * x)) * dfc / fc;
            }
        }
        beta = lind * F;
        if constexpr (WithJacobian) {
            const auto k = static_cast<std::size_t>(q.low);
            const double dln = 1.0 / (1.0 + pr) + dlnF_dlnPr;
            const double dlnPr_dT = ((low_b_[k] + low_Ta_[k] * iT) - (b_inf + Ta_inf * iT)) * iT;
            dbeta_dM = beta * dln / M;
            dbeta_dT = beta * (dln * dlnPr_dT + dlnF_dT_fc);
        }
    }

    const Thermo* thermo_;
    int nr_ = 0;
    std::vector<Reaction> reactions_;
    std::vector<double> ln_A_, b_, Ta_;
    std::vector<double> low_ln_A_, low_b_, low_Ta_;
    std::vector<int> rev_, low_;
    std::vector<int> net_s_, eff_s_;
    std::vector<double> net_v_, eff_v_;
};

}  // namespace hrma::native::chem
