"""V308 parça FLANS: parça kayıtları (B1 §2.3–§2.7) üç motor türünde.

Motor sonuçları burada SENTETİKTİR: ölçüler üç gerçek örnek motordan (katı
85 mm / 40 bar, hibrit 103 mm / 45 bar, sıvı 133 mm / 75 bar) yuvarlanarak
yazıldı; komşu parçalar ``context`` ile verilir.
"""
import copy
import json
import math
import os
import subprocess
import sys

import pytest

from hrma.analysis import part_flange_joint as pf
from hrma.analysis import part_mount as pm
from hrma.analysis import part_retention as pr
from hrma.analysis.bolted_joint import BOLT_CLEARANCE_HOLE_DIAMETER_MM
from hrma.data import fastener_tables as ft
from hrma.export import motor_assembly as ma

MODULES = (pr, pf, pm)
CASE_BLOCK = {
    'solid': ('case_analysis', 'yield_strength_mpa'),
    'hybrid': ('chamber_analysis', 'yield_strength_used_MPa'),
    'liquid': ('chamber_structure', 'yield_strength_at_wall_temp')}


def nozzle_profile(x0, r_in, throat, exit_r, wall, conv=45.0, div=15.0):
    lc = (r_in - throat) / math.tan(math.radians(conv))
    ld = (exit_r - throat) / math.tan(math.radians(div))
    inner = [(x0, r_in), (x0 + lc, throat), (x0 + lc + ld, exit_r)]
    return [list(p) for p in inner] + [[x, r + wall] for x, r in
                                       reversed(inner)]


def record(pid, profile, key, wall=3.0):
    xs, rs = [p[0] for p in profile], [p[1] for p in profile]
    return {'id': pid, 'material': {'key': key, 'field': 'test'},
            'geometry': {'kind': 'revolve', 'profile_axes': ['x', 'r'],
                         'profile_rz_mm': profile},
            'bbox_mm': {'x_mm': [min(xs), max(xs)],
                        'r_mm': [min(rs), max(rs)]},
            'dims': {'wall_thickness_mm': {'value': wall, 'source': {}}}}


def motor(kind, bore, wall, length, p_bar, sf, sy, key, throat, exit_d,
          head_key=None, head_sy=None, conv=45.0, noz_wall=3.0,
          noz_key='graphite', thrust=25000.0):
    """``(motor_data, context)``; kapak kalınlığı düz plaka formülüyle."""
    head_sy = head_sy or sy
    head_t = bore / 2.0 * math.sqrt(3.0 * 3.3 * p_bar / 10.0
                                    / (8.0 * head_sy / sf))
    blok, alan = CASE_BLOCK[kind]
    md = {'thrust': thrust, 'structural_analysis': {
        'end_cap_analysis': {
            'design_pressure_bar': p_bar, 'design_safety_factor_target': sf,
            'yield_strength_used_MPa': head_sy, 'poisson_ratio': 0.3,
            'flat_head_thickness': head_t},
        blok: {alan: sy}}}
    r = bore / 2.0
    ids = (pr.CASE_IDS[kind], pr.HEAD_IDS[kind], pr.NOZZLE_IDS[kind])
    parts = [
        record(ids[0], pr.rect(0.0, length, r, r + wall), key),
        record(ids[1], pr.rect(-head_t, 0.0, 0.0, r + wall),
               head_key or key),
        record(ids[2], nozzle_profile(length, r, throat / 2.0, exit_d / 2.0,
                                      noz_wall, conv), noz_key, noz_wall)]
    return md, {'parts': parts}


def solid():
    return motor('solid', 85.0, 2.0, 464.0, 40.0, 2.5, 250.0, 'steel', 18.4,
                 47.8)


def hybrid():
    return motor('hybrid', 103.23, 5.474, 745.34, 45.0, 4.0, 215.0, 'ss_304',
                 30.0, 67.3, conv=30.0, noz_wall=4.35)


def liquid(regen=True):
    md, ctx = motor('liquid', 133.048, 5.5, 266.4, 75.0, 2.5, 1066.6,
                    'inconel_718', 66.5, 230.4, head_key='cucrzr',
                    head_sy=118.69, conv=30.0, noz_wall=5.5,
                    noz_key='inconel_718')
    if regen:
        md['structural_analysis']['chamber_structure'].update(
            wall_model='two_layer_regenerative',
            wall_layers=[{'role': 'liner', 'thickness_mm': 1.0},
                         {'role': 'closeout', 'thickness_mm': 2.5}])
    md['feed_system'] = {'pressure_drops': {'oxidizer_line': {
        'line_diameter_mm': 25.0}}}
    return md, ctx


