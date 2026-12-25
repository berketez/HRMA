"""ÖH V310 HİBRİT-İMALAT — maliyet: ortak fiyat, band, ölçek, eksik kalem.

Ölçütler: ``docs/scofield/raw/OH/V310/hibrit-imalat/kabul_olcutleri.md``
(koddan önce). Örnek motor ``test_v31_hibrit_imalat_plan.ornek_motor``.
"""

import json
import math

import pytest

from hrma.analysis import hybrid_cost as hc
from hrma.analysis import hybrid_manufacturing as hm
from hrma.data import manufacturing_rates as mr
from hrma.engines import solid_rocket_engine as sre
from tests.test_v31_hibrit_imalat_plan import (contasiz, olcekle,
                                               ornek_motor)

OLCEKLER = (0.7, 0.85, 1.0, 1.2, 1.5)


@pytest.fixture(scope='module')
def motor():
    govde, plan = ornek_motor()
    tk = hm.take_off(plan, govde)
    return {'govde': govde, 'plan': plan, 'tk': tk,
            'c': hc.cost_analysis(tk, govde['total_impulse'])}


@pytest.fixture(scope='module')
def olcekli():
    """Geometrik ölçekli motorlar (contasız; kesit standarttır)."""
    govde, plan = ornek_motor()
    out = {}
    for k in OLCEKLER:
        p = contasiz(plan)
        p = dict(p, parts=[olcekle(r, k) for r in p['parts']])
        tk = hm.take_off(p, govde)
        out[k] = (tk, hc.cost_analysis(tk, None))
    return out


# --- K11: alan adları ------------------------------------------------------
def test_alan_adlari_kati_motorla_ayni(motor):
    """Katı motorun anahtarları kaynak koddan okunur, elle yazılmaz."""
    import ast
    import inspect
    import textwrap
    agac = ast.parse(textwrap.dedent(inspect.getsource(
        sre.SolidRocketEngine._calculate_cost_analysis)))
    donus = next(n for n in ast.walk(agac) if isinstance(n, ast.Return)
                 and isinstance(n.value, ast.Dict))
    kati = [k.value for k in donus.value.keys]
    assert kati == ['material_costs_usd', 'manufacturing_costs_usd',
                    'development_costs_usd', 'cost_per_flight', 'basis']
    c = motor['c']
    assert set(kati) <= set(c)
    sozluk = {}
    for n in ast.walk(agac):
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Dict) \
                and isinstance(n.targets[0], ast.Name):
            sozluk.setdefault(n.targets[0].id, set()).update(
                k.value for k in n.value.keys
                if isinstance(k, ast.Constant))
    assert sozluk['hours'] <= set(c['manufacturing_costs_usd'])
    assert sozluk['mat'] | {'nozzle', 'propellant', 'case_materials',
                            'hardware', 'total_materials', 'unpriced_items'} \
        <= set(c['material_costs_usd'])
    assert sozluk['dev'] | {'total_development'} \
        <= set(c['development_costs_usd'])
    assert {'recurring_cost_usd', 'cost_per_ns_impulse'} \
        <= set(c['cost_per_flight'])


def test_sozlesme_parca_alanlari(motor):
    b = hm.manufacturing_analysis(motor['tk'])
    for p in b['parts']:
        assert {'id', 'name', 'material', 'mass_kg', 'stock', 'operations',
                'hours'} <= set(p)
    assert [p['id'] for p in motor['c']['parts']] == [
        p['id'] for p in b['parts']]


# --- K6: ortak fiyat ithal ------------------------------------------------
def test_ortak_fiyat_kopya_degil(motor, monkeypatch):
    once = motor['c']['material_costs_usd']['case_materials']
    ham = sum(t.material_qty for t in motor['tk'].parts
              if t.category == 'case_materials'
              and t.material_rate == 'steel_usd_per_kg')
    monkeypatch.setitem(sre.SOLID_COST_PARAMS['case_materials'], 'steel',
                        sre.SOLID_COST_PARAMS['case_materials']['steel'] + 1)
    sonra = hc.cost_analysis(motor['tk'])['material_costs_usd'][
        'case_materials']
    assert sonra - once == pytest.approx(ham, abs=0.02)


