"""H3 bağımsız denetim: seçilen cıvatanın katsayısı gerçek gerilme alanından; hedefin altında boy seçilmez.

Bulgu: seçim, alanı daire alanının sabit 0,75'i sayıyordu; M6'da %5,5, M8'de %3 fazla.
"""
import math

import pytest

#: ISO 262 kaba diş adımı [mm]; alan π/4·(d − 0,9382·P)² (ISO 898-1 tanımı).
ADIM = {6: 1.0, 8: 1.25, 10: 1.5, 12: 1.75, 14: 2.0, 16: 2.0, 20: 2.5, 24: 3.0}


def _baglanti(basinc_bar, sf, cap_mm=104.0):
    from hrma.analysis.structural_analysis import StructuralAnalyzer
    from hrma.data.materials_db import get_material
    return StructuralAnalyzer()._analyze_fasteners(
        basinc_bar * 1e5, cap_mm / 1000.0, get_material('aluminum_6061'), design_safety_factor=sf)


@pytest.mark.parametrize('sf', [1.25, 2.5, 4.0])
@pytest.mark.parametrize('basinc', [20, 35, 45, 46, 47, 70, 110])
def test_kazanilmis_katsayi_elle_ve_hedefin_ustunde(basinc, sf):
    b = _baglanti(basinc, sf)
    d = int(round(float(str(b['recommended_bolt_size']).lstrip('M').split()[0])))
    alan = math.pi / 4 * (d - 0.9382 * ADIM[d]) ** 2
    yuk = basinc * 0.1 * math.pi / 4 * 104.0 ** 2 / b['num_bolts']      # N
    kanit = 580.0 if d <= 16 else 600.0                                       # 8.8, ISO 898-1 [MPa]
    elle = kanit * alan / yuk
    assert b['earned_safety_factor'] == pytest.approx(elle, rel=0.01)
    assert elle >= sf * 0.99
