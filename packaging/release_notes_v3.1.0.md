<!--HRMA-LANG:en-->
# HRMA v3.1.0 — the complete engine in 3D, flow, stress and design search

*Released 2026-12-26.*

HRMA 3.1.0 shows the complete engine: the 3D model on screen and the STEP file you download from it are the same solids, down to the seals and the bolts. It adds flow, 3D stress, stability, start-up and turbopump calculations and a search from a mission to an engine; each states what it was compared with. Some numbers change because a formula, a coefficient or an assumption was corrected.

## Highlights

- **Liquid engines on a Mac.** On Macs without the Homebrew gcc package, 3.0.7 could not load NASA CEA, so pump-fed LOX/RP-1 engines such as the example were not calculated; 3.1.0 corrects this and needs macOS 12 or later.
- **Security fix.** The fuel name in a project file from someone else could run as code on the old solid page; it is now plain text.
- **New screens.** The opening, motor, flight, analysis, design, formula, guide and settings pages are new, in Turkish and English. The earlier motor pages open from the project menu.
- **The complete engine.** Injector holes in the solver’s own pattern, cooling channels, flanges, bolts, seals, insulation, throat insert and igniter; liquid engines also carry lines, valves, gimbal and turbopumps. The STEP file of the 3D view holds all of it. The files in the export panel (STEP and STL package, DXF, drawings) cover the main parts. A part that cannot be built is left out and named with its reason.
- **Vehicle mass and flight.** You enter the airframe mass and the payload; the engine and its tank come from the calculation. A vehicle lighter than its own engine is not flown, and the least mass needed is given.
- **From a mission to an engine.** Enter a payload and an altitude, or a thrust and a burn time: the engine solvers size the candidates, rejected ones show their reason, and the chosen one opens on its own page. A manual search can still find a lighter one.
- **Parametric sweeps.** One or two variables, as curves or as a contour map with the allowed region; the point you pick can be applied to the engine.
- **Nozzle flow in 2D and 3D.** The gas flow is solved on the engine’s own contour; the 3D result is drawn only when it agrees with the 2D one. The largest 2D difference from the measured wall pressure of a published test nozzle is 6.5 %. Wall friction comes from a separate run that resolves the wall layer; 3.0.7 showed about 100 times too little. Wall heat flux could not be validated and is not shown.
- **Jet and nozzle clusters.** The jet of one or several nozzles is solved in 3D. The result is indicative; no number is given if the flow has not settled.
- **Flow in the chamber.** The mixing from the injector to the throat is solved for liquid engines and single-port hybrids. The liquid spray is not solved, and the engine result does not use the mixing efficiency.
- **Flow inside several ports.** The 3D flow in a ring of round ports or a wagon wheel gives the flow share and the pressure drop of each port. Wall friction is not computed; a run can take several minutes.
- **Combustion view, a preliminary study.** The flame in the port of a hybrid engine, with detailed chemistry; it changes no number of the engine. In a published test chamber the calculated wall heat was 1.4 to 1.9 times the measured value.
- **Combustion stability.** The chamber modes are ranked with their growth band, and baffles or resonators are sized. The band is wide, so no stable or unstable verdict is given.
- **Start, shutdown, throttling and restart.** Pressure and thrust over time from your valve times and ignition delay, the lowest thrust and the number of ignitions. There is no published data to check deep throttling and restart.
- **3D stress and natural frequencies.** Cooling channel wall, injector plate, oxidiser dome, bolted flange and gimbal lug are solved in 3D next to the closed-form value; a quantity that moves by more than 5 % between two meshes gets no verdict. The natural frequencies have not been checked against a vibration test.
- **Firing life of a cooled liner.** Given separately from the pressure check. For NASA test chambers the life band was conservative or within a factor of 2 in two copper alloys and 5 times too long in Zr-Cu; its lower end carries that factor.
- **Hybrid port layouts.** Single port, ring of round ports, wagon wheel, double D or star; your choice is used in the thrust curve, the 3D model and the project. The strength of the fuel left between the ports is an estimate with no test behind it.
- **Hybrid manufacturing plan and N₂O tank check.** Stock, operations and hours for each part, with a total cost when every price is known. A separate button solves the N₂O tank discharge without assuming equilibrium; it missed its criteria for a 25 mm test tank.
- **Solid motors.** The aft closure is held by a retaining ring or by bolts: HRMA picks the lighter joint that meets every limit, or you choose. The throat diameter can be an input. The two-phase loss of potassium nitrate–sugar propellants is shown as a band and is not subtracted from Isp.
- **Liquid cycles and turbopumps.** Electric pump (with your motor and battery data), expander bleed, and one to eight chambers on one turbopump; a card draws the cycle. Pump, turbine, shaft, lines and bellows get a preliminary sizing and every failed check is listed. The calculated critical speed of the RL10 fuel shaft is 38 % low.
- **Hand-off to analysis programs.** Mesh, loads, materials and results are written as Abaqus/CalculiX, ANSYS and Nastran input files. The CalculiX files were solved and compared; the other two have not been tried.
- **Launch Site globe.** Cities, city lights from a NASA satellite survey, and a day/night boundary that follows the launch time.
- **Assistant panel.** With your own Claude or ChatGPT subscription and the provider’s program (Claude Code or Codex) installed, you can ask about the open engine and have it changed. You sign in on the provider’s side, and a tool call that writes waits for your approval.
- **Formulas and user guide.** In 3.0.7, 37 of the 146 formulas were written incorrectly on the page; the calculations were right. They are corrected and compared numerically with the program.
- **No files from an invalid engine.** An engine that did not converge, or whose structural safety factor is below 1, gives no manufacturing files; the reason is shown.
- **DXF dimension texts.** Linked dimension texts were 100 times too large in 3.0.x; the geometry was right.

