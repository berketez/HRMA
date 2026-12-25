"""V308 PARÇA-ISIL bekçileri — geçici iletim, astar kalınlığı, boğaz eki,
ablatif astar. Beklenen değerler kapalı biçim ya da elle hesaptır."""
import math

import numpy as np
import pytest
from scipy.special import erfc

from hrma.analysis import part_ablative as A
from hrma.analysis import part_insulation as I
from hrma.analysis import part_throat_insert as T
from hrma.utils.numeric_compat import trapezoid
from tests.test_v308_parca_isil_veri import (ABLATIVE_12BAR, ABLATIVE_50BAR,
                                             HYBRID, LIQUID, SOLID)


def by_id(result, base):
    return [p for p in result['parts'] if p['id'].split('-')[0] == base]


@pytest.fixture(scope='module')
def solid_insert():
    return T.size_parts(SOLID, 'solid')


@pytest.fixture(scope='module')
def hybrid_insert():
    return T.size_parts(HYBRID, 'hybrid')


def _neighbours(body, kind, insert):
    from hrma.export.motor_assembly import build_plan
    return build_plan(body, kind)['parts'] + insert['parts']


@pytest.fixture(scope='module')
def solid_insulation(solid_insert):
    return I.size_parts(SOLID, 'solid', _neighbours(SOLID, 'solid',
                                                    solid_insert))


@pytest.fixture(scope='module')
def hybrid_insulation(hybrid_insert):
    return I.size_parts(HYBRID, 'hybrid', _neighbours(HYBRID, 'hybrid',
                                                      hybrid_insert))


# --- K4-K6: çözücü ------------------------------------------------------------
def test_solver_against_semi_infinite_convection():
    """Incropera 6. bs. Denk. 5.63 (yüzey, taşınım). Büyük yarıçap = düzlem;
    20 mm'lik levhanın arkası 2 s'de ısınmaz."""
    k, rho, cp, h, Tr, T0, t = 50.0, 7850.0, 460.0, 8000.0, 2500.0, 300.0, 2.0
    alpha = k / (rho * cp)
    run = I.layered_cylinder_transient(
        [{'thickness_m': 0.03, 'rho': rho, 'k': k, 'cp': cp}], 50.0, h, Tr,
        t, T0, cells=300, steps=2000)
    for i in (0, 20, 60):
        x = run['r_m'][i] - 50.0
        a = x / (2.0 * math.sqrt(alpha * t))
        b = h * math.sqrt(alpha * t) / k
        exact = erfc(a) - math.exp(h * x / k + b * b) * erfc(a + b)
        assert run['T_final_K'][i] - T0 == pytest.approx(
            exact * (Tr - T0), rel=0.01)


def test_solver_reduces_to_the_repository_planar_solver():
    from hrma.analysis.thermal_protection import ThermalProtectionAnalyzer
    from hrma.data.materials_db import get_material
    mat = get_material('steel')
    ref = ThermalProtectionAnalyzer().heat_sink_transient(
        h_gas_W_m2K=3000.0, T_recovery_K=1500.0, burn_time_s=5.0,
        wall_thickness_m=0.01, wall_material='steel', n_nodes=61)
    run = I.layered_cylinder_transient(
        [{'thickness_m': 0.01, 'rho': mat['density'],
          'k': mat['thermal_conductivity'], 'cp': mat['specific_heat']}],
        20.0, 3000.0, 1500.0, 5.0, 300.0)
    assert run['T_wall_final_K'] - 300 == pytest.approx(
        ref['T_inner_K'] - 300, rel=0.01)
    assert run['interface_max_K'][0] - 300 == pytest.approx(
        ref['T_outer_K'] - 300, rel=0.01)


