// rx_residual.hpp — çok türlü sıkıştırılabilir akışın uzay ayrıklaştırması
// (2B eksenel simetrik; metrikler verilince düzlemsel ve 1B).
//
//   d(U V)/dt = −Σ_yüz (F̂ + G)·S + [0, 0, (p − τ_θθ) 2π A_düzlem, 0, 0…]
// Yüz durumu: ρ, u_z, u_r, p ve Y_s'de MUSCL + minmod; şok bandında eğim
// çarpanı φ (JST sensörü); duvar yüzü analitik (euler çekirdeğiyle AYNI
// bağıntılar: muscl.hpp ve boundary.hpp işlevleri burada yeniden kullanılır).
// Y yüz değerleri sınırlandıktan sonra toplamına bölünür: ΣY_yüz = 1, Y ≥ 0.
//
// ÇİFT AKI KİPİ (FluxForm::kDoubleFlux): adım başında donan (γ*, e0*) ile
// kurulur. Difüzif akılar korunumludur; enerji artıkları donmuş gösterime
//     R_E* = R_E − Σ_s (e_s − c_v T R_s/R) R_{ρs}   (yalnız difüzif kısım)
// ile çevrilir. Türetme: ρ sabitken p = TΣρ_sR_s'den
//     dp/(γ−1) = d(ρe) − Σ_s (e_s − c_vT R_s/R) dρ_s.
// Bu terim olmasa oluşum entalpisi farkı difüzyonla sahte basınç üretirdi.
//
// BELLEK: bütün diziler kurucuda; kalıntı bellek ayırmaz. Durum nesnededir;
// tek nesne aynı anda iki iş parçacığından çağrılamaz. Nesne kendi içinde
// döngüleri böler (rx_state.hpp Workers → par.hpp; set_threads(n) nesneye özel
// sayı verir, sonuç n'den bağımsızdır).
#pragma once

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <memory>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include "axisym_view.hpp"
#include "boundary.hpp"
#include "fpe.hpp"
#include "muscl.hpp"
#include "rx_bc.hpp"
#include "rx_diffusion.hpp"
#include "rx_flux.hpp"
#include "rx_precond.hpp"
#include "rx_state.hpp"
#include "rx_turb.hpp"
#include "span_checked.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::rx {

constexpr double kTwoPi = 2.0 * 3.14159265358979323846;

enum class FluxForm { kConservative, kDoubleFlux, kAusmUp };  // kAusmUp korunumludur

struct CoreConfig {
    FluxForm flux_form = FluxForm::kDoubleFlux;
    bool second_order = true;
    bool shock_sensor = true;
    bool low_mach_fix = false;
    bool viscous = false;
    TurbulenceNumbers turb;
    bool van_albada = false;   // düzgün sınırlayıcı (kararlı kipte derin yakınsama); yoksa minmod
    bool sharp_contact = false;  // ρ ve Y'de superbee, u ve p'de minmod (temas yüzeyi)
    double u_ref = 0.0;        // m/s; kAusmUp ve ön koşullama için gerekli
    TurbulenceModel turbulence;
};

struct WallStation {
    double tau = 0.0;      // Pa, +z yönünde (akışkanın duvara uyguladığı)
    double q = 0.0;        // W/m², akışkandan duvara iletim
    double T_w = 0.0;
    double p_w = 0.0;
    double v_w = 0.0;      // üfleme hızı, m/s
};

template <class Gas>
class LineImplicit;  // rx_line_implicit.hpp
template <class Gas>
class SaTransport;   // rx_transport_turb.hpp

template <class Gas>
class RxCore {
    friend class LineImplicit<Gas>;
    friend class SaTransport<Gas>;

public:
    RxCore(const axisym::AxisymMeshView& mesh, const Gas* gas, const CoreConfig& cfg,
           InletSpec inlet, OutletSpec outlet, WallSpec wall)
        : gas_(gas), cfg_(cfg), in_(std::move(inlet)), out_(std::move(outlet)),
          wall_(std::move(wall)), ni_(mesh.ni), nj_(mesh.nj),
          ns_(static_cast<std::size_t>(gas->num_species())), nv_(kFlowVars + ns_),
          stride_(mesh.nj + 4) {
        if (ns_ < 1 || ns_ > static_cast<std::size_t>(kMaxSpecies)) fail("tür sayısı aralık dışı");
        if (ni_ < 2 || nj_ < 1) fail("ızgara en az 2×1 hücre olmalı");
        load_geometry(mesh);
        check_boundaries();
        species_R_.assign(ns_, 0.0);
        std::vector<double> unit(ns_, 0.0);
        for (std::size_t s = 0; s < ns_; ++s) {
            unit[s] = 1.0;
            species_R_[s] = gas_->gas_constant(unit.data());
            unit[s] = 0.0;
        }
        const std::size_t padded = (ni_ + 4) * stride_;
        const std::size_t cells = ni_ * nj_;
        w_.assign(padded, CellPrim{});
        y_.assign(padded * ns_, 0.0);
        flux_i_.assign((ni_ + 1) * nj_ * (nv_ + 1), 0.0);
        flux_j_.assign(ni_ * (nj_ + 1) * (nv_ + 1), 0.0);
        phi_.assign(cells, 1.0);
        scratch_.assign(cells, 0.0);
        mu_t_.assign(cells, 0.0);
        const std::size_t nq = kGradFlow + ns_;
        if (cfg_.viscous) {
            q_.assign(cells * nq, 0.0);
            gz_.assign(cells * nq, 0.0);
            gr_.assign(cells * nq, 0.0);
            diff_i_.assign((ni_ + 1) * nj_ * nq, 0.0);
            diff_j_.assign(ni_ * (nj_ + 1) * nq, 0.0);
        }
        wall_out_.assign(ni_, WallStation{});
        wall_mean_.assign(ni_, WallStation{});
        budget_.assign(3 * nv_, 0.0);
        wall_y_.assign(ni_ * ns_, 0.0);
        if (in_.kind == InletKind::kReservoir) {
            // Rezervuar γ ve R'si: verilen bileşimin T0'daki değerleri.
            const CellPrim r = prim_from_pty(*gas_, in_.P0, in_.T0, in_.Y.data(), 0.0, 0.0);
            reservoir_ = euler::Reservoir(r.gamma, gas_->gas_constant(in_.Y.data()), in_.P0,
                                          in_.T0);
        }
    }

    std::size_t ni() const noexcept { return ni_; }
    std::size_t nj() const noexcept { return nj_; }
    std::size_t ns() const noexcept { return ns_; }
    std::size_t nv() const noexcept { return nv_; }
    const CoreConfig& config() const noexcept { return cfg_; }
    double volume(std::size_t c) const noexcept { return volume_[c]; }
    double species_constant(std::size_t s) const noexcept { return species_R_[s]; }
    const Gas& gas() const noexcept { return *gas_; }
    std::vector<double>& mu_t() noexcept { return mu_t_; }
    const std::vector<WallStation>& wall_stations() const noexcept { return wall_mean_; }
    const std::vector<double>& wall_composition() const noexcept { return wall_y_; }
    std::size_t clipped() const noexcept { return clipped_; }

    // 1–16; verilmezse genel ayar (par.hpp).
    void set_threads(int n) {
        if (n < 1) fail("iş parçacığı sayısı 1–16 olmalı");
        workers_ = Workers(n);
    }
    int threads() const noexcept { return workers_.count(); }
    const Workers& workers() const noexcept { return workers_; }

    CellPrim& cell(std::size_t i, std::size_t j) noexcept { return at(i + 2, j + 2); }
    double* cell_y(std::size_t i, std::size_t j) noexcept { return y_at(i + 2, j + 2); }

    // T(e) ters çözümünün ilk tahminini unutur: aynı girdi, nesnenin geçmişinden
    // bağımsız olarak bit bit aynı sonucu verir.
    void forget_temperature() noexcept {
        for (CellPrim& w : w_) w.T = 0.0;
    }

    // Gerçek ısıl bağıntılarla ilkeller; T tahmini önceki durumdur.
    void load(const span_checked<const double>& cons, const char* where) {
        std::size_t hit[Workers::kMax] = {};
        workers_.run(ni_, [&](std::size_t from, std::size_t to, int part) {
            for (std::size_t i = from; i < to; ++i) {
                for (std::size_t j = 0; j < nj_; ++j) {
                    const auto u = cons.subspan((i * nj_ + j) * nv_, nv_);
                    double* y = cell_y(i, j);
                    check_density(u[0], where, i, j);
                    mass_fractions(u.data() + kFlowVars, u[0], ins(), y, hit[part], where, i, j);
                    CellPrim& w = cell(i, j);
                    w = prim_from_cons(*gas_, u.data(), y, w.T > 0.0 ? w.T : 1000.0, where, i, j);
                }
            }
        });
        for (const std::size_t h : hit) clipped_ += h;
    }

    // Donmuş (γ*, e0*) ile ilkeller: hücrenin o anki gamma ve e0 alanları kalır.
    void load_frozen(const span_checked<const double>& cons, const char* where) {
        std::size_t hit[Workers::kMax] = {};
        workers_.run(ni_, [&](std::size_t from, std::size_t to, int part) {
            for (std::size_t i = from; i < to; ++i) {
                for (std::size_t j = 0; j < nj_; ++j) {
                    const auto u = cons.subspan((i * nj_ + j) * nv_, nv_);
                    double* y = cell_y(i, j);
                    check_density(u[0], where, i, j);
                    mass_fractions(u.data() + kFlowVars, u[0], ins(), y, hit[part], where, i, j);
                    CellPrim& w = cell(i, j);
                    w = prim_frozen(*gas_, u.data(), y, w.gamma, w.e0, where, i, j);
                }
            }
        });
        for (const std::size_t h : hit) clipped_ += h;
    }

