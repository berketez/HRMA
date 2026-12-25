# app.py bölücü: kullanım (tek sayfa)

`hrma/app.py`'yi uç ailelerine ayırır: `hrma/uclar/<aile>.py` + `hrma/uclar/ortak.py` + ince `hrma/app.py`. Hiçbir satır yeniden yazılmaz, yalnız yer değiştirir. Betik her koşuda **bugünkü** dosyayı ölçer.

| Komut (depo kökünden) | Ne yapar |
|---|---|
| `python tools/app_bol/goc.py --kuru` / `--uygula` | `app.py` metnini okuyan testleri ortak yardımcıya çevirir. Bölmeden ÖNCE koşulur, sonuç değiştirmez |
| `python tools/app_bol/bol.py --kuru` | Ölçer ve bütün denetimleri koşar, yazmaz |
| `python tools/app_bol/bol.py --cikti DİZİN` | Dosyaları başka dizine yazar |
| `python tools/app_bol/bol.py --uygula --rapor r.json` | Ağaca yazar. Denetim düşerse hiçbir dosya değişmez, çıkış kodu 1 |
| `python tools/app_bol/bol.py --geri` | Bölünmüş ağaçtan tek `app.py`'ye döner (sonradan yapılan düzeltmeler dahil) |
| `python tools/app_bol/yanit.py kos …` / `karsilastir …` | Uç yanıtlarını iki ağaçta alır ve karşılaştırır |

## Bağlama günü

1. Bütün dallar birleşmiş, ağaç temiz. O andan bölme commit'ine kadar kimse `hrma/app.py`'ye ve testlere yazmaz.
2. `goc.py --uygula` → çıktıdaki `elle_bakilacak` listesine göz at (dış araçla `grep` koşan testler; 23 Ara listesindeki 7 çağrıdan biri tarifli, altısı yola bağlı değil) → commit ("test göçü").
3. `bol.py --kuru`. "Aile haritasında olmayan görünüm işlevi" derse önerilen aileyi `aileler.py`'ye yaz (ya da `--ata işlev=aile`), yeniden koş.
4. Özgün ağacın kopyasını al (`git archive`), yanıtlarını iki ayrı süreçte kaydet: `yanit.py kos --kok ÖZGÜN --cikti o1`, sonra `--cikti o2`.
5. `bol.py --uygula --rapor bolme_rapor.json`.
6. `yanit.py kos --kok . --cikti b1`, `yanit.py karsilastir o1 o2 b1` → çıkış 0 olmalı.
7. `pytest tests/test_v310_app_bolme.py` ve `python tools/iddia_lint.py --check`.
8. TEK commit; iletiye rapordaki `girdi_sha256` yazılır. Elle düzeltme bu commit'e girmez.
9. Tam test takımı, önce/sonra. Tabanda zaten kırmızı olan testlerin İLETİSİ de kıyaslanır (`docs/scofield/raw/OH/V310/app-bolme/olcum/kirmizi_ileti_kiyas.py`): bölünme eski bir kırmızının arkasına yeni kayıt ekleyebilir. Yeni kırmızı çıkarsa bölmeyi geri almak: `git revert` ya da `bol.py --geri`.

**Geç kalan dal:** `bol.py --geri` → commit → dalı birleştir (tek `app.py`'ye karşı, çakışmasız) → `bol.py --uygula` → commit.

## Bölündükten sonra

- Yeni uç: ilgili `hrma/uclar/<aile>.py`'ye `@app.route(...)` ile yazılır. Oradaki `app` Flask'ın vekilidir; `app.config` çalışır, uç adı önek almaz.
- Birden çok ailenin kullandığı yardımcı `ortak.py`'ye konur. Aile, aileden ithal etmez.
- Yeni ad `hrma.app` üzerinden de okunacaksa `app.py`'deki işaretli ithal bloğuna eklenir ya da `bol.py --uygula` yeniden koşulur (bloğu yeniden üretir; aynı girdiye aynı çıktı).
- `setattr(hrma.app, 'X', …)` ve `patch('hrma.app.X')`, X'i taşıyan bütün uç modüllerine yansır. Yalnız uç modülünü yamalamak ötekilere yansımaz.
- Uygulama metnini okuyan test `tests/support/uygulama_kaynagi.py` kullanır (`oku`, `kaynak`, `sembol`, `tara`). Doğrudan okuyanı `tests/test_v310_app_bolme.py` yakalar.
- `# >>> app_bol` … `# <<< app_bol` arası ve uç modüllerinin gövde işaretinden önceki başlık üretilmiştir.
- `tests/support/uygulama_sirasi.json` yalnız özgün sırayı tutar; elle değiştirilmez.

## Betiğin adıyla durduğu haller

Haritada olmayan görünüm işlevi · taşınan kodda `global X`, `globals()`, `exec`, `eval`, çıplak `app` ya da `app.x = …` · tanınmayan `@app.<dekoratör>` · `import *` · geri kurulan metin özgünden farklı · tanımsız ad · aileden aileye ithal · url_map, ad alanı değeri, istek kancası ya da yama köprüsü farkı.
