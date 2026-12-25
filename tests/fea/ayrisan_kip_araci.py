"""Yayımlanan kipin birincilden farklı olduğu yapısal koşu (T20, 24 Ara 2026).

Köprü iki eksenel kısıt kipini de çözer ve düşük emniyetliyi yayımlar. Kapı
("yayımlanan kip kendi ağ yakınsamasını göstermeli") yalnız yayımlanan kip
birincil kip değilse çalışır. Hangi kipin düşük çıktığı motora ve kesite
bağlıdır (3.1.0'da nozul çizilen gövdeyle ağlanınca yer değiştirdi); o yüzden
araç kipi sabit yazmaz: birincil olarak düşük OLMAYAN kipi seçer. Ürünün kendi
``axial_fix`` parametresi kullanılır, yama yok.
"""


def ayrisan_kosum(kos):
    """``kos(axial_fix)`` köprü koşusudur; yayımlanan ≠ birincil olan döner."""
    from hrma.fea.structural_axisym import AXIAL_FIX_MODES
    denenen = {}
    for kip in ('z_max', 'z_min'):
        assert kip in AXIAL_FIX_MODES
        s = kos(kip)
        kd = s['meta']['kisit_duyarliligi']
        if kd['yayimlanan_kip'] != kd['birincil_kip']:
            return s
        denenen[kip] = (kd['birincil_min_safety_factor'],
                        kd.get('karsit_min_safety_factor'))
    raise AssertionError(
        f'iki kip de kendini yayımladı; emniyetler eşit olmalı: {denenen}')
