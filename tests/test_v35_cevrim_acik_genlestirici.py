# -*- coding: utf-8 -*-
"""V35/SIVI-ÇEVRİM — açık genleştirici çevrimi (ölçütler L1-L10, OLCUT.md)."""

import json
import math

import pytest

from hrma.constants import G_0
from hrma.engines import expander_bleed_cycle as eb
from hrma.engines.cycle_power_balance import (
    CycleSolution, _exhaust_isp_s, _turbine_work_real_gas,
    pump_shaft_power_w, solve_cycle)

#: "Development of Turbopump for LE-9 Engine", IHI 技報 57(3), 2017, s. 60
#: Tablo 1-3, %100 itki. Pompa verimi yayımlanmamış (HRMA varsayılanı 0,75).
LE9_PUBLISHED = {
    'thrust_vac_n': 1471e3, 'isp_vac_s': 425.0, 'fuel_flow_kg_s': 51.6,
    'ox_flow_kg_s': 303.0, 'fuel_turbine_flow_kg_s': 9.1,
    'ox_turbine_flow_kg_s': 8.3, 'ox_turbine_inlet_k': 318.0}
LE9 = dict(turbine_arrangement='series', mr_basis='engine', tit_K=443.0,
           turbine_pr=8.5, turbine_pr_ox=2.5, eta_turbine=0.65,
           eta_turbine_ox=0.71, pump_discharge_ox_bar=179.0,
           pump_discharge_fuel_bar=191.0, turbine_inlet_pressure_bar=83.0,
           turbine_inlet_pressure_ox_bar=9.4, ambient_pressure_bar=1e-6)
#: LiquidRocketEngine (LOX/LH2, 100 bar, ε 37) oda vakum Isp'si, oda O/F'inde
#: (olcum_sivi_cevrim.py → sonuc.json ``le9.oda_isp``).
LE9_CHAMBER_ISP = {5.9: 437.3335478430625, 7.184: 428.61191441288787}


def le9(**kw):
    a = dict(LE9, isp_main_s=LE9_CHAMBER_ISP[7.184])
    a.update(kw)
    return eb.solve_expander_bleed_cycle(100.0, 354.6, 303.0 / 51.6, 'lh2',
                                         **a)


SMALL = dict(turbine_pr=15.0, tit_K=400.0, isp_main_s=440.0)


def small(pc=36.0, mdot=31.0, mr=5.0, fuel='lh2', **kw):
    return eb.solve_expander_bleed_cycle(pc, mdot, mr, fuel,
                                         **dict(SMALL, **kw))


def leaf_residuals(s):
    """Artık, yayımlanan yapraklardan (debi × özgül iş ⟷ pompa bağıntısı)."""
    rho = {'oxidizer': 1141.0, 'fuel': 70.85}
    out = []
    for sh in s.shafts:
        t = sh['turbine']
        pump = sum(p['mdot_kg_s'] * p['dp_bar'] * 1e5
                   / (rho[p['propellant']] * p['efficiency'])
                   for p in sh['pumps'])
        out.append(abs(t['mdot_kg_s'] * t['specific_work_J_kg'] - pump)
                   / pump)
    return out


@pytest.mark.parametrize('make', [
    le9, small, lambda: small(coolant_branch='all_fuel'),
    lambda: small(mr_basis='engine'),
    lambda: small(tit_K=None, regen_heat_kw=15000.0,
                  coolant_branch='all_fuel'),
    lambda: small(turbine_arrangement='series', turbine_pr=3.0,
                  turbine_pr_ox=1.2)])
def test_l1_guc_dengesi_yapraklardan(make):
    s = make()
    assert s.converged
    assert max(leaf_residuals(s)) <= 1e-9
    assert s.power_residual_rel <= 1e-9
    assert s.turbine_power_total_W == pytest.approx(s.pump_power_total_W,
                                                    rel=1e-9)


