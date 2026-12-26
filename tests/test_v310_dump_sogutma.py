"""v3.1.0 A33: dışarı atmalı (dump) soğutma, ışınım boğazı, ablatif kabuk.

Ölçütler: docs/scofield/raw/OH/V310/dump-sogutma/OLCUT.md (sonuçtan önce
yazıldı). Kaynak: NASA SP-125 (1967) s. 114 (dump cooling).
"""
import json
import math
import pathlib

import pytest

from hrma.analysis import dump_cooling as dc
from hrma.constants import G_0

KOK = pathlib.Path(__file__).resolve().parents[1]
DUMP = dict(cooling_type='dump_cooling', max_wall_temp='')
LH2 = dict(fuel_type='lh2', mixture_ratio=5.5, of_min=4, of_max=7,
           fuel_density='', coolant_inlet_temp='', max_wall_temp='')


@pytest.fixture(scope='module')
def kos():
    from hrma.app import app
    istemci = app.test_client()
    alanlar = json.loads((KOK / 'examples' /
                          'Example Liquid LOX-RP1 25kN.hrma').read_text(
                              encoding='utf-8'))['inputs']['fields']
    # Örnek 3.1.0'da %14 filmli ve 0,9 mm kanallı; dump sınamalarının motoru
    # filmsiz ve 2 mm kanallı kalır.
    alanlar.update(film_cooling_percent=0, cooling_channel_width=2,
                   max_wall_temp=800)
    bellek = {}

    def _kos(**ek):
        anahtar = json.dumps(ek, sort_keys=True)
        if anahtar not in bellek:
            yanit = istemci.post('/calculate_liquid', json=dict(alanlar, **ek))
            assert yanit.status_code == 200, yanit.get_json()
            bellek[anahtar] = yanit.get_json()
        return bellek[anahtar]
    return _kos


# --- D1, D5: girilmeyen / çözülemeyen pay -----------------------------------
def test_pay_girilmezse_adli_neden_ve_eski_beyan(kos):
    d = kos(**DUMP)
    blok = d['cooling_system']['dump_cooling']
    assert blok['status'] == 'not_evaluated'
    assert blok['reason_code'] == 'dump_coolant_percent_not_supplied'
    assert set(blok) == {'status', 'reason_code', 'basis'}
    assert d['cooling_system']['dump_cooling_jacket_status'] == 'NOT_MODELLED'
    assert d['cooling_system']['coolant_flow_rate'] is None


def test_pay_yalniz_dump_tipinde_okunur(kos):
    a, b = kos(), kos(dump_coolant_percent=20)
    assert a['isp_sea_level'] == b['isp_sea_level']
    assert a['total_mass_flow'] == b['total_mass_flow']
    assert 'dump_cooling' not in b['cooling_system']


@pytest.mark.parametrize('pay,kod', [
    (5, 'coolant_outside_property_range')])
def test_cozulemeyen_devrede_sayi_yok_debi_yine_sayilir(kos, pay, kod):
    d = kos(**DUMP, dump_coolant_percent=pay)
    cs = d['cooling_system']
    blok = cs['dump_cooling']
    assert (blok['status'], blok['reason_code']) == ('not_evaluated', kod)
    assert 'peak_wall_temperature_k' not in blok
    assert cs['wall_temperature_solved_K'] is None
    assert cs['wall_temperature_not_solved_code'] == 'station_march_not_run'
    assert blok['performance']['dump_thrust_vacuum_n'] is None
    assert d['isp_vacuum'] < kos(**DUMP)['isp_vacuum']


def test_kullanici_derinligi_buyutulmez(kos):
    d = kos(**DUMP, **{k: v for k, v in LH2.items() if k != 'max_wall_temp'},
            dump_coolant_percent=20, dump_channel_height=1.0)
    blok = d['cooling_system']['dump_cooling']
    assert blok['reason_code'] == 'coolant_circuit_not_solved'
    assert blok['failure_code'] == 'coolant_pressure_exhausted'


