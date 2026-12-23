"""V308 PARÇA-KAFA — sözleşme: B1 §2.3 kaydı, D1–D6, sınır motorları, katı."""
import copy
import json
import math
import os
import subprocess
import sys

import pytest

from hrma.analysis import (part_cooling_jacket, part_igniter,
                           part_injector_plate, part_inlets, part_manifold)
from hrma.export import motor_assembly as ma
from tests.test_v308_parca_kafa_veri import MOTORS

MODULES = (part_injector_plate, part_manifold, part_inlets,
           part_cooling_jacket, part_igniter)
SCOPE = {'solid': {'S12'}, 'hybrid': {'H03', 'H04', 'H05', 'H15'},
         'liquid': {'L01', 'L02', 'L03', 'L04', 'L07', 'L08', 'L14'}}


def size_all(data, motor_type, context=None):
    out = {'parts': [], 'not_modelled': [], 'sources': {}, 'checks': {}}
    for m in MODULES:
        r = m.size_parts(data, motor_type, context)
        assert set(r) == {'parts', 'not_modelled', 'sources', 'checks'}
        out['parts'] += r['parts']
        out['not_modelled'] += r['not_modelled']
        out['sources'].update(r['sources'])
        out['checks'].update(r['checks'])
    return out


def cited(o):
    """Ağaçtaki bütün künye kimlikleri."""
    if isinstance(o, dict):
        for k, v in o.items():
            if k == 'kunye_id' and v is not None:
                yield v
            elif k == 'kunye_ids':
                yield from v
            else:
                yield from cited(v)
    elif isinstance(o, list):
        for v in o:
            yield from cited(v)


def assert_records_valid(r):
    """Her durumda geçerli: kimlik, künye, D1, SF, gerekçe."""
    ids = [p['id'] for p in r['parts']]
    assert len(ids) == len(set(ids))
    assert not set(ids) & {n['id'] for n in r['not_modelled']}
    for p in r['parts']:
        assert p['load_bearing'] is True
        assert p['material']['key']
        for ad in ('thickness_mm', 'wall_thickness_mm'):
            if ad in p['dims']:
                assert p['dims'][ad]['source']['kind'] in \
                    ma.LOAD_BEARING_SOURCE_KINDS, (p['id'], ad)
                assert p['dims'][ad]['value'] > 0
        assert all(math.isfinite(v) for q in p['geometry']['profile_rz_mm']
                   for v in q)
        assert all(q[1] >= 0 for q in p['geometry']['profile_rz_mm'])
        user = any(d['source']['kind'] == 'user' for d in p['dims'].values())
        assert p['safety']['ok'] or user, p['id']
    for n in r['not_modelled']:
        assert n['reason_code'] in ma.REASON_CODES
        assert n['fields_looked_for'], n
        assert all(isinstance(f, str) and f for f in n['fields_looked_for'])
    json.dumps(r, allow_nan=False)


@pytest.fixture(scope='module')
def results():
    return {m: size_all(d, m) for m, d in MOTORS.items()}


@pytest.mark.parametrize('m', sorted(MOTORS))
def test_every_scope_part_is_drawn_on_the_examples(results, m):
    r = results[m]
    assert_records_valid(r)
    assert {p['catalog_id'] for p in r['parts']} == SCOPE[m]
    assert r['not_modelled'] == []


@pytest.mark.parametrize('m', sorted(MOTORS))
def test_sources_are_complete_and_used(results, m):
    for mod in MODULES:
        r = mod.size_parts(MOTORS[m], m)
        kul = set(cited([r['parts'], r['not_modelled'], r['checks']]))
        assert kul == set(r['sources']), mod.__name__
        for k in r['sources'].values():
            assert k['citation'] and k['confidence']


@pytest.mark.parametrize('m', sorted(MOTORS))
def test_checks_pass_except_the_users_thin_plate(results, m):
    kotu = {k for k, c in results[m]['checks'].items() if c['ok'] is False}
    assert kotu == ({'H03_strength', 'H03_ligament'} if m == 'hybrid'
                    else set())


