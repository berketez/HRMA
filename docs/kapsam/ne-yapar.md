# Ne Yapar — Yetenek Envanteri

**Belgenin anlattığı sürüm: 3.1.0**
**Kapsam:** HRMA'nın hesap yetenekleri, analiz modülleri ve çıktı biçimleri.
Kapsam dışı olanlar [ne-yapmaz.md](ne-yapmaz.md), modellerin geçerli olduğu
aralıklar [gecerlilik-zarfi.md](gecerlilik-zarfi.md) belgesindedir.

**Sayılar koddan gelir.** Bu belgedeki sayımlar ve "Programda" sütunu elle
yazılmaz; `python3 tools/belge_sayilari.py` koddan üretir,
`--denetle` kipi eski kalan sayıyı bulur. Ölçüm sonuçları (yüzdeler, hatalar)
22–23 Aralık 2026'da koşulan sınamalardan alınmıştır.

---

## 1. Motor aileleri

| Aile | Çözücü sınıfı | Dosya |
|---|---|---|
| Hibrit | `HybridRocketEngine` | `hrma/engines/hybrid_rocket_engine.py` |
| Katı | `SolidRocketEngine` | `hrma/engines/solid_rocket_engine.py` |
| Sıvı | `LiquidRocketEngine` | `hrma/engines/liquid_rocket_engine.py` |

Ortak destek modülleri: `combustion_analysis.py` (denge termokimyası),
`cea_bridge.py` (basınca bağlı yanma verisi), `nozzle_design.py`,
`injector_design.py` (<!--s:enjektor_tipi-->8<!--/s--> eleman tipi),
`cycle_power_balance.py` (<!--s:sivi_cevrim-->6<!--/s--> besleme çevriminin güç
dengesi).

### Yakıt ve itici kapsamı

- **Hibrit:** çözücü <!--s:hibrit_yakit-->7<!--/s--> yakıtı kabul eder (HTPB,
  parafin, PE, PMMA, ABS, PLA, alüminyum). Gerileme katsayısının kaynağı kayıt
  başına yazılıdır (`hrma/data/propellant_database.py`,
  `HYBRID_REGRESSION_SOURCES`). ABS, PLA ve alüminyum için bağımsız, hakemli bir
  katsayı yoktur; program bunu sonucun yanında söyler.
- **Katı:** <!--s:kati_itici-->12<!--/s--> hazır itici
  (`hrma/data/propellants_db.py`) ve kullanıcının kendi iticisi;
  <!--s:tane_tipi-->6<!--/s--> tane kesiti (BATES, yıldız, vagon tekeri, finocyl,
  yarıklı, uçtan yanan).
- **Sıvı:** termokimya NASA CEA'dan (RocketCEA) gelir; güç dengesi LOX ile RP-1,
  metan ve LH2 için çözülür.

---

## 2. 3.1.0'da gelen yetenekler

İki ayrı soru, iki ayrı sütun:

- **Programda:** hesap, çalışan programdan ulaşılabiliyor mu? "henüz değil",
  modülün yazıldığını ve kendi testlerini geçtiğini, ama ekrana ya da motor
  sonucuna bağlanmadığını söyler.
- **Neyle sınandı / açık kalan:** sonuç hangi ölçümle, hangi bağımsız hesapla
  karşılaştırıldı ve hangi ölçüt tutmadı? Programda çalışan bir hesabın
  doğrulanmış olması gerekmez; doğrulanmayan büyüklük ekranda etiketini taşır.

