"""B21: turbopompa ve besleme hattı ucu (``/api/turbopump-design``).

Ölçütler koddan önce yazıldı: ``docs/scofield/raw/OH/V310/bagla-turbo/
OLCUT.md`` (T2, T3, T5–T9, T11, T12, T14). ``docs/`` kanıtı okunmaz.
"""
import json
import math
import time

import pytest

from hrma import api_turbopompa as at
from hrma.analysis import turbopump_layout as tl

UC = '/api/turbopump-design'
GIRDI = {'gimbal_range': 5.0, 'gimbal_actuator_arm_mm': 255.0,
         'gimbal_material': 'inconel_718', 'line_load_factor_g': 10.0}


@pytest.fixture(scope='module')
def yanitlar():
    from tests.test_cad_plan_v2 import _Yanitlar
    return _Yanitlar()


@pytest.fixture(scope='module')
def sivi(yanitlar):
    return yanitlar['liquid']


@pytest.fixture(scope='module')
def istemci():
    from hrma.app import app
    return app.test_client()


@pytest.fixture(scope='module')
def birimler(sivi):
    return {s: tl.size_turbopump_unit(sivi, s) for s in ('ox', 'fuel')}


@pytest.fixture(scope='module')
def kart(istemci, sivi):
    r = istemci.post(UC, json={'motor_data': sivi, 'motor_type': 'liquid'})
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    return r.get_json()


@pytest.fixture(scope='module')
def is_karti(istemci, sivi):
    """Gerçek iş süreci: yol, gerilme, frekans."""
    pytest.importorskip('build123d')
    r = istemci.post(UC + '/jobs', json={
        'motor_data': sivi, 'motor_type': 'liquid', 'mount': GIRDI})
    assert r.status_code == 202, r.get_json()
    a, t0, gorulen = r.get_json(), time.monotonic(), []
    while True:
        d = istemci.get(a['poll_url']).get_json()
        if d['progress']:
            gorulen.append((d['progress']['stage'], d['progress']['done'],
                            d['progress']['total']))
        if d['state'] != 'running':
            break
        assert time.monotonic() - t0 < 300
        time.sleep(.2)
    assert d['state'] == 'done', d
    r = istemci.get(a['result_url'])
    assert r.status_code == 200
    return r.get_json(), gorulen


def _duz(o):
    return json.dumps(o, sort_keys=True, default=lambda v: getattr(
        v, 'tolist', lambda: repr(v))())


# --- T2: tek kaynak ---------------------------------------------------------
@pytest.mark.parametrize('taraf', ('ox', 'fuel'))
def test_birim_cad_ile_bit_ayni(sivi, birimler, taraf):
    """CAD montajı ile kart aynı birimi kurar: her parça, ölçü, malzeme."""
    from hrma.export import assembly_feed as fe
    cad = fe.size_turbopump_unit(sivi, taraf)
    for k in ('unit', 'pump', 'turbine', 'material_source',
              'discharge_pressure_bar'):
        ayni = _duz(cad[k]) == _duz(birimler[taraf][k])
        assert ayni, k      # dev metinlerin farkı dakikalar sürer: yazdırılmaz


# --- T3: uç = modülün doğrudan çağrısı --------------------------------------
def test_pompa_sayilari_modulun_sayilaridir(kart, birimler, sivi):
    for s, b in birimler.items():
        p, imp = kart['pumps'][s], b['pump']['impeller']
        ad = tl.PUMPS[s][0]
        pub = sivi['feed_system']['turbopump'][ad]
        boy = sivi['detailed_feed_system']['turbopump_sizing'][ad]
        cift = [
            (p['impeller']['diameter_mm'], imp['exit']['diameter_m'] * 1e3),
            (p['impeller']['diameter_mm'], pub['impeller_diameter'] * 1e3),
            (p['impeller']['angle_exit_deg'], imp['blade']['angle_exit_deg']),
            (p['impeller']['angle_inlet_tip_deg'],
             imp['blade']['angle_inlet_tip_deg']),
            (p['impeller']['tip_speed_m_s'], pub['impeller_tip_speed']),
            (p['stage_count'], boy['pump']['stage_count']),
            (p['efficiency'], pub['efficiency']),
            (p['npsh']['available_m'], pub['npsh_available']),
            (p['npsh']['required_m'], pub['npsh_required']),
            (p['mass_flow_kg_s'], pub['flow_rate']),
            (p['power_kw'], pub['power']),
            (p['shaft']['bearing_diameter_mm'],
             b['unit']['bearing']['bore_mm']),
            (p['shaft']['bearing_diameter_mm'],
             b['shaft_sizing']['bearing_bore_m'] * 1e3),
            (p['seals']['leakage_fraction'][1],
             b['unit']['shaft_seal_leakage']['fraction_of_pump_flow'][1])]
        for i, (a, c) in enumerate(cift):
            assert a == pytest.approx(c, rel=1e-12), (s, i)
    r = birimler['fuel']['rotor']
    c = kart['pumps']['fuel']['critical_speed']
    assert [c['first_rpm'], c['second_rpm']] == r['critical_speed'][
        'critical_speeds_rpm']
    assert kart['pumps']['fuel']['mass']['rotating_kg'] == r['mass'][
        'rotating_total_kg']