def test_solver_conserves_energy_with_two_layers():
    run = I.layered_cylinder_transient(
        [T.insert_layer('graphite', 0.01, 'k_across'),
         {'thickness_m': 0.004, 'rho': 1400.0, 'k': 0.5, 'cp': 1500.0}],
        0.01, 12000.0, 3000.0, 4.0, 293.15)
    assert run['absorbed_J_m'] == pytest.approx(run['stored_J_m'], rel=1e-6)
    assert run['absorbed_J_m'] > 0.0


def test_solver_grid_is_converged():
    kw = dict(inner_radius_m=0.015, h_gas=11000.0, T_recovery=3265.0,
              burn_time_s=10.4, T_initial_K=293.15)
    layers = [T.insert_layer('graphite', 0.0167, 'k_across'),
              {'thickness_m': 0.0073, 'rho': 1.0, 'k': 1.6, 'cp': 5e6}]
    coarse = I.layered_cylinder_transient(layers, cells=40, steps=300, **kw)
    fine = I.layered_cylinder_transient(layers, cells=120, steps=2400, **kw)

    def peak(r):
        h = r['history']
        return np.max(h['layer_mean_K'][:, 0] - h['layer_outer_K'][:, 0])
    assert peak(coarse) == pytest.approx(peak(fine), rel=0.02)


# --- K3, K7: astar bileşenleri -------------------------------------------------
def _rise(fo):
    return 2.0 * sum((-1) ** n * math.erfc((2 * n + 1) / (2 * math.sqrt(fo)))
                     for n in range(50))


@pytest.mark.parametrize('material,alpha', [
    ('epdm', 0.30 / (1200.0 * 1500.0)),
    # NASA SP-8124 (1977) Tablo II, s. 17: 1730 kg/m³, 0,27 Btu/lb·°F = 1130
    # J/kg·K (3.1.0; eski 1400 ve 1500 kaynaksızdı).
    ('silica_phenolic', 0.5 / (1730.0 * 1130.0)),
    ('carbon_phenolic', 0.0125 * 0.09290304 / 3600.0)])
@pytest.mark.parametrize('t', [2.0, 30.0])
def test_conduction_allowance_keeps_one_percent(material, alpha, t):
    L = I.conduction_allowance_mm(material, t) / 1e3
    assert _rise(alpha * t / L ** 2) == pytest.approx(0.01, rel=1e-6)


def test_char_depth_hand_value():
    """t = 10 s, Q = 1000 Btu/ft²s: silika X = 0,031·10^0,68·e^−0,0904 =
    0,135554 inç = 3,44306 mm; grafit kumaş 0,036·4,78630·e^−0,0665 =
    0,161220 inç = 4,09498 mm."""
    q = 1000.0 * 11356.526682
    assert I.char_depth_mm('silica_phenolic', 10.0, q) == pytest.approx(
        3.44306, abs=2e-4)
    assert I.char_depth_mm('carbon_phenolic', 10.0, q) == pytest.approx(
        4.09498, abs=2e-4)
    assert I.char_depth_mm('epdm', 10.0, q) is None


def test_two_nasa_char_correlations_agree_on_the_chamber_wall():
    """SP-8115 Denk. 6 ⟷ SP-8124 Denk. 2 (±%25 saçılım) — iki ayrı monograf."""
    row = A.size_parts(ABLATIVE_12BAR, 'liquid')['checks']['L09-1']
    a = row['char_second_source']['sp8115_mm']
    b = 0.04 * math.sqrt(30.0) * 25.4
    assert row['char_second_source']['sp8124_eq2_mm'] == pytest.approx(b)
    assert a == pytest.approx(b, rel=0.25)


def test_carbon_phenolic_erosion_hand_value():
    """C-C 0,139 mm/s @ 49 bar (HRMA çapası) x 3, basınçla doğrusal, alan
    oranı 2'de x 2^−0,9: 30 bar -> 0,2553 ve 0,1368 mm/s."""
    assert I.carbon_phenolic_erosion_mm_s(30.0) == pytest.approx(
        0.139 / 49.0 * 30.0 * 3.0, rel=1e-6)
    assert I.carbon_phenolic_erosion_mm_s(30.0, 2.0) == pytest.approx(
        0.139 / 49.0 * 30.0 * 3.0 * 2.0 ** -0.9, rel=1e-6)