def test_wrapped_hybrid_response_is_accepted():
    a = size_all(MOTORS['hybrid'], 'hybrid')
    b = size_all({'motor': MOTORS['hybrid']}, 'hybrid')
    assert ma.canonical_json(a) == ma.canonical_json(b)


@pytest.mark.parametrize('m', sorted(MOTORS))
def test_merged_plan_keeps_the_invariants(results, m, monkeypatch):
    """Kayıtlar bugünkü planın D1–D6 bekçisinden geçer (birleştirme provası)."""
    for mod in MODULES:
        for k, v in getattr(mod, 'ASSUMED_RULES', {}).items():
            monkeypatch.setitem(ma.ASSUMED_RULES, k, v)
        for k, v in getattr(mod, 'STANDARD_TABLES', {}).items():
            monkeypatch.setitem(ma.STANDARD_TABLES, k, v)
    ma.assumed_rule_values()          # ``constant`` yolları çözülüyor
    r = copy.deepcopy(results[m])
    plan = ma.build_plan(MOTORS[m], m)
    yerine = {s for p in r['parts'] for s in p.get('supersedes', ())}
    yeni = {p['catalog_id'] for p in r['parts']}
    for p in r['parts']:              # yeni tür: profil şeması ``revolve``
        if p['geometry']['kind'] == 'revolve_placed':
            assert p['geometry']['placement']
            p['geometry']['kind'] = 'revolve'
    plan['parts'] = [p for p in plan['parts']
                     if p['id'] not in yerine | yeni] + r['parts']
    plan['not_modelled'] = [n for n in plan['not_modelled']
                            if n['id'] not in yeni] + r['not_modelled']
    plan['sources'] = ma._kunyeleri_bagla(
        plan['parts'], plan['not_modelled'], plan['regions'])
    ihlal = ma.check_invariants(plan, MOTORS[m])
    assert not any(ihlal.values()), ihlal


def test_new_kind_is_refused_by_name_today(results):
    """Yerleşimli tür bugünkü kurucuda sessizce eksene çizilmez."""
    p = next(p for p in results['liquid']['parts']
             if p['id'] == 'L04-ox-1')
    assert ma.validate_geometry(p['geometry']) == [
        "unknown geometry kind 'revolve_placed'"]


# --- K13: sınır motorları ---------------------------------------------------
def scaled(m, k, pk):
    """Gerçek motoru boyca ``k``, basınçça ``pk`` kat ölçekler."""
    d = copy.deepcopy(MOTORS[m])

    def carp(o, ad, c):
        if isinstance(o, dict) and isinstance(o.get(ad), (int, float)):
            o[ad] *= c
    for o in (d, d['motor_geometry']):
        for ad in ('chamber_diameter', 'chamber_length', 'throat_diameter',
                   'exit_diameter', 'nozzle_convergent_length',
                   'nozzle_divergent_length', 'pre_chamber_length'):
            carp(o, ad, k)
        carp(o, 'chamber_pressure', pk)
    det = (d.get('injection_system') or {}).get('injector_design_detail') \
        or d.get('injector_design_detail') or {}
    for ad in ('ox_circuit', 'fuel_circuit'):
        c = det.get(ad)
        if c:
            c['mdot_kg_s'] *= k * k
            c['delta_p_bar'] *= pk
            c['manifold']['d_mm'] *= k
            c['n_orifices'] = max(1, round(c['n_orifices'] * k * k))
    carp(d.get('injector_design'), 'feed_pressure_bar', pk)
    carp(d.get('cooling_system'), 'coolant_flow_rate', k * k)
    ca = d['structural_analysis'].get('end_cap_analysis', {})
    carp(ca, 'flat_head_thickness', k)
    carp(ca, 'design_pressure_bar', pk)
    carp(d['structural_analysis'].get('design_parameters'),
         'design_pressure', pk)
    g = (d.get('cad_design') or {}).get('igniter_system', {}).get(
        'igniter_grain', {})
    for ad in ('charge_volume_cm3', 'mass', 'free_volume_l'):
        carp(g, ad, k ** 3 * pk)
    carp((d.get('igniter_sizing') or {}).get('available_inputs'),
         'chamber_free_volume_m3', k ** 3)
    # Ceket ölçeklenen motor için yeniden boyutlansın (yayımlanan et eski
    # motorundur).
    d['structural_analysis'].get('chamber_structure', {}).pop(
        'wall_layers', None)
    carp((d.get('feed_system') or {}).get('pressure_drops'),
         'pump_discharge_pressure_fuel', pk)
    return d


