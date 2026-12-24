# -*- coding: utf-8 -*-
"""V35/TURBO — ``rotor_design``: disk, mil, yatak, kritik devir, mimari.

Toleranslar ``test_v35_turbo_capalar.KABUL`` (kilitli).
"""

import json
import math
from pathlib import Path

import pytest

from hrma.analysis import blade_geometry as bg
from hrma.analysis import rotor_design as rd
from hrma.analysis import turbine_design as tt
from hrma.analysis import turbopump_design as td
from hrma.analysis.turbopump_sizing import (
    M3S_PER_GPM, M_PER_FT, M_PER_IN, size_pump)
from hrma.constants import LB_KG, PA_PER_PSI
from hrma.data.materials_db import get_material
from tests.test_v35_turbo_capalar import KABUL
from tests.test_v35_turbo_pompa import MOTOR, SIVI_ORNEK_OX, _rl10
from tests.test_v35_turbo_turbin import N_OX, N_YAKIT, ORNEK

FT, IN, GPM = M_PER_FT, M_PER_IN, M3S_PER_GPM
VERI = Path(__file__).resolve().parents[1] / 'data' / 'validation'
CELIK = get_material('steel_4340')
ALUM = get_material('al_7075_t6')
INC = get_material('inconel_718')


# ===========================================================================
# R1 — disk: kapalı form ⟷ sayısal (B1 kilidi 1e-3)
# ===========================================================================
@pytest.mark.parametrize('ri, jant', [(0.0, 0.0), (0.02, 0.0), (0.05, 0.0),
                                      (0.0, 8e7), (0.03, 8e7)])
def test_disk_kapali_form_sayisal(ri, jant):
    ro, w, rho, nu = 0.12, 3000.0, 8190.0, 0.29
    s = rd.rotating_disc_numeric(
        density_kg_m3=rho, elastic_modulus_Pa=2.0e11, poisson_ratio=nu,
        radii_m=[ri, ro], thickness_m=[0.01, 0.01], speed_rad_s=w,
        rim_stress_Pa=jant, elements=800)
    k = rd.uniform_disc_stresses(
        density_kg_m3=rho, poisson_ratio=nu, outer_radius_m=ro,
        inner_radius_m=ri, speed_rad_s=w, rim_stress_Pa=jant,
        radius_m=s['radius_m'])
    olcek = k['hoop_max_Pa']
    t = KABUL['R1_disk_bagil']
    for alan in ('radial_Pa', 'hoop_Pa'):
        for a, b in zip(s[alan], k[alan]):
            assert abs(a - b) <= t * olcek
    assert s['hoop_average_Pa'] == pytest.approx(k['hoop_average_Pa'], rel=t)


def test_disk_yakinsama_ikinci_mertebe():
    def hata(m):
        s = rd.rotating_disc_numeric(
            density_kg_m3=8000.0, elastic_modulus_Pa=2e11, poisson_ratio=0.3,
            radii_m=[0.03, 0.12], thickness_m=[0.01, 0.01],
            speed_rad_s=3000.0, elements=m)
        k = rd.uniform_disc_stresses(
            density_kg_m3=8000.0, poisson_ratio=0.3, outer_radius_m=0.12,
            inner_radius_m=0.03, speed_rad_s=3000.0,
            radius_m=s['radius_m'])
        return max(abs(a - b) for a, b in zip(s['hoop_Pa'], k['hoop_Pa']))
    assert hata(50) / hata(100) == pytest.approx(4.0, rel=0.15)


def test_disk_sp125_formulu():
    """SP-125 eş. 6-41 (K_s = 1), çark deliğinde teğetsel tepe."""
    rho, mu, ds, d2, u2 = 0.28, 0.3, 1.5, 10.0, 900.0   # lb/in3, in, ft/s
    s = rho * 1728.0 * u2 ** 2 * (3 + mu) / (576.0 * 32.174) * (
        1 + (1 - mu) / (3 + mu) * (ds / d2) ** 2)
    k = rd.uniform_disc_stresses(
        density_kg_m3=rho * 27679.904710, poisson_ratio=mu,
        outer_radius_m=d2 * IN / 2, inner_radius_m=ds * IN / 2,
        speed_rad_s=u2 * FT / (d2 * IN / 2))
    assert k['hoop_max_Pa'] / PA_PER_PSI == pytest.approx(s, rel=1e-4)


