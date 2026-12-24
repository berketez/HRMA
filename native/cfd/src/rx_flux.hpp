// rx_flux.hpp — çok türlü HLLC yüz akısı: korunumlu ve ÇİFT AKI biçimleri,
// düşük Mach düzeltmesi.
//
// NEDEN ÇİFT AKI: γ ya da R bileşimle değişince tam korunumlu şema temas
// yüzeyinde yapay basınç dalgası üretir (Abgrall, JCP 125, 1996; Karni 1994).
// Çift akı, enerji akısını yüzün iki hücresi için AYRI hesaplar; her hücre
// kendi donmuş (γ*, e0*) değerini iki yüz durumuna da uygular:
//     ρE_K = p_K/(γ*_i − 1) + ρ_K e0*_i + ½ρ_K|u_K|²
// Kaynak: Abgrall & Karni, JCP 169 (2001) 594–623; Billet & Abgrall, Computers
// & Fluids 32 (2003). Bu oturumda okunan anlatım: Ma, Lv & Ihme,
// arXiv:1704.02637, §3 (Denk. 3.4–3.7).
// Bedeli: enerji korunumu ayrıklaştırma düzeyinde bozulur (testte ölçülür:
// test_rx_yanma.py R9). KÜTLE, MOMENTUM ve TÜR akıları iki tarafta
// AYNIDIR: dalga hızları yüzün kendi ses hızlarıyla BİR kez kurulur; hücreye
// göre değişen yalnız enerjidir.
//
// Korunumlu biçim (kConservative) aynı HLLC'yi yüz durumunun GERÇEK enerjisiyle
// kullanır; enerji tam korunur, temas yüzeyinde basınç salınımı kalır. Kararlı,
// ağda çözülmüş alevlerde enerji bütçesi için bu biçim kullanılır.
//
// TÜR AKISI: F_s = F_ρ · Y_s(üst akım) — üst akım, HLLC kütle akısının
// işaretidir (Larrouturou, JCP 95, 1991: pozitiflik koruyan tür akısı;
// kaynak doğrulanmadı). ΣY_yüz = 1 ise ΣF_s = F_ρ.
//
// HLLC: riemann.hpp ile aynı bağıntılar ve aynı dalga hızı kestirimi (Einfeldt,
// Roe ortalamalı); tek γ'da onunla yuvarlama düzeyinde aynıdır. Karışımda
// Roe ses hızı ã² = (γ̃ − 1)(H̃' − ½ũ²), H'_K = a_K²/(γ_K − 1) + ½|u_K|² —
// oluşum entalpisi dalga hızına girmez.
//
// DÜŞÜK MACH: Thornber, Mosedale, Drikakis, Youngs & Williams, JCP 227 (2008)
// 4873–4894: yeniden kurulan hızlar
//     u_L* = ½(u_L + u_R) + ½ z (u_L − u_R),  u_R* = ½(u_L + u_R) − ½ z (u_L − u_R)
//     z = min(1, max(M_L, M_R)).
// Makalenin künyesi ve amacı doğrulandı (özet; arXiv:1911.01617 aynı düzeltmeyi
// HLLC ile kullanıyor); denklem numarası ve z'nin tam biçimi kaynaktan
// OKUNAMADI: kaynak doğrulanmadı. Etkisi testte ölçülür (Gresho girdabı).
#pragma once

#include <algorithm>
#include <cmath>

#include "axisym_view.hpp"
#include "fpe.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::rx {

struct FaceSide {
    double rho;
    double un;
    double ut;
    double p;
    double gamma;  // bu taraftaki hücrenin γ'sı (yalnız ses hızı)
};

struct RxFaceFlux {
    double mass;
    double mom_n;
    double mom_t;
    double energy_l;  // sol hücrenin kullanacağı enerji akısı
    double energy_r;  // sağ hücrenin kullanacağı
};

inline double sound_speed(const FaceSide& s) noexcept {
    return std::sqrt(s.gamma * s.p / s.rho);
}

HRMA_FORCE_INLINE void low_mach_fix(FaceSide& l, FaceSide& r) noexcept {
    const double ml = std::sqrt(l.un * l.un + l.ut * l.ut) / sound_speed(l);
    const double mr = std::sqrt(r.un * r.un + r.ut * r.ut) / sound_speed(r);
    const double z = std::min(1.0, std::max(ml, mr));
    const auto blend = [z](double& a, double& b) noexcept {
        const double mean = 0.5 * (a + b);
        const double half = 0.5 * z * (a - b);
        a = mean + half;
        b = mean - half;
    };
    blend(l.un, r.un);
    blend(l.ut, r.ut);
}

