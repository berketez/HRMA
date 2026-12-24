"""V310 BESLEME-CAD — besleme hatları: kesit, körük, yerleşim, katılar.

Ölçütler koddan önce yazıldı (``docs/scofield/raw/OH/V310/besleme-cad/
kabul_olcutleri.md``). Beklentiler yayımlanmış örnek hesaptan, kapalı
formülden ya da motorun kendi alanından gelir.
"""

import copy
import math

import numpy as np
import pytest

from hrma.analysis import part_feed_lines as pfl
from hrma.analysis import part_gimbal as pg
from hrma.export import cad_feed_system as cfs

GIRDI = {'gimbal_range': 5.0, 'gimbal_actuator_arm_mm': 255.0,
         'gimbal_material': 'inconel_718', 'thrust_offset_mm': 3.0,
         'actuator_supply': 'fuel_pump_discharge',
         'line_load_factor_g': 10.0}


@pytest.fixture(scope='module')
def motor():
    from hrma.export.assembly_full import size_full_motor
    from tests.test_cad_plan_v2 import _Yanitlar
    r = _Yanitlar()['liquid']
    return r, size_full_motor(r, 'liquid')


@pytest.fixture(scope='module')
def sistem(motor):
    r, plan = motor
    once = copy.deepcopy(plan)
    s = cfs.size_feed_system(plan, r, GIRDI)
    assert plan == once                      # motor planı değişmez
    return s


# --- K1: körük ⟷ SP-125 örnek hesap 9-4 -------------------------------------
@pytest.fixture(scope='module')
def ornek_9_4():
    """Kitabın girdileri (inç, psi): s. 378-379."""
    ortak = dict(d_i=8.0, h=0.41, t=0.022, plies=3, pitch=0.31,
                 modulus=29.6e6, angle_deg=3.0)
    return (pfl.bellows_response(convolutions=22, pressure=2117.0, **ortak),
            pfl.bellows_response(convolutions=1, pressure=1925.0, **ortak))


@pytest.mark.parametrize('alan, kitap', [
    ('axial_rate', 4550.0), ('critical_pressure', 3080.0),
    ('hoop_stress', 42000.0), ('live_length', 6.726),
    ('bending_rate_per_deg', 705.0), ('mean_diameter', 8.42),
    ('outer_diameter', 8.82), ('equivalent_deflection', 0.22)])
def test_koruk_sp125_ornek_9_4(ornek_9_4, alan, kitap):
    assert ornek_9_4[0][alan] == pytest.approx(kitap, rel=0.01)


def test_koruk_sp125_dalga_sayisi_ve_sisme(ornek_9_4):
    """Nc = 22,1 (s. 378 sayfa görüntüsü; metin çıktısı 21,9 okur) ve
    h/t = 18,5 iken Sb = 150 000 psi."""
    assert ornek_9_4[1]['motion_stress'] / 54000.0 == pytest.approx(
        22.1, rel=0.01)
    k = pfl.bellows_response(d_i=8.0, h=18.5 * 0.022, t=0.022, plies=3,
                             pitch=0.31, convolutions=22, pressure=1925.0,
                             modulus=29.6e6, angle_deg=3.0)
    assert k['bulge_stress'] == pytest.approx(150000.0, rel=0.01)


@pytest.mark.parametrize('basinc, aci', [(5.0, 4.0), (12.9, 5.0),
                                         (5.0, 8.0)])
def test_koruk_tasarimi_sinirlarin_icinde(basinc, aci):
    """K9: şişme, hareket, kararlılık, çember, biçim sınırları."""
    b = pfl.design_bellows(pipe_od_mm=27.4, pressure_mpa=basinc,
                           angle_deg=aci)
    assert b['status'] == 'computed'
    assert b['bulge_stress'] <= b['bulge_limit_mpa'] * (1 + 1e-9)
    assert b['motion_stress'] <= b['motion_limit_mpa'] * (1 + 1e-9)
    assert b['stability_SF'] >= 1.5 and b['hoop_SF'] >= 1.5
    assert b['outer_diameter'] / 27.4 <= 1.35 + 1e-9            # 9-45
    assert b['pitch_mm'] >= (8 + 2 * b['plies']) * b['ply_mm'] - 1e-12
    assert b['allowable_angle_deg'] >= aci


def test_koruk_yuksek_basincta_buyuk_aciyi_reddeder():
    """Dalga yüksekliği biçim sınırındayken P_kr yalnız açıya bağlıdır
    (P_kr ~ h/e_b²): 129 barda 8°'yi tek körük kararlı taşıyamaz ve tasarım
    bunu söyler, sınırı gevşetmez."""
    b = pfl.design_bellows(pipe_od_mm=27.4, pressure_mpa=12.9, angle_deg=8.0)
    assert b['status'] == 'not_computed' and '12.9' in b['reason']