def test_turbin_sayilari_modulun_sayilaridir(kart, birimler):
    t, d = kart['turbine'], birimler['fuel']['turbine']['design']
    assert t['mean_diameter_mm'] == d['mean_diameter_m'] * 1e3
    assert t['efficiency'] == d['efficiency']['total_to_static']
    assert t['power']['available_kw'] == d['power'][
        'available_shaft_power_W'] / 1e3
    assert t['power']['required_kw'] == d['power'][
        'required_shaft_power_W'] / 1e3
    # Gereken gücü vermeyen türbin hükümde olumsuzdur.
    q = next(c for c in kart['checks'] if c['id'] == 'turbine_power')
    assert q['met'] is (t['power']['available_kw']
                        >= t['power']['required_kw'])


# --- Mil: türbinsiz milin rotoru --------------------------------------------
def test_cizilen_rotor_yakit_milinde_rotor_tasarimini_verir(sivi, birimler):
    """``drawn_rotor`` yakıt milinde türbin diskleri verilince
    ``design_turbopump_rotor``un ilk iki kritik devrini bulmalı."""
    b = birimler['fuel']
    r = b['rotor']
    disk = [d for d in r['layout']['discs']
            if d['name'].startswith('turbine_disc')]
    m, _ = tl.pump_materials(sivi, 'fuel')
    q = tl.drawn_rotor(b['unit'], b['pump'], m, r['speed_rpm'], disk)
    assert q['critical_speed']['critical_speeds_rpm'] == pytest.approx(
        r['critical_speed']['critical_speeds_rpm'], rel=0.005)
    assert q['mass']['rotating_total_kg'] == pytest.approx(
        r['mass']['rotating_total_kg'], rel=0.005)


def test_disli_kutlesi_yokken_devir_ust_sinirdir(kart, sivi, birimler):
    c = kart['pumps']['ox']['critical_speed']
    assert c['bound'] == 'upper' and kart['pumps']['fuel'][
        'critical_speed']['bound'] == 'estimate'
    q = next(k for k in kart['checks'] if k['id'] == 'critical_speed'
             and k['side'] == 'ox')
    # çalışma devri sınırın altında kalsa da hüküm "uygun" olamaz
    assert c['verdict'] == 'subcritical'
    assert q['met'] is None and q['reason_code'] == 'gear_not_sized'
    # mil ucuna kütle eklemek kritik devri düşürür
    m, _ = tl.pump_materials(sivi, 'ox')
    b = birimler['ox']
    uc = b['unit']['stations_mm']
    x0 = next(p for p in b['unit']['parts'] if p['role'] == 'shaft')[
        'geometry']['steps'][0]['profile'][0][0]
    agir = tl.drawn_rotor(b['unit'], b['pump'], m, c['operating_rpm'], [
        {'name': 'gear', 'mass_kg': 0.2,
         'position_m': (uc['shaft_end'] - x0) / 1e3}])
    assert agir['critical_speed']['critical_speeds_rpm'][0] < c['first_rpm']


# --- T11: devirler ----------------------------------------------------------
def test_motorun_ve_tasarimin_devri_ayri_ayri(kart, sivi):
    tp = sivi['feed_system']['turbopump']
    for s in ('ox', 'fuel'):
        d = kart['pumps'][s]['speeds']
        assert d['engine_rpm'] == tp[tl.PUMPS[s][0]]['rpm']
        assert d['design_rpm'] == sivi['detailed_feed_system'][
            'turbopump_sizing'][tl.PUMPS[s][0]]['shaft_speed']['selected_rpm']
    t = kart['turbine']['speeds']
    assert t['engine_rpm'] == tp['turbine']['rpm']
    # tasarımda türbin yakıt milindedir: motorun yayımladığı devir değildir
    assert t['design_rpm'] == kart['pumps']['fuel']['speeds']['design_rpm']
    assert t['design_rpm'] > 2 * t['engine_rpm']


