// solver.hpp — sıkıştırılamaz iki fazlı (sıvı + gaz) serbest yüzey çözücüsü.
//
// Denklemler (tank çerçevesi, g(t) = etkin ivme = yerçekimi − tank ivmesi):
//   ∂(c)/∂t + ∇·(c u) = 0,  ∇·u = 0,
//   ∂u/∂t + (u·∇)u = −∇p/ρ + g(t) + (μ/ρ)∇²u + σκ∇c/ρ,
//   ρ = ρ_g + (ρ_l − ρ_g) c.
//
// Ayrıklaştırma:
//   * MAC ızgara; yüzey hızları. Zamanda simplektik sıra: önce c, sonra u
//     (yerçekimi dalgasında sayısal sönüm yok; zaman hatası O(dt²)).
//   * VOF: yön ayrımlı geometrik PLIC. Tam korunum için Weymouth & Yue,
//     J. Comput. Phys. 229 (2010) 2853–2865 düzeltmesi (c_c terimi).
//   * Momentum taşıması: korunumsuz biçim, sınırlanmış üçüncü mertebe rüzgâr
//     yönlü fark (gaz tarafında birinci mertebe), iki aşamalı TVD-RK2
//     (taşıyan hız dondurulmuş). Shu & Osher, J. Comput. Phys. 77 (1988)
//     439–471.
//   * İzdüşüm: Chorin, Math. Comp. 22 (1968) 745–762; değişken yoğunluklu
//     Poisson (poisson.hpp).
//   * Yüzey gerilimi: CSF, Brackbill, Kothe & Zemach, J. Comput. Phys. 100
//     (1992) 335–354; eğrilik 7 hücrelik yükseklik işlevinden (Cummins,
//     Francois & Kothe, Comput. Struct. 83 (2005) 425–434).
//   * Eğri duvar/perde: kesirli hacim ve yüzey açıklığı (FAVOR; Hirt &
//     Sicilian, 4th Int. Conf. Ship Hydro., 1985). cm = hücrenin akışkan
//     kesri × metrik, fm = yüzey açıklığı × metrik. Metrik düzlemselde 1,
//     eksenel simetride r'dir (cm = θ r_c, fm_r = θ_f r_f, fm_z = θ_f r_c).
//
// VOF tanımı kesik hücrede: c, hücrenin AKIŞKAN kısmındaki sıvı kesridir;
// arayüz düzlemi tam hücrede kurulur (düz arayüz bütün satırda aynı c'dir,
// hidrostatik denge duvarda da ayrık olarak kesindir). Korunan nicelik
// Σ c·cm'dir.
//
// Beyan edilen sınırlar: duvar sürtünmesi varsayılan olarak yok (kayan duvar;
// `no_slip` yalnız ızgara çizgisine paralel duvarı temsil eder), türbülans
// modeli yok, gaz sıkıştırılamaz (ullage basıncı yalnız sabit eklenir), faz
// değişimi yok.
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <limits>
#include <stdexcept>
#include <string>
#include <vector>

#include "field.hpp"
#include "fpe.hpp"
#include "plic.hpp"
#include "poisson.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::liquid {

struct Fluids {
    double rho_l = 0.0, rho_g = 0.0, mu_l = 0.0, mu_g = 0.0, sigma = 0.0;
};

struct Controls {
    double cfl = 0.5;            // Σ_d max|u_d| dt/dx_d üst sınırı
    double dt_max = 1.0e-2;
    double div_tol = 1.0e-8;     // |∇·u| dt üst sınırı (adım başına hacim hatası)
    int max_iter = 400;
    bool no_slip = false;
    double vof_courant = 0.45;   // Weymouth–Yue koşulu: Σ|u|dt/dx < 1/2
};

// Alan sınırındaki açıklık. kind 0: verilen debi (dışarı +), 1: verilen basınç.
struct Opening {
    int dir = 0, side = 0, kind = 0;
    std::vector<double> times, values;
    double c_in = 0.0;           // içeri akan akışkanın sıvı kesri
    std::vector<std::size_t> faces;
    double area = 0.0;           // Σ fm (metrik dahil)
    double liquid_out = 0.0, gas_out = 0.0;      // birikimli hacim
    double liquid_rate = 0.0, gas_rate = 0.0;    // son adım
    double value(double t) const {
        if (times.size() == 1 || t <= times.front()) return values.front();
        if (t >= times.back()) return values.back();
        const auto it = std::upper_bound(times.begin(), times.end(), t);
        const std::size_t i = static_cast<std::size_t>(it - times.begin());
        const double w = (t - times[i - 1]) / (times[i] - times[i - 1]);
        return values[i - 1] + w * (values[i] - values[i - 1]);
    }
};

constexpr int kHistoryColumns = 27;

