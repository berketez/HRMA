"""Ceketten çıkan yakıt: uyarının sıcaklığı ve enjektörün yoğunluğu.

LOX/LH2 20 kN, 30 bar, rejeneratif: yakıt ceketten 238 K'de çıkar.

* Kaynama uyarısı bu sıcaklığı 513 K yazıyordu (form varsayılanı 300 K giriş).
* Yakıt delikleri 70,9 kg/m³ sıvıyla boyutlanıyor, ekran "momentum oranı
  bandın içinde" diyordu; oysa yakıt enjektöre ~5 kg/m³ gazla gelir. Y8'den
  beri delikler gaz akısıyla boyutlanır.
"""
import pytest

from hrma.constants import PA_PER_BAR
from tests.test_v310_cidar_bandi import _motor

LH2 = dict(fuel_type='lh2', oxidizer_type='lox', thrust=20000,
           chamber_pressure=30, mixture_ratio=5.5, feed_pressure=130,
           injector_pressure_drop=20, discharge_coefficient=0.7,
           injector_elements=100, injector_type='unlike_impinging',
           engine_cycle='pressure_fed', chamber_material='cucrzr',
           cooling_type='regenerative', max_wall_temp=800,
           max_burn_duration=30, safety_factor=2.5)


def _hesap(**k):
    from hrma.app import app
    r = app.test_client().post('/calculate_liquid', json=k,
                               base_url='http://127.0.0.1:5000')
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def _uyari(y, kod):
    return [w for w in y['input_warnings'] if w['code'] == 'warn.liquid.' + kod]


@pytest.fixture(scope='module')
def lh2():
    return _hesap(**LH2)


@pytest.fixture(scope='module')
def rp1():
    return _motor()


@pytest.mark.parametrize('motor', ['lh2', 'rp1'])
def test_kaynama_uyarisi_yayimlanan_sicakligi_yazar(motor, request):
    y = request.getfixturevalue(motor)
    w = _uyari(y, 'coolant_boiling_check_not_evaluated')
    assert len(w) == 1
    assert w[0]['params']['t_exit'] == round(
        y['cooling_system']['coolant_exit_temperature'])


def test_gaz_yakit_bagimsiz_yogunlukla(lh2):
    """Y8: delikler gazla boyutlanır; yoğunluk ve alan ceket çıkışından elle kurulur."""
    CP = pytest.importorskip('CoolProp.CoolProp')
    d = lh2['injection_system']['injector_design_detail']
    c = d['fuel_circuit']
    pc = LH2['chamber_pressure'] * PA_PER_BAR
    p = pc + c['delta_p_bar'] * PA_PER_BAR
    t = lh2['cooling_system']['coolant_exit_temperature']
    rho = CP.PropsSI('D', 'T', t, 'P', p, 'ParaHydrogen')
    assert not _uyari(lh2, 'injector_fuel_enters_as_gas')      # kırmızı uyarı kalktı
    w, = _uyari(lh2, 'injector_fuel_holes_sized_for_gas')
    assert w['severity'] == 'info'
    assert w['params']['rho_gas'] == pytest.approx(rho, rel=0.02)
    # ideal gaz, izentropik, boğulmasız (Anderson Böl. 3) elle
    r, cp0 = 8.314462618 / 2.01588e-3, CP.PropsSI('CP0MASS', 'T', t, 'P', p, 'ParaHydrogen')
    g = cp0 / (cp0 - r)
    x = pc / p
    aki = p * (2 * g / ((g - 1) * r * t) * (x ** (2 / g) - x ** ((g + 1) / g))) ** 0.5
    alan = c['mdot_kg_s'] / (c['cd'] * aki)
    assert c['total_area_mm2'] * 1e-6 == pytest.approx(alan, rel=0.03)
    # aynı debi sıvı yoğunluğuyla 4 kattan küçük bir alana sığardı
    sivi = c['mdot_kg_s'] / (c['cd'] * (2 * lh2['fuel_density'] * (p - pc)) ** 0.5)
    assert c['total_area_mm2'] * 1e-6 > 4 * sivi


