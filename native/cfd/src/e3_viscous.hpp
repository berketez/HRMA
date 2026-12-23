// e3_viscous.hpp — 3B viskoz akı, ısı iletimi, kaymaz duvar ve SA birleştirmesi.
//
//     dU/dt|_v = (1/V) Σ_yüz F_v·|S|,   F_v = [0, τ·n̂, u·(τ·n̂) + k∇T·n̂]
//     τ = μ_e (∇u + ∇uᵀ − ⅔(∇·u) I),    k = c_p (μ/Pr + μ_t/Pr_t),  μ_e = μ + μ_t
//
// Stokes hipotezi (−⅔) ve k ifadesi 2B çekirdeğin sabit/işlevlerindendir
// (viscous_flux.hpp, transport.hpp). Euler kısmı e3_residual.hpp'dedir ve
// değişmez; bu başlık onun hızına EKLER.
//
// HÜCRE GRADYANI: her dizin yönünde komşu iki nokta ile hücre merkezinden geçen
// eğri üstünde (s = kiriş boyu) ikinci dereceden türev: Dφ_d = a₋(φ₋−φ₀) +
// a₊(φ₊−φ₀), aynı ağırlıklarla Dx_d. ∇φ, Dx_d·∇φ = Dφ_d'nin (3×3) çözümüdür:
// doğrusal alanda HER ağda tam, pürüzsüz eşlemede ikinci mertebe (gerilmiş ağ
// dahil). Hücre merkezi üç doğrusal hücrenin GERÇEK ağırlık merkezidir (2×2×2
// Gauss: tümlev her değişkende 3. dereceden, kural o dereceye kadar tamdır).
//
// SINIRDA KOMŞU NOKTA (hayaletin 1. katmanı) türe göre:
//   arayüz        : komşu hücrenin merkezi (periyodikte döndürülmüş);
//   kaygan/simetri: merkezin yüz düzlemindeki yansıması, yansıtılmış durum;
//   kaymaz duvar  : merkezin duvara dik izdüşümü; u = 0, T = T_w ya da
//                   ∂T/∂n = 0'dan çözülen T_w;
//   giriş/çıkış   : yüz ortası, sınır durumunun kendisi (Dirichlet);
//   external      : çağıranın verdiği nokta ve durum (üretilmiş çözüm).
//
// YÜZ GRADYANI: iki hücre gradyanının uzaklık ağırlıklı ortalaması, merkezden
// merkeze farkla düzeltilmiş: g ← ḡ + [(φ_R−φ_L) − ḡ·e] n̂/(e·n̂). Tek-çift
// ayrışması yoktur, doğrusalda tamdır.
//
// KAYMAZ DUVARDA yüz gradyanı üç noktadan (duvar, 1., 2. hücre) tek yanlı ikinci
// mertebe: Dφ_w = b₁(φ₁−φ_w) + b₂(φ₂−φ_w), g·n̂ = (Dφ_w − g_t·Dx_w)/(Dx_w·n̂).
// Hız ve sabit T_w'de duvar boyunca türev sıfırdır (g_t = 0); T_w yüz yüz
// verilmişse ve adyabatik duvarda g_t hücre gradyanının teğet payıdır.
// Duvarda μ_t = 0 ve ν̃ = 0.
//
// YÜZÜN İŞİ. Enerji payındaki ∫u·τ dS, yüz değeri iki merkezin doğrusundan
// alınınca yalnız paralelyüzlü hücrede tamdır: doğru yüz ortasından geçmez (kayma
// δ) ve bükülmüş yüzde dS yüz üstünde döner. İki doğrusal yüz x = x̄ + aξ + bη +
// cξη (ξ, η ∈ [−½, ½]) için dS = (a×b + ξ a×c + η c×b) dξdη, dolayısıyla
//     ∫ x_k dS_j = x̄_k S_j + (1/12)[a_k (a×c)_j + b_k (c×b)_j]
// (türetme burada; ξ² ve η²'nin tümlevi 1/12, öteki terimler tek fonksiyon).
// Doğrusal hızda ∫ u_i τ_ij dS_j = τ_ij [u_i S_j + G_ik N_kj] TAMDIR; u iki
// merkezin arasındaki değer, G yüz gradyanı, N_kj = δ_k S_j + (1/12)[…] ağdan bir
// kez kurulur (yüz başına 9 sayı). Düzeltme h² mertebesindedir.
//
// SUTHERLAND: μ = μ_ref (T/T_ref)^{3/2} (T_ref + S)/(T + S). μ_ref, T_ref, S
// çağırandan gelir (gaza özgü veri; burada sayı yok). Biçim: NASA TMR "Notes on
// running the cases with CFD" sayfası (https://tmbwg.github.io/turbmodels/
// implementrans.html), White, Viscous Fluid Flow'a atıfla — kitap açılmadı.
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include "e3_metrics.hpp"
#include "e3_residual.hpp"
#include "e3_sa.hpp"
#include "e3_wall_distance.hpp"
#include "fpe.hpp"
#include "par.hpp"
#include "span_checked.hpp"
#include "transport.hpp"
#include "viscous_flux.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::e3 {

constexpr std::size_t kMaxVars = 6;  // korunumlu 5 + ρν̃

enum class WallThermal3 { kNone, kAdiabatic, kIsothermal };

struct WallSpec {
    WallThermal3 thermal = WallThermal3::kNone;
    std::vector<double> T;  // izotermal: 1 değer ya da yüz hücresi başına bir
};

struct ViscousConfig {
    viscous::GasTransport gas;
    bool sutherland = false;
    double S = 0.0;            // Sutherland sıcaklığı [K]
    bool turbulent = false;
    SaScheme sa_scheme = SaScheme::upwind1;
    double sa_ratio = viscous::sa::chi_free_lo;  // giriş/uzak alan ν̃/ν
    double c_visc = 0.0;       // Δt'nin viskoz katsayısı (çağıran verir)

    double mu(double T) const noexcept {
        if (!sutherland) {
            return gas.viscosity_exponent == 0.0 ? gas.mu_ref : gas.viscosity(T);
        }
        const double x = T / gas.T_ref;
        return gas.mu_ref * x * std::sqrt(x) * (gas.T_ref + S) / (T + S);
    }
    void validate(double R) const {
        gas.validate();
        gas.check_gas_constant(R);
        if (sutherland && !(std::isfinite(S) && S > 0.0)) {
            throw std::invalid_argument("HRMA 3B viskoz: Sutherland sıcaklığı S > 0 olmalı");
        }
        if (!std::isfinite(c_visc) || !(c_visc > 0.0)) {
            throw std::invalid_argument("HRMA 3B viskoz: c_visc > 0 olmalı");
        }
        if (turbulent) {
            viscous::sa_freestream_nu_tilde(1.0, sa_ratio);  // [3, 5] denetimi
        }
    }
};

// Duvar yüzünün çıktısı. Yüz normali akışkandan DIŞA; q > 0 akışkandan duvara.
struct WallFace {
    Vec3 shear{};      // akışkanın duvara uyguladığı kayma gerilmesi [Pa]
    double q = 0.0;    // [W/m²]
    double T = 0.0;    // [K]
    double mu = 0.0;   // [Pa·s]
    double rho = 0.0;  // [kg/m³]
    double height = 0.0;  // ilk hücre merkezinin duvara dik uzaklığı [m]
};

class Viscous3 {
public:
    // Alan sırası: u, v, w, T | ρ, ν̃ (son ikisi yalnız türbülanslıda).
    enum Field : std::size_t { kU, kV, kW, kT, kRho, kNt };

    Viscous3(const Mesh& mesh, std::vector<WallSpec> walls, const ViscousConfig& cfg, double R)
        : mesh_(mesh), walls_(std::move(walls)), cfg_(cfg), R_(R) {
        cfg_.validate(R);
        if (walls_.size() != mesh.patches().size()) {
            throw std::invalid_argument("HRMA 3B viskoz: yama başına bir duvar kaydı gerekir");
        }
        fields_ = cfg_.turbulent ? 6 : 4;
        vars_ = cfg_.turbulent ? 6 : kVars;
        const std::size_t nb = mesh.blocks().size();
        x_.resize(nb);
        q_.resize(nb);
        grad_.resize(nb);
        coef_.resize(nb);
        acc_.resize(nb);
        mu_.resize(nb);
        mut_.resize(nb);
        weight_.resize(nb);
        work_.resize(nb);
        area2_.resize(nb);
        nt_.resize(nb);
        dist_.resize(nb);
        links_.resize(nb);
        link_groups_.assign(nb, {0});
        for (std::size_t b = 0; b < nb; ++b) {
            const BlockGeometry& g = mesh.blocks()[b];
            x_[b].assign(3 * g.padded, 0.0);
            q_[b].assign(fields_ * g.padded, 0.0);
            grad_[b].assign(3 * fields_ * g.padded, 0.0);
            coef_[b].assign(18 * g.cells, 0.0);
            acc_[b].assign(vars_ * g.padded, 0.0);
            mu_[b].assign(g.padded, 0.0);
            mut_[b].assign(g.padded, 0.0);
            if (cfg_.turbulent) {
                nt_[b].assign(g.padded, 0.0);
            }
            area2_[b].assign(g.cells, 0.0);
            for (std::size_t d = 0; d < 3; ++d) {
                weight_[b][d].assign(g.face[d].area.size(), 0.0);
                work_[b][d].assign(9 * g.face[d].area.size(), 0.0);
            }
        }
        build_centres();
        build_links();
        build_patches();
        for (std::size_t b = 0; b < nb; ++b) {
            build_cells(b);
            build_weights(b);
        }
        if (cfg_.turbulent) {
            build_distance();
        }
    }