| Yetenek | Programda | Neyle sınandı | Tutmayan ya da açık kalan |
|---|---|---|---|
| Tam motor CAD montajı: STEP, STL, DXF, teknik resim ve ekrandaki 3B model aynı katılardan | <!--s:bagli:hrma.export.assembly_full-->evet<!--/s--> | Üç örnek motorda parça çakışması 0 (hibrit 103, katı 88, sıvı 84 katı) | Konik nozul eski STEP'ten 1,6e-8 ayrı (ölçüt 1e-9); bağımsız CAD programında ceket hacmi −%2,29 |
| 2B nozul akışı: sürtünmesiz, laminer ya da Spalart–Allmaras türbülanslı | <!--s:bagli:hrma.cfd.steady-->evet<!--/s--> | Back–Massier–Gier nozulunda ölçülen duvar basıncıyla fark en çok %6,5; 45°–15° nozulda debi katsayısı farkı 0,0035 | Duvar ısı akısı deneyle doğrulanamadı, gösterilmez; 45°–15° nozulda ses noktası 0,1596 (ölçüt 0,12–0,15) |
| 3B nozul akışı: tam çevre ya da dilim | <!--s:bagli:hrma.cfd3d.run3d-->evet<!--/s--> | Sonuç ancak 2B çözümle debi, itki ve duvar basıncında uyuşursa çizilir (HRMA'nın kendi ölçütü) | Duvar basıncı kesin çözümden %1,04–1,09 (ölçüt %0,5); iç şokun yeri 0,2 basınç oranında %11 uzakta; sürtünmeli kipin duvar sürtünmesi doğrulanmadı |
| İkinci türbülans modeli (Menter SST) | <!--s:gecer:sst-->henüz değil<!--/s--> | Düz levhada sürtünme NASA eğrisinden en çok %1,2, NASA'nın tümsek vakasında ortalama %1,9; boru akışında log yasası %4,3 | Ses hızına yakın karışım tabakasında deney bandı tutmuyor; nozul duvar ısısı ölçümün ortalama %20, en kötü yerde %57 altında |
| Zamana bağlı 3B akış, yan kuvvet istatistiği | <!--s:bagli:hrma.cfd3d.unsteady-->henüz değil<!--/s--> | Bağımsız ikinci kodla fark 3,1e-14; kesin akustik çözümle %1,28 | Yan yük vakası kuruldu, koşulmadı; kurulumda duvar basıncı ölçümden en çok %8,7 uzakta (ölçüt %7) |
| Egzoz jeti ve nozul demeti ağları | <!--s:bagli:hrma.cfd3d.plume_mesh-->henüz değil<!--/s--> | Düşük hızda karışım tabakası büyümesi deney bandında; beş soğuk hava jetinde 3B ile 2B arasında en çok 0,053 çıkış çapı | Mach 1'de karışım bandı tutmuyor; aşırı genleşmiş Mach 2 jetinde basınç uçları 0,18–0,26 çap uzakta (ölçüt 0,10); 5 ve 6 nozullu demetin ağı kalite sınırının dışında |
| Yanmalı akış (ayrıntılı kimya): hibrit motorun portu ve bir deney odası; ekranda "Ön çalışma" etiketiyle | <!--s:bagli:hrma.chemistry.reader-->evet<!--/s--> | Gaz metan / gaz oksijen tek elemanlı oda deneyinde (20 bar) önceden kilitlenen 9 ölçütün 9'u; H₂/O₂ patlama hızı −%0,61 / +%0,07 | O deneyde duvar ısısı ölçülenin 1,66 katı, basınç %2,9 düşük; hibrit port örnek motordan uzaklaşınca 10 dakikada yakınsamadı, ince ağda karbon dengesi 4,2e-2 (ölçüt 1e-2); gerileme hızı bu hesaptan yayımlanmaz |
| 3B yapısal ve ısıl sonlu elemanlar, doğal frekans | <!--s:bagli:hrma.fea3d.solve3d-->evet<!--/s--> | Aynı ağda CalculiX ile frekans farkı en çok 6,0e-4; kapalı form ısıl gerilmede en çok %0,49 | NAFEMS LE11 88 bin serbestlikte −%2,5 (ölçüt %2); flanşta cıvata yük payı kapalı formdan %57 düşük, yük cıvata başının altından girince %25,6 (ölçüt %25); ince gövdenin kabuk kipleri yayımlanmaz |
| Soğutmalı bakır astarın ateşleme ömrü | <!--s:bagli:hrma.analysis.liner_life-->evet<!--/s--> | NASA'nın ateşlediği OFHC ve NARloy-Z odalarında temkinli ya da 2 kat içinde | Zr-Cu alaşımında ömrü 5 kat fazla gösterdi; band bu yüzden 5 kat payla indirildi |
| Dışarı atmalı (dump) soğutma: atılan yakıt payı girilince cidar, soğutucu ısınması, itki ve debi muhasebesi | <!--s:bagli:hrma.analysis.dump_cooling-->evet<!--/s--> | Enerji dengesi 5e-15; ses hızı ve ideal gaz sınırları kapalı formla | Hidrojende pay artarken tepe cidar sıcaklığı 1769 → 2041 K yükseliyor (düşmesi beklenirdi); uçmuş motorla karşılaştırılamadı |
| Parametrik tarama: üç motorda bir ve iki değişken | <!--s:bagli:hrma.analysis.parametric_solid-->evet<!--/s--> | Her nokta motorun kendi hesabı, sonucu bit-aynı; tane sıcaklığının basınca etkisi kapalı formdan %0,59 | Uyarı veren noktalar çizilmez; katı motor ekranında barut değişince itki %0,001 oynuyor |
| Turbopompa ayrıntılı tasarımı ve katıları (çark, indüser, salyangoz, türbin, mil) | <!--s:bagli:hrma.analysis.turbopump_design-->henüz değil<!--/s--> | Dönen kütle farkı −%0,1; parça çakışması 0; RL10 LOX milinin kritik devri +%4 | RL10 yakıt milinin kritik devri −%38; Mark 4 türbin verimi +22,8 puan |
| Elektrikli pompa, açık genleştirici, tek pompalı çok odalı motor | <!--s:bagli:hrma.engines.electric_pump_cycle-->henüz değil<!--/s--> | LE-9: yakıt türbini debisi +%3,5, vakum Isp −%0,1 | RD-170'te türbin basınç oranı +%16,6, oksitleyici basma basıncı +%22,2 (ölçüt ±%15) |
| Motor kütlesi (turbopompa, itki odası, donanım) | <!--s:bagli:hrma.analysis.engine_mass_model-->henüz değil<!--/s--> | Yayımlanmış 13 motorda ortanca mutlak hata %20,6 | 62,7 kN altında toplam verilmez; 600 kg'dan hafif beş motorda ortanca −%41 |
| Yanma kararsızlığı: akustik kipler, n–τ, nozul geçirgenliği, sönüm aygıtları | <!--s:bagli:hrma.stability.n_tau-->henüz değil<!--/s--> | NASA SP-194'ün nozul katsayıları | Bant geniş: örnek sıvı motorda kiplerin hepsi nötrü kapsıyor; SP-194'te 3T gecikmesi %22,8 (ölçüt %15) |
| Başlatma, kapatma, kısma, yeniden ateşleme | <!--s:bagli:hrma.analysis.engine_transient-->henüz değil<!--/s--> | RL10 başlatması (ölçülen besleme basınçları girilerek) | NASA'nın düşük frekans deneyinde beş noktanın üçü tutmadı: model sınırı %32–63 yüksek; derin kısma ve yeniden ateşleme için ölçüm yok |
| Besleme hattı, zaman çözümlü su koçu, hat titreşimi, gimbal donanımı | <!--s:bagli:hrma.analysis.water_hammer_moc-->henüz değil<!--/s--> | Yayımlanmış su koçu deneyleri (buhar cepli sütun ayrılması dahil) | Bir su koçu modelinde üçüncü tepe +%28 (ölçüt ±%25); hatta hapsolmuş hava deneyinde 9 noktanın 5'i +%18…+%59 |
| Soğutma kanalında eşlenik ısı geçişi, kaynama, püskürtme | <!--s:bagli:hrma.analysis.liquid_channel_cht-->henüz değil<!--/s--> | İletim çözümünde yakınsama mertebesi 2,06 | Küçük boru kritik ısı akısı ölçümünde hata %19 / %26 (ölçüt %15 / %25) |
| N₂O tankında denge dışı boşalma | <!--s:bagli:hrma.analysis.nitrous_tank_nonequilibrium-->henüz değil<!--/s--> | Hızlı boşalan kör deneyde hata denge modelinin yarısı (0,184 ⟷ 0,379 MPa) | 25 mm çaplı deney tankında kör sınavı geçemedi; üç büyük tank deneyinden birinde sıvı bittikten sonraki kütle 0,40 kg saptı (ölçüt 0,30) |
| Tank içi sıvı hareketi (iki fazlı, 3B) | <!--s:yerel:liquid-->henüz değil<!--/s--> | Hacim korunumu en kötü 4,5e-9 | Yarıktan boşalma süresi −%6,0 (ölçüt %5); sığ sıvıda gaz emme yüksekliği −%18 (ölçüt %15) |
| Hibrit yakıt şekilleri: <!--s:hibrit_port_ailesi-->6<!--/s--> port ailesi (tek daire, daire halkası, vagon tekeri, yıldız, çift D, helisel) | <!--s:bagli:hrma.analysis.hybrid_port_geometry-->henüz değil<!--/s--> | Geometri, boyutlandırma ve gerçek katı aynı kesitten; önceden yazılan ölçütlerin hepsi tuttu | Portlar arası yakıt duvarının dayanımı hesaplanmaz |
| Hibrit port boyunca yürüyüş, gerileme modelleri, yanma verimi bandı | <!--s:bagli:hrma.analysis.hybrid_port_march-->henüz değil<!--/s--> | Yakıt kütlesi 1e-15 düzeyinde kapanıyor | Fizikten türetilen iki gerileme modeli ölçümü tutmadı (%51,6 ve %21,7); hüküm deney yasasında |
| Hibrit motorun imalat planı ve maliyeti | <!--s:bagli:hrma.analysis.hybrid_manufacturing-->henüz değil<!--/s--> | Kütle toplamı parça listesiyle aynı | 11 satırın fiyat kaynağı yok; toplam maliyet verilmez |
| Tasarım uzayı: görevden motora arama | <!--s:bagli:hrma.design_space.explorer-->henüz değil<!--/s--> | Bulunan 12 noktanın 12'si motorun kendisiyle yeniden koşunca aynı | Arama yakınsamış değil: elle bulunan 629 kg'lık aracı kaçırıp 1772 kg buldu |
| Mühendislik aktarım paketi (ANSYS, Abaqus, CalculiX) | <!--s:bagli:hrma.export.transfer.package-->henüz değil<!--/s--> | CalculiX'te kapalı form kıyası: çevresel gerilme %0,005 | Katı örnekte en büyük von Mises −%0,1145 (ölçüt %0,1); hedef programlarda içe aktarma denenmedi |
| Yapay zekâ paneli (kullanıcının kendi Claude ya da ChatGPT aboneliğiyle) | <!--s:bagli:hrma.ai_bridge.manager-->evet<!--/s--> | Sahte sağlayıcıyla uçtan uca | Gerçek hesapla sınanmadı |

---

## 3. Analiz modülleri

`hrma/analysis/` altındaki başlıca modüller:

| Modül | Ne hesaplar |
|---|---|
| `acoustic_modes.py` | Silindirik hazne akustik kip frekansları |
| `bolted_joint.py`, `part_flange_joint.py` | Cıvatalı flanş ve kapak bağlantısı |
| `heat_transfer_analysis.py` | Hazne cidar sıcaklığı, Bartz ısı akısı, Leckner gaz ışınımı |
| `igniter_sizing.py`, `part_igniter.py` | Ateşleyici enerji, debi ve gövde boyutlandırması |
| `kinetic_efficiency.py` | Kademeli nozul kinetik verimi |
| `launch_site.py`, `launch_site_flight.py` | Konum → rakım → atmosfer → yerçekimi; saha uçuşu |
| `nozzle_flow_1d.py` | Yarı-1B sıkıştırılabilir nozul akışı |
| `pressure_vessel.py`, `structural_analysis.py` | Basınçlı kap, cidar gerilmesi, emniyet katsayısı |
| `regen_cooling.py` | İstasyon istasyon yürüyen rejeneratif soğutma |
| `regression_analysis.py` | Hibrit yakıt gerileme hızı |
| `safety_analysis.py` | Tehlike ve risk değerlendirmesi |
| `six_dof_trajectory.py`, `six_dof_slosh.py` | 6 serbestlik dereceli uçuş ve tank çalkantısı bağlaşımı |
| `slosh_analysis.py`, `slosh_fem_axisym.py` | Tank çalkantısı: silindir ve yüklenen tank geometrisi |
| `tank_blowdown.py` | N₂O kendinden basınçlı tank boşalması |
| `thermal_protection.py` | Ablatif, ısı yutucu ve ışınımla soğutmalı ısıl koruma |
| `trajectory_analysis.py` | Nokta kütle uçuş |
| `transient_ballistics.py` | Zaman çözümlü iç balistik |
| `turbopump_sizing.py` | Turbopompa tek nokta boyutlandırması |
| `two_phase_loss.py` | Katı motorda tanecikli akış Isp kaybı |
| `uncertainty.py`, `uq_adapters.py` | Monte Carlo belirsizlik |
| `valve_feedline.py`, `water_hammer.py` | Vana, sıvı hat basınç bütçesi, kapalı form su koçu |

**Sonlu elemanlar (`hrma/fea/`):** eksenel simetrik yapısal ve ısıl çözücü,
katı yakıt tanesi için 2B düzlem şekil değiştirme çözücüsü. Hangi çözücünün
hazır olduğunu paket kendisi beyan eder (`hrma/fea/__init__.py`,
`MODULE_STATUS`). Uçlar: `/api/fea/structural`, `/api/fea/thermal`,
`/api/fea/planar-grain`.

**Uzun hesaplar ayrı süreçte koşar.** 2B ve 3B akış ile yapısal ve ısıl
çözümler `/api/analysis-jobs` üzerinden başlatılır; ilerleme çözücünün kendi
sayacından gelir, "Durdur" hesabı gerçekten durdurur.

---

## 4. Malzeme ve veri tabanları

- **Malzeme:** <!--s:malzeme-->24<!--/s--> kayıt (`hrma/data/materials_db.py`):
  çelikler, alüminyum ve titanyum alaşımları, Inconel, bakır alaşımları, ateşe
  dayanıklı metaller, grafit, karbon-karbon, ablatif astar. Sıcaklığa göre
  azaltılmış özellikler yapısal ve ısıl hesapları besler.
- **Deney veri tabanı:** <!--s:dogrulama_kaydi-->226<!--/s--> kayıt
  (<!--s:dogrulama_hibrit-->151<!--/s--> hibrit, <!--s:dogrulama_kati-->53<!--/s-->
  katı, <!--s:dogrulama_sivi-->22<!--/s--> sıvı), her biri kaynağıyla
  (`hrma/data/validation_records/`). Girdi ile ölçüm ayrı alanlardadır; ölçülen
  değer modele girdi olup "tahmin" diye raporlanamaz. Kayıtların
  <!--s:kor_skorlu-->102<!--/s--> tanesi tahminle kıyaslanır; kalanında modelin
  istediği bir girdi yayımlanmamıştır ya da yapılandırma kapsam dışıdır.

---

## 5. Ölçülen doğruluk

Aşağıdaki sayılar [`docs/VALIDATION_STATUS.md`](../VALIDATION_STATUS.md)
belgesindeki makine üretimi tablodan alınır (koşu tarihi
<!--s:kor_tarih-->2026-12-23<!--/s-->); tam liste, en kötü vakalar ve örneklem
notları oradadır. Sapma = (tahmin − ölçüm) / ölçüm.

| Büyüklük | Kayıt | Ortalama sapma % | Ortanca mutlak hata % |
|---|---|---|---|
| Sıvı, vakum Isp | <!--s:kor:liquid/isp_vac/main:n-->14<!--/s--> | <!--s:kor:liquid/isp_vac/main:bias-->+0,7<!--/s--> | <!--s:kor:liquid/isp_vac/main:medape-->0,9<!--/s--> |
| Hibrit, c* | <!--s:kor:hybrid/c_star/main:n-->18<!--/s--> | <!--s:kor:hybrid/c_star/main:bias-->−2,1<!--/s--> | <!--s:kor:hybrid/c_star/main:medape-->3,3<!--/s--> |
| Hibrit, Isp | <!--s:kor:hybrid/isp/main:n-->18<!--/s--> | <!--s:kor:hybrid/isp/main:bias-->+5,9<!--/s--> | <!--s:kor:hybrid/isp/main:medape-->5,0<!--/s--> |
| Hibrit, oda basıncı | <!--s:kor:hybrid/chamber_pressure/main:n-->35<!--/s--> | <!--s:kor:hybrid/chamber_pressure/main:bias-->+15,7<!--/s--> | <!--s:kor:hybrid/chamber_pressure/main:medape-->10,9<!--/s--> |
| Hibrit, gerileme hızı | <!--s:kor:hybrid/regression_rate/main:n-->35<!--/s--> | <!--s:kor:hybrid/regression_rate/main:bias-->−24,9<!--/s--> | <!--s:kor:hybrid/regression_rate/main:medape-->36,7<!--/s--> |
| Katı (AP/Al/HTPB), Isp | <!--s:kor:solid[an_ap_al_htpb]/isp/main:n-->4<!--/s--> | <!--s:kor:solid[an_ap_al_htpb]/isp/main:bias-->+5,0<!--/s--> | <!--s:kor:solid[an_ap_al_htpb]/isp/main:medape-->4,9<!--/s--> |
| Katı (HMX/AP/Al/HTPB), Isp | <!--s:kor:solid[an_hmx_ap_al_htpb]/isp/main:n-->6<!--/s--> | <!--s:kor:solid[an_hmx_ap_al_htpb]/isp/main:bias-->+6,6<!--/s--> | <!--s:kor:solid[an_hmx_ap_al_htpb]/isp/main:medape-->7,3<!--/s--> |

Kod-koda doğrulama ayrıdır: hibrit termokimya NASA CEA ile, gaz dinamiği kapalı
form bağıntılarla karşılaştırılır. Bir varsayımın matematiksel tutarlılığı
<!--s:lean_teorem-->64<!--/s--> Lean teoremiyle ispatlıdır
([`formal/README.md`](../../formal/README.md)).

---

## 6. Belirsizlik

`hrma/analysis/uncertainty.py` üç kademe tanımlar: `fast` =
<!--s:uq_fast-->200<!--/s-->, `engineering` = <!--s:uq_engineering-->1 000<!--/s-->,
`high_fidelity` = <!--s:uq_high-->3 000<!--/s--> örnek. Örnekleme Latin
hiperküptür; her çıktı ortanca ve [P5, P95] aralığıyla verilir, girdiler
Spearman sıra bağıntısıyla sıralanır. Aralık yalnız örneklenen girdilerin
yayılımıdır, modelin kendi hatasını içermez. Uç: `/api/uncertainty-analysis`.

---

## 7. Dosya biçimleri

**Okur:** `.hrma` proje dosyası; motor ve araç dosyaları
(<!--s:bicim_ice_aktarma-->.eng, .rse, .ork, .xml, .step, .stp<!--/s-->); tank iç
geometrisi (CSV, XYZ, PLY, STL, STEP ya da (r, z) profili); statik ateşleme
verisi (CSV).

**Yazar:**

| Biçim | Uç |
|---|---|
| STEP (parçalar gerçek katı) | `/api/export-step`; tam motor montajı `/api/cad/assembly` |
| STL | `/api/export-stl`, `/api/export-stl-zip` |
| DXF ve ölçülü teknik resim PDF'i | `/api/export-dxf`, `/api/export-drawings-pdf` |
| Rapor ve grafik PDF'i | `/api/export-pdf/<report_type>`, `/api/export-chart-pdf` |
| OpenRocket itki eğrisi (`.eng`) | `/api/export-eng`, `/api/export-openrocket` |
| Excel | `/api/export-xlsx` |
| Tam paket ZIP (STL + STEP + DXF + PDF + `.eng` + geometri) | `/api/export-complete-zip` |
| Tam paket JSON (indirme bağlantıları + analiz blokları): **yalnız API**, ekrandan çağrılmaz | `/api/generate-complete-package` |

`/api/export-cad` ve `/api/generate-complete-package` ekrana bağlı değildir,
yalnız API olarak durur. `/api/generate-complete-package` gövdesinde
`motor_data.motor_type` zorunludur. İmalat dosyaları, emniyet katsayısı 1'in
altında kalan ya da çözümü yakınsamayan motordan üretilmez.

---

## 8. HTTP yüzeyi ve testler

Program <!--s:rota-->172<!--/s--> adres sunar (statik dosyalar hariç); yeni
arayüzün <!--s:yeni_ekran-->10<!--/s--> sayfası `/yeni` altındadır. Yapay zekâ
araçları için MCP sunucusu <!--s:mcp_arac-->6<!--/s--> araç açar
(`python -m hrma.mcp`).

Test takımı <!--s:test_dosyasi taban=100-->1 200+<!--/s--> dosyada
<!--s:test_islevi taban=1000-->24 000+<!--/s--> test işlevi taşır; parametreyle
çoğalan durumlar bu sayıya girmez. Her gönderimde CI'da koşar:

```bash
MPLBACKEND=Agg PYTHONPATH=. pytest tests/ -q
```

---

## 9. Uygulama biçimi

- Kendi penceresinde açılan masaüstü uygulaması (macOS WKWebView, Windows
  WebView2); hesap yerel sunucuda, kullanıcının bilgisayarında koşar.
- Hesap ve ekranlar internet istemez. İnternet yalnız kullanıcının açtığı
  işlerde kullanılır: güncelleme denetimi, harita paketleri, uydu görüntüsü ve
  yapay zekâ paneli.
- Arayüz ve raporlar Türkçe ve İngilizcedir.
- Formüller sayfasında <!--s:formul_kutusu-->168<!--/s--> kutu vardır; sayı
  üreten her kutu, programın işleviyle sayısal olarak karşılaştırılır.
