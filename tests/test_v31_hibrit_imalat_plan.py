"""ÖH V310 HİBRİT-İMALAT — parça listesinden imalat planı.

Ölçütler: ``docs/scofield/raw/OH/V310/hibrit-imalat/kabul_olcutleri.md``
(koddan önce). Beklenti kapalı formülden ya da montaj modülünden gelir;
planın kendi çıktısı beklenti olarak yazılmaz. Motor: ürünün FORM yolundaki
örnek hibrit projesi (``test_v308_tam_motor_montaj`` ile aynı kaynak).
"""

import ast
import copy
import functools
import math
import pathlib

import pytest

from hrma.analysis import hybrid_manufacturing as hm
from hrma.data import manufacturing_rates as mr
from hrma.export import assembly_bom, assembly_full, assembly_mass
from hrma.export import assembly_model as am

KOK = pathlib.Path(__file__).resolve().parents[1]


@functools.lru_cache(maxsize=1)
def ornek_motor():
    """(motor bloğu, tam plan) — iki test dosyası paylaşır (~15 s)."""
    from tests.test_cad_plan_v2 import _Yanitlar
    y = _Yanitlar()['hybrid']
    return y['motor'], assembly_full.size_full_motor(
        y['motor'], 'hybrid', injector=y.get('injector'))


def olcekle(d, k, mm=False):
    """Kaydın bütün mm alanlarını ``k`` ile çarpar (geometrik ölçek)."""
    if isinstance(d, dict):
        return {a: v if a in ('source', 'checks') or a.endswith('_deg')
                else olcekle(v, k, mm or a.endswith('_mm'))
                for a, v in d.items()}
    if isinstance(d, (list, tuple)):
        return [olcekle(v, k, mm) for v in d]
    if mm and isinstance(d, (int, float)) and not isinstance(d, bool):
        return d * k
    return d


def contasiz(plan):
    """Conta kesiti standarttır, motorla ölçeklenmez: ölçek sınamasında yok."""
    return dict(plan, parts=[p for p in plan['parts']
                             if p.get('class') != 'seal'])


@pytest.fixture(scope='module')
def motor():
    govde, plan = ornek_motor()
    tk = hm.take_off(plan, govde)
    return {'govde': govde, 'plan': plan, 'tk': tk,
            'blok': hm.manufacturing_analysis(tk)}


# --- K1, K2: kütle ve parça kümesi --------------------------------------
def test_parca_kutleleri_liste_ile_ayni(motor):
    modeller = am.build_models(motor['plan'])
    kutle = assembly_mass.mass_properties(modeller, 'hybrid', motor['govde'])
    liste = assembly_bom.bill_of_materials(modeller, kutle)
    bek = math.fsum(s['total_mass_kg'] for s in liste['rows']
                    if s['total_mass_kg'] is not None)
    assert motor['blok']['totals']['part_mass_kg'] == pytest.approx(
        bek, rel=1e-9)
    assert motor['blok']['totals']['solid_count'] == liste['solid_count']
    assert [p['id'] for p in motor['blok']['parts']] == list(modeller)
    assert motor['blok']['totals']['mass_missing_for'] == [
        m.id for m in modeller.values() if m.is_seal]


# --- K3, K4: ham malzeme parçayı kapsar, hacim kapanır ------------------
def test_ham_malzeme_her_olcude_kapsar(motor):
    for p in motor['blok']['parts']:
        s, e = p['stock'], p['envelope_mm']
        assert p['status'] != 'rejected', (p['id'], p['reason'])
        if s['kind'] in ('purchased', 'filler_rod'):
            continue
        assert s['od_mm'] >= e['od_mm'], p['id']
        assert s['id_mm'] is None or s['id_mm'] <= e['id_mm'], p['id']
        assert s['length_mm'] >= e['length_mm'], p['id']
        assert s['mass_kg'] >= p['mass_kg'], p['id']
        if s['kind'] in ('round_bar', 'plate', 'pipe', 'wrapped_billet'):
            assert s['od_mm'] - e['od_mm'] >= \
                mr.CLEANUP_ON_DIAMETER_MM - 1e-9, p['id']