class LiquidSolver {
public:
    Layout lay;
    Fluids fl;
    Controls ctl;
    bool axisymmetric = false;
    double depth = 1.0;  // hacim çarpanı: düzlemselde derinlik, eksenelde 2π
    Field<double> c, cm, p;
    std::array<Field<double>, 3> u, fm;
    std::vector<Opening> openings;
    std::vector<double> gt, gx, gy, gz;  // etkin ivme tablosu
    double t = 0.0;
    long steps = 0;
    double clip_total = 0.0;             // kırpılan toplam |hacim|
    long curvature_fallback = 0;
    std::vector<double> history;         // kHistoryColumns sütun

    void initialise() {
        for (Field<double>* f : {&rho_, &mu_, &kappa_, &work_})
            f->assign(lay.size, 0.0);
        for (int d = 0; d < 3; ++d) {
            us_[d].assign(lay.size, 0.0);
            u1_[d].assign(lay.size, 0.0);
            kind_[d].assign(lay.size, 0);
            flat_wall_[d].assign(lay.size, 0);
        }
        flag_.assign(lay.size, 0);
        poisson_.build(lay);
        cell_volume_ = lay.dx[0] * lay.dx[1] * (lay.dim == 3 ? lay.dx[2] : 1.0);
        validate();
        mark_flat_walls();
        build_extension();
        extend(c);
        density();
        t = 0.0;
        for (const Opening& o : openings)
            if (o.kind == 0 && !(o.area > 0.0))
                throw std::invalid_argument("debi açıklığının alanı sıfır");
    }

    std::array<double, 3> gravity(double s) const {
        auto at = [&](const std::vector<double>& v) {
            if (gt.size() == 1 || s <= gt.front()) return v.front();
            if (s >= gt.back()) return v.back();
            const auto it = std::upper_bound(gt.begin(), gt.end(), s);
            const std::size_t i = static_cast<std::size_t>(it - gt.begin());
            const double w = (s - gt[i - 1]) / (gt[i] - gt[i - 1]);
            return v[i - 1] + w * (v[i] - v[i - 1]);
        };
        return {at(gx), at(gy), at(gz)};
    }

    // t_end'e kadar ilerler; en çok max_steps adım. Atılan adım sayısını döner.
    long advance(double t_end, long max_steps) {
        HRMA_FPE_SCOPE(guard, "liquid.advance");
        long done = 0;
        while (t < t_end * (1.0 - 1.0e-14) && done < max_steps) {
            double dt = time_step();
            const double left = t_end - t;
            if (dt >= left) dt = left;
            else if (2.0 * dt > left) dt = 0.5 * left;
            step(dt);
            ++done;
        }
#if HRMA_FENV_FILE_ACCESS
        guard.finish();
#endif
        // fast'ta bayrak denetimi kapalı: derleyici bölmeyi dal dışına alıp
        // (if dönüşümü) sahte FE_DIVBYZERO kaldırıyor (ölçüldü, 22 Ara 2026).
        // Orada NaN güvencesi record()'daki sonluluk denetimidir.
        return done;
    }

    double liquid_volume() const {
        double s = 0.0;
        cells([&](std::size_t id, int, int, int) { s += c[id] * cm[id]; });
        return s * cell_volume_ * depth;
    }
    double fluid_volume() const {
        double s = 0.0;
        cells([&](std::size_t id, int, int, int) { s += cm[id]; });
        return s * cell_volume_ * depth;
    }
    double last_divergence() const { return last_div_; }
    int last_iterations() const { return last_iter_; }
    const Field<double>& curvature() const { return kappa_; }

    template <class F>
    void cells(F&& f) const {
        for (int k = 0; k < lay.n[2]; ++k)
            for (int j = 0; j < lay.n[1]; ++j) {
                const std::size_t id0 = lay.id(0, j, k);
                for (int i = 0; i < lay.n[0]; ++i) {
                    const std::size_t id = id0 + static_cast<std::size_t>(i);
                    if (cm[id] > 0.0) f(id, i, j, k);
                }
            }
    }
    template <class F>
    void faces(int d, F&& f) const {  // açık yüzeyler (sınır açıklıkları dahil)
        const int hx = lay.n[0] + (d == 0 ? 1 : 0);
        const int hy = lay.n[1] + (d == 1 ? 1 : 0);
        const int hz = lay.n[2] + (d == 2 ? 1 : 0);
        for (int k = 0; k < hz; ++k)
            for (int j = 0; j < hy; ++j) {
                const std::size_t id0 = lay.id(0, j, k);
                for (int i = 0; i < hx; ++i) {
                    const std::size_t id = id0 + static_cast<std::size_t>(i);
                    if (fm[d][id] > 0.0) f(id, i, j, k);
                }
            }
    }

private:
    struct Ext {
        std::size_t id;
        int n;
        std::array<std::size_t, 6> nb;
    };

