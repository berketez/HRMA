// chem_thermo.hpp — ideal gaz karışımının ısıl özellikleri (SOZLESME_YANMA.md `Gas`).
//
// Çokterimler ve kaynak: chem_mechanism.hpp (NASA-9; NASA-7 özel hâl).
// Türlerin aralık sınırları (Tmid) farklıdır; bütün sınırlar birleştirilip
// "dilim"lere ayrılır ve her dilim için bütün türlerin katsayıları bitişik
// (SoA) saklanır: sıcak döngüde tür başına dallanma yok.
// Dilim sınırında (T = Tmid) alt aralık kullanılır (Cantera ile aynı).
//
// Geçerlilik: karışım, türlerin aralıklarının KESİŞİMİNDE tanımlıdır;
// dışı TemperatureRangeError. Uzatma (extrapolation) yapılmaz.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <string>
#include <utility>
#include <vector>

#include "chem_mechanism.hpp"
#include "fpe.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::chem {

class Thermo {
public:
    explicit Thermo(const MechanismData& m) {
        check_mechanism(m);
        ns_ = static_cast<int>(m.species.size());
        ne_ = static_cast<int>(m.elements.size());
        stride_ = (ns_ + 1) / 2 * 2;
        pref_ = m.reference_pressure;
        elements_ = m.elements;
        element_weight_ = m.element_weights;
        t_min_ = 0.0;
        t_max_ = 1.0e300;
        for (const SpeciesData& s : m.species) {
            names_.push_back(s.name);
            weight_.push_back(s.weight);
            inv_weight_.push_back(1.0 / s.weight);
            gas_constant_.push_back(kRu / s.weight);
            for (int e = 0; e < ne_; ++e) {
                atoms_.push_back(s.atoms[static_cast<std::size_t>(e)]);
            }
            const auto n = static_cast<std::size_t>(s.thermo.ranges);
            t_min_ = std::max(t_min_, s.thermo.limits[0]);
            t_max_ = std::min(t_max_, s.thermo.limits[n]);
            for (std::size_t k = 1; k < n; ++k) {
                breaks_.push_back(s.thermo.limits[k]);
            }
        }
        if (!(t_max_ > t_min_)) {
            throw MechanismError("türlerin ısıl aralıkları kesişmiyor");
        }
        std::sort(breaks_.begin(), breaks_.end());
        breaks_.erase(std::unique(breaks_.begin(), breaks_.end()), breaks_.end());
        const std::size_t segments = breaks_.size() + 1;
        table_.assign(segments * 9 * static_cast<std::size_t>(stride_), 0.0);
        for (std::size_t g = 0; g < segments; ++g) {
            // Dilimin temsilî sıcaklığı: üst sınırı (alt aralık kuralı) ya da sonsuz.
            const double upper = g < breaks_.size() ? breaks_[g] : 1.0e300;
            for (int s = 0; s < ns_; ++s) {
                const ThermoData& t = m.species[static_cast<std::size_t>(s)].thermo;
                int r = 0;
                while (r + 1 < t.ranges && upper > t.limits[static_cast<std::size_t>(r) + 1]) {
                    ++r;
                }
                for (std::size_t c = 0; c < 9; ++c) {
                    table_[(g * 9 + c) * static_cast<std::size_t>(stride_) +
                           static_cast<std::size_t>(s)] = t.coeff[static_cast<std::size_t>(r)][c];
                }
            }
        }
    }

    int num_species() const noexcept { return ns_; }
    int num_elements() const noexcept { return ne_; }
    const char* species_name(int s) const { return names_.at(static_cast<std::size_t>(s)).c_str(); }
    const std::string& element_name(int e) const { return elements_.at(static_cast<std::size_t>(e)); }
    double t_min() const noexcept { return t_min_; }
    double t_max() const noexcept { return t_max_; }
    double reference_pressure() const noexcept { return pref_; }
    const double* weight() const noexcept { return weight_.data(); }              // kg/kmol
    const double* inv_weight() const noexcept { return inv_weight_.data(); }
    const double* species_gas_constant() const noexcept { return gas_constant_.data(); }
    const double* atoms() const noexcept { return atoms_.data(); }                // [s*ne + e]
    const double* element_weight() const noexcept { return element_weight_.data(); }

    bool in_range(double T) const noexcept { return T >= t_min_ && T <= t_max_; }
    void require_range(double T) const {
        if (!in_range(T)) {
            throw TemperatureRangeError("sıcaklık ısıl veri aralığının dışında: T = " +
                                        std::to_string(T) + " K, aralık [" + std::to_string(t_min_) +
                                        ", " + std::to_string(t_max_) + "] K");
        }
    }