def test_es_gerilmeli_disk_sayisal():
    """SP-125 eş. 6-144 profili: σ_r = σ_θ = σ (1e-3)."""
    s0, w, rho, ro = 5.0e8, 3500.0, 8190.0, 0.12
    d = rd.constant_stress_disc(density_kg_m3=rho, speed_rad_s=w,
                                design_stress_Pa=s0, outer_radius_m=ro,
                                rim_thickness_m=0.008, points=2001)
    n = rd.rotating_disc_numeric(
        density_kg_m3=rho, elastic_modulus_Pa=2e11, poisson_ratio=0.29,
        radii_m=d['radius_m'], thickness_m=d['thickness_m'], speed_rad_s=w,
        rim_stress_Pa=s0, elements=800)
    for a, b in zip(n['radial_Pa'], n['hoop_Pa']):
        assert a == pytest.approx(s0, rel=KABUL['R1_disk_bagil'])
        assert b == pytest.approx(s0, rel=KABUL['R1_disk_bagil'])
    # SP-125 yazımı: σ = ρω²R²/(2 ln(t0/tr))
    assert rho * w ** 2 * ro ** 2 / (2 * math.log(
        d['thickness_m'][0] / 0.008)) == pytest.approx(s0, rel=1e-12)


def test_patlama_carpani_sekil38():
    """Uç noktalar şekilden; uzama ve F_d ile tekdüze artar."""
    assert rd.burst_factor(1.0, 5.0) == pytest.approx(1.0)
    assert rd.burst_factor(0.8, 1.0) == pytest.approx(0.421)
    assert rd.burst_factor(0.8, 20.0) == pytest.approx(0.827)
    e = [rd.burst_factor(0.7, x) for x in (1, 3, 8, 20)]
    f = [rd.burst_factor(x, 8) for x in (0.3, 0.5, 0.75, 0.9, 1.0)]
    assert e == sorted(e) and f == sorted(f)


def test_disk_hiz_siniri_kendi_olcutunu_saglar():
    m = rd.strength_at_temperature(INC, 900.0)
    ortak = dict(density_kg_m3=INC['density'],
                 poisson_ratio=INC['poisson_ratio'])
    lim = rd.disc_speed_limit(
        yield_strength_Pa=m['yield_strength_Pa'],
        ultimate_strength_Pa=m['ultimate_strength_Pa'],
        bore_to_rim_ratio=0.25, elongation_pct=12.0, **ortak)
    ro = 0.1
    s = rd.uniform_disc_stresses(
        outer_radius_m=ro, inner_radius_m=0.25 * ro,
        speed_rad_s=lim['rim_speed_limit_m_s'] / ro, **ortak)
    a = rd.disc_assessment(s, yield_strength_Pa=m['yield_strength_Pa'],
                           ultimate_strength_Pa=m['ultimate_strength_Pa'],
                           elongation_pct=12.0)
    assert min(a['burst_speed_ratio'] / rd.BURST_SPEED_RATIO_MIN,
               a['yield_speed_ratio'] / rd.YIELD_SPEED_RATIO_MIN) == \
        pytest.approx(1.0, rel=1e-9)
    # kanat yükü sınırı düşürür
    assert rd.disc_speed_limit(
        yield_strength_Pa=m['yield_strength_Pa'],
        ultimate_strength_Pa=m['ultimate_strength_Pa'],
        bore_to_rim_ratio=0.25, elongation_pct=12.0, rim_load_ratio=0.2,
        **ortak)['rim_speed_limit_m_s'] < lim['rim_speed_limit_m_s']


def test_patlama_ve_akma_orani_elle():
    """SP-8110 eş. 33-36, dolu disk: σ_ort = ρU²/3 (elle)."""
    rho, nu, u = 8000.0, 0.3, 400.0
    s = rd.uniform_disc_stresses(density_kg_m3=rho, poisson_ratio=nu,
                                 outer_radius_m=0.1, speed_rad_s=u / 0.1)
    ort = rho * u ** 2 / 3.0
    tepe = (3.0 + nu) / 8.0 * rho * u ** 2
    assert s['hoop_average_Pa'] == pytest.approx(ort, rel=1e-12)
    a = rd.disc_assessment(s, yield_strength_Pa=8e8,
                           ultimate_strength_Pa=1e9, elongation_pct=20.0)
    assert a['yield_speed_ratio'] == pytest.approx(math.sqrt(8e8 / ort))
    assert a['design_factor'] == pytest.approx(ort / tepe, rel=1e-12)
    fb = rd.burst_factor(ort / tepe, 20.0)
    assert a['burst_speed_ratio'] == pytest.approx(
        math.sqrt(fb * 1e9 / ort), rel=1e-12)


def test_uzama_yoksa_patlama_hukmu_yok():
    s = rd.uniform_disc_stresses(density_kg_m3=8000.0, poisson_ratio=0.3,
                                 outer_radius_m=0.1, speed_rad_s=1000.0)
    a = rd.disc_assessment(s, yield_strength_Pa=8e8,
                           ultimate_strength_Pa=1e9)
    assert a['burst_speed_ratio'] is None
    assert a['status'] == 'burst_not_evaluated'


