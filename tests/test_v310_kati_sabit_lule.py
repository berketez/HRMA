"""Katıda boğaz çapı ve genişleme oranı isteğe bağlı girdi (3.1.0, E7).

Boş alanda yanıt bayt aynı; boğaz verilince oda basıncı serbest kalır ve
kütle dengesinden çözülür; çelişen ya da ulaşılamayan istek adıyla reddedilir.
Ölçütler: docs/scofield/raw/OH/V310/n2o-oneri-kati-girdi/OLCUT.md (A, K).
"""
import json
import math
import pathlib

import numpy as np
import pytest

from hrma.utils.numeric_compat import trapezoid

HEADERS = {'X-Requested-With': 'HRMA'}
GOVDE = json.loads((pathlib.Path(__file__).parent
                    / 'ui/veri/govde_solid.json').read_text('utf-8'))
BOGAZ, ORAN = 'fixed_throat_diameter_mm', 'fixed_expansion_ratio'


@pytest.fixture(scope='module')
def istemci():
    from hrma.app import app
    return app.test_client()


def _kos(istemci, basincsiz=False, **ek):
    g = dict(GOVDE, **ek)
    if basincsiz:
        g.pop('chamber_pressure')
    return istemci.post('/calculate_solid', json=g, headers=HEADERS)


@pytest.fixture(scope='module')
def taban(istemci):
    return _kos(istemci)


def _kimliksiz(y):
    """``identity`` istek gövdesinin özetini taşır; hesap değildir."""
    if isinstance(y, dict):
        return {k: _kimliksiz(v) for k, v in y.items() if k != 'identity'}
    return [_kimliksiz(v) for v in y] if isinstance(y, list) else y


def _itici(barut, **ek):
    """Formun barut değişince yaptığı: o barutun kendi yasası, elle a/n yok."""
    return dict({'propellant_type': barut, 'burn_rate_preset': 'custom',
                 'burn_rate_a': None, 'burn_rate_n': None,
                 'density': None}, **ek)


MOTORLAR = {
    'kndx_bates': {},
    'knsb_bates': _itici('knsb'),
    'apcp_yildiz': _itici('apcp', grain_type='star', core_diameter=36,
                          star_points=6, star_radius=8),
}


@pytest.mark.parametrize('bos', [None, ''])
def test_bos_alan_yaniti_bayt_ayni(istemci, taban, bos):
    y = _kos(istemci, **{BOGAZ: bos, ORAN: bos})
    assert y.status_code == 200
    assert y.get_data() == taban.get_data()
    assert 'fixed_nozzle' not in taban.get_json()


def test_formun_geri_yolladigi_cikti_kutulari_girdi_sayilmaz(istemci, taban):
    """``throat_diameter`` / ``expansion_ratio`` çözücünün çıktısıdır."""
    y = _kos(istemci, throat_diameter=12.0, expansion_ratio=3.0)
    assert _kimliksiz(y.get_json()) == _kimliksiz(taban.get_json())


