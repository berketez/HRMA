# 3B ağ üreteci: kabul ölçütleri (ölçümden ÖNCE yazıldı, 22 Ara 2026)

Sözleşme: `native/cfd/SOZLESME_3B.md` (`hrma-mesh3d/1`). Tutmayan ölçüt gevşetilmez; `OLCUM.md`'de adıyla KALDI yazılır.

`L`: ağın sınır kutusu köşegeni. `S_ref`: o hücrenin en büyük yüz alanı (küresel değer değil; daha sıkı).

| No | Ölçüt | Eşik |
|---|---|---|
| K1 | Her sınır yüz hücresi kaç arayüze ya da yamaya ait | tam 1 (tam sayı sayımı) |
| K2 | Arayüzde düğüm farkı | ≤ 1e-12·L; tek nozul ve tek jette 0 (bit-aynı) |
| K3 | Hücre kapanışı \|ΣS\| | ≤ 1e-14·S_ref |
| K4a | Silindir, koni ve üç HRMA konturu: hacmin dönel cisme yakınsama mertebesi (θ, x, r birlikte ×2) | 2,0 ± 0,1 |
| K4b | Toplam hacim ⟷ aynı köşeli çokgen kesitli kesik piramitlerin kapalı formülü | göreli ≤ 1e-12 |
| K5 | Duvar düğümünün kontura uzaklığı | ≤ 1e-9 m; ağın boğaz yarıçapı konturun en küçüğüne bit-eşit |
| K6 | θ → −θ ve 90° dönme bakışımı (tam çevre nozul, tek jet) | düğüm kümesi farkı 0 |
| K7a | Büyüme: ardışık kenar oranı, arayüz geçişi dahil (nozul, tek jet) | ≤ 1,2 |
| K7b | Büyüme, demet ve port ağı: eksen boyu ve duvara dik | ≤ 1,2; enine/çevresel ≤ 1,5 |
| K7c | En küçük yüz köşe açısı | nozul ve tek jet ≥ 35°; demet ve port ≥ 25° |
| K7d | En-boy | sıkıştırmasız ağ ≤ 10; duvara sıkıştırılmış ağ ≤ 1000 |
| K7f | Enine ızgara çizgisinin düğümde dönmesi, blok içi (nozul, tek jet). **19:15'te eklendi**: kesit görüntüsünde O bloklarında zikzak görüldü, K7a–K7e onu görmüyordu. Eşik onarımdan ve ölçümden önce yazıldı | ≤ 3·90°/n_core |
| K7e | İstenen ilk hücre boyu | göreli ≤ 1e-9 |
| K8 | Serbest akım (M = 0, 0,3, 2; akış yönü eksene eğik), kendi NumPy akı toplamı | ≤ 1e-13·\|F\|·S_ref; toplam sınır akısı da |
| K9 | Bozuk girdi listesi | hepsi adlı ret (`MeshError.code`) |
| K10 | Eşleyici: bloklar rastgele sağ elli yeniden dizinlenince (24 dönme) ve bölününce (T kavşağı) | bütün arayüzler bulunur; `transform` determinantı +1; K1–K3 aynen |
| K11 | 10 milyon hücre, 2 iş parçacığı | üretim ≤ 10 s, denetim ≤ 60 s, tepe bellek ≤ 4 GB |
| K12 | Görüntü: kelebek geçişinde bükülme, dudakta ezilme | gözle yok; ölçüsü K7 |

Kaynaklar:
- Kelebek köşesinde üç blok buluşur; eşit bölüşüm 360°/3 = 120°. Kenar eğrisi bu açıdan türetildi (`nozzle_mesh.kite_side`), ayarlanmış sayı değil.
- Yüz vektörü ½·(köşegen × köşegen): çift doğrusal yüzün tam alan vektörü; Σ = 0 cebirsel özdeşlik.
- Hücre hacmi üç doğrusal eşlemenin tam hacmi; bağımsız yol 2×2×2 Gauss karesi (testte).
