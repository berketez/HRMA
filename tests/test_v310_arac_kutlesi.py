"""3.1.0 (G1) — aracın kütlesi: motor + tank + gövde + faydalı yük.

Ölçütler: docs/scofield/raw/OH/V310/son-arac-kutle/OLCUT.md. Kural tek
işlevdedir (flight_vehicle.vehicle_mass_budget / dry_mass_refusal); burada her
uçuş yolunun onu çağırdığı ve apojenin bağımsız bir integrasyonla tuttuğu
sınanır. Beklenen sayılar elle toplamdan, elle momentten ya da bu dosyadaki
RK4 çözümünden gelir; ürünün bugünkü çıktısı kilitlenmez.
"""

import json
import math
from pathlib import Path

import pytest

from hrma.analysis import flight_vehicle as fv

KOK = Path(__file__).resolve().parents[1]
ORNEK = {'hybrid': 'Example Hybrid N2O-HTPB 3kN',
         'solid': 'Example Solid KNDX BATES 75mm',
         'liquid': 'Example Liquid LOX-RP1 25kN'}


@pytest.fixture(scope='module')
def istemci():
    from hrma.app import app
    return app.test_client()


@pytest.fixture(scope='module')
def govdeler():
    out = {}
    for tur, ad in ORNEK.items():
        doc = json.loads((KOK / 'examples' / (ad + '.hrma')).read_text(
            encoding='utf-8'))
        g = fv.page_payload(tur, doc['inputs']['fields'])
        for k in ('vehicle_mass_dry', 'airframe_mass_kg', 'payload_mass_kg',
                  'reference_area', 'final_mass', 'initial_mass'):
            g.pop(k, None)
        out[tur] = g
    return out


@pytest.fixture(scope='module')
def motorlar(istemci, govdeler):
    """Üç örnek motorun yanıtı ve uçuş aracı (araç kütlesi verilmeden)."""
    out = {}
    for tur, g in govdeler.items():
        r = istemci.post(fv.CALCULATION_ENDPOINTS[tur], json=g)
        assert r.status_code == 200, r.get_json()
        y = r.get_json()
        v = istemci.post('/api/flight-vehicle', json={
            'source': 'results', 'motor_type': tur, 'results': y})
        assert v.status_code == 200, v.get_json()
        out[tur] = (y, v.get_json()['vehicle'])
    return out


def _hesapla(istemci, g, **ek):
    r = istemci.post('/calculate', json=dict(
        g, calculate_trajectory=True, include_plots=False, **ek))
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def _apoje(yorunge):
    return yorunge['performance']['trajectory_metrics']['max_altitude']


def _duzlemsel(v, dry, **ek):
    f = v['flight_thrust']
    kal = f['propellant_residual_kg'] or 0.0
    g = {'final_mass': dry + kal,
         'initial_mass': dry + kal + f['propellant_consumed_kg'],
         'drag_coefficient': 0.5, 'launch_angle': 90, 'wind_speed': 0,
         'reference_area': math.pi / 4 * v['airframe_resolved'][
             'body_diameter_m'] ** 2,
         'nozzle_exit_area': f['nozzle_exit_area_m2'],
         'thrust_reference_pressure': f['thrust_reference_pressure_pa'],
         fv.ENGINE_FLYING_DRY_FIELD: v['engine_inert_mass'] + kal}
    if f['thrust_curve']:
        g['thrust_curve'] = f['thrust_curve']
    else:
        g.update(thrust=f['thrust'], burn_time=f['burn_time'])
    g.update(ek)
    return g


