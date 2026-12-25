"""V310/T3: film debisi pompa, hat ve kendi deliklerinden geçer; yayımlanan her motor Isp'si onu öder.

Bulgu (H3/4): %8 filmde yakıt pompası, hattı ve besleme kartı %8 eksikti; verim bölümü 298,1 s derken kart
290,5 s diyordu. Beklentiler elle: P = ṁ·Δp/(ρ·η), ṁ = Cd·A·√(2ρΔp), F = ṁ·Isp·g0.
"""
import math

import pytest

G0 = 9.80665
S = dict(motor_name='T', fuel_type='rp1', oxidizer_type='lox', thrust=10000, chamber_pressure=50, mixture_ratio=2.3,
         nozzle_expansion_ratio=8, burn_time=10, max_burn_duration=60, feed_pressure=75, combustion_efficiency=97,
         contraction_ratio=4, characteristic_length=1.1, safety_factor=2.5, injector_type='impinging',
         engine_cycle='pressure_fed', cooling_type='film_cooling', chamber_material='inconel_718')
MOTOR = {'film': dict(S, film_cooling_percent=8),
         'filmsiz': dict(S, cooling_type='radiative'),
         'gg': dict(S, film_cooling_percent=8, thrust=50000, engine_cycle='gas_generator'),
         'gg_filmsiz': dict(S, cooling_type='radiative', thrust=50000, engine_cycle='gas_generator')}


@pytest.fixture(scope='module')
def al():
    from hrma.app import app
    c, depo = app.test_client(), {}

    def _al(ad):
        if ad not in depo:
            depo[ad] = c.post('/calculate_liquid', json=MOTOR[ad]).get_json()
        return depo[ad]
    return _al


def _yakit_pompasi(y):
    c = y['detailed_feed_system']['engine_cycle_solution']
    return c, next(p for m in c['shafts'] for p in m['pumps'] if p['propellant'] == 'fuel')


@pytest.mark.parametrize('ad', ['film', 'gg'])
def test_besleme_debisi_itki_kimligini_kapatir(al, ad):
    y = al(ad)
    m = y['feed_system']['mass_flow_rates']
    assert m['total'] == pytest.approx(y['thrust'] / (G0 * y['isp_sea_level']), rel=1e-6)
    assert m['fuel'] == pytest.approx(y['fuel_flow'], rel=1e-9)
    # %8, TOPLAM yakıtın payıdır.
    assert m['fuel_film_and_dump'] == pytest.approx(0.08 * m['fuel'], rel=1e-9)
    assert y['feed_system']['pressure_drops']['fuel_line']['total_mass_flow_kg_s'] == pytest.approx(m['fuel'], rel=1e-9)


def test_pompa_gucu_elle_ve_turbin_dengesi(al):
    y = al('gg')
    c, p = _yakit_pompasi(y)
    assert p['mdot_kg_s'] == pytest.approx(y['fuel_flow'], rel=1e-6)          # kartın yakıtı pompadan geçer
    assert p['coolant_branch_kg_s'] == pytest.approx(0.08 * y['fuel_flow'], rel=1e-6)
    guc = p['mdot_kg_s'] * p['dp_bar'] * 1e5 / (y['fuel_density'] * p['efficiency'])
    assert p['power_W'] == pytest.approx(guc, rel=1e-6)
    toplam = sum(q['power_W'] for m in c['shafts'] for q in m['pumps'])
    assert c['turbine_power_total_W'] == pytest.approx(toplam, rel=1e-6)
    tp = y['detailed_feed_system']['turbopump_analysis']['fuel_pump']
    assert tp['design_flow_rate'] == pytest.approx(y['fuel_flow'], rel=1e-6)
    # Aynı motorun filmsiz hâline göre türbin daha çok gaz harcar.
    _c0, p0 = _yakit_pompasi(al('gg_filmsiz'))
    assert p['power_W'] / p0['power_W'] == pytest.approx(p['mdot_kg_s'] / p0['mdot_kg_s'], rel=0.03)
    assert c['turbine_mdot_total_kg_s'] > _c0['turbine_mdot_total_kg_s']


