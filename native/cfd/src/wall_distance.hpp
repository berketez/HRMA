// wall_distance.hpp — duvar poliçizgisine TAM en yakın mesafe (V31 VİSKOZ).
// Kâhin: hrma/cfd/wall_distance.py (main).
//
// Nokta-parça mesafesi: parça a→b üstünde t = ((p−a)·(b−a))/|b−a|², t [0,1]'e
// kelepçelenir, en yakın nokta a + t(b−a); poliçizgi mesafesi parçalar
// üstünde en küçüktür. Kelepçe köşe durumunu kapsar (ayrı dal yok).
// Yöntemin künyesi (kâhinin verdiği): Ericson, Real-Time Collision Detection,
// 2005, §5.1.2. KAYNAK DOĞRULANMADI (kitaba bu turda erişilmedi); bağıntı dik
// izdüşümün tanımıdır ve testte analitik mesafelerle sınanır (düz, 45°, konik
// duvar, daire yayı).
//
// YASAK kısaltmalar (kâhin gerekçesiyle ölçtü): d = r_duvar(z) − r (eğik
// duvarda kosinüs kadar sapar) ve yalnız düğüm mesafesi.
#pragma once

#include <cmath>
#include <cstdint>
#include <string>
#include <vector>

#include "fpe.hpp"
#include "gradients.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::viscous {

/// Bir noktanın parçalar üstündeki en küçük mesafe karesi. En küçük değer bit
/// deseninde aranır (kareler negatif olmaz; vektörleşir, sıra korunur).
inline double nearest_squared(double pz, double pr, ConstField az, ConstField ar,
                              ConstField dz, ConstField dr, ConstField l2) noexcept {
    std::uint64_t best = kInfBits;
    for (Index s = 0; s < l2.size(); ++s) {
        double t = ((pz - az[s]) * dz[s] + (pr - ar[s]) * dr[s]) / l2[s];
        t = t < 0.0 ? 0.0 : t;
        t = t > 1.0 ? 1.0 : t;
        const double ez = pz - (az[s] + t * dz[s]);
        const double er = pr - (ar[s] + t * dr[s]);
        const std::uint64_t d2 = abs_bits(ez * ez + er * er);
        best = d2 < best ? d2 : best;
    }
    return from_bits(best);
}

/// (pz, pr) noktalarından poliçizgiye mesafe. Bozuk girdi → InvalidInput.
inline void point_polyline_distance(ConstField pz, ConstField pr, ConstField poly_z,
                                    ConstField poly_r, Field out) {
    require_size(pr, pz.size(), "pr");
    require_size(ConstField(out.data(), out.size()), pz.size(), "mesafe çıktısı");
    require_size(poly_r, poly_z.size(), "poly_r");
    if (poly_z.size() < 2) {
        throw InvalidInput("poliçizgi en az 2 düğüm gerektirir");
    }
    require_finite(pz, "pz");
    require_finite(pr, "pr");
    require_finite(poly_z, "poly_z");
    require_finite(poly_r, "poly_r");
    const Index ns = poly_z.size() - 1;
    std::vector<double> dz(ns), dr(ns), l2(ns);
    for (Index s = 0; s < ns; ++s) {
        dz[s] = poly_z[s + 1] - poly_z[s];
        dr[s] = poly_r[s + 1] - poly_r[s];
        l2[s] = dz[s] * dz[s] + dr[s] * dr[s];
        if (!(l2[s] > 0.0)) {
            throw InvalidInput("poliçizgide sıfır uzunluklu parça var (dizin " +
                               std::to_string(s) + "); yinelenen düğüm atlanmaz");
        }
    }
    const ConstField vz(dz.data(), ns), vr(dr.data(), ns), vl(l2.data(), ns);
    for (Index p = 0; p < pz.size(); ++p) {
        out[p] = std::sqrt(nearest_squared(pz[p], pr[p], poly_z, poly_r, vz, vr, vl));
    }
}

}  // namespace hrma::native::viscous
