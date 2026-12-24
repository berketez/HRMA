// e3_bc.hpp — 3B sınır durumları (hayaletler) ve kütle geçirmez yüz akısı.
//
// YENİ SINIR FORMÜLÜ YOKTUR. Sınır, yüz normali doğrultusunda bir boyutlu bir
// problemdir: 3B durum (ρ, u_n, p) + teğet vektöre ayrılır, 2B çekirdeğin
// işlevi n̂ = (1, 0) çerçevesinde çağrılır, sonuç geri kurulur:
//   * toplam koşullu giriş : euler::inlet_state (boundary.hpp). Akış yüze DİK
//     girer; teğet hız sıfırdır (eğik giriş açısı desteklenmez).
//   * basınç çıkışı        : mb::pressure_outlet_state (ambient_bc.hpp) —
//     onarılmış geri akış dalı dahil: emiş ortamın durma hâlinden gelir. O dal
//     ortam sıcaklığı ister; yama `T` vermemişse ve geri akış olursa adlı ret.
//   * uzak alan            : mb::far_field_state (iki kip).
// Teğet hızın hangi yandan geldiği (çıkışta içeriden, girişte dışarıdan) 2B
// işlevinden okunur: teğet bileşene içeride 1, dışarıda 0 konur; işlev onu
// yalnız kopyalar (n̂'nin teğet bileşeni sıfır), sonuç 1 ya da 0'dır.
//
// KAYGAN DUVAR ve SİMETRİ: hayalet yansımadır (yalnız yeniden kurma okur); yüz
// akısı analitik [0, p* S, 0]'dır, p* iki-genişleme yıldız basıncı
// (euler::wall_star_pressure). Kütle ve enerji akısı tam sıfırdır.
//
// SINIR MERTEBESİ (`boundary_order`; 2B çekirdekle aynı ad ve aynı formül: C1
// kulvarı, boundary.hpp `extrapolate_wall_slip`, `inlet_state_second`,
// `extrapolate_face`; dayanak dünkü 2B ölçümü, tools/dogrulama):
//   1  hayalet komşu hücrenin kopyası ya da aynası; yüz değeri O(h).
//   2  yüz değeri iki iç hücreden doğrusal: q_f = 1,5q₁ − 0,5q₂.
//      Kaygan duvar: ρ, p ve teğet hızın hayaleti 2q₁ − q₂ (minmod eğimi böylece
//      q₁ − q₂ olur), dik hız aynadır. Kaymaz duvar: ρ ve p doğrusal, hız −u₁.
//      Giriş: dışdeğerlenen, giden değişmez J⁻'dir. Çıkış: iç durum yüze
//      dışdeğerlenir. İkisinde yüz durumu b akıya doğrudan girer, hayalet
//      2b − q₁ yalnız ilk iç hücrenin eğimi ve sensör içindir; o hücrenin
//      sınıra dik eğimi sınırlanmaz (e3_residual.hpp `boundary_states`).
//   Türetim Taylor açılımıdır, katsayı yoktur. ρ ve p'nin duvar hayaleti 0'da,
//   çıkış yüz değeri ½q₁'de tutulur; q₂ ≤ 2q₁ iken bu taban hiç dokunmaz.
//   Simetri düzleminde ayna zaten ikinci mertebedir. Uzak alan mertebe 1'dir.
#pragma once

#include <cmath>
#include <cstddef>
#include <string>

#include "ambient_bc.hpp"
#include "boundary.hpp"
#include "e3_metrics.hpp"
#include "fpe.hpp"
#include "gas.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::e3 {

using Prim3 = std::array<double, kVars>;  // ρ, u, v, w, p

inline bool physical3(const Prim3& w) noexcept {
    return std::isfinite(w[1]) && std::isfinite(w[2]) && std::isfinite(w[3]) &&
           euler::physical(w[0], w[4]);
}

struct Gas {
    double gamma = 0.0;
    double R = 0.0;
};

