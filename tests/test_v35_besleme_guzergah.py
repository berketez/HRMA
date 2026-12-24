"""V35 BESLEME — güzergâh (feed_route) ve motor kütle özellikleri.

Ölçütler: ``docs/scofield/raw/OH/V35/besleme/olcutler.md`` (R-1 .. R-4,
K-1, K-2).
"""

import ast
import math
from pathlib import Path

import numpy as np
import pytest

from hrma.analysis import engine_mass_properties as em
from hrma.analysis import feed_route as fr
from hrma.data.materials_db import get_material
from hrma.export.motor_assembly import part_volume_mm3, profile_volume_mm3

ZARF = [(0.0, 0.10), (0.35, 0.10), (0.45, 0.04), (0.80, 0.18)]
MOTOR = (Path(__file__).resolve().parents[1] / 'hrma' / 'engines'
         / 'liquid_rocket_engine.py')


def _uclar(role='injector_head', d_o=0.03, **ek):
    girdi = dict(role=role, outer_diameter_m=d_o, engine_length_m=0.8,
                 head_x_m=0.0, head_outer_radius_m=0.10, exit_x_m=0.8,
                 exit_outer_radius_m=0.18)
    girdi.update(ek)
    return fr.assumed_endpoints(**girdi)


def _hat(role='injector_head', d_o=0.03, boy=2.5, **ek):
    u = _uclar(role, d_o)
    return fr.loop_route(start_m=u['start_m'], end_m=u['end_m'],
                         outer_diameter_m=d_o, target_length_m=boy, **ek)


def _motor_sabiti(ad):
    """Motor sabitini modülü yüklemeden kaynağından okur."""
    for d in ast.parse(MOTOR.read_text(encoding='utf-8')).body:
        if (isinstance(d, ast.Assign)
                and getattr(d.targets[0], 'id', None) == ad):
            return ast.literal_eval(d.value)
    raise AssertionError(ad)


# --- güzergâh -------------------------------------------------------------
@pytest.mark.parametrize('role', ['injector_head', 'coolant_manifold'])
@pytest.mark.parametrize('d_o', [0.0275, 0.06, 0.12])
def test_r1_length_elbows_and_ends_are_exact(role, d_o):
    u = _uclar(role, d_o)
    r = _hat(role, d_o)
    assert r['status'] == 'computed', r.get('reason')
    assert r['length_m'] == pytest.approx(2.5, abs=1e-9)
    assert r['elbow_count'] == 4
    assert np.allclose(r['segments'][0]['start_m'], u['start_m'], atol=1e-9)
    assert np.allclose(r['segments'][-1]['end_m'], u['end_m'], atol=1e-9)
    bukum = [s for s in r['segments'] if s['kind'] == 'bend']
    for s in bukum:
        assert s['radius_m'] == pytest.approx(1.5 * d_o)
        assert s['angle_rad'] == pytest.approx(math.pi / 2)
    # Teğet süreklilik: her parça bir öncekinin bittiği yerden, aynı yönde.
    for a, b in zip(r['segments'][:-1], r['segments'][1:]):
        assert np.allclose(a['end_m'], b['start_m'], atol=1e-12)
        assert np.allclose(a.get('end_direction', a['direction']),
                           b['direction'], atol=1e-12)


def test_r2_length_by_sampling_the_curve():
    r = _hat('coolant_manifold')
    p = np.array([fr.point_at_station(r, s)
                  for s in np.linspace(0, r['length_m'], 4001)])
    assert np.linalg.norm(np.diff(p, axis=0), axis=1).sum() == pytest.approx(
        2.5, rel=1e-4)


def test_r3_engine_constants_are_met():
    # Motorun basınç bütçesi ile güzergâh aynı boyu ve dirsek sayısını
    # anlatmalı; sayılar motor kaynağından okunur.
    boy = _motor_sabiti('FEED_LINE_LENGTH_DEFAULT_M')
    adet = _motor_sabiti('FEED_ELBOW_COUNT')
    r = _hat(boy=boy, elbow_count=adet)
    assert r['length_m'] == pytest.approx(boy, abs=1e-9)
    assert r['elbow_count'] == adet == fr.ROUTE_ELBOW_COUNT


