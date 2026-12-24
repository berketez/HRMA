// e3_metrics.hpp — 3B yapısal çok bloklu ağ: ölçüler, topoloji ve denetimler.
//
// SÖZLEŞME: native/cfd/SOZLESME_3B.md (`hrma-mesh3d/1`). Bu başlık ağı okur,
// ölçüleri kurar ve sözleşmenin dört değişmezini YENİDEN denetler; tutmayan
// ağ MeshError ile adıyla reddedilir (düzeltme ya da kırpma yok).
//
// YÜZ VEKTÖRÜ: +d yönlü yüzün düğümleri A, B = A + t1, C = A + t1 + t2,
// D = A + t2 (t1 = d+1, t2 = d+2, dairesel) olmak üzere
//     S = ½ (x_C − x_A) × (x_D − x_B).
// Dört düz kenarla çevrili HER yüzeyin vektör alanıdır (∮ x × dx / 2), yani
// düzlem dışı dörtgende de tamdır; kapalı hücrede Σ S = 0 cebirsel özdeşliktir.
// İki komşu hücre aynı dört düğümü kullanır; düğüm sırası dönse de çarpımlar
// aynı kaldığı için değer bit düzeyinde aynıdır (işaret dışında).
//
// HACİM: V = ⅓ Σ_yüz (x̄_yüz − x_ref)·S_dış, x̄ dört düğümün ortalaması. İki
// doğrusal (bilinear) yüzde ∫ x·dS = x̄·S TAM eşitliktir: x = x̄ + aξ + bη +
// cξη yazılınca ξ, η ∈ [−½, ½] üstünde bütün ara terimler sıfırlanır
// (türetme burada; Vinokur, NASA CR-177447 (1986) aynı yaklaşımı kullanır —
// kaynak doğrulanmadı). Hacim yalnız yüz verisinden kurulduğu için komşu
// hücreler boşluk ya da örtüşme bırakmaz.
//
// YENİDEN KURMA ÇERÇEVESİ (x̂, ê2, ê3), ê2 = (0, c, s), ê3 = (0, −s, c):
//   * normali x'ten 45°'den çok ayrılan yüzde ê2 ∥ n̂'nin enine bileşeni;
//   * ötekilerde (akış kesitleri) yüzün iki orta doğrultusunun, m1 ve m2'nin,
//     enine izdüşümlerinin açıortayı.
// İki kural da yüzün kendi verisinden gelir; arayüzün iki bloğunda dizinler yer
// ya da işaret değiştirince {±ê2, ±ê3} kümesi aynı kalır ve minmod aynı sonucu
// verir. Neden gerekli: e3_recon.hpp.
//
// SIFIR ALANLI YÜZ: yalnız 'symmetry' yamasında kabul edilir (eksende
// tekilleşen O ağı dilimi). Akısı sıfırdır; yansıma normali hücrenin o
// yöndeki çizgi doğrultusudur (2B çekirdeğin eksen aynası u_r → −u_r).
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include "fpe.hpp"
#include "span_checked.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::e3 {

constexpr std::size_t kVars = 5;    // ρ, u, v, w, p  |  ρ, ρu, ρv, ρw, ρE
constexpr std::size_t kGhost = 2;
constexpr double kClosureTol = 1.0e-14;   // SOZLESME_3B değişmez 3
constexpr double kNodeMatchTol = 1.0e-12; // SOZLESME_3B değişmez 2 (× L)

using Vec3 = std::array<double, 3>;
using Index3 = std::array<std::size_t, 3>;

class MeshError : public std::runtime_error {
public:
    MeshError(const std::string& code, const std::string& text)
        : std::runtime_error("HRMA 3B ağ [" + code + "]: " + text) {}
};

inline Vec3 sub(const Vec3& a, const Vec3& b) noexcept {
    return {a[0] - b[0], a[1] - b[1], a[2] - b[2]};
}
inline Vec3 cross(const Vec3& a, const Vec3& b) noexcept {
    return {a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]};
}
inline double dot(const Vec3& a, const Vec3& b) noexcept {
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
}
inline double norm(const Vec3& a) noexcept { return std::sqrt(dot(a, a)); }

// --- yüz adları: i-, i+, j-, j+, k-, k+ → 0…5 --------------------------------

