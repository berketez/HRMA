// sst_transport.hpp — Menter SST-2003m'in 2B eksenel simetrik TAŞINIMI: k ve ω
// için taşınım, difüzyon, duvar koşulu, satır örtük adım (3.1 A29 kulvarı).
// Kaynak terimleri sst.hpp'dedir; gradyan ve yüz geometrisi gradients.hpp'den.
//
// ÇÖZÜLEN DENKLEM (NASA TMR, https://tmbwg.github.io/turbmodels/sst.html,
// SST-2003m; 23 Ara 2026'da okundu):
//   ∂(ρk)/∂t + ∇·(ρuk) = P̃ − β*ρωk + ∇·[(μ + σ_k μ_t)∇k]
//   ∂(ρω)/∂t + ∇·(ρuω) = (γρ/μ_t)P̃ − βρω² + ∇·[(μ + σ_ω μ_t)∇ω]
//                        + 2(1−F1)ρσ_ω2/ω ∇k·∇ω
// Kalıntı birimi: k için kg/(m·s³), ω için kg/(m³·s²).
//
// DUVAR: k = 0; ω_w = 10·6ν_w/(β1 Δd1²), Δd1 = ilk hücre merkezinin duvara dik
// uzaklığı (Menter, AIAA J. 32(8), 1994, s. 1598-1605; metni OKUNMADI, bağıntı
// TMR sst.html'den). Değer duvar YÜZÜNE Dirichlet olarak konur, akı merkez–yüz
// kompakt farkıdır: ω ~ 1/d² tekil olduğundan üç nokta türevi kullanılmaz.
// EKSEN: ∂k/∂n = ∂ω/∂n = 0. ÇIKIŞ: dışdeğerleme. GİRİŞ: verilen k, ω.
//
// AYRIKLAŞTIRMA SA'nınkiyle aynıdır (sa_neg.hpp): hücre gradyanı Green–Gauss,
// yüz gradyanı düzeltilmiş ortalama, taşınım birinci mertebe yukarı akış ya da
// minmod'lu ikinci mertebe. İki bilinçli ayrılma:
//   * yüz Γ'sı komşu hücrelerin aritmetik ortalamasıdır (gradyanlı uzatma eksiye
//     düşebilir; ortalama Γ > 0'ı yapısal olarak korur), duvarda μ_w;
//   * muscl2'de uca komşu hücrenin eğimi sıfır değil, tek komşu farkıdır
//     (sıfır eğim o hücrede O(h) hata bırakır). Yüz değeri iki hücrenin
//     ortalaması olur, yani pozitiftir; akış yönündeki uç yüzünde eğim φ ile
//     sınırlanır (yüz değeri ≥ ½φ).
//
// POZİTİFLİK: alan kırpması YOK. Δφ < 0 ise, x = Δφ/φ ile,
//     φ⁺ = φ·[1 + x/(1 − x/(1 − θ))]   (x → 0'da φ + Δφ, x → −∞'da θφ)
// k için θ = 0 (φ²/(φ − Δφ)), ω için θ = 0,1: ω tek adımda en çok 10 kat düşer
// (sıfıra yaklaşan ω, μ_t = ρk/ω'yı patlatır). Δφ = 0 ise φ⁺ = φ: kararlı kök
// θ'ya bağlı değildir; bu bir adım sınırıdır, model sınırı değil.
#pragma once

#include <algorithm>
#include <cmath>
#include <limits>
#include <memory>
#include <string>
#include <utility>
#include <vector>

#include "fpe.hpp"
#include "gradients.hpp"
#include "line_implicit.hpp"
#include "par.hpp"
#include "sa_neg.hpp"
#include "sst.hpp"
#include "transport.hpp"
#include "viscous_flux.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::viscous {

