"""Tek jet, N nozullu demet ve çok portlu hibrit ağları (K1–K3, K6–K9)."""
import math

import numpy as np
import pytest

from hrma.cfd3d import mesh3d as m3
from hrma.cfd3d import plume_mesh as pm
from hrma.cfd3d import port_mesh as po
from hrma.cfd3d.mesh3d import MeshError
from tests.cfd3d.ortak import (DORT, KONTUR, MOTORLAR, euler_flux_tensor,
                               freestream, node_set)

LULE = KONTUR['liquid']
AKIM = euler_flux_tensor(2.0, (1, .35, -.2))
#: Dudak kalınlığı [m]: sınama girdisi, eskiden ağın seçtiği ~0,1·r_e.
DUDAK = {'hybrid': 0.0034, 'solid': 0.0024, 'liquid': 0.0115}


def yama_alani(M, ad):
    tot = 0.0
    for p in M['patches']:
        if p['name'] != ad:
            continue
        ax, side = m3.split_face(p['face'])
        s = m3.face_vectors(M['blocks'][p['block']]['nodes'])[ax]
        s = np.take(s, -1 if side > 0 else 0, axis=ax)
        (a0, a1), (b0, b1) = p['range']
        tot += np.linalg.norm(s[a0:a1, b0:b1], axis=-1).sum()
    return tot


def cokgen(r, m):
    return 0.5 * m * math.sin(2 * math.pi / m) * r * r


@pytest.mark.parametrize('motor', MOTORLAR)
def test_tek_jet(motor):
    M = pm.plume_mesh(KONTUR[motor], n_core=16,            # kapılar içeride
                      lip_thickness=DUDAK[motor])
    assert len(M['blocks']) == 18
    assert M['meta']['validation']['interface_gap_m'] == 0.0
    assert M['meta']['quality']['turn_cross_deg'] <= 3 * 90 / 16        # K7f
    hucre, sinir = freestream(M, AKIM)
    assert hucre <= 1e-13 and sinir <= 1e-13
    # dudak alnı: iki çokgenin farkı
    re_, t = M['meta']['exit_diameter_m'] / 2, M['meta']['lip_thickness_m']
    assert yama_alani(M, 'lip') == pytest.approx(
        cokgen(re_ + t, 64) - cokgen(re_, 64), rel=1e-12)


@pytest.mark.parametrize('n_core', [16, 20, 24, 32])
def test_tek_jet_cozunurluk_taramasi(n_core):
    """Kapı her çözünürlükte geçer (dudak bölümü hücreye uyar)."""
    M = pm.plume_mesh(LULE, n_core=n_core, jet_length=5.0,
                      lip_thickness=DUDAK['liquid'])
    assert M['meta']['lip_thickness_m'] == DUDAK['liquid']


@pytest.mark.parametrize('kalinlik', [0.008, 0.0115, 0.02, 0.04])
def test_verilen_dudak_kalinligi_korunur(kalinlik):
    M = pm.plume_mesh(LULE, n_core=16, jet_length=4.0, check=False,
                      lip_thickness=kalinlik)
    m3.validate(M)
    r = M['meta']['exit_diameter_m'] / 2
    assert yama_alani(M, 'lip') == pytest.approx(
        cokgen(r + kalinlik, 64) - cokgen(r, 64), rel=1e-12)


def test_tek_jet_bakisim():
    M = pm.plume_mesh(LULE, n_core=8, jet_length=3.0, check=False,
                      lip_thickness=DUDAK['liquid'])
    P = node_set(M)
    assert np.array_equal(P, node_set(M, lambda p: p * [1, 1, -1]))
    assert np.array_equal(P, node_set(M, lambda p: m3.rotate_x(p, 90)))


def test_tek_jet_sikistirilmis_ve_acilan():
    M = pm.plume_mesh(KONTUR['hybrid'], n_core=16, first_cell=2e-5,
                      jet_length=4.0, spread_deg=3.0,
                      lip_thickness=DUDAK['hybrid'])
    assert M['meta']['n_lip'] > 10
    assert freestream(M, AKIM)[0] <= 1e-13


@pytest.mark.parametrize('N,blok', [(3, 22), (4, 22), (5, 24)])
def test_demet(N, blok):
    M = pm.cluster_mesh(LULE, N, jet_length=1.0, upstream=0.4,
                        lip_thickness=DUDAK['liquid'])
    assert len(M['blocks']) == blok * N
    hucre, sinir = freestream(M, AKIM)
    assert hucre <= 1e-13 and sinir <= 1e-13
    t = M['meta']['quality']
    assert max(t['growth_i'], t['growth_j']) <= 1.2         # K7b duvara dik
    assert t['turn_cross_deg'] <= 3 * 90 / 24               # zikzak yok
    # Nozul merkezleri halkada ve eşit aralıkta
    re_, r_c = M['meta']['exit_diameter_m'] / 2, M['meta']['ring_radius_m']
    y = [b['nodes'][-1].mean(axis=(0, 1))[1:] for b in M['blocks']
         if b['name'].startswith('nozzle_core')]
    np.testing.assert_allclose(np.linalg.norm(y, axis=1), r_c, rtol=1e-3)
    assert yama_alani(M, 'lip') == pytest.approx(
        N * (cokgen(re_ + M['meta']['lip_thickness_m'], 96) - cokgen(re_, 96)),
        rel=1e-12)


