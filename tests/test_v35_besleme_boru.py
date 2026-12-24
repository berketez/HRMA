"""V35 BESLEME — boru cidarı ve gerilmesi (pipe_stress).

Ölçütler: ``docs/scofield/raw/OH/V35/besleme/olcutler.md`` (P-1 .. P-8).
Beklenen değerler yayımlanmış örnekten ya da test içindeki ayrı yoldan gelir.
"""

import math

import numpy as np
import pytest

from hrma.analysis import pipe_stress as ps
from hrma.analysis.feed_route import loop_route, route_from_corners
from hrma.analysis.water_hammer import WaterHammerAnalyzer
from hrma.data.materials_db import get_material

PSI = 6894.757293168
S1_OX = dict(fluid='lox', line_length_m=2.5, inner_diameter_m=0.025,
             working_pressure_bar=78.1, flow_velocity_m_s=5.51,
             material='ss_304', temperature_K=90.0,
             working_pressure_reference='absolute')


def _route(d_o=0.03):
    return loop_route(start_m=[-0.4, 0.2, 0.0], end_m=[0.0, 0.05, 0.0],
                      outer_diameter_m=d_o, target_length_m=2.5)


# --- P-1: yayımlanmış çözümlü örnek ---------------------------------------
def test_p1_published_nps4_example():
    # NPS 4 A106-B, 1200 psig, S = 19 000 psi (whatispiping.com; ikincil).
    r = ps.pressure_design_thickness(1200 * PSI, 19000 * PSI,
                                     outer_diameter_m=0.1143,
                                     corrosion_allowance_m=0.003)
    assert r['pressure_thickness_m'] * 1e3 == pytest.approx(3.52, rel=0.01)
    assert r['required_thickness_m'] * 1e3 == pytest.approx(6.52, rel=0.01)
    assert r['required_thickness_m'] / 0.875 * 1e3 == pytest.approx(
        7.45, rel=0.01)


# --- P-2: iç çap yolu, dış çap yoluyla aynı -------------------------------
@pytest.mark.parametrize('c', [0.0, 0.0005])
def test_p2_bore_form_closes_on_outer_diameter_form(c):
    p, s, d = 25e6, 143e6, 0.1
    ic = ps.pressure_design_thickness(p, s, inner_diameter_m=d,
                                      corrosion_allowance_m=c)
    dis = ps.pressure_design_thickness(
        p, s, outer_diameter_m=ic['outer_diameter_m'])
    assert ic['pressure_thickness_m'] == pytest.approx(
        dis['pressure_thickness_m'], rel=1e-12)
    # Dış çap = iç çap + iki TOPLAM cidar.
    assert ic['outer_diameter_m'] == pytest.approx(
        d + 2 * ic['required_thickness_m'], rel=1e-14)


# --- P-3: kalın cidar elastisite çözümü -----------------------------------
@pytest.mark.parametrize('oran', [0.02, 0.05, 0.10, 0.15])
def test_p3_matches_lame_bore_hoop_stress(oran):
    s, d_o = 100e6, 0.1
    t = oran * d_o
    # Eş. (3a)'dan bu cidarın taşıdığı basınç ...
    p = 2 * s * t / (d_o - 2 * ps.B313_Y_DUCTILE * t)
    assert ps.pressure_design_thickness(p, s, outer_diameter_m=d_o)[
        'pressure_thickness_m'] == pytest.approx(t, rel=1e-12)
    # ... Lamé iç yüzey çevre gerilmesinde S'yi vermelidir.
    ro, ri = d_o / 2, d_o / 2 - t
    lame = p * (ro ** 2 + ri ** 2) / (ro ** 2 - ri ** 2)
    assert lame == pytest.approx(s, rel=0.01)


def test_thick_wall_is_refused_not_extrapolated():
    with pytest.raises(ValueError, match='0.385'):
        ps.pressure_design_thickness(60e6, 100e6, inner_diameter_m=0.1)
    w = ps.size_pipe_wall(inner_diameter_m=0.3, material='ss_304',
                          design_pressure_bar=775.0, temperature_K=90.0)
    assert w['status'] == 'not_computed'
    assert 'thick-wall' in w['reason']
    assert w.get('wall_thickness_selected_mm') is None


# --- P-4: birleşik gerilme ------------------------------------------------
def test_p4_sustained_stress_is_the_tresca_intensity():
    k = ps.pipe_section(0.05, 0.004)
    r = ps.sustained_stress(k, 8e6, 420.0, 310.0)
    s = r['axial_stress_Pa'] + r['bending_stress_Pa']
    # Burulma gerilmesi testte polar ataletten: τ = T·r/J.
    d_o, d_i = 0.058, 0.05
    tau = 310.0 * d_o / 2 / (math.pi * (d_o ** 4 - d_i ** 4) / 32)
    asal = np.linalg.eigvalsh(np.array([[s, tau, 0], [tau, 0, 0],
                                        [0, 0, 0.0]]))
    assert r['sustained_stress_Pa'] == pytest.approx(
        asal[-1] - asal[0], rel=1e-12)


