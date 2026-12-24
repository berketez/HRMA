# -*- coding: utf-8 -*-
"""C8 TURBOPOMPA ONARIMI — ölçütler: docs/.../V310/turbo-onarim/OLCUT.md.

Beklentiler yayımlanmış veriden, kapalı formdan ya da çizilen yüzeyden gelir.
OCC istemez.
"""
import math

import numpy as np
import pytest

from hrma.analysis import blade_geometry as bg
from hrma.analysis import rotor_design as rd
from hrma.analysis import turbine_design as tt
from hrma.analysis import turbopump_design as td
from hrma.analysis import turbopump_housing as th
from hrma.analysis.turbopump_sizing import M_PER_FT, M_PER_IN, M3S_PER_GPM
from hrma.constants import G_0, LB_KG, PA_PER_PSI
from hrma.data.materials_db import get_material
from tests.test_v35_turbo_capalar import (
    BTU_LB_J_KG, HP_W, KABUL, SP8110_MARK15F, f_to_k, gaz)
from tests.test_v35_turbo_pompa import MOTOR, _rl10
from tests.test_v35_turbo_turbin import _mark15f
from tests.test_v35_turbocad_kanat import (
    malzemeler, oks_birimi, oks_pompasi, turbin, yakit_birimi, yakit_pompasi)

FT, IN, GPM = M_PER_FT, M_PER_IN, M3S_PER_GPM


# ===========================================================================
# O1 — çarkın eksenel boyu
# ===========================================================================
#: SINAMA verisi, SP-8107, 400 dpi [px]: (z_örtü, r_göz, r2). Uydurmaya
#: girmez. Şekil 3 RL10A-3-3 (yakıt 1 iki yandan 164/170), Şekil 32 Mark 29.
SINAMA_CARK = {'rl10_yakit_1': (167.0, 143.0, 410.0),
               'rl10_yakit_2': (123.0, 143.0, 410.0),
               'rl10_lox': (83.0, 132.0, 243.0),
               'mark29_lh2': (197.0, 295.0, 520.0)}


def test_o1a_eksenel_boy_biri_disarida():
    """Beş uçmuş çark, her biri sırayla dışarıda: en çok ±%30."""
    C = td.IMPELLER_AXIAL_CALIBRATION
    for i, (_ad, z, e, r) in enumerate(C):
        kalan = [c for j, c in enumerate(C) if j != i]
        a, p, _ = td._fit_power_law([1 - c[2] / c[3] for c in kalan],
                                    [c[1] / c[3] for c in kalan])
        assert abs(a * (1 - e / r) ** p / (z / r) - 1.0) <= 0.30, _ad


@pytest.mark.parametrize('ad', [
    pytest.param(a, marks=pytest.mark.xfail(strict=True, reason=(
        'O1b TUTMADI: RL10 yakıt 2. çark +%32. Çizimde bu çarkın indüseri '
        'yok ve kanat giriş kenarı gözden içeridedir; örtü dudağı ötekilerden '
        'kısadır. Kural bu farkı görmez.')))
    if a == 'rl10_yakit_2' else a for a in sorted(SINAMA_CARK)])
def test_o1b_eksenel_boy_sinama(ad):
    z, e, r = SINAMA_CARK[ad]
    assert td.shroud_axial_extent(e, r) == pytest.approx(z, rel=0.30)


@pytest.mark.parametrize('ad, npsh, olcu_mm', [('ox', 17.0, 75.3),
                                               ('yakit_1', 132.0, 80.2)])
