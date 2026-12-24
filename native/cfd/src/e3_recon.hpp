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
//
// VAN ALBADA (Limiter::kVanAlbada), türevlenebilir sınırlayıcı:
//     ψ(a, b) = [(a² + ε²) b + (b² + ε²) a] / (a² + b² + 2ε²),   ε² = O(Δx³)
// Kaynak: van Albada, van Leer & Roberts, Astron. Astrophys. 108 (1982) 76–84;
// asıl makale açılmadı, biçim ve ε²'nin mertebesi Lu & Tadmor, Commun. Appl.
// Math. Comput. (2024), Denk. (8)'den okundu (23 Ara 2026).
// ε BOYUTSUZLAŞTIRMASI (burada seçildi, kaynakta yok): ε² = κ_c·s², κ_c =
// K·V_c/L³ (V_c hücre hacmi, L ağın boyu: Δx³'ün kendisi), s² = ρ², γp/ρ, p²
// (ρ; hız; p). Böylece ölçek hücrenin kendi durumundandır, başvuru gerekmez.
// NEDEN: minmod'un seçimi (geri fark / ileri fark / 0) iki değer arasında
// atlar; kalıntının türevi orada süreksizdir ve Newton iki parça arasında
// gidip gelir. ÖLÇÜLDÜ (OLCUM_ONARIM.md, R1c).
//
// DONDURMA (Slopes::kRecord / kFrozen): kRecord minmod'un seçimini yazar, kFrozen
// aynı seçimle eğimi yeniden kurar (φ de çağıranda dondurulur).
#pragma once

#include <cmath>
#include <cstddef>
#include <cstdint>

#include "axisym_view.hpp"  // HRMA_FORCE_INLINE
#include "e3_metrics.hpp"
#include "fpe.hpp"
#include "muscl.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::e3 {

enum class Limiter { kMinmod, kNone, kFirstOrder, kVanAlbada };
enum class ShockSensor { kOff, kJst, kContinuous };
enum class Slopes { kLive, kRecord, kFrozen };

// ε² = `soft` > 0. a = b iken tam a; a, b ≪ ε iken ½(a + b).
HRMA_FORCE_INLINE double van_albada(double a, double b, double soft) noexcept {
    const double a2 = a * a + soft;
    const double b2 = b * b + soft;
    return (a2 * b + b2 * a) / (a2 + b2);
}

// minmod'un seçimi: 0 → a, 1 → b, 2 → 0.
HRMA_FORCE_INLINE std::uint8_t minmod_pick(double a, double b, double value) noexcept {
    return static_cast<std::uint8_t>(value == 0.0 ? 2 : (value == a ? 0 : (value == b ? 1 : 2)));
}
HRMA_FORCE_INLINE double picked(unsigned q, double a, double b) noexcept {
    return q == 0 ? a : (q == 1 ? b : 0.0);
}

// Bitişik n yüz: mm, m | p, pp şablonun dört hücresi. phi_m, phi_p yalnız kPhi
// iken, soft_m ve soft_p (iki hücrenin ε²'si) yalnız van Albada'da okunur; pick
// yalnız dondurmada (alt iki bit sol, üst iki bit sağ eğimin seçimi).
template <Limiter kLimiter, bool kPhi, Slopes kMode = Slopes::kLive>
HRMA_FORCE_INLINE void reconstruct_strip(const double* mm, const double* m, const double* p,
                                         const double* pp, const double* phi_m,
                                         const double* phi_p, std::size_t n, double* left,
                                         double* right, const double* soft_m = nullptr,
                                         const double* soft_p = nullptr,
                                         std::uint8_t* pick = nullptr) noexcept {
    for (std::size_t k = 0; k < n; ++k) {
        if constexpr (kLimiter == Limiter::kFirstOrder) {
            left[k] = m[k];
            right[k] = p[k];
        } else {
            const double back = m[k] - mm[k];
            const double mid = p[k] - m[k];
            const double ahead = pp[k] - p[k];
            double sl, sr;
            if constexpr (kLimiter == Limiter::kVanAlbada) {
                sl = van_albada(back, mid, soft_m[k]);
                sr = van_albada(mid, ahead, soft_p[k]);
            } else if constexpr (kLimiter == Limiter::kNone) {
                sl = 0.5 * (back + mid);
                sr = 0.5 * (mid + ahead);
            } else if constexpr (kMode == Slopes::kFrozen) {
                sl = picked(pick[k] & 3u, back, mid);
                sr = picked(pick[k] >> 2u, mid, ahead);
            } else {
                sl = euler::minmod(back, mid);
                sr = euler::minmod(mid, ahead);
                if constexpr (kMode == Slopes::kRecord) {
                    pick[k] = static_cast<std::uint8_t>(minmod_pick(back, mid, sl) |
                                                        (minmod_pick(mid, ahead, sr) << 2u));
                }
            }
            if constexpr (kPhi) {
                sl *= phi_m[k];
                sr *= phi_p[k];
            }
            left[k] = m[k] + 0.5 * sl;
            right[k] = p[k] - 0.5 * sr;
        }
    }
}

// t ∈ [0, 1] → 3t² − 2t³ (C¹ rampa); aralık dışı kırpılır.
inline double smooth_ramp(double t) noexcept {
    const double x = t < 0.0 ? 0.0 : (t > 1.0 ? 1.0 : t);
    return x * x * (3.0 - 2.0 * x);
}

// SÜREKLİ basınç anahtarı (ShockSensor::kContinuous). JST anahtarı "yalnız
// sıkışmada" kuralını işaretle uygular: Δp·u işaret değiştirdiği anda ν sıfırdan
// değerine ATLAR, yani φ ve kalıntı durumun süreksiz fonksiyonudur; Newton orada
// ne kadar küçük adım atarsa atsın kalıntı sıçrar (ÖLÇÜLDÜ, iç şoklu lüle: CFL
// 1e-2'de art arda ret, `cfl_floor`). Burada sıkışma ölçüsü
//     κ = (p₊ − p₋)/(p₊ + p₋) · u/√(u² + (δa)²)
// süreklidir ve ν, κ 0'dan θ_alt'a çıkarken C¹ rampayla açılır; güçlü sıkışmada
// (κ ≥ θ_alt) JST'nin aynısıdır. δ = 0,05 (Mach) ve rampa eşiğinin θ_alt oluşu
// yöntem seçimidir, yayımlanmış bir kaynağı yoktur.
constexpr double kSensorMach = 0.05;
inline double continuous_switch(double p_m, double p_0, double p_p, double vel, double a,
                                double threshold_low) noexcept {
    const double nu = std::fabs(p_p - 2.0 * p_0 + p_m) / (p_p + 2.0 * p_0 + p_m);
    const double soft = kSensorMach * a;
    const double k = (p_p - p_m) / (p_p + p_m) * vel / std::sqrt(vel * vel + soft * soft);
    return nu * smooth_ramp(k / threshold_low);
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
