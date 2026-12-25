# -*- coding: utf-8 -*-
"""V35/TURBO — ``turbopump_design``: indüser, çark, salyangoz, boost.

Beklentiler yayımlanmış veriden ya da kapalı formdan gelir; toleranslar
``test_v35_turbo_capalar.KABUL`` (ürün kodundan önce kilitlendi).
"""

import json
import math
from pathlib import Path

import pytest

from hrma.analysis import turbopump_design as td
from hrma.analysis.turbopump_sizing import (
    M_PER_FT, M_PER_IN, M3S_PER_GPM, npsh_required_m, size_pump,
    specific_speed_us)
from hrma.constants import G_0
from tests.test_v35_turbo_capalar import (
    INDUSERLER, J2_LH2_INDUSER, KABUL, POMPALAR, SP125_6_7, SP125_6_8)

VERI = Path(__file__).resolve().parents[1] / 'data' / 'validation'
FT, IN, GPM = M_PER_FT, M_PER_IN, M3S_PER_GPM


def _yaklasik(deger, beklenen, bagil):
    assert deger == pytest.approx(beklenen, rel=bagil)


# ===========================================================================
# SP-125 örnek 6-7 (a): indüser
# ===========================================================================
@pytest.fixture(scope='module')
def ind67():
    g = SP125_6_7['girdi']
    h = (npsh_required_m(g['speed_rpm'], g['flow_gpm'] * GPM, g['nss_imp'])
         - g['npsh_c_ft'] * FT)
    dt = td.inducer_mean_tip_diameter_from_head(h, g['psi_ind'],
                                                g['speed_rpm'])
    return h, dt, td.design_inducer(
        flow_m3_s=g['flow_gpm'] * GPM, shaft_speed_rpm=g['speed_rpm'],
        npsh_available_m=g['npsh_c_ft'] * FT, hub_tip_ratio=g['rd'],
        mean_tip_diameter_m=dt, length_to_tip_diameter=g['l_over_dt'],
        tip_taper_half_angle_deg=g['uc_koni_deg'],
        hub_taper_half_angle_deg=g['gobek_koni_deg'],
        blade_count=g['z_ind'], blade_angle_inlet_tip_deg=g['theta_0t_deg'],
        blade_angle_exit_rms_deg=g['theta_1_deg'], head_m=h,
        leakage_fraction=g['kacak_ind'],
        impeller_leakage_fraction=g['kacak_cark'])


def test_sp125_67_induser_cap_ve_hizlar(ind67):
    h, dt, ind = ind67
    b = SP125_6_7['induser']
    t = KABUL['SP125_hiz_cap_bagil']
    _yaklasik(h / FT, b['dH_ft'], t)
    _yaklasik(dt / IN, b['dt_in'], t)
    _yaklasik(ind['axial_length_m'] / IN, b['L_in'], t)
    _yaklasik(ind['inlet']['tip_diameter_m'] / IN, b['d0t_in'], t)
    _yaklasik(ind['inlet']['hub_diameter_m'] / IN, b['d0h_in'], t)
    _yaklasik(ind['outlet']['tip_diameter_m'] / IN, b['d1t_in'], t)
    _yaklasik(ind['outlet']['hub_diameter_m'] / IN, b['d1h_in'], t)
    _yaklasik(ind['flow_m3_s'] / GPM, b['q_gpm'], t)
    _yaklasik(ind['inlet']['meridional_velocity_m_s'] / FT, b['cm0_fps'], t)
    _yaklasik(ind['outlet']['meridional_velocity_m_s'] / FT, b['cm1_fps'], t)
    _yaklasik(ind['outlet']['tangential_velocity_m_s'] / FT, b['cu1_fps'], t)
    _yaklasik(ind['outlet']['peripheral_speed_rms_m_s'] / FT,
              b['u1_fps'], t)
    _yaklasik(ind['inlet']['flow_coefficient'], b['phi'], t)


