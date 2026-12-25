"""A8 ASTAR ÖMRÜ — ateşleme çevrimi kesiti (``hrma.fea3d.cases_liner_life``).

Ölçütler: docs/scofield/raw/OH/V310/astar-omru/OLCUT.md (K5, K6, G1, G3).
Ayrıntılı yakınsama ve CalculiX kıyası aynı dizinin ``olcum/`` betiklerinde.
"""

import math
from dataclasses import replace

import numpy as np
import pytest

from hrma.analysis import liner_life as L
from hrma.fea3d.cases_channel_wall import (CaseError, ChannelWallCase,
                                           channel_wall_mesh,
                                           solve_channel_wall)
from hrma.fea3d.cases_liner_life import (FiringCycle, _geo,
                                         cycle_temperatures,
                                         section_from_case, solve_cycles,
                                         steady_temperature)
from hrma.fea3d.model import Material3D

LIN = Material3D(E=128e9, nu=0.33, alpha=17.5e-6, conductivity=335.0,
                 source='deneme')
KAB = Material3D(E=200e9, nu=0.29, alpha=13e-6, conductivity=11.4,
                 source='deneme')
#: Uzay motorunun boğazına yakın sayılar (programın çözümünden, yuvarlak).
C = ChannelWallCase('bogaz', 0.0296, 1e-3, 2e-3, 2e-3, 3e-3, 42, 0.25e-3,
                    2.84e6, 7.64e6, LIN, KAB, 293.15, 2100.0, 3460.0, 1.6e4,
                    363.0)
CY = FiringCycle(293.15, 0.05, 48.0, 0.1, 3.0, 300.0, p_coolant_cold_pa=1e5)


@pytest.fixture(scope='module')
def kesit():
    return section_from_case(C, L.section_materials('cucrzr', 'inconel_718'),
                             0.4e-3, 0.12e-3)


def test_kararli_isi_dengesi_ve_3b(kesit):
    """K5: giren ısı = çıkan ısı; gaz yüzü 3B sektörle ≤ %1."""
    from hrma.fea3d.cases_liner_life import _film
    T = steady_temperature(kesit)
    X = kesit.model.X
    _, g = _film(X, kesit.edges['GAS'])
    _, s = _film(X, kesit.edges['CHANNEL'])
    gir = C.h_gas_w_m2k * float(g @ (C.T_aw_K - T))
    cik = C.h_coolant_w_m2k * float(s @ (T - C.T_coolant_K))
    assert abs(gir / cik - 1) < 1e-3
    r = solve_channel_wall(C, channel_wall_mesh(C, 0.4e-3, 0.1e-3))
    assert abs(T[kesit.edges['GAS']].max()
               / r['summary']['temperature']['hot_max_K'] - 1) < 0.01


def test_cevrim_akma_ve_oturma(kesit):
    r = solve_cycles(kesit, CY, 3)
    a = [c['governing']['strain_range'] for c in r['cycles']]
    z = r['summary']
    assert 0.003 < a[-1] < 0.012                 # her ateşlemede akar
    assert abs(a[-1] / a[-2] - 1) < 0.02         # döngü oturdu
    assert z['governing']['plastic_increment'] > 1e-3
    assert z['corner']['strain_range'] > a[-1]   # köşe yığılması ayrı okunur
    assert z['solver']['outside_material_table'] == []
    # Çevrim başı/sonu soğuk ve basınçsız: net kuvvet 0, gerilme dengede
    st = r['state']
    assert st.names[-1] == 'rest'
    w = kesit.model.w
    assert abs(np.sum(w * st.sig[-1][..., 2])) < 1e-3 * np.sum(
        w * np.abs(st.sig[-1][..., 2]))


def test_hizli_rampa_daha_buyuk_aralik(kesit):
    h, y = (solve_cycles(kesit, replace(CY, ramp_s=r), 2)['summary'][
        'governing']['strain_range'] for r in (0.05, 3.0))
    assert h > 1.03 * y


def test_isil_yuk_yoksa_birim_uzama_kucuk(kesit):
    s = replace(C, h_gas_w_m2k=1e-6)
    soguk = section_from_case(s, L.section_materials('cucrzr', 'inconel_718'),
                              0.45e-3, 0.12e-3)
    z = solve_cycles(soguk, replace(CY, T_coolant_cold_K=293.15), 2)['summary']
    assert z['governing']['strain_range'] < 0.0035


def test_isil_cozum_paylasilir(kesit):
    """Aynı sıcaklık alanı verilirse sonuç bit bit aynı."""
    t = cycle_temperatures(kesit, CY)
    a = solve_cycles(kesit, CY, 2)['summary']['governing']['strain_range']
    b = solve_cycles(kesit, CY, 2, temps=t)['summary']['governing'][
        'strain_range']
    assert a == b


def test_geometrik_adimlar():
    d = _geo(20.0, 14, 0.0125)
    assert abs(d.sum() - 20.0) < 1e-9 and np.all(np.diff(d) >= 0)
    assert np.allclose(_geo(1.0, 4, 0.5), 0.25)


def test_gecersiz_cevrim_reddedilir(kesit):
    with pytest.raises(CaseError):
        cycle_temperatures(kesit, replace(CY, burn_s=0.01))


NASA = ChannelWallCase(                    # TM X-73665 / CR-159522 silindiri
    'nasa', 0.03302, 0.889e-3, 1.27e-3, 5.03e-3, 1.69e-3, 72, 0.2e-3, 2.78e6,
    6.55e6, LIN, KAB, 293.15, 54e6 / (3364.0 - 805.0), 3364.0, 2.09e5, 50.0)
NASA_CY = FiringCycle(28.0, 0.05, 1.55, 0.3, 1.65, 28.0,
                      p_coolant_cold_pa=5.1e6, p_gas_cold_pa=0.0965e6,
                      h_coolant_cold_w_m2k=1.02e5, steady=False,
                      end='coolant', coolant_wall_exponent=0.55)


def test_nasa_silindiri_omru_3_kat_icinde():
    """G1/G3: OFHC 805 K — ölçülen 257 çevrim (T = 4520·N^−0,205 °R);
    NARloy-Z 556–688. Sıralama: OFHC < NARloy-Z."""
    n = {}
    for a in ('ofhc', 'narloy_z'):
        s = section_from_case(NASA, L.section_materials(a, 'ef_copper'),
                              0.45e-3, 0.1e-3)
        z = solve_cycles(s, NASA_CY, 2, T_init_K=28.0)['summary']
        f = L.fatigue_fit(L.load_records()['alloys'][a]['fatigue_rows'])
        n[a] = L.life_cycles(f, z['governing']['strain_range'])
        if a == 'ofhc':
            assert abs(z['T_hot_max_K'] - 805) < 25
    olcu = (4520 / (1.8 * 805)) ** (1 / 0.205)
    assert 1 / 3 < n['ofhc'] / olcu < 3
    assert 1 / 3 < n['narloy_z'] / math.sqrt(556 * 688) < 3
    assert n['ofhc'] < n['narloy_z']