@pytest.mark.parametrize('m', sorted(MOTORS))
@pytest.mark.parametrize('k,pk', ((0.15, 0.1), (0.4, 0.5), (3.0, 1.0),
                                  (22.0, 5.0)))
def test_very_small_and_very_large_motors(m, k, pk):
    r = size_all(scaled(m, k, pk), m)
    assert_records_valid(r)
    var = {p['catalog_id'] for p in r['parts']} | {
        n['catalog_id'] for n in r['not_modelled']}
    assert var == SCOPE[m]


BAD = (float('nan'), float('inf'), -1.0, 'abc', None, True, [], {})
LEAVES = {
    'solid': ('chamber_pressure', 'cad_design.igniter_system.igniter_grain'
              '.charge_volume_cm3', 'structural_analysis.end_cap_analysis',
              'motor_geometry'),
    'hybrid': ('injector_design_detail.ox_circuit.mdot_kg_s',
               'injector_design_detail.ox_circuit.manifold',
               'injector_design_detail.ox_circuit.n_orifices',
               'pre_chamber_length', 'injector_design', 'structural_analysis',
               'chamber_pressure', 'igniter_sizing'),
    'liquid': ('chamber_pressure', 'c_star', 'cooling_type',
               'cooling_system.coolant_velocity', 'cooling_system',
               'injection_system.injector_design_detail.fuel_circuit',
               'injection_system.injector_design_detail.pattern'
               '.impingement', 'injection_system.injector_design_detail'
               '.injector_type', 'structural_analysis.chamber_structure'
               '.wall_layers', 'structural_analysis.end_cap_analysis',
               'feed_system.pressure_drops.fuel_line.line_diameter_mm',
               'feed_system', 'motor_geometry')}


@pytest.mark.parametrize('m,leaf', [(m, y) for m in sorted(LEAVES)
                                    for y in LEAVES[m]])
def test_bad_input_never_raises(m, leaf):
    i = LEAVES[m].index(leaf)
    for bad in (BAD[i % len(BAD)], BAD[(i + 3) % len(BAD)]):
        d = copy.deepcopy(MOTORS[m])
        o = d
        *ata, son = leaf.split('.')
        for a in ata:
            o = o[a]
        o[son] = bad
        r = size_all(d, m)
        for n in r['not_modelled']:
            assert n['fields_looked_for'], n
        assert {p['catalog_id'] for p in r['parts']} | {
            n['catalog_id'] for n in r['not_modelled']} == SCOPE[m]


@pytest.mark.parametrize('m', sorted(MOTORS))
@pytest.mark.parametrize('body', (None, {}, [], 'x'))
def test_empty_body_names_what_is_missing(m, body):
    r = size_all(body, m)
    assert r['parts'] == []
    assert {n['catalog_id'] for n in r['not_modelled']} == SCOPE[m]
    assert all(n['fields_looked_for'] for n in r['not_modelled'])


def test_unknown_motor_type_is_refused():
    with pytest.raises(ma.AssemblyPlanError):
        part_manifold.size_parts({}, 'steam')