/// S = √(2 S_ij S_ij), silindirik eksenel simetrik (çevresel S_θθ = u_r/r dahil).
inline double strain_invariant(double uz_z, double uz_r, double ur_z, double ur_r,
                               double hoop) noexcept {
    const double shear = uz_r + ur_z;
    return std::sqrt(2.0 * (uz_z * uz_z + ur_r * ur_r + hoop * hoop) + shear * shear);
}
inline void strain_magnitude(const Geometry& g, const VelocityGradients& v, ConstField ur,
                             Field out) noexcept {
    const std::vector<double>& r = g.r_centers();
    par::items(out.size(), 4.0, [&](Index c) {
        out[c] = strain_invariant(v.uz_z[c], v.uz_r[c], v.ur_z[c], v.ur_r[c], ur[c] / r[c]);
    });
}

/// ω'nın tek adımdaki en küçük oranı θ (algoritma sabiti, kökü değiştirmez).
constexpr double kOmegaStepFloor = 0.1;

/// Pozitif kalan güncelleme (başlıktaki açıklama). Önkoşul: φ ≥ 0, 0 ≤ θ < 1.
inline double sst_positive_update(double phi, double delta, double theta) noexcept {
    if (!(delta < 0.0)) {
        return phi + delta;
    }
    if (!(phi > 0.0)) {
        return 0.0;
    }
    // Pay ve paydadaki her terim ≥ 0'dır: φ + Δφ·(…) biçimi yuvarlamada −1e-17·φ
    // verebiliyor ve √k NaN oluyordu (ölçüldü, sıvı lüle).
    const double r = 1.0 / (1.0 - theta);
    return phi * ((phi - delta * (theta * r)) / (phi - delta * r));
}

struct SstInputs {
    ConsView u;
    GasTransport transport;
    double R = 0.0;
    ConstField k, omega;        // ni*nj; k ≥ 0 [m²/s²], ω > 0 [1/s]
    ConstField strain;          // ni*nj, S ≥ 0 (viskoz kalıntının gradyanlarından)
    ConstField wall_distance;   // ni*nj, > 0
    ConstField mass_flux_i;     // (ni+1)*nj, zorunlu
    ConstField mass_flux_j;     // ni*(nj+1), zorunlu
    ConstField inlet_k, inlet_omega;  // nj ya da ikisi de boş (dışdeğerleme)
    ConstField mu_wall;         // ni ya da boş → ilk hücrenin μ'sü
    ConstField wall_omega;      // ni ya da boş → sst_wall_omega(μ_w/ρ_1, Δd1)
    SaScheme scheme = SaScheme::upwind1;
    SweepControl sweeps;
    bool corrected = true;
};

/// Hepsi ni*nj. residual = convective + diffusive + üretim − yıkım (+ çapraz).
struct SstViews {
    Field residual_k, residual_w, convective_k, convective_w, diffusive_k, diffusive_w;
    Field production_k, destruction_k, production_w, destruction_w, cross_w;
    Field f1, mu_t, diag_k, diag_w;
};
inline constexpr Index kSstViews = 15;

struct SstWorkspace {
    explicit SstWorkspace(const Geometry& g)
        : grad(g), k_z(g.cells()), k_r(g.cells()), w_z(g.cells()), w_r(g.cells()),
          uz(g.cells()), ur(g.cells()), T(g.cells()), mu(g.cells()), gam_k(g.cells()),
          gam_w(g.cells()), vz(g.cells()), vr(g.cells()), zeros(g.ni(), 0.0), axis_k(g.ni()), axis_w(g.ni()),
          wall_mu(g.ni()), wall_w(g.ni()), rows(g.nj()),
          edge(2 * implicit::LineRelaxation::kMaxSweepParts * g.nj()) {}
    GradientWorkspace grad;
    std::vector<double> k_z, k_r, w_z, w_r, uz, ur, T, mu, gam_k, gam_w;
    std::vector<double> vz, vr;  // çapraz difüzyonun taşıma vektörü 2(1−F1)ρσ_ω2∇k/ω
    std::vector<double> zeros, axis_k, axis_w, wall_mu, wall_w;
    RowScratches rows;
    std::vector<double> edge;  // parça sınırlarının geçiş başındaki Δφ'si
};

