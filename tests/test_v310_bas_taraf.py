"""Sıvı motorun baş tarafı: çakışan parça yok, kapak eti tek sayı (V310/T28).

Çakışma bağımsız ölçülür: parçaların [x, r] kesitleri shapely ile kesiştirilir,
eksenden kaçık ağızın süpürdüğü halka elle kurulur; ürünün girişim denetimi
ikinci göz olarak koşar.
"""

import contextlib
import copy
import functools
import io
import json
import math
import os

import pytest
from shapely.geometry import Polygon, box

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = dict(motor_name='T', oxidizer_type='lox', burn_time=10,
            max_burn_duration=20, combustion_efficiency=97,
            contraction_ratio=4, characteristic_length=1.1, safety_factor=2.5,
            injector_type='unlike_impinging', engine_cycle='pressure_fed',
            nozzle_type='bell_80')


def _case(fuel, cooling, material, kn, bar, eps=6, **kw):
    return dict(BASE, fuel_type=fuel, mixture_ratio=2.3 if fuel == 'rp1'
                else 2.8, cooling_type=cooling, chamber_material=material,
                thrust=1000 * kn, chamber_pressure=bar,
                feed_pressure=1.55 * bar, nozzle_expansion_ratio=eps, **kw)


FILM = dict(film_cooling_percent=8)
CASES = {
    # Tabanda: gövde flanşın içinde.
    'film_3kN': _case('rp1', 'film_cooling', 'inconel_718', 3, 20, 4, **FILM),
    'dump_3kN': _case('methane', 'dump_cooling', 'inconel_718', 3, 20, 4),
    # Tabanda: gövde kordonun yerinde, kordon çizilmiyordu.
    'film_25kN': _case('rp1', 'film_cooling', 'inconel_718', 25, 35, **FILM),
    # Tabanda: giriş borusu kordonun içinde (4 mm).
    'ablative_25kN': _case('methane', 'ablative', 'inconel_625', 25, 35),
    # Tabanda: gövde düz kapağın içinde; plaka da çizilemiyor.
    'regen_flat_3kN': {k: v for k, v in dict(_case(
        'rp1', 'regenerative', 'cucrzr', 3, 30, 8,
        injector_type='impinging'), feed_pressure=45, max_burn_duration=30
        ).items() if k != 'nozzle_type'},
    # Tabanda: kanalları çizilemeyen cidar bütün etiyle, ceket de üstünde.
    'regen_no_channels_10kN': {k: v for k, v in dict(_case(
        'methane', 'regenerative', 'cucrzr', 10, 50, 8,
        injector_type='impinging'), feed_pressure=75, max_burn_duration=30
        ).items() if k != 'nozzle_type'},
    # Plakasız, tek katmanlı cidar.
    'dump_flat_3kN': _case('rp1', 'dump_cooling', 'inconel_718', 3, 30, 8,
                           injector_type='impinging'),
}


@functools.lru_cache(maxsize=None)
def _response(name):
    from hrma.app import app
    with contextlib.redirect_stdout(io.StringIO()):
        r = app.test_client().post('/calculate_liquid', json=CASES[name])
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    return json.dumps(r.get_json())


@functools.lru_cache(maxsize=None)
def _plan_cached(name):
    from hrma.export.assembly_full import draw_true_curves, size_full_motor
    return draw_true_curves(size_full_motor(json.loads(_response(name)),
                                            'liquid'))


def _plan(name):
    plan = _plan_cached(name)
    return plan, {p['id']: p for p in plan['parts']}


def _section(part):
    return Polygon(part['geometry']['profile_rz_mm']).buffer(0)


def _swept(part):
    """Motor eksenine paralel, kaçık ağzın süpürdüğü [x, r] dikdörtgeni."""
    o = part['geometry']['placement'][0]['origin_mm']
    d, r = math.hypot(o[1], o[2]), part['bbox_mm']['r_mm'][1]
    x = part['bbox_mm']['x_mm']
    return box(x[0] + o[0], max(0.0, d - r), x[1] + o[0], d + r)


DOMED = ['film_3kN', 'dump_3kN', 'film_25kN', 'ablative_25kN']


@pytest.mark.parametrize('name', DOMED + [
    'regen_flat_3kN', 'dump_flat_3kN', 'regen_no_channels_10kN'])
def test_no_two_head_end_parts_overlap(name):
    from hrma.export.assembly_interference import check_interference
    from hrma.export.assembly_model import build_models
    plan, parts = _plan(name)
    assert ('L02' in parts) == (name in DOMED)
    # L12-weld kesitini yazmaz (ayak ölçüsü); onu ürünün denetimi görür.
    ids = [i for i in ('L02', 'L12', 'L12-dome', 'L12-dome-weld', 'L13',
                       'L13-stub', 'L16', 'L01') if i in parts]
    assert 'L13-stub' in ids and 'L12' in ids
    sec = {i: _section(parts[i]) for i in ids}
    for k, a in enumerate(ids):
        for b in ids[k + 1:]:
            assert sec[a].intersection(sec[b]).area < 1e-3, (a, b)
    inlets = [p for i, p in parts.items() if i.startswith('L04-ox')
              and (p['geometry'].get('placement') or [{}])[0].get(
                  'origin_mm', [0, 0, 0])[1:] != [0.0, 0.0]]
    for p in inlets:
        for i in ids:
            if i not in ('L02', 'L01'):
                assert _swept(p).intersection(sec[i]).area < 1e-3, i
    result = check_interference(build_models(plan, drop_invalid=True))
    assert result['ok'] is True, [q for q in result['pairs']
                                  if q['verdict'] == 'interference']