    void validate() {
        auto bad = [](const std::string& m) { throw std::invalid_argument(m); };
        if (!(fl.rho_l > 0.0) || !(fl.rho_g > 0.0) || !(fl.rho_l >= fl.rho_g))
            bad("yoğunluklar 0 < rho_g <= rho_l olmalı");
        if (!(fl.mu_l >= 0.0) || !(fl.mu_g >= 0.0) || !(fl.sigma >= 0.0))
            bad("viskozite ve yüzey gerilimi negatif olamaz");
        if (!(ctl.cfl > 0.0) || ctl.cfl > 0.9) bad("cfl (0, 0,9] aralığında olmalı");
        if (!(ctl.dt_max > 0.0) || !(ctl.div_tol > 0.0)) bad("dt_max ve div_tol pozitif olmalı");
        for (std::size_t q = 0; q < lay.size; ++q) {
            if (!std::isfinite(c[q]) || c[q] < 0.0 || c[q] > 1.0)
                bad("başlangıç hacim kesri [0, 1] dışında ya da sonlu değil");
            if (!std::isfinite(cm[q]) || cm[q] < 0.0) bad("cm negatif ya da sonlu değil");
        }
        for (int d = 0; d < lay.dim; ++d)
            faces(d, [&](std::size_t id, int i, int j, int k) {
                const int ix = d == 0 ? i : (d == 1 ? j : k);
                const bool lo = ix == 0, hi = ix == lay.n[d];
                if (!std::isfinite(fm[d][id])) bad("fm sonlu değil");
                if (!lo && !(cm[id - lay.stride[d]] > 0.0))
                    bad("açık yüzeyin bir yanında akışkan yok (cm = 0)");
                if (!hi && !(cm[id] > 0.0))
                    bad("açık yüzeyin bir yanında akışkan yok (cm = 0)");
                if ((lo || hi) && kind_of_boundary(d, id) == 0)
                    bad("alan sınırında açıklık tanımı olmayan açık yüzey var");
            });
        if (gt.empty() || gx.size() != gt.size() || gy.size() != gt.size() ||
            gz.size() != gt.size())
            bad("ivme tablosu boş ya da sütunları eşit uzunlukta değil");
    }
    int kind_of_boundary(int d, std::size_t id) {
        for (std::size_t q = 0; q < openings.size(); ++q)
            if (openings[q].dir == d)
                for (std::size_t f : openings[q].faces)
                    if (f == id) {
                        kind_[d][id] = static_cast<int>(q) + 1;
                        return kind_[d][id];
                    }
        return 0;
    }

    void mark_flat_walls() {
        cells([&](std::size_t id, int i, int, int) {
            const double full = axisymmetric ? (i + 0.5) * lay.dx[0] : 1.0;
            if (cm[id] < 0.999 * full) return;
            for (int d = 0; d < lay.dim; ++d)
                for (std::size_t f : {id, id + lay.stride[d]})
                    if (!(fm[d][f] > 0.0)) flat_wall_[d][f] = 1;
        });
    }

    // Katı/hayalet hücrelere c'nin taşınması (üç katman; 90° temas açısı).
    void build_extension() {
        Field<char> known(lay.size, 0);
        cells([&](std::size_t id, int, int, int) { known[id] = 1; });
        const int gz_ = lay.g[2];
        for (int pass = 0; pass < kGhost; ++pass) {
            std::vector<Ext> layer;
            for (int k = -gz_; k < lay.n[2] + gz_; ++k)
                for (int j = -kGhost; j < lay.n[1] + kGhost; ++j)
                    for (int i = -kGhost; i < lay.n[0] + kGhost; ++i) {
                        const std::size_t id = lay.id(i, j, k);
                        if (known[id]) continue;
                        Ext e{id, 0, {}};
                        const int ix[3] = {i, j, k};
                        for (int d = 0; d < lay.dim; ++d) {
                            if (ix[d] > -lay.g[d] && known[id - lay.stride[d]])
                                e.nb[static_cast<std::size_t>(e.n++)] = id - lay.stride[d];
                            if (ix[d] < lay.n[d] + lay.g[d] - 1 && known[id + lay.stride[d]])
                                e.nb[static_cast<std::size_t>(e.n++)] = id + lay.stride[d];
                        }
                        if (e.n > 0) layer.push_back(e);
                    }
            for (const Ext& e : layer) known[e.id] = 1;
            ext_.insert(ext_.end(), layer.begin(), layer.end());
        }
    }
    void extend(Field<double>& f) const {
        for (const Ext& e : ext_) {
            double s = 0.0;
            for (int q = 0; q < e.n; ++q) s += f[e.nb[static_cast<std::size_t>(q)]];
            f[e.id] = s / e.n;
        }
    }

