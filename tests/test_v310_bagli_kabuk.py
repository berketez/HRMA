"""SAYI/H1 (karar B28-1) — kaburgalarla astara bağlı dış kabuğun yükü.

Beklenen kuvvetler burada istasyondan elle kurulur: N = p_gaz·r_gaz +
p_soğutucu·h; ürün yalnız sonucu verir. 3B kanıtı kayıtlı dosyadan okunur.
"""
import json
import math
from pathlib import Path

import pytest

from hrma.analysis import closeout_wall as cw
from tests.test_v310_sayi_sivi_k7 import ORNEK


def _yanit(**ek):
    from hrma.app import app
    r = app.test_client().post('/calculate_liquid', json=dict(ORNEK, **ek))
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    return r.get_json()


def _katman(d, rol='liner'):
    return next(k for k in d['structural_analysis']['chamber_structure'][
        'wall_layers'] if k['role'] == rol)

KANIT = (Path(__file__).resolve().parents[1]
         / 'docs/scofield/raw/OH/V310/bit-sivi-sogutma')
F1 = dict(fuel_type='rp1', thrust=6672332.4, chamber_pressure=70,
          mixture_ratio=2.27, nozzle_expansion_ratio=16, contraction_ratio=1.6,
          engine_cycle='gas_generator')


@pytest.fixture(scope='module')
def y():
    return _yanit()


def test_3b_dengesi_ve_guvenli_taraf():
    from tests.support.kanit import kanit_gerekli
    d = json.loads(kanit_gerekli(KANIT / 'kabuk_3b.json').read_text(
        encoding='utf-8'))
    assert len(d) >= 9
    assert max(q['t_kabuk_astar'] for q in d) >= 14
    for q in d:
        assert q['denge'] == pytest.approx(1.0, abs=0.03)
        N, t, w, p = q['N_kN_m'] * 1e3, q['t_mm'] * 1e-3, q['w_mm'] * 1e-3, \
            q['p_sogutucu_bar'] * 1e5
        sig = cw.closeout_stress_pa(t, N, p, w, q['r_ic_mm'] * 1e-3) / 1e6
        assert max(q['vm_zar_egilme']) <= sig
        assert sig == pytest.approx(
            N / t / 1e6 * (1 + t / (2 * q['r_ic_mm'] * 1e-3))
            + p * w * w / (2 * t * t) / 1e6)


def test_gereken_et_ters_islevi():
    t = cw.required_thickness_m(400e6, 1.2e6, 15e6, 3e-3, .2)
    assert 1.2e6 / t * (1 + t / .4) + 15e6 * 9e-6 / (2 * t * t) == \
        pytest.approx(400e6)
    assert cw.required_thickness_m(2e6, 1.2e6, 15e6, 3e-3, .2) == math.inf


def test_hazne_eti_her_istasyonu_tutar():
    # 0,30 m'de 6 mm, 0,51 m'de 5 mm gerekir; hazne kabuğu 0,50 m'de.
    ic, dis = (.30, 6e-3), (.51, 5e-3)
    t = cw.reference_thickness_m([ic, dis], .50, 2e-3)
    assert t == pytest.approx(6e-3 * .5 / .3)
    assert cw.reference_thickness_m([dis], .50, 2e-3) == pytest.approx(
        5e-3 + .01 / 3)
    k = {'thickness_mm': t * 1e3, 'thickness_rule': 'local_radius',
         'minimum_thickness_mm': 2.0, 'inner_radius_mm': 500.0}
    assert cw.closeout_thickness_mm(k, 300.0) >= 6.0 - 1e-9
    assert cw.closeout_thickness_mm(k, 510.0) >= 5.0 - 1e-9


def test_emniyet_elle_hesapla_ayni(y):
    k = _katman(y, 'closeout')
    assert k['load_model'] == 'bonded_lands'
    g = k['governing_station']
    h = y['cooling_system']['channel_height_mm']
    w = y['cooling_system']['channel_width_mm']
    p = k['coolant_pressure_bar'] / 10.0                        # MPa
    N = g['gas_static_pressure_bar'] / 10.0 * g['r_mm'] + p * h  # N/mm
    t = g['thickness_mm']
    r_ic = g['r_mm'] + _katman(y)['thickness_mm'] + h
    sig = N / t * (1 + t / (2 * r_ic)) + p * w * w / (2 * t * t)
    assert g['hoop_load_kN_m'] == pytest.approx(N, rel=1e-9)
    assert k['stress_MPa'] == pytest.approx(sig, rel=1e-9)
    assert k['safety_factor'] == pytest.approx(
        k['yield_at_temperature_MPa'] / sig, rel=1e-9)


def test_kaburga_cekmesi_elle(y):
    k, cs = _katman(y, 'closeout'), y['cooling_system']
    a = _katman(y)
    r = y['throat_diameter_mm'] / 2 + a['thickness_mm']
    s = 2 * math.pi * r / cs['cooling_channels'] - cs['channel_width_mm']
    sig = k['coolant_pressure_bar'] / 10.0 * cs['channel_width_mm'] / s
    assert k['land_tension_MPa'] == pytest.approx(sig, rel=2e-2)
    assert k['land_safety_factor'] >= 2.5


def test_buyuk_motorda_cikis_kabugu_incelir():
    d = _yanit(**F1)
    k = _katman(d, 'closeout')
    # Eski kural: bütün soğutucu basıncı çıkış yarıçapında.
    r_e = d['exit_diameter_mm'] / 2
    izin = k['yield_at_temperature_MPa'] / 2.5
    p = k['coolant_pressure_bar'] / 10.0
    eski = p * r_e / (izin - p)
    assert eski > 40.0
    assert k['required_thickness_hoop_mm'] < 0.5 * eski
    assert k['verdict'] == 'pass' and k['safety_factor'] >= 2.5
    # Çıkışta et, oradaki yükü (p_gaz orada düşük) hedefle taşır.
    t_e = cw.closeout_thickness_mm(k, r_e + 5.0)
    N = 0.1 * r_e + p * d['cooling_system']['channel_height_mm']
    assert N / t_e <= izin


def test_kullanici_eti_degismez():
    k = _katman(_yanit(closeout_thickness=2.5), 'closeout')
    assert k['thickness_mm'] == k['throat_thickness_mm'] == 2.5
