"""Hibrit tane düzeni, artık duvar ve imalat uçları (``/api/hybrid-grain``).

Ölçütler: ``docs/scofield/raw/OH/V310/bagla-hibrit/KABUL.md``. Beklenen sayı
sabit yazılmaz: modülün doğrudan çağrısından ya da motor yanıtından okunur.
"""
import copy
import json
import math
import os
import time
from pathlib import Path

import numpy as np
import pytest

from hrma import api_hibrit_tane as uc
from hrma.analysis import hybrid_cost as hc
from hrma.analysis import hybrid_grain_sizing as hgs
from hrma.analysis import hybrid_manufacturing as hm
from hrma.analysis import hybrid_web_strength as hws
from hrma.data import manufacturing_rates as mr

GOVDE = json.loads((Path(__file__).parent / 'ui/veri/govde_hybrid.json')
                   .read_text('utf-8'))
MOTORLAR = {
    'htpb': GOVDE,
    'parafin': dict({k: v for k, v in GOVDE.items() if k not in (
        'regression_a', 'regression_n', 'fuel_density')},
        fuel_type='paraffin', thrust=1500, burn_time=6, total_impulse=9000),
    'dort_port': dict(GOVDE, port_count=4),
}
SEKILLER = {
    'single_circular': {},
    'circular_ring': dict(count=6, center_port_ratio=1.0),
    'wagon_wheel': dict(count=6, center_port_ratio=1.0, fillet_radius_mm=3),
    'double_d': dict(fillet_radius_mm=3),
}
#: Kaynağı olmayan satırlara elle yazılan sınama değerleri (ürün değeri değil).
ELLE = {'assembly_handling_h': 3.0, 'cam_programming_h': 6.0,
        'cure_equipment_usd_per_hour': 15.0, 'finish_phenolic_mm2_per_min': 5e3,
        'rough_phenolic_mm3_per_min': 2e4, 'fuel_batch_h': 4.0,
        'fuel_cure_dwell_h': 72.0, 'injector_flow_test_h': 1.5,
        'inspection_h': 2.5, 'n2o_clean_h': 2.0, 'proof_test_h': 3.5,
        'tape_wrap_cure_h_per_kg': 5.0, 'weld_volume_not_published': 0.05}


@pytest.fixture(scope='module')
def istemci():
    from hrma.app import app
    return app.test_client()


@pytest.fixture(scope='module')
def motor(istemci):
    bellek = {}

    def al(ad):
        if ad not in bellek:
            r = istemci.post('/calculate', json=MOTORLAR[ad])
            assert r.status_code == 200, r.get_json()
            y = r.get_json()
            bellek[ad] = {k: y.get(k) for k in (
                'motor', 'injector', 'data_sources')}
        return bellek[ad]
    return al


def _baslat(istemci, tur, yanit, secenek, **ek):
    return istemci.post(uc.PREFIX, json=dict(
        kind=tur, motor=yanit, options=secenek, **ek))


def _kos(istemci, tur, yanit, secenek, **ek):
    r = _baslat(istemci, tur, yanit, secenek, **ek)
    assert r.status_code == 202, r.get_json()
    b, sayac, son = r.get_json(), [], time.monotonic() + 120
    while True:
        d = istemci.get(b['poll_url']).get_json()
        if d['progress'] and d['progress'] not in sayac:
            sayac.append(d['progress'])
        if d['state'] != 'running':
            break
        assert time.monotonic() < son, 'iş bitmedi'
        time.sleep(0.05)
    r = istemci.get(b['result_url'])
    return r.status_code, r.get_json(), sayac, b


def _duz(p):
    return {(k[:-3] + '_m' if k.endswith('_mm') else k):
            (v * 1e-3 if k.endswith('_mm') else v) for k, v in p.items()}