    std::size_t vars() const noexcept { return vars_; }
    const ViscousConfig& config() const noexcept { return cfg_; }
    const std::vector<double>& distance(std::size_t b) const noexcept { return dist_[b]; }
    const std::vector<double>& centres(std::size_t b) const noexcept { return x_[b]; }
    const std::vector<double>& fields(std::size_t b) const noexcept { return q_[b]; }
    const std::vector<double>& gradients(std::size_t b) const noexcept { return grad_[b]; }
    const std::vector<double>& molecular(std::size_t b) const noexcept { return mu_[b]; }
    const std::vector<double>& eddy(std::size_t b) const noexcept { return mut_[b]; }
    const std::vector<WallSpec>& walls() const noexcept { return walls_; }
    const std::vector<WallFace>& wall_faces(std::size_t patch) const noexcept {
        return wall_out_[patch];
    }

    // 'external' yamanın 1. katman noktaları (3, n), ν̃'leri (2, n) ve isteğe bağlı
    // hücre gradyanları (alan·3, n). Gradyan verilirse yüz, arayüz yüzüyle aynı
    // formülden hesaplanır (iç şemanın üretilmiş çözümle sınanması için).
    void set_external(std::size_t patch, const double* xyz, const double* nt,
                      const double* gradient) {
        PatchData& pd = patches_[patch];
        const std::size_t b = mesh_.patches()[patch].at.block;
        const std::size_t np = mesh_.blocks()[b].padded;
        for (std::size_t m = 0; m < pd.face.size(); ++m) {
            for (std::size_t a = 0; a < 3; ++a) {
                x_[b][a * np + pd.face[m].pg] = xyz[a * pd.face.size() + m];
            }
            if (cfg_.turbulent) {
                pd.nt[0][m] = nt[m];
                pd.nt[1][m] = nt[pd.face.size() + m];
            }
            for (std::size_t v = 0; gradient != nullptr && v < 3 * fields_; ++v) {
                grad_[b][v * np + pd.face[m].pg] = gradient[v * pd.face.size() + m];
            }
        }
        pd.has_gradient = gradient != nullptr;
        build_cells(b);
        set_boundary_weights(patch);
    }

    // İlkellerden alanları, hayaletleri, gradyanları ve μ, μ_t'yi kurar.
    // prim: Residual3'ün dolgulu ilkelleri; faces: kütle geçiren yamaların yüz
    // durumları (Residual3::face_states); rnt: ρν̃ (N) ya da nullptr.
    void prepare(const std::vector<std::vector<double>>& prim,
                 const std::vector<std::vector<double>>& faces, const double* rnt) {
        for (std::size_t b = 0; b < mesh_.blocks().size(); ++b) {
            load(b, prim[b], rnt);
        }
        exchange_fields();
        for (std::size_t q = 0; q < patches_.size(); ++q) {
            fill_patch(q, faces[q]);
        }
        solve_adiabatic();
        for (std::size_t b = 0; b < mesh_.blocks().size(); ++b) {
            cell_gradients(b);
            viscosities(b);
        }
        exchange_gradients();
    }

    // rate[vars][N] += viskoz (+ SA) terimler. `mass`: yüzlerin kütle akısı.
    void add(const std::vector<std::vector<double>>& prim,
             const std::vector<std::array<std::vector<double>, 3>>& mass, double* rate) {
        for (std::size_t b = 0; b < mesh_.blocks().size(); ++b) {
            par::fill(acc_[b], 0.0);
            cfg_.turbulent ? sweep<true>(b, &mass[b]) : sweep<false>(b, nullptr);
        }
        for (std::size_t q = 0; q < patches_.size(); ++q) {
            patch_faces(q, prim, mass);
        }
        for (std::size_t b = 0; b < mesh_.blocks().size(); ++b) {
            finish(b, rate);
        }
    }

    // Σ_yüz Λ_v (viscous_spectral_radius ile aynı tanım; |S|²/V toplamı hazır).
    double spectral(std::size_t b, std::size_t c, std::size_t p, double rho) const noexcept {
        const double a = 4.0 / (3.0 * rho);
        const double g = cfg_.gas.gamma / rho;
        return (a > g ? a : g) * cfg_.gas.conductivity(mu_[b][p], mut_[b][p]) / cfg_.gas.cp *
               area2_[b][c];
    }

    // SA kaynağının ∂/∂(ρν̃)'si, hücre başına (önkoşul köşegeni).
    void source_derivative(double* out) const noexcept {
        for (std::size_t b = 0; b < mesh_.blocks().size(); ++b) {
            const BlockGeometry& g = mesh_.blocks()[b];
            for_cells(g, 40.0, [&](std::size_t p, std::size_t c) {
                out[mesh_.offset(b) + c] = sa_at(b, p, c).derivative;
            });
        }
    }

    // Yamadan DIŞA viskoz akılar: momentum (akışkana etkiyen −τ·n̂ işaretli
    // değil; F_v'nin kendisi) ve enerji.
    PatchFlux patch_flux(std::size_t q) const noexcept { return patch_sum_[q]; }
    double patch_turbulence(std::size_t q) const noexcept { return patch_nt_[q]; }

    double wall_distance_triangles() const noexcept { return static_cast<double>(triangles_); }

private:
    static constexpr std::size_t kStrip = 64;
    static constexpr int kAdiabaticSweeps = 3;

    enum class Side { kMirror, kAdiabatic, kIsothermal, kValue, kExternal };
    struct FaceData {
        std::size_t p0, p1, pg, cell, face;  // 1. ve 2. hücre, hayalet (dolgulu); hücre; yüz
        Vec3 n{};                            // dışa birim normal
        double area = 0.0;
        double b1 = 0.0, b2 = 0.0;           // duvarda tek yanlı türev ağırlıkları
        Vec3 D{};                            // Dx_w
        double height = 0.0;                 // (x_f − x_0)·n̂
        double w = 1.0;                      // yüz değeri = (1−w) φ₀ + w φ_g
    };
    struct PatchData {
        std::size_t block = 0;
        std::size_t dir = 0;
        Side side = Side::kMirror;
        PatchKind kind = PatchKind::kSlipWall;
        bool ambient_known = true;  // geri dönen gazın kaynağı verildi mi
        std::vector<FaceData> face;
        std::vector<std::array<double, kMaxVars>> flux;  // yüzlerin dışa akısı (toplam için)
        std::vector<double> nt[2];  // yalnız external
        bool has_gradient = false;  // external: hayalet gradyanı verildi mi
    };
    struct LinkFace {
        std::size_t d, face, right, inner;  // `right`: yüzün +d yanındaki hücre (dolgulu)
    };

    // Hücre başına bağımsız iş, hücre başına ~ns.
    template <class F>
    static void for_cells(const BlockGeometry& g, double ns, F&& f) {
        par::each(g.n[0], g.n[1] * g.n[2], ns, [&](std::size_t i) {
            for (std::size_t j = 0; j < g.n[1]; ++j) {
                for (std::size_t k = 0; k < g.n[2]; ++k) {
                    f(g.pad(i, j, k), g.cell(i, j, k));
                }
            }
        });
    }
    Vec3 centre(std::size_t b, std::size_t p) const noexcept {
        const std::size_t np = mesh_.blocks()[b].padded;
        const span_checked<const double> x(x_[b].data(), x_[b].size());
        return {x[p], x[np + p], x[2 * np + p]};
    }
    void set_centre(std::size_t b, std::size_t p, const Vec3& v) noexcept {
        const std::size_t np = mesh_.blocks()[b].padded;
        const span_checked<double> x(x_[b].data(), x_[b].size());
        for (std::size_t m = 0; m < 3; ++m) {
            x[m * np + p] = v[m];
        }
    }

    // ---- geometri --------------------------------------------------------------

    // Üç doğrusal hücrenin ağırlık merkezi ∫x|J|/∫|J| (2×2×2 Gauss, tam).
    static Vec3 centroid(const BlockGeometry& g, const Index3& c) noexcept {
        Vec3 v[8];
        const Vec3 origin = g.node(c);
        for (std::size_t q = 0; q < 8; ++q) {
            v[q] = sub(g.node({c[0] + (q & 1u), c[1] + ((q >> 1u) & 1u), c[2] + (q >> 2u)}),
                       origin);
        }
        const double h = 0.5 / std::sqrt(3.0);  // Gauss noktaları ½ ± 1/(2√3)
        Vec3 sum{0.0, 0.0, 0.0};
        double vol = 0.0;
        for (std::size_t q = 0; q < 8; ++q) {
            const double t[3] = {(q & 1u) != 0 ? 0.5 + h : 0.5 - h,
                                 ((q >> 1u) & 1u) != 0 ? 0.5 + h : 0.5 - h,
                                 (q >> 2u) != 0 ? 0.5 + h : 0.5 - h};
            Vec3 x{0.0, 0.0, 0.0};
            Vec3 e[3] = {{0.0, 0.0, 0.0}, {0.0, 0.0, 0.0}, {0.0, 0.0, 0.0}};
            for (std::size_t r = 0; r < 8; ++r) {
                const std::size_t bit[3] = {r & 1u, (r >> 1u) & 1u, r >> 2u};
                double w[3], dw[3];
                for (std::size_t m = 0; m < 3; ++m) {
                    w[m] = bit[m] != 0 ? t[m] : 1.0 - t[m];
                    dw[m] = bit[m] != 0 ? 1.0 : -1.0;
                }
                for (std::size_t m = 0; m < 3; ++m) {
                    x[m] += w[0] * w[1] * w[2] * v[r][m];
                    e[0][m] += dw[0] * w[1] * w[2] * v[r][m];
                    e[1][m] += w[0] * dw[1] * w[2] * v[r][m];
                    e[2][m] += w[0] * w[1] * dw[2] * v[r][m];
                }
            }
            const double J = dot(e[0], cross(e[1], e[2]));
            vol += J;
            for (std::size_t m = 0; m < 3; ++m) {
                sum[m] += J * x[m];
            }
        }
        return {origin[0] + sum[0] / vol, origin[1] + sum[1] / vol, origin[2] + sum[2] / vol};
    }

