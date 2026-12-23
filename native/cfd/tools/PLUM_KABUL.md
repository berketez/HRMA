# Plüm (dış jet) kabul ölçütleri — COKBLOK

Bu ölçütler koşumdan ÖNCE yazıldı (22 Ara 2026); sonuç bölümü (§5) sonradan eklenir, ölçüt sonuca göre değiştirilmez. Kapsam: üç bloklu ızgara (lüle içi, jet, ortam) + Euler. Türbülanslı karışım tabakası yok; bu yüzden yalnız ilk iki şok hücresi ölçüttür.

## 1. Simge tuzağı

| Simge | Anlamı | Kim kullanır |
|---|---|---|
| M_e, p_e, D_e | lüle ÇIKIŞINDAKİ Mach, statik basınç, çap | Love buna M_j, p_j, d_j der |
| M_j, D_j | p_a'ya TAM genleşmiş jetin Mach'ı ve çapı | Norum–Seiner, Prandtl–Pack |

İkisi karışırsa hücre boyu yanlış çıkar. Bu belgede yalnız tablodaki anlamlar kullanılır.

## 2. Kaynaklar ve erişim

| Kaynak | Birincil metne ulaşıldı mı | Bu belgede kullanılan |
|---|---|---|
| Love, Grigsby, Lee, Woodling, NASA TR R-6 (1959), NTRS 19980228067 | EVET. Yerel PDF; Denk. 1-2 (s. 6) ve Şekil 8a (s. 82) görüntüden okundu | Mach diski uzaklığı, ilk dalga boyu |
| Norum & Seiner, NASA TM-84521 (1982), NTRS 19820025274 | EVET. Yerel PDF; Ek A s. 11 grafiği görüntüden görüldü. Dip konumları önceki turun sayısallaştırmasından (±0,05 D_e) | eksen statik basıncı, β = 1,00 |
| Krist, Biedron, Rumsey, NASA/TM-1998-208444 (CFL3D) | EVET. §6.1.4, Denk. 6-6…6-10 (s. 84-85) | uzak alan koşulu |
| Yoder, NASA/TM-2016-219145 (Wind-US) | EVET. s. 62 | bölge sınırı kuralı |
| Ashkenas & Sherman (1966), x_M/D = 0,67 √(p₀/p_a) | HAYIR — kaynak doğrulanmadı | yalnız ikinci kıyas; ölçüt Love'dur |
| Pack, QJMAM 3(2):173 (1950), L_s = 1,306 D_j √(M_j²−1) | HAYIR (makale). Katsayı burada türetildi (§3, K3) | hafif uyumsuzlukta hücre boyu |
| Blazek, 2. bs. §8.4 (basınç çıkışı) | HAYIR — kaynak doğrulanmadı | bağıntılar uyumluluk özdeşliğiyle sınanır |

Yerel dizin: `/Users/apple/HRMA-kaynaklar/indirilen/`. Not dosyaları: `docs/arastirma/2026-10-05/notlar/LULE-2c/`.

## 3. Kilitli vakalar (hepsi soğuk hava, γ = 1,4)

| Vaka | Girdi | Ölçülen | Beklenen | Tolerans |
|---|---|---|---|---|
| **K1** Mach diski | sonik çıkış, p_e/p_a = 10 (p₀/p_a = 18,93) | x_M: eksende M'nin 1'in altına ilk inişi | Love Şekil 8a: 2,9 D_e (okuma ±0,1). Ashkenas–Sherman 2,92 (doğrulanmadı) | ±%10 |
| **K2** şok hücresi | sonik çıkış, p₀/p_a = 3,247 (p_e/p_a = 1,715, β = 1,00) | eksen basıncının ilk üç dibi | N–S: 0,37 / 1,81 / 3,10 D_e → hücreler 1,44 ve 1,29. Love Denk. 1: 1,31 | ilk dip ±0,10 D_e; hücreler ±%10 |
| **K3** doğrusal hücre | paralel M_e = 2 çıkış, p_e/p_a = 1,1 | eksen basınç periyodu (dipten dibe) | L_s = 1,306 D_j √(M_j²−1) = 2,42 D_e | ±%15 |

K3 katsayısı: p' = 0 sınırlı silindirde doğrusal süpersonik jetin eksenel simetrik modu J₀(j₀₁ r/R) cos(j₀₁ z/(βR)); dalga boyu 2πβR/j₀₁ = (π/2,4048) βD = 1,3063 βD.

Her vakada ayrıca:

- blok arayüzü akı farkı tam 0; duvarlardan kütle akısı tam 0;
- lüle çıkış yüzünden geçen kütle ⟷ lüle girişi ≤ %1 (yakınsama göstergesi);
- ölçülen konumun son iki kayıt arasındaki değişimi raporlanır; oturmadıysa hüküm yazılmaz.

## 4. Ölçüt DIŞI (beyan)

