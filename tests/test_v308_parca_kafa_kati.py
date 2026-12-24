"""V308 PARÇA-KAFA — kayıtlar ürünün katı kurucusuyla kuruluyor (OCC).

build123d ister: CI'da ``step-export`` işinin listesine girmelidir
(``.github/workflows/tests.yml``; birleştirme kartına devir).
"""
import copy

import pytest

pytest.importorskip('build123d')

from hrma.export.cad_solids import KIND_BUILDERS  # noqa: E402
from tests.test_v308_parca_kafa_sozlesme import MOTORS, size_all  # noqa: E402


def test_axisymmetric_records_build_with_the_product_builder():
    """OCC hacmi = Pappus (≤ 1e-9); eğri kenarda örnekleme ≤ %0,2."""
    n = 0
    for m, d in MOTORS.items():
        r = size_all(d, m)
        for p in r['parts']:
            q = copy.deepcopy(p)
            q['geometry'].pop('features', None)
            q['geometry'].pop('holes', None)
            if q['geometry']['kind'] == 'revolve_placed':
                q['geometry']['kind'] = 'revolve'
            s = KIND_BUILDERS[q['geometry']['kind']](q)
            assert s.is_valid and len(s.solids()) == 1, p['id']
            tol = 2e-3 if q['geometry']['kind'] == 'revolve_curve' else 1e-9
            assert s.volume == pytest.approx(p['volume_mm3'], rel=tol), \
                p['id']
            n += 1
    assert n == 16
