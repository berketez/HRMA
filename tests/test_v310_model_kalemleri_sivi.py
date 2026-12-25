"""v3.1.0 MODEL KALEMLERİ — sıvı motor (kalem 1, 2, 5, 6).

Ölçütler: docs/scofield/raw/OH/V310/model-kalemleri/OLCUT.md (sonuçtan önce
yazıldı). Kaynak: NASA SP-125 (1967) Eş. 4-34, s. 116 ve Örnek Hesap 4-5, s. 117.
"""
import json
import pathlib

import numpy as np
import pytest
from scipy.integrate import solve_ivp

from hrma.engines import liquid_rocket_engine as LRE
from hrma.engines.cycle_power_balance import solve_cycle

KOK = pathlib.Path(__file__).resolve().parents[1]
SIGMA = 5.670374419e-8


@pytest.fixture(scope='module')
def istemci():
    from hrma.app import app
    return app.test_client()


@pytest.fixture(scope='module')
def kos(istemci):
    alanlar = json.loads((KOK / 'examples' /
                          'Example Liquid LOX-RP1 25kN.hrma').read_text(
                              encoding='utf-8'))['inputs']['fields']
    bellek = {}

    def _kos(**ek):
        anahtar = json.dumps(ek, sort_keys=True)
        if anahtar not in bellek:
            yanit = istemci.post('/calculate_liquid',
                                 json=dict(alanlar, **ek))
            assert yanit.status_code == 200, yanit.get_json()
            bellek[anahtar] = yanit.get_json()
        return bellek[anahtar]
    return _kos


# --- Kalem 1: film marşı (birim) --------------------------------------------
def _sabit_cp(cp, t_ust=5000.0):
    return np.array([1.0, t_ust]), cp * np.array([1.0, t_ust])


def test_sp125_ornek_4_5_film_cidar_sicakligi():
    # h_g = 0,0011 Btu/in2-s-F; c_pvc = 3,6; eta = 0,5; G_c = 0,001392 (kitap).
    t_aw, t_co, h_g, cp, g_c = 5240.0, 50.0, 0.0011, 3.6, 0.001392
    adim = [(0.01, h_g, t_aw)] * 100
    # Verim, motorun kendi sabiti: kitabın örneğinden ayrılırsa kırmızı.
    son = LRE.solve_film_wall_march(adim, g_c, LRE.FILM_COOLING_EFFICIENCY,
                                    t_co,
                                    _sabit_cp(cp, 6000.0))['outlet_K'][-1]
    kapali = t_aw - (t_aw - t_co) * np.exp(-h_g / (g_c * cp * 0.5))
    assert son == pytest.approx(kapali, rel=1e-4)
    assert son == pytest.approx(1900.0, rel=0.01)      # °R, kitabın sınırı


def test_film_marsi_uclari_ve_yonu():
    eleman = [(0.01, 5000.0, 3300.0)] * 10
    tablo = _sabit_cp(2500.0)
    def son(m):
        return LRE.solve_film_wall_march(eleman, m, 0.5, 300.0,
                                         tablo)['outlet_K'][-1]
    assert son(1e-6) == pytest.approx(3300.0, rel=1e-9)
    assert son(1e9) == pytest.approx(300.0, rel=1e-6)
    degerler = [son(m) for m in (0.05, 0.1, 0.3, 1.0, 5.0)]
    assert degerler == sorted(degerler, reverse=True)
    with pytest.raises(ValueError):
        LRE.solve_film_wall_march(eleman, 0.0, 0.5, 300.0, tablo)


