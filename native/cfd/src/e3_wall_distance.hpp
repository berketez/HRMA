// e3_wall_distance.hpp — hücre merkezinden en yakın kaymaz duvara TAM mesafe.
//
// Duvar yüzü, dört düğümünün ortalamasından dört üçgene bölünür (tek köşegenle
// bölmek düzlem dışı yüzde sonucu dizin yönüne bağlar; blok bölme testi bunu
// yakaladı). Mesafe bütün blokların bütün duvar üçgenleri üstünden en küçüktür,
// yani blok sınırı tanımaz. Dönük periyodik arayüz varsa duvarın iki yana (±θ)
// döndürülmüş kopyası da aranır: dilimin en yakın duvarı komşu dilimde
// olabilir. Ayna (simetri) düzleminin öteki yanındaki duvar ek olarak
// aranmaz: aynı yandaki bir nokta için görüntü hiçbir zaman daha yakın değildir.
//
// NOKTA–ÜÇGEN: izdüşüm üçgenin içindeyse düzlem mesafesi, değilse üç kenar
// parçasının en küçüğü (parça üstünde t ∈ [0, 1] kelepçesi; wall_distance.hpp
// ile aynı tanım). Bekçi: test_n3_sa.py, kaba kuvvetli NumPy karşılığı.
//
// HIZ: üçgenler kutu ağacında (en uzun eksende ortancadan bölme) tutulur;
// arama en iyi mesafeyle budanır, sonucu değiştirmez.
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <limits>
#include <vector>

#include "e3_metrics.hpp"
#include "fpe.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::e3 {

using Triangle = std::array<Vec3, 3>;

inline double segment_distance2(const Vec3& p, const Vec3& a, const Vec3& b) noexcept {
    const Vec3 e = sub(b, a);
    const Vec3 q = sub(p, a);
    const double l2 = dot(e, e);
    double t = l2 > 0.0 ? dot(q, e) / l2 : 0.0;  // çökmüş kenar: uç nokta
    t = t < 0.0 ? 0.0 : (t > 1.0 ? 1.0 : t);
    const Vec3 d{q[0] - t * e[0], q[1] - t * e[1], q[2] - t * e[2]};
    return dot(d, d);
}

inline double triangle_distance2(const Vec3& p, const Triangle& t) noexcept {
    const Vec3 n = cross(sub(t[1], t[0]), sub(t[2], t[0]));
    const double n2 = dot(n, n);
    if (n2 > 0.0) {
        bool inside = true;
        for (std::size_t m = 0; m < 3; ++m) {
            const Vec3& a = t[m];
            const Vec3& b = t[(m + 1) % 3];
            inside = inside && dot(cross(sub(b, a), sub(p, a)), n) >= 0.0;
        }
        if (inside) {
            const double h = dot(sub(p, t[0]), n);
            return h * h / n2;
        }
    }
    return std::min(segment_distance2(p, t[0], t[1]),
                    std::min(segment_distance2(p, t[1], t[2]), segment_distance2(p, t[2], t[0])));
}

class WallTree {
public:
    explicit WallTree(std::vector<Triangle> tris) : tris_(std::move(tris)) {
        if (!tris_.empty()) {
            build(0, tris_.size());
        }
    }
    bool empty() const noexcept { return tris_.empty(); }
    std::size_t size() const noexcept { return tris_.size(); }