def test_sp125_67_induser_kanat(ind67):
    _, _, ind = ind67
    b = SP125_6_7['induser']
    a = KABUL['SP125_aci_derece']
    assert ind['inlet']['blade_angle_hub_deg'] == pytest.approx(
        b['theta_0h_deg'], abs=a)
    assert ind['outlet']['blade_angle_tip_deg'] == pytest.approx(
        b['theta_1t_deg'], abs=a)
    assert ind['outlet']['blade_angle_hub_deg'] == pytest.approx(
        b['theta_1h_deg'], abs=a)
    _yaklasik(ind['blade_chord_tip_m'] / IN, b['kiris_in'],
              KABUL['SP125_hiz_cap_bagil'])
    _yaklasik(ind['solidity_tip'], b['katilik'],
              KABUL['SP125_hiz_cap_bagil'])


# ===========================================================================
# SP-125 örnek 6-7 (b): çark — e_v yolu
# ===========================================================================
def test_sp125_67_cark(ind67):
    h, _, ind = ind67
    g, b = SP125_6_7['girdi'], SP125_6_7['cark']
    t = KABUL['SP125_hiz_cap_bagil']
    n = g['speed_rpm']
    u2 = math.sqrt(G_0 * g['head_ft'] * FT / g['psi'])
    d2 = 60.0 * u2 / (math.pi * n)
    _yaklasik(d2 / IN, b['d2_in'], t)
    imp = td.design_impeller(
        flow_m3_s=g['flow_gpm'] * GPM, stage_head_m=g['head_ft'] * FT,
        shaft_speed_rpm=n, impeller_diameter_m=d2,
        eye_tip_diameter_m=ind['outlet']['tip_diameter_m'],
        eye_hub_diameter_m=ind['outlet']['hub_diameter_m'],
        blade_exit_angle_deg=g['beta2_deg'], blade_count=b['z'],
        # SP-125 eş. 6-34: ΔH_çark = ΔH(1 + H_e) − ΔH_ind
        hydraulic_efficiency=1.0 / (1.0 + g['volut_kaybi']),
        inlet_tangential_velocity_m_s=ind['outlet'][
            'tangential_velocity_m_s'],
        inducer_head_m=h, vane_coefficient=g['ev'],
        exit_contraction=g['eps2'], inlet_contraction=g['eps1'],
        leakage_fraction=g['kacak_cark'])
    ex = imp['exit']
    _yaklasik(imp['impeller_flow_m3_s'] / GPM, b['q_gpm'], t)
    _yaklasik(ex['tip_speed_m_s'] / FT, b['u2_fps'], t)
    _yaklasik(ex['tangential_velocity_m_s'] / FT, b['cu2_fps'], t)
    assert ex['flow_angle_absolute_deg'] == pytest.approx(
        b['alfa2_deg'], abs=KABUL['SP125_aci_derece'])
    assert ex['flow_angle_relative_deg'] == pytest.approx(
        b['beta2_akis_deg'], abs=KABUL['SP125_aci_derece'])
    # c_m2 = (u2 − c_u2/e_v)·tanβ2 iki yakın sayının farkıdır: %1'lik c_u2
    # farkı c_m2'yi %3 oynatır → birikmiş yuvarlama toleransı.
    t3 = KABUL['SP125_kanat_boyu_bagil']
    _yaklasik(ex['meridional_velocity_m_s'] / FT, b['cm2_fps'], t3)
    _yaklasik(ex['width_m'] / IN, b['b2_in'], t3)
    _yaklasik(ex['flow_coefficient'], b['phi2'], t3)
    _yaklasik(imp['eye']['vane_inlet_width_m'] / IN, b['b1_in'], t3)
    assert round(imp['blade']['count_estimates']['sp125']) == b['z']