def test_bend_index_follows_the_characteristic():
    k = ps.pipe_section(0.1, 0.003)
    r = ps.sustained_stress(k, 1e6, 100.0, bend_radius_m=0.15)
    h = 0.003 * 0.15 / ((0.1 + 0.003) / 2) ** 2
    assert r['sustained_index'] == pytest.approx(
        0.75 * 0.9 / h ** (2 / 3), rel=1e-12)
    # Kalın ve geniş dirsekte indis 1'in altına inmez.
    kalin = ps.sustained_stress(ps.pipe_section(0.02, 0.005), 1e6, 1.0,
                                bend_radius_m=0.2)
    assert kalin['sustained_index'] == 1.0


# --- P-5: ankastre açıklık momenti ----------------------------------------
def test_p5_fixed_span_moment_from_compatibility():
    # Uç dönmesi sıfır: basit kirişin dönmesi w l³/24EI, uç momentininki
    # M l/2EI. İki satırlık bağımsız çözüm.
    w, boy = 137.0, 1.7
    m = np.linalg.solve([[boy / 2]], [w * boy ** 3 / 24])[0]
    assert ps.fixed_span_moment(w, boy) == pytest.approx(m, rel=1e-9)


# --- P-6: esneklik taraması -----------------------------------------------
def test_p6_screen_is_unit_consistent():
    # 4,5 in dış çap, 1 in yer değiştirme, L = 45 ft, U = 30 ft.
    abd = 4.5 * 1.0 / (45.0 - 30.0) ** 2
    r = ps.flexibility_screen(4.5 * 0.0254, 0.0254, 45 * 0.3048,
                              30 * 0.3048)
    assert r['ratio'] / r['limit'] == pytest.approx(abd / 0.03, rel=1e-12)
    assert r['limit_mm2_per_m2'] == pytest.approx(208.33, rel=1e-4)
    assert r['status'] == 'passed' and abd < 0.03
    kisa = ps.flexibility_screen(4.5 * 0.0254, 0.0254, 40 * 0.3048,
                                 30 * 0.3048)
    assert 4.5 / 100.0 > 0.03 and kisa['flexibility_required']


def test_straight_line_fails_the_screen():
    r = ps.flexibility_screen(0.05, 0.001, 2.0, 2.0)
    assert r['ratio'] is None and r['flexibility_required']


def test_thermal_displacement_sign_and_size():
    y = ps.thermal_displacement('ss_304', 90.0, 2.0)
    assert y == pytest.approx(17.2e-6 * (90.0 - 293.15) * 2.0, rel=1e-12)
    assert y < 0.0


# --- P-7 / P-8: su koçu ile kapanış ---------------------------------------
def test_p7_water_hammer_rating_covers_the_design_pressure():
    w = ps.size_wall_with_surge(**S1_OX)
    assert w['design_pressure_source'] == 'water_hammer design peak'
    # Barlow anma basıncı su koçu modülünden okunur (ikinci yol).
    mawp = w['surge']['pipe']['mawp_bar']
    assert mawp >= w['design_pressure_bar']
    assert w['surge']['status'] == 'SAFE'


def test_p8_wall_and_wave_speed_fixed_point():
    w = ps.size_wall_with_surge(**S1_OX)
    tekrar = WaterHammerAnalyzer().analyze(
        fluid='lox', line_length_m=2.5, line_id_mm=25.0,
        wall_thickness_mm=w['wall_thickness_selected_mm'],
        working_pressure_bar=78.1, flow_velocity_m_s=5.51,
        pipe_material='ss_304', working_pressure_reference='absolute')
    assert tekrar['design_peak_pressure_bar'] == pytest.approx(
        w['design_pressure_bar'], rel=1e-9)
    # Tepe çalışma basıncından büyük olduğu için cidar da büyüktür.
    yalniz = ps.size_pipe_wall(inner_diameter_m=0.025, material='ss_304',
                               design_pressure_bar=78.1, temperature_K=90.0)
    assert w['wall_thickness_required_mm'] > 1.5 * yalniz[
        'wall_thickness_required_mm']


def test_slow_closure_reduction_is_flagged():
    w = ps.size_wall_with_surge(**S1_OX, valve_closure_time_ms=200.0)
    assert w['surge']['closure_regime'] == 'slow'
    assert any('water_hammer_moc' in u for u in w['warnings'])
    assert not ps.size_wall_with_surge(**S1_OX)['warnings']


def test_unknown_fluid_falls_back_by_name():
    w = ps.size_wall_with_surge(**{**S1_OX, 'fluid': 'unlisted'})
    assert w['status'] == 'computed' and w['surge'] is None
    assert w['design_pressure_bar'] == 78.1
    assert 'no surge model' in w['design_pressure_source']