MOTORS = {'solid': solid, 'hybrid': hybrid, 'liquid': liquid}


def run(kind, md, ctx, **extra):
    ctx = dict(ctx, **extra)
    return [m.size_parts(md, kind, ctx) for m in MODULES]


def all_parts(results):
    return [p for r in results for p in r['parts']]


def by_id(results):
    parts = all_parts(results)
    assert len({p['id'] for p in parts}) == len(parts)
    assert len({p['name'] for p in parts}) == len(parts)
    return {p['id']: p for p in parts}


#: Bu dosya CIVATALI birleşimi sınar; katıda segmanlı arka birleşimin
#: sınaması ``test_v310_segman_arka``dadır (3.1.0'da hafif olan seçilir).
AFT_BOLTED = {'aft_closure_joint': 'bolted'}


@pytest.fixture(scope='module')
def results():
    out = {k: run(k, *f(), **(AFT_BOLTED if k == 'solid' else {}))
           for k, f in MOTORS.items()}
    md, ctx = liquid()
    out['liquid_mount'] = run('liquid', md, ctx, engine_mount='gimbal_2axis',
                              gimbal_range=8)
    out['liquid_bolted'] = run('liquid', md, ctx,
                               chamber_nozzle_joint='bolted')
    return out


# ---------------------------------------------------------------------------
# Hangi parça çizilir
# ---------------------------------------------------------------------------
def test_every_requested_part_is_drawn_or_named(results):
    assert {'S01-fwd', 'S01-fwd-groove', 'S02', 'S04', 'S01-aft', 'S03',
            'S14', 'S14-nuts', 'S14-washers'} <= set(by_id(results['solid']))
    assert {'H01-fwd', 'H02', 'H14', 'H01-aft', 'H12', 'H14-aft'} <= set(
        by_id(results['hybrid']))
    parts = by_id(results['liquid_mount'])
    assert {'L12', 'L16', 'L15-bolts', 'L15-nuts', 'L15-washers', 'L13',
            'L13-stub'} <= set(parts)
    assert {'L12-chamber', 'L12-nozzle', 'L15-nozzle'} <= set(
        by_id(results['liquid_bolted']))
    # Gimbal açısı verilmeyen sıvıda montaj flanşı eksik girdiyle durur.
    skipped = {n['id']: n for r in results['liquid']
               for n in r['not_modelled']}
    assert skipped['L13']['reason_code'] == 'input_required'
    assert skipped['L13']['fields_looked_for'] == ['engine_mount',
                                                   'gimbal_range']
    assert skipped['L12-nozzle']['reason_code'] == 'not_applicable'
    assert 'L13' not in by_id(results['liquid'])


def test_modules_are_silent_where_the_catalog_has_no_part():
    for kind in ('hybrid', 'liquid'):
        assert pr.size_parts(*_args(kind))['parts'] == []
    for kind in ('solid', 'hybrid'):
        r = pm.size_parts(*_args(kind))
        assert r['parts'] == [] and r['not_modelled'] == []


def _args(kind):
    md, ctx = MOTORS[kind]()
    return md, kind, ctx


# ---------------------------------------------------------------------------
# Emniyet: B1 §2.6 denetimleri, bağıntılar burada yeniden yazılır (K6)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('key', ['solid', 'hybrid', 'liquid', 'liquid_mount',
                                 'liquid_bolted'])
