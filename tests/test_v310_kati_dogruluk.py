"""V310 / A11 KATI DOĞRULUK — etki süresi, damlacıklı nozul, tek tanımlar.

Ölçümler ve ön kayıt: docs/scofield/raw/OH/V310/kati-dogruluk/.
"""
import copy
import json
import math

import pytest

from hrma.analysis import two_phase_loss as tp
from hrma.engines import solid_rocket_engine as sre
from hrma.engines.solid_rocket_engine import SolidRocketEngine
from tests.support.kanit import KOK, kanit_gerekli

APCP = dict(grain_type='bates', propellant_type='apcp', chamber_diameter=98,
            grain_length=500, core_diameter=35, chamber_pressure=70)
KNDX = dict(grain_type='bates', propellant_type='kndx', chamber_diameter=75,
            grain_length=360, core_diameter=32, chamber_pressure=40)
NOZUL = dict(chamber_pressure_pa=80e5, chamber_temperature_k=1700.0,
             condensed_mass_fraction=0.44, throat_diameter_m=0.0126,
             expansion_ratio=11.0, gamma_gas=1.22, molecular_weight_gas=23.7,
             particle_density_kg_m3=1800.0,
             particle_specific_heat=tp.K2CO3_LIQUID_CP_J_KG_K,
             ambient_pressure_pa=1.01325e5, inlet_area_ratio=20.0)


@pytest.fixture(scope='module')
def kndx():
    m = SolidRocketEngine(**KNDX)
    return m, m.calculate_performance()


@pytest.fixture(scope='module')
def apcp():
    m = SolidRocketEngine(**APCP)
    return m, m.calculate_performance()


# --- Damlacıklı nozul ------------------------------------------------------

def test_kucuk_damla_siniri_denge_akisi():
    r = tp.solve_particle_nozzle(particle_diameter_um=0.02, **NOZUL)
    assert abs(r['isp_loss_pct']) < 0.1
    assert r['exit_velocity_ratio'] == pytest.approx(1.0, abs=1e-3)


def test_buyuk_damla_siniri_donmus_damla_akisi():
    """d → ∞: damla giriş hızında kalır, gaz kendi γ'sıyla genleşir (analitik)."""
    b, g = NOZUL['condensed_mass_fraction'], NOZUL['gamma_gas']
    rg = 8314.462618 / NOZUL['molecular_weight_gas']
    gm, rm, _ = tp._equilibrium_mixture(b, g, rg, NOZUL['particle_specific_heat'])
    mi = tp._isentropic_mach(NOZUL['inlet_area_ratio'], gm, False)
    t0, p0 = NOZUL['chamber_temperature_k'], NOZUL['chamber_pressure_pa']
    ti = t0 / (1 + 0.5 * (gm - 1) * mi ** 2)
    ui = mi * math.sqrt(gm * rm * ti)
    pi_ = p0 * (ti / t0) ** (gm / (gm - 1))
    mg = ui / math.sqrt(g * rg * ti)
    t0g = ti * (1 + 0.5 * (g - 1) * mg ** 2)
    p0g = pi_ * (t0g / ti) ** (g / (g - 1))
    gaz = tp._no_lag_performance(p0g, t0g, g, rg, NOZUL['expansion_ratio'], 0.0)
    debi = p0g / gaz['c_star'] / (1 - b)
    isp = ((1 - b) * gaz['exit_velocity'] + b * ui
           + (gaz['exit_pressure_pa'] - NOZUL['ambient_pressure_pa'])
           * NOZUL['expansion_ratio'] / debi) / 9.80665
    r = tp.solve_particle_nozzle(particle_diameter_um=1e5, **NOZUL)
    assert r['isp_lagged_s'] == pytest.approx(isp, rel=5e-3)


def test_kayip_damla_capiyla_artar_ve_aga_bagli_degil():
    k = [tp.solve_particle_nozzle(particle_diameter_um=d, **NOZUL)['isp_loss_pct']
         for d in (0.5, 1.0, 2.0, 4.0, 8.0, 20.0)]
    assert k == sorted(k) and k[0] > 0.1
    a = tp.solve_particle_nozzle(particle_diameter_um=3.0, stations=840, **NOZUL)
    c = tp.solve_particle_nozzle(particle_diameter_um=3.0, **NOZUL)
    assert c['isp_loss_pct'] == pytest.approx(a['isp_loss_pct'], abs=0.03)
    assert c['energy_residual'] < 1e-5


