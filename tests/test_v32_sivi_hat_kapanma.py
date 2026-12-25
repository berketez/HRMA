"""V32 sıvı hat — yavaş kapanmanın bağımsız sınaması (A ölçütleri).

BESLEME'nin MOC kodu burada KULLANILMAZ. Beklenen altı artış, BESLEME'nin
yayımladığı sayılardır (docs/scofield/raw/OH/V35/besleme/ornek_S*.json).
"""

import math

import numpy as np
import pytest

from hrma.analysis import liquid_startup as ls
from hrma.analysis.water_hammer import (WaterHammerAnalyzer,
                                        slow_closure_pressure_rise)

ORTAK = dict(length_m=2.5, density_kg_m3=1141.0, velocity_m_s=5.498063)
#: hat: (ρ, a, V0, Δp_vana, Δp_hat, Δp_enjektör [bar], BESLEME artışı [bar])
HATLAR = {
    'S1_ox': (1141.0, 851.0463, 5.498063, 0.02588, 0.39745, 15.4, 30.97928),
    'S2_ox': (1141.0, 873.5425, 6.693848, 0.03837, 0.10525, 33.0, 39.57227),
    'S3_ox': (1141.0, 816.6381, 3.248189, 0.00903, 0.03554, 7.205, 20.57556),
}


def test_a1_linear_velocity_gives_michaud():
    # Michaud formülü kendi varsayımında DOĞRUDUR: kusur varsayımdadır.
    r = ls.allievi_closure(**ORTAK, wave_speed_m_s=850.0, valve_drop_Pa=1e3,
                           closure_time_s=0.2, linear_velocity=True)
    w = 1141.0 * 850.0 * 5.498063
    assert r['peak_above_source_Pa'] == pytest.approx(
        slow_closure_pressure_rise(w, 5.0 / 850.0, 0.2), rel=1e-9)


@pytest.mark.parametrize('dp,t_c', [(15e5, 0.05), (5e5, 0.2), (1e5, 0.2),
                                    (3e5, 0.03)])
def test_a2_rigid_column_closed_form(dp, t_c):
    r = ls.rigid_column_closure(**ORTAK, valve_drop_Pa=dp, other_drop_Pa=0.0,
                                closure_time_s=t_c)
    assert r['peak_rise_Pa'] == pytest.approx(ls.rigid_column_closed_form(
        **ORTAK, valve_drop_Pa=dp, closure_time_s=t_c), rel=5e-3)


@pytest.mark.parametrize('ad', HATLAR)
def test_a3_chain_reproduces_the_transient_solver(ad):
    rho, a, v, dv, dh, de, bek = HATLAR[ad]
    r = ls.allievi_closure(length_m=2.5, density_kg_m3=rho, wave_speed_m_s=a,
                           velocity_m_s=v, valve_drop_Pa=dv * 1e5,
                           line_drop_Pa=dh * 1e5, series_drop_Pa=de * 1e5,
                           chamber_pressure_Pa=30e5, closure_time_s=0.2)
    artis = r['peak_rise_Pa'] / 1e5
    assert artis == pytest.approx(bek, rel=0.02)
    michaud = 2 * rho * 2.5 * v / 0.2 / 1e5
    assert 19.0 < artis / michaud < 23.0
    # Doğrusal HIZ varsayımıyla aynı hat tam Michaud verir
    assert ls.effective_closure_time(0.2, dv, dv + dh + de) < 0.0082


@pytest.mark.parametrize('dp_v,dp_d', [(5e5, 10e5), (2e5, 10e5), (1e5, 0.0)])
def test_a4_rigid_column_matches_chain_when_slow(dp_v, dp_d):
    t_c, a = 0.4, 850.0
    etkin = ls.effective_closure_time(t_c, dp_v, dp_v + dp_d)
    assert etkin >= 10 * 5.0 / a
    z = ls.allievi_closure(**ORTAK, wave_speed_m_s=a, valve_drop_Pa=dp_v,
                           series_drop_Pa=dp_d, chamber_pressure_Pa=30e5,
                           closure_time_s=t_c)
    k = ls.rigid_column_closure(**ORTAK, valve_drop_Pa=dp_v,
                                other_drop_Pa=dp_d, closure_time_s=t_c)
    assert z['peak_rise_Pa'] == pytest.approx(k['peak_rise_Pa'], rel=0.05)


def test_a5_effective_time_is_the_inertia_free_slope():
    dp_v, dp_d, t_c = 1e4, 15e5, 0.2
    k = ls.rigid_column_closure(length_m=1e-6, density_kg_m3=1000.0,
                                velocity_m_s=1.0, valve_drop_Pa=dp_v,
                                other_drop_Pa=dp_d, closure_time_s=t_c)
    ivme = k['peak_rise_Pa'] / (1000.0 * 1e-6)
    assert 1.0 / ivme == pytest.approx(
        ls.effective_closure_time(t_c, dp_v, dp_v + dp_d), rel=0.01)


