"""V32 sıvı hat — ağ çözücüsü (liquid_network): B ve C ölçütleri.

Ölçütler: ``docs/scofield/raw/OH/V32/sivi-hat/olcutler.md``.
"""

import math

import numpy as np
import pytest
from scipy.optimize import brentq

from hrma.analysis import liquid_network as ag
from hrma.analysis import liquid_network_components as bl
from hrma.analysis import liquid_startup as ls
from hrma.analysis import water_hammer_moc as moc
from hrma.analysis.regen_cooling import haaland_friction_factor
from hrma.analysis.water_hammer import wave_speed
from hrma.constants import P_SEA_LEVEL_PA, g0
from hrma.utils.numeric_compat import trapezoid

RHO, A_W, L, D, V0 = 1000.0, 1200.0, 30.0, 0.05, 2.0
ALAN = 0.25 * math.pi * D * D
M0 = RHO * ALAN * V0


def boru(ad='hat', up='tank', down='v', **ek):
    v = dict(length_m=L, diameter_m=D, density_kg_m3=RHO,
             wave_speed_m_s=A_W, friction_factor=0.0)
    v.update(ek)
    return bl.Pipe(ad, up, down, **v)


def tek_hat(aciklik=1.0, f=0.0, dp_vana=1e4, p_tank=50e5, **ek):
    dp_h = f * L / D * 0.5 * RHO * V0 ** 2
    return ag.LiquidNetwork(
        [bl.PressureBoundary('tank', p_tank), bl.Junction('v'),
         bl.PressureBoundary('oda', p_tank - dp_h - dp_vana)],
        [boru(friction_factor=f, **ek),
         bl.Valve('vana', 'v', 'oda',
                  bl.resistance_from_drop(dp_vana, M0), aciklik)])


# --- B-1 / B-2 / B-9 / B-10: kararlı ağ, elle çözüm --------------------------
def test_b1_series_network_hand_solution():
    c_yildiz, a_t, diger = 1800.0, 1.2e-3, 1.5
    r_v, r_f, r_e = 2e4, 5e4, 3e5
    b = boru(down='a', friction_factor=0.02)
    s = ag.LiquidNetwork(
        [bl.Tank('tank', 60e5, RHO, head_m=3.0), bl.Junction('a'),
         bl.Junction('b'), bl.Junction('c'),
         bl.Chamber('oda', a_t, c_yildiz, 1e-3,
                    other_mass_flow_kg_s=diger)],
        [b, bl.Valve('vana', 'a', 'b', r_v), bl.Resistance('filtre', 'b',
                                                          'c', r_f),
         bl.Resistance('enj', 'c', 'oda', r_e)]).steady()
    # p_t + ρg·3 - Γ(m + m_diğer) = R_top·m²  (elle, ikinci derece)
    r_top = 0.02 * L / (2 * RHO * D * ALAN ** 2) + r_v + r_f + r_e
    g = c_yildiz / a_t
    c = 60e5 + RHO * g0 * 3.0 - g * diger
    m = (-g + math.sqrt(g * g + 4 * r_top * c)) / (2 * r_top)
    for v in s['mass_flow_kg_s'].values():
        assert v == pytest.approx(m, rel=1e-8)
    assert s['pressure_Pa']['oda'] == pytest.approx(g * (m + diger), rel=1e-8)


def test_b2_parallel_branches_hand_solution():
    k1 = boru('k1', down='a', friction_factor=0.02)
    k2 = boru('k2', down='a', friction_factor=0.03, diameter_m=0.03)
    r_e, dp = 4e5, 20e5
    s = ag.LiquidNetwork(
        [bl.PressureBoundary('tank', 40e5), bl.Junction('a'),
         bl.PressureBoundary('oda', 20e5)],
        [k1, k2, bl.Resistance('enj', 'a', 'oda', r_e)]).steady()
    r1, r2 = (f * L / (2 * RHO * d * (0.25 * math.pi * d * d) ** 2)
              for f, d in ((0.02, D), (0.03, 0.03)))
    r_p = (r1 ** -0.5 + r2 ** -0.5) ** -2
    m = math.sqrt(dp / (r_p + r_e))
    q = s['mass_flow_kg_s']
    assert q['enj'] == pytest.approx(m, rel=1e-8)
    assert q['k1'] == pytest.approx(m * math.sqrt(r_p / r1), rel=1e-8)
    assert q['k2'] == pytest.approx(m * math.sqrt(r_p / r2), rel=1e-8)


