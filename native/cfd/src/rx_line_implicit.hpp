// rx_line_implicit.hpp — radyal satır örtük sözde zaman adımı (kararlı kip).
//
// NEDEN: duvara yapışık hücre 8 µm'dir; açık adım onun ses ve difüzyon süresiyle
// sınırlıdır, sınır tabaka ise milisaniyelerde dolar (ÖLÇÜLDÜ, A20: örnek port
// 23 800 açık adımda öğe açığı −%45). Radyal yön ve kimya birlikte örtük olunca
// sınır kalkar; eksenel yön satır satır Gauss–Seidel süpürmesiyle çözülür (akış
// yönünde yürüyen sınır tabaka için doğal sıra).
//
// SİSTEM. Bilinmeyenler ΔQ = (Δp, Δu_z, Δu_r, ΔT, ΔY_s). Satırlar, hücrenin
// donmuş (u, H, h_s, Y) değerleriyle birleştirilmiş korunum denklemleridir (V ile
// çarpılmış; sağ taraf GERÇEK, ikinci mertebe kalıntı):
//   süreklilik  [1/U_r² + 1/(c_pT)]Δp − (ρ/T)ΔT − (ρ/R)ΣR_sΔY_s      = Δτ R_ρ
//   momentum    ρ Δu                                                = Δτ (R_m − u R_ρ)
//   ısı         ρc_p ΔT − Δp        = Δτ [R_E − H R_ρ − u·(R_m − uR_ρ) − Σh_s(R_s − Y_sR_ρ + ẇ_s)]
//   tür         ρ ΔY_s                                              = Δτ (R_s − Y_s R_ρ + ẇ_s)
// Sol taraftaki ilk terimler rx_precond.hpp'deki Γ'dır; −∂(sağ taraf)/∂Q eklenir.
// Sağ taraf R = 0 iken sıfırdır ve matris ona dokunmaz: KARARLI KÖK AÇIK ŞEMAYLA
// AYNIDIR (S1 sınaması), matrisin doğruluğu yalnız hızı belirler.
//
// YÜZ TÜREVLERİ birinci mertebe akınındır (hücre değerleriyle AUSM⁺-up; δṁ ve δp_f
// sayısal türevle, taşınan büyüklükler üst akımla, difüzyon ince tabaka
// yaklaşımıyla). İhmal edilenler: tür akılarının entalpi taşınımı, yoğunluğun
// bileşimle değişmesi yüz akısında, viskoz iş, köşegen gradyanlar.
//
// KİMYA: ∂ẇ/∂Y ve ∂ẇ/∂T (sabit p) hücre köşegeninde tam yoğundur.
//
// ÇÖZÜM: her i satırında blok Thomas (n = 4 + ns; yatayda satır ölçekli, kısmi
// pivotlu LU). Komşu blok (4 yoğun akış sütunu + tür köşegeni) biçimindedir; bu
// yüzden eleme n³ değil n²·5 işlemdir. Çarpanlar birkaç adım saklanabilir.
// Satır çarpanları iş parçacıklarında bağımsızdır, süpürme seridir: sonuç iş
// parçacığı sayısından bağımsızdır.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <stdexcept>
#include <vector>

#include "fpe.hpp"
#include "rx_precond.hpp"
#include "rx_residual.hpp"
#include "rx_state.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::rx {

// Satır-öncelikli yoğun LU (kısmi pivot, bütün satır değişimi).
inline bool block_factor(double* a, std::size_t n, int* pivot) noexcept {
    for (std::size_t k = 0; k < n; ++k) {
        std::size_t p = k;
        double best = std::fabs(a[k * n + k]);
        for (std::size_t i = k + 1; i < n; ++i) {
            const double v = std::fabs(a[i * n + k]);
            if (v > best) {
                best = v;
                p = i;
            }
        }
        if (!(best > 0.0) || !std::isfinite(best)) return false;
        pivot[k] = static_cast<int>(p);
        if (p != k) {
            for (std::size_t j = 0; j < n; ++j) std::swap(a[k * n + j], a[p * n + j]);
        }
        const double inv = 1.0 / a[k * n + k];
        const double* const top = a + k * n;
        for (std::size_t i = k + 1; i < n; ++i) {
            double* const row = a + i * n;
            const double l = row[k] * inv;
            row[k] = l;
            if (l == 0.0) continue;
            for (std::size_t j = k + 1; j < n; ++j) row[j] -= l * top[j];
        }
    }
    return true;
}