## Numbers that change

Old value (3.0.7) → new value, both computed with the same inputs.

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

## Known limits

- Buckling of the nozzle wall is not calculated.
- In some liquid engines the oxidiser inlet does not fit on the dome; the head then gets a flat closure and the reason is written.
- In staged combustion the holes for the turbine gas are not sized; HRMA gives the area the gas needs.
- For RP-1 at low flow, as in small engines, the real wall can be hotter than the headline value; read the range next to it.
- The chill-down of a cryogenic dome before ignition is not calculated: check that the bolts keep their preload when the flange is cold.
- Methane and hydrogen engines can take about a minute to calculate, and a closed expander cycle near 100 kN can be refused.

## Updating

- The in-app update takes about 4 minutes. Do not open HRMA until it has finished.
- Projects saved with 3.0.0 to 3.0.7 open in 3.1.0, and HRMA says which numbers changed. A project keeps the coefficients stored in it: an HTPB project with the old regression pair gives its old result, and HRMA says so. Calculate saved engines again before you use their numbers.

<!--HRMA-LANG:tr-->
# HRMA v3.1.0 — motorun tamamı 3B, akış, gerilme ve tasarım araması

*Yayın tarihi: 2026-12-26.*

HRMA 3.1.0 motorun tamamını gösterir: ekrandaki 3B model ile ondan indirdiğiniz STEP dosyası contalara ve cıvatalara kadar aynı katılardır. Akış, jet, 3B gerilme, kararlılık, ateşleme ve turbopompa hesapları ile görevden motora arama eklendi; her biri neyle karşılaştırıldığını yazar. Bir formül, katsayı ya da kabul düzeltildiği için bazı yayımlanmış sayılar değişir.

## Öne çıkanlar

