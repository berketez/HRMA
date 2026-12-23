// state.hpp — çözücü durumu: SoA korunumlu/ilkel diziler (N-0a).
//
// Boyut şablonu sözleşmesi (T-2 v4, hakem U1): akı, rekonstrüksiyon, sınır
// koşulu, kalıntı, zaman adımı ve sürücü 'template<int NDIM>' başlıklarda
// TEK KEZ yazılır; NDIM ∈ {2, 3}. 2B kartları NDIM=2'yi örnekler, 3B
// örneklemeleri N3-2 ve C-5'tedir.
//
// Yerleşim (SoA, değişken-önce): değişken v'nin hücre i değeri
//     data[v * num_cells + i]
// Korunumlu değişkenler: rho, rho*u_0 .. rho*u_{NDIM-1}, rho*E
// İlkel değişkenler   : rho, u_0 .. u_{NDIM-1}, p
// Değişken sayısı kNumVars = NDIM + 2.
//
// NumPy ile değiş tokuş — KOPYA SAYISI (beyan; N-0a 2. tur düzeltmesi):
//   * C++ SINIRINDA tek kopya: NumPy (kNumVars, num_cells) float64
//     C-bitişik dizi bu yerleşimle bayt bayt aynıdır; giriş load_cons() ile
//     bir memcpy, çıkış store_cons() ile bir memcpy.
//   * UÇTAN UCA (HRMA yerleşiminden) İKİ kopya: HRMA Python çözücüsünün
//     durumu (ni, nj, kNumVars) hücre-önce (AoS) yerleşimdedir (okuma turu
//     CFD-5, 5 Eki). Python tarafında önce bir transpoz kopyası
//     (kNumVars, ni*nj) üretilir, sonra load_cons memcpy'si gelir; dönüşte
//     tersi. Ölçülen maliyet docs/scofield/raw/OH/A4c/cpp-iskelet/rapor.md
//     ("Kopya beyanı") — tek geçişli AoS toplama, sınırı tasarlayan sürücü
//     kartına (N-7) ölçümle birlikte devredildi.
//   Kopyasız görünüm seçilmedi: çekirdek ömrü boyunca NumPy dizisinin
//   yeniden boyutlanmaması / serbest bırakılmaması ve hizalama garantisi
//   ayrıca sözleşme isterdi.
//
// Çalışma dizileri: kurulumda num_work adet num_cells uzunluğunda dizi
// ayrılır; çekirdekler sıcak döngüde bellek AYIRMAZ.
#pragma once

#include <cstddef>
#include <cstring>
#include <stdexcept>
#include <string>
#include <vector>

#include "span_checked.hpp"

namespace hrma::native {

template <int NDIM>
class State {
    static_assert(NDIM == 2 || NDIM == 3, "State<NDIM>: NDIM yalnız 2 ya da 3 olabilir");

public:
    static constexpr int kDim = NDIM;
    static constexpr int kNumVars = NDIM + 2;

    State(std::size_t num_cells, std::size_t num_work)
        : num_cells_(num_cells),
          num_work_(num_work),
          cons_(static_cast<std::size_t>(kNumVars) * num_cells, 0.0),
          prim_(static_cast<std::size_t>(kNumVars) * num_cells, 0.0),
          work_(num_work * num_cells, 0.0) {}

    std::size_t num_cells() const noexcept { return num_cells_; }
    std::size_t num_work() const noexcept { return num_work_; }

    // Değişken v'nin hücre görünümü (debug'da v ve hücre dizini denetlenir).
    span_checked<double> cons(int v) noexcept { return var_view(cons_, v); }
    span_checked<double> prim(int v) noexcept { return var_view(prim_, v); }
    span_checked<double> work(std::size_t k) noexcept {
        return span_checked<double>(work_.data(), work_.size())
            .subspan(k * num_cells_, num_cells_);
    }

    // NumPy (kNumVars, num_cells) C-bitişik float64 → cons (tek memcpy).
    void load_cons(const double* src, std::size_t rows, std::size_t cols) {
        check_shape(rows, cols);
        if (!cons_.empty()) {
            std::memcpy(cons_.data(), src, cons_.size() * sizeof(double));
        }
    }

    // cons → NumPy (kNumVars, num_cells) C-bitişik float64 (tek memcpy).
    void store_cons(double* dst, std::size_t rows, std::size_t cols) const {
        check_shape(rows, cols);
        if (!cons_.empty()) {
            std::memcpy(dst, cons_.data(), cons_.size() * sizeof(double));
        }
    }

private:
    span_checked<double> var_view(std::vector<double>& buf, int v) noexcept {
        return span_checked<double>(buf.data(), buf.size())
            .subspan(static_cast<std::size_t>(v) * num_cells_, num_cells_);
    }

    void check_shape(std::size_t rows, std::size_t cols) const {
        if (rows != static_cast<std::size_t>(kNumVars) || cols != num_cells_) {
            throw std::invalid_argument(
                "State<" + std::to_string(NDIM) + ">: beklenen şekil (" +
                std::to_string(kNumVars) + ", " + std::to_string(num_cells_) +
                "), gelen (" + std::to_string(rows) + ", " + std::to_string(cols) + ")");
        }
    }

    std::size_t num_cells_;
    std::size_t num_work_;
    std::vector<double> cons_;
    std::vector<double> prim_;
    std::vector<double> work_;
};

}  // namespace hrma::native