# ---------------------------------------------------------------------------
# Port düzeni
# ---------------------------------------------------------------------------
@pytest.fixture(scope='module')
def portlar(istemci, motor):
    bellek = {}

    def al(ad):
        if ad not in bellek:
            kod, y, sayac, _b = _kos(istemci, 'ports', motor(ad), dict(
                shapes=SEKILLER, residual_web_mm=2.0, of_basis='initial'),
                source_identity=motor(ad)['motor'].get('identity'))
            assert kod == 200, y
            bellek[ad] = y, sayac
        return bellek[ad]
    return al


def _akis(yanit):
    """Port akışının girdisi: alevin viskozitesi ve motorun akı tabanı.

    3.1.0 (6e0cac38a, karar 22 Ara): merkez portuna düşen debi eşit bölüşüm
    değil, portların basınç düşümü eşitliğidir; modül bunu ``flow`` ile alır.
    Girdiler yanıttan kurulur, uçtan okunmaz."""
    m, ad = yanit['motor'], yanit['data_sources']
    gaz = uc.flame_gas(ad['fuel']['key'], ad['oxidizer']['key'].lower(),
                       1e5 * m['chamber_pressure'])
    return hgs.PortFlow(gaz.viscosity_pa_s, 'total' if m.get(
        'regression_flux_mode') == 'total' else 'ox')


def test_merkez_portunun_debisi_basinc_dengesinden(istemci, motor):
    """Bağımsız: yayımlanan akılarla dilim ve merkez portunun basınç düşümü
    aynıdır; eski bölüşümle (sürtünmesiz kural) aynı değildir.

    Merkez portu dilimden geniştir (1,3): eş hidrolik çapta iki kural aynı
    akıyı verir ve sınama boş kalırdı. Düşüm burada hücre hücre toplanır
    (giriş, yakıt eklenmesinin ivmesi, Fanning sürtünmesi f = 0,046 Re^-0,2;
    yoğunluk iki portta aynı, sadeleşir)."""
    from hrma.analysis.hybrid_port_march import (ENTRANCE_LOSS_COEFFICIENT,
                                                 FANNING_COEFFICIENT)
    y = motor('htpb')
    p = dict(SEKILLER['wagon_wheel'], center_port_ratio=1.3)
    kod, cevap, _s, _b = _kos(istemci, 'ports', y, dict(
        shapes={'wagon_wheel': p}, residual_web_mm=2.0, of_basis='initial'))
    assert kod == 200, cevap
    g = cevap['layouts']['wagon_wheel']['grain_geometry']
    req, yasa = hgs.requirement_from_motor(
        y, of_basis='initial', residual_web_m=2e-3)
    akis = _akis(y)
    n = 4000

    def dusum(port, G0, L):
        A, P = port.free_area_m2(0.0), port.free_perimeter_m(0.0)
        Dh = 4.0 * A / P
        artis = req.fuel_density_kg_m3 * yasa.a_si * G0 ** yasa.n * P * L / A
        G = G0 + artis * (np.arange(n) + 0.5) / n
        f = FANNING_COEFFICIENT * (G * Dh / akis.viscosity_pa_s) ** -0.2
        return (0.5 * (1.0 + ENTRANCE_LOSS_COEFFICIENT) * G0 ** 2
                + (G0 + artis) ** 2 - G0 ** 2
                + float(np.sum(2.0 * f * L / n / Dh * G ** 2)))

    def oran(s, aki):
        """İki portun düşüm oranı ve taşınan toplam oksitleyici."""
        geo = {q.name: q for q in s.port_set.ports}
        assert set(geo) == set(aki) == {'slice', 'center'}
        d = {ad: dusum(geo[ad], aki[ad], s.length_m) for ad in aki}
        return d['slice'] / d['center'], sum(
            geo[ad].count * geo[ad].free_area_m2(0.0) * aki[ad] for ad in aki)
    dengeli = hgs.size_grain('wagon_wheel', _duz(p), req, yasa, flow=akis)
    assert g['length_mm'] == pytest.approx(dengeli.length_m * 1e3, rel=1e-9)
    yayim = {q['name']: q['oxidizer_flux_initial_kg_m2_s'] for q in g['ports']}
    r, toplam = oran(dengeli, yayim)
    assert r == pytest.approx(1.0, rel=1e-6)
    assert toplam == pytest.approx(req.oxidizer_flow_kg_s, rel=1e-9)
    eski = hgs.size_grain('wagon_wheel', _duz(p), req, yasa)
    r, _t = oran(eski, {q['name']: q['oxidizer_flux_initial_kg_m2_s']
                        for q in eski.block['ports']})
    assert abs(r - 1.0) > 0.05