def test_kaldirilan_hacim_kapanir(motor):
    say = 0
    for p in motor['blok']['parts']:
        s = p['stock']
        if 'purchased_volume_mm3' not in s:
            continue
        say += 1
        assert all(o['removed_volume_mm3'] >= 0.0 for o in p['operations'])
        assert p['removed_volume_mm3'] == pytest.approx(
            s['purchased_volume_mm3'] * p['quantity'] - p['volume_mm3'],
            rel=1e-9), p['id']
    assert say >= 15


def test_torna_kabasi_bagimsiz_hacimle_ayni(motor):
    """Flanş halkası: kaba tornanın payı elle, kapalı formülden."""
    p = next(p for p in motor['blok']['parts'] if p['id'] == 'H01-fwd')
    s, e = p['stock'], p['envelope_mm']
    halka = math.pi / 4 * (s['od_mm'] ** 2 - s['id_mm'] ** 2) * s['length_mm']
    bitmis = math.pi / 4 * (e['od_mm'] ** 2 - e['id_mm'] ** 2) \
        * e['length_mm']
    kaba = next(o for o in p['operations'] if o['process'] == 'turn_rough')
    assert kaba['removed_volume_mm3'] == pytest.approx(halka - bitmis,
                                                       rel=1e-9)


@pytest.mark.parametrize('od,idi,L', [
    (20.0, 0.0, 30.0), (114.18, 103.23, 745.3), (143.0, 65.8, 133.8),
    (218.0, 114.2, 39.0), (36.0, 21.0, 60.1), (247.0, 205.0, 400.0)])
def test_stok_secenekleri_kapsar_ve_siralidir(od, idi, L):
    sec = hm.stock_options(od, idi, L)
    assert sec, (od, idi, L)
    hac = [s['purchased_volume_mm3'] for s in sec]
    assert hac == sorted(hac)
    for s in sec:
        assert s['od_mm'] > od and s['id_mm'] <= idi and s['length_mm'] >= L


def test_stok_tablosu_disinda_secenek_yok():
    assert hm.stock_options(400.0, 0.0, 500.0) == []


def test_ince_boruya_yakin_standart_boru_onerilir(motor):
    """Örnek gövde NPS 4 Sch 40 borudan 0,1 mm sapar; satır bunu söyler."""
    p = next(p for p in motor['blok']['parts'] if p['id'] == 'H01')
    f = next(f for f in p['flags'] if f['code'] == 'standard_pipe_close')
    assert abs(f['od_change_mm']) < mr.CLEANUP_ON_DIAMETER_MM
    assert f['saved_stock_kg'] > 0.0


# --- Süre modelleri: elle hesap -----------------------------------------
def test_matkap_suresi_elle():
    # 10 mm, 40 mm derin, 304: v 17 m/dk, f 0,15 -> n = 541,13 dev/dk
    n = 17000.0 / (math.pi * 10.0)
    assert hm.drill_minutes(10.0, 40.0, 'ss_304', hm.RateBook()) == \
        pytest.approx(40.0 / (0.15 * n), rel=1e-12)


def test_kaynak_suresi_elle(motor):
    t = next(t for t in motor['tk'].parts if t.id == 'H01-fwd-weld')
    kg = t.mass_kg
    satir, _top, _e = hm.part_hours(t, hm.RateBook())
    kay = next(o for o in satir if o['process'] == 'tig_weld')
    assert kay['run_h'] == pytest.approx(kg / (0.45359237 * 0.325), rel=1e-12)
    assert kay['setup_h'] == 0.75


def test_yumusak_malzeme_daha_hizli():
    b = hm.RateBook()
    assert hm.drill_minutes(8, 20, 'aluminum_6061', b) < \
        hm.drill_minutes(8, 20, 'ss_304', b) < \
        hm.drill_minutes(8, 20, 'titanium_6al4v', b)
    with pytest.raises(hm.RateMissing):
        hm.drill_minutes(8, 20, 'inconel_718', b)


# --- İşlem sırası, tolerans, conta ---------------------------------------
def test_flans_levhadan_cubuk_diliminden_degil(motor):
    for p in motor['blok']['parts']:
        if p['id'] in ('H01-fwd', 'H04-flange', 'H01-aft', 'H12'):
            assert p['stock']['kind'] == 'plate'
            ad = [o['process'] for o in p['operations']]
            assert ad.index('waterjet_blank') < ad.index('turn_rough') \
                < ad.index('drill_holes')


