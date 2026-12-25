"""V310 / SAYI-MARŞ 3 — boş bırakılan dış kabuk astarın hedefini de tutar.

HRMA boş alanda yalnız kabuğun çember gerilmesine bakıp 2,5 mm seçiyor, sonra
kendi astarına "basınca dayanım hedefin altında" diyordu. Kalınlık artık iki
koşulu da tutan en ince standart levhadır. Astar gerilmesi ``_elle`` ile
(iki bilinmeyenli kapalı çözüm, ürün işlevi çağrılmaz) sınanır.
"""

import re
from pathlib import Path

import pytest

from hrma.engines.liquid_rocket_engine import (
    LINER_TWO_TERM_RANGE, STANDARD_WALL_THICKNESS_MM)
from tests.test_v310_sayi_sivi_k11 import _elle, _katman, _yanit

# Geniş kanal, ince astar, yüksek basınç: kanal üstü eğilme kabuktan bağımsız.
KISA = {'contraction_ratio': 8, 'cooling_channel_width': 3.5,
        'chamber_wall_thickness': 0.7, 'chamber_pressure': 120}


def _kod(d):
    return {w['code']: w for w in d['input_warnings']}


@pytest.fixture(scope='module')
def bos():
    return _yanit()


@pytest.fixture(scope='module')
def yetmeyen():
    return _yanit(**KISA)


def test_iki_kosulu_tutan_en_ince_standart_levha(bos):
    k, a = _katman(bos, 'closeout'), _katman(bos)
    t = k['thickness_mm']
    assert t in STANDARD_WALL_THICKNESS_MM
    assert k['verdict'] == a['verdict'] == 'pass'
    assert a['safety_factor'] >= 2.5 and k['safety_factor'] >= 2.5
    # Aynı motor, bir ince levha kullanıcıdan: astar hedefi tutmaz.
    ince = STANDARD_WALL_THICKNESS_MM[STANDARD_WALL_THICKNESS_MM.index(t) - 1]
    d = _yanit(closeout_thickness=ince)
    assert _katman(d)['verdict'] == 'below_target'
    assert _katman(d, 'closeout')['verdict'] == 'pass'
    q = k['liner_target_sizing']
    assert q['status'] == 'raised_for_liner'
    # SAYI/H1: bağlı kabuğun halka yükü küçük, levha 2 mm imalat tabanı;
    # astar için önce hazne eti büyür, taban 2 mm kalır.
    assert q['raised'] == 'chamber' and q['hoop_plate_mm'] == 2.0
    taban = _yanit(closeout_thickness=2.0)
    assert q['liner_safety_factor_at_hoop_plate'] == pytest.approx(
        _katman(taban)['safety_factor'], rel=1e-9)
    assert k['chamber_thickness_mm'] == pytest.approx(t)
    assert k['minimum_thickness_mm'] == 2.0 <= k['throat_thickness_mm'] < t


def test_secilen_kalinlikta_astar_elle_hesapla_ayni(bos):
    a = _katman(bos)
    assert a['stress_MPa'] == pytest.approx(_elle(bos), rel=1e-3)
    assert a['safety_factor'] == pytest.approx(
        a['yield_at_temperature_MPa'] / _elle(bos), rel=1e-3)


def test_gereken_kalinlik_hedefi_tam_tutar(bos):
    k = _katman(bos, 'closeout')
    assert k['requirement_governing'] == 'liner_pressure_strength'
    gerek = k['required_thickness_mm']
    assert k['required_thickness_hoop_mm'] < gerek <= k['thickness_mm']
    d = _yanit(closeout_thickness=gerek)
    assert _katman(d)['safety_factor'] == pytest.approx(2.5, rel=1e-6)
    assert _katman(d)['yield_at_temperature_MPa'] / _elle(d) == pytest.approx(
        2.5, rel=1e-3)
    assert 'pressure strength target of the liner' in k['thickness_source']


def test_kullanici_kalinligi_degismez_ve_uyarilir():
    d = _yanit(closeout_thickness=2.5)
    k = _katman(d, 'closeout')
    assert k['thickness_mm'] == 2.5
    assert k['thickness_source'] == 'user input (closeout_thickness)'
    assert k['requirement_governing'] == 'manufacturing_floor'
    assert 'liner_target_sizing' not in k
    u = _kod(d)
    assert u['warn.liquid.liner_below_target']['severity'] == 'critical'
    assert 'warn.liquid.closeout_raised_for_liner' not in u