def test_l2_l3_le9_turbin_debileri():
    s = le9()
    f, o = (sh['turbine'] for sh in s.shafts)
    assert f['mdot_kg_s'] == pytest.approx(
        LE9_PUBLISHED['fuel_turbine_flow_kg_s'], rel=0.15)
    assert o['mdot_kg_s'] == pytest.approx(
        LE9_PUBLISHED['ox_turbine_flow_kg_s'], rel=0.15)
    assert o['inlet_temp_K'] == pytest.approx(
        LE9_PUBLISHED['ox_turbine_inlet_k'], rel=0.05)
    # Fark, ikinci türbinin çevresinden geçen akıştır (LE-9: 9,1 → 8,3)
    by = s.bleed['turbine_bypass_kg_s']
    assert by['fuel_turbine'] == pytest.approx(0.0, abs=1e-9)
    assert by['ox_turbine'] == pytest.approx(f['mdot_kg_s'] - o['mdot_kg_s'],
                                             rel=1e-12)
    assert by['ox_turbine'] > 0


def test_l4_l5_le9_isp_ve_itki():
    s = le9()
    assert s.main_chamber['mr'] == pytest.approx(7.184, abs=0.01)
    assert s.isp_engine_s == pytest.approx(LE9_PUBLISHED['isp_vac_s'],
                                           rel=0.03)
    thrust = 354.6 * s.isp_engine_s * G_0
    assert thrust == pytest.approx(LE9_PUBLISHED['thrust_vac_n'], rel=0.04)
    # Sızdırma olmadan (motor O/F'inde kapalı çevrim) Isp yüksek kalıyordu
    assert s.isp_engine_s < LE9_CHAMBER_ISP[5.9]


def le9_63():
    """LE-9'un %63 kısılmış noktası (aynı kaynak, Tablo 2-3).

    Türbin verimleri %100 noktasınınkidir; kısılmışınki yayımlanmamış.
    """
    return eb.solve_expander_bleed_cycle(
        63.0, 190.0 + 32.4, 190.0 / 32.4, 'lh2', **dict(
            LE9, pump_discharge_ox_bar=131.0, pump_discharge_fuel_bar=138.0,
            turbine_inlet_pressure_bar=45.0, turbine_pr=8.3,
            turbine_inlet_pressure_ox_bar=5.1, turbine_pr_ox=2.4))


def test_l11_le9_kisilmis_nokta_debileri():
    f, o = (sh['turbine'] for sh in le9_63().shafts)
    assert f['mdot_kg_s'] == pytest.approx(4.9, rel=0.15)
    assert o['mdot_kg_s'] == pytest.approx(4.5, rel=0.15)


def test_l11_le9_kisilmis_nokta_ikinci_turbin_sicakligi():
    # 3.1.0: normal hidrojen tablosuyla 313 K (−%5,1) çıkıp bandı tutmuyordu
    # (xfail'di); çevrim para-hidrojene geçince yayımlanan 330 K tutuyor.
    assert le9_63().shafts[1]['turbine']['inlet_temp_K'] == pytest.approx(
        330.0, rel=0.05)


def test_l6_kapali_sinir_pompa_gucu_sifira_giderken():
    last = None
    for dp in (30.0, 3.0, 0.3, 0.03):
        # Pompa girişi çıkışın dp altında → güç dp ile sıfıra gider
        s = small(pump_inlet_ox_bar=45.2 - dp, pump_inlet_fuel_bar=45.2 - dp)
        assert s.converged
        f = s.bleed['fraction_of_total']
        dev = s.isp_loss_s / f
        assert dev == pytest.approx(440.0 - s.secondary_exhaust_isp_s,
                                    rel=1e-9)
        assert 31.0 - s.main_chamber['mdot_kg_s'] == pytest.approx(
            s.bleed['mdot_kg_s'], rel=1e-9)
        if last is not None:
            assert f == pytest.approx(last / 10.0, rel=0.02)
        last = f
    closed = solve_cycle('expander', 36.0, 31.0, 5.0, 'lh2',
                         regen_heat_kw=15000.0, isp_main_s=440.0)
    assert closed.converged
    assert s.isp_engine_s == pytest.approx(closed.isp_engine_s, rel=1e-4)
    assert s.main_chamber['mdot_kg_s'] == pytest.approx(
        closed.main_chamber['mdot_kg_s'], rel=1e-4)


