"""V310 / B27 — çevrim ömrü kesitinin ağı: tek dar üçgen kesiti düşürmez.

Paketteki sıvı örnek 1,5 mm astarla ``/api/liner-life``ta "en küçük üçgen
açısı 8,3° < 12°" diye duruyordu: sınır noktaları sık, iç noktalar seyrek
kalıyordu. Açı kapısı aynen durur; dar üçgenin çevrel merkezine nokta eklenir.
"""

import math

import numpy as np
import pytest

from hrma.analysis import liner_life as L
from hrma.fea3d import cases_channel_wall as C

RG = 0.030


def _vaka(t, tc, w, h, n, rg=RG):
    m = C._malzeme('cucrzr', None)
    return C.ChannelWallCase('x', rg, t * 1e-3, h * 1e-3, tc * 1e-3, w * 1e-3,
                             n, 2.5e-4, 5e6, 8e6, m, m, 293.15, 2e3, 3400.0,
                             2e4, 350.0)


def _alan(c):
    """Yarım adım kesitinin alanı: halka dilimi − yarım kanal (köşe yayıyla)."""
    rg, rb, rt, ro = c.radii
    return 0.5 * c.beta * (ro**2 - rg**2), 0.5 * c.w_channel_m * c.h_channel_m


@pytest.mark.parametrize('olcu', [
    (1.5, 2.5, 3.0, 2.0, 48, 0.06652590689509373),   # sıvı örnek, 1,5 mm astar
    (1.2, 1.0, 3.0, 2.0, 49, RG)])
def test_eskiden_reddedilen_kesit_kurulur(olcu):
    c = _vaka(*olcu)
    pm, _, _ = C._kesit(c, *L.mesh_size(c))
    assert pm.info['min_angle_deg'] >= C.MIN_ANGLE_DEG
    assert 0 < pm.info['refine_points'] < C.REFINE_MAX_POINTS
    tam, kanal = _alan(c)
    assert pm.info['area_m2'] == pytest.approx(tam - kanal, rel=0.02)
    # Bütün üçgenler doğru yönde ve sınır kenarları yerinde.
    assert np.all(C._alan(pm.pts, pm.tri) > 0)
    etiket = {e[0] for e in pm.edges.values()}
    assert etiket == {'SYM0', 'SYMB', 'CHANNEL', 'GAS', 'OUTER', 'INTERFACE'}


def test_ilk_kurulumu_gecen_kesit_bit_ayni(monkeypatch):
    c = _vaka(1.0, 3.0, 3.0, 2.0, 47)
    boyut = L.mesh_size(c)
    pm, _, _ = C._kesit(c, *boyut)
    assert 'refine_points' not in pm.info

    def calisma(*_a):
        raise AssertionError('kapıyı geçen ağ bölünmez')
    monkeypatch.setattr(C, '_dar_ucgenleri_bol', calisma)
    tek, _, _ = C._kesit(c, *boyut)
    assert np.array_equal(pm.pts, tek.pts) and np.array_equal(pm.tri, tek.tri)


def test_kapi_gevsetilmez(monkeypatch):
    """Bölme yetmiyorsa kesit yine reddedilir."""
    monkeypatch.setattr(C, '_dar_ucgenleri_bol', lambda B, q, *a: q)
    c = _vaka(1.5, 2.5, 3.0, 2.0, 48, 0.06652590689509373)
    with pytest.raises(C.CaseError, match='en küçük üçgen açısı 7.9° < 12'):
        C._kesit(c, *L.mesh_size(c))


@pytest.mark.parametrize('t', [0.7, 0.8, 1.0, 1.5, 2.0])
def test_olcu_taramasinda_ret_yok(t):
    for tc in (1.0, 3.0, 4.0):
        for w, h in ((2.0, 1.2), (3.0, 2.0), (3.5, 3.0)):
            n = int(2 * math.pi * (RG + t * 1e-3) / ((w + 1.0) * 1e-3))
            c = _vaka(t, tc, w, h, n)
            pm, _, _ = C._kesit(c, *L.mesh_size(c))
            assert pm.info['min_angle_deg'] >= C.MIN_ANGLE_DEG


def test_kalin_astarli_ornekte_omur_uca_kadar_hesaplanir():
    from hrma.app import app
    from tests.test_v310_sayi_sivi_k7 import ORNEK
    r = app.test_client().post('/calculate_liquid', json=dict(
        ORNEK, chamber_wall_thickness=1.5))
    assert r.status_code == 200
    o = L.assess(r.get_json())
    assert o['status'] == 'ok', o.get('message')
    c = o['cycle_life']
    assert 1 < c['cycles_low'] < c['cycles_high']