def test_yetmeyen_hedefte_kalinlik_sisirilmez(yetmeyen):
    k = _katman(yetmeyen, 'closeout')
    q = k['liner_target_sizing']
    assert q['status'] == 'not_reachable'
    assert k['thickness_mm'] == q['hoop_plate_mm']
    assert k['requirement_governing'] in ('coolant_hoop',
                                          'manufacturing_floor')
    sf = _katman(yetmeyen)['safety_factor']
    assert _katman(yetmeyen)['verdict'] == (
        'fail' if sf < 1.0 else 'below_target') and sf < 2.5
    u = _kod(yetmeyen)
    assert u['warn.liquid.liner_below_target']['severity'] == 'critical'
    w = u['warn.liquid.liner_target_beyond_closeout']
    en_kalin = LINER_TWO_TERM_RANGE['closeout_thickness_mm'][1]
    d = _yanit(closeout_thickness=en_kalin, **KISA)
    assert w['params']['best'] == pytest.approx(
        _katman(d)['safety_factor'], abs=0.006)
    assert w['params']['best'] < 2.5


@pytest.mark.parametrize('ek', [
    {'cooling_channel_width': 2.0}, {'chamber_wall_thickness': 1.5},
    {'chamber_pressure': 50}])
def test_uyarinin_careleri_emniyeti_artirir(yetmeyen, ek):
    t = _katman(yetmeyen, 'closeout')['thickness_mm']
    d = _yanit(**(dict(KISA, closeout_thickness=t) | ek))
    assert _katman(d)['safety_factor'] > _katman(yetmeyen)[
        'safety_factor'] + 0.05


def test_hukmu_geri_cekilen_astarda_arama_yapilmaz():
    # Metan motorunun cidarı erime sınırını aşar: astara emniyet verilmez.
    d = _yanit(fuel_type='methane', mixture_ratio=3.2, thrust=50000,
               chamber_pressure=100, nozzle_expansion_ratio=15)
    k = _katman(d, 'closeout')
    assert _katman(d)['verdict'] == 'withheld'
    assert k['liner_target_sizing']['status'] == 'liner_not_judged'
    assert k['thickness_mm'] == k['liner_target_sizing']['hoop_plate_mm']


@pytest.mark.parametrize('ek, durum', [
    # 5 mm astar 3B taramanın dışında: hüküm şerit modelinden, kabuk girmez.
    (dict(chamber_wall_thickness=5, thrust=10000, mixture_ratio=2.3,
          engine_cycle='pressure_fed', nozzle_expansion_ratio=8),
     'shell_not_in_liner_verdict'),
    # 3B ile sınanan en kalın levhaya (20 mm) kadar aranır, yetmediği adıyla
    # yazılır: 160 bar'da 3 mm kanal üstündeki eğilme tek başına fazladır.
    (dict(engine_cycle='staged_combustion', thrust=200000,
          chamber_pressure=130), 'not_reachable')])
def test_kabugun_care_olmadigi_hal_adiyla_yazilir(ek, durum):
    d = _yanit(**ek)
    k = _katman(d, 'closeout')
    q = k['liner_target_sizing']
    assert q['status'] == durum and q['reason']
    assert k['thickness_mm'] == q['hoop_plate_mm']
    assert 'warn.liquid.liner_below_target' in _kod(d)
    assert ('warn.liquid.liner_target_beyond_closeout' in _kod(d)) == (
        durum == 'not_reachable')
    assert k['minimum_thickness_mm'] == 2.0


def test_uyarilar_iki_dilde(bos):
    w = _kod(bos)['warn.liquid.closeout_raised_for_liner']
    assert w['severity'] == 'info'
    js = (Path(__file__).resolve().parents[1] / 'hrma' / 'static' / 'js'
          / 'i18n_common.js').read_text(encoding='utf-8')
    for kod, prm in (
            ('closeout_raised_for_liner', set(w['params'])),
            ('liner_target_beyond_closeout',
             {'max_mm', 'best', 'target', 'chosen_mm'})):
        satir = [q for q in js.splitlines() if f"'warn.liquid.{kod}'" in q]
        assert len(satir) == 2
        for q in satir:
            assert set(re.findall(r'\{(\w+)\}', q)) == prm
        assert re.search('[çğışöü]', satir[1])
