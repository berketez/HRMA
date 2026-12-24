// boundary.hpp — eksenel simetrik Euler sınır durumları (hayalet hücreler).
//
// KAYNAKLAR (kâhinle aynı künyeler; kaynak doğrulanmadı — bu oturumda
// yayınlar yeniden açılmadı, formüller hrma/cfd/euler_core.py'den taşındı):
//   * Giriş (rezervuar, Riemann değişmezi): Blazek, "Computational Fluid
//     Dynamics: Principles and Applications", 3. baskı §8.4; Whitfield &
//     Janus, AIAA-84-1552 (1984). Kâhin: inlet_state_from_stagnation.
//   * Çıkış: normal Mach ≥ 1 → sıfırıncı mertebe dışdeğerleme; ses-altı ve
//     Pb verilmişse statik basınç Pb. İsteğe bağlı karakteristik biçim ve
//     'core_pressure' çapası (Blazek §8.4 uyumluluk bağıntıları). Kâhin:
//     _outlet_state.
//   * Kayma duvarı yıldız basıncı (iki-genişleme, TRRS): Toro, 3. baskı,
//     §4.3.2 Eş. 4.46'nın simetrik hâli; Lean: HRMA.wallStarTR_pos. Kâhin:
//     wall_star_pressure_trrs.
//
// SINIR MERTEBESİ (boundary_order; kâhin euler_core.py aynı adla):
//   1  hayalet komşu hücrenin (ya da ondan kurulan durumun) kopyası; sınır
//      yüzü değeri O(h).
//   2  sınır yüzü değeri iki iç hücreden doğrusal dışdeğer (1,5w₁ − 0,5w₂),
//      hayalet 2b − w₁. Girişte dışdeğerlenen durum değil GİDEN DEĞİŞMEZDİR:
//      J⁻_b = 1,5J⁻₁ − 0,5J⁻₂ (yarı iki komşu hücrede uydurma durum kurulmaz).
//      Kayma duvarında ρ, p ve teğet hız dışdeğerlenir, dik hız yansır.
//      Giriş HÜCRESİNİN eksenel eğimi sınırlanmaz, iki farkın ortalamasıdır:
//      2(w₁ − b) ile w₂ − w₁ pürüzsüz akışta O(h²)'ye kadar EŞİTTİR; minmod
//      ikisi arasında zıplar, hata 5 kat büyür ve ayrık denklemin sahte ikinci
//      bir kararlı çözümüne gidilir (ölçüldü, üretilmiş çözüm).
//      Çıkış hücresinin eğimi yalnız İÇERİDEN alınır (w_n − w_{n−1}): çıkış yüzünün
//      sol durumu dışdeğer, sağ durumu b'dir. Basınç koşulu akıya yalnız sağ
//      durumdan girer; HLLC'de onun payı M_n → 1'de sıfıra iner, yani ses altı ⟷
//      ses üstü geçişindeki sıçrama basınç farkıyla küçülür. Aynı nedenle
//      core_pressure çapası son ses üstü hücrenin değil SES NOKTASININ basıncıdır
//      (iki komşu hücre arasında M_n'e göre doğrusal; geçiş orada süreklidir),
//      viskoz katmanın çıkış yüzü de basınç dayatılmamış dışdeğer durumdur.
//      Ölçüldü (üretilmiş çözüm, 24×12, çapa): eğim b'ye bağlıyken artık 8,0e-4'te
//      duruyordu, bu biçimde 6,6e-7'ye indi.
//      Duvar hücresinin radyal eğimi de yalnız içeriden alınır: hayaletle kurulan
//      fark hız bileşenlerinde yine O(h²)'ye kadar eşittir ve minmod'un zıplaması
//      artığı tolerans düzeyinde tutar (ölçüldü: katı örneği 60×12, 20 000 adımda
//      en küçük artık 1,3e-9; içeriden alınınca 9,9e-11).
//      Şok sensörünün φ çarpanı bu hücrelere de uygulanır.
//      Türetim Taylor açılımıdır; deneysel katsayı yoktur.
//   POZİTİFLİK: ρ ve p'nin hayaleti 0'da tutulur (hayalet = maks(2w₁ − w₂, 0),
//   yüz = maks(1,5w₁ − 0,5w₂, 0,5w₁)). Sınır SÜREKLİDİR: w₂ ≤ 2w₁ iken hiç
//   dokunmaz, dal değiştirip eski davranışa atlamaz.
#pragma once

#include <cmath>
#include <cstddef>

#include "axisym_view.hpp"
#include "fpe.hpp"
#include "gas.hpp"
#include "span_checked.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::euler {

