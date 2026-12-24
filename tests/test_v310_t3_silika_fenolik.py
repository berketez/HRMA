"""V310/T3: silika-fenolik yoğunluğu ve özgül ısısı NASA SP-8124 Tablo II."""


def test_silika_fenolik_yogunlugu_sp8124():
    """NASA SP-8124 (1977) s. 14: ~1,73 g/cm3; Tablo II (s. 17): 1,73 ve 1,76."""
    from hrma.data.materials_db import get_material
    m = get_material('silica_phenolic')
    assert 1.73 <= m['density'] / 1000 <= 1.76
    # Tablo II: 2,8-3,0 Btu·in/(h·ft²·°F) ve 0,27 Btu/(lb·°F). Isı yayınımı tablonunkinden küçük olamaz
    # (küçük değer astarı ince gösterir).
    tablo = 3.0 * 0.1442279 / (1760 * 0.27 * 4186.8)
    assert m['thermal_conductivity'] / (m['density'] * m['specific_heat']) >= tablo
