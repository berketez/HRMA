# native/liquid — tank içi sıvı CFD'si (sözleşme)

Sıkıştırılamaz iki fazlı (sıvı + gaz) serbest yüzey çözücüsü. **Ürüne bağlama YOK**; `hrma/`, `app.py`, arayüz ve paketleme bu turda değişmez.

## Kapsam
- Geometri: düzlemsel 2B, eksenel simetrik 2B, 3B kartezyen (silindir tank yarım model olarak). Eğri duvar ve kubbe kesirli hacim/yüzey açıklığıyla, perde sıfır kalınlıkta kapalı yüzeyle.
- Fizik: yerçekimi ve zamana bağlı ivme (üç bileşen, tablo), yüzey gerilimi, laminer viskozite, verilen debili ya da verilen basınçlı açıklıklar.
- Çıktı: hacim kesri, hız, basınç; her adımda sıvı hacmi, ağırlık merkezi, duvar kuvveti ve momenti, momentum, kinetik enerji, çıkıştan geçen sıvı ve gaz hacmi.

## Dışarıda kalanlar (beyan)
- Duvar varsayılan olarak kayandır: düz çeper sönümü çıkmaz, `slosh_analysis.duz_ceper_sonumu` geçerliliğini korur. `no_slip` ızgara çizgisine paralel duvarda doğrulandı (düzlem ve boru Poiseuille ≤ %2); eğri duvarda doğrulanmadı, tank ölçeğinde sınır tabakası çözülmez. Türbülans modeli yok.
- Faz değişimi ve gaz sıkışabilirliği yok: N₂O'nun kaynayarak kendini basınçlandırması çözülmez; ullage basıncı `p`'ye dışarıdan sabit eklenir. Yoğunluklar koşu boyunca sabittir.
- Yarım 3B model dönel (swirl) çalkantıyı dışlar; tam tank modeli simetrik uyarıda yarım modele eşittir (test), dönel hareketin kendisi doğrulanmadı.
- Çıkışta girdap yok (eksenel simetrik, dönüşsüz): girdaplı emme daha erken olabilir.

## Diziler
`(nz, ny, nx)`, float64, C-bitişik; x en hızlı. y tank eksenidir. 2B'de `nz = 1`; eksenel simetride x = r. `cm` akışkan kesri × metrik, `fm[d]` yüzey açıklığı × metrik (metrik: düzlemselde 1, eksenelde r). Alan sınırındaki açık yüzey bir `opening`'e ait olmak zorundadır. `tools/tank_geometry.py` bu dizileri bir `inside(x, y, z)` işlevinden kurar.

## Fail-closed
Sonlu olmayan ya da [0, 1] dışı kesir, uyumsuz boyut, tanınmayan/eksik alan, sahipsiz açık yüzey, yakınsamayan Poisson, hız patlaması → adlı istisna (`ValueError`, `SolverFailure`, `FloatingPointError`). Kırpılan hacim `clip_total`'da, eğrilik kurulamayan yüzey sayısı `curvature_fallback`'te yayımlanır. Kayan nokta bayrağı güvencesi `debug` ve `ref`'tedir; `fast`'ta her adımda sonluluk denetimi vardır.

## Komutlar
```
native/liquid/derle.sh debug|ref|fast          # native/liquid/build/<yapılandırma>/site
python native/liquid/tools/verification.py [ad[:anahtar=değer,...]]   # KABUL.md koşuları
python native/liquid/tools/engine_tanks.py <motor.json> <dizin> [ox:|fuel:]slosh|drain|drain_dome|drain_flight ...
python native/liquid/tools/plot_tank.py <dizin>
pytest tests/liquid_native
```

## Ürüne bağlama için devir
1. Girdi: `motor.oxidizer_tank_slosh` (çap, boy, doluluk, yoğunluk), `motor.tank_blowdown` (ṁ(t), envanter, basınç, sıcaklık); sıvı motorda `calkanti_arayuz` tank profili → `inside`.
2. HRMA'da OLMAYAN girdi: çıkış borusu çapı ve dip şekli (kullanıcıdan istenmeli; varsayılan yayımlanacaksa beyan edilmeli).
3. Koşu arka plan iş parçacığında ya da ayrı süreçte (`advance` GIL'i bırakır; çözücü tek iş parçacıklı), ilerleme `t / t_end`.
