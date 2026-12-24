"""N₂O tankı onarımı (3.1.0): iki fazlı çıkış, tabakalaşma, gazlı kuyruk.

Ölçütler: docs/scofield/raw/OH/V310/n2o-onarim/olcutler.md (koddan önce)."""
import math

import numpy as np
import pytest

pytest.importorskip('CoolProp')

from hrma.analysis import nitrous_feed_coupling as nf  # noqa: E402
from hrma.analysis import nitrous_tank_nonequilibrium as nt  # noqa: E402

BUB = nt.EvaporationClosure('bubble', bubble_number_per_m3=9.1e7)
V, D, T0 = 0.0187, 0.212, 293.15


def make(closure=BUB, **kw):
    a = dict(liquid_fill_fraction=.85, inner_diameter_m=D)
    a.update(kw)
    return nt.NonequilibriumN2OTank(V, T0, closure, **a)


def cold(tank, t_end, cda=6e-5, **kw):
    kw.setdefault('rtol', 1e-7)
    return nf.simulate_cold_flow(tank, nf.InjectorFeed(cda), t_end, 1e6, **kw)


def closed(r):
    return max(r['mass_closure'], r['energy_closure'])


# --- B: ağız geometrisi ve kalite ---

def test_quality_laws_have_the_right_ends_and_are_monotone():
    R = np.linspace(0.0, 1.0, 201)
    for dens in ((900., 90.), (780., 160.), (1100., 8.)):
        x = np.array([nt.pull_through_quality(r, *dens) for r in R])
        assert x[0] == 1.0 and x[-1] == 0.0
        assert np.all(np.diff(x) < 0.0) and x.min() >= 0.0
    x = np.array([nt.entrainment_quality(r) for r in R])
    assert x[0] == 0.0 and x[-1] == 1.0 and np.all(np.diff(x) >= 0.0)
    assert nt.pull_through_quality(3.0, 900., 90.) == 0.0
    assert nt.entrainment_quality(3.0) == 1.0


@pytest.mark.parametrize('orientation', ['vertical', 'horizontal'])
def test_level_inverts_volume(orientation):
    o = nt.TankOutlet(orientation)
    for f in (1e-4, .03, .3, .5, .8, .99):
        h = o.level_m(f * V, V, D)
        assert o.pool_volume_m3(h, V, D) == pytest.approx(f * V, rel=1e-9)
    # yatay yüzey alanı dV/dh'nin kendisidir
    h, e = .05, 1e-5
    num = (o.pool_volume_m3(h + e, V, D) - o.pool_volume_m3(h - e, V, D)) / (
        2 * e)
    assert o.surface_area_m2(h, V, D) == pytest.approx(num, rel=1e-6)


def test_deep_pool_is_unchanged_by_the_outlet_model():
    """B2: yüzey gaz emme yüksekliğinin üstündeyken dünkü çözüm."""
    a, b = cold(make(), 4.0), cold(make(outlet=nt.TankOutlet()), 4.0)
    assert b['outflow_quality'][-1] == 0.0
    p, q = (np.interp(np.linspace(0, 4, 41), r['time_s'],
                      r['tank_pressure_pa']) for r in (a, b))
    assert np.max(np.abs(p / q - 1)) < 1e-6


def test_bottom_outlet_runs_two_phase_and_empties():
    r = cold(make(outlet=nt.TankOutlet()), 20.0)
    assert closed(r) <= 1e-9
    x = np.array(r['outflow_quality'])
    assert np.any((x > .05) & (x < .95))           # karışık akış evresi var
    assert r['residual_liquid_fraction'] < .08     # dip çıkışı: az sıvı kalır
    assert r['liquid_mass_kg'][-1] < 1e-3 * r['initial_liquid_kg']


def test_raised_lip_traps_the_liquid_below_it():
    lip = .10
    r = cold(make(outlet=nt.TankOutlet(lip_height_m=lip)), 20.0)
    assert closed(r) <= 1e-9
    i = int(np.searchsorted(r['time_s'], r['liquid_exhausted_s']))
    level = r['residual_liquid_kg'] / r['liquid_density_kg_m3'][i] / (
        math.pi / 4 * D * D)
    assert .6 * lip < level < lip
    assert r['residual_liquid_fraction'] > .12
    # ağız altındaki sıvı artık çıkmaz, yalnız buharlaşır
    assert r['outflow_quality'][-1] == pytest.approx(1.0, abs=1e-6)


