<!--HRMA-LANG:en-->
# HRMA v3.1.0 — the complete engine in 3D, nozzle flow and 3D stress

*Released @@TARIH@@.*

HRMA 3.1.0 shows the whole engine: the 3D model on screen, the STEP file and the drawings are the same solids, down to the seals and the bolts. It adds 2D and 3D flow through the nozzle, 3D stress analysis of selected parts and natural frequencies, each with a statement of what it was compared with. The screens are new. Several published numbers change because a formula, a coefficient or an assumption was corrected; they are listed below with their old and new values.

## Highlights

- **New screens.** A new opening page and new hybrid, solid, liquid, flight, analysis, formula, guide and settings pages, in Turkish and English. The earlier pages stay available in this version.
- **The complete engine.** Injector drilled with the solver's own pattern, cooling channels and jacket, flanges, bolts, seals, insulation, throat insert, manifolds, igniter and mounting flange. Sample engines: 103 solid bodies in the hybrid, 88 in the solid motor, 84 in the liquid engine (each bolt counts as one), with no interference between them. The 3D view has a filled cutaway, selectable parts and a step-by-step assembly; STEP, STL, DXF and the drawing PDF come from the same solids.
- **Nozzle flow in 2D and 3D.** The gas flow is solved on the engine's own contour, without friction or with a turbulent wall layer. The 3D result is drawn inside the cut-open engine only when its mass flow, thrust and wall pressure agree with the 2D solution. In 2D the largest difference from the measured wall pressure of a published test nozzle is 6.5 %. Wall heat flux could not be validated and is not shown.
- **Combustion view, a preliminary study.** The flame in the port of a hybrid engine, solved with detailed chemistry. It changes no number of the engine and gives no regression rate. The sample engine takes about 40 seconds; a port far from it may not converge in 10 minutes. In the comparison test the wall heat flux was 1.66 times the measured value.
- **Parametric sweeps.** One or two variables for all three engine types: curves, a contour map with the allowed region, and a button that applies the chosen point to the engine. Every point is the engine's own calculation.
- **3D stress and natural frequencies.** Cooling channel wall, injector plate, oxidiser dome, bolted flange and gimbal lug are solved with HRMA's own 3D finite elements, and the result stands next to the closed-form value. A quantity that moves by more than 5 % between two meshes gets no verdict. Natural frequencies are given as a band and marked as not validated by a vibration test.
- **Firing life of a cooled liner.** "Withstands the pressure" and "number of firings" are two separate answers. The life band is wide: it was conservative or within a factor of 2 for the NASA chambers in OFHC copper and NARloy-Z, and 5 times too long for Zr-Cu, so its lower end carries that factor.
- **Long analyses run in the background.** Progress is the solver's own counter, Stop ends the calculation, and the rest of the program stays usable.
- **Assistant panel.** With your own Claude or ChatGPT subscription and the provider's program installed on your computer (Claude Code or Codex), you can ask about the open engine and have it changed. Signing in happens on the provider's side, and no tool call that writes runs without your approval.
- **Solid motors.** The action time is published separately from the web burn time. All twelve 70-lb BATES firings of NASA-CR-158815 are in the validation database. The two-phase loss of potassium nitrate–sugar propellants is shown as a band and is not subtracted from Isp, because the model did not meet its acceptance test.
- **Launch Site globe.** Cities appear by population at every height, with the day/night boundary and simpler panels.
- **Formulas page.** All formulas were checked numerically against the program. In 3.0.7, 37 of the 146 were written incorrectly on the page (the calculations were right); they are corrected, and each new formula is checked the same way.
- **No files from an invalid engine.** An engine whose solution did not converge, or whose structural safety factor is below 1, gives no manufacturing files; the reason is shown.
- **DXF dimension texts.** Linked dimension texts in DXF files were 100 times too large in 3.0.x (the geometry was right). Corrected.

## Numbers that change

Old value (3.0.7) → new value. A saved project keeps the coefficients stored in it.

