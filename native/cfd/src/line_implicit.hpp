// line_implicit.hpp — satır örtük gevşetme: j-yönü (kâhin) ve iki yönlü (i + j).
//
// 1. `assemble_line_j`: kâhin hrma/cfd/relax_implicit.py `line_implicit_delta`
//    sisteminin aynısı (A± spektral bölme, i-yüzlerinde yalnız skaler sönüm,
//    duvarda skaler sönüm, eksenel simetri kaynağı nokta örtük).
// 2. `assemble_two_way`: beş noktalı birinci mertebe sistem. i-bağlaşımı
//    ATILMAZ; duvar, giriş ve çıkış sınırları analitik doğrusallaştırılır.
//    `LineRelaxation` bu sistemi dönüşümlü satır Gauss–Seidel ile çözer:
//    j-satırları (i artan, i azalan) sonra i-satırları (j artan, j azalan).
//    Satır gevşetme fikri: Wright, Candler & Bose, AIAA J. 36(9), 1998,
//    1603-1609, DOI 10.2514/2.586 (künye Crossref'te doğrulandı; metin
//    okunmadı — süpürme sırası burada seçildi, kaynağa atfedilmez).
//    Süpersonik bölgede i artan süpürme bilgi yönünü izler; boğaz öncesi
//    ses altı bölgede eksenel akustik bağlaşımı i-satırları taşır.
//
// Dizi yerleşimi (SOZLESME.md): U[4][ni][nj] SoA; hücre c = i*nj + j; j = 0
// eksen, j = nj−1 duvar; face_i (ni+1,nj,2), face_j (ni,nj+1,2), 2π içerir.
// İç doğrusal cebir dizileri hücre öncelikli: bloklar [c][16], vektörler [c][4].
//
// Bellek yalnız kurucularda ayrılır. Paylaşılan durum yok; aynı yöndeki
// satırların çarpanlaması bağımsızdır (N-8 OpenMP kartı doğrudan bölebilir).
#pragma once

#include <cmath>
#include <cstddef>
#include <cstdint>
#include <stdexcept>
#include <string>
#include <vector>

#include "block_tridiag.hpp"
#include "fpe.hpp"
#include "jacobians.hpp"
#include "par.hpp"
#include "span_checked.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::implicit {

using cspan = span_checked<const double>;
using span = span_checked<double>;

// AxisymGrid metrikleri (girdi, sahipsiz).
struct GridMetrics {
    std::size_t ni = 0;
    std::size_t nj = 0;
    cspan volume;       // (ni, nj)
    cspan area_planar;  // (ni, nj)
    cspan face_i;       // (ni+1, nj, 2)
    cspan face_j;       // (ni, nj+1, 2)
    std::size_t cells() const noexcept { return ni * nj; }
};

// Birim normaller ve alanlar (euler_core._unit_normals: sıfır alan → (0,1)).
struct FaceGeometry {
    std::vector<double> ni_z, ni_r, area_i;  // (ni+1)*nj
    std::vector<double> nj_z, nj_r, area_j;  // ni*(nj+1)

    explicit FaceGeometry(const GridMetrics& m) {
        fill(m.face_i, (m.ni + 1) * m.nj, ni_z, ni_r, area_i);
        fill(m.face_j, m.ni * (m.nj + 1), nj_z, nj_r, area_j);
    }

private:
    static void fill(cspan face, std::size_t n, std::vector<double>& nz, std::vector<double>& nr,
                     std::vector<double>& area) {
        nz.resize(n);
        nr.resize(n);
        area.resize(n);
        for (std::size_t f = 0; f < n; ++f) {
            const double sz = face[2 * f];
            const double sr = face[2 * f + 1];
            const double s = std::sqrt(sz * sz + sr * sr);
            // Bölme KOŞULSUZ ve bölen hiç 0 değil: `s > 0 ? sz / s : 0` yazılınca
            // fast yapısında vektörleştirici bölmeyi öne çekiyor, eksen yüzünde
            // (s = 0) sahte 0/0 bayrağı kalkıyordu (ölçüldü: FE_INVALID).
            const double safe = s > 0.0 ? s : 1.0;
            area[f] = s;
            nz[f] = sz / safe;
            nr[f] = sr / safe + (s > 0.0 ? 0.0 : 1.0);
        }
    }
};

