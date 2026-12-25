// e3_solver.hpp — 3B Euler zaman sürücüleri: SSP-RK2 ve Newton–Krylov.
//
// SSP-RK2 (Heun): Gottlieb & Shu, Math. Comp. 67 (1998) — 2B çekirdekle aynı
// biçim. Yerel Δt (kararlı hâle yürüyüş) ya da küresel Δt (zaman doğru).
//
// KARARLI ÇÖZÜM krylov.hpp'nin yöntemi ve denetimidir: aynı denklem
//     [V/Δt − ∂(V·R)/∂U] δU = V·R(U),
// aynı esnek GMRES (`implicit::fgmres`), aynı CFL yönetimi, adım sınırı, doğru
// araması, yakınsama hükmü ve durma adları (steady_control.hpp). O sınıfın
// kendisi 4 değişkenli, tek bloklu ve iki yönlü satır önkoşullu olduğu için
// burada 5 değişkenli, çok bloklu eşi yazıldı.
//
// ÖNKOŞUL: birinci mertebe, akı vektörü bölmeli kalıntının blok simetrik
// Gauss–Seidel süpürmesi:
//     [V/Δt + Σ_f A⁺(w_c, S_f)] δ_c + Σ_f A⁻(w_n, S_f) δ_n = r_c   (S_f dışa)
// Köşegen 5×5 blok hücre başına tersiyle saklanır; komşu çarpımları matrissizdir.
// f(A) çarpımı özvektör kurmadan yazılır (f = λ⁺, λ⁻ ya da herhangi bir f):
//     f(A)δ = f₁ δ + [(f₂−f₁) δp/a² + f₃ ρδu_n/a] (1, u, H)ᵀ
//                  + [f₃ δp/a + (f₂−f₁) ρδu_n] (0, n̂, u_n)ᵀ,
//     f₁ = f(u_n), f₂,₃ = ½[f(u_n+a) ± f(u_n−a)],
// δp = (γ−1)(½q²δρ − u·δm + δE), ρδu_n = n̂·δm − u_nδρ. (Türetme: f(A) − f₁I
// akustik altuzayda iki kertelidir. Karmaşık adım jakobiyeni ve özayrışımla
// denetim: tools/euler3d/onkosul_formulu.py, fark 1,2e-14.) Kapalı yüz kendi
// türevini koyar: ∂(p* n̂ S) = (δp + ρa δu_n)(0, n̂, 0)ᵀ S.
// SKALER köşegenli (Rusanov/LU-SGS) sürüm denendi ve bırakıldı: ÖLÇÜLDÜ, 60×12
// ×6 sıvı lüle dilimi 1e-10'a 6000 çağrıda inmedi (en iyi ayarla 2291);
// enine kesme ve entropi dalgalarını ses hızıyla sönümlediği için HLLC'nin
// jakobiyenine uzaktır. Önkoşul kökü değiştirmez.
// Blok arayüzünde komşunun son δ'sı okunur (gecikmeli).
//
// KESME: iptal ve süre bütçesi her kalıntı çağrısından önce yoklanır; koşu
// "cancelled" / "time_budget" adıyla biter ve son KABUL EDİLMİŞ alan döner.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <limits>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include "e3_metrics.hpp"
#include "e3_residual.hpp"
#include "e3_viscous.hpp"
#include "fpe.hpp"
#include "par.hpp"
#include "krylov.hpp"
#include "solver_axisym.hpp"  // RunControl, RunClock
#include "span_checked.hpp"
#include "steady_control.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::e3 {

using solver::Interruption;
using solver::RunClock;
using solver::RunControl;
using solver::RunProgress;

// Boyutsuzlaştırma ölçekleri (kalıntı normu ve Krylov uzayı).
struct Reference {
    double rho = 0.0;
    double a = 0.0;
    double length = 0.0;

    void validate() const {
        for (const double v : {rho, a, length}) {
            if (!std::isfinite(v) || !(v > 0.0)) {
                throw std::invalid_argument(
                    "HRMA 3B Euler: başvuru yoğunluğu, ses hızı ve uzunluğu pozitif olmalı "
                    "(giriş ya da uzak alan yaması yoksa 'reference' verilmeli)");
            }
        }
    }
};

struct MarchSettings3 {
    long max_steps = 0;
    double cfl_start = 0.0;
    double cfl = 0.0;
    long ramp_steps = 1;
    long step_offset = 0;
    bool global_dt = false;
    double t_end = -1.0;          // ≥ 0: zaman doğru; global_dt ister
    double residual_tol = 0.0;    // > 0: ölçekli yoğunluk kalıntısı altına inince dur

    void validate() const {
        const bool ok = max_steps >= 0 && std::isfinite(cfl_start) && cfl_start > 0.0 &&
                        std::isfinite(cfl) && cfl > 0.0 && ramp_steps >= 1 && step_offset >= 0 &&
                        std::isfinite(t_end) && std::isfinite(residual_tol) && residual_tol >= 0.0;
        if (!ok) {
            throw std::invalid_argument("HRMA 3B Euler ilerletme ayarları geçersiz");
        }
        if (t_end >= 0.0 && !global_dt) {
            throw std::invalid_argument(
                "HRMA 3B Euler: t_end zaman doğru koşumdur; global_dt gerekir");
        }
    }
};

struct MarchReport3 {
    std::string reason;
    long steps = 0;
    double time = 0.0;
    double seconds = 0.0;
    std::vector<double> residual;  // ölçekli yoğunluk kalıntısı, adım başı
};

// Yoğunluk kalıntısının hacim ağırlıklı L2 normu / (ρ₀ a₀ / L).
inline double density_norm(const Mesh& mesh, const double* rate, const Reference& ref) noexcept {
    double s = 0.0;
    double v = 0.0;
    for (std::size_t b = 0; b < mesh.blocks().size(); ++b) {
        const std::vector<double>& vol = mesh.blocks()[b].volume;
        const double* r = rate + mesh.offset(b);
        for (std::size_t c = 0; c < vol.size(); ++c) {
            s += r[c] * r[c] * vol[c];
            v += vol[c];
        }
    }
    return std::sqrt(s / v) / (ref.rho * ref.a / ref.length);
}

// ρν̃ kalıntısının hacim ağırlıklı L2 normu / (ölçek·a₀/L); ölçek NsResidual3'ten.
inline double turbulence_norm(const NsResidual3& k, const double* rate,
                              const Reference& ref) noexcept {
    return density_norm(k.mesh(), rate + kVars * k.cells(), ref) * ref.rho / k.turbulence_scale();
}
// Yakınsama hükmünün okuduğu kalıntı: Euler'de ve laminerde yoğunluk;
// türbülanslıda yoğunluk ile ρν̃'nin büyüğü.
inline double convergence_norm(const Residual3& k, const double* rate,
                               const Reference& ref) noexcept {
    return density_norm(k.mesh(), rate, ref);
}
inline double convergence_norm(const NsResidual3& k, const double* rate,
                               const Reference& ref) noexcept {
    const double d = density_norm(k.mesh(), rate, ref);
    return k.turbulent() ? std::max(d, turbulence_norm(k, rate, ref)) : d;
}
// Altıncı bilinmeyenin ölçeği (5 bilinmeyenli çekirdekte kullanılmaz).
inline double sixth_scale(const Residual3&) noexcept { return 1.0; }
inline double sixth_scale(const NsResidual3& k) noexcept { return k.turbulence_scale(); }

// Fiziksel olmayan ara durumda NonPhysicalState yayılır; U son TAMAMLANMIŞ
// adımda kalır.
template <class Kernel>
class March {
public:
    explicit March(Kernel& kernel)
        : kernel_(kernel),
          vars_(kernel.vars()),
          n_(kernel.vars() * kernel.cells()),
          stage_(n_),
          rate_(n_),
          rate2_(n_),
          dt_(kernel.cells()) {}

