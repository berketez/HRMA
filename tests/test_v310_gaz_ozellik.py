"""V310/T19: gaz tarafı katsayısının c_p, μ ve Pr'si tek kaynaktan.

Kaynak ölçülen boğaz akısıyla seçildi (Kumakawa vd. 1990, NAL TR-1062T Ek
tabloları). Beklenen sayılar üründen kopyalanmaz: ya ölçümden ya da burada
yazılan bağımsız Bartz hesabından (Bartz 1963, NTRS 19650013685, Eş. 49-50).
"""

import math
import os
import re

import pytest

from hrma.app import app

pytest.importorskip('rocketcea')

RP1 = dict(
    motor_name='G', fuel_type='rp1', oxidizer_type='lox', thrust=10000,
    chamber_pressure=50, mixture_ratio=2.3, nozzle_expansion_ratio=8,
    burn_time=10, max_burn_duration=60, feed_pressure=75,
    combustion_efficiency=97, contraction_ratio=4, characteristic_length=1.1,
    safety_factor=2.5, injector_type='impinging', engine_cycle='pressure_fed',
    cooling_type='regenerative', chamber_material='cucrzr')
METAN = dict(RP1, fuel_type='methane', mixture_ratio=3.2, thrust=50000,
             engine_cycle='gas_generator')
#: (yakıt, P_c MPa, O/F, debi kg/s, c* verimi, ölçülen tepe akısı MW/m²)
KOSU = (
    ('GH2', 7.12, 5.96, 1.27, .996, 80.2), ('GH2', 9.08, 5.67, 1.60, .982, 99.0),
    ('GH2', 8.96, 6.86, 1.68, .969, 93.4), ('GH2', 8.14, 6.36, 1.48, .981, 87.7),
    ('GCH4', 3.51, 4.11, .86, .951, 28.5), ('GCH4', 5.36, 2.91, 1.31, .905, 47.8),
    ('GCH4', 6.92, 3.26, 1.72, .894, 52.4), ('GCH4', 5.23, 3.03, 1.28, .899, 44.2))
SOZLUK = os.path.join(os.path.dirname(__file__), '..', 'hrma', 'static', 'js',
                      'i18n_common.js')


def bartz(cp, mu, pr, pc, c_star, d_t, tc, tw, gamma):
    """Boğaz h_g'si [W/m²K]; R_c = 1,5 r_t (ürünün varsayımı)."""
    m2 = 1 + (gamma - 1) / 2
    s = 1 / ((.5 * tw / tc * m2 + .5) ** .68 * m2 ** .12)
    return (.026 / d_t ** .2 * mu ** .2 * cp / pr ** .6
            * (pc / c_star) ** .8 * (1 / .75) ** .1 * s)


def _coz(istek):
    r = app.test_client().post('/calculate_liquid', json=istek)
    assert r.status_code == 200, r.get_json()
    return r.get_json()


@pytest.fixture(scope='module')
def rp1():
    return _coz(RP1)


@pytest.fixture(scope='module')
def metan():
    return _coz(METAN)


def _oran(aile, kume):
    """Hesap/ölçüm geometrik ortalaması; T_w 700 K."""
    from rocketcea.cea_obj import CEA_Obj
    from hrma.engines.liquid_rocket_engine import (
        LIQUID_PROPELLANT_REFERENCE_TABLE as TABLO)
    ln = []
    for ad, pc, mr, debi, eta, olcum in KOSU:
        if ad != aile:
            continue
        o, p = CEA_Obj(oxName='LOX', fuelName=ad), pc * 145.0377
        cs = o.get_Cstar(Pc=p, MR=mr) * .3048 * eta
        tc = o.get_Tcomb(Pc=p, MR=mr) * 5 / 9 * eta ** 2
        mw, g = o.get_Chamber_MolWt_gamma(Pc=p, MR=mr, eps=8.)
        cp = o.get_Chamber_Transport(Pc=p, MR=mr, eps=8., frozen=1)[0] * 4184.
        t = TABLO[({'GH2': 'lh2', 'GCH4': 'methane'}[ad], 'lox')]
        if kume == 'motor':
            uclu = cp, t['mu_chamber'], t['pr_chamber']
        else:                               # eski metan/hidrojen marşı
            uclu = (g * 8314.46 / mw / (g - 1),
                    1.184e-7 * mw ** .5 * tc ** .6, 4 * g / (9 * g - 5))
        d_t = math.sqrt(4 * debi * cs / (pc * 1e6) / math.pi)
        m2 = 1 + (g - 1) / 2
        taw = tc * (1 + uclu[2] ** (1 / 3) * (m2 - 1)) / m2
        ln.append(math.log(bartz(*uclu, pc * 1e6, cs, d_t, tc, 700., g)
                           * (taw - 700.) / 1e6 / olcum))
    return math.exp(sum(ln) / len(ln))