// İlk fiziksel olmayan hücre (ρ ≤ 0, p ≤ 0 ya da sonlu değil); yoksa -1.
// Önce isfinite, sonra karşılaştırma: NaN sıralı karşılaştırmaya girmez,
// yani bu işlev kayan nokta bayrağı kaldırmaz (taşma dışında).
inline std::ptrdiff_t first_nonphysical_cell(cspan U, std::size_t n, double g) noexcept {
    std::ptrdiff_t found[par::kMaxParts];
    for (std::ptrdiff_t& f : found) {
        f = -1;
    }
    par::rows(n, 2.0, [&](const par::Range& part) {
        for (std::size_t c = part.lo; c < part.hi; ++c) {
            const double r = U[c];
            const double mz = U[n + c];
            const double mr = U[2 * n + c];
            const double e = U[3 * n + c];
            if (!std::isfinite(r) || !std::isfinite(mz) || !std::isfinite(mr) || !std::isfinite(e) ||
                r <= 0.0) {
                found[part.part] = static_cast<std::ptrdiff_t>(c);
                return;
            }
            const double p = cons_to_prim(r, mz, mr, e, g).p;
            if (!std::isfinite(p) || p <= 0.0) {
                found[part.part] = static_cast<std::ptrdiff_t>(c);
                return;
            }
        }
    });
    for (const std::ptrdiff_t f : found) {
        if (f >= 0) {
            return f;
        }
    }
    return -1;
}

inline void load_primitives(cspan U, std::size_t n, double g, std::vector<Prim>& w) {
    par::items(n, 2.0, [&](std::size_t c) {
        w[c] = cons_to_prim(U[c], U[n + c], U[2 * n + c], U[3 * n + c], g);
    });
}

enum class TimeStepFaces {
    kAll,        // euler_core.local_dt_axisym
    kAxialOnly,  // relax_implicit.local_dt_axial (j örtükken adımı j sınırlamaz)
};

// Δt = CFL·V / Σ_yüz (|u·S| + a|S|).
inline void local_time_step(const std::vector<Prim>& w, const GridMetrics& m,
                            const FaceGeometry& geo, double g, double cfl, TimeStepFaces faces,
                            span dt) {
    par::each(m.ni, m.nj, 8.0, [&](std::size_t i) {
        for (std::size_t j = 0; j < m.nj; ++j) {
            const std::size_t c = i * m.nj + j;
            const double a = sound_speed(w[c], g);
            auto speed = [&](cspan face, const std::vector<double>& area, std::size_t f) {
                return std::fabs(w[c].uz * face[2 * f] + w[c].ur * face[2 * f + 1]) + a * area[f];
            };
            double s = speed(m.face_i, geo.area_i, c) + speed(m.face_i, geo.area_i, c + m.nj);
            if (faces == TimeStepFaces::kAll) {
                const std::size_t f = i * (m.nj + 1) + j;
                s = s + speed(m.face_j, geo.area_j, f) + speed(m.face_j, geo.area_j, f + 1);
            }
            dt[c] = cfl * m.volume[c] / s;
        }
    });
}

// Viskoz sol taraf girdisi (kâhin `viscous_jacobian_blocks`). μ(T) yasası
// burada YOK: hücre ve duvar μ'sü çağırandan gelir (viskoz kulvarın kaynağı).
struct ViscousLineData {
    cspan mu;       // (ni, nj) laminer μ
    cspan mu_t;     // (ni, nj) ya da boş → laminer
    cspan mu_wall;  // (ni) duvar sıcaklığında μ
    cspan d_j;      // (ni, nj−1) merkez→merkez vektörünün yüz normaline izdüşümü
    cspan d_wall;   // (ni) merkez→duvar yüzü izdüşümü
    cspan d_i;      // (ni−1, nj) ya da boş → i-yüzü viskoz bağlaşımı kurulmaz
    double cp = 0.0;
    double prandtl = 0.0;
    double prandtl_t = 0.0;
    double R = 0.0;
    bool adiabatic_wall = true;
};