    MarchReport3 run(double* U, const MarchSettings3& s, const Reference& ref,
                     const RunControl& control) {
        s.validate();
        ref.validate();
        MarchReport3 rep;
        rep.residual.reserve(static_cast<std::size_t>(s.max_steps));
        RunClock clock(control);
        rep.reason = "max_steps";
        const std::size_t cells = kernel_.cells();
        while (rep.steps < s.max_steps) {
            if (s.t_end >= 0.0 && rep.time >= s.t_end) {
                break;
            }
            RunProgress p;
            p.evaluations = rep.steps;
            p.residual = rep.residual.empty() ? 0.0 : rep.residual.back();
            p.time = rep.time;
            const Interruption stop = clock.poll(p);
            if (stop != Interruption::kNone) {
                rep.reason = solver::interruption_name(stop);
                break;
            }
            kernel_.evaluate(U, rate_.data());
            rep.residual.push_back(convergence_norm(kernel_, rate_.data(), ref));
            if (s.residual_tol > 0.0 && rep.residual.back() < s.residual_tol) {
                rep.reason = "residual_below_tol";
                break;
            }
            const double ramp =
                std::fmin(1.0, static_cast<double>(s.step_offset + rep.steps) /
                                   static_cast<double>(s.ramp_steps));
            kernel_.local_dt(s.cfl_start + (s.cfl - s.cfl_start) * ramp, dt_.data());
            double next_time = rep.time;
            if (s.global_dt) {
                double h = *std::min_element(dt_.begin(), dt_.end());
                next_time = rep.time + h;
                if (s.t_end >= 0.0 && h >= s.t_end - rep.time) {
                    h = s.t_end - rep.time;
                    next_time = s.t_end;
                }
                dt_.assign(cells, h);
            }
            for (std::size_t v = 0; v < vars_; ++v) {
                par::items(cells, 1.0, [&](std::size_t c) {
                    const std::size_t q = v * cells + c;
                    stage_[q] = U[q] + dt_[c] * rate_[q];
                });
            }
            kernel_.evaluate(stage_.data(), rate2_.data());
            for (std::size_t v = 0; v < vars_; ++v) {
                par::items(cells, 1.0, [&](std::size_t c) {
                    const std::size_t q = v * cells + c;
                    stage_[q] = 0.5 * (U[q] + stage_[q] + dt_[c] * rate2_[q]);
                });
            }
            kernel_.load_state(stage_.data());  // son durum da fiziksel mi
            par::items(n_, 0.4, [&](std::size_t q) { U[q] = stage_[q]; });
            rep.time = next_time;
            ++rep.steps;
        }
        if (s.t_end >= 0.0 && rep.time >= s.t_end) {
            rep.reason = "t_end";
        }
        rep.seconds = clock.elapsed();
        return rep;
    }

private:
    Kernel& kernel_;
    std::size_t vars_;
    std::size_t n_;
    std::vector<double> stage_, rate_, rate2_, dt_;
};
using March3 = March<Residual3>;

// Blok simetrik Gauss–Seidel önkoşulu (başlık notu). Durumu factor() anında
// KOPYALAR: matrissiz J·v çekirdeğin ilkellerini ezer, önkoşul aynı durumda
// kalmalıdır. Diziler hücre önceliklidir (komşu başına bir önbellek satırı).
class SymmetricSweep {
public:
    explicit SymmetricSweep(const Residual3& kernel) : kernel_(kernel) {
        for (const BlockGeometry& g : kernel.mesh().blocks()) {
            delta_.emplace_back(kVars * g.padded, 0.0);
            flow_.emplace_back(kFlow * g.padded, 0.0);
            half_.emplace_back(kVars * g.cells, 0.0);
            inverse_.emplace_back(kVars * kVars * g.cells, 0.0);
        }
    }

    // Köşegen bloklar ve tersleri. vdt[N] = V/Δt. Tersi alınamayan blok: false.
    bool factor(const double* vdt) {
        HRMA_FPE_SCOPE(guard, "e3.sweep_factor");
        const Mesh& mesh = kernel_.mesh();
        bool all = true;
        for (std::size_t b = 0; b < mesh.blocks().size(); ++b) {
            const BlockGeometry& g = mesh.blocks()[b];
            load_flow(b);
            bool bad[par::kMaxParts] = {};
            par::rows(g.n[0], 300.0 * static_cast<double>(g.n[1] * g.n[2]), [&](const par::Range& part) {
                bool ok = true;
                for (std::size_t i = part.lo; i < part.hi; ++i) {
                    for (std::size_t j = 0; j < g.n[1]; ++j) {
                        for (std::size_t k = 0; k < g.n[2]; ++k) {
                            const std::size_t c = g.cell(i, j, k);
                            const State q(&flow_[b][kFlow * g.pad(i, j, k)], gamma());
                            double m[kVars][kVars] = {};
                            for (std::size_t v = 0; v < kVars; ++v) {
                                m[v][v] = vdt[mesh.offset(b) + c];
                            }
                            const Index3 at{i, j, k};
                            for (int face = 0; face < 6; ++face) {
                                const std::size_t d = face_dir(face);
                                Index3 e = at;
                                e[d] += face_max(face) ? 1 : 0;
                                const FaceSet& f = g.face[d];
                                const std::size_t x = f.index(e[0], e[1], e[2]);
                                const double sign = face_max(face) ? 1.0 : -1.0;
                                const Vec3 n{sign * f.nx[x], sign * f.ny[x], sign * f.nz[x]};
                                if (is_closed(b, face, at)) {
                                    add_closed(q, n, f.area[x], m);
                                } else {
                                    add_outgoing(q, n, f.area[x], m);
                                }
                            }
                            ok = invert(m, &inverse_[b][kVars * kVars * c]) && ok;
                        }
                    }
                }
                bad[part.part] = !ok;
            });
            for (const bool q : bad) {
                all = all && !q;
            }
        }
        guard.finish();
        return all;
    }

    // x = M⁻¹ r; r ve x: [5][N], akı (V·dU/dt) ve durum birimlerinde.
    void apply(const double* r, double* x, int cycles) {
        HRMA_FPE_SCOPE(guard, "e3.sweep_apply");
        const Mesh& mesh = kernel_.mesh();
        for (std::size_t b = 0; b < mesh.blocks().size(); ++b) {
            par::fill(delta_[b], 0.0);
            par::fill(half_[b], 0.0);
        }
        for (int s = 0; s < 2 * cycles; ++s) {
            if (s > 0) {
                exchange();
            }
            for (std::size_t b = 0; b < mesh.blocks().size(); ++b) {
                relax(b, r, s % 2 == 1);
            }
        }
        for (std::size_t b = 0; b < mesh.blocks().size(); ++b) {
            const BlockGeometry& g = mesh.blocks()[b];
            par::each(g.n[0], g.n[1] * g.n[2], 3.0, [&](std::size_t i) {
                for (std::size_t j = 0; j < g.n[1]; ++j) {
                    const double* from = &delta_[b][kVars * g.pad(i, j, 0)];
                    const std::size_t to = mesh.offset(b) + g.cell(i, j, 0);
                    for (std::size_t k = 0; k < g.n[2]; ++k) {
                        for (std::size_t v = 0; v < kVars; ++v) {
                            x[v * mesh.cells() + to + k] = from[kVars * k + v];
                        }
                    }
                }
            });
        }
        guard.finish();
    }

    // --- satır önkoşulunun (LineSweep) da kullandığı yüz blokları ---
    // Özdeğer yumuşatması: |λ| ≥ kSmooth·(|u_n| + a) (algoritma ayarı; yalnız
    // önkoşul, kökü etkilemez).
    static constexpr double kSmooth = 0.05;

    static constexpr std::size_t kFlow = 4;  // u, v, w, a

    struct State {
        double u, v, w, a, g1, q2, h;
        State(const double* f, double g) noexcept
            : u(f[0]), v(f[1]), w(f[2]), a(f[3]), g1(g - 1.0),
              q2(0.5 * (u * u + v * v + w * w)), h(a * a / (g - 1.0) + q2) {}
    };
    struct Split {
        double f1, f2, f3;  // f(u_n), ½[f(u_n+a) ± f(u_n−a)]
    };
    // f(λ) = ½(λ + sign·|λ|_yumuşak): sign = +1 → A⁺, −1 → A⁻.
    static HRMA_FORCE_INLINE Split split(double un, double a, double sign) noexcept {
        const double floor = kSmooth * (std::fabs(un) + a);
        const auto part = [&](double l) noexcept {
                const double m = std::fabs(l);
                return 0.5 * (l + sign * (m > floor ? m : floor));
        };
        const double up = part(un + a);
        const double dn = part(un - a);
        return {part(un), 0.5 * (up + dn), 0.5 * (up - dn)};
    }

    double gamma() const noexcept { return kernel_.config().gas.gamma; }

    void load_flow(std::size_t b) noexcept {
        const std::size_t np = kernel_.mesh().blocks()[b].padded;
        const std::vector<double>& w = kernel_.primitives()[b];
        par::items(np, 4.0, [&](std::size_t p) {
            double* f = &flow_[b][kFlow * p];
            f[0] = w[np + p];
            f[1] = w[2 * np + p];
            f[2] = w[3 * np + p];
            // Kenar ve köşe hayaletlerinde ρ = 0'dır; oralar okunmaz. Mertebe 2'nin
            // sınır hayaletinde ρ ya da p ≤ 0 olabilir: orada δ = 0'dır, a'nın
            // değeri sonuca girmez.
            f[3] = w[p] > 0.0 && w[4 * np + p] > 0.0
                       ? euler::sound_speed(w[p], w[4 * np + p], gamma())
                       : 1.0;
        });
    }

    // Arayüzlerin 1. hayalet katmanı (δ).
    void exchange() noexcept {
        for (const GhostLink& k : kernel_.mesh().links()) {
            par::items(k.layer_size, 6.0, [&](std::size_t q) {
                const double* in = &delta_[k.donor][kVars * k.from[q]];
                double* out = &delta_[k.receiver][kVars * k.to[q]];
                const Vec3 u = k.rotation.apply({in[1], in[2], in[3]});
                out[0] = in[0];
                out[1] = u[0];
                out[2] = u[1];
                out[3] = u[2];
                out[4] = in[4];
            });
        }
    }

