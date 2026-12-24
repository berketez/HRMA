"""E6 · katı motor vakumda ve 1 kPa altında.

Kusur (C13, 23 Ara 2026): ``atm_pressure`` bandı 1 kPa'dan başlıyordu. Sayfa
isteği 422 ile reddediliyor, motoru doğrudan çağıran (tasarım uzayı, Monte
Carlo) ise uyarı alıp DENİZ SEVİYESİNDE çözülmüş bir motor görüyordu.

Vakumda P_e = P_ortam veren sonlu bir lüle yoktur; lüle 1 kPa'ya genişletilir,
itki gerçek ortam basıncında hesaplanır.
"""
import math

import numpy as np
import pytest

from tests.support import kabul_sayfa_yukleri as _yuk

KATI = next(v for v in vars(_yuk).values()
            if isinstance(v, dict) and 'solid' in v)['solid']
KPA = (0.0, 0.001, 0.1, 0.999, 1.0, 1.001)


@pytest.fixture(scope='module')
def yanit():
    from hrma.app import app
    out = {}
    with app.test_client() as c:
        for p in KPA:
            q = {k: v for k, v in KATI.items() if k != 'test_altitude'}
            r = c.post('/calculate_solid', json=dict(q, atm_pressure=p))
            out[p] = (r.status_code, r.get_json())
    return out


def _isp(yanit, p):
    kod, j = yanit[p]
    assert kod == 200, (p, str(j)[:300])
    return j['specific_impulse']


def test_vakum_kabul_edilir_ve_vakum_isp_sine_esittir(yanit):
    isp = _isp(yanit, 0.0)
    j = yanit[0.0][1]
    assert j['design_ambient']['pressure_bar'] == 0.0
    assert j['design_ambient']['source'] == 'atm_pressure'
    assert j['design_ambient']['is_sea_level'] is False
    # Aynı lüle, aynı eğri: ortam sıfırken yayımlanan iki sayı bir olmalı.
    assert isp == pytest.approx(j['isp_vacuum'], rel=1e-9)
    assert isp > 1.2 * j['isp_sea_level']


def test_bir_kpa_nin_iki_yani_surekli(yanit):
    assert _isp(yanit, 0.999) == pytest.approx(_isp(yanit, 1.001), rel=1e-4)
    assert _isp(yanit, 0.999) == pytest.approx(_isp(yanit, 1.0), rel=1e-4)
    assert _isp(yanit, 0.0) == pytest.approx(_isp(yanit, 0.001), rel=1e-4)
    for ad in ('expansion_ratio', 'throat_diameter', 'burn_time',
               'propellant_mass'):
        a, b = yanit[0.999][1][ad], yanit[1.001][1][ad]
        assert a == pytest.approx(b, rel=1e-3), ad


def test_ortam_dustukce_isp_azalmaz(yanit):
    d = [_isp(yanit, p) for p in KPA]
    assert all(a >= b for a, b in zip(d, d[1:])), d


def test_itki_artisi_basinc_teriminden_elle(yanit):
    """1 kPa → 0: lüle aynı, itki eta · eps · p_a · A_t kadar artar
    (Sutton & Biblarz 9. baskı denk. 3-29'un basınç terimi)."""
    a, b = yanit[0.0][1], yanit[1.0][1]
    assert a['expansion_ratio'] == b['expansion_ratio']
    A_t = math.pi / 4.0 * (a['throat_diameter'] * 1e-3) ** 2
    t = np.asarray(b['thrust_curve']['time'])
    sure = float(t[-1] - t[0])
    ideal = a['expansion_ratio'] * 1000.0 * A_t * sure
    fark = a['total_impulse'] - b['total_impulse']
    assert 0.80 * ideal < fark <= ideal * (1 + 1e-9)


def test_sonlu_lule_siniri_adiyla_yayimlanir(yanit):
    for p in (0.0, 0.1, 0.999):
        s = yanit[p][1]['nozzle_design']['expansion_ratio_bound']
        assert s['bound'] == 'design_pressure_floor'
        assert 'not an optimum for vacuum' in s['basis']
    assert yanit[1.0][1]['nozzle_design']['expansion_ratio_bound'] is None


def test_vakumda_ayrilma_ve_oran_uygulanmaz_der(yanit):
    j = yanit[0.0][1]
    s = j['nozzle_flow_separation']
    assert s['separated'] is False and s['controlling_criterion'] is None
    assert s['full_flow_exit']['pressure_over_ambient'] is None
    assert s['not_applicable_reason']


def test_yanitta_sonsuz_ya_da_nan_yok(yanit):
    def gez(o):
        if isinstance(o, dict):
            for v in o.values():
                yield from gez(v)
        elif isinstance(o, list):
            for v in o:
                yield from gez(v)
        else:
            yield o
    assert all(math.isfinite(v) for v in gez(yanit[0.0][1])
               if isinstance(v, float))


def test_motor_dogrudan_cagrilinca_deniz_seviyesine_donmez():
    from tests.test_kati_baglama_dalga6 import _motor
    e = _motor(overrides={'atm_pressure': 0.0})
    e.calculate_performance()
    assert e.ambient_pressure_bar == 0.0
    assert not [x for x in e.rejected_inputs
                if x.get('field') == 'atm_pressure']
    d = e._flow_separation_state(e.P_c)
    assert d['pe_over_pa'] is None and d['separated'] is False
    assert 'vacuum' in d['criterion']
    assert e._thrust_coefficient_state(e.P_c)['pe_over_pa_status'].startswith(
        'not applicable')


@pytest.mark.parametrize('p', [-0.1, 200.1])
def test_bandin_disi_yine_reddedilir(p):
    from hrma.app import app
    q = {k: v for k, v in KATI.items() if k != 'test_altitude'}
    with app.test_client() as c:
        r = c.post('/calculate_solid', json=dict(q, atm_pressure=p))
    assert r.status_code == 422
    assert 'atm_pressure' in str(r.get_json().get('invalid_fields'))
