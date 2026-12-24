// bind_par.cpp — iş parçacığı ayarının Python yüzü (par.hpp, N-8).
//
// Sonuç bu ayardan bağımsızdır (bit düzeyinde); ayar yalnız süreyi ve
// bilgisayarın geri kalanına bırakılan işlemci payını belirler.

#include <pybind11/pybind11.h>

#include <cstddef>
#include <stdexcept>
#include <string>
#include <vector>

#include "fpe.hpp"
#include "par.hpp"
#include "registry.hpp"

HRMA_FENV_ACCESS_FILE

namespace py = pybind11;

namespace hrma::native {
namespace {

// Havuzun kendi sınaması: [0, n) her öğeyi tam bir kez sahiplenir mi, bölge
// süresi kaç ns (en iyi ve ortanca için ham liste).
py::dict par_selftest(std::size_t n, std::size_t parts, std::size_t repeats) {
    if (n < 1 || parts < 1 || parts > par::kMaxParts || parts > n || repeats < 1) {
        throw std::invalid_argument("par_selftest: 1 <= parts <= min(n, 64), repeats >= 1");
    }
    std::vector<long> hits(n, 0);
    std::vector<int> used(static_cast<std::size_t>(par::kMaxThreads), 0);
    std::vector<long long> ns(repeats, 0);
    {
        const py::gil_scoped_release release;
        for (long long& t : ns) {
            const long long start = par::detail::now_ns();
            par::for_parts(n, parts, [&](const par::Range& r) {
                for (std::size_t k = r.lo; k < r.hi; ++k) {
                    ++hits[k];
                }
                used[static_cast<std::size_t>(par::slot())] = 1;
            });
            t = par::detail::now_ns() - start;
        }
    }
    bool once = true;
    for (const long h : hits) {
        once = once && h == static_cast<long>(repeats);
    }
    int workers = 0;
    for (const int u : used) {
        workers += u;
    }
    py::list times;
    for (const long long t : ns) {
        times.append(t);
    }
    py::dict d;
    d["each_item_once"] = once;
    d["threads_used"] = workers;
    d["region_ns"] = times;
    return d;
}

// Ortadaki parça `fail_at` öğesinde hata verir: en küçük parçanınki dönmeli.
void par_selftest_error(std::size_t n, std::size_t fail_from) {
    par::for_parts(n, n < par::kMaxParts ? n : par::kMaxParts, [&](const par::Range& r) {
        for (std::size_t k = r.lo; k < r.hi; ++k) {
            if (k >= fail_from) {
                throw std::invalid_argument("oge " + std::to_string(k));
            }
        }
    });
}

// İşçide oluşan 0/0 çağıranın HRMA_FPE_SCOPE'unda yakalanmalı (ref; debug'da
// tuzak süreci öldürür).
double par_selftest_nan(std::size_t n) {
    HRMA_FPE_SCOPE(guard, "par.selftest_nan");
    std::vector<double> v(n, 1.0);
    v[n - 1] = 0.0;
    par::for_parts(n, n < par::kMaxParts ? n : par::kMaxParts, [&](const par::Range& r) {
        for (std::size_t k = r.lo; k < r.hi; ++k) {
            v[k] = v[k] / v[k];
        }
    });
    const double last = v[n - 1];
    guard.finish();
    return last;
}

void bind_par(py::module_& m) {
    m.def("cfd_threads", &par::threads, "Akış çözücülerinin iş parçacığı sayısı.");
    m.def("set_cfd_threads", &par::set_threads, py::arg("threads"),
          "İş parçacığı sayısı (1..32). Sonucu değiştirmez; koşan bölgeyi etkilemez.");
    m.def("default_cfd_threads", &par::default_threads,
          "Varsayılan: performans çekirdeklerinin yarısı (en çok 8). HRMA_CFD_THREADS ya da "
          "OMP_NUM_THREADS ortam değişkeni önceliklidir.");
    m.def("performance_cores", &par::performance_cores, "Performans çekirdeği sayısı.");
    m.attr("MAX_CFD_THREADS") = par::kMaxThreads;
    m.def("par_selftest", &par_selftest, py::arg("n"), py::arg("parts"), py::arg("repeats") = 1);
    m.def("par_selftest_error", &par_selftest_error, py::arg("n"), py::arg("fail_from"));
    m.def("par_selftest_nan", &par_selftest_nan, py::arg("n"));
}

REGISTER_BINDINGS(bind_par)

}  // namespace
}  // namespace hrma::native