def test_dayanim_sicaklikta():
    soguk = rd.strength_at_temperature(INC, 90.0)
    sicak = rd.strength_at_temperature(INC, 900.0)
    assert sicak['yield_strength_Pa'] < soguk['yield_strength_Pa']
    with pytest.raises(ValueError, match='derating point'):
        rd.strength_at_temperature(ALUM, 1500.0)


# ===========================================================================
# R3 / R4 — mil, yatak
# ===========================================================================
def test_sp8107_es11_burulma_ile_ayni():
    """SP-8107 eş. (11) = dolu milde burulma: N = 1,378e-5·√S·DN^1,5/√hp."""
    s_psi, dn, hp = 25000.0, 1.5e6, 3000.0
    n = 1.378e-5 * math.sqrt(s_psi) * dn ** 1.5 / math.sqrt(hp)
    d = dn / n * 1e-3
    tork = hp * rd.W_PER_HP / (n * math.pi / 30.0)
    assert 16 * tork / (math.pi * d ** 3) / PA_PER_PSI == pytest.approx(
        s_psi, rel=2e-3)


def test_mil_capi_sp8107_es10_tersi():
    r = rd.shaft_diameter(power_W=2358 * rd.W_PER_HP, speed_rpm=8753.0,
                          yield_strength_Pa=CELIK['yield_strength'],
                          propellant_class='dense')
    dn = r['critical_speed_correlation_diameter_m'] * 1e3 * 8753.0
    assert dn ** (4 / 3) / (374.0 * 2358 ** (1 / 3)) == pytest.approx(
        8753.0, rel=1e-9)
    assert r['governing'] == 'critical_speed_correlation'
    assert r['bearing_bore_m'] >= r['required_diameter_m']
    with pytest.raises(ValueError, match='propellant_class'):
        rd.shaft_diameter(power_W=1e6, speed_rpm=9000.0,
                          yield_strength_Pa=8e8, propellant_class='steam')


@pytest.mark.parametrize('dn, tip, hukum', [
    (1.9e6, 'angular_contact_ball', 'within_flown_range'),
    (2.6e6, 'angular_contact_ball', 'tested_not_flown'),
    (3.2e6, 'angular_contact_ball', 'above_demonstrated'),
    (1.7e6, 'conrad_ball', 'above_demonstrated')])
def test_yatak_dn(dn, tip, hukum):
    b = rd.bearing_assessment(0.05, dn / 50.0, tip)
    assert b['dn_mm_rpm'] == pytest.approx(dn)
    assert b['status'] == hukum
    assert b['envelope'] is None and 'ISO 15' in b['envelope_note']


# ===========================================================================
# R5 — kritik devir: kapalı formlar
# ===========================================================================
E_, RHO = 2.0e11, 7850.0


def _mil(L, d, discs=(), bearings=None, **kw):
    kw.setdefault('density_kg_m3', RHO)
    return rd.critical_speeds(
        segments=[{'length_m': L, 'diameter_m': d}], discs=list(discs),
        bearings=bearings or [{'position_m': 0.0}, {'position_m': L}],
        elastic_modulus_Pa=E_, **kw)


def test_duz_mil_iki_ucu_mesnetli():
    """ω_n = (nπ/L)²·√(EI/ρA)."""
    L, d = 0.6, 0.02
    c = _mil(L, d)
    for n, x in enumerate(c['critical_speeds_rpm'], start=1):
        w = (n * math.pi / L) ** 2 * math.sqrt(E_ * d ** 2 / (16 * RHO))
        assert x == pytest.approx(w * 30 / math.pi,
                                  rel=KABUL['ANALITIK_mil_bagil'])
    # Dunkerley: Σ1/ω_n² = Σ 1/n⁴·... = π⁴/90 → ω_D = ω1·√(90/π⁴)
    assert c['dunkerley_rpm'] / c['critical_speeds_rpm'][0] == \
        pytest.approx(math.sqrt(90.0) / math.pi ** 2, rel=2e-3)


