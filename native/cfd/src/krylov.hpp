// krylov.hpp — esnek GMRES ve matrissiz Newton–Krylov kararlı hâl sürücüsü.
//
// GMRES: Saad & Schultz, SIAM J. Sci. Stat. Comput. 7(3), 1986, 856-869, DOI
// 10.1137/0907058; esnek (sağ önkoşullu, Z saklanan) biçim: Saad, SIAM J. Sci.
// Comput. 14(2), 1993, 461-469, DOI 10.1137/0914028. Matrissiz J·v ve ε
// seçimi: Knoll & Keyes, J. Comput. Phys. 193(2), 2004, 357-397, DOI
// 10.1016/j.jcp.2003.08.010. Zorlama terimi: Eisenstat & Walker, SIAM J. Sci.
// Comput. 17(1), 1996, 16-32, DOI 10.1137/0917003. (Künyeler 22 Ara 2026'da
// Crossref ile doğrulandı; metinlere erişilmedi. Algoritmanın doğruluğu
// kaynağa değil yoğun matris kıyasına dayanır: tests/cfd_native/
// test_ortuk_krylov.py.)
//
// SÜRÜCÜNÜN ÇÖZDÜĞÜ DENKLEM (sözde zaman, geri Euler):
//     [V/Δt − ∂(V·R)/∂U] δU = V·R(U),    R = dU/dt (residual_axisym işareti)
// J·v tam kalıntının (MUSCL, sınırlayıcı, sınır koşulları, varsa viskoz)
// tek yanlı farkıdır; önkoşul line_implicit.hpp'nin birinci mertebe iki yönlü
// satır gevşetmesidir. Önkoşulun yaklaşıklığı kökü değiştirmez.
//
// İKİ AŞAMA:
//   başlangıç: yalnız satır gevşetme (adım başına 1 kalıntı çağrısı) — geçici
//              rejimi ucuza atar;
//   Newton   : GMRES'li adım (1 + iterasyon sayısı kadar çağrı).
//
// KALINTI GERİ ÇAĞIRMASI: şablon parametresi, imza
//     bool residual(const double* U, double* R, double* monitors)
// U ve R SoA [4][ni][nj]. false ya da sonlu olmayan R = "bu durum
// değerlendirilemedi"; sürücü adımı ADIYLA reddeder. Geri çağırma hiçbir
// HRMA_FPE_SCOPE içinde çağrılmaz (Python tarafının bilerek ürettiği NaN
// donanım tuzağına düşmesin).
#pragma once

#include <chrono>
#include <cmath>
#include <cstddef>
#include <stdexcept>
#include <string>
#include <vector>

#include "fpe.hpp"
#include "jacobians.hpp"
#include "line_implicit.hpp"
#include "par.hpp"
#include "span_checked.hpp"
#include "steady_control.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::implicit {

// Sekiz şeritli toplam: tek şeritli toplam kayan nokta toplama gecikmesiyle
// sınırlıdır (derleyici sırayı değiştiremez). Şerit sayısı sabittir, yani sonuç
// yapıdan ve makineden bağımsız olarak belirlenimcidir.
inline double dot_range(const double* a, const double* b, std::size_t n) noexcept {
    constexpr std::size_t kLanes = 8;
    double lane[kLanes] = {};
    const std::size_t whole = n - n % kLanes;
    for (std::size_t k = 0; k < whole; k += kLanes) {
        for (std::size_t q = 0; q < kLanes; ++q) {
            lane[q] += a[k + q] * b[k + q];
        }
    }
    double s = 0.0;
    for (std::size_t q = 0; q < kLanes; ++q) {
        s += lane[q];
    }
    for (std::size_t k = whole; k < n; ++k) {
        s += a[k] * b[k];
    }
    return s;
}
// Parça toplamlarının parça sırasıyla toplamı: bölünme yalnız n'den çıkar, sonuç
// iş parçacığı sayısından bağımsızdır (par.hpp sum).
inline double dot(const double* a, const double* b, std::size_t n) noexcept {
    return par::sum(n, 0.3, [&](std::size_t lo, std::size_t hi) {
        return dot_range(a + lo, b + lo, hi - lo);
    });
}

inline double norm2(const double* a, std::size_t n) noexcept { return std::sqrt(dot(a, a, n)); }

enum class GmresStatus {
    kConverged,
    kMaxIterations,
    kStagnated,     // Hessenberg köşegeni sıfır: arama uzayı genişlemiyor
    kNonfinite,     // J·v ya da önkoşul sonlu değil
};

