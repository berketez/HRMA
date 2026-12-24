"""V310 / SAYI-MARŞ 2 — metan/hidrojen marşı çizilen çanda, ceketin sonunda
kesik.

Ceket genişleme 6'da (``REGEN_JACKET_EPS_MAX``) biter, nozul devam eder.
3.0.7'ye kadar marş boğazdan genişleme 6'ya giden 15 derecelik bir koniydi;
çan aynı yarıçapa çok daha kısa boyda ulaşır. Beklenen sayılar bağımsız
marştan (Jackson 1979 + CoolProp, ``tests/support/bagimsiz_mars.py``).
"""

import math

import numpy as np
import pytest

from hrma.analysis.regen_cooling import RegenCooling
from hrma.app import app
from hrma.engines.liquid_rocket_engine import REGEN_JACKET_EPS_MAX
from tests.support.bagimsiz_mars import can, mars, urun

METAN = dict(
    motor_name='M', fuel_type='methane', oxidizer_type='lox', thrust=50000,
    chamber_pressure=100, mixture_ratio=3.2, nozzle_expansion_ratio=15,
    max_burn_duration=60, combustion_efficiency=97, contraction_ratio=4,
    characteristic_length=1.1, safety_factor=2.5, injector_type='impinging',
    engine_cycle='gas_generator', cooling_type='regenerative',
    chamber_material='cucrzr')
MARS = dict(
    chamber_pressure=1e7, chamber_temperature=3500.0, gamma=1.15,
    molecular_weight=21.0, throat_diameter=0.064, coolant='methane',
    coolant_mdot=4.0, coolant_inlet_temp=115.0, coolant_inlet_pressure=1.5e7,
    n_channels=60, channel_width=2e-3, channel_height=3e-3,
    wall_material='cucrzr')


def _yanit(**ek):
    r = app.test_client().post('/calculate_liquid', json=dict(METAN, **ek))
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def _ceket(d):
    return d['cooling_system']['regen_supercritical']


@pytest.fixture(scope='module')
def metan():
    return _yanit()


def test_ceket_cizilen_canda_genisleme_altida_biter(metan):
    sc = _ceket(metan)
    u, _ = urun(sc['march_inputs'])
    p = np.array(metan['nozzle_contour']['points']) * 1e3
    r_son = metan['nozzle_angles']['throat_diameter_mm'] / 2 * math.sqrt(
        REGEN_JACKET_EPS_MAX)
    assert u['r_mm'][-1] == pytest.approx(r_son, rel=1e-9)
    z = np.interp(r_son, *p[np.argmin(p[:, 1]):, ::-1].T)
    assert u['x_mm'][-1] == pytest.approx(z, rel=1e-6)
    assert u['x_mm'][-1] < p[-1, 0]
    assert u['jacket_end_area_ratio'] == sc['jacket_expansion_ratio'] == 6.0
    assert u['nozzle_exit_area_ratio'] == pytest.approx(15.0)
    ic = np.array(u['x_mm']) >= 0
    assert np.array(u['r_mm'])[ic] == pytest.approx(
        np.interp(np.array(u['x_mm'])[ic], p[:, 0], p[:, 1]), rel=1e-6)


@pytest.mark.parametrize('ek', [
    {}, {'nozzle_expansion_ratio': 5}, {'nozzle_type': 'conical'},
    dict(engine_cycle='pressure_fed', thrust=20000, chamber_pressure=50,
         feed_pressure=90, nozzle_expansion_ratio=12)])
def test_bagimsiz_marsla_ayni(ek):
    d = _yanit(**ek)
    mi = _ceket(d)['march_inputs']
    u, sayi = urun(mi)
    b = mars(mi, np.array(u['x_mm']) / 1e3, ek.get('nozzle_type', 'bell_80'),
             d['nozzle_angles']['exit_diameter_mm'] / 2e3)
    for ad, deger in sayi.items():
        if deger is not None:
            assert deger == pytest.approx(b[ad], rel=1e-3), ad


