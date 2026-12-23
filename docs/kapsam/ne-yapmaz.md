# Ne Yapmaz — Kapsam Dışı Olanlar

**Belgenin anlattığı sürüm: 3.1.0**
**Kapsam:** HRMA'nın *yapmadığı* şeyler ve her birinin kodda nerede beyan
edildiği. Yaptıkları [ne-yapar.md](ne-yapar.md), modellerin geçerli olduğu
aralıklar [gecerlilik-zarfi.md](gecerlilik-zarfi.md) belgesindedir.

**Atıf biçimi:** kod atıfları satır numarasıyla değil, dosya ve sembol adıyla
verilir (ör. `hrma/flow/quasi1d.py`, `QUASI1D_NOT_MODELLED`). Atıf yapılan her
dosya, sembol, uç ve uyarı kodunun ağaçta durduğunu
`tests/test_belge_tutarliligi.py` denetler. Sürüm bu belgenin üstüne çıkınca o
test kırmızı olur: belge yeniden okunup damgası yenilenir.

**"Programda" sorusu:** 3.1.0'ın yeni hesaplarından bazıları yazılmış ve
sınanmış, ama henüz motor sonucuna bağlanmamıştır. Hangisinin bağlı olduğu
[ne-yapar.md](ne-yapar.md) §2 tablosunda koddan üretilir.

---

## 1. HRMA genel amaçlı bir CFD paketi değildir

**Ne var.** Nozul iç akışı üç düzeyde çözülür:

- **Yarı-1B** (`hrma/flow/quasi1d.py`; uç `/api/flow-analysis`): saniyeden kısa
  tarama. Cidar sürtünmesi, ısı kaybı, iki boyutlu etkiler ve gerçek gaz
  modellenmez (`QUASI1D_NOT_MODELLED`).
- **2B eksenel simetrik** (`hrma/cfd/`; uç `POST /api/cfd/nozzle`): kararlı hâl
  sonlu hacim. Sürtünmesiz, laminer ya da Spalart–Allmaras (SA-neg) türbülanslı.
  İki çözünürlük vardır (`hrma/app.py`, `CFD_RESOLUTION_LEVELS`: `coarse` 60×12,
  `standard` 120×24).