def test_sp8039_sekil7_kosulu():
    """NASA SP-8039 Şekil 7: P_c 650 psia, R_t 0,4725 inç, 2,8 µm Al2O3 → %3-5 (kabul %2-6)."""
    al = tp.CONDENSED_PHASE_PROPERTIES['al2o3']
    beta, rmix, gmix = 0.30, 8314.462618 / 29.0, 1.15
    cpg = (gmix / (gmix - 1) * rmix - beta * al['specific_heat_j_kg_k']) / (1 - beta)
    mg = 29.0 * (1 - beta)
    gg = cpg / (cpg - 8314.462618 / mg)
    r = tp.solve_particle_nozzle(44.816e5, 3400.0, beta, 2.8, 2 * 0.4725 * 0.0254,
                                 8.0, gg, mg, al['density_kg_m3'],
                                 al['specific_heat_j_kg_k'])
    assert 2.0 < r['isp_loss_pct'] < 6.0


@pytest.mark.parametrize('alan, deger', [
    ('particle_diameter_um', 0.0), ('condensed_mass_fraction', 1.0),
    ('expansion_ratio', 1.0), ('gamma_gas', 1.0),
    ('chamber_pressure_pa', float('nan')), ('throat_diameter_m', True)])
def test_fizik_disi_girdi_reddedilir(alan, deger):
    g = dict(NOZUL, particle_diameter_um=3.0)
    g[alan] = deger
    with pytest.raises(tp.ParticleNozzleError):
        tp.solve_particle_nozzle(**g)


def test_kn_seker_bandi_yayimlanir_isp_ye_uygulanmaz(kndx):
    _m, r = kndx
    p = r['particle_nozzle']
    assert p['status'] == 'ok' and p['condensed_species'] == 'k2co3'
    lo, hi = p['isp_loss_band_percent']
    assert 0.0 < lo < p['isp_loss_percent'] < hi < 15.0
    assert p['applied_to_isp'] is False and p['verified'] is False
    assert 'ASSUMPTION' in p['particle_diameter_basis']
    assert 'NOT VERIFIED' in p['particle_density_basis']
    # Bağıntı yine pencere dışında: sayı üretmez.
    assert r['two_phase_loss']['two_phase_loss_pct'] is None


def test_yogun_faz_yoksa_ya_da_bilinmiyorsa_sayi_yok():
    for itici in ('double_base', 'black_powder'):
        m = SolidRocketEngine(**dict(KNDX, propellant_type=itici))
        p = m._particle_nozzle_report(0.02, 6.0)
        assert p['status'] == 'not_evaluated', itici
        assert p['isp_loss_percent'] is None and p['basis']


# --- Etki süresi --------------------------------------------------------------

def test_etki_suresi_web_suresinden_ayri_ve_bandi_sirali(kndx, apcp):
    for _m, r in (kndx, apcp):
        a = r['action_time']
        assert a['status'] == 'ok'
        assert a['web_burn_time_s'] == r['burn_time']
        lo, hi = a['action_time_band_s']
        assert r['burn_time'] < lo < a['action_time_s'] < hi
        assert a['verified'] is False
        assert a['threshold_pressure_bar'] == pytest.approx(
            0.1 * max(r['thrust_curve']['pressure']), rel=1e-3)


def test_azalan_motorda_bant_siralidir_ve_yildizda_kuyruk_egriden_okunur():
    """Basıncı web sonunda tepenin ~%21'ine inmiş motorda eşik erken geçilir;
    yıldız tanede (basınç sönümüyle biten çözüm) eşik eğrinin kendisindedir."""
    r = SolidRocketEngine(grain_type='bates', propellant_type='apcp', chamber_diameter=54, grain_length=250,
                          core_diameter=20, chamber_pressure=50).calculate_performance()
    lo, hi = r['action_time']['action_time_band_s']
    assert lo < r['action_time']['action_time_s'] < hi
    m = SolidRocketEngine(grain_type='star', propellant_type='pban_ap_al', chamber_diameter=150, grain_length=700,
                          core_diameter=50, chamber_pressure=50)
    y = m.calculate_performance()['action_time']
    egri = m.calculate_thrust_curve()
    assert egri['termination_reason'] == 'pressure_collapse'
    assert y['status'] == 'ok' and y['action_time_band_s'] is None
    son = max(t for t, p in zip(egri['time'], egri['pressure']) if p >= y['threshold_pressure_bar'])
    assert y['action_time_s'] == pytest.approx(son, abs=0.05)
    assert y['web_nonuniformity_fraction'] is None


