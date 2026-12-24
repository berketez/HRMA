// mb_grid.hpp — eksenel simetrik FVM metrikleri, lüle + jet + ortam ızgarası
// ve ızgara KALİTE KAPILARI (COKBLOK).
//
// METRİK KURALLARI hrma/cfd/grid_axisym.py (AxisymGrid) ile aynıdır:
//   * düzlemsel alan: ayakkabı bağı, düz kenarda TAM;
//   * hacim V = 2π ∫∫ r dA (Pappus), çokgen birinci momentinden TAM;
//   * yüzey vektörü S = 2π r_orta (Δr, −Δz) [+i],  2π r_orta (−Δr, Δz) [+j]
//     (kesik koni yanal alanı; 2π İÇERİR);
//   * kapanış: Σ S_z = 0,  Σ S_r = 2π A_düzlem (serbest akımın korunması).
// İşlem SIRASI da Python'unkidir: MetricOrigin::kAbsolute ile ref
// yapılandırmasında bütün alanlar bit-aynıdır (tests/cfd_native/test_mb_grid).
//
// İKİ KÖKEN KİPİ. Ayakkabı bağı ötelemeden bağımsızdır, ama kayan noktada
// z ≫ Δz iken z_a r_b − z_b r_a farkı anlamlı basamak yitirir. ÖLÇÜLDÜ
// (22 Ara 2026, Python AxisymGrid): kapanış kusuru lülede 240×48'de 1,9e-14,
// 512×256'da 5,4e-14; 20 çaplık jet bloğunda 640×96'da 1,1e-13. Uzun jet
// blokları bu yüzden kCellLocal ile (köşe v00'a göre yerel koordinat; tam
// aritmetikte özdeş) kurulur ve kapanış ≤ 1e-14 kapısını sağlar. kAbsolute
// yalnız Python ile birebir karşılaştırma ve ürün lülesiyle bit-uyum içindir;
// onda kapıya ayakkabı bağının yuvarlama sınırı eklenir (closure_allowance).
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <cstdio>
#include <limits>
#include <string>
#include <vector>

#include "fpe.hpp"
#include "mb_topology.hpp"
#include "span_checked.hpp"

// Dosya kapsamlı FENV (fpe.hpp kuralı): ilk işlev tanımından önce.
HRMA_FENV_ACCESS_FILE

namespace hrma::native::mb {

inline constexpr double kPi = 3.141592653589793238462643383279502884;
inline constexpr double kTwoPi = 2.0 * kPi;

enum class MetricOrigin : int { kAbsolute = 0, kCellLocal = 1 };

struct NodeGrid {
    std::size_t ni = 0;  // hücre sayıları; düğüm (ni+1) × (nj+1)
    std::size_t nj = 0;
    std::vector<double> z;
    std::vector<double> r;

    std::size_t node(std::size_t i, std::size_t j) const noexcept {
        return i * (nj + 1) + j;
    }
};

// Bir yüzün DIŞA bakan birim normali ve alanı (2π dahil). Sıfır alanlı yüz
// (eksen): normal (0, 1), Python _unit_normals ile aynı.
struct SideGeometry {
    std::vector<double> nz;
    std::vector<double> nr;
    std::vector<double> area;
};

struct BlockMetrics {
    std::size_t ni = 0;
    std::size_t nj = 0;
    MetricOrigin origin = MetricOrigin::kCellLocal;
    std::vector<double> Z, R;                  // (ni+1, nj+1)
    std::vector<double> area_planar, volume;   // (ni, nj)
    std::vector<double> z_centers, r_centers;  // (ni, nj)
    std::vector<double> face_i;                // (ni+1, nj, 2), +i yönlü
    std::vector<double> face_j;                // (ni, nj+1, 2), +j yönlü
    std::array<SideGeometry, kNumSides> sides;

