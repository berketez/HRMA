# Görsel kabul hattı

STEP dosyasından başlar: görüntüde görülen, mühendisin açacağı katıdır.

```
python tools/step_karne.py motor.step --out <dizin>                       # ayrıntı karnesi
python tools/cad_kabul/agla.py motor.step montaj.json ag.npz              # ağ + gerçek kesit
python tools/cad_kabul/onizleme.py ag.npz <kare>                          # 7 sabit kamera + kimlik karesi
python tools/cad_kabul/etiket_bindir.py <kare> ag.npz montaj.json [--en]  # parça adları
python tools/cad_kabul/denetim.py <kare> ag.npz montaj.json [--tekrar <kare2>]
timeout 300 blender -b --factory-startup -P tools/cad_kabul/render_blender.py -- ag.npz cikti.png yarim_kesit 40
python tools/cad_kabul/kontak_sayfasi.py --motor liquid …                 # tek sayfa HTML
```

`montaj.json` = `{"plan": …, "montaj": …}` (`build_full_assembly` çıktısı; örnek üretici `docs/scofield/raw/OH/V310/cad-karne/araclar/montaj_kur.py`).

- **Önizleme ekran kartı ister** ve yazılımsal GL görürse durur.
- **Blender 5.3.1:** yeni sürümün ilk karesi ekran kartı programlarını derler (yük altında 168,5 s). Sonraki kareler 1600 × 900 ve 40 örnekte 5,2–9,0 s. "Takıldı" sanmadan önce ilk kareye 300 s verin.
- Denetim ölçütleri: `docs/scofield/raw/OH/V310/cad-karne/OLCUTLER.md`. Hedef görsellere piksel benzerliği (SSIM) bilerek ölçülmez.
- Hedef görseller depoya girmez; `kontak_sayfasi.py --hedef <dizin>` yalnız yerel kopya içindir.
