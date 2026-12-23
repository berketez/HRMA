// e3_recon.hpp — 3B MUSCL yeniden kurma ve şok sensörünün sayısal farkı.
//
// Sınırlayıcı (minmod), JST basınç anahtarı, eğim çarpanı ve eşikler 2B
// çekirdeğin kendi işlevleridir (muscl.hpp; kaynaklar orada). Eğim yüz
// geçişinde yerinde kurulur: yüzün sol hücresi m için ½ φ_m · minmod(w_m −
// w_mm, w_p − w_m).
//
// HIZ (x̂, ê2, ê3) ÇERÇEVESİNDE YENİDEN KURULUR. minmod bileşen bileşen
// çalışır, yani sonucu eksen takımına bağlıdır. 2B çekirdek (u_z, u_r)
// bileşenlerini sınırlar. 3B'de iki seçenek ÖLÇÜLDÜ (22 Ara 2026, 60×12 sıvı
// lüle, 7,5°'lik altı hücreli dilim, 2B'ye karşı):
//   * sabit Kartezyen (y, z): eksenel simetrik akış θ'ya bağlı hata taşır,
//     basıncın θ yayılımı 1,3e-3;
//   * yüzün (n̂, t̂1, t̂2) çerçevesi: θ yayılımı 2e-9, ama boğaz köşesindeki
//     duvar basıncı 2B'den %1,3 ayrılır (duvar eğimli olduğu için bileşenler
//     2B'ninkinden farklı).
// Seçilen: birinci eksen sözleşmenin x ekseni, ötekiler enine düzlemde yüzden
// (e3_metrics.hpp). Dönel ağda (x̂, r̂, θ̂)'ya, yani 2B'nin takımına iner; x
// çevresindeki dönmede ve blok dizin değişiminde sonuç aynı kalır. x'i başka
// yöne çeviren bir dönmede minmod'un sonucu DEĞİŞİR (sınırlayıcısız ve birinci
// mertebe değişmez).
//
// SENSÖR — 2B'den ayrılan ikinci yer: 2B çekirdek sıkışmayı i yönünde u_z,
// j yönünde u_r işaretiyle ayırır; bu, dönük ağda yön bağımlı olurdu. Burada
// işaret hücrenin o yöndeki ÇİZGİ DOĞRULTUSU ile hızın iç çarpımıdır; 2B lüle
// ağında (j çizgileri tam radyal) j yönünde birebir u_r'ye iner. |M| ≤ 1e-10
// hız sıfır sayılır (yuvarlama artığının işareti; e3_residual.hpp kStillness).
//
// Limiter::kNone yalnız mertebe ölçümü içindir (merkezî eğim, sınırlayıcısız).
#pragma once

#include <cmath>
#include <cstddef>

#include "axisym_view.hpp"  // HRMA_FORCE_INLINE
#include "e3_metrics.hpp"
#include "fpe.hpp"
#include "muscl.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::e3 {

enum class Limiter { kMinmod, kNone, kFirstOrder };

// Bitişik n yüz: mm, m | p, pp şablonun dört hücresi. phi_m, phi_p yalnız kPhi
// iken okunur.
template <Limiter kLimiter, bool kPhi>
HRMA_FORCE_INLINE void reconstruct_strip(const double* mm, const double* m, const double* p,
                                         const double* pp, const double* phi_m,
                                         const double* phi_p, std::size_t n, double* left,
                                         double* right) noexcept {
    for (std::size_t k = 0; k < n; ++k) {
        if constexpr (kLimiter == Limiter::kFirstOrder) {
            left[k] = m[k];
            right[k] = p[k];
        } else {
            const double back = m[k] - mm[k];
            const double mid = p[k] - m[k];
            const double ahead = pp[k] - p[k];
            double sl = kLimiter == Limiter::kMinmod ? euler::minmod(back, mid)
                                                     : 0.5 * (back + mid);
            double sr = kLimiter == Limiter::kMinmod ? euler::minmod(mid, ahead)
                                                     : 0.5 * (mid + ahead);
            if constexpr (kPhi) {
                sl *= phi_m[k];
                sr *= phi_p[k];
            }
            left[k] = m[k] + 0.5 * sl;
            right[k] = p[k] - 0.5 * sr;
        }
    }
}

// Yönün normalize ikinci basınç farkı (işaretsiz anahtar), bitişik n hücre.
inline void second_difference_strip(const double* p, std::size_t s, std::size_t n,
                                    double* nu) noexcept {
    const double* lo = p - s;
    const double* hi = p + s;
    for (std::size_t k = 0; k < n; ++k) {
        nu[k] = std::fabs(hi[k] - 2.0 * p[k] + lo[k]) / (hi[k] + 2.0 * p[k] + lo[k]);
    }
}

}  // namespace hrma::native::e3
