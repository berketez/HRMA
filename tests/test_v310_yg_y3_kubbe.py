"""İtki gövdesinin (L13) altında kafanın yerel gerilmesi (V310/Y3, T28-B03).

Kapalı biçim (``dome_ring_load``) ürünün kendi eksenel simetrik Q4 çözücüsüyle
(``hrma.fea.structural_axisym``) kıyaslanır: ağ, rijitlik ve gerilme geri
kazanımı onundur; ayak yükü burada düğüm kuvveti olarak eklenir. Beklentiler
elle kurulur (denge, von Mises norm eşitsizliği), bugünkü çıktıdan değil.
"""

import functools
import json
import math
import os

import numpy as np
import pytest

from hrma.analysis import dome_ring_load as drl
from hrma.analysis.part_manifold import head_stress_per_pa

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOL = 0.20      # iş emrinin ölçütü


def _fea(a, t, E, nu, N, r0, w, p=0.0, x_flange=None, skirt=0.0, div=8,
         layers=8):
    """2:1 kubbe [mm, N, MPa]; döner (en büyük P_L+P_b, uygulanan kuvvet).

    ``x_flange``: kubbenin dış yüzü bu x'ten kenara kadar tutuludur (rijit
    flanş). Verilmezse kubbe aynı etli 3a boyunda silindire bağlanır."""
    from scipy.sparse.linalg import spsolve
    from hrma.fea import structural_axisym as sa
    from hrma.fea.mesh_axisym import build_wall_mesh
    b, r_in = a / 2.0, 0.05 * a
    skirt = skirt if x_flange is not None else skirt + 3.0 * a
    f = np.linspace(math.acos(r_in / a), 0.0, 900)
    c = np.column_stack([-skirt - b * np.sin(f), a * np.cos(f)])
    if skirt > 0.0:
        x = np.linspace(-skirt, 0.0, max(3, int(skirt / 0.5)))[1:]
        c = np.vstack([c, np.column_stack([x, np.full(len(x), a)])])
    boy = np.linalg.norm(np.diff(c, axis=0), axis=1).sum()
    m = build_wall_mesh(c, t, int(boy * div / t), layers,
                        outer_curvature_floor=0.0, inner_kink_tol_rad=0.0)
    D = sa.elasticity_matrix(E, nu)
    K, cache = sa._assemble_stiffness(m, D)
    F = np.zeros(2 * m.n_nodes)
    sa._add_edge_pressure(F, m.nodes, m.inner_edges, p, 1.0)
    tip = m.node_index_grid[0]          # eksik tepe: kapalı uç çekmesi
    F[2 * tip] -= p * math.pi * r_in ** 2 / len(tip)
    ed = m.outer_edges
    r1, r2 = m.nodes[ed[:, 0]][:, 1], m.nodes[ed[:, 1]][:, 1]
    lo = np.maximum(np.minimum(r1, r2), r0 - w / 2.0)
    hi = np.minimum(np.maximum(r1, r2), r0 + w / 2.0)
    pay = np.where((hi > lo) & (r2 > r1), hi - lo, 0.0)
    mid = 0.5 * (lo + hi)
    kuvvet = N / (2.0 * math.pi * r0 * w) * 2.0 * math.pi * mid * pay
    u = np.where(pay > 0.0, (mid - r1) / np.where(r2 > r1, r2 - r1, 1.0), 0.0)
    np.add.at(F, 2 * ed[:, 0], kuvvet * (1.0 - u))
    np.add.at(F, 2 * ed[:, 1], kuvvet * u)
    sabit = np.zeros(2 * m.n_nodes, bool)
    uc = m.node_index_grid[-1]
    sabit[2 * uc] = sabit[2 * uc + 1] = True
    if x_flange is not None:
        o = m.outer_nodes[m.nodes[m.outer_nodes][:, 0] >= x_flange]
        sabit[2 * o] = sabit[2 * o + 1] = True
    U = np.zeros(2 * m.n_nodes)
    g = ~sabit
    U[g] = spsolve(K[g][:, g].tocsc(), F[g])
    _sg, sn, _h = sa._recover_stresses(m, D, cache, U)
    _pm, pb, ok = sa.scl_lineerlestirme(m, sn)
    assert ok['gecerli']
    G = m.node_index_grid
    r_out, x_mid = m.nodes[G[:, -1]][:, 1], m.nodes[G[:, 0]][:, 0]
    yakin = (np.abs(r_out - r0) < 3.0 * math.sqrt(2.0 * a * t)) & (
        r_out > 0.3 * r0) & (x_mid < (-skirt if x_flange is None
                                      else x_flange))
    return float(np.nanmax(np.where(yakin, pb, np.nan))), float(kuvvet.sum())


