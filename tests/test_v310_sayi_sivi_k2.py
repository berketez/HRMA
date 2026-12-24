"""V310 / SAYI-SIVI K2 — oksitleyicice zengin türbinde gerçek gaz işi.

Karar K2 (22 Ara 2026): RD-170 oksitleyici basma basıncı +%22,2 → −%0,2,
RD-120 +%15,3 → +%7,4 (RD-120 basınç oranı −%4,0'a kayar).
Bağımsız yol: izentrop boyunca ∫v dp (yalnız yoğunluk ve türevleri; ürünün
kullandığı entalpi/entropi işlevleri çağrılmaz) ve Cantera'nın oksijen hâl
denklemi (Reynolds 1979, başka denklem).
"""

import numpy as np
import pytest

from hrma.engines import cycle_power_balance as B
from hrma.engines.multi_chamber import solve_multi_chamber_cycle

KGF = 0.980665
HP = 745.6998715822702


def _vdp(t, p, pr, n=2000):
    """İzentropik iş ∫v dp; dT/dp|s = T (∂v/∂T)_p / c_p (orta nokta)."""
    import CoolProp.CoolProp as CP

    def f(tt, q):
        v = 1.0 / CP.PropsSI('D', 'T', tt, 'P', q, 'Oxygen')
        beta = CP.PropsSI('ISOBARIC_EXPANSION_COEFFICIENT', 'T', tt, 'P', q,
                          'Oxygen')
        return v, tt * v * beta / CP.PropsSI('C', 'T', tt, 'P', q, 'Oxygen')
    ln, w = np.linspace(np.log(p), np.log(p / pr), n + 1), 0.0
    for a, b in zip(ln[:-1], ln[1:]):
        dq = np.exp(b) - np.exp(a)
        _, k = f(t, np.exp(a))
        v, k = f(t + k * dq / 2.0, np.exp((a + b) / 2.0))
        w -= v * dq
        t += k * dq
    return w


@pytest.mark.parametrize('t,p,pr,oran', [
    (772.0, 509.0, 1.94, 1.1158), (735.0, 318.716, 1.76, 1.0724)])
def test_oran_bagimsiz_vdp_tumleviyle_ayni(t, p, pr, oran):
    u = B.ox_rich_real_gas_factor(t, p, pr)
    assert u == pytest.approx(
        _vdp(t, p * 1e5, pr) / _vdp(t, pr * 1e5, pr), rel=1e-3)
    assert u == pytest.approx(oran, rel=1e-3)


def test_oran_baska_hal_denklemiyle_yuzde_1_5_icinde():
    ct = pytest.importorskip('cantera')

    def dh(p, pr=1.94, t=772.0):
        g = ct.Oxygen()
        g.TP = t, p
        h, s = g.h, g.s
        g.SP = s, p / pr
        return h - g.h
    assert B.ox_rich_real_gas_factor(772.0, 509.0, 1.94) == pytest.approx(
        dh(509e5) / dh(1.94e5), rel=0.015)


def _rd120():
    pc = 166 * KGF
    return B.solve_cycle(
        'staged_combustion', pc, 242.9, 2.6, 'rp1', preburner_mode='ox_rich',
        tit_K=735.0, eta_turbine=0.72, eta_pump_ox=0.66, eta_pump_fuel=0.65,
        regen_dp_bar=358 * KGF - 1.2 * pc - 2.0)


def test_rd120_karardaki_farklar():
    """Sutton & Biblarz 9. baskı Tablo 11-3."""
    s = _rd120()
    t = s.shafts[0]['turbine']
    assert s.converged and s.power_residual_rel <= 1e-9
    assert 100 * (s.pump_discharge_ox_bar / KGF / 347.0 - 1) == \
        pytest.approx(7.4, abs=0.2)
    assert 100 * (t['pressure_ratio'] / 1.76 - 1) == pytest.approx(
        -4.0, abs=0.2)
    assert t['real_gas']['status'] == 'ok'
    assert t['real_gas']['real_gas_work_factor'] == pytest.approx(
        B.ox_rich_real_gas_factor(735.0, t['inlet_pressure_bar'],
                                  t['pressure_ratio']), rel=1e-12)
    # Yayımlanan özgül iş = güç / debi (iki sayı tek hesaptan).
    assert t['specific_work_J_kg'] * t['mdot_kg_s'] == pytest.approx(
        t['power_W'], rel=1e-9)
    ideal = B._turbine_specific_work(t['gas'], 735.0, t['pressure_ratio'],
                                     0.72)
    assert t['specific_work_J_kg'] / ideal == pytest.approx(
        t['real_gas']['real_gas_work_factor'], rel=1e-9)


def test_tam_akislida_yalniz_oksitleyici_mil():
    s = B.solve_cycle('full_flow_staged_combustion', 250.0, 600.0, 3.6, 'methane',
                      isp_main_s=350.0)
    f, o = (next(m for m in s.shafts if m['name'] == ad)['turbine']
            for ad in ('fuel', 'ox'))
    assert 'real_gas' not in f
    assert o['real_gas']['real_gas_work_factor'] > 1.05
    assert o['power_W'] == pytest.approx(
        o['mdot_kg_s'] * o['specific_work_J_kg'], rel=1e-9)


@pytest.mark.parametrize('cevrim,ek', [
    ('gas_generator', {}), ('staged_combustion',
                            {'preburner_mode': 'fuel_rich'}),
    ('tap_off', {})])
def test_oteki_cevrimler_degismez(cevrim, ek, monkeypatch):
    """Yakıtça zengin / açık çevrim gerçek gaz oranını hiç çağırmaz."""
    a = B.solve_cycle(cevrim, 100.0, 60.0, 2.3, 'rp1', isp_main_s=300.0,
                      **ek).to_dict()
    monkeypatch.setattr(B, 'ox_rich_real_gas_factor',
                        lambda *_: pytest.fail('gerçek gaz oranı çağrıldı'))
    b = B.solve_cycle(cevrim, 100.0, 60.0, 2.3, 'rp1', isp_main_s=300.0,
                      **ek).to_dict()
    assert a == b
    assert all('real_gas' not in m['turbine'] for m in a['shafts'])


def test_oran_hesaplanamazsa_adiyla_soyler(monkeypatch):
    monkeypatch.setattr(B, 'ox_rich_real_gas_factor', lambda *_: None)
    s = _rd120()
    k = s.shafts[0]['turbine']['real_gas']
    assert k['status'] == 'not_evaluated'
    assert k['real_gas_work_factor'] is None
    assert 'warn.cycle.ox_rich_real_gas_missing' in [
        w['code'] for w in s.warnings]
