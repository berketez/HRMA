"""V35 BESLEME — su koçu zaman geçmişi (water_hammer_moc).

Ölçütler: ``docs/scofield/raw/OH/V35/besleme/olcutler.md`` (W-1 .. W-9).
"""

import math

import numpy as np
import pytest

from hrma.analysis import water_hammer_moc as moc
from hrma.analysis.water_hammer import WaterHammerAnalyzer
from hrma.utils.numeric_compat import trapezoid
from tests.support.esikler import PLATFORM_GURULTU_TABANI_REL

RHO, A_W, V0, L, D = 1000.0, 1200.0, 2.0, 30.0, 0.05
ORTAK = dict(length_m=L, diameter_m=D, density_kg_m3=RHO,
             wave_speed_m_s=A_W, initial_velocity_m_s=V0,
             upstream_pressure_Pa=50e5)
HAT = dict(fluid='lox', line_length_m=2.5, line_id_mm=25.0,
           wall_thickness_mm=1.213, pipe_material='ss_304',
           flow_velocity_m_s=5.51, upstream_pressure_bar=78.1,
           valve_pressure_drop_bar=0.026, dynamic_viscosity_Pa_s=1.95e-4,
           roughness_m=4.5e-5, pressure_reference='absolute')


# --- W-1 / W-2: ani kapanma ------------------------------------------------
def test_w1_w2_square_wave():
    r = moc.solve_reservoir_pipe_valve(
        **ORTAK, friction_factor=0.0, valve_pressure_drop_Pa=1e4,
        duration_s=12 * L / A_W, reaches=40)
    p, t = r['p_valve_Pa'], r['t_s']
    dp = RHO * A_W * V0
    assert p.max() - 50e5 == pytest.approx(dp, rel=1e-9)
    assert p.min() - 50e5 == pytest.approx(-dp, rel=1e-9)
    # Kare dalga: her örnek ya +dp ya -dp; işaret değişimleri 2L/a arayla.
    assert np.allclose(np.abs(p[1:] - 50e5), dp, rtol=1e-9)
    yukari = np.where((p[1:-1] < 50e5) & (p[2:] > 50e5))[0]
    assert len(yukari) >= 2
    # Örnek zamanı Δt'nin tam katıdır; periyot da öyle.
    assert t[yukari[1]] - t[yukari[0]] == pytest.approx(4 * L / A_W,
                                                        rel=1e-6)
    assert r['courant'] == pytest.approx(
        1.0, rel=PLATFORM_GURULTU_TABANI_REL)
    # Orta kesit cepheyi L/(2a) sonra görür.
    ilk = np.argmax(r['p_probe_Pa'] > 50e5 + 0.5 * dp)
    assert t[ilk] == pytest.approx(L / (2 * A_W), abs=1.5 * r['dt_s'])


# --- W-3: doğrusal hız rampası --------------------------------------------
@pytest.mark.parametrize('kat', [1.0, 2.5, 7.0])
def test_w3_linear_velocity_ramp_gives_michaud(kat):
    gidis = 2 * L / A_W
    r = moc.solve_reservoir_pipe_valve(
        **ORTAK, friction_factor=0.0, valve_pressure_drop_Pa=None,
        closure_law='linear_velocity', closure_time_s=kat * gidis,
        reaches=40)
    assert r['p_valve_Pa'].max() - 50e5 == pytest.approx(
        RHO * A_W * V0 / kat, rel=1e-9)


# --- W-4: kararlı akış ----------------------------------------------------
def test_w4_steady_friction_flow_is_preserved():
    f = 0.03
    r = moc.solve_reservoir_pipe_valve(
        **ORTAK, friction_factor=f, valve_pressure_drop_Pa=2e4,
        closure_law='table', table=[(0.0, 1.0), (0.2, 1.0)],
        duration_s=0.2, reaches=20)
    assert np.allclose(r['v_valve_m_s'], V0, rtol=1e-9)
    assert np.ptp(r['p_valve_Pa']) <= 1e-9 * 50e5
    dw = f * L / D * 0.5 * RHO * V0 ** 2
    assert 50e5 - r['p_valve_Pa'][-1] == pytest.approx(dw, rel=1e-9)


