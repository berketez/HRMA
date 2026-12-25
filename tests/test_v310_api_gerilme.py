"""3B gerilme ve titreşim iş uçları (kulvar A6).

Ölçütler: docs/scofield/raw/OH/V310/ekran-gerilme/OLCUT.md (S1–S6, I1–I6,
H1–H5). Motorlar gerçek hesap uçlarından gelir; hiçbir gerilme sayısı elle
yazılmaz: beklenen değer çözücü modülünün aynı vakada doğrudan çağrılmasıdır.
"""
import dataclasses
import json
import math
import os
import re
import time
import zipfile
from pathlib import Path

import numpy as np
import pytest

from hrma import api_gerilme as ag
from hrma.app import app
from hrma.utils import result_identity as ri

KOK = Path(__file__).resolve().parents[1]
UC = {'solid': '/calculate_solid', 'liquid': '/calculate_liquid',
      'hybrid': '/calculate'}
SABIR_S = 600
#: Dosyadaki katı motorun arka kapağı cıvatalıdır (flanş vakası onu ister).
#: 24 Ara 2026'dan beri hafif olan seçilir; örnek katıda o segmandır ve ayrı
#: motor olarak sınanır: ``solid_segman``.
EK_ISTEK = {'solid': {'aft_closure_joint': 'bolted'}}
TUR = {'solid_segman': 'solid'}
KULAK = {'gimbal_angle_deg': 6, 'lug_material': 'inconel_718',
         'safety_target': 2.5}
gmshli = pytest.mark.skipif(ag._no_cad_mesh() is not None,
                            reason='build123d ya da gmsh yüklü değil')


@pytest.fixture(scope='module')
def istemci(tmp_path_factory):
    eski = os.environ.get('HRMA_PROJECTS_DIR')
    os.environ['HRMA_PROJECTS_DIR'] = str(tmp_path_factory.mktemp('proje'))
    yield app.test_client()
    os.environ.pop('HRMA_PROJECTS_DIR')
    if eski is not None:
        os.environ['HRMA_PROJECTS_DIR'] = eski


@pytest.fixture(scope='module')
def motor(istemci):
    bellek = {}

    def al(tur):
        if tur not in bellek:
            asil = TUR.get(tur, tur)
            y = json.loads((KOK / f'tests/ui/veri/govde_{asil}.json')
                           .read_text())
            c = istemci.post(UC[asil], json=dict(y.get('payload', y),
                                                 **EK_ISTEK.get(tur, {})))
            assert c.status_code == 200, c.get_data(as_text=True)[:400]
            bellek[tur] = c.get_json()
        return bellek[tur]
    return al


def govde(motor, tur, parca, duzey='coarse', girdi=None, **ek):
    return dict({'part': parca, 'level': duzey,
                 'motor_type': TUR.get(tur, tur),
                 'results': motor(tur), 'inputs': girdi or {}}, **ek)


def bekle(istemci, a, sure=SABIR_S):
    son, satir = time.monotonic() + sure, []
    while time.monotonic() < son:
        d = istemci.get(a['poll_url']).get_json()
        if d['progress'] and (not satir or d['progress'] != satir[-1]):
            satir.append(d['progress'])
        if d['state'] != 'running':
            return d, satir
        time.sleep(0.1)
    raise AssertionError(f'iş {sure} s içinde bitmedi: {d}')


@pytest.fixture(scope='module')
def sonuc(istemci, motor):
    """(tür, parça) → (yanıt, alan baytı, ilerleme satırları); bir kez koşar."""
    bellek = {}
    girdi = {'gimbal': KULAK, 'modal': {'support': 'free'},
             'channel': {'corner_radius_mm': 0.25, 'life': 'yes',
                         'station': 'throat'}}

    def al(tur, parca):
        if (tur, parca) not in bellek:
            c = istemci.post(ag.PREFIX, json=govde(motor, tur, parca,
                                                   girdi=girdi.get(parca)))
            assert c.status_code == 202, c.get_data(as_text=True)[:600]
            a = c.get_json()
            d, satir = bekle(istemci, a)
            assert d['state'] == 'done', d
            r = istemci.get(a['result_url'])
            assert r.status_code == 200, r.get_data(as_text=True)[:600]
            bellek[tur, parca] = (r.get_json(), istemci.get(
                a['field_url']).data, satir)
        return bellek[tur, parca]
    return al


def satir(y, ad):
    return next(r for r in y['rows'] if r['id'] == ad)


# --- parçalar ve ret (I1, I5) -------------------------------------------------

def test_parca_secenekleri(istemci, motor):
    o = {t: istemci.post(ag.PREFIX + '/parts', json={
        'motor_type': t, 'results': motor(t)}).get_json() for t in UC}
    acik = {t: {k for k, v in y['parts'].items() if v['available']}
            for t, y in o.items()}
    assert all(y['stale'] == [] for y in o.values())
    assert 'channel' in acik['liquid'] and 'channel' not in acik['solid']
    assert 'plate' not in acik['solid'] and 'plate' in acik['hybrid']
    assert all({'flange', 'gimbal'} <= a for a in acik.values())
    # segmanlı katıda cıvatalı flanş yoktur: seçenek nedeniyle kapalıdır
    o['segman'] = istemci.post(ag.PREFIX + '/parts', json={
        'motor_type': 'solid', 'results': motor('solid_segman')}).get_json()
    assert o['segman']['parts']['flange']['code'] == 'retaining_ring_joint'
    # kapalı her parçanın nedeni kodludur ve iki dilde metni vardır
    m = (KOK / 'hrma/static/ui/i18n/i18n_ui_gerilme.js').read_text('utf-8')
    for y in o.values():
        for v in y['parts'].values():
            if not v['available']:
                assert m.count(f'"ui.az.g3.kapali.{v["code"]}":') == 2
            for f in v['inputs']:
                assert m.count(f'"ui.az.g3.f.{f["id"]}":') == 2


