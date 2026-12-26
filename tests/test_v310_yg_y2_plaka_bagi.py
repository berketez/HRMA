"""Enjektör plakasının kenar kaynağı ve yük yolu bekçisi (V310/Y2).

Beklentiler elle kurulur: yük = basınç x plaka alanı, dikiş boğaz kesmesi ve
ikinci yol olarak ASME VIII-1 UW-18 (ayak alanı x 0,55 S; kaynak metni
doğrulanmadı), galeri üstündeki köprü konsol kirişi olarak.
"""

import contextlib
import copy
import functools
import io
import json
import math
import os

import pytest
from shapely.geometry import Polygon

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
#: Düz kapaklı: tek oksitleyici girişi kubbeye sığmıyor.
FLAT_10KN = dict(
    motor_name='T', fuel_type='rp1', oxidizer_type='lox', mixture_ratio=2.3,
    thrust=10000, chamber_pressure=50, feed_pressure=75, burn_time=10,
    max_burn_duration=30, combustion_efficiency=97, contraction_ratio=4,
    characteristic_length=1.1, safety_factor=2.5, injector_type='impinging',
    engine_cycle='pressure_fed', nozzle_expansion_ratio=8,
    cooling_type='film_cooling', film_cooling_percent=8,
    chamber_material='inconel_718')


def _fields(kind):
    names = {'liquid': 'Example Liquid LOX-RP1 25kN.hrma'}
    with open(os.path.join(ROOT, 'examples', names[kind]),
              encoding='utf-8') as f:
        return {k: v for k, v in json.load(f)['inputs']['fields'].items()
                if v not in ('', None)}


@functools.lru_cache(maxsize=None)
def _response(name):
    from hrma.app import app
    body = _fields('liquid') if name == 'example' else FLAT_10KN
    with contextlib.redirect_stdout(io.StringIO()):
        r = app.test_client().post('/calculate_liquid', json=body)
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    return json.dumps(r.get_json())


@functools.lru_cache(maxsize=None)
def _assembly(name):
    from hrma.export.assembly_full import build_full_assembly
    return build_full_assembly(json.loads(_response(name)), 'liquid')


@pytest.fixture(scope='module')
def example():
    plan, montaj = _assembly('example')
    return plan, montaj, {p['id']: p for p in plan['parts']}


def _yield_mpa(part):
    from hrma.data.materials_db import get_material
    return get_material(part['material']['key'])['yield_strength'] / 1e6


def _section(part):
    return Polygon(part['geometry']['profile_rz_mm']).buffer(0)


def test_edge_weld_carries_the_plate_load_both_ways(example):
    plan, montaj, parts = example
    y = json.loads(_response('example'))
    weld, plate = parts['L01-weld'], parts['L01']
    check = plan['checks']['L01_edge_joint']
    assert check['ok'] is True and montaj['ok'] is True
    assert set(weld['geometry']['between']) == {'L01', 'L02'}
    R = plate['bbox_mm']['r_mm'][1]
    a, b = check['plate_leg_mm'], check['dome_leg_mm']
    sy = min(_yield_mpa(plate), _yield_mpa(parts['L02']))
    cases = check['load_cases']
    # +x: plakanın kendi yük hâlleri; -x: oda basıncı boş kubbeye karşı.
    plate_cases = plate['safety']['load_cases']
    assert set(cases) == set(plate_cases) | {'reversed'}
    assert cases['operating']['pressure_bar'] == pytest.approx(
        plan['checks']['L01_strength']['load_cases']['operating']['load_bar'])
    assert cases['reversed']['pressure_bar'] == y['chamber_pressure']
    for name, c in cases.items():
        assert c['direction'] == ('-x' if name == 'reversed' else '+x')
        force = c['pressure_bar'] * 0.1 * math.pi * R ** 2
        assert c['force_n'] == pytest.approx(force)
        throat = a * b / math.hypot(a, b)
        area = math.pi * (2.0 * R - a) * throat
        shear = force / area
        sf = 0.75 * sy / math.sqrt(3.0) / shear
        assert c['safety_factors']['throat_shear'] == pytest.approx(sf)
        assert sf >= c['target'] and c['safety_factor'] >= c['target']
        # İkinci yol: UW-18, en küçük ayak alanı x 0,55 S.
        uw18 = 0.55 * sy * math.pi * (2.0 * R - a) * min(a, b) / force
        assert uw18 >= c['target']