inline const char* gmres_status_name(GmresStatus s) noexcept {
    switch (s) {
        case GmresStatus::kConverged: return "converged";
        case GmresStatus::kMaxIterations: return "max_iterations";
        case GmresStatus::kStagnated: return "stagnated";
        case GmresStatus::kNonfinite: return "nonfinite";
    }
    return "unknown";
}

struct GmresResult {
    int iterations = 0;
    double relative_residual = 1.0;  // Givens tahmini
    GmresStatus status = GmresStatus::kMaxIterations;
};

struct GmresWorkspace {
    std::size_t n;
    int m;
    std::vector<double> V, Z, H, cs, sn, g, y;
    std::vector<double> partial, c;  // Gram–Schmidt katsayıları: [parça][vektör], toplam

    GmresWorkspace(std::size_t n_, int m_)
        : n(n_),
          m(m_),
          V(n_ * static_cast<std::size_t>(m_ + 1)),
          Z(n_ * static_cast<std::size_t>(m_)),
          H(static_cast<std::size_t>(m_ + 1) * static_cast<std::size_t>(m_)),
          cs(static_cast<std::size_t>(m_)),
          sn(static_cast<std::size_t>(m_)),
          g(static_cast<std::size_t>(m_ + 1)),
          y(static_cast<std::size_t>(m_)),
          partial(par::kMaxParts * static_cast<std::size_t>(m_)),
          c(static_cast<std::size_t>(m_)) {
        if (m_ < 1) {
            throw std::invalid_argument("GMRES alt uzayı >= 1 olmalı");
        }
    }
    double* v(int j) noexcept { return V.data() + n * static_cast<std::size_t>(j); }
    double* z(int j) noexcept { return Z.data() + n * static_cast<std::size_t>(j); }
    double& h(int i, int j) noexcept {
        return H[static_cast<std::size_t>(i) * static_cast<std::size_t>(m) +
                 static_cast<std::size_t>(j)];
    }
};

namespace detail {

// j. Arnoldi sütunu: w = ws.v(j+1) dikleştirilir (klasik Gram–Schmidt, iki
// geçiş), Givens dönüşümleri uygulanır. Dönüş: yeni köşegen; 0 ise duruş.
// İki geçişli klasik biçim (CGS2) yuvarlama düzeyinde dik taban verir (Giraud,
// Langou, Rozložník & van den Eshof, Numer. Math. 101, 2005, s. 87–100, özet;
// bekçi: test_paralel.py diklik ölçümü). Üstünlüğü: bir geçişin
// bütün iç çarpımları TEK bölgede alınır; değiştirilmiş biçim vektör başına iki
// kısa bölge ister ve küçük ağda bölünemez.
inline double arnoldi_column(GmresWorkspace& ws, int j) {
    HRMA_FPE_SCOPE(guard, "krylov.arnoldi_column");
    double* w = ws.v(j + 1);
    for (int i = 0; i <= j; ++i) {
        ws.h(i, j) = 0.0;
    }
    const double before = norm2(w, ws.n);
    const std::size_t count = static_cast<std::size_t>(j) + 1;
    const std::size_t stride = static_cast<std::size_t>(ws.m);
    const std::size_t parts = par::part_count(ws.n, 0.3 * static_cast<double>(count));
    for (int pass = 0; pass < 2; ++pass) {
        par::for_parts(ws.n, parts, [&](const par::Range& r) {
            for (std::size_t i = 0; i < count; ++i) {
                ws.partial[r.part * stride + i] =
                    dot_range(w + r.lo, ws.v(static_cast<int>(i)) + r.lo, r.hi - r.lo);
            }
        });
        for (std::size_t i = 0; i < count; ++i) {
            double c = 0.0;
            for (std::size_t p = 0; p < parts; ++p) {
                c += ws.partial[p * stride + i];
            }
            ws.c[i] = c;
            ws.h(static_cast<int>(i), j) += c;
        }
        par::for_parts(ws.n, parts, [&](const par::Range& r) {
            constexpr std::size_t kBlock = 1024;  // w'nin bloğu birinci düzey önbellekte kalır
            for (std::size_t lo = r.lo; lo < r.hi; lo += kBlock) {
                const std::size_t hi = lo + kBlock < r.hi ? lo + kBlock : r.hi;
                for (std::size_t i = 0; i < count; ++i) {
                    const double* vi = ws.v(static_cast<int>(i));
                    const double c = ws.c[i];
                    for (std::size_t k = lo; k < hi; ++k) {
                        w[k] -= c * vi[k];
                    }
                }
            }
        });
    }
    double hn = norm2(w, ws.n);
    // Yuvarlama düzeyinde kalan bileşen yön taşımaz (mutlu kırılma).
    if (hn <= 1.0e-14 * before) {
        hn = 0.0;
    } else {
        const double inv = 1.0 / hn;
        par::items(ws.n, 0.3, [&](std::size_t k) { w[k] *= inv; });
    }
    ws.h(j + 1, j) = hn;
    for (int i = 0; i < j; ++i) {
        const std::size_t ii = static_cast<std::size_t>(i);
        const double t = ws.cs[ii] * ws.h(i, j) + ws.sn[ii] * ws.h(i + 1, j);
        ws.h(i + 1, j) = -ws.sn[ii] * ws.h(i, j) + ws.cs[ii] * ws.h(i + 1, j);
        ws.h(i, j) = t;
    }
    const double rho = std::sqrt(ws.h(j, j) * ws.h(j, j) + hn * hn);
    if (rho > 0.0) {
        const std::size_t jj = static_cast<std::size_t>(j);
        ws.cs[jj] = ws.h(j, j) / rho;
        ws.sn[jj] = hn / rho;
        ws.h(j, j) = rho;
        ws.h(j + 1, j) = 0.0;
        const double gj = ws.g[jj];
        ws.g[jj] = ws.cs[jj] * gj;
        ws.g[jj + 1] = -ws.sn[jj] * gj;
    }
    guard.finish();
    return rho;
}

inline void gmres_update(GmresWorkspace& ws, int k, double* x) {
    HRMA_FPE_SCOPE(guard, "krylov.gmres_update");
    for (int i = k; i-- > 0;) {
        double s = ws.g[static_cast<std::size_t>(i)];
        for (int c = i + 1; c < k; ++c) {
            s -= ws.h(i, c) * ws.y[static_cast<std::size_t>(c)];
        }
        ws.y[static_cast<std::size_t>(i)] = s / ws.h(i, i);
    }
    for (int c = 0; c < k; ++c) {
        const double yc = ws.y[static_cast<std::size_t>(c)];
        const double* zc = ws.z(c);
        par::items(ws.n, 0.3, [&](std::size_t q) { x[q] += yc * zc[q]; });
    }
    guard.finish();
}

}  // namespace detail

