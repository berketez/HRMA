# Hibrit fizik — kabul ölçütleri (model kayıtlara karşı koşulmadan ÖNCE yazıldı)

Tarih: 22 Aralık 2026. Taban: `v309/hibrit-dogruluk` @ `22ba54383`. Sonuç görüldükten sonra eşik
değişmez; tutmayan ölçüt adıyla ve sayısıyla yazılır. Ekler tarihli yeni satır olarak, gerekçesiyle konur.

## Yazım anında bilinenler (körlük beyanı)

- Yasa düzeyinde bilinen: HTPB/N₂O'da ürün çifti (0,132·G^0,555) −%47,6 / medAPE %49,4; öneri çifti
  (0,417·G^0,347) +%6,4 / %6,3 (46 nokta). Parafin/SP-1a: Karabeyoglu +%1, Cardillo −%19, Battista −%42.
- Tek sabit η_c*, bırak-bir-kampanya sınavında kaldı (−%17 / +%21).
- Marxman bağıntısının kaba el hesabı yapıldı (G = 100 kg/m²·s, x = 0,3 m, B = 5): ~0,4 mm/s.
  Yani HTPB/N₂O'da düşük çıkması BEKLENİYOR; kayıtlarla henüz karşılaştırılmadı.
- Sıvılaşan yakıt modeli ve verim modeli hiç koşulmadı.

## Kural

- Hiçbir model katsayısı doğrulama kayıtlarına uydurulmaz. Uydurma yapılan tek yer verim adaylarıdır;
  onlar yalnız dışarıda bırakılan kampanyada skorlanır.
- Anomali bayraklı, kapsam dışı ve metal/karbon katkılı kayıtlar hükme girmez.
- Gözlem birimi kampanyadır; havuz ortalaması yalnız yanında kampanya sayıları varken yazılır.

## Ölçütler

| # | Konu | Ölçüt |
|---|---|---|
| F1 | Güç yasası | Üründeki `RegressionAnalyzer.regression_rate(flux_mode='ox')` ile bağıl fark ≤ 1e-12 (iki HTPB çifti ve parafin) |
| F2 | Marxman + ışınım, denklem | Işınım kapalıyken `0,036·G·Re_x^-0,2·B^0,23` ile bağıl fark ≤ 1e-12; Q_r = Q_c iken artış %35 ± 2 (Majdalani 2020 metni) |
| F3 | Marxman, öngörü | Varsayılan adayı olabilmesi için saf HTPB/N₂O kampanyalarının (Rezaei, Carmicino, Heydari) HER BİRİNDE yanlılık ±%20 içinde VE medAPE'lerin kampanya ortalaması önerilen güç yasasından küçük. Aksi hâlde "yön gösterici, varsayılan değil" |
| F4 | Sıvılaşan yakıt, öngörü | Varsayılan adayı olabilmesi için Karabeyoglu, Cardillo, Battista kampanyalarının her birinde yanlılık ±%20 içinde VE kampanya ortalama medAPE'si SP-1a güç yasasından küçük |
| F5 | Geçerlilik kapısı | Bant dışında `validity.status != 'ok'` ve `reason` dolu; NaN/negatif/None girdi sayı döndürmez |
| Y1 | Yakıt kütle kapanışı | Gaz tarafına verilen yakıt ⟷ geometriden eksilen yakıt: ≤ 1e-10 (tek port, çok port, yanma sonu dahil) |
| Y2 | Düzgün sınır | `RegressionAnalyzer.analyze_regression_vs_time` son port çapına ≤ 1e-3 bağıl |
| Y3 | Bağımsız kapalı form | Toplam akı yasasında (r = a·G_t^n) uzay ortalaması, Karabeyoglu ve ark. 2007 kapalı biçimine ≤ 1e-3 |
| Y4 | Ağ yakınsaması | Hücre ve adım sayısı iki katına çıkınca D_son, O/F_çıkış, kalan yakıt ≤ 1e-3 değişir |
| Y5 | Çok portlu bölüşüm | Özdeş portlarda eşit bölünme ≤ 1e-9; farklı portlarda basınç düşümü artığı ≤ 1e-6 bağıl; debi toplamı ≤ 1e-12 |
| Y6 | Yerel profil | Rezaei'nin kesip ölçtüğü eksenel gerileme profili: bölgesel sapma sayıyla yazılır; ±%10 içinde değilse "profil doğrulanmadı" hükmü |
| V1 | Verim modeli | Bırak-bir-kampanya: dışarıda kalan kampanyaların medAPE ortalaması sabit medyanınkinden küçük VE kampanyaların yarısından fazlasında daha iyi VE her birinde yanlılık ±%5 içinde. Biri tutmazsa nokta modeli REDDEDİLİR, yalnız band yayımlanır |
| V2 | Verim bandı | Öteki kampanyalardan kurulan %90 band, dışarıda kalan kampanyanın kayıtlarının en az %80'ini kapsar (her kampanya ayrı yazılır) |
| S1 | Motor düzeyi, gerileme | Önerilen çiftle Rezaei ve Carmicino'da yanlılık ±%20 içinde |
| S2 | Motor düzeyi, son çap | Rezaei yanlılığı ±%3 içinde |
| S3 | Motor düzeyi, oda basıncı / c* / Isp | Band kullanıldığında ölçülen değerin band içinde kalma oranı ≥ %80; nokta değer (band ortası) yanlılığı kampanya bazında yazılır, geçti sayılmaz |

## Ekler (eşik değişmedi)

- 22 Ara 18:48, verim adayları (hiçbiri henüz koşulmadı): **M0** öteki kampanyaların ortancası (sabit);
  **M1** ayar sabiti olmayan karışma hesabı (portta duvardan verilen yakıtın türbülanslı ışınsal yayınımı +
  art oda; paralel akım c*'ı); **M2** `1−η = k·(1−η_M1)`, k öteki kampanyalardan; **M3** `η = a + b·ln τ_kalma`;
  **M4** `η = a + b·ln(L_port/D̄ + L_art/D_oda)`. V1 her birine ayrı uygulanır.
- 22 Ara 18:48, verim hedefi: c*'ı ölçülmüş kayıtta `c*_ölçüm / c*_kuram(HRMA)` (motoru HRMA'da
  yeniden üretmek için gereken çarpan); c*'ı olmayan Karabeyoglu'nda kaynağın bildirdiği η_c*.
- 22 Ara 18:48, verim bandının tarifi (V2): kampanya ortancaları üstünden t-dağılımlı öngörü bandı,
  `ort ± t₀,₉₅(k−1)·√(s²_arası·(1+1/k) + s²_içi)`; kırpma yok.
- 22 Ara 18:48, F3/F4 için ek görünürlük (hüküm değiştirmez): Marxman modeli yayımlanmış HTPB, HDPE ve
  PMMA/oksijen yasalarına (Zilliac & Karabeyoglu 2006, Tablo 2) karşı da yazılır. HTPB/N₂O'da tutup
  oksijende tutmayan bir model "tesadüfen tuttu" sayılır.
- Bilgi: 18:43'teki duman koşusunda Marxman'ın HTPB/N₂O'da G = 100 kg/m²·s için 0,47 mm/s (ışınımsız) ve
  0,84 mm/s (gaz ışınımlı) verdiği görüldü; kayıtlarla karşılaştırma bundan sonra yapıldı.
