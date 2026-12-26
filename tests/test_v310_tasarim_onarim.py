"""TASARIM UZAYI ONARIMI (C13) bekçileri: arama çekirdeği, ısıl başlangıç,
sürekli ihlal, tartılmayan kalemler, iki aşama ve iş arayüzü.

Ölçütler: docs/scofield/raw/OH/V310/tasarim-uzayi-onarim/OLCUT.md (koddan
önce commit'lendi). Uzun koşular kanıt dizinindeki ``olcum_onarim.py``de.
"""

import ast
import copy
import json
import math
import pathlib
import time

import numpy as np
import pytest

import hrma
from hrma.design_space import config as C
from hrma.design_space import constraints as K
from hrma.design_space import explorer as X
from hrma.design_space import jobs, mass_items
from hrma.design_space.candidates import (Evaluator, candidate_id,
                                          channel_count_for,
                                          enumerate_architectures,
                                          expansion_ratio_for, metrics_of,
                                          run_engine, thermal_starts,
                                          _liquid_request)
from hrma.design_space.nsga2 import (NSGA2, Repair, constrained_dominates,
                                     crowding, hypervolume_2d, ranks)
from hrma.design_space.requirements import (RequirementRejected,
                                            parse_requirements)

GG = 'liquid|lox/rp1|gas_generator|regenerative'
SIVI = dict(ambient_pressure_bar=1.01325, safety_factor=2.0,
            liquid_combustion_efficiency_pct=97.0, thrust_n=25000.0,
            burn_time_s=30.0, motor_classes=['liquid'],
            propellants=['lox/rp1', 'lox/methane', 'lox/lh2'])
KATI = dict(ambient_pressure_bar=1.01325, safety_factor=2.0, thrust_n=3000.0,
            burn_time_s=10.0, motor_classes=['solid'], propellants=['knsb'])


def _mimari(req, anahtar):
    return next(a for a in enumerate_architectures(req) if a.key == anahtar)


# --- NSGA-II ----------------------------------------------------------------

def test_no_module_imports_pymoo_or_cma():
    kok = pathlib.Path(hrma.__file__).parent
    for p in kok.rglob('*.py'):
        metin = p.read_text(encoding='utf-8')
        if 'pymoo' not in metin and 'cma' not in metin:
            continue
        for d in ast.walk(ast.parse(metin)):
            adlar = ([a.name for a in d.names] if isinstance(d, ast.Import)
                     else [d.module or ''] if isinstance(d, ast.ImportFrom)
                     else [])
            assert not {a.split('.')[0] for a in adlar} & {'pymoo', 'cma'}, p


def test_constrained_domination_three_cases():
    assert constrained_dominates((9, 9), 0.0, (1, 1), 0.1)
    assert not constrained_dominates((1, 1), 0.1, (9, 9), 0.0)
    assert constrained_dominates((9, 9), 0.1, (1, 1), 0.2)
    assert constrained_dominates((1, 2), 0.0, (1, 3), 0.0)
    assert not constrained_dominates((1, 3), 0.0, (2, 2), 0.0)


def test_ranks_agree_with_the_pairwise_definition():
    r = np.random.default_rng(3)
    F, G = r.random((40, 2)).round(1), np.maximum(r.random(40) - 0.5, 0)
    sira = ranks(F, G)
    kalan, k = set(range(40)), 0
    while kalan:
        cephe = {i for i in kalan if not any(constrained_dominates(
            F[j], G[j], F[i], G[i]) for j in kalan)}
        assert {i for i in range(40) if sira[i] == k} == cephe
        kalan -= cephe
        k += 1


def test_crowding_hand_value():
    d = crowding([(0, 4), (1, 2), (4, 0), (2, 1)])
    assert d[0] == d[2] == math.inf
    assert d[1] == pytest.approx(2 / 4 + 3 / 4)      # (2-0)/4 + (4-1)/4
    assert d[3] == pytest.approx(3 / 4 + 2 / 4)


def test_hypervolume_hand_value():
    assert hypervolume_2d([(1, 3), (2, 1), (3, 2), (9, 0)], (4, 4)) == \
        pytest.approx(3 * 1 + 2 * 2)


def _kos(f, n, k, nufus, butce, tohum):
    a = NSGA2(n, k, population=nufus, seed=tohum)
    s = 0
    while s < butce:
        q = a.ask()
        v = [f(x, c) for x, c in q]
        a.tell([u[0] for u in v], [u[1] for u in v])
        s += len(q)
    return a


