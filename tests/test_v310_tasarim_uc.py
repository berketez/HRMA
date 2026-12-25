"""Tasarım uzayı bağlaması: iş uçları ve adayın motor formuna çevrilmesi.

Ölçütler: docs/scofield/raw/OH/V310/bagla-tasarim/OLCUT.md (U1–U4, A1, A2).
Aramanın kendisi: test_v310_tasarim_onarim.py, test_v36_tasarim_kesif.py.
Tarayıcı ayağı: tests/ui/test_ui_tasarim.py.
"""
import json
import os
import re
import time
from pathlib import Path

import pytest

from hrma import api_tasarim as API
from hrma.app import app
from hrma.design_space import candidates as CD
from hrma.design_space import config as C
from hrma.design_space import explorer as X
from hrma.design_space import jobs
from hrma.design_space import requirements as R
from hrma.design_space.requirements import parse_requirements

UC = '/api/tasarim-uzayi'
ORTAK = {'ambient_pressure_bar': 1.01325, 'safety_factor': 2.0}
KATI = dict(ORTAK, thrust_n=1300.0, burn_time_s=2.3, motor_classes=['solid'],
            propellants=['kndx'])
SIVI = dict(ORTAK, thrust_n=25000.0, burn_time_s=30.0,
            motor_classes=['liquid'], propellants=['lox/rp1'],
            liquid_combustion_efficiency_pct=97.0)
OLCUTLER = ('total_impulse_ns', 'burn_time_s', 'average_thrust_n', 'isp_s',
            'dry_mass_kg', 'loaded_mass_kg', 'length_m', 'outer_diameter_m')


@pytest.fixture
def istemci():
    API._entries.clear()
    yield app.test_client()
    for e in list(API._entries.values()):
        e.job.cancel()
    API._entries.clear()


def _bekle(istemci, kimlik, sinir=300.0):
    son, sayac = time.monotonic() + sinir, []
    while time.monotonic() < son:
        s = istemci.get(f'{UC}/{kimlik}').get_json()
        if s['state'] != 'running':
            return s, sayac
        assert s['result'] is None
        sayac.append(s['progress']['evaluated'])
        time.sleep(0.2)
    raise AssertionError('arama süresinde bitmedi')


# --- U1: kapılar ------------------------------------------------------------

@pytest.mark.parametrize('govde, alan, neden', [
    ({}, 'thrust_n', 'missing_required'),
    ({'requirement': dict(KATI, thrust_n='bir')}, 'thrust_n', 'not_a_number'),
    ({'requirement': dict(KATI, safety_factor=50)}, 'safety_factor',
     'out_of_band'),
    ({'requirement': dict(KATI, propellants=['lox/rp1'])}, 'propellants',
     'contradicts'),
    ({'requirement': KATI, 'yok': 1}, 'yok', 'unknown_field'),
    ({'requirement': KATI, 'stage': 'deep'}, None, None),
])
def test_bad_requirement_is_refused_by_name_without_a_process(
        istemci, monkeypatch, govde, alan, neden):
    monkeypatch.setattr(jobs, 'ProcessJob', None)      # açılırsa patlar
    if govde == {}:
        govde = {'requirement': dict(ORTAK, motor_classes=['solid'],
                                     propellants='any')}
    y = istemci.post(UC, json=govde)
    j = y.get_json()
    assert y.status_code == 422, j
    assert j['invalid_fields'] and j['message']
    if alan:
        assert [p for p in j['invalid_fields']
                if p['field'] == alan and p['reason'] == neden]


def test_body_that_is_not_an_object_starts_nothing(istemci):
    assert istemci.post(UC, json=[]).status_code == 400
    assert not API._entries


def test_unknown_job_is_404_everywhere(istemci):
    for y in (istemci.get(UC + '/yok'), istemci.delete(UC + '/yok'),
              istemci.post(UC + '/yok/motor', json={'candidate_id': 'x'})):
        assert y.status_code == 404
        assert y.get_json()['error'] == 'unknown_design_space_job'


