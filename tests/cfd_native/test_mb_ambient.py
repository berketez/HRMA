# -*- coding: utf-8 -*-
"""COKBLOK · ortam sınır koşulları: uzak alan, durgun hava, basınç çıkışı, dudak.

Ölçütlerin kaynağı:

* karakteristik kip: tanım denklemleri R⁺, R⁻, entropi, teğet hız (CFL3D el
  kitabı, NASA/TM-1998-208444, Denk. 6-6…6-10) yuvarlama düzeyinde;
* düzlem dalga: homentropik giden basit dalgada sınır durumu iç durumun
  KENDİSİDİR → yansıma katsayısı analitik 0; ayrık ölçüt ≤ %1;
* silindirik dalga: 1B karakteristik koşul eğri dalgada tam geçirgen değildir.
  Doğrusal akustikte sınır p' = ρ a u'_r demektir; e^{iωt} ile giden
  P·H₀⁽²⁾(kr) dalgasına C·J₀(kr) eklenir,
      C/P = −(H₀⁽²⁾ + i H₁⁽²⁾)/(J₀ + i J₁)   (z = kR),  |C/P| → 1/(2kR).
  Ölçüt: ölçülen yansıma dalga biçimi bu öngörüye, öngörünün tepesinin %25'i
  içinde uyar (ölçümden önce konan pay: ikinci mertebe şema + minmod);
* durgun kip: Python kâhini ``inlet_state_from_stagnation`` ≤ 1e-12 ve
  Bernoulli limiti (sapma M²/4, seri açılımı);
* basınç çıkışı / duvar / ayna: Python çekirdeği ≤ 1e-12;
* durgun ortam üç blokta (dudak + geri uzantı) kıpırdamaz: ≤ 1e-12.
"""

from __future__ import annotations

import numpy as np
import pytest

from tests.cfd_native.test_mb_grid import BUILDS, measure

GAMMA = 1.4      # mb_measure.AIR_G (soğuk hava girdisi)


@pytest.fixture(scope='module', params=BUILDS)
def ambient(request):
    return measure(request.param, 'ambient')


def test_ic_durum_ortamla_ayniysa_sinir_da_ortamdir(ambient):
    assert len(ambient['identity']) == 6
    for case, v in ambient['identity'].items():
        assert v <= 1e-14, (case, v)


def test_karakteristik_kip_tanim_denklemleri(ambient):
    d = ambient['characteristic']
    assert d['inflow_count'] > 500 and d['outflow_count'] > 500, d
    for name in ('r_plus', 'r_minus', 'entropy', 'tangential'):
        assert d[name] <= 1e-13, (name, d)


def test_supersonik_dallar_tam_kopya(ambient):
    assert ambient['supersonic'] == {'out_equals_interior': True,
                                     'in_equals_ambient': True}


def test_homentropik_giden_dalgada_sinir_durumu_ic_durumdur(ambient):
    """p/p_a = 0,5…2,5 (doğrusal olmayan), eğik yüz normali."""
    assert ambient['simple_wave'] <= 1e-13


def test_duzlem_dalga_yansimasi(ambient):
    d = ambient['planar']
    for case, v in d.items():
        if case.startswith('characteristic'):
            assert v <= 1e-2, (case, v)
    # Ters kanıt: p_a dayatan durgun kip dalgayı GERİ yansıtır (katsayı −1,
    # sayısal sönümle azalmış); kip seçimi ölçülebilir bir farktır.
    assert d['stagnant_A0.001_n200'] >= 0.5


def _hankel_prediction(c):
    from scipy.special import hankel2, jv

    wide = np.array(c['wide'])
    n = wide.size
    size = 16 * n
    p = np.fft.rfft(wide, size)
    k = 2.0 * np.pi * np.arange(p.size) / (size * c['c_dt'])
    out = np.zeros_like(p)
    kk = k[1:]                       # ω = 0: 2B dalganın ∫p dt'si sıfırdır
    z = kk * c['R']
    amp = -p[1:] / hankel2(0, kk * c['r_probe']) * (
        (hankel2(0, z) + 1j * hankel2(1, z)) / (jv(0, z) + 1j * jv(1, z)))
    out[1:] = amp * jv(0, kk * c['r_probe'])
    return np.fft.irfft(out, size)[:n]


