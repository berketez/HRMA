# Changelog · Değişiklik günlüğü

All notable changes to HRMA are listed here, newest first. Each entry is
written twice: English first, then Turkish. The in-app **Release Notes**
window carries the full, item-by-item list for every version.

HRMA'daki kayda değer değişiklikler burada, en yenisi en üstte olacak şekilde
listelenir. Her kayıt iki dilde yazılır: önce İngilizce, sonra Türkçe.
Uygulama içindeki **Sürüm Notları** penceresi her sürümün kalem kalem tam
listesini taşır.

---

## 3.1.0 — English
*Released 2026-12-26.*

HRMA 3.1.0 replaces the screens, draws the complete engine, and adds flow, stress, stability, start-up, turbopump and design-search calculations. Every new analysis states what it was compared with and which criterion it did not meet (`docs/VALIDATION_STATUS.md`). Published numbers that changed are listed at the end with their old and new values.

### Corrected faults of 3.0.7

- **NASA CEA on a Mac.** On Macs without the Homebrew gcc package the CEA library (RocketCEA) did not load: pump-fed LOX/RP-1 engines were not calculated, and the c* of solid motors shifted by about 0.2 %. The library now comes with the package. The oldest supported macOS is 12.
- **Security.** The fuel name in a project file from someone else could run as code on the old solid page; it is now plain text.

### Screens

- **New pages.** Opening page, hybrid, solid, liquid, flight, analysis, design space, formulas, user guide, release notes and settings share one design in Turkish and English. The earlier hybrid, solid and liquid pages stay available.
- **Complete engine in the 3D view.** The view shows the solids of the STEP assembly: filled cutaway, selectable parts with their names, exploded view and step-by-step assembly.
- **Flight page.** A scaled drawing of the vehicle, the planar and the 6-DOF flight on one time bar, the slosh verdict, import of an OpenRocket design and hand-over to the Launch Site. The planar flight on this page flies the vehicle on the screen.
- **Vehicle mass.** The engine and its tank come from the calculation; you enter the airframe mass and the payload. A vehicle lighter than its own engine is refused with the least mass needed. The body is never narrower than the widest drawn part of the engine. In a hybrid project saved before 3.1.0 the dry mass is read as the total.
- **Design space.** Candidate engines for a mission or for a thrust and burn time, sized with the engine solvers; rejected ones show their reason and the chosen one opens on its own page.
- **Parametric sweeps.** One or two variables for all three engine types; every point is the engine's own calculation, and the chosen point can be applied to the engine.
- **Background jobs.** Flow and finite-element analyses run in a separate process; at most two at a time. The counter is the solver's own, and Stop ends the process.

### Complete engine and drawings

- **One plan for every file.** STEP, STL, DXF, the drawing PDF and the 3D view come from one CAD plan and the same solids; the combined STL is a single closed body in the sample engines.
- **Parts.** Injector hole pattern, inner fuel gallery, cooling channels and jacket, manifolds, flanges with bolts, seals with grooves, insulation, throat insert, igniter and mounting flange, each with its own calculation. Liquid engines also carry feed lines, valves, bellows, gimbal and turbopumps; hybrids carry the oxidiser line and valve. The solid motor has no vehicle attachment, because it is not calculated. A part that cannot be built is left out and named with its reason.
- **DXF dimension texts.** Linked dimension texts were 100 times too large in 3.0.x; the geometry was right.
- **Refusals.** An engine whose solution did not converge, or with a safety factor below 1 on the cap or the injector plate, gives no manufacturing files.
- **Hand-off package.** Mesh, loads, materials and results as Abaqus/CalculiX, ANSYS and Nastran input files with a manifest. The CalculiX files were solved and compared; the ANSYS and Nastran files have not been tried in those programs.

### Flow and combustion

- **2D.** Second-order boundaries; wall pressure is read at the wall instead of the first cell. Largest difference from the measured wall pressure of the Back–Massier–Gier nozzle: 6.5 %.
- **3D.** Full circumference or a sector, three mesh levels, with or without friction. The field is drawn only when mass flow and thrust agree with the 2D solution within 1 %, wall pressure within 2 % on average and 1 % of the chamber pressure at most; these bands are HRMA's own criterion.
- **Not shown.** Wall heat flux of both solutions, because it could not be validated.
- **Jet and cluster.** The jet of one nozzle or of several side by side in 3D. The shock cell is the distance from one shock to the next. If the flow has not settled, no number is given; the Long run takes 3 to 4 times longer.
- **Chamber flow.** Mixing from the injector to the throat for liquid engines and single-port hybrids, with the mixing efficiency as two limits. The liquid spray is not solved.
- **Combustion view (preliminary study).** Reacting flow with detailed chemistry in the port of a hybrid engine and in one published test chamber, where the wall heat came out 1.4 to 1.9 times the measured value; the engine result does not use it.

### 3D stress and vibration

- **Parts.** Cooling channel wall, injector plate, oxidiser dome, bolted flange and gimbal lug, with bolt preload and contact where it matters, next to the closed-form value.
- **What it shows on the sample engines.** The cooled copper liner is stressed beyond yield at every firing because the hot liner and the cold jacket expand differently; the closed form does not contain this. The jacket carries the pressure by itself. The pin of a gimbal lug bends, so the bearing pressure is higher at the inner edge; the card gives the calculated ratio.
- **Natural frequencies.** Bending, axial and torsion as a band between two meshes, marked "not validated". Shell modes of the thin body are not published.
- **Firing life of a cooled liner.** Separate from the pressure verdict; the lower end of the band carries the factor found on NASA chambers.

### Stability and start-up

- **Combustion stability.** Chamber modes with their growth band and the size of baffles or resonators. No stable or unstable verdict is given.
- **Start, shutdown, throttling, restart.** Pressure and thrust over time from your valve times and ignition delay. There is no published data to check deep throttling and restart.

### Solid, hybrid and liquid engines

- **Solid.** Action time next to the web burn time; twelve 70-lb BATES firings of NASA-CR-158815 in the validation database (226 records in total). The aft closure is held by a retaining ring (DIN 472) or by bolts, whichever is lighter and meets every limit. The throat diameter and the expansion ratio can be inputs; the chamber pressure is then solved.
- **Potassium nitrate–sugar propellants.** Two-phase loss from a gas and droplet nozzle solution, shown as a band. It closes the Isp difference of the KDX-002 motor only from +11.2 % to +7.3 %, so it is not subtracted.
- **Hybrid.** Closure bolts, water hammer and igniter are calculated when their inputs are given (bolt count, line wall, valve time, ignition window). The port layout can be chosen and applied to the engine: single port, ring of round ports, wagon wheel, double D or star. New sections: strength of the fuel left between the ports, manufacturing plan and cost, and a discharge check of the N₂O tank without the equilibrium assumption.
- **Liquid.** The gas-side temperature of film, ablative and radiation cooling is solved; dump cooling is solved along the channel when the dumped share of the fuel is entered; the tap-off cycle closes its injector flow. New cycles: electric pump and expander bleed, with one to eight chambers. Turbopump, shafts and feed lines are sized on their own card, which lists every check that fails.

### Reports, language and formulas

- **Turkish PDF report.** No untranslated sentence in the reports of the three sample engines. Finite-element texts come from one table for the screen and the report. Drawings and the Excel file still contain English sentences.
- **Report charts** are drawn by the server from the engine's own result.
- **Formulas page.** 37 of the 146 formulas were written incorrectly on the page in 3.0.7 (the calculations were right) and are corrected; 24 formulas of the new analyses were added. Every formula that yields a number is compared with the program.

### Published numbers that changed

- **Safety distances.** Fragments and debris now count as well as the blast (US DoD explosives safety standard). The old distances were far too short: do not use them, calculate again. Solid motor, 12 kg of APCP: nearest inhabited building 30 → 168 m.
- **HTPB hybrids: regression rate.** The old pair did not match the source it cited: on 46 published HTPB/N₂O firings its mean error was −48 %, the error of the new pair is +6 %. The grain is shorter and wider. N₂O/HTPB, 3 kN, 30 bar, 8 s: grain length 1125 → 747 mm, outer diameter 81.1 → 88.2 mm.
- **HTPB with liquid oxygen, and ABS: regression rate.** LOX/HTPB used the N₂O pair and ABS the HTPB pair; each now has its own published fit. LOX/HTPB, 1 kN, 20 bar, 10 s: grain length 1421 → 823 mm, outer diameter 47.8 → 54.8 mm. N₂O/ABS, 1 kN, 20 bar, 10 s: grain length 593 → 443 mm, outer diameter 56.2 → 58.9 mm.
- **Hybrid safety target and chamber wall.** If you enter no safety factor the target is 2.5, as for solid and liquid engines; it came from the material record (4 for most metals). HRMA’s own margin of 1.5 and the target are no longer multiplied; the larger one counts. A wall chosen by HRMA is at least 2.0 mm, or thicker where the forward flange is welded. Example hybrid: wall 3.24 → 2.16 mm. N₂O/HTPB, 3 kN, 30 bar, 8 s: wall 4.30 → 2.00 mm.
- **Hybrid injector and forward closure.** The N₂O flow is limited where it chokes at the hole. The plate is sized from the real holes, running and at start; the closure and its bolts are sized at the feed pressure. Example hybrid: holes 8 → 9, plate 3 → 30 mm, dished closure 2.71 → 3.05 mm.
- **Hybrid and solid motors: nozzle housing.** The wall and the safety factor are now those of the housing that is drawn and weighed; before, a hybrid gave the wall the throat rule asks for and a solid motor an assumed one. The drawn housing’s safety factor is 4.41 in the example hybrid and 3.43 in the example solid motor. Example hybrid: wall 1.73 → 7.50 mm. Example solid motor: wall 3.00 → 7.50 mm.
- **Hybrid burn time and chamber volume.** The headline is the time the liquid oxidiser feeds; the gas tail is given next to it and the total does not change. The chamber volume counts every port; before, only one. Example hybrid: headline 10.41 → 9.97 s. N₂O/HTPB, 3 kN, 30 bar, 8 s, 4 ports: achieved L* 2.25 → 4.99 m.
- **Dry mass of hybrids and solid motors.** It is the sum of every drawn part, with flanges, bolts, nozzle housing, insulation and a hybrid’s oxidiser tank shell; before, only the main parts were counted. A solid motor’s OpenRocket file now carries it; it carried the propellant only, so the rocket flew too light. Example hybrid: dry mass 7.5 → 44.0 kg. Example solid motor: dry mass 3.42 → 6.63 kg.
- **Flight.** The body is at least as wide as the widest drawn part of the engine, and without a vehicle mass the 6-DOF flight uses the calculated engine mass instead of an assumed vehicle. Example hybrid: widest part 110 → 218 mm. Example hybrid project: apogee 8.42 → 3.99 km. N₂O/HTPB, 3 kN, 30 bar, 8 s, engine alone: apogee 16.32 → 4.54 km.
- **BATES motors: thrust and burn time.** The values you ask for are met within 1 %; before, within 10 %. KNDX, 1.5 kN, 2.5 s: average thrust 1387 → 1491 N, burn time 2.67 → 2.51 s.
- **Aluminised solid motors: Isp.** The altitude table uses the nozzle efficiency of the headline Isp. Below a throat of 25.4 mm the two-phase loss is solved; it was taken as zero. APCP, 5 kN, 3 s: table, sea level 245.6 → 237.2 s. APCP, 900 N, 2 s: Isp 244.9 → 234.7 s.
- **Solid motors: closure and acoustic modes.** The dished cap is the one that is drawn and weighed, at least 2.0 mm thick; the modes come from the drawn, insulated cavity instead of an equal cylinder. Example solid motor: cap 9.44 → 2.00 mm, longitudinal mode 660 → 482 Hz, transverse mode 7916 → 4658 Hz.
- **RP-1 cooling channels.** If you leave the channel empty, HRMA picks its width, depth and count for the wall temperature and strength limits; if none meets them, the closest one is shown with what is missing. LOX/RP-1, 10 kN, 50 bar: channel width 3.0 → 1.0 mm, channels 30 → 54, gas side 757 → 611 K. Example liquid engine: gas side 612 → 568 K.
- **Methane and hydrogen engines: wall and throat.** The hot wall is solved with the engine’s own gas properties (for methane it was assumed) and HRMA picks the channel for it. The verdict uses a cautious coolant correlation, so the real wall can be cooler; the range is shown. A methane engine can now miss its wall limit. The throat coefficient of methane, which had no source, now equals that of the other pairs. LOX/methane, 50 kN, 50 bar, gas generator: gas side 800 → 953 K, throat 93.9 → 92.0 mm. LOX/hydrogen, 60 kN, 50 bar, expander: gas side 1206 → 768 K.
- **Methane and hydrogen engines: fuel holes.** The fuel leaves the cooling jacket as a gas and the holes are sized for that gas; before, for the liquid in the tank. LOX/methane, 50 kN, 50 bar, gas generator: total hole area 183 → 649 mm². LOX/hydrogen, 60 kN, 50 bar, expander: total hole area 278 → 851 mm².
- **Cooled liner: pressure margin.** The liner is checked for the pressure over each channel with bending, and the outer shell HRMA sizes is thick enough for that check. Example liquid engine: liner safety factor 3.48 → 2.64, whole wall 5.3 → 5.8 mm.
- **Film, radiation, ablative and dump cooling (liquid).** The gas-side temperature is solved instead of assumed; the headline thrust and Isp stay the same. A chamber cooled by film alone at high pressure can be reported as melting, without manufacturing files. The pump, the line and the efficiency table count the film flow. Dump cooling values stay empty until you enter the share of fuel that is dumped; they rested on an assumed flow. LOX/RP-1, 10 kN, 50 bar, film 8 %: gas side 900 → 3283 K, Isp in the efficiency table 298.1 → 290.5 s. LOX/RP-1, 10 kN, 50 bar, radiation: gas side 1800 → 2747 K.
- **Ablative liquid engines: shell and mass.** The metal shell is drawn, weighed and sized outside the liner, at the temperature behind it when both liners are sized; the liner and the head end on that wider shell count in the engine mass. Before, chamber and nozzle were weighed at the gas diameter. LOX/RP-1, 5 kN, 15 bar, ablative: shell 4.0 → 2.0 mm, engine mass 9.6 → 29.6 kg. LOX/RP-1, 10 kN, 50 bar, ablative: engine mass 18.9 → 99.1 kg.
- **Liquid engine mass and pump speed.** Turbopump, lines, valves and gimbal are weighed from published engines, the wall and the head end as drawn. The total of a pump-fed engine is scaled to 14 published engines (from 32.5 kN up, fully at 62.7 kN) and given with its range. The oxidiser pump follows the suction head of flown pumps. Example liquid engine: engine mass 62.6 → 65.7 kg, oxidiser pump 14 238 → 28 416 rpm. LOX/RP-1, 200 kN, 100 bar, staged combustion: engine mass 525.0 → 272.7 kg.
- **Liquid feed lines and water hammer.** Of two parallel lines, each carries half of the flow. A valve closes its opening, not the speed of the liquid, so a slow valve gives a much larger pressure rise and HRMA suggests a longer closing time. Example liquid engine, 200 ms valve: oxidiser speed 11.69 → 5.84 m/s, pressure rise 1.7 → 40.2 bar, suggested time 8 → 184 ms.
- **Liquid propellant tanks.** The heads are ellipsoidal by default; liquid oxygen, hydrogen and methane tanks are pressurised with helium. Example liquid engine: oxidiser tank length 1183 → 1262 mm, tanks in total 35.3 → 34.0 kg.
- **Liquid injector plate and forward closure.** Both are now the parts that are drawn (the plate when its material is selected); the closure has its own temperature and pressure. Example liquid engine: closure 10.7 → 2.5 mm. Example liquid engine, stainless steel: thickness 20 → 40 mm.
- **Structural FEA and 2D nozzle flow.** The FEA mesh carries the drawn nozzle housing, the outer shell of a cooled wall and the shell outside an ablative liner. The 2D flow has second-order boundaries and reads the pressure at the wall. Example hybrid: smallest safety factor 3.31 → 2.16. Example liquid engine: pressure at the exit wall 0.778 → 0.824 bar.
- **Structural safety tab.** The tab’s own pressure margin and your safety factor are no longer multiplied; the larger one counts. 70 bar, Ø104 mm, 6061-T6, wall 6 mm: hoop safety factor 2.85 → 4.27.

### Known limitations

- The original paper of the new HTPB/N₂O regression pair was not read; the numbers come from a figure in Rezaei et al.
- No validated wall heat flux from the flow solutions; no reacting flow in the engine result; no ignition transient in the published thrust curve.
- 3D stress covers the listed parts, not the whole engine, and no vibration test has been compared.
- The hybrid regression rate of a new fuel batch can differ by 20–30 % from the catalogue; enter your own coefficient when you have one.

## 3.1.0 — Türkçe
*Yayın tarihi: 2026-12-26.*

HRMA 3.1.0 ekranları yeniler, motorun tamamını çizer; akış, gerilme, kararlılık, ateşleme, turbopompa ve tasarım arama hesaplarını ekler. Her yeni hesap neyle karşılaştırıldığını ve hangi ölçütü tutmadığını yazar (`docs/VALIDATION_STATUS.md`). Değişen yayımlanmış sayılar eski ve yeni değerleriyle sondadır.

### 3.0.7’nin düzeltilen kusurları

- **Mac’te NASA CEA.** Homebrew gcc paketi olmayan Mac’lerde CEA kitaplığı (RocketCEA) yüklenmiyordu: turbopompalı LOX/RP-1 motor hesaplanmıyor, katı motorun c* değeri yaklaşık %0,2 kayıyordu. Kitaplık artık paketle gelir. Desteklenen en eski macOS 12’dir.
- **Güvenlik.** Başkasından gelen proje dosyasındaki yakıt adı eski katı sayfasında kod olarak çalışabiliyordu; artık düz metindir.

### Ekranlar

- **Yeni sayfalar.** Açılış, hibrit, katı, sıvı, uçuş, analiz, tasarım uzayı, formüller, kılavuz, sürüm notları ve ayarlar tek tasarımda, Türkçe ve İngilizcedir. Önceki hibrit, katı ve sıvı sayfaları açılabilir.
- **3B görünümde motorun tamamı.** Görünüm STEP montajının katılarını gösterir: dolu kesit, adıyla seçilen parçalar, patlatılmış görünüm ve adım adım montaj.
- **Uçuş sayfası.** Aracın ölçekli çizimi, tek zaman çubuğunda düzlemsel ve 6 serbestlik dereceli uçuş, çalkantı hükmü, OpenRocket tasarımı alma ve Fırlatma Sahası'na aktarma. Bu sayfadaki düzlemsel uçuş, ekrandaki aracı uçurur.
- **Araç kütlesi.** Motor ve tankı hesaptan gelir; siz gövde kütlesini ve faydalı yükü girersiniz. Kendi motorundan hafif araç, gereken en az kütle yazılarak reddedilir. Gövde, motorun çizilen en geniş parçasından dar olamaz. 3.1.0 öncesinde kaydedilen hibrit projede kuru kütle toplam sayılır.
- **Tasarım uzayı.** Bir görev ya da itki ve süre için aday motorlar motor çözücüleriyle boyutlanır; elenenlerin nedeni yazılır, seçilen aday kendi sayfasında açılır.
- **Parametrik tarama.** Üç motor tipinde bir ya da iki değişken; her nokta motorun kendi hesabıdır, seçilen nokta motora uygulanabilir.
- **Arka plan işleri.** Akış ve sonlu eleman hesapları ayrı süreçte koşar, aynı anda en çok iki tane. Sayaç çözücünündür, Durdur süreci bitirir.

### Motorun tamamı ve teknik resim

- **Her dosya için tek plan.** STEP, STL, DXF, teknik resim PDF'i ve 3B görünüm tek CAD planından ve aynı katılardan çıkar; birleşik STL örnek motorlarda tek kapalı gövdedir.
- **Parçalar.** Enjektör delik deseni, iç yakıt galerisi, soğutma kanalları ve ceket, manifoldlar, cıvatalı flanşlar, oluklarıyla contalar, yalıtım, boğaz eki, ateşleyici ve bağlantı flanşı; her birinin kendi hesabı vardır. Sıvı motorda besleme hatları, vanalar, körükler, gimbal ve turbopompalar, hibritte oksitleyici hattı ve vanası da çizilir. Katı motorda araca bağlantı yoktur, çünkü hesabı yoktur. Kurulamayan parça çizilmez, adı ve nedeni yazılır.
- **DXF ölçü yazıları.** Bağlı ölçü yazıları 3.0.x'te 100 kat büyüktü; geometri doğruydu.
- **Retler.** Çözümü yakınsamayan ya da kapağında veya enjektör plakasında emniyet katsayısı 1'in altında kalan motor imalat dosyası vermez.
- **Aktarım paketi.** Ağ, yük, malzeme ve sonuçlar Abaqus/CalculiX, ANSYS ve Nastran girdi dosyaları olarak bir bildirimle yazılır. CalculiX dosyaları çözülüp karşılaştırıldı; ANSYS ve Nastran dosyaları o programlarda denenmedi.

### Akış ve yanma

- **2B.** İkinci mertebe sınırlar; duvar basıncı ilk hücreden değil duvardan okunur. Back–Massier–Gier nozulunun ölçülen duvar basıncıyla en büyük fark %6,5.
- **3B.** Tam çevre ya da dilim, üç ağ düzeyi, sürtünmeli ya da sürtünmesiz. Alan ancak debi ve itki 2B çözümle %1, duvar basıncı ortalama %2 ve en çok oda basıncının %1'i içinde uyuşursa çizilir; bu bantlar HRMA'nın kendi ölçütüdür.
- **Gösterilmeyen.** İki çözümün duvar ısı akısı; doğrulanamadı.
- **Jet ve demet.** Tek nozulun ya da yan yana nozulların 3B jeti. Şok hücresi bir şoktan ötekine olan uzaklıktır. Akış oturmadıysa sayı verilmez; Uzun koşu 3 ile 4 kat sürer.
- **Oda içi akış.** Sıvı motorda ve tek portlu hibritte enjektörden boğaza karışım; karışma verimi iki sınır olarak verilir. Sıvı püskürtme çözülmez.
- **Yanma görünümü (ön çalışma).** Hibrit motorun portunda ve yayımlanmış bir deney odasında ayrıntılı kimyalı akış; o odada duvar ısısı ölçülenin 1,4 ile 1,9 katı arasında çıktı. Motor sonucu bunu kullanmaz.

### 3B gerilme ve titreşim

- **Parçalar.** Soğutma kanalı cidarı, enjektör plakası, oksitleyici kubbesi, cıvatalı flanş ve gimbal kulağı; gereken yerde cıvata ön yükü ve temasla, kapalı form değerinin yanında.
- **Örnek motorlarda ne gösteriyor.** Soğutmalı bakır astar her ateşlemede akma sınırını aşar, çünkü sıcak astar ile soğuk ceket farklı genleşir; kapalı formda bu yoktur. Basıncı ceket tek başına taşır. Gimbal kulağının pimi eğilir ve yatak basıncı iç kenarda artar; oranı kart hesaptan yazar.
- **Doğal frekanslar.** Eğilme, eksenel ve burulma kipleri iki ağ arasındaki bantla ve "doğrulanmamış" etiketiyle. İnce gövdenin kabuk kipleri yayımlanmaz.
- **Soğutmalı astarın ateşleme ömrü.** Basınç hükmünden ayrıdır; bandın alt ucu NASA odalarında bulunan payı taşır.

### Kararlılık ve ateşleme

- **Yanma kararlılığı.** Oda kipleri büyüme bandıyla, bölme ve rezonatör ölçüsüyle verilir. Kararlı ya da kararsız hükmü verilmez.
- **Ateşleme, kapatma, kısma, yeniden ateşleme.** Girdiğiniz vana süreleri ve yanma gecikmesiyle zamana göre basınç ve itki. Derin kısma ve yeniden ateşlemeyi sınayacak yayımlanmış veri yoktur.

### Katı, hibrit ve sıvı motorlar

- **Katı.** Web yanma süresinin yanında etki süresi; NASA-CR-158815'in on iki 70 lb BATES ateşlemesi doğrulama veritabanında (toplam 226 kayıt). Arka kapağı segman (DIN 472) ya da cıvata tutar; bütün sınırları tutan hafifi seçilir. Boğaz çapı ve genişleme oranı girdi olabilir; o zaman oda basıncı çözülür.
- **Potasyum nitrat–şeker yakıtlar.** Gaz ve damla nozul çözümünden iki fazlı kayıp, bant olarak. KDX-002 motorunun Isp farkını yalnız +%11,2'den +%7,3'e indirdiği için Isp'den düşülmez.
- **Hibrit.** Kapak cıvatası, su koçu ve ateşleyici, girdileri verilince hesaplanır (cıvata sayısı, hat eti, vana süresi, ateşleme penceresi). Port düzeni seçilip motora uygulanabilir: tek port, daire halkası, vagon tekeri, çift D ya da yıldız. Yeni bölümler: portlar arasında kalan yakıtın dayanımı, imalat planı ve maliyeti, N₂O tankının denge varsayılmadan boşalma denetimi.
- **Sıvı.** Film, ablatif ve ışınımla soğutmada gaz yüzü sıcaklığı çözülür; atılan yakıt payı girilince dışarı atmalı soğutma kanal boyunca çözülür; tap-off çevriminde enjektör debisi kapanır. Yeni çevrimler: elektrikli pompa ve açık genleştirici; oda sayısı birden sekize kadar. Turbopompa, miller ve besleme hatları kendi kartında boyutlanır; kart tutmayan her denetimi listeler.

### Rapor, dil ve formüller

- **Türkçe PDF rapor.** Üç örnek motorun raporunda çevrilmemiş cümle yok. Sonlu eleman metinleri ekranda ve raporda aynı tablodan gelir. Teknik resimde ve Excel dosyasında İngilizce cümleler vardır.
- **Rapor grafiklerini** sunucu, motorun kendi sonucundan çizer.
- **Formüller sayfası.** 3.0.7'de 146 formülün 37'si sayfada yanlış yazılmıştı (hesaplar doğruydu), düzeltildi; yeni hesapların 24 formülü eklendi. Sayı üreten her formül programla karşılaştırılır.

### Değişen yayımlanmış sayılar

- **Güvenlik mesafeleri.** Patlamanın yanında parça ve moloz da sayılır (ABD Savunma Bakanlığı patlayıcı güvenliği standardı). Eski mesafeler çok kısaydı: onları kullanmayın, yeniden hesaplayın. 12 kg APCP’li katı motor: en yakın yerleşik bina 30 → 168 m.
- **HTPB hibritler: gerileme hızı.** Eski çift atıf verdiği kaynağın çifti değildi: yayımlanmış 46 HTPB/N₂O ateşlemesinde ortalama hatası −%48, yeni çiftinki +%6. Yakıt bloğu kısalır ve genişler. N₂O/HTPB, 3 kN, 30 bar, 8 s: tane boyu 1125 → 747 mm, dış çap 81,1 → 88,2 mm.
- **Sıvı oksijenli HTPB ve ABS: gerileme hızı.** LOX/HTPB, N₂O çiftini, ABS ise HTPB’nin çiftini kullanıyordu; artık ikisinin de yayımlanmış kendi bağıntısı var. LOX/HTPB, 1 kN, 20 bar, 10 s: tane boyu 1421 → 823 mm, dış çap 47,8 → 54,8 mm. N₂O/ABS, 1 kN, 20 bar, 10 s: tane boyu 593 → 443 mm, dış çap 56,2 → 58,9 mm.
- **Hibritte emniyet hedefi ve oda cidarı.** Emniyet katsayısı girmezseniz hedef 2,5’tir, katı ve sıvı motorla aynı; önceden malzeme kaydından gelirdi (çoğu metalde 4). HRMA’nın 1,5 payı ile hedef artık çarpılmaz, büyük olan geçer. HRMA’nın seçtiği cidar en az 2,0 mm’dir; ön flanşın kaynağı isterse kalınlaşır. Örnek hibrit: cidar 3,24 → 2,16 mm. N₂O/HTPB, 3 kN, 30 bar, 8 s: cidar 4,30 → 2,00 mm.
- **Hibrit enjektörü ve ön kapak.** N₂O akışı delikte boğulduğu yerde sınırlanır. Plaka gerçek delik deseninden, çalışma ve başlatma yüküyle; ön kapak ve cıvataları besleme basıncıyla boyutlanır. Örnek hibrit: delik 8 → 9, plaka 3 → 30 mm, bombeli kapak 2,71 → 3,05 mm.
- **Hibrit ve katı motor: nozul gövdesi.** Et ve emniyet katsayısı artık çizilen ve tartılan gövdeninkidir; önceden hibritte boğaz kuralının istediği, katıda varsayılan et yazılırdı. Çizilen gövdenin emniyeti: örnek hibrit 4,41, örnek katı motor 3,43. Örnek hibrit: et 1,73 → 7,50 mm. Örnek katı motor: et 3,00 → 7,50 mm.
- **Hibrit yanma süresi ve oda hacmi.** Manşet, sıvı oksitleyicinin beslediği süredir; gaz kuyruğu yanında yazılır, toplam değişmez. Oda hacmi bütün portları sayar; önceden birini sayıyordu. Örnek hibrit: manşet 10,41 → 9,97 s. N₂O/HTPB, 3 kN, 30 bar, 8 s, 4 port: ulaşılan L* 2,25 → 4,99 m.
- **Hibrit ve katı motorun kuru kütlesi.** Çizilen bütün parçaların toplamıdır: flanşlar, cıvatalar, nozul gövdesi, yalıtım ve hibritte oksitleyici tankının kabuğu da girer. Önceden yalnız ana parçalar sayılıyordu. Katı motorun OpenRocket dosyası artık bu kütleyi de taşır; yalnız yakıtı taşıyordu, roket fazla hafif uçuyordu. Örnek hibrit: kuru kütle 7,5 → 44,0 kg. Örnek katı motor: kuru kütle 3,42 → 6,63 kg.
- **Uçuş.** Gövde, motorun çizilen en geniş parçasından dar olamaz; araç kütlesi verilmezse 6-DOF uçuş varsayılan araç yerine motorun hesaplanan kütlesini kullanır. Örnek hibrit: en geniş yer 110 → 218 mm. Örnek hibrit projesi: tepe 8,42 → 3,99 km. N₂O/HTPB, 3 kN, 30 bar, 8 s, yalnız motor: tepe 16,32 → 4,54 km.
- **BATES motorları: itki ve süre.** İstediğiniz değerler %1 içinde tutulur; önceki bant %10 idi. KNDX, 1,5 kN, 2,5 s: ortalama itki 1387 → 1491 N, yanma süresi 2,67 → 2,51 s.
- **Alüminyumlu katı motorlar: Isp.** İrtifa tablosu manşet Isp’nin nozul verimini kullanır. 25,4 mm’den küçük boğazda iki fazlı kayıp çözülür; önceden sıfır sayılıyordu. APCP, 5 kN, 3 s: tablo, deniz seviyesi 245,6 → 237,2 s. APCP, 900 N, 2 s: Isp 244,9 → 234,7 s.
- **Katı motorlar: ön kapak ve akustik kipler.** Bombeli kapak çizilen ve tartılan kapaktır, en az 2,0 mm’dir; kipler eş silindirden değil, çizilen yalıtımlı boşluktan bulunur. Örnek katı motor: kapak 9,44 → 2,00 mm, boyuna kip 660 → 482 Hz, enine kip 7916 → 4658 Hz.
- **RP-1 soğutma kanalları.** Kanalı boş bırakırsanız HRMA genişliği, derinliği ve sayıyı cidar sıcaklığı ve dayanım sınırlarına göre seçer; tutan yoksa en yakın kanalı ve eksiğini yazar. LOX/RP-1, 10 kN, 50 bar: kanal genişliği 3,0 → 1,0 mm, kanal sayısı 30 → 54, gaz yüzü 757 → 611 K. Örnek sıvı motor: gaz yüzü 612 → 568 K.
- **Metan ve hidrojen: cidar ve boğaz.** Sıcak cidar motorun kendi gaz özellikleriyle çözülür (metanda varsayılıyordu) ve kanalı HRMA buna göre seçer. Hüküm temkinli bir soğutucu bağıntısıyla verilir: gerçek cidar daha soğuk olabilir, aralık yazılır. Metanlı motor artık cidar sınırını tutmayabilir. Metanın boğaz akış katsayısının kaynağı yoktu; artık öteki çiftlerin değerini kullanır. LOX/metan, 50 kN, 50 bar, gaz jeneratörü: gaz yüzü 800 → 953 K, boğaz 93,9 → 92,0 mm. LOX/hidrojen, 60 kN, 50 bar, genleşmeli: gaz yüzü 1206 → 768 K.
- **Metan ve hidrojen: yakıt delikleri.** Yakıt soğutma ceketinden gaz olarak çıkar ve delikler bu gaza göre boyutlanır; önceden tanktaki sıvıya göreydi. LOX/metan, 50 kN, 50 bar, gaz jeneratörü: toplam delik alanı 183 → 649 mm². LOX/hidrojen, 60 kN, 50 bar, genleşmeli: toplam delik alanı 278 → 851 mm².
- **Soğutmalı astar: basınç payı.** Astar her kanalın üstündeki basınca eğilmesiyle birlikte sınanır; HRMA’nın boyutlandırdığı dış kabuk bu sınava yetecek kalınlıktadır. Örnek sıvı motor: astar emniyeti 3,48 → 2,64, toplam cidar 5,3 → 5,8 mm.
- **Film, ışınım, ablatif ve dışarı atmalı soğutma (sıvı).** Gaz yüzü sıcaklığı varsayılmaz, çözülür; manşetteki itki ve Isp aynı kalır. Yüksek basınçta yalnız filmle soğutulan oda “eriyor” hükmü alabilir ve imalat dosyası vermez. Pompa, hat ve verim tablosu film debisini de sayar. Dışarı atmalı soğutmanın değerleri, atılan yakıt payını girene kadar boş kalır; önceden varsayılan bir debiye dayanıyordu. LOX/RP-1, 10 kN, 50 bar, film %8: gaz yüzü 900 → 3283 K, verim tablosunda Isp 298,1 → 290,5 s. LOX/RP-1, 10 kN, 50 bar, ışınım: gaz yüzü 1800 → 2747 K.
- **Ablatif astarlı sıvı motor: kabuk ve kütle.** Metal kabuk astarın dışında çizilir, tartılır ve boyutlanır (iki astar da boyutlandıysa arkasındaki sıcaklıkla); astar ve bu geniş kabuğa oturan baş taraf motor kütlesine girer. Önceden oda ve nozul gaz çapında tartılıyordu. LOX/RP-1, 5 kN, 15 bar, ablatif: kabuk 4,0 → 2,0 mm, motor kütlesi 9,6 → 29,6 kg. LOX/RP-1, 10 kN, 50 bar, ablatif: motor kütlesi 18,9 → 99,1 kg.
- **Sıvı motorun kütlesi ve pompa devri.** Turbopompa, hatlar, vanalar ve gimbal yayımlanmış motorlardan, cidar ve baş taraf çizildiği gibi tartılır. Turbopompalı motorun toplamı yayımlanmış 14 motorla ayarlanır (32,5 kN’da başlar, 62,7 kN’da tamdır) ve aralığıyla verilir. Oksitleyici pompasının devri uçmuş pompaların emme yüküyle seçilir. Örnek sıvı motor: motor kütlesi 62,6 → 65,7 kg, oksitleyici pompası 14 238 → 28 416 rpm. LOX/RP-1, 200 kN, 100 bar, kademeli yanma: motor kütlesi 525,0 → 272,7 kg.
- **Sıvı besleme hatları ve su koçu.** Paralel iki hattın her biri debinin yarısını taşır. Vana sıvının hızını değil açıklığını kapatır; yavaş vananın basınç artışı çok daha büyüktür ve HRMA daha uzun kapanma süresi önerir. Örnek sıvı motor, 200 ms’lik vana: oksitleyici hızı 11,69 → 5,84 m/s, basınç artışı 1,7 → 40,2 bar, önerilen süre 8 → 184 ms.
- **Sıvı itici tankları.** Başlıklar varsayılan olarak elipsoidaldir; sıvı oksijen, hidrojen ve metan tankları helyumla basılır. Örnek sıvı motor: oksitleyici tank boyu 1183 → 1262 mm, tankların toplamı 35,3 → 34,0 kg.
- **Sıvı enjektör plakası ve ön kapak.** İkisi de artık çizilen parçadır (plaka, malzemesi seçilmişse); kapak kendi sıcaklığı ve basıncıyla boyutlanır. Örnek sıvı motor: kapak 10,7 → 2,5 mm. Örnek sıvı motor, paslanmaz çelik: et 20 → 40 mm.
- **Yapısal FEA ve 2B nozul akışı.** FEA ağı çizilen nozul gövdesini, soğutmalı cidarın dış kabuğunu ve ablatif astarın dışındaki kabuğu taşır. 2B akışta sınırlar ikinci mertebedendir ve basınç duvardan okunur. Örnek hibrit: en küçük emniyet 3,31 → 2,16. Örnek sıvı motor: çıkışta duvar basıncı 0,778 → 0,824 bar.
- **Yapısal güvenlik sekmesi.** Sekmenin kendi basınç payı ile sizin emniyet katsayınız artık çarpılmaz, büyük olan geçer. 70 bar, Ø104 mm, 6061-T6, cidar 6 mm: çember emniyeti 2,85 → 4,27.

