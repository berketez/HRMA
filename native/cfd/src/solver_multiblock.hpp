// solver_multiblock.hpp — ÇOK BLOKLU lüle + jet, ZAMAN DOĞRU Euler (3.1 SÜRÜCÜ).
//
// SSP-RK2, bütün bloklarda TEK (küresel) Δt; döngünün tamamı C++'tadır.
// Yeni akı/sınır formülü YOKTUR: HLLC/HLL riemann.hpp, MUSCL + JST anahtarı
// muscl.hpp, hayaletler ve duvar akısı mb_exchange.hpp / ambient_bc.hpp,
// rezervuar girişi boundary.hpp. Kâhin: tools/mb_oracle.py (Python Euler
// çekirdeği + aynı hayaletler) — ölçüt tests/cfd_native/test_surucu_cokblok.py.
//
// JST φ ARAYÜZDE TAŞINIR (COKBLOK devri, madde 3). 3×3 komşuluk maksimumu iki
// geçiştir (önce i, sonra j); her geçişten önce ara dizi, sonunda φ komşu
// bloktan alınır. Taşınmazsa arayüzün iki yanı aynı yüzde farklı kenar durumu
// kurar ve korunum bozulur. Arayüz akısı farkı her adımda ÖLÇÜLÜR
// (max_flux_defect) ve MIN yanı MAX yanına eşitlenir.
//
// ZAMAN ORTALAMASI: Δt ağırlıklı toplam, adımın SONUNDAKİ durumla
// (mb_plume_run.py ile aynı kural). Altı alan: ρ, u_z, u_r, p, Mach, p/ρ. Mach
// ve p/ρ AYRI toplanır: ortalama ilkellerden kurulan ū/√(γp̄/ρ̄), yoğunluğu
// salınan bölgede anlık alanların hiçbirinde olmayan Mach verir (ölçüldü). Euler jetinin karışım tabakası
// Kelvin–Helmholtz kararsızdır (PLUM_KABUL.md §5); tek anlık alan "kararlı
// plüm" DEĞİLDİR.
//
// Durum yalnız TAMAMLANAN adımda değişir: fiziksel olmayan ara durumda adlı
// istisna atılır ve alan son sağlam adımda kalır.
#pragma once

#include <array>
#include <cmath>
#include <cstddef>
#include <limits>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include "ambient_bc.hpp"
#include "axisym_view.hpp"
#include "boundary.hpp"
#include "fpe.hpp"
#include "par.hpp"
#include "gas.hpp"
#include "mb_exchange.hpp"
#include "mb_grid.hpp"
#include "mb_topology.hpp"
#include "muscl.hpp"
#include "riemann.hpp"
#include "solver_axisym.hpp"
#include "span_checked.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::solver {

// --- basınç çıkışında geri akış ---------------------------------------------
//
// NEDEN AYRI BİR DAL: ambient_bc.hpp geri akışta (u_n < 0) uzak alanın Riemann
// değişmezlerini kullanır: R⁺ içeriden, R⁻ ortamdan. Bu değişmezler yalnız iki
// yanın ENTROPİSİ eşitse karşılaştırılabilir. Sıcak jet gazı çıkışta −1 m/s
// geri dönerken (T = 800 K, p = p_a, ortam 207 K) o koşul +1434 m/s ve
// 0,04·p_a'lık hayalet veriyor (ÖLÇÜLDÜ, 22 Ara 2026); HRMA sıvı jeti deniz
// seviyesinde ve 10 km'de bu yüzden çıkış yüzünde ıraksadı.
//
// Burada içeriden yalnız giden akustik uyumluluk alınır (çıkış dalıyla aynı
// bağıntı, dp + ρ a du_n = 0; entropi sıçramasından etkilenmez), giren hava ise
// durgun ortamın durma entalpisi ve entropisini taşır:
//     p_b = p_i + ρ_i a_i (u_n,i − u_b),
//     p_b = p_a [1 − (γ−1)/2 · u_b²/a_a²]^(γ/(γ−1)),   u_b ≤ 0.
// u_b = 0'da iki dal (çıkış ⟷ giriş) süreklidir. Sol − sağ fark u_b'de artan ve
// içbükeydir: kök tektir, u_b = 0'dan başlayan Newton yakınsar. Emiş ses hızında
// boğulur (u_b ≥ −a_a √(2/(γ+1))). Ortam durgun olmalıdır.
inline mb::Prim entrained_state(const mb::Prim& wi, const mb::Prim& wa, double nz, double nr,
                                double gamma) {
    const double g1 = gamma - 1.0;
    const double a_a = mb::sound_speed(wa, gamma);
    const double z = wi[0] * mb::sound_speed(wi, gamma);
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
    return mb::Prim{wa[0] * std::pow(p / wa[3], 1.0 / gamma), u * nz, u * nr, p};
}

// Basınç çıkışı: süpersonikte dışdeğerleme, ses altında p_a'ya çıkış ya da
// (doğrusal çıkış hızı negatifse) ortamdan emiş.
inline mb::Prim outlet_state(const mb::Prim& wi, const mb::Prim& wa, double nz, double nr,
                             double gamma) {
    const double a_i = mb::sound_speed(wi, gamma);
    const double un = wi[1] * nz + wi[2] * nr;
    if (un >= a_i || un + (wi[3] - wa[3]) / (wi[0] * a_i) >= 0.0) {
        return mb::outflow_at_pressure(wi, wa[3], nz, nr, gamma);
    }
    return entrained_state(wi, wa, nz, nr, gamma);
}

enum class OutletBackflow {
    kImpedance,  // outlet_state (yukarısı)
    kFarField,   // ambient_bc.hpp'nin kendi dalı (mb_oracle ile birebir kıyas)
};