def test_ucmus_emme_payindaki_devir_ayni_emme_ozgul_devrini_korur(kart, sivi):
    from hrma.analysis import turbopump_sizing as ts
    d = kart['pumps']['ox']['speeds']
    boy = sivi['detailed_feed_system']['turbopump_sizing']['oxidizer_pump']
    nss = ts.suction_specific_speed_us(
        d['flight_practice_rpm'],
        ts.m3s_to_gpm(boy['pump']['volumetric_flow_m3_s']),
        ts.m_to_ft(d['flight_practice_npsh_m']))
    assert nss == pytest.approx(
        boy['npsh']['suction_specific_speed_required_us'], rel=1e-9)
    # V310/G2: motor uçuş uygulamasının emme yükünü kullanır (hız yükü kuralı
    # altında kalıyorsa); o zaman iki devir aynıdır.
    kayit = sivi['detailed_feed_system']['npsh_tank_sizing']['per_pump'][
        'oxidizer_pump']
    assert kayit['npsh_required_m'] < d['flight_practice_npsh_m']
    assert d['design_rpm'] == pytest.approx(d['flight_practice_rpm'],
                                            rel=1e-6)


# --- T12: malzeme kaynağı ---------------------------------------------------
def test_motorun_vermedigi_malzeme_tipik_diye_isaretli(kart, sivi):
    for s in ('ox', 'fuel'):
        q = {m['role']: m for m in kart['pumps'][s]['materials']}
        assert {r for r, m in q.items() if m['origin'] == 'typical'} == {
            'impeller', 'shaft', 'center_housing', 'bearing', 'wear_ring',
            'bolt'}
        assert q['pump_housing']['origin'] == 'engine'
        assert all(m['field'] for m in q.values() if m['origin'] == 'engine')
    # Inconel 713C kaydı yok: 718 ile yer değiştirdiği yazılır
    assert sivi['feed_system']['turbopump']['turbine']['material'] == \
        'Inconel 713C'
    assert next(m for m in kart['pumps']['fuel']['materials']
                if m['role'] == 'disc')['substituted'] is True


# --- T14: kesit -------------------------------------------------------------
def test_kesit_cizilen_parcalarin_kendisidir(kart, birimler):
    from hrma.analysis.turbopump_housing import meridional_polygons
    for s, b in birimler.items():
        pol = meridional_polygons(b['unit'])
        k = kart['pumps'][s]['section']
        assert [p['id'] for p in k['parts']] == [
            p['id'] for p in b['unit']['parts'] if not pol[p['id']].is_empty]
        for p in k['parts']:
            if p['polygons_lower']:     # salyangoz: ayrı testte
                continue
            alan = 0.0
            for q in p['polygons']:
                for h, isaret in [(q['outer'], 1)] + [
                        (h, -1) for h in q['holes']]:
                    alan += isaret * abs(sum(
                        a[0] * c[1] - c[0] * a[1]
                        for a, c in zip(h, h[1:])) / 2)
            assert alan == pytest.approx(pol[p['id']].area, rel=2e-3,
                                         abs=1e-3), p['name']


# --- T5: üç örnek motor -----------------------------------------------------
@pytest.mark.parametrize('tip', ('solid', 'hybrid'))
def test_turbopompasiz_motorda_adli_ret(istemci, yanitlar, tip):
    g = yanitlar[tip]
    for uc in (UC, UC + '/jobs'):
        r = istemci.post(uc, json={'motor_data': g, 'motor_type': tip})
        assert r.status_code == 422
        assert r.get_json()['error'] == 'not_turbopump_engine'


def test_basinc_beslemeli_sivida_adli_ret(istemci, sivi):
    g = dict(sivi, turbopump_system=dict(sivi['turbopump_system'],
                                         turbopumps_required=False))
    r = istemci.post(UC, json={'motor_data': g, 'motor_type': 'liquid'})
    assert (r.status_code, r.get_json()['error']) == (422, 'pressure_fed')
    g = {k: v for k, v in sivi.items() if k not in (
        'turbopump_system', 'detailed_feed_system')}
    r = istemci.post(UC, json={'motor_data': g, 'motor_type': 'liquid'})
    assert (r.status_code, r.get_json()['error']) == (422, 'cycle_unknown')