def pompa_agi(npsh_r=None, p_tank=3e5):
    pom = bl.Pump('pompa', 'tank', 'c', RHO, (800.0, 0.0, -2.0e6),
                  speed=1.1, npsh_required_m=npsh_r, vapor_pressure_Pa=2339.0,
                  inlet_diameter_m=0.06)
    return ag.LiquidNetwork(
        [bl.PressureBoundary('tank', p_tank), bl.Junction('c'),
         bl.PressureBoundary('oda', 40e5)],
        [pom, bl.Resistance('enj', 'c', 'oda', 2e4)])


def test_b9_pump_meets_system_curve_and_npsh():
    s = pompa_agi(npsh_r=5.0).steady(mass_flow_guess_kg_s=5.0)
    # ρg(800·1,21 - 2e6 Q²) - 37e5 = 2e4·ρ²Q²
    q = math.sqrt((RHO * g0 * 800 * 1.21 - 37e5)
                  / (2e4 * RHO ** 2 + RHO * g0 * 2e6))
    assert s['mass_flow_kg_s']['pompa'] == pytest.approx(RHO * q, rel=1e-8)
    v = q / (0.25 * math.pi * 0.06 ** 2)
    assert s['npsh']['pompa']['available_m'] == pytest.approx(
        (3e5 - 2339) / (RHO * g0) + v * v / (2 * g0), rel=1e-9)
    assert s['status'] == 'computed'


def test_pump_without_suction_margin_is_not_a_result():
    ag_k = pompa_agi(npsh_r=60.0)
    s = ag_k.steady(mass_flow_guess_kg_s=5.0)
    assert s['status'] == 'cavitating' and 'suction margin' in s['warnings'][0]
    r = ag_k.transient(0.01, initial=s, dt_s=1e-3)
    assert r['status'] == 'not_computed' and 't_s' not in r


def test_b10_jacket_enthalpy_balance():
    s = ag.LiquidNetwork(
        [bl.PressureBoundary('tank', 40e5), bl.PressureBoundary('oda', 20e5)],
        [bl.Resistance('ceket', 'tank', 'oda', 2e5, heat_W=1.5e5,
                       specific_heat_J_kgK=2100.0, role='jacket')]).steady()
    m = math.sqrt(20e5 / 2e5)
    assert s['mass_flow_kg_s']['ceket'] * 2100.0 * \
        s['temperature_rise_K']['ceket'] == pytest.approx(1.5e5, rel=1e-9)
    assert s['mass_flow_kg_s']['ceket'] == pytest.approx(m, rel=1e-9)


# --- B-3 / B-4 / B-5 ---------------------------------------------------------
def test_b3_b4_joukowsky_and_period():
    r = tek_hat(lambda t: 1.0 if t <= 0 else 0.0).transient(
        12 * L / A_W, reaches_min=40)
    p, t = r['pressure_Pa']['v'], r['t_s']
    assert p.max() - 50e5 == pytest.approx(RHO * A_W * V0, rel=1e-9)
    assert p.min() - 50e5 == pytest.approx(-RHO * A_W * V0, rel=1e-9)
    y = np.where((p[1:-1] < 50e5) & (p[2:] > 50e5))[0]
    assert abs((t[y[1]] - t[y[0]]) - 4 * L / A_W) <= r['numerics']['dt_s']


def test_b5_steady_state_is_preserved():
    # Kararlı hâl geçici çözümün sabit noktasıdır (sürtünme, kot, sığa dâhil).
    s = ag.LiquidNetwork(
        [bl.Tank('tank', 50e5, RHO, head_m=2.0), bl.Junction('v'),
         bl.Junction('man', 2e-3, 1000.0), bl.PressureBoundary('oda', 20e5)],
        [boru(friction_factor=0.02, elevation_gain_m=5.0),
         bl.Valve('vana', 'v', 'man', 1e4),
         bl.Resistance('enj', 'man', 'oda', 1e5)])
    r = s.transient(20 * L / A_W, reaches_min=20)
    for d in (r['pressure_Pa'], r['mass_flow_kg_s']):
        for k, v in d.items():
            assert np.ptp(v) <= 1e-6 * abs(v[0]), k


