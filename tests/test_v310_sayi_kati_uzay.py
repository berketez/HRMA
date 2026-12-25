"""Tasarım uzayı: katı adayın genişleme oranı arama değişkenidir (ölü değildi)."""
import pytest

pytest.importorskip('shapely')

from hrma.design_space import candidates as ca  # noqa: E402
from hrma.engines.solid_rocket_engine import (  # noqa: E402
    SOLID_MIN_DESIGN_EXPANSION_RATIO, SolidRocketEngine)


def istek(eps):
    q = {'grain_type': 'bates', 'propellant_type': 'kndx',
         'chamber_diameter': 75.0, 'grain_length': 360.0,
         'core_diameter': 32.0, 'chamber_pressure': 40.0,
         'burn_rate_a': 0.0007876, 'burn_rate_n': 0.688, 'grain_count': 3,
         'case_material': 'steel', 'safety_factor': 2.5,
         'atm_pressure': 101.325}
    if eps is not None:
        q['fixed_expansion_ratio'] = eps
    return q


def coz(eps):
    return ca.run_engine('solid', istek(eps))


@pytest.mark.parametrize('eps', [3.0, 6.0, 11.0])
def test_the_variable_reaches_the_nozzle(eps):
    r = coz(eps)
    assert r['expansion_ratio'] == pytest.approx(eps, rel=1e-9)


def test_performance_follows_the_variable():
    isp = {e: coz(e)['specific_impulse'] for e in (3.0, 6.0, 11.0)}
    assert len({round(v, 6) for v in isp.values()}) == 3
    # deniz seviyesinde en iyi oran arada: iki uç da ondan düşük
    assert isp[6.0] > isp[3.0] and isp[6.0] > isp[11.0]


def test_without_the_variable_nothing_changes():
    q = istek(None)
    r = SolidRocketEngine(overrides=dict(q), **{k: q[k] for k in (
        'grain_type', 'propellant_type', 'chamber_diameter', 'grain_length',
        'core_diameter', 'chamber_pressure', 'burn_rate_a', 'burn_rate_n')}
        ).calculate_performance()
    s = coz(None)
    for k in ('expansion_ratio', 'specific_impulse', 'total_impulse',
              'average_thrust'):
        assert r[k] == s[k], k


def test_request_carries_the_live_field_and_the_engine_floor():
    a = ca.Architecture('solid', 'solid|t|bates', 't',
                        {'propellant_type': 'kndx', 'grain_type': 'bates'},
                        (), ('steel',), ())

    class Req:
        safety_factor = 2.0
        ambient_pressure_bar = 1.01325
    q = ca._solid_request(a, {
        'chamber_pressure_bar': 40.0, 'expansion_ratio': 7.5,
        'material': 'steel', 'insulation_thickness_mm': 3.0,
        'core_ratio': 0.4}, Req, 75.0, 360.0)
    assert q['fixed_expansion_ratio'] == 7.5 and 'expansion_ratio' not in q
    v = ca._var_eps(1.01325, SOLID_MIN_DESIGN_EXPANSION_RATIO)
    lo, hi = v.bounds({'chamber_pressure_bar': 10.0})
    assert lo >= SOLID_MIN_DESIGN_EXPANSION_RATIO and hi > lo