// Lüle girişi ('external' yama): rezervuar ya da sabit (süpersonik) durum.
struct InletSpec {
    bool reservoir = true;
    double R = 0.0;   // yalnız rezervuar
    double P0 = 0.0;
    double T0 = 0.0;
    mb::Prim fixed{};  // ρ, u_z, u_r, p
};

struct JetConfig {
    double gamma = 0.0;
    mb::Ambient ambient;
    InletSpec inlet;
    OutletBackflow backflow = OutletBackflow::kImpedance;
    bool shock_band_hll = false;  // φ = 0 yüzlerinde HLL (euler_residual.hpp notu)
};

struct MarchSettings {
    long max_steps = 0;
    double t_end = 0.0;           // [s] mutlak benzetim zamanı
    double cfl_start = 0.0;
    double cfl = 0.0;
    long ramp_steps = 1;          // cfl_start → cfl (koşunun toplam adım sayacıyla)
    long first_order_steps = 0;   // ilk bu kadar adım birinci mertebe
    double average_from = std::numeric_limits<double>::infinity();  // [s]

    void validate() const {
        const bool ok = max_steps >= 0 && std::isfinite(t_end) && t_end >= 0.0 &&
                        std::isfinite(cfl_start) && cfl_start > 0.0 && std::isfinite(cfl) &&
                        cfl > 0.0 && ramp_steps >= 1 && first_order_steps >= 0 &&
                        !std::isnan(average_from);
        if (!ok) {
            throw std::invalid_argument("zaman ilerletme ayarı geçersiz (aralık dışı)");
        }
    }
};

struct MarchReport {
    long steps = 0;              // bu çağrıda
    std::string reason;          // t_end | max_steps | cancelled | time_budget
    double seconds = 0.0;
    double dt_last = 0.0;
};

inline constexpr std::size_t kMeanFields = 6;  // ρ, u_z, u_r, p, Mach, p/ρ

class MultiBlockEuler {
public:
    using Cells = std::vector<std::vector<double>>;  // blok başına SoA [4][ni][nj]

    // Alan KOPYALANIR: hayalet deposu bu nesneye özeldir (GIL'siz güvenli).
    MultiBlockEuler(const mb::MultiBlockDomain& domain, const JetConfig& config)
        : dom_(domain),
          cfg_(config),
          reservoir_(config.gamma, config.inlet.reservoir ? config.inlet.R : 1.0,
                     config.inlet.reservoir ? config.inlet.P0 : 1.0,
                     config.inlet.reservoir ? config.inlet.T0 : 1.0) {
        mb::require_gamma(cfg_.gamma);
        check_inlet();
        const std::size_t nb = dom_.topology().num_blocks();
        blocks_.reserve(nb);
        for (std::size_t b = 0; b < nb; ++b) {
            blocks_.emplace_back(dom_.grid(b));
            prim_ptr_.push_back(blocks_[b].prim.data());
            nu_ptr_.push_back(blocks_[b].phi.data());
            tmp_ptr_.push_back(blocks_[b].tmp.data());
            flux_view_.push_back({blocks_[b].flux_i.data(), blocks_[b].flux_j.data()});
        }
    }
    MultiBlockEuler(const MultiBlockEuler&) = delete;
    MultiBlockEuler& operator=(const MultiBlockEuler&) = delete;

    std::size_t num_blocks() const noexcept { return blocks_.size(); }
    std::size_t ni(std::size_t b) const { return blocks_.at(b).ni; }
    std::size_t nj(std::size_t b) const { return blocks_.at(b).nj; }
    double time() const noexcept { return time_; }
    long step_count() const noexcept { return step_; }
    double mean_weight() const noexcept { return mean_weight_; }
    std::vector<double>& state(std::size_t b) { return blocks_.at(b).cons; }
    const std::vector<double>& rate(std::size_t b) const { return blocks_.at(b).rate; }
    const std::vector<double>& mean_sum(std::size_t b) const { return blocks_.at(b).mean; }
    const std::array<double, 4>& max_flux_defect() const noexcept { return max_defect_; }
    bool loaded() const noexcept { return loaded_; }

    // Koşuyu sürdürme verisi (durum + sayaçlar + ortalama toplamı).
    void restart(double time, long step, double mean_weight) {
        if (!std::isfinite(time) || time < 0.0 || step < 0 || !std::isfinite(mean_weight) ||
            mean_weight < 0.0) {
            throw std::invalid_argument("sürdürme sayaçları sonlu ve >= 0 olmalı");
        }
        time_ = time;
        step_ = step;
        mean_weight_ = mean_weight;
        max_defect_.fill(0.0);
        loaded_ = true;
    }
    std::vector<double>& mean_buffer(std::size_t b) { return blocks_.at(b).mean; }

    // dU/dt: girdi cons ya da stage; sonuç blocks_[b].rate.
    void residual(bool use_stage, bool second_order) {
        load_primitives(use_stage);
        fill_external();
        mb::fill_ghosts(dom_, prim_ptr_.data(), cfg_.gamma, cfg_.ambient);
        if (cfg_.backflow == OutletBackflow::kImpedance) {
            fill_outlet();
        }
        for (std::size_t b = 0; b < blocks_.size(); ++b) {
            pad(b);
        }
        const bool shocked = second_order && sensor();
        for (std::size_t b = 0; b < blocks_.size(); ++b) {
            fluxes(b, second_order, shocked);
        }
        const std::array<double, 4> d =
            mb::interface_flux_defect(dom_.topology(), flux_view_, true);
        for (std::size_t v = 0; v < 4; ++v) {
            max_defect_[v] = d[v] > max_defect_[v] ? d[v] : max_defect_[v];
        }
        for (Block& k : blocks_) {
            assemble(k);
        }
    }