# --- B-6: BESLEME'nin MOC'u ile (S1 oksitleyici hattı) -----------------------
def test_b6_matches_the_single_pipe_solver():
    rho, a, v, d, boy, f = 1141.0, 851.0463, 5.498063, 0.025, 2.5, 0.0230534
    dp_v, dp_e, p_t = 0.02588e5, 15.4e5, 87.84253e5
    dp_h = f * boy / d * 0.5 * rho * v * v
    m = rho * 0.25 * math.pi * d * d * v
    n = ag.LiquidNetwork(
        [bl.PressureBoundary('tank', p_t), bl.Junction('v'),
         bl.Junction('e'),
         bl.PressureBoundary('oda', p_t - dp_h - dp_v - dp_e)],
        [boru(length_m=boy, diameter_m=d, density_kg_m3=rho,
              wave_speed_m_s=a, friction_factor=f),
         bl.Valve('vana', 'v', 'e', bl.resistance_from_drop(dp_v, m),
                  lambda t: max(0.0, 1.0 - t / 0.2)),
         bl.Resistance('enj', 'e', 'oda',
                       bl.resistance_from_drop(dp_e, m))])
    r = n.transient(0.23, reaches_min=50)
    y = moc.solve_reservoir_pipe_valve(
        length_m=boy, diameter_m=d, density_kg_m3=rho, wave_speed_m_s=a,
        friction_factor=f, initial_velocity_m_s=v, upstream_pressure_Pa=p_t,
        valve_pressure_drop_Pa=dp_v, series_pressure_drop_Pa=dp_e,
        closure_law='linear', closure_time_s=0.2, reaches=50)
    p = r['pressure_Pa']['v']
    artis = p.max() - p[0]
    assert artis == pytest.approx(y['p_valve_Pa'].max() - y['p_valve_Pa'][0],
                                  rel=5e-3)
    assert artis > 20 * 1.5e5          # Michaud 1,57 bar


# --- B-7: boru + manifold sığası --------------------------------------------
def test_b7_pipe_manifold_free_oscillation():
    hacim, a_m = 5e-3, 1000.0
    c, z = hacim / a_m ** 2, A_W / ALAN
    n = ag.LiquidNetwork(
        [bl.PressureBoundary('tank', lambda t: 50e5 if t <= 0 else 50.5e5),
         bl.Junction('man', hacim, a_m),
         bl.PressureBoundary('oda', 50e5 - 1e4)],
        [boru(down='man'),
         bl.Valve('v', 'man', 'oda', bl.resistance_from_drop(1e4, 1e-3))])
    # Debi ~0: sönümsüz salınım; ω tan(ωL/a)·C·Z = 1 (kapalı biçim)
    w = brentq(lambda q: math.tan(q * L / A_W) * q * c * z - 1.0, 1e-3,
               0.5 * math.pi * A_W / L * (1 - 1e-9))
    r = n.transient(20 * 2 * math.pi / w, reaches_min=60)
    p, t = r['pressure_Pa']['man'], r['t_s']
    # Temel bileşenin frekansı: ortalamadan arındırılmış izdüşüm taraması
    ww = np.linspace(0.9 * w, 1.1 * w, 401)
    pen = np.hanning(len(t))
    guc = [abs(np.sum(pen * (p - p.mean()) * np.exp(-1j * q * t)))
           for q in ww]
    assert ww[int(np.argmax(guc))] == pytest.approx(w, rel=1e-2)


