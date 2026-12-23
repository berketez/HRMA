// ambient_bc.hpp — ortam (durgun hava / düşük eş akış) uzak alanı, basınç
// çıkışı, duvar ve eksen hayaletleri (COKBLOK).
//
// Durumlar İLKEL (ρ, u_z, u_r, p), kalorik mükemmel gaz, sabit γ. n̂ her zaman
// bloğun DIŞINA bakar; u_n > 0 çıkış, u_n < 0 giriştir. Sınır durumu b iki
// hayalet katmana da yazılır (Python residual_axisym'in w_in/w_out kuralı).
//
// 1. UZAK ALAN, kCharacteristic (dalga geçirgen). Yüze dik 1B Euler'in iki
//    akustik değişmezi:
//        R⁺ = u_n,i + 2a_i/(γ−1)      (içeriden)
//        R⁻ = u_n,∞ − 2a_∞/(γ−1)      (ortamdan)
//        u_n,b = (R⁺ + R⁻)/2,   a_b = (γ−1)/4 · (R⁺ − R⁻)
//    entropi p/ρ^γ ve teğet hız: u_n,b ≥ 0 ise içeriden, değilse ortamdan.
//    BİRİNCİL KAYNAK (metin okundu, 22 Ara 2026): Krist, Biedron, Rumsey,
//    CFL3D User's Manual, NASA/TM-1998-208444, §6.1.4 (bctype 1003), s. 84-85,
//    Denk. 6-6…6-10. Süpersonik dallar (kaynakta ayrı yazılmaz; karakteristik
//    sayımından): u_n,i ≥ a_i → tümü içeriden; u_n,∞ ≤ −a_∞ → tümü ortamdan.
//    Homentropik giden basit dalgada R⁻ zaten ortam değeridir → b = iç durum,
//    yani dik gelen dalga için yansıma YOKTUR (test_mb_ambient.py).
//
// 2. UZAK ALAN, kStagnantReservoir (durgun ortamın KARARLI hâli). Kip 1
//    kararlı emişte tutarsızdır: R⁻ sabitken p_b − p_a ≈ −ρ_a a_a |u_n|
//    (Mach'ta BİRİNCİ mertebe), oysa durgun havadan kararlı emişte Bernoulli
//    −½ρ_a u² verir. Bu kipte giriş durma koşullarından kurulur:
//        h_0 = a_a²/(γ−1) = a_b²/(γ−1) + u_n,b²/2,  s_b = s_a,
//        R⁺ = u_n,b + 2a_b/(γ−1)  (içeriden)
//    (hrma/cfd/euler_core.py inlet_state_from_stagnation'ın n̂ dışa bakan
//    hâli; J⁻ = −R⁺) ve çıkışta statik basınç p_a (madde 3). Yalnız eş akış
//    SIFIRKEN tanımlı; aksi adlı ret. Dalga geçirgen DEĞİLDİR.
//
// 3. BASINÇ ÇIKIŞI. u_n ≥ a: dışdeğerleme. 0 ≤ u_n < a: p_b = p_a,
//        ρ_b = ρ_i + (p_b − p_i)/a_i²,  u_b = u_i + n̂ (p_i − p_b)/(ρ_i a_i)
//    (giden entropi ve akustik dalga uyumluluğu). KAYNAK: hrma/cfd/
//    euler_core.py _outlet_state karakteristik dalı; orada verilen künye
//    Blazek 2. bs. §8.4 — kitabın metnine bu kulvarda ulaşılamadı, "kaynak
//    doğrulanmadı". Bağıntılar doğrusallaştırılmış uyumluluktur (dp − a² dρ =
//    0; dp + ρ a du_n = 0) ve testte bu iki özdeşlikle sınanır. u_n < 0 (geri
//    akış): ortam havası girer → uzak alan durumu (seçili kip).
//
// 4. DUVAR / EKSEN hayaletleri: Python _mirror_wall ve _mirror_axis (aynı
//    işlem sırası). Duvar yüzünün AKISI hayaletten hesaplanmaz; analitik
//    [0, p* S, 0] kurulur (slip_wall_flux) — hava geçirmezlik yapısaldır.
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <string>

#include "fpe.hpp"
#include "mb_exchange.hpp"
#include "mb_grid.hpp"
#include "mb_topology.hpp"
#include "span_checked.hpp"

// Dosya kapsamlı FENV (fpe.hpp kuralı): ilk işlev tanımından önce.
HRMA_FENV_ACCESS_FILE

