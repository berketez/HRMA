// axisym_view.hpp — 2B eksenel simetrik alan ve ızgara görünümleri (EULER).
//
// YERLEŞİM (native/cfd/SOZLESME.md; hepsi float64, C-bitişik):
//   * Alan U[4][ni][nj] (SoA): ρ, ρu_z, ρu_r, ρE. İlkel W aynı yerleşimde:
//     ρ, u_z, u_r, p. Hücre dizini i*nj + j; i = 0 giriş, i = ni−1 çıkış,
//     j = 0 eksen, j = nj−1 duvar.
//   * Metrikler Python AxisymGrid alanlarıyla BİREBİR aynı diziler:
//     Z, R (ni+1, nj+1); volume, area_planar, z_centers, r_centers (ni, nj);
//     face_i (ni+1, nj, 2) +i yönlü, face_j (ni, nj+1, 2) +j yönlü. Yüzey
//     vektörleri (S_z, S_r) 2π çarpanını İÇERİR.
//
// Görünümler SAHİP DEĞİLDİR: gösterdikleri bellek çağıranındır. Euler
// çekirdeği Z, R, z_centers, r_centers'ı kullanmaz (null olabilir); öteki
// çekirdekler (viskoz, duvar mesafesi) aynı görünümü doldurarak kullanır.
//
// Debug'da satır ve sütun dizini AYRI denetlenir (span_checked): (i, nj)
// erişimi bir sonraki satıra düşüp ASan'dan kaçamaz.
#pragma once

#include <array>
#include <cstddef>

#include "fpe.hpp"
#include "span_checked.hpp"

// Yüz başına çağrılan akı işlevleri: derleyici bunları satır içine almazsa
// şerit döngüsü vektörleşmez (ÖLÇÜLDÜ, Apple clang 21 fast: "call instruction
// cannot be vectorized").
#if defined(_MSC_VER) && !defined(__clang__)
#define HRMA_FORCE_INLINE __forceinline
#else
#define HRMA_FORCE_INLINE inline __attribute__((always_inline))
#endif

HRMA_FENV_ACCESS_FILE

namespace hrma::native::axisym {

constexpr std::size_t kNumVars = 4;

// Korunumlu / ilkel değişken dizinleri (Python kâhininin son ekseniyle aynı).
constexpr std::size_t kRho = 0;
constexpr std::size_t kMomZ = 1, kUz = 1;
constexpr std::size_t kMomR = 2, kUr = 2;
constexpr std::size_t kEnergy = 3, kP = 3;

// (rows, cols) satır-öncelikli görünüm.
template <class T>
class Grid2 {
public:
    constexpr Grid2() noexcept = default;
    constexpr Grid2(T* data, std::size_t rows, std::size_t cols) noexcept
        : data_(data), rows_(rows), cols_(cols) {}

    constexpr T* data() const noexcept { return data_; }
    constexpr std::size_t rows() const noexcept { return rows_; }
    constexpr std::size_t cols() const noexcept { return cols_; }
    constexpr std::size_t size() const noexcept { return rows_ * cols_; }

    // i'inci satır (debug'da i < rows, sonra j < cols denetlenir).
    span_checked<T> row(std::size_t i) const noexcept {
        return span_checked<T>(data_, rows_ * cols_).subspan(i * cols_, cols_);
    }

    T& operator()(std::size_t i, std::size_t j) const noexcept { return row(i)[j]; }

private:
    T* data_ = nullptr;
    std::size_t rows_ = 0;
    std::size_t cols_ = 0;
};

// Dört değişkenli SoA alan: değişken v'nin görünümü field[v].
template <class T>
using Field = std::array<Grid2<T>, kNumVars>;

template <class T>
inline Field<T> make_field(T* data, std::size_t rows, std::size_t cols) noexcept {
    const std::size_t n = rows * cols;
    return Field<T>{Grid2<T>(data, rows, cols), Grid2<T>(data + n, rows, cols),
                    Grid2<T>(data + 2 * n, rows, cols),
                    Grid2<T>(data + 3 * n, rows, cols)};
}

// Python AxisymGrid'inin salt okunur görünümü. Yüz vektörleri (…, 2)
// bitişiktir: satır i, sütun 2j → S_z, 2j + 1 → S_r.
struct AxisymMeshView {
    std::size_t ni = 0;
    std::size_t nj = 0;
    Grid2<const double> face_i;       // (ni+1, 2·nj)
    Grid2<const double> face_j;       // (ni, 2·(nj+1))
    Grid2<const double> volume;       // (ni, nj)
    Grid2<const double> area_planar;  // (ni, nj)
    Grid2<const double> Z;            // (ni+1, nj+1) — isteğe bağlı
    Grid2<const double> R;            // (ni+1, nj+1) — isteğe bağlı
    Grid2<const double> z_centers;    // (ni, nj)     — isteğe bağlı
    Grid2<const double> r_centers;    // (ni, nj)     — isteğe bağlı
};

inline AxisymMeshView make_mesh_view(std::size_t ni, std::size_t nj, const double* face_i,
                                     const double* face_j, const double* volume,
                                     const double* area_planar) noexcept {
    AxisymMeshView m;
    m.ni = ni;
    m.nj = nj;
    m.face_i = Grid2<const double>(face_i, ni + 1, 2 * nj);
    m.face_j = Grid2<const double>(face_j, ni, 2 * (nj + 1));
    m.volume = Grid2<const double>(volume, ni, nj);
    m.area_planar = Grid2<const double>(area_planar, ni, nj);
    return m;
}

}  // namespace hrma::native::axisym
