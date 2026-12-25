// viscous_flux.hpp — eksenel simetrik Newton gerilmesi, viskoz kalıntı, duvar
// çıktıları, viskoz spektral yarıçap (V31 VİSKOZ kulvarı).
// Kâhin: hrma/cfd/viscous_tensor.py, hrma/cfd/viscous.py (main).
//
// GERİLME (Stokes hipotezi λ = −(2/3)μ):
//     Θ    = ∂u_z/∂z + ∂u_r/∂r + u_r/r
//     τ_zz = 2μ ∂u_z/∂z − (2/3)μΘ      τ_rr = 2μ ∂u_r/∂r − (2/3)μΘ
//     τ_zr = μ(∂u_z/∂r + ∂u_r/∂z)      τ_θθ = 2μ u_r/r − (2/3)μΘ
// Özdeşlik: τ_zz + τ_rr + τ_θθ = 0 (testte denetlenir). Bağıntılar silindirik
// Navier–Stokes denklemleridir; bu dosyada deneysel katsayı YOKTUR (2/3
// Stokes hipotezinin kendisidir).
//
// AYRIK BİÇİM (dönel hacim; 2π yüzey vektörlerinin içinde):
//     R = ( Σ_dışa F·S + [0, 0, −τ_θθ·2π·A_düzlem, 0] ) / V
//     F_z = τ_zz S_z + τ_zr S_r,  F_r = τ_zr S_z + τ_rr S_r
//     F_E = F_z u_z + F_r u_r + k_eff ∇T·S
// ÇEVRESEL KAYNAK: ∫(−τ_θθ)/r dV = −2π∫τ_θθ dA_düzlem; 1/r hacmin r'siyle tam
// sadeleşir. KÜTLE bileşenine viskoz akı girmez (tam sıfır).
//
// EKSEN (j = 0): dönel alan sıfırdır, akı tam sıfır konur, u_r/r orada hiç
// değerlendirilmez. DUVAR (j = nj): kaymaz (u = 0); sıcaklık izotermal
// (T_w verilir) ya da adyabatik (∂T/∂n = 0 → q_w tam sıfır).
//
// KÂHİNDEN BİLİNÇLİ AYRILMA (SOZLESME.md "fail-closed"): fiziksel olmayan
// hücre durumu ya da T_yüz ≤ 0'da kâhin NaN kalıntı döndürür; burada Status
// (C++ sürücüsü) / NonphysicalState (denetimli çağrı) döner ve yeri söylenir.
// Çıktı dizileri o yolda NaN ile doldurulur.
//
// μ_t (varsa) TAŞINIR, burada üretilmez: μ_eff = μ(T) + μ_t. Yüz μ_t'si
// aritmetik ortalamadır (pozitifliği yapısal olarak korur), duvarda sıfır.
#pragma once

#include <cmath>
#include <cstdint>
#include <limits>
#include <memory>
#include <string>
#include <vector>

#include "fpe.hpp"
#include "gradients.hpp"
#include "transport.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::viscous {

/// Stokes hipotezi: λ = −(2/3)μ.
constexpr double kStokesBulk = 2.0 / 3.0;

struct Stress {
    double zz, rr, zr, tt, theta;
};

/// Hız gradyanlarından gerilme; ur_over_r çağıranda r > 0 ile kurulur.
inline Stress stress_axisym(double duz_dz, double duz_dr, double dur_dz, double dur_dr,
                            double ur_over_r, double mu) noexcept {
    const double theta = duz_dz + dur_dr + ur_over_r;
    const double spherical = kStokesBulk * mu * theta;
    return Stress{2.0 * mu * duz_dz - spherical, 2.0 * mu * dur_dr - spherical,
                  mu * (duz_dr + dur_dz), 2.0 * mu * ur_over_r - spherical, theta};
}

enum class WallThermal { isothermal, adiabatic };

