"""Tank STL'si STEP ile aynı deliği ve ağız borusunu taşır (Y9-4)."""
import json
import math
import os

import numpy as np
import pytest

trimesh = pytest.importorskip('trimesh')

from hrma.analysis import tank_mass_properties as tmp  # noqa: E402
from hrma.export.cad_export import TankCADGenerator, tank_stl_name  # noqa: E402
from hrma.export.cad_visualization import (  # noqa: E402
    tank_geometry_arguments, tank_shell_geometry_mm, tank_shell_mesh_mm)

AGIZ = {'inlet': dict(name='inlet', end='top', drawn=True, reason=None,
                      inner_diameter_mm=25.0, wall_mm=3.0, length_mm=75.0),
        'outlet': dict(name='outlet', end='bottom', drawn=True, reason=None,
                       inner_diameter_mm=32.5, wall_mm=3.0, length_mm=97.5)}


def _kart(tip, agizlar):
    """Gövde ve başlık eti farklı bir tank kartı (mm, litre)."""
    m = tmp.tank_meridian(tip, radius_m=200.0, wall_m=3.0, head_m=5.0,
                          equivalent_length_m=900.0)
    return {'dimensions': {'diameter': 400.0, 'length': m.inner_length_m,
                           'wall_thickness': 3.0, 'head_type': tip,
                           'head_thickness_mm': 5.0,
                           'volume': m.inner_volume_m3 / 1e6},
            'ports': agizlar}


def _ag(kart, n=60):
    geo = tank_shell_geometry_mm('fuel_tank', **tank_geometry_arguments(kart['dimensions']))
    return geo, tank_shell_mesh_mm(geo, n, kart['ports'])


def _isin_kesisimi(ag, y0, z0=1e-3):
    """x eksenine koşut (y0, z0) ışınının deldiği üçgen sayısı."""
    a, b, c = (ag.triangles[:, i, 1:] - (y0, z0) for i in range(3))
    s = np.array([p[:, 0] * q[:, 1] - p[:, 1] * q[:, 0]
                  for p, q in ((a, b), (b, c), (c, a))])
    return int(((s > 0).all(axis=0) | (s < 0).all(axis=0)).sum())


@pytest.mark.parametrize('tip', ['ellipsoidal_2_1', 'hemispherical'])
def test_delik_acik_ve_hacim_kapali_bicimle(tip):
    """Kâhin: delik diski düşen, borusu eklenen kabuk (kapalı biçim)."""
    geo, dolu = _ag(_kart(tip, None))
    _, g = _ag(_kart(tip, list(AGIZ.values())))
    assert g.is_watertight and g.is_volume and g.euler_number == 0      # iki uçtan delik
    cokgen = 60 / (2 * math.pi) * math.sin(2 * math.pi / 60)
    fark = 0.0
    for p in AGIZ.values():
        ri, w = p['inner_diameter_mm'] / 2, p['wall_mm']
        fark += math.pi * (-ri ** 2 * 5.0                               # delinen başlık eti
                           + ((ri + w) ** 2 - ri ** 2) * p['length_mm'])
    # borunun dibi eğri başlığa oturur: düz diskten sapma borunun %3'ünden az
    assert (g.volume - dolu.volume) / cokgen == pytest.approx(fark, rel=0.03)
    # eksende uçtan uca boşluk: delik yarıçapının 0,9'undaki ışın metale değmez
    # (kesişim sayısı elle: ``mesh.contains`` rtree ister, CI'da yoktur)
    assert _isin_kesisimi(g, 0.9 * 12.5) == 0
    assert _isin_kesisimi(dolu, 0.9 * 12.5) == 4                        # iki başlık, ikişer yüz
    assert g.bounds[1, 0] - g.bounds[0, 0] == pytest.approx(
        geo['x_max_mm'] - geo['x_min_mm'] + 75.0 + 97.5, abs=1e-6)


def test_agiz_yoksa_ag_eskisinin_aynisi():
    kart = _kart('ellipsoidal_2_1', None)
    _, a = _ag(kart, 30)
    for p in ([], [dict(AGIZ['inlet'], drawn=False)]):
        _, b = _ag(dict(kart, ports=p), 30)
        assert np.array_equal(a.vertices, b.vertices) and np.array_equal(a.faces, b.faces)


def test_gecersiz_agiz_sessizce_atlanmaz():
    for alan, deger in (('inner_diameter_mm', float('nan')), ('wall_mm', 0.0),
                        ('inner_diameter_mm', 250.0)):
        with pytest.raises(ValueError, match='tank ports'):
            _ag(_kart('ellipsoidal_2_1', [dict(AGIZ['outlet'], **{alan: deger})]))


def test_dosya_hangi_agzin_cizildigini_soyler(tmp_path):
    kart = _kart('ellipsoidal_2_1', [dict(AGIZ['inlet'], drawn=False, reason='x\nsolid y'),
                                     AGIZ['outlet']])
    yol = TankCADGenerator()._generate_simple_stl(
        {'oxidizer_tank': kart, 'fuel_tank': _kart('ellipsoidal_2_1', None)}, str(tmp_path))
    ilk = [open(y, encoding='utf-8').readline().strip() for y in yol]
    assert ilk == ['solid oxidizer_tank (inlet NOT drawn, outlet drawn)',
                   'solid fuel_tank (ports NOT drawn)']
    # düz kapakta STEP de delik açmaz: damga "drawn" olsa bile dosya çizilmedi der
    assert tank_stl_name('fuel_tank', [AGIZ['outlet']], False) == 'fuel_tank (outlet NOT drawn)'


def test_paketteki_stl_ile_step_ayni_hacmi_tasir(tmp_path):
    """Ölçüt: STL ⟷ STEP hacmi %0,5 içinde; zarf aynı."""
    pytest.importorskip('build123d')
    from build123d import import_step

    from tests.ui import __path__ as ui
    from hrma.app import app
    govde = json.loads(open(os.path.join(list(ui)[0], 'veri/govde_liquid.json'),
                            encoding='utf-8').read())
    y = app.test_client().post('/calculate_liquid', json=govde).get_json()
    tanklar = (y.get('motor') or y)['propellant_tanks']
    TankCADGenerator()._generate_fallback_files(tanklar, str(tmp_path))
    cizilen = 0
    for ad in ('oxidizer_tank', 'fuel_tank'):
        g, k = trimesh.load(tmp_path / f'{ad}.stl'), import_step(str(tmp_path / f'{ad}.step'))
        assert g.volume == pytest.approx(sum(q.volume for q in k.solids()), rel=5e-3)
        kutu = k.bounding_box()
        assert g.bounds[:, 0] == pytest.approx([kutu.min.X, kutu.max.X], abs=1e-3)
        cizilen += sum(bool(p['drawn']) for p in tanklar[ad]['ports'])
        json_ = json.loads((tmp_path / f'{ad}_geometry.json').read_text(encoding='utf-8'))
        assert json_['ports'] == tanklar[ad]['ports']
    assert cizilen >= 3                                                 # sınama boş kalmasın
