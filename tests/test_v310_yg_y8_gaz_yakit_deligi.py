"""Y8: hidrojen ve metanda yakıt delikleri ceketten çıkan gazın akısıyla boyutlanır.

Eskiden delik alanı tanktaki sıvı yoğunluğuyla hesaplanıyordu; LH2'de 4,5, metanda 2-4 kat küçük çıkıyordu.
Beklentiler ürünün işlevinden değil: boğulmasız ideal gaz bağıntısı, ∫dp/ρ ve ses hızı ile elle kurulur.
"""
import math

import numpy as np
import pytest

from hrma.engines import injector_design as ij

CP = pytest.importorskip('CoolProp.CoolProp')
BAR = 1e5
H2, CH4 = 'ParaHydrogen', 'Methane'


def _h(akiskan, p_bar, t):
    return CP.PropsSI('H', 'P', p_bar * BAR, 'T', t, akiskan)


def _akis(akiskan, p0, t, pc):
    return ij.real_gas_orifice_flow(akiskan, p0 * BAR, _h(akiskan, p0, t), pc * BAR)


@pytest.mark.parametrize('akiskan,p0,pc,t', [(H2, 50, 40, 238), (H2, 100, 20, 200), (CH4, 60, 50, 450),
                                             (CH4, 118, 100, 297), (CH4, 80, 20, 300)])
def test_aki_basinc_integraliyle_ayni(akiskan, p0, pc, t):
    """v²/2 = ∫dp/ρ (izentrop boyunca) ürünün h0 − h yolundan ayrı bir hesaptır."""
    r = _akis(akiskan, p0, t, pc)
    s = CP.PropsSI('S', 'P', p0 * BAR, 'T', t, akiskan)
    p = np.linspace(r['exit_pressure_bar'] * BAR, p0 * BAR, 601)

    def yogunluk(x):
        try:
            return CP.PropsSI('D', 'P', x, 'S', s, akiskan)
        except ValueError:
            return math.nan
    rho = np.array([yogunluk(x) for x in p])
    iyi = np.isfinite(rho)                       # CoolProp kritik basıncın altında birkaç noktada düşer
    ters = np.interp(p, p[iyi], 1.0 / rho[iyi])
    v = math.sqrt(2.0 * float(np.sum(0.5 * (ters[1:] + ters[:-1]) * np.diff(p))))
    assert r['isentropic_velocity_m_s'] == pytest.approx(v, rel=1e-3)
    assert r['mass_flux_kg_m2_s'] == pytest.approx(v / ters[0], rel=1e-3)


@pytest.mark.parametrize('akiskan,p0,t', [(H2, 100, 200), (CH4, 80, 300)])
def test_bogulmada_hiz_ses_hizidir_ve_aki_arka_basinca_bakmaz(akiskan, p0, t):
    a, b = _akis(akiskan, p0, t, 20), _akis(akiskan, p0, t, 5)
    assert a['choked'] and b['choked']
    assert a['mass_flux_kg_m2_s'] == pytest.approx(b['mass_flux_kg_m2_s'], rel=1e-5)
    ses = CP.PropsSI('A', 'P', a['exit_pressure_bar'] * BAR, 'T', a['exit_temperature_K'], akiskan)
    assert a['isentropic_velocity_m_s'] == pytest.approx(ses, rel=2e-3)
    assert not _akis(akiskan, p0, t, 0.9 * p0)['choked']


def test_ideal_gaz_yolu_seyrek_gazda_ortusur():
    assert abs(_akis(H2, 50, 238, 40)['ideal_gas_check']['deviation_rel']) <= 0.03
    assert abs(_akis(CH4, 60, 300, 50)['ideal_gas_check']['deviation_rel']) <= 0.08


def test_coolprop_cozucusunun_dustugu_aralik_atlanmaz():
    """Metan 45,71-45,73 bar'da CoolProp (P, s) çözmez; akı yine düzgün olmalı."""
    h = _h(CH4, 80, 300)
    g = [ij.real_gas_orifice_flow(CH4, 80 * BAR, h, p * BAR)['mass_flux_kg_m2_s']
         for p in np.linspace(45.68, 45.76, 17)]
    assert max(g) / min(g) - 1 < 1e-3