def _altidof(v, dry, yuk=None, **ek):
    f, a = v['flight_thrust'], v['airframe_resolved']
    kal = f['propellant_residual_kg'] or 0.0
    L = round(a['nose_length_m'] + a['length_behind_nose_m'] + 0.005, 2)
    g = {'body_diameter': a['body_diameter_m'], 'body_length': L,
         'nose_length': a['nose_length_m'], 'nose_type': 'ogive',
         'fin_count': 4, 'fin_root_chord': 0.3, 'fin_tip_chord': 0.15,
         'fin_span': 0.25, 'fin_sweep': 0.1, 'cd0': 0.5, 'wind_speed': 0,
         'launch_elevation_deg': 90, 'rail_length': 6,
         'dry_mass': dry + kal, 'propellant_mass': f['propellant_consumed_kg'],
         'mass_layout': a['mass_layout'],
         'nozzle_exit_area': f['nozzle_exit_area_m2'],
         'thrust_reference_pressure': f['thrust_reference_pressure_pa'],
         'engine_od_m': v['engine_od_m'],
         'engine_length_m': v['engine_length_m']}
    if yuk:
        g.update(payload_mass=yuk[0], payload_station=yuk[1],
                 dry_mass=g['dry_mass'] + yuk[0])
    if f['thrust_curve']:
        g['thrust_curve'] = f['thrust_curve']
    else:
        g.update(thrust=f['thrust'], burn_time=f['burn_time'])
    g.update(ek)
    return g


# --- A1, A2 · kütle bütçesi elle toplamla aynı ------------------------------

@pytest.mark.parametrize('tur', sorted(ORNEK))
def test_butce_elle_toplamla_ayni(motorlar, tur):
    y, v = motorlar[tur]
    f = v['flight_thrust']
    if tur == 'hybrid':
        w = y['motor']['structural_analysis']['weight_analysis']
        motor = (sum(p['mass_kg'] for p in w['drawn_assembly']['parts'])
                 + w['oxidizer_tank_weight'])
        yuklu = y['motor']['oxidizer_mass'] + y['motor']['fuel_mass_loaded']
        # Uçan eğri motorun boşalma çözümüdür: yanan yakıt ve oksitleyici onun.
        tb = y['motor']['tank_blowdown']
        kalan = yuklu - tb['fuel_consumed_kg'] - tb['oxidizer_consumed_kg']
    elif tur == 'solid':
        d = y['design_summary']['masses']['inert_breakdown']
        motor, kalan = sum(p['mass_kg'] for p in d['parts']), 0.0
        yuklu = y['propellant_mass']
    else:
        c = y['component_sizing']['component_masses']
        t = y['propellant_tanks']
        motor = (sum(m for k, m in c.items()
                     if k != 'total_dry_mass' and m is not None)
                 + sum(t[k]['structural']['tank_mass'] + t[k][
                     'propellant_data']['mass'] - t[k]['propellant_data'][
                         'mass_nominal'] for k in ('oxidizer_tank',
                                                   'fuel_tank')))
        kalan = 0.0
        yuklu = y['design_summary']['masses']['propellant_mass_kg']
    b = fv.vehicle_mass_budget(v, {'airframe_mass_kg': 12.5,
                                   'payload_mass_kg': 3.25})
    assert b['status'] == 'ok' and b['input_mode'] == 'components'
    kuru = motor + 12.5 + 3.25
    assert b['dry_mass_kg'] == pytest.approx(kuru, rel=1e-9)
    assert sum(k['mass_kg'] for k in b['items']) == pytest.approx(kuru, rel=1e-9)
    assert b['burnout_mass_kg'] == pytest.approx(kuru + kalan, rel=1e-9)
    assert b['liftoff_mass_kg'] == pytest.approx(kuru + yuklu, rel=1e-9)
    assert b['liftoff_mass_kg'] == pytest.approx(
        b['burnout_mass_kg'] + f['propellant_consumed_kg'], rel=1e-9)


