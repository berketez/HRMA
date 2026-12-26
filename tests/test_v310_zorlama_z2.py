# -*- coding: utf-8 -*-
"""3.1.0 zorlama turu, sıvı çevrim, besleme hattı ve pompa (Z2 S1-2, S1-3, S1-4).

Beklentiler ürünün çıktısından değil, NASA SP-8107 Tablo II'den ve bu
dosyadaki bağımsız hesaplardan (karakteristikler yöntemi, Darcy-Weisbach,
izentrop boyunca integral) kurulur.
"""
import contextlib
import io
import math
import warnings

import pytest

from hrma.engines import cycle_power_balance as cpb
from hrma.engines import liquid_rocket_engine as lre
from tests.support.kabul_sayfa_yukleri import SAYFA_YUKLERI

PSI, FT, G0 = 6894.757293168, 0.3048, 9.80665
HP, LB_FT3, LB = 745.6998715823, 16.01846337396, 0.45359237
BOS = {k: '' for k in (
    'injector_elements', 'chamber_wall_thickness', 'oxidizer_density',
    'oxidizer_viscosity', 'cooling_channel_width', 'feed_pressure',
    'turbine_inlet_pressure', 'turbine_expansion_ratio', 'generator_gas_temp',
    'injector_pressure_drop', 'characteristic_length', 'contraction_ratio',
    'coolant_inlet_temp', 'max_wall_temp', 'discharge_coefficient', 'of_min',
    'of_max', 'turbopump_efficiency')}
LH2 = dict(fuel_type='lh2', oxidizer_type='lox', mixture_ratio=5.5,
           chamber_pressure=60, nozzle_expansion_ratio=100,
           design_ambient_mode='vacuum', combustion_efficiency=97)
RP1 = dict(fuel_type='rp1', oxidizer_type='lox', mixture_ratio=2.4,
           thrust=25000, chamber_pressure=50, nozzle_expansion_ratio=12,
           engine_cycle='gas_generator', design_ambient_mode='sea_level',
           feed_line_wall_thickness=1.5, valve_closure_time_ms=300)


@pytest.fixture(scope='module')
def coz():
    from hrma.app import app
    app.config['TESTING'] = True
    istemci, yanit = app.test_client(), {}

    def _coz(**ek):
        anahtar = repr(sorted(ek.items()))
        if anahtar not in yanit:
            with contextlib.redirect_stdout(io.StringIO()), \
                    warnings.catch_warnings():
                warnings.simplefilter('ignore')
                r = istemci.post('/calculate_liquid', json=dict(
                    SAYFA_YUKLERI['liquid'], include_plots=False,
                    **{**BOS, **ek}))
            yanit[anahtar] = (r.status_code, r.get_json())
        return yanit[anahtar]
    return _coz


# ---------------------------------------------------------------------------
# 1. Ceketi çözülemeyen motor (Z2 S1-2)
# ---------------------------------------------------------------------------
def test_ceketsiz_acik_cevrim_motor_sayisi_yayimlamaz(coz):
    """3 MN'de Isp 441,1 s türbin payı düşülmeden yayımlanıyordu."""
    kod, y = coz(**LH2, thrust=3e6, engine_cycle='gas_generator')
    assert kod == 200
    kapi = y['cooling_circuit_publication']
    assert kapi['status'] == 'not_solved'
    assert kapi['scope'] == lre.JACKET_GATE_SCOPE_DESIGN
    assert 'without a jacket solution' in kapi['scope_basis']
    for alan in ('isp_vacuum', 'isp_sea_level', 'total_mass_flow',
                 'fuel_flow', 'oxidizer_flow', 'thrust', 'throat_diameter',
                 'mass_flow_ledger', 'detailed_feed_system'):
        assert y.get(alan) is None, alan
    # İtki odasının özgül itkisi kendi adıyla durur.
    assert y['thrust_chamber_isp']['vacuum_s'] > 400.0


@pytest.mark.parametrize('itki', (3e6, 1e7))
def test_ceketsiz_genlesmeli_cevrim_reddedilir(coz, itki):
    kod, y = coz(**LH2, thrust=itki, engine_cycle='expander')
    assert kod == 422
    assert y['error_code'] == 'turbopump_cycle_not_closed'
    assert y['message_key'].startswith('warn.cycle.expander_jacket_')