SPEC = dict(motor_type='liquid', injector_type='coax_swirl', mdot_ox=5.0, mdot_fuel=0.9, rho_ox=1141.0, rho_fuel=70.85,
            Pc_bar=40.0, dp_ratio_ox=0.2, dp_ratio_fuel=0.2, T_c_K=3300.0, mw_gas=12.0, fluid_ox='lox', fluid_fuel='lh2')
GAZ = dict(SPEC, fuel_gas={'fluid': H2, 'enthalpy_J_kg': _h(H2, 48, 200)}, face_diameter_mm=170.0)


def _coz(**k):
    from hrma.engines.liquid_rocket_engine import design_liquid_injector_circuit
    return design_liquid_injector_circuit(dict(GAZ, **k), k.pop('cd', None))[0]


@pytest.mark.parametrize('tip', ['coax_swirl', 'impinging_doublet', 'showerhead', 'like_impinging', 'pintle', 'swirl'])
def test_sureklilik_ve_sivi_alanlari(tip):
    d = _coz(injector_type=tip)
    f, g = d['fuel_circuit'], d['fuel_circuit']['gas_state']
    alan = f['n_orifices'] * math.pi / 4 * (f['orifice_d_mm'] * 1e-3) ** 2
    assert f['cd'] * alan * g['mass_flux_kg_m2_s'] == pytest.approx(0.9, rel=1e-3)
    assert g['exit_density_kg_m3'] * alan * f['velocity_m_s'] == pytest.approx(0.9, rel=1e-3)
    m = f['manifold']
    assert g['density_kg_m3'] * math.pi / 4 * (m['d_mm'] * 1e-3) ** 2 * m['velocity_m_s'] == pytest.approx(0.9, rel=1e-3)
    assert d['atomization']['smd_fuel_um'] is None and d['atomization']['smd_fuel_basis']
    assert f['cavitation_number'] is None and f['vapor_pressure_bar'] is None
    if tip in ij.GAS_PAIRED_TYPES:
        assert f['n_orifices'] == d['ox_circuit']['n_orifices'] == d['pattern']['n_elements']
        assert max(f['orifice_d_mm'], d['ox_circuit']['orifice_d_mm']) <= d['orifice_band']['d_max_mm'] + 1e-9


def test_kullanici_akis_katsayisi_gazda_da_uygulanir():
    a, b = _coz(injector_type='showerhead', cd=0.6), _coz(injector_type='showerhead', cd=0.8)
    assert (a['fuel_circuit']['cd'], b['fuel_circuit']['cd']) == (0.6, 0.8)
    assert a['fuel_circuit']['total_area_mm2'] == pytest.approx(b['fuel_circuit']['total_area_mm2'] * 0.8 / 0.6, rel=1e-9)


def test_sivi_yakitin_sayilari_degismez():
    """fuel_gas yoksa devre eski SPI bağıntısıdır."""
    s = {k: v for k, v in GAZ.items() if k not in ('fuel_gas', 'face_diameter_mm')}
    f = ij.design_injector(s)['fuel_circuit']
    assert f['flow_model'] == 'SPI' and 'gas_state' not in f
    elle = 0.9 / (f['cd'] * math.sqrt(2 * 70.85 * 8 * BAR))
    assert f['total_area_mm2'] * 1e-6 == pytest.approx(elle, rel=1e-9)


def test_sigmayan_duzen_once_yeniden_dagitilir_sonra_soylenir():
    genis = _coz(injector_type='impinging_doublet', face_diameter_mm=170.0)
    assert genis['hole_plan_fit']['fits'] is True
    benzer = _coz(injector_type='like_impinging', face_diameter_mm=140.0)
    ilk, n = benzer['hole_plan_fit']['first_plan'], benzer['ox_circuit']['n_orifices']
    assert benzer['hole_plan_fit']['fits'] is True
    assert ilk['ox'] != n == benzer['fuel_circuit']['n_orifices']        # çift sayısı eşitlendi
    az = _coz(injector_type='impinging_doublet', face_diameter_mm=110.0)
    assert az['hole_plan_fit']['fits'] is True                           # daha az, daha büyük delik
    assert az['fuel_circuit']['n_orifices'] < az['hole_plan_fit']['first_plan']['fuel']
    assert 2.5 < az['fuel_circuit']['orifice_d_mm'] <= ij.GAS_POST_D_PREF_MM[1]
    assert az['fuel_circuit']['total_area_mm2'] == pytest.approx(genis['fuel_circuit']['total_area_mm2'], rel=1e-9)
    for tip in ('impinging_doublet', 'like_impinging'):
        assert _coz(injector_type=tip, face_diameter_mm=80.0)['hole_plan_fit']['fits'] is False
    with pytest.raises(ij.ElementPlanInputError) as e:                    # delik alanı yüzden büyük
        _coz(injector_type='impinging_doublet', face_diameter_mm=30.0)
    assert e.value.invalid_fields[0]['reason'] == 'holes_exceed_injector_face'