inline std::size_t face_dir(int f) noexcept { return static_cast<std::size_t>(f / 2); }
inline bool face_max(int f) noexcept { return f % 2 == 1; }
inline const char* face_name(int f) noexcept {
    constexpr const char* names[6] = {"i-", "i+", "j-", "j+", "k-", "k+"};
    return names[f];
}
// Yüz düzlemindeki iki yön, artan harf sırasıyla (sözleşmedeki R sırası).
inline std::array<std::size_t, 2> face_tangents(std::size_t dir) noexcept {
    return dir == 0 ? std::array<std::size_t, 2>{1, 2}
                    : (dir == 1 ? std::array<std::size_t, 2>{0, 2}
                                : std::array<std::size_t, 2>{0, 1});
}

struct FaceRange {
    std::size_t block = 0;
    int face = 0;
    std::array<std::array<std::size_t, 2>, 2> range{};  // [lo, hi) hücre dizini
    std::size_t length(std::size_t t) const noexcept { return range[t][1] - range[t][0]; }
};

struct Interface {
    FaceRange a, b;
    std::array<int, 3> transform{};  // a'nın d+1 yönü → b'nin |transform[d]| yönü
    double rotation_deg = 0.0;
};

enum class PatchKind {
    kInletTotal,
    kOutletPressure,
    kFarField,
    kSlipWall,
    kSymmetry,
    kExternal,  // hayaletleri çağıran verir (üretilmiş çözüm sınaması)
};

struct PatchParams {
    double p0 = 0.0, T0 = 0.0;       // inlet_total
    double p = 0.0;                  // outlet_pressure, farfield
    double T = 0.0;                  // farfield; outlet_pressure'da geri akış sıcaklığı
    bool has_T = false;
    Vec3 u{};                        // farfield
    bool stagnant = false;           // farfield: durgun rezervuar kipi
};

struct Patch {
    std::string name;
    PatchKind kind = PatchKind::kSlipWall;
    FaceRange at;
    PatchParams params;
    // Akısı analitik [0, p* S, 0] olan (kütle geçirmeyen) yama mı.
    bool closed() const noexcept {
        return kind == PatchKind::kSlipWall || kind == PatchKind::kSymmetry;
    }
};

// Bir yönün yüzleri: birim normal (+d yönlü), alan ve enine çerçeve, SoA.
struct FaceSet {
    Index3 shape{};
    std::vector<double> nx, ny, nz, area, c, s;
    std::size_t index(std::size_t i, std::size_t j, std::size_t k) const noexcept {
        return (i * shape[1] + j) * shape[2] + k;
    }
};

struct BlockGeometry {
    std::string name;
    Index3 n{};
    Index3 stride{};  // DOLGULU hücre dizisinin adımları (kGhost katman)
    std::size_t cells = 0;
    std::size_t padded = 0;
    std::vector<double> nodes;  // (ni+1, nj+1, nk+1, 3)
    std::array<FaceSet, 3> face;
    std::vector<double> volume;
    double worst_closure = 0.0;  // maks |Σ S| / hücrenin en büyük yüz alanı

    BlockGeometry(std::string name_, const Index3& n_, const double* xyz)
        : name(std::move(name_)), n(n_) {
        if (n[0] < 1 || n[1] < 1 || n[2] < 1) {
            throw MeshError("blok/boyut", name + ": her yönde en az bir hücre olmalı");
        }
        cells = n[0] * n[1] * n[2];
        stride = {(n[1] + 2 * kGhost) * (n[2] + 2 * kGhost), n[2] + 2 * kGhost, 1};
        padded = (n[0] + 2 * kGhost) * stride[0];
        const std::size_t count = 3 * (n[0] + 1) * (n[1] + 1) * (n[2] + 1);
        nodes.assign(xyz, xyz + count);
        for (const double v : nodes) {
            if (!std::isfinite(v)) {
                throw MeshError("blok/dugum", name + ": sonlu olmayan düğüm koordinatı");
            }
        }
        for (std::size_t d = 0; d < 3; ++d) {
            build_faces(d);
        }
        build_volumes();
    }

