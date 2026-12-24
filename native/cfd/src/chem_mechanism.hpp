// chem_mechanism.hpp — yanma kimyası: mekanizma verisi ve denetimi.
//
// Veri JSON'dan (hrma/chemistry/data/*.json) Python okuyucusuyla SI'ye çevrilir
// ve bağlama katmanında bu yapıya doldurulur. C++ tarafı dosya okumaz.
//
// Birimler: kmol, m, s, K, J. Hız sabitleri (kmol/m³)^(1−n)/s.
// Evrensel gaz sabiti: CODATA 2018 (SI 2019 tanımıyla kesin)
// R_u = N_A k_B = 8.31446261815324 J/(mol K).
//
// Boyut üst sınırı sabittir (kMaxSpecies): sıcak döngünün çalışma alanı
// yığında durur, bellek ayrılmaz. Mekanizma kurulduktan sonra DEĞİŞMEZ;
// bütün sıcak işlevler const ve iş parçacığı güvenlidir.
#pragma once

#include <array>
#include <cmath>
#include <cstddef>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include "fpe.hpp"
#include "span_checked.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::chem {

constexpr double kRu = 8314.46261815324;   // J/(kmol K)
constexpr double kPref = 1.0e5;            // Pa; varsayılan standart hâl (NASA: 1 bar)
constexpr int kMaxSpecies = 64;
constexpr int kMaxElements = 6;
constexpr int kMaxSides = 6;               // bir yandaki farklı tür sayısı
constexpr int kMaxRanges = 3;
constexpr double kNegativeTolerance = 1.0e-12;  // SOZLESME_YANMA.md: yuvarlama düzeyi negatif Y

// Adlı istisna ailesi (fail-closed). Hepsi ValueError/RuntimeError'a çevrilir.
struct ChemError : std::runtime_error {
    using std::runtime_error::runtime_error;
};
struct MechanismError : ChemError {
    using ChemError::ChemError;
};
struct TemperatureRangeError : ChemError {
    using ChemError::ChemError;
};
struct CompositionError : ChemError {
    using ChemError::ChemError;
};
struct ConvergenceError : ChemError {
    using ChemError::ChemError;
};
struct TransportDataError : ChemError {
    using ChemError::ChemError;
};

// Isıl çokterim: NASA-9 biçimi; NASA-7 bunun a1 = a2 = 0 özel hâlidir.
//   cp/R  = a1/T² + a2/T + a3 + a4 T + a5 T² + a6 T³ + a7 T⁴
//   h/RT  = −a1/T² + a2 lnT/T + a3 + a4 T/2 + a5 T²/3 + a6 T³/4 + a7 T⁴/5 + b1/T
//   s°/R  = −a1/(2T²) − a2/T + a3 lnT + a4 T + a5 T²/2 + a6 T³/3 + a7 T⁴/4 + b2
// Kaynak: McBride, Zehe, Gordon, NASA/TP-2002-211556 (2002), denklem 1-3.
struct ThermoData {
    int ranges = 0;
    std::array<double, kMaxRanges + 1> limits{};               // K, artan
    std::array<std::array<double, 9>, kMaxRanges> coeff{};     // a1..a7, b1, b2
};

struct TransportData {
    bool present = false;
    int geometry = 0;         // 0 atom, 1 doğrusal, 2 doğrusal olmayan
    double sigma = 0.0;       // m (Lennard-Jones çapı)
    double eps_k = 0.0;       // K (kuyu derinliği / k_B)
    double dipole = 0.0;      // C m
    double polarizability = 0.0;  // m³
    double z_rot = 0.0;       // 298 K'de dönme gevşeme sayısı
};

struct SpeciesData {
    std::string name;
    double weight = 0.0;                           // kg/kmol
    std::array<double, kMaxElements> atoms{};      // öğe başına atom sayısı
    ThermoData thermo;
    TransportData transport;
};

struct Arrhenius {
    double A = 0.0;   // SI (kmol, m³, s)
    double b = 0.0;
    double Ta = 0.0;  // K
};

enum class ReactionType { elementary = 0, three_body = 1, falloff = 2 };

