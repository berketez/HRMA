"""TASARIM UZAYI — kaşif, kısıt, Pareto ve gerçek motor bağının bekçileri.

Ölçütler: docs/scofield/raw/OH/V310/tasarim-uzayi/OLCUT.md (koddan önce
commit'lendi). Buradaki testler hızlıdır; tam örnek koşuları kanıt
dizinindeki ``olcum_tasarim_uzayi.py`` betiğindedir.
"""

import copy
import math

import pytest

from hrma.design_space import config as C
from hrma.design_space import constraints as K
from hrma.design_space import explorer as X
from hrma.design_space.candidates import (EngineRefused, Evaluator,
                                          bates_segments,
                                          enumerate_architectures,
                                          expansion_ratio_for, metrics_of,
                                          recheck, run_engine)
from hrma.design_space.requirements import RequirementRejected
from hrma.design_space.requirements import parse_requirements

TEMEL = dict(ambient_pressure_bar=1.01325, safety_factor=2.0,
             liquid_combustion_efficiency_pct=97.0, thrust_n=3000.0,
             burn_time_s=10.0)


def _req(sinif, itici, **ek):
    q = dict(TEMEL, motor_classes=[sinif], propellants=[itici])
    q.update(ek)
    if sinif != 'liquid':
        q.pop('liquid_combustion_efficiency_pct')
    return parse_requirements(q)


# --- Yapay problemler (bilinen eniyi) ---------------------------------------

def _yapay(fonksiyon, n_arch=1, n_var=(1,), n_eval=300, seed=7, n_mat=None):
    kayit = {}

    def ev(i, m, u):
        f, g = fonksiyon(i, m, u)
        kayit[(i, m, u)] = (f, g)
        return f, g
    X.search(n_arch, n_mat or [1] * n_arch, list(n_var), ev, 2, n_eval, seed,
             population=30)
    uygun = [(k, f) for k, (f, g) in kayit.items() if g <= 0]
    idx = X.pareto_indices([f for _, f in uygun])
    return [uygun[i] for i in idx], kayit


def _schaffer(kisit):
    def f(i, m, u):
        x = -2.0 + 6.0 * u[0]
        return (x * x, (x - 2.0) ** 2), max(0.0, kisit - x)
    return f


def test_schaffer_front_is_recovered():
    cephe, _ = _yapay(_schaffer(-10.0))
    for _, (f1, f2) in cephe:
        assert math.sqrt(f1) + math.sqrt(f2) == pytest.approx(2.0, abs=0.01)
    # Hiperhacim, referans (4, 4): analitik ∫(4 − (2−√f1)²) df1 = 40/3 …
    pts = sorted(f for _, f in cephe)
    hv = 0.0
    for k, (f1, f2) in enumerate(pts):
        sag = pts[k + 1][0] if k + 1 < len(pts) else 4.0
        hv += (sag - f1) * (4.0 - f2)
    analitik = 16.0 - sum(
        (2.0 - math.sqrt(4.0 * (j + 0.5) / 200000)) ** 2 * 4.0 / 200000
        for j in range(200000))
    assert hv >= 0.99 * analitik


def test_constrained_schaffer_keeps_only_feasible_points():
    cephe, _ = _yapay(_schaffer(0.5))
    assert all(-2.0 + 6.0 * k[2][0] >= 0.5 for k, _ in cephe)
    assert min(f[0] for _, f in cephe) == pytest.approx(0.25, abs=0.01)


def test_mixed_problem_keeps_only_dominant_category():
    def f(i, m, u):
        x = -2.0 + 6.0 * u[0]
        return (x * x + 0.5 * i, (x - 2.0) ** 2 + 0.5 * i), 0.0
    cephe, kayit = _yapay(f, n_arch=3, n_var=(1, 1, 1))
    assert {k[0] for k, _ in cephe} == {0}
    assert {k[0] for k in kayit} == {0, 1, 2}   # hepsi değerlendirildi


def test_search_is_deterministic():
    a = _yapay(_schaffer(0.5), n_eval=120)[1]
    b = _yapay(_schaffer(0.5), n_eval=120)[1]
    assert list(a) == list(b) and a == b


# --- Pareto ve sıralama -----------------------------------------------------

def test_pareto_indices_drop_dominated_and_duplicates():
    p = [(1, 5), (2, 4), (2, 6), (3, 3), (1, 5), (4, 4)]
    assert X.pareto_indices(p) == [0, 1, 3]