namespace detail {

inline void add_block(double* dst, const double* src, double sign) noexcept {
    for (std::size_t e = 0; e < kBs; ++e) {
        dst[e] += sign * src[e];
    }
}

// Bir iç yüzün (lo, hi) ince tabaka blokları.
inline void viscous_face(const ViscousLineData& v, const std::vector<Prim>& w, std::size_t lo,
                         std::size_t hi, double nz, double nr, double area, double d, double g,
                         double* b_lo, double* b_hi) noexcept {
    const double mu_f = 0.5 * (v.mu[lo] + v.mu[hi]);
    double mu_eff = mu_f;
    double k = v.cp * (mu_f / v.prandtl);
    if (v.mu_t.size() != 0) {
        const double mt = 0.5 * (v.mu_t[lo] + v.mu_t[hi]);
        mu_eff = mu_f + mt;
        k = v.cp * (mu_f / v.prandtl + mt / v.prandtl_t);
    }
    const double uz = 0.5 * (w[lo].uz + w[hi].uz);
    const double ur = 0.5 * (w[lo].ur + w[hi].ur);
    double P[12];
    primitive_transform(w[lo], g, v.R, P);
    thin_layer_block(nz, nr, mu_eff, k, uz, ur, area / d, P, b_lo);
    primitive_transform(w[hi], g, v.R, P);
    thin_layer_block(nz, nr, mu_eff, k, uz, ur, area / d, P, b_hi);
}

inline void viscous_wall(const ViscousLineData& v, const std::vector<Prim>& w, std::size_t i,
                         std::size_t c, double nz, double nr, double area, double g,
                         double* b) noexcept {
    const double mu = v.mu_wall[i];
    const double k = v.adiabatic_wall ? 0.0 : v.cp * (mu / v.prandtl);
    double P[12];
    primitive_transform(w[c], g, v.R, P);
    thin_layer_block(nz, nr, mu, k, 0.0, 0.0, area / v.d_wall[i], P, b);
}

// Eksenel simetri kaynağı p·2π·A_düzlem'in nokta örtük payı (r-momentum satırı).
inline void add_source(const Prim& w, double area_planar, double g, double* d) noexcept {
    constexpr double kTwoPi = 2.0 * 3.141592653589793238462643383279502884;
    const double src = kTwoPi * area_planar * (g - 1.0);
    const double ke = 0.5 * (w.uz * w.uz + w.ur * w.ur);
    d[8] -= src * ke;
    d[9] += src * w.uz;
    d[10] += src * w.ur;
    d[11] -= src;
}

}  // namespace detail

// Beş noktalı blok sistem. S/N: j∓1, W/E: i∓1; hepsi SATIR c'ye ait.
struct StencilBlocks {
    std::vector<double> D, S, N, W, E;

    explicit StencilBlocks(std::size_t cells, bool two_way)
        : D(cells * kBs),
          S(cells * kBs),
          N(cells * kBs),
          W(two_way ? cells * kBs : 0),
          E(two_way ? cells * kBs : 0) {}

    static double* at(std::vector<double>& v, std::size_t c) noexcept {
        return span(v.data(), v.size()).subspan(c * kBs, kBs).data();
    }
    static const double* at(const std::vector<double>& v, std::size_t c) noexcept {
        return cspan(v.data(), v.size()).subspan(c * kBs, kBs).data();
    }
    void clear() {
        for (std::vector<double>* v : {&D, &S, &N, &W, &E}) {
            par::items(v->size(), 0.2, [&](std::size_t k) { (*v)[k] = 0.0; });
        }
    }
};