inline double extrapolate_ghost(double q1, double q2) noexcept {
    const double q = 2.0 * q1 - q2;
    return q < 0.0 ? 0.0 : q;
}
inline double extrapolate_face(double q1, double q2) noexcept {
    const double f = 1.5 * q1 - 0.5 * q2;
    const double lo = 0.5 * q1;
    return f < lo ? lo : f;
}
// Çıkış yüzünün iç durumu; w1 sınıra komşu, w2 ondan içerideki hücre.
inline Prim3 extrapolate_face(const Prim3& w1, const Prim3& w2) noexcept {
    Prim3 b{};
    for (std::size_t v = 1; v < 4; ++v) {
        b[v] = 1.5 * w1[v] - 0.5 * w2[v];
    }
    b[0] = extrapolate_face(w1[0], w2[0]);
    b[4] = extrapolate_face(w1[4], w2[4]);
    return b;
}
inline Prim3 extrapolate_slip(const Prim3& w1, const Prim3& w2, const Vec3& n) noexcept {
    Prim3 q{extrapolate_ghost(w1[0], w2[0]), 2.0 * w1[1] - w2[1], 2.0 * w1[2] - w2[2],
            2.0 * w1[3] - w2[3], extrapolate_ghost(w1[4], w2[4])};
    double vn = 0.0;
    for (std::size_t m = 0; m < 3; ++m) {
        vn += (q[m + 1] + w1[m + 1]) * n[m];
    }
    for (std::size_t m = 0; m < 3; ++m) {
        q[m + 1] -= vn * n[m];
    }
    return q;
}
inline Prim3 extrapolate_noslip(const Prim3& w1, const Prim3& w2) noexcept {
    return {extrapolate_ghost(w1[0], w2[0]), -w1[1], -w1[2], -w1[3],
            extrapolate_ghost(w1[4], w2[4])};
}

// Yama başına bir kez kurulan sınır verisi.
class PatchBoundary {
public:
    PatchBoundary(const Patch& p, const Gas& gas)
        : name_(p.name),
          kind_(p.kind),
          gamma_(gas.gamma),
          reservoir_(gas.gamma, gas.R, p.params.p0, p.params.T0),
          backflow_known_(p.params.has_T),
          velocity_(p.params.u) {
        const auto need = [&](double v, const char* key) {
            if (!std::isfinite(v) || !(v > 0.0)) {
                throw MeshError("yama/parametre", "yama '" + p.name + "': '" + key +
                                                      "' sonlu ve pozitif olmalı");
            }
        };
        switch (p.kind) {
            case PatchKind::kInletTotal:
                need(p.params.p0, "p0");
                need(p.params.T0, "T0");
                break;
            case PatchKind::kOutletPressure:
                need(p.params.p, "p");
                if (p.params.has_T) {
                    need(p.params.T, "T");
                }
                ambient_.state = {p.params.has_T ? p.params.p / (gas.R * p.params.T) : 1.0, 0.0,
                                  0.0, p.params.p};
                break;
            case PatchKind::kFarField:
                need(p.params.p, "p");
                need(p.params.T, "T");
                if (!std::isfinite(norm(p.params.u))) {
                    throw MeshError("yama/parametre", "yama '" + p.name + "': 'u' sonlu olmalı");
                }
                if (p.params.stagnant && norm(p.params.u) != 0.0) {
                    throw MeshError("yama/parametre",
                                    "yama '" + p.name + "': durgun kip yalnız u = 0 iken tanımlı");
                }
                ambient_.state = {p.params.p / (gas.R * p.params.T), 0.0, 0.0, p.params.p};
                ambient_.mode = p.params.stagnant ? mb::FarFieldMode::kStagnantReservoir
                                                  : mb::FarFieldMode::kCharacteristic;
                break;
            case PatchKind::kSlipWall:
            case PatchKind::kSymmetry:
            case PatchKind::kExternal:
                break;
        }
    }

    PatchKind kind() const noexcept { return kind_; }

