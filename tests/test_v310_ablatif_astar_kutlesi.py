"""Ablatif sıvı motorun astarı: bütün kesimleri ve BİR kez tartılır (T9).

Beklenti bağımsızdır: astarın hacmi, montajın çizdiği dört kesimin profilinden
burada Pappus–Guldin ile (2π × ağırlık merkezinin yarıçapı × alan) bulunur.
"""
import contextlib
import io
import math

import pytest

from hrma.analysis.thermal_protection import ABLATIVE_MATERIALS
from hrma.data.materials_db import get_material
from hrma.design_space.mass_items import added_items
from hrma.export.assembly_full import size_full_motor

ISTEK = {'fuel_type': 'rp1', 'oxidizer_type': 'lox', 'thrust': 25000.0,
         'max_burn_duration': 30.0, 'chamber_pressure': 10.0,
         'mixture_ratio': 1.8, 'nozzle_expansion_ratio': 2.5,
         'cooling_type': 'ablative', 'injector_type': 'unlike_impinging',
         'engine_cycle': 'pressure_fed', 'chamber_material': 'inconel_625',
         'combustion_efficiency': 97.0, 'safety_factor': 2.0,
         'nozzle_type': 'bell_80', 'feed_pressure': 21.97}


@pytest.fixture(scope='module')
def yanit():
    from hrma.app import app
    with contextlib.redirect_stdout(io.StringIO()):
        r = app.test_client().post('/calculate_liquid', json=ISTEK)
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    return r.get_json()


def _donel_kutle(parca):
    p = [(x * 1e-3, y * 1e-3) for x, y in parca['geometry']['profile_rz_mm']]
    if p[0] != p[-1]:
        p.append(p[0])
    alan = moment = 0.0
    for (x0, y0), (x1, y1) in zip(p, p[1:]):
        c = x0 * y1 - x1 * y0
        alan += c / 2.0
        moment += (y0 + y1) * c / 6.0
    rho = ABLATIVE_MATERIALS[parca['material']['liner_key']][
        'density_kg_m3'] or get_material(parca['material']['key'])['density']
    return 2.0 * math.pi * abs(moment) * rho


def test_engine_weighs_the_whole_liner(yanit):
    # Tam montajın kesimleri: plaka boyutlanınca oda astarı onun arkasından başlar.
    kesim = [p for p in size_full_motor(yanit, 'liquid')['parts']
             if p['name'].startswith('ablative_liner')]
    assert len(kesim) == 4
    kutle = {p['name']: _donel_kutle(p) for p in kesim}
    cm = yanit['component_sizing']['component_masses']
    assert cm['ablative_liner'] == pytest.approx(sum(kutle.values()),
                                                 rel=1e-6)
    # nozulun payı küçük değildir: eskiden "tartılmadı" kalıyordu
    assert sum(kutle.values()) > 1.5 * kutle['ablative_liner_chamber']
    assert not any('ablative' in str(k.get('key')) for k in
                   yanit['component_sizing'].get('not_weighed') or [])


def test_dry_mass_is_the_sum_of_its_parts(yanit):
    cm = dict(yanit['component_sizing']['component_masses'])
    toplam = cm.pop('total_dry_mass')
    assert toplam == pytest.approx(
        sum(v for v in cm.values() if v is not None), rel=1e-12)


def test_design_space_does_not_weigh_the_liner_again(yanit):
    kalem, _ = added_items('liquid', yanit)
    assert not any('ablative' in k['key'] for k in kalem)
