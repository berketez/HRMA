# 3B Euler çekirdeği — ölçüm kaydı (22 Ara 2026)

**Güncelleme (23 Ara 2026):** duvar kapanışı (L2) ve iç şoklu lüle `OLCUM_ONARIM.md`'de yeniden ölçüldü.

Ölçütler: `KABUL_3B.md` (koşumdan önce). Testler: `tests/cfd_native/test_e3_{ortak,geometri,aki,cozucu}.py`.
Araçlar: `lule_kiyas.py` (L1, L2), `hiz_olc.py` (H1). Makine paylaşımlı (yük 37–46, 14 çekirdek): hız
satırları İŞLEMCİ süresidir, duvar saati değildir.

## Doğrulama
| Ölçüt | Sonuç |
|---|---|
| G1 kapanış | en büyük 3,0e-16 (altı ağ) |
| G2 hacim / yüz vektörü ⟷ kâhin | 8,9e-16 / 3,7e-16; O-H toplam hacim ⟷ çokgen kesitli dönel cisim 1,1e-16 |
| G3 bozuk ağ | 18 bozukluk türünün hepsi kendi koduyla ret |
| S1 serbest akım | ref, debug, fast: en büyük 9,4e-17 |
| S2 katı dönme | x çevresinde 1,3e-15 altında (üç sınırlayıcı); rastgele Q'da birinci mertebe ve sınırlayıcısız 2,0e-15 altında; **minmod 4,4e-2 (KALDI)** |
| S3 / S4 dizin değişimi / blok bölme | 5,6e-16 altında (HLL bandı açık, şoklu alan) |
| K1 kâhin | 18 vaka, en büyük 2,8e-15; Δt 7,5e-16; 10 adım 2,1e-15 |
| K2 2B indirgeme | 1,9e-16 |
| D1 Sod | L1(ρ) = 0,00824 (sınır 0,0095); mertebe 0,86 (sınır 0,8) |
| D2 yönler arası | 6,1e-14 |
| D3 kaymalı ağ | 0,00889 (sınır 0,01425) |
| D4 üretilmiş çözüm, sınırlayıcısız (6³…48³) | L1 2,40 · L2 2,40 · L∞ 2,42 (ağ çiftlerinde 2,73 → 2,65 → 2,40: 2'ye iniyor) |
| D5 minmod | L1 2,01 (L2 2,02 · L∞ 1,83) |
| D6 korunum | 1,8e-16; kapalı yüzde kütle ve enerji akısı tam 0 |
| N1 kök | kalıntı 1,5e-11; aynı alan NumPy kâhiniyle 1,5e-11 |
| N2 | iptal, süre, adım, çağrı bütçesi, bozuk başlangıç ve 10 hata türü adıyla |

## Lüle (sıvı örnek), 2B'ye göreli fark
| Ağ | Debi | Vakum itkisi | Duvar p, en büyük | Duvar p, ortalama |
|---|---|---|---|---|
| dilim 30×6×3 (15°) | −%1,136 | −%1,112 | %1,459 | %0,523 |
| dilim 60×12×6 (7,5°) | −%0,280 | −%0,271 | %0,335 | %0,125 |
| dilim 120×24×12 (3,75°) | −%0,070 | −%0,067 | %0,088 | %0,032 |
| O-H 30, 6, 3 | −%1,282 | −%1,494 | %2,773 | %1,416 |
| O-H 60, 12, 6 | −%0,333 | −%0,414 | **%1,523** | %0,505 |
| O-H 120, 24, 12 | −%0,089 | −%0,122 | **%0,732** | %0,168 |
| O-H 200, 40, 20 (960 000 hücre) | −%0,036 | −%0,052 | %0,328 | %0,081 |

- Dilimdeki farkın neredeyse tamamı geometridir: sin(Δθ)/Δθ − 1 = −%0,285 (7,5°), −%0,071 (3,75°).
- O-H'de en büyük duvar farkı boğazın hemen ardındaki istasyondadır (60'ta x = 0,0630 m, 120'de 0,0617 m).
  O hücrede 2B'nin kendi hatası da büyüktür: 60×12 ⟷ 240×48 duvar basıncı farkı %22 (kontur köşesi).
  120'de %0,5'i yalnız bu istasyon aşar (1/120), 60'ta 38/60 istasyon aşar.

## Yöntem kararları (ölçümle)
- **Hız takımı.** minmod bileşen bileşen çalışır. Sabit Kartezyen (y, z): basıncın θ yayılımı 1,3e-3. Yüz (n̂, t̂1,
  t̂2) takımı: yayılım 2e-9 ama boğazdaki duvar hücresinde 2B'den %1,3 ayrılık. Seçilen (x̂, ê2, ê3): yayılım 1,3e-9,
  ayrılık %0,22 (hücre basıncı).
- **Önkoşul.** Skaler köşegenli Rusanov süpürmesi: 60×12×6 dilimde 6009 çağrıda 1e-10'a inmedi (en iyi ayarla 2291).
  Akı vektörü bölmeli 5×5 blok süpürme: 414.
- **Sensör işareti.** Durgun bölgede yuvarlama artığı hızın işareti "sıkışma" kararını çeviriyordu: dönük Sod tüpü
  eksenel tüpten 3e-3 ayrıldı. |M| ≤ 1e-10 sıfır sayılınca 6e-14.

## Ters kanıt
Kaynağın kopyasında 13 bozma (dönüş yönü, hayalet katman sırası, ters teğet, Δt'de k yönü, ê3 işareti, geri dönüş
işareti, φ kayması, HLL bandının tek yanı, komşu ν'nün alınmaması, duvar normal işareti, girişte teğet hız …):
13/13 kâhin testini düşürdü (fark ≥ 0,17 ya da adlı istisna).

## Şoklu lüle (ölçüt değil, sınır)
Aynı lüle, 60×12×6, p_çıkış = 0,4 p0 ve 0,2 p0, HLLC ve HLL bandı: beş Newton–Krylov ayarının (varsayılan, CFL tavanı
1000 ve 100, yavaş CFL artışı, uzun başlangıç) HİÇBİRİ 1e-8'e inmedi; hepsi `cfl_floor` ya da `max_steps` ile durdu, en
iyi kalıntı 3,0e-4. Yerel Δt'li SSP-RK2 de 15 s'de (~8 000 adım) oturmadı (en iyi 4,5e-5, salınıyor). 2B çözücü
0,4 p0'da varsayılan ayarla aynı biçimde durdu (`cfl_floor`; HLLC 1,8e-2, HLL bandı 2,1e-3). İç şoklu kararlı çözüm YOK.

## Kaba ağdan başlatma (`ag_dizisi.py`)
O-H 30 → 60 → 120 (ara düzeyler 1e-4, son düzey 1e-8): 120'de 407 → 363 çağrı, dizi toplamı 41,6 → 36,8 s işlemci
(%12). Kazanç küçük: süreyi başlangıç değil son yakınsama belirliyor.

## Hız (`fast`, tek iş parçacığı, işlemci süresi)
- Kalıntı: 97–105 ns/hücre (pürüzsüz), 117–128 ns/hücre (şoklu, HLL bandı açık); 262 144 hücrelik bükülmüş kutu.
  SSP-RK2 adımı iki kalıntı çağrısıdır.
- Kararlı çözüm (1B başlangıçtan, kalıntı 1e-8), O-H lüle:

| Hücre | Kalıntı çağrısı | İşlemci süresi | Hücre × çağrı başına |
|---|---|---|---|
| 207 360 | 407 | 39–41 s | 463 ns |
| 960 000 | 924 | 446 s (duvar 486 s) | 503 ns |

  960 000 hücrede pay: kalıntı 108 s, önkoşul 183 s, kalanı (GMRES dikleştirme, normlar) ~155 s. Bellek 3,4 GB.
  207 360 hücrede 1e-6'ya 263, 1e-5'e 141 çağrı yeter.
- `krylov_dot_seritli.patch` (uygulanmadı): `implicit::dot` tek şeritli toplam olduğu için vektörleşmiyor; sekiz
  şeritle aynı koşu 39,1 → 32,7 s, çağrı sayısı 407 → 406. 2B sonuçlarını yuvarlama düzeyinde değiştirir.

## Öteki kulvarın ağları (`v35/cfd3b-ag`, 54f45f045 + işlenmemiş değişiklik; dosyadan okundu)
Değişiklik gerekmeden kabul edildi ve çözüldü (`ref`): nozul tam çevre 17 952 hücre (162 çağrı), 1/6 sektör 4 896
hücre (190 çağrı), tam çevre 107 520 hücre (230 çağrı); 2B 240×48'e karşı debi −%0,81 / −%0,74 / −%0,31, itki
−%1,37 / −%1,23 / −%0,48. Lüle + jet ağı (18 blok, 37 arayüz, 46 720 hücre) 10 km ortamında zaman doğru 1428 adım
yürüdü (t = 0,46 ms; jet çıkışa varmadı, plüm doğruluğu ÖLÇÜLMEDİ).
