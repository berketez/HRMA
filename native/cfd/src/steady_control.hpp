// steady_control.hpp — kararlı hâl yakınsama denetimi: kalıntı, oturma bandı,
// plato, CFL yönetimi ve ADLI duruş nedenleri.
//
// Kâhin: hrma/cfd/steady.py (`_settle_band`, `_plateau_verdict`, CFL rampası,
// hüküm üçlüsü ve `converged`'in üç değeri). Ortak kurallar aynen korunur:
//   * converged = kalıntı < tol VE bütün izlenen büyüklükler (giriş/çıkış
//     debisi, boğaz Mach'ı …) son `window` kayıtta bağıl bant < settle_tol.
//   * bant penceresi 2'den küçük olamaz (tek örneğin yayılımı tanımsız).
//   * "ölçülemedi" (NaN) asla "oturdu" sayılmaz.
//   * plato hüküm KAZANDIRMAZ; yalnız "daha çok bütçe işe yaramaz" der.
//
// KÂHİNDEN AYRILAN YER — adımın anlamı: kâhinde pencere 200 AÇIK iterasyondur;
// ardışık açık adımlar birbirine çok yakın olduğu için uzun pencere şarttır.
// Newton–Krylov adımında bir adım yüzlerce açık iterasyona bedeldir; pencere
// bu yüzden az sayıda KABUL EDİLMİŞ Newton adımıdır ve çağıran açıkça verir.
//
// `kStalled`: Newton'da kalıntı sabit bir sayıda durmayıp sınırlayıcı
// anahtarlaması yüzünden bir bantta salınabilir; `_plateau_verdict` (yayılım
// < %1) bunu görmez. Ölçüt kâhinin PLATEAU_STALL_RATIO kuralıdır: son pencerenin
// en küçüğü önceki pencerenin en küçüğünün 0,9 katından büyükse iniş durmuştur.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <limits>
#include <stdexcept>
#include <string>
#include <vector>

#include "fpe.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::implicit {

// steady.MIN_SETTLE_WINDOW ile aynı tanım sınırı.
constexpr std::size_t kMinSettleWindow = 2;

enum class StopReason {
    kRunning,
    kConverged,
    kMaxSteps,           // adım bütçesi bitti
    kMaxResidualCalls,   // kalıntı çağrısı bütçesi bitti
    kPlateau,            // kalıntı hedefin üstünde SABİT
    kStalled,            // kalıntı hedefin üstünde salınıyor, inmiyor
    kCflFloor,           // adım reddedile reddedile CFL tabana indi
    kNonphysicalInitial, // başlangıç alanı ρ ≤ 0 / p ≤ 0 / sonlu değil
    kResidualNonfinite,  // başlangıç kalıntısı sonlu değil
};

inline const char* stop_reason_name(StopReason r) noexcept {
    switch (r) {
        case StopReason::kRunning: return "running";
        case StopReason::kConverged: return "converged";
        case StopReason::kMaxSteps: return "max_steps";
        case StopReason::kMaxResidualCalls: return "max_residual_calls";
        case StopReason::kPlateau: return "residual_plateau";
        case StopReason::kStalled: return "residual_stalled";
        case StopReason::kCflFloor: return "cfl_floor";
        case StopReason::kNonphysicalInitial: return "nonphysical_initial_state";
        case StopReason::kResidualNonfinite: return "residual_nonfinite";
    }
    return "unknown";
}

// Son `window` kaydın bağıl bandı (maks − min)/|son|; tanımsızsa NaN.
inline double settle_band(const std::vector<double>& hist, std::size_t window) noexcept {
    const double nan = std::numeric_limits<double>::quiet_NaN();
    if (window < kMinSettleWindow || hist.size() < window) {
        return nan;
    }
    const std::size_t first = hist.size() - window;
    double lo = hist[first];
    double hi = hist[first];
    for (std::size_t k = first; k < hist.size(); ++k) {
        if (!std::isfinite(hist[k])) {
            return nan;
        }
        lo = hist[k] < lo ? hist[k] : lo;
        hi = hist[k] > hi ? hist[k] : hi;
    }
    const double ref = std::fabs(hist.back());
    if (ref == 0.0) {
        return nan;
    }
    return (hi - lo) / ref;
}

