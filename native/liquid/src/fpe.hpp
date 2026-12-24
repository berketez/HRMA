// fpe.hpp — kayan nokta istisnası (NaN/Inf/sıfıra bölme) denetimi (N-0a).
//
// İki katman, ikisi de YALNIZ çekirdek kapsamında:
//
// 1. Yapışkan bayrak denetimi (her yapılandırmada; taşınabilir):
//    Guard kurulurken ortam saklanır ve bayraklar temizlenir; çekirdek
//    sonunda finish() FE_INVALID | FE_DIVBYZERO | FE_OVERFLOW bayraklarına
//    bakar, ortamı geri yükler ve bayrak kalkmışsa FloatingPointError
//    fırlatır (bindings.cpp bunu Python'un FloatingPointError'una çevirir).
// 2. Donanım tuzağı (HRMA_FPE_TRAP=1, debug yapılandırması):
//    aynı üç istisna için tuzak bitleri açılır; istisna anında süreç sinyal
//    alır. ÖLÇÜLDÜ (5 Eki 2026, Apple M4 Max, Apple clang 21.0.0): FPCR'a
//    0x700 (IOE|DZE|OFE) yazılabiliyor ve 0/0 tuzağı SIGFPE DEĞİL SIGILL
//    olarak geliyor (çıkış kodu 132). x86 (Linux/macOS) SIGFPE verir.
//
// NEDEN KAPSAMLI (RAII): tuzak süreç geneline açılırsa NumPy'nin ve
// Python'un BİLEREK ürettiği NaN'lar (ör. np.float64(0)/0) yorumlayıcıyı
// öldürür. Guard yıkıcısı ortamı HER yoldan (istisna dahil) geri yükler;
// tests/cfd_native/test_iskelet.py çekirdekten sonra NumPy 0/0'ın nan
// verdiğini ve sürecin yaşadığını ölçer (sızıntı testi).
//
// Platform dalları:
//   * macOS arm64 : fenv_t.__fpcr tuzak bitleri (__fpcr_trap_*)  — ÖLÇÜLDÜ.
//   * Linux (glibc): feenableexcept; donanım tuzağı desteklemiyorsa
//                   (birçok ARM çekirdeği) -1 döner → yalnız yapışkan
//                   bayrak katmanı kalır, trap_active() false. ÖLÇÜLMEDİ.
//   * macOS x86_64: x87 denetim sözcüğü + MXCSR maskeleri. ÖLÇÜLMEDİ.
//   * MSVC        : _controlfp_s ile _EM_* maskeleri. ÖLÇÜLMEDİ (Windows
//                   CI işi tests.yml yamasında; ilk koşum beyanı orada).
//
// FENV_ACCESS + KAPSAM TEK MAKRODA (N-0a 2. tur, denetçi Ş3):
//   Derleyici varsayılan olarak kayan nokta ortamına erişilmediğini varsayar;
//   NaN üreten ve sonucu kullanılmayan bir işlemi silebilir ya da bayrak
//   okumasının ötesine taşıyabilir. ÖLÇÜLDÜ (denetçi MH, 5 Eki): pragma
//   unutulunca ref'te 0/0 yapışkan bayrağı SESSİZCE kaçtı. Bu yüzden Guard
//   YALNIZ şu makroyla kurulur ve makro pragmayı kendisi taşır:
//
//       HRMA_FPE_SCOPE(guard, "flux.hllc");   // gövdenin İLK satırı
//
//   Guard'ın kurucusu detail::ScopeKey ister; anahtarı yalnız bu makro
//   verir. Statik bekçi (tests/cfd_native/test_iskelet.py, test_h_*)
//   native/cfd/src altında makro dışında Guard/ScopeKey geçen gövdeyi ve
//   gövdenin başında olmayan HRMA_FPE_SCOPE'u KIRMIZI verir.
//
//   Derleyici dalları:
//   * clang: _Pragma("STDC FENV_ACCESS ON") — bileşik deyimin BAŞINDA
//     olmak zorundadır; başka yerde clang hata verir (ölçüldü, test_h).
//     debug ek olarak -ffp-exception-behavior=strict (CMakeLists.txt).
//     YALNIZ debug/ref; fast'ta makro boştur (4. tur Ş1, aşağıda).
//   * GCC: pragmayı tanımaz (-Wunknown-pragmas → -Werror); makro boştur,
//     GCC varsayılanı -ftrapping-math geçerlidir. ÖLÇÜLMEDİ.
//   * MSVC: fenv_access işlev İÇİNDE kullanılamaz. Kaynak (Microsoft
//     Learn, "/fp (Specify floating-point behavior)", "Using compiler
//     directives to control floating-point behavior"; 5 Eki 2026'da
//     okundu): bu yönergelerle kayan nokta davranışı "at function-level,
//     not within a function" denetlenir. Bu yüzden MSVC'de pragma bu
//     başlığın DOSYA KAPSAMINDA açılır (aşağıda; debug/ref — 4. tur Ş1);
//     fpe.hpp'yi içeren her çeviri biriminde sonraki bütün işlevler
//     fenv_access(on) ile derlenir.
//     Önkoşul: kesin anlam (/fp:precise ya da /fp:strict) açık olmalı;
//     CMakeLists.txt üç yapılandırmada da bunu verir. Yan etkisi (aynı
//     kaynak, "fenv_access pragma"): VS2022'den beri fenv_access(on)
//     kısaltmaları (FMA) KAPATIR — 4. tur Ş1'den beri fast'ta pragma yok.
//     Makro MSVC debug/ref'te boş DEĞİLDİR (fast'ta boş); içindeki static_assert pragmanın
//     etkinliğini ÖLÇMEZ (sabit 1 tanımı hemen pragmanın ardından gelir;
//     sonradan gelen fenv_access(off)/float_control değişikliğini görmez).
//     Yalnız makronun boş kalmadığını ve MSVC dalının seçildiğini imler
//     (N-0a 3. tur, denetçi Ş4 düzeltmesi). Asıl koruma dosya kapsamlı
//     pragmanın kendisidir. ÖLÇÜLMEDİ (Windows; ölçüm devri A4c-4 +
//     Ayberk'in Windows turu; uyarlamanın sahibi T-2 v5 N-0c).
//
// DOSYA KAPSAMLI FENV — HRMA_FENV_ACCESS_FILE (N-0a 3. tur, denetçi Ş2):
//   HRMA_FPE_SCOPE'un pragması YALNIZ makronun açtığı gövdeyi korur.
//   ÖLÇÜLDÜ (6 Eki 2026, Apple clang 21, ref bayrakları): gövdeden çağrılan,
//   pragmasız YARDIMCI işlevde dört durumun ikisinde (sonucu kullanılmayan
//   0/0; sabit argümanlı yardımcı) yapışkan bayrak KAÇTI; dosya kapsamında
//   (yardımcılardan ÖNCE) açılan pragma dördünü de yakaladı (denetçi
//   ölçümüyle aynı; kayıt docs/scofield/raw/OH/A4c/cpp-iskelet/rapor.md,
//   "Denetçi şartları (3. tur)"). Bu yüzden:
//
//       #include "fpe.hpp"
//       ... diğer #include'lar ...
//       HRMA_FENV_ACCESS_FILE        // ilk işlev tanımından ÖNCE, dosya
//                                    // (ya da ad alanı) kapsamında
//
//   Yapılandırmaya bağlıdır (CMakeLists.txt HRMA_FENV_FILE_ACCESS):
//   * debug, ref: clang'da _Pragma("STDC FENV_ACCESS ON") (dosya kapsamında;
//     çeviri biriminin SONUNA kadar geçerli). debug zaten bütün çeviri
//     biriminde -ffp-exception-behavior=strict taşır.
//   * fast: BOŞ. fast yalnız hız ölçümü içindir; oradaki NaN güvencesi
//     yapışkan bayrak değil, çekirdek kartlarının fuzz/özellik testlerindeki
//     sonluluk denetimidir. fast'ın kodu bu yüzden DEĞİŞMEZ (FMA serbest).
//   * MSVC: dosya kapsamlı fenv_access(on) bu başlığın kendisinde, debug
//     ve ref'te açıktır; fast'ta YOKTUR (4. tur Ş1, aşağıda). Makro ek bir
//     şey yapmaz. ÖLÇÜLMEDİ.
//   * GCC: boş (pragmayı tanımaz; varsayılan -ftrapping-math). ÖLÇÜLMEDİ.
//
// fast'ta GÖVDE PRAGMASI DA YOK (N-0a 4. tur, denetçi-3 Ş1; ana model
// kararı (a)):
//   HRMA_FPE_SCOPE'un taşıdığı HRMA_FENV_ACCESS de HRMA_FENV_FILE_ACCESS'e
//   bağlıdır: debug/ref'te blok kapsamlı pragma, fast'ta BOŞ. Neden —
//   ÖLÇÜLDÜ (denetçi-3, 6 Eki, Apple clang 21, fast bayrakları): blok
//   kapsamlı pragma fast'ta da dururken kapsamlı çekirdek gövdesi (ve
//   gövdeye satır içine alınan yardımcılar) vektörleşmiyordu: muladd
//   0,70 ⟷ 0,48 ms, rusanov 5,1 ⟷ 3,0 ms. fast'ın işi hız ölçümüdür;
//   vektörleşmemiş kodu ölçmesi bu işi bozar. 4. tur yeniden ölçümü:
//   docs/scofield/raw/OH/A4c/cpp-iskelet/rapor.md, "Denetçi şartları (4. tur)".
//   SONUÇ — fast'ta Guard::finish() yapışkan bayrak denetimi EN İYİ ÇABA
//   (best-effort) sayılır: derleyici kayan nokta ortamına erişilmediğini
//   varsayar; sonucu kullanılmayan ya da sabit katlanan 0/0'ı silebilir,
//   işlemleri fegetenv/fetestexcept çağrılarının ötesine taşıyabilir. Bayrak
//   kalkarsa FloatingPointError yine fırlatılır; kalkmaması GÜVENCE DEĞİLDİR.
//   ÖLÇÜLDÜ (7 Eki 2026, Apple clang 21, fast eklentisi): selftest'in beş
//   0/0 durumunun (fpe_zero_div ve dört fpe_helper_*/fpe_inline_const)
//   BEŞİ de KAÇTI (nan döndü, istisna yok). Yani fast'ta "en iyi çaba"
//   pratikte yapışkan bayrak güvencesi YOK demektir.
//   Yapışkan bayrak güvencesi debug ve ref'tedir (test_b_ref_yardimci_*:
//   ref'te 4/4 iddia; fast yalnız BİLGİ satırı). fast'ın NaN güvencesi
//   çekirdek kartlarının fuzz/özellik testlerindeki sonluluk denetimidir.
//   Gövde ortasına yazılmış HRMA_FPE_SCOPE'u fast derleyicisi reddetmez;
//   debug/ref'te clang reddeder (üç yapılandırma da derlenir) ve statik
//   bekçi yapılandırmadan bağımsız yakalar.
//   MSVC: aynı ilke — fast'ta fenv_access(on) yok, HRMA_FENV_ACCESS boş;
//   böylece /fp:contract kısaltmayı (FMA) gerçekten açabilir. ÖLÇÜLMEDİ.
//
//   KURAL — kimler taşır (statik bekçi: tests/cfd_native/test_iskelet.py
//   test_h_dosya_kapsamli_fenv_*):
//   * native/cfd/src altındaki (alt dizinler dahil) her .cpp ve her başlık
//     — fpe.hpp ve kayan nokta hesabı YAPMAYAN, N-0a'dan sonra donan dört
//     altyapı dosyası (bindings.cpp, registry.hpp, span_checked.hpp,
//     state.hpp) HARİÇ — makroyu ilk işlev tanımından önce taşır.
//   * (4. tur Ş2) Satır hiçbir önişlemci koşulunun (#if/#ifdef/#ifndef/
//     #elif/#else) İÇİNDE olmaz; başlıklar include guard yerine
//     '#pragma once' kullanır. Satırdan ÖNCE gövdesinde '{' taşıyan
//     '#define' yazılmaz (makroyla üretilen işlev pragmasız derlenir).
//   * (4. tur Ş2) src altında yalnız tanınan C++ uzantıları bulunur
//     (.cpp .cc .cxx .hpp .hh .hxx .h .inl .ipp .tpp); başka uzantılı ya da
//     uzantısız dosya (.inc, .def, .ixx, .cppm …) ve sembolik bağ bekçide
//     KIRMIZIDIR (fail-closed).
//   * (4. tur yeniden denetim) fpe.hpp DIŞINDA FENV kapsamını kapatan ya da
//     makroyu yeniden tanımlayan yönerge yazılmaz: '#pragma STDC
//     FENV_ACCESS OFF/DEFAULT', _Pragma biçimi, '#undef/#define
//     HRMA_FENV_ACCESS*', '#pragma clang fp exceptions', '#pragma
//     float_control' bekçide KIRMIZI. src altındaki '.DS_Store' yalnız gerçek
//     Finder imi taşıyorsa muaftır (adı yetmez).
//   * Bekçinin sınırları (beyan): src DIŞINDAN #include edilen dosyalar,
//     muaf dört dosyadaki makroların açılımı ve '%:' digrafıyla yazılmış
//     önişlemci yönergeleri taranmaz; '<%' digrafı '{' gibi sayılır.
//   * Başlıktaki şablon/satır içi yardımcılar için seçim: BAŞLIK DA TAŞIR.
//     "Yalnız makro kullanan .cpp'den çağrılır" kuralı YETMEZ — ÖLÇÜLDÜ:
//     clang işlevin kayan nokta seçeneklerini TANIM noktasından alır;
//     .cpp'nin makrosu #include'lardan SONRA geldiği için başlıkta tanımlı
//     şablon yardımcısı (tdiv(0.0, 0.0)) .cpp dosya kapsamlı pragma
//     taşırken de KAÇTI; başlığın kendi pragması onu yakaladı.
//   * Yan etki (ÖLÇÜLDÜ): başlıktaki dosya kapsamlı pragma, onu içeren
//     çeviri biriminin kalanına da geçer. debug/ref'te istenen budur;
//     fast'ta makro boştur.
//   * Kapsam: yapışkan bayrak güvencesinin sınırı yine vardır — derleyicinin
//     görmediği kod (NumPy, libm'in kendi bayrak davranışı) ve
//     HRMA_FPE_SCOPE dışında çalışan kod güvence dışıdır. Asıl NaN
//     güvencesi debug'daki donanım tuzağı + her çekirdek kartının
//     fuzz/özellik testlerindeki sonluluk denetimidir.
#pragma once