    bool is_closed(std::size_t b, int face, const Index3& c) const noexcept {
        const BlockGeometry& g = kernel_.mesh().blocks()[b];
        const std::size_t d = face_dir(face);
        if (c[d] != (face_max(face) ? g.n[d] - 1 : 0)) {
            return false;
        }
        const std::vector<std::uint8_t>& closed = kernel_.mesh().closed(b, face);
        const auto t = face_tangents(d);
        return !closed.empty() && closed[c[t[0]] * g.n[t[1]] + c[t[1]]] != 0;
    }

    // m += |S| (col1 ⊗ (α δp + β ρδu_n) + col2 ⊗ (β δp + α' ρδu_n) + f₁ I).
    // sign = −1: A⁻ (komşunun payı).
    static void add_outgoing(const State& q, const Vec3& n, double area,
                             double (&m)[kVars][kVars], double sign = 1.0) noexcept {
        const double un = q.u * n[0] + q.v * n[1] + q.w * n[2];
        const Split f = split(un, q.a, sign);
        const double dp[kVars] = {q.g1 * q.q2, -q.g1 * q.u, -q.g1 * q.v, -q.g1 * q.w, q.g1};
        const double dm[kVars] = {-un, n[0], n[1], n[2], 0.0};
        const double c1[kVars] = {1.0, q.u, q.v, q.w, q.h};
        const double c2[kVars] = {0.0, n[0], n[1], n[2], un};
        const double s = f.f2 - f.f1;
        const double t = f.f3 / q.a;
        for (std::size_t col = 0; col < kVars; ++col) {
            const double r1 = (s / (q.a * q.a) * dp[col] + t * dm[col]) * area;
            const double r2 = (t * dp[col] + s * dm[col]) * area;
            for (std::size_t row = 0; row < kVars; ++row) {
                m[row][col] += c1[row] * r1 + c2[row] * r2;
            }
            m[col][col] += f.f1 * area;
        }
    }
    static void add_closed(const State& q, const Vec3& n, double area,
                           double (&m)[kVars][kVars]) noexcept {
        const double un = q.u * n[0] + q.v * n[1] + q.w * n[2];
        const double dp[kVars] = {q.g1 * q.q2, -q.g1 * q.u, -q.g1 * q.v, -q.g1 * q.w, q.g1};
        const double dm[kVars] = {-un, n[0], n[1], n[2], 0.0};
        for (std::size_t col = 0; col < kVars; ++col) {
            const double r = (dp[col] + q.a * dm[col]) * area;
            for (std::size_t row = 0; row < 3; ++row) {
                m[row + 1][col] += n[row] * r;
            }
        }
    }

    // Kısmi pivotlu Gauss–Jordan; sıfır ya da sonlu olmayan pivot → false.
    static bool invert(double (&m)[kVars][kVars], double* out) noexcept {
        double e[kVars][kVars] = {};
        for (std::size_t v = 0; v < kVars; ++v) {
            e[v][v] = 1.0;
        }
        for (std::size_t c = 0; c < kVars; ++c) {
            std::size_t best = c;
            for (std::size_t r = c + 1; r < kVars; ++r) {
                best = std::fabs(m[r][c]) > std::fabs(m[best][c]) ? r : best;
            }
            if (!std::isfinite(m[best][c]) || m[best][c] == 0.0) {
                return false;
            }
            std::swap(m[c], m[best]);
            std::swap(e[c], e[best]);
            const double inv = 1.0 / m[c][c];
            for (std::size_t q = 0; q < kVars; ++q) {
                m[c][q] *= inv;
                e[c][q] *= inv;
            }
            for (std::size_t r = 0; r < kVars; ++r) {
                const double f = m[r][c];
                if (r == c || f == 0.0) {
                    continue;
                }
                for (std::size_t q = 0; q < kVars; ++q) {
                    m[r][q] -= f * m[c][q];
                    e[r][q] -= f * e[c][q];
                }
            }
        }
        for (std::size_t r = 0; r < kVars; ++r) {
            for (std::size_t c = 0; c < kVars; ++c) {
                out[kVars * r + c] = e[r][c];
            }
        }
        return true;
    }

    // sum += |S| A⁻(w_n) δ_n; n̂ hücreden DIŞA. f: komşunun (u, v, w, a)'sı.
    static HRMA_FORCE_INLINE void neighbor(const double* f, const double* x, double g1, double nx,
                                           double ny, double nz, double area,
                                           double (&sum)[kVars]) noexcept {
        const double u = f[0], v = f[1], z = f[2], a = f[3];
        const double q2 = 0.5 * (u * u + v * v + z * z);
        const double un = u * nx + v * ny + z * nz;
        const Split l = split(un, a, -1.0);
        const double dp = g1 * (q2 * x[0] - u * x[1] - v * x[2] - z * x[3] + x[4]);
        const double dm = x[1] * nx + x[2] * ny + x[3] * nz - un * x[0];
        const double s = l.f2 - l.f1;
        const double ia = 1.0 / a;
        const double t = l.f3 * ia;
        const double r1 = (s * ia * ia * dp + t * dm) * area;
        const double r2 = (t * dp + s * dm) * area;
        const double f1 = l.f1 * area;
        sum[0] += f1 * x[0] + r1;
        sum[1] += f1 * x[1] + r1 * u + r2 * nx;
        sum[2] += f1 * x[2] + r1 * v + r2 * ny;
        sum[3] += f1 * x[3] + r1 * z + r2 * nz;
        sum[4] += f1 * x[4] + r1 * (a * a / g1 + q2) + r2 * un;
    }

private:
    // Bir geçiş. İleri geçiş alt komşuları (yeni δ), geri geçiş üst komşuları
    // toplar; öteki yarının toplamı bir önceki geçişten half_'ta durur (o
    // geçişten beri o komşular değişmedi — sonuç altı komşuyu yeniden toplayan
    // Gauss–Seidel ile aynıdır). Fiziksel sınır hayaletinde δ = 0.
    // Paralel: (i, j) düzleminde dalga cephesi; k satırı bölünmez. Her hücre
    // komşularının seri süpürmedeki (yeni ya da eski) değerini görür: bit-aynı.
    void relax(std::size_t b, const double* r, bool backward) noexcept {
        const Mesh& mesh = kernel_.mesh();
        const BlockGeometry& g = mesh.blocks()[b];
        const double g1 = gamma() - 1.0;
        const double* flow = flow_[b].data();
        double* x = delta_[b].data();
        const std::size_t total = mesh.cells();
        const double sign = backward ? 1.0 : -1.0;
        par::wavefront(g.n[0], g.n[1], 70.0 * static_cast<double>(g.n[2]),
                       [&](std::size_t i0, std::size_t j_lo, std::size_t j_hi) noexcept {
            const std::size_t i = backward ? g.n[0] - 1 - i0 : i0;
            for (std::size_t j0 = j_lo; j0 < j_hi; ++j0) {
                const std::size_t j = backward ? g.n[1] - 1 - j0 : j0;
                for (std::size_t k0 = 0; k0 < g.n[2]; ++k0) {
                    const std::size_t k = backward ? g.n[2] - 1 - k0 : k0;
                    const std::size_t p = g.pad(i, j, k);
                    const std::size_t c = g.cell(i, j, k);
                    double sum[kVars] = {};
                    for (std::size_t d = 0; d < 3; ++d) {
                        const FaceSet& f = g.face[d];
                        const std::size_t e =
                            backward ? f.index(i + (d == 0), j + (d == 1), k + (d == 2))
                                     : f.index(i, j, k);
                        const std::size_t q = backward ? p + g.stride[d] : p - g.stride[d];
                        neighbor(flow + kFlow * q, x + kVars * q, g1, sign * f.nx[e],
                                 sign * f.ny[e], sign * f.nz[e], f.area[e], sum);
                    }
                    double* half = &half_[b][kVars * c];
                    double acc[kVars];
                    for (std::size_t v = 0; v < kVars; ++v) {
                        acc[v] = r[v * total + mesh.offset(b) + c] - half[v] - sum[v];
                        half[v] = sum[v];
                    }
                    const double* m = &inverse_[b][kVars * kVars * c];
                    double* out = x + kVars * p;
                    for (std::size_t v = 0; v < kVars; ++v) {
                        const double* row = m + kVars * v;
                        out[v] = row[0] * acc[0] + row[1] * acc[1] + row[2] * acc[2] +
                                 row[3] * acc[3] + row[4] * acc[4];
                    }
                }
            }
        });
    }

    const Residual3& kernel_;
    std::vector<std::vector<double>> flow_, delta_, half_, inverse_;
};

