"""V310 / SAYI-SIVI K11 — astar hükmü ikiye ayrılır (güvenlik).

3.0.7 kanal şeridi + kalınlık boyunca ısıl gerilmeyle astara 61 MPa ve
"uygun" (emniyet 4,29 / 4,01) diyordu; 3B elastik hesap basınçta 2,44 / 2,24
veriyor. Basınca dayanım artık zar + eğilme gerilmesinden, genleşme farkı
ayrı satırdan (oturma katsayısı), çevrim ömrü kendi ucundan.

``_elle``: iki bilinmeyen (ε_θ, ε_z) elle yok edilmiş kapalı çözüm; ürünün
işlevi (``liner_life.closed_form_stress``) çağrılmaz.
"""

import math
from pathlib import Path

import pytest

from hrma.app import app
from hrma.data.materials_db import get_material
from tests.test_v310_sayi_sivi_k7 import ORNEK

#: 3B taramanın verdiği alt uç (A8, 78 kesit): kapalı form / 3B en az 0,866.
C_M, C_B, BANT = 1.310, 0.777, 0.866


def _yanit(**ek):
    # Hız hedefi girilince kanal aranmaz (SAYI/H1): bu testlerin 3B kıyası
    # 3 x 2 mm kanal içindir.
    r = app.test_client().post('/calculate_liquid', json=dict(
        dict(ORNEK, coolant_velocity_target=40), **ek))
    assert r.status_code == 200
    return r.get_json()


def _katman(d, rol='liner'):
    return next(k for k in d['structural_analysis']['chamber_structure'][
        'wall_layers'] if k['role'] == rol)


def _elle(d):
    a, k, cs = _katman(d), _katman(d, 'closeout'), d['cooling_system']
    g, n = a['governing_station'], cs['cooling_channels']
    t = a['thickness_mm']
    w, h, r = cs['channel_width_mm'], cs['channel_height_mm'], g['r_mm']
    # SAYI/K13: astara ortak olan kabuk o kesitteki ettir; taban 2 mm ya da
    # astarın hedefi için yükseltilen levhadır (aynı kayıtta).
    tc = (k['thickness_mm'] if k['thickness_rule'] == 'uniform' else max(
        k['minimum_thickness_mm'],
        k['thickness_mm'] * (r + t + h) / k['inner_radius_mm']))
    pg = g['gas_static_pressure_bar'] * 0.1
    pc = a['coolant_pressure_bar'] * 0.1
    m1, m2 = get_material(a['material_key']), get_material(k['material_key'])
    e1, v1 = m1['elastic_modulus'] / 1e6, m1['poisson_ratio']
    e2, v2 = m2['elastic_modulus'] / 1e6, m2['poisson_ratio']
    d1, d2, b = e1 / (1 - v1**2), e2 / (1 - v2**2), 2 * math.pi / n
    s1, s2 = t * b * (r + t / 2), tc * b * (r + t + h + tc / 2)
    sk = h * (b * (r + t) - w)
    q = (s1 * d1 * v1 + s2 * d2 * v2) / (s1 * d1 + sk * e1 + s2 * d2)
    et = C_M * (pg * r + pc * h) / (t * d1 * (1 - v1 * q)
                                    + tc * d2 * (1 - v2 * q))
    zar, eks = d1 * et * (1 - v1 * q), d1 * et * (v1 - q)
    orta = C_B * (pc - pg) * w**2 / (4 * t**2)

    def vm(x):
        return math.sqrt(x * x + eks * eks - x * eks)
    return max(vm(zar + orta), vm(zar - orta), vm(zar - 2 * orta),
               vm(zar + 2 * orta)) / BANT


@pytest.fixture(scope='module')
def ornek():
    # 2,5 mm: kabuğun kendi gereği. Boş bırakılsa HRMA astarın hedefi için
    # 3,0 mm seçer (SAYI/B27; tests/test_v310_sayi_mars_kabuk.py).
    return _yanit(closeout_thickness=2.5)


