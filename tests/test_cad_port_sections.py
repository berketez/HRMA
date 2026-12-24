"""CAD dalga 2 · CV-11 — tane port kesiti çözücünün kesitidir.

Kabul ölçütleri: ``docs/scofield/raw/OH/V308/cad-dalga2/kabul_olcutleri.md``
§2. Beklenen sayılar çözücünün yayımladığı alanlardan (``propellant_mass``,
``density``, ``fuel_mass_loaded``) ve çözücünün kendi kesit kurucularından
gelir. Bu dosya docs/ kanıtını OKUMAZ.
"""

import copy
import math

import pytest

from hrma.export import cad_solids as cs
from hrma.export import motor_assembly as ma
from hrma.export.motor_assembly import build_plan, validate_geometry

#: Kütle eşitliği bandı (kabul ölçütü 2.2).
KUTLE_BANT = 1e-6
#: Katı ⟷ plan hacmi (kabul ölçütü 2.4).
HACIM_BANT = 1e-9

TANELER = {
    'star': {'grain_type': 'star'},
    'wagon_wheel': {'grain_type': 'wagon_wheel'},
    'finocyl': {'grain_type': 'finocyl', 'fin_count': 4, 'fin_width': 5,
                'fin_length': 8, 'finned_length_fraction': 0.4},
    'slotted': {'grain_type': 'slotted', 'slot_count': 4, 'slot_width': 5,
                'slot_depth': 8},
    'end_burner': {'grain_type': 'end_burner'},
}


@pytest.fixture
def occ():
    pytest.importorskip('build123d')


class _Kosu(dict):
    def __missing__(self, ad):
        from hrma.app import app
        from tests.support.form_defaults import form_yuku
        from tests.test_example_projects import HEADERS, load_example_doc
        c = app.test_client()
        if ad == 'hybrid4':
            y = form_yuku('hybrid', load_example_doc('hybrid')['inputs']
                          ['fields'])
            y['port_count'] = 4
            r = c.post('/calculate', json=y, headers=HEADERS)
        else:
            y = form_yuku('solid', load_example_doc('solid')['inputs']
                          ['fields'])
            y.update(TANELER[ad])
            r = c.post('/calculate_solid', json=y, headers=HEADERS)
        assert r.status_code == 200, r.get_data(as_text=True)[:300]
        self[ad] = r.get_json()
        return self[ad]


@pytest.fixture(scope='module')
def kosu():
    return _Kosu()


def _tane(plan):
    return next(p for p in plan['parts'] if p['id'] in ('S05', 'H07'))


def _yok(plan):
    assert not [p for p in plan['parts'] if p['id'].startswith('S05')]
    return next(n for n in plan['not_modelled'] if n['id'] == 'S05')


@pytest.mark.parametrize('ad', sorted(TANELER))
def test_kati_kutlesi_cozucunun_itici_kutlesi(occ, kosu, ad):
    y = kosu[ad]
    p = _tane(build_plan(y, 'solid'))
    k = cs.KIND_BUILDERS[p['geometry']['kind']](p)
    assert k.is_valid and len(k.solids()) == 1
    assert p['volume_basis'] == 'exact'
    assert abs(k.volume / p['volume_mm3'] - 1.0) <= HACIM_BANT
    # Çözücü daireyi 192-384 kenarlı çokgenle okur: gerçek daire en çok
    # (2π²/3)/n² kadar farklıdır (n: çevre kenar sayısı), port/tane oranıyla
    # küçülür. Yıldız ve uçtan yananda daire yoktur: tam eşitlik.
    n = {'star': None, 'end_burner': None, 'wagon_wheel': 192}.get(ad, 384)
    bant = KUTLE_BANT if n is None else 2.0 * math.pi ** 2 / 3.0 / n ** 2
    assert abs(k.volume * 1e-9 * y['density'] / y['propellant_mass']
               - 1.0) <= bant


@pytest.mark.parametrize('ad', ['star', 'wagon_wheel', 'finocyl', 'slotted'])
def test_ilkeller_cozucu_poligonunu_verir(kosu, ad):
    """Plan ilkellerinin birleşimi = çözücünün başlangıç port çokgeni: plan
    dairesi çözücünün parça sayısıyla çokgenlenince alan aynı çıkar ve bu
    alandan itici kütlesi ≤ 1e-6 doğrulanır (kabul ölçütü 2.1-2.2)."""
    from shapely.geometry import Point, Polygon
    y = kosu[ad]
    geo = _tane(build_plan(y, 'solid'))['geometry']
    parca = 48 if ad == 'wagon_wheel' else 96
    v = math.pi * geo['outer_radius_mm'] ** 2 * (geo['x1_mm'] - geo['x0_mm'])
    for port in geo['ports']:
        sekil = None
        for q in port['primitives']:
            s = (Point(q['center_mm']).buffer(q['r_mm'], quad_segs=parca)
                 if q['type'] == 'circle' else Polygon(q['points_mm']))
            sekil = s if sekil is None else sekil.union(s)
        v -= sekil.area * (port['x1_mm'] - port['x0_mm'])
    assert abs(v * 1e-9 * y['density'] / y['propellant_mass'] - 1.0) \
        <= KUTLE_BANT