    void build_centres() {
        for (std::size_t b = 0; b < mesh_.blocks().size(); ++b) {
            const BlockGeometry& g = mesh_.blocks()[b];
            Index3 c{};
            for (c[0] = 0; c[0] < g.n[0]; ++c[0]) {
                for (c[1] = 0; c[1] < g.n[1]; ++c[1]) {
                    for (c[2] = 0; c[2] < g.n[2]; ++c[2]) {
                        set_centre(b, g.pad(c[0], c[1], c[2]), centroid(g, c));
                    }
                }
            }
        }
        for (const GhostLink& k : mesh_.links()) {
            for (std::size_t q = 0; q < k.layer_size; ++q) {
                set_centre(k.receiver, k.to[q], k.rotation.apply(centre(k.donor, k.from[q])));
            }
        }
    }

    // Yüzün `range`indeki her hücre: f(hücre dizini, yüz dizini).
    template <class F>
    void for_range(const FaceRange& r, F&& f) const {
        const BlockGeometry& g = mesh_.blocks()[r.block];
        const std::size_t d = face_dir(r.face);
        const auto t = face_tangents(d);
        for (std::size_t u = r.range[0][0]; u < r.range[0][1]; ++u) {
            for (std::size_t v = r.range[1][0]; v < r.range[1][1]; ++v) {
                Index3 c{};
                c[d] = face_max(r.face) ? g.n[d] - 1 : 0;
                c[t[0]] = u;
                c[t[1]] = v;
                Index3 q = c;
                q[d] += face_max(r.face) ? 1 : 0;
                f(c, q);
            }
        }
    }

    void build_links() {
        for (const Interface& f : mesh_.interfaces()) {
            for (const FaceRange* r : {&f.a, &f.b}) {
                const BlockGeometry& g = mesh_.blocks()[r->block];
                const std::size_t d = face_dir(r->face);
                for_range(*r, [&](const Index3& c, const Index3& q) {
                    const std::size_t p = g.pad(c[0], c[1], c[2]);
                    links_[r->block].push_back({d, g.face[d].index(q[0], q[1], q[2]),
                                                face_max(r->face) ? p + g.stride[d] : p, p});
                });
                link_groups_[r->block].push_back(links_[r->block].size());
            }
        }
    }

    void build_patches() {
        patches_.resize(mesh_.patches().size());
        wall_out_.resize(patches_.size());
        patch_sum_.resize(patches_.size());
        patch_nt_.assign(patches_.size(), 0.0);
        for (std::size_t q = 0; q < patches_.size(); ++q) {
            const Patch& p = mesh_.patches()[q];
            PatchData& pd = patches_[q];
            const WallSpec& wall = walls_[q];
            const BlockGeometry& g = mesh_.blocks()[p.at.block];
            pd.block = p.at.block;
            pd.dir = face_dir(p.at.face);
            pd.kind = p.kind;
            pd.ambient_known = p.kind != PatchKind::kOutletPressure || p.params.has_T;
            pd.side = p.kind == PatchKind::kExternal ? Side::kExternal
                      : !p.closed()                  ? Side::kValue
                                                     : Side::kMirror;
            const std::size_t count = p.at.length(0) * p.at.length(1);
            if (wall.thermal != WallThermal3::kNone) {
                if (p.kind != PatchKind::kSlipWall) {
                    throw std::invalid_argument("HRMA 3B viskoz: duvar kaydı duvar olmayan yamada");
                }
                pd.side = wall.thermal == WallThermal3::kAdiabatic ? Side::kAdiabatic
                                                                   : Side::kIsothermal;
                if (pd.side == Side::kIsothermal) {
                    if (wall.T.size() != 1 && wall.T.size() != count) {
                        throw MeshError("yama/parametre", "yama '" + p.name +
                                                              "': T_wall tek sayı ya da yüz hücresi "
                                                              "başına bir değer olmalı");
                    }
                    for (const double T : wall.T) {
                        if (!std::isfinite(T) || !(T > 0.0)) {
                            throw MeshError("yama/parametre",
                                            "yama '" + p.name + "': 'T_wall' sonlu ve pozitif olmalı");
                        }
                    }
                }
                wall_out_[q].assign(count, WallFace{});
            }
            if (pd.side == Side::kExternal) {
                pd.nt[0].assign(count, 0.0);
                pd.nt[1].assign(count, 0.0);
            }
            const double sign = face_max(p.at.face) ? 1.0 : -1.0;
            for_range(p.at, [&](const Index3& c, const Index3& f) {
                const FaceSet& fs = g.face[pd.dir];
                const std::size_t e = fs.index(f[0], f[1], f[2]);
                const std::size_t s = g.stride[pd.dir];
                FaceData o;
                o.p0 = g.pad(c[0], c[1], c[2]);
                const bool deep = g.n[pd.dir] >= 2;
                o.p1 = !deep ? o.p0 : (sign > 0.0 ? o.p0 - s : o.p0 + s);
                o.pg = sign > 0.0 ? o.p0 + s : o.p0 - s;
                o.cell = g.cell(c[0], c[1], c[2]);
                o.face = e;
                o.n = {sign * fs.nx[e], sign * fs.ny[e], sign * fs.nz[e]};
                o.area = fs.area[e];
                const Vec3 xf = g.face_center(pd.dir, f, {0.0, 0.0, 0.0});
                const Vec3 x0 = centre(pd.block, o.p0);
                o.height = dot(sub(xf, x0), o.n);
                if (!(o.height > 0.0)) {
                    throw MeshError("viskoz/merkez", g.label(c) + ": hücre merkezi sınır yüzünün "
                                                                  "dışında kalıyor");
                }
                Vec3 xg = xf;
                if (pd.side == Side::kMirror) {
                    for (std::size_t m = 0; m < 3; ++m) {
                        xg[m] = x0[m] + 2.0 * o.height * o.n[m];
                    }
                } else if (pd.side == Side::kAdiabatic || pd.side == Side::kIsothermal) {
                    for (std::size_t m = 0; m < 3; ++m) {
                        xg[m] = x0[m] + o.height * o.n[m];
                    }
                    const Vec3 x1 = centre(pd.block, o.p1);
                    const double s1 = o.height;
                    const double s2 = s1 + norm(sub(x1, x0));
                    o.b1 = s2 / (s1 * (s2 - s1));
                    o.b2 = -s1 / (s2 * (s2 - s1));
                    for (std::size_t m = 0; m < 3; ++m) {
                        o.D[m] = o.b1 * (x0[m] - xg[m]) + o.b2 * (x1[m] - xg[m]);
                    }
                } else if (pd.side == Side::kExternal) {
                    for (std::size_t m = 0; m < 3; ++m) {
                        xg[m] = 2.0 * xf[m] - x0[m];  // set_external gerçek noktayı yazar
                    }
                }
                set_centre(pd.block, o.pg, xg);
                pd.face.push_back(o);
            });
            pd.flux.assign(pd.face.size(), {});
            set_boundary_weights(q);
        }
    }

    void set_boundary_weights(std::size_t q) {
        PatchData& pd = patches_[q];
        if (pd.side != Side::kExternal && pd.side != Side::kValue) {
            return;
        }
        std::size_t m = 0;
        const FaceRange& at = mesh_.patches()[q].at;
        for_range(at, [&](const Index3&, const Index3& face) {
            FaceData& o = pd.face[m++];
            const Vec3 x0 = centre(pd.block, o.p0), xg = centre(pd.block, o.pg);
            if (pd.side == Side::kExternal) {
                const double full = dot(sub(xg, x0), o.n);
                if (!(full > o.height)) {
                    throw MeshError("viskoz/merkez", "verilen hayalet noktası yüzün iç yanında");
                }
                o.w = o.height / full;
            }
            build_work(pd.block, pd.dir, face,
                       {(1.0 - o.w) * x0[0] + o.w * xg[0], (1.0 - o.w) * x0[1] + o.w * xg[1],
                        (1.0 - o.w) * x0[2] + o.w * xg[2]});
        });
    }

