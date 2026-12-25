# native/liquid — kabul ölçütleri (koşumlardan ÖNCE yazıldı, 22 Aralık 2026 14:45)

Ölçüt sonucu görmeden sabitlenir; tutmazsa gevşetilmez, sonuç sütununda **TUTMADI** yazılır.
Sıvı çifti belirtilmedikçe su/hava, 20 °C: ρ 998,2/1,204 kg/m³, μ 1,002e-3/1,82e-5 Pa·s, σ 0,0728 N/m (CRC Handbook değerleri).

| No | Sınama | Ölçüt | Kaynak |
|---|---|---|---|
| K0 | PLIC: düz ⟷ ters işlev; Monte Carlo | gidiş-dönüş ≤ 1e-9; MC ≤ 4 standart hata | Scardovelli & Zaleski 2000 |
| K1 | Hacim korunumu (kapalı tank, K3–K7 koşularının hepsi) | \|ΔV\|/V₀ ≤ 1e-6 koşu boyunca; kırpma toplamı ≤ 1e-6 V₀ | tanım |
| K2 | Hidrostatik denge: kubbeli (eğri duvar) eksenel tank, düz yüzey, 1000:1, 1 s | u_max ≤ 1e-4 √(gR); toplam duvar kuvveti = ağırlık, ≤ %1 | analitik |
| K2b | Durağan damla (σ, yerçekimsiz), D/dx = 32 | Δp hatası ≤ %2; sahte kılcal sayı ≤ 1e-3 | Laplace |
| K3 | Baraj yıkılması, n² = 1, a = 2¼ in, cephe Z(T) | Z = 1,44'e göre geçiş süresi farkı: Z ≤ 5 bandında ortalama \|ΔT\|/T ≤ %10 | Martin & Moyce 1952, Tablo 1 |
| K3b | Aynı koşu, sütun tepesi H(τ) | H = 0,78…0,33 bandında ortalama \|Δτ\|/τ ≤ %10 | Tablo 6 |
| K4 | Dikdörtgen tank 1. mod frekansı | ≤ %1 | Lamb/Dodge doğrusal kuram |
| K5 | Silindir eksenel simetrik mod (ξ = 3,8317) | ≤ %1 | doğrusal kuram |
| K6 | Dik silindir yanal mod (3B, m = 1, ξ = 1,8412) ⟷ `hrma/analysis/slosh_analysis.py` | ≤ %2 | HRMA modülü + analitik |
| K7 | Yanal zorlanmış büyük çalkantı | deneyle genlik farkı ≤ %15 | yayımlanmış deney (seçimi aşağıda) |
| K8 | Boşalma süresi, ince levhada yarık, serbest jet | iki yükseklik arasındaki süre ≤ %5 fark, C_c = π/(π+2) | Torricelli + Kirchhoff serbest akım çizgisi |
| K9 | Girdapsız gaz emme kritik yüksekliği | ≤ %15 | Lubin & Springer 1967 |
| K10 | Izgara yakınsaması (K4 ya da K6) | hata ızgara inceldikçe azalır | — |

Gaz emme anı tanımı (K9 ve ürün koşusu): çıkış debisinin gaz hacim kesri ilk kez %1'i geçtiği an.
Kritik yükseklik: o andan hemen önce, tank duvarındaki (dipten etkilenmeyen) sıvı yüksekliği.

K7 seçimi (koşumdan önce): Bäuerlein & Avila, "Phase-lag predicts nonlinear response maxima in liquid-sloshing
experiments", J. Fluid Mech. (2021), arXiv 2011.02726. Tank genişliği 0,5 m, su derinliği 0,4 m, yanal
sinüs uyarı x_a = 0,64 % w = 3,2 mm. Karşılaştırılan nicelik: sıvı ağırlık merkezinin yatay genliği X̂ = x̂/w. Makale
ölçülen noktaları sayı olarak vermiyor; ölçüme oturtulmuş Duffing bağıntısını (denk. 4.9; γ₁ = 8,4e-3, ε = −59,2,
c₁ = 0,3183) ve A = %0,64'te alt kol ile plato durumunda "çok iyi uyum" beyanını veriyor. Ölçüt bu bağıntıya göre,
Ω = 1,00 (plato, X̂ ≈ %3,6) ve Ω = 1,05'te uygulanır.

