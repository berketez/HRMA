"""V310 / HİBRİT DONANIM — kapak cıvatası, su koçu, ateşleyici (23 Ara 2026).

Üç blok 3.0.7'de yalnız beyandı. Girdisi gelince hesaplanır, gelmeyince beyan
sayı taşımadan kalır. Ölçütler:
``docs/scofield/raw/OH/V310/hibrit-plaka/OLCUT.md`` (C, S, A satırları).
Beklenen sayılar ürün koduyla değil burada yazılan bağıntılarla kurulur.
"""
from __future__ import annotations

import contextlib
import io
import math

import pytest

from hrma.constants import R_UNIVERSAL

ORNEK = dict(thrust=3000.0, burn_time=10.0, of_ratio=6.0,
             chamber_pressure=30.0, fuel_type='htpb', oxidizer_type='n2o',
             regression_a=6.399e-05, regression_n=0.554, initial_gox=250.0,
             chamber_material='steel_304', tank_temperature=293.15)
HAT = dict(feed_line_length_m=1.5, feed_line_inner_diameter_mm=20.0)


def _kos(donanim=None, **ek):
    from hrma.engines.hybrid_rocket_engine import HybridRocketEngine
    with contextlib.redirect_stdout(io.StringIO()):
        m = HybridRocketEngine(**dict(ORNEK, **ek))
        m.set_hardware_inputs(**(donanim or {}))
        return m, m.calculate()


@pytest.fixture(scope='module')
def tam():
    return _kos({'feed_line_wall_thickness_mm': 2.0,
                 'valve_closure_time_ms': 50.0, 'ignition_window_s': 0.005},
                closure_bolt_count=12, **HAT)


@pytest.fixture(scope='module')
def bos():
    return _kos()


# ---------------------------------------------------------------------------
# Girdi kapısı
# ---------------------------------------------------------------------------
def test_girdisiz_uc_blok_beyan_kalir(bos):
    _m, r = bos
    for ad in ('closure_joint', 'feed_water_hammer', 'igniter_sizing'):
        assert r[ad]['status'] == 'NOT_MODELLED', ad
        assert r[ad]['reason'] and r[ad]['required_inputs']
    assert 'flange_joint' not in r['closure_joint']
    # Beyan artık var olan girdi kanallarını yok saymaz, adıyla ister.
    assert 'ignition_window_s' in \
        r['not_modelled']['ignition_startup_transient']
    assert 'no input channel' not in r['feed_water_hammer']['reason']
    # Arayüz nedeni cümlenin başından tanır (``bolumler.js`` NEDEN).
    for ad, bas in (('closure_joint', 'the joint is not sized'),
                    ('feed_water_hammer',
                     'the hybrid solver sizes no feed line'),
                    ('igniter_sizing',
                     'the hybrid solver has no ignition model')):
        assert r[ad]['reason'].startswith(bas), ad


@pytest.mark.parametrize('ad,deger', [
    ('ignition_window_s', 60.0), ('ignition_window_s', 'on'),
    ('ignition_window_s', True), ('valve_closure_time_ms', -1),
    ('feed_line_wall_thickness_mm', float('nan'))])
def test_gecersiz_girdi_kirpilmaz_adiyla_dusurulur(ad, deger):
    from hrma.engines.hybrid_rocket_engine import HybridRocketEngine
    with contextlib.redirect_stdout(io.StringIO()):
        m = HybridRocketEngine(**ORNEK)
    m.set_hardware_inputs(**{ad: deger})
    assert m._hardware(ad) is None
    assert any(k.startswith(ad + '(') for k in m._defaults_used)


def test_bilinmeyen_alan_sessizce_yutulmaz():
    from hrma.engines.hybrid_rocket_engine import HybridRocketEngine
    with contextlib.redirect_stdout(io.StringIO()):
        m = HybridRocketEngine(**ORNEK)
    with pytest.raises(TypeError):
        m.set_hardware_inputs(ignition_windows=1.0)


def test_hat_bantlari_sivi_motorunkiyle_ayni():
    from hrma.engines.hybrid_rocket_engine import hybrid_hardware_bands
    from hrma.engines.liquid_rocket_engine import LIQUID_INPUT_BANDS as b
    h = hybrid_hardware_bands()
    assert h['feed_line_wall_thickness_mm'] == \
        b['feed_line_wall_thickness'][:2]
    assert h['valve_closure_time_ms'] == b['valve_closure_time_ms'][:2]