def test_basinc_gerilmesi_elle_hesapla_ayni(ornek):
    a = _katman(ornek)
    assert a['stress_MPa'] == pytest.approx(_elle(ornek), rel=1e-3)
    assert a['safety_factor'] == pytest.approx(
        a['yield_at_temperature_MPa'] / a['stress_MPa'], rel=1e-9)
    # B27'de marş çizilen nozula geçti: astar 2,216 → 2,239 (_elle ile aynı).
    assert a['safety_factor'] == pytest.approx(2.239, rel=5e-3)
    # 3B'nin (2,44) güvenli tarafında, eski 4,29'un çok altında.
    assert a['safety_factor'] < 2.44 < a['strip_model']['safety_factor']


def test_hukum_iki_satir(ornek):
    a = _katman(ornek)
    assert a['verdict_scope'] == 'pressure_strength'
    assert a['verdict'] == 'below_target'
    assert a['cycle_life']['verdict'] == 'not_evaluated'
    assert a['cycle_life']['endpoint'] == '/api/liner-life'
    # P + ısıl hükme girmez; oturma katsayısı ayrı yayımlanır.
    assert a['stress_primary_plus_secondary_mpa'] > 3 * a['stress_MPa']
    assert a['shakedown_factor'] > 0
    assert a['stress_calibration_status'] == 'inside_range'
    s = ornek['structural_analysis']['chamber_structure']
    assert 'liner_closeout_thermal_expansion_mismatch' not in s[
        'wall_layers_not_modelled']
    assert 'low_cycle_fatigue' in s['wall_layers_not_modelled']


def test_hedefin_altindaki_astar_uyarisi_dogru_careyi_soyler(ornek):
    u = {w['code']: w for w in ornek['input_warnings']}
    w = u['warn.liquid.liner_below_target']
    assert w['severity'] == 'critical'
    assert w['params']['safety_factor'] == pytest.approx(2.239, abs=0.01)
    # Metnin üç çaresi de emniyeti gerçekten artırır; astarı inceltmek
    # (3.0.7 metninin öğüdü) düşürür.
    taban = _katman(ornek)['safety_factor']
    ince = dict(closeout_thickness=2.5)
    for ek in (dict(closeout_thickness=3.0), dict(cooling_channel_width=2.0),
               dict(contraction_ratio=3.0)):
        assert _katman(_yanit(**(ince | ek)))['safety_factor'] > taban + 0.1, ek
    assert _katman(_yanit(chamber_wall_thickness=0.7, **ince))[
        'safety_factor'] < taban
    js = (Path(__file__).resolve().parents[1] / 'hrma' / 'static' / 'js'
          / 'i18n_common.js').read_text(encoding='utf-8')
    metin = [q for q in js.splitlines()
             if "'warn.liquid.liner_below_target'" in q]
    assert len(metin) == 2
    assert 'thicker closeout' in metin[0] and 'thinner' not in metin[0]
    assert 'kalın dış kabuk' in metin[1] and 'ince astar' not in metin[1]


def test_kalin_kabukla_ornek_hedefi_tutar():
    a = _katman(_yanit(closeout_thickness=3.0))
    assert a['verdict'] == 'pass'
    assert a['safety_factor'] == pytest.approx(2.550, rel=5e-3)


def test_sinanmamis_olcude_hukum_gevsemez():
    """5 mm astar 3B taramanın dışında: iki formülün küçüğü hükümdür."""
    d = _yanit(chamber_wall_thickness=5, thrust=10000, mixture_ratio=2.3,
               engine_cycle='pressure_fed', nozzle_expansion_ratio=8)
    a = _katman(d)
    t = a['two_term_model']
    assert t['governs'] is False
    assert 'liner_thickness_mm' in t['stress_calibration_outside']
    assert a['safety_factor'] < t['safety_factor']
    assert a['verdict'] in ('below_target', 'fail')


def test_ceketsiz_motorda_katman_yok():
    d = _yanit(cooling_type='film_cooling', film_cooling_percent=8,
               engine_cycle='pressure_fed')
    assert not d['structural_analysis']['chamber_structure'].get(
        'wall_layers')