    // dU/dt; ilkeller yüklü olmalı. blend < 1: sınır bütçesi ve duvar
    // istasyonları önceki değerlendirmeyle ortalanır. İki aşamalı RK'nin net
    // akısı iki aşamanın ortalamasıdır; bölmeli şemada aşamalar tek tek dengede
    // değildir (ÖLÇÜLDÜ: tek aşamadan okunan enerji dengesi 1,3e-5 şaşıyordu).
    // reuse_diffusion: difüzif akılar son çağrıdan alınır (kararlı kipte aşamalar
    // arası dondurma; Σ aynı kaldığı için R = 0'ın çözümü değişmez).
    void residual(const span_checked<double>& rate, double blend = 1.0,
                  bool reuse_diffusion = false) {
        fill_ghosts();
        shocked_ = cfg_.second_order && cfg_.shock_sensor && evaluate_sensor();
        const bool diffuse = cfg_.viscous && !reuse_diffusion;
        if (diffuse) {
            gradients();
        }
        convective_i();
        convective_j();
        if (diffuse) {
            diffusive();
        }
        assemble(rate);
        update_budget(blend);
    }

    // Hücreyi (p, T, u, Y)'den kurar (sözde zamanlı ilerletme; ters çözüm yok).
    void put(std::size_t i, std::size_t j, double p, double T, double uz, double ur,
             const double* y) {
        double* to = cell_y(i, j);
        for (std::size_t s = 0; s < ns_; ++s) to[s] = y[s];
        cell(i, j) = prim_from_pty(*gas_, p, T, to, uz, ur);
        const CellPrim& w = cell(i, j);
        if (!physical(w.rho, w.p) || !std::isfinite(uz) || !std::isfinite(ur)) {
            throw_state("kararlı ilerletme", i, j, w.rho, w.p, T);
        }
    }

    // İlkellerden korunan durum.
    void store(const span_checked<double>& cons) {
        workers_.each(ni_, [&](std::size_t i) {
            for (std::size_t j = 0; j < nj_; ++j) {
                const auto u = cons.subspan((i * nj_ + j) * nv_, nv_);
                const CellPrim& w = cell(i, j);
                const double* y = cell_y(i, j);
                u[0] = w.rho;
                u[1] = w.rho * w.uz;
                u[2] = w.rho * w.ur;
                u[3] = w.rho * (gas_->enthalpy(w.T, y) + 0.5 * (w.uz * w.uz + w.ur * w.ur)) - w.p;
                for (std::size_t s = 0; s < ns_; ++s) u[kFlowVars + s] = w.rho * y[s];
            }
        });
    }

    // Sözde zaman adımı ve U_r² (rx_precond.hpp).
    //   Δτ = CFL / [ ½ Σ_yüz λ S / V + ν_max Σ_yüz S² / V² ]
    // Tek yönde difüzyon: ν·2S²/V² = 2ν/Δ² → Δτ = CFL·Δ²/(2ν).
    void steady_dt(double cfl, bool precondition, double u_pre, const span_checked<double>& dt,
                   const span_checked<double>& ur2) {
        workers_.run(ni_, [&](std::size_t a, std::size_t b, int) {
            steady_dt(cfl, precondition, u_pre, dt, ur2, a, b);
        });
    }
    void steady_dt(double cfl, bool precondition, double u_pre, const span_checked<double>& dt,
                   const span_checked<double>& ur2, std::size_t from, std::size_t to) {
        for (std::size_t i = from; i < to; ++i) {
            for (std::size_t j = 0; j < nj_; ++j) {
                const std::size_t c = i * nj_ + j;
                const CellPrim& w = cell(i, j);
                const double a2 = w.gamma * w.p / w.rho;
                const double v2 = w.uz * w.uz + w.ur * w.ur;
                ur2[c] = reference_speed2(v2, a2, u_pre, precondition);
                double wave = 0.0, area2 = 0.0;
                const auto add = [&](const Face& f) noexcept {
                    wave += 0.5 * f.area *
                            pseudo_speed(w.uz * f.nz + w.ur * f.nr, a2, ur2[c], cfg_.u_ref);
                    area2 += f.area * f.area;
                };
                add(faces_i_[i * nj_ + j]);
                add(faces_i_[(i + 1) * nj_ + j]);
                add(faces_j_[i * (nj_ + 1) + j]);
                add(faces_j_[i * (nj_ + 1) + j + 1]);
                double rate = wave / volume_[c];
                if (cfg_.viscous) rate += max_diffusivity(c, w, cell_y(i, j)) * area2 / (volume_[c] * volume_[c]);
                dt[c] = cfl / rate;
            }
        }
    }

    // Karışım uzunluğu μ_t (rx_turb.hpp); gradyanlar son kalıntıdandır.
    // relax < 1: μ_t'nin yalnız bu kesri uygulanır (büyük sözde adımda gerekli:
    // μ_t ∝ |S| ve S ∝ τ/μ_t olduğundan gecikmeli yineleme sönmeyen salınımdır).
    void update_mixing_length(double relax = 1.0) {
        workers_.run(ni_, [&](std::size_t a, std::size_t b, int) { update_mixing_length(a, b, relax); });
    }
    void update_mixing_length(std::size_t from, std::size_t to, double relax) {
        const std::size_t nq = kGradFlow + ns_;
        for (std::size_t i = from; i < to; ++i) {
            const Face& f = faces_j_[i * (nj_ + 1) + nj_];
            double delta = 0.0;
            if (cfg_.turbulence.outer_layer && cfg_.turbulence.total_pressure) {
                const double p_axis = cell(i, 0).p;
                delta = total_pressure_edge(
                    nj_,
                    [&](std::size_t j) {
                        const CellPrim& w = cell(i, j);
                        return std::sqrt(std::fmax(
                            0.0, 0.5 * w.rho * (w.uz * w.uz + w.ur * w.ur) + w.p - p_axis));
                    },
                    [&](std::size_t j) { return f.rc - rc_[i * nj_ + j]; });
            } else if (cfg_.turbulence.outer_layer) {
                double top = 0.0;
                for (std::size_t j = 0; j < nj_; ++j) top = std::max(top, std::fabs(cell(i, j).uz));
                // Duvardan içeri ilk %99 noktası, hücreler arasında doğrusal: hücre
                // hücre atlayan δ, μ_t'de sıçrama ve sönmeyen salınım yapıyordu.
                double u0 = 0.0, y0 = 0.0;
                const double edge = 0.99 * top;
                for (std::size_t j = nj_; j-- > 0;) {
                    const double u1 = std::fabs(cell(i, j).uz), y1 = f.rc - rc_[i * nj_ + j];
                    delta = u1 >= edge && u1 > u0 ? y0 + (y1 - y0) * (edge - u0) / (u1 - u0) : y1;
                    if (u1 >= edge) break;
                    u0 = u1;
                    y0 = y1;
                }
            }
            for (std::size_t j = 0; j < nj_; ++j) {
                const std::size_t c = i * nj_ + j;
                const CellPrim& w = cell(i, j);
                double mu = 0.0, lam = 0.0;
                double D[kMaxSpecies];
                gas_->transport(w.T, w.p, cell_y(i, j), mu, lam, D);
                double slope = 0.0;
                if (cfg_.turbulence.curvature && j > 0 && j + 1 < nj_) {
                    slope = (gr_[(c + 1) * nq] - gr_[(c - 1) * nq]) / (rc_[c + 1] - rc_[c - 1]);
                }
                const double next = mixing_length_viscosity(w.rho, mu, std::fabs(gr_[c * nq]),
                                                            f.rc - rc_[c], f.rc, delta, mu_t_[c], slope);
                mu_t_[c] = relax < 1.0 ? mu_t_[c] + relax * (next - mu_t_[c]) : next;
            }
        }
    }

    void set_blowing(const std::vector<double>& mdot) {
        if (!wall_.blowing || mdot.size() != ni_) fail("üfleme: nesne üfleyen duvarla kurulmalı, mdot (ni)");
        for (const double m : mdot) {
            if (!std::isfinite(m) || !(m >= 0.0)) fail("üfleme akısı sonlu ve ≥ 0 olmalı");
        }
        wall_.mdot = mdot;
    }