def test_joint_criteria(results, key):
    checks = results[key][1]['checks']
    parts = by_id(results[key])
    assert checks['joints']
    for name, j in checks['joints'].items():
        assert j['ok'] is True, name
        sf = j['target_safety_factor']
        size = j['designation'].split(' x ')[1]
        bolts = next(p for p in parts.values() if p.get('joint') == name
                     and p['geometry'].get('standard', '').startswith(
                         ('ISO 4014', 'ISO 4017')))
        n, d = bolts['count'], ft.nominal_diameter_mm(size)
        assert n % 4 == 0
        # Ayırıcı yük: conta dairesi x basınç; kaldıraç payı 1/(1 - 0,3).
        load = (j['design_pressure_bar'] / 10.0 * math.pi / 4.0
                * j['seal_diameter_mm'] ** 2)
        assert j['separating_force_n'] == pytest.approx(load)
        assert j['bolt_load_with_prying_n'] == pytest.approx(load / 0.7)
        s = j['bolt_safety_factors']
        assert s['proof_at_max_preload'] >= 1.0
        assert s['separation_at_min_preload'] >= sf
        assert s['ultimate'] >= sf
        assert s['washer_bearing_yield'] >= 1.0 - 1e-9
        for k, v in j['structural_safety_factors'].items():
            assert v >= (1.0 if k.endswith('_on_limit') else sf), (name, k)
        # Kaynaklı flanşta oranlar 1,0'a yakın: kalınlık boşa büyütülmemiş.
        assert j['structural_safety_factors'][
            'case_wall_hub_on_limit'] < 1.35
        # Adım: anahtar ağzı + pay <= p <= 2d + T; kenar >= 1,5 d.
        pitch = math.pi * j['bolt_circle_diameter_mm'] / n
        thick = min(p['dims']['thickness_mm']['value']
                    for p in parts.values() if p.get('joint') == name
                    and p['geometry'].get('holes')
                    and 'ring' not in p['id'])
        assert ft.HEX_NUT[size]['s'] + 3.0 <= pitch <= 2.0 * d + thick
        edge = (j['flange_outer_diameter_mm']
                - j['bolt_circle_diameter_mm']) / 2.0
        assert edge >= 1.5 * d and edge >= ft.PLAIN_WASHER[size]['d2'] / 2.0
        # Conta yatağı deliğe değmez.
        assert j['seal_land_mm']['land_outer_r_mm'] <= (
            j['bolt_circle_diameter_mm'] - j['bolt_hole_diameter_mm']) / 2.0
    for k in ('bolt_pitch', 'edge_distance', 'weld_throat'):
        assert checks[k]['evaluated'] and checks[k]['ok']


@pytest.mark.parametrize('key, pid, joint', [
    ('solid', 'S01-aft', 'aft_closure'), ('hybrid', 'H01-fwd',
                                          'forward_closure'),
    ('hybrid', 'H01-aft', 'aft_closure'), ('liquid', 'L12', 'head_end')])
def test_flange_ring_stress_recomputed_from_the_drawn_part(results, key, pid,
                                                           joint):
    """Çizilen flanşın ölçülerinden elle: M_t (n = 0,1), net kesit."""
    kind = key
    md, ctx = MOTORS[kind]()
    part = by_id(results[key])[pid]
    j = results[key][1]['checks']['joints'][joint]
    case = ctx['parts'][0]['bbox_mm']['r_mm']
    p = j['design_pressure_bar'] / 10.0
    d1, wall = 2.0 * case[0], case[1] - case[0]
    r_i, r_o = part['bbox_mm']['r_mm']
    t = part['bbox_mm']['x_mm'][1] - part['bbox_mm']['x_mm'][0]
    seal, d_bc = j['seal_diameter_mm'], j['bolt_circle_diameter_mm']
    d_c = r_i + r_o
    total = p * math.pi / 4.0 * seal ** 2
    f2 = p * d1 ** 2 / (4.0 * d_c)
    f3 = p * (seal ** 2 - d1 ** 2) / (4.0 * d_c)
    f1 = (f2 + f3) / 0.9
    assert (f2 + f3) * math.pi * d_c == pytest.approx(total)
    m = (f1 * (d_bc - d_c) / 2.0 + f2 * (d_c - d1 - wall) / 2.0
         + f3 * (2.0 * d_c - seal - d1) / 4.0
         - 0.1 * f1 * (2.0 * r_o - d_c) / 2.0)
    hole = part['geometry']['holes'][0]['d_mm']
    inertia = (r_o - r_i - hole) * t ** 3 / 12.0
    stress = m * d_c ** 2 * (t / 2.0) / (2.0 * (2.0 * r_i) * inertia)
    sy = md['structural_analysis'][CASE_BLOCK[kind][0]][CASE_BLOCK[kind][1]]
    assert j['structural_safety_factors']['flange_ring'] == pytest.approx(
        sy / stress, rel=1e-6)
    # Conta yükü: yuvanın DIŞ çapı; yüz arka uçta nozul ağzından başlar.
    face = case[0]
    if joint == 'aft_closure':
        noz = ctx['parts'][2]
        face = max(r for _x, r in noz['geometry']['profile_rz_mm'])
    assert seal / 2.0 == pytest.approx(
        face + 2.0 * j['seal_land_mm']['groove_width_mm'])


