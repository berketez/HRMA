// e3_residual.hpp — 3B çok bloklu Euler kalıntısı ve yerel zaman adımı.
//
//     dU/dt = −(1/V) Σ_yüz F̂·|S| + q      (q: isteğe bağlı kaynak, sınama)
//
// Akı e3_flux.hpp, yeniden kurma e3_recon.hpp, sınır e3_bc.hpp. Δt 2B ile aynı
// tanım: Δt = CFL · V / Σ_6 yüz (|u·S| + a|S|).
//
// DURUM YERLEŞİMİ: ağın bütün hücreleri tek SoA dizisinde, U[5][N]; blok b'nin
// (i, j, k) hücresi v·N + offset(b) + (i·nj + j)·nk + k.
//
// DÖNGÜ: yüzler yön yön, bitişik k şeritlerinde (en çok kStrip) işlenir; akı
// iki komşu hücreye aynı sayı olarak eklenir ve çıkarılır, yani blok içi
// korunum cebirseldir. Blok arayüzünde iki yan akıyı ayrı hesaplar; girdileri
// (durum, normal, φ) aynı olduğundan fark yuvarlama düzeyindedir.
//
// BELLEK: bütün diziler kurucuda ayrılır. İŞ PARÇACIĞI: durum nesnededir,
// genel değişken yoktur; tek nesne aynı anda iki iş parçacığından çağrılamaz.
// Döngüler par.hpp ile bölünür: i yüzleri j'de, j ve k yüzleri i'de. Böylece bir
// hücreye yazan bütün yüzler aynı parçada ve seri sıradadır; toplama sırası ve
// sonuç iş parçacığı sayısından bağımsızdır (yüz iki kez hesaplanmaz).
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include "e3_bc.hpp"
#include "e3_exchange.hpp"
#include "e3_flux.hpp"
#include "e3_metrics.hpp"
#include "e3_recon.hpp"
#include "fpe.hpp"
#include "gas.hpp"
#include "muscl.hpp"
#include "par.hpp"
#include "span_checked.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::e3 {

struct Config3 {
    Gas gas;
    Limiter limiter = Limiter::kMinmod;
    bool shock_band_hll = false;
    double sensor_threshold = euler::kShockSensorThreshold;
    double sensor_threshold_low = euler::kShockSensorThresholdLow;
    ShockSensor shock_sensor = ShockSensor::kJst;  // kOff: φ = 1 (yalnız sınırlayıcı)
    int boundary_order = 1;       // e3_bc.hpp başlığı
    double limiter_epsilon = 1.0; // van Albada K'sı (e3_recon.hpp); yöntem ayarı
};

// Bir yamadan DIŞA akan toplamlar (birim zamanda) ve duvar kuvveti.
struct PatchFlux {
    double mass = 0.0;
    Vec3 momentum{};  // basınç dahil
    double energy = 0.0;
};

class Residual3 {
public:
    Residual3(Mesh mesh, const Config3& cfg) : mesh_(std::move(mesh)), cfg_(cfg) {
        const auto ok = [](double v) { return std::isfinite(v) && v > 0.0; };
        if (!ok(cfg.gas.gamma) || !(cfg.gas.gamma > 1.0) || !ok(cfg.gas.R)) {
            throw std::invalid_argument("HRMA 3B Euler: gamma > 1 ve R > 0 olmalı");
        }
        if (cfg.boundary_order != 1 && cfg.boundary_order != 2) {
            throw std::invalid_argument("HRMA 3B Euler: boundary_order 1 ya da 2 olmalı");
        }
        if (!ok(cfg.limiter_epsilon)) {
            throw std::invalid_argument("HRMA 3B Euler: limiter_epsilon sonlu ve pozitif olmalı");
        }
        for (const Patch& p : mesh_.patches()) {
            bounds_.emplace_back(p, cfg.gas);
        }
        for (std::size_t q = 0; q < bounds_.size(); ++q) {
            const std::size_t count = mesh_.patches()[q].closed() ? 0
                                                                  : mesh_.patch_cells()[q].face.size();
            face_state_.emplace_back(kVars * count, 0.0);
        }
        build_open_faces();
        build_softness();
        for (std::size_t b = 0; b < mesh_.blocks().size(); ++b) {
            const BlockGeometry& g = mesh_.blocks()[b];
            prim_.emplace_back(kVars * g.padded, 0.0);
            sum_.emplace_back(kVars * g.padded, 0.0);
            phi_.emplace_back(g.padded, 1.0);
            std::array<std::vector<double>, 6> planes;
            for (int f = 0; f < 6; ++f) {
                planes[static_cast<std::size_t>(f)].assign(kVars * mesh_.plane_size(b, f), 0.0);
            }
            plane_flux_.push_back(std::move(planes));
        }
        for (const BlockGeometry& g : mesh_.blocks()) {
            scratch_.resize(std::max(scratch_.size(), g.padded), 0.0);
        }
    }

    const Mesh& mesh() const noexcept { return mesh_; }
    const Config3& config() const noexcept { return cfg_; }
    std::size_t cells() const noexcept { return mesh_.cells(); }
    std::size_t sensor_cells() const noexcept { return sensor_cells_; }
    std::size_t hll_faces() const noexcept { return hll_faces_; }
    const std::vector<std::vector<double>>& primitives() const noexcept { return prim_; }
    static constexpr std::size_t vars() noexcept { return kVars; }

    // Kütle geçiren yamanın YÜZ durumu [5][yüz] (mertebe 1'de hayaletin kendisi).
    const std::vector<std::vector<double>>& face_states() const noexcept { return face_state_; }

    // Sınırlayıcının dondurulması: `freeze` verilen durumda minmod seçimini ve
    // φ'yi kaydeder, sonraki evaluate çağrıları onları kullanır. Aynı durumda
    // dondurulmuş ve canlı kalıntı eşittir.
    void freeze(const double* U, double* rate) {
        if (cfg_.limiter == Limiter::kMinmod && pick_.empty()) {
            for (const BlockGeometry& g : mesh_.blocks()) {
                std::array<std::vector<std::uint8_t>, 3> m;
                for (std::size_t d = 0; d < 3; ++d) {
                    m[d].assign(kVars * g.face[d].area.size(), 0);
                }
                pick_.push_back(std::move(m));
            }
        }
        mode_ = Slopes::kRecord;
        try {
            evaluate(U, rate);
        } catch (...) {
            mode_ = Slopes::kLive;
            throw;
        }
        mode_ = Slopes::kFrozen;
    }
    void thaw() noexcept { mode_ = Slopes::kLive; }
    bool frozen() const noexcept { return mode_ == Slopes::kFrozen; }