def test_butce_govdesiz_toplam_ve_retler(motorlar):
    _y, v = motorlar['hybrid']
    m = v['engine_inert_mass']
    b = fv.vehicle_mass_budget(v, {})
    assert b['status'] == 'engine_only' and b['dry_mass_kg'] == m
    assert 'airframe' in b['label']
    # Yalnız yük girilen araç da gövdesizdir; yük kütleye girer.
    b = fv.vehicle_mass_budget(v, {'payload_mass_kg': 5})
    assert b['status'] == 'engine_only' and b['dry_mass_kg'] == m + 5
    b = fv.vehicle_mass_budget(v, {'vehicle_mass_dry': m + 10})
    assert b['status'] == 'ok' and b['input_mode'] == 'total'
    assert b['items'][-1]['mass_kg'] == pytest.approx(10)
    b = fv.vehicle_mass_budget(v, {'vehicle_mass_dry': 25})
    assert b['status'] == 'rejected'
    assert b['refusal']['error'] == fv.VEHICLE_DRY_BELOW_ENGINE
    assert b['refusal']['minimum_dry_mass_kg'] == m
    b = fv.vehicle_mass_budget(v, {'vehicle_mass_dry': m + 10,
                                   'airframe_mass_kg': 10})
    assert b['refusal']['error'] == fv.VEHICLE_MASS_GIVEN_TWICE
    for bozuk in (-1, 'agir', True, float('nan'), [1]):
        b = fv.vehicle_mass_budget(v, {'airframe_mass_kg': bozuk})
        assert b['refusal']['error'] == fv.VEHICLE_MASS_NOT_USABLE, bozuk


def test_ret_payi_yalniz_alan_basamagi():
    assert fv.dry_mass_refusal(55.071, 55.075) is None
    assert fv.dry_mass_refusal(55.0, 55.075)['minimum_dry_mass_kg'] == 55.075
    assert fv.dry_mass_refusal(1.0, None) is None


# --- A4 · motorun altındaki kütle hiçbir yoldan uçmaz -----------------------

def test_calculate_hafif_arac_ucmaz_motor_etkilenmez(istemci, govdeler):
    tam = _hesapla(istemci, govdeler['hybrid'])
    az = _hesapla(istemci, govdeler['hybrid'], vehicle_mass_dry=25)
    t = az['trajectory']
    assert t['error'] == fv.VEHICLE_DRY_BELOW_ENGINE and 'performance' not in t
    en_az = tam['vehicle_mass_budget']['engine_dry_mass_kg']
    assert t['minimum_dry_mass_kg'] == en_az
    assert '%.3f kg' % en_az in t['message']
    # A5: yalnız uçuş kapanır; motor ve öteki bölümler bit-aynı.
    disinda = {'trajectory', 'openrocket', 'vehicle_mass_budget', 'plots',
               'identity', 'identity_status'}   # kimlik isteğin özetidir

    def sade(y):
        if isinstance(y, dict):
            return {k: sade(v) for k, v in y.items() if k not in disinda}
        return [sade(v) for v in y] if isinstance(y, list) else y
    a, b = (json.dumps(sade(y), sort_keys=True) for y in (tam, az))
    assert a == b
    ucus = az['openrocket']['flight_profile']
    assert not ucus.get('estimated_apogee')
    assert az['openrocket']['eng_file'] == tam['openrocket']['eng_file']


def test_kutlesi_bilinmeyen_arac_sinif_varsayilaniyla_ucmaz(
        istemci, govdeler, monkeypatch):
    from hrma import app as uyg
    asil = uyg._resolve_vehicle_spec
    monkeypatch.setattr(uyg, '_resolve_vehicle_spec', lambda *a, **k: dict(
        asil(*a, **k), dry_mass=None))
    t = _hesapla(istemci, govdeler['hybrid'])['trajectory']
    assert t['error'] == 'vehicle_mass_or_diameter_not_known'
    assert 'performance' not in t


def test_calculate_eski_toplam_ve_yeni_kalemler_ayni_ucusu_verir(
        istemci, govdeler):
    g = govdeler['hybrid']
    y = _hesapla(istemci, g, airframe_mass_kg=18, payload_mass_kg=4)
    m = y['vehicle_mass_budget']['engine_dry_mass_kg']
    e = _hesapla(istemci, g, vehicle_mass_dry=m + 22)
    assert _apoje(e['trajectory']) == pytest.approx(
        _apoje(y['trajectory']), rel=1e-12)
    assert e['vehicle_mass_budget']['input_mode'] == 'total'
    bos = _hesapla(istemci, g)
    assert bos['trajectory']['vehicle_mass_budget']['status'] == 'engine_only'
    assert _apoje(bos['trajectory']) != _apoje(y['trajectory'])


