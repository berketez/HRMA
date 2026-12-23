"""V32 sıvı hat — iki fazlı akış (liquid_two_phase): D ölçütleri."""

import math

import numpy as np
import pytest

CoolProp = pytest.importorskip('CoolProp.CoolProp')
PropsSI = CoolProp.PropsSI

from hrma.analysis import liquid_two_phase as tp                # noqa: E402
from hrma.analysis.liquid_network import LiquidNetwork          # noqa: E402
from hrma.analysis.liquid_network_components import (           # noqa: E402
    PressureBoundary, TwoPhaseInjector)
from hrma.engines.injector_design import (hem_flux_solution,    # noqa: E402
                                          nhne_mass_flow)

PSI = 6894.757
DELIK = 0.25 * math.pi * 0.0015 ** 2
#: Waxman ve ark., Şekil 13: (aşırı basınç psi, P1 psig, plato kg/s)
WAXMAN = [(371, 937, 0.0955), (329, 896, 0.0905), (290, 837, 0.0855),
          (269, 808, 0.0830), (206, 752, 0.0725), (169, 705, 0.0670),
          (115, 668, 0.0585), (79, 616, 0.0530), (41, 568, 0.0480)]
#: Aynı yayın Tablo 3 (CO₂): P1, P2, Ps [MPa], ṁ [kg/s]
CO2 = {1: (6.78, 4.42, 5.70, 0.059), 2: (6.81, 5.21, 5.63, 0.057),
       4: (6.89, 4.07, 5.72, 0.060), 5: (6.48, 3.83, 2.45, 0.089)}
#: Palacz & Cieślik Tablo 2: L/D → kritik debi [g/s] (±5)
PALACZ = {2.7: 45.4, 4.7: 42.5, 8.0: 42.0, 12.0: 41.6, 20.0: 40.3}


def _waxman(asiri, p1, model='nhne', oran=0.3):
    p = (p1 + 14.696) * PSI
    t = PropsSI('T', 'P', p - asiri * PSI, 'Q', 0, 'N2O')
    return tp.injector_mass_flow(
        fluid='n2o', inlet_pressure_Pa=p, back_pressure_Pa=oran * p,
        area_m2=DELIK, discharge_coefficient=0.77, model=model,
        temperature_K=t), p, t


def test_d1_n2o_choked_plateau():
    sapma = [_waxman(a, p)[0]['mass_flow_kg_s'] / m - 1 for a, p, m in WAXMAN]
    assert sum(abs(s) <= 0.10 for s in sapma) >= 7
    assert max(abs(s) for s in sapma) <= 0.15
    assert all(_waxman(a, p)[0]['choked'] for a, p, _ in WAXMAN)


def test_plateau_does_not_depend_on_back_pressure():
    a = _waxman(169, 705, oran=0.3)[0]['mass_flow_kg_s']
    assert a == _waxman(169, 705, oran=0.6)[0]['mass_flow_kg_s']


def test_d2_single_phase_point():
    r = tp.injector_mass_flow(
        fluid='n2o', inlet_pressure_Pa=4.85e6,
        back_pressure_Pa=4.85e6 - 100 * PSI, area_m2=DELIK,
        discharge_coefficient=0.77, temperature_K=280.0)
    assert r['mass_flow_kg_s'] == pytest.approx(0.047, rel=0.05)
    assert r['flashing'] is False


def test_d3_co2_table():
    def debi(n, cd):
        p1, p2, ps, _ = CO2[n]
        return tp.injector_mass_flow(
            fluid='co2', inlet_pressure_Pa=p1 * 1e6, back_pressure_Pa=p2 * 1e6,
            area_m2=DELIK, discharge_coefficient=cd,
            temperature_K=PropsSI('T', 'P', ps * 1e6, 'Q', 0, 'CO2')
        )['mass_flow_kg_s']
    cd = CO2[5][3] / debi(5, 1.0)          # tek fazlı deneyden
    for n in (1, 2, 4):
        assert debi(n, cd) == pytest.approx(CO2[n][3], rel=0.15), n