def test_retaining_ring_joint(results):
    c = results['solid'][0]['checks']['forward_closure_joint']
    assert c['type'] == 'retaining_ring' and c['ok']
    assert c['ring_designation'] == 'DIN 472 - 88 x 3'
    assert c['minimum_safety_factor'] >= 2.5
    assert set(c['safety_factors']) == {
        'groove_bearing', 'retaining_ring', 'lip_shear',
        'wall_behind_groove', 'closure_bending', 'sleeve_weld_throat'}
    # Segmanlı kapak varken ön cıvata yoktur.
    assert 'S14-fwd' not in by_id(results['solid'])


def test_solid_forward_closure_can_be_bolted():
    md, ctx = solid()
    r = run('solid', md, ctx, forward_closure_joint='bolted', **AFT_BOLTED)
    parts = by_id(r)
    assert {'S01-fwd', 'S02', 'S14-fwd', 'S14'} <= set(parts)
    assert 'S04' not in parts
    assert [n['id'] for n in r[0]['not_modelled']] == ['S04']
    with pytest.raises(ValueError):
        pr.size_parts(md, 'solid', dict(ctx, forward_closure_joint='glue'))


def test_mount_supports_the_gimballed_thrust(results):
    m = results['liquid_mount'][2]['checks']['mount']
    assert m['ok'] and m['design_case'] == 'user_input'
    assert m['lateral_n'] == pytest.approx(
        25000.0 * math.sin(math.radians(8.0)))
    parts = by_id(results['liquid_mount'])
    flange, stub = parts['L13'], parts['L13-stub']
    # Gövde kapağa, flanş gövdeye oturur; somuna yer kalır.
    assert stub['bbox_mm']['x_mm'][1] == parts['L16']['bbox_mm']['x_mm'][0]
    assert flange['bbox_mm']['x_mm'][1] == stub['bbox_mm']['x_mm'][0]
    assert stub['bbox_mm']['r_mm'][0] >= 12.5 + 10.0
    # Kafa cıvatalarıyla çakışmaz.
    bolts = parts['L15-bolts']['bbox_mm']
    assert flange['bbox_mm']['r_mm'][1] < bolts['r_mm'][0] or \
        flange['bbox_mm']['x_mm'][1] < bolts['x_mm'][0]


def test_mount_design_case_is_declared():
    md, ctx = liquid()
    r = pm.size_parts(md, 'liquid', dict(
        ctx, mount_design_case='source_envelope'))
    assert r['checks']['mount']['gimbal_angle_deg'] == 10.0
    assert 'SP-125' in r['checks']['mount']['design_case']
    fixed = pm.size_parts(md, 'liquid', dict(ctx, engine_mount='fixed_mount'))
    assert fixed['checks']['mount']['lateral_n'] == 0.0
    json.dumps(fixed, allow_nan=False)


# ---------------------------------------------------------------------------
# Kayıt biçimi ve değişmezler (D1–D6)
# ---------------------------------------------------------------------------
REQUIRED = ('id', 'name', 'group', 'role', 'class', 'load_bearing',
            'material', 'color', 'drawn', 'geometry', 'dims', 'face_tags',
            'bbox_mm', 'volume_mm3', 'declared')


@pytest.mark.parametrize('key', ['solid', 'hybrid', 'liquid', 'liquid_mount',
                                 'liquid_bolted'])
def test_records_follow_the_schema(results, key):
    for r in results[key]:
        assert set(r) >= {'parts', 'not_modelled', 'sources', 'checks'}
        json.dumps(r, allow_nan=False)
        used = set()
        for p in r['parts']:
            assert all(k in p for k in REQUIRED), p['id']
            assert ma.re.match(r'^[a-z0-9_]{1,64}$', p['name'])
            assert p['group'] in ma.GROUPS and p['class'] in ma.PART_CLASSES
            assert p['color'] == ma.ROLE_COLORS[p['role']]
            assert p['volume_mm3'] > 0.0
            assert p['id'].split('-')[0] in {
                c[0] for c in ma.PART_CATALOG[r['motor_type']]}
            assert p['material'] is not None
            if p['geometry']['kind'] == 'revolve':
                assert ma.validate_geometry(p['geometry']) == []
                assert p['bbox_mm'] == ma._kutu(
                    p['geometry']['profile_rz_mm'])
            for name, d in p['dims'].items():
                src = d['source']
                assert src['kind'] in ma.SOURCE_KINDS
                used.add(src['kunye_id'])
                # D1: yük taşıyan kalınlık varsayımdan gelmez.
                if name in ma.THICKNESS_DIM_NAMES or 'leg' in name \
                        or name == 'lip_mm':
                    assert src['kind'] in ma.LOAD_BEARING_SOURCE_KINDS
                if src['kind'] == 'assumed':
                    assert src['rule'] in _RULES
        assert used == set(r['sources'])                       # D4
        for n in r['not_modelled']:
            assert n['reason_code'] in ma.REASON_CODES         # D3
            if n['reason_code'] in ('field_missing', 'input_required'):
                assert n['fields_looked_for']


