"""3.1.0 (T18): hibritin Yapı sekmesindeki kapak, çizilen kubbeyle aynı basıncı tutar.

Kapak oda basıncıyla boyutlanıyordu, oysa enjektörün önünde besleme basıncı
var (örnekte 30 ⟷ 50,5 bar; aynı ette gerçek katsayı 2,50 değil 1,48). Kapağın
imalat tabanı da yoktu. Beklentiler elle kurulur: ASME VIII-1 UG-32(d) ve Roark
Tablo 11.2.
"""
import math

import pytest

TABAN_MM = 2.0
MOTOR = dict(motor_name='T18', fuel_type='htpb', oxidizer_type='n2o',
             of_ratio=6, chamber_pressure=30, thrust=3000, burn_time=10,
             safety_factor=2.5, include_plots=False)


@pytest.fixture(scope='module')
def istemci():
    from hrma.app import app
    return app.test_client()


def _coz(istemci, **ek):
    r = istemci.post('/calculate', json=dict(MOTOR, **ek))
    assert r.status_code == 200, r.get_data(as_text=True)[:400]
    return r.get_json()['motor']


def _elle(basinc_bar, cap_mm, akma_mpa, hedef):
    """(bombeli, düz) kapağın gerilme kuralı eti [mm]."""
    p, s = basinc_bar / 10.0, akma_mpa / hedef
    return (p * cap_mm / (2.0 * s - 0.2 * p),
            cap_mm / 2.0 * math.sqrt(3.0 * p * (3.0 + 0.29) / (8.0 * s)))


@pytest.mark.parametrize('ek', [
    {}, {'oxidizer_type': 'lox', 'of_ratio': 2.3, 'thrust': 5000},
    {'thrust': 100, 'burn_time': 5},
    {'tank_pressure_source': 'user', 'tank_pressure': 60}])
def test_kapak_besleme_basinciyla_ve_tabanla_boyutlanir(istemci, ek):
    m = _coz(istemci, **ek)
    kapak = m['structural_analysis']['end_cap_analysis']
    besleme = m['injector_design']['feed_pressure_bar']
    assert besleme > m['chamber_pressure']
    # Yapı enjektörden önce çözülür: iki basınç aynı sayı kalmalı.
    assert kapak['head_pressure_bar'] == pytest.approx(besleme, rel=1e-9)
    assert kapak['head_pressure_source'] == 'injector feed pressure'
    cap = m['chamber_diameter'] * 1e3 if m['chamber_diameter'] < 5 else m['chamber_diameter']
    bombeli, _duz = _elle(besleme, cap, kapak['yield_strength_used_MPa'],
                          kapak['design_safety_factor_target'])
    assert kapak['recommended_type'] == 'dished'
    assert kapak['dished_head_thickness'] == pytest.approx(
        max(bombeli, TABAN_MM), rel=1e-3)
    et = kapak['head_thickness_used_mm']
    gerilme = besleme / 10.0 * (cap / et + 0.2) / 2.0
    assert kapak['head_safety_factor'] == pytest.approx(
        kapak['yield_strength_used_MPa'] / gerilme, rel=1e-3)
    assert kapak['safety_factor_verdict'] == 'PASS'
    tabanda = bombeli < TABAN_MM
    assert kapak['governing_condition'] == (
        'minimum_thickness' if tabanda else 'stress')
    assert ('stress_rule_thickness_mm' in kapak) is tabanda


def test_gaz_beslemede_devre_cozulmez_kapak_oda_basincinda(istemci):
    m = _coz(istemci, oxidizer_phase='gas')
    kapak = m['structural_analysis']['end_cap_analysis']
    assert 'head_pressure_bar' not in kapak
    assert kapak['dished_head_thickness'] >= TABAN_MM


def test_kati_ve_verilmeyen_basinc_eski_davranis():
    """Basınç verilmezse kapak oda basıncıyla boyutlanır, taban uygulanmaz."""
    from hrma.analysis.structural_analysis import StructuralAnalyzer
    girdi = dict(chamber_pressure=10.0, chamber_diameter=0.05,
                 chamber_length=0.3, throat_diameter=0.01)
    kapak = StructuralAnalyzer().analyze_structure(girdi)['end_cap_analysis']
    assert kapak['dished_head_thickness'] < TABAN_MM
    assert 'head_pressure_bar' not in kapak


def test_yapi_ucu_motorla_ayni_kapagi_verir(istemci):
    m = _coz(istemci)
    kapak = m['structural_analysis']['end_cap_analysis']
    cap = m['chamber_diameter'] if m['chamber_diameter'] < 5 else m['chamber_diameter'] / 1e3
    r = istemci.post('/analyze_structural_safety', json=dict(
        motor_type='hybrid', chamber_pressure=m['chamber_pressure'],
        chamber_diameter=cap, chamber_length=0.6, throat_diameter=0.03,
        material='steel_4130', safety_factor=2.5,
        head_pressure_bar=m['injector_design']['feed_pressure_bar']))
    assert r.status_code == 200, r.get_data(as_text=True)[:400]
    govde = r.get_json()
    uc = (govde.get('structural_analysis') or govde.get('results')
          or govde)['end_cap_analysis']
    assert uc['head_pressure_bar'] == pytest.approx(kapak['head_pressure_bar'])
    assert uc['head_pressure_source'] == 'injector feed pressure'
