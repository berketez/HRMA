"""B29 adım 4: ortak akustik modülünde noktalar arasından taşmayan eğri.
Ölçütler: OLCUT.md E1–E2."""
import math

import numpy as np
import pytest

from hrma.stability import chamber_acoustics_fem as fem
from tests.support.esikler import PLATFORM_GURULTU_TABANI_REL
from tests.test_v310_sayi_kati_kip import ornek_hat


def _yaricap(k, x):
    g = np.clip(np.searchsorted(k.breaks, x, side='right') - 1, 0,
                len(k.breaks) - 2)
    return np.array([float(np.ravel(k.evaluate(np.array([u]), int(i))[0])[0])
                     for u, i in zip(x, g)])


@pytest.mark.parametrize('pay', [0.05, 0.125, 0.25, 0.5, 1.0])
def test_e1_e2_egri_noktalarin_arasindan_tasmaz(pay):
    h = ornek_hat()
    x = np.array(h['x_m'])
    r = (1 - pay) * h['equivalent_cylinder_radius_m'] \
        + pay * np.array(h['r_m'])
    u = np.linspace(x[0], x[-1], 4001)
    R = _yaricap(fem.ChamberContour(x, r), u)
    i = np.clip(np.searchsorted(x, u, side='right') - 1, 0, len(x) - 2)
    alt, ust = np.minimum(r[i], r[i + 1]), np.maximum(r[i], r[i + 1])
    assert np.all(R >= alt - 1e-12) and np.all(R <= ust + 1e-12)


def test_e1_uzun_duz_kasa():
    """7818 Hz (taşan eğri) değil 7305 Hz (B24, bağımsız sık ağla)."""
    h = ornek_hat()
    r = 0.875 * h['equivalent_cylinder_radius_m'] \
        + 0.125 * np.array(h['r_m'])
    f = fem.solve_chamber_modes((np.array(h['x_m']), r),
                                h['sound_speed_m_s'], 1, 1, order=6,
                                n_axial=10, n_radial=2)['modes'][0]
    assert f['frequency_hz'] == pytest.approx(7305.0, rel=2e-3)


def test_e2_boru_hattinda_turev_surekli_ve_dogru():
    """Yay örnekleri: eğri analitik yaydan ≤ 1 µm, türev ≤ 0,01."""
    rc, rt = 0.05, 0.02
    t = np.linspace(math.radians(30), 0.0, 60)
    x, r = rc * (0.5 - np.sin(t)), rt + rc * (1 - np.cos(t))
    k = fem.ChamberContour(x, r)
    u = np.linspace(x[0], x[-1], 500)
    s = 0.5 - u / rc
    assert np.max(np.abs(_yaricap(k, u) - (rt + rc * (
        1 - np.sqrt(1 - s ** 2))))) < 1e-6
    # Türev de eğrininki: dr/dx = −s/√(1 − s²) (uç aralıklar hariç ≤ 0,01).
    ic = (u > x[2]) & (u < x[-3])
    g = np.clip(np.searchsorted(k.breaks, u, side='right') - 1, 0,
                len(k.breaks) - 2)
    dr = np.array([float(np.ravel(k.evaluate(np.array([q]), int(i))[1])[0])
                   for q, i in zip(u, g)])
    assert np.max(np.abs(dr + s / np.sqrt(1 - s ** 2))[ic]) < 0.01


def test_e1_kucuk_basamakta_tasma_yok():
    """Eşit aralıklı noktalarda 1,7°'lik basamak: serbest kübik eğri iki
    yanında dalgalanır, bu eğri dalgalanmaz."""
    x = np.arange(9) * 0.01
    r = np.where(x < 0.045, 0.05, 0.0497)
    R = _yaricap(fem.ChamberContour(x, r), np.linspace(0, 0.08, 2001))
    assert R.max() <= 0.05 + 1e-15 and R.min() >= 0.0497 - 1e-15


def test_e1_uzun_duz_bolumun_ucu_eleman_kenaridir():
    x = np.concatenate(([0.0], 0.1 + np.arange(12) * 0.002))
    r = 0.05 - 0.01 * np.maximum(x - 0.1, 0.0)      # açı 0,6°: kırık sayılmaz
    assert 0.1 in fem.ChamberContour(x, r).breaks


def test_e2_duz_egimli_bolum():
    k = fem.ChamberContour([0.0, 0.1], [0.05, 0.04])
    r, dr = k.evaluate(np.array([0.025]), 0)
    assert r[0] == pytest.approx(0.0475, rel=PLATFORM_GURULTU_TABANI_REL)
    assert dr[0] == pytest.approx(-0.1, rel=PLATFORM_GURULTU_TABANI_REL)
