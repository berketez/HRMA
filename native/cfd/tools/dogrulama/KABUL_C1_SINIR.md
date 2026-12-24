# C1 · 2B SINIRLAR — kabul ölçütleri (23 Ara 2026, koddan ve koşumlardan ÖNCE yazıldı)

Seçenek: `boundary_order` (1 = bugünkü, 2 = yeni). Ağlar ve bantlar `KABUL_2B.md` ile AYNI; hiçbiri gevşetilmez.
Tutmayan ölçüt adıyla ve bulunan kökle yazılır.

| No | Ölçüt |
|---|---|
| B1 | `boundary_order=1`: C++ ve Python kalıntısı değişiklikten önceki yapıyla bit-aynı (Euler kayma, kaymaz, Pb'li, core_pressure; viskoz izotermal/adyabatik/μ_t) |
| B2 | `boundary_order=2`: C++ (`ref`) ⟷ Python kâhini göreli ≤ 1e-12 (aynı vakalar) |
| M1–M4 | 48×24 → 96×48 mertebesi ∈ [1,9; 2,3], ρ u_z u_r p, L2 ve L∞ (KABUL_2B §1) |
| M5 | duvar basıncı, debi (Euler); duvar q ve τ (viskoz): L2 mertebesi ∈ [1,9; 2,3] |
| M6 | Pb verilmemiş viskoz çıkış: `core_pressure` ve sıfır-ikinci-türev ayrı ayrı, çıkış basıncı düzgün üretilmiş alanda. Doğru olan = L2 mertebesi ≥ 1,9; ikisi de tutarsa hatası küçük olan |
| M7 | Pb verilmemiş, uçlar genel alanda Newton 12×6, 16×8, 24×12, 48×24'te kesme hatasının 1e-3'ünün altına iner |
| G1, G3 | Back ve sıvı örneği: debi, itki, boğaz duvar p mertebesi ∈ [1,5; 2,5], monoton (KABUL_2B §2 ağları); G3 ayrıca GCI ≤ %0,1; %0,1; %1 |
| D2 | boğaz duvar p ⟷ Sauer ≤ %3 |
| D5 | ses noktası 45°–15°: 0,12–0,15 |
| R1 | Bugün geçen G2, D1, D3, D4, D5 (Back), D6 geçmeye devam eder |
| W1 | Duvar türevi: aynı kaba duvar ağında (üretilmiş viskoz alan, 24×12) q ve τ L2 hatası bugünkünden büyük değil; ayrıca verilen TAM alanda (çözüm yok) q mertebesi bugün ≈ 1, yeni ≥ 1,9 |
| W2 | Back laminer (G4'ün 3 ağı) tepe q: önce/sonra tablo, hüküm yok |
| P1 | Yayımlanan boğaz duvar basıncı duvar yüzü değeridir: Back 128×24'te yakınsak değere uzaklık ≤ %0,5 (hücre değeri bugün ≈ %2) |
| K1 | Sıvı örneği, C2 düzgün kontur: boğaz duvar p mertebesi ∈ [1,5; 2,5] ve GCI ≤ %1; kırık çizgi hâli ayrı satır |
| E1 | Hibrit, katı, sıvı örneği `/api/cfd/nozzle`: `boundary_order` 1 ve 2, alan alan önce/sonra |

Ters mutasyon (her biri ilgili sınamayı düşürmeli): X1 girişte J⁻ dışdeğeri 1,5/−0,5 → 1/0; X2 kayma duvarı hayaleti eski ayna;
X3 duvar türevinde d₂ ağırlığı silinir (tek nokta); X4 çıkışta doğrusal yerine kopya. X1–X4 M ölçütlerinde ya da B2'de düşer.
