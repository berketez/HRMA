# 2B AKIŞ DOĞRULAMASI — kabul ölçütleri (22 Ara 2026, koşumlardan ÖNCE yazıldı)

Ölçülen: `native/cfd` 2B eksenel simetrik çözücü (`hrma_cfd_native.solver.AxisymSolver`, `euler`), taban `789d367d3`.
Kural: bant dışı kalan sonuç BULGUDUR; ölçüt gevşetilmez, çekirdek bu kulvarda değiştirilmez.

## 1. Üretilmiş çözüm (MMS), çözüm hatası ve kesme hatası
Üretilmiş alan sınır koşullarını kendisi sağlar: girişte rezervuarın P0/T0'ı ve u_r = 0, eksende çift/tek simetri,
duvarda kayma (Euler) ya da u = 0 ve verilen T_w (viskoz). Kaynak sympy ile, çekirdeğin hiçbir işlevi çağrılmadan.
Ağ dizisi r = 2, en az dört ağ. Normlar L2 (hacim ağırlıklı) ve L∞, bütün hücreler (sınır hücreleri dahil).
Kuram mertebesi 2 (MUSCL + minmod; viskoz merkezi yüz gradyanı).

| No | Vaka | Ölçüt (son ağ çifti) |
|---|---|---|
| M1 | Euler, uçlarda ∂/∂z = 0 (`duz`), ρ u_z u_r p | mertebe ∈ [1,9; 2,3], L2 ve L∞ |
| M2 | Euler, uçlarda ∂/∂z ≠ 0 (`genel`) | aynı |
| M3 | Viskoz (izotermal duvar), `duz` | aynı |
| M4 | Viskoz, `genel` | aynı |
| M5 | M1'de duvar basıncı ve debi; M3'te duvar ısı akısı ve kayma gerilmesi (L2) | aynı |

Koddan okunan beklentim (sonuç değil): kayma duvarında yüz basıncı hücre merkezinden, giriş ve çıkış hayaleti komşu
hücreden sıfırıncı mertebe dışdeğerlemedir; M1 L∞ duvarda, M2/M4 girişte ve çıkışta ölçütü TUTMAYABİLİR.
Tutmazsa mertebenin nerede düştüğü (giriş / çıkış / duvar / eksen / iç) ayrı ayrı ölçülür.

## 2. Ağ yakınsaması (üç ağ, r ≥ 1,3; `hrma.utils.gci`, Fs = 1,25; ek olarak Fs = 3)
Büyüklükler: debi, itki (vakum: ∫(p + ρu_z²)dA çıkışta), boğaz duvar basıncı, tepe ısı akısı.
| No | Vaka | Ölçüt |
|---|---|---|
| G1 | Euler, Back lülesi: gözlenen mertebe | monoton ve p ∈ [1,5; 2,5] (debi, itki, boğaz p_w) |
| G2 | aynısı, en ince ağda GCI | debi ≤ %0,1; itki ≤ %0,1; boğaz p_w ≤ %1 |
| G3 | Euler, HRMA sıvı örneği nozulu: aynı üç büyüklük | G1 ve G2 ile aynı |
| G4 | Viskoz (laminer) Back lülesi: tepe q_w | p ∈ [1,0; 2,5], GCI ≤ %5 |
| G5 | Türbülanslı (SA-neg) Back lülesi: tepe q_w | GCI ≤ %10; üç ağ da yakınsamalı (`reason = converged`) |

## 3. Yayımlanmış ölçüm ve çözümler
| No | Vaka | Referans | Ölçüt |
|---|---|---|---|
| D1 | Back–Massier–Gier 30°–15° duvar basıncı, Euler, koşu 268 ve 262, yapışık delikler 5–29 | JPL TR 32-415 Rev.1 Tablo B-2 (`data/validation/nozzle_back_massier_gier_1964.json`) | her delikte göreli fark ≤ %7 (TR 32-654 s. 9–10'un delik boyu yanlılığı) ve RMS ≤ %4 |
| D2 | Boğaz duvar p/p_t ⟷ Sauer (W = 1 + 1/(4R)) | NACA TM 1147 Denk. 20(b)'den türetim | göreli ≤ %3 |
| D3 | Debi katsayısı, 30°–15° ⟷ Hall serisi | JPL TR 32-654 errata Denk. 4 (0,9943) | ≤ 0,002 |
| D4 | Debi katsayısı, 45°–15° (r_c/r_th = 0,625) ⟷ ölçüm 0,985 | Cuffel–Back–Massier 1969, VNAP2 LA-8872 s. 23 aktarımı (makale okunmadı) | ≤ 0,005; VNAP2 hesabı 0,983'e ≤ 0,003 |
| D5 | Duvar ses noktası ξ/r_th | JPL TR 32-654 Tablo 1: 30-15 0,15–0,16; 45-15 0,13–0,14 | aralığın ±0,01 dışına taşmaz |
| D6 | Taylor–Maccoll, 10° koni, M 2,35 | kendi ODE çözümüm (iki yolla) | koni yüzey basıncı ≤ %1; şok açısı ≤ 1° |
| D7 | Back koşu 268 duvar ısı akısı, SA-neg | Tablo B-3 | delik başına ≤ %21 (kaynağın en büyük hatası); tepe yeri z/L 0,573 ± 0,03 |

## 4. HRMA'nın bugünkü sayılarıyla kıyas (hüküm yok, fark ve yön yazılır)
C_D = 0,98 (`THROAT_DISCHARGE_COEFFICIENT`); 1B lüle kaybı λ = ½(1 + cos α) ve `NozzleFlow1D` sürtünme payı.

## 5. Ters mutasyon (en az üç; her biri ilgili sınamayı düşürmeli)
X1 kaynakta çevresel basınç terimi p/r silinir → M1. X2 çekirdek birinci mertebeye alınır (`second_order=False`) → mertebe ≈ 1 → M1.
X3 koni yarım açısı 10° → 11° → D6. X4 GCI'da ince ve kaba takas → sınıf değişir. X5 Sauer'de R yerine 1/R → D2.
