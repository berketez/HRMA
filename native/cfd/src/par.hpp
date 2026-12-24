// par.hpp — paralel döngünün TEK yeri (N-8).
//
// SÖZLEŞME: sonuç iş parçacığı sayısından bağımsızdır (bit düzeyinde).
//   * İş, sayısı YALNIZ iş miktarından (öğe sayısı × tahmini süre) çıkan
//     parçalara bölünür; iş parçacığı sayısı parça sınırını değiştirmez.
//   * Her parça yalnız kendi sahip olduğu öğelere yazar. Yüz akısı ya önce
//     diziye yazılır ve hücre kendi yüzlerini sabit sırada toplar, ya da döngü,
//     toplama yönüne dik yönde bölünür (bir hücrenin bütün yüzleri aynı
//     parçada, seri sırasıyla). Renklendirme ve atomik toplama yoktur.
//   * Toplam gerekiyorsa sum(): parça toplamları parça sırasıyla birleşir.
//   * Birden çok parça hata verirse EN KÜÇÜK parçanınki fırlatılır, yani
//     ileti de seri koşudakidir.
//   * wavefront(): (i, j) hücresi (i−1, j) ve (i, j−1)'den sonra işlenir; sözlük
//     sıralı Gauss–Seidel süpürmesiyle aynı sayıyı verir.
//
// NEDEN OpenMP DEĞİL: çalışma zamanı üç platformda da pakete ek devingen
// kitaplık ister (Apple Clang: libomp, MSVC: vcomp140) ve aynı süreçte ikinci bir
// OpenMP çalışma zamanıyla (numba, MKL) çakışır. Ölçüm ve sayılar:
// docs/scofield/raw/OH/V310/cfd-paralel/.
//
// HAVUZ: iş parçacıkları ilk paralel bölgede doğar ve süreç bitene dek yaşar
// (bilerek yok edilmez: Windows'ta eklenti boşaltılırken katılım beklemek
// kilitler). Boştaki işçi kSpinNs kadar bekler, sonra uyur: çözücü durunca
// işlemci harcamaz. Çağıran iş parçacığı da çalışır; geciken işçi beklenmez
// (teklif geri alınır). İç içe bölge aynı parçaları seri koşar. Aynı anda koşan
// çözümler ayrı havuz alır (en çok kPools; fazlası seri). İşe başlamış bir işçiyi
// işletim sistemi durdurursa bölge onu bekler: dolu makinede kazanç azalır.
//
// KAYAN NOKTA ORTAMI iş parçacığına özeldir: işçi çağıranın ortamıyla (tuzaklar
// dahil) başlar, kaldırdığı bayraklar bölge sonunda çağırana taşınır;
// HRMA_FPE_SCOPE denetimi böylece işçide de geçerlidir.
//
// PYTHON: işçiler Python nesnesine dokunmaz. Geri çağırma, iptal ve süre
// denetimi çağıran iş parçacığında, bölgeler ARASINDA yapılır.
#pragma once

#include <atomic>
#include <cfenv>
#include <chrono>
#include <condition_variable>
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <exception>
#include <limits>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <string>
#include <thread>
#include <type_traits>
#include <vector>

#if defined(__APPLE__)
#include <sys/sysctl.h>
#endif
#if !defined(_WIN32)
#include <unistd.h>
#endif
#if defined(_MSC_VER) && (defined(_M_X64) || defined(_M_IX86))
#include <intrin.h>
#endif

#include "fpe.hpp"

HRMA_FENV_ACCESS_FILE

#if defined(_MSC_VER)
#pragma warning(push)
#pragma warning(disable : 4324)  // alignas dolgusu bilerek (yanlış paylaşım)
#endif