- **Mac’te sıvı motor.** Homebrew gcc paketi olmayan Mac’lerde 3.0.7 NASA CEA’yı yükleyemiyor, bu yüzden örnekteki gibi turbopompalı LOX/RP-1 motorları hesaplamıyordu; 3.1.0 bunu düzeltti ve macOS 12 ya da üstünü ister.
- **Güvenlik düzeltmesi.** Başkasından gelen proje dosyasındaki yakıt adı eski katı sayfasında kod olarak çalışabiliyordu; artık düz metindir.
- **Yeni ekranlar.** Açılış, motor, uçuş, analiz, tasarım, formül, kılavuz ve ayar sayfaları yeni; Türkçe ve İngilizce. Önceki motor sayfaları proje menüsünden açılır.
- **Motorun tamamı.** Çözücünün kendi deseniyle enjektör delikleri, soğutma kanalları, flanşlar, cıvatalar, contalar, yalıtım, boğaz eki ve ateşleyici; sıvı motorda hatlar, vanalar, gimbal ve turbopompalar da vardır. 3B görünümden inen STEP dosyası bunların hepsini taşır. Dışa aktarma panelindeki dosyalar (STEP ve STL paketi, DXF, teknik resim) ana parçaları kapsar. Kurulamayan parça çizilmez, adı ve nedeni yazılır.
- **Araç kütlesi ve uçuş.** Siz gövde kütlesini ve faydalı yükü girersiniz; motor ve tankı hesaptan gelir. Kendi motorundan hafif araç uçurulmaz, en az kaç kg gerektiği yazılır.
- **Görevden motora.** Yük ve irtifa ya da itki ve süre girilir: adaylar motor çözücüleriyle boyutlanır, elenenlerin nedeni yazılır, seçilen aday kendi sayfasında açılır. Elle aramayla daha hafifi bulunabilir.
- **Parametrik tarama.** Bir ya da iki değişken; eğriler ya da izin verilen bölgeyi gösteren eş yükselti haritası. Seçtiğiniz nokta motora uygulanabilir.
- **Nozulda 2B ve 3B akış.** Gaz akışı motorun kendi konturunda çözülür; 3B sonuç yalnız 2B çözümle uyuşursa çizilir. 2B’de, yayımlanmış bir deney nozulunun ölçülen duvar basıncıyla en büyük fark %6,5’tir. Cidar sürtünmesi, cidar tabakasını çözen ayrı bir koşudan gelir; 3.0.7 yaklaşık 100 kat az gösteriyordu. Duvar ısı akısı doğrulanamadı ve gösterilmez.
- **Jet ve nozul demeti.** Tek nozulun ya da yan yana nozulların jeti 3B çözülür. Sonuç yön göstericidir; akış oturmadıysa sayı verilmez.
- **Oda içi akış.** Sıvı motorda ve tek portlu hibritte enjektörden boğaza karışım çözülür. Sıvı püskürtme çözülmez ve motorun sonucu karışma verimini kullanmaz.
- **Çok portun içindeki akış.** Daire halkası ve vagon tekerinde portların içindeki 3B akış, port başına debi payını ve basınç düşümünü verir. Duvar sürtünmesi hesaplanmaz; koşu birkaç dakika sürebilir.
- **Yanma görünümü, ön çalışma.** Hibrit motorun portundaki alev, ayrıntılı kimyayla; motorun hiçbir sayısını değiştirmez. Yayımlanmış bir deney odasında hesaplanan duvar ısısı ölçülenin 1,4 ile 1,9 katıdır.
- **Yanma kararlılığı.** Oda kipleri büyüme bandıyla sıralanır, bölme ya da rezonatör boyutlanır. Bant geniştir; bu yüzden kararlı ya da kararsız hükmü verilmez.
- **Ateşleme, kapatma, kısma ve yeniden ateşleme.** Girdiğiniz vana süreleri ve ateşleme gecikmesiyle basınç ve itki, en düşük itki ve ateşleme sayısı. Derin kısma ve yeniden ateşlemeyi sınayacak yayımlanmış veri yoktur.
- **3B gerilme ve doğal frekans.** Soğutma kanalı cidarı, enjektör plakası, oksitleyici kubbesi, cıvatalı flanş ve gimbal kulağı 3B çözülür, kapalı form değeri yanında durur; iki ağ arasında %5’ten çok oynayan büyüklüğe hüküm verilmez. Doğal frekanslar titreşim deneyiyle karşılaştırılmadı.
- **Soğutmalı astarın ateşleme ömrü.** Basınç denetiminden ayrı verilir. NASA deney odalarında ömür bandı iki bakır alaşımında temkinli ya da 2 kat içinde, Zr-Cu’da 5 kat uzun çıktı; bandın alt ucu bu payı taşır.
- **Hibrit port düzeni.** Tek port, daire halkası, vagon tekeri, çift D ya da yıldız; seçtiğiniz düzen itki eğrisinde, 3B modelde ve projede kullanılır. Portlar arasında kalan yakıtın dayanımı kestirimdir, arkasında deney yoktur.
- **Hibrit imalat planı ve N₂O tankı denetimi.** Her parça için ham malzeme, işlem ve süre; bütün fiyatlar bilinince toplam maliyet. Ayrı bir düğme N₂O tankının boşalmasını denge varsaymadan çözer; 25 mm çaplı deney tankında ölçütlerini tutmadı.
- **Katı motorlar.** Arka kapak segmanla ya da cıvatayla kapanır: HRMA bütün sınırları tutan hafif birleşimi seçer ya da siz belirlersiniz. Boğaz çapı girdi olabilir. Potasyum nitrat–şeker yakıtların iki fazlı kaybı bant olarak gösterilir, Isp’den düşülmez.
- **Sıvı çevrimleri ve turbopompa.** Elektrikli pompa (motor ve batarya verisi sizden), açık genleştirici çevrim ve tek turbopompada birden sekize kadar oda; bir kart çevrimi basınç, sıcaklık ve debileriyle çizer. Pompa, türbin, mil, hatlar ve körük ön boyutlandırılır, tutmayan her denetim listelenir: RL10 yakıt milinin kritik devri %38 düşük hesaplanır.
- **Analiz programlarına aktarım.** Ağ, yük, malzeme ve sonuçlar Abaqus/CalculiX, ANSYS ve Nastran girdi dosyaları olarak yazılır. CalculiX dosyaları çözülüp karşılaştırıldı; öteki ikisi o programlarda denenmedi.
- **Fırlatma Sahası küresi.** Şehirler nüfuslarına göre görünür, gece yüzünde NASA uydu ölçümünden şehir ışıkları vardır, gece/gündüz sınırı fırlatma saatini izler.
- **Yapay zekâ paneli.** Kendi Claude ya da ChatGPT aboneliğiniz ve sağlayıcının kurulu programıyla (Claude Code ya da Codex) açık motor hakkında soru sorabilir, motoru değiştirtebilirsiniz. Giriş sağlayıcının tarafında yapılır; yazan araç çağrısı onayınızı bekler.
- **Formüller ve kılavuz.** 3.0.7’de 146 formülün 37’si sayfada yanlış yazılmıştı; hesaplar doğruydu. Düzeltildi ve programla sayısal olarak karşılaştırıldı.
- **Geçersiz motordan dosya çıkmaz.** Çözümü yakınsamayan ya da yapısal emniyet katsayısı 1’in altında kalan motor imalat dosyası vermez; neden yazılır.
- **DXF ölçü yazıları.** 3.0.x’te bağlı ölçü yazıları 100 kat büyüktü; geometri doğruydu.