### Bilinen sınırlamalar

- Yeni HTPB/N₂O gerileme çiftinin asıl makalesi okunmadı; sayılar Rezaei ve ark. makalesindeki bir şekilden alındı.
- Akış çözümlerinden doğrulanmış duvar ısı akısı yok; motor sonucunda tepkimeli akış yok; yayımlanan itki eğrisinde ateşleme geçişi yok.
- 3B gerilme sayılan parçaları kapsar, motorun tamamını değil; titreşim deneyiyle karşılaştırma yapılmadı.
- Yeni bir yakıt partisinin hibrit gerileme hızı katalogdan %20–30 sapabilir; elinizde ölçüm varsa kendi katsayınızı girin.

## 3.0.7 — English
*Released 2026-11-20.*

HRMA 3.0.7 contains the requests of the Roketsan engineers (tank slosh in the liquid and hybrid tanks, its coupling to the 6-DOF stability of the vehicle, a hand-off table for the vehicle team, tank geometry input), the repair of numbers that disagreed between tabs, an independent validation of the solid motor against published static firings, the design ambient of the liquid engine, a visible window during updates, and offline map packs, descent and mission tracking on the Launch Site. The motor numbers of the solid page (thrust, impulse, Isp, burn time) are the same as in 3.0.6; the 6-DOF panel of every motor page now flies the vehicle derived from the motor. The sea-level liquid and hybrid motor results are unchanged except for the items listed below.

### Tank slosh (Roketsan request)

- **Slosh model per tank.** New Slosh tab in the Analysis Dock (FEED SYSTEM): an equivalent mechanical model of the first slosh mode for each liquid or hybrid tank over the fill range (29 fill rows), a fill–effective axial acceleration frequency map, the fill history from the motor's own propellant consumption, NASA SP-8009 slosh loads at two amplitude levels, and a ring baffle recommendation. The model, its assumptions and its limits (linear amplitude, constant liquid density, no control loop) are stated on the tab.
- **Hand-off to the vehicle team.** A JSON transfer table and two CSV files (fill history and time series) with the model parameters at each fill.
- **Tank geometry input.** The inner geometry of a tank can be loaded as a point cloud (CSV, XYZ, PLY), STL, STEP or an (r, z) profile, with unit and nose direction. An axisymmetric tank is solved with the finite-element method and the difference from the motor's cylindrical tank is shown with its reason; a tank that is not axisymmetric is refused by name, with no approximate result. Files are checked for size and format before they are read.
- **Hybrid tank.** The N2O liquid density follows the tank blowdown solution over the burn.
- **Solid motor.** The tab states that a solid motor carries no liquid propellant and slosh does not apply.
- **Exact first-mode root.** The first-mode root is used with its exact value (1.841184) instead of 1.8412; slosh frequencies and masses change in the fifth significant digit (at most 3.4 × 10⁻⁵ relative; example liquid LOX tank 1.39006 Hz). The unsourced "about one radius" baffle spacing was removed; the linear amplitude limit is 0.2 tank radius (Dodge 2000) instead of 0.25.
- **Tank geometry files from CAD.** A clean STEP or STL capsule tank (cylinder with hemispherical heads) is accepted: long thin triangles of the CAD tessellation are split for sampling only, triangles with a repeated vertex or zero area are removed and their count is shown, and an open or folded mesh is still refused by name. The STEP tessellation angle is 0.05 rad (was 0.1).
- **Loaded tank.** The closed-form method finds the cylindrical section of a loaded profile within a stated relative radius tolerance (2 × 10⁻⁴, HRMA choice), so a point-cloud capsule is solved on its cylinder; a profile without a cylindrical section says so. A tank whose radius or length differs from the motor's tank by more than a factor of ten gets a named unit warning (the unit is not guessed); a liquid that does not fit publishes no fill (the volume ratio is on its own line); the mesh-convergence declaration lists the rows and the criterion; the axisymmetry refusal defines its deviation.
- **Surface tension and low acceleration.** LOX and N2O tanks carry the NIST surface tension that the injector model already uses, so the Bond-number limit is checked at low acceleration; RP-1 has no sourced value and stays "not calculable".
- **Loads and baffles.** SP-8009 loads are not published where the wave amplitude exceeds the liquid depth (with a code); the baffle damping states its design amplitude (η/R 0.05); the single-tank form publishes no baffle damping when the baffle is outside the liquid; the frequency map states how many cells are not valid and why; the transfer table names its 1 g frequency columns as such (schema v307-k5-2).
- **Slosh tab.** After a refused input the previous result is cleared and the message gives the reason (equal lower and upper acceleration: "the lower and upper values cannot be equal"); the hand-off files are in the interface language, with a unit and definition dictionary in both CSV files (column names and codes are the same in both languages); the single-tank form names the field and the right reason in its refusals, and "fill ratio h/R" is renamed "liquid height / radius h/R"; under the baffle recommendation the tab shows the ζ_min the 6-DOF scan requires and the recommendation for that target; collapsible headers show a row count instead of a character count; viscosity and baffle damping have one format each.

### Slosh and 6-DOF stability (Roketsan request)

- **Coupled flight.** The liquid and hybrid 6-DOF flight is solved coupled with tank slosh on the motor pages and on the Launch Site. The tank order (oxidiser forward by default) and the station come from the derived vehicle; the example engines are coupled without any input.
- **Verdict over the whole burn.** The slosh verdict (STABLE, SLOSH-INDUCED INSTABILITY, RIGID BODY UNSTABLE, NO VERDICT) comes from a scan over the burn: the window in which the slosh mode is not damped, the damping needed and the growth exponent, and four characteristic instants. A flight that does not reach apogee no longer hides the verdict.
- **Linear limit and instability window.** When the slosh amplitude passes 0.2 tank radius, or when the scan finds a slosh-induced instability window during the burn (the amplitude grows by the growth factor of the window, so whether it stays within the limit depends on the size of the initial disturbance; a windless vertical launch has none), the coupled whole-flight numbers (apogee, maximum angle of attack, drift) are not published; the rigid flight is shown as a "slosh-free reference run", which is not a performance estimate of the sloshing vehicle. The coupled curves stop at the validity limit (the limit crossing or the start of the window); on the Launch Site, events and live readings after it are marked and the reason is named.
- **Baffles.** A ring baffle array is proposed and checked by a new scan; its title says whether it closes the instability window.
- **Partial coupling.** If a tank cannot be coupled, no STABLE verdict is given and the verdict names the unbound tank.
- **Stability section.** Rail exit time and speed, the angle of attack at rail exit and the thrust-to-weight at ignition are shown; a verdict from the angle of attack names its cause (for example a low rail exit speed in wind). A static margin below zero is shown as unstable and 0–1 calibre as marginal; after a run the sketch shows the solver's centre of pressure, and the solid apogee is also given in metres.
- **Scope.** The TVC and autopilot control loop, GNC and the vehicle structural analysis are outside the scope of HRMA.

### Vehicle derived from the motor

- **Airframe carries the tanks.** When the 6-DOF or Launch Site vehicle is derived from the motor, its diameter and length hold the motor's tanks and the motor; the conflicts "tank wider than the body" and "tank inside the nose" are gone.
- **Centre of gravity from components.** On a derived airframe the centre of gravity is built from the motor dry mass, the tank structure and the propellant at the tank stations and moves during the burn (3.0.6: a fixed 0.55 / 0.50 fraction of the length). A centre of gravity you enter has priority. The slosh lever arm uses the same centre of gravity.
- **Fins.** The fins of a derived vehicle are sized by the static-margin rule on a windless reference flight, so the span does not depend on the day's wind; the wind changes only the flight that is published (target: lowest margin over the flight at least 1.5 calibres, the middle of the 1–2 calibre range of Niskanen 2013 §2.4; if no span up to four body diameters reaches it, the smallest span above 1 calibre, by name). If no span keeps the vehicle stable, the flight is refused by name with the suggestion to move mass forward.
- **Dry mass, one definition.** The Dry Mass field of the 6-DOF panel and of the Launch Site has one definition and the payload is counted once (the hybrid note counted the payload inside the field and the page added it again); a vehicle whose nose, body tube and fins carry no mass says so; an engine that reaches into the nose is refused by name; a vehicle with a static margin at or below zero publishes no apogee; an empty angle-of-attack window publishes no maximum angle of attack instead of 0.0°.
- **Loaded tank geometry.** When a tank geometry is loaded on the Slosh tab, the derived airframe is built around it (inner diameter and length from the loaded profile, wall and head from the motor) and the tank is coupled in 6-DOF; a loaded tank that does not fit a body you entered is refused by name (example liquid engine with a wider LOX tank: body Ø0.606 × 2.99 m, both tanks coupled; before: no verdict).
- **Payload and component table.** A payload mass of 0 means no payload and needs no station; the component table is filled from the motor's own mass layout, with names in the interface language, instead of fixed placeholder values; the refusal for a tank heavier than the vehicle names the tank and gives the numbers in the screen's format.
- **Examples (motor page 6-DOF panel, nothing entered).** Hybrid: see "Published numbers that changed". Liquid: the example vehicle carries a 120 kg payload 0.75 m from the nose and flies stable. Solid: derived airframe and centre of gravity from the components. Numbers in "Published numbers that changed".

### One quantity, one number across tabs