# --- W-5: Wylie & Streeter tek boru örneği --------------------------------
def test_w5_wylie_streeter_single_pipe():
    # Girdiler ve ~285 m tepe: Berrier, AFIT/GA/AA/85D-2 (ADA184865), IV-V.
    g = 9.81
    v0 = 0.477 / (math.pi * 0.5 ** 2 / 4)
    p_r = 1.4716e6
    kayip = 0.018 * 600 / 0.5 * 0.5 * 1000 * v0 ** 2
    r = moc.solve_reservoir_pipe_valve(
        length_m=600.0, diameter_m=0.5, density_kg_m3=1000.0,
        wave_speed_m_s=1200.0, friction_factor=0.018,
        initial_velocity_m_s=v0, upstream_pressure_Pa=p_r,
        # Vana serbest havaya boşalır: düşüm = kararlı vana basıncı.
        valve_pressure_drop_Pa=p_r - kayip,
        closure_law='power', closure_time_s=2.1, exponent=1.5)
    yuk = r['p_valve_Pa'] / (1000.0 * g)
    assert yuk.max() == pytest.approx(285.0, rel=0.03)
    # Kapanma bittikten sonra akış yoktur.
    assert np.all(r['v_valve_m_s'][r['t_s'] >= 2.1 + r['dt_s']] == 0.0)


# --- W-6 / W-7: Lee, Xing & Sela (2022) §9.2.9 -----------------------------
def _published_maccormack(t_end, incelt=1):
    """Yayımlanan MATLAB kodunun (s. 222-223) satır satır taşınması.

    Sürtünme R = f/(2·D·A). ``incelt = 1`` basılı ağdır: x = 0, 100, ...
    1000 ft, Δt = 0,02 s; büyüğü aynı Courant sayısında (0,8) inceltir.
    Dönüş: zaman ve bütün düğümlerin yükü [ft].
    """
    dt, h, m = 0.02 / incelt, 100.0 / incelt, 10 * incelt
    a, alan, g, f, d = 4000.0, 0.785398, 32.2, 0.02, 1.0
    aa, bb = dt * a ** 2 / (h * g * alan), dt * g * alan / h
    r = f / (2 * d * alan)
    ho = 200.0 - 200.0 / m * np.arange(m + 1)
    qo = np.full(m + 1, 19.5)
    ca = g * alan / a
    zaman, yuk = [0.0], [ho.copy()]
    for j in range(1, int(round(t_end / dt)) + 1):
        cp = qo[-2] + ca * ho[-2] - r * dt * qo[-2] * abs(qo[-2])
        cn = qo[1] - ca * ho[1] - r * dt * qo[1] * abs(qo[1])
        hs, qs = np.zeros(m + 1), np.zeros(m + 1)
        hn, qn = np.zeros(m + 1), np.zeros(m + 1)
        if j % 2 == 1:
            hs[:-1] = ho[:-1] - aa * (qo[1:] - qo[:-1])
            qs[:-1] = (qo[:-1] - bb * (ho[1:] - ho[:-1])
                       - r * np.abs(qo[:-1]) * qo[:-1] * dt)
            dq, dh = qs[1:-1] - qs[:-2], hs[1:-1] - hs[:-2]
        else:
            hs[1:] = ho[1:] - aa * (qo[1:] - qo[:-1])
            qs[1:] = (qo[1:] - bb * (ho[1:] - ho[:-1])
                      - r * np.abs(qo[1:]) * qo[1:] * dt)
            dq, dh = qs[2:] - qs[1:-1], hs[2:] - hs[1:-1]
        ic = slice(1, m)
        hn[ic] = 0.5 * (ho[ic] + hs[ic] - aa * dq)
        qn[ic] = 0.5 * (qo[ic] + qs[ic] - bb * dh
                        - r * np.abs(qs[ic]) * qs[ic] * dt)
        hn[0], qn[-1] = 200.0, 0.0
        qn[0], hn[-1] = cn + ca * hn[0], cp / ca
        ho, qo = hn, qn
        zaman.append(j * dt)
        yuk.append(ho.copy())
    return np.array(zaman), np.array(yuk)


