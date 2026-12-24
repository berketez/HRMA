// euler_residual.hpp — 2B eksenel simetrik Euler kalıntısı, yerel Δt, SSP-RK2.
//
// ŞEMA (kâhin hrma/cfd/euler_core.py residual_axisym; işlem sırası aynı):
//   d(U·V)/dt = −Σ_yüzey F̂·S + [0, 0, p·2π·A_düzlem, 0]
//   * Yüz durumu: ilkel değişkenlerde MUSCL + minmod (muscl.hpp); 2 hayalet
//     katman. Şok hücrelerinde eğim çarpanı φ(ν) (JST sensörü).
//   * Akı: HLLC (riemann.hpp), yüzey-normal çerçevesinde; alan 2π içerir.
//   * Duvar yüzü: analitik geçirimsiz akı [0, p*·n̂·|S|, 0], p* iki-genişleme
//     yıldız basıncı (sol REKONSTRÜKTE durumdan). Eksen yüzünün alanı 0'dır.
//   * Δt_c = CFL·V / Σ_yüzey (|u·S| + a|S|).
//   * SSP-RK2 (Heun): Gottlieb & Shu, Math. Comp. 67 (1998).
//
// ŞOK BANDI AKISI (SEÇENEK, varsayılan KAPALI): shock_band_flux = kHll iken
// şok çekirdeği yüzlerinde (yüzün iki hücresinden biri φ = 0) HLLC yerine
// HLL kullanılır. Kaynak: gelistirme-c1 dalı, euler_core.SHOCK_BAND_FLUX_BLEND
// (kulvar raporu docs/scofield/raw/OH/A3a/cfd-c1/rapor.md) — ölçülen amacı
// ŞOKLU KARARLI HÂL LİMİT DÖNGÜSÜDÜR. Aynı kural (güçlü şok yüzlerinde temas
// dalgasız akı) carbuncle için Quirk'ün önerisidir (Quirk, Int. J. Numer.
// Methods Fluids 18, 1994 — kaynak doğrulanmadı); carbuncle etkisi ayrı
// ölçülür: tests/cfd_native/test_euler_carbuncle.py. Yalnız ikinci mertebede
// etkindir (C1 ile aynı); şoksuz akışta hiçbir yüze dokunmaz.
//
// KAPSAM DIŞI (kâhinde var, burada yok): SHOCK_SENSOR_MODE='column' (yalnız
// kıyas kipi, ürün yolu kullanmaz).
//
// BELLEK VE İŞ PARÇACIĞI: bütün çalışma dizileri kurucuda ayrılır; kalıntı ve
// zaman adımı bellek ayırmaz (advance yalnız geçmiş dizilerini döngüden önce
// ayırır). Durum nesnededir, genel/statik değişken yoktur: ayrı nesneler ayrı
// iş parçacıklarında çalışabilir, TEK nesne aynı anda iki iş parçacığından
// çağrılamaz (bağlama bunu denetler). Döngüler i-satırı bağımsızdır (akılar
// önce dizilere yazılır, sonra hücre kendi yüzlerini sabit sırada toplar) ve
// par.hpp ile bölünür: sonuç iş parçacığı sayısından bağımsızdır.
#pragma once

#include <array>
#include <cmath>
#include <cstddef>
#include <limits>
#include <stdexcept>
#include <string>
#include <vector>

#include "axisym_view.hpp"
#include "boundary.hpp"
#include "fpe.hpp"
#include "gas.hpp"
#include "muscl.hpp"
#include "par.hpp"
#include "riemann.hpp"
#include "span_checked.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::euler {

using axisym::AxisymMeshView;
using axisym::Field;
using axisym::Grid2;
using axisym::kP;
using axisym::kRho;
using axisym::kUr;
using axisym::kUz;
using axisym::make_field;

constexpr double kTwoPi = 2.0 * 3.14159265358979323846;

enum class WallBc { kSlip, kNoSlip };
enum class OutletAnchor { kExtrapolate, kCorePressure };
enum class ShockBandFlux { kHllc, kHll };
// Pb verilen ses altı çıkış yüzü. kRiemann: hayalet (ρ, u, Pb) + HLLC (kâhin).
// kPressure: Pb akıya doğrudan yazılır, giren gaz ortam haznesindendir
// (boundary.hpp, OutletFace); outlet_ambient_T0 ister.
enum class OutletFlux { kRiemann, kPressure };
enum class Slopes { kLive, kGiven };
// Eğim sınırlayıcısı. kMinmod: kâhin ve ürün. kMc: monoton merkezi (van Leer 1977
// biçimi; kaynak doğrulanmadı): pürüzsüz bölgede merkezi fark, uçta 2·min ile
// kırpık. minmod bükülme noktasında geri/ileri fark arasında zıpladığı için L∞
// mertebesini düşürür (ölçüm: tools/dogrulama).
enum class Limiter { kMinmod, kMc };

inline double mc_slope(double a, double b) noexcept {
    const double x = std::fabs(a);
    const double y = std::fabs(b);
    const double lim = 2.0 * (x < y ? x : y);
    const double mid = 0.5 * std::fabs(a + b);
    const double m = mid < lim ? mid : lim;
    return (a > 0.0 && b > 0.0) ? m : ((a < 0.0 && b < 0.0) ? -m : 0.0);
}

struct EulerConfig {
    double gamma = 0.0;
    double R = 0.0;
    double P0 = 0.0;
    double T0 = 0.0;
    bool has_pb = false;
    double pb = 0.0;
    bool second_order = true;
    int boundary_order = 1;  // 1: komşu hücrenin kopyası; 2: doğrusal dışdeğer (boundary.hpp)
    Limiter limiter = Limiter::kMinmod;
    WallBc wall_bc = WallBc::kSlip;
    OutletAnchor outlet_anchor = OutletAnchor::kExtrapolate;
    bool outlet_pb_characteristic = false;
    OutletFlux outlet_flux = OutletFlux::kRiemann;
    double outlet_ambient_T0 = 0.0;  // [K] ortamın durma sıcaklığı (yalnız kPressure); 0: verilmedi
    ShockBandFlux shock_band_flux = ShockBandFlux::kHllc;
    double sensor_threshold = kShockSensorThreshold;
    double sensor_threshold_low = kShockSensorThresholdLow;
};

// Akı bütçesi ve sensör sayımı (kâhinin aux sözlüğü).
struct FluxBudget {
    double mass_in = 0.0;
    double mass_out = 0.0;
    double energy_in = 0.0;
    double energy_out = 0.0;
    double wall_mass = 0.0;
    std::size_t sensor_columns = 0;  // eğime DOKUNAN sensör sayımı
    std::size_t sensor_cells = 0;
    std::size_t live_columns = 0;    // bu çağrıda hesaplanan sensör sayımı
    std::size_t live_cells = 0;
    std::size_t hll_faces = 0;       // HLL ile yeniden yazılan yüz sayısı
};