def test_film_marsi_bagimsiz_ode_ile_ayni():
    """Değişken c_p + değişken T_aw: scipy'nin bağımsız çözümüyle kıyas."""
    t = np.linspace(200.0, 4000.0, 2000)
    h = 1500.0 * t + 0.4 * t ** 2
    n = 60
    h_g = np.linspace(2000.0, 9000.0, n)
    t_aw = np.linspace(3300.0, 2900.0, n)
    d_alan, debi, verim = 0.004, 0.4, 0.5
    cozum = LRE.solve_film_wall_march(
        [(d_alan, a, b) for a, b in zip(h_g, t_aw)], debi, verim, 300.0,
        (t, h))
    sicaklik = 300.0
    isi = 0.0
    for i in range(n):
        r = solve_ivp(lambda _x, y: [h_g[i] * (t_aw[i] - y[0]) / (
            debi * verim * (1500.0 + 0.8 * y[0]))], (0.0, d_alan),
            [sicaklik], rtol=1e-10, atol=1e-8, dense_output=True)
        x = np.linspace(0.0, d_alan, 41)
        fark = t_aw[i] - r.sol(x)[0]
        isi += h_g[i] * np.sum((fark[1:] + fark[:-1]) / 2.0) * d_alan / 40
        sicaklik = r.y[0][-1]
        assert cozum['outlet_K'][i] == pytest.approx(sicaklik, rel=1e-3)
    assert sum(cozum['heat_W']) == pytest.approx(isi, rel=1e-3)


# --- Kalem 1: motor yanıtı ---------------------------------------------------
@pytest.mark.parametrize('tip', ['film_cooling', 'ablative', 'radiative'])
def test_gaz_yuzu_kullanici_hedefine_bagli_degil(kos, tip):
    ek = {'film_cooling_percent': 10} if tip == 'film_cooling' else {}
    hedefli = kos(cooling_type=tip, max_wall_temp=800, **ek)['cooling_system']
    hedefsiz = kos(cooling_type=tip, max_wall_temp='', **ek)['cooling_system']
    for ad in ('wall_temperature_hot', 'gas_side_surface_temperature_k'):
        assert hedefli[ad] == pytest.approx(hedefsiz[ad], abs=1e-6)
    assert hedefli['total_heat_load'] == pytest.approx(
        hedefsiz['total_heat_load'], rel=1e-8)
    assert hedefli['wall_temperature_hot'] not in LRE.WALL_TEMP_DEFAULT_K.\
        values()
    assert 'UNSOURCED' not in hedefli['gas_side_surface_temperature_basis']


def test_film_cidari_yapi_hukmune_ulasir(kos):
    d = kos(cooling_type='film_cooling', film_cooling_percent=10,
            max_wall_temp=800)
    cs, w = d['cooling_system'], d['cooling_system']['film_cooling'][
        'wall_solution']
    assert cs['wall_temperature_solved_status'] == 'SOLVED'
    # SAYI/A33 (23 Ara 2026): hüküm bandın sıcak ucuyla (verim 0,25); anma
    # değeri (0,5) toplu zincirin cidarıdır ve yalnız gösterilir.
    assert cs['wall_temperature_solved_K'] == \
        w['peak_wall_temperature_band_k'][1]
    assert cs['wall_temperature_display_K'] == cs['wall_temperature_hot']
    assert cs['wall_temperature_limit_status'] == 'EXCEEDED'
    assert d['structural_analysis']['chamber_structure'][
        'wall_temperature'] == cs['wall_temperature_solved_K']
    assert w['peak_wall_temperature_k'] == pytest.approx(
        cs['wall_temperature_hot'], abs=1e-6)
    assert w['status'] == 'ok'
    alt, ust = w['peak_wall_temperature_band_k']
    assert alt < w['peak_wall_temperature_k'] < ust < d['chamber_temperature']
    assert w['film_cooling_efficiency_band'] == [0.25, 0.70]
    assert cs['chamber_heat_load'] + cs['nozzle_heat_load'] == pytest.approx(
        cs['total_heat_load'], rel=1e-12)
    # Filme geçen ısı = duvara gelen konvektif ısı (defter kapalı).
    assert cs['film_cooling']['film_heat_absorbed_w'] == pytest.approx(
        cs['total_heat_load'] * 1000.0, rel=1e-9)
    k = cs['chamber_heat_load_closure']
    assert (k['h_gas_chamber_W_m2K'] * k['driving_delta_T_K']
            * k['chamber_lateral_area_m2']) == pytest.approx(
                k['chamber_heat_load_W'], rel=1e-12)


def test_film_debisi_arttikca_cidar_sogur_itki_degismez(kos):
    az = kos(cooling_type='film_cooling', film_cooling_percent=5,
             max_wall_temp='')
    cok = kos(cooling_type='film_cooling', film_cooling_percent=30,
              max_wall_temp='')
    assert cok['cooling_system']['wall_temperature_hot'] < \
        az['cooling_system']['wall_temperature_hot']
    assert cok['throat_diameter'] == pytest.approx(az['throat_diameter'],
                                                   rel=2e-2)