/// Korunum durumu, SoA görünümü (SOZLESME.md: U[4][ni][nj]).
struct ConsView {
    ConstField rho, mz, mr, e;
    static ConsView from(const double* u, Index n) noexcept {
        return ConsView{ConstField(u, n), ConstField(u + n, n), ConstField(u + 2 * n, n),
                        ConstField(u + 3 * n, n)};
    }
};

struct ViscousInputs {
    ConsView u;
    GasTransport transport;
    double R = 0.0;
    WallThermal wall = WallThermal::isothermal;
    ConstField T_wall;  // ni; yalnız izotermal kipte dolu
    ConstField mu_t;    // ni*nj ya da boş (laminer)
    ConstField inlet;   // 4*nj [ρ|u_z|u_r|p] ya da boş (doğrusal uzatma)
    ConstField outlet;  // 4*nj ya da boş
    SweepControl sweeps;
    bool corrected = true;  // false yalnız karşılaştırma içindir
    // Duvar yüzü gradyanı: 1 → merkez–yüz kompakt farkı (birinci mertebe),
    // 2 → üç nokta tek yanlı (gradients.hpp wall_gradient_second). τ_w ve q_w
    // bu gradyandan okunur; ikisi de aynı seçenekle değişir.
    // 2'de giriş ve çıkış yüzünün gradyanı da iki komşu İÇ yüzden doğrusal
    // dışdeğerdir (2g₁ − g₂): yüz değeri b kendisi dışdeğer olduğundan kompakt
    // fark (b − w)/(h/2) geri farka iner ve uç hücrede O(1) kesme hatası bırakır.
    int wall_order = 1;
};

/// Duvar istasyonu dizileri (ni). İşaretler kâhindeki WallOutputs ile aynı:
/// tau > 0 akış yönünde, q > 0 akışkandan duvara.
struct WallViews {
    Field tau, traction_z, traction_r, q, T_wall, T_cell, mu, k;
};

struct ViscousSummary {
    double neumann_update_T = 0.0;
    double wall_heat_W = 0.0;
    double axial_friction_on_fluid_N = 0.0;
    double inlet_energy_W = 0.0;
    double outlet_energy_W = 0.0;
    double inlet_axial_N = 0.0;
    double outlet_axial_N = 0.0;
    double mu_t_over_mu_max = 0.0;
};

/// Bir yüz satırının ön belleği.
struct FaceRow {
    explicit FaceRow(Index n)
        : uz(n), ur(n), T(n), uz_z(n), uz_r(n), ur_z(n), ur_r(n), T_z(n), T_r(n), mu(n),
          mut(n), k(n), fz(n), fr(n), fe(n), qs(n) {}
    std::vector<double> uz, ur, T, uz_z, uz_r, ur_z, ur_r, T_z, T_r;
    std::vector<double> mu, mut, k;      // μ_eff, μ_t, k_eff
    std::vector<double> fz, fr, fe, qs;  // akılar; qs = k∇T·S
};

/// İş parçacığı başına satır önbelleği: ardışık iki i-yüzü satırı (lo, hi),
/// i satırının j-yüzleri (jj), uç yüze komşu iki iç yüz (e1, e2; yalnız ikinci
/// mertebe sınırda) ve üç skaler satır (a, b: nj; c: nj+1).
struct RowScratch {
    explicit RowScratch(Index nj)
        : lo(nj), hi(nj), jj(nj + 1), e1(nj), e2(nj), a(nj), b(nj), c(nj + 1) {}
    FaceRow lo, hi, jj, e1, e2;
    std::vector<double> a, b, c;
};
using RowScratches = par::PerThread<RowScratch>;

struct ViscousWorkspace {
    explicit ViscousWorkspace(const Geometry& g)
        : grad(g),
          uz(g.cells()),
          ur(g.cells()),
          T(g.cells()),
          mu(g.cells()),
          T_z(g.cells()),
          T_r(g.cells()),
          in_T(g.nj()),
          out_T(g.nj()),
          axis_uz(g.ni()),
          axis_T(g.ni()),
          wall_T(g.ni()),
          zeros(g.ni(), 0.0),
          rows(g.nj()) {}
    GradientWorkspace grad;
    std::vector<double> uz, ur, T, mu, T_z, T_r;
    std::vector<double> in_T, out_T, axis_uz, axis_T, wall_T, zeros;
    RowScratches rows;
};