    double mass_flux_i(std::size_t b, std::size_t face) const {
        const Block& k = blocks_.at(b);
        double s = 0.0;
        for (std::size_t j = 0; j < k.nj; ++j) {
            s += k.flux_i.at(face * k.nj + j);
        }
        return s;
    }

    MarchReport advance(const MarchSettings& s, const RunControl& control) {
        s.validate();
        if (!loaded_) {
            throw std::logic_error("önce durum yüklenmeli (set_state)");
        }
        MarchReport rep;
        RunClock clock(control);
        rep.reason = "max_steps";
        while (true) {
            if (time_ >= s.t_end) {
                rep.reason = "t_end";
                break;
            }
            if (rep.steps >= s.max_steps) {
                break;
            }
            RunProgress p;
            p.evaluations = step_;
            p.time = time_;
            const Interruption k = clock.poll(p);
            if (k != Interruption::kNone) {
                rep.reason = interruption_name(k);
                break;
            }
            rep.dt_last = step(s);
            ++rep.steps;
        }
        rep.seconds = clock.elapsed();
        return rep;
    }

private:
    static constexpr std::size_t kStrip = 64;
    using Field = axisym::Field<double>;

    struct Faces {
        std::size_t rows = 0, cols = 0;
        std::vector<double> nz, nr, area, sz, sr;
        axisym::Grid2<const double> grid(const std::vector<double>& v) const noexcept {
            return {v.data(), rows, cols};
        }
    };

    struct Block {
        explicit Block(const mb::BlockMetrics& g)
            : ni(g.ni),
              nj(g.nj),
              volume(g.volume),
              planar(g.area_planar),
              cons(4 * ni * nj, 0.0),
              stage(4 * ni * nj, 0.0),
              prim(4 * ni * nj, 0.0),
              rate(4 * ni * nj, 0.0),
              mean(kMeanFields * ni * nj, 0.0),
              padded(4 * (ni + 4) * (nj + 4), 0.0),
              slope_i(4 * (ni + 2) * nj, 0.0),
              slope_j(4 * ni * (nj + 2), 0.0),
              flux_i(4 * (ni + 1) * nj, 0.0),
              flux_j(4 * ni * (nj + 1), 0.0),
              phi(ni * nj, 1.0),
              tmp(ni * nj, 0.0) {
            split(g.face_i, ni + 1, nj, fi);
            split(g.face_j, ni, nj + 1, fj);
            for (auto* v : {&phi_imin, &phi_imax}) {
                v->assign(nj, 1.0);
            }
            for (auto* v : {&phi_jmin, &phi_jmax}) {
                v->assign(ni, 1.0);
            }
        }
        // Birim normal; sıfır alanlı yüz (eksen) → (0, 1), alan 0.
        static void split(const std::vector<double>& s, std::size_t rows, std::size_t cols,
                          Faces& f) {
            f.rows = rows;
            f.cols = cols;
            const std::size_t n = rows * cols;
            for (auto* v : {&f.nz, &f.nr, &f.area, &f.sz, &f.sr}) {
                v->assign(n, 0.0);
            }
            for (std::size_t k = 0; k < n; ++k) {
                const double z = s.at(2 * k);
                const double r = s.at(2 * k + 1);
                const double a = std::sqrt(z * z + r * r);
                f.sz[k] = z;
                f.sr[k] = r;
                f.area[k] = a;
                f.nz[k] = a > 0.0 ? z / a : 0.0;
                f.nr[k] = a > 0.0 ? r / a : 1.0;
            }
        }
        Field pad_field() noexcept { return axisym::make_field(padded.data(), ni + 4, nj + 4); }

        std::size_t ni, nj;
        std::vector<double> volume, planar;
        Faces fi, fj;
        std::vector<double> cons, stage, prim, rate, mean;
        std::vector<double> padded, slope_i, slope_j, flux_i, flux_j;
        std::vector<double> phi, tmp;
        std::vector<double> phi_imin, phi_imax, phi_jmin, phi_jmax;  // arayüz φ'si
    };

    struct Strip {
        double left[4][kStrip];
        double right[4][kStrip];
        double flux[4][kStrip];
    };

    void check_inlet() const {
        const InletSpec& in = cfg_.inlet;
        for (const mb::Patch& p : dom_.topology().patches()) {
            if (p.kind == mb::PatchKind::kExternal && p.side != mb::Side::kIMin) {
                throw std::invalid_argument(
                    "'external' (giriş) yaması yalnız imin yüzünde desteklenir: " +
                    dom_.topology().label(p.block, p.side));
            }
        }
        if (cfg_.backflow == OutletBackflow::kImpedance && cfg_.ambient.state[1] != 0.0) {
            throw std::invalid_argument(
                "outlet_backflow 'impedance' yalnız durgun ortamda tanımlı (eş akışta "
                "'far_field' kullanın)");
        }
        const auto positive = [](double x) { return std::isfinite(x) && x > 0.0; };
        if (in.reservoir ? !(positive(in.R) && positive(in.P0) && positive(in.T0))
                         : !mb::physical(in.fixed)) {
            throw std::invalid_argument(
                "giriş: rezervuar (R, P0, T0 > 0) ya da fiziksel sabit durum gerekir");
        }
    }

    void load_primitives(bool use_stage) {
        HRMA_FPE_SCOPE(guard, "solver_multiblock.load_primitives");
        for (std::size_t b = 0; b < blocks_.size(); ++b) {
            Block& k = blocks_[b];
            const auto u = axisym::make_field<const double>(
                (use_stage ? k.stage : k.cons).data(), k.ni, k.nj);
            const auto w = axisym::make_field<double>(k.prim.data(), k.ni, k.nj);
            const char* name = dom_.topology().name(b).c_str();
            par::each(k.ni, k.nj, 3.0, [&](std::size_t i) {
                euler::cons_to_prim_row(euler::rows_of(u, i), euler::rows_of(w, i), k.nj,
                                        cfg_.gamma, i, name);
            });
        }
        guard.finish();
    }