def test_eksik_pompa_girdisi_sayi_uydurmaz(istemci, sivi):
    fs = json.loads(json.dumps(sivi['feed_system']))
    fs['turbopump']['oxidizer_pump']['impeller_diameter'] = None
    r = istemci.post(UC, json={'motor_data': dict(sivi, feed_system=fs),
                               'motor_type': 'liquid'})
    p = r.get_json()['pumps']
    assert r.status_code == 200 and p['fuel']['status'] == 'ok'
    assert p['ox']['status'] == 'not_evaluated'
    assert p['ox']['fields'] == [
        'feed_system.turbopump.oxidizer_pump.impeller_diameter']
    assert 'impeller' not in p['ox']


# --- T6, T7: besleme hattı --------------------------------------------------
def test_hat_yayimlanan_sayilarla_ayni(kart, sivi):
    for q, hat in zip(kart['lines']['rows'], ('fuel_line', 'oxidizer_line')):
        h = sivi['feed_system']['pressure_drops'][hat]
        assert (q['bore_mm'], q['velocity_m_s'], q['drop_bar'],
                q['filter_drop_bar'], q['count']) == (
            h['line_diameter_mm'], h['line_velocity_m_s'], h['feed_lines'],
            h['filters'], h['n_parallel_lines'])
        assert q['hoop_mpa'] <= q['allowable_mpa']


def test_girdi_yoksa_gerilme_ve_frekans_bos_ve_nedenli(kart):
    r = kart['lines']['route']
    assert r['status'] == 'not_evaluated'
    assert r['reason_code'] == 'input_required'
    assert r['fields'] == list(at.ROUTE_INPUTS)
    assert 'runs' not in r


def test_koruk_acisi_asilinca_neden_ve_sinir_acisi(istemci, sivi):
    r = istemci.post(UC, json={
        'motor_data': sivi, 'motor_type': 'liquid',
        'mount': dict(GIRDI, gimbal_range=8.0)}).get_json()
    y = r['lines']['route']
    assert y['reason_code'] == 'bellows_angle' and 'runs' not in y
    from hrma.export.cad_feed_system import gimbal_angle_limit
    assert y['largest_angle_deg'] == min(gimbal_angle_limit(
        sivi, s, 8.0) for s in ('ox', 'fuel'))
    assert 5.0 < y['largest_angle_deg'] < 8.0


def test_is_hat_gerilmesini_cad_kaydindan_verir(is_karti, sivi):
    from hrma.export import assembly_feed as fe
    from hrma.export.assembly_full import size_full_motor
    y, gorulen = is_karti
    r = y['lines']['route']
    assert r['status'] == 'ok' and r['load_factor_g'] == 10.0
    ek = fe.size_extra_groups(
        size_full_motor(sivi, 'liquid'), sivi, 'liquid', GIRDI,
        empty_state={'mass_kg': 0.0, 'cg_mm': [0.0] * 3,
                     'inertia_cg_kg_m2': {'Iyy': 0.0, 'Izz': 0.0}})
    lay = ek['feed']['layout']
    assert {q['line'] for q in r['runs']} == set(lay)
    for q in r['runs']:
        st = lay[q['line']]['stress'][q['body']]
        assert q['pipe_only_mpa'] == st['sustained_stress_MPa']
        satir = next(s for s in y['lines']['rows'] if s['side'] == q['side'])
        assert satir['hoop_mpa'] == pytest.approx(st['hoop_stress_MPa'],
                                                  rel=1e-12)
        assert satir['wall_mm'] == st['wall_thickness_mm']
        if q['body'] == 'ring':
            assert q['first_modes_hz'] is None and q['sustained_mpa'] is None
        else:
            # vana ve süzgecin gerçek kütlesi gerilmeyi yalnız büyütür
            assert q['sustained_mpa'] > q['pipe_only_mpa']
            assert 0 < q['first_modes_hz'][0] <= q['first_modes_hz'][1]
    asama = [a for a, _d, _t in gorulen]
    assert asama[-1] in ('line_modes', 'line_parts')
    sayac = [d for a, d, t in gorulen if a == 'line_parts']
    assert sayac == sorted(sayac) and all(
        t and d <= t for a, d, t in gorulen if a == 'line_parts')