def test_metal_over_the_rim_gallery_is_checked(example):
    plan, _m, parts = example
    plate = parts['L01']
    R = plate['bbox_mm']['r_mm'][1]
    g = plate['fuel_gallery']
    depth = R - min(a for a, b in g['grooves_r_mm'] if b >= R - 1e-6)
    check = plan['checks']['L01_edge_joint']
    assert check['rim_groove_depth_mm'] == pytest.approx(depth)
    a, b = check['plate_leg_mm'], check['dome_leg_mm']
    height = g['x_mm'][0] + b * max(0.0, 1.0 - depth / a)
    c = check['load_cases'][check['governing_case']]
    line = c['force_n'] / (2.0 * math.pi * R)
    bending = line * depth / (height ** 2 / 6.0)
    stress = math.sqrt(bending ** 2 + 3.0 * (line / height) ** 2)
    assert c['safety_factors']['bridge_over_rim_gallery'] == pytest.approx(
        0.75 * _yield_mpa(plate) / stress)


def test_weld_touches_both_parts_and_enters_none(example):
    _plan, montaj, parts = example
    bead = _section(parts['L01-weld'])
    assert bead.area > 0.0
    for pid, p in parts.items():
        prof = (p.get('geometry') or {}).get('profile_rz_mm')
        if pid != 'L01-weld' and prof and p['geometry']['kind'] == 'revolve':
            assert bead.intersection(_section(p)).area < 1e-3, pid
    from hrma.analysis import part_retention as pr
    dome = Polygon(pr.profile_points(parts['L02']['geometry']))
    assert bead.intersection(dome).area < 1e-2
    assert bead.distance(dome) < 1e-6
    assert bead.distance(_section(parts['L01'])) < 1e-6
    assert montaj['interference']['ok'] is True
    # Oksitleyici girişleri kordonun içinde kalır.
    from hrma.export.dome_flange_fit import inlet_reach_mm
    assert min(r for _x, r in parts['L01-weld']['geometry'][
        'profile_rz_mm']) >= 0.0
    assert parts['L01-weld']['geometry']['profile_rz_mm'][-1][1] >= \
        inlet_reach_mm(parts['L02'])


def test_without_the_weld_the_plate_is_not_held(example):
    """Bozma: kaynak silinince kapaklar ve ateşleyici plakayı tutmaz."""
    from hrma.analysis.part_retention import axial_hold_report
    from hrma.export.assembly_mates import find_mates
    from hrma.export.assembly_model import build_models
    plan, montaj, _parts = example
    assert montaj['axial_hold']['unheld'] == []
    broken = dict(plan, parts=[p for p in plan['parts']
                               if p['id'] != 'L01-weld'])
    models = build_models(broken, drop_invalid=True)
    report = axial_hold_report(models, find_mates(models))
    assert report['ok'] is False
    assert ['L01', '+x'] in report['unheld']
    assert ['L01', '-x'] in report['unheld']
    held = {q['to'] for q in report['parts']['L01']['+x']}
    assert held and all(k.startswith('L01-cover') or k == 'L14'
                        for k in held)