# ===========================================================================
# P2 — b2 çapaları
# ===========================================================================
def _rl10():
    nokta = json.loads((VERI / 'turbopump_rl10a33_design_point.json')
                       .read_text('utf-8'))['expected_outputs']
    geo = json.loads((VERI / 'turbopump_rl10a33a_geometry.json')
                     .read_text('utf-8'))['expected_outputs'][
                         'hardware_geometry']
    i = 1  # MR 5,0
    ox, fu = nokta['oxidizer_pump'], nokta['fuel_pump']
    return {
        'ox': (ox['speed_rpm'][i], ox['flow_rate_gpm'][i],
               ox['head_rise_ft'][i], geo['lox_pump_impeller_diameter_in'],
               geo['lox_pump_exit_blade_height_in']),
        'yakit_1': (fu['speed_rpm'][i], fu['flow_rate_gpm'][i],
                    fu['head_rise_ft'][i] / 2.0,
                    geo['fuel_pump_impeller_diameter_in']['stage1'],
                    geo['fuel_pump_exit_blade_height_in']['stage1']),
        'yakit_2': (fu['speed_rpm'][i], fu['flow_rate_gpm'][i],
                    fu['head_rise_ft'][i] / 2.0,
                    geo['fuel_pump_impeller_diameter_in']['stage2'],
                    geo['fuel_pump_exit_blade_height_in']['stage2']),
    }


def _b2_in(n, q, h, d2):
    return d2 * td.exit_width_ratio(specific_speed_us(n, q, h))


#: ÖLÇÜLEN SAPMA. Eski bağıntı (K = c_m2/√(2gH)) LOX'ta +%35,8, yakıt 2'de
#: +%27,3 veriyordu; kök: b2 ∝ 1/D2 ve RL10'un baş katsayısı (0,73 / 0,60)
#: uydurma pompalarının bandından (0,42-0,53) yüksek (C8, 23 Ara 2026).
RL10_B2_SAPMA = {'ox': 0.965, 'yakit_1': 1.180, 'yakit_2': 1.234}


@pytest.mark.parametrize('ad', ['ox', 'yakit_1', 'yakit_2'])
def test_b2_rl10_bagimsiz_capa(ad):
    """B1 kilidi ±%25. RL10 kalibrasyonda YOK."""
    n, q, h, d2, b2 = _rl10()[ad]
    assert _b2_in(n, q, h, d2) == pytest.approx(b2,
                                                rel=KABUL['P2_b2_bagil'])


@pytest.mark.parametrize('ad', sorted(RL10_B2_SAPMA))
def test_b2_rl10_sapmasi_kayitli_deger(ad):
    """Sapmanın kendisi izlenir: kaydedilen oran oynarsa kayıt bayattır."""
    n, q, h, d2, b2 = _rl10()[ad]
    assert _b2_in(n, q, h, d2) / b2 == pytest.approx(RL10_B2_SAPMA[ad],
                                                     abs=2e-3)


@pytest.mark.parametrize('ad', [a for a, v in POMPALAR.items()
                                if v[-1] == 'yakin'])
def test_b2_titan_bagimsiz_capa(ad):
    """Kalibrasyona girmeyen dört Titan pompası, aynı ±%25."""
    n, q, h, d2, b2, *_ = POMPALAR[ad]
    assert _b2_in(n, q, h, d2) == pytest.approx(b2,
                                                rel=KABUL['P2_b2_bagil'])


def test_b2_kalibrasyon_tablosu_capa_tablosuyla_ayni():
    """Modüldeki kalibrasyon satırları sayfadan okunan tabloyla birebir."""
    capa = sorted(v[:5] for v in POMPALAR.values() if v[-1] == 'ayni')
    modul = sorted((r[1], r[2], r[3], r[4], r[5])
                   for r in td.EXIT_WIDTH_CALIBRATION)
    assert [tuple(map(float, r)) for r in capa] == modul


# ===========================================================================
# I1 / I2 — indüser çapaları
# ===========================================================================
def test_brumfield_sabiti_kaynakla_ayni():
    """8147 ve 5055 (SP-8052 eş. 3, 7) tanımdan yeniden türer."""
    assert td._BRUMFIELD_C_US == pytest.approx(8147.0, rel=1e-3)
    k = 0.01
    s_max = 5055.0 / ((1.0 + k) ** 0.25 * math.sqrt(k))
    opt = td.brumfield_optimum_flow_coefficient(s_max)
    assert opt['blade_cavitation_number'] == pytest.approx(k, rel=5e-3)
    assert opt['flow_coefficient'] == pytest.approx(
        math.sqrt(k / (2.0 * (1.0 + k))), rel=5e-3)


