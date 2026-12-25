"""SAYI/K13 adım 2 — turbopompa SP-8107'den, hat + vana + gimbal ile aynı adımda.

Uyumlar burada numpy ile, kayıttaki tablodan yeniden kurulur; ürünün uyum
sınıfı çağrılmaz.
"""
import math

import numpy as np
import pytest

from hrma.analysis import engine_mass_model as emm
from tests.test_v310_sayi_kutle_kabuk import kos

LB, HP = 0.45359237, 745.6998715822702
GG25 = dict(thrust=25000, chamber_pressure=70, engine_cycle='gas_generator')
KALEM = ('combustion_chamber', 'nozzle_assembly', 'injector_assembly', 'turbopump_assembly', 'feed_system',
         'gimbal_assembly', 'head_end_assembly')


def elle(x, y, x0):
    """ln y = a + b ln x; döner: orta değer, %90 tahmin aralığı (t dağılımı)."""
    from scipy.stats import t
    lx, ly = np.log(x), np.log(y)
    b, a = np.polyfit(lx, ly, 1)
    n, s = len(x), math.sqrt(((ly - a - b * lx) ** 2).sum() / (len(x) - 2))
    q = a + b * math.log(x0)
    yari = t.ppf(0.95, n - 2) * s * math.sqrt(1 + 1 / n + (math.log(x0) - lx.mean()) ** 2 / ((lx - lx.mean()) ** 2).sum())
    return math.exp(q), math.exp(q - yari), math.exp(q + yari)


def sp8107(guc_w):
    r = [q for q in emm.load_records()['turbopumps']['rows'] if q['in_fit']]
    assert len(r) == 12
    return elle(np.array([q['weight_lbm'] * q['specific_power_hp_lbm'] * HP for q in r]),
                np.array([q['weight_lbm'] * LB for q in r]), guc_w)


def donanim(kalem, x0):
    d = emm.load_records()['hardware'][kalem]
    return elle(np.array([q[d['size_field']] for q in d['rows']]), np.array([q['mass_kg'] for q in d['rows']]), x0)


@pytest.mark.parametrize('ek', [GG25, {}], ids=['25kN', '200kN'])
def test_three_items_by_hand(ek):
    y = kos(**ek)
    cs, tp = y['component_sizing'], y['detailed_feed_system']['turbopump_analysis']
    kart = y['feed_system']['turbopump']
    # 62,7 kN üstünde toplam bağıntıdan gelir; kalemler kaydın içindedir.
    kutle, aralik = cs['engine_total']['items_kg'], cs['engine_total']['item_ranges']
    guc = (tp['oxidizer_pump']['design_power'] + tp['fuel_pump']['design_power']) * 1e3
    itki = y['thrust'] + 101325.0 * math.pi / 4.0 * (y['exit_diameter_mm'] * 1e-3) ** 2
    beklenen = {'turbopump_assembly': sp8107(guc), 'feed_system': donanim('feed', y['total_mass_flow']),
                'gimbal_assembly': donanim('gimbal', itki)}
    for ad, (orta, alt, ust) in beklenen.items():
        assert kutle[ad] == pytest.approx(orta, rel=1e-3), ad
        assert aralik[ad]['low_kg'] == pytest.approx(alt, rel=1e-3), ad
        assert aralik[ad]['high_kg'] == pytest.approx(ust, rel=1e-3), ad
    assert kart['total_mass'] == cs['component_masses']['turbopump_assembly']


def test_the_items_add_up_everywhere():
    """25 kN'de toplam = kalemler; özet, uçuş aracı ve tasarım uzayı aynı sayıyı okur."""
    from hrma.analysis.flight_vehicle import normalize
    y = kos(**GG25)
    cm = y['component_sizing']['component_masses']
    toplam = math.fsum(cm[k] for k in KALEM if cm[k] is not None)
    assert cm['total_dry_mass'] == pytest.approx(toplam, rel=1e-9)
    assert y['engine_mass_estimate'] == y['design_summary']['masses']['engine_mass_kg'] == cm['total_dry_mass']
    assert y['feed_system']['total_mass'] == pytest.approx(
        cm['turbopump_assembly'] + cm['feed_system'] + cm['gimbal_assembly'], rel=1e-9)
    v = normalize('liquid', y)
    assert next(k['mass_kg'] for k in v['engine_inert_mass_items'] if k['key'] == 'engine_dry') == cm['total_dry_mass']