def test_o1c_rl10_pompa_boyu(ad, npsh, olcu_mm):
    """İndüser girişi – çark arkası; eski kural yakıtta +%45 idi."""
    n, q, h, d2, _ = _rl10()[ad]
    ind = td.design_inducer(flow_m3_s=q * GPM, shaft_speed_rpm=n,
                            npsh_available_m=npsh * FT, hub_tip_ratio=0.4)
    o = ind['outlet']
    imp = td.design_impeller(
        flow_m3_s=q * GPM, stage_head_m=h * FT, shaft_speed_rpm=n,
        impeller_diameter_m=d2 * IN, eye_tip_diameter_m=o['tip_diameter_m'],
        eye_hub_diameter_m=o['hub_diameter_m'],
        inlet_tangential_velocity_m_s=o['tangential_velocity_m_s'],
        inducer_head_m=ind['head_m'], **MOTOR)
    boy = (ind['axial_length_m'] + imp['meridional_profile']['axial_extent_m']
           + rd.IMPELLER_WALL_PER_DIAMETER * d2 * IN)
    assert boy * 1e3 == pytest.approx(olcu_mm, rel=0.20)


def test_eksenel_boy_aralik_disi_soylenir():
    imp = td.design_impeller(
        flow_m3_s=0.002, stage_head_m=300.0, shaft_speed_rpm=14000.0,
        impeller_diameter_m=0.14, eye_tip_diameter_m=0.03,
        eye_hub_diameter_m=0.010, **MOTOR)
    assert any(v['field'] == 'axial_extent' and v['status'] == 'extrapolated'
               for v in imp['validity'])


# ===========================================================================
# O2 — sarım ve açı
# ===========================================================================
@pytest.fixture(scope='module', params=['yakit', 'oks'])
def pompa(request):
    return yakit_pompasi() if request.param == 'yakit' else oks_pompasi()


def test_o2_aci_sismez_ve_sarim_meridyenden(pompa):
    imp = pompa['impeller']
    e = imp['eye']
    k = bg.impeller_blades(imp, span_overlap=(0.0, 0.0), stations=17)[0]
    s_rms = ((e['rms_diameter_m'] - e['hub_diameter_m'])
             / (e['tip_diameter_m'] - e['hub_diameter_m']))
    s = [q['span'] for q in k['span_info']]
    # O2a: ortalama akış çizgisinde doğrusaldan sapma yok
    assert abs(np.interp(s_rms, s, [q['mid_bulge_deg']
                                    for q in k['span_info']])) <= 0.5
    # O2b: çizilen yüzeyden tepe açı
    b2 = imp['blade']['angle_exit_deg']
    for iv, q in enumerate(k['span_info']):
        c = 0.5 * (k['sides']['pressure'][:, iv]
                   + k['sides']['suction'][::-1, iv])
        dm = np.hypot(np.diff(c[:, 0]), np.diff(c[:, 1]))
        b = np.degrees(np.arctan2(dm, 0.5 * (c[1:, 1] + c[:-1, 1])
                                  * np.abs(np.diff(c[:, 2]))))
        assert b[4:].max() <= max(q['beta_inlet_deg'], b2) + 6.0


def test_meridyen_kamber_iki_bagimsiz_yolla():
    """Eksenel boy ~0 iken radyal integral (``blade_camber``) ile aynı; genel
    durumda scipy'nin ODE çözümüyle aynı."""
    a = td.meridional_camber(0.03, 0.06, 1e-7, 15.0, 27.0,
                             leading_edge_fraction=0.0)
    b = td.blade_camber(0.03, 0.06, 15.0, 27.0)
    assert a['wrap_rad'] == pytest.approx(b[-1][1], rel=1e-4)
    from scipy.integrate import quad
    r1, r2, ze = 0.015, 0.05, 0.02
    r = lambda t: (1 - t * t) * r1 + t * t * r2                    # noqa: E731
    hiz = lambda t: math.hypot(2 * t * (r2 - r1), 2 * (1 - t) * ze)  # noqa
    M = quad(hiz, 0.04, 1.0)[0]

    def f(t):
        y = quad(hiz, 0.04, t)[0] / M
        return hiz(t) / (r(t) * math.tan(math.radians(13 + 12 * y)))
    c = td.meridional_camber(r1, r2, ze, 13.0, 25.0)
    assert c['wrap_rad'] == pytest.approx(quad(f, 0.04, 1.0)[0], rel=1e-5)