def test_ampirik_npsh_sp8107():
    """SP-8107 s. 52, eş. 7: 0,931/φ^(4/9); φ = 0,1'de elle 2,5906."""
    assert td.npsh_critical_empirical_ratio(0.1) == pytest.approx(
        0.931 * 2.782559, rel=1e-6)
    assert td.npsh_critical_empirical_ratio(1.0) == pytest.approx(0.931)


@pytest.mark.parametrize('ad', sorted(INDUSERLER))
def test_induser_akis_katsayisi(ad):
    """Yayımlanan Ss ve ν'den türeyen φ_opt, yayımlanan tasarım φ'sinin ±%25'i."""
    phi, _, _, ss, nu, _, _ = INDUSERLER[ad]
    s = td.corrected_suction_specific_speed_us(ss, nu)
    assert td.brumfield_optimum_flow_coefficient(s)['flow_coefficient'] == \
        pytest.approx(phi, rel=KABUL['I1_phi_bagil'])


def test_induser_capi_j2_hidrojen():
    """J-2 LH2 indüseri 7,8 in (SP-8107 s. 52); B1 kilidi ±%20.

    Girdi yalnız Q, N, NPSH (Ss 44 200'den) ve ν; φ modelden gelir.
    """
    j = J2_LH2_INDUSER
    _, _, _, ss, nu, _, _ = INDUSERLER['j2_lh2_f']
    npsh = npsh_required_m(j['speed_rpm'], j['flow_gpm'] * GPM, ss)
    ind = td.design_inducer(
        flow_m3_s=j['flow_gpm'] * GPM, shaft_speed_rpm=j['speed_rpm'],
        npsh_available_m=npsh, hub_tip_ratio=nu, blade_count=4)
    assert ind['inlet']['tip_diameter_m'] / IN == pytest.approx(
        j['dt_in'], rel=KABUL['I1_dt_bagil'])


def _ind(**kw):
    girdi = dict(flow_m3_s=0.05, shaft_speed_rpm=9000.0,
                 npsh_available_m=8.0)
    girdi.update(kw)
    return td.design_inducer(**girdi)


def test_induser_sureklilik_ve_hatve():
    ind = _ind()
    g = ind['inlet']
    alan = math.pi / 4.0 * (g['tip_diameter_m'] ** 2
                            - g['hub_diameter_m'] ** 2)
    assert g['meridional_velocity_m_s'] * alan == pytest.approx(
        ind['flow_m3_s'], rel=1e-12)
    # sabit hatve: r·tanβ göbek, orta ve uçta aynı
    r_tan = [g[c] * math.tan(math.radians(g[a])) for c, a in (
        ('tip_diameter_m', 'blade_angle_tip_deg'),
        ('rms_diameter_m', 'blade_angle_rms_deg'),
        ('hub_diameter_m', 'blade_angle_hub_deg'))]
    assert max(r_tan) == pytest.approx(min(r_tan), rel=1e-12)
    assert ind['helix_lead_m'] == pytest.approx(math.pi * r_tan[0], rel=1e-12)
    assert ind['solidity_tip'] == pytest.approx(
        td.INDUCER_SOLIDITY_DEFAULT, rel=1e-12)


def test_induser_cikis_acisi_hatve_kurali():
    """Düşük baş → sabit hatve (r·tanβ korunur); yüksek baş → dönüş büyür."""
    a = _ind(head_m=1.0)
    assert a['outlet']['blade_angle_rule'] == 'constant_lead'
    lead = math.pi * a['outlet']['tip_diameter_m'] * math.tan(
        math.radians(a['outlet']['blade_angle_tip_deg']))
    assert lead == pytest.approx(a['helix_lead_m'], rel=1e-12)
    u1 = a['outlet']['peripheral_speed_rms_m_s']
    b = _ind(head_m=0.7 * u1 ** 2 / G_0)
    assert b['outlet']['blade_angle_rule'] == 'required_turning'
    assert (b['outlet']['blade_angle_rms_deg']
            > a['outlet']['blade_angle_rms_deg'])


