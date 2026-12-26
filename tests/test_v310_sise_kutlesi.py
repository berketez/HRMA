# -*- coding: utf-8 -*-
"""Sıvı motorda basınçlandırma şişesi ve gazı uçan kütlededir (T1, D23A-B372).

Beklenti bağımsız kapalı formdan: gaz kütlesi depolanan gazın enerji
dengesinden (Sutton & Biblarz 9. baskı, Böl. 6), şişe ince cidarlı küreden
(m = 1,5·ρ·p·V/σ).
"""
import contextlib
import io
import math
import warnings

import pytest

from hrma.analysis import flight_vehicle as fv
from tests.support.kabul_sayfa_yukleri import SAYFA_YUKLERI

GOVDE = dict(engine_cycle='pressure_fed', chamber_pressure=30, thrust=3000,
             feed_pressure=50, cooling_type='ablative', mixture_ratio=2.4,
             nozzle_expansion_ratio=5, injector_pressure_drop=6,
             injector_elements=12, max_burn_duration=10, max_wall_temp='',
             pressurization_type='helium', include_plots=False)


@pytest.fixture(scope='module')
def sonuc():
    from hrma.app import app
    app.config['TESTING'] = True
    with contextlib.redirect_stdout(io.StringIO()), \
            warnings.catch_warnings():
        warnings.simplefilter('ignore')
        r = app.test_client().post('/calculate_liquid', json=dict(
            SAYFA_YUKLERI['liquid'], **GOVDE))
    assert r.status_code == 200, r.get_data()[:300]
    return r.get_json()


def _kalemler(v):
    return {k['key']: k['mass_kg'] for k in v['engine_inert_mass_items']}


def test_sise_ve_gaz_ucan_kutlede(sonuc):
    v = fv._normalize_liquid(sonuc)
    k = _kalemler(v)
    assert v['engine_inert_mass'] == pytest.approx(sum(k.values()), rel=1e-12)
    assert 'pressurant bottle' in v['engine_inert_mass_note']
    # Motorun kendi kuru kütlesi (itki/ağırlık) değişmez.
    assert k['engine_dry'] == pytest.approx(
        sonuc['design_summary']['masses']['engine_mass_kg'], rel=1e-9)
    # Gaz: izotermal alt sınır ile adyabatik (k = 5/3) üst sınır arasında.
    p0, r_he, t0 = 200e5, 8314.462618 / 4.002602, 293.15
    alt = 0.0
    for ad in ('oxidizer_tank', 'fuel_tank'):
        t = sonuc['propellant_tanks'][ad]
        p = t['structural']['pressure_rating'] * 1e5
        hacim = t['propellant_data']['volume_required'] / 1e3
        alt += p * hacim / (r_he * t0) / (1 - p / p0)
    assert 0.95 * alt <= k['pressurant_gas'] <= 1.25 * 5 / 3 * alt
    # Şişe: küre, t = p·r/(2σ), σ = 950 MPa / 3,5 (Ti-6Al-4V kopma, AIAA
    # S-080 patlama katsayısı); helyumun Z'si 200 bar'da 1,095 (NIST).
    sigma, z = 950e6 / 3.5, 1.095
    v_sise = k['pressurant_gas'] * z * r_he * t0 / p0
    r = (3 * v_sise / (4 * math.pi)) ** (1 / 3)
    t = p0 * r / (2 * sigma)
    assert k['pressurant_bottle'] == pytest.approx(
        4430.0 * 4 / 3 * math.pi * ((r + t) ** 3 - r ** 3), rel=0.02)


def test_agirlik_merkezi_yerlesimi_kapanir(sonuc):
    v = fv.build_flight_vehicle(sonuc, 'liquid') if hasattr(
        fv, 'build_flight_vehicle') else None
    if v is None:
        from hrma.app import app
        v = app.test_client().post('/api/flight-vehicle', json={
            'source': 'results', 'motor_type': 'liquid',
            'results': sonuc}).get_json()['vehicle']
    yer, sebep = fv.mass_layout('liquid', sonuc, v)
    assert sebep is None
    assert yer['dry_total_kg'] == pytest.approx(v['engine_inert_mass'],
                                                rel=1e-9)
    x = {k['key']: k['x_from_tail_m'] for k in yer['inert']}
    alt, ust = sorted((x['tank_structure.oxidizer_tank'],
                       x['tank_structure.fuel_tank']))
    assert alt < x['pressurant_bottle'] == x['pressurant_gas'] < ust


def test_gaz_yayimlanmadiysa_adiyla_sayilmadi(sonuc):
    y = dict(sonuc, feed_system=dict(sonuc['feed_system'],
                                     pressurization={}))
    v = fv._normalize_liquid(y)
    assert 'pressurant_bottle' not in _kalemler(v)
    assert {'key': 'pressurant_bottle', 'mass_kg': None} \
        in v['vehicle_items_not_in_engine']
    assert 'pressurant bottle and gas' in v['engine_inert_mass_note']


def test_kendi_buhariyla_basinclanan_tankta_sise_yok(sonuc):
    y = dict(sonuc, feed_system=dict(sonuc['feed_system'], pressurization={
        'type': 'autogenous'}))
    v = fv._normalize_liquid(y)
    assert 'pressurant_bottle' not in _kalemler(v)
    assert all(k['key'] != 'pressurant_bottle'
               for k in v['vehicle_items_not_in_engine'])


def test_motor_aramasi_iki_kez_saymaz():
    """Şişe hem araçta hem arama kaleminde: toplam tek sayım."""
    import inspect
    from hrma.design_space import candidates
    govde = inspect.getsource(candidates)
    assert "kalemler += [k for k in ek if k['key'] not in var]" in govde
