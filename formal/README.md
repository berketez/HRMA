# formal/ — HRMA biçimsel doğrulama platformu

Lean 4 + Mathlib ile HRMA'nın çözücülerine verilen **matematiksel varsayımların**
makine ispatları. Bir varsayım yanlışsa çözücü sessizce yanlış dala oturur —
test yeşil kalır, sayı yanlış çıkar. Buradaki teoremler o varsayım sınıfının
bir daha sessizce bozulamamasını sağlar; `check.py` kapısı da teorem ↔ Python
bağının çürümesini engeller.

**Sayılar.** Kayıt defterinde (`registry.json`)
**<!--s:lean_kayit-->64<!--/s--> kayıt** ve
**<!--s:lean_teorem-->64<!--/s--> ayrı teorem** var; kök modül
<!--s:lean_dosya-->8<!--/s--> Lean dosyası içe aktarır. `LeanLab/` altında
<!--s:lean_bildirim-->85<!--/s--> `theorem`/`lemma` bildirimi bulunur; defterdekiler
ana teoremlerdir, kalanı ara adımdır. Bu paragraftaki sayıları
`python3 tools/belge_sayilari.py` defterden ve `LeanLab/`den üretir.

**Son tam derleme (20 Ekim 2026):** `lake build` 8664 işle temiz bitti;
`#print axioms` defterdeki teoremlerin hiçbirinde `sorryAx` bulmadı. O günden
beri `LeanLab/` değişmedi. Bağ denetimi (`--links-only`) Lean gerektirmez ve
test takımıyla birlikte koşar (`tests/test_formal_baglar.py`).

## Dizin

| Dosya | Ne |
|---|---|
| `lean-toolchain` | Lean sürüm pini: `leanprover/lean4:v4.32.2` |
| `lakefile.toml` | Lake proje tanımı; Mathlib `v4.32.2` pinli |
| `lake-manifest.json` | Bağımlılık kilidi (Mathlib rev `905b9581...` dahil) — commit'lenir |
| `LeanLab.lean` | Kök modül: HRMA ispat dosyalarının tamamını içe aktarır |
| `LeanLab/HRMA.lean` | Alan/Mach bağıntısının süpersonik dalda tekliği |
| `LeanLab/HRMANozzleBranch.lean` | Subsonik dal ve `brentq` alt sınırının (1.0001) gerekçesi |
| `LeanLab/HRMAGeometry.lean` | Kesik koni halka hacmi; ince kabuk hatası tam `π·t²·L` |
| `LeanLab/HRMAAtmosphere.lean` | ISA katman tablosunun sınır sürekliliği ve tepe sıcaklığı |
| `LeanLab/HRMAInjector.lean` | Nurick kavitasyon sayısının `P_v`'ye göre hata yönü; orifis sayısı/ligament değişmezleri; hibrit kalıntı ayrıştırması |
| `LeanLab/HRMACfdReferans.lean` | CFD analitik referansları: izantropik özdeşlikler, normal şok RH türetimi, HLLC ara-durum özdeşlikleri, boğulmuş debi türetimi, duvar yıldız durumu |
| `LeanLab/HRMAFinTip.lean` | Süpersonik kanat çarpanında uç Mach konisi kaybı ve narin kol sürekliliği |
| `LeanLab/HRMASCL.lean` | ASME VIII-2 Ek 5-A gerilme lineerleştirmesinin (SCL zar + eğilme) cebri |
| `registry.json` | **Kayıt defteri:** her teorem → koruduğu Python satırının çapa metni (makine-okunur) |
| `check.py` | **Kapı:** derleme + `sorryAx` + bağ denetimi; çıkış kodu 0/1 |
| `HRMA_ISPATLARI.md` | 2 Ağustos 2026 tarihli ayrıntılı ispat kaydı (tarihî anlık görüntü) |

`.lake/` (≈7 GB Mathlib önbelleği ve derleme çıktıları) `.gitignore`'dadır,
depoya girmez.

## Çalıştırma

Gereksinim: [elan](https://github.com/leanprover/elan) (Lean sürüm yöneticisi).
`lean-toolchain` dosyası sayesinde bu dizinde her `lake`/`lean` çağrısı
otomatik olarak 4.32.2 ile çalışır.

```bash
cd formal

# İlk kurulumda (temiz klonda) Mathlib'in hazır derlenmiş dosyalarını indir.
# Bu adım atlanırsa Mathlib sıfırdan derlenir — saatler sürer.
lake exe cache get

lake build            # her şeyi derle ve doğrula
```

Tam denetim (önerilen):

```bash
python3 formal/check.py               # depo kökünden
python3 formal/check.py --skip-build  # derlemeyi atla, aksiyom + bağ denetimi
python3 formal/check.py --links-only  # yalnız bağ denetimi (Lean gerekmez)
python3 formal/check.py --links-only --update-hints   # bağlar temizse kaymış satır ipuçlarını yaz
```

`check.py` üç şeyi denetler ve herhangi biri düşerse **1** ile çıkar:

1. **Derleme** — `lake build` başarılı mı, çıktıda `sorry`/`sorryAx` var mı.
   Mathlib yerelde yoksa adım başlatılmaz (`lake` eksik paketi kendiliğinden
   ağdan indirir); betik kurulum komutunu yazar ve durur.
2. **Aksiyom** — registry'deki her teorem için `#print axioms` çalıştırır;
   teorem yoksa ya da `sorryAx`'a dayanıyorsa hata. (Önbellekli derleme sessiz
   kaldığında bile delikli ispatı yakalar.)
