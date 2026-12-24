"""PDF raporunun ilk sayfası eriyen cidarlı motora "geçerli" demez (V310/T32)."""
import copy

import pytest

from tests.test_v310_rapor_dili import _ornek_motor, _pdf_metni


def _ilk_sayfa(dil, yapi=None):
    from hrma.export.pdf_generator import PDFReportGenerator
    md, ar = copy.deepcopy(_ornek_motor('ok'))
    if yapi is not None:
        md['structural_analysis'] = yapi
    return ' '.join(_pdf_metni(PDFReportGenerator(lang=dil).generate_motor_analysis_report(
        md, ar, [], 'summary'))[0].split())


@pytest.fixture(scope='module')
def film():
    """Film soğutmalı motorun gerçek yanıtı: cidar bakırın erime noktasının üstünde."""
    from hrma.app import app
    r = app.test_client().post('/calculate_liquid', base_url='http://127.0.0.1:5000', json={
        'thrust': 10000, 'chamber_pressure': 20, 'mixture_ratio': 2.2, 'fuel_type': 'rp1',
        'oxidizer_type': 'lox', 'cooling_type': 'film_cooling', 'film_cooling_percent': 10,
        'chamber_material': 'cucrzr', 'max_burn_duration': 30})
    assert r.status_code == 200
    c = r.get_json()['structural_analysis']['chamber_structure']
    assert c['model_validity_limit_exceeded'] is True and c['wall_temperature'] > 1349
    return {'chamber_structure': c}


@pytest.mark.parametrize('dil,gecerli,gecersiz,neden', [
    ('tr', 'Sonucun geçerliliği: geçerli', 'Sonucun geçerliliği: geçerlilik dışı', 'cidar emniyet katsayısı'),
    ('en', 'Result validity: OK', 'Result validity: REJECTED', 'wall safety factor')])
def test_eriyen_cidar_ilk_sayfada_gecerli_degil(film, dil, gecerli, gecersiz, neden):
    m = _ilk_sayfa(dil, film)
    assert gecersiz in m
    assert neden in m and gecerli + '.' not in m


def test_gecerli_cidarda_damga_degismez():
    yapi = {'chamber_structure': {'model_validity_limit_exceeded': False,
                                  'wall_layers': [{'model_validity': {
                                      'model_validity_limit_exceeded': False}}]}}
    assert 'Result validity: OK' in _ilk_sayfa('en', yapi)
    assert 'Result validity: OK' in _ilk_sayfa('en')


# ---------- sıvı motorun cidar bulguları (24 Aralık 2026) ----------
def _sivi(**k):
    from hrma.app import app
    r = app.test_client().post('/calculate_liquid', base_url='http://127.0.0.1:5000', json=dict({
        'fuel_type': 'mmh', 'oxidizer_type': 'n2o4', 'thrust': 5000, 'chamber_pressure': 20,
        'mixture_ratio': 2.0, 'feed_pressure': 130, 'injector_pressure_drop': 20,
        'cooling_type': 'regenerative', 'chamber_material': 'cucrzr', 'max_wall_temp': 800,
        'engine_cycle': 'pressure_fed', 'max_burn_duration': 30, 'safety_factor': 2.5, 'contraction_ratio': 4,
        'characteristic_length': 1.2, 'combustion_efficiency': 97, 'coolant_inlet_temp': 300,
        'injector_type': 'unlike_impinging', 'injector_elements': 100,
        'discharge_coefficient': 0.7, 'nozzle_type': 'conical'}, **k))
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def _ozet(y, dil='tr'):
    from hrma.export.pdf_generator import PDFReportGenerator
    s = _pdf_metni(PDFReportGenerator(lang=dil).generate_motor_analysis_report(
        {'motor_name': 'X', 'motor_type': 'liquid'}, y, [], 'summary'))
    return ' '.join(s[0].split()), ' '.join(' '.join(s).split())


@pytest.fixture(scope='module')
def astarsiz():
    y = _sivi()
    c = y['structural_analysis']['chamber_structure']
    assert c['wall_layers'][0]['safety_factor'] is None and c['hoop_safety_factor'] > 2.5
    return y


@pytest.mark.parametrize('dil,damga,cumle,satir', [
    ('tr', 'geçerliliği: değerlendirilmedi', 'bir katmanı hesaplanamadı', 'yalnız dış kabuk'),
    ('en', 'validity: NOT EVALUATED', 'could not be evaluated', 'closeout shell only')])
def test_astari_hesaplanamayan_motor_gecerli_damgasi_almaz(astarsiz, dil, damga, cumle, satir):
    ilk, hepsi = _ozet(astarsiz, dil)
    assert damga in ilk and cumle in ilk
    assert satir in hepsi          # 12,43 kimin katsayısı olduğu yazılı


def test_sinirdan_sicak_cidar_gecerli_damgasi_almaz():
    y = _sivi(fuel_type='lh2', oxidizer_type='lox', thrust=1000, chamber_pressure=10,
              mixture_ratio=1.2, of_min=0.5, injector_pressure_drop=2,
              cooling_type='radiative', chamber_material='inconel_718', max_wall_temp=1500)
    c = y['structural_analysis']['chamber_structure']
    assert c['model_validity_limit_exceeded'] is False and c['hoop_safety_factor'] > 2.5
    ilk, _ = _ozet(y)
    assert 'geçerlilik dışı' in ilk and 'izin verilen sıcaklığın üstünde' in ilk