- Üçüncü ve sonraki hücreler: deneyde karışım tabakası hücreleri kısaltır (N–S: 1,44 → 1,11 D_e); Euler bunu vermez.
- Aşırı genleşmiş jet (p_e/p_a < 1): Love'un dalga boyu ile eksen basıncı periyodu iki kat ayrışır (LULE-2c K-5, tanım farkı çözülmedi). Bu rejim için ölçüt konmadı.
- Roket gazı: Love (s. 23, sonuç 6) farklı γ'lı jetlerin benzerliğini yalnız Δγ ≲ 0,1 için verir. γ ≈ 1,2 bu üç vakayla DOĞRULANMIŞ sayılamaz.
- Mach diski çapı, jet sınırı biçimi, taban basıncı: bu kulvarda ölçüt yok.

## 5. Ölçülen sonuç (22 Ara 2026, koşumdan sonra eklendi)

Akı Python HLLC + MUSCL-minmod + JST sensörü; ızgara, hayalet, sınır koşulları yerel modül (`fast` yapı). Komut: `mb_plume_run.py <vaka> --cells <n>`. Hücre sayısı n = çıkış yarıçapındaki hücre. K1 anlık (durağan), K2 ve K3 zaman ortalaması (t* = t a_a/D_e; ortalama t* = 40'tan sonra).

| Vaka | n = 8 | n = 16 | Beklenen | n = 16 farkı | Hüküm |
|---|---|---|---|---|---|
| K1 x_M/D_e | 3,088 | 3,013 | 2,9 | +%3,9 | GEÇTİ |
| K2 ilk dip | 0,74 | 0,76 | 0,37 | +0,39 D_e | **KALDI** |
| K2 1. hücre | 1,320 | 1,341 | 1,44 | −%6,9 | GEÇTİ |
| K2 2. hücre | 1,330 | 1,289 | 1,29 | −%0,0 | GEÇTİ |
| K3 1. hücre | 2,467 | 2,248 | 2,416 | −%6,9 | GEÇTİ |
| K3 2. hücre | 2,502 | 2,373 | 2,416 | −%1,8 | GEÇTİ |

Ek ölçümler (n = 16): arayüz akı farkı üç vakada da 0; lüle girişi ⟷ çıkışı kütle farkı K1 2,6e-9, K2 3,3e-6, K3 4e-16. Son iki kayıt arasında K2 hücreleri 1,339 → 1,341 ve 1,298 → 1,289, K3 hücreleri 2,243 → 2,248 ve 2,357 → 2,373 değişti. Ortalama penceresi K2'de 34,6, K3'te 25,8 t* birimi.

**K2 ilk dip neden kaldı (açık).** N–S Ek A s. 11 eğrisini 300 dpi'de yeniden okudum: ilk çukur İKİZ dipli, ≈ 0,42 ve ≈ 0,74 D_e (aralarında p/p_a ≈ 0,83 tepesi). Euler çözümü tek dip veriyor ve ikincisine düşüyor. İkinci ve üçüncü dipler de deneyden 0,2-0,3 D_e aşağıda, hücre boyları ise tutuyor; yani fark ortak bir kayma gibi. Aynı eğri çıkış düzleminde (x = 0) p/p_a ≈ 1,37 gösteriyor; sonik çıkışta 1,71 beklenir. Bu, prob konum tanımından gelen bir kaymayla uyumlu, ama KANITLANMADI. Ölçüt değiştirilmedi.

**Durağan hâl yok.** Euler jetinin karışım tabakası Kelvin–Helmholtz kararsız:

- Yerel Δt ile K3 (n = 8) 17 400 iterasyonda oturmadı; kütle kalıntısı 0,33 kg/s düzeyinde salındı ve alandaki en düşük p/p_a 0,30'a indi. Aynı ağda zaman doğru koşuda en düşük değer 0,83.
- Ağ inceldikçe salınım BÜYÜYOR: K3 n = 16'da alandaki anlık en düşük p/p_a 0,44-0,60. Anlık alan üçüncü hücreden sonra ağdan bağımsız değil.
- K1 (güçlü Mach diski) iki ağda da durağan.

Sonuç: 20 çap boyunca tek bir "kararlı plüm" görüntüsü bu Euler çözümünden çıkmaz. Ya zaman ortalaması gösterilir ya da türbülanslı karışım (viskoz/SA kulvarı) eklenir.

## 6. Uzak sınırın yeri

Karakteristik koşul düz dalgayı yansıtmaz (ölçülen: genliğin %0,004'ü; 0,2 p_a genlikte %0,3). Silindirik dalgada kuramsal yansıma 1/(2kR)'dir: ölçülen %5,8 (R/σ = 6) ve %3,0 (R/σ = 12); Hankel çözümünün öngörüsü %5,2 ve %2,8. Kurulumda dalga boyu λ olan bir olay için R ≥ λ/(4π·hedef) alınır; %5 hedefi R ≈ 1,6 λ demektir.

Emişte iki kip farklıdır: karakteristik kip kararlı emişte basıncı ρ_a a_a |u_n| kadar, durgun kip ½ρ_a u_n² kadar düşürür. Karışımlı (viskoz) kararlı plümde durgun kip, dalga geçişi önemli zaman doğru koşuda karakteristik kip seçilir.