// Satır önkoşulu (viskoz çekirdek). Duvara dik yönün hücre satırları blok üç
// köşegen (Thomas) ile TAM çözülür, öteki iki yön simetrik Gauss–Seidel'dir:
// sınır tabakada hücre boy oranı 10²–10⁴ olduğundan duvara dik eşleşme noktasal
// süpürmeyle sönmez (2B sürücünün satır-örtük önkoşuluyla aynı gerekçe). Satır
// yönü blok başına seçilir: kaymaz duvar yamasına dik yön; blokta duvar yoksa
// komşu bloktan sürdürülür (`choose_lines`), o da yoksa j.
//
// BLOK: Euler payı SymmetricSweep'in f(A) bölmesi; viskoz pay ince tabaka
// türevidir. Satır içi yüzde h = (x_n − x_c)·n̂ ile
//     F_v ≈ (S/h)[0, μ_e(Δu + ⅓(Δu·n̂)n̂), ū·(…) + kΔT]
// tam 5×5 türeviyle; satır dışı yüzde skaler (S/h)·ν_maks, ν_maks =
// maks(4/3, γ)/ρ·(μ/Pr + μ_t/Pr_t) ile. SA denklemi önkoşulda ayrıktır
// (skaler üç köşegen); ortalama akışla bağını matrissiz J·v kurar.
class LineSweep {
public:
    explicit LineSweep(const NsResidual3& kernel)
        : kernel_(kernel), vars_(kernel.vars()), turb_(kernel.turbulent()) {
        const Mesh& mesh = kernel.mesh();
        choose_lines();
        for (std::size_t b = 0; b < mesh.blocks().size(); ++b) {
            const BlockGeometry& g = mesh.blocks()[b];
            delta_.emplace_back(vars_ * g.padded, 0.0);
            flow_.emplace_back(SymmetricSweep::kFlow * g.padded, 0.0);
            nu_.emplace_back(g.padded, 0.0);
            inverse_.emplace_back(kBlock * g.cells, 0.0);
            lower_.emplace_back(kBlock * g.cells, 0.0);
            upper_.emplace_back(kBlock * g.cells, 0.0);
            sa_.emplace_back(turb_ ? kSa * g.cells : 0, 0.0);
            std::array<std::vector<double>, 3> gap;
            for (std::size_t d = 0; d < 3; ++d) {
                gap[d].assign(g.face[d].area.size(), 0.0);
            }
            gap_.push_back(std::move(gap));
            build_gaps(b);
            longest_ = std::max(longest_, g.n[line_[b]]);
        }
        rhs_ = par::PerThread<std::vector<double>>(vars_ * longest_);
        derivative_.assign(turb_ ? mesh.cells() : 0, 0.0);
    }

    const std::vector<std::size_t>& lines() const noexcept { return line_; }

    bool factor(const double* vdt) {
        HRMA_FPE_SCOPE(guard, "e3.line_factor");
        const Mesh& mesh = kernel_.mesh();
        if (turb_) {
            kernel_.viscous().source_derivative(derivative_.data());
        }
        bool all = true;
        for (std::size_t b = 0; b < mesh.blocks().size(); ++b) {
            load(b);
            const BlockGeometry& g = mesh.blocks()[b];
            const std::size_t d = line_[b];
            const auto t = face_tangents(d);
            // Satırlar bağımsız: Thomas elemesi yalnız kendi satırını okur.
            bool bad[par::kMaxParts] = {};
            par::rows(g.n[t[0]], 700.0 * static_cast<double>(g.n[t[1]] * g.n[d]),
                      [&](const par::Range& part) {
                bool ok = true;
                for (std::size_t u = part.lo; u < part.hi; ++u) {
                    for (std::size_t v = 0; v < g.n[t[1]]; ++v) {
                        for (std::size_t q = 0; q < g.n[d]; ++q) {
                            Index3 at{};
                            at[d] = q;
                            at[t[0]] = u;
                            at[t[1]] = v;
                            ok = factor_cell(b, d, at, vdt) && ok;
                        }
                    }
                }
                bad[part.part] = !ok;
            });
            for (const bool q : bad) {
                all = all && !q;
            }
        }
        guard.finish();
        return all;
    }

    void apply(const double* r, double* x, int cycles) {
        HRMA_FPE_SCOPE(guard, "e3.line_apply");
        const Mesh& mesh = kernel_.mesh();
        for (std::vector<double>& d : delta_) {
            par::fill(d, 0.0);
        }
        for (int s = 0; s < 2 * cycles; ++s) {
            if (s > 0) {
                exchange();
            }
            for (std::size_t b = 0; b < mesh.blocks().size(); ++b) {
                relax(b, r, s % 2 == 1);
            }
        }
        const std::size_t total = mesh.cells();
        for (std::size_t b = 0; b < mesh.blocks().size(); ++b) {
            const BlockGeometry& g = mesh.blocks()[b];
            par::each(g.n[0], g.n[1] * g.n[2], 3.0, [&](std::size_t i) {
                for (std::size_t j = 0; j < g.n[1]; ++j) {
                    const double* from = &delta_[b][vars_ * g.pad(i, j, 0)];
                    const std::size_t to = mesh.offset(b) + g.cell(i, j, 0);
                    for (std::size_t k = 0; k < g.n[2]; ++k) {
                        for (std::size_t v = 0; v < vars_; ++v) {
                            x[v * total + to + k] = from[vars_ * k + v];
                        }
                    }
                }
            });
        }
        guard.finish();
    }

private:
    static constexpr std::size_t kBlock = kVars * kVars;
    // SA katsayıları: Thomas tersi, alt, üst çarpanı + altı komşu katsayısı.
    static constexpr std::size_t kSa = 9;
    using Block = double[kVars][kVars];

    // Duvara dik yön; duvarsız blokta arayüz komşusunun yönü `transform` ile.
    void choose_lines() {
        const Mesh& mesh = kernel_.mesh();
        const std::size_t nb = mesh.blocks().size();
        constexpr std::size_t none = 3;
        line_.assign(nb, none);
        std::vector<std::size_t> count(3 * nb, 0);
        for (std::size_t q = 0; q < mesh.patches().size(); ++q) {
            if (kernel_.viscous().walls()[q].thermal != WallThermal3::kNone) {
                const FaceRange& r = mesh.patches()[q].at;
                count[3 * r.block + face_dir(r.face)] += r.length(0) * r.length(1);
            }
        }
        for (std::size_t b = 0; b < nb; ++b) {
            for (std::size_t d = 0; d < 3; ++d) {
                if (count[3 * b + d] > (line_[b] == none ? 0 : count[3 * b + line_[b]])) {
                    line_[b] = d;
                }
            }
        }
        for (std::size_t pass = 0; pass < nb; ++pass) {
            for (const Interface& f : mesh.interfaces()) {
                const std::size_t a = f.a.block, b = f.b.block;
                for (std::size_t d = 0; d < 3; ++d) {
                    const std::size_t m = static_cast<std::size_t>(std::abs(f.transform[d]) - 1);
                    if (line_[b] == none && line_[a] == d) {
                        line_[b] = m;
                    } else if (line_[a] == none && line_[b] == m) {
                        line_[a] = d;
                    }
                }
            }
        }
        for (std::size_t& d : line_) {
            d = d == none ? 1 : d;
        }
    }

    // S/h: yüzün iki yanındaki noktaların normal doğrultudaki uzaklığı.
    // Hayaletsiz (yama) yüzde nokta sınır noktasıdır; `external`de verilen.
    void build_gaps(std::size_t b) {
        const BlockGeometry& g = kernel_.mesh().blocks()[b];
        const std::vector<double>& x = kernel_.viscous().centres(b);
        for (std::size_t d = 0; d < 3; ++d) {
            const FaceSet& f = g.face[d];
            for (std::size_t i = 0; i < f.shape[0]; ++i) {
                for (std::size_t j = 0; j < f.shape[1]; ++j) {
                    for (std::size_t k = 0; k < f.shape[2]; ++k) {
                        const std::size_t e = f.index(i, j, k);
                        const std::size_t r = g.pad(i, j, k), l = r - g.stride[d];
                        const double h = (x[r] - x[l]) * f.nx[e] +
                                         (x[g.padded + r] - x[g.padded + l]) * f.ny[e] +
                                         (x[2 * g.padded + r] - x[2 * g.padded + l]) * f.nz[e];
                        gap_[b][d][e] = h > 0.0 ? f.area[e] / h : 0.0;
                    }
                }
            }
        }
    }

    void load(std::size_t b) noexcept {
        const std::size_t np = kernel_.mesh().blocks()[b].padded;
        const std::vector<double>& w = kernel_.primitives()[b];
        const double gamma = kernel_.config().gas.gamma;
        const viscous::GasTransport& gas = kernel_.viscous().config().gas;
        const std::vector<double>& mu = kernel_.viscous().molecular(b);
        const std::vector<double>& mt = kernel_.viscous().eddy(b);
        const double peak = std::max(4.0 / 3.0, gamma);
        par::items(np, 8.0, [&](std::size_t p) {
            double* f = &flow_[b][SymmetricSweep::kFlow * p];
            const bool used = w[p] > 0.0 && w[4 * np + p] > 0.0;
            f[0] = w[np + p];
            f[1] = w[2 * np + p];
            f[2] = w[3 * np + p];
            f[3] = used ? euler::sound_speed(w[p], w[4 * np + p], gamma) : 1.0;
            nu_[b][p] = used ? peak * gas.conductivity(mu[p], mt[p]) / (gas.cp * w[p]) : 0.0;
        });
    }

