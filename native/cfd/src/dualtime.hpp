// dualtime.hpp — ikili zaman adımının ayarları, iç ölçütü ve adım raporu.
//
// Her fiziksel adımda çözülen denklem
//     R*(U) = R(U) − [c₀U + c₁Uⁿ + c₂Uⁿ⁻¹]/Δt = 0          (bdf2.hpp)
// sözde zaman τ ile yürütülür; bir iç yineleme (Newton)
//     [1/Δτ + c₀/Δt − ∂R/∂U] δ = R*(U)
// Δτ yerel sözde adımdır, yalnız iç yinelemede vardır ve kökü değiştirmez
// (Jameson, AIAA 91-1596; künye bilgisi, metin okunmadı: kaynak doğrulanmadı).
//
// İÇ ÖLÇÜT BÜTÜN DENKLEMLERDE: kütle, üç momentum, enerji ve (varsa) SA ayrı ayrı
// `drop` onluk düşmelidir. Yalnız bir iki denkleme bakan ölçüt (FUN3D'nin
// `legacy_temp_err_checks` varsayılanı gibi, CFD-S B-21) öteki denklemlerin
// yakınsamadığını gizler. Dayanak adım başındaki ‖R*(Uⁿ)‖'dir; ilk tahmin
// ekstrapolasyonla iyileşse de dayanak değişmez.
// Yuvarlama tabanı: normu 1e-13·(c₀L/(a₀Δt) + 1) altına inen denklem düşüşten
// muaftır (düzlemsel akışta dik momentum zaten ~1e-17'dir); raporda sayılır.
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <limits>
#include <stdexcept>
#include <string>
#include <vector>

#include "fpe.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::unsteady {

inline constexpr std::size_t kMaxEquations = 6;
using EquationNorms = std::array<double, kMaxEquations>;

// ALGORİTMA AYARLARI (kökü değiştirmezler). Varsayılanların ölçümü:
// docs/scofield/raw/OH/V310/cfd3b-zaman/OLCUM.md.
struct DualTimeSettings {
    double drop = 2.0;               // gereken düşüş, onluk
    double truncation_factor = 0.1;  // ayrıca ‖R*‖ ≤ katsayı·τ (kesme hatası); 0: kapalı
    double drop_limit = 4.0;         // τ'nun isteyebileceği en çok düşüş, onluk
    double roundoff = 1.0e-13;       // taban çarpanı (başlık notu)
    int max_iterations = 30;         // iç yineleme (Newton) sınırı
    // İlk tahmin: 0 Uⁿ, 1 doğrusal, 2 parabolik ekstrapolasyon. ÖLÇÜLDÜ (yan yük
    // vakasının kaba ağı, Δt 2,5 µs): adım başına kalıntı çağrısı 17,3 / 7,3 / 9,8;
    // parabol önceki adımların iç artığını da büyütür.
    int predictor = 1;
    double pseudo_cfl = 0.0;         // 0: Δτ = ∞ (tam Newton)
    double pseudo_cut = 0.1;
    double pseudo_growth = 10.0;
    double pseudo_floor = 1.0e-2;
    double forcing_max = 0.1;        // GMRES bağıl hedefinin sınırları
    double forcing_min = 1.0e-2;
    double max_relative_change = 0.3;
    int line_search_steps = 3;
    int max_backtracks = 3;
    int precond_cycles = 1;
    int refactor_every = 1;          // önkoşul kaç iç yinelemede bir kurulur
    double freeze_after = 0.0;       // > 0: bu kadar onluk düşüşten sonra sınırlayıcı dondurulur
    int freeze_rounds = 5;

    void validate() const {
        const auto fin = [](double v) { return std::isfinite(v); };
        const bool ok =
            fin(drop) && drop > 0.0 && fin(drop_limit) && drop_limit > 0.0 &&
            fin(truncation_factor) && truncation_factor >= 0.0 &&
            fin(roundoff) && roundoff >= 0.0 && max_iterations >= 1 && predictor >= 0 &&
            predictor <= 2 && fin(pseudo_cfl) && pseudo_cfl >= 0.0 && fin(pseudo_cut) &&
            pseudo_cut > 0.0 && pseudo_cut < 1.0 && fin(pseudo_growth) && pseudo_growth >= 1.0 &&
            fin(pseudo_floor) && pseudo_floor > 0.0 && fin(forcing_max) && forcing_max < 1.0 &&
            fin(forcing_min) && forcing_min > 0.0 && forcing_min <= forcing_max &&
            fin(max_relative_change) && max_relative_change > 0.0 && max_relative_change < 1.0 &&
            line_search_steps >= 0 && max_backtracks >= 0 && precond_cycles >= 1 &&
            refactor_every >= 1 && fin(freeze_after) && freeze_after >= 0.0 && freeze_rounds >= 1;
        if (!ok) {
            throw std::invalid_argument("HRMA zamana bağlı: ikili zaman ayarı aralık dışı");
        }
    }
};