# ===========================================================================
# O3 — kanat kalınlığı
# ===========================================================================
def test_o3_kalinlik_dagilimi_ve_serbest_alan(pompa):
    b = pompa['impeller']['blade']
    assert b['thickness_exit_m'] >= b['thickness_inlet_m'] > 0.0
    assert b['free_area_inlet'] >= 0.80 - 1e-12
    assert b['free_area_exit'] >= 0.85 - 1e-12
    assert pompa['impeller']['exit']['contraction_factor'] == \
        b['free_area_exit']
    # örnekte ikisi de dökülemeyecek kadar ince: adlı uyarı
    assert b['thickness_inlet_m'] < td.BLADE_CASTABLE_MIN_M == 0.030 * IN
    n = [v for v in pompa['impeller']['validity']
         if v['status'] == 'below_castable_minimum']
    assert len(n) == 1 and 'additive' in n[0]['message']


def test_o3_kalin_kanatta_dokum_uyarisi_yok():
    imp = td.design_impeller(
        flow_m3_s=0.18, stage_head_m=666.0, shaft_speed_rpm=8753.0,
        impeller_diameter_m=10.2 * IN, eye_tip_diameter_m=0.17,
        eye_hub_diameter_m=0.05, **MOTOR)
    assert not [v for v in imp['validity']
                if v['status'] == 'below_castable_minimum']


def test_sp8109_es22_on_hesap_kalinligi():
    """Boyutlu bağıntı elle: t = 0,087·b2·u2·sinβ/√σ (in, ft/s, psi)."""
    ortak = dict(flow_m3_s=0.18, stage_head_m=666.0, shaft_speed_rpm=8753.0,
                 impeller_diameter_m=10.2 * IN, eye_tip_diameter_m=0.17,
                 eye_hub_diameter_m=0.05, **MOTOR)
    imp = td.design_impeller(blade_allowable_stress_Pa=20000.0 * PA_PER_PSI,
                             **ortak)
    u = math.pi * 10.2 / 12.0 * 8753.0 / 60.0
    t = (0.087 * imp['exit']['width_m'] / IN * u
         * math.sin(math.radians(25.0)) / math.sqrt(20000.0))
    assert imp['blade']['thickness_pressure_load_m'] / IN == pytest.approx(
        t, rel=1e-9)
    assert td.design_impeller(**ortak)['blade'][
        'thickness_pressure_load_m'] is None


# ===========================================================================
# O4 — dönen kütle ve ortak yerleşim
# ===========================================================================
def test_o4_mil_boyu_ve_yatak_araligi_cizimle_ayni():
    u, _p, _t, r = yakit_birimi()
    mil = next(q for q in u['parts'] if q['name'] == 'fuel_shaft')
    assert mil['dims']['length_mm'] == pytest.approx(
        r['layout']['length_m'] * 1e3, rel=1e-6)
    assert u['stations_mm']['bearing_span'] == pytest.approx(
        r['layout']['bearing_span_m'] * 1e3, rel=1e-6)


def test_o4_induser_gobegi_halkadir():
    """Göbek hacmi mille birlikte iki kez sayılmaz."""
    u, p, t, r = yakit_birimi()
    ind = p['inducer']
    hub, seat = (ind['inlet']['hub_diameter_m'],
                 r['shaft']['pump_seat_diameter_m'])
    rho = get_material('al_7075_t6')['density']
    boy = next(q['length_m'] for q in r['layout']['parts']
               if q['name'] == 'inducer')
    dolu = rho * math.pi / 4 * hub ** 2 * boy
    halka = rho * math.pi / 4 * (hub ** 2 - seat ** 2) * boy
    m = next(q['mass_kg'] for q in r['mass']['parts']
             if q['name'] == 'inducer')
    k = bg.inducer_blades(ind, thickness_m=p['impeller']['blade'][
        'thickness_m'], root_overlap_mm=0.0, points=161)[0]
    kanat = rho * k['count'] * bg.blade_volume_mm3(k) * 1e-9
    assert m == pytest.approx(halka + kanat, rel=1e-9)
    assert m < dolu + kanat