@pytest.mark.parametrize('name', ['film_25kN', 'ablative_25kN'])
def test_dome_flange_weld_is_drawn(name):
    """Kordon yalnız yerinde başka parça yoksa çizilir: tabanda gövde onun
    yerindeydi. (3 kN'da flanş kordon ayağından ince: delikte yer yok.)"""
    _plan_, parts = _plan(name)
    assert 'L12-dome-weld' in parts


def test_opened_flange_bore_clears_inlets_and_keeps_weld_strength():
    from hrma.export.dome_flange_fit import (INLET_WELD_GAP_MM,
                                             inlet_reach_mm)
    plan, parts = _plan('ablative_25kN')
    fl = parts['L12-dome']
    leg = fl['dims']['weld_leg_mm']['value']
    bore = min(r for _x, r in fl['geometry']['profile_rz_mm'])
    assert bore == pytest.approx(fl['dims']['bore_diameter_mm']['value'] / 2)
    assert bore - leg - INLET_WELD_GAP_MM >= inlet_reach_mm(
        parts['L02']) - 1e-9
    # Kordon elle: boğaz kesmesi, birleşimi ayıran kuvvet.
    j = plan['checks']['joints']['head_end']
    from hrma.data.materials_db import get_material
    sy = get_material(fl['material']['key'])['yield_strength'] / 1e6
    throat_area = 2.0 * math.pi * bore * leg * math.sqrt(0.5)
    from hrma.analysis import part_retention as pr
    capacity = pr.SHEAR_YIELD_RATIO * sy * pr.WELD_EFFICIENCY * throat_area
    sf = j['structural_safety_factors']['mate_weld_throat']
    assert sf >= j['target_safety_factor'] * (1 - 1e-9)
    assert sf == pytest.approx(capacity / j['separating_force_n'], rel=0.02)


def test_flange_that_does_not_touch_the_inlets_is_untouched():
    from hrma.export.dome_flange_fit import widen_dome_flange
    _p, parts = _plan('film_3kN')
    same, reason = widen_dome_flange(parts['L12-dome'], parts['L02'])
    assert same is parts['L12-dome'] and reason is None


def test_inlet_that_cannot_clear_the_weld_is_refused_by_name():
    from hrma.export import assembly_full as af
    from hrma.export.dome_flange_fit import widen_dome_flange
    _p, parts = _plan('ablative_25kN')
    dome = copy.deepcopy(parts['L02'])
    for f in dome['geometry']['features']:
        if f.get('ring_r_mm'):
            f['ring_r_mm'] += 8.0
    same, reason = widen_dome_flange(parts['L12-dome'], dome)
    assert same is parts['L12-dome']
    assert 'mm' in reason and 'dome flange' in reason
    out = af._refuse_ox_inlets(
        {'parts': [parts['L04-ox-1'], parts['L12']], 'not_modelled': []},
        dict(parts), reason)
    assert [p['id'] for p in out['parts']] == ['L12']
    assert out['not_modelled'][0]['id'] == 'L04-ox'
    assert reason in out['not_modelled'][0]['reason']


@pytest.mark.parametrize('name', ['film_3kN', 'film_25kN'])
def test_mount_on_the_dome_flange_is_checked(name):
    """Gövde flanşın ön yüzünde; ayak yükü elle: eksenel itki / çevre."""
    plan, parts = _plan(name)
    m = plan['checks']['mount']
    assert m['ok'] is True and m['seat_part'] == 'L12-dome'
    stub, fl = parts['L13-stub'], parts['L12-dome']
    assert stub['bbox_mm']['x_mm'][1] == pytest.approx(
        fl['bbox_mm']['x_mm'][0], abs=1e-9)
    assert stub['bbox_mm']['r_mm'][0] >= fl['bbox_mm']['r_mm'][0] - 1e-9
    b = m['seat_flange_bending']
    assert b['ok'] is True and b['safety_factor'] >= 2.5 * (1 - 1e-9)
    # Sabit bağlantıda moment yok: basınçla aynı yönde çekme de yok.
    assert b['foot_tension_bending_mpa'] == 0.0
    from hrma.data.materials_db import get_material
    sy = get_material(fl['material']['key'])['yield_strength'] / 1e6
    assert b['safety_factors']['foot_load_alone'] == pytest.approx(
        sy / b['foot_bending_mpa'])


