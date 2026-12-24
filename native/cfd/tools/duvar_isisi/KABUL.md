# Duvar ısısı (G7): kabul ölçütleri — 24 Ara 2026, koşumdan ÖNCE yazıldı

Taban: `prova/310-sayi` @ 19a6c2d90. Deney: Back–Massier–Gier, JPL TR 32-415 Rev.1, Tablo B-3
(`data/validation/nozzle_back_massier_gier_1964.json`). Ölçüt sonuca göre değişmez; tutmayan adıyla ve
bulunan kökle yazılır. Bugünden önce görülen sayılar: A30'un yakınsamış SST koşuları (268, 262) ve
YAKINSAMAMIŞ SA koşuları (268'de en büyük fark %33, ortalama −%1,7).

**Yakınsamış sayılma:** ortalama akış ve türbülans kalıntısı ≤ 1e-6 (SST'de k ve ω ayrı). Tutmayan
koşunun sayısı ölçüte sokulmaz.

## Ç. Çıkış koşulu (Pb verilen ses altı yüz)
| No | Ölçüt |
|---|---|
| Ç1 | Yeni kipler kapalıyken `ref` yapıda bütün aileler (Euler, laminer, SA, SST) tabanla bit-aynı |
| Ç2 | Akı u_n = 0'ın iki yanında süreklidir: iki yandan sınır farkı → 0 (birim testi, C++ akısından) |
| Ç3 | Giren gazın durma sıcaklığı ortamınkidir (birim testi, ≤ 1e-12); ayrılmalı lülede duvar dibi en yüksek T ≤ 1,1·T0 |
| Ç4 | DLR-TIC, SST, kaba ve orta ağ: yakınsar; x_sep/R* = 6,6 ± %10; iki ağ farkı ≤ %3 |
| Ç5 | Pb'li üretilmiş çözümde (M3 alanı) basınç L2 mertebesi ≥ 1,9 (C1'de 1,59–1,99) |

## S. SA'nın örtük adımı
| No | Ölçüt |
|---|---|
| S1 | Koşu 268, üç ağ (y⁺ ≤ 2 ince ağda): SA yakınsar, ağ başına ≤ 5 dakika |
| S2 | Kök değişmez: eski ve yeni adımın İKİSİNİN de yakınsadığı vakada ν̃ ve U farkı ≤ 1e-6 bağıl |
| S3 | Donmuş ortalama akışta SA tek başına ≤ 1e-8'e iner (köşegen adım değil, denklemin kendisi sınanır) |

## N. En ince ağda Newton (viskozsuz, mertebe 2)
| No | Ölçüt |
|---|---|
| N1 | Back 512×96, 45°–15° 512×96, sıvı C2 512×96, katı 240×48: artık ≤ 1e-8, takılma yok |
| N2 | Yakınsamış kaba ağlarda debi ve itki eskisiyle ≤ 1e-6 aynı (aynı ayrık denklem) |

## I. Duvar ısısı
Giriş: borunun ETKİN boyu, lüle girişinden 1,25 inç önceki momentum kalınlığı deneyin kendi kaydına
(1,50 mm sınıfı, koşu başına tablo değeri) eşit olacak biçimde kaba ağda bir kez bulunur ve öteki
ağlarda DEĞİŞTİRİLMEZ. q_w'ye bakılarak hiçbir girdi ayarlanmaz. Giriş μ_t/μ = 10 (varsayım) kalır.
| No | Ölçüt |
|---|---|
| I1 | Boğazda y⁺ ≤ 2 (en ince ağ) |
| I2 | Üç ağ yakınsar: 268, 262, 278 (150, 75, 251 psia) |
| I3 | q_w, ayrılmamış her tapa: ≤ %21 (kaynağın en büyük hatası); ortalama ≤ %8 |
| I4 | Tepe q: son iki ağ arasında ≤ %5; yeri z/L 0,573 ± 0,03 |
| I5 | θ (girişten 1,25 inç önce) ölçülenin ±%10'unda, üç ağda |

## D. 2B ⟷ 3B
| No | Ölçüt |
|---|---|
| D1 | Aynı lüle, aynı ilk hücre, aynı eksenel ağ, laminer: boğaz q farkı ≤ %5 |

## K. Gösterme kuralı (önceden bağlanan biçim)
1. Aday model: 268, 262 ve 278'in üçünde de yakınsayan ve tapa farkının RMS'i en küçük olan.
2. **Gösterilebilir** denmesi için üç koşunun her birinde RMS ≤ %20 ve ortalama fark mutlakça ≤ %15.
3. Gösterilen band = üç koşudaki bütün tapaların en büyük mutlak farkı, 5'in üst katına yuvarlanmış.
   Band > %40 çıkarsa sayı gösterilmez.
4. Bandın SINAMASI, bağlanmayan koşularda (266 ve 275): tapaların ≥ %90'ı bandın içinde kalmalı.
5. Geçerlilik alanı deneyin gördüğü aralıktır (boğaz Re_D, T_w/T_0, hızlanma sayısı K). Dışındaki motorda
   sayı "yön gösterici" etiketi taşır ve başka hesaba girmez; ağ, y⁺ ya da yakınsama tutmazsa hiç çıkmaz.

## Ek 1 — 24 Ara 08:48, 278 ve 275 koşulmadan ÖNCE yazıldı (yukarıdaki ölçütler değişmedi)
Bu ana kadar görülenler: 268 üç ağda yakınsadı (en ince ağ: ortalama yaklaşık +%4, en büyük %34); 262'nin
yalnız kaba ağı görüldü ve yakınsak bölümde hesap ölçümden %35–90 YÜKSEK. Raporun kendi bulgusu: ~75 psia
altında h türbülanslı düzeyin altına iner (kısmi laminerleşme); 262 tam bu sınırdadır (75,2 psia). SA bu
sönmeyi modellemez. Bu yüzden K.2 büyük olasılıkla 262'de KALIR ve K kuralı "gösterilemez" der.

Ayrı ve daraltılmış ikinci kural (K′), görülmemiş veride sınanmak üzere:
1. Geçerlilik alanı: yakınsak bölümdeki en büyük hızlanma sayısı K ≤ koşu 268'inki (hesaptan).
2. Band yalnız 268'den alınır: en ince ağda bütün tapaların en büyük |farkı|, 5'in üst katı.
3. Sınama 278 ve 275'te (251 ve 254 psia, bu yazılırken hiç koşulmadı): her birinde tapaların ≥ %90'ı
   bandın içinde, RMS ≤ %20, |ortalama| ≤ %15. Biri tutmazsa K′ da "gösterilemez" der.
4. K > alan: sayı "yön gösterici"; yanına 262'de ölçülen sapmanın yönü yazılır.

## Ek 2 — 24 Ara 08:53, yumuşak T_w'li hiçbir SA koşusu ve 275 görülmeden ÖNCE yazıldı
278'in kaba ve orta ağı görüldü: K′ (T_w kırık çizgi) büyük olasılıkla KALIYOR. Sapan tapalar (z/L 0,385;
0,603; 0,693; 0,905), ölçülen T_w'nin komşularından 30–70 °R düşük olduğu tapalardır. Tapalar aynı çevre
açısında değildir (Şekil 3, veri dosyasında açılarıyla): T_w noktalarını birleştiren kırık çizgi hiçbir
azimutta var olan bir eksenel dağılım değildir. Aynı z'deki iki tapa (0,864) ölçülen q'da %13–19 ayrılır.

Üçüncü ve SON kural (K″): K′ ile aynı eşikler (band 268'den; sınama 278 ve 275; ≥ %90, RMS ≤ %20,
|ortalama| ≤ %15), tek fark duvar sıcaklığının A30'da tanımlanmış yumuşak eğrisi (`isi.py::duz_tw`, RMS sapma
15 K; değiştirilmedi). Bu üçüncü denemedir; tutarsa rapor üç denemeyi de yazar. Tutmazsa sayı gösterilmez.