def _zdt2(x, c):
    g = 1 + 9 * sum(x[1:]) / (len(x) - 1)
    return (x[0], g * (1 - (x[0] / g) ** 2)), 0.0


def test_nsga2_reaches_the_zdt2_front():
    """İçbükey cephe: turnuva yanlı seçerse nüfus f1 = 0'da çöker (ilk
    sürümün medyanı 0,412'ydi; aynı bütçede pymoo 0,511, analitik 0,543).
    Eşik N1 ölçütüdür: pymoo'nun %2 altı."""
    hv = sorted(hypervolume_2d(_kos(_zdt2, 30, (), 60, 9000, s).F,
                               (1.1, 1.1)) for s in (1, 2, 3))
    assert hv[1] > 0.98 * 0.511


def test_nsga2_is_bit_identical_for_a_seed_and_differs_between_seeds():
    def f(x, c):
        return (x[0] + c[0], 1 - x[0] + abs(x[1] - 0.3)), max(0.2 - x[0], 0)
    a, b, d = (_kos(f, 2, (3,), 12, 120, s) for s in (5, 5, 6))
    assert np.array_equal(a.X, b.X) and np.array_equal(a.K, b.K)
    assert not np.array_equal(a.X, d.X)
    assert np.all(a.G <= 0) and np.all((a.X >= 0) & (a.X <= 1))


def test_repair_reaches_a_narrow_feasible_ball():
    def g(x):
        return max(0.0, math.dist(x, (0.83, 0.22, 0.61)) - 0.05)
    es = Repair((0.5, 0.5, 0.5), 0.15, 1, 8)
    en = min(min(v) for v in ([g(x) for x in q] for q in _nesil(es, g, 40)))
    assert en == 0.0


def _nesil(es, g, n):
    for _ in range(n):
        q = es.ask()
        assert all(0.0 <= v <= 1.0 for x in q for v in x)
        yield q
        es.tell([g(x) for x in q])


# --- Arama akışı ------------------------------------------------------------

def test_starts_are_evaluated_first_and_the_budget_is_kept():
    gorulen = []

    def ev(i, m, u):
        gorulen.append((i, u))
        return (u[0], 1 - u[0]), 0.0
    X.search(2, [1, 1], [2, 2], ev, 2, 40, 9, population=8,
             starts=[[(0, (0.11, 0.22))], []])
    assert gorulen[0] == (0, (0.11, 0.22))
    assert len(gorulen) == 40 and len(set(gorulen)) == 40


def test_hopeless_architecture_does_not_eat_the_sampling_budget():
    say = {0: 0, 1: 0}

    def ev(i, m, u):
        say[i] += 1
        return (u[0], u[1]), (C.EARLY_DROP_VIOLATION + 1 if i == 0 else 0.0)
    X.search(2, [1, 1], [2, 2], ev, 2, 40, 9, population=8,
             starts=[[(0, (0.1, 0.1))], [(0, (0.1, 0.1))]])
    pay = int(C.STRATIFIED_FRACTION * 40) // 2       # eşit pay: 12
    assert say[0] < pay <= say[1]


def test_deep_stage_needs_one_to_three_known_architectures():
    req = parse_requirements(KATI)
    for secim, neden in ((None, 'out_of_band'), ([], 'out_of_band'),
                         (list('abcd'), 'out_of_band'),
                         (['solid|knsb|cube'], 'unknown_value')):
        with pytest.raises(RequirementRejected) as e:
            X.explore(req, stage='deep', architectures=secim)
        assert e.value.problems[0]['reason'] == neden
    with pytest.raises(RequirementRejected) as e:
        X.explore(req, stage='best')
    assert e.value.problems[0]['field'] == 'stage'