def test_halka_dizilisi_gercekten_sigar():
    """Sayılan daireler üst üste binmez: her halkada kiriş ≥ adım, halkalar arası ≥ adım."""
    n, r = 0, 50.0 - 4.0
    while r > 0:
        k = 1 if r < 4.0 else int(math.pi / math.asin(4.0 / r) + 1e-9)
        assert k == 1 or 2 * r * math.sin(math.pi / k) >= 8.0 - 1e-6
        n, r = n + k, r - 8.0
    assert ij._ring_packing_capacity(8.0, 50.0) == n


@pytest.mark.parametrize('ham', ['x', {'fluid': 'Water', 'enthalpy_J_kg': 1.0}, {'fluid': H2, 'enthalpy_J_kg': 'a'},
                                 {'fluid': H2, 'enthalpy_J_kg': float('nan')}])
def test_bozuk_gaz_girdisi_adiyla_reddedilir(ham):
    with pytest.raises(ValueError, match='fuel_gas'):
        ij.design_injector(dict(SPEC, fuel_gas=ham))


def _motor_govdesi(**k):
    from hrma.engines.liquid_rocket_engine import LiquidRocketEngine
    m = LiquidRocketEngine.__new__(LiquidRocketEngine)
    m.__dict__.update(dict(fuel_type='methane', P_c=50.0, mdot_fuel_injector=4.0, mdot_fuel=4.0, rho_fuel=422.6,
                           engine_cycle='pressure_fed'), **k)
    return m


def test_ceketi_atlayan_yakit_karisir_turbin_isi_dusulur():
    """Enjektördeki entalpi: debiyle ağırlıklı karışım; genleşmeli çevrimde türbin gücü / yakıt debisi eksilir."""
    h1, h0 = _h(CH4, 70, 450), _h(CH4, 100, 112)
    sogutma = {'coolant_flow_rate': 3.0, 'regen_supercritical': {'summary': {
        'coolant_exit_enthalpy_J_kg': h1, 'coolant_inlet_enthalpy_J_kg': h0}}}
    r = _motor_govdesi()._jacket_fuel_state(sogutma, 10.0)
    assert r['enthalpy_J_kg'] == pytest.approx(0.75 * h1 + 0.25 * h0, rel=1e-12)
    assert r['temperature_K'] == pytest.approx(CP.PropsSI('T', 'P', 60 * BAR, 'H', 0.75 * h1 + 0.25 * h0, CH4), rel=1e-6)
    assert r['phase'] == 'gas'
    tam = dict(sogutma, coolant_flow_rate=4.0)
    g = _motor_govdesi(engine_cycle='expander', _cycle_result={'status': 'converged', 'turbine_power_total_W': 2.0e5})
    assert g._jacket_fuel_state(tam, 10.0)['enthalpy_J_kg'] == pytest.approx(h1 - 5.0e4, rel=1e-12)
    # ceketi yalnız dışarı atılan kol soğutuyorsa enjektöre soğuk yakıt gider
    acik = dict(engine_cycle='expander_bleed', _cycle_result={'bleed': {'mdot_kg_s': 0.4}})
    assert _motor_govdesi(expander_bleed_inputs={'coolant_branch': 'bleed'}, **acik)._jacket_fuel_state(tam, 10.0) is None
    r = _motor_govdesi(expander_bleed_inputs={}, **acik)._jacket_fuel_state(tam, 10.0)
    assert r['enthalpy_J_kg'] == pytest.approx(h1, rel=1e-12)
    # ceket çözülmediyse ya da yakıt kaynaklı akışkan değilse gaz yolu yoktur
    assert _motor_govdesi()._jacket_fuel_state({'regen_supercritical': 'not_modelled'}, 10.0) is None
    assert _motor_govdesi(fuel_type='rp1')._jacket_fuel_state(tam, 10.0) is None