- **HTPB hybrids: regression rate.** The pair r = 0.132·G^0.555 was not the one in the source it cited, and on 46 published HTPB/N₂O firings it gave rates 48 % too low on average; the new pair r = 0.417·G^0.347 averages 6 % too high. The grain becomes shorter and wider. 3 kN, 10 s: grain length 1062 → 657 mm, outer diameter 94.4 → 103.3 mm, dry mass 15.4 → 12.5 kg. 10 kN, 10 s: 1846 → 1290 mm, 127.0 → 135.8 mm, 65.8 → 55.6 kg. Design Isp moves by at most 0.2 %. The original paper was not read; the numbers come from a figure in Rezaei et al. (2018).
- **Hybrid injector plate.** The plate thickness comes from the real hole pattern and both the operating and the start loads. Sample hybrid: 3 → 20 mm, safety factor 0.15 → 6.73 (target 4), dry mass 11.70 → 12.69 kg. 20 kN: 3 → 30 mm. Thrust and Isp do not change.
- **Liquid injector plate with a selected material.** The published plate is the plate that is drawn. Sample engine in stainless steel 304: 20 → 40 mm, safety factor 3.11 → 4.49, dry mass 65.23 → 67.23 kg.
- **Film, ablative and radiation cooling (liquid).** The gas-side temperature is solved instead of being assumed. LOX/RP-1, 10 kN, 50 bar: film 8 % 900 → 3291 K and total heat 1296 → 383 kW; ablative 1200 → 2050 K and 1096 → 618 kW; radiation 1800 → 2747 K and 747 → 298 kW. Thrust, Isp, flow and throat do not change. A chamber cooled by film alone at 50 bar is now reported as melting and gives no manufacturing files.
- **Dump cooling (liquid).** Coolant outlet temperature, temperature rise, channel velocity and Reynolds number rested on an assumed coolant flow. Enter the share of fuel that is dumped and they are solved along the channel; without it they stay empty.
- **Propellant tanks with ellipsoidal heads:** @@to be filled at release: length, mass, flight@@
- **Aluminised solid motors: altitude table and small throats:** @@to be filled at release@@
- **Water hammer: valve closing time:** @@to be filled at release@@
- **N₂O injector: number and size of holes:** @@to be filled at release@@
- **Bolted flanges: safety factor:** @@to be filled at release@@
- **Regenerative cooling: heat load of a bell nozzle, carbon layer verdict:** @@to be filled at release@@
- **Cooled liner: pressure margin:** @@to be filled at release@@
- **Oxidiser-rich turbines, pump speed and engine mass:** @@to be filled at release@@
- **Hybrid burn time (liquid feed and gas tail shown separately):** @@to be filled at release@@
- **ABS hybrids: regression rate:** @@to be filled at release@@
- **Solid motors: first transverse acoustic mode, forward closure:** @@to be filled at release@@
- **2D nozzle flow: second-order boundaries:** @@to be filled at release@@

## Updating

- The in-app update takes about 4 minutes. Do not open HRMA until it has finished.
- Projects saved with 3.0.0 to 3.0.7 open in 3.1.0. An HTPB project that stores the old regression pair keeps its old result, and HRMA says so when it computes.
- Installer size: @@to be filled at release: DMG and EXE@@

<!--HRMA-LANG:tr-->
# HRMA v3.1.0 — motorun tamamı 3B, nozul akışı ve 3B gerilme

*Yayın tarihi: @@TARIH@@.*

HRMA 3.1.0 motorun tamamını gösterir: ekrandaki 3B model, STEP dosyası ve teknik resimler contalara ve cıvatalara kadar aynı katılardır. Nozulda 2B ve 3B akış, seçili parçalarda 3B gerilme ve doğal frekans hesabı eklenir; her birinin neyle karşılaştırıldığı yazılır. Ekranlar yenidir. Bir formül, katsayı ya da kabul düzeltildiği için bazı yayımlanmış sayılar değişir; eski ve yeni değerleri aşağıdadır.

## Öne çıkanlar

