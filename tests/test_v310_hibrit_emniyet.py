"""V310 H8: hibritte tek emniyet katsayısı, imalat asgarisi ve eksik kütle.

Ölçütler: ``docs/scofield/raw/OH/V310/bit-hibrit/OLCUT.md`` (M1–M4, E1–E4).
Beklenen cidar elle kurulur: ``t = p·r·SF/σ`` (ince cidar) × yayımlanan
imalat payı; ``p`` oda basıncı, ``SF`` = en büyük(hedef, 1,5).
"""
import contextlib
import copy
import functools
import io
import math
import warnings

import pytest

from hrma.data.materials_db import get_material
from hrma.engines import hybrid_rocket_engine as hre
from hrma.engines.solid_rocket_engine import SOLID_CASE_DESIGN

GOVDE = dict(motor_name='E', fuel_type='htpb', oxidizer_type='n2o',
             thrust=3000, burn_time=8, chamber_pressure=30, of_ratio=6,
             include_plots=False)


@functools.lru_cache(maxsize=None)
def yanit(ek=()):
    from hrma.app import app
    with warnings.catch_warnings(), contextlib.redirect_stdout(io.StringIO()):
        warnings.simplefilter('ignore')
        r = app.test_client().post('/calculate', json=dict(GOVDE, **dict(ek)))
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def elle_cidar_mm(m, sf):
    """İnce cidar kuralı ve programın yayımladığı imalat payı."""
    c = m['structural_analysis']['chamber_analysis']
    t = (m['chamber_pressure'] * 0.1 * m['chamber_diameter'] * 500.0 * sf
         / c['yield_strength_used_MPa'])
    return t * c['manufacturing_allowance_factor']


# --- kural --------------------------------------------------------------
@pytest.mark.parametrize('hedef,sf', [(4.0, 4.0), (2.5, 2.5), (1.5, 1.5),
                                      (1.2, 1.5), (None, 2.5), (0, 2.5)])
def test_the_larger_factor_wins(hedef, sf):
    assert hre.structural_design_margin(hedef) == (1.0, sf)


@pytest.mark.parametrize('ek,sf', [((), 2.5), ((('safety_factor', 4.0),
                                                ('thrust', 10000)), 4.0)])
def test_wall_and_nozzle_housing_by_hand(ek, sf):
    m = yanit(ek)['motor']
    s = m['structural_analysis']
    c = s['chamber_analysis']
    # Gerilme kuralının istediği et; çizilen cidar tabanın altına inmez.
    assert c.get('stress_rule_thickness_mm', c['wall_thickness_used_mm']) \
        == pytest.approx(elle_cidar_mm(m, sf), rel=5e-3)
    assert c['wall_thickness_used_mm'] >= 2.0
    assert s['design_parameters']['design_pressure'] == pytest.approx(
        m['chamber_pressure'])
    h = m['nozzle_geometry']['nozzle_construction']['housing']
    scf = 2.0 if m['nozzle_type'] == 'conical' else 1.5
    t = (scf * m['chamber_pressure'] * 0.1 * h['inner_radius_mm'] * sf
         / (get_material(h['material_key'])['yield_strength'] / 1e6))
    # T27: kuralın istediği et ayrı adladır; gövdenin eti çizilen parçanındır
    # (0,5 mm adımla yukarı, conta oluğunun istediğinden ince olamaz).
    assert h['required_thickness_mm'] == pytest.approx(t, rel=1e-6)
    assert h['thickness_mm'] >= t and h['thickness_mm'] % 0.5 == 0.0
    assert h['design_pressure_bar'] == pytest.approx(m['chamber_pressure'])
    # Kazanılan katsayı oda basıncında hedefin altına inmez.
    for ad in ('chamber_analysis.hoop_safety_factor',
               'nozzle_analysis.safety_factor',
               'end_cap_analysis.head_safety_factor'):
        blok, alan = ad.split('.')
        assert s[blok][alan] >= sf * (1 - 1e-9), ad


def test_single_piece_nozzle_follows_the_same_rule():
    m = yanit((('nozzle_material', 'tungsten'), ('safety_factor', 2.5),
               ('thrust', 20000), ('chamber_pressure', 40)))['motor']
    g = m['nozzle_geometry']
    scf = 2.0 if m['nozzle_type'] == 'conical' else 1.5
    t = (scf * 4.0 * m['throat_diameter'] * 500.0 * 2.5
         / (get_material('tungsten')['yield_strength'] / 1e6))
    # T27: imalat tabanı hazne cidarınınki (2 mm).
    assert g['wall_thickness'] == pytest.approx(max(t, 2.0), rel=1e-6)
    assert g['wall_safety_factor'] == 2.5
    assert g['wall_design_pressure_bar'] == pytest.approx(40.0)