    void fill_external() {
        HRMA_FPE_SCOPE(guard, "solver_multiblock.fill_external");
        for (const mb::Patch& p : dom_.topology().patches()) {
            if (p.kind != mb::PatchKind::kExternal) {
                continue;
            }
            const Block& k = blocks_[p.block];
            const std::size_t n = k.ni * k.nj;
            for (std::size_t t = p.begin; t < p.end; ++t) {
                mb::Prim w = cfg_.inlet.fixed;
                if (cfg_.inlet.reservoir) {
                    const euler::PrimState in = euler::inlet_state(
                        {k.prim[t], k.prim[n + t], k.prim[2 * n + t], k.prim[3 * n + t]},
                        reservoir_, t);
                    w = mb::Prim{in.rho, in.uz, in.ur, in.p};
                }
                for (std::size_t g = 0; g < mb::kGhostLayers; ++g) {
                    for (std::size_t v = 0; v < 4; ++v) {
                        dom_.ghosts().layer(p.block, p.side, g, v)[t] = w[v];
                    }
                }
            }
        }
        guard.finish();
    }

    void fill_outlet() {
        HRMA_FPE_SCOPE(guard, "solver_multiblock.fill_outlet");
        for (const mb::Patch& p : dom_.topology().patches()) {
            if (p.kind != mb::PatchKind::kPressureOutlet) {
                continue;
            }
            const Block& k = blocks_[p.block];
            const std::size_t n = k.ni * k.nj;
            const mb::SideGeometry& sg = dom_.grid(p.block).sides[mb::side_index(p.side)];
            for (std::size_t t = p.begin; t < p.end; ++t) {
                const std::size_t c = dom_.topology().extent(p.block).cell_at_depth(p.side, 0, t);
                const mb::Prim w = outlet_state(
                    {k.prim[c], k.prim[n + c], k.prim[2 * n + c], k.prim[3 * n + c]},
                    cfg_.ambient.state, sg.nz.at(t), sg.nr.at(t), cfg_.gamma);
                for (std::size_t g = 0; g < mb::kGhostLayers; ++g) {
                    for (std::size_t v = 0; v < 4; ++v) {
                        dom_.ghosts().layer(p.block, p.side, g, v)[t] = w[v];
                    }
                }
            }
        }
        guard.finish();
    }

    // Hücre (i, j) → satır i + 2, sütun j + 2; köşeler okunmaz.
    void pad(std::size_t b) {
        Block& k = blocks_[b];
        const Field w = k.pad_field();
        const auto p = axisym::make_field<const double>(k.prim.data(), k.ni, k.nj);
        const mb::GhostStore& gh = dom_.ghosts();
        for (std::size_t v = 0; v < 4; ++v) {
            for (std::size_t g = 0; g < mb::kGhostLayers; ++g) {
                const auto lo = gh.layer(b, mb::Side::kIMin, g, v);
                const auto hi = gh.layer(b, mb::Side::kIMax, g, v);
                const auto row_lo = w[v].row(1 - g);
                const auto row_hi = w[v].row(k.ni + 2 + g);
                for (std::size_t j = 0; j < k.nj; ++j) {
                    row_lo[j + 2] = lo[j];
                    row_hi[j + 2] = hi[j];
                }
            }
            const auto a0 = gh.layer(b, mb::Side::kJMin, 0, v);
            const auto a1 = gh.layer(b, mb::Side::kJMin, 1, v);
            const auto z0 = gh.layer(b, mb::Side::kJMax, 0, v);
            const auto z1 = gh.layer(b, mb::Side::kJMax, 1, v);
            par::each(k.ni, k.nj, 0.5, [&](std::size_t i) {
                const auto src = p[v].row(i);
                const auto dst = w[v].row(i + 2);
                dst[0] = a1[i];
                dst[1] = a0[i];
                for (std::size_t j = 0; j < k.nj; ++j) {
                    dst[j + 2] = src[j];
                }
                dst[k.nj + 2] = z0[i];
                dst[k.nj + 3] = z1[i];
            });
        }
    }

    // --- JST sensörü -------------------------------------------------------
    double evaluate_nu() {
        HRMA_FPE_SCOPE(guard, "solver_multiblock.sensor");
        double nu_max = 0.0;
        for (Block& k : blocks_) {
            const Field w = k.pad_field();
            const axisym::Grid2<double> nu(k.phi.data(), k.ni, k.nj);
            nu_max = par::maximum(k.ni, 5.0 * static_cast<double>(k.nj), nu_max,
                                  [&](std::size_t from, std::size_t to) {
                double top = 0.0;
                for (std::size_t i = from; i < to; ++i) {
                    const auto p0 = w[3].row(i + 2);
                    const auto pm = w[3].row(i + 1);
                    const auto pp = w[3].row(i + 3);
                    const auto uz = w[1].row(i + 2);
                    const auto ur = w[2].row(i + 2);
                    const auto out = nu.row(i);
                    for (std::size_t j = 0; j < k.nj; ++j) {
                        const std::size_t c = j + 2;
                        const double a = euler::pressure_switch(pm[c], p0[c], pp[c], uz[c]);
                        const double r = euler::pressure_switch(p0[c - 1], p0[c], p0[c + 1], ur[c]);
                        out[j] = a > r ? a : r;
                    }
                    for (std::size_t j = 0; j < k.nj; ++j) {
                        top = out[j] > top ? out[j] : top;
                    }
                }
                return top;
            });
        }
        guard.finish();
        return nu_max;
    }