/// −Σ_dışa ṁφ (hacim integrali). Uçlar: bc doluysa yüz değeri, boşsa hücre.
inline void sst_convective(const Geometry& g, ConstField phi, ConstField mfi, ConstField mfj,
                           const FaceBoundary& bc, SaScheme scheme, RowScratches& scratch,
                           Field out) noexcept {
    const Index ni = g.ni(), nj = g.nj();
    const bool hi_i = scheme == SaScheme::muscl2 && ni >= 3;
    const bool hi_j = scheme == SaScheme::muscl2 && nj >= 3;
    const auto slope = [&](bool on, Index p, Index n, Index c, Index step) noexcept {
        if (!on) {
            return 0.0;
        }
        if (p == 0) {
            return phi[c + step] - phi[c];
        }
        if (p == n - 1) {  // dış yüz φ + ½s: s ≥ −φ tutulur
            const double s = phi[c] - phi[c - step];
            return s < -phi[c] ? -phi[c] : s;
        }
        return sa_minmod(phi[c] - phi[c - step], phi[c + step] - phi[c]);
    };
    const auto flux_i = [&](Index k, Field f) {
        for (Index j = 0; j < nj; ++j) {
            const double m = mfi[k * nj + j];
            double v;
            if (m >= 0.0) {
                v = k == 0 ? (bc.i_lo.size() != 0 ? bc.i_lo[j] : phi[j])
                           : phi[(k - 1) * nj + j] +
                                 0.5 * slope(hi_i, k - 1, ni, (k - 1) * nj + j, nj);
            } else {
                v = k == ni ? (bc.i_hi.size() != 0 ? bc.i_hi[j] : phi[(ni - 1) * nj + j])
                            : phi[k * nj + j] - 0.5 * slope(hi_i, k, ni, k * nj + j, nj);
            }
            f[j] = m * v;
        }
    };
    const auto flux_j = [&](Index i, Field f) {
        for (Index j = 0; j <= nj; ++j) {
            const double m = mfj[i * (nj + 1) + j];
            const Index c = i * nj + j;
            double v;
            if (m >= 0.0) {
                v = j == 0 ? (bc.j_lo.size() != 0 ? bc.j_lo[i] : phi[c])
                           : phi[c - 1] + 0.5 * slope(hi_j, j - 1, nj, c - 1, 1);
            } else {
                v = j == nj ? (bc.j_hi.size() != 0 ? bc.j_hi[i] : phi[c - 1])
                            : phi[c] - 0.5 * slope(hi_j, j, nj, c, 1);
            }
            f[j] = m * v;
        }
    };
    par::rows(ni, 15.0 * static_cast<double>(nj), [&](const par::Range& part) {
        RowScratch& rows = scratch.local();
        Field lo = view(rows.a), hi = view(rows.b), row_j = view(rows.c);
        flux_i(part.lo, lo);
        for (Index i = part.lo; i < part.hi; ++i) {
            flux_i(i + 1, hi);
            flux_j(i, row_j);
            for (Index j = 0; j < nj; ++j) {
                out[i * nj + j] = -((hi[j] - lo[j]) + (row_j[j + 1] - row_j[j]));
            }
            std::swap(lo, hi);
        }
    }, kMinRowsPerPart);
}