    // Δt = CFL·V / Σ_yüz(|u·S| + a|S| + C ν_max |S|²/V); ilk iki terim euler
    // çekirdeğiyle aynı. ν_max = max(4μ/3ρ, γλ/(ρc_p), D_s) (Blazek böl. 6.1.4
    // biçimi; kaynak doğrulanmadı). C = 2: difüzyon tek başınayken ileri
    // Euler pozitiflik sınırının (C = 1) iki katı güvenlik.
    void local_dt(double cfl, const span_checked<double>& dt) {
        workers_.run(ni_, [&](std::size_t a, std::size_t b, int) { local_dt(cfl, dt, a, b); });
    }
    void local_dt(double cfl, const span_checked<double>& dt, std::size_t from, std::size_t to) {
        for (std::size_t i = from; i < to; ++i) {
            for (std::size_t j = 0; j < nj_; ++j) {
                const std::size_t c = i * nj_ + j;
                const CellPrim& w = cell(i, j);
                const double a = std::sqrt(w.gamma * w.p / w.rho);
                double spectral = 0.0;
                double area2 = 0.0;
                const auto add = [&](const Face& f) noexcept {
                    spectral += std::fabs(w.uz * f.sz + w.ur * f.sr) + a * f.area;
                    area2 += f.area * f.area;
                };
                add(faces_i_[i * nj_ + j]);
                add(faces_i_[(i + 1) * nj_ + j]);
                add(faces_j_[i * (nj_ + 1) + j]);
                add(faces_j_[i * (nj_ + 1) + j + 1]);
                if (cfg_.viscous) {
                    double mu = 0.0, lam = 0.0;
                    double D[kMaxSpecies];
                    const double* y = cell_y(i, j);
                    gas_->transport(w.T, w.p, y, mu, lam, D);
                    const double cp = gas_->cp(w.T, y);
                    const double mt = mu_t_[c];
                    double nu = std::max(4.0 / 3.0 * (mu + mt),
                                         w.gamma * (lam / cp + mt / cfg_.turb.Pr_t)) / w.rho;
                    double dmax = 0.0;
                    for (std::size_t s = 0; s < ns_; ++s) dmax = std::max(dmax, D[s]);
                    nu = std::max(nu, dmax + mt / (cfg_.turb.Sc_t * w.rho));
                    spectral += 2.0 * nu * area2 / volume_[c];
                }
                dt[c] = cfl * volume_[c] / spectral;
            }
        }
    }

    // Sınır akı toplamları: sıra [ρ, ρu_z, ρu_r, ρE, ρY_s…], 3 satır.
    // 0: giriş (alana doğru +), 1: çıkış (dışarı +), 2: duvar (dışarı +).
    const std::vector<double>& budget() const noexcept { return budget_; }

    // Son kalıntının difüzif yüz akıları (test: Σ_s J_s = 0). [G_mz,G_mr,G_E,G_s…]
    const std::vector<double>& diffusive_i() const noexcept { return diff_i_; }
    const std::vector<double>& diffusive_j() const noexcept { return diff_j_; }

private:
    struct Face {
        double sz = 0.0, sr = 0.0, area = 0.0, nz = 0.0, nr = 1.0;
        FaceGeometry geo{0.0, 0.0, 0.0, 0.0, 0.0, 0.0};
        double zc = 0.0, rc = 0.0;
    };

    double max_diffusivity(std::size_t c, const CellPrim& w, const double* y) const {
        double mu = 0.0, lam = 0.0;
        double D[kMaxSpecies];
        gas_->transport(w.T, w.p, y, mu, lam, D);
        const double cp = gas_->cp(w.T, y);
        const double mt = mu_t_[c];
        double nu = std::max(4.0 / 3.0 * (mu + mt), lam / cp + mt / cfg_.turb.Pr_t) / w.rho;
        double dmax = 0.0;
        for (std::size_t s = 0; s < ns_; ++s) dmax = std::max(dmax, D[s]);
        return std::max(nu, dmax + mt / (cfg_.turb.Sc_t * w.rho));
    }

    [[noreturn]] static void fail(const std::string& t) {
        throw std::invalid_argument("HRMA yanmalı akış: " + t);
    }
    int ins() const noexcept { return static_cast<int>(ns_); }
    static void check_density(double rho, const char* where, std::size_t i, std::size_t j) {
        if (!std::isfinite(rho) || !(rho > 0.0)) {
            throw_state(where, i, j, rho, std::nan(""), std::nan(""));
        }
    }
    CellPrim& at(std::size_t row, std::size_t col) noexcept {
        return span_checked<CellPrim>(w_.data(), w_.size())[row * stride_ + col];
    }
    double* y_at(std::size_t row, std::size_t col) noexcept {
        return span_checked<double>(y_.data(), y_.size())
            .subspan((row * stride_ + col) * ns_, ns_).data();
    }
    // Kütle akılı girişte G = 0 olan yüz: enjektör yüzü (duvar).
    bool plate(std::size_t j) const noexcept {
        return in_.kind == InletKind::kMassFlux && !(in_.G[j] > 0.0);
    }
    bool periodic() const noexcept { return in_.kind == InletKind::kPeriodic; }

    void load_geometry(const axisym::AxisymMeshView& m) {
        const auto finite = [](double x) { return std::isfinite(x); };
        volume_.resize(ni_ * nj_);
        planar_.resize(ni_ * nj_);
        for (std::size_t i = 0; i < ni_; ++i) {
            for (std::size_t j = 0; j < nj_; ++j) {
                const double v = m.volume(i, j), a = m.area_planar(i, j);
                if (!finite(v) || !(v > 0.0) || !finite(a) || !(a >= 0.0)) {
                    fail("volume > 0 ve area_planar ≥ 0 olmalı (sonlu)");
                }
                volume_[i * nj_ + j] = v;
                planar_[i * nj_ + j] = a;
                axisymmetric_ = axisymmetric_ || a > 0.0;
            }
        }
        const auto set = [&](Face& f, double sz, double sr, double z, double r) {
            if (!finite(sz) || !finite(sr) || !finite(z) || !finite(r)) fail("yüz metrikleri sonlu olmalı");
            f.sz = sz;
            f.sr = sr;
            f.area = std::sqrt(sz * sz + sr * sr);
            f.nz = f.area > 0.0 ? sz / f.area : 0.0;
            f.nr = f.area > 0.0 ? sr / f.area : 1.0;
            f.zc = z;
            f.rc = r;
            f.geo.sz = sz;
            f.geo.sr = sr;
            f.geo.inv_r = axisymmetric_ && r > 0.0 ? 1.0 / r : 0.0;
        };
        const auto& Z = m.Z;
        const auto& R = m.R;
        faces_i_.resize((ni_ + 1) * nj_);
        faces_j_.resize(ni_ * (nj_ + 1));
        for (std::size_t i = 0; i <= ni_; ++i)
            for (std::size_t j = 0; j < nj_; ++j)
                set(faces_i_[i * nj_ + j], m.face_i(i, 2 * j), m.face_i(i, 2 * j + 1),
                    0.5 * (Z(i, j) + Z(i, j + 1)), 0.5 * (R(i, j) + R(i, j + 1)));
        for (std::size_t i = 0; i < ni_; ++i)
            for (std::size_t j = 0; j <= nj_; ++j)
                set(faces_j_[i * (nj_ + 1) + j], m.face_j(i, 2 * j), m.face_j(i, 2 * j + 1),
                    0.5 * (Z(i, j) + Z(i + 1, j)), 0.5 * (R(i, j) + R(i + 1, j)));
        zc_.resize(ni_ * nj_);
        rc_.resize(ni_ * nj_);
        for (std::size_t i = 0; i < ni_; ++i)
            for (std::size_t j = 0; j < nj_; ++j) {
                zc_[i * nj_ + j] = 0.25 * (Z(i, j) + Z(i + 1, j) + Z(i, j + 1) + Z(i + 1, j + 1));
                rc_[i * nj_ + j] = 0.25 * (R(i, j) + R(i + 1, j) + R(i, j + 1) + R(i + 1, j + 1));
            }
        // Merkez farkları ve en küçük kareler şablonu.
        const auto join = [](Face& f, double dz, double dr) {
            f.geo.dz = dz;
            f.geo.dr = dr;
            const double d2 = dz * dz + dr * dr;
            f.geo.inv_d2 = d2 > 0.0 ? 1.0 / d2 : 0.0;
        };
        const double length = Z(ni_, 0) - Z(0, 0);
        const auto zc = [&](std::size_t i, std::size_t j) { return zc_[i * nj_ + j]; };
        const auto rc = [&](std::size_t i, std::size_t j) { return rc_[i * nj_ + j]; };
        stencil_.resize(ni_ * nj_);
        for (std::size_t i = 0; i < ni_; ++i) {
            for (std::size_t j = 0; j < nj_; ++j) {
                Face& fi = faces_i_[(i + 1) * nj_ + j];
                if (i + 1 < ni_) {
                    join(fi, zc(i + 1, j) - zc(i, j), rc(i + 1, j) - rc(i, j));
                } else {
                    join(fi, zc(0, j) + length - zc(i, j), rc(0, j) - rc(i, j));
                    join(faces_i_[j], fi.geo.dz, fi.geo.dr);
                }
                Face& fj = faces_j_[i * (nj_ + 1) + j + 1];
                if (j + 1 < nj_) {
                    join(fj, zc(i, j + 1) - zc(i, j), rc(i, j + 1) - rc(i, j));
                } else {
                    join(fj, fj.zc - zc(i, j), fj.rc - rc(i, j));  // merkez → duvar yüzü
                }
                const Face& ax = faces_j_[i * (nj_ + 1)];
                const bool per = periodic();
                const double dz[4] = {
                    (i > 0 ? zc(i - 1, j) : zc(ni_ - 1, j) - length) - zc(i, j),
                    (i + 1 < ni_ ? zc(i + 1, j) : zc(0, j) + length) - zc(i, j),
                    j > 0 ? zc(i, j - 1) - zc(i, j) : 2.0 * (ax.zc - zc(i, 0)),
                    fj.geo.dz};
                const double dr[4] = {
                    (i > 0 ? rc(i - 1, j) : rc(ni_ - 1, j)) - rc(i, j),
                    (i + 1 < ni_ ? rc(i + 1, j) : rc(0, j)) - rc(i, j),
                    j > 0 ? rc(i, j - 1) - rc(i, j) : 2.0 * (ax.rc - rc(i, 0)),
                    fj.geo.dr};
                const bool use[4] = {i > 0 || per, i + 1 < ni_ || per, true, true};
                stencil_[i * nj_ + j] = least_squares(dz, dr, use);
            }
        }
    }