struct AdvanceSettings {
    std::size_t max_steps = 0;
    std::size_t step_offset = 0;     // CFL rampasının başladığı adım
    double cfl_start = 0.0;
    double cfl_max = 0.0;
    std::size_t ramp_steps = 1;
    double residual_scale = 1.0;
    double residual_tol = 0.0;       // > 0: norm/ölçek < tol olunca dur
    bool global_dt = false;          // true: bütün hücrelerde min Δt
    double t_end = -1.0;             // ≥ 0: zaman-doğru koşum (global_dt ister)
};

struct AdvanceResult {
    std::size_t steps = 0;           // kalıntı değerlendirilen adım sayısı
    double time = 0.0;               // yalnız global_dt'de anlamlı
    bool residual_below_tol = false;
    bool reached_t_end = false;
    std::vector<double> residual_norm;
    std::vector<double> mass_in;
    std::vector<double> mass_out;
};

class EulerAxisym {
public:
    // Izgara metrikleri KOPYALANIR (çağıranın dizileri sonradan değişebilir).
    EulerAxisym(const AxisymMeshView& mesh, const EulerConfig& config)
        : cfg_(checked(config)),
          reservoir_(config.gamma, config.R, config.P0, config.T0),
          ni_(mesh.ni),
          nj_(mesh.nj) {
        if (ni_ < 1 || nj_ < 2) {
            throw std::invalid_argument("HRMA Euler: ızgara en az 1×2 hücre olmalı (ni=" +
                                        std::to_string(ni_) + ", nj=" + std::to_string(nj_) +
                                        ")");
        }
        const std::size_t n = ni_ * nj_;
        volume_ = copy_metric(mesh.volume, "volume", true);
        area_planar_ = copy_metric(mesh.area_planar, "area_planar", true);
        split_faces(mesh.face_i, "face_i", nj_, faces_i_);
        split_faces(mesh.face_j, "face_j", nj_ + 1, faces_j_);
        prim_buf_.assign(kNumVars * (ni_ + 4) * (nj_ + 4), 0.0);
        slope_i_buf_.assign(kNumVars * (ni_ + 2) * nj_, 0.0);
        slope_j_buf_.assign(kNumVars * ni_ * (nj_ + 2), 0.0);
        flux_i_buf_.assign(kNumVars * (ni_ + 1) * nj_, 0.0);
        flux_j_buf_.assign(kNumVars * ni_ * (nj_ + 1), 0.0);
        phi_buf_.assign(n, 1.0);
        scratch_buf_.assign(n, 0.0);
        stage_buf_.assign(kNumVars * n, 0.0);
        rate1_buf_.assign(kNumVars * n, 0.0);
        rate2_buf_.assign(kNumVars * n, 0.0);
        dt_buf_.assign(n, 0.0);
        in_face_buf_.assign(kNumVars * nj_, 0.0);
        out_face_buf_.assign(kNumVars * nj_, 0.0);
        out_weight_buf_.assign(nj_, 0.0);
        if (cfg_.boundary_order == 2 && ni_ < 2) {
            throw std::invalid_argument(
                "HRMA Euler: boundary_order=2 en az iki eksenel hücre ister");
        }
    }

    std::size_t ni() const noexcept { return ni_; }
    std::size_t nj() const noexcept { return nj_; }
    const EulerConfig& config() const noexcept { return cfg_; }

    // Eğim dizileri (SoA): s_i (ni+2, nj), s_j (ni, nj+2). Kâhin s_j'yi
    // (nj+2, ni) sırasında tutar; çeviri bağlamadadır.
    Field<double> slopes_i() noexcept { return make_field(slope_i_buf_.data(), ni_ + 2, nj_); }
    Field<double> slopes_j() noexcept { return make_field(slope_j_buf_.data(), ni_, nj_ + 2); }

    // dU/dt. kGiven: slopes_i()/slopes_j()'nin o anki içeriği kullanılır
    // (donmuş sınırlayıcı); kLive: minmod eğimleri hesaplanıp oraya yazılır.
    FluxBudget residual(const Field<const double>& cons, Slopes mode, const Field<double>& rate) {
        HRMA_FPE_SCOPE(guard, "euler.residual");
        const FluxBudget b = residual_unguarded(cons, mode, rate, "kalıntı girdisi");
        guard.finish();
        return b;
    }

    void local_dt(const Field<const double>& cons, double cfl, const Grid2<double>& dt) {
        HRMA_FPE_SCOPE(guard, "euler.local_dt");
        load_primitives(cons, "yerel zaman adımı girdisi");
        local_dt_from_primitives(cfl, dt);
        guard.finish();
    }

    // SSP-RK2 ile yerinde ilerletme. Adım: kalıntı → norm kaydı → (tol) →
    // Δt → iki aşama. İstisnada cons KISMEN ilerlemiş olabilir; bağlama
    // kopya üstünde çalışır, çağıranın dizisi değişmez.
    AdvanceResult advance(const Field<double>& cons, Slopes mode, const AdvanceSettings& s) {
        HRMA_FPE_SCOPE(guard, "euler.advance");
        check_settings(s);
        AdvanceResult out;
        out.residual_norm.reserve(s.max_steps);
        out.mass_in.reserve(s.max_steps);
        out.mass_out.reserve(s.max_steps);
        const Field<const double> current = as_const(cons);
        const Field<double> stage = make_field(stage_buf_.data(), ni_, nj_);
        const Field<double> rate1 = make_field(rate1_buf_.data(), ni_, nj_);
        const Field<double> rate2 = make_field(rate2_buf_.data(), ni_, nj_);
        const Grid2<double> dt(dt_buf_.data(), ni_, nj_);
        const double volume_sum = sum(volume_);
        const bool timed = s.t_end >= 0.0;
        while (out.steps < s.max_steps && !(timed && out.time >= s.t_end)) {
            const std::size_t step = s.step_offset + out.steps;
            try {
                const double ramp =
                    std::fmin(1.0, static_cast<double>(step) / static_cast<double>(s.ramp_steps));
                const double cfl = s.cfl_start + (s.cfl_max - s.cfl_start) * ramp;
                const FluxBudget b = residual_unguarded(current, mode, rate1, "1. aşama");
                const double norm = density_norm(rate1, volume_sum) / s.residual_scale;
                out.residual_norm.push_back(norm);
                out.mass_in.push_back(b.mass_in);
                out.mass_out.push_back(b.mass_out);
                ++out.steps;
                if (s.residual_tol > 0.0 && norm < s.residual_tol) {
                    out.residual_below_tol = true;
                    break;
                }
                local_dt_from_primitives(cfl, dt);  // ilkeller 1. aşamadan hazır
                if (s.global_dt) {
                    double step_dt = minimum(dt_buf_);
                    if (timed && step_dt > s.t_end - out.time) {
                        step_dt = s.t_end - out.time;
                    }
                    dt_buf_.assign(dt_buf_.size(), step_dt);
                    out.time = (timed && step_dt >= s.t_end - out.time) ? s.t_end
                                                                       : out.time + step_dt;
                }
                par::each(ni_, kNumVars * nj_, 0.5, [&](std::size_t i) {
                    for (std::size_t v = 0; v < kNumVars; ++v) {
                        const auto u = current[v].row(i);
                        const auto r1 = rate1[v].row(i);
                        const auto h = dt.row(i);
                        const auto u1 = stage[v].row(i);
                        for (std::size_t j = 0; j < nj_; ++j) {
                            u1[j] = u[j] + h[j] * r1[j];
                        }
                    }
                });
                residual_unguarded(as_const(stage), mode, rate2, "2. aşama");
                par::each(ni_, kNumVars * nj_, 0.5, [&](std::size_t i) {
                    for (std::size_t v = 0; v < kNumVars; ++v) {
                        const auto u = cons[v].row(i);
                        const auto u1 = stage[v].row(i);
                        const auto r2 = rate2[v].row(i);
                        const auto h = dt.row(i);
                        for (std::size_t j = 0; j < nj_; ++j) {
                            u[j] = 0.5 * (u[j] + u1[j] + h[j] * r2[j]);
                        }
                    }
                });
            } catch (const NonPhysicalState& e) {
                throw NonPhysicalState(std::string(e.what()) + " [adım " +
                                       std::to_string(step) + "]");
            }
        }
        out.reached_t_end = timed && out.time >= s.t_end;
        load_primitives(current, "koşum sonu");  // son durum da fiziksel mi
        guard.finish();
        return out;
    }

private:
    static constexpr std::size_t kStrip = 64;

