// selftest.cpp — YALNIZ hrma_cfd_native._selftest alt modülü (N-0a).
//
// Buradaki işlevler tests/cfd_native/test_iskelet.py'nin TETİKLEYİCİLERİDİR:
// sınır taşması, ASan yığın taşması, UBSan işaretli taşma, kayan nokta
// tuzağı ve sızıntısı, FMA (a*b+c) denetimi, SoA gidiş-dönüş. Ürün yolu bu
// alt modülü ÇAĞIRMAZ. Bilerek tanımsız davranış üreten tetikleyiciler
// (heap_overflow, signed_overflow, state_view_overflow) yalnız debug
// yapılandırmasında (HRMA_BOUNDS_CHECK=1, sanitizer'lı) kaydedilir.
//
// 3. tur (denetçi Ş2, Ş3):
//   * fpe_helper_*: HRMA_FPE_SCOPE gövdesinden çağrılan YARDIMCI işlevde 0/0
//     (denetçinin yardimci.cpp senaryosu). Dosya kapsamlı
//     HRMA_FENV_ACCESS_FILE (aşağıda, ilk işlev tanımından önce) ref'te
//     dört durumda da yapışkan bayrağı yakalatır.
//   * soa_store*: çıkış store_cons() memcpy'sinden; state_views*: cons,
//     prim(v) ve work(k) görünümlerinin üçü birden, ayrı tamponlarla.

#if defined(_MSC_VER) && !defined(__clang__)
// Bu dosya 0/0'ı ve sıfıra bölmeyi BİLEREK üretir (tuzak ve bayrak sınaması).
// C4723 kod üretiminde, satır içi açılan işlevde çıkar: dosya başında kapatılır.
#pragma warning(disable : 4723)
#endif

#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>

#include <climits>
#include <cstddef>
#include <string>
#include <vector>

#include "fpe.hpp"
#include "registry.hpp"
#include "span_checked.hpp"
#include "state.hpp"

// Dosya kapsamlı FENV (fpe.hpp, HRMA_FENV_ACCESS_FILE): ilk işlev
// tanımından ÖNCE. debug/ref'te açık, fast'ta boş.
HRMA_FENV_ACCESS_FILE

namespace py = pybind11;