def test_l7_kapali_genlestirici_ayni_islevlerle_kapanir():
    c = solve_cycle('expander', 36.0, 31.0, 5.0, 'lh2',
                    regen_heat_kw=15000.0)
    assert c.converged
    t = c.shafts[0]['turbine']
    dh, _ = _turbine_work_real_gas('ParaHydrogen', t['inlet_temp_K'],
                                   t['inlet_pressure_bar'] * 1e5,
                                   t['pressure_ratio'], t['efficiency'])
    # 3.1.0: hidrojen pompasında Δh_s/η (cycle_power_balance.PUMP_WORK_BASIS)
    p = sum(pump_shaft_power_w({'oxidizer': 'lox', 'fuel': 'lh2'}[
                                   q['propellant']], q['mdot_kg_s'],
                               q['inlet_pressure_bar'],
                               q['discharge_pressure_bar'],
                               {'oxidizer': 1141.0, 'fuel': 70.85}[
                                   q['propellant']], q['efficiency'])
            for q in c.shafts[0]['pumps'])
    assert t['mdot_kg_s'] * dh == pytest.approx(p, rel=1e-9)
    # Aynı türbin durumu ve aynı pompa basınçları bu çözücüye verilir:
    # gereken debi kapalı çevrimin türbin debisidir (yakıtın tamamı).
    m_f = c.shafts[0]['pumps'][1]['mdot_kg_s']
    s = small(mr_basis='engine', tit_K=t['inlet_temp_K'],
              turbine_pr=t['pressure_ratio'], eta_turbine=t['efficiency'],
              turbine_inlet_pressure_bar=t['inlet_pressure_bar'],
              pump_discharge_fuel_bar=c.pump_discharge_fuel_bar,
              pump_discharge_ox_bar=c.pump_discharge_ox_bar)
    assert s.converged is False          # oda yakıtı kalmaz: açık çevrim değil
    m_need = p / dh
    assert m_need == pytest.approx(m_f, rel=1e-9)


def test_l8_sabit_nokta_ve_sureklilik():
    got = [small(initial_bleed_fraction=f).bleed['mdot_kg_s']
           for f in (0.005, 0.03, 0.2)]
    assert max(got) == pytest.approx(min(got), rel=1e-9)
    got = [small(initial_bleed_fraction=f, tit_K=None, regen_heat_kw=15000.0,
                 coolant_branch='all_fuel').bleed['mdot_kg_s']
           for f in (0.005, 0.03, 0.2)]
    assert max(got) == pytest.approx(min(got), rel=1e-9)
    for s in (small(), le9()):
        pumps = [p for sh in s.shafts for p in sh['pumps']]
        total = sum(p['mdot_kg_s'] for p in pumps)
        want = 31.0 if len(s.shafts) == 1 else 354.6
        assert total == pytest.approx(want, rel=1e-12)
        ch = s.main_chamber
        assert sum(x['mdot_kg_s'] for x in ch['inlet_streams']) == \
            pytest.approx(ch['mdot_kg_s'], rel=1e-12)
        assert ch['mdot_kg_s'] + s.turbine_exhaust['mdot_kg_s'] == \
            pytest.approx(want, rel=1e-12)


def test_l8_karisim_orani_esaslari():
    a = small()                                      # oda O/F'i verildi
    assert a.main_chamber['mr'] == pytest.approx(5.0, rel=1e-12)
    assert a.engine_mr < 5.0
    b = small(mr=a.engine_mr, mr_basis='engine')     # motor O/F'i verildi
    assert b.main_chamber['mr'] == pytest.approx(5.0, rel=1e-9)
    assert b.bleed['mdot_kg_s'] == pytest.approx(a.bleed['mdot_kg_s'],
                                                 rel=1e-9)


def test_l9_yonler():
    b = lambda **k: small(**k).bleed['mdot_kg_s']          # noqa: E731
    base = b()
    assert b(tit_K=500.0) < base < b(tit_K=300.0)
    assert b(eta_turbine=0.75) < base
    assert b(turbine_pr=25.0) < base
    assert b(pc=50.0) > base
    assert b(eta_pump_fuel=0.65) > base
    lo, hi = small(eta_turbine=0.75), small(eta_turbine=0.4)
    assert lo.isp_engine_s > hi.isp_engine_s
    assert small(regen_dp_bar=10.0).bleed['mdot_kg_s'] > base