def test_parametrik_taramada_hafif_nokta_ucmaz(istemci, govdeler):
    g = dict(govdeler['hybrid'], motor_type='hybrid',
             parameter='chamber_pressure', parameter_name='chamber_pressure',
             param_type='chamber_pressure', param_start=25, param_end=35,
             param_steps=2, include_trajectory=True, include_plots=False)
    y = istemci.post('/parametric-analysis', json=dict(
        g, vehicle_mass_dry=25)).get_json()
    noktalar = y['results']
    assert noktalar and all(
        n['max_altitude'] is None and n['vehicle_mass_status'] == 'rejected'
        and n['flight_refusal']['error'] == fv.VEHICLE_DRY_BELOW_ENGINE
        and n['thrust'] > 0 for n in noktalar)
    y = istemci.post('/parametric-analysis', json=dict(
        g, airframe_mass_kg=20)).get_json()
    # Tek motor, tek apoje: nokta aynı tasarımın /calculate uçuşudur.
    for n in y['results']:
        t = _hesapla(istemci, dict(govdeler['hybrid'],
                                   chamber_pressure=n['sweep_value']),
                     airframe_mass_kg=20)
        assert n['vehicle_mass_status'] == 'ok'
        assert n['max_altitude'] == _apoje(t['trajectory'])
        assert n['vehicle_dry_mass_kg'] == \
            t['vehicle_mass_budget']['dry_mass_kg']


@pytest.mark.parametrize('tur', sorted(ORNEK))
def test_duzlemsel_uc_hafif_araci_reddeder(istemci, motorlar, tur):
    _y, v = motorlar[tur]
    r = istemci.post('/api/trajectory-analysis', json=_duzlemsel(
        v, 0.6 * v['engine_inert_mass']))
    j = r.get_json()
    assert r.status_code == 422 and j['error'] == fv.VEHICLE_DRY_BELOW_ENGINE
    assert j['minimum_dry_mass_kg'] == pytest.approx(
        v['engine_inert_mass'] + (v['flight_thrust'][
            'propellant_residual_kg'] or 0.0))
    r = istemci.post('/api/trajectory-analysis', json=_duzlemsel(
        v, v['engine_inert_mass']))
    assert r.status_code == 200
    assert r.get_json()['vehicle_mass']['status'] == 'engine_only'


@pytest.mark.parametrize('tur', sorted(ORNEK))
@pytest.mark.parametrize('yerlesim', [True, False])
def test_altidof_uc_hafif_araci_reddeder(istemci, motorlar, tur, yerlesim):
    """Alt sınır motor sayfasından (açık alan) ya da taşınan yerleşimden."""
    _y, v = motorlar[tur]
    g = _altidof(v, 0.6 * v['engine_inert_mass'])
    if not yerlesim:
        g.pop('mass_layout')
        g[fv.ENGINE_FLYING_DRY_FIELD] = v['engine_inert_mass'] + (
            v['flight_thrust']['propellant_residual_kg'] or 0.0)
    r = istemci.post('/api/six-dof-analysis', json=g)
    assert r.status_code == 422
    assert r.get_json()['error'] == fv.VEHICLE_DRY_BELOW_ENGINE


def test_firlatma_sahasi_govdesi_motoru_icerir_ve_yerlesim_tasir():
    """Saha kuru kütleyi motora EKLEYEREK kurar ve yerleşimi gönderir."""
    s = (KOK / 'hrma/templates/launch_site.html').read_text(encoding='utf-8')
    assert ('var dryTotal = govdeKuru + num_(veh.engine_inert_mass) '
            '+ tanktaKalan;') in s
    assert 'mass_layout: (veh.airframe_resolved' in s


def test_ork_ve_eng_hafif_araci_yazmaz(istemci, govdeler):
    az = _hesapla(istemci, govdeler['hybrid'], vehicle_mass_dry=25)
    uc = az['openrocket']['flight_profile']
    metin = json.dumps(uc)
    assert 'rejected:' + fv.VEHICLE_DRY_BELOW_ENGINE in metin
    b = az['vehicle_mass_budget']
    # RASP'ta itici yanan iticidir; yanmayan pay motorun kuru tarafındadır.
    kuru = b['engine_dry_mass_kg'] + b['propellant_residual_kg']
    baslik = next(l for l in az['openrocket']['eng_file'].splitlines()
                  if l and not l.startswith(';')).split()
    # RASP başlığı: ad çap boy gecikme itici toplam [kg]; .eng yalnız motordur.
    assert float(baslik[5]) - float(baslik[4]) == pytest.approx(kuru, abs=0.01)