// Kâhin `line_implicit_delta` sistemi: M·ΔU = V·dudt, M = V/Δt + j-yönü.
inline void assemble_line_j(const std::vector<Prim>& w, const GridMetrics& m,
                            const FaceGeometry& geo, double g, cspan dt,
                            const ViscousLineData* visc, StencilBlocks& b) {
    b.clear();
    const std::size_t nj = m.nj;
    par::each(m.ni, nj, 60.0, [&](std::size_t i) {
        for (std::size_t j = 0; j < nj; ++j) {
            const std::size_t c = i * nj + j;
            const double a = sound_speed(w[c], g);
            const double dn = std::fabs(w[c].uz * m.face_i[2 * c] + w[c].ur * m.face_i[2 * c + 1]) +
                              a * geo.area_i[c];
            const std::size_t u = c + nj;
            const double up = std::fabs(w[c].uz * m.face_i[2 * u] + w[c].ur * m.face_i[2 * u + 1]) +
                              a * geo.area_i[u];
            double diag = m.volume[c] / dt[c] + 0.5 * (dn + up);
            if (j + 1 == nj) {
                const std::size_t f = i * (nj + 1) + nj;
                diag += 0.5 *
                        ((std::fabs(w[c].uz * geo.nj_z[f] + w[c].ur * geo.nj_r[f]) + a) *
                         geo.area_j[f]);
            }
            double* D = StencilBlocks::at(b.D, c);
            for (std::size_t e = 0; e < kBs; e += 5) {
                D[e] = diag;
            }
        }
        for (std::size_t j = 0; j + 1 < nj; ++j) {
            const std::size_t lo = i * nj + j;
            const std::size_t f = i * (nj + 1) + j + 1;
            double ap[16];
            double am[16];
            face_split(w[lo], w[lo + 1], geo.nj_z[f], geo.nj_r[f], geo.area_j[f], g,
                       FluxSplit::kSpectral, 0.0, ap, am);
            detail::add_block(StencilBlocks::at(b.D, lo), ap, 1.0);
            detail::add_block(StencilBlocks::at(b.D, lo + 1), am, -1.0);
            detail::add_block(StencilBlocks::at(b.N, lo), am, 1.0);
            detail::add_block(StencilBlocks::at(b.S, lo + 1), ap, -1.0);
        }
        for (std::size_t j = 0; j < nj; ++j) {
            const std::size_t c = i * nj + j;
            detail::add_source(w[c], m.area_planar[c], g, StencilBlocks::at(b.D, c));
        }
        if (visc != nullptr) {
            double lo_b[16];
            double hi_b[16];
            for (std::size_t j = 0; j + 1 < nj; ++j) {
                const std::size_t lo = i * nj + j;
                const std::size_t f = i * (nj + 1) + j + 1;
                detail::viscous_face(*visc, w, lo, lo + 1, geo.nj_z[f], geo.nj_r[f], geo.area_j[f],
                                     visc->d_j[i * (nj - 1) + j], g, lo_b, hi_b);
                detail::add_block(StencilBlocks::at(b.D, lo), lo_b, 1.0);
                detail::add_block(StencilBlocks::at(b.D, lo + 1), hi_b, 1.0);
                detail::add_block(StencilBlocks::at(b.N, lo), hi_b, -1.0);
                detail::add_block(StencilBlocks::at(b.S, lo + 1), lo_b, -1.0);
            }
            const std::size_t c = i * nj + nj - 1;
            const std::size_t f = i * (nj + 1) + nj;
            detail::viscous_wall(*visc, w, i, c, geo.nj_z[f], geo.nj_r[f], geo.area_j[f], g, lo_b);
            detail::add_block(StencilBlocks::at(b.D, c), lo_b, 1.0);
        }
    });
}

// Sınır doğrusallaştırmasının girdisi (kalıntının sınır koşullarıyla aynı).
struct BoundarySpec {
    double R = 0.0;
    double P0 = 0.0;
    double T0 = 0.0;
    bool has_pb = false;  // geri basınç verildi mi
    double pb = 0.0;
};