// Tek hücrenin ilkel durumu.
struct PrimState {
    double rho;
    double uz;
    double ur;
    double p;
};

// Rezervuar girişinin satır-sabit katsayıları (γ, R, P0, T0'dan bir kez).
struct Reservoir {
    double gamma;
    double R;
    double P0;
    double T0;
    double a0;     // rezervuar ses hızı
    double k;      // 2/(γ−1)
    double j_min;  // durgun rezervuar ucu: −k·a0
    double j_max;  // vakuma genleşme ucu: a0·√k
    double expo;   // γ/(γ−1)

    Reservoir(double gamma_, double R_, double P0_, double T0_) noexcept
        : gamma(gamma_), R(R_), P0(P0_), T0(T0_),
          a0(std::sqrt(gamma_ * R_ * T0_)),
          k(2.0 / (gamma_ - 1.0)),
          j_min(-k * a0),
          j_max(a0 * std::sqrt(2.0 / (gamma_ - 1.0))),
          expo(gamma_ / (gamma_ - 1.0)) {}
};

// Giden C⁻ değişmezi J⁻ = u − 2a/(γ−1) içeriden; durma entalpisi ve entropi
// rezervuardan. J⁻ fiziksel banda ([−2a0/(γ−1), a0·√(2/(γ−1))]) kırpılır —
// kâhinle aynı beyanlı bant. Bandın vakum ucunda a_b = 0 olur ve durum
// tanımsızdır: kâhin NaN üretir, burada adlı istisna.
inline double inlet_invariant(const PrimState& interior, const Reservoir& res) noexcept {
    const double a_int = sound_speed(interior.rho, interior.p, res.gamma);
    return interior.uz - res.k * a_int;
}

inline PrimState inlet_from_invariant(double j_minus, const Reservoir& res, std::size_t j) {
    const double g = res.gamma;
    j_minus = j_minus < res.j_min ? res.j_min : (j_minus > res.j_max ? res.j_max : j_minus);
    const double disc = (g + 1.0) / (g - 1.0) * res.a0 * res.a0 -
                        0.5 * (g - 1.0) * (j_minus * j_minus);
    const double a_b = (g - 1.0) / (g + 1.0) * (-j_minus + std::sqrt(disc));
    const double u_b = j_minus + res.k * a_b;
    const double temp = a_b * a_b / (g * res.R);
    if (!(a_b > 0.0) || !(temp > 0.0)) {
        throw_nonphysical("giriş sınırı: rezervuar vakuma genleşti", 0, j, 0.0, 0.0);
    }
    const double p = res.P0 * std::pow(temp / res.T0, res.expo);
    const double rho = p / (res.R * temp);
    if (!physical(rho, p)) {
        throw_nonphysical("giriş sınırı", 0, j, rho, p);
    }
    return {rho, u_b, 0.0, p};
}

inline PrimState inlet_state(const PrimState& interior, const Reservoir& res, std::size_t j) {
    return inlet_from_invariant(inlet_invariant(interior, res), res, j);
}

// İkinci mertebe giriş: w1 ilk, w2 ikinci iç hücre.
inline PrimState inlet_state_second(const PrimState& w1, const PrimState& w2,
                                    const Reservoir& res, std::size_t j) {
    return inlet_from_invariant(1.5 * inlet_invariant(w1, res) - 0.5 * inlet_invariant(w2, res),
                                res, j);
}

// Pozitif büyüklüğün (ρ, p) sınır yüzüne ve hayalete doğrusal dışdeğeri; w1
// sınıra komşu, w2 ondan içerideki hücre.
inline double extrapolate_face(double w1, double w2) noexcept {
    const double f = 1.5 * w1 - 0.5 * w2;
    const double lo = 0.5 * w1;
    return f < lo ? lo : f;
}
inline double extrapolate_ghost(double w1, double w2) noexcept {
    const double q = 2.0 * w1 - w2;
    return q < 0.0 ? 0.0 : q;
}

// Sınır yüzünün dışdeğer durumu (çıkışın ikinci mertebe girdisi).
inline PrimState extrapolate_face(const PrimState& w1, const PrimState& w2) noexcept {
    return {extrapolate_face(w1.rho, w2.rho), 1.5 * w1.uz - 0.5 * w2.uz,
            1.5 * w1.ur - 0.5 * w2.ur, extrapolate_face(w1.p, w2.p)};
}

inline double normal_mach(const PrimState& w, double nz, double nr, double g) noexcept {
    return (w.uz * nz + w.ur * nr) / sound_speed(w.rho, w.p, g);
}