    void build_cells(std::size_t b) {
        const BlockGeometry& g = mesh_.blocks()[b];
        const std::size_t nc = g.cells;
        const span_checked<double> coef(coef_[b].data(), coef_[b].size());
        for_cells(g, 60.0, [&](std::size_t p, std::size_t c) {
            const Vec3 x0 = centre(b, p);
            double a[3][2];
            Vec3 D[3];
            for (std::size_t d = 0; d < 3; ++d) {
                const Vec3 lo = sub(centre(b, p - g.stride[d]), x0);
                const Vec3 hi = sub(centre(b, p + g.stride[d]), x0);
                const double hm = norm(lo);
                const double hp = norm(hi);
                a[d][0] = -hp / (hm * (hm + hp));
                a[d][1] = hm / (hp * (hm + hp));
                for (std::size_t m = 0; m < 3; ++m) {
                    D[d][m] = a[d][0] * lo[m] + a[d][1] * hi[m];
                }
            }
            const double det = dot(D[0], cross(D[1], D[2]));
            if (!(det > 0.0)) {
                throw MeshError("viskoz/gradyan", g.name + ": hücre " + std::to_string(c) +
                                                      " gradyan matrisi tersinir değil");
            }
            for (std::size_t d = 0; d < 3; ++d) {
                const Vec3 col = cross(D[(d + 1) % 3], D[(d + 2) % 3]);
                for (std::size_t side = 0; side < 2; ++side) {
                    for (std::size_t m = 0; m < 3; ++m) {
                        coef[((2 * d + side) * 3 + m) * nc + c] = a[d][side] * col[m] / det;
                    }
                }
            }
        });
        Index3 c{};
        for (c[0] = 0; c[0] < g.n[0]; ++c[0]) {
            for (c[1] = 0; c[1] < g.n[1]; ++c[1]) {
                for (c[2] = 0; c[2] < g.n[2]; ++c[2]) {
                    double s = 0.0;
                    for (std::size_t d = 0; d < 3; ++d) {
                        Index3 q = c;
                        for (std::size_t side = 0; side < 2; ++side) {
                            q[d] = c[d] + side;
                            const double A = g.face[d].area[g.face[d].index(q[0], q[1], q[2])];
                            s += A * A;
                        }
                    }
                    const std::size_t id = g.cell(c[0], c[1], c[2]);
                    area2_[b][id] = s / g.volume[id];
                }
            }
        }
    }

    // İki hücresi de olan yüzlerin (iç + arayüz) sol ağırlığı.
    void build_weights(std::size_t b) {
        const BlockGeometry& g = mesh_.blocks()[b];
        const auto set = [&](std::size_t d, const Index3& q, std::size_t right) {
            const FaceSet& f = g.face[d];
            const std::size_t e = f.index(q[0], q[1], q[2]);
            const Vec3 n{f.nx[e], f.ny[e], f.nz[e]};
            const Vec3 xf = g.face_center(d, q, {0.0, 0.0, 0.0});
            const double lo = dot(sub(xf, centre(b, right - g.stride[d])), n);
            const double hi = dot(sub(centre(b, right), xf), n);
            if (!(lo > 0.0) || !(hi > 0.0)) {
                throw MeshError("viskoz/merkez", g.name + ": komşu hücre merkezleri ortak yüzün "
                                                          "aynı yanında (ağ fazla çarpık)");
            }
            const double wl = hi / (lo + hi);
            weight_[b][d][e] = wl;
            const Vec3 xl = centre(b, right - g.stride[d]), xr = centre(b, right);
            build_work(b, d, q, {wl * xl[0] + (1.0 - wl) * xr[0], wl * xl[1] + (1.0 - wl) * xr[1],
                                 wl * xl[2] + (1.0 - wl) * xr[2]});
        };
        for (std::size_t d = 0; d < 3; ++d) {
            Index3 q{};
            for (q[0] = d == 0 ? 1 : 0; q[0] < g.n[0]; ++q[0]) {
                for (q[1] = d == 1 ? 1 : 0; q[1] < g.n[1]; ++q[1]) {
                    for (q[2] = d == 2 ? 1 : 0; q[2] < g.n[2]; ++q[2]) {
                        set(d, q, g.pad(q[0], q[1], q[2]));
                    }
                }
            }
        }
        for (const Interface& f : mesh_.interfaces()) {
            for (const FaceRange* r : {&f.a, &f.b}) {
                if (r->block != b) {
                    continue;
                }
                const std::size_t d = face_dir(r->face);
                for_range(*r, [&](const Index3& c, const Index3& q) {
                    const std::size_t p = g.pad(c[0], c[1], c[2]);
                    set(d, q, face_max(r->face) ? p + g.stride[d] : p);
                });
            }
        }
    }

    // N_kj (başlık notu); `at`: yüz değerinin alındığı nokta.
    void build_work(std::size_t b, std::size_t d, const Index3& q, const Vec3& at) noexcept {
        const BlockGeometry& g = mesh_.blocks()[b];
        const std::size_t t1 = (d + 1) % 3, t2 = (d + 2) % 3;
        Index3 iB = q, iC = q, iD = q;
        ++iB[t1];
        ++iC[t1];
        ++iC[t2];
        ++iD[t2];
        const Vec3 A = g.node(q), B = sub(g.node(iB), A), C = sub(g.node(iC), A),
                   D = sub(g.node(iD), A);
        Vec3 a{}, e{}, c{}, shift{};
        const Vec3 mid = sub(g.face_center(d, q, A), sub(at, A));
        for (std::size_t m = 0; m < 3; ++m) {
            a[m] = 0.5 * (B[m] + C[m] - D[m]);
            e[m] = 0.5 * (D[m] + C[m] - B[m]);
            c[m] = C[m] - B[m] - D[m];
            shift[m] = mid[m];
        }
        const Vec3 ac = cross(a, c), ce = cross(c, e), S = g.face_vector(d, q);
        const FaceSet& f = g.face[d];
        const std::size_t count = f.area.size(), id = f.index(q[0], q[1], q[2]);
        for (std::size_t k = 0; k < 3; ++k) {
            for (std::size_t j = 0; j < 3; ++j) {
                work_[b][d][(3 * k + j) * count + id] =
                    shift[k] * S[j] + (a[k] * ac[j] + e[k] * ce[j]) / 12.0;
            }
        }
    }

    void build_distance() {
        std::vector<char> is_wall(mesh_.patches().size(), 0);
        for (std::size_t q = 0; q < is_wall.size(); ++q) {
            is_wall[q] = walls_[q].thermal != WallThermal3::kNone ? 1 : 0;
        }
        const WallTree tree(wall_triangles(mesh_, is_wall));
        if (tree.empty()) {
            throw MeshError("viskoz/duvar",
                            "SA duvar uzaklığı ister ama ağda kaymaz duvar yaması yok");
        }
        triangles_ = tree.size();
        for (std::size_t b = 0; b < mesh_.blocks().size(); ++b) {
            const BlockGeometry& g = mesh_.blocks()[b];
            dist_[b].assign(g.cells, 0.0);
            for_cells(g, 500.0, [&](std::size_t p, std::size_t c) {
                dist_[b][c] = tree.distance(centre(b, p));
                if (!(dist_[b][c] > 0.0)) {
                    throw MeshError("viskoz/duvar", g.name + ": duvara uzaklığı sıfır olan hücre");
                }
            });
        }
    }

    // ---- alanlar ve hayaletler ---------------------------------------------------

    void load(std::size_t b, const std::vector<double>& prim, const double* rnt) {
        const BlockGeometry& g = mesh_.blocks()[b];
        const std::size_t np = g.padded;
        const span_checked<const double> w(prim.data(), prim.size());
        const span_checked<double> q(q_[b].data(), q_[b].size());
        const span_checked<const double> t(rnt, rnt != nullptr ? mesh_.cells() : 0);
        for_cells(g, 5.0, [&](std::size_t p, std::size_t c) {
            const double rho = w[p];
            q[p] = w[np + p];
            q[np + p] = w[2 * np + p];
            q[2 * np + p] = w[3 * np + p];
            q[kT * np + p] = w[4 * np + p] / (rho * R_);
            if (cfg_.turbulent) {
                const double nt = t[mesh_.offset(b) + c] / rho;
                q[kRho * np + p] = rho;
                q[kNt * np + p] = nt;
                nt_[b][p] = nt;
            }
        });
    }

    void exchange_fields() noexcept {
        for (const GhostLink& k : mesh_.links()) {
            const std::size_t nr = mesh_.blocks()[k.receiver].padded;
            const std::size_t nd = mesh_.blocks()[k.donor].padded;
            const span_checked<double> out(q_[k.receiver].data(), q_[k.receiver].size());
            const span_checked<const double> in(q_[k.donor].data(), q_[k.donor].size());
            par::items(k.layer_size, 10.0, [&](std::size_t q) {
                const std::size_t t = k.to[q], f = k.from[q];
                const Vec3 u = k.rotation.apply({in[f], in[nd + f], in[2 * nd + f]});
                out[t] = u[0];
                out[nr + t] = u[1];
                out[2 * nr + t] = u[2];
                for (std::size_t v = kT; v < fields_; ++v) {
                    out[v * nr + t] = in[v * nd + f];
                }
            });
            for (std::size_t q = 0; cfg_.turbulent && q < k.to.size(); ++q) {
                nt_[k.receiver][k.to[q]] = nt_[k.donor][k.from[q]];
            }
        }
    }