def test_table_iii_diffusivity_supports_the_database_value():
    """SP-8115 Tablo III silika 0,0080 ft²/h ⟷ materials_db 'ablative'."""
    alpha, _ = I.liner_diffusivity('silica_phenolic')
    assert 0.0080 * I.FT2_HR_M2_S == pytest.approx(alpha, rel=0.20)


# --- Katı S08a / S08b -----------------------------------------------------------
def test_solid_closure_insulation_hand_values(solid_insulation):
    """Şeker yakıt (T_r 1692-1696 K < ablasyon): gerileme 0, kalınlık yalnız
    iletim. L = sqrt(α·2,2771/Fo*); Fo* = 0,0634563 (θ = %1, serinin ikiye
    bölmeyle ayrıca çözülmüş kökü)."""
    fo = 0.0634563
    assert _rise(fo) == pytest.approx(0.01, rel=1e-5)
    t = 2.2770836298925667
    front = by_id(solid_insulation, 'S08a')[0]
    aft = by_id(solid_insulation, 'S08b')[0]
    assert front['dims']['thickness_mm']['value'] == pytest.approx(
        1e3 * math.sqrt(1.6667e-7 * t / fo), rel=1e-3)
    assert aft['dims']['thickness_mm']['value'] == pytest.approx(
        1e3 * math.sqrt(0.5 / (1730.0 * 1130.0) * t / fo), rel=1e-3)
    assert front['dims']['recession_allowance_mm']['value'] == 0.0


def test_solid_insulation_covers_the_bare_case(solid_insulation):
    """Tane [35, 399] mm; ondan önceki ve sonraki delik kaplı."""
    front = by_id(solid_insulation, 'S08a')[0]['bbox_mm']['x_mm']
    aft = by_id(solid_insulation, 'S08b')[0]['bbox_mm']['x_mm']
    assert front == pytest.approx([0.0, 35.0])
    assert aft[0] == pytest.approx(399.0)
    assert aft[1] > 464.0


def test_offset_is_normal_not_radial(solid_insulation):
    """45° yakınsakta dış yüz konturdan her yerde en az t uzakta."""
    part = by_id(solid_insulation, 'S08b')[0]
    t = part['dims']['thickness_mm']['value']
    fr = I.frame(SOLID)
    contour, _ = I.nozzle_contour(SOLID, fr['length_mm'])
    inner = np.array(I.contour_slice(contour, fr['length_mm'],
                                     part['bbox_mm']['x_mm'][1]))
    dense = np.column_stack([
        np.linspace(inner[0, 0], inner[-1, 0], 4001),
        np.interp(np.linspace(inner[0, 0], inner[-1, 0], 4001), inner[:, 0],
                  inner[:, 1])])
    outer = [p for p in part['geometry']['profile_rz_mm']
             if p[0] > fr['length_mm'] + 1e-6
             and p[1] > I.contour_radius(contour, p[0]) + 0.5 * t]
    assert len(outer) > 20
    for p in outer:
        d = np.min(np.hypot(dense[:, 0] - p[0], dense[:, 1] - p[1]))
        assert d >= t - 1e-3


@pytest.mark.parametrize('scale', [1.0, 1000.0])
def test_offset_of_a_cone_is_exact_at_any_size(scale):
    """45° koni: orta istasyonda radyal kayma t·√2 (boy 100 mm / 100 m)."""
    inner = [(0.0, 200.0 * scale), (100.0 * scale, 100.0 * scale)]
    out = I.normal_offset(inner, 3.0, samples=41)
    x, r = out[20]
    assert x == pytest.approx(50.0 * scale)
    assert r - 150.0 * scale == pytest.approx(3.0 * math.sqrt(2.0), rel=1e-9)


