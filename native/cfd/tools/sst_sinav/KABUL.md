# SST sınavı (A30): kabul ölçütleri — 23 Ara 2026, koşumdan ÖNCE yazıldı

Modeller: SA-neg (`sa_neg.hpp`) ve SST-2003m (`sst.hpp`), A29'un çekirdeği (dal ucu `f8257cfa0`).
Ölçüt sonuca göre değişmez; tutmayan adıyla ve bulunan kökle yazılır. Bant dışı kalan bulgudur,
çekirdek bu kulvarda DÜZELTİLMEZ (düzeltme yama dosyası olur).

**Yakınsamış sayılma (hepsinde aynı):** ortalama akış kalıntısı ≤ 1e-6 ve türbülans kalıntısı
(SST'de k ve ω ayrı ayrı) ≤ 1e-6. Tutmayan koşunun sayısı "yakınsamadı" etiketiyle yalnız bilgi
olarak yazılır; ölçüte sokulmaz (K15). Koşu başına süre ≤ 5 dakika.

## B. NASA TMR tümseği (M 0,2; Re 3·10⁶)
Başvuru: `data/cfd_dogrulama/tmr_tumsek.json`. SA ⟷ `Bump/SA`; SST ⟷ `Bump/SST2003` (aynı sürüm,
SST-2003m). 1409×641 ağ, CFL3D ve FUN3D. İki kodun SST-2003m'de kendi arasındaki farkı %0,3–1,2
(aynı üç istasyon): bizden daha dar bir uyum istenmez.

| No | Ölçüt |
|---|---|
| B1 | En ince ağda c_f, x = 0,6322; 0,75; 0,8678: iki kodun ortalamasından ≤ %5 (SA ve SST ayrı) |
| B2 | c_f, 0,2 ≤ x ≤ 1,4'te 17 istasyon: RMS ≤ %5, en büyük ≤ %10 |
| B3 | c_p, aynı istasyonlar: en büyük mutlak fark ≤ 0,02 |
| B4 | Üç sistematik ağ (r = 2): x = 0,75'te c_f tekdüze; GCI (Fs 1,25) ince ağda ≤ %5 |
| B5 | Model farkının yönü: SST/SA oranı x = 0,75'te < 1 (TMR 0,965), x = 1,0'de > 1 (TMR 1,08) |

## A. Ayrılma: DLR-TIC, NPR 25,25 (`dlr_tic_2007.json`)
x_sep tanımı dosyanınki: en dik duvar basıncı eğiminin teğeti ⨯ tam akış duvar basıncı (aynı ağda,
geri basınçsız koşu). Hesap alanı lüle çıkışında biter; dış akım yoktur (deneyde ortam havası çıkıştan
geri girer). Bu bir model eksiğidir, sonuçla birlikte yazılır.

| No | Ölçüt |
|---|---|
| A1 | SA: x_sep/R* = 6,6 ± %5 → [6,27; 6,93] (çalıştayda SA 6,44–6,87; port aralığı 0,25) |
| A2 | SST: x_sep/R* = 6,6 ± %10 → [5,94; 7,26] (çalıştayda ölçünlü SST 5,86–6,0, yani tipik −%10) |
| A3 | Yön: SST, SA'dan erken ayrılır (çalıştay eğilimi) |
| A4 | Ayrılmadan önce duvar basıncı (x/R* ≤ 6,0): en büyük fark ≤ %7, RMS ≤ %4 |
| A5 | Geri akış bölgesinde en yüksek duvar basıncı / p_a: ölçülen 0,942'nin −%1 … +%5'i |
| A6 | İki ağ arasında x_sep farkı ≤ %3 |

## I. Duvar ısısı: Back–Massier–Gier, koşu 268 (150 psia) ve 262 (75 psia)
| No | Ölçüt |
|---|---|
| I1 | Ağ: boğazda y⁺ ≤ 2 (ilk hücre merkezi), eksenel adım eğriliğe göre |
| I2 | Yakınsama (yukarıdaki tanım). Tutmazsa kökü aranır, sayı yayımlanmaz |
| I3 | q_w, ayrılmamış her tapa: ≤ %21 (kaynağın en büyük hatası); ortalama fark ≤ %8 (boğaz payı) |
| I4 | Tepe q: iki ağ arasında ≤ %5; tepe yeri z/L 0,573 ± 0,03 |

Giriş türbülansı (%5; μ_t/μ = 10) varsayımdır; duyarlılığı bir koşuyla ölçülür (yetişirse).

## K. Karışım tabakası (düzen ve ölçüm `jet_viskoz/tabaka.py`)
SST'nin sıkıştırılabilirlik düzeltmesi (Suzen–Hoffmann; α1 = 1,0, α2 = 0,40, α3 = 0,20; NASA Wind-US
belgesi) çekirdekte YOK; kaynağın geçici kopyasında yazılır ve yama olarak bırakılır.