def test_yalniz_bosalma_kuyrugu_ustel_cozume_iner(apcp):
    """δ = 0: P = P_b·exp(−t/τ) → kuyruk süresi τ·ln(P_b/eşik) (analitik)."""
    m, _r = apcp
    egri = m.calculate_thrust_curve()
    x = m._action_time_model(egri, 0.0)
    # Diz: teğetler t = 0'da kesişir; dönen kuyruk süresi baştan ölçülür.
    beklenen = x['chamber_time_constant_burnout_s'] * math.log(
        float(egri['pressure'][-1]) / x['threshold_pressure_bar'])
    assert x['tail_off_duration_s'] == pytest.approx(beklenen, rel=0.02)
    # Zaman sabiti bağımsız kurulur: tükenişte oda = kasa iç hacminin tamamı.
    ic_hacim = math.pi / 4 * m.D_chamber ** 2 * m._case_inner_length()
    tau = ic_hacim * m.c_star * m.mw_exhaust / (8314.462618 * m.T_c * egri['throat_area_series'][-1])
    assert x['chamber_time_constant_burnout_s'] == pytest.approx(tau, rel=1e-6)


def test_anormal_biten_yanmada_etki_suresi_yok(apcp):
    m, _r = apcp
    egri = dict(m.calculate_thrust_curve(), termination_reason='safety_limit')
    a = m._action_time_report(egri)
    assert a['status'] == 'not_evaluated' and a['action_time_s'] is None


def test_yeni_bloklar_hicbir_sayiyi_degistirmez(monkeypatch):
    """Etki süresi ve damlacıklı nozul yalnız teşhistir: iki hesap devreden
    çıkarılınca yanıtın geri kalanı bit aynı kalır. (Örnekleme koşusu kıyas
    olamaz: 3.1.0'dan beri orada boşluk kipleri ve montaj kütlesi de yoktur.)"""
    def kos():
        return SolidRocketEngine(**KNDX).calculate_performance()
    dolu = kos()
    monkeypatch.setattr(SolidRocketEngine, '_action_time_report',
                        lambda self, egri: {})
    monkeypatch.setattr(SolidRocketEngine, '_particle_nozzle_report',
                        lambda self, *a, **k: {})
    bos = kos()
    yeni = {'action_time', 'particle_nozzle'}
    assert yeni <= set(dolu) and set(dolu) == set(bos)
    assert dolu['action_time'] and not bos['action_time']

    def geri_kalan(r):
        return json.dumps({k: v for k, v in r.items() if k not in yeni},
                          default=str, sort_keys=True)
    assert geri_kalan(dolu) == geri_kalan(bos)


def test_ornekleme_kosusu_kipi_ve_montaji_adiyla_atlar():
    m = SolidRocketEngine(**KNDX)
    m._skip_diagnostic_models = True
    r = m.calculate_performance()
    assert 'action_time' not in r and 'particle_nozzle' not in r
    for ad in ('first_longitudinal_mode', 'first_tangential_mode'):
        kip = r['acoustic_modes'][ad]
        assert kip['status'] == 'NOT_EVALUATED' and kip['reason']
        assert kip['frequency_hz'] is None
    assert r['design_summary']['masses']['inert_breakdown'][
        'basis'].startswith('ESTIMATE')


def test_cizelge_port_akisini_geri_birakir(apcp):
    m, _r = apcp
    m.mass_flux = 123.0
    m._burn_rate_table(1.0, 90.0, 900.0, 0.4)
    assert m.mass_flux == 123.0


# --- Tek tanımlar (kalem 6) -----------------------------------------------------