    void check_boundaries() const {
        const auto need = [](bool ok, const char* t) { if (!ok) fail(t); };
        const auto all = [](const std::vector<double>& v, bool positive) {
            for (const double x : v) {
                if (!std::isfinite(x) || (positive && !(x > 0.0))) return false;
            }
            return true;
        };
        const auto composition = [&](const std::vector<double>& y, const char* t) {
            for (std::size_t k = 0; k < y.size() / ns_; ++k) {
                double s = 0.0;
                for (std::size_t q = 0; q < ns_; ++q) {
                    need(std::isfinite(y[k * ns_ + q]) && y[k * ns_ + q] >= 0.0, t);
                    s += y[k * ns_ + q];
                }
                need(std::fabs(s - 1.0) <= 1e-12, t);
            }
        };
        need(periodic() == (out_.kind == OutletKind::kPeriodic),
             "periyodik sınır giriş ve çıkışta birlikte seçilmeli");
        switch (in_.kind) {
            case InletKind::kReservoir:
                need(std::isfinite(in_.P0) && in_.P0 > 0.0 && std::isfinite(in_.T0) &&
                         in_.T0 > 0.0 && in_.Y.size() >= ns_, "rezervuar: P0, T0 > 0 ve Y gerekir");
                composition(in_.Y, "giriş bileşimi: Y ≥ 0 ve ΣY = 1 olmalı");
                break;
            case InletKind::kMassFlux:
                need(in_.G.size() == nj_ && in_.T.size() == nj_ && in_.Y.size() == nj_ * ns_ &&
                         all(in_.G, false) && all(in_.T, true),
                     "kütle akılı giriş: G ≥ 0, T > 0 (nj) ve Y (nj, ns) gerekir");
                {
                    double most = 0.0;
                    for (const double g : in_.G) {
                        need(g >= 0.0, "kütle akılı giriş: G negatif olamaz");
                        most = std::max(most, g);
                    }
                    need(most > 0.0, "kütle akılı giriş: en az bir yüzde G > 0 olmalı");
                }
                composition(in_.Y, "giriş bileşimi: Y ≥ 0 ve ΣY = 1 olmalı");
                break;
            case InletKind::kState:
                need(in_.p.size() == nj_ && in_.T.size() == nj_ && in_.uz.size() == nj_ &&
                         in_.Y.size() == nj_ * ns_ && all(in_.p, true) && all(in_.T, true) &&
                         all(in_.uz, false), "durum girişi: p, T > 0, uz (nj) ve Y (nj, ns) gerekir");
                composition(in_.Y, "giriş bileşimi: Y ≥ 0 ve ΣY = 1 olmalı");
                break;
            default: break;
        }
        if (out_.kind == OutletKind::kPressure || out_.kind == OutletKind::kCharacteristic) {
            need(std::isfinite(out_.pb) && out_.pb > 0.0, "çıkış basıncı pozitif olmalı");
            need(std::isfinite(out_.relax) && out_.relax > 0.0 && out_.relax <= 1.0,
                 "çıkış gevşetmesi 0 < relax ≤ 1 olmalı");
        }
        if (out_.kind == OutletKind::kMassFlux) {
            need(out_.G.size() == nj_ && out_.T.size() == nj_ && out_.Y.size() == nj_ * ns_ &&
                     all(out_.G, true) && all(out_.T, true),
                 "kütle akılı karşı giriş: G > 0, T > 0 (nj) ve Y (nj, ns) gerekir");
            composition(out_.Y, "karşı giriş bileşimi: Y ≥ 0 ve ΣY = 1 olmalı");
        }
        if (wall_.open) {
            need(nj_ >= 3 && !wall_.noslip && !wall_.isothermal && !wall_.blowing &&
                     std::isfinite(wall_.pb) && wall_.pb > 0.0 && wall_.relax > 0.0 &&
                     wall_.relax <= 1.0,
                 "açık yan sınır: nj ≥ 3, pb > 0; duvar seçenekleriyle birlikte kullanılamaz");
        }
        if (cfg_.flux_form == FluxForm::kAusmUp) {
            need(std::isfinite(cfg_.u_ref) && cfg_.u_ref > 0.0, "ausm_up için u_ref > 0 gerekir");
        }
        need(!cfg_.turbulence.mixing_length || (cfg_.viscous && wall_.noslip && axisymmetric_),
             "karışım uzunluğu: viskoz, kaymaz duvarlı, eksenel simetrik koşu gerekir");
        need(!cfg_.turbulence.spalart_allmaras ||
                 (cfg_.viscous && wall_.noslip && !periodic() && cfg_.turbulence.inlet_ratio >= 0.0 &&
                  std::isfinite(cfg_.turbulence.inlet_ratio)),
             "Spalart–Allmaras: viskoz, kaymaz duvarlı, periyodik olmayan koşu ve ν̃/ν ≥ 0 gerekir");
        if (wall_.isothermal || wall_.blowing) {
            need(wall_.T.size() == ni_ && all(wall_.T, true), "duvar sıcaklığı (ni) > 0 olmalı");
        }
        if (wall_.blowing) {
            need(wall_.noslip && cfg_.viscous, "üfleyen duvar viskoz ve kaymaz olmalı");
            need(wall_.mdot.size() == ni_ && all(wall_.mdot, false) &&
                     wall_.Y.size() == ni_ * ns_, "üfleme: mdot (ni) ve Y (ni, ns) gerekir");
            for (const double m : wall_.mdot) need(m >= 0.0, "üfleme akısı negatif olamaz");
            composition(wall_.Y, "üflenen bileşim: Y ≥ 0 ve ΣY = 1 olmalı");
        }
        const TurbulenceNumbers& t = cfg_.turb;
        need(std::isfinite(t.Pr_t) && t.Pr_t > 0.0 && std::isfinite(t.Sc_t) && t.Sc_t > 0.0,
             "Pr_t ve Sc_t pozitif olmalı");
    }

    void copy_cell(std::size_t r1, std::size_t c1, std::size_t r0, std::size_t c0) noexcept {
        at(r1, c1) = at(r0, c0);
        copy_y(y_at(r1, c1), y_at(r0, c0));
    }
    void copy_y(double* to, const double* from) const noexcept {
        for (std::size_t s = 0; s < ns_; ++s) to[s] = from[s];
    }
    void mirror_i(std::size_t r1, std::size_t r0, std::size_t c, double nz, double nr) noexcept {
        const CellPrim& w = at(r0, c);
        at(r1, c) = with_flow(w, euler::mirror_wall_slip(to_euler(w), nz, nr));
        copy_y(y_at(r1, c), y_at(r0, c));
    }

    void update_budget(double blend) {
        const std::size_t nq = kGradFlow + ns_;
        const span_checked<double> all(budget_.data(), budget_.size());
        double now[kFlowVars + kMaxSpecies];
        for (std::size_t side = 0; side < 3; ++side) {
            for (std::size_t v = 0; v < nv_; ++v) now[v] = 0.0;
            const std::size_t n = side == 2 ? ni_ : nj_;
            const auto& conv = side == 2 ? flux_j_ : flux_i_;
            const auto& diff = side == 2 ? diff_j_ : diff_i_;
            for (std::size_t k = 0; k < n; ++k) {
                const std::size_t f = side == 2 ? k * (nj_ + 1) + nj_ : (side == 0 ? k : ni_ * nj_ + k);
                const auto c = span_checked<const double>(conv.data(), conv.size())
                                   .subspan(f * (nv_ + 1), nv_ + 1);
                // Enerji, alanın içindeki hücrenin gördüğü akıdır (3 sol, 4 sağ).
                for (std::size_t v = 0; v < 3; ++v) now[v] += c[v];
                now[3] += side == 0 ? c[4] : c[3];
                for (std::size_t s = 0; s < ns_; ++s) now[kFlowVars + s] += c[5 + s];
                if (cfg_.viscous) {
                    const auto d = span_checked<const double>(diff.data(), diff.size()).subspan(f * nq, nq);
                    for (std::size_t v = 0; v < nq; ++v) now[1 + v] += d[v];
                }
            }
            const auto out = all.subspan(side * nv_, nv_);
            for (std::size_t v = 0; v < nv_; ++v) {
                out[v] = blend >= 1.0 ? now[v] : (1.0 - blend) * out[v] + blend * now[v];
            }
        }
        for (std::size_t i = 0; i < ni_; ++i) {
            const WallStation& a = wall_out_[i];
            WallStation& m = wall_mean_[i];
            if (blend >= 1.0) {
                m = a;
                continue;
            }
            m.tau = (1.0 - blend) * m.tau + blend * a.tau;
            m.q = (1.0 - blend) * m.q + blend * a.q;
            m.p_w = (1.0 - blend) * m.p_w + blend * a.p_w;
            m.v_w = (1.0 - blend) * m.v_w + blend * a.v_w;
            m.T_w = a.T_w;
        }
    }

