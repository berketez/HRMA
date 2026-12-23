"""V36/KARARSIZLIK — n–τ kuramı: SP-194 kapalı biçimleri ve şekilleri.

Ölçütler: docs/scofield/raw/OH/V310/kararsizlik/OLCUTLER.md (B, F, G).
Tutmayanlar xfail(strict) olarak durur; gevşetilmedi.
"""
import json
import math

import numpy as np
import pytest
from scipy.optimize import brentq

from hrma.analysis.acoustic_modes import transverse_root
from hrma.stability import n_tau as nt
from hrma.stability.n_tau import CombustionProfile, NTauMode
from hrma.stability.nozzle_admittance import (ConvergentNozzle,
                                              admittance_of_chamber_frequency,
                                              short_nozzle_admittance)

G = 1.2
S_1T, S_2T, S_3T, S_1R = (transverse_root(*k)
                          for k in ((1, 0), (2, 0), (3, 0), (0, 1)))


@pytest.mark.parametrize('j, s, prof', [
    (1, 0.0, CombustionProfile.linear(0.6)),
    (2, 0.0, CombustionProfile.linear(0.4)),
    (1, 0.0, CombustionProfile.concentrated()),
    (0, S_1T, CombustionProfile.linear(1.0)),
    (0, S_1T, CombustionProfile.concentrated())])
def test_dogrusal_buyumenin_sifiri_sp194_notr_egrisi(j, s, prof):
    """B-1: ≤ 1e-8; tam kök küçük Mach'ta aynı eğriye M² ile iner."""
    ratio = 0.35
    gr = (nt.gain_threshold_transverse(G, ratio) if s else
          nt.gain_threshold_longitudinal(prof, G, j, ratio))
    mode = NTauMode(1.0, 2.0, 1.0, G, 0.1, ratio * 0.1, prof, axial_j=j,
                    s_transverse=s)
    for share in (0.2, 0.35, 0.5, 0.7):
        tau = share * 2.0 * math.pi / mode.omega0
        n = brentq(lambda v: mode.first_order_growth(v, tau), 0.0, 1e3,
                   xtol=1e-13)
        assert n == pytest.approx(
            nt.neutral_interaction_index(gr, share), rel=1e-8)
    errors = []
    for mach in (1e-2, 1e-3):
        small = NTauMode(1.0, 2.0, 1.0, G, mach, ratio * mach, prof,
                         axial_j=j, s_transverse=s)
        p = small._neutral_response(small.omega0, 1.0 + 0j)
        errors.append(abs(p.real / gr - 1.0))
    assert errors[1] < 1e-5 and errors[1] <= errors[0] / 50.0 + 1e-14


def test_notr_egrinin_tabani():
    """B-2."""
    assert nt.neutral_interaction_index(1.7, 0.5) == pytest.approx(
        0.85, rel=1e-9)
    assert nt.neutral_interaction_index(1.7, 1.0) == math.inf


_FIG_422E = [(1, 0.64, 0.2, 0.77), (1, 0.64, 0.4, 1.15),
             pytest.param(1, 0.64, 0.6, 1.66, marks=pytest.mark.xfail(
                 strict=True, reason='B-3: %18,9 fark, ölçüt %10')),
             (1, 0.64, 0.8, 1.92), (1, 0.64, 1.0, 1.67),
             (2, 1.00, 0.2, 1.80), (2, 1.00, 0.37, 2.85),
             (2, 1.00, 0.65, 2.00), (2, 1.00, 0.9, 2.49),
             (2, 1.00, 1.0, 2.43)]


@pytest.mark.parametrize('j, n0, xc, figure', _FIG_422E)
def test_sp194_sekil_422e_yanma_dagilimi(j, n0, xc, figure):
    """B-3: tek katsayı x_c = 0 noktasından; ≤ %10."""
    ratio = (2.0 * n0 - 1.0) * G
    n_m = 0.5 * nt.gain_threshold_longitudinal(
        CombustionProfile.linear(xc), G, j, ratio)
    assert n_m == pytest.approx(figure, rel=0.10)