def test_ortak_satirlar_deger_tasimaz():
    ortak = [n for n, r in mr.RATES.items() if 'shared' in r]
    assert {'steel_usd_per_kg', 'labor_usd_per_hour',
            'graphite_usd_per_kg'} <= set(ortak)
    assert all('value' not in mr.RATES[n] for n in ortak)


# --- Elle doğrulama -------------------------------------------------------
def test_flans_malzemesi_elle(motor):
    """Kare levha kütüğü x yoğunluk x 8 USD/kg."""
    ln = next(p for p in motor['c']['parts'] if p['id'] == 'H01-fwd')
    t = next(t for t in motor['tk'].parts if t.id == 'H01-fwd')
    kenar = t.envelope['od_mm'] + 2.0 + 2 * 5.0
    ro = t.mass_kg / (t.volume_mm3 * 1e-9)
    kg = kenar ** 2 * t.stock['length_mm'] * ro * 1e-9
    assert ln['material_usd'] == pytest.approx(
        kg * sre.SOLID_COST_PARAMS['case_materials']['steel'], abs=0.006)


def test_satirlar_ara_toplama_kapanir(motor):
    c = motor['c']
    satir = math.fsum(p['priced_subtotal_usd']
                      for p in c['parts'] + c['shop_work'])
    assert satir == pytest.approx(
        c['cost_per_flight']['priced_subtotal_usd'], abs=0.2)
    m, w = c['material_costs_usd'], c['manufacturing_costs_usd']
    assert m['priced_subtotal_usd'] + w['priced_subtotal_usd'] == \
        pytest.approx(c['cost_per_flight']['priced_subtotal_usd'], abs=0.02)


# --- K7: fiyatı olmayan kalem ----------------------------------------------
def test_eksik_kalem_toplami_yayimlatmaz(motor):
    c = motor['c']
    assert not c['complete']
    # 3.1.0 (23 Ara 2026): örnek motorda H15 artık sığıyor ve çiziliyor;
    # malzeme toplamı tamdır. Eksik olan işçilik ve tezgâh hızlarıdır, bu
    # yüzden imalat ve uçuş başına toplam yine boş.
    assert c['material_costs_usd']['unpriced_items'] == []
    assert c['material_costs_usd']['total_materials'] > 0
    assert c['manufacturing_costs_usd']['total_manufacturing'] is None
    assert c['cost_per_flight']['recurring_cost_usd'] is None
    assert c['cost_per_flight']['cost_per_ns_impulse'] is None
    assert c['cost_per_flight']['priced_subtotal_usd'] > 0
    for e in c['not_priced']['missing_rates']:
        assert e['reason'] and e['items'], e['rate']
    # Ara toplam dolu ama ilgili kova boş: sıfır maliyet yazılmaz.
    assert c['manufacturing_costs_usd']['curing'] is None
    assert c['manufacturing_costs_usd']['casting'] is None


def test_butun_satirlar_dolunca_toplam_yayimlanir(motor, monkeypatch):
    """Fail-closed kapı kilitli değildir: eksik satırlar ve H15 giderilince
    toplam çıkar ve ara toplama eşittir."""
    for n, r in list(mr.RATES.items()):
        if 'shared' not in r and r['value'] is None:
            monkeypatch.setitem(mr.RATES, n, dict(
                r, value=1.0, low=0.5, high=2.0, confidence='low'))
    tk = hm.take_off(dict(motor['plan'], not_modelled=[]), motor['govde'])
    c = hc.cost_analysis(tk, 1000.0)
    f = c['cost_per_flight']
    assert c['complete'] and c['warnings'] == []
    assert f['recurring_cost_usd'] == f['priced_subtotal_usd']
    assert f['cost_per_ns_impulse'] == pytest.approx(
        f['recurring_cost_usd'] / 1000.0, abs=1e-4)
    assert hm.manufacturing_analysis(tk)['totals']['hours'] > 0