    void fill_ghosts() {
        const std::size_t last = ni_ + 1;
        for (std::size_t j = 0; j < nj_; ++j) {
            const std::size_t c = j + 2;
            const Face& f0 = faces_i_[j];
            const Face& f1 = faces_i_[ni_ * nj_ + j];
            switch (in_.kind) {
                case InletKind::kPeriodic:
                    copy_cell(0, c, last - 1, c);
                    copy_cell(1, c, last, c);
                    break;
                case InletKind::kExtrapolate:
                    copy_cell(0, c, 2, c);
                    copy_cell(1, c, 2, c);
                    break;
                case InletKind::kWall:
                    mirror_i(1, 2, c, f0.nz, f0.nr);
                    mirror_i(0, 3, c, f0.nz, f0.nr);
                    break;
                case InletKind::kReservoir: {
                    const euler::PrimState s =
                        euler::inlet_state(to_euler(at(2, c)), reservoir_, j);
                    const double T = s.p / (s.rho * reservoir_.R);
                    set_ghost_inlet(c, prim_from_pty(*gas_, s.p, T, in_.Y.data(), s.uz, s.ur),
                                    in_.Y.data(), s.rho);
                    break;
                }
                case InletKind::kMassFlux: {
                    if (!(in_.G[j] > 0.0)) {  // enjektör yüzü: kayma, adyabatik
                        mirror_i(1, 2, c, f0.nz, f0.nr);
                        mirror_i(0, 3, c, f0.nz, f0.nr);
                        break;
                    }
                    const double* y = in_.Y.data() + j * ns_;
                    CellPrim g = prim_from_pty(*gas_, at(2, c).p, in_.T[j], y, 0.0, 0.0);
                    const double un = in_.G[j] / g.rho;
                    g.uz = un * f0.nz;
                    g.ur = un * f0.nr;
                    set_ghost_inlet(c, g, y, g.rho);
                    break;
                }
                case InletKind::kState: {
                    const double* y = in_.Y.data() + j * ns_;
                    const CellPrim g = prim_from_pty(*gas_, in_.p[j], in_.T[j], y, in_.uz[j], 0.0);
                    set_ghost_inlet(c, g, y, g.rho);
                    break;
                }
            }
            switch (out_.kind) {
                case OutletKind::kPeriodic:
                    copy_cell(last + 1, c, 2, c);
                    copy_cell(last + 2, c, 3, c);
                    break;
                case OutletKind::kWall:
                    mirror_i(last + 1, last, c, f1.nz, f1.nr);
                    mirror_i(last + 2, last - 1, c, f1.nz, f1.nr);
                    break;
                case OutletKind::kMassFlux: {
                    const double* y = out_.Y.data() + j * ns_;
                    CellPrim g = prim_from_pty(*gas_, at(last, c).p, out_.T[j], y, 0.0, 0.0);
                    g.uz = -out_.G[j] / g.rho * f1.nz;
                    g.ur = -out_.G[j] / g.rho * f1.nr;
                    for (std::size_t k = 1; k <= 2; ++k) {
                        at(last + k, c) = g;
                        copy_y(y_at(last + k, c), y);
                    }
                    break;
                }
                default: {
                    const CellPrim g = outlet_ghost(at(last, c), out_, f1.nz, f1.nr, ni_ - 1, j);
                    for (std::size_t k = 1; k <= 2; ++k) {
                        at(last + k, c) = g;
                        copy_y(y_at(last + k, c), y_at(last, c));
                    }
                }
            }
        }
        for (std::size_t i = 0; i < ni_; ++i) {
            const std::size_t r = i + 2;
            const Face& f = faces_j_[i * (nj_ + 1) + nj_];
            const std::size_t inner = nj_ > 1 ? 1 : 0;  // nj = 1: tek hücre aynalanır
            const auto axis = [&](std::size_t col, std::size_t from) {
                const CellPrim& w = at(r, from);
                at(r, col) = with_flow(w, euler::mirror_axis(to_euler(w)));
                copy_y(y_at(r, col), y_at(r, from));
            };
            axis(1, 2);
            axis(0, 2 + inner);
            const auto wall = [&](std::size_t col, std::size_t from) {
                const CellPrim& w = at(r, from);
                const euler::PrimState s = to_euler(w);
                at(r, col) = with_flow(w, wall_.noslip ? euler::mirror_wall_noslip(s)
                                                       : euler::mirror_wall_slip(s, f.nz, f.nr));
                copy_y(y_at(r, col), y_at(r, from));
            };
            if (wall_.open) {
                const double step = at(r, nj_ + 1).ur - at(r, nj_).ur;
                for (std::size_t k = 1; k <= 2; ++k) {
                    copy_cell(r, nj_ + 1 + k, r, nj_ + 1);
                    at(r, nj_ + 1 + k).ur += static_cast<double>(k) * step;
                }
                continue;
            }
            wall(nj_ + 2, nj_ + 1);
            wall(nj_ + 3, nj_ + 1 - inner);
        }
    }

    void set_ghost_inlet(std::size_t c, CellPrim g, const double* y, double rho) noexcept {
        g.rho = rho;
        for (std::size_t r = 0; r < 2; ++r) {
            at(r, c) = g;
            copy_y(y_at(r, c), y);
        }
    }

    // JST sensörü → eğim çarpanı φ (muscl.hpp işlevleri; euler çekirdeğiyle aynı).
    bool evaluate_sensor() {
        const axisym::Grid2<double> nu(phi_.data(), ni_, nj_);
        const axisym::Grid2<double> tmp(scratch_.data(), ni_, nj_);
        double top[Workers::kMax] = {};
        workers_.run(ni_, [&](std::size_t from, std::size_t to, int part) {
            double nu_max = 0.0;
            for (std::size_t i = from; i < to; ++i) {
                for (std::size_t j = 0; j < nj_; ++j) {
                    const std::size_t r = i + 2, c = j + 2;
                    const CellPrim& w = at(r, c);
                    const double a = euler::pressure_switch(at(r - 1, c).p, w.p, at(r + 1, c).p, w.uz);
                    const double b = euler::pressure_switch(at(r, c - 1).p, w.p, at(r, c + 1).p, w.ur);
                    nu(i, j) = a > b ? a : b;
                    nu_max = nu(i, j) > nu_max ? nu(i, j) : nu_max;
                }
            }
            top[part] = nu_max;
        });
        double nu_max = 0.0;
        for (const double x : top) nu_max = x > nu_max ? x : nu_max;
        if (!(nu_max > euler::kShockSensorThresholdLow)) return false;
        euler::max3x3(nu, tmp);
        for (double& v : phi_) {
            v = euler::slope_factor(v, euler::kShockSensorThreshold,
                                    euler::kShockSensorThresholdLow);
        }
        return true;
    }

    // Dolgulu (r, c) hücresinin φ'si. Aynalanan hayalet kendi hücresinin φ'sini
    // taşır (yoksa yansıtan yüzde iki yan simetrik kurulmaz ve kütle sızar —
    // ÖLÇÜLDÜ: kapalı kutuda göreli 4,6e-5); periyodikte sarılır; açık sınırda 1
    // (euler çekirdeğiyle aynı).
    double phi_at(std::size_t r, std::size_t c) const noexcept {
        if (!shocked_) return 1.0;
        if (c == 1) c = 2;
        if (c == nj_ + 2) c = nj_ + 1;
        if (r == 1) {
            if (in_.kind == InletKind::kWall || plate(c - 2)) r = 2;
            else if (periodic()) r = ni_ + 1;
            else return 1.0;
        } else if (r == ni_ + 2) {
            if (out_.kind == OutletKind::kWall) r = ni_ + 1;
            else if (periodic()) r = 2;
            else return 1.0;
        }
        return phi_[(r - 2) * nj_ + (c - 2)];
    }

    // Hücre k'nin yüz değeri: w + sign·½·φ·minmod. m, p: iki komşu.
    struct Rebuilt {
        double rho, uz, ur, p;
    };
    Rebuilt rebuild(std::size_t k, std::size_t step, double sign, double phi,
                    double* y) const noexcept {
        const span_checked<const CellPrim> w(w_.data(), w_.size());
        const span_checked<const double> yy(y_.data(), y_.size());
        const CellPrim& m = w[k - step];
        const CellPrim& c = w[k];
        const CellPrim& p = w[k + step];
        if (!cfg_.second_order) {
            for (std::size_t s = 0; s < ns_; ++s) y[s] = yy[k * ns_ + s];
            return {c.rho, c.uz, c.ur, c.p};
        }
        const auto face = [&](double a, double b, double d) noexcept {
            const double slope = euler::minmod(b - a, d - b) * phi;
            return sign > 0.0 ? b + 0.5 * slope : b - 0.5 * slope;
        };
        if (cfg_.van_albada) return rebuild_smooth(k, step, sign, phi, y);
        // TEMAS YÜZEYİ: minmod, doğrusal dejenere dalgayı t^(1/3) hızıyla yayar
        // (ölçüm: G9 K1). Superbee (P. L. Roe, 1985; P. K. Sweby, SIAM J. Numer.
        // Anal. 21 (1984) 995'in 2. mertebe TVD bölgesinin üst sınırı) yaymaz.
        // Yalnız ρ ve Y'de: u ve p temas boyunca düzgündür, şok ve seyrelme
        // onlardan kurulur. Eğim, hücre değerinin iki komşuyla sınırlı kaldığı
        // TVD bölgesindedir; Y ≥ 0 korunur.
        const auto sharp = [&](double a, double b, double d) noexcept {
            const double u = b - a, v = d - b;
            double slope = 0.0;
            if (u * v > 0.0) {
                const double p = std::fabs(u), q = std::fabs(v);
                slope = std::copysign(std::max(std::min(2.0 * p, q), std::min(p, 2.0 * q)), u) * phi;
            }
            return sign > 0.0 ? b + 0.5 * slope : b - 0.5 * slope;
        };
        if (cfg_.sharp_contact) {
            double total = 0.0;
            for (std::size_t s = 0; s < ns_; ++s) {
                y[s] = std::max(0.0, sharp(yy[(k - step) * ns_ + s], yy[k * ns_ + s], yy[(k + step) * ns_ + s]));
                total += y[s];
            }
            for (std::size_t s = 0; s < ns_; ++s) y[s] /= total;
            return {sharp(m.rho, c.rho, p.rho), face(m.uz, c.uz, p.uz), face(m.ur, c.ur, p.ur),
                    face(m.p, c.p, p.p)};
        }
        double sum = 0.0;
        for (std::size_t s = 0; s < ns_; ++s) {
            y[s] = face(yy[(k - step) * ns_ + s], yy[k * ns_ + s], yy[(k + step) * ns_ + s]);
            y[s] = y[s] > 0.0 ? y[s] : 0.0;  // minmod zaten ≥ 0; yuvarlama
            sum += y[s];
        }
        for (std::size_t s = 0; s < ns_; ++s) y[s] /= sum;
        return {face(m.rho, c.rho, p.rho), face(m.uz, c.uz, p.uz), face(m.ur, c.ur, p.ur),
                face(m.p, c.p, p.p)};
    }

