# Duvar ısısı örnek motorlarda (H10): kabul ölçütleri — 24 Ara 2026 10:30, koşudan ÖNCE yazıldı

Taban: `prova/310-sayi` @ 8a582479a. Bilinen (G7): kaba ağda sıvı 1,4e-5'e iniyordu, hibrit 6e-5'te, katı
1e-2'de kaldı. Aşağıdaki kural G7'nin kuralıdır; burada gevşetilmez.

## Gösterme kuralı (değişmez)
Akış ve türbülans kalıntısı ≤ 1e-6 · üç ağ · boğazda y⁺ ≤ 2 (en ince ağ) · son iki ağın tepe akısı farkı ≤ %5.
Hüküm en iyi hâlde "yön gösterici". Deney sapması (−%16…+%39) koşullarıyla yazılır.

## Örnek motorlar
| No | Ölçüt |
|---|---|
| M1 | İstek, bugünkü örnek projelerin (`examples/`) ekrandan giden gövdesidir (kontur, gaz, T_w); elle değiştirilmez |
| M2 | Üç motorun her biri kuralı geçer; motor başına üç ağ toplamı ≤ 300 s (yüklü makinede ölçülür, yük yazılır) |
| M3 | Algoritma ayarı kökü değiştirmez: aynı kaba ağda iki ayrı yoldan yakınsayan çözümün q dizisi ≤ 1e-3 bağıl aynı |
| M4 | Koşu 268 lülesi (sınanmış vaka) yeni ayarla da geçer; üç ağın tepe akısı G7'dekinden (1,105 / 0,968 / 0,947 MW/m²) ≤ %0,1 ayrılır |
| M5 | Yakınsatmak için denklem, sınırlayıcı, mertebe ya da türbülans modeli DEĞİŞTİRİLMEZ; değişirse deney kıyası yeniden koşulmadan sayı gösterilmez |

## Duvar sıcaklığı eğrisi
| No | Ölçüt |
|---|---|
| T1 | Eğri sabitse sonuç tek değerli istekle aynıdır (her dizi ≤ 1e-12 bağıl) |
| T2 | Eğri soğutma hesabının kendi istasyonlarından gelir; istasyonların kapsamadığı z için uydurma yok (adlı ret ya da uç değer + ekranda söz) |
| T3 | Bartz eğrisi aynı T_w eğrisiyle hesaplanır; hüküm T_w/T0'ı bütün duvarda en küçük ve en büyük değeriyle denetler |
| T4 | Bozuk eğri (boy, sıra, sonlu değil, T_w ≥ T0) adlı ret alır |

## Karar (60. dakika, 11:25)
Üç örnekten en az ikisi kuralı geçerse ekran açılır; geçmeyen motorda sayı yerine neden yazar. Geçmezse ekran
kapalı kalır, "Isıl" ekranındaki Bartz sonucunun yanına ölçülmüş sınır tek cümleyle yazılır (yama), kök raporlanır.

## Ekran (yalnız açılırsa)
| No | Ölçüt |
|---|---|
| E1 | TR ve EN, 1440, 1280, 720: taşma, üst üste yazı, 12 px altı yazı yok; görüntüye gözle bakılır |
| E2 | `test_ui_cidar_isi.py` ve `test_ui_analiz_rotalar.py` yeşil |
| E3 | Oturmayan motorda hiçbir yerde ısı akısı sayısı yok, neden adıyla var |
| E4 | İlerleme gerçek: kaçıncı ağ ve o anki kalıntı; uydurma yüzde yok |
