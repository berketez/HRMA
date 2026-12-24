"""Yanma kararsızlığı ve geçici rejim uçları (B18).

Ölçütler: docs/scofield/raw/OH/V310/bagla-kararsizlik/OLCUT.md (K2–K9, K11).
Sayılar modülün DOĞRUDAN çağrısıyla kıyaslanır; motor yanıtı ürünün kendi
hesap uçlarından gelir.
"""
import json
import math
import re
import time
from pathlib import Path

import numpy as np
import pytest

from hrma import api_kararlilik as ak
from hrma.analysis import engine_restart as er
from hrma.analysis import engine_transient as et
from hrma.analysis import throttling as th
from hrma.stability import n_tau

KOK = Path(__file__).resolve().parents[1]
UC = ak.PREFIX
HESAP = {'hybrid': '/calculate', 'solid': '/calculate_solid',
         'liquid': '/calculate_liquid'}
BASLATMA = dict(
    line_length_m=1.0, line_wall_mm=1.5, burn_time_s=.002,
    ignition_delay_s=.001, oxidizer_dome_volume_m3=1e-4,
    fuel_dome_volume_m3=1e-4, oxidizer_valve_start_s=0.0,
    fuel_valve_start_s=0.0, valve_opening_s=.05, valve_closing_s=.05,
    duration_s=.12)
POMPA = dict(
    rotor_inertia_kg_m2=.01, shutoff_power_fraction=.4,
    shutoff_head_ratio=1.25, starter_flow_ratio=.6, starter_duration_s=.5,
    generator_valve_start_s=.3, generator_valve_end_s=.5,
    generator_injector_fraction=.13)
ISI = dict(
    hot_mass_kg=11., hot_specific_heat_j_kg_k=400., hot_temperature_k=600.,
    node_mass_kg=9., node_specific_heat_j_kg_k=400., node_temperature_k=105.,
    conductance_w_k=1.5, node_loss_w_k=.3, coast_s=1800.)


@pytest.fixture(scope='module')
def istemci():
    from hrma.app import app
    return app.test_client()


@pytest.fixture(scope='module')
def motorlar(istemci):
    cikti = {}
    for tur, yol in HESAP.items():
        govde = json.loads((KOK / f'tests/ui/veri/govde_{tur}.json')
                           .read_text(encoding='utf-8'))
        r = istemci.post(yol, json=govde)
        assert r.status_code == 200
        cikti[tur] = r.get_json()
    return cikti


def _govde(analiz, tur, motorlar, **girdi):
    return {'analysis': analiz, 'motor_type': tur, 'results': motorlar[tur],
            'inputs': girdi}


def _hesapla(govde, **k):
    return ak.compute(*ak.parse(govde), **k)


# ------------------------------------------------------------ K6: girdi kapısı
@pytest.mark.parametrize('degis,http,kod', [
    ({'analysis': 'x'}, 400, 'unknown_analysis'),
    ({'motor_type': 'x'}, 400, 'unknown_motor_type'),
    ({'results': None}, 400, 'invalid_request_body'),
    ({'inputs': [1]}, 400, 'invalid_request_body'),
    ({'inputs': {'yok': 1}}, 400, 'unknown_inputs'),
    ({'inputs': {'line_length_m': 'x'}}, 400, 'invalid_input'),
    ({'inputs': {'line_length_m': True}}, 400, 'invalid_input'),
    ({'inputs': {'line_length_m': -1}}, 400, 'invalid_input'),
    ({'inputs': {'line_length_m': 0}}, 400, 'invalid_input'),
    ({'inputs': {'line_length_m': 1e400}}, 400, 'invalid_input'),
    ({'inputs': {}}, 422, 'missing_inputs'),
    ({'inputs': {**BASLATMA, **POMPA, 'duration_s': 60.}}, 422,
     'out_of_range'),
    ({'inputs': {**BASLATMA, **POMPA, 'generator_valve_end_s': .1}}, 422,
     'out_of_range'),
    ({'motor_type': 'solid', 'analysis': 'throttle'}, 422,
     'motor_class_not_covered'),
    ({'motor_type': 'solid', 'analysis': 'restart'}, 422,
     'motor_class_not_covered'),
    ({'motor_type': 'hybrid', 'analysis': 'restart'}, 422,
     'motor_class_not_covered'),
    ({'motor_type': 'solid'}, 422, 'missing_inputs'),
    ({'motor_type': 'hybrid'}, 422, 'missing_inputs'),
])
def test_adli_ret_surec_acmadan(istemci, motorlar, monkeypatch, degis, http,
                                kod):
    monkeypatch.setattr(ak, '_start', lambda *a: pytest.fail('süreç açıldı'))
    r = istemci.post(UC, data=json.dumps(
        {**_govde('transient', 'liquid', motorlar), **degis}),
        content_type='application/json')
    assert (r.status_code, r.get_json()['error']) == (http, kod)


