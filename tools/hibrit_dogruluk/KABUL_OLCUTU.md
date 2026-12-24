# Hibrit doğruluk — kabul ölçütleri (aday düzeltmeler ölçülmeden ÖNCE yazıldı)

Tarih: 22 Aralık 2026. Taban: `58bd03f42` (3.0.7 + teyit). Bu dosya, aday düzeltmeler
doğrulama kayıtlarına karşı koşulmadan önce commit'lenir; sonuç görüldükten sonra eşik
değiştirilmez. Değişiklik gerekirse yeni satır olarak ve gerekçesiyle eklenir.

## Yazım anında bilinenler (körlük beyanı)

- Taban hücreler biliniyordu: `chamber_pressure` +%15,7 / medAPE %10,9 (n 35),
  `regression_rate` −%24,9 / %36,7 (n 35), `port_diameter_final` −%9,4 (n 18),
  `isp` +%5,9 (n 18), `c_star` −%2,1 (n 18). (Görev metnindeki "dağılım" medyan mutlak hatadır.)
- `docs/arastirma/fizik/A3-hibrit-regresyon.md` (22 Ağu 2026) BAŞKA yasaları (Zilliac &
  Karabeyoglu Tablo 2 satırları, Rezaei Eş. 10) kayıtlara karşı ölçmüştü. Rezaei Eş. 10'un
  havuzda +%5,8 / %6,7 verdiği biliniyordu; aşağıdaki aday (Doran 2007) Rezaei Şekil 11'de
  Eş. 10'a çok yakın çizildiği için HTPB sonucunun yönü tahmin edilebilirdi. Bu yüzden asıl
  sınav Rezaei DIŞINDAKİ kampanyalardır (aşağıda "ayrılmış küme").
- Rezaei Tablo 7'deki lüle çıkış çapı (22,4 mm) okundu; bu değerle Isp HENÜZ koşulmadı.

## Kural

- Hiçbir katsayı doğrulama kayıtlarına uydurulmaz. Aday, yayımlanmış ve kaynağı yazılı bir
  sayı ya da fiziksel bir tanım düzeltmesi olmak zorundadır.
- Geliştirme kümesi: Rezaei 2018 (yürütücünün bugün skorladığı tek HTPB kampanyası).
- Ayrılmış küme (holdout): Carmicino 2013 saf HTPB (n 16) ve Heydari 2017 eksenel enjeksiyon.
  Parafin için ayrılmış küme: Cardillo 2023, Battista 2019 (Karabeyoglu 2003 fitin kendi verisi).
- Anomali bayraklı, kapsam dışı (girdaplı) ve metal/karbon katkılı kayıtlar hükme girmez; ayrı satırda verilir.

## Ölçütler

| # | Aday | Ölçüt | Eşiğin dayanağı |
|---|---|---|---|
| K1 | HTPB/N₂O katsayısı atıf verdiği kaynağın (Doran 2007) sayısı mı | Rezaei Şekil 11'deki Doran eğrisi sayısallaştırılır. Aday çift eğriden en çok %2 sapmalı (G 5-40 g/cm²·s). Sayısallaştırmanın kendisi, aynı şekildeki bilinen Eş. 10 eğrisiyle sınanır ve %1'i aşamaz. Koddaki çift %10'dan fazla sapıyorsa "aktarım hatası" hükmü verilir | Piksel çözünürlüğü (0,00083 mm/s/px) |
| K2 | HTPB/N₂O katsayısı, yasa düzeyi | Ayrılmış kümede her kampanyanın ortalama işaretli hatası ±%20 içinde VE medAPE bugünkünün en çok yarısı | Laboratuvarlar arası regresyon saçılımı ±%20-30 (Chiaverini & Kuo 2007; `arge_uq_tasarim.md` λ_r satırı) |
| K3 | Aynı, motor düzeyi | `port_diameter_final` yanlılığı ±%3 içinde (aşırı düzeltme bekçisi: +%3'ü aşarsa RET) VE `regression_rate` Rezaei alt kümesi ±%20 içinde | Port çapı regresyonun integralidir; %20 hız hatası bu kampanyada ~%4 çap hatasıdır |
| K4 | Yan etki | Parafin `regression_rate` bit aynı; `c_star`, `isp`, `chamber_pressure` hücre yanlılıkları 0,5 puandan fazla kötüleşmez | Katsayı bu zincire girmez; girerse kusur vardır |
| K5 | Rezaei genişleme oranı (yayımlanmış 22,4/8,9 mm) | C_F yanlılığı (Isp·g₀/c*) mutlak değerce küçülür VE ±%3 içine girer. Ortam basıncı ayarlanmaz (kaynak vermiyor), yalnız duyarlılığı yazılır | Isp ölçüm belirsizliği %0,81; lüle kayıp kümesi belirsizliği ~%2 |
| K6 | Boğaz erozyonu | Yayımlanmış grafit bandı ve üssü, iki kampanyada ölçümden çıkarılan Ā_t/A_t0 oranını ±3 puanda vermezse ürün düzeltmesi ÖNERİLMEZ, yalnız ayrıştırma terimi olarak yazılır | Oda basıncı hücresinin medAPE'si %10,9; 3 puandan kaba model yarar sağlamaz |
| K7 | Yanma verimi η_c* | Kampanya dışarıda bırakılarak (LOCO) seçilen tek sabit, ayrılmış kampanyada basınç yanlılığını ±%5'e indirmezse nokta düzeltmesi ÖNERİLMEZ; "bağıntının sınırı" hükmü saçılma sayısıyla verilir | Sıvı/katı hücrelerin yayımlanan yanlılık düzeyi |
| K8 | Port akısı tanımı | Yerel akı integrali ile kaynak fitinin ortalama çap akısı arasındaki fark kapalı formla ölçülür; %2'nin altındaysa kök neden sayılmaz | Rezaei tekrar deneylerinde hız saçılımı %1,6 (Tablo 3) |

Bir ölçüt tutmazsa sonuç gizlenmez: aday "RET" olarak ve sayısıyla rapora yazılır.

## Ekler (ölçümden SONRA yazıldı; hiçbir eşik değişmedi)

- 22 Ara 2026, K1 dayanağı: piksel çözünürlüğü 0,00083 değil 2,0/1198,5 = 0,00167 mm/s/px. Eşik aynı.
- 22 Ara 2026, K5: ölçüt "ortam basıncı ayarlanmaz (kaynak vermiyor)" diyordu. Kayıt denetimi
  sırasında ortam basıncının makalenin kendi Eş. 4'ünden çıktığı görüldü (0,872 ± 0,007 bar, 30 test).
  Bu değer C_F'e bakılarak seçilmedi ve C_F sapmasını BÜYÜTÜYOR. K5 iki hâlde de raporlanır
  (yalnız ε; ε + ortam); hüküm ikisinde de aynıdır: RET.
- 22 Ara 2026, K6: Rezaei'nin c*'ı sabit nominal boğazla hesaplanmış çıktı; bu yüzden erozyon
  oranı o kampanyadan ölçülemiyor. Ölçüt "iki kampanyada" dediği için sağlanamamış sayılır.
- 22 Ara 2026: ayrılmış kümeye üçüncü sınav olarak Carmicino (motor düzeyi) ve Cardillo (motor
  düzeyi, parafin) eklendi; koşulabilmeleri için boğaz ve port çapı kaynak denklemlerinden çıkarıldı.
