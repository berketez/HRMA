"""V310 BESLEME-CAD — kardan mafsalı, eyleyiciler, sapmış konum, STEP.

Ölçütler: ``docs/scofield/raw/OH/V310/besleme-cad/kabul_olcutleri.md``.
"""

import math

import numpy as np
import pytest

from hrma.analysis import part_gimbal as pg
from hrma.export import cad_feed_system as cfs
from tests.test_v35_beslemecad_hat import GIRDI, motor, sistem  # noqa: F401


# --- Kinematik -------------------------------------------------------------------
@pytest.mark.parametrize('a, b', pg.poses(5.0) + [(0.0, 0.0), (8.0, -3.0)])
def test_hat_her_konumda_kapanir(sistem, a, b):         # noqa: F811
    """K8: mafsal merkezleri iki gövdede aynı yerde, açı = gimbal açısı."""
    k = cfs.joint_closure(sistem, a, b)
    assert k['gap_mm'] < 1e-9
    assert k['hinge_axis_error_deg'] < 1e-9
    assert k['joint_angle_deg'] == pytest.approx(max(abs(a), abs(b)),
                                                 abs=1e-9)


def test_koruk_acisi_gimbal_acisina_yeter(sistem):       # noqa: F811
    """K9."""
    for ln in sistem['lines'].values():
        assert ln['bellows']['allowable_angle_deg'] >= GIRDI['gimbal_range']


def test_bileske_aci_iki_donmenin_carpimi(sistem):       # noqa: F811
    """cos(bileşke) = cos(a) cos(b): dönme matrisinin x bileşeni."""
    R = pg.pose(sistem['gimbal'], 5.0, 5.0)['engine'][0]
    assert R[0, 0] == pytest.approx(math.cos(math.radians(5)) ** 2)
    assert np.allclose(R @ R.T, np.eye(3), atol=1e-14)


def test_eyleyici_boyu_uzaklik_formulunden(sistem):      # noqa: F811
    """Tek eksende (W) dönmede pim yeri düzlem geometrisinden bulunur."""
    g = sistem['gimbal']
    act = g['actuators']['items'][1]                    # -U yönündeki
    x_p = g['pivot_x_mm']
    r = GIRDI['gimbal_actuator_arm_mm']
    x_a, x_u = act['lower_pin_mm'][0] - x_p, act['upper_pin_mm'][0] - x_p
    boylar = []
    for th in (5.0, -5.0):
        t = math.radians(th)
        x = x_a * math.cos(t) - r * math.sin(t)
        y = x_a * math.sin(t) + r * math.cos(t)
        boylar.append(math.hypot(x - x_u, y - r))
    bul = [pg.actuator_pose(act, pg.pose(g, 0.0, b)['engine'])['length_mm']
           for b in (5.0, -5.0)]
    assert sorted(bul) == pytest.approx(sorted(boylar), rel=1e-12)


def test_strok_govdeye_sigar(sistem):                    # noqa: F811
    ac = sistem['gimbal']['actuators']
    k = max(ac['kinematics'], key=lambda q: q['stroke_mm'])
    assert ac['stroke_mm'] == pytest.approx(k['max_mm'] - k['min_mm'],
                                            abs=0.2)
    assert ac['body_length_mm'] >= ac['stroke_mm'] + 2 * ac['bore_mm']


# --- Dayanım ------------------------------------------------------------------------
def test_halka_momenti_yarim_halka_dengesinden(sistem):  # noqa: F811
    """2 M = (F/2) a."""
    g = sistem['gimbal']
    f = g['inputs']['thrust_n'] + g['side_load_n']
    m = g['ring']['moment_n_mm']
    assert 2 * m == pytest.approx(f / 2 * g['half_side_mm'], rel=1e-12)
    h, b, d = g['ring']['height_mm'], g['inner_mm'], g['pin_mm']
    s = m * h / 2 / (b * (h ** 3 - d ** 3) / 12)
    assert g['yield_mpa'] / s == pytest.approx(g['ring']['yield_SF'])
    assert g['ring']['yield_SF'] >= g['sf']