def test_induser_optimum_gercekten_en_kucuk_npsh():
    """Verilen Q, N, ν'de φ_opt, aynı K ile en düşük NPSH'yi verir."""
    ind = _ind()
    k = ind['cavitation']['blade_cavitation_number']

    def npsh(phi):
        # τ = K + (1+K)φ²; u ∝ φ^{-1/3} (Q sabit)
        return (k + (1.0 + k) * phi ** 2) * phi ** (-2.0 / 3.0)
    phi = ind['inlet']['flow_coefficient']
    assert npsh(phi) < npsh(phi * 0.97)
    assert npsh(phi) < npsh(phi * 1.03)


def test_induser_npsh_dusunce_cap_buyur():
    assert (_ind(npsh_available_m=6.0)['inlet']['tip_diameter_m']
            > _ind(npsh_available_m=8.0)['inlet']['tip_diameter_m'])


def test_induser_cok_dusuk_npsh_yetersiz_der():
    ind = _ind(npsh_available_m=1.2)
    assert ind['cavitation']['suction_specific_speed_us'] > 50000
    assert ind['cavitation']['status'] == 'insufficient'
    assert any(v['field'] == 'flow_coefficient' for v in ind['validity'])


@pytest.mark.parametrize('kw, alan', [
    ({'flow_m3_s': 0.0}, 'flow_m3_s'),
    ({'npsh_available_m': -1.0}, 'npsh_available_m'),
    ({'hub_tip_ratio': 1.2}, 'hub_tip_ratio'),
    ({'blade_count': 7}, 'blade_count'),
    ({'shaft_speed_rpm': float('nan')}, 'shaft_speed_rpm'),
    ({'flow_m3_s': True}, 'flow_m3_s'),
    ({'mean_tip_diameter_m': 0.1}, 'length_to_tip_diameter'),
])
def test_induser_adli_ret(kw, alan):
    with pytest.raises(ValueError, match=alan):
        _ind(**kw)


# ===========================================================================
# P3 / P5 — kanat ve kontur
# ===========================================================================
def test_kamber_sabit_aci_log_spiral():
    """β sabit → θ = ln(r2/r1)/tanβ (kapalı form)."""
    pts = td.blade_camber(0.03, 0.06, 25.0, 25.0)
    assert pts[0] == [0.03, 0.0]
    assert pts[-1][1] == pytest.approx(
        math.log(2.0) / math.tan(math.radians(25.0)), rel=1e-9)


def test_kamber_degisken_aci_bagimsiz_integral():
    """Doğrusal β için ince orta-nokta toplamıyla kıyas."""
    r1, r2, b1, b2 = 0.03, 0.07, math.radians(15), math.radians(27)
    m = 200000
    h = (r2 - r1) / m
    top = sum(1.0 / (r * math.tan(b1 + (b2 - b1) * (r - r1) / (r2 - r1)))
              for r in (r1 + (i + 0.5) * h for i in range(m))) * h
    pts = td.blade_camber(r1, r2, 15.0, 27.0)
    assert pts[-1][1] == pytest.approx(top, rel=1e-8)


def test_meridyen_uc_noktalar_ve_alan():
    p = td.meridional_profile(0.03, 0.01, 0.06, 0.005)
    assert p['shroud_rz_m'][0] == [0.03, 0.0]
    assert p['hub_rz_m'][0] == [0.01, 0.0]
    assert p['shroud_rz_m'][-1][0] == pytest.approx(0.06, rel=1e-12)
    assert p['shroud_rz_m'][-1][1] == pytest.approx(
        td.shroud_axial_extent(0.03, 0.06), rel=1e-12)
    assert (p['hub_rz_m'][-1][1] - p['shroud_rz_m'][-1][1]
            ) == pytest.approx(0.005, rel=1e-9)
    # uç alanlar: girişte halka, çıkışta 2πr2·b2
    assert p['passage_area_m2'][0] == pytest.approx(
        math.pi * (0.03 ** 2 - 0.01 ** 2), rel=1e-12)
    assert p['passage_area_m2'][-1] == pytest.approx(
        2 * math.pi * 0.06 * 0.005, rel=1e-9)
    with pytest.raises(ValueError, match='hub < eye tip < exit'):
        td.meridional_profile(0.03, 0.04, 0.06, 0.005)