    void fill_patch(std::size_t index, const std::vector<double>& face) {
        PatchData& pd = patches_[index];
        const BlockGeometry& g = mesh_.blocks()[pd.block];
        const std::size_t np = g.padded;
        const span_checked<const double> w(face.data(), face.size());
        const std::size_t count = pd.face.size();
        const span_checked<double> q(q_[pd.block].data(), q_[pd.block].size());
        const WallSpec& wall = walls_[index];
        par::items(pd.face.size(), 25.0, [&](std::size_t m) {
            const FaceData& f = pd.face[m];
            const std::size_t far = f.pg > f.p0 ? f.pg + g.stride[pd.dir] : f.pg - g.stride[pd.dir];
            double nt_near = 0.0, nt_far = 0.0;
            if (cfg_.turbulent) {
                nt_near = nt_[pd.block][f.p0];
                nt_far = nt_[pd.block][f.p1];
            }
            switch (pd.side) {
                case Side::kMirror: {
                    const Vec3 u{q[f.p0], q[np + f.p0], q[2 * np + f.p0]};
                    const double un = dot(u, f.n);
                    for (std::size_t a = 0; a < 3; ++a) {
                        q[a * np + f.pg] = u[a] - 2.0 * un * f.n[a];
                    }
                    for (std::size_t v = kT; v < fields_; ++v) {
                        q[v * np + f.pg] = q[v * np + f.p0];
                    }
                    break;
                }
                case Side::kAdiabatic:
                case Side::kIsothermal: {
                    const double T0 = q[kT * np + f.p0];
                    const double Tw =
                        pd.side == Side::kIsothermal
                            ? wall.T[wall.T.size() == 1 ? 0 : m]
                            : (f.b1 * T0 + f.b2 * q[kT * np + f.p1]) / (f.b1 + f.b2);
                    set_wall(pd, f, Tw, q, np);
                    nt_near = -nt_near;  // duvarda ν̃ = 0: tek (antisimetrik) uzantı
                    nt_far = -nt_far;
                    break;
                }
                case Side::kValue:
                case Side::kExternal: {
                    const double rho = w[m];
                    const double T = w[4 * count + m] / (rho * R_);
                    for (std::size_t a = 0; a < 3; ++a) {
                        q[a * np + f.pg] = w[(a + 1) * count + m];
                    }
                    q[kT * np + f.pg] = T;
                    if (cfg_.turbulent) {
                        if (pd.side == Side::kExternal) {
                            nt_near = pd.nt[0][m];
                            nt_far = pd.nt[1][m];
                        } else {
                            const double un = q[f.pg] * f.n[0] + q[np + f.pg] * f.n[1] +
                                              q[2 * np + f.pg] * f.n[2];
                            // Akış içeri giriyorsa serbest akım ν̃'si. Basınç çıkışında
                            // ortam sıcaklığı verilmişse emilen gaz o ortamdır; verilmemişse
                            // ν̃'si bilinmez, iç değer tutulur (2B ile aynı). İç değeri geri
                            // beslemek çıkış girdabında ν̃/ν'yü 7,6e10'a çıkardı (A16).
                            if (un < 0.0 && pd.ambient_known) {
                                nt_near = cfg_.sa_ratio * cfg_.mu(T) / rho;
                            }
                            nt_far = nt_near;
                        }
                        q[kRho * np + f.pg] = rho;
                        q[kNt * np + f.pg] = nt_near;
                    }
                    break;
                }
            }
            if (cfg_.turbulent) {
                nt_[pd.block][f.pg] = nt_near;
                nt_[pd.block][far] = nt_far;
            }
        });
    }

    void set_wall(const PatchData& pd, const FaceData& f, double Tw, const span_checked<double>& q,
                  std::size_t np) const {
        if (!std::isfinite(Tw) || !(Tw > 0.0)) {
            throw euler::NonPhysicalState(
                "HRMA 3B viskoz: adyabatik duvar sıcaklığı pozitif değil (blok " +
                mesh_.blocks()[pd.block].name + ", hücre " + std::to_string(f.cell) + ")");
        }
        q[f.pg] = 0.0;
        q[np + f.pg] = 0.0;
        q[2 * np + f.pg] = 0.0;
        q[kT * np + f.pg] = Tw;
        if (cfg_.turbulent) {
            // ∂p/∂n = 0: ρ_w = ρ₀T₀/T_w.
            q[kRho * np + f.pg] = q[kRho * np + f.p0] * q[kT * np + f.p0] / Tw;
            q[kNt * np + f.pg] = 0.0;
        }
    }

    Vec3 cell_gradient(std::size_t b, const double* phi, std::size_t p, std::size_t c) const noexcept {
        const BlockGeometry& g = mesh_.blocks()[b];
        const double* a = coef_[b].data();
        Vec3 out{0.0, 0.0, 0.0};
        for (std::size_t d = 0; d < 3; ++d) {
            const double lo = phi[p - g.stride[d]] - phi[p];
            const double hi = phi[p + g.stride[d]] - phi[p];
            for (std::size_t m = 0; m < 3; ++m) {
                out[m] += a[((2 * d) * 3 + m) * g.cells + c] * lo +
                          a[((2 * d + 1) * 3 + m) * g.cells + c] * hi;
            }
        }
        return out;
    }

    // Eğik ağda adyabatik duvar: g_t·Dx_w payı hücre gradyanından okunur; T_w
    // o gradyana girdiği için sabit nokta kısa Jacobi süpürmesiyle aranır
    // (sonuç yama sırasından bağımsızdır). Dik ağda ilk değer zaten tamdır.
    void solve_adiabatic() {
        std::vector<double>& next = scratch_;
        std::size_t count = 0;
        for (const PatchData& pd : patches_) {
            count += pd.side == Side::kAdiabatic ? pd.face.size() : 0;
        }
        next.resize(count);
        for (int sweep = 0; sweep < kAdiabaticSweeps; ++sweep) {
            std::size_t from = 0;
            for (const PatchData& pd : patches_) {
                if (pd.side != Side::kAdiabatic) {
                    continue;
                }
                const std::size_t np = mesh_.blocks()[pd.block].padded;
                const double* T = q_[pd.block].data() + kT * np;
                par::items(pd.face.size(), 25.0, [&](std::size_t m) {
                    const FaceData& f = pd.face[m];
                    const Vec3 gt = tangential(cell_gradient(pd.block, T, f.p0, f.cell), f.n);
                    next[from + m] = (f.b1 * T[f.p0] + f.b2 * T[f.p1] - dot(gt, f.D)) /
                                     (f.b1 + f.b2);
                });
                from += pd.face.size();
            }
            std::size_t at = 0;
            for (const PatchData& pd : patches_) {
                if (pd.side != Side::kAdiabatic) {
                    continue;
                }
                const std::size_t np = mesh_.blocks()[pd.block].padded;
                const span_checked<double> q(q_[pd.block].data(), q_[pd.block].size());
                par::items(pd.face.size(), 8.0, [&](std::size_t m) {
                    set_wall(pd, pd.face[m], next[at + m], q, np);
                });
                at += pd.face.size();
            }
        }
    }
    static Vec3 tangential(const Vec3& g, const Vec3& n) noexcept {
        const double gn = dot(g, n);
        return {g[0] - gn * n[0], g[1] - gn * n[1], g[2] - gn * n[2]};
    }

    void cell_gradients(std::size_t b) noexcept {
        const BlockGeometry& g = mesh_.blocks()[b];
        const std::size_t np = g.padded;
        const span_checked<const double> coef(coef_[b].data(), coef_[b].size());
        const span_checked<const double> q(q_[b].data(), q_[b].size());
        const span_checked<double> out(grad_[b].data(), grad_[b].size());
        par::each(g.n[0], g.n[1] * g.n[2], 20.0, [&](std::size_t i) {
            for (std::size_t j = 0; j < g.n[1]; ++j) {
                for (std::size_t k0 = 0; k0 < g.n[2]; k0 += kStrip) {
                    const std::size_t n = std::min(kStrip, g.n[2] - k0);
                    const std::size_t p = g.pad(i, j, k0);
                    const std::size_t c = g.cell(i, j, k0);
                    const double* a[18];
                    for (std::size_t m = 0; m < 18; ++m) {
                        a[m] = coef.subspan(m * g.cells + c, n).data();
                    }
                    for (std::size_t f = 0; f < fields_; ++f) {
                        const double* phi = q.subspan(f * np + p, n).data();
                        double diff[6][kStrip];
                        for (std::size_t d = 0; d < 3; ++d) {
                            const double* lo = q.subspan(f * np + p - g.stride[d], n).data();
                            const double* hi = q.subspan(f * np + p + g.stride[d], n).data();
                            for (std::size_t k = 0; k < n; ++k) {
                                diff[2 * d][k] = lo[k] - phi[k];
                                diff[2 * d + 1][k] = hi[k] - phi[k];
                            }
                        }
                        for (std::size_t m = 0; m < 3; ++m) {
                            double* o = out.subspan((3 * f + m) * np + p, n).data();
                            const double *a0 = a[m], *a1 = a[3 + m], *a2 = a[6 + m],
                                         *a3 = a[9 + m], *a4 = a[12 + m], *a5 = a[15 + m];
                            for (std::size_t k = 0; k < n; ++k) {
                                o[k] = a0[k] * diff[0][k] + a1[k] * diff[1][k] +
                                       (a2[k] * diff[2][k] + a3[k] * diff[3][k]) +
                                       (a4[k] * diff[4][k] + a5[k] * diff[5][k]);
                            }
                        }
                    }
                }
            }
        });
    }

    // Arayüz hayaletlerine gradyan: ∂u_a/∂x_b iki dizinde de döner.
    void exchange_gradients() noexcept {
        for (const GhostLink& k : mesh_.links()) {
            const std::size_t nr = mesh_.blocks()[k.receiver].padded;
            const std::size_t nd = mesh_.blocks()[k.donor].padded;
            const span_checked<double> out(grad_[k.receiver].data(), grad_[k.receiver].size());
            const span_checked<const double> in(grad_[k.donor].data(), grad_[k.donor].size());
            par::items(k.layer_size, 40.0, [&](std::size_t q) {
                const std::size_t t = k.to[q], f = k.from[q];
                Vec3 row[3];
                for (std::size_t a = 0; a < 3; ++a) {
                    row[a] = k.rotation.apply({in[3 * a * nd + f], in[(3 * a + 1) * nd + f],
                                               in[(3 * a + 2) * nd + f]});
                }
                for (std::size_t m = 0; m < 3; ++m) {
                    const Vec3 u = k.rotation.apply({row[0][m], row[1][m], row[2][m]});
                    for (std::size_t a = 0; a < 3; ++a) {
                        out[(3 * a + m) * nr + t] = u[a];
                    }
                }
                for (std::size_t v = kT; v < fields_; ++v) {
                    const Vec3 u = k.rotation.apply({in[3 * v * nd + f], in[(3 * v + 1) * nd + f],
                                                     in[(3 * v + 2) * nd + f]});
                    for (std::size_t m = 0; m < 3; ++m) {
                        out[(3 * v + m) * nr + t] = u[m];
                    }
                }
            });
        }
    }