@functools.lru_cache(maxsize=None)
def _example(gimbal=None):
    from hrma.app import app
    from hrma.export.assembly_full import size_full_motor
    path = os.path.join(ROOT, 'examples', 'Example Liquid LOX-RP1 25kN.hrma')
    with open(path, encoding='utf-8') as f:
        fields = {k: v for k, v in json.load(f)['inputs']['fields'].items()
                  if v not in ('', None)}
    r = app.test_client().post('/calculate_liquid', json=fields)
    assert r.status_code == 200
    y = r.get_json()
    return y, size_full_motor(y, 'liquid', mount=None if gimbal is None
                              else {'gimbal_range': gimbal})


def _numbers(plan):
    from hrma.data.materials_db import get_material
    P = {p['id']: p for p in plan['parts']}
    k, m = P['L02'], plan['checks']['mount']
    r = P['L13-stub']['bbox_mm']['r_mm']
    mat = get_material(k['material']['key'])
    return {'a': k['dims']['inner_diameter_mm']['value'] / 2.0,
            't': k['dims']['thickness_mm']['value'],
            'E': mat['elastic_modulus'] / 1e6, 'nu': mat['poisson_ratio'],
            'N': m['axial_n'], 'r0': sum(r) / 2.0, 'w': r[1] - r[0],
            'p': k['safety']['load_cases']['steady']['pressure_bar'] / 10.0,
            'xf': P['L12-dome']['bbox_mm']['x_mm'][0],
            'sy': mat['yield_strength'] / 1e6, 'check': m[
                'seat_head_bending'], 'mount': m, 'parts': P}


# --- 1) Kapalı biçim ⟷ FEA -------------------------------------------------
@pytest.mark.parametrize('a, t, r0, w', [
    (55.84, 2.0, 49.0, 1.0),        # 10 kN, 30 bar motorun kubbesi
    (175.7, 8.0, 154.5, 1.0),       # 100 kN, 30 bar (Inconel 625)
    (130.0, 4.0, 60.0, 2.0)])
def test_ring_load_stress_matches_the_axisymmetric_fea(a, t, r0, w):
    N, nu = 1.0e4, 0.29
    fea, applied = _fea(a, t, 2.0e5, nu, N, r0, w)
    assert applied == pytest.approx(N, rel=1e-3)
    k = drl.dome_foot_stress(a, t, nu, N, r0, w)['stress_mpa']
    assert fea <= k <= (1.0 + TOL) * fea


def test_example_engine_dome_against_the_fea():
    q = _numbers(_example()[1])
    c = q['check']
    assert c['model'] == 'shell_edge_solution' and c['ok'] is True
    alone, _n = _fea(q['a'], q['t'], q['E'], q['nu'], q['N'], q['r0'], q['w'])
    both, _n = _fea(q['a'], q['t'], q['E'], q['nu'], q['N'], q['r0'], q['w'],
                    q['p'])
    assert c['foot_stress_mpa'] == pytest.approx(alone, rel=TOL)
    assert c['stress_mpa'] == pytest.approx(both, rel=TOL)
    # Kubbe flanşı rijit alınınca gerçek yapı daha az zorlanır: hüküm
    # güvenli yanda.
    stiff, _n = _fea(q['a'], q['t'], q['E'], q['nu'], q['N'], q['r0'],
                     q['w'], q['p'], x_flange=q['xf'])
    assert c['stress_mpa'] >= stiff
    # Emniyet = akma / (ayak + UG-32(d) basınç gerilmesi); elle.
    ug32 = q['p'] * head_stress_per_pa(2.0 * q['a'], q['t'])
    assert c['pressure_stress_mpa'] == pytest.approx(ug32, rel=1e-9)
    assert c['safety_factor'] == pytest.approx(
        q['sy'] / (c['foot_stress_mpa'] + ug32), rel=1e-9)
    assert q['mount']['structural_safety_factors'][
        'head_under_stub'] == c['safety_factor']


# --- 2) Çözümün kendi şartları ----------------------------------------------
def test_edge_solution_is_continuous_and_carries_the_axial_load():
    """Halkada moment sürekli; uzakta dışta zar kuvveti N/(2 pi r sin phi),
    içte sıfır (eksenel denge, elle)."""
    a, t, nu, r0 = 300.0, 1.0, 0.3, 200.0
    s, mf, _mt, b, _z, bilgi = drl._ring_solution(a, t, nu, r0, 0.0)
    g = drl._meridian(a, t)
    i = int(np.argmin(np.abs(s)))
    assert b[i - 1] == pytest.approx(b[i + 1], rel=0.02)
    assert b[i] < 0.0           # yüklenen (dış) yüz basmada, kirişteki gibi
    L = bilgi['decay_length_mm']
    j = int(np.argmin(np.abs(s - 5.0 * L)))
    assert mf[j] * t == pytest.approx(
        -1.0 / (2.0 * math.pi * g['r'][j] * g['sin'][j]), rel=0.05)
    assert abs(mf[int(np.argmin(np.abs(s + 5.0 * L)))]) < 0.05 * abs(mf[j])


def test_smeared_load_never_exceeds_the_line_load():
    line = drl.dome_foot_stress(66.5, 2.5, 0.29, 1e4, 55.0, 0.0)
    wide = drl.dome_foot_stress(66.5, 2.5, 0.29, 1e4, 55.0, 3.0)
    assert wide['stress_mpa'] < line['stress_mpa']