def test_gimballed_moment_adds_to_the_flange_ring_stress():
    """Moment itkiyi aşınca çekme payı basıncın eğilmesine eklenir."""
    from hrma.analysis import part_mount as pm
    plan, parts = _plan('film_25kN')
    fl, j = parts['L12-dome'], plan['checks']['joints']['head_end']
    seat = {'foot_r': 81.0, 'bore_r': 80.0,
            'bolt_circle_r': j['bolt_circle_diameter_mm'] / 2.0}
    F = 25000.0
    low = pm.ring_seat_bending(fl, j, seat, {
        'axial_n': F, 'root_moment_n_mm': 0.4 * F * 81.0}, 2.5)
    high = pm.ring_seat_bending(fl, j, seat, {
        'axial_n': F, 'root_moment_n_mm': 5.0 * F * 81.0}, 2.5)
    ring = j['structural_safety_factors']['mate_flange_ring']
    assert low['safety_factors']['with_pressure'] == pytest.approx(ring)
    assert high['safety_factors']['with_pressure'] < ring
    assert isinstance(low['ok'], bool) and high['ok'] is False


def test_mount_sits_on_the_drawn_flat_closure():
    _p, parts = _plan('regen_flat_3kN')
    assert parts['L13-stub']['bbox_mm']['x_mm'][1] == pytest.approx(
        parts['L16']['bbox_mm']['x_mm'][0], abs=1e-9)


@pytest.mark.parametrize('name', ['regen_flat_3kN', 'dump_flat_3kN'])
def test_without_an_injector_plate_the_fuel_ring_is_refused(name):
    from hrma.export.assembly_model import build_models
    plan, parts = _plan(name)
    missing = {n['id']: n for n in plan['not_modelled']}
    assert 'L01' not in parts and 'L03' not in parts
    assert missing['L01']['reason'] in missing['L03']['reason']
    # Rejeneratifte yakıt ceketin halkasına girer; ötekinde giriş de düşer.
    assert ('L04-fuel-1' in parts) == (name == 'regen_flat_3kN')
    if name == 'dump_flat_3kN':
        assert missing['L01']['reason'] in missing['L04-fuel']['reason']
    issues = build_models(plan, drop_invalid=True).issues
    assert [i for i in issues if i['code'] == 'feature_parent_missing'] == []


def test_jacket_is_refused_when_the_wall_is_drawn_in_one_piece():
    plan, parts = _plan('regen_no_channels_10kN')
    missing = {n['id']: n for n in plan['not_modelled']}
    assert parts['L05']['geometry']['kind'] != 'channel_array'
    assert 'L07' not in parts and 'double the metal' in missing['L07'][
        'reason']
    # Cidar astar + kanal + ceket etini taşır: hiçbir metal kaybolmaz.
    y = json.loads(_response('regen_no_channels_10kN'))
    r0, r1 = parts['L05']['bbox_mm']['r_mm']
    layers = y['structural_analysis']['chamber_structure']['wall_layers']
    assert r1 - r0 == pytest.approx(
        sum(k['thickness_mm'] for k in layers)
        + y['cooling_system']['channel_height_mm'], rel=1e-6)
    for ring in ('L03', 'L08'):
        assert all(f.get('with') != 'L07' and 'L07' not in (
            f.get('in_parts') or ()) for f in parts[ring]['interfaces'])
    _p, kept = _plan('regen_flat_3kN')
    assert kept['L05']['geometry']['kind'] == 'channel_array'
    assert 'L07' in kept


def test_ring_stays_when_the_plate_is_drawn():
    _p, parts = _plan('film_25kN')
    assert {'L01', 'L03', 'L04-fuel-1'} <= set(parts)


def test_seal_without_its_parent_part_is_refused():
    from hrma.export.assembly_full import _seals_that_fit
    _p, parts = _plan('regen_flat_3kN')
    seal = next(p for i, p in parts.items() if i.startswith('L15-')
                and any(c.get('parent') == 'L16'
                        for c in p.get('cuts') or ()))
    kept = _seals_that_fit({'parts': [seal], 'not_modelled': []}, parts)
    assert kept['parts'] == [seal]
    gone = _seals_that_fit({'parts': [seal], 'not_modelled': []}, {
        i: p for i, p in parts.items() if i != 'L16'})
    assert gone['parts'] == []
    assert 'L16' in gone['not_modelled'][0]['reason']


def test_example_engine_head_end_is_unchanged():
    """Çakışması olmayan örnek motorda gövde kubbede, flanş deliği yerinde."""
    path = os.path.join(ROOT, 'examples', 'Example Liquid LOX-RP1 25kN.hrma')
    with open(path, encoding='utf-8') as f:
        fields = {k: v for k, v in json.load(f)['inputs']['fields'].items()
                  if v not in ('', None)}
    from hrma.app import app
    from hrma.export.assembly_full import size_full_motor
    with contextlib.redirect_stdout(io.StringIO()):
        r = app.test_client().post('/calculate_liquid', json=fields)
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    plan = size_full_motor(r.get_json(), 'liquid')
    parts = {p['id']: p for p in plan['parts']}
    assert plan['checks']['mount']['seat_part'] == 'L02'
    assert 'bore_opened_for_inlets' not in parts['L12-dome']