def test_options_come_from_the_module(istemci):
    j = istemci.get(UC + '/secenekler').get_json()
    assert j['motor_classes'] == list(C.MOTOR_CLASSES)
    assert j['propellants'] == {k: v[0] for k, v in R.PROPELLANTS.items()}
    assert j['safety_factor_band'] == list(R.SAFETY_FACTOR_BAND)
    assert j['deep_max_architectures'] == C.DEEP_MAX_ARCHITECTURES
    # Yanma verimi bandı modülde çıplak yazılı: uçtaki sayı kapıyla aynı mı?
    lo, hi = j['combustion_efficiency_band_pct']
    for v, kabul in ((lo, True), (hi, True), (lo - 0.1, False),
                     (hi + 0.1, False)):
        try:
            parse_requirements(dict(SIVI, liquid_combustion_efficiency_pct=v))
            assert kabul, v
        except R.RequirementRejected:
            assert not kabul, v


# --- U2, U3: gerçek arama ---------------------------------------------------

@pytest.fixture(scope='module')
def biten():
    """Gerçek KNDX taraması (iki ayrı süreç değil: tek sınıf), uçtan."""
    API._entries.clear()
    c = app.test_client()
    y = c.post(UC, json={'requirement': KATI, 'seed': 11})
    assert y.status_code == 202, y.get_json()
    kimlik = y.get_json()['job_id']
    s, sayac = _bekle(c, kimlik)
    assert s['state'] == 'done', s['message']
    return kimlik, API._entries[kimlik], s, sayac


def test_endpoint_result_equals_the_direct_call(biten):
    _, _, s, sayac = biten
    dogrudan = json.loads(json.dumps(
        X.explore(parse_requirements(KATI), seed=11), default=X._json))
    assert X.deterministic_view(s['result']) == X.deterministic_view(dogrudan)
    assert s['result']['feasible'], 'uygun aday çıkmadı: test bir şey ölçmüyor'


def test_counters_are_the_real_evaluation_counts(biten):
    _, _, s, sayac = biten
    p, r = s['progress'], s['result']
    assert sayac == sorted(sayac) and sayac and max(sayac) <= p['evaluated']
    # Katıda da eleme + tam motor (3.1.0 G4): son listedeki aday iki kez
    # koşulur, sayaç gerçek koşuları sayar.
    eleme = [q for l in r['method']['screening'].values() for q in l]
    son = sum(q['sent_to_full_engine'] for q in eleme)
    assert p['evaluated'] == sum(q['evaluated'] for q in eleme) + son
    # Elemeyi geçen ama son listenin bütçesine sığmayan aday iki listede de
    # yoktur (uçtan yanan tane gerinim hükmü alamadığından BATES tek kalır).
    sigmayan = sum(q['feasible'] for q in eleme) - son
    assert sigmayan >= 0
    assert (p['evaluated'] - son - sigmayan
            == len(r['feasible']) + len(r['excluded']))
    assert p['found_feasible'] == len(r['feasible'])
    assert p['evaluated'] <= p['budget']


def test_finished_job_cannot_be_cancelled(istemci, biten):
    kimlik, giris, _, _ = biten
    API._entries[kimlik] = giris
    y = istemci.delete(f'{UC}/{kimlik}')
    assert y.status_code == 409
    assert y.get_json()['error'] == 'design_space_job_finished'


# --- U4: iptal --------------------------------------------------------------