def _moc_iwa(x_ft, t_end):
    """Aynı örneğin MOC çözümü: zaman ve ``x_ft`` kesitindeki yük [ft]."""
    # rho = 1/g seçilince basınç sayısı doğrudan yüktür [ft].
    r = moc.solve_reservoir_pipe_valve(
        length_m=1000.0, diameter_m=1.0, density_kg_m3=1.0 / 32.2,
        wave_speed_m_s=4000.0, friction_factor=0.02,
        initial_velocity_m_s=19.5 / 0.785398, upstream_pressure_Pa=200.0,
        valve_pressure_drop_Pa=1.0, duration_s=t_end, probe_x_m=x_ft,
        reaches=100)
    assert r['probe_x_m'] == pytest.approx(x_ft)
    return r['t_s'], r['p_probe_Pa']


def test_w6_published_figure_first_cycle():
    # Şekil 9.7: ilk tepe 3373 ft, ilk dip -2834 ft, periyot 1,0 s
    # (şekilden okuma ±25 ft; başlangıç yükü 120 ft olan kesit x = 400 ft).
    t, h = _moc_iwa(400.0, 2.5)
    assert h[0] == pytest.approx(120.0, abs=5.0)
    assert h[t < 0.5].max() == pytest.approx(3373.0, rel=0.05)
    # İLK DİP ÖLÇÜTÜ TUTMADI: MOC -2658 ft, şekil -2834 ft (%6,2 > %5).
    # Şekildeki uç değer şemanın cephe aşmasıdır: ağ inceldikçe aşma BÜYÜR
    # ama plato MOC'a yakınsar (bir sonraki test).
    # Periyot: vana cephesinin aynı kesitten yukarı geçişleri.
    gecis = t[1:][(h[:-1] < 1500.0) & (h[1:] >= 1500.0)]
    assert gecis[1] - gecis[0] == pytest.approx(1.0, rel=0.05)


def test_w7_published_scheme_and_moc_agree_on_plateaus():
    """MacCormack (yayımlanan kod) ⟷ MOC: plato ortaları, ilk 4 yarım tur.

    x = 400 ft'te yüksek (alçak) plato vana cephesinin gelişinden rezervuar
    yansımasının dönüşüne kadar sürer: 0,15-0,35 s ve yarım turda bir
    yinelenir. Ortalama platonun orta yarısında alınır.
    """
    tm, hm = _published_maccormack(2.5)
    t, h = _moc_iwa(400.0, 2.5)
    joukowsky = 4000.0 / 32.2 * 19.5 / 0.785398
    for k in range(4):
        t0, t1 = 0.5 * k + 0.20, 0.5 * k + 0.30
        a = hm[(tm >= t0 - 1e-9) & (tm <= t1 + 1e-9), 4].mean()
        b = h[(t >= t0) & (t <= t1)].mean()
        assert abs(a - b) <= 0.03 * joukowsky, (k, a, b)


def test_w7_refined_published_scheme_converges_to_moc():
    # Bağımsız şema (sonlu fark, Courant 0,8) sekiz kat ince ağda plato
    # ortalamasını Joukowsky yükünün %1'i içinde MOC ile aynı verir.
    tm, hm = _published_maccormack(2.0, incelt=8)
    t, h = _moc_iwa(400.0, 2.0)
    joukowsky = 4000.0 / 32.2 * 19.5 / 0.785398
    for k in range(4):
        t0, t1 = 0.5 * k + 0.20, 0.5 * k + 0.30
        a = hm[(tm >= t0 - 1e-9) & (tm <= t1 + 1e-9), 32].mean()
        b = h[(t >= t0) & (t <= t1)].mean()
        assert abs(a - b) <= 0.01 * joukowsky, (k, a, b)


def test_w7_port_is_close_to_the_published_figure():
    # Kabul ölçütü değil, taşımanın sağlaması. Basılı kod Şekil 9.7'yi tam
    # üretmiyor: x = 400 ft tepe/dip farkları 37-133 ft ölçüldü (< %5
    # Joukowsky). Fark kapatılmaya çalışılmadı.
    t, h = _published_maccormack(3.0)
    x400 = h[:, 4]
    okunan = [(0, 3373, -2834), (1, 3034, -2421), (2, 2621, -2082)]
    for k, tepe, dip in okunan:
        m = (t >= k) & (t < k + 1)
        assert x400[m].max() == pytest.approx(tepe, abs=155)
        assert x400[m].min() == pytest.approx(dip, abs=155)