def test_irtifada_her_ortamin_uclusu_kendi_icinde_tutarli():
    m = SolidRocketEngine(overrides={'test_altitude': 6000.0}, **APCP)
    r = m.calculate_performance()
    a = r['design_ambient']
    mg = r['propellant_mass'] * 9.80665
    assert r['total_impulse'] == pytest.approx(mg * r['specific_impulse'], rel=1e-9)
    assert r['average_thrust'] == pytest.approx(r['total_impulse'] / r['burn_time'], rel=1e-9)
    assert a['total_impulse_sea_level_ns'] == pytest.approx(mg * r['isp_sea_level'], rel=1e-9)
    assert a['average_thrust_sea_level_n'] == pytest.approx(
        a['total_impulse_sea_level_ns'] / r['burn_time'], rel=1e-9)
    assert r['total_impulse_vacuum'] == pytest.approx(mg * r['isp_vacuum'], rel=1e-9)
    # Üst düzey itki deniz seviyesinde DEĞİL: alan listesi bunu söyler.
    assert 'average_thrust' in a['fields_at_design_ambient']
    assert 'isp_sea_level' in a['fields_at_sea_level']
    assert a['average_thrust_sea_level_n'] < r['average_thrust']


@pytest.mark.parametrize('destek', ['case_bonded', 'cartridge_loaded'])
def test_tane_gerinimi_analitik_ve_fea_ayni_yuk_kumesinde_ayni(destek):
    from hrma.fea.bridge import run_planar_grain_fea
    m = SolidRocketEngine(overrides={'grain_support': destek}, **APCP)
    g = m._calculate_grain_structural()
    f = run_planar_grain_fea('bates', 'apcp', 98, 35, 70, grain_support=destek,
                             case_radial_expansion_mm=g['case_radial_expansion_mm'])
    yigin, blok = [f], None
    while yigin and blok is None:
        n = yigin.pop()
        if isinstance(n, dict):
            if 'pressure_at_governing_station' in n:
                blok = n
            yigin.extend(n.values())
    assert 100 * blok['total_at_governing_station'] == pytest.approx(
        g['circular_port_bore_strain_percent'], rel=1e-3)
    assert 100 * blok['pressure_at_governing_station'] == pytest.approx(
        g['pressure_only_bore_strain_percent'], rel=1e-3)
    assert 100 * blok['thermal_at_governing_station'] == pytest.approx(
        g['thermal_only_bore_strain_percent'], abs=1e-3)


def test_kaynaksiz_katsayilar_adiyla_isaretli(kndx, apcp):
    m, ra = apcp
    ta = ra['environmental_analysis']['temperature_effects']
    assert ta['pi_k_per_k'] == pytest.approx(ta['sigma_p_per_k'] / (1.0 - m.n), rel=1e-12)
    _m, r = kndx
    t = r['environmental_analysis']['temperature_effects']
    assert t['sigma_p_verified'] is False and 'not verified' in t['sigma_p_verification_basis']
    assert t['pi_k_per_k'] is None   # rejim yasası: tek üs yok
    yigin, e = [copy.copy(r['detailed_analysis'])], None
    while yigin and e is None:
        n = yigin.pop()
        if isinstance(n, dict):
            if 'erosive_coefficient_verified' in n:
                e = n
            yigin.extend(n.values())
    assert e['erosive_coefficient_verified'] is False
    assert 'SP-8039' in e['erosive_coefficient_verification_basis']


def test_monte_carlo_orneklerinde_teshis_bloklari_kosmaz(monkeypatch):
    sayac = {'n': 0}
    asil = SolidRocketEngine._particle_nozzle_report

    def say(self, *a, **k):
        sayac['n'] += 1
        return asil(self, *a, **k)
    monkeypatch.setattr(SolidRocketEngine, '_particle_nozzle_report', say)
    SolidRocketEngine(**KNDX).run_monte_carlo(n_samples=20, seed=1)
    assert sayac['n'] <= 1


def test_model_sabitleri_kanitla_ayni():
    yol = kanit_gerekli(KOK / 'docs/scofield/raw/OH/V310/kati-dogruluk'
                        / 'etki_suresi.json')
    k = json.loads(yol.read_text(encoding='utf-8'))
    assert sre.SOLID_WEB_NONUNIFORMITY_MEDIAN == pytest.approx(k['ozet']['delta_ortanca'], abs=5e-5)
    assert sre.SOLID_WEB_NONUNIFORMITY_MAX == pytest.approx(k['kdx002']['delta_en_iyi'], abs=5e-4)


# --- SON ADIM (yayımlanan sayı değişir, ayrı commit): küçük boğazlı Al'lı motor ---

KUCUK_AL = dict(grain_type='bates', propellant_type='apcp', chamber_diameter=54,
                grain_length=250, core_diameter=20, chamber_pressure=50)