def test_kanat_hacmi_kutuda_tam():
    """``blade_volume_mm3``: köşeleri belli dilimde kapalı form."""
    r = np.linspace(10.0, 14.0, 5)
    x = np.linspace(0.0, 3.0, 401)
    a = np.linspace(-0.05, 0.05, 401)

    def g(xs, ts):
        return np.stack([np.stack([xs, np.full(len(xs), q), ts], -1)
                         for q in r], 1)
    k = bg._blade('x', {
        'pressure': g(x, np.full(401, a[-1])),
        'te': g(np.full(401, 3.0), a[::-1]),
        'suction': g(x[::-1], np.full(401, a[0])),
        'le': g(np.zeros(401), a[::-1])}, 1)
    assert bg.blade_volume_mm3(k) == pytest.approx(
        0.5 * (14.0 ** 2 - 10.0 ** 2) * 0.1 * 3.0, rel=1e-5)


def test_turbin_kanadi_kutlesi_cizilen_kesitten():
    t = turbin()
    r = yakit_birimi()[3]
    geo = t['rows'][1]
    A = bg.impulse_profile(geo['inlet_angle_deg'], geo['exit_angle_deg'],
                           geo['chord_m'], geo['pitch_m'])['area']
    assert A / geo['chord_m'] ** 2 == pytest.approx(0.28, abs=0.03)
    assert r['turbine_discs'][0]['blade_section_area_m2'] == pytest.approx(A)


# ===========================================================================
# O5 — yatak rijitliği (kapalı form ve sınırlar)
# ===========================================================================
def test_hertz_katsayisi_kuresel_temasta_kapali_form():
    """Daireye yakın temas: Q = (4/3)·E*·√R_eş·δ^1,5, R_eş = 2/Σρ."""
    R, es = 5e-3, 1.1e11
    # eksenel yönde eğrilik 0,98/R: elips oranı ~1,01
    K = rd._hertz_point_coefficient(R, R, 50.0 * R, es)
    assert K == pytest.approx(
        4.0 / 3.0 * es * math.sqrt(2.0 * R / 1.98), rel=1e-3)


def test_yatak_rijitligi_durgun_sinir():
    """Devir → 0: k_r = (Z/2)·cos²α·1,5·K^{2/3}·Q^{1/3} (ön yük dengesi)."""
    z = {'ball_diameter_m': 8e-3, 'pitch_diameter_m': 0.05, 'ball_count': 14}
    s = rd.ball_bearing_stiffness(bore_m=0.035, speed_rpm=1.0, envelope=z,
                                  preload_N=5.0)
    f, D = rd.BALL_RACE_CURVATURE, 8e-3
    g = D * math.cos(math.radians(15.0)) / 0.05
    es = 2.0e11 / (2 * (1 - 0.09))
    Ki, Ko = (rd._hertz_point_coefficient(D / 2 * q, D / 2, f * D, es)
              for q in (1 - g, 1 + g))
    K = (Ki ** (-2 / 3) + Ko ** (-2 / 3)) ** -1.5
    a = math.radians(15.0)
    Q = 5.0 / (14 * math.sin(a))
    # küçük ön yükte temas açısı başlangıç açısıdır
    elle = 7.0 * math.cos(a) ** 2 * 1.5 * K ** (2 / 3) * Q ** (1 / 3)
    assert s['radial_stiffness_N_m'] == pytest.approx(elle, rel=0.06)
    assert s['inner_contact_load_N'] == pytest.approx(
        s['outer_contact_load_N'], rel=1e-3)