# --- Tür dalları ------------------------------------------------------------
def test_ablative_chamber_has_no_jacket_and_feeds_the_fuel_ring():
    d = copy.deepcopy(MOTORS['liquid'])
    d['cooling_type'] = 'ablative'
    r = size_all(d, 'liquid')
    assert_records_valid(r)
    kod = {n['id']: n['reason_code'] for n in r['not_modelled']}
    assert kod == {'L07': 'not_applicable', 'L08': 'not_applicable'}
    halka = next(p for p in r['parts'] if p['id'] == 'L03')
    assert [f['for_part'] for f in halka['geometry']['features']] == [
        'L04-fuel-1', 'L04-fuel-2']


def test_hypergolic_pair_has_no_igniter_port():
    d = copy.deepcopy(MOTORS['liquid'])
    d['feed_system']['control_system']['ignition_system'] = 'hypergolic'
    r = size_all(d, 'liquid')
    kod = {n['id']: n['reason_code'] for n in r['not_modelled']}
    assert kod == {'L14': 'not_applicable'}
    kubbe = next(p for p in r['parts'] if p['id'] == 'L02')
    assert kubbe['bbox_mm']['r_mm'][0] == 0.0       # tepe kapalı


def test_coaxial_elements_name_the_missing_input():
    d = copy.deepcopy(MOTORS['liquid'])
    d['injection_system']['injector_design_detail']['injector_type'] = \
        'coax_swirl'
    r = part_injector_plate.size_parts(d, 'liquid')
    assert r['not_modelled'][0]['reason_code'] == 'input_required'
    assert r['not_modelled'][0]['fields_looked_for'] == [
        'injector_element_outer_diameter_mm']


def test_titanium_is_flagged_in_oxygen_service():
    d = copy.deepcopy(MOTORS['liquid'])
    d['injector_material'] = 'titanium_6al4v'
    r = part_manifold.size_parts(d, 'liquid')
    assert r['checks']['L02_material']['ok'] is False
    assert 'sp8109_ti' in r['sources']


def test_titanium_in_oxygen_fails_even_when_not_cryogenic():
    from hrma.data.materials_db import get_material
    ps = part_manifold.PartSet(part_manifold.Body({}, 'liquid'), 'x')
    kayit = get_material('ti_grade2_cp')
    part_manifold.material_checks(ps, 'A', 'ti_grade2_cp', kayit, False,
                                  'lox')
    part_manifold.material_checks(ps, 'B', 'ti_grade2_cp', kayit, False,
                                  'n2o')
    assert ps.checks['A_material']['ok'] is False
    assert ps.checks['B_material']['ok'] is True


def test_ring_moves_behind_a_flange_from_the_context():
    L12 = {'id': 'L12', 'bbox_mm': {'x_mm': [-20.0, 18.0],
                                    'r_mm': [72.0, 110.0]}}
    r = part_manifold.size_parts(MOTORS['liquid'], 'liquid',
                                 {'parts': [L12]})
    halka = next(p for p in r['parts'] if p['id'] == 'L03')
    assert halka['bbox_mm']['x_mm'][0] >= 18.0 - 1e-6


def test_output_does_not_depend_on_the_hash_seed():
    kod = ('import hashlib,warnings; warnings.simplefilter("ignore")\n'
           'from tests.test_v308_parca_kafa_sozlesme import size_all, MOTORS\n'
           'from hrma.export.motor_assembly import canonical_json\n'
           'print(hashlib.sha256("".join(canonical_json(size_all(MOTORS[m],m))'
           ' for m in sorted(MOTORS)).encode()).hexdigest())')
    out = set()
    for tohum in ('0', '1'):
        out.add(subprocess.run(
            [sys.executable, '-c', kod], check=True, capture_output=True,
            text=True, env=dict(os.environ, PYTHONHASHSEED=tohum),
            cwd=os.path.dirname(os.path.dirname(os.path.abspath(
                __file__)))).stdout.strip().splitlines()[-1])
    assert len(out) == 1