# --- B-8: kütle korunumu -----------------------------------------------------
def test_b8_mass_is_conserved():
    hacim, a_m = 2e-3, 900.0
    kap = lambda t: max(0.2, 1.0 - t / 0.05)            # noqa: E731
    n = ag.LiquidNetwork(
        [bl.PressureBoundary('tank', 50e5), bl.Junction('v'),
         bl.Junction('man', hacim, a_m), bl.PressureBoundary('oda', 20e5)],
        [boru(friction_factor=0.02),
         bl.Valve('vana', 'v', 'man', 2e4, kap),
         bl.Resistance('enj', 'man', 'oda', 1e5)])
    s = n.steady()
    # Kararlı başlangıçta p(x) doğrusaldır: hattaki sıkışma kütlesi ortalamadan
    bas = ((s['pressure_Pa']['tank'] + s['pressure_Pa']['v']) / 2
           * ALAN * L / A_W ** 2)
    r = n.transient(1.2, initial=s, reaches_min=40)
    dt, q = r['numerics']['dt_s'], r['mass_flow_kg_s']
    giren = trapezoid(q['hat/up'], dx=dt)
    cikan = trapezoid(q['enj'], dx=dt)
    birikim = (r['final_line_mass_kg']['hat'] - bas
               + hacim / a_m ** 2 * (r['pressure_Pa']['man'][-1]
                                     - r['pressure_Pa']['man'][0]))
    assert giren - cikan == pytest.approx(birikim, abs=1e-6 * giren)
    # Boru + manifold sığası ayrı ayrı korunur; manifold tek başına:
    m_v = trapezoid(q['vana'], dx=dt)
    assert m_v - cikan == pytest.approx(
        hacim / a_m ** 2 * (r['pressure_Pa']['man'][-1]
                            - r['pressure_Pa']['man'][0]), abs=1e-9 * m_v)


def test_gas_pocket_natural_frequency():
    # Küçük genlik: Z_c·tan(ωL/a) = K_g/ω, K_g = n·p/(ρ·V_g)
    v_g, us, p0 = 2e-4, 1.4, 50e5
    n = ag.LiquidNetwork(
        [bl.PressureBoundary('tank', lambda t: p0 if t <= 0 else 1.001 * p0),
         bl.GasPocket('gaz', density_kg_m3=RHO, reference_pressure_Pa=p0,
                      reference_gas_volume_m3=v_g, polytropic_exponent=us)],
        [boru(down='gaz')])
    bas = {'status': 'computed', 'pressure_Pa': {'tank': p0, 'gaz': p0},
           'mass_flow_kg_s': {'hat': 0.0}, 'warnings': [], 'npsh': {}}
    z, k = A_W / ALAN, us * p0 / (RHO * v_g)
    w = brentq(lambda q: z * math.tan(q * L / A_W) - k / q, 1e-3,
               0.5 * math.pi * A_W / L * (1 - 1e-9))
    r = n.transient(20 * 2 * math.pi / w, initial=bas, reaches_min=60)
    p, t = r['pressure_Pa']['gaz'], r['t_s']
    ww = np.linspace(0.9 * w, 1.1 * w, 401)
    pen = np.hanning(len(t))
    guc = [abs(np.sum(pen * (p - p.mean()) * np.exp(-1j * q * t)))
           for q in ww]
    assert ww[int(np.argmax(guc))] == pytest.approx(w, rel=1e-2)
    assert p.mean() == pytest.approx(1.001 * p0, rel=1e-4)


# --- C: kolon ayrılması ------------------------------------------------------
SU = dict(rho=998.2, mu=1.002e-3, pv=2339.0, K=2.19e9)


def ayrilma(boy, d, e, yuk, v0, t_c, us, kot, n, sure, gaz=None):
    """Rezervuar–boru–vana (atmosfere), vana yasası τ = 1 - (t/t_c)^us."""
    rho = SU['rho']
    a, _ = wave_speed(SU['K'], rho, d, e, 120e9)        # bakır
    m0 = rho * 0.25 * math.pi * d * d * v0
    f = haaland_friction_factor(rho * v0 * d / SU['mu'], 1.5e-6 / d)
    p_r = rho * g0 * yuk + P_SEA_LEVEL_PA
    p_v0 = p_r - rho * g0 * kot - f * boy / d * 0.5 * rho * v0 ** 2
    n_ = ag.LiquidNetwork(
        [bl.PressureBoundary('tank', p_r),
         bl.Junction('v', vapor_pressure_Pa=SU['pv'], density_kg_m3=rho),
         bl.PressureBoundary('atm', P_SEA_LEVEL_PA)],
        [boru(length_m=boy, diameter_m=d, density_kg_m3=rho,
              wave_speed_m_s=a, friction_factor=f, elevation_gain_m=kot,
              vapor_pressure_Pa=SU['pv'], gas_fraction=gaz),
         bl.Valve('vana', 'v', 'atm', (p_v0 - P_SEA_LEVEL_PA) / m0 ** 2,
                  lambda t: 1 - (t / t_c) ** us if t < t_c else 0.0)])
    r = n_.transient(sure, reaches_min=n)
    return r['t_s'], (r['pressure_Pa']['v'] - P_SEA_LEVEL_PA) / (rho * g0) \
        + kot, r


