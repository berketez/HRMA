# native/cfd — HRMA CFD yerel (C++) çekirdeği: derleme iskeleti (N-0a).
#
# SÖZLEŞME (T-2 v4 A4c-3 + karar §28-4):
#   * Kaynaklar src/*.cpp GLOB ile toplanır (CONFIGURE_DEPENDS): sonraki
#     kartlar bu dosyaya DOKUNMAZ; yeni çekirdek .cpp + REGISTER_BINDINGS.
#   * HRMA_NATIVE_BUILD = debug | ref | fast
#       debug: -O1 -g, -ffp-contract=off, ASan + UBSan (-fno-sanitize-recover), çerçeve
#              işaretçisi, HRMA_BOUNDS_CHECK=1, HRMA_FPE_TRAP=1,
#              -ffp-exception-behavior=strict (clang).
#       ref  : -O2, -ffp-contract=off, fast-math KAPALI — kâhin toleransının
#              yapılandırması (tek iş parçacıklı).
#       fast : -O3, -ffp-contract=fast (FMA serbest) — yalnız hız ölçümü ve
#              paralel ⟷ seri bandı.
#   * HRMA_FENV_FILE_ACCESS (N-0a 3. tur, denetçi Ş2): debug ve ref'te 1 —
#     fpe.hpp'nin HRMA_FENV_ACCESS_FILE makrosu dosya kapsamında
#     FENV_ACCESS açar (yardımcı işlevlerdeki 0/0 yapışkan bayrağı kaçmasın);
#     fast'ta 0 (makro boş; fast yalnız hız ölçümü içindir, NaN güvencesi
#     oradaki fuzz/özellik testlerinin sonluluk denetimindedir).
#     4. tur (denetçi-3 Ş1, ana model kararı (a)): HRMA_FPE_SCOPE'un gövde
#     pragması (HRMA_FENV_ACCESS) da bu tanıma bağlıdır — fast'ta boş, böylece
#     kapsamlı çekirdek gövdeleri fast'ta vektörleşir; fast'ta yapışkan
#     bayrak denetimi en iyi çabadır (beyan: fpe.hpp başlığı).
#   * Uyarılar hata: -Wall -Wextra -Werror (clang/gcc); MSVC /W4 /WX /utf-8 —
#     MSVC dalı Windows'ta ÖLÇÜLMEDİ (tests.yml yamasındaki ilk koşum;
#     ölçüm devri A4c-4 Windows ölçüm paketi + Ayberk'in Windows turu).
#   * ÇOK ÇEKİRDEK OpenMP'ye BAĞLI DEĞİLDİR (N-8, 23 Ara 2026): döngüler
#     src/par.hpp'nin standart kitaplık havuzuyla bölünür (gerekçe ve ölçüm
#     orada). Aşağıdaki seçenek yalnız kıyas derlemesi içindir; kaynakta omp
#     yönergesi yoktur.
#   * HRMA_NATIVE_OPENMP VARSAYILAN KAPALI. AÇIK iken OpenMP (libomp) bulunamazsa
#     yapılandırma anlaşılır mesajla DURUR (fail-closed); sessizce seri
#     derlenmez. Apple clang libomp'u kendiliğinden bulmaz: N-8
#     -DOpenMP_ROOT=<libomp öneki> verir.
#   * Optimizasyon bayraklarının TEK kaynağı burasıdır: CMAKE_BUILD_TYPE'ın
#     (scikit-build-core varsayılanı Release) getirdiği -O3/-DNDEBUG
#     aşağıda boşaltılır.
cmake_minimum_required(VERSION 3.18...4.4)
# macOS alt sürümü uygulamanınki (packaging/build_mac_app.sh LSMinimumSystemVersion).
# ÖLÇÜLDÜ (23 Ara 2026): verilmeyince eklenti minos 27.2 ile çıktı, yani derleyen
# makineden eski macOS'ta yüklenmezdi. derle.sh aynı değeri MACOSX_DEPLOYMENT_TARGET
# ile verir (tekerlek etiketi oradan gelir); bu satır derle.sh'siz derlemeyi korur.
if(NOT DEFINED CMAKE_OSX_DEPLOYMENT_TARGET AND NOT DEFINED ENV{MACOSX_DEPLOYMENT_TARGET})
  set(CMAKE_OSX_DEPLOYMENT_TARGET "11.0" CACHE STRING "en eski macOS")