def test_deep_stage_starts_from_the_scan_and_never_gets_heavier():
    req = parse_requirements(KATI)
    b = {'solid': {'screen': 14, 'repair': 0}}
    genis = X.explore(req, budget=b)
    k = 'solid|knsb|bates'
    bas = [{'architecture': r['architecture'], 'variables': r['variables']}
           for r in genis['feasible'] if r['architecture'] == k]
    # Taramanın bütün uygunlarına hem başlangıç payında (bütçenin
    # ``STRATIFIED_FRACTION`` kadarı) hem son listede yer olsun; dar bütçede
    # en hafifler kalır (aşağıdaki ikinci hüküm).
    n = math.ceil(len(bas) / X.C.STRATIFIED_FRACTION)
    derin = X.explore(req, stage='deep', architectures=[k],
                      budget={'solid': dict(b['solid'], screen=n, full=n)},
                      start_points=bas)
    kimlik = {r['id'] for r in derin['feasible']}
    assert {r['id'] for r in genis['feasible']
            if r['architecture'] == k} <= kimlik

    def hafif(r):
        return min(x['metrics']['loaded_mass_kg'] for x in r['feasible']
                   if x['architecture'] == k)
    assert hafif(derin) <= hafif(genis)
    assert derin['method']['stage'] == 'deep'
    assert 'FOUND' in derin['method']['result_meaning']


def test_start_points_are_really_evaluated():
    """Verilen nokta aramanın kendi üreteceği bir nokta değildir (mutasyon
    10 bu yüzden kaçmıştı)."""
    req = parse_requirements(KATI)
    a = _mimari(req, 'solid|knsb|bates')
    d = {'material': 'aluminum', 'chamber_pressure_bar': 32.5,
         'core_ratio': 0.37, 'insulation_thickness_mm': 6.5,
         'expansion_ratio': 5.0}
    r = X.explore(req, stage='deep', architectures=[a.key],
                  budget={'solid': {'screen': 4, 'repair': 0}},
                  start_points=[{'architecture': a.key, 'variables': d}])
    kimlik = {x['id'] for x in r['feasible'] + r['excluded']}
    assert candidate_id(a, d) in kimlik


def test_cancel_raises_and_publishes_nothing():
    say = {'n': 0}

    def dur():
        say['n'] += 1
        return say['n'] > 3
    with pytest.raises(X.Cancelled):
        X.explore(parse_requirements(KATI), cancelled=dur)
    assert say['n'] == 4


# --- Isıl başlangıç, değişkenler --------------------------------------------

def test_encode_is_the_inverse_of_decode():
    for a in enumerate_architectures(parse_requirements(SIVI)):
        d = a.decode([0.37] * len(a.variables))
        m, u = a.encode(d)
        assert a.decode(u, m) == d, a.key


def test_rp1_starts_give_a_design_the_engine_accepts():
    """Kuruma pay verilmez: filmsiz LOX/RP-1 yalnız düşük basınçta soğur.
    Arama oradan ve film soğutmalı bölgeden başlar; ilk noktayı motor uygun
    bulur (3.1.0)."""
    req = parse_requirements(SIVI)
    a = _mimari(req, GG)
    assert 'film_cooling_percent' in {v.name for v in a.variables}
    t = [a.decode(u, m) for m, u in thermal_starts(a)]
    assert len(t) >= 3 and t[0]['film_cooling_percent'] == 0
    assert max(d['film_cooling_percent'] for d in t) >= 10
    for d in t:
        assert 30 <= d['chamber_pressure_bar'] <= 45
        q = _liquid_request(a, d, req, 25000., 30.)
        assert q['film_cooling_percent'] == d['film_cooling_percent']
    assert Evaluator(req).evaluate(a, t[0])['status'] == 'feasible'


def test_cooled_chamber_searches_geometry_and_the_request_carries_it():
    a = _mimari(parse_requirements(SIVI), GG)
    adlar = {v.name for v in a.variables}
    assert {'contraction_ratio', 'cooling_channel_fill',
            'liner_thickness_mm'} <= adlar
    from hrma.design_space.candidates import (CHANNEL_SECTION_IS_INPUT,
                                              _liquid_request)
    assert ('cooling_channel_width_mm' in adlar) is CHANNEL_SECTION_IS_INPUT
    d = dict(a.decode([0.5] * len(a.variables)), cooling_channel_fill=0.6)
    q = _liquid_request(a, d, parse_requirements(SIVI), 25e3, 30.0)
    assert q['contraction_ratio'] == d['contraction_ratio']
    assert q['chamber_wall_thickness'] == d['liner_thickness_mm']
    assert q['cooling_channels'] >= 4
    ablatif = _mimari(parse_requirements(SIVI),
                      'liquid|lox/rp1|pressure_fed|ablative')
    assert 'contraction_ratio' not in {v.name for v in ablatif.variables}


