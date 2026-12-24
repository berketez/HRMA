// gradients.hpp — düzlemsel Green–Gauss hücre gradyanı + düzeltmeli yüz
// gradyanı (V31 VİSKOZ kulvarı). Kâhin: hrma/cfd/gradients.py (main).
//
//     ∇φ|_hücre = (1/A_düzlem) · Σ_yüz φ_yüz · S_düzlem,yüz
//
// ÇARPIKLIK DÜZELTMESİ: yüz değeri, merkez çiftinin orta noktasından yüz
// orta noktasına gradyanla taşınır (sabit nokta süpürmesi):
//     φ_yüz = ½(φ_L + φ_R) + ½(∇φ_L + ∇φ_R)·(x_yüz − ½(x_L + x_R))
// Böylece doğrusal alanda gradyan çarpık hücrede de TAM olur.
//
// YÜZ GRADYANI ("düzeltilmiş ortalama"):
//     ∇φ|_yüz = ort(∇φ) − [ort(∇φ)·t̂ − (φ_R − φ_L)/|LR|]·t̂
// Künye (kâhinin verdiği): Blazek, CFD: Principles and Applications, §5.3.2.
// KAYNAK DOĞRULANMADI: kitap metnine bu turda erişilmedi. Biçim iki bağımsız
// ölçütle sınanır (tests/cfd_native/test_viskoz_gradyan.py): doğrusal alanda
// tamlık ve (−1)^i modunun görülmesi.
//
// SINIR YÜZLERİ: FaceBoundary ile yüz orta noktası değeri verilir; verilmeyen
// kenarda bir yanlı DOĞRUSAL uzatma (φ_C + ∇φ_C·(x_yüz − x_C)).
//
// YERLEŞİM: hücre alanı i*nj + j; i-yüzü k*nj + j (k = 0..ni); j-yüzü
// i*(nj+1) + j (j = 0..nj). Vektörler bileşen başına ayrı dizidir (SoA).
// Geometri dizileri TÜM yüzler için doludur: iç yüzde merkez→merkez, sınır
// yüzünde merkez→yüz büyüklükleri durur (aynı dizin, iki anlam, tek yer).
//
// İŞLEM SIRASI kâhinle aynıdır; ref yapılandırmasında (FMA kapalı) amaç
// yuvarlamaya kadar aynı sonuçtur (ölçüldü: 54 vakada gradyan bit-aynı).
// Süpürme Jacobi'dir (eski gradyan yalnız okunur): satır aralıkları par.hpp ile
// bölünür, satır tamponları iş parçacığı başınadır; sonuç bölünmeden bağımsızdır.
//
// Uzatmalı kenarların yavaş daralması ve yuvarlama tabanı için isteğe bağlı
// hızlandırılmış süpürme: SweepControl.
#pragma once

#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <limits>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include "fpe.hpp"
#include "par.hpp"
#include "span_checked.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::viscous {

using Field = span_checked<double>;
using Index = std::size_t;

/// Salt okunur görünüm; Field'dan örtük dönüşür (span_checked'in kendisinde bu
/// dönüşüm yok ve o dosya bu kartta değişmez). Sınır denetimi tabandakidir.
class ConstField : public span_checked<const double> {
public:
    using Base = span_checked<const double>;
    using Base::Base;
    constexpr ConstField() noexcept = default;
    constexpr ConstField(const Base& b) noexcept : Base(b) {}
    constexpr ConstField(const Field& f) noexcept : Base(f.data(), f.size()) {}
    ConstField subspan(Index first, Index count) const noexcept {
        return Base::subspan(first, count);
    }
};

constexpr double kPi = 3.141592653589793238462643383279502884;
constexpr double kTwoPi = 2.0 * kPi;

/// Çarpıklık süpürmesinin durma ölçütü (bağıl güncelleme) ve tavanı.
/// Sayılar kâhinin ölçümünden gelir (gradients.py DEFAULT_SKEW_TOL,
/// MAX_SKEW_ITERS); eşitlik testte denetlenir, ikisi ayrışamaz.
constexpr double kSkewTol = 1.0e-12;
constexpr int kMaxSkewSweeps = 64;
/// SweepControl::sweeps'in "yakınsayana dek" değeri.
constexpr int kAdaptiveSweeps = -1;

/// Çarpıklık süpürmesinin denetimi.
///
/// accelerated = false (VARSAYILAN): kâhinin yolu, süpürme süpürme aynı.
/// accelerated = true: AYNI sabit noktaya daha az süpürmeyle gider. Üç fark:
///   1. uzatma kullanan (değeri verilmemiş) sınır yüzünün hücrenin KENDİ
///      gradyanına bağlı payı örtük çözülür (hücre başına 2×2);
///   2. güncelleme gradyanın yuvarlama tabanına (kNoiseFactor·eps·maks|φ|·
///      maks Σ|S|/A) indiğinde durulur;
///   3. Neumann tekrarı bir önceki gradyandan başlar.
/// NEDEN (ölçüldü, 22 Ara 2026): kâhin yolunda uzatmalı kenar süpürme başına
/// yalnız ~½ daralır (36-42 süpürme) ve duvara kümelenmiş ızgarada yuvarlama
/// tabanı 1e-12 ölçütünün ÜSTÜNDE kalabildiği için 64 süpürmenin hepsi yanar.
struct SweepControl {
    int sweeps = kAdaptiveSweeps;
    double tol = kSkewTol;
    bool accelerated = false;
};
/// Yuvarlama tabanı katsayısı: bir Green–Gauss toplamı 4 çarpım + 4 toplamadır;
/// hatası taban ölçeğinin birkaç katıyla sınırlıdır.
constexpr double kNoiseFactor = 4.0;
/// ∂φ/∂n = 0 sınırının sabit nokta tekrarı (viscous.py _NEUMANN_MAX_PASSES).
constexpr int kNeumannMaxPasses = 2;

/// Bozuk girdi (boyut, sonluluk, işaret) — Python'da ValueError.
class InvalidInput : public std::invalid_argument {
public:
    using std::invalid_argument::invalid_argument;
};

