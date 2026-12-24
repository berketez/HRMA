"""V308 PARÇA-ISIL bekçileri — ailenin bütünlüğü: kayıt şeması, girişim,
gövde cebi, OCC katısı, uçlar, tekdüzelik, belirlenimcilik."""
import copy
import json
import math

import pytest

from hrma.analysis import part_ablative as A
from hrma.analysis import part_insulation as I
from hrma.analysis import part_seals as S
from hrma.analysis import part_throat_insert as T
from hrma.export import motor_assembly as M
from tests.test_v308_parca_isil_veri import (ABLATIVE_12BAR, ABLATIVE_50BAR,
                                             HYBRID, LIQUID, SOLID)

BODIES = {'solid': (SOLID, 'solid'), 'hybrid': (HYBRID, 'hybrid'),
          'liquid': (LIQUID, 'liquid'),
          'ablative_12bar': (ABLATIVE_12BAR, 'liquid'),
          'ablative_50bar': (ABLATIVE_50BAR, 'liquid')}
#: Görevdeki parçalar + yeni kovan satırları.
EXPECTED = {'solid': {'S08a', 'S08b', 'S10', 'S10b', 'S13'},
            'hybrid': {'H09c', 'H11', 'H11b', 'H13'},
            'liquid': {'L09', 'L15'}}
TOL = 1e-3   # cad_visualization._MONTAJ_GIRISIM_TOLERANS_MM


def family(body, kind, plan=None):
    """Birleştirme kartının çağrı sırası: ek -> yalıtım / astar -> conta."""
    known = list((plan or M.build_plan(body, kind))['parts'])
    out = {'parts': [], 'not_modelled': [], 'sources': {}, 'checks': {}}
    for module in (T, I, A, S):
        r = module.size_parts(body, kind, known)
        known += r['parts']
        out['parts'] += r['parts']
        out['not_modelled'] += r['not_modelled']
        out['sources'].update(r['sources'])
        out['checks'][module.__name__.rsplit('.', 1)[-1]] = r['checks']
    return out


@pytest.fixture(scope='module')
def plans():
    return {k: M.build_plan(*v) for k, v in BODIES.items()}


@pytest.fixture(scope='module')
def families(plans):
    return {k: family(*v, plan=plans[k]) for k, v in BODIES.items()}


@pytest.mark.parametrize('name', sorted(BODIES))
def test_every_part_is_drawn_or_names_its_input(families, name):
    out = families[name]
    seen = {r['id'].split('-')[0] for r in out['parts'] + out['not_modelled']}
    assert seen == EXPECTED[BODIES[name][1]]
    for n in out['not_modelled']:
        assert n['reason_code'] in M.REASON_CODES
        assert n['missing_inputs'] or n['reason_code'] == 'not_applicable'


@pytest.mark.parametrize('name', sorted(BODIES))
def test_records_pass_the_plan_invariants(families, name):
    out = families[name]
    plan = {'units': M.PLAN_UNITS, **{k: out[k] for k in (
        'parts', 'not_modelled', 'sources')}}
    broken = {k: v for k, v in M.check_invariants(plan).items() if v}
    assert broken == {}
    for p in out['parts']:
        assert p['volume_mm3'] == pytest.approx(M.part_volume_mm3(p),
                                                rel=1e-9)
        assert p['volume_mm3'] > 0.0
        assert p['color'] == M.ROLE_COLORS[p['role']]
        for d in p['dims'].values():
            assert d['source']['kind'] in M.SOURCE_KINDS
    json.dumps(out, allow_nan=False)


def test_catalog_rows_match_the_plan_catalogue():
    rows = {r[0]: tuple(r[1:]) for kind in M.PART_CATALOG.values()
            for r in kind}
    for pid, row in I.CATALOG.items():
        if pid in I.NEW_CATALOG_IDS:
            assert pid not in rows
        elif pid == 'L15':
            # Conta payı 'seal' sınıfındadır; planın L15 satırı cıvatayla ortak.
            assert rows[pid][:2] == row[:2]
        else:
            assert rows[pid] == row


def test_tables_merge_into_the_plan_without_changing_ids(families,
                                                         monkeypatch):
    """Birleştirme kartı iki tabloyu ``motor_assembly``ye eklediğinde plan
    AYNI künye kimliklerini üretir; sabit yolları çözülür."""
    from hrma.data.seal_tables import SEAL_STANDARD_TABLES
    monkeypatch.setattr(M, 'STANDARD_TABLES', dict(SEAL_STANDARD_TABLES))
    monkeypatch.setattr(M, 'ASSUMED_RULES', {**M.ASSUMED_RULES,
                                             **I.THERMAL_ASSUMED_RULES})
    values = M.assumed_rule_values()
    assert values['INSERT_RAMP_RULE'] == 5.0
    assert values['INSERT_AREA_RATIO_RULE'] == 2.0
    for out in families.values():
        parts = copy.deepcopy(out['parts'])
        ids = M._kunyeleri_bagla(parts)
        assert set(ids) == set(out['sources'])