def test_eksik_girdi_adiyla_ve_kume_yarim_kalmaz(motorlar):
    with pytest.raises(ak.Refused) as h:
        ak.parse(_govde('transient', 'liquid', motorlar, **BASLATMA))
    assert h.value.extra['missing'] == [
        k for k in ak.INPUTS['transient'][1]]
    with pytest.raises(ak.Refused) as h:
        ak.parse(_govde('restart', 'liquid', motorlar, **BASLATMA, **POMPA,
                        conductance_w_k=1.5))
    assert set(h.value.extra['missing']) == set(
        ak.RESTART_GROUPS['soak']) - {'conductance_w_k'}


def test_bilinmeyen_is_ve_bozuk_kimlik(istemci, motorlar):
    for yol in ('yok', 'yok/result'):
        assert istemci.get(f'{UC}/{yol}').status_code == 404
    assert istemci.post(f'{UC}/yok/cancel', json={}).status_code == 404
    r = istemci.post(UC, json={**_govde('throttle', 'liquid', motorlar),
                               'source_identity': {'a': 1}})
    assert (r.status_code, r.get_json()['error']) == (
        400, 'invalid_source_identity')


# --------------------------------------------------- K2–K4: yanma kararsızlığı
IKI_KIP = tuple(m for m in n_tau._MODE_SET if m[0] in ('1L', '1T'))


@pytest.fixture(scope='module')
def akustik(motorlar):
    """Üç motor, iki kip (sekizi dakikalar sürer), sayaçlarıyla."""
    cikti, eski = {}, n_tau._MODE_SET
    n_tau._MODE_SET = IKI_KIP
    try:
        for tur in HESAP:
            sayac = []
            cikti[tur] = (_hesapla(
                _govde('acoustics', tur, motorlar),
                progress=lambda *a: sayac.append(a)), sayac)
    finally:
        n_tau._MODE_SET = eski
    return cikti


def test_sivi_kipler_modulun_dogrudan_cagrisi(akustik, motorlar):
    """Uç = ``assess_high_frequency``; girdiler burada yanıttan elle kurulur."""
    from hrma.analysis.acoustic_modes import sound_speed
    from hrma.analysis.liquid_spray import gas_transport
    from hrma.analysis.regen_cooling import RP1_CRITICAL_PRESSURE_PA
    from hrma.constants import R_UNIVERSAL
    from hrma.stability import droplet_drag as dd
    from hrma.stability import vaporization_lag as vl
    from hrma.stability.nozzle_admittance import SampledNozzle
    m = motorlar['liquid']
    g, rc = m['gamma'], m['chamber_diameter_mm'] / 2e3
    lc, pc = m['chamber_length_mm'] / 1e3, m['chamber_pressure'] * 1e5
    a = sound_speed(g, R_UNIVERSAL / m['molecular_weight'],
                    m['chamber_temperature'])
    p = np.array(m['nozzle_contour']['points'])
    k = int(np.argmin(p[:, 1])) + 1
    nz = SampledNozzle(p[:k, 0], p[:k, 1], g)
    inj, of = m['injector_design'], m['mixture_ratio']
    sprey = m['injection_system']['injector_design_detail']['atomization']
    boy = [sorted((sprey[s] * 1e-6, dd.priem_heidmann_drop_diameter(
        inj[o] / 1e3, 'impinging_doublet'))) for s, o in (
            ('smd_fuel_um', 'fuel_orifice_diameter_mm'),
            ('smd_ox_um', 'oxidizer_orifice_diameter_mm'))]
    pay = (1 / (1 + of), of / (1 + of))
    hiz = (inj['fuel_injection_velocity_m_s'],
           inj['ox_injection_velocity_m_s'])
    tr = (m['thermal_protection']['coolant_exit_temperature'] / 662.0,
          90.0 / 154.58)
    dag, sur = [], {}
    mu = gas_transport(m['chamber_temperature'], m['molecular_weight'],
                       g)['mu']
    for i in (0, 1):
        prof, _ = vl.vaporization_profile([dict(
            mass_fraction=pay[j], propellant=('n_heptane', 'oxygen')[j],
            reduced_temperature=tr[j], drop_diameter_m=boy[j][i],
            injection_velocity_m_s=hiz[j]) for j in (0, 1)], lc,
            nz.contraction_ratio, pc)
        dag.append(prof)
        sur[id(prof)] = [dd.DropletDrag([dd.DropletStream(
            'x', pay[j], boy[j][i], hiz[j],
            (m['fuel_density'], m['oxidizer_density'])[j])
            for j in (0, 1)], prof, g * pc / a ** 2, mu,
            nz.entrance_mach * a)]
    eski = n_tau._MODE_SET
    n_tau._MODE_SET = IKI_KIP
    try:
        d = n_tau.assess_high_frequency(
            rc, lc, nz, a, g, n_tau.time_lag_correlation(
                'impinging_nonhypergolic', nz.entrance_mach, pc,
                inj['fuel_orifice_diameter_mm'] / 1e3,
                RP1_CRITICAL_PRESSURE_PA),
            contour=(np.r_[0.0, lc + p[:k, 0]], np.r_[rc, p[:k, 1]]),
            theory='finite_mach', profiles=dag,
            droplet_drag=lambda q: sur[id(q)])
    finally:
        n_tau._MODE_SET = eski
    y = akustik['liquid'][0]
    for u, b in zip(y['modes'], d['modes']):
        assert 'neutral_curves' not in b      # varsayılan çıktı değişmedi
        for alan, deger in b.items():
            if isinstance(deger, float):
                assert u[alan] == pytest.approx(deger, rel=1e-9), alan
            else:
                assert u[alan] == deger, alan
    assert y['status'] == 'ok' and y['confidence'] in ('very_low', 'low',
                                                       'moderate')


