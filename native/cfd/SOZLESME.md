# native/cfd — paralel kulvar sözleşmesi (22 Ara 2026)

Amaç: 3.1'in C++ 2B eksenel simetrik CFD çekirdeği. **Ürüne bağlama YOK** (`hrma/`, `app.py`, arayüz, paketleme bu turda değişmez); bağlama en son, ayrı kartta.

## Yerleşim (hepsi float64, C-bitişik)
- Durum `U[4][ni][nj]` SoA: ρ, ρu_z, ρu_r, ρE (Python kâhini `(ni,nj,4)`; dönüşüm bağlamada). ν̃ taşınırsa ayrı dizi `rnu[ni][nj]`.
- Hücre dizini `i*nj + j`; j = 0 eksen, j = nj−1 duvar; i = 0 giriş.
- Metrikler Python `AxisymGrid` alanlarıdır ve birebir girdi alınır: `Z,R (ni+1,nj+1)`, `volume (ni,nj)`, `area_planar (ni,nj)`, `face_i (ni+1,nj,2)`, `face_j (ni,nj+1,2)`, `z_centers`, `r_centers`. Yüzey vektörleri 2π İÇERİR ve +i / +j yönlüdür.
- Kalıntı işareti Python ile aynı: `residual_axisym` ne döndürüyorsa o.
- Ortak görünüm tipi `src/axisym_view.hpp` (EULER kulvarı yazar). Öteki kulvarlar onu BEKLEMEZ: kendi başlıklarında ham işaretçi + ni, nj alır.

## Kurallar
- Yeni çekirdek = yeni `.hpp` + `bind_<ad>.cpp` (`REGISTER_BINDINGS`). `CMakeLists.txt`, `bindings.cpp`, `registry.hpp`, `state.hpp`, `fpe.hpp`, `span_checked.hpp`, `selftest.cpp`, `derle.sh` DEĞİŞMEZ.
- Kâhin: `hrma/cfd/*.py` (main). Aynı girdide `ref` yapılandırmasında göreli ≤ 1e-12 (yuvarlama birikimi gerekçelendirilir). Bilerek ayrılan yer yazılır ve analitik/deneysel ölçütle savunulur.
- Fail-closed: NaN, negatif basınç, bozuk boyut → adlı istisna. Sessiz düzeltme yok.
- Sıcak döngüde bellek ayırma yok.
- ÇOK ÇEKİRDEK: paralel döngü yalnız `src/par.hpp` ile yazılır (`std::thread`, OpenMP, `reduction` başka dosyada yok; bekçi `test_paralel.py`). Sonuç iş parçacığı sayısından bit düzeyinde bağımsızdır: parça sayısı yalnız iş miktarından çıkar, her parça yalnız kendi öğelerine yazar, toplam `par::sum` ile parça sırasında alınır, işçiye özel önbellek `par::PerThread` ile verilir ve parçadan parçaya değer taşımaz. Python geri çağırması bölge içinde yapılmaz.

## Türbülanslı kararlı koşu ve ses altı çıkış (G7, 24 Ara 2026)
- `AxisymSolver.solve(coupled=…)`: `sa_implicit='sweep'` (ν̃'nin bütün türevleri örtük, iki yönlü), `anderson=m`, `anderson_start`, `anderson_relax` (dış çevrimin hızlandırması, `anderson.hpp`). Varsayılan eski yoldur (`'line'`, 0). Kökü değiştirmezler. Soğuk duvarlı motorda ayar `hrma/cfd/wall_heat.py` `COUPLED`tadır.
- `options={'max_reliefs': n}` (0–3): plato/duruşta CFL tavanı 1e3, 3e2, 1e2'ye indirilip aynı alandan sürdürülür.
- `AxisymSolver(outlet_flux='pressure', outlet_ambient_T0=T)`: Pb çıkış akısına doğrudan yazılır, giren gaz ortam haznesindendir. Sıcaklık verilmemişken geri akış olursa adlı ret.
- Duvar ısı akısı yalnız `hrma/cfd/wall_heat_gate.py` hükmüyle yayımlanır.