namespace {

using hrma::native::span_checked;
using hrma::native::State;
using Array = py::array_t<double, py::array::c_style>;

// Görünüm uzunluğu 8, ayrılmış blok 16: ASan susar, yalnız at() yakalar.
double bounds_view_overflow() {
    std::vector<double> buffer(16, 1.0);
    span_checked<double> view(buffer.data(), 8);
    volatile std::size_t index = 8;
    return view.at(index);
}

#if HRMA_BOUNDS_CHECK
// Ayrılmış bloğun dışı: ASan heap-buffer-overflow (yalnız debug).
double heap_overflow() {
    double* block = new double[8]();
    volatile std::size_t index = 8;
    const double v = block[index];
    delete[] block;
    return v;
}

// İşaretli tamsayı taşması: UBSan (yalnız debug; -fno-sanitize-recover).
int signed_overflow(int a) {
    volatile int one = 1;
    return a + one;
}
#endif

// 0/0 bir Guard kapsamında. debug: donanım tuzağı (SIGILL arm64 / SIGFPE
// x86); ref: yapışkan bayrak → FloatingPointError. fast: aynı yol, ama en iyi
// çaba (4. tur Ş1: fast'ta FENV_ACCESS yok; beyan fpe.hpp).
double fpe_zero_div() {
    HRMA_FPE_SCOPE(guard, "selftest.fpe_zero_div");
    volatile double zero = 0.0;
    const double r = zero / zero;
    guard.finish();
    return r;
}

// Temiz çekirdek: istisnasız hesap, kapsam içinde tuzağın gerçekten açık
// olduğunu da döndürür (debug'da sızıntı testi bu yüzden boş değildir).
py::dict fpe_clean_kernel() {
    HRMA_FPE_SCOPE(guard, "selftest.fpe_clean_kernel");
    const unsigned long long bits_inside = hrma::native::fpe::detail::trap_bits();
    volatile double a = 3.0;
    const double r = a * a + 1.0;
    const bool active = guard.trap_active();
    guard.finish();
    py::dict d;
    d["value"] = r;
    d["trap_active_inside"] = active;
    d["trap_bits_inside"] = bits_inside;
    return d;
}

unsigned long long fpe_trap_bits() { return hrma::native::fpe::detail::trap_bits(); }

// Yardımcı işlev: kendi gövdesinde HRMA_FPE_SCOPE YOK; kapsamlı çekirdekten
// çağrılır. Dosya kapsamlı FENV olmadan ref'te iki durumda (sonucu
// kullanılmayan 0/0, sabit argüman) bayrak kaçar (ÖLÇÜLDÜ, 6 Eki).
double helper_div(double a, double b) { return a / b; }

// Sonucu kullanılan, çalışma zamanında oluşan 0/0.
double fpe_helper_used() {
    HRMA_FPE_SCOPE(guard, "selftest.fpe_helper_used");
    volatile double zero = 0.0;
    const double r = helper_div(zero, zero);
    guard.finish();
    return r;
}

// Sonucu KULLANILMAYAN 0/0 (dosya kapsamlı FENV yoksa ölü kod sayılır).
double fpe_helper_unused() {
    HRMA_FPE_SCOPE(guard, "selftest.fpe_helper_unused");
    volatile double zero = 0.0;
    const double z = zero;
    (void)helper_div(z, z);
    guard.finish();
    return 1.0;
}

// Sabit argümanlı yardımcı (dosya kapsamlı FENV yoksa derleme anında
// katlanır; bayrak hiç kalkmaz).
double fpe_helper_const() {
    HRMA_FPE_SCOPE(guard, "selftest.fpe_helper_const");
    const double r = helper_div(0.0, 0.0);
    guard.finish();
    return r;
}

// Gövde içindeki sabit 0/0 (debug/ref'te makronun kendi pragması yeter;
// fast'ta makro pragmasızdır, sonuç BİLGİ satırı — 4. tur Ş1).
double fpe_inline_const() {
    HRMA_FPE_SCOPE(guard, "selftest.fpe_inline_const");
#if defined(_MSC_VER) && !defined(__clang__)
    // MSVC sabit 0/0'ı DERLEMEZ (C2124); burada bölen çalışma anında okunur.
    volatile double zero = 0.0;
    const double r = 0.0 / zero;
#else
    const double r = 0.0 / 0.0;
#endif
    guard.finish();
    return r;
}

// out[i] = a[i] * b[i] + c[i]. ref (-ffp-contract=off): iki ayrı yuvarlama,
// NumPy'nin a*b+c'siyle bit-aynı olmalı. fast (-ffp-contract=fast): FMA
// serbest; fark bilgi satırıdır.
Array muladd(const Array& a, const Array& b, const Array& c) {
    if (a.ndim() != 1 || b.ndim() != 1 || c.ndim() != 1 || a.shape(0) != b.shape(0) ||
        a.shape(0) != c.shape(0)) {
        throw std::invalid_argument("muladd: aynı uzunlukta 1B diziler gerekir");
    }
    const std::size_t n = static_cast<std::size_t>(a.shape(0));
    Array out(static_cast<py::ssize_t>(n));
    span_checked<const double> av(a.data(), n);
    span_checked<const double> bv(b.data(), n);
    span_checked<const double> cv(c.data(), n);
    span_checked<double> ov(out.mutable_data(), n);
    for (std::size_t i = 0; i < n; ++i) {
        ov[i] = av[i] * bv[i] + cv[i];
    }
    return out;
}

// SoA gidiş-dönüş: giriş tek memcpy (load_cons); çıkış DEĞİŞKEN DEĞİŞKEN
// cons(v) görünümleri üstünden (görünüm dizinlemesi de sınanır).
template <int NDIM>
Array soa_roundtrip(const Array& in) {
    if (in.ndim() != 2) {
        throw std::invalid_argument("soa_roundtrip: 2B (değişken, hücre) dizi gerekir");
    }
    const std::size_t rows = static_cast<std::size_t>(in.shape(0));
    const std::size_t cols = static_cast<std::size_t>(in.shape(1));
    State<NDIM> state(cols, 2);
    state.load_cons(in.data(), rows, cols);
    Array out({static_cast<py::ssize_t>(rows), static_cast<py::ssize_t>(cols)});
    span_checked<double> flat(out.mutable_data(), rows * cols);
    for (int v = 0; v < State<NDIM>::kNumVars; ++v) {
        span_checked<double> var = state.cons(v);
        span_checked<double> dst = flat.subspan(static_cast<std::size_t>(v) * cols, cols);
        for (std::size_t i = 0; i < cols; ++i) {
            dst[i] = var[i];
        }
    }
    return out;
}

// SoA gidiş-dönüş, çıkış store_cons() memcpy'sinden (load_cons → store_cons).
template <int NDIM>
Array soa_store(const Array& in) {
    if (in.ndim() != 2) {
        throw std::invalid_argument("soa_store: 2B (değişken, hücre) dizi gerekir");
    }
    const std::size_t rows = static_cast<std::size_t>(in.shape(0));
    const std::size_t cols = static_cast<std::size_t>(in.shape(1));
    State<NDIM> state(cols, 1);
    state.load_cons(in.data(), rows, cols);
    Array out({static_cast<py::ssize_t>(rows), static_cast<py::ssize_t>(cols)});
    state.store_cons(out.mutable_data(), rows, cols);
    return out;
}

// cons (load_cons/store_cons), prim(v) ve work(k) görünümleri birlikte:
// üç ayrı girdi üç ayrı tampona yazılır, sonra ayrı ayrı geri okunur.
// Tamponlar birbirine taşarsa ya da görünüm adımı (v*num_cells,
// k*num_cells) yanlışsa çıktı girdiden ayrılır.
template <int NDIM>
py::tuple state_views(const Array& cons_in, const Array& prim_in, const Array& work_in) {
    constexpr std::size_t nvar = static_cast<std::size_t>(State<NDIM>::kNumVars);
    if (cons_in.ndim() != 2 || prim_in.ndim() != 2 || work_in.ndim() != 2) {
        throw std::invalid_argument("state_views: 2B diziler gerekir");
    }
    const std::size_t n = static_cast<std::size_t>(cons_in.shape(1));
    const std::size_t num_work = static_cast<std::size_t>(work_in.shape(0));
    if (static_cast<std::size_t>(prim_in.shape(0)) != nvar ||
        static_cast<std::size_t>(prim_in.shape(1)) != n ||
        static_cast<std::size_t>(work_in.shape(1)) != n) {
        throw std::invalid_argument(
            "state_views: prim (değişken, hücre), work (çalışma, hücre) şekli "
            "cons ile uyumlu olmalı");
    }
    State<NDIM> state(n, num_work);
    state.load_cons(cons_in.data(), static_cast<std::size_t>(cons_in.shape(0)), n);
    span_checked<const double> pin(prim_in.data(), nvar * n);
    span_checked<const double> win(work_in.data(), num_work * n);
    for (std::size_t v = 0; v < nvar; ++v) {
        span_checked<double> dst = state.prim(static_cast<int>(v));
        for (std::size_t i = 0; i < n; ++i) {
            dst[i] = pin[v * n + i];
        }
    }
    for (std::size_t k = 0; k < num_work; ++k) {
        span_checked<double> dst = state.work(k);
        for (std::size_t i = 0; i < n; ++i) {
            dst[i] = win[k * n + i];
        }
    }
    Array cons_out({static_cast<py::ssize_t>(nvar), static_cast<py::ssize_t>(n)});
    state.store_cons(cons_out.mutable_data(), nvar, n);
    Array prim_out({static_cast<py::ssize_t>(nvar), static_cast<py::ssize_t>(n)});
    Array work_out({static_cast<py::ssize_t>(num_work), static_cast<py::ssize_t>(n)});
    span_checked<double> pout(prim_out.mutable_data(), nvar * n);
    span_checked<double> wout(work_out.mutable_data(), num_work * n);
    for (std::size_t v = 0; v < nvar; ++v) {
        span_checked<double> src = state.prim(static_cast<int>(v));
        for (std::size_t i = 0; i < n; ++i) {
            pout[v * n + i] = src[i];
        }
    }
    for (std::size_t k = 0; k < num_work; ++k) {
        span_checked<double> src = state.work(k);
        for (std::size_t i = 0; i < n; ++i) {
            wout[k * n + i] = src[i];
        }
    }
    return py::make_tuple(cons_out, prim_out, work_out, state.num_cells(),
                          state.num_work());
}

#if HRMA_BOUNDS_CHECK
// Görünüm dizini aralık dışı: work(num_work), prim(kNumVars), cons(kNumVars).
// debug'da State'in subspan denetimi süreci durdurur ("HRMA sınır hatası").
double state_view_overflow(const std::string& which) {
    State<2> state(8, 2);
    volatile std::size_t k = state.num_work();
    volatile int v = State<2>::kNumVars;
    if (which == "work") {
        return state.work(k)[0];
    }
    if (which == "prim") {
        return state.prim(v)[0];
    }
    if (which == "cons") {
        return state.cons(v)[0];
    }
    throw std::invalid_argument("state_view_overflow: work | prim | cons");
}
#endif

void bind_selftest(py::module_& m) {
    py::module_ s = m.def_submodule(
        "_selftest", "N-0a test tetikleyicileri — ürün yolu ÇAĞIRMAZ");
    s.def("bounds_view_overflow", &bounds_view_overflow);
    s.def("fpe_zero_div", &fpe_zero_div);
    s.def("fpe_clean_kernel", &fpe_clean_kernel);
    s.def("fpe_trap_bits", &fpe_trap_bits);
    s.def("fpe_helper_used", &fpe_helper_used);
    s.def("fpe_helper_unused", &fpe_helper_unused);
    s.def("fpe_helper_const", &fpe_helper_const);
    s.def("fpe_inline_const", &fpe_inline_const);
    s.def("muladd", &muladd, py::arg("a").noconvert(), py::arg("b").noconvert(),
          py::arg("c").noconvert());
    s.def("soa_roundtrip2", &soa_roundtrip<2>, py::arg("cons").noconvert());
    s.def("soa_roundtrip3", &soa_roundtrip<3>, py::arg("cons").noconvert());
    s.def("soa_store2", &soa_store<2>, py::arg("cons").noconvert());
    s.def("soa_store3", &soa_store<3>, py::arg("cons").noconvert());
    s.def("state_views2", &state_views<2>, py::arg("cons").noconvert(),
          py::arg("prim").noconvert(), py::arg("work").noconvert());
    s.def("state_views3", &state_views<3>, py::arg("cons").noconvert(),
          py::arg("prim").noconvert(), py::arg("work").noconvert());
    s.attr("num_vars2") = State<2>::kNumVars;
    s.attr("num_vars3") = State<3>::kNumVars;
#if HRMA_BOUNDS_CHECK
    s.def("heap_overflow", &heap_overflow);
    s.def("signed_overflow", &signed_overflow);
    s.def("state_view_overflow", &state_view_overflow, py::arg("which"));
#endif
}

}  // namespace

REGISTER_BINDINGS(bind_selftest)
