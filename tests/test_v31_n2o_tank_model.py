"""N₂O tankı (3.1.0): denge dışı model ve besleme bağlaşımının sayısal bekçileri.

Ölçütler: docs/scofield/raw/OH/V310/n2o-tanki/olcutler.md (S1–S8)."""
import math

import numpy as np
import pytest
from scipy.integrate import trapezoid

pytest.importorskip('CoolProp')

from hrma.analysis import nitrous_feed_coupling as nf  # noqa: E402
from hrma.analysis import nitrous_tank_nonequilibrium as nt  # noqa: E402
from hrma.analysis.tank_blowdown import N2OSaturation, N2OTankBlowdown  # noqa: E402

V, T0, FILL, D = 0.0187349, 293.15, 0.85, 0.2121


def make_tank(closure=None, **kw):
    a = dict(liquid_fill_fraction=FILL, inner_diameter_m=D)
    a.update(kw)
    return nt.NonequilibriumN2OTank(
        V, a.pop('T0', T0), closure or nt.EvaporationClosure(
            'bubble', bubble_number_per_m3=9.1e7), **a)


def constant_flow(t, s, e):
    return 1.2 if s['phase'] == 'liquid' else 0.3 * s['P'] / 3e6


CLOSURES = {
    'bubble': nt.EvaporationClosure('bubble', bubble_number_per_m3=9.1e7),
    'surface': nt.EvaporationClosure('surface', enhancement=2e3),
    'relaxation': nt.EvaporationClosure('relaxation', relaxation_time_s=.05)}


@pytest.mark.parametrize('name', sorted(CLOSURES))
def test_mass_and_energy_close(name):
    """S1, S2: iki düğüm + tek düğümlü kuyruk boyunca."""
    r = make_tank(CLOSURES[name]).simulate(constant_flow, 14.0)
    assert r['liquid_exhausted_s'] is not None and r['time_s'][-1] == 14.0
    assert r['mass_closure'] <= 1e-9 and r['energy_closure'] <= 1e-9


def test_mass_flow_history_integrates_to_delivered_mass():
    """Kapanış yalnız integratörün iç hesabı değil: yayımlanan ṁ(t)'nin
    bağımsız yamuk toplamı da çıkan kütleyi verir."""
    r = make_tank().simulate(constant_flow, 8.0, output_dt_s=0.005)
    m = trapezoid(r['mdot_kg_s'], r['time_s'])
    assert m == pytest.approx(r['delivered_mass_kg'], rel=1e-9)
    left = r['liquid_mass_kg'][-1] + r['vapour_mass_kg'][-1]
    start = r['initial_liquid_kg'] + r['initial_vapour_kg']
    assert start - left == pytest.approx(m, rel=1e-8)


def test_wall_and_pressurant_energy_close():
    w = nt.TankWall(5.0, 900.0, 0.4)
    r = make_tank(wall=w).simulate(constant_flow, 12.0)
    assert r['energy_closure'] <= 1e-9
    r = make_tank(pressurant={'fluid': 'Nitrogen', 'pressure_pa': 60e5}
                  ).simulate(constant_flow, 9.0)
    assert r['mass_closure'] <= 1e-9 and r['energy_closure'] <= 1e-9
    assert r['tank_pressure_pa'][0] == pytest.approx(60e5, rel=1e-3)


def independent_equilibrium(r):
    """Tek düğümlü denge: aynı çıkan kütle, sıvı h_l(T) ile çıkar (RK4).

    Hâl CoolProp'un D–U çözümünden okunur; iki düğümlü kodla ortak yolu yok."""
    from CoolProp.CoolProp import AbstractState, DmassUmass_INPUTS, iHmass
    st = AbstractState('HEOS', 'NitrousOxide')
    sat = nt._Eos().saturation_at_T(T0)
    ml, mv = sat['rho_l'] * V * FILL, sat['rho_v'] * V * (1 - FILL)
    y = np.array([ml + mv, ml * sat['u_l'] + mv * sat['u_v']])

    def f(y):
        st.update(DmassUmass_INPUTS, y[0] / V, y[1] / y[0])
        return np.array([-1.2, -1.2 * st.saturated_liquid_keyed_output(iHmass)])
    dt, out = 0.05, []
    for k in range(int(8.0 / dt) + 1):
        f(y)
        out.append((k * dt, st.p()))
        a = f(y); b = f(y + dt / 2 * a); c = f(y + dt / 2 * b); d = f(y + dt * c)
        y = y + dt / 6 * (a + 2 * b + 2 * c + d)
    return np.array(out)