def test_fiyatsiz_malzeme_baska_malzemeye_dusmez(motor):
    import copy
    plan = copy.deepcopy(motor['plan'])
    for r in plan['parts']:
        if r['id'] == 'H04':
            r['material']['key'] = 'inconel_718'
    c = hc.cost_analysis(hm.take_off(plan, motor['govde']))
    ln = next(p for p in c['parts'] if p['id'] == 'H04')
    assert ln['status'] == 'not_priced' and ln['material_usd'] is None
    assert 'machinability of inconel_718' in ln['missing_rates']
    assert c['material_costs_usd']['injector'] is None


# --- K8: band ---------------------------------------------------------------
def _band(b):
    return (b['worst_low'], b['low'], b['nominal'], b['high'],
            b['worst_high'])


def test_band_sirali_ve_her_satirda(motor):
    b = motor['c']['cost_per_flight']['band_usd']
    assert list(_band(b)) == sorted(_band(b)) and b['low'] < b['nominal'] \
        < b['high']
    for p in motor['c']['parts']:
        assert p['band_usd']['low'] <= p['priced_subtotal_usd'] \
            <= p['band_usd']['high'], p['id']


def test_satir_bandi_daralinca_toplam_daralir(motor, monkeypatch):
    b0 = motor['c']['cost_per_flight']['band_usd']
    r = mr.RATES['setup_h']
    monkeypatch.setitem(mr.RATES, 'setup_h',
                        dict(r, low=r['value'], high=r['value']))
    b1 = hc.priced_band(motor['tk'].parts + motor['tk'].shop)
    assert b1['nominal'] == b0['nominal']
    assert b1['high'] - b1['low'] < b0['high'] - b0['low']
    assert b0['drivers'][0]['rate'] == 'setup_h'


def test_tek_satir_bandi_elle():
    """Tek fiyatlı kalemde band satırın kendi uçlarıdır."""
    t = hm.Takeoff(id='x', name='x', category='hardware', quantity=4,
                   route='purchased', material_rate='nut_usd_per_kg',
                   material_qty=2.0)
    r = mr.rate('nut_usd_per_kg')
    b = hc.priced_band([t])
    assert _band(b) == pytest.approx(
        [2 * r['low'], 2 * r['low'], 2 * r['value'], 2 * r['high'],
         2 * r['high']], abs=0.006)


# --- K9: ölçek ---------------------------------------------------------------
def test_olcek_buyudukce_maliyet_ve_sure_artar(olcekli):
    for alan in (
            lambda tk, c: c['cost_per_flight']['priced_subtotal_usd'],
            lambda tk, c: c['material_costs_usd']['priced_subtotal_usd'],
            lambda tk, c: c['manufacturing_costs_usd']['priced_subtotal_usd'],
            lambda tk, c: hm.manufacturing_analysis(tk)['totals'][
                'priced_hours'],
            lambda tk, c: hm.manufacturing_analysis(tk)['totals'][
                'stock_mass_kg']):
        v = [alan(*olcekli[k]) for k in OLCEKLER]
        assert all(b > a for a, b in zip(v, v[1:])), v


def test_olcekte_reddedilen_parca_yok(olcekli):
    """Tek yönlü artış, parça düştüğü için 'sağlanmış' olmasın."""
    for k, (tk, _c) in olcekli.items():
        assert [t.id for t in tk.parts if t.reason] == [], k


# --- K10, K16 ----------------------------------------------------------------
@pytest.mark.parametrize('girdi,kod', [
    (None, 'motor_result_missing'), ([], 'motor_result_missing')])
def test_bozuk_yanit_adli_ret(girdi, kod):
    r = hc.analyze_hybrid(girdi)
    for b in r.values():
        assert (b['status'], b['reason_code']) == ('rejected', kod)
        assert b['parts'] == [] and not b['complete']


def test_bos_motor_adli_ret():
    r = hc.analyze_hybrid({})
    for b in r.values():
        assert b['status'] == 'rejected' and b['reason_code'] and b['basis']


def test_tek_giris_iki_blok_json(motor):
    r = hc.analyze_hybrid(motor['govde'], plan=motor['plan'])
    assert set(r) == {'manufacturing_analysis', 'cost_analysis'}
    json.dumps(r, allow_nan=False)
    assert r['cost_analysis'] == motor['c']