@pytest.mark.parametrize('ad', list(MOTORLAR))
def test_port_duzeni_modulun_dogrudan_cagrisiyla_ayni(ad, motor, portlar):
    y, sayac = portlar(ad)
    req, yasa = hgs.requirement_from_motor(
        motor(ad), of_basis='initial', residual_web_m=2e-3)
    akis = _akis(motor(ad))
    assert set(y['layouts']) == set(SEKILLER)
    for sekil, p in SEKILLER.items():
        d = y['layouts'][sekil]
        assert d['status'] == 'ok', (sekil, d)
        b, g = hgs.size_grain(sekil, _duz(p), req, yasa, flow=akis).block, \
            d['grain_geometry']
        for k in ('length_mm', 'outer_diameter_mm', 'fuel_mass_residual_kg',
                  'residual_fuel_fraction', 'of_ratio_final'):
            assert g[k] == pytest.approx(b[k], rel=1e-9), (sekil, k)
        for a, c in zip(g['ports'], b['ports']):
            assert a['oxidizer_flux_initial_kg_m2_s'] == pytest.approx(
                c['oxidizer_flux_initial_kg_m2_s'], rel=1e-9)
        # yanma boyunca kesit: gerçek zaman serisi, sonu web'in kendisi
        assert d['history']['time_s'][-1] == pytest.approx(req.burn_time_s)
        for port in g['ports']:
            w = d['history']['web_mm'][port['name']]
            assert w[0] == 0.0 and w == sorted(w)
            assert w[-1] == pytest.approx(port['web_mm'], rel=1e-9)
        assert d['march']['status'] == 'ok'
        assert d['march']['mass_closure_rel'] < 1e-9
    # sayaç: biten şekil / toplam, hiçbir kayıtta tahmini kesir yok
    assert {s['total'] for s in sayac} == {len(SEKILLER) + 1}
    adet = [s['done'] for s in sayac]
    assert adet == sorted(adet) and all(isinstance(v, int) for v in adet)


@pytest.mark.parametrize('ad', list(MOTORLAR))
def test_motorun_kendi_portu_motor_yanitindan_okunur(ad, motor, portlar):
    m, p = motor(ad)['motor'], portlar(ad)[0]['motor_port']
    g = m['grain_design']
    assert p['length_mm'] == g['grain_length_mm']
    assert p['outer_diameter_mm'] == g['grain_outer_diameter_mm']
    assert p['fuel_mass_loaded_kg'] == m['fuel_mass_loaded']
    assert p['oxidizer_flux_initial_kg_m2_s'] == m['g_ox_initial']
    assert p['port_count'] == (m.get('port_count') or 1)


def test_cok_portlu_motorun_kendi_duvari_da_denetlenir(motor, portlar):
    """Motorun 4 portlu düzeni 0 mm artık et bırakıyor: öbür sütunlarla aynı
    modelden hüküm alır, ama boyu ve çapı motor yanıtınındır."""
    o = portlar('dort_port')[0]['motor_port']['same_model']
    assert o['status'] == 'ok' and o['shape'] == 'circular_ring'
    assert o['web_verdict'] == 'fails_at_bound'
    req, yasa = hgs.requirement_from_motor(
        motor('dort_port'), of_basis='initial', residual_web_m=0.0)
    b = hgs.size_grain('circular_ring', dict(count=4, center_port_ratio=0),
                       req, yasa).block
    assert o['unsupported_fuel_at_burnout_kg'] == pytest.approx(
        b['unsupported_fuel_at_burnout_kg'], rel=1e-9)
    tek = portlar('htpb')[0]['motor_port']['same_model']
    assert tek['shape'] == 'single_circular'
    assert (tek['web_status'], tek['web_safety_factor']) == (
        'not_applicable', None)