@pytest.mark.parametrize('aile', ('GH2', 'GCH4'))
def test_secilen_kume_olculen_akiya_eskisinden_yakin(aile):
    yeni, eski = _oran(aile, 'motor'), _oran(aile, 'gamma')
    assert abs(math.log(yeni)) < abs(math.log(eski)) - 0.03
    assert .85 < yeni < 1.15


def _mars_md(y):
    sm = (y.get('thermal_protection') or {}).get('station_march') or {}
    return (sm.get('march_inputs') or y['cooling_system'][
        'regen_supercritical']['march_inputs'])['motor_data']


@pytest.mark.parametrize('motor', ('rp1', 'metan'))
def test_mars_ve_toplu_zincir_ayni_kumeyi_okur(motor, request):
    y = request.getfixturevalue(motor)
    k, md = y['cooling_system']['gas_property_set'], _mars_md(y)
    assert k['applied'] is True
    assert (md['gas_cp'], md['gas_viscosity'], md['prandtl']) == (
        k['cp_J_kgK'], k['mu_Pa_s'], k['Pr'])


def test_metan_marsinin_katsayisi_elle(metan):
    from hrma.analysis.regen_cooling import RegenCooling
    mi = metan['cooling_system']['regen_supercritical']['march_inputs']
    m = RegenCooling(**mi).solve()
    i = min(range(len(m['x_mm'])), key=lambda j: abs(
        m['x_mm'][j] - m['x_throat_mm']))
    k = metan['cooling_system']['gas_property_set']
    # c*: motorun yayımladığı (yama 04) ya da ideal bağıntı (Sutton Eş. 3-32)
    g = mi['gamma']
    c_star = mi['motor_data'].get('c_star') or math.sqrt(
        8314.462618 / mi['molecular_weight'] * mi['chamber_temperature'] / g
        ) * ((g + 1) / 2) ** ((g + 1) / (2 * (g - 1)))
    h = bartz(k['cp_J_kgK'], k['mu_Pa_s'], k['Pr'], mi['chamber_pressure'],
              c_star, mi['throat_diameter'], mi['chamber_temperature'],
              m['T_wall_hot_K'][i], mi['gamma'])
    q = h * (m['T_recovery_K'][i] - m['T_wall_hot_K'][i]) / 1e6
    assert m['q_MW_m2'][i] == pytest.approx(q, rel=5e-3)


def test_analiz_karti_motorun_katsayisini_gorur(metan):
    r = app.test_client().post('/api/analysis/wall-profile',
                               json={'motor_results': metan})
    assert r.status_code == 200, r.get_json()
    p = r.get_json()
    h_g = p['wall_profile']['h_g']
    k = metan['cooling_system']['gas_property_set']
    from hrma.analysis.heat_transfer_analysis import (
        wall_profile_inputs_from_motor)
    g = wall_profile_inputs_from_motor(metan)['inputs']
    assert (g['gas_cp'], g['gas_viscosity'], g['prandtl']) == (
        k['cp_J_kgK'], k['mu_Pa_s'], k['Pr'])
    # cidar sıcaklığı 300-1600 K arasında ne olursa olsun tepe bu aralıkta
    alt, ust = (bartz(k['cp_J_kgK'], k['mu_Pa_s'], k['Pr'],
                      g['chamber_pressure'] * 1e5, g['c_star'],
                      g['throat_diameter'], g['chamber_temperature'], t,
                      g['gamma']) for t in (1600., 300.))
    assert alt * .99 < max(h_g) < ust * 1.01


def test_dokulme_payi_gaz_belirsizliginden_kucukse_soylenir(rp1):
    from hrma.analysis.regen_cooling import RegenCooling
    from rocketcea.cea_obj import CEA_Obj
    sm = rp1['thermal_protection']['station_march']
    d = sm['carbon_deposit']['gas_property_check']
    cp, mu, _, pr = CEA_Obj(
        oxName='LOX', fuelName='RP-1').get_Chamber_Transport(
            Pc=50 * 14.50377, MR=2.3, eps=1.0, frozen=1)
    mi = sm['march_inputs']
    b = RegenCooling(**dict(mi, motor_data=dict(
        mi['motor_data'], gas_cp=cp * 4184., gas_viscosity=mu * 1e-4,
        prandtl=pr))).solve()
    beklenen = b['carbon_deposit']['band']['conservative']['peak_wall_hot_K']
    assert d['spalled_wall_all_cea_properties_K'] == pytest.approx(
        beklenen, abs=2.)
    assert d['spalled_wall_K'] < d['melting_K'] < beklenen
    u = [w for w in rp1['input_warnings'] if w['code']
         == 'warn.liquid.spalled_margin_below_gas_uncertainty']
    assert len(u) == 1 and u[0]['severity'] == 'warning'
    metin = open(SOZLUK, encoding='utf-8').read()
    cumle = re.findall(r"'" + re.escape(u[0]['code']) + r"': '(.+?)',\n", metin)
    assert len(cumle) == 2
    for c in cumle:
        assert set(re.findall(r'\{(\w+)\}', c)) == set(u[0]['params'])