def test_l10_isi_ve_sicaklik_kipi_birbirinin_tersi():
    for make, kw in ((le9, {}), (small, {'coolant_branch': 'all_fuel'}),
                     (small, {})):
        a = make(**kw)
        q = a.regen_jacket['heat_required_kw']
        b = make(tit_K=None, regen_heat_kw=q, **kw)
        assert b.converged
        assert b.bleed['mdot_kg_s'] == pytest.approx(a.bleed['mdot_kg_s'],
                                                     rel=1e-6)
        assert b.regen_jacket['exit_temperature_k'] == pytest.approx(
            a.regen_jacket['exit_temperature_k'], rel=1e-6)
        assert b.regen_jacket['bleed_heat_sensitivity'] < 0
    # Ceketi yalnız sızdırma soğutuyorsa kök ısıya aşırı duyarlıdır
    assert b.regen_jacket['bleed_heat_sensitivity'] < -3.0


def test_l10_isi_payi_ve_yetmeyen_isi():
    q = le9().regen_jacket['heat_required_kw']
    ok = le9(regen_heat_kw=1.1 * q)
    assert ok.converged
    assert ok.regen_jacket['heat_margin_kw'] == pytest.approx(0.1 * q,
                                                              rel=1e-9)
    bad = le9(regen_heat_kw=0.9 * q)
    assert bad.converged is False and bad.power_residual_rel is None
    assert bad.warnings[-1]['code'] == 'warn.cycle.expander_bleed_heat_short'
    # Isı fazlaysa (yalnız ısı verilince) kök yoktur, uydurulmaz
    hot = le9(tit_K=None, regen_heat_kw=1.5 * q)
    assert hot.converged is False
    assert hot.warnings[-1]['params']['side'] == 'surplus'
    cold = le9(tit_K=None, regen_heat_kw=0.3 * q)
    assert cold.converged is False
    assert cold.warnings[-1]['params']['side'] == 'deficit'


def test_ceket_enerjisi_yapraklardan():
    import CoolProp.CoolProp as CP
    s = le9()
    j, p = s.regen_jacket, s.shafts[0]['pumps'][0]
    h0 = CP.PropsSI('H', 'T', 20.3, 'P', 3e5, 'ParaHydrogen')
    h_in = h0 + p['power_W'] / p['mdot_kg_s']
    h_out = CP.PropsSI('H', 'T', 443.0, 'P', 83e5, 'ParaHydrogen')
    assert j['heat_required_kw'] == pytest.approx(
        s.bleed['mdot_kg_s'] * (h_out - h_in) / 1e3, rel=1e-9)
    assert j['inlet_temperature_k'] > 20.3            # pompa ısıtır


def test_ceket_debisi_kola_gore():
    s = small()
    assert s.regen_jacket['coolant_flow_kg_s'] == s.bleed['mdot_kg_s']
    s = small(coolant_branch='all_fuel')
    assert s.regen_jacket['coolant_flow_kg_s'] == pytest.approx(
        s.shafts[0]['pumps'][1]['mdot_kg_s'], rel=1e-12)


def test_egzoz_karisimi_ve_isp_yapraklardan():
    """LE-9: ikinci türbinin çevresinden geçen gaz egzozu ısıtır."""
    import CoolProp.CoolProp as CP
    s = le9()
    f, o = (sh['turbine'] for sh in s.shafts)
    by = s.bleed['turbine_bypass_kg_s']['ox_turbine']
    x = s.turbine_exhaust
    h1 = CP.PropsSI('H', 'T', f['exit_temp_K'], 'P',
                    f['exit_pressure_bar'] * 1e5, 'ParaHydrogen')
    h2 = CP.PropsSI('H', 'T', o['exit_temp_K'], 'P',
                    o['exit_pressure_bar'] * 1e5, 'ParaHydrogen')
    h = (o['mdot_kg_s'] * h2 + by * h1) / (o['mdot_kg_s'] + by)
    t = CP.PropsSI('T', 'H', h, 'P', x['pressure_bar'] * 1e5, 'ParaHydrogen')
    assert x['temperature_k'] == pytest.approx(t, rel=1e-6)
    assert x['temperature_k'] > o['exit_temp_K'] + 1.0
    # Egzoz genişlemesi termik mükemmel gaz: γ = cp/(cp − R)
    cp = CP.PropsSI('C', 'T', t, 'P', x['pressure_bar'] * 1e5, 'ParaHydrogen')
    g = cp / (cp - 8314.462618 / 2.016)
    want = math.sqrt(2 * cp * t * (1 - (1e-6 / x['pressure_bar'])
                                   ** ((g - 1) / g))) / G_0
    assert s.secondary_exhaust_isp_s == pytest.approx(want, rel=1e-6)