// A X = B; B satır-öncelikli (n, m), yerinde.
inline void block_solve(const double* a, std::size_t n, const int* pivot, double* b,
                        std::size_t m) noexcept {
    for (std::size_t k = 0; k < n; ++k) {
        const auto p = static_cast<std::size_t>(pivot[k]);
        if (p == k) continue;
        for (std::size_t j = 0; j < m; ++j) std::swap(b[k * m + j], b[p * m + j]);
    }
    for (std::size_t i = 1; i < n; ++i) {
        double* const x = b + i * m;
        for (std::size_t k = 0; k < i; ++k) {
            const double l = a[i * n + k];
            if (l == 0.0) continue;
            const double* const y = b + k * m;
            for (std::size_t j = 0; j < m; ++j) x[j] -= l * y[j];
        }
    }
    for (std::size_t i = n; i-- > 0;) {
        double* const x = b + i * m;
        for (std::size_t k = i + 1; k < n; ++k) {
            const double u = a[i * n + k];
            if (u == 0.0) continue;
            const double* const y = b + k * m;
            for (std::size_t j = 0; j < m; ++j) x[j] -= u * y[j];
        }
        const double inv = 1.0 / a[i * n + i];
        for (std::size_t j = 0; j < m; ++j) x[j] *= inv;
    }
}

template <class Gas>
class LineImplicit {
public:
    static constexpr std::size_t kFlow = 4;                          // p, u_z, u_r, T
    static constexpr std::size_t kMaxN = kFlow + kMaxSpecies;

    explicit LineImplicit(RxCore<Gas>& core)
        : core_(core), ns_(core.ns()), n_(kFlow + core.ns()), nj_(core.nj()), ni_(core.ni()) {
        const std::size_t cells = ni_ * nj_;
        diag_.assign(cells * n_ * n_, 0.0);
        upper_.assign(cells * n_ * n_, 0.0);
        scale_.assign(cells * n_, 1.0);
        pivot_.assign(cells * n_, 0);
        for (auto& side : side_) side.assign(cells * link(), 0.0);
        delta_.assign(cells * n_, 0.0);
        right_.assign(cells * n_, 0.0);
        prop_.assign(cells * (3 + ns_), 0.0);
    }

    std::size_t size() const noexcept { return n_; }
    const double* delta(std::size_t c) const noexcept { return delta_.data() + c * n_; }
    double* right(std::size_t c) noexcept { return right_.data() + c * n_; }
    double* diagonal(std::size_t c) noexcept { return diag_.data() + c * n_ * n_; }

    // Δτ = CFL / [½ Σ_eksenel yüz λ S / V]; radyal yön örtük olduğu için sınıra
    // girmez. Tek eksenel hücre boyu olmayan yönde (S = 0) λ/√V kullanılmaz: i
    // yüzlerinin alanı her zaman pozitiftir (hacim denetimi kurucudadır).
    void pseudo_dt(double cfl, bool precondition, double u_pre, std::vector<double>& dt,
                   std::vector<double>& ur2) const {
        core_.workers_.run(ni_ * nj_, [&](std::size_t from, std::size_t to, int) {
            for (std::size_t c = from; c < to; ++c) {
                const std::size_t i = c / nj_, j = c % nj_;
                const CellPrim& w = core_.cell(i, j);
                const double a2 = w.gamma * w.p / w.rho;
                ur2[c] = reference_speed2(w.uz * w.uz + w.ur * w.ur, a2, u_pre, precondition);
                double wave = 0.0;
                for (std::size_t k = 0; k < 2; ++k) {
                    const auto& f = core_.faces_i_[(i + k) * nj_ + j];
                    wave += 0.5 * f.area *
                            pseudo_speed(w.uz * f.nz + w.ur * f.nr, a2, ur2[c], core_.cfg_.u_ref);
                }
                dt[c] = cfl * core_.volume_[c] / wave;
            }
        });
    }