    // Yüz normalleri (birim) ve alanları — ızgara sabiti.
    struct FaceMetrics {
        std::size_t rows = 0;
        std::size_t cols = 0;
        std::vector<double> nz, nr, area;    // birim normal, |S|
        std::vector<double> sz, sr;          // ham yüzey vektörü (Δt için)
        Grid2<const double> grid(const std::vector<double>& v) const noexcept {
            return Grid2<const double>(v.data(), rows, cols);
        }
    };

    // Bir şerit yüzün sol/sağ ilkel durumları ve akıları. Yerel (yığın)
    // diziler: derleyici girdi/çıktı örtüşmesi olmadığını bilir.
    struct FaceStrip {
        double left[kNumVars][kStrip];
        double right[kNumVars][kStrip];
        double flux[kNumVars][kStrip];
    };

    static EulerConfig checked(const EulerConfig& c) {
        const auto positive = [](double x, const char* name) {
            if (!std::isfinite(x) || !(x > 0.0)) {
                throw std::invalid_argument(std::string("HRMA Euler: ") + name +
                                            " sonlu ve pozitif olmalı");
            }
        };
        if (c.boundary_order != 1 && c.boundary_order != 2) {
            throw std::invalid_argument("HRMA Euler: boundary_order 1 ya da 2 olmalı");
        }
        positive(c.gamma, "gamma");
        if (!(c.gamma > 1.0)) {
            throw std::invalid_argument("HRMA Euler: gamma > 1 olmalı");
        }
        positive(c.R, "R");
        positive(c.P0, "P0");
        positive(c.T0, "T0");
        if (c.has_pb) {
            positive(c.pb, "Pb");
        }
        if (c.outlet_flux == OutletFlux::kPressure && (!c.has_pb || c.outlet_pb_characteristic)) {
            throw std::invalid_argument("HRMA Euler: outlet_flux 'pressure' yalnız Pb ile ve "
                                        "karakteristik hayalet kapalıyken tanımlı");
        }
        if (!std::isfinite(c.outlet_ambient_T0) || c.outlet_ambient_T0 < 0.0 ||
            (c.outlet_ambient_T0 > 0.0 && c.outlet_flux != OutletFlux::kPressure)) {
            throw std::invalid_argument("HRMA Euler: outlet_ambient_T0 sonlu ve >= 0 olmalı; "
                                        "yalnız outlet_flux 'pressure' ile verilir");
        }
        if (!std::isfinite(c.sensor_threshold) || !std::isfinite(c.sensor_threshold_low) ||
            !(c.sensor_threshold_low >= 0.0 && c.sensor_threshold_low < c.sensor_threshold)) {
            throw std::invalid_argument("HRMA Euler: 0 ≤ θ_alt < θ olmalı (şok sensörü)");
        }
        return c;
    }

    void check_settings(const AdvanceSettings& s) const {
        const auto fail = [](const char* text) {
            throw std::invalid_argument(std::string("HRMA Euler ilerletme: ") + text);
        };
        if (!std::isfinite(s.cfl_start) || !std::isfinite(s.cfl_max) || !(s.cfl_start > 0.0) ||
            !(s.cfl_max > 0.0)) {
            fail("CFL sonlu ve pozitif olmalı");
        }
        if (s.ramp_steps < 1) {
            fail("ramp_steps ≥ 1 olmalı");
        }
        if (!std::isfinite(s.residual_scale) || !(s.residual_scale > 0.0)) {
            fail("residual_scale sonlu ve pozitif olmalı");
        }
        if (!std::isfinite(s.residual_tol) || !(s.residual_tol >= 0.0)) {
            fail("residual_tol sonlu ve ≥ 0 olmalı");
        }
        if (!std::isfinite(s.t_end)) {
            fail("t_end sonlu olmalı");
        }
        if (s.t_end >= 0.0 && !s.global_dt) {
            fail("t_end zaman-doğru koşumdur; global_dt gerekir");
        }
    }

    std::vector<double> copy_metric(const Grid2<const double>& g, const char* name,
                                    bool positive) const {
        const std::size_t n = g.size();
        std::vector<double> out(n);
        const span_checked<const double> src(g.data(), n);
        for (std::size_t k = 0; k < n; ++k) {
            if (!std::isfinite(src[k]) || (positive && !(src[k] > 0.0))) {
                throw std::invalid_argument(std::string("HRMA Euler: ") + name +
                                            " metriği sonlu ve pozitif olmalı (hücre " +
                                            std::to_string(k) + ")");
            }
            out[k] = src[k];
        }
        return out;
    }

    // (…, 2) yüzey vektörü → birim normal + alan. Sıfır alanlı yüz (eksen):
    // normal (0, 1); akı alanla çarpılıp sıfırlanır (kâhin _unit_normals).
    static void split_faces(const Grid2<const double>& src, const char* name, std::size_t cols,
                            FaceMetrics& m) {
        const std::size_t n = src.rows() * cols;
        m.rows = src.rows();
        m.cols = cols;
        for (auto* v : {&m.nz, &m.nr, &m.area, &m.sz, &m.sr}) {
            v->assign(n, 0.0);
        }
        const span_checked<const double> s(src.data(), 2 * n);
        for (std::size_t k = 0; k < n; ++k) {
            const double sz = s[2 * k];
            const double sr = s[2 * k + 1];
            if (!std::isfinite(sz) || !std::isfinite(sr)) {
                throw std::invalid_argument(std::string("HRMA Euler: ") + name +
                                            " sonlu olmalı (yüz " + std::to_string(k) + ")");
            }
            const double area = std::sqrt(sz * sz + sr * sr);
            m.sz[k] = sz;
            m.sr[k] = sr;
            m.area[k] = area;
            m.nz[k] = area > 0.0 ? sz / area : 0.0;
            m.nr[k] = area > 0.0 ? sr / area : 1.0;
        }
    }