# --- D2, D4: enerji ve yön --------------------------------------------------
@pytest.mark.parametrize('yakit,paylar', [
    # Kurumsuz cidarda %20 pay RP-1'i özellik tablosunun (710 K) dışına
    # ısıtır ve adıyla değerlendirilmez; dizi %30'dan başlar.
    ({}, (30, 40, 50)),
    # Örnek motorun kanalı 24 Aralık'ta 3 → 2 mm oldu; hidrojende %30 pay 2 mm
    # derinliğe sığmadığı için HRMA derinliği ikiye katlıyor ve cidar yeniden
    # ısınıyor (1346 → 1415 K). "Daha çok soğutucu, daha soğuk cidar" yalnız
    # AYNI kanalda doğrudur: genişlik burada verilir, derinlik sınanır.
    (dict({k: v for k, v in LH2.items() if k != 'max_wall_temp'},
          cooling_channel_width=3), (20, 25, 30))])
def test_enerji_kapanir_cidar_ve_isp_duser(kos, yakit, paylar):
    onceki, derinlik = None, set()
    for p in paylar:
        d = kos(**DUMP, **yakit, dump_coolant_percent=p)
        b = d['cooling_system']['dump_cooling']
        assert b['status'] == 'ok'
        assert b['energy_closure']['relative_error'] <= 1e-9
        # Akış yönünde ısınır; cidar soğutucudan sıcak.
        assert b['exit_temperature_k'] > b['inlet_temperature_k']
        assert b['peak_wall_temperature_k'] > max(b['stations']['coolant_k'])
        simdi = (b['peak_wall_temperature_k'], b['exit_temperature_k'],
                 d['isp_vacuum'])
        derinlik.add((b['channel_width_mm'], b['channel_height_mm']))
        assert len(derinlik) == 1
        if onceki is not None:
            assert all(s < o for s, o in zip(simdi, onceki))
        onceki = simdi


def test_ceket_ana_hatta_paraleldir(kos):
    d = kos(**DUMP, dump_coolant_percent=30)
    cs = d['cooling_system']
    assert cs['cooling_pressure_drop'] is None
    assert cs['dump_cooling']['pressure_drop_bar'] > 0.0
    dusus = d['feed_system']['pressure_drops']
    assert dusus['regen_jacket_drop_status'] == 'not_applicable'
    # Ceket zincire girmez. Dump payı ana hattan geçer (T3/2): iki motorun
    # pompa basıncı yalnız hattın kendi düşümü kadar ayrılır.

    def hatsiz(y):
        h = y['feed_system']['pressure_drops']['fuel_line']
        return y['detailed_feed_system']['engine_cycle_solution'][
            'pump_discharge_fuel_bar'] - sum(h[k] for k in (
                'tank_outlet', 'main_valve', 'filters', 'feed_lines'))
    assert hatsiz(d) == pytest.approx(hatsiz(kos(**DUMP)), rel=1e-12)


def test_cidar_hukmu_cozulen_sicaklikla(kos):
    d = kos(**DUMP, dump_coolant_percent=30)
    b = d['cooling_system']['dump_cooling']
    assert d['cooling_system']['wall_temperature_solved_K'] == \
        b['peak_wall_temperature_k']
    # Çift cidar (SP-125 Şek. 4-33A): astar marşın cidarında, dış kabuk en
    # sıcak soğutucuda; kalınlık boşken astar rejeneratiftekiyle aynıdır.
    oda = d['structural_analysis']['chamber_structure']
    astar, kabuk = oda['wall_layers']
    assert (astar['role'], kabuk['role']) == ('liner', 'closeout')
    assert oda['wall_temperature'] == max(b['stations']['coolant_k'])
    bos = kos(**DUMP, dump_coolant_percent=30, chamber_wall_thickness='')
    c = bos['cooling_system']['dump_cooling']
    assert c['status'] == 'ok'
    assert c['march_inputs']['wall_thickness'] == pytest.approx(1e-3)
    assert '_march' not in c