    // Hücre köşegenleri (zaman terimi + yüzler + kaynaklar), komşu bağları.
    // chem(c, D, V): kimya türevini hücre bloğuna ekler.
    template <class Chem>
    void assemble(const std::vector<double>& dt, const std::vector<double>& ur2, const Chem& chem) {
        core_.workers_.run(ni_ * nj_, [&](std::size_t from, std::size_t to, int) {
            for (std::size_t c = from; c < to; ++c) properties(c);
        });
        core_.workers_.run(ni_, [&](std::size_t from, std::size_t to, int part) {
            for (std::size_t i = from; i < to; ++i) {
                for (std::size_t j = 0; j < nj_; ++j) assemble_cell(i, j, dt, ur2, chem, part);
            }
        });
    }

    // Her satırın blok Thomas çarpanları. false: tekil blok (satır i).
    void factor() {
        core_.workers_.run(ni_, [&](std::size_t from, std::size_t to, int) {
            for (std::size_t i = from; i < to; ++i) factor_line(i);
        });
    }

    // right_ → delta_: ileri + geri satır süpürmeleri (sıra sabittir).
    void solve(std::size_t sweeps) {
        std::fill(delta_.begin(), delta_.end(), 0.0);
        for (std::size_t s = 0; s < sweeps; ++s) {
            for (std::size_t k = 0; k < ni_; ++k) solve_line(s % 2 == 0 ? k : ni_ - 1 - k);
        }
    }

    // Sınama: hücre bloğu ve komşu bağları (kurulmuş, çarpanlanmamış).
    void link_block(std::size_t c, int side, double* out) const {  // (n, n)
        const double* const l = side_[side].data() + c * link();
        for (std::size_t r = 0; r < n_; ++r) {
            for (std::size_t q = 0; q < n_; ++q) out[r * n_ + q] = q < kFlow ? l[r * kFlow + q] : 0.0;
            if (r >= kFlow) out[r * n_ + r] = l[n_ * kFlow + r - kFlow];
        }
    }

private:
    using Face = typename RxCore<Gas>::Face;
    // Bir yüzün doğrusallaştırması (alanla çarpılmış). dm, dp: ∂/∂(p, u_n, T).
    struct FaceLin {
        double m = 0.0, dm[2][3] = {}, dp[2][2] = {};
        double nz = 0.0, nr = 0.0;
        double k = 0.0;           // S/d; difüzyon iletkenliklerinin ortak çarpanı
        double mu = 0.0, lam = 0.0;
        const double* D[2] = {nullptr, nullptr};  // iki yanın ρD_s + μ_t/Sc_t'si
    };
    std::size_t link() const noexcept { return n_ * kFlow + ns_; }

    // μ_eff, λ_eff, c_p, ρD_s + μ_t/Sc_t (hücre merkezinde).
    void properties(std::size_t c) {
        const CellPrim& w = core_.cell(c / nj_, c % nj_);
        const double* y = core_.cell_y(c / nj_, c % nj_);
        double* q = prop_.data() + c * (3 + ns_);
        q[2] = core_.gas_->cp(w.T, y);
        if (!core_.cfg_.viscous) return;
        double D[kMaxSpecies];
        core_.gas_->transport(w.T, w.p, y, q[0], q[1], D);
        const double mt = core_.mu_t_[c];
        q[0] += mt;
        q[1] += mt * q[2] / core_.cfg_.turb.Pr_t;
        for (std::size_t s = 0; s < ns_; ++s) q[3 + s] = w.rho * D[s] + mt / core_.cfg_.turb.Sc_t;
    }