def _satir(kimlik, m, isp, durum='feasible', nedenler=()):
    return {'id': kimlik, 'motor_class': 'solid', 'architecture': 'a|' +
            kimlik[0], 'variables': {}, 'status': durum, 'fidelity':
            'full_engine', 'reasons': list(nedenler), 'total_violation':
            0.0 if durum == 'feasible' else 1.0, 'metrics': {
                'loaded_mass_kg': m, 'dry_mass_kg': m, 'isp_s': isp,
                'length_m': 1.0, 'outer_diameter_m': 0.1, 'complexity': 5}}


def _sahte_kesif(monkeypatch, satirlar, **ek):
    """Kaşif gerçek akışla koşar; yalnız değerlendirici hazır satır verir."""
    sira = iter(satirlar)
    son = {}

    def evaluate(self, a, d, *, screening=False):
        k = tuple(sorted(d.items()))
        if k not in son:
            r = copy.deepcopy(next(sira, None) or satirlar[-1])
            r['id'] = r['id'] + str(len(son))
            son[k] = r
        return copy.deepcopy(son[k])
    monkeypatch.setattr(Evaluator, 'evaluate', evaluate)
    monkeypatch.setattr(Evaluator, 'architecture_gap', lambda s, a: [])
    return X.explore(_req('solid', 'kndx'), budget={'solid': {'screen': 24, 'full': 0}},
                     objectives=('loaded_mass', 'isp'), **ek)


KOTU = [_satir('v', 1.0, 999.0, 'violates', ['flux.initial: too high']),
        _satir('n', 0.5, 999.0, 'not_evaluated', ['grain.strain: none']),
        _satir('r', 0.1, 999.0, 'rejected', ['engine.refused: no'])]
IYI = [_satir('f', 10.0, 200.0), _satir('g', 12.0, 220.0),
       _satir('h', 13.0, 210.0)]


def test_excluded_candidates_never_reach_pareto_or_ranking(monkeypatch):
    r = _sahte_kesif(monkeypatch, KOTU + IYI,
                     weights={'loaded_mass': 1.0, 'isp': 1.0})
    girenler = {c['id'][0] for c in r['pareto'] + r['feasible']}
    assert girenler and not girenler & {'v', 'n', 'r'}
    assert not {s['id'][0] for s in r['ranking']['order']} & {'v', 'n', 'r'}
    assert {c['id'][0] for c in r['excluded']} >= {'v', 'n', 'r'}
    assert all(c['reasons'] and all(c['reasons']) for c in r['excluded'])
    # h, g tarafından baskılanıyor.
    assert 'h' not in {c['id'][0] for c in r['pareto']}


def test_no_weights_means_no_ranking(monkeypatch):
    r = _sahte_kesif(monkeypatch, IYI)
    assert r['ranking'] is None
    assert r['ranking_status'].startswith('not_requested')


def test_ranking_publishes_weights_formula_and_ranges(monkeypatch):
    r = _sahte_kesif(monkeypatch, IYI, weights={'loaded_mass': 3.0,
                                                'isp': 1.0})
    s = r['ranking']
    assert s['weights'] == {'loaded_mass': 3.0, 'isp': 1.0}
    assert 'sum_k' in s['formula']
    assert s['normalization_range'] == {'loaded_mass': [10.0, 12.0],
                                        'isp': [200.0, 220.0]}
    p = {x['id'][0]: x['weighted_distance'] for x in s['order']}
    assert p['f'] == pytest.approx(0.25) and p['g'] == pytest.approx(0.75)
    assert s['order'][0]['id'][0] == 'f'


def test_no_feasible_candidate_is_said_not_hidden(monkeypatch):
    r = _sahte_kesif(monkeypatch, KOTU, weights={'loaded_mass': 1.0,
                                                 'isp': 0.0})
    assert r['status'] == 'no_feasible_candidate' and r['pareto'] == []
    assert r['ranking'] is None and r['excluded_summary']
    assert r['warnings'][0]['code'] == \
        'warn.design_space.no_feasible_candidate'


