# Birleşik C++ CFD sürücüsü: ölçümler (3.1 SÜRÜCÜ, 22 Ara 2026)

Kod: `src/solver_axisym.hpp` (tek blok, kararlı), `src/solver_multiblock.hpp` (çok blok, zaman doğru), `src/bind_solver.cpp`. Bekçiler: `tests/cfd_native/test_surucu_tekblok.py`, `test_surucu_cokblok.py`. Bütün `tests/cfd_native` takımı: 418 geçti, 2 beklenen kırmızı (EULER kulvarının carbuncle xfail'leri). Makine paylaşımlıydı (yük 14–31); süreler kabadır.

## 1. Tek blok lüle çözücüsü

Sıvı örnek, kalıntı hedefi 1e-10, `ref` yapı, tek iş parçacığı. Python: `solve_steady_axisym` (açık SSP-RK2, numba).

| Izgara | Python | C++ Newton–Krylov | C++ iki yönlü satır | Alan farkı |
|---|---|---|---|---|
| 60×12 | 2888 iterasyon, 4,4 s | 227 çağrı, 0,14 s | 197 çağrı, 0,22 s | 1,3e-9 |
| 120×24 | 6892 iterasyon, 16,6–20,1 s | 488 çağrı, 1,1 s | hedefe inmedi (`residual_plateau`, 1,0e-6) | 1,1e-10 |

Alan farkı değişken başına maks|ΔU|/maks|U|; ölçüt 1e-8.

Bileşik kalıntı ⟷ Python kompozisyonu, `ref`: Euler, Euler + viskoz, Euler + viskoz + μ_t bit-aynı; SA normu 1e-16. Viskoz ve SA kökleri Python kalıntısıyla yeniden ölçülünce hedefin altında.

Duvara kümelenmiş ızgara (`ref`, hızlandırılmış süpürme, sıvı lüle, adyabatik duvar, Euler alanından başlangıç; tek deneme, testi yok):

| Izgara, ilk hücre | Laminer | SA-neg, varsayılan çevrim | SA-neg, `sa_steps=100, sa_cfl=20, mean_steps=3` |
|---|---|---|---|
| 60×24, 200 µm | yakınsadı, 578 çağrı, 1,3 s | yakınsadı, 7455 çağrı, 19 s | yakınsadı, 642 çağrı, 3,1 s |
| 60×32, 50 µm | yakınsadı, 858 çağrı, 2,3 s | 30 s bütçede bitmedi | yakınsadı, 2627 çağrı, 19 s |
| 60×40, 5 µm | başlangıçta yüz sıcaklığı ≤ 0, adlı ret | aynı | denenmedi |

İki ayarla çıkıştaki duvar gerilmesi aynı: 200 µm'de 1075 Pa, 50 µm'de 1208 Pa (ızgara farkı %12; y⁺ ölçülmedi). Laminer 50 µm koşusu izantropik başlangıçtan bütçede yakınsamadı; Euler alanından başlatmak gerekiyor.

## 2. Çok bloklu jet

Kalıntı ⟷ `mb_oracle` (Python akısı + aynı hayaletler): `ref`'te bit-aynı, 60 SSP-RK2 adımı sonra alan farkı ≤ 1,7e-15. Lüle bloğunun kalıntısı tek blok çözücününkiyle aynı (≤ 1e-12).

Hız, K1 (10 703 hücre, SSP-RK2 adımı): Python 11,5 ms, C++ `ref` 2,8 ms, `fast` 1,63 ms (7,0 kat).

### PLUM_KABUL K1–K3 (yarıçapta 16 hücre, `fast`, t* = 40–80 ortalaması)

Ölçüt ve tolerans PLUM_KABUL.md §3'tür. "Uzak alan": çıkışta `ambient_bc.hpp`'nin kendi geri akış dalı (kâhinle aynı). "Emiş": §3'teki dal.

| Vaka | Beklenen ± tolerans | Python yolu (22 Ara, PLUM_KABUL §5) | C++, uzak alan | C++, emiş | Hüküm |
|---|---|---|---|---|---|
| K1 Mach diski x_M/D_e | 2,90 ± 0,29 | 3,013 | 3,012 | 3,011 | GEÇTİ |
| K2 ilk dip | 0,37 ± 0,10 | 0,760 | 0,763 | 0,757 | **KALDI** |
| K2 1. hücre | 1,44 ± 0,14 | 1,341 | 1,343 | 1,289 | uzak alan GEÇTİ, emiş **KALDI** (sınır 1,296) |
| K2 2. hücre | 1,29 ± 0,13 | 1,289 | 1,278 | 1,275 | GEÇTİ |
| K3 1. hücre | 2,42 ± 0,36 | 2,248 | 2,242 | 2,481 | GEÇTİ |
| K3 2. hücre | 2,42 ± 0,36 | 2,373 | 2,345 | 2,224 | GEÇTİ |
| K2, jet boyu 12 D_e, ilk dip | 0,37 ± 0,10 | — | 0,766 | 0,759 | **KALDI** |
| K2, jet boyu 12 D_e, 1. hücre | 1,44 ± 0,14 | — | 1,344 | 1,326 | GEÇTİ |
| K2, jet boyu 12 D_e, 2. hücre | 1,29 ± 0,13 | — | 1,303 | 1,300 | GEÇTİ |

- K2 ilk dip Python yolundaki gibi KALDI; olası açıklama PLUM_KABUL §5'te, kanıtlanmadı.
- K2 birinci hücre emiş dalıyla 6 D_e'lik jette sınırın 0,007 altında KALDI. Aynı vaka 12 D_e'lik jetle iki dalda da geçiyor ve iki dal arasındaki fark %4'ten %1,3'e iniyor. Yani 6 D_e, çıkış yüzünü ölçülen hücrelere fazla yakın koyuyor. Boy, vakanın kilitli girdisi değildi; yine de iki sonucu da yazıyorum.

## 3. Bulunan iki kusur

1. **`ambient_bc.hpp`, basınç çıkışında geri akış.** u_n < 0 iken uzak alanın Riemann değişmezleri (R⁺ içeriden, R⁻ ortamdan) entropileri farklı iki gaz arasında kullanılıyor. Çıkışta −1 m/s dönen 800 K gaz (p = p_a, ortam 207 K) için hayalet +1434 m/s ve 0,04 p_a çıkıyor. HRMA jeti 0 ve 10 km'de bu yüzden ıraksadı. Sürücüde ayrı dal var: içeriden yalnız dp + ρ a du_n = 0, ortamdan durma entalpisi ve entropi. Yama: `yamalar/ambient_bc_cikis_geri_akis.patch`.
2. **`gradients.hpp`, `fast` yapıda sahte 0/0 istisnası.** u_r ≡ 0 alanında viskoz kalıntı FloatingPointError atıyor; `ref` ve `debug` temiz. Yama: `yamalar/gradients_fast_sahte_istisna.patch` (denendi: aynı koşu 189 çağrıda yakınsıyor). Yama uygulanana kadar viskoz koşu `fast` ile yapılamaz.

## 4. Lüle içine sızan sayısal dalga (J2)

JET_KABUL J2 ölçütü 1e-6 idi ve tutmadı. İki çözücünün operatörü aynı: tek blok kökünde lüle bloğunun kalıntısı son kolon dışında sıfır, tek blok çözüm aynı alanda küresel Δt ile de 9e-15'te duruyor. Fark, dudaktaki zamana bağlı akıştan geliyor: minmod ileri farkı seçtiği yerde şema merkezîdir ve tek-çift (hücreden hücreye işaret değiştiren) bir dalga süpersonik bölgede bile yukarı akışa yürür. Ardışık adımların ilintisi bu deseni gösterdi (tek kaymada −0,95, çiftte +0,9). Genlik ağla düzenli küçülmüyor: 1,6e-4 (n = 8), 5,1e-5 (n = 16), 5,7e-5 (n = 24), 6,3e-5 (n = 32). Fiziksel geri etki değildir; lüle içi sayılar tek blok çözücüden alınmalıdır.

## 5. HRMA sıvı jeti

| | 0 km kaba | 0 km orta (yayımlanan) | 0 km ince | 10 km kaba | 10 km orta (yayımlanan) |
|---|---|---|---|---|---|
| Hücre / çıkış yarıçapı (toplam) | 16 (18790) | 24 (35736) | 32 (56128) | 12 (30865) | 20 (65634) |
| Adım, süre | 69361, 3 dk | 105191, 13 dk | 140280, 19 dk | 106658, 13 dk | 175819, 31 dk |
| Ortalama penceresi [ms] | 11,5 | 11,5 | 11,5 | 24,0 | 24,0 |
| J1 arayüz akı farkı | 3,2e-16 | 2,1e-16 | 1,7e-16 | 1,7e-16 | 1,1e-16 |
| J2 lüle ⟷ kararlı (≤ 1e-6) | 5,1e-5 KALDI | 5,7e-5 KALDI | 6,3e-5 KALDI | 7,7e-5 KALDI | 5,2e-5 KALDI |
| J3 giren ⟷ çıkan kütle | 2,5e-11 | 2,8e-7 | 1,2e-11 | 3,3e-9 | 1,5e-10 |
| J4 ilk hücre, iki yarı pencere (≤ %3) | %0,9 | %2,7 | %6,0 KALDI | %3,7 KALDI | %1,6 |
| İlk hücre boyu / D_e (bilgi: Prandtl–Pack) | 2,56 (2,83) | 0,57 (2,83) | 0,63 (2,83) | 2,76 (5,93) | 2,49 (5,93) |
| J5 kaba ⟷ orta (≤ %5) | — | %347,5 **KALDI** | — | — | %10,8 **KALDI** |
| Ana şok hücrelerinin dipleri, z/D_e (bilgi) | 3,39 / 5,82 / 8,11 | 3,25 / 5,81 / 8,36 | 3,18 / 3,35 / 5,79 / 8,57 | 3,29 / 8,24 / 13,40 | 3,27 / 8,32 / 9,71 / 13,17 / 14,52 |

Ölçütler `JET_KABUL.md`'de koşumdan önce yazıldı; J2, J5 ve iki sütunda J4 tutmadı.

- **J4/J5 kuralı yanlış yapıyı sayıyor.** Kural "eksen basıncının ilk iki tepesi" diyor. Ağ inceldikçe lülenin kendi iç dalgası (0 km'de z ≈ 0,7 D_e, p < p_a) ayrı bir tepe oluyor ve kural onu şok hücresi sanıyor. Kuralı sonradan değiştirmedim. Bilgi olarak ana şok hücrelerinin dipleri: 0 km'de 3,39 → 3,25 → 3,18, 5,82 → 5,81 → 5,79 ve 8,11 → 8,36 → 8,57 D_e (16 → 24 → 32 hücre); 10 km'de 3,29 → 3,27, 8,24 → 8,32 ve 13,40 → 13,17 D_e (12 → 20). İlk iki hücre %4 içinde oturuyor, üçüncü hücre 0 km'de hâlâ aşağı kayıyor.
- **J2:** §4.
- **0 km ince ağ (32) farklı görünüyor.** Ortalamada z > 3,4 D_e'de eksen boyunca M ≈ 1'lik bir çekirdek var; 16 ve 24 hücrede yok. Eksende aralıklı bir Mach diski de olabilir, HLLC'nin güçlü şokta bilinen bozulması (EULER raporu: duran şokta M ≳ 3,5) da. Aynı ağ, şok çekirdeği yüzlerinde HLL (`--band hll`) ile koşunca çekirdek yok oluyor: z = 4 D_e'de ortalama eksen Mach'ı 32 hücre HLLC'de 1,09, 32 hücre HLL'de 1,95, 24 hücre HLLC'de 1,97. Fiziksel bir disk akı seçimine bu kadar bağlı olmazdı; bu HLLC kusurunu güçlü biçimde gösteriyor, ama tek koşudur. HLL koşusunun dipleri 3,50 / 5,95 / 8,57 D_e.
- **Oturma süresi dar.** 24 hücreli koşuda başlangıç cephesi çıkış yüzünü ~7 ms'de terk ediyor, ortalama 5,7 ms'de başlıyor. Yani son hücrenin ortalamasında ~%10 başlangıç geçicisi var.
- **Görüntü fiziksel mi?** 0 km: dudakta sıkışma, jet boğazlanıyor, eksende basınç 5 p_a'ya çıkan yansıma, sonra tekrarlayan hücreler (aşırı genleşmiş jetten beklenen). 10 km: dudakta genleşme yelpazesi, jet çapı ~1,5 D_e'ye açılıyor, fıçı şoku z ≈ 3,5 D_e'de eksende kapanıyor (eksik genleşmiş jetten beklenen). Hücre boyu Prandtl–Pack doğrusal kuramının altında (0 km'de %10, 10 km'de %15–18); uyumsuzluk güçlü olduğu için kıyas yalnız bilgidir.

Yayımlanan dosyalar: `cikti/jet_sivi_0km.json` (24 hücre), `cikti/jet_sivi_10km.json` (20 hücre); görüntüleri aynı adla `.png`. Dosyalardaki 24 kare (2×2 seyreltme, r ≤ 1,5 D_e) koşunun son durumundan sürdürülerek alındı; `jet_sivi.py` yeniden koşulursa kareler ortalamanın hemen ardından başlar, yani 0,46 ms daha erkendir. 0 km için 32 yerine 24'ü seçmemin nedeni yukarıdaki HLLC çekirdeğidir.

## 6. Kullanım (bağlama kartına)

```python
from hrma_cfd_native import multiblock as mb, solver

# Kararlı lüle. grid: AxisymGrid; U0: (ni, nj, 4) float64
c = solver.AxisymSolver(grid, gamma=g, R=R, P0=P0, T0=T0, Pb=None, viscous=None)
r = c.solve(U0, options=dict(tol_residual=1e-8), progress=f, time_budget_s=60)
r['converged'], r['reason'], r['U'], r['residual'], r['last_rejection']

# Zaman doğru jet. dom: mb.nozzle_plume(...); durum blok listesidir
j = solver.JetSolver(dom, gamma=g, ambient=mb.Ambient(p_a, T_a, R),
                     inlet=dict(R=R, P0=P0, T0=T0))
j.set_state([U_lule, U_jet, U_ortam])
j.advance(t_end=t, max_steps=n, cfl=0.7, average_from=t0, progress=f)
j.state(); j.mean_sum()   # toplam; mean_weight'e bölünür: ρ, u_z, u_r, p, Mach, p/ρ
```

- `progress` tam `False` döndürürse koşu `cancelled` adıyla biter; süre bütçesi `time_budget` verir. İkisinde de dönen alan son sağlam durumdur.
- Viskoz sözlükte varsayılan fizik yoktur: `T_ref, mu_ref, cp, prandtl, viscosity_exponent, wall_thermal, c_visc` zorunludur.
- Başlangıç alanını çağıran verir (`steady._isentropic_initial_state`). Duvara kümelenmiş viskoz koşu Euler alanından başlatılmalıdır.
- Jet üretimi: `jet_sivi.py --altitude-km 0 --cells 24 --out ...`; görüntü: `jet_ciz.py`.