def bolge_tepeleri(t, h, esik):
    """Rezervuar yükünün üstünde kalan sürekli bölgelerin tepeleri."""
    ust = np.concatenate([[False], h > esik, [False]])
    bas = np.nonzero(~ust[:-1] & ust[1:])[0]
    son = np.nonzero(ust[:-1] & ~ust[1:])[0]
    return [float(h[i:j].max()) for i, j in zip(bas, son)
            if t[min(j, len(t) - 1)] - t[i] > 4e-3]


BERGANT = (37.22, 0.0221, 0.00163, 22.0)
KOT = 37.22 * math.sin(math.radians(3.12))


@pytest.mark.parametrize('gaz', [None, 1e-7])
def test_c1_c2_bergant_low_velocity(gaz):
    # Deney ve yazarların DVCM'i: Fluids 3(3):64, Tablo 6.
    t, h, r = ayrilma(*BERGANT, 0.30, 0.009, 5, KOT, 48, 0.45, gaz)
    z = bolge_tepeleri(t, h, 22.0)
    assert z[0] == pytest.approx(62.13, rel=0.10)
    assert z[1] == pytest.approx(95.37, rel=0.15)
    assert z[0] == pytest.approx(65.14, rel=0.05)
    assert z[1] == pytest.approx(99.90, rel=0.05)
    assert r['column_separation'] is True


def test_c3_bergant_third_peak_dgcm():
    t, h, _ = ayrilma(*BERGANT, 0.30, 0.009, 5, KOT, 48, 0.45, 1e-7)
    assert bolge_tepeleri(t, h, 22.0)[2] == pytest.approx(78.62, rel=0.25)


@pytest.mark.xfail(strict=True, reason='C-3 TUTMADI: DVCM üçüncü tepeyi '
                   '%28 yüksek verir (yapay tepe + yarı kararlı sürtünme)')
def test_c3_bergant_third_peak_dvcm():
    t, h, _ = ayrilma(*BERGANT, 0.30, 0.009, 5, KOT, 48, 0.45)
    assert bolge_tepeleri(t, h, 22.0)[2] == pytest.approx(78.62, rel=0.25)


@pytest.mark.parametrize('gaz', [None, 1e-7])
def test_c4_soares(gaz):
    t, h, _ = ayrilma(15.22, 0.020, 0.001, 46.0, 0.497, 0.018, 3, 0.0, 48,
                      0.12, gaz)
    z = bolge_tepeleri(t, h, 46.0)
    assert z[0] == pytest.approx(108.0, rel=0.10)
    assert z[1] == pytest.approx(143.0, rel=0.15)


@pytest.mark.parametrize('n', [24, 48, 96])
def test_c5_bergant_high_velocity_dgcm(n):
    t, h, _ = ayrilma(*BERGANT, 1.40, 0.009, 5, KOT, n, 0.6, 1e-7)
    z = bolge_tepeleri(t, h, 22.0)
    assert z[0] == pytest.approx(210.69, rel=0.10)
    assert z[1] == pytest.approx(204.58, rel=0.15)


@pytest.mark.xfail(strict=True, reason='C-5 DVCM ince ağda TUTMADI: 96 '
                   'dilimde çok kovuklu kapanma yapay tepe (~483 m) üretir')
def test_c5_bergant_high_velocity_dvcm_fine_grid():
    t, h, _ = ayrilma(*BERGANT, 1.40, 0.009, 5, KOT, 96, 0.6)
    assert bolge_tepeleri(t, h, 22.0)[1] == pytest.approx(204.58, rel=0.15)


def kovuk_analitik(w, d_p, gidis):
    """Vanada tek kovuk, sürtünmesiz: kapanma anı ve en büyük tepe.

    Dalga cebiri: faz n'de (n ≥ 1) V_n = ((2n-1)·d - W)/ρa, W = ρaV0,
    d = p_r - p_v. Kovuk ΣV_n·Δt = 0 olunca kapanır; ardından vanada
    p - p_r = 2n·d - W (bir sonraki fazın ilk parçası).
    """
    n, top = 1, 0.0
    while True:
        v = (2 * n - 1) * d_p - w
        if v > 0 and top + v >= 0:
            t = gidis * (n + (-top) / v)
            return t, 2 * n * d_p - w
        top += v
        n += 1