def test_atalet_donus_ivmesi_yokken_yolu_degistirmez(sivi):
    """Karttaki iş, ivme verilmediğinde motorun katılarını kurmaz; kayıt
    CAD'in atalet hesaplanmış kaydıyla bit aynı kalmalı."""
    from hrma.export import cad_feed_system as cfs
    from hrma.export.assembly_full import size_full_motor
    plan = size_full_motor(sivi, 'liquid')
    a, b = (cfs.size_feed_system(plan, sivi, dict(
        GIRDI, engine_inertia_kg_m2=j)) for j in (0.0, 7.0))
    ayni = _duz(a['layout']) == _duz(b['layout'])
    assert ayni


# --- T8, T9: iptal ve hatalı girdi ------------------------------------------
def test_iptal_iki_saniyede_sureci_bitirir(istemci, sivi):
    a = istemci.post(UC + '/jobs', json={
        'motor_data': sivi, 'motor_type': 'liquid',
        'mount': GIRDI}).get_json()
    time.sleep(1.5)
    assert istemci.get(a['result_url']).status_code == 409
    # tek iş sınırı
    r = istemci.post(UC + '/jobs', json={
        'motor_data': sivi, 'motor_type': 'liquid', 'mount': GIRDI})
    assert (r.status_code, r.get_json()['error']) == (
        503, 'turbopump_jobs_busy')
    t0 = time.monotonic()
    assert istemci.post(a['cancel_url'], json={}).status_code == 200
    while istemci.get(a['poll_url']).get_json()['state'] == 'running':
        assert time.monotonic() - t0 < 2.0
        time.sleep(.02)
    assert istemci.get(a['poll_url']).get_json()['state'] == 'cancelled'
    assert istemci.get(a['result_url']).status_code == 409


@pytest.mark.parametrize('govde, kod, alan', [
    ([1], 400, None), ({'motor_type': 'liquid'}, 400, 'motor_data'),
    ({'motor_data': {'a': 1}, 'motor_type': 'jet'}, 400, 'motor_type'),
    ({'motor_data': {'a': 1}, 'motor_type': 'liquid', 'mount': [1]}, 400,
     'mount'),
    ({'motor_data': {'a': 1}, 'motor_type': 'liquid',
      'mount': {'kotu': 1}}, 400, 'mount.kotu'),
    ({'motor_data': {'a': 1}, 'motor_type': 'liquid',
      'mount': {'line_load_factor_g': -2}}, 422, 'mount.line_load_factor_g'),
    ({'motor_data': {'a': 1}, 'motor_type': 'liquid',
      'mount': {'line_load_factor_g': 'on'}}, 422,
     'mount.line_load_factor_g'),
    ({'motor_data': {'a': 1}, 'motor_type': 'liquid',
      'mount': {'gimbal_material': 'unobtainium'}}, 422,
     'mount.gimbal_material'),
    ({'motor_data': {'a': 1}, 'motor_type': 'liquid',
      'source_identity': {'x': 1}}, 400, 'source_identity')])
def test_hatali_girdi_adli_donus(istemci, govde, kod, alan):
    for uc in (UC, UC + '/jobs'):
        r = istemci.post(uc, json=govde)
        y = r.get_json()
        assert r.status_code == kod, y
        assert y['error'].startswith('invalid') or (
            alan is None and y['error'] == 'body_not_an_object')
        assert (y['fields'][0] if alan else None) == alan
        assert 'Traceback' not in r.get_data(as_text=True)


@pytest.mark.parametrize('yol', (
    'feed_system.turbopump.fuel_pump.flow_rate',
    'feed_system.turbopump.oxidizer_pump.efficiency'))
def test_yarim_motor_yaniti_adli_ret_iz_sizmaz(istemci, sivi, yol):
    g = json.loads(json.dumps({k: sivi[k] for k in sivi}))
    *ust, son = yol.split('.')
    d = g
    for k in ust:
        d = d[k]
    del d[son]
    r = istemci.post(UC, json={'motor_data': g, 'motor_type': 'liquid'})
    y = r.get_json()
    assert (r.status_code, y['error']) == (422, 'incomplete_engine_result')
    assert y['fields'] == [son]
    assert 'Traceback' not in r.get_data(as_text=True)


def test_emme_verisi_silinen_pompa_degerlendirilmez(istemci, sivi):
    g = json.loads(json.dumps(sivi))
    del g['detailed_feed_system']['turbopump_sizing']['oxidizer_pump']['npsh']
    r = istemci.post(UC, json={'motor_data': g, 'motor_type': 'liquid'})
    p = r.get_json()['pumps']
    assert r.status_code == 200 and p['fuel']['status'] == 'ok'
    assert p['ox']['status'] == 'not_evaluated' and p['ox']['basis']