    std::size_t cell(std::size_t i, std::size_t j, std::size_t k) const noexcept {
        return (i * n[1] + j) * n[2] + k;
    }
    // Hücre (i, j, k) → dolgulu dizin.
    std::size_t pad(std::size_t i, std::size_t j, std::size_t k) const noexcept {
        return (i + kGhost) * stride[0] + (j + kGhost) * stride[1] + (k + kGhost);
    }
    Vec3 node(const Index3& q) const noexcept {
        const span_checked<const double> x(nodes.data(), nodes.size());
        const std::size_t c = 3 * ((q[0] * (n[1] + 1) + q[1]) * (n[2] + 1) + q[2]);
        return {x[c], x[c + 1], x[c + 2]};
    }
    // d yüzü q'nun dört düğüm ortalaması, `origin`e göre.
    Vec3 face_center(std::size_t d, const Index3& q, const Vec3& origin) const noexcept {
        const std::size_t t1 = (d + 1) % 3;
        const std::size_t t2 = (d + 2) % 3;
        Vec3 s{0.0, 0.0, 0.0};
        for (std::size_t c = 0; c < 4; ++c) {
            Index3 r = q;
            r[t1] += c & 1u;
            r[t2] += c >> 1u;
            const Vec3 x = sub(node(r), origin);
            for (std::size_t m = 0; m < 3; ++m) {
                s[m] += 0.25 * x[m];
            }
        }
        return s;
    }
    // Hücrenin d yönündeki çizgi doğrultusu: karşılıklı yüz ortalarının farkı.
    Vec3 line_direction(std::size_t d, const Index3& c) const noexcept {
        Index3 up = c;
        ++up[d];
        const Vec3 origin = node(c);
        return sub(face_center(d, up, origin), face_center(d, c, origin));
    }
    Vec3 face_vector(std::size_t d, const Index3& q) const noexcept {
        const std::size_t t1 = (d + 1) % 3;
        const std::size_t t2 = (d + 2) % 3;
        Index3 b = q, c = q, e = q;
        ++b[t1];
        ++c[t1];
        ++c[t2];
        ++e[t2];
        const Vec3 s = cross(sub(node(c), node(q)), sub(node(e), node(b)));
        return {0.5 * s[0], 0.5 * s[1], 0.5 * s[2]};
    }
    // ê2'nin (y, z) bileşenleri (başlık notu).
    std::array<double, 2> cross_frame(std::size_t d, const Index3& q,
                                      const Vec3& normal) const noexcept {
        const auto unit = [](double y, double z) noexcept {
            const double len = std::sqrt(y * y + z * z);
            return len > 0.0 ? std::array<double, 2>{y / len, z / len}
                             : std::array<double, 2>{0.0, 0.0};
        };
        if (normal[1] * normal[1] + normal[2] * normal[2] > normal[0] * normal[0]) {
            return unit(normal[1], normal[2]);
        }
        const std::size_t t1 = (d + 1) % 3;
        const std::size_t t2 = (d + 2) % 3;
        Index3 b = q, c = q, e = q;
        ++b[t1];
        ++c[t1];
        ++c[t2];
        ++e[t2];
        const Vec3 origin = node(q);
        const Vec3 xb = sub(node(b), origin), xc = sub(node(c), origin), xe = sub(node(e), origin);
        const auto m1 = unit(xb[1] + xc[1] - xe[1], xb[2] + xc[2] - xe[2]);
        const auto m2 = unit(xe[1] + xc[1] - xb[1], xe[2] + xc[2] - xb[2]);
        const auto mid = unit(m1[0] + m2[0], m1[1] + m2[1]);
        // Yüz enine düzlemde bir doğruya çökmüşse (sıfır alan) herhangi biri.
        return mid[0] == 0.0 && mid[1] == 0.0 ? std::array<double, 2>{1.0, 0.0} : mid;
    }
    std::string label(const Index3& c) const {
        return name + " (i=" + std::to_string(c[0]) + ", j=" + std::to_string(c[1]) +
               ", k=" + std::to_string(c[2]) + ")";
    }