def test_jeffcott_ve_konsol():
    d, L, m = 0.03, 0.4, 5.0
    ei = E_ * math.pi * d ** 4 / 64
    t = KABUL['ANALITIK_mil_bagil']
    c = _mil(L, d, [{'position_m': L / 2, 'mass_kg': m}],
             density_kg_m3=1e-3)
    w = math.sqrt(48 * ei / (m * L ** 3))
    assert c['critical_speeds_rpm'][0] == pytest.approx(w * 30 / math.pi,
                                                        rel=t)
    assert c['dunkerley_rpm'] == pytest.approx(w * 30 / math.pi, rel=t)
    # konsol: δ = F·a²(b + a)/(3EI)
    a = 0.1
    c = _mil(L + a, d, [{'position_m': L + a, 'mass_kg': m}],
             bearings=[{'position_m': 0.0}, {'position_m': L}],
             density_kg_m3=1e-3)
    w = math.sqrt(3 * ei / (m * a ** 2 * (L + a)))
    assert c['critical_speeds_rpm'][0] == pytest.approx(w * 30 / math.pi,
                                                        rel=t)


def test_esnek_yatakta_rijit_rotor():
    """Kısa, kalın mil + iki yay: ω = √(2k/m)."""
    k, m = 1.0e6, 20.0
    c = _mil(0.2, 0.1, [{'position_m': 0.1, 'mass_kg': m}],
             bearings=[{'position_m': 0.0, 'stiffness_N_m': k},
                       {'position_m': 0.2, 'stiffness_N_m': k}],
             density_kg_m3=1e-3)
    assert c['critical_speeds_rpm'][0] == pytest.approx(
        math.sqrt(2 * k / m) * 30 / math.pi, rel=2e-3)


def test_jiroskopik_ince_disk_yukseltir():
    disk = rd.disc_mass_properties(outer_radius_m=0.1, thickness_m=0.01,
                                   density_kg_m3=RHO)
    d = [dict(disk, position_m=0.35)]
    b = [{'position_m': 0.0}, {'position_m': 0.25}]
    a = _mil(0.35, 0.03, d, bearings=b)
    g = _mil(0.35, 0.03, d, bearings=b, gyroscopic=True)
    assert g['critical_speeds_rpm'][0] > a['critical_speeds_rpm'][0]
    assert a['dunkerley_rpm'] <= a['critical_speeds_rpm'][0]


def test_ici_bos_mil():
    """Aynı dış çapta içi boş mil: ω ∝ √(d_o² + d_i²)."""
    dolu = _mil(0.6, 0.02)['critical_speeds_rpm'][0]
    bos = rd.critical_speeds(
        segments=[{'length_m': 0.6, 'diameter_m': 0.02,
                   'inner_diameter_m': 0.015}], discs=[],
        bearings=[{'position_m': 0.0}, {'position_m': 0.6}],
        elastic_modulus_Pa=E_, density_kg_m3=RHO)['critical_speeds_rpm'][0]
    assert bos / dolu == pytest.approx(math.sqrt(1 + 0.75 ** 2), rel=1e-6)


@pytest.mark.parametrize('n, hukum', [
    (7900.0, 'subcritical'), (9000.0, 'too_close_to_critical'),
    (11000.0, 'too_close_to_critical'), (14000.0, 'supercritical'),
    (26000.0, 'too_close_to_critical')])
def test_kritik_devir_hukmu(n, hukum):
    assert rd.critical_speed_verdict(n, [10000.0, 30000.0])[
        'status'] == hukum


# ===========================================================================
# R5 — RL10 çapası (B1 kilidi ±%35)
# ===========================================================================
#: SP-8107 Şekil 3 (s. 8), RL10A-3-3 turbopompa kesiti, 200 dpi piksel; ölçek
#: yakıt çarkı D2 = 7,07 in = 409 px (LOX çarkı aynı ölçekte 4,24 in ⟷ 4,2).
PX = 7.07 * IN / 409.0
BORE_1, BORE_2 = 0.035, 0.040   # SP-8048 Tablo II: 30 000 rpm, gaz H2


def _cark(ad, npsh_ft, d_mil):
    n, q, h, d2, _ = _rl10()[ad]
    ind = td.design_inducer(flow_m3_s=q * GPM, shaft_speed_rpm=n,
                            npsh_available_m=npsh_ft * FT,
                            hub_tip_ratio=0.4)['outlet']
    dh = max(ind['hub_diameter_m'], 1.2 * d_mil)
    dt = math.sqrt(ind['tip_diameter_m'] ** 2 - ind['hub_diameter_m'] ** 2
                   + dh ** 2)
    imp = td.design_impeller(
        flow_m3_s=q * GPM, stage_head_m=h * FT, shaft_speed_rpm=n,
        impeller_diameter_m=d2 * IN, eye_tip_diameter_m=dt,
        eye_hub_diameter_m=dh, **MOTOR)
    return dict(rd.impeller_mass_properties(
        imp, bore_radius_m=d_mil / 2, density_kg_m3=ALUM['density']),
        name=ad)