/// Σ Γ∇φ·S (hacim integrali). Γ yüzde aritmetik ortalama, duvarda gam_wall.
inline void sst_diffusive(const Geometry& g, ConstField phi, ConstField gz, ConstField gr,
                          ConstField gam, ConstField gam_wall, const FaceBoundary& bc,
                          bool corrected, SstWorkspace& ws, Field out) noexcept {
    const Index ni = g.ni(), nj = g.nj();
    const auto row_i = [&](FaceRow& f, Index k) {
        face_values_i(g, phi, gz, gr, bc, k, view(f.uz));
        face_gradient_i(g, phi, gz, gr, view(f.uz), k, corrected, view(f.uz_z), view(f.uz_r));
        const Index a = (k == 0 ? 0 : k - 1) * nj, b = (k == ni ? ni - 1 : k) * nj;
        for (Index j = 0; j < nj; ++j) {
            const Index q = k * nj + j;
            f.fe[j] = 0.5 * (gam[a + j] + gam[b + j]) *
                      (f.uz_z[j] * g.fi.sz[q] + f.uz_r[j] * g.fi.sr[q]);
        }
    };
    const auto row_j = [&](FaceRow& f, Index i) {
        face_values_j(g, phi, gz, gr, bc, i, view(f.uz));
        face_gradient_j(g, phi, gz, gr, view(f.uz), i, corrected, view(f.uz_z), view(f.uz_r));
        f.fe[0] = 0.0;  // eksen: dönel alan sıfır
        for (Index j = 1; j <= nj; ++j) {
            const Index q = i * (nj + 1) + j, c = i * nj + j;
            const double m = j == nj ? gam_wall[i] : 0.5 * (gam[c - 1] + gam[c]);
            f.fe[j] = m * (f.uz_z[j] * g.fj.sz[q] + f.uz_r[j] * g.fj.sr[q]);
        }
    };
    par::rows(ni, 30.0 * static_cast<double>(nj), [&](const par::Range& part) {
        RowScratch& rows = ws.rows.local();
        FaceRow* lo = &rows.lo;
        FaceRow* hi = &rows.hi;
        FaceRow& jj = rows.jj;
        row_i(*lo, part.lo);
        for (Index i = part.lo; i < part.hi; ++i) {
            row_i(*hi, i + 1);
            row_j(jj, i);
            for (Index j = 0; j < nj; ++j) {
                out[i * nj + j] = (hi->fe[j] - lo->fe[j]) + (jj.fe[j + 1] - jj.fe[j]);
            }
            std::swap(lo, hi);
        }
    }, kMinRowsPerPart);
}