    double distance(const Vec3& p) const noexcept {
        double best = std::numeric_limits<double>::max();
        std::size_t stack[64];
        std::size_t top = 0;
        stack[top++] = 0;
        while (top > 0) {
            const Node& n = nodes_[stack[--top]];
            if (box_distance2(n, p) >= best) {
                continue;
            }
            if (n.count > 0) {
                for (std::size_t q = n.first; q < n.first + n.count; ++q) {
                    best = std::min(best, triangle_distance2(p, tris_[q]));
                }
                continue;
            }
            // Yakın çocuk son itilir (önce açılır).
            std::size_t near = n.left, far = n.right;
            if (box_distance2(nodes_[far], p) < box_distance2(nodes_[near], p)) {
                std::swap(near, far);
            }
            stack[top++] = far;
            stack[top++] = near;
        }
        return std::sqrt(best);
    }

private:
    static constexpr std::size_t kLeaf = 4;
    struct Node {
        Vec3 lo, hi;
        std::size_t left = 0, right = 0, first = 0, count = 0;
    };
    static double box_distance2(const Node& n, const Vec3& p) noexcept {
        double s = 0.0;
        for (std::size_t m = 0; m < 3; ++m) {
            const double d = p[m] < n.lo[m] ? n.lo[m] - p[m] : (p[m] > n.hi[m] ? p[m] - n.hi[m] : 0.0);
            s += d * d;
        }
        return s;
    }
    std::size_t build(std::size_t first, std::size_t last) {
        Node n;
        n.lo = n.hi = tris_[first][0];
        Vec3 clo = centre(tris_[first]), chi = clo;
        for (std::size_t q = first; q < last; ++q) {
            const Vec3 c = centre(tris_[q]);
            for (std::size_t m = 0; m < 3; ++m) {
                for (const Vec3& v : tris_[q]) {
                    n.lo[m] = std::min(n.lo[m], v[m]);
                    n.hi[m] = std::max(n.hi[m], v[m]);
                }
                clo[m] = std::min(clo[m], c[m]);
                chi[m] = std::max(chi[m], c[m]);
            }
        }
        const std::size_t id = nodes_.size();
        nodes_.push_back(n);
        if (last - first <= kLeaf) {
            nodes_[id].first = first;
            nodes_[id].count = last - first;
            return id;
        }
        std::size_t axis = 0;
        for (std::size_t m = 1; m < 3; ++m) {
            axis = chi[m] - clo[m] > chi[axis] - clo[axis] ? m : axis;
        }
        const std::size_t mid = first + (last - first) / 2;
        const auto at = [&](std::size_t q) {
            return tris_.begin() + static_cast<std::ptrdiff_t>(q);
        };
        std::nth_element(at(first), at(mid), at(last), [&](const Triangle& a, const Triangle& b) {
            return centre(a)[axis] < centre(b)[axis];
        });
        const std::size_t l = build(first, mid);
        const std::size_t r = build(mid, last);
        nodes_[id].left = l;
        nodes_[id].right = r;
        return id;
    }
    static Vec3 centre(const Triangle& t) noexcept {
        return {(t[0][0] + t[1][0] + t[2][0]) / 3.0, (t[0][1] + t[1][1] + t[2][1]) / 3.0,
                (t[0][2] + t[1][2] + t[2][2]) / 3.0};
    }

    std::vector<Triangle> tris_;
    std::vector<Node> nodes_;
};

// Kaymaz duvar yamalarının üçgenleri (`is_wall[q]`: q. yama kaymaz duvar mı).
inline std::vector<Triangle> wall_triangles(const Mesh& mesh, const std::vector<char>& is_wall) {
    std::vector<Triangle> out;
    for (std::size_t q = 0; q < mesh.patches().size(); ++q) {
        if (is_wall[q] == 0) {
            continue;
        }
        const FaceRange& r = mesh.patches()[q].at;
        const BlockGeometry& g = mesh.blocks()[r.block];
        const std::size_t d = face_dir(r.face);
        const auto t = face_tangents(d);
        for (std::size_t u = r.range[0][0]; u < r.range[0][1]; ++u) {
            for (std::size_t v = r.range[1][0]; v < r.range[1][1]; ++v) {
                Index3 a{};
                a[d] = face_max(r.face) ? g.n[d] : 0;
                a[t[0]] = u;
                a[t[1]] = v;
                Index3 b = a, c = a, e = a;
                ++b[t[0]];
                ++c[t[0]];
                ++c[t[1]];
                ++e[t[1]];
                const Vec3 corner[4] = {g.node(a), g.node(b), g.node(c), g.node(e)};
                Vec3 mid{0.0, 0.0, 0.0};
                for (std::size_t m = 0; m < 3; ++m) {
                    // Köşegen çiftleri: toplam sırası dizin dönüşünden etkilenmez.
                    mid[m] = 0.25 * ((corner[0][m] + corner[2][m]) + (corner[1][m] + corner[3][m]));
                }
                for (std::size_t m = 0; m < 4; ++m) {
                    out.push_back({corner[m], corner[(m + 1) % 4], mid});
                }
            }
        }
    }
    const std::size_t own = out.size();
    for (const Interface& f : mesh.interfaces()) {
        if (f.rotation_deg == 0.0) {
            continue;
        }
        const AxialRotation fwd = AxialRotation::from_degrees(f.rotation_deg);
        for (const AxialRotation& rot : {fwd, fwd.inverse()}) {
            for (std::size_t q = 0; q < own; ++q) {
                out.push_back({rot.apply(out[q][0]), rot.apply(out[q][1]), rot.apply(out[q][2])});
            }
        }
        break;  // tek dilim açısı: bütün periyodik yüzler aynı dönüştür
    }
    return out;
}

}  // namespace hrma::native::e3
