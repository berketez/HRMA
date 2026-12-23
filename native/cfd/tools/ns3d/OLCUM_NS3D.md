# 3B viskoz akış ve SA — ölçümler (22 Ara 2026)

**Güncelleme (23 Ara 2026):** V1 enerji payı (4,9e-4 → 7,5e-14), V3 ρ/p mertebesinin kökü ve N1'deki takılma
`../euler3d/OLCUM_ONARIM.md`'de kapandı; aşağıdaki sayılar düzeltmeden öncekidir.

Ölçütler: `KABUL_NS3D.md` (koşumdan önce). Makine: M4 Max, başka işlerle paylaşımlı (yük 21–28); süreler
duvar saatidir ve kabadır. Çekirdek tek iş parçacıklıdır. Yapı: aksi yazılmadıkça `fast`.

## Üretilmiş çözüm (bükülmüş ağ, Sutherland μ(T), Re ~ 25, 6³ → 12³ → 24³ → 40³)
| | ρ | u | v | w | p |
|---|---|---|---|---|---|
| L2 mertebesi, son çift | 1,76 | 2,03 | 2,08 | 2,09 | 1,77 |
| Kesme hatası (kalıntı, iç hücre), 24³ → 48³ | 1,90 | 1,86 | 2,13 | 1,96 | 1,88 (enerji) |