def test_c6_single_cavity_against_wave_algebra():
    w = RHO * A_W * V0
    p_r = w / 3.3 + 2339.0
    n = ag.LiquidNetwork(
        [bl.PressureBoundary('tank', p_r),
         bl.Junction('v', vapor_pressure_Pa=2339.0, density_kg_m3=RHO),
         bl.PressureBoundary('oda', p_r - 1e4)],
        [boru(vapor_pressure_Pa=2339.0),
         bl.Valve('vana', 'v', 'oda', bl.resistance_from_drop(1e4, M0),
                  lambda t: 1.0 if t <= 0 else 0.0)])
    gidis = 2 * L / A_W
    t_k, tepe = kovuk_analitik(w, w / 3.3, gidis)
    r = n.transient(t_k + 1.5 * gidis, reaches_min=100)
    v, t = r['cavity_m3']['v'], r['t_s']
    ilk = int(np.argmax(v > 0))
    son = t[ilk + int(np.argmax(v[ilk:] <= 0))]     # ilk kovuğun kapanışı
    assert son == pytest.approx(t_k, rel=0.02)
    p = r['pressure_Pa']['v'][t > t_k * 1.001]
    assert p.max() - p_r == pytest.approx(tepe, rel=0.02)
    # Kapanışa dek iç düğümde kovuk yok: cebir tek kovuk içindir
    assert r['cavity_m3']['hat'][t <= t_k].max() < 1e-15


# --- hazır devre ------------------------------------------------------------
def s1_oksitleyici(**ek):
    # S1 LOX devresi: motorun yayımladığı düşümler (motorlar.json)
    v = dict(name='ox', mass_flow_kg_s=6.162566, density_kg_m3=1141.0,
             wave_speed_m_s=851.0463, line_length_m=2.5,
             line_diameter_m=0.025, parallel_lines=2,
             drops_Pa=dict(filter=1.81188e5, line=0.60476e5, valve=0.02588e5,
                           injector=15.4e5),
             source=bl.PressureBoundary('kaynak', 87.84253e5),
             chamber='oda', manifold_volume_m3=1e-4,
             vapor_pressure_Pa=P_SEA_LEVEL_PA, gas_fraction=1e-7)
    v.update(ek)
    return ag.feed_circuit(**v)


def test_ready_circuit_reproduces_the_engine_pressure_budget():
    d = s1_oksitleyici()
    n = ag.LiquidNetwork(d['nodes'] + [bl.PressureBoundary('oda', 70e5)],
                         d['links'])
    s = n.steady()
    assert s['mass_flow_kg_s']['ox_injector'] == pytest.approx(6.162566,
                                                               rel=1e-5)
    assert s['pressure_Pa']['ox_manifold'] == pytest.approx(85.4e5, rel=1e-6)
    assert d['omitted'] == ['jacket'] and len(d['valves']) == 2
    e = s1_oksitleyici(drops_Pa=dict(line=1e4, valve=1e3))
    assert e['status'] == 'not_computed'
    assert e['missing_inputs'] == ['drops_Pa.injector']


def test_pumped_shutdown_is_worse_than_a_constant_source():
    """Kapanışta pompa kapalı basmaya çıkar ve oda basıncı düşer."""
    h_n = (87.84253e5 - 3.30156e5) / (1141.0 * g0)
    q_n = 6.162566 / 1141.0
    kapan = lambda t: max(0.0, 1.0 - t / 0.2)            # noqa: E731
    artis = {}
    for ad, ek in {
        'sabit': {}, 'pompa': dict(
            source=bl.Tank('kaynak', 3.30156e5, 1141.0),
            pump=dict(head_coefficients=(1.25 * h_n, 0.0,
                                         -0.25 * h_n / q_n ** 2)))}.items():
        d = s1_oksitleyici(valve_opening=kapan, **ek)
        n = ag.LiquidNetwork(
            d['nodes'] + [bl.PressureBoundary('oda', 70e5)], d['links'])
        r = n.transient(0.22, reaches_min=10)
        p = r['pressure_Pa']['ox_valve_in1']
        assert np.allclose(p, r['pressure_Pa']['ox_valve_in2'], rtol=1e-9)
        artis[ad] = p.max() - p[0]
        # Sabit 70 bar odada manifold buhar basıncına inmez: uyarı yok
        assert not any('flashes and drains' in u for u in r['warnings'])
    # İkinci yol: Allievi zinciri; filtre + hat kaybı toplu dirençtir
    z = ls.allievi_closure(
        length_m=2.5, density_kg_m3=1141.0, wave_speed_m_s=851.0463,
        velocity_m_s=q_n / 2 / (0.25 * math.pi * 0.025 ** 2),
        valve_drop_Pa=0.02588e5, line_drop_Pa=(1.81188 + 0.60476) * 1e5,
        series_drop_Pa=15.4e5, chamber_pressure_Pa=70e5, closure_time_s=0.2)
    assert artis['sabit'] == pytest.approx(z['peak_rise_Pa'], rel=0.03)
    assert artis['pompa'] > 1.2 * artis['sabit']