def _turbin_diski(d_mil):
    """5,9 in ortalama çap, alüminyum (SP-8110 s. 9), 0,5 in genişlik."""
    return dict(rd.disc_mass_properties(
        outer_radius_m=5.9 * IN / 2, inner_radius_m=d_mil / 2,
        thickness_m=0.5 * IN, density_kg_m3=ALUM['density']), name='turbin')


def _kritik(segments, discs, bearings, **kw):
    return rd.critical_speeds(
        segments=segments, discs=discs, bearings=bearings,
        elastic_modulus_Pa=CELIK['elastic_modulus'],
        density_kg_m3=CELIK['density'], **kw)


def _rl10_yakit_cizim(yatak_k=None, **kw):
    y0 = 245.0
    e1, e2 = (_cark(a, 132.0, BORE_1) for a in ('yakit_1', 'yakit_2'))
    t = _turbin_diski(93 * PX)
    seg = [((245, 385), BORE_1, 0.0), ((385, 480), 67 * PX, 46 * PX),
           ((480, 935), 93 * PX, 70 * PX)]
    return _kritik(
        [{'length_m': (b - a) * PX, 'diameter_m': d, 'inner_diameter_m': i}
         for (a, b), d, i in seg],
        [dict(e, position_m=(y - y0) * PX) for e, y in (
            (e1, 255), (e2, 410), (t, 875), (t, 895))],
        [dict({'position_m': (y - y0) * PX},
              **({} if yatak_k is None else {'stiffness_N_m': yatak_k}))
         for y in (322, 754)], **kw), (e1, e2, t)


def _rl10_yakit_kural():
    """Varsayılan yerleşim: RL10A-3-3 tasarım noktası ``design_*`` zincirinden
    geçer; çizimden HİÇBİR boy ya da çap alınmaz (D2 ve türbin çapı yayımlı).
    """
    nokta = json.loads((VERI / 'turbopump_rl10a33_design_point.json')
                       .read_text('utf-8'))['expected_outputs']
    n, q, h, d2, _ = _rl10()['yakit_1']
    ind = td.design_inducer(flow_m3_s=q * GPM, shaft_speed_rpm=n,
                            npsh_available_m=132.0 * FT, hub_tip_ratio=0.4)
    o = ind['outlet']
    imp = td.design_impeller(
        flow_m3_s=q * GPM, stage_head_m=h * FT, shaft_speed_rpm=n,
        impeller_diameter_m=d2 * IN, eye_tip_diameter_m=o['tip_diameter_m'],
        eye_hub_diameter_m=o['hub_diameter_m'],
        inlet_tangential_velocity_m_s=o['tangential_velocity_m_s'],
        inducer_head_m=ind['head_m'], **MOTOR)
    t = nokta['turbine']
    i = 1                                       # karışım oranı 5,0
    # Hidrojen, 196,6 K: c_p = 14,3 kJ/kg·K (ideal gaz; γ = cp/(cp−R))
    R = 8314.462618 / 2.01588
    cp = 14300.0
    tur = tt.design_turbine(
        gas={'cp_J_kgK': cp, 'gamma': cp / (cp - R), 'R_J_kgK': R},
        inlet_total_temperature_K=t['inlet_total_temperature_R'][i] / 1.8,
        inlet_total_pressure_Pa=t['inlet_total_pressure_psia'][i]
        * PA_PER_PSI,
        exit_static_pressure_Pa=t['discharge_static_pressure_psia'][i]
        * PA_PER_PSI, mass_flow_kg_s=t['flow_lb_s'][i] * LB_KG,
        shaft_speed_rpm=n, architecture='pressure_compounded', stage_count=2,
        pitch_speed_m_s=math.pi * 5.9 * IN * n / 60.0)
    return rd.design_turbopump_rotor(
        speed_rpm=n, shaft_power_W=687.0 * rd.W_PER_HP,     # SP-8107 Tablo III
        pump_power_W=592.0 * rd.W_PER_HP,                   # SP-8107 Tablo II
        pump_design={'impeller': imp, 'inducer': ind, 'stage_count': 2},
        turbine_design=tur, shaft_material=CELIK, impeller_material=ALUM,
        disc_material=ALUM, disc_temperature_K=300.0,
        propellant_class='hydrogen')


#: SP-8107 Şekil 3, 400 dpi; ölçek LOX çarkı D2 = 4,2 in = 486 px. LOX mili
#: (y0, y1, dış çap, iç çap) [px]. İLK okuma çark ile yatak arasını dolu 35 mm
#: almıştı; o aralıkta mil 132/68 px içi boş kovandır (bağlama cıvatası
#: ayrı, eğilmeye katılmaz sayıldı) ve indüser hiç yüklenmemişti.
PX4 = 4.2 * IN / 486.0
LOX_MIL = ((1100, 1600, 132, 68), (1600, 1730, 162, 118),
           (1730, 2140, 190, 154))