/// Korunumdan u_z, u_r, T; fiziksel olmayan ilk hücrede durur. p yazılmaz.
/// Sonluluk, bölmeden ÖNCE bit düzeyinde denetlenir.
inline Status primitives(const Geometry& g, const ConsView& u, double gamma, double R,
                         Field uz, Field ur, Field T) noexcept {
    const Index nj = g.nj();
    return par::first_failure<Status>(g.cells(), 4.0, [&](const par::Range& part) {
        for (Index c = part.lo; c < part.hi; ++c) {
            const auto bad = [&](const char* what, double v) {
                return Status{Status::Code::bad_cell, what, c / nj, c % nj, v};
            };
            const double r = u.rho[c];
            if (!finite_bits(r) || !finite_bits(u.mz[c]) || !finite_bits(u.mr[c]) ||
                !finite_bits(u.e[c])) {
                return bad("korunum durumu sonlu değil (NaN/inf)",
                           std::numeric_limits<double>::quiet_NaN());
            }
            if (!(r > 0.0)) {
                return bad("yoğunluk pozitif değil", r);
            }
            const double vz = u.mz[c] / r;
            const double vr = u.mr[c] / r;
            const double p = (gamma - 1.0) * (u.e[c] - 0.5 * r * (vz * vz + vr * vr));
            if (!finite_bits(p) || !(p > 0.0)) {
                return bad("basınç pozitif değil", p);
            }
            uz[c] = vz;
            ur[c] = vr;
            T[c] = p / (r * R);
        }
        return Status{};
    });
}

/// Yüz satırında T > 0 değilse durum döner (doğrusal yüz kurulumu eğik duvarda
/// negatife taşabilir; kâhin: NONPHYSICAL_FACE_REASON). Kırpılmaz.
inline Status check_face_temperature(ConstField T, Index n, bool is_i, Index row) noexcept {
    for (Index j = 0; j < n; ++j) {
        if (!(T[j] > 0.0)) {
            return Status{Status::Code::bad_face,
                          is_i ? "i-yüzünde T ≤ 0 (doğrusal yüz kurulumu)"
                               : "j-yüzünde T ≤ 0 (doğrusal yüz kurulumu)",
                          row, j, T[j]};
        }
    }
    return Status{};
}

/// [jb, n) yüzlerinin viskoz akısı. S ve r dizileri satırın kendi görünümüdür.
inline void face_flux_row(FaceRow& f, ConstField sz, ConstField sr, ConstField r, Index jb,
                          Index n) noexcept {
    const ConstField uz = ConstField(f.uz.data(), n), ur = ConstField(f.ur.data(), n);
    const ConstField a = ConstField(f.uz_z.data(), n), b = ConstField(f.uz_r.data(), n);
    const ConstField c = ConstField(f.ur_z.data(), n), d = ConstField(f.ur_r.data(), n);
    const ConstField tz = ConstField(f.T_z.data(), n), tr = ConstField(f.T_r.data(), n);
    const ConstField mu = ConstField(f.mu.data(), n), k = ConstField(f.k.data(), n);
    Field fz(f.fz.data(), n), fr(f.fr.data(), n), fe(f.fe.data(), n), qs(f.qs.data(), n);
    for (Index j = jb; j < n; ++j) {
        const Stress s = stress_axisym(a[j], b[j], c[j], d[j], ur[j] / r[j], mu[j]);
        const double z = s.zz * sz[j] + s.zr * sr[j];
        const double rr = s.zr * sz[j] + s.rr * sr[j];
        const double heat = k[j] * (tz[j] * sz[j] + tr[j] * sr[j]);
        fz[j] = z;
        fr[j] = rr;
        qs[j] = heat;
        fe[j] = z * uz[j] + rr * ur[j] + heat;
    }
}

