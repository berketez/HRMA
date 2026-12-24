"""V310 T4: hibritte conta yuvası ve grafit dışı boğaz ekinin gövdesi tek
emniyet katsayısıyla çalışır (karar K6); katı ve sıvıda sayı değişmez.

Beklenenler elle: ayırıcı yük ``p·π/4·D²``, gövde eti ``SCF·p·r·SF/σ_akma``;
``p`` hibritte oda basıncı, katı ve sıvıda 1,5 katı.
"""
import contextlib
import functools
import io
import math
import warnings

import pytest

from hrma.analysis.part_throat_insert import pressure_factor
from hrma.data.materials_db import get_material_safe

HIBRIT = dict(thrust=3000, burn_time=8, chamber_pressure=30, of_ratio=6,
              fuel_type='htpb', oxidizer_type='n2o')


@functools.lru_cache(maxsize=None)
def hibrit(nozul):
    from hrma.engines.hybrid_rocket_engine import HybridRocketEngine
    from hrma.export.assembly_full import size_full_motor
    with warnings.catch_warnings(), contextlib.redirect_stdout(io.StringIO()):
        warnings.simplefilter('ignore')
        m = HybridRocketEngine(nozzle_material=nozul, **HIBRIT).calculate()
        return m, size_full_motor(m, 'hybrid')


def parca(plan, pid):
    return next(p for p in plan['parts'] if p['id'] == pid)


def r_araligi(p, x):
    """Profilin ``x`` düzlemindeki en küçük ve en büyük yarıçapı."""
    r, prof = [], p['geometry']['profile_rz_mm']
    for (xa, ra), (xb, rb) in zip(prof, prof[1:] + prof[:1]):
        if min(xa, xb) <= x <= max(xa, xb) and xa != xb:
            r.append(ra + (x - xa) / (xb - xa) * (rb - ra))
    return (min(r), max(r)) if r else None


def test_hybrid_seals_carry_the_chamber_pressure():
    m, plan = hibrit('graphite')
    assert pressure_factor(m)[0] == 1.0
    assert plan['checks']['design_pressure_bar'] == pytest.approx(30.0)
    for pid in ('H13-1', 'H13-2'):
        c = plan['checks'][pid]
        assert c['separating_load_at_design_pressure_N'] == pytest.approx(
            3.0 * math.pi / 4.0 * c['seal_diameter_mm'] ** 2, rel=1e-6)


def test_carbon_carbon_insert_sits_in_a_sized_metal_housing():
    m, plan = hibrit('carbon_carbon')
    ek = [p for p in plan['parts'] if p['id'].startswith('H11-')]
    g, c = parca(plan, 'H10'), plan['checks']['H10']
    assert ek and g['material']['key'] != 'carbon_carbon'
    assert c['design_pressure_bar'] == pytest.approx(30.0)
    assert c['target'] == 2.5 and c['ok'] and c['safety_factor'] >= 2.5
    sigma = get_material_safe(g['material']['key'])[0]['yield_strength'] / 1e6
    r_cep = g['dims']['largest_pocket_diameter_mm']['value'] / 2.0
    scf = 2.0 if m.get('nozzle_type', 'conical') == 'conical' else 1.5
    elle = scf * 3.0 * r_cep * 2.5 / sigma
    assert c['rule_wall_mm'] == pytest.approx(elle, rel=5e-3)
    assert g['dims']['wall_thickness_mm']['value'] >= elle * (1 - 1e-9)
    # Ek gövdenin içindedir: aynı düzlemde gövdenin iç yüzü ekin dışında.
    for p in ek:
        x0, x1 = p['bbox_mm']['x_mm']
        for k in (0.1, 0.5, 0.9):
            x = x0 + k * (x1 - x0)
            assert r_araligi(g, x)[0] >= r_araligi(p, x)[1] - 1e-6, (
                p['id'], x)


@pytest.mark.parametrize('tur,yol,govde', [
    ('solid', '/calculate_solid', dict(
        propellant_type='kndx', grain_type='bates', chamber_pressure=40,
        thrust=1500, burn_time=2.5, chamber_diameter=75, grain_length=330,
        core_diameter=25, expansion_ratio=6)),
    ('liquid', '/calculate_liquid', dict(
        fuel_type='rp1', oxidizer_type='lox', thrust=10000,
        chamber_pressure=50, mixture_ratio=2.3, nozzle_expansion_ratio=8,
        burn_time=10, max_burn_duration=60, feed_pressure=75,
        combustion_efficiency=97, contraction_ratio=4,
        characteristic_length=1.1, safety_factor=2.5,
        injector_type='impinging', engine_cycle='pressure_fed',
        cooling_type='regenerative', chamber_material='cucrzr'))])
def test_solid_and_liquid_keep_the_one_and_a_half(tur, yol, govde):
    from hrma.analysis import part_seals
    from hrma.analysis.part_insulation import thermal_environment
    from hrma.app import app
    with warnings.catch_warnings(), contextlib.redirect_stdout(io.StringIO()):
        warnings.simplefilter('ignore')
        r = app.test_client().post(yol, json=dict(govde, motor_name='E'))
    assert r.status_code == 200
    j = r.get_json()
    assert pressure_factor(j) == (1.5, 'STRUCTURAL_DESIGN_PRESSURE_FACTOR')
    c = part_seals.size_parts(j, tur)['checks']
    if c:
        assert c['design_pressure_bar'] == pytest.approx(
            1.5 * thermal_environment(j, tur)['pc_bar'])