def test_published_range_check_is_the_leave_one_out_count():
    r = [q for q in emm.load_records()['turbopumps']['rows'] if q['in_fit']]
    p = np.array([q['weight_lbm'] * q['specific_power_hp_lbm'] * HP for q in r])
    m = np.array([q['weight_lbm'] * LB for q in r])
    icinde = 0
    for i in range(12):
        s = np.arange(12) != i
        _o, alt, ust = elle(p[s], m[s], p[i])
        icinde += alt <= m[i] <= ust
    k = kos(**GG25)['component_sizing']['mass_ranges']['turbopump_assembly']['range_check']
    assert (k['inside'], k['count']) == (icinde, 12)
    assert icinde >= 10


def test_pressure_fed_engine_is_unchanged():
    """Basınç beslemeli: turbopompa 0, hat 2,5 kg/(kg/s), gimbal ve aralık yok."""
    y = kos(thrust=10000, chamber_pressure=50, engine_cycle='pressure_fed')
    cs = y['component_sizing']
    assert cs['component_masses']['turbopump_assembly'] == 0.0
    assert cs['component_masses']['feed_system'] == pytest.approx(2.5 * y['total_mass_flow'], rel=1e-6)
    assert 'gimbal_assembly' not in cs['component_masses'] and 'mass_ranges' not in cs


def test_no_pump_power_means_no_invented_turbopump():
    from hrma.engines.liquid_rocket_engine import LiquidRocketEngine
    m = LiquidRocketEngine.__new__(LiquidRocketEngine)
    m.F, m.P_a, m.d_e, m.fuel_type, m.mdot_total = 25e3, 1.01325, 0.2, 'rp1', 9.0
    # 9ac6a4572: işlev oda sayısını ve çevrimi de okur. İkisini her motorda
    # __init__ kurar; bu çıplak nesne kurucudan geçmediği için burada verilir.
    m.chamber_count, m.engine_cycle = 1, 'gas_generator'
    k = m._component_mass_estimate(0.0, 0.0)
    assert k['turbopump'] is None and k['feed_hardware']['mass_kg'] > 0
    assert m._turbopump_mass_fields(0.0, 0.0)['total_mass'] is None
    # Dört odalı motor: debi bütün motorun, her odanın kendi gimbali.
    # Gimbal bağıntısı oda itkisiyle: 4 × m(F_vakum/4); F_vakum elle.
    m.chamber_count = 4
    d = m._component_mass_estimate(0.0, 0.0)
    f_vac = 25e3 + 4 * 101325.0 * np.pi / 4.0 * 0.2 ** 2
    assert d['turbopump'] is None and d['feed_hardware'] == k['feed_hardware']
    assert d['gimbal']['mass_kg'] == pytest.approx(
        4 * emm.gimbal_mass(f_vac / 4)['mass_kg'], rel=1e-12)


def test_every_real_engine_carries_chamber_count():
    """Çıplak nesneye elle verilen iki alan kurucudan da çıkar (ürün yolu)."""
    from hrma.engines.liquid_rocket_engine import LiquidRocketEngine
    ortak = dict(thrust=25e3, chamber_pressure=50, mixture_ratio=2.3,
                 fuel_type='rp1', oxidizer_type='lox')
    m = LiquidRocketEngine(**ortak)
    assert (m.chamber_count, m.engine_cycle) == (1, 'gas_generator')
    assert LiquidRocketEngine(
        **ortak, overrides={'chamber_count': 4}).chamber_count == 4


@pytest.mark.parametrize('kalem,sinir', [('feed', 0.15), ('gimbal', 0.32)])
def test_hardware_relations_leave_one_out(kalem, sinir):
    """Gimbal ölçütü (%30) bir noktada tutmadı: 20 kN'lik çizilen gimbal %31,9."""
    assert emm.leave_one_hardware_out(kalem)['max_abs_error'] < sinir


def test_every_hardware_row_has_a_source():
    for d in (emm.load_records()['hardware'][k] for k in ('feed', 'gimbal')):
        assert len({r['engine'] for r in d['rows']}) == len(d['rows']) >= 4
        assert all(len(r['source']) > 40 and r['kind'] for r in d['rows'])