    static Field<const double> as_const(const Field<double>& f) noexcept {
        return {Grid2<const double>(f[0].data(), f[0].rows(), f[0].cols()),
                Grid2<const double>(f[1].data(), f[1].rows(), f[1].cols()),
                Grid2<const double>(f[2].data(), f[2].rows(), f[2].cols()),
                Grid2<const double>(f[3].data(), f[3].rows(), f[3].cols())};
    }

    static double sum(const std::vector<double>& v) noexcept {
        double s = 0.0;
        for (const double x : v) {
            s += x;
        }
        return s;
    }

    static double minimum(const std::vector<double>& v) noexcept {
        double m = std::numeric_limits<double>::max();
        for (const double x : v) {
            m = x < m ? x : m;
        }
        return m;
    }

    // Yoğunluk kalıntısının hacim ağırlıklı L2 normu (steady.py res_norm,
    // ölçeklenmemiş).
    double density_norm(const Field<double>& rate, double volume_sum) const noexcept {
        const Grid2<const double> vol(volume_.data(), ni_, nj_);
        double s = 0.0;
        for (std::size_t i = 0; i < ni_; ++i) {
            const auto r = rate[kRho].row(i);
            const auto v = vol.row(i);
            for (std::size_t j = 0; j < nj_; ++j) {
                s += r[j] * r[j] * v[j];
            }
        }
        return std::sqrt(s / volume_sum);
    }

    // Hayalet katmanlı ilkel alan: hücre (i, j) → satır i + 2, sütun j + 2.
    Field<double> prim() noexcept { return make_field(prim_buf_.data(), ni_ + 4, nj_ + 4); }

    void load_primitives(const Field<const double>& cons, const char* where) {
        const Field<double> w = prim();
        par::each(ni_, nj_, 3.0, [&](std::size_t i) {
            const Rows out{w[0].row(i + 2).subspan(2, nj_), w[1].row(i + 2).subspan(2, nj_),
                           w[2].row(i + 2).subspan(2, nj_), w[3].row(i + 2).subspan(2, nj_)};
            cons_to_prim_row(rows_of(cons, i), out, nj_, cfg_.gamma, i, where);
        });
    }

    static PrimState get(const Field<double>& w, std::size_t row, std::size_t col) noexcept {
        return {w[kRho](row, col), w[kUz](row, col), w[kUr](row, col), w[kP](row, col)};
    }
    static void put(const Field<double>& w, std::size_t row, std::size_t col,
                    const PrimState& s) noexcept {
        w[kRho](row, col) = s.rho;
        w[kUz](row, col) = s.uz;
        w[kUr](row, col) = s.ur;
        w[kP](row, col) = s.p;
    }

    PrimState outlet_state(const PrimState& w, double nz, double nr, double p_core,
                           bool has_core, std::size_t j) const {
        const double g = cfg_.gamma;
        const bool subsonic = normal_mach(w, nz, nr, g) < 1.0;
        if (!subsonic) {
            return w;
        }
        if (!cfg_.has_pb) {
            return has_core ? outlet_characteristic(w, nz, nr, p_core, g, ni_ - 1, j) : w;
        }
        if (cfg_.outlet_pb_characteristic) {
            return outlet_characteristic(w, nz, nr, cfg_.pb, g, ni_ - 1, j);
        }
        return {w.rho, w.uz, w.ur, cfg_.pb};
    }

    // boundary_order = 2: yüz durumu b saklanır (akı onu doğrudan kullanır, donmuş
    // eğimden etkilenmez); hayalet 2b − w yalnız iç hücrenin eğimi ve sensör içindir.
    void put_face(std::vector<double>& face, std::size_t j, const PrimState& b) noexcept {
        face[j] = b.rho;
        face[nj_ + j] = b.uz;
        face[2 * nj_ + j] = b.ur;
        face[3 * nj_ + j] = b.p;
    }
    static PrimState reflect(const PrimState& b, const PrimState& w) noexcept {
        return {2.0 * b.rho - w.rho, 2.0 * b.uz - w.uz, 2.0 * b.ur - w.ur, 2.0 * b.p - w.p};
    }

    void fill_ghosts() {
        const bool linear = cfg_.boundary_order == 2;
        const Field<double> w = prim();
        const std::size_t last = ni_ + 1;  // hücre ni−1'in dolgulu satırı
        const auto nz_i = faces_i_.grid(faces_i_.nz);
        const auto nr_i = faces_i_.grid(faces_i_.nr);
        double p_core = 0.0;
        double mach_prev = 0.0;
        double p_prev = 0.0;
        bool has_core = false;
        for (std::size_t j = 0; j < nj_; ++j) {
            const std::size_t c = j + 2;
            const PrimState first = get(w, 2, c);
            if (linear) {
                const PrimState in = inlet_state_second(first, get(w, 3, c), reservoir_, j);
                put_face(in_face_buf_, j, in);
                const PrimState ghost = reflect(in, first);
                put(w, 0, c, ghost);
                put(w, 1, c, ghost);
            } else {
                const PrimState in = inlet_state(first, reservoir_, j);
                put(w, 0, c, in);
                put(w, 1, c, in);
            }
            const PrimState last_cell = get(w, last, c);
            const PrimState cell =
                linear ? extrapolate_face(last_cell, get(w, last - 1, c)) : last_cell;
            const double nz = nz_i(ni_, j);
            const double nr = nr_i(ni_, j);
            // Çekirdek basıncı çapası: eksenden bu hücreye kadarki SON
            // süpersonik hücrenin basıncı (yalnız Pb verilmemişken).
            if (!cfg_.has_pb && cfg_.outlet_anchor == OutletAnchor::kCorePressure &&
                !(normal_mach(cell, nz, nr, cfg_.gamma) < 1.0)) {
                p_core = cell.p;
                has_core = true;
            }
            if (linear) {
                const double mach = normal_mach(cell, nz, nr, cfg_.gamma);
                if (has_core && mach < 1.0 && j > 0 && !(mach_prev < 1.0)) {
                    p_core = sonic_pressure(mach_prev, p_prev, mach, cell.p);
                }
                mach_prev = mach;
                p_prev = cell.p;
            }
            PrimState ghost = outlet_state(cell, nz, nr, p_core, has_core, j);
            if (cfg_.outlet_flux == OutletFlux::kPressure) {
                double weight = 0.0;
                if (normal_mach(cell, nz, nr, cfg_.gamma) < 1.0) {
                    const OutletFace b =
                        outlet_pressure_face(cell, nz, nr, cfg_.pb, cfg_.outlet_ambient_T0, cfg_.R,
                                             cfg_.gamma, ni_ - 1, j);
                    ghost = b.state;
                    weight = b.weight;
                }
                out_weight_buf_[j] = weight;
                if (!linear) {
                    put_face(out_face_buf_, j, ghost);
                }
            }
            if (linear) {
                put_face(out_face_buf_, j, ghost);
                ghost = reflect(ghost, last_cell);
            }
            put(w, last + 1, c, ghost);
            put(w, last + 2, c, ghost);
        }
        const auto nz_j = faces_j_.grid(faces_j_.nz);
        const auto nr_j = faces_j_.grid(faces_j_.nr);
        for (std::size_t i = 0; i < ni_; ++i) {
            const std::size_t r = i + 2;
            put(w, r, 1, mirror_axis(get(w, r, 2)));
            put(w, r, 0, mirror_axis(get(w, r, 3)));
            const PrimState w1 = get(w, r, nj_ + 1);
            const PrimState w2 = get(w, r, nj_);
            if (cfg_.wall_bc == WallBc::kSlip) {
                const double nz = nz_j(i, nj_);
                const double nr = nr_j(i, nj_);
                put(w, r, nj_ + 2, linear ? extrapolate_wall_slip(w1, w2, nz, nr)
                                          : mirror_wall_slip(w1, nz, nr));
                put(w, r, nj_ + 3, mirror_wall_slip(w2, nz, nr));
            } else {
                put(w, r, nj_ + 2, linear ? extrapolate_wall_noslip(w1, w2)
                                          : mirror_wall_noslip(w1));
                put(w, r, nj_ + 3, mirror_wall_noslip(w2));
            }
        }
    }