    // İkinci mertebe yüz durumu (giriş, çıkış); uzak alanda mertebe 1.
    Prim3 face_second(const Prim3& w1, const Prim3& w2, const Vec3& n) const {
        if (kind_ == PatchKind::kInletTotal) {
            // J⁻ = −u_n − 2a/(γ−1), n̂ dışa; `inlet_state` J⁻'yi yalnız (u, a)
            // üzerinden okur: J⁻_b'yi veren (a₁, u) çifti ile çağrılır.
            const double k = 2.0 / (gamma_ - 1.0);
            const double a1 = euler::sound_speed(w1[0], w1[4], gamma_);
            const double a2 = euler::sound_speed(w2[0], w2[4], gamma_);
            const double j1 = -(w1[1] * n[0] + w1[2] * n[1] + w1[3] * n[2]) - k * a1;
            const double j2 = -(w2[1] * n[0] + w2[2] * n[1] + w2[3] * n[2]) - k * a2;
            const euler::PrimState b = euler::inlet_state(
                {w1[0], 1.5 * j1 - 0.5 * j2 + k * a1, 0.0, w1[4]}, reservoir_, 0);
            return {b.rho, -b.uz * n[0], -b.uz * n[1], -b.uz * n[2], b.p};
        }
        return ghost(kind_ == PatchKind::kOutletPressure ? extrapolate_face(w1, w2) : w1, n);
    }

    // wi: yüzün iç hücresi; n̂ DIŞA bakan birim normal.
    Prim3 ghost(const Prim3& wi, const Vec3& n) const {
        const Vec3 u{wi[1], wi[2], wi[3]};
        const double un = dot(u, n);
        if (kind_ == PatchKind::kInletTotal) {
            const euler::PrimState b = euler::inlet_state({wi[0], -un, 0.0, wi[4]}, reservoir_, 0);
            return {b.rho, -b.uz * n[0], -b.uz * n[1], -b.uz * n[2], b.p};
        }
        const mb::Prim inner{wi[0], un, 1.0, wi[4]};
        mb::Prim b{};
        Vec3 outer{0.0, 0.0, 0.0};
        if (kind_ == PatchKind::kOutletPressure) {
            if (!backflow_known_ && un < 0.0 &&
                un + (wi[4] - ambient_.state[3]) /
                            (wi[0] * euler::sound_speed(wi[0], wi[4], gamma_)) < 0.0) {
                throw euler::NonPhysicalState(
                    "HRMA 3B Euler: '" + name_ +
                    "' çıkışında geri akış var ama yama ortam sıcaklığını ('T') vermiyor; emilen "
                    "gazın durumu tanımsız");
            }
            b = mb::pressure_outlet_state(inner, ambient_, 1.0, 0.0, gamma_);
        } else {
            mb::Ambient amb = ambient_;
            const double un_a = dot(velocity_, n);
            amb.state[1] = un_a;
            for (std::size_t m = 0; m < 3; ++m) {
                outer[m] = velocity_[m] - un_a * n[m];
            }
            b = mb::far_field_state(inner, amb, 1.0, 0.0, gamma_);
        }
        const bool from_inside = b[2] > 0.5;
        Prim3 out{b[0], 0.0, 0.0, 0.0, b[3]};
        for (std::size_t m = 0; m < 3; ++m) {
            out[m + 1] = b[1] * n[m] + (from_inside ? u[m] - un * n[m] : outer[m]);
        }
        return out;
    }

private:
    std::string name_;
    PatchKind kind_;
    double gamma_;
    euler::Reservoir reservoir_;
    mb::Ambient ambient_;
    bool backflow_known_;
    Vec3 velocity_;
};

inline Prim3 mirror(const Prim3& w, const Vec3& n) noexcept {
    const double vn = w[1] * n[0] + w[2] * n[1] + w[3] * n[2];
    return {w[0], w[1] - 2.0 * vn * n[0], w[2] - 2.0 * vn * n[1], w[3] - 2.0 * vn * n[2], w[4]};
}

// Kütle geçirmez yüzün basıncı p*, akışkan tarafındaki kenar durumundan. un:
// +d yönlü normal hız; `outward`: +1 (MAX yüzü) ya da −1 (MIN yüzü).
inline double closed_face_pressure(double rho, double un, double p, double outward,
                                   double gamma) noexcept {
    return euler::wall_star_pressure(p, outward * un / euler::sound_speed(rho, p, gamma), gamma);
}

}  // namespace hrma::native::e3