    // Birinci mertebe AUSM⁺-up'ın kütle akısı ve basıncı (alanla çarpılmış).
    void flux_at(const CellPrim& l, const CellPrim& r, const Face& f, double& m, double& p) const {
        const FaceSide a{l.rho, l.uz * f.nz + l.ur * f.nr, 0.0, l.p, l.gamma};
        const FaceSide b{r.rho, r.uz * f.nz + r.ur * f.nr, 0.0, r.p, r.gamma};
        const AusmFace q = ausm_up_face(a, b, core_.cfg_.u_ref);
        m = q.mach * q.a * (q.mach >= 0.0 ? l.rho : r.rho) * f.area;
        p = q.p * f.area;
    }
    // v = 0: p, 1: u_n, 2: T; yoğunluk hâl denkleminden.
    static CellPrim nudged(CellPrim w, int v, double h, const Face& f) noexcept {
        if (v == 0) {
            w.rho *= (w.p + h) / w.p;
            w.p += h;
        } else if (v == 1) {
            w.uz += h * f.nz;
            w.ur += h * f.nr;
        } else {
            w.rho *= w.T / (w.T + h);
            w.T += h;
        }
        return w;
    }
    double step_of(const CellPrim& w, int v) const noexcept {
        if (v == 0) return 1e-6 * w.p;
        return v == 1 ? 1e-4 * core_.cfg_.u_ref : 1e-6 * w.T;
    }
    void differentiate(const CellPrim& l, const CellPrim& r, const Face& f, FaceLin& out) const {
        double m0, p0, m1, p1;
        flux_at(l, r, f, m0, p0);
        for (int side = 0; side < 2; ++side) {
            for (int v = 0; v < 3; ++v) {
                const CellPrim& w = side == 0 ? l : r;
                const double h = step_of(w, v);
                const CellPrim q = nudged(w, v, h, f);
                side == 0 ? flux_at(q, r, f, m1, p1) : flux_at(l, q, f, m1, p1);
                out.dm[side][v] = (m1 - m0) / h;
                if (v < 2) out.dp[side][v] = (p1 - p0) / h;
            }
        }
    }
    // Yansıtan yüz: ṁ = 0; p_f yalnız hücrenin. out.dp[0]: ∂p_f/∂(p, u_n).
    // toward: +1, duvar hücrenin +n yanında; −1, −n yanında (eksen, enjektör yüzü).
    void reflect(const CellPrim& w, const Face& f, double toward, double shift, FaceLin& out) const {
        const auto wall_p = [&](const CellPrim& q) {
            const double un = toward * (q.uz * f.nz + q.ur * f.nr) + shift;
            const FaceSide in{q.rho, un, 0.0, q.p, q.gamma}, mirror{q.rho, -un, 0.0, q.p, q.gamma};
            return ausm_up_face(in, mirror, core_.cfg_.u_ref).p * f.area;
        };
        const double p0 = wall_p(w);
        for (int v = 0; v < 2; ++v) {
            const double h = step_of(w, v);
            out.dp[0][v] = (wall_p(nudged(w, v, h, f)) - p0) / h;
        }
    }