endif()
project(hrma_cfd_native LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

# --- yapılandırma seçimi --------------------------------------------------
set(HRMA_NATIVE_BUILD "ref" CACHE STRING "Yapılandırma: debug | ref | fast")
set_property(CACHE HRMA_NATIVE_BUILD PROPERTY STRINGS debug ref fast)
set(_hrma_builds debug ref fast)
if(NOT HRMA_NATIVE_BUILD IN_LIST _hrma_builds)
  message(FATAL_ERROR
    "HRMA_NATIVE_BUILD='${HRMA_NATIVE_BUILD}' geçersiz; debug, ref ya da fast olmalı.")
endif()

option(HRMA_NATIVE_OPENMP "OpenMP ile derle (varsayılan KAPALI; N-8 açar)" OFF)

# CMAKE_BUILD_TYPE kaynaklı bayraklar boşaltılır (tek kaynak aşağıdaki blok).
foreach(_cfg DEBUG RELEASE RELWITHDEBINFO MINSIZEREL)
  set(CMAKE_CXX_FLAGS_${_cfg} "")
endforeach()

# --- OpenMP (pybind11'den ÖNCE: yalnız cmake ile sınanabilsin) -------------
set(_hrma_openmp 0)
if(HRMA_NATIVE_OPENMP)
  find_package(OpenMP COMPONENTS CXX)
  if(NOT OpenMP_CXX_FOUND)
    message(FATAL_ERROR
      "HRMA_NATIVE_OPENMP=ON ama OpenMP (libomp) BULUNAMADI. Yapılandırma "
      "durduruldu: AÇIK seçenek sessizce seri derlemeye düşmez. Çözüm: libomp "
      "önekini -DOpenMP_ROOT=<önek> ile verin (Apple clang libomp'u kendiliğinden "
      "bulmaz) ya da HRMA_NATIVE_OPENMP=OFF bırakın.")
  endif()
  set(_hrma_openmp 1)
endif()

# --- Python + pybind11 (ağsız: FetchContent/ExternalProject YOK) ----------
# cp312: paket Python'u packaging/build_mac_app.sh 'python3.12'.
find_package(Python 3.12 EXACT COMPONENTS Interpreter Development.Module REQUIRED)
if(NOT DEFINED pybind11_DIR)
  execute_process(
    COMMAND "${Python_EXECUTABLE}" -m pybind11 --cmakedir
    OUTPUT_VARIABLE _hrma_pybind11_dir
    OUTPUT_STRIP_TRAILING_WHITESPACE
    RESULT_VARIABLE _hrma_pybind11_rc)
  if(_hrma_pybind11_rc EQUAL 0)
    set(pybind11_DIR "${_hrma_pybind11_dir}")
  endif()
endif()
set(PYBIND11_FINDPYTHON ON)
find_package(pybind11 CONFIG REQUIRED)

# --- hedef -----------------------------------------------------------------
# Dağıtılan eklenti kullanıcı makinesinde ek kitaplık istememeli:
#   MSVC: gömülü Python vcruntime140 taşır ama msvcp140 (C++ kitaplığı) TAŞIMAZ;
#         /MD ile eklenti, Visual C++ yeniden dağıtılabiliri kurulu olmayan
#         makinede yüklenmezdi. vcruntime + msvcp duruk, ucrt (Windows 10+
#         parçası) devingen bağlanır ("hybrid CRT").
#   Linux: libstdc++/libgcc duruk; eklenti yalnız glibc/libm ister.
set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded")   # MSVC dışında etkisiz
file(GLOB HRMA_NATIVE_SOURCES CONFIGURE_DEPENDS
     "${CMAKE_CURRENT_SOURCE_DIR}/src/*.cpp")

# --- çekirdek künyesi (A15, 23 Ara 2026) -----------------------------------
# Kapı (hrma/cfd_native) eklentinin HANGİ kaynaktan ve hangi arayüz sürümüyle
# derlendiğini buradan okur; build_info() bindings.cpp'de donuk olduğu için
# künye ayrı ve ÜRETİLEN bir çeviri birimidir (src/ altına yazılmaz).
#   api            hrma/cfd_native CORE_API ile EŞİT olmalı; bağlama imzası
#                  uyumsuz değişince ikisi birlikte artırılır.
#   source_digest  src/*.cpp + src/*.hpp'nin özeti: dosya adına göre sıralı
#                  "<ad>:<sha256>\n" satırlarının sha256'sı; CRLF → LF
#                  indirgenir (Windows checkout'u aynı özeti versin). Aynı kural
#                  hrma/cfd_native source_digest() işlevindedir.
set(HRMA_NATIVE_API 1)
if(DEFINED SKBUILD_PROJECT_VERSION)
  set(_hrma_core_version "${SKBUILD_PROJECT_VERSION}")
else()
  set(_hrma_core_version "")
endif()
file(GLOB _hrma_digest_files CONFIGURE_DEPENDS
     "${CMAKE_CURRENT_SOURCE_DIR}/src/*.cpp" "${CMAKE_CURRENT_SOURCE_DIR}/src/*.hpp")
list(SORT _hrma_digest_files)
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS ${_hrma_digest_files})
set(_hrma_digest_lines "")
foreach(_f IN LISTS _hrma_digest_files)
  file(READ "${_f}" _t)
  string(REPLACE "\r\n" "\n" _t "${_t}")
  string(SHA256 _h "${_t}")
  get_filename_component(_n "${_f}" NAME)
  string(APPEND _hrma_digest_lines "${_n}:${_h}\n")