/// Akış durumu fiziksel değil (ρ ≤ 0, p ≤ 0, T_yüz ≤ 0, sonlu olmayan alan).
/// Python'da ViscousNonphysicalStateError (ArithmeticError alt sınıfı).
/// KÂHİNDEN AYRILMA (SOZLESME.md "fail-closed"): kâhin bu durumda NaN
/// kalıntı döndürür; yerel çekirdek adlı istisna verir. Sürücü bunu
/// "ıraksadı" hükmüne çevirir (bağlama kartı).
class NonphysicalState : public std::runtime_error {
public:
    using std::runtime_error::runtime_error;
};

/// Çekirdek sonucu: istisna atmadan dönen durum. Sıcak yol istisna KURMAZ;
/// adlı istisnayı throw_if_bad() üretir.
struct Status {
    enum class Code { ok, bad_cell, bad_face } code = Code::ok;
    const char* what = "";
    Index i = 0;
    Index j = 0;
    double value = 0.0;
    bool ok() const noexcept { return code == Code::ok; }
};

inline void throw_if_bad(const Status& s) {
    if (s.ok()) {
        return;
    }
    const char* yer = s.code == Status::Code::bad_cell ? "hücre" : "yüz";
    throw NonphysicalState(std::string("fiziksel olmayan durum: ") + s.what +
                           " (" + yer + " i=" + std::to_string(s.i) +
                           ", j=" + std::to_string(s.j) +
                           ", değer=" + std::to_string(s.value) +
                           "). Kırpma yapılmaz; koşu ıraksamış sayılmalıdır.");
}

// --- bit düzeyi yardımcılar -------------------------------------------------
// |x|'in bit deseni işaretsiz tamsayı olarak |x| ile aynı sıradadır; sonsuz
// ve NaN bütün sonlu değerlerden büyüktür. Böylece en büyük mutlak değer ve
// sonluluk denetimi kayan nokta KARŞILAŞTIRMASI yapmadan (NaN'da FE_INVALID
// kaldırmadan) alınır ve hızlı yapılandırmada vektörleşir.
inline std::uint64_t abs_bits(double x) noexcept {
    std::uint64_t u;
    std::memcpy(&u, &x, sizeof u);
    return u & 0x7FFFFFFFFFFFFFFFULL;
}
inline double from_bits(std::uint64_t u) noexcept {
    double x;
    std::memcpy(&x, &u, sizeof x);
    return x;
}
constexpr std::uint64_t kInfBits = 0x7FF0000000000000ULL;

inline bool finite_bits(double x) noexcept { return abs_bits(x) < kInfBits; }

/// En büyük |a| (NaN varsa NaN'ın kendisi).
inline double max_abs(ConstField a) noexcept {
    return from_bits(par::maximum<std::uint64_t>(a.size(), 0.3, 0, [&](Index lo, Index hi) {
        std::uint64_t m = 0;
        for (Index k = lo; k < hi; ++k) {
            const std::uint64_t u = abs_bits(a[k]);
            m = u > m ? u : m;
        }
        return m;
    }));
}
inline bool all_finite(ConstField a) noexcept { return finite_bits(max_abs(a)); }

inline void require_size(ConstField a, Index n, const char* name) {
    if (a.size() != n) {
        throw InvalidInput(std::string(name) + " boyutu " + std::to_string(n) +
                           " olmalı, gelen " + std::to_string(a.size()));
    }
}
inline void require_finite(ConstField a, const char* name) {
    if (!all_finite(a)) {
        throw InvalidInput(std::string(name) +
                           " sonlu olmalı (NaN/inf var); sessizce taşınmaz");
    }
}
/// Sonlu ve kesin pozitif (önce sonluluk: NaN ile karşılaştırma yapılmaz).
inline void require_positive(ConstField a, const char* name) {
    require_finite(a, name);
    for (Index k = 0; k < a.size(); ++k) {
        if (!(a[k] > 0.0)) {
            throw InvalidInput(std::string(name) +
                               " her yerde pozitif olmalı; dizin " +
                               std::to_string(k) + " değeri " +
                               std::to_string(a[k]));
        }
    }
}

// ---------------------------------------------------------------------------
// Izgara geometrisi (koşu boyunca sabit; bir kez kurulur)
// ---------------------------------------------------------------------------

/// Python AxisymGrid alanlarına ham işaretçi (SOZLESME.md "Metrikler").
struct GridPointers {
    Index ni = 0;
    Index nj = 0;
    const double* Z = nullptr;            // (ni+1)(nj+1)
    const double* R = nullptr;            // (ni+1)(nj+1)
    const double* volume = nullptr;       // ni*nj, 2π içerir
    const double* area_planar = nullptr;  // ni*nj
    const double* face_i = nullptr;       // (ni+1)*nj*2, 2π içerir, +i yönlü
    const double* face_j = nullptr;       // ni*(nj+1)*2, 2π içerir, +j yönlü
    const double* z_centers = nullptr;    // ni*nj
    const double* r_centers = nullptr;    // ni*nj
};

/// Bir yüz ailesinin (i ya da j) dizileri.
struct FaceFamily {
    std::vector<double> sz, sr;    // dönel yüzey vektörü (2π r_orta içerir)
    std::vector<double> pz, pr;    // düzlemsel yüzey vektörü
    std::vector<double> dz, dr;    // iç: yüz ortası − merkez çifti ortası;
                                   // sınır: yüz ortası − merkez
    std::vector<double> tz, tr;    // birim vektör (iç: L→R; sınır: merkez→yüz)
    std::vector<double> len;       // o vektörün boyu
    std::vector<double> r;         // yüz orta yarıçapı
    std::vector<double> area;      // |S|
    std::vector<double> dn;        // len·t̂'nin yüz-NORMAL izdüşümü (ince tabaka)
    void resize(Index n) {
        for (auto* v : {&sz, &sr, &pz, &pr, &dz, &dr, &tz, &tr, &len, &r, &area, &dn}) {
            v->assign(n, 0.0);
        }
    }
};