@pytest.mark.parametrize('name', sorted(BODIES))
def test_no_part_of_the_family_overlaps_another(families, name):
    parts = families[name]['parts']
    for i, a in enumerate(parts):
        for b in parts[i + 1:]:
            o = M.section_overlap(a['geometry']['profile_rz_mm'],
                                  b['geometry']['profile_rz_mm'])
            assert o['depth_mm'] <= TOL, (a['id'], b['id'], o)


@pytest.mark.parametrize('name,recut', [
    ('solid', {'S09', 'S02'}), ('hybrid', {'H10', 'H02'}),
    ('liquid', {'L16'}), ('ablative_12bar', {'L05', 'L10', 'L16'})])
def test_only_the_named_parents_need_a_cut(families, plans, name, recut):
    """Bugünkü planla örtüşen parça yalnız cep / oluk isteği yayımlanan ana
    parçadır."""
    hit = set()
    for a in families[name]['parts']:
        for b in plans[name]['parts']:
            o = M.section_overlap(a['geometry']['profile_rz_mm'],
                                  b['geometry']['profile_rz_mm'])
            if o['depth_mm'] > TOL:
                hit.add(b['id'])
    assert hit <= recut, hit


@pytest.mark.parametrize('name', ['solid', 'hybrid', 'ablative_12bar'])
def test_the_pocket_contains_the_liner_and_the_insert(families, name):
    out = families[name]
    pockets = [c['housing_pocket']['profile_rz_mm']
               for c in out['checks'].values() if 'housing_pocket' in c]
    assert pockets
    for p in out['parts']:
        base = p['id'].split('-')[0]
        if base not in ('S08b', 'S10', 'S10b', 'H09c', 'H11', 'H11b', 'L09'):
            continue
        prof = p['geometry']['profile_rz_mm']
        x0 = min(q[0] for pocket in pockets for q in pocket)
        prof = [q for q in prof if q[0] >= x0 - 1e-9]
        for x, r in prof:
            assert any(M.section_distance([[x, r], [x, r], [x, r]], pocket)
                       <= 5e-3 or M._icinde(pocket, x, r)
                       for pocket in pockets), (p['id'], x, r)


@pytest.mark.parametrize('name', ['solid', 'hybrid', 'ablative_12bar'])
def test_occ_solids_match_the_analytic_volume(families, name):
    pytest.importorskip('build123d')
    from hrma.export.cad_solids import build_solids
    parts = families[name]['parts']
    solids = build_solids({'schema': M.SCHEMA_ID, 'status': 'ok',
                           'parts': parts})
    assert list(solids) == [p['name'] for p in parts]
    for p in parts:
        assert solids[p['name']].volume == pytest.approx(p['volume_mm3'],
                                                         rel=1e-9)
        assert solids[p['name']].is_valid


def test_insert_and_liner_leave_the_published_expansion_gap(families):
    for name, liner, insert in (('solid', 'S08b', 'S10'),
                                ('hybrid', 'H09c', 'H11')):
        parts = families[name]['parts']
        end = max(p['bbox_mm']['x_mm'][1] for p in parts
                  if p['id'].split('-')[0] == liner)
        rings = [p for p in parts if p['id'].split('-')[0] == insert]
        start = min(p['bbox_mm']['x_mm'][0] for p in rings)
        gap = rings[0]['dims']['axial_expansion_gap_mm']['value']
        assert gap > 0.0
        assert start - end == pytest.approx(gap, abs=1e-6)


@pytest.mark.parametrize('name,kind', [('solid', 'solid'),
                                       ('hybrid', 'hybrid')])
def test_proposed_housing_shell_wraps_the_thermal_parts(families, plans, name,
                                                        kind):
    """Cebi açılmış gövde önerisi: ailenin hiçbir parçasına girmez, eti
    istenen kadar ve çıkış astarı önerisi de sığar."""
    body = BODIES[name][0]
    known = plans[name]['parts'] + families[name]['parts']
    out = T.size_parts(body, kind, known)
    shell = out['checks']['housing_shell']
    prof = shell['profile_rz_mm']
    liner = out['checks']['exit_cone']['proposed_liner']
    others = [p['geometry']['profile_rz_mm'] for p in families[name]['parts']
              if p['id'].split('-')[0] not in ('S13', 'H13')]
    for other in others + [liner['profile_rz_mm']]:
        assert M.section_overlap(prof, other)['depth_mm'] <= 0.05
    assert shell['wall_mm'] >= 2.0
    assert out['checks'][{'solid': 'S10', 'hybrid': 'H11'}[name]][
        'forward_gap_ok']


# --- Uçlar -------------------------------------------------------------------
LENGTH_WORDS = ('diameter', 'length', 'radius', 'thickness')


def scaled(node, s, key=''):
    """Motoru geometrik ölçekler (süre, basınç, sıcaklık, h değişmez)."""
    if isinstance(node, dict):
        return {k: (v * s if isinstance(v, (int, float))
                    and not isinstance(v, bool)
                    and any(w in k for w in LENGTH_WORDS)
                    and 'ratio' not in k and 'factor' not in k
                    else scaled(v, s, k)) for k, v in node.items()}
    if isinstance(node, list):
        if key == 'points':
            return [[c * s for c in p] if isinstance(p, list) else
                    {k: c * s for k, c in p.items()} for p in node]
        return [scaled(v, s, key) for v in node]
    return node