endforeach()
string(SHA256 _hrma_source_digest "${_hrma_digest_lines}")
file(CONFIGURE OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/hrma_kunye.cpp" CONTENT [=[
// CMakeLists.txt üretir; elle düzenlenmez.
#include <pybind11/pybind11.h>

#include "registry.hpp"

namespace {
void bind_kunye(pybind11::module_& m) {
    pybind11::dict d;
    d["api"] = @HRMA_NATIVE_API@;
    d["core_version"] = "@_hrma_core_version@";
    d["source_digest"] = "@_hrma_source_digest@";
    d["python_abi"] = "@Python_SOABI@";
    // Tek parça dizgi: paket betiği künyeyi Windows .pyd'sinden, onu
    // yüklemeden (macOS üstünde) okur (tools/cfd_native_platform_olcum.py).
    d["marker"] = "HRMA-KUNYE api=@HRMA_NATIVE_API@ core=@_hrma_core_version@ "
                  "build=@HRMA_NATIVE_BUILD@ digest=@_hrma_source_digest@";
    m.attr("_kunye") = d;
}
}  // namespace
REGISTER_BINDINGS(bind_kunye)
]=] @ONLY)
# NO_EXTRAS: pybind11'in Release'te eklediği LTO/strip/-Os YOK — bayraklar
# yalnız aşağıdan gelir (ref ⟷ kâhin toleransı bu bayraklara bağlıdır).
pybind11_add_module(hrma_cfd_native MODULE NO_EXTRAS ${HRMA_NATIVE_SOURCES}
                      "${CMAKE_CURRENT_BINARY_DIR}/hrma_kunye.cpp")