def test_bayat_motor_baslatilmaz(istemci, motor):
    eski = json.loads(json.dumps(motor('solid')))
    for k in (eski, eski.get('motor_geometry') or {}):
        k.pop('identity', None)
    c = istemci.post(ag.PREFIX, json=dict(govde(motor, 'solid', 'flange'),
                                          results=eski))
    assert c.status_code == 409
    assert c.get_json()['code'] == 'motor_without_identity'
    c = istemci.post(ag.PREFIX, json=govde(motor, 'solid', 'flange',
                                           plan_signature='0' * 16))
    assert c.status_code == 409 and c.get_json()['code'] == 'stale_plan'


def test_guncel_plan_imzasi_gecer(istemci, motor):
    p = istemci.post('/api/ui/analiz/motor-plani', json={
        'motor_type': 'solid', 'results': motor('solid')}).get_json()
    c = istemci.post(ag.PREFIX, json=govde(
        motor, 'solid', 'flange', plan_signature=p['plan_signature']))
    assert c.status_code == 202
    istemci.post(c.get_json()['cancel_url'], json={})
    bekle(istemci, c.get_json(), 20)


@pytest.mark.parametrize('g,kod,alan', [
    ({}, 'input_required', 'gimbal_angle_deg'),
    (dict(KULAK, gimbal_angle_deg=40), 'input_out_of_range',
     'gimbal_angle_deg'),
    (dict(KULAK, gimbal_angle_deg=True), 'input_out_of_range',
     'gimbal_angle_deg'),
    (dict(KULAK, lug_material='bakir'), 'input_out_of_range',
     'lug_material'),
    (dict(KULAK, x=1), 'unknown_input', 'x')])
def test_eksik_ve_gecersiz_girdi_adiyla(istemci, motor, g, kod, alan):
    c = istemci.post(ag.PREFIX, json=govde(motor, 'solid', 'gimbal', girdi=g))
    y = c.get_json()
    assert (c.status_code, y['error'], y['field']) == (422, kod, alan)


def test_govde_kapilari(istemci, motor):
    for g, kod in (({}, 'invalid_motor_type'),
                   ({'motor_type': 'solid'}, 'results_required'),
                   (dict(govde(motor, 'solid', 'x')), 'invalid_part'),
                   (govde(motor, 'solid', 'flange', 'orta'), 'invalid_level'),
                   (govde(motor, 'solid', 'plate'), 'solid_has_no_injector')):
        c = istemci.post(ag.PREFIX, json=g)
        assert (c.status_code, c.get_json()['error']) == (422, kod)
    assert istemci.get(ag.PREFIX + '/yok').status_code == 404
    assert istemci.get(ag.SAVED + '/../x/field').status_code == 404


# --- sayı: uç = çözücü modülü (S1–S5, I2) ---------------------------------------

def test_kanalli_ama_rp1_olmayan_motorda_neden_dogru(motor):
    """RP-1 marşı olmayan kanallı motorda (metan) neden 'kanal yok' değildir."""
    import copy
    r = copy.deepcopy(motor('liquid'))
    r['thermal_protection'].pop('station_march')
    assert r['cooling_channels']['n_channels'] > 0
    assert ag.part_options(r, 'liquid')['channel']['code'] ==         'channel_other_coolant'
    r.pop('cooling_channels')
    assert ag.part_options(r, 'liquid')['channel']['code'] ==         'no_cooling_channels'


def test_kanal_yoneten_istasyon_motorun_katsayisi(motor):
    """'En düşük emniyetli yer' seçilince vaka kurulur ve programın sütunu
    motor ekranındaki astar katsayısıdır (V310/T13: eski şerit formülüyle
    kıyaslandığı için her soğutmalı motorda ret veriyordu)."""
    from hrma.fea3d.cases_channel_wall import case_from_engine
    astar = ag._wall_layer(motor('liquid'), 'liner')
    _, p = case_from_engine(motor('liquid'), 2.5e-4, 'governing')
    assert p['safety_factor'] == pytest.approx(astar['safety_factor'], rel=1e-9)
    assert p['pressure_only_pa'] / 1e6 == pytest.approx(
        astar['stress_primary_mpa'], rel=1e-9)
    # boğaz daha emniyetlidir: yöneten yer en küçüktür
    _, b = case_from_engine(motor('liquid'), 2.5e-4, 'throat')
    assert b['safety_factor'] > p['safety_factor']


#: FEA3D-KANIT C2 vakasının girdileri (``docs/scofield/raw/OH/V310/
#: fea3d-kanit/olcum/kanal_C2.json``, ``case``): sıvı örneğin 22 Ara 2026'daki
#: boğaz kesiti. Örnek motor o günden beri değişti; vaka bu yüzden açık yazılır.
C2_VAKASI = dict(
    r_gas_m=0.033261982138489354, t_liner_m=1.0e-3, h_channel_m=2.0e-3,
    t_closeout_m=2.5e-3, w_channel_m=3.0e-3, n_channels=47,
    corner_radius_m=2.5e-4, p_gas_pa=2809388.1288245944,
    p_coolant_pa=7722311.086408683, T_ref_K=293.15,
    h_gas_w_m2k=2096.1998626062887, T_aw_K=3295.692819270552,
    h_coolant_w_m2k=18581.62526423904, T_coolant_K=355.1290558815576,
    yield_liner_pa=263000182.20197108, axial_force_n=0.0,
    outer_pressure_pa=0.0)