@pytest.mark.parametrize('s, tau', [(S_1T, 1.70), (S_1R, 0.82)])
def test_sp194_sekil_422g_enine(s, tau):
    """B-4: ū_e = 0,10, düzgün enjeksiyon; n_M ≤ %10, τ_M ≤ %5."""
    low = NTauMode(1.0, 2.0, 1.0, G, 0.1, 0.0, CombustionProfile.linear(1.0),
                   s_transverse=s).minimum_interaction_index()
    assert low['n_min'] == pytest.approx(0.97, rel=0.10)
    assert low['tau_s'] == pytest.approx(tau, rel=0.05)


_X = np.array([0.0, 1.1, 1.85, 5.1, 6.7])
_U = np.array([0.0, 0.002, 0.037, 0.048, 0.05]) / 0.05


def _princeton(length):
    return NTauMode(1.0, length, 1.0, G, 0.05,
                    short_nozzle_admittance(G, 0.05),
                    CombustionProfile(np.r_[_X, length] / length,
                                      np.r_[_U, 1.0]), axial_j=1)


@pytest.mark.parametrize('length, n_fig, tau_fig', [
    (8, 1.15, 8.0), (9, 1.045, 9.0), (10, 0.97, 10.0), (11, 0.90, 10.6),
    (13, 0.84, 12.5), (15, 0.78, 13.8)])
def test_sp194_sekil_422c_olculmus_dagilim(length, n_fig, tau_fig):
    """B-5: uydurulmuş katsayı YOK; n ≤ %15, τ ≤ %10."""
    low = _princeton(length).minimum_interaction_index()
    assert low['n_min'] == pytest.approx(n_fig, rel=0.15)
    assert low['tau_s'] == pytest.approx(tau_fig, rel=0.10)


def test_princeton_kararsiz_boy_araligi():
    """F-3: 1L yalnız 7,2–21,5 inç arasında büyür (Şek. 4.2.2b, O/F 2)."""
    n, tau = 1.5510, 9.1693          # iki sınırdan çözüldü: dis_vakalar.json
    assert 0.9 < n < 2.6             # Şek. 6.3.3d, O2/C2H5OH bandı
    for length, sign in ((7.0, -1), (7.5, 1), (12.0, 1), (21.0, 1),
                         (22.0, -1)):
        rate = _princeton(length).growth(n, tau)['growth_rate_1_s']
        assert rate * sign > 0.0


@pytest.mark.parametrize('nu, s, figure', [(1, S_1T, 1.40), (2, S_2T, 1.72),
                                           (0, S_1R, 1.00)])
def test_enjeksiyon_dagilimi_katsayisi(nu, s, figure):
    """B-6: r_i = 1; ≤ %3. Düzgün enjeksiyonda 1."""
    assert nt.injection_distribution_coefficient(
        nu, s, [1.0], [1.0]) == pytest.approx(figure, rel=0.03)
    r = (np.arange(400) + 0.5) / 400
    assert nt.injection_distribution_coefficient(
        nu, s, r, r) == pytest.approx(1.0, abs=1e-4)


def test_sp194_ornegi_baginti_kutusu():
    """B-7: 0,14–0,20 ms; uçlar ≤ %15."""
    c = nt.time_lag_correlation('unlike_hypergolic', 0.25, 500 * 6894.757,
                                0.075 * 0.0254)
    lo, hi = (c['tau_s'] * 1e3 * f for f in (0.75, 1.25))
    assert lo == pytest.approx(0.14, rel=0.15)
    assert hi == pytest.approx(0.20, rel=0.15)
    assert 0.6 < c['n'] < 0.8


def _example(s, j):
    """§6.3.4: 16 inç çap, 10 inç silindir, 6 inç yakınsak, boğaz 10 inç.

    a, metindeki 1T = 1700 Hz'ten; boğaz yayı 6 inçlik boyu tutacak biçimde.
    Yanma dağılımı kitapta verilmez: yarı boyda biten doğrusal yanma.
    """
    radius = 0.2032
    a = 1700.0 * 2.0 * math.pi * radius / S_1T
    nz = ConvergentNozzle(2.56, 30.0, 0.6, G)
    return NTauMode(radius, 0.254, a, G, nz.entrance_mach,
                    admittance_of_chamber_frequency(nz, s),
                    CombustionProfile.linear(0.5), axial_j=j,
                    s_transverse=s).minimum_interaction_index()