# --- D3, M1, T3: muhasebe ---------------------------------------------------
def test_pay_sifira_giderken_dumpsiz_motora_iner(kos):
    a, b = kos(**DUMP), kos(**DUMP, dump_coolant_percent=1e-6)
    for alan in ('isp_sea_level', 'isp_vacuum', 'total_mass_flow',
                 'fuel_flow', 'oxidizer_flow'):
        assert b[alan] == pytest.approx(a[alan], rel=1e-7)


@pytest.mark.parametrize('film', [0, 3])
def test_debi_tank_ve_isp_kapanir(kos, film):
    d = kos(**DUMP, dump_coolant_percent=30, film_cooling_percent=film)
    p = d['cooling_system']['dump_cooling']['performance']
    toplam = (p['core_mass_flow_kg_s'] + p['film_coolant_flow_kg_s']
              + p['dump_coolant_flow_kg_s'])
    assert d['total_mass_flow'] == pytest.approx(toplam, rel=1e-12)
    assert d['total_mass_flow'] == pytest.approx(
        d['oxidizer_flow'] + d['fuel_flow'], rel=1e-9)
    # Yüzde, toplam yakıtındır (film ve dump aynı tanım).
    assert p['dump_coolant_flow_kg_s'] / d['fuel_flow'] == pytest.approx(
        0.30, rel=1e-12)
    assert p['film_coolant_flow_kg_s'] / d['fuel_flow'] == pytest.approx(
        film / 100.0, rel=1e-12)
    assert d['isp_sea_level'] == pytest.approx(
        d['thrust'] / (d['total_mass_flow'] * G_0), rel=1e-9)
    defter = d['mass_flow_ledger']
    assert defter['total_propellant_mass_flow_kg_s'] == pytest.approx(
        d['total_mass_flow'], rel=1e-12)
    assert defter['dump_coolant_mass_flow_kg_s'] == \
        p['dump_coolant_flow_kg_s']
    tank = d['propellant_tanks']['fuel_tank']['propellant_data']
    assert tank['mass_nominal'] == pytest.approx(
        d['fuel_flow'] * d['burn_time'], rel=1e-9)


def test_kendi_itkisi_ayri_satirda(kos):
    d = kos(**DUMP, dump_coolant_percent=30)
    p = d['cooling_system']['dump_cooling']['performance']
    assert d['thrust'] == 25000
    f = p['dump_thrust_vacuum_n']
    assert f == pytest.approx(
        p['dump_isp_vacuum_s'] * p['dump_coolant_flow_kg_s'] * G_0, rel=1e-12)
    assert p['isp_with_dump_thrust_vacuum_s'] == pytest.approx(
        d['isp_vacuum'] + f / (d['total_mass_flow'] * G_0), rel=1e-12)


def test_ucus_araci_butcesi_kapanir(kos):
    from hrma.analysis import flight_vehicle as fv
    d = kos(**DUMP, dump_coolant_percent=30, film_cooling_percent=3)
    arac = fv.normalize('liquid', d)
    yerlesim, neden = fv.mass_layout('liquid', d, arac)
    assert neden is None
    harcanan = yerlesim['consumed_total_kg']
    assert harcanan == pytest.approx(
        d['total_mass_flow'] * d['burn_time'], rel=1e-9)


# --- T1, T2: çıkış ----------------------------------------------------------
def test_bogulmus_agizda_hiz_ses_hizidir():
    from CoolProp.CoolProp import PropsSI
    t, p = 700.0, 55.0
    r = dc.dump_discharge('hydrogen', temperature_k=t, pressure_bar=p,
                          velocity_m_s=0.0, mass_flow_kg_s=0.3,
                          ambient_pressure_bar=0.0)
    s = PropsSI('Smass', 'T', t, 'P', p * 1e5, 'ParaHydrogen')
    a = PropsSI('A', 'P', r['throat_pressure_bar'] * 1e5, 'Smass', s,
                'ParaHydrogen')
    assert r['choked']
    assert r['exit_velocity_m_s'] == pytest.approx(a, rel=1e-3)