def test_r4_clearance_is_measured_not_assumed():
    r = _hat('coolant_manifold', envelope_xr_m=ZARF)
    c = r['checks']['clearance']
    assert c['status'] == 'clear'
    # Elle: hattın son koşusu lüle çıkış yarıçapının 1,5·D_o dışında.
    assert c['min_centreline_distance_m'] == pytest.approx(1.5 * 0.03,
                                                           rel=1e-6)
    # Aynı hat, kamaranın içinden geçen ilmekle: ihlal adıyla.
    icten = _hat('coolant_manifold', envelope_xr_m=ZARF,
                 loop_direction=[0.0, -1.0, 0.0])
    c = icten['checks']['clearance']
    assert c['status'] == 'violated'
    assert c['min_centreline_distance_m'] < 0.0
    assert _hat()['checks']['clearance']['status'] == 'not_evaluated'


def test_attached_end_is_excluded_by_name():
    c = _hat(envelope_xr_m=ZARF)['checks']['clearance']
    assert c['excluded_ends'] == ['downstream']
    assert c['status'] == 'clear'


def test_large_bore_does_not_fit_the_declared_length():
    # 0,36 m dış çaplı hatta dört uzun yarıçaplı dirseğin yayı tek başına
    # 4·(π/2)·1,5·D = 3,39 m'dir: 2,5 m'ye sığmaz.
    r = _hat(d_o=0.36)
    assert r['status'] == 'not_computed'
    assert r['required_length_m'] > 4 * math.pi / 2 * 1.5 * 0.36
    # Bildirilen boy gerçek sınırdır.
    assert _hat(d_o=0.36, boy=r['required_length_m'] * 1.0001)[
        'status'] == 'computed'
    assert _hat(d_o=0.36, boy=r['required_length_m'] * 0.999)[
        'status'] == 'not_computed'


def test_ends_too_close_along_the_axis():
    r = fr.loop_route(start_m=[0, 1, 0], end_m=[0.01, 1, 0],
                      outer_diameter_m=0.1, target_length_m=2.5)
    assert r['status'] == 'not_computed' and 'apart along' in r['reason']


def test_refusals_and_declarations():
    r = fr.loop_route(start_m=[0, 1, 0], outer_diameter_m=0.1)
    assert r['missing_inputs'] == ['end_m', 'target_length_m']
    assert _hat(elbow_count=3)['status'] == 'not_computed'
    r = _hat()
    varsayim = {d['rule'] for d in r['declared'] if d['kind'] == 'assumed'}
    assert varsayim == {'axial_leg_split', 'main_valve_station_fraction',
                        'loop_direction'}
    # Kullanıcı yön ve yarıçap verince o varsayımlar listeden düşer.
    r = _hat(loop_direction=[0, 1.0, 0], bend_radius_m=0.04)
    assert {d['rule'] for d in r['declared']} == {
        'axial_leg_split', 'main_valve_station_fraction'}
    assert r['main_valve']['s_m'] == pytest.approx(0.75)
    with pytest.raises(ValueError, match='perpendicular'):
        _hat(loop_direction=[1.0, 1.0, 0.0])


def test_corners_that_cannot_hold_the_bend_are_refused():
    with pytest.raises(ValueError, match='does not fit'):
        fr.route_from_corners([[0, 0, 0], [0.1, 0, 0], [0.1, 0.1, 0]], 0.2)
    with pytest.raises(ValueError, match='collinear'):
        fr.route_from_corners([[0, 0, 0], [1, 0, 0], [2, 0, 0]], 0.1)


def test_signature_follows_the_geometry():
    assert _hat()['route_signature'] == _hat()['route_signature']
    assert _hat()['route_signature'] != _hat(boy=2.6)['route_signature']


