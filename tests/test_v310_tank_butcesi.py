"""3.1.0 (T17): kanal araması kullanıcının tank basıncını aşmaz ve sığma bloğu
seçilen kanalındır.

Kusur: arama kaba ağda yapılıyor, bütçenin sınırındaki kanal yayımlanan ağda
%2 fazla düşüm veriyordu; 3.0.7'de hesaplanan metan motorları 422 alıyordu
(10 kN / 50 bar, tank 75 bar: gereken 75,27). İkinci kusur: ikinci çağrıda
``channel_count_fit`` 3 mm'lik başlangıç kanalına dönüyor, CAD motorun kendi
kanalını reddediyordu (37 kanal, n_max 21).
Ölçütler: docs/scofield/raw/OH/V310/kirmizi-yeni/OLCUT.md (sonuçtan önce).
"""
import math

import pytest

from hrma.analysis import channel_sizing as cs

RP1 = dict(motor_name='T17', fuel_type='rp1', oxidizer_type='lox',
           thrust=10000, chamber_pressure=50, mixture_ratio=2.3,
           nozzle_expansion_ratio=8, burn_time=10, max_burn_duration=60,
           feed_pressure=75, combustion_efficiency=97, contraction_ratio=4,
           characteristic_length=1.1, safety_factor=2.5,
           injector_type='impinging', engine_cycle='pressure_fed',
           cooling_type='regenerative', chamber_material='cucrzr')
METAN = dict(RP1, fuel_type='methane', mixture_ratio=3.2)
#: Açık çevrimde defter boğazı seçimden sonra küçültür: sığma bloğu 3 mm'lik
#: kanala dönüyor (148 kanal, n_max 65), seçilen sayı da bir fazla kalıyordu
#: (sığan 147).
METAN_GG = dict(METAN, engine_cycle='gas_generator', thrust=50000)
MOTORLAR = [METAN, RP1, METAN_GG]


# --- fit_to_budget: düşümü bilinen kanalla ----------------------------------

def _duz(sabit, sayac=None):
    """Düşüm = sabit / h³ (h mm); elle çözülebilir kanal."""
    def f(w, h, n):
        if sayac is not None:
            sayac.append(h)
        return {'dp_bar': sabit / (h * 1e3) ** 3}
    return f


def test_butcedeki_kanal_aynen_kalir():
    k = {'width_m': 1e-3, 'height_m': 2e-3, 'n_channels': 40, 'dp_bar': 9.0}
    iz = []
    assert cs.fit_to_budget(_duz(80.0, iz), k, 10.0, 0.01) is k
    assert iz == [2e-3]


def test_asan_kanal_elle_hesaplanan_derinlige_gelir():
    """80/h³ = 0,995 x 8 bar -> h = (80/7,96)^(1/3) = 2,1580 mm."""
    k = {'width_m': 1e-3, 'height_m': 2e-3, 'n_channels': 40, 'dp_bar': 7.9}
    e = cs.fit_to_budget(_duz(80.0), k, 8.0, 0.01)
    assert e['height_m'] * 1e3 == pytest.approx((80.0 / 7.96) ** (1 / 3),
                                                rel=1e-9)
    assert e['dp_bar'] <= 8.0
    assert (e['width_m'], e['n_channels']) == (1e-3, 40)


def test_sigmayan_kanal_none_doner():
    k = {'width_m': 1e-3, 'height_m': 2e-3, 'n_channels': 40, 'dp_bar': 7.9}
    # Derinlik tavanı 8,2 x genişlik = 8,2 mm: 5000/8,2³ = 9,07 bar > 8.
    assert cs.fit_to_budget(_duz(5000.0), k, 8.0, 0.02) is None
    assert cs.fit_to_budget(lambda w, h, n: {'error': 'x'}, k, 8.0,
                            0.004) is None


# --- Motor ------------------------------------------------------------------