@pytest.mark.parametrize('cevrim, kapsam', (
    ('gas_generator', 'design'), ('tap_off', 'design'),
    ('expander_bleed', 'design'), ('staged_combustion', 'cooling_circuit'),
    ('expander', 'cooling_circuit'), ('pressure_fed', 'cooling_circuit')))
def test_kapsam_cevrimin_acikligindan_okunur(cevrim, kapsam):
    m = object.__new__(lre.LiquidRocketEngine)
    m.engine_cycle = cevrim            # defter hiç kurulmadı
    assert m._jacket_gate_scope() == kapsam


# ---------------------------------------------------------------------------
# 2. Girilen besleme hattı (Z2 S1-3)
# ---------------------------------------------------------------------------
def _su_kocu(L, d, rho, a, v0, p_ust, f, dp_vana, dp_arka, tc, n=40):
    """Karakteristikler yöntemi (Wylie & Streeter): [Pa], en yüksek vana önü.

    Üstte sabit basınçlı kaynak, sürtünmeli boru, doğrusal kapanan vana,
    arkasında sabit direnç ve oda.
    """
    dx = L / n
    b, r = rho * a, rho * f * dx / (2 * d)
    dp_hat = f * L / d * 0.5 * rho * v0 ** 2
    p_oda = p_ust - dp_hat - dp_vana - dp_arka
    p = [p_ust - dp_hat * i / n for i in range(n + 1)]
    v, t, en = [v0] * (n + 1), 0.0, p[-1]
    while t < tc + 4 * L / a:
        t += dx / a
        q, w = p[:], v[:]
        for i in range(1, n):
            cp = p[i-1] + b * v[i-1] - r * v[i-1] * abs(v[i-1])
            cm = p[i+1] - b * v[i+1] + r * v[i+1] * abs(v[i+1])
            q[i], w[i] = (cp + cm) / 2, (cp - cm) / (2 * b)
        q[0], w[0] = p_ust, (p_ust - p[1] + b * v[1]
                             - r * v[1] * abs(v[1])) / b
        cp = p[-2] + b * v[-2] - r * v[-2] * abs(v[-2])
        acik = max(1.0 - t / tc, 0.0)
        if acik <= 0.0:
            q[n], w[n] = cp, 0.0
        else:
            k = (dp_vana / acik ** 2 + dp_arka) / v0 ** 2
            w[n] = (-b + math.sqrt(b * b + 4 * k * max(cp - p_oda, 0.0))
                    ) / (2 * k)
            q[n] = cp - b * w[n]
        p, v = q, w
        en = max(en, p[-1])
    return en


def _hat(y, taraf):
    return (y['feed_system']['pressure_drops'][taraf],
            y['detailed_feed_system']['water_hammer'][taraf])


def test_30_m_hat_su_kocuna_gider(coz):
    """30 m girildi, 2,5 m hesaplanıyordu: 25,8 bar yerine ~65-70 bar."""
    _, kisa = coz(**RP1)
    _, y = coz(**RP1, feed_line_length_m=30)
    for taraf in ('fuel_line', 'oxidizer_line'):
        hat, koc = _hat(y, taraf)
        g = koc['inputs']
        assert g['line_length_m'] == 30.0
        assert 'user input' in koc['line_length_basis']
        tepe = _su_kocu(
            30.0, g['line_id_mm'] / 1e3, g['density_kg_m3'],
            koc['wave_speed_m_s'], g['flow_velocity_m_s'],
            g['working_pressure_bar'] * 1e5, hat['friction_factor'],
            hat['main_valve'] * 1e5,
            (hat['injector'] + (hat.get('regen_jacket') or 0.0)) * 1e5, 0.3)
        bizim = koc['design_peak_pressure_bar'] * 1e5
        assert tepe * 0.999 <= bizim <= tepe * 1.05
        if taraf == 'fuel_line':
            # Eski davranış (30 yerine 2,5 m) bu sınamadan geçemez.
            assert _hat(kisa, taraf)[1]['design_peak_pressure_bar'] * 1e5 \
                < 0.9 * tepe
        assert koc['applied_pressure_rise_bar'] \
            <= koc['joukowsky_pressure_rise_bar'] * (1 + 1e-9)
    # Oksitleyici hattında kolon ayrılır: hüküm girilen boyla verilir.
    assert _hat(kisa, 'oxidizer_line')[1]['status'] == 'SAFE'
    assert _hat(y, 'oxidizer_line')[1]['status'] == 'MARGINAL'