def test_isinim_dengesi_toplu_zincirle_ayni_cidarda(kos):
    d = kos(cooling_type='radiative', max_wall_temp='')
    cs = d['cooling_system']
    rad = d['thermal_protection']['passive_thermal_protection'][
        'radiation_equilibrium']
    t_w = cs['wall_temperature_hot']
    assert cs['chamber_heat_flux'] * 1000.0 == pytest.approx(
        rad['emissivity'] * SIGMA * t_w ** 4, rel=1e-6)
    assert rad['T_wall_eq_K'] == pytest.approx(t_w, abs=2e-6)


def test_ablatif_yuzey_malzeme_kaydindan_kabuk_cozulmedi(kos):
    from hrma.analysis.thermal_protection import ABLATIVE_MATERIALS
    d = kos(cooling_type='ablative', max_wall_temp='')
    cs = d['cooling_system']
    kayit = ABLATIVE_MATERIALS[LRE.TPS_LINER_MATERIAL_DEFAULT]
    assert cs['wall_temperature_hot'] == kayit['T_ablation_K']
    assert cs['wall_temperature_solved_K'] is None
    v = cs['wall_temperature_validity']
    # v3.1.0 A33: kaynaksız 1200 K hükme girmez (boğaz astarı boyutlanmadı).
    assert v['status'] == LRE.WALL_LIMIT_NOT_EVALUATED
    assert len(v['dependent_results']) == 1        # ısı akısı artık bağlı değil
    astar = d['thermal_protection']['passive_thermal_protection'][
        'chamber_liner']
    assert astar['T_surface_K'] == cs['wall_temperature_hot']
    # Astar dengesinin h_g'si zincirin aynı cidardaki h_g'sidir.
    k = cs['chamber_heat_load_closure']['h_gas_chamber_W_m2K']
    assert cs['chamber_heat_flux'] * 1000.0 == pytest.approx(
        k * (d['chamber_temperature'] - cs['wall_temperature_hot']), rel=1e-6)


def test_dump_cozulmedi_beyani_durur(kos):
    cs = kos(cooling_type='dump_cooling', max_wall_temp='')['cooling_system']
    assert cs['dump_cooling_jacket_status'] == 'NOT_MODELLED'
    assert cs['wall_temperature_solved_K'] is None
    assert cs['wall_temperature_hot'] == LRE.WALL_TEMP_DEFAULT_K[
        'dump_cooling']


@pytest.mark.parametrize('pay', [100, 5])
def test_dump_ceket_debisinden_tureyen_sayi_yayimlanmaz(kos, pay):
    # Önce: %5'te çıkış sıcaklığı 7604 K, %100'de 665 K yayımlanıyordu.
    d = kos(cooling_type='dump_cooling', max_wall_temp='',
            coolant_flow_percent=pay)
    cs = d['cooling_system']
    for ad in ('coolant_flow_rate', 'cooling_pressure_drop',
               'coolant_temperature_rise', 'coolant_exit_temperature',
               'coolant_velocity', 'coolant_reynolds'):
        assert cs[ad] is None, ad
    kodlar = {w.get('code') for w in d['input_warnings']}
    assert not kodlar & {'warn.liquid.coolant_boiling_check_not_evaluated',
                         'warn.liquid.coolant_exit_above_boiling',
                         'warn.liquid.coolant_velocity_above_limit'}


# --- Kalem 2: tap-off --------------------------------------------------------
def test_tap_off_enjektor_debisi_turbin_gazini_tasir():
    sol = solve_cycle('tap_off', 70.0, 250.0, 2.3, 'rp1', isp_main_s=300.0)
    akis = sum(s['mdot_kg_s'] for s in sol.main_chamber['inlet_streams'])
    assert akis == pytest.approx(250.0, rel=1e-12)
    assert sol.main_chamber['mdot_kg_s'] == pytest.approx(
        250.0 - sol.turbine_mdot_total_kg_s, rel=1e-12)
    assert sol.turbine_mdot_total_kg_s > 1.0
    pompa = sum(p['mdot_kg_s'] for p in sol.shafts[0]['pumps'])
    assert pompa == pytest.approx(akis, rel=1e-12)


