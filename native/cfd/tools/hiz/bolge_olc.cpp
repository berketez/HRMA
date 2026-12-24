// bolge_olc.cpp — paralel bölge açıp kapatma süresi: par.hpp havuzu ⟷ OpenMP.
//
// Tek dosyalık ölçüm aracı; eklentiye girmez. Derleme: bolge_olc.sh.
// İş: her parça kPartNs kadar kayan nokta işi yapar (0: boş bölge). Çıktı satırı:
//   yöntem iplik iş_ns en_iyi_ns ortanca_ns
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <thread>
#include <vector>

#include "par.hpp"

#ifdef _OPENMP
#include <omp.h>
#endif

namespace {
double work(double seed, long flops) {
    double x = seed;
    for (long k = 0; k < flops; ++k) {
        x = x * 0.999999 + 1e-9;
    }
    return x;
}
long long now() { return hrma::native::par::detail::now_ns(); }

template <class Region>
void measure(const char* name, int threads, long flops, const Region& region) {
    std::vector<long long> t(3000);
    for (long long& x : t) {
        const long long a = now();
        region();
        x = now() - a;
    }
    std::sort(t.begin(), t.end());
    std::printf("%s %d %ld %lld %lld\n", name, threads, flops, t.front(), t[t.size() / 2]);
}
}  // namespace

int main() {
    namespace par = hrma::native::par;
    static double sink[par::kMaxParts * 16];
    for (const long flops : {0L, 2000L}) {
        const std::size_t parts = 32;
        measure("seri", 1, flops, [&] {
            for (std::size_t p = 0; p < parts; ++p) {
                sink[16 * p] = work(sink[16 * p] + 1.0, flops);
            }
        });
        for (const int n : {2, 4, 8}) {
            measure("havuz", n, flops, [&] {
                par::for_parts(parts, parts, n, [&](const par::Range& r) {
                    sink[16 * r.part] = work(sink[16 * r.part] + 1.0, flops);
                });
            });
#ifdef _OPENMP
            measure("openmp_statik", n, flops, [&] {
#pragma omp parallel for num_threads(n) schedule(static)
                for (int p = 0; p < static_cast<int>(parts); ++p) {
                    sink[16 * p] = work(sink[16 * p] + 1.0, flops);
                }
            });
            measure("openmp_dinamik", n, flops, [&] {
#pragma omp parallel for num_threads(n) schedule(dynamic)
                for (int p = 0; p < static_cast<int>(parts); ++p) {
                    sink[16 * p] = work(sink[16 * p] + 1.0, flops);
                }
            });
#endif
        }
    }
    return sink[0] > 1e300 ? 1 : 0;
}