    // m += s · ∂F_v,ince/∂U(w): akı farkının bu hücreye göre türevi (işareti
    // çağıran koyar). ū: enerji satırının yüz hızı.
    static void add_thin_layer(const double* f, double rho, double T, double R, double gamma,
                               const Vec3& n, const Vec3& ub, double mu, double k, double s,
                               Block& m) noexcept {
        const double ir = 1.0 / rho;
        const double un = f[0] * n[0] + f[1] * n[1] + f[2] * n[2];
        double row[3][kVars] = {};
        for (std::size_t a = 0; a < 3; ++a) {
            row[a][0] = -(f[a] + un * n[a] / 3.0) * ir * mu;
            for (std::size_t c = 0; c < 3; ++c) {
                row[a][c + 1] = ((a == c ? 1.0 : 0.0) + n[a] * n[c] / 3.0) * ir * mu;
            }
        }
        const double q2 = 0.5 * (f[0] * f[0] + f[1] * f[1] + f[2] * f[2]);
        const double t = (gamma - 1.0) / (rho * R);
        const double dT[kVars] = {t * q2 - T * ir, -t * f[0], -t * f[1], -t * f[2], t};
        for (std::size_t c = 0; c < kVars; ++c) {
            double e = k * dT[c];
            for (std::size_t a = 0; a < 3; ++a) {
                m[a + 1][c] += s * row[a][c];
                e += ub[a] * row[a][c];
            }
            m[4][c] += s * e;
        }
    }

    bool factor_cell(std::size_t b, std::size_t line, const Index3& at, const double* vdt) {
        const Mesh& mesh = kernel_.mesh();
        const BlockGeometry& g = mesh.blocks()[b];
        const Viscous3& vis = kernel_.viscous();
        const viscous::GasTransport& gas = vis.config().gas;
        const double gamma = kernel_.config().gas.gamma, R = kernel_.config().gas.R;
        const std::vector<double>& w = kernel_.primitives()[b];
        const std::size_t np = g.padded;
        const std::size_t p = g.pad(at[0], at[1], at[2]), c = g.cell(at[0], at[1], at[2]);
        const double* fc = &flow_[b][SymmetricSweep::kFlow * p];
        const SymmetricSweep::State q(fc, gamma);
        const double rho = w[p], T = w[4 * np + p] / (rho * R);
        Block D = {}, L = {}, U = {};
        const double base = vdt[mesh.offset(b) + c];
        for (std::size_t v = 0; v < kVars; ++v) {
            D[v][v] = base;
        }
        double* sa = turb_ ? &sa_[b][kSa * c] : nullptr;
        double sd = 0.0, sl = 0.0, su = 0.0;
        const double* q5 = turb_ ? vis.fields(b).data() + Viscous3::kNt * np : nullptr;
        if (turb_) {
            sd = base + g.volume[c] * std::max(-derivative_[mesh.offset(b) + c], 0.0);
        }
        for (int face = 0; face < 6; ++face) {
            const std::size_t d = face_dir(face);
            const bool up = face_max(face);
            Index3 e = at;
            e[d] += up ? 1 : 0;
            const FaceSet& fs = g.face[d];
            const std::size_t x = fs.index(e[0], e[1], e[2]);
            const double sign = up ? 1.0 : -1.0;
            const Vec3 n{sign * fs.nx[x], sign * fs.ny[x], sign * fs.nz[x]};
            const double area = fs.area[x], s = gap_[b][d][x];
            const std::size_t pn = up ? p + g.stride[d] : p - g.stride[d];
            const bool inside = up ? at[d] + 1 < g.n[d] : at[d] > 0;
            if (!inside && side_closed(b, face, at)) {
                SymmetricSweep::add_closed(q, n, area, D);
                if (side_wall(b, face, at)) {
                    const double mu = vis.molecular(b)[pn];
                    const double k = side_isothermal(b, face, at) ? gas.conductivity(mu, 0.0) : 0.0;
                    Block M = {};
                    add_thin_layer(fc, rho, T, R, gamma, n, {0.0, 0.0, 0.0}, mu, k, s, M);
                    for (std::size_t a = 0; a < kVars; ++a) {
                        for (std::size_t z = 0; z < kVars; ++z) {
                            D[a][z] += M[a][z];
                        }
                    }
                    sd += turb_ ? s * mu / (rho * viscous::sa::sigma) : 0.0;
                }
                if (turb_) {
                    sa[3 + face] = 0.0;
                }
                continue;
            }
            SymmetricSweep::add_outgoing(q, n, area, D);
            const double* fn = &flow_[b][SymmetricSweep::kFlow * pn];
            const bool in_line = d == line && inside;
            if (in_line) {
                Block& N = up ? U : L;
                SymmetricSweep::add_outgoing(SymmetricSweep::State(fn, gamma), n, area, N, -1.0);
                const double rn = w[pn], Tn = w[4 * np + pn] / (rn * R);
                const double mu = 0.5 * (vis.molecular(b)[p] + vis.molecular(b)[pn]);
                const double mt = 0.5 * (vis.eddy(b)[p] + vis.eddy(b)[pn]);
                const double k = gas.conductivity(mu, mt);
                const Vec3 ub{0.5 * (fc[0] + fn[0]), 0.5 * (fc[1] + fn[1]),
                              0.5 * (fc[2] + fn[2])};
                add_thin_layer(fc, rho, T, R, gamma, n, ub, mu + mt, k, s, D);
                add_thin_layer(fn, rn, Tn, R, gamma, n, ub, mu + mt, k, -s, N);
            } else {
                const double a = 0.5 * s * (nu_[b][p] + nu_[b][pn]);
                for (std::size_t v = 1; v < kVars; ++v) {
                    D[v][v] += a;
                }
            }
            if (turb_) {
                // Mertebe 2'nin sınır hayaletinde ρ ≤ 0 olabilir: iç hücreninki.
                const double rho_n = w[pn] > 0.0 ? w[pn] : rho;
                const double un = 0.5 * (rho * (fc[0] * n[0] + fc[1] * n[1] + fc[2] * n[2]) +
                                         rho_n * (fn[0] * n[0] + fn[1] * n[1] + fn[2] * n[2])) *
                                  area;
                const double gam =
                    0.5 * s / viscous::sa::sigma *
                    (viscous::sa_diffusion_coefficient(rho, q5[p], vis.molecular(b)[p]) +
                     viscous::sa_diffusion_coefficient(rho_n, q5[pn], vis.molecular(b)[pn]));
                // Σṁ = 0 (süreklilik) kullanılarak köşegen −Σ içe akıdır: geçişte de
                // köşegen baskın kalır.
                sd += (std::max(-un, 0.0) + gam) / rho;
                const double off = (std::min(un, 0.0) - gam) / rho_n;
                sa[3 + face] = in_line ? 0.0 : off;
                (up ? su : sl) = in_line ? off : (up ? su : sl);
            }
        }
        // Thomas: D' = D − L D'⁻¹₋ U₋; saklanan: D'⁻¹, L, C = D'⁻¹ U.
        const bool first = at[line] == 0;
        const std::size_t step = line == 0 ? g.n[1] * g.n[2] : (line == 1 ? g.n[2] : 1);
        if (!first) {
            const double* C = &upper_[b][kBlock * (c - step)];
            for (std::size_t a = 0; a < kVars; ++a) {
                for (std::size_t z = 0; z < kVars; ++z) {
                    double sum = 0.0;
                    for (std::size_t m = 0; m < kVars; ++m) {
                        sum += L[a][m] * C[kVars * m + z];
                    }
                    D[a][z] -= sum;
                }
            }
        }
        double* inv = &inverse_[b][kBlock * c];
        if (!SymmetricSweep::invert(D, inv)) {
            return false;
        }
        double* lo = &lower_[b][kBlock * c];
        double* C = &upper_[b][kBlock * c];
        for (std::size_t a = 0; a < kVars; ++a) {
            for (std::size_t z = 0; z < kVars; ++z) {
                lo[kVars * a + z] = L[a][z];
                double sum = 0.0;
                for (std::size_t m = 0; m < kVars; ++m) {
                    sum += inv[kVars * a + m] * U[m][z];
                }
                C[kVars * a + z] = sum;
            }
        }
        if (turb_) {
            const double prev = first ? 0.0 : sa_[b][kSa * (c - step) + 2];
            const double pivot = sd - sl * prev;
            if (!std::isfinite(pivot) || !(pivot > 0.0)) {
                return false;
            }
            sa[0] = 1.0 / pivot;
            sa[1] = sl;
            sa[2] = su / pivot;
        }
        return true;
    }

    std::size_t slot(std::size_t b, int face, const Index3& c) const noexcept {
        const auto t = face_tangents(face_dir(face));
        return c[t[0]] * kernel_.mesh().blocks()[b].n[t[1]] + c[t[1]];
    }
    bool side_closed(std::size_t b, int face, const Index3& c) const noexcept {
        const std::vector<std::uint8_t>& closed = kernel_.mesh().closed(b, face);
        return !closed.empty() && closed[slot(b, face, c)] != 0;
    }
    const WallSpec* side_spec(std::size_t b, int face, const Index3& c) const noexcept {
        const auto t = face_tangents(face_dir(face));
        const std::vector<Patch>& patches = kernel_.mesh().patches();
        for (std::size_t q = 0; q < patches.size(); ++q) {
            const FaceRange& r = patches[q].at;
            if (r.block == b && r.face == face && c[t[0]] >= r.range[0][0] &&
                c[t[0]] < r.range[0][1] && c[t[1]] >= r.range[1][0] && c[t[1]] < r.range[1][1]) {
                return &kernel_.viscous().walls()[q];
            }
        }
        return nullptr;
    }
    bool side_wall(std::size_t b, int face, const Index3& c) const noexcept {
        const WallSpec* s = side_spec(b, face, c);
        return s != nullptr && s->thermal != WallThermal3::kNone;
    }
    bool side_isothermal(std::size_t b, int face, const Index3& c) const noexcept {
        const WallSpec* s = side_spec(b, face, c);
        return s != nullptr && s->thermal == WallThermal3::kIsothermal;
    }