    void exchange(const std::vector<const double*>& fields, double fill) {
        mb::GhostStore& s = dom_.scalar_ghosts();
        s.fill(fill);
        mb::exchange_interfaces(dom_.topology(), fields.data(), s);
    }

    // φ (blok içi + arayüz). false: hiçbir hücrede ν > θ_alt yok, φ kullanılmaz.
    bool sensor() {
        const auto larger = [](double a, double b) noexcept { return a > b ? a : b; };
        if (!(evaluate_nu() > euler::kShockSensorThresholdLow)) {
            return false;
        }
        exchange(nu_ptr_, 0.0);
        for (std::size_t b = 0; b < blocks_.size(); ++b) {  // 1. geçiş: i
            Block& k = blocks_[b];
            const axisym::Grid2<double> nu(k.phi.data(), k.ni, k.nj);
            const axisym::Grid2<double> t(k.tmp.data(), k.ni, k.nj);
            const auto lo = dom_.scalar_ghosts().layer(b, mb::Side::kIMin, 0, 0);
            const auto hi = dom_.scalar_ghosts().layer(b, mb::Side::kIMax, 0, 0);
            par::each(k.ni, k.nj, 1.0, [&](std::size_t i) {
                const auto c = nu.row(i);
                const auto out = t.row(i);
                const auto m = i > 0 ? nu.row(i - 1) : lo;
                const auto p = i + 1 < k.ni ? nu.row(i + 1) : hi;
                for (std::size_t j = 0; j < k.nj; ++j) {
                    out[j] = larger(c[j], larger(m[j], p[j]));
                }
            });
        }
        exchange(tmp_ptr_, 0.0);
        for (std::size_t b = 0; b < blocks_.size(); ++b) {  // 2. geçiş: j, sonra φ
            Block& k = blocks_[b];
            const axisym::Grid2<double> phi(k.phi.data(), k.ni, k.nj);
            const axisym::Grid2<double> t(k.tmp.data(), k.ni, k.nj);
            const auto lo = dom_.scalar_ghosts().layer(b, mb::Side::kJMin, 0, 0);
            const auto hi = dom_.scalar_ghosts().layer(b, mb::Side::kJMax, 0, 0);
            par::each(k.ni, k.nj, 1.5, [&](std::size_t i) {
                const auto c = t.row(i);
                const auto out = phi.row(i);
                for (std::size_t j = 0; j < k.nj; ++j) {
                    const double m = j > 0 ? c[j - 1] : lo[i];
                    const double p = j + 1 < k.nj ? c[j + 1] : hi[i];
                    out[j] = euler::slope_factor(larger(c[j], larger(m, p)),
                                                 euler::kShockSensorThreshold,
                                                 euler::kShockSensorThresholdLow);
                }
            });
        }
        exchange(nu_ptr_, 1.0);
        for (std::size_t b = 0; b < blocks_.size(); ++b) {
            Block& k = blocks_[b];
            const std::pair<mb::Side, std::vector<double>*> sides[] = {
                {mb::Side::kIMin, &k.phi_imin}, {mb::Side::kIMax, &k.phi_imax},
                {mb::Side::kJMin, &k.phi_jmin}, {mb::Side::kJMax, &k.phi_jmax}};
            for (const auto& [side, out] : sides) {
                const auto src = dom_.scalar_ghosts().layer(b, side, 0, 0);
                for (std::size_t q = 0; q < out->size(); ++q) {
                    (*out)[q] = src[q];
                }
            }
        }
        return true;
    }

    // --- eğim ve akılar ------------------------------------------------------
    void slopes(Block& k, bool shocked) {
        const Field w = k.pad_field();
        const Field si = axisym::make_field(k.slope_i.data(), k.ni + 2, k.nj);
        const Field sj = axisym::make_field(k.slope_j.data(), k.ni, k.nj + 2);
        const axisym::Grid2<const double> phi(k.phi.data(), k.ni, k.nj);
        const auto view = [](const std::vector<double>& v) {
            return span_checked<const double>(v.data(), v.size());
        };
        par::each(k.ni + 2, 4 * k.nj, 1.0, [&](std::size_t q) {  // hücre i = q − 1
            for (std::size_t v = 0; v < 4; ++v) {
                const auto lo = w[v].row(q);
                const auto mid = w[v].row(q + 1);
                const auto hi = w[v].row(q + 2);
                const auto s = si[v].row(q);
                for (std::size_t j = 0; j < k.nj; ++j) {
                    s[j] = euler::minmod(mid[j + 2] - lo[j + 2], hi[j + 2] - mid[j + 2]);
                }
                if (shocked) {
                    const auto f = q == 0           ? view(k.phi_imin)
                                   : q == k.ni + 1 ? view(k.phi_imax)
                                                   : phi.row(q - 1);
                    for (std::size_t j = 0; j < k.nj; ++j) {
                        s[j] *= f[j];
                    }
                }
            }
        });
        par::each(k.ni, 4 * k.nj, 1.0, [&](std::size_t i) {
            for (std::size_t v = 0; v < 4; ++v) {
                const auto c = w[v].row(i + 2);
                const auto s = sj[v].row(i);
                for (std::size_t q = 0; q < k.nj + 2; ++q) {  // hücre j = q − 1
                    s[q] = euler::minmod(c[q + 1] - c[q], c[q + 2] - c[q + 1]);
                }
                if (shocked) {
                    const auto f = phi.row(i);
                    s[0] *= k.phi_jmin[i];
                    for (std::size_t j = 0; j < k.nj; ++j) {
                        s[j + 1] *= f[j];
                    }
                    s[k.nj + 1] *= k.phi_jmax[i];
                }
            }
        });
    }