    // Hücrenin en büyük yüz alanı ve Σ S'nin boyu.
    std::pair<double, double> closure(const Index3& c) const noexcept {
        Vec3 sum{0.0, 0.0, 0.0};
        double largest = 0.0;
        for (std::size_t d = 0; d < 3; ++d) {
            Index3 up = c;
            ++up[d];
            const Vec3 lo = face_vector(d, c);
            const Vec3 hi = face_vector(d, up);
            for (std::size_t m = 0; m < 3; ++m) {
                sum[m] += hi[m] - lo[m];
            }
            largest = std::max(largest, std::max(norm(lo), norm(hi)));
        }
        return {largest, norm(sum)};
    }

private:
    void build_faces(std::size_t d) {
        FaceSet& f = face[d];
        f.shape = n;
        ++f.shape[d];
        const std::size_t count = f.shape[0] * f.shape[1] * f.shape[2];
        for (auto* v : {&f.nx, &f.ny, &f.nz, &f.area, &f.c, &f.s}) {
            v->assign(count, 0.0);
        }
        Index3 q{};
        for (q[0] = 0; q[0] < f.shape[0]; ++q[0]) {
            for (q[1] = 0; q[1] < f.shape[1]; ++q[1]) {
                for (q[2] = 0; q[2] < f.shape[2]; ++q[2]) {
                    const Vec3 s = face_vector(d, q);
                    const double a = norm(s);
                    const std::size_t c = f.index(q[0], q[1], q[2]);
                    f.area[c] = a;
                    if (a > 0.0) {
                        f.nx[c] = s[0] / a;
                        f.ny[c] = s[1] / a;
                        f.nz[c] = s[2] / a;
                        const auto e2 = cross_frame(d, q, {f.nx[c], f.ny[c], f.nz[c]});
                        f.c[c] = e2[0];
                        f.s[c] = e2[1];
                    }
                }
            }
        }
    }

    void build_volumes() {
        volume.assign(cells, 0.0);
        Index3 c{};
        for (c[0] = 0; c[0] < n[0]; ++c[0]) {
            for (c[1] = 0; c[1] < n[1]; ++c[1]) {
                for (c[2] = 0; c[2] < n[2]; ++c[2]) {
                    const Vec3 origin = node(c);
                    double v = 0.0;
                    for (std::size_t d = 0; d < 3; ++d) {
                        Index3 up = c;
                        ++up[d];
                        v += dot(face_center(d, up, origin), face_vector(d, up)) -
                             dot(face_center(d, c, origin), face_vector(d, c));
                    }
                    v /= 3.0;
                    if (!(v > 0.0)) {
                        throw MeshError("hucre/hacim",
                                        label(c) + ": hacim pozitif değil (" + std::to_string(v) +
                                            " m³); blok yönleri sağ elli olmalı");
                    }
                    const auto [largest, gap] = closure(c);
                    if (gap > kClosureTol * largest) {
                        throw MeshError("hucre/kapanis", label(c) + ": yüz vektörleri kapanmıyor");
                    }
                    worst_closure = std::max(worst_closure, gap / largest);
                    volume[cell(c[0], c[1], c[2])] = v;
                }
            }
        }
    }
};

// x ekseni çevresinde dönüş: (y, z) → (c y − s z, s y + c z).
struct AxialRotation {
    double c = 1.0;
    double s = 0.0;
    static AxialRotation from_degrees(double deg) noexcept {
        if (deg == 0.0) {
            return {};
        }
        const double rad = deg * (3.14159265358979323846 / 180.0);
        return {std::cos(rad), std::sin(rad)};
    }
    AxialRotation inverse() const noexcept { return {c, -s}; }
    Vec3 apply(const Vec3& v) const noexcept {
        return {v[0], c * v[1] - s * v[2], s * v[1] + c * v[2]};
    }
};

// Arayüzün bir yönü: `from` (verici) hücreleri → `to` (alıcı) hayaletleri,
// dolgulu dizinler; önce 1. katmanın, sonra 2. katmanın bütün hücreleri.
struct GhostLink {
    std::size_t receiver = 0;
    std::size_t donor = 0;
    AxialRotation rotation;  // verici hızını alıcının çerçevesine taşır
    std::size_t layer_size = 0;
    std::vector<std::size_t> to, from;
};

// Yamanın yüz hücreleri: iç hücreler, hayaletler ve yüz dizini.
struct PatchCells {
    std::size_t dir = 0;
    bool max_side = false;
    std::vector<std::size_t> inner[kGhost];  // derinlik 0, 1 (dolgulu)
    std::vector<std::size_t> ghost[kGhost];
    std::vector<std::size_t> face;           // FaceSet dizini
    std::vector<std::size_t> slot;           // yüz düzlemindeki sıra
};