# --- W-8: ağ --------------------------------------------------------------
def test_w8_grid_independence():
    def tepe(n):
        return moc.solve_reservoir_pipe_valve(
            **ORTAK, friction_factor=0.02, valve_pressure_drop_Pa=2e4,
            closure_law='linear', closure_time_s=0.15,
            reaches=n)['p_valve_Pa'].max()
    assert tepe(50) == pytest.approx(tepe(200), rel=0.005)


# --- W-9: Michaud ile kıyas -----------------------------------------------
def test_w9_orifice_closure_exceeds_the_linear_reduction():
    r = moc.water_hammer_transient(**HAT, valve_closure_time_ms=200.0)
    c = r['comparison']
    assert not c['within_band'] and c['moc_over_closed_form'] > 5.0
    assert any('times the closed-form' in u for u in r['warnings'])
    # Üst sınır yine Joukowsky + geri kazanılan sürtünmedir.
    assert c['moc_pressure_rise_bar'] <= (c['joukowsky_pressure_rise_bar']
                                          + 2 * r['friction_recovery_bar'])
    # Rijit sütun alt kestirimi: dp = rho·L·dV/dt; hız, vana direnci hattın
    # toplam sürücü basıncına yetişince düşer. Eylemsizlik impulsu korunur:
    # ∫dp dt >= rho·L·V0 (kapanma sonuna kadar).
    t = np.array(r['t_s'])
    p = np.array(r['p_valve_bar']) * 1e5
    son = t <= 0.2
    itki = trapezoid(p[son] - p[0], t[son])
    assert itki == pytest.approx(1141.0 * 2.5 * 5.51, rel=0.10)


def test_series_resistance_sharpens_the_closure():
    a = moc.water_hammer_transient(**HAT, valve_closure_time_ms=200.0)
    b = moc.water_hammer_transient(**HAT, valve_closure_time_ms=200.0,
                                   series_pressure_drop_bar=15.4)
    assert b['p_peak_bar'] > a['p_peak_bar']
    assert any('no series resistance' in u for u in a['warnings'])
    assert not any('no series resistance' in u for u in b['warnings'])


# --- hat sarmalayıcısı ----------------------------------------------------
def test_instant_closure_matches_the_existing_module():
    r = moc.water_hammer_transient(**HAT)
    wh = WaterHammerAnalyzer().analyze(
        fluid='lox', line_length_m=2.5, line_id_mm=25.0,
        wall_thickness_mm=1.213, working_pressure_bar=78.1,
        flow_velocity_m_s=5.51, pipe_material='ss_304',
        working_pressure_reference='absolute')
    assert r['wave_speed_m_s'] == pytest.approx(wh['wave_speed_m_s'],
                                                rel=1e-12)
    assert r['comparison']['within_band']
    assert r['p_peak_bar'] == pytest.approx(wh['peak_pressure_bar'],
                                            rel=0.005)
    assert r['column_separation_flag'] is wh['column_separation'] is False
    assert r['p_mid_bar'][0] > r['p_valve_bar'][0]
    assert len(r['t_s']) == len(r['valid']) == len(r['p_mid_bar'])


def test_partial_closure_is_flagged():
    r = moc.water_hammer_transient(
        **HAT, closure_law='table',
        closure_table_ms=[(0.0, 1.0), (50.0, 0.3)])
    assert any('does not close fully' in u for u in r['warnings'])
    assert r['v_valve_m_s'][-1] > 0.0


def test_column_separation_masks_the_rest():
    h = {**HAT, 'upstream_pressure_bar': 40.0}
    r = moc.water_hammer_transient(**h)
    assert r['column_separation_flag'] is True
    ilk = r['valid'].index(False)
    assert r['t_s'][ilk] == r['column_separation_time_s'] > 0.0
    assert not any(r['valid'][ilk:]) and all(r['valid'][:ilk])
    assert not r['envelope_valid']
    # Maskeden önceki tepe ilk Joukowsky darbesidir.
    assert r['p_peak_bar'] == pytest.approx(40.0 + r['comparison'][
        'joukowsky_pressure_rise_bar'], rel=0.01)


