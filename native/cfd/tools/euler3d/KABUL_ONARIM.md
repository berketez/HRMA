# 3B çözücü onarımı (C3) — kabul ölçütleri (koşumdan ÖNCE yazıldı, 23 Ara 2026)

Kaynak: C3 görev kartı; dünkü tutmayanlar `KABUL_3B.md` (L2, S2) ve `../ns3d/KABUL_NS3D.md` (V1 enerji, V3 ρ/p, N1).
Tutmayan ölçüt gevşetilmez; raporda adıyla ve bulunan köküyle yazılır. "Mertebe": r = 2 ağ dizisinin son çifti.

| No | Ölçüt | Sınır | Yapı |
|---|---|---|---|
| R1 | Gerçek viskoziteli HRMA sıvı nozulu dilimi, SA, duvar 2000 K, 240×32×2, ilk hücre 10 µm: maks(yoğunluk, ρν̃ kalıntısı) | ≤ 1e-8 | fast |
| R1b | Aynı koşu, ilk hücre 1 µm (üründe istenen ağ), 120 istasyon | ≤ 1e-8 | fast |
| R1c | Kök kanıtı: takılma hangi terim kapatılınca kalkıyor (sınırlayıcısız, dondurulmuş, düzgün; SA kapalı) | ölçüm tablosu; tek terim ayrışmalı | fast |
| R2 | Tam çevre O-H lülesi ⟷ aynı duvar kapanışlı 2B, aynı çözünürlük: duvar basıncı, istasyon başına en büyük fark; 60×12 ve 120×24 | ≤ %0,5 | fast |
| R2b | Kaygan duvarda kesin çözümlü Euler akışı (eş merkezli iki yay arasında izentropik girdap), sınırlayıcısız: duvar basıncı ve alan L2 mertebesi | ≥ 1,9 | ref |
| R3 | Doğrusal hız alanı, sabit gerilme, bükülmüş ağ: enerji payı ⟷ τ:∇u (V1 enerji) | ≤ 1e-12 | ref, debug |
| R3b | Üretilmiş çözümde hız mertebesi düzeltmeden sonra | ≥ 1,9 | ref |
| R4 | Üretilmiş çözüm (V3 alanı), iyi konmuş sınırla: ρ ve p'nin L2 mertebesi | ≥ 1,9 | ref |
| R4b | Kaymanın kökü: hangi sınır verisi ya da terim değişince kayma kalkıyor | ölçüm tablosu | ref |
| R5 | İç şoklu lüle, 60×12×6 dilim, p_çıkış = 0,4 p0 ve 0,2 p0: yoğunluk kalıntısı (çözülen denklemin, dondurulmamış hâliyle) | ≤ 1e-8 | fast |
| R5b | Şokun kesit ortalamalı konumu ⟷ 1B normal şok (aynı kontur, γ, basınç oranı), ıraksak boyunun yüzdesi | ≤ %5 | fast |
| R6 | Ağ okuma tek başlıkta (`e3_mesh_io.hpp`); iki bağlayıcıda ortak işlevin ikinci tanımı yok | kaynak bekçisi | — |
| R6b | Taşımanın kendisi bit-nötr: taşıma commit'inde Euler ve viskoz kalıntı, kararlı çözüm taban eklentiyle | fark tam 0 | ref |
| R7 | Eski kapanış ve sınırlayıcı seçilince Euler yolu taban eklentiyle bit-aynı (kalıntı, 10 adım, kararlı çözüm) | fark tam 0 | ref |
| R8 | Hız: 207 360 hücre O-H, 1e-8'e işlemci süresi, taban eklentiyle art arda | ≤ 1,05 × taban | fast |
| R9 | NumPy kâhini yeni duvar kapanışını ve yeni sınırlayıcıyı bağımsız yazımla üretir | ≤ 1e-12 | ref, debug |
| R10 | Serbest akım ve korunum yeni seçeneklerle | ≤ 1e-13; ≤ 1e-12 | ref, debug |
| R11 | Ters mutasyon: yeni kaynak satırlarının kopyada bozulması | hepsi yakalanır | ref |
| — | minmod'un rastgele dönmede değişmezliği (S2) | **karar:** x eksenine bağlı takım kalır (22 Ara 2026, KARARLAR.md); ölçülmez | — |

Tanımlar. R2'nin 2B yanı: duvar kapanışı 3B ile aynı formülden kurulan 2B çözücü (C1 kulvarı; o gelene dek
`tools/dogrulama/yama/sinir_ikinci_mertebe.patch`in duvar kısmı kaynağın geçici kopyasında). Duvar basıncı iki yanda da
yüz basıncı p*'dır. R5b'de şok konumu: kesit ortalamalı durma basıncının (kütle akısı ağırlıklı) boğaz sonrası en dik
düşüşünün yeri; 1B konum Rankine–Hugoniot ve A/A* bağıntılarından. Her değişiklikte Euler ve ×100 viskozite eski
sonuçlarının oynaması önce/sonra tablosuyla `OLCUM_ONARIM.md`'ye yazılır.