| No | Ölçüt |
|---|---|
| K1 | SST, M_c 0,3: C_ω·Φ ∈ [0,065; 0,100] |
| K2 | SST + düzeltme, M_c 0,3: aynı bant |
| K3 | SST + düzeltme, M_c 1,0: Φ ∈ [0,10; 0,35] |
| K4 | SST (düzeltmesiz), M_c 1,0: aynı bant; TUTMAMASI beklenir |
| K5 | K3'te h yarıya inince Φ ≤ %5 değişir |
| K6 | Düzeltme kapalıyken yamalı çekirdek bit-aynı; düz levhada (M 0,2) açıkken c_f ≤ %0,5 oynar |

## S. Süre ve sağlamlık
Her koşunun süresi, çevrim sayısı ve son kalıntısı tek tabloda. Öneri ("hangi model hangi durumda
varsayılan") yalnız bu tablodan ve yukarıdaki hükümlerden çıkar.

## Koşumdan sonra eklenen notlar (ölçütler değişmedi)
- Tümsekte duvar x = 1,5'ten 2,5'e uzatıldı: TMR'de orası simetri yoludur, bizde çıkış koşulu yakındı.
- Ayrılmada tanım denetimi: deney tablosuna uygulanan teğet kesişimi 6,53 verir (yayımlanan 6,6).
- Koşu 268 ve 262'de deneydeki 18 inçlik soğutulmuş yaklaşım borusu çözülür (dünkü koşularda 0,5 inçti).
- K6'nın "bit-aynı" koşulu `ref` yapıda aranır: `fast` yapıda derleyici, değişen işlevi başka
  sırayla topluyor; aynı köke 1e-9 bağıl farkla iniliyor (`cikti/sikisma_k6.json`).
- Hüküm tablosu `cikti/hukum.json`: `hukum.py`, `cikti/*.json`den üretir; elle sayı aktarılmaz.

## Sonuçlar (koşumdan sonra; her satırın sayısı `cikti/hukum.json`de)
- **B (tümsek):** SST-2003m B1–B4'ü geçti. SA'nın hükmü `hukum.json`dedir.
- **A (ayrılma):** SST kaba ağda A2 ve A4'ü geçti, A5'te kaldı; orta ağ yakınsamadı (A6 hükümsüz). SA
  yakınsamadı (A1, A3 hükümsüz). Kök: `outlet_state` geri akışta giren gazın hâlini tanımlamıyor
  (`yama/cikis_geri_akis.patch`, taslak). Yamalı yapının satırları `+yama` adıyla ayrıdır.
- **I (duvar ısısı):** SST I1 ve I2'yi geçti, I3 ve I4'te kaldı: hızlanan akışta tabakası sönüyor. SA I2'de kaldı.
  I4'ün tepe yeri T_w'nin kırık çizgisine bağlıdır: yumuşatılınca 0,573 (ölçülen 0,573), ortalama fark −%25.
- **K (karışım):** K1, K2, K5, K6 geçti; K3 ve K4 kaldı.