# ---------- bütün motor ----------
MOTOR = dict(oxidizer_type='lox', max_wall_temp=800, max_burn_duration=30, safety_factor=2.5, chamber_material='cucrzr',
             cooling_type='regenerative', injector_type='coaxial', engine_cycle='pressure_fed')
MOTORLAR = {'lh2': dict(MOTOR, fuel_type='lh2', thrust=20000, chamber_pressure=30, mixture_ratio=5.5, feed_pressure=130),
            'metan': dict(MOTOR, fuel_type='methane', thrust=50000, chamber_pressure=50, mixture_ratio=3.3, feed_pressure=160),
            'metan_ikili': dict(MOTOR, fuel_type='methane', thrust=50000, chamber_pressure=50, mixture_ratio=3.3,
                                feed_pressure=160, injector_type='unlike_impinging'),
            'pintle': dict(MOTOR, fuel_type='lh2', thrust=20000, chamber_pressure=30, mixture_ratio=5.5, feed_pressure=130,
                           injector_type='pintle'),
            'rp1_kademeli': dict(MOTOR, fuel_type='rp1', thrust=200000, chamber_pressure=120, mixture_ratio=2.4,
                                 feed_pressure=90, cooling_type='ablative', injector_type='unlike_impinging',
                                 engine_cycle='staged_combustion', preburner_type='ox_rich')}


@pytest.fixture(scope='module')
def al():
    from hrma.app import app
    c, depo = app.test_client(), {}

    def _al(ad):
        if ad not in depo:
            r = c.post('/calculate_liquid', json=MOTORLAR[ad])
            assert r.status_code == 200, r.get_json()
            depo[ad] = r.get_json()
        return depo[ad]
    return _al


@pytest.mark.parametrize('ad,sinir', [('lh2', 0.03), ('metan', 0.08)])
def test_motorda_iki_yol(al, ad, sinir):
    y = al(ad)
    d = y['injection_system']['injector_design_detail']
    f, g, s = d['fuel_circuit'], d['fuel_circuit']['gas_state'], y['cooling_system']['regen_supercritical']['summary']
    # hâl, ceket çıkışının entalpisidir; giriş basıncı P_c + ΔP
    assert g['enthalpy_J_kg'] == pytest.approx(s['coolant_exit_enthalpy_J_kg'], rel=1e-9)
    assert g['pressure_bar'] == pytest.approx(y['chamber_pressure'] + f['delta_p_bar'], rel=1e-9)
    assert abs(g['ideal_gas_check']['deviation_rel']) <= sinir
    assert f['cd'] * f['total_area_mm2'] * 1e-6 * g['mass_flux_kg_m2_s'] == pytest.approx(f['mdot_kg_s'], rel=1e-3)
    e = y['injection_system']
    assert e['main_injection_phase'] == 'gas-liquid' and e['fuel_droplet_diameter'] is None
    assert e['fuel_injection_velocity'] == f['velocity_m_s'] == y['injector_design']['fuel_injection_velocity_m_s']
    # yalnız sıvı oksitleyici buharlaşır: karışma süresi onun hızıyla
    assert e['mixing_residence_time'] == pytest.approx(e['mixing_length_mm'] / e['mixing_velocity_m_s'], rel=1e-9)
    assert e['mixing_velocity_m_s'] < 0.2 * e['fuel_injection_velocity']


def test_sigmayan_duzen_motorda_kirmizi_uyari(al):
    y = al('metan_ikili')
    kod = {w['code']: w for w in y['input_warnings']}
    d = y['injection_system']['injector_design_detail']
    assert d['hole_plan_fit']['fits'] is False
    assert kod['warn.liquid.injector_gas_holes_do_not_fit']['severity'] == 'critical'
    assert 'warn.liquid.injector_gas_holes_do_not_fit' not in {w['code'] for w in al('metan')['input_warnings']}