namespace hrma::native::par {

inline constexpr std::size_t kMaxParts = 64;
inline constexpr int kMaxThreads = 32;
inline constexpr std::size_t kPools = 4;  // aynı anda paralel koşabilen çözüm sayısı
// Bir parçanın hedef süresi: bir parça almanın maliyetinin (~50 ns) çok üstünde,
// 10 µs'lik bölgenin de bölünebileceği kadar küçük.
inline constexpr double kPartNs = 2000.0;
inline constexpr long long kSpinNs = 50000;

struct Range {
    std::size_t lo, hi, part;
};

// n öğe, öğe başına ~ns_per_item: parça sayısı. İş parçacığı sayısı GİRMEZ.
inline std::size_t part_count(std::size_t n, double ns_per_item,
                              std::size_t min_items = 1) noexcept {
    if (n == 0) {
        return 0;
    }
    const double work = static_cast<double>(n) * ns_per_item / kPartNs;
    std::size_t parts = work >= static_cast<double>(kMaxParts) ? kMaxParts
                                                               : static_cast<std::size_t>(work);
    const std::size_t most = n / (min_items > 0 ? min_items : 1);
    parts = parts < most ? parts : most;
    return parts > 0 ? parts : 1;
}
inline Range part_range(std::size_t n, std::size_t parts, std::size_t part) noexcept {
    return {n * part / parts, n * (part + 1) / parts, part};
}

namespace detail {

// Bu iş parçacığının yuvası (0: çağıran; işçiler 1…) ve bölge içinde mi.
inline int& slot_ref() noexcept {
    static thread_local int slot = 0;
    return slot;
}
inline bool& inside_ref() noexcept {
    static thread_local bool inside = false;
    return inside;
}

inline void pause() noexcept {
#if defined(_MSC_VER) && (defined(_M_X64) || defined(_M_IX86))
    _mm_pause();
#elif defined(__x86_64__) || defined(__i386__)
    __builtin_ia32_pause();
#elif defined(__aarch64__) || defined(__arm64__)
    __asm__ __volatile__("isb");
#endif
}

inline long long now_ns() noexcept {
    return static_cast<long long>(std::chrono::duration_cast<std::chrono::nanoseconds>(
                                 std::chrono::steady_clock::now().time_since_epoch())
                                 .count());
}

// Koşul sağlanana dek bekle: kısa süre dönerek, sonra işlemciyi bırakarak.
template <class Ready>
void wait_until(const Ready& ready) noexcept {
    for (int k = 0; k < 256; ++k) {
        if (ready()) {
            return;
        }
        pause();
    }
    while (!ready()) {
        std::this_thread::yield();
    }
}

inline long process_id() noexcept {
#if defined(_WIN32)
    return 0;  // fork yok
#else
    return static_cast<long>(::getpid());
#endif
}

class Pool {
public:
    using Fn = void (*)(void*, std::size_t) noexcept;

    // [0, parts) parçalarını en çok `threads` iş parçacığıyla koşar.
    void run(Fn fn, void* ctx, std::size_t parts, int threads) noexcept {
        fn_ = fn;
        ctx_ = ctx;
        parts_ = parts;
        next_.store(0, std::memory_order_relaxed);
        flags_.store(0, std::memory_order_relaxed);
        std::fegetenv(&env_);
        const int extra = grow(static_cast<int>(
            parts < static_cast<std::size_t>(threads) ? parts : static_cast<std::size_t>(threads)) - 1);
        for (int w = 0; w < extra; ++w) {
            offer(*workers_[static_cast<std::size_t>(w)]);
        }
        inside_ref() = true;
        drain();
        inside_ref() = false;
        for (int w = 0; w < extra; ++w) {
            Worker& k = *workers_[static_cast<std::size_t>(w)];
            int expected = kOffered;
            if (!k.state.compare_exchange_strong(expected, kIdle, std::memory_order_acq_rel)) {
                wait_until([&] { return k.state.load(std::memory_order_acquire) == kIdle; });
            }
        }
        const int raised = flags_.load(std::memory_order_relaxed) & ~std::fetestexcept(FE_ALL_EXCEPT);
        if (raised != 0) {
            std::feraiseexcept(raised);
        }
    }

    std::mutex& gate() noexcept { return gate_; }
    long owner() const noexcept { return pid_; }
    std::size_t size() const noexcept { return workers_.size(); }

private:
    enum : int { kIdle = 0, kOffered = 1, kRunning = 2 };
    struct alignas(128) Worker {
        std::atomic<int> state{kIdle};
        std::atomic<bool> asleep{false};
        std::mutex m;
        std::condition_variable cv;
    };

    // İstenen sayıda işçi; sistem iş parçacığı vermezse eldekiyle yetinir
    // (sonuç aynı, yalnız yavaş).
    int grow(int want) noexcept {
        while (static_cast<int>(workers_.size()) < want) {
            try {
                auto w = std::make_unique<Worker>();
                Worker* raw = w.get();
                workers_.reserve(workers_.size() + 1);
                const int slot = static_cast<int>(workers_.size()) + 1;
                std::thread([this, raw, slot] { loop(*raw, slot); }).detach();
                workers_.push_back(std::move(w));
            } catch (...) {
                break;
            }
        }
        const int have = static_cast<int>(workers_.size());
        return have < want ? have : want;
    }