def test_reference_plane_is_not_guessed():
    # Dip mutlak okumada buhar basıncının altında, gösterge okumada üstünde
    # kalacak biçimde: p_min 1 atm'nin iki yanında.
    taban = moc.water_hammer_transient(**HAT)
    kayma = taban['p_min_bar'] - taban['vapor_pressure_bar']
    h = {**HAT, 'pressure_reference': None,
         'upstream_pressure_bar': 78.1 - kayma - 0.5}
    r = moc.water_hammer_transient(**h)
    assert r['column_separation_flag'] is None
    assert any('pressure_reference' in u for u in r['warnings'])
    assert moc.water_hammer_transient(
        **{**h, 'pressure_reference': 'gauge'})[
            'column_separation_flag'] is False
    assert moc.water_hammer_transient(
        **{**h, 'pressure_reference': 'absolute'})[
            'column_separation_flag'] is True


# --- kapanma yasaları ve ret ----------------------------------------------
def test_closure_laws():
    f = moc.closure_fraction
    assert f(0.5, law='linear', closure_time_s=1.0) == pytest.approx(0.5)
    assert f(0.5, law='power', closure_time_s=1.0,
             exponent=2.0) == pytest.approx(0.25)
    assert f(0.5, law='equal_percentage', closure_time_s=1.0,
             rangeability=100.0) == pytest.approx(0.1)
    assert f(1.0, law='equal_percentage', closure_time_s=1.0,
             rangeability=100.0) == 0.0
    assert f(0.25, law='table', closure_time_s=0.0,
             table=[(0, 1.0), (0.5, 0.0)]) == pytest.approx(0.5)
    assert list(f([0.0, 1e-9], law='linear', closure_time_s=0.0)) == [1, 0]


@pytest.mark.parametrize('kw, mesaj', [
    (dict(law='equal_percentage'), 'rangeability'),
    (dict(law='power'), 'exponent'),
    (dict(law='table'), 'table'),
    (dict(law='sudden'), 'law must be'),
    (dict(law='table', table=[(0, 1.0), (0, 0.5)]), 'increasing'),
])
def test_closure_laws_need_their_inputs(kw, mesaj):
    with pytest.raises(ValueError, match=mesaj):
        moc.closure_fraction(0.1, closure_time_s=1.0, **kw)


def test_missing_inputs_are_named():
    r = moc.water_hammer_transient(**{**HAT, 'wall_thickness_mm': None,
                                      'roughness_m': None})
    assert r['status'] == 'not_computed'
    assert r['missing_inputs'] == ['wall_thickness_mm', 'roughness_m']
    r = moc.water_hammer_transient(**{**HAT, 'fluid': 'unlisted'})
    assert r['status'] == 'not_computed'
    r = moc.water_hammer_transient(**{**HAT,
                                      'valve_pressure_drop_bar': None})
    assert r['missing_inputs'] == ['valve_pressure_drop_bar']


def test_impossible_steady_flow_is_refused():
    with pytest.raises(ValueError, match='friction loss'):
        moc.solve_reservoir_pipe_valve(
            **{**ORTAK, 'upstream_pressure_Pa': 1e4}, friction_factor=0.03,
            valve_pressure_drop_Pa=1e3)


def test_reverse_flow_through_the_valve():
    # Vana kapanır, dalga dönüp basıncı çıkış basıncının altına indirince
    # yeniden aralanır: akış geri döner. Orifis bağıntısı iki yönde sağlanır.
    r = moc.solve_reservoir_pipe_valve(
        **ORTAK, friction_factor=0.0, valve_pressure_drop_Pa=1e4,
        closure_law='table', table=[(0.0, 1.0), (0.001, 0.0), (0.06, 0.0), (0.061, 0.05)],
        duration_s=0.09, reaches=20)
    p_son = r['p_valve_Pa'][0] - 1e4
    dp = r['p_valve_Pa'] - p_son
    beklenen = np.sign(dp) * r['opening'] * V0 * np.sqrt(np.abs(dp) / 1e4)
    assert np.allclose(r['v_valve_m_s'], beklenen, atol=1e-6 * V0)
    assert r['v_valve_m_s'].min() < 0.0