#include <cfenv>
#include <stdexcept>
#include <string>

#if defined(_MSC_VER)
#include <float.h>
#endif

#ifndef HRMA_FPE_TRAP
#error "HRMA_FPE_TRAP tanımlı değil — CMakeLists.txt yapılandırmayı belirler"
#endif
#ifndef HRMA_FENV_FILE_ACCESS
#error "HRMA_FENV_FILE_ACCESS tanımlı değil — CMakeLists.txt yapılandırmayı belirler"
#endif

#if defined(_MSC_VER) && !defined(__clang__)
// İşlev düzeyi yönerge: dosya kapsamında (kaynak yukarıda). 4. tur Ş1:
// yalnız debug/ref (HRMA_FENV_FILE_ACCESS=1); fast'ta yok.
#if HRMA_FENV_FILE_ACCESS
#pragma fenv_access(on)
#define HRMA_FPE_MSVC_FENV_ACCESS_FILE_SCOPE 1
#define HRMA_FENV_ACCESS                                                      \
    static_assert(HRMA_FPE_MSVC_FENV_ACCESS_FILE_SCOPE == 1,                  \
                  "fpe.hpp: MSVC fenv_access(on) dosya kapsamında açık olmalı");
#else
#define HRMA_FENV_ACCESS
#endif
// Dosya kapsamlı pragma yukarıda, bu başlıkta (debug/ref).
#define HRMA_FENV_ACCESS_FILE
#elif defined(__clang__)
// 4. tur Ş1 (ana model kararı (a)): gövde pragması da dosya kapsamlısı da
// HRMA_FENV_FILE_ACCESS'e bağlı — debug/ref'te pragma, fast'ta boş.
#if HRMA_FENV_FILE_ACCESS
#define HRMA_FENV_ACCESS _Pragma("STDC FENV_ACCESS ON")
#define HRMA_FENV_ACCESS_FILE _Pragma("STDC FENV_ACCESS ON")
#else
#define HRMA_FENV_ACCESS
#define HRMA_FENV_ACCESS_FILE
#endif
#else
#define HRMA_FENV_ACCESS
#define HRMA_FENV_ACCESS_FILE
#endif