inline Status sst_residual(const Geometry& g, const SstInputs& in, SstWorkspace& ws,
                           const SstViews& out) noexcept {
    const Index ni = g.ni(), nj = g.nj(), n = g.cells();
    Field T = view(ws.T), mu = view(ws.mu);
    if (const Status s = primitives(g, in.u, in.transport.gamma, in.R, view(ws.uz), view(ws.ur), T);
        !s.ok()) {
        return s;
    }
    viscosity_field(in.transport, T, mu, n);
    for (Index c = 0; c < n; ++c) {
        if (!finite_bits(in.k[c]) || !finite_bits(in.omega[c]) || in.k[c] < 0.0 ||
            !(in.omega[c] > 0.0)) {
            return Status{Status::Code::bad_cell, "SST: k < 0 ya da ω ≤ 0 (ya da sonlu değil)",
                          c / nj, c % nj, in.k[c] < 0.0 ? in.k[c] : in.omega[c]};
        }
    }
    for (Index i = 0; i < ni; ++i) {
        const Index c = i * nj + nj - 1;
        ws.wall_mu[i] = in.mu_wall.size() != 0 ? in.mu_wall[i] : mu[c];
        ws.wall_w[i] = in.wall_omega.size() != 0
                           ? in.wall_omega[i]
                           : 10.0 * 6.0 * (ws.wall_mu[i] / in.u.rho[c]) /
                                 (sst::beta1 * g.wall_dist[i] * g.wall_dist[i]);
    }
    FaceBoundary bk, bw;
    bk.i_lo = in.inlet_k;
    bw.i_lo = in.inlet_omega;
    bk.j_hi = view(std::as_const(ws.zeros));
    bw.j_hi = view(std::as_const(ws.wall_w));
    Field kz = view(ws.k_z), kr = view(ws.k_r), wz = view(ws.w_z), wr = view(ws.w_r);
    gradient_with_neumann(g, in.k, bk, view(ws.axis_k), Field{}, kz, kr, ws.grad, in.sweeps);
    gradient_with_neumann(g, in.omega, bw, view(ws.axis_w), Field{}, wz, wr, ws.grad, in.sweeps);
    par::items(n, 60.0, [&](Index c) {
        const SstSource s = sst_source(SstPoint{in.u.rho[c], in.k[c], in.omega[c], mu[c],
                                                in.strain[c], kz[c] * wz[c] + kr[c] * wr[c],
                                                in.wall_distance[c]});
        ws.gam_k[c] = mu[c] + s.sigma_k * s.mu_t;
        ws.gam_w[c] = mu[c] + s.sigma_w * s.mu_t;
        const double q = (1.0 - s.f1) * 2.0 * in.u.rho[c] * sst::sigma_w2 / in.omega[c];
        ws.vz[c] = q * kz[c];
        ws.vr[c] = q * kr[c];
        out.production_k[c] = s.production_k;
        out.destruction_k[c] = s.destruction_k;
        out.production_w[c] = s.production_w;
        out.destruction_w[c] = s.destruction_w;
        out.cross_w[c] = s.cross_w;
        out.f1[c] = s.f1;
        out.mu_t[c] = s.mu_t;
        out.diag_k[c] = s.diag_k;
        out.diag_w[c] = s.diag_w;
    });
    sst_convective(g, in.k, in.mass_flux_i, in.mass_flux_j, bk, in.scheme, ws.rows,
                   out.convective_k);
    sst_convective(g, in.omega, in.mass_flux_i, in.mass_flux_j, bw, in.scheme, ws.rows,
                   out.convective_w);
    const ConstField mw = view(std::as_const(ws.wall_mu));
    sst_diffusive(g, in.k, kz, kr, view(std::as_const(ws.gam_k)), mw, bk, in.corrected, ws,
                  out.diffusive_k);
    sst_diffusive(g, in.omega, wz, wr, view(std::as_const(ws.gam_w)), mw, bw, in.corrected, ws,
                  out.diffusive_w);
    par::items(n, 5.0, [&](Index c) {
        const double v = g.volume[c];
        out.convective_k[c] = out.convective_k[c] / v;
        out.convective_w[c] = out.convective_w[c] / v;
        out.diffusive_k[c] = out.diffusive_k[c] / v;
        out.diffusive_w[c] = out.diffusive_w[c] / v;
        out.residual_k[c] = out.convective_k[c] + out.diffusive_k[c] +
                            (out.production_k[c] - out.destruction_k[c]);
        out.residual_w[c] = out.convective_w[c] + out.diffusive_w[c] +
                            (out.production_w[c] - out.destruction_w[c]) + out.cross_w[c];
    });
    return Status{};
}

/// Kalıntının ölçekli normu: hacim ağırlıklı ‖R‖ / ‖yıkım terimi‖. Boyutsuzdur
/// ve serbest akım seçimine bağlı değildir. Yıkım tam sıfırsa payda 1 alınır.
inline double sst_residual_norm(const Geometry& g, ConstField residual,
                                ConstField destruction) noexcept {
    double a = 0.0, b = 0.0;
    for (Index c = 0; c < g.cells(); ++c) {
        a += residual[c] * residual[c] * g.volume[c];
        b += destruction[c] * destruction[c] * g.volume[c];
    }
    return std::sqrt(a / (b > 0.0 ? b : 1.0));
}