# --- imalat asgarisi ------------------------------------------------------
def test_small_motor_wall_is_the_manufacturing_minimum():
    m = yanit((('thrust', 1000), ('chamber_pressure', 20)))['motor']
    c, p = m['structural_analysis']['chamber_analysis'], \
        m.get('wall_thickness_policy') or m['chamber_wall_policy']
    en_az = SOLID_CASE_DESIGN['min_wall_thickness_m'] * 1000.0
    assert c['wall_thickness_used_mm'] == pytest.approx(en_az)
    assert elle_cidar_mm(m, 2.5) < en_az
    assert c['stress_rule_thickness_mm'] == p['required_wall_thickness_mm'] \
        == pytest.approx(elle_cidar_mm(m, 2.5), rel=5e-3)
    assert p['policy'] == c['wall_thickness_sized_by'] \
        == hre.WALL_SOURCE_MINIMUM
    assert c['design_mode'] == 'size' and p['converged']
    # Ön flanş bu boruya kaynaklanır: kuru kütle eksiksizdir.
    w = m['structural_analysis']['weight_analysis']
    assert w['mass_gaps'] == [] and w['mass_source'] == 'drawn_assembly'


def test_a_wall_you_enter_is_not_raised():
    m = yanit((('thrust', 1000), ('chamber_pressure', 20),
               ('wall_thickness', 1.5)))['motor']
    c = m['structural_analysis']['chamber_analysis']
    assert c['wall_thickness_used_mm'] == pytest.approx(1.5)
    assert c['wall_thickness_source'] == 'user_supplied'


# --- eksik kütle adıyla ---------------------------------------------------
def _montajsiz():
    """Montajdan önceki yanıt: motorun kendi koşusu."""
    with warnings.catch_warnings(), contextlib.redirect_stdout(io.StringIO()):
        warnings.simplefilter('ignore')
        return hre.HybridRocketEngine(
            thrust=1000, burn_time=5, of_ratio=6, chamber_pressure=20,
            fuel_type='htpb', oxidizer_type='n2o').calculate()


def test_engine_run_says_its_mass_is_incomplete():
    r = _montajsiz()
    assert r['structural_analysis']['weight_analysis']['mass_source'] == \
        'main_parts_estimate'
    kd = r['design_summary']['key_dimensions']
    assert kd['dry_mass_complete'] is False
    assert 'NOT in this mass' in kd['dry_mass_basis']


def test_missing_front_joint_is_named(monkeypatch):
    from hrma.export import assembly_weights as aw
    r = _montajsiz()
    tam = aw.drawn_motor_mass(r, 'hybrid')
    assert hre._drawn_mass_gaps(tam) == []
    eksik = copy.deepcopy(tam)
    eksik['parts'] = [p for p in eksik['parts']
                      if not p['id'].startswith(('H01-fwd', 'H04-flange'))]
    eksik['not_weighed'].append({'id': 'H01-fwd', 'name': 'flange',
                                 'reason': 'no size fits'})
    monkeypatch.setattr(aw, 'drawn_motor_mass', lambda *a, **k: eksik)
    assert hre.apply_drawn_assembly_mass(r) is True
    w = r['structural_analysis']['weight_analysis']
    assert [(b['item'], b['reason']) for b in w['mass_gaps']] == [
        ('head_joint', 'no size fits')]
    assert r['design_summary']['key_dimensions']['dry_mass_complete'] is False
    assert 'warn.hybrid.head_joint_not_in_dry_mass' in [
        u['code'] for u in r['warnings']]


def test_assembly_failure_is_a_warning(monkeypatch):
    from hrma.export import assembly_weights as aw
    r = _montajsiz()
    once = r['design_summary']['key_dimensions']['dry_mass_estimate_kg']
    monkeypatch.setattr(aw, 'drawn_motor_mass', lambda *a, **k: {
        'status': 'not_evaluated', 'reason': 'no nozzle', 'basis': ''})
    assert hre.apply_drawn_assembly_mass(r) is False
    kd = r['design_summary']['key_dimensions']
    assert kd['dry_mass_estimate_kg'] == once
    assert kd['dry_mass_complete'] is False
    u = [q for q in r['warnings']
         if q['code'] == 'warn.hybrid.dry_mass_main_parts_only']
    assert u and u[0]['params']['reason'] == 'no nozzle'
    assert math.isfinite(once)