    // van Albada, van Leer & Roberts, A&A 108 (1982) 76–84 (kaynak doğrulanmadı):
    //   s = [a(b² + ε) + b(a² + ε)]/(a² + b² + 2ε), a·b > 0 değilse ε terimi
    //   düzgün geçirir. minmod türevsizdir ve kararlı çözümde sönmeyen küçük
    //   salınım bırakır (ÖLÇÜLDÜ: kalıntı 2,5e-3'te takılıyor). ε, değişkenin
    //   ölçeğinin küçük bir kesridir: ρ ve p göreli, u için U_ref, Y için mutlak.
    Rebuilt rebuild_smooth(std::size_t k, std::size_t step, double sign, double phi,
                           double* y) const noexcept {
        const span_checked<const CellPrim> w(w_.data(), w_.size());
        const span_checked<const double> yy(y_.data(), y_.size());
        const CellPrim& m = w[k - step];
        const CellPrim& c = w[k];
        const CellPrim& p = w[k + step];
        const auto face = [&](double u, double v, double x, double scale) noexcept {
            const double a = v - u, b = x - v, e = scale * scale;
            const double slope =
                a * b > -e ? (a * (b * b + e) + b * (a * a + e)) / (a * a + b * b + 2.0 * e) : 0.0;
            return v + 0.5 * sign * phi * slope;
        };
        const double du = 1e-2 * std::max(cfg_.u_ref, 1e-30);
        double sum = 0.0;
        for (std::size_t s = 0; s < ns_; ++s) {
            // POZİTİFLİK: ε terimi, a·b ≤ 0 iken de eğim verir. Türü hiç taşımayan
            // hücrede (Y = 0) bu, yüzde Y > 0 ve hücreden dışarı tür akısı demektir;
            // sonraki aşamada Y < 0 olur (ÖLÇÜLDÜ: CH₄/O₂ alevinin ilk adımında
            // −2,6e-12 … −1,6e-10; minmod'da 0). Yarım eğim hücre değeriyle
            // sınırlanınca iki yüzün Y'si de ≥ 0 ve ortalaması hücre değeridir.
            const double here = yy[k * ns_ + s];
            const double half = face(yy[(k - step) * ns_ + s], here, yy[(k + step) * ns_ + s], 1e-6) - here;
            y[s] = std::max(0.0, here + std::clamp(half, -here, here));
            sum += y[s];
        }
        for (std::size_t s = 0; s < ns_; ++s) y[s] /= sum;
        return {face(m.rho, c.rho, p.rho, 1e-3 * c.rho), face(m.uz, c.uz, p.uz, du),
                face(m.ur, c.ur, p.ur, du), face(m.p, c.p, p.p, 1e-2 * c.rho * cfg_.u_ref * cfg_.u_ref + 1e-9 * c.p)};
    }

    double face_energy(const Rebuilt& q, const double* y) const {
        const double R = gas_->gas_constant(y);
        const double T = q.p / (q.rho * R);
        return gas_->enthalpy(T, y) - R * T;
    }

    // Dolgulu k (sol) ve k + step (sağ) hücreleri arasındaki yüz.
    void convective_face(std::size_t k, std::size_t step, double phi_l, double phi_r,
                         const Face& f, bool fix, std::size_t i, std::size_t j,
                         const span_checked<double>& out) {
        double yl[kMaxSpecies];
        double yr[kMaxSpecies];
        const Rebuilt l = rebuild(k, step, 1.0, phi_l, yl);
        const Rebuilt r = rebuild(k + step, step, -1.0, phi_r, yr);
        if (!(l.rho > 0.0 && l.p > 0.0 && r.rho > 0.0 && r.p > 0.0)) {
            throw_state("yüz durumu", i, j, l.rho > 0.0 ? r.rho : l.rho, l.p > 0.0 ? r.p : l.p,
                        std::nan(""));
        }
        const span_checked<const CellPrim> w(w_.data(), w_.size());
        const CellPrim& cl = w[k];
        const CellPrim& cr = w[k + step];
        FaceSide a{l.rho, l.uz * f.nz + l.ur * f.nr, -l.uz * f.nr + l.ur * f.nz, l.p, cl.gamma};
        FaceSide b{r.rho, r.uz * f.nz + r.ur * f.nr, -r.uz * f.nr + r.ur * f.nz, r.p, cr.gamma};
        if (fix) low_mach_fix(a, b);
        RxFaceFlux q;
        if (cfg_.flux_form == FluxForm::kDoubleFlux) {
            q = double_flux(a, b, cl.gamma, cl.e0, cr.gamma, cr.e0);
        } else if (cfg_.flux_form == FluxForm::kConservative) {
            q = conservative_flux(a, b, [&](bool left) {
                return left ? face_energy(l, yl) : face_energy(r, yr);
            });
        } else {
            q = ausm_up_flux(a, b, cfg_.u_ref, [&](bool left) {
                const Rebuilt& side = left ? l : r;
                return face_energy(side, left ? yl : yr) + side.p / side.rho +
                       0.5 * (side.uz * side.uz + side.ur * side.ur);
            });
        }
        out[0] = q.mass * f.area;
        out[1] = (q.mom_n * f.nz - q.mom_t * f.nr) * f.area;
        out[2] = (q.mom_n * f.nr + q.mom_t * f.nz) * f.area;
        out[3] = q.energy_l * f.area;
        out[4] = q.energy_r * f.area;
        const double* up = q.mass >= 0.0 ? yl : yr;
        for (std::size_t s = 0; s < ns_; ++s) out[5 + s] = out[0] * up[s];
    }

    // Verilen (p, T, Y) durumunun m·S kütle akısıyla (kg/s, +yüz yönü) taşıdığı
    // akı; çift akı kipinde enerji, komşu hücrenin donmuş değerleriyle.
    void injected_energy(const CellPrim& s, const double* y, double mass, const CellPrim& inner,
                         const span_checked<double>& out) const {
        const double kin = 0.5 * (s.uz * s.uz + s.ur * s.ur);
        const double h = cfg_.flux_form == FluxForm::kDoubleFlux
                             ? inner.gamma / (inner.gamma - 1.0) * s.p / s.rho + inner.e0
                             : gas_->enthalpy(s.T, y);
        out[3] = out[4] = mass * (h + kin);
        for (std::size_t q = 0; q < ns_; ++q) out[5 + q] = mass * y[q];
    }

    void convective_i() {
        workers_.run(ni_ + 1, [&](std::size_t a, std::size_t b, int) { convective_i(a, b); });
    }
    void convective_i(std::size_t from, std::size_t to) {
        const span_checked<double> flux(flux_i_.data(), flux_i_.size());
        for (std::size_t f = from; f < to; ++f) {
            const bool edge = f == 0 || f == ni_;
            for (std::size_t j = 0; j < nj_; ++j) {
                const Face& face = faces_i_[f * nj_ + j];
                const auto out = flux.subspan((f * nj_ + j) * (nv_ + 1), nv_ + 1);
                const std::size_t k = (f + 1) * stride_ + j + 2;
                if (f == 0 && plate(j)) {
                    plate_flux(j, face, out);
                    continue;
                }
                if (f == 0 && in_.kind == InletKind::kMassFlux) {
                    const CellPrim& g = at(1, j + 2);
                    const double mass = in_.G[j] * face.area;
                    out[0] = mass;
                    out[1] = mass * g.uz + g.p * face.sz;
                    out[2] = mass * g.ur + g.p * face.sr;
                    injected_energy(g, y_at(1, j + 2), mass, at(2, j + 2), out);
                    continue;
                }
                if (f == ni_ && out_.kind == OutletKind::kMassFlux) {
                    const CellPrim& g = at(ni_ + 2, j + 2);
                    const double mass = -out_.G[j] * face.area;
                    out[0] = mass;
                    out[1] = mass * g.uz + g.p * face.sz;
                    out[2] = mass * g.ur + g.p * face.sr;
                    injected_energy(g, y_at(ni_ + 2, j + 2), mass, at(ni_ + 1, j + 2), out);
                    continue;
                }
                convective_face(k, stride_, phi_at(f + 1, j + 2), phi_at(f + 2, j + 2), face,
                                cfg_.low_mach_fix && (!edge || periodic()), f, j, out);
            }
        }
    }

