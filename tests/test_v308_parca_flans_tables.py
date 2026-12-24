"""V308 parça FLANS: bağlantı elemanı tabloları (``fastener_tables``).

Beklentiler tablodan bağımsızdır: DIN 472 yuva kapasitesi akma
bağıntısıyla, vida ölçüleri ``bolted_joint``in kendi tablolarıyla sınanır.
"""
import math

import pytest

from hrma.analysis.bolted_joint import (BOLT_BEARING_FACE_DIAMETER_MM,
                                        BOLT_CLEARANCE_HOLE_DIAMETER_MM,
                                        THREAD_STRESS_AREA_MM2)
from hrma.data import fastener_tables as ft

#: Basılı kapasitesi özdeşliğin ALTINDA kalan (güvenli) tek satır.
DIN472_LOW_ROW = {150: -0.05}


@pytest.mark.parametrize('d1', sorted(ft.DIN472))
def test_din472_groove_capacity_identity(d1):
    """F_N = 200 MPa x yuva alanı / 1,2 (satır başına yazım denetimi)."""
    r = ft.DIN472[d1]
    area = math.pi / 4.0 * (r['d2'] ** 2 - r['d1'] ** 2)
    rel = r['F_N_kN'] * 1e3 / (200.0 * area / 1.2) - 1.0
    assert DIN472_LOW_ROW.get(d1, -0.015) <= rel <= 0.015


def test_din472_geometry_is_consistent():
    rows = [ft.DIN472[k] for k in sorted(ft.DIN472)]
    for r in rows:
        depth = (r['d2'] - r['d1']) / 2.0
        assert r['m'] > r['s'] > 0.0
        assert r['b'] > 2.0 * depth          # segman yuvanın dışına taşar
        assert r['n'] == pytest.approx(3.0 * depth, abs=0.35)
    for a, b in zip(rows, rows[1:]):
        assert b['d2'] > a['d2'] and b['s'] >= a['s'] and b['n'] >= a['n']


#: İki üretici tablosundan elle okunan satırlar (d1, s, d2, m, n, F_N, F_R).
@pytest.mark.parametrize('row', [
    (40, 1.75, 42.5, 1.85, 3.8, 27.0, 44.6),
    (85, 3.0, 88.5, 3.15, 5.3, 79.5, 201.0),
    (100, 3.0, 103.5, 3.15, 5.3, 93.1, 188.0),
    (200, 4.0, 205.0, 4.15, 7.5, 265.0, 325.0)])
def test_din472_spot_rows(row):
    r = ft.DIN472[row[0]]
    assert (r['s'], r['d2'], r['m'], r['n'], r['F_N_kN'],
            r['F_R_kN']) == row[1:]


def test_sizes_cover_the_bolted_joint_tables():
    for table in (THREAD_STRESS_AREA_MM2, BOLT_BEARING_FACE_DIAMETER_MM,
                  BOLT_CLEARANCE_HOLE_DIAMETER_MM, ft.HEX_BOLT, ft.HEX_NUT,
                  ft.PLAIN_WASHER, ft.THREAD_PITCH_MM,
                  ft.ISO4014_LENGTH_RANGE_MM, ft.ISO4017_LENGTH_RANGE_MM):
        assert set(table) == set(ft.BOLT_SIZES)


@pytest.mark.parametrize('size', ft.BOLT_SIZES)
def test_fastener_dimensions_fit_each_other(size):
    """Gerilme alanı hatveyle, baş yatağı ve pul delikle tutarlı."""
    d, p = ft.nominal_diameter_mm(size), ft.THREAD_PITCH_MM[size]
    area = math.pi / 4.0 * (d - 0.9382 * p) ** 2      # ISO 898-1 bağıntısı
    assert THREAD_STRESS_AREA_MM2[size] == pytest.approx(area, rel=0.01)
    hole = BOLT_CLEARANCE_HOLE_DIAMETER_MM[size]
    d_w = BOLT_BEARING_FACE_DIAMETER_MM[size]
    washer = ft.PLAIN_WASHER[size]
    assert d < washer['d1'] < hole < d_w < ft.HEX_BOLT[size]['s']
    assert washer['d2'] > d_w
    assert ft.HEX_BOLT[size]['s'] == ft.HEX_NUT[size]['s']


def test_bolt_length_shank_never_reaches_the_nut():
    for size in ft.BOLT_SIZES:
        d = ft.nominal_diameter_mm(size)
        for grip in (0.8 * d, 2.0 * d, 4.0 * d, 7.0 * d):
            stack = grip + ft.HEX_NUT[size]['m'] \
                + 2.0 * ft.THREAD_PITCH_MM[size]
            bolt = ft.select_bolt_length(size, grip, stack)
            if bolt is None:
                continue
            assert bolt['length_mm'] >= stack
            assert bolt['length_mm'] - bolt['thread_length_mm'] <= grip
            assert bolt['length_mm'] in ft.BOLT_LENGTH_SERIES_MM


def test_bolt_length_hand_cases():
    # M8, sıkma 41,2: 41,2 + 6,8 + 2,5 = 50,5 -> 55; b = 22, gövde 33 < 41,2.
    assert ft.select_bolt_length('M8', 41.2, 50.5) == {
        'standard': 'ISO 4014', 'length_mm': 55.0, 'thread_length_mm': 22.0}
    # Kısa sıkma: 20 mm ISO 4014 aralığının altında -> boydan boya dişli.
    assert ft.select_bolt_length('M8', 9.0, 18.3)['standard'] == 'ISO 4017'
    assert ft.select_bolt_length('M4', 60.0, 65.0) is None
    # Düz gövde 50 - 22 = 28 mm, sıkma 15 mm: somun dişe oturmaz.
    assert ft.select_bolt_length('M8', 15.0, 50.0) == {
        'standard': 'ISO 4017', 'length_mm': 50.0, 'thread_length_mm': 50.0}


def test_retaining_ring_lookup_bounds():
    assert ft.retaining_ring_for_bore(85.0)['d1'] == 85.0
    assert ft.retaining_ring_for_bore(85.01)['d1'] == 88.0
    assert ft.retaining_ring_for_bore(250.1) is None


def test_unknown_size_is_refused():
    with pytest.raises(ValueError, match='unknown bolt size'):
        ft.nominal_diameter_mm('M7')


def test_every_table_has_a_citation():
    for row in ft.STANDARD_TABLES.values():
        assert row['text'] and row['citation'] and row['confidence']