struct SstImplicitInputs {
    ConstField rho;                    // ni*nj
    ConstField dt;                     // ni*nj, > 0
    ConstField diag;                   // ni*nj, kaynağın nokta örtük payı ≥ 0 [1/s]
    ConstField residual;               // ni*nj, d(ρφ)/dt
    ConstField gamma;                  // ni*nj, yüz iletkenliği için hücre Γ'sı
    ConstField gamma_wall;             // ni
    ConstField mass_flux_i, mass_flux_j;
    ConstField cross_z, cross_r;       // ni*nj ya da boş: ω'nın çapraz difüzyon vektörü
    int sweeps = 2;                    // simetrik satır Gauss–Seidel çevrimi (≥ 1)
    int parts = 1;                     // süpürmenin SABİT parça sayısı (line_implicit.hpp notu)
};

/// Δφ (ρ donmuş): beş noktalı birinci mertebe skaler sistem, j satırları tam
/// çözülür, i bağlaşımı artan ve azalan süpürmeyle (SA'nın j-satır örtük
/// adımının i yönünde de bağlaşımlı hâli). Köşegen Σ maks(çıkan, giren) alınır:
/// satır baskınlığı kütle akıları tam dengeli değilken de korunur → M-matris.
/// GİRİŞ yüzünün yarım hücrelik iletkenliği de köşegendedir (SA'da yok): açık
/// bırakılınca ince ağda büyük Δt'de giriş sırası ıraksadı (mms_sst.py, 128×64).
/// ÇAPRAZ DİFÜZYON (yalnız ω): q·∇ω, q = 2(1−F1)ρσ_ω2∇k/ω, −q ile taşınım gibi
/// davranır. Sol tarafa yukarı akışlı payı girer: yüzde maks(q·S, 0).
/// Sol taraf yaklaşıktır, kökü değiştirmez (kök: residual = 0).
inline Status sst_line_implicit_delta(const Geometry& g, const SstImplicitInputs& in,
                                      SstWorkspace& ws, Field out) noexcept {
    const Index ni = g.ni(), nj = g.nj();
    for (Index c = 0; c < g.cells(); ++c) {
        out[c] = 0.0;
    }
    const auto cond_i = [&](Index k, Index j) {
        if (k == ni) {
            return 0.0;
        }
        const Index q = k * nj + j;
        if (k == 0) {  // giriş Dirichlet: yarım hücrelik iletkenlik köşegende
            return in.gamma[j] * g.fi.area[q] / g.fi.dn[q];
        }
        return 0.5 * (in.gamma[q - nj] + in.gamma[q]) * g.fi.area[q] / g.fi.dn[q];
    };
    const auto plus = [](double x) { return x > 0.0 ? x : 0.0; };
    // Hücre c'nin yüz s'sinden giren çapraz difüzyon payı; sign: dış yön.
    const auto crossing = [&](Index c, const FaceFamily& f, Index s, double sign) {
        return in.cross_z.size() == 0
                   ? 0.0
                   : plus(sign * (in.cross_z[c] * f.sz[s] + in.cross_r[c] * f.sr[s]));
    };
    // Bir j satırı; west/east: komşu satırların Δφ'si (yoksa null).
    const auto line = [&](Index i, const double* west, const double* east) -> Status {
        RowScratch& rows = ws.rows.local();
        Field cp = view(rows.a), dp = view(rows.b), cf = view(rows.c);
        const Index c0 = i * nj, s0 = i * (nj + 1);
        cf[0] = 0.0;
        for (Index j = 1; j < nj; ++j) {
            cf[j] = 0.5 * (in.gamma[c0 + j - 1] + in.gamma[c0 + j]) * g.fj.area[s0 + j] /
                    g.fj.dn[s0 + j];
        }
        cf[nj] = in.gamma_wall[i] * g.wall_area[i] / g.wall_dist[i];
        for (Index j = 0; j < nj; ++j) {
            const Index c = c0 + j;
            const double js = in.mass_flux_j[s0 + j], jn = in.mass_flux_j[s0 + j + 1];
            const double iw = in.mass_flux_i[c], ie = in.mass_flux_i[c + nj];
            const double gw = cond_i(i, j), ge = cond_i(i + 1, j);
            const double inflow = plus(js) + plus(-jn) + plus(iw) + plus(-ie);
            const double outflow = plus(-js) + plus(jn) + plus(-iw) + plus(ie);
            const double v = g.volume[c];
            const double xs = crossing(c, g.fj, s0 + j, -1.0), xn = crossing(c, g.fj, s0 + j + 1, 1.0);
            const double xw = crossing(c, g.fi, c, -1.0), xe = crossing(c, g.fi, c + nj, 1.0);
            double pivot = v * in.rho[c] * (1.0 / in.dt[c] + in.diag[c]) +
                           (inflow > outflow ? inflow : outflow) + cf[j] + cf[j + 1] + gw + ge +
                           (xs + xn + xw + xe);
            double rhs = v * in.residual[c];
            if (west != nullptr) {
                rhs += (plus(iw) + gw + xw) * west[j];
            }
            if (east != nullptr) {
                rhs += (plus(-ie) + ge + xe) * east[j];
            }
            if (j > 0) {
                const double lower = -(plus(js) + cf[j] + xs);
                pivot = pivot - lower * cp[j - 1];
                rhs = rhs - lower * dp[j - 1];
            }
            if (!(pivot > 0.0)) {
                return Status{Status::Code::bad_cell, "SST satır örtük köşegeni pozitif değil", i,
                              j, pivot};
            }
            if (j + 1 < nj) {
                cp[j] = -(plus(-jn) + cf[j + 1] + xn) / pivot;
            }
            dp[j] = rhs / pivot;
        }
        out[c0 + nj - 1] = dp[nj - 1];
        for (Index j = nj - 1; j-- > 0;) {
            out[c0 + j] = dp[j] - cp[j] * out[c0 + j + 1];
        }
        return Status{};
    };
    using implicit::LineRelaxation;
    const Index parts = LineRelaxation::sweep_parts(ni, static_cast<Index>(in.parts));
    const auto row = [&](Index i) noexcept { return out.data() + i * nj; };
    const auto edge = [&](Index part, Index side) noexcept {
        return ws.edge.data() + (2 * part + side) * nj;
    };
    for (int s = 0; s < 2 * in.sweeps; ++s) {
        const bool backward = s % 2 == 1;
        for (Index p = 0; p < parts; ++p) {
            const par::Range r = par::part_range(ni, parts, p);
            if (r.lo > 0) {
                std::copy(row(r.lo - 1), row(r.lo), edge(p, 0));
            }
            if (r.hi < ni) {
                std::copy(row(r.hi), row(r.hi) + nj, edge(p, 1));
            }
        }
        Status found[LineRelaxation::kMaxSweepParts];
        par::for_parts(ni, parts, [&](const par::Range& r) noexcept {
            for (Index k = r.lo; k < r.hi && found[r.part].ok(); ++k) {
                const Index i = backward ? r.hi - 1 - (k - r.lo) : k;
                found[r.part] = line(
                    i, i == 0 ? nullptr : (i == r.lo ? edge(r.part, 0) : row(i - 1)),
                    i + 1 == ni ? nullptr : (i + 1 == r.hi ? edge(r.part, 1) : row(i + 1)));
            }
        });
        for (const Status& e : found) {
            if (!e.ok()) {
                return e;
            }
        }
    }
    return Status{};
}

