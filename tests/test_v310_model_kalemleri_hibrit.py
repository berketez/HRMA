"""v3.1.0 MODEL KALEMLERİ — hibrit (kalem 3, 4).

İki kalem 3.0.6'da kapanmıştı (V306/SAYI kalem 4, V306/HİBRİT-NOZUL kalem 1);
bu dosya ölçümü kilitler. Ölçütler: docs/scofield/raw/OH/V310/
model-kalemleri/OLCUT.md.
"""
import json
import pathlib

import pytest

KOK = pathlib.Path(__file__).resolve().parents[1]
#: İki doyma kaynağından bayat olanın ornekteki değeri [bar] (EOS tablosunun
#: 3 K adımlı doğrusal ara değeri; hâl denklemi 50,5251 verir).
BAYAT_TABLO_BAR = 50.543358499999975


@pytest.fixture(scope='module')
def istemci():
    from hrma.app import app
    return app.test_client()


@pytest.fixture(scope='module')
def yanit(istemci):
    alanlar = json.loads((KOK / 'examples' /
                          'Example Hybrid N2O-HTPB 3kN.hrma').read_text(
                              encoding='utf-8'))['inputs']['fields']
    r = istemci.post('/calculate', json=alanlar)
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def _yapraklar(d, yol=''):
    if isinstance(d, dict):
        for k, v in d.items():
            yield from _yapraklar(v, f'{yol}.{k}')
    elif isinstance(d, list):
        for i, v in enumerate(d):
            yield from _yapraklar(v, f'{yol}.{i}')
    elif isinstance(d, float):
        yield yol, d


@pytest.mark.parametrize('t_k', [250.0, 260.0, 273.15, 293.15, 300.0, 305.0])
def test_n2o_doyma_basinci_tek_kaynak(t_k):
    from hrma.analysis.tank_blowdown import N2OSaturation
    from hrma.engines import injector_design as devre
    from hrma.utils import injector_design as panel
    tank = N2OSaturation().psat(t_k)
    assert devre._SAT.psat(t_k) == pytest.approx(tank, rel=1e-12)
    assert panel._sat_n2o().psat(t_k) == pytest.approx(tank, rel=1e-12)
    assert devre.n2o_vapor_pressure_bar(t_k) * 1e5 == pytest.approx(
        tank, rel=1e-12)


def test_ornek_hibrit_tek_doyma_basinci(yanit):
    m = yanit['motor']
    tank = m['tank_blowdown']['initial_pressure_bar']
    assert m['injector_design']['feed_pressure_bar'] == pytest.approx(
        tank, rel=1e-12)
    assert m['injector_design_detail']['ox_circuit']['nhne'][
        'p_sat_bar'] == pytest.approx(tank, rel=1e-12)
    bayat = [y for y, v in _yapraklar(yanit)
             if abs(v - BAYAT_TABLO_BAR) < 2e-3]
    assert bayat == []


def test_nozul_isil_analizi_motorun_gaziyla(yanit):
    m = yanit['motor']
    g = m['nozzle_material_analysis']['throat_thermal'][
        'gas_properties_basis']
    assert g['assumed_fields'] == []
    for ad in ('gamma', 'molecular_weight', 'c_star'):
        assert g[ad]['value'] == m[ad]


def test_termal_fea_h_kapisi_nozulda_kosar(istemci, yanit):
    m = yanit['motor']
    profil = istemci.post('/api/analysis/wall-profile',
                          json={'motor_results': m}).get_json()[
                              'wall_profile']
    r = istemci.post('/api/fea/thermal', json={
        'motor_results': m, 'axial_profile': profil,
        'ambient_temperature_K': 293.15})
    assert r.status_code == 200
    fea = r.get_json()
    fea = fea.get('fea') or fea
    kapi = fea['meta']['girdiler']['h_profili']['makulluk_kapisi']
    assert kapi['durum'] == 'gecti'
    assert kapi['ag_malzemesi'] == m['nozzle_material_analysis']['material']