def test_silindir_kipleri_sonuc_ekraninin_tablosu(akustik, motorlar):
    """K4: aynı büyüklük iki ekranda aynı sayı."""
    yer = {'liquid': motorlar['liquid']['combustion_analysis'][
        'stability_analysis']['acoustic_modes'],
        'solid': motorlar['solid']['acoustic_modes'],
        'hybrid': motorlar['hybrid']['motor']['acoustic_modes']}
    for tur, blok in yer.items():
        # 3.1.0 (B29): katıda 1L ve 1T satırı gerçek boşluktandır; silindir
        # değerleri kendi alanlarında (equivalent_cylinder_frequency_hz).
        tablo = {q['label']: q['frequency_hz'] for q in blok['modes']
                 if q.get('frequency_basis') != 'cavity_contour'}
        for ad, et in (('first_tangential_mode', '1T'),
                       ('first_longitudinal_mode', '1L')):
            f = (blok.get(ad) or {}).get('equivalent_cylinder_frequency_hz')
            if f is not None:
                tablo[et] = f
        bakilan = 0
        for q in akustik[tur][0]['modes']:
            if q['label'] in tablo:
                bakilan += 1
                assert q['cylinder_frequency_hz'] == pytest.approx(
                    tablo[q['label']], rel=1e-9)
        assert bakilan, tur


def test_katida_kart_sonucla_ayni_1t_1l(akustik, motorlar):
    """B29: kart katının 1T ve 1L'sini çözücünün yayımladığı boşluktan okur."""
    blok = motorlar['solid']['acoustic_modes']
    satir = {q['label']: q for q in akustik['solid'][0]['modes']}
    for ad, et in (('first_tangential_mode', '1T'),
                   ('first_longitudinal_mode', '1L')):
        assert satir[et]['contour_frequency_hz'] == blok[ad]['frequency_hz']


def test_kati_ve_hibritte_buyume_bos_nedeni_adli(akustik):
    for tur in ('solid', 'hybrid'):
        y = akustik[tur][0]
        assert y['status'] == 'not_evaluated' and y['confidence'] == 'none'
        for q in y['modes']:
            assert q['growth_rate_nominal_max_1_s'] is None
            assert q['status_basis'] and q['contour_frequency_hz'] > 0
        assert y['dampers']['open_area']['status'] == 'not_evaluated'
        assert y['advice']['code'] == 'no_response_data'
    satir = akustik['solid'][0]['particle_damping']['rows']
    assert all(r['growth_min_1_s'] < r['growth_max_1_s'] < 0 for r in satir)


def test_sayac_gercek_ve_tekduze(akustik):
    """K9: her çözülen durum bir adım; son satır toplama eşit."""
    for tur, (y, sayac) in akustik.items():
        n = [a[1] for a in sayac]
        assert n == list(range(len(n))) and n[-1] == sayac[-1][2], tur
        assert n[-1] == sum(len(q['neutral_curves']) for q in y['modes'])


def test_olcut_motordan_okunur_hewitt_gizli(akustik, motorlar):
    y = {r['criterion']: r for r in akustik['liquid'][0]['criteria']}
    kural = motorlar['liquid']['combustion_analysis']['stability_analysis'][
        'acoustic_modes']['stability_report']['chug']
    assert y['injector_drop_ratio']['value'] == kural['injector_dp_ratio']
    assert y['hewitt_d_over_v']['status'] == 'withheld'
    assert y['hewitt_d_over_v']['value'] is None
    h = {r['criterion']: r for r in akustik['hybrid'][0]['criteria']}
    assert h['injector_drop_ratio']['status'] == 'ok'
    assert akustik['solid'][0]['criteria'] == []


def test_dusuk_frekans_yeniden_hesaplanmaz(akustik, motorlar):
    c = motorlar['liquid']['combustion_analysis']['stability_analysis'][
        'chug_loop']
    q = akustik['liquid'][0]['low_frequency'][0]
    assert (q['frequency_hz'], q['verdict']) == (c['frequency_hz'],
                                                 c['verdict'])
    lfi = motorlar['hybrid']['motor']['combustion_stability']['lfi']
    assert akustik['hybrid'][0]['low_frequency'][0]['frequency_hz'] == lfi[
        'frequency_hz']