    // Boyutsuz tür özellikleri: cp/R ve h/(RT). T aralıkta olmalı (denetlenmez).
    void cp_h(double T, double* cp_R, double* h_RT) const noexcept {
        const double iT = 1.0 / T, iT2 = iT * iT, lnT_T = std::log(T) * iT;
        const double T2 = T * T, T3 = T2 * T, T4 = T2 * T2;
        const double *a1, *a2, *a3, *a4, *a5, *a6, *a7, *b1, *b2;
        select(T, a1, a2, a3, a4, a5, a6, a7, b1, b2);
        for (int s = 0; s < ns_; ++s) {
            cp_R[s] = a1[s] * iT2 + a2[s] * iT + a3[s] + a4[s] * T + a5[s] * T2 + a6[s] * T3 +
                      a7[s] * T4;
            h_RT[s] = -a1[s] * iT2 + a2[s] * lnT_T + a3[s] + a4[s] * (T * 0.5) +
                      a5[s] * (T2 * kThird) + a6[s] * (T3 * 0.25) + a7[s] * (T4 * 0.2) + b1[s] * iT;
        }
    }

    // cp/R, h/(RT), s°/R (standart hâl basıncında).
    void cp_h_s(double T, double* cp_R, double* h_RT, double* s_R) const noexcept {
        const double iT = 1.0 / T, iT2 = iT * iT, lnT = std::log(T), lnT_T = lnT * iT;
        const double T2 = T * T, T3 = T2 * T, T4 = T2 * T2;
        const double *a1, *a2, *a3, *a4, *a5, *a6, *a7, *b1, *b2;
        select(T, a1, a2, a3, a4, a5, a6, a7, b1, b2);
        for (int s = 0; s < ns_; ++s) {
            cp_R[s] = a1[s] * iT2 + a2[s] * iT + a3[s] + a4[s] * T + a5[s] * T2 + a6[s] * T3 +
                      a7[s] * T4;
            h_RT[s] = -a1[s] * iT2 + a2[s] * lnT_T + a3[s] + a4[s] * (T * 0.5) +
                      a5[s] * (T2 * kThird) + a6[s] * (T3 * 0.25) + a7[s] * (T4 * 0.2) + b1[s] * iT;
            s_R[s] = -a1[s] * (0.5 * iT2) - a2[s] * iT + a3[s] * lnT + a4[s] * T +
                     a5[s] * (T2 * 0.5) + a6[s] * (T3 * kThird) + a7[s] * (T4 * 0.25) + b2[s];
        }
    }

    // Karışım iç enerjisi (J/kg) ve cv (J/(kg K)); ΣY = 1 varsayılmaz.
    void energy_cv(double T, const double* Y, double& e, double& cv) const noexcept {
        double cp_R[kMaxSpecies], h_RT[kMaxSpecies];
        cp_h(T, cp_R, h_RT);
        const double* const R = gas_constant_.data();
        double se = 0.0, sc = 0.0;
        for (int s = 0; s < ns_; ++s) {
            const double w = Y[s] * R[s];
            se += w * (h_RT[s] - 1.0);
            sc += w * (cp_R[s] - 1.0);
        }
        e = se * T;
        cv = sc;
    }

    // Sabit bileşimde e(T) = e çözümü (Newton + ikiye bölme). Dönüş: false ⇒ aralık dışı
    // ya da yakınsamadı (integratör adımı reddeder); istisna atan sürüm aşağıda.
    //
    // NASA çokterimlerinin aralık sınırında (1000 K) h'de küçük bir SIÇRAMA vardır
    // (veri uydurmasından; ölçüm: tests/chemistry/test_thermo_kinetics.py). e tam bu
    // sıçramanın içine düşerse kök yoktur; ayraç 1e-12·T'ye inince sınır sıcaklığı kabul edilir.
    bool try_temperature(double e, const double* Y, double T_guess, double& T) const noexcept {
        double t = T_guess;
        if (!(t > t_min_)) {
            t = t_min_;
        } else if (t > t_max_) {
            t = t_max_;
        }
        double lo = t_min_, hi = t_max_;
        bool lo_seen = false, hi_seen = false;
        for (int it = 0; it < 200; ++it) {
            double ei, cv;
            energy_cv(t, Y, ei, cv);
            const double r = e - ei;
            if (!(cv > 0.0) || !(std::fabs(r) <= 1.0e300)) {
                return false;
            }
            const double dT = r / cv;
            // Newton karesel yakınsar: |dT| ≤ 1e-7 T ise düzeltilmiş değerin hatası ~1e-14 T.
            // Adım bir çokterim sınırını geçiyorsa bir yineleme daha yapılır.
            if (std::fabs(dT) <= 1.0e-7 * t && segment(t) == segment(t + dT)) {
                T = t + dT;
                return in_range(T) || std::fabs(dT) <= 1.0e-12 * t;
            }
            if (r > 0.0) {
                if (t >= t_max_) {
                    return false;
                }
                lo = t;
                lo_seen = true;
            } else {
                if (t <= t_min_) {
                    return false;
                }
                hi = t;
                hi_seen = true;
            }
            if (lo_seen && hi_seen && hi - lo <= 1.0e-12 * t) {
                T = t;
                return true;
            }
            double next = t + dT;
            if (next >= hi) {
                next = hi_seen ? 0.5 * (lo + hi) : hi;
            } else if (next <= lo) {
                next = lo_seen ? 0.5 * (lo + hi) : lo;
            }
            t = next;
        }
        return false;
    }