class Geometry {
public:
    explicit Geometry(const GridPointers& g) : ni_(g.ni), nj_(g.nj) {
        if (ni_ < 1 || nj_ < 2) {
            throw InvalidInput("ızgara en az 1 eksenel, 2 radyal hücre ister; gelen ni=" +
                               std::to_string(ni_) + ", nj=" + std::to_string(nj_));
        }
        const Index n = ni_ * nj_;
        const Index nv = (ni_ + 1) * (nj_ + 1);
        const ConstField Z(g.Z, nv), R(g.R, nv);
        const ConstField vol(g.volume, n), area(g.area_planar, n);
        const ConstField in_i(g.face_i, 2 * (ni_ + 1) * nj_);
        const ConstField in_j(g.face_j, 2 * ni_ * (nj_ + 1));
        const ConstField zc(g.z_centers, n), rc(g.r_centers, n);
        require_finite(Z, "Z");
        require_finite(R, "R");
        require_positive(vol, "volume");
        require_positive(area, "area_planar");
        require_finite(in_i, "face_i");
        require_finite(in_j, "face_j");
        require_finite(zc, "z_centers");
        require_positive(rc, "r_centers");
        volume.assign(g.volume, g.volume + n);
        area_planar.assign(g.area_planar, g.area_planar + n);
        zc_.assign(g.z_centers, g.z_centers + n);
        rc_.assign(g.r_centers, g.r_centers + n);
        for (Index i = 0; i <= ni_; ++i) {
            if (R[i * (nj_ + 1)] != 0.0) {
                throw InvalidInput(
                    "R[:, 0] = 0 olmalı: j = 0 simetri eksenidir ve orada "
                    "viskoz akı tam sıfır konur. Eksene değmeyen blok bu "
                    "çekirdekle çözülmez (sessiz yanlış akı olurdu)");
            }
        }
        build_faces(Z, R, in_i, in_j);
        build_cells();
        build_walls(Z);
    }

    Index ni() const noexcept { return ni_; }
    Index nj() const noexcept { return nj_; }
    Index cells() const noexcept { return ni_ * nj_; }

    FaceFamily fi;                       // (ni+1)*nj
    FaceFamily fj;                       // ni*(nj+1)
    std::vector<double> volume, area_planar, inv_area;
    std::vector<double> area2_sum;       // Σ_yüz |S|² (viskoz spektral yarıçap)
    double grad_floor_scale = 0.0;       // maks Σ|S_düzlem|/A [1/m]
    // Duvar (j = nj) ve eksen (j = 0) istasyon dizileri, ni uzunluğunda.
    std::vector<double> wall_z, wall_r, wall_area, wall_nz, wall_nr, wall_dist;
    std::vector<double> axis_tan_z, axis_tan_r;  // (merkez→yüz) teğetsel payı
    std::vector<double> wall_tan_z, wall_tan_r;

    /// Duvar yüzünde tek yanlı İKİNCİ mertebe gradyanın sabitleri (kâhin:
    /// gradients.wall_gradient_geometry). t̂ = 1. hücre merkezi → duvar yüzü.
    struct WallStencil {
        double c1 = 0.0, c2 = 0.0;           // ∂φ/∂t̂ = c1(φ_w−φ₁) + c2(φ_w−φ₂*)
        double perp_z = 0.0, perp_r = 0.0;   // 2. merkezin t̂ doğrusuna dik kaçıklığı
        double tt = 0.0, pt = 0.0;           // t̂·τ̂ ve p̂·τ̂ (τ̂ duvar teğeti, p̂ ⟂ t̂)
        Index a = 0;                         // duvar boyunca türevin ilk istasyonu
        double w[3] = {0.0, 0.0, 0.0};       // a, a+1, a+2 ağırlıkları
    };
    std::vector<WallStencil> wall_stencil;

    const std::vector<double>& z_centers() const noexcept { return zc_; }
    const std::vector<double>& r_centers() const noexcept { return rc_; }

private:
    void build_faces(ConstField Z, ConstField R, ConstField in_i, ConstField in_j) {
        const Index nv = nj_ + 1;
        fi.resize((ni_ + 1) * nj_);
        fj.resize(ni_ * (nj_ + 1));
        double mismatch = 0.0, scale = 0.0;
        const auto one_face = [&](FaceFamily& f, Index k, double za, double ra,
                                  double zb, double rb, bool plus_i, double sz_in,
                                  double sr_in) {
            const double dzv = zb - za;
            const double drv = rb - ra;
            f.pz[k] = plus_i ? drv : -drv;
            f.pr[k] = plus_i ? -dzv : dzv;
            f.r[k] = 0.5 * (ra + rb);
            f.sz[k] = sz_in;
            f.sr[k] = sr_in;
            const double w = kTwoPi * f.r[k];
            mismatch = std::fmax(mismatch, std::fabs(sz_in - w * f.pz[k]));
            mismatch = std::fmax(mismatch, std::fabs(sr_in - w * f.pr[k]));
            scale = std::fmax(scale, std::fmax(std::fabs(sz_in), std::fabs(sr_in)));
        };
        // Yüz ortasından uzaklıklar (kâhin: precompute_gradient_geometry).
        const auto offsets = [&](FaceFamily& f, Index k, double mz, double mr,
                                 bool interior, Index a, Index b) {
            double vz, vr;
            if (interior) {
                f.dz[k] = mz - 0.5 * (zc_[a] + zc_[b]);
                f.dr[k] = mr - 0.5 * (rc_[a] + rc_[b]);
                vz = zc_[b] - zc_[a];
                vr = rc_[b] - rc_[a];
            } else {
                vz = mz - zc_[a];
                vr = mr - rc_[a];
                f.dz[k] = vz;
                f.dr[k] = vr;
            }
            const double len = std::sqrt(vz * vz + vr * vr);
            if (!(len > 0.0)) {
                throw InvalidInput("hücre merkezi komşusuyla ya da yüzüyle "
                                   "çakışıyor (dejenere ızgara)");
            }
            f.len[k] = len;
            f.tz[k] = vz / len;
            f.tr[k] = vr / len;
            const double sz = f.sz[k], sr = f.sr[k];
            const double area = std::sqrt(sz * sz + sr * sr);
            f.area[k] = area;
            // Alanı sıfır yüzde (eksen) normal (0, 1) sayılır; o yüzün akısı
            // zaten sıfırdır (kâhin: euler_core._unit_normals).
            const double nz = area > 0.0 ? sz / area : 0.0;
            const double nr = area > 0.0 ? sr / area : 1.0;
            f.dn[k] = std::fabs(f.tz[k] * len * nz + f.tr[k] * len * nr);
        };
        for (Index i = 0; i <= ni_; ++i) {
            for (Index j = 0; j < nj_; ++j) {
                const Index k = i * nj_ + j;
                const Index v = i * nv + j;
                one_face(fi, k, Z[v], R[v], Z[v + 1], R[v + 1], true, in_i[2 * k],
                         in_i[2 * k + 1]);
                const double mz = 0.5 * (Z[v] + Z[v + 1]);
                const double mr = 0.5 * (R[v] + R[v + 1]);
                const bool ic = i > 0 && i < ni_;
                const Index a = (i == 0 ? 0 : i - 1) * nj_ + j;
                offsets(fi, k, mz, mr, ic, a, ic ? a + nj_ : a);
            }
        }
        for (Index i = 0; i < ni_; ++i) {
            for (Index j = 0; j <= nj_; ++j) {
                const Index k = i * (nj_ + 1) + j;
                const Index v = i * nv + j;
                one_face(fj, k, Z[v], R[v], Z[v + nv], R[v + nv], false, in_j[2 * k],
                         in_j[2 * k + 1]);
                const double mz = 0.5 * (Z[v] + Z[v + nv]);
                const double mr = 0.5 * (R[v] + R[v + nv]);
                const bool ic = j > 0 && j < nj_;
                const Index a = i * nj_ + (j == 0 ? 0 : j - 1);
                offsets(fj, k, mz, mr, ic, a, ic ? a + 1 : a);
            }
        }
        // Girdi tutarlılığı: verilen yüzey vektörleri köşelerden kurulanla
        // aynı olmalı (düzlemsel vektörün yanlışlıkla verilmesi, eksik 2π,
        // başka ızgaranın dizisi burada yakalanır). Eşik yuvarlama sınıfının
        // çok üstünde, herhangi bir gerçek uyuşmazlığın çok altındadır.
        if (mismatch > 1.0e-9 * scale) {
            throw InvalidInput("face_i/face_j köşe koordinatlarıyla (Z, R) "
                               "uyuşmuyor: yüzey vektörü 2π·r_orta içermeli ve "
                               "aynı ızgaradan gelmeli");
        }
    }

