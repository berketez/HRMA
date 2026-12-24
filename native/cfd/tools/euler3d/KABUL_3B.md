# 3B Euler çekirdeği — kabul ölçütleri (koşumdan ÖNCE yazıldı, 22 Ara 2026)

Kaynak: görev kartı, `SOZLESME_3B.md`, B3v5 kartları S32a-1…3 ve S32b-2. Tutmayan ölçüt gevşetilmez;
raporda adıyla yazılır. "Ölçekli" ne demek, her satırda verilir.

| No | Ölçüt | Sınır | Yapı |
|---|---|---|---|
| G1 | Hücre kapanışı: maks \|Σ S\| / (hücrenin en büyük yüz alanı), bükülmüş ağlar | ≤ 1e-14 | ref, debug |
| G2 | Hacim: çekirdek ⟷ NumPy kâhini (bağımsız tetrahedron toplamı), göreli | ≤ 1e-12 | ref, debug |
| G3 | Kaplama: her sınır yüz hücresi tam bir arayüz/yama; boşluk, çift kapsama, oturmayan arayüz, sol elli blok, sıfır hacim → adlı ret | hepsi ret | ref, debug |
| S1 | Serbest akım (çarpık, çok bloklu, dönük arayüzlü ağ): maks \|Σ F·S\| / (akı ölçeği × hücrenin yüz alanı toplamı); akı ölçeği (ρa, ρa², ρa², ρa², ρa³), a = \|u\| + ses hızı | ≤ 1e-13 | ref, debug, fast |
| S2 | Katı dönme: R(Q·ağ, Q·U) ⟷ Q·R(ağ, U), rastgele Q; değişken başına maks\|Δ\|/maks\|R\| | ≤ 1e-11 | ref |
| S3 | Eksen değişimi: blok dizinleri (i,j,k) → (j,k,i) | ≤ 1e-12 | ref |
| S4 | Blok bölme: aynı ağ tek blok ⟷ iki blok (ikincisi döndürülmüş dizinlerle), şoklu durumda, akış HLL bandı açıkken | ≤ 1e-12 | ref, debug |
| K1 | NumPy kâhini: kalıntı (minmod, sınırlayıcısız, birinci mertebe; HLLC, HLL bandı; bütün yama türleri; dönük ve periyodik arayüz), Δt, 10 adım SSP-RK2 | ≤ 1e-12 | ref, debug |
| K2 | Akı: 2B çekirdeğe indirgeme (üçüncü hız 0, normal düzlemde) | ≤ 1e-14 | ref |
| D1 | Sod: x, y, z eksenleri ve rastgele dönük tüp; L1(ρ) `tests/cfd/test_sod.py` sınırları (N = 100) ve mertebesi (100 → 400) | aynı sınırlar | ref |
| D2 | Sod, yönler arası fark (maks\|Δρ\|/maks ρ) | ≤ 1e-11 | ref |
| D3 | Sod, düzleme eğik (kayma dönüşümlü) ağ: L1(ρ), N = 100 | ≤ 1,5 × D1 sınırı | ref |
| D4 | Üretilmiş çözüm (kaynak sympy'den, bükülmüş eşleme, 4 ağ, r = 2): L1, L2 ve L∞ mertebesi, son çift, sınırlayıcısız | ≥ 1,9 | ref |
| D5 | Aynı üretilmiş çözüm, minmod: L1 mertebesi, son çift | ≥ 1,9 | ref |
| D6 | Korunum: \|Σ R·V + net sınır akısı\| / Σ\|sınır akısı\| | ≤ 1e-12 | ref, debug |
| N1 | Newton–Krylov kökü: kalıntı ≤ 1e-10; dönen alan NumPy kâhiniyle ölçülünce de ≤ 1e-9 | | ref |
| N2 | İptal, süre bütçesi, yakınsamama, fiziksel olmayan durum: adıyla biter; dönen alan fizikseldir | | ref, debug |
| L1 | HRMA sıvı örneği (`sivi_vaka`), 3B dilim ⟷ 2B `solver.AxisymSolver`, aynı (x, r) düğümleri, Δθ ağla birlikte yarılanır (60×12 ⟷ 7,5°; 120×24 ⟷ 3,75°): debi, vakum itkisi, duvar basıncı (hücre başına en büyük göreli fark) | 60×12'de üçü de ≤ %0,5 ve her inceltmede azalan | ref ya da fast |
| L2 | Aynı nozul, tam çevre O-H ağı (eksende tekillik yok): debi, itki, duvar basıncı (θ ortalaması; en büyük) 2B'ye karşı | aynı çözünürlükte ≤ %0,5 ve azalan | fast |
| H1 | Hız: hücre başına kalıntı süresi ve 1 milyon hücrede kararlı çözüm tahmini | ölçülür (ölçüt yok) | fast |

İtki = çıkış sütunu hücre değerleriyle Σ (ρ u_x (u·S) + p S_x); 2B ve 3B'de AYNI formül. Debi = çıkış yüzü kütle
akısı (çözücünün kendi akısı). 3B dilim değerleri 2π/Δθ_toplam ile çevreye tamamlanır.

Not (sonuç değil, geometriden): düz kenarlı dilimin kesit alanı dairenin sin(Δθ)/Δθ katıdır: 7,5°'de −%0,285,
3,75°'de −%0,071. L1'in alt sınırı budur; ağ inceldikçe Δθ² ile kapanır.
