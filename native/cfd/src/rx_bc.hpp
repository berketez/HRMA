// rx_bc.hpp — çok türlü akışın sınır koşulları: tanımlar ve hayalet durumlar.
//
// GİRİŞ (i = 0)
//   reservoir : P0, T0, Y — boundary.hpp inlet_state (J− değişmezi); γ ve R
//               verilen bileşimin T0'daki değerleridir (c_p(T) gazında yaklaşık).
//   mass_flux : G(j) [kg/(m² s)], T(j), Y(j) — yüz akısı DOĞRUDAN kurulur
//               (kütle ve öğe girişi tam); basınç iç hücreden.
//   state     : p, T, u_z, Y(j) hayaleti, HLLC ile (süpersonik ya da sınama).
//   extrapolate, wall (kayma, yansıtan), periodic.
// ÇIKIŞ (i = ni)
//   extrapolate; pressure (yalnız p değişir, euler çekirdeğindeki basit kip);
//   characteristic (boundary.hpp outlet_characteristic; relax < 1 ise hedef
//   p = p_h + relax (p_b − p_h): akustik yansımayı azaltan kısmi gevşetme,
//   kararlı durumda yine p_h = p_b); wall; periodic;
//   mass_flux : karşı giriş — G(j) alana DOĞRU pozitif, T(j), Y(j); yüz akısı
//               girişteki gibi doğrudan kurulur (karşı akışlı alev).
// DUVAR (j = nj)
//   kayma | kaymaz; adyabatik | T_w(i); üfleme ṁ″(i) ≥ 0, Y_üf(i, s), T_w(i).
//   Üfleme: yüzden giren TOPLAM tür akısı ṁ″ Y_üf,s'dir (katı yüzeyin gazlaşması;
//   taşınım + difüzyon birlikte). Duvardaki gaz bileşimi film dengesinden:
//       ṁ″ Y_w,s − ρD_s (Y_c,s − Y_w,s)/δ = ṁ″ Y_üf,s.
//   Katalitik olmayan duvar: üfleme yokken J_s·n = 0 (Y_w = Y_c).
//   open: j = nj yüzünde basıncı p_b olan serbest çıkış; ilkeller sıfır eğimle,
//   u_r doğrusal uzatılır (karşı akışlı alevin benzerlik çözümü u_r = V(z) r'yi
//   kesin geçirir). Difüzyon akısı yazılmaz. relax < 1 yansımayı azaltır: p = p_b
//   yüzün biraz dışına taşınır (benzerlik çözümünde yalnız R değişir).
// EKSEN (j = 0): ayna (u_r → −u_r); alan sıfır değilse yatay kayma düzlemi.
#pragma once

#include <cmath>
#include <cstddef>
#include <vector>

#include "boundary.hpp"
#include "fpe.hpp"
#include "rx_state.hpp"

HRMA_FENV_ACCESS_FILE

namespace hrma::native::rx {

enum class InletKind { kReservoir, kMassFlux, kState, kExtrapolate, kWall, kPeriodic };
enum class OutletKind { kExtrapolate, kPressure, kCharacteristic, kWall, kPeriodic, kMassFlux };

struct InletSpec {
    InletKind kind = InletKind::kExtrapolate;
    double P0 = 0.0, T0 = 0.0;             // reservoir (Y: ilk satır)
    std::vector<double> G, T, p, uz;       // nj
    std::vector<double> Y;                 // nj · ns
};

struct OutletSpec {
    OutletKind kind = OutletKind::kExtrapolate;
    double pb = 0.0;
    double relax = 1.0;
    std::vector<double> G, T;              // nj (mass_flux)
    std::vector<double> Y;                 // nj · ns
};

struct WallSpec {
    bool noslip = false;
    bool isothermal = false;
    bool blowing = false;
    bool open = false;
    double pb = 0.0;                       // open
    double relax = 1.0;                    // open: p_yüz = p_iç + relax (p_b − p_iç)
    std::vector<double> T;                 // ni (izotermal / üfleme)
    std::vector<double> mdot;              // ni, kg/(m² s), ≥ 0
    std::vector<double> Y;                 // ni · ns, üflenen bileşim
};

inline euler::PrimState to_euler(const CellPrim& w) noexcept { return {w.rho, w.uz, w.ur, w.p}; }

inline CellPrim with_flow(CellPrim w, const euler::PrimState& s) noexcept {
    w.rho = s.rho;
    w.uz = s.uz;
    w.ur = s.ur;
    w.p = s.p;
    return w;
}

// p, T, Y'den hücre durumu (hayaletler ve giriş yüzü).
template <class Gas>
inline CellPrim prim_from_pty(const Gas& gas, double p, double T, const double* y, double uz,
                              double ur) {
    CellPrim w;
    const double R = gas.gas_constant(y);
    const double cp = gas.cp(T, y);
    w.p = p;
    w.T = T;
    w.rho = p / (R * T);
    w.uz = uz;
    w.ur = ur;
    w.gamma = cp / (cp - R);
    w.e0 = gas.enthalpy(T, y) - cp * T;  // e − c_v T
    return w;
}

// Çıkış hayaleti. un ≥ a ise dışarı taşınım (değişmeden).
inline CellPrim outlet_ghost(const CellPrim& w, const OutletSpec& o, double nz, double nr,
                             std::size_t i, std::size_t j) {
    if (o.kind == OutletKind::kExtrapolate) return w;
    const euler::PrimState s = to_euler(w);
    if (!(euler::normal_mach(s, nz, nr, w.gamma) < 1.0)) return w;
    if (o.kind == OutletKind::kPressure) {
        CellPrim g = w;
        g.p = o.pb;
        return g;
    }
    const double target = w.p + o.relax * (o.pb - w.p);
    return with_flow(w, euler::outlet_characteristic(s, nz, nr, target, w.gamma, i, j));
}

}  // namespace hrma::native::rx