// A x = b, x0 = 0, sağ önkoşul z = P(v). `matvec(v, Av) -> bool`,
// `precond(v, z)`. En çok ws.m iterasyon, yeniden başlatma yok (Newton dışı
// yineleme zaten yeniden başlatmadır).
template <class MatVec, class Precond>
GmresResult fgmres(GmresWorkspace& ws, const MatVec& matvec, const Precond& precond,
                   const double* b, double* x, double rtol) {
    GmresResult res;
    const std::size_t n = ws.n;
    par::items(n, 0.2, [&](std::size_t k) { x[k] = 0.0; });
    const double beta = norm2(b, n);
    if (!std::isfinite(beta)) {
        res.status = GmresStatus::kNonfinite;
        return res;
    }
    if (beta == 0.0) {
        res.relative_residual = 0.0;
        res.status = GmresStatus::kConverged;
        return res;
    }
    par::items(n, 0.5, [&](std::size_t k) { ws.V[k] = b[k] / beta; });
    for (double& gk : ws.g) {
        gk = 0.0;
    }
    ws.g[0] = beta;
    int used = 0;
    for (int j = 0; j < ws.m; ++j) {
        precond(ws.v(j), ws.z(j));
        const bool ok = matvec(ws.z(j), ws.v(j + 1));
        ++res.iterations;
        if (!ok || !std::isfinite(norm2(ws.v(j + 1), n))) {
            res.status = GmresStatus::kNonfinite;
            break;
        }
        const double pivot = detail::arnoldi_column(ws, j);
        if (pivot == 0.0) {
            res.status = GmresStatus::kStagnated;
            break;
        }
        used = j + 1;
        res.relative_residual = std::fabs(ws.g[static_cast<std::size_t>(j) + 1]) / beta;
        if (res.relative_residual <= rtol) {
            res.status = GmresStatus::kConverged;
            break;
        }
    }
    if (used > 0) {
        detail::gmres_update(ws, used, x);
    }
    return res;
}

struct SteadyProblem {
    GridMetrics grid;
    double gamma = 0.0;
    BoundarySpec bc;
    double length = 0.0;             // kalıntı ölçeği ρ₀a₀/L'nin L'si
    std::size_t num_monitors = 0;    // geri çağırmanın yazdığı izleme sayısı
    const ViscousLineData* visc = nullptr;  // yalnız önkoşula girer (donmuş μ)
};

