"""NAFEMS eliptik halka çeyreği ağı (V308 FEA3D-F2A) — geometri bekçileri."""

import math

import numpy as np
import pytest

from hrma.fea3d.benchmarks.nafems_mesh import (INNER_SEMI_AXES,
                                               OUTER_SEMI_AXES,
                                               elliptic_annulus_quarter,
                                               grid_node)
from hrma.fea3d.elements_tet10 import check_jacobians, element_volumes
from hrma.fea3d.mesh_primitives import MeshPrimitiveError


@pytest.fixture(scope='module')
def ag():
    return elliptic_annulus_quarter(4, 8, 2, -0.3, 0.3)


def _elips(X, ab):
    return (X[:, 0] / ab[0]) ** 2 + (X[:, 1] / ab[1]) ** 2


def test_sinir_dugumleri_elips_ustunde(ag):
    """Orta düğümler DAHİL iç/dış yüz düğümleri elips üstünde (izoparametrik
    eğri kenar); simetri düzlemlerinde koordinat TAM sıfır."""
    X = ag.nodes
    ic = ag.groups['N_INNER'][1]
    dis = ag.groups['N_OUTER'][1]
    assert np.max(np.abs(_elips(X[ic], INNER_SEMI_AXES) - 1.0)) < 1e-14
    assert np.max(np.abs(_elips(X[dis], OUTER_SEMI_AXES) - 1.0)) < 1e-14
    assert np.all(X[ag.groups['N_PLANE_Y0'][1], 1] == 0.0)
    assert np.all(X[ag.groups['N_PLANE_X0'][1], 0] == 0.0)
    assert np.all(X[ag.groups['N_BOTTOM'][1], 2] == -0.3)
    assert np.all(X[ag.groups['N_TOP'][1], 2] == 0.3)


def test_orta_cizgi_ve_D(ag):
    X = ag.nodes
    orta = ag.groups['N_OUTER_MID'][1]
    assert orta.size == 2 * 8 + 1
    assert np.all(X[orta, 2] == 0.0)
    assert np.max(np.abs(_elips(X[orta], OUTER_SEMI_AXES) - 1.0)) < 1e-14
    d = grid_node(ag, 0, 0, 4)
    assert X[d].tolist() == [2.0, 0.0, 0.3]


def test_jakobiyen_pozitif_ve_hacim(ag):
    """Bütün elemanlar pozitif yönelimli; toplam hacim analitik eliptik halka
    çeyreği hacmine (π/4)(a_o b_o − a_i b_i)·t yakınsar (eğri kenar ikinci
    derece: bu kaba ağda bile bağıl fark < 1e-3)."""
    X = ag.nodes[ag.elems]
    assert np.all(check_jacobians(X) > 0.0)       # eşik altı → hata
    V = float(element_volumes(X).sum())
    V_a = 0.25 * math.pi * (OUTER_SEMI_AXES[0] * OUTER_SEMI_AXES[1]
                            - INNER_SEMI_AXES[0] * INNER_SEMI_AXES[1]) * 0.6
    assert abs(V / V_a - 1.0) < 1e-3, (V, V_a)


def test_girdi_kapilari():
    with pytest.raises(MeshPrimitiveError):
        elliptic_annulus_quarter(2, 2, 1, 0.3, 0.3)
    with pytest.raises(MeshPrimitiveError):
        elliptic_annulus_quarter(2, 2, 1, 0.0, 1.0, inner=(3.0, 1.0),
                                 outer=(2.0, 2.0))
    with pytest.raises(MeshPrimitiveError):
        elliptic_annulus_quarter(0, 2, 1, 0.0, 1.0)


def test_nafems_planformu_literal(ag):
    """NAFEMS LE1/LE10 köşe noktaları literal (sabitin kendisine karşı
    değil): A (0; 1), B (0; 2,75), C (3,25; 0), D (2; 0)."""
    assert INNER_SEMI_AXES == (2.0, 1.0) and OUTER_SEMI_AXES == (3.25, 2.75)
    X = ag.nodes
    nx, ny, _ = ag.info['grid_shape']
    for (i, j), beklenen in {(0, ny): (0.0, 1.0), (nx, ny): (0.0, 2.75),
                             (nx, 0): (3.25, 0.0), (0, 0): (2.0, 0.0)}.items():
        k = grid_node(ag, i, j, 0)
        assert X[k, :2].tolist() == list(beklenen), (i, j, X[k])
