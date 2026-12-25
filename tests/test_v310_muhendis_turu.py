"""V310/H4 mühendis turunun kusurları geri gelmesin (yamalar 01, 02, 05, 06, 07).

Beklenen sayılar programdan okunmaz: kapalı bağıntı ya da ikinci bir hesap yolu.
"""
import math

import pytest

HIB = dict(motor_name='E', fuel_type='htpb', oxidizer_type='n2o', thrust=5000,
           burn_time=10, chamber_pressure=30, of_ratio=6.5,
           mass_flux_chamber=300, include_plots=False)
SIVI = dict(motor_name='E', fuel_type='rp1', oxidizer_type='lox', thrust=5000,
            chamber_pressure=15, mixture_ratio=2.1, characteristic_length=1.2,
            contraction_ratio=4, nozzle_type='conical',
            nozzle_expansion_ratio=3, max_burn_duration=15, feed_pressure=25,
            engine_cycle='pressure_fed', cooling_type='ablative',
            chamber_material='steel_304', chamber_roughness=3.2,
            safety_factor=2.5)
KATI = dict(motor_name='E', grain_type='bates', chamber_pressure=40,
            thrust=1500, burn_time=2.5, chamber_diameter=75, grain_length=330,
            core_diameter=25, expansion_ratio=6)


@pytest.fixture(scope='module')
def ist():
    from hrma.app import app
    return app.test_client()


@pytest.fixture(scope='module')
def hib(ist):
    def al(**ek):
        r = ist.post('/calculate', json=dict(HIB, **ek))
        assert r.status_code == 200, r.get_json()
        return r.get_json()
    return al


@pytest.fixture(scope='module')
def cok(hib):
    return hib(grain_shape='circular_ring', grain_count=6,
               grain_center_port_ratio=1, residual_web_thickness=3)


def test_cok_portlu_hibritin_pdf_raporu(ist, cok):
    r = ist.post('/api/export-pdf/summary',
                 json={'motor_data': cok['motor'], 'motor_type': 'hybrid'})
    assert r.status_code == 200, r.get_json()


def test_gerileme_karti_porta_dusen_debiyle_cozer(cok, hib):
    from hrma.analysis.regression_analysis import regression_analyzer
    for m in (cok['motor'], hib()['motor']):
        y = regression_analyzer.analyze_regression_vs_time(m)
        r0 = m['regression_rate']                              # m/s
        assert y['regression_rate'][0] == pytest.approx(1e3 * r0, rel=1e-3)
        g = 4 * m['mdot_ox'] / math.pi / m['port_diameter_initial'] ** 2
        assert y['inputs_used']['mdot_ox_kg_s'] == pytest.approx(m['mdot_ox'])
        n = m.get('port_count') or 1
        assert y['parameters']['a'] * (g / n) ** y['parameters']['n'] == (
            pytest.approx(r0, rel=.02))


def test_ablatif_kabuk_astarin_disinda_ve_tartilir(ist):
    r = ist.post('/calculate_liquid', json=SIVI)
    y = r.get_json()
    assert r.status_code == 200, y
    c = y['structural_analysis']['chamber_structure']
    a = y['thermal_protection']['passive_thermal_protection']
    kabuk = c['shell_bore_diameter_mm'] / 1e3
    assert kabuk > c['chamber_diameter'] / 1e3 + .001
    ince = 15e5 * kabuk / 2 / (c['wall_thickness'] / 1e3) / 1e6
    assert c['hoop_stress'] == pytest.approx(ince, rel=.03)
    m = y['component_sizing']['component_masses']
    assert m['ablative_liner'] > 0
    assert m['total_dry_mass'] == pytest.approx(sum(
        v for k, v in m.items() if k != 'total_dry_mass' and v), rel=1e-9)
    b = a['nozzle_entry_liner']['throat_area_growth_percent']
    kod = 'warn.liquid.ablative_throat_recession'
    assert (b > 5) == (kod in str(y))


@pytest.mark.parametrize('barut, dokum', [('knsb', True), ('kndx', True),
                                          ('apcp', False)])
def test_seker_yakiti_kurlenmez(ist, barut, dokum):
    y = ist.post('/calculate_solid', json=dict(
        KATI, propellant_type=barut)).get_json()
    k = y['manufacturing_analysis']['propellant_manufacturing']['curing_process']
    assert (k['process'] == 'melt_cast') is dokum
    assert (k['time_hours'] is None) is dokum


@pytest.mark.parametrize('tur', ['hybrid', 'solid', 'liquid'])
def test_eski_kayit_degisen_sayiyi_soyler(monkeypatch, tur):
    from hrma.utils import projects as P
    monkeypatch.setattr(P, 'APP_VERSION', '3.1.0')
    kod = {k['code'] for k in P._results_changed_records(
        {'app_version': '3.0.7', 'motor_type': tur})}
    assert kod == {'warn.project.results_changed_' + tur}
    assert not P._results_changed_records(
        {'app_version': '3.1.0', 'motor_type': tur})