    // ν hesapla; hiçbir hücrede ν > θ_alt yoksa false (φ'ye dokunulmaz).
    bool evaluate_sensor() {
        const Field<double> w = prim();
        const Grid2<double> nu(phi_buf_.data(), ni_, nj_);
        const Grid2<double> tmp(scratch_buf_.data(), ni_, nj_);
        double top[par::kMaxParts] = {};
        par::rows(ni_, 5.0 * static_cast<double>(nj_), [&](const par::Range& part) {
            double nu_max = 0.0;
            for (std::size_t i = part.lo; i < part.hi; ++i) {
                const auto p0 = w[kP].row(i + 2);
                const auto pm = w[kP].row(i + 1);
                const auto pp = w[kP].row(i + 3);
                const auto uz = w[kUz].row(i + 2);
                const auto ur = w[kUr].row(i + 2);
                const auto out = nu.row(i);
                for (std::size_t j = 0; j < nj_; ++j) {
                    const std::size_t c = j + 2;
                    const double nu_i = pressure_switch(pm[c], p0[c], pp[c], uz[c]);
                    const double nu_j = pressure_switch(p0[c - 1], p0[c], p0[c + 1], ur[c]);
                    out[j] = nu_i > nu_j ? nu_i : nu_j;
                }
                for (std::size_t j = 0; j < nj_; ++j) {
                    nu_max = out[j] > nu_max ? out[j] : nu_max;
                }
            }
            top[part.part] = nu_max;
        });
        double nu_max = 0.0;
        for (const double x : top) {
            nu_max = x > nu_max ? x : nu_max;
        }
        if (!(nu_max > cfg_.sensor_threshold_low)) {
            return false;
        }
        max3x3(nu, tmp);
        par::each(ni_, nj_, 1.0, [&](std::size_t i) {
            const auto row = nu.row(i);
            for (std::size_t j = 0; j < nj_; ++j) {
                row[j] = slope_factor(row[j], cfg_.sensor_threshold, cfg_.sensor_threshold_low);
            }
        });
        return true;
    }

    void count_sensor(std::size_t& columns, std::size_t& cells) const noexcept {
        const Grid2<const double> phi(phi_buf_.data(), ni_, nj_);
        for (std::size_t i = 0; i < ni_; ++i) {
            const auto row = phi.row(i);
            std::size_t in_column = 0;
            for (std::size_t j = 0; j < nj_; ++j) {
                in_column += row[j] < 1.0 ? 1u : 0u;
            }
            cells += in_column;
            columns += in_column > 0 ? 1u : 0u;
        }
    }

    void live_slopes(bool apply_sensor) {
        const Field<double> w = prim();
        const Field<double> si = slopes_i();
        const Field<double> sj = slopes_j();
        const Grid2<const double> phi(phi_buf_.data(), ni_, nj_);
        const bool mc = cfg_.limiter == Limiter::kMc;
        par::each(ni_ + 2, kNumVars * nj_, 1.0, [&](std::size_t k) {  // hücre i = k − 1
            for (std::size_t v = 0; v < kNumVars; ++v) {
                const auto lo = w[v].row(k);
                const auto mid = w[v].row(k + 1);
                const auto hi = w[v].row(k + 2);
                const auto s = si[v].row(k);
                if (cfg_.boundary_order == 2 && k == ni_) {  // çıkış hücresi: içeriden
                    const bool positive = v == kRho || v == kP;
                    for (std::size_t j = 0; j < nj_; ++j) {
                        const double d = mid[j + 2] - lo[j + 2];
                        const double floor = -mid[j + 2];
                        s[j] = positive && d < floor ? floor : d;
                    }
                } else if (cfg_.boundary_order == 2 && k == 1) {  // giriş hücresi: merkezi
                    for (std::size_t j = 0; j < nj_; ++j) {
                        s[j] = 0.5 * ((mid[j + 2] - lo[j + 2]) + (hi[j + 2] - mid[j + 2]));
                    }
                } else if (mc) {
                    for (std::size_t j = 0; j < nj_; ++j) {
                        s[j] = mc_slope(mid[j + 2] - lo[j + 2], hi[j + 2] - mid[j + 2]);
                    }
                } else {
                    for (std::size_t j = 0; j < nj_; ++j) {
                        s[j] = minmod(mid[j + 2] - lo[j + 2], hi[j + 2] - mid[j + 2]);
                    }
                }
                if (apply_sensor && k >= 1 && k <= ni_) {
                    const auto f = phi.row(k - 1);
                    for (std::size_t j = 0; j < nj_; ++j) {
                        s[j] *= f[j];
                    }
                }
            }
        });
        par::each(ni_, kNumVars * nj_, 1.0, [&](std::size_t i) {
            for (std::size_t v = 0; v < kNumVars; ++v) {
                const auto c = w[v].row(i + 2);
                const auto s = sj[v].row(i);
                if (mc) {
                    for (std::size_t k = 0; k < nj_ + 2; ++k) {
                        s[k] = mc_slope(c[k + 1] - c[k], c[k + 2] - c[k + 1]);
                    }
                } else {
                    for (std::size_t k = 0; k < nj_ + 2; ++k) {  // hücre j = k − 1
                        s[k] = minmod(c[k + 1] - c[k], c[k + 2] - c[k + 1]);
                    }
                }
                if (cfg_.boundary_order == 2) {  // duvar hücresi: içeriden
                    const double d = c[nj_ + 1] - c[nj_];
                    const double floor = -c[nj_ + 1];
                    s[nj_] = (v == kRho || v == kP) && d < floor ? floor : d;
                }
                if (apply_sensor) {
                    const auto f = phi.row(i);
                    for (std::size_t j = 0; j < nj_; ++j) {
                        s[j + 1] *= f[j];
                    }
                }
            }
        });
    }

