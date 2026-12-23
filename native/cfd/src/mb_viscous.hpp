// mb_viscous.hpp — ÇOK BLOKLU viskoz akı + SA türbülansı (3.1 TÜRBÜLANS+JET).
//
// Euler kalıntısı MultiBlockEuler'dır (solver_multiblock.hpp, DEĞİŞMEDİ);
// burada yalnız viskoz akı, SA taşınımı ve ikisini birleştiren SSP-RK2 vardır.
// SA kaynağı, f_n ve sabitler sa_neg.hpp'den; μ(T) ve k_eff transport.hpp'den.
//
// GRADYAN: hücre merkezinde ağırlıklı en küçük kareler (dört komşu, w = 1/|d|²;
// hayaletin merkezi de taşınır) — her ağda doğrusal alana kesindir. Yüzde iki
// hücrenin gradyanı enterpole edilir ve L→R doğrultusundaki bileşeni gerçek
// farkla değiştirilir (tek-çift ayrışması kalmaz).
// ARAYÜZ: hücre değerleri ve gradyanlar iki geçişte taşınır; iki blok aynı
// yüzü aynı işlem sırasıyla hesaplar, akı teleskopiktir (ölçüt V3).
// SINIR: eksen (alan 0), kayma duvarı, giriş, çıkış ve uzak alanda viskoz akı
// 0'dır; kaymaz duvar adyabatiktir (hayalet −u, −ν̃; yüzde μ_t = 0).
//
// SA, kinematik biçim (ICCFD7-1902 Denk. 9'un süreklilik altında eşdeğeri):
//   ∂ν̃/∂t = −Σ U_f(ν̃_f − ν̃_c)/V + P − D
//            + (1/σ)[∇·((ν + ν̃f_n)∇ν̃) + c_b2|∇ν̃|²] − C5 (ν̃²/a²)(∂u_i/∂x_j)²
// U_f hücre hızlarının yüz enterpolasyonudur (HLLC'nin kütle akısı
// MultiBlockEuler'da özeldir; bkz. rapor, sözleşme önerisi). Adveksiyon biçimi
// düzgün ν̃'yü U_f ne olursa olsun korur; ν̃'nün korunan bir toplamı yoktur.
// C5 = 3,5: SA-comp, Spalart AIAA 2000-2306 (NASA TMR spalart.html, okundu).
//
// SST-2003m (sst = true; SA ile birlikte DEĞİL): k ve ω aynı düzende iki ek
// alandır; kapanış ve kaynak sst.hpp'den, denklem ve kaynağı sst_transport.hpp
// başlığında. Süreklilik altında ρ'ya bölünmüş biçim çözülür:
//   ∂φ/∂t = −Σ U_f(φ_f − φ_c)/V + S_φ/ρ + (1/ρ)∇·[(μ + σ_φ μ_t)∇φ],  φ = k, ω
// μ_t ve Γ hayalet hücrelerde de aynı işlemle kurulur (S ve ∇k·∇ω taşınan
// gradyanlardan, d bir kez taşınır), arayüz akısı teleskopik kalır. Kaymaz
// duvar: k_yüz = 0, ω_yüz = 10·6ν/(β1 Δd1²). Adım: nokta örtük kaynak ve
// pozitif güncelleme (kırpma yok). Sıkışabilirlik düzeltmesi YOKTUR.
//
// ZAMAN: Euler SSP-RK2; viskoz terim, SA ve Δt adım başında BİR kez hesaplanır
// (iki aşamada aynı) → bu terimler zamanda birinci mertebe. local_dt yalnız
// kararlı çözüm aramak içindir; benzetim zamanı o kipte İLERLEMEZ.
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <limits>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include "mb_exchange.hpp"
#include "par.hpp"
#include "sa_neg.hpp"
#include "solver_multiblock.hpp"
#include "sst.hpp"
#include "sst_transport.hpp"
#include "transport.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::solver {

struct ViscousJetConfig {
    viscous::GasTransport transport;
    double R = 0.0;
    bool turbulent = false;
    double c5 = 0.0;                    // SA-comp katsayısı; 0 → düzeltme yok
    double nu_ratio_inlet = 0.0;        // ν̃/ν, yalnız turbulent
    double nu_ratio_ambient = 0.0;
    std::vector<std::vector<double>> wall_distance;  // blok başına ni*nj, > 0
    bool sst = false;                   // SST-2003m (turbulent = false iken)
    double k_inlet = 0.0, omega_inlet = 0.0;      // [m²/s²], [1/s]; hepsi > 0
    double k_ambient = 0.0, omega_ambient = 0.0;
};

struct ViscousMarchSettings {
    long max_steps = 0;
    double t_end = 0.0;
    double cfl = 0.0;
    long ramp_steps = 1;                // 0,1·cfl → cfl
    long first_order_steps = 0;
    bool local_dt = false;
    double average_from = std::numeric_limits<double>::infinity();
};

struct ViscousMarchReport {
    long steps = 0;
    std::string reason;
    double seconds = 0.0;
    double dt_last = 0.0;
    double change = 0.0;   // son adım: maks |Δρ|/ρ
};

inline constexpr std::size_t kViscMeanFields = 8;  // ρ,u_z,u_r,p,Mach,p/ρ,μ_t,ν̃ (SST: k)