# ---------------------------------------------------------------------------
# C — kapak cıvatası
# ---------------------------------------------------------------------------
def test_c2_ayirici_kuvvet_ve_yetersiz_civata(tam):
    m, r = tam
    b = r['closure_joint']
    f = b['flange_joint']
    assert b['bolt_count'] == 12 and f['status'] == 'ok'
    # Beyan edilen M8/8.8 bu flanşı taşımaz; söylenir, sessiz kalmaz.
    assert b['joint_ok'] is False and f['as_declared']['ok'] is False
    assert f['as_declared']['reason']
    k = f['smallest_that_passes']
    assert k['ok'] is True and k['designation'].startswith('12 x ')
    # Birleşimi manifold basıncı açar: P_c + dP = 50,5 bar, hedef 2,5. Açılış
    # darbesi bunun 4 katıdır (202,1 bar) ve hedefi 1,0'dır; aynı hedefe
    # indirgenince 202,1 / 2,5 = 80,8 bar, yani tasarım basıncı odur.
    enj = r['injector_design']
    p_surekli = r['chamber_pressure'] + enj['injection_pressure_drop_bar']
    p = max(p_surekli, 4.0 * p_surekli / r['design_safety_factor'])
    assert k['design_pressure_bar'] == pytest.approx(p, rel=1e-9)
    F = p * 1e5 * math.pi / 4.0 * (k['seal_diameter_mm'] * 1e-3) ** 2
    assert k['separating_force_n'] == pytest.approx(F, rel=1e-9)
    assert k['seal_diameter_mm'] > r['chamber_diameter'] * 1e3
    for a, v in k['bolt_safety_factors'].items():
        assert v >= k['bolt_limits'][a] * (1 - 1e-9), a


def test_c2_yeten_civata_parca_modulununkiyle_ayni(tam):
    """Aynı sayı ve boy parça modülünün kendi girişinden de geçer."""
    from hrma.analysis import part_flange_joint as pf, part_manifold as pm
    _m, r = tam
    k = r['closure_joint']['flange_joint']['smallest_that_passes']
    veri = dict(r, closure_joint={
        'bolt_count': 12, 'bolt_size': k['size'],
        'property_class': k['property_class']})
    kubbe = pm.size_parts(veri, 'hybrid')['parts']
    # Çizilen motorla aynı kaldıraç modeli (``assembly_full``; B29).
    c = pf.size_parts(veri, 'hybrid', {
        'parts': kubbe, 'flange_prying': 'ring_compatibility'})[
            'checks']['joints']
    on = c[pf.JOINTS[('hybrid', 'fwd')]['joint']]
    assert on['ok'] is True and on['designation'] == k['designation']
    assert on['tightening_torque_nm'] == pytest.approx(
        k['tightening_torque_nm'], rel=1e-12)


def test_c2_az_civata_hicbir_boyda_yetmez():
    _m, r = _kos(closure_bolt_count=4)
    f = r['closure_joint']['flange_joint']
    assert f['smallest_that_passes'] is None and f['joint_ok'] is False
    assert 'with 4 bolts' in f['reason']


def test_c2_boy_ve_sinif_istekten_gelir():
    # B29: hüküm çizilen flanşın kaldıraç payını okur; sabit 0,3 payıyla
    # yeten 12 x M14 artık yetmez, 12 x M16 yeter.
    _m, r = _kos({'closure_bolt_size': 'm14', 'closure_bolt_class': '8.8'},
                 closure_bolt_count=12)
    assert r['closure_joint']['joint_ok'] is False
    _m, r = _kos({'closure_bolt_size': 'm16', 'closure_bolt_class': '8.8'},
                 closure_bolt_count=12)
    b = r['closure_joint']
    assert b['bolt_size'] == 'M16' and b['joint_ok'] is True
    assert b['hardware_source'].startswith('user input')