def test_hidrojen_bagimsiz_marsla_ayni():
    mi = dict(MARS, coolant='hydrogen', coolant_inlet_temp=25.0,
              coolant_mdot=2.7, chamber_pressure=5e6, molecular_weight=12.6,
              gamma=1.17, throat_diameter=0.1017, n_channels=72,
              coolant_inlet_pressure=1e7, channel_height=6e-3,
              exit_diameter=0.1017 * math.sqrt(12.0), expansion_ratio=6.0,
              wall_thickness=1e-3, wall_roughness=3.2e-6,
              motor_data={'chamber_diameter': 0.2034,
                          'nozzle_type': 'bell_80'})
    u, sayi = urun(mi)
    b = mars(mi, np.array(u['x_mm']) / 1e3, 'bell_80')
    for ad, deger in sayi.items():
        if deger is not None:
            assert deger == pytest.approx(b[ad], rel=1e-3), ad


def test_ceket_nozulun_tamamini_kapliyorsa_kesme_yok():
    md = {'chamber_diameter': 0.128, 'nozzle_type': 'bell_80'}
    de = 0.064 * math.sqrt(5.0)
    a = RegenCooling(exit_diameter=de, motor_data=md, **MARS).solve()
    b = RegenCooling(exit_diameter=de, expansion_ratio=5.0, motor_data=md,
                     **MARS).solve()
    assert a == b
    assert 'jacket_end_area_ratio' not in b


def test_konide_cikis_capi_sonucu_degistirmez():
    """Koni kesilince aynı konidir: iki kurulum aynı sayıyı verir."""
    md = {'chamber_diameter': 0.128, 'nozzle_type': 'conical'}
    kisa = RegenCooling(expansion_ratio=6.0, motor_data=md, **MARS).solve()
    kesik = RegenCooling(exit_diameter=0.064 * math.sqrt(15.0),
                         expansion_ratio=6.0, motor_data=md, **MARS).solve()
    assert kesik['summary']['total_heat_W'] == pytest.approx(
        kisa['summary']['total_heat_W'], rel=1e-9)
    assert kesik['x_mm'] == pytest.approx(kisa['x_mm'], rel=1e-9)


def test_ceket_nozuldan_uzun_istenirse_adiyla_soylenir():
    md = {'chamber_diameter': 0.128, 'nozzle_type': 'bell_80'}
    u = RegenCooling(exit_diameter=0.064 * math.sqrt(8.0),
                     expansion_ratio=12.0, motor_data=md, **MARS).solve()
    z, _, _ = can(0.064, 0.032, 0.032 * math.sqrt(8.0), 'bell_80')
    assert u['x_mm'][-1] == pytest.approx(z[-1] * 1e3, rel=1e-6)
    assert any('JACKET LENGTH' in w and '12' in w
               for w in u['summary']['warnings'])


def test_guverte_metan_motorunda_ayni_marsi_kurar(metan):
    mi = _ceket(metan)['march_inputs']
    r = app.test_client().post('/api/regen-cooling', json={
        'chamber_pressure': mi['chamber_pressure'] * 1e-5,
        'chamber_temperature': mi['chamber_temperature'],
        'throat_diameter': mi['throat_diameter'], 'coolant': 'methane',
        'expansion_ratio': mi['expansion_ratio'],
        'wall_material': mi['wall_material'],
        'n_channels': mi['n_channels'], 'engine_march': mi})
    g = r.get_json()
    assert r.status_code == 200, g
    assert g['engine_march_comparison']['status'] == 'same_inputs'
    assert g['cooling']['summary']['total_heat_W'] == _ceket(metan)[
        'summary']['total_heat_W']


def test_kunye_nozulun_devam_ettigini_soyler(metan):
    not_ = _ceket(metan)['model_note']
    assert 'bell_80' in not_ and 'at area ratio 6' in not_
    assert 'continues to area ratio 15' in not_