def test_yatak_rijitligi_devirle_duser_on_yukle_artar():
    k = [rd.ball_bearing_stiffness(bore_m=0.02, speed_rpm=n)[
        'radial_stiffness_N_m'] for n in (1e3, 4e4, 8.3e4)]
    assert k[0] > k[1] > k[2]
    p = [rd.ball_bearing_stiffness(bore_m=0.02, speed_rpm=8.3e4, preload_N=q)[
        'radial_stiffness_N_m'] for q in (150.0, 267.0, 600.0)]
    assert p == sorted(p)
    with pytest.raises(ValueError, match='envelope'):
        rd.ball_bearing_stiffness(bore_m=0.055, speed_rpm=1e4)


def test_ornek_rotorda_esnek_yatak_yazilir():
    c = yakit_birimi()[3]['critical_speed']
    assert c['bearing_support'] == 'elastic'
    assert c['critical_speeds_rpm'][0] < c['rigid_support_critical_rpm']
    assert 'SP-8048' in c['bearing_stiffness_source']


@pytest.mark.parametrize('bore, hub, burulma, yonetir', [
    (0.030, 0.060, 0.010, 'bending_stiffness_ratio'),
    (0.030, 0.015, 0.010, 'impeller_hub'),
    (0.030, 0.060, 0.025, 'torsion')])
def test_pompa_oturma_capi(bore, hub, burulma, yonetir):
    d = rd.pump_seat_diameter(torsion_diameter_m=burulma, bearing_bore_m=bore,
                              hub_diameter_m=hub)
    assert d['governing'] == yonetir
    assert burulma <= d['diameter_m'] <= min(bore, hub)
    with pytest.raises(ValueError, match='hub'):
        rd.pump_seat_diameter(torsion_diameter_m=0.02, bearing_bore_m=0.03,
                              hub_diameter_m=0.015)


@pytest.mark.parametrize('ad', ['ox', 'yakit_1', 'yakit_2'])
def test_o6a_b2_tasarim_yolundan(ad):
    """b2 bağıntının kendisinden değil ``design_impeller`` ÇIKTISINDAN okunur
    (ilk mutasyon koşusunda bu yol bekçisizdi)."""
    n, q, h, d2, b2 = _rl10()[ad]
    imp = td.design_impeller(
        flow_m3_s=q * GPM, stage_head_m=h * FT, shaft_speed_rpm=n,
        impeller_diameter_m=d2 * IN, eye_tip_diameter_m=0.5 * d2 * IN,
        eye_hub_diameter_m=0.2 * d2 * IN, **MOTOR)
    assert imp['exit']['width_m'] / IN == pytest.approx(
        b2, rel=KABUL['P2_b2_bagil'])


# ===========================================================================
# O6 — türbin verisinin enerji dengesi
# ===========================================================================
#: NASA SP-8107 (1974) Tablo III, s. 5: (T °F, p psia, PR, ṁ lb/s, η %, hp,
#: U ft/s, kademe, gaz).
TABLO_III = {
    'h1_mark3': (1200, 622, 17.7, 18.0, 70.2, 4141, 1290, 2, 'lox_rp1'),
    'ma5s_mark4': (1075, 692, 25.0, 9.73, 46.3, 1663, 995, 2, 'lox_rp1'),
    'f1_mark10': (1450, 920, 16.4, 171.8, 60.5, 52900, 840, 1, 'lox_rp1'),
    'j2_ox_15o': (760, 89.5, 2.5, 5.0, 48.4, 2358, 590, 1, 'lox_lh2'),
    'j2_yakit_15f': (1200, 657, 7.3, 7.0, 60.1, 7977, 1480, 1, 'lox_lh2')}


def _enerji(ad):
    """(tablonun gücünden geri hesaplanan η %, izentropik iş J/kg)."""
    t, p, pr, m, _e, hp, *_r, gz = TABLO_III[ad]
    dh = tt.gas_state(gaz(gz, t), f_to_k(t), p * PA_PER_PSI,
                      p / pr * PA_PER_PSI)['isentropic_work_J_kg']
    return 100.0 * hp * HP_W / (m * LB_KG * dh), dh