def test_girilen_boy_ve_cap_hat_kaybina_gider(coz):
    _, y = coz(**RP1, feed_line_length_m=30, feed_line_diameter_mm=40)
    for taraf, akis, rho, ad in (
            ('fuel_line', y['fuel_flow'], y['fuel_density'], 'fuel_main'),
            ('oxidizer_line', y['oxidizer_flow'], y['oxidizer_density'],
             'oxidizer_main')):
        hat, koc = _hat(y, taraf)
        v = akis / (rho * math.pi * 0.04 ** 2 / 4)
        re = hat['line_reynolds']
        f = (-1.8 * math.log10(6.9 / re + (4.5e-5 / 0.04 / 3.7) ** 1.11)
             ) ** -2                                    # Haaland (1983)
        dp = (f * 30 / 0.04 + 4 * 0.30) * 0.5 * rho * v * v / 1e5
        assert hat['line_velocity_m_s'] == pytest.approx(v, rel=1e-6)
        assert hat['feed_lines'] == pytest.approx(dp, rel=1e-3)
        assert koc['inputs']['line_id_mm'] == pytest.approx(40.0)
        butce = y['detailed_feed_system']['valve_feedline'][taraf]
        assert butce['line_length_basis'] == koc['line_length_basis']
        kart = y['feed_system']['feed_lines'][ad]
        assert (kart['length'], kart['diameter']) == (30.0, 0.04)
        assert kart['n_parallel_lines'] == 1
    # Yakıt 2,8 m/s ile bandın altında: girilen çapın kendi cümlesiyle.
    kod = {w['code']: w['params'] for w in y['input_warnings']}
    u = kod['warn.liquid.feed_line_entered_velocity_out_of_band']
    assert (u['line'], u['diameter_mm']) == ('fuel', 40.0)


def test_varsayilan_boyu_girmek_sayiyi_degistirmez(coz):
    a = coz(**RP1)[1]
    b = coz(**RP1, feed_line_length_m=lre.FEED_LINE_LENGTH_DEFAULT_M)[1]
    for alan in ('isp_vacuum', 'total_mass_flow', 'throat_diameter'):
        assert b[alan] == a[alan]
    for taraf in ('fuel_line', 'oxidizer_line'):
        assert _hat(b, taraf)[1]['applied_pressure_rise_bar'] \
            == _hat(a, taraf)[1]['applied_pressure_rise_bar']
        assert _hat(b, taraf)[0]['feed_lines'] \
            == _hat(a, taraf)[0]['feed_lines']
    # Boş alanda yanıta yeni alan eklenmez.
    assert 'line_length_m' not in _hat(a, 'fuel_line')[0]


def test_emme_payi_kisa_hatti_asamaz():
    assert lre.feed_suction_run_m({'line_length_m': 0.3}) == (0.3, 0.3)
    assert lre.feed_suction_run_m({}) == (0.5, 2.5)


# ---------------------------------------------------------------------------
# 3. Pompa gücü (Z2 S1-4)
# ---------------------------------------------------------------------------
#: NASA SP-8107 (1974) Tablo II, sıvı hidrojen pompaları: yoğunluk [lb/ft³],
#: giriş ve çıkış [psia], basma yüksekliği [ft], debi [lb/s], verim, güç [hp].
SP8107_TABLO_II = {
    'J-2': (4.4, 30.0, 1238.0, 38000.0, 83.6, 0.730, 7977.0),
    'SSME HPFTP': (4.38, 188.0, 6981.0, 193900.0, 160.5, 0.741, 76400.0),
}