    // Şeridin yüz durumları fiziksel mi (donmuş eğim pozitifliği bozabilir).
    static bool strip_physical(const FaceStrip& s, std::size_t n) noexcept {
        unsigned bad = 0;
        for (std::size_t k = 0; k < n; ++k) {
            bad |= static_cast<unsigned>(!(s.left[kRho][k] > 0.0)) |
                   static_cast<unsigned>(!(s.left[kP][k] > 0.0)) |
                   static_cast<unsigned>(!(s.right[kRho][k] > 0.0)) |
                   static_cast<unsigned>(!(s.right[kP][k] > 0.0));
        }
        return bad == 0;
    }

    [[noreturn]] static void throw_face(const FaceStrip& s, std::size_t n, const char* where,
                                        std::size_t i, std::size_t j0) {
        for (std::size_t k = 0; k < n; ++k) {
            for (const auto* side : {&s.left, &s.right}) {
                const double rho = (*side)[kRho][k];
                const double p = (*side)[kP][k];
                if (!physical(rho, p)) {
                    throw_nonphysical(where, i, j0 + k, rho, p);
                }
            }
        }
        throw NonPhysicalState(std::string("HRMA Euler: fiziksel olmayan yüz durumu (") + where +
                               ")");
    }

    // Döndür → Riemann → geri döndür → alanla çarp.
    template <class Riemann>
    static HRMA_FORCE_INLINE void directional_flux(const double (&l)[kNumVars],
                                                   const double (&r)[kNumVars], double nz,
                                                   double nr, double area, double g,
                                                   const Riemann& riemann,
                                                   double (&f)[kNumVars]) noexcept {
        const FaceState left{l[kRho], l[kUz] * nz + l[kUr] * nr, -l[kUz] * nr + l[kUr] * nz,
                             l[kP]};
        const FaceState right{r[kRho], r[kUz] * nz + r[kUr] * nr, -r[kUz] * nr + r[kUr] * nz,
                              r[kP]};
        const FaceFlux q = riemann(left, right, g);
        f[0] = q.mass * area;
        f[1] = (q.mom_n * nz - q.mom_t * nr) * area;
        f[2] = (q.mom_n * nr + q.mom_t * nz) * area;
        f[3] = q.energy * area;
    }

    static void strip_flux(FaceStrip& s, std::size_t n, const span_checked<const double>& nz,
                           const span_checked<const double>& nr,
                           const span_checked<const double>& area, double g) noexcept {
        for (std::size_t k = 0; k < n; ++k) {
            const double l[kNumVars] = {s.left[0][k], s.left[1][k], s.left[2][k], s.left[3][k]};
            const double r[kNumVars] = {s.right[0][k], s.right[1][k], s.right[2][k],
                                        s.right[3][k]};
            double f[kNumVars];
            directional_flux(l, r, nz[k], nr[k], area[k], g, Hllc{}, f);
            s.flux[0][k] = f[0];
            s.flux[1][k] = f[1];
            s.flux[2][k] = f[2];
            s.flux[3][k] = f[3];
        }
    }

    // i-yüzü (f, j): hücre f−1 | f. Dolgulu satırlar f + 1 ve f + 2.
    void fluxes_i(bool use_slopes) {
        const Field<double> w = prim();
        const Field<double> s = slopes_i();
        const Field<double> flux = make_field(flux_i_buf_.data(), ni_ + 1, nj_);
        const auto nz = faces_i_.grid(faces_i_.nz);
        const auto nr = faces_i_.grid(faces_i_.nr);
        const auto area = faces_i_.grid(faces_i_.area);
        par::each(ni_ + 1, nj_, 20.0, [&](std::size_t f) {
            FaceStrip strip;
            for (std::size_t j0 = 0; j0 < nj_; j0 += kStrip) {
                const std::size_t n = nj_ - j0 < kStrip ? nj_ - j0 : kStrip;
                for (std::size_t v = 0; v < kNumVars; ++v) {
                    const auto wl = w[v].row(f + 1).subspan(j0 + 2, n);
                    const auto wr = w[v].row(f + 2).subspan(j0 + 2, n);
                    if (use_slopes) {
                        const auto sl = s[v].row(f).subspan(j0, n);
                        const auto sr = s[v].row(f + 1).subspan(j0, n);
                        for (std::size_t k = 0; k < n; ++k) {
                            strip.left[v][k] = wl[k] + 0.5 * sl[k];
                            strip.right[v][k] = wr[k] - 0.5 * sr[k];
                        }
                    } else {
                        for (std::size_t k = 0; k < n; ++k) {
                            strip.left[v][k] = wl[k];
                            strip.right[v][k] = wr[k];
                        }
                    }
                    if (cfg_.boundary_order == 2 && f == 0) {
                        for (std::size_t k = 0; k < n; ++k) {
                            strip.left[v][k] = in_face_buf_[v * nj_ + j0 + k];
                        }
                    }
                    if (cfg_.boundary_order == 2 && f == ni_) {
                        for (std::size_t k = 0; k < n; ++k) {
                            strip.right[v][k] = out_face_buf_[v * nj_ + j0 + k];
                        }
                    }
                }
                if (!strip_physical(strip, n)) {
                    throw_face(strip, n, "i-yüzü", f, j0);
                }
                strip_flux(strip, n, nz.row(f).subspan(j0, n), nr.row(f).subspan(j0, n),
                           area.row(f).subspan(j0, n), cfg_.gamma);
                for (std::size_t v = 0; v < kNumVars; ++v) {
                    const auto out = flux[v].row(f).subspan(j0, n);
                    for (std::size_t k = 0; k < n; ++k) {
                        out[k] = strip.flux[v][k];
                    }
                }
            }
        });
    }

    // Çıkış yüzünde F = (1 − w)·F_Riemann + w·F(b) (OutletFlux::kPressure).
    void blend_outlet_flux() {
        const Field<double> flux = make_field(flux_i_buf_.data(), ni_ + 1, nj_);
        const auto nz = faces_i_.grid(faces_i_.nz);
        const auto nr = faces_i_.grid(faces_i_.nr);
        const auto area = faces_i_.grid(faces_i_.area);
        const double g = cfg_.gamma;
        for (std::size_t j = 0; j < nj_; ++j) {
            const double q = out_weight_buf_[j];
            if (!(q > 0.0)) {
                continue;
            }
            const PrimState b{out_face_buf_[j], out_face_buf_[nj_ + j], out_face_buf_[2 * nj_ + j],
                              out_face_buf_[3 * nj_ + j]};
            const double un = b.uz * nz(ni_, j) + b.ur * nr(ni_, j);
            const double s = area(ni_, j);
            const double m = b.rho * un;
            const double h = g / (g - 1.0) * b.p / b.rho + 0.5 * (b.uz * b.uz + b.ur * b.ur);
            const double f[kNumVars] = {m * s, (m * b.uz + b.p * nz(ni_, j)) * s,
                                        (m * b.ur + b.p * nr(ni_, j)) * s, m * h * s};
            for (std::size_t v = 0; v < kNumVars; ++v) {
                flux[v](ni_, j) = (1.0 - q) * flux[v](ni_, j) + q * f[v];
            }
        }
    }

