"""V36/KARARSIZLIK — sönüm aygıtları ve deneyim ölçütleri (D, E ölçütleri)."""
import math

import numpy as np
import pytest

from hrma.analysis.acoustic_modes import transverse_root
from hrma.stability import dampers as dp
from hrma.stability import empirical_criteria as ec
from hrma.stability.chamber_acoustics_fem import (solve_chamber_modes,
                                                  surface_growth_1_s)

R, L, A = 0.1, 0.3, 1200.0
MODES = [(1, 0, 0, '1T'), (1, 0, 1, '1T1L'), (2, 0, 0, '2T'), (0, 1, 0, '1R')]


@pytest.mark.parametrize('m, n, j, label', MODES)
@pytest.mark.parametrize('y', [0.001, 0.01])
def test_tam_boy_astar_ozdeger_ve_perturbasyon(m, n, j, label, y):
    """D-1: |y| ≤ 0,01'de ≤ %2; sonlu eleman yüzey integrali aynı sayı."""
    s = transverse_root(m, n)
    exact = dp.liner_eigenvalue_growth(R, L, A, m, s, j, y)
    area = 2.0 * math.pi * R * L * (1.0 if j == 0 else 0.5)
    pert = dp.aperture_growth_1_s(R, L, A, m, s, j, y, area)
    assert exact['growth_rate_1_s'] == pytest.approx(pert, rel=0.02)
    assert pert < 0.0
    sol = solve_chamber_modes(([0.0, L], [R, R]), A, m, 8)
    index = [k['label'] for k in sol['modes']].index(label)
    assert surface_growth_1_s(sol, index, y, 'wall') == pytest.approx(
        pert, rel=1e-6)


GAS = dict(gas_density_kg_m3=4.0, gas_sound_speed_m_s=900.0)


def _peak(res, amplitude, lo=1500.0, hi=4500.0):
    f = np.linspace(lo, hi, 3001)
    y = [res.specific_admittance(v, amplitude, 5000.0).real for v in f]
    return f[int(np.argmax(y))]


def test_helmholtz_rezonansi():
    """D-2: sığ oyukta Denk. 8.3.1-2 ile ≤ %1."""
    area = math.pi / 4 * 0.004 ** 2
    l_eff = dp.effective_aperture_length(0.006, 0.004, 0.05)
    volume = dp.size_helmholtz_cavity(3000.0, 900.0, area, l_eff)
    assert dp.helmholtz_frequency_hz(900.0, area, l_eff, volume) == (
        pytest.approx(3000.0, rel=1e-12))
    face = math.pi / 4 * 0.03 ** 2
    res = dp.Resonator(area, face, volume / face, l_eff,
                       resistance_gamma=0.37 / 0.61 ** 2, **GAS)
    assert _peak(res, 100.0) == pytest.approx(3000.0, rel=0.01)
    assert res.resonance_frequency_hz() == pytest.approx(3000.0, rel=0.01)


def test_derin_oyukta_helmholtz_formulu_yuksek_kalir():
    area = math.pi / 4 * 0.004 ** 2
    l_eff = dp.effective_aperture_length(0.006, 0.004, 0.05)
    volume = dp.size_helmholtz_cavity(3000.0, 900.0, area, l_eff)
    face = math.pi / 4 * 0.012 ** 2
    res = dp.Resonator(area, face, volume / face, l_eff,
                       resistance_gamma=1.0, **GAS)
    assert res.resonance_frequency_hz() < 0.96 * 3000.0
    assert _peak(res, 100.0) == pytest.approx(res.resonance_frequency_hz(),
                                              rel=0.01)


def test_ceyrek_dalga():
    """D-2: tepe a/4L'de."""
    depth = dp.size_quarter_wave(3000.0, 900.0)
    assert dp.quarter_wave_frequency_hz(900.0, depth) == pytest.approx(3000.0)
    res = dp.Resonator(1e-4, 1e-4, depth, 0.0, resistance_gamma=0.45, **GAS)
    assert _peak(res, 1e4) == pytest.approx(3000.0, rel=0.01)


def test_rezonansta_hiz_genligi_ve_direnc():
    """Rezonansta R = Γρû, û = √(p̂/Γρ)."""
    depth = dp.size_quarter_wave(3000.0, 900.0)
    res = dp.Resonator(1e-4, 1e-4, depth, 0.0, resistance_gamma=0.45, **GAS)
    z = res.impedance(3000.0, 1e4)
    u = math.sqrt(1e4 / (0.45 * 4.0))
    assert z['aperture_velocity_m_s'] == pytest.approx(u, rel=1e-9)
    assert z['resistance_pa_s_m'] == pytest.approx(0.45 * 4.0 * u, rel=1e-9)
    assert not z['warnings']
    assert res.impedance(3000.0, 1e6)['warnings'][0]['code'] == (
        'aperture_velocity_near_sonic')