    void build_cells() {
        const Index n = ni_ * nj_;
        inv_area.assign(n, 0.0);
        area2_sum.assign(n, 0.0);
        const auto norm = [](double a, double b) { return std::sqrt(a * a + b * b); };
        double floor_scale = 0.0;
        for (Index i = 0; i < ni_; ++i) {
            for (Index j = 0; j < nj_; ++j) {
                const Index c = i * nj_ + j;
                const Index w = c, e = c + nj_;
                const Index s = i * (nj_ + 1) + j, t = s + 1;
                inv_area[c] = 1.0 / area_planar[c];
                const double cevre = norm(fi.pz[e], fi.pr[e]) + norm(fi.pz[w], fi.pr[w]) +
                                     norm(fj.pz[t], fj.pr[t]) + norm(fj.pz[s], fj.pr[s]);
                floor_scale = std::fmax(floor_scale, cevre / area_planar[c]);
                const double aw = norm(fi.sz[w], fi.sr[w]);
                const double ae = norm(fi.sz[e], fi.sr[e]);
                const double as = norm(fj.sz[s], fj.sr[s]);
                const double at = norm(fj.sz[t], fj.sr[t]);
                area2_sum[c] = aw * aw + ae * ae + as * as + at * at;
            }
        }
        grad_floor_scale = floor_scale;
    }

    void build_walls(ConstField Z) {
        for (auto* v : {&wall_z, &wall_r, &wall_area, &wall_nz, &wall_nr, &wall_dist,
                        &axis_tan_z, &axis_tan_r, &wall_tan_z, &wall_tan_r}) {
            v->assign(ni_, 0.0);
        }
        const Index nv = nj_ + 1;
        // (merkez → yüz) vektörünün teğetsel payı; normal DÜZLEMSEL vektörden
        // alınır (dönel vektör eksende sıfırdır, yön bilgisi taşımaz).
        const auto tangential = [&](Index k, double& tz, double& tr) {
            const double pz = fj.pz[k], pr = fj.pr[k];
            const double len = std::sqrt(pz * pz + pr * pr);
            const double nz = pz / len, nr = pr / len;
            const double bn = fj.dz[k] * nz + fj.dr[k] * nr;
            tz = fj.dz[k] - bn * nz;
            tr = fj.dr[k] - bn * nr;
        };
        for (Index i = 0; i < ni_; ++i) {
            const Index a = i * nv, w = a + nj_;
            tangential(a, axis_tan_z[i], axis_tan_r[i]);
            tangential(w, wall_tan_z[i], wall_tan_r[i]);
            wall_z[i] = 0.5 * (Z[a + nj_] + Z[a + nv + nj_]);
            wall_r[i] = fj.r[w];
            const double sz = fj.sz[w], sr = fj.sr[w];
            const double area = std::sqrt(sz * sz + sr * sr);
            if (!(area > 0.0)) {
                throw InvalidInput("duvar yüzünün alanı sıfır (i=" + std::to_string(i) +
                                   ")");
            }
            wall_area[i] = area;
            wall_nz[i] = sz / area;
            wall_nr[i] = sr / area;
            wall_dist[i] = std::fabs(fj.dz[w] * wall_nz[i] + fj.dr[w] * wall_nr[i]);
        }
        build_wall_stencil();
    }