def test_on_yakici_kademesi_filme_yuklenmez():
    """Oksitleyicice zengin kademeli: film ANA kademeden ayrılır, ön yakıcı kademesinden geçmez."""
    from hrma.engines.cycle_power_balance import solve_cycle
    from hrma.engines.liquid_rocket_engine import LiquidRocketEngine
    rho, eta, film = 810.0, 0.75, 1.9

    def coz(*a, **k):
        return solve_cycle('staged_combustion', *a, **k)
    k = dict(rho_ox=1141.0, rho_fuel=rho, eta_pump_ox=eta, eta_pump_fuel=eta, preburner_mode='ox_rich',
             isp_main_s=300.0)
    c = LiquidRocketEngine._with_coolant_branch(coz, film)(100.0, 71.3, 2.3, 'rp1', 'lox', **k)
    assert c.converged
    p = next(q for q in c.shafts[0]['pumps'] if q['propellant'] == 'fuel')
    m = 71.3 / 3.3
    b = c.pump_stage_split['fuel']
    elle = ((m + film) * (b['main_stage_discharge_bar'] - p['inlet_pressure_bar'])
            + b['boost_stage_mdot_kg_s'] * (b['boost_stage_discharge_bar'] - b['main_stage_discharge_bar'])
            ) * 1e5 / (rho * eta)
    assert p['power_W'] == pytest.approx(elle, rel=1e-9)
    assert (p['mdot_kg_s'], p['efficiency']) == (pytest.approx(m + film), eta)
    assert b['main_stage_mdot_kg_s'] == pytest.approx(m + film)


def test_film_delikleri_elle(al):
    y = al('film')
    e = y['injection_system']
    d = e['film_holes']
    alan = d['count'] * math.pi / 4 * (d['diameter_mm'] / 1e3) ** 2
    debi = d['discharge_coefficient'] * alan * math.sqrt(2 * y['fuel_density'] * d['pressure_drop_bar'] * 1e5)
    assert debi == pytest.approx(0.08 * y['fuel_flow'], rel=1e-6)
    assert d['diameter_mm'] >= 0.015 * 25.4 - 1e-9                            # SP-8124 s. 88
    assert d['pitch_mm'] * d['count'] == pytest.approx(math.pi * y['cooling_system']['chamber_diameter'], rel=1e-9)
    assert d['pitch_ok'] is (d['pitch_mm'] <= 0.3 * 25.4 + 1e-9)
    # Ana delikler yalnız çekirdek yakıtı geçirir: filmsiz motorla aynı.
    e0 = al('filmsiz')['injection_system']
    assert (e['fuel_orifice_count'], e['fuel_orifice_diameter']) == (e0['fuel_orifice_count'], e0['fuel_orifice_diameter'])
    assert 'film_holes' not in e0


@pytest.mark.parametrize('ad', ['film', 'gg'])
def test_her_teslim_isp_kartla_ayni(al, ad):
    y = al(ad)
    v, d = y['isp_vacuum'], y['isp_sea_level']
    c, m, e = y['detailed_feed_system']['engine_cycle_solution'], y['cycle_isp_accounting'], y['efficiency_breakdown']
    tam = next(p for p in y['throttle_map']['points'] if p['throttle_fraction'] == 1.0)
    for ad_, deger, kart in (('verim', e['actual_isp'], v), ('kısma', tam['isp_vacuum'], v),
                             ('çevrim V', c['isp_engine_vac_s'], v), ('çevrim D', c['isp_engine_sl_s'], d),
                             ('muhasebe V', m['headline_isp_vac_s'], v), ('muhasebe D', m['headline_isp_sl_s'], d)):
        assert deger == pytest.approx(kart, rel=1e-4), ad_
    if tam['isp_sea_level'] is not None:
        assert tam['isp_sea_level'] == pytest.approx(d, rel=1e-3)
    cekirdek = y['cooling_system']['film_cooling']['performance']['isp_core_vacuum_s']
    assert e['actual_isp_core'] == pytest.approx(cekirdek) and cekirdek > 1.02 * v
    assert e['delivered_vs_theoretical_pct'] == pytest.approx(100 * v / e['theoretical_isp'], rel=1e-6)


def test_filmsiz_motorda_iz_yok(al):
    y = al('gg_filmsiz')
    assert set(y['feed_system']['mass_flow_rates']) == {'oxidizer', 'fuel', 'total'}
    assert 'actual_isp_core' not in y['efficiency_breakdown']
    assert 'coolant_branch_kg_s' not in _yakit_pompasi(y)[1]