def _yasiyor(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def test_second_search_is_409_and_cancel_kills_both_processes(istemci):
    govde = {'requirement': dict(ORTAK, thrust_n=3000.0, burn_time_s=10.0,
                                 motor_classes=['hybrid', 'liquid'],
                                 propellants='any',
                                 liquid_combustion_efficiency_pct=97.0)}
    kimlik = istemci.post(UC, json=govde).get_json()['job_id']
    pidler = [j.pid for j in API._entries[kimlik].job._jobs]
    assert len(pidler) == 2 and all(_yasiyor(p) for p in pidler)
    ikinci = istemci.post(UC, json=govde)
    assert ikinci.status_code == 409
    assert ikinci.get_json()['error'] == 'design_space_busy'
    t = time.monotonic()
    y = istemci.delete(f'{UC}/{kimlik}')
    assert time.monotonic() - t <= 2.0
    assert y.status_code == 200
    assert y.get_json()['state'] == 'cancelled'
    assert y.get_json()['result'] is None
    assert not any(_yasiyor(p) for p in pidler)
    # Yer açıldı: yeni arama başlayabilir.
    yeni = istemci.post(UC, json=govde)
    assert yeni.status_code == 202
    istemci.delete(f"{UC}/{yeni.get_json()['job_id']}")


def test_old_finished_jobs_are_dropped(istemci, monkeypatch):
    class Bitmis:
        state = 'done'

        def cancel(self):
            return False
    monkeypatch.setattr(jobs, 'start', lambda body: Bitmis())
    kimlikler = [istemci.post(UC, json={}).get_json()['job_id']
                 for _ in range(API.MAX_FINISHED + 3)]
    assert len(API._entries) <= API.MAX_FINISHED + 1
    assert kimlikler[-1] in API._entries and kimlikler[0] not in API._entries


# --- A1, A2: aday → motor formu ---------------------------------------------

def _aday(req, anahtar, d, durum='feasible'):
    req = parse_requirements(req)
    a = next(x for x in CD.enumerate_architectures(req) if x.key == anahtar)
    # Son listenin satırı: sıvıda kütle ve çap çizilen montajdan.
    s = CD.Evaluator(req).evaluate(a, d, drawn=True)
    assert s['status'] == durum, s['reasons']
    return s


def _govde(alanlar):
    """Formun gövde kuralı: boş kutu gönderilmez. (Tam kural tarayıcı
    testindedir; orada gövdeyi formun kendisi kurar.)"""
    return {k: v for k, v in alanlar.items() if v != ''}


def _alanlar(satir):
    with app.test_request_context():
        return API.form_fields(satir['motor_class'], satir['request'],
                               API._form_inputs(satir['motor_class']))


KNDX_D = {'material': 'aluminum', 'chamber_pressure_bar': 40.0,
          'core_ratio': 0.4, 'insulation_thickness_mm': 3.0,
          'expansion_ratio': 6.0}
#: Kanal genişliği motorun kendi değerinde: formda alan gerektirmez.
RP1_D = {'material': 'inconel_625', 'chamber_pressure_bar': 10.0,
         'of_ratio': 1.8, 'expansion_ratio': 2.5}


@pytest.mark.parametrize('req, anahtar, d, uc', [
    (KATI, 'solid|kndx|bates', KNDX_D, '/calculate_solid'),
    (dict(KATI, thrust_n=500.0, burn_time_s=10.0), 'solid|kndx|end_burner',
     {k: v for k, v in dict(KNDX_D, material='steel').items()
      if k != 'core_ratio'}, '/calculate_solid'),
    (SIVI, 'liquid|lox/rp1|pressure_fed|ablative', RP1_D,
     '/calculate_liquid'),
])
def test_opened_candidate_gives_the_same_numbers(istemci, req, anahtar, d, uc):
    # Deliksiz tanede gerinim modelinin hükmü yoktur: aday önerilmez, ama
    # sayıları yine motor ekranınınkidir.
    s = _aday(req, anahtar, d, 'not_evaluated'
              if anahtar.endswith('end_burner') else 'feasible')
    y = istemci.post(uc, json=_govde(_alanlar(s)))
    assert y.status_code == 200, y.get_data(as_text=True)[:300]
    m, _ = CD.metrics_of(s['motor_class'], y.get_json(), drawn=True)
    for k in OLCUTLER:
        assert m[k] == s['metrics'][k], k


def test_solid_propellant_name_matches_the_propellant():
    req = parse_requirements(dict(KATI, propellants=['knsb']))
    a = next(x for x in CD.enumerate_architectures(req)
             if x.key == 'solid|knsb|bates')
    q = CD._solid_request(a, KNDX_D, req, 75.0, 360.0)
    f = _alanlar({'motor_class': 'solid', 'request': q})
    assert 'KNSB' in f['propellant_name']
    assert f['propellant_type'] == f['burn_rate_preset'] == 'knsb'


def test_hybrid_opens_with_the_engine_temperature_and_same_performance(
        istemci):
    s = _aday(dict(ORTAK, thrust_n=3000.0, burn_time_s=10.0,
                   motor_classes=['hybrid'], propellants=['n2o/paraffin']),
              'hybrid|n2o/paraffin|1-port',
              {'material': 'aluminum_6061', 'chamber_pressure_bar': 27.5,
               'of_ratio': 7.0, 'initial_gox_kg_m2_s': 350.0,
               'expansion_ratio': 5.0})
    f = _alanlar(s)
    from hrma.engines.hybrid_rocket_engine import TANK_TEMPERATURE_DEFAULT_K
    assert f['oxidizer_temp'] == TANK_TEMPERATURE_DEFAULT_K
    assert f['regression_a'] > 0 and f['single_pressure'] == 1.01325
    g = _govde(f)
    g['atmospheric_pressure'] = g.pop('single_pressure')
    y = istemci.post('/calculate', json=g)
    assert y.status_code == 200, y.get_data(as_text=True)[:300]
    m, _ = CD.metrics_of('hybrid', y.get_json()['motor'])
    for k in ('total_impulse_ns', 'burn_time_s', 'isp_s', 'length_m',
              'outer_diameter_m'):
        assert m[k] == pytest.approx(s['metrics'][k], rel=1e-12), k
    # Plaka iki yerde iki modülle tartılır (parça modülü ve CAD dökümü);
    # yanıttaki plaka ikinci kez sayılmaz.
    plaka = next(k['mass_kg'] for k in s['metrics']['mass_items']
                 if k['key'] == 'injector_plate')
    fark = m['dry_mass_kg'] - s['metrics']['dry_mass_kg']
    assert abs(fark) < 0.01 * plaka


def test_design_input_without_a_form_field_is_refused_by_name():
    form = {'thrust': 'number', 'fuel_type': 'select'}
    with pytest.raises(API.NotOpenable) as h:
        API.form_fields('liquid', {'thrust': 1.0, 'cooling_channel_width': 1.0,
                                   'fuel_type': 'lh2'}, form)
    assert h.value.fields == ['cooling_channel_width']


def test_motor_endpoint_returns_fields_or_the_named_refusal(
        istemci, biten, monkeypatch):
    kimlik, giris, s, _ = biten
    API._entries[kimlik] = giris
    aday = s['result']['feasible'][0]
    y = istemci.post(f'{UC}/{kimlik}/motor', json={'candidate_id': aday['id']})
    j = y.get_json()
    assert y.status_code == 200 and j['motor_type'] == 'solid'
    assert j['metrics'] == aday['metrics']
    m, _ = CD.metrics_of('solid', istemci.post(
        '/calculate_solid', json=_govde(j['fields'])).get_json())
    for k in OLCUTLER:
        assert m[k] == aday['metrics'][k], k
    assert istemci.post(f'{UC}/{kimlik}/motor',
                        json={'candidate_id': 'yok'}).status_code == 404
    monkeypatch.setattr(API, '_form_inputs', lambda c: {'grain_type': 'select'})
    y = istemci.post(f'{UC}/{kimlik}/motor', json={'candidate_id': aday['id']})
    assert y.status_code == 422
    assert y.get_json()['error'] == 'design_input_not_in_form'
    assert 'outer_diameter' in y.get_json()['fields']


@pytest.mark.parametrize('sinif', ['hybrid', 'solid', 'liquid'])
def test_every_blanked_field_exists_and_no_select_is_blanked(sinif):
    with app.test_request_context():
        form = API._form_inputs(sinif)
    assert len(form) > 30
    f = API.form_fields(sinif, {}, form) if sinif == 'liquid' else None
    if f is not None:
        assert all(form[k] == 'number' for k in f)


# --- Aynı büyüklük, aynı sayı -----------------------------------------------

def test_fluid_properties_equal_what_the_liquid_form_fills(istemci):
    js = (Path(app.root_path) / 'static/ui/js/sivi_form.js').read_text('utf-8')
    a, b = re.search(r'BAS_YOG = (\d+), BAS_TASI = (\d+)', js).groups()
    assert (int(a), int(b)) == (CD.FORM_DENSITY_DIGITS,
                                CD.FORM_VISCOSITY_DIGITS)
    sivilar = {x for k, (c, p) in R.PROPELLANTS.items() if c == 'liquid'
               for x in p}
    dolu = 0
    for ad in sorted(sivilar):
        rol = 'oxidizer' if ad in ('lox', 'n2o4') else 'liquid_fuel'
        p = istemci.post('/api/get-propellant-properties', json={
            'propellant_type': rol, 'propellant_name': ad}).get_json().get(
                'properties') or {}
        cozuldu = bool(p.get('storage_state')) and isinstance(
            p.get('density'), (int, float))
        beklenen = ((float(f"{p['density']:.{a}g}"),
                     float(f"{p['viscosity']:.{b}g}")) if cozuldu
                    else (None, None))
        assert CD.form_fluid_properties(ad) == beklenen, ad
        dolu += cozuldu
    assert dolu >= 3         # LOX, LH2, metan


def test_liquid_request_names_what_the_form_would_change():
    s = _aday(SIVI, 'liquid|lox/rp1|pressure_fed|ablative', RP1_D)
    q = s['request']
    assert q['nozzle_type'] == CD.NOZZLE_TYPE_DEFAULT
    assert q['oxidizer_density'] == CD.form_fluid_properties('lox')[0]
    assert 'fuel_density' not in q          # RP-1: form da boş bırakır


# --- Motor ekranının kabul etmediği aday uygun sayılmaz ----------------------

def test_design_outside_the_motor_page_band_is_rejected(istemci):
    from hrma.validation.motor_validation import FORM_LIMITS
    req = parse_requirements(KATI)
    a = next(x for x in CD.enumerate_architectures(req)
             if x.key == 'solid|kndx|end_burner')
    s = CD.Evaluator(req).evaluate(a, {
        'material': 'aluminum', 'chamber_pressure_bar': 42.5,
        'expansion_ratio': 6.35, 'insulation_thickness_mm': 1.0})
    assert s['status'] == 'rejected'
    assert 'grain_length' in s['reasons'][0] and '50' in s['reasons'][0]
    # Sıvıda arama bandının alt ucu ekranın kabul ettiği en düşük basınçtır.
    lo = FORM_LIMITS['liquid']['chamber_pressure'][0]
    assert C.SEARCH_BANDS['liquid.pressure_fed.chamber_pressure_bar'][0] == lo
    q = {'chamber_pressure': lo - 0.1}
    assert 'chamber_pressure' in CD.page_limit_violation('liquid', q)
    assert CD.page_limit_violation('liquid', {'chamber_pressure': lo}) is None


def test_every_feasible_solid_candidate_is_accepted_by_the_page(istemci,
                                                                biten):
    _, _, s, _ = biten
    for p in s['result']['feasible']:
        y = istemci.post('/calculate_solid', json=_govde(_alanlar(p)))
        assert y.status_code == 200, (p['id'], y.get_data(as_text=True)[:200])
        m, _ = CD.metrics_of('solid', y.get_json())
        assert {k: m[k] for k in OLCUTLER} == {
            k: p['metrics'][k] for k in OLCUTLER}, p['id']