/// Kalıntının okuduğu üç alanın gradyan görünümleri.
struct VelocityGradients {
    Field uz_z, uz_r, ur_z, ur_r;  // ∂u_z/∂z, ∂u_z/∂r, ∂u_r/∂z, ∂u_r/∂r
};

/// Viskoz kalıntı. dudt: 4*ni*nj (SoA). vel: SA'nın girdaplılığı için
/// YAYIMLANAN hız gradyanları (kalıntının kullandığı dizilerin kendisi).
/// Fiziksel olmayan durumda Status döner, dudt/wall NaN ile doldurulur.
inline Status viscous_residual(const Geometry& g, const ViscousInputs& in,
                               ViscousWorkspace& ws, Field dudt,
                               const VelocityGradients& vel, const WallViews& wall,
                               ViscousSummary& sum) noexcept {
    const Index ni = g.ni(), nj = g.nj(), n = g.cells();
    const GasTransport& tr = in.transport;
    const bool turbulent = in.mu_t.size() != 0;
    const bool adiabatic = in.wall == WallThermal::adiabatic;
    const auto fail = [&](const Status& s) {
        const double nan = std::numeric_limits<double>::quiet_NaN();
        for (Index k = 0; k < dudt.size(); ++k) {
            dudt[k] = nan;
        }
        for (const Field* w : {&wall.tau, &wall.traction_z, &wall.traction_r, &wall.q,
                               &wall.T_wall, &wall.T_cell, &wall.mu, &wall.k}) {
            for (Index i = 0; i < ni; ++i) {
                (*w)[i] = nan;
            }
        }
        return s;
    };

    Field uz = view(ws.uz), ur = view(ws.ur), T = view(ws.T);
    if (const Status s = primitives(g, in.u, tr.gamma, in.R, uz, ur, T); !s.ok()) {
        return fail(s);
    }

    // ---- sınır yüz değerleri ve hücre gradyanları ----
    FaceBoundary bc_uz, bc_ur, bc_T;
    const ConstField zeros(ws.zeros.data(), ni);
    const auto side = [&](ConstField prim, Field T_face, ConstField& b_uz, ConstField& b_ur,
                          ConstField& b_T) {
        if (prim.size() == 0) {
            return;
        }
        for (Index j = 0; j < nj; ++j) {
            T_face[j] = prim[3 * nj + j] / (prim[j] * in.R);
        }
        b_uz = prim.subspan(nj, nj);
        b_ur = prim.subspan(2 * nj, nj);
        b_T = ConstField(T_face.data(), nj);
    };
    side(in.inlet, view(ws.in_T), bc_uz.i_lo, bc_ur.i_lo, bc_T.i_lo);
    side(in.outlet, view(ws.out_T), bc_uz.i_hi, bc_ur.i_hi, bc_T.i_hi);
    bc_uz.j_hi = zeros;  // kaymaz duvar
    bc_ur.j_hi = zeros;
    bc_ur.j_lo = zeros;  // u_r eksende tek fonksiyondur
    if (!adiabatic) {
        bc_T.j_hi = in.T_wall;
    }
    gradient_with_neumann(g, uz, bc_uz, view(ws.axis_uz), Field{}, vel.uz_z, vel.uz_r,
                          ws.grad, in.sweeps);
    green_gauss_gradient(g, ur, bc_ur, vel.ur_z, vel.ur_r, ws.grad, in.sweeps);
    Field Tz = view(ws.T_z), Tr = view(ws.T_r);
    sum.neumann_update_T = gradient_with_neumann(
        g, T, bc_T, view(ws.axis_T), adiabatic ? view(ws.wall_T) : Field{}, Tz, Tr, ws.grad,
        in.sweeps);

    // ---- hücre viskozitesi (çevresel kaynak) ----
    Field mu_c = view(ws.mu);
    viscosity_field(tr, T, mu_c, n);
    sum.mu_t_over_mu_max = 0.0;
    if (turbulent) {
        sum.mu_t_over_mu_max = par::maximum(n, 2.0, 0.0, [&](Index a, Index b) {
            double m = 0.0;
            for (Index c = a; c < b; ++c) {
                m = std::fmax(m, in.mu_t[c] / mu_c[c]);
            }
            return m;
        });
    }

    // ---- yüz satırları ----
    const auto row_transport = [&](FaceRow& f, Index m, Index jb) {
        viscosity_row(tr, ConstField(f.T.data(), m).subspan(jb, m - jb),
                      Field(f.mu.data(), m).subspan(jb, m - jb), m - jb);
        for (Index j = jb; j < m; ++j) {
            const double mt = turbulent ? f.mut[j] : 0.0;
            f.k[j] = tr.conductivity(f.mu[j], mt);
            f.mu[j] = turbulent ? f.mu[j] + mt : f.mu[j];
        }
    };
    const auto fields_i = [&](FaceRow& f, Index k) {
        const auto one = [&](ConstField phi, ConstField gz, ConstField gr, const FaceBoundary& bc,
                             std::vector<double>& v, std::vector<double>& vz,
                             std::vector<double>& vr) {
            face_values_i(g, phi, gz, gr, bc, k, view(v));
            face_gradient_i(g, phi, gz, gr, view(v), k, in.corrected, view(vz), view(vr));
        };
        one(uz, vel.uz_z, vel.uz_r, bc_uz, f.uz, f.uz_z, f.uz_r);
        one(ur, vel.ur_z, vel.ur_r, bc_ur, f.ur, f.ur_z, f.ur_r);
        one(T, Tz, Tr, bc_T, f.T, f.T_z, f.T_r);
    };
    const auto flux_i = [&](RowScratch& rows, FaceRow& f, Index k) -> Status {
        fields_i(f, k);
        if (in.wall_order == 2 && (k == 0 || k == ni)) {
            fields_i(rows.e1, k == 0 ? 1 : ni - 1);
            fields_i(rows.e2, k == 0 ? 2 : ni - 2);
            for (const auto m : {&FaceRow::uz_z, &FaceRow::uz_r, &FaceRow::ur_z, &FaceRow::ur_r,
                                 &FaceRow::T_z, &FaceRow::T_r}) {
                for (Index j = 0; j < nj; ++j) {
                    (f.*m)[j] = 2.0 * (rows.e1.*m)[j] - (rows.e2.*m)[j];
                }
            }
        }
        if (const Status s = check_face_temperature(view(f.T), nj, true, k); !s.ok()) {
            return s;
        }
        if (turbulent) {
            const Index a = (k == 0 ? 0 : k - 1) * nj;
            const Index b = (k == ni ? ni - 1 : k) * nj;
            for (Index j = 0; j < nj; ++j) {
                f.mut[j] = 0.5 * (in.mu_t[a + j] + in.mu_t[b + j]);
            }
        }
        row_transport(f, nj, 0);
        face_flux_row(f, view(g.fi.sz).subspan(k * nj, nj), view(g.fi.sr).subspan(k * nj, nj),
                      view(g.fi.r).subspan(k * nj, nj), 0, nj);
        return Status{};
    };
    const auto flux_j = [&](FaceRow& f, Index i) -> Status {
        const auto one = [&](ConstField phi, ConstField gz, ConstField gr, const FaceBoundary& bc,
                             std::vector<double>& v, std::vector<double>& vz,
                             std::vector<double>& vr) {
            face_values_j(g, phi, gz, gr, bc, i, view(v));
            face_gradient_j(g, phi, gz, gr, view(v), i, in.corrected, view(vz), view(vr));
        };
        one(uz, vel.uz_z, vel.uz_r, bc_uz, f.uz, f.uz_z, f.uz_r);
        one(ur, vel.ur_z, vel.ur_r, bc_ur, f.ur, f.ur_z, f.ur_r);
        one(T, Tz, Tr, bc_T, f.T, f.T_z, f.T_r);
        if (in.wall_order == 2) {
            const auto wall_face = [&](ConstField phi, ConstField gz, ConstField gr,
                                       const std::vector<double>& v, double slope,
                                       std::vector<double>& vz, std::vector<double>& vr) {
                wall_gradient_second(g, phi, gz, gr, v[nj], slope, i, vz[nj], vr[nj]);
            };
            wall_face(uz, vel.uz_z, vel.uz_r, f.uz, 0.0, f.uz_z, f.uz_r);
            wall_face(ur, vel.ur_z, vel.ur_r, f.ur, 0.0, f.ur_z, f.ur_r);
            if (!adiabatic) {  // adyabatikte akı sınır koşulundan sıfırdır
                wall_face(T, Tz, Tr, f.T, wall_arc_derivative(g, bc_T.j_hi, i), f.T_z, f.T_r);
            }
        }
        if (const Status s = check_face_temperature(view(f.T), nj + 1, false, i); !s.ok()) {
            return s;
        }
        if (turbulent) {
            const Index c = i * nj;
            for (Index j = 1; j < nj; ++j) {
                f.mut[j] = 0.5 * (in.mu_t[c + j - 1] + in.mu_t[c + j]);
            }
            f.mut[nj] = 0.0;
        }
        row_transport(f, nj + 1, 1);
        const Index s0 = i * (nj + 1);
        face_flux_row(f, view(g.fj.sz).subspan(s0, nj + 1), view(g.fj.sr).subspan(s0, nj + 1),
                      view(g.fj.r).subspan(s0, nj + 1), 1, nj + 1);
        f.fz[0] = f.fr[0] = f.fe[0] = f.qs[0] = 0.0;  // eksen: dönel alan sıfır
        return Status{};
    };
    const auto budget = [&](const FaceRow& f, double& energy, double& axial) {
        energy = 0.0;
        axial = 0.0;
        for (Index j = 0; j < nj; ++j) {
            energy += f.fe[j];
            axial += f.fz[j];
        }
    };

    Field r_mass = dudt.subspan(0, n), r_z = dudt.subspan(n, n);
    Field r_r = dudt.subspan(2 * n, n), r_e = dudt.subspan(3 * n, n);
    const Status bad = par::first_failure<Status>(
        ni, 150.0 * static_cast<double>(nj),
        [&](const par::Range& part) {
            RowScratch& rows = ws.rows.local();
            FaceRow* lo = &rows.lo;
            FaceRow* hi = &rows.hi;
            FaceRow& jj = rows.jj;
            if (const Status s = flux_i(rows, *lo, part.lo); !s.ok()) {
                return s;
            }
            if (part.lo == 0) {
                budget(*lo, sum.inlet_energy_W, sum.inlet_axial_N);
            }
            for (Index i = part.lo; i < part.hi; ++i) {
                if (const Status s = flux_i(rows, *hi, i + 1); !s.ok()) {
                    return s;
                }
                if (const Status s = flux_j(jj, i); !s.ok()) {
                    return s;
                }
                const double area = g.wall_area[i];
                if (adiabatic) {
                    jj.fe[nj] -= jj.qs[nj];  // ∂T/∂n = 0 sınır koşulunun kendisi
                    wall.q[i] = 0.0;
                } else {
                    wall.q[i] = -jj.qs[nj] / area;
                }
                const Index c0 = i * nj;
                for (Index j = 0; j < nj; ++j) {
                    const Index c = c0 + j;
                    const double hoop_mu = turbulent ? mu_c[c] + in.mu_t[c] : mu_c[c];
                    const Stress s = stress_axisym(vel.uz_z[c], vel.uz_r[c], vel.ur_z[c],
                                                   vel.ur_r[c], ur[c] / g.r_centers()[c], hoop_mu);
                    const double hoop = -s.tt * kTwoPi * g.area_planar[c];
                    const double v = g.volume[c];
                    r_mass[c] = 0.0;
                    r_z[c] = ((hi->fz[j] - lo->fz[j]) + (jj.fz[j + 1] - jj.fz[j])) / v;
                    r_r[c] = (((hi->fr[j] - lo->fr[j]) + (jj.fr[j + 1] - jj.fr[j])) + hoop) / v;
                    r_e[c] = ((hi->fe[j] - lo->fe[j]) + (jj.fe[j + 1] - jj.fe[j])) / v;
                }
                wall.traction_z[i] = jj.fz[nj] / area;
                wall.traction_r[i] = jj.fr[nj] / area;
                // Akış teğeti t̂ = (n_r, −n_z); yayımlanan τ_w akışkanın DUVARA
                // uyguladığıdır: bağlı akışta pozitif, geri akışta negatif.
                wall.tau[i] =
                    -(wall.traction_z[i] * g.wall_nr[i] - wall.traction_r[i] * g.wall_nz[i]);
                wall.T_wall[i] = bc_T.j_hi[i];
                wall.T_cell[i] = T[c0 + nj - 1];
                // Duvar yüzünde μ_t = 0: jj.mu duvar öğesi moleküler değerdir.
                wall.mu[i] = jj.mu[nj];
                wall.k[i] = jj.k[nj];
                std::swap(lo, hi);
            }
            if (part.hi == ni) {
                budget(*lo, sum.outlet_energy_W, sum.outlet_axial_N);
            }
            return Status{};
        },
        kMinRowsPerPart);
    if (!bad.ok()) {
        return fail(bad);
    }
    // Duvar toplamları seri sırada: yayımlanan sayı bölünmeden etkilenmez.
    sum.wall_heat_W = 0.0;
    sum.axial_friction_on_fluid_N = 0.0;
    for (Index i = 0; i < ni; ++i) {
        sum.wall_heat_W += wall.q[i] * g.wall_area[i];
        sum.axial_friction_on_fluid_N += wall.traction_z[i] * g.wall_area[i];
    }
    return Status{};
}

