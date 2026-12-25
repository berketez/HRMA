# HİBRİT FİZİK (3.1.0 parçası): gerileme modelleri, port yürüyüşü, yanma verimi

22 Aralık 2026 · dal `v31/hibrit-fizik` · taban `22ba54383` · push yok, ürün yoluna bağlanmadı.
Hata = (tahmin − ölçüm)/ölçüm; hücreler "ortalama yanlılık / medyan mutlak hata (test sayısı)".

> **23 Aralık eki (C11, dal `v310/hibrit-fizik-onarim`).** Aşağıdaki 22 Aralık sayılarında üç düzeltme var:
> (1) "Ürün çifti" artık 0,417·G^0,347'dir (karar K1); tablodaki "ürün çifti" sütunu 3.0.x'in emekli çiftidir.
> (2) Karabeyoglu'ndaki +%25,1'lik sürüklenme hatası dış çapa dayanıp kesiliyordu; kesmesiz değer **+%34,6**.
> (3) Marxman satırları Rezaei'nin kendi yakıt yoğunluğuyla (983 kg/m³) yeniden koşuldu: −%57,1.
> Yeni ölçümler `olcum/{verim_onarim,gerileme_onarim,ek_adaylar,yuksek_aki,ornek_onarim}.json`; ölçütler
> `docs/scofield/raw/OH/V310/hibrit-fizik-onarim/KABUL_OLCUTU.md`.