def test_eksik_debi_uyarisi_kalkti(al):
    for ad in ('film', 'gg'):
        assert 'warn.liquid.film_flow_not_in_pumps' not in {w['code'] for w in al(ad)['input_warnings']}


def test_delik_araligi_uyarisi(al):
    """10 kN'da delikler SP-8124'ün 0,3 inçlik aralığından seyrek düşer; bu söylenir."""
    y = al('film')
    d = y['injection_system']['film_holes']
    u = {w['code']: w['params'] for w in y['input_warnings']}['warn.liquid.film_hole_pitch']
    assert d['pitch_ok'] is False and u['n'] == d['count']
    assert u['pitch_mm'] == round(d['pitch_mm'], 1) > u['limit_mm'] == 7.6


def test_nozul_isisi_eksi_yazilmaz(al):
    """Filmin gazdan sıcak olduğu yerde ısı gaza döner; yük yalnız gazdan gelen ısıdır, dönen ayrı yazılır."""
    from hrma.app import app
    y = app.test_client().post('/calculate_liquid', json=dict(
        S, film_cooling_percent=8, fuel_type='methane', mixture_ratio=3.3, thrust=1854, chamber_pressure=31.07,
        feed_pressure=46.61, nozzle_expansion_ratio=8.65, chamber_material='cucrzr')).get_json()
    c = y['cooling_system']
    assert c['nozzle_heat_load'] > 0.0
    assert c['nozzle_heat_returned_to_gas'] > c['nozzle_heat_load']           # eski alan bu motorda eksiydi
    assert c['total_heat_load'] == pytest.approx(c['chamber_heat_load'] + c['nozzle_heat_load'], rel=1e-12)


def test_basinc_beslemelide_pompa_payi_yok(al):
    m = al('film')['detailed_feed_system']['performance_margins']
    assert m['npsh_margin'] is None and 'NPSH' not in m['flow_margin_basis']
    assert al('gg')['detailed_feed_system']['performance_margins']['npsh_margin'] is not None


def test_metan_filmi_erime_egrisinin_ustunden_baslar():
    """40-46 bar'da üçlü nokta + 1 K katıdır; motor o yüzden ham CoolProp cümlesiyle 400 alıyordu."""
    CP = pytest.importorskip('CoolProp.CoolProp')
    from hrma.analysis.regen_cooling import film_enthalpy_table
    uclu = CP.PropsSI('Ttriple', 'Methane')
    for bar in (10.0, 30.0, 39.0, 100.0):             # eskiden de hesaplanan basınçlar: tablo başlangıcı aynı
        assert film_enthalpy_table('Methane', bar * 1e5, 4000.0)[0][0][0] == uclu + 1.0
    for ad, bar in (('Methane', 40.0), ('Methane', 45.0), ('Methanol', 61.0)):
        (t, h), _k, _s, _e = film_enthalpy_table(ad, bar * 1e5, 4000.0)
        erime = CP.AbstractState('HEOS', ad).melting_line(CP.iT, CP.iP, bar * 1e5)
        assert t[0] == pytest.approx(erime + 0.5, abs=1e-9)
        t0 = CP.PropsSI('T', 'P', 101325.0, 'Q', 0, ad)                      # film girişi: kaynama noktası
        for t1 in (450.0, 600.0):
            elle = (CP.PropsSI('H', 'T', t1, 'P', bar * 1e5, ad) - CP.PropsSI('H', 'T', t0, 'P', bar * 1e5, ad))
            tablo = float(h[(abs(t - t1)).argmin()])                          # en yakın düğüm
            assert tablo - h[(abs(t - t0)).argmin()] == pytest.approx(elle, rel=0.02)


@pytest.mark.parametrize('bar', [30, 40, 45, 100])
def test_metan_filmli_motor_her_basincta_hesaplanir(bar):
    pytest.importorskip('CoolProp')
    from hrma.app import app
    r = app.test_client().post('/calculate_liquid', json=dict(
        S, film_cooling_percent=8, fuel_type='methane', mixture_ratio=3.2, thrust=5000, chamber_pressure=bar,
        feed_pressure=1.5 * bar))
    assert r.status_code == 200, r.get_json()
    c = r.get_json()['cooling_system']
    assert c['total_heat_load'] > 0.0