enum class SteadyMethod {
    kNewtonKrylov,  // satır gevşetme başlangıcı + GMRES'li Newton
    kTwoWayLine,    // yalnız iki yönlü satır örtük (adım başına 1 kalıntı çağrısı)
};

// ALGORİTMA AYARLARI (fizik değil; kökü değiştirmezler). Varsayılanlar 22 Ara
// 2026'da altı vakada ölçülerek seçildi; kalıntı çağrısı sayısı (Newton–Krylov,
// ürün toleransı): sıvı lüle 60×12 → 227, 120×24 → 395; tests/cfd lülesi 60×12 →
// 231, 120×24 → 525; aynı lüle iç şoklu 60×12 → 707, 120×24 → 1113. Şoksuz
// vakalar denenen bütün ayarlarda yakınsadı; şoklu vakada ayar etkisi büyüktür
// (çağrı sayısı 2-4 kat oynuyor, bazı ayarlar bütçede bitiyor).
inline constexpr std::array<double, 3> kReliefCaps{1.0e3, 3.0e2, 1.0e2};

struct NewtonOptions {
    SteadyMethod method = SteadyMethod::kNewtonKrylov;
    SteadyCriteria criteria;
    CflController cfl;
    SplitOptions split;
    // başlangıç aşaması
    long startup_max_steps = 60;
    double startup_drop = 1.0e-2;      // kalıntı bu orana inince Newton'a geç
    int startup_slow_steps = 5;        // bu kadar ARDIŞIK tam adım < %20 indirirse Newton'a geç
    int startup_cycles = 2;
    // Newton aşaması
    int precond_cycles = 1;
    // Satır süpürmesinin SABİT parça sayısı (line_implicit.hpp). 8: yedi vakada
    // kalıntı çağrısı 1'e göre −%36 … +%10 (docs/…/cfd-paralel/OLCUM.md §4).
    int precond_parts = 8;
    int gmres_max_iterations = 30;
    double forcing_max = 0.3;
    double forcing_min = 1.0e-3;
    // adım denetimi
    double max_relative_change = 0.3;  // ρ ve p'nin bir adımda en çok bağıl azalışı/artışı
    double residual_growth = 2.0;      // kabul için m(δ)/m(0) üst sınırı
    int max_backtracks = 3;            // değerlendirilemeyen/aşırı büyüyen adımda yarılama
    int max_escalations = 3;           // plato/duruş hükmünden önce CFL tavanını ×10 deneme
    // Plato/duruş hükmü (ya da CFL tabanı) gelince CFL TAVANI sırayla kReliefCaps'e
    // indirilip aynı alandan sürdürülür; bu kadar basamak denenir (0: kapalı).
    // NEDEN: en ince ağda minmod'un kırıkları iki durum arasında zıplar ve büyük
    // CFL'li Newton o zıplamayı izler; sonlu sözde adım zıplamayı söndürür. Hangi
    // tavanın yettiği vakaya bağlıdır (hrma/cfd3d/gate.py CFL_LADDER ile aynı
    // basamaklar, orada ölçüldü). Kök değişmez.
    int max_reliefs = 0;
    int line_search_steps = 3;         // tam adım kalıntıyı BÜYÜTTÜYSE denenen yarılama

    void validate() const {
        criteria.validate();
        cfl.validate();
        const bool finite = std::isfinite(startup_drop) && std::isfinite(forcing_max) &&
                            std::isfinite(forcing_min) && std::isfinite(max_relative_change) &&
                            std::isfinite(residual_growth) && std::isfinite(split.delta_rel);
        if (!finite || startup_max_steps < 0 || startup_drop <= 0.0 || startup_slow_steps < 1 ||
            startup_cycles < 1 || precond_cycles < 1 || precond_parts < 1 || gmres_max_iterations < 1 ||
            forcing_min <= 0.0 ||
            forcing_max < forcing_min || forcing_max >= 1.0 || max_relative_change <= 0.0 ||
            max_relative_change >= 1.0 || residual_growth < 1.0 || max_backtracks < 0 ||
            line_search_steps < 0 || max_escalations < 0 ||
            max_reliefs < 0 || max_reliefs > static_cast<int>(kReliefCaps.size()) || split.delta_rel < 0.0) {
            throw std::invalid_argument("Newton–Krylov seçenekleri geçersiz (aralık dışı)");
        }
    }
};

struct StepRecord {
    long step;
    int phase;              // 0 başlangıç durumu, 1 satır gevşetme, 2 Newton–Krylov
    double residual;        // yoğunluk L2 (kâhin ölçeği)
    double residual_total;  // dört denklem, ölçekli
    double cfl;
    double alpha;
    int gmres_iterations;
    double gmres_relative_residual;
    long residual_calls;
    int rejections;
};

