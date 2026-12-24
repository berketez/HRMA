// e3_exchange.hpp — bloklar arası hayalet taşıması (uyumlu ve periyodik).
//
// Dizin eşlemesi kurulumda bir kez çözülür (GhostLink, e3_metrics.hpp:
// `transform` + aralıklar); burada yalnız topla-dağıt döngüsü vardır. Dönük
// periyodik yüzde hız x ekseni çevresinde döner, skalerler dönmez.
//
// Sıra: bütün blokların İÇ hücreleri hazır olmalı; yalnız iç hücreler okunur,
// yalnız hayaletler yazılır (bağlantı sırası sonucu değiştirmez).
#pragma once

#include <cstddef>
#include <vector>

#include "e3_metrics.hpp"
#include "fpe.hpp"
#include "par.hpp"
#include "span_checked.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::e3 {

// w[b]: blok b'nin dolgulu SoA alanı [5][padded]; 1-3. bileşenler vektördür.
inline void exchange_state(const Mesh& mesh, std::vector<std::vector<double>>& w) noexcept {
    for (const GhostLink& k : mesh.links()) {
        const std::size_t nr = mesh.blocks()[k.receiver].padded;
        const std::size_t nd = mesh.blocks()[k.donor].padded;
        const span_checked<double> out(w[k.receiver].data(), kVars * nr);
        const span_checked<const double> in(w[k.donor].data(), kVars * nd);
        par::items(k.to.size(), 8.0, [&](std::size_t q) {
            const std::size_t t = k.to[q];
            const std::size_t f = k.from[q];
            const Vec3 u = k.rotation.apply({in[nd + f], in[2 * nd + f], in[3 * nd + f]});
            out[t] = in[f];
            out[nr + t] = u[0];
            out[2 * nr + t] = u[1];
            out[3 * nr + t] = u[2];
            out[4 * nr + t] = in[4 * nd + f];
        });
    }
}

// Skaler alanın yalnız 1. katmanı.
inline void exchange_scalar(const Mesh& mesh, std::vector<std::vector<double>>& a) noexcept {
    for (const GhostLink& k : mesh.links()) {
        const span_checked<double> out(a[k.receiver].data(), a[k.receiver].size());
        const span_checked<const double> in(a[k.donor].data(), a[k.donor].size());
        par::items(k.layer_size, 3.0, [&](std::size_t q) { out[k.to[q]] = in[k.from[q]]; });
    }
}

}  // namespace hrma::native::e3