def test_discretisation_keeps_stations_and_length():
    r = _hat('coolant_manifold')
    ag = fr.discretize_route(r, max_element_m=0.05, bend_elements=6,
                             stations_m=[0.777])
    assert np.min(np.abs(ag['s_m'] - 0.777)) < 1e-12
    assert ag['s_m'][-1] == pytest.approx(2.5, abs=1e-9)
    assert ag['element_kind'].count('bend') == 24
    assert np.all(np.diff(ag['s_m']) > 0)


# --- kütle özellikleri ----------------------------------------------------
def test_k1_cylindrical_shell():
    ro, ri, boy, rho = 0.12, 0.10, 0.7, 8000.0
    x0 = 0.3
    q = em.revolved_body_properties(
        [[x0, ri], [x0 + boy, ri], [x0 + boy, ro], [x0, ro]], rho)
    m = rho * math.pi * (ro ** 2 - ri ** 2) * boy
    assert q['mass_kg'] == pytest.approx(m, rel=1e-9)
    assert q['cg_x_m'] == pytest.approx(x0 + boy / 2, rel=1e-9)
    assert q['i_axial_kg_m2'] == pytest.approx(
        m * (ro ** 2 + ri ** 2) / 2, rel=1e-9)
    assert q['i_transverse_origin_kg_m2'] == pytest.approx(
        m * ((ro ** 2 + ri ** 2) / 4 + boy ** 2 / 12
             + (x0 + boy / 2) ** 2), rel=1e-9)


def test_k1_solid_cone():
    # Tepesi x = 0'da, tabanı x = h'de dolu koni.
    r, h, rho = 0.2, 0.5, 2700.0
    q = em.revolved_body_properties([[0, 0], [h, 0], [h, r]], rho)
    m = rho * math.pi * r ** 2 * h / 3
    assert q['mass_kg'] == pytest.approx(m, rel=1e-9)
    assert q['cg_x_m'] == pytest.approx(0.75 * h, rel=1e-9)
    assert q['i_axial_kg_m2'] == pytest.approx(0.3 * m * r ** 2, rel=1e-9)
    assert q['i_transverse_origin_kg_m2'] == pytest.approx(
        m * (3 / 20 * r ** 2 + 3 / 5 * h ** 2), rel=1e-9)


def test_k2_volume_matches_the_cad_plan():
    rng = np.random.default_rng(3)
    prof = [[0, 50], [120, 50 + rng.uniform(0, 5)], [200, 30], [260, 90],
            [260, 96], [200, 36], [120, 60], [0, 58]]
    v = em.revolved_body_properties(np.array(prof) * 1e-3, 1.0)['volume_m3']
    assert v * 1e9 == pytest.approx(profile_volume_mm3(prof), rel=1e-12)
    # Dolaşım yönü sonucu değiştirmez.
    ters = em.revolved_body_properties(np.array(prof[::-1]) * 1e-3, 1.0)
    assert ters['volume_m3'] == pytest.approx(v, rel=1e-14)


def _parca(pid, profil, malzeme, role='case', **geo):
    return {'id': pid, 'role': role,
            'material': None if malzeme is None else {'key': malzeme},
            'geometry': {'kind': 'revolve', 'profile_axes': ['x', 'r'],
                         'profile_rz_mm': profil, **geo}}


BORU = [[0, 100], [500, 100], [500, 105], [0, 105]]
PLAKA = [[-20, 0], [0, 0], [0, 100], [-20, 100]]