    // --- viskoz çekirdeğin (e3_viscous.hpp) iki isteği; varsayılanları Euler'dir ---
    // noslip[q] ≠ 0: q. (kütle geçirmez) yamanın hayaleti −u'dur. Yalnız ilk iç
    // yüzün yeniden kurmasını etkiler (2B `mirror_wall_noslip` ile aynı); yüz
    // akısı yine [0, p* S, 0]'dır.
    void set_noslip(std::vector<char> noslip) { noslip_ = std::move(noslip); }
    // Yüzlerin kütle akısını (+d yönlü, [blok][d][yüz]) sakla: SA taşınımı.
    void record_mass_flux(bool on) {
        mass_.clear();
        for (std::size_t b = 0; on && b < mesh_.blocks().size(); ++b) {
            std::array<std::vector<double>, 3> m;
            for (std::size_t d = 0; d < 3; ++d) {
                m[d].assign(mesh_.blocks()[b].face[d].area.size(), 0.0);
            }
            mass_.push_back(std::move(m));
        }
    }
    const std::vector<std::array<std::vector<double>, 3>>& mass_flux() const noexcept {
        return mass_;
    }

    // 'external' yamanın hayaletleri: (5, n1, n2, 2), son eksen katman.
    void set_external(std::size_t patch, const double* values) {
        const Patch& p = mesh_.patches().at(patch);
        if (p.kind != PatchKind::kExternal) {
            throw MeshError("yama/tur", "yama '" + p.name + "' 'external' değil");
        }
        const PatchCells& c = mesh_.patch_cells()[patch];
        const std::size_t m = c.face.size();
        const std::size_t np = mesh_.blocks()[p.at.block].padded;
        for (std::size_t q = 0; q < m; ++q) {
            for (std::size_t g = 0; g < kGhost; ++g) {
                Prim3 w{};
                for (std::size_t v = 0; v < kVars; ++v) {
                    w[v] = values[(v * m + q) * kGhost + g];
                }
                if (!physical3(w)) {
                    throw euler::NonPhysicalState("HRMA 3B Euler: '" + p.name +
                                                  "' yamasının verilen hayaleti fiziksel değil");
                }
                for (std::size_t v = 0; v < kVars; ++v) {
                    prim_[p.at.block][v * np + c.ghost[g][q]] = w[v];
                    if (g == 0) {
                        face_state_[patch][v * m + q] = w[v];
                    }
                }
            }
        }
    }
    // Zamana bağlı sınır: yamanın sayısal verisi (p, p0, T0, …) değişir, türü ve
    // ağdaki yeri değişmez. Geçersiz değer adlı ret, eski veri durur.
    void set_patch_params(std::size_t patch, const PatchParams& params) {
        Patch p = mesh_.patches().at(patch);
        p.params = params;
        bounds_[patch] = PatchBoundary(p, cfg_.gas);
    }
    // Kaynak q (dU/dt birimi), [5][N]; nullptr kaldırır.
    void set_source(const double* q) {
        source_.clear();
        if (q != nullptr) {
            source_.assign(q, q + kVars * cells());
            for (const double v : source_) {
                if (!std::isfinite(v)) {
                    throw std::invalid_argument("HRMA 3B Euler: kaynak terimi sonlu olmalı");
                }
            }
        }
    }

    // U → rate = dU/dt. Fiziksel olmayan durumda NonPhysicalState.
    void evaluate(const double* U, double* rate) {
        HRMA_FPE_SCOPE(guard, "e3.residual");
        load(U);
        fill_ghosts();
        if (mode_ != Slopes::kFrozen) {
            shocked_ = cfg_.shock_sensor != ShockSensor::kOff && cfg_.limiter != Limiter::kFirstOrder && sensor();
        }
        hll_faces_ = 0;
        for (std::size_t b = 0; b < mesh_.blocks().size(); ++b) {
            par::fill(sum_[b], 0.0);
            switch (cfg_.limiter) {
                case Limiter::kMinmod:
                    mode_ == Slopes::kLive     ? sweep_phi<Limiter::kMinmod, Slopes::kLive>(b)
                    : mode_ == Slopes::kRecord ? sweep_phi<Limiter::kMinmod, Slopes::kRecord>(b)
                                               : sweep_phi<Limiter::kMinmod, Slopes::kFrozen>(b);
                    break;
                case Limiter::kNone:
                    sweep_phi<Limiter::kNone, Slopes::kLive>(b);
                    break;
                case Limiter::kVanAlbada:
                    sweep_phi<Limiter::kVanAlbada, Slopes::kLive>(b);
                    break;
                case Limiter::kFirstOrder:
                    sweep<Limiter::kFirstOrder, false, Slopes::kLive>(b);
                    break;
            }
            finish(b, rate);
        }
        guard.finish();
    }

    // Yalnız ilkeller (Δt ve önkoşul için), hayaletler dahil.
    void load_state(const double* U) {
        HRMA_FPE_SCOPE(guard, "e3.load_state");
        load(U);
        fill_ghosts();
        guard.finish();
    }

    // Son evaluate/load_state'in ilkelleriyle Δt[N].
    void local_dt(double cfl, double* dt) const {
        HRMA_FPE_SCOPE(guard, "e3.local_dt");
        for (std::size_t b = 0; b < mesh_.blocks().size(); ++b) {
            const BlockGeometry& g = mesh_.blocks()[b];
            const span_checked<const double> w(prim_[b].data(), prim_[b].size());
            const span_checked<double> out(dt + mesh_.offset(b), g.cells);
            par::each(g.n[0], g.n[1] * g.n[2], 20.0, [&](std::size_t i) {
                for (std::size_t j = 0; j < g.n[1]; ++j) {
                    for (std::size_t k = 0; k < g.n[2]; ++k) {
                        const std::size_t p = g.pad(i, j, k);
                        const std::size_t c = g.cell(i, j, k);
                        out[c] = cfl * g.volume[c] / spectral_sum(g, w, p, {i, j, k});
                    }
                }
            });
        }
        guard.finish();
    }

    PatchFlux patch_flux(std::size_t patch) const noexcept {
        const Patch& p = mesh_.patches()[patch];
        const PatchCells& c = mesh_.patch_cells()[patch];
        const auto& plane = plane_flux_[p.at.block][static_cast<std::size_t>(p.at.face)];
        const std::size_t width = plane.size() / kVars;
        const double sign = c.max_side ? 1.0 : -1.0;
        double s[kVars] = {};
        for (const std::size_t q : c.slot) {
            for (std::size_t v = 0; v < kVars; ++v) {
                s[v] += sign * plane[v * width + q];
            }
        }
        return {s[0], {s[1], s[2], s[3]}, s[4]};
    }
    // Yüz düzleminin son akıları, +d yönlü, [5][düzlem].
    const std::vector<double>& plane_flux(std::size_t b, int f) const noexcept {
        return plane_flux_[b][static_cast<std::size_t>(f)];
    }

private:
    static constexpr std::size_t kStrip = 64;