def test_sonumleyici_alani_buyumeyi_sifirlar(akustik):
    """Açık alan kapalı formdan: ayarlı oyuk, dört uç durum."""
    from hrma.analysis.acoustic_modes import transverse_root
    from hrma.stability import dampers as dp
    y = akustik['liquid'][0]
    d, o = y['dampers'], y['chamber']
    assert d['target_mode'] == '1T'
    n = d['open_area']['scatter']
    assert n['growth_to_cancel_1_s'] == y['modes'][1]['growth_rate_max_1_s']
    a, f = y['sound_speed_m_s'], d['target_frequency_hz']
    assert d['cavity_depth_m'] == pytest.approx(
        [a * math.sqrt(t) / (4 * f) for t in (.5, 1.0)], rel=1e-12)
    p, rho = d['open_area']['pressure_amplitude_pa'], y['gas_density_kg_m3']
    alan = []
    for t in (.5, 1.0):
        for direnc in (.3, .6):
            # ayarlı oyukta tepkisellik sıfırdır: Z = R = √(Γ·ρ_oyuk·p̂)
            yr = rho * a / math.sqrt(direnc * rho / t * p)
            alan.append(n['growth_to_cancel_1_s'] / -dp.aperture_growth_1_s(
                o['radius_m'], o['length_m'], a, 1, transverse_root(1, 0), 0,
                yr, 1.0))
    assert n['open_area_m2'] == pytest.approx([min(alan), max(alan)],
                                              rel=1e-6)
    assert n['open_area_over_face'][1] == pytest.approx(
        max(alan) / (math.pi * o['radius_m'] ** 2), rel=1e-6)


# ------------------------------------------------------- K5: geçici rejim
def test_baslatma_ve_kapanis_modulun_dogrudan_cagrisi(motorlar):
    m, g = motorlar['liquid'], {**BASLATMA, **POMPA}
    sayac = []
    y = _hesapla(_govde('transient', 'liquid', motorlar, **g),
                 progress=lambda *a: sayac.append(a))
    ortak = {k: g[k] for k in (
        'line_length_m', 'line_wall_mm', 'ignition_delay_s', 'burn_time_s',
        'oxidizer_dome_volume_m3', 'fuel_dome_volume_m3',
        'rotor_inertia_kg_m2', 'shutoff_power_fraction',
        'shutoff_head_ratio', 'generator_injector_fraction')}
    e = et.liquid_engine(m, {
        **ortak, 'oxidizer_valve_s': (0.0, .05), 'fuel_valve_s': (0.0, .05),
        'starter': lambda t: .6 if t < .5 else 0.0,
        'generator_valve': et.ramp(.3, .5)})
    sinir = m['structural_analysis']['design_requirements']['mdp_bar'] * 1e5
    b = et.simulate_liquid(
        e['network'], duration_s=.12, thrust=e['thrust'], reaches_min=4,
        design_pressure_Pa=e['design_pressure_Pa'], limit_pressure_Pa=sinir)
    s = y['start_transient']
    assert s['peak_pressure_pa'] == pytest.approx(b['peak_pressure_pa'],
                                                  rel=1e-9)
    assert s['peak_pressure_bound']['total_pa'] == pytest.approx(
        b['peak_pressure_bound']['total_pa'], rel=1e-9)
    assert s['hard_start']['verdict'] == b['hard_start']['verdict']
    assert max(s['chamber_pressure_pa']) == s['peak_pressure_pa']
    assert y['limit_pressure_source'] == 'motor_mdp'
    # 0,12 s'lik kayıt %90 basınca varmaz: tepe, başlatmanın tepesi sayılmaz
    assert y['start_complete'] is False
    assert s['peak_pressure_pa'] < .9 * m['chamber_pressure'] * 1e5
    e = et.liquid_engine(m, {
        **ortak, 'oxidizer_valve_s': (.025, .075),
        'fuel_valve_s': (.025, .075)}, mode='shutdown')
    k = et.simulate_liquid(
        e['network'], duration_s=.195, thrust=e['thrust'], reaches_min=4,
        design_pressure_Pa=e['design_pressure_Pa'], limit_pressure_Pa=sinir,
        initial=e['initial'], shutdown_signal_s=.025)
    assert y['shutdown_transient']['tail_off'][
        'cutoff_impulse_n_s'] == pytest.approx(
            k['tail_off']['cutoff_impulse_n_s'], rel=1e-9)
    # K9: benzetilen milisaniye tekdüze artar ve kaydın sonuna varır
    for ad, son in (('start', 120), ('shutdown', 195)):
        n = [a[1] for a in sayac if a[0] == ad]
        assert n == sorted(n) and n[0] == 0 and son - 1 <= n[-1] <= son
        assert {a[2] for a in sayac if a[0] == ad} <= {son, son - 1}
    json.dumps(y, allow_nan=False)