@pytest.mark.parametrize('model', ['nhne', 'hem', 'spi'])
def test_two_phase_injector_is_continuous_at_both_ends(model):
    t = make()
    s = t.node_states(t.y0)
    s['phase'] = 'liquid'
    psat = nf._psat_function(t)
    f = nf.InjectorFeed(5e-5, model)
    g = lambda x, p2: f.flow({**s, 'x_out': x}, p2, psat)['mdot']
    for p2 in (1e5, 2e6, 4e6):
        assert g(1e-9, p2) == pytest.approx(g(0.0, p2), rel=1e-4)
        vap = f.flow({**s, 'phase': 'vapour'}, p2, psat)['mdot']
        assert g(1.0, p2) == pytest.approx(vap, rel=1e-9)
        v = [g(x, p2) for x in np.linspace(0, 1, 11)]
        assert np.all(np.diff(v) < 0.0)            # buhar payı debiyi düşürür
    # SPI payı homojen karışım yoğunluğuyla (elle)
    if model == 'spi':
        return
    r = f.flow({**s, 'x_out': .3}, 1e5, psat)
    mix = 1.0 / (.7 / s['rho_l'] + .3 / s['rho_v'])
    assert r['G_spi'] == pytest.approx(math.sqrt(
        2.0 * mix * (s['P'] - r['p_station_pa'])), rel=1e-9)


@pytest.mark.parametrize('kw,exc', [
    (dict(orientation='tilted'), ValueError), (dict(lip_height_m=-1.), ValueError),
    (dict(onset_coefficient=0.), ValueError)])
def test_outlet_rejects_bad_geometry(kw, exc):
    with pytest.raises(exc):
        nt.TankOutlet(**kw)


def test_outlet_and_assumed_residual_exclude_each_other():
    with pytest.raises(ValueError):
        make(outlet=nt.TankOutlet(), residual_liquid_kg=1.0)


# --- T: tabakalaşma ---

def test_zero_stratification_is_yesterdays_solution():
    a, b = cold(make(), 3.0), cold(make(liquid_stratification_k=0.0), 3.0)
    assert np.max(np.abs(np.array(a['tank_pressure_pa'])
                         / np.array(b['tank_pressure_pa']) - 1)) <= 1e-9


def test_stratified_start_keeps_the_surface_saturation_pressure():
    t = make(liquid_stratification_k=6.0)
    s = t.node_states(t.y0)
    assert s['P'] == pytest.approx(t.eos.saturation_at_T(T0)['p'], rel=1e-6)
    assert s['T_l'] == pytest.approx(T0 - 3.0, abs=1e-6)
    assert s['T_out'] == pytest.approx(T0 - 6.0, abs=1e-6)
    assert t.m_l0 > make().m_l0                    # soğuk sıvı daha yoğun
    a, b = cold(t, 6.0), cold(make(), 6.0)
    assert closed(a) <= 1e-9
    # yalnız doymanın üstündeki katmanlar kaynar: buhar üretimi azalır,
    # basınç tam karışmış havuzdan ölçülür biçimde aşağıda seyreder
    p, q = (np.interp(3.0, r['time_s'], r['tank_pressure_pa'])
            for r in (a, b))
    assert p < q - 1e5


@pytest.mark.parametrize('Ts', [288.0, 290.5, 292.0, 294.9])
def test_only_the_superheated_layers_boil(Ts):
    """Etkin kızgınlık, doğrusal profilin artı kısmının havuz ortalaması."""
    s = {'half_span_k': 3.0, 'T_l': 292.0}
    T = np.linspace(289.0, 295.0, 200001)
    pool, top = nt.NonequilibriumN2OTank._superheat(s, Ts)
    assert pool == pytest.approx(np.mean(np.maximum(T - Ts, 0.0)), rel=1e-3)
    assert top == pytest.approx(295.0 - Ts)


# --- G: basınçlandırma gazlı kuyruk ---