target_include_directories(hrma_cfd_native PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src")

if(MSVC)
  # ÖLÇÜLMEDİ (Windows). /fp:precise altında sözleşme (contract) kapalıdır;
  # fast /fp:contract ile açar. fpe.hpp'nin dosya kapsamlı fenv_access(on)
  # yönergesi (VS2022+ kısaltmayı KAPATIR) 4. tur Ş1'den beri yalnız
  # debug/ref'te (HRMA_FENV_FILE_ACCESS=1); fast'ta yok (beyan: fpe.hpp). MSVC'de UBSan yoktur:
  # debug yalnız ASan; test_b_ubsan gerekçeli atlanır.
  # /utf-8: kaynak ve yürütme karakter kümesi UTF-8 (Türkçe dizgi
  # değişmezleri ve yorumlar; kod sayfasına bağlı C4819 uyarısı /WX ile
  # hataya dönerdi). ÖLÇÜLMEDİ.
  # /bigobj: NO_EXTRAS pybind11::windows_extras'ı da kapatır (pybind11NewTools.cmake,
  # erken return), oysa /bigobj oradan gelir; şablon ağırlıklı bağlama birimleri
  # onsuz C1128 (bölüm sınırı) verebilir.
  # /wd4127: "koşul sabit" yalnız üslup uyarısıdır; şablon parametresine bağlı ?:
  # dallarında (e3_viscous.hpp kTurb) /WX ile hataya dönerdi.
  target_compile_options(hrma_cfd_native PRIVATE /W4 /WX /permissive- /utf-8 /bigobj /wd4127)
  if(HRMA_NATIVE_BUILD STREQUAL "debug")
    target_compile_options(hrma_cfd_native PRIVATE /Od /Zi /fsanitize=address /fp:strict)
    set(_hrma_bounds 1)
    set(_hrma_trap 1)
    set(_hrma_contract "off")
    set(_hrma_fenv_file 1)
    set(_hrma_san "address")
  elseif(HRMA_NATIVE_BUILD STREQUAL "ref")
    target_compile_options(hrma_cfd_native PRIVATE /O2 /fp:precise)
    set(_hrma_bounds 0)
    set(_hrma_trap 0)
    set(_hrma_contract "off")
    set(_hrma_fenv_file 1)
    set(_hrma_san "")
  else()
    target_compile_options(hrma_cfd_native PRIVATE /O2 /fp:precise /fp:contract)
    set(_hrma_bounds 0)
    set(_hrma_trap 0)
    set(_hrma_contract "fast")
    set(_hrma_fenv_file 0)
    set(_hrma_san "")
  endif()
else()
  target_compile_options(hrma_cfd_native PRIVATE -Wall -Wextra -Werror)
  if(HRMA_NATIVE_BUILD STREQUAL "debug")
    set(_hrma_san_flags -fsanitize=address,undefined -fno-sanitize-recover=undefined)
    target_compile_options(hrma_cfd_native PRIVATE
      -O1 -g -fno-omit-frame-pointer -ffp-contract=off ${_hrma_san_flags})
    if(CMAKE_CXX_COMPILER_ID MATCHES "Clang")
      target_compile_options(hrma_cfd_native PRIVATE -ffp-exception-behavior=strict)
    endif()
    target_link_options(hrma_cfd_native PRIVATE ${_hrma_san_flags})
    set(_hrma_bounds 1)
    set(_hrma_trap 1)
    set(_hrma_contract "off")
    set(_hrma_fenv_file 1)
    set(_hrma_san "address,undefined")
  elseif(HRMA_NATIVE_BUILD STREQUAL "ref")
    target_compile_options(hrma_cfd_native PRIVATE -O2 -ffp-contract=off -fno-fast-math)
    set(_hrma_bounds 0)
    set(_hrma_trap 0)
    set(_hrma_contract "off")
    set(_hrma_fenv_file 1)
    set(_hrma_san "")
  else()
    target_compile_options(hrma_cfd_native PRIVATE -O3 -ffp-contract=fast)
    set(_hrma_bounds 0)
    set(_hrma_trap 0)
    set(_hrma_contract "fast")
    set(_hrma_fenv_file 0)
    set(_hrma_san "")
  endif()
endif()

if(MSVC)
  target_link_options(hrma_cfd_native PRIVATE /NODEFAULTLIB:libucrt.lib /DEFAULTLIB:ucrt.lib)
elseif(UNIX AND NOT APPLE AND NOT HRMA_NATIVE_BUILD STREQUAL "debug")
  target_link_options(hrma_cfd_native PRIVATE -static-libstdc++ -static-libgcc)
endif()

if(_hrma_openmp)
  target_link_libraries(hrma_cfd_native PRIVATE OpenMP::OpenMP_CXX)
endif()

# par.hpp std::thread kullanır: eski glibc'de (< 2.34) ayrı libpthread ister;
# macOS ve MSVC'de ek bağ gelmez.
set(THREADS_PREFER_PTHREAD_FLAG ON)
find_package(Threads REQUIRED)
target_link_libraries(hrma_cfd_native PRIVATE Threads::Threads)

target_compile_definitions(hrma_cfd_native PRIVATE
  HRMA_BOUNDS_CHECK=${_hrma_bounds}
  HRMA_FPE_TRAP=${_hrma_trap}
  HRMA_OPENMP=${_hrma_openmp}
  HRMA_NATIVE_BUILD_NAME="${HRMA_NATIVE_BUILD}"
  HRMA_FP_CONTRACT="${_hrma_contract}"
  HRMA_FENV_FILE_ACCESS=${_hrma_fenv_file}
  HRMA_SANITIZERS="${_hrma_san}")

list(LENGTH HRMA_NATIVE_SOURCES _hrma_nsrc)
message(STATUS "HRMA native: build=${HRMA_NATIVE_BUILD} bounds=${_hrma_bounds} "
               "fpe_trap=${_hrma_trap} fenv_file=${_hrma_fenv_file} openmp=${_hrma_openmp} contract=${_hrma_contract} "
               "sanitizers=${_hrma_san} kaynak_sayısı=${_hrma_nsrc}")

install(TARGETS hrma_cfd_native LIBRARY DESTINATION .)