struct ReactionData {
    std::string equation;
    ReactionType type = ReactionType::elementary;
    bool reversible = true;
    std::vector<std::pair<int, double>> reactants;
    std::vector<std::pair<int, double>> products;
    std::vector<std::pair<int, double>> orders;   // boş: kütle etkisi yasası
    Arrhenius rate;                               // falloff'ta yüksek basınç sınırı
    Arrhenius low;
    int troe = 0;                                 // 0 Lindemann, 3 ya da 4 parametre
    std::array<double, 4> troe_parameters{};      // A, T3, T1, T2
    double default_efficiency = 1.0;
    std::vector<std::pair<int, double>> efficiencies;
    double pressure_exponent = 0.0;               // k *= (p / p_ref)^m
    double pressure_reference = kPref;
};

struct MechanismData {
    // Isıl verinin standart hâl basıncı. GRI-Mech (CHEMKIN) geleneği 1 atm;
    // NASA/TP-2002-211556 1 bar. Denge sabitinde Δν ≠ 0 iken görünür.
    double reference_pressure = kPref;
    std::vector<std::string> elements;
    std::vector<double> element_weights;
    std::vector<SpeciesData> species;
    std::vector<ReactionData> reactions;
};

inline void check_arrhenius(const Arrhenius& k, const std::string& eq) {
    if (!(std::isfinite(k.A) && k.A > 0.0 && std::isfinite(k.b) && std::isfinite(k.Ta))) {
        throw MechanismError("Arrhenius katsayısı geçersiz: " + eq);
    }
}

// Kurulum denetimi: boyut, sonluluk, öğe ve kütle dengesi, ısıl aralık sırası.
inline void check_mechanism(const MechanismData& m) {
    const int ns = static_cast<int>(m.species.size());
    const int ne = static_cast<int>(m.elements.size());
    if (ns < 1 || ns > kMaxSpecies) {
        throw MechanismError("tür sayısı 1.." + std::to_string(kMaxSpecies) + " olmalı; gelen " +
                             std::to_string(ns));
    }
    if (ne < 1 || ne > kMaxElements || m.element_weights.size() != m.elements.size()) {
        throw MechanismError("öğe sayısı ya da öğe kütlesi dizisi geçersiz");
    }
    if (!(m.reference_pressure > 0.0) || !std::isfinite(m.reference_pressure)) {
        throw MechanismError("standart hâl basıncı pozitif olmalı");
    }
    for (const SpeciesData& s : m.species) {
        double w = 0.0;
        for (int e = 0; e < ne; ++e) {
            const double n = s.atoms[static_cast<std::size_t>(e)];
            if (!(n >= 0.0) || !std::isfinite(n)) {
                throw MechanismError("atom sayısı geçersiz: " + s.name);
            }
            w += n * m.element_weights[static_cast<std::size_t>(e)];
        }
        if (!(w > 0.0) || std::fabs(w - s.weight) > 1e-12 * w) {
            throw MechanismError("mol kütlesi öğe toplamıyla uyuşmuyor: " + s.name);
        }
        const ThermoData& t = s.thermo;
        if (t.ranges < 1 || t.ranges > kMaxRanges) {
            throw MechanismError("ısıl aralık sayısı geçersiz: " + s.name);
        }
        for (int r = 0; r < t.ranges; ++r) {
            const auto k = static_cast<std::size_t>(r);
            if (!(t.limits[k] > 0.0) || !(t.limits[k + 1] > t.limits[k])) {
                throw MechanismError("ısıl aralık sınırları artan değil: " + s.name);
            }
            for (const double c : t.coeff[k]) {
                if (!std::isfinite(c)) {
                    throw MechanismError("ısıl katsayı sonlu değil: " + s.name);
                }
            }
        }
    }
    for (const ReactionData& r : m.reactions) {
        if (r.reactants.empty() || r.products.empty() || r.reactants.size() > kMaxSides ||
            r.products.size() > kMaxSides || r.orders.size() > kMaxSides) {
            throw MechanismError("tepkime yanı boş ya da fazla uzun: " + r.equation);
        }
        const auto check_side = [&](const std::vector<std::pair<int, double>>& v, bool positive) {
            for (const auto& [s, n] : v) {
                if (s < 0 || s >= ns || !std::isfinite(n) || (positive && !(n > 0.0))) {
                    throw MechanismError("tür dizini ya da katsayı geçersiz: " + r.equation);
                }
            }
        };
        check_side(r.reactants, true);
        check_side(r.products, true);
        check_side(r.efficiencies, false);
        for (const auto& [s, n] : r.orders) {
            if (s < 0 || s >= ns || !(n > 0.0) || !std::isfinite(n)) {
                throw MechanismError("tepkime mertebesi pozitif olmalı: " + r.equation);
            }
        }
        for (int e = 0; e < ne; ++e) {
            double d = 0.0, size = 0.0;
            for (const auto& [s, n] : r.reactants) {
                d -= n * m.species[static_cast<std::size_t>(s)].atoms[static_cast<std::size_t>(e)];
            }
            for (const auto& [s, n] : r.products) {
                const double a =
                    n * m.species[static_cast<std::size_t>(s)].atoms[static_cast<std::size_t>(e)];
                d += a;
                size += a;
            }
            if (std::fabs(d) > 1e-12 * (1.0 + size)) {
                throw MechanismError("öğe dengesi tutmuyor (" +
                                     m.elements[static_cast<std::size_t>(e)] + "): " + r.equation);
            }
        }
        if (r.reversible && !r.orders.empty()) {
            throw MechanismError("açık mertebeli tepkime tersinmez olmalı: " + r.equation);
        }
        if (r.pressure_exponent != 0.0 && !(r.pressure_reference > 0.0)) {
            throw MechanismError("başvuru basıncı pozitif olmalı: " + r.equation);
        }
        check_arrhenius(r.rate, r.equation);
        if (r.type == ReactionType::falloff) {
            check_arrhenius(r.low, r.equation);
            if (r.troe != 0 && r.troe != 3 && r.troe != 4) {
                throw MechanismError("Troe parametre sayısı 0, 3 ya da 4 olmalı: " + r.equation);
            }
        }
    }
}

