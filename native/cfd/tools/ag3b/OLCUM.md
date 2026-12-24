# 3B ağ üreteci: ölçümler (22 Ara 2026)

**Güncelleme (23 Ara 2026):** demet, port ve uzak alan sondaki "A32" bölümünde yeniden ölçüldü; aşağıdaki demet ve port satırları eski üretecindir.

Kod: `hrma/cfd3d/` (`mesh3d`, `quality`, `nozzle_mesh`, `plume_mesh`, `port_mesh`, `io`). Ölçütler: `KABUL.md` (ölçümden önce commit'lendi; K7f görüntüdeki bulgudan sonra, onarımdan önce eklendi). Tablolar `olc.py tablo` ile JSON'dan üretildi; elle sayı yazılmadı. Makine paylaşımlıydı, süreler kabadır.

Konturlar HRMA 3.0.7'nin üç örnek motorda verdiği `nozzle_contour.points` dizileridir; `hybrid4` aynı hibritin `port_count = 4` yanıtıdır (`tests/cfd3d/hrma_konturlari.json`). Vagon tekerinin göbek, port ve kaburga ölçüleri (15 mm, 55 mm, 8 mm) HRMA çıktısı DEĞİL, sınama girdisidir: HRMA hibritte vagon tekeri port hesaplamıyor.

## Ölçüt ⟷ sonuç

| No | Sonuç | Hüküm |
|---|---|---|
| K1 | Bütün ağlarda her yüz hücresi tam 1 kayıtta | geçti |
| K2 | Nozul, tek jet: 0. Sektör 2π/3: 7,6e-17·L; demet ve port 0 (düğümler `weld` ile birleştirildi) | geçti |
| K3 | En çok 5,6e-16·S_ref | geçti |
| K4a | Silindir, koni 2,00; üç kontur 1,91–2,07 | geçti |
| K4b | ≤ 2,2e-16 | geçti |
| K5 | Test eşiği 1e-9 m; boğaz yarıçapı bit-eşit | geçti |
| K6 | Düğüm kümesi farkı 0 (θ → −θ, 90°) | geçti |
| K7a | Nozul ve tek jet ≤ 1,171 | geçti (`n_core` ≥ 16; sektör 2π/3 için ≥ 20) |
| K7b | Demet 3 ve 4 (1,5 D_e), 4 port, vagon: geçti. **Demet 5 ve 6 (`n_core` 24), demet 3 ve 4 (1,3 D_e), yanma ortasındaki 4 port: KALDI** | **kısmen KALDI** |
| K7c | Nozul ve jet ≥ 50,5°; demet ≥ 38,3°, port ≥ 34,6° | geçti |
| K7d | **Tek jette uzak sınır 10 D_e: 10,01 > 10 KALDI**; ötekiler geçti | **kısmen KALDI** |
| K7e | Test eşiği 1e-9 | geçti |
| K7f | Nozul 3,75° (sınır 11,25°), tek jet 5,6° (16,9°) | geçti |
| K8 | Hücre ≤ 7,5e-16, sınır toplamı ≤ 1,2e-15 | geçti |
| K9 | Adlı ret listesi: ağ 22, nozul 21, jet/demet/port 17 girdi | geçti |
| K10 | 6 tohum, blok başına rastgele 24 dönme + bölme | geçti |
| K11 | 10,02 milyon hücre: üretim 2,4 s, denetim 2,9 s, tepe 1,3 GB | geçti |
| K12 | Bulunan iki kusur aşağıda; onarımdan sonra gözle temiz | geçti |

KALDI satırlarında üreteç sessiz ağ vermez: `MeshError.code = quality_growth` / `quality_aspect`.

## Görüntüde bulunan kusurlar

1. **O bloklarında zikzak.** Işınsal aralık fonksiyonu iki uç boyunu tutturamadığı çizgide başka dala geçiyordu; komşu iki çizginin katmanları basamak yapıyordu. Açı, büyüme ve en-boy bunu görmedi. Onarım: `smooth_layers` (tek bilinmeyenli, girdinin düzgün fonksiyonu). Ölçü: `quality.line_turn`, ölçüt K7f.
2. **Çekirdekte y ve z eksenlerinde 6° kırık.** Coons ara değeri çeyrek sınırına dik gelmiyordu; kırık ağ inceldikçe kalıyordu (5,95°, `n_core` 48). Onarım: çift/tek biçim. Dönme artık tam 90°/n_core.

Ayrıca kapı, demette duvara dik büyümeyi enine eşikle (1,5) denetliyordu; iki eşik ayrıldı.

## Tablolar

| Ağ | Kapı | Blok / arayüz | Hücre | En küçük / en büyük açı [°] | Açı dağılımı %: <45 · 45–60 · 60–75 · 75–90 | En-boy, en büyük / orta | Büyüme i · j · k · arayüz | Enine dönme [°] |
|---|---|---|---|---|---|---|---|---|
| nozul hybrid | geçti | 5 / 8 | 107520 | 59,1 / 121,7 | 0,0 · 0,4 · 29,9 · 69,7 | 5,36 / 2,8 | 1,119 · 1,108 · 1,051 · 1,017 | 3,8 |
| nozul hybrid ilk hücre 20 µm | geçti | 5 / 8 | 344064 | 59,1 / 121,7 | 0,0 · 0,1 · 28,2 · 71,6 | 213,13 / 14,4 | 1,119 · 1,120 · 1,051 · 1,017 | 3,8 |
| nozul solid | geçti | 5 / 8 | 107520 | 51,5 / 127,9 | 0,0 · 6,5 · 28,0 · 65,6 | 6,07 / 2,9 | 1,149 · 1,112 · 1,052 · 1,046 | 3,8 |
| nozul solid ilk hücre 20 µm | geçti | 5 / 8 | 333312 | 51,3 / 128,5 | 0,0 · 8,5 · 22,8 · 68,7 | 170,31 / 13,9 | 1,149 · 1,119 · 1,052 · 1,046 | 3,8 |
| nozul liquid | geçti | 5 / 8 | 107520 | 58,0 / 121,4 | 0,0 · 1,3 · 31,9 · 66,8 | 4,22 / 2,4 | 1,161 · 1,106 · 1,050 · 1,006 | 3,8 |
| nozul liquid ilk hücre 20 µm | geçti | 5 / 8 | 397824 | 58,1 / 121,9 | 0,0 · 3,3 · 30,9 · 65,9 | 399,87 / 17,8 | 1,161 · 1,117 · 1,050 · 1,006 | 3,8 |
| sektör 2π/3 liquid | geçti | 3 / 5 | 28224 | 58,0 / 122,2 | 0,0 · 1,2 · 47,5 · 51,3 | 4,45 / 2,3 | 1,161 · 1,125 · 1,061 · 1,007 | 5,0 |
| sektör 2π/4 liquid | geçti | 3 / 5 | 26880 | 58,0 / 121,4 | 0,0 · 1,3 · 31,9 · 66,8 | 4,22 / 2,4 | 1,161 · 1,106 · 1,050 · 1,006 | 3,8 |
| sektör 2π/6 liquid | geçti | 3 / 5 | 26880 | 58,1 / 121,3 | 0,0 · 1,1 · 29,9 · 69,0 | 5,79 / 3,1 | 1,161 · 1,117 · 1,040 · 1,006 | 2,5 |
| tek jet hybrid | geçti | 18 / 37 | 382080 | 59,1 / 122,2 | 0,0 · 0,3 · 9,9 · 89,8 | 6,01 / 2,9 | 1,118 · 1,119 · 1,076 · 1,120 | 5,6 |
| tek jet solid | geçti | 18 / 37 | 383040 | 50,5 / 128,8 | 0,0 · 1,1 · 9,5 · 89,4 | 6,01 / 2,9 | 1,171 · 1,119 · 1,078 · 1,119 | 5,6 |
| tek jet liquid | geçti | 18 / 37 | 382080 | 59,2 / 122,1 | 0,0 · 0,3 · 9,8 · 89,8 | 6,01 / 2,8 | 1,165 · 1,119 · 1,075 · 1,119 | 5,6 |
| tek jet liquid, uzak sınır 10 D_e | **quality_aspect** | 18 / 37 | 420160 | 59,2 / 122,1 | 0,0 · 0,3 · 8,9 · 90,8 | 10,01 / 3,0 | 1,165 · 1,118 · 1,075 · 1,119 | 5,6 |
| demet 5, n_core 32 | geçti | 110 / 275 | 3049460 | 42,7 / 134,4 | 0,0 · 1,4 · 18,2 · 80,4 | 8,05 / 2,9 | 1,147 · 1,193 · 1,101 · 1,355 | 3,7 |
| demet 3 | geçti | 66 / 165 | 2369964 | 40,7 / 141,1 | 0,1 · 1,8 · 15,5 · 82,5 | 6,15 / 2,8 | 1,161 · 1,173 · 1,067 · 1,321 | 4,4 |
| demet 4 | geçti | 88 / 220 | 3057292 | 48,8 / 127,5 | 0,0 · 0,8 · 14,6 · 84,6 | 5,93 / 2,9 | 1,161 · 1,194 · 1,106 · 1,309 | 5,0 |
| demet 5 | **quality_growth** | 110 / 275 | 3801315 | 42,7 / 134,4 | 0,0 · 1,5 · 14,7 · 83,8 | 6,48 / 3,0 | 1,161 · 1,245 · 1,157 · 1,514 | 5,6 |
| demet 6 | **quality_growth** | 132 / 330 | 3981288 | 45,0 / 131,3 | 0,0 · 1,1 · 16,3 · 82,6 | 6,36 / 3,0 | 1,161 · 1,278 · 1,122 · 1,646 | 5,0 |
| demet 3, aralık 1,3 D_e | **quality_growth** | 66 / 165 | 2272524 | 38,3 / 143,5 | 0,2 · 2,1 · 16,3 · 81,4 | 6,22 / 2,9 | 1,161 · 1,266 · 1,067 · 1,514 | 4,2 |
| 4 dairesel port | geçti | 100 / 284 | 3373860 | 34,6 / 141,6 | 0,3 · 2,2 · 27,1 · 70,4 | 7,48 / 4,0 | 1,074 · 1,158 · 1,182 · 1,363 | 5,9 |
| 4 dairesel port, yanma ortası | **quality_growth** | 100 / 284 | 3911880 | 35,2 / 140,8 | 0,2 · 2,1 · 28,6 · 69,1 | 7,82 / 2,5 | 1,079 · 1,318 · 1,182 · 1,359 | 4,7 |
| vagon tekeri 6 | geçti | 54 / 126 | 1271232 | 60,0 / 120,7 | 0,0 · 0,1 · 11,1 · 88,8 | 8,00 / 3,5 | 1,080 · 1,105 · 1,058 · 1,120 | 3,8 |

Bütün satırlarda en büyük: arayüz farkı 7,6e-17·L, kapanış 5,6e-16·S_ref, serbest akım (M = 2, eğik) 7,5e-16, sınır akısı toplamı 1,2e-15.

| Cisim | Göreli hacim hatası, n_core 8 / 16 / 32 / 64 | Mertebe | Kapalı biçim (çokgen) farkı |
|---|---|---|---|
| silindir | -6,4e-03 / -1,6e-03 / -4,0e-04 / -1,0e-04 | 2,00 / 2,00 / 2,00 | 2,2e-16 |
| koni | -6,4e-03 / -1,6e-03 / -4,0e-04 / -1,0e-04 | 2,00 / 2,00 / 2,00 | 2,2e-16 |
| hybrid | -8,2e-03 / -2,2e-03 / -5,4e-04 / -1,4e-04 | 1,92 / 2,01 / 1,95 | 2,2e-16 |
| solid | -9,1e-03 / -2,2e-03 / -6,0e-04 / -1,4e-04 | 2,01 / 1,91 / 2,07 | 2,2e-16 |
| liquid | -7,4e-03 / -1,9e-03 / -4,7e-04 / -1,2e-04 | 1,95 / 2,02 / 1,99 | 2,2e-16 |

| Hücre | Üretim [s] | Denetim [s] | Kalite raporu [s] | Tepe bellek [GB] | Düğüm dizisi [GB] | Makine yükü |
|---|---|---|---|---|---|---|
| 1005312 | 0,85 | 0,28 | 0,55 | 0,55 | 0,03 | 26 |
| 5001920 | 1,41 | 1,20 | 3,03 | 0,90 | 0,13 | 26 |
| 10020864 | 2,41 | 2,91 | 6,32 | 1,29 | 0,25 | 25 |

Sektörde sınır akısı toplamı tanımsızdır (periyodik yüz yama değildir; momentum dönerek taşınır), tabloya girmedi.

Ters mutasyon (`mutasyon.py`, bellekte): 16/16 yakalandı, bozulmamış kontrol yeşil. İlk koşuda ikisi kaçmıştı: biri test süzgecindendi, öteki (büyümenin yalnız artan yönde ölçülmesi) gerçek boşluktu ve `test_kalite.py` bu yüzden yazıldı.

Görüntüler: `cikti/` (küçültülmüş). Yeniden üretmek için `ciz.py <dizin>`.

## 3B Euler çekirdeğiyle buluşma (kulvar `v35/cfd3b-cekirdek`)

`cozucu_kopru.py`, öteki kulvarın 22 Ara 19:33 `ref` derlemesiyle (kopyası) koştu. Kabul ölçütü önceden yazılmamıştı; bilgi amaçlıdır.

- **Serbest akım.** Nozul, 2π/2, 2π/3 ve 2π/6 sektör, tek jet, demet 3, 4 port ve vagon ağlarının sekizini de çekirdek kendi denetimiyle kabul etti; düzgün akım kalıntısı ≤ 4,4e-16·|F|·S_ref. Düzgün durum yanlış komşu eşlemesini göstermez; onu düğüm denetimi ve aşağıdaki çözüm sınar.
- **Kararlı sıvı nozul**, 2B 240×48 çözüme (9,64923 kg/s, 29693,33 N) göre:

| n_core | wall_normal | Hücre | Bitiş | Debi | Vakum itkisi |
|---|---|---|---|---|---|
| 8 | 0,5 | 5376 | `cfl_floor` (yakınsamadı) | −%2,065 | −%3,233 |
| 16 | 0,5 | 39360 | yakınsadı, 173 çağrı | −%0,528 | −%0,863 |
| 16 | 0 | 39360 | yakınsadı, 165 çağrı | −%0,400 | −%0,760 |
| 32 | 0,5 | 259200 | yakınsadı, 240 çağrı, 35 s | −%0,020 | −%0,090 |
| 32 | 0 | 259200 | yakınsadı, 233 çağrı, 35 s | +%0,025 | −%0,059 |

Başlangıç alanı 2B çözümden aktarıldı. Hatanın bir kısmı çevrenin çokgen olmasından: alan açığı n_core 16'da %0,16, 32'de %0,04.

## A32 (23 Ara 2026): 2–8 nozul, periyodik dilim, uzak alan, sıkıştırma

Ölçütler: `docs/scofield/raw/OH/V310/demet-ag/KABUL_A32.md` (ölçümden önce). Dudak kalınlığı bütün vakalarda sınama girdisidir (sıvı 11,5 mm ≈ eski ağ seçimi 0,1·r_e). Yukarıdaki K7b ve K7d'nin KALDI satırları bu bölümle kapandı.

| Ağ (`n_core` 24; tek jet 16, vagon 16) | Kapı | Hücre | En küçük açı | En-boy | Büyüme i · j · k · arayüz | Serbest akım |
|---|---|---|---|---|---|---|
| tek jet hybrid | geçti | 374528 | 59,1° | 6,5 | 1,118 · 1,121 · 1,076 · 1,120 | 5,0e-16 |
| tek jet solid | geçti | 375488 | 50,5° | 6,5 | 1,171 · 1,123 · 1,078 · 1,119 | 5,3e-16 |
| tek jet liquid | geçti | 374464 | 59,2° | 6,5 | 1,165 · 1,124 · 1,075 · 1,119 | 4,5e-16 |
| tek jet, uzak sınır 10 D_e | geçti | 420160 | 59,2° | 7,4 | 1,165 · 1,143 · 1,075 · 1,119 | 4,5e-16 |
| tek jet, uzak sınır 20 D_e | geçti | 526784 | 55,0° | 9,5 | 1,165 · 1,130 · 1,075 · 1,119 | 4,5e-16 |
| demet 3 dilim, uzak 10 D_e | geçti | 874233 | 50,2° | 7,4 | 1,161 · 1,183 · 1,107 · 1,359 | 5,4e-16 |
| demet 5 dilim, uzak 10 D_e | geçti | 844943 | 54,5° | 7,2 | 1,161 · 1,181 · 1,100 · 1,173 | 5,1e-16 |
| demet 3 dilim, uzak 20 D_e | geçti | 1059833 | 54,8° | 6,8 | 1,161 · 1,187 · 1,068 · 1,359 | 5,4e-16 |
| demet 5 dilim, uzak 20 D_e | geçti | 989943 | 54,6° | 6,8 | 1,161 · 1,188 · 1,100 · 1,173 | 5,1e-16 |
| demet 2 dilim | geçti | 855528 | 56,3° | 6,7 | 1,161 · 1,185 · 1,079 · 1,289 | 5,4e-16 |
| demet 3 dilim | geçti | 772153 | 58,0° | 7,2 | 1,161 · 1,194 · 1,082 · 1,359 | 5,4e-16 |
| demet 3 dilim, 1,3 D_e, dudak 11.5 mm | geçti | 743733 | 46,1° | 7,9 | 1,161 · 1,200 · 1,212 · 1,447 | 5,4e-16 |
| demet 3 dilim, 1,3 D_e, dudak 6 mm | geçti | 794421 | 49,5° | 7,5 | 1,161 · 1,184 · 1,170 · 1,453 | 5,2e-16 |
| demet 3 dilim, 1,3 D_e, dudak 4 mm | geçti | 953404 | 49,9° | 7,4 | 1,161 · 1,193 · 1,157 · 1,483 | 5,2e-16 |
| demet 4 dilim | geçti | 750113 | 58,0° | 7,0 | 1,161 · 1,172 · 1,158 · 1,306 | 5,2e-16 |
| demet 4 dilim, 1,3 D_e, dudak 11.5 mm | geçti | 738223 | 50,0° | 8,3 | 1,161 · 1,181 · 1,109 · 1,119 | 4,8e-16 |
| demet 5 dilim | geçti | 786943 | 54,6° | 7,3 | 1,161 · 1,188 · 1,100 · 1,173 | 5,1e-16 |
| demet 5 dilim, 1,3 D_e, dudak 11.5 mm | geçti | 755333 | 56,3° | 7,1 | 1,161 · 1,176 · 1,128 · 1,173 | 5,2e-16 |
| demet 5 dilim, ilk hücre 20 µm | geçti | 1200225 | 55,0° | 754,1 | 1,161 · 1,174 · 1,084 · 1,173 | 5,0e-16 |
| demet 6 dilim | geçti | 768093 | 54,0° | 7,2 | 1,161 · 1,195 · 1,092 · 1,316 | 5,1e-16 |
| demet 6 dilim, 1,3 D_e, dudak 11.5 mm | geçti | 731988 | 56,2° | 6,9 | 1,161 · 1,175 · 1,102 · 1,316 | 5,4e-16 |
| demet 7 dilim | geçti | 827688 | 51,4° | 6,1 | 1,161 · 1,151 · 1,125 · 1,315 | 5,1e-16 |
| demet 8 dilim | geçti | 799993 | 45,0° | 8,1 | 1,161 · 1,189 · 1,099 · 1,392 | 5,2e-16 |
| 4 dairesel port | geçti | 3789572 | 57,1° | 8,8 | 1,074 · 1,123 · 1,070 · 1,313 | 6,3e-16 |
| 4 dairesel port, yanma ortası | geçti | 4001920 | 55,5° | 9,1 | 1,079 · 1,192 · 1,085 · 1,457 | 7,1e-16 |
| vagon tekeri 6 | geçti | 1090752 | 58,1° | 9,3 | 1,068 · 1,106 · 1,058 · 1,120 | 5,3e-16 |

50 µm ilk hücreli ağlar (3B, kısa port): vagon tekeri 22 523 070 hücre, en küçük açı 57,7°, en-boy 450,8, büyüme j 1,183; 4 port 10 159 320 hücre, 54,3°, 769,7, 1,192; 4 port yanma ortası 5 775 936 hücre, 48,9°, 107,8, 1,192.

| Ağ | Hücre | Üretim [s] | Denetim [s] | Kalite raporu [s] | Tepe bellek [GB] |
|---|---|---|---|---|---|
| demet 5 tam çevre | 3934715 | 7,4 | 0,8 | 2,4 | 0,98 |
| demet 5 dilim | 786943 | 3,1 | 0,2 | 0,6 | 0,39 |
| demet 6 tam çevre | 4608558 | 8,8 | 1,3 | 3,4 | 1,06 |
| demet 3 tam çevre, 1,3 D_e | 2231199 | 7,8 | 0,6 | 1,5 | 0,75 |
| tek jet | 1006368 | 0,8 | 0,2 | 0,5 | 0,42 |
| 4 port, yanma ortası | 4001920 | 10,6 | 1,1 | 2,5 | 1,08 |

Makine yükü 35–45 iken ölçüldü; süreler kabadır.

### Kökler ve onarımları
1. **Halka katmanı.** Dar ve geniş aralığa aynı ilk hücre ve aynı katman sayısı veriliyordu. Şimdi rimdeki hücre dizinin sıfırıncı üyesidir, ilk halka hücresi çevre boyunca değişir; büyük iç boşlukta ayrı "ara" blok katman sayısını da değiştirir.
2. **Köşe açısı.** Altı bloğun buluştuğu köşede ulaşılabilecek en büyük açı 60°'dir; E eğrisinin eğimi buna göre seçilir. Dış halkada sivri uç satır satır taşınıyordu: satırlar eliptik denklemle ışın üstünde kaydırılır. İki bileşeni birden serbest bırakan Winslow biçimi denendi, açı 18°'ye indi, bırakıldı.
3. **Uzak alan.** Enine hücre yarıçapla büyürken eksen hücresi sabitti; ışınsal hücre de en-boyu bozuyordu. `FarPlan` üçünü birlikte büyütür; çıkış yüzü uzak sınıra doğru açılır (eğim ≤ 0,7).
4. **Vagon tekerinin göbeği.** Çekirdeğin iç çizgileri dizinle karışıyordu; sıkışan açıda O bloğu 14–20°'ye çarpılıyordu. Çizgiler kenar düğümlerinin payıyla karışınca 57,7°.
5. **Kayma yumuşatması** ince eksen aralığında 20 000 açık adımda yakınsamıyordu; örtük adımla sürdürülür.

### Sınırlar
- 4 port, yanma oranı 0,6: `n_core` 24 kalır (j 1,233), 32 geçer (1,189). 0,75: yalnız duvara sıkıştırmayla geçer (1,198). 0,9 (aralık 1,05 mm): sıkıştırmasız kalır (1,866 / 1,707).
- Demet 3, 1,3 D_e: dudak 11,5 / 6 / 4 mm geçer; 2,5 mm sınırda KALDI (j 1,200 > 1,2, üçüncü basamağın altında). Demet 3, 1,25 D_e, 4 mm: KALDI (j 1,216, arayüz 1,538).
- Hücre sayısı dudakla artar (demet 5, tam çevre): 11,5 mm 3,93 M; 6 mm 4,15 M; 4 mm 4,77 M; 2,5 mm 8,07 M. İnce dudakta dilim (`periodic=True`) kullanılmalı. Eksen hücresini dudak inceliği oranında gevşetmek denendi (2,5 mm: 5,24 M) ama 4 mm'de en-boy 16,5'e çıktı; geri alındı (`denendi_ince_dudak_eksen_payi.diff`).