inline void check_inputs(const Geometry& g, const SstInputs& in) {
    in.transport.validate();
    in.transport.check_gas_constant(in.R);
    const auto nonneg = [&](ConstField a, const char* name) {
            require_size(a, g.cells(), name);
            require_finite(a, name);
            for (Index c = 0; c < g.cells(); ++c) {
                if (a[c] < 0.0) {
                    throw InvalidInput(std::string(name) + " negatif olamaz (dizin " +
                                       std::to_string(c) + ")");
                }
            }
    };
    nonneg(in.k, "k");
    nonneg(in.strain, "strain");
    require_size(in.omega, g.cells(), "omega");
    require_positive(in.omega, "omega");
    require_size(in.wall_distance, g.cells(), "wall_distance");
    require_positive(in.wall_distance, "wall_distance");
    require_size(in.mass_flux_i, (g.ni() + 1) * g.nj(), "mass_flux_i");
    require_size(in.mass_flux_j, g.ni() * (g.nj() + 1), "mass_flux_j");
    require_finite(in.mass_flux_i, "mass_flux_i");
    require_finite(in.mass_flux_j, "mass_flux_j");
    if ((in.inlet_k.size() == 0) != (in.inlet_omega.size() == 0)) {
        throw InvalidInput("inlet_k ve inlet_omega birlikte verilir ya da verilmez");
    }
    if (in.inlet_k.size() != 0) {
        require_size(in.inlet_k, g.nj(), "inlet_k");
        require_finite(in.inlet_k, "inlet_k");
        require_size(in.inlet_omega, g.nj(), "inlet_omega");
        require_positive(in.inlet_omega, "inlet_omega");
        for (Index j = 0; j < g.nj(); ++j) {
            if (in.inlet_k[j] < 0.0) {
                throw InvalidInput("inlet_k negatif olamaz (dizin " + std::to_string(j) + ")");
            }
        }
    }
    if (in.mu_wall.size() != 0) {
        require_size(in.mu_wall, g.ni(), "mu_wall");
        require_positive(in.mu_wall, "mu_wall");
    }
    if (in.wall_omega.size() != 0) {
        require_size(in.wall_omega, g.ni(), "wall_omega");
        require_positive(in.wall_omega, "wall_omega");
    }
}

