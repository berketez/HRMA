// block_tridiag.hpp — blok üç köşegen (blok-Thomas) çözücü, blok içi kısmi pivot.
//
// Kâhin: hrma/cfd/implicit.py `solve_block_tridiag`. Algoritma aynıdır:
// bloklar arası pivotsuz, sabit sıralı ileri eleme + geri yerine koyma
// (Golub & Van Loan, Matrix Computations 4. bs., §4.5 blok üç köşegen
// sistemler); blok İÇİNDE kısmi pivotlu LU (LAPACK gesv ile aynı pivot kuralı:
// sütundaki en büyük |a|, eşitlikte ilk satır).
//
//   L_k x_{k-1} + D_k x_k + U_k x_{k+1} = b_k,   k = 0..n-1
//   M_0 = D_0;  M_k = D_k - L_k C'_{k-1};  C'_k = M_k^{-1} U_k
//   d'_k = M_k^{-1}(b_k - L_k d'_{k-1});  x_k = d'_k - C'_k x_{k+1}
//
// KÂHİNDEN BİLEREK AYRILAN İKİ YER:
//   1. Dizinleme: L_k ve U_k SATIR k'ye aittir (L_0 ve U_{n-1} okunmaz). Kâhinin
//      (n-1) uzunluklu kenar dizileri bağlamada çevrilir. Böylece aynı bellek
//      hem j-satırı (adım 1) hem i-satırı (adım nj) olarak okunur.
//   2. Tekillik: LAPACK yalnız TAM sıfır pivotu tekil sayar. Burada pivot,
//      kendi sütununun ilk büyüklüğünün M·eps katına inmişse de tekil sayılır
//      (yuvarlama gürültüsü pivot olmasın: [[1,1/3],[3,1]] LAPACK'ta sessizce
//      1e16'lık "çözüm" verebilir). Ölçü sütun ölçeklemesine duyarsızdır.
//      Eşik bir fizik sabiti değil, IEEE çift duyarlık biriminin blok boyutu
//      katıdır (geriye dönük hata sınırının mertebesi, Golub & Van Loan §3.4).
//
// Bellek ayırma yoktur; bütün çalışma dizilerini çağıran verir. Durum yok →
// farklı satırlar farklı iş parçacıklarında çözülebilir.
#pragma once

#include <cmath>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <stdexcept>
#include <string>

#include "fpe.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::implicit {

// Blok-Thomas elemesinde pivot bloğu tekil. `block` = eleme adımı k,
// `line` = satır numarası (çağıran bilmiyorsa -1).
class SingularBlockError : public std::runtime_error {
public:
    SingularBlockError(std::ptrdiff_t block, std::ptrdiff_t line)
        : std::runtime_error(
              "Blok-Thomas: k=" + std::to_string(block) + " adımında pivot bloğu tekil" +
              (line >= 0 ? " (satır " + std::to_string(line) + ")" : std::string()) +
              ". Sistem blok köşegen baskın değil; örtük sistem kuruluşunu "
              "(V/Δt katkısını) denetleyin."),
          block_(block),
          line_(line) {}
    std::ptrdiff_t block() const noexcept { return block_; }
    std::ptrdiff_t line() const noexcept { return line_; }

private:
    std::ptrdiff_t block_;
    std::ptrdiff_t line_;
};

// Satır öncelikli M×M bloğun yerinde kısmi pivotlu LU'su. Tekilse false döner
// (sıfıra bölmeden ÖNCE; kayan nokta bayrağı kalkmaz).
template <int M>
inline bool lu_factor(double* a, std::int32_t* piv) noexcept {
    double col_scale[M];
    for (int c = 0; c < M; ++c) {
        double s = 0.0;
        for (int r = 0; r < M; ++r) {
            const double v = std::fabs(a[r * M + c]);
            if (!std::isfinite(v)) {
                return false;
            }
            s = v > s ? v : s;
        }
        col_scale[c] = s;
    }
    constexpr double kUnit = static_cast<double>(M) * std::numeric_limits<double>::epsilon();
    for (int k = 0; k < M; ++k) {
        int p = k;
        double best = std::fabs(a[k * M + k]);
        for (int r = k + 1; r < M; ++r) {
            const double v = std::fabs(a[r * M + k]);
            if (v > best) {
                best = v;
                p = r;
            }
        }
        if (!std::isfinite(best) || best <= kUnit * col_scale[k]) {
            return false;
        }
        piv[k] = static_cast<std::int32_t>(p);
        if (p != k) {
            for (int c = 0; c < M; ++c) {
                const double t = a[k * M + c];
                a[k * M + c] = a[p * M + c];
                a[p * M + c] = t;
            }
        }
        const double inv = 1.0 / a[k * M + k];
        for (int r = k + 1; r < M; ++r) {
            const double f = a[r * M + k] * inv;
            a[r * M + k] = f;
            for (int c = k + 1; c < M; ++c) {
                a[r * M + c] -= f * a[k * M + c];
            }
        }
    }
    return true;
}