    // Bir şerit yüzün kenar durumları ve akısı (parçanın kendi yığınında).
    struct StripData {
        double left[kVars][kStrip];
        double right[kVars][kStrip];
        double flux[kVars][kStrip];
        std::size_t hll_faces = 0;
    };

    // Mertebe 2'de yüz durumu akıya doğrudan giren yüzler: (blok, yüz)
    // düzleminde yama numarası + 1 (0: yok) ve yamadaki sıra.
    struct OpenPlane {
        std::vector<std::uint32_t> patch, entry;
    };
    void build_open_faces() {
        open_.resize(6 * mesh_.blocks().size());
        if (cfg_.boundary_order != 2) {
            return;
        }
        for (std::size_t q = 0; q < bounds_.size(); ++q) {
            const Patch& p = mesh_.patches()[q];
            if (p.kind != PatchKind::kInletTotal && p.kind != PatchKind::kOutletPressure) {
                continue;
            }
            const PatchCells& c = mesh_.patch_cells()[q];
            OpenPlane& o = open_[6 * p.at.block + static_cast<std::size_t>(p.at.face)];
            if (o.patch.empty()) {
                o.patch.assign(mesh_.plane_size(p.at.block, p.at.face), 0);
                o.entry.assign(o.patch.size(), 0);
            }
            for (std::size_t m = 0; m < c.slot.size(); ++m) {
                o.patch[c.slot[m]] = static_cast<std::uint32_t>(q + 1);
                o.entry[c.slot[m]] = static_cast<std::uint32_t>(m);
            }
        }
    }
    // van Albada'nın κ_c = K·V_c/L³'ü (dolgulu; sınır hayaletinde iç hücreninki).
    void build_softness() {
        if (cfg_.limiter != Limiter::kVanAlbada) {
            return;
        }
        const double L3 = mesh_.extent() * mesh_.extent() * mesh_.extent();
        for (const BlockGeometry& g : mesh_.blocks()) {
            soft_.emplace_back(g.padded, 0.0);
            for (std::size_t i = 0; i < g.n[0]; ++i) {
                for (std::size_t j = 0; j < g.n[1]; ++j) {
                    for (std::size_t k = 0; k < g.n[2]; ++k) {
                        soft_.back()[g.pad(i, j, k)] =
                            cfg_.limiter_epsilon * g.volume[g.cell(i, j, k)] / L3;
                    }
                }
            }
        }
        exchange_scalar(mesh_, soft_);
        for (std::size_t q = 0; q < mesh_.patches().size(); ++q) {
            const PatchCells& c = mesh_.patch_cells()[q];
            std::vector<double>& s = soft_[mesh_.patches()[q].at.block];
            for (std::size_t m = 0; m < c.face.size(); ++m) {
                s[c.ghost[0][m]] = s[c.inner[0][m]];
            }
        }
    }
    template <Limiter kLimiter, Slopes kMode>
    void sweep_phi(std::size_t b) {
        shocked_ ? sweep<kLimiter, true, kMode>(b) : sweep<kLimiter, false, kMode>(b);
    }

    // Sensörün yön işareti için durgunluk sınırı (Mach): bunun altındaki hız
    // sıfır sayılır. Durgun bölgede yuvarlama artığı hızın işareti rastgeledir
    // ve şok ayağında "sıkışma" kararını çevirir. ÖLÇÜLDÜ (22 Ara 2026, Sod,
    // N = 100, rastgele dönük tüp): sınır yokken eksenel tüpten fark 3e-3.
    static constexpr double kStillness = 1.0e-10;

    [[noreturn]] void reject(const char* where, const BlockGeometry& g, const Index3& c,
                             double rho, double p) const {
        char text[160];
        std::snprintf(text, sizeof(text), "rho=%.6g kg/m^3, p=%.6g Pa", rho, p);
        throw euler::NonPhysicalState(std::string("HRMA 3B Euler: fiziksel olmayan durum (") +
                                      where + "; " + g.label(c) + "): " + text);
    }

    // Σ_6 yüz (|u·S| + a|S|).
    double spectral_sum(const BlockGeometry& g, const span_checked<const double>& w,
                        std::size_t p, const Index3& c) const noexcept {
        const double u = w[g.padded + p];
        const double v = w[2 * g.padded + p];
        const double z = w[3 * g.padded + p];
        const double a = euler::sound_speed(w[p], w[4 * g.padded + p], cfg_.gas.gamma);
        double total = 0.0;
        for (std::size_t d = 0; d < 3; ++d) {
            const FaceSet& f = g.face[d];
            Index3 q = c;
            for (std::size_t side = 0; side < 2; ++side) {
                q[d] = c[d] + side;
                const std::size_t e = f.index(q[0], q[1], q[2]);
                total += (std::fabs(u * f.nx[e] + v * f.ny[e] + z * f.nz[e]) + a) * f.area[e];
            }
        }
        return total;
    }