def test_ayak_gerilme_ve_burkulma():
    """Kapalı biçim: σ = N/A + M c/I, P_E = π² E I / L²."""
    k = pg.leg_section(axial_n=2.0e4, moment_n_mm=1.0e5, length_mm=180.0,
                       yield_mpa=1100.0, modulus_mpa=2.0e5, sf=1.5,
                       ratio=0.6)
    d, i = k['outer_mm'], k['inner_mm']
    A = math.pi / 4 * (d ** 2 - i ** 2)
    I = math.pi / 64 * (d ** 4 - i ** 4)
    assert k['stress_mpa'] == pytest.approx(2e4 / A + 1e5 * d / 2 / I)
    assert k['buckling_SF'] == pytest.approx(
        math.pi ** 2 * 2e5 * I / 180.0 ** 2 / 2e4)
    assert k['yield_SF'] >= 1.5
    # Yarım milimetre ince ayak yetmez: çap en küçüktür.
    d2 = d - 0.5
    A2, I2 = (math.pi / 4 * d2 ** 2 * (1 - .36),
              math.pi / 64 * d2 ** 4 * (1 - .6 ** 4))
    assert 1100.0 / (2e4 / A2 + 1e5 * d2 / 2 / I2) < 1.5


def test_eyleyici_kuvveti_halka_alandan(sistem):         # noqa: F811
    ac = sistem['gimbal']['actuators']
    f = math.pi / 4 * (ac['bore_mm'] ** 2 - ac['rod_mm'] ** 2) \
        * ac['supply_mpa']
    assert f >= 1.5 * ac['force_n']
    p = sistem['gimbal']['inputs']['supply_field']
    assert p.endswith('pump_discharge_pressure_fuel')


def test_ayak_halkasi_yuze_sigar(sistem):                # noqa: F811
    g, fh = sistem['gimbal'], sistem['gimbal']['foot_ring']
    assert fh['fits']
    b = fh['width_mm']
    assert b <= (fh['r_out_mm'] - fh['r_in_mm']) * (1.0 + 1e-12)
    # Elle: dikdörtgen kesit bütün yükü tek başına taşır (N, V, M = V·kol);
    # yer dar olduğu için kesit inceltildiyse yüksekliği bunu karşılar.
    h = fh['height_mm']
    N, V = g['inputs']['thrust_n'], g['side_load_n']
    M = V * (fh['x1_mm'] - g['pivot_x_mm'])
    s = N / (b * h) + 6.0 * M / (b * h * h)
    es = math.hypot(s, math.sqrt(3.0) * 1.5 * V / (b * h))
    assert g['yield_mpa'] / es >= g['sf'] * (1.0 - 1e-9)
    assert fh['thickness_mm'] >= h - 1e-9


def test_besleme_basinci_yoksa_eyleyici_cizilmez(motor):  # noqa: F811
    """K12: kuvvet var, çap yok → parça yok, eksik alan adıyla."""
    r, plan = motor
    s = cfs.size_feed_system(plan, r, {k: v for k, v in GIRDI.items()
                                       if k != 'actuator_supply'})
    n = {q['id']: q for q in s['not_modelled']}
    assert n['L36']['fields_looked_for'] == ['actuator_supply_pressure_bar']
    assert not [p for p in s['parts'] if p['id'].startswith('L36')]
    assert [p for p in s['parts'] if p['id'] == 'L31']


def test_gimbal_acisi_yoksa_hicbir_parca_cizilmez(motor):  # noqa: F811
    r, plan = motor
    s = cfs.size_feed_system(plan, r, {})
    assert s['parts'] == []
    assert 'gimbal_range' in {a for q in s['not_modelled']
                              for a in q['fields_looked_for']}


def test_soket_sinifinda_itki_reddedilir():
    """SP-125 §9.6: 200 000 lb üstü pim-kulak gimbali değildir."""
    inp = {'missing': [], 'thrust_n': 1.0e6, 'angle_deg': 5.0,
           'arm_mm': 500.0, 'thrust_offset_mm': 0.0, 'slew_deg_s2': None,
           'material': 'inconel_718', 'supply_bar': 200.0, 'inertia': None}
    g = pg.design_gimbal(inp, pivot_x_mm=-500.0, foot={
        'x_mm': -40.0, 'r_in_mm': 200.0, 'r_out_mm': 260.0,
        'rim_r_mm': 300.0, 'rim_x_mm': [0.0, 40.0]})
    assert g['status'] == 'not_computed'
    assert g['missing_inputs'] == ['thrust']


# --- Katılar (OCC) --------------------------------------------------------------------
@pytest.fixture(scope='module')
def gimbal_katilari(sistem):                             # noqa: F811
    """Yalnız gimbal grubu: bağlantı elemanları hariç."""
    pytest.importorskip('build123d')
    alt = dict(sistem, parts=[p for p in sistem['parts']
                              if p['group'] == '80_gimbal'])
    return alt, cfs.build_solids(alt)


@pytest.mark.parametrize('a, b', [(0.0, 0.0), (5.0, 5.0), (-5.0, 5.0)])
def test_gimbal_parcalari_cakismaz(gimbal_katilari, a, b):
    """K6, K7 (gimbal grubu; bütün küme kanıt koşusundadır)."""
    alt, K = gimbal_katilari
    hrk = {p['id']: p['motion'] for p in alt['parts']}
    P = cfs.posed_solids(alt, K, a, b) if (a or b) else K
    q = cfs.check_interference(P, skip=lambda x, y: bool(a or b)
                               and hrk[x] == hrk[y])
    assert q['pairs_checked'] > 0
    assert q['ok'], q['pairs']