_RULES = dict(pr.LAYOUT_RULES, **pf.LAYOUT_RULES, **pm.LAYOUT_RULES)


def test_layout_rules_match_the_plan_table_format():
    """Birleştirme kartı satırları ``ASSUMED_RULES``a aynen ekler."""
    for name, row in _RULES.items():
        assert set(row) >= {'class', 'text', 'parts', 'replaced_by'}, name
        assert ('constant' in row) != ('defined_at' in row)
        paths = row.get('constant', ())
        for path in (paths,) if isinstance(paths, str) else paths:
            assert isinstance(ma._modul_sabiti(path), (int, float))
        assert name not in ma.ASSUMED_RULES


def test_inputs_are_not_modified():
    for kind in MOTORS:
        md, ctx = MOTORS[kind]()
        before = copy.deepcopy((md, ctx))
        run(kind, md, ctx)
        assert (md, ctx) == before


def test_result_is_deterministic_across_hash_seeds():
    code = ('import sys, json, hashlib; sys.path[:0] = [{0!r}, {1!r}]\n'
            'import test_v308_parca_flans_parts as t\n'
            'o = [t.run(k, *t.MOTORS[k]()) for k in sorted(t.MOTORS)]\n'
            'print(hashlib.sha256(json.dumps(o).encode()).hexdigest())'
            ).format(os.path.dirname(os.path.dirname(
                os.path.abspath(__file__))),
                os.path.dirname(os.path.abspath(__file__)))
    out = {subprocess.run([sys.executable, '-c', code], check=True,
                          capture_output=True, text=True, env=dict(
                              os.environ, PYTHONHASHSEED=seed)
                          ).stdout.strip().splitlines()[-1]
           for seed in ('0', '1')}
    assert len(out) == 1 and len(out.pop()) == 64


# ---------------------------------------------------------------------------
# Geometri: örtüşme, temas, delik hizası (K7)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('key', ['solid', 'hybrid', 'liquid', 'liquid_mount',
                                 'liquid_bolted'])
def test_revolved_parts_do_not_overlap(results, key):
    kind = key.split('_')[0]
    _md, ctx = MOTORS[kind]()
    parts = by_id(results[key])
    polys = {p['id']: p['geometry']['profile_rz_mm'] for p in ctx['parts']
             if p['id'] not in parts}
    polys.update({i: p['geometry']['profile_rz_mm'] for i, p in parts.items()
                  if p['geometry']['kind'] == 'revolve'})
    ids = sorted(polys)
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            hit = ma.section_overlap(polys[a], polys[b])
            area = hit['area_mm2'] if isinstance(hit, dict) else \
                (hit[0] if isinstance(hit, (tuple, list)) else hit)
            assert abs(area) <= 1e-6, (a, b, area)


@pytest.mark.parametrize('key', ['solid', 'hybrid', 'liquid_mount',
                                 'liquid_bolted'])