    void load(const double* U) {
        const std::size_t total = cells();
        const double gm1 = cfg_.gas.gamma - 1.0;
        for (std::size_t b = 0; b < mesh_.blocks().size(); ++b) {
            const BlockGeometry& g = mesh_.blocks()[b];
            const std::size_t np = g.padded;
            const std::size_t nk = g.n[2];
            const span_checked<const double> u(U, kVars * total);
            const span_checked<double> w(prim_[b].data(), prim_[b].size());
            par::each(g.n[0], g.n[1] * nk, 4.0, [&](std::size_t i) {
                for (std::size_t j = 0; j < g.n[1]; ++j) {
                    const std::size_t c = mesh_.offset(b) + g.cell(i, j, 0);
                    const std::size_t p = g.pad(i, j, 0);
                    const double* u0 = u.subspan(c, nk).data();
                    const double* u1 = u.subspan(total + c, nk).data();
                    const double* u2 = u.subspan(2 * total + c, nk).data();
                    const double* u3 = u.subspan(3 * total + c, nk).data();
                    const double* u4 = u.subspan(4 * total + c, nk).data();
                    double* w0 = w.subspan(p, nk).data();
                    double* w1 = w.subspan(np + p, nk).data();
                    double* w2 = w.subspan(2 * np + p, nk).data();
                    double* w3 = w.subspan(3 * np + p, nk).data();
                    double* w4 = w.subspan(4 * np + p, nk).data();
                    // Sonluluk karşılaştırmadan ÖNCE (debug tuzağı).
                    unsigned bad = 0;
                    for (std::size_t k = 0; k < nk; ++k) {
                        bad |= static_cast<unsigned>(!std::isfinite(u0[k])) |
                               static_cast<unsigned>(!std::isfinite(u1[k])) |
                               static_cast<unsigned>(!std::isfinite(u2[k])) |
                               static_cast<unsigned>(!std::isfinite(u3[k])) |
                               static_cast<unsigned>(!std::isfinite(u4[k]));
                    }
                    if (bad == 0) {
                        for (std::size_t k = 0; k < nk; ++k) {
                            bad |= static_cast<unsigned>(!(u0[k] > 0.0));
                        }
                    }
                    if (bad != 0) {
                        for (std::size_t k = 0; k < nk; ++k) {
                            const bool finite = std::isfinite(u0[k]) && std::isfinite(u1[k]) &&
                                                std::isfinite(u2[k]) && std::isfinite(u3[k]) &&
                                                std::isfinite(u4[k]);
                            if (!finite || !(u0[k] > 0.0)) {
                                reject("durum", g, {i, j, k}, u0[k], std::nan(""));
                            }
                        }
                    }
                    for (std::size_t k = 0; k < nk; ++k) {
                        const double rho = u0[k];
                        const double vx = u1[k] / rho;
                        const double vy = u2[k] / rho;
                        const double vz = u3[k] / rho;
                        w0[k] = rho;
                        w1[k] = vx;
                        w2[k] = vy;
                        w3[k] = vz;
                        w4[k] = gm1 * (u4[k] - 0.5 * rho * (vx * vx + vy * vy + vz * vz));
                    }
                    for (std::size_t k = 0; k < nk; ++k) {
                        bad |= static_cast<unsigned>(!std::isfinite(w4[k]));
                    }
                    if (bad == 0) {
                        for (std::size_t k = 0; k < nk; ++k) {
                            bad |= static_cast<unsigned>(!(w4[k] > 0.0));
                        }
                    }
                    for (std::size_t k = 0; bad != 0 && k < nk; ++k) {
                        if (!euler::physical(w0[k], w4[k])) {
                            reject("durum", g, {i, j, k}, w0[k], w4[k]);
                        }
                    }
                }
            });
        }
    }

    void fill_ghosts() {
        exchange_state(mesh_, prim_);
        for (std::size_t q = 0; q < bounds_.size(); ++q) {
            const PatchBoundary& bc = bounds_[q];
            if (bc.kind() == PatchKind::kExternal) {
                continue;
            }
            const std::size_t b = mesh_.patches()[q].at.block;
            const BlockGeometry& g = mesh_.blocks()[b];
            const PatchCells& c = mesh_.patch_cells()[q];
            const FaceSet& f = g.face[c.dir];
            const double sign = c.max_side ? 1.0 : -1.0;
            const span_checked<double> w(prim_[b].data(), prim_[b].size());
            const auto get = [&](std::size_t p) noexcept {
                return Prim3{w[p], w[g.padded + p], w[2 * g.padded + p], w[3 * g.padded + p],
                             w[4 * g.padded + p]};
            };
            const auto put = [&](std::size_t p, const Prim3& s) noexcept {
                for (std::size_t v = 0; v < kVars; ++v) {
                    w[v * g.padded + p] = s[v];
                }
            };
            const bool mirrored = mesh_.patches()[q].closed();
            const bool noslip = !noslip_.empty() && noslip_[q] != 0;
            const bool linear = cfg_.boundary_order == 2 && g.n[c.dir] >= 2;
            const bool slip = mesh_.patches()[q].kind == PatchKind::kSlipWall;
            const std::size_t count = c.face.size();
            par::items(c.face.size(), 25.0, [&](std::size_t m) {
                const std::size_t e = c.face[m];
                const Vec3 n{sign * f.nx[e], sign * f.ny[e], sign * f.nz[e]};
                if (noslip) {
                    for (std::size_t depth = 0; depth < kGhost; ++depth) {
                        const Prim3 s = get(c.inner[depth][m]);
                        put(c.ghost[depth][m], {s[0], -s[1], -s[2], -s[3], s[4]});
                    }
                    if (linear) {
                        put(c.ghost[0][m],
                            extrapolate_noslip(get(c.inner[0][m]), get(c.inner[1][m])));
                    }
                    return;
                }
                if (mirrored) {
                    put(c.ghost[0][m],
                        linear && slip
                            ? extrapolate_slip(get(c.inner[0][m]), get(c.inner[1][m]), n)
                            : mirror(get(c.inner[0][m]), n));
                    put(c.ghost[1][m], mirror(get(c.inner[1][m]), n));
                    return;
                }
                const Prim3 w1 = get(c.inner[0][m]);
                const Prim3 wb = linear ? bc.face_second(w1, get(c.inner[1][m]), n)
                                        : bc.ghost(w1, n);
                if (!physical3(wb)) {
                    throw euler::NonPhysicalState("HRMA 3B Euler: '" + mesh_.patches()[q].name +
                                                  "' sınırında fiziksel olmayan hayalet durumu");
                }
                for (std::size_t v = 0; v < kVars; ++v) {
                    face_state_[q][v * count + m] = wb[v];
                }
                Prim3 out = wb;
                if (linear && bc.kind() != PatchKind::kFarField) {
                    for (std::size_t v = 0; v < kVars; ++v) {
                        out[v] = 2.0 * wb[v] - w1[v];
                    }
                }
                put(c.ghost[0][m], out);
                put(c.ghost[1][m], out);
            });
        }
    }