@pytest.mark.parametrize('ek,alan', [
    (dict(objectives=()), 'objectives'),
    (dict(objectives=('beauty',)), 'objectives'),
    (dict(weights={'isp': 1.0}), 'weights.loaded_mass'),
    (dict(weights={'isp': -1.0, 'loaded_mass': 1.0}), 'weights.isp'),
    (dict(weights={'isp': 0.0, 'loaded_mass': 0.0}), 'weights'),
    (dict(weights={'isp': 1.0, 'loaded_mass': 1.0, 'length': 1.0}),
     'weights.length'),
    (dict(architectures=['solid|kndx|cube']), 'architectures')])
def test_bad_exploration_request_is_named(ek, alan):
    q = dict(objectives=('loaded_mass', 'isp'))
    q.update(ek)
    with pytest.raises(RequirementRejected) as e:
        X.explore(_req('solid', 'kndx'), **q)
    assert alan in {p['field'] for p in e.value.problems}


# --- Kısıtlar: motorun hükmü değişince hüküm değişir ------------------------

@pytest.fixture(scope='module')
def kati():
    """Gerçek KNDX BATES motoru, gereksinime boyutlandırılmış."""
    req = _req('solid', 'kndx')
    a = next(x for x in enumerate_architectures(req)
             if x.key == 'solid|kndx|bates')
    d = {'material': 'steel', 'chamber_pressure_bar': 40.0,
         'core_ratio': 0.45, 'insulation_thickness_mm': 5.0,
         'expansion_ratio': 6.0}
    satir = Evaluator(req).evaluate(a, d)
    assert satir['status'] == 'feasible', satir['reasons']
    r = run_engine('solid', satir['request'])
    return req, satir, r


def _koy(d, yol, v):
    for k in yol[:-1]:
        d = d[k]
    if v is KeyError:
        d.pop(yol[-1])
    else:
        d[yol[-1]] = v


SA = 'structural_analysis'


@pytest.mark.parametrize('yol,deger,kisit,hukum', [
    ((SA, 'case_analysis', 'safety_factor'), 1.99, 'structure.case', 'fail'),
    ((SA, 'case_analysis', 'safety_factor'), None, 'structure.case',
     'not_evaluated'),
    ((SA, 'case_analysis', 'safety_factor'), float('nan'), 'structure.case',
     'not_evaluated'),
    ((SA, 'end_cap_analysis', 'earned_safety_factor'), 0.5,
     'structure.end_cap', 'fail'),
    ((SA, 'case_analysis', 'model_validity_limit_exceeded'), True,
     'structure.validity', 'fail'),
    ((SA, 'case_analysis', 'model_validity_limit_exceeded'), None,
     'structure.validity', 'not_evaluated'),
    (('nozzle_flow_separation', 'separated'), True, 'nozzle.separation',
     'fail'),
    (('nozzle_flow_separation', 'status'), 'not_evaluated',
     'nozzle.separation', 'not_evaluated'),
    (('nozzle_material_analysis', 'verdict'), 'EXCEEDS_ALLOWABLE',
     'nozzle.material', 'fail'),
    (('nozzle_material_analysis', 'verdict'), None, 'nozzle.material',
     'not_evaluated'),
    ((SA, 'grain_structural', 'crack_propagation_risk'),
     'capability_exceeded', 'grain.strain', 'fail'),
    ((SA, 'grain_structural', 'crack_propagation_risk'),
     'not_determined_port_shape', 'grain.strain', 'not_evaluated'),
    (('design_summary', 'status'), 'NOT_CONVERGED', 'engine.design_status',
     'fail'),
    (('design_summary', 'status'), KeyError, 'engine.design_status',
     'not_evaluated'),
    (('design_warnings',), [{'code': 'warn.solid.x', 'severity':
                             'critical'}], 'engine.critical_warnings',
     'fail'),
    (('design_warnings',), [{'code': 'warn.solid.initial_mass_flux_high',
                             'severity': 'warning'}], 'flux.initial', 'fail'),
    (('design_warnings',), [{'code': 'warn.solid.port_to_throat_low',
                             'severity': 'warning'}],
     'grain.port_to_throat', 'fail'),
])
def test_engine_verdict_drives_the_constraint(kati, yol, deger, kisit, hukum):
    req, satir, r = kati
    bozuk = copy.deepcopy(r)
    _koy(bozuk, yol, deger)
    kis = K.evaluate('solid', bozuk, satir['metrics'], req)
    k = next(x for x in kis if x['name'] == kisit)
    assert k['status'] == hukum and k['reason'] and k['source']
    ozet = K.summarize(kis)
    assert ozet['status'] == ('violates' if hukum == 'fail'
                              else 'not_evaluated')
    assert any(n.startswith(kisit + ':') for n in ozet['reasons'])


