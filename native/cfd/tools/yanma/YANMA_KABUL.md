# Yanmalı akış çekirdeği: kabul ölçütleri (22 Ara 2026)

Bu dosya HİÇBİR sonuç görülmeden yazıldı ve ilk olarak commit'lendi. Tutmayan ölçüt gevşetilmez; adıyla "KALDI" yazılır.
Sınama gazı (`rx_testgas.hpp`) sabit cp'li türler ve tek adımlı Arrhenius'tur; gerçek yakıt verisi değildir.

| No | Vaka | Ölçüt |
|---|---|---|
| R1 | Tek tür, tepkimesiz: mevcut 2B `EulerAxisym` ile aynı ızgara, durum ve sınır (kalıntı ve 20 adım; iki akı biçimi) | en büyük fark / en büyük \|değer\| ≤ 1e-12 (değişken başına) |
| R2 | Türler arası temas yüzeyi taşınımı (γ ve R farklı, sıcaklık sıçramalı; 1B periyodik, bir tam tur), çift akı | basınçta göreli sapma ≤ 1e-10; hızda göreli ≤ 1e-10. Korunumlu biçimin sapması yanına yazılır (ölçüt yok) |
| R3 | ΣY ve pozitiflik (rastgele başlangıç, şoklu ve tepkimeli) | \|ΣY − 1\| ≤ 1e-12; Y ≥ 0; −1e-12'den küçük Y adlı istisna |
| R4 | İki gazlı şok tüpü, kesin Riemann çözümü (γ_L ≠ γ_R, R_L ≠ R_R), 400 hücre | L1(ρ)/ρ_L ≤ 0,01; yıldız basıncı ve hızı ≤ %1; 100→400 hücrede L1 mertebesi ≥ 0,7 |
| R5 | Difüzyon analitiği (eş molekül kütleli iki tür, kosinüs kipi sönümü; sabit ρD) | 64 hücrede genlik hatası ≤ %1; 32→64→128 mertebesi ≥ 1,8 |
| R6 | Σ difüzyon akısı (molekül kütleleri farklı 4 tür, eğri ağ) | en büyük \|ΣJ_s\| / en büyük \|J_s\| ≤ 1e-13 |
| R7 | Tek boyutlu tepkimeli dalga, Chapman–Jouguet hızı (tepken ve ürünün γ'sı farklı) | hız hatası ≤ %1 |
| R8 | Burke–Schumann eş eksenli difüzyon alevi (varsayımları sağlayan kurulum: eş özellik, düzgün hız, zayıf ısı) | alev boyu ⟷ seri çözümü ≤ %5 (en ince ağda); ağ inceldikçe hata azalır |
| R9 | Korunum: kapalı kutuda tepkimeli akış | öğe (kütle grubu) göreli ≤ 1e-12; enerji korunumlu biçimde ≤ 1e-12. Çift akının enerji kaybı ölçülür ve yazılır (ölçüt yok) |
| R10 | Korunum: kararlı açık sistem, korunumlu biçim (giren − çıkan) | öğe ve enerji akı dengesi, giren akının ≤ 1e-6'sı |
| R11 | Düşük Mach: Gresho girdabı (düzlemsel, 40×40 hücre, t = 1 dönüş/2π·…; Mach 0,1 ve 0,01) | düzeltmesiz kinetik enerji kaybı Mach düşünce büyür; düzeltmeli kayıp Mach 0,01'de düzeltmesizin ≤ 1/3'ü |
| R12 | Viskoz terim: Hagen–Poiseuille alanında ayrık kalıntı | iç hücrelerde ∂(ρu_z)/∂t = −4μU/R² ile ≤ %1; mertebe ≥ 1,8 |
| R13 | Üflemeli duvar: kütle ve öğe akısı | hücreye giren kütle = ṁ″·A, göreli ≤ 1e-12; duvar bileşimi film dengesini ≤ 1e-12 sağlar |
| U1 | Uygulama: hibrit port sınır tabaka alevi, Marxman benzerliği | karşılaştırma tablosu; ÖLÇÜT YOK, fark ve nedenleri yazılır. Hedef: alev hız oranı u_f/u_e farkı ≤ %15 (tutmazsa adıyla) |

Fail-closed: NaN, ρ ≤ 0, p ≤ 0, bozuk şekil, tür sayısı aşımı, aralık dışı sıcaklık → adlı istisna.
Yapılar: hepsi `ref` ve `debug` (ASan + UBSan + kayan nokta tuzağı); sonluluk ve R1–R3 `fast`'ta da.

R11 zamanı: Gresho girdabının en hızlı halkasının bir dönüşü (t = 2π·0,2 / 1 = 1,2566, birim hızla).
