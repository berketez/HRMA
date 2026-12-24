"""V36 GEÇİCİ REJİM: yeniden ateşleme bütçesi (``engine_restart``).

Ölçütler: docs/scofield/raw/OH/V310/gecici-rejim/olcutler.md, bölüm C.
"""
import math

import CoolProp.CoolProp as CP
import numpy as np
import pytest
from scipy.integrate import quad, solve_ivp

from hrma.analysis import engine_restart as er

YANIS = dict(propellant_kg=300.0, start_loss_kg=0.9, shutdown_loss_kg=0.8)
OTURTMA = dict(thrust_N=100.0, vehicle_mass_kg=2000.0, liquid_travel_m=1.5,
               specific_impulse_s=220.0, settling_multiple=5.0)
GAZ = dict(tank_pressure_Pa=3.6e5, expelled_volume_m3=0.3,
           tank_gas_temperature_K=250.0, gas_molar_mass=4.0026,
           bottle_volume_m3=0.03, bottle_pressure_Pa=300e5,
           bottle_temperature_K=290.0, minimum_bottle_pressure_Pa=20e5,
           polytropic_exponent=1.3)
ISI = dict(hot_mass_kg=5.0, hot_specific_heat=400.0, hot_temperature_K=600.0,
           node_mass_kg=2.0, node_specific_heat=450.0,
           node_temperature_K=110.0, conductance_W_K=2.0)


def celik(t):
    """Paslanmaz benzeri artan c(T); yalnız test eğrisi."""
    return 500.0 * (1.0 - math.exp(-t / 90.0))


SOGUTMA = dict(fluid='lox', pressure_Pa=3e5, inlet_temperature_K=92.0,
               metal_mass_kg=9.0, metal_specific_heat=celik,
               metal_temperature_K=290.0)


def test_c1_oturtma_kapali_form():
    r = er.settling_burn(**OTURTMA)
    t = 5.0 * math.sqrt(2 * 1.5 / 0.05)
    assert r['duration_s'] == pytest.approx(t, rel=1e-9)
    assert r['propellant_kg'] == pytest.approx(100.0 * t / (9.80665 * 220.0),
                                               rel=1e-9)


def test_c2_sogutma_iki_sinir_bagimsiz_integral():
    r = er.chilldown_consumption(**SOGUTMA)
    ts = CP.PropsSI('T', 'P', 3e5, 'Q', 0, 'Oxygen')
    hl = CP.PropsSI('H', 'P', 3e5, 'T', 92.0, 'Oxygen')
    hg = CP.PropsSI('H', 'P', 3e5, 'Q', 1, 'Oxygen')
    q = 9.0 * quad(celik, ts, 290.0, epsrel=1e-12)[0]
    assert r['heat_j'] == pytest.approx(q, rel=1e-9)
    assert r['maximum_kg'] * (hg - hl) == pytest.approx(q, rel=1e-9)
    alt = quad(lambda t: 9.0 * celik(t) / (
        CP.PropsSI('H', 'P', 3e5, 'T', max(t, ts + 1e-6), 'Oxygen') - hl),
        ts, 290.0, epsrel=1e-10)[0]
    assert r['minimum_kg'] == pytest.approx(alt, rel=1e-6)
    assert r['minimum_kg'] < r['maximum_kg']


def test_c2_soguk_metal_harcamaz_ve_gecersizler():
    r = er.chilldown_consumption(**{**SOGUTMA, 'metal_temperature_K': 95.0})
    assert r['maximum_kg'] == 0.0
    with pytest.raises(ValueError):                # sıvı değil
        er.chilldown_consumption(**{**SOGUTMA, 'inlet_temperature_K': 120.0})
    with pytest.raises(ValueError):                # kritik üstü
        er.chilldown_consumption(**{**SOGUTMA, 'pressure_Pa': 60e5})


def test_c3_isi_geri_yurumesi_kayipsiz_kapali_form():
    r = er.soak_back(**ISI, coast_s=300.0)
    ch, cn, k = 2000.0, 900.0, 2.0
    ort = (ch * 600.0 + cn * 110.0) / (ch + cn)
    lam = k * (1 / ch + 1 / cn)
    assert r['node_at_restart_k'] == pytest.approx(
        ort + (110.0 - ort) * math.exp(-lam * 300.0), rel=1e-6)
    toplam = ch * r['hot_temperature_k'] + cn * r['node_temperature_k']
    assert np.max(np.abs(toplam / toplam[0] - 1.0)) <= 1e-9
    assert r['node_peak_k'] == pytest.approx(ort, rel=1e-12)
    assert math.isinf(r['node_peak_time_s'])