    // Hücrenin bir yüzden aldığı katkı. outward = +1: hücre yüzün solunda. nb
    // (komşu bağı, link() uzunlukta) boşsa komşu sabittir (sınır).
    void add_face(std::size_t c, const FaceLin& f, double outward, const CellPrim* other,
                  const double* other_y, double* D, double* nb) const {
        const CellPrim& w = core_.cell(c / nj_, c % nj_);
        const double* y = core_.cell_y(c / nj_, c % nj_);
        const double cp = prop_[c * (3 + ns_) + 2];
        const int self = outward > 0.0 ? 0 : 1;
        const double inflow = std::max(0.0, -outward * f.m);
        double jump[kMaxN] = {};
        if (inflow > 0.0 && other != nullptr) {
            jump[1] = other->uz - w.uz;
            jump[2] = other->ur - w.ur;
            jump[3] = cp * (other->T - w.T);
            for (std::size_t s = 0; s < ns_; ++s) jump[kFlow + s] = other_y[s] - y[s];
        }
        const double normal = w.uz * f.nz + w.ur * f.nr;
        for (int pass = 0; pass < 2; ++pass) {   // 0: hücrenin, 1: komşunun sütunları
            if (pass == 1 && nb == nullptr) break;
            const int side = pass == 0 ? self : 1 - self;
            const double dm[4] = {f.dm[side][0], f.dm[side][1] * f.nz, f.dm[side][1] * f.nr,
                                  f.dm[side][2]};
            const double dp[4] = {f.dp[side][0], f.dp[side][1] * f.nz, f.dp[side][1] * f.nr, 0.0};
            const std::size_t stride = pass == 0 ? n_ : kFlow;
            double* const M = pass == 0 ? D : nb;
            for (std::size_t q = 0; q < kFlow; ++q) {
                M[q] += outward * dm[q];
                M[stride + q] += outward * (jump[1] * dm[q] + f.nz * dp[q]);
                M[2 * stride + q] += outward * (jump[2] * dm[q] + f.nr * dp[q]);
                M[3 * stride + q] += outward * (jump[3] * dm[q] - normal * dp[q]);
            }
            for (std::size_t s = 0; s < ns_; ++s) {
                const double v = outward * jump[kFlow + s];
                if (v == 0.0) continue;
                for (std::size_t q = 0; q < kFlow; ++q) M[(kFlow + s) * stride + q] += v * dm[q];
            }
            const double sign = pass == 0 ? 1.0 : -1.0;
            const double mu = f.k * f.mu, third = mu / 3.0;
            M[stride + 1] += sign * (inflow + mu + third * f.nz * f.nz);
            M[stride + 2] += sign * third * f.nz * f.nr;
            M[2 * stride + 1] += sign * third * f.nz * f.nr;
            M[2 * stride + 2] += sign * (inflow + mu + third * f.nr * f.nr);
            M[3 * stride + 3] += sign * (inflow * cp + f.k * f.lam);
            for (std::size_t s = 0; s < ns_; ++s) {
                const double g = f.D[0] == nullptr ? 0.0 : 0.5 * f.k * (f.D[0][s] + f.D[1][s]);
                const double v = sign * (inflow + g);
                if (pass == 0) D[(kFlow + s) * n_ + kFlow + s] += v;
                else nb[n_ * kFlow + s] += v;
            }
        }
    }

    // İç yüz: iki hücrenin arasında (a sol, b sağ).
    void interior(std::size_t a, std::size_t b, const Face& f, double mass, FaceLin& out) const {
        out.nz = f.nz;
        out.nr = f.nr;
        out.m = mass;
        differentiate(core_.cell(a / nj_, a % nj_), core_.cell(b / nj_, b % nj_), f, out);
        if (!core_.cfg_.viscous) return;
        const double d = f.geo.dz * f.nz + f.geo.dr * f.nr;
        out.k = f.area / d;
        const double *qa = prop_.data() + a * (3 + ns_), *qb = prop_.data() + b * (3 + ns_);
        out.mu = 0.5 * (qa[0] + qb[0]);
        out.lam = 0.5 * (qa[1] + qb[1]);
        out.D[0] = qa + 3;
        out.D[1] = qb + 3;
    }