    void density() {
        for (std::size_t q = 0; q < lay.size; ++q) {
            rho_[q] = fl.rho_g + (fl.rho_l - fl.rho_g) * c[q];
            mu_[q] = fl.mu_g + (fl.mu_l - fl.mu_g) * c[q];
        }
    }
    double face_rho(int d, std::size_t id) const {
        return 0.5 * (rho_[id] + rho_[id - lay.stride[d]]);
    }

    double time_step() const {
        double dt = ctl.dt_max;
        double h = std::min(lay.dx[0], lay.dx[1]);
        if (lay.dim == 3) h = std::min(h, lay.dx[2]);
        double um = 0.0;
        for (int d = 0; d < lay.dim; ++d) {
            double m = 0.0;
            faces(d, [&](std::size_t id, int, int, int) {
                m = std::max(m, std::fabs(u[d][id]));
            });
            um += m / lay.dx[d];
        }
        if (um > 0.0) dt = std::min(dt, ctl.cfl / um);
        const auto g = gravity(t);
        const double ga = std::sqrt(g[0] * g[0] + g[1] * g[1] + g[2] * g[2]);
        if (ga > 0.0) dt = std::min(dt, 0.5 * std::sqrt(h / ga));
        if (fl.sigma > 0.0)  // Brackbill vd. (1992) kılcal dalga sınırı
            dt = std::min(dt, 0.7 * std::sqrt((fl.rho_l + fl.rho_g) * h * h * h /
                                              (4.0 * 3.14159265358979323846 * fl.sigma)));
        const double nu = std::max(fl.mu_l / fl.rho_l, fl.mu_g / fl.rho_g);
        if (nu > 0.0) dt = std::min(dt, 0.2 * h * h / nu * 2.0 / lay.dim);
        return dt;
    }

    Vec3 normal_at(const Field<double>& f, std::size_t id) const {
        double s[3][3][3] = {};
        const int kz = lay.dim == 3 ? 1 : 0;
        for (int k = -kz; k <= kz; ++k)
            for (int j = -1; j <= 1; ++j)
                for (int i = -1; i <= 1; ++i)
                    s[k + 1][j + 1][i + 1] =
                        f[id + static_cast<std::size_t>(i) +
                          static_cast<std::size_t>(j) * lay.stride[1] +
                          static_cast<std::size_t>(k) * lay.stride[2]];
        return myc_normal(s, lay.dim);
    }

    // ---- VOF -------------------------------------------------------------
    void advect_vof(double dt) {
        // Kesik hücrede de geçerli Courant: Σ_çıkan fm|u|dt/(cm dx).
        double co = 0.0;
        cells([&](std::size_t id, int, int, int) {
            double s = 0.0;
            for (int d = 0; d < lay.dim; ++d) {
                const std::size_t hi = id + lay.stride[d];
                s += (std::max(0.0, -fm[d][id] * u[d][id]) +
                      std::max(0.0, fm[d][hi] * u[d][hi])) / lay.dx[d];
            }
            co = std::max(co, s * dt / cm[id]);
        });
        const int nsub = std::max(1, static_cast<int>(std::ceil(co / ctl.vof_courant)));
        if (nsub > 200)
            throw SolverFailure("VOF alt adımı 200'ü aştı (hız patlaması): Courant " +
                                std::to_string(co));
        for (Opening& o : openings) o.liquid_rate = o.gas_rate = 0.0;
        const double ds = dt / nsub;
        for (int s = 0; s < nsub; ++s) {
            cells([&](std::size_t id, int, int, int) {
                work_[id] = c[id] > 0.5 ? 1.0 : 0.0;
            });
            for (int q = 0; q < lay.dim; ++q)
                sweep_vof((q + static_cast<int>(sweep_count_ % lay.dim)) % lay.dim, ds);
            ++sweep_count_;
        }
        for (Opening& o : openings) {
            o.liquid_out += o.liquid_rate;
            o.gas_out += o.gas_rate;
            o.liquid_rate /= dt;
            o.gas_rate /= dt;
        }
        density();
    }