    // --- SOZLESME_YANMA.md `Gas` arayüzü -----------------------------------
    double gas_constant(const double* Y) const {
        double r = 0.0;
        for (int s = 0; s < ns_; ++s) {
            r += Y[s] * gas_constant_[static_cast<std::size_t>(s)];
        }
        return finite(r, "gas_constant");
    }
    double cp(double T, const double* Y) const {
        require_range(T);
        double cp_R[kMaxSpecies], h_RT[kMaxSpecies];
        cp_h(T, cp_R, h_RT);
        return finite(mix(Y, cp_R), "cp");
    }
    double enthalpy(double T, const double* Y) const {
        require_range(T);
        double cp_R[kMaxSpecies], h_RT[kMaxSpecies];
        cp_h(T, cp_R, h_RT);
        return finite(mix(Y, h_RT) * T, "enthalpy");
    }
    double enthalpy_species(int s, double T) const {
        if (s < 0 || s >= ns_) {
            throw CompositionError("tür dizini aralık dışında: " + std::to_string(s));
        }
        require_range(T);
        double cp_R[kMaxSpecies], h_RT[kMaxSpecies];
        cp_h(T, cp_R, h_RT);
        return h_RT[s] * gas_constant_[static_cast<std::size_t>(s)] * T;
    }
    double temperature_from_energy(double e, const double* Y, double T_guess) const {
        double T = 0.0;
        if (!std::isfinite(e) || !try_temperature(e, Y, T_guess, T)) {
            throw TemperatureRangeError(
                "iç enerjiye karşılık gelen sıcaklık bulunamadı (e = " + std::to_string(e) +
                " J/kg; geçerli aralık [" + std::to_string(t_min_) + ", " + std::to_string(t_max_) +
                "] K)");
        }
        return T;
    }

    // Bileşim denetimi: sonlu, ≥ −1e-12, |ΣY − 1| ≤ tol. Yuvarlama düzeyi negatifler
    // sıfırlanır; dönüş sıfırlanan tür sayısı.
    int sanitize_composition(double* Y, double sum_tolerance = 1.0e-8) const {
        double sum = 0.0;
        int zeroed = 0;
        for (int s = 0; s < ns_; ++s) {
            const double y = Y[s];
            if (!std::isfinite(y) || y < -kNegativeTolerance || y > 1.0 + sum_tolerance) {
                throw CompositionError("kütle kesri geçersiz: " + names_[static_cast<std::size_t>(s)] +
                                       " = " + std::to_string(y));
            }
            if (y < 0.0) {
                Y[s] = 0.0;
                ++zeroed;
            }
            sum += Y[s];
        }
        if (!(std::fabs(sum - 1.0) <= sum_tolerance)) {
            throw CompositionError("ΣY = 1 değil: " + std::to_string(sum));
        }
        return zeroed;
    }

private:
    static constexpr double kThird = 1.0 / 3.0;

    std::size_t segment(double T) const noexcept {
        std::size_t g = 0;
        while (g < breaks_.size() && T > breaks_[g]) {
            ++g;
        }
        return g;
    }
    double mix(const double* Y, const double* q) const noexcept {
        double r = 0.0;
        const double* const R = gas_constant_.data();
        for (int s = 0; s < ns_; ++s) {
            r += Y[s] * R[s] * q[s];
        }
        return r;
    }
    static double finite(double v, const char* what) {
        if (!std::isfinite(v)) {
            throw CompositionError(std::string("sonlu olmayan karışım özelliği: ") + what);
        }
        return v;
    }
    void select(double T, const double*& a1, const double*& a2, const double*& a3,
                const double*& a4, const double*& a5, const double*& a6, const double*& a7,
                const double*& b1, const double*& b2) const noexcept {
        const std::size_t g = segment(T);
        const double* const p = table_.data() + g * 9 * static_cast<std::size_t>(stride_);
        a1 = p;
        a2 = p + stride_;
        a3 = p + 2 * stride_;
        a4 = p + 3 * stride_;
        a5 = p + 4 * stride_;
        a6 = p + 5 * stride_;
        a7 = p + 6 * stride_;
        b1 = p + 7 * stride_;
        b2 = p + 8 * stride_;
    }

    int ns_ = 0;
    int ne_ = 0;
    int stride_ = 0;
    double pref_ = kPref;
    double t_min_ = 0.0;
    double t_max_ = 0.0;
    std::vector<std::string> names_;
    std::vector<std::string> elements_;
    std::vector<double> element_weight_;
    std::vector<double> weight_, inv_weight_, gas_constant_;
    std::vector<double> atoms_;
    std::vector<double> breaks_;
    std::vector<double> table_;
};

}  // namespace hrma::native::chem