# --- Hibrit H09c ---------------------------------------------------------------
def test_hybrid_entry_liner_replaces_the_unsized_solver_choice(
        hybrid_insulation):
    """Çözücü silika-fenolikte zarf dışı; karbon-fenolik: gerileme
    0,139/49·30·3·AR^−0,9 x 10,414 x 1,5 (astarın bittiği istasyonda AR ≈
    2,04) + iletim sqrt(3,2259e-7·10,414/0,0634563) = 7,276 mm."""
    part = by_id(hybrid_insulation, 'H09c')[0]
    sizing = hybrid_insulation['checks']['H09c']['sizing']
    assert sizing['substituted_for'] == 'silica_phenolic'
    assert 'OUT OF ENVELOPE' in sizing['substitution_reason']
    assert part['material']['liner_key'] == 'carbon_phenolic'
    assert 2.0 < sizing['area_ratio'] < 2.1
    recession = (0.139 / 49.0 * 30.0 * 3.0 * sizing['area_ratio'] ** -0.9
                 * 10.41428 * 1.5)
    assert part['dims']['recession_allowance_mm']['value'] == pytest.approx(
        recession, rel=1e-5)
    assert part['dims']['conduction_allowance_mm']['value'] == \
        pytest.approx(7.276, rel=1e-3)
    assert part['dims']['thickness_mm']['value'] == pytest.approx(
        recession + 7.276, rel=1e-3)


def test_insulation_without_the_grain_record_is_refused():
    """Kısmi bağlam sessizce kısa yalıtım çizdirmez."""
    out = I.size_parts(SOLID, 'solid', {})
    assert out['parts'] == []
    assert {n['id'] for n in out['not_modelled']} == {'S08a', 'S08b'}
    assert all('S05' in n['missing_inputs'][0] for n in out['not_modelled'])


def test_liners_keep_the_structure_cold(solid_insulation, hybrid_insulation):
    rows = [solid_insulation['checks'][k]['back_face']
            for k in ('S08a', 'S08b')] + [
        hybrid_insulation['checks']['H09c']['back_face']]
    for row in rows:
        assert row['ok'] and 293.0 < row['back_face_K'] <= row['limit_K']


# --- Boğaz eki -----------------------------------------------------------------
def test_insert_outlives_the_published_erosion(hybrid_insert):
    """Çözücünün eki (1,576 mm) = beklenen gerileme: yanma sonunda et kalmaz.
    Yeni ek: 1,5 x 1,576 + 0,2 x 29,99 = 8,361 mm (en küçük normal et)."""
    row = hybrid_insert['checks']['H11']
    assert row['published_insert_thickness_mm'] == pytest.approx(
        row['recession_mm'], rel=1e-9)
    part = by_id(hybrid_insert, 'H11')[0]
    assert part['dims']['erosion_allowance_mm']['value'] == pytest.approx(
        0.15128571428571427 * 10.414278830711584 * 1.5, rel=1e-9)
    assert part['dims']['min_normal_wall_mm']['value'] >= \
        1.5 * 1.5755316 + 0.2 * 29.9865885 - 1e-6
    assert row['length_to_thickness_ok']


def test_lame_hand_value():
    """a = 10, b = 20 mm, p = 3 MPa: σ_iç = 3·500/300 = 5; σ_dış = 2."""
    assert T.lame_hoop(3.0, 10.0, 20.0) == pytest.approx((5.0, 2.0))