/// Hücre başına viskoz spektral yarıçap toplamı Σ_yüz Λ_v [m³/s]:
///     Λ_v|yüz = maks(4/(3ρ), γ/ρ)·(μ/Pr + μ_t/Pr_t)·|S|²/V
/// Künye (kâhinin verdiği): Blazek §6.1.4. KAYNAK DOĞRULANMADI (kitaba bu
/// turda erişilmedi). Kararlılık katsayısı C_visc çağırandadır.
inline Status viscous_spectral_radius(const Geometry& g, const ConsView& u,
                                      const GasTransport& tr, double R, ConstField mu_t,
                                      ViscousWorkspace& ws, Field out) noexcept {
    Field T = view(ws.T), mu = view(ws.mu);
    const Index n = g.cells();
    if (const Status s = primitives(g, u, tr.gamma, R, view(ws.uz), view(ws.ur), T);
        !s.ok()) {
        for (Index c = 0; c < n; ++c) {
            out[c] = std::numeric_limits<double>::quiet_NaN();
        }
        return s;
    }
    viscosity_field(tr, T, mu, n);
    const bool turbulent = mu_t.size() != 0;
    par::items(n, 4.0, [&](Index c) {
        const double a = 4.0 / (3.0 * u.rho[c]);
        const double b = tr.gamma / u.rho[c];
        const double nu = turbulent ? tr.conductivity(mu[c], mu_t[c]) / tr.cp
                                    : mu[c] / tr.prandtl;
        out[c] = (a > b ? a : b) * nu * g.area2_sum[c] / g.volume[c];
    });
    return Status{};
}