    // φ'yi kurar; hiçbir hücrede ν > θ_alt yoksa false (φ okunmaz).
    bool sensor() {
        bool shocked = false;
        sensor_cells_ = 0;
        for (std::size_t b = 0; b < mesh_.blocks().size(); ++b) {
            const BlockGeometry& g = mesh_.blocks()[b];
            const span_checked<const double> w(prim_[b].data(), prim_[b].size());
            const span_checked<const double> p = w.subspan(4 * g.padded, g.padded);
            par::fill(phi_[b], 0.0);
            const span_checked<double> nu(phi_[b].data(), g.padded);
            bool hit[par::kMaxParts] = {};
            par::rows(g.n[0], 6.0 * static_cast<double>(g.n[1] * g.n[2]), [&](const par::Range& part) {
                bool any = false;
                for (std::size_t i = part.lo; i < part.hi; ++i) {
                    for (std::size_t j = 0; j < g.n[1]; ++j) {
                        for (std::size_t k0 = 0; k0 < g.n[2]; k0 += kStrip) {
                            const std::size_t n = std::min(kStrip, g.n[2] - k0);
                            const std::size_t c0 = g.pad(i, j, k0);
                            for (std::size_t d = 0; d < 3; ++d) {
                                double raw[kStrip];
                                const std::size_t s = g.stride[d];
                                const double* row = p.subspan(c0 - s, 2 * s + n).data() + s;
                                second_difference_strip(row, s, n, raw);
                                double top = 0.0;
                                for (std::size_t k = 0; k < n; ++k) {
                                    top = raw[k] > top ? raw[k] : top;
                                }
                                if (!(top > cfg_.sensor_threshold_low)) {
                                    continue;  // φ'yi değiştiremez
                                }
                                for (std::size_t k = 0; k < n; ++k) {
                                    if (!(raw[k] > cfg_.sensor_threshold_low)) {
                                        continue;
                                    }
                                    const std::size_t c = c0 + k;
                                    const Vec3 e = g.line_direction(d, {i, j, k0 + k});
                                    const double raw_vel = w[g.padded + c] * e[0] +
                                                           w[2 * g.padded + c] * e[1] +
                                                           w[3 * g.padded + c] * e[2];
                                    const double still =
                                        kStillness * norm(e) *
                                        euler::sound_speed(w[c], p[c], cfg_.gas.gamma);
                                    const double vel = std::fabs(raw_vel) > still ? raw_vel : 0.0;
                                    const double v =
                                        cfg_.shock_sensor == ShockSensor::kJst
                                            ? euler::pressure_switch(p[c - s], p[c], p[c + s], vel)
                                            : continuous_switch(p[c - s], p[c], p[c + s],
                                                                raw_vel / norm(e),
                                                                euler::sound_speed(w[c], p[c],
                                                                                   cfg_.gas.gamma),
                                                                cfg_.sensor_threshold_low);
                                    nu[c] = v > nu[c] ? v : nu[c];
                                    any = any || v > cfg_.sensor_threshold_low;
                                }
                            }
                        }
                    }
                }
                hit[part.part] = any;
            });
            for (const bool h : hit) {
                shocked = shocked || h;
            }
        }
        if (!shocked) {
            return false;
        }
        // 3×3×3 komşuluk maksimumu. Ham ν arayüzden bir kez alınır, sonra üç
        // geçiş HAYALET SATIRLARI DA kapsar: sonuç geçiş sırasından, yani blok
        // dizin yönlerinden bağımsızdır (2B'nin "her geçişten önce taşı" kuralı
        // dizinleri döndürülmüş iki blokta geçiş sırasına bağlı kalırdı; bekçi:
        // test_e3_aki.py blok bölme testi). İki arayüzün buluştuğu blok
        // KENARINDA çapraz komşu okunmaz (kenar hayaleti yok, değeri 0).
        exchange_scalar(mesh_, phi_);
        for (std::size_t b = 0; b < mesh_.blocks().size(); ++b) {
            for (std::size_t d = 0; d < 3; ++d) {
                spread_maximum(b, d);
            }
        }
        exchange_scalar(mesh_, phi_);
        for (std::size_t b = 0; b < mesh_.blocks().size(); ++b) {
            const BlockGeometry& g = mesh_.blocks()[b];
            par::items(phi_[b].size(), 2.0, [&](std::size_t q) {
                double& v = phi_[b][q];
                v = euler::slope_factor(v, cfg_.sensor_threshold, cfg_.sensor_threshold_low);
                if (cfg_.shock_sensor == ShockSensor::kContinuous) {
                    v = smooth_ramp(v);
                }
            });
            std::size_t count[par::kMaxParts] = {};
            par::rows(g.n[0], static_cast<double>(g.n[1] * g.n[2]), [&](const par::Range& part) {
                std::size_t cells = 0;
                for (std::size_t i = part.lo; i < part.hi; ++i) {
                    for (std::size_t j = 0; j < g.n[1]; ++j) {
                        for (std::size_t k = 0; k < g.n[2]; ++k) {
                            cells += phi_[b][g.pad(i, j, k)] < 1.0 ? 1u : 0u;
                        }
                    }
                }
                count[part.part] = cells;
            });
            for (const std::size_t c : count) {
                sensor_cells_ += c;
            }
        }
        return true;
    }

    // d yönünde maksimum; henüz geçilmemiş yönlerde bir hayalet satırı dahil.
    void spread_maximum(std::size_t b, std::size_t d) noexcept {
        const BlockGeometry& g = mesh_.blocks()[b];
        const span_checked<double> nu(phi_[b].data(), g.padded);
        const span_checked<double> tmp(scratch_.data(), g.padded);
        const std::size_t s = g.stride[d];
        const std::size_t ej = d < 1 ? 1 : 0;
        const std::size_t ek = d < 2 ? 1 : 0;
        const std::size_t nk = g.n[2] + 2 * ek;
        const auto larger = [](double x, double y) noexcept { return x > y ? x : y; };
        for (int copy = 0; copy < 2; ++copy) {
            par::each(g.n[0], g.n[1] * g.n[2], 1.0, [&](std::size_t i) {
                for (std::size_t j = 0; j < g.n[1] + 2 * ej; ++j) {
                    const std::size_t c = g.pad(i, 0, 0) + j * g.stride[1] - ej * g.stride[1] - ek;
                    for (std::size_t k = 0; copy == 0 && k < nk; ++k) {
                        tmp[c + k] = larger(nu[c + k], larger(nu[c + k - s], nu[c + k + s]));
                    }
                    for (std::size_t k = 0; copy == 1 && k < nk; ++k) {
                        nu[c + k] = tmp[c + k];
                    }
                }
            });
        }
    }