# --- A6–A8 · eski proje, kaynaksız varsayılan yok ---------------------------

def _eski_proje(tur='hybrid', **alan):
    doc = json.loads((KOK / 'examples' / (ORNEK[tur] + '.hrma')).read_text(
        encoding='utf-8'))
    f = doc['inputs']['fields']
    for k in ('airframe_mass', 'payload_mass'):
        f.pop(k, None)
    f.update(alan)
    return doc


def test_eski_proje_toplam_sayilir_ve_sessizce_ucmaz(istemci):
    def ac(doc):
        r = istemci.post('/api/flight-vehicle', json={
            'source': 'file', 'file_name': 'e.hrma',
            'document_text': json.dumps(doc)})
        assert r.status_code == 200, r.get_json()
        return r.get_json()['vehicle']
    v = ac(_eski_proje(final_mass=25))
    assert v['mass_budget']['status'] == 'rejected'
    assert v['airframe_resolved']['airframe_dry_mass_kg'] is None
    v = ac(_eski_proje(final_mass=80))
    assert v['mass_budget']['input_mode'] == 'total'
    assert v['airframe_resolved']['airframe_dry_mass_kg'] == pytest.approx(
        80 - v['engine_inert_mass'], rel=1e-12)
    v = ac(_eski_proje(airframe_mass=9, payload_mass=2))
    assert v['mass_budget']['input_mode'] == 'components'
    assert v['mass_budget']['dry_mass_kg'] == pytest.approx(
        v['engine_inert_mass'] + 11, rel=1e-12)


def test_kendiliginden_dolan_eski_toplam_girdi_sayilmaz():
    doc = _eski_proje('solid', traj_final_mass=3.42)
    doc['inputs'].setdefault('dynamic', {})['flight'] = {
        'trajectory_user_typed': []}
    assert fv.project_mass_input('solid', doc) == {}
    doc['inputs']['dynamic']['flight']['trajectory_user_typed'] = [
        'traj_final_mass']
    assert fv.project_mass_input('solid', doc) == {'vehicle_mass_dry': 3.42}


@pytest.mark.parametrize('tur', sorted(ORNEK))
def test_ornek_govde_kutlesi_hesaptan_ve_dosyayla_ayni(istemci, motorlar, tur):
    import sys
    sys.path.insert(0, str(KOK / 'examples'))
    try:
        import generate_examples as ge
    finally:
        sys.path.pop(0)
    a = ge.ORNEK_ARAC[tur]
    # 0,1 kg'a yuvarlama payı: yarım basamak.
    assert ge.ornek_govde_kutlesi_kg(a) == pytest.approx(a['govde_kg'],
                                                         abs=0.05)
    _y, v = motorlar[tur]
    assert a['cap_m'] == pytest.approx(
        math.ceil(v['airframe_resolved']['body_diameter_m'] * 1000 - 1e-9)
        / 1000, abs=1e-9)
    assert a['motor_boyu_m'] == pytest.approx(v['engine_length_m'], abs=5e-4)
    metin = (KOK / 'examples' / (ORNEK[tur] + '.hrma')).read_text(
        encoding='utf-8')
    f = json.loads(metin)['inputs']['fields']
    assert (f['airframe_mass'], f['payload_mass']) == (a['govde_kg'],
                                                       a['yuk_kg'])
    r = istemci.post('/api/flight-vehicle', json={
        'source': 'file', 'file_name': 'o.hrma', 'document_text': metin})
    assert r.get_json()['vehicle']['mass_budget']['status'] == 'ok'


def test_kaynaksiz_kutle_varsayilani_yok():
    import re
    from hrma import app as uyg
    for ad in ('vehicle_mass_dry', 'vehicle_diameter'):
        assert uyg._PARAMETRIK_UC_VARSAYILANLARI[ad][0] is None
    s = (KOK / 'hrma/templates/advanced.html').read_text(encoding='utf-8')
    for ad in ('airframe_mass', 'payload_mass', 'final_mass', 'initial_mass',
               'reference_area'):
        m = re.search(r'<input type="number" id="%s" value="([^"]*)"' % ad, s)
        assert m and m.group(1) == '', ad


