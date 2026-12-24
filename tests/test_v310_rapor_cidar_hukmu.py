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