// Çekirdek kapsamının TEK kurulma yolu. Gövdenin İLK satırına yazılır:
//     HRMA_FPE_SCOPE(guard, "flux.hllc");
#define HRMA_FPE_SCOPE(guard_name, kernel_name)                               \
    HRMA_FENV_ACCESS                                                          \
    ::hrma::native::fpe::Guard guard_name(::hrma::native::fpe::detail::ScopeKey{}, \
                                          kernel_name)

namespace hrma::native::fpe {

// İzlenen istisnalar. FE_UNDERFLOW ve FE_INEXACT izlenmez: alt taşma
// (subnormal) ve yuvarlama sayısal çözücüde olağandır.
constexpr int kWatched = FE_INVALID | FE_DIVBYZERO | FE_OVERFLOW;

class FloatingPointError : public std::runtime_error {
public:
    using std::runtime_error::runtime_error;
};

namespace detail {

// Guard kurucusunun anahtarı: yalnız HRMA_FPE_SCOPE verir (statik bekçi).
struct ScopeKey {
    explicit ScopeKey() = default;
};

// Etkin tuzak bitlerini döndürür (0 = tuzak kapalı). Platforma özgü ham
// değerdir; yalnız "sıfır mı" diye yorumlanır.
inline unsigned long long trap_bits() noexcept {
#if defined(_MSC_VER)
    unsigned int cw = 0;
    _controlfp_s(&cw, 0, 0);
    // Maskesi KALKMIŞ istisna = tuzak açık.
    return static_cast<unsigned long long>(
        (~cw) & (_EM_INVALID | _EM_ZERODIVIDE | _EM_OVERFLOW));
#elif defined(__APPLE__) && defined(__aarch64__)
    fenv_t env;
    fegetenv(&env);
    return env.__fpcr & (__fpcr_trap_invalid | __fpcr_trap_divbyzero |
                         __fpcr_trap_overflow);
#elif defined(__APPLE__) && defined(__x86_64__)
    fenv_t env;
    fegetenv(&env);
    return static_cast<unsigned long long>((~env.__mxcsr >> 7) & kWatched);
#elif defined(__GLIBC__)
    const int e = fegetexcept();
    return e < 0 ? 0ULL : static_cast<unsigned long long>(e & kWatched);
#else
    return 0ULL;
#endif
}

// Tuzakları açar; donanım kabul ettiyse true. Saklama/geri yükleme Guard'da.
inline bool enable_traps() noexcept {
#if defined(_MSC_VER)
    _clearfp();
    unsigned int cw = 0;
    _controlfp_s(&cw, 0, 0);
    unsigned int unused = 0;
    _controlfp_s(&unused, cw & ~(_EM_INVALID | _EM_ZERODIVIDE | _EM_OVERFLOW),
                 _MCW_EM);
#elif defined(__APPLE__) && defined(__aarch64__)
    fenv_t env;
    fegetenv(&env);
    env.__fpcr |= (__fpcr_trap_invalid | __fpcr_trap_divbyzero |
                   __fpcr_trap_overflow);
    fesetenv(&env);
#elif defined(__APPLE__) && defined(__x86_64__)
    fenv_t env;
    fegetenv(&env);
    env.__control &= static_cast<unsigned short>(~kWatched);
    env.__mxcsr &= ~(static_cast<unsigned int>(kWatched) << 7);
    fesetenv(&env);
#elif defined(__GLIBC__)
    if (feenableexcept(kWatched) < 0) {
        return false;
    }
#else
    return false;
#endif
    return trap_bits() != 0;
}

inline std::string flag_names(int raised) {
    std::string s;
    if (raised & FE_INVALID) s += " FE_INVALID(NaN)";
    if (raised & FE_DIVBYZERO) s += " FE_DIVBYZERO";
    if (raised & FE_OVERFLOW) s += " FE_OVERFLOW(Inf)";
    return s;
}

}  // namespace detail

// Çekirdek kapsamı. Kullanım (YALNIZ makroyla):
//     void kernel(...) {
//         HRMA_FPE_SCOPE(guard, "flux.hllc");
//         ... hesap ...
//         guard.finish();   // bayrak varsa FloatingPointError
//     }
// finish() çağrılmadan çıkılırsa (istisna yolu) yıkıcı ortamı yine geri
// yükler; bayrak denetimi o yolda yapılmaz (zaten bir hata yayılıyor).
class Guard {
public:
    Guard(detail::ScopeKey, const char* kernel) noexcept : kernel_(kernel) {
        fegetenv(&saved_);
        std::feclearexcept(FE_ALL_EXCEPT);
#if defined(_MSC_VER)
        _controlfp_s(&saved_cw_, 0, 0);
#endif
#if HRMA_FPE_TRAP
        trap_active_ = detail::enable_traps();
#endif
    }

    Guard(const Guard&) = delete;
    Guard& operator=(const Guard&) = delete;

    ~Guard() { restore(); }

    // Donanım tuzağı bu kapsamda gerçekten açık mı (debug + destekleyen donanım).
    bool trap_active() const noexcept { return trap_active_; }

    void finish() {
        const int raised = std::fetestexcept(kWatched);
        restore();
        if (raised != 0) {
            throw FloatingPointError(std::string("HRMA kayan nokta istisnası: ") +
                                     kernel_ + ":" + detail::flag_names(raised));
        }
    }

private:
    void restore() noexcept {
        if (restored_) {
            return;
        }
        fesetenv(&saved_);
#if defined(_MSC_VER)
        unsigned int unused = 0;
        _clearfp();
        _controlfp_s(&unused, saved_cw_, _MCW_EM);
#endif
        restored_ = true;
    }

    const char* kernel_;
    fenv_t saved_{};
#if defined(_MSC_VER)
    unsigned int saved_cw_ = 0;
#endif
    bool trap_active_ = false;
    bool restored_ = false;
};

}  // namespace hrma::native::fpe