    // Sınır yüzü: yalnız hücrenin kendi sütunları. outward > 0: çıkış yanı.
    void boundary_i(std::size_t c, bool inlet, const Face& f, double mass, double* D) const {
        const std::size_t j = c % nj_;
        const CellPrim& w = core_.cell(c / nj_, j);
        FaceLin q;
        q.nz = f.nz;
        q.nr = f.nr;
        const double outward = inlet ? -1.0 : 1.0;
        const bool wall = inlet ? (core_.in_.kind == InletKind::kWall || core_.plate(j))
                                : core_.out_.kind == OutletKind::kWall;
        const bool fixed_mass = inlet ? core_.in_.kind == InletKind::kMassFlux
                                      : core_.out_.kind == OutletKind::kMassFlux;
        const std::size_t self = inlet ? 1 : 0;
        if (wall) {
            reflect(w, f, outward, 0.0, q);
            if (self == 1) std::swap(q.dp[0], q.dp[1]);
        } else if (fixed_mass) {   // ṁ verilir, p içeriden
            q.m = mass;
            q.dp[self][0] = f.area;
        } else {
            const CellPrim& g = core_.at(inlet ? 1 : ni_ + 2, j + 2);
            inlet ? differentiate(g, w, f, q) : differentiate(w, g, f, q);
            q.m = mass;
            // İçeriden alınan hayalet değerleri hücreyle birlikte oynar.
            const bool follows = inlet ? core_.in_.kind == InletKind::kExtrapolate : true;
            const bool pressure = inlet || core_.out_.kind == OutletKind::kExtrapolate;
            if (follows) {
                for (int v = pressure ? 0 : 1; v < 3; ++v) {
                    q.dm[self][v] += q.dm[1 - self][v];
                    if (v < 2) q.dp[self][v] += q.dp[1 - self][v];
                }
            }
        }
        add_face(c, q, outward, nullptr, nullptr, D, nullptr);
    }

    void wall_face(std::size_t i, double mass, double* D) const {
        const std::size_t c = i * nj_ + nj_ - 1;
        const CellPrim& w = core_.cell(i, nj_ - 1);
        const Face& f = core_.faces_j_[i * (nj_ + 1) + nj_];
        const WallSpec& spec = core_.wall_;
        FaceLin q;
        q.nz = f.nz;
        q.nr = f.nr;
        if (spec.open) {
            const double un = w.uz * f.nz + w.ur * f.nr;
            q.dm[0][0] = un * w.rho / w.p * f.area;
            q.dm[0][1] = w.rho * f.area;
            q.dm[0][2] = -un * w.rho / w.T * f.area;
            q.dp[0][0] = (1.0 - spec.relax) * f.area;
            q.m = 0.0;
        } else {
            reflect(w, f, 1.0, core_.wall_out_[i].v_w, q);
            q.m = mass;                    // üfleme (−): içeri akan, sabit durumlu
            if (core_.cfg_.viscous && spec.noslip) {
                const double* const at = prop_.data() + c * (3 + ns_);
                const double mt = core_.mu_t_[c];
                q.k = f.area / (f.geo.dz * f.nz + f.geo.dr * f.nr);
                q.mu = at[0] - mt;         // duvarda μ_t = 0
                q.lam = spec.isothermal || spec.blowing
                            ? at[1] - mt * at[2] / core_.cfg_.turb.Pr_t : 0.0;
            }
        }
        add_face(c, q, 1.0, nullptr, nullptr, D, nullptr);
    }