struct SteadyReport {
    StopReason reason = StopReason::kRunning;
    std::ptrdiff_t bad_cell = -1;
    long residual_calls = 0;
    long rejected_steps = 0;
    int escalations = 0;  // plato/duruşta CFL tavanı yükseltme sayısı
    int reliefs = 0;      // CFL tavanı indirme sayısı (max_reliefs)
    double callback_seconds = 0.0;
    double kernel_seconds = 0.0;
    std::vector<StepRecord> steps;
    std::vector<std::vector<double>> monitors;
    PlateauVerdict plateau;
};

template <class ResidualFn>
class NewtonKrylovSolver {
public:
    NewtonKrylovSolver(const SteadyProblem& pb, const NewtonOptions& opt, ResidualFn& residual)
        : pb_(pb),
          opt_(opt),
          residual_(residual),
          n_(pb.grid.cells()),
          geo_(pb.grid),
          w_(n_),
          blocks_(n_, true),
          relax_(pb.grid.ni, pb.grid.nj),
          gmres_(4 * n_, opt.gmres_max_iterations),
          R_(4 * n_),
          Rt_(4 * n_),
          Ut_(4 * n_),
          Ub_(4 * n_),
          Rb_(4 * n_),
          dt_(n_),
          vdt_(n_),
          weight_(n_),
          rhs_(4 * n_),
          dx_(4 * n_),
          tmp_(4 * n_),
          mon_(pb.num_monitors),
          monb_(pb.num_monitors) {
        opt_.validate();
        const double a0 = std::sqrt(pb.gamma * pb.bc.R * pb.bc.T0);
        const double rho0 = pb.bc.P0 / (pb.bc.R * pb.bc.T0);
        scale_[0] = rho0;
        scale_[1] = scale_[2] = rho0 * a0;
        scale_[3] = rho0 * a0 * a0;
        rate_ = a0 / pb.length;
        double vsum = 0.0;
        for (std::size_t c = 0; c < n_; ++c) {
            vsum += pb.grid.volume[c];
        }
        for (std::size_t c = 0; c < n_; ++c) {
            weight_[c] = std::sqrt(pb.grid.volume[c] / vsum) / rate_;
        }
    }

    // U (SoA, 4n) yerinde ilerletilir; dönen U her zaman son KABUL EDİLMİŞ
    // (fiziksel) durumdur.
    SteadyReport run(double* U) {
        SteadyReport rep;
        const auto t0 = Clock::now();
        solve(U, rep);
        rep.kernel_seconds = seconds(t0) - rep.callback_seconds;
        return rep;
    }

private:
    using Clock = std::chrono::steady_clock;
    static double seconds(Clock::time_point t0) {
        return std::chrono::duration<double>(Clock::now() - t0).count();
    }

    bool evaluate(const double* U, double* R, SteadyReport& rep) {
        const auto t0 = Clock::now();
        const bool ok = residual_(U, R, mon_.data());
        rep.callback_seconds += seconds(t0);
        ++rep.residual_calls;
        if (!ok) {
            return false;
        }
        const bool bad = par::maximum(4 * n_, 0.5, 0, [&](std::size_t lo, std::size_t hi) {
            int any = 0;
            for (std::size_t k = lo; k < hi; ++k) {
                any |= static_cast<int>(!std::isfinite(R[k]));
            }
            return any;
        }) != 0;
        if (bad) {
            return false;
        }
        for (double v : mon_) {
            if (!std::isfinite(v)) {
                return false;
            }
        }
        return true;
    }

    // Dört denklemin ölçekli hacim ağırlıklı L2 normu.
    double total_norm(const double* R) const noexcept {
        double s = 0.0;
        for (std::size_t q = 0; q < 4; ++q) {
            const double is = 1.0 / scale_[q];
            for (std::size_t c = 0; c < n_; ++c) {
                const double v = R[q * n_ + c] * is * weight_[c];
                s += v * v;
            }
        }
        return std::sqrt(s);
    }

    void assemble(const double* U) {
        HRMA_FPE_SCOPE(guard, "krylov.prepare");
        load_primitives(cspan(U, 4 * n_), n_, pb_.gamma, w_);
        assemble_two_way(w_, pb_.grid, geo_, pb_.gamma, pb_.bc, opt_.split, pb_.visc, blocks_);
        guard.finish();
    }
    // Tekil pivot bloğu geçici bir hâldir (büyük CFL'de V/Δt payı küçük; ince soğuk
    // duvarda ilk adımlarda ölçüldü): koşuyu istisnayla düşürmek yerine adım reddedilmiş
    // sayılır ve CFL kesilir. false: CFL tabanı aşıldı (adlı duruş).
    bool factor_or_cut(CflController& cfl, SteadyReport& rep) {
        for (;;) {
            try {
                factor(cfl.cfl);
                return true;
            } catch (const SingularBlockError&) {
                ++rep.rejected_steps;
                if (!cfl.reject() && !relieve(cfl, rep)) {
                    return false;
                }
            }
        }
    }