    // j-yüzü (i, f): hücre f−1 | f. Son yüz (f = nj) duvardır: akısı burada
    // hesaplanmaz, sol rekonstrükte durumdan analitik kurulur.
    void fluxes_j(bool use_slopes) {
        const Field<double> w = prim();
        const Field<double> s = slopes_j();
        const Field<double> flux = make_field(flux_j_buf_.data(), ni_, nj_ + 1);
        const auto nz = faces_j_.grid(faces_j_.nz);
        const auto nr = faces_j_.grid(faces_j_.nr);
        const auto area = faces_j_.grid(faces_j_.area);
        const double g = cfg_.gamma;
        par::each(ni_, nj_, 20.0, [&](std::size_t i) {
            FaceStrip strip;
            for (std::size_t f0 = 0; f0 < nj_; f0 += kStrip) {
                const std::size_t n = nj_ - f0 < kStrip ? nj_ - f0 : kStrip;
                for (std::size_t v = 0; v < kNumVars; ++v) {
                    const auto cells = w[v].row(i + 2).subspan(f0 + 1, n + 1);
                    if (use_slopes) {
                        const auto sl = s[v].row(i).subspan(f0, n + 1);
                        for (std::size_t k = 0; k < n; ++k) {
                            strip.left[v][k] = cells[k] + 0.5 * sl[k];
                            strip.right[v][k] = cells[k + 1] - 0.5 * sl[k + 1];
                        }
                    } else {
                        for (std::size_t k = 0; k < n; ++k) {
                            strip.left[v][k] = cells[k];
                            strip.right[v][k] = cells[k + 1];
                        }
                    }
                }
                if (!strip_physical(strip, n)) {
                    throw_face(strip, n, "j-yüzü", i, f0);
                }
                strip_flux(strip, n, nz.row(i).subspan(f0, n), nr.row(i).subspan(f0, n),
                           area.row(i).subspan(f0, n), g);
                for (std::size_t v = 0; v < kNumVars; ++v) {
                    const auto out = flux[v].row(i).subspan(f0, n);
                    for (std::size_t k = 0; k < n; ++k) {
                        out[k] = strip.flux[v][k];
                    }
                }
            }
            // Duvar yüzü.
            double wl[kNumVars];
            for (std::size_t v = 0; v < kNumVars; ++v) {
                wl[v] = w[v](i + 2, nj_ + 1) + (use_slopes ? 0.5 * s[v](i, nj_) : 0.0);
            }
            if (!physical(wl[kRho], wl[kP])) {
                throw_nonphysical("duvar yüzü", i, nj_, wl[kRho], wl[kP]);
            }
            const double wnz = nz(i, nj_);
            const double wnr = nr(i, nj_);
            const double un = wl[kUz] * wnz + wl[kUr] * wnr;
            const double a = sound_speed(wl[kRho], wl[kP], g);
            const double p_star = wall_star_pressure(wl[kP], un / a, g);
            const double wall_area = area(i, nj_);
            flux[0](i, nj_) = 0.0;
            flux[1](i, nj_) = p_star * wnz * wall_area;
            flux[2](i, nj_) = p_star * wnr * wall_area;
            flux[3](i, nj_) = 0.0;
        });
    }

    // Şok çekirdeği (φ = 0) yüzlerinde HLL. Sınır yüzünde yalnız içteki
    // hücreye bakılır (kâhin shock_band_face_weights). Duvar yüzü analitiktir,
    // dokunulmaz. Döner: yeniden yazılan yüz sayısı.
    std::size_t overwrite_shock_faces(bool use_slopes) {
        const Field<double> w = prim();
        const Grid2<const double> phi(phi_buf_.data(), ni_, nj_);
        const auto core = [&](std::size_t i, std::size_t j) noexcept { return phi(i, j) <= 0.0; };
        std::size_t count_i[par::kMaxParts] = {};
        std::size_t count_j[par::kMaxParts] = {};
        const Field<double> si = slopes_i();
        const Field<double> fi = make_field(flux_i_buf_.data(), ni_ + 1, nj_);
        par::rows(ni_ + 1, 3.0 * static_cast<double>(nj_), [&](const par::Range& part) {
            std::size_t faces = 0;
            for (std::size_t f = part.lo; f < part.hi; ++f) {
                for (std::size_t j = 0; j < nj_; ++j) {
                    if (!((f > 0 && core(f - 1, j)) || (f < ni_ && core(f, j)))) {
                        continue;
                    }
                    double l[kNumVars];
                    double r[kNumVars];
                    double q[kNumVars];
                    for (std::size_t v = 0; v < kNumVars; ++v) {
                        l[v] = w[v](f + 1, j + 2) + (use_slopes ? 0.5 * si[v](f, j) : 0.0);
                        r[v] = w[v](f + 2, j + 2) - (use_slopes ? 0.5 * si[v](f + 1, j) : 0.0);
                        if (cfg_.boundary_order == 2 && f == 0) {
                            l[v] = in_face_buf_[v * nj_ + j];
                        }
                        if (cfg_.boundary_order == 2 && f == ni_) {
                            r[v] = out_face_buf_[v * nj_ + j];
                        }
                    }
                    directional_flux(l, r, faces_i_.grid(faces_i_.nz)(f, j),
                                     faces_i_.grid(faces_i_.nr)(f, j),
                                     faces_i_.grid(faces_i_.area)(f, j), cfg_.gamma, Hll{}, q);
                    for (std::size_t v = 0; v < kNumVars; ++v) {
                        fi[v](f, j) = q[v];
                    }
                    ++faces;
                }
            }
            count_i[part.part] = faces;
        });
        const Field<double> sj = slopes_j();
        const Field<double> fj = make_field(flux_j_buf_.data(), ni_, nj_ + 1);
        par::rows(ni_, 3.0 * static_cast<double>(nj_), [&](const par::Range& part) {
            std::size_t faces = 0;
            for (std::size_t i = part.lo; i < part.hi; ++i) {
                for (std::size_t f = 0; f < nj_; ++f) {
                    if (!((f > 0 && core(i, f - 1)) || core(i, f))) {
                        continue;
                    }
                    double l[kNumVars];
                    double r[kNumVars];
                    double q[kNumVars];
                    for (std::size_t v = 0; v < kNumVars; ++v) {
                        l[v] = w[v](i + 2, f + 1) + (use_slopes ? 0.5 * sj[v](i, f) : 0.0);
                        r[v] = w[v](i + 2, f + 2) - (use_slopes ? 0.5 * sj[v](i, f + 1) : 0.0);
                    }
                    directional_flux(l, r, faces_j_.grid(faces_j_.nz)(i, f),
                                     faces_j_.grid(faces_j_.nr)(i, f),
                                     faces_j_.grid(faces_j_.area)(i, f), cfg_.gamma, Hll{}, q);
                    for (std::size_t v = 0; v < kNumVars; ++v) {
                        fj[v](i, f) = q[v];
                    }
                    ++faces;
                }
            }
            count_j[part.part] = faces;
        });
        std::size_t faces = 0;
        for (std::size_t p = 0; p < par::kMaxParts; ++p) {
            faces += count_i[p] + count_j[p];
        }
        return faces;
    }

