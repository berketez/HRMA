# Hibrit doğruluk: sapmanın kökü ve düzeltme önerisi

22 Aralık 2026 · dal `v309/hibrit-dogruluk` · taban `58bd03f42` (3.0.7 + teyit) · ürün koduna dokunulmadı.
Ölçütler ölçümden önce yazıldı: [KABUL_OLCUTU.md](KABUL_OLCUTU.md). Kayıt kayıt sayılar: [KAYIT_TABLOSU.md](KAYIT_TABLOSU.md).
Aksi yazılmadıkça hata = (tahmin − ölçüm)/ölçüm; "yanlılık" ortalama, "medAPE" medyan mutlak hata.

## 1. Sonuç

1. **HTPB regresyon katsayısı yanlış aktarılmış.** Koddaki `0,132·G^0,555`, atıf verdiği kaynağın
   (Doran ve ark. 2007, HTPB/N₂O) sayısı değil. O kaynağın eğrisi Rezaei 2018 Şekil 11'de çizili;
   sayısallaştırınca `0,4165·G^0,3470` çıkıyor, yayımlanan ikincil değer `0,417·G^0,347`. Eski çift bu
   eğrinin %32-54 altında. Regresyon ve son port çapı sapmasının kökü bu.
2. **Rezaei kayıtlarında dört veri kusuru var.** Basınç gösterge basıncı (mutlak sanılmış), 13 testte boğaz
   8,9 değil 9,0 mm, test 67'nin c*'ı 1487 değil 1587 m/s, lüle çıkış çapı makalede yazılı ama kayda girmemiş.
   Düzeltince bu kampanyanın basınç sapması +%3,7'den −%0,4'e iniyor. Sıfıra bu kadar yakın olmasında birbirini götüren
   iki terimin payı var (verim ve C_D +%4,6, kuramsal c* açığı −%4,8; §3).
3. **Kalan basınç sapması yanma verimidir ve öngörülemiyor.** Dört kampanyada HRMA'nın kuramsal c* zinciri
   −%0,4 ile +%28,4 arasında sapıyor. Fark ölçülen η_c* ile kapanıyor; fakat bir kampanyanın verimini
   ötekilerden kestirmek −%17 / +%21 hata veriyor. Bu, bağıntının sınırı; düzeltme önermiyorum.
4. **Rezaei'deki Isp sapmasının (+%5,9) kökü bulunamadı.** Bağımsız Cardillo kampanyasında HRMA'nın itki
   katsayısı ölçülen basınçta +%2,1 (medAPE %3,3) çıkıyor; yani sapma C_F modelinin geneline ait değil.

| Hücre (yürütücünün ana katmanı) | n | Bugün yanlılık / medAPE | Öneriyle |
|---|---|---|---|
| `regression_rate` | 35 | −%24,9 / %36,7 | **+%0,7 / %4,7** |
| `port_diameter_final` | 18 | −%9,4 / %10,1 | **+%0,15 / %0,8** |
| `chamber_pressure` | 35 | +%15,7 / %10,9 | +%13,6 / %6,5 |
| `isp` | 18 | +%5,9 / %5,0 | +%5,9 / %5,9 |
| `c_star` | 18 | −%2,1 / %3,3 | −%2,4 / %3,6 |