    template <class Riemann>
    static HRMA_FORCE_INLINE void face_flux(const double (&l)[4], const double (&r)[4], double nz,
                                            double nr, double area, double g,
                                            const Riemann& riemann, double (&f)[4]) noexcept {
        const euler::FaceState a{l[0], l[1] * nz + l[2] * nr, -l[1] * nr + l[2] * nz, l[3]};
        const euler::FaceState b{r[0], r[1] * nz + r[2] * nr, -r[1] * nr + r[2] * nz, r[3]};
        const euler::FaceFlux q = riemann(a, b, g);
        f[0] = q.mass * area;
        f[1] = (q.mom_n * nz - q.mom_t * nr) * area;
        f[2] = (q.mom_n * nr + q.mom_t * nz) * area;
        f[3] = q.energy * area;
    }

    template <class Riemann>
    static void strip_flux(Strip& s, std::size_t n, const span_checked<const double>& nz,
                           const span_checked<const double>& nr,
                           const span_checked<const double>& area, double g,
                           const Riemann& riemann) noexcept {
        for (std::size_t k = 0; k < n; ++k) {
            const double l[4] = {s.left[0][k], s.left[1][k], s.left[2][k], s.left[3][k]};
            const double r[4] = {s.right[0][k], s.right[1][k], s.right[2][k], s.right[3][k]};
            double f[4];
            face_flux(l, r, nz[k], nr[k], area[k], g, riemann, f);
            s.flux[0][k] = f[0];
            s.flux[1][k] = f[1];
            s.flux[2][k] = f[2];
            s.flux[3][k] = f[3];
        }
    }

    static void check_strip(const Strip& s, std::size_t n, const char* where, std::size_t i,
                            std::size_t j0) {
        unsigned bad = 0;
        for (std::size_t k = 0; k < n; ++k) {
            bad |= static_cast<unsigned>(!(s.left[0][k] > 0.0)) |
                   static_cast<unsigned>(!(s.left[3][k] > 0.0)) |
                   static_cast<unsigned>(!(s.right[0][k] > 0.0)) |
                   static_cast<unsigned>(!(s.right[3][k] > 0.0));
        }
        if (bad == 0) {
            return;
        }
        for (std::size_t k = 0; k < n; ++k) {
            for (const auto* side : {&s.left, &s.right}) {
                if (!euler::physical((*side)[0][k], (*side)[3][k])) {
                    euler::throw_nonphysical(where, i, j0 + k, (*side)[0][k], (*side)[3][k]);
                }
            }
        }
    }

    bool core(const Block& k, std::ptrdiff_t i, std::ptrdiff_t j) const noexcept {
        const auto n_i = static_cast<std::ptrdiff_t>(k.ni);
        const auto n_j = static_cast<std::ptrdiff_t>(k.nj);
        const auto u = [](std::ptrdiff_t x) { return static_cast<std::size_t>(x); };
        const double phi = i < 0      ? k.phi_imin[u(j)]
                           : i >= n_i ? k.phi_imax[u(j)]
                           : j < 0    ? k.phi_jmin[u(i)]
                           : j >= n_j ? k.phi_jmax[u(i)]
                                      : k.phi[u(i) * k.nj + u(j)];
        return phi <= 0.0;
    }

    void fluxes(std::size_t b, bool second_order, bool shocked) {
        HRMA_FPE_SCOPE(guard, "solver_multiblock.fluxes");
        Block& k = blocks_[b];
        if (second_order) {
            slopes(k, shocked);
        }
        const char* name = dom_.topology().name(b).c_str();
        direction(k, true, second_order, name);
        direction(k, false, second_order, name);
        if (shocked && cfg_.shock_band_hll) {
            overwrite_band(k);
        }
        wall_fluxes(b, second_order);
        guard.finish();
    }

    // Kenar durumu: yüz f (hücre f−1 | f). is_i: f eksenel yüz satırıdır.
    void direction(Block& k, bool is_i, bool use_slopes, const char* name) {
        const Field w = k.pad_field();
        const Field s = is_i ? axisym::make_field(k.slope_i.data(), k.ni + 2, k.nj)
                             : axisym::make_field(k.slope_j.data(), k.ni, k.nj + 2);
        const Faces& fc = is_i ? k.fi : k.fj;
        const Field flux = is_i ? axisym::make_field(k.flux_i.data(), k.ni + 1, k.nj)
                                : axisym::make_field(k.flux_j.data(), k.ni, k.nj + 1);
        par::each(fc.rows, fc.cols, 20.0, [&](std::size_t row) {
            Strip st;
            for (std::size_t c0 = 0; c0 < fc.cols; c0 += kStrip) {
                const std::size_t n = fc.cols - c0 < kStrip ? fc.cols - c0 : kStrip;
                for (std::size_t v = 0; v < 4; ++v) {
                    const auto wl = is_i ? w[v].row(row + 1).subspan(c0 + 2, n)
                                         : w[v].row(row + 2).subspan(c0 + 1, n);
                    const auto wr = is_i ? w[v].row(row + 2).subspan(c0 + 2, n)
                                         : w[v].row(row + 2).subspan(c0 + 2, n);
                    if (use_slopes) {
                        const auto sl = is_i ? s[v].row(row).subspan(c0, n)
                                             : s[v].row(row).subspan(c0, n);
                        const auto sr = is_i ? s[v].row(row + 1).subspan(c0, n)
                                             : s[v].row(row).subspan(c0 + 1, n);
                        for (std::size_t q = 0; q < n; ++q) {
                            st.left[v][q] = wl[q] + 0.5 * sl[q];
                            st.right[v][q] = wr[q] - 0.5 * sr[q];
                        }
                    } else {
                        for (std::size_t q = 0; q < n; ++q) {
                            st.left[v][q] = wl[q];
                            st.right[v][q] = wr[q];
                        }
                    }
                }
                check_strip(st, n, name, row, c0);
                strip_flux(st, n, fc.grid(fc.nz).row(row).subspan(c0, n),
                           fc.grid(fc.nr).row(row).subspan(c0, n),
                           fc.grid(fc.area).row(row).subspan(c0, n), cfg_.gamma, euler::Hllc{});
                for (std::size_t v = 0; v < 4; ++v) {
                    const auto out = flux[v].row(row).subspan(c0, n);
                    for (std::size_t q = 0; q < n; ++q) {
                        out[q] = st.flux[v][q];
                    }
                }
            }
        });
    }