- **3B** (`hrma/cfd3d/run3d.py`): tam çevre ya da dilim. Sonuç ancak aynı
  girdiyle koşan 2B çözümle debi, itki ve duvar basıncında uyuşursa çizilir
  (`hrma/cfd3d/gate.py`, `BANDS`; bantlar HRMA'nın kendi ölçütüdür).

**Ne yapmaz.** Her koşu, modellemediği fiziği yanıtında beyan eder
(`hrma/cfd/__init__.py`, `CFD_NOT_MODELLED`; `hrma/cfd/viscous.py`,
`VISCOUS_NOT_MODELLED`; `hrma/cfd/sa_neg.py`, `SA_NOT_MODELLED`).

- **Duvar ısı akısı yayımlanmaz.** 2B ve 3B çözümde duvar ısısı deneyle
  doğrulanamadı; ekran debi, itki ve duvar basıncını gösterir. Isı yükü motorun
  kendi ısı geçişi modelinden (Bartz) gelir.
- **Nozul akışında kimyasal tepkime ve gerçek gaz yoktur.** Gaz kalorik mükemmel,
  bileşimi donmuştur. Ayrıntılı kimyalı akış ayrı bir hesaptır; programda:
  <!--s:bagli:hrma.chemistry.reader-->evet<!--/s-->. Hibrit motorun portunu ve bir gaz oda deneyini
  çözer, "Ön çalışma" etiketini taşır ve motorun hiçbir sayısını değiştirmez.
  Gerileme hızı, sıvı püskürtme ve motorun kendi enjektörü bu hesapta yoktur.
- **Zaman doğruluğu yoktur.** Akış kararlı hâle sürülür; ateşleme ve sönme
  geçişi görünmez. Zamana bağlı 3B çözücü programda:
  <!--s:bagli:hrma.cfd3d.unsteady-->henüz değil<!--/s-->.
- **Ayrılmış bölgenin kendisi çözülmez.** Ayrılma kararı ampirik ölçütlerle
  verilir (`hrma/flow/separation.py`, `SEPARATION_NOT_MODELLED`): yan kuvvet,
  FSS/RSS ayrımı, ateşleme ve sönme histerezisi modellenmez.
- **Türbülanslı kipte** geçiş, pürüzlülük, dönme ve sıkıştırılabilirlik
  düzeltmesi yoktur; duvar sıcaklığı sınır koşuludur, cidar iletimi akışla
  birlikte çözülmez.
- **Kullanıcı başka geometri ya da sınır koşulu tanımlayamaz.** Yalnız motorun
  kendi nozulu çözülür.

**Geçerlilik sınırları.**

- Geri basınç verilen, şoklu ve aşırı genişlemiş koşularda çıkışta ters akış
  oluşabilir (3.0.0 ölçümünde 42 koşunun 22'si). Bu koşular "yakınsamadı" ve
  `suspect` ayrılma hükmüyle döner; çıkış bölgesindeki duvar basıncı nitel
  okunur.
- Öz tutarlılık kapısı yalnız örtük ikinci mertebe yolu kapsar
  (`hrma/cfd/steady.py`, `SELFCONSISTENCY_GATE_SCOPE`).
- Yakınsama tablosu tek bir konik kontur ailesiyle ölçülmüştür (`hrma/app.py`,
  `CFD_MEASURED_CONVERGENCE`); `standard` düzeyde daralma oranı 7,095 olan vaka
  20 000 adımda yakınsamamıştır.

**Emekli uç.** `/api/cfd-analysis` HTTP **501** döner ve `/api/flow-analysis`i
gösterir (`hrma/app.py`, `perform_cfd_analysis`).

## 2. HRMA bir CMA sınıfı ablasyon çözücüsü değildir

Ablatif kalınlık **etkin ablasyon ısısı (Q\*)** modeliyle boyutlanır
(`hrma/analysis/thermal_protection.py`,
`ThermalProtectionAnalyzer.ablative_thickness`). Piroliz cephesinin ilerlemesi,
kömür tabakasındaki gözenek akışı, ayrışma kinetiği ve derinlemesine enerji
dengesi modellenmez. Üfleme etkisi yüzey enerji dengesinde B′ üzerinden çözülür
(`_blowing_reduction`).

Model aralığının dışında kalınlık verilmez: `thickness_status='NOT_MODELLED'`
olur ve neden yazılır (gerileme hızı tavanı: `RECESSION_VALID_MAX_MM_S`).

## 3. HRMA bir sertifikasyon, kalifikasyon veya uygunluk aracı değildir

Mevzuat uygunluğu değerlendirilmez. `hrma/analysis/safety_analysis.py`,
`_check_safety_compliance` beş alanın beşi için de `NOT_EVALUATED` döner (NFPA,
OSHA, DOT, yerel mevzuat, sigorta). Uygunluk değerlendirmesi madde madde
gereksinim karşılaştırması, tesis bilgisi ve yetkili bir değerlendirici ister.

Belgelerde ve ekranda kazanılmamış hüküm dili de makinece taranır
(`tools/iddia_lint.py`); denetim CI'da koşar.

## 4. HRMA bir emniyet kapısı değildir

`hrma/analysis/safety_limits.py`, `SafetyLimits` yalnız model girdisinin
fiziksel olarak anlamlı aralıkta olup olmadığına bakar. Boğaz çapı sınırların
dışındaysa sonuçta `warn.liquid.throat_diameter_outside_safe_bounds` uyarısı
çıkar; bu bir aralık uyarısıdır, işletme emniyeti hükmü değildir. Hiç denetim
koşmadıysa rapor "NOT EVALUATED", ihlal yoksa "NO LIMIT VIOLATIONS DETECTED"
yazar.

Emniyet katsayısı 1'in altında kalan ya da çözümü yakınsamayan motordan imalat
dosyası üretilmez. Bu ret, dosya verilen motorun güvenli olduğu anlamına gelmez.

## 5. HRMA imalat toleransı, imalat kabulü veya güvenilirlik hükmü vermez

- **Yıldız tanesi profil toleransı ve çekirdek konumu:** sayı verilmez
  (`hrma/engines/solid_rocket_engine.py`, `manufacturing_tolerance_basis`,
  `manufacturing_precision_status`); değer kullanıcının detay resminde
  belirlenir.
- **Bağlantı güvenilirliği (olasılıksal):** dayanım ve yük dağılımları
  olmadığından yüzde verilmez (`hrma/engines/solid_rocket_engine.py`,
  `joint_reliability_status`). Yerine belirli cıvata emniyet katsayıları vardır.
- **Akma sonrası ömür:** soğutmalı astarın "basınca dayanım" ve "çevrim ömrü"
  iki ayrı sorudur; ömür bandı yalnız 3B gerilme ekranında ve istenen ateşleme
  sayısı girilince değerlendirilir.
- **Kaynak, yüzey pürüzlülüğü, kalıntı gerilme ve kalıcı şekil değiştirme**
  imalat dosyalarında yer almaz.

## 6. HRMA'nın motor sonucu ateşleme geçici rejimini içermez

Katı, sıvı ve hibrit motorun yayımlanan itki ve basınç eğrileri tam gelişmiş
yanmayla başlar; alev yayılması ve basınç yükselmesi eğride yoktur. Başlatma,
kapatma, kısma ve yeniden ateşleme için ayrı bir 0B model yazılmıştır
(`hrma/analysis/engine_transient.py`, `NOT_MODELLED`); programda:
<!--s:bagli:hrma.analysis.engine_transient-->henüz değil<!--/s-->. O model de
yanma gecikmesini, vana süresini ve mil ataletini girdi olarak ister; kimyasal
kinetik ve patlama dalgası çözmez.

Ateşleyici modülü enerji ve debi verir (`hrma/analysis/igniter_sizing.py`,
`NOT_MODELLED`); tutuşma kimyası, hipergolik tutuşma ve elektriksel ateşleme
zinciri kapsam dışıdır.

## 7. HRMA bir kontrol sistemi veya TVC tasarım aracı değildir

Gimbal modülü yük verir, eyleyici ve kontrol tasarlamaz
(`hrma/analysis/gimbal_mount.py`, `NOT_MODELLED`): eyleyici dinamiği, kontrol
döngüsü, yatak sürtünmesi, esnek hat direnci, nozul yan yükü ve jiroskopik
bağlaşım yoktur. Otopilot ve güdüm hesabı da yapılmaz.

## 8. HRMA genel bir yanma kararsızlığı hükmü vermez

Hükümler mekanizmayla sınırlıdır; her biri kapsamı ve gerekçesiyle gelir
(`hrma/stability/__init__.py`, `make_verdict`):

- **Sıvı, besleme bağlaşımlı düşük frekans (chug):** `hrma/stability/chug.py`,
  `assess_chug`. Hesaplanan sınır, motor yapılandırmasına göre emniyetli ya da
  emniyetsiz yönde sapabilir.
- **Katı, toplu (L\*) kip, sıfır ısıl gecikme:** `hrma/stability/chamber.py`,
  `bulk_mode_zero_lag`.
- **Hibrit, düşük frekans:** yalnız kipin varlığı ve frekansı; hüküm her zaman
  `marginal` (`hrma/stability/hybrid_lfi.py`, `assess_hybrid_lfi`).

Yüksek frekanslı akustik kiplerde hüküm yoktur: kipin nerede olduğu hesaplanır,
yanmanın onu besleyip beslemediği söylenmez (`hrma/analysis/acoustic_modes.py`,
`NOT_MODELLED`). Katı ve hibritte boyuna kipler için kritik yanma tepkisi eşiği
verilir; eşik hüküm değildir. Kipleri n–τ ile sıralayan yeni hesap programda:
<!--s:bagli:hrma.stability.n_tau-->henüz değil<!--/s-->; bandı geniştir ve
tasarımı tek başına temize çıkarmaz.

Modellenmeyenler (`hrma/stability/__init__.py`, `STABILITY_NOT_MODELLED`;
`hrma/stability/damping.py`, `DAMPING_NOT_MODELLED`): doğrusal olmayan
davranış (tetikleme, limit çevrim), ayrıntılı alev dinamiği, girdap kopması,
POGO, cidar ve tane sönümü.

## 9. HRMA gaz besleme hattı boyutlandırmaz

Vana ve hat modülü sıkıştırılamaz sıvı içindir (`hrma/analysis/valve_feedline.py`,
`NOT_MODELLED`). Gaz hattı, iki fazlı akışın basınç düşümü, vana iç geometrisi,
kavitasyon hasarı ve besleme sistemi dinamiği kapsam dışıdır. Su koçu motor
sayfasında kapalı formla hesaplanır; zaman çözümlü hesap programda:
<!--s:bagli:hrma.analysis.water_hammer_moc-->henüz değil<!--/s-->.

## 10. HRMA'nın motor sonucu turbopompa haritası veya rotor dinamiği içermez

Motor sayfasındaki turbopompa hesabı tek tasarım noktasıdır
(`hrma/analysis/turbopump_sizing.py`, `NOT_MODELLED`): kavitasyon dinamiği,
tasarım dışı performans, rotor dinamiği, çark ve kanat dayanımı, türbin akış
ayrıntısı yoktur. NPSH payı kararlı hâl karşılaştırmasıdır.

Çark, indüser, salyangoz, türbin ve mili boyutlandıran ayrıntılı tasarım
programda: <!--s:bagli:hrma.analysis.turbopump_design-->henüz değil<!--/s-->.
Pompa haritası onda da yoktur.

## 11. HRMA katı yakıt tanesini viskoelastik ya da 3B çözmez

Tane kesiti için 2B düzlem şekil değiştirme çözücüsü vardır
(`hrma/fea/planar_grain.py`; uç `POST /api/fea/planar-grain`;
`MODULE_STATUS['planar_grain'] = 'IMPLEMENTED'`). Desteklenen kesitler `bates`,
`star`, `finocyl` ve `slotted`; ötekiler adıyla reddedilir (`hrma/fea/bridge.py`,
`PLANAR_GRAIN_SUPPORTED_TYPES`).

- **Doğrusal elastiktir.** Katı yakıt viskoelastiktir (NASA SP-8073); süre ve
  yükleme hızı etkisi yoktur. Ön boyutlandırma içindir, kabul analizi değildir.
- **Uzun tane** varsayılır; uç etkisi yoktur. 3B tane çözümü yoktur.
- Soğuma büzülmesi eşdeğer ısıl yükle taşınır; sıcaklık alanı düzgün sayılır.
- Dış yüzey rijit gövdeye yapışık kabul edilir; gövdenin esnemesi port
  gerinimini büyütür ve modellenmez.

## 12. HRMA uçuşta büyük hücum açısını çözmez

- 6 serbestlik dereceli uçuşun aerodinamiği doğrusal, küçük açılı Barrowman
  kuramıdır (yaklaşık 15°'ye kadar). Takla, aeroelastisite ve kanat–dönü
  etkileşimi yoktur.
- Tank çalkantısı bağlaşımı doğrusaldır; genlik sınırı aşılınca bağlaşık uçuş
  sayıları yayımlanmaz.
- Ray boyu verilmezse ray modellenmez
  (`warn.trajectory.launch_rail_not_modelled`;
  `hrma/analysis/trajectory_analysis.py`, `_resolve_rail_length`).
- İniş, balistik ya da girilen paraşüt ölçüleriyle hesaplanır; paraşüt, kordon
  ve açılma şoku tasarlanmaz.
- Dünya dönüşünün taşıma hızı, yerel yerçekimi sapması ve günün gerçek
  atmosferi yoktur (`hrma/analysis/launch_site.py`, `NOT_MODELLED`). Coriolis,
  fırlatma enlemi verilince hesaba girer (`CORIOLIS_MODELLING`).

## 13. HRMA katı motorda tanecik dinamiğini çözmez

İki fazlı Isp kaybı kestiricisi tek bir ortalama çap kullanır; boyut dağılımı,
birleşme ve kırılma, tanecik–duvar çarpması ve donma gecikmesi yoktur
(`hrma/analysis/two_phase_loss.py`, `NOT_MODELLED`). Potasyum nitrat–şeker
yakıtlarda kayıp, ölçüme karşı kabul sınavını geçmediği için yalnız bant olarak
verilir; Isp'den düşülmez.

## 14. HRMA'nın 3B sonlu eleman hesabı bütün motorun yapısal onayı değildir

Analiz ekranındaki 3B gerilme hesabı seçilmiş parçalar içindir (soğutma kanalı,
enjektör plakası, oksitleyici kubbesi, cıvatalı flanş, gimbal kulağı). İki ağ
arasında %5'ten çok oynayan büyüklükten hüküm çıkmaz. Doğal frekanslar bant
olarak ve "doğrulanmamış" etiketiyle verilir; ince gövdenin kabuk kipleri
yayımlanmaz. Yorulma ve kırılma mekaniği, kaynak bölgesi, darbe ve rastgele
titreşim yoktur.

## 15. HRMA katı yakıt üretimi, işlenmesi veya test güvenliği hakkında talimat vermez

Yakıt hazırlama, karıştırma, dökme, depolama, taşıma, ateşleyici hazırlığı, test
standı kurulumu ve güvenlik mesafesi kapsam dışıdır. Bu konular yerel
mevzuatın ve yetkili bir sorumlunun alanıdır:
[yasaklar-ve-sorumluluk.md](yasaklar-ve-sorumluluk.md).

## 16. HRMA uçuş yazılımı veya gerçek zamanlı denetleyici değildir

HRMA masaüstünde çalışan bir ön tasarım ve analiz programıdır. Uçuş donanımına
gömülmez, gerçek zamanlı döngüde koşmaz, uçuş sonlandırma veya emniyet kilidi
işlevi görmez, insanlı sistem gereksinimlerine göre geliştirilmemiştir.

---

## Özet tablo

| Alan | HRMA'nın verdiği | HRMA'nın vermediği |
|---|---|---|
| Nozul içi akış | Yarı-1B, 2B (sürtünmesiz, laminer, türbülanslı) ve 3B kararlı akış; ampirik ayrılma hükmü | Doğrulanmış duvar ısı akısı, nozulda tepkimeli akış, geçici rejim, ayrılmış bölge, başka geometri |
| Isıl koruma | Q\* tabanlı ablatif kalınlık, ısı yutucu, ışınım dengesi | Piroliz cephesi, CMA sınıfı çözüm |
| Yapı | Kapalı form cidar ve burkulma, eksenel simetrik sonlu elemanlar, tane kesiti, seçili parçalarda 3B gerilme | Viskoelastik tane, bütün motorun 3B onayı, güvenilirlik yüzdesi, imalat kabulü |
| Emniyet | Model sınırı denetimi, tehlike listesi | Uygunluk hükmü, işletme emniyeti kararı |
| Besleme | Sıvı hat basınç bütçesi, vana kapasitesi, kapalı form su koçu | Gaz hattı, iki fazlı hat akışı, POGO |
| Turbopompa | Tek nokta boyutlandırma | Pompa haritası, tasarım dışı çalışma |
| Ateşleme | Enerji, debi ve ateşleyici gövdesi | Tutuşma kimyası, elektrik zinciri |
| Uçuş | Nokta kütle, küçük açılı 6 serbestlik derecesi, tank çalkantısı bağlaşımı, iniş | Büyük açı, takla, aeroelastisite, paraşüt tasarımı |
| Yanma kararsızlığı | Kip frekansları, mekanizmayla sınırlı hükümler, kritik tepki eşiği | Yüksek frekans hükmü, doğrusal olmayan davranış |