def test_opening_from_a_closed_valve_reaches_the_steady_engine():
    """Kapalı vana + soğuk oda → açılış → bağımsız kararlı çözüm."""
    a_t, g = 2.0e-3, 70e5 / 6.162566
    d = s1_oksitleyici(valve_opening=lambda t: min(1.0, max(0.0, t / 0.05)))
    oda = bl.Chamber('oda', a_t, g * a_t, 1.4e-3, {'ox_injector': 1e-3},
                     P_SEA_LEVEL_PA)
    n = ag.LiquidNetwork(d['nodes'] + [oda], d['links'])
    s = n.steady()
    assert all(m == 0.0 for m in s['mass_flow_kg_s'].values())
    assert s['pressure_Pa']['oda'] == pytest.approx(P_SEA_LEVEL_PA)
    assert s['pressure_Pa']['ox_valve_in1'] == pytest.approx(87.84253e5)
    r = n.transient(0.5, initial=s, reaches_min=10)
    son = n.steady(1.0, 5.0)
    assert son['pressure_Pa']['oda'] == pytest.approx(70e5, rel=1e-5)
    for k in ('oda', 'ox_manifold', 'ox_valve_in1'):
        assert r['pressure_Pa'][k][-1] == pytest.approx(
            son['pressure_Pa'][k], rel=1e-4), k
    assert r['pressure_Pa']['oda'].min() >= P_SEA_LEVEL_PA * (1 - 1e-9)
    # Açılış çökmesi: vana önü kaynak basıncının belirgin altına iner
    assert r['pressure_Pa']['ox_valve_in1'].min() < 70e5


def test_quadratic_row_has_the_same_root_in_both_forms():
    v = bl.Valve('v', 'a', 'b', 4e4, 0.3)
    for p_u, p_d in ((60e5, 20e5), (20e5, 60e5)):
        kok = math.copysign(0.3 * math.sqrt(40e5 / 4e4), p_u - p_d)
        for bicim in (False, True):
            v.flow_form = bicim
            # Kökün biraz altı: debi biçimi ancak orada devreye girer
            for m in (kok, 0.99 * kok):
                r = v.residual(m, p_u, p_d, 0.0)
                adim = m - r[0] / r[1]
                assert adim == pytest.approx(kok, rel=1e-4)
            assert r[4] == ('m' if bicim else 'p')


@pytest.mark.parametrize('dp_v,us', [(63.0, 2.0), (860.0, 1.0), (4.8e4, 0.5)])
def test_opening_converges_for_low_valve_drops(dp_v, us):
    # Rasgele taramada (saglamlik.py) debi biçimi olmadan düşen bölge
    d = s1_oksitleyici(
        drops_Pa=dict(filter=1.8e5, line=0.6e5, valve=dp_v, injector=15e5),
        valve_opening=lambda t: min(1.0, max(0.0, t / 0.012)) ** us)
    oda = bl.Chamber('oda', 2e-3, 70e5 / 6.162566 * 2e-3, 1.4e-3,
                     {'ox_injector': 5e-4}, P_SEA_LEVEL_PA)
    r = ag.LiquidNetwork(d['nodes'] + [oda], d['links']).transient(
        0.03, reaches_min=8)
    assert r['status'] == 'computed'
    assert r['pressure_Pa']['oda'].max() > 30e5