class Mesh {
public:
    Mesh(std::vector<BlockGeometry> blocks, std::vector<Interface> interfaces,
         std::vector<Patch> patches)
        : blocks_(std::move(blocks)),
          interfaces_(std::move(interfaces)),
          patches_(std::move(patches)) {
        if (blocks_.empty()) {
            throw MeshError("ag/bos", "en az bir blok olmalı");
        }
        offsets_.push_back(0);
        for (const BlockGeometry& b : blocks_) {
            offsets_.push_back(offsets_.back() + b.cells);
        }
        measure();
        std::vector<std::vector<std::uint8_t>> cover(6 * blocks_.size());
        for (std::size_t b = 0; b < blocks_.size(); ++b) {
            for (int f = 0; f < 6; ++f) {
                cover[6 * b + static_cast<std::size_t>(f)].assign(plane_size(b, f), 0);
            }
        }
        for (std::size_t q = 0; q < interfaces_.size(); ++q) {
            const std::string who = "arayüz " + std::to_string(q);
            check_range(interfaces_[q].a, who + ".a");
            check_range(interfaces_[q].b, who + ".b");
            add_interface(interfaces_[q], who);
            mark(interfaces_[q].a, who + ".a", cover);
            mark(interfaces_[q].b, who + ".b", cover);
        }
        closed_.resize(6 * blocks_.size());
        for (const Patch& p : patches_) {
            const std::string who = "yama '" + p.name + "'";
            check_range(p.at, who);
            mark(p.at, who, cover);
            add_patch(p, who);
        }
        for (std::size_t b = 0; b < blocks_.size(); ++b) {
            for (int f = 0; f < 6; ++f) {
                for (const std::uint8_t c : cover[6 * b + static_cast<std::size_t>(f)]) {
                    if (c == 0) {
                        throw MeshError("kaplama/bosluk", side_label(b, f) +
                                                              ": hiçbir arayüze ya da yamaya ait "
                                                              "olmayan yüz hücresi var");
                    }
                }
            }
        }
        check_degenerate_faces();
    }

    const std::vector<BlockGeometry>& blocks() const noexcept { return blocks_; }
    const std::vector<Interface>& interfaces() const noexcept { return interfaces_; }
    const std::vector<Patch>& patches() const noexcept { return patches_; }
    const std::vector<GhostLink>& links() const noexcept { return links_; }
    const std::vector<PatchCells>& patch_cells() const noexcept { return patch_cells_; }
    std::size_t offset(std::size_t b) const noexcept { return offsets_[b]; }
    std::size_t cells() const noexcept { return offsets_.back(); }
    double extent() const noexcept { return extent_; }
    double worst_closure() const noexcept { return worst_closure_; }
    double worst_node_gap() const noexcept { return worst_gap_; }
    // (blok, yüz) düzlemindeki kütle geçirmeyen hücreler; boşsa hiç yok.
    const std::vector<std::uint8_t>& closed(std::size_t b, int f) const noexcept {
        return closed_[6 * b + static_cast<std::size_t>(f)];
    }
    std::size_t plane_size(std::size_t b, int f) const noexcept {
        const auto t = face_tangents(face_dir(f));
        return blocks_[b].n[t[0]] * blocks_[b].n[t[1]];
    }

private:
    std::string side_label(std::size_t b, int f) const {
        return "blok '" + blocks_[b].name + "' " + face_name(f);
    }

    void measure() {
        Vec3 lo = blocks_[0].node({0, 0, 0});
        Vec3 hi = lo;
        for (const BlockGeometry& b : blocks_) {
            for (std::size_t q = 0; q < b.nodes.size(); q += 3) {
                for (std::size_t m = 0; m < 3; ++m) {
                    lo[m] = std::min(lo[m], b.nodes[q + m]);
                    hi[m] = std::max(hi[m], b.nodes[q + m]);
                }
            }
            worst_closure_ = std::max(worst_closure_, b.worst_closure);
        }
        extent_ = norm(sub(hi, lo));
    }