- **Yeni ekranlar.** Yeni açılış sayfası ve yeni hibrit, katı, sıvı, uçuş, analiz, formül, kılavuz ve ayar sayfaları; Türkçe ve İngilizce. Önceki sayfalar bu sürümde de açılabilir.
- **Motorun tamamı.** Çözücünün kendi deseniyle delinmiş enjektör, soğutma kanalları ve ceket, flanşlar, cıvatalar, contalar, yalıtım, boğaz eki, manifoldlar, ateşleyici ve bağlantı flanşı. Örnek motorlar: hibritte 103, katı motorda 88, sıvıda 84 katı gövde (her cıvata ayrı sayılır); aralarında çakışma yok. 3B görünümde dolu kesit, seçilebilir parçalar ve adım adım montaj vardır; STEP, STL, DXF ve teknik resim PDF'i aynı katılardan çıkar.
- **Nozulda 2B ve 3B akış.** Gaz akışı motorun kendi konturunda, sürtünmesiz ya da türbülanslı cidar tabakasıyla çözülür. 3B sonuç, debisi, itkisi ve duvar basıncı 2B çözümle uyuşursa kesilmiş motorun içinde çizilir. 2B'de, yayımlanmış bir deney nozulunun ölçülen duvar basıncıyla en büyük fark %6,5'tir. Duvar ısı akısı doğrulanamadı ve gösterilmez.
- **Yanma görünümü, ön çalışma.** Hibrit motorun portundaki alev, ayrıntılı kimyayla çözülür. Motorun hiçbir sayısını değiştirmez ve gerileme hızı vermez. Örnek motor yaklaşık 40 saniye sürer; ondan uzak bir port 10 dakikada yakınsamayabilir. Karşılaştırma deneyinde duvar ısı akısı ölçülenin 1,66 katı çıktı.
- **Parametrik tarama.** Üç motor tipinde bir ya da iki değişken: eğriler, izin verilen bölgeyle eş yükselti haritası ve seçilen noktayı motora uygulayan düğme. Her nokta motorun kendi hesabıdır.
- **3B gerilme ve doğal frekans.** Soğutma kanalı cidarı, enjektör plakası, oksitleyici kubbesi, cıvatalı flanş ve gimbal kulağı HRMA'nın kendi 3B sonlu elemanlarıyla çözülür; sonuç kapalı form değerinin yanında durur. İki ağ arasında %5'ten çok oynayan büyüklüğe hüküm verilmez. Doğal frekanslar bant olarak verilir ve titreşim deneyiyle doğrulanmadığı yazılır.
- **Soğutmalı astarın ateşleme ömrü.** "Basınca dayanır" ile "kaç ateşleme" iki ayrı cevaptır. Ömür bandı geniştir: OFHC bakır ve NARloy-Z'den yapılmış NASA odalarında temkinli ya da 2 kat içinde çıktı, Zr-Cu'da 5 kat uzun; bu yüzden bandın alt ucu bu payı taşır.
- **Uzun hesaplar arka planda koşar.** İlerleme çözücünün kendi sayacıdır, Durdur hesabı bitirir, programın kalanı kullanılabilir kalır.
- **Yapay zekâ paneli.** Kendi Claude ya da ChatGPT aboneliğinizle ve sağlayıcının bilgisayarınızda kurulu programıyla (Claude Code ya da Codex) açık motor hakkında soru sorabilir, motoru değiştirtebilirsiniz. Giriş sağlayıcının tarafında yapılır; yazan hiçbir araç çağrısı onayınız olmadan çalışmaz.
- **Katı motorlar.** Etki süresi web yanma süresinden ayrı yayımlanır. NASA-CR-158815'in on iki 70 lb BATES ateşlemesinin hepsi doğrulama veritabanındadır. Potasyum nitrat–şeker yakıtların iki fazlı kaybı bant olarak gösterilir ve Isp'den düşülmez, çünkü model kabul sınavını geçmedi.
- **Fırlatma Sahası küresi.** Şehirler her yükseklikte nüfuslarına göre görünür; gece/gündüz sınırı ve daha sade paneller vardır.
- **Formüller sayfası.** Bütün formüller programla sayısal olarak karşılaştırıldı. 3.0.7'de 146 formülün 37'si sayfada yanlış yazılmıştı (hesaplar doğruydu); düzeltildi, yeni formüller de aynı yolla sınanır.
- **Geçersiz motordan dosya çıkmaz.** Çözümü yakınsamayan ya da yapısal emniyet katsayısı 1'in altında kalan motor imalat dosyası vermez; neden yazılır.
- **DXF ölçü yazıları.** 3.0.x'te DXF dosyalarının bağlı ölçü yazıları 100 kat büyüktü (geometri doğruydu). Düzeltildi.

## Değişen sayılar

