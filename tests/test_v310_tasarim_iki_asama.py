"""Tasarım uzayında katı kütlesi iki aşamalı (3.1.0, G4).

Eleme motorun örnekleme kipiyle koşar: itki, süre ve hükümler tam motorla
aynıdır, kuru kütle kestirimdir. Son listedeki her aday çizilen motordan
tartılır; ``/calculate_solid`` aynı isteğe aynı kütleyi verir.
"""

import pytest

from hrma.app import app
from hrma.design_space import candidates as CD
from hrma.design_space import config as C
from hrma.design_space import constraints as K
from hrma.design_space import explorer as X
from hrma.design_space.requirements import parse_requirements

GEREK = dict(ambient_pressure_bar=1.01325, safety_factor=2.0, thrust_n=1300.0,
             burn_time_s=2.3, motor_classes=['solid'],
             propellants=['kndx', 'knsb'])


@pytest.fixture(scope='module')
def req():
    return parse_requirements(GEREK)


@pytest.fixture(scope='module')
def sonuc(req):
    return X.explore(req, budget={'solid': {'screen': 14, 'full': 4}})


def test_son_liste_cizilen_motorla(sonuc):
    assert sonuc['status'] == 'ok' and sonuc['feasible']
    for r in sonuc['feasible']:
        assert r['fidelity'] == 'full_engine'
        assert r['metrics']['mass_source'] == 'drawn_assembly'
        assert 'undrawn_parts_estimate' not in {
            k['key'] for k in r['metrics']['mass_items']}


def test_son_liste_motor_ucuyla_ayni_kutle(sonuc):
    """T2: istek gövdesi olduğu gibi uca verilir; kuru ve dolu kütle aynı."""
    istemci = app.test_client()
    for r in sorted(sonuc['feasible'],
                    key=lambda r: r['metrics']['loaded_mass_kg'])[:2]:
        y = istemci.post('/calculate_solid', json=r['request'])
        assert y.status_code == 200, y.get_json()
        m = y.get_json()['design_summary']['masses']
        assert r['metrics']['dry_mass_kg'] == pytest.approx(
            m['dry_mass_kg'], rel=1e-9)
        assert r['metrics']['loaded_mass_kg'] == pytest.approx(
            m['total_mass_kg'], rel=1e-9)


def test_eleme_kosusu_ayni_performans_ve_hukum(req, sonuc):
    """Kestirim yalnız kütlededir: itki, süre ve her kısıt hükmü aynı."""
    q = sonuc['feasible'][0]['request']
    tam = CD.run_engine('solid', q)
    hizli = CD.run_engine('solid', q, screening=True)
    for ad in ('average_thrust', 'burn_time', 'total_impulse',
               'propellant_mass', 'throat_diameter'):
        assert tam[ad] == hizli[ad], ad

    # Arka birleşim yalnız çizilen motorda boyutlanır; eleme koşusu onu
    # sormaz, tam koşu sorar.
    def hukum(r, tarama):
        h = [(k['name'], k['status']) for k in K.engine_constraints(
            'solid', r, req, screening=tarama)]
        assert ('structure.aft_joint' in dict(h)) is not tarama
        return [k for k in h if k[0] != 'structure.aft_joint']
    assert hukum(tam, False) == hukum(hizli, True)
    assert hizli['design_summary']['masses']['inert_breakdown'][
        'source'] == 'estimate'


def test_kestirim_adiyla_ve_gercege_yakin(req, sonuc):
    """Elemenin kestirimi ayrı kalemdedir. Sıralama aracıdır; örneklenen
    adaylarda çizilen kütlenin yarısı ile iki katı arasında kalmalı."""
    ev = CD.Evaluator(req)
    mimari = {a.key: a for a in CD.enumerate_architectures(req)}
    assert ev.calibrate_solid(mimari['solid|kndx|bates']) is None
    for r in sonuc['feasible']:
        k = ev.evaluate(mimari[r['architecture']], r['variables'],
                        screening=True)
        assert k['fidelity'] == 'screening'
        assert k['metrics']['mass_source'] == 'estimate'
        assert 'undrawn_parts_estimate' in {
            q['key'] for q in k['metrics']['mass_items']}
        oran = k['metrics']['dry_mass_kg'] / r['metrics']['dry_mass_kg']
        assert 0.5 < oran < 2.0


def test_iki_kosu_ayni(req, sonuc):
    b = X.explore(req, budget={'solid': {'screen': 14, 'full': 4}})
    assert X.deterministic_view(b) == X.deterministic_view(sonuc)


def test_katida_itki_ve_sure_payi_yuzde_bir(sonuc):
    assert C.thrust_time_tol('solid') == pytest.approx(0.01)
    assert C.thrust_time_tol('hybrid') == C.thrust_time_tol('liquid') == 0.10
    for r in sonuc['feasible']:
        m = r['metrics']
        assert m['average_thrust_n'] == pytest.approx(1300.0, rel=0.0101)
        assert m['burn_time_s'] == pytest.approx(2.3, rel=0.0101)


def test_tam_kosu_son_listeyle_sinirli(sonuc):
    """Montaj yalnız son liste ve bir ölçek motoru için kurulur."""
    m = sonuc['method']
    assert m['engine_runs']['solid'] <= 4 + 4
    assert m['screening_runs']['solid'] > m['engine_runs']['solid']


@pytest.mark.parametrize('sinif, itici', [
    ('hybrid', 'n2o/htpb'), ('solid', 'kndx'), ('liquid', 'lox/rp1')])
def test_gorevde_alt_uctan_baslar(sinif, itici):
    """Kalkış itki/ağırlığının alt ucu her mimaride denenir (C13'ün 431
    kg'lık noktası orada; aralığın üst ucu sürüklemeyle ağırlaşır)."""
    q = parse_requirements(dict(
        ambient_pressure_bar=1.01325, safety_factor=2.0,
        liquid_combustion_efficiency_pct=97.0, motor_classes=[sinif],
        propellants=[itici], mission=dict(
            payload_kg=10.0, apogee_m=1e5, airframe_dry_mass_kg=20.0,
            body_diameter_m=0.2, drag_coefficient=0.45,
            launch_elevation_deg=87.0, launch_altitude_m=0.0,
            rail_length_m=6.0, min_liftoff_thrust_to_weight=4.0,
            max_liftoff_thrust_to_weight=15.0))
        if sinif == 'liquid' else dict(
            ambient_pressure_bar=1.01325, safety_factor=2.0,
            motor_classes=[sinif], propellants=[itici], mission=dict(
                payload_kg=2.0, apogee_m=3000.0, airframe_dry_mass_kg=5.0,
                body_diameter_m=0.16, drag_coefficient=0.45,
                launch_elevation_deg=87.0, launch_altitude_m=0.0,
                rail_length_m=4.0, min_liftoff_thrust_to_weight=4.0,
                max_liftoff_thrust_to_weight=15.0)))
    for a in CD.enumerate_architectures(q):
        n = [a.decode(u, m) for m, u in CD.thermal_starts(a)]
        assert n and all(d['liftoff_thrust_to_weight'] == 4.0 for d in n)