def test_silindirik_dalga_yansimasi_dogrusal_akustikle_uyumlu(ambient):
    peaks = {}
    for case, c in ambient['cylindrical'].items():
        measured = np.array(c['cut']) - np.array(c['wide'])
        predicted = _hankel_prediction(c)
        top = np.max(np.abs(predicted))
        assert np.max(np.abs(measured - predicted)) <= 0.25 * top, (
            case, np.max(np.abs(measured)), top)
        peaks[case] = np.max(np.abs(measured)) / np.max(np.abs(c['wide']))
    # 1/(2kR): sınır iki kat (dalga boyuna göre) uzağa → yansıma yarıya.
    ratio = peaks['R/sigma=6'] / peaks['R/sigma=12']
    assert 1.6 <= ratio <= 2.4, peaks


def test_durgun_rezervuar_kipi(ambient):
    d = ambient['stagnant']
    assert d['inflow_count'] == 30
    assert d['vs_python'] <= 1e-12, d
    assert d['total_enthalpy'] <= 1e-13 and d['entropy'] <= 1e-13, d


def test_emiste_kiplerin_basinc_dususu(ambient):
    """Kararlı emişte Bernoulli ⟷ akustik: kip seçiminin gerekçesi.

    M₀ = u_n/a_a ile durgun kip p/p_a = (1 − (γ−1)M₀²/2)^{γ/(γ−1)} →
    Δp/(−½ρu²) − 1 = −M₀²/4 + O(M₀⁴); karakteristik kip p/p_a =
    (1 − (γ−1)M₀/2)^{2γ/(γ−1)} → Δp/(−ρau) − 1 = −(γ+1)M₀/4 + O(M₀²)."""
    d = ambient['entrainment']
    assert d['stagnant_vs_bernoulli'] <= 0.25 * 1.01, d
    assert d['char_vs_acoustic'] <= 0.25 * (GAMMA + 1.0) * 1.01, d


def test_basinc_cikisi_python_karakteristik_daliyla_ayni(ambient):
    d = ambient['outlet_vs_python']
    assert d['rel'] <= 1e-12, d
    assert 500 < d['subsonic'] < d['count'], 'iki dal da sınanmalı'
    # 22 Ara 2026: durgun ortamda geri akış uzak alan değişmezinden değil,
    # ortamın durma hâlinden emilir (entrained_state). Uzak alan dalı sıcak jet
    # -1 m/s dönerken +1434 m/s veriyordu.
    assert ambient['outlet_backflow_is_far_field'] is False


def test_duvar_akisi_ve_aynalar_python_ile_ayni(ambient):
    d = ambient['wall_flux']
    assert d['rel'] <= 1e-12, d
    assert d['min_is_negative'] and d['mass_energy_zero'], d
    assert ambient['mirror'] == {'slip_wall': 0, 'noslip_wall': 0}


def test_durgun_ortam_uc_blokta_kipirdamaz(ambient):
    """100 yerel-Δt adımı; dudak duvarı, dış duvar, iki uzak alan kipi."""
    for mode, d in ambient['quiescent'].items():
        assert d['pressure'] <= 1e-12 and d['mach'] <= 1e-12, (mode, d)


def test_fail_closed_retler(ambient):
    assert ambient['stagnant_coflow_code'] == 'ortam/kip'
    assert ambient['vacuum_code'] == 'uzak_alan/vakum'
    assert ambient['bad_state_code'] == 'durum/fiziksel_degil'
    assert ambient['negative_pressure_code'] == 'durum/fiziksel_degil'
    assert ambient['bad_gamma_code'] == 'durum/gamma'