3. **Bağ (çapa tabanlı)** — registry'deki her kaydın Lean ucunda
   `theorem <kısa ad>` bildirimini, Python ucunda `anchor` metnini dosyada
   arar. İkisi de dosyada **tek bir satırda** bulunmalıdır. Çapa hiç yoksa ya
   da birden fazla satırda geçiyorsa **hata** verir; satır ipucuna "en
   yakın" olanı seçmez. `lean_line`/`python_line` yalnız ipucudur: çapa
   tekil bulunup ipucu kaymışsa bağ yerindedir, yalnız bilgi notu basılır.
   Dosya yoksa, yol depo dışına çıkıyorsa ya da kayıt şeması bozuksa da hata
   verir.

## Yeni teorem ekleme akışı

1. İspatı `LeanLab/` altına yaz (ya da mevcut dosyaya ekle); yeni dosyaysa
   `LeanLab.lean`'e `import LeanLab.YeniDosya` satırını ekle.
2. Dosyanın sonuna `#print axioms TeoremAdi` koy (delik denetimi için).
3. `registry.json`'a kayıt ekle: teorem adı, Lean dosya/satır ipucu, koruduğu
   Python dosya/satır ipucu, o satırda geçen ve dosyada **tekil** olan
   `anchor` metni, iki dilde iddia.
4. `python3 formal/check.py` çalıştır — TAMAM demeden commit'leme.
5. `python3 tools/belge_sayilari.py` çalıştır; bu belgenin başındaki sayılar
   yenilenir.

Python tarafında korunan satır silinir ya da değişirse `check.py` hata
verir; çapa yeniden seçilerek bağ bilinçli biçimde yeniden kurulur. Yalnız
satır kayması (yukarıya satır eklenmesi) bağı koparmaz; ipucu
`--update-hints` ile tazelenir. Amaç tam olarak bu: bağın **sessizce**
kopmaması, ama ilgisiz düzenlemelerin de kapıyı kırmızıya çevirmemesi.

## Neyi kanıtlıyor

İspatlar, koddaki formüllerin **Lean'de yeniden yazılmış** hâllerinin
matematiksel doğruluğunu gösterir: monotonluk (kök tekliği), kapalı biçim ↔
integral eşitliği, tablo sürekliliği, hata yönü. Her teorem genel matematik
değil, `hrma/` içindeki belirli bir satırın gerekçesidir; hangi satır olduğu
`registry.json`'dadır.

## Neyi KANITLAMIYOR

Sınırlar:

* **Python'un ifadeyi doğru uyguladığını kanıtlamaz.** Lean ile Python
  arasında otomatik anlam bağı yok; bağ, registry'deki çapa metnidir ve
  `check.py` yalnız o metnin dosyada **tekil olarak durduğunu** denetler,
  anlamını değil. Python tarafının doğruluğu test paketiyle (`tests/`)
  sınanır.
* **Fiziksel model seçimini kanıtlamaz.** "Nurick ölçütü doğru ölçüttür",
  "ISA 1976 doğru atmosferdir" birer deney/standart sorusudur, ispat sorusu
  değildir. İspatlanan, seçilen modelin matematiksel tutarlılığıdır.
* **Kayan nokta aritmetiğini modellemez.** Teoremler gerçel sayılar (ℝ)
  üzerinde geçerlidir; yuvarlama/taşma davranışı ayrı bir konudur.
* **Kapsam seçicidir.** Kayıt defterindeki teoremler, denetimlerde fiilen
  hata çıkmış sınıfları (kök tekliği, hacim formülü, tablo tutarlılığı),
  hata-yönü analizlerini, CFD test merdiveninin analitik referans
  bağıntılarını (izantropik, normal şok, HLLC ara-durum, boğulmuş debi,
  duvar yıldız durumu), kanat uç kaybını ve SCL gerilme lineerleştirmesini
  kapsar; HRMA'nın bütün fiziği biçimselleştirilmiş değildir. Sayısal
  çözücünün kendisi (ayrıklaştırma, akı seçimi, zaman ilerletme) ispat
  konusu değildir — test merdiveni doğrular. Yeni varsayımlar yukarıdaki
  akışla eklenir.

## Köken

Bu platform 14 Ağustos 2026'da `~/Desktop/dosyalar/lean-lab` çalışma
alanından depoya taşındı (kaynak silinmedi). Kaynaktaki `Basic.lean`
(kurulum alıştırması; `hata_sinirli` teoreminde **kasıtlı** bir `sorry`
içerir, Aristotle denemeleri için hedef) HRMA ile ilgisiz olduğu ve kapının
`sorry` denetimini anlamsızlaştıracağı için bilinçli olarak **taşınmadı**.