@pytest.mark.parametrize('ad', list(MOTORLAR))
def test_bogaz_girilince_cozulen_motorun_bogazi_o(istemci, ad):
    from hrma.app import _build_solid_engine
    ek = MOTORLAR[ad]
    once = _kos(istemci, **ek).get_json()
    assert once.get('throat_diameter'), once.get('message')
    d = 0.97 * once['throat_diameter']
    y = _kos(istemci, basincsiz=True, **ek, **{BOGAZ: d}).get_json()
    assert abs(y['throat_diameter'] / d - 1.0) <= 1e-9
    # serbest kalan basınç: küçük boğaz -> yüksek basınç
    pc = y['chamber_pressure']
    assert pc > once['chamber_pressure']
    serbest = y['fixed_nozzle']['freed']
    assert serbest == [{'quantity': 'chamber_pressure', 'unit': 'bar',
                        'value': pc}]
    assert y['fixed_nozzle']['pressure_state'] == 'solved'
    # kütle dengesi, boğaz sabitlenmeden kurulan motordan bağımsız: bu
    # basınçta tanenin istediği boğaz girilen boğazdır (rho*Ab*r*c* = Pc*At)
    g = dict(GOVDE, **ek, chamber_diameter=None, chamber_pressure=pc)
    motor = _build_solid_engine(
        g, grain_type=g['grain_type'], propellant_type=g['propellant_type'],
        chamber_diameter=g['outer_diameter'], grain_length=g['grain_length'],
        core_diameter=g['core_diameter'], chamber_pressure=pc)[0]
    b = motor._design_throat_detail()
    web, _alan, _port, kesit = motor._burn_area_scan()
    i = int(np.argmin(np.abs(web - b['design_web_m'])))
    motor.mass_flux = b['design_mass_flux']     # erozif terim bunu okur
    uretim = (motor.rho_p * b['design_burn_area_m2'] * motor.c_star
              * motor.burn_rate(pc, motor.temp_ref, float(kesit[i])))
    atim = pc * 1e5 * math.pi / 4.0 * (d / 1e3) ** 2 * motor.discharge_coeff
    assert abs(uretim / atim - 1.0) <= 1e-6
    assert abs(b['throat_area_m2'] * pc * 1e5 / atim - 1.0) <= 1e-6
    # zaman içinde de: integral(debi) iticiye, sabitlenmemiş motor kadar yakın
    ayni = _kos(istemci, **dict(ek, chamber_pressure=pc)).get_json()

    def acik(r):
        c = r['thrust_curve']
        return abs(trapezoid(c['mass_flow'], c['time'])
                   / r['propellant_mass'] - 1.0)
    assert acik(y) <= acik(ayni) + 1e-9
    assert acik(y) < 5e-3


def test_gidis_donus_ayni_motor(istemci, taban):
    a = taban.get_json()
    y = _kos(istemci, basincsiz=True,
             **{BOGAZ: a['throat_diameter']}).get_json()
    assert abs(y['chamber_pressure'] / 40.0 - 1.0) <= 1e-8
    np.testing.assert_allclose(y['thrust_curve']['thrust'],
                               a['thrust_curve']['thrust'], rtol=1e-6)
    assert y['total_impulse'] == pytest.approx(a['total_impulse'], rel=1e-6)


@pytest.mark.parametrize('oran', [4.0, 12.0])
def test_genisleme_orani_girdisi(istemci, taban, oran):
    a = taban.get_json()
    y = _kos(istemci, **{ORAN: oran}).get_json()
    assert abs(y['expansion_ratio'] / oran - 1.0) <= 1e-9
    assert y['throat_diameter'] == a['throat_diameter']
    assert y['chamber_pressure'] == a['chamber_pressure']
    s = {f['quantity']: f['value'] for f in y['fixed_nozzle']['freed']}
    assert set(s) == {'exit_pressure'}
    pe0 = a['nozzle_design']['performance']['exit_pressure']
    assert (s['exit_pressure'] > pe0) == (oran < a['expansion_ratio'])
    # tasarım ortamına tam genişleyen nozul itkide üst sınırdır
    assert y['average_thrust'] < a['average_thrust']
    metin = y['cad_design']['nozzle_design']['expansion_ratio_basis']
    assert 'Entered by the user' in metin


def test_yanma_yasasi_sicramasinda_sinirda_tutunur(istemci):
    """KNDX'in yasası 25,7 barda sıçrar; 19,75 mm iki boğazın arasındadır."""
    y = _kos(istemci, basincsiz=True, **{BOGAZ: 19.75}).get_json()
    assert y['throat_diameter'] == pytest.approx(19.75, rel=1e-9)
    assert y['fixed_nozzle']['pressure_state'] == 'held_at_burn_law_boundary'
    assert y['chamber_pressure'] == pytest.approx(25.7, abs=1e-6)
    assert max(y['thrust_curve']['pressure']) == pytest.approx(25.7, abs=1e-6)
    assert y['thrust_curve']['regime_boundary_hold']
    kod = [w['code'] for w in y['fixed_nozzle']['warnings']]
    assert kod == ['solid_fixed_nozzle.held_at_boundary']
    c = y['thrust_curve']
    assert trapezoid(c['mass_flow'], c['time']) == pytest.approx(
        y['propellant_mass'], rel=5e-3)


