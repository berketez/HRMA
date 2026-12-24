"""V310 HİBRİT-TANE: çok portlu yakıt bloğunun katısı ve STEP'i.

Ölçütler: ``docs/scofield/raw/OH/V310/hibrit-tane/kabul_olcutleri.md`` C1-C3.
"""

import copy
import math

import numpy as np
import pytest

from hrma.analysis import hybrid_port_geometry as hpg

pytest.importorskip('build123d')

from hrma.export import cad_hybrid_ports as chp  # noqa: E402
from hrma.export import motor_assembly as ma  # noqa: E402
from hrma.export.cad_solids import (CadSolidsError, KIND_BUILDERS,  # noqa: E402
                                    solid_volume_mm3)

MM = 1e-3
PI = math.pi
BOY = 0.2


def sekiller():
    return {
        'tek': hpg.single_circular(40 * MM, 100 * MM),
        'merkez6': hpg.circular_ring(6, 20 * MM, 35 * MM, 110 * MM, 16 * MM),
        'vagon6m': hpg.wagon_wheel(6, 50 * MM, 12 * MM, 20 * MM, 3 * MM,
                                   120 * MM, 16 * MM),
        'vagon8': hpg.wagon_wheel(8, 50 * MM, 12 * MM, 8 * MM, 3 * MM,
                                  120 * MM),
        'yildiz6': hpg.star(6, 35 * MM, 15 * MM, 2 * MM, 100 * MM),
        'yildiz5s': hpg.star(5, 35 * MM, 15 * MM, 0.0, 100 * MM),
        'ciftd': hpg.double_d(40 * MM, 20 * MM, 3 * MM, 100 * MM),
        'helis1': hpg.helical(30 * MM, 12 * MM, 150 * MM, 100 * MM),
        'helis2': hpg.helical(20 * MM, 18 * MM, 200 * MM, 100 * MM, 2),
    }


@pytest.fixture(scope='module')
def katilar():
    out = {}
    for ad, ps in sekiller().items():
        part = chp.fuel_grain_part(ps, BOY, 'htpb', x0_mm=50.0)
        out[ad] = (ps, part, chp.build_grain_solid(part))
    return out


@pytest.mark.parametrize('ad', sorted(sekiller()))
def test_solid_volume_matches_port_section(katilar, ad):
    """C1: beklenen hacim port kesitinden (``PortSet``), CAD kaydından
    değil."""
    ps, part, kati = katilar[ad]
    beklenen = ps.initial_fuel_area_m2() * BOY * 1e9
    assert kati.is_valid and len(kati.solids()) == 1
    assert solid_volume_mm3(kati) == pytest.approx(beklenen, rel=1e-6)
    assert part['volume_mm3'] == pytest.approx(beklenen, rel=1e-12)
    b = kati.bounding_box()
    assert (b.min.X, b.max.X) == pytest.approx((50.0, 250.0), abs=1e-6)


@pytest.mark.parametrize('ad', sorted(sekiller()))
def test_solid_occupies_the_section(katilar, ad):
    """Katının içi/dışı, ``polygons_m`` kesitiyle nokta nokta aynı."""
    from build123d import Vector
    from shapely.geometry import Point, Polygon
    ps, _part, kati = katilar[ad]
    R = ps.outer_radius_m * 1e3
    rng = np.random.default_rng(7)
    sayac = {True: 0, False: 0}
    for x in (3.0, 71.0, 160.0):
        halkalar = []
        for p in ps.ports:
            if p.kind == 'helical':
                nok = p.section_points(0.0, 720, x * MM)
                halkalar += [[(z.real * 1e3, z.imag * 1e3) for z in nok
                              * np.exp(2j * PI * j / p.count)]
                             for j in range(p.count)]
            else:
                halkalar += [[(y * 1e3, z * 1e3) for y, z in h]
                             for h in p.polygons_m(0.0)]
        port = [Polygon(h) for h in halkalar]
        for y, z in rng.uniform(-R, R, (40, 2)):
            nokta = Point(y, z)
            if abs(math.hypot(y, z) - R) < 0.2 or any(
                    g.exterior.distance(nokta) < 0.2 for g in port):
                continue
            yakit = math.hypot(y, z) < R and not any(
                g.contains(nokta) for g in port)
            assert kati.is_inside(Vector(50.0 + x, y, z)) == yakit, (x, y, z)
            sayac[yakit] += 1
    assert min(sayac.values()) >= 15


