"""V310/T3: hibritte kalan yakıt = yüklenen - yanan (teslim eğrisi)."""
import pytest


def test_hibritte_kalan_yakit_yuklenen_eksi_yanan():
    from hrma.app import app
    y = app.test_client().post('/calculate', json=dict(
        motor_name='E', fuel_type='htpb', oxidizer_type='n2o', thrust=1000, burn_time=10, chamber_pressure=20,
        of_ratio=6, include_plots=False)).get_json()['motor']
    kalan = y['fuel_mass_loaded'] - y['fuel_mass_consumed_kg']
    assert kalan >= 0.0
    assert y['fuel_mass_residual_kg'] == pytest.approx(kalan, abs=1e-9)
    assert y['grain_design']['fuel_mass_residual_kg'] == pytest.approx(kalan, abs=1e-9)
    assert y['fuel_sliver_fraction'] == pytest.approx(kalan / y['fuel_mass_loaded'], abs=1e-9)