@pytest.mark.parametrize('ad', ['htpb', 'parafin'])
def test_tek_daire_motorun_kendi_boyunu_verir(ad, motor):
    """Aynı kural (O/F t = 0'da) ve aynı artık duvar: iki yol aynı tane."""
    m = motor(ad)['motor']['grain_design']
    req, yasa = hgs.requirement_from_motor(
        motor(ad), of_basis='initial',
        residual_web_m=1e-3 * m['residual_web_mm'])
    b = hgs.size_grain('single_circular', {}, req, yasa).block
    assert b['length_mm'] == pytest.approx(m['grain_length_mm'], rel=1e-3)
    assert b['outer_diameter_mm'] == pytest.approx(
        m['grain_outer_diameter_mm'], rel=1e-3)


def test_itki_duzgunlugu_motorun_c_starini_kullanir(motor, portlar):
    y = portlar('htpb')[0]
    assert y['c_star_status'] == 'ok'
    c, durum = uc.c_star_function(motor('htpb'), 'htpb', 'n2o')
    m = motor('htpb')['motor']
    assert durum == 'ok'
    assert c(float(m['of_ratio'])) == pytest.approx(
        m['c_star_theoretical'], rel=1e-9)
    # motorun c*'ı yeniden üretilemiyorsa sessizce kullanılmaz
    bozuk = copy.deepcopy(motor('htpb'))
    bozuk['motor']['c_star_theoretical'] *= 1.05
    assert uc.c_star_function(bozuk, 'htpb', 'n2o') == (
        None, 'motor_c_star_not_reproduced')


def test_artik_duvar_girilmezse_cok_port_hesaplanmaz(istemci, motor):
    kod, y, _s, _b = _kos(istemci, 'ports', motor('htpb'), dict(
        shapes=SEKILLER, residual_web_mm=None))
    assert kod == 200 and y['layouts']['single_circular']['status'] == 'ok'
    for sekil in hgs.SHAPES_WITH_INTERNAL_WEBS:
        assert y['layouts'][sekil]['status'] == 'rejected'
        assert y['layouts'][sekil]['code'] == 'residual_web_required'
        assert 'grain_geometry' not in y['layouts'][sekil]


def test_kurulamayan_sekil_otekileri_durdurmaz(istemci, motor):
    kod, y, _s, _b = _kos(istemci, 'ports', motor('parafin'), dict(
        shapes=dict(SEKILLER, wagon_wheel=dict(
            count=12, center_port_ratio=1.0, fillet_radius_mm=50)),
        residual_web_mm=2.0))
    assert kod == 200
    assert y['layouts']['wagon_wheel']['status'] == 'rejected'
    assert y['layouts']['wagon_wheel']['code'] not in ('', None)
    assert y['layouts']['double_d']['status'] == 'ok'


# ---------------------------------------------------------------------------
# Artık duvar
# ---------------------------------------------------------------------------
def _web(istemci, yanit, artik, **ek):
    return _kos(istemci, 'web', yanit, dict(
        dict(shape='wagon_wheel', residual_web_mm=artik,
             required_safety_factor=1.0, **SEKILLER['wagon_wheel']), **ek))