## Sonuç
1. Port yürüyüşü çalışıyor: yakıt kütlesi 1e-15 düzeyinde kapanıyor, düzgün sınırda ürünle fark 1,6e-7, örnek motorda ürünün son O/F'sini (5,358) aynen veriyor.
2. Fizikten türeyen iki gerileme modeli (Marxman, damla sürüklenmesi) sınavda kaldı; en iyi öngörü hâlâ kaynağa uygun güç yasası. Önerilen HTPB çiftiyle Rezaei +%4,8, Carmicino +%6,7; üründeki çiftle −%47,6 ve −%33,8.
3. Verimde ayar sabiti olmayan karışma hesabı, sabit medyanın hatasını %9,7'den %5,5'e indirdi (6 kampanyanın 6'sında daha iyi) ama "her kampanyada ±%5" ölçütünü tutmadı. Nokta model reddedildi, yalnız band yayımlanıyor.

## Ne çalışıyor
- `hybrid_regression_models.py`: `PowerLawModel`, `MarxmanModel`, `LiquefyingFuelModel`, rejim sınıfı. Üfleme sayısı B termokimyadan: N₂O/HTPB 3,17, O₂/HTPB 6,93. Işınım: H₂O + CO₂ gazı için üst sınır; is yok.
- `hybrid_port_march.py`: `march_hybrid_port`; D(x,t), yerel akı ve O/F, eşitsiz yanma sonu, kalan yakıt, çok portta eşit basınç düşümü, isteğe bağlı oda basıncı kapanışı.
- `hybrid_combustion_efficiency.py`: `mixing_efficiency` (tanı), `efficiency_band` (ürün).
- TANE dalının port kesitleriyle denendi (daire, 6+1, vagon, çift D, yıldız, helis): altısı da koştu, kapanış ≤ 1,7e-16, basınç artığı ≤ 5,4e-12.
- `pytest tests/test_v31_hibrit_fizik_{modeller,yuruyus,verim}.py` → 65 geçti (15 s). Komşu bekçiler (`test_correlation_guards`, `test_d23_hibrit_a1`, `test_d26_hibrit_a1`, `test_d30_fix31`): 80 geçti.
- Ölçümler (`tools/hibrit_fizik/`): `sinama.py`, `verim_sinavi.py`, `verim_duyarlilik.py`, `ek_sinav.py`, `ornek_motor.py`.

**151 kaydın 75'i** yürütülebildi, geçerli ve hızı ölçülü (6 kampanya); kalanında debi, çap ya da boy yok, ya da kayıt anomalili, girdaplı veya metal katkılı.

| Kampanya | Gerileme: ürün çifti | Gerileme: önerilen çift | Marxman | Marxman + gaz ışınımı |
|---|---|---|---|---|
| Rezaei (HTPB/N₂O) | −47,6 / 47,7 (29) | **+4,8 / 5,5** | −54,2 / 55,4 | +75,0 / 86,0 |
| Carmicino (HTPB/N₂O) | −33,8 / 34,9 (16) | **+6,7 / 7,7** | −34,6 / 38,3 | −10,1 / 12,4 |
| Heydari (HTPB/N₂O) | −47,8 (1) | +18,5 | −61,0 | +181,3 |

| Parafin/GOX | SP-1a güç yasası | Damla sürüklenmesi |
|---|---|---|
| Karabeyoglu (yasanın kendi verisi) | +0,3 / 4,7 (17) | +25,1 / 25,2 |
| Cardillo | −14,3 / 15,2 (9) | −10,1 / 10,0 |
| Battista | −31,8 / 34,2 (3) | −28,1 / 29,8 |

| Büyüklük | Kampanya | Bugün (ürün) | Yeni, kuramsal c* (η = 1) | Yeni, karışma hesabı (tanı) | Ölçüm band içinde |
|---|---|---|---|---|---|
| Son çap | Rezaei | −9,4 / 10,1 (18) | **+0,1 / 0,8** | – | – |
| Oda basıncı | Rezaei | +0,2 / 2,2 (18) | −0,2 / 2,4 (29) | −8,2 / 8,6 | %100 |
| | Carmicino | +12,6 / 11,8 (16) | +12,9 / 11,9 | +9,7 / 8,6 | %100 |
| | Cardillo | +26,4 / 27,0 (9) | +18,1 / 22,1 | −10,0 / 11,6 | %100 |
| | Karabeyoglu | +28,4 / 27,9 (17) | +30,4 / 30,6 | **+4,2 / 4,7** | %100 |
| c* | Rezaei | −2,4 / 3,5 (18) | −3,6 / 4,3 (29) | −11,2 / 11,1 | %97 |
| | Carmicino | +11,3 / 9,9 | +10,3 / 8,3 | +7,0 / 6,1 | %100 |
| | Cardillo | +23,5 / 22,8 | +24,6 / 22,1 | −5,0 / 9,3 | %100 |
| Isp | Rezaei | +5,9 / 5,0 (18) | +5,3 / 4,6 | −2,0 / 5,3 | %100 |
| | Cardillo | +34,4 / 33,2 | +35,5 / 32,5 | +3,4 / 8,3 | **%78** |

"Yeni" sütunları HTPB'de önerilen çiftle; üründeki çiftle yalnız gerileme, son çap ve O/F özetlendi (`olcum/sinama.json`). Rezaei "bugün" değeri düzeltilmiş mutlak basınca göredir. Son sütundaki band bütün kampanyaları görür; dürüst sınav V2'dir. Isp, ürünün itki katsayısıyla hesaplandı.

## Ölçüt ⟷ sonuç (ölçütler koşudan önce commit'lendi: `a61706676`)
| # | Sonuç | Sayı |
|---|---|---|
| F1 güç yasası = ürün | geçti | bağıl fark ≤ 1e-12 |
| F2 Marxman denklemi | geçti | klasik biçimle ≤ 1e-12; Q_r = Q_c'de +%36,8 (yayımlanan %35) |
| **F3 Marxman öngörüsü** | **TUTMADI** | kampanya ort. medAPE %51,6 (ışınımlı %93,2); önerilen güç yasası %10,6 |
| **F4 sürüklenme öngörüsü** | **TUTMADI** | %21,7; güç yasası %18,0. Karabeyoglu +25,1 ve Battista −28,1 ±%20 dışında |
| F5 geçerlilik kapısı | geçti | 7 bant nedeni adlı; sayı olmayan girdi reddedilir |
| Y1 kütle kapanışı ≤ 1e-10 | geçti | en çok 1,1e-15 (bütün kayıtlar) |
| Y2 düzgün sınır ≤ 1e-3 | geçti | 1,3e-7 ve 1,6e-7 (iki çift) |
| Y3 Karabeyoglu 2007 kapalı formu ≤ 1e-3 | geçti | 1,6e-6 |
| Y4 ağ yakınsaması ≤ 1e-3 | geçti | en çok 1,1e-6 |
| Y5 çok port | geçti | eşit portta fark 0; basınç artığı 2,5e-13; debi 2,2e-16 |
| **Y6 yerel profil (Rezaei Eş. 12)** | **profil doğrulanmadı** | boyun %55'i ±%10 içinde; grain başında +%69 (ölçülen hız orada en düşük) |
| **V1 verim modeli** | **RET (5 aday)** | karışma hesabı: Rezaei −%11,3, Carmicino +%7,7 |
| **V2 band kapsaması ≥ %80** | **Rezaei'de TUTMADI** | Rezaei %42; öteki 5 kampanya %100 |
| S1, S2 gerileme ve son çap | geçti | +%4,8, +%6,7; +%0,1 |
| **S3 band içinde ≥ %80** | **Cardillo Isp'de TUTMADI** | %78; ötekiler ≥ %97 |

- Marxman tesadüfen de tutmuyor: yayımlanmış oksijen yasalarına karşı HTPB −%13…−%36, HDPE +%56, PMMA +%78.
- Rezaei'de η 1'i aşıyor (ortanca 1,039): HRMA'nın kuramsal c*'ı o yakıtta düşük. Test 26'da kaynak η = 0,97, karışma hesabı 0,90.
- Karışma hesabı kabullere duyarlı: sürtünme yarıya inince Karabeyoglu −%10,4, iki katına çıkınca +%1,6. Ağ etkisi 1 puanın altında.

## Örnek motor (3 kN, N₂O/HTPB)
Grafik (açılıp bakıldı): `/Users/apple/HRMA-wt/v31/hibrit-fizik/tools/hibrit_fizik/grafik/ornek_motor_D_OF.png`. Yerel yasa (G_toplam), ürünün kendi tank debisi, η 0,89.

| | Üründeki çift | Önerilen çift |
|---|---|---|
| Son çap, baş → kuyruk | 93,1 → 93,8 mm | 102,3 → 103,2 mm (dış çap) |
| Çıkış O/F, ilk → son | 10,6 → 9,3 | 6,4 → 6,0 |
| Oda basıncı, ilk → son | 26,9 → 20,1 bar | 29,7 → 21,9 bar |
| Yanan / kalan yakıt | 1,131 / 0,923 kg | 2,015 / 0,039 kg |

- Önerilen çiftte kuyruk web'i 10,30 s'de bitiyor, baş taraf bitmiyor.
- **Bulgu:** `hybrid.json` üründeki HTPB çiftiyle koşmamış; n = 0,554, a = 6,399e-5 (Carmicino'nun kendi fiti). O çiftle yürüyüş ürünle örtüşüyor: yakıt 1,97786 ⟷ 1,97798 kg, D(t) farkı en çok 8,5e-4.

## Ne eksik
- Yerel profil: enjektörün baş tarafı yavaşlatması modelde yok. D(x,t) eğilimi kestirimdir.
- `a_ent` (sürüklenme katsayısı) için kaynaklı sayı bulunamadı (**kaynak doğrulanmadı**, birincil makale ücretli). Varsayılanı yok; SP-1a yasasına tek noktada bağlanıyor.
- Yüksek akı (> 600 kg/m²·s, üründeki eşik): yalnız ret. Kinetik rejimin yayımlanmış katsayısı yok.
- Carmicino'nun art oda boyu kayıtta yok; Karabeyoglu grain boyu (33/45 inç) ile Rezaei dış çapı (75,8 mm) çıkarım. κ = 0,41 ve küçük kayıp 0,5 ders kitabı değeri, birincilden okunmadı.
- `test_i18n_common::test_every_used_key_exists_in_dictionary` bu dalda **kırmızı**: yeni uyarı kodu sözlükte yok. `tools/hibrit_fizik/i18n.patch` uygulanınca yeşil (kopyada 158 geçti).

## Bağlamaya devir
- `model.rate_m_s(G_ox, G_total, x_m, D_h_m, P_pa)`, `rate_array(...)`, `validity(...)` → `{status, reason, reasons}`.
- `power_law_for_fuel(yakıt, 'product'|'proposed')`; `local_law_from_average(yasa, of_reference)`: boy ortalamalı çifti yerel G_toplam yasasına çevirir (yoksa D(x) düz çıkar).
- `march_hybrid_port(port_set, grain_length_m, mdot_ox_kg_s | f(t), burn_time_s, fuel_density_kg_m3, model, chamber_pressure_pa, viscosity_pa_s=…, c_star_fn=…, throat_area_m2=…, c_star_efficiency=…, validity_gate='reject')`.
- Alanlar: `time_s`, `x_m`, `ports[].{hydraulic_diameter_mm, web_burned_mm, regression_rate_mm_s, oxidizer_flux_kg_m2_s, total_flux_kg_m2_s, of_local, mdot_ox_kg_s, burnout_time_s}` ([zaman][x]), `of_exit`, `mdot_fuel_kg_s`, `chamber_pressure_pa`, `fuel_remaining_kg`, `fuel_sliver_kg`, `web_burnout_first_s/last_s`, `mass_closure_rel`. Yakıt bitince O/F sonsuzdur; JSON'a `null` çevrilmeli.
- **Sözleşme önerisi:** porta `path_ratio` eklensin (TANE'de var, helis için şart); `validity` için `out_of_range` durumu listeye girsin; port web'leri farklı hızda biterse `set_webs` yürüyüş sonucuyla yinelensin.

## KARAR GEREKİYOR
1. **HTPB çifti:** öneri 0,417·G^0,347. Bu iş aynı yönü yürüyüşle de gösterdi.
2. **Verim:** form bugün tek sayı (0,89) veriyor. Öneri: yanında %90 bandı (0,70–1,00) göster, karışma hesabını yalnız "tanı" etiketiyle ver.
3. **D(x,t) grafiği ürüne girsin mi?** Öneri: evet, "yerel profil ölçümle doğrulanmadı" notuyla.

## Commit'ler
`a61706676` ölçütler · `e68672c5b` modeller ve yürüyüş · `10de4fbd5` verim adayları (koşudan önce) · `44f581f14` verim sınavı · `16d9912af` testler, yanma sonu hatası · `3e13d8d48` sınama · `abd82b605` örnek motor · `051111587` sabitler, çeviri yaması · `92f45bb28` TANE uyumu · `2a6f8c86c` keşif

## Bıraktıklarım
- **Karışma merkezli band (umut verici, sonradan denendi):** η/η_karışma bandı dışarıda kalan her kampanyada ≥ %83 kapsıyor (sabit band Rezaei'de %42), ama yarı genişliği ±0,18. Ölçüt önceden yazılmadığı için benimsenmedi; yeni bir kampanyayla sınanmalı.
- **Basınç düzeltmesi (umut verici):** karışmadan kalan fark iki kampanyada basınçla güçlü ilişkili (ρ = 0,80), Carmicino'da zayıf (0,47), Rezaei'de yok; bırak-bir-kampanya hatası düşmedi (%5,7).
- Carmicino'nun art oda ölçüsü kaynakta aranmadı: PDF web okumasında açılmadı, dosya indirme yasak.
- Marxman'a Zilliac 2006 giriş bölgesi terimi: eklemedim; baş taraftaki hızı artırır, ölçüm tersini söylüyor.
- İs ışınımı: is hacim kesri için kaynak yok. Gaz için bant modeli (WSGG) katsayılarının tamamı doğrulanamadı; doğrulanan TNF ortalaması (üst sınır) kullanıldı.
- `a_ent` araması: bir web araması araç tarafından reddedildi, ötekiler sonuç vermedi; hafızadaki sayı yazılmadı.
- A3 belgesi Rezaei Eş. 12'nin kübik terimini (+1,596·ξ³) atlamış; belgeye dokunmadım.

## Ayak izi
- `/Users/apple/HRMA-wt/v31/hibrit-fizik/tools/hibrit_fizik/`: 444 KB (commit'li).
- `/private/tmp/claude-501/s/150754846005/scratchpad/hibrit_fizik/`: 92 MB, tamamına yakını yama denemesinin kopyası (`yama_agaci/`); silinebilir, yeniden üretilir.
- WebFetch iki PDF'i (1,9 ve 1,2 MB) kendi önbelleğine bıraktı; açılmadı, kullanılmadı.
- "Silme yok" kuralına aykırı tek işlem: kendi ürettiğim `olcum/cstar.json` önbelleğini `rm` ile silip yeniden ürettim.