def iki_katli_halka(c, T):
    """Bağımsız kapalı çözüm: kanal ortasında astarın zar gerilmesi [Pa].

    Astar ile kabuk aynı çevre ve eksen uzamasını paylaşır; aradaki kanatlar
    yalnız eksende yük taşır. Çevrede toplam kuvvet basınçtan gelir, eksende
    sıfırdır (serbest uç). Sıcak astar uzamak ister, soğuk ve sert kabuk
    tutar: gerilme astar–kabuk sıcaklık farkıyla ve kabuğun payıyla büyür."""
    rg, rb, rt, ro = c.radii
    a, k = c.liner, c.closeout
    T_a = (T['hot_mid_channel_K'] + T['channel_floor_max_K']) / 2
    T_k = T['closeout_mean_K']
    e_a = a.alpha * (T_a - c.T_ref_K) * (1 + a.nu)
    e_k = k.alpha * (T_k - c.T_ref_K) * (1 + k.nu)
    e_kanat = a.alpha * ((T['channel_floor_max_K'] + T_k) / 2 - c.T_ref_K)
    D_a, D_k = a.E / (1 - a.nu**2), k.E / (1 - k.nu**2)
    t_a, t_k = c.t_liner_m, c.t_closeout_m
    A_a, A_k = math.pi * (rb**2 - rg**2), math.pi * (ro**2 - rt**2)
    kanal = c.n_channels * c.w_channel_m
    A_kanat = math.pi * (rt**2 - rb**2) - kanal * c.h_channel_m
    cevre, eksen = np.linalg.solve(
        [[D_a * t_a + D_k * t_k, D_a * a.nu * t_a + D_k * k.nu * t_k],
         [D_a * a.nu * A_a + D_k * k.nu * A_k,
          D_a * A_a + D_k * A_k + a.E * A_kanat]],
        [c.p_gas_pa * rg
         + c.p_coolant_pa * c.h_channel_m * kanal / (2 * math.pi * rb)
         + D_a * e_a * t_a + D_k * e_k * t_k,
         D_a * e_a * A_a + D_k * e_k * A_k + a.E * e_kanat * A_kanat])
    s1 = D_a * (cevre + a.nu * eksen - e_a)
    s2 = D_a * (eksen + a.nu * cevre - e_a)
    return math.sqrt(s1**2 - s1 * s2 + s2**2)


def test_kanal_kesiti(sonuc, motor):
    from hrma.fea3d.cases_channel_wall import (
        case_from_engine, channel_wall_mesh, solve_channel_wall)
    y, _, adim = sonuc('liquid', 'channel')
    c, p = case_from_engine(motor('liquid'), 2.5e-4)
    h, hf = ag.CHANNEL_LEVELS['coarse'][-1]
    s = solve_channel_wall(c, channel_wall_mesh(
        c, h * c.t_liner_m, hf * 2.5e-4))['summary']
    b, q = satir(y, 'pressure_strength'), satir(y, 'pressure_thermal')
    assert b['value'] == pytest.approx(s['P']['liner_scl_max_pa'] / 1e6,
                                       rel=1e-9)
    assert q['value'] == pytest.approx(s['PQ']['liner_scl_max_pa'] / 1e6,
                                       rel=1e-9)
    # S2: FEA3D-KANIT C2 vakası, ağ merdiveninin en ince basamağında 402,1 MPa
    # (kayıtta 402,145 MPa). Vaka kaydındaki girdilerle kurulur; malzeme çifti
    # aynıdır (CuCrZr astar, Inconel 718 kabuk).
    assert (c.liner.source, c.closeout.source) == (
        'materials_db:cucrzr', 'materials_db:inconel_718')
    c2 = dataclasses.replace(c, **C2_VAKASI)
    s2 = solve_channel_wall(c2, channel_wall_mesh(
        c2, h * c2.t_liner_m, hf * 2.5e-4))['summary']
    assert s2['PQ']['liner_scl_max_pa'] / 1e6 == pytest.approx(402.1,
                                                               rel=0.01)
    # İki kesitin zar gerilmesi kapalı çözümün verdiğidir; hangisinin daha
    # zorlandığı da oradan çıkar (örnek motor yeniden boyutlanınca değişir:
    # 24 Ara'da kanal 3 → 2 mm, kabuk 2 mm oldu, astar 45 K soğudu). Dokuz
    # kesitte (astar 0,8–1 mm, kabuk 2–3,5 mm, 47 ve 61 kanal) ölçülen fark
    # yüzde 0,3–2,1. Yayımlanan değer zar + eğilme, zardan küçük olamaz.
    for vaka, o in ((c, s), (c2, s2)):
        zar = o['PQ']['mid']['vm_membrane']
        assert zar == pytest.approx(iki_katli_halka(vaka, o['temperature']),
                                    rel=0.03)
        assert o['PQ']['liner_scl_max_pa'] >= zar
    # S3: program sütunu motorun yürürlükteki formülüdür (zar payı + genleşme
    # farkı). Basınç + ısıda motor en büyük gerilmeyi yayımlar; örnekte o
    # istasyon boğazdır, yani iki sayı aynı kesitindir.
    astar = ag._wall_layer(motor('liquid'), 'liner')
    assert astar['stress_primary_plus_secondary_x_mm'] == pytest.approx(
        astar['throat_station']['x_mm'])
    assert q['program_value'] == pytest.approx(
        astar['stress_primary_plus_secondary_mpa'], rel=1e-9)
    assert b['target'] == astar['safety_factor_target']
    assert b['safety_factor'] == pytest.approx(p['yield_pa'] / 1e6
                                               / b['value'], rel=1e-9)
    # K11: iki ayrı satır; istek verilmeden ömür hükmü ve genel "uygun" yok
    o = satir(y, 'cycle_life')
    assert o['verdict'] == 'not_evaluated' and o['reason'] == 'life_no_request'
    assert 0 < o['params']['low'] < o['params']['high']
    assert y['verdict'] == {'status': 'not_evaluated', 'rows': ['cycle_life']}
    assert y['equilibrium_rel_error'] <= ag.EQUILIBRIUM_LIMIT
    # I2: sayaç biten adım; toplam baştan belli, hiç geri gitmez
    n = [(a['done'], a['total']) for a in adim if a['total']]
    assert n and n == sorted(n) and {t for _, t in n} == {6}
    assert {a['stage'] for a in adim} <= {'load', 'case', 'mesh', 'solve',
                                          'life'}