def test_plate_without_a_dome_is_refused_by_name():
    plan, montaj = _assembly('flat')
    ids = {p['id'] for p in plan['parts']}
    assert 'L01' in ids and 'L02' not in ids and 'L01-weld' not in ids
    missing = {n['id']: n for n in plan['not_modelled']}
    assert 'oxidizer dome' in missing['L01-weld']['reason']
    assert missing['L02']['reason'] in missing['L01-weld']['reason']
    assert plan['checks']['L01_edge_joint']['ok'] is False
    assert ['L01', '+x'] in montaj['axial_hold']['unheld']
    assert montaj['ok'] is False


def test_weak_plate_metal_is_refused_with_the_leg_it_needs(example):
    from hrma.analysis.part_plate_joint import size_edge_weld
    _plan, _m, parts = example
    plate, dome = (copy.deepcopy(parts[i]) for i in ('L01', 'L02'))
    dome['safety']['yield_strength_MPa'] = 60.0
    weld, check, missing = size_edge_weld(plate, dome, 50.0)
    assert weld is None and check['L01_edge_joint']['ok'] is False
    assert missing['id'] == 'L01-weld' and 'mm' in missing['reason']
    assert missing['reason_code'] == 'fit_failed'


def test_unequal_legs_only_when_equal_legs_do_not_fit():
    from hrma.analysis import part_plate_joint as pj
    pairs = list(pj._legs(60.0, 5.3, 14.5))
    equal = [q for q in pairs if q[0] == q[1]]
    assert pairs[:5] == [(3.0, 3.0), (3.5, 3.5), (4.0, 4.0), (4.5, 4.5),
                         (5.0, 5.0)]
    uneven = pairs[5:len(pairs) - len(equal) + 5]
    assert uneven and all(a <= 5.3 and b <= 14.5 and max(a, b) <= 3 * min(
        a, b) for a, b in uneven)
    areas = [a * b for a, b in uneven]
    assert areas == sorted(areas)


# --- Kenar koşulu: kaynak momenti taşımaz ----------------------------------
def _finite_difference_factor(beta, nu, plug, n=4000):
    """İkinci yol: ``D (1/r (r phi)')' = Q(r)`` sonlu farkla, iki kenar da
    momentsiz; döner ``k = 6 max(|M_r|, |M_t|)``."""
    import numpy as np
    from scipy.sparse import lil_matrix
    from scipy.sparse.linalg import spsolve
    r = np.linspace(beta, 1.0, n + 1)
    h = r[1] - r[0]
    q = (r ** 2 - (0.0 if plug else beta ** 2)) / (2.0 * r)
    m, y = lil_matrix((n + 1, n + 1)), np.zeros(n + 1)
    for i in range(1, n):
        m[i, i - 1] = 1 / h ** 2 - 1 / (2 * h * r[i])
        m[i, i] = -2 / h ** 2 - 1 / r[i] ** 2
        m[i, i + 1] = 1 / h ** 2 + 1 / (2 * h * r[i])
        y[i] = q[i]
    m[0, 0], m[0, 1], m[0, 2] = -1.5 / h + nu / r[0], 2 / h, -0.5 / h
    m[n, n], m[n, n - 1], m[n, n - 2] = 1.5 / h + nu, -2 / h, 0.5 / h
    phi = spsolve(m.tocsr(), y)
    d = np.gradient(phi, h, edge_order=2)
    return 6.0 * max(np.abs(d + nu * phi / r).max(),
                     np.abs(nu * d + phi / r).max())


@pytest.mark.parametrize('plug', [False, True])
@pytest.mark.parametrize('beta', [0.05, 0.1, 0.3, 0.5])
def test_free_edge_coefficient_against_finite_differences(beta, plug):
    from hrma.analysis.part_injector_plate import annular_plate_coefficient
    k = annular_plate_coefficient(beta, 0.3, plug=plug,
                                  edge='simply_supported')
    assert k == pytest.approx(_finite_difference_factor(beta, 0.3, plug),
                              rel=2e-3)