LOX_YATAK_Y = (1677, 2083)
LOX_YATAK = {'ball_diameter_m': 42 * PX4, 'pitch_diameter_m': 222 * PX4,
             'ball_count': int(math.pi * 222 / (
                 rd.BALL_PITCH_PER_DIAMETER * 42))}


def _rl10_lox_cizim(rijit=False, **kw):
    y0 = LOX_MIL[0][0]
    n, q, h, d2, _ = _rl10()['ox']
    ind = td.design_inducer(flow_m3_s=q * GPM, shaft_speed_rpm=n,
                            npsh_available_m=17.0 * FT, hub_tip_ratio=0.4)
    e = _cark('ox', 17.0, 132 * PX4)
    kan = bg.inducer_blades(ind, thickness_m=5.0e-4, root_overlap_mm=0.0)[0]
    boy = ind['axial_length_m'] + kan['hub_extension_mm'] * 1e-3
    m_ind = ALUM['density'] * (
        math.pi / 4 * (ind['inlet']['hub_diameter_m'] ** 2
                       - (68 * PX4) ** 2) * boy
        + kan['count'] * bg.blade_volume_mm3(kan) * 1e-9)
    r2 = (ind['inlet']['tip_diameter_m'] ** 2
          + ind['inlet']['hub_diameter_m'] ** 2) / 8.0
    disli = rd.disc_mass_properties(
        outer_radius_m=143 * PX, inner_radius_m=0.0204, thickness_m=0.006,
        density_kg_m3=CELIK['density'])
    k = rd.ball_bearing_stiffness(bore_m=0.035, speed_rpm=n,
                                  envelope=LOX_YATAK)['radial_stiffness_N_m']
    yatak = [{'position_m': (y - y0) * PX4} for y in LOX_YATAK_Y]
    if not rijit:
        for y in yatak:
            y['stiffness_N_m'] = k
    return _kritik(
        [{'length_m': (b - a) * PX4, 'diameter_m': o * PX4,
          'inner_diameter_m': i * PX4} for a, b, o, i in LOX_MIL],
        [dict(e, position_m=(1307 - y0) * PX4),
         {'position_m': (1105 - y0) * PX4, 'mass_kg': m_ind,
          'polar_inertia_kg_m2': m_ind * r2,
          'diametral_inertia_kg_m2': m_ind * (r2 / 2 + boy ** 2 / 12)},
         dict(disli, position_m=(2037 - y0) * PX4)], yatak, **kw), k


def _yayim_kritik():
    return json.loads((VERI / 'turbopump_rl10a33_design_point.json')
                      .read_text('utf-8'))['expected_outputs'][
                          'shaft_critical_speeds_rpm']


def test_rl10_yakit_mili_kritik_devri():
    """65 000 rpm; mil ve yatak konumu SP-8107 Şekil 3'ten ölçülü.

    KÖR DEĞİL: önceden kararlaştırılan ASSUMED yerleşim −%51 ile kaldıktan
    SONRA (aşağıdaki xfail) çizim geometrisine geçildi. Sınıra yakındır
    (Dunkerley −%31, kiriş elemanı −%20; kilit ±%35).
    """
    c, _ = _rl10_yakit_cizim()
    assert c['dunkerley_rpm'] == pytest.approx(
        _yayim_kritik()['fuel'], rel=KABUL['R5_kritik_devir_bagil'])
    assert c['dunkerley_rpm'] <= c['critical_speeds_rpm'][0]
    assert rd.critical_speed_verdict(
        30250.0, c['critical_speeds_rpm'])['status'] == 'subcritical'


def test_rl10_yakit_mili_varsayilan_yerlesim_jiroskopik():
    """O5a: hiçbir ölçü çizimden gelmez; esnek yatak, ileri senkron dönme.

    Eski sayı −%51 idi: iki çark da konsolda, 13 mm burulma mili, rijit yatak.
    ÇEKİNCE: yatak açıklığı 105 mm (gerçekte 189 mm, araya dişli girer); bu
    kısalık yatağın esnekliğini kısmen örter (aşağıdaki xfail'ler).
    """
    c = _rl10_yakit_kural()['critical_speed']
    assert c['bearing_support'] == 'elastic'
    assert c['first_critical_gyroscopic_rpm'] == pytest.approx(
        _yayim_kritik()['fuel'], rel=KABUL['R5_kritik_devir_bagil'])


@pytest.mark.xfail(strict=True, reason=(
    'O5a nokta kütleyle TUTMADI: 39 700 rpm ⟷ 65 000 (−%39). Yayımlanan '
    'sayının hangi modelle hesaplandığı (jiroskopik etki, yatak rijitliği) '
    'PWA FR-1769\'da yazmıyor.'))