## Değişen sayılar

Eski değer (3.0.7) → yeni değer; ikisi de aynı girdilerle hesaplandı.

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

## Bilinen sınırlar

- Nozul cidarının burkulması hesaplanmaz.
- Bazı sıvı motorlarda oksitleyici girişi kubbeye sığmaz; baş taraf o zaman düz kapak alır ve nedeni yazar.
- Kademeli yanmada türbin gazının delikleri boyutlandırılmaz; HRMA bunu söyler ve gazın istediği alanı yazar.
- Küçük motorlardaki gibi düşük debili RP-1’de gerçek cidar manşetteki değerden sıcak olabilir; yanındaki aralığı okuyun.
- Kriyojenik kubbenin ateşlemeden önceki soğuması hesaplanmaz: flanş soğukken cıvataların ön yükünü ayrıca denetleyin.
- Metan ve hidrojen motorunun hesabı bir dakikaya yakın sürebilir; 100 kN dolayında kapalı genleşmeli çevrim reddedilebilir.

## Güncelleme

- Uygulama içi güncelleme yaklaşık 4 dakika sürer. Bitene kadar HRMA’yı açmayın.
- 3.0.0 ile 3.0.7 arasında kaydedilen projeler 3.1.0’da açılır ve hangi sayıların değiştiği yazılır. Proje, içinde yazılı katsayıları korur: eski gerileme çiftini taşıyan HTPB projesi eski sonucunu verir ve HRMA bunu söyler. Kayıtlı motorların sayılarını kullanmadan önce yeniden hesaplayın.