def test_oluk_toleransi_conta_modulunden(motor):
    """H13-3'ün dar toleransı genel SP-125 payıyla ezilmez."""
    p = next(p for p in motor['blok']['parts'] if p['id'] == 'H10')
    o = next(x for x in p['tolerance']['special']
             if x['feature'] == 'seal groove H13-3')
    assert o['tolerance_mm'] == motor['plan']['checks']['H13-3'][
        'groove_depth_tolerance_mm']
    assert p['surface']['sealing_face_rms_uin'] == 64


def test_oring_olcusu_en_yakin_as568():
    ad, serbest, uzama = hm.oring_size(0.103 * 25.4, 126.0)
    assert ad == 'AS568-159' and serbest == pytest.approx(4.987 * 25.4)
    assert uzama == pytest.approx(100 * (126.0 / (4.987 * 25.4) - 1))
    with pytest.raises(hm.PlanError):
        hm.oring_size(4.2, 126.0)


def test_montaj_sirasi_dizilimden(motor):
    a = motor['blok']['assembly_process']['steps']
    assert [s['step'] for s in a] == [
        s['step'] for s in motor['tk'].sequence['steps']]
    assert {i for s in a for i in s['parts']} == set(motor['tk'].models)
    civata = next(p for p in motor['blok']['shop_work']
                  if p['id'] == 'motor:bolt_tightening')
    assert civata['operations'][0]['detail']['bolts'] == sum(
        m.count for m in motor['tk'].models.values()
        if m.family == 'hex_bolt')


# --- K12: yakıt tarifleri -------------------------------------------------
def _yakitli(plan, key):
    p = copy.deepcopy(plan)
    for r in p['parts']:
        if r['class'] == 'propellant':
            r['material']['key'] = key
    return p


@pytest.mark.parametrize('key,yontem', [
    ('htpb', 'cast_and_cure'), ('paraffin', 'centrifugal'),
    ('abs', 'printed'), ('pla', 'printed'), ('pe', 'machined_from_rod'),
    ('pmma', 'machined_from_rod')])
def test_her_yakitin_tarifi(motor, key, yontem):
    from hrma.data.propellant_database import HYBRID_FUEL_DENSITY_KG_M3
    assert set(hm.FUEL_ROUTES) == set(HYBRID_FUEL_DENSITY_KG_M3)
    govde = {k: v for k, v in motor['govde'].items() if k != 'fuel_density'}
    tk = hm.take_off(_yakitli(motor['plan'], key), govde)
    r = hm.manufacturing_analysis(tk)['propellant_manufacturing']
    tane = next(m for m in tk.models.values() if m.cls == 'propellant')
    port = 2 * tane.section.bounds[1]
    assert r['method'] == yontem
    assert r['ports'][0]['core_diameter_mm'] == pytest.approx(port)
    takim = [t.name for t in tk.tooling]
    if key == 'htpb':
        assert takim == ['fuel mould tube', 'port core 1']
        cekirdek = tk.tooling[1]
        assert cekirdek.envelope['od_mm'] == pytest.approx(port)
        assert cekirdek.stock['od_mm'] > port
    elif key == 'paraffin':
        assert takim == ['fuel mould tube']
        # Büzülen döküm bitmiş çapa iner: kalıp bitmiş çaptan BÜYÜK.
        od = 2 * tane.section.bounds[3]
        assert r['mould_bore_mm'] ** 3 * (1 - 0.133) == pytest.approx(
            od ** 3, rel=1e-12)
        w = r['spin_rpm'] * math.pi / 30
        assert w * w * port / 2000 == pytest.approx(
            (600 * math.pi / 30) ** 2 * 0.0254, rel=1e-12)
    else:
        assert takim == []


