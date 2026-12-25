# Gerçek kimyalı yanmalı akış: kabul ölçütleri (22 Ara 2026)

Bu dosya HİÇBİR sonuç görülmeden yazıldı ve ilk olarak commit'lendi. Tutmayan ölçüt gevşetilmez; adıyla "KALDI" yazılır.
Gaz ve tepkime `chem::Chemistry` (mekanizma dosyaları `hrma/chemistry/data/`). Kıyas: Cantera, AYNI mekanizma dosyasından (`tests/chemistry/cantera_bridge.py`).

| No | Vaka | Ölçüt |
|---|---|---|
| G1 | Bağlama: hücre kimyası (adım ipucu, 1e-3 / 1e-9) ⟷ `Chemistry.advance` sıkı tolerans, sabit hacim tutuşma | akışsız kutuda son T göreli ≤ 1e-3; öğe ≤ 1e-12 |
| G2 | Fail-closed: taşınım verisi olmayan ya da aralık dışı sıcaklıklı çağrı | adlı istisna |
| G3 | Maliyet: µs/hücre/adım; ipuçlu ⟷ ipuçsuz, soğuk ⟷ alev hücresi | ölçülür, yazılır (ölçüt yok) |
| C1 | 1B H₂/O₂ (O/F stokiyometrik, 1 bar, 300 K) Chapman–Jouguet hızı, iki akı biçimi; başvuru: Cantera denge Hugoniot'unda en küçük dalga hızı | \|D/D_CJ − 1\| ≤ %1 |
| C2 | Aynı koşuda dalganın ardındaki CJ sıcaklığı (kapalı uçtan gelen genişleme nedeniyle yalnız tepe ardı) | yazılır (ölçüt yok) |
| A1 | Karşı akışlı CH₄/O₂ difüzyon alevi, 1 bar (`ch4o2_skeletal17`), eksen üstü çözüm ⟷ Cantera `CounterflowDiffusionFlame` (karışım ortalamalı) | sıcaklık tepesi ≤ %2; H₂O, CO₂, CO, H₂, OH tepe Y'si ≤ %5; tepe konumu ≤ 1 hücre + aralığın %2'si |
| A2 | Aynı alevde kütle ve öğe akı dengesi (giren − çıkan) | ≤ 1e-3 (kararlı duruma yakınsama ölçüsü de yazılır) |
| P1 | Hibrit port, N₂O/C₂H₄ (`n2o_c2h4_skeletal21`), örnek motorun akısı ve basıncı; karışım uzunluğu türbülansı; gerileme duvar ısı dengesinden | karşılaştırma tablosu: Marxman, örnek motorun gerileme yasası, laminar sınama gazı. HEDEF: ṙ ⟷ Marxman 0,5–2 kat içinde (tutmazsa adıyla) |
| P2 | Karışım uzunluğu, tepkimesiz tam gelişmiş boru (Re ≈ 1e5): sürtünme katsayısı ⟷ Prandtl–Kármán | ≤ %5 |
| P3 | Portta kütle ve öğe dengesi | ≤ 1e-2, yazılır |
| W1 | Ön koşullama: kararlı çözüm, ön koşulsuz aynı akıyla aynı | T, u, Y farkı ≤ 1e-6 (göreli, iki koşu da 1e-8 değişime yakınsayınca) |
| W2 | Ön koşullama: Mach 0,01 vakasında aynı değişime adım sayısı | ≥ 5 kat az |
| W3 | Akı (AUSM⁺-up) tek gazlı düzgün akışta kesin korur | kalıntı ≤ 1e-12 |

Sıra: G → C → W → A → P (düşük Mach'ta A ve P'nin süresi W'ye bağlı). Süre yetmezse yapılmayan satır raporda "yapılmadı" diye durur.
Yapılar: kısa sınamalar `ref`, `debug` (ASan + UBSan + kayan nokta tuzağı) ve `fast`; uzun koşular yalnız `fast`.