def test_finocyl_kanatlari_arka_ucta(kosu):
    y = kosu['finocyl']
    p = _tane(build_plan(y, 'solid'))
    duz, kanat = p['geometry']['ports']
    gd = y['grain_design']
    assert len(duz['primitives']) == 1
    assert len(kanat['primitives']) == 1 + gd['fin_count']
    assert kanat['x1_mm'] == p['geometry']['x1_mm']
    assert kanat['x1_mm'] - kanat['x0_mm'] == pytest.approx(
        gd['finned_length_mm'], abs=1e-9)
    assert p['dims']['fin_position']['source']['rule'] == \
        'FINOCYL_FIN_POSITION_RULE'


def test_hibrit_coklu_port(occ, kosu):
    y = kosu['hybrid4']
    m = y['motor']
    p = _tane(build_plan(m, 'hybrid', injector=y.get('injector')))
    k = cs.KIND_BUILDERS['extrude_section'](p)
    ilk = p['geometry']['ports'][0]['primitives']
    assert len(ilk) == m['port_count'] == 4
    for q in ilk:
        assert 2.0 * q['r_mm'] == pytest.approx(
            m['port_diameter_initial'] * 1000.0, abs=1e-9)
    # Çözücünün tane dış çapı "son port zarfı"dır: son çapta web = 0.
    ds = m['port_diameter_final'] * 1000.0
    R = p['geometry']['outer_radius_mm']
    r = math.hypot(*ilk[0]['center_mm'])
    assert R - r - ds / 2.0 == pytest.approx(0.0, abs=1e-6)
    assert math.dist(ilk[0]['center_mm'], ilk[1]['center_mm']) - ds == \
        pytest.approx(0.0, abs=1e-6)
    assert k.volume * 1e-9 * 920.0 == pytest.approx(m['fuel_mass_loaded'],
                                                    rel=KUTLE_BANT)
    # Son çap taneye sığmıyorsa port çizilmez.
    z = copy.deepcopy(m)
    z['grain_design']['port_diameter_final_mm'] *= 1.05
    n = next(n for n in build_plan(z, 'hybrid')['not_modelled']
             if n['id'] == 'H07')
    assert n['reason_code'] == 'fit_failed'


@pytest.mark.parametrize('boz, kod', [
    (lambda g: g['grain_design'].update(grain_type='dogbone'),
     'gate_refused'),
    (lambda g: g['grain_design'].update(grain_type='<img src=x>'),
     'gate_refused'),
    (lambda g: g.update(grain_type='bates'), 'gate_refused'),
    (lambda g: g['grain_design'].pop('point_depth'), 'field_missing'),
    (lambda g: g['grain_design'].update(point_depth=0.0),
     'field_not_positive'),
])
def test_cizilemeyen_kesit_duz_boru_olmaz(kosu, boz, kod):
    g = copy.deepcopy(kosu['star'])
    g['motor_geometry'].pop('grain_design', None)   # tek kopya kalsın
    g['motor_geometry'].pop('grain_type', None)
    g.pop('grain_type')
    boz(g)
    p = build_plan(g, 'solid')
    assert p['status'] == 'ok'
    n = _yok(p)
    assert n['reason_code'] == kod
    assert '<img' not in n['reason']


@pytest.mark.parametrize('boz', [
    lambda g: g.update(x1_mm=g['x0_mm']),
    lambda g: g.update(outer_radius_mm=float('nan')),
    lambda g: g.update(ports=[]),
    lambda g: g['ports'][0].update(x1_mm=g['x1_mm'] + 1.0),
    lambda g: g['ports'][0]['primitives'][0].update(type='spline'),
    lambda g: g['ports'][0]['primitives'][0].update(r_mm=1e4),
    lambda g: g.update(section_axes=['z', 'y']),
])
def test_bozuk_kesit_kaydi_ret(boz):
    g = {'kind': 'extrude_section', 'profile_axes': ['x', 'r'],
         'profile_rz_mm': [[0.0, 5.0], [10.0, 5.0], [10.0, 20.0],
                           [0.0, 20.0]],
         'edge_tags': [[], [], [], []], 'section_axes': ['y', 'z'],
         'x0_mm': 0.0, 'x1_mm': 10.0, 'outer_radius_mm': 20.0,
         'ports': [{'x0_mm': 0.0, 'x1_mm': 10.0, 'primitives': [
             {'type': 'circle', 'center_mm': [0.0, 0.0], 'r_mm': 5.0}]}]}
    assert validate_geometry(g) == []
    boz(g)
    assert validate_geometry(g) != []


def test_kapali_bicimi_olmayan_birlesim_alani_uydurulmaz():
    d = {'type': 'circle', 'center_mm': [0.0, 0.0], 'r_mm': 5.0}
    e = {'type': 'circle', 'center_mm': [3.0, 0.0], 'r_mm': 5.0}
    with pytest.raises(ma.AssemblyPlanError):
        ma.port_area_mm2([d, e])