def test_genlik_artinca_geciriglik_duser():
    """SP-194 s. 404: yüksek genlikte Y_R'nin tepesi alçalır, bandı açılır."""
    depth = dp.size_quarter_wave(3000.0, 900.0)
    res = dp.Resonator(1e-4, 1e-4, depth, 0.0, resistance_gamma=0.45, **GAS)
    low = res.specific_admittance(3000.0, 1e4, 5000.0).real
    high = res.specific_admittance(3000.0, 2e5, 5000.0).real
    assert high < low
    off_low = res.specific_admittance(2400.0, 1e4, 5000.0).real / low
    off_high = res.specific_admittance(2400.0, 2e5, 5000.0).real / high
    assert off_high > off_low


@pytest.mark.parametrize('theta, figure', [(6.0, 0.50), (10.0, 0.33)])
def test_sogurma_katsayisi_sp8113_sekil_28(theta, figure):
    """D-3: ≤ %5."""
    assert dp.absorption_coefficient(theta) == pytest.approx(figure, rel=0.05)
    assert dp.absorption_coefficient(1.0) == 1.0


def test_sonum_bicimi_sp8113_sekil_27():
    """D-4: χ = −3; θ = 3'teki tepe 450'ye ölçeklenince θ = 10'da 265."""
    def rate(theta):
        return dp.aperture_growth_1_s(R, L, A, 1, transverse_root(1, 0), 0,
                                      (1.0 / complex(theta, -3.0)).real, 1.0)
    assert rate(10.0) / rate(3.0) == pytest.approx(265.0 / 450.0, rel=0.10)
    assert rate(3.0) < rate(2.5) and rate(3.0) < rate(3.5)


def test_gerekli_alan_buyumeyi_sifirlar():
    unit = dp.aperture_growth_1_s(R, L, A, 1, transverse_root(1, 0), 0, 5.0,
                                  1.0)
    area = dp.required_open_area(800.0, unit)
    assert dp.aperture_growth_1_s(R, L, A, 1, transverse_root(1, 0), 0, 5.0,
                                  area) == pytest.approx(-800.0)
    assert dp.required_open_area(-50.0, unit) == 0.0
    with pytest.raises(ValueError):
        dp.required_open_area(100.0, 3.0)


def test_basinc_dugumunde_oyuk_ise_yaramaz():
    mid = dp.aperture_growth_1_s(R, L, A, 0, 0.0, 1, 5.0, 1e-4, L / 2)
    face = dp.aperture_growth_1_s(R, L, A, 0, 0.0, 1, 5.0, 1e-4, 0.0)
    assert abs(mid) < 1e-12 * abs(face)


def test_bolme_yerlesimi_sonum_iddia_etmez():
    out = dp.baffle_layout(0.991, 500.0, 1200.0)       # F-1 ölçeği
    assert out['damping_1_s'] is None
    assert out['damping_status'] == 'not_evaluated' and out['damping_basis']
    assert out['radial_blades'] % 2 == 1
    assert out['diameter_rule_satisfied'] and out['wavelength_rule_satisfied']
    # F-1'in gerçek 8 kanadı: D/(N−2) = 6,5 inç (SP-8113 Tablo II)
    real = dp.baffle_layout(0.991, 500.0, 1200.0, radial_blades=8)
    assert real['diameter_over_blades_minus_2_in'] == pytest.approx(6.5,
                                                                    rel=0.01)
    assert not real['diameter_rule_satisfied']


def test_hewitt_yalniz_bandinda():
    """E-1: bant dışında sayı yok."""
    modes = {'1T': 5600.0, '2T': 9300.0, '3T': 12800.0}
    ok = ec.hewitt_criterion('unlike_impinging', 0.00102, 49.04, modes)
    assert ok['value'] == pytest.approx(0.2 * 49.04 / 0.00102)
    assert ok['satisfied'] and ok['source_status'] == 'secondary_only'
    assert ok['modes_below_limit'] == ['1T', '2T']
    like = ec.hewitt_criterion('like_on_like', 0.00102, 49.04, modes)
    assert like['value'] == pytest.approx(0.5 * ok['value'])
    for bad in (ec.hewitt_criterion('shear_coaxial', 0.001, 50.0, modes),
                ec.hewitt_criterion('unlike_impinging', None, 50.0, modes),
                ec.hewitt_criterion('unlike_impinging', 0.001, 50.0, {})):
        assert bad['status'] == 'not_evaluated'
        assert bad['value'] is None and bad['satisfied'] is None
        assert bad['basis']


def test_olcut_listesi_eksik_girdiyle_bos():
    rows = ec.evaluate_criteria()
    assert [r['status'] for r in rows] == ['not_evaluated'] * 2
    rule = ec.compartment_frequency_rule(0.078, 1270.0)
    assert rule['value'] == pytest.approx(1270.0 / 0.156)
    assert rule['satisfied'] is True
