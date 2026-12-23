"""Yakıt oksitleyiciden önce biterse kütle kapanır (3.1.0, HTPB çifti)."""

import contextlib
import io

import pytest

pytestmark = pytest.mark.filterwarnings('ignore')


@pytest.fixture(scope='module')
def result():
    """10 kN N2O/HTPB: yeni çiftle yanma yakıtla biter (ölçüldü)."""
    from hrma.engines.hybrid_rocket_engine import HybridRocketEngine
    with contextlib.redirect_stdout(io.StringIO()):
        return HybridRocketEngine(
            thrust=10000, burn_time=10, of_ratio=6.5, chamber_pressure=40,
            initial_gox=450, fuel_type='htpb', oxidizer_type='n2o',
            eta_c_star=0.89).calculate()


def test_burned_fuel_never_exceeds_loaded_fuel(result):
    """Önce: 6,519 kg yanan, 6,495 kg yüklenen (+%0,36)."""
    assert result['tank_blowdown']['end_event'] == 'web_exhausted'
    fraction = result['tank_blowdown']['oxidizer_inventory'][
        'last_step_fraction']
    assert 0.0 < fraction < 1.0
    # Yamuk gösterimin payı kısalan son adımdadır (BLOWDOWN_PUBLICATION_BASIS).
    assert result['fuel_mass_consumed_kg'] == pytest.approx(
        result['fuel_mass_loaded'], rel=1e-4)


def test_burn_time_basis_names_the_real_end(result):
    assert 'the fuel web has burned through' in result['burn_time_basis']
    assert 'liquid N2O runs out' not in result['burn_time_basis']