def test_sifir_mm_duvarda_dayanim_gosterilemez(istemci, motor):
    kod, y, sayac, _b = _web(istemci, motor('htpb'), 0.0)
    w, r = y['web_structural'], y['required_residual_web_mm']
    assert kod == 200 and w['status'] == 'ok'
    assert w['verdict'] == 'fails_at_bound' and w['safety_factor'] < 1.0
    # duvar yanma bitmeden sıfıra iner: hesap son ana kadar gitmez
    assert w['evaluated_until_s'] < motor('htpb')['motor'][
        'burn_time_requested_s']
    # kaynaklı aralık: üst dayanım az, alt dayanım çok kalınlık ister
    assert 0.0 < r['at_high_strength'] < r['at_low_strength']
    assert w['source'] == hws.FUEL_STRENGTH['htpb'].source
    assert w['tensile_strength_mpa'] == [0.51, 1.0]
    # toplamı bilinmeyen aramada kesir yok
    ara = [s for s in sayac if s['stage'] == 'required_web']
    assert ara and all(s['total'] is None for s in ara)
    # o kalınlık geri verilince hüküm döner; bir adım incesi tutmaz
    kalin = _web(istemci, motor('htpb'), r['at_low_strength'])[1]
    assert kalin['web_structural']['verdict'] == 'ok_at_bound'
    assert kalin['web_structural']['safety_factor'] >= 1.0
    ince = _web(istemci, motor('htpb'), round(
        r['at_low_strength'] - uc.WEB_STEP_MM, 3))[1]
    assert ince['web_structural']['verdict'] == 'fails_at_bound'


def test_duvar_sayilari_modulun_dogrudan_cagrisiyla_ayni(istemci, motor):
    _k, y, _s, _b = _web(istemci, motor('parafin'), 1.0,
                         axial_acceleration_g=5.0,
                         required_safety_factor=1.5)
    req, yasa = hgs.requirement_from_motor(
        motor('parafin'), of_basis='initial', residual_web_m=1e-3)
    p = 1e5 * motor('parafin')['motor']['chamber_pressure']
    gaz = uc.flame_gas('paraffin', 'n2o', p)
    b = hgs.size_grain('wagon_wheel', _duz(SEKILLER['wagon_wheel']), req,
                       yasa, web_load=hgs.WebLoad(
                           'paraffin', p, gaz.temperature_k,
                           gaz.molecular_weight_kg_kmol, gaz.viscosity_pa_s,
                           axial_acceleration_g=5.0, safety_factor=1.5),
                       flow=_akis(motor('parafin'))).block['web_structural']
    for k in ('safety_factor', 'safety_factor_high', 'web_thickness_mm',
              'required_web_thickness_mm', 'cross_web_pressure_kpa'):
        assert y['web_structural'][k] == pytest.approx(b[k], rel=1e-9), k
    assert y['web_structural']['acceleration_status'] == 'ok'
    # basınç düşümünü büyüten uç: viskozite alev sıcaklığında
    assert gaz.bulk_temperature_k == pytest.approx(gaz.temperature_k, abs=1.0)


def test_bilinen_basinc_farki_ust_sinirin_yerine_gecer(istemci, motor):
    y = _web(istemci, motor('htpb'), 1.0, cross_web_pressure_kpa=0.5)[1]
    w = y['web_structural']
    assert w['load_basis'] == 'supplied'
    assert w['verdict'] == 'ok_at_load'
    assert w['cross_web_pressure_kpa'] == pytest.approx(0.5)


def test_iki_bolum_ayni_duvar_emniyetini_verir(istemci, motor, portlar):
    """Port düzeni tablosu ile dayanım bölümü (boş yük alanları) tek sayı."""
    a = portlar('htpb')[0]['layouts']['wagon_wheel']['grain_geometry'][
        'web_structural']
    b = _web(istemci, motor('htpb'), 2.0)[1]['web_structural']
    assert a['status'] == b['status'] == 'ok'
    assert a['safety_factor'] == pytest.approx(b['safety_factor'], rel=1e-12)
    assert a['verdict'] == b['verdict']


def test_dayanimi_kaynaksiz_yakitta_sayi_yok(motor):
    y = copy.deepcopy(motor('htpb'))
    y['data_sources']['fuel']['key'] = 'pe'
    g = uc.run_job(uc.parse(dict(
        kind='web', motor=y, options=dict(
            shape='double_d', fillet_radius_mm=3, residual_web_mm=2.0,
            required_safety_factor=1.0))))['result']
    assert g['web_structural']['status'] == 'not_evaluated'
    assert g['web_structural']['safety_factor'] is None
    assert 'pe' in g['web_structural']['reason']
    assert g['required_residual_web_mm'] is None