_XF = pytest.mark.xfail(strict=True, reason='B-8/B-9 ölçütü tutmuyor')


@pytest.mark.parametrize('s, j, tau_ms', [
    (S_1T, 0, 0.273), (S_2T, 0, 0.165), (S_1R, 0, 0.128),
    pytest.param(S_3T, 0, 0.105, marks=_XF), (0.0, 1, 0.242)])
def test_sp194_ornegi_gecikme(s, j, tau_ms):
    """B-8: ≤ %15 (3T %23 farkla tutmuyor)."""
    assert _example(s, j)['tau_s'] * 1e3 == pytest.approx(tau_ms, rel=0.15)


@pytest.mark.parametrize('s, n_fig', [
    (S_1T, 0.62), (S_2T, 0.62), pytest.param(S_1R, 0.63, marks=_XF),
    pytest.param(S_3T, 0.625, marks=_XF)])
def test_sp194_ornegi_etkilesim_indisi(s, n_fig):
    """B-9: enine ≤ %20 (1R ve 3T %22 farkla tutmuyor)."""
    assert _example(s, 0)['n_min'] == pytest.approx(n_fig, rel=0.20)


def test_sp194_ornegi_boyuna_kip_zor_surulur():
    """B-9: 1L'nin n_M'si 1'in üstünde; enine kipler çok aşağıda."""
    n_1l = _example(0.0, 1)['n_min']
    assert n_1l > 1.0
    assert n_1l > 2.0 * _example(S_2T, 0)['n_min']


def test_notrde_buyume_sifir_ustunde_arti_altinda_eksi():
    mode = NTauMode(1.0, 2.0, 1.0, G, 0.1, 0.05,
                    CombustionProfile.linear(0.6), axial_j=1)
    curve = mode.neutral_curve()
    i = int(np.argmin(curve['n']))
    n, tau = curve['n'][i], curve['tau_s'][i]
    assert abs(mode.growth(n, tau)['growth_rate_1_s']) < 1e-7
    assert mode.growth(1.1 * n, tau)['growth_rate_1_s'] > 0
    assert mode.growth(0.9 * n, tau)['growth_rate_1_s'] < 0


def test_kok_izleme_komsu_kipe_atlamaz():
    """Uzun oda, yüksek enine kip: sonuç, n'yi 0,01'lik sabit adımla
    artıran bağımsız izlemeyle aynı kök olmalı (kaba adım ~180 1/s'lik
    komşu köke düşüyordu)."""
    import cmath
    nz = ConvergentNozzle(4.0, 30.0, 1.0, 1.21)
    radius, a, tau = 0.0665, 1270.0, 5e-5
    mode = NTauMode(radius, 0.2664, a, 1.21, nz.entrance_mach,
                    admittance_of_chamber_frequency(nz, S_3T),
                    CombustionProfile.concentrated(), s_transverse=S_3T)
    got = mode.growth(2.4, tau)
    root, lag = mode._loaded_root(), tau * a / radius
    for i in range(1, 241):
        root, ok = mode._secant(
            lambda s, n=0.01 * i: mode._residual(
                s, n * (1.0 - cmath.exp(-s * lag))), root)
        assert ok
    assert got['status'] == 'ok'
    assert got['growth_rate_1_s'] == pytest.approx(root.real * a / radius,
                                                   rel=1e-6)


def test_bagintilar_bant_disinda_bos():
    ok = nt.time_lag_correlation('coaxial_nonhypergolic', 0.24, 80e5,
                                 critical_pressure_pa=5.043e6)
    assert ok['status'] == 'ok' and ok['n'] == 0.5
    cases = [
        dict(family='impinging_nonhypergolic', entrance_mach=0.2,
             chamber_pressure_pa=5e6, orifice_diameter_m=0.02,
             critical_pressure_pa=2.2e6),
        dict(family='impinging_nonhypergolic', entrance_mach=0.2,
             chamber_pressure_pa=5e6, orifice_diameter_m=0.001),
        dict(family='coaxial_nonhypergolic', entrance_mach=0.6,
             chamber_pressure_pa=5e6, critical_pressure_pa=5e6),
        dict(family='unlike_hypergolic', entrance_mach=0.2,
             chamber_pressure_pa=3e7, orifice_diameter_m=0.001)]
    for case in cases:
        out = nt.time_lag_correlation(**case)
        assert out['status'] == 'not_evaluated'
        assert out['n'] is None and out['tau_s'] is None and out['basis']
    with pytest.raises(ValueError):
        nt.time_lag_correlation('swirl', 0.2, 5e6)


