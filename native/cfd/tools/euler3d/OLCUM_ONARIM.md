# 3B çözücü onarımı (C3) — ölçümler (23 Ara 2026)

Ölçütler: `KABUL_ONARIM.md` (koşumdan önce, `9388e22da`). Araçlar: `onarim.py`, `../ns3d/onarim_ns.py`; test:
`tests/cfd_native/test_c3_onarim.py`. Yapı aksi yazılmadıkça `fast`; makine paylaşımlı (yük 15–90), süreler işlemci
süresidir. "Taban": `v310/birlesik` ucunun (`6c9bb48dc`) dondurulmuş kopyasından derlenen eklenti.

## Yeni seçenekler (hepsi isteğe bağlı; varsayılanla Euler yolu taban eklentiyle bit-aynı, 52 dizi)
| Seçenek | Değer | Ne yapar |
|---|---|---|
| `boundary_order` | 1 (varsayılan), 2 | kaygan/kaymaz duvar, giriş, çıkış kapanışı; 2B'deki aynı adlı seçenekle aynı formül |
| `limiter='van_albada'`, `limiter_epsilon` | K = 1 | türevlenebilir sınırlayıcı, ε² = K·V/L³ × (ρ², γp/ρ, p²) |
| `shock_sensor` | `jst` (varsayılan), `continuous`, `off` | `continuous`: sıkışma kararı ve HLL geçişi sürekli |
| `options['freeze_limiter_below']`, `freeze_rounds` | 0 (kapalı), 5 | minmod seçimi ve φ dondurulur; "converged" yine canlı denklemin köküdür |
| `options['linear_stall']` | 0 (kapalı); önerilen 0,6 | GMRES bütçesinde bu oranın altına inemezse CFL yarılanır |