def test_free_edge_limits():
    from hrma.analysis.part_injector_plate import (
        annular_plate_coefficient as k, annular_plate_profile)
    # Roark 11.2/10a: 3 (3 + nu)/8; küçük delikte eğilmenin iki katı.
    assert k(0.0, 0.3, edge='simply_supported') == pytest.approx(1.2375)
    assert k(1e-3, 0.3, edge='simply_supported') == pytest.approx(
        2 * 1.2375, rel=1e-3)
    assert k(0.0, 0.3) == 0.75
    solid = annular_plate_profile(0.0, 0.3, edge='simply_supported')
    assert solid[0][1] == pytest.approx(1.2375)
    assert solid[-1][1] == pytest.approx(0.75 * (1 - 0.3))
    with pytest.raises(ValueError):
        k(0.0, 0.3, edge='glued')


def test_example_plate_holds_with_an_edge_that_can_rotate(example):
    """Yayımlanan emniyet elle: K, delik kuşağında verime bölünür, merkez
    ağzının kenarında bölünmez."""
    from hrma.analysis.part_injector_plate import (annular_plate_profile,
                                                   published_plate)
    from hrma.export.assembly_full import _head_takes_jacket_material
    _plan, _m, parts = example
    # Çizilen plaka ile yayım bloğu aynı hesaptır.
    rep = published_plate(_head_takes_jacket_material(json.loads(
        _response('example'))), 'liquid')
    assert rep['plate_thickness_mm'] == parts['L01']['dims'][
        'thickness_mm']['value']
    assert rep['edge_condition'] == 'simply_supported'
    assert '10a' in rep['model'] and 'clamped' not in rep['model']
    R = rep['plate_diameter_mm'] / 2.0
    rings = rep['hole_pattern']['rings']
    inner = min(h['ring_r_mm'] for h in rings)
    beta = rep['centre_opening_mm'] / rep['plate_diameter_mm']
    from hrma.data.materials_db import get_material
    nu = get_material(rep['material_key'])['poisson_ratio']
    profile = annular_plate_profile(beta, nu, edge='simply_supported')
    edge = max(k for _x, k in profile)
    # Kuşak en içteki halkadan geniş; onun içinde kalan dolu metal ağızdadır.
    belt = max(k for x, k in profile if x * R >= 0.6 * inner)
    eta = rep['ligament_efficiency']
    solid = rep['plate_thickness_mm'] - rep['fuel_gallery_layer_mm']
    for case in rep['load_cases'].values():
        q = case['delta_P_bar'] / 10.0
        low = max(edge, max(k for x, k in profile
                            if x * R >= inner) / eta)
        high = max(edge, belt / eta)
        sf = case['yield_strength_MPa'] * solid ** 2 / (q * R ** 2)
        assert sf / high * 0.999 <= case['safety_factor'] <= sf / low * 1.001
        assert case['safety_factor'] >= case['target_safety_factor']


def test_hybrid_plate_rim_is_not_counted_as_clamped_either():
    """Hibritte plaka yuvada kubbe flanşıyla sıkılır; kenar momentini taşıdığı
    gösterilmedi, bu yüzden kenarı dönebilen plaka olarak boyutlanır."""
    from tests.test_cad_plan_v2 import _Yanitlar
    r = _Yanitlar()['hybrid']
    rep = (r.get('injector') or r['motor']['injector_design'])[
        'plate_structural'] if 'plate_structural' in (
            r.get('injector') or {}) else r['motor']['injector_design'][
                'plate_structural']
    assert rep['edge_condition'] == 'simply_supported' and '10a' in rep['model']
    assert rep['meets_target'] is True and 'simply_supported_edge' not in rep


def test_weld_size_carries_a_known_source_on_screen(example):
    """Parça listesi kaynağı bir harfle gösterir; tanınmayan tür '?' olurdu."""
    from hrma.export.bom_export import source_tag
    _plan, _m, parts = example
    dims = parts['L01-weld']['dims']
    assert dims and all(source_tag(d['source']) == 'H' for d in dims.values())
