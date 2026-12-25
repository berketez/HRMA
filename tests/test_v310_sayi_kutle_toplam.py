"""SAYI/K13 adım 3 + SAYI/H1 — toplam, küçük motorda kalemlerin toplamı, büyükte kalemler x ayar.

SAYI/H1'den beri toplam kalemlerden gelir (test_v310_kutle_kalem_ayari.py);
buradaki bağıntı bağımsız kıyastır (``engine_total.relation_check``).

Bağıntı burada kayıttaki 13 motordan yeniden kurulur (ürünün uyum işlevleri
çağrılmaz): M = a·τ^b + k·Q, k ln hatayı en küçük yapar.
"""
import math

import numpy as np
import pytest

from hrma.analysis import engine_mass_model as emm
from tests.test_v310_sayi_kutle_kabuk import kos

LB, HP = 0.45359237, 745.6998715822702
LE7 = dict(fuel_type='lh2', mixture_ratio=6.0, thrust=1080000, chamber_pressure=127, nozzle_expansion_ratio=52,
           design_ambient_mode='vacuum')


def _omega(rpm):
    return rpm * math.pi / 30.0


def _tork_uyumu():
    x, y = [], []
    for r in (q for q in emm.load_records()['turbopumps']['rows'] if q['in_fit']):
        guc = r['weight_lbm'] * r['specific_power_hp_lbm'] * HP
        p = r['pumps']
        w = ([1.0] if len(p) == 1 else [q['power_hp'] for q in p] if all(q['power_hp'] for q in p)
             else [q['weight_flow_lbm_s'] * q['head_ft'] for q in p])
        x.append(sum(v / sum(w) * guc / _omega(q['speed_rpm']) for v, q in zip(w, p)))
        y.append(r['weight_lbm'] * LB)
    b, a = np.polyfit(np.log(x), np.log(y), 1)
    return lambda t: math.exp(a) * t ** b


def _pompa(f, po, pf, no, nf, yakit):
    t = [po / _omega(no), pf / _omega(nf)]
    return f(t[0]) + f(t[1]) if yakit == 'lh2' else f(sum(t))


def _bagla(satirlar, f):
    """k: Σ ln²[(m_TP + k·Q)/M] en küçük; sık ızgara."""
    m = np.array([r['dry_mass_kg'] for r in satirlar])
    q = np.array([r['volume_flow_m3_s'] for r in satirlar])
    t = np.array([_pompa(f, r['oxidizer_pump_w'], r['fuel_pump_w'], r['oxidizer_pump_rpm'], r['fuel_pump_rpm'],
                         r['fuel']) for r in satirlar])
    k = np.linspace(200.0, 6000.0, 58001)
    return float(k[np.argmin((np.log((t[:, None] + q[:, None] * k) / m[:, None]) ** 2).sum(axis=0))])


@pytest.fixture(scope='module')
def buyuk():
    return kos(**LE7)


def test_total_by_hand(buyuk):
    y, t = buyuk, buyuk['component_sizing']['engine_total']
    f = _tork_uyumu()
    p = y['detailed_feed_system']['turbopump_analysis']
    po, pf = p['oxidizer_pump'], p['fuel_pump']
    tp = _pompa(f, po['design_power'] * 1e3, pf['design_power'] * 1e3, po['rotational_speed'], pf['rotational_speed'], 'lh2')
    q = y['oxidizer_flow'] / y['oxidizer_density'] + y['fuel_flow'] / y['fuel_density']
    elle = tp + _bagla(emm.load_records()['calibration']['rows'], f) * q
    assert t['method'] == 'published_engines'
    b = t['relation_check']
    assert b['status'] == 'ok' and b['dry_mass_kg'] == pytest.approx(elle, rel=1e-3)
    assert b['dry_mass_low_kg'] * b['dry_mass_high_kg'] == pytest.approx(b['dry_mass_kg'] ** 2, rel=1e-9)
    # Kalemlerden gelen toplam ile bağıntı aynı motorda aralıkları içinde.
    assert t['low_kg'] < t['mass_kg'] < t['high_kg']
    assert t['low_kg'] * t['high_kg'] == pytest.approx(t['mass_kg'] ** 2, rel=1e-9)
    assert t['low_kg'] < b['dry_mass_kg'] < t['high_kg']


