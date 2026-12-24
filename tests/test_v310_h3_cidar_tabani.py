"""H3 bağımsız denetim: HRMA'nın boyutlandırdığı hibrit oda cidarı imalat tabanının altına inmez.

Bulgu: 100 N / 5 bar hibritte cidar 0,09 mm, 1,5 kN / 6,3 bar'da Ø219 mm odada 1,44 mm çiziliyordu;
katı kasada ve sıvı haznede olan 2 mm taban hibritte yoktu.
"""
import pytest

TABAN = dict(motor_name='T', fuel_type='htpb', oxidizer_type='n2o', of_ratio=6.5, chamber_material='steel_304',
             safety_factor=2.5, include_plots=False)


@pytest.fixture(scope='module')
def istemci():
    from hrma.app import app
    return app.test_client()


def _kos(istemci, **ek):
    r = istemci.post('/calculate', json=dict(TABAN, **ek))
    assert r.status_code == 200
    return r.get_json()['motor']


def test_kucuk_motorda_taban_yonetir_ve_soylenir(istemci):
    m = _kos(istemci, thrust=100, burn_time=1, chamber_pressure=5)
    c = m['structural_analysis']['chamber_analysis']
    # Elle: tek katsayı (K6; 1,5 ile 2,5'in büyüğü), 5 bar, 304'ün akması 215 MPa, imalat payı 1,2.
    kural = 1.2 * 0.5 * (m['chamber_diameter'] * 500.0) / (215.0 / 2.5)
    assert kural < 0.1
    assert c['stress_rule_thickness_mm'] == pytest.approx(kural, rel=1e-6)
    assert c['wall_thickness_used_mm'] == 2.0 and m['chamber_wall_policy']['wall_thickness_mm'] == 2.0
    assert c['governing_condition'] == 'minimum_thickness' and c['safety_factor_verdict'] == 'PASS'
    u = [w for w in m['warnings'] if w['code'] == 'warn.hybrid.wall_at_manufacturing_floor']
    assert len(u) == 1 and u[0]['params'] == {'floor_mm': 2.0, 'rule_mm': round(kural, 2)}


def test_kalin_cidarda_taban_karismaz(istemci):
    m = _kos(istemci, thrust=5000, burn_time=8, chamber_pressure=50, of_ratio=6)
    c = m['structural_analysis']['chamber_analysis']
    # Elle: 1,2 · p · r / (σ_akma / 2,5); 304'ün akması 215 MPa.
    kural = 1.2 * 5.0 * (m['chamber_diameter'] * 500.0) / (215.0 / 2.5)
    assert kural > 2.0
    assert c['wall_thickness_used_mm'] == pytest.approx(kural, rel=5e-3)
    assert 'stress_rule_thickness_mm' not in c
    assert c['governing_condition'] == 'stress'
    assert not [w for w in m['warnings'] if w['code'] == 'warn.hybrid.wall_at_manufacturing_floor']


def test_taban_sivi_ve_kati_motorunkiyle_ayni():
    from hrma.engines import hybrid_rocket_engine as h, liquid_rocket_engine as s
    from hrma.engines.solid_rocket_engine import SOLID_CASE_DESIGN
    assert h.WALL_THICKNESS_SIZED_MIN_M == SOLID_CASE_DESIGN['min_wall_thickness_m']
    assert h.WALL_THICKNESS_SIZED_MIN_M == s.WALL_THICKNESS_MANUFACTURING_MIN_M
    assert h.WALL_THICKNESS_INPUT_MIN_M < h.WALL_THICKNESS_SIZED_MIN_M