    // Bir blokta üç yönün yüzleri. Yön d'nin yüzü q: sol hücre q − ê_d.
    template <Limiter kLimiter, bool kPhi, Slopes kMode>
    void sweep(std::size_t b) {
        const BlockGeometry& g = mesh_.blocks()[b];
        for (std::size_t d = 0; d < 3; ++d) {
            const FaceSet& f = g.face[d];
            const std::vector<std::uint8_t>& closed_lo =
                mesh_.closed(b, 2 * static_cast<int>(d));
            const std::vector<std::uint8_t>& closed_hi =
                mesh_.closed(b, 2 * static_cast<int>(d) + 1);
            // Akının toplandığı yöne dik bölünme (başlık notu).
            const bool split_j = d == 0;
            const std::size_t rows = split_j ? f.shape[1] : f.shape[0];
            std::size_t hll[par::kMaxParts] = {};
            const double ns_per_row = 40.0 * static_cast<double>(f.area.size() / rows);
            par::rows(rows, ns_per_row, [&](const par::Range& part) {
                StripData s;
                for (std::size_t i = split_j ? 0 : part.lo; i < (split_j ? f.shape[0] : part.hi); ++i) {
                    for (std::size_t j = split_j ? part.lo : 0; j < (split_j ? part.hi : f.shape[1]); ++j) {
                        for (std::size_t k0 = 0; k0 < f.shape[2]; k0 += kStrip) {
                            const std::size_t n = std::min(kStrip, f.shape[2] - k0);
                            strip<kLimiter, kPhi, kMode>(b, d, {i, j, k0}, n, s);
                            // Sınır düzlemi: kütle geçirmez yüzler + akı kaydı.
                            if (d < 2) {
                                const std::size_t q = d == 0 ? i : j;
                                if (q == 0 || q == g.n[d]) {
                                    const std::size_t row = d == 0 ? j : i;
                                    for (std::size_t k = 0; k < n; ++k) {
                                        const std::size_t slot = row * g.n[2] + k0 + k;
                                        boundary_face(b, d, q != 0, slot,
                                                      q == 0 ? closed_lo : closed_hi,
                                                      f.index(i, j, k0 + k), k, s);
                                    }
                                }
                            } else {
                                const std::size_t slot = i * g.n[1] + j;
                                if (k0 == 0) {
                                    boundary_face(b, d, false, slot, closed_lo, f.index(i, j, 0), 0, s);
                                }
                                if (k0 + n == f.shape[2]) {
                                    boundary_face(b, d, true, slot, closed_hi,
                                                  f.index(i, j, g.n[2]), n - 1, s);
                                }
                            }
                            if (!mass_.empty()) {
                                const span_checked<double> m(mass_[b][d].data(), mass_[b][d].size());
                                std::copy(s.flux[0], s.flux[0] + n,
                                          m.subspan(f.index(i, j, k0), n).data());
                            }
                            scatter(b, d, {i, j, k0}, n, s);
                        }
                    }
                }
                hll[part.part] = s.hll_faces;
            });
            for (const std::size_t h : hll) {
                hll_faces_ += h;
            }
        }
    }

    // Şerit yüzlerinin akıları → s.flux; kenar durumları (yeniden kurma
    // çerçevesinde) → s.left, s.right. Hesap yerel (yığın) dizilerde yapılır: derleyici girdi
    // ile çıktının örtüşmediğini bilir ve döngüler vektörleşir.
    template <Limiter kLimiter, bool kPhi, Slopes kMode>
    void strip(std::size_t b, std::size_t d, const Index3& q, std::size_t n, StripData& data) {
        const BlockGeometry& g = mesh_.blocks()[b];
        const FaceSet& f = g.face[d];
        const std::size_t s = g.stride[d];
        const std::size_t c = g.pad(q[0], q[1], q[2]);  // ilk yüzün SAĞ hücresi
        const span_checked<const double> w(prim_[b].data(), prim_[b].size());
        const span_checked<const double> phi_all(phi_[b].data(), phi_[b].size());
        const double* phi_m = kPhi ? phi_all.subspan(c - s, n).data() : nullptr;
        const double* phi_p = kPhi ? phi_all.subspan(c, n).data() : nullptr;
        const std::size_t e = f.index(q[0], q[1], q[2]);
        const auto face_row = [&](const std::vector<double>& v) noexcept {
                return span_checked<const double>(v.data(), v.size()).subspan(e, n).data();
        };
        const double* nx = face_row(f.nx);
        const double* ny = face_row(f.ny);
        const double* nz = face_row(f.nz);
        const double* area = face_row(f.area);
        const double* cs = face_row(f.c);
        const double* sn = face_row(f.s);

        double left[kVars][kStrip], right[kVars][kStrip];
        // ρ, u_x, p doğrudan; enine hız dört hücrede (ê2, ê3)'e izdüşümle.
        const auto cell_row = [&](std::size_t v, std::size_t m) noexcept {
                return w.subspan(v * g.padded + c + m * s - 2 * s, n).data();
        };
        // van Albada: iki hücrenin ε²'si, sırayla ρ, hız, p ölçeğinde.
        double soft[2][3][kStrip];
        if constexpr (kLimiter == Limiter::kVanAlbada) {
            const double gamma = cfg_.gas.gamma;
            for (std::size_t m = 0; m < 2; ++m) {
                const double* e2 =
                    span_checked<const double>(soft_[b].data(), g.padded).subspan(c + m * s - s, n)
                        .data();
                const double *r = cell_row(0, m + 1), *p = cell_row(4, m + 1);
                for (std::size_t k = 0; k < n; ++k) {
                    soft[m][0][k] = e2[k] * (r[k] * r[k]);
                    // Sınır hayaletinde (eğimi okunmaz) ρ = 0 olabilir.
                    soft[m][1][k] = r[k] > 0.0 ? e2[k] * gamma * p[k] / r[k] : e2[k];
                    soft[m][2][k] = e2[k] * (p[k] * p[k]);
                }
            }
        }
        // maybe_unused: öteki sınırlayıcılarda gövde nullptr'a katlanır (MSVC C4100).
        const auto soft_row = [&]([[maybe_unused]] std::size_t m,
                                  [[maybe_unused]] std::size_t v) noexcept -> const double* {
            return kLimiter == Limiter::kVanAlbada ? soft[m][v == 0 ? 0 : (v == 4 ? 2 : 1)]
                                                   : nullptr;
        };
        const auto pick_row = [&]([[maybe_unused]] std::size_t v) noexcept -> std::uint8_t* {
            if constexpr (kMode == Slopes::kLive) {
                return nullptr;
            } else {
                std::vector<std::uint8_t>& q8 = pick_[b][d];
                return span_checked<std::uint8_t>(q8.data(), q8.size())
                    .subspan(v * f.area.size() + e, n)
                    .data();
            }
        };
        for (const std::size_t v : {std::size_t{0}, std::size_t{1}, std::size_t{4}}) {
            reconstruct_strip<kLimiter, kPhi, kMode>(
                cell_row(v, 0), cell_row(v, 1), cell_row(v, 2), cell_row(v, 3), phi_m, phi_p, n,
                left[v], right[v], soft_row(0, v), soft_row(1, v), pick_row(v));
        }
        double vel[2][4][kStrip];
        for (std::size_t m = 0; m < 4; ++m) {
            const double* v = cell_row(2, m);
            const double* z = cell_row(3, m);
            for (std::size_t k = 0; k < n; ++k) {
                vel[0][m][k] = v[k] * cs[k] + z[k] * sn[k];
                vel[1][m][k] = z[k] * cs[k] - v[k] * sn[k];
            }
        }
        for (std::size_t v = 0; v < 2; ++v) {
            reconstruct_strip<kLimiter, kPhi, kMode>(
                vel[v][0], vel[v][1], vel[v][2], vel[v][3], phi_m, phi_p, n, left[v + 2],
                right[v + 2], soft_row(0, v + 2), soft_row(1, v + 2), pick_row(v + 2));
        }
        if (cfg_.boundary_order == 2) {
            const double* cell[kVars][4];
            for (std::size_t m = 0; m < 4; ++m) {
                cell[0][m] = cell_row(0, m);
                cell[1][m] = cell_row(1, m);
                cell[2][m] = vel[0][m];
                cell[3][m] = vel[1][m];
                cell[4][m] = cell_row(4, m);
            }
            boundary_states<kLimiter, kPhi>(b, d, q, n, cs, sn, cell, phi_m, phi_p, left, right);
        }
        double n2[kStrip], n3[kStrip];  // n̂'nin çerçevedeki enine bileşenleri
        for (std::size_t k = 0; k < n; ++k) {
            n2[k] = ny[k] * cs[k] + nz[k] * sn[k];
            n3[k] = nz[k] * cs[k] - ny[k] * sn[k];
        }
        unsigned bad = 0;
        for (std::size_t k = 0; k < n; ++k) {
            bad |= static_cast<unsigned>(!(left[0][k] > 0.0)) |
                   static_cast<unsigned>(!(left[4][k] > 0.0)) |
                   static_cast<unsigned>(!(right[0][k] > 0.0)) |
                   static_cast<unsigned>(!(right[4][k] > 0.0));
        }
        if (bad != 0) {
            for (std::size_t k = 0; k < n; ++k) {
                if (!euler::physical(left[0][k], left[4][k])) {
                    reject("yüz durumu", g, {q[0], q[1], q[2] + k}, left[0][k], left[4][k]);
                }
                if (!euler::physical(right[0][k], right[4][k])) {
                    reject("yüz durumu", g, {q[0], q[1], q[2] + k}, right[0][k], right[4][k]);
                }
            }
        }
        const double gamma = cfg_.gas.gamma;
        double out[kVars][kStrip];
        for (std::size_t k = 0; k < n; ++k) {
            const double l[kVars] = {left[0][k], left[1][k], left[2][k], left[3][k], left[4][k]};
            const double r[kVars] = {right[0][k], right[1][k], right[2][k], right[3][k],
                                     right[4][k]};
            double a[kVars];
            hllc_flux(l, r, nx[k], n2[k], n3[k], gamma, a);
            for (std::size_t v = 0; v < kVars; ++v) {
                out[v][k] = a[v];
            }
        }
        if constexpr (kPhi) {
            // φ = 0 çekirdeğine değen yüzlerde HLL (euler_residual.hpp notu).
            // Fiziksel sınırın hayaletinde φ = 1'dir: yalnız iç hücreye bakılır.
            // Sürekli sensörde geçiş de süreklidir: F = φ_mφ_p F_HLLC + (1 − φ_mφ_p)
            // F_HLL (iki uçta aynı sonuç); yoksa bir hücrenin φ'si sıfıra değdiği
            // anda akı HLLC'den HLL'ye atlardı.
            const bool blend = cfg_.shock_sensor == ShockSensor::kContinuous;
            for (std::size_t k = 0; cfg_.shock_band_hll && k < n; ++k) {
                const double keep = blend ? phi_m[k] * phi_p[k]
                                          : (phi_m[k] > 0.0 && phi_p[k] > 0.0 ? 1.0 : 0.0);
                if (keep >= 1.0) {
                    continue;
                }
                const double l[kVars] = {left[0][k], left[1][k], left[2][k], left[3][k],
                                         left[4][k]};
                const double r[kVars] = {right[0][k], right[1][k], right[2][k], right[3][k],
                                         right[4][k]};
                double a[kVars];
                hll_flux(l, r, nx[k], n2[k], n3[k], gamma, a);
                for (std::size_t v = 0; v < kVars; ++v) {
                    out[v][k] = keep > 0.0 ? keep * out[v][k] + (1.0 - keep) * a[v] : a[v];
                }
                ++data.hll_faces;
            }
        }
        for (std::size_t k = 0; k < n; ++k) {
            const double f2 = out[2][k], f3 = out[3][k];
            out[0][k] *= area[k];
            out[1][k] *= area[k];
            out[2][k] = (f2 * cs[k] - f3 * sn[k]) * area[k];
            out[3][k] = (f3 * cs[k] + f2 * sn[k]) * area[k];
            out[4][k] *= area[k];
        }
        for (std::size_t v = 0; v < kVars; ++v) {
            for (std::size_t k = 0; k < n; ++k) {
                data.flux[v][k] = out[v][k];
                data.left[v][k] = left[v][k];
                data.right[v][k] = right[v][k];
            }
        }
    }