# ===========================================================================
# V1 / V2 — salyangoz
# ===========================================================================
def test_volut_kapali_form_sayisal_integralle():
    """a(θ) kapalı formu ∫c_u dA = Q·θ/2π koşulunu sağlar."""
    v = td.design_volute(
        flow_m3_s=0.05, stage_head_m=300.0, impeller_diameter_m=0.12,
        impeller_exit_width_m=0.008, exit_tangential_velocity_m_s=40.0,
        exit_flow_angle_deg=12.0)
    r3 = v['tongue_radius_m']
    for s in v['sections'][1:]:
        a, rc = s['section_radius_m'], s['center_radius_m']
        assert rc == pytest.approx(r3 + a, rel=1e-12)
        # ∫ (c_u2 r2 / r) dA, r = rc + a·cos t yerine sin dönüşümü
        m = 4000
        top = 0.0
        for i in range(m):
            t = math.pi * (i + 0.5) / m
            x = a * math.cos(t)
            top += 2.0 * (a * math.sin(t)) ** 2 / (rc + x)
        akis = 40.0 * 0.06 * top * math.pi / m
        assert akis == pytest.approx(0.05 * s['theta_deg'] / 360.0,
                                     rel=KABUL['ANALITIK_volut_bagil'])


def test_sp125_68_cift_salyangoz_ve_difuzor():
    g, b = SP125_6_7['girdi'], SP125_6_8
    t = KABUL['SP125_hiz_cap_bagil']
    v = td.design_volute(
        flow_m3_s=g['flow_gpm'] * GPM, stage_head_m=g['head_ft'] * FT,
        impeller_diameter_m=SP125_6_7['cark']['d2_in'] * IN,
        impeller_exit_width_m=SP125_6_7['cark']['b2_in'] * IN,
        exit_tangential_velocity_m_s=SP125_6_7['cark']['cu2_fps'] * FT,
        exit_flow_angle_deg=SP125_6_7['cark']['alfa2_deg'],
        velocity_coefficient=b['kv'], tongue_count=2)
    _yaklasik(v['throat_velocity_m_s'] / FT, b['c3_fps'], t)
    _yaklasik(v['sections'][-1]['area_m2'] / IN ** 2, b['a180_in2'], t)
    _yaklasik(v['throat_area_m2'] / IN ** 2, b['av_in2'], t)
    _yaklasik(v['tongue_radius_m'] / IN, b['rt_in'], t)
    _yaklasik(v['inlet_width_m'] / IN, b['b3_in'], t)
    d = td.design_conical_diffuser(
        inlet_diameter_m=b['d_giris_in'] * IN, length_m=b['L_in'] * IN,
        included_angle_deg=b['tam_aci_deg'], flow_m3_s=g['flow_gpm'] * GPM)
    _yaklasik(d['outlet_diameter_m'] / IN, b['d_cikis_in'], t)
    # süreklilik: V·(π/4)d² = Q iki uçta da
    for uc in ('inlet', 'outlet'):
        assert (d[f'{uc}_velocity_m_s'] * math.pi / 4.0
                * d[f'{uc}_diameter_m'] ** 2) == pytest.approx(
                    g['flow_gpm'] * GPM, rel=1e-12)
    # 10° SP-8109'un 7-9° bandının dışında: sayı değişmez, beyan edilir.
    assert d['validity'][0]['field'] == 'included_angle'


def test_difuzor_hat_dar_ise_cizilmez():
    d = td.design_conical_diffuser(inlet_diameter_m=0.03, flow_m3_s=0.01,
                                   outlet_diameter_m=0.02)
    assert d['status'] == 'no_diffuser_line_not_larger_than_throat'
    assert d['length_m'] == 0.0
    with pytest.raises(ValueError, match='exactly one'):
        td.design_conical_diffuser(inlet_diameter_m=0.03, flow_m3_s=0.01)