def test_infinite_evaporation_rate_recovers_equilibrium():
    """S3: τ → 0'da bağımsız denge çözümü; sapma τ ile küçülür."""
    ref, err = None, []
    for tau in (1e-2, 1e-3, 1e-5):
        r = make_tank(nt.EvaporationClosure.equilibrium(tau)).simulate(
            constant_flow, 8.05)
        ref = independent_equilibrium(r) if ref is None else ref
        p = np.interp(ref[:, 0], r['time_s'], r['tank_pressure_pa'])
        err.append(np.max(np.abs(p / ref[:, 1] - 1)))
    assert err[0] > err[1] > err[2]
    assert err[2] <= 1e-3


def test_equilibrium_limit_matches_product_tank():
    """S4: üründeki N2OTankBlowdown (0,005 s adım)."""
    r = make_tank(nt.EvaporationClosure.equilibrium(1e-5)).simulate(
        constant_flow, 8.05)
    h = N2OTankBlowdown(V, T0, FILL).simulate(1.2, 8.0, dt=0.005)
    p = np.interp(h['time'], r['time_s'], r['tank_pressure_pa'])
    assert np.max(np.abs(p / h['pressure'] - 1)) <= 1e-3


@pytest.mark.parametrize('T', [245.0, 273.15, 293.15, 305.0])
def test_saturation_matches_single_source(T):
    """S5."""
    s, q = nt._Eos().saturation_at_T(T), N2OSaturation()
    for a, b in ((s['p'], q.psat(T)), (s['rho_l'], q.rho_l(T)),
                 (s['rho_v'], q.rho_v(T)), (s['h_v'], q.h_v(T))):
        assert a == pytest.approx(b, rel=1e-10)


def test_tighter_tolerance_does_not_move_the_answer():
    """S6."""
    f = nf.InjectorFeed(3e-5)
    a, b = (nf.simulate_cold_flow(make_tank(), f, 15.0, 20e5, rtol=q)
            for q in (1e-7, 1e-8))
    t = np.linspace(0, 11, 111)
    pa, pb = (np.interp(t, r['time_s'], r['tank_pressure_pa']) for r in (a, b))
    assert np.max(np.abs(pa / pb - 1)) <= 1e-4
    assert a['liquid_exhausted_s'] == pytest.approx(b['liquid_exhausted_s'],
                                                    rel=1e-4)


@pytest.mark.parametrize('ja', [1e-3, 1e-2, 0.1, 0.3, 1.0, 3.0, 10.0, 100.0])
def test_bubble_growth_approximation_against_scriven(ja):
    """S7."""
    assert nt.bubble_growth_beta(ja) == pytest.approx(nt.scriven_beta(ja),
                                                      rel=0.05)


def _inlet(T=T0):
    e = nt._Eos()
    s = e.saturation_at_T(T)
    e.sat.update(nt._CP.QT_INPUTS, 0.0, T)
    return s['rho_l'], s['h_l'], e.sat.smass(), s['p']


def test_injector_limits_and_choking():
    """S8."""
    rho, h, s, p = _inlet()
    sub = nf.liquid_injector_flux(rho, h, s, p + 10e5, p + 1e5, p)
    assert sub['G'] == pytest.approx(math.sqrt(2 * rho * 9e5), rel=1e-12)
    g = [nf.liquid_injector_flux(rho, h, s, p, q, p) for q in
         (45e5, 40e5, 30e5, 20e5, 5e5)]
    for r in g:
        assert r['G_hem'] <= r['G'] <= r['G_spi']
    assert not g[1]['choked'] and all(r['choked'] for r in g[2:])
    assert g[2]['G'] == pytest.approx(g[4]['G'], rel=1e-9)
    assert nf.liquid_injector_flux(rho, h, s, p, p, p)['G'] == 0.0


def test_injector_agrees_with_product_before_choking():
    from hrma.engines import injector_design as I
    for T in (273.15, 293.15):
        rho, h, s, p = _inlet(T)
        for r in (0.95, 0.85):
            a = nf.liquid_injector_flux(rho, h, s, p, r * p, p)
            q = I.nhne_mass_flow(1.0, 1.0, p / 1e5, r * p / 1e5, p / 1e5, T)
            assert a['G'] == pytest.approx(q['mdot_kg_s'], rel=1e-3)
            assert a['G_hem'] == pytest.approx(q['mdot_hem_kg_s'], rel=1e-3)


def test_choking_station_is_inside_the_scan():
    for T in (250.0, 273.15, 293.15, 303.0):
        rho, h, s, p = _inlet(T)
        r = nf.homogeneous_equilibrium_flux(h, s, p, 1e5)
        assert nf._HEM_MIN_RATIO * 1.2 < r['p_station_pa'] / p < 0.99