def tapali_plaka(b, a, t, q, nu):
    """Bağımsız kapalı çözüm: (iç kenar teğet, dış kenar radyal eğilme).

    Çevresi ankastre, iç kenarı serbest ince halka; ortadaki tapa kendi
    basıncını iç kenara verir, her r'de kesme q·r/2:
    φ = C1·r/2 + C2/r − q·r³/(16D)."""
    c1, c2 = np.linalg.solve(
        [[a / 2, 1 / a], [(1 + nu) / 2, -(1 - nu) / b**2]],
        [a**3 / 16, (3 + nu) * b**2 / 16])
    teget = (1 + nu) * c1 / 2 + (1 - nu) * c2 / b**2 - (1 + 3 * nu) * b**2 / 16
    radyal = (1 + nu) * c1 / 2 - (1 - nu) * c2 / a**2 - (3 + nu) * a**2 / 16
    return 6 * abs(teget) * q / t**2, 6 * abs(radyal) * q / t**2


@gmshli
@pytest.mark.parametrize('t_mm, pay', ((2.0, 0.01), (4.0, 0.01), (10.0, 0.05)))
def test_tapali_halka_plaka_kapali_cozumle(t_mm, pay):
    """Deliksiz halka plaka: FEA ⟷ kapalı çözüm; tapa yükü bütünüyle girer."""
    from hrma.fea3d import cases_manifold as cm
    from hrma.fea3d.cases_channel_wall import _malzeme
    a, b, q = 54.115, 16.5, 5.05
    p = cm.PerforatedPlate('halka', a * 1e-3, t_mm * 1e-3, q * 1e6,
                           _malzeme('ss_304', None), (), 8, (), b * 1e-3)
    s = cm.solve_plate(p, cm.plate_mesh(p, 4.0e-3))['summary']
    ic, dis = tapali_plaka(b, a, t_mm, q, p.material.nu)
    assert s['bore_mb_vm_pa'] / 1e6 == pytest.approx(ic, rel=pay)
    assert s['edge_radial_bending_pa'] / 1e6 == pytest.approx(dis, rel=pay)
    # yay ikinci derece kenarla temsil edilir: alan milyonda birden iyi
    assert s['applied_force_n'] == pytest.approx(
        q * 1e6 * math.pi * (a * 1e-3)**2 * p.beta / (2 * math.pi), rel=1e-6)
    assert s['equilibrium_rel_error'] < 1e-6


def test_plaka(sonuc, motor):
    from hrma.export.assembly_full import size_full_motor
    y, _, _ = sonuc('hybrid', 'plate')
    m, enj = ag._engine(motor('hybrid'), 'hybrid')
    k = next(p for p in size_full_motor(m, 'hybrid', injector=enj)['parts']
             if p['id'] == 'H03')
    v = k['safety']['load_cases'][k['safety']['governing_case']]
    # Kenar iki yolda da dönebilir (D10): kenar momenti satırı yoktur.
    assert not [r for r in y['rows'] if r['id'] == 'plate_edge']
    a = satir(y, 'plate_bore')
    # S3: programın emniyeti çizilen plakanın kaydındaki sayı
    assert a['program_safety_factor'] == v['safety_factor']
    assert a['limit'] == v['yield_strength_MPa'] and a['target'] == v['target']
    assert a['safety_factor'] == pytest.approx(a['limit'] / a['value'])
    assert a['verdict'] == ('pass' if a['safety_factor'] >= a['target']
                            else 'warning')
    # bağımsız ayak: dış kenarı dönebilen, ortası tapalı halka plaka (kapalı
    # çözüm: M_r iki kenarda da sıfır, her r'de kesme q·r/2)
    from hrma.data.materials_db import get_material
    nu = get_material(k['material']['key'])['poisson_ratio']
    q = {f['id']: f['value'] for f in y['facts']}
    delik = min(r for _, r in k['geometry']['profile_rz_mm'])
    # Ateşleyici tapası plakaya vidalanır: delik, sepetin geçtiği en küçük
    # ISO 261 x1,5 dişidir (diş dibi çapı d - 1,0825·P, ISO 724).
    at = next(p for p in size_full_motor(m, 'hybrid', injector=enj)['parts']
              if p['id'] == 'H15')['dims']
    sepet = (at['basket_inner_diameter_mm']['value']
             + 2 * at['wall_thickness_mm']['value'])
    dis = min(d for d in (16, 18, 20, 22, 24, 27, 30, 33, 36, 39, 42)
              if d - 1.0825 * 1.5 >= sepet)
    assert delik == pytest.approx(dis / 2)
    ic = 6 * q['pressure_difference'] / 10 / q['plate_thickness'] ** 2 * (
        (3 + nu) * (q['plate_diameter'] / 2) ** 2 + (1 - nu) * delik ** 2) / 8
    # kalın plakada iç kenar ince plaka çözümünden yüksektir
    assert 1.0 < a['value'] / ic < 1.30
    # programın hükmü (delik bağ verimiyle) 3B'nin iç kenarıyla aynı mertebede:
    # ankastre 3B'de aralarında 2,7 kat vardı
    assert 0.6 < a['safety_factor'] / a['program_safety_factor'] < 1.7
    assert {v['code'] for v in y['assumptions']} >= {
        'counterbore_through', 'plug_load'}
    # S1: vaka yayımlanan ölçülerden kurulup çözücü modülü doğrudan çağrılır
    from hrma.fea3d import cases_manifold as cm
    from hrma.fea3d.cases_channel_wall import _malzeme
    halka = [h for h in k['geometry']['holes'] if h.get('ring_r_mm')
             and h.get('n', 0) > 1 and h.get('circuit') != 'bore']
    c = cm.PerforatedPlate(
        'plate', q['plate_diameter'] / 2 * 1e-3, q['plate_thickness'] * 1e-3,
        q['pressure_difference'] * 1e5, _malzeme(k['material']['key'], None),
        tuple(cm.HoleRing(int(h['n']), 1.5 * h['d_mm'] * 1e-3,
                          h['ring_r_mm'] * 1e-3) for h in halka),
        bore_radius_m=delik * 1e-3)
    h, hr, nz = ag.PLATE_LEVELS['coarse'][-1]
    b = cm.solve_plate(c, cm.plate_mesh(c, h * c.radius_m, hr, nz),
                       support='simple')['summary']
    assert a['value'] == pytest.approx(b['bore_mb_vm_pa'] / 1e6, rel=1e-9)
    assert satir(y, 'plate_ligament')['value'] == pytest.approx(
        b['ligament_max']['mb_vm_pa'] / 1e6, rel=1e-9)
    t = satir(y, 'hole_peak')                              # H3
    assert t['verdict'] == 'info'
    assert t['params']['yields'] is (t['value'] > t['limit'])


