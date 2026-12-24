"""SAYI/K13 adım 1b — motorun hazne + nozul kütlesi CAD'in çizdiği kesittir.

Kâhin: kesit eğrileri burada yoğun örneklenir; hacim dönel integralle, kanal
hacmi kapalı biçim yerine y boyunca sayısal integralle bulunur.
"""
import copy
import math

import numpy as np
import pytest

from tests.test_v310_sayi_kutle_kabuk import cad, kabuk, kos

KUTLE_TOLERANSI = 0.005        # karar metni: CAD hacmi ⟷ kütle ≤ %0,5
METAN = dict(fuel_type='lh2', mixture_ratio=6.0, engine_cycle='staged_combustion', thrust=1080000, chamber_pressure=127, nozzle_expansion_ratio=52,
             design_ambient_mode='vacuum')


def plan_kutlesi(y):
    from hrma.data.materials_db import get_material
    from hrma.export.motor_assembly import build_plan
    m = {}
    for p in build_plan(y, 'liquid', detail='full')['parts']:
        if p['id'] in ('L05', 'L07'):
            m[p['id']] = p['volume_mm3'] * 1e-9 * get_material(p['material']['key'])['density']
    return m


def kutle(y):
    c = y['component_sizing']['component_masses']
    return c['combustion_chamber'] + c['nozzle_assembly']


@pytest.mark.parametrize('ek', [{}, dict(thrust=25000, chamber_pressure=70, engine_cycle='gas_generator'),
                                dict(closeout_thickness=4), METAN], ids=['200kN', '25kN', 'elle_4mm', 'LH2_uzanti'])
def test_cad_solids_weigh_what_the_engine_publishes(ek):
    y = kos(**ek)
    m = plan_kutlesi(y)
    assert set(m) == {'L05', 'L07'}
    assert sum(m.values()) == pytest.approx(kutle(y), rel=KUTLE_TOLERANSI)


def test_independent_volume():
    """Dik ofset eğrisi yerine her istasyonda hacim = 2π∫(r + s·cosθ)·ds dL."""
    y = kos()
    cv, md, geo = cad(y)
    L = md['chamber_length'] * 1e3
    p = np.array(cv.nozzle_wall_profile(md)['inner'])
    from scipy.interpolate import CubicSpline
    d = np.r_[0.0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
    e = CubicSpline(d, p, bc_type=((1, (1.0, 0.0)), 'not-a-knot'))
    s = np.linspace(0, d[-1], 6001)
    r, t = e(s)[:, 1], e(s, 1)
    cos = t[:, 0] / np.hypot(t[:, 0], t[:, 1])
    dl = np.hypot(t[:, 0], t[:, 1])
    a, h = geo['liner_mm'], geo['interface_mm']
    k = np.array([cv.two_layer_closeout_mm(geo, float(q)) for q in r])

    def kabuk_hacmi(s0, s1):
        egim = np.gradient(np.arctan2(t[:, 1], t[:, 0]), s) / dl        # eğrilik: ofsette boy değişir
        f = 2 * math.pi * ((r * (s1 - s0) + cos * (s1 ** 2 - s0 ** 2) / 2)
                           - egim * (r * (s1 ** 2 - s0 ** 2) / 2 + cos * (s1 ** 3 - s0 ** 3) / 3))
        return float(np.sum(0.5 * (f[1:] * dl[1:] + f[:-1] * dl[:-1]) * np.diff(s)))
    kanal = geo['n_channels'] * geo['channel_w_mm'] * geo['channel_mm'] * d[-1]
    nozul = ((kabuk_hacmi(0 * s, a + 0 * s) + kabuk_hacmi(a + 0 * s, h + 0 * s) - kanal) * geo['liner']['density']
             + kabuk_hacmi(h + 0 * s, h + k) * geo['closeout']['density']) * 1e-9
    assert y['component_sizing']['component_masses']['nozzle_assembly'] == pytest.approx(nozul, rel=KUTLE_TOLERANSI)
    assert L > 0


def test_large_exit_diameter_keeps_its_unit():
    """Çıkış çapı 2 m'yi geçince nozul 40 mm'lik yedek çapla tartılıyordu."""
    y = kos(**dict(METAN, thrust=2300000, chamber_pressure=200,
                   nozzle_expansion_ratio=77))
    assert y['exit_diameter_mm'] > 2000.0
    assert sum(plan_kutlesi(y).values()) == pytest.approx(kutle(y), rel=KUTLE_TOLERANSI)


def test_extension_beyond_the_jacket_is_drawn_thin():
    """Ceketin çözüldüğü yarıçapın ötesinde kabuk tabana iner; nozul üreteç kuralıyla (0,1 x boğaz) çizilmez."""
    y = kos(**METAN)
    k = kabuk(y)
    cv, md, geo = cad(y)
    p = cv.nozzle_wall_profile(md)
    assert p['wall_design']['two_layer'] is not None and not p['wall_design'].get('published')
    son = p['outer'][-1][1] - p['inner'][-1][1]
    assert p['inner'][-1][1] + geo['interface_mm'] > k['inner_radius_mm'] + 3.0 * k['thickness_mm']
    assert son == pytest.approx(geo['interface_mm'] + 2.0, rel=1e-9)
    assert any('not evaluated' in n for n in geo['notes'])


def test_method_text_names_the_section():
    y = kos()
    yazi = y['component_sizing']['mass_method']['chamber_nozzle_injector']
    assert 'normal to the gas contour' in yazi
    assert copy.deepcopy(y)['component_sizing']['two_layer_mass_single_source']['status'] == 'applied'