// Basıncı p_b'ye imlenen çıkış hayaleti: ρ ve u giden entropi/akustik
// dalgaların uyumluluğundan.
//   ρ_b = ρ_i + (p_b − p_i)/c²,  u_b = u_i + n̂ (p_i − p_b)/(ρ_i c)
inline PrimState outlet_characteristic(const PrimState& w, double nz, double nr, double p_b,
                                       double g, std::size_t i, std::size_t j) {
    const double c = sound_speed(w.rho, w.p, g);
    const double dp = p_b - w.p;
    const double k = -dp / (w.rho * c);
    const PrimState out{w.rho + dp / (c * c), w.uz + k * nz, w.ur + k * nr, p_b};
    if (!physical(out.rho, out.p)) {
        throw_nonphysical("çıkış sınırı (karakteristik)", i, j, out.rho, out.p);
    }
    return out;
}

// --- Pb'nin akıya doğrudan yazılması (OutletFlux::kPressure) -----------------
//
// Ses altı çıkış yüzünün durumu iki dalda tek kuralla kurulur: içeriden YALNIZ giden
// akustik uyumluluk (dp + ρ_i a_i du_n = 0) gelir.
//   çıkan gaz (u_b ≥ 0): p_b = Pb; entropi, teğet hız içeriden (outlet_characteristic).
//   giren gaz (u_b < 0): ortam haznesinin gazıdır. Durma sıcaklığı T_a, durma basıncı
//     Pb; p_b = Pb[1 − (γ−1)/2·u_b²/a_a²]^(γ/(γ−1)), teğet hız 0, emiş ses hızında
//     boğulur. Aynı bağıntı çok bloklu çözücüdedir (solver_multiblock.hpp
//     entrained_state); orada ölçülen gerekçe: uzak alan değişmezleri entropi
//     sıçramasında (sıcak jet ⟷ soğuk ortam) yanlış hız verir.
// SÜREKLİLİK: yüz akısı Riemann çözücüsünden değil F(b)·S'den alınır. u_b → 0'da
// iki daldan da F = (0, Pb·n̂, 0) kalır: kütle akısı sıfır olduğu için yoğunluğun ve
// durma entalpisinin sıçraması akıya GİRMEZ. (Riemann akısında sağ durumun
// yoğunluğu dalga hızını değiştirir, akı u_b = 0'da sıçrar.)
struct OutletFace {
    PrimState state;
    double weight;  // F(b)'nin payı; kalanı eski Riemann akısı
};

inline PrimState outlet_entrained(const PrimState& w, double nz, double nr, double p_a,
                                  double T_a, double R, double g) noexcept {
    const double g1 = g - 1.0;
    const double a_a = std::sqrt(g * R * T_a);
    const double rho_a = p_a / (R * T_a);
    const double z = w.rho * sound_speed(w.rho, w.p, g);
    const double drive = w.p + z * (w.uz * nz + w.ur * nr);
    const double choke = -a_a * std::sqrt(2.0 / (g + 1.0));
    double u = 0.0;
    double p = p_a;
    for (int k = 0; k < 50; ++k) {  // sol − sağ u'da artan ve içbükey: Newton tek köke gider
        const double f = p - (drive - z * u);
        const double rho = rho_a * std::pow(p / p_a, 1.0 / g);
        double next = u - f / (z - rho * u);
        next = next < choke ? choke : (next > 0.0 ? 0.0 : next);
        const double step = std::fabs(next - u);
        u = next;
        p = p_a * std::pow(1.0 - 0.5 * g1 * u * u / (a_a * a_a), g / g1);
        if (step <= 1.0e-13 * a_a) {
            break;
        }
    }
    return {rho_a * std::pow(p / p_a, 1.0 / g), u * nz, u * nr, p};
}

// Yön değiştiren yüzde iki dalın yoğunluğu ve durma entalpisi |u_b| ≤ δ·a_i bandında
// düzgün (smoothstep) karıştırılır: akı zaten süreklidir, bu türevini de sürekli yapar
// (Newton kırıkta iki dal arasında zıplıyordu). δ algoritma seçimidir; band dışında
// iki dal da değişmez. Karışımda basınç ve hız AYNI uyumluluktandır, yalnız ρ karışır.
inline constexpr double kOutletReversalBand = 0.02;

// M_n ≤ kOutletMachFull'da pay 1, M_n = 1'de 0 (iki uçta eğimi de sıfır): ses üstü
// yüz değişmez. Eşik algoritma seçimidir; deneysel katsayı değildir.
inline constexpr double kOutletMachFull = 0.75;