def test_bolts_pass_through_aligned_holes(results, key):
    parts = by_id(results[key])
    for bolts in parts.values():
        geo = bolts['geometry']
        if not str(geo.get('standard')).startswith(('ISO 4014', 'ISO 4017')):
            continue
        place = geo['placement'][0]
        size = 'M%g' % geo['dimensions_mm']['nominal_diameter_mm']
        s = 1.0 if place['direction'] == '+x' else -1.0
        plates = [p for p in parts.values() if p.get('joint')
                  == bolts['joint'] and p['geometry'].get('holes')]
        assert len(plates) >= 2
        grip = 0.0
        for p in plates:
            h = p['geometry']['holes'][0]
            assert h['n'] == place['count']
            assert h['ring_r_mm'] == place['ring_r_mm']
            assert h['d_mm'] == BOLT_CLEARANCE_HOLE_DIAMETER_MM[size]
            grip += p['bbox_mm']['x_mm'][1] - p['bbox_mm']['x_mm'][0]
        # Baş altı pulun üstünde; somun son plakanın arkasında, diş yeter.
        ends = sorted(x for p in plates for x in p['bbox_mm']['x_mm'])
        first, last = (ends[0], ends[-1]) if s > 0 else (ends[-1], ends[0])
        w = ft.PLAIN_WASHER[size]['h']
        assert place['x_mm'] == pytest.approx(first - s * w)
        nuts = parts[bolts['id'].replace('-bolts', '') + '-nuts']
        assert nuts['geometry']['placement'][0]['x_mm'] == pytest.approx(
            last + s * w)
        assert abs(last - first) == pytest.approx(grip)
        stick = geo['dimensions_mm']['length_mm'] - grip - 2.0 * w \
            - ft.HEX_NUT[size]['m']
        assert stick >= 2.0 * ft.THREAD_PITCH_MM[size] - 1e-9
        # Somun ve pul boynu (boru + kaynak) sıyırır.
        weld = [p for p in parts.values() if p['geometry']['kind']
                == 'weld_bead' and p['joint'] == bolts['joint']]
        for p in weld:
            assert nuts['bbox_mm']['r_mm'][0] > p['bbox_mm']['r_mm'][1]


def test_nozzle_retainer_touches_the_nozzle_and_lets_the_exit_pass(results):
    for key, pid, noz in (('solid', 'S03', 'S09'), ('hybrid', 'H12', 'H10')):
        _md, ctx = MOTORS[key]()
        nozzle = next(p for p in ctx['parts'] if p['id'] == noz)
        outer = nozzle['geometry']['profile_rz_mm'][3:]
        prof = by_id(results[key])[pid]['geometry']['profile_rz_mm']
        r_rim, r_exit = max(r for _x, r in outer), outer[0][1]
        assert prof[0][1] == pytest.approx(r_rim)
        bore = min(r for _x, r in prof)
        assert r_exit < bore < r_rim
        assert ma.section_distance(
            prof, nozzle['geometry']['profile_rz_mm']) <= 1e-9


def test_standard_part_volumes_by_hand(results):
    p = by_id(results['solid'])
    n = p['S14']['count']
    o = p['S14']['geometry']['dimensions_mm']
    d, l = o['nominal_diameter_mm'], o['length_mm']
    hexagon = 1.5 * math.sqrt(3.0) * (o['across_flats_mm']
                                      / math.sqrt(3.0)) ** 2
    assert p['S14']['volume_mm3'] == pytest.approx(
        n * (hexagon * o['head_height_mm'] + math.pi / 4.0 * d * d * l))
    ring = p['S04']['geometry']['dimensions_mm']
    assert p['S04']['volume_mm3'] == pytest.approx(
        math.pi / 4.0 * (ring['outer_diameter_mm'] ** 2
                         - ring['inner_diameter_mm'] ** 2)
        * ring['thickness_mm'])
    # Kaynak: dik üçgen kesit, ağırlık merkezi kökten ayak/3 (Pappus).
    w = p['S01-aft-weld']
    leg = w['dims']['leg_mm']['value']
    assert w['volume_mm3'] == pytest.approx(
        2.0 * math.pi * (w['geometry']['r_mm'] + leg / 3.0) * leg ** 2 / 2.0)


# ---------------------------------------------------------------------------
# Eksik girdi (K8)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('kind', sorted(MOTORS))
@pytest.mark.parametrize('blok, alan', [
    ('end_cap_analysis', 'design_pressure_bar'),
    ('end_cap_analysis', 'design_safety_factor_target'),
    ('end_cap_analysis', 'yield_strength_used_MPa'),
    ('case', None)])
def test_missing_field_is_named_and_nothing_is_assumed(kind, blok, alan):
    md, ctx = MOTORS[kind]()
    if blok == 'case':
        blok, alan = CASE_BLOCK[kind]
    for bad in (None, 0.0, -1.0, float('nan'), True, 'x'):
        body = copy.deepcopy(md)
        body['structural_analysis'][blok][alan] = bad
        for r in run(kind, body, ctx, engine_mount='fixed_mount'):
            assert r['parts'] == []
            for n in r['not_modelled']:
                assert n['reason_code'] == 'field_missing'
                assert any(alan in f for f in n['fields_looked_for'])


def test_empty_motor_names_the_missing_inputs():
    for kind in MOTORS:
        for m in MODULES:
            for body in ({}, None, {'structural_analysis': 5}):
                r = m.size_parts(body, kind)
                assert r['parts'] == []
                assert all(n['fields_looked_for'] for n in r['not_modelled'])