@pytest.mark.parametrize('kat', [2.0, 4.0, 16.0, 64.0])
def test_michaud_is_safe_only_above_a_quarter_of_the_total_drop(kat):
    """Yavaş kapanmada artış/Michaud = ½·√(Δp_top/Δp_vana): sınır 1/4."""
    dp, t_c, a = 40e5, 2.0, 850.0
    r = ls.allievi_closure(**ORTAK, wave_speed_m_s=a, valve_drop_Pa=dp / kat,
                           series_drop_Pa=dp * (1 - 1 / kat),
                           chamber_pressure_Pa=30e5, closure_time_s=t_c)
    michaud = 2 * 1141.0 * 2.5 * 5.498063 / t_c
    assert r['peak_rise_Pa'] / michaud == pytest.approx(
        0.5 * math.sqrt(kat), rel=0.05)


def test_product_recommendation_is_safe_at_low_valve_drop():
    """V310: ürün artık vana karakteristiği olmadan süre önermez; verilince
    önerdiği sürede bağımsız zincir de MAWP içinde kalır (S1 yakıt hattı)."""
    kw = dict(fluid='rp1', line_length_m=2.5, line_id_mm=25.0,
              wall_thickness_mm=0.8925, working_pressure_bar=93.0278,
              flow_velocity_m_s=6.932553, pipe_material='ss_304',
              working_pressure_reference='absolute')
    assert WaterHammerAnalyzer().analyze(**kw)[
        'recommended_closure_time_ms'] is None
    kw.update(valve_pressure_drop_bar=0.02938, line_pressure_drop_bar=0.4712,
              downstream_pressure_drop_bar=15.4, chamber_pressure_bar=77.13)
    w = WaterHammerAnalyzer().analyze(**kw)
    t = w['recommended_closure_time_ms']
    assert t > 200.0                         # Michaud tersi ~30 ms diyordu
    r = ls.allievi_closure(
        length_m=2.5, density_kg_m3=810.0, wave_speed_m_s=w['wave_speed_m_s'],
        velocity_m_s=6.932553, valve_drop_Pa=2.938e3, line_drop_Pa=0.4712e5,
        series_drop_Pa=15.4e5, chamber_pressure_Pa=77.13e5,
        chamber_follows_flow=True, closure_time_s=t / 1e3)
    assert r['p_valve_Pa'].max() / 1e5 <= w['pipe']['mawp_effective_bar'] * (
        1 + 5e-3)


def test_required_closure_time_keeps_the_rise():
    hat = dict(length_m=2.5, density_kg_m3=1141.0, wave_speed_m_s=851.0463,
               velocity_m_s=5.498063, valve_drop_Pa=2588.0,
               line_drop_Pa=0.39745e5, series_drop_Pa=15.4e5,
               chamber_pressure_Pa=70e5)
    t = ls.required_closure_time(allowed_rise_Pa=9.2e5, **hat)
    r = ls.allievi_closure(**hat, closure_time_s=t)['peak_rise_Pa']
    assert r == pytest.approx(9.2e5, rel=0.01)
    # Michaud tersi (ürün önerisi) aynı izin için en az on kat kısa süre verir
    assert t > 10 * 2 * 1141.0 * 2.5 * 5.498063 / 9.2e5
    assert ls.required_closure_time(allowed_rise_Pa=60e5, **hat) == 0.0
    # Hat kaybından küçük izin hiçbir sürede sağlanmaz
    assert ls.required_closure_time(allowed_rise_Pa=0.3e5, **hat,
                                    max_closure_time_s=5.0) is None


def test_ball_valve_overlap_area():
    # Kaba kuvvet: aynı örtüşme düzgün ızgarada sayılır.
    y, x = np.meshgrid(np.linspace(-1, 1, 1601), np.linspace(-1, 1, 1601))
    for u in (0.1, 0.3, 0.5, 0.8):
        te = 0.5 * math.pi * (1 - u)
        c, k = math.sin(te), math.cos(te)
        ic = (x * x + y * y <= 1) & (((x - c) / k) ** 2 + y * y <= 1)
        assert ls.ball_valve_area_fraction(u) == pytest.approx(
            ic.sum() / (x * x + y * y <= 1).sum(), abs=2e-3)
    assert ls.ball_valve_area_fraction(1.0) == pytest.approx(1.0, abs=1e-9)
    assert ls.ball_valve_area_fraction(0.0) == 0.0