def test_d4_saturated_n2o_hem():
    # Yayının kendi girdileri: C_d = 0,9 (su), hat kaybı 4–5 bar (orta 4,5).
    t = 294.4
    p_t = PropsSI('P', 'T', t, 'Q', 0, 'N2O')
    p = p_t - 4.5e5
    x = PropsSI('Q', 'P', p, 'H', PropsSI('H', 'T', t, 'Q', 0, 'N2O'), 'N2O')
    m = tp.injector_mass_flow(
        fluid='n2o', inlet_pressure_Pa=p, back_pressure_Pa=10e5, quality=x,
        area_m2=DELIK, discharge_coefficient=0.9, model='hem')
    for olcum in PALACZ.values():
        assert m['mass_flow_kg_s'] * 1e3 == pytest.approx(olcum, rel=0.15)


def _iki_hem(t, p1, p2):
    a = hem_flux_solution({'T1_K': t, 'p1_pa': p1, 'p2_pa': p2})['G']
    return tp.hem_flux(tp.liquid_state('n2o', pressure_Pa=p1,
                                       temperature_K=t), p2)['G'] / a - 1


def test_d5_hem_agrees_with_product_at_saturation():
    for t in (280.0, 290.0, 294.4):
        p = PropsSI('P', 'T', t, 'Q', 0, 'N2O')
        assert abs(_iki_hem(t, p, 10e5)) <= 0.02


@pytest.mark.xfail(strict=True, reason='D-5 aşırı soğutulmuş girişte '
                   'TUTMADI: üründeki HEM sıvıyı sıkıştırılamaz alır, giriş '
                   'entropisi p1\'den bağımsızdır; fark %5–8')
def test_d5_hem_agrees_with_product_when_subcooled():
    assert abs(_iki_hem(280.0, 48.5e5, 10e5)) <= 0.02
    assert abs(_iki_hem(290.0, 60e5, 10e5)) <= 0.02


def test_d6_no_flashing_is_single_phase():
    h = tp.liquid_state('n2o', pressure_Pa=60e5, temperature_K=280.0)
    for f in (tp.hem_flux, tp.nhne_flux):
        assert f(h, 40e5)['G'] == pytest.approx(
            math.sqrt(2 * h['rho_kg_m3'] * 20e5), rel=1e-12)


def test_nhne_blend_is_the_published_equation():
    # Waxman verisi κ'nın biçimini ayırt etmiyor (SPI ≈ HEM); Eş. 8–9 elle.
    h = tp.liquid_state('n2o', pressure_Pa=42e5, temperature_K=280.0)
    p2 = 35e5                                   # boğulma basıncının üstünde
    hem = tp.hem_flux(h, p2)
    assert hem['choked'] is False and hem['flashing'] is True
    ad = dict(zip(('p', 's'), (p2, h['s_J_kgK'])))
    g_hem = PropsSI('D', 'P', ad['p'], 'S', ad['s'], 'N2O') * math.sqrt(
        2 * (h['h_J_kg'] - PropsSI('H', 'P', ad['p'], 'S', ad['s'], 'N2O')))
    g_spi = math.sqrt(2 * h['rho_kg_m3'] * (42e5 - p2))
    k = math.sqrt((42e5 - p2) / (h['p_vapor_Pa'] - p2))
    assert k > 1.5 and g_hem < 0.95 * g_spi
    assert tp.nhne_flux(h, p2)['G'] == pytest.approx(
        k / (1 + k) * g_spi + g_hem / (1 + k), rel=1e-6)


def test_product_nhne_overpredicts_choked_flow():
    """Bulgu kaydı: üründeki NHNE boğulmadan sonra da artar (deney: plato).

    ΔP = 300 psi'de, düşük aşırı basınçta ölçümün en az %15 üstü. Ürün
    düzeltilince bu test güncellenmelidir.
    """
    for asiri, p1, m in WAXMAN[-3:]:
        _, p, t = _waxman(asiri, p1)
        u = nhne_mass_flow(0.77, DELIK, p / 1e5, p / 1e5 - 300 * PSI / 1e5,
                           p / 1e5 - asiri * PSI / 1e5, t)['mdot_kg_s']
        assert u / m - 1 > 0.15


# --- kaynayan hat -------------------------------------------------------------
def test_line_single_phase_limit_is_darcy():
    r = tp.flashing_line(fluid='water', inlet_pressure_Pa=10e5,
                         mass_flow_kg_s=1.0, diameter_m=0.02, length_m=5.0,
                         friction_factor=0.02, temperature_K=290.0)
    rho = PropsSI('D', 'P', 10e5, 'T', 290, 'Water')
    v = 1.0 / (rho * 0.25 * math.pi * 4e-4)
    assert 10e5 - r['exit_pressure_Pa'] == pytest.approx(
        0.02 * 5 / 0.02 * 0.5 * rho * v * v, rel=1e-3)
    assert r['exit_quality'] == 0.0 and r['boiling_starts_at_m'] is None


