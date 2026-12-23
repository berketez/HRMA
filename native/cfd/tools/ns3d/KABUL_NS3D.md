# 3B viskoz akış ve SA türbülansı — kabul ölçütleri (koşumdan ÖNCE yazıldı, 22 Ara 2026)

Kaynak: görev kartı (B3v5 S32c-2 / C-5b), `SOZLESME.md`, `SOZLESME_3B.md`. Tutmayan ölçüt gevşetilmez;
raporda adıyla yazılır. "Mertebe" her yerde r = 2 ağ dizisinin son çiftidir.

| No | Ölçüt | Sınır | Yapı |
|---|---|---|---|
| E1 | Euler yolu BİT-AYNI: `Euler3D` kalıntısı ve 10 adımı, değişiklik öncesi eklentiyle aynı girdide | fark tam 0 | ref |
| V1 | Doğrusal alan: hücre gradyanı ve düzgün gerilme altında viskoz kalıntı (iç hücre), çarpık çok bloklu ağ; ölçek = akı × yüz alanı toplamı | ≤ 1e-12 | ref, debug |
| V2 | Serbest akım (sabit hız ve sıcaklık) viskoz payı, çarpık ağ | ≤ 1e-13 | ref, debug |
| V3 | Üretilmiş çözüm (kaynak sympy'den, bükülmüş ağ, sıkıştırılabilir, değişken μ(T)): çözüm hatası L2 mertebesi ρ, u, v, w, p | ≥ 1,9 | ref |
| V4 | Dönme (x çevresinde, rastgele açı): viskoz + SA kalıntısı, değişken başına maks\|Δ\|/maks\|R\| | ≤ 1e-11 | ref |
| V5 | Blok bölme (ikinci yarının dizinleri döndürülmüş): viskoz + SA kalıntısı | ≤ 1e-11 | ref |
| V6 | Korunum: Σ R·V + sınır akıları (viskoz dahil) = 0, göreli | ≤ 1e-12 | ref, debug |
| P1 | Hagen–Poiseuille (gövde kuvvetiyle sürülen boru, tam çevre O-H ağı): hız L2 mertebesi | ≥ 1,9 | ref |
| P2 | Aynı koşu, en ince ağ: duvar kayma gerilmesi ⟷ 2μU_maks/R | ≤ %1 | ref |
| P3 | Aynı boru, sabit duvar sıcaklığı ve düzgün ısı kaynağı: duvar ısı akısı ⟷ q‴R/2 ve merkez sıcaklığı ⟷ q‴R²/4k | ≤ %1 | ref |
| B1 | Blasius düz levha (M = 0,2, laminer): c_f ⟷ 0,664/√Re_x, Re_x = 2e4–8e4 aralığında en büyük fark | ≤ %3 | fast |
| T1 | Duvar uzaklığı: çok bloklu ağda kaba kuvvetle (bütün duvar üçgenleri) fark, göreli | ≤ 1e-12 | ref, debug |
| T2 | SA kaynağı, f_v1, difüzyon katsayısı: 2B `sa_neg.hpp` işlevlerinin aynısı çağrılır (kopya yok) | kaynak bekçisi | — |
| T3 | SA difüzyonu + taşınımı üretilmiş çözüm (donmuş ortalama akış yerine tam bağlı kaynak): ν̃ mertebesi (birinci mertebe taşınım) | ≥ 0,9; ikinci mertebe seçenekte ≥ 1,8 | ref |
| T4 | Türbülanslı düz levha, NASA TMR 2DZP, SA: c_f @ x = 0,97008 (Re_x = 4,8504e6) ⟷ CFL3D 2,70562e-3 (FlatPlate/SA/cf_convergence.dat, 545×385). Bizim model SA-noft2 | %2 içinde (ağ ≥ 96 duvara dik hücre) | fast |
| T5 | Aynı koşu: log bölgesi (30 < y⁺ < 400), u⁺ − (ln y⁺/0,41 + 5,0) en büyük | ≤ 0,3 | fast |
| D1 | 2B viskoz çekirdeğe iniş: laminer ve türbülanslı HRMA sıvı lülesi, 3B dilim ⟷ 2B çözücü (`solver.AxisymSolver`), aynı (x, r) düğümleri: duvar ısı akısı istasyon başına en büyük göreli fark (ilk ve son iki istasyon hariç, ayrıca yazılır) | ≤ %2 (laminer), ≤ %3 (SA) | fast |
| D2 | Aynı koşu: debi | ≤ %0,5 | fast |
| N1 | Newton–Krylov: viskoz ve SA'lı koşuda yoğunluk kalıntısı | ≤ 1e-8 | fast |
| N2 | Bozuk girdi (T_wall yok/≤ 0, Pr ≤ 0, SA'da duvar yok, yanlış şekil, fiziksel olmayan durum) → adlı ret | hepsi | ref, debug |
| K1 | debug yapı (ASan + UBSan + kayan nokta tuzağı): kalıntı, birkaç Newton adımı, SA dahil | hata yok | debug |
| H1 | Hız: hücre başına kalıntı süresi; en çok 500 bin hücrelik nozul koşusu | ölçülür; ≤ 5 dakika hedef | fast |
| M1 | Ters mutasyon: viskoz ve SA kaynağının kopyasında bozmalar | hepsi yakalanır | ref |

Not (sonuç değil, tanım): 3B dilimin kesiti düz kenarlıdır; alanı dairenin sin(Δθ)/Δθ katıdır. D1/D2 dilim açısı ağla küçük tutulur.