@pytest.mark.parametrize('ad', sorted(SP8107_TABLO_II))
def test_hidrojen_pompasi_sp8107_tablosunu_tutar(ad):
    rho, p1, p2, yuk, debi, eta, hp = SP8107_TABLO_II[ad]
    p1, p2 = p1 * PSI / 1e5, p2 * PSI / 1e5
    rho, debi = rho * LB_FT3, debi * LB
    is_ = cpb.pump_isentropic_work_j_kg('lh2', p1, p2, rho)
    assert is_ / G0 / FT == pytest.approx(yuk, rel=0.015)
    guc = cpb.pump_shaft_power_w('lh2', debi, p1, p2, rho, eta)
    assert guc / HP == pytest.approx(hp, rel=0.02)
    # Sabit yoğunlukla bulunan basma yüksekliği tabloyu tutmaz.
    assert (p2 - p1) * 1e5 / rho / G0 / FT > 1.035 * yuk


@pytest.mark.parametrize('yakit, akiskan, rho, p2', (
    ('lh2', 'ParaHydrogen', 70.85, 495.0), ('methane', 'Methane', 422.6, 886.0)))
def test_izentropik_is_v_dp_integraline_esit(yakit, akiskan, rho, p2):
    from CoolProp.CoolProp import PropsSI
    s = PropsSI('S', 'D', rho, 'P', 3e5, akiskan)
    n = 400
    adim = (p2 - 3.0) * 1e5 / n
    toplam = sum(adim / PropsSI('D', 'S', s, 'P', 3e5 + (i + 0.5) * adim,
                                akiskan) for i in range(n))
    is_ = cpb.pump_isentropic_work_j_kg(yakit, 3.0, p2, rho)
    assert is_ == pytest.approx(toplam, rel=1e-4)
    assert is_ < (p2 - 3.0) * 1e5 / rho


def test_lox_ve_rp1_ifadesi_bit_ayni():
    for ad, rho in (('lox', 1141.0), ('rp1', 810.0)):
        assert cpb.pump_shaft_power_w(ad, 7.3, 3.1, 211.7, rho, 0.71) \
            == cpb._pump_power_w(7.3, 211.7 - 3.1, rho, 0.71)


def test_ust_kademe_ana_kademenin_cikisindan_baslar():
    """İki kademenin toplamı tek adımdan büyük, sabit yoğunluktan küçüktür."""
    tek = cpb.pump_shaft_power_w('lh2', 1.0, 3.0, 400.0, 70.85, 0.75)
    iki = (cpb.pump_shaft_power_w('lh2', 1.0, 3.0, 200.0, 70.85, 0.75)
           + cpb.pump_shaft_power_w('lh2', 1.0, 200.0, 400.0, 70.85, 0.75,
                                    pump_inlet_bar=3.0))
    assert tek < iki < cpb._pump_power_w(1.0, 397.0, 70.85, 0.75)
    assert cpb.pump_shaft_power_w('lh2', 1.0, 200.0, 190.0, 70.85, 0.75,
                                  pump_inlet_bar=3.0) == 0.0


def test_sivi_bolgesi_disindaki_yogunlukta_da_sureklidir():
    """Doymuş sıvının altında kalan yoğunlukta iş özgül hacimle taşınır."""
    for rho in (60.0, 65.0, 70.0, 70.80, 70.81, 70.95, 76.0, 90.0):
        for giris in (1.01325, 3.0, 12.0):
            oran = cpb.pump_isentropic_work_j_kg(
                'lh2', giris, giris + 100.0, rho) * rho / 1e7
            assert 0.92 < oran < 0.97, (rho, giris)
    a = cpb.pump_isentropic_work_j_kg('lh2', 1.01325, 60.0, 70.95)
    b = cpb.pump_isentropic_work_j_kg('lh2', 1.01325, 60.0, 70.80)
    assert a == pytest.approx(b, rel=5e-3)


def test_cevrim_cozumu_yeni_gucu_tasir():
    s = cpb.solve_cycle('expander', 60.0, 35.0, 5.5, 'lh2',
                        rho_fuel=70.85, regen_dp_bar=20.0,
                        regen_heat_kw=9500.0)
    assert s.converged
    m_f = 35.0 / 6.5
    assert s.pump_power_fuel_W == pytest.approx(
        m_f * cpb.pump_isentropic_work_j_kg(
            'lh2', 3.0, s.pump_discharge_fuel_bar, 70.85) / 0.75, rel=1e-12)
    kayit = [w for w in s.assumptions
             if w['code'] == 'warn.cycle.pump_work_real_fluid']
    assert len(kayit) == 1 and 2.0 < kayit[0]['params']['pct'] < 12.0