def test_c3_kayipli_hal_sayisal_cozumle_ve_tepe():
    r = er.soak_back(**ISI, coast_s=1800.0, node_loss_W_K=0.3,
                     hot_loss_W_K=0.1)
    s = solve_ivp(lambda t, y: [
        (-2.0 * (y[0] - y[1]) - 0.1 * (y[0] - 293.15)) / 2000.0,
        (2.0 * (y[0] - y[1]) - 0.3 * (y[1] - 293.15)) / 900.0],
        (0.0, 6000.0), [600.0, 110.0], rtol=1e-11, atol=1e-9,
        dense_output=True)
    assert r['node_at_restart_k'] == pytest.approx(float(s.sol(1800.0)[1]),
                                                   rel=1e-6)
    t = np.linspace(0.0, 6000.0, 60001)
    y = s.sol(t)[1]
    assert r['node_peak_k'] == pytest.approx(y.max(), rel=1e-6)
    assert r['node_peak_time_s'] == pytest.approx(t[y.argmax()], abs=0.2)


def test_c4_buhar_kilidi():
    ts = CP.PropsSI('T', 'P', 3.6e5, 'Q', 0, 'Oxygen')
    a = er.vapor_lock(fluid='lox', pressure_Pa=3.6e5, node_temperature_K=130.0)
    assert a['boiling_temperature_k'] == pytest.approx(ts, rel=1e-9)
    assert a['vapor_lock']
    # Bastırma basıncında tam sınırda; onun üstünde kilit yok
    p = a['pressure_to_suppress_bar'] * 1e5
    assert er.vapor_lock(fluid='lox', pressure_Pa=1.001 * p,
                         node_temperature_K=130.0)['vapor_lock'] is False
    b = er.vapor_lock(fluid='lox', pressure_Pa=3.6e5, node_temperature_K=95.0,
                      node_peak_K=140.0)
    assert not b['vapor_lock'] and b['boils_during_coast']
    with pytest.raises(ValueError, match='rp1'):
        er.vapor_lock(fluid='rp1', pressure_Pa=1e5, node_temperature_K=300.0)


def test_c5_basinclandirma_gazi():
    r = er.pressurant_budget(**GAZ)
    rg = 8314.462618 / 4.0026
    assert r['gas_per_burn_kg'] == pytest.approx(3.6e5 * 0.3 / (rg * 250.0),
                                                 rel=1e-9)
    # Şişede kalan gaz: son basınç ve politropik son sıcaklıkla
    t = 290.0 * (20.0 / 300.0) ** (0.3 / 1.3)
    kalan = 20e5 * 0.03 / (rg * t)
    assert r['loaded_kg'] - r['usable_kg'] == pytest.approx(kalan, rel=1e-9)


def test_c6_atesleme_sayisi_en_kucuk_kaynak():
    def n(**k):
        d = dict(burn=YANIS, igniter=dict(units=7),
                 propellant=dict(usable_kg=1e4), pressurant=GAZ,
                 settling={**OTURTMA, 'available_kg': 100.0}, **k.pop('ek', {}))
        return er.restart_budget(**{**d, **k})
    r = n()
    assert (r['limiting'], r['ignitions'], r['restarts']) == (
        'pressurant', 6, 5)
    r = n(igniter=dict(units=3))
    assert (r['limiting'], r['ignitions']) == ('igniter', 3)
    r = n(propellant=dict(usable_kg=2 * 301.7))
    assert (r['limiting'], r['ignitions']) == ('propellant', 2)
    # Bir gram eksik: ikinci ateşleme sayılmaz
    r = n(propellant=dict(usable_kg=2 * 301.7 - 1e-3))
    assert r['ignitions'] == 1
    bir = er.settling_burn(**OTURTMA)['propellant_kg']
    r = n(settling={**OTURTMA, 'available_kg': 2.5 * bir})
    assert (r['limiting'], r['ignitions']) == ('settling', 3)