struct PlateauVerdict {
    bool detected = false;
    double plateau_residual = std::numeric_limits<double>::quiet_NaN();
    double relative_spread = std::numeric_limits<double>::quiet_NaN();
    long window_iterations = -1;
    const char* reason = "";
};

// Kâhin `_plateau_verdict`: son min_samples örnek en az min_span iterasyon
// kapsıyor, hepsi hedefin üstünde ve bağıl yayılım < rel_tol.
inline PlateauVerdict plateau_verdict(const std::vector<long>& iters,
                                      const std::vector<double>& values, double tol,
                                      double rel_tol, std::size_t min_samples, long min_span) {
    PlateauVerdict v;
    if (iters.size() != values.size()) {
        throw std::invalid_argument("plateau_verdict: iterasyon ve değer sayısı farklı");
    }
    if (min_samples < 2) {
        throw std::invalid_argument("plateau_verdict: min_samples >= 2 olmalı");
    }
    if (values.size() < min_samples) {
        v.reason = "insufficient_samples";
        return v;
    }
    const std::size_t first = values.size() - min_samples;
    v.window_iterations = iters.back() - iters[first];
    if (v.window_iterations < min_span) {
        v.reason = "window_too_narrow";
        return v;
    }
    double lo = std::numeric_limits<double>::infinity();
    double hi = 0.0;
    for (std::size_t k = first; k < values.size(); ++k) {
        if (!std::isfinite(values[k])) {
            v.reason = "nonfinite_sample";
            return v;
        }
        lo = std::min(lo, values[k]);
        hi = std::max(hi, values[k]);
    }
    if (lo <= 0.0) {
        v.reason = "nonpositive_residual";
        return v;
    }
    if (lo < tol) {
        v.reason = "descending_below_target";
        return v;
    }
    v.relative_spread = (hi - lo) / lo;
    v.plateau_residual = values.back();
    if (v.relative_spread >= rel_tol) {
        v.reason = "still_moving";
        return v;
    }
    v.detected = true;
    v.reason = "plateau";
    return v;
}

// Kâhinin CFL rampası: start → max, ramp_iters boyunca doğrusal.
inline double cfl_ramp(long it, double start, double max, long ramp_iters) {
    if (ramp_iters < 1) {
        throw std::invalid_argument("cfl_ramp: ramp_iters >= 1 olmalı");
    }
    const double f = static_cast<double>(it) / static_cast<double>(ramp_iters);
    return start + (max - start) * std::min(1.0, f);
}

// Hacim ağırlıklı yoğunluk kalıntısı L2 normu (steady.py ölçeği:
// √(Σ r_ρ² V / ΣV) / (ρ₀ a₀ / L)). `r_rho` SoA'nın ilk bloğu.
inline double density_residual_norm(const double* r_rho, const double* volume, std::size_t n,
                                    double scale) noexcept {
    double s = 0.0;
    double v = 0.0;
    for (std::size_t c = 0; c < n; ++c) {
        s += r_rho[c] * r_rho[c] * volume[c];
        v += volume[c];
    }
    return std::sqrt(s / v) / scale;
}

struct SteadyCriteria {
    double tol_residual = 1.0e-8;     // steady.DEFAULT_TOL_RES
    double settle_tol = 1.0e-9;       // steady.DEFAULT_SETTLE_TOL
    std::size_t settle_window = 3;    // kabul edilmiş Newton adımı (başlık notu)
    long max_steps = 200;
    long max_residual_calls = 20000;
    std::size_t plateau_min_samples = 5;
    double plateau_rel_tol = 0.01;    // steady.DEFAULT_SCHEME_PLATEAU_REL_TOL
    std::size_t stall_window = 15;    // kabul edilmiş adım
    double stall_ratio = 0.9;         // steady.PLATEAU_STALL_RATIO