/// Girdaplılık büyüklüğü Ω = |∂u_z/∂r − ∂u_r/∂z| (çevresel hız yok).
inline void vorticity_magnitude(const VelocityGradients& v, Field out) noexcept {
    par::items(out.size(), 0.5, [&](Index c) { out[c] = std::fabs(v.uz_r[c] - v.ur_z[c]); });
}

/// Sınır yüzü primitifleri (4*nj [ρ|u_z|u_r|p]): sonlu, ρ > 0, p > 0.
inline void check_face_primitives(const Geometry& g, ConstField w, const char* name) {
    if (w.size() == 0) {
        return;
    }
    require_size(w, 4 * g.nj(), name);
    require_positive(w.subspan(0, g.nj()), name);
    require_finite(w, name);
    require_positive(w.subspan(3 * g.nj(), g.nj()), name);
}

/// Çağrı girdisinin denetimi (bozuk girdi → InvalidInput). Hücre durumu
/// burada denetlenmez: o, çekirdeğin Status'udur.
inline void check_inputs(const Geometry& g, const ViscousInputs& in) {
    in.transport.validate();
    in.transport.check_gas_constant(in.R);
    if (in.mu_t.size() != 0) {
        require_size(in.mu_t, g.cells(), "mu_t");
        require_finite(in.mu_t, "mu_t");
        for (Index c = 0; c < g.cells(); ++c) {
            if (in.mu_t[c] < 0.0) {
                throw InvalidInput("mu_t negatif olamaz (dizin " + std::to_string(c) +
                                   "): negatif girdap viskozitesi ters difüzyondur");
            }
        }
    }
    if (in.wall == WallThermal::isothermal) {
        require_size(in.T_wall, g.ni(), "T_wall (izotermal duvarda ZORUNLU)");
        require_positive(in.T_wall, "T_wall");
    } else if (in.T_wall.size() != 0) {
        throw InvalidInput("adyabatik duvarda T_wall verilemez: sıcaklık SONUÇTUR");
    }
    check_face_primitives(g, in.inlet, "inlet_face_primitives");
    check_face_primitives(g, in.outlet, "outlet_face_primitives");
    if (in.wall_order != 1 && in.wall_order != 2) {
        throw InvalidInput("boundary_order (duvar türevi) 1 ya da 2 olmalı");
    }
    if (in.wall_order == 2 && g.ni() < 3) {
        throw InvalidInput("boundary_order=2 viskoz koşuda en az üç eksenel hücre ister");
    }
    if (in.wall_order == 2 && !in.corrected) {
        throw InvalidInput("corrected=False yalnız birinci mertebe duvarla karşılaştırılır");
    }
    if (in.sweeps.sweeps < kAdaptiveSweeps) {
        throw InvalidInput("skew_sweeps ≥ 0 ya da −1 (yakınsayana dek) olmalı");
    }
}