struct SplitOptions {
    FluxSplit split = FluxSplit::kCharacteristic;
    double delta_rel = 0.05;  // |λ| yuvarlaması; yalnız sol taraf (hüküm nötr)
};

// İki yönlü birinci mertebe sistem, ZAMAN TERİMSİZ: J₁ ≈ −∂(V·dudt)/∂U.
// V/Δt LineRelaxation::factor içinde eklenir (CFL kesilince yeniden
// kurulum gerekmez).
inline void assemble_two_way(const std::vector<Prim>& w, const GridMetrics& m,
                             const FaceGeometry& geo, double g, const BoundarySpec& bc,
                             const SplitOptions& opt, const ViscousLineData* visc,
                             StencilBlocks& b) {
    b.clear();
    const std::size_t ni = m.ni;
    const std::size_t nj = m.nj;
    // i-yüzleri. Bölünme j yönünde: hücrenin iki i-yüzü aynı parçada ve seri
    // sıradadır, yani D'ye ekleme sırası değişmez.
    par::rows(nj, 60.0 * static_cast<double>(ni), [&](const par::Range& part) {
        double ap[16];
        double am[16];
        for (std::size_t i = 0; i <= ni; ++i) {
            for (std::size_t j = part.lo; j < part.hi; ++j) {
                const std::size_t f = i * nj + j;
                const double nz = geo.ni_z[f];
                const double nr = geo.ni_r[f];
                const double s = geo.area_i[f];
                if (i > 0 && i < ni) {
                    const std::size_t lo = f - nj;
                    face_split(w[lo], w[f], nz, nr, s, g, opt.split, opt.delta_rel, ap, am);
                    detail::add_block(StencilBlocks::at(b.D, lo), ap, 1.0);
                    detail::add_block(StencilBlocks::at(b.D, f), am, -1.0);
                    detail::add_block(StencilBlocks::at(b.E, lo), am, 1.0);
                    detail::add_block(StencilBlocks::at(b.W, f), ap, -1.0);
                    if (visc != nullptr && visc->d_i.size() != 0) {
                        detail::viscous_face(*visc, w, lo, f, nz, nr, s, visc->d_i[lo], g, ap, am);
                        detail::add_block(StencilBlocks::at(b.D, lo), ap, 1.0);
                        detail::add_block(StencilBlocks::at(b.D, f), am, 1.0);
                        detail::add_block(StencilBlocks::at(b.E, lo), am, -1.0);
                        detail::add_block(StencilBlocks::at(b.W, f), ap, -1.0);
                    }
                    continue;
                }
                const bool inlet = i == 0;
                const std::size_t c = inlet ? f : f - nj;
                double G[16];
                Prim ghost = w[c];
                if (inlet) {
                    inlet_ghost(w[c], g, bc.R, bc.P0, bc.T0, &ghost, G);
                    face_split(ghost, w[c], nz, nr, s, g, opt.split, opt.delta_rel, ap, am);
                } else {
                    for (std::size_t e = 0; e < kBs; ++e) {
                        G[e] = e % 5 == 0 ? 1.0 : 0.0;
                    }
                    const double un = w[c].uz * nz + w[c].ur * nr;
                    if (bc.has_pb && un < sound_speed(w[c], g)) {
                        // Hayalet (ρ, u, Pb): ρE = Pb/(γ−1) + ½|m|²/ρ
                        ghost.p = bc.pb;
                        G[12] = -0.5 * (w[c].uz * w[c].uz + w[c].ur * w[c].ur);
                        G[13] = w[c].uz;
                        G[14] = w[c].ur;
                        G[15] = 0.0;
                    }
                    face_split(w[c], ghost, nz, nr, s, g, opt.split, opt.delta_rel, ap, am);
                }
                const double* direct = inlet ? am : ap;
                const double* via = inlet ? ap : am;
                const double sign = inlet ? -1.0 : 1.0;
                double* D = StencilBlocks::at(b.D, c);
                for (std::size_t r = 0; r < 4; ++r) {
                    for (std::size_t q = 0; q < 4; ++q) {
                        double t = direct[r * 4 + q];
                        for (std::size_t k = 0; k < 4; ++k) {
                            t += via[r * 4 + k] * G[k * 4 + q];
                        }
                        D[r * 4 + q] += sign * t;
                    }
                }
            }
        }
    });
    // j-yüzleri, duvar, kaynak (eksen yüzünün alanı geometrik olarak sıfır)
    par::each(ni, nj, 60.0, [&](std::size_t i) {
        double ap[16];
        double am[16];
        for (std::size_t j = 0; j < nj; ++j) {
            const std::size_t c = i * nj + j;
            const std::size_t f = i * (nj + 1) + j + 1;
            const double nz = geo.nj_z[f];
            const double nr = geo.nj_r[f];
            const double s = geo.area_j[f];
            double* D = StencilBlocks::at(b.D, c);
            if (j + 1 < nj) {
                face_split(w[c], w[c + 1], nz, nr, s, g, opt.split, opt.delta_rel, ap, am);
                detail::add_block(D, ap, 1.0);
                detail::add_block(StencilBlocks::at(b.D, c + 1), am, -1.0);
                detail::add_block(StencilBlocks::at(b.N, c), am, 1.0);
                detail::add_block(StencilBlocks::at(b.S, c + 1), ap, -1.0);
                if (visc != nullptr) {
                    detail::viscous_face(*visc, w, c, c + 1, nz, nr, s, visc->d_j[i * (nj - 1) + j],
                                         g, ap, am);
                    detail::add_block(D, ap, 1.0);
                    detail::add_block(StencilBlocks::at(b.D, c + 1), am, 1.0);
                    detail::add_block(StencilBlocks::at(b.N, c), am, -1.0);
                    detail::add_block(StencilBlocks::at(b.S, c + 1), ap, -1.0);
                }
            } else {
                double p_star = 0.0;
                double grad[4];
                wall_pressure_gradient(w[c], nz, nr, g, &p_star, grad);
                for (std::size_t q = 0; q < 4; ++q) {
                    D[4 + q] += nz * s * grad[q];
                    D[8 + q] += nr * s * grad[q];
                }
                if (visc != nullptr) {
                    detail::viscous_wall(*visc, w, i, c, nz, nr, s, g, ap);
                    detail::add_block(D, ap, 1.0);
                }
            }
            detail::add_source(w[c], m.area_planar[c], g, D);
        }
    });
}