def test_plan_totals_and_pivot_inertia():
    delik = [{'n': 12, 'd_mm': 6.0, 'ring_r_mm': 60.0}]
    plaka = _parca('plate', PLAKA, 'aluminum_6061', holes=delik)
    plan = {'parts': [_parca('case', BORU, 'ss_304'), plaka],
            'not_modelled': [{'id': 'L05'}]}
    r = em.engine_mass_properties(plan, pivot_x_mm=-150.0)
    # Hacim planın kendi (delikleri düşen) yolundan: ikinci yol.
    m1 = get_material('ss_304')['density'] * profile_volume_mm3(BORU) * 1e-9
    m2 = (get_material('aluminum_6061')['density']
          * part_volume_mm3(plaka) * 1e-9)
    assert r['mass_kg'] == pytest.approx(m1 + m2, rel=1e-12)
    x_cg = (m1 * 250 + m2 * -10) / (m1 + m2)
    assert r['cg_x_mm'] == pytest.approx(x_cg, rel=1e-12)
    # Paralel eksen: pivot ataleti = I_cg + m·d².
    assert r['i_pivot_kg_m2'] == pytest.approx(
        r['i_transverse_cg_kg_m2']
        + r['mass_kg'] * ((x_cg + 150) * 1e-3) ** 2, rel=1e-12)
    # Elle: ince halka boru + delikli disk.
    i_boru = m1 * ((0.105 ** 2 + 0.1 ** 2) / 4 + 0.5 ** 2 / 12
                   + 0.40 ** 2)
    rho = get_material('aluminum_6061')['density']
    m_d = rho * math.pi * 0.1 ** 2 * 0.02
    m_h = 12 * rho * math.pi * 0.003 ** 2 * 0.02
    i_plaka = (m_d * (0.1 ** 2 / 4 + 0.02 ** 2 / 12 + 0.14 ** 2)
               - m_h * (0.003 ** 2 / 4 + 0.06 ** 2 / 2 + 0.02 ** 2 / 12
                        + 0.14 ** 2))
    assert r['i_pivot_kg_m2'] == pytest.approx(i_boru + i_plaka, rel=1e-9)
    assert r['coverage']['not_drawn'] == ['L05']
    assert r['mass_is_lower_bound'] is True


def test_exclusions_are_listed():
    plan = {'parts': [
        _parca('case', BORU, 'ss_304'),
        _parca('grain', BORU, 'ss_304', role='propellant'),
        _parca('ghost', BORU, None),
        {'id': 'channels', 'role': 'jacket', 'material': {'key': 'ss_304'},
         'geometry': {'kind': 'channel_array'}}]}
    r = em.engine_mass_properties(plan)
    assert [q['part'] for q in r['coverage']['included']] == ['case']
    assert [q['part'] for q in r['coverage']['excluded']] == [
        'grain', 'ghost', 'channels']
    assert r['i_pivot_kg_m2'] is None
    assert 'pivot_x_mm' in r['i_pivot_reason']


def test_point_masses_are_added_and_marked():
    plan = {'parts': [_parca('case', BORU, 'ss_304')]}
    a = em.engine_mass_properties(plan, pivot_x_mm=0.0)
    b = em.engine_mass_properties(plan, pivot_x_mm=0.0, point_masses=[
        {'name': 'turbopump', 'mass_kg': 20.0, 'x_mm': 300.0,
         'r_mm': 150.0}])
    assert b['mass_kg'] - a['mass_kg'] == pytest.approx(20.0)
    assert b['i_pivot_kg_m2'] - a['i_pivot_kg_m2'] == pytest.approx(
        20.0 * (0.3 ** 2 + 0.15 ** 2), rel=1e-9)
    assert b['coverage']['included'][-1]['user_supplied'] is True


def test_empty_plan_is_refused():
    assert em.engine_mass_properties()['missing_inputs'] == ['plan']
    assert em.engine_mass_properties({'parts': []})[
        'status'] == 'not_computed'
    r = em.engine_mass_properties({'parts': [_parca('x', BORU, None)]})
    assert r['status'] == 'not_computed'
    assert r['coverage']['excluded'][0]['part'] == 'x'
    with pytest.raises(ValueError, match='no area'):
        em.revolved_section_integrals([[0, 1], [1, 1], [2, 1]])