@pytest.mark.parametrize('ad', ['f1_mark10', 'j2_yakit_15f'])
def test_o6_enerji_dengesi_kapanan_satirlar(ad):
    """Yöntemin kendisi: iki satırda güç = ṁ·Δh·η %7 içinde kapanır."""
    assert _enerji(ad)[0] == pytest.approx(TABLO_III[ad][4], rel=0.07)


def test_o6b_j2_oksitleyici_gucu_veri_celiskisi():
    """Tablo gücü kendi debi ve veriminin verdiğinden ≥ %10 fazla."""
    geri = _enerji('j2_ox_15o')[0]
    assert geri / TABLO_III['j2_ox_15o'][4] - 1.0 > 0.10
    # gereken debi, seri bağlı yakıt türbininin debisini aşmaz
    gereken = 5.0 * geri / 48.4
    assert 5.0 < gereken < TABLO_III['j2_yakit_15f'][3]


def test_o6b_mark3_hiz_orani_veri_celiskisi():
    """U/C0 = 0,42 (SP-8110) tablonun kendi U, güç, debi ve verimiyle
    bağdaşmaz; modelin 0,51'i bağdaşır (η: SP-8110 %62,5)."""
    geri, dh = _enerji('h1_mark3')
    assert geri == pytest.approx(62.5, rel=0.03)        # Δh doğru
    dh42 = (math.sqrt(2.0) * 1290 * FT / 0.42) ** 2 / 2.0
    eta42 = 100 * 4141 * HP_W / (18.0 * LB_KG * dh42)
    assert eta42 / 62.5 - 1.0 < -0.10


@pytest.mark.xfail(strict=True, reason=(
    'O6b Mark 4 İÇİN TUTMADI: yayım kendi içinde %8 kapanıyor, yani düşük '
    'verim GERÇEK; model %67, yayım %46. SP-8107 s. 87: MA-5 destek '
    'motorunun türbini deneyde tasarımın altında kaldı. Küçük türbin kaybı '
    '(uç, ikincil, yüzey) modelde yok.'))
def test_o6b_mark4_verimi():
    assert abs(_enerji('ma5s_mark4')[0] / 46.3 - 1.0) >= 0.10


def test_o6c_ikinci_rotor_yayimlanmis_reaksiyonla():
    """SP-8110 Tablo VII: rotorlarda ve statorda (0 + 85 + 53)/1214 = %11,4."""
    d = _mark15f(reaction_fraction=(85.0 + 53.0) / (479 + 597 + 85 + 53),
                 reaction_split=(0.0, 85.0 / 138.0, 53.0 / 138.0))
    assert d['rows'][3]['height_exit_m'] / IN == pytest.approx(
        SP8110_MARK15F['sonuc']['h_rotor2_in'],
        rel=KABUL['T15F_kanat_boyu_bagil'])


def test_uc_boslugu_carpani():
    """Şekil 29 okumaları ve sınırları; uzun kanatta tam 1."""
    f = tt.tip_clearance_factor
    assert f(0.05)['factor'] == 1.0
    kisa = f(0.0075 * IN / 0.118)
    assert kisa['factor'] * (1 - 0.0165) == pytest.approx(0.805, abs=0.005)
    assert kisa['status'] == 'within_published_data'
    assert f(1e-3)['status'] == 'extrapolated'
    t = turbin()
    assert t['efficiency']['total_to_static'] == pytest.approx(
        t['efficiency']['diagram'] * t['efficiency']['machine']
        * t['efficiency']['partial_admission']
        * t['efficiency']['tip_clearance']['factor'])