def test_koruk_ayirma_yuku_alandan():
    b = pfl.design_bellows(pipe_od_mm=27.4, pressure_mpa=12.9, angle_deg=5.0)
    d_m = math.sqrt((27.4 ** 2 + b['outer_diameter'] ** 2) / 2)
    assert b['separating_load'] == pytest.approx(
        12.9 * math.pi / 4 * d_m ** 2, rel=1e-12)


def test_koruk_cizelgede_olmayan_malzeme_reddedilir():
    b = pfl.design_bellows(pipe_od_mm=27.4, pressure_mpa=12.9, angle_deg=5.0,
                           material='ss_304')
    assert b['status'] == 'not_computed'
    assert b['missing_inputs'] == ['bellows_material']


# --- Bileşenler ---------------------------------------------------------------
def test_suzgec_acik_alani_kayip_katsayisini_geri_verir():
    """K = (A / (Cd A_açık))²: bütçenin K'sı elemandan geri çıkmalı."""
    f = pfl.design_filter(bore_mm=25.0, loss_k=10.0, wall_of=lambda d: 1.5)
    a = math.pi / 4 * 25.0 ** 2
    assert (a / (0.60 * f['open_area_mm2'])) ** 2 == pytest.approx(10.0)
    brut = math.pi * f['element_diameter_mm'] * f['element_length_mm']
    assert brut * 0.40 / 4.0 == pytest.approx(f['open_area_mm2'])
    # Elemanın çevresindeki halka alanı hat alanından dar değildir.
    halka = math.pi / 4 * (f['housing_bore_mm'] ** 2 - 27.0 ** 2)
    assert halka == pytest.approx(a)


def test_kure_kapaliyken_yuvayi_acmaz():
    v = pfl.design_valve(bore_mm=25.0, pressure_mpa=12.9,
                         shut_pressure_mpa=7.3, wall_of=lambda d: 2.0,
                         material='ss_304')
    r = v['ball_radius_mm']
    a = math.asin(12.5 / r) + math.asin(v['seat_diameter_mm'] / 2 / r)
    assert math.degrees(a) <= 75.0 + 1e-9
    assert v['actuator_force_n'] * r == pytest.approx(
        2.5 * v['breakaway_torque_n_m'] * 1e3)


# --- Örnek motorun hatları ----------------------------------------------------
def test_butun_hatlar_cizildi_ve_emniyetli(sistem):
    """K3: hiçbir yük taşıyan parça hedefin altında değil."""
    assert sistem['not_modelled'] == []
    assert sistem['checks']['safety']['ok'], \
        sistem['checks']['safety']['below_target']
    assert set(sistem['layout']) == {'ox-1', 'ox-2', 'fuel-1', 'fuel-2'}
    aile = {p['id'].split('-')[0] for p in sistem['parts']}
    assert {'L20', 'L21', 'L22', 'L23', 'L24', 'L25', 'L26', 'L27',
            'L28'} <= aile


def test_her_olcu_kaynakli_her_parca_malzemeli(sistem):
    kimlik = [p['id'] for p in sistem['parts']]
    assert len(kimlik) == len(set(kimlik))
    for p in sistem['parts']:
        assert p['material'], p['id']
        assert p['dims'], p['id']
        for ad, d in p['dims'].items():
            assert math.isfinite(d['value']) and d['value'] > 0, (p['id'], ad)
            assert d['source']['kunye_id'] in sistem['sources'], (p['id'], ad)


def test_cidar_basincin_istediginden_ince_degil(sistem):
    """B31.3 Eş. 3a: t >= P D / (2 (S + P Y))."""
    for ln in sistem['lines'].values():
        w, p = ln['wall'], ln['pressure_mpa']
        s = w['allowable_stress_MPa']
        t = p * ln['od_mm'] / (2.0 * (s + p * 0.4))
        assert ln['wall_mm'] >= t * (1 - 1e-9)
        assert ln['wall_mm'] == pytest.approx(t, rel=1e-6) or \
            w['wall_thickness_governing'] == 'handling_minimum'


def test_bukme_yaricapi_ve_teget_surekliligi(sistem):
    """K4: her bükme >= 1,5 D_o; ardışık parçalar aynı doğrultuda."""
    for ad, y in sistem['layout'].items():
        d_o = sistem['lines'][y['side']]['od_mm']
        for rt in y['routes'].values():
            if isinstance(rt, list):
                continue
            assert rt['bend_radius_m'] * 1e3 >= 1.5 * d_o * (1 - 1e-9), ad
            for a, b in zip(rt['segments'], rt['segments'][1:]):
                u = a.get('end_direction', a['direction'])
                assert np.allclose(u, b['direction'], atol=1e-12)
                assert np.allclose(a['end_m'], b['start_m'], atol=1e-12)


