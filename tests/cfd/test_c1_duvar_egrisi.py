# -*- coding: utf-8 -*-
"""C1: ağ üretecinin isteğe bağlı düzgün duvar eğrisi (``wall_curve='c2'``)."""
import numpy as np
import pytest

from hrma.cfd.grid_axisym import (build_nozzle_grid, nozzle_axial_stations,
                                  wall_radius_at)
from tests.cfd_native.test_ortuk_ortak import SIVI_KONTUR


def _konik(aci_deg=15.0, n=12):
    """Yakınsak yay + boğaz yayı + TEK doğru parçalı 15° koni (hibrit/katı örneği gibi)."""
    a = np.radians(aci_deg)
    t = np.linspace(-0.6, 0.0, 13)
    z1, r1 = 1.5 * np.sin(t), 1.0 + 1.5 * (1 - np.cos(t))
    u = np.linspace(0.0, a, n)[1:]
    z2, r2 = 0.382 * np.sin(u), 1.0 + 0.382 * (1 - np.cos(u))
    zc = z2[-1] + 5.0
    return (np.concatenate([z1, z2, [zc]]),
            np.concatenate([r1, r2, [r2[-1] + 5.0 * np.tan(a)]]))


def test_varsayilan_kirik_cizgi_bit_ayni():
    k = np.array(SIVI_KONTUR)
    z, r = nozzle_axial_stations(k[:, 0], k[:, 1], 60)
    assert np.array_equal(r, np.interp(z, k[:, 0], k[:, 1]))
    a = build_nozzle_grid(1e3 * k, 40, 8)
    b = build_nozzle_grid(1e3 * k, 40, 8, wall_curve='polyline')
    assert np.array_equal(a.R, b.R)


@pytest.mark.parametrize('kontur', ['sivi', 'konik'])
def test_egri_noktalardan_gecer_ve_tasmaz(kontur):
    z, r = np.array(SIVI_KONTUR).T if kontur == 'sivi' else _konik()
    assert np.allclose(wall_radius_at(z, r, z, 'c2'), r, rtol=1e-12)
    q = np.linspace(z[0], z[-1], 5001)
    y, c = wall_radius_at(z, r, q, 'c2'), np.interp(q, z, r)
    assert np.abs(y - c).max() < 5e-3 * r.min()
    assert y.min() > r.min() * (1 - 1e-4)
    # İkinci türev sürekli: kırık çizgide nokta başına sıçrayan eğim burada düzgün.
    h = q[1] - q[0]
    egim = np.diff(y) / h
    assert np.abs(np.diff(egim)).max() < 0.2 * np.abs(np.diff(np.diff(c) / h)).max()


def test_konik_boruda_uzun_duz_parca_duz_kalir():
    z, r = _konik()
    q = np.linspace(z[-2] + 0.5, z[-1], 50)
    assert np.allclose(wall_radius_at(z, r, q, 'c2'), np.interp(q, z, r), rtol=1e-4)


def test_gercek_kose_adiyla_reddedilir():
    z = np.linspace(0.0, 1.0, 11)
    r = np.where(z <= 0.5, 1.0 - z * np.tan(np.radians(30.0)),
                 1.0 - 0.5 * np.tan(np.radians(30.0)) + (z - 0.5) * 0.2)
    with pytest.raises(ValueError, match='köşe'):
        wall_radius_at(z, r, z, 'c2')
    with pytest.raises(ValueError, match='wall_curve'):
        wall_radius_at(z, r, z, 'bezier')
    with pytest.raises(ValueError, match='kesin artan'):
        wall_radius_at([0.0, 0.0, 1.0, 2.0], [1.0, 0.9, 0.8, 1.0], [0.5], 'c2')