def test_yanma_gazi_hesaplanamayan_cift_adli_ret(motor):
    y = copy.deepcopy(motor('htpb'))
    y['data_sources']['fuel']['key'] = 'custom'
    for tur, ek in (('ports', dict(shapes=SEKILLER)), ('web', dict(
            shape='double_d', fillet_radius_mm=3, residual_web_mm=2.0,
            required_safety_factor=1.0))):
        r = uc.run_job(uc.parse(dict(kind=tur, motor=y, options=ek)))
        assert r['http_status'] == 422
        assert r['result']['code'] == 'propellant_not_supported'


def test_tek_portta_duvar_hukmu_uygulanmaz(motor):
    g = uc.run_job(uc.parse(dict(
        kind='web', motor=motor('htpb'), options=dict(
            shape='single_circular', required_safety_factor=1.0))))['result']
    assert g['web_structural']['status'] == 'not_applicable'
    assert g['required_residual_web_mm'] is None


# ---------------------------------------------------------------------------
# İmalat ve maliyet
# ---------------------------------------------------------------------------
@pytest.fixture(scope='module')
def imalat(istemci, motor):
    kod, y, sayac, _b = _kos(istemci, 'manufacturing', motor('htpb'), {})
    assert kod == 200, y
    return y, sayac


@pytest.fixture(scope='module')
def dolu(istemci, motor):
    kod, y, _s, _b = _kos(istemci, 'manufacturing', motor('htpb'),
                          dict(rates=ELLE))
    assert kod == 200, y
    return y


def test_kaynaksiz_saatler_bos_gelir_ve_toplam_yazilmaz(imalat):
    y, sayac = imalat
    c = y['cost_analysis']
    eksik = {e['rate'] for e in c['not_priced']['missing_rates']}
    assert eksik == set(ELLE)
    assert eksik == {k for k in mr.RATES if mr.rate(k)['value'] is None}
    assert c['cost_per_flight']['recurring_cost_usd'] is None
    assert c['manufacturing_costs_usd']['total_manufacturing'] is None
    assert y['manufacturing_analysis']['totals']['hours'] is None
    assert c['cost_per_flight']['priced_subtotal_usd'] > 0
    assert [(s['done'], s['total']) for s in sayac][-1] == (2, 2)


def test_imalat_modulun_dogrudan_cagrisiyla_ayni(imalat, motor):
    m = motor('htpb')
    b = hc.analyze_hybrid(m['motor'], m['injector'])
    assert json.loads(json.dumps(b['cost_analysis'])) == \
        imalat[0]['cost_analysis']


def test_kullanicinin_degerleriyle_toplam_cikar(imalat, dolu):
    c, ilk = dolu['cost_analysis'], imalat[0]['cost_analysis']
    assert c['complete'] and not c['not_priced']['missing_rates']
    toplam = c['cost_per_flight']['recurring_cost_usd']
    # elle: satırların toplamı (iki ayrı toplama yolu)
    satir = sum(s['total_usd'] for s in c['parts'] + c['shop_work'])
    assert toplam == pytest.approx(satir, abs=0.01 * len(c['parts'] +
                                                         c['shop_work']))
    kova = c['manufacturing_costs_usd']['total_manufacturing'] + \
        c['material_costs_usd']['total_materials']
    assert toplam == pytest.approx(kova, abs=0.02)
    assert toplam > ilk['cost_per_flight']['priced_subtotal_usd']
    # kullanıcının değeri kaynaklı satır gibi görünmez
    benim = {r['name']: r for r in c['rates'] if r['origin'] == 'user'}
    assert set(benim) == set(ELLE)
    assert all(r['source'] == 'user input' for r in benim.values())
    assert c['user_rates'] == ELLE