def test_hat_ucu_giris_agzina_oturur(sistem, motor):
    """Motor tarafı L04 ağzının ucunda, ağız ekseninde biter."""
    parca = {p['id']: p for p in motor[1]['parts']}
    for y in sistem['layout'].values():
        e, rt = y['inlet'], y['routes']['engine']
        son = rt['segments'][-1]
        assert np.allclose(np.array(son['end_m']) * 1e3, e['point_mm'],
                           atol=1e-9)
        assert np.allclose(son['direction'], [-c for c in e['outward']],
                           atol=1e-12)
        prof = parca[e['id']]['geometry']['profile_rz_mm']
        assert e['inner_r_mm'] in [q[1] for q in prof]


def test_butce_boyu_ve_dirsek_sayisi_asilmaz(sistem):
    """K5: çizilen hat, basınç bütçesinin varsaydığından uzun değil."""
    from hrma.engines import liquid_rocket_engine as lre
    b = sistem['checks']['feed_budget']
    assert b['ok']
    for h in b['lines'].values():
        assert h['budget_length_m'] == lre.FEED_LINE_LENGTH_DEFAULT_M
        assert h['elbows_drawn'] <= lre.FEED_ELBOW_COUNT
        assert h['drawn_drop_bar'] <= h['budget_drop_bar']


def test_mafsallar_gimbal_eksenlerinin_ustunde(sistem):
    """SP-8123 Şekil 5: merkez eksende, boru eksene dik."""
    g = sistem['gimbal']
    piv = np.array([g['pivot_x_mm'], 0, 0])
    for y in sistem['layout'].values():
        for (o, s, _q), eks in zip(y['routes']['joints'],
                                   (g['u_dir'], g['w_dir'])):
            assert np.linalg.norm(np.cross(o - piv, eks)) < 1e-9
            assert abs(float(s @ np.array(eks))) < 1e-12


# --- K12: eksik girdi -----------------------------------------------------------
@pytest.mark.parametrize('alan', ['gimbal_range', 'gimbal_material',
                                  'gimbal_actuator_arm_mm',
                                  'line_load_factor_g'])
def test_eksik_girdi_adiyla_hatlari_cizdirmez(motor, alan):
    r, plan = motor
    s = cfs.size_feed_system(plan, r, {k: v for k, v in GIRDI.items()
                                       if k != alan})
    n = {q['id']: q for q in s['not_modelled']}
    assert alan in n['L20']['fields_looked_for']
    assert alan in n['L20']['reason']
    assert not [p for p in s['parts'] if p['id'].startswith('L2')]


def test_yayimlanmayan_hat_capi_adiyla_bildirilir(motor):
    r, plan = motor
    r2 = copy.deepcopy(r)
    del r2['feed_system']['pressure_drops']['fuel_line']['line_diameter_mm']
    s = cfs.size_feed_system(plan, r2, GIRDI)
    assert s['parts'] == []
    assert any('fuel_line' in a for q in s['not_modelled']
               for a in q['fields_looked_for'])


def test_sivi_disinda_parca_uretilmez():
    for tip in ('solid', 'hybrid'):
        assert pfl.size_parts({}, tip)['parts'] == []


# --- Katılar (OCC) -----------------------------------------------------------------
@pytest.fixture(scope='module')
def borular(sistem):
    pytest.importorskip('build123d')
    return [(p, cfs.pipe_solid(p['geometry'], False))
            for p in sistem['parts']
            if p['geometry']['kind'] == 'sweep_pipe'
            and p['id'].split('-')[2] == '1' or
            p['geometry']['kind'] == 'sweep_pipe'
            and p['motion'] == 'engine']


def test_boru_hacmi_kapali_bicim(borular):
    """K2: süpürme = π/4 (Do² - Di²) L."""
    assert borular
    for p, k in borular:
        g = p['geometry']
        v = math.pi / 4 * (g['outer_diameter_mm'] ** 2
                           - g['inner_diameter_mm'] ** 2) \
            * (g['s1_mm'] - g['s0_mm'])
        assert k.is_valid
        assert k.volume == pytest.approx(v, rel=1e-6)


def test_koruk_katisi_olculeri(sistem):
    """Körük katısı: dış çap, canlı boy ve dalga sayısı hesaptan."""
    pytest.importorskip('build123d')
    p = next(q for q in sistem['parts'] if q['id'] == 'L24-ox-1-1-bellows')
    b = sistem['lines']['ox']['bellows']
    k = cfs._bellows_solid(p['geometry']['ops'][0])
    kutu = k.bounding_box()
    assert k.is_valid
    assert kutu.max.X - kutu.min.X == pytest.approx(b['live_length'],
                                                    abs=1e-6)
    assert kutu.max.Y == pytest.approx(b['outer_diameter'] / 2, abs=1e-6)