def test_unknown_material_is_not_replaced():
    md, ctx = solid()
    ctx['parts'][0]['material'] = {'key': 'unobtainium'}
    r = pf.size_parts(md, 'solid', ctx)
    assert r['parts'] == []
    assert any('material' in f for f in
               r['not_modelled'][0]['fields_looked_for'])


def test_unknown_motor_type_is_refused():
    for m in MODULES:
        with pytest.raises((ValueError, KeyError)):
            m.size_parts({}, 'steam')


# ---------------------------------------------------------------------------
# Kullanıcı planı ve öteki kulvarların parçaları
# ---------------------------------------------------------------------------
def test_user_bolt_plan_is_verified_not_replaced():
    md, ctx = hybrid()
    md['closure_joint'] = {'status': 'sized', 'bolt_count': 12,
                           'bolt_size': 'M12', 'property_class': '8.8'}
    r = pf.size_parts(md, 'hybrid', ctx)
    j = r['checks']['joints']['forward_closure']
    assert j['bolt_count_source'] == 'user' and j['ok']
    bolts = next(p for p in r['parts'] if p['id'] == 'H14')
    assert bolts['dims']['count']['source']['kind'] == 'user'
    assert bolts['dims']['count']['source']['field'] == \
        'closure_joint.bolt_count'
    # Yetersiz plan çizilir ama hüküm KÖTÜDÜR (SF gizlenmez).
    md['closure_joint'].update(bolt_count=4, bolt_size='M8')
    weak = pf.size_parts(md, 'hybrid', ctx)['checks']['joints'][
        'forward_closure']
    assert weak['ok'] is False
    assert weak['bolt_safety_factors']['separation_at_min_preload'] < 4.0
    # Katıda kapak cıvata sayısı girilmişse segman seçilmez.
    md, ctx = solid()
    md['closure_joint'] = {'bolt_count': 12, 'bolt_size': 'M8'}
    assert pr.size_parts(md, 'solid', ctx)['parts'] == []


def dome(pid, r_in, t, key, p_bar, sf):
    n = 48
    ang = [0.5 * math.pi * i / n for i in range(n + 1)]
    inner = [[-r_in / 2.0 * math.sin(a), r_in * math.cos(a)] for a in ang]
    outer = [[-(r_in / 2.0 + t) * math.sin(a), (r_in + t) * math.cos(a)]
             for a in ang]
    inner[-1][1] = outer[-1][1] = 0.0
    part = record(pid, inner + outer[::-1], key)
    part['geometry']['curve_segments'] = [{'type': 'bspline_interp'}]
    part['safety'] = {'yield_strength_MPa': 215.0, 'load_cases': {
        'steady': {'pressure_bar': p_bar, 'target': sf},
        'start_ram': {'pressure_bar': 4.4 * p_bar, 'target': 1.0}}}
    return part


def test_injector_dome_gets_its_own_flange():
    md, ctx = hybrid()
    base = pf.size_parts(md, 'hybrid', ctx)['checks']['joints'][
        'forward_closure']
    ctx['parts'].append(dome('H04', 51.615, 6.0, 'ss_304', 50.0, 4.0))
    r = pf.size_parts(md, 'hybrid', ctx)
    parts = {p['id']: p for p in r['parts']}
    j = r['checks']['joints']['forward_closure']
    assert j['ok'] and j['mate'] == 'dome_flange' and j['mate_part'] == 'H04'
    assert 'H02' not in parts and 'H04-flange' in parts
    # Birleşimi manifold basıncı ayırır: max(45, 50, 4,4 x 50/4) = 55 bar.
    assert base['design_pressure_bar'] == pytest.approx(45.0)
    assert j['design_pressure_bar'] == pytest.approx(55.0)
    # Arka birleşim oda basıncında kalır.
    assert r['checks']['joints']['aft_closure'][
        'design_pressure_bar'] == pytest.approx(45.0)
    # Halka gerçek (eğri) kubbeye girmez: elips denklemiyle.
    a, b = 57.615, 51.615 / 2.0 + 6.0
    for x, rr in parts['H04-flange']['geometry']['profile_rz_mm']:
        if -b < x < 0.0:
            assert rr >= a * math.sqrt(1.0 - (x / b) ** 2) - 1e-6
    k = j['structural_safety_factors']
    assert k['mate_flange_ring'] >= 4.0 and k['mate_weld_throat'] >= 4.0