    void check_range(const FaceRange& r, const std::string& who) const {
        if (r.block >= blocks_.size() || r.face < 0 || r.face > 5) {
            throw MeshError("topoloji/blok", who + ": blok ya da yüz numarası geçersiz");
        }
        const auto t = face_tangents(face_dir(r.face));
        for (std::size_t q = 0; q < 2; ++q) {
            if (r.range[q][0] >= r.range[q][1] || r.range[q][1] > blocks_[r.block].n[t[q]]) {
                throw MeshError("topoloji/aralik",
                                who + ": yüz aralığı boş ya da blok dışında (" +
                                    side_label(r.block, r.face) + ")");
            }
        }
    }

    void mark(const FaceRange& r, const std::string& who,
              std::vector<std::vector<std::uint8_t>>& cover) const {
        const auto t = face_tangents(face_dir(r.face));
        auto& plane = cover[6 * r.block + static_cast<std::size_t>(r.face)];
        const std::size_t width = blocks_[r.block].n[t[1]];
        for (std::size_t p = r.range[0][0]; p < r.range[0][1]; ++p) {
            for (std::size_t q = r.range[1][0]; q < r.range[1][1]; ++q) {
                if (plane[p * width + q]++ != 0) {
                    throw MeshError("kaplama/cift", who + ": " + side_label(r.block, r.face) +
                                                        " yüz hücresi birden çok kez kapsanıyor");
                }
            }
        }
    }

    // a'nın yüz düzlemindeki (p, q) noktasının b'deki karşılığı. `span` hücrede
    // 1, düğümde 0: ters yönde son dizin hi − span'dır.
    static std::array<std::size_t, 2> partner(const FaceRange& a, const FaceRange& b,
                                              const std::array<int, 3>& transform, std::size_t p,
                                              std::size_t q, std::size_t span) noexcept {
        const auto ta = face_tangents(face_dir(a.face));
        const auto tb = face_tangents(face_dir(b.face));
        const std::size_t off[2] = {p - a.range[0][0], q - a.range[1][0]};
        std::array<std::size_t, 2> out{};
        for (std::size_t s = 0; s < 2; ++s) {
            const int m = transform[ta[s]];
            const std::size_t slot = static_cast<std::size_t>(std::abs(m) - 1) == tb[0] ? 0 : 1;
            out[slot] = m > 0 ? b.range[slot][0] + off[s] : b.range[slot][1] - span - off[s];
        }
        return out;
    }

    static Index3 place(std::size_t dir, std::size_t normal, std::size_t p,
                        std::size_t q) noexcept {
        const auto t = face_tangents(dir);
        Index3 c{};
        c[dir] = normal;
        c[t[0]] = p;
        c[t[1]] = q;
        return c;
    }

    // Yüzün iç hücresi (derinlik g) ve hayaleti (katman g), dolgulu dizin.
    std::size_t inner_index(const FaceRange& r, std::size_t p, std::size_t q,
                            std::size_t g) const noexcept {
        const BlockGeometry& b = blocks_[r.block];
        const std::size_t d = face_dir(r.face);
        const Index3 c = place(d, face_max(r.face) ? b.n[d] - 1 - g : g, p, q);
        return b.pad(c[0], c[1], c[2]);
    }
    std::size_t ghost_index(const FaceRange& r, std::size_t p, std::size_t q,
                            std::size_t g) const noexcept {
        const BlockGeometry& b = blocks_[r.block];
        const std::size_t d = face_dir(r.face);
        const Index3 c = place(d, face_max(r.face) ? b.n[d] - 1 : 0, p, q);
        const std::size_t base = b.pad(c[0], c[1], c[2]);
        return face_max(r.face) ? base + (g + 1) * b.stride[d] : base - (g + 1) * b.stride[d];
    }

    GhostLink make_link(const FaceRange& recv, const FaceRange& give,
                        const std::array<int, 3>& transform, const AxialRotation& rot) const {
        GhostLink k;
        k.receiver = recv.block;
        k.donor = give.block;
        k.rotation = rot;
        k.layer_size = recv.length(0) * recv.length(1);
        for (std::size_t g = 0; g < kGhost; ++g) {
            for (std::size_t p = recv.range[0][0]; p < recv.range[0][1]; ++p) {
                for (std::size_t q = recv.range[1][0]; q < recv.range[1][1]; ++q) {
                    const auto m = partner(recv, give, transform, p, q, 1);
                    k.to.push_back(ghost_index(recv, p, q, g));
                    k.from.push_back(inner_index(give, m[0], m[1], g));
                }
            }
        }
        return k;
    }