def test_bilinmeyen_is(istemci):
    for r in (istemci.get(UC + '/jobs/yok'),
              istemci.get(UC + '/jobs/yok/result'),
              istemci.post(UC + '/jobs/yok/cancel', json={})):
        assert r.status_code == 404


# --- hüküm ve güven ---------------------------------------------------------
def test_kart_guven_duzeyini_ve_sinirini_soyler(kart):
    assert kart['maturity'] == 'preliminary' and kart['validated'] is False
    json.dumps(kart, allow_nan=False)
    for c in kart['checks']:
        assert c['met'] in (True, False, None)
        assert c['met'] is not None or c['reason_code'], c
        if c['value'] is not None:
            assert math.isfinite(c['value'])


def test_kritik_devir_hukmu_yirmi_yuzde_paydir(kart):
    c = kart['pumps']['fuel']['critical_speed']
    q = next(k for k in kart['checks'] if k['id'] == 'critical_speed'
             and k['side'] == 'fuel')
    assert q['limit'] == pytest.approx(c['operating_rpm'] / 0.8)
    assert q['met'] is (c['first_rpm'] >= q['limit'])


def test_tartim_gercek_sayac_ve_adli_ret(sivi, monkeypatch):
    """Katıların kendisi kanıt koşusunda kurulur (birim başına ~1 dk); burada
    sayaç, alan adları ve kurulamayan pompanın adlı satırı sınanır."""
    from hrma.export import cad_turbopump as ct      # OCP'yi geç yükler

    def kur(unit, progress=None):
        for p in unit['parts']:
            progress(p['name'])
        if unit['unit'] == 'ox':
            raise ct.TurboCadError('boolean_result_invalid', 'bozuk')
        return {}
    monkeypatch.setattr(ct, 'build_unit_solids', kur)
    monkeypatch.setattr(ct, 'mass_properties', lambda u, k: {
        'total': {'mass_kg': 3.5}, 'rotating': {'mass_kg': 0.6},
        'parts': [], 'basis': 'b'})
    gorulen = []
    y = at.design_report(sivi, 'liquid', weigh=True, progress=lambda a, d=None,
                         t=None: gorulen.append((a, d, t)))
    sayac = [(d, t) for a, d, t in gorulen if a == 'unit_solids']
    n = sayac[0][1]
    assert sayac[-1] == (n, n) and [d for d, _ in sayac] == sorted(
        d for d, _ in sayac)
    assert y['pumps']['fuel']['mass']['drawn']['total_kg'] == 3.5
    q = y['pumps']['ox']['mass']['drawn']
    assert (q['status'], q['reason_code']) == ('not_evaluated',
                                               'solid_not_built')
    assert 'total_kg' not in q
    # istenmeyen tartım "yok" diye yazılır, sayı gibi görünmez
    y = at.design_report(sivi, 'liquid')
    assert y['pumps']['fuel']['mass']['drawn']['reason_code'] == \
        'not_requested'


def test_salyangoz_kesiti_tasarim_alanidir(birimler):
    """Kesitteki akış yolu, tasarımın o açıdaki alanını taşır (r3 dışında)."""
    from shapely.geometry import Point, Polygon, box
    for b in birimler.values():
        s, v = b['unit']['surface_sets'], b['pump']['volute']
        r3 = v['tongue_radius_m'] * 1e3
        for aci in at.SECTION_ANGLES_DEG:
            q = min(s['volute_1_sections'],
                    key=lambda z: abs(z['theta_deg'] - aci))
            g = at.volute_loop(s['volute_1_fluid_spiral'], aci)
            assert g.intersection(box(-1e3, r3, 1e3, 1e3)).area == \
                pytest.approx(q['area_mm2'], rel=0.01)
        p = next(p for p in at._section(b['unit'])['parts']
                 if p['name'].endswith('volute_housing_1'))
        m = Point(b['unit']['stations_mm']['volute_center'][0],
                  r3 + q['section_radius_mm'])
        assert not any(Polygon(k['outer'], k['holes']).contains(m)
                       for k in p['polygons_lower'])


def test_motor_yaniti_degismez(istemci, sivi):
    once = _duz(sivi)
    at.design_report(sivi, 'liquid', GIRDI)
    ayni = _duz(sivi) == once
    assert ayni