    static void offer(Worker& w) noexcept {
        w.state.store(kOffered, std::memory_order_seq_cst);
        if (w.asleep.load(std::memory_order_seq_cst)) {
            { const std::lock_guard<std::mutex> lock(w.m); }
            w.cv.notify_one();
        }
    }

    void drain() noexcept {
        for (;;) {
            const std::size_t part = next_.fetch_add(1, std::memory_order_relaxed);
            if (part >= parts_) {
                return;
            }
            fn_(ctx_, part);
        }
    }

    void loop(Worker& w, int slot) noexcept {
        slot_ref() = slot;
        inside_ref() = true;
        const auto offered = [&] { return w.state.load(std::memory_order_seq_cst) == kOffered; };
        for (;;) {
            const long long start = now_ns();
            bool ready = offered();
            while (!ready && now_ns() - start < kSpinNs) {
                for (int k = 0; k < 32 && !ready; ++k) {
                    pause();
                    ready = offered();
                }
            }
            if (!ready) {
                std::unique_lock<std::mutex> lock(w.m);
                w.asleep.store(true, std::memory_order_seq_cst);
                w.cv.wait(lock, offered);
                w.asleep.store(false, std::memory_order_seq_cst);
            }
            int expected = kOffered;
            if (!w.state.compare_exchange_strong(expected, kRunning, std::memory_order_acq_rel)) {
                continue;  // teklif geri alındı
            }
            std::fesetenv(&env_);
            drain();
            flags_.fetch_or(std::fetestexcept(FE_ALL_EXCEPT), std::memory_order_relaxed);
            w.state.store(kIdle, std::memory_order_release);
        }
    }