def test_line_resistance_lowers_the_flow():
    tank = make_tank()
    s = tank.node_states(tank.y0)
    s['phase'] = 'liquid'
    psat = nf._psat_function(tank)
    a = nf.InjectorFeed(3e-5).flow(s, 30e5, psat)['mdot']
    b = nf.InjectorFeed(3e-5, line_resistance_1_m4=4e7)
    mb = b.flow(s, 30e5, psat)['mdot']
    assert 0.0 < mb < a
    # hat düşümü: P_tank − p1 = R ṁ²/2ρ, aynı p1'de enjektör aynı debiyi verir
    p1 = s['P'] - 4e7 * mb ** 2 / (2 * s['rho_l'])
    s1 = s['s_l'] + (s['P'] - p1) / (s['rho_l'] * s['T_l'])
    g = nf.liquid_injector_flux(s['rho_l'], s['h_l'], s1, p1, 30e5,
                                psat(s['T_l']))['G']
    assert 3e-5 * g == pytest.approx(mb, rel=1e-6)


def test_dip_and_recovery_exist_only_out_of_equilibrium():
    a = make_tank().simulate(constant_flow, 6.0)
    b = make_tank(nt.EvaporationClosure.equilibrium(1e-4)).simulate(
        constant_flow, 6.0)
    da = nt.pressure_dip(a['time_s'], a['tank_pressure_pa'])
    db = nt.pressure_dip(b['time_s'], b['tank_pressure_pa'])
    assert da['depth_pa'] > 1.5 * db['depth_pa']
    assert da['recovery_pa'] > 1e4 and db['recovery_pa'] == 0.0
    assert max(a['liquid_superheat_k']) > 1.0
    assert max(abs(v) for v in b['liquid_superheat_k']) < 0.05


def test_bubble_seed_radius_is_not_a_hidden_parameter(monkeypatch):
    p = []
    for r0 in (3e-6, 3e-5):
        monkeypatch.setattr(nt, 'BUBBLE_SEED_RADIUS_M', r0)
        r = make_tank().simulate(constant_flow, 6.0)
        p.append(np.interp(np.linspace(0, 6, 61), r['time_s'],
                           r['tank_pressure_pa']))
    assert np.max(np.abs(p[0] / p[1] - 1)) < 0.01


def test_supercharge_keeps_the_pressure_above_saturation_at_first():
    r = make_tank(pressurant={'fluid': 'Helium', 'pressure_pa': 65e5}
                  ).simulate(constant_flow, 0.5)
    assert r['tank_pressure_pa'][0] > 64e5
    assert r['tank_pressure_pa'][5] > r['tank_pressure_pa'][-1]


@pytest.mark.parametrize('kw,exc', [
    (dict(T0=310.0), nt.TankStateError), (dict(T0=150.0), nt.TankStateError),
    (dict(liquid_fill_fraction=None), ValueError),
    (dict(liquid_fill_fraction=1.0), nt.TankStateError),
    (dict(liquid_fill_fraction=None, total_mass_kg=20.0), nt.TankStateError),
    (dict(inner_diameter_m=None), ValueError),
    (dict(inner_diameter_m=None, wall=nt.TankWall(5., 900., .4),
          closure=nt.EvaporationClosure.equilibrium()), ValueError)])
def test_unphysical_inputs_are_rejected(kw, exc):
    with pytest.raises(exc):
        make_tank(**kw)


def test_closure_and_feed_reject_missing_numbers():
    for a in (('bubble',), ('surface',), ('relaxation',), ('magic',)):
        with pytest.raises(ValueError):
            nt.EvaporationClosure(*a)
    with pytest.raises(ValueError):
        nf.InjectorFeed(0.0)
    with pytest.raises(ValueError):
        nf.InjectorFeed(1e-5, model='omega')
    with pytest.raises(ValueError):
        nt.liquid_transport(309.3)


def test_transport_table_reproduces_source_rows():
    """NBS TN 693 Tablo 6, 68 °F satırı; Eş. 31 seyreltik gaz."""
    r = nt.liquid_transport(293.15)
    assert r['mu_pa_s'] == pytest.approx(5.4078e-5 * 1.4881639, rel=1e-9)
    assert r['k_w_mk'] == pytest.approx(.047495 * 1.7307347, rel=1e-9)
    g = nt.dilute_gas_transport(300.0)
    # bağımsız ölçek: N₂O gazı 300 K'de ~15 µPa·s ve ~0,017 W/(m·K)
    assert 1.3e-5 < g['mu_pa_s'] < 1.7e-5 and 0.014 < g['k_w_mk'] < 0.020


def test_single_node_tail_is_isentropic_without_wall():
    """Adyabatik kuyrukta kalan gazın özgül entropisi değişmez."""
    r = make_tank(nt.EvaporationClosure.equilibrium(1e-4)).simulate(
        constant_flow, 14.0)
    t = np.array(r['time_s'])
    st = nt._CP.AbstractState('HEOS', nt.FLUID)
    s = []
    for tt in (r['liquid_exhausted_s'] + .1, 12.0, 14.0):
        i = int(np.argmin(abs(t - tt)))
        # (P, ρ) → s; ıslak bölgede de tekil
        st.update(nt._CP.DmassP_INPUTS, r['vapour_mass_kg'][i] / V,
                  r['tank_pressure_pa'][i])
        s.append(st.smass())
    assert max(s) - min(s) < 0.5   # J/(kg·K)


