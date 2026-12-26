"""V310 / SAYI-SIVI K8 — eski kurum aralığının iki yanında motor aynı kuralda.

Karar K8 (22 Ara), ölçüm aralığının dışında "tahmin" gösterip hükmü kurumsuz
uca bırakıyordu. Karar Z1 (26 Ara 2026) onu kapsar: kurum direnci hiçbir
sayıya girmez. Burada 40 ve 42 bar (eski aralığın alt ucu 41 bar) motor
yanıtında, astar katmanında ve uyarıda kıyaslanır.
"""

import copy

import pytest

from hrma.analysis.regen_cooling import RegenCooling
from tests.test_v310_sayi_sivi_k7 import _yanit


#: Hız hedefi girilince HRMA kanal aramaz; iki basınçta aynı kanal çözülür.
AYNI_KANAL = dict(nozzle_expansion_ratio=9, coolant_velocity_target=40)


@pytest.fixture(scope='module')
def icinde():
    return _yanit(chamber_pressure=42, **AYNI_KANAL)


@pytest.fixture(scope='module')
def disinda():
    return _yanit(chamber_pressure=40, **AYNI_KANAL)


def test_kenarin_iki_yaninda_aki_ve_cidar_surekli(icinde, disinda):
    a, b = icinde['cooling_system'], disinda['cooling_system']
    for k in ('channel_width_mm', 'channel_height_mm'):
        assert a[k] == pytest.approx(b[k], rel=1e-9), k
    # Bartz: q ~ P_c^0,8; sıcak cidar farkı biraz azaltır.
    oran = a['peak_heat_flux'] / b['peak_heat_flux']
    assert 1.0 < oran <= (42.0 / 40.0) ** 0.8 * 1.005
    assert 0.0 < (a['wall_temperature_solved_K']
                  - b['wall_temperature_solved_K']) < 30.0
    for c in (a, b):
        assert 'wall_temperature_display_label' not in c
        assert c['carbon_deposit']['status'] == 'not_credited'


def test_hukum_ve_astar_marsin_kendi_cidarindan(disinda):
    cs = disinda['cooling_system']
    mi = copy.deepcopy(disinda['thermal_protection']['station_march'][
        'march_inputs'])
    mi['motor_data'].pop('carbon_deposit_context')
    tepe = RegenCooling(**mi).solve()['summary']['max_wall_hot_K']
    assert cs['wall_temperature_solved_K'] == pytest.approx(tepe, abs=0.01)
    assert tepe > 800.0
    assert cs['wall_temperature_limit_status'] == 'EXCEEDED'
    a = disinda['structural_analysis']['chamber_structure']['wall_layers'][0]
    assert a['max_temperature_K'] == pytest.approx(tepe, abs=0.01)
    assert a['verdict'] != 'pass'


def test_kurum_uyarisi_yok(icinde, disinda):
    for m in (icinde, disinda):
        assert not [w['code'] for w in m['input_warnings']
                    if 'deposit' in w['code'] or 'spall' in w['code']]
        cs = m['cooling_system']
        assert cs['gas_side_conductance_throat'] == cs['bartz_coefficient']