    std::mutex gate_;
    long pid_ = process_id();
    std::vector<std::unique_ptr<Worker>> workers_;
    // Bölge verisi: yalnız bütün işçiler boştayken yazılır.
    Fn fn_ = nullptr;
    void* ctx_ = nullptr;
    std::size_t parts_ = 0;
    std::fenv_t env_{};
    alignas(128) std::atomic<std::size_t> next_{0};
    alignas(128) std::atomic<int> flags_{0};
};

// k. havuz. Bilerek yok edilmez. fork sonrası çocukta işçiler YOKTUR: yeni havuz
// kurulur (eskisi, kilidiyle birlikte, bırakılır).
inline Pool& pool(std::size_t k) {
    static std::atomic<Pool*> current[kPools] = {};
    Pool* p = current[k].load(std::memory_order_acquire);
    if (p == nullptr || p->owner() != process_id()) {
        Pool* fresh = new Pool;
        if (current[k].compare_exchange_strong(p, fresh, std::memory_order_acq_rel)) {
            return *fresh;
        }
        delete fresh;  // başka iş parçacığı kurdu; hiç işçisi yok
    }
    return *p;
}
// Bu iş parçacığının son kullandığı havuz: işçileri uyanık olan odur.
inline std::size_t& home_ref() noexcept {
    static thread_local std::size_t home = 0;
    return home;
}

inline int environment_threads() noexcept {
    for (const char* name : {"HRMA_CFD_THREADS", "OMP_NUM_THREADS"}) {
#if defined(_MSC_VER)
        char text[32] = {};
        std::size_t used = 0;
        const char* v = getenv_s(&used, text, sizeof(text), name) == 0 && used > 0 ? text : nullptr;
#else
        const char* v = std::getenv(name);
#endif
        if (v != nullptr) {
            char* end = nullptr;
            const long n = std::strtol(v, &end, 10);
            if (end != v && n >= 1) {
                return static_cast<int>(n < kMaxThreads ? n : kMaxThreads);
            }
        }
    }
    return 0;
}

}  // namespace detail

// Performans çekirdeği sayısı. Apple: çekirdekten okunur. Ötekilerde mantıksal
// işlemcinin yarısı (SMT varsayımı; ölçülmedi).
inline int performance_cores() noexcept {
#if defined(__APPLE__)
    int n = 0;
    std::size_t size = sizeof(n);
    if (::sysctlbyname("hw.perflevel0.physicalcpu", &n, &size, nullptr, 0) == 0 && n > 0) {
        return n;
    }
#endif
    const unsigned hw = std::thread::hardware_concurrency();
    return hw >= 4 ? static_cast<int>(hw / 2) : 1;
}
// Varsayılan: performans çekirdeklerinin yarısı (en az 1, en çok 8): çözüm
// sürerken bilgisayar kullanılabilir kalır.
inline int default_threads() noexcept {
    const int half = performance_cores() / 2;
    return half < 1 ? 1 : (half > 8 ? 8 : half);
}

namespace detail {
inline std::atomic<int>& thread_setting() noexcept {
    static std::atomic<int> n{environment_threads() > 0 ? environment_threads()
                                                        : default_threads()};
    return n;
}
}  // namespace detail

inline int threads() noexcept { return detail::thread_setting().load(std::memory_order_relaxed); }
inline void set_threads(int n) {
    if (n < 1 || n > kMaxThreads) {
        throw std::invalid_argument("iş parçacığı sayısı 1.." + std::to_string(kMaxThreads) +
                                    " aralığında olmalı");
    }
    detail::thread_setting().store(n, std::memory_order_relaxed);
}

// Çalışan iş parçacığının yuvası: PerThread önbelleğini seçer.
inline int slot() noexcept { return detail::slot_ref(); }

// İş parçacığı başına bir T (satır önbelleği). Parçadan parçaya DEĞER TAŞIMAZ:
// her parça okuduğunu önce kendisi yazar.
template <class T>
class PerThread {
public:
    template <class... Args>
    explicit PerThread(const Args&... args) {
        items_.reserve(static_cast<std::size_t>(kMaxThreads));
        for (int k = 0; k < kMaxThreads; ++k) {
            items_.emplace_back(args...);
        }
    }
    T& local() noexcept { return items_[static_cast<std::size_t>(slot())]; }

private:
    std::vector<T> items_;
};

// `body(Range)` her parça için bir kez, en çok nt iş parçacığıyla. body fırlatabilir.
template <class Body>
void for_parts(std::size_t n, std::size_t parts, int nt, Body&& body) {
    if (parts <= 1 || nt <= 1 || detail::inside_ref()) {
        for (std::size_t p = 0; p < parts; ++p) {
            body(part_range(n, parts, p));
        }
        return;
    }
    // Boş bir havuz al. Aynı anda birden çok çözüm (3B koşu ile 2B kıyası) ayrı
    // havuzlarda koşar: tek havuzu paylaşınca 3B, seriden 1,6–2 kat yavaştı
    // (ölçüldü). Hepsi doluysa aynı parçalar seri koşar, sonuç aynıdır.
    std::unique_lock<std::mutex> gate;
    detail::Pool* pool = nullptr;
    std::size_t& home = detail::home_ref();
    for (std::size_t k = 0; k < kPools && pool == nullptr; ++k) {
        const std::size_t at = (home + k) % kPools;
        detail::Pool& candidate = detail::pool(at);
        gate = std::unique_lock<std::mutex>(candidate.gate(), std::try_to_lock);
        if (gate.owns_lock()) {
            pool = &candidate;
            home = at;
        }
    }
    if (pool == nullptr) {
        for (std::size_t p = 0; p < parts; ++p) {
            body(part_range(n, parts, p));
        }
        return;
    }
    struct Context {
        std::remove_reference_t<Body>* body;
        std::size_t n, parts;
        std::atomic<std::size_t> bad;
        std::mutex m;
        std::exception_ptr error;
    } ctx{&body, n, parts, {std::numeric_limits<std::size_t>::max()}, {}, nullptr};
    pool->run(
        [](void* raw, std::size_t p) noexcept {
            Context& c = *static_cast<Context*>(raw);
            if (p > c.bad.load(std::memory_order_relaxed)) {
                return;  // daha küçük bir parça hata verdi; seri koşu buraya gelmezdi
            }
            try {
                (*c.body)(part_range(c.n, c.parts, p));
            } catch (...) {
                const std::lock_guard<std::mutex> lock(c.m);
                if (p < c.bad.load(std::memory_order_relaxed)) {
                    c.bad.store(p, std::memory_order_relaxed);
                    c.error = std::current_exception();
                }
            }
        },
        &ctx, parts, nt);
    gate.unlock();
    if (ctx.error) {
        std::rethrow_exception(ctx.error);
    }
}

template <class Body>
void for_parts(std::size_t n, std::size_t parts, Body&& body) {
    for_parts(n, parts, threads(), body);
}

// [0, n) satırları; satır başına ~ns. min_items: parça başına en az satır
// (parça başında fazladan satır hesaplayan döngüler için).
template <class Body>
void rows(std::size_t n, double ns_per_row, Body&& body, std::size_t min_items = 1) {
    for_parts(n, part_count(n, ns_per_row, min_items), body);
}

// body(i): bağımsız satırlar; satır `width` öğe, öğe başına ~ns.
template <class Body>
void each(std::size_t n, std::size_t width, double ns_per_item, Body&& body) {
    for_parts(n, part_count(n, static_cast<double>(width) * ns_per_item), [&](const Range& r) {
        for (std::size_t i = r.lo; i < r.hi; ++i) {
            body(i);
        }
    });
}
// body(k): tek boyutlu döngü. Gövde satır içine açılır, vektörleşir.
template <class Body>
void items(std::size_t n, double ns_per_item, Body&& body) {
    each(n, 1, ns_per_item, body);
}

// body(Range) → durum (ok()). Her parça kendi ilk hatasında durur; dönen, en
// küçük parçanınkidir (seri döngünün durduğu yer).
template <class Status, class Body>
Status first_failure(std::size_t n, double ns_per_row, const Body& body,
                     std::size_t min_items = 1) noexcept {
    const std::size_t parts = part_count(n, ns_per_row, min_items);
    Status found[kMaxParts];
    for_parts(n, parts, [&](const Range& r) noexcept { found[r.part] = body(r); });
    for (std::size_t p = 0; p < parts; ++p) {
        if (!found[p].ok()) {
            return found[p];
        }
    }
    return Status{};
}
// En büyük değer (parçaların en büyüğü; sıra sonucu etkilemez).
template <class T, class Partial>
T maximum(std::size_t n, double ns_per_item, T start, const Partial& partial) {
    const std::size_t parts = part_count(n, ns_per_item);
    T part[kMaxParts] = {};
    for_parts(n, parts, [&](const Range& r) { part[r.part] = partial(r.lo, r.hi); });
    for (std::size_t p = 0; p < parts; ++p) {
        start = part[p] > start ? part[p] : start;
    }
    return start;
}

template <class T, class Partial>
T minimum(std::size_t n, double ns_per_item, T start, const Partial& partial) {
    const std::size_t parts = part_count(n, ns_per_item);
    T part[kMaxParts] = {};
    for_parts(n, parts, [&](const Range& r) { part[r.part] = partial(r.lo, r.hi); });
    for (std::size_t p = 0; p < parts; ++p) {
        start = part[p] < start ? part[p] : start;
    }
    return start;
}

// Dizinin tamamına bir değer.
inline void fill(std::vector<double>& v, double value) {
    items(v.size(), 0.2, [&](std::size_t k) { v[k] = value; });
}

// Parça toplamlarının parça sırasıyla toplamı; partial(lo, hi) seri toplar.
template <class Partial>
double sum(std::size_t n, double ns_per_item, const Partial& partial) {
    const std::size_t parts = part_count(n, ns_per_item);
    double part[kMaxParts] = {};
    for_parts(n, parts, [&](const Range& r) { part[r.part] = partial(r.lo, r.hi); });
    double s = 0.0;
    for (std::size_t p = 0; p < parts; ++p) {
        s += part[p];
    }
    return s;
}

// Dalga cephesi: body(i, j0, j1), i artan. body(i, [j0, j1)) başlamadan önce
// (≤ i, < j0) ve (< i, [j0, j1)) bitmiştir; (≥ i, ≥ j1) ve (> i, [j0, j1)) henüz
// başlamamıştır. (> i, < j0) BELİRSİZDİR: soldaki parça önde gidebilir; gövde
// çapraz komşu okuyamaz. body fırlatmaz. Parça sayısı burada iş parçacığı sayısına
// bağlıdır: bağımlılık sırası korunduğu için sonuç değişmez.
template <class Body>
void wavefront(std::size_t ni, std::size_t nj, double ns_per_item, const Body& body) noexcept {
    const int nt = threads();
    std::size_t parts = part_count(nj, ns_per_item, 1);  // bir satırın bölünmesi değer mi
    parts = parts < static_cast<std::size_t>(nt) ? parts : static_cast<std::size_t>(nt);
    if (parts <= 1 || detail::inside_ref()) {
        for (std::size_t i = 0; i < ni; ++i) {
            body(i, std::size_t{0}, nj);
        }
        return;
    }
    struct alignas(128) Progress {
        std::atomic<std::size_t> done{0};
    };
    Progress progress[kMaxThreads];
    for_parts(nj, parts, [&](const Range& r) noexcept {
        for (std::size_t i = 0; i < ni; ++i) {
            if (r.part > 0) {
                const std::atomic<std::size_t>& left = progress[r.part - 1].done;
                detail::wait_until([&] { return left.load(std::memory_order_acquire) > i; });
            }
            body(i, r.lo, r.hi);
            progress[r.part].done.store(i + 1, std::memory_order_release);
        }
    });
}

}  // namespace hrma::native::par

#if defined(_MSC_VER)
#pragma warning(pop)
#endif