def test_kulak(sonuc, motor):
    y, _, _ = sonuc('solid', 'gimbal')
    a, t = satir(y, 'lug_net_section'), satir(y, 'hole_peak')
    q = {f['id']: f['value'] for f in y['facts']}
    net = q['pin_load'] * 1e3 / (q['lug_width'] - q['pin_diameter']) \
        / q['lug_thickness']
    assert a['program_value'] == pytest.approx(net, rel=1e-9)
    # S1: aynı kulak çözücü modülünün doğrudan çağrısıyla
    from hrma.fea3d.cases_channel_wall import _malzeme
    from hrma.fea3d.cases_gimbal import Lug, lug_mesh, solve_lug
    W = q['lug_width'] * 1e-3
    c = Lug('lug', W, q['lug_thickness'] * 1e-3, q['pin_diameter'] * 1e-3, W,
            q['pin_load'] * 1e3, KULAK['gimbal_angle_deg'],
            _malzeme(KULAK['lug_material'], None))
    h, hr, nz = ag.LUG_LEVELS['coarse'][-1]
    b = solve_lug(c, lug_mesh(c, h * W, hr, nz))['summary']
    assert t['value'] == pytest.approx(b['hole_vm_max_pa'] / 1e6, rel=1e-9)
    # yük bütünüyle net kesitten geçer: et ortalaması anma gerilmesine yakın
    assert a['value'] == pytest.approx(net, rel=0.15)
    assert t['value'] > 2 * net and t['verdict'] == 'info'
    assert y['verdict']['status'] == 'pass'
    assert {v['code'] for v in y['assumptions']} >= {
        'lug_pull', 'lug_root', 'bearing_limit_mean'}
    # pim eğilince yük iç kenara kayar (bilgi satırı): pay hesaptan gelir,
    # düzgün dağılımın (1) üstünde ve çeyreğin alabileceğinin (4) altındadır
    i = satir(y, 'lug_bearing_inner')
    assert i['verdict'] == 'info' and 1 < i['params']['times'] < 4
    assert i['value'] == pytest.approx(
        i['params']['times'] * i['program_value'], rel=1e-9)
    from hrma.analysis.gimbal_hardware import size_pin_and_lugs
    k = size_pin_and_lugs(
        pivot_reaction_N=4 * q['pin_load'] * 1e3 / 2, pin_material='inconel_718',
        lug_material='inconel_718', safety_factor=KULAK['safety_target'],
        pins_sharing_load=2, gimbal_type='cross')['lug']
    assert i['program_value'] == pytest.approx(
        q['pin_load'] * 1e3 / 2 / q['pin_diameter']
        / k['outer_thickness_mm'], rel=1e-9)