def _chamber(**kw):
    a = dict(throat_area_m2=7.062e-4, a=6.399e-5, n=.554,
             fuel_density_kg_m3=920., grain_length_m=.66276,
             port_diameter_m=.0797965, max_port_diameter_m=.10323,
             volume_m3=5.05e-3, gas_rt_j_kg=322.9 * 3279.,
             c_star=lambda of: 1450.0, thrust_coefficient=lambda p: 1.4)
    a.update(kw)
    return nf.HybridChamber(**a)


def test_motor_coupling_is_quasi_steady_consistent():
    r = nf.simulate_motor(make_tank(), nf.InjectorFeed(3.2e-5), _chamber(), 6.0)
    i = len(r['time_s']) // 2
    out = r['chamber_pressure_pa'][i] * 7.062e-4 / 1450.0
    assert out == pytest.approx(r['mdot_kg_s'][i] + r['mdot_fuel_kg_s'][i],
                                rel=2e-3)
    assert r['total_impulse_n_s'] == pytest.approx(
        trapezoid(r['thrust_n'], r['time_s']), rel=1e-3)
    grown = math.pi / 4 * (r['port_diameter_m'][-1] ** 2 - .0797965 ** 2)
    assert r['fuel_consumed_kg'] == pytest.approx(920 * .66276 * grown,
                                                  rel=1e-6)


def test_motor_stops_when_the_web_is_gone():
    r = nf.simulate_motor(make_tank(), nf.InjectorFeed(3.2e-5),
                          _chamber(max_port_diameter_m=.09), 30.0)
    assert r['end_event'] == 'fuel_web_burnout'


def test_pull_through_height_scales_with_flow():
    a = nf.gas_pull_through_height_m(1e-3, 800., 150.)
    assert nf.gas_pull_through_height_m(2e-3, 800., 150.) / a == \
        pytest.approx(2 ** .4)


def _ballistics(**e):
    from types import SimpleNamespace as NS
    motor = dict(flux_mode='ox', At=7.062e-4, a=6.399e-5, n=.554, rho_f=920.,
                 L_grain=.66276, D_port_initial=.0797965, D_ch=.10323,
                 V_c_actual=5.05e-3, V_c=1e-3, R=322.9, T_c=3279., P_a=1.01325,
                 P_c=30., m_ox=12.5, mdot_ox=1.25, port_count=1,
                 _instantaneous_performance=lambda of: (1423., 200.))
    motor.update(e)
    return NS(tank=N2OTankBlowdown.from_oxidizer_mass(12.5, T0, FILL),
              e=NS(**motor), erosion=None, _cd_nozzle=.98,
              _thrust_coefficient=lambda p: 1.4)


def test_block_for_the_product_engine():
    import json
    b = nf.nonequilibrium_tank_block(_ballistics(), T0)
    json.dumps(b)
    assert b['status'] == 'ok' and b['time_s'][0] == 0.0
    assert b['mdot_ox_kg_s'][0] == pytest.approx(1.25, rel=2e-3)
    assert b['chamber_pressure_bar'][0] == pytest.approx(30.0, rel=.01)
    # ürünün itki tanımı: F = C_F·P_c·A_t·C_D
    assert b['thrust_n'][3] == pytest.approx(
        1.4 * b['chamber_pressure_bar'][3] * 1e5 * 7.062e-4 * .98, rel=1e-9)
    assert {len(b[k]) for k in ('time_s', 'thrust_n', 'phase',
                                'tank_pressure_bar')} == {len(b['time_s'])}
    w = b['warnings'][0]
    assert set(w) == {'code', 'severity', 'params', 'fallback'}


def test_two_ports_burn_twice_the_perimeter():
    a, b = _chamber(), _chamber(port_count=2)
    fa, ra = a.fuel_flow(1.0, .08)
    fb, rb = b.fuel_flow(2.0, .08)
    assert rb == pytest.approx(ra) and fb == pytest.approx(2 * fa)


def test_block_refuses_what_it_does_not_model():
    b = nf.nonequilibrium_tank_block(_ballistics(flux_mode='total'), T0)
    assert b['status'] == 'not_evaluated' and 'thrust_n' not in b
    tb = _ballistics()
    tb.tank = None
    assert nf.nonequilibrium_tank_block(tb, T0)['status'] == 'not_evaluated'
    b = nf.nonequilibrium_tank_block(_ballistics(P_c=60.), T0)
    assert b['status'] == 'not_evaluated'