Sonradan eklenen sınamalar (22 Aralık 2026 15:00; ilk listede yoktu). K6b, K8b ve K8c'nin kaba ızgara
sonuçları bu satırlar yazılırken GÖRÜLMÜŞTÜ; K11 ve K12 koşumdan önce yazıldı:

| No | Sınama | Ölçüt | Kaynak |
|---|---|---|---|
| K6b | K6, doymuş N₂O sıvı/buhar çifti (ρ_g/ρ_l = 0,20) | ≤ %2 | iki akışkanlı kuram, Lamb §231 |
| K8b | Yerçekimsiz yarık: büzülme katsayısı | ≤ %5 | von Mises/Kirchhoff, 0,612 |
| K8c | Yuvarlatılmış çıkış borulu tank, boşalma süresi | ≤ %5 | Torricelli, C_d = 1 |
| K11 | Halka perde sönümü (3B silindir) ⟷ `halka_bafl_sonumu` (Miles 1958) | 0,5–2 kat arası | HRMA modülü |
| K12 | Yanal kuvvet: basınç integrali ⟷ momentum dengesi M g_x − dP/dt | RMS fark ≤ %5 | Newton |

## Sonuçlar (22 Aralık 2026, `fast` yapılandırması; ham çıktı `kanit/verification.jsonl`)