def test_sinir_basinci_girdisi_motorunkinin_onune_gecer(motorlar):
    m = motorlar['liquid']
    assert ak._limit_pressure(m, {'limit_pressure_bar': 60.0}) == (
        60e5, 'input')
    assert ak._limit_pressure({}, {}) == (None, 'none')


def test_uzun_dizi_seyrelirken_tepe_kalir():
    x = np.linspace(0, 1, 20001)
    p = np.sin(40 * x)
    p[7777] = 5.0
    q = ak.thin({'t': x, 'p': p}, 'p')
    assert len(q['p']) <= ak.MAX_SERIES + 2 and q['p'].max() == 5.0
    assert q['t'][int(np.argmax(q['p']))] == x[7777]
    assert (q['t'][0], q['t'][-1]) == (0.0, 1.0)


@pytest.fixture(scope='module')
def kisma(motorlar):
    return _hesapla(_govde('throttle', 'liquid', motorlar,
                           minimum_drop_ratio=.15))


def test_kisma_modulun_dogrudan_cagrisi_iki_ortam(kisma, motorlar):
    m = motorlar['liquid']
    tau = m['combustion_analysis']['stability_analysis']['chug_loop']['tau_s']
    assert kisma['combustion_delay_s'] == tau
    assert kisma['combustion_delay_source'] == 'motor_result'
    for ad, pa in (('sea_level', 101325.0), ('vacuum', 0.0)):
        d = th.liquid_throttle(th.liquid_throttle_input(m, {
            'combustion_delay_s': tau, 'minimum_drop_ratio': .15,
            'ambient_pressure_Pa': pa}), low_frequency_band=False)
        assert kisma[ad]['minimum_thrust_fraction'] == pytest.approx(
            d['minimum_thrust_fraction'], rel=1e-9)
        assert kisma[ad]['limiting'] == d['limiting']
    assert kisma['sea_level']['not_evaluated_limits'] == [
        'cooling', 'pump_stability']


def test_kisma_sonuc_ekraninin_hukmuyle_ayni(kisma, motorlar):
    """K7: sabit sıcaklıklı oda = sonuç ekranındaki kısma haritası."""
    c = kisma['motor_result_check']
    assert len(c) == len(motorlar['liquid']['throttle_map']['points']) == 5
    for q in c:
        assert (q['motor_result'] == 'stable') is q['isothermal_stable']


def test_gecikme_bilinmiyorsa_sinir_disarida(motorlar):
    m = json.loads(json.dumps(motorlar['liquid']))
    m['combustion_analysis']['stability_analysis']['chug_loop'].pop('tau_s')
    y = ak.compute('throttle', 'liquid', m, {})
    assert y['combustion_delay_source'] == 'none'
    assert y['low_frequency_limits'] is None and not y['motor_result_check']
    assert 'low_frequency' in y['vacuum']['not_evaluated_limits']


def test_yeniden_atesleme_kaynaklari_ve_buhar_kilidi(motorlar):
    m = motorlar['liquid']
    kisa_kayit = {**BASLATMA, **POMPA}
    y = _hesapla(_govde('restart', 'liquid', motorlar, **kisa_kayit,
                        igniter_units=3))
    assert (y['status'], y['reason']) == ('not_evaluated',
                                          'start_incomplete')
    # KAYIT SÜRESİ 0,8 → 3 s (24 Ara 2026; ürün doğru, test eskiydi).
    # 7667701b7 oksitleyici pompasını 14 238 → 28 413 dev/dk'ya çıkardı.
    # Testin rotoru aynı (J = 0,01 kg·m²), yani mile verilecek enerji
    # ½·J·ω² 11,1 → 44,3 kJ. Anma pompa gücü 52,4 kW'ın tamamı mile gitse
    # bile bu 0,85 s sürer: 0,8 s'lik kayıtta başlatma bitemez ve uç bunu
    # 'start_incomplete' diye söyler, bütçe üretmez.
    pompa = m['detailed_feed_system']['turbopump_analysis']['oxidizer_pump']
    omega = pompa['rotational_speed'] * math.pi / 30.0
    enerji = 0.5 * POMPA['rotor_inertia_kg_m2'] * omega ** 2
    assert enerji / (pompa['design_power'] * 1e3) > .8
    y = _hesapla(_govde('restart', 'liquid', motorlar, **{
        **kisa_kayit, 'duration_s': 3.}, **ISI, igniter_units=3,
        usable_propellant_kg=1500., chill_metal_mass_kg=9.,
        chill_specific_heat_j_kg_k=400., chill_metal_temperature_k=290.))
    b = y['restart_budget']
    assert b['resources']['igniter'] == 3.0 and b['limiting'] == 'igniter'
    assert b['ignitions'] == 3
    s = er.soak_back(
        hot_mass_kg=11., hot_specific_heat=400., hot_temperature_K=600.,
        node_mass_kg=9., node_specific_heat=400., node_temperature_K=105.,
        conductance_W_K=1.5, node_loss_W_K=.3, coast_s=1800.)
    assert b['soak_back']['node_at_restart_k'] == pytest.approx(
        s['node_at_restart_k'], rel=1e-12)
    # soğutma: yalnız kriyojenik itici, 1 atm kaynama sıcaklığından girer,
    # metal yeniden ateşlemede enjektörün o anki sıcaklığındadır
    import CoolProp.CoolProp as CP
    c = er.chilldown_consumption(
        fluid='lox', pressure_Pa=m['detailed_feed_system'][
            'tank_pressure_bar'] * 1e5, metal_mass_kg=9.,
        inlet_temperature_K=CP.PropsSI('T', 'P', 101325.0, 'Q', 0, 'Oxygen'),
        metal_specific_heat=400., metal_temperature_K=s['node_at_restart_k'])
    assert b['per_restart_kg']['chilldown_kg'] == pytest.approx(
        c['maximum_kg'], rel=1e-9)
    assert b['vapor_lock'][0]['fluid'] == 'lox'
    assert b['vapor_lock'][0]['vapor_lock'] is True
    assert b['per_restart_kg']['main_burn_kg'] == pytest.approx(
        m['total_mass_flow'] * m['burn_time'], rel=1e-12)
    assert y['losses']['status'] == 'ok'
    assert {w['code'] for w in b['warnings']} >= {
        'warn.restart.vapor_lock', 'warn.restart.settling_missing'}
    json.dumps(y, allow_nan=False)