    void add_interface(const Interface& f, const std::string& who) {
        std::array<bool, 3> seen{};
        std::array<int, 3> inverse{};
        for (std::size_t d = 0; d < 3; ++d) {
            const int m = std::abs(f.transform[d]);
            if (m < 1 || m > 3 || seen[static_cast<std::size_t>(m - 1)]) {
                throw MeshError("arayuz/transform", who + ": transform ±1, ±2, ±3'ün bir "
                                                          "sıralaması olmalı");
            }
            seen[static_cast<std::size_t>(m - 1)] = true;
            inverse[static_cast<std::size_t>(m - 1)] =
                f.transform[d] > 0 ? static_cast<int>(d) + 1 : -static_cast<int>(d) - 1;
        }
        const std::size_t da = face_dir(f.a.face);
        const std::size_t db = face_dir(f.b.face);
        const int want = (face_max(f.a.face) != face_max(f.b.face) ? 1 : -1) *
                         (static_cast<int>(db) + 1);
        if (f.transform[da] != want) {
            throw MeshError("arayuz/transform",
                            who + ": transform yüzlerin normal yönleriyle bağdaşmıyor (" +
                                face_name(f.a.face) + " ↔ " + face_name(f.b.face) + ")");
        }
        const auto ta = face_tangents(da);
        const auto tb = face_tangents(db);
        for (std::size_t s = 0; s < 2; ++s) {
            const std::size_t m = static_cast<std::size_t>(std::abs(f.transform[ta[s]]) - 1);
            if (f.a.length(s) != f.b.length(m == tb[0] ? 0 : 1)) {
                throw MeshError("arayuz/boyut", who + ": iki yanın hücre sayısı farklı");
            }
        }
        if (blocks_[f.a.block].n[da] < kGhost || blocks_[f.b.block].n[db] < kGhost) {
            throw MeshError("arayuz/kalinlik",
                            who + ": arayüze dik yönde en az iki hücre gerekir (iki hayalet "
                                  "katman)");
        }
        if (!std::isfinite(f.rotation_deg)) {
            throw MeshError("arayuz/donus", who + ": rotation_deg sonlu olmalı");
        }
        const AxialRotation rot = AxialRotation::from_degrees(f.rotation_deg);
        const BlockGeometry& ba = blocks_[f.a.block];
        const BlockGeometry& bb = blocks_[f.b.block];
        for (std::size_t p = f.a.range[0][0]; p <= f.a.range[0][1]; ++p) {
            for (std::size_t q = f.a.range[1][0]; q <= f.a.range[1][1]; ++q) {
                const auto m = partner(f.a, f.b, f.transform, p, q, 0);
                const Vec3 xa =
                    ba.node(place(da, face_max(f.a.face) ? ba.n[da] : 0, p, q));
                const Vec3 xb =
                    bb.node(place(db, face_max(f.b.face) ? bb.n[db] : 0, m[0], m[1]));
                worst_gap_ = std::max(worst_gap_, norm(sub(rot.apply(xa), xb)) / extent_);
            }
        }
        if (worst_gap_ > kNodeMatchTol) {
            throw MeshError("arayuz/dugum",
                            who + ": düğümler çakışmıyor (en büyük fark " +
                                std::to_string(worst_gap_ * extent_) + " m)");
        }
        links_.push_back(make_link(f.a, f.b, f.transform, rot.inverse()));
        links_.push_back(make_link(f.b, f.a, inverse, rot));
    }