def test_kucuk_bogazda_iki_faz_kaybi_akis_cozumunden_uygulanir():
    r = SolidRocketEngine(**KUCUK_AL).calculate_performance()
    assert r['throat_diameter'] < 25.4
    b = r['two_phase_loss']
    assert b['status'] == 'OUT_OF_PUBLISHED_RANGE' and b['two_phase_loss_pct'] is None
    assert b['applied_to_isp'] is True and 'solve_particle_nozzle' in b['applied_source']
    p = r['particle_nozzle']
    assert p['applied_to_isp'] is True
    assert b['applied_efficiency'] == pytest.approx(1 - p['isp_loss_percent'] / 100, rel=2e-3)
    d = r['delivered_performance_basis']['two_phase_loss']
    assert d['applied_to_isp'] is True and d['calculable'] is True
    assert d['applied_loss_band_percent'][0] < d['applied_loss_percent'] < d['applied_loss_band_percent'][1]
    assert [w for w in r['warnings'] if w['code'] == 'warn.solid.two_phase_estimate_applied']


def test_pencere_sinirinda_bagintiyla_surekli():
    """25,4 mm'nin iki yanında akış çözümü ⟷ SP-8039 bağıntısı (ayar yapılmadı)."""
    k = {}
    for d in (25.3, 25.5):
        m = SolidRocketEngine(**dict(APCP, chamber_diameter=90, grain_length=400, chamber_pressure=40))
        m.pin_throat_area(math.pi / 4 * (d / 1000) ** 2)
        s = m._two_phase_module_estimate()
        k[s['model']] = s['loss_percent']
    assert set(k) == {'particle_nozzle', 'sp8039_correlation'}
    assert k['particle_nozzle'] == pytest.approx(k['sp8039_correlation'], abs=0.3)


def test_sayfa_yolu_kn_seker_ve_alsiz_itici_degismez(monkeypatch):
    sayfa = {'nozzle_efficiency': 0.95, 'kinetic_efficiency': 0.97, 'combustion_efficiency': 0.95}
    vakalar = [(KUCUK_AL, sayfa), (KNDX, None), (dict(KNDX, propellant_type='blue_thunder'), None), (APCP, None)]
    yeni = [SolidRocketEngine(overrides=o, **k).calculate_performance()['total_impulse'] for k, o in vakalar]
    monkeypatch.setattr(SolidRocketEngine, '_small_throat_particle_estimate', lambda self, blok: None)
    eski = [SolidRocketEngine(overrides=o, **k).calculate_performance()['total_impulse'] for k, o in vakalar]
    assert yeni == eski


def test_monte_carlo_merkezi_yayimla_ayni_sayi():
    """Bant hesaplanmadığında (örnek motor) merkez kayıp değişmez."""
    a, b = SolidRocketEngine(**KUCUK_AL), SolidRocketEngine(**KUCUK_AL)
    b._skip_diagnostic_models = True
    assert a.calculate_performance()['total_impulse'] == b.calculate_performance()['total_impulse']


# --- SON ADIM 2 (yayımlanan sayı değişir, ayrı commit): irtifa tablosu ---------

@pytest.mark.parametrize('ov', [
    {'nozzle_efficiency': 0.95, 'kinetic_efficiency': 0.97, 'combustion_efficiency': 0.95},
    {'two_phase_loss': 0.93}, {'divergent_angle': 25.0}])
def test_irtifa_tablosu_basliktaki_toplam_verimi_kullanir(ov, apcp):
    """Tablo ile kart aynı verim zincirini taşır. 0 km satırı ⟷ kart oranı
    yalnız ortalama/tasarım basıncı farkıdır (tablo tasarım basıncındadır),
    yani verim girdisiyle DEĞİŞMEZ; eskiden kinetik 0,97 oranı %3 kaydırıyordu."""
    ra = apcp[1]
    ref = ra['altitude_performance'][0]['specific_impulse'] / ra['isp_sea_level']
    m = SolidRocketEngine(overrides=ov, **APCP)
    r = m.calculate_performance()
    satir = r['altitude_performance'][0]
    assert satir['altitude'] == 0
    assert satir['nozzle_efficiency'] == pytest.approx(m._total_nozzle_efficiency(), rel=1e-12)
    assert satir['specific_impulse'] / r['isp_sea_level'] == pytest.approx(ref, rel=2e-3)