    // Mertebe 2'nin sınır kuralları (e3_bc.hpp). `cell[v][m]`: v değişkeninin
    // çerçevedeki dört hücre satırı (yüz: 1 | 2).
    //   * giriş/çıkış yüzünün dış kenar durumu sınır durumu b'nin kendisidir;
    //   * o yüze komşu hücrenin sınıra dik eğimi, iki yüzünde de, sınırlanmaz
    //     (merkezî fark, φ ile çarpılır): hayaletten gelen 2(b − w₁) ile w₁ − w₂
    //     pürüzsüz akışta eşittir ve minmod aralarında zıplar (C1, 2B ölçümü);
    //   * kütle geçirmez yüzün hayalet yanı okunmaz; ρ ya da p'si 0 olabildiği
    //     için fiziksellik denetiminden önce iç kenar durumuna eşitlenir.
    template <Limiter kLimiter, bool kPhi>
    void boundary_states(std::size_t b, std::size_t d, const Index3& q, std::size_t n,
                         const double* cs, const double* sn,
                         const double* const (&cell)[kVars][4], const double* phi_m,
                         const double* phi_p, double (&left)[kVars][kStrip],
                         double (&right)[kVars][kStrip]) const noexcept {
        const std::size_t last = mesh_.blocks()[b].n[d];
        const auto central = [&](bool right_cell, std::size_t k) noexcept {
                if constexpr (kLimiter != Limiter::kFirstOrder) {
                    for (std::size_t v = 0; v < kVars; ++v) {
                        const double* const(&r)[4] = cell[v];
                        if (right_cell) {
                            const double s = 0.5 * ((r[2][k] - r[1][k]) + (r[3][k] - r[2][k]));
                            right[v][k] = r[2][k] - 0.5 * (kPhi ? s * phi_p[k] : s);
                        } else {
                            const double s = 0.5 * ((r[1][k] - r[0][k]) + (r[2][k] - r[1][k]));
                            left[v][k] = r[1][k] + 0.5 * (kPhi ? s * phi_m[k] : s);
                        }
                    }
                } else {
                    (void)right_cell;
                    (void)k;
                }
        };
        const auto side = [&](bool max_side, std::size_t at, std::size_t slot,
                              std::size_t k) noexcept {
            const std::size_t distance = max_side ? last - at : at;
            if (distance > 1) {
                return;
            }
            const int face = 2 * static_cast<int>(d) + (max_side ? 1 : 0);
            const std::vector<std::uint8_t>& closed = mesh_.closed(b, face);
            if (!closed.empty() && closed[slot] != 0) {
                double(&out)[kVars][kStrip] = max_side ? right : left;
                const double(&in)[kVars][kStrip] = max_side ? left : right;
                for (std::size_t v = 0; distance == 0 && v < kVars; ++v) {
                    out[v][k] = in[v][k];
                }
                return;
            }
            const OpenPlane& o = open_[6 * b + static_cast<std::size_t>(face)];
            if (o.patch.empty() || o.patch[slot] == 0) {
                return;
            }
            // Sınır hücresi: MAX yanında yüzün solunda (uzaklık 0) ya da sağında (1).
            central(max_side == (distance == 1), k);
            if (distance == 1) {
                return;
            }
            double(&out)[kVars][kStrip] = max_side ? right : left;
            const std::vector<double>& w = face_state_[o.patch[slot] - 1];
            const std::size_t count = w.size() / kVars, m = o.entry[slot];
            const double v = w[2 * count + m], z = w[3 * count + m];
            out[0][k] = w[m];
            out[1][k] = w[count + m];
            out[2][k] = v * cs[k] + z * sn[k];
            out[3][k] = z * cs[k] - v * sn[k];
            out[4][k] = w[4 * count + m];
        };
        const BlockGeometry& g = mesh_.blocks()[b];
        if (d < 2) {
            const std::size_t at = q[d];
            if (at > 1 && at + 1 < last) {
                return;
            }
            const std::size_t row = d == 0 ? q[1] : q[0];
            for (std::size_t k = 0; k < n; ++k) {
                side(false, at, row * g.n[2] + q[2] + k, k);
                side(true, at, row * g.n[2] + q[2] + k, k);
            }
            return;
        }
        const std::size_t slot = q[0] * g.n[1] + q[1];
        for (std::size_t k = 0; k < n; ++k) {
            const std::size_t at = q[2] + k;
            if (at <= 1 || at + 1 >= last) {
                side(false, at, slot, k);
                side(true, at, slot, k);
            }
        }
    }