@pytest.mark.parametrize('eps', [None, 4.0])
def test_dusuk_basincta_ideal_gaz_kapali_formu(eps):
    from CoolProp.CoolProp import PropsSI
    from scipy.optimize import brentq
    t, p, mdot = 500.0, 5.0e5, 0.1
    g = PropsSI('C', 'T', t, 'P', p, 'ParaHydrogen') / PropsSI(
        'O', 'T', t, 'P', p, 'ParaHydrogen')
    rg = 8.31446 / PropsSI('M', 'ParaHydrogen')

    def alan(m):
        return (1.0 / m) * ((2.0 / (g + 1.0)) * (
            1.0 + 0.5 * (g - 1.0) * m * m)) ** (0.5 * (g + 1.0) / (g - 1.0))
    m = 1.0 if eps is None else brentq(lambda x: alan(x) - eps, 1.001, 20.0)
    t_e = t / (1.0 + 0.5 * (g - 1.0) * m * m)
    p_e = p * (t_e / t) ** (g / (g - 1.0))
    v = m * math.sqrt(g * rg * t_e)
    itki = mdot * v + p_e * mdot * rg * t_e / (p_e * v)
    r = dc.dump_discharge('hydrogen', temperature_k=t, pressure_bar=p / 1e5,
                          velocity_m_s=0.0, mass_flow_kg_s=mdot,
                          ambient_pressure_bar=0.0, area_ratio=eps)
    assert r['thrust_n'] == pytest.approx(itki, rel=1e-2)


def test_ortam_basincinin_altinda_atilamaz():
    r = dc.dump_discharge('hydrogen', temperature_k=500.0, pressure_bar=1.0,
                          velocity_m_s=0.0, mass_flow_kg_s=0.1,
                          ambient_pressure_bar=1.01325)
    assert r['status'] == 'rejected'
    assert r['reason_code'] == 'dump_exit_pressure_below_ambient'


# --- K1: SP-125 s. 114'ün iki hükmü -----------------------------------------
def test_sp125_sicak_hidrojen_performansi_az_etkiler(kos):
    d = kos(**DUMP, **{k: v for k, v in LH2.items() if k != 'max_wall_temp'},
            dump_coolant_percent=15)
    b = d['cooling_system']['dump_cooling']
    assert b['exit_temperature_k'] >= 1000.0 / 1.8
    assert b['performance']['isp_loss_with_dump_thrust_vacuum_pct'] < 1.0
    assert b['exit_phase'] == 'supercritical'


# --- Dump + film: düzeltilmiş T_aw ------------------------------------------
def test_dump_ustune_film_cidari_dusurur(kos):
    a = kos(**DUMP, dump_coolant_percent=30)
    b = kos(**DUMP, dump_coolant_percent=30, film_cooling_percent=5)
    x, y = (d['cooling_system']['dump_cooling'] for d in (a, b))
    assert y['peak_wall_temperature_k'] < x['peak_wall_temperature_k']
    assert b['isp_vacuum'] < a['isp_vacuum']
    assert y['energy_closure']['relative_error'] <= 1e-9


# --- R1, R2: ışınım boğazı --------------------------------------------------
def test_isinim_bogaz_dengesi(kos):
    d = kos(cooling_type='radiative', max_wall_temp='')
    b = d['cooling_system']['radiative_throat']
    q = b['gas_side_coefficient_w_m2k'] * (
        b['recovery_temperature_k'] - b['wall_temperature_k'])
    assert q == pytest.approx(b['radiated_flux_w_m2'], rel=1e-6)
    assert b['radiated_flux_w_m2'] == pytest.approx(
        b['emissivity'] * 5.670374419e-8 * b['wall_temperature_k'] ** 4,
        rel=1e-6)
    hazne = d['cooling_system']['wall_temperature_hot']
    assert b['chamber_wall_temperature_k'] == hazne
    assert hazne < b['wall_temperature_k'] < b['recovery_temperature_k']
    assert 'radiative_throat' not in kos()['cooling_system']
    # Katsayı boğazın KENDİ sıcaklığında: zincirin boğaz Bartz'ı ile sigma
    # oranı (Bartz 1957, M = 1) bağımsız kurulur.
    g, t_c = d['gamma'], d['chamber_temperature']
    m = 1.0 + (g - 1.0) / 2.0

    def sigma(t_w):
        return 1.0 / ((0.5 * t_w / t_c * m + 0.5) ** 0.68 * m ** 0.12)
    beklenen = (d['cooling_system']['bartz_coefficient']
                * sigma(b['wall_temperature_k']) / sigma(hazne))
    assert b['gas_side_coefficient_w_m2k'] == pytest.approx(
        beklenen, rel=1e-6)