def test_cok_portlu_ve_yildiz_port_cekirdekleri():
    """Çekirdek çapı portun çevrel çapıdır; dairesel olmayan port ayrılır."""
    from types import SimpleNamespace
    from shapely.geometry import Point, Polygon
    r = [10.0 if i % 2 else 5.0 for i in range(10)]
    yildiz = Polygon([(30 + a * math.cos(math.pi * i / 5),
                       a * math.sin(math.pi * i / 5))
                      for i, a in enumerate(r)])
    kesit = Point(0, 0).buffer(60, 64).difference(
        Point(-30, 0).buffer(8, 64)).difference(yildiz)
    c = sorted(hm.port_cores(SimpleNamespace(yz_section=kesit)))
    assert [x[1] for x in c] == [True, False]
    assert [x[0] for x in c] == pytest.approx([16.0, 20.0], rel=1e-6)


def test_bilinmeyen_yakit_adli_ret(motor):
    tk = hm.take_off(_yakitli(motor['plan'], 'balmumu'),
                     dict(motor['govde'], fuel_density=950.0))
    b = hm.manufacturing_analysis(tk)
    t = next(p for p in b['parts'] if p['id'] == 'H07')
    assert (t['status'], t['reason_code']) == ('rejected',
                                               'fuel_route_unknown')
    assert b['totals']['hours'] is None and not b['complete']


# --- K13: oksitleyici temizliği -------------------------------------------
def test_temizlik_yalniz_plakanin_onundeki_parcalarda(motor):
    islak = set(motor['blok']['oxidizer_cleaning']['parts'])
    assert {'H03', 'H04', 'H05', 'H13-1'} <= islak
    # Plakanın sıcak yüzü: plaka 3 mm değil, desenden boyutlanan ettir (V310).
    yuz = motor['tk'].models['H03'].x_range[1]
    for m in motor['tk'].models.values():
        if m.cls == 'fastener' or m.x_range[1] > yuz + 1e-6:
            assert m.id not in islak, m.id
    assert motor['blok']['oxidizer_cleaning']['residue_limit_mg_m2'] == 500.0


# --- K14: açık kararlar ---------------------------------------------------
def test_acik_kararlar_satirda_isaretli(motor):
    kod = {p['id']: {f['code'] for f in p['flags']}
           for p in motor['blok']['parts']}
    # V310 (CV-H9b2): plaka desenden boyutlanır, dayanım bayrağı kalkar.
    assert 'strength_not_met' not in kod['H03']
    assert 'strength_not_met' in kod['H11-1']
    for i in ('H01-fwd', 'H04-flange', 'H01-aft', 'H12'):
        assert 'flange_set_heavier_than_case' in kod[i]
    boru = next(p for p in motor['blok']['parts'] if p['id'] == 'H01')
    et = (boru['envelope_mm']['od_mm'] - boru['envelope_mm']['id_mm']) / 2
    # İşaret, borunun işlenmiş deliğini çeken dikiş içindir. 3.1.0'da
    # (5143ff9d2) çizilmeye başlayan kubbe flanşı kordonu boruya değil
    # kubbeye dikilir; kubbede geçme deliği yoktur, işaret taşımaz.
    dikis = {r['id']: r for r in motor['plan']['parts']
             if r['geometry']['kind'] == 'weld_bead'}
    boruda = {i for i, r in dikis.items() if 'H01' in r['geometry']['between']}
    assert boruda == {'H01-fwd-weld', 'H01-aft-weld'}
    assert set(dikis) - boruda == {'H04-flange-weld'}
    for i, r in dikis.items():
        assert ('weld_leg_thicker_than_wall' in kod[i]) == (
            i in boruda and r['dims']['leg_mm']['value'] > et), i
    # 3.1.0 (23 Ara 2026): H15 örnek motorda artık sığıyor; eksik parça yok.
    assert motor['blok']['missing_parts'] == []
    assert 'H15' in kod
    s = motor['blok']['proof_test']
    assert 'H03' not in s['blocked_by']
    for j in s['joints']:
        assert j['proof_pressure_bar'] == pytest.approx(
            1.5 * j['design_pressure_bar'])


# --- K10: bozuk girdi -----------------------------------------------------
def _boz(plan, pid, fn):
    p = copy.deepcopy(plan)
    fn(next(r for r in p['parts'] if r['id'] == pid))
    return p