def test_her_kaynaksiz_satir_dogru_birimle_bir_kez_sayilir(dolu, imalat):
    """Boş satırlar hiç sınanmamıştı: yakıt partisi iki kez sayılıyor, dikişin
    kg'ı saat sanılıyor, fırın ücreti sıfır saatle çarpılıyordu."""
    parca = {p['id']: p for p in dolu['cost_analysis']['parts']}
    bos = {p['id']: p for p in imalat[0]['cost_analysis']['parts']}
    iscilik = mr.rate('labor_usd_per_hour')['value']
    h07 = parca['H07']['work_usd']
    assert h07['propellant_mixing'] == pytest.approx(
        ELLE['fuel_batch_h'] * iscilik, abs=0.01)
    assert h07.get('casting', 0.0) == 0.0            # uç kesme partinin içinde
    assert h07['curing'] == pytest.approx(
        ELLE['fuel_cure_dwell_h'] * ELLE['cure_equipment_usd_per_hour'],
        abs=0.01)
    fark = parca['H05']['work_usd']['welding'] - \
        bos['H05']['work_usd'].get('welding', 0.0)
    kaynakci = mr.rate('manual_shop_usd_per_hour')['value']
    saat = ELLE['weld_volume_not_published'] / (
        mr.rate('tig_deposit_kg_per_h')['value']
        * mr.rate('tig_duty_cycle')['value'])
    dikis = [o for p in dolu['manufacturing_analysis']['parts']
             if p['id'] == 'H05' for o in p['operations']
             if o['process'] == 'weld_not_sized']
    assert dikis and fark == pytest.approx(
        len(dikis) * saat * kaynakci, abs=0.02)
    muayene = [s for s in dolu['cost_analysis']['shop_work']
               if s['id'] == 'motor:dimensional_inspection']
    assert muayene[0]['total_usd'] == pytest.approx(
        ELLE['inspection_h'] * iscilik, abs=0.01)


def test_kullanicinin_degeri_banda_girmez(motor):
    m = motor('htpb')
    b = hc.analyze_hybrid(m['motor'], m['injector'], rates=dict(
        ELLE, lathe_usd_per_hour=95.0))['cost_analysis']
    bant = b['cost_per_flight']['band_usd']
    assert bant['low'] < bant['nominal'] < bant['high']
    assert not {d['rate'] for d in bant['drivers']} & (
        set(ELLE) | {'lathe_usd_per_hour'})
    r = {q['name']: q for q in b['rates']}['lathe_usd_per_hour']
    assert (r['value'], r['origin'], r['table_value']) == (95.0, 'user', 80.0)


# ---------------------------------------------------------------------------
# Kapı: bozuk girdi süreç açmadan döner
# ---------------------------------------------------------------------------
def _ret(istemci, monkeypatch, **g):
    monkeypatch.setattr(uc, 'ProcessJob', lambda *a, **k: pytest.fail(
        'bozuk girdiyle süreç açıldı'))
    r = istemci.post(uc.PREFIX, json=g)
    return r.status_code, r.get_json().get('error')