def test_cakisma_denetimi_kaydirilan_parcayi_yakalar(gimbal_katilari):
    """Olumsuz kontrol: halka 1 mm kayınca pimlerle çakışır."""
    alt, K = gimbal_katilari
    K2 = {k: K[k] for k in ('L30', 'L31', 'L33-U')}
    K2['L31'] = [cfs._transform(K['L31'][0], np.eye(3), [1.0, 0, 0])]
    q = cfs.check_interference(K2)
    assert not q['ok']
    assert {'L31', 'L33-U'} <= {x for p in q['pairs']
                                for x in (p['a'], p['b'])}


def test_kosu_denetimi_serbest_uc_momenti(gimbal_katilari, sistem):  # noqa: F811
    """K14: konsol momenti elle; yarım sargı ve mafsal uçta."""
    from hrma.constants import G_0
    s = dict(sistem, parts=[dict(p) for p in sistem['parts']])
    for p in s['parts']:
        p['mass_kg'] = 0.0
    q = cfs.run_checks(s)
    e = q['runs']['ox-1']['engine']
    ln = s['lines']['ox']
    y = s['layout']['ox-1']['routes']
    from hrma.analysis.pipe_stress import pipe_section
    from hrma.data.materials_db import get_material
    k = pipe_section(ln['bore_mm'] / 1e3, ln['wall_mm'] / 1e3)
    w = (get_material(ln['material'])['density'] * k['metal_area_m2']
         + ln['inputs']['density'] * k['flow_area_m2'])
    uc = 0.5 * w * y['ring']['length_m'] * y['engine']['anchor_distance_m']
    ust = w * y['engine']['length_m'] * max(
        math.dist(g['start_m'], y['engine']['segments'][-1]['end_m'])
        for g in y['engine']['segments'])
    M = e['moment_n_m'] / (GIRDI['line_load_factor_g'] * G_0)
    assert uc < M < uc + ust
    assert e['first_modes_hz'][0] > 0
    assert q['runs']['ox-1']['ring']['first_modes_hz'] is None


def test_step_geri_okuma_ve_kutle(gimbal_katilari, tmp_path):
    """K10 ve kütle: Σ ρV; motor tarafı hareketli kütle ayrı."""
    from hrma.data.materials_db import get_material
    alt, K = gimbal_katilari
    q = cfs.write_feed_step(alt, K, str(tmp_path / 'g.step'))
    assert q['ok'] and q['schema'] == 'AP242'
    assert b'AP242' in (tmp_path / 'g.step').read_bytes()[:4000]
    m = cfs.mass_properties(alt, K, alt['gimbal']['pivot_x_mm'])
    rho = get_material('inconel_718')['density'] * 1e-9
    V = sum(k.volume for ks in K.values() for k in ks)
    assert m['total_kg'] == pytest.approx(rho * V, rel=1e-9)
    assert 0 < m['gimballed_kg'] < m['total_kg']


def test_kutle_ataleti_kapali_bicim():
    """Silindir: enine atalet m (3 r² + h²)/12 + m d²."""
    pytest.importorskip('build123d')
    from build123d import Cylinder, Pos, Rot
    k = (Pos(100, 0, 0) * Rot(0, 90, 0) * Cylinder(10, 50)).solids()[0]
    V, c, I = cfs._inertia([k], 40.0)
    v = math.pi * 100 * 50
    assert V == pytest.approx(v, rel=1e-9)
    assert (c / V).tolist() == pytest.approx([100.0, 0.0, 0.0], abs=1e-9)
    assert I[1, 1] == pytest.approx(
        v * ((3 * 100 + 2500) / 12 + 60.0 ** 2), rel=1e-9)


def test_montaj_kayitlari_eslesme_ve_dusen_parcalar(sistem):  # noqa: F811
    k = cfs.assembly_records(sistem)
    assert k['supersedes'] == ['L13', 'L13-stub']
    es = {(e['part'].split('-')[0], e['with'].split('-')[0])
          for e in k['mates']}
    assert {('L34', 'L12'), ('L36', 'L12'), ('L26', 'L12'),
            ('L20', 'L04')} <= es
    agiz = [e for e in k['mates'] if e['kind'] == 'feed_line_butt_weld']
    assert len(agiz) == 4
    for e in agiz:
        assert e['line_bore_mm'] == 25.0 or e['line_bore_mm'] > 0