    // Akı toplamı + geometrik kaynak: r-momentuma p·2π·A_düzlem.
    void assemble(const Field<double>& rate) noexcept {
        const Field<double> fi = make_field(flux_i_buf_.data(), ni_ + 1, nj_);
        const Field<double> fj = make_field(flux_j_buf_.data(), ni_, nj_ + 1);
        const Field<double> w = prim();
        const Grid2<const double> vol(volume_.data(), ni_, nj_);
        const Grid2<const double> planar(area_planar_.data(), ni_, nj_);
        par::each(ni_, kNumVars * nj_, 1.0, [&](std::size_t i) {
            for (std::size_t v = 0; v < kNumVars; ++v) {
                const auto lo = fi[v].row(i);
                const auto hi = fi[v].row(i + 1);
                const auto side = fj[v].row(i);
                const auto out = rate[v].row(i);
                for (std::size_t j = 0; j < nj_; ++j) {
                    out[j] = -(hi[j] - lo[j]) - (side[j + 1] - side[j]);
                }
                if (v == kUr) {
                    const auto p = w[kP].row(i + 2).subspan(2, nj_);
                    const auto a = planar.row(i);
                    for (std::size_t j = 0; j < nj_; ++j) {
                        out[j] += p[j] * kTwoPi * a[j];
                    }
                }
                const auto vv = vol.row(i);
                for (std::size_t j = 0; j < nj_; ++j) {
                    out[j] /= vv[j];
                }
            }
        });
    }

    FluxBudget residual_unguarded(const Field<const double>& cons, Slopes mode,
                                  const Field<double>& rate, const char* where) {
        load_primitives(cons, where);
        fill_ghosts();
        const bool live = mode == Slopes::kLive;
        const bool use_slopes = !live || cfg_.second_order;
        const bool band = cfg_.second_order && cfg_.shock_band_flux == ShockBandFlux::kHll;
        FluxBudget b;
        const bool shocked =
            cfg_.second_order && (live || band) ? evaluate_sensor() : false;
        if (shocked) {
            count_sensor(b.live_columns, b.live_cells);
            if (live) {
                b.sensor_columns = b.live_columns;
                b.sensor_cells = b.live_cells;
            }
        }
        if (live && cfg_.second_order) {
            live_slopes(shocked);
        }
        fluxes_i(use_slopes);
        fluxes_j(use_slopes);
        if (band && shocked) {
            b.hll_faces = overwrite_shock_faces(use_slopes);
        }
        if (cfg_.outlet_flux == OutletFlux::kPressure) {
            blend_outlet_flux();
        }
        assemble(rate);
        const Field<double> fi = make_field(flux_i_buf_.data(), ni_ + 1, nj_);
        for (std::size_t j = 0; j < nj_; ++j) {
            b.mass_in += fi[0](0, j);
            b.mass_out += fi[0](ni_, j);
            b.energy_in += fi[3](0, j);
            b.energy_out += fi[3](ni_, j);
        }
        return b;
    }

    // Δt_c = CFL·V / Σ (|u·S| + a|S|); ilkeller prim()'de hazır olmalı.
    void local_dt_from_primitives(double cfl, const Grid2<double>& dt) {
        const Field<double> w = prim();
        const Grid2<const double> vol(volume_.data(), ni_, nj_);
        const auto szi = faces_i_.grid(faces_i_.sz), sri = faces_i_.grid(faces_i_.sr);
        const auto szj = faces_j_.grid(faces_j_.sz), srj = faces_j_.grid(faces_j_.sr);
        const auto ai = faces_i_.grid(faces_i_.area), aj = faces_j_.grid(faces_j_.area);
        const double g = cfg_.gamma;
        par::each(ni_, nj_, 6.0, [&](std::size_t i) {
            const auto rho = w[kRho].row(i + 2).subspan(2, nj_);
            const auto uz = w[kUz].row(i + 2).subspan(2, nj_);
            const auto ur = w[kUr].row(i + 2).subspan(2, nj_);
            const auto p = w[kP].row(i + 2).subspan(2, nj_);
            const auto z0 = szi.row(i), r0 = sri.row(i), a0 = ai.row(i);
            const auto z1 = szi.row(i + 1), r1 = sri.row(i + 1), a1 = ai.row(i + 1);
            const auto zj = szj.row(i), rj = srj.row(i), sj = aj.row(i);
            const auto v = vol.row(i);
            const auto out = dt.row(i);
            for (std::size_t j = 0; j < nj_; ++j) {
                const double a = sound_speed(rho[j], p[j], g);
                const auto speed = [&](double sz, double sr, double area) noexcept {
                    return std::fabs(uz[j] * sz + ur[j] * sr) + a * area;
                };
                const double spectral = speed(z0[j], r0[j], a0[j]) + speed(z1[j], r1[j], a1[j]) +
                                        speed(zj[j], rj[j], sj[j]) +
                                        speed(zj[j + 1], rj[j + 1], sj[j + 1]);
                out[j] = cfl * v[j] / spectral;
            }
        });
    }

    EulerConfig cfg_;
    Reservoir reservoir_;
    std::size_t ni_;
    std::size_t nj_;
    std::vector<double> volume_;
    std::vector<double> area_planar_;
    FaceMetrics faces_i_;
    FaceMetrics faces_j_;
    std::vector<double> prim_buf_;
    std::vector<double> slope_i_buf_;
    std::vector<double> slope_j_buf_;
    std::vector<double> flux_i_buf_;
    std::vector<double> flux_j_buf_;
    std::vector<double> phi_buf_;
    std::vector<double> scratch_buf_;
    std::vector<double> stage_buf_;
    std::vector<double> rate1_buf_;
    std::vector<double> rate2_buf_;
    std::vector<double> dt_buf_;
    std::vector<double> in_face_buf_;   // boundary_order = 2: giriş yüzü [ρ|u_z|u_r|p]
    std::vector<double> out_face_buf_;  // boundary_order = 2: çıkış yüzü
    std::vector<double> out_weight_buf_;  // OutletFlux::kPressure: F(b)'nin payı (nj)
};

}  // namespace hrma::native::euler