    void build_wall_stencil() {
        wall_stencil.assign(ni_, WallStencil{});
        std::vector<double> s(ni_, 0.0);
        for (Index i = 1; i < ni_; ++i) {
            const double dz = wall_z[i] - wall_z[i - 1], dr = wall_r[i] - wall_r[i - 1];
            s[i] = s[i - 1] + std::sqrt(dz * dz + dr * dr);
        }
        for (Index i = 0; i < ni_; ++i) {
            WallStencil& q = wall_stencil[i];
            const Index w = i * (nj_ + 1) + nj_, c2 = i * nj_ + nj_ - 2;
            const double tz = fj.tz[w], tr = fj.tr[w], d1 = fj.len[w];
            const double vz = wall_z[i] - zc_[c2], vr = wall_r[i] - rc_[c2];
            const double d2 = vz * tz + vr * tr;
            if (!(d2 > d1)) {
                throw InvalidInput("duvara komşu iki hücre merkezi sıralı değil (i=" +
                                   std::to_string(i) + "): üç nokta duvar türevi kurulamaz");
            }
            q.perp_z = vz - d2 * tz;
            q.perp_r = vr - d2 * tr;
            q.c1 = d2 / (d1 * (d2 - d1));
            q.c2 = -(d1 / (d2 * (d2 - d1)));
            // τ̂ = (n_r, −n_z), p̂ = (−t_r, t_z).
            q.tt = tz * wall_nr[i] - tr * wall_nz[i];
            q.pt = -tr * wall_nr[i] - tz * wall_nz[i];
            if (!(std::fabs(q.pt) > 0.0)) {
                throw InvalidInput("duvar yüzünde ızgara çizgisi duvara teğet (i=" +
                                   std::to_string(i) + ")");
            }
            if (ni_ == 2) {
                const double h = s[1] - s[0];
                q.w[0] = -1.0 / h;
                q.w[1] = 1.0 / h;
            } else if (ni_ > 2) {
                q.a = i == 0 ? 0 : (i == ni_ - 1 ? ni_ - 3 : i - 1);
                const double x = s[i], x0 = s[q.a], x1 = s[q.a + 1], x2 = s[q.a + 2];
                q.w[0] = ((x - x1) + (x - x2)) / ((x0 - x1) * (x0 - x2));
                q.w[1] = ((x - x0) + (x - x2)) / ((x1 - x0) * (x1 - x2));
                q.w[2] = ((x - x0) + (x - x1)) / ((x2 - x0) * (x2 - x1));
            }
        }
    }

    Index ni_;
    Index nj_;
    std::vector<double> zc_, rc_;
};

// ---------------------------------------------------------------------------
// Sınır yüz değerleri ve çalışma alanı
// ---------------------------------------------------------------------------

/// Sınır yüzlerinde φ (yüz orta noktası). Boş görünüm → doğrusal uzatma.
struct FaceBoundary {
    ConstField i_lo;  // nj, giriş
    ConstField i_hi;  // nj, çıkış
    ConstField j_lo;  // ni, eksen
    ConstField j_hi;  // ni, duvar
};

inline ConstField view(const std::vector<double>& v) noexcept {
    return ConstField(v.data(), v.size());
}
inline Field view(std::vector<double>& v) noexcept { return Field(v.data(), v.size()); }

inline void check_boundary(const Geometry& g, const FaceBoundary& bc) {
    const auto one = [](ConstField a, Index n, const char* name) {
        if (a.size() != 0) {
            require_size(a, n, name);
            require_finite(a, name);
        }
    };
    one(bc.i_lo, g.nj(), "bc.i_lo");
    one(bc.i_hi, g.nj(), "bc.i_hi");
    one(bc.j_lo, g.ni(), "bc.j_lo");
    one(bc.j_hi, g.ni(), "bc.j_hi");
}

/// Bir gradyan hesabının ön belleği (sıcak yolda ayırma yok).
struct GradientRows {
    explicit GradientRows(Index nj) : lo(nj, 0.0), hi(nj, 0.0), j(nj + 1, 0.0) {}
    std::vector<double> lo, hi;  // ardışık iki i-yüzü satırı
    std::vector<double> j;       // bir i satırının j-yüzleri
};
struct GradientWorkspace {
    explicit GradientWorkspace(const Geometry& g)
        : gz(g.cells(), 0.0), gr(g.cells(), 0.0), rows(g.nj()) {}
    std::vector<double> gz, gr;          // ikinci gradyan tamponu (Jacobi)
    par::PerThread<GradientRows> rows;
};

// Parça başında fazladan bir i-yüzü satırı kurulur; parça en az bu kadar satırdır.
inline constexpr Index kMinRowsPerPart = 8;

struct GradientInfo {
    int sweeps = 0;
    double last_update_rel = 0.0;
    bool converged = false;
};

// ---------------------------------------------------------------------------
// Yüz değerleri (satır satır)
// ---------------------------------------------------------------------------

/// k. i-yüzü satırının (k = 0..ni) yüz değerleri, nj öğe.
inline void face_values_i(const Geometry& g, ConstField phi, ConstField gz, ConstField gr,
                          const FaceBoundary& bc, Index k, Field out) noexcept {
    const Index nj = g.nj(), ni = g.ni();
    const ConstField dz = view(g.fi.dz).subspan(k * nj, nj);
    const ConstField dr = view(g.fi.dr).subspan(k * nj, nj);
    if (k > 0 && k < ni) {
        const Index a = (k - 1) * nj;
        const ConstField pl = phi.subspan(a, nj), ph = phi.subspan(a + nj, nj);
        const ConstField zl = gz.subspan(a, nj), zh = gz.subspan(a + nj, nj);
        const ConstField rl = gr.subspan(a, nj), rh = gr.subspan(a + nj, nj);
        for (Index j = 0; j < nj; ++j) {
            out[j] = 0.5 * (pl[j] + ph[j]) + (0.5 * (zl[j] + zh[j]) * dz[j] +
                                              0.5 * (rl[j] + rh[j]) * dr[j]);
        }
        return;
    }
    const ConstField given = k == 0 ? bc.i_lo : bc.i_hi;
    if (given.size() != 0) {
        for (Index j = 0; j < nj; ++j) {
            out[j] = given[j];
        }
        return;
    }
    const Index a = (k == 0 ? 0 : ni - 1) * nj;
    for (Index j = 0; j < nj; ++j) {
        out[j] = phi[a + j] + (gz[a + j] * dz[j] + gr[a + j] * dr[j]);
    }
}

/// i. satırın j-yüzü değerleri (j = 0..nj), nj+1 öğe.
inline void face_values_j(const Geometry& g, ConstField phi, ConstField gz, ConstField gr,
                          const FaceBoundary& bc, Index i, Field out) noexcept {
    const Index nj = g.nj();
    const ConstField p = phi.subspan(i * nj, nj);
    const ConstField z = gz.subspan(i * nj, nj);
    const ConstField r = gr.subspan(i * nj, nj);
    const ConstField dz = view(g.fj.dz).subspan(i * (nj + 1), nj + 1);
    const ConstField dr = view(g.fj.dr).subspan(i * (nj + 1), nj + 1);
    for (Index j = 1; j < nj; ++j) {
        out[j] = 0.5 * (p[j - 1] + p[j]) + (0.5 * (z[j - 1] + z[j]) * dz[j] +
                                            0.5 * (r[j - 1] + r[j]) * dr[j]);
    }
    out[0] = bc.j_lo.size() != 0 ? bc.j_lo[i] : p[0] + (z[0] * dz[0] + r[0] * dr[0]);
    out[nj] = bc.j_hi.size() != 0
                  ? bc.j_hi[i]
                  : p[nj - 1] + (z[nj - 1] * dz[nj] + r[nj - 1] * dr[nj]);
}

