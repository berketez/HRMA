"""Film soğutma delikleri enjektör plakasında (V310/Y3, T3-B04).

Beklentiler çözümün kendi alanından (``injection_system.film_holes``), OCC
katısından, STEP'ten geri okunan yüzeyden ve elle kurulan geometriden gelir.
"""

import contextlib
import copy
import functools
import io
import json
import math

import pytest

BASE = dict(motor_name='E', fuel_type='rp1', oxidizer_type='lox',
            mixture_ratio=2.3, nozzle_expansion_ratio=8, burn_time=10,
            max_burn_duration=60, combustion_efficiency=97,
            contraction_ratio=4, characteristic_length=1.1, safety_factor=2.5,
            injector_type='impinging', engine_cycle='gas_generator',
            chamber_material='inconel_718',
            injector_material='inconel_718')
FILM = dict(cooling_type='film_cooling', film_cooling_percent=8)
CASES = {
    'film_10kN': dict(BASE, **FILM, thrust=10e3, chamber_pressure=30,
                      feed_pressure=45),
    'film_25kN': dict(BASE, **FILM, thrust=25e3, chamber_pressure=50,
                      feed_pressure=75),
    # Sık halkalı plaka (örnek motorun hacmi): dış halka film oluğuna yer
    # açmak için içeri çekilir; çekilmezse oluk yakıt orifisine girerdi.
    'film_tight': dict(BASE, **FILM, thrust=25e3, chamber_pressure=50,
                       feed_pressure=75, injector_elements=100,
                       injector_pressure_drop=20, mixture_ratio=2,
                       characteristic_length=1.2,
                       discharge_coefficient=0.7),
    # Halkayı içeri çekmek deseni fazla zayıflatır: galeri kalır, film
    # nedeniyle eksik listesine geçer.
    'film_crowded': dict(BASE, **FILM, thrust=25e3, chamber_pressure=50,
                         feed_pressure=75, injector_elements=100,
                         injector_pressure_drop=20),
    # Galerisi sığmayan plaka: film beslenemez.
    'film_200kN': dict(BASE, **FILM, thrust=200e3, chamber_pressure=50,
                       feed_pressure=75),
    'no_film': dict(BASE, thrust=25e3, chamber_pressure=50, feed_pressure=75,
                    cooling_type='regenerative', chamber_material='cucrzr'),
}
DRAWN = ['film_10kN', 'film_25kN', 'film_tight']


@functools.lru_cache(maxsize=None)
def _json(name):
    from hrma.app import app
    with contextlib.redirect_stdout(io.StringIO()):
        r = app.test_client().post('/calculate_liquid', json=CASES[name])
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    return json.dumps(r.get_json())


@functools.lru_cache(maxsize=None)
def _plan(name):
    from hrma.export.assembly_full import size_full_motor
    return size_full_motor(json.loads(_json(name)), 'liquid')


def _plate(plan):
    return next((p for p in plan['parts'] if p['id'] == 'L01'), None)


def _groups(plate):
    out = {}
    for h in plate['geometry']['holes']:
        out.setdefault(h.get('purpose') or h['circuit'], []).append(h)
    return out


@pytest.mark.parametrize('name', DRAWN)
def test_film_ring_has_the_solved_count_and_diameter(name):
    f = json.loads(_json(name))['injection_system']['film_holes']
    g = _groups(_plate(_plan(name)))
    assert len(g['film_cooling_hole']) == 1
    h = g['film_cooling_hole'][0]
    assert h['n'] == f['count'] and h['d_mm'] == f['diameter_mm']
    # SP-8124 s. 88: cidara 25-35 derece; delik dışa gider.
    assert 25.0 <= -h['incline_deg'] <= 35.0


