"""Ceketten çıkan yakıt: uyarının sıcaklığı ve enjektörün yoğunluğu.

LOX/LH2 20 kN, 30 bar, rejeneratif: yakıt ceketten 238 K'de çıkar.

* Kaynama uyarısı bu sıcaklığı 513 K yazıyordu (form varsayılanı 300 K giriş).
* Yakıt delikleri 70,9 kg/m³ sıvıyla boyutlanıyor, ekran "momentum oranı
  bandın içinde" diyordu; oysa yakıt enjektöre ~5 kg/m³ gazla gelir.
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
    """Yoğunluk ceket çıkışı entalpisinden; el hesabı aynı uyarıyı verir."""
    CP = pytest.importorskip('CoolProp.CoolProp')
    d = lh2['injection_system']['injector_design_detail']
    p = (LH2['chamber_pressure'] + d['fuel_circuit']['delta_p_bar'])
    rho = CP.PropsSI('D', 'T', lh2['cooling_system'][
        'coolant_exit_temperature'], 'P', p * PA_PER_BAR, 'ParaHydrogen')
    w, = _uyari(lh2, 'injector_fuel_enters_as_gas')
    assert w['severity'] == 'critical'
    assert w['params']['rho_gas'] == pytest.approx(rho, rel=0.02)
    # orifis denklemi geri çözülünce deliklerin sıvıyla kurulduğu görülür
    c = d['fuel_circuit']
    rho_delik = 2 * c['delta_p_bar'] * PA_PER_BAR * (
        c['cd'] / c['velocity_m_s']) ** 2
    assert w['params']['rho_liquid'] == pytest.approx(rho_delik, rel=0.01)
    assert w['params']['factor'] == pytest.approx(
        (w['params']['rho_liquid'] / rho) ** 0.5, rel=0.03)
    assert w['params']['rho_liquid'] > 10 * rho


def test_gaz_yakitta_momentum_hukmu_verilmez(lh2):
    m = lh2['injection_system']['injector_design_detail']['momentum']
    assert 0.7 <= m['momentum_ratio'] <= 1.3    # sayı durur
    assert m['ok'] is None                       # "bandın içinde" denmez


def test_sivi_yakitta_yeni_alarm_yok(rp1):
    assert not _uyari(rp1, 'injector_fuel_enters_as_gas')
    d = rp1['injection_system']['injector_design_detail']
    assert 'fuel_state_at_injector' not in d


# ---------- genleşmeli çevrimin basınç zinciri ----------
GENLESMELI = dict(LH2, thrust=60000, chamber_pressure=40,
                  engine_cycle='expander')


@pytest.mark.parametrize('dp,acik', [(20, True), (6, False)])
def test_turbin_cikisi_enjektore_yetmeli(dp, acik):
    """Türbin çıkışı 46 bar; enjektör 20 bar düşümle 60 bar ister, 6 ile 46."""
    y = _hesap(**dict(GENLESMELI, injector_pressure_drop=dp))
    c = y['detailed_feed_system']['engine_cycle_solution']
    assert c['converged'] is True                # güç dengesi iki hâlde kapalı
    cikis = c['shafts'][0]['turbine']['exit_pressure_bar']
    gereken = GENLESMELI['chamber_pressure'] + y['injection_system'][
        'injector_design_detail']['fuel_circuit']['delta_p_bar']
    assert (cikis < gereken - 0.05) is acik      # el hesabı
    assert (c['pressure_chain']['status'] == 'open') is acik
    w = _uyari(y, 'expander_pressure_chain_open')
    assert len(w) == int(acik)
    if acik:
        assert w[0]['severity'] == 'critical'
        assert w[0]['params']['short_bar'] == pytest.approx(
            gereken - cikis, abs=0.06)


@pytest.mark.parametrize('kod', ['injector_fuel_enters_as_gas',
                                 'expander_pressure_chain_open'])
def test_yeni_uyarilar_iki_dilde(kod):
    from hrma.export import rapor_sozluk
    en, tr = (rapor_sozluk.sozluk(d)['warn.liquid.' + kod] for d in ('en', 'tr'))
    assert en != tr and 'S1' not in en + tr