def test_carpisan_baginti_denklem_6333():
    """τ M^{1/3} β_p / √d = 0,165 ms·in^{-1/2} (basınç kritik üstü: β_p = 1)."""
    c = nt.time_lag_correlation('impinging_nonhypergolic', 0.2, 5e6,
                                0.05 * 0.0254, 2.21e6)
    assert (c['tau_s'] * 1e3 * 0.2 ** (1 / 3) / math.sqrt(0.05)
            == pytest.approx(0.165, rel=1e-9))
    low = nt.time_lag_correlation('impinging_nonhypergolic', 0.2, 1.105e6,
                                  0.05 * 0.0254, 2.21e6)
    assert low['tau_s'] / c['tau_s'] == pytest.approx(2 ** (1 / 3), rel=1e-9)


def _keys(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from _keys(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _keys(v)


def test_oda_degerlendirmesi_hukum_vermez():
    """G-1: 'verdict' yok; n–τ yoksa bant boş ve nedenli."""
    nz = ConvergentNozzle(4.0, 30.0, 1.0, G)
    cor = nt.time_lag_correlation('impinging_nonhypergolic',
                                  nz.entrance_mach, 5e6, 0.001, 2.21e6)
    full = nt.assess_high_frequency(
        0.0665, 0.12, nz, 1270.0, G, cor,
        profiles=[CombustionProfile.linear(0.5)])
    json.dumps(full)
    assert not any('verdict' in k for k in _keys(full))
    assert full['status'] == 'ok' and len(full['modes']) == 8
    for row in full['modes']:
        assert row['growth_rate_min_1_s'] <= row['growth_rate_nominal_min_1_s']
        assert row['growth_rate_nominal_max_1_s'] <= row['growth_rate_max_1_s']
        assert row['growth_without_response_max_1_s'] < 0.0
    empty = nt.assess_high_frequency(
        0.0665, 0.12, nz, 1270.0, G, None,
        profiles=[CombustionProfile.linear(1.0)])
    assert empty['status'] == 'not_evaluated'
    for row in empty['modes']:
        assert row['growth_rate_min_1_s'] is None and row['status_basis']
        assert row['neutral_n_min'] > 0


def test_sonum_aygiti_bandi_kaydirir():
    mode = NTauMode(0.0665, 0.12, 1270.0, G, 0.15, 0.0,
                    CombustionProfile.linear(1.0), s_transverse=S_1T)
    bare = nt.growth_band(mode, 1.0, 9e-5, 0.25)
    damped = nt.growth_band(mode, 1.0, 9e-5, 0.25, extra_damping_1_s=-500.0)
    assert (bare['growth_rate_max_1_s'] - damped['growth_rate_max_1_s']
            == pytest.approx(500.0))
    with pytest.raises(ValueError):
        nt.growth_band(mode, 1.0, 9e-5, 0.25, extra_damping_1_s=10.0)


def test_kararlilik_haritasi_notr_egriyle_uyumlu():
    """Harita işareti nötr eğrinin iki yanında değişir."""
    mode = NTauMode(1.0, 2.0, 1.0, G, 0.1, 0.05,
                    CombustionProfile.linear(0.6), axial_j=1)
    low = mode.minimum_interaction_index()
    grid = nt.stability_map(mode, [0.8 * low['n_min'], 1.2 * low['n_min']],
                            [0.3 * low['tau_s'], low['tau_s']])
    assert grid.shape == (2, 2) and np.all(np.isfinite(grid))
    assert grid[0, 1] < 0.0 < grid[1, 1]
    assert np.all(grid[:, 0] < 0.0)          # τ çok kısa: yanma süremez
