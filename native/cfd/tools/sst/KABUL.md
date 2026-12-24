# SST-2003m taşınımı: kabul ölçütleri (23 Ara 2026, A29; koşumdan ÖNCE yazıldı)

Model: NASA TMR `sst.html`, sürüm SST-2003m (P = μ_t S², S = √(2S_ijS_ij); (2/3)ρk gerilmede ve
enerjide yok). Duvar: k = 0, ω_w = 10·6ν/(β1 Δd1²) (Menter 1994, AIAA J. 32(8) 1598–1605; metni
okunmadı, bağıntı TMR'den). Δd1 = ilk hücre merkezinin duvara dik uzaklığı.

| No | Ölçüt |
|---|---|
| T1 | C++ kalıntısı (taşınım, difüzyon, kaynak, F1, μ_t) ⟷ bağımsız NumPy kâhini, eğik duvarlı lüle ağı, iki şema: bileşen başına en büyük fark / en büyük büyüklük ≤ 1e-12 (`ref`) |
| T2 | Düzgün akım (düz boru, düzgün u, k, ω): taşınım + difüzyon ≤ 1e-12 × ρuφ/L; gerilme 0 iken üretim tam 0 |
| T3 | Korunum: Σ V·(taşınım) ve Σ V·(difüzyon) = sınır akılarının toplamı, bağıl ≤ 1e-12 |
| T4 | Üretilmiş çözüm (eğik duvar, k ve ω birlikte, donmuş akış, kaynak dahil): çözüm hatasının L2 mertebesi, son iki ağ çiftinde, `muscl2` ile ≥ 1,8 (k ve ω ayrı ayrı); `upwind1` ≥ 0,8 |
| T5 | Pozitiflik: her güncellemeden sonra k ≥ 0 ve ω > 0 (Δt 1e-9 … 1e3 s, rastgele alan); kırpma yok, sabit nokta değişmez (Δ = 0 → alan bit-aynı) |
| T6 | Tam gelişmiş boru/kanal, Re_τ = 1000, difüzyon ve örtük adım C++ taşınım işlecinden: y⁺ 30–200'de log yasasından (κ 0,41; B 5,033) sapma ≤ %5; k ve ω kalıntısı ≤ 1e-8 |
| T7 | Düz levha (NASA TMR `flatplate_sst.html`, M 0,2, Re_L 5·10⁶): c_f(x), x ∈ {0,3; 0,5; 0,7; 0,97; 1,2; 1,5; 1,8}'de TMR'nin CFL3D 545×385 SST-**Vm** eğrisine (x = 0,97'de 0,00269085) göre ≤ %3, en ince ağımda; üç ağla yön gösterilir. Çözücümüz eksenel simetrik olduğundan levha, yarıçapı sınır tabakasından çok büyük boru duvarıdır; hazne giriş. SA aynı ağda yan yana |
| T8 | Yakınsama: SA'nın yakınsadığı test lülesinde SST de ortalama akış ≤ 1e-8 ve k, ω kalıntısı ≤ 1e-8 (aynı seçeneklerle; tutmazsa takıldığı düzey ve yer yazılır) |
| T9 | SA ve Euler bit-aynı: taban çekirdeğiyle (C1 ağacının yapısı) aynı girdide bütün çıktı dizileri `array_equal` |
| T10 | Çok bloklu jet: SST'siz yollar bit-aynı; SST düzgün akımda taşınım + difüzyon 0; tek bloklu işleçle aynı gradyan alanında k, ω kaynağı ≤ 1e-12; k ≥ 0, ω > 0 |
| T11 | Karışım tabakası M_c 0,3, SST: C_ω·Φ ∈ [0,065; 0,100] (`jet_viskoz/KABUL.md` K1'in aynı bandı) |
| T12 | Ters mutasyon: en az 8 bozma, hepsi yakalanır |

Örnek sıvı motorda SA ⟷ SST kıyası için kabul bandı YOKTUR: yalnız fark yazılır, yayımlanmaz (K15).

## Sonuçlar (23 Ara 2026, koşumdan sonra eklendi; ölçütler değişmedi)

Kalıntı normu (T6, T8; tanımı buraya koşumdan sonra yazıldı): hacim ağırlıklı ‖R‖/‖yıkım terimi‖, k ve ω ayrı (`sst_residual_norm`).
Kanıt: `docs/scofield/raw/OH/V310/cfd-sst/`.

| No | Sonuç | Hüküm |
|---|---|---|
| T1 | 13 nicelik, 4 ağ, 2 şema: en çok ~1e-15; sürücünün kendi kalıntısı da (ω_w dahil) | geçti |
| T2 | taşınım tam 0, difüzyon ≤ 5e-30, üretim tam 0 | geçti |
| T3 | en çok 1,8e-16 | geçti |
| T4 | `muscl2` k 1,98 / 1,98 (L∞ 1,86 / 1,63), ω 1,99 / 1,99; `upwind1` 1,29–1,43 (son iki çift) | geçti (L2) |
| T5 | 13 Δt, 794 hücre eksiye düşecekti; k ≥ 0, ω > 0; ω adım başına en çok 10 kat iner | geçti |
| T6 | %4,3 (120 hücre), %4,0 (240 hücre) | geçti, sınıra yakın |
| T7 | 136×128: −%0,8 … −%1,2; ağ dizisi x = 0,97'de −5,8 / −2,9 / −1,5 / −0,9 | geçti |
| T8 | 10 çevrim; ortalama akış 2e-13, k 2,9e-9, ω 2,6e-10 (SA 22 çevrim) | geçti |
| T9 | 325 dizi, `fast` ve `ref`: fark 0 | geçti |
| T10 | düzgün akım 0; tek bloklu işleçle ≤ 1,3e-14; k ≥ 0, ω > 0 | geçti |
| T11 | 0,0837; ortam k'sı 10 kat: 0,0832; ince ağ: 0,0784 (süre sınırında) | geçti |
| T12 | 14 bozmanın 13'ü yakalandı, biri eşdeğer (`mutasyon.json`) | **tam tutmadı** ("hepsi" denmişti); eşdeğer olan aşağıda |

T12: μ_t'nin çevrim başında S ile yenilenmesi kaldırılınca hiçbir test düşmez: kararlı kök
aynıdır (μ_t aynı S'yi bir çevrim geç görür), yani bozma eşdeğerdir. S_θθ ve arayüzde k-ω
gradyanı bozmaları ilk testlerden kaçtı; iki test güçlendirildi, sonra yakalandılar.