    void convective_j() {
        workers_.run(ni_, [&](std::size_t a, std::size_t b, int) { convective_j(a, b); });
    }
    void convective_j(std::size_t from, std::size_t to) {
        const span_checked<double> flux(flux_j_.data(), flux_j_.size());
        for (std::size_t i = from; i < to; ++i) {
            for (std::size_t f = 0; f < nj_; ++f) {
                const Face& face = faces_j_[i * (nj_ + 1) + f];
                const auto out = flux.subspan((i * (nj_ + 1) + f) * (nv_ + 1), nv_ + 1);
                convective_face((i + 2) * stride_ + f + 1, 1, phi_at(i + 2, f + 1),
                                phi_at(i + 2, f + 2), face, cfg_.low_mach_fix && f > 0, i, f, out);
            }
            wall_flux(i, flux.subspan((i * (nj_ + 1) + nj_) * (nv_ + 1), nv_ + 1));
        }
    }

    // Enjektör yüzü (i = 0, G = 0): geçirimsiz [0, p* S, 0], dış normal −n.
    void plate_flux(std::size_t j, const Face& f, const span_checked<double>& out) {
        double y[kMaxSpecies];
        const Rebuilt l = rebuild(2 * stride_ + j + 2, stride_, -1.0, phi_at(2, j + 2), y);
        if (!physical(l.rho, l.p)) throw_state("enjektör yüzü", 0, j, l.rho, l.p, std::nan(""));
        const CellPrim& c = at(2, j + 2);
        const double un = -(l.uz * f.nz + l.ur * f.nr);
        const double p = wall_pressure(l, un, c.gamma);
        for (std::size_t v = 0; v < nv_ + 1; ++v) out[v] = 0.0;
        out[1] = p * f.sz;
        out[2] = p * f.sr;
    }

    // Duvara doğru normal hızı un olan akışkanın duvar basıncı p*.
    double wall_pressure(const Rebuilt& l, double un, double gamma) const {
        if (cfg_.flux_form == FluxForm::kAusmUp) {
            const FaceSide in{l.rho, un, 0.0, l.p, gamma};
            const FaceSide mirror{l.rho, -un, 0.0, l.p, gamma};
            return ausm_up_face(in, mirror, cfg_.u_ref).p;
        }
        return euler::wall_star_pressure(l.p, un / std::sqrt(gamma * l.p / l.rho), gamma);
    }

    // Duvar yüzü: geçirimsiz [0, p* S, 0] ya da üfleme [−ṁ″A, …].
    void wall_flux(std::size_t i, const span_checked<double>& out) {
        const Face& f = faces_j_[i * (nj_ + 1) + nj_];
        double y[kMaxSpecies];
        const std::size_t k = (i + 2) * stride_ + nj_ + 1;
        const Rebuilt l = rebuild(k, 1, 1.0, phi_at(i + 2, nj_ + 1), y);
        if (!physical(l.rho, l.p)) throw_state("duvar yüzü", i, nj_, l.rho, l.p, std::nan(""));
        const CellPrim& c = at(i + 2, nj_ + 1);
        const double un = l.uz * f.nz + l.ur * f.nr;
        WallStation& st = wall_out_[i];
        st.v_w = 0.0;
        if (wall_.open) {  // serbest çıkış: p = p_b, geri kalanı içeriden
            const double mass = l.rho * un * f.area;
            const double h = cfg_.flux_form == FluxForm::kDoubleFlux
                                 ? c.gamma / (c.gamma - 1.0) * l.p / l.rho + c.e0
                                 : face_energy(l, y) + l.p / l.rho;
            const double pf = l.p + wall_.relax * (wall_.pb - l.p);
            st.p_w = pf;
            out[0] = mass;
            out[1] = mass * l.uz + pf * f.sz;
            out[2] = mass * l.ur + pf * f.sr;
            out[3] = out[4] = mass * (h + 0.5 * (l.uz * l.uz + l.ur * l.ur));
            for (std::size_t s = 0; s < ns_; ++s) out[5 + s] = mass * y[s];
            return;
        }
        CellPrim g;
        const bool blow = wall_.blowing && wall_.mdot[i] > 0.0;
        if (blow) {
            g = prim_from_pty(*gas_, l.p, wall_.T[i], wall_.Y.data() + i * ns_, 0.0, 0.0);
            st.v_w = wall_.mdot[i] / g.rho;  // yoğunluk: üflenen bileşimde, T_w'da
        }
        // Duvara göre normal hız: üfleyen yüzey −v_w ile çekilen bir piston gibidir.
        // AUSM⁺-up'ta aynı piston, akının kendi basınç bağıntısıyla (aynalanmış
        // durum): akustik empedans ρa ön koşullu Δτ'yu kararsız yapardı.
        const double p_star = wall_pressure(l, un + st.v_w, c.gamma);
        st.p_w = p_star;
        for (std::size_t v = 0; v < nv_ + 1; ++v) out[v] = 0.0;
        out[1] = p_star * f.sz;
        out[2] = p_star * f.sr;
        if (blow) {
            const double mass = -wall_.mdot[i] * f.area;
            g.uz = -st.v_w * f.nz;
            g.ur = -st.v_w * f.nr;
            out[0] = mass;
            out[1] += mass * g.uz;
            out[2] += mass * g.ur;
            injected_energy(g, wall_.Y.data() + i * ns_, mass, c, out);
        }
    }

    // Duvar yüzündeki difüzyon değişkenleri q_w = [u_z, u_r, T, Y…].
    void wall_values(std::size_t i, double* q) {
        const std::size_t c = i * nj_ + nj_ - 1;
        const std::size_t nq = kGradFlow + ns_;
        const span_checked<const double> qc(q_.data() + c * nq, nq);
        const Face& f = faces_j_[i * (nj_ + 1) + nj_];
        for (std::size_t v = 0; v < nq; ++v) q[v] = qc[v];
        if (wall_.open) {  // yüzde u_r doğrusal uzatılır (hayaletle aynı)
            const double reach = f.rc - rc_[c], step = rc_[c] - rc_[c - 1];
            q[1] += (qc[1] - q_[(c - 1) * nq + 1]) * reach / step;
            return;
        }
        if (wall_.noslip) {
            q[0] = q[1] = 0.0;
        } else {
            const double un = q[0] * f.nz + q[1] * f.nr;
            q[0] -= un * f.nz;
            q[1] -= un * f.nr;
        }
        if (wall_.isothermal || wall_.blowing) q[2] = wall_.T[i];
        if (wall_.blowing && wall_.mdot[i] > 0.0) {
            const CellPrim& w = cell(i, nj_ - 1);
            double mu = 0.0, lam = 0.0;
            double D[kMaxSpecies];
            const double tf = 0.5 * (w.T + wall_.T[i]);
            const double* yc = q_.data() + c * nq + kGradFlow;
            gas_->transport(tf, w.p, yc, mu, lam, D);
            const double rho = w.p / (gas_->gas_constant(yc) * tf);
            const double delta = f.geo.dz * f.nz + f.geo.dr * f.nr;
            double sum = 0.0;
            for (std::size_t s = 0; s < ns_; ++s) {
                const double g = rho * D[s] / delta;
                q[kGradFlow + s] = (wall_.mdot[i] * wall_.Y[i * ns_ + s] + g * yc[s]) /
                                   (wall_.mdot[i] + g);
                sum += q[kGradFlow + s];
            }
            // Türe göre farklı D_s'de film dengesinin toplamı 1'den sapar.
            for (std::size_t s = 0; s < ns_; ++s) q[kGradFlow + s] /= sum;
        }
    }

    void gradients() {
        const std::size_t nq = kGradFlow + ns_;
        const span_checked<double> q(q_.data(), q_.size());
        workers_.each(ni_, [&](std::size_t i) {
            for (std::size_t j = 0; j < nj_; ++j) {
                const auto d = q.subspan((i * nj_ + j) * nq, nq);
                const CellPrim& w = cell(i, j);
                const double* y = cell_y(i, j);
                d[0] = w.uz;
                d[1] = w.ur;
                d[2] = w.T;
                for (std::size_t s = 0; s < ns_; ++s) d[kGradFlow + s] = y[s];
            }
        });
        workers_.run(ni_, [&](std::size_t a, std::size_t b, int) { gradient_rows(a, b); });
    }
    void gradient_rows(std::size_t from, std::size_t to) {
        const std::size_t nq = kGradFlow + ns_;
        const span_checked<double> q(q_.data(), q_.size());
        double wall[kGradFlow + kMaxSpecies];
        double axis[kGradFlow + kMaxSpecies];
        for (std::size_t i = from; i < to; ++i) {
            wall_values(i, wall);
            for (std::size_t s = 0; s < ns_; ++s) wall_y_[i * ns_ + s] = wall[kGradFlow + s];
            for (std::size_t j = 0; j < nj_; ++j) {
                const std::size_t c = i * nj_ + j;
                const GradientStencil& g = stencil_[c];
                const double* q0 = q.subspan(c * nq, nq).data();
                const double* lo = i > 0 ? q0 - nj_ * nq : (periodic() ? q0 + (ni_ - 1) * nj_ * nq : q0);
                const double* hi = i + 1 < ni_ ? q0 + nj_ * nq
                                               : (periodic() ? q0 - (ni_ - 1) * nj_ * nq : q0);
                const double* dn = q0 - nq;
                if (j == 0) {
                    for (std::size_t v = 0; v < nq; ++v) axis[v] = q0[v];
                    axis[1] = -q0[1];
                    dn = axis;
                }
                const double* up = j + 1 < nj_ ? q0 + nq : wall;
                for (std::size_t v = 0; v < nq; ++v) {
                    const double d[4] = {lo[v] - q0[v], hi[v] - q0[v], dn[v] - q0[v],
                                         up[v] - q0[v]};
                    double z = 0.0, r = 0.0;
                    for (int k = 0; k < 4; ++k) {
                        z += g.cz[k] * d[k];
                        r += g.cr[k] * d[k];
                    }
                    gz_[c * nq + v] = z;
                    gr_[c * nq + v] = r;
                }
            }
        }
    }

