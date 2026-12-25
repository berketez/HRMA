# -*- coding: utf-8 -*-
"""Çözücü doğrulaması; ölçütler native/liquid/KABUL.md (gevşetilmez)."""

import math

import pytest

from hrma.analysis import slosh_analysis as sa
from tests.liquid_native import arac_yukle, dogrulama

HACIM = 1e-6


def _hacim(s):
    assert s['volume_drift'] <= HACIM and s['clip'] <= HACIM, s


def test_k2_hidrostatik_denge_egri_duvarda():
    s = dogrulama('hydrostatic')
    _hacim(s)
    assert s['speed_max_over_sqrt_gR'] <= 1e-4
    assert abs(s['force_over_weight'] - 1) <= 0.01


def test_k2b_laplace_sicramasi():
    s = dogrulama('laplace')
    assert abs(s['pressure_jump_error']) <= 0.02
    assert s['capillary_number'] <= 1e-3
    assert s['curvature_fallback'] == 0


def test_k3_baraj_yikilmasi_martin_moyce():
    s = dogrulama('dam_break:per_a=16')
    _hacim(s)
    assert len(s['front']) == 17                  # Z = 5'e kadar her deney noktası
    assert s['front_mean_abs'] <= 0.10
    assert len(s['top']) == 5 and s['top_mean_abs'] <= 0.10


@pytest.mark.parametrize('nx', [32, 64])
def test_k4_dikdortgen_frekans(nx):
    s = dogrulama(f'slosh_rectangle:nx={nx}')
    _hacim(s)
    assert abs(s['frequency_error']) <= 0.01
    assert s['numerical_damping_ratio'] <= 0.002   # simplektik sıra: sönüm yok


def test_k5_silindir_eksenel_mod():
    s = dogrulama('slosh_axisymmetric:nr=48')
    _hacim(s)
    assert abs(s['frequency_error']) <= 0.01


def test_k6_silindir_yanal_mod_hrma_modulu():
    s = dogrulama('slosh_cylinder:nr=12')
    _hacim(s)
    m = sa.silindir_esdeger_model(s['radius'], s['fill_height'])
    w = math.sqrt(9.80665 * m['kappa1_1m'])
    assert s['omega_single_phase'] == pytest.approx(w, rel=1e-6)
    assert abs(s['omega'] / w - 1) <= 0.02


def test_k6b_iki_akiskanli_frekans_yakinsar():
    """Doymuş N₂O: hata ızgarayla birinci mertebeden iner ve tek fazlı
    formülden (HRMA'nın bugünkü yayımı) ayrılır."""
    e = [abs(dogrulama(f'slosh_rectangle:nx={n},n2o=true')['frequency_error'])
         for n in (16, 32, 64)]
    assert e[0] > e[1] > e[2] and e[2] <= 0.02
    assert e[1] / e[2] > 1.7


def test_k7_zorlanmis_calkanti():
    s = dogrulama('forced_slosh:omega_ratio=1.0,nx=40')
    _hacim(s)
    assert abs(s['error']) <= 0.15


def test_k9_gaz_emme_yuksekligi():
    s = dogrulama('ingestion:drain_cells=4')
    assert s['ingestion_time'] is not None
    assert abs(s['error']) <= 0.15


def test_kritik_yukseklik_katsayisi_turetimi():
    """z⁴(H − z) en büyüğü sayısal olarak: Q²/(8π²g') = en büyük → K ≈ 0,69."""
    v = arac_yukle('verification')
    en_buyuk = max((i / 1e4) ** 4 * (1 - i / 1e4) for i in range(10001))
    k = (1 / (8 * math.pi ** 2 * en_buyuk)) ** 0.2
    assert v.critical_height(1.0, 1.0) == pytest.approx(k, rel=1e-6)
    assert round(k, 2) == 0.69                    # Lubin & Springer 1967


def test_iki_akiskanli_kuram_tek_fazli_sinirda_hrma_modulu():
    v = arac_yukle('verification')
    r, h = 0.10605, 0.4507
    kappa = 1.8411837813406593 / r
    tek = math.sqrt(9.80665 * sa.silindir_esdeger_model(r, h)['kappa1_1m'])
    assert v.two_layer_omega(kappa, h, 0.08, 1000.0, 1e-9) == pytest.approx(tek, rel=1e-6)
    # Doymuş N₂O'da (ρ_g/ρ_l = 0,20) tek fazlı formül frekansı belirgin yüksek verir.
    n2o = v.two_layer_omega(kappa, h, 0.0795, 785.104, 157.986)
    assert 0.79 < n2o / tek < 0.82


def test_k11_halka_perde_sonumu_miles():
    s = dogrulama('baffle:nr=16')
    # Genlik koşu boyunca azalır: Miles sönümü aynı süre boyunca bütünlenir.
    eta, n = s['amplitude_ratio'], 400
    for _ in range(n):
        g = sa.halka_bafl_sonumu(s['width_ratio'], s['depth_ratio'], eta)['gamma']
        eta *= math.exp(-g * 2 * math.pi * s['periods'] / n)
    miles = math.log(s['amplitude_ratio'] / eta) / (2 * math.pi * s['periods'])
    assert 0.5 <= s['damping'] / miles <= 2.0
    assert s['bare_damping'] < 0.1 * s['damping']


def test_k12_kuvvet_momentum_dengesi():
    s = dogrulama('force:nr=12')
    _hacim(s)
    assert s['rms_difference'] <= 0.05