/// Geometri + ön bellek + yayımlanan gradyanlar; bir çözüm kolu başına bir
/// tane. Geometri paylaşılabilir (değişmez); ön bellek iş parçacığına özeldir.
class ViscousOperator {
public:
    explicit ViscousOperator(const GridPointers& gp)
        : geom_(std::make_shared<const Geometry>(gp)), ws_(*geom_) {
        for (auto& v : grad_) {
            v.assign(geom_->cells(), 0.0);
        }
    }
    const Geometry& geometry() const noexcept { return *geom_; }
    std::shared_ptr<const Geometry> shared_geometry() const noexcept { return geom_; }
    ViscousWorkspace& workspace() noexcept { return ws_; }
    VelocityGradients velocity_gradients() noexcept {
        return VelocityGradients{view(grad_[0]), view(grad_[1]), view(grad_[2]),
                                 view(grad_[3])};
    }

    /// Denetimli çağrı: bozuk girdi → InvalidInput, fiziksel olmayan durum →
    /// NonphysicalState, beklenmeyen NaN/taşma → FloatingPointError (ref/debug).
    ViscousSummary residual(const ViscousInputs& in, Field dudt, const WallViews& wall) {
        check_inputs(*geom_, in);
        ViscousSummary sum;
        const Status s = run(in, dudt, wall, sum);
        throw_if_bad(s);
        return sum;
    }

private:
    Status run(const ViscousInputs& in, Field dudt, const WallViews& wall,
               ViscousSummary& sum) {
        HRMA_FPE_SCOPE(guard, "viscous.residual");
        const Status s =
            viscous_residual(*geom_, in, ws_, dudt, velocity_gradients(), wall, sum);
        if (s.ok()) {
            guard.finish();
        }
        return s;
    }

    std::shared_ptr<const Geometry> geom_;
    ViscousWorkspace ws_;
    std::vector<double> grad_[4];
};

}  // namespace hrma::native::viscous
