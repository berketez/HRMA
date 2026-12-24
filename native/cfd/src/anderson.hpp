// anderson.hpp — sabit nokta çevriminin Anderson hızlandırması (G7, 24 Ara 2026).
//
// NEDEN: solver_axisym.hpp'nin türbülanslı koşusu AYRIKTIR (akış donmuş μ_t ile, ν̃
// donmuş akışla). Her iki yarı da tek başına yuvarlamaya kadar yakınsadığı hâlde
// birleşik çevrimin birkaç büyüyen kipi olabilir: Back–Massier–Gier koşu 268'de SA
// kalıntısı 3e-2'ye inip çevrim başına ~1,2 kat büyüyor, 2'de sınır çevrimine
// giriyordu (ölçüm: tools/duvar_isisi). Sabit noktanın kendisi değişmez.
//
// YÖNTEM: x_{k+1} = x_k + βr_k − (ΔX + βΔR)γ, γ = argmin‖r_k − ΔRγ‖, r = G(x) − x
// (Walker & Ni, SIAM J. Numer. Anal. 49(4), 2011, 1715–1735; kaynak doğrulanmadı:
// bu oturumda metin açılmadı, biçim en küçük karelerin kendisinden türetildi).
// γ, ΔR'nin değiştirilmiş Gram–Schmidt QR'ıyla bulunur; önceki sütunlara bağımlı
// sütun atılır.
//
// Toplamlar seridir: sonuç iş parçacığı sayısından bağımsızdır.
#pragma once

#include <cmath>
#include <cstddef>
#include <limits>
#include <vector>

#include "fpe.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::solver {

class AndersonMixer {
public:
    // depth = 0: kapalı. relaxation β ∈ (0, 1]: geçmiş yokken de (ilk adım, yeniden
    // başlatma) uygulanır; soğuk duvarda çevrimin büyük eksi özdeğerleri vardır ve
    // düz adım (β = 1) onları büyütür.
    AndersonMixer(std::size_t size, int depth, double relaxation = 1.0)
        : size_(size),
          depth_(static_cast<std::size_t>(depth < 0 ? 0 : depth)),
          beta_(relaxation) {}

    bool enabled() const noexcept { return depth_ > 0; }
    std::size_t history() const noexcept { return dx_.size(); }
    void reset() noexcept {
        dx_.clear();
        dr_.clear();
        has_last_ = false;
        best_ = std::numeric_limits<double>::infinity();
    }

    // x: çevrimin girdisi, gx: çıktısı. Sonraki girdiyi `next`e yazar. false:
    // hızlandırma uygulanmadı (ilk örnek, büyüyen ya da sonlu olmayan artık); next = gx.
    bool mix(const std::vector<double>& x, const std::vector<double>& gx,
             std::vector<double>& next) {
        std::vector<double> r(size_);
        for (std::size_t k = 0; k < size_; ++k) {
            r[k] = gx[k] - x[k];
        }
        const double norm = std::sqrt(dot(r, r));
        next = gx;
        if (!std::isfinite(norm)) {
            reset();
            return false;
        }
        const bool damped = beta_ < 1.0;
        for (std::size_t k = 0; damped && k < size_; ++k) {
            next[k] = x[k] + beta_ * r[k];
        }
        if (norm > kGrowthRestart * best_) {  // kötü bölge: geçmişi at, düz çevrime dön
            reset();
        }
        best_ = norm < best_ ? norm : best_;
        if (has_last_) {
            if (dx_.size() == depth_) {
                dx_.erase(dx_.begin());
                dr_.erase(dr_.begin());
            }
            dx_.emplace_back(size_);
            dr_.emplace_back(size_);
            for (std::size_t k = 0; k < size_; ++k) {
                dx_.back()[k] = x[k] - x_[k];
                dr_.back()[k] = r[k] - r_[k];
            }
        }
        x_ = x;
        r_ = r;
        has_last_ = true;
        if (dx_.empty()) {
            return damped;
        }
        // QR (yeni sütun önce: en taze bilgi atılmaz).
        const std::size_t m = dx_.size();
        std::vector<std::vector<double>> q;
        std::vector<std::vector<double>> upper;  // q ile aynı sırada, kabul edilen sütunlar
        std::vector<std::size_t> column;
        for (std::size_t s = 0; s < m; ++s) {
            const std::size_t c = m - 1 - s;
            std::vector<double> v = dr_[c];
            const double before = std::sqrt(dot(v, v));
            std::vector<double> h;
            for (const auto& u : q) {
                const double a = dot(u, v);
                h.push_back(a);
                for (std::size_t k = 0; k < size_; ++k) {
                    v[k] -= a * u[k];
                }
            }
            const double left = std::sqrt(dot(v, v));
            if (!(left > kDependent * before) || !(before > 0.0)) {
                continue;
            }
            for (double& e : v) {
                e /= left;
            }
            h.push_back(left);
            q.push_back(std::move(v));
            upper.push_back(std::move(h));
            column.push_back(c);
        }
        if (q.empty()) {
            return damped;
        }
        std::vector<double> gamma(q.size());
        for (std::size_t a = 0; a < q.size(); ++a) {
            gamma[a] = dot(q[a], r);
        }
        for (std::size_t a = q.size(); a-- > 0;) {
            for (std::size_t b = a + 1; b < q.size(); ++b) {
                gamma[a] -= upper[b][a] * gamma[b];
            }
            gamma[a] /= upper[a][a];
        }
        for (std::size_t a = 0; a < q.size(); ++a) {
            const std::vector<double>& dx = dx_[column[a]];
            const std::vector<double>& dr = dr_[column[a]];
            for (std::size_t k = 0; k < size_; ++k) {
                next[k] -= gamma[a] * (dx[k] + beta_ * dr[k]);
            }
        }
        return true;
    }

private:
    // ALGORİTMA sabitleri (kökü değiştirmez).
    static constexpr double kGrowthRestart = 10.0;
    static constexpr double kDependent = 1.0e-8;

    static double dot(const std::vector<double>& a, const std::vector<double>& b) noexcept {
        double s = 0.0;
        for (std::size_t k = 0; k < a.size(); ++k) {
            s += a[k] * b[k];
        }
        return s;
    }

    std::size_t size_;
    std::size_t depth_;
    double beta_;
    std::vector<std::vector<double>> dx_, dr_;
    std::vector<double> x_, r_;
    bool has_last_ = false;
    double best_ = std::numeric_limits<double>::infinity();
};

}  // namespace hrma::native::solver