    template <class Chem>
    void assemble_cell(std::size_t i, std::size_t j, const std::vector<double>& dt,
                       const std::vector<double>& ur2, const Chem& chem, int part) {
        const std::size_t c = i * nj_ + j, nf = core_.nv_ + 1;
        const CellPrim& w = core_.cell(i, j);
        const double* y = core_.cell_y(i, j);
        const double V = core_.volume_[c], cp = prop_[c * (3 + ns_) + 2];
        double* const D = diag_.data() + c * n_ * n_;
        std::fill(D, D + n_ * n_, 0.0);
        for (auto& side : side_) std::fill_n(side.data() + c * link(), link(), 0.0);
        const double R = core_.gas_->gas_constant(y), g = V / dt[c];
        D[0] = g * (1.0 / ur2[c] + 1.0 / (cp * w.T));
        D[3] = -g * w.rho / w.T;
        for (std::size_t s = 0; s < ns_; ++s) {
            D[kFlow + s] = -g * w.rho / R * core_.species_R_[s];
            D[(kFlow + s) * n_ + kFlow + s] = g * w.rho;
        }
        D[n_ + 1] = D[2 * n_ + 2] = g * w.rho;
        D[3 * n_ + 3] = g * w.rho * cp;
        D[3 * n_] = -g;
        // Eksenel simetri: p 2πA ve çember gerilmesi (4/3 μ u_r/r).
        const double hoop = kTwoPi * core_.planar_[c];
        D[2 * n_] -= hoop;
        D[3 * n_] += w.ur * hoop;
        if (core_.cfg_.viscous && hoop > 0.0) {
            D[2 * n_ + 2] += 4.0 / 3.0 * prop_[c * (3 + ns_)] / core_.rc_[c] * hoop;
        }
        const auto mass_i = [&](std::size_t f) { return core_.flux_i_[f * nf]; };
        const auto mass_j = [&](std::size_t f) { return core_.flux_j_[f * nf]; };
        const auto link_of = [&](int side) { return side_[side].data() + c * link(); };
        const auto couple = [&](std::size_t nb, const Face& f, double mass, double outward, int side) {
            FaceLin q;
            outward > 0.0 ? interior(c, nb, f, mass, q) : interior(nb, c, f, mass, q);
            add_face(c, q, outward, &core_.cell(nb / nj_, nb % nj_),
                     core_.cell_y(nb / nj_, nb % nj_), D, link_of(side));
        };
        const Face& west = core_.faces_i_[c];
        const Face& east = core_.faces_i_[c + nj_];
        if (i > 0) couple(c - nj_, west, mass_i(c), -1.0, 0);
        else boundary_i(c, true, west, mass_i(c), D);
        if (i + 1 < ni_) couple(c + nj_, east, mass_i(c + nj_), 1.0, 1);
        else boundary_i(c, false, east, mass_i(c + nj_), D);
        const std::size_t fj = i * (nj_ + 1) + j;
        const Face& south = core_.faces_j_[fj];
        if (j > 0) {
            couple(c - 1, south, mass_j(fj), -1.0, 2);
        } else if (south.area > 0.0) {   // simetri yüzü
            FaceLin q;
            q.nz = south.nz;
            q.nr = south.nr;
            reflect(w, south, -1.0, 0.0, q);
            std::swap(q.dp[0], q.dp[1]);
            add_face(c, q, -1.0, nullptr, nullptr, D, nullptr);
        }
        if (j + 1 < nj_) couple(c + 1, core_.faces_j_[fj + 1], mass_j(fj + 1), 1.0, 3);
        else wall_face(i, mass_j(fj + 1), D);
        chem(c, D, V, part);
    }