    void exchange() noexcept {
        for (const GhostLink& k : kernel_.mesh().links()) {
            par::items(k.layer_size, 6.0, [&](std::size_t q) {
                const double* in = &delta_[k.donor][vars_ * k.from[q]];
                double* out = &delta_[k.receiver][vars_ * k.to[q]];
                const Vec3 u = k.rotation.apply({in[1], in[2], in[3]});
                out[0] = in[0];
                out[1] = u[0];
                out[2] = u[1];
                out[3] = u[2];
                for (std::size_t v = 4; v < vars_; ++v) {
                    out[v] = in[v];
                }
            });
        }
    }

    void relax(std::size_t b, const double* r, bool backward) noexcept {
        const Mesh& mesh = kernel_.mesh();
        const BlockGeometry& g = mesh.blocks()[b];
        const std::size_t d = line_[b];
        const auto t = face_tangents(d);
        const std::size_t n = g.n[d], total = mesh.cells();
        const double g1 = kernel_.config().gas.gamma - 1.0;
        const std::size_t step = d == 0 ? g.n[1] * g.n[2] : (d == 1 ? g.n[2] : 1);
        double* x = delta_[b].data();
        const double* flow = flow_[b].data();
        // Dalga cephesi satırların (u, v) düzleminde: SymmetricSweep ile aynı gerekçe.
        par::wavefront(g.n[t[0]], g.n[t[1]], 250.0 * static_cast<double>(n),
                       [&](std::size_t u0, std::size_t v_lo, std::size_t v_hi) noexcept {
            std::vector<double>& rhs = rhs_.local();
            for (std::size_t v0 = v_lo; v0 < v_hi; ++v0) {
                Index3 at{};
                at[t[0]] = backward ? g.n[t[0]] - 1 - u0 : u0;
                at[t[1]] = backward ? g.n[t[1]] - 1 - v0 : v0;
                at[d] = 0;
                const std::size_t p0 = g.pad(at[0], at[1], at[2]);
                const std::size_t c0 = g.cell(at[0], at[1], at[2]);
                for (std::size_t q = 0; q < n; ++q) {
                    at[d] = q;
                    const std::size_t p = p0 + q * g.stride[d], c = c0 + q * step;
                    double sum[kVars] = {};
                    double sum6 = 0.0;
                    for (int face = 0; face < 6; ++face) {
                        const std::size_t fd = face_dir(face);
                        const bool up = face_max(face);
                        if (fd == d && (up ? q + 1 < n : q > 0)) {
                            continue;  // satır içi: Thomas
                        }
                        Index3 e = at;
                        e[fd] += up ? 1 : 0;
                        const FaceSet& f = g.face[fd];
                        const std::size_t z = f.index(e[0], e[1], e[2]);
                        const double sign = up ? 1.0 : -1.0;
                        const std::size_t pn = up ? p + g.stride[fd] : p - g.stride[fd];
                        const double* xn = x + vars_ * pn;
                        SymmetricSweep::neighbor(flow + SymmetricSweep::kFlow * pn, xn, g1,
                                                 sign * f.nx[z], sign * f.ny[z], sign * f.nz[z],
                                                 f.area[z], sum);
                        const double a = 0.5 * gap_[b][fd][z] * (nu_[b][p] + nu_[b][pn]);
                        for (std::size_t v = 1; v < kVars; ++v) {
                            sum[v] -= a * xn[v];
                        }
                        if (turb_) {
                            sum6 += sa_[b][kSa * c + 3 + static_cast<std::size_t>(face)] * xn[5];
                        }
                    }
                    double* y = &rhs[vars_ * q];
                    for (std::size_t v = 0; v < kVars; ++v) {
                        y[v] = r[v * total + mesh.offset(b) + c] - sum[v];
                    }
                    if (turb_) {
                        y[5] = r[5 * total + mesh.offset(b) + c] - sum6;
                    }
                    // İleri eleme: y ← D'⁻¹ (y − L y₋).
                    if (q > 0) {
                        const double* lo = &lower_[b][kBlock * c];
                        const double* prev = y - vars_;
                        for (std::size_t v = 0; v < kVars; ++v) {
                            const double* row = lo + kVars * v;
                            y[v] -= row[0] * prev[0] + row[1] * prev[1] + row[2] * prev[2] +
                                    row[3] * prev[3] + row[4] * prev[4];
                        }
                        if (turb_) {
                            y[5] -= sa_[b][kSa * c + 1] * prev[5];
                        }
                    }
                    const double* m = &inverse_[b][kBlock * c];
                    double z[kVars];
                    for (std::size_t v = 0; v < kVars; ++v) {
                        const double* row = m + kVars * v;
                        z[v] = row[0] * y[0] + row[1] * y[1] + row[2] * y[2] + row[3] * y[3] +
                               row[4] * y[4];
                    }
                    for (std::size_t v = 0; v < kVars; ++v) {
                        y[v] = z[v];
                    }
                    if (turb_) {
                        y[5] *= sa_[b][kSa * c];
                    }
                }
                for (std::size_t q = n; q-- > 0;) {
                    double* y = &rhs[vars_ * q];
                    const std::size_t c = c0 + q * step;
                    if (q + 1 < n) {
                        const double* C = &upper_[b][kBlock * c];
                        const double* next = y + vars_;
                        for (std::size_t v = 0; v < kVars; ++v) {
                            const double* row = C + kVars * v;
                            y[v] -= row[0] * next[0] + row[1] * next[1] + row[2] * next[2] +
                                    row[3] * next[3] + row[4] * next[4];
                        }
                        if (turb_) {
                            y[5] -= sa_[b][kSa * c + 2] * next[5];
                        }
                    }
                    double* out = x + vars_ * (p0 + q * g.stride[d]);
                    for (std::size_t v = 0; v < vars_; ++v) {
                        out[v] = y[v];
                    }
                }
            }
        });
    }

    const NsResidual3& kernel_;
    std::size_t vars_;
    bool turb_;
    std::size_t longest_ = 0;
    std::vector<std::size_t> line_;
    std::vector<std::vector<double>> delta_, flow_, nu_, inverse_, lower_, upper_, sa_;
    std::vector<std::array<std::vector<double>, 3>> gap_;
    par::PerThread<std::vector<double>> rhs_;  // bir satırın sağ tarafı
    std::vector<double> derivative_;
};

// Sınırlayıcının dondurulması (e3_residual.hpp `freeze`): kalıntı `freeze_below`
// altına inince minmod seçimi ve φ o durumda dondurulur; Newton artık parça parça
// değil tek bir düzgün denklemi çözer. Dondurulmuş kök bulununca CANLI kalıntı
// ölçülür: o da eşiğin altındaysa "converged"; değilse yeniden dondurulur, en çok
// `rounds` kez, sonra koşu canlı denklemle sürer. Yani "converged" her zaman canlı
// denklemin köküdür; dondurulmuş hâlde kesilen koşuda `live_residual` canlı ölçülür.
struct FreezeOptions {
    double below = 0.0;  // 0: kapalı
    int rounds = 5;
};

struct SteadyReport3 {
    std::string reason;
    int freezes = 0;
    int linear_backoffs = 0;
    double live_residual = std::numeric_limits<double>::quiet_NaN();  // yalnız dondurmada
    bool converged = false;
    long residual_calls = 0;
    long rejected_steps = 0;
    int escalations = 0;
    double seconds = 0.0;
    double residual_seconds = 0.0;
    double precond_seconds = 0.0;  // köşegen blok + süpürme
    std::string last_rejection;
    std::vector<implicit::StepRecord> steps;
    std::vector<std::vector<double>> monitors;
};

