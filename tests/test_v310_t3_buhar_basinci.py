"""V310/T3: enjektör ve pompa aynı buhar basıncını okur (water_hammer.FLUID_PROPERTIES)."""
import pytest


@pytest.mark.parametrize('akiskan, bar', [('n2o4', 1.1980), ('mmh', 0.0660), ('udmh', 0.2228)])
def test_enjektor_ve_pompa_ayni_buhar_basinci(akiskan, bar):
    from hrma.analysis.water_hammer import FLUID_PROPERTIES
    from hrma.engines.injector_design import liquid_vapor_pressure
    p, kunye = liquid_vapor_pressure(akiskan)
    assert p == pytest.approx(FLUID_PROPERTIES[akiskan]['vapor_pressure_Pa'] / 1e5, rel=1e-12)
    assert p == pytest.approx(bar, rel=2e-3)                 # 898,57 / 49,47 / 167,1 mmHg @ 298 K
    assert 'generic' not in kunye


def test_bilinen_ve_bilinmeyen_akiskan_degismez():
    from hrma.engines.injector_design import liquid_vapor_pressure
    assert liquid_vapor_pressure('lox')[0] == 1.01325
    assert liquid_vapor_pressure('rp1')[0] == 0.002
    assert liquid_vapor_pressure('adi_yok')[0] == 0.05