# --- ölçüt seçimi ve elleçleme sınırı -------------------------------------
def test_both_criteria_are_reported():
    ortak = dict(inner_diameter_m=0.1, material='ss_304',
                 design_pressure_bar=200.0, temperature_K=90.0)
    a = ps.size_pipe_wall(**ortak)
    b = ps.size_pipe_wall(**ortak, design_basis='nasa_sp_8123')
    mat = get_material('ss_304')
    # SP-8123: t = P·r / min(Sy/1,1, Su/1,5), elle.
    s = min(mat['yield_strength'] / 1.1, mat['ultimate_strength'] / 1.5)
    assert b['wall_thickness_required_mm'] == pytest.approx(
        200e5 * 0.05 / s * 1e3, rel=1e-12)
    assert a['alternatives']['nasa_sp_8123'][
        'wall_thickness_required_mm'] == b['wall_thickness_required_mm']
    assert a['wall_thickness_required_mm'] > b['wall_thickness_required_mm']


def test_handling_minimum_wall():
    w = ps.size_pipe_wall(inner_diameter_m=0.1, material='inconel_718',
                          design_pressure_bar=5.0, temperature_K=90.0)
    assert w['wall_thickness_governing'] == 'handling_minimum'
    assert w['wall_thickness_selected_mm'] == pytest.approx(0.8128)
    # 1 in altındaki borunun alt sınırı yoktur.
    ince = ps.size_pipe_wall(inner_diameter_m=0.01, material='inconel_718',
                             design_pressure_bar=5.0, temperature_K=90.0)
    assert ince['wall_thickness_governing'] == 'pressure'


def test_allowable_stress_derates_and_stops_at_service_limit():
    soguk = ps.allowable_stress('ss_304', 293.15)
    sicak = ps.allowable_stress('ss_304', 673.15)
    assert soguk['allowable_stress_Pa'] == pytest.approx(2 / 3 * 215e6)
    assert sicak['allowable_stress_Pa'] == pytest.approx(2 / 3 * 215e6
                                                         * 0.59)
    with pytest.raises(ValueError, match='service limit'):
        ps.allowable_stress('aluminum_6061', 600.0)


# --- uçtan uca ------------------------------------------------------------
def _hat(**ek):
    w = ps.size_wall_with_surge(**S1_OX)
    girdi = dict(wall=w, inner_diameter_m=0.025, fluid_density_kg_m3=1141.0,
                 fluid_temperature_K=90.0, route=_route())
    girdi.update(ek)
    return w, ps.analyze_pipe_stress(**girdi)


def test_line_analysis_uses_the_worst_leg():
    w, r = _hat()
    en_uzun = max(r['stations'], key=lambda q: q['span_m'])
    assert r['governing_leg'] == en_uzun['leg']
    assert r['hoop_stress_MPa'] == pytest.approx(
        w['design_pressure_bar'] * 0.1 * 12.5
        / w['wall_thickness_selected_mm'], rel=1e-12)
    assert r['sustained_SF'] >= 1.0
    assert r['wall_thickness_source'] == 'computed'


def test_user_wall_is_used_and_judged():
    w, r = _hat(user_wall_thickness_mm=0.5)
    assert r['wall_thickness_mm'] == 0.5
    assert r['wall_thickness_source'] == 'user_input'
    assert r['wall_thickness_required_mm'] == w['wall_thickness_required_mm']
    assert any('thinner than' in u for u in r['warnings'])


def test_load_factor_scales_bending_only():
    _, bir = _hat()
    _, uc = _hat(transverse_load_factor_g=3.0)
    assert uc['stations'][1]['bending_MPa'] == pytest.approx(
        3 * bir['stations'][1]['bending_MPa'], rel=1e-12)
    assert uc['hoop_stress_MPa'] == bir['hoop_stress_MPa']


def test_missing_inputs_are_named():
    r = ps.size_pipe_wall(inner_diameter_m=0.1, material='ss_304')
    assert r['status'] == 'not_computed'
    assert r['missing_inputs'] == ['design_pressure_bar', 'temperature_K']
    r = ps.size_pipe_wall(inner_diameter_m=0.1, material='unobtanium',
                          design_pressure_bar=10.0, temperature_K=90.0)
    assert r['status'] == 'not_computed' and 'unobtanium' in r['reason']
    assert ps.design_pressure(None)['missing_inputs'] == [
        'working_pressure_bar']
    _, r = _hat(route=None)
    assert r['missing_inputs'] == ['route']


def test_failed_route_is_passed_on():
    bozuk = loop_route(start_m=[0, 1, 0], end_m=[0.01, 1, 0],
                       outer_diameter_m=0.1, target_length_m=2.5)
    _, r = _hat(route=bozuk)
    assert r['status'] == 'not_computed' and 'route' in r['reason']


@pytest.mark.parametrize('kotu', [True, float('nan'), -1.0, 'abc'])
def test_invalid_numbers_raise(kotu):
    with pytest.raises(ValueError):
        ps.size_pipe_wall(inner_diameter_m=kotu, material='ss_304',
                          design_pressure_bar=10.0, temperature_K=90.0)


def test_straight_route_has_no_bend_index():
    duz = route_from_corners([[0, 0, 0], [1.0, 0, 0]], 0.05)
    _, r = _hat(route=duz)
    assert len(r['stations']) == 1
    assert r['flexibility_screen']['flexibility_required']