// ---------------------------------------------------------------------------
// Green–Gauss süpürmesi
// ---------------------------------------------------------------------------

struct SweepNorm {
    std::uint64_t update = 0;  // maks |yeni − eski| (bit deseni)
    std::uint64_t value = 0;   // maks |yeni|
    void merge(const SweepNorm& o) noexcept {
        update = o.update > update ? o.update : update;
        value = o.value > value ? o.value : value;
    }
};

/// Eski (pz, pr) ile yeni (oz, orr) gradyanın normları.
inline SweepNorm update_norm(ConstField pz, ConstField pr, ConstField oz,
                             ConstField orr) noexcept {
    std::uint64_t mu = 0, mv = 0;
    for (Index j = 0; j < oz.size(); ++j) {
        const std::uint64_t dz = abs_bits(oz[j] - pz[j]);
        const std::uint64_t dr = abs_bits(orr[j] - pr[j]);
        const std::uint64_t vz = abs_bits(oz[j]);
        const std::uint64_t vr = abs_bits(orr[j]);
        const std::uint64_t d = dz > dr ? dz : dr;
        const std::uint64_t v = vz > vr ? vz : vr;
        mu = d > mu ? d : mu;
        mv = v > mv ? v : mv;
    }
    return SweepNorm{mu, mv};
}

/// [ib, ie) satırlarının yeni gradyanı. Eski gradyan (gz, gr) yalnız okunur;
/// aralıklar birbirinden bağımsızdır (iş parçacığı bölünmesi serbest).
inline SweepNorm green_gauss_sweep(const Geometry& g, ConstField phi, ConstField gz,
                                   ConstField gr, const FaceBoundary& bc, Field out_z,
                                   Field out_r, GradientWorkspace& ws, Index ib,
                                   Index ie) noexcept {
    const Index nj = g.nj();
    GradientRows& row = ws.rows.local();
    Field lo = view(row.lo), hi = view(row.hi), jj = view(row.j);
    face_values_i(g, phi, gz, gr, bc, ib, lo);
    SweepNorm norm;
    for (Index i = ib; i < ie; ++i) {
        face_values_i(g, phi, gz, gr, bc, i + 1, hi);
        face_values_j(g, phi, gz, gr, bc, i, jj);
        const Index c0 = i * nj, f0 = i * (nj + 1);
        const ConstField wz = view(g.fi.pz).subspan(c0, nj);
        const ConstField wr = view(g.fi.pr).subspan(c0, nj);
        const ConstField ez = view(g.fi.pz).subspan(c0 + nj, nj);
        const ConstField er = view(g.fi.pr).subspan(c0 + nj, nj);
        const ConstField jz = view(g.fj.pz).subspan(f0, nj + 1);
        const ConstField jr = view(g.fj.pr).subspan(f0, nj + 1);
        const ConstField ia = view(g.inv_area).subspan(c0, nj);
        Field oz = out_z.subspan(c0, nj), orr = out_r.subspan(c0, nj);
        for (Index j = 0; j < nj; ++j) {
            oz[j] = (hi[j] * ez[j] - lo[j] * wz[j] + jj[j + 1] * jz[j + 1] -
                     jj[j] * jz[j]) *
                    ia[j];
            orr[j] = (hi[j] * er[j] - lo[j] * wr[j] + jj[j + 1] * jr[j + 1] -
                      jj[j] * jr[j]) *
                     ia[j];
        }
        norm.merge(update_norm(gz.subspan(c0, nj), gr.subspan(c0, nj), oz, orr));
        std::swap(lo, hi);
    }
    return norm;
}

/// Uzatmalı sınır yüzlerinin kendi hücresine bağlı payını örtük çözer
/// (SweepControl::accelerated). Jacobi adımı g⁺ = q + B g verir; B, açık
/// yüzlerin ±(S/A)⊗b toplamıdır. Burada g⁺ = (I − B)⁻¹ q kurulur. Her iki
/// karşı yüzü de açık olan tek sıralı ızgarada I − B tekildir: hücre olduğu
/// gibi bırakılır (açık adım; sabit nokta aynıdır).
inline void implicit_extrapolation(const Geometry& g, const FaceBoundary& bc, ConstField oz,
                                   ConstField orr, Field nz, Field nr) noexcept {
    const Index ni = g.ni(), nj = g.nj();
    const bool open[4] = {bc.i_lo.size() == 0, bc.i_hi.size() == 0, bc.j_lo.size() == 0,
                          bc.j_hi.size() == 0};
    const ConstField iz = view(g.fi.pz), ir = view(g.fi.pr);
    const ConstField jz = view(g.fj.pz), jr = view(g.fj.pr);
    const ConstField idz = view(g.fi.dz), idr = view(g.fi.dr);
    const ConstField jdz = view(g.fj.dz), jdr = view(g.fj.dr);
    const auto fix = [&](Index i, Index j) {
        const Index c = i * nj + j;
        double b[4] = {0.0, 0.0, 0.0, 0.0};
        const auto add = [&](double sz, double sr, double dz, double dr) {
            b[0] += sz * dz;
            b[1] += sz * dr;
            b[2] += sr * dz;
            b[3] += sr * dr;
        };
        if (i == 0 && open[0]) {
            add(-iz[c], -ir[c], idz[c], idr[c]);
        }
        if (i == ni - 1 && open[1]) {
            add(iz[c + nj], ir[c + nj], idz[c + nj], idr[c + nj]);
        }
        const Index s = i * (nj + 1) + j;
        if (j == 0 && open[2]) {
            add(-jz[s], -jr[s], jdz[s], jdr[s]);
        }
        if (j == nj - 1 && open[3]) {
            add(jz[s + 1], jr[s + 1], jdz[s + 1], jdr[s + 1]);
        }
        const double ia = g.inv_area[c];
        const double b00 = b[0] * ia, b01 = b[1] * ia, b10 = b[2] * ia, b11 = b[3] * ia;
        const double det = (1.0 - b00) * (1.0 - b11) - b01 * b10;
        if (!(std::fabs(det) > 1.0e-6)) {
            return;
        }
        const double qz = nz[c] - (b00 * oz[c] + b01 * orr[c]);
        const double qr = nr[c] - (b10 * oz[c] + b11 * orr[c]);
        nz[c] = ((1.0 - b11) * qz + b01 * qr) / det;
        nr[c] = (b10 * qz + (1.0 - b00) * qr) / det;
    };
    par::each(ni, 1, 40.0, [&](Index i) {
        const bool edge = (i == 0 && open[0]) || (i == ni - 1 && open[1]);
        for (Index j = 0; j < nj; ++j) {
            if (edge || (j == 0 && open[2]) || (j == nj - 1 && open[3])) {
                fix(i, j);
            } else if (j + 2 < nj) {
                j = nj - 2;  // satırın içi sınır değildir
            }
        }
    });
}