def test_flans(sonuc, motor):
    """Karta gerçek ayırıcı kuvvet verilir; kaldıracı 3B çözer (H6)."""
    from hrma.export.assembly_full import size_full_motor
    y, _, _ = sonuc('solid', 'flange')
    j = size_full_motor(motor('solid'), 'solid')['checks']['joints'][
        'aft_closure']
    a, b = satir(y, 'bolt_proof'), satir(y, 'joint_separation')
    c = satir(y, 'load_share')
    # S3: program sütunu parça boyutlandırmasının yayımladığı emniyet
    assert a['program_safety_factor'] == j['bolt_safety_factors'][
        'proof_at_max_preload']
    assert b['program_safety_factor'] == j['bolt_safety_factors'][
        'separation_at_min_preload']
    assert (a['target'], b['target']) == (
        j['bolt_limits']['proof_at_max_preload'],
        j['bolt_limits']['separation_at_min_preload'])
    # Cıvata sayısı kayıttan; ağın kurduğu dilim aynı sayıyı taşımalı.
    adet = int(j['designation'].split(' x ')[0])
    assert adet == j['count_for_strength']
    assert len(y['field']['copies']) == adet
    # Kaldıraçla büyütülmemiş kuvvet: p·A_conta + dış yük, cıvata başına.
    P = j['separating_force_n'] / adet / 1e3
    F = j['preload_n'] / 1e3
    q = {f['id']: f['value'] for f in y['facts']}
    assert q['bolt_load'] == pytest.approx(P, rel=1e-12)
    assert P < 0.6 * j['bolt_load_with_prying_n'] / adet / 1e3
    # saçılmanın üst ucundaki ön yük + 3B'nin artışı
    assert 1.25 * F + c['value'] / 100 * P == pytest.approx(a['value'],
                                                            rel=1e-9)
    # programın artışı kendi (kaldıraçlı) yüküyle: aynı satırda geri gelir
    assert 1.25 * F + c['program_value'] / 100 * P == pytest.approx(
        a['program_value'], rel=1e-6)
    assert abs(a['mesh_change_pct']) < 5 and abs(b['mesh_change_pct']) < 5
    # kuvvet dengesi: F_b = P + N
    assert F + c['value'] / 100 * P == pytest.approx(P + q['contact_left'],
                                                     rel=1e-6)
    # ayrılma: en düşük ön yükün (−%25) altında değil, üst sınır rijit
    # halkasız denge T = 0,75·F (kaldıraçsız), alt sınır programın kapalı formu
    assert b['value'] == pytest.approx(b['safety_factor'] * P, rel=1e-9)
    assert b['program_value'] < b['value'] < 0.75 * F * 1.1
    # T6: kaba kart çok yüklü makinede de sınırın yarısını geçmez (tek başına
    # 51 s işlemci süresi; eskiden 600 s sınırına dayanıyordu)
    assert y['elapsed_s'] < 0.5 * ag.TIME_LIMIT_S['coarse']
    # açılma ölçütü ekranda da aynı sayı
    m = (KOK / 'hrma/static/ui/i18n/i18n_ui_gerilme.js').read_text('utf-8')
    pay = f'{100 * ag.SEPARATED_SHARE:g}'
    assert f'falls to {pay}% of the preload' in m
    assert f'ön yükün %{pay}’sine inince' in m


def _kiris_parcalari(plan, kimlikler):
    """Titreşim montajının kesitleri, planın kaydından (metre)."""
    from hrma.data.materials_db import get_material
    cikti = []
    for p in plan['parts']:
        if p['id'] not in kimlikler:
            continue
        g = p['geometry']
        (xa, xb), (ra, rb) = p['bbox_mm']['x_mm'], p['bbox_mm']['r_mm']
        if g.get('profile_rz_mm'):
            profil = g['profile_rz_mm']
        elif g['kind'] == 'weld_bead':        # dik kenarı flanşa bakan üçgen
            dik = xb if g['leg_x'] < 0 else xa
            profil = [(xa, ra), (xb, ra), (dik, rb)]
        else:
            profil = [(xa, ra), (xb, ra), (xb, rb), (xa, rb)]
        m = get_material(p['material']['key'])
        cikti.append({'profil': [(x / 1000.0, r / 1000.0) for x, r in profil],
                      'E': m['elastic_modulus'], 'rho': m['density'],
                      'nu': m['poisson_ratio'], 'dolu': 1.0})
    assert len(cikti) >= 5
    return cikti


@gmshli
def test_titresim(sonuc, motor):
    from hrma.export.assembly_full import size_full_motor
    from tests.support.kiris_kipi import egilme_kipleri_hz
    y, _, adim = sonuc('solid', 'modal')
    e = next(m for m in y['modes'] if m['id'] == 'bending_1')
    # S6: eskiden donmuş 909–921 Hz (MONTAJ-TİTREŞİM ağ 2). 3.1.0 SAYI 9
    # (85409cc2b, karar K6): kapak cıvatası 16 → 12 ve daha kalın, flanş
    # yarıçapı 80,5 → 88,5 mm; ağırlaşan arka uç kipi 852–859 Hz'e indirdi.
    # Beklenen artık aynı planın kesitlerinden kurulan bir boyutlu Timoshenko
    # kirişidir (3B ağdan, gmsh'ten ve çözücüden bağımsız); tolerans aynı.
    m, enj = ag._engine(motor('solid'), 'solid')
    plan = size_full_motor(m, 'solid', injector=enj)
    kiris = egilme_kipleri_hz(_kiris_parcalari(
        plan, ag.MODAL_PARTS['solid'][0]))
    assert e['low_hz'] == pytest.approx(kiris[0], rel=0.03)
    assert e['high_hz'] == pytest.approx(kiris[0], rel=0.03)
    ikinci = next(m for m in y['modes'] if m['id'] == 'bending_2')
    assert ikinci['low_hz'] == pytest.approx(kiris[1], rel=0.03)
    assert ikinci['high_hz'] == pytest.approx(kiris[1], rel=0.03)
    assert y['label'] and y['n_rigid'] == 6
    # H4: hiçbir frekans satırı hüküm vermez; yalnız üç kip türü
    assert {r['verdict'] for r in y['rows']} == {'not_evaluated'}
    assert {m['kind'] for m in y['modes']} <= {'bending', 'axial', 'torsion'}
    assert all(m['low_hz'] <= m['high_hz'] and m['share_pct'] >= 50
               for m in y['modes'])
    assert y['shell_modes_dropped'] > 0
    assert not any('shell' in k and k != 'shell_modes_dropped' for k in y)
    assert sum(a['stage'] == 'modes' for a in adim) >= 1


# --- alan ----------------------------------------------------------------------