def test_oksitleyicice_zengin_kademelide_sicak_gaz_gorunur(al):
    """RD-180 düzeni: oksitleyici odaya ~720 K gaz girer; sıvıya göre yazılan delikler onu geçirmez."""
    y = al('rp1_kademeli')
    h, d = y['injection_system']['hot_gas_circuit'], y['injection_system']['injector_design_detail']
    w, = [w for w in y['input_warnings'] if w['code'] == 'warn.liquid.injector_hot_gas_ox_holes']
    assert w['params']['need_mm2'] == round(h['total_area_mm2']) > 3 * w['params']['shown_mm2']
    assert w['params']['shown_mm2'] == round(d['ox_circuit']['total_area_mm2'])
    assert d['fuel_circuit']['flow_model'] == 'SPI'                 # RP-1 delikleri eskisi gibi
    # alan elle: ideal gaz (Anderson Böl. 3), boğulmasız
    on = y['detailed_feed_system']['engine_cycle_solution']['preburners'][0]['gas']
    g, r, x = on['gamma'], 8314.462618 / on['molecular_weight'], y['chamber_pressure'] / h['P0_bar']
    aki = h['P0_bar'] * BAR * math.sqrt(2 * g / ((g - 1) * r * h['T0_K']) * (x ** (2 / g) - x ** ((g + 1) / g)))
    assert h['total_area_mm2'] * 1e-6 == pytest.approx(h['mdot_kg_s'] / (0.85 * aki), rel=1e-6)


def test_pintle_gaz_jetinden_damla_uretmez(al):
    y = al('pintle')
    e = y['injection_system']
    assert e['droplet_diameter'] is None and e['droplet_diameter_basis']
    c = y['combustion_analysis']['stability_analysis']['chug_loop']
    assert 'atomisation_scale_check' not in c                      # gaz jetin damla ölçeği yok


def test_ayri_panel_ayni_delikleri_verir(al):
    from hrma.app import app
    r = al('lh2')['injection_system']['circuit_request']['spec']
    y = app.test_client().post('/api/injector-design', json=r).get_json()['design']
    d = al('lh2')['injection_system']['injector_design_detail']
    for k in ('n_orifices', 'orifice_d_mm', 'velocity_m_s', 'total_area_mm2'):
        assert y['fuel_circuit'][k] == pytest.approx(d['fuel_circuit'][k], rel=1e-9), k


@pytest.mark.parametrize('kip,taraf', [('fuel-rich', 'fuel'), ('ox-rich', 'ox')])
def test_kademeli_cevrimde_sicak_gaz_tarafi_soylenir(kip, taraf):
    """Türbin gazıyla beslenen devrenin sıvıya göre delikleri geçerli diye sunulmaz."""
    from hrma.engines.liquid_rocket_engine import LiquidRocketEngine
    m = LiquidRocketEngine.__new__(LiquidRocketEngine)
    m.design_warnings, m.fuel_type = [], 'methane'
    d = _coz(injector_type='impinging_doublet')
    inj = {'injector_design_detail': d, 'main_injection_phase': 'gas-liquid', 'hot_gas_circuit': {
        'label': kip + ' preburner products (turbine exhaust)', 'T0_K': 876.2, 'total_area_mm2': 3030.6}}
    m._check_jacket_fuel_at_injector({}, inj)
    w, = m.design_warnings
    assert w['code'] == f'warn.liquid.injector_hot_gas_{taraf}_holes' and w['severity'] == 'critical'
    assert w['params'] == {'temp_K': 876, 'need_mm2': 3031,
                           'shown_mm2': round(d[taraf + '_circuit']['total_area_mm2'])}
    assert d['momentum']['ok'] is None


def test_kararlilikta_gecikmeyi_sivi_oksitleyici_belirler():
    """Metan LOX'tan geç kaynar; ama ceketten gaz çıkıyorsa buharlaşacak tek sıvı LOX'tur."""
    from types import SimpleNamespace
    from hrma.api_kararlilik import _correlation
    m = {'fuel_type': 'methane', 'oxidizer_type': 'lox', 'feed_system': {}, 'injection_system': {
        'injector_design_detail': {}}, 'injector_design': {
        'injector_type': 'unlike_impinging', 'fuel_orifice_diameter_mm': 2.5, 'oxidizer_orifice_diameter_mm': 1.7}}
    nozul = SimpleNamespace(entrance_mach=0.2)
    assert _correlation(m, nozul, 50e5, [])['controlling_side'] == 'fuel'
    m['injection_system']['injector_design_detail']['fuel_state_at_injector'] = {'phase': 'gas'}
    assert _correlation(m, nozul, 50e5, [])['controlling_side'] == 'ox'
