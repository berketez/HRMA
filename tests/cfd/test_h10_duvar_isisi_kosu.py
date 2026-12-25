# -*- coding: utf-8 -*-
"""Cidar ısı akısı koşusu gerçek çekirdekle (H10): duvar sıcaklığı eğrisi, aşamalar, ilerleme.

Tam koşu dakikalar sürer (``native/cfd/tools/duvar_isisi/motor_isi.py``); burada çok kaba ağ ve
birkaç çevrim yeter: sınanan, eğrinin çözücüye ve hükme ulaşması ile yolun sözleşmesidir.

CI'da ``cfd-native-linux`` ve ``cfd-native-windows`` işlerinde koşar; ana iş C++ derlemediği
için dosyayı toplamaz (küme ``tests.cfd_native.derle`` kullanımından türetilir:
``tools/cfd_native_platform_olcum.py``).
"""

from __future__ import annotations

import json
import pathlib
import sys

import numpy as np
import pytest

from hrma.cfd import wall_heat as wh
from hrma.cfd import wall_heat_gate as gate
from tests.cfd_native import derle

CIKTI = pathlib.Path(__file__).resolve().parents[2] / 'native/cfd/tools/duvar_isisi/cikti'
AG = ({'y_plus': 40.0, 'nj': 12},)


def _istek(T_w):
    z = np.linspace(0.0, 0.2, 41)
    r = 0.02 + 0.6 * (z - 0.08) ** 2 / (0.05 + np.abs(z - 0.08))
    return dict(nozzle_contour={'points': np.stack([z, r], 1).tolist()}, P0_Pa=4e6, T0_K=3000.0,
                gamma=1.2, R_J_per_kgK=350.0, wall_temperature_K=T_w)


@pytest.fixture(scope='module')
def native():
    """``ref`` yapı: gerekirse derlenir; önkoşul yoksa adıyla atlanır, CI'da hatadır."""
    site = derle('ref')['site']
    if site not in sys.path:
        sys.path.insert(0, site)
    import hrma_cfd_native as mod
    assert mod.build_info()['build'] == 'ref', mod.build_info()
    return mod


@pytest.fixture()
def kisa(monkeypatch):
    monkeypatch.setattr(wh, 'STAGES', (({}, {'max_cycles': 3}), ({}, {'max_cycles': 2})))


def _duvar(native, T_w):
    """Tek ağın duvar akısı ve özeti (hükümden bağımsız)."""
    from hrma.cfd.gas_transport import resolve_gas_transport
    c = wh.read_request(_istek(T_w))
    t = resolve_gas_transport(gamma=c['gamma'], T_ref=c['T0'], molecular_weight=8314.462618 / c['R'])
    d1 = wh.first_cell(c, t, AG[0]['y_plus'])
    grid, n1 = wh.build_grid(c, AG[0]['nj'], d1)
    return wh.solve_level(native, c, t, (grid, n1, d1))


def test_sabit_egri_tek_degerle_ayni(native, kisa):
    a, b = _duvar(native, 1200.0), _duvar(native, dict(z_m=[0.0, 0.05, 0.2], T_K=[1200.0] * 3))
    for ad in ('q', 'tau', 'y_plus', 'U', 'nu_tilde'):
        assert np.array_equal(a[ad], b[ad]), ad
    assert a['summary']['cycles'] == 4 + 3      # iki aşama, her birinin ilk kaydı dahil


def test_egri_cozucuye_ve_hukme_ulasir(native, kisa):
    """Boğaz çevresi ısıtılınca akı orada düşer, uçta değişmez; hüküm iki ucu da görür."""
    e = dict(z_m=[0.0, 0.06, 0.08, 0.1, 0.2], T_K=[1200.0, 1200.0, 2400.0, 1200.0, 1200.0])
    a, b = _duvar(native, 1200.0), _duvar(native, e)
    zt = 0.08
    i = int(np.argmin(np.abs(b['z'] - zt)))
    # ağ boğaz duvar sıcaklığından seçilir: iki koşunun istasyonları aynı değildir
    q_a = float(np.interp(zt, a['z'], a['q']))
    assert b['q'][i] < 0.6 * q_a
    s = b['summary']
    assert s['wall_to_total_temperature'] == pytest.approx(0.4, abs=1e-9)
    assert 0.75 < s['wall_to_total_temperature_max'] <= 0.8


def test_ilerleme_gercek_sayactir(native, kisa):
    satir = []
    y = wh.run(_istek(1200.0), native=native, enabled=True, grids=AG,
               progress=lambda *a: satir.append(a))
    assert satir[0][:3] == ('wall_mesh', 0, 1) and satir[0][3]['residual'] is None
    assert all(a[0] == 'wall_mesh' and a[1] == 0 and a[2] == 1 for a in satir)
    assert all(a[3]['target'] == gate.RESIDUAL_LIMIT and a[3]['march'] == 1 for a in satir)
    # üç çevrimde oturmaz: hiçbir alanda ısı akısı yok, nedeni adıyla
    assert y['wall_heat_flux_status'] == 'withheld' and 'not_converged' in y['wall_heat_flux_reasons']
    assert y['heat_flux_W_m2'] is None and y['peak_heat_flux_W_m2'] is None
    assert all('peak_heat_flux_W_m2' not in g for g in y['grids'])
    assert len(y['wall_temperature_K']) == len(y['z_m']) == len(y['bartz_heat_flux_W_m2'])