def test_manifold_draining_to_vapour_pressure_is_declared():
    d = s1_oksitleyici(valve_opening=lambda t: max(0.0, 1.0 - t / 0.02))
    oda = bl.Chamber('oda', 2e-3, 70e5 / 6.162566 * 2e-3, 1.4e-3,
                     ambient_pressure_Pa=0.5e5)
    r = ag.LiquidNetwork(d['nodes'] + [oda], d['links']).transient(
        0.05, reaches_min=5)
    assert any("'ox_manifold'" in u and 'not modelled' in u
               for u in r['warnings'])
    # Kapanışta oda çevre basıncının altına inmez
    assert r['pressure_Pa']['oda'].min() == pytest.approx(0.5e5, rel=1e-9)


def test_pump_speed_follows_affinity():
    p = bl.Pump('p', 'a', 'b', RHO, (800.0, 0.0, -2.0e6),
                speed=lambda t: 1.0 - 0.5 * t)
    assert p.head_m(0.5 * RHO * 0.01, 1.0) == pytest.approx(
        0.25 * p.head_m(RHO * 0.01, 0.0), rel=1e-12)


# --- fail-closed -------------------------------------------------------------
def test_flashing_steady_line_is_rejected():
    n = tek_hat(f=0.02, dp_vana=1e5, p_tank=57e5, vapor_pressure_Pa=56.9e5)
    s = n.steady()
    assert s['status'] == 'two_phase'
    r = n.transient(0.01, initial=s)
    assert r['status'] == 'not_computed' and 'flash' in r['reason']


def test_missing_vapour_pressure_is_declared():
    r = tek_hat(lambda t: 0.0 if t > 0 else 1.0, p_tank=2e5).transient(0.1)
    assert any('NOT evaluated' in u for u in r['warnings'])
    assert any('absolute zero' in u for u in r['warnings'])


def test_blowdown_tank_follows_polytropic_gas():
    tk = bl.Tank('tank', 30e5, RHO, mode='blowdown', ullage_volume_m3=0.01,
                 liquid_mass_kg=50.0, polytropic_exponent=1.4)
    n = ag.LiquidNetwork([tk, bl.PressureBoundary('oda', 10e5)],
                         [bl.Resistance('enj', 'tank', 'oda', 4e5)])
    r = n.transient(2.0, dt_s=1e-3)
    m = trapezoid(r['mass_flow_kg_s']['enj'], r['t_s'])
    p_son = 30e5 * (0.01 / (0.01 + m / RHO)) ** 1.4
    assert r['pressure_Pa']['tank'][-1] == pytest.approx(p_son, rel=1e-3)
    bos = bl.Tank('tank', 30e5, RHO, mode='blowdown', ullage_volume_m3=0.01,
                  liquid_mass_kg=1.0, polytropic_exponent=1.4)
    with pytest.raises(ValueError, match='ran out of liquid'):
        ag.LiquidNetwork([bos, bl.PressureBoundary('oda', 10e5)],
                         [bl.Resistance('enj', 'tank', 'oda', 4e5)]
                         ).transient(2.0, dt_s=1e-3)


def test_common_time_step_limits_wave_speed_adjustment():
    n = ag.LiquidNetwork(
        [bl.PressureBoundary('tank', 40e5), bl.Junction('a'),
         bl.PressureBoundary('oda', 20e5)],
        [boru('k1', down='a', length_m=2.5, friction_factor=0.02),
         boru('k2', 'a', 'oda', length_m=0.371, friction_factor=0.02)])
    r = n.transient(0.01, reaches_min=5, wave_speed_tolerance=0.005)
    assert all(abs(x) <= 0.005 for x in
               r['numerics']['wave_speed_adjustment'].values())


@pytest.mark.parametrize('kotu', [
    lambda: bl.Valve('v', 'a', 'b', 1e4, 1.5).opening_at(0.0),
    lambda: bl.Pump('p', 'a', 'b', 1e3, (100.0, 0.0, 1.0)),
    lambda: bl.Tank('t', 1e5, 1e3, mode='blowdown'),
    lambda: bl.Junction('j', 1e-3),
    lambda: boru(gas_fraction=1e-7),
    lambda: ag.LiquidNetwork([bl.Junction('a')], []),
    lambda: ag.LiquidNetwork([bl.PressureBoundary('a', 1e5)],
                             [bl.Resistance('r', 'a', 'yok', 1.0)]),
])
def test_bad_inputs_are_rejected(kotu):
    with pytest.raises(ValueError):
        kotu()
