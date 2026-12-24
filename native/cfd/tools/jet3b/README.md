# 3B jet ve yan yük vakası (A16, 23 Ara 2026)

Ölçütler koşulardan önce: `data/cfd3d_referans/plume/olcut_plume3d.json`, `data/cfd3d_referans/a5/kurulum/olcut_kurulum.json`. Bütün komutlar depo kökünden, `PYTHONPATH=native/cfd/build/fast/site`.

| Betik | Ne yapar |
|---|---|
| `kos3b.py <vaka> --n-core 12 --out D` | soğuk hava vakası, 60°'lik 3B dilim, zaman ortalaması |
| `kos2b.py <vaka> --cells 15 --out D` | aynı vaka, aynı pencere, 2B sürücü |
| `prob.py --tips … [--laminar] [--no-probe] --out D/prob.json` | statik basınç probunun eksende gezdirilmesi |
| `sivi_jet.py --altitude-km 0 --kind 3b\|2b --out D` | HRMA sıvı örneğinin jeti |
| `kiyas.py D [sonuc.json]` | ölçüt tablosu |
| `ciz.py eksen\|prob\|jet\|yanyuk D png [iz]` | görüntüler |
| `baars_kontur.py` | Baars 2012 Şekil 6'nın vektör yolundan TOP konturu ve duvar basınçları (`pdftocairo` ister) |
| `yan_yuk_kaba.py euler\|sa --out D` | konturun sınanması; ayrılmış kaba çözüm (başlangıç alanı) |
| `yan_yuk_kos.sh <dizin> <saat> [seçenek]` | asıl yan yük koşusu: tek komut, sürdürülür, `DUR` dosyasıyla durur |
| `mutasyon.py <geçici dizin>` | ters mutasyon |

Asıl koşu A17'nin zaman doğru çekirdeğini ister. Birleşik ağaçta ek ayar gerekmez; ayrı ağaçta:

```bash
Z=/Users/apple/HRMA-wt/v310/cfd3b-zaman
HRMA_NATIVE_SITE=$Z/native/cfd/build/fast/site HRMA_URANS_TREE=$Z \
  native/cfd/tools/jet3b/yan_yuk_kos.sh ~/HRMA-calisma/yan-yuk/n24 10 --n-theta 24 --first-cell 2e-5
```