def test_pressurant_tail_tends_to_the_pure_tail():
    c = nt.EvaporationClosure.equilibrium(1e-3)
    a = cold(make(c, liquid_fill_fraction=.3), 9.0)
    b = cold(make(c, liquid_fill_fraction=.3,
                  pressurant={'fluid': 'Nitrogen', 'mass_kg': 2e-5}), 9.0)
    assert a['liquid_exhausted_s'] < 5.0
    t = np.linspace(a['liquid_exhausted_s'] + .2, 8.5, 20)
    p, q = (np.interp(t, r['time_s'], r['tank_pressure_pa']) for r in (a, b))
    assert np.max(np.abs(p / q - 1)) <= 1e-3
    assert closed(b) <= 1e-9


@pytest.mark.parametrize('fluid', ['Nitrogen', 'Helium'])
def test_pressurant_leaves_with_the_vapour(fluid):
    t = make(liquid_fill_fraction=.4,
             pressurant={'fluid': fluid, 'pressure_pa': 62e5})
    m_gas = t.m_gas
    r = cold(t, 14.0)
    assert closed(r) <= 1e-9
    assert r['time_s'][-1] > r['liquid_exhausted_s'] + 1.0
    assert r['delivered_mass_kg'] + r['residual_mass_kg'] == pytest.approx(
        t.m0 + m_gas, rel=1e-9)
    p = np.array(r['tank_pressure_pa'])
    assert np.all(np.diff(p[-50:]) < 0.0)


# --- E: danışma bloğu ---

def _ballistics(**e):
    from types import SimpleNamespace as NS
    from hrma.analysis.tank_blowdown import N2OTankBlowdown
    motor = dict(flux_mode='ox', At=7.062e-4, a=6.399e-5, n=.554, rho_f=920.,
                 L_grain=.66276, D_port_initial=.0797965, D_ch=.12,
                 V_c_actual=5.05e-3, V_c=1e-3, R=322.9, T_c=3279., P_a=1.01325,
                 P_c=30., m_ox=12.5, mdot_ox=1.25, port_count=1,
                 _instantaneous_performance=lambda of: (1423., 200.))
    motor.update(e)
    return NS(tank=N2OTankBlowdown.from_oxidizer_mass(12.5, T0, .85),
              e=NS(**motor), erosion=None, _cd_nozzle=.98,
              _thrust_coefficient=lambda p: 1.4)


@pytest.fixture(scope='module')
def block():
    return nf.nonequilibrium_tank_block(_ballistics(), T0)


def test_block_reports_the_decided_fields(block):
    import json
    json.dumps(block)
    assert block['status'] == 'ok' and block['role'] == 'advisory'
    # karar (22 Ara): bant ölçülen en küçük ve en büyük kalan sıvı oranıdır
    band = block['residual_liquid_band']
    assert [b['residual_liquid_fraction'] for b in band] == [.076, .213]
    I = [block['total_impulse_n_s']] + [b['total_impulse_n_s'] for b in band]
    assert I[0] > I[1] > I[2]
    assert block['total_impulse_min_n_s'] == I[2]
    assert band[1]['impulse_change_fraction'] == pytest.approx(I[2] / I[0] - 1)
    # ilk 3 s: seriden bağımsız yamuk toplamı
    t, F = np.array(block['time_s']), np.array(block['thrust_n'])
    m = t <= 3.0
    own = float(np.sum(.5 * (F[m][1:] + F[m][:-1]) * np.diff(t[m])))
    assert block['early_impulse_n_s'] == pytest.approx(own, rel=.02)
    assert 0.02 < block['early_impulse_loss_fraction'] < 0.15
    assert block['early_impulse_loss_fraction'] == pytest.approx(
        1.0 - block['early_impulse_n_s']
        / block['early_impulse_equilibrium_n_s'], rel=1e-12)
    assert block['residual_liquid_status'] == 'predicted'
    assert 0.0 < block['residual_liquid_fraction'] < .08


def test_block_tolerance_is_fine_enough(block, monkeypatch):
    sim = nf.simulate_motor
    monkeypatch.setattr(nf, 'simulate_motor', lambda *a, **k: sim(
        *a, **{**k, 'rtol': 1e-7}))
    b = nf.nonequilibrium_tank_block(_ballistics(), T0, comparison=False)
    assert b['comparison_status'] == 'not_requested'
    for k in ('total_impulse_n_s', 'pressure_dip_bar', 'liquid_exhausted_s'):
        assert block[k] == pytest.approx(b[k], rel=1e-3)


def test_raised_outlet_lowers_the_delivered_impulse(block):
    b = nf.nonequilibrium_tank_block(_ballistics(), T0, outlet_height_m=.10,
                                     comparison=False)
    assert b['residual_liquid_fraction'] > block['residual_liquid_fraction']
    assert b['total_impulse_n_s'] < block['total_impulse_n_s']