@pytest.mark.parametrize('alan,carpan,kisit', [
    ('total_impulse_ns', 1.011, 'requirement.total_impulse'),
    ('total_impulse_ns', 0.989, 'requirement.total_impulse'),
    ('average_thrust_n', 1.2, 'requirement.thrust'),
    ('burn_time_s', 0.8, 'requirement.burn_time')])
def test_missing_the_requirement_is_a_violation(kati, alan, carpan, kisit):
    req, satir, r = kati
    m = dict(satir['metrics'])
    m[alan] = {'total_impulse_ns': req.total_impulse_ns, 'average_thrust_n':
               req.thrust_n, 'burn_time_s': req.burn_time_s}[alan] * carpan
    kis = K.evaluate('solid', r, m, req)
    assert next(x for x in kis if x['name'] == kisit)['status'] == 'fail'


def test_unpublished_mass_is_not_scored(kati):
    req, satir, r = kati
    m = dict(satir['metrics'], loaded_mass_kg=None)
    assert K.summarize(K.evaluate('solid', r, m, req))['status'] == \
        'not_evaluated'


def test_envelope_limits_are_applied(kati):
    _, satir, r = kati
    m = satir['metrics']
    for alan, deger in (('max_outer_diameter_m', m['outer_diameter_m']),
                        ('max_length_m', m['length_m']),
                        ('max_dry_mass_kg', m['dry_mass_kg']),
                        ('max_loaded_mass_kg', m['loaded_mass_kg'])):
        for oran, beklenen in ((1.001, 'feasible'), (0.999, 'violates')):
            req = _req('solid', 'kndx', **{alan: deger * oran})
            assert K.summarize(K.evaluate('solid', r, m, req))[
                'status'] == beklenen, (alan, oran)


def test_waiver_is_explicit_and_only_for_not_evaluated(kati):
    _, satir, r = kati
    req = _req('solid', 'kndx', accept_not_evaluated=['grain.strain'])
    b = copy.deepcopy(r)
    risk = (SA, 'grain_structural', 'crack_propagation_risk')
    _koy(b, risk, 'not_determined_port_shape')
    o = K.summarize(K.evaluate('solid', b, satir['metrics'], req))
    assert o['status'] == 'feasible' and o['waived'] == ['grain.strain']
    _koy(b, risk, 'capability_exceeded')       # ihlal kabul edilemez
    o = K.summarize(K.evaluate('solid', b, satir['metrics'], req))
    assert o['status'] == 'violates'


def test_empty_constraint_list_is_not_feasible():
    assert K.summarize([])['status'] == 'not_evaluated'


# --- Gerçek motor bağı ------------------------------------------------------

def test_solid_request_gives_the_same_numbers_on_the_solid_endpoint(kati):
    from hrma.app import app
    _, satir, _ = kati
    y = app.test_client().post('/calculate_solid', json=satir['request'])
    assert y.status_code == 200, y.get_data(as_text=True)[:400]
    j = y.get_json()
    m, _ = metrics_of('solid', j)
    for k in ('total_impulse_ns', 'burn_time_s', 'isp_s', 'loaded_mass_kg',
              'length_m', 'outer_diameter_m'):
        assert m[k] == satir['metrics'][k], k


def test_recheck_with_a_clean_engine_is_bit_identical(kati):
    req, satir, _ = kati
    t = recheck('solid', satir['request'], req)
    assert t['status'] == 'feasible'
    for k in ('total_impulse_ns', 'isp_s', 'loaded_mass_kg', 'length_m'):
        assert t['metrics'][k] == satir['metrics'][k]


def _sivi():
    req = _req('liquid', 'lox/rp1', thrust_n=25000.0, burn_time_s=30.0)
    a = next(x for x in enumerate_architectures(req)
             if x.key == 'liquid|lox/rp1|gas_generator|regenerative')
    d = {'material': 'cucrzr', 'chamber_pressure_bar': 50.0,
         'of_ratio': 1.9, 'expansion_ratio': 8.0, 'contraction_ratio': 4.0,
         'cooling_channel_fill': 1.0, 'liner_thickness_mm': 1.0,
         'cooling_channel_width_mm': 3.0}
    return req, a, {k: v for k, v in d.items() if k == 'material'
                    or k in {x.name for x in a.variables}}