class SstOperator {
public:
    explicit SstOperator(std::shared_ptr<const Geometry> g) : geom_(std::move(g)), ws_(*geom_) {}
    const Geometry& geometry() const noexcept { return *geom_; }
    SstWorkspace& workspace() noexcept { return ws_; }

    void residual(const SstInputs& in, const SstViews& out) {
        check_inputs(*geom_, in);
        throw_if_bad(run(in, out));
    }
    /// Son residual()'ın Γ'larıyla Δk ya da Δω.
    void implicit_delta(SstImplicitInputs in, bool omega, Field out) {
        in.gamma = view(std::as_const(omega ? ws_.gam_w : ws_.gam_k));
        in.gamma_wall = view(std::as_const(ws_.wall_mu));
        if (omega) {
            in.cross_z = view(std::as_const(ws_.vz));
            in.cross_r = view(std::as_const(ws_.vr));
        }
        require_size(in.dt, geom_->cells(), "dt");
        require_positive(in.dt, "dt");
        require_size(in.rho, geom_->cells(), "rho");
        require_positive(in.rho, "rho");
        require_size(in.residual, geom_->cells(), "residual");
        require_finite(in.residual, "residual");
        if (in.sweeps < 1 || in.parts < 1) {
            throw InvalidInput("SST satır süpürmesi ve parça sayısı >= 1 olmalı");
        }
        throw_if_bad(run_implicit(in, out));
    }

private:
    // Kayan nokta tuzağı yalnız işlev gövdesinin başında açılabilir (fpe.hpp).
    Status run(const SstInputs& in, const SstViews& out) {
        HRMA_FPE_SCOPE(guard, "sst_transport.residual");
        const Status s = sst_residual(*geom_, in, ws_, out);
        if (s.ok()) {
            guard.finish();
        }
        return s;
    }
    Status run_implicit(const SstImplicitInputs& in, Field out) {
        HRMA_FPE_SCOPE(guard, "sst_transport.line_implicit");
        const Status s = sst_line_implicit_delta(*geom_, in, ws_, out);
        if (s.ok()) {
            guard.finish();
        }
        return s;
    }
    std::shared_ptr<const Geometry> geom_;
    SstWorkspace ws_;
};

}  // namespace hrma::native::viscous