def test_gaz_yakitta_momentum_gaz_hiziyla_hukumlenir(lh2):
    """Yakıt hızı ~4 kat artınca oran bandın dışına çıkar; hüküm artık verilir."""
    d = lh2['injection_system']['injector_design_detail']
    m, f, o = d['momentum'], d['fuel_circuit'], d['ox_circuit']
    elle = f['mdot_kg_s'] * f['velocity_m_s'] / (o['mdot_kg_s'] * o['velocity_m_s'])
    assert m['momentum_ratio'] == pytest.approx(elle, rel=1e-9) and elle > 1.3
    assert m['ok'] is False and 'gas_fuel_note' in m


def test_sivi_yakitta_yeni_alarm_yok(rp1):
    assert not _uyari(rp1, 'injector_fuel_enters_as_gas')
    assert not _uyari(rp1, 'injector_fuel_holes_sized_for_gas')
    d = rp1['injection_system']['injector_design_detail']
    assert 'fuel_state_at_injector' not in d


# ---------- genleşmeli çevrimin basınç zinciri ----------
GENLESMELI = dict(LH2, thrust=60000, chamber_pressure=40,
                  engine_cycle='expander')


@pytest.mark.parametrize('dp', [20, 6])
def test_turbin_cikisi_enjektorun_istedigi_basinctir(dp):
    """Çevrim ve enjektör aynı düşümü okur: türbin P_c + dp'de bırakır.

    Ayrı okunurken (çevrim %15, enjektör 20 bar) türbin 46 bar'da
    bırakıyor, enjektör 60 bar istiyordu; kapanan her genleşmeli motorda
    kritik uyarı çıkıyor, pompa gücü de düşük yazılıyordu.
    """
    y = _hesap(**dict(GENLESMELI, injector_pressure_drop=dp))
    c = y['detailed_feed_system']['engine_cycle_solution']
    assert c['converged'] is True
    cikis = c['shafts'][0]['turbine']['exit_pressure_bar']
    istenen = y['injection_system']['injector_design_detail'][
        'fuel_circuit']['delta_p_bar']
    assert istenen == pytest.approx(dp, rel=1e-6)
    assert cikis == pytest.approx(
        GENLESMELI['chamber_pressure'] + dp, rel=1e-6)      # el hesabı
    assert c['pressure_chain']['status'] == 'closed'
    assert not _uyari(y, 'expander_pressure_chain_open')


def test_enjektor_dusumu_ayrilirsa_zincir_uyarisi_cikar():
    """Bekçi durur: enjektör çevrimin düşümünden çok isterse söylenir."""
    from hrma.engines import liquid_rocket_engine as lre
    m = object.__new__(lre.LiquidRocketEngine)
    m.engine_cycle, m.P_c, m.design_warnings = 'expander', 40.0, []
    cev = {'converged': True,
           'shafts': [{'turbine': {'exit_pressure_bar': 46.0}}]}
    m._check_expander_pressure_chain(
        {'engine_cycle_solution': cev},
        {'injector_design_detail': {'fuel_circuit': {'delta_p_bar': 20.0}}})
    assert cev['pressure_chain']['status'] == 'open'
    w, = m.design_warnings
    assert w['code'] == 'warn.liquid.expander_pressure_chain_open'
    assert w['severity'] == 'critical'
    assert w['params']['short_bar'] == pytest.approx(14.0)


@pytest.mark.parametrize('kod', ['injector_fuel_enters_as_gas',
                                 'injector_fuel_holes_sized_for_gas',
                                 'injector_gas_holes_do_not_fit',
                                 'injector_hot_gas_fuel_holes',
                                 'injector_hot_gas_ox_holes',
                                 'expander_pressure_chain_open'])
def test_yeni_uyarilar_iki_dilde(kod):
    from hrma.export import rapor_sozluk
    en, tr = (rapor_sozluk.sozluk(d)['warn.liquid.' + kod] for d in ('en', 'tr'))
    assert en != tr and 'S1' not in en + tr