# --- A1, A2: ablatif astarın iletim payı ------------------------------------
def test_iletim_payi_hibritin_islevi(kos):
    from hrma.analysis.thermal_protection import ThermalProtectionAnalyzer
    from hrma.engines.hybrid_rocket_engine import hybrid_liner_sizing
    d = kos(cooling_type='ablative', max_wall_temp='')
    p = d['thermal_protection']['passive_thermal_protection']
    astar = p['chamber_liner']
    z = hybrid_liner_sizing(
        ThermalProtectionAnalyzer(),
        q_net_W_m2=astar['heat_flux_kw_m2'] * 1e3,
        burn_time_s=astar['burn_time_s'], material='silica_phenolic',
        T_initial_K=300.0, h_gas_W_m2K=astar['h_gas_W_m2K'],
        T_recovery_K=astar['T_recovery_K'], gas_cp_J_kgK=astar['gas_cp_J_kgK'],
        station_radius_m=astar['station_radius_m'])
    y = astar['insulation']
    assert y['conduction_allowance_mm'] == z['conduction_allowance_mm']
    assert y['total_thickness_mm'] == pytest.approx(
        y['recession_allowance_mm'] + y['conduction_allowance_mm'], rel=1e-12)
    # Boğaz astarı zarf dışı: kabuk sıcaklığı da yayımlanmaz.
    bogaz = p['nozzle_entry_liner']['insulation']
    assert bogaz['status'] == 'not_evaluated'
    assert bogaz['shell_temperature_bound_k'] is None


def test_iletim_payi_bagimsiz_sonlu_farkla(kos):
    """Sabit yüzey sıcaklıklı, arka yüzü yalıtılmış levha (açık FD)."""
    import numpy as np
    from hrma.analysis.thermal_protection import ABLATIVE_MATERIALS
    from hrma.data.materials_db import get_material
    d = kos(cooling_type='ablative', max_wall_temp='')
    astar = d['thermal_protection']['passive_thermal_protection'][
        'chamber_liner']
    y = astar['insulation']
    kayit = ABLATIVE_MATERIALS['silica_phenolic']
    m = get_material(kayit['db_record'])
    alfa = m['thermal_conductivity'] / (
        (kayit['density_kg_m3'] or m['density']) * m['specific_heat'])
    n = 121
    dx = y['conduction_allowance_mm'] / 1e3 / (n - 1)
    adim = int(np.ceil(astar['burn_time_s'] / (0.4 * dx * dx / alfa)))
    r = alfa * astar['burn_time_s'] / adim / dx ** 2
    t = np.zeros(n)
    t[0] = 1.0
    for _ in range(adim):
        y_ = t.copy()
        t[1:-1] += r * (y_[2:] - 2 * y_[1:-1] + y_[:-2])
        t[-1] += 2 * r * (y_[-2] - y_[-1])
    assert 0.95 * 0.01 < t[-1] <= 1.05 * 0.01
    # Kabuk üst sınırı bu kesirle kurulur.
    artis = 0.01 * (astar['T_surface_K'] - 300.0)
    assert y['back_face_rise_bound_k'] == pytest.approx(artis, rel=1e-9)
    assert y['shell_temperature_bound_k'] == pytest.approx(300.0 + artis)


