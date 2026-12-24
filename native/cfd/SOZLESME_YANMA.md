# Yanma sözleşmesi: gaz ve tepkime arayüzü (22 Ara 2026, ana model)

Kimya kulvarı bu arayüzü SAĞLAR, akış kulvarı KULLANIR. İkisi de bu dosyayı OKUR, değiştirmez; eksik bulursa raporda "sözleşme önerisi" yazar. Bağ şablonla kurulur (`template <class Gas, class Reaction>`); ortak taban sınıf yoktur.

## Birimler
SI, kütle tabanlı. `Y[s]` kütle kesri, `ΣY = 1`. Enerji ve entalpi oluşum entalpisini İÇERİR (298,15 K, 1 bar). Toplam enerji `ρE = ρe + ρ|u|²/2`, `e = h − R T`.

## `Gas`
```cpp
int    num_species() const;
const char* species_name(int s) const;
double gas_constant(const double* Y) const;                       // J/(kg K)
double cp(double T, const double* Y) const;                       // J/(kg K)
double enthalpy(double T, const double* Y) const;                 // J/kg
double enthalpy_species(int s, double T) const;                   // J/kg
double temperature_from_energy(double e, const double* Y, double T_guess) const;
void   transport(double T, double p, const double* Y,
                 double& mu, double& lambda, double* D) const;    // Pa s, W/(m K), m²/s (karışım ortalamalı)
```
## `Reaction`
```cpp
void production_rates(double rho, double T, const double* Y, double* wdot) const;  // kg/(m³ s), Σ = 0
// Sabit hacim, sabit iç enerji. T ve Y yerinde güncellenir. Dönüş: iç adım sayısı.
int  advance(double rho, double e, double* Y, double& T, double dt) const;
// İsteğe bağlı; satır örtük kararlı adım (rx_line_implicit.hpp) ister.
// J_Y = ∂ẇ_s/∂Y_j (sabit p, T; satır s, sütun j), J_T = ∂ẇ_s/∂T (sabit p); kg/(m³ s) başına.
void linearize_full(double rho, double T, const double* Y, double* wdot, double* J_Y, double* J_T) const;
```
## Kurallar
- `Gas` ve `Reaction`ın `const` çağrıları eşzamanlı çağrılabilir olmalıdır (çözücü hücreleri iş parçacıklarına böler).
- Sıcak döngüde bellek ayırma yok; çalışma alanı nesnede ya da yığında.
- Aralık dışı sıcaklık, negatif kütle kesri, yakınsamama: adlı istisna. Sessiz kırpma yok; yuvarlama düzeyindeki negatif `Y` (≥ −1e-12) sıfırlanır ve sayılır.
- Öğe korunumu: `advance` öncesi ve sonrası öğe kütlesi göreli ≤ 1e-12.
- Kimya dosyaları `chem_*.hpp`, `bind_chem.cpp`, ad alanı `hrma::native::chem`. Akış dosyaları `rx_*.hpp`, `bind_rx.cpp`, ad alanı `hrma::native::rx`.