# ------------------------------------------- hibrit ve katı: aynı modüller
HIBRIT = dict(
    line_length_m=1.0, line_diameter_mm=16.0, line_wall_mm=1.0,
    line_drop_bar=1.0, valve_drop_bar=1.0, oxidizer_dome_volume_m3=2e-5,
    burn_time_s=.003, oxidizer_valve_start_s=.35, valve_opening_s=.1,
    valve_closing_s=.05, fuel_heating_delay_s=.3, duration_s=.6)
KATI = dict(ignition_lag_s=.02, flame_spread_s=.03, igniter_flow_kg_s=.1,
            igniter_duration_s=.06, igniter_temperature_k=2000.0)


def test_hibrit_baslatma_kapanis_ve_kisma_dogrudan_cagri(motorlar):
    m = motorlar['hybrid']['motor']
    y = _hesapla(_govde('transient', 'hybrid', motorlar, **HIBRIT))
    ortak = dict(line_length_m=1.0, line_diameter_mm=16.0, line_wall_mm=1.0,
                 line_drop_Pa=1e5, valve_drop_Pa=1e5, burn_time_s=.003,
                 oxidizer_dome_volume_m3=2e-5, ignition_delay_s=.3)
    for kip, blok, vana, sure, ek in (
            ('start', 'start_transient', (.35, .45), .6, {}),
            ('shutdown', 'shutdown_transient', (.025, .075), .675,
             {'shutdown_signal_s': .025})):
        e = et.hybrid_engine(m, {**ortak, 'oxidizer_valve_s': vana},
                             mode=kip)
        if 'initial' in e:
            ek['initial'] = e['initial']
        r = et.simulate_hybrid(
            e['network'], duration_s=sure, thrust=e['thrust'], reaches_min=4,
            design_pressure_Pa=e['design_pressure_Pa'], **ek)
        assert y[blok]['peak_pressure_pa'] == pytest.approx(
            r['peak_pressure_pa'], rel=1e-9)
        assert y[blok]['final_pressure_pa'] == pytest.approx(
            r['final_pressure_pa'], rel=1e-9)
        assert 'warn.transient.single_phase_oxidizer' in {
            w['code'] for w in y[blok]['warnings']}
    # tepe üst sınırı, yüzeyden gelen yakıtı da sayar (gecikme 0–100 ms)
    for gec in (.3, .4, .45):
        b = _hesapla(_govde('transient', 'hybrid', motorlar, **{
            **HIBRIT, 'fuel_heating_delay_s': gec}))['start_transient']
        assert b['peak_pressure_pa'] <= b['peak_pressure_bound'][
            'total_pa'] * (1 + 1e-9), gec
    # hibrit yanıtı oda sınır basıncı yayımlamıyor: hüküm yok
    assert y['limit_pressure_source'] == 'none'
    assert y['start_transient']['hard_start']['verdict'] is None
    # kararlı son, motorun yayımladığı oda basıncıdır
    assert y['start_transient']['final_pressure_pa'] == pytest.approx(
        m['chamber_pressure'] * 1e5, rel=1e-3)
    k = _hesapla(_govde('throttle', 'hybrid', motorlar,
                        minimum_drop_ratio=.15))
    d = th.hybrid_throttle(ak.hybrid_throttle_engine(
        m, {'minimum_drop_ratio': .15}, 101325.0))
    assert k['sea_level']['minimum_thrust_fraction'] == pytest.approx(
        d['minimum_thrust_fraction'], rel=1e-12)
    # tam debi noktası motorun yayımladığı itki ve O/F
    p = k['sea_level']['points'][0]
    assert p['thrust_n'] == pytest.approx(m['thrust'], rel=1e-9)
    assert p['mixture_ratio'] == pytest.approx(m['mdot_ox'] / m['mdot_f'],
                                               rel=1e-12)
    json.dumps([y, k], allow_nan=False)


