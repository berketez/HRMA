"""Dönel kesit çevresinde OCC toleransı kadar açık kalan uçlar (V310/T13).

Örnek sıvı motorda titreşim kartı ağ kuramıyordu: soğutma ceketinin kesitinde
iki eğrinin ucu 0,013 mm ayrıydı ve çevre "kapalı eğri değil" diye reddedildi.
"""
import math

import numpy as np
import pytest

from hrma.fea3d import mesh_gmsh as mg


def _kare(bosluk):
    """10 mm karenin çevresi; son köşede bosluk mm açıklık [mm]."""
    nokta = [(0.0, 20.0), (10.0, 20.0), (10.0, 30.0), (0.0, 30.0),
             (0.0, 20.0 + bosluk)]
    parca = {'p': [(0, 1), (1, 2), (2, 3), (3, 4)]}
    return nokta, {k: True for k in parca['p']}, parca


def test_tolerans_kadar_acik_uc_kapanir():
    nokta, kenar, parca = _kare(0.013)
    mg._uclari_kaynat(nokta, kenar, parca)
    V = mg._donel_hacim(np.array(nokta), parca['p'], 'p')
    # halka: pi (R2^2 - R1^2) L
    assert V == pytest.approx(math.pi * (30.0 ** 2 - 20.0 ** 2) * 10.0, rel=1e-9)
    assert set(kenar) == set(parca['p'])


def test_gercek_acik_kesit_reddedilir():
    nokta, kenar, parca = _kare(0.5)
    mg._uclari_kaynat(nokta, kenar, parca)
    with pytest.raises(mg.GmshMeshError):
        mg._donel_hacim(np.array(nokta), parca['p'], 'p')