    // μ ve μ_t: iç hücreler + arayüz ve sınır hayaletleri (duvarda μ_t = 0).
    void viscosities(std::size_t b) noexcept {
        const BlockGeometry& g = mesh_.blocks()[b];
        const std::size_t np = g.padded;
        const span_checked<const double> q(q_[b].data(), q_[b].size());
        const auto one = [&](std::size_t p) {
                mu_[b][p] = cfg_.mu(q[kT * np + p]);
                if (cfg_.turbulent) {
                    mut_[b][p] =
                        viscous::sa_eddy_viscosity(q[kRho * np + p], q[kNt * np + p], mu_[b][p]);
                }
        };
        for_cells(g, 15.0, [&](std::size_t p, std::size_t) { one(p); });
        par::items(links_[b].size(), 20.0, [&](std::size_t m) {
            const LinkFace& f = links_[b][m];
            one(f.right == f.inner ? f.inner - g.stride[f.d] : f.right);
        });
        for (const PatchData& pd : patches_) {
            if (pd.block == b) {
                par::items(pd.face.size(), 20.0, [&](std::size_t m) { one(pd.face[m].pg); });
            }
        }
    }

    // ---- yüz akıları ---------------------------------------------------------------

    // [r0, r0 + n) sağ hücreleri ile sollarındaki hücreler arasındaki yüzler.
    template <bool kTurb>
    void strip(std::size_t b, std::size_t d, std::size_t e0, std::size_t r0, std::size_t n,
               const std::vector<double>* mass) noexcept {
        const BlockGeometry& g = mesh_.blocks()[b];
        const FaceSet& fs = g.face[d];
        const std::size_t np = g.padded;
        const std::size_t l0 = r0 - g.stride[d];
        const auto row = [&](const std::vector<double>& v, std::size_t at) noexcept {
                return span_checked<const double>(v.data(), v.size()).subspan(at, n).data();
        };
        const double *nx = row(fs.nx, e0), *ny = row(fs.ny, e0), *nz = row(fs.nz, e0);
        const double* area = row(fs.area, e0);
        const double* w = row(weight_[b][d], e0);
        double ex[kStrip], ey[kStrip], ez[kStrip], ien[kStrip];
        {
            const double *xl = row(x_[b], l0), *xr = row(x_[b], r0);
            const double *yl = row(x_[b], np + l0), *yr = row(x_[b], np + r0);
            const double *zl = row(x_[b], 2 * np + l0), *zr = row(x_[b], 2 * np + r0);
            for (std::size_t k = 0; k < n; ++k) {
                ex[k] = xr[k] - xl[k];
                ey[k] = yr[k] - yl[k];
                ez[k] = zr[k] - zl[k];
                ien[k] = 1.0 / (ex[k] * nx[k] + ey[k] * ny[k] + ez[k] * nz[k]);
            }
        }
        constexpr std::size_t nf = kTurb ? 6 : 4;
        double gr[nf][3][kStrip], val[nf][kStrip];
        for (std::size_t f = 0; f < nf; ++f) {
            const double *pl = row(q_[b], f * np + l0), *pr = row(q_[b], f * np + r0);
            for (std::size_t k = 0; k < n; ++k) {
                val[f][k] = w[k] * pl[k] + (1.0 - w[k]) * pr[k];
            }
            if (f == kRho) {
                continue;  // ρ'nun yüz gradyanı kullanılmaz
            }
            const double *gl[3], *gg[3];
            for (std::size_t m = 0; m < 3; ++m) {
                gl[m] = row(grad_[b], (3 * f + m) * np + l0);
                gg[m] = row(grad_[b], (3 * f + m) * np + r0);
            }
            for (std::size_t k = 0; k < n; ++k) {
                const double a = w[k] * gl[0][k] + (1.0 - w[k]) * gg[0][k];
                const double c = w[k] * gl[1][k] + (1.0 - w[k]) * gg[1][k];
                const double z = w[k] * gl[2][k] + (1.0 - w[k]) * gg[2][k];
                const double s =
                    ((pr[k] - pl[k]) - (a * ex[k] + c * ey[k] + z * ez[k])) * ien[k];
                gr[f][0][k] = a + s * nx[k];
                gr[f][1][k] = c + s * ny[k];
                gr[f][2][k] = z + s * nz[k];
            }
        }
        double mu[kStrip], eff[kStrip], cond[kStrip];
        for (std::size_t k = 0; k < n; ++k) {
            mu[k] = cfg_.mu(val[kT][k]);
        }
        const double *tl = row(mut_[b], l0), *tr = row(mut_[b], r0);
        for (std::size_t k = 0; k < n; ++k) {
            const double mt = kTurb ? w[k] * tl[k] + (1.0 - w[k]) * tr[k] : 0.0;
            eff[k] = mu[k] + mt;
            cond[k] = cfg_.gas.conductivity(mu[k], mt);
        }
        const double* nk[9];
        for (std::size_t m = 0; m < 9; ++m) {
            nk[m] = row(work_[b][d], m * fs.area.size() + e0);
        }
        double out[kMaxVars][kStrip];
        for (std::size_t k = 0; k < n; ++k) {
            const double lam =
                viscous::kStokesBulk * (gr[0][0][k] + gr[1][1][k] + gr[2][2][k]);
            const double tx = eff[k] * (2.0 * gr[0][0][k] * nx[k] +
                                        (gr[0][1][k] + gr[1][0][k]) * ny[k] +
                                        (gr[0][2][k] + gr[2][0][k]) * nz[k] - lam * nx[k]);
            const double ty = eff[k] * ((gr[1][0][k] + gr[0][1][k]) * nx[k] +
                                        2.0 * gr[1][1][k] * ny[k] +
                                        (gr[1][2][k] + gr[2][1][k]) * nz[k] - lam * ny[k]);
            const double tz = eff[k] * ((gr[2][0][k] + gr[0][2][k]) * nx[k] +
                                        (gr[2][1][k] + gr[1][2][k]) * ny[k] +
                                        2.0 * gr[2][2][k] * nz[k] - lam * nz[k]);
            const double heat = cond[k] * (gr[kT][0][k] * nx[k] + gr[kT][1][k] * ny[k] +
                                           gr[kT][2][k] * nz[k]);
            // τ : (G N): yüz ortası kayması ve bükülme (başlık notu).
            double skew = 0.0;
            for (std::size_t j = 0; j < 3; ++j) {
                for (std::size_t i = 0; i < 3; ++i) {
                    const double t = eff[k] * (gr[i][j][k] + gr[j][i][k] - (i == j ? lam : 0.0));
                    skew += t * (gr[i][0][k] * nk[j][k] + gr[i][1][k] * nk[3 + j][k] +
                                 gr[i][2][k] * nk[6 + j][k]);
                }
            }
            out[1][k] = tx * area[k];
            out[2][k] = ty * area[k];
            out[3][k] = tz * area[k];
            out[4][k] = (tx * val[0][k] + ty * val[1][k] + tz * val[2][k] + heat) * area[k] + skew;
        }
        if constexpr (kTurb) {
            const double* m = row(*mass, e0);
            const std::vector<double>& nt = nt_[b];
            const double *a0 = row(nt, l0 - g.stride[d]), *a1 = row(nt, l0), *a2 = row(nt, r0),
                         *a3 = row(nt, r0 + g.stride[d]);
            for (std::size_t k = 0; k < n; ++k) {
                const double dn = gr[kNt][0][k] * nx[k] + gr[kNt][1][k] * ny[k] +
                                  gr[kNt][2][k] * nz[k];
                out[5][k] = sa_face_diffusion(val[kRho][k], val[kNt][k], mu[k], dn) * area[k] -
                            m[k] * sa_face_value(m[k], a0[k], a1[k], a2[k], a3[k], cfg_.sa_scheme);
            }
        }
        const span_checked<double> acc(acc_[b].data(), acc_[b].size());
        // Satır sayısı derleme zamanında: türbülanssız kolda out[5] doldurulmaz
        // ve hiç okunmaz (GCC 13 maybe-uninitialized; vars_ == kDolu).
        constexpr std::size_t kDolu = kTurb ? 6 : 5;
        for (std::size_t v = 1; v < kDolu; ++v) {
            double* lo = acc.subspan(v * np + l0, n).data();
            for (std::size_t k = 0; k < n; ++k) {
                lo[k] += out[v][k];
            }
            double* hi = acc.subspan(v * np + r0, n).data();
            for (std::size_t k = 0; k < n; ++k) {
                hi[k] -= out[v][k];
            }
        }
    }