// Dönüşümlü satır Gauss–Seidel. Sıfır başlangıç + sabit çevrim sayısı →
// doğrusal ve sabit işleç: GMRES önkoşulu olarak kullanılabilir.
//
// PARÇALI SÜPÜRME (`parts`): satır satır Gauss–Seidel zincirdir (her satır bir
// öncekinin YENİ değerini ister), yani tek parçada bölünemez. parts > 1 iken
// satırlar sabit sayıda ardışık parçaya ayrılır: parça içinde Gauss–Seidel aynen
// sürer, parça sınırında komşunun geçiş BAŞINDAKİ değeri kullanılır. Parça sayısı
// girdidir, iş parçacığı sayısından türetilmez: sonuç ondan bağımsızdır. Önkoşul
// zayıflar (kök değişmez); renklendirme gibi bütün satırları değil yalnız
// parts − 1 sınırı geciktirir.
class LineRelaxation {
public:
    LineRelaxation(std::size_t ni, std::size_t nj)
        : ni_(ni),
          nj_(nj),
          diag_(ni * nj * kBs),
          lu_j_(ni * nj * kBs),
          cp_j_(ni * nj * kBs),
          lu_i_(ni * nj * kBs),
          cp_i_(ni * nj * kBs),
          piv_j_(ni * nj * 4),
          piv_i_(ni * nj * 4),
          edge_(2 * kMaxSweepParts * 4 * (ni > nj ? ni : nj)) {}

