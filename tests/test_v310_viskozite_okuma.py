"""Cidar yinelemesinin kısa yolu tam yolla bit aynı sayıyı verir (3.1.0, 25 Ara 2026)."""
import math
import random

import numpy as np
import pytest

from hrma.analysis import regen_cooling as rc
from hrma.analysis.heat_transfer_analysis import HeatTransferAnalyzer

SUTUN = ((rc._WATER_TABLE, rc._WATER_VISCOSITY), (rc._RP1_TABLE, rc._RP1_VISCOSITY))


@pytest.mark.parametrize('tablo, sutun', SUTUN)
def test_viskozite_tam_tabloyla_bit_ayni(tablo, sutun):
    alt, ust = float(tablo[0, 0]), float(tablo[-1, 0])
    uretec = random.Random(310)
    noktalar = [uretec.uniform(alt - 60.0, ust + 400.0) for _ in range(20000)]
    noktalar += [float(t) for t in tablo[:, 0]] + [math.nextafter(ust, 0), math.nextafter(alt, 1e9)]
    for t in noktalar:
        kis = min(max(t, alt), ust)
        assert rc._interp_viscosity(sutun, t) == rc._interp_table(tablo, t)['viscosity']
        assert rc._interp_viscosity(sutun, t) == float(np.interp(kis, tablo[:, 0], tablo[:, 4]))


@pytest.mark.parametrize('tablo, sutun', SUTUN)
def test_nan_sicaklik_bant_ucuna_dusmez(tablo, sutun):
    assert math.isnan(rc._interp_viscosity(sutun, float('nan')))


def test_bartz_oncarpani_tek_formulle_bit_ayni():
    a, u = HeatTransferAnalyzer(), random.Random(311)
    for _ in range(4000):
        gaz = dict(gas_viscosity=u.uniform(4e-5, 1.2e-4), gas_cp=u.uniform(1500, 9000),
                   prandtl=u.uniform(0.4, 0.9), gamma=u.uniform(1.1, 1.35))
        d, p, cs, tc = u.uniform(.01, .4), u.uniform(1e6, 2e7), u.uniform(1400, 2400), u.uniform(2500, 3700)
        rc_dt, oran, mach, tw = u.uniform(.4, 1.5), u.uniform(.02, 1), u.uniform(.05, 4), u.uniform(300, 1500)
        on, m2, us = a._bartz_station_terms(d, p, cs, gaz, rc_dt, oran, mach)
        h = on * (1.0 / ((0.5 * (tw / tc) * m2 + 0.5) ** 0.68 * us))
        assert h == a._bartz_coefficient(d, p, cs, gaz, tc, tw, rc_dt, area_ratio_local=oran, mach_local=mach)