def test_seri_oksitleyici_turbini_cok_isterse_yakit_turbini_atlanir():
    s = small(turbine_arrangement='series', turbine_pr=8.0,
              turbine_pr_ox=1.2)
    assert s.converged
    f, o = (sh['turbine'] for sh in s.shafts)
    assert o['mdot_kg_s'] > f['mdot_kg_s']
    assert s.bleed['mdot_kg_s'] == pytest.approx(o['mdot_kg_s'], rel=1e-9)
    # Karışan taze gaz ikinci türbini ısıtır
    assert f['exit_temp_K'] < o['inlet_temp_K'] < 400.0
    assert max(leaf_residuals(s)) <= 1e-9


def test_egzoz_lulesi():
    gas = {'cp_J_kgK': 14500.0, 'gamma': 1.4}
    ideal = _exhaust_isp_s(gas, 266.0, 3.76, 1e-6)
    got = [eb.exhaust_nozzle_isp_s(gas, 266.0, 3.76, 1e-6, e)
           for e in (1.0, 5.0, 50.0, 1e5)]
    assert got == sorted(got) and got[-1] < ideal
    assert got[-1] == pytest.approx(ideal, rel=0.02)
    # ε = 1: boğulmuş akış, F/ṁ = a* (1 + 1/γ)
    r = 14500.0 * 0.4 / 1.4
    a = math.sqrt(1.4 * r * 266.0 / 1.2)
    assert got[0] == pytest.approx(a * (1 + 1 / 1.4) / G_0, rel=1e-5)
    assert eb.exhaust_nozzle_isp_s(gas, 266.0, 1.5, 1.01325, 5.0) == 0.0


def test_eksik_ve_gecersiz_girdi():
    s = small(turbine_pr=None)
    assert s.converged is False and s.isp_engine_s is None
    assert s.warnings[0]['params']['missing'] == ['turbine_pr']
    s = small(tit_K=None)
    assert s.warnings[0]['params']['missing'] == ['tit_K or regen_heat_kw']
    s = small(fuel='rp1')
    assert s.warnings[0]['code'] == 'warn.cycle.expander_fuel_unsupported'
    s = small(turbine_inlet_pressure_bar=500.0)
    assert s.converged is False
    s = small(isp_main_s=None)
    assert s.converged and s.isp_mode == 'not_modelled'
    for kw in ({'tit_K': -1.0}, {'turbine_pr': 0.9}, {'eta_turbine': 1.5},
               {'turbine_arrangement': 'x'}, {'coolant_branch': 'x'},
               {'mr_basis': 'x'}, {'initial_bleed_fraction': 1.0},
               {'tit_K': True}):
        with pytest.raises(ValueError):
            small(**kw)


def test_oda_stokiyometri_uyarisi():
    q = le9().regen_jacket['heat_required_kw']
    s = le9(tit_K=None, regen_heat_kw=0.8 * q)
    codes = {w['code'] for w in s.warnings}
    assert ('warn.cycle.expander_bleed_chamber_over_stoichiometric' in codes
            and s.main_chamber['mr'] > 7.94)
    assert not le9().warnings


def test_isp_islev_olarak_oda_karisimini_alir():
    seen = []

    def isp(mr):
        seen.append(mr)
        return 430.0
    s = le9(isp_main_s=isp)
    assert seen == [s.main_chamber['mr']]


def test_metan():
    s = eb.solve_expander_bleed_cycle(60.0, 10.0, 3.2, 'methane',
                                      turbine_pr=10.0, tit_K=500.0,
                                      isp_main_s=350.0)
    assert s.converged and s.power_residual_rel <= 1e-9
    assert 0.0 < s.bleed['fraction_of_total'] < 0.2


def test_o1_alanlar_ve_json():
    s = le9().to_dict()
    assert set(CycleSolution('x').to_dict()) <= set(s)
    json.dumps(s, allow_nan=False)
