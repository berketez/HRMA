# -*- coding: utf-8 -*-
"""PLIC geometrisi: ters işlev, Monte Carlo, dilim toplamı (KABUL.md K0)."""

import pytest

from tests.liquid_native import arac_yukle, olcum

MODUL = 'tests.liquid_native.test_liquid_plic'


def _normaller(n, tohum):
    import numpy as np
    r = np.random.default_rng(tohum)
    for _ in range(n):
        v = r.normal(size=3) * [1.0, r.choice([1.0, 1e-3, 0.0]), r.choice([1.0, 1e-6, 0.0])]
        r.shuffle(v)
        yield v / abs(v).sum(), float(r.random()), r


def olc_ters_islev():
    m = arac_yukle('native_path').load()
    return max(abs(m.plane_volume(n, m.plane_alpha(n, c)) - c)
               for n, c, _ in _normaller(20000, 7))


def olc_monte_carlo():
    import numpy as np
    m = arac_yukle('native_path').load()
    en_kotu, n_ornek = 0.0, 40000
    for n, c, r in _normaller(60, 11):
        al = m.plane_alpha(n, c)
        x = r.random((n_ornek, 3))
        olculen = float(((x @ n) <= al).mean())
        sapma = np.sqrt(max(c * (1 - c), 1e-3) / n_ornek)
        en_kotu = max(en_kotu, abs(olculen - c) / sapma)
    return en_kotu


def olc_dilim_toplami():
    m = arac_yukle('native_path').load()
    kotu = 0.0
    for n, c, r in _normaller(4000, 13):
        al = m.plane_alpha(n, c)
        s = float(r.random())
        for d in range(3):
            t = m.slab_volume(n, al, d, 1, s) + m.slab_volume(n, al, d, -1, 1 - s)
            kotu = max(kotu, abs(t - c))
    return kotu


@pytest.mark.parametrize('cfg', ['debug', 'ref'])
def test_ters_islev(cfg):
    assert olcum(cfg, MODUL, 'olc_ters_islev') <= 1e-9


@pytest.mark.parametrize('cfg', ['debug', 'ref'])
def test_monte_carlo(cfg):
    assert olcum(cfg, MODUL, 'olc_monte_carlo') <= 4.0


@pytest.mark.parametrize('cfg', ['debug', 'ref'])
def test_iki_dilim_hucrenin_tamamidir(cfg):
    assert olcum(cfg, MODUL, 'olc_dilim_toplami') <= 1e-9