# --- A9 · gövde çapı motorun en geniş parçasından ---------------------------

@pytest.mark.parametrize('tur', sorted(ORNEK))
def test_dis_cap_cizilen_en_genis_parca(motorlar, tur):
    from hrma.export.assembly_full import size_full_motor
    y, v = motorlar[tur]
    plan = size_full_motor(y['motor'] if tur == 'hybrid' else y, tur)
    r = 0.0
    for p in plan['parts']:
        g = p['geometry']
        yer = g.get('placement')
        if isinstance(yer, list) and yer and 'origin_mm' in yer[0]:
            # Radyal boru: en uzak nokta, eksen boyunca x'teki kesit
            # çemberinin motor eksenine teğet yönündeki ucudur, √(x² + r²)
            # (SAYI 9f3150c6b; yalnız x alınınca boru gövdeden taşardı).
            o, e = yer[0]['origin_mm'], yer[0]['axis']
            n = math.hypot(*e)
            if abs(e[0]) / n > 1e-9:
                continue
            kay = (o[1] * e[1] + o[2] * e[2]) / n
            r = max(r, max(math.hypot(kay + q[0], q[1])
                           for q in g['profile_rz_mm']))
        else:
            r = max(r, p['bbox_mm']['r_mm'][1])
    assert v['engine_od_m'] * 1000 == pytest.approx(2 * r, abs=0.1)
    assert v['airframe_resolved']['body_diameter_m'] >= v['engine_od_m']


def test_dar_govde_ve_dar_kesit_adiyla(istemci, motorlar, govdeler):
    _y, v = motorlar['hybrid']
    g = _altidof(v, v['engine_inert_mass'] + 20, body_diameter=0.15)
    r = istemci.post('/api/six-dof-analysis', json=g)
    assert r.status_code == 422
    assert r.get_json()['error'] == 'airframe_cannot_carry_engine'
    j = _hesapla(istemci, govdeler['hybrid'], airframe_mass_kg=20,
                 vehicle_reference_area_m2=0.017671)
    c = j['trajectory']['airframe_fit_conflicts'][0]
    assert c['reason'] == 'reference_narrower_than_engine'
    assert c['engine_od_m'] == v['engine_od_m']
    j = _hesapla(istemci, govdeler['hybrid'], airframe_mass_kg=20)
    assert 'airframe_fit_conflicts' not in j['trajectory']
    assert j['trajectory']['vehicle_parameters']['diameter'] == \
        v['airframe_resolved']['body_diameter_m']


# --- A10 · ağırlık merkezi --------------------------------------------------

@pytest.mark.parametrize('tur', sorted(ORNEK))
def test_motorun_istasyonu_montajin_agirlik_merkezi(motorlar, tur):
    from hrma.export.assembly_full import size_full_motor
    from hrma.export.assembly_mass import mass_properties
    from hrma.export.assembly_model import build_models
    y, v = motorlar[tur]
    d = y['motor'] if tur == 'hybrid' else y
    mod = build_models(size_full_motor(d, tur), drop_invalid=True)
    cg = mass_properties(mod, tur, d)['empty']['cg_mm'][0]
    kd = d['design_summary']['key_dimensions']
    cikis = {'hybrid': lambda: kd['total_motor_length_mm'],
             'solid': lambda: kd['total_length_mm'],
             'liquid': lambda: max(q[0] for q in mod['L07'].record[
                 'geometry']['profile_rz_mm'])}[tur]()
    y0 = v['airframe_resolved']['mass_layout']
    assert y0['engine_station'] == 'drawn_assembly'
    assert y0['inert'][0]['x_from_tail_m'] * 1000 == pytest.approx(
        cikis - cg, abs=0.1)