def test_short_burn_leaves_the_early_window_blank():
    b = nf.nonequilibrium_tank_block(_ballistics(D_ch=.082), T0)
    assert b['end_event'] == 'fuel_web_burnout' and b['time_s'][-1] < 3.0
    assert b['early_impulse_loss_fraction'] is None
    assert b['early_impulse_status'] == 'not_evaluated'


def test_lazy_curve_solves_only_visited_nodes():
    calls = []
    c = nf._LazyCurve(lambda x: calls.append(x) or 1600.0 - 8.0 * (x - 7) ** 2)
    assert c(6.1) == pytest.approx(1600.0 - 8.0 * .81, rel=2e-4)
    assert sorted(calls) == [6.0, 6.25] and c(6.2) and len(calls) == 2
    assert c(1e9) == c(50.0)


def test_wall_scaled_bubble_number():
    assert nf.bubble_number_per_m3(.19, 'wall') == pytest.approx(
        nf.bubble_number_per_m3(.19))
    assert nf.bubble_number_per_m3(.095, 'wall') == pytest.approx(
        2 * nf.BUBBLE_NUMBER_CALIBRATED_PER_M3)
    with pytest.raises(ValueError):
        nf.bubble_number_per_m3(.1, 'area')


# --- Tam dolma (güvenlik kararı, 22 Ara 2026) ---

def test_liquid_full_temperature_matches_the_decided_example():
    """20 °C'de %85 dolu tank ~29,8 °C'de tamamen sıvıyla dolar."""
    from hrma.analysis.tank_blowdown import (N2OSaturation,
                                             liquid_full_temperature)
    T = liquid_full_temperature(.85, 293.15)
    assert T == pytest.approx(302.9, abs=.1)
    s = N2OSaturation()
    mean = .85 * s.rho_l(293.15) + .15 * s.rho_v(293.15)
    assert s.rho_l(T) == pytest.approx(mean, rel=1e-6)
    assert liquid_full_temperature(.3, 293.15) is None   # sıvı biter, dolmaz
    v = [liquid_full_temperature(f, 293.15) for f in (.6, .7, .8, .9, .97)]
    assert all(a > b for a, b in zip(v, v[1:]))


def test_liquid_full_block_warns_and_gives_the_safe_fill():
    from hrma.analysis.tank_blowdown import tank_liquid_full_block as B
    b = B(.85, 293.15)
    assert b['status'] == 'ok' and b['temperature_margin_k'] is None
    assert b['max_tank_temperature_status'] == 'not_given'
    assert b['warnings'][0]['code'] == 'n2o_tank.liquid_full_unchecked'
    b = B(.85, 293.15, 305.0)
    assert b['temperature_margin_k'] < 0.0
    assert b['warnings'][0]['severity'] == 'critical'
    # sıkıştırılmış sıvı: basınç o sıcaklığın doyma basıncının üstünde
    assert b['pressure_at_max_temperature_bar'] > 66.0
    f = b['max_safe_fill_fraction']
    assert .7 < f < .85
    assert B(f - 1e-4, 293.15, 305.0)['warnings'] == []
    assert B(.85, 293.15, 280.0)['status'] == 'rejected'


# --- Yayımlanmış deneyler (ölçütler sonuçtan önce; bkz. olcutler.md) -------

#: Ağız dudağı [m]: yalnız deney 2'nin kuyruk kütlesine oturtuldu.
LIP_FROM_ZK2 = .14
#: Ölçülen toplam kütle [t s, m kg], sıvı bitişinden sonra (Şek. 6 ve
#: Borgdorff 2017 Şek. 2.2–2.3; deney_verisi.json'dan seyreltildi).
TAIL_MASS = {
    'ZK1': [(5.417, 2.666), (6.003, 2.076), (6.588, 1.5183), (7.185, 1.2265),
            (7.826, .944), (8.408, .6816), (9.135, .4813), (9.97, .2617),
            (10.945, .24)],
    'ZK2': [(8.398, 5.0511), (8.997, 4.7386), (9.595, 4.426),
            (10.198, 4.1476), (10.792, 3.8863), (11.499, 3.5737)],
    'ZK3': [(8.401, 4.2419), (8.997, 3.972), (9.603, 3.7353),
            (10.201, 3.4938), (10.799, 3.2997), (11.401, 3.0677),
            (12.399, 2.793)]}