@pytest.mark.parametrize('ad', ['tek', 'merkez6', 'yildiz5s'])
def test_standard_primitives_use_the_shared_builder(katilar, ad):
    """C2: daire ve sivri yıldız bugünkü CAD v2 şemasından ve kurucusundan
    değişmeden geçer; plan hacmi de aynı."""
    _ps, part, kati = katilar[ad]
    assert ma.validate_geometry(part['geometry']) == []
    assert ma.part_volume_mm3(part) == pytest.approx(part['volume_mm3'],
                                                     rel=1e-12)
    ortak = KIND_BUILDERS['extrude_section'](part)
    assert ortak.volume == pytest.approx(kati.volume, rel=1e-12)


def test_part_record_matches_plan_fields(katilar):
    """Kayıt alanları ``build_plan`` H07 kaydının alanlarıyla aynı kümedir."""
    zorunlu = {'id', 'name', 'group', 'role', 'class', 'load_bearing',
               'material', 'color', 'drawn', 'geometry', 'dims', 'declared',
               'bbox_mm', 'face_tags', 'volume_mm3', 'volume_basis'}
    for _ps, part, _k in katilar.values():
        assert set(part) == zorunlu
        assert (part['id'], part['name']) == ('H07', 'fuel_grain')
        assert part['color'] == ma.ROLE_COLORS['propellant']
        assert all(d['source'].get('field') for d in part['dims'].values())
        r0, r1 = part['bbox_mm']['r_mm']
        assert 0.0 <= r0 < r1
    # En içteki yakıt: merkez portu yarıçapı, yıldızda vadi.
    r = {ad: k[1]['bbox_mm']['r_mm'][0] for ad, k in katilar.items()}
    assert r['merkez6'] == pytest.approx(8.0)
    assert r['yildiz5s'] == pytest.approx(15.0)
    assert r['yildiz6'] == pytest.approx(15.0, rel=1e-6)
    assert r['ciftd'] == 0.0 and r['vagon8'] == 0.0
    assert r['helis1'] > 0.0 and r['helis2'] == 0.0


def test_burned_section_solid():
    """Gerilemiş tane de çizilir; hacim farkı yanan yakıttır."""
    ps = sekiller()['vagon6m']
    w = {'slice': 4 * MM, 'center': 4.5 * MM}
    k0 = chp.build_grain_solid(chp.fuel_grain_part(ps, BOY, 'htpb'))
    k1 = chp.build_grain_solid(chp.fuel_grain_part(ps, BOY, 'htpb', webs=w))
    yanan = (ps.state(0.0).fuel_area_m2 - ps.state(w).fuel_area_m2) \
        * BOY * 1e9
    assert k0.volume - k1.volume == pytest.approx(yanan, rel=1e-9)
    with pytest.raises(hpg.PortGeometryError) as e:
        chp.grain_geometry(ps, BOY, webs=7 * MM)
    assert e.value.code == 'web_exceeded'


@pytest.mark.parametrize('ad', ['vagon6m', 'helis2', 'yildiz5s'])
def test_step_round_trip(katilar, ad, tmp_path):
    """C3: ad, adet, hacim."""
    from hrma.export.assembly_solids import read_step_leaves
    _ps, part, kati = katilar[ad]
    yol = str(tmp_path / f'{ad}.step')
    chp.write_grain_step(part, yol, motor_name='tane', solid=kati)
    okunan = read_step_leaves(yol)
    assert [k['name'] for k in okunan] == ['fuel_grain']
    assert okunan[0]['color'] == part['color']
    assert okunan[0]['volume_mm3'] == pytest.approx(part['volume_mm3'],
                                                    rel=1e-6)


@pytest.mark.parametrize('boz, ileti', [
    (lambda q: q['segments'][0]['points'][0].__setitem__(0, 1.0),
     'closed chain'),
    (lambda q: q['segments'].pop(), 'closed chain'),
    (lambda q: q['segments'][0].__setitem__('type', 'spline'), 'line'),
    (lambda q: q.__setitem__('type', 'blob'), 'primitive type'),
    (lambda q: q['segments'][1]['points'][0].__setitem__(0, float('nan')),
     'line'),
])
def test_bad_path_is_refused(boz, ileti):
    part = chp.fuel_grain_part(sekiller()['ciftd'], BOY, 'htpb')
    part = copy.deepcopy(part)
    boz(part['geometry']['ports'][0]['primitives'][0])
    with pytest.raises(CadSolidsError) as e:
        chp.build_grain_solid(part)
    assert e.value.code == 'part_geometry_invalid'
    assert ileti in str(e.value)


