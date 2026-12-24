// registry.hpp — bağlama kaydı (N-0a; plan kural 11: sözleşme-önce).
//
// Her çekirdek .cpp dosyası KENDİ Python bağlamasını kaydeder:
//
//     namespace {
//     void bind_flux(pybind11::module_& m) { m.def("hllc_flux", ...); }
//     }
//     REGISTER_BINDINGS(bind_flux)
//
// bindings.cpp (PYBIND11_MODULE) kayıtlıları AD SIRASIYLA çağırır ve sonraki
// kartlarda DEĞİŞMEZ; CMakeLists.txt src/*.cpp'yi GLOB ile topladığı için
// yeni çekirdek ne CMake'e ne bindings.cpp'ye dokunur.
//
// Kayıt statik ilklendirmede (eklenti dlopen edilirken, PyInit'ten ÖNCE)
// yapılır. Nesne dosyaları eklentiye DOĞRUDAN bağlanır (statik kitaplık
// yok); bu yüzden bağlayıcı kayıt nesnesini atmaz. Çeviri birimleri arası
// ilklendirme sırası belirsiz olduğundan kayıt deposu işlev-içi statiktir
// (ilk kullanımda kurulur) ve çağırma sırası ada göre sıralanır.
//
// Ad TEKİL olmalıdır: bindings.cpp yinelenen adı ImportError ile reddeder
// (modül yüklenmez). Önerilen ad biçimi: bind_<çekirdek/dosya adı>.
#pragma once

#include <vector>

namespace pybind11 {
class module_;
}

namespace hrma::native {

using BindFn = void (*)(pybind11::module_&);

struct BindingEntry {
    const char* name;
    BindFn fn;
};

inline std::vector<BindingEntry>& binding_registry() {
    static std::vector<BindingEntry> entries;
    return entries;
}

struct BindingRegistrar {
    BindingRegistrar(const char* name, BindFn fn) {
        binding_registry().push_back(BindingEntry{name, fn});
    }
};

}  // namespace hrma::native

#define REGISTER_BINDINGS(fn)                                              \
    static const ::hrma::native::BindingRegistrar hrma_binding_registrar_##fn( \
        #fn, &fn);