    static constexpr std::size_t kMaxSweepParts = 16;
    static constexpr std::size_t kMinSweepLines = 4;  // parça başına en az satır
    // İstenen parça sayısının `lines` satırda kullanılanı.
    static constexpr std::size_t sweep_parts(std::size_t lines, std::size_t wanted) noexcept {
        const std::size_t most = lines / kMinSweepLines;
        const std::size_t parts = wanted < most ? wanted : most;
        return parts < 1 ? 1 : (parts > kMaxSweepParts ? kMaxSweepParts : parts);
    }

    // vol_over_dt (ni*nj): köşegene eklenen zaman terimi. Tekilse
    // SingularBlockError (blok adımı ve satır numarasıyla).
    void factor(const StencilBlocks& b, cspan vol_over_dt, bool with_i_lines) {
        const std::size_t n = ni_ * nj_;
        par::items(n, 3.0, [&](std::size_t c) {
            const double* s = StencilBlocks::at(b.D, c);
            double* d = StencilBlocks::at(diag_, c);
            for (std::size_t e = 0; e < kBs; ++e) {
                d[e] = s[e];
            }
            for (std::size_t e = 0; e < kBs; e += 5) {
                d[e] += vol_over_dt[c];
            }
        });
        par::each(ni_, nj_, 80.0, [&](std::size_t i) {
            const std::size_t c = i * nj_;
            factor_line<4>(nj_, 1, b.S.data() + c * kBs, diag_.data() + c * kBs,
                           b.N.data() + c * kBs, lu_j_.data() + c * kBs, piv_j_.data() + c * 4,
                           cp_j_.data() + c * kBs, static_cast<std::ptrdiff_t>(i));
        });
        if (with_i_lines) {
            par::each(nj_, ni_, 80.0, [&](std::size_t j) {
                factor_line<4>(ni_, nj_, b.W.data() + j * kBs, diag_.data() + j * kBs,
                               b.E.data() + j * kBs, lu_i_.data() + j * kBs, piv_i_.data() + j * 4,
                               cp_i_.data() + j * kBs, static_cast<std::ptrdiff_t>(j));
            });
        }
        has_i_ = with_i_lines;
    }

    // Yalnız j-satırları (kâhin yolu; i-bağlaşımı yok). x: girişte b.
    void solve_j_only(const StencilBlocks& b, span x) const noexcept {
        par::each(ni_, nj_, 20.0, [&](std::size_t i) { solve_j_line(b, i, x); });
    }

    // x ← `cycles` çevrim, sıfırdan. rhs ve x farklı bellek olmalı.
    void apply(const StencilBlocks& b, cspan rhs, span x, int cycles,
               std::size_t parts = 1) noexcept {
        par::items(x.size(), 0.2, [&](std::size_t k) { x[k] = 0.0; });
        for (int s = 0; s < cycles; ++s) {
            for (const bool backward : {false, true}) {
                pass(ni_, nj_, parts, backward, 1, nj_, x,
                     [&](std::size_t i, const Neighbor& w, const Neighbor& e) noexcept {
                         sweep_j(b, rhs, i, x, w, e);
                     });
            }
            for (const bool backward : {false, true}) {
                if (has_i_) {
                    pass(nj_, ni_, parts, backward, nj_, 1, x,
                         [&](std::size_t j, const Neighbor& s_, const Neighbor& n) noexcept {
                             sweep_i(b, rhs, j, x, s_, n);
                         });
                }
            }
        }
    }

private:
    // Komşu satırın δ'sı: t. hücrenin dört bileşeni x[step·t … +3]; yoksa x = null.
    struct Neighbor {
        const double* x;
        std::size_t step;
    };