def diziler(y, ham):
    return {a['name']: np.frombuffer(ham, '<' + a['dtype'], a['count']
                                     * a['width'], a['offset']).reshape(
        -1, a['width']) for a in y['field']['arrays']}


@pytest.mark.parametrize('tur,parca', [
    ('liquid', 'channel'), ('hybrid', 'plate'), ('solid', 'gimbal'),
    ('solid', 'flange')])
def test_alan_duzeni_ve_tepe(sonuc, tur, parca):
    import hashlib
    y, ham, _ = sonuc(tur, parca)
    F = y['field']
    assert len(ham) == F['bytes']
    assert hashlib.sha256(ham).hexdigest() == F['sha256']
    d = diziler(y, ham)
    assert d['elements'].max() < len(d['nodes'])
    assert len(d['body']) == len(d['elements']) == y['mesh']['n_elements']
    for s in F['scalars']:
        v = d['scalar:' + s['id']][:, 0]
        assert np.isfinite(v).all()
        i = s['peak']['node']
        assert v[i] == pytest.approx(s['peak']['value'], rel=1e-6)
        assert d['nodes'][i].tolist() == pytest.approx(s['peak']['xyz_mm'],
                                                       abs=1e-3)
        # aranan düğümlerin en büyüğüdür: daha büyük değer yalnız arama dışı
        # bırakılan tekil köşe düğümlerinde olabilir (sayıları yayımlanır)
        k = v[np.unique(d['elements'])]
        assert (k > s['peak']['value'] * (1 + 1e-6)).sum() <= \
            s['excluded_nodes'] < len(k)
    # kopyalar diktir (dönme ya da ayna) ve birbirinden farklıdır
    K = np.array(F['copies']).reshape(-1, 3, 3)
    assert np.allclose(K @ K.transpose(0, 2, 1), np.eye(3), atol=1e-12)
    assert len({tuple(np.round(k.ravel(), 9)) for k in K}) == len(K)


# --- iptal, bellek, kayıt (I3, I4, I6) -------------------------------------------

def test_iptal_sureci_oldurur(istemci, motor):
    a = istemci.post(ag.PREFIX, json=govde(motor, 'solid', 'flange',
                                           'fine')).get_json()
    pid = ag._jobs[a['job_id']].process.pid
    b = istemci.post(ag.PREFIX, json=govde(motor, 'solid', 'flange'))
    assert b.status_code == 503                 # aynı anda tek ağır iş
    t = time.monotonic()
    istemci.post(a['cancel_url'], json={})
    d, _ = bekle(istemci, a, 10)
    assert d['state'] == 'cancelled' and time.monotonic() - t <= 5.0
    with pytest.raises(OSError):
        os.kill(pid, 0)
    r = istemci.get(a['result_url'])
    assert r.status_code == 409
    assert istemci.get(a['field_url']).status_code == 404


def test_sahipsiz_is_yeni_isi_kilitlemez(istemci, motor, monkeypatch):
    """Sayfası kapanan iş sorulmaz: yeni istek onu durdurur ve başlar."""
    g = govde(motor, 'solid', 'flange', 'fine')
    a = istemci.post(ag.PREFIX, json=g).get_json()
    assert istemci.post(ag.PREFIX, json=g).status_code == 503
    monkeypatch.setattr(ag, 'ABANDONED_S', 0.0)
    time.sleep(0.05)
    b = istemci.post(ag.PREFIX, json=g)
    assert b.status_code == 202
    assert istemci.get(a['poll_url']).get_json()['state'] == 'cancelled'
    istemci.post(b.get_json()['cancel_url'], json={})
    bekle(istemci, b.get_json(), 10)


def test_kapali_sayfanin_sonucu_listeye_girer(istemci, motor):
    """Durumu hiç sorulmayan iş bitince sonucu kayıtlı listede görünür."""
    a = istemci.post(ag.PREFIX, json=govde(
        motor, 'solid', 'gimbal', girdi=dict(KULAK, gimbal_angle_deg=4))
    ).get_json()
    assert ag._jobs[a['job_id']].process.wait(300)
    k = {'source_identity': motor('solid')['identity']}
    l = istemci.post(ag.SAVED, json=k).get_json()['results']
    assert any(r['part'] == 'gimbal' and r['id'] == ag._jobs[
        a['job_id']].saved for r in l)


def test_bellek_siniri_isi_durdurur(istemci, motor, monkeypatch):
    monkeypatch.setitem(ag.MEMORY_LIMIT_BYTES, 'coarse', 60 * 1024 ** 2)
    a = istemci.post(ag.PREFIX, json=govde(motor, 'solid',
                                           'flange')).get_json()
    d, _ = bekle(istemci, a, 60)
    assert d['state'] == 'memory_limit_exceeded'
    assert istemci.get(a['result_url']).status_code == 500


def test_kayit_yeniden_acilir_baska_motorda_409(istemci, motor, sonuc):
    y, ham, _ = sonuc('solid', 'gimbal')
    k = {'source_identity': motor('solid')['identity']}
    l = istemci.post(ag.SAVED, json=k).get_json()
    assert y['saved_id'] in [r['id'] for r in l['results']]
    c = istemci.post(f'{ag.SAVED}/{y["saved_id"]}/open', json=k)
    z = c.get_json()
    assert c.status_code == 200 and z['rows'] == y['rows']
    assert istemci.get(z['field_url']).data == ham
    c = istemci.post(f'{ag.SAVED}/{y["saved_id"]}/open', json={
        'source_identity': motor('liquid')['identity']})
    assert c.status_code == 409 and c.get_json()['error'] == 'stale_result'
    baska = ri.build_identity('solid', {'baska': 1})
    c = istemci.post(f'{ag.SAVED}/{y["saved_id"]}/open',
                     json={'source_identity': baska})
    assert c.status_code == 409 and c.get_json()['code'] == 'stale_inputs'