## R1 — gerçek viskoziteli nozulda kalıntı
Dünkü 2–4e-7 takılması 1°'lik dilimdedir. Bugünkü 5° dilimde ve 1/6 sektörde taban eklenti de 1e-8'e iniyor (dün koşu
1e-6'da durdurulmuştu): dilim 240×32×2 2,8e-9 (613 çağrı); sektör 46 576 hücre 7,8e-9 (578), 57 072 hücre 4,5e-9 (607).

Kök (1° dilim, 240×32×2, 10 µm, en çok 1500 çağrı):
| Değişen tek şey | Yoğunluk kalıntısı | Çağrı | Son adımlar |
|---|---|---|---|
| hiçbiri (minmod) | 3,8e-7, takılı | 1532 | Newton adımı 0,12–0,5'e kırpılıyor |
| şok sensörü kapalı | 6,6e-7, takılı | 1505 | aynı (0,06–0,12) |
| sınırlayıcı yok | 1,9e-9 | 896 | tam adım |
| minmod seçimi donduruldu (3 tur) | 3,5e-9 dondurulmuş, **3,5e-9 canlı** | 1265 | tam adım |
| van Albada | 4,6e-9 | 985 | tam adım |

Yani minmod'un kökü VAR; Newton minmod'un iki seçimi arasında gidip geldiği için ona varamıyor. van Albada + `boundary_order=2`:
5° 7,3e-10 (668 çağrı), 1 µm ve 120 istasyon 3,2e-9 (565), 1° 4,7e-9 (1001).

## R2, R2b — duvar kapanışı
İzentropik girdap (kesin çözüm, 2n × n × 2, `ref`), 32 → 64, L2 mertebesi:
| Sınırlayıcı, kapanış | alan | iç duvar p | dış duvar p | iç duvar hatası, n = 64 |
|---|---|---|---|---|
| yok, 1 (eski) | 1,50 | 1,56 | 1,90 | 2,3e-5 |
| yok, 2 | 2,16 | 2,11 | 2,05 | 9,3e-7 |
| van Albada, 2 | 2,17 | 2,18 | 2,05 | 9,7e-7 |
| minmod, 2 | 2,00 | 2,02 | 2,02 | 1,2e-5 |

Tam çevre O-H lülesi ⟷ aynı kapanışlı 2B (C1'in 12:41'deki yapısı), duvar basıncı farkı, en büyük / ortalama:
| Ağ | Kontur, çekirdek | Kapanış 1 | Kapanış 2 |
|---|---|---|---|
| 60×12 | kırık çizgi, `kabarik` 0,35 (ölçüt) | %1,52 / %0,505 | **%1,04** / %0,348 |
| 120×24 | aynı | %0,73 / %0,168 | **%1,09** / %0,143 |
| 60×12 | kırık çizgi, 0,9 (duvar hücresi θ'da eşit) | %0,585 / %0,296 | %0,598 / %0,260 |
| 60×12 | düzgün (σ = 6 mm Gauss), 0,35 | %0,871 / %0,460 | %1,271 / %0,346 |
| 60×12 | düzgün, 0,9 | %0,529 / %0,280 | %0,524 / %0,240 |
| 120×24 | düzgün, 0,35 | — | %0,406 / %0,110 |
| 120×24 | düzgün, 0,9 | — | %0,146 / %0,066 |

Kök iki parçadır ve kapanışın mertebesi değildir: (1) HRMA'nın 67 noktalı konturu kırık çizgidir, köşede basınç ağla
yakınsamaz; (2) sınama ağının kare çekirdeği duvar hücresinin kalınlığını θ ile değiştirir. İkisi kalkınca fark %0,15.
60×12'de kalan ~%0,25'lik taban düz kenarlı kesittendir (sin Δθ/Δθ).

## R3 — viskoz enerji payı (bükülmüş ağ, doğrusal hız)
4,9e-4 → **7,5e-14** (`ref`). Yüzün işi kapalı ifadeyle tam alınıyor (`e3_viscous.hpp` başlığı).

## R4 — üretilmiş çözümde ρ ve p
| Sınır | 6→12→24→40, ρ mertebesi | p mertebesi | ortalama p kayması, 40³ |
|---|---|---|---|
| hepsi dışarıdan (V3) | 2,43 / 1,94 / 1,76 | 2,60 / 2,03 / 1,77 | 6,4e-6 |
| çıkış yüzlerinde p içeriden, u ve T kesin | 2,08 / 2,10 / **2,12** | 2,21 / 2,19 / **2,18** | 1,1e-5 |
| GİRİŞ yüzlerinde p içeriden (yanlış yan, karşı kanıt) | 2,11 / 1,89 / 1,72 | 2,00 / 1,79 / 1,66 | 1,2e-4 |

Kök: yoğunluk yalnız taşınır; akışın çıktığı yüzde ρ'yu dışarıdan vermek fazladan koşuldur. Alan ortalamadan arındırılınca
V3 sınırıyla da 24³'e kadar ikinci mertebedir (2,2). Çekirdekte kusur yok; sınamanın sınırı yanlıştı.
Kesin alanda kütle dengesi kusuru 1,82 → 1,94 (24³ → 48³) ile ikinci mertebeye gidiyor.

## R5 — iç şoklu nozul (60×12×6, iki aşama: birinci mertebe 1e-2'ye, sonra şema)
minmod ile terim terim (22 s sınırıyla):
| Sensör, akı, `linear_stall` | p = 0,4 p0 | p = 0,2 p0 |
|---|---|---|
| jst, HLLC, kapalı (dünkü) | 1,0e-2 `cfl_floor` | 8,8e-6 plato |
| jst, HLLC, 0,6 | 1,0e-2 `cfl_floor` | 7,6e-9 |
| jst, HLL (ani geçiş), 0,6 | 8,9e-9 | 7,8e-4 `cfl_floor` |
| sürekli, HLLC, 0,6 | 1,0e-8 | 6,1e-5 duruş |
| sürekli, HLL, kapalı | 6,4e-8 plato | 3,9e-4 plato |
| sürekli, HLL, 0,6 | 4,0e-7 duruş | **9,9e-9** |
| van Albada, sürekli, HLL, 0,6, GMRES 60 | **9,7e-9** | 1,8e-7 (süre bitti; iniyordu) |

Üç ayrı kök: (1) JST anahtarı ve HLL bandı durumun SÜREKSİZ fonksiyonudur, CFL 1e-2'de bile kalıntı sıçrar; (2) CFL 1e8'e
çıkınca GMRES yetişmez ve tam adım hiçbir şey değiştirmez; (3) minmod'un seçim atlaması. İki oranı birden çözen TEK ayar
bulunamadı.

Şokun yeri, 1B normal şoka göre (ıraksak boyunun yüzdesi):
| Durum | 3B x_s | 1B x_s (M₁) | Fark |
|---|---|---|---|
| 0,4 p0, HLL bandı | 0,1114 m | 0,1176 m (2,54) | −%2,5 |
| 0,4 p0, HLLC | 0,08 m (duvar 0,081; eksen 0,116) | aynı | −%15…−16: karbunkül, KULLANILMAMALI |
| 0,2 p0, HLL bandı | 0,1662 m | 0,1932 m (3,11) | **−%11,0** |
| yavaş koni, 0,65 p0 | 0,5124 m | 0,5160 m (1,81) | −%0,8 |
| yavaş koni, 0,75 p0 | 0,384 m | 0,3860 m (1,64) | −%0,6 |

0,2 p0'daki fark 1B kuramın sınırıdır: çan ağzında Mach sayısı duvardan eksene değişir, şoktan sonra akış kesiti doldurmaz
(durma basıncı oranı 0,254; 1B 0,207). 1B'nin geçerli olduğu konide aynı çözücü %1'in altında.

## Eski sonuçların oynaması (seçenek seçenek)
Euler, sıvı örneği dilimi 60×12×6 (debi çevreye tamamlanmış; ince 2B 240×48 kapanış 2: 9,6494 kg/s, düz kenar payı −%0,285):
| Seçenek | Debi [kg/s] | Boğaz duvar hücresi p [MPa] | Çıkışta eksen Mach | Çağrı |
|---|---|---|---|---|
| taban | 9,573994 | 1,62131 | 4,09493 | 358 |
| varsayılan (yeni eklenti) | 9,573994 | 1,62131 | 4,09493 | 358 |
| `boundary_order=2` | 9,583853 | 1,57072 | 4,12211 | 398 |
| van Albada | 9,636151 | 1,64996 | 4,17359 | 246 |
| ikisi | 9,640349 | 1,57607 | 4,20765 | 225 |

Viskoz, ×100 viskozite, 120×48, 50 µm, duvar 2000 K (varsayılandaki fark yalnız yüz işi tensöründendir):
| Koşu | Seçenek | Debi [kg/s] | Tepe q [MW/m²] | Ortalama q [MW/m²] | Ortalama τ [kPa] | Çağrı |
|---|---|---|---|---|---|---|
| laminer | taban | 9,599541 | 210,384 | 10,6428 | 9,27095 | 1192 |
| laminer | varsayılan (yeni) | 9,599533 | 210,408 | 10,6430 | 9,27100 | 1326 |
| laminer | `boundary_order=2` | 9,595718 | 205,433 | 10,4069 | 9,19447 | 1247 |
| laminer | van Albada | 9,616733 | 210,649 | 10,5350 | 9,27576 | 1065 |
| laminer | ikisi | 9,611556 | 205,661 | 10,3301 | 9,20876 | 1079 |
| SA | taban | 9,599588 | 210,938 | 10,8649 | 9,42091 | 1087 |
| SA | varsayılan (yeni) | 9,599580 | 210,961 | 10,8651 | 9,42096 | 1142 |
| SA | `boundary_order=2` | 9,595560 | 205,873 | 10,6041 | 9,34068 | 1062 |
| SA | van Albada | 9,616788 | 211,204 | 10,7685 | 9,43479 | 929 |
| SA | ikisi | 9,611421 | 206,104 | 10,5406 | 9,36433 | 915 |

Tepe q ilk istasyondadır (sınır tabaka girişte sıfır kalınlıkla başlar); girişi ikinci mertebeye çıkarmak orayı %2,4 indirir.

## R8 — hız
207 360 hücre O-H, 1e-8'e, 407 çağrı (iki eklentide aynı), işlemci süresi: taban 38,9 → yeni 43,1 s; sıra ters çevrilince
yeni 33,5 → taban 36,3 s. İkinci koşan hep yavaş çıkıyor (makine yükü 80–90); ortalama 37,6 ⟷ 38,3 s, +%1,9.
Tek kalıntı çağrısı (üç dönüşümlü ölçüm): Euler −%2…+%4, viskoz +%2…+%7 (yüz işi tensörü).

## Kapanan sınamanın yan etkisi: D1 SA (`KABUL_NS3D.md`)
×100 viskozite, 120×48, 2B'ye göre duvar ısısı, iç istasyonların en büyüğü: %2,65 → **%3,11** (sınır %3; istasyon 23, boğaz
köşesi), ortanca %0,125 → %0,111. Neden yüz işi düzeltmesidir; 2B çekirdekte karşılığı yok. van Albada ile aynı kıyas
%10,2 (istasyon 25, 20 istasyon %2'nin üstünde): 2B minmod kullanıyor, kontur orada kırık.

## Ters mutasyon
14 bozma, 14'ü yakalandı. İlk koşuda dördü derlenmedi (bozma metni düzeltildi), biri kaçtı: HLL karışımının ara değeri kâhin
alanında hiç oluşmuyordu; alana ılımlı ikinci basamak eklendi ve yeniden koşuldu.
