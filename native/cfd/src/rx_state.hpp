// rx_state.hpp — çok türlü akışın hücre durumu, istisnaları ve durum kapısı.
//
// DEĞİŞKENLER (SOZLESME_YANMA.md: SI, kütle tabanlı, enerji oluşum entalpisini
// içerir). Hücre başına nv = 4 + ns korunan büyüklük:
//     [ρ, ρu_z, ρu_r, ρE, ρY_0 … ρY_{ns−1}],   ρE = ρe + ρ|u|²/2, e = h − R T.
// Bütün türler taşınır (ns; "son tür = 1 − toplam" YOK): tür akıları kütle
// akısının kendisiyle kurulduğu için Σ_s F_s = F_ρ özdeştir (rx_flux.hpp).
//
// BELLEK DÜZENİ: hücre-önce (AoS). SOZLESME.md'nin SoA kuralı U[4] çekirdekleri
// içindir; burada kimya ve ısıl hesap hücrenin BÜTÜN türlerini birlikte ister.
// Dönüşüm bağlamadadır (bind_rx.cpp), dış dizi sözleşmesi değişmez.
//
// KAYNAK: hâl denklemi p = ρ R(Y) T, a² = γ R T, γ = c_p/(c_p − R) (ısıl
// mükemmel gaz karışımı, donmuş ses hızı).
#pragma once

#include <array>
#include <cmath>
#include <condition_variable>
#include <cstddef>
#include <cstdio>
#include <exception>
#include <functional>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>

#include "fpe.hpp"
#include "span_checked.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::rx {

constexpr int kMaxSpecies = 64;          // yığın dizilerinin boyu
constexpr std::size_t kFlowVars = 4;     // ρ, ρu_z, ρu_r, ρE
constexpr double kNegativeYTol = 1e-12;  // SOZLESME_YANMA.md: yuvarlama sınırı
constexpr double kSumYTol = 1e-9;        // bir adımda ΣY sapması (aşarsa hata)

// Adlı istisnalar. Bağlama ilk üçünü FloatingPointError'dan türetir.
class NonPhysicalState : public std::runtime_error {
public:
    using std::runtime_error::runtime_error;
};
class SpeciesError : public std::runtime_error {   // negatif Y, ΣY ≠ 1
public:
    using std::runtime_error::runtime_error;
};
class ChemistryError : public std::runtime_error {  // iç adım sınırı vb.
public:
    using std::runtime_error::runtime_error;
};

[[noreturn]] inline void throw_state(const char* where, std::size_t i, std::size_t j,
                                     double rho, double p, double T) {
    char text[256];
    std::snprintf(text, sizeof(text),
                  "HRMA yanmalı akış: fiziksel olmayan durum (%s; i=%zu, j=%zu): "
                  "rho=%.6g kg/m^3, p=%.6g Pa, T=%.6g K", where, i, j, rho, p, T);
    throw NonPhysicalState(text);
}

[[noreturn]] inline void throw_species(const char* where, std::size_t i, std::size_t j, int s,
                                       double value) {
    char text[256];
    std::snprintf(text, sizeof(text),
                  "HRMA yanmalı akış: geçersiz kütle kesri (%s; i=%zu, j=%zu, tür %d): %.17g",
                  where, i, j, s, value);
    throw SpeciesError(text);
}

// Hücrenin ilkel durumu. gamma ve e0 adım boyunca DONDURULABİLİR (çift akı):
//     ρe = p/(γ* − 1) + ρ e0*   (Abgrall & Karni 2001; Billet & Abgrall 2003).
struct CellPrim {
    double rho = 0.0;
    double uz = 0.0;
    double ur = 0.0;
    double p = 0.0;
    double T = 0.0;
    double gamma = 0.0;
    double e0 = 0.0;
};

// Döngüleri parçalara bölen küçük iş parçacığı takımı. [0, n) ardışık ve eşit
// parçalara ayrılır; 0. parça çağıranda koşar. SONUÇ İŞ PARÇACIĞI SAYISINDAN
// BAĞIMSIZDIR: her parça yalnız kendi hücrelerine yazar, toplam alan indirgeme
// yoktur; sayaçlar parça başına tutulup toplanır (tam sayı) ya da en küçüğü alınır.
// İstisnada en düşük parçanınki atılır: seri koşunun ilk hatasıyla aynı hücre.
// Kayan nokta bayrakları iş parçacığına özeldir; her parça kendi kapsamını açar.
class Workers {
public:
    static constexpr int kMax = 16;

    explicit Workers(int count = 1) : count_(count) {
        if (count < 1 || count > kMax) {
            throw std::invalid_argument("HRMA yanmalı akış: iş parçacığı sayısı 1–16 olmalı");
        }
        for (int w = 1; w < count_; ++w) threads_.emplace_back([this, w] { loop(w); });
    }
    ~Workers() {
        {
            const std::lock_guard<std::mutex> lock(mutex_);
            stop_ = true;
        }
        start_.notify_all();
        for (std::thread& t : threads_) t.join();
    }
    Workers(const Workers&) = delete;
    Workers& operator=(const Workers&) = delete;

    int count() const noexcept { return count_; }