def test_channel_count_estimate_fits_the_real_throat():
    """Kestirim motorun ölçtüğü sığma sınırını aşmaz, ona yakındır."""
    req = parse_requirements(SIVI)
    a = _mimari(req, GG)
    d = dict(a.decode([0.5] * len(a.variables)), chamber_pressure_bar=52.0,
             of_ratio=1.9, expansion_ratio=8.0, cooling_channel_fill=0.95,
             liner_thickness_mm=1.0)
    if 'cooling_channel_width_mm' in d:
        d['cooling_channel_width_mm'] = 3.0
    s = Evaluator(req).evaluate(a, d)
    r = run_engine('liquid', s['request'], advice=False)
    uy = r['cooling_system']['channel_count_fit']
    assert uy['status'] == 'fits' and uy['n_used'] == s['request'][
        'cooling_channels']
    assert uy['n_used'] >= 0.85 * uy['n_max']
    assert channel_count_for(25e3, dict(d, cooling_channel_fill=1.0),
                             1.013) is None


# --- Sürekli ihlal ----------------------------------------------------------

def _uyari(kod, **pr):
    return {'code': kod, 'severity': 'critical', 'params': pr}


def test_critical_violation_falls_as_the_wall_cools():
    def g(T):
        return K.critical_violation([_uyari(
            'warn.liquid.solved_wall_above_allowable', solved_K=T,
            allowable_K=773.0)])
    assert g(1043.0) > g(900.0) > g(780.0) > 0.0
    assert g(900.0) == pytest.approx(C.CRITICAL_BASE + 900 / 773 - 1)
    # Metin olarak yayımlanan sayı da okunur.
    assert K.critical_violation([_uyari(
        'warn.liquid.solved_wall_above_melting', solved_K='1387',
        melting_K='1349')]) == pytest.approx(C.CRITICAL_BASE + 38 / 1349)


def test_unmeasurable_critical_warning_counts_one_and_none_is_zero():
    assert K.critical_violation([_uyari('warn.liquid.unknown')]) == 1.0
    assert K.critical_violation([]) == 0.0
    w = dict(_uyari('warn.liquid.unknown'), superseded_by='x')
    assert K.critical_violation([w]) == 0.0


def test_distance_table_names_exist_in_the_engine():
    """Motor bir uyarıyı ya da parametresini yeniden adlandırırsa kırmızı."""
    from hrma.engines import liquid_rocket_engine as L
    metin = pathlib.Path(L.__file__).read_text(encoding='utf-8')
    for kod, (a, b) in K.CRITICAL_DISTANCE.items():
        assert f"'{kod}'" in metin, kod
        for ad in (a, b):
            assert f'{ad}=' in metin or f"'{ad}'" in metin, (kod, ad)


# --- Tartılmayan kalemler ---------------------------------------------------

@pytest.fixture(scope='module')
def basincli():
    req = parse_requirements(SIVI)
    a = _mimari(req, 'liquid|lox/rp1|pressure_fed|ablative')
    s = Evaluator(req).evaluate(a, {
        'material': 'inconel_625', 'chamber_pressure_bar': 15.0,
        'of_ratio': 2.2, 'expansion_ratio': 5.0})
    return s, run_engine('liquid', s['request'], advice=False)


def test_bottle_mass_matches_a_hand_calculation(basincli):
    """Elle: V = γ·P_t·V_p / (P_s − P_min) (Sutton 6-1 ailesi, ideal gaz),
    küre, t = p·r / 2σ."""
    from hrma.data.materials_db import get_material
    k = mass_items.bottle_shell_kg(0.1, 200e5)
    r = (3 * 0.1 / (4 * math.pi)) ** (1 / 3)
    t = 200e5 * r / (2 * k['allowable_pa'])
    rho = get_material('titanium_6al4v')['density']
    assert k['mass_kg'] == pytest.approx(
        rho * 4 * math.pi * r * r * t * (1 + t / r + (t / r) ** 2 / 3),
        rel=1e-9)
    assert k['allowable_pa'] < get_material(
        'titanium_6al4v')['yield_strength'] / 2
    s, r_ = basincli
    kalem = {x['key']: x for x in mass_items.pressurant(r_)[0]}
    v = 0.0
    for ad in ('oxidizer_tank', 'fuel_tank'):
        t_ = r_['propellant_tanks'][ad]
        p = t_['structural']['pressure_rating'] * 1e5
        v_p = t_['propellant_data']['volume_required'] * 1e-3 / 0.95
        v += (5 / 3) * p * v_p / (200e5 - 1.1 * p)
    # Ürün gerçek gaz yoğunluğuyla boyutlar; ideal gaz elle hesabı ±%12.
    hacim = float(kalem['pressurant_bottle']['basis'].split(', ')[1]
                  .split(' L')[0]) * 1e-3
    assert hacim == pytest.approx(v, rel=0.12)