    void factor(double cfl) {
        HRMA_FPE_SCOPE(guard, "krylov.factor");
        local_time_step(w_, pb_.grid, geo_, pb_.gamma, cfl, TimeStepFaces::kAll,
                        span(dt_.data(), n_));
        par::items(n_, 1.0, [&](std::size_t c) { vdt_[c] = pb_.grid.volume[c] / dt_[c]; });
        relax_.factor(blocks_, cspan(vdt_.data(), n_), true);
        guard.finish();
    }

    // z (ölçekli δU, hücre öncelikli) = M⁻¹ r (ölçekli kalıntı uzayı).
    void precondition(const double* r, double* z, int cycles) {
        HRMA_FPE_SCOPE(guard, "krylov.precondition");
        par::items(n_, 3.0, [&](std::size_t c) {
            const double f = pb_.grid.volume[c] / weight_[c];
            for (std::size_t q = 0; q < 4; ++q) {
                tmp_[4 * c + q] = r[4 * c + q] * f * scale_[q];
            }
        });
        relax_.apply(blocks_, cspan(tmp_.data(), 4 * n_), span(z, 4 * n_), cycles,
                     static_cast<std::size_t>(opt_.precond_parts));
        par::items(n_, 2.0, [&](std::size_t c) {
            for (std::size_t q = 0; q < 4; ++q) {
                z[4 * c + q] /= scale_[q];
            }
        });
        guard.finish();
    }

    void load_rhs() noexcept {
        for (std::size_t q = 0; q < 4; ++q) {
            for (std::size_t c = 0; c < n_; ++c) {
                rhs_[4 * c + q] = R_[q * n_ + c] * weight_[c] / scale_[q];
            }
        }
    }

    // U_t = U + a·S·x
    void trial(const double* U, const double* x, double a) noexcept {
        for (std::size_t q = 0; q < 4; ++q) {
            const double f = a * scale_[q];
            par::items(n_, 1.0, [&](std::size_t c) {
                Ut_[q * n_ + c] = U[q * n_ + c] + f * x[4 * c + q];
            });
        }
    }

    // m(δ): U_t ve R_t için geri Euler kalıntısının ölçekli normu.
    double unsteady_norm(const double* U) const noexcept {
        double s = 0.0;
        for (std::size_t q = 0; q < 4; ++q) {
            const double is = 1.0 / scale_[q];
            for (std::size_t c = 0; c < n_; ++c) {
                const std::size_t k = q * n_ + c;
                const double v = ((Ut_[k] - U[k]) / dt_[c] - Rt_[k]) * is * weight_[c];
                s += v * v;
            }
        }
        return std::sqrt(s);
    }

    double state_norm(const double* U) const noexcept {
        double s = 0.0;
        for (std::size_t q = 0; q < 4; ++q) {
            const double is = 1.0 / scale_[q];
            for (std::size_t c = 0; c < n_; ++c) {
                const double v = U[q * n_ + c] * is;
                s += v * v;
            }
        }
        return std::sqrt(s);
    }

    // ρ ve p'nin doğrusallaştırılmış bağıl değişimi ≤ θ olacak en büyük adım.
    double step_limit(const double* x) const noexcept {
        const double theta = opt_.max_relative_change;
        const double g1 = pb_.gamma - 1.0;
        double a = 1.0;
        for (std::size_t c = 0; c < n_; ++c) {
            const Prim& w = w_[c];
            const double dr = std::fabs(x[4 * c] * scale_[0]);
            const double ke = 0.5 * (w.uz * w.uz + w.ur * w.ur);
            const double dp =
                std::fabs(g1 * (ke * x[4 * c] * scale_[0] - w.uz * x[4 * c + 1] * scale_[1] -
                                w.ur * x[4 * c + 2] * scale_[2] + x[4 * c + 3] * scale_[3]));
            if (a * dr > theta * w.rho) {
                a = theta * w.rho / dr;
            }
            if (a * dp > theta * w.p) {
                a = theta * w.p / dp;
            }
        }
        return a;
    }