// Newton–Krylov (krylov.hpp NewtonKrylovSolver'ın 5 değişkenli, çok bloklu
// eşi; adım mantığının gerekçeleri ve ölçümleri orada).
template <class Kernel, class Sweep>
class Steady {
public:
    Steady(Kernel& kernel, const implicit::NewtonOptions& opt, const Reference& ref,
           const FreezeOptions& freeze = {}, double linear_stall = 0.0)
        : kernel_(kernel),
          opt_(opt),
          freeze_(freeze),
          linear_stall_(linear_stall),
          ref_(ref),
          cells_(kernel.cells()),
          vars_(kernel.vars()),
          n_(kernel.vars() * kernel.cells()),
          sweep_(kernel),
          gmres_(n_, opt.gmres_max_iterations),
          R_(n_),
          Rt_(n_),
          Ut_(n_),
          Ub_(n_),
          Rb_(n_),
          rhs_(n_),
          dx_(n_),
          tmp_(n_),
          dt_(cells_),
          vdt_(cells_),
          volume_(cells_),
          weight_(cells_) {
        opt_.validate();
        ref_.validate();
        scale_[0] = ref.rho;
        scale_[1] = scale_[2] = scale_[3] = ref.rho * ref.a;
        scale_[4] = ref.rho * ref.a * ref.a;
        scale_[5] = sixth_scale(kernel);
        double sum = 0.0;
        for (std::size_t b = 0; b < kernel.mesh().blocks().size(); ++b) {
            const std::vector<double>& v = kernel.mesh().blocks()[b].volume;
            std::copy(v.begin(), v.end(),
                      volume_.begin() + static_cast<std::ptrdiff_t>(kernel.mesh().offset(b)));
            for (const double q : v) {
                sum += q;
            }
        }
        const double rate = ref.a / ref.length;
        for (std::size_t c = 0; c < cells_; ++c) {
            weight_[c] = std::sqrt(volume_[c] / sum) / rate;
        }
        for (const Patch& p : kernel.mesh().patches()) {
            has_inlet_ = has_inlet_ || p.kind == PatchKind::kInletTotal;
            has_outlet_ = has_outlet_ || p.kind == PatchKind::kOutletPressure;
        }
        mon_.assign((has_inlet_ ? 1u : 0u) + (has_outlet_ ? 1u : 0u), 0.0);
        monb_ = mon_;
    }

    // U yerinde ilerler; her zaman son kabul edilmiş durumdur.
    SteadyReport3 run(double* U, const RunControl& control) {
        SteadyReport3 rep;
        RunClock clock(control);
        clock_ = &clock;
        interruption_ = Interruption::kNone;
        precond_seconds_ = 0.0;
        try {
            solve(U, rep);
        } catch (...) {
            kernel_.thaw();
            throw;
        }
        if (kernel_.frozen()) {  // bütçe bitti, iptal ya da dondurulmuş kök
            kernel_.thaw();
            kernel_.evaluate(U, Rt_.data());
            rep.live_residual = convergence_norm(kernel_, Rt_.data(), ref_);
        }
        clock_ = nullptr;
        rep.precond_seconds = precond_seconds_;
        rep.seconds = clock.elapsed();
        if (interruption_ != Interruption::kNone) {
            rep.reason = solver::interruption_name(interruption_);
        }
        rep.converged = rep.reason == "converged";
        return rep;
    }

protected:  // zaman doğru sürücü (e3_unsteady.hpp) aynı parçaları kullanır
    bool evaluate(const double* U, double* R, SteadyReport3& rep) {
        RunProgress p;
        p.evaluations = rep.residual_calls;
        p.residual = rep.steps.empty() ? 0.0 : rep.steps.back().residual;
        interruption_ = clock_->poll(p);
        if (interruption_ != Interruption::kNone) {
            return false;
        }
        const double t0 = clock_->elapsed();
        ++rep.residual_calls;
        bool ok = true;
        try {
            kernel_.evaluate(U, R);
        } catch (const euler::NonPhysicalState& e) {
            rep.last_rejection = e.what();
            ok = false;
        }
        rep.residual_seconds += clock_->elapsed() - t0;
        if (ok) {
            double in = 0.0;
            double out = 0.0;
            for (std::size_t q = 0; q < kernel_.mesh().patches().size(); ++q) {
                const PatchKind k = kernel_.mesh().patches()[q].kind;
                if (k == PatchKind::kInletTotal) {
                    in -= kernel_.patch_flux(q).mass;
                } else if (k == PatchKind::kOutletPressure) {
                    out += kernel_.patch_flux(q).mass;
                }
            }
            std::size_t m = 0;
            if (has_inlet_) {
                mon_[m++] = in;
            }
            if (has_outlet_) {
                mon_[m++] = out;
            }
        }
        return ok;
    }

    double total_norm(const double* R) const noexcept {
        double s = 0.0;
        for (std::size_t q = 0; q < vars_; ++q) {
            const double is = 1.0 / scale_[q];
            for (std::size_t c = 0; c < cells_; ++c) {
                const double v = R[q * cells_ + c] * is * weight_[c];
                s += v * v;
            }
        }
        return std::sqrt(s);
    }

    bool factor(double cfl) {
        kernel_.local_dt(cfl, dt_.data());
        par::items(cells_, 1.0, [&](std::size_t c) { vdt_[c] = volume_[c] / dt_[c]; });
        const double t0 = clock_->elapsed();
        const bool ok = sweep_.factor(vdt_.data());
        precond_seconds_ += clock_->elapsed() - t0;
        return ok;
    }

    void precondition(const double* r, double* z, int cycles) {
        for (std::size_t q = 0; q < vars_; ++q) {
            par::items(cells_, 1.0, [&](std::size_t c) {
                const std::size_t k = q * cells_ + c;
                tmp_[k] = r[k] * (volume_[c] / weight_[c]) * scale_[q];
            });
        }
        const double t0 = clock_->elapsed();
        sweep_.apply(tmp_.data(), z, cycles);
        precond_seconds_ += clock_->elapsed() - t0;
        for (std::size_t q = 0; q < vars_; ++q) {
            const double is = 1.0 / scale_[q];
            par::items(cells_, 0.4, [&](std::size_t c) { z[q * cells_ + c] *= is; });
        }
    }

    void trial(const double* U, const double* x, double a) noexcept {
        for (std::size_t q = 0; q < vars_; ++q) {
            const double f = a * scale_[q];
            par::items(cells_, 0.5, [&](std::size_t c) {
                const std::size_t k = q * cells_ + c;
                Ut_[k] = U[k] + f * x[k];
            });
        }
    }

    // m(δ) = ‖(U_t − U)/Δt − R_t‖ (geri Euler kalıntısı, ölçekli).
    double unsteady_norm(const double* U) const noexcept {
        double s = 0.0;
        for (std::size_t q = 0; q < vars_; ++q) {
            const double is = 1.0 / scale_[q];
            for (std::size_t c = 0; c < cells_; ++c) {
                const std::size_t k = q * cells_ + c;
                const double v = ((Ut_[k] - U[k]) / dt_[c] - Rt_[k]) * is * weight_[c];
                s += v * v;
            }
        }
        return std::sqrt(s);
    }

    double state_norm(const double* U) const noexcept {
        double s = 0.0;
        for (std::size_t q = 0; q < vars_; ++q) {
            const double is = 1.0 / scale_[q];
            for (std::size_t c = 0; c < cells_; ++c) {
                const double v = U[q * cells_ + c] * is;
                s += v * v;
            }
        }
        return std::sqrt(s);
    }

    // ρ ve p'nin doğrusallaştırılmış bağıl değişimi ≤ θ olan en büyük adım.
    double step_limit(const double* U, const double* x) const noexcept {
        const double theta = opt_.max_relative_change;
        const double g1 = kernel_.config().gas.gamma - 1.0;
        double a = 1.0;
        for (std::size_t c = 0; c < cells_; ++c) {
            const double rho = U[c];
            const double u = U[cells_ + c] / rho;
            const double v = U[2 * cells_ + c] / rho;
            const double w = U[3 * cells_ + c] / rho;
            const double ke = 0.5 * (u * u + v * v + w * w);
            const double p = g1 * (U[4 * cells_ + c] - rho * ke);
            const double d0 = x[c] * scale_[0];
            const double dr = std::fabs(d0);
            const double dp = std::fabs(
                g1 * (ke * d0 - (u * x[cells_ + c] + v * x[2 * cells_ + c] + w * x[3 * cells_ + c]) *
                                    scale_[1] +
                      x[4 * cells_ + c] * scale_[4]));
            if (a * dr > theta * rho) {
                a = theta * rho / dr;
            }
            if (a * dp > theta * p) {
                a = theta * p / dp;
            }
        }
        return a;
    }

    // Aday fiziksel mi: ρ > 0 ve p > 0 (sonluluk önce).
    bool usable_state(const double* U) const noexcept {
        return par::maximum(cells_, 4.0, 0, [&](std::size_t lo, std::size_t hi) {
            for (std::size_t c = lo; c < hi; ++c) {
                double k2 = 0.0;
                for (std::size_t q = 0; q < vars_; ++q) {
                    if (!std::isfinite(U[q * cells_ + c])) {
                        return 1;
                    }
                }
                if (!(U[c] > 0.0)) {
                    return 1;
                }
                for (std::size_t q = 1; q < 4; ++q) {
                    k2 += U[q * cells_ + c] * U[q * cells_ + c];
                }
                if (!(U[4 * cells_ + c] - 0.5 * k2 / U[c] > 0.0)) {
                    return 1;
                }
            }
            return 0;
        }) == 0;
    }

    bool matvec(const double* U, const double* z, double* out, double u_norm,
                SteadyReport3& rep) {
        const double zn = implicit::norm2(z, n_);
        if (zn == 0.0) {
            par::items(n_, 0.2, [&](std::size_t k) { out[k] = 0.0; });
            return true;
        }
        const double eps = std::sqrt(std::numeric_limits<double>::epsilon()) *
                           std::sqrt(1.0 + u_norm) / zn;
        trial(U, z, eps);
        if (!evaluate(Ut_.data(), Rt_.data(), rep)) {
            return false;
        }
        for (std::size_t q = 0; q < vars_; ++q) {
            const double is = 1.0 / (scale_[q] * eps);
            par::items(cells_, 1.0, [&](std::size_t c) {
                const std::size_t k = q * cells_ + c;
                out[k] = weight_[c] * (z[k] / dt_[c] - (Rt_[k] - R_[k]) * is);
            });
        }
        return true;
    }

