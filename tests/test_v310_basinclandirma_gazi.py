"""E6 · depolanmış basınçlandırma gazı: tank başına kaynaklı kural.

Kusur (C13, 23 Ara 2026): basınç beslemeli motor her itici çiftinde azot
yayımlıyordu. LH2 üstünde azot donar; LOX'ta çözünür ve yoğuşur (Sutton &
Biblarz 9. baskı böl. 6.5, s. 215: helyum yeğlenen gaz).
"""
import pytest

from hrma.engines import liquid_rocket_engine as lre

GOVDE = dict(thrust=25000, chamber_pressure=20, feed_pressure=30,
             engine_cycle='pressure_fed', cooling_type='ablative',
             injector_type='unlike_impinging', max_burn_duration=30)
CIFT = {'lox_rp1': ('rp1', 'lox', 2.3), 'lox_lh2': ('lh2', 'lox', 5.5),
        'lox_ch4': ('methane', 'lox', 3.2), 'n2o4_mmh': ('mmh', 'n2o4', 2.0)}
UYARI = {'warn.liquid.nitrogen_pressurant_freezes',
         'warn.liquid.nitrogen_pressurant_dissolves'}


@pytest.fixture(scope='module')
def kos():
    from hrma.app import app
    onb = {}

    def _kos(cift, **ek):
        anahtar = (cift, tuple(sorted(ek.items())))
        if anahtar not in onb:
            y, o, mr = CIFT[cift]
            with app.test_client() as c:
                r = c.post('/calculate_liquid', json=dict(
                    GOVDE, fuel_type=y, oxidizer_type=o, mixture_ratio=mr,
                    **ek))
            assert r.status_code == 200, str(r.get_json())[:300]
            onb[anahtar] = r.get_json()
        return onb[anahtar]
    return _kos


def _vana(j, tank):
    return j['propellant_tanks'][tank]['internal_structures'][
        'instrumentation']['relief_valve']


def _uyarilar(j):
    return [w for w in j.get('input_warnings') or [] if w['code'] in UYARI]


@pytest.mark.parametrize('cift', ['lox_rp1', 'lox_lh2', 'lox_ch4'])
def test_kriyojenik_tankli_motor_helyum_ister(kos, cift):
    j = kos(cift)
    p = j['feed_system']['pressurization']
    assert p['type'] == 'helium'
    assert 'Sutton & Biblarz' in p['type_basis'] and 'p. 215' in p['type_basis']
    for tank in ('oxidizer_tank', 'fuel_tank'):
        assert _vana(j, tank)['relieving_gas'] == 'helium'
    assert not _uyarilar(j)


def test_kural_tank_basina_ve_kaynakli(kos):
    k = {q['tank']: q for q in
         kos('lox_rp1')['feed_system']['pressurization']['tank_gas_rules']}
    assert k['oxidizer_tank']['rule_gas'] == 'helium'
    # RP-1 tankı azotla da olurdu; şişe ortak olduğu için helyum kullanılır.
    assert k['fuel_tank']['rule_gas'] == 'nitrogen'
    assert k['fuel_tank']['selected_gas'] == 'helium'
    assert all(q['suitable'] and q['rule_source'] for q in k.values())
    h2 = {q['tank']: q for q in
          kos('lox_lh2')['feed_system']['pressurization']['tank_gas_rules']}
    assert h2['fuel_tank']['rule_gas'] == 'helium'
    assert 'freezes' in h2['fuel_tank']['rule_basis']
    assert 'SP-125' in h2['fuel_tank']['rule_source']


def test_depolanabilir_cift_azotta_kalir(kos):
    j = kos('n2o4_mmh')
    assert j['feed_system']['pressurization']['type'] == 'gaseous_nitrogen'
    assert _vana(j, 'fuel_tank')['relieving_gas'] == 'nitrogen'
    assert not _uyarilar(j)


def test_kullanici_azotu_uygulanir_ve_uyarilir(kos):
    j = kos('lox_lh2', pressurization_type='nitrogen')
    assert j['feed_system']['pressurization']['type'] == 'gaseous_nitrogen'
    assert _vana(j, 'oxidizer_tank')['relieving_gas'] == 'nitrogen'
    u = {w['code']: w for w in _uyarilar(j)}
    assert set(u) == UYARI and len(_uyarilar(j)) == 2
    assert u['warn.liquid.nitrogen_pressurant_freezes']['params'][
        'propellant'] == 'LH2'
    d = u['warn.liquid.nitrogen_pressurant_dissolves']
    assert d['params']['propellant'] == 'LOX'
    assert d['params']['tank_bar'] > d['params']['n2_sat_bar']
    # Kod sözlüğe girene kadar kullanıcı İngilizce cümleyi görür.
    assert all('{propellant}' in w['fallback'] for w in u.values())
    assert not any(q['suitable'] for q in j['feed_system']['pressurization'][
        'tank_gas_rules'])


def test_kullanici_azotu_depolanabilir_ciftte_uyari_uretmez(kos):
    assert not _uyarilar(kos('n2o4_mmh', pressurization_type='nitrogen'))


def test_reddedilen_ozgaz_da_ayni_kurala_duser(kos):
    p = kos('lox_rp1', pressurization_type='autogenous')['feed_system'][
        'pressurization']
    assert p['type'] == 'helium' and 'rejected' in p['type_basis']


def test_kural_sayilari_coolprop_ile_ayni():
    """Tablodaki sıcaklık ve basınçlar elle yazıldı; bağımsız kaynaktan
    (CoolProp hal denklemleri) yeniden hesaplanır."""
    PropsSI = pytest.importorskip('CoolProp.CoolProp').PropsSI
    assert lre.NITROGEN_TRIPLE_POINT_K == pytest.approx(
        PropsSI('Ttriple', 'Nitrogen'), abs=5e-3)
    assert lre.NITROGEN_CRITICAL_POINT_K == pytest.approx(
        PropsSI('Tcrit', 'Nitrogen'), abs=5e-3)
    for ad, akiskan in (('lox', 'Oxygen'), ('lh2', 'ParaHydrogen'),
                        ('methane', 'Methane')):
        k = lre.PRESSURANT_TANK_RULES[ad]
        T = PropsSI('T', 'P', 101325.0, 'Q', 0, akiskan)
        assert k['liquid_k'] == pytest.approx(T, abs=0.01)
        if k['n2_sat_bar'] is None:
            assert T < lre.NITROGEN_TRIPLE_POINT_K
        else:
            assert T < lre.NITROGEN_CRITICAL_POINT_K
            assert k['n2_sat_bar'] == pytest.approx(
                PropsSI('P', 'T', T, 'Q', 0, 'Nitrogen') / 1e5, abs=0.01)


def test_turbopompali_motorun_gazi_degismedi(kos):
    j = kos('lox_rp1', engine_cycle='gas_generator', feed_pressure=None)
    assert j['feed_system']['pressurization']['type'] == 'helium'
    assert 'stored helium' in j['feed_system']['pressurization']['type_basis']