// Seçilmiş HLLC kolu: enerji dışındaki her şey ortak.
struct HllcBranch {
    bool star;
    double rho, un, ut, p, s, s_star, coef;
    double mass, mom_n, mom_t;

    // Kolun hacimsel toplam enerjisi `e` için enerji akısı (e'de doğrusal).
    HRMA_FORCE_INLINE double energy(double e) const noexcept {
        const double f = (e + p) * un;
        if (!star) return f;
        const double e_star = coef * (e / rho + (s_star - un) * (s_star + p / (rho * (s - un))));
        return f + s * (e_star - e);
    }
    HRMA_FORCE_INLINE double kinetic() const noexcept { return 0.5 * rho * (un * un + ut * ut); }
};

HRMA_FORCE_INLINE HllcBranch hllc_branch(const FaceSide& l, const FaceSide& r,
                                         bool& left) noexcept {
    const double a_l = sound_speed(l);
    const double a_r = sound_speed(r);
    const double h_l = a_l * a_l / (l.gamma - 1.0) + 0.5 * (l.un * l.un + l.ut * l.ut);
    const double h_r = a_r * a_r / (r.gamma - 1.0) + 0.5 * (r.un * r.un + r.ut * r.ut);
    const double sq_l = std::sqrt(l.rho);
    const double sq_r = std::sqrt(r.rho);
    const double inv = 1.0 / (sq_l + sq_r);
    const double un_roe = (sq_l * l.un + sq_r * r.un) * inv;
    const double ut_roe = (sq_l * l.ut + sq_r * r.ut) * inv;
    const double h_roe = (sq_l * h_l + sq_r * h_r) * inv;
    const double gm1 = (sq_l * l.gamma + sq_r * r.gamma) * inv - 1.0;
    const double a2 = gm1 * (h_roe - 0.5 * (un_roe * un_roe + ut_roe * ut_roe));
    const double a_roe = std::sqrt(a2 > 0.0 ? a2 : 0.0);
    const double s_l = std::min(l.un - a_l, un_roe - a_roe);
    const double s_r = std::max(r.un + a_r, un_roe + a_roe);
    const double dl = l.rho * (s_l - l.un);
    const double dr = r.rho * (s_r - r.un);
    HllcBranch b;
    b.s_star = (r.p - l.p + l.un * dl - r.un * dr) / (dl - dr);
    left = (s_l >= 0.0) || (b.s_star >= 0.0);
    const FaceSide& k = left ? l : r;
    b.rho = k.rho;
    b.un = k.un;
    b.ut = k.ut;
    b.p = k.p;
    b.s = left ? s_l : s_r;
    b.star = left ? (s_l < 0.0) : (s_r >= 0.0);
    const double denom = b.s - b.s_star;
    const double safe = std::fabs(denom) < 1e-300 ? 1.0 : denom;
    b.coef = b.rho * (b.s - b.un) / safe;
    b.mass = b.rho * b.un;
    b.mom_n = b.rho * b.un * b.un + b.p;
    b.mom_t = b.rho * b.un * b.ut;
    if (b.star) {
        b.mass += b.s * (b.coef - b.rho);
        b.mom_n += b.s * (b.coef * b.s_star - b.rho * b.un);
        b.mom_t += b.s * (b.coef * b.ut - b.rho * b.ut);
    }
    return b;
}

// Çift akı: hücre i'nin enerji akısı = duyulur + kinetik kısım + e0*_i · F_ρ.
HRMA_FORCE_INLINE RxFaceFlux double_flux(const FaceSide& l, const FaceSide& r, double gamma_l,
                                         double e0_l, double gamma_r, double e0_r) noexcept {
    bool left = false;
    const HllcBranch b = hllc_branch(l, r, left);
    const double kin = b.kinetic();
    const double el = b.energy(b.p / (gamma_l - 1.0) + kin);
    const double er = gamma_l == gamma_r ? el : b.energy(b.p / (gamma_r - 1.0) + kin);
    return {b.mass, b.mom_n, b.mom_t, el + e0_l * b.mass, er + e0_r * b.mass};
}

// Korunumlu: üst akım tarafının gerçek iç enerjisi (J/kg) işlevle istenir.
template <class InternalEnergy>
HRMA_FORCE_INLINE RxFaceFlux conservative_flux(const FaceSide& l, const FaceSide& r,
                                               const InternalEnergy& internal_energy) {
    bool left = false;
    const HllcBranch b = hllc_branch(l, r, left);
    const double e = b.energy(b.rho * internal_energy(left) + b.kinetic());
    return {b.mass, b.mom_n, b.mom_t, e, e};
}

}  // namespace hrma::native::rx