def test_rl10_yakit_mili_varsayilan_yerlesim_nokta_kutle():
    c = _rl10_yakit_kural()['critical_speed']
    assert c['critical_speeds_rpm'][0] == pytest.approx(
        _yayim_kritik()['fuel'], rel=KABUL['R5_kritik_devir_bagil'])


@pytest.mark.xfail(strict=True, reason=(
    'Çizim geometrisi + esnek yatak TUTMADI: 36 600 rpm (−%44); rijit '
    'yatakla 53 600 (−%18). LOX milinde aynı yatak modeli %5 içinde tutuyor: '
    'yakıt milinde yatak rijitliği ya da çark kütlesi (dolu göbek '
    'varsayımı; çizimde yatak çarkın İÇİNE girer) fazla sapıyor.'))
def test_rl10_yakit_mili_cizim_esnek_yatak():
    k = rd.ball_bearing_stiffness(bore_m=0.035, speed_rpm=30250.0, envelope={
        'ball_diameter_m': 40 * PX4, 'pitch_diameter_m': 215 * PX4,
        'ball_count': int(math.pi * 215 / (rd.BALL_PITCH_PER_DIAMETER * 40))})
    c, _ = _rl10_yakit_cizim(yatak_k=k['radial_stiffness_N_m'],
                             gyroscopic=True)
    assert c['critical_speeds_rpm'][0] == pytest.approx(
        _yayim_kritik()['fuel'], rel=KABUL['R5_kritik_devir_bagil'])


def test_rl10_lox_mili_kritik_devri():
    """O5b: çizim geometrisi (mil kesiti 400 dpi'de yeniden okundu), indüser
    kütlesi ve birinci ilkeden yatak rijitliği. Eski sayı +%116 idi."""
    yayim = _yayim_kritik()['oxidizer']
    for gy in (False, True):
        c, k = _rl10_lox_cizim(gyroscopic=gy)
        assert c['critical_speeds_rpm'][0] == pytest.approx(
            yayim, rel=KABUL['R5_kritik_devir_bagil'])
    assert c['dunkerley_rpm'] == pytest.approx(
        yayim, rel=KABUL['R5_kritik_devir_bagil'])
    # üç kökün payı: mil kesiti ve indüser rijit yatakta da düşürür
    r, _ = _rl10_lox_cizim(rijit=True)
    assert c['critical_speeds_rpm'][0] < r['critical_speeds_rpm'][0] < 70000.0


@pytest.mark.xfail(strict=True, reason=(
    'O5c TUTMADI: model 7,4e5 lb/in ⟷ SP-8048 §2.1.3 deneysel turbopompa '
    '0,2-1,2e5 lb/in. O sayılar başka (daha küçük, çok hızlı, hafif yüklü) '
    'bir yatağındır; aynı bölümün makaralı 1,5-2,0e6 lb/in ve "makaralı, '
    'bilyalının birkaç katı" ifadesiyle model uyumludur.'))
def test_yatak_rijitligi_sp8048_araliginda():
    k = _rl10_lox_cizim()[1]
    lo, hi = rd.BALL_STIFFNESS_PUBLISHED_N_M
    assert lo <= k <= hi


def test_rl10_donen_atalet_mertebesi():
    """BİLGİ: rotor polar ataleti 0,0776 lbf·in·s² (TM-107318) ile aynı
    mertebede (model yalnız yakıt mili, dolu göbekli çark: +%36)."""
    _, (e1, e2, t) = _rl10_yakit_cizim()
    ip = (e1['polar_inertia_kg_m2'] + e2['polar_inertia_kg_m2']
          + 2 * t['polar_inertia_kg_m2'])
    yayim = json.loads((VERI / 'turbopump_rl10a33a_geometry.json').read_text(
        'utf-8'))['expected_outputs']['rotordynamics'][
            'tp_mass_moment_of_inertia_lbf_in_s2'] * 4.4482216152605 * IN
    assert 0.5 < ip / yayim < 2.0


# ===========================================================================
# R0 — mil mimarisi
# ===========================================================================
PMP = dict(oxidizer_speed_rpm=N_OX, oxidizer_power_W=52893.66,
           fuel_speed_rpm=N_YAKIT, fuel_power_W=41676.36)


def test_mimari_varsayilani_yok():
    with pytest.raises(ValueError, match='no default'):
        rd.resolve_shafts(None, **PMP)
    with pytest.raises(ValueError, match='architecture'):
        rd.resolve_shafts('quad', **PMP)