def test_bozuk_girdi_adli_ret_alir(istemci, motor, monkeypatch):
    m = motor('htpb')
    duz = dict(shape='double_d', fillet_radius_mm=3, residual_web_mm=1.0,
               required_safety_factor=1.0)
    eksik = copy.deepcopy(m)
    del eksik['data_sources']['fuel']['regression']
    beklenen = [
        (dict(kind='baska', motor=m), 400, 'unknown_kind'),
        (dict(kind='ports'), 400, 'motor_result_missing'),
        (dict(kind='ports', motor=m, options=[1]), 400, 'invalid_options'),
        (dict(kind='ports', motor=m, options={}), 422, 'option_missing'),
        (dict(kind='ports', motor=m, options=dict(shapes={'kare': {}})), 422,
         'shape_unknown'),
        (dict(kind='ports', motor=eksik, options=dict(shapes=SEKILLER)), 422,
         'motor_field_missing'),
        (dict(kind='web', motor=m, options=dict(duz, residual_web_mm=None)),
         422, 'residual_web_required'),
        (dict(kind='web', motor=m, options=dict(duz, residual_web_mm=-1)),
         422, 'option_out_of_range'),
        (dict(kind='web', motor=m, options=dict(duz, fillet_radius_mm='3')),
         422, 'option_invalid'),
        (dict(kind='web', motor=m, options=dict(duz, of_basis='x')), 422,
         'option_invalid'),
        (dict(kind='step', motor=m, options=dict(
            shape='circular_ring', count=2.5, center_port_ratio=0,
            residual_web_mm=1)), 422, 'option_invalid'),
        (dict(kind='manufacturing', motor=m, options=dict(
            rates={'olmayan': 1.0})), 422, 'rate_unknown'),
        (dict(kind='manufacturing', motor=m, options=dict(
            rates={'fuel_batch_h': 0})), 422, 'rate_not_positive'),
        (dict(kind='manufacturing', motor=m, options=dict(
            rates={'paraffin_shrinkage': 0.1})), 422,
         'rate_not_used_in_cost'),
        (dict(kind='ports', motor=m, options=dict(shapes=SEKILLER),
              source_identity={'schema': 'hrma-identity/1'}), 400,
         'invalid_source_identity'),
    ]
    for govde, kod, ad in beklenen:
        assert _ret(istemci, monkeypatch, **govde) == (kod, ad), ad


def test_kati_ve_sivi_motor_reddedilir(istemci, monkeypatch):
    for ad, uc_yolu in (('solid', '/calculate_solid'),
                        ('liquid', '/calculate_liquid')):
        g = json.loads((Path(__file__).parent / f'ui/veri/govde_{ad}.json')
                       .read_text('utf-8'))
        y = istemci.post(uc_yolu, json=g).get_json()
        y = y if isinstance(y.get('motor'), dict) else {'motor': y}
        kod, neden = _ret(istemci, monkeypatch, kind='ports', motor=y,
                          options=dict(shapes=SEKILLER))
        assert kod == 422 and neden == 'motor_field_missing'
        assert _ret(istemci, monkeypatch, kind='manufacturing',
                    motor=y)[1] == 'not_a_hybrid_motor'


# ---------------------------------------------------------------------------
# İptal
# ---------------------------------------------------------------------------
def test_iptal_sureci_iki_saniyede_oldurur(istemci, motor):
    b = _baslat(istemci, 'manufacturing', motor('htpb'), {}).get_json()
    pid = uc._find(b['job_id']).process.pid
    time.sleep(0.4)
    t = time.monotonic()
    assert istemci.post(b['cancel_url'], json={}).get_json()[
        'cancel_requested']
    while istemci.get(b['poll_url']).get_json()['state'] == 'running':
        assert time.monotonic() - t < 2.0
        time.sleep(0.02)
    assert istemci.get(b['poll_url']).get_json()['state'] == 'cancelled'
    with pytest.raises(OSError):
        os.kill(pid, 0)
    r = istemci.get(b['result_url'])
    assert (r.status_code, r.get_json()['error']) == (
        409, 'analysis_job_cancelled')


def test_bilinmeyen_is_ve_dosyasiz_is(istemci):
    assert istemci.get(uc.PREFIX + '/yok').status_code == 404
    assert istemci.get(uc.PREFIX + '/yok/file').status_code == 404
    assert istemci.post(uc.PREFIX + '/yok/cancel',
                        json={}).status_code == 404


def test_yetenekler_kaynaksiz_satiri_bos_verir(istemci):
    y = istemci.get(uc.PREFIX + '/capabilities').get_json()
    satir = {r['name']: r for r in y['rates']}
    assert all(satir[k]['value'] is None and satir[k]['note'] for k in ELLE)
    assert y['fuel_strength']['htpb']['tensile_mpa'] == [0.51, 1.0]
    assert set(y['shapes']) == set(SEKILLER)
    assert all(math.isfinite(v) for b in y['limits'].values() for v in b)