@pytest.mark.parametrize('name', ['film_25kN', 'film_tight'])
def test_step_plate_opens_main_plus_film_holes_on_the_hot_face(name,
                                                              tmp_path):
    """STEP geri okunur: sıcak yüzdeki ağız sayısı = ana + film (+ eksendeki
    ateşleyici deliği). Hacim kapalı biçimle aynı: hiçbir takım başka ete
    girmiyor."""
    build123d = pytest.importorskip('build123d')
    from hrma.export.assembly_mass import part_moments
    from hrma.export.assembly_model import build_models
    from hrma.export.assembly_solids import (_adaptive_volume,
                                             build_part_solid)
    plan = _plan(name)
    m = build_models(plan, drop_invalid=True)['L01']
    solid = build_part_solid(m)[0]
    path = str(tmp_path / 'L01.step')
    build123d.export_step(solid, path)
    back = build123d.import_step(path).solids()[0]
    t = _plate(plan)['dims']['thickness_mm']['value']
    g = _groups(_plate(plan))
    main = sum(h['n'] for c in ('oxidizer', 'fuel') for h in g[c])
    film = json.loads(_json(name))['injection_system']['film_holes']
    hot = [f for f in back.faces()
           if f.geom_type == build123d.GeomType.PLANE
           and abs(f.center().X - t) < 1e-6]
    mouths = sum(len(f.inner_wires()) for f in hot)
    axis = 1 if _plate(plan)['dims'].get('centre_opening_mm') else 0
    assert mouths == main + film['count'] + axis
    # Film delikleri doğru çapta (silindir yüzü).
    small = [f for f in back.faces()
             if f.geom_type == build123d.GeomType.CYLINDER
             and abs(f.radius - film['diameter_mm'] / 2.0) < 1e-4]
    assert len(small) == film['count']
    moments, _notes = part_moments(m)
    assert _adaptive_volume(solid) == pytest.approx(moments.V, rel=1e-8)


@pytest.mark.parametrize('name', DRAWN)
def test_film_path_is_connected_and_leaves_metal(name):
    """Galeri -> besleme -> oluk -> film deliği, elle geometriyle."""
    p = _plate(_plan(name))
    g, d = _groups(p), {k: v['value'] for k, v in p['dims'].items()}
    R, t = d['outer_diameter_mm'] / 2.0, d['thickness_mm']
    hole, feed = g['film_cooling_hole'][0], g['film_feed_passage'][0]
    x1 = t - d['film_groove_lip_mm']
    x0 = x1 - d['film_groove_width_mm']
    r_g = R - d['film_groove_depth_mm']
    # Besleme çevre galerisinin tabanından oluğun arka yüzüne.
    a0 = p['fuel_gallery']['grooves_r_mm'][0][0]
    assert feed['x_mm'] == pytest.approx(x0)
    assert x0 - feed['depth'] == pytest.approx(d['gallery_layer_mm'])
    assert feed['ring_r_mm'] - feed['d_mm'] / 2.0 >= max(a0, r_g)
    assert feed['ring_r_mm'] + feed['d_mm'] / 2.0 <= R - 0.9
    # Film deliği oluktan başlar, sıcak yüzde plakanın içinde biter.
    back = hole['ring_r_mm'] + hole['depth'] * math.tan(
        math.radians(hole['incline_deg']))
    assert back - hole['d_mm'] >= r_g and hole['ring_r_mm'] < R
    assert hole['depth'] / math.cos(math.radians(hole['incline_deg'])) \
        >= 4.0 * hole['d_mm']
    # Besleme delikleri dış yakıt orifislerinin arasında, yarım adım kaçık.
    outer = max(g['fuel'], key=lambda h: h['ring_r_mm'])
    assert feed['n'] % outer['n'] == 0
    assert (feed['phase_deg'] - outer['phase_deg']) % (
        360.0 / outer['n']) == pytest.approx(180.0 / feed['n'])
    # Oluğun ucundaki yakıt orifisine en az 0,5 mm.
    z = d['film_groove_lip_mm'] + d['film_groove_width_mm']
    edge = outer['ring_r_mm'] + z * math.tan(math.radians(
        outer['incline_deg'])) + outer['d_mm'] / 2.0 / math.cos(
        math.radians(outer['incline_deg']))
    assert r_g - edge >= 0.5