def test_wrong_solid_is_refused(monkeypatch):
    """Kapı: kurulan katı kaydın tarif ettiği şekil değilse ret."""
    part = chp.fuel_grain_part(sekiller()['ciftd'], BOY, 'htpb')
    gercek = chp._path_tool

    def kisa(q, a, b):
        return gercek(q, a, b - 5.0)
    monkeypatch.setattr(chp, '_path_tool', kisa)
    with pytest.raises(CadSolidsError) as e:
        chp.build_grain_solid(part)
    assert e.value.code == 'part_volume_mismatch'


@pytest.mark.parametrize('ad', ['helis1', 'helis2', 'vagon6m'])
def test_assembly_slabs_follow_the_port(katilar, ad):
    """Montaj modeline verilen (y, z) dilimleri katının gerçek kesitidir."""
    from build123d import Vector
    from shapely.geometry import Point, Polygon
    _ps, part, kati = katilar[ad]
    p = part['geometry']['ports'][0]
    alan = 0.0
    for q in p['primitives']:
        if q['type'] == 'circle':
            continue
        dilim = chp.section_slabs_mm(q, p['x0_mm'], p['x1_mm'])
        assert dilim[0][0] == p['x0_mm'] and dilim[-1][1] == pytest.approx(
            p['x1_mm'])
        alan = sum((b - a) * Polygon(n).area for a, b, n in dilim)
        assert alan == pytest.approx(chp.primitive_area_mm2(q) * BOY * 1e3,
                                     rel=2e-4)
        for a, b, n in dilim[::max(1, len(dilim) // 5)]:
            c = Polygon(n).centroid
            assert not kati.is_inside(Vector(0.5 * (a + b), c.x, c.y))
            assert Polygon(n).buffer(-0.3).contains(Point(c.x, c.y))


# --- V310 G3: motorun uyguladığı düzen → katı -----------------------------------
DUZENLER = {
    'halka6m': dict(shape='circular_ring', count=6, center_port_ratio=1.3,
                    residual_web_mm=2),
    'vagon6m': dict(shape='wagon_wheel', count=6, center_port_ratio=1,
                    fillet_radius_mm=3, residual_web_mm=2),
    'cift_d': dict(shape='double_d', fillet_radius_mm=3, residual_web_mm=2),
}


@pytest.fixture(scope='module')
def motorlar():
    import contextlib
    import io

    from hrma.engines.hybrid_rocket_engine import HybridRocketEngine
    o = {}
    for ad, d in DUZENLER.items():
        with contextlib.redirect_stdout(io.StringIO()):
            e = HybridRocketEngine(
                thrust=3000, burn_time=10, of_ratio=6, chamber_pressure=30,
                oxidizer_type='n2o', fuel_type='htpb', initial_gox=250,
                eta_c_star=0.89, port_layout=d)
            o[ad] = e.calculate(), e.rho_f
    return o


@pytest.mark.parametrize('ad', sorted(DUZENLER))
def test_solid_of_the_applied_layout_weighs_the_loaded_fuel(motorlar, ad):
    """Yayımlanan ölçülerden kurulan katı = motorun yüklediği yakıt."""
    motor, yogunluk = motorlar[ad]
    g = motor['grain_design']
    ps = chp.port_set_from_layout(g['port_layout'],
                                  g['grain_outer_diameter_mm'])
    kati = chp.build_grain_solid(chp.fuel_grain_part(
        ps, g['grain_length_mm'] * MM, 'htpb', x0_mm=0.0))
    # Tam montaj planına giden kesit aynı ilkellerdir.
    plan = chp.layout_section(g['port_layout'], g['grain_outer_diameter_mm'],
                              g['grain_length_mm'])
    kayit = chp.grain_geometry(ps, g['grain_length_mm'] * MM)
    assert plan['ports'][0]['primitives'] == kayit['ports'][0]['primitives']
    kutle = solid_volume_mm3(kati) * 1e-9 * yogunluk
    assert kutle == pytest.approx(motor['fuel_mass_loaded'], rel=1e-6)


@pytest.mark.parametrize('boz', [
    dict(shape='helical'), dict(dimensions={}), dict(shape=None)])
def test_broken_layout_record_is_refused(motorlar, boz):
    g = motorlar['vagon6m'][0]['grain_design']
    with pytest.raises(CadSolidsError):
        chp.port_set_from_layout(dict(g['port_layout'], **boz),
                                 g['grain_outer_diameter_mm'])