# ===========================================================================
# O7 — mil keçesi
# ===========================================================================
@pytest.mark.parametrize('kur', [yakit_birimi, oks_birimi])
def test_o7_labirent_boslugu_ve_sizinti(kur):
    u, p = kur()[:2]
    alt = 0.5 * 0.010 * IN * 1e3                # SP-8121 Şekil 45
    assert u['clearances_mm']['shaft_seal'] >= alt - 1e-12
    z = u['shaft_seal_leakage']
    # elle: Q = φ·π·D·c·√(2Δp/ρ)
    s = next(q for q in u['parts'] if q['name'].endswith('labyrinth_sleeve'))
    A = math.pi * s['dims']['outer_diameter_mm'] * alt * 1e-6
    f = p['fluid']
    pd = {'fuel': 77.22311086408682e5, 'ox': 72.7565871826151e5}[u['unit']]
    q = A * math.sqrt(2 * (pd - 101325.0) / f['density_kg_m3'])
    assert z['leakage_m3_s'] == pytest.approx([0.36 * q, 0.52 * q], rel=1e-9)
    assert z['fraction_of_pump_flow'][1] == pytest.approx(
        0.52 * q / f['flow_m3_s'], rel=1e-9)
    assert any(w['code'] == 'warn.turbocad.shaft_seal_leakage'
               for w in u['warnings'])


def test_o7_akiskan_yoksa_sizinti_bos():
    p = dict(oks_pompasi())
    p.pop('fluid')
    d = rd.shaft_diameter(power_W=52893.66, speed_rpm=14237.5,
                          yield_strength_Pa=get_material('steel_4340')[
                              'yield_strength'], turbine_overhung=False)
    u = th.turbopump_unit(
        p, unit='ox', prefix='TO', materials=malzemeler(), shaft={
            'bearing_bore_m': d['bearing_bore_m'],
            'pump_seat_diameter_m': d['torsion_diameter_m']},
        discharge_pressure_Pa=72.7e5, inlet_pressure_Pa=3.6e5)
    assert u['shaft_seal_leakage']['status'] == 'not_evaluated'


def test_labirent_dis_adimi_sp8121():
    """Diş adımı çapsal boşluğun ~10 katı (Şekil 45)."""
    c = 0.127
    p = th._labyrinth(0.0, 25.4, 10.0, 12.0, c)
    tepe = sorted({q[0] for q in p if q[1] == 12.0 and q[0] not in (0, 25.4)})
    adim = [b - a for a, b in zip(tepe[::2], tepe[2::2])]
    assert all(a == pytest.approx(20 * c, rel=0.05) for a in adim)
    assert min(q[1] for q in p[2:-1]) >= 11.0 - 1e-9


def test_supurulen_alan_donel_olmayan_kesmeyle_kuculmez():
    """Kafesin bilya cebi yalnız kendi açısındadır: süpürülen alan dolu
    halkadır. Cep alanı düşülünce çakışma denetimi kafesi eksik görüyordu."""
    u = yakit_birimi()[0]
    P = th.meridional_polygons(u)
    k = next(q for q in u['parts'] if q['name'] == 'fuel_bearing_1_cage')
    pr = np.array(k['geometry']['steps'][0]['profile'])
    assert P[k['id']].area == pytest.approx(
        np.ptp(pr[:, 0]) * np.ptp(pr[:, 1]), rel=1e-9)


def test_asinma_halkasi_yayin_disi_boslukta_uyarir():
    u = yakit_birimi()[0]
    w = [x for x in u['warnings']
         if x['code'] == 'warn.turbocad.wear_ring_clearance']
    assert len(w) == 1
    assert w[0]['params']['clearance_um'] < w[0]['params']['published_min_um']


def test_baslik_sabitleri_tek_kaynak():
    """Çizim ve rotor aynı kuralı aynı yerden okur."""
    assert th.BEARING_61900 is rd.BEARING_61900
    assert bg.IMPELLER_LE_FRACTION == td.IMPELLER_LE_FRACTION
    assert th.RIM_MARGIN_MM == rd.DISC_RIM_MARGIN_M * 1e3
    assert G_0 > 0