| No | Sonuç | Karar |
|---|---|---|
| K0 | gidiş-dönüş 4e-14; Monte Carlo ≤ 4σ (debug ve ref) | TUTTU |
| K1 | bütün kapalı koşularda en büyük kayma 4,5e-9 V₀; kırpma ≤ 4e-15 V₀ | TUTTU |
| K2 | u_max = 3,7e-7 √(gR); kuvvet/ağırlık 0,9996 | TUTTU |
| K2b | Δp hatası +%0,20 (D/dx = 32), +%0,19 (64); kılcal sayı 1,6e-5 | TUTTU |
| K3 | cephe: ortalama %2,5 / 2,2 / 2,8 (a/dx = 16 / 32 / 64), en büyük tek nokta %5,0 / 4,0 / 6,4. Dik silindir (Tablo 5, eksenel simetrik; ölçüt konmamıştı): ortalama %5,7 | TUTTU |
| K3b | sütun tepesi: ortalama %4,1 (üç ızgarada da) | TUTTU |
| K4 | −%0,12 / +0,13 / +0,06 / +0,05 (nx = 16 / 32 / 64 / 128) | TUTTU |
| K5 | +%0,48 / −0,27 / +0,15 (R/dx = 24 / 48 / 96) | TUTTU |
| K6 | −%0,45 / −0,17 / −0,04 (R/dx = 12 / 16 / 24), kuram gaz yoğunluğunu içerir; HRMA'nın tek fazlı değerine göre −%0,58 / −0,30 / −0,17 | TUTTU |
| K6b | −%2,8 / −1,7 / −1,2 (R/dx = 16 / 24 / 32); düzlemsel eşi −%5,2 / −2,5 / −1,1 / −0,5 (nx = 16…128): birinci mertebe | R/dx = 16'da TUTMADI, ≥ 24'te TUTTU |
| K7 | Ω = 1,00: X̂ = 0,0345 ⟷ 0,0353 (−%2,1; nx = 40'ta −%4,8); Ω = 1,05: 0,0182 ⟷ 0,0188 (−%3,0). Zarf vuruyor (Ω = 1: 0,031–0,039); X̂ uyarı frekansındaki bileşendir | TUTTU |
| K8 | süre −%10,7 / −8,0 / −6,0 (yarı yarıkta 4 / 8 / 16 hücre) | **TUTMADI** |
| K8b | C_c = 0,670 / 0,649 / 0,637 (4 / 8 / 16 hücre) ⟷ 0,612: +%9,5 / +6,1 / +4,0 | 16 hücrede TUTTU, 4 ve 8'de TUTMADI |
| K8c | süre +%6,1 / +4,1 (çıkış yarıçapında 6 / 10 hücre) | 10 hücrede TUTTU, 6'da TUTMADI |
| K9 | emme anındaki düzey ⟷ bağıntı: H_c/d = 1,0 → −%17,8; 1,5 → −%15,9; 2,0 → −%10,2 / −11,0 (çıkış yarıçapında 4 / 8 hücre); 3,0 → −%9,5 | H_c/d ≥ 2'de TUTTU, 1,0 ve 1,5'te **TUTMADI** |
| K10 | K6, K6b, K8, K8b ve K8c'de hata ızgarayla azalır; K4 ve K5 %0,5 altında işaret değiştirir; K3'te en ince ızgara deneye yaklaşmaz (deneyin kendi saçılması düzeyinde) | TUTTU |
| K11 | γ = 0,0368 / 0,0393 (R/dx = 16 / 24) ⟷ Miles 0,0451: 0,82 / 0,87 kat; perdesiz sayısal sönüm 0,003–0,004 | TUTTU |
| K12 | RMS fark %2,1 / 1,8 (R/dx = 12 / 16) | TUTTU |

K9 yorumu: iki etki aynı yönde. (1) Bağıntı nokta kuyu içindir; H_c/d ≈ 1'de çıkışın sonlu çapı kritik yüksekliği
düşürür (aynı türetim v = Q/(2π(z² + d²/4)) ile yapılınca H_c/d = 1'de −%18, 2'de −%4). (2) Ölçütteki tanım gazın
ÇIKIŞA ulaştığı andır; kuramın kritik anı çöküntünün 4H/5'e indiği andır ve daha erkendir. O andaki düzeyin farkı
(ölçüt değil, bilgi): H_c/d = 1,0 / 1,5 / 2,0 / 3,0 → −%5,2 / −10,8 / −2,9 / −1,5. N₂O tankı koşuları H_c/d ≈ 1,1
bölgesindedir: CFD düzeyi bağıntının %18 altındadır (0,0235 ⟷ 0,0288 m).

K9 düzeltmesi (23 Ara 2026, `docs/scofield/raw/OH/V310/besleme-kanal`): yukarıdaki (1) numaralı açıklama ÇÜRÜDÜ. Aynı
çıkış çapında tank/boru yarıçap oranı 10 → 16 → 24 yapılınca fark H_c/d = 1,0'da −%17,8 → −7,6 → −5,2; 1,5'te
−%15,3 → −8,3 → −5,8 olur. Ağ (çıkış yarıçapında 4 / 6 / 9 hücre) en çok 0,7 puan, gerçek su yüzey gerilimi
−%17,7'yi −%21,8'e götürür, yani farkı kapatmaz. Kök, dar tankta düzeyin çöküntü büyürken düşmeye devam etmesidir:
bağıntı sabit düzey (geniş tank) ister. N₂O tankı dar olduğu için orada CFD düzeyi bağıntıdan doğrudur; bağıntı kalan
sıvıyı FAZLA gösterir.

K8 düzeltmesi: 24 hücrede hata −%5,0 (koşudan önce yazılan öngörü −%5,1); mertebe 0,40, Richardson dış değeri +%0,4.
Kök ağdır: keskin kenarda yakınsama yavaştır. Yüzey gerilimi 8 hücrede −%8,0'ı −%9,0 yapar.

K8 yorumu: hata iki parçadır. (1) Keskin kenarda büzülme ızgarayla yavaş yakınsar (K8b: 8 hücrede +%6,1, 16'da +4,0).
(2) Bağıntı h/b ≫ 1 ister; koşu h/b = 10…4'tedir ve jet yarığın altında yerçekimiyle hızlanır: aynı çözünürlükte
süreden geri hesaplanan C_c, yerçekimsiz değerin %2,3 üstünde (0,664 ⟷ 0,649). W/b = 20 (h/b = 20…8) koşusunda bu
fark %0,9'a, süre hatası −%8,0'dan −%6,7'ye iner. Ölçüt gevşetilmedi. Ürün koşularını etkilemez: orada debi verilidir.

Motor tankı koşuları (`tools/engine_tanks.py`, çıktı `kanit/hibrit_*`, `kanit/sivi_*`): doğrulama değil, uygulamadır.

## Kaynak durumu
- Metni okundu: Martin & Moyce 1952 (Tablo 1, 5, 6; taranmış PDF'in OCR metni), Bäuerlein & Avila (arXiv 2011.02726, web özetleyicisiyle; makale metni elle taranmadı), Dodge 2000 (HRMA modülü üzerinden).
- Kaynak doğrulanmadı (künye ve sayı bellekten): su/hava özellikleri (CRC), C_c = 0,612 (von Mises) ve π/(π+2) (Kirchhoff/Lamb), Lamb §231 iki akışkanlı bağıntı (ρ_g → 0 sınırı HRMA modülüyle sınandı), Lubin & Springer 0,69 (türetimle denetlendi), `src/` başlıklarındaki yöntem künyeleri, N₂O buhar viskozitesi.