    void sweep_vof(int d, double dt) {
        const std::size_t st = lay.stride[d];
        const double lam = dt / lay.dx[d];
        // Bir satır tampon yerine tam akı alanı: us_[d] geçici olarak kullanılır.
        Field<double>& flux = us_[d];
        faces(d, [&](std::size_t id, int i, int j, int k) {
            const double w = fm[d][id] * u[d][id] * lam;
            double f = 0.0;
            if (w != 0.0) {
                const std::size_t don = w > 0.0 ? id - st : id;
                if (cm[don] > 0.0) {
                    const double cd = c[don];
                    if (cd >= 1.0) f = w;
                    else if (cd > 0.0) {
                        const Vec3 n = normal_at(c, don);
                        const double al = plane_alpha(n, cd);
                        const double sl = std::fabs(w) / cm[don];
                        f = std::copysign(
                            cm[don] * slab_volume(n, al, d, w > 0.0 ? 1 : -1, sl), w);
                    }
                } else {
                    f = w * openings[static_cast<std::size_t>(kind_[d][id] - 1)].c_in;
                }
            }
            flux[id] = f;
            const int ix = d == 0 ? i : (d == 1 ? j : k);
            if (ix == 0 || ix == lay.n[d]) {
                Opening& o = openings[static_cast<std::size_t>(kind_[d][id] - 1)];
                const double sg = ix == 0 ? -1.0 : 1.0;
                o.liquid_rate += sg * f * cell_volume_ * depth;
                o.gas_rate += sg * (w - f) * cell_volume_ * depth;
            }
        });
        cells([&](std::size_t id, int, int, int) {
            const std::size_t hi = id + st;
            const double fl_ = fm[d][id] > 0.0 ? flux[id] : 0.0;
            const double fh = fm[d][hi] > 0.0 ? flux[hi] : 0.0;
            const double wl = fm[d][id] * u[d][id] * lam;
            const double wh = fm[d][hi] * u[d][hi] * lam;
            double v = c[id] - (fh - fl_ - work_[id] * (wh - wl)) / cm[id];
            if (v < 0.0 || v > 1.0) {
                const double b = std::clamp(v, 0.0, 1.0);
                clip_total += std::fabs(v - b) * cm[id] * cell_volume_ * depth;
                v = b;
            }
            // Yuvarlama artıkları (1e-12 altı) dolu/boş sayılır; kırpmaya yazılır.
            if (v < 1.0e-12) {
                clip_total += v * cm[id] * cell_volume_ * depth;
                v = 0.0;
            } else if (v > 1.0 - 1.0e-12) {
                clip_total += (1.0 - v) * cm[id] * cell_volume_ * depth;
                v = 1.0;
            }
            c[id] = v;
        });
        extend(c);
    }

    // ---- momentum --------------------------------------------------------
    // d bileşeninin e yönündeki komşusu; kapalı yüzeyde duvar kuralı.
    double nb(const Field<double>& v, int d, std::size_t id, int e, int sg,
              double own) const {
        const std::size_t n = sg > 0 ? id + lay.stride[e] : id - lay.stride[e];
        if (fm[d][n] > 0.0) return v[n];
        if (e == d) {
            // Açıklığın dışı: sıfır türev. Duvar: normal hız sıfır.
            return kind_[d][id] != 0 ? own : 0.0;
        }
        // Komşu, ızgara düzlemindeki duvarın/perdenin kendisiyse normal hız
        // gerçekten sıfırdır (keskin kenardan dönen akış); duvarın İÇİNDEYSE ya
        // da kesik hücreye bitişikse kayan duvar kuralı.
        if (flat_wall_[d][n]) return 0.0;
        return ctl.no_slip ? -own : own;
    }
    static double minmod(double a, double b) {
        if (a * b <= 0.0) return 0.0;
        return std::fabs(a) < std::fabs(b) ? a : b;
    }

    // Üçüncü mertebe rüzgâr yönlü fark düzeltmesi (c0/3 + c1/6), işaret
    // değişiminde sıfır ve minmod'un iki katıyla sınırlı.
    static double limited_third(double c0, double c1) {
        if (c0 * c1 <= 0.0) return 0.0;
        const double a = std::fabs(c0), b = std::fabs(c1);
        return std::copysign(std::min(a / 3.0 + b / 6.0, std::min(a, b)), c0);
    }