def test_arac_agirlik_merkezi_elle_momentle(motorlar):
    """Katı motor: motor + tane + gövde (L/2) + yük; elle moment."""
    y, v = motorlar['solid']
    a = v['airframe_resolved']
    L = a['nose_length_m'] + a['length_behind_nose_m']
    m = v['engine_inert_mass']
    p = v['flight_thrust']['propellant_consumed_kg']
    ist = v['engine_stations']
    r = fv.component_cg(a['mass_layout'], L, m + 5 + 2, p, 2.0, 0.3)
    mx = (m * (L - ist['dry_cg_from_tail_m']) + 5 * L / 2 + 2 * 0.3)
    assert r['x_cg_empty_m'] == pytest.approx(mx / (m + 7), abs=1e-6)
    assert r['x_cg_full_m'] == pytest.approx(
        (mx + p * (L - ist['grain_cg_from_tail_m'])) / (m + 7 + p), abs=1e-6)
    # Tane segmentlerinin ortası, yanıtın kendi ölçülerinden.
    assert ist['grain_cg_from_tail_m'] != pytest.approx(
        v['engine_length_m'] / 2, abs=1e-3)


def test_yerlesim_eski_sonucta_boyun_ortasi():
    v = {'engine_length_m': 1.0, 'propellant_tanks': [],
         'engine_inert_mass_items': [{'key': 'engine_dry', 'mass_kg': 3.0}],
         'flight_thrust': {'propellant_loaded_kg': 2.0,
                           'propellant_consumed_kg': 2.0}}
    y, _ = fv.mass_layout('solid', {}, v)
    assert y['engine_station'] == 'mid_length'
    assert y['inert'][0]['x_from_tail_m'] == 0.5


# --- A11 · sıvıda motor kütle aralığıyla apoje bandı ------------------------

def test_sivi_apoje_bandi_ayri_ucuslarla_ayni(istemci, motorlar):
    y, v = motorlar['liquid']
    ar = v['engine_dry_mass_range']
    et = y['component_sizing']['engine_total']
    assert (ar['low_kg'], ar['nominal_kg'], ar['high_kg']) == (
        et['low_kg'], et['mass_kg'], et['high_kg'])
    kuru = v['engine_inert_mass'] + 40
    j = istemci.post('/api/trajectory-analysis', json=_duzlemsel(
        v, kuru, engine_dry_mass_range=ar)).get_json()
    b = j['apogee_band']
    assert b['status'] == 'ok' and b['low_m'] < b['nominal_m'] < b['high_m']
    for uc in b['ends']:
        d = uc['engine_dry_mass_kg'] - ar['nominal_kg']
        g = _duzlemsel(v, kuru)
        g.pop(fv.ENGINE_FLYING_DRY_FIELD)
        g['final_mass'] += d
        g['initial_mass'] += d
        t = istemci.post('/api/trajectory-analysis', json=g).get_json()
        assert uc['apogee_m'] == pytest.approx(
            _apoje(t['trajectory_data']), rel=1e-9)
    s = istemci.post('/api/six-dof-analysis', json=_altidof(
        v, kuru, yuk=(120, 0.75), fin_span=0.6, fin_root_chord=0.7,
        fin_tip_chord=0.35, engine_dry_mass_range=ar)).get_json()
    assert s['status'] == 'success', s
    assert s['apogee_band']['low_m'] < s['summary']['apogee'] \
        < s['apogee_band']['high_m']


def test_aralik_yoksa_ya_da_bozuksa_band_yok(istemci, motorlar):
    _y, v = motorlar['hybrid']
    assert v['engine_dry_mass_range'] is None
    j = istemci.post('/api/trajectory-analysis', json=_duzlemsel(
        v, v['engine_inert_mass'] + 10,
        engine_dry_mass_range={'low_kg': 5, 'high_kg': 1})).get_json()
    assert j['status'] == 'success' and 'apogee_band' not in j


# --- A3 · bağımsız sayısal integrasyon --------------------------------------

_R, _G0, _RE = 287.05287, 9.80665, 6356766.0
#: ABD Standart Atmosferi 1976 katmanları: (H [m], T [K], dT/dH, P [Pa]).
_KATMAN = ((0, 288.15, -0.0065, 101325.0), (11000, 216.65, 0.0, 22632.06),
           (20000, 216.65, 0.001, 5474.889), (32000, 228.65, 0.0028, 868.0187),
           (47000, 270.65, 0.0, 110.9063), (51000, 270.65, -0.0028, 66.93887),
           (71000, 214.65, -0.002, 3.956420))