@pytest.mark.parametrize('pid,fn,kod', [
    ('H10', lambda r: r.update(material=None), 'density_missing'),
    ('H10', lambda r: r['material'].update(key='unobtainium'),
     'density_missing'),
    ('H10', lambda r: r['material'].update(key='graphite') or r.update(
        role='case'), None),
    ('H01', lambda r: r['geometry'].update(profile_rz_mm=[
        [x, y * 5] for x, y in r['geometry']['profile_rz_mm']]),
     'stock_not_found'),
])
def test_bozuk_parca_adli_neden(motor, pid, fn, kod):
    plan = contasiz(_boz(motor['plan'], pid, fn))
    b = hm.manufacturing_analysis(hm.take_off(plan, motor['govde']))
    p = next(p for p in b['parts'] if p['id'] == pid)
    if kod is None:
        assert p['route'] == 'turned_from_graphite_rod'
        return
    assert (p['status'], p['reason_code'], p['hours']) == (
        'rejected', kod, None)
    assert b['totals']['hours'] is None and not b['complete']
    assert any(w['code'] == kod for w in b['warnings'])


def test_geometrisi_okunamayan_parca_dusmez_adiyla_yazilir(motor):
    plan = _boz(contasiz(motor['plan']), 'H12', lambda r: r['geometry'].update(
        profile_rz_mm=[[0, 0], [1, float('nan')]]))
    b = hm.manufacturing_analysis(hm.take_off(plan, motor['govde']))
    assert [(r['id'], bool(r['code'])) for r in b['rejected_parts']] == [
        ('H12', True)]
    assert any(w['code'] == 'part_record_rejected' and 'H12' in w['fallback']
               for w in b['warnings'])
    assert not b['complete'] and b['totals']['hours'] is None


@pytest.mark.parametrize('plan,kod', [
    (None, 'part_list_missing'), ({}, 'part_list_missing'),
    ({'parts': []}, 'part_list_missing'),
    ({'parts': [{'id': 'X'}], 'motor_type': 'solid'},
     'motor_type_not_hybrid')])
def test_plansiz_adli_ret(plan, kod):
    with pytest.raises(hm.PlanError) as e:
        hm.take_off(plan, {})
    assert e.value.code == kod


# --- K5: sayıların yeri ---------------------------------------------------
def test_her_satir_kunyeli():
    for ad, r in mr.RATES.items():
        assert {'unit', 'source', 'date', 'confidence'} <= set(r), ad
        assert r['unit'] and r['source'] and r['date'], ad
        c = mr.rate(ad)
        if c['value'] is None:
            assert c['confidence'] is None and c['note'], ad
        else:
            assert c['confidence'] in mr.CONFIDENCE_BANDS, ad
            assert 0.0 < c['low'] <= c['value'] <= c['high'], ad


def test_modullerde_fiyat_ve_hiz_sabiti_yok():
    """İki hesap modülünde modül düzeyi sayı sabiti yoktur; sayı değişmezleri
    yalnız birim çevirme ve geometri katsayılarıdır."""
    izinli = {0, 0.0, 1, 1.0, 2, 2.0, 3, 3.0, 4.0, 8, 60.0, 100.0, 1000.0,
              2000.0, 3600.0, 30.0, 4, 9, 1e-6, 1e-9, 0.05, 0.01}
    for ad in ('hybrid_manufacturing', 'hybrid_cost'):
        agac = ast.parse((KOK / f'hrma/analysis/{ad}.py').read_text('utf-8'))
        for d in ast.walk(agac):
            if isinstance(d, ast.Constant) and type(d.value) in (int, float):
                assert d.value in izinli, (ad, d.lineno, d.value)
        for d in agac.body:
            if isinstance(d, ast.Assign):
                assert not isinstance(d.value, ast.Constant) or \
                    isinstance(d.value.value, str), (ad, d.lineno)


# --- K16 ------------------------------------------------------------------
def test_jsona_girer_ve_tekrarlanir(motor):
    from hrma.export.motor_assembly import canonical_json
    a = canonical_json(motor['blok'])
    b = canonical_json(hm.manufacturing_analysis(
        hm.take_off(motor['plan'], motor['govde'])))
    assert a == b