    void rhs(const std::array<Field<double>, 3>& v, std::array<Field<double>, 3>& out,
             double dt) {
        const bool visc = fl.mu_l > 0.0 || fl.mu_g > 0.0;
        for (int d = 0; d < lay.dim; ++d) {
            const std::size_t sd = lay.stride[d];
            faces(d, [&](std::size_t id, int i, int, int) {
                const double v0 = v[d][id];
                const int op = kind_[d][id];
                if (op != 0 && openings[static_cast<std::size_t>(op - 1)].kind == 0) {
                    out[d][id] = v0;  // verilen debi yüzeyi: sabit
                    return;
                }
                double acc = 0.0, lap = 0.0;
                for (int e = 0; e < lay.dim; ++e) {
                    double a = 0.0;
                    if (e == d) a = u[d][id];
                    else {
                        const std::size_t se = lay.stride[e];
                        a = 0.25 * (u[e][id] + u[e][id + se] + u[e][id - sd] +
                                    u[e][id - sd + se]);
                    }
                    const double vm = nb(v[d], d, id, e, -1, v0);
                    const double vp = nb(v[d], d, id, e, +1, v0);
                    const double h = lay.dx[e];
                    const double c0 = vp - 2.0 * v0 + vm;
                    if (a != 0.0) {
                        const int sg = a > 0.0 ? -1 : 1;
                        const std::size_t n1 = sg < 0 ? id - lay.stride[e] : id + lay.stride[e];
                        const double v1 = sg < 0 ? vm : vp;
                        const double v2 = fm[d][n1] > 0.0 ? nb(v[d], d, n1, e, sg, v1) : v1;
                        const double c1 = v0 - 2.0 * v1 + v2;
                        // Gaz tarafında (yüzey yoğunluğu ortalamanın altında) birinci
                        // mertebe: 1000:1 yoğunluk oranında serbest jet kenarındaki gaz
                        // hücreleri üçüncü mertebe farkla sahte hız biriktirip adımı
                        // 10 kat küçültüyordu (ölçüldü: 16 hücreli yarıkta 9 → 1,6 m/s).
                        const double corr = c[id] + c[id - sd] < 1.0
                                                ? 0.0 : limited_third(c0, c1);
                        const double der = sg < 0 ? (v0 - v1 + corr) : (v1 - v0 - corr);
                        acc -= a * der / h;
                    }
                    lap += c0 / (h * h);
                }
                if (visc) {
                    if (axisymmetric && d == 0 && i > 0) {
                        const double r = i * lay.dx[0];
                        lap += (nb(v[0], 0, id, 0, 1, v0) - nb(v[0], 0, id, 0, -1, v0)) /
                                   (2.0 * lay.dx[0] * r) - v0 / (r * r);
                    } else if (axisymmetric && d == 1) {
                        const double r = (i + 0.5) * lay.dx[0];
                        lap += (nb(v[1], 1, id, 0, 1, v0) - nb(v[1], 1, id, 0, -1, v0)) /
                               (2.0 * lay.dx[0] * r);
                    }
                    acc += 0.5 * (mu_[id] + mu_[id - sd]) / face_rho(d, id) * lap;
                }
                out[d][id] = v0 + dt * acc;
            });
        }
    }

    // ---- yüzey gerilimi ---------------------------------------------------
    bool height_curvature(std::size_t id, double* kap, int ix) const {
        const Vec3 n = normal_at(c, id);
        int d = 0;
        for (int e = 1; e < lay.dim; ++e)
            if (std::fabs(n[e]) > std::fabs(n[d])) d = e;
        const int e1 = d == 0 ? 1 : 0;
        const int e2 = d == 2 ? 1 : 2;
        const double up = n[d] >= 0.0 ? 1.0 : -1.0;  // gaz bu yönde
        double h[3][3] = {};
        const int m2 = lay.dim == 3 ? 1 : 0;
        for (int a = -1; a <= 1; ++a)
            for (int b = -m2; b <= m2; ++b) {
                const std::size_t base = id + static_cast<std::size_t>(a) * lay.stride[e1] +
                                         static_cast<std::size_t>(b) * lay.stride[e2];
                double s = 0.0, prev = 2.0;
                for (int q = -3; q <= 3; ++q) {
                    const int off = up > 0.0 ? q : -q;
                    const double v = c[base + static_cast<std::size_t>(off) * lay.stride[d]];
                    if (v > prev + 1.0e-9) return false;  // tekdüze değil
                    if (q == -3 && v < 1.0 - 1.0e-9) return false;
                    if (q == 3 && v > 1.0e-9) return false;
                    prev = v;
                    s += v;
                }
                h[a + 1][b + 1] = s * lay.dx[d];
            }
        const double d1 = lay.dx[e1];
        const double hx = (h[2][1] - h[0][1]) / (2.0 * d1);
        const double hxx = (h[2][1] - 2.0 * h[1][1] + h[0][1]) / (d1 * d1);
        double hy = 0.0, hyy = 0.0, hxy = 0.0;
        if (lay.dim == 3) {
            const double d2 = lay.dx[e2];
            hy = (h[1][2] - h[1][0]) / (2.0 * d2);
            hyy = (h[1][2] - 2.0 * h[1][1] + h[1][0]) / (d2 * d2);
            hxy = (h[2][2] - h[2][0] - h[0][2] + h[0][0]) / (4.0 * d1 * d2);
        }
        const double q = 1.0 + hx * hx + hy * hy;
        double k = -(hxx * (1.0 + hy * hy) + hyy * (1.0 + hx * hx) - 2.0 * hxy * hx * hy) /
                   (q * std::sqrt(q));
        if (axisymmetric) {
            if (d == 1) {
                k -= hx / ((ix + 0.5) * lay.dx[0] * std::sqrt(q));
            } else {
                // Sıvı r < h ise dışbükey (+), r > h ise içbükey (−).
                const double r = std::max((ix + 0.5) * lay.dx[0], lay.dx[0]);
                k += up / (r * std::sqrt(q));
            }
        }
        *kap = k;
        return true;
    }
    void compute_curvature() {
        std::fill(flag_.raw(), flag_.raw() + flag_.size(), 0);
        std::fill(kappa_.raw(), kappa_.raw() + kappa_.size(), 0.0);
        cells([&](std::size_t id, int i, int, int) {
            if (c[id] <= 0.0 || c[id] >= 1.0) {
                bool edge = false;
                for (int d = 0; d < lay.dim; ++d) {
                    edge = edge || c[id + lay.stride[d]] != c[id] ||
                           c[id - lay.stride[d]] != c[id];
                }
                if (!edge) return;
            }
            double k = 0.0;
            if (height_curvature(id, &k, i)) {
                kappa_[id] = k;
                flag_[id] = 1;
            } else {
                flag_[id] = 2;
            }
        });
    }
    double face_kappa(int d, std::size_t id) {
        const std::size_t lo = id - lay.stride[d];
        double s = 0.0;
        int n = 0;
        for (std::size_t q : {lo, id})
            if (flag_[q] == 1) { s += kappa_[q]; ++n; }
        if (n > 0) return s / n;
        for (std::size_t q : {lo, id})
            for (int e = 0; e < lay.dim; ++e)
                for (int sg : {-1, 1}) {
                    const std::size_t m = sg > 0 ? q + lay.stride[e] : q - lay.stride[e];
                    if (flag_[m] == 1) { s += kappa_[m]; ++n; }
                }
        if (n > 0) return s / n;
        ++curvature_fallback;  // eğrilik kurulamadı: kuvvet 0, sayılır
        return 0.0;
    }