    // Sınır yüzü: kapalıysa akı analitik yazılır; her durumda kaydedilir.
    void boundary_face(std::size_t b, std::size_t d, bool max_side, std::size_t slot,
                       const std::vector<std::uint8_t>& closed, std::size_t face,
                       std::size_t k, StripData& s) noexcept {
        if (!closed.empty() && closed[slot] != 0) {
            const FaceSet& f = mesh_.blocks()[b].face[d];
            const auto& side = max_side ? s.left : s.right;
            const double n2 = f.ny[face] * f.c[face] + f.nz[face] * f.s[face];
            const double n3 = f.nz[face] * f.c[face] - f.ny[face] * f.s[face];
            const double un = side[1][k] * f.nx[face] + side[2][k] * n2 + side[3][k] * n3;
            const double force = closed_face_pressure(side[0][k], un, side[4][k],
                                                      max_side ? 1.0 : -1.0, cfg_.gas.gamma) *
                                 f.area[face];
            s.flux[0][k] = 0.0;
            s.flux[1][k] = force * f.nx[face];
            s.flux[2][k] = force * f.ny[face];
            s.flux[3][k] = force * f.nz[face];
            s.flux[4][k] = 0.0;
        }
        std::vector<double>& plane = plane_flux_[b][2 * d + (max_side ? 1u : 0u)];
        const std::size_t width = plane.size() / kVars;
        for (std::size_t v = 0; v < kVars; ++v) {
            plane[v * width + slot] = s.flux[v][k];
        }
    }

    // Akı sol hücreden çıkar, sağ hücreye girer (hayalet satırları okunmaz).
    void scatter(std::size_t b, std::size_t d, const Index3& q, std::size_t n,
                 const StripData& s) noexcept {
        const BlockGeometry& g = mesh_.blocks()[b];
        const std::size_t c = g.pad(q[0], q[1], q[2]);
        const span_checked<double> sum(sum_[b].data(), sum_[b].size());
        for (std::size_t v = 0; v < kVars; ++v) {
            double* lo = sum.subspan(v * g.padded + c - g.stride[d], n).data();
            const double* f = s.flux[v];
            for (std::size_t k = 0; k < n; ++k) {
                lo[k] += f[k];
            }
            double* hi = sum.subspan(v * g.padded + c, n).data();
            for (std::size_t k = 0; k < n; ++k) {
                hi[k] -= f[k];
            }
        }
    }

    void finish(std::size_t b, double* rate) const noexcept {
        const BlockGeometry& g = mesh_.blocks()[b];
        const std::size_t total = cells();
        const span_checked<const double> sum(sum_[b].data(), sum_[b].size());
        const span_checked<double> out(rate, kVars * total);
        for (std::size_t v = 0; v < kVars; ++v) {
            par::each(g.n[0], g.n[1] * g.n[2], 1.0, [&](std::size_t i) {
                for (std::size_t j = 0; j < g.n[1]; ++j) {
                    const std::size_t c = g.cell(i, j, 0);
                    const double* s = sum.subspan(v * g.padded + g.pad(i, j, 0), g.n[2]).data();
                    const double* vol =
                        span_checked<const double>(g.volume.data(), g.cells).subspan(c, g.n[2])
                            .data();
                    double* r = out.subspan(v * total + mesh_.offset(b) + c, g.n[2]).data();
                    for (std::size_t k = 0; k < g.n[2]; ++k) {
                        r[k] = -s[k] / vol[k];
                    }
                    if (!source_.empty()) {
                        const double* q = &source_[v * total + mesh_.offset(b) + c];
                        for (std::size_t k = 0; k < g.n[2]; ++k) {
                            r[k] += q[k];
                        }
                    }
                }
            });
        }
    }

    Mesh mesh_;
    Config3 cfg_;
    std::vector<PatchBoundary> bounds_;
    std::vector<std::vector<double>> prim_, sum_, phi_;
    std::vector<std::array<std::vector<double>, 6>> plane_flux_;
    std::vector<double> scratch_;
    std::vector<double> source_;
    std::vector<char> noslip_;
    std::vector<std::array<std::vector<double>, 3>> mass_;
    std::vector<std::vector<double>> face_state_;  // yama başına [5][yüz]
    std::vector<OpenPlane> open_;
    std::vector<std::vector<double>> soft_;        // yalnız van Albada
    std::vector<std::array<std::vector<std::uint8_t>, 3>> pick_;  // yalnız dondurmada
    Slopes mode_ = Slopes::kLive;
    bool shocked_ = false;
    std::size_t sensor_cells_ = 0;
    std::size_t hll_faces_ = 0;
};

}  // namespace hrma::native::e3