# --- SON commit: hükümler ---------------------------------------------------
def test_isinimda_hukum_en_sicak_istasyonla(kos):
    d = kos(cooling_type='radiative', max_wall_temp='')
    cs = d['cooling_system']
    assert cs['wall_temperature_solved_K'] == \
        cs['radiative_throat']['wall_temperature_k']
    assert 'throat station' in cs['wall_temperature_solved_source']
    assert d['structural_analysis']['chamber_structure'][
        'wall_temperature'] == cs['wall_temperature_solved_K']


ABLATIF_10BAR = dict(
    cooling_type='ablative', max_wall_temp='', engine_cycle='pressure_fed',
    chamber_pressure=10, feed_pressure=25, injector_pressure_drop=3,
    nozzle_expansion_ratio=2.5, max_burn_duration=5)


def test_ablatif_kabuk_hukmu_iletim_payindan(kos):
    d = kos(**ABLATIF_10BAR)
    p = d['thermal_protection']['passive_thermal_protection']
    assert p['liner_sizing_status'] == 'SIZED'
    ust = max(p[a]['insulation']['shell_temperature_bound_k']
              for a in ('chamber_liner', 'nozzle_entry_liner'))
    for a in ('chamber_liner', 'nozzle_entry_liner'):
        assert p[a]['thickness'] == p[a]['insulation']['total_thickness_mm']
        assert 'conduction allowance' in p[a]['thickness_rule']
    assert d['cooling_system']['wall_temperature_solved_K'] == ust
    oda = d['structural_analysis']['chamber_structure']
    assert oda['wall_temperature'] == ust and oda['wall_temperature_solved']


def test_ablatif_kabuk_cozulmediyse_kaynaksiz_hukum_yok(kos):
    d = kos(cooling_type='ablative', max_wall_temp='')
    oda = d['structural_analysis']['chamber_structure']
    for alan in ('wall_temperature', 'allowable_stress', 'stress_margin',
                 'hoop_safety_factor', 'yield_strength_at_wall_temp'):
        assert oda[alan] is None, alan
    # Hüküm yok = imalat kapısı KAPALI (hedef katsayı ölçüm sayılmaz).
    from hrma.export.cad_visualization import manufacturing_safety_refusals
    assert oda['model_validity_limit_exceeded'] is True
    assert oda['verdict_withheld'] is True
    assert any(r['part'] == 'chamber'
               for r in manufacturing_safety_refusals(d))
    cs = d['cooling_system']
    assert cs['wall_temperature_not_solved_code'] == \
        'passive_cooling_no_solver'
    assert 'liner_sizing_status = PARTIALLY_SIZED' in cs[
        'wall_temperature_not_solved_reason']
    # Kullanıcının hedefi varsa hüküm hedefte verilir (beyanlı).
    h = kos(cooling_type='ablative')['structural_analysis'][
        'chamber_structure']
    assert h['wall_temperature'] == 800.0
    assert h['hoop_safety_factor'] > 0.0


def test_sicak_giris_bolgesi_ayri_yazilir(kos):
    d = kos(**DUMP, **{k: v for k, v in LH2.items() if k != 'max_wall_temp'},
            dump_coolant_percent=15)
    b = d['cooling_system']['dump_cooling']
    g = b['pseudocritical_entrance']
    assert g['stations'] > 0
    assert g['wall_to_pseudocritical_ratio_max'] > 10.0
    assert b['peak_wall_temperature_k'] == max(
        g['peak_wall_temperature_k'], g['peak_wall_temperature_outside_k'])


def test_cozulemeyen_dump_ceketine_imalat_dosyasi_yok(kos):
    from hrma.export.cad_visualization import manufacturing_safety_refusals
    d = kos(**DUMP, dump_coolant_percent=5)
    assert d['cooling_system']['dump_cooling']['status'] == 'not_evaluated'
    ret = manufacturing_safety_refusals(d)
    oda = d['structural_analysis']['chamber_structure']
    assert ret or oda['wall_thickness'] is None