# ===========================================================================
# Pompa bütünü
# ===========================================================================
SIVI_ORNEK_OX = dict(   # "Example Liquid LOX-RP1 25kN" oksitleyici pompası
    mass_flow_kg_s=6.545655032992375, pressure_rise_Pa=6916053.198261156,
    density_kg_m3=1141.16, vapor_pressure_Pa=101325.0,
    tank_pressure_Pa=359605.52, line_pressure_drop_Pa=213482.6115)
MOTOR = dict(blade_exit_angle_deg=25.0, blade_count=6,
             hydraulic_efficiency=0.88)


@pytest.fixture(scope='module')
def ornek():
    sized = size_pump(shaft_speed_rpm=14237.508, **SIVI_ORNEK_OX)
    return sized, td.design_pump(sized, impeller_diameter_m=0.0955685544,
                                 discharge_line_diameter_m=0.032, **MOTOR)


def test_pompa_butunu_tutarli(ornek):
    sized, p = ornek
    assert p['status'] == 'designed'
    assert p['cavitation_verdicts']['agree'] is True
    imp, ind = p['impeller'], p['inducer']
    assert imp['eye']['tip_diameter_m'] == ind['outlet']['tip_diameter_m']
    assert imp['exit']['diameter_m'] == 0.0955685544
    # süreklilik: b2 · πD2 · c_m2 · ε2 = Q_çark
    e = imp['exit']
    assert (math.pi * e['diameter_m'] * e['width_m']
            * e['meridional_velocity_m_s'] * e['contraction_factor']
            ) == pytest.approx(imp['impeller_flow_m3_s'], rel=1e-12)
    # Pfleiderer yalnız yan sütundur; kullanılan sayı motorun sabitidir.
    assert imp['blade']['count_used'] == 6
    # Çıkış serbest alanı SP-8109 sınırının altına inmez
    assert e['contraction_factor'] >= td.FREE_AREA_EXIT_MIN - 1e-12
    json.dumps(p, allow_nan=False)


def _pfleiderer(n, q, h, d2, npsh_ft):
    ind = td.design_inducer(flow_m3_s=q * GPM, shaft_speed_rpm=n,
                            npsh_available_m=npsh_ft * FT)
    imp = td.design_impeller(
        flow_m3_s=q * GPM, stage_head_m=h * FT, shaft_speed_rpm=n,
        impeller_diameter_m=d2 * IN,
        eye_tip_diameter_m=ind['outlet']['tip_diameter_m'],
        eye_hub_diameter_m=ind['outlet']['hub_diameter_m'],
        inlet_tangential_velocity_m_s=ind['outlet'][
            'tangential_velocity_m_s'],
        inducer_head_m=ind['head_m'], **MOTOR)
    return imp['blade']['count_estimates']['pfleiderer']


@pytest.mark.parametrize('ad, npsh_ft', [
    pytest.param('ox', 17.0, marks=pytest.mark.xfail(strict=True, reason=(
        'B1 kilidi (band 5-12) TUTMADI: Pfleiderer z = 4,75'))),
    pytest.param('yakit_1', 132.0, marks=pytest.mark.xfail(
        strict=True, reason=(
            'B1 kilidi (band 5-12) TUTMADI: Pfleiderer z = 3,53')))])
def test_pfleiderer_rl10_bandi(ad, npsh_ft):
    """B1 P3 kilidi: z_pfleiderer 5-12 bandında. NPSH_min SP-8107 Tablo II.

    Aynı formül SP-8109 Tablo I'in 12 pompasında 3,9-9,8 verirken gerçek kanat
    sayıları 6-12'dir: formül roket pompasında kanat sayısını AZ gösterir.
    """
    n, q, h, d2, _ = _rl10()[ad]
    lo, hi = KABUL['P3_z_band']
    assert lo <= _pfleiderer(n, q, h, d2, npsh_ft) <= hi