namespace hrma::native::mb {

using Prim = std::array<double, kNumVars>;  // ρ, u_z, u_r, p

enum class FarFieldMode : int { kCharacteristic = 0, kStagnantReservoir = 1 };

struct Ambient {
    Prim state{};  // ρ_a, u_∞ (eksenel), 0, p_a
    FarFieldMode mode = FarFieldMode::kCharacteristic;
};

inline void require_gamma(double gamma) {
    if (!std::isfinite(gamma) || !(gamma > 1.0)) {
        throw MultiBlockError("durum/gamma", "γ > 1 ve sonlu olmalı; gelen " +
                                                 detail::num(gamma));
    }
}

// Sonluluk ÖNCE: debug tuzağı NaN karşılaştırmasını sinyalle keser, adlı ret
// kaybolurdu (isfinite bayrak kaldırmaz).
inline bool physical(const Prim& w) noexcept {
    return std::isfinite(w[0]) && std::isfinite(w[1]) && std::isfinite(w[2]) &&
           std::isfinite(w[3]) && w[0] > 0.0 && w[3] > 0.0;
}

inline double sound_speed(const Prim& w, double gamma) noexcept {
    return std::sqrt(gamma * w[3] / w[0]);
}

// (p_a, T_a, R, u_∞) → ortam. Eş akış eksenel (+z).
inline Ambient make_ambient(double p_pa, double t_k, double gas_constant,
                            double coflow_speed, FarFieldMode mode) {
    const auto positive = [](double v) { return std::isfinite(v) && v > 0.0; };
    if (!positive(p_pa) || !positive(t_k) || !positive(gas_constant) ||
        !std::isfinite(coflow_speed)) {
        throw MultiBlockError("ortam/parametre",
                              "p_a, T_a, R pozitif; eş akış hızı sonlu olmalı");
    }
    if (mode == FarFieldMode::kStagnantReservoir && coflow_speed != 0.0) {
        throw MultiBlockError("ortam/kip",
                              "durgun rezervuar kipi yalnız eş akış sıfırken "
                              "tanımlı; eş akışta 'characteristic' kullanın");
    }
    Ambient a;
    a.state = Prim{p_pa / (gas_constant * t_k), coflow_speed, 0.0, p_pa};
    a.mode = mode;
    return a;
}

// ref durumunun izantropu üstünde ses hızı a_b, normal hız un_b.
inline Prim isentropic_state(const Prim& ref, double un_ref, double a_ref,
                             double un_b, double a_b, double nz, double nr,
                             double gamma) noexcept {
    const double q = a_b / a_ref;
    const double e = 2.0 / (gamma - 1.0);
    const double dun = un_b - un_ref;
    return Prim{ref[0] * std::pow(q, e), ref[1] + dun * nz, ref[2] + dun * nr,
                ref[3] * std::pow(q, gamma * e)};
}

// Kip 1 (başlık). Vakum (a_b ≤ 0) adlı ret: tabanlama yok.
inline Prim far_field_characteristic(const Prim& wi, const Prim& wa, double nz,
                                     double nr, double gamma) {
    const double a_i = sound_speed(wi, gamma);
    const double a_a = sound_speed(wa, gamma);
    const double un_i = wi[1] * nz + wi[2] * nr;
    const double un_a = wa[1] * nz + wa[2] * nr;
    if (un_i >= a_i) {
        return wi;
    }
    if (un_a <= -a_a) {
        return wa;
    }
    const double k = 2.0 / (gamma - 1.0);
    const double r_plus = un_i + k * a_i;
    const double r_minus = un_a - k * a_a;
    const double un_b = 0.5 * (r_plus + r_minus);
    const double a_b = 0.25 * (gamma - 1.0) * (r_plus - r_minus);
    if (!(a_b > 0.0)) {
        throw MultiBlockError("uzak_alan/vakum",
                              "karakteristik sınır ses hızı pozitif değil (iç akış "
                              "sınırdan vakum sınırını aşan hızla uzaklaşıyor)");
    }
    return un_b >= 0.0
               ? isentropic_state(wi, un_i, a_i, un_b, a_b, nz, nr, gamma)
               : isentropic_state(wa, un_a, a_a, un_b, a_b, nz, nr, gamma);
}

// Madde 3'ün ses-altı çıkış bağıntıları (u_n ≥ a: dışdeğerleme).
inline Prim outflow_at_pressure(const Prim& wi, double p_b, double nz, double nr,
                                double gamma) {
    const double a_i = sound_speed(wi, gamma);
    const double un_i = wi[1] * nz + wi[2] * nr;
    if (un_i >= a_i) {
        return wi;
    }
    const double dp = p_b - wi[3];
    const double coef = -dp / (wi[0] * a_i);
    const Prim wb{wi[0] + dp / (a_i * a_i), wi[1] + coef * nz, wi[2] + coef * nr,
                  p_b};
    if (!(wb[0] > 0.0)) {
        throw MultiBlockError("cikis/negatif_yogunluk",
                              "ses-altı çıkışta p_ortam/p_iç oranı doğrusal "
                              "uyumluluğun dışında (ρ_b ≤ 0)");
    }
    return wb;
}

// Kip 2 (başlık). Dal seçimi: p_b = p_a için doğrusal normal hız adayı
// u_n* = u_n,i + (p_i − p_a)/(ρ_i a_i); u_n* ≥ 0 çıkış, < 0 emiş.
inline Prim far_field_stagnant(const Prim& wi, const Prim& wa, double nz,
                               double nr, double gamma) {
    const double a_i = sound_speed(wi, gamma);
    const double un_i = wi[1] * nz + wi[2] * nr;
    if (un_i + (wi[3] - wa[3]) / (wi[0] * a_i) >= 0.0) {
        return outflow_at_pressure(wi, wa[3], nz, nr, gamma);
    }
    const double a_0 = sound_speed(wa, gamma);  // ortam durgun: a_a = a_0
    const double k = 2.0 / (gamma - 1.0);
    // Uçlar Python kâhinindekiyle aynı: durgun rezervuar (R⁺ = k a_0) ve
    // vakuma genleşme (R⁺ = −a_0 √k).
    const double r_plus =
        std::clamp(un_i + k * a_i, -a_0 * std::sqrt(k), k * a_0);
    const double disc = (gamma + 1.0) / (gamma - 1.0) * a_0 * a_0 -
                        0.5 * (gamma - 1.0) * r_plus * r_plus;
    const double a_b =
        (gamma - 1.0) / (gamma + 1.0) * (r_plus + std::sqrt(disc));
    if (!(a_b > 0.0)) {
        throw MultiBlockError("uzak_alan/vakum",
                              "durgun ortam emişi vakum sınırına ulaştı");
    }
    const double un_b = r_plus - k * a_b;
    return isentropic_state(wa, 0.0, a_0, un_b, a_b, nz, nr, gamma);
}

inline Prim far_field_state(const Prim& wi, const Ambient& amb, double nz,
                            double nr, double gamma) {
    return amb.mode == FarFieldMode::kStagnantReservoir
               ? far_field_stagnant(wi, amb.state, nz, nr, gamma)
               : far_field_characteristic(wi, amb.state, nz, nr, gamma);
}

// Basınç çıkışında emiş (yalnız durgun ortam). Uzak alanın R± değişmezleri iki
// yanın entropisi eşitse karşılaştırılabilir; sıcak jet gazı −1 m/s dönerken
// (800 K, p = p_a, ortam 207 K) o koşul +1434 m/s ve 0,04 p_a veriyordu (ölçüldü).
// İçeriden yalnız dp + ρ a du_n = 0, ortamdan durma entalpisi ve entropi alınır;
// u_b = 0'da çıkış dalıyla süreklidir, emiş ses hızında boğulur.
inline Prim entrained_state(const Prim& wi, const Prim& wa, double nz, double nr,
                                double gamma) {
    const double g1 = gamma - 1.0;
    const double a_a = sound_speed(wa, gamma);
    const double z = wi[0] * sound_speed(wi, gamma);
    const double drive = wi[3] + z * (wi[1] * nz + wi[2] * nr);
    const double choke = -a_a * std::sqrt(2.0 / (gamma + 1.0));
    double u = 0.0;
    double p = wa[3];
    for (int k = 0; k < 50; ++k) {
        const double f = p - (drive - z * u);
        const double rho = wa[0] * std::pow(p / wa[3], 1.0 / gamma);
        double next = u - f / (z - rho * u);
        next = next < choke ? choke : (next > 0.0 ? 0.0 : next);
        const double step = std::fabs(next - u);
        u = next;
        p = wa[3] * std::pow(1.0 - 0.5 * g1 * u * u / (a_a * a_a), gamma / g1);
        if (step <= 1.0e-13 * a_a) {
            break;
        }
    }
    return Prim{wa[0] * std::pow(p / wa[3], 1.0 / gamma), u * nz, u * nr, p};
}

inline Prim pressure_outlet_state(const Prim& wi, const Ambient& amb, double nz,
                                  double nr, double gamma) {
    const double a_i = sound_speed(wi, gamma);
    const double un = wi[1] * nz + wi[2] * nr;
    if (un >= 0.0 || un + (wi[3] - amb.state[3]) / (wi[0] * a_i) >= 0.0) {
        return outflow_at_pressure(wi, amb.state[3], nz, nr, gamma);
    }
    return amb.state[1] != 0.0 ? far_field_state(wi, amb, nz, nr, gamma)  // eş akış
                               : entrained_state(wi, amb.state, nz, nr, gamma);
}

// Python _mirror_wall ('slip' ve 'noslip'), aynı işlem sırası.
inline Prim mirror_wall(const Prim& w, double nz, double nr, bool noslip) noexcept {
    if (noslip) {
        return Prim{w[0], -w[1], -w[2], w[3]};
    }
    const double vn = w[1] * nz + w[2] * nr;
    return Prim{w[0], w[1] - 2.0 * vn * nz, w[2] - 2.0 * vn * nr, w[3]};
}

// Kayma duvarı yıldız basıncı: hrma/cfd/euler_core.py wall_star_pressure_trrs
// (Toro 3. bs. §4.3.2 iki-genişleme biçimi; künye Python'dan, kitap metni bu
// kulvarda okunmadı). un DIŞA bakan normal hızdır; taban ≤ 0 → 0 (vakum).
inline double wall_star_pressure(double p, double mach_n, double gamma) noexcept {
    const double base = 1.0 + 0.5 * (gamma - 1.0) * mach_n;
    return p * std::pow(base > 0.0 ? base : 0.0, 2.0 * gamma / (gamma - 1.0));
}

// Duvar yüzünün akısı, +i / +j yönlü yüz kuralında: [0, p* S_z, p* S_r, 0].
// w_edge: yüzün AKIŞKAN tarafındaki yeniden kurulmuş durum; n̂ dışa; area 2π
// dahil. MIN yüzlerinde S = −n̂·area olduğundan işaret −1'dir.
inline Prim slip_wall_flux(const Prim& w_edge, double nz, double nr, double area,
                           bool max_side, double gamma) noexcept {
    const double un = w_edge[1] * nz + w_edge[2] * nr;
    const double ps =
        wall_star_pressure(w_edge[3], un / sound_speed(w_edge, gamma), gamma);
    const double sign = max_side ? 1.0 : -1.0;
    return Prim{0.0, sign * (ps * nz * area), sign * (ps * nr * area), 0.0};
}

// Bütün hayaletler: önce arayüz kopyaları, sonra sınır yamaları. kExternal
// yamalara DOKUNULMAZ (çağıran doldurur). w[b]: ilkel SoA [4][ni][nj].
inline void fill_ghosts(MultiBlockDomain& dom, const double* const* w, double gamma,
                        const Ambient& amb) {
    HRMA_FPE_SCOPE(guard, "ambient_bc.fill_ghosts");
    require_gamma(gamma);
    if (!physical(amb.state)) {
        throw MultiBlockError("ortam/parametre", "ortam durumu fiziksel değil");
    }
    const Topology& topo = dom.topology();
    GhostStore& ghosts = dom.ghosts();
    exchange_interfaces(topo, w, ghosts);
    for (const Patch& p : topo.patches()) {
        if (p.kind == PatchKind::kInterface || p.kind == PatchKind::kExternal) {
            continue;
        }
        const BlockExtent& e = topo.extent(p.block);
        const std::size_t nc = e.num_cells();
        const span_checked<const double> src(w[p.block], kNumVars * nc);
        const SideGeometry& sg = dom.grid(p.block).sides[side_index(p.side)];
        const bool mirror = p.kind == PatchKind::kAxis ||
                            p.kind == PatchKind::kSlipWall ||
                            p.kind == PatchKind::kNoSlipWall;
        for (std::size_t t = p.begin; t < p.end; ++t) {
            const double nz = sg.nz.at(t);
            const double nr = sg.nr.at(t);
            Prim wb{};
            for (std::size_t g = 0; g < kGhostLayers; ++g) {
                if (g == 0 || mirror) {
                    const std::size_t c = e.cell_at_depth(p.side, g, t);
                    const Prim wi{src[c], src[nc + c], src[2 * nc + c],
                                  src[3 * nc + c]};
                    if (!physical(wi)) {
                        throw MultiBlockError(
                            "durum/fiziksel_degil",
                            topo.label(p.block, p.side) + ", " + std::to_string(t) +
                                ". hücre: ρ, p pozitif ve bütün bileşenler sonlu "
                                "olmalı");
                    }
                    switch (p.kind) {
                        case PatchKind::kAxis:
                            wb = Prim{wi[0], wi[1], -wi[2], wi[3]};
                            break;
                        case PatchKind::kSlipWall:
                            wb = mirror_wall(wi, nz, nr, false);
                            break;
                        case PatchKind::kNoSlipWall:
                            wb = mirror_wall(wi, nz, nr, true);
                            break;
                        case PatchKind::kFarField:
                            wb = far_field_state(wi, amb, nz, nr, gamma);
                            break;
                        case PatchKind::kPressureOutlet:
                            wb = pressure_outlet_state(wi, amb, nz, nr, gamma);
                            break;
                        case PatchKind::kInterface:
                        case PatchKind::kExternal:
                            break;
                    }
                }
                for (std::size_t v = 0; v < kNumVars; ++v) {
                    ghosts.layer(p.block, p.side, g, v)[t] = wb[v];
                }
            }
        }
    }
    guard.finish();
}

}  // namespace hrma::native::mb