ρ ve p hatası düzgün bir basınç kaymasıdır (20³'te L2 2,8e-5, ortalaması 2,1e-5); viskozite 1e-9'a indirilince
mertebe 2,1–2,2'ye döner, 0,2'ye çıkarılınca 1,6'ya iner. Nedeni kanıtlanmadı; aday, bütün değişkenleri dışarıdan veren
'external' sınırıdır (viskoz akışta basıncı fazladan belirler).

SA'lı aynı vaka (6³ → 12³ → 24³), ν̃ L2 mertebesi, son çift: upwind1 1,15; muscl2 2,08.

## Boru (tam çevre O-H, 4 → 8 → 16 → 32 hücre)
| | 4 | 8 | 16 | 32 |
|---|---|---|---|---|
| hız L2 / U_maks | 8,9e-3 | 2,6e-3 | 6,8e-4 | 1,7e-4 |
| duvar kayması − 1 | %17 | %4,7 | %1,2 | %0,30 |
| duvar ısısı − 1 | %6,6 | %1,6 | %0,41 | %0,10 |

Mertebe (son çift): hız 1,98, sıcaklık 2,00.

## Düz levha
- Blasius (M 0,2; 96×48): Re_x 2e4–8e5'te en büyük fark %2,6, ortalama −%1,2; 881 çağrı, 8,7 s.
- NASA TMR 2DZP, SA, x = 0,97008 (CFL3D 2,70562e-3):

| Ağ | c_f | fark | ilk hücre y⁺ | log bölgesi en büyük sapma | çağrı / s |
|---|---|---|---|---|---|
| 48×48 | 2,7504e-3 | +%1,66 | 0,74 | 0,20 | 323 / 1,9 |
| 96×96 | 2,7144e-3 | +%0,32 | 0,37 | 0,27 | 345 / 8,0 |

## Nozul: 3B dilim (2 × 5°) ⟷ 2B çözücü, aynı (x, r) düğümleri, duvar 2000 K
| Koşu | Ağ, ilk hücre | y⁺ en büyük | q farkı, iç istasyon en büyük | ortanca | debi | 2B süre | 3B süre |
|---|---|---|---|---|---|---|---|
| laminer, μ×100 (sınama) | 60×24, 100 µm | 4,1 | %4,6 | %0,41 | −%0,15 | 0,4 s | 1,2 s |
| laminer, μ×100 | 120×48, 50 µm | 2,5 | %2,6 | %0,18 | −%0,13 | 3,3 s | 18 s |
| laminer, μ×100 | 240×64, 25 µm | 1,5 | %1,45 | %0,11 | −%0,13 | 13 s | 99 s |
| SA, μ×100 | 120×48, 50 µm | 2,5 | %2,6 | %0,13 | −%0,13 | 32 s | 20 s |
| SA, gerçek viskozite | 240×32, 10 µm | 16,7 | **%29** | %0,97 | −%0,13 | 180 s | 9,4 s |

SON SATIR. Fark y⁺'nın büyük olduğu yerde (yakınsak ve boğaz) toplanıyor; ıraksakta %1'in altında. Neden duvar türevi:
2B çözücü duvar gradyanını (T₁−T_w)/h ile, 3B üç noktalı ikinci mertebe formülle alır. Çekirdeğin KOPYASINDA 3B'ye 2B'nin
doğrusal formülü kondu: ortanca %0,20'ye, en büyük %10,8'e, boğaz bölgesi %21,5'ten %7,7'ye indi. Hangisi doğru: 3B'de ilk hücre
inceltilince (boğazın hemen önü, istasyon 36 / 40 / 44, MW/m²)

| İlk hücre | y⁺ en büyük | q₃₆ | q₄₀ | q₄₄ |
|---|---|---|---|---|
| 3B 10 µm | 16,7 | 15,1 | 14,1 | 11,3 |
| 3B 3 µm | 5,8 | 16,2 | 17,8 | 14,3 |
| 3B 1 µm | 1,9 | 14,6 | 15,1 | 12,4 |
| 2B 10 µm | — | 12,7 | 12,0 | 9,5 |

10 µm'de iki çözücü de ağdan bağımsız değildir. 2B çözücü bu nozulda daha ince duvar hücresinde ve 800 K duvarda
koşamadı ("i-yüzünde T ≤ 0"; `nozul.py` başlığı); 3B 1 µm ve 800 K'de 488 çağrıda, 21 s'de oturdu.

EKSENEL AĞ: girişteki sınır tabakada q eksenel adıma duyarlıdır. x = 15 mm'de 40 / 60 / 120 / 240 istasyonla
11,1 / 9,8 / 8,3 / 6,6 MW/m² (10 µm, 2000 K).

## 1/6 sektör (`hrma.cfd3d.nozzle_mesh`, 3 blok, dönük periyodik), SA
| Ağ | Duvar | y⁺ en büyük | Çağrı | Süre | q tepe (boğaz öncesi) | Toplam duvar ısısı | Giriş–çıkış debisi |
|---|---|---|---|---|---|---|---|
| 46 576 hücre, 10 µm | 2000 K | 17,2 | 419 | 23,6 s | 15,1 MW/m² | 568 kW | 9,61697 / 9,61697 kg/s |
| 57 072 hücre, 2 µm | 800 K | 10,6 | 476 | 32,3 s | 42,0 MW/m² | 1315 kW | 9,64430 / 9,64430 kg/s |

Sektörün 41 eksenel istasyonu girişte q'yu yüksek gösterir (yukarıdaki eksenel ağ satırı). Görsel: `cikti/duvar_isisi.png`.

## Euler yolunun bit-aynılığı (E1)
Değişiklik öncesi `ref` eklentisi ile son `ref` eklentisi: dönük periyodik halka ve iki bloklu bükülmüş kutu × üç sınırlayıcı ×
iki akı (kalıntı, Δt, 10 adım SSP-RK2) ve 30×6×3 lülenin kararlı çözümü (178 çağrı): 56 dizinin hepsi bayt bayt eşit.

## Ters mutasyon (`mutasyon.py`, 13 bozma)
İlk koşuda beşi kaçtı: ikisi derlenmiyordu (bozma metni düzeltildi), üçü gerçek test boşluğuydu ve bekçisi yazıldı:
duvar türevinin mertebesi (`duvar_turevi`: borudaki τ_w'yi kuvvet dengesi belirlediği için boru görmüyordu), SA taşınımının
yönü (`olc_yukari_akis`: üretilmiş çözümde iki yön de birinci mertebedir), periyodik duvar kopyası (`serit` ağı). Kaçanlar
yeniden koşuldu.