def test_moment_and_side_force_only_lower_the_safety_factor():
    fixed = _numbers(_example()[1])
    tilted = _numbers(_example(6.0)[1])
    assert tilted['mount']['root_moment_n_mm'] > 0.0
    assert tilted['check']['safety_factor'] < fixed['check']['safety_factor']


# --- 3) Hüküm ---------------------------------------------------------------
def _dome(t, p_bar, d=131.0):
    s = p_bar / 10.0 * head_stress_per_pa(d, t)
    return {'id': 'L02', 'dims': {'thickness_mm': {'value': t},
                                  'inner_diameter_mm': {'value': d}},
            'safety': {'load_cases': {'steady': {
                'pressure_bar': p_bar, 'stress_MPa': s}}}}


DESIGN = {'axial_n': 27820.0, 'lateral_n': 0.0, 'root_moment_n_mm': 0.0,
          'stub_wall_mm': 1.0}


def test_weak_dome_fails_and_the_proposed_thickness_holds():
    c = drl.head_foot_check(_dome(2.5, 61.0), None, DESIGN, 54.0, 500.0,
                            0.29, 2.5)
    assert c['ok'] is False and c['drawn_dome_thickness_mm'] == 2.5
    t = c['required_dome_thickness_mm']
    assert t > 2.5
    assert drl.head_foot_check(_dome(t, 61.0), None, DESIGN, 54.0, 500.0,
                               0.29, 2.5)['ok'] is True
    # Önerilen eti FEA da taşıtır.
    fea, _n = _fea(65.5, t, 2.0e5, 0.29, DESIGN['axial_n'], 54.0, 1.0, 6.1)
    assert 500.0 / fea >= 2.5


def test_stub_near_the_apex_is_named_not_guessed():
    c = drl.head_foot_check(_dome(6.0, 20.0, 60.0), None, DESIGN, 8.0, 500.0,
                            0.29, 2.5)
    assert c['ok'] is None and 'apex' in c['reason']


def test_flat_closure_foot_load_by_hand():
    """Basit mesnetli dolu plaka, r0 yarıçaplı halka yükü (Timoshenko;
    merkez momenti elle): M = W/4pi [(1+nu) ln(a/r0)
    + (1-nu)(a² - r0²)/(2a²)]."""
    W, a, r0, t, nu = 55632.6, 115.0, 35.5, 15.5, 0.29
    M = W / (4.0 * math.pi) * ((1.0 + nu) * math.log(a / r0) + (1.0 - nu) * (
        a * a - r0 * r0) / (2.0 * a * a))
    # Dış kenarı mesnette biten plaka: çıkma yok.
    assert drl.flat_foot_stress(a, a, t, nu, W, r0) == pytest.approx(
        6.0 * M / t ** 2, rel=0.01)


# --- 4) Kubbe taşımıyorsa gövde flanşa geçer --------------------------------
@functools.lru_cache(maxsize=None)
def _aluminium_plan():
    from hrma.app import app
    from hrma.export.assembly_full import size_full_motor
    r = app.test_client().post('/calculate_liquid', json=dict(
        motor_name='E', fuel_type='rp1', oxidizer_type='lox', thrust=25e3,
        chamber_pressure=50, feed_pressure=75, mixture_ratio=2.3,
        nozzle_expansion_ratio=8, burn_time=10, max_burn_duration=60,
        combustion_efficiency=97, contraction_ratio=4,
        characteristic_length=1.1, safety_factor=2.5,
        injector_type='impinging', engine_cycle='gas_generator',
        cooling_type='film_cooling', film_cooling_percent=8,
        chamber_material='inconel_718',
        injector_plate_material='aluminum_6061',
        injector_material='aluminum_6061'))
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    return size_full_motor(r.get_json(), 'liquid')


def test_stub_moves_to_the_flange_when_the_dome_cannot_carry_it():
    from shapely.geometry import Polygon
    plan = _aluminium_plan()
    m, P = plan['checks']['mount'], {p['id']: p for p in plan['parts']}
    weak = m['seat_head_bending']
    assert weak['ok'] is False
    assert weak['required_dome_thickness_mm'] > weak[
        'drawn_dome_thickness_mm']
    assert m['seat_part'] == 'L12-dome' and m['ok'] is True
    assert m['seat_flange_bending']['ok'] is True
    assert m['seat_flange_bending']['safety_factor'] >= 2.5
    stub, dome, fl = (Polygon(P[i]['geometry']['profile_rz_mm']).buffer(0)
                      for i in ('L13-stub', 'L02', 'L12-dome'))
    assert stub.intersection(dome).area < 1e-6
    assert stub.intersection(fl).area < 1e-6
    # Gövde flanşın ön yüzüne değer, neden kartta yazar.
    assert P['L13-stub']['bbox_mm']['x_mm'][1] == pytest.approx(
        P['L12-dome']['bbox_mm']['x_mm'][0], abs=1e-9)
    assert 'safety factor' in P['L13-stub']['declared'][0]