def test_zit_kavitasyon_hukmunde_geometri_yok(ornek):
    sized, _ = ornek
    bozuk = json.loads(json.dumps(sized))
    bozuk['npsh']['margin_ratio'] = 0.8     # Nss hükmü ters çevrildi
    p = td.design_pump(bozuk, **MOTOR)
    assert p['status'] == 'withheld_contradictory_cavitation_verdicts'
    assert p['inducer'] is None and p['impeller'] is None
    assert 'contradictory' in p['withheld_reason']


def test_eksik_alan_adli_ret(ornek):
    sized, _ = ornek
    bozuk = json.loads(json.dumps(sized))
    del bozuk['pump']['stage_head_m']
    with pytest.raises(ValueError, match='stage_head_m'):
        td.design_pump(bozuk, **MOTOR)


def test_goz_carktan_buyukse_radyal_cark_yok():
    with pytest.raises(ValueError, match='no radial impeller'):
        td.design_impeller(
            flow_m3_s=0.05, stage_head_m=100.0, shaft_speed_rpm=9000.0,
            impeller_diameter_m=0.08, eye_tip_diameter_m=0.09,
            eye_hub_diameter_m=0.03, **MOTOR)


def test_uc_hizi_sinifi():
    imp = td.design_impeller(
        flow_m3_s=0.0367, stage_head_m=4989.6, shaft_speed_rpm=30250.0,
        impeller_diameter_m=7.07 * IN, eye_tip_diameter_m=0.09,
        eye_hub_diameter_m=0.03, **MOTOR)
    # RL10 yakıt çarkı 933 ft/s: 1000 ft/s'lik döküm sınırının altında
    assert imp['exit']['tip_speed_m_s'] / FT == pytest.approx(933.0, rel=0.01)
    assert imp['minimum_construction_class'] == \
        'cast_shrouded_dense_propellant'
    # SSME sınıfı tek kademe (SP-8107 Tablo II: 193 900 ft / 3): sınır aşılır
    hizli = td.design_impeller(
        flow_m3_s=16450.0 * GPM, stage_head_m=193900.0 * FT,
        shaft_speed_rpm=37400.0, impeller_diameter_m=21.65 * IN,
        eye_tip_diameter_m=0.25, eye_hub_diameter_m=0.08, **MOTOR)
    assert hizli['minimum_construction_class'] is None
    assert any(v['field'] == 'impeller_tip_speed'
               for v in hizli['validity'])


def test_verim_bandi_veri_yoksa_bos():
    assert td.published_efficiency_band(5000.0)['status'] == \
        'no_published_pump_in_window'
    b = td.published_efficiency_band(1000.0)
    assert b['status'] == 'available'
    assert b['minimum'] <= b['median'] <= b['maximum']


# ===========================================================================
# Boost pompası (B1 §1.6)
# ===========================================================================
def test_boost_kapali_bit_ayni():
    a = td.size_boosted_pump(enabled=False, **SIVI_ORNEK_OX)
    assert a['main'] == size_pump(**SIVI_ORNEK_OX)
    assert a['boost'] is None


def test_boost_acik_ana_pompa_hizlanir():
    a = td.size_boosted_pump(enabled=True, boost_pressure_ratio=4.0,
                             **SIVI_ORNEK_OX)
    tek = size_pump(**SIVI_ORNEK_OX)
    assert (a['main']['shaft_speed']['selected_rpm']
            > 2.0 * tek['shaft_speed']['selected_rpm'])
    dp = (a['boost']['inputs']['pressure_rise_Pa']
          + a['main']['inputs']['pressure_rise_Pa'])
    assert dp == pytest.approx(SIVI_ORNEK_OX['pressure_rise_Pa'], rel=1e-12)


@pytest.mark.parametrize('kw, alan', [
    ({'enabled': True}, 'boost_pressure_ratio'),
    ({'enabled': False, 'boost_pressure_ratio': 2.0}, 'disabled'),
    ({'enabled': True, 'boost_pressure_ratio': 0.9}, 'boost_pressure_ratio'),
    ({'enabled': 1}, 'enabled'),
])
def test_boost_adli_ret(kw, alan):
    with pytest.raises(ValueError, match=alan):
        td.size_boosted_pump(**kw, **SIVI_ORNEK_OX)