# ---------------------------------------------------------------------------
# S — su koçu
# ---------------------------------------------------------------------------
def test_s2_joukowsky_bagimsiz_ve_moc_ag_farki(tam):
    m, r = tam
    h = r['feed_water_hammer']['oxidizer_line']
    A = math.pi / 4.0 * 0.020 ** 2
    v = m.mdot_ox / (h['density_kg_m3'] * A)
    assert h['flow_velocity_m_s'] == pytest.approx(v, rel=1e-12)
    # Dalga hızı: a = sqrt(K/rho) / sqrt(1 + K D/(E t)), burada yazıldı.
    from hrma.analysis.water_hammer import FLUID_PROPERTIES
    from hrma.data.materials_db import get_material
    K = FLUID_PROPERTIES['n2o']['bulk_modulus_Pa']
    E = get_material('ss_304')['elastic_modulus']
    a = math.sqrt(K / h['density_kg_m3']) / math.sqrt(
        1.0 + K * 0.020 / (E * 0.002))
    assert h['joukowsky_pressure_rise_bar'] == pytest.approx(
        h['density_kg_m3'] * a * v / 1e5, rel=1e-9)
    g = h['pressure_history']
    assert g['status'] == 'ok' and g['grid_change'] <= 0.01
    assert max(g['p_valve_bar']) - g['p_valve_bar'][0] == pytest.approx(
        g['pressure_rise_bar'], rel=1e-12)
    assert len(g['t_s']) <= 121


def test_s3_hukum_hicbir_cozumden_yumusak_degil(tam):
    _m, r = tam
    h = r['feed_water_hammer']['oxidizer_line']
    sira = ['SAFE', 'MARGINAL', 'UNSAFE']
    # E8 (23 Ara), SAYI 5 (39523421c): eski kapalı form Michaud azaltmasıydı
    # (artış × t_c/t_kap) ve üst sınır DEĞİLDİ. Vanası tanımsız hatta artık
    # tam Joukowsky (ρ·a·v) kullanılır; zaman çözümü onun altında kalır.
    g = h['pressure_history']
    joukowsky = (h['density_kg_m3'] * h['wave_speed_m_s']
                 * h['flow_velocity_m_s'] / 1e5)
    michaud = joukowsky * (h['critical_closure_time_ms']
                           / h['valve_closure_time_ms'])
    assert h['closed_form_pressure_rise_bar'] == pytest.approx(joukowsky,
                                                               rel=1e-9)
    assert michaud * 5.0 < g['pressure_rise_bar'] <= joukowsky
    assert g['closed_form_is_upper_bound'] is True
    assert h['verdict'] == h['instantaneous_verdict']
    assert sira.index(h['verdict']) >= sira.index(h['closed_form_verdict'])
    assert h['pressure_rise_bar'] >= g['pressure_rise_bar']
    assert h['pressure_rise_bar'] >= h['closed_form_pressure_rise_bar']
    # Doymuş N2O: aşağı salınım sütunu koparır, tepe iki katla kurulur.
    assert h['column_separation'] is True
    assert h['vapor_pressure_bar'] == pytest.approx(
        h['working_pressure_bar'], rel=1e-6)
    assert h['design_peak_pressure_bar'] == pytest.approx(
        h['working_pressure_bar'] + 2.0 * h['joukowsky_pressure_rise_bar'],
        rel=1e-9)
    assert not any('298.15' in u for u in h['warnings'])


def test_s3_ince_cidarda_hukum_sertlesir():
    _m, r = _kos({'feed_line_wall_thickness_mm': 0.3,
                  'valve_closure_time_ms': 50.0}, **HAT)
    h = r['feed_water_hammer']['oxidizer_line']
    assert h['verdict'] != 'SAFE'
    assert h['design_peak_pressure_bar'] > h['pipe_mawp_bar']


def test_s_vana_suresi_yoksa_ani_kapanma_ve_gecmis_yok():
    _m, r = _kos({'feed_line_wall_thickness_mm': 2.0}, **HAT)
    h = r['feed_water_hammer']['oxidizer_line']
    assert 'instantaneous' in h['verdict_basis']
    assert h['pressure_history']['status'] == 'not_evaluated'
    assert h['pressure_history']['required_inputs'] == [
        'valve_closure_time_ms']
    assert h['pressure_rise_bar'] == h['joukowsky_pressure_rise_bar']


def test_s_cidar_yoksa_beyan_kalir():
    _m, r = _kos({'valve_closure_time_ms': 50.0}, **HAT)
    assert r['feed_water_hammer']['status'] == 'NOT_MODELLED'


def test_hesaplanan_blok_modellenmiyor_diye_beyan_edilmez(tam):
    _m, r = tam
    b = r['not_modelled']
    assert 'stays NOT_MODELLED (feed_water_hammer)' not in b['feed_system']
    assert 'feed_water_hammer' in b['feed_system']
    assert 'the igniter itself is sized' in b['ignition_startup_transient']