Eski değer (3.0.7) → yeni değer. Kayıtlı proje, içinde yazılı katsayıları korur.

- **HTPB hibritler: gerileme hızı.** r = 0,132·G^0,555 çifti, atıf verdiği kaynağın çifti değildi ve yayımlanmış 46 HTPB/N₂O ateşlemesinde hızı ortalama %48 düşük veriyordu; yeni çift r = 0,417·G^0,347 ortalama %6 yüksek kalıyor. Yakıt bloğu kısalır ve genişler. 3 kN, 10 s: boy 1062 → 657 mm, dış çap 94,4 → 103,3 mm, kuru kütle 15,4 → 12,5 kg. 10 kN, 10 s: 1846 → 1290 mm, 127,0 → 135,8 mm, 65,8 → 55,6 kg. Tasarım Isp'si en çok %0,2 oynar. Asıl makale okunmadı; sayılar Rezaei ve ark. (2018) makalesindeki bir şekilden alındı.
- **Hibrit enjektör plakası.** Plaka eti gerçek delik deseninden ve hem çalışma hem başlatma yükünden bulunur. Örnek hibrit: 3 → 20 mm, emniyet katsayısı 0,15 → 6,73 (hedef 4), kuru kütle 11,70 → 12,69 kg. 20 kN: 3 → 30 mm. İtki ve Isp değişmez.
- **Malzemesi seçilmiş sıvı enjektör plakası.** Yayımlanan plaka, çizilen plakadır. 304 paslanmaz çelikli örnek motor: 20 → 40 mm, emniyet katsayısı 3,11 → 4,49, kuru kütle 65,23 → 67,23 kg.
- **Film, ablatif ve ışınımla soğutma (sıvı).** Gaz yüzü sıcaklığı varsayılmaz, çözülür. LOX/RP-1, 10 kN, 50 bar: film %8 900 → 3291 K ve toplam ısı 1296 → 383 kW; ablatif 1200 → 2050 K ve 1096 → 618 kW; ışınım 1800 → 2747 K ve 747 → 298 kW. İtki, Isp, debi ve boğaz değişmez. 50 bar'da yalnız filmle soğutulan oda artık "eriyor" hükmü alır ve imalat dosyası vermez.
- **Dışarı atmalı soğutma (sıvı).** Soğutucu çıkış sıcaklığı, sıcaklık artışı, kanal hızı ve Reynolds sayısı varsayılan bir soğutucu debisine dayanıyordu. Atılan yakıt payını girince kanal boyunca çözülür; girilmezse boş kalır.
- **Elipsoidal başlıklı itici tankları:** @@bağlamada dolacak: tank boyu, kütlesi, uçuş@@
- **Alüminyumlu katı motorlar: irtifa tablosu ve küçük boğaz:** @@bağlamada dolacak@@
- **Su koçu: vana kapanma süresi:** @@bağlamada dolacak@@
- **N₂O enjektörü: delik sayısı ve çapı:** @@bağlamada dolacak@@
- **Cıvatalı flanşlar: emniyet katsayısı:** @@bağlamada dolacak@@
- **Rejeneratif soğutma: çan nozulun ısı yükü, kurum tabakası hükmü:** @@bağlamada dolacak@@
- **Soğutmalı astar: basınç payı:** @@bağlamada dolacak@@
- **Oksitleyicice zengin türbinler, pompa devri ve motor kütlesi:** @@bağlamada dolacak@@
- **Hibrit yanma süresi (sıvı besleme ve gaz kuyruğu ayrı):** @@bağlamada dolacak@@
- **ABS hibritler: gerileme hızı:** @@bağlamada dolacak@@
- **Katı motorlar: birinci enine akustik kip, ön kapak:** @@bağlamada dolacak@@
- **2B nozul akışı: ikinci mertebe sınırlar:** @@bağlamada dolacak@@

## Güncelleme

- Uygulama içi güncelleme yaklaşık 4 dakika sürer. Bitene kadar HRMA'yı açmayın.
- 3.0.0 ile 3.0.7 arasında kaydedilen projeler 3.1.0'da açılır. Eski gerileme çiftini taşıyan HTPB projesi eski sonucunu verir ve HRMA bunu hesapta söyler.
- Kurulum paketi boyutu: @@bağlamada dolacak: DMG ve EXE boyutu@@
