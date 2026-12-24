"""Rapor grafikleri sunucuda: yanıtın sayıları, iki dil, baskıda okunur boy."""
import copy
import json

import pytest

from hrma.export import report_charts as rc

IRTIFA = [{'altitude': a, 'specific_impulse': i, 'thrust': i * 100,
           'thrust_coefficient': 1.4 + a / 1e5, 'nozzle_efficiency': 0.97,
           'exit_mach_number': 3.4}
          for a, i in ((0, 250.0), (5000, 270.0), (20000, 290.0))]
KATI = {
    'thrust_curve': {
        'time': [0.0, 1.0, 2.0], 'thrust': [900.0, 1500.0, 1200.0],
        'pressure': [30.0, 40.0, 26.0],
        'burnout_end': {'time_s': 2.1, 'thrust_n': 0, 'pressure_bar': 0},
        'regime_boundary_hold': [{'t_start_s': 1.9, 't_end_s': 2.1,
                                  'pressure_bar': 25.7}]},
    'altitude_performance': IRTIFA}
SIVI = {'altitude_performance': IRTIFA, 'chamber_pressure': 50.0,
        'feed_system': {
            'turbopump': {'type': 'x'},
            'mass_flow_rates': {'oxidizer': 6.55, 'fuel': 3.46},
            'tanks': {'oxidizer_tank': {'pressure': 3.6},
                      'fuel_tank': {'pressure': 3.6}},
            'pressure_drops': {'pump_discharge_pressure_ox': 72.7,
                               'pump_discharge_pressure_fuel': 77.2}}}


def _fig(y, tur, dil='en'):
    return [json.loads(f) for f in rc.report_figures(y, tur, dil)]


def _yazilar(o):
    if isinstance(o, dict):
        for k, v in o.items():
            if k == 'font' or k == 'tickfont':
                if 'size' in v:
                    yield v['size']
            yield from _yazilar(v)
    elif isinstance(o, list):
        for v in o:
            yield from _yazilar(v)


def test_kati_egrisi_yanitin_noktalari_ve_tukenis():
    f = _fig(KATI, 'solid')
    c = KATI['thrust_curve']
    assert f[0]['data'][0]['x'] == c['time'] + [2.1]
    assert f[0]['data'][0]['y'] == c['thrust'] + [0]
    assert f[1]['data'][0]['y'] == c['pressure'] + [0]
    assert f[0]['layout']['shapes'][0]['x0'] == 1.9
    assert '25.7 bar' in f[0]['layout']['annotations'][0]['text']


def test_irtifa_grafikleri_yanitin_noktalari():
    isp = _fig(KATI, 'solid')[-1]['data'][0]
    assert isp['x'] == [0.0, 5.0, 20.0]
    assert isp['y'] == [r['specific_impulse'] for r in IRTIFA]
    motor, nozul = _fig(SIVI, 'liquid')[:2]
    assert motor['data'][1]['y'] == [r['thrust'] / 1000 for r in IRTIFA]
    assert nozul['data'][2]['y'] == [3.4] * 3
    # sabit debi: iki eksen aynı orana kilitli
    a, b = motor['layout']['yaxis']['range'], motor['layout']['yaxis2']['range']
    assert b[0] / a[0] == pytest.approx(0.1) == b[1] / a[1]


def test_debi_sabit_degilse_eksenler_kilitlenmez():
    y = copy.deepcopy(SIVI)
    y['altitude_performance'][1]['thrust'] = 1.0
    assert 'range' not in _fig(y, 'liquid')[0]['layout']['yaxis']


@pytest.mark.parametrize('dil,tank,sayi', [
    ('tr', 'Oksitleyici tankı', '3,6 bar'), ('en', 'Oxidizer tank', '3.6 bar')])
def test_akis_semasi_iki_dilde(dil, tank, sayi):
    f = _fig(SIVI, 'liquid', dil)[2]
    metin = ' '.join(n['text'] for n in f['layout']['annotations'])
    for parca in (tank, sayi, '73 bar', '77 bar', '50 bar'):
        assert parca in metin


def test_yayimlanmayan_basinc_uydurulmaz():
    y = copy.deepcopy(SIVI)
    del y['feed_system']['pressure_drops']
    not_ = [n['text'] for n in
            _fig(y, 'liquid', 'tr')[2]['layout']['annotations']]
    metin = ' '.join(not_)
    assert 'yayımlanmadı' in metin and '73' not in metin
    assert 'Yakıt pompası<br>—' in not_       # 0 bar yazılmaz


@pytest.mark.parametrize('y,tur', [({}, 'solid'), ({}, 'liquid'),
                                   (None, 'solid'), (KATI, 'hybrid')])
def test_verisi_olmayan_figur_uretilmez(y, tur):
    assert rc.report_figures(y, tur, 'tr') == []


@pytest.mark.parametrize('y,tur', [(KATI, 'solid'), (SIVI, 'liquid')])
def test_baskida_okunur_yazi_boyu(y, tur):
    """1600 px ≈ 6,5 inç: 24 px ≈ 7 punto; ekranın 12 px'i 3,5 punto idi."""
    for f in _fig(y, tur, 'tr'):
        assert min(_yazilar(f)) >= 24


def _pdf(istemci, y, tur, **ek):
    return istemci.post('/api/export-pdf/technical', json=dict(
        {'lang': 'tr', 'motor_data': {'motor_name': 'A28', 'motor_type': tur},
         'analysis_results': y}, **ek))


def test_pdf_ucu_yalniz_istenince_sunucuda_cizer(monkeypatch):
    """Eski istek ('charts') aynen kalır; chart_source='server' figür kurar."""
    from hrma.app import app
    from hrma.export.pdf_generator import PDFReportGenerator as G
    gelen = []
    monkeypatch.setattr(G, 'generate_technical_report',
                        lambda self, m, a, c: gelen.append(c) or b'%PDF-1.4')
    y = dict(KATI, thrust=1500.0, burn_time=2.1, isp_sea_level=130.0,
             chamber_pressure=40.0)
    c = app.test_client()
    assert _pdf(c, y, 'solid', charts=['x']).status_code == 200
    assert _pdf(c, y, 'solid', chart_source='server').status_code == 200
    assert _pdf(c, y, 'solid').status_code == 200
    assert gelen[0] == ['x'] and gelen[2] == []
    baslik = [json.loads(f)['layout']['title']['text'] for f in gelen[1]]
    assert baslik[:2] == ['İtki - Zaman', 'Oda Basıncı - Zaman']
