"""V310 / SAYI-SIVI K8 — kurum tabakası ölçüm aralığının dışında (motor uçu).

Karar K8: gösterilen cidar kenar değeriyle ve "tahmin" etiketiyle; emniyet
hükmünü kurumsuz uç belirler. Marşın kendi bekçisi
tests/test_v310_uzay_onarim_cidar.py'dedir; burada kural motor yanıtında,
astar katmanında ve uyarıda sınanır. Bağımsız uç: aynı marş, kurum bağlamı
çıkarılmış girdiyle (R_d = 0) doğrudan ``RegenCooling``.
"""

import copy

import pytest

from hrma.analysis.regen_cooling import RegenCooling
from tests.test_v310_sayi_sivi_k7 import _yanit


#: 4c9f12313: hız hedefi girilince HRMA kanal aramaz. Buradaki kural aynı
#: kanalın ölçüm aralığının iki yanındaki hâlidir; aranan kanal iki basınçta
#: başka seçilir (hüküm kurumsuz cidara baktığı için 40 barda daha dar) ve
#: "sıçrama" kanalın farkı olurdu.
AYNI_KANAL = dict(nozzle_expansion_ratio=9, coolant_velocity_target=40)


@pytest.fixture(scope='module')
def icinde():
    return _yanit(chamber_pressure=42, **AYNI_KANAL)


@pytest.fixture(scope='module')
def disinda():
    """Oda basıncı SP-125 verisinin alt ucunun (41 bar) altında."""
    return _yanit(chamber_pressure=40, **AYNI_KANAL)


def _kurumsuz(d):
    mi = copy.deepcopy(d['thermal_protection']['station_march'][
        'march_inputs'])
    mi['motor_data'].pop('carbon_deposit_context')
    return RegenCooling(**mi).solve()['summary']


def test_hukum_kurumsuz_uc_gosterilen_tahmin(icinde, disinda):
    a, b = icinde['cooling_system'], disinda['cooling_system']
    for k in ('channel_width_mm', 'channel_height_mm'):
        assert a[k] == pytest.approx(b[k], rel=1e-9), k
    assert a['wall_temperature_display_label'] == 'measured_range'
    assert a['wall_temperature_solved_K'] == a['wall_temperature_display_K']
    assert b['wall_temperature_display_label'] == 'estimate'
    assert b['wall_temperature_solved_K'] == pytest.approx(
        _kurumsuz(disinda)['max_wall_hot_K'], abs=0.01)
    # Gösterilen cidar kenarda sıçramaz; hüküm ondan düşük olamaz.
    assert b['wall_temperature_display_K'] == pytest.approx(
        a['wall_temperature_display_K'], abs=15.0)
    assert b['wall_temperature_solved_K'] > \
        b['wall_temperature_display_K'] + 100.0


def test_limit_ve_astar_hukmu_tahmini_okumaz(disinda):
    cs = disinda['cooling_system']
    assert cs['wall_temperature_display_K'] < 800.0 < \
        cs['wall_temperature_solved_K']
    assert cs['wall_temperature_limit_status'] == 'EXCEEDED'
    a = disinda['structural_analysis']['chamber_structure']['wall_layers'][0]
    assert a['max_temperature_K'] == pytest.approx(
        cs['wall_temperature_solved_K'], abs=0.01)
    assert a['verdict'] != 'pass'


def test_uyari_iki_sayiyi_da_yazar(icinde, disinda):
    kod = 'warn.liquid.carbon_deposit_estimate'
    assert kod not in [w['code'] for w in icinde['input_warnings']]
    u = [w for w in disinda['input_warnings'] if w['code'] == kod]
    assert len(u) == 1
    cs = disinda['cooling_system']
    assert u[0]['params']['estimate_K'] == pytest.approx(
        cs['wall_temperature_display_K'], abs=1.0)
    assert u[0]['params']['verdict_K'] == pytest.approx(
        cs['wall_temperature_solved_K'], abs=1.0)


def test_toplu_zincir_aralik_disinda_kurum_saymaz(icinde, disinda):
    ic, dis = (d['cooling_system'] for d in (icinde, disinda))
    assert ic['carbon_deposit']['resistance_throat_m2K_W'] > 0
    assert dis['carbon_deposit']['resistance_throat_m2K_W'] == 0
    assert dis['gas_side_conductance_throat'] == dis['bartz_coefficient']