def test_outer_ring_moves_in_only_when_the_groove_needs_it():
    """Sık halkalı plakada dış yakıt orifisi filmsizken kenara daha yakın;
    filmde oluğa en az 0,5 mm kalacak kadar içeride (elle, yukarıdaki
    sınama). Seyrek plakada yer zaten var: desen filmsiz desenle aynı."""
    from hrma.analysis.part_injector_plate import size_parts

    def outer(name, film):
        y = copy.deepcopy(json.loads(_json(name)))
        if not film:
            del y['injection_system']['film_holes']
        r = size_parts(y, 'liquid', {'parts': []})
        return max(h['ring_r_mm'] for h in _groups(_plate(r))['fuel'])
    assert outer('film_tight', True) < outer('film_tight', False) - 0.5
    assert outer('film_25kN', True) == outer('film_25kN', False)


def test_plate_keeps_its_gallery_when_the_film_ring_does_not_fit():
    plan = _plan('film_crowded')
    p = _plate(plan)
    assert 'fuel_gallery' in p
    assert 'film_cooling_hole' not in _groups(p)
    n = {q['id']: q for q in plan['not_modelled']}
    assert 'rim gallery' in n['L01-film-holes']['reason']
    assert 'L01-fuel-gallery' not in n


def test_no_part_overlaps_with_the_film_ring_drawn():
    from hrma.export.assembly_interference import check_interference
    from hrma.export.assembly_model import build_models
    r = check_interference(build_models(_plan('film_25kN'),
                                        drop_invalid=True))
    assert r['ok'] is True, [q for q in r['pairs']
                             if q['verdict'] == 'interference']


def test_feed_holes_enter_the_ligament_check():
    """Verim, besleme ⟷ ana orifis bağını da görür: iki takımın en küçüğü,
    delikler tek tek sayılarak (kaba kuvvet)."""
    plan = _plan('film_25kN')
    p, g = _plate(plan), _groups(_plate(plan))
    lig = plan['checks']['L01_ligament']['pattern_efficiency']
    feed = g['film_feed_passage'][0]
    bore = p['dims']['thickness_mm']['value'] - p['dims'][
        'counterbore_depth_mm']['value']
    en = 1.0

    def points(h, r, d):
        return [(r * math.cos(a), r * math.sin(a), d) for a in (
            math.radians(h['phase_deg'] + 360.0 * i / h['n'])
            for i in range(h['n']))]
    F = points(feed, feed['ring_r_mm'], feed['d_mm'])
    for c in ('oxidizer', 'fuel'):
        for h in g[c]:
            r = h['ring_r_mm'] + bore * math.tan(math.radians(
                h['incline_deg']))
            for y, z, d in points(h, r, 1.5 * h['d_mm']):
                for u, v, e in F:
                    en = min(en, 1.0 - (d + e) / (2.0 * math.hypot(
                        y - u, z - v)))
    assert lig <= en + 1e-9


def test_groove_section_keeps_the_target_safety_factor():
    """Oluğun hizasında kalan et, gereken etin altında değil (elle:
    kalınlık - galeri katmanı - oluk - dudak)."""
    for name in DRAWN:
        plan = _plan(name)
        d = {k: v['value'] for k, v in _plate(plan)['dims'].items()}
        c = plan['checks']['L01_film_holes']
        left = d['thickness_mm'] - d['gallery_layer_mm'] - d[
            'film_groove_width_mm'] - d['film_groove_lip_mm']
        assert left >= c['edge_required_mm'] * (1.0 - 1e-9)
        # Emniyet t ile karesel: hedef x (kalan / gereken)²; plakanın yazdığı
        # emniyet bu kesitinkini aşmaz.
        by_hand = 2.5 * (left / c['edge_required_mm']) ** 2
        cases = plan['checks']['L01_strength']['load_cases']
        groove = min(q['groove_section_safety_factor']
                     for q in cases.values() if q['target'] == 2.5)
        assert groove == pytest.approx(by_hand, rel=1e-3)
        for q in cases.values():
            assert q['safety_factor'] <= q['groove_section_safety_factor']