def test_c6_sogutma_ve_oturtma_butceye_girer():
    r = er.restart_budget(
        burn=YANIS, propellant=dict(usable_kg=1500.0),
        settling={**OTURTMA, 'from_main_tank': True},
        chilldown=[{**SOGUTMA, 'restart_metal_temperature_K': 200.0}])
    ilk = er.chilldown_consumption(**SOGUTMA)['maximum_kg']
    yeni = er.chilldown_consumption(
        **{**SOGUTMA, 'metal_temperature_K': 200.0})['maximum_kg']
    ot = er.settling_burn(**OTURTMA)['propellant_kg']
    k = r['per_restart_kg']
    assert k['chilldown_kg'] == pytest.approx(yeni) and yeni < ilk
    assert k['settling_kg'] == pytest.approx(ot)
    bir = 301.7 + yeni + ot
    assert r['resources']['propellant'] == pytest.approx(
        1.0 + (1500.0 - 301.7 - ilk) / bir, rel=1e-12)
    assert r['overhead_fraction'] == pytest.approx(1.0 - 300.0 / bir)


def test_isi_geri_yurumesi_sogutma_sicakligini_belirler():
    r = er.restart_budget(
        burn=YANIS, propellant=dict(usable_kg=1500.0),
        soak={**ISI, 'coast_s': 1800.0, 'node_loss_W_K': 0.3},
        chilldown=[SOGUTMA], feed=[dict(fluid='lox', pressure_Pa=3.6e5)])
    assert r['chilldown'][0]['restart']['metal_initial_k'] == pytest.approx(
        r['soak_back']['node_at_restart_k'])
    assert r['vapor_lock'][0]['vapor_lock']
    assert any('above its boiling point' in u['fallback'] for u in r['warnings'])


def test_eksik_girdi():
    r = er.restart_budget(burn=dict(propellant_kg=300.0))
    assert r['status'] == 'not_evaluated'
    assert r['missing'] == ['burn.start_loss_kg', 'burn.shutdown_loss_kg']
    r = er.restart_budget(burn=YANIS)
    assert r['status'] == 'not_evaluated' and r['ignitions'] is None
    assert len(r['warnings']) >= 4
    # Bağlantı sözleşmesi: uyarı biçimi
    for u in r['warnings']:
        assert set(u) == {'code', 'severity', 'params', 'fallback'}
        assert u['code'].startswith('warn.restart.')


def test_gecis_kaybi_baslatma_arti_kapatma():
    """Toplam kayıp: başta ve sonda oda boş → giren - ∫F/(g0·Isp)."""
    from tests.test_v36_gecici_baslatma import (BASLATMA, basincli, baslat,
                                                et)
    e, b = baslat(sure=0.12)
    isp = 257.1140587482419
    k = et.liquid_engine(basincli(), {
        **BASLATMA, 'oxidizer_valve_s': (0.02, 0.06),
        'fuel_valve_s': (0.02, 0.06)}, mode='shutdown')
    k = et.simulate_liquid(
        k['network'], duration_s=0.2, reaches_min=4, design_pressure_Pa=50e5,
        thrust=k['thrust'], initial=k['initial'], shutdown_signal_s=0.02)
    r = er.transient_losses(start=b, shutdown=k, specific_impulse_s=isp,
                            shutdown_signal_s=0.02)
    assert r['dome_fill_kg'] == pytest.approx(1e-4 * (1141.0 + 810.0),
                                              rel=1e-2)
    # Bağımsız: odanın tuttuğu kütle başlatma kaybını alttan sınırlar
    h = b['history']
    i = int(np.searchsorted(b['t_s'], b['time_to_90_percent_s'])) - 1
    tutulan = sum(h[a][i] for a in (
        'gas_oxidizer_kg', 'gas_fuel_kg', 'unburned_oxidizer_kg',
        'unburned_fuel_kg'))
    assert 0.0 < tutulan < r['start_loss_kg'] + r['shutdown_loss_kg'] \
        + tutulan
    assert r['shutdown_loss_kg'] > -tutulan
    eksik = er.transient_losses(start={}, shutdown=k, specific_impulse_s=isp,
                                shutdown_signal_s=0.02)
    assert eksik['status'] == 'not_evaluated'
