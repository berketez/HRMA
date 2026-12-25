"""BATES'te hedef itki: %1 pay, ulaşılamayan hedef adıyla (3.1.0, G4).

3.0.x'te pay %10'du: 600 N istenen KNSB motoru 565,4 N verip "tutturuldu"
sayılıyordu; ayrıca döngü %10'da durduğu için ulaşılabilen küçük motorlar
"zarf dışı" diye geri çevriliyordu (APCP 300 N / 3 s).
"""

import math

import pytest

from hrma.engines.solid_rocket_engine import (SOLID_DESIGN_POINT,
                                              SolidRocketEngine)

ORTAK = dict(grain_type='bates', chamber_diameter=75, grain_length=330,
             core_diameter=25)


def coz(itici, basinc, itki, sure, **ek):
    m = SolidRocketEngine(propellant_type=itici, chamber_pressure=basinc,
                          overrides=dict({'thrust': itki, 'burn_time': sure,
                                          'expansion_ratio': 6}, **ek),
                          **ORTAK)
    m._skip_diagnostic_models = True
    return m, m.calculate_performance()


def test_pay_yuzde_bir():
    assert SOLID_DESIGN_POINT['tolerance'] == pytest.approx(0.01)


@pytest.mark.parametrize('itici, basinc, itki, sure', [
    ('kndx', 40, 600, 2.5), ('knsb', 40, 600, 1.5), ('apcp', 40, 5000, 3.0),
    ('kndx', 40, 300, 2.5), ('double_base', 40, 5000, 5.0)])
def test_ortalama_itki_hedefin_yuzde_biri_icinde(itici, basinc, itki, sure):
    """Ortalama, motorun KENDİ sayısından değil yayımlanan eğriden ölçülür."""
    m, r = coz(itici, basinc, itki, sure)
    e = m.calculate_thrust_curve()
    t, f = e['time'], e['thrust']
    assert sum(f) / len(f) == pytest.approx(itki, rel=0.01)
    assert t[-1] == pytest.approx(sure, rel=0.01)
    d = r['design_point']
    assert d['achieved'] is True and d['tolerance_pct'] == pytest.approx(1.0)
    # Toplam itki de istenenle tutar (alan = ortalama × süre).
    alan = sum(0.5 * (a + b) * (t1 - t0) for a, b, t0, t1 in
               zip(f, f[1:], t, t[1:]))
    assert alan == pytest.approx(itki * sure, rel=0.03)


def test_ulasilabilen_kucuk_motor_geri_cevrilmez():
    """APCP 40 bar, 300 N / 3 s: 3.0.x zarf reddi veriyordu. Boyutlanan
    tanenin portu boğazdan büyük (bağımsız: çap oranının karesi)."""
    m, r = coz('apcp', 40, 300, 3.0)
    assert r['design_point']['achieved'] is True
    oran = (m.D_core * 1000.0 / r['throat_diameter']) ** 2
    assert oran > 1.0


def test_ulasilamayan_hedef_adiyla():
    """25 mm web isteyen yavaş yakıtlı uzun ateşleme BATES'e sığmaz."""
    m, r = coz('knsb', 40, 100, 8.0)
    d = r['design_point']
    assert d['achieved'] is False and d['sizing_applied'] is False
    assert d['requested_average_thrust_N'] == 100.0
    asim = {e['quantity'] for e in d['exceeded']}
    assert asim & {'average_thrust', 'burn_time'}
    for e in d['exceeded']:
        assert math.isfinite(e['feasible_bound'])
    assert any(u['code'].startswith('warn.solid.bates_envelope')
               for u in m.design_warnings)


def test_yakinsamayan_hedef_kendi_uyarisini_tasir(monkeypatch):
    """Tur sınırına takılan boyutlandırma 'tutturuldu' demez."""
    monkeypatch.setitem(SOLID_DESIGN_POINT, 'max_iterations', 2)
    m, r = coz('knsb', 40, 600, 1.5)
    d = r['design_point']
    assert abs(d['thrust_error_pct']) > 1.0 and d['achieved'] is False
    u = next(u for u in m.design_warnings
             if u['code'] == 'warn.solid.sizing_off_target')
    assert u['params']['target_thrust_N'] == 600
    assert u['params']['tolerance_pct'] == 1