def test_mount_stub_follows_a_domed_head():
    md, ctx = liquid()
    ctx['parts'].append(dome('L02', 66.524, 6.0, 'inconel_718', 70.0, 2.5))
    ctx.update(engine_mount='gimbal_2axis', gimbal_range=6)
    f = pf.size_parts(md, 'liquid', ctx)
    ctx['parts'] += f['parts']
    r = pm.size_parts(md, 'liquid', ctx)
    parts = {p['id']: p for p in r['parts']}
    assert r['checks']['mount']['seat_part'] == 'L02'
    stub = parts['L13-stub']['geometry']['profile_rz_mm']
    a, b = 72.524, 66.524 / 2.0 + 6.0
    foot = stub[1:-1]
    assert len(foot) >= 3
    for x, rr in foot:
        assert x <= -b * math.sqrt(1.0 - (rr / a) ** 2) + 1e-6
    assert max(x for x, _r in foot) - min(x for x, _r in foot) > 0.1


def test_published_flange_of_another_part_is_used_as_is():
    md, ctx = liquid()
    body = record('L17', pr.rect(-30.0, 0.0, 0.0, 100.0), 'inconel_718')
    body['dims']['flange_thickness_mm'] = {'value': 24.0, 'source': {}}
    ctx['parts'].append(body)
    r = pf.size_parts(md, 'liquid', ctx)
    j = r['checks']['joints']['head_end']
    assert j['mate'] == 'given' and j['mate_part'] == 'L17' and j['ok']
    assert 'L16' not in {p['id'] for p in r['parts']}
    grip = 24.0 + next(p for p in r['parts'] if p['id'] == 'L12')['dims'][
        'thickness_mm']['value']
    size = j['designation'].split(' x ')[1]
    assert j['grip_mm'] == pytest.approx(
        grip + 2.0 * ft.PLAIN_WASHER[size]['h']
        + sum(j['load_spreading_ring_mm'].values()))


def test_nozzle_wider_than_the_case_is_named():
    md, ctx = motor('solid', 85.0, 2.0, 464.0, 40.0, 2.5, 250.0, 'steel',
                    18.4, 120.0)
    r = pf.size_parts(md, 'solid', ctx)
    n = {x['id']: x for x in r['not_modelled']}
    assert n['S03']['reason_code'] == 'fit_failed'
    assert 'missing input' in n['S03']['reason']


# ---------------------------------------------------------------------------
# Uç ölçekler (K9)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('kind', sorted(MOTORS))
@pytest.mark.parametrize('bore', [20.0, 45.0, 250.0, 800.0, 3000.0])
@pytest.mark.parametrize('p_bar', [5.0, 60.0, 200.0])
def test_scale_extremes(kind, bore, p_bar):
    sy, sf, key = 460.0, 2.0, 'steel_4130'
    wall = max(1.0, p_bar / 10.0 * bore / 2.0 / (sy / sf) * 1.2)
    md, ctx = motor(kind, bore, wall, 4.0 * bore, p_bar, sf, sy, key,
                    0.3 * bore, 0.7 * bore, noz_wall=max(wall, 0.03 * bore),
                    noz_key=key, thrust=0.05 * p_bar * bore ** 2)
    results = run(kind, md, ctx, engine_mount='gimbal_2axis', gimbal_range=6)
    text = json.dumps(results, allow_nan=False)
    assert len(text) > 100
    for r in results:
        for n in r['not_modelled']:
            assert n['reason']
        for p in r['parts']:
            assert p['volume_mm3'] > 0.0
    joints = results[1]['checks']['joints']
    for j in joints.values():
        assert j['ok'] is True or j.get('reason')
    if bore <= 250.0 or p_bar == 5.0 and bore <= 800.0:
        # Olağan aralıkta her birleşim gerçekten boyutlanmalı.
        assert all(j['ok'] for j in joints.values()), {
            k: j.get('reason') for k, j in joints.items()}


def test_thickness_grows_with_pressure():
    last = 0.0
    for p_bar in (20.0, 40.0, 80.0):
        md, ctx = motor('hybrid', 150.0, 6.0, 800.0, p_bar, 2.0, 460.0,
                        'steel_4130', 40.0, 90.0)
        r = pf.size_parts(md, 'hybrid', ctx)
        t = next(p for p in r['parts'] if p['id'] == 'H12')['dims'][
            'thickness_mm']['value']
        assert t > last
        last = t