def _hava(z):
    h = _RE * z / (_RE + z)
    hb, tb, lap, pb = next(k for k in reversed(_KATMAN) if h >= k[0])
    t = tb + lap * (h - hb)
    p = (pb * math.exp(-_G0 * (h - hb) / (_R * tb)) if lap == 0
         else pb * (t / tb) ** (-_G0 / (_R * lap)))
    return t, p, p / (_R * t)


def _rk4_apoje(f, alan, kuru, cd, dt=0.01):
    """Dikey uçuş; debi itkiyle orantılı, itki F(h) = F_ref + (p_ref − p)·A_e."""
    egri = f['thrust_curve']
    if egri:
        tt, ff = egri['time'], egri['thrust']

        def itki(t):
            if t <= tt[0]:
                return ff[0]
            i = next((i for i, x in enumerate(tt) if x >= t), len(tt) - 1)
            k = (t - tt[i - 1]) / (tt[i] - tt[i - 1])
            return ff[i - 1] + k * (ff[i] - ff[i - 1])
        tb = tt[-1]
        imp = ff[0] * tt[0] + sum(
            (a + b) / 2 * (d - c) for a, b, c, d in zip(
                ff, ff[1:], tt, tt[1:]))
    else:
        tb, imp = f['burn_time'], f['thrust'] * f['burn_time']

        def itki(t):
            return f['thrust']
    mp, ae = f['propellant_consumed_kg'], f['nozzle_exit_area_m2'] or 0.0
    pref = f['thrust_reference_pressure_pa'] or 101325.0

    def tur(t, yanar, s):
        z, v, m = s
        T, p, rho = _hava(max(z, 0.0))
        F0 = itki(min(t, tb)) if yanar else 0.0
        F = F0 + (pref - p) * ae if yanar else 0.0
        D = 0.5 * rho * v * abs(v) * alan * cd(abs(v) / math.sqrt(1.4 * _R * T))
        return v, (F - D) / m - _G0 * (_RE / (_RE + z)) ** 2, -mp * F0 / imp
    t, s = 0.0, (0.0, 0.0, kuru + mp)
    while True:
        yanar = t < tb - 1e-9
        h = min(dt, tb - t) if yanar else 2 * dt
        k1 = tur(t, yanar, s)
        k2 = tur(t + h / 2, yanar, [a + h / 2 * b for a, b in zip(s, k1)])
        k3 = tur(t + h / 2, yanar, [a + h / 2 * b for a, b in zip(s, k2)])
        k4 = tur(t + h, yanar, [a + h * b for a, b in zip(s, k3)])
        s = [a + h / 6 * (b + 2 * c + 2 * d + e)
             for a, b, c, d, e in zip(s, k1, k2, k3, k4)]
        t += h
        if not yanar and s[1] <= 0.0:
            return s[0]


@pytest.mark.parametrize('tur,ek', [('hybrid', 20.0), ('solid', 6.0),
                                    ('liquid', 160.0)])
def test_apoje_bagimsiz_integrasyonla_yuzde_bir(istemci, motorlar, tur, ek):
    from hrma.analysis.trajectory_analysis import TrajectoryAnalyzer
    _y, v = motorlar[tur]
    kuru = v['engine_inert_mass'] + ek
    g = _duzlemsel(v, kuru)
    j = istemci.post('/api/trajectory-analysis', json=g).get_json()
    assert j['status'] == 'success', j
    ta = TrajectoryAnalyzer()
    ta.set_vehicle_parameters(mass_dry=1.0, diameter=1.0, drag_coefficient=0.5)
    f = v['flight_thrust']
    b = _rk4_apoje(f, g['reference_area'],
                   kuru + (f['propellant_residual_kg'] or 0.0),
                   ta._drag_coefficient_mach)
    assert _apoje(j['trajectory_data']) == pytest.approx(b, rel=0.01)