// Yoğun kısmi pivotlu LU (satır öncelikli, n×n, satır adımı `stride`).
// Dönüş: tekil ise false.
inline bool lu_factor(double* a, int n, int stride, int* pivot) noexcept {
    for (int k = 0; k < n; ++k) {
        int p = k;
        double big = std::fabs(a[k * stride + k]);
        for (int i = k + 1; i < n; ++i) {
            const double v = std::fabs(a[i * stride + k]);
            if (v > big) {
                big = v;
                p = i;
            }
        }
        if (!(big > 0.0) || !(big <= 1.0e300)) {
            return false;
        }
        pivot[k] = p;
        if (p != k) {
            for (int j = 0; j < n; ++j) {
                const double t = a[k * stride + j];
                a[k * stride + j] = a[p * stride + j];
                a[p * stride + j] = t;
            }
        }
        const double inv = 1.0 / a[k * stride + k];
        const double* const rk = a + k * stride;
        for (int i = k + 1; i < n; ++i) {
            double* const ri = a + i * stride;
            if (ri[k] == 0.0) {
                continue;
            }
            const double f = ri[k] * inv;
            ri[k] = f;
            for (int j = k + 1; j < n; ++j) {
                ri[j] -= f * rk[j];
            }
        }
    }
    return true;
}

inline void lu_solve(const double* a, int n, int stride, const int* pivot, double* b) noexcept {
    for (int k = 0; k < n; ++k) {
        const int p = pivot[k];
        if (p != k) {
            const double t = b[k];
            b[k] = b[p];
            b[p] = t;
        }
    }
    for (int i = 1; i < n; ++i) {
        const double* const ri = a + i * stride;
        double s = b[i];
        for (int j = 0; j < i; ++j) {
            s -= ri[j] * b[j];
        }
        b[i] = s;
    }
    for (int i = n - 1; i >= 0; --i) {
        const double* const ri = a + i * stride;
        double s = b[i];
        for (int j = i + 1; j < n; ++j) {
            s -= ri[j] * b[j];
        }
        b[i] = s / ri[i];
    }
}

}  // namespace hrma::native::chem