def test_every_added_item_is_in_the_mass_with_its_basis(basincli):
    s, r = basincli
    k = {x['key']: x for x in s['metrics']['mass_items']}
    for ad in ('injector_plate', 'pressurant_bottle', 'pressurant_gas'):
        assert k[ad]['mass_kg'] > 0.0 and k[ad]['basis']
    # Astar bir kez sayılır: motorun kendi kuru kütlesinde kalemi varsa burada
    # ayrıca eklenmez (T9 yaması 06).
    motorda = ((r['component_sizing'].get('component_masses') or {}).get(
        'ablative_liner'))
    burada = [ad for ad in k if ad.startswith('ablative_liner')]
    assert (motorda is not None and motorda > 0.0) != bool(burada), (
        motorda, burada)
    m = s['metrics']
    assert m['loaded_mass_kg'] == pytest.approx(
        sum(x['mass_kg'] for x in m['mass_items'])
        + m['propellant_burned_kg'], rel=1e-12)
    # Tartılan kalem "tartılmadı" listesinde durmaz.
    yok = {x['key'] for x in m['mass_not_included']}
    assert not yok & {'injector_assembly', 'injector_plate',
                      'pressurant_bottle'}


def test_unweighable_item_is_named_not_zeroed(basincli):
    _, r = basincli
    b = copy.deepcopy(r)
    b['feed_system']['pressurization']['type'] = 'mystery gas'
    b['injection_system'].pop('injector_design_detail')
    kalem, yok = mass_items.added_items('liquid', b)
    adlar = {x['key']: x['reason'] for x in yok}
    assert {'injector_plate', 'pressurant_bottle'} <= set(adlar)
    assert all(adlar.values())
    assert not {'injector_plate', 'pressurant_bottle'} & {
        x['key'] for x in kalem}
    m, _v = metrics_of('liquid', b)
    assert {'injector_plate', 'pressurant_bottle'} <= {
        x['key'] for x in m['mass_not_included']}


def test_injector_weighed_by_the_engine_is_not_counted_twice(basincli):
    _, r = basincli
    b = copy.deepcopy(r)
    b['component_sizing']['component_masses']['injector_assembly'] = 3.0
    assert 'injector_plate' not in {
        x['key'] for x in mass_items.added_items('liquid', b)[0]}


def test_mission_sizing_survives_a_mass_step():
    """Kalkış itki/ağırlığı 4'te kütle, itki 17,1 kN dolayında basamak atlıyor
    (levha kalınlığı, tam sayı kanal); eski döngü iki yaka arasında salınıp
    apojeyi tutturamıyor, uygun tasarımı eliyordu."""
    q = {k: v for k, v in SIVI.items() if k not in ('thrust_n', 'burn_time_s')}
    req = parse_requirements(dict(q, mission=dict(
        payload_kg=10.0, apogee_m=100000.0, airframe_dry_mass_kg=20.0,
        body_diameter_m=0.2, drag_coefficient=0.45,
        launch_elevation_deg=87.0, launch_altitude_m=0.0, rail_length_m=6.0,
        min_liftoff_thrust_to_weight=4.0, max_liftoff_thrust_to_weight=15.0)))
    a = _mimari(req, GG)
    # Filmsiz LOX/RP-1 kurumsuz cidarla (3.1.0) 43 bar'da sınırı aşıyor;
    # nokta 30 bar, O/F 1,6 ve 1 mm kanaldadır.
    d = dict(a.decode([0.5] * len(a.variables)), chamber_pressure_bar=30.0,
             of_ratio=1.6, expansion_ratio=6.0, contraction_ratio=4.0,
             cooling_channel_fill=1.0, liner_thickness_mm=0.5,
             liftoff_thrust_to_weight=4.0)
    if 'cooling_channel_width_mm' in d:
        d['cooling_channel_width_mm'] = 1.0
    m = Evaluator(req).evaluate(a, d)['metrics']
    assert 100000.0 <= m['apogee_m'] <= 103000.0
    assert m['liftoff_thrust_to_weight'] == pytest.approx(4.0, rel=0.1)