def test_gaz_jeneratoru_ana_enjektoru_degismedi():
    sol = solve_cycle('gas_generator', 70.0, 250.0, 2.3, 'rp1',
                      isp_main_s=300.0)
    akis = sum(s['mdot_kg_s'] for s in sol.main_chamber['inlet_streams'])
    assert akis == pytest.approx(250.0 - sol.turbine_mdot_total_kg_s,
                                 rel=1e-12)
    assert 'tap_off_mdot_kg_s' not in sol.main_chamber


# --- Kalem 5: boğazdan geçen debi --------------------------------------------
@pytest.mark.parametrize('cevrim', ['gas_generator', 'tap_off'])
def test_bogazdan_gecen_debi_tek_tanim(kos, cevrim):
    d = kos(engine_cycle=cevrim)
    defter = d['mass_flow_ledger']
    ana = d['detailed_feed_system']['engine_cycle_solution']['main_chamber']
    a_t = np.pi / 4.0 * d['throat_diameter'] ** 2          # m
    ozdes = (d['throat_discharge_coefficient'] * d['chamber_pressure'] * 1e5
             * a_t / d['isp_identity']['c_star_m_s'])
    assert ozdes == pytest.approx(defter['throat_mass_flow_kg_s'], rel=1e-9)
    assert ana['mdot_kg_s'] == pytest.approx(
        defter['throat_mass_flow_kg_s'], rel=1e-9)
    assert defter['total_propellant_mass_flow_kg_s'] == pytest.approx(
        defter['throat_mass_flow_kg_s'] + defter['turbine_mass_flow_kg_s'],
        rel=1e-9)
    assert sum(s['mdot_kg_s'] for s in ana['inlet_streams']) == pytest.approx(
        defter['main_injector_mass_flow_kg_s'], rel=1e-9)


def test_bogazda_iki_gaz_tarafi_katsayisi_adiyla_ayrik(kos):
    """10 702 (çıplak Bartz) ve 2 102 W/m2K (karbon birikimli) aynı boğaz:
    akı, birikimli iletkenlikle kurulur; oran SP-125 Eş. 4-18'dir."""
    d = kos()
    cs = d['cooling_system']
    r_d = cs['carbon_deposit']['resistance_throat_m2K_W']
    assert r_d > 0
    h, h_gc = cs['bartz_coefficient'], cs['gas_side_conductance_throat']
    assert h_gc == pytest.approx(1.0 / (1.0 / h + r_d), rel=1e-12)
    assert d['heat_transfer_analysis']['gas_side_analysis'][
        'gas_side_coefficient_throat'] == h_gc
    assert 'bartz_coefficient' in cs['gas_side_conductance_throat_basis']
    assert 'gas_side_conductance_throat' in cs['bartz_coefficient_basis']


# --- Kalem 6: enjektör kütlesi, cidar çarpanları ------------------------------
def test_enjektor_kutlesi_plaka_kaydiyla_ayni(kos):
    d = kos(injector_material='stainless_steel')
    plaka = d['injector_plate_structural']
    assert plaka['status'] in ('sized', 'analyzed')
    assert d['component_sizing']['component_masses'][
        'injector_assembly'] == pytest.approx(plaka['plate_mass_kg'],
                                              abs=1e-6)
    bos = kos()['component_sizing']
    # Y7: malzeme seçilmediyse plaka tam montajda çizilen L01'dir.
    l01 = [p for p in bos['head_end_drawn']['parts'] if p['id'] == 'L01']
    assert bos['component_masses']['injector_assembly'] == l01[0]['mass_kg']
    assert bos['not_weighed'] == []


def test_tek_katman_kamara_kutlesi_carpansiz(kos):
    d = kos(cooling_type='radiative', max_wall_temp='')
    from hrma.data.materials_db import get_material
    r = d['cooling_system']['chamber_diameter'] / 2000.0
    boy = d['cooling_system']['chamber_length'] / 1000.0
    t = d['structural_analysis']['chamber_structure'][
        'wall_thickness'] / 1000.0
    kutle = (np.pi * ((r + t) ** 2 - r ** 2) * boy
             * get_material('cucrzr')['density'])
    assert d['component_sizing']['component_masses'][
        'combustion_chamber'] == pytest.approx(kutle, rel=1e-6)