def test_kati_tutusma_dogrudan_cagri_kapanis_yok(motorlar):
    m = motorlar['solid']
    y = _hesapla(_govde('transient', 'solid', motorlar, **KATI))
    sinir = m['safety_analysis']['pressure_safety']['proof_pressure_bar']
    r = et.solid_engine(m, dict(
        ignition_lag_s=.02, flame_spread_s=.03,
        igniter_flow_kg_s=lambda t: .1 if t < .06 else 0.0,
        igniter_temperature_K=2000.0, limit_pressure_Pa=sinir * 1e5))
    b = y['start_transient']
    assert b['peak_pressure_pa'] == pytest.approx(r['peak_pressure_pa'],
                                                  rel=1e-9)
    assert b['hard_start']['verdict'] == r['hard_start']['verdict']
    assert y['limit_pressure_source'] == 'motor_proof'
    assert y['limit_pressure_pa'] == pytest.approx(sinir * 1e5, rel=1e-12)
    assert sinir > m['safety_analysis']['pressure_safety']['mdp_bar']
    assert y['shutdown_transient'] is None
    assert b['final_pressure_pa'] == pytest.approx(
        m['thrust_curve']['pressure'][0] * 1e5, rel=1e-3)


# ------------------------- motor yanıtının blok taşımayan sınıfları (B18'de
# ürün uçlarıyla bulundu: dört hesap KeyError / AttributeError veriyordu)
def test_basinc_beslemeli_sivi_defter_blogu_olmadan(istemci):
    """``mass_flow_ledger`` yalnız açık çevrimde yayımlanır."""
    govde = json.loads((KOK / 'tests/ui/veri/govde_liquid.json').read_text(
        encoding='utf-8'))
    govde.update(engine_cycle='pressure_fed', chamber_pressure=15,
                 nozzle_expansion_ratio=3, injector_pressure_drop=4,
                 cooling_type='ablative', feed_pressure=26)
    r = istemci.post('/calculate_liquid', json=govde)
    m = r.get_json()
    assert r.status_code == 200, m
    assert 'mass_flow_ledger' not in m
    assert et.main_chamber_flow(m) == (
        m['total_mass_flow'], m['isp_sea_level'], 101325.0)
    motor = {'liquid': m}
    y = _hesapla(_govde('transient', 'liquid', motor, **BASLATMA))
    assert y['status'] == 'ok' and y['start_complete']
    assert y['start_transient']['final_pressure_pa'] == pytest.approx(
        15e5, rel=.05)
    k = _hesapla(_govde('throttle', 'liquid', motor))
    p = k['sea_level']['points'][0]
    assert p['thrust_n'] == pytest.approx(m['thrust'], rel=1e-3)
    assert all((q['motor_result'] == 'stable') is q['isothermal_stable']
               for q in k['motor_result_check'])
    b = _hesapla(_govde('restart', 'liquid', motor, **BASLATMA,
                        igniter_units=2))
    assert b['restart_budget']['ignitions'] == 2


def test_deniz_seviyesi_isp_yoksa_vakuma_oturur():
    assert et.main_chamber_flow({
        'total_mass_flow': 2.0, 'isp_sea_level': None,
        'isp_vacuum': 300.0}) == (2.0, 300.0, 0.0)
    with pytest.raises(ValueError):
        et.main_chamber_flow({'total_mass_flow': 2.0})


def test_tek_aralikli_yanma_yasasi_olan_kati(istemci):
    """APCP yanıtında rejim tablosu yok (``burn_rate_law`` None)."""
    govde = json.loads((KOK / 'tests/ui/veri/govde_solid.json').read_text(
        encoding='utf-8'))
    for k in ('burn_rate_preset', 'burn_rate_a', 'burn_rate_n',
              'propellant_name', 'density'):
        govde.pop(k)
    m = istemci.post('/calculate_solid', json=dict(
        govde, propellant_type='apcp')).get_json()
    assert not (m.get('burn_rate_law') or {}).get('regimes')
    y = _hesapla(_govde('transient', 'solid', {'solid': m}, **KATI))
    assert y['start_transient']['final_pressure_pa'] == pytest.approx(
        m['thrust_curve']['pressure'][0] * 1e5, rel=1e-2)


# ------------------------------------------------------ K8, K9: iş süreci
def _bitir(istemci, a, sure=240):
    son = time.monotonic() + sure
    while time.monotonic() < son:
        d = istemci.get(a['poll_url']).get_json()
        if d['state'] != 'running':
            return d
        time.sleep(.1)
    raise AssertionError('iş bitmedi')