    // f(başlangıç, bitiş, parça)
    template <class F>
    void run(std::size_t n, const F& f) {
        if (count_ == 1) {
            f(std::size_t{0}, n, 0);
            return;
        }
        const std::size_t parts = static_cast<std::size_t>(count_);
        const std::function<void(int)> task = [&](int w) {
            const std::size_t k = static_cast<std::size_t>(w);
            f(n * k / parts, n * (k + 1) / parts, w);
        };
        {
            const std::lock_guard<std::mutex> lock(mutex_);
            task_ = &task;
            pending_ = count_ - 1;
            ++round_;
            errors_.fill(nullptr);
        }
        start_.notify_all();
        try {
            task(0);
        } catch (...) {
            errors_[0] = std::current_exception();
        }
        std::unique_lock<std::mutex> lock(mutex_);
        done_.wait(lock, [this] { return pending_ == 0; });
        task_ = nullptr;
        for (const std::exception_ptr& e : errors_) {
            if (e) std::rethrow_exception(e);
        }
    }

private:
    void loop(int w) {
        unsigned long long seen = 0;
        for (;;) {
            const std::function<void(int)>* task = nullptr;
            {
                std::unique_lock<std::mutex> lock(mutex_);
                start_.wait(lock, [&] { return stop_ || round_ != seen; });
                if (stop_) return;
                seen = round_;
                task = task_;
            }
            std::exception_ptr error;
            try {
                HRMA_FPE_SCOPE(guard, "rx.worker");
                (*task)(w);
                guard.finish();
            } catch (...) {
                error = std::current_exception();
            }
            {
                const std::lock_guard<std::mutex> lock(mutex_);
                errors_[static_cast<std::size_t>(w)] = error;
                --pending_;
            }
            done_.notify_one();
        }
    }

    int count_;
    std::vector<std::thread> threads_;
    std::mutex mutex_;
    std::condition_variable start_, done_;
    const std::function<void(int)>* task_ = nullptr;
    std::array<std::exception_ptr, static_cast<std::size_t>(kMax)> errors_{};
    int pending_ = 0;
    unsigned long long round_ = 0;
    bool stop_ = false;
};

inline bool physical(double rho, double p) noexcept {
    return std::isfinite(rho) && std::isfinite(p) && rho > 0.0 && p > 0.0;
}

// ρY → Y. Yuvarlama düzeyindeki negatif (≥ −1e-12) sıfırlanır ve sayılır;
// daha negatifi adlı istisnadır. ΣY'ye burada DOKUNULMAZ.
inline void mass_fractions(const double* rho_y, double rho, int ns, double* y,
                           std::size_t& clipped, const char* where, std::size_t i,
                           std::size_t j) {
    for (int s = 0; s < ns; ++s) {
        double v = rho_y[s] / rho;
        if (!std::isfinite(v) || v < -kNegativeYTol) {
            throw_species(where, i, j, s, v);
        }
        if (v < 0.0) {
            v = 0.0;
            ++clipped;
        }
        y[s] = v;
    }
}

// Korunan durum → ilkel, gerçek ısıl bağıntılarla (donmuş değer yok).
template <class Gas>
inline CellPrim prim_from_cons(const Gas& gas, const double* u, const double* y, double T_guess,
                               const char* where, std::size_t i, std::size_t j) {
    const double rho = u[0];
    if (!(std::isfinite(rho) && std::isfinite(u[1]) && std::isfinite(u[2]) &&
          std::isfinite(u[3])) || !(rho > 0.0)) {
        throw_state(where, i, j, rho, std::nan(""), std::nan(""));
    }
    CellPrim w;
    w.rho = rho;
    w.uz = u[1] / rho;
    w.ur = u[2] / rho;
    const double e = (u[3] - 0.5 * rho * (w.uz * w.uz + w.ur * w.ur)) / rho;
    try {
        w.T = gas.temperature_from_energy(e, y, T_guess);
    } catch (const std::exception& ex) {
        char text[512];
        std::snprintf(text, sizeof(text), "%s [%s; i=%zu, j=%zu, rho=%.6g, e=%.6g]", ex.what(),
                      where, i, j, rho, e);
        throw NonPhysicalState(text);
    }
    const double R = gas.gas_constant(y);
    const double cp = gas.cp(w.T, y);
    w.p = rho * R * w.T;
    if (!physical(rho, w.p)) {
        throw_state(where, i, j, rho, w.p, w.T);
    }
    w.gamma = cp / (cp - R);
    w.e0 = e - (cp - R) * w.T;  // p/(ρ(γ−1)) = c_v T
    return w;
}

// Donmuş (γ*, e0*) ile korunan → ilkel; T yalnız hâl denkleminden.
template <class Gas>
inline CellPrim prim_frozen(const Gas& gas, const double* u, const double* y, double gamma,
                            double e0, const char* where, std::size_t i, std::size_t j) {
    const double rho = u[0];
    if (!(std::isfinite(rho) && std::isfinite(u[1]) && std::isfinite(u[2]) &&
          std::isfinite(u[3])) || !(rho > 0.0)) {
        throw_state(where, i, j, rho, std::nan(""), std::nan(""));
    }
    CellPrim w;
    w.rho = rho;
    w.uz = u[1] / rho;
    w.ur = u[2] / rho;
    w.p = (gamma - 1.0) * (u[3] - 0.5 * rho * (w.uz * w.uz + w.ur * w.ur) - rho * e0);
    w.gamma = gamma;
    w.e0 = e0;
    if (!physical(rho, w.p)) {
        throw_state(where, i, j, rho, w.p, std::nan(""));
    }
    w.T = w.p / (rho * gas.gas_constant(y));
    return w;
}

}  // namespace hrma::native::rx