def test_thermal_stress_against_direct_quadrature():
    """Timoshenko & Goodier dış yüz: σ = Eα/(1−ν)·(2/(b²−a²)∫T r dr − T_b);
    profil çözücüden, integral burada ayrıca alınır."""
    env = I.thermal_environment(HYBRID, 'hybrid')
    sleeve = {'thickness_m': 0.0073, 'rho': 1.0, 'k': 1.6, 'cp': 5e6}
    a, b = 0.015, 0.0317
    out = T.tensile_check('graphite', a * 1e3, b * 1e3, 2.36, 11878.9, env,
                          3265.3, 3e6, sleeve)
    run = I.layered_cylinder_transient(
        [T.insert_layer('graphite', b - a, 'k_across'), sleeve], a, 11878.9,
        3265.3, out['time_of_peak_s'], env['T_initial_K'], cells=200,
        steps=1500)
    m = run['layer_index'] == 0
    r, temp = run['r_m'][m], run['T_final_K'][m]
    mean = 2.0 / (b * b - a * a) * trapezoid(
        np.concatenate([[run['T_wall_final_K'] * a], temp * r,
                        [run['history']['layer_outer_K'][-1, 0] * b]]),
        np.concatenate([[a], r, [b]]))
    sigma = 10e9 * 4.5e-6 / (1 - 0.15) * (
        mean - run['history']['layer_outer_K'][-1, 0])
    assert out['thermal_tension_MPa'] == pytest.approx(sigma / 1e6, rel=0.03)
    pressure = 2 * 3.0 * a * a / (b * b - a * a)
    assert out['pressure_tension_outer_MPa'] == pytest.approx(pressure)
    assert out['safety_factor_heating'] == pytest.approx(
        25.0 / (out['thermal_tension_MPa'] + pressure))


def test_verdicts_are_published_not_hidden(solid_insert, hybrid_insert):
    """Katı ölçütü geçer; hibrit grafit ek geçmez ve çaresi sayısıyla durur."""
    solid = solid_insert['checks']['S10']
    assert solid['verdict'] == 'PASS' and solid['safety_factor'] >= 1.25
    hybrid = hybrid_insert['checks']['H11']
    assert hybrid['verdict'] == 'FAIL'
    assert 1.0 < hybrid['safety_factor'] < 1.25
    assert hybrid['alternative']['material'] == 'carbon_carbon'
    assert hybrid['alternative']['safety_factor'] >= 1.25
    text = ' '.join(by_id(hybrid_insert, 'H11')[0]['declared'])
    assert 'FAIL' in text and 'not met' in text


def test_insert_is_smallest_aft_and_cannot_be_ejected(hybrid_insert):
    rings = by_id(hybrid_insert, 'H11')
    dims = rings[0]['dims']
    assert dims['aft_outer_diameter_mm']['value'] \
        < dims['front_outer_diameter_mm']['value']
    sleeve = by_id(hybrid_insert, 'H11b')[0]
    aft_x = max(r['bbox_mm']['x_mm'][1] for r in rings)
    lip = [r for x, r in sleeve['geometry']['profile_rz_mm']
           if abs(x - aft_x) < 1e-6]
    assert min(lip) < dims['aft_outer_diameter_mm']['value'] / 2.0


def test_housing_face_behind_the_insert_stays_cold(solid_insert,
                                                   hybrid_insert):
    for out, key in ((solid_insert, 'S10b'), (hybrid_insert, 'H11b')):
        assert out['checks'][key]['ok']


def test_table_ii_units():
    """SP-8115 Tablo II grafit: 70 Btu·ft/(h·ft²·°F) = 121,15 W/m·K;
    0,25 Btu/(lbm·°F) = 1046,7 J/kg·K; 4000 °F'ta 16 -> 27,69."""
    k = T.table_property('graphite', 'k_with')
    assert k(294.26) == pytest.approx(121.151, abs=0.01)
    assert k(2477.59) == pytest.approx(27.692, abs=0.01)
    assert T.table_property('graphite', 'cp')(294.26) == pytest.approx(
        1046.7, abs=0.1)