    // φ = 0 hücresine komşu yüzlerde HLL (φ arayüzde taşındığı için iki blok
    // aynı kararı verir). Duvar yüzleri ardından analitik akıyla ezilir.
    void overwrite_band(Block& k) {
        const Field w = k.pad_field();
        for (const bool is_i : {true, false}) {
            const Faces& fc = is_i ? k.fi : k.fj;
            const Field s = is_i ? axisym::make_field(k.slope_i.data(), k.ni + 2, k.nj)
                                 : axisym::make_field(k.slope_j.data(), k.ni, k.nj + 2);
            const Field flux = is_i ? axisym::make_field(k.flux_i.data(), k.ni + 1, k.nj)
                                    : axisym::make_field(k.flux_j.data(), k.ni, k.nj + 1);
            const std::size_t di = is_i ? 1 : 0;
            const std::size_t dj = is_i ? 0 : 1;
            par::each(fc.rows, fc.cols, 3.0, [&](std::size_t i) {
                for (std::size_t j = 0; j < fc.cols; ++j) {
                    const auto a = static_cast<std::ptrdiff_t>(i);
                    const auto b = static_cast<std::ptrdiff_t>(j);
                    if (!core(k, a, b) && !core(k, a - static_cast<std::ptrdiff_t>(di),
                                                b - static_cast<std::ptrdiff_t>(dj))) {
                        continue;
                    }
                    double l[4];
                    double r[4];
                    double f[4];
                    for (std::size_t v = 0; v < 4; ++v) {
                        l[v] = w[v](i + 2 - di, j + 2 - dj) + 0.5 * s[v](i, j);
                        r[v] = w[v](i + 2, j + 2) - 0.5 * s[v](i + di, j + dj);
                    }
                    const std::size_t q = i * fc.cols + j;
                    face_flux(l, r, fc.nz[q], fc.nr[q], fc.area[q], cfg_.gamma, euler::Hll{}, f);
                    for (std::size_t v = 0; v < 4; ++v) {
                        flux[v](i, j) = f[v];
                    }
                }
            });
        }
    }

    void wall_fluxes(std::size_t b, bool use_slopes) {
        Block& k = blocks_[b];
        const Field w = k.pad_field();
        const Field si = axisym::make_field(k.slope_i.data(), k.ni + 2, k.nj);
        const Field sj = axisym::make_field(k.slope_j.data(), k.ni, k.nj + 2);
        const mb::BlockExtent& e = dom_.topology().extent(b);
        for (const mb::Patch& p : dom_.topology().patches()) {
            if (p.block != b || (p.kind != mb::PatchKind::kSlipWall &&
                                 p.kind != mb::PatchKind::kNoSlipWall)) {
                continue;
            }
            const mb::SideGeometry& sg = dom_.grid(b).sides[mb::side_index(p.side)];
            const bool max_side = p.side == mb::Side::kIMax || p.side == mb::Side::kJMax;
            const bool is_i = mb::is_i_side(p.side);
            const double half = max_side ? 0.5 : -0.5;
            for (std::size_t t = p.begin; t < p.end; ++t) {
                const std::size_t i = is_i ? (max_side ? k.ni - 1 : 0) : t;
                const std::size_t j = is_i ? t : (max_side ? k.nj - 1 : 0);
                mb::Prim edge{};
                for (std::size_t v = 0; v < 4; ++v) {
                    const double s = is_i ? si[v](i + 1, j) : sj[v](i, j + 1);
                    edge[v] = w[v](i + 2, j + 2) + (use_slopes ? half * s : 0.0);
                }
                if (!mb::physical(edge)) {
                    euler::throw_nonphysical("duvar yüzü", i, j, edge[0], edge[3]);
                }
                const mb::Prim f = mb::slip_wall_flux(edge, sg.nz.at(t), sg.nr.at(t),
                                                      sg.area.at(t), max_side, cfg_.gamma);
                double* out = is_i ? k.flux_i.data() : k.flux_j.data();
                for (std::size_t v = 0; v < 4; ++v) {
                    out[mb::face_flux_index(e, p.side, v, t)] = f[v];
                }
            }
        }
    }

    void assemble(Block& k) const {
        const auto fi = axisym::make_field<const double>(k.flux_i.data(), k.ni + 1, k.nj);
        const auto fj = axisym::make_field<const double>(k.flux_j.data(), k.ni, k.nj + 1);
        const auto w = axisym::make_field<const double>(k.prim.data(), k.ni, k.nj);
        const Field out = axisym::make_field(k.rate.data(), k.ni, k.nj);
        const axisym::Grid2<const double> vol(k.volume.data(), k.ni, k.nj);
        const axisym::Grid2<const double> planar(k.planar.data(), k.ni, k.nj);
        par::each(k.ni, 4 * k.nj, 1.0, [&](std::size_t i) {
            for (std::size_t v = 0; v < 4; ++v) {
                const auto lo = fi[v].row(i);
                const auto hi = fi[v].row(i + 1);
                const auto side = fj[v].row(i);
                const auto r = out[v].row(i);
                for (std::size_t j = 0; j < k.nj; ++j) {
                    r[j] = -(hi[j] - lo[j]) - (side[j + 1] - side[j]);
                }
                if (v == 2) {
                    const auto p = w[3].row(i);
                    const auto a = planar.row(i);
                    for (std::size_t j = 0; j < k.nj; ++j) {
                        r[j] += p[j] * euler::kTwoPi * a[j];
                    }
                }
                const auto vv = vol.row(i);
                for (std::size_t j = 0; j < k.nj; ++j) {
                    r[j] /= vv[j];
                }
            }
        });
    }