    // ---- adım --------------------------------------------------------------
    void step(double dt) {
        advect_vof(dt);
        // Momentum: TVD-RK2, taşıyan hız u^n.
        rhs(u, u1_, dt);
        rhs(u1_, us_, dt);
        const auto g = gravity(t + dt);
        const bool st_on = fl.sigma > 0.0;
        if (st_on) compute_curvature();
        MgLevel& L = poisson_.fine();
        std::fill(L.sink.raw(), L.sink.raw() + L.sink.size(), 0.0);
        std::fill(L.b.raw(), L.b.raw() + L.b.size(), 0.0);
        for (int d = 0; d < lay.dim; ++d) {
            const std::size_t sd = lay.stride[d];
            const double h = lay.dx[d];
            faces(d, [&](std::size_t id, int i, int j, int k) {
                const int op = kind_[d][id];
                if (op == 0) {
                    double v = 0.5 * (u[d][id] + us_[d][id]) + dt * g[d];
                    const double rf = face_rho(d, id);
                    if (st_on && c[id] != c[id - sd])
                        v += dt * fl.sigma * face_kappa(d, id) * (c[id] - c[id - sd]) /
                             (h * rf);
                    us_[d][id] = v;
                    L.k[d][id] = fm[d][id] / (h * h * rf);
                    return;
                }
                const Opening& o = openings[static_cast<std::size_t>(op - 1)];
                const int ix = d == 0 ? i : (d == 1 ? j : k);
                const double out = ix == 0 ? -1.0 : 1.0;
                const std::size_t in = ix == 0 ? id : id - sd;
                if (o.kind == 0) {
                    us_[d][id] = out * o.value(t + dt) /
                                 (o.area * (cell_volume_ / h) * depth);
                } else {
                    us_[d][id] = 0.5 * (u[d][id] + us_[d][id]) + dt * g[d];
                    const double kf = 2.0 * fm[d][id] / (h * h * rho_[in]);
                    L.sink[in] += kf;
                    L.b[in] += kf * o.value(t + dt);
                }
            });
        }
        cells([&](std::size_t id, int, int, int) { L.b[id] -= divergence(us_, id) / dt; });
        cells([&](std::size_t id, int, int, int) { L.x[id] = p[id]; });
        poisson_.setup();
        // |∇·u| dt ≤ div_tol ⟺ |r| ≤ div_tol / dt². cm ile ölçeklenmez: r
        // hücrenin tam hacmine göredir (kesik hücrede daha sıkı değildir).
        last_iter_ = poisson_.solve(ctl.div_tol / (dt * dt), ctl.max_iter, nullptr);
        cells([&](std::size_t id, int, int, int) { p[id] = L.x[id]; });
        for (int d = 0; d < lay.dim; ++d) {
            const std::size_t sd = lay.stride[d];
            const double h = lay.dx[d];
            faces(d, [&](std::size_t id, int i, int j, int k) {
                const int op = kind_[d][id];
                if (op == 0) {
                    u[d][id] = us_[d][id] - dt * (p[id] - p[id - sd]) / (h * face_rho(d, id));
                    return;
                }
                const Opening& o = openings[static_cast<std::size_t>(op - 1)];
                if (o.kind == 0) {
                    u[d][id] = us_[d][id];
                } else {
                    const int ix = d == 0 ? i : (d == 1 ? j : k);
                    const std::size_t in = ix == 0 ? id : id - sd;
                    const double sg = ix == 0 ? 1.0 : -1.0;
                    u[d][id] = us_[d][id] - dt * sg * (p[in] - o.value(t + dt)) * 2.0 /
                                                (h * rho_[in]);
                }
            });
        }
        last_div_ = 0.0;
        cells([&](std::size_t id, int, int, int) {
            last_div_ = std::max(last_div_, std::fabs(divergence(u, id)) * dt);
        });
        t += dt;
        ++steps;
        record(dt, g);
    }
    double divergence(const std::array<Field<double>, 3>& v, std::size_t id) const {
        double s = 0.0;
        for (int d = 0; d < lay.dim; ++d) {
            const std::size_t hi = id + lay.stride[d];
            double q = 0.0;
            if (fm[d][hi] > 0.0) q += fm[d][hi] * v[d][hi];
            if (fm[d][id] > 0.0) q -= fm[d][id] * v[d][id];
            s += q / lay.dx[d];
        }
        return s;
    }