- **No hidden motor in the Analysis Dock.** If the motor is not calculated or the last calculation failed, the performance, structural, thermal, pressure vessel, safety, connection and regenerative cooling analyses do not run: the hidden definition values (chamber pressure 40–50 bar, chamber diameter 0.1 m and the like) were removed, the fields are empty and required, and the missing ones are named.
- **PRESSURE VESSEL** evaluates the motor's own wall and material (the burst pressure equals the one on SAFETY); the heading says whose wall it is ("evaluated wall — the motor's wall" or "suggested wall").
- **STRUCTURAL:** the load basis is at the head of the table and on every wall row; the required wall of the motor and of the tab are shown side by side with the reason they differ (design pressure 1.5 × MEOP on the tab; thick-wall Lamé model where it applies); the safety factor colours compare with the design target you entered; the wall the motor sized is labelled "sized by HRMA".
- **THERMAL:** the cooling type comes from the motor; the ablative liner uses the motor's station input (the same recession rate as the motor) and shows the recession and conduction allowances by name; film, radiation and dump cooling are marked "not modelled in this tab" with the motor's cooling block; no cooling budget is published for a protected wall; for a liquid engine the motor's heat load is on its own line with the reason for the difference.
- **Thermal Protection panel (THERMAL):** the hidden values (net heat flux 2 MW/m², gas-side coefficient 3000 W/m²K, recovery temperature 3200 K, 10 s, 5 mm, initial wall temperature 300 K) were removed; the fields are seeded from the motor (initial wall temperature: the motor's value, hybrid 293.15 K) or asked for by name; the heat sink mode does not run on a two-layer wall given as one number.
- **SAFETY:** a request without a chamber temperature is refused by name instead of being assessed at 3000 K; the required fields of the panel are the ones the server checks (propellant mass instead of thrust).
- **REGENERATIVE COOLING:** a missing chamber pressure, chamber temperature or throat diameter is refused with every missing field named, and a chamber temperature that is not a finite value above 0 K is refused by name (3.0.6: a raw message naming only the first missing field).
- **Figures:** an API request for the Mach or heat-flux figure without the chamber temperature is refused by name instead of being drawn at a hidden 3000 K (the page always sends the motor's value); the comparison and 3-D performance figures name the design ambient. The Mach and heat-flux figures use the motor's own molecular weight (3.0.6: an assumed 24 g/mol, stated on the figure); the PERFORMANCE panel has a molecular-weight field seeded from the motor.
- **UNCERTAINTY:** cards and histograms show the unit of every output (regression rate in mm/s, like the rest of the page).
- **Charts:** the 3-D surface note wraps and is 12 px; the η_c* difference is a separate indicator (no overlap with the number); resizing the window no longer overlaps the thrust chart and its caption; comparison chart titles and the 3-D caption are in Turkish on the Turkish screen.
- **PERFORMANCE, COMPARE, UNCERTAINTY:** the ambient of each Isp is named (sea level, altitude, pressure, vacuum); designs at different ambients are not ranked and their thrust, Isp and impulse differences are not computed; the heat-flux reference planes (2 and 4 MW/m²) appear only when entered.
- **Hybrid technical PDF:** the structural safety factor is the one on screen (STRUCTURAL MIN SF card with its governing station); a nozzle set by the manufacturing minimum is no longer counted as a verified station.
- **Solid Performance Summary:** with a test altitude away from sea level the thrust, impulse and thrust coefficient cards say "at test ambient" and a "Total Impulse at sea level" card is added; a separated sea-level Isp is labelled; **Burn Time** → **Burn Time (web burnout)** (same number, also in the PDF).
- **Hybrid Altitude Profile:** the tab now enters the calculation (thrust and Isp of the same nozzle along the altitude, with a vacuum row; a separated row shows "—" with the reason); empty start, end or point count fields are refused by name (3.0.6 filled 0 m, 10 000 m, 10 points). **Mass Flux** and **Contraction Ratio** are shown for every burn type (numbers unchanged).
- **Altitude is geometric everywhere.** An altitude you enter (design, test, profile, launch and site elevation) is a geometric altitude and is converted to geopotential once for the US Standard Atmosphere 1976 table; the same altitude gives the same ambient pressure on every panel. Sea level is unchanged.
- **OpenRocket .eng and status line** carry the design or test ambient of the motor when it is not sea level.
- **PERFORMANCE Mach contour and 3-D surface.** The Mach contour uses the motor's design ambient (a vacuum design shows an under-expanded nozzle, exit Mach 4.66, instead of "separated at 1 atm"). The 3-D Isp surface is solved for the motor's own propellant pair (hybrid: the design point is drawn at the surface basis instead of "belongs to another propellant system"); liquid engines get the surface too, solved with RocketCEA at the same basis (optimum expansion to 1.01325 bar, shifting equilibrium), and the difference to the engine's own Isp is stated with its reason. The card descriptions no longer mention combustion instability bands or thermal runaway detection, which the figures do not model.
- **CORRELATION panel:** quantity names and a readable skip summary instead of raw JSON (the raw text stays under "Full report text").

### Liquid engine

- **Design ambient.** New Design Ambient input: sea level (default), altitude (geometric), ambient pressure, vacuum. The target thrust is the thrust at that ambient (field renamed **Target Engine Thrust (at the design ambient)**); away from sea level the expansion ratio is required. The result carries the design-ambient Isp and thrust, the vacuum values, the sea-level values of the same nozzle when the flow stays attached, and a ground test note when it separates at sea level (separation criterion unchanged: Summerfield, exit pressure below 0.4 × ambient). A fixed nozzle that separates at sea level in a sea-level design is still refused by name; the refusal now also offers the design ambient.
- **Flight from a vacuum design.** The flight vehicle uses the sea-level thrust of the same nozzle; if the nozzle separates at sea level, no vehicle is built and the reason is shown on the motor page and on the Launch Site.
- **Altitude table and chart.** A row whose flow separates shows no thrust or Isp (a gap with a note in the chart instead of a 0 s / 0 kN point).
- **Validation record:** the Vinci record uses the expansion ratio of its fixed composite extension (240 → 174, exit diameter 1.84 → 1.82 m; IAC-17-C4.1).
- **Injector face plate at start and shutdown.** The plate is checked with the same plate model for two load cases: running (manifold minus chamber pressure) and start/shutdown (manifold pressure against vacuum, a quasi-static upper bound without pressure surge). It is sized for the governing case and the safety factor shown is the lower of the two. In every engine measured the start/shutdown case governs; 3.0.6 plates had a safety factor of 0.38–1.08 at start. Water hammer, dynamic amplification, thermal stress and fatigue are not covered and the panel says so (NASA SP-125 p. 129; NASA SP-8089 pp. 62–63). The check runs when an injector material is selected; CAD and the engine dry mass use the same plate.
- **Largest attached expansion ratio.** Solved self-consistently with γ(ε): the refusal, the ground test note and the accepted design use the same number (example LOX/RP-1 at 50 bar: 13.49; before, 13.36–13.51 depending on the entered ratio).
- **Design ambient everywhere.** The geometry JSON carries the design-ambient Isp with its basis; Recent projects names the ambient (vacuum, sea level); "Space optimized Isp" is renamed "Comparison space-nozzle Isp (vacuum)" (same numbers); the technical PDF names the design ambient and carries the ground test note; the fixed line "Space application: multi-altitude optimized design", which no calculation produced, was removed; the basis lines of the Turkish PDF are in Turkish.

### Hybrid motor

- **Separated nozzle at sea level.** A nozzle designed for altitude that separates at sea level no longer publishes a negative sea-level Isp or thrust (example 20 km design: sea-level Isp −16.50 s → not published, with the reason); separated rows of the altitude tables are not published.
- **Design ambient block.** The response and the dock carry the design ambient of the hybrid; "base thrust at sea level" is the sea-level value of the same nozzle, and the design-ambient thrust has its own name.
- **Two gas-side coefficients.** The Thermal Protection panel names the effective coefficient used with the published throat flux and shows the Bartz convective coefficient beside it.
- **Gaseous N2O feed:** the injector hole plan, pressure drop, exit velocity, Reynolds and Weber numbers and the injector validation axis, which were computed with the liquid model, are not published (reason shown); the injector plate mass no longer subtracts hole volume.
- **Parachute inputs** sent to Calculate are checked like on the trajectory panel (zero, negative or non-numeric values are refused by name).
- **Trajectory chart:** no error message after Calculate following a Trajectory run.
- **Default ambient.** A request that does not send the ambient pressure (API callers; the page always sends it) is designed at the ISA sea level, 1.01325 bar, instead of 1.0 bar — on Calculate, Find Optimum, Uncertainty, quick geometry, transient and parametric analysis; the result names the source.
- **Injector plate.** The plate thickness you enter is checked in both load cases (feed pressure upstream of the orifices against vacuum at start and shutdown); the verdict is the lower safety factor. The pintle face plate is sized for the governing case.
- **Thrust coefficient of the altitude table.** The rows use the definition of the headline, C_F = F/(P_c·C_D·A_t) on the effective throat (C_D 0.98); 3.0.6 divided by the ideal c* and showed C_F·η_c*, about 11 % lower. A tip next to the table states the definition. The design-ambient row is the headline itself: with an ISA design the 0 m Isp equals the headline Isp to the last digit.
- **Empty ambient.** In single-altitude mode an empty pressure takes the ISA pressure of the entered altitude, and an empty altitude and pressure are refused by name (3.0.6 sent a hidden 1.013 bar); a design at an entered altitude is named by that altitude.
- **Injector plate target.** Without a plate safety factor of your own, the plate is checked against the motor's structural target (example 4.00) instead of a default 2.00; the Design Report shows the plate material, the target with its source and the scope of the plate check.
- **Technical PDF:** the delivered c* is given, with the theoretical value labelled "before efficiencies"; automatic (0) fields are no longer sent, so their input warnings are gone.

### Solid motor and validation

- **Page numbers unchanged.** The solid page sends its nozzle, kinetic and combustion efficiency fields; the built-in two-phase nozzle loss estimate (NASA SP-8039) is therefore not applied on the page, and every motor number of the example is the same as in 3.0.6 (the 6-DOF panel flies the derived vehicle, see "Vehicle derived from the motor").
- **Two-phase loss rule.** For an aluminized composite the estimate applies in a calculation without an entered nozzle efficiency (ηn or Cf) or kinetic efficiency (−1.2 to −4.2 % on Isp, thrust and total impulse, depending on size; below a 25.4 mm throat it is not calculable and is not applied); an entered efficiency or two-phase loss factor replaces the estimate and the loss is not counted twice. The **Basis of the delivered performance** note under the Performance Summary states the source of each efficiency and why the estimate was or was not applied; for the KN-sugar family a warning says that the two-phase loss is not included. The basis note names the form fields that carry an efficiency; the CONTROL box and the PDF give the propellant's name instead of its internal key.
- **Safety limit.** A burn that stops at the simulation limit (500 bar or 1000 s) is refused by name instead of being published with zero burn time and zero Isp. In Monte Carlo such samples are counted as failures, stay out of the statistics and are reported on their own line.
- **Validation against static firings.** Six NASA BATES firings (NASA-CR-158815) are in the database; statistics are separated by propellant family; the comparison uses the record's own throat, expansion ratio and density, and the predicted web burnout time is compared only with a web burnout time (an action-time record is compared under its own name). Two KN-sugar records whose in-motor profile is outside the single-exponent law are kept in an out-of-scope layer with their numbers. The CORRELATION panel shows the family and the out-of-scope layer.

### Launch Site

- **Map packs.** Optional offline map packs (OpenStreetMap vector data, 100 km around 14 launch sites, and a Türkiye region pack): download only after explicit consent, progress and SHA-256 check, usable without a network; roads, buildings, water and place names at close zoom. The packs are not part of the installer and the update does not download them.
- **Satellite imagery.** Seven sites (Cape Canaveral SLC-40, KSC LC-39A, Vandenberg SLC-4E, Wallops 0A, Baikonur 1/5, Sinop, Konya) carry a cloud-free mosaic made from Copernicus Sentinel-2 Level-2A scenes of 2024–2026: 10 m within 25 km of the pad (of the reference point for Sinop and Konya, which are area references, not launch facilities), 15 m to 50 km, 31 m in the rest of the pack. The attribution "Contains modified Copernicus Sentinel data" is shown on the map. The other seven sites have the vector map only.
- **Globe.** At close zoom a parent tile no longer covers its children; zoom up to level 15; place names from the installed pack.
- **Fins.** Root chord, tip chord, sweep and span are inputs (3.0.6: fixed 0.20 / 0.10 / 0.08 m and a prefilled 0.11 m span); empty fields are built with the static-margin rule above; **Use this fin span** uses the same rule.
- **Flight to the ground.** After apogee the descent is ballistic or under parachute (parachute area, drag coefficient and deployment delay; the same model as the trajectory panel), with a parachute deployment event in the event list, on the globe and in mission tracking; burnout is the end of the flown thrust; the apogee row is "Apogee" with the model limit noted on the descent rows.
- **Coriolis.** The note "Earth rotation and Coriolis are not modelled" was wrong: Coriolis is included, with a flat-Earth projection.
- **Sources.** Selecting a saved project loads its vehicle; new source "Project file from this computer (.hrma)", with format and size checks.
- **Mission tracking.** New view with telemetry, event timeline, playback speed and camera modes.
- **Vacuum design.** A liquid engine designed for vacuum whose nozzle separates at sea level is refused for flight with the reason, the same text as on the motor page.
- **Payload.** Payload mass and its station from the nose are inputs, filled from the project, the project file or the session tool, and enter the centre of gravity. The liquid example carries a stated 120 kg payload 0.75 m from the nose, so its vehicle is stable and flies on the Launch Site. A vehicle carried over from the motor page (session tool) is now coupled with slosh like a saved project: the same verdict and numbers as the project source; the hand-off record carries only the blocks the slosh coupling reads (hybrid 3.0 MB → 34 KB).
- **Shortcuts.** Selecting a site shortcut resolves its terrain elevation (Everest reference: 6 529 m instead of 0 m) and a flight from an unresolved shortcut stops by name; shortcut names come from the same source as the map pack names; the hybrid vehicle note says "computed" instead of "measured".
- **Project source.** A saved project brings its own 6-DOF drag coefficient (hybrid example 0.45 → 0.50) and the other vehicle fields; changing the site clears the previous flight; the vehicle from the motor-page session carries the loaded project's name.
- **Readings.** The flight summary and the event list are filled from the solution also without WebGL; the descent speed is given as vertical and ground-relative speed; the wind is uniform with altitude and the tips say so; an input refusal starts with "Input refused" instead of "The flight solver returned an error"; a strong-wind verdict names the angle of attack as its cause and a refused descent gives the real reason; event labels no longer break inside a word; a project file that cannot be read gives the reason in the note.

### Update window

- **macOS:** while an update installs, an "Updating HRMA — please wait" window shows the version, the stages, the amount copied and the elapsed time, closes by itself at the end and on failure states the reason, what to do and where the installer is. System notifications are not sent while the window is open.
- **Windows:** the console shows numbered stages and the same window shows the stage and the elapsed time (the silent installer reports no ratio).
- The window is part of 3.0.7: it appears from the first update after 3.0.7.

### Language and readability

- The Turkish term for slosh is "çalkantı" in every panel.
- **No developer language on screen:** "endpoint" phrasing, API paths and internal field names were removed from tips and messages (80 texts, EN and TR); refusal and model-validity reasons are readable sentences, the internal code stays out of sight.
- **Turkish screen:** server refusals, warnings and verdict sentences have Turkish counterparts (refusal messages 40 of 40, payload refusals 7 of 7); STRUCTURAL shows no internal names in either language.
- **Single Turkish terms:** "genişleme oranı" (expansion ratio), "su koçu" (water hammer), "Yarı-1B" (quasi-1D), "etkin eksenel ivme" (g_eff in sentences), "nozul" (nozzle).
- **Turkish technical PDF:** untranslated English reduced from 162 sentences (830 occurrences) to 19 passages (34 occurrences); 38 server messages and 46 FEA/CFD notes were rewritten as plain statements.
- **What changed strip:** compares only the result cards of the page (same field, unit and digits as the card) and shows a change only when the displayed digits change; 3.0.6 listed hundreds of solver-noise rows such as 2.36e-16 → −2.36e-16 "▼ 200 %". STRUCTURAL uses one name per station.

### Published numbers that changed

- **Hybrid example, motor page 6-DOF panel (nothing entered):** body Ø0.150 × 2.00 m → Ø0.218 × 1.94 m (derived); centre of gravity full / empty 1.100 / 1.000 m (length fraction) → 1.110 / 1.221 m (components); static margin full / empty 2.10 / 2.77 → 2.01 / 1.50 calibres; fin span 0.11 → 0.277 m (rule); apogee 8 287.5 m → not published (slosh-induced instability window 3.54–10.32 s, linear limit not exceeded; slosh-free reference run 5 153.9 m, maximum angle of attack 3.15°); slosh verdict — → SLOSH-INDUCED INSTABILITY. [measured]
- **Liquid example, motor page 6-DOF panel:** The example vehicle now carries a 120 kg payload 0.75 m from the nose: body Ø0.242 × 2.00 → Ø0.480 × 3.37 m, fin span 0.11 → 0.983 m, static margin −0.10 / 0.32 → 2.55 / 2.35 calibres (full / empty; in 3.0.6 the angle of attack reached 90°); slosh verdict SLOSH-INDUCED INSTABILITY between 6.76 and 30.00 s, and because the slosh amplitude passes the linear limit at 29.3 s the coupled apogee is not published (slosh-free reference run 44 091.6 m; 3.0.6 showed 14 677.7 m). [measured]
- **Solid example, motor page 6-DOF panel:** Body Ø0.100 × 2.00 → Ø0.091 × 1.06 m, fin span 0.11 → 0.187 m, static margin 5.20 / 6.20 → 1.63 / 1.63 calibres (centre of gravity from the components instead of a length fraction), apogee 2 830.1 → 3 207.6 m. [measured]
- **Launch Site, example vehicles with the fixed 3.0.6 fins:** liquid static margin −1.86 calibres (unstable) and hybrid 0.45 calibres (unstable) → fins sized by the rule: hybrid stable; liquid stable with the 120 kg payload (margin 2.55 / 2.35 calibres, fin span 0.983 m); the slosh-coupled apogee of both is not published (instability window; for the liquid also the linear limit).
- **Solid example (KNDX 75 mm), motor page:** unchanged (average thrust 1 298.5 N, total impulse 2 956.9 N·s, burn time 2.28 s; every number of the response is the same as in 3.0.6). [measured]
- **Liquid example (LOX/RP-1 25 kN, sea level):** engine numbers unchanged (Isp 254.8 / 299.3 s sea level / vacuum, total flow 10.006 kg/s). Tank slosh first mode LOX 1.390061 → 1.390055 Hz, RP-1 1.461558 → 1.461552 Hz (exact root). Altitude table, 100 km row: ambient pressure 2.344 × 10⁻⁷ → 3.111 × 10⁻⁷ bar (thrust unchanged to 8 digits). [measured]
- **Liquid example with expansion ratio 61:** sea level refused by name in both versions (largest attached expansion ratio 13.36 → 13.49, the same in the refusal and the accepted design); vacuum design: refused → designed, engine Isp 322.4 s, total flow 7.906 kg/s, throat 59.1 mm, exit 461.7 mm. [measured]
- **Hybrid example (N2O/HTPB 3 kN):** total impulse 26 838.6 N·s, burn time 10.41 s, average Isp 205.7 s and vacuum Isp 234.92 s unchanged. The example is now designed at the ISA sea level (ambient 1.013 → 1.01325 bar), so the sea-level row of the altitude table is the design point: thrust 2 999.9 → 3 000.0 N; 20 km row: thrust 3 340.8 → 3 340.7 N, Isp 233.56 → 233.54 s. [measured]
- **Hybrid altitude table, thrust coefficient (example designed at the ISA sea level):** 0 m 1.2859 → 1.4449 (equals the headline), 20 km 1.4320 → 1.6089; thrust and Isp unchanged. [TEK-TANIM]
- **Hybrid API request without an ambient (300 N, 20 bar):** designed at 1.01325 instead of 1.0 bar: Isp 195.8068 → 195.4748 s, expansion ratio 3.8890 → 3.8517; Find Optimum maximum Isp 229.9183 → 229.5180 s. [TEK-TANIM]
- **Heat-flux figure (the motor's molecular weight instead of an assumed 24 g/mol):** throat flux hybrid 24.62 → 23.78 MW/m², solid 12.98 → 9.81, liquid 27.26 → 29.25; peak flux hybrid 33.31 → 32.17, solid 29.31 → 22.13, liquid 36.66 → 39.34 (molecular weight 25.75 / 42.15 / 20.80 g/mol, the same pair the THERMAL panel uses). [GRAFİK-BİRİM]
- **Injector plate, liquid example with stainless steel selected:** plate 9.07 → 20.0 mm (governing: start/shutdown; safety factor 3.475, running 12.162); plate mass 0.989 → 2.180 kg; engine dry mass 64.037 → 65.229 kg; thrust-to-weight 39.81 → 39.08; OpenRocket .eng inert mass 64.037 → 65.229 kg. Without a selected injector material nothing changes. Hybrid example (3 mm plate): safety factor 0.487 → 0.198 (the 3 mm plate was already inadequate); plate target 2.00 → 4.00 (the motor's structural target); pintle face plate 6.260 → 13.89 mm. [PLAKA-MARŞ, ONARIM-İTKİ-B]
- **Launch Site, vehicle from the motor-page session (liquid example):** rigid flight → coupled with slosh, verdict SLOSH-INDUCED INSTABILITY and the coupled apogee not published — the same as the project source. [FS-OTURUM]
- **Geometric altitude (this change alone):** ambient pressure at 1 / 20 / 50 km +0.002 / +0.99 / +5.05 %; solid test altitude 20 km on an APCP 6-segment BATES motor: average thrust −0.040 %; OpenRocket 1-D profile of a 62 km vehicle: apogee 62 232.96 → 61 998.49 m. [İRTİFA-TEK]
- **Hybrid designed at 20 km / 50 km (this change alone):** sea-level Isp −16.50 s / −1 583.07 s → not published (flow separated). [HİBRİT-ORTAM]
- **PRESSURE VESSEL (engineering review cases):** burst pressure on the motor's wall instead of a generic suggested wall: hybrid 54.5 → 253.4 bar (= SAFETY), solid 168.0 → 191.2 bar, liquid 27.0 bar (Al 6061) → 319.5 bar (SS304, chamber material); a solid case with a 1.65 mm wall PASS → MARGINAL (burst margin 1.1998 < 1.2). [SEKME-GÜVERTE]
- **THERMAL (engineering review cases):** required cooling area and class efficiency on a protected wall → not published with the reason; liquid cooling type NATURAL (assumed) → ablative liner (from the motor); ablative liner recession rate 0.2080 → 0.1375 mm/s (= motor). [SEKME-GÜVERTE, GÜVERTE-ISIL]
- **Thermal Protection panel, hybrid example, radiation mode:** equilibrium wall temperature 2 980.78 → 2 982.18 K (coefficient consistent with the published throat flux). [GÜVERTE-ISIL]
- **COMPARE / UNCERTAINTY, liquid vacuum design attached at sea level (this change alone):** Isp 254.71 s (sea level, unlabelled) → 299.25 s (vacuum, labelled). [GÜVERTE-ORTAM]
- **Solid Monte Carlo at a design pressure near the limit (450 bar, 200 samples):** 16 samples that stopped at the 500 bar limit were counted as zero results (P5 Isp 0.0 s) → counted as failures and left out of the statistics. [KATI-DOĞRULAMA]
- **Solid validation table:** 3.0.6 mixed all solid records in one row (Isp +18.9 %, burn time −20.3 % from one KN-sugar record) → by family: aluminized composite Isp +5.0 % (4 firings) and +7.3 % (2 firings), web burnout time −4.8 % and −3.6 %; the remaining KN-sugar record Isp +11.2 % (one firing, low confidence); two KN-sugar records in the out-of-scope layer (Isp +20.9 %); database 212 → 220 records. [KATI-DOĞRULAMA, docs/VALIDATION_STATUS.md]
- **Vinci validation record:** vacuum Isp deviation +0.62 % → −0.19 %. [ana model, 17 Nov]
- **Liquid 3-D Isp surface (PERFORMANCE):** not drawn → drawn (LOX/RP-1 example 176.4–310.3 s; optimum expansion to 1.01325 bar, shifting equilibrium, no efficiencies); the design point at the surface basis is 282.87 s against the engine's 254.8 s at sea level with its efficiencies. [ONARIM2-İTKİ]
- **Liquid example, fin span with wind 5 / 0 m/s:** 0.970 / 0.983 m → 0.983 / 0.983 m (sized on a windless reference flight); static margin 2.546 / 2.342 → 2.553 / 2.349 calibres; slosh-free reference apogee (wind 5 m/s) 44 161.6 → 44 091.6 m. [ONARIM2-UÇUŞ-ARAÇ]
- **6-DOF stability section, new readings:** rail exit speed solid / hybrid / liquid example 46.3 / 25.6 / 18.7 m/s; thrust-to-weight at ignition 20.71 / 7.65 / 4.52. [ONARIM2-UÇUŞ-PANEL]
- **Launch Site:** hybrid example project drag coefficient 0.45 → 0.50 (the project's 6-DOF value); Everest shortcut flight elevation 0 → 6 529 m (resolved terrain). [ONARIM-UÇUŞ, ONARIM2-UÇUŞ-ARAÇ]
- **Slosh frequency map with surface tension (LOX, N2O):** cells at 1 g declared → valid; cells at 0.001 m/s² → refused (Bond number below 10). 6-DOF verdicts, windows and apogees unchanged. [ONARIM2-ÇALK-GEO]
- **Hybrid gaseous N2O:** injector hole plan, pressure drop and exit velocity → not published; injector plate mass 0.017927 → 0.018002 kg. [S2-KALINTI]
- **Liquid performance dashboard, 800 N engine:** vacuum thrust 1.0 kN → 0.954 kN (three significant digits). [S2-KALINTI]
- **Hybrid technical PDF (engineering review case):** "lowest SF (verified stations)" 5.12 → not printed (no verified station); structural minimum SF 4.00 with its governing station, as on screen. [SEKME-MOTOR]

### Known limitations

- The linear slosh model does not apply beyond 0.2 tank radius; the coupled flight is then not published, nor when an instability window makes the amplitude depend on the initial disturbance (see above). The liquid density is constant over the burn (hybrid: from the blowdown solution). The TVC and autopilot loop is not modelled.
- The ablative liner model (Level-1 Q*) covers recession rates up to 0.35 mm/s; above it the liner is not sized and the motor, THERMAL and the Thermal Protection panel give the same named refusal (for example the example liquid engine with an ablative chamber at 50 bar).
- Flow separation is judged on the one-dimensional exit pressure (Summerfield); the wall pressure of a contoured nozzle is not solved, so a contoured sea-level nozzle can be refused although it stays attached.
- In the English hand-off file of a loaded tank geometry (finite-element or profile table) the provenance lines of the table are in Turkish; the motor tanks are in English.
- When the ascent passes the angle-of-attack limit of the linear aerodynamics, no impact point is given; the reason is named.
- Seven Launch Site packs have satellite imagery; the other seven sites and the Türkiye region pack have the vector map only.
- The solid form defaults (nozzle 0.95, kinetic 0.97, combustion 0.95) are unchanged and give an Isp about 3 % below the mean of the NASA BATES measurements.

## 3.0.7 — Türkçe

*Yayın tarihi: 2026-11-20.*

HRMA 3.0.7 şunları içerir: Roketsan mühendislerinin istekleri (sıvı ve hibrit tanklarda çalkantı, bunun aracın 6-DOF kararlılığına bağlanması, araç ekibine aktarım tablosu, tank geometrisi girdisi), sekmeler arasında çelişen sayıların onarımı, katı motorun yayımlanmış statik ateşlemelerle bağımsız doğrulaması, sıvı motorun tasarım ortamı, güncelleme sırasında görünür bir pencere ve Fırlatma Sahası'nda çevrimdışı harita paketleri, iniş ve görev izleme. Katı sayfasının motor sayıları (itki, impuls, Isp, yanma süresi) 3.0.6 ile aynıdır; her motor sayfasının 6-DOF paneli artık motordan türetilen aracı uçurur. Deniz seviyesindeki sıvı ve hibrit motor sonuçları aşağıda listelenenler dışında değişmedi.

### Tank çalkantısı (Roketsan isteği)

- **Tank başına çalkantı modeli.** Analiz Güvertesi'nde (BESLEME SİSTEMİ) yeni Çalkantı sekmesi: her sıvı ya da hibrit tank için doluluk aralığında birinci çalkantı kipinin eşdeğer mekanik modeli (29 doluluk satırı), doluluk–etkin eksenel ivme frekans haritası, motorun kendi itici tüketiminden doluluk geçmişi, iki genlik düzeyinde NASA SP-8009 çalkantı yükleri ve halka perde önerisi. Model, varsayımları ve sınırları (doğrusal genlik, sabit sıvı yoğunluğu, kontrol döngüsü yok) sekmede yazılıdır.
- **Araç ekibine aktarım.** Her dolulukta model parametrelerini taşıyan bir JSON aktarım tablosu ve iki CSV dosyası (doluluk geçmişi ve zaman serisi).
- **Tank geometrisi girdisi.** Tankın iç geometrisi nokta bulutu (CSV, XYZ, PLY), STL, STEP ya da (r, z) profili olarak, birimi ve burun yönüyle yüklenebilir. Eksenel simetrik tank sonlu elemanlar yöntemiyle çözülür ve motorun silindirik tankından farkı nedeniyle gösterilir; eksenel simetrik olmayan tank adıyla reddedilir, yaklaşık sonuç verilmez. Dosyalar okunmadan önce boyut ve biçim yönünden denetlenir.
- **Hibrit tank.** N2O sıvı yoğunluğu yanma boyunca tank boşalma çözümünü izler.
- **Katı motor.** Sekme, katı motorda sıvı itici bulunmadığını ve çalkantının uygulanmadığını yazar.
- **Birinci kipin kesin kökü.** Birinci kip kökü 1,8412 yerine kesin değeriyle (1,841184) kullanılır; çalkantı frekansları ve kütleleri beşinci anlamlı basamakta değişir (bağıl en çok 3,4 × 10⁻⁵; örnek sıvı LOX tankı 1,39006 Hz). Kaynaksız "yaklaşık bir yarıçap" perde aralığı kaldırıldı; doğrusal genlik sınırı 0,25 yerine tank yarıçapının 0,2 katıdır (Dodge 2000).
- **CAD'den tank geometrisi dosyaları.** Temiz bir STEP ya da STL kapsül tank (yarım küre başlı silindir) kabul edilir: CAD mozaiğinin uzun ince üçgenleri yalnız örnekleme için bölünür, tekrar eden köşeli ya da sıfır alanlı üçgenler ayıklanır ve sayısı gösterilir; açık ya da katlanmış ağ yine adıyla reddedilir. STEP mozaik açısı 0,05 rad'dır (önce 0,1).
- **Yüklenen tank.** Kapalı biçim yöntemi yüklenen profilin silindirik bölümünü beyanlı bir bağıl yarıçap toleransıyla (2 × 10⁻⁴, HRMA seçimi) bulur; böylece nokta bulutundan gelen kapsül silindirinde çözülür; silindirik bölümü olmayan profil bunu söyler. Yarıçapı ya da boyu motorun tankından on kattan fazla farklı olan tank adlı bir birim uyarısı alır (birim tahmin edilmez); sığmayan sıvıda doluluk yayımlanmaz (hacim oranı ayrı satırdadır); ağ yakınsaması beyanı satırları ve ölçütü yazar; eksenel simetri reddi sapmasının tanımını verir.
- **Yüzey gerilimi ve düşük ivme.** LOX ve N2O tankları enjektör modelinin zaten kullandığı NIST yüzey gerilimini taşır; böylece düşük ivmede Bond sayısı sınırı denetlenir; RP-1'in kaynaklı değeri yoktur ve "hesaplanamaz" kalır.
- **Yükler ve perdeler.** Dalga genliğinin sıvı derinliğini aştığı yerde SP-8009 yükleri yayımlanmaz (kodla); perde sönümü tasarım genliğini yazar (η/R 0,05); tek tank formu perde sıvının dışındaysa perde sönümü yayımlamaz; frekans haritası kaç hücrenin geçerli olmadığını ve nedenini yazar; aktarım tablosu 1 g frekans sütunlarını öyle adlandırır (şema v307-k5-2).
- **Çalkantı sekmesi.** Reddedilen girdiden sonra önceki sonuç temizlenir ve ileti nedeni verir (alt ve üst ivme eşitse: "alt ve üst değer eşit olamaz"); aktarım dosyaları arayüz dilindedir, iki CSV'de de birim ve tanım sözlüğü vardır (sütun adları ve kodlar iki dilde aynıdır); tek tank formu retlerinde alanı ve doğru gerekçeyi yazar, "doluluk oranı h/R" adı "sıvı yüksekliği / yarıçap h/R" oldu; perde önerisinin altında sekme 6-DOF taramasının istediği ζ_min'i ve o hedefle öneriyi gösterir; katlanır başlıklar karakter sayısı yerine satır sayısı gösterir; viskozite ve perde sönümünün tek biçimi vardır.

### Çalkantı ve 6-DOF kararlılığı (Roketsan isteği)

- **Bağlaşık uçuş.** Sıvı ve hibrit 6-DOF uçuşu, motor sayfalarında ve Fırlatma Sahası'nda tank çalkantısıyla bağlaşık çözülür. Tank sırası (varsayılan: oksitleyici önde) ve istasyonu türetilen araçtan gelir; örnek motorlar kullanıcı bir şey girmeden bağlanır.
- **Yanmanın tamamı için hüküm.** Çalkantı hükmü (KARARLI, ÇALKANTI KAYNAKLI KARARSIZLIK, RİJİT GÖVDE KARARSIZ, HÜKÜM YOK) yanma boyunca yapılan taramadan gelir: çalkantı kipinin sönümlenmediği pencere, gereken sönüm ve büyüme üssü, ayrıca dört karakteristik an. Apojeye varmayan uçuş artık hükmü gizlemez.
- **Doğrusal sınır ve kararsızlık penceresi.** Çalkantı genliği tank yarıçapının 0,2 katını aşınca ya da tarama yanma içinde çalkantı kaynaklı bir kararsızlık penceresi bulunca (genlik pencerenin büyüme katsayısıyla büyür; sınırın içinde kalıp kalmadığı başlangıç bozucusunun büyüklüğüne bağlıdır; rüzgârsız dikey atışta bozucu yoktur) bağlaşık tüm-uçuş sayıları (apoje, en büyük hücum açısı, sürüklenme) yayımlanmaz; rijit uçuş "çalkantısız referans koşu" olarak gösterilir, bu çalkantılı aracın performans tahmini değildir. Bağlaşık eğriler geçerlilik sınırında (sınır aşımı ya da pencerenin başı) biter; Fırlatma Sahası'nda ondan sonraki olaylar ve canlı okumalar işaretlenir ve neden adıyla yazılır.
- **Perdeler.** Halka perde dizisi önerilir ve yeni bir taramayla denetlenir; başlığı kararsızlık penceresini kapatıp kapatmadığını söyler.
- **Kısmi bağlama.** Bir tank bağlanamıyorsa KARARLI hükmü verilmez ve hüküm bağlanmayan tankı adıyla yazar.
- **Kararlılık bölümü.** Ray çıkış anı ve hızı, ray çıkışındaki hücum açısı ve ateşlemedeki itki/ağırlık gösterilir; hücum açısından gelen hüküm nedenini adıyla yazar (örneğin rüzgârda düşük ray çıkış hızı). Sıfırın altındaki statik marj kararsız, 0–1 kalibre sınırda gösterilir; koşudan sonra şema çözücünün basınç merkezini gösterir, katı apoje metre olarak da yazılır.
- **Kapsam.** TVC ve otopilot kontrol döngüsü, GNC ve araç yapısal analizi HRMA'nın kapsamı dışındadır.

### Motordan türetilen araç

- **Gövde tankları taşır.** 6-DOF ya da Fırlatma Sahası aracı motordan türetilince çapı ve boyu motorun tanklarını ve motoru taşır; "tank gövdeden geniş" ve "tank burnun içinde" çelişkileri kalktı.
- **Bileşenlerden ağırlık merkezi.** Türetilen gövdede ağırlık merkezi motorun kuru kütlesinden, tank yapısından ve tank istasyonlarındaki iticiden kurulur ve yanma boyunca yer değiştirir (3.0.6: boyun sabit 0,55 / 0,50 kesri). Girdiğiniz ağırlık merkezi önceliklidir. Çalkantının moment kolu aynı ağırlık merkezini kullanır.
- **Kanatçıklar.** Türetilen aracın kanatçıkları rüzgârsız bir referans uçuşta statik marj kuralıyla boyutlanır; açıklık günün rüzgârına bağlı değildir, rüzgâr yalnız yayımlanan uçuşu değiştirir (hedef: uçuş boyunca en düşük marj en az 1,5 kalibre, Niskanen 2013 §2.4'teki 1–2 kalibre aralığının ortası; dört gövde çapına kadar hiçbir açıklık buna varmazsa 1 kalibrenin üstünde kalan en küçük açıklık, adıyla). Hiçbir açıklık aracı kararlı tutmuyorsa uçuş adıyla reddedilir ve kütleyi öne almak önerilir.
- **Kuru kütle, tek tanım.** 6-DOF panelinin ve Fırlatma Sahası'nın Kuru Kütle alanının tek tanımı vardır ve faydalı yük bir kez sayılır (hibrit notu yükü alanın içinde sayıyordu, sayfa bir kez daha ekliyordu); burnu, gövde borusu ve kanatçıkları kütlesiz araç bunu söyler; burnun içine giren motor adıyla reddedilir; statik marjı sıfır ya da altında olan araç apoje yayımlamaz; boş hücum açısı penceresi 0,0° yerine en büyük hücum açısı yayımlamaz.
- **Yüklenen tank geometrisi.** Çalkantı sekmesinde tank geometrisi yüklenince türetilen gövde ona göre kurulur (iç çap ve boy yüklenen profilden, cidar ve baş motordan) ve tank 6-DOF'ta bağlanır; girdiğiniz gövdeye sığmayan yüklenen tank adıyla reddedilir (daha geniş LOX tanklı örnek sıvı motor: gövde Ø0,606 × 2,99 m, iki tank bağlı; önceden: hüküm yok).
- **Faydalı yük ve bileşen tablosu.** 0 kg faydalı yük yük yok demektir, istasyon istenmez; bileşen tablosu sabit yer tutucu değerler yerine motorun kendi kütle yerleşiminden ve arayüz dilindeki adlarla dolar; araçtan ağır tank reddi tankı adıyla yazar, sayıları ekranın biçimiyle verir.
- **Örnekler (motor sayfası 6-DOF paneli, hiçbir şey girilmeden).** Hibrit: "Değişen yayımlanmış sayılar" bölümüne bakın. Sıvı: örnek araç burundan 0,75 m'de 120 kg faydalı yük taşır ve kararlı uçar. Katı: türetilmiş gövde ve bileşenlerden ağırlık merkezi. Sayılar "Değişen yayımlanmış sayılar" bölümünde.

### Sekmeler arasında tek büyüklük, tek sayı

- **Analiz Güvertesi'nde gizli motor yok.** Motor hesaplanmamışsa ya da son hesap başarısızsa performans, yapısal, termal, basınçlı kap, güvenlik, bağlantı ve rejeneratif soğutma analizleri koşmaz: gizli tanım değerleri (40–50 bar oda basıncı, 0,1 m oda çapı ve benzerleri) kaldırıldı, alanlar boş ve zorunludur, eksik olanlar adıyla yazılır.
- **BASINÇLI KAP** motorun kendi cidarını ve malzemesini değerlendirir (patlama basıncı GÜVENLİK'tekiyle aynıdır); başlık cidarın kime ait olduğunu söyler ("değerlendirilen cidar — motorun cidarı" ya da "önerilen cidar").
- **YAPISAL:** yük tabanı tablonun başında ve her cidar satırındadır; motorun ve sekmenin gereken cidarı, farklarının nedeniyle yan yana gösterilir (sekmede tasarım basıncı 1,5 × MEOP; geçerli olduğu yerde kalın cidar Lamé modeli); emniyet katsayısı renkleri girdiğiniz tasarım hedefine göredir; motorun boyutlandırdığı cidar "HRMA boyutlandırdı" diye etiketlenir.
- **TERMAL:** soğutma tipi motordan gelir; ablatif astar motorun istasyon girdisini kullanır (motorla aynı gerileme hızı) ve gerileme ile iletim paylarını adıyla gösterir; film, ışınım ve boşaltma (dump) soğutması motorun soğutma bloğuyla birlikte "bu sekmede modellenmiyor" diye işaretlenir; korunan cidar için soğutma bütçesi yayımlanmaz; sıvı motorda motorun ısı yükü, farkın nedeniyle ayrı satırdadır.
- **Termal Koruma paneli (TERMAL):** gizli değerler (2 MW/m² net ısı akısı, 3000 W/m²K gaz tarafı katsayısı, 3200 K geri kazanım sıcaklığı, 10 s, 5 mm, 300 K başlangıç cidar sıcaklığı) kaldırıldı; alanlar motordan tohumlanır (başlangıç cidar sıcaklığı: motorun değeri, hibritte 293,15 K) ya da adıyla istenir; ısı kuyusu kipi tek sayıyla verilmiş iki katmanlı cidarda koşmaz.
- **GÜVENLİK:** oda sıcaklığı olmayan istek 3000 K ile değerlendirilmek yerine adıyla reddedilir; panelin zorunlu alanları sunucunun denetledikleridir (itki yerine itici kütlesi).
- **REJENERATİF SOĞUTMA:** eksik oda basıncı, oda sıcaklığı ya da boğaz çapı bütün eksik alanlar adıyla yazılarak reddedilir; 0 K'nin üstünde sonlu bir değer olmayan oda sıcaklığı adıyla reddedilir (3.0.6: yalnız ilk eksik alanı anan ham ileti).
- **Grafikler:** oda sıcaklığı olmadan Mach ya da ısı akısı grafiği isteyen API isteği gizli 3000 K ile çizilmek yerine adıyla reddedilir (sayfa her zaman motorun değerini gönderir); karşılaştırma ve 3B performans grafikleri tasarım ortamını yazar. Mach ve ısı akısı grafikleri motorun kendi molekül ağırlığını kullanır (3.0.6: grafikte beyanlı 24 g/mol varsayımı); PERFORMANS panelinde motordan tohumlanan bir molekül ağırlığı alanı vardır.
- **BELİRSİZLİK:** kartlar ve histogramlar her çıktının birimini yazar (gerileme hızı, sayfanın geri kalanı gibi mm/s).
- **Grafikler:** 3B yüzey notu satırlara sarılır ve 12 px'tir; η_c* farkı ayrı bir göstergedir (sayıyla çakışmaz); pencere yeniden boyutlanınca itki grafiği altyazısıyla çakışmaz; karşılaştırma grafiği başlıkları ve 3B künye Türkçe ekranda Türkçedir.
- **PERFORMANS, KARŞILAŞTIRMA, BELİRSİZLİK:** her Isp'nin ortamı adıyla yazılır (deniz seviyesi, irtifa, basınç, vakum); farklı ortamdaki tasarımlar sıralanmaz, itki, Isp ve impuls farkları hesaplanmaz; ısı akısı referans düzlemleri (2 ve 4 MW/m²) yalnız girildiğinde çizilir.
- **Hibrit teknik PDF:** yapısal emniyet katsayısı ekrandakidir (belirleyen istasyonuyla YAPISAL ASGARİ EK kartı); imalat asgarisinin belirlediği nozul artık doğrulanmış istasyon sayılmaz.
- **Katı Performans Özeti:** test irtifası deniz seviyesinde değilse itki, impuls ve itki katsayısı kartları "test ortamında" der ve "Deniz seviyesinde toplam impuls" kartı eklenir; ayrılmış deniz seviyesi Isp'si etiketlenir; **Yanma Süresi** → **Yanma Süresi (et tükenişi)** (sayı aynı, PDF'te de).
- **Hibrit İrtifa Profili:** sekme artık hesaba girer (aynı nozulun irtifa boyunca itkisi ve Isp'si, vakum satırıyla; ayrılan satır nedeniyle "—" gösterir); boş başlangıç, bitiş ya da nokta sayısı adıyla reddedilir (3.0.6 0 m, 10 000 m, 10 nokta dolduruyordu). **Kütle Akısı** ve **Daralma Oranı** her yanma tipinde gösterilir (sayılar aynı).
- **İrtifa her yerde geometrik.** Girdiğiniz irtifa (tasarım, test, profil, fırlatma ve saha rakımı) geometrik irtifadır ve US Standard Atmosphere 1976 tablosu için bir kez geopotansiyele çevrilir; aynı irtifa her panelde aynı ortam basıncını verir. Deniz seviyesi değişmedi.
- **OpenRocket .eng ve durum satırı**, deniz seviyesinde değilse motorun tasarım ya da test ortamını taşır.
- **PERFORMANS Mach konturu ve 3B yüzey.** Mach konturu motorun tasarım ortamını kullanır (vakum tasarımı "1 atm'de ayrılmış" yerine eksik genişlemiş nozul gösterir, çıkış Mach 4,66). 3B Isp yüzeyi motorun kendi itici çiftiyle çözülür (hibrit: tasarım noktası "başka bir itici sistemine aittir" yerine yüzey tabanında çizilir); sıvı motorlar da yüzey alır, aynı tabanda RocketCEA ile çözülür (1,01325 bar'a optimum genleşme, kayan denge) ve motorun kendi Isp'siyle farkı nedeniyle yazılır. Kart açıklamaları, grafiklerin modellemediği yanma kararsızlığı bantlarından ve ısıl kaçak algılamasından artık söz etmez.
- **KORELASYON paneli:** ham JSON yerine büyüklük adları ve okunur bir atlama özeti (ham metin "Tam rapor metni" altında kalır).

### Sıvı motor

- **Tasarım ortamı.** Yeni Tasarım Ortamı girdisi: deniz seviyesi (varsayılan), irtifa (geometrik), ortam basıncı, vakum. Hedef itki o ortamdaki itkidir (alanın yeni adı **Hedef Motor İtkisi (tasarım ortamında)**); deniz seviyesi dışında genişleme oranı zorunludur. Sonuç tasarım ortamındaki Isp'yi ve itkiyi, vakum değerlerini, akış yapışık kalıyorsa aynı nozulun deniz seviyesi değerlerini ve deniz seviyesinde ayrılıyorsa yer testi notunu taşır (ayrılma ölçütü değişmedi: Summerfield, çıkış basıncı ortamın 0,4 katının altında). Deniz seviyesi tasarımında deniz seviyesinde ayrılan sabit nozul yine adıyla reddedilir; ret artık tasarım ortamı yolunu da önerir.
- **Vakum tasarımından uçuş.** Uçuş aracı aynı nozulun deniz seviyesi itkisini kullanır; nozul deniz seviyesinde ayrılıyorsa araç kurulmaz ve neden motor sayfasında ve Fırlatma Sahası'nda yazılır.
- **İrtifa tablosu ve grafiği.** Akışı ayrılan satır itki ya da Isp göstermez (grafikte 0 s / 0 kN noktası yerine notlu boşluk).
- **Doğrulama kaydı:** Vinci kaydı sabit kompozit uzatmasının genişleme oranını kullanır (240 → 174, çıkış çapı 1,84 → 1,82 m; IAC-17-C4.1).
- **Marş ve kesmede enjektör plakası.** Plaka aynı plaka modeliyle iki yük durumunda denetlenir: çalışma (manifold eksi oda basıncı) ve marş/kesme (manifold basıncı vakuma karşı; basınç darbesi hariç yarı-statik üst sınır). Plaka yöneten duruma göre boyutlanır, gösterilen emniyet katsayısı ikisinin küçüğüdür. Ölçülen her motorda marş/kesme durumu yönetir; 3.0.6 plakaları marşta 0,38–1,08 emniyet katsayısı veriyordu. Su koçu, dinamik büyütme, ısıl gerilme ve yorulma kapsam dışıdır ve panel bunu yazar (NASA SP-125 s. 129; NASA SP-8089 s. 62–63). Denetim enjektör malzemesi seçilince koşar; CAD ve motorun kuru kütlesi aynı plakayı kullanır.
- **Yapışık kalan en büyük genişleme oranı.** γ(ε) ile öz-tutarlı çözülür: ret, yer testi notu ve kabul edilen tasarım aynı sayıyı kullanır (50 bar LOX/RP-1 örneği: 13,49; önceden girilen orana göre 13,36–13,51).
- **Her yerde tasarım ortamı.** Geometri JSON'u tasarım ortamı Isp'sini dayanağıyla taşır; Son projeler ortamı adıyla yazar (vakum, deniz seviyesi); "Uzay için iyileştirilmiş Isp" adı "Karşılaştırma uzay nozulu Isp (vakum)" oldu (sayılar aynı); teknik PDF tasarım ortamını adlandırır ve yer testi notunu taşır; hiçbir hesabın üretmediği "Uzay Uygulaması: Çok irtifalı iyileştirilmiş tasarım" sabit satırı kaldırıldı; Türkçe PDF'in dayanak satırları Türkçedir.

### Hibrit motor

- **Deniz seviyesinde ayrılan nozul.** İrtifa için tasarlanıp deniz seviyesinde ayrılan nozul artık eksi deniz seviyesi Isp'si ya da itkisi yayımlamaz (örnek 20 km tasarımı: deniz seviyesi Isp'si −16,50 s → nedeniyle yayımlanmaz); irtifa tablolarının ayrılan satırları yayımlanmaz.
- **Tasarım ortamı bloğu.** Yanıt ve güverte hibritin tasarım ortamını taşır; "deniz seviyesi temel itkisi" aynı nozulun deniz seviyesi değeridir, tasarım ortamındaki itkinin kendi adı vardır.
- **İki gaz tarafı katsayısı.** Termal Koruma paneli yayımlanan boğaz akısıyla kullanılan etkin katsayıyı adıyla yazar, Bartz taşınım katsayısını yanında gösterir.
- **Gaz N2O besleme:** sıvı modelle hesaplanan enjektör delik planı, basınç düşümü, çıkış hızı, Reynolds ve Weber sayıları ile enjektör doğrulama ekseni yayımlanmaz (neden yazılır); enjektör plakası kütlesinden delik hacmi düşülmez.
- **Hesapla'ya giden paraşüt girdileri** yörünge panelindeki gibi denetlenir (sıfır, eksi ya da sayı olmayan değer adıyla reddedilir).
- **Yörünge grafiği:** Yörünge koşusundan sonraki Hesapla'da hata iletisi çıkmaz.
- **Varsayılan ortam.** Ortam basıncını göndermeyen istek (API çağıranları; sayfa her zaman gönderir) 1,0 bar yerine ISA deniz seviyesinde, 1,01325 bar'da tasarlanır — Hesapla, Optimumu Bul, Belirsizlik, hızlı geometri, geçici rejim ve parametrik analizde; sonuç kaynağı adıyla yazar.
- **Enjektör plakası.** Girdiğiniz plaka kalınlığı iki yük durumunda denetlenir (marş ve kesmede orifislerin önündeki besleme basıncı vakuma karşı); hüküm küçük emniyet katsayısıdır. Pintle yüz plakası yöneten duruma göre boyutlanır.
- **İrtifa tablosunun itki katsayısı.** Satırlar başlığın tanımını kullanır: etkin boğaza göre C_F = F/(P_c·C_D·A_t) (C_D 0,98); 3.0.6 ideal c*'a bölüyor ve C_F·η_c*'ı, yaklaşık %11 düşük, gösteriyordu. Tablonun yanındaki ipucu tanımı yazar. Tasarım ortamının satırı başlığın kendisidir: ISA tasarımında 0 m Isp'si başlık Isp'siyle son basamağına kadar aynıdır.
- **Boş ortam.** Tek irtifa kipinde boş basınç girilen irtifanın ISA basıncını alır, irtifa ve basınç ikisi de boşsa adıyla reddedilir (3.0.6 gizli 1,013 bar gönderiyordu); girilen irtifada yapılan tasarım o irtifanın adıyla yazılır.
- **Enjektör plakası hedefi.** Kendi plaka emniyet katsayınız yoksa plaka varsayılan 2,00 yerine motorun yapısal hedefiyle (örnekte 4,00) denetlenir; Tasarım Raporu plaka malzemesini, kaynağıyla hedefi ve plaka denetiminin kapsamını gösterir.
- **Teknik PDF:** teslim c* verilir, kuramsal değer "verimlerden önce" diye etiketlidir; otomatik (0) alanlar artık gönderilmez, girdi uyarıları da kalktı.

### Katı motor ve doğrulama

- **Sayfa sayıları değişmedi.** Katı sayfası nozul, kinetik ve yanma verimi alanlarını gönderir; bu yüzden yerleşik iki fazlı nozul kaybı tahmini (NASA SP-8039) sayfada uygulanmaz ve örneğin bütün motor sayıları 3.0.6 ile aynıdır (6-DOF paneli türetilen aracı uçurur, bkz. "Motordan türetilen araç").
- **İki fazlı kayıp kuralı.** Alüminyumlu kompozitte tahmin, nozul verimi (ηn ya da Cf) ya da kinetik verim girilmeyen hesapta uygulanır (büyüklüğe göre Isp, itki ve toplam impulsta −%1,2 ile −%4,2; 25,4 mm'den küçük boğazda hesaplanamaz ve uygulanmaz); girilen verim ya da iki fazlı kayıp katsayısı tahminin yerine geçer, kayıp iki kez sayılmaz. Performans Özeti'nin altındaki **Teslim performansının dayanağı** notu her verimin kaynağını ve tahminin neden uygulandığını ya da uygulanmadığını yazar; KN-şeker ailesinde iki fazlı kaybın dahil olmadığını söyleyen bir uyarı çıkar. Dayanak notu verim taşıyan form alanlarını adıyla yazar; KONTROL kutusu ve PDF iticinin iç anahtarı yerine adını verir.
- **Emniyet sınırı.** Benzetim sınırında (500 bar ya da 1000 s) duran yanma, sıfır yanma süresi ve sıfır Isp ile yayımlanmak yerine adıyla reddedilir. Monte Carlo'da bu örneklemler başarısız sayılır, istatistiğe girmez ve ayrı satırda bildirilir.
- **Statik ateşlemelerle doğrulama.** Altı NASA BATES ateşlemesi (NASA-CR-158815) veritabanındadır; istatistik itici ailesine göre ayrılır; kıyas kaydın kendi boğazını, genişleme oranını ve yoğunluğunu kullanır, hesaplanan et tükenişi süresi yalnız et tükenişi süresiyle kıyaslanır (etki süresi taşıyan kayıt kendi adıyla kıyaslanır). Motor içi profili tek üslü yasanın dışında kalan iki KN-şeker kaydı sayılarıyla birlikte kapsam dışı katmanda tutulur. KORELASYON paneli aileyi ve kapsam dışı katmanı gösterir.

### Fırlatma Sahası

- **Harita paketleri.** İsteğe bağlı çevrimdışı harita paketleri (OpenStreetMap vektör verisi, 14 fırlatma sahasının 100 km çevresi ve bir Türkiye bölge paketi): yalnız açık onayla indirilir, ilerleme ve SHA-256 denetimi vardır, ağ olmadan kullanılır; yakın zoomda yollar, binalar, su ve yer adları. Paketler kurulum paketine girmez ve güncelleme onları indirmez.
- **Uydu görüntüsü.** Yedi saha (Cape Canaveral SLC-40, KSC LC-39A, Vandenberg SLC-4E, Wallops 0A, Baykonur 1/5, Sinop, Konya) Copernicus Sentinel-2 Level-2A sahnelerinden (2024–2026) üretilen bulutsuz bir mozaik taşır: rampanın 25 km çevresinde 10 m (fırlatma tesisi değil bölge referansı olan Sinop ve Konya'da referans noktasının çevresinde), 50 km'ye kadar 15 m, paketin geri kalanında 31 m. Haritada "Contains modified Copernicus Sentinel data" atfı gösterilir. Öbür yedi sahada yalnız vektör harita vardır.
- **Küre.** Yakın zoomda ebeveyn karo artık çocuklarının üstüne çıkmaz; zoom 15. düzeye kadar; yer adları kurulu paketten.
- **Kanatçıklar.** Kök veteri, uç veteri, ok ve açıklık girdidir (3.0.6: sabit 0,20 / 0,10 / 0,08 m ve önden dolu 0,11 m açıklık); boş alanlar yukarıdaki statik marj kuralıyla kurulur; **Bu kanatçık açıklığını kullan** aynı kuralı kullanır.
- **Yere kadar uçuş.** Apojeden sonra iniş balistik ya da paraşütlüdür (paraşüt alanı, sürükleme katsayısı ve açılma gecikmesi; yörünge paneliyle aynı model); paraşüt açılışı olay listesinde, kürede ve görev izlemede bir olaydır; yanma sonu uçurulan itkinin sonudur; apoje satırı "Apoje"dir, model sınırı iniş satırlarında yazılır.
- **Coriolis.** "Dünya dönüşü ve Coriolis modellenmez" notu yanlıştı: Coriolis dahildir, düz-Dünya izdüşümüyle.
- **Kaynaklar.** Kayıtlı proje seçilince aracı yüklenir; yeni kaynak "Bu bilgisayardaki proje dosyası (.hrma)", biçim ve boyut denetimiyle.
- **Görev izleme.** Telemetri, olay zaman çizelgesi, oynatma hızı ve kamera kipleriyle yeni görünüm.
- **Vakum tasarımı.** Vakum için tasarlanmış ve nozulu deniz seviyesinde ayrılan sıvı motor, motor sayfasındakiyle aynı metinle, nedeniyle birlikte uçuştan reddedilir.
- **Faydalı yük.** Faydalı yük kütlesi ve burundan istasyonu girdidir; projeden, proje dosyasından ya da oturum aracından dolar ve ağırlık merkezine girer. Sıvı örnek, burundan 0,75 m'de beyanlı 120 kg faydalı yük taşır; böylece aracı kararlıdır ve Fırlatma Sahası'nda uçar. Motor sayfasından taşınan araç (oturum aracı) artık kayıtlı proje gibi çalkantıyla bağlaşık uçar: proje kaynağıyla aynı hüküm ve sayılar; aktarım kaydı yalnız çalkantı bağlamasının okuduğu blokları taşır (hibritte 3,0 MB → 34 KB).
- **Kısayollar.** Saha kısayolu seçilince arazi rakımı çözülür (Everest referansı: 0 m yerine 6 529 m), çözülmemiş kısayoldan uçuş adıyla durur; kısayol adları harita paketi adlarıyla aynı kaynaktan gelir; hibrit araç notu "ölçülen" yerine "hesaplanan" der.
- **Proje kaynağı.** Kayıtlı proje kendi 6-DOF sürükleme katsayısını (hibrit örnekte 0,45 → 0,50) ve öbür araç alanlarını getirir; saha değişince önceki uçuş silinir; motor sayfası oturumundan gelen araç yüklü projenin adını taşır.
- **Okumalar.** Uçuş özeti ve olay listesi WebGL olmadan da çözümden dolar; iniş hızı düşey ve yere göre hız olarak verilir; rüzgâr irtifadan bağımsız sabittir ve ipuçları bunu söyler; girdi reddi "Uçuş çözücüsü hata döndürdü" yerine "Girdi reddedildi" ile başlar; güçlü rüzgâr hükmü nedeni olarak hücum açısını adlandırır, reddedilen iniş gerçek nedeni verir; olay etiketleri sözcük ortasından kırılmaz; okunamayan proje dosyası nedeni notta verir.

### Güncelleme penceresi

- **macOS:** güncelleme kurulurken "HRMA güncelleniyor — lütfen bekleyin" penceresi sürümü, aşamaları, kopyalanan miktarı ve geçen süreyi gösterir, sonunda kendiliğinden kapanır; hata olursa nedenini, ne yapılacağını ve kurucunun yerini yazar. Pencere açıkken sistem bildirimi gönderilmez.
- **Windows:** konsol numaralı aşamaları gösterir; aynı pencere aşamayı ve geçen süreyi gösterir (sessiz kurucu oran bildirmez).
- Pencere 3.0.7'nin parçasıdır: 3.0.7'den sonraki ilk güncellemeden itibaren görünür.

### Dil ve okunabilirlik

- Çalkantının Türkçe terimi her panelde "çalkantı"dır.
- **Ekranda geliştirici dili yok:** "uç (endpoint)" anlatımı, API yolları ve iç alan adları ipuçlarından ve iletilerden çıkarıldı (80 metin, EN ve TR); ret ve model geçerlilik gerekçeleri okunur cümledir, iç kod görünmez.
- **Türkçe ekran:** sunucunun ret, uyarı ve hüküm cümlelerinin Türkçe karşılıkları vardır (ret iletileri 40'ta 40, faydalı yük retleri 7'de 7); YAPISAL iki dilde de iç ad göstermez.
- **Tek Türkçe terimler:** "genişleme oranı", "su koçu", "Yarı-1B", cümlede "etkin eksenel ivme" (g_eff), "nozul" ("lüle" değil).
- **Türkçe teknik PDF:** çevrilmemiş İngilizce 162 cümleden (830 geçiş) 19 parçaya (34 geçiş) indi; 38 sunucu iletisi ve 46 FEA/CFD notu yalın cümleyle yeniden yazıldı.
- **Ne değişti şeridi:** yalnız sayfanın sonuç kartlarını karşılaştırır (kartla aynı alan, birim ve basamak) ve değişikliği yalnız gösterilen basamak değişince gösterir; 3.0.6 "2,36e-16 → −2,36e-16 ▼ %200" gibi yüzlerce çözücü gürültüsü satırı listeliyordu. YAPISAL her istasyon için tek ad kullanır.

### Değişen yayımlanmış sayılar

- **Hibrit örnek, motor sayfası 6-DOF paneli (hiçbir şey girilmeden):** gövde Ø0,150 × 2,00 m → Ø0,218 × 1,94 m (türetilmiş); ağırlık merkezi dolu / boş 1,100 / 1,000 m (boy kesri) → 1,110 / 1,221 m (bileşenler); statik marj dolu / boş 2,10 / 2,77 → 2,01 / 1,50 kalibre; kanatçık açıklığı 0,11 → 0,277 m (kural); apoje 8 287,5 m → yayımlanmaz (çalkantı kaynaklı kararsızlık penceresi 3,54–10,32 s, doğrusal sınır aşılmadı; çalkantısız referans koşu 5 153,9 m, en büyük hücum açısı 3,15°); çalkantı hükmü — → ÇALKANTI KAYNAKLI KARARSIZLIK. [ölçüm]
- **Sıvı örnek, motor sayfası 6-DOF paneli:** Örnek araç artık burundan 0,75 m'de 120 kg faydalı yük taşır: gövde Ø0,242 × 2,00 → Ø0,480 × 3,37 m, kanatçık açıklığı 0,11 → 0,983 m, statik marj −0,10 / 0,32 → 2,55 / 2,35 kalibre (dolu / boş; 3.0.6'da hücum açısı 90°'ye çıkıyordu); çalkantı hükmü 6,76 ile 30,00 s arasında ÇALKANTI KAYNAKLI KARARSIZLIK; çalkantı genliği 29,3 s'de doğrusal sınırı geçtiği için bağlaşık apoje yayımlanmaz (çalkantısız referans koşu 44 091,6 m; 3.0.6 14 677,7 m gösteriyordu). [ölçüm]
- **Katı örnek, motor sayfası 6-DOF paneli:** Gövde Ø0,100 × 2,00 → Ø0,091 × 1,06 m, kanatçık açıklığı 0,11 → 0,187 m, statik marj 5,20 / 6,20 → 1,63 / 1,63 kalibre (ağırlık merkezi boy kesri yerine bileşenlerden), apoje 2 830,1 → 3 207,6 m. [ölçüm]
- **Fırlatma Sahası, 3.0.6'nın sabit kanatçıklı örnek araçları:** sıvıda statik marj −1,86 kalibre (kararsız), hibritte 0,45 kalibre (kararsız) → kanatçıklar kuralla boyutlanır: hibrit kararlı; sıvı 120 kg faydalı yükle kararlı (marj 2,55 / 2,35 kalibre, kanatçık açıklığı 0,983 m); ikisinin de çalkantıyla bağlaşık apojesi yayımlanmaz (kararsızlık penceresi; sıvıda ayrıca doğrusal sınır).
- **Katı örnek (KNDX 75 mm), motor sayfası:** değişmedi (ortalama itki 1 298,5 N, toplam impuls 2 956,9 N·s, yanma süresi 2,28 s; yanıtın her sayısı 3.0.6 ile aynı). [ölçüm]
- **Sıvı örnek (LOX/RP-1 25 kN, deniz seviyesi):** motor sayıları değişmedi (deniz seviyesi / vakum Isp 254,8 / 299,3 s, toplam debi 10,006 kg/s). Tank çalkantısı birinci kip LOX 1,390061 → 1,390055 Hz, RP-1 1,461558 → 1,461552 Hz (kesin kök). İrtifa tablosu, 100 km satırı: ortam basıncı 2,344 × 10⁻⁷ → 3,111 × 10⁻⁷ bar (itki 8 basamağa kadar aynı). [ölçüm]
- **Genişleme oranı 61'e çıkarılmış sıvı örnek:** deniz seviyesi iki sürümde de adıyla reddedilir (yapışık kalan en büyük genişleme oranı 13,36 → 13,49, ret ile kabul edilen tasarımda aynı); vakum tasarımı: ret → tasarlandı, motor Isp'si 322,4 s, toplam debi 7,906 kg/s, boğaz 59,1 mm, çıkış 461,7 mm. [ölçüm]
- **Hibrit örnek (N2O/HTPB 3 kN):** toplam impuls 26 838,6 N·s, yanma süresi 10,41 s, ortalama Isp 205,7 s ve vakum Isp'si 234,92 s değişmedi. Örnek artık ISA deniz seviyesinde tasarlanır (ortam 1,013 → 1,01325 bar); irtifa tablosunun deniz seviyesi satırı tasarım noktasıdır: itki 2 999,9 → 3 000,0 N; 20 km satırı: itki 3 340,8 → 3 340,7 N, Isp 233,56 → 233,54 s. [ölçüm]
- **Hibrit irtifa tablosu, itki katsayısı (örnek ISA deniz seviyesinde tasarlanır):** 0 m 1,2859 → 1,4449 (başlığa eşit), 20 km 1,4320 → 1,6089; itki ve Isp değişmedi. [TEK-TANIM]
- **Ortamı göndermeyen hibrit API isteği (300 N, 20 bar):** 1,0 yerine 1,01325 bar'da tasarlanır: Isp 195,8068 → 195,4748 s, genişleme oranı 3,8890 → 3,8517; Optimumu Bul en yüksek Isp 229,9183 → 229,5180 s. [TEK-TANIM]
- **Isı akısı grafiği (beyanlı 24 g/mol yerine motorun molekül ağırlığı):** boğaz akısı hibrit 24,62 → 23,78 MW/m², katı 12,98 → 9,81, sıvı 27,26 → 29,25; tepe akı hibrit 33,31 → 32,17, katı 29,31 → 22,13, sıvı 36,66 → 39,34 (molekül ağırlığı 25,75 / 42,15 / 20,80 g/mol; TERMAL panelinin kullandığı çiftin aynısı). [GRAFİK-BİRİM]
- **Enjektör plakası, paslanmaz çelik seçili sıvı örnek:** plaka 9,07 → 20,0 mm (yöneten: marş/kesme; emniyet katsayısı 3,475, çalışmada 12,162); plaka kütlesi 0,989 → 2,180 kg; motor kuru kütlesi 64,037 → 65,229 kg; itki/ağırlık 39,81 → 39,08; OpenRocket .eng atıl kütlesi 64,037 → 65,229 kg. Enjektör malzemesi seçilmemişse hiçbir şey değişmez. Hibrit örnek (3 mm plaka): emniyet katsayısı 0,487 → 0,198 (3 mm plaka zaten yetersizdi); plaka hedefi 2,00 → 4,00 (motorun yapısal hedefi); pintle yüz plakası 6,260 → 13,89 mm. [PLAKA-MARŞ, ONARIM-İTKİ-B]
- **Fırlatma Sahası, motor sayfası oturumundan gelen araç (sıvı örnek):** rijit uçuş → çalkantıyla bağlaşık, hüküm ÇALKANTI KAYNAKLI KARARSIZLIK, bağlaşık apoje yayımlanmaz — proje kaynağıyla aynı. [FS-OTURUM]
- **Geometrik irtifa (yalnız bu değişiklik):** 1 / 20 / 50 km'de ortam basıncı +%0,002 / +%0,99 / +%5,05; 6 parçalı APCP BATES motorunda 20 km test irtifası: ortalama itki −%0,040; 62 km'lik bir aracın OpenRocket 1-B profili: apoje 62 232,96 → 61 998,49 m. [İRTİFA-TEK]
- **20 km / 50 km'de tasarlanan hibrit (yalnız bu değişiklik):** deniz seviyesi Isp'si −16,50 s / −1 583,07 s → yayımlanmaz (akış ayrık). [HİBRİT-ORTAM]
- **BASINÇLI KAP (mühendislik incelemesi vakaları):** genel önerilen cidar yerine motorun cidarında patlama basıncı: hibrit 54,5 → 253,4 bar (= GÜVENLİK), katı 168,0 → 191,2 bar, sıvı 27,0 bar (Al 6061) → 319,5 bar (SS304, oda malzemesi); 1,65 mm cidarlı bir katı kasa PASS → MARGINAL (patlama payı 1,1998 < 1,2). [SEKME-GÜVERTE]
- **TERMAL (mühendislik incelemesi vakaları):** korunan cidarda gereken soğutma alanı ve sınıf verimi → nedeniyle yayımlanmaz; sıvı soğutma tipi NATURAL (varsayım) → ablatif astar (motordan); ablatif astar gerileme hızı 0,2080 → 0,1375 mm/s (= motor). [SEKME-GÜVERTE, GÜVERTE-ISIL]
- **Termal Koruma paneli, hibrit örnek, ışınım kipi:** denge cidar sıcaklığı 2 980,78 → 2 982,18 K (yayımlanan boğaz akısıyla tutarlı katsayı). [GÜVERTE-ISIL]
- **KARŞILAŞTIRMA / BELİRSİZLİK, deniz seviyesinde yapışık sıvı vakum tasarımı (yalnız bu değişiklik):** Isp 254,71 s (deniz seviyesi, etiketsiz) → 299,25 s (vakum, etiketli). [GÜVERTE-ORTAM]
- **Sınıra yakın tasarım basıncında katı Monte Carlo (450 bar, 200 örneklem):** 500 bar sınırında duran 16 örneklem sıfır sonuç olarak sayılıyordu (P5 Isp 0,0 s) → başarısız sayılır ve istatistiğe girmez. [KATI-DOĞRULAMA]
- **Katı doğrulama tablosu:** 3.0.6 bütün katı kayıtları tek satırda karıştırıyordu (tek bir KN-şeker kaydından Isp +%18,9, yanma süresi −%20,3) → aileye göre: alüminyumlu kompozit Isp +%5,0 (4 ateşleme) ve +%7,3 (2 ateşleme), et tükenişi süresi −%4,8 ve −%3,6; kalan KN-şeker kaydı Isp +%11,2 (tek ateşleme, düşük güven); kapsam dışı katmanda iki KN-şeker kaydı (Isp +%20,9); veritabanı 212 → 220 kayıt. [KATI-DOĞRULAMA, docs/VALIDATION_STATUS.md]
- **Vinci doğrulama kaydı:** vakum Isp sapması +%0,62 → −%0,19. [ana model, 17 Kas]
- **Sıvı 3B Isp yüzeyi (PERFORMANS):** çizilmiyordu → çizilir (LOX/RP-1 örneği 176,4–310,3 s; 1,01325 bar'a optimum genleşme, kayan denge, verimsiz); yüzey tabanındaki tasarım noktası 282,87 s, motorun verimleriyle deniz seviyesi Isp'si 254,8 s. [ONARIM2-İTKİ]
- **Sıvı örnek, rüzgâr 5 / 0 m/s'de kanatçık açıklığı:** 0,970 / 0,983 m → 0,983 / 0,983 m (rüzgârsız referans uçuşta boyutlanır); statik marj 2,546 / 2,342 → 2,553 / 2,349 kalibre; çalkantısız referans apoje (rüzgâr 5 m/s) 44 161,6 → 44 091,6 m. [ONARIM2-UÇUŞ-ARAÇ]
- **6-DOF kararlılık bölümü, yeni okumalar:** ray çıkış hızı katı / hibrit / sıvı örnek 46,3 / 25,6 / 18,7 m/s; ateşlemede itki/ağırlık 20,71 / 7,65 / 4,52. [ONARIM2-UÇUŞ-PANEL]
- **Fırlatma Sahası:** hibrit örnek projenin sürükleme katsayısı 0,45 → 0,50 (projenin 6-DOF değeri); Everest kısayolunda uçuş rakımı 0 → 6 529 m (çözülen arazi). [ONARIM-UÇUŞ, ONARIM2-UÇUŞ-ARAÇ]
- **Yüzey gerilimiyle çalkantı frekans haritası (LOX, N2O):** 1 g hücreleri beyanlı → geçerli; 0,001 m/s² hücreleri → ret (Bond sayısı 10'un altında). 6-DOF hükümleri, pencereleri ve apojeleri değişmedi. [ONARIM2-ÇALK-GEO]
- **Hibrit gaz N2O:** enjektör delik planı, basınç düşümü ve çıkış hızı → yayımlanmaz; enjektör plakası kütlesi 0,017927 → 0,018002 kg. [S2-KALINTI]
- **Sıvı performans panosu, 800 N motor:** vakum itkisi 1,0 kN → 0,954 kN (üç anlamlı basamak). [S2-KALINTI]
- **Hibrit teknik PDF (mühendislik incelemesi vakası):** "en düşük EK (doğrulanmış istasyonlar)" 5,12 → basılmaz (doğrulanmış istasyon yok); ekrandaki gibi belirleyen istasyonuyla yapısal asgari EK 4,00. [SEKME-MOTOR]

### Bilinen sınırlamalar

- Doğrusal çalkantı modeli tank yarıçapının 0,2 katının ötesinde geçerli değildir; o durumda bağlaşık uçuş yayımlanmaz, kararsızlık penceresi genliği başlangıç bozucusuna bağladığında da yayımlanmaz (yukarıda). Sıvı yoğunluğu yanma boyunca sabittir (hibritte boşalma çözümünden). TVC ve otopilot döngüsü modellenmez.
- Ablatif astar modeli (Level-1 Q*) 0,35 mm/s'ye kadar gerileme hızlarını kapsar; üstünde astar boyutlanmaz ve motor, TERMAL ve Termal Koruma paneli aynı adlı reddi verir (örneğin 50 bar'da ablatif odalı örnek sıvı motor).
- Akış ayrılması bir boyutlu çıkış basıncıyla değerlendirilir (Summerfield); konturlu nozulun cidar basıncı çözülmez, bu yüzden yapışık kalan konturlu bir deniz seviyesi nozulu reddedilebilir.
- Yüklenen tank geometrisinin (sonlu eleman ya da profil tablosu) İngilizce aktarım dosyasında tablonun kaynak satırları Türkçedir; motor tankları İngilizcedir.
- Yükseliş doğrusal aerodinamiğin hücum açısı sınırını aşınca düşme noktası verilmez; neden adıyla yazılır.
- Fırlatma Sahası'nda yedi paket uydu görüntüsü taşır; öbür yedi saha ve Türkiye bölge paketi yalnız vektör haritadır.
- Katı form varsayılanları (nozul 0,95, kinetik 0,97, yanma 0,95) değişmedi ve NASA BATES ölçümlerinin ortalamasından yaklaşık %3 düşük Isp verir.

## 3.0.6 — English

*Released 2026-11-10.*

HRMA 3.0.6 is a corrections release. It fixes what an engineering review of the solid, liquid and hybrid pages found after 3.0.5 (2 November), what the full regression sweeps and the release-candidate CI found while the fixes were merged, and the language and readability findings of the 3.0.5 user test. It adds no new analysis modules. The rule of this release: one quantity has one number on every panel, and a number that the model did not solve is not published.

### One quantity, one number

- **Hybrid impulse.** A self-pressurised N2O motor publishes its delivered impulse, burn time and average Isp from the tank blowdown solution, the curve that is flown (example: 29 948 → 26 839 N·s, burn time 10.00 → 10.41 s, average Isp 209.8 → 205.7 s). The constant-flow budget is shown alongside by name.
- **Hybrid consumed propellant.** The curve integral and the delivery budget were two "consumed" masses; there is one now (the delivery budget, example 13.306 kg), and the flown Isp uses the same definition.
- **Thermal exposure time.** The hybrid thermal chain (liner, wall heat load, erosion) uses the solved burn time, the same one the curve and the flight use (this change alone moves the example liner 7.404 → 7.582 mm; the Thermal panel shows the same value).
- **Solid nozzle contour.** The convergent section starts at the case inner diameter in the response, the 3D view, STEP, CAD and FEA alike (example convergent length 28.30 → 33.30 mm).
- **Test pressures.** Each vessel has one test pressure ladder (AIAA S-080A: MEOP → proof 1.5× → burst 2.0×; liquid chamber NASA-STD-5012C); the solid Safety tab and the deck show the same design pressure, and the safety factor is stated with the pressure it was computed at.
- **Liquid jacket pressure drop.** One jacket pressure drop from the station march; the feed budget and the march no longer publish two values (example feed budget 5.29 → 6.13 bar, the march value).
- **Thermal Safety panel.** Heat power, heat energy and hot-gas area are computed on the motor's own nozzle contour instead of a generic nozzle (this change alone, examples: liquid hot-gas area 0.153 → 0.280 m² and heat power 2042.6 → 2723.5 kW, hybrid 1125.7 → 1100.9 kW; risk verdicts unchanged). The hybrid motor's own thermal chain uses the same contour.

### Hybrid

- **Example:** sourced regression law (Carmicino et al. 2013; a 6.399e-5, n 0.554; flux 250); fuel grain 1125.0 → 662.7 mm, L/D 13.37 → 6.42, chamber diameter 84.1 → 103.2 mm. The regression citation names the pair actually used (the catalogue pair is shown separately).
- **Mass budget:** the loaded oxidiser includes the ullage vapour (example 12.50 → 12.95 kg, of which 0.444 kg vapour), the dry mass includes the injector plate, and a "Total Propellant Mass (loaded)" row is published.
- **Graphite nozzle:** not sized as a pressure shell; an insert in a structural housing (example wall 21.59 → 1.58 + 2.77 mm).
- **Liner and vacuum Isp:** the liner is sized from recession and conduction allowances, also at low heat flux (example 1.28 → 7.58 mm); altitude performance uses one exit area anchored at the design ambient (example vacuum Isp 237.48 → 234.92 s).
- **c\* efficiency:** for every propellant pair the median of the records with a valid measurement window is the declared default.
- **Optimum O/F:** one definition (button and solver); N2O sweep range 4–12; form limits equal the server's.
- **Validator:** 13 unsourced verdict bands removed; the C_F upper limit uses the run's own γ. The HTPB bias reason ("G_total closure") is printed only for a run that actually uses total-flux closure.
- **O/F and Isp over time (3D view):** follow the delivered blowdown curve instead of the constant-flow axis (example: over the burn O/F falls 6.0 → 5.36 and Isp 209.7 → 199.5 s; 3.0.5 showed O/F rising to 6.17).
- **Burn-time declaration:** the false "burn time is not read from the form" notice on every N2O hybrid is gone.

### Liquid

- **Motor Isp:** based on the total propellant consumption and shown next to the main thrust chamber Isp (example sea level / vacuum: engine 254.8 / 299.3 s, thrust chamber 257.1 / 301.1 s; 3.0.5 showed 257.1 / 301.1 s as the engine Isp); total flow 9.915 → 10.006 kg/s.
- **Unsolved cooling circuit:** when the regenerative jacket has no valid solution (an F-1 class engine at the jacket model limit), the feed, cycle, pump, turbine, motor thrust, motor Isp and mass numbers that depend on it are withheld with their reason (F-1 class engine: pump discharge pressure, pump power, motor Isp and engine mass are no longer published); the thrust-chamber Isp is published with its definition.
- **Combustion chamber standard:** NASA-STD-5012C (acceptance 1.20 × MDP, qualification and burst 1.50 × MDP; MDP from the outer shell layer); AIAA S-080 stays for tanks and lines (example: MDP 77.2 bar from the closeout layer, acceptance 92.7 bar, qualification and burst 115.8 bar; 3.0.5 based these on the 50 bar chamber pressure).
- **Motor mass:** the fixed 15 kg "Control / Avionics" item is removed (a vehicle item), the injector mass counts only when the plate is sized (example 78.6 → 63.0 kg, T/W 32.4 → 40.4).
- **Throttle map:** the ratio rule and the chug cycle model are separate columns (example 40–70 % UNSTABLE, as in the Analysis Centre).
- **Default form:** the unsourced expansion-ratio pre-fill (ε = 50, separated at sea level) is removed; the solver matches the nozzle to the ambient; an empty required field is asked for by name.
- **Excel delivery:** the "Feed system" sheet lists each line with its own items and total.
- **Jacket and cycle:** in fuel-rich and full-flow staged combustion and in expander cycles the jacket inlet is the fuel pump discharge of the cycle (one coupled solution, one pump discharge pressure on screen); the cooling deck uses the motor's own march inputs (example: deck 3.96 ⟷ motor 6.13 bar → 6.13 bar on both); CH4 and LH2 designs compute several times faster.
- **Separated nozzle:** a fixed nozzle that separates at sea level (Summerfield criterion) is refused by name with the largest expansion ratio that stays attached, instead of a design sized on a separated nozzle (this change alone: ε 50 at 30 bar had been sized to Isp 22 s and a 597 kg engine).

### Solid

- **Grain stress:** at sharp port corners (star, finocyl, slotted) where the acceptance quantity does not converge with the mesh, no strain margin is published (reason shown); the case strain verdict replaces the unsourced crack-risk classes (NASA SP-8073).
- **Nozzle mass:** from the drawn contour, as in CAD (example nozzle 379 → 65 g, motor dry mass 3.734 → 3.420 kg); the sea-level Isp is the same nozzle at 101.325 kPa.
- **Removed field:** "Star fillet radius" was read by no calculation and is removed; old projects open with a named warning.
- **Validation panel:** compares with the motor's own thrust curve; the TOTAL IMPULSE card is not rounded to two digits (3.0 kN·s → 2957 N·s).
- **Number of slots:** the box accepts 2–16, the same range as the solver.
- **Saved projects:** solver-filled component masses no longer load as "your edits"; Calculate refreshes them (an opened 3.0.5 example showed a total dry mass of 3.733 kg against the solver's 3.420 kg).

### Safety, structure and thermal

- **Comprehensive Safety:** an incomplete motor assessment is NOT EVALUATED (with the number of axes evaluated) instead of a green LOW.
- **Structural FEA:** the two-layer liquid wall is analysed layer by layer (this change alone: example lowest SF 1.93 → 2.59, liner governs); the support is at the forward body.
- **Solid case:** no burst pressure for a composite case (reason shown); no safety factor printed under a withdrawn verdict.

### Flight, trajectory and exports

- **Hybrid flight mass:** the unburned grain strip and the propellant left in the tank fly with the vehicle; the lift-off mass equals the motor's total mass (this change alone, on a test motor of the engineering review: apogee 162 449 → 99 721 m, T/W 2.686 → 2.371).
- **OpenRocket .eng:** the propellant mass is the mass burned during the firing; the rest stays in the loaded mass (example propellant 14.556 → 13.306 kg, 1.694 kg stays in the loaded mass).
- **Load factor:** the sensed acceleration (≈ +1 g on the pad); 6-DOF thrust corrected for altitude; trajectory captions describe the plotted cells.
- **6-DOF default body:** never narrower than the motor envelope (solid example Ø100 → 116 mm).
- **Parametric sweep:** a sweep point gives the same apogee as Calculate for the same motor and vehicle.
- **No flight for an unsolved engine:** the reason is shown ("the cooling circuit was not solved") instead of a generic refusal.
- **Complete package:** when the CAD generator refuses a geometry the manifest says FAILED with the reason, and the STL refusal shows its reason and range on screen.
- **Projects:** a saved project keeps its flight setup; an opened project does not carry the previous project's state.

### Interface language and readability

- No HTTP codes, raw keys or endpoint names in user texts; help notes no longer quote API field names or unsourced "typical values" (several hundred notes on four pages).
- Charts no longer overflow their panels; titles follow a live language switch.
- Turkish screens: remaining English solver sentences, material keys and status codes translated; one Turkish term per English term ("nozul", "Yarıklı", "AĞ").
- Turkish PDF reports in the interface language with Turkish fonts and decimal commas.
- Hybrid page: Time-Resolved badges show named quantities instead of field names; the optimum O/F chart redraws on a live language switch.
- Liquid page: result cards no longer break words letter by letter; small engines show masses and volumes with at least three significant digits.
- Server messages: the motor validator's safety warnings are shown in full in both languages; a value withheld by the cooling-circuit gate is printed as "not published" in the PDF; FEA badges use language-aware capitals ("HİBRİT").

### Updates, licence and guide

- **macOS update:** the old version is not opened while an update is installing; a real progress window; notifications in the interface language.
- **Licence:** HRMA is distributed under GPL-3.0-or-later (it ships the GPLv3-licensed RocketCEA library); licence text and third-party notices are in the package.
- **User guide:** TR and EN updated for 3.0.6, with a "Changes in 3.0.6" section and new screenshots.
- **Known limitations:** a number box follows the operating system's decimal separator (the value is read correctly); the station march is not extended to thick walls (the declared lumped estimate is used); the liquid page designs at sea level, so an upper-stage nozzle that separates at sea level (for example ε 61) is refused by name; a vacuum or altitude design ambient is planned.

## 3.0.6 — Türkçe

*Yayın tarihi: 2026-11-10.*

HRMA 3.0.6 bir düzeltme sürümüdür. 3.0.5'ten sonra katı, sıvı ve hibrit sayfaların mühendislik incelemesinin (2 Kasım) bulduklarını, düzeltmeler birleştirilirken tam regresyon süpürmelerinin ve yayın adayı CI'ının bulduklarını, 3.0.5 kullanıcı testinin dil ve okunabilirlik bulgularını düzeltir. Yeni analiz modülü eklemez. Bu sürümün kuralı: bir büyüklüğün her panelde tek sayısı vardır ve modelin çözmediği sayı yayımlanmaz.

### Tek büyüklük, tek sayı

- **Hibrit impuls.** Kendinden basınçlı N2O motoru teslim impulsunu, yanma süresini ve ortalama Isp'yi tank boşalma çözümünden, yani uçulan eğriden yayımlar (örnek: 29 948 → 26 839 N·s, yanma süresi 10,00 → 10,41 s, ortalama Isp 209,8 → 205,7 s). Sabit debili bütçe adıyla yanında gösterilir.
- **Hibrit harcanan itici.** Eğri integrali ile teslim bütçesi iki ayrı "harcanan" kütleydi; artık tek sayı var (teslim bütçesi, örnek 13,306 kg) ve uçan Isp aynı tanımı kullanır.
- **Isıl maruziyet süresi.** Hibrit ısıl zinciri (astar, cidar ısı yükü, erozyon) çözülmüş yanma süresini kullanır; eğri ve uçuşla aynı süre (yalnız bu değişiklik örnek astarı 7,404 → 7,582 mm yapar; Isıl panel aynı değeri gösterir).
- **Katı nozul konturu.** Yakınsak bölüm yanıtta, 3B görünümde, STEP'te, CAD'de ve FEA'da aynı biçimde kasa iç çapından başlar (örnek yakınsak boy 28,30 → 33,30 mm).
- **Test basınçları.** Her kabın tek test basıncı merdiveni var (AIAA S-080A: MEOP → deneme 1,5× → patlama 2,0×; sıvı yanma odası NASA-STD-5012C). Katı Güvenlik sekmesi ile güverte aynı tasarım basıncını gösterir; emniyet katsayısı hesaplandığı basınçla birlikte yazılır.
- **Sıvı ceket basınç düşümü.** İstasyon marşından tek ceket basınç düşümü; besleme bütçesi ile marş artık iki değer yayımlamaz (örnek besleme bütçesi 5,29 → 6,13 bar, marşın değeri).
- **Termal Güvenlik paneli.** Isı gücü, ısı enerjisi ve sıcak gaz yüzeyi jenerik bir nozul yerine motorun kendi nozul konturunda hesaplanır (yalnız bu değişiklik, örnekler: sıvıda sıcak gaz yüzeyi 0,153 → 0,280 m² ve ısı gücü 2042,6 → 2723,5 kW, hibritte 1125,7 → 1100,9 kW; risk hükümleri değişmedi). Hibrit motorun kendi ısıl zinciri de aynı konturu kullanır.

### Hibrit

- **Örnek:** kaynaklı regresyon bağıntısı (Carmicino ve ark. 2013; a 6,399e-5, n 0,554; akı 250); yakıt bloğu 1125,0 → 662,7 mm, L/D 13,37 → 6,42, oda çapı 84,1 → 103,2 mm. Regresyon künyesi gerçekten kullanılan çiftin kaynağını söyler (katalog çifti ayrıca gösterilir).
- **Kütle bütçesi:** yüklü oksitleyici ullage buharını (örnek 12,50 → 12,95 kg, 0,444 kg'ı buhar), kuru kütle enjektör plakasını içerir; "Toplam İtici Kütlesi (yüklü)" satırı yayımlanır.
- **Grafit nozul:** basınç kabuğu gibi boyutlanmaz; yapısal bir gövdeye oturan ek parça (örnek cidar 21,59 → 1,58 + 2,77 mm).
- **Astar ve vakum Isp'si:** astar aşınma ve iletim paylarından boyutlanır, düşük ısı akısında da (örnek 1,28 → 7,58 mm); irtifa performansı tasarım ortamına sabitlenmiş tek çıkış alanını kullanır (örnek vakum Isp 237,48 → 234,92 s).
- **c\* verimi:** her itici çiftinde geçerli ölçüm penceresi olan kayıtların ortancası beyanlı varsayılandır.
- **Optimum O/F:** tek tanım (düğme ve çözücü); N2O tarama aralığı 4–12; form sınırları sunucuyla aynı.
- **Doğrulayıcı:** kaynaksız 13 hüküm bandı kalktı; C_F üst sınırı koşunun kendi γ'sıyla. HTPB yanlılık gerekçesi ("G_total kapanışı") yalnız gerçekten toplam akı kapanışı kullanan koşuda basılır.
- **Zamanla O/F ve Isp (3B görünüm):** sabit debi ekseni yerine teslim edilen boşalma eğrisini izler (örnek: yanma boyunca O/F 6,0 → 5,36, Isp 209,7 → 199,5 s düşer; 3.0.5'te O/F 6,17'ye yükseliyordu).
- **Yanma süresi beyanı:** her N2O hibritte çıkan yanlış "yanma süresi formdan okunmaz" uyarısı kalktı.

### Sıvı

- **Motor Isp'si:** toplam itici tüketimine göredir ve ana itki odası Isp'sinin yanında gösterilir (örnek deniz seviyesi / vakum: motor 254,8 / 299,3 s, itki odası 257,1 / 301,1 s; 3.0.5 motor Isp'si olarak 257,1 / 301,1 s gösteriyordu); toplam debi 9,915 → 10,006 kg/s.
- **Çözülmeyen soğutma devresi:** rejeneratif ceketin geçerli çözümü yoksa (ceket model sınırındaki F-1 sınıfı motor) ona bağlı besleme, çevrim, pompa, türbin, motor itkisi, motor Isp'si ve kütle sayıları nedenleriyle bekletilir (F-1 sınıfı motor: pompa çıkış basıncı, pompa gücü, motor Isp'si ve motor kütlesi artık yayımlanmaz); itki odası Isp'si tanımıyla yayımlanır.
- **Yanma odası standardı:** NASA-STD-5012C (kabul 1,20 × MDP, kalifikasyon ve patlama 1,50 × MDP; MDP dış kabuk katmanından); AIAA S-080 tanklar ve hatlar için kalır (örnek: dış kabuk katmanından MDP 77,2 bar, kabul 92,7 bar, kalifikasyon ve patlama 115,8 bar; 3.0.5 bunları 50 bar oda basıncından kuruyordu).
- **Motor kütlesi:** sabit 15 kg "Kumanda / Aviyonik" kalemi kalktı (araç kalemi); enjektör kütlesi yalnız plaka boyutlandıysa sayılır (örnek 78,6 → 63,0 kg, T/W 32,4 → 40,4).
- **Kısma haritası:** oran kuralı ve chug çevrim modeli ayrı sütunlar (örnek %40–%70 KARARSIZ; Analiz Merkezi ile aynı).
- **Varsayılan form:** kaynaksız genleşme oranı ön dolgusu (ε = 50, deniz seviyesinde ayrılıyordu) kalktı; çözücü nozulu ortama eşler; boş zorunlu alan adıyla istenir.
- **Excel teslimatı:** "Feed system" sayfası her hattı kendi kalemleri ve toplamıyla listeler.
- **Ceket ve çevrim:** yakıt-zengin ve tam akışlı kademeli yanmalı çevrimlerde ve genleşmeli çevrimde ceket girişi çevrimin yakıt pompası çıkışıdır (tek eşli çözüm, ekranda tek pompa çıkış basıncı); soğutma güvertesi motorun kendi marş girdilerini kullanır (örnek: güverte 3,96 ⟷ motor 6,13 bar → ikisinde 6,13 bar); CH4 ve LH2 tasarımları birkaç kat hızlı hesaplanır.
- **Ayrılan nozul:** deniz seviyesinde ayrılan sabit nozul (Summerfield ölçütü) ayrılmış nozulla boyutlanmış bir tasarım yerine, akışın yapışık kaldığı en büyük genleşme oranıyla birlikte adıyla reddedilir (yalnız bu değişiklik: 30 bar'da ε 50, Isp 22 s ve 597 kg motorla boyutlanıyordu).

### Katı

- **Tane gerilmesi:** keskin port köşelerinde (yıldız, finocyl, yarıklı) kabul büyüklüğü ağla yakınsamıyorsa gerinim payı yayımlanmaz (nedeni gösterilir); kaynaksız çatlak riski sınıfları yerine gerinim kapasitesi hükmü (NASA SP-8073).
- **Nozul kütlesi:** CAD'deki gibi çizilen konturdan (örnek nozul 379 → 65 g, motor kuru kütlesi 3,734 → 3,420 kg); deniz seviyesi Isp'si aynı nozulun 101,325 kPa'daki değeridir.
- **Kaldırılan alan:** "Yıldız köşe yarıçapı" hiçbir hesapta okunmuyordu, kalktı; eski projeler adlı uyarıyla açılır.
- **DOĞRULAMA paneli:** motorun kendi itki eğrisiyle kıyaslar; TOPLAM İMPULS kartı iki basamağa yuvarlanmaz (3,0 kN·s → 2957 N·s).
- **Yarık sayısı:** kutu 2–16 kabul eder, çözücüyle aynı aralık.
- **Kayıtlı projeler:** çözücünün doldurduğu bileşen kütleleri açılışta "sizin değişikliğiniz" sayılmaz; Hesapla onları yeniler (açılan 3.0.5 örneği Toplam Kuru Kütle 3,733 kg gösteriyordu, çözücü 3,420 kg).

### Güvenlik, yapı ve ısıl

- **Kapsamlı Güvenlik:** eksik motor değerlendirmesi yeşil DÜŞÜK yerine DEĞERLENDİRİLMEDİ (kaç eksenin değerlendirildiğiyle).
- **Yapısal FEA:** iki katmanlı sıvı cidar katman katman çözülür (yalnız bu değişiklik: örnek en küçük EK 1,93 → 2,59, astar yönetir); mesnet ön gövdede.
- **Katı kasa:** kompozit kasada patlama basıncı yayımlanmaz (nedeni gösterilir); geri çekilmiş hükmün altında emniyet katsayısı basılmaz.

### Uçuş, yörünge ve dışa aktarım

- **Hibrit uçuş kütlesi:** yanmayan tane şeridi ve tankta kalan itici araçla uçar; kalkış kütlesi motorun toplam kütlesine eşittir (yalnız bu değişiklik, mühendislik incelemesinin bir deneme motorunda: apoje 162 449 → 99 721 m, T/W 2,686 → 2,371).
- **OpenRocket .eng:** itici kütlesi yanma boyunca harcanan kütledir; kalanı yüklü kütlede (örnek itici 14,556 → 13,306 kg, 1,694 kg yüklü kütlede kalır).
- **Yük çarpanı:** algılanan ivme (rampada yaklaşık +1 g); 6-DOF itkisi irtifaya göre düzeltilir; yörünge açıklamaları çizilen hücreleri anlatır.
- **6-DOF varsayılan gövdesi:** motor zarfından dar olmaz (katı örnek Ø100 → 116 mm).
- **Parametrik tarama:** tarama noktası aynı motor ve araç için Hesapla ile aynı apojeyi verir.
- **Çözülmemiş motorda uçuş yok:** genel bir ret yerine neden gösterilir ("soğutma devresi çözülmedi").
- **Komple paket:** CAD üreticisi bir geometriyi reddettiğinde manifest nedeniyle birlikte FAILED der; STL reddi nedenini ve aralığını ekranda gösterir.
- **Projeler:** kaydedilen proje uçuş kurulumunu saklar; açılan proje önceki projenin durumunu taşımaz.

### Arayüz dili ve okunabilirlik

- Kullanıcı metinlerinde HTTP kodu, ham anahtar ya da uç adı yok; ipuçları API alan adı ya da kaynaksız "tipik değer" anmaz (dört sayfada birkaç yüz ipucu).
- Grafikler panellerinden taşmaz; başlıklar canlı dil geçişini izler.
- Türkçe ekranlar: kalan İngilizce çözücü cümleleri, malzeme anahtarları ve durum kodları çevrildi; her İngilizce terime tek Türkçe karşılık ("nozul", "Yarıklı", "AĞ").
- Türkçe PDF raporları arayüz dilinde, Türkçe yazı tipi ve ondalık virgülle.
- Hibrit sayfası: Zaman Çözümlü rozetleri alan adı yerine adlı büyüklükleri gösterir; optimum O/F grafiği canlı dil geçişinde yeniden çizilir.
- Sıvı sayfası: sonuç kartlarında sözcükler harf harf bölünmez; küçük motorlarda kütle ve hacim en az üç anlamlı basamakla gösterilir.
- Sunucu iletileri: motor doğrulayıcısının emniyet uyarıları iki dilde tam metinle gösterilir; soğutma devresi kapısının beklettiği değer PDF'te "yayımlanmadı" diye basılır; FEA rozetlerinde büyük harf dile duyarlıdır ("HİBRİT").

### Güncelleme, lisans ve kılavuz

- **macOS güncellemesi:** kurulum sürerken eski sürüm açılmaz; gerçek ilerleme penceresi; bildirimler arayüz dilinde.
- **Lisans:** HRMA GPL-3.0-or-later ile dağıtılır (GPLv3 lisanslı RocketCEA kütüphanesini içerir); lisans metni ve üçüncü taraf bildirimleri pakettedir.
- **Kullanma kılavuzu:** TR ve EN 3.0.6'ya göre güncellendi; "3.0.6 Sürümündeki Değişiklikler" bölümü ve yeni ekran görüntüleriyle.
- **Bilinen sınırlamalar:** sayı kutusu işletim sisteminin ondalık ayracını izler (değer doğru okunur); istasyon marşı kalın cidara genişletilmedi (beyanlı toplu kestirim kullanılır); sıvı sayfası deniz seviyesinde tasarlar, bu yüzden deniz seviyesinde ayrılan bir üst kademe nozulu (ör. ε 61) adıyla reddedilir; vakum ya da irtifa tasarım ortamı planlandı.

## 3.0.5 — English

*Released 2026-10-28.*

HRMA 3.0.5 is the corrections release after 3.0.0. The work prepared as
"3.0.1" ships in this release; a separate 3.0.1 was never published. It
fixes what was found after 3.0.0 by the team's test engineer, by the
measurements for the paper (20 October), by an audit of the solid and liquid
pages (22 October), by an end-to-end user test of the interface
(26 October) and by an end-to-end acceptance test of the examples, panels
and exports (27 October). The rule of this release: a number on the screen
is either right or declined with its reason, and an input outside its
accepted range is refused by name instead of being clipped or replaced.

### Inputs, refusals and help notes (all pages)

- **Every input has a help note.** The "?" next to a field opens a note in
  the interface language: what the field is and its unit, what it changes
  in the calculation (or that it is informational only), what happens when
  it is left empty, and the accepted range defined in the code. The note
  opens with the mouse, the keyboard (Enter or Space) or by touch, closes
  with Esc, and is linked to its field for screen readers. Fields without a
  note: hybrid 96, solid 83, liquid 115 → 0 in the first round; a second
  round added 118 notes and measured 0 on six pages in every state.
- **Refusals explain themselves.** A rejected calculation (HTTP 422) shows
  the server's explanation in the interface, not only an error code. The
  message names the field by its on-screen label; the machine code stays
  in the tooltip.
- **An empty field sends no hidden number.** Liquid page: 45 fields that
  sent a pre-filled number when left empty no longer do, and 26 inputs the
  solver never read are removed. Solid page: 55 hidden substitutions in the
  parameter collector are removed. Hybrid page: the hidden 1000 / 10 /
  10000 substitutions are removed. Launch Site and the three trajectory
  panels: hidden fallback numbers are removed; the request is refused by
  name or the default is declared.

### NASA CEA comparison and thermochemistry

- **No more "NASA CEA Offline / NIST WebBook Offline" badges.** The badges
  could never show a connection: the CEA check read a local table (no
  network request), and the NIST parser did not match the real NIST page.
  Both said "Offline" on every computer, and neither source supplied a
  number to the calculation. The badges and the page-load probe are removed
  from the hybrid, solid and liquid pages. Each panel now states the source
  the calculation actually uses (oxidizer: CoolProp/REFPROP; fuel: HRMA
  catalogue with the regression-law citation; thermochemistry: Cantera with
  the mechanism actually used). `/api/database-status` reports "connected /
  not connected" and "data parsed" separately; CEA has no connection status.
- **NASA CEA comparison at the end of the results, on all three pages.**
  RocketCEA (NASA CEA) is run at the design point of the run (same chamber
  pressure, O/F and expansion ratio, HRMA's own propellant definitions).
  - Hybrid: c*, T_c, γ, M, p_e, C_F and ideal vacuum Isp, HRMA ⟷ CEA ⟷
    difference, plus the delivered c* as a separate row. Example N₂O/HTPB:
    Δc* +0.02 %, ΔT_c +0.06 %. The block states that hybrid H₂O₂ is 100 %
    pure.
  - Solid: for catalogue propellants with a known composition (APCP, KNDX,
    KNSB, KNSU) the catalogue values and the ideal nozzle next to CEA at the
    motor's own pressure, with the panel's own labels and an operating-point
    row. For propellants without an exact composition the block says why
    and shows no number.
  - Liquid: CEA's ideal values next to HRMA's delivered values, with the
    efficiency that explains each difference.
  - The comparison changes no design number. It is a code verification (the
    same inputs in two codes), not a validation against test firings; the
    block says so. It is also in the PDF report and the text export.
- **Measured agreement.** A grid was run against CEA2 (RocketCEA 1.2.1) and
  the official NASA CEA v3 (3.3.4); the two references agree within
  0.001 %. Hybrid: 648 operating points, 4532 of 4536 compared rows within
  0.5 % (T_c within 0.12 %, c* within 0.04 %). Liquid: 1559 of 1559
  thermochemistry rows; the other 121 rows are the sea-level Isp of a
  separated nozzle, where HRMA shows RocketCEA's separation estimate and
  CEA has no number to compare. Solid: 119 of 224 rows before the change
  below, 221 of 224 after. No code, unit or enthalpy-of-formation error was
  found in the hybrid or liquid thermochemistry.
- **Solid thermochemistry at the motor's own chamber pressure.** T_c, c*,
  γ, M and the nozzle (optimum ε, C_F, p_e, T_e, M_e) now come from NASA
  CEA with shifting equilibrium at the motor's chamber pressure, for APCP,
  HTPB/AP/Al, KNDX, KNSB, KNSU, sugar, non-aluminised AP/HTPB (nominal
  AP85/HTPB15) and black powder (graphite card, low confidence). Before,
  every motor used the catalogue's single pressure (about 69 bar). The
  response names the source (`nasa_cea_at_pc`, `catalogue_single_pressure`
  or `user_entered`); there is no silent fallback. Published numbers change,
  for example the KNDX example T_c −1.00 %, ε +1.21 %, sea-level Isp
  −0.12 %; APCP at 40 bar sea-level Isp −0.62 %. The black-powder c* of
  945.3 m/s (20 % above CEA's ideal) is removed. The solid c* consistency
  check now compares with the theoretical c*, so a 95 % combustion
  efficiency is no longer reported as an unexplained deficit. The liquid
  static fallback table (used only if a CEA call fails) takes c*, T_c, M
  and γ from CEA2.
- **Fuel-rich hybrid thermochemistry:** the equilibrium had no condensed
  phase, so on the fuel-rich side (N₂O/HTPB below O/F ≈ 3.2) carbon that
  should form solid graphite stayed in the gas. At O/F 2 and 20 bar,
  chamber temperature, c* and vacuum Isp were 11.5 %, 6.7 % and 5.0 % below
  NASA CEA. Solid carbon C(gr) is now part of the equilibrium wherever the
  gas is carbon-supersaturated, at every nozzle station; the 29 affected
  measured points agree with CEA within 0.05 %, and states that are not
  supersaturated are unchanged. Fuel-rich designs take longer to compute;
  the c*(O/F) table behind the burn-time curves asks the equilibrium for c*
  alone, which keeps the example 1 kN design at O/F 2.5 at 1.0 s (results
  bit-identical either way). The correlation against measured hybrid
  firings shifts accordingly (hybrid Isp bias +5.4 % → +5.9 %; see
  VALIDATION_STATUS). The high-fidelity finite-rate kinetics option models
  the gas phase only; when solid carbon is present it declines with a
  stated reason and uses the engineering correlation.
- **Liquid propellant data badge:** it no longer claims "Real-time Data" for
  a cached or stored record. "Using cached data" and "Connection failed"
  texts that described a cache that was not used are replaced by what
  happened: no state-resolved value, or properties could not be loaded,
  with fields left unchanged. The "Offline store" label is now "Stored
  copy".

### Hybrid page

- **Combustion efficiency is an input.** The c* efficiency default for
  N₂O/HTPB is 0.89, the median of the 26 measured firings in HRMA's
  validation records (Heydari 2017, Tables 2 and 4-6; Scaramuzzino/Carmicino 2013, Appendix
  A1/A2). Pairs without a measured efficiency use 1.00 and the headline says
  "IDEAL c* — no c* (combustion) efficiency applied". Published numbers
  change; example 3 kN motor: c* 1596.6 → 1420.9 m/s, Isp 235.9 → 210.1 s, propellant
  12.95 → 14.54 kg; the throat is unchanged (A_t = F/(C_F·Pc)). The
  uncertainty run uses the same efficiency for its nominal (mean shift
  −7.17 % → −0.13 %), and its efficiency spread is the spread of the same
  26 records (σ 0.03 → 0.0574, truncated to 0.77–0.99).
- **Chamber wall in three zones.** The wall under the fuel grain is
  protected during the burn (case at 293.15 K, declared as an HRMA choice);
  the pre- and post-combustion chambers need a liner, which HRMA sizes
  (2.39 mm in the example). When the conditions do not hold, the earlier
  critical path is used unchanged. The structural chain uses the declared
  case temperature when the zones are protected (fatigue CRITICAL → SAFE,
  sized wall 16.85 → 4.29 mm). Example hybrid: critical warnings 43 → 7;
  the remaining nozzle critical belongs to O/F 7 (it does not occur at
  O/F ≤ 6.5). The PDF thermal section and the dock show the three zones.
- **Pintle injector rebuilt.**
  - One canonical geometry. The results table, the cross-section drawing,
    the motor summary and the PDF report now show the same holes. Before,
    one response carried three different pintles; with the fixed defaults
    the drawn tip had 437 holes of 0.10 mm and a 0.05 mm gap.
  - When left empty, the pintle diameter is sized from the flow; the fixed
    25/50 mm defaults are removed. The housing outer diameter is not sized
    unless you give it (it needs structural and packaging inputs).
  - New optional inputs: number and diameter of the tip (secondary) holes,
    annular gap, skip distance, tangential angle. A geometry that cannot
    deliver the oxidizer flow at the design pressure drop is rejected with
    the numbers.
  - Every input says which dimension it is. Secondary holes default to
    radial. The spray angle is a result, not an input.
  - The numeric sizing rules are labelled as HRMA choices; Dressler & Bauer
    (AIAA 2000-3871) does not give them.
- **Other injector types (showerhead, impinging, swirl, coaxial).**
  - The injector table and the separate injector panel now show the injector
    circuit's own geometry. Before, one response carried two injectors:
    impinging 4 × Ø1.54 mm on screen against 3 × Ø2.11 mm in the circuit;
    swirl 1 element against 7.
  - Impinging elements are like-on-like doublets with an even hole count.
    The default plan is 4 × Ø1.83 mm instead of 3 × Ø2.11 mm, with the same
    area.
  - Removed: fields with no meaning in a hybrid (fuel/oxidizer momentum
    ratio, triplet/quadlet patterns, "fuel post") and pre-filled example
    numbers. An empty field means sized by the solver, and this is declared.
  - The separate injector design panel follows the main design and fills
    itself from the circuit inputs after a calculation.
  - Velocity and L/D bands without a source are labelled "HRMA heuristic",
    not "optimal".
  - The coaxial element is solved in the injector circuit as a single-fluid
    element, so a self-pressurised N₂O plate now uses the feed-consistent
    pressure drop.
- **The end-of-burn port now reaches the chamber wall.** When no chamber
  diameter is given, the grain outer diameter is the final port diameter
  plus twice an optional residual web (default 0, declared as an
  idealisation). The old unsourced rule "chamber = 1.5 × final port" left
  72 % of the loaded fuel unburned in the default design.
  - Multi-port grains use a single-ring layout.
  - A chamber diameter you enter is kept. Its unburned-fuel fraction is
    reported, and a chamber the final ports do not fit in is rejected with
    the smallest diameter that fits.
  - This changes the default hybrid numbers: smaller chamber, shorter
    chamber, Isp −0.01 to −0.28 % (lower achieved L*), and a higher injector
    plate safety factor (the plate spans the chamber).
  - The transient solver and the blowdown curve use the same grain
    envelope. Before, they still stopped the port at 0.8 × chamber
    diameter, so the advisory blowdown curve of a 1 kN, 10 s motor ended at
    2.75 s with 3.1 kg of N₂O still in the tank (total impulse 2621 N·s);
    it now runs to oxidizer depletion at 10.15 s (8916 N·s). With four
    ports the ports stop where they meet instead of growing to 1.93 × the
    final port. Headline thrust, Isp and chamber pressure are unchanged.
- **Blowdown curve without the end-of-burn jump.** The chamber pressure ⟷
  oxidizer flow fixed-point loop diverged near the end of the burn; the root
  is now found with a bracketed (Brent) search. Example: 9.30 s /
  24 516 N·s → 10.45 s / 26 840 N·s, and the thrust falls monotonically.
- **Materials panel before the calculation.** Chamber, injector and nozzle
  materials are selected in a visible panel; the options are every material
  the engine can model (16 / 17 / 7), with the properties the calculation
  reads and their sources. An unknown material name is rejected instead of
  silently replaced.
- **Tank pressure can be set by the user.** "Tank pressure source":
  self-pressurised (N₂O saturation pressure at the tank temperature), design
  pressure drop (LOX/H₂O₂ default), or your tank pressure. Your tank
  pressure enters the injector circuit (pressure drop = tank − chamber).
  - Rejected: a tank pressure that does not exceed the chamber pressure, and
    for N₂O a tank pressure below the saturation pressure at that
    temperature. The three refusals are translated, with the numbers in the
    local decimal format.
  - In your-tank-pressure mode the tank vessel is sized at MEOP = your tank
    pressure and the slosh model uses the liquid density at that pressure
    and temperature (example N₂O at 60 bar: required wall 1.916 mm). The
    transient endpoint refuses blowdown together with this mode by name.
  - In supercharged mode the self-pressurised blowdown curve is not
    published (pressurant expansion and dissolution are not modelled).
- **Form and panels.**
  - Total impulse mode computes I = F·t_b; an impulse without thrust or
    burn time is refused by name.
  - A reopened project returns selectors it did not store to the page
    default. Switching N₂O → LOX clears the stale value and reports the band
    error; the parametric LOX run no longer fails (the oxidizer did not
    reach the motor), and the sweep includes its end point.
  - Choosing ABS or PLA filled in a fuel density of 1040 or 1250 kg/m³
    while the sourced catalogue gives 1050 and 1240 (grain 0.95 % too long
    or 0.81 % too short). The form now uses the catalogue values.
  - The transient analysis panel sent only 14 form fields, so a four-port
    design ran as a single-port motor (final port 53.7 mm instead of
    32.8 mm). After a main calculation the panel now runs the motor of that
    calculation, and the endpoint reads the residual web.
  - The thermal panel takes its gas inputs (c*, γ, M, throat, radiation)
    from the motor.
  - New help notes for O/F, IAC/FAC, N₂O viscosity and total mass flux;
    "Design O/F" label; the pressure-drop sentence follows the feed type;
    the 6-DOF panel names the motor it runs; the trajectory panel warns
    about a stale form.
  - The tank badge in regulated N₂O mode says "used".
- **Validation:** the "port exceeds chamber" critical warning is issued only
  for real burn-through. An unsourced 0.8 × chamber rule flagged every
  default design. The injector ΔP/Pc band cites Sutton & Biblarz 9th ed.
  Ch. 8 and NASA SP-194 Ch. 5-6 instead of NASA SP-8089.

### Solid page

- **Thermal FEA panel works again and meshes the nozzle in its own
  material.** Since the nozzle-material change of this release the panel's
  wall profile still read the case material while the FEA mesh used the
  nozzle material, and the solid (and the hybrid API) thermal FEA chain was
  refused with `axial_profile_material_mismatch`. Both now read the same
  field. Numbers change against 3.0.0, which meshed a graphite or tungsten
  nozzle with steel and judged it against steel's 1773 K melting point:
  the default graphite nozzle now peaks at 3302.96 K against its own
  3300 K allowable (tungsten: 3088.26 K against 2473 K). Liquid and hybrid
  panel results are unchanged.
- **Throat and exit diameter are solver outputs.** Both fields are now
  read-only, like the expansion ratio: the solver sizes the throat from the
  grain mass flow at the design chamber pressure (A_t = ρ_p·A_b·r(Pc)·c*/Pc,
  drawn throat A_t/Cd) and the exit from the optimum expansion ratio at the
  design ambient pressure (A_e = ε·A_t). A value typed into either field was
  never read; the field now says so instead of accepting it.
- **Fields no calculation reads say so.** The help notes of the ignition
  delay, the star fillet radius and the six static-test bench fields
  (calibration factor, recording time, filter cut-off, load-cell capacity,
  pressure-sensor range, sampling rate) state that no motor calculation
  reads them, matching the solver's own `unwired_inputs` declaration.
- **Propellant selector and default propellant KNDX.** The page has an
  explicit propellant selector whose options come from the server's
  catalogue. The burn-rate preset follows the selected propellant (KNDX and
  KNSB use their own regime tables; a propellant without a law uses Custom
  with the catalogue a-n pair). A request that mixes one propellant with
  another propellant's regime table, or whose name and preset point to
  different catalogue records, is refused (`burn_rate_law_propellant_mismatch`,
  `propellant_identity_conflict`) instead of publishing a thrust curve for
  the wrong propellant. The default propellant is KNDX instead of APCP
  (the default motor now has no critical warning).
- **Thermochemistry source: "Catalogue record" or "My value".** In
  catalogue mode (the default) T_c, M, γ and c* are read-only, show the
  record's single-pressure value and are not sent; after the calculation
  each box shows the value the solver used (for example "1696.0 K … (NASA
  CEA at 40.0 bar)"). In "My value" mode the four boxes are sent and the
  run is declared `user_entered`. A rounded form value no longer moves the
  run off CEA.
- **Default geometry from one definition.** Outer diameter 100 mm, core
  48 mm (was 30 mm; port-to-throat area ratio 2.21 at the change), grain
  length 400 mm (was 500 mm; the initial mass flux of the KNDX default
  drops from 1435.9 to 1141.2 kg/m²s, below the 1400 warning limit), three
  grains. Default page motor (KNDX, BATES): average thrust 1893.43 N, peak
  2361.55 N, total impulse 5444.19 N·s, burn time 2.875 s, sea-level Isp
  124.12 s (3.0.0: APCP, 3236.30 N, 217.60 s). The tutorial-defaults motor:
  3089.80 → 1875.05 N.
- **Case and grain gates.** The case bore must be at least the grain
  diameter plus twice the liner and insulation; a case that does not fit is
  refused with the smallest diameter that fits (`grain_does_not_fit_case`).
  The old single-diameter form is accepted and declared (`case_bore`). A
  core not smaller than the grain (`core_too_large_for_grain`) and a port
  not larger than the throat (`port_smaller_than_throat`) are refused. An
  out-of-range or unreadable input is refused (`input_not_accepted`)
  instead of being answered with a built-in value. The motor outer diameter
  in the summary uses the same formula as CAD.
- **Sizing respects the port gate.** The design-point sizer and the BATES
  envelope treat port ⟷ throat as a constraint: the smallest BATES thrust
  of the envelope is 334.27 N instead of 287.50 N, and a 300 N target is
  refused by name (`warn.solid.bates_envelope_port`). A non-converged run
  keeps its diagnostics instead of being hidden behind a port refusal. The
  web-thickness band is one definition (0.1–2500 mm).
- **Uncertainty and Monte Carlo use the main design as their nominal.** The
  nominal was different from the main result (KNDX page Isp 115.77 s
  against 125.82 s; c* efficiency applied twice and the initial temperature
  lost). Now the nominal is bit-identical in all six measured cases; KNDX
  Monte Carlo success 53 % → 56 %. Monte Carlo runs on the example project.
- **Materials, grain types and inputs.**
  - Erosive coefficient and temperature coefficient: "Catalogue / My value".
    In catalogue mode no value is sent and the solver's value is shown after
    the calculation. The thermochemistry has a similar switch (below).
  - Grain count, gap and inhibitors are disabled for non-BATES grains.
    Wagon wheel: hole count, diameter and pitch circle (overlapping holes
    are refused). Finocyl: finned length fraction. Star, fin and slot
    limits and fractional counts are refused by name.
  - Nozzle (6) and case (15) material options come from the server; yield
    strength "From material" reads wall and burst checks from the same
    record. Published: aluminium, titanium and composite case wall 2.2 →
    2.0 mm; slotted default depth 25 → 20 mm (thrust 2074.9 → 2185.7 N).
  - Dry mass is the motor's dry mass (liner included, avionics excluded).
  - The help notes were written from measurements: initial temperature
    shifts the burn rate (thrust, burn time and Isp change); ambient
    temperature affects only thermal and structural results. The heat of
    combustion field is informational (no calculation reads it) and its
    unsourced 2500 default is removed.
- **Labels.** "Motor Length" is "Case Length (chamber)", next to a new
  "Total Motor Length". The throat is shown as machined and as effective
  (with Cd). "Vacuum expansion" is "Suggested vacuum nozzle ε (not this
  motor's nozzle)". The design table states the burn window (ignition to
  web burnout; mean thrust = I_t/t_b; tail-off after burnout not modelled).
  The progressive-regressive burn profile is named.
- **Solver.** The KNDX and KNSB burn-rate laws are piecewise fits that jump
  at their regime boundaries (KNDX: −1.8 % at 2.57 MPa). When the chamber
  equilibrium fell inside such a jump, the iteration oscillated and the
  example KNDX motor reported 9 of 228 steps as not converged. The solver
  now falls back to a bracketed root search; at a jump the pressure is held
  at the boundary with the burn rate that closes the mass balance, and such
  steps are counted and declared. The example now converges in every step
  (total impulse +0.018 %). Motors with a burn-rate exponent of 0.65–0.95
  reach their real root. A time step is no longer accepted on its first
  iteration with the previous step's port mass flux (KNSB example
  mass-balance residual 7.8e-5 → 2e-8).
- **Case temperature.** When the gas-side heat transfer fails or the burn
  is not solved, the case temperature is "not solved" with a named warning
  instead of silently returning the ambient temperature; the thermal margin
  and the vessel approval are then not evaluated.
- **Panels.** The thermal panel and the SAFETY tab use the case temperature
  the motor solved (example 313.6 K; the 1683.7 K bare-case critical is
  gone). Flow, vessel and connection panels use the solid propellant and
  the case material. The trajectory panel flies the solid thrust curve with
  the sea-level Isp, the nozzle exit area and the ambient pressure (BATES
  example: 422 → apogee 5677 m). Peak thrust and peak chamber pressure
  cards are shown.

### Liquid page

- **Input gates.** An input outside its band is refused by name
  (`input_not_accepted`, one band table for 49 inputs), as are fractional
  counts, an out-of-band chamber diameter and an unreadable feed pressure.
  A pressure-fed tank below the required pressure is refused
  (`pressure_fed_tank_below_required`); the required tank pressure has one
  definition (default fuel side 130.015 → 122.536 bar) and the 8 bar margin
  is a separate field. In a turbopump cycle the feed pressure is hidden and
  declared as not used; a turbopump cycle that does not close is refused
  (`turbopump_cycle_not_closed`). A pump efficiency outside its band is a
  422 refusal.
- **Form.** Help notes from the code, one density card, no stale properties
  after a fuel change, and eight chamber materials from the engine's own
  map (CuCrZr included).
- **Wall temperature: target and solved are separate.** The limit verdict
  uses only the solved wall temperature (MET / EXCEEDED / NOT_EVALUATED);
  the structural verdict uses the solved peak temperature and is withheld
  above melting. There is one coolant outlet temperature (from the march).
  The technical PDF has liquid thermal and injector sections.
- **Film cooling.** A film-cooled design has no regenerative jacket, and the
  film flow is deducted from the delivered Isp (5 % film → −1.48 %). Film
  cooling with 0 % film is refused by name.
- **Regenerative cooling model.** The fin (rib) model is used on the water
  and RP-1 path too, Dittus-Boelter carries the Sieder-Tate viscosity
  correction (NASA SP-125 Eq. 4-23), the RP-1 channel comes from the
  engine's cooling-system block (the unsourced 3.0/2.0 mm and 5 µm
  fallbacks are removed; 3 × 2 mm is an HRMA choice) and the chamber length
  enters the march. The feed budget names the jacket pressure drop (O/F
  2.6: 92.35 → 96.51 bar, same as the cycle panel).
- **Carbon deposit on the RP-1 hot wall.** The gas-side resistance of the
  carbon layer is modelled (NASA SP-125 Eq. 4-18, Fig. 4-25 and Example
  4-3) within the LOX/RP-1 envelope of NASA TP-2862 (O/F 1.77–3.32, Pc
  4.1–13.8 MPa); outside it the result is declared out of envelope and the
  numbers are unchanged; methane and hydrogen are not affected. Published
  numbers (Pc 70 bar, CuCrZr 1 mm): peak hot-wall temperature 1636 → 660 K,
  throat heat flux 35.3 → 6.6 MW/m², total heat load 2836 → 628 kW. The
  cooling panel shows the band (nominal SP-125; conservative end: a spalled
  deposit, SP-8087 §3.4.1).
- **Two-layer regenerative wall.** A regeneratively cooled chamber is a
  channelled liner (the chamber material; thickness = chamber wall
  thickness, 1 mm when empty) inside a structural closeout (default
  Inconel 718; sized by HRMA when empty). Each layer is checked on its own
  (NASA SP-125 Eq. 4-27 and 4-31 for the liner, hoop stress for the
  closeout). The single-layer comparison "CuCrZr 1 mm against a required
  8.07 mm" is gone. The manufacturing gate checks each layer. An unknown
  closeout material is refused with the accepted values.
- **RP-1 coking in two levels.** 728 K (NASA SP-8087) is the design limit
  and a critical verdict; 561 K is a warning only. Staying below 728 K does
  not mean the wall stays free of deposits. The RP-1 march uses the same
  gas property set as the main heat-transfer chain.
- **Injector.** The default is named "Unlike doublet (F-O impinging)" (the
  old "impinging" name resolves to it with an identical response), and a
  real like-on-like doublet is available. The pintle has one canonical
  geometry (33 radial holes and the annulus; the PDF table uses it). The
  separate injector panel uses the same path as the main design. The
  injector plate has a material and a Roark/ASME check.
- **Pintle chug verdict.** The verdict is computed with two atomisation
  scales (the annular gap as the declared nominal, and the radial hole
  diameter). When they disagree the verdict is "marginal" (sensitive to the
  atomisation scale) and the nominal growth rate is still shown; no
  unsourced percentage band is used (Pilch & Erdman 1987; Nicholls 1972;
  Szuch & Wenzel TN D-4564). The default pintle moves from unstable to
  marginal.
- **Results.** The altitude curve matches the cards. The "flow separates"
  message belongs to the throttle point and comes with a CFD agreement
  section. The turbopump speed choice and the specific speed Ns are on the
  card; the turbine warning names the back pressure; the flow schematic,
  feed card and a negative power margin are shown.
- **Panels.** The thermal panel stops by name when no burn time is given;
  the flow panel takes the ambient pressure and the propellant from the
  motor (422 → 200; hybrid propellants are no longer sent for a liquid
  engine); out-of-band gas fields in the panels are a named 422 instead of
  a server error.

### Charts and interface

- **Transient analysis on a time axis.** The axis runs from 0 to the later
  of the last solved instant and the burn time; the burn time is a dashed
  line with an end marker; thrust and chamber pressure are separate charts
  (they overlapped completely before). The blowdown panel follows the same
  rule.
- **Readable charts.** Minimum font sizes in the chart theme, three
  subplots for the hybrid thrust chart, separate bands for the solid
  dual-axis panels, and notes as hover text instead of rotated text. Of 68
  measured charts, 64 had a defect before and 18 after (8 of them are 3D
  scenes that cannot be measured, 6 are deliberate dimension labels). No
  published number changed.
- **Result cards no longer count up.** The cards printed intermediate
  numbers during a 700 ms animation and could stay at an intermediate value
  in a background tab (10 s later 274.4 s instead of 287.0 s). The final
  value is written at once.
- **Turkish screen.** Raw keys on the Turkish screen dropped from 166 to 78
  in the first round and from 82 to 42 in the second (the rest are formula
  symbols, the version, WebGL and a declaration code); English sentences
  from 23 to 13, then from 14 to 0. After switching the language without
  reloading, no text of the other language remains (hybrid, solid and
  liquid measured 0). Text overlaps measured 0.
- **Layout.** The top-bar title no longer overlaps the menu (2–482 px
  before, 0 in 96 measurements). The OpenRocket side tab no longer covers
  the right edge of inputs. The Design Summary no longer overflows (38 px
  → 0). Idle 3D scenes no longer redraw (solid: 1200 frames in 10 s → 0).
- **Formulas page.** The Isp expression had √γ in the denominator (C_F
  1.370 instead of 1.6445 at γ = 1.2, p_e/p_c = 0.01); it now matches
  Sutton & Biblarz Eq. 3-30. c* is defined as c* = p_c·A_t/ṁ. Sections 1.1
  and 1.2 cite Sutton's equation numbers.

### Design with AI

- **One "Design with AI" panel on the three designer pages**, usable before
  the calculation. HRMA calls no AI service: you write your design goal,
  copy the context into the assistant you use, and paste its reply back.
- The context is written in the interface language and carries the whole
  form (hybrid 81, solid 94, liquid 97 fields; before 7 / 9 / 8): label,
  value, unit, options, accepted range, source, the solver's "not used"
  declaration, server default, plus the design goal (saved with the
  project), headline numbers, warnings, withheld verdicts and the CEA
  block.
- The assistant's suggestion block (`hrma-oneri`) is treated as untrusted
  input. Only the page's own fields are accepted, with finite numbers,
  option values or true/false. Unit mismatches, out-of-range values, the
  wrong motor type or version, invalid JSON and more than 8 changes are
  refused by name, and the rationale is shown as plain text. A before/after
  table offers "Apply" and "Apply and calculate"; a continuation package
  reports what changed.

### Flight vehicle and Launch Site

- **A saved project flies the page's motor.** Flying a saved project runs
  the same calculation endpoint as the page (in the three examples the
  project vehicle is bit-identical to the vehicle of the last calculation).
  Before, the vehicle rebuilt the motor with its own fallbacks (solid
  example inert mass 4.554 kg instead of 3.090 kg).
- Hidden fallback numbers in the Launch Site and the three trajectory panels
  are removed (named refusal or declared default). A trajectory from a
  stale form is refused by name.
- The vehicle body is at least as wide as the nozzle exit (liquid example
  0.15 m body with a 189.6 mm nozzle → 0.1896 m); the body and motor
  envelope come from one function.
- The liquid trajectory panel uses the exit area and the masses of the
  motor; the solid one its own thrust curve (see the solid page).
- Launch Site: the "vehicle unstable — playback disabled" message is no
  longer erased in the same frame, the status line sits under "Fly from this
  site", disabled buttons look disabled, the dry-mass basis is a separate
  section, and the notes box no longer covers the flight summary.

### Projects and examples

- **Older projects open.** Unchanged copies of the shipped examples are
  updated once per version (a changed copy is never touched; a deleted one
  does not come back). A solid project saved before 3.0.5 whose "case
  diameter" meant the grain diameter is migrated with a named load warning,
  and the case is derived. A solid project with a typed yield strength
  keeps it in "My value" mode.
- **Project names may contain Turkish letters** (ç ğ ı İ ö ş ü and
  capitals). A refused name names the character.
- The project list says which version computed a summary ("computed with
  v3.0.0" or "computed with an older version"), shows the save date and the
  Isp basis, and keeps an unsaved last calculation separate.
- **The three examples were regenerated** with the request body the pages
  actually send, stamped 3.0.5, and their descriptions are generated from
  their inputs. Hybrid at O/F 6.0 (critical warnings 1 → 0, Isp 209.755 s);
  solid with every field the page sends (the flight vehicle equals the
  page's motor); liquid with the two-layer wall, a 1.0 mm CuCrZr liner, O/F
  2.0, 50 bar and a 30 s burn (critical warnings 4 → 0, sea-level / vacuum
  Isp 257.114 / 301.099 s).

### CAD and exports

- **The pintle is drawn as it is designed.** STEP, STL, the 3D view, the
  technical drawing and the PDF show the post, the tip and the real radial
  holes (and the drilled annulus plate when it is published). A pintle
  without a canonical geometry is refused by name; the tangential mode is
  refused by name. The liquid pintle is drawn too.
- **One nozzle source for STEP and STL.** The 3.06 % volume difference came
  from the default volume reader of the CAD kernel (+2.50 %) and the 32
  sections of the STL (−0.64 %); both are drawn from the same wall profile,
  and the check reads the volume with an adaptive integral (1 % tolerance
  unchanged).
- **Hybrid nozzle wall from one rule with the nozzle's own material.** The
  example hybrid exported nothing (five exports refused with
  `sf_wall_mismatch`); now all five return 200. Nozzle wall 7.18 →
  21.55 mm, dry mass 11.20 → 11.98 kg; 1.5·Pc and the stress concentration
  factor are declared as HRMA choices.
- The assembly and DXF nozzle come from one source; the drilled plate is
  placed the same way in STEP and STL; the two-layer liquid wall is two
  bodies with two materials in STEP and STL (the channels are declared as
  not drawn); the total length has one definition (summary = section = 3D =
  STEP); the pintle plate thickness and mass are published.
- **Manufacturing gates.** `/api/generate-complete-package` with CAD
  enabled passes the same gates, in the same order and with the same named
  refusals, as the STL package (before, a safety factor below 1, a star
  grain or a broken throat blend produced files). The safety gate also
  reads the model-validity flag of the structural block (liquid chamber,
  solid case). A tank flat head drawn with a safety factor below 1 is
  refused (Roark Table 11.2 case 10a). The tank STEP label no longer
  carries raw client text.

### Reports and verdicts

- **One structural verdict.** The design summary and the SAFETY tab read
  the same verdict function, so the examples no longer show "do not
  proceed" on one screen and a pass on another; there is no 1000 N default.
  The failure-mode list shows a consequence severity, not a verdict.
- **PDF safety section from the motor.** The shell mass uses the chamber
  length the motor published instead of an assumed L/D = 5 (hybrid example
  4.768 → 10.987 kg); without thrust the section is not evaluated instead of
  using 1000 N (solid peak thrust: restraint force 4000 → 15 561 N).
- The solid PDF has a thermochemistry section in all three report types;
  the liquid PDF thermal table shows the two-layer wall.
- Motor scene: the time-varying flame flicker and the unsourced first shock
  diamond are removed (no fake animation).

### Security and stability

- Malformed or out-of-band panel and export inputs are answered with a named
  400/422 instead of a server error (for example panel gas fields, which
  returned 500).
- A new end-to-end acceptance test (65 API nodes and 25 browser nodes)
  calculates the three examples with the request bodies the pages really
  send, and checks every panel and export.
- Nightly CI fix.

### Documentation

- README and the validation status state the measured CEA agreement
  instead of an unsupported "≤1.5 % for all pairs", say that the liquid CEA
  comparison is not an independent check, and correct the injector element
  and material counts, the test count, the uncertainty wording (a P5–P95
  spread, not a credible interval), the random seed, the STL closure claim
  and the formal-proof counts.
- The user guides (English and Turkish) describe 3.0.5. HRMA is described
  as a preliminary-design and analysis tool in the guides, the README, the
  hybrid safety warning and the PDF report; the guides no longer point the
  reader to other software (physical testing is still required) and describe
  the basis of every result: user input, a stated source or the model's own
  solution; a missing input is named, a default is reported with its source.

### Final corrections (28 October)

- **Solid grain support.** New input "Grain Support": case-bonded (default,
  results unchanged) or cartridge-loaded (cast in a mold or liner and
  inserted, NASA SP-8073). A cartridge-loaded grain carries no case-restrained
  cure-shrinkage strain; its pressure strain is computed with the case
  supporting the grain (upper bound). The solid example is cartridge-loaded:
  bore strain 2.209 % → 0.376 %, strain safety factor 0.906 → 5.32, the
  "grain strain exceeds capability" warning is gone; thrust, Isp, impulse and
  burn time are unchanged.
- **Projects keep every field.** Opening a saved project no longer clears
  fields that depend on a selector: hybrid hole diameters, element pairs,
  impingement angle, annular gap, coaxial flow fraction, fuel density and
  impulse time; liquid fuel boiling point and heat capacity; a typed
  oxidizer density and viscosity. A save → open → calculate check covers the
  three motor pages.
- **Exports.** The liquid package `.eng` no longer fails; the package and the
  `.eng` button use one builder, and the propellant and dry masses in the
  file equal the result (liquid loaded mass 297.451 → 376.099 kg, solid
  package 2.407 → 6.141 kg).
- **Hybrid injector without a plate thickness.** Plate thickness and L/D are
  not published (null) and the injector figure no longer prints "3.0 mm" or
  an L/D for them.
- **Launch Site.** The vehicle mass that includes tanks and reserve
  propellant is labelled "Flying inert mass".
- **SAFETY tab.** The risk matrix shows band names, acceptance sentences and
  axes in the interface language (no raw `risk_matrix.acceptance.*` keys).
- **Trajectory profile.** The range axis of a vertical flight no longer
  shows SI prefixes ("0.2f"); the view is centred on zero.
- **Help notes.** Three fields gain their note (hybrid "Calculate
  trajectory", hybrid manual chamber length, Launch Site time); the liquid
  fuel density is marked optional.
- **Wording.** The user guides, README and release notes describe the basis
  of every result in technical terms.
- **Feed panel.** The slosh, pressurant and water-hammer tabs start empty and
  are filled only from the motor's own result (liquid tank pressure from the
  pump NPSH sizing, 3.647 bar, instead of the chamber pressure; water hammer on
  the motor's own oxidizer line; hybrid N2O line and injector feed pressure).
  An optional field left empty uses the module default and lists it in
  `defaults_applied`; a required field left empty is refused by name. The
  liquid slosh tab uses the motor's tank slosh block (f1 identical).
- **Nozzle flow panel.** The quasi-1D solution is labelled "ideal" and the
  motor's delivered thrust, mass flow, c* and C_F are shown beside it (hybrid
  example 3000 N, 1.458 kg/s).
- **Stability panel.** No overlapping text at 1280/1440 px; verdict, scope and
  scale badges in the interface language.
- **Uncertainty.** The 3000-sample level is named "Extended" (was
  "High-Fidelity"); panel messages and help notes use neutral technical
  wording throughout.
- **Liquid liner temperature is solved.** When the regenerative station march
  does not run, the liner temperature is solved at the throat with a 1D series
  circuit (Bartz gas side, conduction, Dittus-Boelter with the Sieder-Tate
  correction and fin effect) instead of being back-computed from an assumed
  hot wall (that path could publish a negative absolute temperature). For a
  coolant without property tables the verdict is withheld with the numbers.
  The liquid example is unchanged.
- **Liquid thermal panel** uses the liner material and thickness of a two-layer
  wall (example: CuCrZr 1.0 mm, limits 773 / 1349 K instead of the Inconel
  718 values).
- **Liquid structural FEA gives a verdict.** The FEA bridge solves the
  structural outer shell with its own material and temperature; the liner is
  judged by the motor's layer model. Liquid example: verdict given, minimum
  safety factor 1.925 (before: withheld for every regenerative case). A full
  two-material thermo-elastic mesh is planned.
- **Liquid total impulse** is published (thrust × burn time; example
  750 000 N·s); the PDF table, the safety section and the OpenRocket summary
  read the same number.
- **Solid ambient temperature** has one accepted range, 180-340 K (form,
  help note, value gate and motor); a value between 180 and 200 K was accepted
  by the form and the gate but silently replaced by 298 K in the motor.
- **Solid vessel verdict.** When the case temperature is not solved and the
  vessel approval is withheld, its basis sentence no longer claims an
  evaluation of the case wall.
- **SAFETY tab** shows the basis of the facility hazard level.

### Known limitations

- Two-layer regenerative wall: low-cycle fatigue, creep, liner ⟷ closeout
  thermal mismatch, bond strength and buckling are not modelled and are
  named in the response; the throat meridional check is not repeated for
  the closeout; the preburner ladder of a staged cycle is not in the jacket
  pressure budget. CAD draws the two layers but not the cooling channels.
- The carbon-deposit resistance applies to LOX/RP-1 inside the NASA TP-2862
  envelope only; outside it the result is declared out of envelope.
- In your-tank-pressure mode, regulator lock-up and thermal excursion are
  not modelled, and the tank structural mass is not computed.
- The CEA comparison shows no number for solid propellants without an exact
  composition; the black-powder card is low confidence. The sea-level Isp
  of a separated liquid nozzle is RocketCEA's estimate and has no CEA
  counterpart.
- The pintle's tangential mode is refused in CAD.
- Coaxial (single-fluid) hybrid element: atomisation is not modelled, and no
  atomisation number is published.

## 3.0.5 — Türkçe

*Yayın tarihi: 2026-10-28.*

HRMA 3.0.5, 3.0.0'dan sonraki düzeltme sürümüdür. "3.0.1" adıyla
hazırlanan çalışma bu sürümle çıkar; ayrı bir 3.0.1 hiç yayımlanmadı. Sürüm
3.0.0'dan sonra bulunanları düzeltir: ekibin test mühendisinin bulguları,
makale ölçümleri (20 Ekim), katı ve sıvı sayfalarının denetimi (22 Ekim),
arayüzün baştan sona kullanıcı testi (26 Ekim) ve örneklerin, panellerin ve
dışa aktarımların baştan sona kabul testi (27 Ekim). Bu sürümün kuralı:
ekrandaki bir sayı ya doğrudur ya da gerekçesiyle verilmez; kabul aralığı
dışındaki bir girdi kırpılmaz ya da değiştirilmez, adıyla reddedilir.

### Girdiler, retler ve açıklamalar (bütün sayfalar)

- **Her girdinin yanında açıklama var.** Alanın yanındaki "?" arayüz
  dilinde bir not açar: alanın ne olduğu ve birimi, hesapta neyi
  değiştirdiği (ya da yalnız bilgi amaçlı olduğu), boş bırakılırsa ne
  olduğu ve kodda tanımlı kabul aralığı. Not fareyle, klavyeyle (Enter ya
  da Boşluk) ya da dokunarak açılır, Esc ile kapanır ve ekran okuyucular
  için alanına bağlıdır. Açıklamasız alan: ilk turda hibrit 96, katı 83,
  sıvı 115 → 0; ikinci tur 118 açıklama ekledi ve altı sayfada bütün
  durumlarda 0 ölçüldü.
- **Ret nedenini söyler.** Reddedilen hesap (HTTP 422) arayüzde yalnız hata
  kodunu değil sunucunun açıklamasını gösterir. İleti alanı ekrandaki
  etiketiyle anar; makine kodu ipucu balonunda kalır.
- **Boş alan gizli sayı göndermez.** Sıvı sayfası: boş bırakıldığında ön
  dolu bir sayı gönderen 45 alan artık göndermiyor; çözücünün hiç okumadığı
  26 girdi kaldırıldı. Katı sayfası: parametre toplayıcıdaki 55 gizli ikame
  kaldırıldı. Hibrit sayfası: gizli 1000 / 10 / 10000 ikameleri kaldırıldı.
  Fırlatma Sahası ve üç yörünge paneli: gizli yedek sayılar kaldırıldı;
  istek adıyla reddedilir ya da varsayılan beyan edilir.

### NASA CEA karşılaştırması ve termokimya

- **"NASA CEA Offline / NIST WebBook Offline" rozetleri kalktı.** Rozetler
  hiçbir koşulda bağlantı gösteremezdi: CEA denetimi yerel bir tabloyu
  okuyordu (ağ isteği yok), NIST ayrıştırıcısı ise NIST'in gerçek
  sayfasıyla eşleşmiyordu. İkisi de her bilgisayarda "Offline" yazıyordu ve
  hiçbiri hesaba sayı vermiyordu. Rozetler ve sayfa açılışındaki yoklama
  hibrit, katı ve sıvı sayfalarından söküldü. Her panel artık hesabın
  gerçekten kullandığı kaynağı yazar (oksitleyici: CoolProp/REFPROP; yakıt:
  HRMA kataloğu ve regresyon yasasının atfı; termokimya: Cantera ve
  gerçekten kullanılan mekanizma). `/api/database-status` "bağlandı /
  bağlanamadı" ile "veri okunabildi mi" bilgisini ayrı verir; CEA'nın
  bağlantı durumu yoktur.
- **Üç sayfada da sonuçların sonunda NASA CEA karşılaştırması.** RocketCEA
  (NASA CEA) koşumun tasarım noktasında çalıştırılır (aynı oda basıncı, O/F
  ve genişleme oranı, HRMA'nın kendi itici tanımları).
  - Hibrit: c*, T_c, γ, M, p_e, C_F ve ideal vakum Isp, HRMA ⟷ CEA ⟷ fark;
    teslim c* ayrı satırdadır. Örnek N₂O/HTPB: Δc* +%0,02, ΔT_c +%0,06.
    Blok, hibritteki H₂O₂'nin %100 saf olduğunu yazar.
  - Katı: bileşimi bilinen katalog iticilerinde (APCP, KNDX, KNSB, KNSU)
    katalog değerleri ve ideal lüle, motorun kendi basıncında CEA ile yan
    yana; satırlar panelin kendi etiketleriyle, çalışma noktası satırıyla.
    Bileşimi kesin olmayan iticilerde blok nedenini söyler, sayı göstermez.
  - Sıvı: CEA'nın ideal değerleri HRMA'nın teslim değerleriyle yan yana;
    her farkın hangi verimle açıklandığı yazar.
  - Karşılaştırma hiçbir tasarım sayısını değiştirmez. Bu bir kod
    doğrulamasıdır (aynı girdi iki kodda), test ateşlemelerine karşı
    geçerleme değildir; blok bunu yazar. PDF raporunda ve metin dışa
    aktarımında da vardır.
- **Ölçülen uyum.** CEA2 (RocketCEA 1.2.1) ve resmî NASA CEA v3 (3.3.4) ile
  bir ızgara koşuldu; iki referans birbirinden en çok %0,001 ayrışır.
  Hibrit: 648 çalışma noktası, karşılaştırılan 4536 satırın 4532'si %0,5
  içinde (T_c %0,12, c* %0,04 içinde). Sıvı: termokimya satırlarının
  1559'u da eşleşiyor; kalan 121 satır ayrılmış lülenin deniz seviyesi
  Isp'sidir: orada HRMA RocketCEA'nın ayrılma kestirimini gösterir, CEA'nın
  karşılaştırılacak sayısı yoktur. Katı: aşağıdaki değişiklikten önce 224
  satırın 119'u, sonra 221'i. Hibrit ve sıvı termokimyasında kod, birim ya
  da oluşum entalpisi hatası bulunmadı.
- **Katı termokimyası motorun kendi oda basıncında.** T_c, c*, γ, M ve lüle
  (optimum ε, C_F, p_e, T_e, M_e) artık motorun oda basıncında kayan
  dengeyle NASA CEA'dan gelir: APCP, HTPB/AP/Al, KNDX, KNSB, KNSU, şeker,
  alüminyumsuz AP/HTPB (nominal AP85/HTPB15) ve kara barut (grafit kartı,
  düşük güven). Önceden her motor kataloğun tek basıncını (yaklaşık 69 bar)
  kullanıyordu. Yanıt kaynağı adıyla yazar (`nasa_cea_at_pc`,
  `catalogue_single_pressure` ya da `user_entered`); sessiz yedek yok.
  Yayımlanan sayılar değişir; örneğin KNDX örneğinde T_c −%1,00, ε +%1,21,
  deniz seviyesi Isp −%0,12; 40 bar'da APCP deniz seviyesi Isp −%0,62. Kara
  barutun 945,3 m/s'lik c*'ı (CEA idealinin %20 üstü) kaldırıldı. Katı c*
  tutarlılık denetimi artık teorik c* ile karşılaştırır; %95 yanma verimi
  artık "açıklanamayan eksik" diye raporlanmaz. Sıvı statik yedek tablo
  (yalnız CEA çağrısı düşerse kullanılır) c*, T_c, M ve γ'yı CEA2'den alır.
- **Yakıtça zengin hibrit termokimyası:** dengede yoğun faz yoktu; yakıtça
  zengin tarafta (N₂O/HTPB'de O/F ≈ 3,2'nin altı) katı grafit olarak
  çökmesi gereken karbon gazda kalıyordu. O/F 2 ve 20 bar'da oda sıcaklığı,
  c* ve vakum Isp NASA CEA'nın %11,5, %6,7 ve %5,0 altındaydı. Katı karbon
  C(gr) artık gazın karbonca aşırı doymuş olduğu her lüle istasyonunda
  dengeye katılır; etkilenen 29 ölçüm noktası CEA ile %0,05 içinde
  uyuşuyor, aşırı doymamış durumlar değişmedi. Yakıtça zengin tasarımların
  hesabı daha uzun sürer; yanma süresi eğrilerinin arkasındaki c*(O/F)
  tablosu dengeden yalnız c* ister, bu sayede O/F 2,5'teki 1 kN örnek
  tasarım 1,0 s'de kalır (sonuçlar iki durumda da bit-aynı). Ölçülen hibrit
  ateşlemeleriyle korelasyon buna göre kaydı (hibrit Isp sapması +%5,4 →
  +%5,9; bkz. VALIDATION_STATUS). Yüksek doğruluklu sonlu hız kinetiği
  seçeneği yalnız gaz fazını modeller; katı karbon varken gerekçesini
  söyleyerek devreden çıkar ve mühendislik korelasyonunu kullanır.
- **Sıvı itici veri rozeti:** önbellek ya da saklanan kayıt için artık
  "Real-time Data" demiyor. Kullanılmayan bir önbelleği anlatan "Using
  cached data" ve "Connection failed" metinlerinin yerine ne olduğu yazılır:
  hâl çözümlü değer yok ya da özellikler alınamadı, alanlar değiştirilmedi.
  "Offline store" etiketi "Stored copy" oldu.

### Hibrit sayfası

- **Yanma verimi bir girdi.** c* veriminin N₂O/HTPB varsayılanı 0,89'dur: HRMA'nın
  doğrulama kayıtlarındaki 26 ölçülmüş ateşlemenin ortancası (Heydari 2017,
  Tablo 2 ve 4-6; Scaramuzzino/Carmicino 2013, Ek A1/A2). Ölçülmüş verimi
  olmayan çiftler 1,00 kullanır ve başlık "İDEAL c* — c* (yanma) verimi
  uygulanmadı" der. Yayımlanan sayılar değişir; 3 kN örnek motorda c* 1596,6 → 1420,9
  m/s, Isp 235,9 → 210,1 s, itici 12,95 → 14,54 kg; boğaz değişmez
  (A_t = F/(C_F·Pc)). Belirsizlik koşusu nominalinde aynı verimi kullanır
  (ortalama kayması −%7,17 → −%0,13); verim saçılımı aynı 26 kaydın
  saçılımıdır (σ 0,03 → 0,0574, 0,77-0,99 aralığında kesilir).
- **Yanma odası cidarı üç bölge.** Yakıt bloğunun altındaki cidar yanma
  boyunca korunur (kasa 293,15 K, "HRMA seçimi" olarak beyanlı); ön ve son
  yanma odası astar ister, astarı HRMA boyutlandırır (örnekte 2,39 mm).
  Koşullar sağlanmazsa eski kritik yol aynen kullanılır. Bölgeler
  korunuyorsa yapısal zincir beyanlı kasa sıcaklığını kullanır (yorulma
  KRİTİK → GÜVENLİ, boyutlandırılan cidar 16,85 → 4,29 mm). Örnek hibritte
  kritik uyarı 43 → 7; kalan lüle kritiği O/F 7'ye aittir (O/F ≤ 6,5'te
  oluşmaz). PDF ısıl bölümü ve analiz güvertesi üç bölgeyi gösterir.
- **Pintle enjektör yeniden kuruldu.**
  - Tek kanonik geometri. Sonuç tablosu, kesit çizimi, motor özeti ve PDF
    raporu artık aynı delikleri gösterir. Önceden tek yanıtta üç farklı
    pintle vardı; sabit varsayılanlarla çizilen uçta 0,10 mm'lik 437 delik
    ve 0,05 mm boşluk çıkıyordu.
  - Boş bırakılan pintle çapı akıştan boyutlandırılır; 25/50 mm sabit
    varsayılanlar kaldırıldı. Gövde dış çapı verilmedikçe boyutlandırılmaz
    (yapısal ve yerleşim girdisi ister).
  - Yeni isteğe bağlı girdiler: uç (ikincil) delik sayısı ve çapı, anülüs
    boşluğu, skip distance, teğet açı. Tasarım basınç düşümünde oksitleyici
    debisini veremeyen geometri sayılarıyla reddedilir.
  - Her girdi hangi ölçü olduğunu yazar. İkincil delikler varsayılan olarak
    radyaldir. Sprey açısı girdi değil sonuçtur.
  - Sayısal boyutlandırma kuralları "HRMA seçimi" olarak etiketlendi;
    Dressler & Bauer (AIAA 2000-3871) bunları vermiyor.
- **Diğer enjektör tipleri (duş başlığı, çarpışmalı, swirl, koaksiyel).**
  - Enjektör tablosu ve ayrı enjektör paneli artık enjektör devresinin
    kendi geometrisini gösterir. Önceden tek yanıtta iki enjektör vardı:
    çarpışmalıda ekranda 4 × Ø1,54 mm, devrede 3 × Ø2,11 mm; swirl'de 1
    eleman ⟷ 7.
  - Çarpışmalı elemanlar çift delik sayılı benzer-akışkan doublet'tir.
    Varsayılan plan, aynı alanla 3 × Ø2,11 mm yerine 4 × Ø1,83 mm.
  - Kaldırılanlar: hibritte anlamı olmayan alanlar (yakıt/oksitleyici
    momentum oranı, triplet/quadlet desenleri, "yakıt direği") ve ön dolu
    örnek sayılar. Boş alan çözücünün boyutlandırması demektir ve beyan
    edilir.
  - Ayrı enjektör tasarım paneli ana tasarımı izler; hesaptan sonra devrenin
    girdileriyle kendini doldurur.
  - Kaynaksız hız ve L/D bantları "optimal" değil "HRMA buluşsal eşiği"
    olarak etiketlendi.
  - Koaksiyel eleman enjektör devresinde tek akışkanlı eleman olarak
    çözülür; kendinden basınçlı N₂O plakası artık beslemeyle tutarlı basınç
    düşümünü kullanır.
- **Yanma sonu port artık kamara cidarına ulaşıyor.** Kamara çapı
  verilmediğinde tane dış çapı, son port çapı artı iki kat isteğe bağlı
  artık ettir (varsayılan 0, idealizasyon olarak beyanlı). Eski kaynaksız
  "kamara = 1,5 × son port" kuralı varsayılan tasarımda yüklenen yakıtın
  %72'sini yanmadan bırakıyordu.
  - Çok portlu tanede tek halka dizilimi kullanılır.
  - Girdiğiniz kamara çapı korunur. Yanmayan yakıt kesri raporlanır; son
    portların sığmadığı kamara, sığan en küçük çapla birlikte reddedilir.
  - Bu, varsayılan hibrit sayılarını değiştirir: daha küçük ve daha kısa
    kamara, Isp −%0,01…−%0,28 (gerçekleşen L* düşer), daha yüksek enjektör
    plakası emniyet katsayısı (plaka kamara çapını kaplar).
  - Geçici çözücü ve blowdown eğrisi aynı tane zarfını kullanır. Önceden
    portu hâlâ 0,8 × kamara çapında durduruyorlardı; bu yüzden 1 kN, 10
    s'lik motorun danışma blowdown eğrisi 2,75 s'de bitiyor, tankta 3,1 kg
    N₂O kalıyordu (toplam impuls 2621 N·s). Eğri artık 10,15 s'de
    oksitleyici bitimine kadar gider (8916 N·s). Dört portta portlar
    birbirine değdikleri yerde durur; eskiden son port çapının 1,93 katına
    kadar büyüyebiliyordu. Başlık itki, Isp ve kamara basıncı değişmedi.
- **Yanma sonunda sıçramayan blowdown eğrisi.** Oda basıncı ⟷ oksitleyici
  debisi sabit nokta döngüsü yanma sonuna doğru ıraksıyordu; kök artık
  parantezli (Brent) aramayla bulunur. Örnek: 9,30 s / 24 516 N·s → 10,45 s
  / 26 840 N·s; itki tekdüze iner.
- **Hesaptan önce malzeme paneli.** Yanma odası, enjektör ve nozul
  malzemeleri görünür bir panelden seçilir. Seçenekler motorun
  modelleyebildiği bütün malzemelerdir (16 / 17 / 7); hesabın okuduğu
  özellikler ve kaynakları gösterilir. Bilinmeyen malzeme adı sessizce
  değiştirilmez, reddedilir.
- **Tank basıncını kullanıcı belirleyebilir.** "Tank basıncı kaynağı":
  kendi basınçlı (tank sıcaklığında N₂O doyma basıncı), tasarım basınç
  düşümü (LOX/H₂O₂ varsayılanı) ya da sizin tank basıncınız. Girdiğiniz
  tank basıncı enjektör devresine girer (basınç düşümü = tank − oda).
  - Reddedilenler: oda basıncını aşmayan tank basıncı ve N₂O'da o
    sıcaklıktaki doyma basıncının altındaki tank basıncı. Üç ret cümlesi
    Türkçedir, sayılar yerel ondalık biçimiyle.
  - Kullanıcı tank basıncı kipinde tank kabı MEOP = sizin tank basıncınızla
    boyutlandırılır, çalkalanma modeli o basınç ve sıcaklıktaki sıvı
    yoğunluğunu kullanır (örnek: 60 bar N₂O'da gereken cidar 1,916 mm).
    Geçici analiz ucu bu kiple birlikte blowdown isteğini adıyla reddeder.
  - Takviyeli kipte kendinden basınçlı boşalma eğrisi yayımlanmaz
    (basınçlandırıcı genleşmesi ve çözünmesi modellenmiyor).
- **Form ve paneller.**
  - Toplam impuls kipi I = F·t_b hesaplar; itki ya da yanma süresi olmadan
    yalnız impuls adıyla reddedilir.
  - Yeniden açılan projede kayıtta olmayan seçiciler sayfa varsayılanına
    döner. N₂O → LOX geçişinde bayat değer silinir ve bant hatası söylenir;
    parametrik LOX koşusu artık düşmüyor (oksitleyici motora
    geçmiyordu) ve tarama bitiş noktasını da içerir.
  - ABS ya da PLA seçilince yakıt yoğunluğu 1040 ya da 1250 kg/m³
    dolduruluyordu; kaynaklı katalog 1050 ve 1240 diyor (tane %0,95 uzun ya
    da %0,81 kısa çıkıyordu). Form artık katalog değerlerini kullanır.
  - Geçici analiz paneli yalnız 14 form alanı gönderiyordu; bu yüzden 4
    portlu bir tasarım tek portlu motor olarak çözülüyordu (son port 32,8 mm
    yerine 53,7 mm). Ana hesaptan sonra panel artık o hesabın motorunu
    koşar; uç artık eti okur.
  - Isıl panel gaz girdilerini (c*, γ, M, boğaz, ışınım) motordan alır.
  - O/F, IAC/FAC, N₂O viskozitesi ve toplam kütle akısı için yeni
    açıklamalar; "Tasarım O/F'si" etiketi; basınç düşümü cümlesi besleme
    tipini izler; 6-DOF paneli koştuğu motoru adıyla yazar; yörünge paneli
    bayat form için uyarır.
  - Regüleli N₂O kipinde tank rozeti "kullanıldı" der.
- **Doğrulama:** "port kamarayı aşıyor" kritik uyarısı yalnız gerçek
  delinmede verilir; kaynaksız 0,8 × kamara kuralı her varsayılan tasarımı
  işaretliyordu. Enjektör ΔP/Pc bandı NASA SP-8089 yerine Sutton & Biblarz
  9. baskı Böl. 8 ve NASA SP-194 Böl. 5-6'yı gösterir.

### Katı sayfası

- **Termal FEA paneli yeniden çalışıyor ve nozulu kendi malzemesiyle
  ağlıyor.** Bu sürümün nozul malzemesi değişikliğinden beri panelin cidar
  profili hâlâ kasa malzemesini okuyordu, FEA ağı ise nozul malzemesini
  kullanıyordu; katı (ve hibritin API yolu) termal FEA zinciri
  `axial_profile_material_mismatch` ile reddediliyordu. İkisi artık aynı
  alanı okuyor. Sayılar 3.0.0'a göre değişir; 3.0.0 grafit ya da tungsten
  nozulu çelikle ağlayıp çeliğin 1773 K erime noktasına göre
  değerlendiriyordu. Varsayılan grafit nozulun tepesi artık kendi 3300 K
  izin sıcaklığına karşı 3302,96 K (tungsten: 2473 K'ye karşı 3088,26 K).
  Sıvı ve hibrit panel sonuçları değişmedi.
- **Boğaz ve çıkış çapı çözücü çıktısıdır.** İki alan da artık genişleme
  oranı gibi salt-okunur: çözücü boğazı tanenin tasarım oda basıncındaki
  kütle debisinden (A_t = ρ_p·A_b·r(Pc)·c*/Pc, çizilen boğaz A_t/Cd),
  çıkışı tasarım ortam basıncındaki optimum genişleme oranından
  (A_e = ε·A_t) boyutlandırır. Bu alanlara yazılan değer hiç okunmuyordu;
  alan artık değeri kabul etmek yerine bunu söylüyor.
- **Hiçbir hesabın okumadığı alanlar bunu söylüyor.** Ateşleme gecikmesi,
  yıldız fileto yarıçapı ve altı statik test düzeneği alanının (kalibrasyon
  katsayısı, kayıt süresi, filtre kesim frekansı, yük hücresi kapasitesi,
  basınç algılayıcı aralığı, örnekleme hızı) ipuçları hiçbir motor hesabının
  onları okumadığını, çözücünün kendi `unwired_inputs` beyanıyla aynı
  biçimde söylüyor.
- **Yakıt seçici ve varsayılan yakıt KNDX.** Sayfada seçenekleri sunucunun
  kataloğundan gelen açık bir yakıt seçici var. Yanma hızı hazır ayarı
  seçili yakıtı izler (KNDX ve KNSB kendi rejim tablolarını kullanır; yasası
  olmayan yakıt katalog a-n çiftiyle "Özel" kullanır). Bir yakıtı başka
  yakıtın rejim tablosuyla karıştıran ya da adı ile hazır ayarı farklı
  katalog kayıtlarına inen istek, yanlış yakıtın itki eğrisini yayımlamak
  yerine reddedilir (`burn_rate_law_propellant_mismatch`,
  `propellant_identity_conflict`). Varsayılan yakıt APCP yerine KNDX'tir
  (varsayılan motor artık kritik uyarı vermiyor).
- **Termokimya kaynağı: "Katalog kaydı" ya da "Benim değerim".** Katalog
  kipinde (varsayılan) T_c, M, γ ve c* salt okurdur, kaydın tek basınçlı
  değerini gösterir ve gönderilmez; hesaptan sonra her kutunun altında
  çözücünün kullandığı değer yazar (örneğin "1696,0 K … (40,0 bar'da NASA
  CEA)"). "Benim değerim" kipinde dört kutu gönderilir ve koşu
  `user_entered` diye beyan edilir. Yuvarlanmış bir form değeri koşuyu
  artık CEA'dan düşürmez.
- **Varsayılan geometri tek tanımdan.** Dış çap 100 mm, çekirdek 48 mm
  (önce 30 mm; değişiklik anında port/boğaz alan oranı 2,21), tane boyu
  400 mm (önce 500 mm; KNDX varsayılanının ilk kütle akısı 1435,9'dan
  1141,2 kg/m²s'ye, 1400'lük uyarı sınırının altına iner), üç tane.
  Varsayılan sayfa motoru (KNDX, BATES): ortalama itki 1893,43 N, tepe 2361,55 N, toplam
  impuls 5444,19 N·s, yanma süresi 2,875 s, deniz seviyesi Isp 124,12 s
  (3.0.0: APCP, 3236,30 N, 217,60 s). Öğretici varsayılanlı motor: 3089,80
  → 1875,05 N.
- **Kasa ve tane kapıları.** Kasa iç çapı en az tane çapı artı iki kat
  astar ve yalıtım olmalı; sığmayan kasa, sığan en küçük çapla birlikte
  reddedilir (`grain_does_not_fit_case`). Eski tek çaplı biçim kabul edilir
  ve beyan edilir (`case_bore`). Taneden küçük olmayan çekirdek
  (`core_too_large_for_grain`) ve boğazdan büyük olmayan port
  (`port_smaller_than_throat`) reddedilir. Aralık dışı ya da okunamayan
  girdi, yerleşik bir değerle yanıtlanmak yerine reddedilir
  (`input_not_accepted`). Özetteki motor dış çapı CAD ile aynı formülü
  kullanır.
- **Boyutlandırma port kapısına uyar.** Tasarım noktası boyutlandırıcısı ve
  BATES zarfı port ⟷ boğaz oranını kısıt olarak taşır: zarfın en küçük BATES
  itkisi 287,50 N yerine 334,27 N'dir ve 300 N hedefi adıyla reddedilir
  (`warn.solid.bates_envelope_port`). Yakınsamayan koşu tanısını port
  reddinin arkasında kaybetmez. Et kalınlığı bandı tek tanımdır (0,1-2500
  mm).
- **Belirsizlik ve Monte Carlo ana tasarımı nominal alır.** Nominal ana
  sonuçtan farklıydı (KNDX sayfasında Isp 125,82 s yerine 115,77 s; c*
  verimi iki kez uygulanıyor, başlangıç sıcaklığı kayboluyordu). Artık
  ölçülen altı vakanın altısında nominal bit-aynı; KNDX Monte Carlo başarısı
  %53 → %56. Monte Carlo örnek projede çalışır.
- **Malzemeler, tane tipleri ve girdiler.**
  - Erozif katsayı ve sıcaklık katsayısı: "Katalog / Benim değerim".
    Katalog kipinde değer gönderilmez, hesaptan sonra çözücünün değeri
    gösterilir.
  - Tane sayısı, boşluk ve inhibitörler BATES dışı tanelerde devre dışıdır.
    Wagon wheel: delik sayısı, çapı ve bölüm dairesi (kesişen delik
    reddedilir). Finocyl: kanatlı boy oranı. Yıldız, kanat ve yarık
    sınırları ve kesirli adetler adıyla reddedilir.
  - Lüle (6) ve kasa (15) malzeme seçenekleri sunucudan gelir; akma
    dayanımı "Malzemeden" kipinde cidar ve patlama denetimlerini aynı
    kayıttan okur. Yayımlanan: alüminyum, titanyum ve kompozit kasa cidarı
    2,2 → 2,0 mm; yarıklı tanenin varsayılan derinliği 25 → 20 mm (itki
    2074,9 → 2185,7 N).
  - Kuru kütle motorun kuru kütlesidir (astar dâhil, aviyonik hariç).
  - Açıklamalar ölçülerek yazıldı: başlangıç sıcaklığı yanma hızını
    kaydırır (itki, yanma süresi ve Isp değişir); ortam sıcaklığı yalnız
    ısıl ve yapısal sonuçları etkiler. Yanma ısısı alanı bilgi amaçlıdır
    (hiçbir hesap okumaz); kaynaksız 2500 varsayılanı kaldırıldı.
- **Etiketler.** "Motor Uzunluğu" artık "Kasa Uzunluğu (oda)"dır; yanında
  yeni "Toplam Motor Uzunluğu" var. Boğaz işlenen ve etkin (Cd'li) olarak
  ayrı gösterilir. "Vakum Genleşmesi" artık "Önerilen vakum lülesi ε (bu
  motorun lülesi değil)". Tasarım tablosu yanma penceresini yazar
  (ateşlemeden et tükenişine; ortalama itki = I_t/t_b; tükeniş sonrası
  iniş modellenmez). Artan-azalan yanma profili adıyla anılır.
- **Çözücü.** KNDX ve KNSB yanma hızı yasaları rejim sınırlarında sıçrayan
  parçalı fitlerdir (KNDX: 2,57 MPa'da −%1,8). Oda dengesi böyle bir
  sıçramanın içine düşünce yineleme salınıyor ve örnek KNDX motoru 228
  adımın 9'unu yakınsamamış sayıyordu. Çözücü artık parantezli kök
  aramasına düşer; sıçramada basınç sınırda tutulur ve kütle dengesini
  kapatan yanma hızı kullanılır, bu adımlar sayılır ve beyan edilir. Örnek
  artık her adımda yakınsıyor (toplam impuls +%0,018). Yanma hızı üssü
  0,65-0,95 olan motorlar gerçek köklerine ulaşır. Bir zaman adımı artık
  ilk yinelemede önceki adımın port kütle akısıyla kabul edilmez (KNSB
  örneğinde kütle dengesi artığı 7,8e-5 → 2e-8).
- **Kasa sıcaklığı.** Gaz tarafı ısı geçişi çökerse ya da yanma çözülmemişse
  kasa sıcaklığı, sessizce ortam sıcaklığına dönmek yerine adlı bir
  uyarıyla "çözülmedi" olur; ısıl pay ve kap onayı o zaman
  değerlendirilmez.
- **Paneller.** Isıl panel ve GÜVENLİK sekmesi motorun çözdüğü kasa
  sıcaklığını kullanır (örnekte 313,6 K; 1683,7 K'lik çıplak kasa kritiği
  kalktı). Akış, kap ve bağlantı panelleri katı iticiyi ve kasa malzemesini
  kullanır. Yörünge paneli katı itki eğrisini deniz seviyesi Isp, lüle
  çıkış alanı ve ortam basıncıyla uçurur (BATES örneği: 422 → apoje
  5677 m). Tepe itki ve tepe oda basıncı kartları gösterilir.

### Sıvı sayfası

- **Girdi kapıları.** Bandı dışındaki girdi adıyla reddedilir
  (`input_not_accepted`, 49 girdi için tek bant tablosu); kesirli adet,
  bant dışı oda çapı ve okunamayan besleme basıncı da öyle. Gereken
  basıncın altındaki basınç beslemeli tank reddedilir
  (`pressure_fed_tank_below_required`); gereken tank basıncının tek tanımı
  var (varsayılan yakıt tarafı 130,015 → 122,536 bar), 8 bar pay ayrı bir
  alandır. Turbopompalı çevrimde besleme basıncı gizlenir ve kullanılmadığı
  beyan edilir; kapanmayan turbopompa çevrimi reddedilir
  (`turbopump_cycle_not_closed`). Bandı dışındaki pompa verimi 422 ile
  reddedilir.
- **Form.** Koddan yazılmış açıklamalar, tek yoğunluk kartı, yakıt
  değişince bayat özellik kalmaması ve motorun kendi eşlemesinden sekiz oda
  malzemesi (CuCrZr dâhil).
- **Cidar sıcaklığı: hedef ve çözülen ayrı.** Sınır hükmü yalnız çözülen
  cidar sıcaklığını kullanır (MET / EXCEEDED / NOT_EVALUATED); yapısal hüküm
  çözülen tepe sıcaklığı kullanır ve erime aşılırsa geri çekilir. Tek bir
  soğutucu çıkış sıcaklığı var (marştan). Teknik PDF'te sıvı ısıl ve
  enjektör bölümleri var.
- **Film soğutma.** Film soğutmalı tasarımda rejeneratif ceket yoktur;
  film debisi teslim Isp'den düşülür (%5 film → −%1,48). %0 filmle film
  soğutma adıyla reddedilir.
- **Rejeneratif soğutma modeli.** Kanat (kaburga) modeli su ve RP-1 yolunda
  da kullanılır, Dittus-Boelter Sieder-Tate viskozite düzeltmesini taşır
  (NASA SP-125 Eş. 4-23), RP-1 kanalı motorun soğutma sistemi bloğundan
  gelir (kaynaksız 3,0/2,0 mm ve 5 µm yedekleri kaldırıldı; 3 × 2 mm
  "HRMA seçimi"dir) ve oda boyu marşa girer. Besleme bütçesi ceket basınç
  düşümünü adıyla yazar (O/F 2,6: 92,35 → 96,51 bar, çevrim paneliyle
  aynı).
- **RP-1 sıcak cidarında karbon birikimi.** Karbon tabakasının gaz tarafı
  direnci, NASA TP-2862'nin LOX/RP-1 zarfı içinde (O/F 1,77-3,32, Pc
  4,1-13,8 MPa) modellenir (NASA SP-125 Eş. 4-18, Şekil 4-25 ve Örnek 4-3);
  zarf dışında sonuç zarf dışı diye beyan edilir ve sayılar değişmez; metan
  ve hidrojen etkilenmez. Yayımlanan sayılar (Pc 70 bar, CuCrZr 1 mm): tepe
  sıcak cidar sıcaklığı 1636 → 660 K, boğaz ısı akısı 35,3 → 6,6 MW/m²,
  toplam ısı yükü 2836 → 628 kW. Soğutma paneli bandı gösterir (nominal
  SP-125; tutucu uç: dökülmüş birikim, SP-8087 §3.4.1).
- **İki katmanlı rejeneratif cidar.** Rejeneratif soğutmalı oda, yapısal bir
  dış kabuğun (varsayılan Inconel 718; boşsa HRMA boyutlandırır) içinde
  kanallı bir astardır (oda malzemesi; kalınlık = oda cidar kalınlığı, boşsa
  1 mm). Her katman ayrı denetlenir (astar için NASA SP-125 Eş. 4-27 ve
  4-31, dış kabuk için çember gerilmesi). Tek katmanlı "CuCrZr 1 mm ⟷
  gereken 8,07 mm" kıyası kalktı. İmalat kapısı her katmana ayrı bakar.
  Bilinmeyen dış kabuk malzemesi kabul edilen değerlerle reddedilir.
- **RP-1 koklaşması iki kademe.** 728 K (NASA SP-8087) tasarım sınırıdır ve
  kritik hükümdür; 561 K yalnız uyarıdır. 728 K'in altında kalmak cidarın
  birikimsiz kaldığı anlamına gelmez. RP-1 marşı ana ısı geçişi zinciriyle
  aynı gaz özellik kümesini kullanır.
- **Enjektör.** Varsayılan "Unlike doublet (F-O impinging)" adını taşır
  (eski "impinging" adı ona çözülür, yanıt aynıdır) ve gerçek benzer-akışkan
  doublet seçilebilir. Pintle'ın tek kanonik geometrisi var (33 radyal
  delik ve anülüs; PDF tablosu bunu kullanır). Ayrı enjektör paneli ana
  tasarımla aynı yolu kullanır. Enjektör plakasının malzemesi ve
  Roark/ASME denetimi var.
- **Pintle chug hükmü.** Hüküm iki atomizasyon ölçeğiyle hesaplanır
  (beyanlı nominal olarak anülüs boşluğu ve radyal delik çapı). İkisi
  ayrışırsa hüküm "SINIRDA"dır (atomizasyon ölçeğine duyarlı) ve nominal
  büyüme hızı yine gösterilir; kaynaksız yüzde bandı kullanılmaz (Pilch &
  Erdman 1987; Nicholls 1972; Szuch & Wenzel TN D-4564). Varsayılan pintle
  kararsızdan sınırdaya geçer.
- **Sonuçlar.** İrtifa eğrisi kartlarla aynıdır. "Akış ayrılır" iletisi
  kısma noktasına aittir ve CFD mutabakat bölümüyle gelir. Turbopompa devir
  seçimi ve özgül hız Ns karttadır; türbin uyarısı karşı basıncı adıyla
  yazar; akış şeması, besleme kartı ve negatif güç payı gösterilir.
- **Paneller.** Isıl panel yanma süresi verilmemişse adıyla durur; akış
  paneli ortam basıncını ve iticiyi motordan alır (422 → 200; sıvı motor
  için artık hibrit iticisi gönderilmez); panellerdeki bant dışı gaz
  alanları sunucu hatası yerine adlı 422 verir.

### Grafikler ve arayüz

- **Geçici analiz zaman ekseninde.** Eksen 0'dan son çözülen an ile yanma
  süresinin büyüğüne kadar uzanır; yanma süresi kesikli çizgi ve bitiş
  işaretiyle gösterilir; itki ve oda basıncı ayrı grafiklerdir (önceden
  tamamen üst üste biniyorlardı). Blowdown paneli aynı kuralı izler.
- **Okunur grafikler.** Grafik temasında asgari yazı boyları, hibrit itki
  grafiğinde üç alt grafik, katının çift eksenli panellerinde ayrı bantlar,
  döndürülmüş yazı yerine üzerine gelince açılan notlar. Ölçülen 68
  grafikten önce 64'ünde, sonra 18'inde kusur var (8'i ölçülemeyen 3B
  sahne, 6'sı bilinçli ölçü etiketi). Yayımlanan hiçbir sayı değişmedi.
- **Sonuç kartları artık saymıyor.** Kartlar 700 ms'lik bir animasyonda ara
  sayılar basıyordu ve arka plandaki sekmede ara değerde kalabiliyordu (10
  s sonra 287,0 s yerine 274,4 s). Son değer hemen yazılır.
- **Türkçe ekran.** Türkçe ekranda ham anahtar ilk turda 166'dan 78'e,
  ikinci turda 82'den 42'ye indi (kalanlar formül simgesi, sürüm, WebGL ve
  bir beyan kodu); İngilizce cümle 23'ten 13'e, sonra 14'ten 0'a. Sayfa
  yenilenmeden dil değiştirildiğinde öteki dilin metni kalmıyor (hibrit,
  katı ve sıvıda 0 ölçüldü). Yazı çakışması 0 ölçüldü.
- **Yerleşim.** Üst şerit başlığı artık menünün üstüne binmiyor (önce 2-482
  px, 96 ölçümde 0). OpenRocket yan sekmesi artık girdilerin sağ kenarını
  örtmüyor. Tasarım Özeti artık taşmıyor (38 px → 0). Boşta duran 3B
  sahneler artık yeniden çizilmiyor (katı: 10 s'de 1200 kare → 0).
- **Formüller sayfası.** Isp ifadesinde √γ paydadaydı (γ = 1,2, p_e/p_c =
  0,01'de C_F 1,6445 yerine 1,370); artık Sutton & Biblarz Eş. 3-30 ile
  özdeş. c* tanımı c* = p_c·A_t/ṁ. Bölüm 1.1 ve 1.2 Sutton'ın denklem
  numaralarını anar.

### Yapay Zekâ ile Tasarla

- **Üç tasarım sayfasında tek "Yapay Zekâ ile Tasarla" paneli**, hesaptan
  önce de kullanılabilir. HRMA hiçbir yapay zekâ hizmetini çağırmaz: tasarım
  hedefinizi yazarsınız, bağlamı kullandığınız asistana kopyalarsınız ve
  yanıtını geri yapıştırırsınız.
- Bağlam arayüz dilinde yazılır ve formun tamamını taşır (hibrit 81, katı
  94, sıvı 97 alan; önce 7 / 9 / 8): etiket, değer, birim, seçenekler,
  kabul aralığı, kaynak, çözücünün "kullanılmadı" beyanı, sunucu varsayılanı;
  ayrıca tasarım hedefi (projeyle kaydedilir), başlık sayıları, uyarılar,
  geri çekilen hükümler ve CEA bloğu.
- Asistanın öneri bloğu (`hrma-oneri`) güvenilmez girdi sayılır. Yalnız
  sayfanın kendi alanları; sonlu sayı, seçenek değeri ya da true/false
  kabul edilir. Birim uyuşmazlığı, aralık dışı değer, yanlış motor tipi ya
  da sürüm, geçersiz JSON ve 8'den fazla değişiklik adıyla reddedilir;
  gerekçe düz metin olarak gösterilir. Önce/sonra tablosu "Uygula" ve
  "Uygula ve hesapla" sunar; devam paketi neyin değiştiğini taşır.

### Uçuş aracı ve Fırlatma Sahası

- **Kayıtlı proje sayfanın motorunu uçurur.** Kayıtlı projeyi uçurmak,
  sayfanın hesap ucunu koşar (üç örnekte proje aracı son hesabın aracıyla
  bit-aynı). Önceden araç motoru kendi yedekleriyle yeniden kuruyordu (katı
  örnekte atıl kütle 3,090 kg yerine 4,554 kg).
- Fırlatma Sahası ve üç yörünge panelindeki gizli yedek sayılar kaldırıldı
  (adlı ret ya da beyanlı varsayılan). Bayat formdan yörünge adıyla
  reddedilir.
- Araç gövdesi en az lüle çıkışı kadar geniştir (sıvı örnekte 189,6 mm
  lüleli motor için 0,15 m gövde → 0,1896 m); gövde ve motor zarfı tek
  işlevden gelir.
- Sıvı yörünge paneli motorun çıkış alanını ve kütlelerini kullanır; katı
  yörünge paneli kendi itki eğrisini (bkz. katı sayfası).
- Fırlatma Sahası: "araç kararsız — oynatma kapalı" iletisi artık aynı
  karede silinmiyor; durum satırı "Bu sahadan uçur" düğmesinin altında;
  kapalı düğmeler soluk görünür; kuru kütle dayanağı ayrı bir bölümdür; not
  kutusu artık uçuş özetini örtmüyor.

### Projeler ve örnekler

- **Eski projeler açılır.** Dağıtılan örneklerin değiştirilmemiş kopyaları
  her sürümde bir kez güncellenir (değiştirilmiş kopyaya dokunulmaz,
  silinen geri gelmez). 3.0.5 öncesinde kaydedilmiş, "kasa çapı" alanı tane
  çapı anlamına gelen katı proje adlı bir yükleme uyarısıyla göç ettirilir
  ve kasa türetilir. Akma dayanımını elle yazmış katı proje değeri "Benim
  değerim" kipinde korur.
- **Proje adında Türkçe harf kullanılabilir** (ç ğ ı İ ö ş ü ve büyükleri).
  Reddedilen ad sorunlu karakteri adıyla söyler.
- Proje listesi özetin hangi sürümle hesaplandığını söyler ("v3.0.0 ile
  hesaplandı" ya da "daha eski bir sürümle hesaplandı"), kayıt tarihini ve
  Isp tabanını gösterir, kaydedilmemiş son hesabı ayrı tutar.
- **Üç örnek yeniden üretildi:** sayfaların gerçekten gönderdiği istek
  gövdesiyle, 3.0.5 damgasıyla; açıklamaları girdilerinden üretilir.
  Hibrit O/F 6,0'da (kritik uyarı 1 → 0, Isp 209,755 s); katı, sayfanın
  gönderdiği bütün alanlarla (uçuş aracı sayfanın motoruyla aynı); sıvı iki
  katmanlı cidarla, 1,0 mm CuCrZr astar, O/F 2,0, 50 bar ve 30 s yanma
  (kritik uyarı 4 → 0, deniz seviyesi / vakum Isp 257,114 / 301,099 s).

### CAD ve dışa aktarımlar

- **Pintle tasarlandığı gibi çizilir.** STEP, STL, 3B görünüm, teknik çizim
  ve PDF direği, ucu ve gerçek radyal delikleri gösterir (yayımlanmışsa
  delikli anülüs plakasını da). Kanonik geometrisi olmayan pintle adıyla
  reddedilir; teğet kip adıyla reddedilir. Sıvı pintle de çizilir.
- **STEP ve STL için tek lüle kaynağı.** %3,06'lık hacim farkı CAD
  çekirdeğinin varsayılan hacim okuyucusundan (+%2,50) ve STL'nin 32
  kesitinden (−%0,64) geliyordu; ikisi de aynı cidar profilinden çizilir,
  denetim hacmi uyarlamalı integralle okur (%1 tolerans aynen).
- **Hibrit lüle eti tek kuraldan, lülenin kendi malzemesiyle.** Örnek
  hibritten hiçbir dosya alınamıyordu (beş dışa aktarım `sf_wall_mismatch`
  ile reddediliyordu); artık beşi de 200. Lüle eti 7,18 → 21,55 mm, kuru
  kütle 11,20 → 11,98 kg; 1,5·Pc ve gerilme yığılma katsayısı "HRMA seçimi"
  olarak beyanlı.
- Montaj ve DXF lülesi tek kaynaktan gelir; delikli plaka STEP ve STL'de
  aynı yerleşimdedir; iki katmanlı sıvı cidarı STEP ve STL'de iki
  malzemeli iki gövdedir (kanallar çizilmedi diye beyanlı); toplam boyun tek
  tanımı var (özet = kesit = 3B = STEP); pintle plaka kalınlığı ve kütlesi
  yayımlanır.
- **İmalat kapıları.** CAD açıkken `/api/generate-complete-package`, STL
  paketiyle aynı kapılardan aynı sırayla ve aynı adlı retlerle geçer
  (önceden emniyet katsayısı 1'in altında, yıldız tane ya da bozuk boğaz
  yayı dosya üretiyordu). Emniyet kapısı yapısal bloğun model geçerlilik
  bayrağını da okur (sıvı oda, katı kasa). Emniyet katsayısı 1'in altında
  çizilen düz tank kapağı reddedilir (Roark Tablo 11.2 durum 10a). Tank STEP
  etiketine istemci metni ham girmez.

### Raporlar ve hükümler

- **Tek yapısal hüküm.** Tasarım özeti ve GÜVENLİK sekmesi aynı hüküm
  işlevini okur; örnekler artık bir ekranda "ilerlemeyin", ötekinde geçti
  demiyor; 1000 N varsayılanı yok. Arıza kipleri listesi hüküm değil sonuç
  ağırlığı gösterir.
- **PDF güvenlik bölümü motordan.** Kabuk kütlesi varsayılan L/D = 5 yerine
  motorun yayımladığı oda boyunu kullanır (hibrit örnek 4,768 → 10,987 kg);
  itki yoksa bölüm 1000 N kullanmak yerine değerlendirilmez (katı tepe
  itkisi: bağlama kuvveti 4000 → 15 561 N).
- Katı PDF'in üç rapor türünde de termokimya bölümü var; sıvı PDF ısıl
  tablosu iki katmanlı cidarı gösterir.
- Motor sahnesi: zamanla titreyen alev ve kaynaksız ilk şok elması
  kaldırıldı (sahte animasyon yok).

### Güvenlik ve kararlılık

- Bozuk ya da bant dışı panel ve dışa aktarım girdileri sunucu hatası
  yerine adlı 400/422 ile yanıtlanır (örneğin önceden 500 veren panel gaz
  alanları).
- Yeni bir baştan sona kabul testi (65 API düğümü ve 25 tarayıcı düğümü),
  üç örneği sayfaların gerçekten gönderdiği istek gövdeleriyle hesaplar ve
  her paneli ve dışa aktarımı denetler.
- Gece CI düzeltmesi.

### Belgeler

- README ve doğrulama durumu, desteksiz "bütün çiftlerde ≤%1,5" yerine
  ölçülen CEA uyumunu yazıyor; sıvıda CEA karşılaştırmasının bağımsız bir
  denetim olmadığını söylüyor; enjektör eleman ve malzeme sayılarını, test
  sayısını, belirsizlik ifadesini (güven aralığı değil P5–P95 yayılımı),
  rastgele tohumu, STL kapalılık iddiasını ve biçimsel ispat sayılarını
  düzeltiyor.
- Kullanma kılavuzları (Türkçe ve İngilizce) 3.0.5'i anlatıyor. HRMA
  kılavuzlarda, README'de, hibrit güvenlik uyarısında ve PDF raporunda bir
  ön tasarım ve analiz aracı olarak tanıtılıyor; kılavuzlar okuru artık başka
  yazılıma yönlendirmiyor (fiziksel test şartı duruyor) ve her sonucun
  dayanağını anlatıyor: kullanıcı girdisi, kaynağı belirtilen veri ya da
  modelin çözümü; eksik girdi adıyla istenir, varsayılan kaynağıyla bildirilir.

### Son düzeltmeler (28 Ekim)

- **Katı tane yerleşimi.** Yeni girdi "Tane Yerleşimi": gövdeye
  yapıştırılmış (varsayılan, sonuçlar değişmez) ya da kartuş yüklü (kalıpta
  ya da astar tüpünde dökülüp gövdeye takılan, NASA SP-8073). Kartuş yüklü
  tanede gövde kürleme büzülmesini kısıtlamaz; basınç gerinimi tanenin gövdeye
  dayandığı varsayımıyla (üst sınır) hesaplanır. Katı örnek kartuş yüklü:
  port gerinimi %2,209 → %0,376, gerinim emniyet katsayısı 0,906 → 5,32,
  "tane gerinimi kapasiteyi aşıyor" uyarısı kalktı; itki, Isp, impuls ve
  yanma süresi değişmedi.
- **Projeler hiçbir alanı kaybetmiyor.** Kayıtlı proje açılınca bir seçiciye
  bağlı alanlar artık boşalmıyor: hibritte delik çapları, eleman çifti,
  çarpışma açısı, halka aralığı, eş eksenli akış oranı, yakıt yoğunluğu ve
  impuls süresi; sıvıda yakıt kaynama noktası ve ısı sığası, elle girilen
  oksitleyici yoğunluğu ve viskozitesi. Kaydet → aç → hesapla denetimi üç
  motor sayfasını kapsıyor.
- **Dışa aktarım.** Sıvı paket `.eng` artık başarısız olmuyor; paket ve `.eng`
  düğmesi tek kurucuyu kullanıyor, dosyadaki itici ve kuru kütle sonuçla aynı
  (sıvı yüklü kütle 297,451 → 376,099 kg, katı paket 2,407 → 6,141 kg).
- **Plaka kalınlığı verilmeyen hibrit enjektör.** Plaka kalınlığı ve L/D
  yayımlanmıyor (boş) ve enjektör çizimi onlar için "3.0 mm" ya da L/D
  yazmıyor.
- **Fırlatma Sahası.** Tankları ve yedek iticiyi içeren araç kütlesinin adı
  "Uçan atıl kütle".
- **GÜVENLİK sekmesi.** Risk matrisi bant adlarını, kabul cümlelerini ve
  eksenleri arayüz dilinde gösteriyor (ham `risk_matrix.acceptance.*`
  anahtarı yok).
- **Yörünge profili.** Dikey uçuşta menzil ekseni SI öneki ("0,2f")
  göstermiyor; görünüm sıfır merkezli.
- **Açıklamalar.** Üç alan açıklamasını aldı (hibrit "Yörüngeyi hesapla",
  hibrit elle oda boyu, Fırlatma Sahası zamanı); sıvı yakıt yoğunluğu
  "isteğe bağlı" diye işaretli.
- **Üslup.** Kılavuzlar, README ve sürüm notları her sonucun dayanağını
  teknik dille anlatıyor.
- **Besleme paneli.** Çalkalanma, basınçlandırıcı ve su koçu sekmeleri boş
  açılıyor ve yalnız motorun kendi sonucundan dolduruluyor (sıvıda tank basıncı
  oda basıncı yerine pompa NPSH boyutlandırmasından, 3,647 bar; su koçu motorun
  kendi oksitleyici hattında; hibritte N2O hattı ve enjektör besleme basıncı).
  Boş bırakılan isteğe bağlı alan modülün varsayılanını kullanıyor ve
  `defaults_applied` içinde listeleniyor; boş zorunlu alan adıyla reddediliyor.
  Sıvı çalkalanma sekmesi motorun tank çalkalanma bloğunu kullanıyor (f1 aynı).
- **Nozul Akışı paneli.** Yarı-1B çözüm "ideal" diye adlandırılıyor ve yanında
  motorun teslim ettiği itki, debi, c* ve C_F gösteriliyor (hibrit örnek
  3000 N, 1,458 kg/s).
- **Kararlılık paneli.** 1280/1440 px'te yazı çakışması yok; hüküm, kapsam ve
  ölçek rozetleri arayüz dilinde.
- **Belirsizlik.** 3000 örnekli düzeyin adı "Kapsamlı" (eskiden "Yüksek
  Doğruluk"); panel iletileri ve açıklamalar baştan sona tarafsız teknik dille.
- **Sıvı astar sıcaklığı çözülüyor.** Rejeneratif istasyon marşı koşmadığında
  astar sıcaklığı boğazda 1B seri devreyle çözülüyor (Bartz gaz tarafı, iletim,
  Sieder-Tate düzeltmeli Dittus-Boelter ve kanat etkisi); varsayılan sıcak
  cidardan geriye hesaplanmıyor (o yol negatif mutlak sıcaklık
  yayımlayabiliyordu). Özellik tablosu olmayan soğutucuda hüküm sayılarıyla
  geri çekiliyor. Sıvı örnek değişmedi.
- **Sıvı termal paneli** iki katmanlı cidarda astarın malzemesini ve
  kalınlığını kullanıyor (örnek: CuCrZr 1,0 mm, sınırlar Inconel 718 değerleri
  yerine 773 / 1349 K).
- **Sıvı yapısal FEA hüküm veriyor.** FEA köprüsü yapısal dış kabuğu kendi
  malzemesi ve sıcaklığıyla çözüyor; astar motorun katman modeliyle
  değerlendiriliyor. Sıvı örnek: hüküm verildi, en küçük emniyet katsayısı
  1,925 (önce bütün rejeneratif vakalarda geri çekiliyordu). Tam iki malzemeli
  termo-elastik ağ planlandı.
- **Sıvı toplam impuls** yayımlanıyor (itki × yanma süresi; örnek
  750 000 N·s); PDF tablosu, güvenlik bölümü ve OpenRocket özeti aynı sayıyı
  okuyor.
- **Katı ortam sıcaklığı** tek bir kabul aralığına sahip, 180-340 K (form,
  açıklama, değer kapısı ve motor); 180-200 K arasındaki bir değer form ve
  kapıdan geçiyor ama motorda sessizce 298 K'ye dönüyordu.
- **Katı kap hükmü.** Kasa sıcaklığı çözülmediğinde kap onayı geri çekiliyor;
  dayanak cümlesi artık kasa cidarının değerlendirildiğini iddia etmiyor.
- **GÜVENLİK sekmesi** tesis tehlike düzeyinin dayanağını gösteriyor.

### Bilinen sınırlar

- İki katmanlı rejeneratif cidar: düşük çevrimli yorulma, sünme, astar ⟷
  dış kabuk ısıl uyumsuzluğu, bağ dayanımı ve burkulma modellenmez ve
  yanıtta adıyla yazılır; boğaz eksenel zar denetimi dış kabukta
  tekrarlanmaz; kademeli çevrimin ön yakıcı merdiveni ceket basıncı
  bütçesinde yoktur. CAD iki katmanı çizer, soğutma kanallarını çizmez.
- Karbon birikimi direnci yalnız NASA TP-2862 zarfı içindeki LOX/RP-1'e
  uygulanır; zarf dışında sonuç zarf dışı diye beyan edilir.
- Kullanıcı tank basıncı kipinde regülatör kilitlenmesi ve ısıl sapma
  modellenmez; tank yapısal kütlesi hesaplanmaz.
- CEA karşılaştırması bileşimi kesin olmayan katı iticilerde sayı
  göstermez; kara barut kartı düşük güvenlidir. Ayrılmış sıvı lülesinin
  deniz seviyesi Isp'si RocketCEA'nın kestirimidir ve CEA karşılığı yoktur.
- Pintle'ın teğet kipi CAD'de reddedilir.
- Koaksiyel (tek akışkanlı) hibrit elemanı: atomizasyon modellenmez,
  atomizasyon sayısı yayımlanmaz.

---

## 3.0.0 — English

*Released 2026-10-15.*

HRMA 3.0.0 is the first release after 2.6.26. The work that was announced
in the application as "2.6.27 (in development)" ships in this release; a
separate 2.6.27 was never published.

HRMA is a **preliminary-design tool**: requirement → engine → analysis →
revision → CAD → hand-off to detailed analysis. It is not a
flight-qualification tool. The theme of this release is that a number is
published with its validity limits, and that a verdict the model cannot
support is **withheld with its reason** instead of being shown as a pass.

### Engine physics

- **One allowable-temperature ladder for thermal safety verdicts.** The safety
  analysis and the heat-flux chart's service limit now read the same
  allowable temperature of the material as the thermal module. Measured
  effect: stainless steel 304/316 1143 → 1073 K, carbon-carbon 2273 →
  1920 K; in a margin window of 1.3 the overall risk of such a design moves
  from MEDIUM to HIGH. A wall-temperature profile without a stated source,
  or one that cannot be read, no longer receives a positive thermal verdict.
  The thermal panel names the limit that gives the verdict (for plain steel
  the 811 K structural service limit, not the 1073 K allowable temperature
  listed next to it).
- **Hybrid: N₂O liquid inlet state is an input.** Tank temperature and
  oxidiser phase enter the combustion enthalpy balance (default: saturated
  liquid at 293.15 K, CoolProp HEOS; NASA RP-1311 §4.1). On the example
  hybrid motor: chamber temperature −56.1 K, c* −1.195 %, Isp −1.175 %.
  Gas-phase oxidisers and LOX, H₂O₂, air and aluminium cases are unchanged.
- **Hybrid: tank pressure in N₂O saturation mode.** The form shows the tank
  pressure the model actually uses (the saturation pressure at the tank
  temperature) as read-only, and the API warns when a request sends a
  different value. Example hybrid: 55.0 → 50.5 bar. The tank temperature
  has one default, 293.15 K, for the injector plate and the engine alike
  (the plate used 293 K).
- **Hybrid chamber material: one default.** A request that names no chamber
  material now uses stainless steel 304, the material the form already
  showed as selected, instead of 4130 steel, and the response declares it.
  In the browser an untouched selector sent no material, so the calculation
  used 4130 while the screen showed 304. Example hybrid: minimum structural
  safety factor 0.836 → 0.232, dry mass 85.16 → 96.80 kg.
- **Hybrid injector.** The orifice-diameter band has a single definition
  (0.5–2.5 mm, Sutton; Mishra) instead of four; plans outside the canonical
  showerhead path can change. An injector plan whose clipped pressure drop
  misses the target mass flow by more than 5 % is no longer marked as
  passing (`target_flow_not_met`). The chug-ratio residual is broken down
  term by term.
- **Hybrid grain segmentation** is reported as not modelled instead of a
  segment count the solver never used.
- **Solid APCP thermochemistry from NASA CEA.** The APCP reference record
  is the CEA equilibrium set (flame temperature 3614.8 → 3399.65 K, c*
  1598.2 → 1585.4 m/s, γ 1.1338, M 27.829 kg/kmol); the Bartz heat-transfer
  correlation uses the frozen chamber γ (1.1862) from the same run. Default
  APCP motor: sea-level Isp +0.81 %, throat heat flux −2.78 %. The
  two-phase module no longer publishes "gas-only" effective properties when
  the record already contains the condensed phase (it would count it twice).
- **Solid page defaults come from the same APCP record.** On a fresh solid
  page: density 1850 → 1810 kg/m³, chamber temperature 3200 → 3399.65 K,
  γ 1.25 → 1.1338, c* 1550 → 1585.4 m/s; sea-level Isp 206.14 → 217.60 s,
  average thrust 3134.95 → 3236.30 N, propellant mass 6.611 → 6.468 kg.
  With the corrected chamber temperature a graphite nozzle now receives a
  nozzle over-temperature warning.
- **Safety analysis: propellant class from the engine's own propellant.**
  For classes without a sourced TNT equivalent (hybrid in the safety panel,
  sugar propellants such as KNDX, black powder) the TNT equivalent, blast
  distance, fragment range and evacuation distance are "not evaluated" with
  the reason, instead of a number that had no source. The API and the PDF
  report follow the same rule as the panel: a solid propellant takes its
  class from its catalogue family (composite, double base), so KNDX is no
  longer counted as composite (1.011 kg TNT, 1600 m evacuation, MEDIUM →
  not evaluated, LOW). Example hybrid in the panel: 5.435 kg TNT and 1600 m
  evacuation → not evaluated. APCP and liquid results are unchanged.
- **Safety panel: no thermal verdict from a non-physical wall temperature.**
  For an uncooled hybrid the heat module marks its equilibrium wall
  temperature as not physical; the panel no longer sends it, so the thermal
  verdict and the combined pressure-plus-thermal safety factor are withheld
  with the reason. Example hybrid: CRITICAL (combined safety factor 0.713)
  → MEDIUM, partial.
- **Structural verdicts follow the model's validity limit.** When the
  structural model is outside its validity range (for example, the solved
  wall temperature does not reach the structural analysis), approval
  verdicts are withheld and say why: end-cap "sized and verified", the
  sizing-mode approval, the analysis-deck verdict badge, and the design
  target, fatigue and buckling verdicts of the structural safety analysis.
  The numbers stay visible. In a 52-case before/after measurement 23 cases
  changed from "SAFE · VERY LOW" to "NOT EVALUATED"; no number changed and
  no failing verdict was hidden. The liquid structural card now names the
  read-back design safety-factor target and the operating hoop safety
  factor separately.
- **The analysis deck's structural panel uses the engine's own design
  target.** The deck sends the engine's design safety-factor target instead
  of the material default and names its source. Solid example: target
  4.0 → 3.0, design-target verdict SAFE · VERY LOW → ACCEPTABLE · LOW;
  liquid example: 3.0 → 2.5, ACCEPTABLE · LOW → MARGINAL · MEDIUM.
- **Structural FEA load model.** `/api/fea/structural` loads the convergent
  and divergent sections with the 1D isentropic static pressure (γ from the
  engine result; constant chamber pressure as a declared fallback), applies
  the closed-end force and checks the force balance on every run (tolerance
  1e-3 of the end force; otherwise the verdict is withheld). The response
  states the scope: pressure loads only, no thermal stress and no
  temperature-dependent strength. Example motors, minimum safety factor:
  liquid 2.23 → 3.63 (with the wall HRMA now sizes, below), hybrid 5.53 →
  9.22, solid 1.03 → 2.19; all three verdicts, previously withheld as
  sensitive to the support location, are now given.
- **Liquid chamber wall sized by HRMA.** The liquid page no longer pre-fills
  an unsourced 5 mm wall; the engine sizes it (example: 2 mm).
- **Regenerative cooling: one temperature limit.** The cooling verdict's
  service limit is the material's allowable temperature, as in the thermal
  module, instead of its melting point (copper 1358 → 723 K, Inconel 718
  1533 → 977 K); a wall between the allowable and the melting temperature
  is now UNSAFE instead of WARNING. Peak wall temperatures, heat loads and
  pressure drops are unchanged.
- **Regenerative cooling inputs come from the engine.** The cooling panel no
  longer pre-fills unsourced values (80 channels, channel width and depth,
  liner thickness, water coolant, inlet temperature and pressure): each
  field takes the engine's published value or stays empty and required, and
  no request is sent while a required field is empty. `/api/regen-cooling`
  answers a request without `n_channels` with a named 400. When the coolant
  station march cannot run, a warning says so instead of the thermal
  verdict disappearing silently.
- **Supercritical hydrogen cooling.** Channel sizing and the published
  coolant velocity use the same hydrogen density; before, the sizing used a
  liquid density and the published velocity was about four times the
  target the sizing assumed it met. The velocity target itself is listed
  under Known limitations.
- **Liquid page fuel density.** Changing the fuel no longer sends another
  fuel's density as input (for example RP-1's 810 kg/m³ for LH2); a value
  typed by hand is kept, with a warning when the selected fuel differs. On
  a pressure-fed cycle, turbopump efficiency and gas-generator temperature
  are listed as unused inputs.

### CAD

- **CAD is drawn from the analysis geometry (single source).** An
  independent CAD check had found places where the exporter drew its own
  rule instead of the analysed engine (a star grain drawn as a plain tube,
  propellant volume +23.3 %; hybrid nozzle wall 3 mm in STEP but 7.19 mm in
  STL; tank volume 1.23×). These are fixed.
- **Fail-closed manufacturing export.** Every manufacturing export (STEP,
  DXF, drawing PDF, STL package, single STL, complete package,
  `/api/export-cad`) is refused by the server with the same named reasons
  when the structural safety factor is below 1 or the structural model is
  outside its validity range (example hybrid: drawing PDF, STL package and
  `/api/export-cad` 200 → 422). Star and finocyl grains, which the CAD
  kernel cannot yet draw faithfully, are refused with a reason instead of
  being exported as a circular port.
- **One nozzle-contour check for every export.** A contour that turns back,
  a throat radius of curvature that is not positive or cannot be read, or a
  contour angle that cannot be read gets a named 422 instead of a file built
  on a silent default (for angles 30°, 8° or 15°); a malformed contour
  block that caused a server error gets 422 too. The solid and liquid CAD
  packages draw the nozzle contour the engine published, and the DXF class
  table is written in a fixed order (same file on every run apart from
  timestamps).
- **Tank model** is a declared flat-ended cylinder; part names carry their
  source.
- **Smooth nozzle surfaces.** The nozzle in STEP is one B-spline surface of
  revolution through the same contour points instead of about a hundred
  conical facets. Lengths and end diameters are bit-identical; the throat
  differs by less than 1e-7 mm. A malformed contour returns a named 422
  error instead of a server error. The package README notes that a CAD
  tool's default volume of these surfaces can be off by 0.04–1.5 %, and
  that HRMA's nozzle mass is not read from the file.

### Launch-site map

- **Detailed offline map** (about 13 MB of bundled assets): vector borders
  with level of detail, and city and country labels that appear as you zoom
  in. Labels stay readable over snow and ice, and their count is capped
  when the whole globe is shown.
- **Bundled Earth imagery.** A packaged NASA Blue Marble texture (December
  2004, about 2 km per pixel at the equator, 1,073 tiles, 15.9 MB) is drawn
  without any network request; online tiles are requested only for finer
  detail and only when the switch below is on. The map note gives the
  measured offset between the vector coastline and the imagery (Kennedy
  coast against a NASA GIBS tile: median 598 m, 90th percentile 1.3 km).
- **Place names** follow Türkiye's official usage for a short, listed set
  of names (for example *Türkiye*, *Greek Cypriot Administration of
  Southern Cyprus*, *Khankendi*); Crimea is shown as part of Ukraine. Every
  other name is unchanged from Natural Earth 5.1.2, and the corrections are
  recorded in the map's provenance.
- **Privacy switch for satellite imagery.** Downloading imagery tiles is
  **off by default**. Until you turn it on, the server makes no outside
  request; tiles already in the local cache are still shown.

### Security

- Local API origin gates tightened: a page on another local port can no
  longer trigger the side-effecting GET endpoints, and an Origin without a
  port is checked against the server's real port.
- Request bodies: one 32 MiB limit for every endpoint, enforced by the web
  server before the body is buffered (oversized requests get a JSON 413);
  per-request item limits for configuration and composition lists; at most
  100 simultaneous connections.
- Content-Security-Policy adds `object-src 'none'` and `base-uri 'none'`.
  Server and error text is escaped before it reaches the page.
- Upload screens (STEP, OpenRocket `.ork`, motor file, CSV) check the size
  limit before sending the file; the limit is read from the server. The
  validation panel's re-compare checks it too, and an oversized request
  (413) is shown as a readable message.
- An automated API fuzzing run (3,090 requests over 104 endpoint methods)
  went from 456 findings to 0: malformed input now gets 400/422 with a
  reason instead of a server error.
- Export endpoints no longer crash on a malformed nested block. When a
  nested block of the export payload (for example `design_summary`,
  `structural_analysis`, `heat_transfer_analysis.wall_analysis`,
  `grain_design`) arrived as text or a list instead of an object, nine
  export endpoints returned HTTP 500 (measured: 108 of 10,720 requests).
  They now return 422 `invalid_export_geometry` naming the full field
  path; an unreadable `nozzle_angles` block gets the nozzle contour gate's
  refusal. The STL package endpoint returns the assembly generator's named
  refusal (422, as `/api/export-cad` does) instead of a 500 when the
  throat or exit diameter is not published.

### Interface

- Chart and panel texts follow the interface language (Turkish/English).
- Stability and transient panels show where their numbers come from.
- **OpenRocket corner:** the OpenRocket features are collected in one tab
  in the right sidebar. The RASP motor designation is the impulse-class
  letter plus the average thrust (thrustcurve.org format) instead of the
  case diameter, and the default motor name is no longer cut short when
  OpenRocket reads it.
- The unlinked `/simple` and `/uzaytek` pages were removed.
- The warning for a project saved by an older version follows the interface
  language. The CFD run-time note, the feed-system chart labels and the new
  "Ox Tank (required)" label have Turkish text, and the Turkish interface
  uses one word for "nozzle" throughout.
- The FEA panel shows the load model (pressure distribution, closed-end
  force, scope, force balance) and marks a peak that sits in the loaded end
  band as a diagnosis, not a verdict.
- The solid endpoint no longer declares "APCP, endpoint default" when the
  motor took its propellant from the propellant name or the burn-rate preset
  (example KNDX motor); the numbers are unchanged.
- The Turkish and English user guides (PDF) have v3.0 sections with new
  screenshots: withheld verdicts, thermal results, panel provenance, hybrid
  warnings, CAD export refusals and the map.
- Turkish mode no longer shows leftover English text or decimal points in
  the solid structural tab (risk classes, closure-bolt note), the analysis
  deck's structural and thermal panels, the launch-site vehicle notes and
  load warnings, the uncertainty panel's conditions and the hybrid
  warnings' material names; percentages use the Turkish form (%16,2).
- When the heat module flags its equilibrium wall temperature as not
  physical, the safety panel now says that this is why the thermal axis
  is not evaluated (previously it looked like a missing input).
- Uncertainty analysis: a zero diameter input now means "auto", as it
  does in the engine calculation; the example hybrid motor's uncertainty
  run previously failed with `non_physical_uncertainty_input`.
- CFD run-time note: a viscous run now quotes the viscous worst-case
  table (it used to quote the inviscid figure, e.g. 19.9 s for runs that
  took hundreds of seconds). Both tables were re-measured with one
  protocol (iteration ceiling, shocked back-pressure case, at least two
  repeats); the default level without numba measures 18.5 s. The
  viscous table comes from a loaded machine and is a cautious upper
  bound; the note says so.

### Robustness

- A cached NASA CEA object could be reused after RocketCEA's own cache had
  been cleared, which made some liquid runs fail depending on what ran
  before them. The cache entry is now checked and rebuilt.
- NASA CEA calls ran outside the shared lock. With four parallel threads,
  5 of 5 runs returned silently wrong numbers (for example an ethanol case,
  sea-level Isp 234.909 → 200.404 s). Calls now hold the same lock; serial
  results are bit-identical. When RocketCEA is installed but a call fails,
  the fallback to tabulated data is announced with a warning instead of
  happening silently; the liquid engine reports it as a failed call, not as
  RocketCEA being absent. The isolated NASA CEA data directory is checked
  before use and pinned again if something else moved it.

### Earlier campaign (announced as 2.6.27)

Also in this release, each with before/after numbers in the in-app notes:
ablation physics rebuilt (blowing blockage solved from B′ instead of a
constant 0.5; corrected surface temperatures); the page no longer overrides
the catalogue burn rate; real-gas blowdown pressurant sizing; hybrid
explosive equivalence derived instead of tabulated; the PDF report's safety
section is fed; liquid water hammer (2 → 7 propellants), dump cooling and
power balance; FEA bridge closure margin and thin-wall warning; buckling
envelope and burst-pressure naming; KNDX and KNSB thermochemistry on the
CEA basis; empty form fields are no longer sent and each endpoint declares
the defaults it applied.

### Known limitations

- **2D CFD with back pressure** (`POST /api/cfd/nozzle`, `Pb_Pa`): the
  outlet boundary also imposes the back pressure on cells where the flow is
  reversed. Measured on shocked, over-expanded cases: reversed flow at the
  outlet in 22 of 42 runs in the final field. Every such case already
  returns "not converged / plateau" with a `suspect` separation verdict, so
  none is presented as validated; treat exit-region wall pressure and
  separation output of these runs as qualitative.
- **Supercritical hydrogen coolant velocity.** Channel sizing applies the
  40 m/s liquid-coolant velocity target (NASA SP-8087) to supercritical
  hydrogen as well; a hydrogen-specific target is planned for 3.1. The
  result errs on the safe side (deeper channels, lower coolant-side heat
  transfer, a hotter predicted wall; example LH2 variant: peak hot wall
  1478 K instead of 1387 K, UNSAFE either way), so it does not produce a
  false SAFE.
- **Hybrid TNT equivalent in the API and the PDF report.** The derived
  factor is per kilogram of oxidiser, but the endpoint and the report carry
  no oxidiser-mass input, so it is applied to the total propellant mass.
  The result is too high, on the conservative side (example hybrid:
  5.765 kg TNT; about 5.05 kg on the oxidiser mass). The safety panel does
  not evaluate it for hybrids (see above).
- Star and finocyl grains are not exported to CAD (see above).
- The assembly STL is not a closed solid; use STEP for CAD work.

### Not in this release (planned for 3.1 and later)

- C++ solver core; 3D CFD and 3D FEA; combusting (reactive) CFD; modal FEA.
- CAD with hand-drawn level of detail: injector head and dome, flanges and
  bolt circles, O-ring grooves, ports, regenerative cooling channels, true
  port cross-section, closed STL.
- System parts: turbopump, preburner, feed lines, valves, gimbal; exhaust
  plume visuals.
- A more compact map encoding.
- Gas-only two-phase properties for APCP; validity flags on number-only
  structural fields (liquid mass chain, thickness, mass, T/W).

---

## 3.0.0 — Türkçe

*Yayın tarihi: 2026-10-15.*

HRMA 3.0.0, 2.6.26'dan sonraki ilk sürümdür. Uygulamada "2.6.27
(geliştirme sürüyor)" diye duyurulan çalışma bu sürümle çıkar; ayrı bir
2.6.27 hiç yayımlanmadı.

HRMA bir **ön tasarım aracıdır**: gereksinim → motor → analiz → revizyon →
CAD → ayrıntılı analize aktarım. Uçuş yeterlilik aracı değildir. Bu sürümün
ana fikri şudur: her sayı geçerlilik sınırıyla yayımlanır; modelin
dayanamadığı bir hüküm "geçti" gibi gösterilmez, **gerekçesiyle
bekletilir**.

### Motor fiziği

- **Isıl güvenlik hükümlerinde tek izin sıcaklığı basamağı.** Güvenlik analizi ve ısı
  akısı grafiğindeki servis sınırı artık malzemenin izin sıcaklığını ısıl
  modülle aynı yerden okur. Ölçülen etki: paslanmaz çelik 304/316 1143 →
  1073 K, karbon-karbon 2273 → 1920 K; 1,3'lük pay penceresinde böyle bir
  tasarımın genel riski ORTA'dan YÜKSEK'e çıkar. Kaynağı belirtilmemiş ya da
  okunamayan bir cidar sıcaklığı profili artık olumlu ısıl hüküm almaz.
  Isıl panel hükmü veren sınırı adıyla yazar (düz çelikte yanında yazan
  1073 K izin sıcaklığı değil, 811 K yapısal servis sınırı).
- **Hibrit: N₂O sıvı giriş durumu bir girdidir.** Tank sıcaklığı ve
  oksitleyici fazı yanma entalpi dengesine girer (varsayılan: 293,15 K'de
  doymuş sıvı, CoolProp HEOS; NASA RP-1311 §4.1). Örnek hibrit motorda:
  oda sıcaklığı −56,1 K, c* −%1,195, Isp −%1,175. Gaz fazlı oksitleyiciler
  ile LOX, H₂O₂, hava ve alüminyum vakaları değişmez.
- **Hibrit: N₂O doyma kipinde tank basıncı.** Form, modelin gerçekten
  kullandığı tank basıncını (tank sıcaklığındaki doyma basıncı) salt-okur
  gösterir; istek farklı bir değer gönderirse API uyarır. Örnek hibrit:
  55,0 → 50,5 bar. Tank sıcaklığının enjektör plakası ve motor için tek
  varsayılanı var: 293,15 K (plaka 293 K kullanıyordu).
- **Hibrit kamara malzemesi: tek varsayılan.** Kamara malzemesi vermeyen
  istek artık 4130 çeliği yerine formun zaten seçili gösterdiği 304
  paslanmaz çeliği kullanır ve yanıt bunu beyan eder. Tarayıcıda
  dokunulmamış seçici malzeme göndermiyordu; ekran 304 gösterirken hesap
  4130 ile yapılıyordu. Örnek hibrit: en küçük yapısal emniyet katsayısı
  0,836 → 0,232, kuru kütle 85,16 → 96,80 kg.
- **Hibrit enjektör.** Orifis çapı bandının dört ayrı tanımı yerine tek
  tanımı var (0,5–2,5 mm; Sutton, Mishra); kanonik duş başlığı yolu dışındaki
  planlar değişebilir. Kırpılan basınç düşüşüyle hedef debiyi %5'ten fazla
  kaçıran enjektör planı artık "geçti" almaz (`target_flow_not_met`). Chug
  oranının kalıntısı terim terim ayrıştırılır.
- **Hibrit tane segmentasyonu**, çözücünün hiç kullanmadığı bir segment
  sayısı yerine "modellenmedi" diye bildirilir.
- **Katı APCP termokimyası NASA CEA'dan.** APCP referans kaydı CEA denge
  takımıdır (alev sıcaklığı 3614,8 → 3399,65 K, c* 1598,2 → 1585,4 m/s,
  γ 1,1338, M 27,829 kg/kmol); Bartz ısı transferi bağıntısı aynı koşunun
  donmuş oda γ'sını (1,1862) kullanır. Varsayılan APCP motoru: deniz
  seviyesi Isp +%0,81, boğaz ısı akısı −%2,78. İki faz modülü, kayıt
  yoğuşkan fazı zaten içeriyorsa "yalnız gaz" etkin özelliklerini artık
  yayımlamaz (yoğuşkanı iki kez sayardı).
- **Katı sayfa varsayılanları aynı APCP kaydından gelir.** Taze katı
  sayfada: yoğunluk 1850 → 1810 kg/m³, oda sıcaklığı 3200 → 3399,65 K,
  γ 1,25 → 1,1338, c* 1550 → 1585,4 m/s; deniz seviyesi Isp 206,14 →
  217,60 s, ortalama itki 3134,95 → 3236,30 N, itici kütlesi 6,611 →
  6,468 kg. Düzeltilmiş oda sıcaklığıyla grafit nozul artık nozul aşırı
  sıcaklık uyarısı alır.
- **Güvenlik analizi: itici sınıfı motorun kendi iticisinden.** Kaynaklı
  TNT eşdeğeri olmayan sınıflarda (güvenlik panelinde hibrit, KNDX gibi
  şeker iticiler, kara barut) TNT eşdeğeri, patlama mesafesi, parça menzili
  ve tahliye mesafesi kaynağı olmayan bir sayı yerine gerekçesiyle
  "değerlendirilmedi" olur. API ve PDF raporu panelle aynı kuralı izler:
  katı itici sınıfını katalog ailesinden alır (kompozit, çift bazlı), bu
  yüzden KNDX artık kompozit sayılmaz (1,011 kg TNT, 1600 m tahliye, ORTA →
  değerlendirilmedi, DÜŞÜK). Paneldeki örnek hibrit: 5,435 kg TNT ve
  1600 m tahliye → değerlendirilmedi. APCP ve sıvı sonuçları değişmedi.
- **Güvenlik paneli: fiziksel olmayan cidar sıcaklığından ısıl hüküm
  yok.** Soğutmasız hibritte ısı modülü kendi denge cidar sıcaklığını
  fiziksel değil diye imler; panel artık bu sıcaklığı göndermez, ısıl hüküm
  ve basınç-artı-ısıl birleşik emniyet katsayısı gerekçesiyle bekletilir.
  Örnek hibrit: KRİTİK (birleşik emniyet katsayısı 0,713) → ORTA, kısmi.
- **Yapısal hükümler modelin geçerlilik sınırına uyar.** Yapısal model
  geçerlilik aralığının dışındaysa (örneğin çözülen cidar sıcaklığı yapısal
  analize ulaşmıyorsa) onay hükümleri gerekçesiyle bekletilir: uç kapağı
  "boyutlandırıldı ve doğrulandı", boyutlandırma kipindeki onay, analiz
  güvertesindeki hüküm rozeti ve yapısal güvenlik analizinin tasarım hedefi,
  yorulma ve burkulma hükümleri. Sayılar görünür kalır. 52 vakalık önce/sonra
  ölçümünde 23 vaka "GÜVENLİ · ÇOK DÜŞÜK"ten "DEĞERLENDİRİLMEDİ"ye geçti;
  hiçbir sayı değişmedi, hiçbir başarısız hüküm gizlenmedi. Sıvı yapısal
  kartı, geri okunan tasarım emniyet katsayısı hedefini ve işletme çember
  emniyet katsayısını ayrı adlarla gösterir.
- **Analiz güvertesinin yapısal paneli motorun kendi tasarım hedefini
  kullanır.** Güverte malzeme varsayılanı yerine motorun tasarım emniyet
  katsayısı hedefini gönderir ve kaynağını adıyla yazar. Katı örnek: hedef
  4,0 → 3,0, tasarım hedefi hükmü GÜVENLİ · ÇOK DÜŞÜK → KABUL EDİLEBİLİR ·
  DÜŞÜK; sıvı örnek: 3,0 → 2,5, KABUL EDİLEBİLİR · DÜŞÜK → SINIRDA · ORTA.
- **Yapısal FEA yük modeli.** `/api/fea/structural` yakınsak ve ıraksak
  bölümü 1B izantropik statik basınçla yükler (γ motor sonucundan; yedek
  olarak beyanlı sabit oda basıncı), kapalı uç kuvvetini uygular ve her
  koşuda kuvvet dengesini denetler (tolerans uç kuvvetinin 1e-3'ü; tutmazsa
  hüküm bekletilir). Yanıt kapsamı yazar: yalnız basınç yükü; ısıl gerilme
  ve sıcaklığa bağlı dayanım kapsam dışı. Örnek motorlarda en küçük emniyet
  katsayısı: sıvı 2,23 → 3,63 (HRMA'nın artık boyutlandırdığı cidarla,
  aşağıda), hibrit 5,53 → 9,22, katı 1,03 → 2,19; mesnet yerine duyarlı diye
  bekletilen üç hüküm de artık veriliyor.
- **Sıvı motor kamara cidarını HRMA boyutlandırır.** Sıvı sayfası artık
  kaynaksız 5 mm cidar ön-dolgusu koymaz; cidarı motor boyutlandırır
  (örnek: 2 mm).
- **Rejeneratif soğutma: tek sıcaklık sınırı.** Soğutma hükmünün servis
  sınırı, erime sıcaklığı yerine ısıl modüldeki gibi malzemenin izin
  sıcaklığıdır (bakır 1358 → 723 K, Inconel 718 1533 → 977 K); izin ile
  erime sıcaklığı arasındaki cidar artık UYARI değil GÜVENSİZ alır. Tepe
  cidar sıcaklıkları, ısı yükleri ve basınç düşüşleri değişmedi.
- **Rejeneratif soğutma girdileri motordan gelir.** Soğutma paneli artık
  kaynaksız değer ön-doldurmaz (80 kanal, kanal genişliği ve derinliği,
  astar kalınlığı, su soğutucusu, giriş sıcaklığı ve basıncı): her alan
  motorun yayımladığı değeri alır ya da boş ve zorunlu kalır; zorunlu alan
  boşken istek gönderilmez. `/api/regen-cooling`, `n_channels` taşımayan
  isteğe adlı 400 döner. Soğutucu istasyon marşı koşamadığında ısıl hüküm
  sessizce kaybolmaz, bunu bir uyarı söyler.
- **Süperkritik hidrojen soğutması.** Kanal boyutlandırması ve yayımlanan
  soğutucu hızı aynı hidrojen yoğunluğunu kullanır; önceden boyutlandırma
  sıvı yoğunluğu kullanıyordu ve yayımlanan hız, boyutlandırmanın
  tutturduğunu sandığı hedefin yaklaşık dört katıydı. Hız hedefinin kendisi
  Bilinen sınırlamalar'da.
- **Sıvı sayfasında yakıt yoğunluğu.** Yakıt değişince başka yakıtın
  yoğunluğu girdi diye gitmez (örneğin LH2 için RP-1'in 810 kg/m³'ü); elle
  girilen değer korunur, seçili yakıt farklıysa uyarı gösterilir. Basınç
  beslemeli çevrimde turbopompa verimi ve gaz üreteci sıcaklığı
  kullanılmayan girdiler diye listelenir.

### CAD

- **CAD analiz geometrisinden çizilir (tek kaynak).** Bağımsız bir CAD
  denetimi, dışa aktarıcının yer yer analiz edilen motoru değil kendi
  kuralını çizdiğini bulmuştu (yıldız tane düz boru çiziliyordu, itici
  hacmi +%23,3; hibrit nozul eti STEP'te 3 mm, STL'de 7,19 mm; tank hacmi
  1,23 kat). Bunlar düzeltildi.
- **Fail-closed imalat çıktısı.** Yapısal emniyet katsayısı 1'in altındaysa
  ya da yapısal model geçerlilik aralığının dışındaysa her imalat çıktısı
  (STEP, DXF, çizim PDF'i, STL paketi, tek STL, tam paket,
  `/api/export-cad`) sunucuda aynı adlı gerekçelerle reddedilir (örnek
  hibrit: çizim PDF'i, STL paketi ve `/api/export-cad` 200 → 422). CAD
  çekirdeğinin henüz sadık çizemediği yıldız ve finocyl taneler, dairesel
  port diye dışa aktarılmak yerine gerekçesiyle reddedilir.
- **Her dışa aktarım için tek nozul konturu denetimi.** Geri dönen kontur,
  pozitif olmayan ya da okunamayan boğaz eğrilik yarıçapı ya da okunamayan
  kontur açısı, sessiz bir varsayılana (açılarda 30°, 8° ya da 15°) dayanan
  dosya yerine adlı 422 alır; sunucu hatasına yol açan bozuk kontur bloğu da
  422 alır. Katı ve sıvı CAD paketleri motorun yayımladığı nozul konturunu
  çizer; DXF sınıf tablosu sabit sırayla yazılır (zaman damgası dışında her
  koşuda aynı dosya).
- **Tank modeli** beyanlı düz uçlu silindirdir; parça adları kaynağını
  taşır.
- **Pürüzsüz nozul yüzeyi.** STEP'teki nozul, yüze yakın konik yüzey yerine
  aynı kontur noktalarından geçen tek bir B-spline dönel yüzeydir. Boy ve uç
  çapları bit-aynı; boğaz farkı 1e-7 mm'nin altında. Bozuk kontur sunucu
  hatası yerine adlı 422 hatası döndürür. Paket README'si, bir CAD aracının
  bu yüzeyler için varsayılan hacminin %0,04–1,5 sapabileceğini ve HRMA'nın
  nozul kütlesinin dosyadan okunmadığını yazar.

### Fırlatma sahası haritası

- **Ayrıntılı çevrimdışı harita** (yaklaşık 13 MB paketli varlık): ayrıntı
  düzeyli vektör sınırlar ve yakınlaştırdıkça görünen şehir ve ülke
  etiketleri. Etiketler kar ve buz üstünde okunur kalır; bütün küre
  gösterilirken sayıları sınırlanır.
- **Paketli Dünya görüntüsü.** Paketli NASA Blue Marble dokusu (Aralık
  2004, ekvatorda piksel başına yaklaşık 2 km, 1073 karo, 15,9 MB) hiçbir
  ağ isteği olmadan çizilir; çevrimiçi karolar yalnız daha ince ayrıntı için
  ve yalnız aşağıdaki anahtar açıkken istenir. Harita notu, vektör kıyı
  çizgisi ile görüntü arasındaki ölçülmüş kaymayı yazar (Kennedy kıyısında
  NASA GIBS karosuna karşı: medyan 598 m, 90. yüzdelik 1,3 km).
- **Yer adları**, listelenmiş kısa bir ad kümesinde Türkiye'nin resmî
  kullanımına uyar (örneğin *Türkiye*, *Güney Kıbrıs Rum Yönetimi*,
  *Elazığ*, *Akmescit*); Kırım Ukrayna'nın parçası olarak gösterilir. Öteki
  bütün adlar Natural Earth 5.1.2 ile aynıdır; düzeltmeler haritanın künyesine
  yazılır.
- **Uydu görüntüsü için gizlilik anahtarı.** Görüntü karolarının indirilmesi
  **varsayılan olarak kapalıdır**. Siz açana kadar sunucu dışarıya hiç istek
  atmaz; yerel önbellekteki karolar yine gösterilir.

### Güvenlik

- Yerel API köken kapıları sıkılaştı: başka bir yerel porttaki sayfa yan
  etkili GET uçlarını artık tetikleyemez; portsuz Origin sunucunun gerçek
  portuyla denetlenir.
- İstek gövdesi: her uç için tek 32 MiB sınırı, gövde tamponlanmadan önce
  web sunucusunda uygulanır (sınırı aşan istek JSON 413 alır); konfigürasyon
  ve bileşim listelerinde istek başına kalem sınırı; en çok 100 eşzamanlı
  bağlantı.
- İçerik Güvenliği Politikası'na `object-src 'none'` ve `base-uri 'none'`
  eklendi. Sunucu ve hata metinleri sayfaya girmeden önce kaçışlanır.
- Yükleme ekranları (STEP, OpenRocket `.ork`, motor dosyası, CSV) dosyayı
  göndermeden önce boyut sınırını denetler; sınır sunucudan okunur.
  Doğrulama panelinin yeniden karşılaştırması da denetler; sınırı aşan
  istek (413) okunur bir iletiyle gösterilir.
- Otomatik API bulandırma (fuzz) koşusu (104 uç yöntemi üstünde 3090 istek)
  456 bulgudan 0'a indi: bozuk girdi artık sunucu hatası yerine gerekçeli
  400/422 alır.
- Dışa aktarım uçları bozuk bir iç blokta artık çökmez. İhracat yükünün
  bir iç bloğu (örneğin `design_summary`, `structural_analysis`,
  `heat_transfer_analysis.wall_analysis`, `grain_design`) sözlük yerine
  metin ya da liste gelince dokuz dışa aktarım ucu HTTP 500 veriyordu
  (ölçüldü: 10 720 isteğin 108'i). Artık alanın tam yolunu adlandıran 422
  `invalid_export_geometry` döner; okunamayan `nozzle_angles` bloğu nozul
  konturu kapısının reddini alır. STL paketi ucu, boğaz ya da çıkış çapı
  yayımlanmamışsa 500 yerine montaj üreticisinin adlı reddini döndürür
  (422, `/api/export-cad` gibi).

### Arayüz

- Grafik ve panel metinleri arayüz dilini izler (Türkçe/İngilizce).
- Kararlılık ve geçici rejim panelleri sayılarının nereden geldiğini
  gösterir.
- **OpenRocket köşesi:** OpenRocket özellikleri sağ kenar çubuğunda tek bir
  sekmede toplandı. RASP motor adı kasa çapı yerine itki sınıfı harfi ile
  ortalama itkiden oluşur (thrustcurve.org biçimi); varsayılan motor adı
  OpenRocket okurken artık kırpılmıyor.
- Bağlantısız `/simple` ve `/uzaytek` sayfaları kaldırıldı.
- Eski bir sürümle kaydedilmiş proje uyarısı arayüz dilini izler. CFD
  süre notu, besleme sistemi grafik etiketleri ve yeni "Oksitleyici tankı
  (gerekli basınç)" etiketi Türkçedir; Türkçe arayüz "nozzle" için her
  yerde tek terim (nozul) kullanır.
- FEA paneli yük modelini (basınç dağılımı, kapalı uç kuvveti, kapsam,
  kuvvet dengesi) gösterir; yük uygulanan uç bandındaki tepeyi hüküm değil
  tanı diye işaretler.
- Katı uç, motor iticisini itici adından ya da yanma hızı ön ayarından
  aldığında artık "APCP, uç varsayılanı" beyan etmez (örnek KNDX motoru);
  sayılar değişmedi.
- Türkçe ve İngilizce kullanma kılavuzlarına (PDF) yeni ekran görüntüleriyle
  v3.0 bölümleri eklendi: bekletilen hükümler, ısıl sonuçlar, panel
  künyeleri, hibrit uyarıları, CAD dışa aktarım retleri ve harita.
- Türkçe kipte artık İngilizce kalan metin ve nokta ondalık yok: katı
  Yapısal sekmesi (risk sınıfları, kapak cıvatası notu), analiz
  güvertesinin yapısal ve ısıl panelleri, fırlatma sahasında araç
  künyesi ve yükleme uyarıları, belirsizlik panelinin koşulları ve hibrit
  uyarılarındaki malzeme adları; yüzde Türkçe biçimde (%16,2).
- Isı modülü kendi denge cidar sıcaklığını fiziksel değil diye
  işaretlediğinde güvenlik paneli, ısıl eksenin bu yüzden
  değerlendirilmediğini söyler (önceden eksik girdi gibi görünüyordu).
- Belirsizlik analizi: sıfır çap girdisi, motor hesabında olduğu gibi
  "otomatik" demektir; örnek hibrit motorun belirsizlik koşusu önceden
  `non_physical_uncertainty_input` ile düşüyordu.
- CFD süre notu: viskoz koşu artık viskoz en kötü hâl tablosunu söyler
  (önceden viskozsuz değeri söylüyordu; örneğin yüzlerce saniye süren
  koşularda 19,9 s). İki tablo tek protokolle yeniden ölçüldü (yineleme
  tavanı, şoklu geri basınçlı vaka, en az iki tekrar); varsayılan seviye
  numba olmadan 18,5 s ölçüldü. Viskoz tablo yüklü makineden gelir ve
  temkinli bir üst sınırdır; not bunu söyler.

### Kararlılık

- Önbellekteki bir NASA CEA nesnesi, RocketCEA'nın kendi önbelleği
  boşaltıldıktan sonra yeniden kullanılabiliyordu; bu, bazı sıvı motor
  koşularını kendinden önce ne koştuğuna göre düşürüyordu. Önbellek kaydı
  artık denetlenip yeniden kurulur.
- NASA CEA çağrıları ortak kilidin dışında koşuyordu. Dört paralel iş
  parçacığında 5 koşunun 5'i sessizce yanlış sayı döndürdü (örneğin bir
  etanol vakasında deniz seviyesi Isp 234,909 → 200,404 s). Çağrılar artık
  aynı kilidi tutar; seri sonuçlar bit-aynı. RocketCEA kuruluyken bir çağrı
  başarısız olursa tablo verisine geçiş sessiz olmaz, uyarıyla bildirilir;
  sıvı motor bunu RocketCEA yok diye değil, başarısız çağrı diye bildirir.
  Yalıtılmış NASA CEA veri dizini kullanılmadan önce denetlenir, başka bir
  bileşen onu kaydırmışsa yeniden sabitlenir.

### Önceki kampanya (2.6.27 diye duyurulan)

Bu sürümde ayrıca şunlar var; her birinin önce/sonra sayıları uygulama
içi notlarda: ablasyon fiziği yeniden kuruldu (üfleme blokajı sabit 0,5
yerine B′'den çözülür; yüzey sıcaklıkları düzeltildi); sayfa artık katalog
yanma hızını ezmiyor; basınçlandırıcı boyutlandırmasında gerçek gaz; hibrit
patlayıcı eşdeğeri tablodan okunmaz, türetilir; PDF raporunun güvenlik
bölümü besleniyor; sıvı motorda su koçu (2 → 7 itici), dump soğutma ve güç
dengesi; FEA köprüsünde kapama tabanı payı ve ince cidar uyarısı; burkulma
zarfı ve kopma basıncı adı; KNDX ve KNSB termokimyası CEA tabanında; boş
form alanları artık gönderilmez ve her uç uyguladığı varsayılanları beyan
eder.

### Bilinen sınırlamalar

- **Geri basınçlı 2B CFD** (`POST /api/cfd/nozzle`, `Pb_Pa`): çıkış sınır
  koşulu, akışın ters döndüğü hücrelere de geri basıncı dayatır. Şoklu,
  aşırı genişlemiş vakalarda ölçüldü: 42 koşunun 22'sinde son alanda çıkışta
  geri akış var. Bu vakaların hepsi zaten "yakınsamadı / plato" ve `suspect`
  ayrılma hükmüyle döner, hiçbiri doğrulanmış diye sunulmaz; bu koşularda
  çıkış bölgesindeki duvar basıncını ve ayrılma çıktısını nitel kabul edin.
- **Süperkritik hidrojen soğutucu hızı.** Kanal boyutlandırması 40 m/s
  sıvı soğutucu hız hedefini (NASA SP-8087) süperkritik hidrojene de
  uygular; hidrojene özgü hedef 3.1'e planlandı. Sonuç güvenli yönde sapar
  (daha derin kanal, daha düşük soğutucu tarafı ısı transferi, daha sıcak
  öngörülen cidar; örnek LH2 varyantı: tepe sıcak cidar 1387 K yerine
  1478 K, iki durumda da GÜVENSİZ), yani yanlış bir GÜVENLİ üretmez.
- **API ve PDF raporunda hibrit TNT eşdeğeri.** Türetilmiş çarpan kilogram
  oksitleyici başınadır, ama uç ve rapor oksitleyici kütlesi girdisi
  taşımadığı için toplam itici kütlesine uygulanır. Sonuç ihtiyatlı yönde
  fazladır (örnek hibrit: 5,765 kg TNT; oksitleyici kütlesiyle yaklaşık
  5,05 kg). Güvenlik paneli hibritte bunu değerlendirmez (yukarıya bakın).
- Yıldız ve finocyl taneler CAD'e aktarılmaz (yukarıya bakın).
- Montaj STL'i kapalı bir katı değildir; CAD işi için STEP kullanın.

### Bu sürümde yok (3.1 ve sonrasına planlandı)

- C++ çözücü çekirdeği; 3B CFD ve 3B FEA; yanmalı (reaktif) CFD; modal FEA.
- Elle çizilmiş ayrıntıda CAD: enjektör kafası ve domu, flanşlar ve cıvata
  dairesi, O-ring kanalları, portlar, rejeneratif soğutma kanalları, gerçek
  port kesiti, kapalı STL.
- Sistem parçaları: turbopompa, ön yakıcı, besleme hatları, valfler,
  gimbal; egzoz plümü görselleri.
- Daha sıkı harita kodlaması.
- APCP için yalnız gaz iki faz özellikleri; yalnız sayı taşıyan yapısal
  alanlarda (sıvı kütle zinciri, kalınlık, kütle, T/W) geçerlilik bayrakları.

---

Earlier versions: see `packaging/release_notes_v*.md` and the in-app
Release Notes window. · Önceki sürümler: `packaging/release_notes_v*.md`
ve uygulama içi Sürüm Notları penceresi.
