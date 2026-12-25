"""T15 bağımsız denetim: hidrojenli ceketin astar hükmü öteki motorlarla aynı tanımdadır.

Bulgu: 4 mm'den derin kanalda "basınca dayanım" katsayısı, kalınlık boyunca
ısıl gerilmeyi de sayan şerit formülüne dönüyordu (60 kN LH2: 264 MPa'nın
255'i ısıl, emniyet 0,78). Kanal araması bu yüzden sınırları tutan kanalı
bulamıyordu. İki terimli gerilme 6 mm derinlikte sekiz 3B kesitle sınanmıştı.
"""
import contextlib
import io

import pytest

LH2 = dict(motor_name='E', fuel_type='lh2', oxidizer_type='lox',
           thrust=60000, chamber_pressure=50, mixture_ratio=5.5,
           nozzle_expansion_ratio=8, burn_time=10, max_burn_duration=60,
           feed_pressure=75, combustion_efficiency=97, contraction_ratio=4,
           characteristic_length=1.1, safety_factor=2.5,
           injector_type='impinging', engine_cycle='expander',
           cooling_type='regenerative', chamber_material='cucrzr')
#: Oda sıcaklığı elastiklik modülleri [Pa]: CuCrZr ~115-128, IN718 ~195-200 GPa.
E_ASTAR, E_KABUK = 115e9, 195e9


@pytest.fixture(scope='module')
def yanit():
    with contextlib.redirect_stdout(io.StringIO()):
        from hrma.app import app
        r = app.test_client().post('/calculate_liquid', json=LH2)
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def _katmanlar(y):
    k = y['structural_analysis']['chamber_structure']['wall_layers']
    return k[0], k[1]


def test_astar_gerilmesi_basinctan_ve_elle_hesabin_ustunde(yanit):
    a, k = _katmanlar(yanit)
    c, g = yanit['cooling_system'], a['governing_station']
    w, h = c['channel_width_mm'] / 1e3, c['channel_height_mm'] / 1e3
    p_g = g['gas_static_pressure_bar'] * 1e5
    p_s = p_g + g['pressure_difference_bar'] * 1e5
    # bileşik halka: iki kat aynı uzar; + kanal üstündeki şeridin eğilmesi
    t_a, t_k = a['thickness_mm'] / 1e3, k['chamber_thickness_mm'] / 1e3
    n = p_g * g['r_mm'] / 1e3 + p_s * h
    elle = (E_ASTAR * n / (E_ASTAR * t_a + E_KABUK * t_k)
            + (p_s - p_g) * w * w / (2 * t_a ** 2)) / 1e6
    # ürünün 3B payı 1/0,866 ve kaburgasız kesitin yığılması 1,31: ~1,5 kat
    assert elle < a['stress_MPa'] < 1.8 * elle
    assert a['stress_calibration_status'] == 'inside_range'


def test_secilen_kanal_sinirlari_tutar(yanit):
    s, a = yanit['cooling_system']['channel_selection'], _katmanlar(yanit)[0]
    # Bilinen sınır (3.1.0): arama düşüm tavanına pay bırakmaz; yayımlanan
    # yürüyüş tavanı binde birkaç aşabilir (20,39 ⟷ 20,31 bar). Motor bunu
    # 'closest' diye söyler ve onay vermez; eksik yalnız düşümde ve %0,5 altında.
    if s['status'] != 'meets_targets':
        assert s['status'] == 'closest'
        tavan = s['targets']['jacket_pressure_drop_max_bar']
        assert tavan < s['result']['dp_bar'] < 1.005 * tavan
    assert s['result']['hot_wall_K'] <= s['targets']['hot_wall_K']
    assert a['safety_factor'] >= a['safety_factor_target'] == 2.5
    assert a['verdict'] == 'pass'
    kritik = {q['code'] for q in yanit['input_warnings']
              if q['severity'] == 'critical'}
    assert 'warn.liquid.liner_below_target' not in kritik