    void validate() const {
        auto positive = [](double x, const char* name) {
            if (!std::isfinite(x) || x <= 0.0) {
                throw std::invalid_argument(std::string(name) + " pozitif ve sonlu olmalı");
            }
        };
        positive(tol_residual, "tol_residual");
        positive(settle_tol, "settle_tol");
        positive(plateau_rel_tol, "plateau_rel_tol");
        positive(stall_ratio, "stall_ratio");
        if (settle_window < kMinSettleWindow) {
            throw std::invalid_argument(
                "settle_window >= 2 olmalı (tek örneğin yayılımı tanımsız; 'oturdu' hükmü "
                "kazanılmadan verilirdi)");
        }
        if (max_steps < 1 || max_residual_calls < 1) {
            throw std::invalid_argument("max_steps ve max_residual_calls >= 1 olmalı");
        }
        if (plateau_min_samples < 3 || stall_window < 2) {
            throw std::invalid_argument("plateau_min_samples >= 3 ve stall_window >= 2 olmalı");
        }
    }
};

// Kabul edilmiş durumların kaydı ve hükmü.
class SteadyMonitor {
public:
    SteadyMonitor(const SteadyCriteria& c, std::size_t num_monitors)
        : crit_(c), monitors_(num_monitors) {
        crit_.validate();
    }

    // `restricted`: bu adım tam Newton adımı DEĞİL (adım boyu kısaltıldı ya da
    // CFL bir kesintiden sonra eski tepesine dönmedi). Böyle adımlarda kalıntının
    // yerinde sayması beklenir; plato ve duruş hükmü yalnız kesintisiz tam
    // adımlar üstünden verilir (ölçüldü: 60×12 şoklu lüle, bu ayrım yokken
    // yakınsayan koşu 43. adımda "duruş" diye kesiliyordu).
    void record(long step, double residual, const double* monitors, bool restricted = false) {
        free_run_ = restricted ? 0 : free_run_ + 1;
        steps_.push_back(step);
        residuals_.push_back(residual);
        for (std::size_t k = 0; k < monitors_.size(); ++k) {
            monitors_[k].push_back(monitors[k]);
        }
    }

    bool settled() const noexcept {
        for (const auto& h : monitors_) {
            const double b = settle_band(h, crit_.settle_window);
            if (!std::isfinite(b) || b >= crit_.settle_tol) {
                return false;
            }
        }
        return true;
    }

    // Son kayda göre hüküm. Sıra: yakınsama, plato, duruş, bütçe.
    StopReason verdict(long residual_calls) const {
        const double r = residuals_.back();
        // İzlenen büyüklük yoksa bile pencere kadar kayıt istenir (tek
        // kayıtla hüküm yok).
        if (r < crit_.tol_residual && residuals_.size() >= crit_.settle_window && settled()) {
            return StopReason::kConverged;
        }
        if (plateau().detected) {
            return StopReason::kPlateau;
        }
        if (stalled()) {
            return StopReason::kStalled;
        }
        if (steps_.back() >= crit_.max_steps) {
            return StopReason::kMaxSteps;
        }
        if (residual_calls >= crit_.max_residual_calls) {
            return StopReason::kMaxResidualCalls;
        }
        return StopReason::kRunning;
    }

    // Denetleyici bir şey değiştirdi (CFL tavanı yükseldi): plato/duruş
    // pencereleri yeniden dolmalı.
    void restart_windows() noexcept { free_run_ = 0; }

    PlateauVerdict plateau() const {
        if (free_run_ < crit_.plateau_min_samples) {
            PlateauVerdict v;
            v.reason = "insufficient_samples";
            return v;
        }
        return plateau_verdict(steps_, residuals_, crit_.tol_residual, crit_.plateau_rel_tol,
                               crit_.plateau_min_samples,
                               static_cast<long>(crit_.plateau_min_samples) - 1);
    }

    bool stalled() const noexcept {
        const std::size_t w = crit_.stall_window;
        if (free_run_ < 2 * w) {
            return false;
        }
        const auto end = residuals_.end();
        const auto off = [w](std::size_t k) { return static_cast<std::ptrdiff_t>(k * w); };
        const double recent = *std::min_element(end - off(1), end);
        const double before = *std::min_element(end - off(2), end - off(1));
        return recent >= crit_.tol_residual && recent > crit_.stall_ratio * before;
    }

