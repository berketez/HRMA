# Yanma kimyası — kabul ölçütleri (22 Ara 2026, hiçbir ölçüm görülmeden yazıldı)

Bağımsız ikinci yol: Cantera 3.1.0 (yalnız sınamada). Ortak veri sorununu ayırmak için kıyas, HRMA'nın kendi JSON'undaki
sayılardan kurulan Cantera nesnesiyle yapılır; JSON ayrıca dağıtım dosyasına (`gri30_highT.yaml`) karşı denetlenir.
Tutmayan ölçüt gevşetilmez; raporda adıyla yazılır.

| No | Nicelik | Ölçüt | Koşul |
|---|---|---|---|
| K1 | cp, h, s, e, T(e) | göreli ≤ 1e-10 (h: cp·T ölçeği) | her tür, 300–5000 K, ≥ 20 sıcaklık |
| K2 | tepkime net hızı ve tür üretim hızı | ≤ 1e-8; tepkime: göreli (ileri/geri hızın büyüğü ölçeği); tür: üretim+tüketim ölçeği | rastgele ≥ 50 durum, 600–3500 K, 0,1–200 bar, her ayrıntılı mekanizma |
| K3 | analitik Jacobian | merkezi farkla ≤ 1e-6 (sütun ölçeği) | aynı durumlar |
| K4 | tutuşma gecikmesi (sabit hacim, dT/dt tepesi) | Cantera ile ≤ %0,5 | ≥ 12 koşul: H₂/O₂ ve CH₄/O₂, 1–100 bar, φ 0,5–2, sıcaklık taraması |
| K5 | `advance` öğe korunumu | göreli ≤ 1e-12 | K4 koşulları + rastgele adımlar 1e-9–1e-3 s |
| K6 | `advance` son durumu | T ≤ 1e-4 göreli, ana türler (Y > 1e-3) ≤ 1e-3 göreli, Cantera'nın sıkı toleranslı çözümüne karşı | en az 6 durum |
| K7 | denge (p,h) ve (v,e) | T ≤ 0,1 K; mol kesri farkı ≤ 1e-6 (mutlak) | H₂/O₂, CH₄/O₂, N₂O/C₄H₆; 1–200 bar; O/F taraması |
| K8 | RocketCEA oda sıcaklığı ve c* | fark ölçülür; > %0,5 ise neden ayrıştırılır (tür kümesi, ısıl veri, yoğuşuk faz) | H₂/O₂, CH₄/O₂, N₂O/HTPB; 20 ve 100 bar |
| K9 | yayımlanmış tutuşma deneyi | ölçülen/hesap oranı 0,5–2 içinde (mekanizmanın kendi saçılımı düzeyi) | en az bir şok tüpü serisi |
| K10 | taşınım (μ, λ, D) | Cantera `mixture-averaged` ile ≤ %3 (çarpışma integrali kaynağı farklı) | 300–3500 K, saf tür ve karışım |
| K11 | zaman integratörü mertebesi | sabit adımla ölçülen mertebe ≥ 3,7 (kuramsal 4) | düzgün rejim |
| K12 | fail-closed | NaN, negatif Y, ΣY ≠ 1, aralık dışı T, bozuk boyut, yakınsamama → adlı istisna | birim testleri |
| K13 | debug (ASan+UBSan+FPE tuzağı), ref, fast | aynı testler yeşil; fast'ta sonluluk | — |
| K14 | ters mutasyon | en az 5 bozma, hepsi yakalanır | — |

Hız için eşik konmaz, ölçülür: hücre başına µs (tepkimeli / tepkimesiz) ve Cantera ile oran.

## Ek (22 Ara 2026, iskelet mekanizması üretilmeden ÖNCE yazıldı)

| No | Nicelik | Ölçüt | Koşul |
|---|---|---|---|
| K15 | CH₄/O₂ iskelet mekanizması ⟷ `ch4o2_gri30` | tutuşma gecikmesi ≤ %10; tutuşma sonrası sıcaklık ≤ 10 K | eleme koşulları: 20 ve 100 bar, 1300 ve 1700 K, φ 0,6 / 1 / 1,6; ayrı **sınama** koşulları (elemede kullanılmaz): 50 ve 200 bar, 1200, 1500 ve 2000 K, φ 0,8 / 1,3 |
| K16 | N₂O/C₂H₄ iskelet mekanizması ⟷ `n2o_c2h4_gri30` | K15 ile aynı sınırlar | K15 ile aynı p, T, φ (eleme ve sınama ayrı); üretilmeden önce yazıldı |