def test_skipping_the_advice_scan_changes_no_number_and_matches_endpoint():
    from hrma.app import app
    req, a, d = _sivi()
    # Kullanıcının gördüğü satır son listeninkidir (çizilen kapak ve plaka)
    tam = Evaluator(req).evaluate(a, d, drawn=True)
    assert tam['status'] == 'feasible', tam['reasons']
    temiz = recheck('liquid', tam['request'], req)
    assert temiz['constraints'] == tam['constraints']
    assert temiz['metrics'] == {k: v for k, v in tam['metrics'].items()
                                if k != 'complexity'}
    y = app.test_client().post('/calculate_liquid', json=tam['request'])
    assert y.status_code == 200, y.get_data(as_text=True)[:400]
    m, _ = metrics_of('liquid', y.get_json())
    for k in ('total_impulse_ns', 'isp_s', 'loaded_mass_kg', 'length_m'):
        assert m[k] == tam['metrics'][k], k


def test_hybrid_candidate_delivers_the_impulse_and_ignores_the_cache():
    req = _req('hybrid', 'n2o/paraffin')
    a = next(x for x in enumerate_architectures(req)
             if x.key == 'hybrid|n2o/paraffin|1-port')
    d = {'material': 'aluminum_6061', 'chamber_pressure_bar': 27.5,
         'of_ratio': 7.0, 'initial_gox_kg_m2_s': 350.0,
         'expansion_ratio': 5.0}
    s = Evaluator(req).evaluate(a, d)
    assert s['status'] == 'feasible', s['reasons']
    m = s['metrics']
    assert m['total_impulse_ns'] == pytest.approx(30000.0,
                                                  rel=C.IMPULSE_REL_TOL)
    # Oksitleyici tankı kütlede, bir kez (3.1.0'dan beri motorun kalemi).
    tank, = [k for k in m['mass_items'] if k['key'] == 'tank_structure']
    assert tank['mass_kg'] > 0.0
    t = recheck('hybrid', s['request'], req)
    assert t['status'] == 'feasible'
    for k in ('total_impulse_ns', 'isp_s', 'loaded_mass_kg', 'length_m'):
        assert t['metrics'][k] == m[k], k


def test_solid_exploration_is_deterministic_and_feasible():
    req = _req('solid', 'knsb')
    q = dict(budget={'solid': {'screen': 18}})
    a, b = X.explore(req, **q), X.explore(req, **q)
    assert X.deterministic_view(a) == X.deterministic_view(b)
    assert a['pareto'] and a['status'] == 'ok'
    for c in a['pareto']:
        assert c['fidelity'] == 'full_engine'
        assert all(k['status'] in ('pass',) for k in c['constraints'])
    metin = X.deterministic_view(a).lower()
    for yasak in ('recommended design', 'best design', 'optimal design',
                  'önerilen tasarım', 'en iyi tasarım'):
        assert yasak not in metin


# --- Mimari sayımı ve yardımcılar -------------------------------------------

def test_architectures_without_engine_data_are_named_not_searched():
    req = _req('liquid', 'lox/ethanol')
    ev = Evaluator(req)
    for a in enumerate_architectures(req):
        assert ev.architecture_gap(a)[0].startswith('cycle.balance:')
    req = _req('solid', 'kndx')
    ev = Evaluator(req)
    bosluk = {a.options['grain_type']: ev.architecture_gap(a)
              for a in enumerate_architectures(req)}
    assert bosluk['bates'] == [] and bosluk['star'][0].startswith(
        'grain.strain:')


def test_only_permitted_propellants_are_enumerated():
    req = _req('hybrid', 'n2o/htpb')
    anahtar = [a.key for a in enumerate_architectures(req)]
    assert anahtar == ['hybrid|n2o/htpb|1-port', 'hybrid|n2o/htpb|4-port',
                       'hybrid|n2o/htpb|7-port']


def test_expansion_ratio_relation_matches_the_table_value():
    # Bağımsız denetim: süreklilik + izentropik Mach ile ε.
    g, pc, pe = 1.2, 50.0, 1.0
    M = math.sqrt(2 / (g - 1) * ((pc / pe) ** ((g - 1) / g) - 1))
    eps = (1 / M) * ((2 / (g + 1)) * (1 + (g - 1) / 2 * M * M)) ** (
        (g + 1) / (2 * (g - 1)))
    assert expansion_ratio_for(pc, pe, g) == pytest.approx(eps, rel=1e-12)