# ---------------------------------------------------------------------------
# A — ateşleyici
# ---------------------------------------------------------------------------
def test_a2_sarj_bagimsiz_ideal_gazla(tam):
    from hrma.data.propellants_db import get_propellant
    from hrma.engines.solid_rocket_engine import (
        SOLID_CONDENSED_MASS_FRACTION, SOLID_IGNITER)
    _m, r = tam
    s = r['igniter_sizing']['charge']
    ad = SOLID_IGNITER['charge_record']
    k = get_propellant(ad)
    P = 0.15 * r['chamber_pressure'] * 1e5
    R = R_UNIVERSAL / k['molecular_weight']
    gaz = P * r['chamber_volume_actual_m3'] / (R * k['flame_temperature'])
    m = gaz / (1.0 - SOLID_CONDENSED_MASS_FRACTION[ad])
    assert s['mass_g'] == pytest.approx(m * 1e3, rel=1e-9)
    assert s['mean_burn_rate_g_s'] == pytest.approx(m * 1e3 / 0.005,
                                                    rel=1e-9)


def test_a2_tapa_disi_plakanin_deligidir(tam):
    from hrma.analysis.part_injector_plate import published_plate
    _m, r = tam
    t = r['igniter_sizing']['hardware']
    p = published_plate(r, 'hybrid')
    d = t['hole_diameter_mm']
    assert p['centre_opening_mm'] == d
    assert t['thread'] == p['igniter_hole']['thread'] == f'M{d:g}x1.5'
    # Sepet dişin dibinden (d - 1,0825 P, P = 1,5 mm) geçer.
    assert t['basket_outer_diameter_mm'] <= d - 1.0825 * 1.5


def test_a3_pencere_kamaradaki_havayi_sayar(tam):
    _m, r = tam
    w = r['igniter_sizing']['safe_window']
    R = R_UNIVERSAL / r['molecular_weight']
    T, V = r['chamber_temperature'], r['chamber_volume_actual_m3']
    hava = w['initial_chamber_pressure_bar'] * T / \
        w['initial_chamber_temperature_K']
    assert hava > 10.0            # 1 bar hava alev sıcaklığında ~11 bar
    t = (r['chamber_pressure'] - hava) * 1e5 * V / (R * T * r['mdot_total'])
    assert w['max_delay_s'] == pytest.approx(t, rel=1e-9)
    assert w['verdict'] == 'within_window'
    _m2, r2 = _kos({'ignition_window_s': 0.1})
    w2 = r2['igniter_sizing']['safe_window']
    assert w2['verdict'] == 'exceeds_window'
    assert r2['igniter_sizing']['warnings']


def test_a3_dusuk_basincta_guvenli_pencere_yok():
    """10 bar'lık kamarada hava tek başına payı doldurur."""
    _m, r = _kos({'ignition_window_s': 0.01}, chamber_pressure=10.0)
    w = r['igniter_sizing']['safe_window']
    assert w['verdict'] == 'no_safe_window' and w['max_delay_s'] is None


def test_a3_enerji_uydurulmaz(tam):
    _m, r = tam
    b = r['igniter_sizing']
    assert b['required_energy_kJ'] is None
    assert b['ignition_energy']['status'] == 'not_evaluated'
    assert b['ignition_energy']['required_inputs'] == [
        'propellant_ignition_temperature_K']


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------
def test_uc_alanlari_motora_gecirir_ve_okunmayani_reddeder():
    from hrma.app import app
    from tests.support.form_defaults import form_yuku
    from tests.test_example_projects import HEADERS, load_example_doc
    g = form_yuku('hybrid', load_example_doc('hybrid')['inputs']['fields'])
    g.update(include_plots=False, closure_bolt_count=12,
             feed_line_length_m=1.5, feed_line_inner_diameter_mm=20.0,
             feed_line_wall_thickness_mm=2.0, valve_closure_time_ms=50.0,
             ignition_window_s=0.005)
    c = app.test_client()
    with contextlib.redirect_stdout(io.StringIO()):
        y = c.post('/calculate', json=g, headers=HEADERS)
        kotu = c.post('/calculate', json=dict(g, ignition_window_s=True),
                      headers=HEADERS)
    assert y.status_code == 200
    m = y.get_json()['motor']
    for ad in ('closure_joint', 'feed_water_hammer', 'igniter_sizing'):
        assert m[ad]['status'] == 'modelled', ad
    assert kotu.status_code == 422
    assert kotu.get_json()['invalid_fields'][0]['field'] == \
        'ignition_window_s'
