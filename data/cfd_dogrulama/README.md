# data/cfd_dogrulama — 2B akış doğrulamasının referans verisi

- `lule_45_15_cuffel.json`: 45°–15° konik lüle (r_c/r_th = 0,625). Geometri ve duvar basıncı JPL TR 32-654 (1964)
  Şekil 4'ten sayısallaştırıldı: basınçta okuma payı ±0,012, konumda ±0,03 in. Debi katsayısı 0,985 VNAP2
  raporunun (LA-8872 s. 22–23) aktarımıdır; Cuffel–Back–Massier 1969 makalesi okunmadı.
- 30°–15° lülenin (Back–Massier–Gier) tabloları burada TEKRARLANMAZ: `data/validation/nozzle_back_massier_gier_1964.json`.
- `tmr_tumsek.json`: NASA TMR 2D tümseği (M 0,2; Re 3·10⁶), 1409×641 ağda CFL3D ve FUN3D'nin c_f ve c_p değerleri,
  SA ve SST-2003m, 17 ve 16 istasyon. 23 Ara 2026'da web sayfası olarak okundu; iki kodun farkı c_f'te en çok %1,3.
  Kullanan: `native/cfd/tools/sst_sinav/` (`KABUL.md`).

Kullanan araçlar ve kabul ölçütleri: `native/cfd/tools/dogrulama/` (`KABUL_2B.md`).