def test_birden_cok_denge_basinci_soylenir():
    """Yasa sınırda YUKARI sıçrarsa aynı boğaz iki basınçta dengededir."""
    from hrma.app import _solid_pressure_for_throat

    class Motor:
        burn_rate_law_key = 'kndx'

        def __init__(self, p):
            self.p = p

        def _estimate_throat_diameter(self):
            # 59,3 barda %2 büyüyen, her parçada azalan boğaz
            return (30.0 - 0.05 * self.p) * (1.02 if self.p > 59.3
                                             else 1.0) / 1e3
    # 59,3 barda: 27,035 mm -> 27,5757 mm; arası iki parçada da var
    p, durum, oteki = _solid_pressure_for_throat(Motor, 27.3, 80.0)
    assert durum == 'solved'
    assert p == pytest.approx(54.0, abs=1e-9)
    assert oteki == [pytest.approx((30 - 27.3 / 1.02) / .05, abs=1e-9)]


def _ret(y, kod, alanlar):
    g = y.get_json()
    assert y.status_code == 422, g
    assert g['error_code'] == kod
    assert [f['field'] for f in g['invalid_fields']] == alanlar
    assert 'thrust_curve' not in g
    return g


def test_bogaz_ve_oda_basinci_asiri_belirlenmis(istemci):
    g = _ret(_kos(istemci, **{BOGAZ: 18.0}),
             'throat_and_chamber_pressure_overdetermined',
             [BOGAZ, 'chamber_pressure'])
    assert BOGAZ in g['message'] and 'chamber_pressure' in g['message']


def test_bogaz_ve_itki_hedefi_asiri_belirlenmis(istemci):
    g = _ret(_kos(istemci, basincsiz=True, thrust=1000, burn_time=2,
                  **{BOGAZ: 18.0}),
             'throat_and_design_target_overdetermined',
             [BOGAZ, 'thrust', 'burn_time'])
    assert BOGAZ in g['message'] and 'thrust' in g['message']


@pytest.mark.parametrize('alan', [BOGAZ, ORAN])
@pytest.mark.parametrize('deger,neden', [
    (0, 'out_of_accepted_range'), (-3, 'out_of_accepted_range'),
    (True, 'boolean_is_not_a_number'), ('18', 'not_a_number')])
def test_gecersiz_deger_adiyla(istemci, alan, deger, neden):
    y = _kos(istemci, basincsiz=alan == BOGAZ, **{alan: deger})
    g = _ret(y, 'fixed_nozzle_input_invalid', [alan])
    assert g['invalid_fields'][0]['reason'] == neden


def test_sonsuz_deger_adiyla(istemci):
    metin = json.dumps(dict({k: v for k, v in GOVDE.items()
                             if k != 'chamber_pressure'},
                            **{BOGAZ: math.inf}))
    y = istemci.post('/calculate_solid', data=metin, headers=HEADERS,
                     content_type='application/json')
    assert y.status_code in (400, 422)
    assert 'thrust_curve' not in y.get_json()


def test_taneye_sigmayan_ve_ulasilamayan_bogaz(istemci):
    _ret(_kos(istemci, basincsiz=True, **{BOGAZ: 80.0}),
         'throat_not_inside_grain', [BOGAZ])
    g = _ret(_kos(istemci, basincsiz=True, **{BOGAZ: 3.0}),
             'throat_not_reachable', [BOGAZ])
    alt, ust = g['invalid_fields'][0]['accepted_range']
    assert 3.0 < alt < ust
    # aralığın içi gerçekten çözülür
    y = _kos(istemci, basincsiz=True, **{BOGAZ: 0.5 * (alt + ust)})
    assert y.status_code == 200


def test_basinc_da_bogaz_da_yoksa_eskisi_gibi_eksik(istemci):
    y = _kos(istemci, basincsiz=True)
    assert y.status_code == 422
    assert y.get_json()['missing_fields'] == ['chamber_pressure']


def test_bogaz_varken_oda_basinci_varsayilan_diye_yazilmaz(istemci):
    y = _kos(istemci, basincsiz=True, **{BOGAZ: 18.0}).get_json()
    adlar = [k['field'] for k in y.get('defaults_applied') or []]
    assert 'chamber_pressure' not in adlar