def test_line_choking_length_matches_fanno():
    """Boğulma mantığı: seyrek azotla ideal gaz Fanno boyu (kapalı biçim)."""
    # Gaz girişi liquid_state kapısından geçmez; çekirdek aynı denklemle
    # doğrudan sınanır: dp/dx = -(f/D)G²v/2 / (1 + G² dv/dp).
    g, r_g, t0, m1, f, d = 1.4, 296.8, 300.0, 0.3, 0.02, 0.02
    fanno = ((1 - m1 ** 2) / (g * m1 ** 2) + (g + 1) / (2 * g) * math.log(
        (g + 1) * m1 ** 2 / (2 + (g - 1) * m1 ** 2)))
    p1, t1 = 1e5, t0 / (1 + 0.2 * m1 ** 2)
    v1 = r_g * t1 / p1
    akis = m1 * math.sqrt(g * r_g * t1) / v1
    cp = g * r_g / (g - 1)

    def v_of(p):               # h + G²v²/2 = h0, v = RT/p
        a, b = 0.5 * akis ** 2 / cp, p / r_g
        return 2 * t0 / (b + math.sqrt(b * b + 4 * a * t0))
    x, p, v = 0.0, p1, v1
    dp = p1 / 20000
    while True:
        v2 = v_of(p - dp)
        kalan = dp - akis ** 2 * (v2 - v)
        if kalan <= 0:
            break
        x += kalan / (f / d * 0.25 * akis ** 2 * (v + v2))
        p, v = p - dp, v2
    assert f * x / d == pytest.approx(fanno, rel=1e-3)


def test_line_chokes_and_says_so():
    p = PropsSI('P', 'T', 294.4, 'Q', 0, 'N2O')
    ortak = dict(fluid='n2o', inlet_pressure_Pa=p, diameter_m=0.0127,
                 length_m=2.0, friction_factor=0.015, quality=0.0)
    a = tp.flashing_line(mass_flow_kg_s=1.0, **ortak)
    b = tp.flashing_line(mass_flow_kg_s=2.0, **ortak)
    c = tp.flashing_line(mass_flow_kg_s=3.0, **ortak)
    assert a['exit_quality'] < b['exit_quality']
    assert a['exit_pressure_Pa'] > b['exit_pressure_Pa']
    assert c['status'] == 'choked' and 'chokes' in c['reason']
    assert 'exit_quality' not in c


# --- ağ bağı -------------------------------------------------------------------
def test_two_phase_injector_in_the_network_is_isolated_when_choked():
    p1, t = 60e5, 281.0
    e = TwoPhaseInjector('enj', 'tank', 'oda', fluid='n2o', temperature_K=t,
                         discharge_coefficient=0.77, area_m2=DELIK,
                         pressure_range_Pa=(50e5, 65e5))
    n = LiquidNetwork(
        [PressureBoundary('tank', p1),
         PressureBoundary('oda', lambda z: 15e5 + 3e5 * math.sin(60 * z))],
        [e])
    r = n.transient(0.2, dt_s=1e-3)
    q = r['mass_flow_kg_s']['enj']
    d = tp.injector_mass_flow(fluid='n2o', inlet_pressure_Pa=p1,
                              back_pressure_Pa=15e5, area_m2=DELIK,
                              discharge_coefficient=0.77, temperature_K=t)
    assert q[0] == pytest.approx(d['mass_flow_kg_s'], rel=5e-3)
    assert np.ptp(q) <= 1e-9          # oda salınımı enjektörden geçmez
    with pytest.raises(ValueError, match='outside the tabulated range'):
        e.mass_flow(70e5, 15e5)


@pytest.mark.parametrize('kw', [
    dict(fluid='rp1', temperature_K=290.0),
    dict(fluid='n2o', temperature_K=320.0),
    dict(fluid='n2o', temperature_K=305.0),       # p1 < p_v: sıvı değil
])
def test_unsupported_states_give_no_number(kw):
    r = tp.injector_mass_flow(inlet_pressure_Pa=50e5, back_pressure_Pa=10e5,
                              area_m2=DELIK, discharge_coefficient=0.7, **kw)
    assert r['status'] == 'not_computed' and 'mass_flow_kg_s' not in r