// Denklem başına hedef ve hüküm.
class InnerCriterion {
public:
    InnerCriterion(std::size_t equations, double drop, double drop_limit, double floor,
                   const EquationNorms& start)
        : count_(equations), floor_(floor), start_(start) {
        const double f = std::pow(10.0, -drop);
        const double g = std::pow(10.0, -std::max(drop, drop_limit));
        for (std::size_t q = 0; q < count_; ++q) {
            target_[q] = f * start_[q];
            least_[q] = g * start_[q];
        }
    }

    double floor() const noexcept { return floor_; }
    const EquationNorms& start() const noexcept { return start_; }
    // Kesme hatası da istenirse hedef küçülür (hiç büyümez); alt sınırı `drop_limit`:
    // durağanlaşan akışta τ → 0'dır ve adım boşuna yuvarlamaya kadar çözülürdü.
    double goal(std::size_t q, double truncation) const noexcept {
        double g = target_[q];
        if (std::isfinite(truncation) && truncation < g) {
            g = std::max(truncation, least_[q]);
        }
        return g > floor_ ? g : floor_;
    }
    // En kötü denklemin ‖R*‖/hedef oranı; ≤ 1: BÜTÜN denklemler sağlıyor.
    double worst(const EquationNorms& now, const EquationNorms& truncation) const noexcept {
        double w = 0.0;
        for (std::size_t q = 0; q < count_; ++q) {
            const double r = now[q] / goal(q, truncation[q]);
            w = r > w || std::isnan(r) ? r : w;
        }
        return w;
    }
    // Düşüş [onluk]; norm 0'a indiyse +∞.
    double drop(std::size_t q, double now) const noexcept {
        return now > 0.0 && start_[q] > 0.0 ? std::log10(start_[q] / now)
                                            : std::numeric_limits<double>::infinity();
    }
    // Yuvarlama tabanına indiği için istenen düşüşten muaf mı.
    bool exempt(std::size_t q, double now) const noexcept {
        return now <= floor_ && now > target_[q];
    }
    // Muaf olmayan denklemlerin en küçük düşüşü.
    double smallest_drop(const EquationNorms& now) const noexcept {
        double d = std::numeric_limits<double>::infinity();
        for (std::size_t q = 0; q < count_; ++q) {
            const double v = exempt(q, now[q]) ? d : drop(q, now[q]);
            d = v < d ? v : d;
        }
        return d;
    }

private:
    std::size_t count_;
    double floor_;
    EquationNorms start_;
    EquationNorms target_{};
    EquationNorms least_{};
};

struct InnerRecord {
    EquationNorms norms{};
    int gmres_iterations = 0;
    double linear_residual = 0.0;
    double alpha = 0.0;
};

struct StepReport {
    std::string reason;  // converged | max_iterations | pseudo_cfl_floor | singular |
                         // nonphysical_boundary | cancelled | time_budget
    bool converged = false;
    int order = 1;
    double dt = 0.0;
    double time = 0.0;  // adım kabul edildiyse yeni zaman
    int iterations = 0;
    long residual_calls = 0;
    long gmres_iterations = 0;
    int rejections = 0;
    int factorizations = 0;
    int freezes = 0;
    bool predicted = false;  // ekstrapolasyon tahmini kullanıldı
    double smallest_drop = 0.0;  // onluk; muaf denklemler dışında
    unsigned exempt = 0;         // bit q: q. denklem yuvarlama tabanında
    double floor = 0.0;
    EquationNorms start{}, final{}, truncation{};
    double seconds = 0.0, residual_seconds = 0.0, precond_seconds = 0.0;
    std::string last_rejection;
    std::vector<InnerRecord> history;
};

}  // namespace hrma::native::unsteady
