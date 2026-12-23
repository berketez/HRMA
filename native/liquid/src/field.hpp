// field.hpp — hayalet katmanlı ızgara düzeni ve sınır denetimli alan dizisi.
//
// Eksen sırası (x, y, z); y HER ZAMAN tankın eksenidir (düşey). x en hızlı
// değişen dizindir. Düzlemsel ve eksenel simetrik koşularda nz = 1 ve üçüncü
// yönde hayalet katman YOKTUR (dim = 2). Bütün alanlar (hücre ve yüzey) aynı
// adımı paylaşır: d yönündeki yüzey `id`, `id - stride[d]` ile `id`
// hücrelerinin arasındadır.
#pragma once

#include <array>
#include <cstddef>
#include <vector>

#include "fpe.hpp"
#include "span_checked.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::liquid {

constexpr int kGhost = 3;  // yükseklik işlevi (7 hücrelik sütun) 3 katman ister

struct Layout {
    int dim = 2;
    std::array<int, 3> n{1, 1, 1};
    std::array<int, 3> g{kGhost, kGhost, 0};
    std::array<std::size_t, 3> stride{1, 1, 1};
    std::array<double, 3> dx{1.0, 1.0, 1.0};
    std::size_t size = 0;

    void build(int nx, int ny, int nz, const std::array<double, 3>& spacing) {
        n = {nx, ny, nz};
        dim = nz > 1 ? 3 : 2;
        g = {kGhost, kGhost, dim == 3 ? kGhost : 0};
        dx = spacing;
        const std::size_t sx = static_cast<std::size_t>(nx + 2 * g[0] + 1);
        const std::size_t sy = static_cast<std::size_t>(ny + 2 * g[1] + 1);
        const std::size_t sz =
            dim == 3 ? static_cast<std::size_t>(nz + 2 * g[2] + 1) : 1;
        stride = {1, sx, sx * sy};
        size = sx * sy * sz;
    }
    std::size_t id(int i, int j, int k) const noexcept {
        return static_cast<std::size_t>(i + g[0]) +
               static_cast<std::size_t>(j + g[1]) * stride[1] +
               static_cast<std::size_t>(k + g[2]) * stride[2];
    }
};

template <class T>
class Field {
public:
    Field() = default;
    explicit Field(std::size_t n, T v = T()) : data_(n, v) {}
    void assign(std::size_t n, T v) { data_.assign(n, v); }
    std::size_t size() const noexcept { return data_.size(); }
    T& operator[](std::size_t i) noexcept {
        return span_checked<T>(data_.data(), data_.size())[i];
    }
    const T& operator[](std::size_t i) const noexcept {
        return span_checked<const T>(data_.data(), data_.size())[i];
    }
    T* raw() noexcept { return data_.data(); }

private:
    std::vector<T> data_;
};

}  // namespace hrma::native::liquid