def test_decoded_variables_stay_inside_their_band():
    for sinif, itici in (('hybrid', 'n2o/htpb'), ('solid', 'kndx'),
                         ('liquid', 'lox/lh2')):
        for a in enumerate_architectures(_req(sinif, itici)):
            for u in (0.0, 0.3, 0.77, 1.0):
                d = a.decode([u] * len(a.variables))
                for v in a.variables:
                    lo, hi = v.bounds(d)
                    assert lo - 1e-9 <= d[v.name] <= hi + 1e-9, (a.key, v)


def test_bates_segment_rule():
    assert bates_segments(360.0, 75.0, 32.0) == 3   # 0,5·(3·75+32) = 128,5
    assert bates_segments(20.0, 100.0, 40.0) == 1


def test_engine_refusal_becomes_a_reason_not_a_crash():
    with pytest.raises(EngineRefused):
        run_engine('solid', {'grain_type': 'bates', 'propellant_type': 'kndx',
                             'chamber_diameter': 50.0, 'grain_length': 100.0,
                             'core_diameter': 60.0, 'chamber_pressure': 40.0,
                             'burn_rate_a': 0.005, 'burn_rate_n': 0.35})


def test_search_sees_the_violation_of_every_unsuitable_row():
    """Aramaya giden ihlal, satırın hükmünden gelir (mutasyon 16 kaçmıştı)."""
    class Sahte:
        satir = None

        def evaluate(self, a, d, *, screening=False):
            return self.satir
    req = _req('solid', 'kndx')
    a = enumerate_architectures(req)[:1]
    u = (0.5,) * len(a[0].variables)
    for satir, uygun in [(IYI[0], True)] + [(k, False) for k in KOTU]:
        ev = Sahte()
        ev.satir = satir
        f, g = X._ClassRun(ev, a, ('loaded_mass', 'isp'), False)(0, 0, u)
        assert (g == 0.0) is uygun
        assert f == [satir['metrics']['loaded_mass_kg'],
                     -satir['metrics']['isp_s']]


def test_unreachable_apogee_is_excluded_and_guides_the_search(kati):
    _, satir, r = kati
    q = dict(TEMEL, motor_classes=['solid'], propellants=['kndx'])
    for k in ('thrust_n', 'burn_time_s', 'liquid_combustion_efficiency_pct'):
        q.pop(k)
    req = parse_requirements(dict(q, mission=dict(
        payload_kg=1.0, apogee_m=10000.0, airframe_dry_mass_kg=2.0,
        body_diameter_m=0.1, drag_coefficient=0.4, launch_elevation_deg=85.0,
        launch_altitude_m=0.0, rail_length_m=3.0,
        min_liftoff_thrust_to_weight=5.0, max_liftoff_thrust_to_weight=9.0)))
    ihlal = []
    for tavan in (2000.0, 8000.0):
        m = dict(satir['metrics'], apogee_m=None, apogee_limit_m=tavan,
                 flight_reason='out of reach')
        o = K.summarize(K.evaluate('solid', r, m, req))
        assert o['status'] == 'not_evaluated'
        assert 'requirement.apogee: out of reach' in o['reasons']
        ihlal.append(o['total_violation'])
    assert ihlal[0] > ihlal[1] > 0.0
    for h, beklenen in ((9999.0, 'violates'), (10000.0, 'feasible'),
                        (10299.0, 'feasible'), (10301.0, 'violates')):
        m = dict(satir['metrics'], apogee_m=h)
        assert K.summarize(K.evaluate('solid', r, m, req))[
            'status'] == beklenen, h


def test_liquid_mass_balance_keeps_the_reserve_out_of_the_dry_mass():
    req, a, d = _sivi()
    m = Evaluator(req).evaluate(a, d)['metrics']
    rezerv = next(k['mass_kg'] for k in m['mass_items']
                  if k['key'] == 'reserve_propellant')
    assert rezerv > 0.0 and m['propellant_unburned_kg'] == rezerv
    assert m['loaded_mass_kg'] == pytest.approx(
        m['dry_mass_kg'] + rezerv + m['propellant_burned_kg'], rel=1e-12)