// T_a ≤ 0: ortam sıcaklığı verilmemiş; emiş olursa NonPhysicalState.
inline OutletFace outlet_pressure_face(const PrimState& w, double nz, double nr, double p_a,
                                       double T_a, double R, double g, std::size_t i,
                                       std::size_t j) {
    const double c = sound_speed(w.rho, w.p, g);
    const double un = w.uz * nz + w.ur * nr;
    const double mach = un / c;
    double t = (1.0 - mach) / (1.0 - kOutletMachFull);
    t = t < 0.0 ? 0.0 : (t > 1.0 ? 1.0 : t);
    const double weight = t * t * (3.0 - 2.0 * t);
    const double ub = un + (w.p - p_a) / (w.rho * c);  // çıkan dalın yüz hızı
    const double band = kOutletReversalBand * c;
    if (ub >= band || (ub >= 0.0 && !(T_a > 0.0))) {
        return {outlet_characteristic(w, nz, nr, p_a, g, i, j), weight};
    }
    if (!(T_a > 0.0)) {
        throw_nonphysical("çıkışta geri akış var ama ortam sıcaklığı verilmemiş "
                          "(outlet_ambient_T0)", i, j, w.rho, w.p);
    }
    if (ub <= -band) {
        return {outlet_entrained(w, nz, nr, p_a, T_a, R, g), weight};
    }
    PrimState out = ub >= 0.0 ? outlet_characteristic(w, nz, nr, p_a, g, i, j)
                              : outlet_entrained(w, nz, nr, p_a, T_a, R, g);
    const double inside = w.rho + (p_a - w.p) / (c * c);  // çıkan dalın yoğunluğu
    const double outside = p_a / (R * T_a);
    double x = 0.5 * (1.0 + ub / band);
    x = x * x * (3.0 - 2.0 * x);
    out.rho = x * inside + (1.0 - x) * (ub >= 0.0 ? outside : out.rho);
    return {out, weight};
}

// Ses noktasının basıncı: ses üstü (m0 ≥ 1, p0) ve ses altı (m1 < 1, p1) komşu
// arasında M_n'e göre doğrusal. m1 → 1'de p1, m0 → 1'de p0: süreklidir.
inline double sonic_pressure(double m0, double p0, double m1, double p1) noexcept {
    const double t = (m0 - 1.0) / (m0 - m1);
    return p0 + t * (p1 - p0);
}

// Eksen aynası: ρ, u_z, p çift; u_r tek.
inline PrimState mirror_axis(const PrimState& w) noexcept { return {w.rho, w.uz, -w.ur, w.p}; }

// Kayma duvarı aynası: yalnız duvar-normal bileşen yansır.
inline PrimState mirror_wall_slip(const PrimState& w, double nz, double nr) noexcept {
    const double vn = w.uz * nz + w.ur * nr;
    return {w.rho, w.uz - 2.0 * vn * nz, w.ur - 2.0 * vn * nr, w.p};
}

// Kaymaz duvar aynası (viskoz koşunun MUSCL hayaleti): iki bileşen de yansır.
inline PrimState mirror_wall_noslip(const PrimState& w) noexcept {
    return {w.rho, -w.uz, -w.ur, w.p};
}

// İkinci mertebe duvar hayaletleri: ρ ve p doğrusal; kayma duvarında teğet hız
// doğrusal, dik hız ayna; kaymaz duvarda hız ayna (yüz değeri zaten 0'dır).
inline PrimState extrapolate_wall_slip(const PrimState& w1, const PrimState& w2, double nz,
                                       double nr) noexcept {
    const double qz = 2.0 * w1.uz - w2.uz;
    const double qr = 2.0 * w1.ur - w2.ur;
    const double vn = (qz * nz + qr * nr) + (w1.uz * nz + w1.ur * nr);
    return {extrapolate_ghost(w1.rho, w2.rho), qz - vn * nz, qr - vn * nr,
            extrapolate_ghost(w1.p, w2.p)};
}
inline PrimState extrapolate_wall_noslip(const PrimState& w1, const PrimState& w2) noexcept {
    return {extrapolate_ghost(w1.rho, w2.rho), -w1.uz, -w1.ur, extrapolate_ghost(w1.p, w2.p)};
}

// p* = p·[1 + (γ−1)M_n/2]^(2γ/(γ−1)); taban ≤ 0 (vakum) → 0.
inline double wall_star_pressure(double p, double mach_n, double g) noexcept {
    const double base = 1.0 + 0.5 * (g - 1.0) * mach_n;
    return base > 0.0 ? p * std::pow(base, 2.0 * g / (g - 1.0)) : 0.0;
}

}  // namespace hrma::native::euler
