// span_checked.hpp — sınır denetimli dizi görünümü (N-0a, C++ ağı).
//
// Sözleşme
// --------
// * HRMA_BOUNDS_CHECK=1 (debug yapılandırması): at() ve operator[] her
//   erişimde dizini boyutla karşılaştırır; taşmada hrma_bounds_fail()
//   stderr'e "HRMA sınır hatası" satırını (dizin, boyut, dosya:satır) yazar
//   ve std::abort() ile süreci durdurur (SIGABRT). İstisna FIRLATMAZ:
//   taşma bir programlama hatasıdır, kurtarılacak bir durum değildir.
// * HRMA_BOUNDS_CHECK=0 (ref/fast): karşılaştırma derlenmez; at() düz
//   işaretçi erişimidir. Sıfır maliyetin kanıtı: ref eklentisinde
//   hrma_bounds_fail simgesi YOKTUR (tests/cfd_native/test_iskelet.py, nm).
//
// Neden ASan yetmez: ASan yalnız AYRILMIŞ bloğun dışını görür. Bir çekirdek
// büyük bir çalışma dizisinin ilk n öğesine bakan görünümde n'inci öğeye
// dokunursa bellek ayrılmıştır, ASan susar; hata sessiz yanlış sonuçtur.
// span_checked görünüm uzunluğunu denetler.
#pragma once

#include <cstddef>

#ifndef HRMA_BOUNDS_CHECK
#error "HRMA_BOUNDS_CHECK tanımlı değil — CMakeLists.txt yapılandırmayı belirler"
#endif

namespace hrma::native {

// Satır içine alınmaz: ref/fast eklentisinde bu simgenin hiç bulunmaması
// denetimin derlenmediğinin ölçülebilir kanıtıdır.
[[noreturn]] void hrma_bounds_fail(std::size_t index, std::size_t size,
                                   const char* file, int line) noexcept;

template <class T>
class span_checked {
public:
    using value_type = T;
    using size_type = std::size_t;

    constexpr span_checked() noexcept = default;
    constexpr span_checked(T* data, size_type size) noexcept
        : data_(data), size_(size) {}

    constexpr size_type size() const noexcept { return size_; }
    constexpr T* data() const noexcept { return data_; }

#if HRMA_BOUNDS_CHECK
    T& at(size_type i, const char* file = __builtin_FILE(),
          int line = __builtin_LINE()) const noexcept {
        if (i >= size_) {
            hrma_bounds_fail(i, size_, file, line);
        }
        return data_[i];
    }
#else
    constexpr T& at(size_type i) const noexcept { return data_[i]; }
#endif

    T& operator[](size_type i) const noexcept { return at(i); }

    // [first, first + count) alt görünümü; debug'da alt görünümün kendisi de
    // ana görünüm içinde mi diye denetlenir.
    span_checked subspan(size_type first, size_type count) const noexcept {
#if HRMA_BOUNDS_CHECK
        if (first > size_ || count > size_ - first) {
            hrma_bounds_fail(first + count, size_, __FILE__, __LINE__);
        }
#endif
        return span_checked(data_ + first, count);
    }

private:
    T* data_ = nullptr;
    size_type size_ = 0;
};

}  // namespace hrma::native