    // `lines` satır, satır başına `length` hücre. Hücre dizini = satır·across +
    // sıra·along. line(l, alt komşu, üst komşu) bir satırı çözer.
    template <class Line>
    void pass(std::size_t lines, std::size_t length, std::size_t parts, bool backward,
              std::size_t along, std::size_t across, span x, const Line& line) noexcept {
        parts = sweep_parts(lines, parts);
        const auto at = [&](std::size_t l) noexcept { return x.data() + 4 * across * l; };
        const auto edge = [&](std::size_t part, std::size_t side) noexcept {
            return edge_.data() + (2 * part + side) * 4 * length;
        };
        // Parça sınırlarının geçiş başındaki değeri (parça p'nin altı ve üstü).
        for (std::size_t p = 0; p < parts; ++p) {
            const par::Range r = par::part_range(lines, parts, p);
            for (std::size_t q = 0; q < length; ++q) {
                for (std::size_t v = 0; v < 4; ++v) {
                    if (r.lo > 0) {
                        edge(p, 0)[4 * q + v] = at(r.lo - 1)[4 * along * q + v];
                    }
                    if (r.hi < lines) {
                        edge(p, 1)[4 * q + v] = at(r.hi)[4 * along * q + v];
                    }
                }
            }
        }
        par::for_parts(lines, parts, [&](const par::Range& r) noexcept {
            for (std::size_t k = r.lo; k < r.hi; ++k) {
                const std::size_t l = backward ? r.hi - 1 - (k - r.lo) : k;
                const bool first = l == r.lo && l > 0, last = l + 1 == r.hi && l + 1 < lines;
                // Parça içi komşu x'ten, parça dışı komşu kopyadan okunur.
                line(l, Neighbor{first ? edge(r.part, 0) : (l > 0 ? at(l - 1) : nullptr),
                                 first ? 4 : 4 * along},
                     Neighbor{last ? edge(r.part, 1) : (l + 1 < lines ? at(l + 1) : nullptr),
                              last ? 4 : 4 * along});
            }
        });
    }

    void solve_j_line(const StencilBlocks& b, std::size_t i, span x) const noexcept {
        const std::size_t c = i * nj_;
        solve_line<4>(nj_, 1, b.S.data() + c * kBs, lu_j_.data() + c * kBs, piv_j_.data() + c * 4,
                      cp_j_.data() + c * kBs, x.data() + c * 4);
    }

    void sweep_j(const StencilBlocks& b, cspan rhs, std::size_t i, span x, const Neighbor& w,
                 const Neighbor& e) const noexcept {
        for (std::size_t j = 0; j < nj_; ++j) {
            const std::size_t c = i * nj_ + j;
            double* xc = x.subspan(c * 4, 4).data();
            for (std::size_t q = 0; q < 4; ++q) {
                xc[q] = rhs[c * 4 + q];
            }
            if (w.x != nullptr) {
                block_vec_sub<4>(StencilBlocks::at(b.W, c), w.x + w.step * j, xc);
            }
            if (e.x != nullptr) {
                block_vec_sub<4>(StencilBlocks::at(b.E, c), e.x + e.step * j, xc);
            }
        }
        solve_j_line(b, i, x);
    }

    void sweep_i(const StencilBlocks& b, cspan rhs, std::size_t j, span x, const Neighbor& s,
                 const Neighbor& n) const noexcept {
        for (std::size_t i = 0; i < ni_; ++i) {
            const std::size_t c = i * nj_ + j;
            double* xc = x.subspan(c * 4, 4).data();
            for (std::size_t q = 0; q < 4; ++q) {
                xc[q] = rhs[c * 4 + q];
            }
            if (s.x != nullptr) {
                block_vec_sub<4>(StencilBlocks::at(b.S, c), s.x + s.step * i, xc);
            }
            if (n.x != nullptr) {
                block_vec_sub<4>(StencilBlocks::at(b.N, c), n.x + n.step * i, xc);
            }
        }
        solve_line<4>(ni_, nj_, b.W.data() + j * kBs, lu_i_.data() + j * kBs, piv_i_.data() + j * 4,
                      cp_i_.data() + j * kBs, x.data() + j * 4);
    }

    std::size_t ni_;
    std::size_t nj_;
    std::vector<double> diag_, lu_j_, cp_j_, lu_i_, cp_i_;
    std::vector<std::int32_t> piv_j_, piv_i_;
    std::vector<double> edge_;  // parça sınırlarının geçiş başındaki δ'sı
    bool has_i_ = false;
};

}  // namespace hrma::native::implicit