HALKA = 0.5 * DORT['port_diameter_final_m'] / math.sin(math.pi / 4)
DAIRE = {'kind': 'circular', 'n': 4, 'ring_radius': HALKA,
         'port_radius': 0.5 * DORT['port_diameter_initial_m']}
VAGON = {'kind': 'wagon', 'n': 6, 'hub_radius': 0.015, 'port_radius': 0.055,
         'web': 0.008}
BOY = {'port_length': DORT['grain_length_m'],
       'aft_length': DORT['post_chamber_length_m']}


@pytest.mark.parametrize('duzen,n_core', [(DAIRE, 24), (VAGON, 16)],
                         ids=['dort_daire', 'vagon'])
def test_port_agi(duzen, n_core):
    M = po.port_mesh(KONTUR['hybrid4'], duzen, n_core=n_core, **BOY)
    hucre, sinir = freestream(M, AKIM)
    assert hucre <= 1e-13 and sinir <= 1e-13
    # Hacim: kapalı biçim çokgen; portlar + art oda + nozul
    N, xs = duzen['n'], None
    for b in M['blocks']:
        if b['name'] in ('noz_far_0', 'noz_ring_0'):
            X = b['nodes'][:, -1]
            xs, rw = X[:, 0, 0], np.hypot(X[:, 0, 1], X[:, 0, 2])
    assert xs[0] == BOY['aft_length']
    duvar = [p for p in M['patches'] if p['name'] in ('aft_wall', 'nozzle_wall')]
    assert duvar
    if duzen['kind'] == 'circular':
        port = N * cokgen(duzen['port_radius'], 4 * n_core) * BOY['port_length']
        V = sum(m3.cell_volumes(b['nodes']).sum() for b in M['blocks']
                if b['name'].startswith('port_'))
        assert V == pytest.approx(port, rel=1e-12)
    assert rw.min() == pytest.approx(KONTUR['hybrid4'][:, 1].min(), rel=1e-12)


T = {'lip_thickness': DUDAK['liquid']}
BOZUK = [
    ('bad_size', lambda: pm.plume_mesh(LULE, jet_length=-1, **T)),
    ('bad_size', lambda: pm.plume_mesh(LULE, spread_deg=45, **T)),
    ('bad_size', lambda: pm.plume_mesh(LULE, lip_thickness=float('nan'))),
    ('far_radius_too_small', lambda: pm.plume_mesh(LULE, far_radius=0.6, **T)),
    ('upstream_too_long', lambda: pm.plume_mesh(LULE, upstream=9, **T)),
    ('outer_wall_intersects_contour',
     lambda: pm.plume_mesh(KONTUR['solid'], upstream=1.6,
                           lip_thickness=DUDAK['solid'])),
    ('bad_size', lambda: pm.plume_mesh(LULE, first_cell=np.full(9, 1e-4),
                                       **T)),
    ('bad_cluster', lambda: pm.cluster_mesh(LULE, 1, **T)),
    ('bad_cluster', lambda: pm.cluster_mesh(LULE, 9, **T)),
    ('lip_thickness_required', lambda: pm.plume_mesh(LULE)),
    ('lip_thickness_required', lambda: pm.cluster_mesh(LULE, 4)),
    ('bad_cluster', lambda: pm.cluster_mesh(LULE, True, **T)),
    ('cluster_nozzles_overlap', lambda: pm.cluster_mesh(LULE, 3, spacing=1.05, **T)),
    ('bad_ports', lambda: po.port_mesh(LULE, {'kind': 'yildiz'}, **BOY)),
    ('bad_ports', lambda: po.port_mesh(LULE, {'kind': 'circular', 'n': 4}, **BOY)),
    ('bad_ports', lambda: po.port_mesh(
        KONTUR['hybrid4'], dict(DAIRE, capi=1), **BOY)),
    ('bad_ports', lambda: po.port_mesh(KONTUR['hybrid4'], dict(DAIRE, n=2), **BOY)),
    ('ports_overlap', lambda: po.port_mesh(
        KONTUR['hybrid4'], dict(DAIRE, port_radius=.04), **BOY)),
    ('ports_overlap', lambda: po.port_mesh(
        KONTUR['hybrid4'], dict(VAGON, web=.05), **BOY)),
    ('bad_size', lambda: po.port_mesh(KONTUR['hybrid4'], DAIRE, port_length=0,
                                      aft_length=.04)),
]


@pytest.mark.parametrize('kod,f', BOZUK, ids=[f'{i}_{k}' for i, (k, _)
                                              in enumerate(BOZUK)])
def test_bozuk_girdi_adli_ret(kod, f):
    with pytest.raises(MeshError) as e:
        f()
    assert e.value.code == kod