/// Green–Gauss hücre gradyanı. ctl.sweeps < 0: yakınsayana dek (en çok
/// kMaxSkewSweeps); ≥ 0: tam o kadar düzeltme süpürmesi (0 = düzeltmesiz
/// klasik biçim, yalnız karşılaştırma için). warm: gz/gr'deki değerden başla.
/// Girdi denetimi çağırandadır (phi sonlu, boyutlar doğru).
inline GradientInfo green_gauss_gradient(const Geometry& g, ConstField phi,
                                         const FaceBoundary& bc, Field gz, Field gr,
                                         GradientWorkspace& ws,
                                         const SweepControl& ctl = SweepControl{},
                                         bool warm = false) noexcept {
    const bool adaptive = ctl.sweeps < 0;
    const bool fast = ctl.accelerated && adaptive;
    const int limit = adaptive ? kMaxSkewSweeps : ctl.sweeps;
    // Gürültü tabanı: düzgün alanda gradyan Σ S kapanışının yuvarlama artığıdır.
    const double floor = std::numeric_limits<double>::epsilon() * max_abs(phi) *
                         g.grad_floor_scale;
    Field cz = gz, cr = gr, nz = view(ws.gz), nr = view(ws.gr);
    if (!warm) {
        par::items(g.cells(), 0.3, [&](Index c) {
            cz[c] = 0.0;
            cr[c] = 0.0;
        });
    }
    GradientInfo info;
    const int first = warm ? 0 : 1;
    bool at_floor = false;
    for (int k = 0; k <= limit; ++k) {
        SweepNorm part[par::kMaxParts];
        par::rows(
            g.ni(), 5.0 * static_cast<double>(g.nj()),
            [&](const par::Range& r) {
                part[r.part] = green_gauss_sweep(g, phi, cz, cr, bc, nz, nr, ws, r.lo, r.hi);
            },
            kMinRowsPerPart);
        if (fast) {
            implicit_extrapolation(g, bc, cz, cr, nz, nr);
            for (SweepNorm& q : part) {
                q = SweepNorm{};
            }
            par::rows(g.ni(), static_cast<double>(g.nj()), [&](const par::Range& r) {
                const Index at = r.lo * g.nj(), m = (r.hi - r.lo) * g.nj();
                part[r.part] = update_norm(ConstField(cz.data(), cz.size()).subspan(at, m),
                                           ConstField(cr.data(), cr.size()).subspan(at, m),
                                           ConstField(nz.data(), nz.size()).subspan(at, m),
                                           ConstField(nr.data(), nr.size()).subspan(at, m));
            });
        }
        SweepNorm n;
        for (const SweepNorm& q : part) {
            n.merge(q);
        }
        const double value = from_bits(n.value), update = from_bits(n.update);
        const double scale = value > floor ? value : floor;
        // Bölen hiç 0 değil: `scale > 0 ? update / scale : 0` yazılınca fast
        // yapısında bölme öne çekiliyor, sıfır alanda (u_r ≡ 0) sahte 0/0
        // bayrağı kalkıyordu (ölçüldü: FE_INVALID). scale = 0 → update = 0.
        info.last_update_rel = update / (scale > 0.0 ? scale : 1.0);
        info.sweeps = k;
        std::swap(cz, nz);
        std::swap(cr, nr);
        // Sıfırdan başlayan ilk süpürmenin güncellemesi gradyanın kendisidir;
        // sıcak başlangıçta ilk süpürme de geçerli bir ölçümdür.
        if (adaptive && k >= first && info.last_update_rel <= ctl.tol) {
            break;
        }
        at_floor = fast && k >= first && update <= kNoiseFactor * floor;
        if (at_floor) {
            break;
        }
    }
    info.converged = info.last_update_rel <= ctl.tol || at_floor;
    if (cz.data() != gz.data()) {
        par::items(g.cells(), 0.3, [&](Index c) {
            gz[c] = cz[c];
            gr[c] = cr[c];
        });
    }
    return info;
}