    void add_patch(const Patch& p, const std::string& who) {
        const BlockGeometry& b = blocks_[p.at.block];
        const std::size_t d = face_dir(p.at.face);
        const auto t = face_tangents(d);
        if (p.closed() && b.n[d] < kGhost) {
            throw MeshError("yama/kalinlik",
                            who + ": yansımalı sınıra dik yönde en az iki hücre gerekir");
        }
        PatchCells pc;
        pc.dir = d;
        pc.max_side = face_max(p.at.face);
        auto& closed = closed_[6 * p.at.block + static_cast<std::size_t>(p.at.face)];
        if (p.closed() && closed.empty()) {
            closed.assign(plane_size(p.at.block, p.at.face), 0);
        }
        for (std::size_t u = p.at.range[0][0]; u < p.at.range[0][1]; ++u) {
            for (std::size_t v = p.at.range[1][0]; v < p.at.range[1][1]; ++v) {
                for (std::size_t g = 0; g < kGhost; ++g) {
                    // Tek hücre kalınlığında derinlik 1 yalnız yansımada okunur.
                    pc.inner[g].push_back(inner_index(p.at, u, v, b.n[d] < kGhost ? 0 : g));
                    pc.ghost[g].push_back(ghost_index(p.at, u, v, g));
                }
                const Index3 q = place(d, pc.max_side ? b.n[d] : 0, u, v);
                pc.face.push_back(b.face[d].index(q[0], q[1], q[2]));
                const std::size_t slot = u * b.n[t[1]] + v;
                pc.slot.push_back(slot);
                if (p.closed()) {
                    closed[slot] = 1;
                }
            }
        }
        patch_cells_.push_back(std::move(pc));
    }

    // Sıfır alanlı yüz yalnız simetri yamasında; normali çizgi doğrultusundan.
    void check_degenerate_faces() {
        for (std::size_t bi = 0; bi < blocks_.size(); ++bi) {
            BlockGeometry& b = blocks_[bi];
            for (std::size_t d = 0; d < 3; ++d) {
                FaceSet& f = b.face[d];
                Index3 q{};
                for (q[0] = 0; q[0] < f.shape[0]; ++q[0]) {
                    for (q[1] = 0; q[1] < f.shape[1]; ++q[1]) {
                        for (q[2] = 0; q[2] < f.shape[2]; ++q[2]) {
                            const std::size_t c = f.index(q[0], q[1], q[2]);
                            if (f.area[c] > kClosureTol * extent_ * extent_) {
                                continue;  // hiçbir yüz ağ kutusunun karesini aşamaz
                            }
                            Index3 owner = q;
                            owner[d] = std::min(q[d], b.n[d] - 1);
                            if (f.area[c] > kClosureTol * b.closure(owner).first) {
                                continue;
                            }
                            if (!on_symmetry(bi, d, q)) {
                                throw MeshError("yuz/alan",
                                                b.label(owner) + ": sıfır alanlı yüz yalnız "
                                                                 "'symmetry' yamasında olabilir");
                            }
                            const Vec3 e = b.line_direction(d, owner);
                            const double len = norm(e);
                            f.area[c] = 0.0;
                            f.nx[c] = e[0] / len;
                            f.ny[c] = e[1] / len;
                            f.nz[c] = e[2] / len;
                            const auto e2 = b.cross_frame(d, q, {f.nx[c], f.ny[c], f.nz[c]});
                            f.c[c] = e2[0];
                            f.s[c] = e2[1];
                        }
                    }
                }
            }
        }
    }

    bool on_symmetry(std::size_t bi, std::size_t d, const Index3& q) const noexcept {
        if (q[d] != 0 && q[d] != blocks_[bi].n[d]) {
            return false;
        }
        const int f = 2 * static_cast<int>(d) + (q[d] == 0 ? 0 : 1);
        const auto t = face_tangents(d);
        for (const Patch& p : patches_) {
            if (p.kind == PatchKind::kSymmetry && p.at.block == bi && p.at.face == f &&
                q[t[0]] >= p.at.range[0][0] && q[t[0]] < p.at.range[0][1] &&
                q[t[1]] >= p.at.range[1][0] && q[t[1]] < p.at.range[1][1]) {
                return true;
            }
        }
        return false;
    }

    std::vector<BlockGeometry> blocks_;
    std::vector<Interface> interfaces_;
    std::vector<Patch> patches_;
    std::vector<std::size_t> offsets_;
    std::vector<GhostLink> links_;
    std::vector<PatchCells> patch_cells_;
    std::vector<std::vector<std::uint8_t>> closed_;
    double extent_ = 0.0;
    double worst_closure_ = 0.0;
    double worst_gap_ = 0.0;
};

}  // namespace hrma::native::e3