def _throat_mm(body):
    return I.frame(body)['throat_mm']


@pytest.mark.parametrize('name,s', [
    ('solid', 0.1), ('solid', 50.0), ('hybrid', 0.07), ('hybrid', 33.0),
    ('ablative_12bar', 0.1), ('ablative_12bar', 15.0)])
def test_size_extremes_never_raise(name, s):
    """Boğaz ~2 mm ile ~1 m arasında: kayıt ya da adlı ret."""
    body, kind = BODIES[name]
    body = scaled(body, s)
    out = family(body, kind)
    assert {r['id'].split('-')[0] for r in out['parts']
            + out['not_modelled']} == EXPECTED[kind]
    for p in out['parts']:
        t = p['dims'].get('thickness_mm')
        assert t is None or 0.0 < t['value'] < math.inf
    for n in out['not_modelled']:
        assert n['missing_inputs']
    json.dumps(out, allow_nan=False)


def _with(body, burn=None, pressure=None):
    body = copy.deepcopy(body)

    def walk(node):
        if isinstance(node, dict):
            for k in node:
                if burn is not None and k in ('burn_time', 'burn_time_s'):
                    node[k] = burn
                elif pressure is not None and k in (
                        'chamber_pressure', 'peak_chamber_pressure_bar'):
                    node[k] = pressure
                else:
                    walk(node[k])
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(body)
    return body


@pytest.mark.parametrize('name', ['solid', 'hybrid', 'ablative_12bar'])
@pytest.mark.parametrize('kw', [{'burn': 0.2}, {'burn': 200.0},
                                {'pressure': 5.0}, {'pressure': 200.0}])
def test_operating_extremes_never_raise(name, kw):
    body, kind = BODIES[name]
    out = family(_with(body, **kw), kind)
    json.dumps(out, allow_nan=False)
    assert {r['id'].split('-')[0] for r in out['parts']
            + out['not_modelled']} == EXPECTED[kind]


def test_high_pressure_solid_switches_to_backup_rings():
    """200 bar x 1,5 = 4351 psi: yedek halka ve doğrulama uyarısı."""
    out = S.size_parts(_with(SOLID, pressure=200.0), 'solid')
    rows = [out['checks'][p['id']] for p in out['parts']]
    for row in rows:
        assert row['backup_rings'] == 2 and row['hardness_shore_a'] == 90
        assert row['pressure_limit_ok'] is False
    assert rows or out['not_modelled'][0]['reason_code'] == 'fit_failed'


def test_thickness_grows_with_burn_time():
    values = []
    for t in (1.0, 3.0, 10.0, 30.0, 100.0):
        env = {'burn_time_s': t, 'T_initial_K': 293.15, 'pc_bar': 30.0}
        station = {'h_gas': 1500.0, 'T_recovery': 3000.0, 'q_cold': 4.0e6}
        row = I.liner_thickness('silica_phenolic', station, env)
        values.append(row['thickness_mm'])
    assert all(a < b for a, b in zip(values, values[1:]))


def test_char_governs_long_burns():
    """√t'li iletim payını t^0,68'li kömür derinliği uzun yanmada geçer."""
    env = {'T_initial_K': 293.15, 'pc_bar': 10.0}
    station = {'h_gas': 1200.0, 'T_recovery': 2600.0, 'q_cold': 4.0e6}
    short = I.liner_thickness('silica_phenolic', station,
                              dict(env, burn_time_s=10.0))
    long = I.liner_thickness('silica_phenolic', station,
                             dict(env, burn_time_s=1500.0))
    assert short['governing'] == 'conduction' and long['governing'] == 'char'
    assert long['thickness_mm'] >= 1.25 * long['char_depth_mm']


# --- Girdi eksikliği, belirlenimcilik ------------------------------------------
@pytest.mark.parametrize('kind', ['solid', 'hybrid', 'liquid'])
@pytest.mark.parametrize('body', [None, {}, {'burn_time': 'x'}])
def test_empty_bodies_name_every_missing_field(kind, body):
    seen = set()
    for module in (T, I, A, S):
        out = module.size_parts(body, kind, {})
        assert out['parts'] == []
        for n in out['not_modelled']:
            seen.add(n['id'].split('-')[0])
            assert n['missing_inputs']
    assert seen == EXPECTED[kind]


def test_results_are_deterministic_and_inputs_untouched():
    for body, kind in ((SOLID, 'solid'), (HYBRID, 'hybrid')):
        before = json.dumps(body, sort_keys=True)
        plan = M.build_plan(body, kind)
        first = json.dumps(family(body, kind, plan), sort_keys=True)
        second = json.dumps(family(body, kind, plan), sort_keys=True)
        assert first == second
        assert json.dumps(body, sort_keys=True) == before