def test_turbin_ve_ceket_ayni_hidrojeni_kullanir():
    """Tanktaki sıvı hidrojen para'dır; marş da çevrim de o tabloyu okur.

    Normal hidrojenle aynı ceket ısısı türbin girişini 13-16 K fazla sıcak
    gösteriyordu (güvensiz yön).
    """
    from CoolProp.CoolProp import PropsSI
    assert cpb.COOLPROP_FLUID['lh2'] == 'ParaHydrogen'
    q, m_f = 9500e3, 35.0 / 6.5
    s = cpb.solve_cycle('expander', 60.0, 35.0, 5.5, 'lh2', rho_fuel=70.85,
                        regen_dp_bar=20.0, regen_heat_kw=q / 1e3)
    t = s.shafts[0]['turbine']
    p = t['inlet_pressure_bar'] * 1e5
    h = PropsSI('H', 'T', 20.3, 'P', p, 'ParaHydrogen') + q / m_f
    assert t['inlet_temp_K'] == pytest.approx(
        PropsSI('T', 'H', h, 'P', p, 'ParaHydrogen'), abs=0.05)


def test_iki_kanal_arasinda_salinim_yakalanir():
    """Ölçülen iki yürüyüş (LH2, 60 bar): 160 kN salınıyor, 100 kN kapanıyor."""
    def yuru(*cift):
        return lre.LiquidRocketEngine._jacket_cycle_oscillates(
            [{'jacket_inlet_bar': p, 'cycle_fuel_pump_discharge_bar': d}
             for p, d in cift])
    assert yuru((179.8964, 160.84249), (160.84249, 179.8964),
                (179.8964, 160.84249))
    assert not yuru((166.40129, 166.74409), (166.74409, 166.65296),
                    (166.65296, 166.67713))
    assert not yuru((95.24265, 166.40129), (166.40129, 166.74409),
                    (166.74409, 166.65296))
    assert not yuru((166.4, 160.8), (160.8, 166.4))


# ---------------------------------------------------------------------------
# 4. Çözücünün desteklemediği yakıt
# ---------------------------------------------------------------------------
MMH = dict(fuel_type='mmh', oxidizer_type='n2o4', mixture_ratio=1.9,
           thrust=20e3, chamber_pressure=50, nozzle_expansion_ratio=80,
           design_ambient_mode='vacuum', combustion_efficiency=97)


@pytest.mark.parametrize('cevrim', ('expander', 'expander_bleed'))
def test_gercek_gaz_verisi_olmayan_yakitla_genlesmeli_reddedilir(coz, cevrim):
    kod, y = coz(**MMH, engine_cycle=cevrim)
    assert kod == 422
    assert y['message_key'] == 'warn.cycle.expander_fuel_unsupported'
    assert y['message_params'] == {'fuel': 'MMH'}


def test_turbin_debisi_bilinmeyen_acik_cevrim_soylenir(coz):
    """MMH gaz jeneratörü çözülemiyor; Isp motor değeri gibi duruyordu."""
    kod, y = coz(**MMH, engine_cycle='gas_generator')
    assert kod == 200
    assert y['mass_flow_ledger']['status'] == 'open_cycle_not_closed'
    w, = [u for u in y['input_warnings'] if u['code']
          == 'warn.liquid.open_cycle_turbine_flow_unknown']
    assert (w['severity'], w['params']['fuel']) == ('critical', 'MMH')
    # Çözülen çevrimde uyarı yok.
    assert not [u for u in coz(**RP1)[1]['input_warnings'] if u['code']
                == 'warn.liquid.open_cycle_turbine_flow_unknown']


@pytest.mark.parametrize('kod', (
    'warn.cycle.expander_jacket_not_solved',
    'warn.cycle.expander_jacket_not_settled',
    'warn.cycle.pump_work_real_fluid',
    'warn.liquid.open_cycle_turbine_flow_unknown',
    'warn.liquid.feed_line_entered_velocity_out_of_band'))
def test_yeni_cumleler_iki_dilde(kod):
    from hrma.export import rapor_sozluk
    en, tr = (rapor_sozluk.sozluk(d)[kod] for d in ('en', 'tr'))
    assert en and tr and en != tr