def test_bozuk_kayit_acilmaz(istemci, motor, sonuc):
    y, _, _ = sonuc('solid', 'gimbal')
    yol = Path(ag.saved_dir()) / (y['saved_id'] + '.zip')
    asil = yol.read_bytes()
    with zipfile.ZipFile(yol) as z:
        ic = {n: z.read(n) for n in z.namelist()}
    ic['result.json'] = ic['result.json'].replace(b'"pass"', b'"warn"', 1)
    try:
        with zipfile.ZipFile(yol, 'w') as z:
            for n, b in ic.items():
                z.writestr(n, b)
        k = {'source_identity': motor('solid')['identity']}
        u = f'{ag.SAVED}/{y["saved_id"]}/open'
        assert istemci.post(u, json=k).status_code == 422
        yol.write_bytes(b'x')
        assert istemci.post(u, json=k).status_code == 422
        assert istemci.post(ag.SAVED, json=k).get_json()['unreadable'] == 1
    finally:
        yol.write_bytes(asil)


# --- hüküm kuralları (H1, H5) ---------------------------------------------------

def test_en_kotu_satir_belirler():
    r = lambda n, v: ag._row(n, v, 1.0, 'MPa')            # noqa: E731
    assert ag._overall([r('a', 'pass'), r('b', 'info')])['status'] == 'pass'
    assert ag._overall([r('a', 'pass'), r('b', 'not_evaluated')]) == {
        'status': 'not_evaluated', 'rows': ['b']}
    assert ag._overall([r('a', 'warning'), r('b', 'not_evaluated')])[
        'status'] == 'warning'
    assert ag._overall([r('b', 'info')])['status'] == 'not_evaluated'


@pytest.mark.parametrize('ek,neden', [
    (dict(yield_pa=None), 'no_yield'), (dict(target=None), 'no_target'),
    (dict(coarse_pa=None), 'mesh_change'), (dict(coarse_pa=9e7),
                                            'mesh_change')])
def test_kapi_kapaliysa_hukum_yok(ek, neden):
    k = dict(dict(stress_pa=1e8, yield_pa=3e8, target=2.5, coarse_pa=1e8),
             **ek)
    r = ag._strength_row('a', k['stress_pa'], k['yield_pa'], k['target'],
                         k['coarse_pa'])
    assert (r['verdict'], r['reason']) == ('not_evaluated', neden)
    iyi = ag._strength_row('a', 1e8, 3e8, 2.5, 1.02e8)
    assert iyi['verdict'] == 'pass'
    assert ag._strength_row('a', 1.3e8, 3e8, 2.5, 1.3e8)['verdict'] == \
        'warning'


def test_denge_tutmazsa_satirlar_hukumsuz():
    r = ag._close([ag._strength_row('a', 1e8, 3e8, 2.5, 1e8)], 2e-6)
    assert (r[0]['verdict'], r[0]['reason']) == ('not_evaluated',
                                                 'equilibrium')
    r = ag._close([ag._strength_row('a', 1e8, 3e8, 2.5, 1e8)], float('nan'))
    assert r[0]['verdict'] == 'not_evaluated'


def test_ortak_dilim_en_cok_yuzde_dort_oynar():
    assert ag._common_sector([8]) == (8, [8])
    g, n = ag._common_sector([42, 29, 24])
    assert g and all(abs(a - b) <= .04 * b for a, b in zip(n, (42, 29, 24)))
    assert all(k % g == 0 for k in n)
    assert ag._common_sector([7, 11])[0] is None


# --- sözlük (E7) ----------------------------------------------------------------

def test_sozluk_iki_dilde_ve_yer_tutuculari_esit():
    m = (KOK / 'hrma/static/ui/i18n/i18n_ui_gerilme.js').read_text('utf-8')
    en, tr = m.split('        tr: {')
    al = lambda s: dict((k, json.loads(v)) for k, v in re.findall(  # noqa: E731
        r'^\s+"(ui\.az\.[^"]+)": (".*?"),?$', s, re.M))
    en, tr = al(en), al(tr)
    assert set(en) == set(tr) and len(en) > 300
    for k in en:
        assert sorted(re.findall(r'\{\w+\}', en[k])) == sorted(
            re.findall(r'\{\w+\}', tr[k])), k
    # sunucunun yayımlayabildiği her kodun metni vardır
    k = (KOK / 'hrma/api_gerilme.py').read_text('utf-8')
    for kod in re.findall(r"CaseRefused\(\s*'([a-z_]+)'", k):
        if kod in ('invalid_request_body', 'invalid_motor_type',
                   'results_required', 'invalid_part', 'invalid_level'):
            continue                   # ekran bu gövdeleri kurmaz
        assert 'ui.az.g3.ret.' + kod in en, kod
    for liste in re.findall(r"'not_modelled': \[([^\]]*)\]", k):
        for kod in re.findall(r"'([a-z_]+)'", liste):
            assert 'ui.az.g3.m.' + kod in en, kod
    from hrma.analysis.liner_life import DEFAULTS
    omur = ['life_' + q for q in DEFAULTS if q != 'corner_radius_m']
    for kod in omur + re.findall(r"\{'code': '([a-z_]+[a-z])'", k):
        assert 'ui.az.g3.varsay.' + kod in en, kod
    for kod in re.findall(r"\{'id': '([a-z_]+)', 'value'", k):
        assert 'ui.az.g3.k.' + kod in en, kod
    for kod in re.findall(r"_row\(\s*'([a-z_]+)'", k):
        assert 'ui.az.g3.r.' + kod in en, kod