    // Küresel Δt: min CFL·V/Σ(|u·S| + a|S|). İlkeller 1. aşamadan hazırdır.
    double global_dt(double cfl) {
        HRMA_FPE_SCOPE(guard, "solver_multiblock.global_dt");
        const double g = cfg_.gamma;
        double best = std::numeric_limits<double>::max();
        for (Block& k : blocks_) {
            const auto w = axisym::make_field<const double>(k.prim.data(), k.ni, k.nj);
            const axisym::Grid2<double> dt(k.tmp.data(), k.ni, k.nj);
            const auto szi = k.fi.grid(k.fi.sz), sri = k.fi.grid(k.fi.sr);
            const auto szj = k.fj.grid(k.fj.sz), srj = k.fj.grid(k.fj.sr);
            const auto ai = k.fi.grid(k.fi.area), aj = k.fj.grid(k.fj.area);
            const axisym::Grid2<const double> vol(k.volume.data(), k.ni, k.nj);
            best = par::minimum(k.ni, 6.0 * static_cast<double>(k.nj), best,
                                [&](std::size_t from, std::size_t to) {
                double least = std::numeric_limits<double>::max();
                for (std::size_t i = from; i < to; ++i) {
                    const auto rho = w[0].row(i), uz = w[1].row(i), ur = w[2].row(i), p = w[3].row(i);
                    const auto z0 = szi.row(i), r0 = sri.row(i), a0 = ai.row(i);
                    const auto z1 = szi.row(i + 1), r1 = sri.row(i + 1), a1 = ai.row(i + 1);
                    const auto zj = szj.row(i), rj = srj.row(i), sj = aj.row(i);
                    const auto v = vol.row(i);
                    const auto out = dt.row(i);
                    for (std::size_t j = 0; j < k.nj; ++j) {
                        const double a = euler::sound_speed(rho[j], p[j], g);
                        const auto speed = [&](double sz, double sr, double area) noexcept {
                            return std::fabs(uz[j] * sz + ur[j] * sr) + a * area;
                        };
                        const double sum = speed(z0[j], r0[j], a0[j]) + speed(z1[j], r1[j], a1[j]) +
                                           speed(zj[j], rj[j], sj[j]) +
                                           speed(zj[j + 1], rj[j + 1], sj[j + 1]);
                        out[j] = cfl * v[j] / sum;
                    }
                    for (std::size_t j = 0; j < k.nj; ++j) {
                        least = out[j] < least ? out[j] : least;
                    }
                }
                return least;
            });
        }
        guard.finish();
        return best;
    }

    double step(const MarchSettings& s) {
        const bool second = step_ >= s.first_order_steps;
        const double ramp =
            std::fmin(1.0, static_cast<double>(step_) / static_cast<double>(s.ramp_steps));
        try {
            residual(false, second);
            double dt = global_dt(s.cfl_start + (s.cfl - s.cfl_start) * ramp);
            const bool last = dt >= s.t_end - time_;
            dt = last ? s.t_end - time_ : dt;
            for (Block& k : blocks_) {
                par::items(k.cons.size(), 0.5, [&](std::size_t c) {
                    k.stage[c] = k.cons[c] + dt * k.rate[c];
                });
            }
            residual(true, second);
            for (Block& k : blocks_) {
                par::items(k.cons.size(), 0.5, [&](std::size_t c) {
                    k.cons[c] = 0.5 * k.cons[c] + 0.5 * (k.stage[c] + dt * k.rate[c]);
                });
            }
            time_ = last ? s.t_end : time_ + dt;
            ++step_;
            if (time_ >= s.average_from) {
                accumulate(dt);
            }
            return dt;
        } catch (const euler::NonPhysicalState& e) {
            throw euler::NonPhysicalState(std::string(e.what()) + " [adım " +
                                          std::to_string(step_) + "]");
        }
    }

    void add_fields(double dt) {
        HRMA_FPE_SCOPE(guard, "solver_multiblock.accumulate");
        for (Block& k : blocks_) {
            const std::size_t n = k.ni * k.nj;
            par::items(4 * n, 0.5, [&](std::size_t c) { k.mean[c] += dt * k.prim[c]; });
            par::items(n, 4.0, [&](std::size_t c) {
                const double uz = k.prim[n + c];
                const double ur = k.prim[2 * n + c];
                const double q = k.prim[3 * n + c] / k.prim[c];
                k.mean[4 * n + c] += dt * std::sqrt((uz * uz + ur * ur) / (cfg_.gamma * q));
                k.mean[5 * n + c] += dt * q;
            });
        }
        guard.finish();
    }

    void accumulate(double dt) {
        load_primitives(false);
        add_fields(dt);
        mean_weight_ += dt;
    }

    mb::MultiBlockDomain dom_;
    JetConfig cfg_;
    euler::Reservoir reservoir_;
    std::vector<Block> blocks_;
    std::vector<const double*> prim_ptr_, nu_ptr_, tmp_ptr_;
    std::vector<mb::FaceFluxView> flux_view_;
    std::array<double, 4> max_defect_{};
    double time_ = 0.0;
    long step_ = 0;
    double mean_weight_ = 0.0;
    bool loaded_ = false;
};

}  // namespace hrma::native::solver