def test_autogenous_pressurization_has_no_bottle(basincli):
    _, r = basincli
    b = copy.deepcopy(r)
    b['feed_system']['pressurization']['type'] = 'autogenous'
    assert mass_items.pressurant(b) == ([], [])


@pytest.mark.parametrize('p_a', [0.0, 0.3])
def test_requirement_is_read_at_its_own_ambient(p_a):
    """Vakum gereksiniminde uçuş bloğu itki yayımlamaz (deniz seviyesinde
    akış ayrılır); eskiden her vakum adayı "itki yok" diye eleniyordu."""
    req = parse_requirements(dict(SIVI, ambient_pressure_bar=p_a))
    a = _mimari(req, GG)
    d = dict(a.decode([0.5] * len(a.variables)), chamber_pressure_bar=52.0,
             of_ratio=1.9)
    s = Evaluator(req).evaluate(a, d)
    assert s['metrics']['total_impulse_ns'] == pytest.approx(750e3, rel=1e-9)
    assert not any(n.startswith('requirement') for n in s['reasons'])


def test_solid_vacuum_requirement_is_not_solved_at_sea_level():
    q = dict(KATI, thrust_n=3000.0, propellants=['kndx'])
    d = {'material': 'steel', 'chamber_pressure_bar': 40.0,
         'insulation_thickness_mm': 5.0, 'expansion_ratio': 10.0}
    isp, istek = {}, {}
    for p in (1.01325, 0.0):
        req = parse_requirements(dict(q, ambient_pressure_bar=p))
        s = Evaluator(req).evaluate(_mimari(req, 'solid|kndx|end_burner'), d)
        isp[p], istek[p] = s['metrics']['isp_s'], s['request']
        # E6: motor 0 kPa'yı kendisi çözer; istek kırpılmaz, not gerekmez.
        assert s['request']['atm_pressure'] == p * 100.0
        assert 'ambient_note' not in s
    # B24 (23 Ara): eski beklenti (oran > 1,2) ölü değişkenden doğuyordu:
    # d'deki 10'luk oran motora ulaşmıyor, vakumda nozul ayrıca büyüyordu.
    # Artık iki koşuda da aynı nozul var; vakum kazancı yalnız basınç itkisidir:
    # ΔIsp = p_a·A_e·t_b / (m·g0) = 23,62 s. Motorun C_F çapası (CEA) ortamın
    # en iyi oranında kurulduğu için ölçülen 23,96 s'dir (%1,4).
    from hrma.design_space.candidates import run_engine
    r = run_engine('solid', istek[1.01325])
    assert r['expansion_ratio'] == pytest.approx(10.0, rel=1e-9)
    a_e = math.pi / 4.0 * (r['exit_diameter'] / 1000.0) ** 2
    kazanc = (101325.0 * a_e * r['burn_time']
              / (r['propellant_mass'] * 9.80665))
    # 24 Ara akşamı: aday motor formunun kayıplarıyla çözülür. C_F'yi küçülten
    # çarpan (nozul verimi) basınç itkisine de uygulanır; motorun kuralıdır.
    from hrma.design_space.config import SOLID_FORM_EFFICIENCIES as E
    carpan = E['nozzle_efficiency']
    assert isp[0.0] - isp[1.01325] == pytest.approx(kazanc * carpan, rel=0.02)