def test_edge_metal_is_the_clamped_plate_requirement():
    """Oluk kesitinde gereken et, elle: ankastre plaka kenar gerilmesi
    0,75 q a²/(eta t²) = akma/2,5 (Roark 11.2/10b)."""
    from hrma.data.materials_db import get_material
    plan = _plan('film_25kN')
    c = plan['checks']['L01_film_holes']
    case = plan['checks']['L01_strength']['load_cases']['start_shutdown']
    a = _plate(plan)['dims']['outer_diameter_mm']['value'] / 2.0
    sy = get_material('inconel_718')['yield_strength'] / 1e6
    assert case['yield_strength_MPa'] == pytest.approx(sy, rel=0.02)
    need = a * math.sqrt(0.75 * case['load_bar'] / 10.0 * 2.5 / (
        c['feed_ligament_efficiency'] * case['yield_strength_MPa']))
    assert c['edge_required_mm'] == pytest.approx(need, rel=1e-3)


def test_film_that_cannot_be_fed_is_named():
    plan = _plan('film_200kN')
    assert 'film_cooling_hole' not in _groups(_plate(plan))
    n = {q['id']: q for q in plan['not_modelled']}['L01-film-holes']
    assert n['reason_code'] == 'fit_failed'
    assert 'film' in n['reason'] and 'gallery' in n['reason']
    block = json.loads(_json('film_200kN'))['injector_plate_structural'][
        'film_holes']
    assert block['status'] == 'not_drawn' and block['drawn'] == 0
    assert block['reason'] in n['reason']


@pytest.mark.parametrize('name', DRAWN)
def test_published_plate_is_the_drawn_plate(name):
    q = json.loads(_json(name))['injector_plate_structural']
    d = _plate(_plan(name))['dims']
    assert q['plate_thickness_mm'] == pytest.approx(
        d['thickness_mm']['value'])
    assert q['film_holes']['status'] == 'drawn'
    assert q['film_holes']['drawn'] == d['film_hole_count']['value']


def test_film_that_does_not_fit_an_entered_plate_is_named():
    from hrma.analysis.part_injector_plate import size_parts
    y = copy.deepcopy(json.loads(_json('film_25kN')))
    y['injector_design']['plate_thickness_mm'] = 18.0
    y['injector_design']['plate_thickness_source'] = 'user'
    r = size_parts(y, 'liquid', {'parts': []})
    n = {q['id']: q for q in r['not_modelled']}['L01-film-holes']
    assert '18 mm' in n['reason'] and 'film groove' in n['reason']


def test_motor_without_film_keeps_its_plate_and_says_nothing():
    plan = _plan('no_film')
    g = _groups(_plate(plan))
    assert not {'film_cooling_hole', 'film_feed_passage'} & set(g)
    assert not any('film' in n['id'] for n in plan['not_modelled'])
    assert 'L01_film_holes' not in plan['checks']


def test_published_plate_volume_is_the_drawn_metal():
    from hrma.analysis.part_injector_plate import published_plate
    from hrma.export.assembly_full import _head_takes_jacket_material
    from hrma.export.assembly_mass import part_moments
    from hrma.export.assembly_model import build_models
    y = json.loads(_json('film_10kN'))
    out = published_plate(_head_takes_jacket_material(y), 'liquid')
    models = build_models(_plan('film_10kN'), drop_invalid=True)
    V = sum(part_moments(m)[0].V for i, m in models.items()
            if i == 'L01' or i.startswith('L01-cover-'))
    assert out['plate_volume_mm3'] == pytest.approx(V, rel=1e-6)
    assert out['film_holes']['drawn'] == y['injection_system'][
        'film_holes']['count']