    const std::vector<double>& residuals() const noexcept { return residuals_; }
    const std::vector<long>& steps() const noexcept { return steps_; }
    const std::vector<std::vector<double>>& monitors() const noexcept { return monitors_; }
    const SteadyCriteria& criteria() const noexcept { return crit_; }

private:
    SteadyCriteria crit_;
    std::vector<long> steps_;
    std::vector<double> residuals_;
    std::vector<std::vector<double>> monitors_;
    std::size_t free_run_ = 0;  // sondaki kesintisiz tam adım sayısı
};

// Sözde zaman CFL'i. İki kural birlikte:
//   1. kalıntıya bağlı tavan (switched evolution relaxation):
//      CFL ≤ cfl_start·(R₀/R) — Mulder & van Leer, J. Comput. Phys. 59(2),
//      1985, 232-246, DOI 10.1016/0021-9991(85)90144-5; sözde geçişli
//      süreklilik çözümlemesi Kelley & Keyes, SIAM J. Numer. Anal. 35(2), 1998,
//      508-523, DOI 10.1137/S0036142996304796 (künyeler doğrulandı, metin
//      okunmadı);
//   2. adım başına en çok `growth` katı artış; kısalan adımda artış yok.
// Tavan gerekli (ölçüldü, 60×12 şoklu lüle): yalnız 2. kuralla CFL 1e8'e çıkıp
// kalıntı 1e-2'de geziniyordu. Katsayılar ALGORİTMA AYARIDIR, fizik değil: kökü
// değiştirmezler; çağıran verir.
struct CflController {
    double cfl = 20.0;
    double max = 1.0e8;
    double growth = 2.0;
    double cut = 0.2;
    double floor = 1.0e-2;
    double short_step = 0.3;  // alpha bunun altındaysa CFL yarılanır

    void validate() const {
        const bool finite = std::isfinite(cfl) && std::isfinite(max) && std::isfinite(growth) &&
                            std::isfinite(cut) && std::isfinite(floor) && std::isfinite(short_step);
        if (!finite || cfl <= 0.0 || floor <= 0.0 || max < cfl || cfl < floor || growth < 1.0 ||
            cut <= 0.0 || cut >= 1.0 || short_step < 0.0 || short_step > 1.0) {
            throw std::invalid_argument(
                "CFL ayarı geçersiz: 0 < cfl_floor <= cfl_start <= cfl_max, cfl_growth >= 1, "
                "0 < cfl_cut < 1, 0 <= cfl_short_step <= 1 olmalı");
        }
    }

    // Koşu başında bir kez: tavanın dayanağı.
    void begin(double r0) noexcept {
        start_ = cfl;
        r0_ = r0;
        cap_ = max;
    }

    // Kabul edilen adım: `limited` = adım boyu ρ/p sınırıyla kısaldı.
    // `descended`: çözülen denklemin kalıntısı küçüldü. `r_new`: kararlı kalıntı.
    void accept(double alpha, bool limited, bool descended, double r_new) noexcept {
        cap_ = max;
        if (r_new > 0.0 && start_ * r0_ < max * r_new) {
            cap_ = std::max(start_, start_ * r0_ / r_new);
        }
        if (limited && alpha < short_step) {
            before_cut_ = std::max(before_cut_, cfl);
            cfl = std::max(floor, 0.5 * cfl);
        } else if (alpha >= 1.0 && descended) {
            cfl *= growth;
        }
        cfl = std::min(cfl, cap_);
        if (cfl >= std::min(before_cut_, cap_)) {
            before_cut_ = 0.0;
        }
    }

    // Ret: false → taban aşıldı (adlı duruş: cfl_floor).
    bool reject() noexcept {
        before_cut_ = std::max(before_cut_, cfl);
        cfl *= cut;
        return cfl >= floor;
    }

    // Kalıntı yerinde sayıyor: tavanın dayanağını `factor` katına çıkar. Şokun
    // yerine yürüdüğü geçici rejimde kalıntı uzun süre sabittir ve 1. kural
    // CFL'i küçük tutar; ilerlemeyi sözde zaman adımı belirler.
    void escalate(double factor) noexcept { start_ *= factor; }

    // Kesintiden sonra eski düzeyine henüz dönmedi.
    bool recovering() const noexcept { return before_cut_ > 0.0; }

private:
    double start_ = 0.0;
    double r0_ = 0.0;
    double cap_ = 0.0;
    double before_cut_ = 0.0;
};

}  // namespace hrma::native::implicit