def test_pump_fed_engine_carries_the_mass_relation_next_to_its_mass():
    req = parse_requirements(dict(SIVI, ambient_pressure_bar=0.0,
                                  thrust_n=73400.0, burn_time_s=450.0))
    a = _mimari(req, 'liquid|lox/lh2|expander|regenerative')
    d = dict(a.decode([0.5] * len(a.variables)), chamber_pressure_bar=33.0,
             of_ratio=5.0, expansion_ratio=61.0)
    m = Evaluator(req).evaluate(a, d)['metrics']
    k = m['engine_mass_cross_check']
    assert k['status'] == 'ok'
    assert k['low_kg'] < k['dry_mass_kg'] < k['high_kg']
    # 3.1.0 (karar B28-3): motorun kütlesi kalemlerinin toplamıdır; bu aday
    # aralıkların ortasındaki kanalla (2 mm, 170 m/s → 10 mm derin bakır
    # kaburgalar) RL10'dan ağırdır. Yayımlanmış motorların debisine bağlı
    # bağıntı ayrı alandadır ve çizimden bağımsızdır: RL10A-3'ün yayımlanan
    # kuru kütlesi (Sutton 9. baskı Tablo 11-2, 132 kg) onun aralığındadır.
    from hrma.analysis.engine_mass_model import load_records
    yay = [r['dry_mass_kg'] for r in load_records()['engines']
           if r['id'] == 'RL10A-3']
    b = k['relation']
    assert b['status'] == 'ok'
    assert yay and b['low_kg'] < yay[0] < b['high_kg']
    assert b['dry_mass_kg'] == pytest.approx(yay[0], rel=0.1)
    # Adayın motor kalemi motorun kendi toplamıdır (ikinci kural yok).
    motor = next(x['mass_kg'] for x in m['mass_items']
                 if x['key'] == 'engine_dry')
    assert motor == pytest.approx(k['dry_mass_kg'], rel=1e-9)
    assert m['cooling']['allowable_k'] == 773.0      # CuCrZr kaydı
    # Denetim satırıdır, kütleye girmez.
    assert 'engine_mass_cross_check' not in {x['key'] for x in
                                             m['mass_items']}


def test_pressurant_gas_is_the_one_the_engine_publishes(basincli):
    """E6: gazı motor seçer (LOX tankı helyum ister); tartı onu DEĞİŞTİRMEZ.
    Motor azot yayımlarsa (kullanıcı seçimi) azot tartılır."""
    _, r = basincli
    assert r['feed_system']['pressurization']['type'] == 'helium'
    he = {x['key']: x for x in mass_items.pressurant(r)[0]}
    b = copy.deepcopy(r)
    b['feed_system']['pressurization']['type'] = 'gaseous_nitrogen'
    n2 = {x['key']: x for x in mass_items.pressurant(b)[0]}
    assert he['pressurant_gas']['basis'].startswith('helium:')
    assert n2['pressurant_gas']['basis'].startswith('nitrogen:')
    # Mol kütlesi oranı 28,0/4,0 = 7; gerçek gaz sapması bandı.
    oran = n2['pressurant_gas']['mass_kg'] / he['pressurant_gas']['mass_kg']
    assert 5.0 < oran < 9.0


# --- İş arayüzü -------------------------------------------------------------

def test_job_result_equals_the_direct_call_and_progress_is_counted():
    j = jobs.start({'requirement': KATI, 'seed': 11})
    sayac = []
    while not j.wait(0.2):
        s = j.snapshot()
        assert s['result'] is None
        sayac.append(s['progress']['evaluated'])
    s = j.snapshot()
    assert s['state'] == 'done', s['message']
    assert sayac == sorted(sayac) and max(sayac) > 0
    assert s['progress']['evaluated'] <= s['progress']['budget']
    dogrudan = X.explore(parse_requirements(KATI), seed=11)
    assert X.deterministic_view(s['result']) == \
        X.deterministic_view(json.loads(json.dumps(dogrudan,
                                                   default=X._json)))


def test_cancelled_job_stops_quickly_without_a_result():
    j = jobs.start({'requirement': dict(SIVI)})
    time.sleep(1.0)
    t = time.monotonic()
    assert j.cancel() is True
    assert j.wait(10.0) and time.monotonic() - t < 10.0
    s = j.snapshot()
    assert s['state'] == 'cancelled' and s['result'] is None


@pytest.mark.parametrize('ek,alan', [
    (dict(stage='deep'), 'architectures'),
    (dict(stage='deep', architectures=['x']), 'architectures'),
    (dict(seed=1.5), 'seed'), (dict(seed=True), 'seed'),
    (dict(objectives=['beauty']), 'objectives'),
    (dict(architectures='all'), 'architectures'),
    (dict(start_points=[{'architecture': 'solid|knsb|bates',
                         'variables': {}}]), 'start_points'),
    (dict(command='rm'), 'command'), (dict(requirement=None), '(root)')])
def test_bad_job_body_is_named_before_a_process_starts(monkeypatch, ek, alan):
    monkeypatch.setattr(jobs, 'ProcessJob', None)
    with pytest.raises(RequirementRejected) as e:
        jobs.start({'requirement': KATI, **ek})
    assert alan in {p['field'] for p in e.value.problems}


def test_expansion_relation_is_monotonic_for_the_throat_estimate():
    e = [expansion_ratio_for(1.0, r) for r in (0.5, 0.1, 0.01, 0.001)]
    assert e == sorted(e)