    template <bool kTurb>
    void sweep(std::size_t b, const std::array<std::vector<double>, 3>* mass) noexcept {
        const BlockGeometry& g = mesh_.blocks()[b];
        for (std::size_t d = 0; d < 3; ++d) {
            const std::vector<double>* m = kTurb ? &(*mass)[d] : nullptr;
            const std::size_t k1 = d == 2 ? 1 : 0;
            // Akının toplandığı yöne dik bölünme (e3_residual.hpp başlık notu).
            const bool split_j = d == 0;
            const std::size_t rows = split_j ? g.n[1] : g.n[0];
            par::rows(rows, 80.0 * static_cast<double>(g.cells / rows), [&](const par::Range& part) {
                for (std::size_t i = split_j ? 1 : part.lo; i < (split_j ? g.n[0] : part.hi); ++i) {
                    for (std::size_t j = split_j ? part.lo : (d == 1 ? 1 : 0);
                         j < (split_j ? part.hi : g.n[1]); ++j) {
                        for (std::size_t k0 = k1; k0 < g.n[2]; k0 += kStrip) {
                            strip<kTurb>(b, d, g.face[d].index(i, j, k0), g.pad(i, j, k0),
                                         std::min(kStrip, g.n[2] - k0), m);
                        }
                    }
                }
            });
        }
        // Arayüzün bir yanındaki yüzler ayrı hücrelere yazar; yanlar sırayla işlenir.
        const std::vector<std::size_t>& group = link_groups_[b];
        for (std::size_t s = 1; s < group.size(); ++s) {
            par::items(group[s] - group[s - 1], 150.0, [&](std::size_t q) {
                const LinkFace& f = links_[b][group[s - 1] + q];
                strip<kTurb>(b, f.d, f.face, f.right, 1, kTurb ? &(*mass)[f.d] : nullptr);
            });
        }
    }

    // Fiziksel sınır yüzleri: dışa akı F → acc_[iç hücre] += F.
    void patch_faces(std::size_t index, const std::vector<std::vector<double>>& prim,
                     const std::vector<std::array<std::vector<double>, 3>>& mass) {
        PatchData& pd = patches_[index];
        const BlockGeometry& g = mesh_.blocks()[pd.block];
        const std::size_t np = g.padded;
        const span_checked<const double> q(q_[pd.block].data(), q_[pd.block].size());
        const span_checked<const double> gr(grad_[pd.block].data(), grad_[pd.block].size());
        const span_checked<double> acc(acc_[pd.block].data(), acc_[pd.block].size());
        const bool turb = cfg_.turbulent;
        par::items(pd.face.size(), 120.0, [&](std::size_t m) {
            const FaceData& f = pd.face[m];
            std::array<double, kMaxVars>& F = pd.flux[m];
            F.fill(0.0);
            const auto grad = [&](std::size_t v) noexcept {
                return Vec3{gr[3 * v * np + f.p0], gr[(3 * v + 1) * np + f.p0],
                            gr[(3 * v + 2) * np + f.p0]};
            };
            const auto at = [&](std::size_t v, std::size_t p) noexcept { return q[v * np + p]; };
            if (pd.side == Side::kMirror) {
                if (!(f.area > 0.0)) {
                    return;
                }
                // Simetri: teğet gerilme ve ısı sıfır; normal gerilme kalır (dilimde
                // çevresel τ_θθ budur). ∂u_n/∂n = (0 − u_n)/h.
                const Vec3 u{at(0, f.p0), at(1, f.p0), at(2, f.p0)};
                const double dn = -dot(u, f.n) / f.height;
                double inner = 0.0, div = 0.0;
                for (std::size_t a = 0; a < 3; ++a) {
                    const Vec3 ga = grad(a);
                    inner += f.n[a] * dot(ga, f.n);
                    div += ga[a];
                }
                const double mu = mu_[pd.block][f.p0] + mut_[pd.block][f.p0];
                const double tn =
                    mu * (2.0 * dn - viscous::kStokesBulk * (div - inner + dn)) * f.area;
                for (std::size_t a = 0; a < 3; ++a) {
                    F[a + 1] = tn * f.n[a];
                }
            } else if (pd.side == Side::kAdiabatic || pd.side == Side::kIsothermal) {
                const double Dn = dot(f.D, f.n);
                const auto slope = [&](std::size_t v) noexcept {
                    const double wall = at(v, f.pg);
                    return f.b1 * (at(v, f.p0) - wall) + f.b2 * (at(v, f.p1) - wall);
                };
                const Vec3 du{slope(0) / Dn, slope(1) / Dn, slope(2) / Dn};  // ∂u/∂n̂
                const double Tw = at(kT, f.pg);
                const double mu = cfg_.mu(Tw);
                const double un = dot(du, f.n);
                WallFace& w = wall_out_[index][m];
                Vec3 t{};
                for (std::size_t a = 0; a < 3; ++a) {
                    // τ·n̂, ∇u = ∂u/∂n ⊗ n̂: μ[∂u/∂n + (1 − ⅔)(∂u_n/∂n) n̂]
                    t[a] = mu * (du[a] + (1.0 - viscous::kStokesBulk) * un * f.n[a]);
                    F[a + 1] = t[a] * f.area;
                }
                const Vec3 ts = tangential(t, f.n);
                w.shear = {-ts[0], -ts[1], -ts[2]};
                w.q = 0.0;
                if (pd.side == Side::kIsothermal) {
                    double ds = slope(kT);
                    if (walls_[index].T.size() > 1) {
                        ds -= dot(tangential(grad(kT), f.n), f.D);
                    }
                    w.q = -cfg_.gas.conductivity(mu, 0.0) * ds / Dn;
                    F[4] = -w.q * f.area;
                }
                w.T = Tw;
                w.mu = mu;
                w.rho = prim[pd.block][f.p0] * at(kT, f.p0) / Tw;  // ∂p/∂n = 0
                w.height = f.height;
                if (turb) {
                    F[5] = sa_face_diffusion(at(kRho, f.pg), 0.0, mu, slope(kNt) / Dn) * f.area;
                }
            } else {
                const Vec3 e = sub(centre(pd.block, f.pg), centre(pd.block, f.p0));
                const double ien = 1.0 / dot(e, f.n);
                // 'external' yüzde hayalet gradyanı verilmemişse hücre gradyanı yüze
                // doğrusal uzatılır: yalnız ilk hücreninkiyle akı hatası O(h) olur ve
                // çözüm birinci mertebeye iner (ÖLÇÜLDÜ: L2 1,4–1,7). Giriş/çıkışta
                // sınır durumu zaten yüz değeridir; orada uzatılmaz.
                const double ext = pd.side == Side::kExternal && f.p1 != f.p0 && !pd.has_gradient
                                       ? f.height / dot(sub(centre(pd.block, f.p0),
                                                            centre(pd.block, f.p1)), f.n)
                                       : 0.0;
                const auto corrected = [&](std::size_t v) noexcept {
                    Vec3 a = grad(v);
                    for (std::size_t c = 0; c < 3; ++c) {
                        a[c] = pd.has_gradient
                                   ? (1.0 - f.w) * a[c] + f.w * gr[(3 * v + c) * np + f.pg]
                                   : a[c] + ext * (a[c] - gr[(3 * v + c) * np + f.p1]);
                    }
                    const double s = (at(v, f.pg) - at(v, f.p0) - dot(a, e)) * ien;
                    for (std::size_t c = 0; c < 3; ++c) {
                        a[c] += s * f.n[c];
                    }
                    return a;
                };
                const auto value = [&](std::size_t v) noexcept {
                    return (1.0 - f.w) * at(v, f.p0) + f.w * at(v, f.pg);
                };
                const Vec3 gu[3] = {corrected(0), corrected(1), corrected(2)};
                const double mu = cfg_.mu(value(kT));
                const double mt = turb ? (1.0 - f.w) * mut_[pd.block][f.p0] +
                                             f.w * mut_[pd.block][f.pg]
                                       : 0.0;
                const double lam = viscous::kStokesBulk * (gu[0][0] + gu[1][1] + gu[2][2]);
                double work = 0.0;
                for (std::size_t a = 0; a < 3; ++a) {
                    const double t =
                        (mu + mt) * (dot(gu[a], f.n) + gu[0][a] * f.n[0] + gu[1][a] * f.n[1] +
                                     gu[2][a] * f.n[2] - lam * f.n[a]);
                    F[a + 1] = t * f.area;
                    work += t * value(a);
                }
                F[4] = (work + cfg_.gas.conductivity(mu, mt) * dot(corrected(kT), f.n)) * f.area;
                const double side = f.pg > f.p0 ? 1.0 : -1.0;  // N, +d yönlü S iledir
                const std::vector<double>& N = work_[pd.block][pd.dir];
                const std::size_t total_faces = N.size() / 9;
                for (std::size_t j = 0; j < 3; ++j) {
                    for (std::size_t i = 0; i < 3; ++i) {
                        const double t = (mu + mt) * (gu[i][j] + gu[j][i] - (i == j ? lam : 0.0));
                        for (std::size_t k = 0; k < 3; ++k) {
                            F[4] += side * t * gu[i][k] * N[(3 * k + j) * total_faces + f.face];
                        }
                    }
                }
                if (turb) {
                    const double raw = mass[pd.block][pd.dir][f.face];
                    const double out = f.pg > f.p0 ? raw : -raw;  // dışa kütle akısı
                    const std::vector<double>& nt = nt_[pd.block];
                    const std::size_t s = g.stride[pd.dir];
                    const std::size_t far = f.pg > f.p0 ? f.pg + s : f.pg - s;
                    F[5] = sa_face_diffusion(value(kRho), value(kNt), mu, dot(corrected(kNt), f.n)) *
                               f.area -
                           out * sa_face_value(out, nt[f.p1], nt[f.p0], nt[f.pg], nt[far],
                                               cfg_.sa_scheme);
                }
            }
            for (std::size_t v = 1; v < vars_; ++v) {
                acc[v * np + f.p0] += F[v];
            }
        });
        // Yayımlanan yama toplamı seri sırada.
        PatchFlux total;
        double total_nt = 0.0;
        for (const std::array<double, kMaxVars>& F : pd.flux) {
            for (std::size_t a = 0; a < 3; ++a) {
                total.momentum[a] += F[a + 1];
            }
            total.energy += F[4];
            total_nt += F[5];
        }
        patch_sum_[index] = total;
        patch_nt_[index] = total_nt;
    }

