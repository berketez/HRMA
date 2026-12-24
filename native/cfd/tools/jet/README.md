# Jet ölçümleri (G8, 24 Ara 2026)

Ölçütler `docs/scofield/raw/OH/V310/son-jet/KABUL_G8.md`, sonuçlar `SONUC_G8.md`, ham çıktı `kosu/`. Komutlar depo kökünden, `PYTHONPATH=native/cfd/build/fast/site`.

| Betik | Ne yapar | Süre |
|---|---|---|
| `tabaka_benzesim.py 1b <json>` | Karışım tabakası büyümesi, HRMA çekirdeğinden bağımsız 1B benzeşim çözümü (SA, SA-comp) | ~30 s |
| `tabaka_benzesim.py 2b <json>` | Aynı vakalar çok bloklu çekirdekle, dört kalınlık ve duyarlılıklar | ~1 dk |
| `ns_m20_nozul.py <json>` | Norum–Seiner Mach 2 nozulu: TM-84521 Şekil 4'ün ölçüleriyle, çıkışı düzgün olacak duvar | ~1 dk |
| `ns_m20_ayrilma.py <nozul.json> <json> --model sst sa_neg --ag 0 1` | Sürtünmeli çözümde ayrılma yeri | ağ başına 1–3 dk |
| `ns_m20_jet.py <nozul.json> <json> --cut 0 0.297` | Ayrılma yerinin şok hücrelerine etkisi (2B jet) | ~10 s |
| `gece_yan_yuk.sh [dizin] [saat] [iş parçacığı]` | Yan yük doğrulama koşusu (`python -m hrma.cfd3d.cases_sideload`), gecelik, sürdürülebilir | bütçe kadar |