    DiffusionSide side(std::size_t i, std::size_t j) noexcept {
        const std::size_t nq = kGradFlow + ns_;
        const std::size_t c = i * nj_ + j;
        return {q_.data() + c * nq, gz_.data() + c * nq, gr_.data() + c * nq, cell(i, j).p,
                mu_t_[c]};
    }

    void diffusive() {
        workers_.run(ni_ + 1, [&](std::size_t a, std::size_t b, int) { diffusive_i(a, b); });
        workers_.run(ni_, [&](std::size_t a, std::size_t b, int) { diffusive_j(a, b); });
    }
    void diffusive_i(std::size_t from, std::size_t to) {
        const std::size_t nq = kGradFlow + ns_;
        const span_checked<double> di(diff_i_.data(), diff_i_.size());
        for (std::size_t f = from; f < to; ++f) {
            for (std::size_t j = 0; j < nj_; ++j) {
                const auto out = di.subspan((f * nj_ + j) * nq, nq);
                if ((f == 0 || f == ni_) && !periodic()) {
                    for (std::size_t v = 0; v < nq; ++v) out[v] = 0.0;  // açık sınırda difüzyon yok
                    continue;
                }
                diffusive_face_flux(*gas_, species_R_.data(), ins(), side(f == 0 ? ni_ - 1 : f - 1, j),
                                    side(f == ni_ ? 0 : f, j), faces_i_[f * nj_ + j].geo,
                                    cfg_.turb, out.data());
            }
        }
    }
    void diffusive_j(std::size_t from, std::size_t to) {
        const std::size_t nq = kGradFlow + ns_;
        const span_checked<double> dj(diff_j_.data(), diff_j_.size());
        double wall[kGradFlow + kMaxSpecies];
        for (std::size_t i = from; i < to; ++i) {
            {
                const auto axis = dj.subspan(i * (nj_ + 1) * nq, nq);
                for (std::size_t v = 0; v < nq; ++v) axis[v] = 0.0;  // eksen / simetri
            }
            for (std::size_t f = 1; f < nj_; ++f) {
                diffusive_face_flux(*gas_, species_R_.data(), ins(), side(i, f - 1), side(i, f),
                                    faces_j_[i * (nj_ + 1) + f].geo, cfg_.turb,
                                    dj.subspan((i * (nj_ + 1) + f) * nq, nq).data());
            }
            wall_diffusion(i, wall, dj.subspan((i * (nj_ + 1) + nj_) * nq, nq));
        }
    }

    // Duvar yüzü: kayma gerilmesi ve iletim. Tür difüzyon akısı YAZILMAZ:
    // katalitik olmayan duvarda sıfır, üflemede toplam akı taşınımdadır.
    void wall_diffusion(std::size_t i, double* wall, const span_checked<double>& out) {
        const std::size_t nq = kGradFlow + ns_;
        for (std::size_t v = 0; v < nq; ++v) out[v] = 0.0;
        WallStation& st = wall_out_[i];
        st.tau = st.q = 0.0;
        wall_values(i, wall);
        st.T_w = wall[2];
        if (!wall_.noslip) return;
        const Face& f = faces_j_[i * (nj_ + 1) + nj_];
        DiffusionSide a = side(i, nj_ - 1);
        a.mu_t = 0.0;  // duvarda μ_t = 0
        const DiffusionSide b{wall, a.gz, a.gr, a.p, 0.0};
        double g[kGradFlow + kMaxSpecies];
        // Yüz özellikleri hücre–duvar ortalamasında; hız duvarda 0.
        const double lam = diffusive_face_flux(*gas_, species_R_.data(), ins(), a, b, f.geo,
                                               cfg_.turb, g);
        out[0] = g[0];
        out[1] = g[1];
        const bool conducts = wall_.isothermal || wall_.blowing;
        if (conducts) {
            const double dT = wall[2] - a.q[2];
            const double mz = a.gz[2], mr = a.gr[2];
            const double fix = (dT - (mz * f.geo.dz + mr * f.geo.dr)) * f.geo.inv_d2;
            out[2] = -lam * ((mz + fix * f.geo.dz) * f.sz + (mr + fix * f.geo.dr) * f.sr);
        }
        if (f.area > 0.0) {
            // Duvara uygulanan teğet gerilme: teğet yön t = (n_r, −n_z).
            st.tau = (out[0] * f.nr - out[1] * f.nz) / f.area;
            st.q = out[2] / f.area;
        }
    }

    void assemble(const span_checked<double>& rate) {
        workers_.run(ni_, [&](std::size_t a, std::size_t b, int) { assemble(rate, a, b); });
    }
    void assemble(const span_checked<double>& rate, std::size_t from, std::size_t to) {
        const std::size_t nf = nv_ + 1;
        const std::size_t nq = kGradFlow + ns_;
        const span_checked<const double> fi(flux_i_.data(), flux_i_.size());
        const span_checked<const double> fj(flux_j_.data(), flux_j_.size());
        const span_checked<const double> di(diff_i_.data(), diff_i_.size());
        const span_checked<const double> dj(diff_j_.data(), diff_j_.size());
        for (std::size_t i = from; i < to; ++i) {
            for (std::size_t j = 0; j < nj_; ++j) {
                const std::size_t c = i * nj_ + j;
                const auto lo = fi.subspan(c * nf, nf);
                const auto hi = fi.subspan((c + nj_) * nf, nf);
                const auto dn = fj.subspan((i * (nj_ + 1) + j) * nf, nf);
                const auto up = fj.subspan((i * (nj_ + 1) + j + 1) * nf, nf);
                const auto out = rate.subspan(c * nv_, nv_);
                for (std::size_t v = 0; v < 3; ++v) out[v] = -(hi[v] - lo[v]) - (up[v] - dn[v]);
                out[3] = -(hi[3] - lo[4]) - (up[3] - dn[4]);
                for (std::size_t v = kFlowVars; v < nv_; ++v) {
                    out[v] = -(hi[v + 1] - lo[v + 1]) - (up[v + 1] - dn[v + 1]);
                }
                const CellPrim& w = cell(i, j);
                out[2] += w.p * kTwoPi * planar_[c];
                if (cfg_.viscous) {
                    add_diffusion(c, w, di.subspan(c * nq, nq), di.subspan((c + nj_) * nq, nq),
                                  dj.subspan((i * (nj_ + 1) + j) * nq, nq),
                                  dj.subspan((i * (nj_ + 1) + j + 1) * nq, nq), out);
                }
                for (std::size_t v = 0; v < nv_; ++v) out[v] /= volume_[c];
            }
        }
    }

    void add_diffusion(std::size_t c, const CellPrim& w, const span_checked<const double>& lo,
                       const span_checked<const double>& hi, const span_checked<const double>& dn,
                       const span_checked<const double>& up, const span_checked<double>& out) {
        const std::size_t nq = kGradFlow + ns_;
        const double* y = q_.data() + c * nq + kGradFlow;
        const double R = gas_->gas_constant(y);
        const double cv = gas_->cp(w.T, y) - R;
        const bool frozen = cfg_.flux_form == FluxForm::kDoubleFlux;
        out[1] -= (hi[0] - lo[0]) + (up[0] - dn[0]);
        out[2] -= (hi[1] - lo[1]) + (up[1] - dn[1]);
        double energy = -(hi[2] - lo[2]) - (up[2] - dn[2]);
        for (std::size_t s = 0; s < ns_; ++s) {
            const std::size_t v = kGradFlow + s;
            const double r = -(hi[v] - lo[v]) - (up[v] - dn[v]);
            out[kFlowVars + s] += r;
            if (frozen) {
                const double es = gas_->enthalpy_species(static_cast<int>(s), w.T) -
                                  species_R_[s] * w.T;
                energy -= (es - cv * w.T * species_R_[s] / R) * r;
            }
        }
        out[3] += energy;
        if (planar_[c] > 0.0) {
            double mu = 0.0, lam = 0.0;
            double D[kMaxSpecies];
            gas_->transport(w.T, w.p, y, mu, lam, D);
            const double m = mu + mu_t_[c];
            const double ur_r = w.ur / rc_[c];
            const double theta = gz_[c * nq] + gr_[c * nq + 1] + ur_r;
            out[2] -= (2.0 * m * ur_r - kBulk * m * theta) * kTwoPi * planar_[c];
        }
    }

    const Gas* gas_;
    CoreConfig cfg_;
    InletSpec in_;
    OutletSpec out_;
    WallSpec wall_;
    euler::Reservoir reservoir_{1.4, 1.0, 1.0, 1.0};
    std::size_t ni_, nj_, ns_, nv_, stride_;
    bool axisymmetric_ = false;
    bool shocked_ = false;
    std::size_t clipped_ = 0;
    std::vector<double> species_R_;
    std::vector<double> volume_, planar_, zc_, rc_;
    std::vector<Face> faces_i_, faces_j_;
    std::vector<GradientStencil> stencil_;
    std::vector<CellPrim> w_;
    std::vector<double> y_;
    std::vector<double> flux_i_, flux_j_;
    std::vector<double> diff_i_, diff_j_;
    std::vector<double> phi_, scratch_, mu_t_;
    std::vector<double> q_, gz_, gr_;
    std::vector<WallStation> wall_out_, wall_mean_;
    std::vector<double> budget_;
    std::vector<double> wall_y_;
    Workers workers_;
};

}  // namespace hrma::native::rx