def test_mimari_disli():
    r = rd.resolve_shafts('geared', **PMP)
    t = r['shafts'][0]
    assert t['speed_rpm'] == N_YAKIT and t['turbine']
    assert t['turbine_power_W'] == pytest.approx(94570.02)
    # örnekte oran 5,84 > 5:1 → iki dişli çifti
    assert r['gear']['ratio'] == pytest.approx(5.8365, rel=1e-3)
    assert r['gear']['status'] == 'multiple_meshes_required'
    rl10 = rd.resolve_shafts('geared', oxidizer_speed_rpm=12100.0,
                             oxidizer_power_W=1.0, fuel_speed_rpm=30250.0,
                             fuel_power_W=6.0)
    assert rl10['gear']['meshes_required'] == 1
    assert rl10['shafts'][0]['pumps'] == ['fuel']


def test_mimari_ortak_mil_ve_iki_turbopompa():
    r = rd.resolve_shafts('single_shaft', **PMP)
    assert r['shafts'][0]['speed_rpm'] == N_OX
    assert r['requires_resizing'] == ['fuel']
    assert r['shafts'][0]['turbine_power_W'] is None   # yeniden boyut şart
    r = rd.resolve_shafts('two_turbopumps', **PMP)
    assert [s['speed_rpm'] for s in r['shafts']] == [N_OX, N_YAKIT]
    assert sum(s['turbine_flow_fraction'] for s in r['shafts']) == \
        pytest.approx(1.0, rel=1e-12)


# ===========================================================================
# Rotor bütünü — sıvı örnek
# ===========================================================================
@pytest.fixture(scope='module')
def ornek_rotor():
    sized = size_pump(shaft_speed_rpm=N_OX, **SIVI_ORNEK_OX)
    pompa = td.design_pump(sized, impeller_diameter_m=0.0955685544, **MOTOR)
    turbin = tt.design_turbine(architecture='pressure_compounded',
                               stage_count=2, shaft_speed_rpm=N_OX, **ORNEK)
    girdi = dict(speed_rpm=N_OX, shaft_power_W=94570.0,
                 pump_power_W=52893.66, pump_design=pompa,
                 turbine_design=turbin, shaft_material=CELIK,
                 impeller_material=ALUM, disc_material=INC,
                 disc_temperature_K=900.0, propellant_class='dense',
                 disc_elongation_pct=12.0)
    return girdi, rd.design_turbopump_rotor(**girdi)


def test_rotor_butunu(ornek_rotor):
    girdi, r = ornek_rotor
    json.dumps(r, allow_nan=False)
    assert r['bearing']['dn_mm_rpm'] == pytest.approx(
        r['shaft']['bearing_bore_m'] * 1e3 * N_OX)
    # iki kademeli pompanın ikinci çarkı yatakların arasında
    x = {d['name']: d['position_m'] for d in r['layout']['discs']}
    b1, b2 = (b['position_m'] for b in r['layout']['bearings'])
    assert x['inducer'] < x['impeller_1'] < b1 < x['impeller_2'] < b2
    assert b2 < x['turbine_disc_1'] < x['turbine_disc_2']
    assert len(r['turbine_discs']) == 2
    assert r['mass']['rotating_total_kg'] == pytest.approx(
        sum(p['mass_kg'] for p in r['mass']['parts']))
    # yumuşak yatak kritik devri düşürür
    y = rd.design_turbopump_rotor(bearing_stiffness_N_m=2.0e7, **girdi)
    assert (y['critical_speed']['critical_speeds_rpm'][0]
            < r['critical_speed']['critical_speeds_rpm'][0])


@pytest.mark.parametrize('kw, alan', [
    ({'pump_design': {'status': 'no_radial_impeller', 'impeller': None}},
     'no impeller'),
    ({'turbine_design': {'rows': []}}, 'no rotor row'),
    ({'pump_power_W': 2e5}, 'pump_power_W'),
    ({'disc_material': {'density': 1.0}}, 'disc_material'),
    ({'disc_temperature_K': 2500.0}, 'derating'),
])
def test_rotor_adli_ret(ornek_rotor, kw, alan):
    with pytest.raises(ValueError, match=alan):
        rd.design_turbopump_rotor(**dict(ornek_rotor[0], **kw))


def test_mil_carka_sigmazsa_ret():
    imp = td.design_impeller(
        flow_m3_s=0.006, stage_head_m=300.0, shaft_speed_rpm=14000.0,
        impeller_diameter_m=0.1, eye_tip_diameter_m=0.04,
        eye_hub_diameter_m=0.012, **MOTOR)
    with pytest.raises(ValueError, match='does not fit'):
        rd.impeller_mass_properties(imp, bore_radius_m=0.01,
                                    density_kg_m3=2800.0)
