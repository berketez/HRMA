// bindings.cpp — hrma_cfd_native eklenti modülü (N-0a).
//
// BU DOSYA SONRAKİ KARTLARDA DEĞİŞMEZ (plan kural 11). Yeni çekirdek kendi
// .cpp dosyasında REGISTER_BINDINGS(...) ile kaydolur (registry.hpp).
//
// Modül şunları verir:
//   build_info()  — yapılandırma (debug|ref|fast), bounds_check, fpe_trap,
//                   fenv_file_access (dosya kapsamlı FENV; 3. tur), openmp,
//                   fp_contract, sanitizers, derleyici, C++ standardı;
//   _registered   — kaydı çağrılan bağlama işlevlerinin adları (ad sırası);
//   kayıtlı her .cpp'nin bağlamaları.
// C++ fpe::FloatingPointError → Python FloatingPointError.
//
// YİNELENEN KAYIT REDDİ (N-0a 2. tur, denetçi Ş2): aynı ad iki kez
// kaydedilmişse (iki .cpp aynı REGISTER_BINDINGS(fn) adını kullanmış ya da
// kayıt iki kez çağrılmış) modül YÜKLENMEZ: ImportError, yinelenen adla.
// pybind11 aynı adı ikinci kez tanımlamaya itiraz etmez (ölçüldü, denetçi
// MC); sessiz üzerine yazma yerine yükleme anında açık hata seçildi. Bu
// dosya sonraki kartlarda değişmediği için ret ŞİMDİ burada.

#include <pybind11/pybind11.h>

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

#include "fpe.hpp"
#include "registry.hpp"
#include "span_checked.hpp"

#ifndef HRMA_NATIVE_BUILD_NAME
#error "HRMA_NATIVE_BUILD_NAME tanımlı değil — CMakeLists.txt yapılandırmayı belirler"
#endif
#ifndef HRMA_OPENMP
#error "HRMA_OPENMP tanımlı değil — CMakeLists.txt yapılandırmayı belirler"
#endif
#ifndef HRMA_FP_CONTRACT
#error "HRMA_FP_CONTRACT tanımlı değil — CMakeLists.txt yapılandırmayı belirler"
#endif
#ifndef HRMA_SANITIZERS
#error "HRMA_SANITIZERS tanımlı değil — CMakeLists.txt yapılandırmayı belirler"
#endif

namespace py = pybind11;

namespace hrma::native {

#if HRMA_BOUNDS_CHECK
// span_checked.hpp: yalnız denetimli yapılandırmada TANIMLANIR. ref/fast
// eklentisinde bu simgenin bulunmaması denetimin derlenmediğinin kanıtıdır.
[[noreturn]] void hrma_bounds_fail(std::size_t index, std::size_t size,
                                   const char* file, int line) noexcept {
    std::fprintf(stderr,
                 "HRMA sınır hatası: dizin %zu, boyut %zu (%s:%d)\n",
                 index, size, file, line);
    std::fflush(stderr);
    std::abort();
}
#endif

namespace {

std::string compiler_id() {
#if defined(__clang__)
    return std::string("clang ") + __clang_version__;
#elif defined(__GNUC__)
    return std::string("gcc ") + __VERSION__;
#elif defined(_MSC_VER)
    return std::string("msvc ") + std::to_string(_MSC_FULL_VER);
#else
    return "bilinmeyen derleyici";
#endif
}

long cxx_standard() {
#if defined(_MSVC_LANG)
    return static_cast<long>(_MSVC_LANG);
#else
    return static_cast<long>(__cplusplus);
#endif
}

py::dict build_info() {
    py::dict d;
    d["build"] = HRMA_NATIVE_BUILD_NAME;
    d["bounds_check"] = static_cast<bool>(HRMA_BOUNDS_CHECK);
    d["fpe_trap"] = static_cast<bool>(HRMA_FPE_TRAP);
    d["fenv_file_access"] = static_cast<bool>(HRMA_FENV_FILE_ACCESS);
    d["openmp"] = static_cast<bool>(HRMA_OPENMP);
    d["fp_contract"] = HRMA_FP_CONTRACT;
    d["sanitizers"] = HRMA_SANITIZERS;
    d["compiler"] = compiler_id();
    d["cxx_standard"] = cxx_standard();
    return d;
}

}  // namespace
}  // namespace hrma::native

PYBIND11_MODULE(hrma_cfd_native, m) {
    m.doc() = "HRMA CFD yerel (C++) çekirdeği — N-0a derleme iskeleti";

    py::register_exception_translator([](std::exception_ptr p) {
        try {
            if (p) {
                std::rethrow_exception(p);
            }
        } catch (const hrma::native::fpe::FloatingPointError& e) {
            PyErr_SetString(PyExc_FloatingPointError, e.what());
        }
    });

    m.def("build_info", &hrma::native::build_info,
          "Derleme yapılandırması: build, bounds_check, fpe_trap, "
          "fenv_file_access, openmp, fp_contract, sanitizers, compiler, "
          "cxx_standard");

    std::vector<hrma::native::BindingEntry> entries =
        hrma::native::binding_registry();
    std::sort(entries.begin(), entries.end(),
              [](const hrma::native::BindingEntry& a,
                 const hrma::native::BindingEntry& b) {
                  return std::strcmp(a.name, b.name) < 0;
              });
    for (std::size_t i = 1; i < entries.size(); ++i) {
        if (std::strcmp(entries[i - 1].name, entries[i].name) == 0) {
            throw py::import_error(
                std::string("HRMA kayıt hatası: '") + entries[i].name +
                "' bağlaması iki kez kaydedildi (REGISTER_BINDINGS adı tekil "
                "olmalı; registry.hpp)");
        }
    }
    py::list names;
    for (const auto& e : entries) {
        e.fn(m);
        names.append(e.name);
    }
    m.attr("_registered") = py::tuple(names);
}