class MultiBlockViscous {
public:
    MultiBlockViscous(const mb::MultiBlockDomain& domain, const JetConfig& jet,
                      const ViscousJetConfig& cfg)
        : euler_(domain, jet), dom_(domain), jet_(jet), cfg_(cfg),
          nq_(cfg_.sst ? kQ + 2 : kQ), ng_(cfg_.sst ? kG + 4 : kG),
          ghost_q_(dom_.topology(), nq_, 1), ghost_g_(dom_.topology(), ng_, 1) {
        cfg_.transport.validate();
        cfg_.transport.check_gas_constant(cfg_.R);
        if (cfg_.transport.gamma != jet.gamma) {
            throw std::invalid_argument("transport.gamma ile gamma aynı olmalı");
        }
        const std::size_t nb = dom_.topology().num_blocks();
        if (cfg_.turbulent) {
            const auto ok = [](double x) { return viscous::finite_bits(x) && x > 0.0; };
            if (!ok(cfg_.nu_ratio_inlet) || !ok(cfg_.nu_ratio_ambient) ||
                !viscous::finite_bits(cfg_.c5) || cfg_.c5 < 0.0) {
                throw std::invalid_argument("SA: ν̃/ν oranları > 0, c5 >= 0 olmalı");
            }
            if (cfg_.wall_distance.size() != nb) {
                throw std::invalid_argument("SA: blok başına wall_distance gerekir");
            }
        }
        if (cfg_.sst) {
            const auto ok = [](double x) { return viscous::finite_bits(x) && x > 0.0; };
            if (cfg_.turbulent) {
                throw std::invalid_argument("SA ve SST birlikte seçilemez");
            }
            if (!ok(cfg_.k_inlet) || !ok(cfg_.omega_inlet) || !ok(cfg_.k_ambient) ||
                !ok(cfg_.omega_ambient)) {
                throw std::invalid_argument("SST: giriş ve ortam k, omega > 0 ve sonlu olmalı");
            }
            if (cfg_.wall_distance.size() != nb) {
                throw std::invalid_argument("SST: blok başına wall_distance gerekir");
            }
        }
        for (std::size_t b = 0; b < nb; ++b) {
            blocks_.emplace_back(dom_.grid(b), nq_, ng_);
            if (cfg_.turbulent || cfg_.sst) {
                const std::vector<double>& d = cfg_.wall_distance[b];
                if (d.size() != blocks_[b].n) {
                    throw std::invalid_argument("wall_distance boyutu blokla uyuşmuyor");
                }
                for (const double x : d) {
                    if (!viscous::finite_bits(x) || !(x > 0.0)) {
                        throw std::invalid_argument("wall_distance > 0 ve sonlu olmalı");
                    }
                }
            }
        }
        geometry();
        const mb::Prim& a = jet_.ambient.state;
        const double ta = a[3] / (a[0] * cfg_.R);
        nu_ambient_ = cfg_.nu_ratio_ambient * cfg_.transport.viscosity(ta) / a[0];
    }
    MultiBlockViscous(const MultiBlockViscous&) = delete;
    MultiBlockViscous& operator=(const MultiBlockViscous&) = delete;

    std::size_t num_blocks() const noexcept { return blocks_.size(); }
    std::size_t ni(std::size_t b) const { return blocks_.at(b).ni; }
    std::size_t nj(std::size_t b) const { return blocks_.at(b).nj; }
    bool turbulent() const noexcept { return cfg_.turbulent; }
    bool sst() const noexcept { return cfg_.sst; }
    std::vector<double>& turbulent_k(std::size_t b) { return blocks_.at(b).tk; }
    std::vector<double>& turbulent_omega(std::size_t b) { return blocks_.at(b).tw; }
    const std::vector<double>& k_rate(std::size_t b) const { return blocks_.at(b).krate; }
    const std::vector<double>& omega_rate(std::size_t b) const { return blocks_.at(b).wrate; }
    const std::vector<double>& blending_f1(std::size_t b) const { return blocks_.at(b).f1; }
    std::size_t gradient_fields() const noexcept { return ng_; }
    double time() const noexcept { return time_; }
    long step_count() const noexcept { return step_; }
    double mean_weight() const noexcept { return mean_weight_; }
    std::vector<double>& state(std::size_t b) { return euler_.state(b); }
    std::vector<double>& nu_tilde(std::size_t b) { return blocks_.at(b).nt; }
    const std::vector<double>& eddy_viscosity(std::size_t b) const { return blocks_.at(b).mut; }
    const std::vector<double>& viscous_rate(std::size_t b) const { return blocks_.at(b).visc; }
    const std::vector<double>& nu_rate(std::size_t b) const { return blocks_.at(b).nrate; }
    const std::vector<double>& mean_sum(std::size_t b) const { return blocks_.at(b).mean; }
    const std::vector<double>& gradients(std::size_t b) const { return blocks_.at(b).g; }
    const std::array<double, 4>& max_flux_defect() const noexcept {
        return euler_.max_flux_defect();
    }
    double mass_flux_i(std::size_t b, std::size_t face) const {
        return euler_.mass_flux_i(b, face);
    }

    // Durum state()/nu_tilde() ile yazıldıktan sonra çağrılır.
    void loaded(double time) {
        if (!viscous::finite_bits(time) || time < 0.0) {
            throw std::invalid_argument("zaman sonlu ve >= 0 olmalı");
        }
        time_ = time;
        step_ = 0;
        reset_mean();
        ready_ = true;
        euler_.restart(time, 0, 0.0);
    }
    void reset_mean() {
        for (Block& k : blocks_) {
            std::fill(k.mean.begin(), k.mean.end(), 0.0);
        }
        mean_weight_ = 0.0;
    }
    // ν̃ = oran·ν(T): lüle girişinin oranıyla blok 0..n, ortamla ambient_block'lar.
    void initialize_turbulence() {
        if (cfg_.sst) {
            for (Block& k : blocks_) {
                std::fill(k.tk.begin(), k.tk.end(), cfg_.k_ambient);
                std::fill(k.tw.begin(), k.tw.end(), cfg_.omega_ambient);
            }
            return;
        }
        for (std::size_t b = 0; b < blocks_.size(); ++b) {
            primitives(b, false);
            Block& k = blocks_[b];
            for (std::size_t c = 0; c < k.n; ++c) {
                k.nt[c] = cfg_.nu_ratio_ambient * cfg_.transport.viscosity(k.q[2 * k.n + c]) /
                          k.q[4 * k.n + c];
            }
        }
    }

    // Viskoz + SA hızı (durum değişmez). Sonuç: viscous_rate, nu_rate.
    void evaluate() {
        require_ready();
        for (std::size_t b = 0; b < blocks_.size(); ++b) {
            primitives(b, cfg_.turbulent);
        }
        fill_ghosts();
        for (Block& k : blocks_) {
            pad(k);
            cell_gradients(k);
        }
        fill_gradient_ghosts();
        for (std::size_t b = 0; b < blocks_.size(); ++b) {
            pad_gradients(b);
            viscosities(blocks_[b]);
            faces(blocks_[b]);
            assemble(b);
        }
    }
    void euler_residual(bool second) { euler_.residual(false, second); }