Bugünkü sütun, 3.0.6 teyidindeki sayıları birebir yeniden üretiyor. (Görev metnindeki "dağılım", medAPE'dir.)

## 2. Uyarlama verisi ile bağımsız kayıtlar ayrı

`regression_rate` hücresindeki 35 kaydın 17'si (Karabeyoglu 2003) parafin fitinin kendi verisidir. Yürütücüde
bağımsız kalan tek kampanya Rezaei'dir. Bir kampanyadan belirsizlik çıkmaz, bu yüzden iki kampanya daha
koşulabilir hâle getirildi: Carmicino 2013 (boğaz) ve Cardillo 2023 (port çapı), eksik ölçü kaynağın kendi
denkleminden çıkarılarak (§5).

**Regresyon hızı, motor düzeyi**

| Küme | n | Bugün yanlılık / medAPE / ss | Öneriyle |
|---|---|---|---|
| Uyarlama verisi: Karabeyoglu (parafin) | 17 | +%0,4 / %4,7 / 5,7 | aynı (bit aynı) |
| Bağımsız: Rezaei (HTPB/N₂O) | 18 | −%48,7 / %49,3 / 5,9 | +%1,1 / %4,7 / 5,5 |
| Bağımsız, ayrılmış: Carmicino (HTPB/N₂O) | 16 | −%33,7 / %34,8 / 6,8 | **+%6,8 / %7,8** / 12,8 |
| Bağımsız: Cardillo (parafin/GOX) | 9 | −%14,1 / %15,0 / 5,0 | aynı |
| Bağımsız kampanya ortalaması (k = 3) | | −%32,2, %95 aralık [−75; +11] | −%2,1, %95 aralık [−29; +25] |

Aralıklar kampanya sayısıyla (3) hesaplandı, test sayısıyla değil; bu yüzden geniş. Bildirilen ölçüm belirsizliği
(Rezaei: hız %0,33, Isp ve c* %0,81) sapmaların çok altında. Aynı sınav motor koşmadan,
kayıtların bildirdiği Ḡ_ox ile 46 saf HTPB noktasında: −%47,6 / %49,4 → **+%6,4 / %6,3**. Kampanya bazında yeni
çift Rezaei +%5,1 (29), Carmicino +%8,0 (16), Heydari +%18,7 (1). Metal/karbon katkılı 9 kayıtta −%12,9
(eski −%57,3); bunlar hükme girmedi.

**Oda basıncı** (hiçbir basınç fite girmedi; kampanyaların dördü de bağımsız)

| Kampanya | n | Yanlılık / medAPE | Düzeltilmiş kayıtla |
|---|---|---|---|
| Rezaei | 18 | +%3,7 / %3,5 | **−%0,4 / %2,3** |
| Carmicino | 16 | koşmuyordu | +%12,6 / %11,8 |
| Cardillo | 9 | koşmuyordu | +%26,4 / %27,0 |
| Karabeyoglu | 17 | +%28,4 / %27,9 | aynı |
| Kampanya ortalaması (k = 4) | | | +%16,7, %95 aralık [−5; +38] |

## 3. Kök ayrıştırma: her aday tek tek açılıp kapatıldı

| Aday | Ölçülen etki | Hüküm |
|---|---|---|
| Regresyon katsayısı (Doran'ın gerçek çifti) | Rezaei r −48,7 → +1,1; D_son −9,4 → +0,15 | **Kök** |
| Port akısı: yerel akı integrali ⟷ ortalama çap akısı | ortalama −%0,09, en çok %0,31 | Kök değil |
| Toplam akı kipi (G_ox yerine G_top) | r +%7,9 (5,1-12,9) | Açığı kapatmaz; katsayı tabanına da aykırı |
| Basıncın tanımı (gösterge ⟷ mutlak), Rezaei | Pc −3,5 puan | **Kök** (kayıt) |
| Boğaz çapı kaydı (9,0 mm), Rezaei | Pc −0,6 puan | **Kök** (kayıt) |
| Yanma verimi η_c* | Pc: Rezaei +2,5; Carmicino +12,2; Karabeyoglu +18,7 | **Kök**, öngörülemiyor |
| Boğaz debi katsayısı 0,98 | Pc +2,0 (Karabeyoglu'da kaynak 0,99 kullandığı için +1,0) | Tanım farkı |
| Boğaz erozyonu, Karabeyoglu | Pc +7,0 (kuram c* farkıyla birlikte) | Fiziksel; öngörü kaba |
| O/F → kuramsal c*, Rezaei | HRMA, makalenin CEA eğrisinin %4,8 altında | Yakıt kartı kaynakta yok; çözülmedi |
| O/F → kuramsal c*, Carmicino | −%1,0 | Sağlam |
| Genişleme oranı (çıkış 22,4 mm), Rezaei | Isp +5,9 → +3,6 | Kısmi |
| Ortam basıncı (0,872 bar), Rezaei | Isp yeniden +6,1 | ε kazancını geri alır |

**Basınç ayrıştırması kapanıyor.** Rezaei'de +%3,64 (log ortalama) = verim +2,50, C_D +2,04, boğaz +0,62,
gösterge basıncı +3,48, kuram c* −4,85; artık %0,01. Carmicino'da +%12,4 = verim +12,2, C_D +2,0, kuram −1,0;
artık −%0,8. Karabeyoglu'da verim ve C_D çıkınca kalan %7,0, `Pc·t/D` ile bağıntılı (r = 0,74): boğaz erozyonu
imzası. Kaynağın "Nozzle erosion" notlu üç testinde aynı artık %13,5-15,6.

**c\* ve Pc aynı ölçümün iki yüzü.** Rezaei, Carmicino ve Cardillo c*'ı `Pc·A_t/ṁ` diye tanımlıyor (C_D yok). Bu
kampanyalarda `chamber_pressure` hatası, `c_star` hatasının 1/0,98 katıdır; iki hücre bağımsız iki kanıt sayılmamalı.

**Isp.** Rezaei'de hata c* (−%2,4) ile itki katsayısının (C_F, +%8,6) çarpımı. Makaledeki çıkış çapı C_F'i 2,3 puan
iyileştiriyor, gerçek ortam basıncı 2,5 puan geri alıyor. Kalan +%8,7 için sınanamayan adaylar: egzoza takılan uzun
boru (s. 257), verilmeyen lüle yarım açısı, 8,9 mm boğazda sınır tabaka kaybı. Cardillo'da Isp hatası (+%34) büyük ama kaynağı
c*'tır (+%23,5); C_F ölçülen basınca taşınınca +%2,1 kalıyor.

**Fiziksel uyarı.** Düzeltilmiş kayıtla HRMA'nın *kuramsal* c*'ı, Rezaei'nin *teslim* c*'ının %2,4 altında; yani o motor
için η_c* > 1 çıkıyor. Makalenin kendi CEA eğrisi standart HTPB kartlarının hiçbiriyle (4 kart × sıvı/gaz N₂O)
yeniden üretilemedi (`cea_kart_taramasi.py`): tepesi O/F 5,25'te, kartlarınki 5,8-6,6'da; en yakını (gaz N₂O, R-45) −%2,6…+%1,7 sapıyor.
Yakıt formülasyonu makalede verilmiyor.

## 4. Kabul ölçütleri

| # | Sonuç | Sayı |
|---|---|---|
| K1 katsayının kaynağı | **GEÇTİ**, aktarım hatası | Sayısallaştırma kâhini (Eş. 10) %0,20; aday %0,42; koddaki çift −%32…−%54 |
| K2 ayrılmış kampanyalar | **GEÇTİ** | Carmicino +%8,0, medAPE 43,5 → 9,1; Heydari +%18,7, 50,3 → 18,7 (n = 1, sınıra yakın) |
| K3 aşırı düzeltme bekçisi | **GEÇTİ** | D_son +%0,15; Rezaei r +%1,1 |
| K4 yan etki | **GEÇTİ** | Parafin bit aynı; c* 0,35 puan, Isp ve Pc iyileşti ya da aynı |
| K5 genişleme oranı | **RET** | C_F +8,2 → +5,9 (yalnız ε); ortamla +8,4. İkisi de ±%3 dışında |
| K6 boğaz erozyonu | **RET** | Grafit bandının üst ucu Karabeyoglu ortalamasını tutturuyor (1,072 ⟷ 1,070) ama tek testte 6,3 puana kadar sapıyor; Rezaei'de oran ölçülemiyor |
| K7 tek sabit η_c* (üç kampanya, biri dışarıda) | **RET** | Artık: Rezaei −%17,1, Karabeyoglu +%21,3, Carmicino −%0,3 |
| K8 akı tanımı | kök değil | en çok %0,31 |

## 5. Kayıt denetimi: nasıl bulundu

Rezaei Eş. 4, `c* = ∫Pc·A_t dt/m`. Kayıtta Pc, ṁ, O/F ve c* birlikte olduğundan `x = c*·ṁ/A_t − Pc` hesaplanabilir;
mutlak basınçta sıfır çıkmalı. 31 testin 30'unda **0,872 ± 0,007 bar** çıkıyor: raporlanan basınç gösterge, sabit ise
test yerinin atmosfer basıncı (standart atmosferde ~1250 m). Test 62 ve sonrası bu sayıyı yalnız 9,0 mm
boğazla veriyor; Tablo 6 test 65 için 9,00 mm yazıyor. Tek aykırı test 67'ydi; PDF'teki 1587 yerine 1487 girilmiş.
Karşı sınav: basıncı mutlak veren Cardillo'da aynı kimlik 0,00 ± 0,1 bar.

Aynı yöntemle Carmicino'nun 0,2 kN motorunda boğaz 9,6 mm (kaynak "9,6 ya da 12 mm" diyor) ve 1 kN'da
16,0 mm çıkıyor. Cardillo'nun yazmadığı port çapı `D₀ = √(4ṁ/πḠ) − r̄t` ile 9 geçerli testte ~15,0 mm; aynı
kimlik, çapı bilinen kampanyalarda ortalama %0,5'ten az, en çok %4,6 sapıyor.

Gösterge/mutlak ayrımı, ortam basıncı, 16,0 mm ve 15,0 mm **çıkarımdır**; kaynaklarda yazılı değildir.

Adaptör eksikleri: `regression_rate_avg` tahminle eşleşmiyor (Carmicino, Cardillo, Battista, Heydari hızları hiç
skorlanmıyor); `nozzle_expansion_ratio` anahtarı okunmuyor.

## 6. Öneri: `oneri.patch`

Tabana temiz uygulanır. Yamalı kopyada 151 hibrit kayıt koşuldu, §1 tablosu çıktı (araç varyantıyla en büyük
göreli fark 2,2·10⁻⁴, katsayı yuvarlaması).

- `propellant_database.py`: `htpb` → a = 1,876·10⁻⁴, n = 0,347. `abs` sayısı değişmez, künyesi düzelir.
- `hybrid_rocket_engine.py`: HTPB yanlılık beyanının sayıları (−39,5/46,6 → +0,7/6,5; kampanyalar ve havuz).
- `advanced.html`, `transient_panel.js`, `i18n_advanced.js`: form ön dolguları ve yardım metni. Bunlar değişmezse
  arayüz eski çifti göndermeye devam eder ve düzeltme kullanıcıya ulaşmaz.
- `record_adapters.py`: gösterge basıncı çevrimi (ortam yoksa açık hata), iki anahtar eşlemesi.
- 31 Rezaei kaydı: ortam 0,872 bar, `gauge` işareti, boğaz, genişleme oranı, test 67 c*; ham Pc sayıları durur.

**Değişen yayımlanmış sayılar** (`urun_etkisi.py`). Örnek motor (3 kN, N₂O/HTPB, O/F 6,5, 30 bar, 10 s, η 0,89):

| Çıktı | Bugün | Öneriyle | Fark |
|---|---|---|---|
| Ortalama regresyon hızı | 0,835 mm/s | 1,273 mm/s | +%52 |
| Yakıt boyu (grain) | 1043 mm | 692 mm | −%34 |
| Kamara boyu | 1110 mm | 766 mm | −%31 |
| Son port çapı, kamara çapı | 84,4 mm | 93,2 mm | +%10 |
| Yakıt kütlesi | 1,915 kg | 2,048 kg | +%7 |
| Yanma sonu O/F | 6,66 | 5,90 | −%11 |
| Isp (tasarım), c*, debi | 210,4 s | 210,3 s | < %0,1 |

Etkilenen: HTPB'li bütün hibrit tasarımlar (LOX/HTPB dahil; katsayı oksitleyiciye göre seçilmiyor.
G = 10-30 g/cm²·s'de yeni çift 0,93-1,36 mm/s, Zilliac & Karabeyoglu 2006 Tablo 2'nin üç HTPB/oksijen satırı 0,70-1,89;
eski çift 0,47-0,87), tanımsız yakıtta
HTPB'ye düşen yol, doğrulama tablosunun beş hibrit satırı, HTPB yanlılık uyarısı ve PDF eki.

## 7. Bağıntının sınırı: sayıyla

- **HTPB/N₂O:** yeni çiftle bile tek tek testler −%16…+%32 oynuyor (Carmicino, ss %12,8). En büyük dört pozitif
  sapma (+%17…+%32) Pc 5,6-12,3 bar'daki testlerde; aynı bantta +%5 olan test de var. `a·G^n` basınç taşımaz.
- **Literatür iki kümeye ayrılıyor.** G = 10 g/cm²·s'de Doran 0,93, Rezaei 0,93, Shan 0,86, Zakirov 0,77 mm/s; buna
  karşı Lohner 2006 0,42 ve Whitmore 2020 derlemesi 0,47. Depodaki üç bağımsız kampanya üst kümede. Alt kümenin
  nedeni bilinmiyor; **kullanıcının motoru alt kümeye benzerse yeni katsayı hızı ~2 kat fazla verir.**
- **Parafin:** SP-1a katsayısı başka parafin karışımlarında eksik kalıyor. Yasa düzeyinde Cardillo −%19,3, Battista −%41,7;
  aynı grubun aynı mumla iki motoru arasında 22 puan fark var. Tek katsayı bunu kapatamaz.
- **η_c\*:** gereken çarpan kampanya bazında 1,00 / 0,89 / 0,79 / 0,78. Kestirim yok; basınç için ±%15-20 bant gerçekçi.

## 8. Bağlama kartına devir

- **Bilerek kırılacak değer kilitleri.** Yamalı kopyada 15 ilgili dosya koşuldu; kırmızılar eski sayıyı kilitleyen
  beklentiler (aynı testlerin çoğu yamasız kopyada yeniden koşuldu, hepsi yeşil):
  `test_hibrit_sure_cf` (6 kırmızı, 6 hata), `test_d33_htpb_beyani` (6), `test_d31_hibrit_a1` (3), `test_d32_hibrit_a1` (3),
  `test_d23_ihracat_a1` (2), `test_d18_hibrit_a1` (1, `abs`), `test_v301_kaynak_cea` (1), `test_v306_hibrit_capraz2` (1),
  `test_correlation_runner` (1, artık ε varsayılmıyor), `test_hybrid` (1; eski şemanın tutarsızlığı için konan %1 eşiği yeni
  çiftle %0,65 ölçüyor, eşik yeniden türetilmeli). `test_correlation_guards` koşulmadı: DB özeti
  `70ac11af3ee25281e833153a80d7ab0ec89ed28210567f0d569c9359ff8c1e92` olur, BASELINE satırları §1 tablosuna çekilir.
  Yeşil kalanlar: `test_d17_arayuz_a1`, `test_d22_arayuz_a2`, `test_d32_arayuz_panel_a1`, `test_experiment_db`, bu kulvarın bekçisi.
- **Tasarımı artık reddedilen durum var:** `test_hibrit_sure_cf`'teki 6 hata, 150 mm kamarada 30 s yanmanın port zarfına
  sığmamasından (en az 151,7 mm gerekiyor). Kamara çapı sabitlenmiş kullanıcı projelerinde aynısı görülebilir.
- **Eski projeler eski çifti taşır.** Kayıtlı `.hrma` dosyasındaki 3,68·10⁻⁵ / 0,555 "kullanıcı katsayısı" sayılır ve eski sonuç sürer;
  göç kuralı ya da uyarı gerekir.
- `warn.hybrid.regression_coeff_borrowed`: `abs` için "ödünç veren yakıt" listesi boş kalır, metin düzeltilmeli.
- `warn.hybrid.htpb_coeff_bias` metni (TR/EN) "katsayılar BİLEREK yeniden ayarlanmadı" diyor; yamadan sonra yanlış olur.
- `examples/` hibrit örneği, `examples/generate_examples.py`, `olcut/vakalar/hibrit_L1,2,4,5` a/n'yi açık yazıyor: yeniden üretim.
- `docs/VALIDATION_STATUS.md` satır 81-91 ("radyasyon baskın, belgeli model sınırı") ve "Doran geçerlilik 10-30" yanlış teşhistir.
- `tools/hibrit_dogruluk/olcum/` ve araçlar **yama öncesi** kayıtlara göredir; yamadan sonra `ayristirma.py` yeniden koşulmaz.

## 9. KARAR GEREKİYOR

1. **HTPB katsayısı değişsin mi?** Önerim: evet. Bedeli, HTPB tasarımlarında yakıt boyunun ~üçte bir kısalması.
   Birincil bildiri (AIAA 2007-5352) hâlâ okunmadı; satın alınırsa son doğrulama yapılır.
2. **`abs`:** bugünkü sayı kaynaksız kaldı. Whitmore 2020'nin kendi N₂O/ABS satırına (0,0742·G^0,799) geçilsin mi?
3. **Doğrulama tablosu ile ürün yolu ayrı.** Tablo η_c* = 1 ile koşuyor, form 0,89 varsayıyor. Formun değeriyle Rezaei:
   Pc −%11,4, Isp −%7,5, c* −%13,2. İkisi birlikte mi yayımlansın?
4. **Carmicino (16) ve Cardillo (9) skora girsin mi?** Çıkarılmış ölçülerle, "türetildi" etiketli. Bağımsız kampanya 1 → 3 olur.

## 10. Kaynaklar

| Kaynak | Durum |
|---|---|
| Rezaei, Soltani, Mohammadi, Scientia Iranica B 25(1), 2018 | Okundu (yerel PDF); Şekil 11 ve 13 sayısallaştırıldı |
| Karabeyoglu ve ark., AIAA 2003-1162 | Okundu (yerel PDF); Tablo 2-3, Ek Eş. A6-A7 |
| Scaramuzzino & Carmicino, 5. EUCASS 2013 | Okundu (açık PDF); s. 3-5, Tablo A1-A2 |
| Hokkaido JPP makalesi (huscap 81670) | Okundu; Doran'ın HDPE satırını 0,116 / 0,33 diye aktarıyor |
| Doran ve ark., AIAA 2007-5352 | **Birincil okunmadı** (ücretli). İzler: Şekil 11 eğrisi, Wikipedia katsayı tablosu (0,1876 / 0,347, SI) |
| Polimi YL tezi (0,188 / 0,35, künye Doran) | Yalnız arama özeti; kaynak doğrulanmadı |
| Whitmore 2020, Lohner 2006, Shan 2013, Zakirov 2006 | Depo kaydı ya da Rezaei Şekil 11 üzerinden; birincil okunmadı |

Yeniden üretim: `motor_olcumu.py <varyant>` (parçalı, ~50 s/koşu), sonra `ayristirma.py`, `tablo.py`; bekçi
`tests/test_v309_hibrit_dogruluk.py` (14 test).