    void solve(double* U, SteadyReport3& rep) {
        using implicit::StopReason;
        const auto name = [&](StopReason r) { rep.reason = implicit::stop_reason_name(r); };
        if (!usable_state(U)) {
            name(StopReason::kNonphysicalInitial);
            return;
        }
        if (!evaluate(U, R_.data(), rep)) {
            name(StopReason::kResidualNonfinite);
            return;
        }
        implicit::SteadyMonitor mon(opt_.criteria, mon_.size());
        double res = convergence_norm(kernel_, R_.data(), ref_);
        double tot = total_norm(R_.data());
        const double tot0 = tot;
        mon.record(0, res, mon_.data());
        rep.steps.push_back({0, 0, res, tot, opt_.cfl.cfl, 0.0, 0, 0.0, rep.residual_calls, 0});
        implicit::CflController cfl = opt_.cfl;
        cfl.begin(tot0);
        const bool use_krylov = opt_.method == implicit::SteadyMethod::kNewtonKrylov;
        bool newton = use_krylov && opt_.startup_max_steps == 0;
        double eta = opt_.forcing_max;
        int slow = 0;
        const double u_norm = state_norm(U);

        for (long step = 1;; ++step) {
            if (freeze_.below > 0.0 && newton && !kernel_.frozen() && rep.freezes == 0 &&
                res < freeze_.below) {
                kernel_.freeze(U, R_.data());  // aynı durumda kalıntı değişmez
                ++rep.residual_calls;
                ++rep.freezes;
                mon.restart_windows();
            }
            StopReason verdict = mon.verdict(rep.residual_calls);
            if (verdict == StopReason::kConverged && kernel_.frozen()) {
                kernel_.thaw();
                kernel_.evaluate(U, R_.data());
                ++rep.residual_calls;
                rep.live_residual = convergence_norm(kernel_, R_.data(), ref_);
                if (rep.live_residual >= opt_.criteria.tol_residual) {
                    if (rep.freezes < freeze_.rounds) {
                        kernel_.freeze(U, R_.data());
                        ++rep.residual_calls;
                        ++rep.freezes;
                    }
                    res = rep.live_residual;
                    tot = total_norm(R_.data());
                    mon.restart_windows();
                    verdict = StopReason::kRunning;
                }
            }
            if ((verdict == StopReason::kPlateau || verdict == StopReason::kStalled) &&
                rep.escalations < opt_.max_escalations) {
                ++rep.escalations;
                cfl.escalate(10.0);
                mon.restart_windows();
                verdict = StopReason::kRunning;
            }
            if (verdict != StopReason::kRunning) {
                name(verdict);
                break;
            }
            if (use_krylov && !newton &&
                (tot <= opt_.startup_drop * tot0 || step > opt_.startup_max_steps ||
                 slow >= opt_.startup_slow_steps)) {
                newton = true;
            }
            int rejections = 0;
            implicit::GmresResult lin;
            double alpha = 0.0;
            double merit = tot;
            bool accepted = false;
            bool limited = false;
            while (!accepted) {
                kernel_.load_state(U);  // önkoşul ve Δt kabul edilmiş durumdan
                if (!factor(cfl.cfl)) {
                    // Tekil köşegen blok: adım reddedilir, CFL küçülür.
                    ++rejections;
                    ++rep.rejected_steps;
                    rep.last_rejection = "önkoşulun köşegen bloğu tersinir değil";
                    if (!cfl.reject()) {
                        name(StopReason::kCflFloor);
                        rep.monitors = mon.monitors();
                        return;
                    }
                    continue;
                }
                for (std::size_t q = 0; q < vars_; ++q) {
                    for (std::size_t c = 0; c < cells_; ++c) {
                        const std::size_t k = q * cells_ + c;
                        rhs_[k] = R_[k] * weight_[c] / scale_[q];
                    }
                }
                if (newton) {
                    lin = implicit::fgmres(
                        gmres_,
                        [&](const double* z, double* out) {
                            return matvec(U, z, out, u_norm, rep);
                        },
                        [&](const double* r, double* z) { precondition(r, z, opt_.precond_cycles); },
                        rhs_.data(), dx_.data(), eta);
                } else {
                    precondition(rhs_.data(), dx_.data(), opt_.startup_cycles);
                }
                if (interruption_ != Interruption::kNone) {
                    rep.monitors = mon.monitors();
                    return;
                }
                alpha = step_limit(U, dx_.data());
                limited = alpha < 1.0;
                const bool finite_step = std::isfinite(alpha) &&
                                         lin.status != implicit::GmresStatus::kNonfinite;
                double best = std::numeric_limits<double>::infinity();
                double best_alpha = 0.0;
                int failures = 0;
                int searched = 0;
                double a = alpha;
                while (finite_step) {
                    trial(U, dx_.data(), a);
                    const bool ok =
                        usable_state(Ut_.data()) && evaluate(Ut_.data(), Rt_.data(), rep);
                    if (interruption_ != Interruption::kNone) {
                        rep.monitors = mon.monitors();
                        return;
                    }
                    const double t =
                        ok ? unsteady_norm(U) : std::numeric_limits<double>::infinity();
                    const bool usable = ok && t <= opt_.residual_growth * tot;
                    if (usable && t < best) {
                        best = t;
                        best_alpha = a;
                        Ub_.swap(Ut_);
                        Rb_.swap(Rt_);
                        monb_ = mon_;
                    }
                    if (usable) {
                        if (t <= tot || searched >= opt_.line_search_steps) {
                            break;
                        }
                        ++searched;
                    } else if (++failures > opt_.max_backtracks) {
                        break;
                    }
                    a *= 0.5;
                }
                if (best_alpha > 0.0) {
                    accepted = true;
                    alpha = best_alpha;
                    merit = best;
                } else {
                    ++rejections;
                    ++rep.rejected_steps;
                    if (!cfl.reject()) {
                        name(StopReason::kCflFloor);
                        rep.monitors = mon.monitors();
                        return;
                    }
                }
            }
            par::items(n_, 0.4, [&](std::size_t k) { U[k] = Ub_[k]; });
            R_.swap(Rb_);
            const double tot_new = total_norm(R_.data());
            res = convergence_norm(kernel_, R_.data(), ref_);
            rep.steps.push_back({step, newton ? 2 : 1, res, tot_new, cfl.cfl, alpha,
                                 lin.iterations, newton ? lin.relative_residual : 0.0,
                                 rep.residual_calls, rejections});
            mon.record(step, res, monb_.data(),
                       (use_krylov && !newton) || limited || cfl.recovering());
            if (newton) {
                const double q = tot_new / tot;
                eta = std::min(opt_.forcing_max, std::max(opt_.forcing_min, 0.9 * q * q));
            }
            slow = (!limited && tot_new > 0.8 * tot) ? slow + 1 : 0;
            const double used = cfl.cfl;
            cfl.accept(alpha, limited, merit <= tot, tot_new);
            // SAHTE ZAMAN ⟷ DOĞRUSAL ÇÖZÜM: GMRES bütçesi bitip doğrusal kalıntı
            // `linear_stall`ın üstünde kaldıysa bu CFL'de önkoşul yetmiyor demektir;
            // CFL büyütülmez, yarılanır. Kural yokken CFL 1e8'e çıkıyor, tam adımlar
            // hiçbir şey değiştirmiyor ve kalıntı 1e-4'te plato yapıyordu (ÖLÇÜLDÜ,
            // iç şoklu lüle; tools/euler3d/OLCUM_ONARIM.md). Kökü değiştirmez.
            if (newton && linear_stall_ > 0.0 && lin.relative_residual > linear_stall_ &&
                lin.iterations >= opt_.gmres_max_iterations) {
                cfl.cfl = std::max(cfl.floor, std::min(cfl.cfl, 0.5 * used));
                ++rep.linear_backoffs;
            }
            tot = tot_new;
        }
        rep.monitors = mon.monitors();
    }

    Kernel& kernel_;
    implicit::NewtonOptions opt_;
    FreezeOptions freeze_;
    double linear_stall_;
    Reference ref_;
    std::size_t cells_;
    std::size_t vars_;
    std::size_t n_;
    Sweep sweep_;
    implicit::GmresWorkspace gmres_;
    std::vector<double> R_, Rt_, Ut_, Ub_, Rb_, rhs_, dx_, tmp_, dt_, vdt_, volume_, weight_;
    std::vector<double> mon_, monb_;
    double scale_[kMaxVars] = {1.0, 1.0, 1.0, 1.0, 1.0, 1.0};
    bool has_inlet_ = false;
    bool has_outlet_ = false;
    double precond_seconds_ = 0.0;
    RunClock* clock_ = nullptr;
    Interruption interruption_ = Interruption::kNone;
};
using Steady3 = Steady<Residual3, SymmetricSweep>;
using NsSteady3 = Steady<NsResidual3, LineSweep>;

}  // namespace hrma::native::e3