// K sağ taraflı (satır öncelikli M×K) yerinde çözüm.
template <int M, int K>
inline void lu_solve(const double* lu, const std::int32_t* piv, double* b) noexcept {
    for (int k = 0; k < M; ++k) {
        const int p = piv[k];
        if (p != k) {
            for (int c = 0; c < K; ++c) {
                const double t = b[k * K + c];
                b[k * K + c] = b[p * K + c];
                b[p * K + c] = t;
            }
        }
    }
    for (int r = 1; r < M; ++r) {
        for (int k = 0; k < r; ++k) {
            const double f = lu[r * M + k];
            for (int c = 0; c < K; ++c) {
                b[r * K + c] -= f * b[k * K + c];
            }
        }
    }
    for (int r = M - 1; r >= 0; --r) {
        for (int k = r + 1; k < M; ++k) {
            const double f = lu[r * M + k];
            for (int c = 0; c < K; ++c) {
                b[r * K + c] -= f * b[k * K + c];
            }
        }
        const double d = lu[r * M + r];
        for (int c = 0; c < K; ++c) {
            b[r * K + c] /= d;
        }
    }
}

// y -= A x (A satır öncelikli M×M).
template <int M>
inline void block_vec_sub(const double* a, const double* x, double* y) noexcept {
    for (int r = 0; r < M; ++r) {
        double s = 0.0;
        for (int c = 0; c < M; ++c) {
            s += a[r * M + c] * x[c];
        }
        y[r] -= s;
    }
}

// n blokluk satırı çarpanlara ayırır. Bloklar `stride` hücre aralıklıdır:
// satırın k. bloğu lower/diag/upper[k*stride*M*M]. Çıktılar aynı aralıkla
// lu, cprime (M×M) ve piv (M) dizilerine yazılır. Tekilse SingularBlockError.
template <int M>
inline void factor_line(std::size_t n, std::size_t stride, const double* lower,
                        const double* diag, const double* upper, double* lu,
                        std::int32_t* piv, double* cprime, std::ptrdiff_t line = -1) {
    constexpr std::size_t MM = static_cast<std::size_t>(M) * static_cast<std::size_t>(M);
    const std::size_t sb = stride * MM;
    const std::size_t sp = stride * static_cast<std::size_t>(M);
    for (std::size_t k = 0; k < n; ++k) {
        double* m = lu + k * sb;
        const double* d = diag + k * sb;
        for (std::size_t e = 0; e < MM; ++e) {
            m[e] = d[e];
        }
        if (k > 0) {
            const double* l = lower + k * sb;
            const double* cp = cprime + (k - 1) * sb;
            for (int r = 0; r < M; ++r) {
                for (int c = 0; c < M; ++c) {
                    double s = 0.0;
                    for (int q = 0; q < M; ++q) {
                        s += l[r * M + q] * cp[q * M + c];
                    }
                    m[r * M + c] -= s;
                }
            }
        }
        if (!lu_factor<M>(m, piv + k * sp)) {
            throw SingularBlockError(static_cast<std::ptrdiff_t>(k), line);
        }
        if (k + 1 < n) {
            double* cp = cprime + k * sb;
            const double* u = upper + k * sb;
            for (std::size_t e = 0; e < MM; ++e) {
                cp[e] = u[e];
            }
            lu_solve<M, M>(m, piv + k * sp, cp);
        }
    }
}

// factor_line çarpanlarıyla yerinde çözüm: x girişte b, çıkışta çözüm;
// x'in k. vektörü x[k*stride*M].
template <int M>
inline void solve_line(std::size_t n, std::size_t stride, const double* lower,
                       const double* lu, const std::int32_t* piv, const double* cprime,
                       double* x) noexcept {
    constexpr std::size_t MM = static_cast<std::size_t>(M) * static_cast<std::size_t>(M);
    const std::size_t sb = stride * MM;
    const std::size_t sv = stride * static_cast<std::size_t>(M);
    for (std::size_t k = 0; k < n; ++k) {
        double* xk = x + k * sv;
        if (k > 0) {
            block_vec_sub<M>(lower + k * sb, x + (k - 1) * sv, xk);
        }
        lu_solve<M, 1>(lu + k * sb, piv + k * sv, xk);
    }
    for (std::size_t k = n; k-- > 1;) {
        block_vec_sub<M>(cprime + (k - 1) * sb, x + k * sv, x + (k - 1) * sv);
    }
}

}  // namespace hrma::native::implicit