    ViscousMarchReport advance(const ViscousMarchSettings& s, const RunControl& control) {
        require_ready();
        if (s.max_steps < 0 || !viscous::finite_bits(s.t_end) || s.t_end < 0.0 ||
            !viscous::finite_bits(s.cfl) || !(s.cfl > 0.0) || s.ramp_steps < 1 ||
            s.first_order_steps < 0 || std::isnan(s.average_from)) {
            throw std::invalid_argument("zaman ilerletme ayarı geçersiz (aralık dışı)");
        }
        ViscousMarchReport rep;
        RunClock clock(control);
        rep.reason = "max_steps";
        while (rep.steps < s.max_steps) {
            if (!s.local_dt && time_ >= s.t_end) {
                rep.reason = "t_end";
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
            rep.dt_last = step(s, rep.change);
            ++rep.steps;
        }
        if (rep.reason == "max_steps" && !s.local_dt && time_ >= s.t_end) {
            rep.reason = "t_end";
        }
        rep.seconds = clock.elapsed();
        return rep;
    }

private:
    static constexpr std::size_t kQ = 5;  // u_z, u_r, T, ν̃, ρ [SST: + k, ω]
    static constexpr std::size_t kG = 8;  // ∂z, ∂r: u_z, u_r, T, ν̃ [SST: + k, ω]
    static constexpr std::size_t kQMax = kQ + 2;
    enum class FaceKind : unsigned char { kFlux, kZero, kNoSlip };

    struct FaceTable {
        std::vector<std::size_t> left, right;          // dolgulu dizin
        std::vector<double> sz, sr, wl, dz, dr, inv_d2, inv_r, area2;
        std::vector<FaceKind> kind;
        std::vector<double> mz, mr, en, sd, vol, adv;  // akılar
        std::vector<double> ak, aw, dk, dw;            // SST: taşınım ve difüzyon
        void resize(std::size_t n) {
            left.assign(n, 0);
            right.assign(n, 0);
            for (auto* v : {&sz, &sr, &wl, &dz, &dr, &inv_d2, &inv_r, &area2, &mz, &mr, &en,
                            &sd, &vol, &adv}) {
                v->assign(n, 0.0);
            }
            kind.assign(n, FaceKind::kFlux);
        }
        void resize_sst() {
            for (auto* v : {&ak, &aw, &dk, &dw}) {
                v->assign(left.size(), 0.0);
            }
        }
    };

    struct Block {
        Block(const mb::BlockMetrics& metrics, std::size_t nq, std::size_t ng)
            : ni(metrics.ni), nj(metrics.nj), n(ni * nj), np((ni + 2) * (nj + 2)),
              volume(metrics.volume), planar(metrics.area_planar), rc(metrics.r_centers),
              q(nq * n, 0.0), p(n, 0.0), g(ng * n, 0.0), cz(4 * n, 0.0), cr(4 * n, 0.0), pq(nq * np, 0.0),
              pg(ng * np, 0.0), pmu(np, 0.0), pmut(np, 0.0), visc(4 * n, 0.0), nt(n, 0.0),
              nrate(n, 0.0), diag(n, 0.0), mut(n, 0.0), dt(n, 0.0), cons0(4 * n, 0.0),
              mean(kViscMeanFields * n, 0.0), pz(np, 0.0), pr(np, 0.0) {
            fi.resize((ni + 1) * nj);
            fj.resize(ni * (nj + 1));
            if (nq > kQ) {
                for (auto* v : {&tk, &tw, &krate, &wrate, &sk, &sw, &dk, &dw, &f1}) {
                    v->assign(n, 0.0);
                }
                for (auto* v : {&pd, &pgk, &pgw}) {
                    v->assign(np, 0.0);
                }
                fi.resize_sst();
                fj.resize_sst();
            }
        }
        std::size_t at(std::size_t i, std::size_t j) const noexcept {  // iç hücre
            return (i + 1) * (nj + 2) + j + 1;
        }
        // Yüze komşu hayalet hücrenin dolgulu dizini.
        std::size_t ghost(mb::Side s, std::size_t t) const noexcept {
            switch (s) {
                case mb::Side::kIMin: return t + 1;
                case mb::Side::kIMax: return (ni + 1) * (nj + 2) + t + 1;
                case mb::Side::kJMin: return (t + 1) * (nj + 2);
                case mb::Side::kJMax: return (t + 1) * (nj + 2) + nj + 1;
            }
            return 0;
        }
        std::size_t ni, nj, n, np;
        std::vector<double> volume, planar, rc;
        std::vector<double> q, p, g, cz, cr, pq, pg, pmu, pmut;
        std::vector<double> visc, nt, nrate, diag, mut, dt, cons0, mean;
        std::vector<double> pz, pr;  // dolgulu merkezler
        // SST (yalnız cfg_.sst): alanlar, hızlar, kaynak/ρ, nokta örtük pay
        std::vector<double> tk, tw, krate, wrate, sk, sw, dk, dw, f1;
        std::vector<double> pd, pgk, pgw;  // dolgulu duvar uzaklığı, Γ_k, Γ_ω
        FaceTable fi, fj;
    };

    void require_ready() const {
        if (!ready_) {
            throw std::logic_error("önce durum yüklenmeli (set_state)");
        }
    }

    // --- geometri ----------------------------------------------------------
    void geometry() {
        const mb::Topology& topo = dom_.topology();
        std::vector<std::vector<double>> centers;
        std::vector<const double*> ptr;
        for (std::size_t b = 0; b < blocks_.size(); ++b) {
            const mb::BlockMetrics& g = dom_.grid(b);
            std::vector<double> c(nq_ * blocks_[b].n, 0.0);
            std::copy(g.z_centers.begin(), g.z_centers.end(), c.begin());
            std::copy(g.r_centers.begin(), g.r_centers.end(),
                      c.begin() + static_cast<std::ptrdiff_t>(blocks_[b].n));
            if (cfg_.sst) {
                std::copy(cfg_.wall_distance[b].begin(), cfg_.wall_distance[b].end(),
                          c.begin() + static_cast<std::ptrdiff_t>(2 * blocks_[b].n));
            }
            centers.push_back(std::move(c));
        }
        for (const auto& c : centers) {
            ptr.push_back(c.data());
        }
        mb::exchange_interfaces(topo, ptr.data(), ghost_q_);
        for (std::size_t b = 0; b < blocks_.size(); ++b) {
            Block& k = blocks_[b];
            const mb::BlockMetrics& g = dom_.grid(b);
            for (std::size_t i = 0; i < k.ni; ++i) {
                for (std::size_t j = 0; j < k.nj; ++j) {
                    if (cfg_.sst) {
                        k.pd[k.at(i, j)] = cfg_.wall_distance[b][i * k.nj + j];
                    }
                    k.pz[k.at(i, j)] = g.z_centers[i * k.nj + j];
                    k.pr[k.at(i, j)] = g.r_centers[i * k.nj + j];
                }
            }
            const auto fill_face = [&](FaceTable& f, std::size_t q, std::size_t l,
                                       std::size_t r, std::size_t a, std::size_t c,
                                       const std::vector<double>& s) {
                f.left[q] = l;
                f.right[q] = r;
                f.sz[q] = s[2 * q];
                f.sr[q] = s[2 * q + 1];
                f.area2[q] = f.sz[q] * f.sz[q] + f.sr[q] * f.sr[q];
                const double rm = 0.5 * (g.R[a] + g.R[c]);
                f.inv_r[q] = rm > 0.0 ? 1.0 / rm : 0.0;
            };
            for (std::size_t i = 0; i <= k.ni; ++i) {
                for (std::size_t j = 0; j < k.nj; ++j) {
                    const std::size_t base = i * (k.nj + 2) + j + 1;
                    fill_face(k.fi, i * k.nj + j, base, base + k.nj + 2, g.node(i, j),
                              g.node(i, j + 1), g.face_i);
                }
            }
            for (std::size_t i = 0; i < k.ni; ++i) {
                for (std::size_t j = 0; j <= k.nj; ++j) {
                    const std::size_t base = (i + 1) * (k.nj + 2) + j;
                    fill_face(k.fj, i * (k.nj + 1) + j, base, base + 1, g.node(i, j),
                              g.node(i + 1, j), g.face_j);
                }
            }
        }
        for (const mb::Patch& p : topo.patches()) {  // hayalet merkezleri ve yüz türü
            Block& k = blocks_[p.block];
            const mb::BlockMetrics& g = dom_.grid(p.block);
            const mb::SideGeometry& sg = g.sides[mb::side_index(p.side)];
            const mb::BlockExtent& e = topo.extent(p.block);
            FaceTable& f = mb::is_i_side(p.side) ? k.fi : k.fj;
            for (std::size_t t = p.begin; t < p.end; ++t) {
                const std::size_t gi = k.ghost(p.side, t);
                const std::size_t q = mb::face_flux_index(e, p.side, 0, t);
                if (p.kind == mb::PatchKind::kInterface) {
                    k.pz[gi] = ghost_q_.layer(p.block, p.side, 0, 0)[t];
                    k.pr[gi] = ghost_q_.layer(p.block, p.side, 0, 1)[t];
                    if (cfg_.sst) {
                        k.pd[gi] = ghost_q_.layer(p.block, p.side, 0, 2)[t];
                    }
                    continue;
                }
                f.kind[q] = p.kind == mb::PatchKind::kNoSlipWall ? FaceKind::kNoSlip
                                                                 : FaceKind::kZero;
                const std::size_t c = e.cell_at_depth(p.side, 0, t);
                if (cfg_.sst) {
                    k.pd[gi] = cfg_.wall_distance[p.block][c];
                }
                const double z = g.z_centers[c];
                const double r = g.r_centers[c];
                if (p.kind == mb::PatchKind::kAxis) {
                    k.pz[gi] = z;
                    k.pr[gi] = -r;
                    continue;
                }
                const std::array<double, 2> m = face_center(g, p.side, t);
                const double dn = (m[0] - z) * sg.nz[t] + (m[1] - r) * sg.nr[t];
                k.pz[gi] = z + 2.0 * dn * sg.nz[t];
                k.pr[gi] = r + 2.0 * dn * sg.nr[t];
            }
        }
        for (std::size_t b = 0; b < blocks_.size(); ++b) {
            Block& k = blocks_[b];
            face_weights(k, k.fi, dom_.grid(b), true);
            face_weights(k, k.fj, dom_.grid(b), false);
            least_squares(k);
        }
    }

    static std::array<double, 2> face_center(const mb::BlockMetrics& g, mb::Side s,
                                             std::size_t t) {
        std::size_t a = 0;
        std::size_t c = 0;
        switch (s) {
            case mb::Side::kIMin: a = g.node(0, t); c = g.node(0, t + 1); break;
            case mb::Side::kIMax: a = g.node(g.ni, t); c = g.node(g.ni, t + 1); break;
            case mb::Side::kJMin: a = g.node(t, 0); c = g.node(t + 1, 0); break;
            case mb::Side::kJMax: a = g.node(t, g.nj); c = g.node(t + 1, g.nj); break;
        }
        return {0.5 * (g.Z.at(a) + g.Z.at(c)), 0.5 * (g.R.at(a) + g.R.at(c))};
    }

    static void face_weights(const Block& k, FaceTable& f, const mb::BlockMetrics& g,
                             bool is_i) {
        const std::size_t cols = is_i ? k.nj : k.nj + 1;
        for (std::size_t q = 0; q < f.left.size(); ++q) {
            const std::size_t i = q / cols;
            const std::size_t j = q % cols;
            const std::size_t a = g.node(i, j);
            const std::size_t c = is_i ? g.node(i, j + 1) : g.node(i + 1, j);
            const double mz = 0.5 * (g.Z.at(a) + g.Z.at(c));
            const double mr = 0.5 * (g.R.at(a) + g.R.at(c));
            const std::size_t l = f.left[q];
            const std::size_t r = f.right[q];
            f.dz[q] = k.pz[r] - k.pz[l];
            f.dr[q] = k.pr[r] - k.pr[l];
            f.inv_d2[q] = 1.0 / (f.dz[q] * f.dz[q] + f.dr[q] * f.dr[q]);
            // Yüz merkezinin L→R doğrusuna izdüşümü: doğrusal enterpolasyon.
            const double x = ((mz - k.pz[l]) * f.dz[q] + (mr - k.pr[l]) * f.dr[q]) * f.inv_d2[q];
            f.wl[q] = 1.0 - x;
            if (!(x > 0.0 && x < 1.0)) {
                throw std::invalid_argument("viskoz ağ: yüz merkezi komşu hücre merkezlerinin "
                                            "arasında değil (yüz " + std::to_string(q) + ")");
            }
        }
    }

    static std::array<std::size_t, 4> neighbours(const Block& k, std::size_t c) noexcept {
        return {c - (k.nj + 2), c + (k.nj + 2), c - 1, c + 1};
    }

    static void least_squares(Block& k) {
        for (std::size_t i = 0; i < k.ni; ++i) {
            for (std::size_t j = 0; j < k.nj; ++j) {
                const std::size_t c = k.at(i, j);
                const std::size_t o = i * k.nj + j;
                const auto nb = neighbours(k, c);
                double a = 0.0, b = 0.0, d = 0.0;
                double wz[4], wr[4];
                for (std::size_t s = 0; s < 4; ++s) {
                    const double z = k.pz[nb[s]] - k.pz[c];
                    const double r = k.pr[nb[s]] - k.pr[c];
                    const double w = 1.0 / (z * z + r * r);
                    wz[s] = w * z;
                    wr[s] = w * r;
                    a += w * z * z;
                    b += w * z * r;
                    d += w * r * r;
                }
                const double det = a * d - b * b;
                if (!(det > 1.0e-10 * a * d)) {
                    throw std::invalid_argument("viskoz ağ: en küçük kareler dizeyi tekil");
                }
                for (std::size_t s = 0; s < 4; ++s) {
                    k.cz[4 * o + s] = (d * wz[s] - b * wr[s]) / det;
                    k.cr[4 * o + s] = (a * wr[s] - b * wz[s]) / det;
                }
            }
        }
    }

    // --- alanlar -----------------------------------------------------------
    void primitives(std::size_t b, bool with_nu) {
        Block& k = blocks_[b];
        const std::vector<double>& u = euler_.state(b);
        const double g1 = jet_.gamma - 1.0;
        const std::size_t n = k.n;
        par::items(n, 4.0, [&](std::size_t c) {
            const double rho = u[c];
            const double uz = u[n + c] / rho;
            const double ur = u[2 * n + c] / rho;
            const double p = g1 * (u[3 * n + c] - 0.5 * rho * (uz * uz + ur * ur));
            if (!(rho > 0.0) || !(p > 0.0) || !viscous::finite_bits(rho) ||
                !viscous::finite_bits(p)) {
                euler::throw_nonphysical(dom_.topology().name(b).c_str(), c / k.nj, c % k.nj,
                                         rho, p);
            }
            k.q[c] = uz;
            k.q[n + c] = ur;
            k.q[2 * n + c] = p / (rho * cfg_.R);
            k.q[4 * n + c] = rho;
            k.p[c] = p;
        });
        if (with_nu) {
            for (std::size_t c = 0; c < n; ++c) {
                if (!viscous::finite_bits(k.nt[c])) {
                    throw euler::NonPhysicalState("HRMA SA: ν̃ sonlu değil, blok " +
                                                  dom_.topology().name(b) + " hücre " +
                                                  std::to_string(c));
                }
                k.q[3 * n + c] = k.nt[c];
            }
        }
        if (cfg_.sst) {
            for (std::size_t c = 0; c < n; ++c) {
                if (!viscous::finite_bits(k.tk[c]) || !viscous::finite_bits(k.tw[c]) ||
                    k.tk[c] < 0.0 || !(k.tw[c] > 0.0)) {
                    throw euler::NonPhysicalState("HRMA SST: k < 0, omega <= 0 ya da sonlu değil, "
                                                  "blok " + dom_.topology().name(b) + " hücre " +
                                                  std::to_string(c));
                }
                k.q[5 * n + c] = k.tk[c];
                k.q[6 * n + c] = k.tw[c];
            }
        }
    }

    void fill_ghosts() {
        const mb::Topology& topo = dom_.topology();
        q_ptr_.clear();
        for (const Block& k : blocks_) {
            q_ptr_.push_back(k.q.data());
        }
        mb::exchange_interfaces(topo, q_ptr_.data(), ghost_q_);
        for (const mb::Patch& p : topo.patches()) {
            Block& k = blocks_[p.block];
            const mb::SideGeometry& sg = dom_.grid(p.block).sides[mb::side_index(p.side)];
            for (std::size_t t = p.begin; t < p.end; ++t) {
                const std::size_t gi = k.ghost(p.side, t);
                double w[kQMax] = {};
                if (p.kind == mb::PatchKind::kInterface) {
                    for (std::size_t v = 0; v < nq_; ++v) {
                        w[v] = ghost_q_.layer(p.block, p.side, 0, v)[t];
                    }
                } else {
                    const std::size_t c = topo.extent(p.block).cell_at_depth(p.side, 0, t);
                    for (std::size_t v = 0; v < nq_; ++v) {
                        w[v] = k.q[v * k.n + c];
                    }
                    const double un = w[0] * sg.nz[t] + w[1] * sg.nr[t];
                    switch (p.kind) {
                        case mb::PatchKind::kAxis:
                            w[1] = -w[1];
                            break;
                        case mb::PatchKind::kSlipWall:
                            w[0] -= 2.0 * un * sg.nz[t];
                            w[1] -= 2.0 * un * sg.nr[t];
                            break;
                        case mb::PatchKind::kNoSlipWall:
                            w[0] = -w[0];
                            w[1] = -w[1];
                            w[3] = -w[3];
                            w[5] = -w[5];  // k_yüz = 0
                            if (cfg_.sst) {  // (ω_c + ω_hayalet)/2 = ω_w
                                const std::size_t ci = k.at(c / k.nj, c % k.nj);
                                const double dn = 0.5 * std::fabs((k.pz[gi] - k.pz[ci]) * sg.nz[t] +
                                                                  (k.pr[gi] - k.pr[ci]) * sg.nr[t]);
                                w[6] = 2.0 * viscous::sst_wall_omega(
                                                 cfg_.transport.viscosity(w[2]) / w[4], dn) - w[6];
                            }
                            break;
                        case mb::PatchKind::kExternal:
                            w[3] = cfg_.nu_ratio_inlet * cfg_.transport.viscosity(w[2]) / w[4];
                            w[5] = cfg_.k_inlet;
                            w[6] = cfg_.omega_inlet;
                            break;
                        case mb::PatchKind::kFarField:
                        case mb::PatchKind::kPressureOutlet:
                            w[3] = un < 0.0 ? nu_ambient_ : w[3];
                            w[5] = un < 0.0 ? cfg_.k_ambient : w[5];
                            w[6] = un < 0.0 ? cfg_.omega_ambient : w[6];
                            break;
                        case mb::PatchKind::kInterface:
                            break;
                    }
                }
                for (std::size_t v = 0; v < nq_; ++v) {
                    k.pq[v * k.np + gi] = w[v];
                }
            }
        }
    }

    void pad(Block& k) const {
        for (std::size_t v = 0; v < nq_; ++v) {
            par::each(k.ni, k.nj, 0.4, [&](std::size_t i) {
                const double* s = k.q.data() + v * k.n + i * k.nj;
                std::copy(s, s + k.nj, k.pq.data() + v * k.np + k.at(i, 0));
            });
        }
    }

    void cell_gradients(Block& k) const {
        for (std::size_t v = 0; v < ng_ / 2; ++v) {
            const double* w = k.pq.data() + (v < 4 ? v : v + 1) * k.np;  // 4, 5 → k, ω
            double* gz = k.g.data() + 2 * v * k.n;
            double* gr = k.g.data() + (2 * v + 1) * k.n;
            par::each(k.ni, k.nj, 3.0, [&](std::size_t i) {
                for (std::size_t j = 0; j < k.nj; ++j) {
                    const std::size_t c = k.at(i, j);
                    const std::size_t o = i * k.nj + j;
                    const double* a = k.cz.data() + 4 * o;
                    const double* b = k.cr.data() + 4 * o;
                    const double d0 = w[c - (k.nj + 2)] - w[c];
                    const double d1 = w[c + (k.nj + 2)] - w[c];
                    const double d2 = w[c - 1] - w[c];
                    const double d3 = w[c + 1] - w[c];
                    gz[o] = a[0] * d0 + a[1] * d1 + a[2] * d2 + a[3] * d3;
                    gr[o] = b[0] * d0 + b[1] * d1 + b[2] * d2 + b[3] * d3;
                }
            });
        }
    }

    void fill_gradient_ghosts() {
        q_ptr_.clear();
        for (const Block& k : blocks_) {
            q_ptr_.push_back(k.g.data());
        }
        mb::exchange_interfaces(dom_.topology(), q_ptr_.data(), ghost_g_);
    }

    void pad_gradients(std::size_t b) {
        Block& k = blocks_[b];
        for (std::size_t v = 0; v < ng_; ++v) {
            par::each(k.ni, k.nj, 0.4, [&](std::size_t i) {
                const double* s = k.g.data() + v * k.n + i * k.nj;
                std::copy(s, s + k.nj, k.pg.data() + v * k.np + k.at(i, 0));
            });
        }
        for (const mb::Patch& p : dom_.topology().patches()) {
            if (p.block != b) {
                continue;
            }
            const bool link = p.kind == mb::PatchKind::kInterface;
            for (std::size_t t = p.begin; t < p.end; ++t) {
                const std::size_t gi = k.ghost(p.side, t);
                const std::size_t c = dom_.topology().extent(b).cell_at_depth(p.side, 0, t);
                for (std::size_t v = 0; v < ng_; ++v) {
                    k.pg[v * k.np + gi] = link ? ghost_g_.layer(b, p.side, 0, v)[t]
                                               : k.g[v * k.n + c];
                }
            }
        }
    }

    // SST kapanışı dolgulu hücrelerde; kaynak yalnız iç hücrelerde saklanır.
    void sst_closure(Block& k) const {
        const double* q = k.pq.data();
        const double* g = k.pg.data();
        const std::size_t np = k.np;
        const auto at = [&](std::size_t c) {
                const double strain = viscous::strain_invariant(
                    g[c], g[np + c], g[2 * np + c], g[3 * np + c], q[np + c] / k.pr[c]);
                const double cross = g[8 * np + c] * g[10 * np + c] + g[9 * np + c] * g[11 * np + c];
                // Kaymaz duvar hayaletinde k < 0: orada μ_t kullanılmaz (yüzde 0).
                const double tk = q[5 * np + c] > 0.0 ? q[5 * np + c] : 0.0;
                return viscous::sst_source({q[4 * np + c], tk, q[6 * np + c], k.pmu[c], strain, cross,
                                            k.pd[c]});
        };
        par::items(np, 60.0, [&](std::size_t c) {
            if (!(q[4 * np + c] > 0.0)) {
                return;
            }
            const viscous::SstSource s = at(c);
            k.pmut[c] = s.mu_t;
            k.pgk[c] = k.pmu[c] + s.sigma_k * s.mu_t;
            k.pgw[c] = k.pmu[c] + s.sigma_w * s.mu_t;
        });
        par::each(k.ni, k.nj, 60.0, [&](std::size_t i) {
            for (std::size_t j = 0; j < k.nj; ++j) {
                const std::size_t c = i * k.nj + j;
                const viscous::SstSource s = at(k.at(i, j));
                const double rho = q[4 * np + k.at(i, j)];
                k.sk[c] = (s.production_k - s.destruction_k) / rho;
                k.sw[c] = (s.production_w - s.destruction_w + s.cross_w) / rho;
                k.dk[c] = s.diag_k;
                k.dw[c] = s.diag_w;
                k.f1[c] = s.f1;
            }
        });
    }

    void viscosities(Block& k) const {
        const double* T = k.pq.data() + 2 * k.np;
        const double* nt = k.pq.data() + 3 * k.np;
        const double* rho = k.pq.data() + 4 * k.np;
        par::items(k.np, 20.0, [&](std::size_t c) {
            if (!(rho[c] > 0.0)) {
                return;  // köşe hayaletleri doldurulmaz ve okunmaz
            }
            k.pmu[c] = cfg_.transport.viscosity(T[c]);
            k.pmut[c] = cfg_.turbulent
                            ? viscous::sa_eddy_viscosity(rho[c], nt[c], k.pmu[c])
                            : 0.0;
        });
        if (cfg_.sst) {
            sst_closure(k);
        }
        for (std::size_t i = 0; i < k.ni; ++i) {
            for (std::size_t j = 0; j < k.nj; ++j) {
                k.mut[i * k.nj + j] = k.pmut[k.at(i, j)];
            }
        }
    }

    void face_loop(const Block& k, FaceTable& f) const {
        namespace sa = viscous::sa;
        const double* q = k.pq.data();
        const double* g = k.pg.data();
        const std::size_t np = k.np;
        const bool turb = cfg_.turbulent;
        par::items(f.left.size(), 40.0, [&](std::size_t s) {
            const std::size_t l = f.left[s];
            const std::size_t r = f.right[s];
            const double a = f.wl[s];
            const double b = 1.0 - a;
            const auto mix = [&](const double* w) noexcept { return a * w[l] + b * w[r]; };
            const double uz = mix(q);
            const double ur = mix(q + np);
            f.vol[s] = uz * f.sz[s] + ur * f.sr[s];
            // TVD (minmod) dışdeğerleme; uzak fark gradyandan. field: pq'daki
            // alan, slot: gradyan çiftinin yeri.
            const auto upwind = [&](std::size_t field, std::size_t slot) noexcept {
                const double* w = q + field * np;
                const bool forward = f.vol[s] >= 0.0;
                const std::size_t up = forward ? l : r;
                const double sign = forward ? 1.0 : -1.0;
                const double jump = w[forward ? r : l] - w[up];
                const double along = sign * (g[2 * slot * np + up] * f.dz[s] +
                                             g[(2 * slot + 1) * np + up] * f.dr[s]);
                return w[up] + 0.5 * viscous::sa_minmod(jump, 2.0 * along - jump);
            };
            double nt = 0.0;
            if (turb) {
                nt = upwind(3, 3);
            }
            f.adv[s] = f.vol[s] * nt;
            if (cfg_.sst) {
                f.ak[s] = f.vol[s] * upwind(5, 4);
                f.aw[s] = f.vol[s] * upwind(6, 5);
                f.dk[s] = f.dw[s] = 0.0;
            }
            if (f.kind[s] == FaceKind::kZero || f.area2[s] == 0.0) {
                f.mz[s] = f.mr[s] = f.en[s] = f.sd[s] = 0.0;
                return;
            }
            double gz[4];
            double gr[4];
            for (std::size_t v = 0; v < 4; ++v) {
                const double* w = q + v * np;
                const double z = mix(g + 2 * v * np);
                const double y = mix(g + (2 * v + 1) * np);
                const double fix = (w[r] - w[l] - (z * f.dz[s] + y * f.dr[s])) * f.inv_d2[s];
                gz[v] = z + fix * f.dz[s];
                gr[v] = y + fix * f.dr[s];
            }
            const double mu = mix(k.pmu.data());
            const double mt = f.kind[s] == FaceKind::kNoSlip ? 0.0 : mix(k.pmut.data());
            const double me = mu + mt;
            const double lam = -(2.0 / 3.0) * me * (gz[0] + gr[1] + ur * f.inv_r[s]);
            const double tzz = 2.0 * me * gz[0] + lam;
            const double trr = 2.0 * me * gr[1] + lam;
            const double tzr = me * (gr[0] + gz[1]);
            f.mz[s] = tzz * f.sz[s] + tzr * f.sr[s];
            f.mr[s] = tzr * f.sz[s] + trr * f.sr[s];
            f.en[s] = uz * f.mz[s] + ur * f.mr[s] +
                      cfg_.transport.conductivity(mu, mt) * (gz[2] * f.sz[s] + gr[2] * f.sr[s]);
            if (turb) {
                const double nu = mu / mix(q + 4 * np);
                const double nf = mix(q + 3 * np);
                f.sd[s] = (nu + nf * viscous::sa_fn(nf / nu)) *
                          (gz[3] * f.sz[s] + gr[3] * f.sr[s]) / sa::sigma;
            }
            if (cfg_.sst) {
                const bool wall = f.kind[s] == FaceKind::kNoSlip;
                const auto diffuse = [&](std::size_t field, std::size_t slot,
                                         const std::vector<double>& gam) noexcept {
                    const double* w = q + field * np;
                    const double z = mix(g + 2 * slot * np);
                    const double y = mix(g + (2 * slot + 1) * np);
                    const double fix = (w[r] - w[l] - (z * f.dz[s] + y * f.dr[s])) * f.inv_d2[s];
                    return (wall ? mu : mix(gam.data())) *
                           ((z + fix * f.dz[s]) * f.sz[s] + (y + fix * f.dr[s]) * f.sr[s]);
                };
                f.dk[s] = diffuse(5, 4, k.pgk);
                f.dw[s] = diffuse(6, 5, k.pgw);
            }
        });
    }
    void faces(Block& k) const {
        face_loop(k, k.fi);
        face_loop(k, k.fj);
    }

    void assemble(std::size_t b) {
        namespace sa = viscous::sa;
        Block& k = blocks_[b];
        const std::size_t n = k.n;
        par::each(k.ni, k.nj, 30.0, [&](std::size_t i) {
            for (std::size_t j = 0; j < k.nj; ++j) {
                const std::size_t c = i * k.nj + j;
                const std::size_t e = c + i;  // j yüzü: i*(nj+1)+j
                const auto net = [&](const std::vector<double>& a,
                                     const std::vector<double>& d) noexcept {
                    return (a[c + k.nj] - a[c]) + (d[e + 1] - d[e]);
                };
                const double inv = 1.0 / k.volume[c];
                const double* g = k.g.data() + c;
                const double uz_z = g[0], uz_r = g[n], ur_z = g[2 * n], ur_r = g[3 * n];
                const double hoop = k.q[n + c] / k.rc[c];
                const double me = k.pmu[k.at(i, j)] + k.mut[c];
                const double ttt = 2.0 * me * hoop - (2.0 / 3.0) * me * (uz_z + ur_r + hoop);
                k.visc[n + c] = net(k.fi.mz, k.fj.mz) * inv;
                k.visc[2 * n + c] =
                    (net(k.fi.mr, k.fj.mr) - euler::kTwoPi * k.planar[c] * ttt) * inv;
                k.visc[3 * n + c] = net(k.fi.en, k.fj.en) * inv;
                if (cfg_.sst) {
                    const double vol = net(k.fi.vol, k.fj.vol);
                    const double r = k.q[4 * n + c];
                    k.krate[c] = -(net(k.fi.ak, k.fj.ak) - k.tk[c] * vol) * inv + k.sk[c] +
                                 net(k.fi.dk, k.fj.dk) * inv / r;
                    k.wrate[c] = -(net(k.fi.aw, k.fj.aw) - k.tw[c] * vol) * inv + k.sw[c] +
                                 net(k.fi.dw, k.fj.dw) * inv / r;
                }
                if (!cfg_.turbulent) {
                    continue;
                }
                const double nt = k.nt[c];
                const double rho = k.q[4 * n + c];
                const double omega = std::fabs(uz_r - ur_z);
                const viscous::SaSource s = viscous::sa_source(
                    rho, nt, k.pmu[k.at(i, j)], omega, cfg_.wall_distance[b][c]);
                const double nz = g[6 * n], nr = g[7 * n];
                double rate = -(net(k.fi.adv, k.fj.adv) - nt * net(k.fi.vol, k.fj.vol)) * inv +
                              (s.production - s.destruction) / rho + net(k.fi.sd, k.fj.sd) * inv +
                              sa::cb2 * (nz * nz + nr * nr) / sa::sigma;
                double diag = s.derivative < 0.0 ? -s.derivative : 0.0;
                if (cfg_.c5 > 0.0 && nt > 0.0) {
                    const double a2 = jet_.gamma * k.p[c] / rho;
                    const double gg = uz_z * uz_z + uz_r * uz_r + ur_z * ur_z + ur_r * ur_r +
                                      hoop * hoop;
                    const double x = cfg_.c5 * nt * gg / a2;
                    rate -= x * nt;
                    diag += 2.0 * x;
                }
                k.nrate[c] = rate;
                k.diag[c] = diag;
            }
        });
    }

    // --- zaman adımı --------------------------------------------------------
    double time_steps(double cfl) {
        const double gam = jet_.gamma;
        const viscous::GasTransport& tr = cfg_.transport;
        double best = std::numeric_limits<double>::max();
        for (Block& k : blocks_) {
            const std::size_t n = k.n;
            best = par::minimum(k.ni, 15.0 * static_cast<double>(k.nj), best,
                                [&](std::size_t from, std::size_t to) {
                double least = std::numeric_limits<double>::max();
                for (std::size_t i = from; i < to; ++i) {
                    for (std::size_t j = 0; j < k.nj; ++j) {
                        const std::size_t c = i * k.nj + j;
                        const std::size_t e = c + i;
                        const double uz = k.q[c], ur = k.q[n + c], rho = k.q[4 * n + c];
                        const double a = euler::sound_speed(rho, k.p[c], gam);
                        const auto speed = [&](const FaceTable& f, std::size_t s) noexcept {
                            return std::fabs(uz * f.sz[s] + ur * f.sr[s]) + a * std::sqrt(f.area2[s]);
                        };
                        const double conv = speed(k.fi, c) + speed(k.fi, c + k.nj) + speed(k.fj, e) +
                                            speed(k.fj, e + 1);
                        const double mu = k.pmu[k.at(i, j)], mt = k.mut[c];
                        double d = std::max(4.0 / 3.0 * (mu + mt),
                                            gam * (mu / tr.prandtl + mt / tr.prandtl_turbulent)) /
                                   rho;
                        if (cfg_.turbulent) {
                            d = std::max(d, (mu / rho + std::fabs(k.nt[c])) / viscous::sa::sigma);
                        }
                        const double s2 = k.fi.area2[c] + k.fi.area2[c + k.nj] + k.fj.area2[e] +
                                          k.fj.area2[e + 1];
                        // Yön başına Δt ≤ h²/(2D): iki yönün toplamı 2·D·ΣS²/V² içinde.
                        k.dt[c] = cfl * k.volume[c] / (conv + 2.0 * d * s2 / k.volume[c]);
                        least = std::min(least, k.dt[c]);
                    }
                }
                return least;
            });
        }
        return best;
    }

    double step(const ViscousMarchSettings& s, double& change) {
        const bool second = step_ >= s.first_order_steps;
        const double ramp =
            std::fmin(1.0, 0.1 + 0.9 * static_cast<double>(step_) /
                                     static_cast<double>(s.ramp_steps));
        evaluate();
        double dt = time_steps(s.cfl * ramp);
        bool last = false;
        if (!s.local_dt) {
            last = dt >= s.t_end - time_;
            dt = last ? s.t_end - time_ : dt;
            for (Block& k : blocks_) {
                std::fill(k.dt.begin(), k.dt.end(), dt);
            }
        }
        for (std::size_t b = 0; b < blocks_.size(); ++b) {
            blocks_[b].cons0 = euler_.state(b);
        }
        try {
            euler_.residual(false, second);
            for (std::size_t b = 0; b < blocks_.size(); ++b) {
                Block& k = blocks_[b];
                std::vector<double>& u = euler_.state(b);
                const std::vector<double>& r = euler_.rate(b);
                par::items(u.size(), 1.5, [&](std::size_t c) {
                    u[c] = k.cons0[c] + k.dt[c % k.n] * (r[c] + k.visc[c]);
                });
            }
            euler_.residual(false, second);
            change = 0.0;
            for (std::size_t b = 0; b < blocks_.size(); ++b) {
                Block& k = blocks_[b];
                std::vector<double>& u = euler_.state(b);
                const std::vector<double>& r = euler_.rate(b);
                par::items(u.size(), 1.5, [&](std::size_t c) {
                    u[c] = 0.5 * k.cons0[c] +
                           0.5 * (u[c] + k.dt[c % k.n] * (r[c] + k.visc[c]));
                });
                for (std::size_t c = 0; c < k.n; ++c) {
                    change = std::max(change, std::fabs(u[c] - k.cons0[c]) / k.cons0[c]);
                }
            }
        } catch (const euler::NonPhysicalState& e) {
            for (std::size_t b = 0; b < blocks_.size(); ++b) {
                euler_.state(b) = blocks_[b].cons0;
            }
            throw euler::NonPhysicalState(std::string(e.what()) + " [viskoz adım " +
                                          std::to_string(step_) + "]");
        }
        if (cfg_.turbulent) {
            for (Block& k : blocks_) {
                par::items(k.n, 3.0, [&](std::size_t c) {
                    k.nt[c] += viscous::sa_point_implicit_delta(k.dt[c], k.nrate[c], k.diag[c]);
                });
            }
        }
        if (cfg_.sst) {
            for (Block& k : blocks_) {
                par::items(k.n, 6.0, [&](std::size_t c) {
                    k.tk[c] = viscous::sst_positive_update(
                        k.tk[c], viscous::sa_point_implicit_delta(k.dt[c], k.krate[c], k.dk[c]), 0.0);
                    k.tw[c] = viscous::sst_positive_update(
                        k.tw[c], viscous::sa_point_implicit_delta(k.dt[c], k.wrate[c], k.dw[c]),
                        viscous::kOmegaStepFloor);
                });
            }
        }
        if (!s.local_dt) {
            if (time_ >= s.average_from) {
                accumulate(dt);
            }
            time_ = last ? s.t_end : time_ + dt;
        }
        ++step_;
        return dt;
    }

    // Adım BAŞINDAKİ ilkeller, ağırlık Δt.
    void accumulate(double dt) {
        for (Block& k : blocks_) {
            const std::size_t n = k.n;
            par::items(n, 8.0, [&](std::size_t c) {
                const double uz = k.q[c], ur = k.q[n + c], rho = k.q[4 * n + c];
                const double rt = k.p[c] / rho;
                const double f[kViscMeanFields] = {
                    rho, uz, ur, k.p[c], std::sqrt((uz * uz + ur * ur) / (jet_.gamma * rt)), rt,
                    k.mut[c], k.q[(cfg_.sst ? 5 : 3) * n + c]};
                for (std::size_t v = 0; v < kViscMeanFields; ++v) {
                    k.mean[v * n + c] += dt * f[v];
                }
            });
        }
        mean_weight_ += dt;
    }

    MultiBlockEuler euler_;
    mb::MultiBlockDomain dom_;
    JetConfig jet_;
    ViscousJetConfig cfg_;
    std::size_t nq_, ng_;  // taşınan alan ve gradyan sayısı (kurucuda, sabit)
    mb::GhostStore ghost_q_, ghost_g_;
    std::vector<Block> blocks_;
    std::vector<const double*> q_ptr_;
    double nu_ambient_ = 0.0;
    double time_ = 0.0;
    long step_ = 0;
    double mean_weight_ = 0.0;
    bool ready_ = false;
};

}  // namespace hrma::native::solver