/// ∂φ/∂n = 0 sınırlı gradyan (kâhin: viscous._gradient_with_neumann).
/// Yüz değeri teğetsel dışdeğerlemedir: φ_yüz = φ_c + ∇φ_c·(b − (b·n̂)n̂);
/// gradyana bağlı olduğundan sabit nokta süpürülür. axis_face / wall_face
/// boş değilse o kenar Neumann'dır: dizi doldurulur ve bc ona bağlanır.
/// Dönüş: son yüz güncellemesi (φ biriminde).
inline double gradient_with_neumann(const Geometry& g, ConstField phi, FaceBoundary& bc,
                                    Field axis_face, Field wall_face, Field gz, Field gr,
                                    GradientWorkspace& ws,
                                    const SweepControl& ctl = SweepControl{}) noexcept {
    const Index ni = g.ni(), nj = g.nj();
    const bool axis = axis_face.size() != 0, wall = wall_face.size() != 0;
    for (Index i = 0; i < ni; ++i) {
        if (axis) {
            axis_face[i] = phi[i * nj];
        }
        if (wall) {
            wall_face[i] = phi[i * nj + nj - 1];
        }
    }
    if (axis) {
        bc.j_lo = ConstField(axis_face.data(), ni);
    }
    if (wall) {
        bc.j_hi = ConstField(wall_face.data(), ni);
    }
    green_gauss_gradient(g, phi, bc, gz, gr, ws, ctl);
    if (!axis && !wall) {
        return 0.0;
    }
    const double floor = std::numeric_limits<double>::epsilon() * max_abs(phi);
    double update = 0.0;
    for (int pass = 0; pass < kNeumannMaxPasses; ++pass) {
        update = 0.0;
        for (Index i = 0; i < ni; ++i) {
            if (axis) {
                const Index c = i * nj;
                const double v =
                    phi[c] + (gz[c] * g.axis_tan_z[i] + gr[c] * g.axis_tan_r[i]);
                update = std::fmax(update, std::fabs(v - axis_face[i]));
                axis_face[i] = v;
            }
            if (wall) {
                const Index c = i * nj + nj - 1;
                const double v =
                    phi[c] + (gz[c] * g.wall_tan_z[i] + gr[c] * g.wall_tan_r[i]);
                update = std::fmax(update, std::fabs(v - wall_face[i]));
                wall_face[i] = v;
            }
        }
        if (update <= floor) {
            break;
        }
        green_gauss_gradient(g, phi, bc, gz, gr, ws, ctl, ctl.accelerated);
    }
    return update;
}

// ---------------------------------------------------------------------------
// Yüz gradyanı (satır satır; val = aynı satırın yüz değerleri)
// ---------------------------------------------------------------------------

/// t̂ bileşenini kompakt farkla (rate = Δφ/|b|) değiştirir.
inline void replace_tangential(double tz, double tr, double rate, double& gz,
                               double& gr) noexcept {
    const double diff = (gz * tz + gr * tr) - rate;
    gz = gz - diff * tz;
    gr = gr - diff * tr;
}

inline void face_gradient_i(const Geometry& g, ConstField phi, ConstField gz, ConstField gr,
                            ConstField val, Index k, bool corrected, Field out_z,
                            Field out_r) noexcept {
    const Index nj = g.nj(), ni = g.ni();
    const ConstField tz = view(g.fi.tz).subspan(k * nj, nj);
    const ConstField tr = view(g.fi.tr).subspan(k * nj, nj);
    const ConstField len = view(g.fi.len).subspan(k * nj, nj);
    const bool interior = k > 0 && k < ni;
    const Index a = (k == 0 ? 0 : k - 1) * nj;
    const Index b = interior ? a + nj : a;
    for (Index j = 0; j < nj; ++j) {
        double z = interior ? 0.5 * (gz[a + j] + gz[b + j]) : gz[a + j];
        double r = interior ? 0.5 * (gr[a + j] + gr[b + j]) : gr[a + j];
        if (corrected) {
            const double jump = interior ? phi[b + j] - phi[a + j] : val[j] - phi[a + j];
            replace_tangential(tz[j], tr[j], jump / len[j], z, r);
        }
        out_z[j] = z;
        out_r[j] = r;
    }
}

inline void face_gradient_j(const Geometry& g, ConstField phi, ConstField gz, ConstField gr,
                            ConstField val, Index i, bool corrected, Field out_z,
                            Field out_r) noexcept {
    const Index nj = g.nj();
    const ConstField p = phi.subspan(i * nj, nj);
    const ConstField z = gz.subspan(i * nj, nj);
    const ConstField r = gr.subspan(i * nj, nj);
    const ConstField tz = view(g.fj.tz).subspan(i * (nj + 1), nj + 1);
    const ConstField tr = view(g.fj.tr).subspan(i * (nj + 1), nj + 1);
    const ConstField len = view(g.fj.len).subspan(i * (nj + 1), nj + 1);
    for (Index j = 1; j < nj; ++j) {
        double a = 0.5 * (z[j - 1] + z[j]);
        double b = 0.5 * (r[j - 1] + r[j]);
        if (corrected) {
            replace_tangential(tz[j], tr[j], (p[j] - p[j - 1]) / len[j], a, b);
        }
        out_z[j] = a;
        out_r[j] = b;
    }
    for (const Index j : {Index{0}, nj}) {
        const Index c = j == 0 ? 0 : nj - 1;
        double a = z[c], b = r[c];
        if (corrected) {
            replace_tangential(tz[j], tr[j], (val[j] - p[c]) / len[j], a, b);
        }
        out_z[j] = a;
        out_r[j] = b;
    }
}

/// Duvar yüzünde (j = nj) İKİNCİ mertebe gradyan: t̂ boyunca üç nokta (duvar,
/// 1. ve 2. hücre), duvar boyunca verilen türev `slope` (kaymaz duvarda hız için
/// 0; sabit sıcaklık duvarında T_w'nin yay boyu türevi). Doğrusal alanda tam,
/// ikinci mertebeye kadar parabolde tam. 1 doğrultulu kompakt farkın yerine geçer.
inline void wall_gradient_second(const Geometry& g, ConstField phi, ConstField gz, ConstField gr,
                                 double phi_wall, double slope, Index i, double& out_z,
                                 double& out_r) noexcept {
    const Index nj = g.nj();
    const Index c1 = i * nj + nj - 1, c2 = c1 - 1;
    const Index w = i * (nj + 1) + nj;
    const auto& q = g.wall_stencil[i];
    const double phi2 = phi[c2] + (gz[c2] * q.perp_z + gr[c2] * q.perp_r);
    const double rate = q.c1 * (phi_wall - phi[c1]) + q.c2 * (phi_wall - phi2);
    const double cross = (slope - rate * q.tt) / q.pt;
    const double tz = g.fj.tz[w], tr = g.fj.tr[w];
    out_z = rate * tz - cross * tr;
    out_r = rate * tr + cross * tz;
}

/// Duvar dizisinin (ni) yay boyu türevi, i. istasyonda (üç nokta; ni = 1 → 0).
inline double wall_arc_derivative(const Geometry& g, ConstField wall, Index i) noexcept {
    const auto& q = g.wall_stencil[i];
    double d = 0.0;
    const Index n = g.ni() < 3 ? g.ni() : Index{3};
    for (Index k = 0; k < n; ++k) {
        d += q.w[k] * wall[q.a + k];
    }
    return d;
}

}  // namespace hrma::native::viscous