    // Sonraki tavan basamağı; basamak kalmadıysa false. CFL basamağın onda birinden
    // yeniden büyür (taban aşıldıysa da oradan başlar).
    bool relieve(CflController& cfl, SteadyReport& rep) const noexcept {
        if (rep.reliefs >= opt_.max_reliefs) {
            return false;
        }
        cfl.max = std::max(cfl.floor, kReliefCaps[static_cast<std::size_t>(rep.reliefs)]);
        cfl.cfl = std::max(cfl.floor, 0.1 * cfl.max);
        ++rep.reliefs;
        return true;
    }

    void solve(double* U, SteadyReport& rep) {
        const double g = pb_.gamma;
        rep.bad_cell = first_nonphysical_cell(cspan(U, 4 * n_), n_, g);
        if (rep.bad_cell >= 0) {
            rep.reason = StopReason::kNonphysicalInitial;
            return;
        }
        if (!evaluate(U, R_.data(), rep)) {
            rep.reason = StopReason::kResidualNonfinite;
            return;
        }
        const double rho_scale = scale_[0] * rate_;
        SteadyMonitor mon(opt_.criteria, mon_.size());
        double res = density_residual_norm(R_.data(), pb_.grid.volume.data(), n_, rho_scale);
        double tot = total_norm(R_.data());
        const double tot0 = tot;
        mon.record(0, res, mon_.data());
        rep.steps.push_back({0, 0, res, tot, opt_.cfl.cfl, 0.0, 0, 0.0, rep.residual_calls, 0});
        CflController cfl = opt_.cfl;
        cfl.begin(tot0);
        const bool use_krylov = opt_.method == SteadyMethod::kNewtonKrylov;
        bool newton = use_krylov && opt_.startup_max_steps == 0;
        double eta = opt_.forcing_max;
        int slow = 0;
        const double sqrt_eps = std::sqrt(std::numeric_limits<double>::epsilon());
        const double u_norm = state_norm(U);

        for (long step = 1;; ++step) {
            rep.reason = mon.verdict(rep.residual_calls);
            if ((rep.reason == StopReason::kPlateau || rep.reason == StopReason::kStalled) &&
                rep.escalations < opt_.max_escalations) {
                // Hüküm vermeden önce CFL tavanı yükseltilir; yine durursa ADIYLA biter.
                ++rep.escalations;
                cfl.escalate(10.0);
                mon.restart_windows();
                rep.reason = StopReason::kRunning;
            }
            if ((rep.reason == StopReason::kPlateau || rep.reason == StopReason::kStalled) &&
                relieve(cfl, rep)) {
                mon.restart_windows();
                rep.reason = StopReason::kRunning;
            }
            if (rep.reason != StopReason::kRunning) {
                break;
            }
            if (use_krylov && !newton &&
                (tot <= opt_.startup_drop * tot0 || step > opt_.startup_max_steps ||
                 slow >= opt_.startup_slow_steps)) {
                newton = true;
            }
            assemble(U);
            if (!factor_or_cut(cfl, rep)) {
                rep.reason = StopReason::kCflFloor;
                break;
            }
            load_rhs();
            int rejections = 0;
            GmresResult lin;
            double alpha = 0.0;
            double res_new = res;
            double merit = tot;
            bool accepted = false;
            bool limited = false;
            while (!accepted) {
                if (newton) {
                    auto matvec = [&](const double* z, double* out) {
                        const double zn = norm2(z, 4 * n_);
                        if (zn == 0.0) {
                            for (std::size_t k = 0; k < 4 * n_; ++k) {
                                out[k] = 0.0;
                            }
                            return true;
                        }
                        const double eps = sqrt_eps * std::sqrt(1.0 + u_norm) / zn;
                        trial(U, z, eps);
                        if (!evaluate(Ut_.data(), Rt_.data(), rep)) {
                            return false;
                        }
                        for (std::size_t q = 0; q < 4; ++q) {
                            const double is = 1.0 / scale_[q];
                            par::items(n_, 2.0, [&](std::size_t c) {
                                const std::size_t k = q * n_ + c;
                                out[4 * c + q] =
                                    weight_[c] * (z[4 * c + q] / dt_[c] -
                                                  (Rt_[k] - R_[k]) * is / eps);
                            });
                        }
                        return true;
                    };
                    auto precond = [&](const double* r, double* z) {
                            precondition(r, z, opt_.precond_cycles);
                    };
                    lin = fgmres(gmres_, matvec, precond, rhs_.data(), dx_.data(), eta);
                } else {
                    precondition(rhs_.data(), dx_.data(), opt_.startup_cycles);
                }
                alpha = step_limit(dx_.data());
                limited = alpha < 1.0;
                const bool finite_step =
                    std::isfinite(alpha) && lin.status != GmresStatus::kNonfinite;
                // DOĞRU ARAMASI: minmod/sensör kırıklarında yarı düzgün Newton iki
                // durum arasında gidip gelebilir (ölçüldü, sıvı lüle 60×12,
                // cfl_start = 5: kalıntı 2,6e-4 ⟷ 3,0e-4 periyot 2). Ölçüt kararlı
                // kalıntı değil ÇÖZÜLEN denklemin (geri Euler) kalıntısıdır:
                //     m(δ) = ‖(U+δ−Uⁿ)/Δt − R(U+δ)‖,  m(0) = ‖R(Uⁿ)‖.
                // Newton yönü m için iniş yönüdür; ‖R‖ için sonlu CFL'de DEĞİLDİR
                // (ölçüldü, 120×24 şoklu lüle, aynı ayarlar: ‖R‖ ölçütüyle 374 adım /
                // 3573 çağrı, m ile 183 adım / 2267 çağrı). m büyürse yarım adımlar
                // denenir, en küçük m'li deneme alınır. CFL → ∞ iken m = ‖R‖.
                double best = std::numeric_limits<double>::infinity();
                double best_alpha = 0.0;
                int failures = 0;
                int searched = 0;
                double a = alpha;
                while (finite_step) {
                    trial(U, dx_.data(), a);
                    const bool ok = first_nonphysical_cell(cspan(Ut_.data(), 4 * n_), n_, g) < 0 &&
                                    evaluate(Ut_.data(), Rt_.data(), rep);
                    const double t = ok ? unsteady_norm(U) : std::numeric_limits<double>::infinity();
                    const bool usable = ok && t <= opt_.residual_growth * tot;
                    if (usable && t < best) {
                        best = t;
                        best_alpha = a;
                        Ub_.swap(Ut_);
                        Rb_.swap(Rt_);
                        monb_ = mon_;
                    }
                    if (usable) {
                        if (t <= tot || searched >= opt_.line_search_steps) {
                            break;
                        }
                        ++searched;
                    } else if (++failures > opt_.max_backtracks) {
                        break;
                    }
                    a *= 0.5;
                }
                if (best_alpha > 0.0) {
                    accepted = true;
                    alpha = best_alpha;
                    merit = best;
                }
                if (!accepted) {
                    ++rejections;
                    ++rep.rejected_steps;
                    if ((!cfl.reject() && !relieve(cfl, rep)) || !factor_or_cut(cfl, rep)) {
                        rep.reason = StopReason::kCflFloor;
                        rep.monitors = mon.monitors();
                        rep.plateau = mon.plateau();
                        return;
                    }
                }
            }
            for (std::size_t k = 0; k < 4 * n_; ++k) {
                U[k] = Ub_[k];
                R_[k] = Rb_[k];
            }
            const double tot_new = total_norm(R_.data());
            res_new = density_residual_norm(R_.data(), pb_.grid.volume.data(), n_, rho_scale);
            rep.steps.push_back({step, newton ? 2 : 1, res_new, tot_new, cfl.cfl, alpha,
                                 lin.iterations, newton ? lin.relative_residual : 0.0,
                                 rep.residual_calls, rejections});
            // Başlangıç aşaması plato/duruş hükmüne girmez: orada durmanın karşılığı
            // koşuyu bitirmek değil Newton'a geçmektir (aşağıda).
            mon.record(step, res_new, monb_.data(),
                       (use_krylov && !newton) || limited || cfl.recovering());
            if (newton) {
                // Eisenstat–Walker 2. seçim (γ = 0,9; üs 2), [min, max] ile kelepçeli.
                const double q = tot_new / tot;
                eta = std::min(opt_.forcing_max, std::max(opt_.forcing_min, 0.9 * q * q));
            }
            slow = (!limited && tot_new > 0.8 * tot) ? slow + 1 : 0;
            cfl.accept(alpha, limited, merit <= tot, tot_new);
            res = res_new;
            tot = tot_new;
        }
        rep.monitors = mon.monitors();
        rep.plateau = mon.plateau();
    }

    SteadyProblem pb_;
    NewtonOptions opt_;
    ResidualFn& residual_;
    std::size_t n_;
    FaceGeometry geo_;
    std::vector<Prim> w_;
    StencilBlocks blocks_;
    LineRelaxation relax_;
    GmresWorkspace gmres_;
    std::vector<double> R_, Rt_, Ut_, Ub_, Rb_, dt_, vdt_, weight_, rhs_, dx_, tmp_, mon_, monb_;
    double scale_[4] = {1.0, 1.0, 1.0, 1.0};
    double rate_ = 1.0;
};

}  // namespace hrma::native::implicit
