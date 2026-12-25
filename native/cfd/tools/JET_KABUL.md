# HRMA sıvı örneğinin gerçek jeti: ölçütler (3.1 SÜRÜCÜ, 22 Ara 2026)

Ölçütler koşumdan ÖNCE yazıldı ve sonuca göre değiştirilmez. Sonuç bölümü (§4) sonradan eklenir.

## 1. Vaka

Girdi `/api/cfd/nozzle` isteğinin aynısı (`tests/cfd_native/test_ortuk_ortak.py` `SIVI_KONTUR`, `SIVI_GAZ`): P0 = 5 MPa, T0 = 3328,4 K, γ = 1,21342, R = 399,76 J/(kg·K), alan oranı 12,0. Tek boyutlu izantropik çıkış: M = 3,448, p_e = 47,4 kPa.

| İrtifa | p_a | p_e/p_a | Rejim |
|---|---|---|---|
| 0 km | 101,3 kPa | 0,47 | aşırı genleşmiş (dudakta eğik şok) |
| 10 km (ISA) | 26,5 kPa | 1,79 | eksik genleşmiş (dudakta genleşme yelpazesi) |

Yöntem: üç blok (lüle içi, jet, ortam), Euler, HLLC + MUSCL-minmod + JST sensörü, SSP-RK2, küresel Δt. Başlangıç: lülede tek blok çözücünün (`solver.AxisymSolver`) yakınsamış alanı, dışarıda durgun ortam.

## 2. Modelin sınırı (beyan)

- Tek gaz: ortam da γ = 1,213 ve R = 399,8 ile taşınır. Ortamın YOĞUNLUĞU ve basıncı ISA havasınınkidir (karışım tabakasının yoğunluk oranı ve şok konumları bunlara bağlıdır); bu yüzden dosyadaki ortam SICAKLIĞI gerçek hava sıcaklığı değildir (T_model = T_hava·287,05/399,76). Ortamın ses hızı gerçeğin √(γ_model/1,4) = 0,93 katıdır.
- Euler: moleküler ve türbülanslı karışım yok. Karışım tabakasındaki girdaplar gerçek türbülans değil, ağın çözebildiği Kelvin–Helmholtz kararsızlığıdır.
- Ard yanma (jetin havayla yanması), donmuş/denge kimyası, ışınım, kurum, yer etkisi ve lülenin dış biçimi yok. Dudak kalınlığı iki hücredir (ağa bağlı); gerçek dudak verilmedi.
- Deniz seviyesinde gerçek lülede akış ayrılması olabilir (p_e/p_a = 0,47). Euler duvarında sınır tabakası olmadığı için ayrılma ÇÖZÜLEMEZ.
- PLUM_KABUL vakaları γ = 1,4 içindir; γ = 1,21 bunlarla doğrulanmış SAYILMAZ.

## 3. Ölçütler

| No | Ölçüt | Eşik |
|---|---|---|
| J1 | Blok arayüzü akı farkı / arayüz akısı ölçeği | ≤ 1e-12 |
| J2 | Zaman doğru koşunun lüle içi alanı ⟷ tek blok kararlı çözüm (son iki kolon hariç; süpersonik ıraksakta dış ortam içeriyi etkileyemez) | değişken başına ≤ 1e-6 bağıl |
| J3 | Lüle girişi ⟷ çıkışı kütle farkı | ≤ 1e-6 bağıl |
| J4 | Ortalama eksen basıncının ilk hücre boyu, ortalama penceresinin iki yarısı arasında | ≤ %3 |
| J5 | Aynı boy, kaba ağ ⟷ orta ağ | ≤ %5; tutmazsa "ağdan bağımsız değil" yazılır |

Bilgi (ölçüt değil): ilk hücre boyu ⟷ Prandtl–Pack 1,306·D_j·√(M_j² − 1). Doğrusal kuram p_e ≈ p_a içindir; burada uyumsuzluk güçlüdür.

## 4. Sonuç (koşumdan sonra eklendi)

Ayrıntı: SURUCU_OLCUM.md §5. Koşulan ağlar: 0 km'de çıkış yarıçapında 16, 24, 32 hücre; 10 km'de 12 ve 20.

| No | 0 km (24 hücre) | 10 km (20 hücre) |
|---|---|---|
| J1 | GEÇTİ (2,1e-16) | GEÇTİ (1,1e-16) |
| J2 | **KALDI** (5,7e-5) | **KALDI** (5,2e-5) |
| J3 | GEÇTİ (2,8e-7) | GEÇTİ (1,5e-10) |
| J4 | GEÇTİ (%2,7) | GEÇTİ (%1,6) |
| J5 | **KALDI** | **KALDI** (%10,8) |

J2'nin dayanağı ("süpersonik ıraksakta dış ortam içeriyi etkileyemez") fizikte doğru, ayrık şemada değildir: minmod'un merkezî kaldığı yerde tek-çift bir sayısal dalga yukarı akışa yürür. J4 ve J5'in ölçüm kuralı ince ağda şok hücresini değil lülenin iç dalgasını saydı; J4'ün geçmesi bu yüzden zayıf kanıttır. Ölçütler değiştirilmedi.

Koşum sırasında çıkış sınır koşulu değişti: ilk koşular `ambient_bc.hpp`'nin geri akış dalıyla ıraksadı, sonuçlar `outlet_backflow='impedance'` ile alındı (SURUCU_OLCUM.md §3).