    void factor_line(std::size_t i) {
        for (std::size_t j = 0; j < nj_; ++j) {
            const std::size_t c = i * nj_ + j;
            double* const D = diag_.data() + c * n_ * n_;
            double* const E = upper_.data() + c * n_ * n_;
            if (j > 0) {                       // D −= L (D'⁻¹ U)_{j−1}
                const double* const L = side_[2].data() + c * link();
                const double* const P = E - n_ * n_;
                for (std::size_t r = 0; r < n_; ++r) {
                    double* const row = D + r * n_;
                    const auto axpy = [&](double v, const double* p) {
                        if (v == 0.0) return;
                        for (std::size_t q = 0; q < n_; ++q) row[q] -= v * p[q];
                    };
                    for (std::size_t q = 0; q < kFlow; ++q) axpy(L[r * kFlow + q], P + q * n_);
                    if (r >= kFlow) axpy(L[n_ * kFlow + r - kFlow], P + r * n_);
                }
            }
            double* const s = scale_.data() + c * n_;
            for (std::size_t r = 0; r < n_; ++r) {
                double big = 0.0;
                for (std::size_t q = 0; q < n_; ++q) big = std::max(big, std::fabs(D[r * n_ + q]) * unit(c, q));
                if (!(big > 0.0) || !std::isfinite(big)) throw_singular(i, j);
                s[r] = 1.0 / big;
                for (std::size_t q = 0; q < n_; ++q) D[r * n_ + q] *= s[r];
            }
            if (!block_factor(D, n_, pivot_.data() + c * n_)) throw_singular(i, j);
            std::fill(E, E + n_ * n_, 0.0);
            if (j + 1 == nj_) continue;
            const double* const U = side_[3].data() + c * link();
            for (std::size_t r = 0; r < n_; ++r) {
                for (std::size_t q = 0; q < kFlow; ++q) E[r * n_ + q] = s[r] * U[r * kFlow + q];
                if (r >= kFlow) E[r * n_ + r] = s[r] * U[n_ * kFlow + r - kFlow];
            }
            block_solve(D, n_, pivot_.data() + c * n_, E, n_);
        }
    }
    // Pivot seçimi için bilinmeyenlerin doğal büyüklüğü.
    double unit(std::size_t c, std::size_t q) const noexcept {
        const CellPrim& w = core_.cell(c / nj_, c % nj_);
        if (q == 0) return w.rho * core_.cfg_.u_ref * core_.cfg_.u_ref;
        if (q == 3) return w.T;
        return q < kFlow ? core_.cfg_.u_ref : 1.0;
    }
    [[noreturn]] static void throw_singular(std::size_t i, std::size_t j) {
        throw NonPhysicalState("HRMA yanmalı akış: satır örtük blok tekil (i=" +
                               std::to_string(i) + ", j=" + std::to_string(j) + ")");
    }

    // b −= bağ · Δ_komşu
    void subtract(const double* l, const double* x, double* b) const noexcept {
        for (std::size_t r = 0; r < n_; ++r) {
            double v = 0.0;
            for (std::size_t q = 0; q < kFlow; ++q) v += l[r * kFlow + q] * x[q];
            if (r >= kFlow) v += l[n_ * kFlow + r - kFlow] * x[r];
            b[r] -= v;
        }
    }

    void solve_line(std::size_t i) {
        for (std::size_t j = 0; j < nj_; ++j) {
            const std::size_t c = i * nj_ + j;
            double* const x = delta_.data() + c * n_;
            for (std::size_t r = 0; r < n_; ++r) x[r] = right_[c * n_ + r];
            if (i > 0) subtract(side_[0].data() + c * link(), delta_.data() + (c - nj_) * n_, x);
            if (i + 1 < ni_) subtract(side_[1].data() + c * link(), delta_.data() + (c + nj_) * n_, x);
            if (j > 0) subtract(side_[2].data() + c * link(), x - n_, x);
            const double* const s = scale_.data() + c * n_;
            for (std::size_t r = 0; r < n_; ++r) x[r] *= s[r];
            block_solve(diag_.data() + c * n_ * n_, n_, pivot_.data() + c * n_, x, 1);
        }
        for (std::size_t j = nj_ - 1; j-- > 0;) {
            const std::size_t c = i * nj_ + j;
            double* const x = delta_.data() + c * n_;
            const double* const up = x + n_;
            const double* const E = upper_.data() + c * n_ * n_;
            for (std::size_t r = 0; r < n_; ++r) {
                double v = 0.0;
                for (std::size_t q = 0; q < n_; ++q) v += E[r * n_ + q] * up[q];
                x[r] -= v;
            }
        }
    }

    RxCore<Gas>& core_;
    std::size_t ns_, n_, nj_, ni_;
    std::vector<double> diag_, upper_, scale_, delta_, right_, prop_;
    std::vector<double> side_[4];   // komşu bağları: i−1, i+1, j−1, j+1
    std::vector<int> pivot_;
};

}  // namespace hrma::native::rx