@pytest.fixture(scope='module')
def kos():
    from hrma.app import app
    c, bellek = app.test_client(), {}

    def _kos(taban, **ek):
        q = tuple(sorted(dict(taban, **ek).items()))
        if q not in bellek:
            r = c.post('/calculate_liquid', json=dict(taban, **ek))
            bellek[q] = r.status_code, r.get_json()
        return bellek[q]
    return _kos


@pytest.fixture(scope='module')
def metan(kos):
    kod, y = kos(METAN)
    assert kod == 200, y.get('message')
    return y


def test_tank_beslemeli_metan_reddedilmez_ve_butcesine_sigar(metan):
    hat = metan['feed_system']['pressure_drops']['fuel_line']
    zincir = 50.0 + sum(hat[k] for k in (
        'tank_outlet', 'main_valve', 'filters', 'feed_lines', 'injector'))
    dp = metan['cooling_system']['cooling_pressure_drop']
    assert 0.0 < dp <= 75.0 - zincir
    assert metan['detailed_feed_system']['tank_pressure_margin_bar'] >= 0.0


def test_hedef_tutmuyorsa_eksik_yazilir(metan):
    s = metan['cooling_system']['channel_selection']
    assert s['status'] == 'closest' and s['pressure_limited_by_tank'] is True
    e = {k['item']: k for k in s['missing']}['hot_wall_K']
    assert e['missing'] == pytest.approx(
        s['result']['hot_wall_K'] - s['targets']['hot_wall_K'], rel=1e-12)
    assert e['missing'] > 0.0
    # Kanal yine de hız hedefli olandan iyidir.
    assert s['result']['hot_wall_K'] < s['velocity_channel']['hot_wall_K']
    kod = {w['code'] for w in metan['input_warnings']}
    assert 'warn.liquid.channel_hot_wall_short' in kod


def test_kapi_zinciri_karsilamayan_tanki_yine_reddeder(kos):
    """Ceketsiz zincir 61,5 bar ister; 60 bar'lık tank hiçbir kanalla yetmez."""
    kod, y = kos(METAN, feed_pressure=60)
    assert kod == 422
    assert y['error_code'] == 'pressure_fed_tank_below_required'
    assert y['invalid_fields'][0]['min'] > 61.5


@pytest.mark.parametrize('taban', MOTORLAR, ids=['metan', 'rp1', 'metan_gg'])
def test_sigma_blogu_secilen_kanalin_blogudur(kos, taban):
    kod, y = kos(taban)
    assert kod == 200
    c = y['cooling_system']
    f = c['channel_count_fit']
    assert c['channel_selection']['changed'] is True
    assert f['n_used'] == c['cooling_channels']
    assert f['channel_width_mm'] == pytest.approx(c['channel_width_mm'])
    assert f['land_width_mm'] == c['channel_selection']['land_width_mm']
    # Sığma ölçütü elle: N (w + s) <= 2π (r_boğaz + t_astar).
    r_t = y['throat_diameter'] * (500.0 if y['throat_diameter'] < 10 else 0.5)
    cevre = 2.0 * math.pi * (r_t + f['hot_wall_thickness_mm'])
    adim = f['channel_width_mm'] + f['land_width_mm']
    assert f['n_max'] == int(cevre / adim + 1e-9)
    assert c['cooling_channels'] <= f['n_max']


@pytest.mark.parametrize('taban', MOTORLAR, ids=['metan', 'rp1', 'metan_gg'])
def test_cad_motorun_kendi_kanalini_kabul_eder_fazlasini_reddeder(kos, taban):
    from hrma.export.motor_assembly import CadLimitError, build_plan
    _k, y = kos(taban)
    d = build_plan(y, 'liquid')['checks']['channel_fit']
    assert d['published']['n_used'] == y['cooling_system']['cooling_channels']
    b = dict(y, cooling_system=dict(
        y['cooling_system'], cooling_channels=1 + y['cooling_system'][
            'channel_count_fit']['n_max']))
    with pytest.raises(CadLimitError):
        build_plan(b, 'liquid')