    SaCell sa_at(std::size_t b, std::size_t p, std::size_t c) const noexcept {
        const std::size_t np = mesh_.blocks()[b].padded;
        const span_checked<const double> gr(grad_[b].data(), grad_[b].size());
        const span_checked<const double> q(q_[b].data(), q_[b].size());
        const auto G = [&](std::size_t f, std::size_t m) noexcept {
            return gr[(3 * f + m) * np + p];
        };
        const double wx = G(2, 1) - G(1, 2);
        const double wy = G(0, 2) - G(2, 0);
        const double wz = G(1, 0) - G(0, 1);
        const double omega = std::sqrt(wx * wx + wy * wy + wz * wz);
        double grad2 = 0.0, cross_ = 0.0;
        for (std::size_t m = 0; m < 3; ++m) {
            grad2 += G(kNt, m) * G(kNt, m);
            cross_ += G(kNt, m) * G(kRho, m);
        }
        return sa_cell(q[kRho * np + p], q[kNt * np + p], mu_[b][p], omega, dist_[b][c], grad2,
                       cross_);
    }

    void finish(std::size_t b, double* rate) const noexcept {
        const BlockGeometry& g = mesh_.blocks()[b];
        const std::size_t total = mesh_.cells();
        const span_checked<const double> acc(acc_[b].data(), acc_[b].size());
        const span_checked<double> out(rate, vars_ * total);
        for_cells(g, cfg_.turbulent ? 50.0 : 6.0, [&](std::size_t p, std::size_t c) {
            const double iv = 1.0 / g.volume[c];
            const std::size_t at = mesh_.offset(b) + c;
            for (std::size_t v = 1; v < kVars; ++v) {
                out[v * total + at] += acc[v * g.padded + p] * iv;
            }
            if (cfg_.turbulent) {
                out[5 * total + at] = acc[5 * g.padded + p] * iv + sa_at(b, p, c).rate;
            }
        });
    }

    const Mesh& mesh_;
    std::vector<WallSpec> walls_;
    ViscousConfig cfg_;
    double R_;
    std::size_t fields_ = 4;
    std::size_t vars_ = kVars;
    std::size_t triangles_ = 0;
    std::vector<std::vector<double>> x_, q_, grad_, coef_, acc_, mu_, mut_, area2_, nt_, dist_;
    std::vector<std::array<std::vector<double>, 3>> weight_, work_;
    std::vector<std::vector<LinkFace>> links_;
    std::vector<std::vector<std::size_t>> link_groups_;  // links_ içinde arayüz sınırları
    std::vector<PatchData> patches_;
    std::vector<std::vector<WallFace>> wall_out_;
    std::vector<PatchFlux> patch_sum_;
    std::vector<double> patch_nt_;
    std::vector<double> scratch_;
};

// Euler + viskoz (+ SA) kalıntısı: Residual3 ile aynı arayüz, 5 ya da 6 bilinmeyen.
class NsResidual3 {
public:
    NsResidual3(Mesh mesh, const Config3& cfg, std::vector<WallSpec> walls,
                const ViscousConfig& visc)
        : euler_(std::move(mesh), cfg),
          viscous_(euler_.mesh(), std::move(walls), visc, cfg.gas.R) {
        std::vector<char> noslip;
        for (const WallSpec& w : viscous_.walls()) {
            noslip.push_back(w.thermal != WallThermal3::kNone ? 1 : 0);
        }
        euler_.set_noslip(std::move(noslip));
        euler_.record_mass_flux(visc.turbulent);
        zero_rate_.assign(viscous_.vars() * cells(), 0.0);
    }
    NsResidual3(const NsResidual3&) = delete;
    NsResidual3& operator=(const NsResidual3&) = delete;

    std::size_t vars() const noexcept { return viscous_.vars(); }
    bool turbulent() const noexcept { return viscous_.config().turbulent; }
    const Mesh& mesh() const noexcept { return euler_.mesh(); }
    const Config3& config() const noexcept { return euler_.config(); }
    std::size_t cells() const noexcept { return euler_.cells(); }
    const std::vector<std::vector<double>>& primitives() const noexcept {
        return euler_.primitives();
    }
    const Residual3& inviscid() const noexcept { return euler_; }
    const Viscous3& viscous() const noexcept { return viscous_; }

    void set_external(std::size_t patch, const double* w, const double* xyz, const double* nt,
                      const double* gradient) {
        euler_.set_external(patch, w);
        viscous_.set_external(patch, xyz, nt, gradient);
    }
    // Zamana bağlı sınır (Residual3::set_patch_params).
    void set_patch_params(std::size_t patch, const PatchParams& params) {
        euler_.set_patch_params(patch, params);
    }
    void set_source(const double* q) {
        source_.clear();
        if (q != nullptr) {
            source_.assign(q, q + vars() * cells());
            for (const double v : source_) {
                if (!std::isfinite(v)) {
                    throw std::invalid_argument("HRMA 3B viskoz: kaynak terimi sonlu olmalı");
                }
            }
        }
    }

    void evaluate(const double* U, double* rate) {
        check_turbulence(U);
        euler_.evaluate(U, rate);
        finish(U, rate);
    }
    // Taşınımın sınırlayıcısı ve φ'si dondurulur (Residual3::freeze); SA'nın
    // isteğe bağlı 'muscl2' eğimi canlı kalır.
    void freeze(const double* U, double* rate) {
        check_turbulence(U);
        euler_.freeze(U, rate);
        finish(U, rate);
    }
    void thaw() noexcept { euler_.thaw(); }
    bool frozen() const noexcept { return euler_.frozen(); }
    // Yalnız viskoz (+ SA) pay (sınama): Euler hızı atılır, kaynak eklenmez.
    void evaluate_viscous(const double* U, double* rate) {
        check_turbulence(U);
        euler_.evaluate(U, zero_rate_.data());
        std::fill(rate, rate + vars() * cells(), 0.0);
        add_viscous(U, rate);
    }
    void load_state(const double* U) {
        check_turbulence(U);
        euler_.load_state(U);
        prepare(U);
    }
    // Δt = CFL·V / (Σ taşınım + C_visc Σ Λ_v): 2B `viscous_local_dt` tanımı.
    void local_dt(double cfl, double* dt) const {
        euler_.local_dt(1.0, dt);
        add_viscous_dt(cfl, dt);
    }

    // Yamadan DIŞA toplam: taşınım − viskoz (momentum: basınç dahil).
    PatchFlux patch_flux(std::size_t q) const noexcept {
        PatchFlux f = euler_.patch_flux(q);
        const PatchFlux v = viscous_.patch_flux(q);
        for (std::size_t m = 0; m < 3; ++m) {
            f.momentum[m] -= v.momentum[m];
        }
        f.energy -= v.energy;
        return f;
    }

    // ρν̃'nin boyutsuzlaştırma ölçeği: başvuru yoğunluğunda μ_ref'in 100 katı
    // (algoritma ölçeği; kökü değil, norm ve Krylov ağırlığını belirler).
    double turbulence_scale() const noexcept { return 100.0 * viscous_.config().gas.mu_ref; }

private:
    void finish(const double* U, double* rate) {
        add_viscous(U, rate);
        par::items(source_.size(), 0.4, [&](std::size_t q) { rate[q] += source_[q]; });
    }
    void prepare(const double* U) {
        HRMA_FPE_SCOPE(guard, "e3.viscous_state");
        viscous_.prepare(euler_.primitives(), euler_.face_states(), turbulence(U));
        guard.finish();
    }
    void add_viscous(const double* U, double* rate) {
        HRMA_FPE_SCOPE(guard, "e3.viscous");
        viscous_.prepare(euler_.primitives(), euler_.face_states(), turbulence(U));
        viscous_.add(euler_.primitives(), euler_.mass_flux(), rate);
        guard.finish();
    }
    void add_viscous_dt(double cfl, double* dt) const {
        HRMA_FPE_SCOPE(guard, "e3.viscous_dt");
        for (std::size_t b = 0; b < mesh().blocks().size(); ++b) {
            const BlockGeometry& g = mesh().blocks()[b];
            const std::vector<double>& w = primitives()[b];
            par::each(g.n[0], g.n[1] * g.n[2], 8.0, [&](std::size_t i) {
                for (std::size_t j = 0; j < g.n[1]; ++j) {
                    for (std::size_t k = 0; k < g.n[2]; ++k) {
                        const std::size_t p = g.pad(i, j, k), c = g.cell(i, j, k);
                        double& h = dt[mesh().offset(b) + c];
                        h = cfl * g.volume[c] /
                            (g.volume[c] / h +
                             viscous_.config().c_visc * viscous_.spectral(b, c, p, w[p]));
                    }
                }
            });
        }
        guard.finish();
    }
    const double* turbulence(const double* U) const noexcept {
        return turbulent() ? U + kVars * cells() : nullptr;
    }
    void check_turbulence(const double* U) const {
        const double* t = turbulence(U);
        par::items(t != nullptr ? cells() : 0, 0.5, [&](std::size_t c) {
            if (!std::isfinite(t[c])) {
                throw euler::NonPhysicalState("HRMA 3B viskoz: ρν̃ sonlu değil (hücre " +
                                              std::to_string(c) + ")");
            }
        });
    }

    Residual3 euler_;
    Viscous3 viscous_;
    std::vector<double> source_;
    std::vector<double> zero_rate_;
};

}  // namespace hrma::native::e3