def test_every_reader_gets_the_same_total(buyuk):
    from hrma.analysis.flight_vehicle import normalize
    from hrma.design_space.mass_items import engine_mass_cross_check
    y, cs = buyuk, buyuk['component_sizing']
    cm, M = cs['component_masses'], cs['engine_total']['mass_kg']
    assert cm['total_dry_mass'] == M == y['engine_mass_estimate'] == y['design_summary']['masses']['engine_mass_kg']
    assert cm['turbopump_assembly'] + cm['chamber_and_hardware'] == pytest.approx(M, rel=1e-9)
    assert cm['feed_system'] is None and cm['gimbal_assembly'] is None
    assert y['thrust_to_weight'] == pytest.approx(y['thrust'] / (M * 9.80665), rel=1e-9)
    v = normalize('liquid', y)
    assert next(k['mass_kg'] for k in v['engine_inert_mass_items'] if k['key'] == 'engine_dry') == M
    assert engine_mass_cross_check(y)['dry_mass_kg'] == M


def test_an_injector_plate_is_not_added_to_the_published_total(buyuk):
    """Plaka toplamın içindedir: seçilince toplam değişmez, tasarım uzayı ikinci kez saymaz."""
    from hrma.design_space import mass_items
    y = kos(injector_material='ss_316', **LE7)
    if y['component_sizing']['component_masses']['injector_assembly'] is not None:
        assert y['component_sizing']['engine_total']['mass_kg'] == pytest.approx(
            buyuk['component_sizing']['engine_total']['mass_kg'], rel=1e-9)
    kalem, eksik = mass_items.added_items('liquid', buyuk)
    assert not [k for k in kalem + eksik if k['key'] == 'injector_plate']


def test_small_engine_total_is_an_estimated_range():
    y = kos(thrust=25000, chamber_pressure=70, engine_cycle='gas_generator')
    cs, t = y['component_sizing'], y['component_sizing']['engine_total']
    assert t['method'] == 'sum_of_items' and t['mass_kg'] == cs['component_masses']['total_dry_mass']
    r, cm = cs['mass_ranges'], cs['component_masses']
    assert t['low_kg'] == pytest.approx(t['mass_kg'] - sum(cm[k] - v['low_kg'] for k, v in r.items()), rel=1e-9)
    assert t['high_kg'] == pytest.approx(t['mass_kg'] + sum(v['high_kg'] - cm[k] for k, v in r.items()), rel=1e-9)
    assert 'ESTIMATED RANGE' in cs['mass_method']['total']


def test_the_only_published_small_engine_is_inside_the_range():
    """S5.92: 19,6 kN, 98 bar, O/F 2,0, vakum özgül itkisi 327 s, 75 kg. Hiçbir uyuma girmez; genişleme oranı
    basılmamış, yayımlanan özgül itkiyi veren değer alınır. Toplam bu motoru HAFİF bulur (Y7: 57 kg, -%23; ±%20
    ölçütü tutmadı); ekran bunu iki sayıyla yazar."""
    k = emm.load_records()['small_engine_check']
    y = kos(fuel_type='udmh', oxidizer_type='n2o4', engine_cycle='gas_generator', thrust=k['thrust_vacuum_n'],
            chamber_pressure=98, mixture_ratio=k['mixture_ratio'], nozzle_expansion_ratio=88, combustion_efficiency=None,
            contraction_ratio=None, characteristic_length=None, feed_pressure=None, safety_factor=None,
            design_ambient_mode='vacuum', chamber_material=None, injector_type=None, cooling_type=None)
    assert y['isp_vacuum'] == pytest.approx(k['isp_vacuum_s'], abs=1.0)
    cs, t = y['component_sizing'], y['component_sizing']['engine_total']
    assert t['method'] == 'sum_of_items'
    assert t['low_kg'] < k['dry_mass_kg'] < t['high_kg']
    # Baş taraf toplamda: kalemlerin yalın toplamından yayımlanana daha yakın.
    bas = cs['head_end_drawn']['mass_kg']
    assert abs(t['mass_kg'] - 75.0) < abs(t['mass_kg'] - bas - 75.0)
    # Kayıttaki ölçüm bugünkü üründen: geçişin alt ucu ondan kurulur (tools/motor_kutlesi/yeniden_kur.py).
    o, e = k['measured'], t['small_engine_exam']
    assert o['head_end_kg'] == pytest.approx(bas, rel=0.05) and e['published_kg'] == k['dry_mass_kg']
    assert e['predicted_kg'] == pytest.approx(t['mass_kg'], rel=0.02)


