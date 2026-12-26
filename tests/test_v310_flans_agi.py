"""V310 G6 — sık cıvatalı flanşın 3B ağı.

Ölçütler: docs/scofield/raw/OH/V310/son-gerilme/OLCUT.md (F1–F5). Ölçüler üç
örnek motorun plan kayıtlarındandır (24 Ara 2026; aralık ve kenar payı mm).
"""
import math

import numpy as np
import pytest

from hrma import api_gerilme as ag
from hrma.fea3d import blok_aglari as ba
from hrma.fea3d.elements_tet10 import check_jacobians

MM = 1e-3
#: ad: (N, r_c, d, d_h, d_w, r_iç, r_dış, t1, t2, baş, somun) [mm]
FLANSLAR = {
    'kati_24xM8': (24, 68.5, 8, 9, 16, 44.5, 80.5, 22.5, 19, 5.3, 6.8),
    'hibrit_12xM16': (12, 85, 16, 17.5, 30, 57.089, 109, 39, 39.5, 10, 14.8),
    'hibrit_16xM14': (16, 90, 14, 15.5, 28, 62.367, 111, 34.5, 27.5, 8.8, 12.8),
    'sivi_12xM18': (12, 99, 18, 20, 34, 72.825, 126, 21.5, 37, 11.5, 15.8)}


def flans(ad):
    n, *o = FLANSLAR[ad]
    return ba.FlangeGeometry(n, *(v * MM for v in o))


@pytest.mark.parametrize('ad', FLANSLAR)
def test_ag_kurulur_hacmi_ve_yuzleri_tutar(ad):
    g = flans(ad)
    m = ba.flange_bolt_sector(g, nq=ba.flange_arc_cells(g), n_rad=2)
    check_jacobians(m.nodes[m.elems])            # karesel eleman tersine dönmez
    P = m.nodes[m.elems[m.groups['FL1_ALL'][1]][:, :4]]
    V = np.abs(np.einsum('ij,ij->i', np.cross(P[:, 1] - P[:, 0], P[:, 2]
                                              - P[:, 0]), P[:, 3] - P[:, 0]))
    # elle: halka dilimi − delik (köşe hacmi yayın içini kesen kirişlerle)
    alan = math.pi * (g.outer_radius ** 2 - g.inner_radius ** 2) / g.n_bolts \
        - math.pi / 4 * g.hole_diameter ** 2
    assert V.sum() / 6 == pytest.approx(alan * g.thickness_1, rel=0.02)
    for e in ('INNER', 'OUTER', 'SYM_A', 'SYM_B', 'HOLE', 'NUT_SEAT'):
        assert len(m.groups['FL1_' + e][1])


def test_kati_dizilisin_eski_yerlesimi_katlanir():
    """Ters sınama: göz olmadan bu diziliş kurulamaz."""
    g = flans('kati_24xM8')
    b = ba._delikli_sektor(g.inner_radius, g.outer_radius, g.span,
                           g.bolt_circle_radius, g.hole_diameter / 2,
                           g.bearing_diameter / 2, 2, 2, 2, 'INNER', 'OUTER')
    assert ba._yerlesim_kalitesi(b) < 0
    with pytest.raises(ba.BlockMeshError, match='katlanmış'):
        for q in b:
            ba._blok3b(q, 0.0, 1e-2, 2, (None, None))


def test_yay_hucresi_dar_bosluktan_gelir():
    """Halka ile komşu dilim arası 0,94 mm: 45°'lik yayın kabarıklığı
    8·(1 − cos 22,5°) = 0,61 mm, yarım boşluktan kalın → 2 hücre yetmez."""
    g = flans('kati_24xM8')
    r = g.bearing_diameter / 2
    bosluk = g.bolt_circle_radius * math.sin(g.span / 2) - r
    assert r * (1 - math.cos(math.pi / 8)) > bosluk / 2
    assert r * (1 - math.cos(math.pi / 16)) < bosluk / 2
    assert ba.flange_arc_cells(g) == 4
    assert all(ba.flange_arc_cells(flans(a)) == 2 for a in FLANSLAR
               if a != 'kati_24xM8')


def test_iki_ag_ayni_yerlesim_farkli_ag():
    for duzey in ag.LEVELS:
        for n in ba.ARC_CELL_LADDER:
            a, b = ag._flange_meshes(duzey, n)
            assert a != b and min(a['nq'], b['nq']) >= n
        assert ag._flange_meshes(duzey, 2) == list(ag.FLANGE_LEVELS[duzey])
    # yerleşim ölçülerden seçilir: hücre sayısı blok adlarını değiştirmez
    g = flans('hibrit_16xM14')
    assert [b.ad for b in ba._flans_bloklari(g, 2, 2, 2)] == \
        [b.ad for b in ba._flans_bloklari(g, 6, 2, 8)]


@pytest.mark.parametrize('n', [16, 24, 36, 48])
def test_seyrekten_siga_tarama(n):
    """Komşu aralık ≥ 1,2 × pul çapı ve kenar payı ≥ 1,1 × pul yarıçapı."""
    rb = 80 * MM
    for k in (1.2, 1.5, 2.0, 3.0, 4.0):
        rw = rb * math.sin(math.pi / n) / k
        for ei, eo in ((1.1, 1.1), (1.1, 3.0), (3.0, 1.1), (2.0, 2.0)):
            g = ba.FlangeGeometry(n, rb, rw, 1.12 * rw, 2 * rw, rb - ei * rw,
                                  rb + eo * rw, 2 * rw, 2 * rw, .6 * rw,
                                  .85 * rw)
            assert ba.flange_arc_cells(g) in (2, 4)


def test_cakisan_pul_adiyla_reddedilir():
    with pytest.raises(ba.BlockMeshError, match='çakışır'):
        ba.FlangeGeometry(24, 60 * MM, 8 * MM, 9 * MM, 16 * MM, 44 * MM,
                          80 * MM, 20 * MM, 20 * MM, 5 * MM, 7 * MM)
