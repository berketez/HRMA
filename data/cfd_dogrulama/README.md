# data/cfd_dogrulama — 2B akış doğrulamasının referans verisi

- `lule_45_15_cuffel.json`: 45°–15° konik lüle (r_c/r_th = 0,625). Geometri ve duvar basıncı JPL TR 32-654 (1964)
  Şekil 4'ten sayısallaştırıldı: basınçta okuma payı ±0,012, konumda ±0,03 in. Debi katsayısı 0,985 VNAP2
  raporunun (LA-8872 s. 22–23) aktarımıdır; Cuffel–Back–Massier 1969 makalesi okunmadı.
- 30°–15° lülenin (Back–Massier–Gier) tabloları burada TEKRARLANMAZ: `data/validation/nozzle_back_massier_gier_1964.json`.

Kullanan araçlar ve kabul ölçütleri: `native/cfd/tools/dogrulama/` (`KABUL_2B.md`).