def test_range_holds_the_engines_it_never_saw():
    """Bırak-bir-aile: k ve aralık öteki ailelerden, sınanan motorun aralıkta olup olmadığı sayılır."""
    from scipy.stats import t as st
    f, R = _tork_uyumu(), emm.load_records()['calibration']['rows']
    hata = {}
    for r in R:
        k = _bagla([q for q in R if q['family'] != r['family']], f)
        tp = _pompa(f, r['oxidizer_pump_w'], r['fuel_pump_w'], r['oxidizer_pump_rpm'], r['fuel_pump_rpm'], r['fuel'])
        hata[r['engine']] = (r['family'], math.log((tp + k * r['volume_flow_m3_s']) / r['dry_mass_kg']))
    icinde = 0
    for a, e in hata.values():
        kalan = [(b, x) for b, x in hata.values() if b != a]
        yari = st.ppf(0.95, len({b for b, _x in kalan}) - 1) * math.sqrt(sum(x * x for _b, x in kalan) / len(kalan))
        icinde += abs(e) <= yari
    c = emm.total_range()
    assert (c['inside'], c['count']) == (icinde, len(R))
    assert icinde >= 11
    assert c['median_abs_error'] == pytest.approx(np.median([abs(math.expm1(e)) for _a, e in hata.values()]), rel=5e-3)
    assert c['median_abs_error'] <= 0.25


def test_unsolved_cooling_circuit_publishes_no_total():
    # F-1 boyundaki RP-1 motoru SAYI/H1'den beri çözülüyor (geniş kanalda
    # düşüm küçük). Kullanıcının tek milimetrelik az kanalı devreyi tüketir.
    y = kos(thrust=6700000, chamber_pressure=70, cooling_channels=40, cooling_channel_width=1.0)
    assert 'warn.liquid.cooling_dependent_values_withheld' in {
        w['code'] for w in y['input_warnings']}
    cs = y['component_sizing']
    assert cs['component_masses']['total_dry_mass'] is None
    assert cs['engine_total'] is None and cs['mass_ranges'].get('turbopump_assembly') is None


def test_screens_carry_the_basis_in_two_languages():
    from pathlib import Path
    kok = Path(__file__).resolve().parents[1] / 'hrma'
    sozluk = (kok / 'static/js/i18n_pages.js').read_text(encoding='utf-8')
    yeni = (kok / 'static/ui/js/kati/sivi_sozluk.js').read_text(encoding='utf-8')
    sayfa = (kok / 'templates/liquid.html').read_text(encoding='utf-8')
    for ad in ('mass_range_note', 'mass_pump_outside', 'mass_rest_of_engine', 'mass_total_scaled',
               'mass_drawn_heavy', 'mass_total_estimate', 'gimbal_assembly'):
        assert sozluk.count(f"'liq.msg.{ad}':") == 2 and f"'liq.msg.{ad}'" in sayfa, ad
    for ad in ('m.gimbal', 'm.basTaraf', 'kutleAralik', 'kutleAralikB', 'kutleDis', 'turboTartilmadi', 'kutleYayim', 'kutleAgir', 'kutleTahmin'):
        assert yeni.count(f'"ui.sb.{ad}":') == 2, ad


def test_published_total_does_not_claim_the_injector_is_missing():
    """Plaka o toplamın içindedir: iki ekran da "kuru kütlede yok" yazmaz."""
    from pathlib import Path
    kok = Path(__file__).resolve().parents[1] / 'hrma'
    assert "yayim && q.key === 'injector_assembly') return" in (
        kok / 'static/ui/js/kati/sivi_bolumler.js').read_text(encoding='utf-8')
    assert "enjTartilmadi && (cs.engine_total || {}).method === 'published_engines') ? ''" in (
        kok / 'templates/liquid.html').read_text(encoding='utf-8')