def test_carbon_carbon_insert_passes_where_graphite_fails():
    body = dict(HYBRID, nozzle_material='carbon_carbon')
    body['nozzle_material_analysis'] = {'erosion': {
        'radial_recession_rate_mm_s': 0.139 / 49.0 * 30.0}}
    out = T.size_parts(body, 'hybrid')
    row = out['checks']['H11']
    assert row['verdict'] == 'PASS'
    # materials_db C-C sınırı (1920 K) aşılır: hüküm yanında beyan edilir.
    assert row['insert_temperature_ok'] is False
    assert any('allowable' in d for d in by_id(out, 'H11')[0]['declared'])


def test_metal_nozzle_and_missing_erosion_name_the_input():
    body = dict(HYBRID, nozzle_material='ss_304')
    out = T.size_parts(body, 'hybrid')
    assert out['parts'] == []
    assert all(n['reason_code'] == 'input_required'
               and 'nozzle_material' in n['missing_inputs'][0]
               for n in out['not_modelled'])
    body = dict(HYBRID, nozzle_material='tungsten')
    body['nozzle_material_analysis'] = {'erosion': {'status': 'NOT_MODELLED'}}
    out = T.size_parts(body, 'hybrid')
    assert out['parts'] == []
    assert 'erosion rate' in out['not_modelled'][0]['missing_inputs'][0]


# --- Ablatif sıvı ----------------------------------------------------------------
def test_ablative_liner_sections_cover_the_whole_gas_path():
    out = A.size_parts(ABLATIVE_12BAR, 'liquid')
    spans = sorted(tuple(p['bbox_mm']['x_mm']) for p in out['parts'])
    assert len(spans) == 4 and spans[0][0] == 0.0
    for (_a, b), (c, _d) in zip(spans, spans[1:]):
        assert c == pytest.approx(b, abs=1e-6)
    contour, _ = I.nozzle_contour(ABLATIVE_12BAR, I.frame(ABLATIVE_12BAR)[
        'length_mm'])
    assert spans[-1][1] == pytest.approx(contour[-1][0], abs=1e-6)


def test_ablative_recession_equals_the_solver_and_adds_conduction():
    """Çözücünün 1,915 mm'si yalnız gerileme payıdır; kabuğu soğuk tutan
    iletim payı sqrt(2,55768e-7·30/0,0634563) = 10,996 mm eklenir.

    Gerileme aynı kütle kaybının kalınlığıdır, yoğunlukla ters orantılı:
    1400 kg/m³ ile 2,36691 mm idi, SP-8124'ün 1730'uyla 2,36691·1400/1730 =
    1,91542 mm."""
    out = A.size_parts(ABLATIVE_12BAR, 'liquid')
    dims = by_id(out, 'L09')[0]['dims']
    assert dims['recession_allowance_mm']['value'] == pytest.approx(
        2.366909170263535 * 1400.0 / 1730.0, rel=1e-6)
    assert dims['conduction_allowance_mm']['value'] == pytest.approx(
        10.996, rel=1e-3)
    shell = out['checks']['shell']
    assert shell['bore_diameter_mm'] == pytest.approx(
        133.13783 + 2 * (1.91542 + 10.996), rel=1e-3)


def test_ablative_applies_only_to_ablative_engines():
    out = A.size_parts(LIQUID, 'liquid')
    assert out['parts'] == []
    assert out['not_modelled'][0]['reason_code'] == 'not_applicable'
    out = A.size_parts({}, 'liquid')
    assert out['not_modelled'][0]['missing_inputs'] == ['cooling_type']


def test_long_throat_erosion_is_reported():
    out = A.size_parts(ABLATIVE_50BAR, 'liquid')
    growth = out['checks']['throat_area_growth']
    r = ABLATIVE_50BAR['throat_diameter'] * 500.0
    loss = 0.139 / 49.0 * 50.0 * 3.0 * 30.0
    assert growth == pytest.approx(((r + loss) / r) ** 2 - 1.0, rel=1e-3)
    assert growth > 0.5