    // Sütunlar bind_liquid.cpp HISTORY_FIELDS ile aynı sırada.
    void record(double dt, const std::array<double, 3>& g) {
        double vol = 0.0, mass = 0.0, ke = 0.0, um = 0.0;
        std::array<double, 3> cg{}, mom{}, f{}, m{};
        cells([&](std::size_t id, int i, int j, int k) {
            const double w = cm[id] * c[id];
            const double x[3] = {(i + 0.5) * lay.dx[0], (j + 0.5) * lay.dx[1],
                                 (k + 0.5) * lay.dx[2]};
            vol += w;
            mass += cm[id] * rho_[id];
            double df[3] = {0.0, 0.0, 0.0};
            for (int d = 0; d < lay.dim; ++d) {
                cg[d] += w * x[d];
                const std::size_t hi = id + lay.stride[d];
                const double uc = 0.5 * (u[d][id] + u[d][hi]);
                mom[d] += cm[id] * rho_[id] * uc;
                ke += 0.5 * cm[id] * rho_[id] * uc * uc;
                um = std::max(um, std::fabs(uc));
                // Duvar alanı kapanımdan: n A = −(fm⁺ − fm⁻). Alan sınırındaki
                // duvarda basınç yarım hücre öteye hidrostatik taşınır.
                double fh = fm[d][hi], fd = fm[d][id];
                double pw = p[id];
                const int ix = d == 0 ? i : (d == 1 ? j : k);
                // Açıklık da duvar gibi sayılmaz: yalnız kapalı kısım.
                if (fd == 0.0 && ix == 0) pw -= 0.5 * rho_[id] * g[d] * lay.dx[d];
                if (fh == 0.0 && ix == lay.n[d] - 1) pw += 0.5 * rho_[id] * g[d] * lay.dx[d];
                df[d] = -pw * (fh - fd) / lay.dx[d];
            }
            if (axisymmetric) df[0] = 0.0;
            for (int d = 0; d < 3; ++d) f[d] += df[d];
            m[0] += x[1] * df[2] - x[2] * df[1];
            m[1] += x[2] * df[0] - x[0] * df[2];
            m[2] += x[0] * df[1] - x[1] * df[0];
        });
        const double sv = cell_volume_ * depth;
        double lo = 0.0, go = 0.0, lr = 0.0, gr = 0.0;
        for (const Opening& o : openings)
            if (o.kind == 0) {
                lo += o.liquid_out;
                go += o.gas_out;
                lr += o.liquid_rate;
                gr += o.gas_rate;
            }
        if (!std::isfinite(um) || !std::isfinite(vol) || !std::isfinite(f[0] + f[1] + f[2]))
            throw SolverFailure("çözüm sonlu değil (t = " + std::to_string(t) + " s)");
        const double iv = vol > 0.0 ? 1.0 / vol : 0.0;
        const double row[kHistoryColumns] = {
            t, dt, vol * sv, mass * sv, cg[0] * iv, cg[1] * iv, cg[2] * iv,
            f[0] * sv, f[1] * sv, f[2] * sv, m[0] * sv, m[1] * sv, m[2] * sv,
            mom[0] * sv, mom[1] * sv, mom[2] * sv, ke * sv, um, last_div_,
            static_cast<double>(last_iter_), lo, go, lr, gr, g[0], g[1], g[2]};
        history.insert(history.end(), row, row + kHistoryColumns);
    }

    PoissonSolver poisson_;
    Field<double> rho_, mu_, kappa_, work_;
    std::array<Field<double>, 3> us_, u1_;
    std::array<Field<int>, 3> kind_;
    std::array<Field<char>, 3> flat_wall_;  // düz duvar/perde yüzeyi (u·n = 0)
    Field<int> flag_;
    std::vector<Ext> ext_;
    double cell_volume_ = 0.0;
    double last_div_ = 0.0;
    int last_iter_ = 0;
    unsigned long sweep_count_ = 0;
};

}  // namespace hrma::native::liquid