def test_is_sonucu_dogrudan_hesapla_ayni_ve_kimlikli(istemci, motorlar,
                                                     kisma):
    r = istemci.post(UC, json={
        **_govde('throttle', 'liquid', motorlar, minimum_drop_ratio=.15),
        'source_identity': motorlar['liquid']['identity']})
    assert r.status_code == 202, r.get_json()
    a = r.get_json()
    assert a['time_limit_s'] == ak.TIME_LIMIT_S['throttle']
    assert _bitir(istemci, a)['state'] == 'done'
    y = istemci.get(a['result_url'])
    assert y.status_code == 200
    y = y.get_json()
    assert y['source_identity']['result_id'] == motorlar['liquid'][
        'identity']['result_id']
    assert y.pop('identity')['result_id']
    for k in ('identity_status', 'source_identity'):
        y.pop(k)
    assert y == json.loads(json.dumps(kisma))


def test_iptal_iki_saniyede_sureci_oldurur(istemci, motorlar):
    from hrma.utils import job_process
    a = istemci.post(UC, json=_govde('acoustics', 'liquid',
                                     motorlar)).get_json()
    is_ = ak._find(a['job_id'])
    assert is_.process.memory_limit_bytes == ak.MEMORY_LIMIT_BYTES
    son = time.monotonic() + 180
    while time.monotonic() < son:
        d = istemci.get(a['poll_url']).get_json()
        if (d['progress'] or {}).get('stage') == 'modes':
            break
        time.sleep(.1)
    assert d['progress']['total'] == 32
    assert istemci.get(a['result_url']).status_code == 409
    pid, t = is_.process.pid, time.monotonic()
    istemci.post(a['cancel_url'], json={})
    while istemci.get(a['poll_url']).get_json()['state'] == 'running':
        assert time.monotonic() - t < 2.0
        time.sleep(.02)
    assert time.monotonic() - t <= 2.0
    assert not job_process.group_pids(pid)
    assert istemci.get(a['result_url']).get_json()['state'] == 'cancelled'


def test_yetenek_ucu(istemci):
    y = istemci.get(UC + '/capabilities').get_json()
    assert set(y['analyses']) == set(ak.ANALYSES)
    assert y['analyses']['acoustics']['motor_types'] == list(ak.MOTORS)
    assert y['analyses']['transient']['motor_types'] == list(ak.MOTORS)
    assert y['analyses']['throttle']['motor_types'] == ['liquid', 'hybrid']
    assert y['analyses']['restart']['motor_types'] == ['liquid']
    assert set(ak.NOT_COVERED) == {
        (a, t) for a in ak.ANALYSES for t in ak.MOTORS
        if ak.inputs_of(a, t) is None}


# --------------------------------------------- ekran sözlüğü sunucuyu kapsar
def test_sozluk_iki_dilde_ve_sunucunun_adlarini_kapsar():
    metin = (KOK / 'hrma/static/ui/i18n/i18n_ui_kararlilik.js').read_text(
        encoding='utf-8')
    en, tr = metin.split('\n        tr: {')
    kume = [set(re.findall(r'^\s+"([^"]+)": ', p, re.M)) for p in (en, tr)]
    assert kume[0] == kume[1] and len(kume[0]) > 300
    var = kume[0]
    girdi = {k for a in (*ak.INPUTS.values(), *ak.OTHER_MOTORS.values())
             for g in a[:3] for k in g}
    assert not {'ui.az.kr.g.' + k for k in girdi} - var
    from hrma.stability import dampers, droplet_drag
    modelde = [n_tau.N_TAU_NOT_MODELLED, dampers.DAMPERS_NOT_MODELLED,
               droplet_drag.DROPLET_DRAG_NOT_MODELLED, et.NOT_MODELLED,
               th.NOT_MODELLED, er.NOT_MODELLED]
    assert not {'ui.az.kr.m.' + k for d in modelde for k in d} - var
    kod = set()
    for f in ('analysis/engine_transient.py', 'analysis/throttling.py',
              'analysis/engine_restart.py'):
        s = (KOK / 'hrma' / f).read_text(encoding='utf-8')
        kod |= set(re.findall(
            r"warning_record\(\s*'((?:transient|throttle)\.\w+)'", s))
        if f.endswith('restart.py'):
            kod |= {'restart.' + q for q in re.findall(
                r"uyar\(\s*'(\w+)'", s)}
    s = (KOK / 'hrma/api_kararlilik.py').read_text(encoding='utf-8')
    kod |= {'stability.' + q for q in re.findall(r"_warn\(\s*'(\w+)'", s)}
    assert len(kod) >= 14
    assert not {'ui.az.kr.w.' + k for k in kod} - var
    assert {'ui.az.gr.yok.' + k for k in (
        'start_incomplete', 'no_resource', 'transient', 'throttle')} <= var
    ret = set(re.findall(r"Refused\(\s*'(\w+)'", s)) - {
        'unknown_analysis', 'unknown_motor_type', 'invalid_request_body',
        'unknown_inputs'}
    assert not {'ui.az.kr.ret.' + k for k in ret} - var