    std::size_t node(std::size_t i, std::size_t j) const noexcept {
        return i * (nj + 1) + j;
    }
};

// Kapı eşikleri. closure: kart ölçütü (1e-14). growth: komşu hücre
// kalınlıkları oranı; HRMA'nın var olan tavanıyla aynı değer
// (grid_axisym.WALL_RESOLVED_GROWTH_RATIO_MAX = 1,2). Anlamı türetilebilir:
// MUSCL eğimi DİZİN uzayında alınır (½(w_{i+1} − w_i)); q oranıyla gerilen
// ağda merkezden yüze gerçek uzaklık h/2, dizin eğiminin varsaydığı uzaklık
// h(1+q)/4 olduğundan yarım hücrelik düzeltmenin bağıl hatası (q − 1)/2'dir:
// q = 1,2 → %10. skew: hücre köşe açısının 90°'den en büyük sapması; 70°
// MÜHENDİSLİK EŞİĞİDİR, birincil kaynağı doğrulanmadı (CFL3D el kitabı NASA/
// TM-1998-208444 s. 225 yalnız nitel uyarır: "badly-skewed cells ... can all
// cause problems"). Üç eşik de çağıran tarafından değiştirilebilir ve
// ölçülen değer her zaman raporda döner.
struct QualityLimits {
    double closure = 1.0e-14;
    double skew_deg = 70.0;
    double growth = 1.2;
};

struct BlockQuality {
    double min_area = 0.0;
    double min_volume = 0.0;
    double total_volume = 0.0;
    double max_closure_z = 0.0;  // |Σ S_z| / Σ|S|
    double max_closure_r = 0.0;  // |Σ S_r − 2πA| / Σ|S|
    double max_skew_deg = 0.0;
    double max_growth_i = 1.0;   // i yönünde komşu kalınlık oranı (≥ 1)
    double max_growth_j = 1.0;
    double max_aspect = 1.0;
};

namespace detail {

inline std::string where(const std::string& name, std::size_t i, std::size_t j) {
    return name + " bloğu, hücre (" + std::to_string(i) + ", " +
           std::to_string(j) + ")";
}

inline std::string num(double v) {
    char buf[32];
    std::snprintf(buf, sizeof(buf), "%.6g", v);
    return std::string(buf);
}

// Yüz vektörü S = 2π r_orta s; Python: _TWO_PI * r_mid * s_pl (bu sırayla).
inline void face_vector(double za, double ra, double zb, double rb, bool plus_i,
                        double& sz, double& sr) noexcept {
    const double dz = zb - za;
    const double dr = rb - ra;
    const double w = kTwoPi * (0.5 * (ra + rb));
    if (plus_i) {
        sz = w * dr;
        sr = w * (-dz);
    } else {
        sz = w * (-dr);
        sr = w * dz;
    }
}

// Köşe açısının 90°'den sapması [derece]: asin|cos θ|.
inline double corner_deviation_deg(double az, double ar, double bz,
                                   double br) noexcept {
    const double la = std::sqrt(az * az + ar * ar);
    const double lb = std::sqrt(bz * bz + br * br);
    const double c = std::min(1.0, std::abs(az * bz + ar * br) / (la * lb));
    return std::asin(c) * (180.0 / kPi);
}

inline double ratio_ge1(double a, double b) noexcept {
    return a > b ? a / b : b / a;
}

}  // namespace detail

// Düğümlerden metrik. Bozuk düğüm / alan / hacim adlı ret (izgara/...).
inline BlockMetrics compute_metrics(const NodeGrid& nodes, MetricOrigin origin,
                                    const std::string& name) {
    HRMA_FPE_SCOPE(guard, "mb_grid.compute_metrics");
    const std::size_t ni = nodes.ni;
    const std::size_t nj = nodes.nj;
    if (ni == 0 || nj == 0 || nodes.z.size() != (ni + 1) * (nj + 1) ||
        nodes.r.size() != nodes.z.size()) {
        throw MultiBlockError("izgara/boyut",
                              name + ": düğüm dizileri (ni+1)×(nj+1) olmalı");
    }
    for (std::size_t k = 0; k < nodes.z.size(); ++k) {
        if (!std::isfinite(nodes.z[k]) || !std::isfinite(nodes.r[k])) {
            throw MultiBlockError("izgara/sonlu_degil",
                                  name + ": düğüm " + std::to_string(k) +
                                      " NaN ya da sonsuz");
        }
        if (nodes.r[k] < 0.0) {
            throw MultiBlockError("izgara/negatif_yaricap",
                                  name + ": düğüm " + std::to_string(k) +
                                      " r < 0");
        }
    }

    BlockMetrics g;
    g.ni = ni;
    g.nj = nj;
    g.origin = origin;
    g.Z = nodes.z;
    g.R = nodes.r;
    const std::size_t nc = ni * nj;
    g.area_planar.resize(nc);
    g.volume.resize(nc);
    g.z_centers.resize(nc);
    g.r_centers.resize(nc);
    g.face_i.resize((ni + 1) * nj * 2);
    g.face_j.resize(ni * (nj + 1) * 2);
    const span_checked<const double> Z(g.Z.data(), g.Z.size());
    const span_checked<const double> R(g.R.data(), g.R.size());

    for (std::size_t i = 0; i < ni; ++i) {
        for (std::size_t j = 0; j < nj; ++j) {
            // CCW köşeler: v00, v10, v11, v01 (Python _loop sırası).
            const std::size_t n00 = g.node(i, j);
            const std::size_t n10 = g.node(i + 1, j);
            const std::size_t n11 = g.node(i + 1, j + 1);
            const std::size_t n01 = g.node(i, j + 1);
            const double z0 = origin == MetricOrigin::kCellLocal ? Z[n00] : 0.0;
            const double r0 = origin == MetricOrigin::kCellLocal ? R[n00] : 0.0;
            const std::array<double, 5> z{Z[n00] - z0, Z[n10] - z0, Z[n11] - z0,
                                          Z[n01] - z0, Z[n00] - z0};
            const std::array<double, 5> r{R[n00] - r0, R[n10] - r0, R[n11] - r0,
                                          R[n01] - r0, R[n00] - r0};
            double cross = 0.0;
            double r_mom = 0.0;
            double z_mom = 0.0;
            for (std::size_t e = 0; e < 4; ++e) {
                const double c = z[e] * r[e + 1] - z[e + 1] * r[e];
                const double rm = (r[e] + r[e + 1]) * c;
                const double zm = (z[e] + z[e + 1]) * c;
                // İlk terim doğrudan atanır: 0.0 + x == x, sıra Python'la aynı.
                cross = e == 0 ? c : cross + c;
                r_mom = e == 0 ? rm : r_mom + rm;
                z_mom = e == 0 ? zm : z_mom + zm;
            }
            const double area = 0.5 * cross;
            if (!(area > 0.0)) {
                throw MultiBlockError(
                    "izgara/negatif_alan",
                    detail::where(name, i, j) + ": düzlemsel alan " +
                        detail::num(area) +
                        " m² (ızgara katlanmış ya da sıralama ters)");
            }
            const std::size_t c = i * nj + j;
            r_mom = r_mom / 6.0;
            z_mom = z_mom / 6.0;
            g.area_planar[c] = area;
            if (origin == MetricOrigin::kCellLocal) {
                g.volume[c] = kTwoPi * (area * r0 + r_mom);
                g.z_centers[c] = z0 + z_mom / area;
                g.r_centers[c] = r0 + r_mom / area;
            } else {
                g.volume[c] = kTwoPi * r_mom;
                g.z_centers[c] = z_mom / area;
                g.r_centers[c] = r_mom / area;
            }
            if (!(g.volume[c] > 0.0)) {
                throw MultiBlockError("izgara/negatif_hacim",
                                      detail::where(name, i, j) + ": hacim " +
                                          detail::num(g.volume[c]) + " m³");
            }
        }
    }

    for (std::size_t i = 0; i <= ni; ++i) {
        for (std::size_t j = 0; j < nj; ++j) {
            const std::size_t a = g.node(i, j);
            const std::size_t b = g.node(i, j + 1);
            const std::size_t f = 2 * (i * nj + j);
            detail::face_vector(Z[a], R[a], Z[b], R[b], true, g.face_i[f],
                                g.face_i[f + 1]);
        }
    }
    for (std::size_t i = 0; i < ni; ++i) {
        for (std::size_t j = 0; j <= nj; ++j) {
            const std::size_t a = g.node(i, j);
            const std::size_t b = g.node(i + 1, j);
            const std::size_t f = 2 * (i * (nj + 1) + j);
            detail::face_vector(Z[a], R[a], Z[b], R[b], false, g.face_j[f],
                                g.face_j[f + 1]);
        }
    }

    // Blok sınır yüzlerinin dışa bakan birim normalleri.
    const BlockExtent ext{ni, nj};
    for (std::size_t s = 0; s < kNumSides; ++s) {
        const Side side = static_cast<Side>(s);
        const std::size_t n = ext.tangent_count(side);
        SideGeometry& sg = g.sides[s];
        sg.nz.resize(n);
        sg.nr.resize(n);
        sg.area.resize(n);
        const bool max_side = side == Side::kIMax || side == Side::kJMax;
        for (std::size_t t = 0; t < n; ++t) {
            std::size_t f = 0;
            const std::vector<double>* v = nullptr;
            if (is_i_side(side)) {
                f = 2 * ((max_side ? ni : 0) * nj + t);
                v = &g.face_i;
            } else {
                f = 2 * (t * (nj + 1) + (max_side ? nj : 0));
                v = &g.face_j;
            }
            const double sz = (*v)[f];
            const double sr = (*v)[f + 1];
            const double area = std::sqrt(sz * sz + sr * sr);
            sg.area[t] = area;
            if (area > 0.0) {
                const double nz = sz / area;
                const double nr = sr / area;
                sg.nz[t] = max_side ? nz : -nz;
                sg.nr[t] = max_side ? nr : -nr;
            } else {
                sg.nz[t] = 0.0;
                sg.nr[t] = max_side ? 1.0 : -1.0;
            }
        }
    }
    guard.finish();
    return g;
}

// Hücre kalınlığı: düzlemsel alan / karşılıklı iki yüzün ortalama düzlemsel
// boyu. H-ızgarada i yönü kalınlığı tam Δz'dir (duvar eğiminden bağımsız).
inline double cell_thickness(const BlockMetrics& g, std::size_t i, std::size_t j,
                             bool i_direction) {
    const auto len = [&g](std::size_t a, std::size_t b) {
        const double dz = g.Z.at(b) - g.Z.at(a);
        const double dr = g.R.at(b) - g.R.at(a);
        return std::sqrt(dz * dz + dr * dr);
    };
    const std::size_t n00 = g.node(i, j);
    const std::size_t n10 = g.node(i + 1, j);
    const std::size_t n11 = g.node(i + 1, j + 1);
    const std::size_t n01 = g.node(i, j + 1);
    const double mean = i_direction ? 0.5 * (len(n00, n01) + len(n10, n11))
                                    : 0.5 * (len(n00, n10) + len(n01, n11));
    return g.area_planar.at(i * g.nj + j) / mean;
}

// Kapanış kapısına kAbsolute kipinde eklenen yuvarlama payı: ayakkabı bağının
// dört çarpım farkındaki kayıp ≤ ε Σ(|z_a r_b| + |z_b r_a|)/… → 2π ε Σ|terim|
// / Σ|S|. kCellLocal'de 0 (kapı tam 1e-14).
inline double closure_allowance(const BlockMetrics& g, std::size_t i,
                                std::size_t j, double sum_area) {
    if (g.origin == MetricOrigin::kCellLocal) {
        return 0.0;
    }
    const std::array<std::size_t, 5> v{g.node(i, j), g.node(i + 1, j),
                                       g.node(i + 1, j + 1), g.node(i, j + 1),
                                       g.node(i, j)};
    double s = 0.0;
    for (std::size_t e = 0; e < 4; ++e) {
        s += std::abs(g.Z.at(v[e]) * g.R.at(v[e + 1])) +
             std::abs(g.Z.at(v[e + 1]) * g.R.at(v[e]));
    }
    return kTwoPi * std::numeric_limits<double>::epsilon() * s / sum_area;
}

// Blok içi kalite ölçümü ve kapıları. Eşik aşımı adlı ret (kalite/...).
inline BlockQuality check_block_quality(const BlockMetrics& g,
                                        const QualityLimits& lim,
                                        const std::string& name) {
    HRMA_FPE_SCOPE(guard, "mb_grid.check_block_quality");
    if (!(lim.closure > 0.0) || !(lim.skew_deg > 0.0) || !(lim.skew_deg <= 90.0) ||
        !(lim.growth >= 1.0)) {
        throw MultiBlockError("kalite/esik",
                              "closure > 0, 0 < skew_deg ≤ 90, growth ≥ 1 olmalı");
    }
    BlockQuality q;
    q.min_area = std::numeric_limits<double>::max();
    q.min_volume = std::numeric_limits<double>::max();
    const std::size_t ni = g.ni;
    const std::size_t nj = g.nj;
    const auto fi = [&g](std::size_t i, std::size_t j, std::size_t c) {
        return g.face_i.at(2 * (i * g.nj + j) + c);
    };
    const auto fj = [&g](std::size_t i, std::size_t j, std::size_t c) {
        return g.face_j.at(2 * (i * (g.nj + 1) + j) + c);
    };
    const auto mag = [](double a, double b) { return std::sqrt(a * a + b * b); };
    for (std::size_t i = 0; i < ni; ++i) {
        for (std::size_t j = 0; j < nj; ++j) {
            const std::size_t c = i * nj + j;
            q.min_area = std::min(q.min_area, g.area_planar[c]);
            q.min_volume = std::min(q.min_volume, g.volume[c]);
            q.total_volume += g.volume[c];
            const double sum_area =
                mag(fi(i, j, 0), fi(i, j, 1)) + mag(fi(i + 1, j, 0), fi(i + 1, j, 1)) +
                mag(fj(i, j, 0), fj(i, j, 1)) + mag(fj(i, j + 1, 0), fj(i, j + 1, 1));
            const double dz = (fi(i + 1, j, 0) - fi(i, j, 0)) +
                              (fj(i, j + 1, 0) - fj(i, j, 0));
            const double dr = (fi(i + 1, j, 1) - fi(i, j, 1)) +
                              (fj(i, j + 1, 1) - fj(i, j, 1)) -
                              kTwoPi * g.area_planar[c];
            const double cz = std::abs(dz) / sum_area;
            const double cr = std::abs(dr) / sum_area;
            q.max_closure_z = std::max(q.max_closure_z, cz);
            q.max_closure_r = std::max(q.max_closure_r, cr);
            const double tol = lim.closure + closure_allowance(g, i, j, sum_area);
            if (cz > tol || cr > tol) {
                throw MultiBlockError(
                    "kalite/kapanis",
                    detail::where(name, i, j) + ": kapanış kusuru " +
                        detail::num(std::max(cz, cr)) + " > " + detail::num(tol));
            }
            // Köşe açıları.
            const std::array<std::size_t, 4> v{g.node(i, j), g.node(i + 1, j),
                                               g.node(i + 1, j + 1),
                                               g.node(i, j + 1)};
            double skew = 0.0;
            for (std::size_t k = 0; k < 4; ++k) {
                const std::size_t p = v[(k + 3) % 4];
                const std::size_t o = v[k];
                const std::size_t n = v[(k + 1) % 4];
                const double az = g.Z[p] - g.Z[o];
                const double ar = g.R[p] - g.R[o];
                const double bz = g.Z[n] - g.Z[o];
                const double br = g.R[n] - g.R[o];
                if ((az == 0.0 && ar == 0.0) || (bz == 0.0 && br == 0.0)) {
                    throw MultiBlockError("kalite/cakisik_dugum",
                                          detail::where(name, i, j) +
                                              ": sıfır boylu kenar");
                }
                skew = std::max(skew, detail::corner_deviation_deg(az, ar, bz, br));
            }
            q.max_skew_deg = std::max(q.max_skew_deg, skew);
            if (skew > lim.skew_deg) {
                throw MultiBlockError("kalite/carpiklik",
                                      detail::where(name, i, j) + ": köşe açısı " +
                                          "90°'den " + detail::num(skew) +
                                          "° sapıyor > " + detail::num(lim.skew_deg) +
                                          "°");
            }
            const double hi = cell_thickness(g, i, j, true);
            const double hj = cell_thickness(g, i, j, false);
            q.max_aspect = std::max(q.max_aspect, detail::ratio_ge1(hi, hj));
            for (int dir = 0; dir < 2; ++dir) {
                const bool idir = dir == 0;
                if (idir ? i + 1 >= ni : j + 1 >= nj) {
                    continue;
                }
                const double hn = idir ? cell_thickness(g, i + 1, j, true)
                                       : cell_thickness(g, i, j + 1, false);
                const double gr = detail::ratio_ge1(idir ? hi : hj, hn);
                double& worst = idir ? q.max_growth_i : q.max_growth_j;
                worst = std::max(worst, gr);
                if (gr > lim.growth) {
                    throw MultiBlockError(
                        "kalite/buyume",
                        detail::where(name, i, j) + ": " + (idir ? "i" : "j") +
                            " yönünde komşu kalınlık oranı " + detail::num(gr) +
                            " > " + detail::num(lim.growth) +
                            " (hücre sayısını artırın ya da ilk hücreyi büyütün)");
                }
            }
        }
    }
    guard.finish();
    return q;
}

// Arayüz denetimi: düğümler BİT-AYNI (yüz vektörleri iki yandan özdeş olsun;
// korunumun geometrik yarısı) ve arayüz boyunca büyüme oranı kapıda.
// Yalnız MAX yüzündeki yama üstünden, her arayüz bir kez. En büyük oran döner.
inline double check_interfaces(const Topology& topo,
                               const std::vector<BlockMetrics>& grids,
                               const QualityLimits& lim) {
    HRMA_FPE_SCOPE(guard, "mb_grid.check_interfaces");
    double worst = 1.0;
    for (const Patch& p : topo.patches()) {
        if (p.kind == PatchKind::kAxis) {
            const BlockMetrics& g = grids.at(p.block);
            for (std::size_t t = p.begin; t <= p.end; ++t) {
                if (g.R.at(g.node(t, 0)) != 0.0) {
                    throw MultiBlockError("topoloji/eksen",
                                          topo.label(p.block, p.side) + " düğümü " +
                                              std::to_string(t) + " r = 0 değil");
                }
            }
        }
        if (p.kind != PatchKind::kInterface ||
            (p.side != Side::kIMax && p.side != Side::kJMax)) {
            continue;
        }
        const BlockMetrics& a = grids.at(p.block);
        const BlockMetrics& b = grids.at(p.donor_block);
        const bool idir = p.side == Side::kIMax;
        for (std::size_t k = 0; k <= p.count(); ++k) {
            const std::size_t na =
                idir ? a.node(a.ni, p.begin + k) : a.node(p.begin + k, a.nj);
            const std::size_t nb = idir ? b.node(0, p.donor_begin + k)
                                        : b.node(p.donor_begin + k, 0);
            if (a.Z.at(na) != b.Z.at(nb) || a.R.at(na) != b.R.at(nb)) {
                throw MultiBlockError(
                    "izgara/arayuz_dugum",
                    topo.label(p.block, p.side) + " ⟷ " + topo.name(p.donor_block) +
                        ": " + std::to_string(k) + ". düğüm çakışmıyor (Δz " +
                        detail::num(a.Z.at(na) - b.Z.at(nb)) + ", Δr " +
                        detail::num(a.R.at(na) - b.R.at(nb)) + " m)");
            }
        }
        for (std::size_t k = 0; k < p.count(); ++k) {
            const double ha = idir ? cell_thickness(a, a.ni - 1, p.begin + k, true)
                                   : cell_thickness(a, p.begin + k, a.nj - 1, false);
            const double hb = idir ? cell_thickness(b, 0, p.donor_begin + k, true)
                                   : cell_thickness(b, p.donor_begin + k, 0, false);
            const double gr = detail::ratio_ge1(ha, hb);
            worst = std::max(worst, gr);
            if (gr > lim.growth) {
                throw MultiBlockError(
                    "kalite/buyume",
                    topo.label(p.block, p.side) + " ⟷ " + topo.name(p.donor_block) +
                        " arayüzü, " + std::to_string(k) +
                        ". hücre: kalınlık oranı " + detail::num(gr) + " > " +
                        detail::num(lim.growth));
            }
        }
    }
    guard.finish();
    return worst;
}

// ---------------------------------------------------------------------------
// Düğüm üreticileri
// ---------------------------------------------------------------------------

// numpy.linspace(a, b, n + 1): y = k·step + a, son düğüm tam b.
inline std::vector<double> linspace(double a, double b, std::size_t n) {
    std::vector<double> y(n + 1);
    const double step = (b - a) / static_cast<double>(n);
    for (std::size_t k = 0; k <= n; ++k) {
        y[k] = static_cast<double>(k) * step + a;
    }
    y[n] = b;
    return y;
}

// Boğaz düğümü zorunlu eksenel istasyonlar: grid_axisym.py
// axial_stations_with_throat (aynı kural, aynı işlem sırası).
inline constexpr double kThroatStationRelTol = 1.0e-12;

inline std::vector<double> axial_stations_with_throat(double z0, double z1,
                                                      double z_t, std::size_t ni) {
    std::vector<double> flat = linspace(z0, z1, ni);
    if (!(z0 < z_t && z_t < z1)) {
        return flat;
    }
    double nearest = std::numeric_limits<double>::max();
    for (const double z : flat) {
        nearest = std::min(nearest, std::abs(z - z_t));
    }
    if (nearest <= kThroatStationRelTol * (z1 - z0)) {
        return flat;
    }
    // Python round(): yarımlar çifte (nearbyint, varsayılan yuvarlama kipi).
    const double raw =
        std::nearbyint(static_cast<double>(ni) * (z_t - z0) / (z1 - z0));
    std::size_t n_left = raw < 1.0 ? 1 : static_cast<std::size_t>(raw);
    n_left = std::min(n_left, ni - 1);
    std::vector<double> out = linspace(z0, z_t, n_left);
    const std::vector<double> right = linspace(z_t, z1, ni - n_left);
    out.insert(out.end(), right.begin() + 1, right.end());
    return out;
}

// build_nozzle_grid(contour_mm, ni, nj) düğümleri (düzgün radyal dağılım,
// yaka yok). Kontur mm, düğümler m. Gerdirilmiş/yakalı lüle için düğümler
// Python AxisymGrid'den alınır (add_block / nozzle_plume Z, R kabul eder).
inline NodeGrid nozzle_nodes(const std::vector<double>& z_mm,
                             const std::vector<double>& r_mm, std::size_t ni,
                             std::size_t nj) {
    HRMA_FPE_SCOPE(guard, "mb_grid.nozzle_nodes");
    const std::size_t n = z_mm.size();
    if (n < 2 || r_mm.size() != n) {
        throw MultiBlockError("izgara/kontur",
                              "kontur en az 2 noktalı (z_mm, r_mm) olmalı");
    }
    if (ni < 4 || nj < 2) {
        throw MultiBlockError("izgara/boyut", "lüle bloğu ni ≥ 4 ve nj ≥ 2 ister");
    }
    for (std::size_t k = 0; k < n; ++k) {
        if (!std::isfinite(z_mm[k]) || !std::isfinite(r_mm[k])) {
            throw MultiBlockError("izgara/sonlu_degil", "kontur noktası " +
                                                            std::to_string(k) +
                                                            " NaN ya da sonsuz");
        }
        if (!(r_mm[k] > 0.0)) {
            throw MultiBlockError("izgara/negatif_yaricap",
                                  "kontur yarıçapı pozitif olmalı (nokta " +
                                      std::to_string(k) + ")");
        }
        if (k > 0 && z_mm[k] < z_mm[k - 1]) {
            throw MultiBlockError("izgara/kontur", "kontur z artan olmalı (nokta " +
                                                       std::to_string(k) + ")");
        }
    }
    if (!(z_mm.back() > z_mm.front())) {
        throw MultiBlockError("izgara/kontur", "kontur boyu sıfır");
    }
    const std::size_t i_t = static_cast<std::size_t>(
        std::min_element(r_mm.begin(), r_mm.end()) - r_mm.begin());
    const std::vector<double> z_nodes =
        axial_stations_with_throat(z_mm.front(), z_mm.back(), z_mm[i_t], ni);
    NodeGrid g;
    g.ni = ni;
    g.nj = nj;
    g.z.resize((ni + 1) * (nj + 1));
    g.r.resize(g.z.size());
    const std::vector<double> eta = linspace(0.0, 1.0, nj);
    for (std::size_t i = 0; i <= ni; ++i) {
        // numpy.interp: xp[k] ≤ x olan en büyük k; eğim·(x − xp[k]) + fp[k].
        const double x = z_nodes[i];
        const auto it = std::upper_bound(z_mm.begin(), z_mm.end(), x);
        const std::size_t k = static_cast<std::size_t>(it - z_mm.begin()) - 1;
        double rw = r_mm[k];
        if (k + 1 < n && z_mm[k] != x) {
            const double slope = (r_mm[k + 1] - r_mm[k]) / (z_mm[k + 1] - z_mm[k]);
            rw = slope * (x - z_mm[k]) + r_mm[k];
        }
        const double z_m = x * 1e-3;
        const double r_m = rw * 1e-3;
        for (std::size_t j = 0; j <= nj; ++j) {
            g.z[g.node(i, j)] = z_m;
            g.r[g.node(i, j)] = r_m * eta[j];
        }
    }
    guard.finish();
    return g;
}

// İlk hücresi d0, toplamı L olan n aralıklı geometrik dağılımın normalize
// düğümleri [0, 1]. Oran e^t: expm1(t)/expm1(n t) = d0/L; sol taraf t'de kesin
// azalan (t → 0 limiti 1/n), kök tekildir ve ikiye bölmeyle bulunur. d0/L >
// 1/n ise hücreler uzaklaştıkça KÜÇÜLÜR (t < 0). Büyüme kapısını kalite
// denetimi uygular; burada sessiz kırpma yok.
inline std::vector<double> geometric_fractions(double first_over_length,
                                               std::size_t n) {
    HRMA_FPE_SCOPE(guard, "mb_grid.geometric_fractions");
    if (n == 0 || !std::isfinite(first_over_length) || !(first_over_length > 0.0) ||
        (n > 1 && !(first_over_length < 1.0))) {
        throw MultiBlockError("izgara/dagilim",
                              "ilk hücre/boy oranı (0, 1) içinde ve n ≥ 1 olmalı; "
                              "gelen " + detail::num(first_over_length));
    }
    const double dn = static_cast<double>(n);
    std::vector<double> out(n + 1);
    const double target = first_over_length;
    const double uniform = 1.0 / dn;
    // Düzgünden ayrım yuvarlama düzeyindeyse düzgün dağılım (t = 0 dalı).
    if (n == 1 || std::abs(target - uniform) <= 1.0e-13 * uniform) {
        return linspace(0.0, 1.0, n);
    }
    const auto first_cell = [dn](double t) {
        // n·t > 700: payda taşar, oran pratikte 0.
        return dn * t > 700.0 ? 0.0 : std::expm1(t) / std::expm1(dn * t);
    };
    const double sign = target < uniform ? 1.0 : -1.0;
    double lo = sign * 1.0e-14;
    double hi = sign * 1.0e-3;
    for (int k = 0; k < 60; ++k) {
        const double f = first_cell(hi);
        if (sign > 0.0 ? f < target : f > target) {
            break;
        }
        lo = hi;
        hi *= 2.0;
        if (std::abs(hi) > 600.0) {
            throw MultiBlockError("izgara/dagilim",
                                  "geometrik oran için üst sınır bulunamadı");
        }
    }
    for (int k = 0; k < 200; ++k) {
        const double mid = 0.5 * (lo + hi);
        if (mid == lo || mid == hi) {
            break;
        }
        const bool before = sign > 0.0 ? first_cell(mid) > target
                                       : first_cell(mid) < target;
        (before ? lo : hi) = mid;
    }
    const double t = 0.5 * (lo + hi);
    const double denom = std::expm1(dn * t);
    for (std::size_t k = 0; k <= n; ++k) {
        out[k] = std::expm1(static_cast<double>(k) * t) / denom;
    }
    out[n] = 1.0;
    guard.finish();
    return out;
}

// Lüle + jet + ortam. Uzunluklar m.
struct PlumeGridParams {
    double jet_length = 0.0;       // çıkış düzleminden aşağı akışa
    double far_radius = 0.0;       // ortam bloğunun dış yarıçapı
    double lip_thickness = 0.0;    // ≥ 0; 0 = keskin dudak (nj_lip = 0)
    double upstream_length = 0.0;  // ≥ 0; ortam bloğunun çıkışın gerisine boyu
    std::size_t ni_jet = 0;
    std::size_t nj_lip = 0;
    std::size_t nj_ambient = 0;
    std::size_t ni_upstream = 0;
};

struct PlumeNodes {
    NodeGrid jet;
    NodeGrid ambient;
    double exit_z = 0.0;
    double exit_radius = 0.0;
    double lip_outer_radius = 0.0;
};

// Yerleşim (r yukarı, z sağa):
//
//        z_e−L_g      z_e                                  z_e+L
//   R_u  ┌─────────────┬────────────────────────────────────┐
//        │             2: ortam                             │
//   r_e+t├─ dış duvar ─┼────────────────────────────────────┤
//        │ (lüle eti)  │ dudak duvarı →   1: jet            │
//   r_e  ├─────────────┤                                    │
//        │  0: lüle    │                                    │
//   0    └─────────────┴──────────── eksen ─────────────────┘
//
// Jet bloğunun ilk nj satırı lülenin çıkış kolonuyla bire-bir devam eder;
// üstündeki nj_lip satırı dudağın (taban) arkasıdır. Eksenel ilk hücre lülenin
// son Δz'si, ortamın ilk radyal hücresi jet bloğunun son Δr'sidir (arayüzde
// büyüme oranı 1); ikisi de geometrik büyür. Lülenin DIŞ yüzeyi r = r_e + t
// silindiri alınır: gerçek dış kontur değil, BEYANLI basitleştirme.
inline PlumeNodes plume_nodes(const NodeGrid& nozzle, const PlumeGridParams& p) {
    HRMA_FPE_SCOPE(guard, "mb_grid.plume_nodes");
    const auto positive = [](double v) { return std::isfinite(v) && v > 0.0; };
    if (nozzle.ni < 1 || nozzle.nj < 1 ||
        nozzle.z.size() != (nozzle.ni + 1) * (nozzle.nj + 1) ||
        nozzle.r.size() != nozzle.z.size()) {
        throw MultiBlockError("izgara/boyut", "lüle düğümleri bozuk boyutlu");
    }
    if (!positive(p.jet_length) || !positive(p.far_radius)) {
        throw MultiBlockError("plume/parametre",
                              "jet_length ve far_radius pozitif ve sonlu olmalı");
    }
    if (!std::isfinite(p.lip_thickness) || p.lip_thickness < 0.0 ||
        !std::isfinite(p.upstream_length) || p.upstream_length < 0.0) {
        throw MultiBlockError(
            "plume/parametre",
            "lip_thickness ve upstream_length sıfır ya da pozitif olmalı");
    }
    if ((p.lip_thickness > 0.0) != (p.nj_lip > 0) ||
        (p.upstream_length > 0.0) != (p.ni_upstream > 0)) {
        throw MultiBlockError("plume/parametre",
                              "dudak kalınlığı ⟷ nj_lip ve geri boy ⟷ "
                              "ni_upstream birlikte sıfır ya da birlikte pozitif "
                              "olmalı");
    }
    if (p.ni_jet < kGhostLayers || p.nj_ambient < kGhostLayers) {
        throw MultiBlockError("plume/parametre",
                              "ni_jet ve nj_ambient en az 2 olmalı");
    }
    const std::size_t ni0 = nozzle.ni;
    const std::size_t nj0 = nozzle.nj;
    const double z_e = nozzle.z.at(nozzle.node(ni0, 0));
    for (std::size_t j = 0; j <= nj0; ++j) {
        if (nozzle.z.at(nozzle.node(ni0, j)) != z_e) {
            throw MultiBlockError(
                "plume/cikis_duzlemi",
                "lüle çıkış kolonu z = sabit düzleminde değil (düğüm " +
                    std::to_string(j) +
                    "); duvar-normal yaka çıkış yüzünü kaydırır, düz çıkışlı "
                    "lüle ızgarası verin");
        }
    }
    const double r_e = nozzle.r.at(nozzle.node(ni0, nj0));
    const double r_lip = p.lip_thickness > 0.0 ? r_e + p.lip_thickness : r_e;
    if (!(p.far_radius > r_lip)) {
        throw MultiBlockError("plume/parametre",
                              "far_radius (" + detail::num(p.far_radius) +
                                  " m) dudak dış yarıçapından (" +
                                  detail::num(r_lip) + " m) büyük olmalı");
    }

    PlumeNodes out;
    out.exit_z = z_e;
    out.exit_radius = r_e;
    out.lip_outer_radius = r_lip;

    const double dz0 = z_e - nozzle.z.at(nozzle.node(ni0 - 1, 0));
    const std::vector<double> sj = geometric_fractions(dz0 / p.jet_length, p.ni_jet);
    std::vector<double> z_jet(p.ni_jet + 1);
    for (std::size_t i = 0; i <= p.ni_jet; ++i) {
        z_jet[i] = z_e + p.jet_length * sj[i];
    }
    z_jet[0] = z_e;

    const std::size_t nj1 = nj0 + p.nj_lip;
    std::vector<double> r_jet(nj1 + 1);
    for (std::size_t j = 0; j <= nj0; ++j) {
        r_jet[j] = nozzle.r.at(nozzle.node(ni0, j));
    }
    for (std::size_t k = 1; k <= p.nj_lip; ++k) {
        r_jet[nj0 + k] = r_e + p.lip_thickness * (static_cast<double>(k) /
                                                  static_cast<double>(p.nj_lip));
    }
    r_jet[nj1] = r_lip;

    out.jet.ni = p.ni_jet;
    out.jet.nj = nj1;
    out.jet.z.resize((p.ni_jet + 1) * (nj1 + 1));
    out.jet.r.resize(out.jet.z.size());
    for (std::size_t i = 0; i <= p.ni_jet; ++i) {
        for (std::size_t j = 0; j <= nj1; ++j) {
            out.jet.z[out.jet.node(i, j)] = z_jet[i];
            out.jet.r[out.jet.node(i, j)] = r_jet[j];
        }
    }

    std::vector<double> z_amb;
    z_amb.reserve(p.ni_upstream + p.ni_jet + 1);
    if (p.ni_upstream > 0) {
        const std::vector<double> su =
            geometric_fractions(dz0 / p.upstream_length, p.ni_upstream);
        for (std::size_t k = p.ni_upstream; k > 0; --k) {
            z_amb.push_back(z_e - p.upstream_length * su[k]);
        }
    }
    z_amb.insert(z_amb.end(), z_jet.begin(), z_jet.end());

    const double height = p.far_radius - r_lip;
    const double dr0 = r_jet[nj1] - r_jet[nj1 - 1];
    const std::vector<double> sr = geometric_fractions(dr0 / height, p.nj_ambient);
    std::vector<double> r_amb(p.nj_ambient + 1);
    for (std::size_t j = 0; j <= p.nj_ambient; ++j) {
        r_amb[j] = r_lip + height * sr[j];
    }
    r_amb[0] = r_lip;
    r_amb[p.nj_ambient] = p.far_radius;

    out.ambient.ni = z_amb.size() - 1;
    out.ambient.nj = p.nj_ambient;
    out.ambient.z.resize((out.ambient.ni + 1) * (out.ambient.nj + 1));
    out.ambient.r.resize(out.ambient.z.size());
    for (std::size_t i = 0; i <= out.ambient.ni; ++i) {
        for (std::size_t j = 0; j <= out.ambient.nj; ++j) {
            out.ambient.z[out.ambient.node(i, j)] = z_amb[i];
            out.ambient.r[out.ambient.node(i, j)] = r_amb[j];
        }
    }
    guard.finish();
    return out;
}

// Üç bloğun bağlantısı: 0 = lüle, 1 = jet, 2 = ortam (yukarıdaki yerleşim).
// Lüle girişi kExternal'dır: rezervuar karakteristik girişi EULER kulvarının
// işidir (Python kâhini inlet_state_from_stagnation), burada kopyalanmaz.
inline Topology plume_topology(const NodeGrid& nozzle, const PlumeNodes& nodes,
                               const PlumeGridParams& p, bool noslip_walls) {
    const PatchKind wall =
        noslip_walls ? PatchKind::kNoSlipWall : PatchKind::kSlipWall;
    Topology t;
    const std::size_t nz = t.add_block(nozzle.ni, nozzle.nj, "lule");
    const std::size_t jet = t.add_block(nodes.jet.ni, nodes.jet.nj, "jet");
    const std::size_t amb = t.add_block(nodes.ambient.ni, nodes.ambient.nj, "ortam");
    t.set_boundary(nz, Side::kIMin, 0, nozzle.nj, PatchKind::kExternal);
    t.set_boundary(nz, Side::kJMin, 0, nozzle.ni, PatchKind::kAxis);
    t.set_boundary(nz, Side::kJMax, 0, nozzle.ni, wall);
    t.connect(nz, Side::kIMax, 0, jet, 0, nozzle.nj);
    if (p.nj_lip > 0) {
        t.set_boundary(jet, Side::kIMin, nozzle.nj, nodes.jet.nj, wall);
    }
    t.set_boundary(jet, Side::kIMax, 0, nodes.jet.nj, PatchKind::kPressureOutlet);
    t.set_boundary(jet, Side::kJMin, 0, nodes.jet.ni, PatchKind::kAxis);
    t.connect(jet, Side::kJMax, 0, amb, p.ni_upstream, nodes.jet.ni);
    if (p.ni_upstream > 0) {
        t.set_boundary(amb, Side::kJMin, 0, p.ni_upstream, wall);
    }
    t.set_boundary(amb, Side::kIMin, 0, nodes.ambient.nj, PatchKind::kFarField);
    t.set_boundary(amb, Side::kIMax, 0, nodes.ambient.nj,
                   PatchKind::kPressureOutlet);
    t.set_boundary(amb, Side::kJMax, 0, nodes.ambient.ni, PatchKind::kFarField);
    t.finalize();
    return t;
}

}  // namespace hrma::native::mb
