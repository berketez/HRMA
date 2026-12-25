# Viskoz + SA'lı çok bloklu jet ve SST-2003m kaynakları: ölçütler (22 Ara 2026)

Ölçütler koşumdan ÖNCE yazıldı ve sonuca göre değiştirilmez. Sonuç §5'e sonradan eklenir.

## 1. Yöntem

- Çok bloklu 2B eksenel simetrik Euler (`solver_multiblock.hpp`, değişmedi) + yeni viskoz akı ve SA taşınımı (`mb_viscous.hpp`). Tek gaz (JET_KABUL §2'deki sınır aynen geçerli).
- SA: `sa_neg.hpp` kaynağı (f_t2 yok). Seçenek: karışım tabakası sıkıştırılabilirlik düzeltmesi SA-comp, sağ yana −C₅ ν̃²/a² (∂u_i/∂x_j)², C₅ = 3,5 (Spalart, AIAA 2000-2306; NASA TMR sayfası 22 Ara 2026'da okundu, tmbwg.github.io/turbmodels/spalart.html).
- SA ν̃ biçiminde (ICCFD7-1902'nin kinematik biçimi) çözülür; ρν̃ biçimiyle süreklilik altında cebirce aynıdır.

## 2. Karışım tabakası verisi

δ_ω = ΔU/|∂u/∂r|_max. Beklenen büyüme: dδ_ω/dx = C_ω · (ΔU/U_c) · Φ(M_c); U_c = (a₂U₁ + a₁U₂)/(a₁ + a₂), M_c = ΔU/(a₁ + a₂) (eşit γ).

| Nicelik | Değer | Kaynak | Durum |
|---|---|---|---|
| C_ω (sıkıştırılamaz) | 0,081–0,091 | Barone ve ark. 2006; Brown & Roshko 1974 | ikincil: Goodson ve ark. 2017 (arXiv 1703.08713) Tablo 2, okundu |
| M_c tanımı | ΔU/(a₁+a₂) | Papamoschou & Roshko 1988 (JFM 197) | aynı ikincil kaynak, Denk. 28 |
| Φ(M_c ≳ 1) | 0,20–0,25 (düzlük) | Papamoschou & Roshko 1988 özeti "≈0,2"; Papamoschou 1987 tezi "≈0,25" | özetler; tam metin OKUNAMADI |
| Φ(M_c) eğrisi | 0,8·exp(−3M_c²) + 0,2 | Dimotakis 1991 | formül hafızadan: **kaynak doğrulanmadı**, yalnız bilgi |

Papamoschou–Roshko düzlüğünün saçılımı için bant ±0,10 genişletildi: [0,10; 0,35]. Bu genişletme mühendislik seçimidir; "tam metin okunmadı"nın bedelidir.

## 3. Jet ve karışım tabakası ölçütleri

Kanonik vakalar: ince halka karışım tabakası (δ_ω ≪ yarıçap), γ = 1,4, eşit sıcaklık, basınç denk, iki akım da sesüstü.

| No | Ölçüt | Eşik |
|---|---|---|
| V1 | Düzgün akışta viskoz + SA kalıntısı | bağıl ≤ 1e-12 |
| V2 | Boru Poiseuille alanında viskoz z-kuvveti ⟷ −4μU/R² (sabit μ, iç hücreler) | bağıl ≤ %1 (24 hücre) |
| V3 | Viskoz akının üç blok toplamı (kütle, z-momentum, enerji): teleskopik | bağıl ≤ 1e-12 |
| V4 | μ = μ_t = 0 sınırında yeni sürücü ⟷ `JetSolver` (10 adım) | bağıl ≤ 1e-12 (`ref`) |
| V5 (22:17'de, koşumdan önce eklendi) | Düzgün boru ağında SA hızı ⟷ var olan `SaNegOperator` (iç hücreler, sabit ρ, ν̃ = ν̃(r), u_z = u_z(r)) | bağıl ≤ 1e-10 |
| V6 (aynı) | Düzgün boru ağında viskoz momentum ve enerji ⟷ var olan `ViscousOperator` (iç hücreler, u ve T z ve r'ye bağlı) | bağıl ≤ 1e-2 (iki ayrık şema farklı olabilir) |
| K1 | M_c = 0,3: SA (düzeltmesiz) C_ω·Φ | [0,065; 0,100] (veri bandı ± %15; Φ(0,3) ayrıca bölünmez) |
| K2 | M_c = 1,0: SA-comp Φ | [0,10; 0,35] |
| K3 | M_c = 1,0: SA (düzeltmesiz) Φ | [0,10; 0,35]; beklenti TUTMAZ (modelde sıkıştırılabilirlik yok), yine de yazılır |
| J1v | Sıvı jeti 0 ve 10 km: blok arayüzünde Euler akı farkı / ölçek | ≤ 1e-12 |
| J3v | Lüle girişi ⟷ çıkışı kütle farkı | ≤ 1e-6 bağıl |
| J6 | Viskoz jette ν̃ ≥ 0 ve μ_t sonlu; koşu iptalsiz biter | evet |

Sıvı jetinde M_c ≈ 2,5'tir (ölçülecek): Papamoschou–Roshko verisinin üst ucunun dışında olabilir. Jetin büyüme hızı bu yüzden BİLGİDİR, ölçüt değildir. Karışım tabakası lüle dudağındaki sınır tabakasıyla başlatılmaz (lüle duvarı kaymalı); ilk ~1 D_e'deki kalınlık modelin değil ağın kalınlığıdır.

## 4. SST-2003m ölçütleri

Kaynak: NASA TMR, tmbwg.github.io/turbmodels/sst.html (22 Ara 2026'da okundu); özgün: Menter, Kuntz, Langtry, "Ten Years of Industrial Experience with the SST Turbulence Model", Turbulence, Heat and Mass Transfer 4, 2003, s. 625–632. 1992 TM-103975 kullanılmaz.

| No | Ölçüt | Eşik |
|---|---|---|
| S1 | C++ kaynak terimleri ⟷ bağımsız NumPy kâhini, 10⁴ rastgele nokta, `ref` | bağıl ≤ 1e-12 |
| S2 | S = Ω = 0'da üretim | tam 0 |
| S3 | Nokta örtük güncellemede k ≥ 0, ω > 0 (rastgele nokta, Δt 1e-9…1e3 s) | her nokta |
| S4 | Düzgün türbülansın sönümü ⟷ kapalı çözüm k = k₀(1+β₂ω₀t)^(−β*/β₂) | ≤ %0,1 |
| S5 | F1 ve F2 ∈ [0, 1]; duvarda → 1, uzakta → 0 | evet |

Ek ölçüt (22:10'da, koşumdan önce eklendi). Düz levha yerine en küçük duvar akışı: tam gelişmiş düz kanal, Re_τ = 1000, tek boyutlu, `kanal.py`; C++ kaynak terimleri + bu betiğin kendi difüzyonu.

| No | Ölçüt | Eşik |
|---|---|---|
| S6 | u⁺ ⟷ ln(y⁺)/0,41 + 5,033 (B: ICCFD7-1902 Denk. 33), 30 ≤ y⁺ ≤ 200, SA ve SST ayrı ayrı | ≤ %5 |
| S7 | Kanal çözümünde k ≥ 0, ω > 0, ν̃ ≥ 0 her düğümde; kütle debisi iki ağda (120 ⟷ 240) | ≤ %1 |

Taşınım (düz levha / tümsek) yetişmezse yalnız kaynaklar + kâhin teslim edilir ve yazılır.

## 5. Sonuç (koşumdan sonra eklendi, 22 Ara 2026)

| No | Ölçülen | Hüküm |
|---|---|---|
| V1 | kütle, momentum, enerji 0; ν̃ 1,0e-18 | GEÇTİ |
| V2 | kuvvet 6,2e-14; viskoz iş %0,13 | GEÇTİ |
| V3 | z-momentum 7,3e-18, enerji 5,9e-18 (tek blok toplamı ≥ 8,9e-4: arayüzden akı geçiyor) | GEÇTİ |
| V4 | alan 4,9e-16, Δt 2,2e-16 | GEÇTİ |
| V5 | SA 5,4e-13; SA-comp 5,4e-13; μ_t bit-aynı | GEÇTİ |
| V6 | z 1,8e-14; r 2,0e-13; enerji 3,3e-15 | GEÇTİ |
| K1 | C_ω·Φ = 0,0695 (h = 0,005), 0,0703 (h = 0,0025) | GEÇTİ (bandın alt yarısı) |
| K2 | SA-comp Φ(1,0) = 0,454 / 0,455 / 0,461 (h = 0,005 / 0,0025 / 0,00125) | **KALDI** (> 0,35) |
| K3 | SA Φ(1,0) = 0,803 / 0,819 (h = 0,005 / 0,0025) | **KALDI** (beklendiği gibi) |
| J1v | 0 km 3,0e-16; 10 km 1,9e-16 | GEÇTİ |
| J3v | 0 km 1,5e-11; 10 km 1,4e-10 | GEÇTİ |
| J6 | ν̃ ≥ 3,2e-5 (0 km), 5,6e-5 (10 km) m²/s; alanlar sonlu; iki koşu da hedef zamana vardı | GEÇTİ |
| S1 | 10⁴ nokta, bütün terimler ≤ 1e-12; `ref` ve `debug` | GEÇTİ |
| S2–S5 | testte (`test_sst_kaynak.py`), `ref` ve `debug` | GEÇTİ |
| S6 | SA %1,6; SST %4,7 | GEÇTİ (SST sınıra yakın) |
| S7 | debi farkı SA %0,04, SST %0,39; k ≥ 1,0e-7, ω ≥ 7,2, ν̃ ≥ 2,0e-5 | GEÇTİ |

M_c taraması (`cikti/tarama.json`, h = 0,005): SA'nın Φ'si 0,79–0,82 arasında, M_c'ye duyarsız. SA-comp 0,76 (M_c 0,3) → 0,455 (1,0) → 0,30 (1,5) → 0,225 (2,0). K2 bandına M_c = 1,5'te giriyor; geçiş deneyin düzlüğünden geç.

Yoğunluk oranı (bilgi, ölçütü yok; h = 0,005): dış akım 7 kat yoğunken (sıvı jetinde ~7) Φ SA'da 0,52 (M_c 1) ve 0,54 (M_c 2), SA-comp'ta 0,28 ve 0,16. Yani model, U_c bağıntısının öngördüğü yoğunluk etkisinin yalnız bir kısmını veriyor; sıcak roket jetinde karışımı AZ tahmin etmesi beklenir. U_c bağıntısının yoğunluk oranına genellemesi Papamoschou–Roshko'nundur, tam metni okunmadı.

Sıvı jeti (yalnız bilgi): `cikti/jet_0km.png`, `cikti/jet_10km.png`. 0 km 16 hücre, 10 km 10 hücre / çıkış yarıçapı; 10 akış süresi oturma, 3 akış süresi ortalama. SA-comp'ta tabaka ilk 5 D_e'de 3–8 hücre: ağ kalınlığa ortaktır.

| Koşu | dδ_ω/dz (1 D_e … 0,9 L) | δ_ω/D_e, 0,9 L | Eksen basıncı dipleri z/D_e |
|---|---|---|---|
| 0 km viskozsuz | 0,025 | 0,361 | 3,42 / 5,82 / 7,94 |
| 0 km SA-comp | 0,037 | 0,399 | 3,33 / 5,64 / 7,77 |
| 0 km SA-comp, 12 hücre (kaba) | 0,037 | 0,428 | 3,20 / 5,53 / 7,80 |
| 0 km SA | 0,153 | 1,126 | 2,98 / 4,74, sonra hücre yok |
| 10 km viskozsuz | 0,003 | 0,238 | 3,18 / 8,15 / 13,26 / 18,23 |
| 10 km SA-comp | 0,022 | 0,517 | 3,18 / 8,20 / 13,14 / 18,09 |

SA (düzeltmesiz) şok hücrelerini ~5 D_e'de söndürüyor; SA-comp 9 D_e'ye kadar taşıyor. Hangisinin gerçek jete yakın olduğu burada ölçülmedi; M_c ≈ 2'de kanonik veriye yakın olan SA-comp'tur.

Neden Φ < 1 iken M_c = 0,3 "geçti" sayılıyor: K1 bandı C_ω·Φ üstünedir ve Φ(0,3) bölünmedi (§3'te önceden yazıldı). SA'nın M_c → 0 değeri kendi başına 0,070'tir; C_ω = 0,086'nın %19 altındadır.

PLUM_KABUL K2 (soğuk hava deneyi, ölçüt orada önceden kilitli) SA-comp ile, 12 hücre (`plum.py`): ilk dip 0,748 (0,37 ± 0,10) **KALDI**; 1. hücre 1,322 (1,44 ± 0,144) geçti; 2. hücre 1,274 (1,29 ± 0,129) geçti. Viskozsuz çözüm 16 hücrede 0,763 / 1,343 / 1,278 idi (SURUCU_OLCUM §2): karışım ilk dibi açıklamıyor. K3 12 hücrede 170 s bütçede t* = 50,7'de, K2 16 hücrede 200 s'de t* = 44,2'de kaldı: hüküm yok.