SURF = nt.EvaporationClosure('surface',
                             enhancement=nf.SURFACE_ENHANCEMENT_CALIBRATED)
#: C_dA [m²]: ölçülen sıvı debisinden (ZM: sıvı bitiş anından) dondurulmuş.
CDA = {('ZK1', 'dip'): 1.076e-4, ('ZK2', 'lip'): 5.017e-5,
       ('ZK3', 'lip'): 4.926e-5, ('ZM', 'surface'): 5.217e-7}


@pytest.fixture(scope='module')
def published():
    # aynı gömülü deney tablosu (dünkü doğrulama dosyası) tek kaynaktır
    import importlib.util
    import pathlib
    p = pathlib.Path(__file__).with_name('test_v31_n2o_tank_dogrulama.py')
    spec = importlib.util.spec_from_file_location('_n2o_published', p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    data, d_zk = mod.DATA, mod.D_ZK
    memo = {}

    def run(name, kind):
        if (name, kind) not in memo:
            d = data[name]
            fill = ({'total_mass_kg': d['m0']} if 'm0' in d
                    else {'liquid_fill_fraction': d['fill']})
            t = nt.NonequilibriumN2OTank(
                d['V'], d['T0'], SURF if kind == 'surface' else BUB,
                inner_diameter_m=d.get('D', d_zk), outlet=nt.TankOutlet(
                    lip_height_m=LIP_FROM_ZK2 if kind == 'lip' else 0.0),
                **fill)
            bp = ((lambda x: 1e5 * float(np.interp(x, d['t'], d['bp'])))
                  if 'bp' in d else 101325.0)
            r = nf.simulate_cold_flow(t, nf.InjectorFeed(CDA[name, kind]),
                                      d['t'][-1] + .6, bp, rtol=1e-6)
            memo[name, kind] = d, r
        return memo[name, kind]
    return run


def tail_mass_error(name, r):
    t, m = np.array(TAIL_MASS[name]).T
    return float(np.mean(abs(np.interp(t, r['time_s'], np.array(
        r['liquid_mass_kg']) + r['vapour_mass_kg']) - m)))


def tail_pressure_ratio(d, r):
    """D5: kuyruk, eğri ölçülen bitiş anına kaydırılarak."""
    end = r['liquid_exhausted_s']
    t = np.arange(d['tb'] + .1, d['t'][-1], .1)
    q = np.interp(t - d['tb'] + end, r['time_s'],
                  np.array(r['tank_pressure_pa']) / 1e5)
    return float(np.mean(abs(q - np.interp(t, d['t'], d['p'])))
                 / np.interp(d['tb'], d['t'], d['p']))


@pytest.mark.parametrize('name,kind', [('ZK1', 'dip'), ('ZK2', 'lip'),
                                       ('ZK3', 'lip')])
def test_outlet_model_closes_exhaustion_and_tail(published, name, kind):
    """D4 (±%10) ve D5 (≤ 0,15): dün ZK2 ve ZK3'te tutmuyordu."""
    d, r = published(name, kind)
    assert r['liquid_exhausted_s'] == pytest.approx(d['tb'], rel=.10)
    assert tail_pressure_ratio(d, r) <= .15
    assert closed(r) <= 1e-9


@pytest.mark.parametrize('name,kind', [
    ('ZK1', 'dip'), ('ZK2', 'lip'), pytest.param(
        'ZK3', 'lip', marks=pytest.mark.xfail(strict=True, reason=(
            'B6: deney 2\'den gelen ağız yüksekliği deney 3\'te kalan sıvıyı '
            '%25 fazla veriyor (kuyruk kütlesi hatası 0,40 kg)')))])
def test_tail_mass(published, name, kind):
    """B4 / B6: sıvı bitişinden sonraki kütle ≤ 0,30 kg."""
    assert tail_mass_error(name, published(name, kind)[1]) <= .30


def test_first_test_tank_ends_dry(published):
    """B5: dipten çıkışta tank sonunda yalnız buhar tutar (0,24 kg)."""
    r = published('ZK1', 'dip')[1]
    m = np.interp(10.945, r['time_s'], np.array(r['liquid_mass_kg'])
                  + r['vapour_mass_kg'])
    assert m == pytest.approx(.24, abs=.10)


def test_surface_closure_meets_the_blind_dip_of_the_small_tank(published):
    """D3, 25 mm çaplı tank: kabarcık kapanışında +%74, yüzeyde +%29."""
    d, r = published('ZM', 'surface')
    dip = nt.pressure_dip(r['time_s'], r['tank_pressure_pa'])['depth_pa'] / 1e5
    measured = d['p'][0] - min(p for t, p in zip(d['t'], d['p']) if t <= 2.0)
    assert dip == pytest.approx(measured, rel=.30)


def test_pressurant_leaves_while_liquid_is_still_trapped():
    """Sıvı tankta kalırken buhar çıkışı gazı da taşır (kütle kapanır)."""
    t = make(liquid_fill_fraction=.4, residual_liquid_kg=1.5,
             pressurant={'fluid': 'Nitrogen', 'pressure_pa': 62e5})
    r = cold(t, 6.0)
    assert r['liquid_exhausted_s'] < 4.0 and r['liquid_mass_kg'][-1] > .5
    assert closed(r) <= 1e-9


def test_small_tank_closes_with_the_short_orifice_law():
    """Zimmerman tankı: vana ağzında tek faz (SPI) debisi, yüzey kapanışı.

    NHNE ile D1 0,50 MPa, D5 0,29 idi; SPI ile D1, D3, D5 tutar. Kök neden
    teşhisidir (veri önceden görülmüştü), kör sınav sayılmaz."""
    import importlib.util
    import pathlib
    p = pathlib.Path(__file__).with_name('test_v31_n2o_tank_dogrulama.py')
    spec = importlib.util.spec_from_file_location('_n2o_published', p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    d = mod.DATA['ZM']
    t = nt.NonequilibriumN2OTank(d['V'], d['T0'], SURF, outlet=nt.TankOutlet(),
                                 inner_diameter_m=d['D'],
                                 liquid_fill_fraction=d['fill'])
    r = nf.simulate_cold_flow(t, nf.InjectorFeed(2.061e-7, 'spi'), 25.1,
                              rtol=1e-6)
    g = np.arange(0.0, 25.0, .1)
    mae = np.mean(abs(np.interp(g, r['time_s'], np.array(
        r['tank_pressure_pa']) / 1e6) - np.interp(g, d['t'], d['p']) / 10))
    assert mae <= .207
    assert tail_pressure_ratio(d, r) <= .15
    dip = nt.pressure_dip(r['time_s'], r['tank_pressure_pa'])['depth_pa'] / 1e5
    assert dip == pytest.approx(mod.measured_dip('ZM'), rel=.30)


def test_two_phase_outlet_with_pressurant_closes_and_empties():
    t = make(liquid_fill_fraction=.4, outlet=nt.TankOutlet(),
             pressurant={'fluid': 'Nitrogen', 'pressure_pa': 62e5})
    m_gas = t.m_gas
    r = cold(t, 9.0)
    assert closed(r) <= 1e-9
    x = np.array(r['outflow_quality'])
    assert np.any((x > .05) & (x < .95))
    assert r['liquid_mass_kg'][-1] < .02 * r['initial_liquid_kg']
    assert r['delivered_mass_kg'] + r['residual_mass_kg'] == pytest.approx(
        t.m0 + m_gas, rel=1e-9)


def test_separated_outlet_flow_has_single_phase_ends():
    t = make(liquid_fill_fraction=.4, outlet=nt.TankOutlet(),
             pressurant={'fluid': 'Nitrogen', 'pressure_pa': 62e5})
    psat, f = nf._psat_function(t), nf.InjectorFeed(5e-5)
    y = t.y0.copy()

    def md(x):
        y[nt._XOUT] = x
        return f.flow(t._phase_state(y, 'liquid'), 1e6, psat)['mdot']
    y[nt._XOUT] = 0.0
    gas = f.flow(t._phase_state(y, 'vapour'), 1e6, psat)['mdot']
    assert md(1e-9) == pytest.approx(md(0.0), rel=1e-6)
    # boğulma araması önceki çağrıdan başlar: ~1e-8 iz bırakır
    assert md(1.0) == pytest.approx(gas, rel=1e-6)
    v = [md(x) for x in np.linspace(0, 1, 9)]
    assert np.all(np.diff(v) < 0.0)
