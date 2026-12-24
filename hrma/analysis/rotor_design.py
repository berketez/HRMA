# -*- coding: utf-8 -*-
"""Turbopompa rotoru — mil mimarisi, disk, mil çapı, yatak DN, kritik devir.

R0 mil mimarisi     ``resolve_shafts``          (varsayılan YOK, seçim şart)
R1 dönen disk       ``uniform_disc_stresses``, ``constant_stress_disc``,
                    ``rotating_disc_numeric``, ``disc_assessment``,
                    ``disc_speed_limit``
R3 mil çapı         ``shaft_diameter``
R4 yatak            ``bearing_assessment``, ``ball_bearing_stiffness``
R5 kritik devir     ``critical_speeds`` (kiriş sonlu elemanı + Dunkerley)
R6 yerleşim         ``inboard_bearing_layout``  (ASSUMED boy kuralları)
R7 kütle            ``impeller_mass_properties``, ``disc_mass_properties``

Tasarım belgesi: ``docs/tasarim/kapsam-turbo/B1_tasarim.md`` §1.5.

Kaynaklar
---------
[SP-8100] NASA SP-8100, "Liquid Rocket Engine Turbopump Gears" (1974).
[SP-8048] NASA SP-8048, "Liquid Rocket Engine Turbopump Bearings" (1971).
[SP-8107] NASA SP-8107, "Turbopump Systems for Liquid Rocket Engines" (1974).
[SP-8109] NASA SP-8109 (1973); [SP-8110] NASA SP-8110 (1974);
[SP-125]  Huzel & Huang, NASA SP-125 (1967).
Timoshenko & Goodier, "Theory of Elasticity", 3. bs., Böl. 4 (dönen disk
kapalı formu; kitap bu kulvarda açılmadı, formül denge + uygunluktan testte
bağımsız sayısal çözümle doğrulanır).
NASA SP-8101 (mil ve kaplinler) elde DEĞİL: "kaynak doğrulanmadı", ondan
sayı alınmadı.

Yapılmayan: yatak sönümü, dengesizlik yanıtı, kararlılık, sızdırmazlık,
eksenel itki, yatak ömrü, dişli boyutlandırması (``NOT_MODELLED``).
"""

import math
from typing import Dict, List, Optional, Sequence

import numpy as np
from scipy.linalg import eigh, solve
from scipy.optimize import brentq
from scipy.special import ellipe, ellipk

from hrma.constants import G_0, IN_M, LB_KG
from hrma.analysis import blade_geometry as bg
from hrma.analysis.turbopump_design import IMPELLER_LE_FRACTION as LE_F
from hrma.analysis._input_guards import (
    require_non_negative, require_positive, require_whole_number)

__all__ = [
    'SHAFT_ARCHITECTURES', 'resolve_shafts', 'uniform_disc_stresses',
    'rotating_disc_numeric', 'constant_stress_disc', 'burst_factor',
    'strength_at_temperature', 'disc_assessment', 'disc_speed_limit',
    'shaft_diameter', 'pump_seat_diameter', 'shaft_in_spinner_m',
    'bearing_assessment', 'bearing_envelope',
    'ball_bearing_stiffness', 'critical_speeds',
    'critical_speed_verdict', 'inboard_bearing_layout',
    'disc_mass_properties', 'impeller_mass_properties',
    'design_turbopump_rotor', 'NOT_MODELLED',
]

W_PER_HP = 550.0 * 0.3048 * 4.4482216152605   # ft·lbf/s -> W (tanım)

SHAFT_ARCHITECTURES = ('geared', 'single_shaft', 'two_turbopumps')
#: Tek dişli çiftinde en büyük oran 5:1 [SP-8100 §2.1.1, s. 9].
GEAR_RATIO_PER_MESH_MAX = 5.0

#: Disk ölçütleri [SP-8110 §3.4.4.1.2.1, s. 109]: patlama ≥ 1,20 ve akma ≥
#: 1,05 x azami tasarım devri.
BURST_SPEED_RATIO_MIN = 1.20
YIELD_SPEED_RATIO_MIN = 1.05
#: Şekil 38 (s. 59) sayısallaştırması: F_d -> (F_b @ %1 uzama, @ %20 uzama);
#: eğriler ln(uzama)'da doğrudur. Okuma belirsizliği ±0,02.
_BURST_FACTOR = {
    1.00: (1.000, 1.000), 0.95: (0.809, 0.956), 0.90: (0.637, 0.902),
    0.85: (0.521, 0.853), 0.80: (0.421, 0.827), 0.70: (0.291, 0.804),
    0.60: (0.219, 0.779), 0.50: (0.170, 0.771), 0.40: (0.141, 0.763),
    0.30: (0.116, 0.751)}

#: Mil: emniyet 1,5; değişken burulma payı %5 [SP-8110 §3.4.4.2, s. 111].
SHAFT_SAFETY_FACTOR = 1.5
SHAFT_ALTERNATING_TORQUE = 0.05
#: Kritik devir sınırlı (konsol türbinli) mil bağıntısı K_DN
#: [SP-8107 eş. 10, s. 58]: (mildeki pompa sayısı, itici) -> K.
K_DN = {(1, 'hydrogen'): 325.0, (1, 'dense'): 374.0, (2, 'dense'): 478.0}
#: Pompa oturma çapı / yatak iç çapı. Konsol pompanın kritik devri burulmadan
#: değil bu kesitin eğilme rijitliğinden belirlenir. NASA SP-8107 kesitlerinden
#: okundu (400 dpi): J-2 LOX Şekil 1: 1,66 in / 60 mm = 0,70; F-1 Şekil 6:
#: 3,6 in / 130 mm = 0,70 (yatak çapları SP-8048 Tablo II). SINAMA (kuralda
#: yok): RL10A-3-3 Şekil 3 yakıt 0,79, LOX 0,83.
PUMP_SEAT_PER_BORE = 0.70
#: Çark ve indüser göbeğinde mil dışında kalan en az et [m] (ASSUMED).
HUB_WALL_MIN_M = 0.5e-3
#: Yatak iç çapı 5 mm katına YUKARI yuvarlanır (ASSUMED; SP-8048 Tablo II'nin
#: bütün turbopompa yatakları 5 mm katıdır).
BEARING_BORE_STEP_M = 0.005

#: DN sınırları [SP-8048 Tablo III, s. 12]: (uçan en yüksek, denenen en
#: yüksek), mm·rpm. 3,0e6 üstü ön deneysiz kullanılmaz [§3, s. 31].
DN_LIMITS = {
    'conrad_ball': (1.6e6, 1.6e6),
    'angular_contact_ball': (2.05e6, 3.0e6),
    'cylindrical_roller': (1.6e6, 1.6e6),
}
#: Kullanılmış iç çap aralığı 8-170 mm [SP-8048 §2.1.5, s. 14].
BEARING_BORE_RANGE_M = (0.008, 0.170)

#: Kritik devir payı: çalışma devri hiçbir kritik devrin ±%20'sinde olmaz
#: [SP-8109 §3.2.1.1, s. 63; SP-8110 §2.5.1.2]; mümkünse azami devir en
#: düşük kritik devrin %80'ini geçmez [SP-8110 §3.5.1.2, s. 116].
CRITICAL_SPEED_SEPARATION = 0.20

#: 61900 dizisi: iç çap -> (dış çap, genişlik) [mm]. 10–35 mm: Emerson Bearing
#: 61900 tablosu; 40 mm: SKF/Schaeffler 61908 ürün sayfası (22 Ara 2026).
#: ISO 15 metni elde değildir: "kaynak doğrulanmadı (birincil)".
BEARING_61900 = {10: (22, 6), 12: (24, 6), 15: (28, 7), 17: (30, 7),
                 20: (37, 9), 25: (42, 9), 30: (47, 9), 35: (55, 10),
                 40: (62, 12)}
#: Bilya düzeni (ASSUMED; yatak üreticisi belirler): çap / radyal kesit ve
#: bilyalar arası çevresel adım / bilya çapı.
BALL_PER_SECTION = 0.55
BALL_PITCH_PER_DIAMETER = 1.35
#: Bilyalı yatak rijitliği girdileri [NASA SP-8048 (1971)]: en büyük radyal
#: rijitlik için yarıçap/bilya çapı 0,52 ve başlangıç açısı 12-15° (Tablo IV,
#: s. 26); eksenel ön yük: deneysel turbopompada en az 60 lb (§2.1.3, s. 13).
BALL_RACE_CURVATURE = 0.52
BALL_CONTACT_ANGLE_DEG = 15.0
BALL_PRELOAD_N = 60.0 * LB_KG * G_0
#: SP-8048 §2.1.3'ün verdiği radyal rijitlik sayıları [N/m]: bilyalı 20 000
#: (40 lb ön yük) - 120 000 lb/in (gereken, 60 lb); makaralı 1,5-2,0e6 lb/in.
BALL_STIFFNESS_PUBLISHED_N_M = tuple(
    k * LB_KG * G_0 / IN_M for k in (20000.0, 120000.0))
ROLLER_STIFFNESS_PUBLISHED_N_M = tuple(
    k * LB_KG * G_0 / IN_M for k in (1.5e6, 2.0e6))
#: Yatak çeliği (AISI 440C/52100 sınıfı; E ve ν ders kitabı değeri, SP-8048
#: vermez: kaynak doğrulanmadı).
BEARING_STEEL = {'elastic_modulus': 2.0e11, 'poisson_ratio': 0.3,
                 'density': 7800.0}

#: Yerleşim (ASSUMED — yalnız şekil/boy; kaynak yok). ``turbopump_housing``
#: AYNI sayıları kullanır: çizilen mil ile buradaki mil aynı boydur.
SEAL_PACK_LENGTH_PER_SHAFT_DIAMETER = 1.0
#: Çizimde iki keçe paketinin kullandığı boy / (2 × 1,0·d).
SEAL_PACK_FILL = 0.8
BEARING_WIDTH_PER_BORE = 0.5
SIDE_GAP_PER_D2, SIDE_GAP_MIN_M = 0.012, 0.8e-3
WEB_PER_BORE, CASTING_WALL_MIN_M = 0.15, 3.0e-3
TURBINE_GAP_PER_BORE, TURBINE_GAP_MIN_M = 0.05, 1.0e-3
SPINNER_LENGTH_PER_HUB_RADIUS, SHAFT_IN_SPINNER = 1.6, 0.55
SPINNER_WALL_MIN_M = 0.3e-3
SHAFT_NUT_PER_BORE, SHAFT_END_PER_BORE = 0.45, 0.12
#: Sıralar arası eksenel boşluk / öndeki sıranın kirişi [SP-8110 §2.4].
ROW_GAP_PER_CHORD = 0.25
#: Disk yüzü kanat kenarından bu kadar taşar (katı birleşimi için).
DISC_RIM_MARGIN_M = 1.0e-4
#: Çark arka duvar ve örtü kalınlığı / D2 (ASSUMED)
IMPELLER_WALL_PER_DIAMETER = 0.03

NOT_MODELLED = {
    'gear_box': 'Gears are NOT sized; only the speed ratio is reported.',
    'bearing_envelope': (
        'Bearing outside diameter and width come from a distributor table '
        '(61900 series); the ISO 15 boundary-dimension standard itself was '
        'not available, so they are not published as a bearing selection.'),
    'support_flexibility': (
        'Housing and bearing-support flexibility is NOT modelled; it lowers '
        'the critical speeds further.'),
    'bearing_life': 'Bearing loads and L10 life are NOT computed.',
    'rotordynamic_response': (
        'Damping, unbalance response, seal cross-coupling and whirl '
        'stability are NOT modelled; critical speeds are undamped.'),
    'disc_vibration': 'Disc diametral modes are NOT computed.',
    'thermal_stress': 'Thermal stresses in the disc are NOT included.',
    'axial_thrust': 'Axial thrust balance is NOT modelled.',
}


# ===========================================================================
# R0 — mil mimarisi
# ===========================================================================
def resolve_shafts(architecture: Optional[str], *,
                   oxidizer_speed_rpm: float, oxidizer_power_W: float,
                   fuel_speed_rpm: float, fuel_power_W: float) -> Dict:
    """Pompa devirlerinden mil listesi. Mimari KULLANICI SEÇİMİDİR.

    geared          türbin HIZLI pompanın milinde, yavaş pompa dişliyle.
    single_shaft    ortak devir = yavaş devir; hızlı pompa o devirde YENİDEN
                    boyutlandırılmalıdır (``requires_resizing``).
    two_turbopumps  her pompanın kendi türbini; gaz debisi güç oranında.
    """
    if architecture is None:
        raise ValueError('shaft architecture is a design decision and has no '
                         f'default; choose one of {SHAFT_ARCHITECTURES}')
    if architecture not in SHAFT_ARCHITECTURES:
        raise ValueError(f'architecture must be one of {SHAFT_ARCHITECTURES}'
                         f'; got {architecture!r}')
    pumps = {
        'oxidizer': (require_positive(oxidizer_speed_rpm,
                                      'oxidizer_speed_rpm'),
                     require_positive(oxidizer_power_W,
                                      'oxidizer_power_W')),
        'fuel': (require_positive(fuel_speed_rpm, 'fuel_speed_rpm'),
                 require_positive(fuel_power_W, 'fuel_power_W'))}
    fast = max(pumps, key=lambda k: pumps[k][0])
    slow = 'fuel' if fast == 'oxidizer' else 'oxidizer'
    n_f, p_f = pumps[fast]
    n_s, p_s = pumps[slow]
    ratio = n_f / n_s
    total = p_f + p_s
    gear = None
    resize: List[str] = []
    if architecture == 'geared':
        meshes = max(1, math.ceil(math.log(ratio)
                                  / math.log(GEAR_RATIO_PER_MESH_MAX) - 1e-12))
        gear = {'ratio': ratio, 'meshes_required': meshes,
                'single_mesh_limit': GEAR_RATIO_PER_MESH_MAX,
                'status': ('single_mesh' if meshes == 1
                           else 'multiple_meshes_required'),
                'sized': False,
                '_basis': ('up to 5:1 per mesh, NASA SP-8100 (1974) Sec. '
                           '2.1.1 p. 9; gears are not sized and gear loss '
                           'is not included')}
        shafts = [
            {'name': f'{fast}_turbine_shaft', 'speed_rpm': n_f,
             'pumps': [fast], 'turbine': True,
             'turbine_power_W': total, 'turbine_flow_fraction': 1.0,
             'pump_power_W': p_f},
            {'name': f'{slow}_pump_shaft', 'speed_rpm': n_s, 'pumps': [slow],
             'turbine': False, 'turbine_power_W': 0.0,
             'turbine_flow_fraction': 0.0, 'pump_power_W': p_s}]
    elif architecture == 'single_shaft':
        if ratio > 1.0 + 1e-9:
            resize = [fast]
        shafts = [{'name': 'common_shaft', 'speed_rpm': n_s,
                   'pumps': [slow, fast], 'turbine': True,
                   'turbine_power_W': None if resize else total,
                   'turbine_flow_fraction': 1.0,
                   'pump_power_W': None if resize else total}]
    else:
        shafts = [{'name': f'{k}_turbopump', 'speed_rpm': pumps[k][0],
                   'pumps': [k], 'turbine': True,
                   'turbine_power_W': pumps[k][1],
                   'turbine_flow_fraction': pumps[k][1] / total,
                   'pump_power_W': pumps[k][1]}
                  for k in ('oxidizer', 'fuel')]
    return {'architecture': architecture, 'shafts': shafts, 'gear': gear,
            'pump_speed_ratio': ratio, 'requires_resizing': resize,
            'resizing_note': (None if not resize else (
                f'the {fast} pump was sized for {n_f:.0f} rpm; on a common '
                f'shaft it turns at {n_s:.0f} rpm and must be sized again '
                'at that speed before its power, diameter or stage count is '
                'used')),
            '_basis': ('shaft arrangements: NASA SP-8107 (1974) Sec. 2.1; '
                       'geared example RL10, common shaft example F-1')}


# ===========================================================================
# R1 — dönen disk
# ===========================================================================
def uniform_disc_stresses(*, density_kg_m3: float, poisson_ratio: float,
                          outer_radius_m: float, speed_rad_s: float,
                          inner_radius_m: float = 0.0,
                          rim_stress_Pa: float = 0.0,
                          radius_m: Optional[Sequence[float]] = None) -> Dict:
    """Sabit kalınlıklı dönen disk, düzlem gerilme (kapalı form).

    ``rim_stress_Pa``: kanatların jantta doğurduğu radyal çekme. Göbek serbest.
    Ortalama teğetsel gerilme ölçütten bağımsız, dengeden: ∫σθ dr =
    ρω²(Ro³−Ri³)/3 + σ_jant·Ro.
    """
    rho = require_positive(density_kg_m3, 'density_kg_m3')
    nu = require_non_negative(poisson_ratio, 'poisson_ratio')
    if nu >= 0.5:
        raise ValueError('poisson_ratio must be below 0.5')
    ro = require_positive(outer_radius_m, 'outer_radius_m')
    ri = require_non_negative(inner_radius_m, 'inner_radius_m')
    if ri >= ro:
        raise ValueError('inner_radius_m must be below outer_radius_m')
    w = require_positive(speed_rad_s, 'speed_rad_s')
    sb = require_non_negative(rim_stress_Pa, 'rim_stress_Pa')
    q = rho * w * w

    def at(r):
        a, b = (3.0 + nu) / 8.0, (1.0 + 3.0 * nu) / 8.0
        if ri == 0.0:
            return (a * q * (ro ** 2 - r ** 2) + sb,
                    q * (a * ro ** 2 - b * r ** 2) + sb)
        g = (ri * ro / r) ** 2
        lam = sb * ro ** 2 / (ro ** 2 - ri ** 2)
        return (a * q * (ri ** 2 + ro ** 2 - g - r ** 2)
                + lam * (1.0 - (ri / r) ** 2),
                q * (a * (ri ** 2 + ro ** 2 + g) - b * r ** 2)
                + lam * (1.0 + (ri / r) ** 2))
    s_theta_max = at(ri)[1]
    # σ_r tepe: jant yükü yokken r = √(Ri·Ro); varken ince tarama
    if ri == 0.0:
        s_r_max = at(0.0)[0]
    elif sb == 0.0:
        s_r_max = at(math.sqrt(ri * ro))[0]
    else:
        s_r_max = max(at(ri + (ro - ri) * i / 2000.0)[0]
                      for i in range(2001))
    avg = (q * (ro ** 3 - ri ** 3) / 3.0 + sb * ro) / (ro - ri)
    out = {'hoop_max_Pa': s_theta_max, 'radial_max_Pa': s_r_max,
           'hoop_average_Pa': avg, 'design_factor': avg / s_theta_max,
           'rim_speed_m_s': w * ro}
    if radius_m is not None:
        out['radial_Pa'] = [at(float(r))[0] for r in radius_m]
        out['hoop_Pa'] = [at(float(r))[1] for r in radius_m]
    return out


def rotating_disc_numeric(*, density_kg_m3: float, elastic_modulus_Pa: float,
                          poisson_ratio: float, radii_m: Sequence[float],
                          thickness_m: Sequence[float], speed_rad_s: float,
                          rim_stress_Pa: float = 0.0,
                          elements: int = 400) -> Dict:
    """Değişken kalınlıklı dönen disk — tek boyutlu sonlu eleman (u_r).

    Zayıf biçim: ∫ E/(1−ν²)[u'² + 2νu'u/r + u²/r²] t r dr = ∫ρω²r²u t dr +
    σ_jant·t_o·R_o·u(R_o). Doğrusal eleman; gerilme eleman merkezinde
    (süperyakınsak nokta). Göbek serbest; r = 0'da u = 0.
    """
    r_in = np.asarray(radii_m, dtype=float)
    t_in = np.asarray(thickness_m, dtype=float)
    if r_in.ndim != 1 or r_in.shape != t_in.shape or r_in.size < 2:
        raise ValueError('radii_m and thickness_m must be equal-length '
                         'one-dimensional sequences')
    if not (np.all(np.diff(r_in) > 0.0) and r_in[0] >= 0.0
            and np.all(np.isfinite(r_in))):
        raise ValueError('radii_m must be increasing and non-negative')
    if not np.all(t_in > 0.0) or not np.all(np.isfinite(t_in)):
        raise ValueError('thickness_m must be positive')
    rho = require_positive(density_kg_m3, 'density_kg_m3')
    e = require_positive(elastic_modulus_Pa, 'elastic_modulus_Pa')
    nu = require_non_negative(poisson_ratio, 'poisson_ratio')
    w = require_positive(speed_rad_s, 'speed_rad_s')
    sb = require_non_negative(rim_stress_Pa, 'rim_stress_Pa')
    m = require_whole_number(elements, 'elements')
    if m < 4:
        raise ValueError('elements must be at least 4')
    r = np.linspace(r_in[0], r_in[-1], m + 1)
    c = e / (1.0 - nu * nu)
    kk = np.zeros((m + 1, m + 1))
    f = np.zeros(m + 1)
    gp = 1.0 / math.sqrt(3.0)
    for i in range(m):
        a, b = r[i], r[i + 1]
        le = b - a
        for xi in (-gp, gp):
            x = 0.5 * (a + b) + 0.5 * le * xi
            t = float(np.interp(x, r_in, t_in))
            n = np.array([(b - x) / le, (x - a) / le])
            d = np.array([-1.0 / le, 1.0 / le])
            h = n / x
            ke = c * (np.outer(d, d) + nu * (np.outer(d, h) + np.outer(h, d))
                      + np.outer(h, h)) * t * x * le / 2.0
            kk[i:i + 2, i:i + 2] += ke
            f[i:i + 2] += rho * w * w * x * x * n * t * le / 2.0
    f[-1] += sb * float(t_in[-1]) * r[-1]
    free = slice(1, None) if r[0] == 0.0 else slice(0, None)
    u = np.zeros(m + 1)
    u[free] = solve(kk[free, free], f[free], assume_a='pos')
    rc = 0.5 * (r[1:] + r[:-1])
    du = np.diff(u) / np.diff(r)
    uc = 0.5 * (u[1:] + u[:-1])
    sr = c * (du + nu * uc / rc)
    st = c * (uc / rc + nu * du)
    tc = np.interp(rc, r_in, t_in)
    dr = np.diff(r)
    return {'radius_m': rc.tolist(), 'radial_Pa': sr.tolist(),
            'hoop_Pa': st.tolist(), 'displacement_rim_m': float(u[-1]),
            'hoop_max_Pa': float(st.max()), 'radial_max_Pa': float(sr.max()),
            'hoop_average_Pa': float((st * tc * dr).sum()
                                     / (tc * dr).sum()),
            'elements': m}


def constant_stress_disc(*, density_kg_m3: float, speed_rad_s: float,
                         design_stress_Pa: float, outer_radius_m: float,
                         rim_thickness_m: float, points: int = 41) -> Dict:
    """Eş gerilmeli (göbeği dolu) disk profili [SP-125 eş. 6-144]:

        t(r) = t_jant·exp(ρω²(R_o² − r²)/(2σ))

    Profil ancak jant radyal gerilmesi σ'ya eşitse eş gerilmelidir.
    """
    rho = require_positive(density_kg_m3, 'density_kg_m3')
    w = require_positive(speed_rad_s, 'speed_rad_s')
    s = require_positive(design_stress_Pa, 'design_stress_Pa')
    ro = require_positive(outer_radius_m, 'outer_radius_m')
    tr = require_positive(rim_thickness_m, 'rim_thickness_m')
    m = require_whole_number(points, 'points')
    if m < 2:
        raise ValueError('points must be at least 2')
    r = [ro * i / (m - 1) for i in range(m)]
    t = [tr * math.exp(rho * w * w * (ro * ro - x * x) / (2.0 * s))
         for x in r]
    vol = 2.0 * math.pi * tr * s / (rho * w * w) * (
        math.exp(rho * w * w * ro * ro / (2.0 * s)) - 1.0)
    return {'radius_m': r, 'thickness_m': t,
            'centre_thickness_m': t[0], 'mass_kg': rho * vol,
            'required_rim_stress_Pa': s,
            '_basis': 'NASA SP-125 (1967) Eq. 6-144, p. 245'}


def burst_factor(design_factor: float, elongation_pct: float) -> float:
    """F_b(F_d, uzama) [SP-8110 Şekil 38, s. 59]; veri dışına çıkmaz."""
    fd = require_positive(design_factor, 'design_factor')
    e = require_positive(elongation_pct, 'elongation_pct')
    if fd > 1.0 + 1e-9:
        raise ValueError('design_factor must not exceed 1')
    keys = sorted(_BURST_FACTOR)
    fd = min(max(fd, keys[0]), 1.0)
    x = math.log(min(max(e, 1.0), 20.0)) / math.log(20.0)

    def line(k):
        a, b = _BURST_FACTOR[k]
        return a + (b - a) * x
    for a, b in zip(keys, keys[1:]):
        if fd <= b:
            return line(a) + (line(b) - line(a)) * (fd - a) / (b - a)
    return line(keys[-1])


def strength_at_temperature(material: Dict, temperature_K: float) -> Dict:
    """Akma ve kopma dayanımı, ``derating_curve`` ile (materials_db kaydı).

    Eğri ({°C: oran}) akma içindir; kopma için ayrı eğri olmadığından AYNI
    oran uygulanır ve bu beyan edilir. Eğrinin sıcak ucu aşılırsa ret.
    """
    if not isinstance(material, dict):
        raise ValueError('material must be a materials_db record')
    for k in ('yield_strength', 'ultimate_strength', 'derating_curve'):
        if material.get(k) is None:
            raise ValueError(f'material record is missing {k}')
    t_c = require_positive(temperature_K, 'temperature_K') - 273.15
    pts = sorted((float(a), float(b))
                 for a, b in material['derating_curve'].items())
    if t_c > pts[-1][0]:
        raise ValueError(
            f'temperature {t_c:.0f} C is above the last derating point '
            f'({pts[-1][0]:.0f} C) of this material; no strength is '
            'extrapolated')
    f = pts[0][1]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x0 <= t_c <= x1:
            f = y0 + (y1 - y0) * (t_c - x0) / (x1 - x0)
            break
    return {'yield_strength_Pa': material['yield_strength'] * f,
            'ultimate_strength_Pa': material['ultimate_strength'] * f,
            'derating_factor': f,
            'cold_side': ('room temperature value held below the first '
                          'derating point' if t_c < pts[0][0] else None),
            '_basis': ('materials_db yield derating curve; the same factor '
                       'is applied to the ultimate strength because no '
                       'separate curve exists')}


def disc_assessment(stresses: Dict, *, yield_strength_Pa: float,
                    ultimate_strength_Pa: float,
                    elongation_pct: Optional[float] = None) -> Dict:
    """Patlama ve akma devri oranları [SP-8110 eş. 33-36, ölçüt s. 109].

    N_b/N = √(F_b·F_tu/σ_ort), N_y/N = √(F_ty/σ_ort). Uzama verilmezse
    patlama hükmü VERİLMEZ (malzeme veritabanında uzama alanı yok).
    """
    avg = require_positive(stresses.get('hoop_average_Pa'),
                           'stresses.hoop_average_Pa')
    peak = require_positive(stresses.get('hoop_max_Pa'),
                            'stresses.hoop_max_Pa')
    rad = require_non_negative(stresses.get('radial_max_Pa'),
                               'stresses.radial_max_Pa')
    fy = require_positive(yield_strength_Pa, 'yield_strength_Pa')
    fu = require_positive(ultimate_strength_Pa, 'ultimate_strength_Pa')
    n_y = math.sqrt(fy / avg)
    out = {'design_factor': avg / peak, 'yield_speed_ratio': n_y,
           'yield_ok': n_y >= YIELD_SPEED_RATIO_MIN,
           'radial_yield_factor': (fy / rad if rad > 0.0 else None),
           'criteria': {'yield_speed_ratio_min': YIELD_SPEED_RATIO_MIN,
                        'burst_speed_ratio_min': BURST_SPEED_RATIO_MIN},
           '_basis': ('average tangential stress criterion, NASA SP-8110 '
                      '(1974) Eqs. 33-36 and Fig. 38; limits Sec. '
                      '3.4.4.1.2.1 p. 109')}
    if elongation_pct is None:
        out.update({'burst_factor': None, 'burst_speed_ratio': None,
                    'burst_ok': None,
                    'burst_status': 'not_evaluated_elongation_missing',
                    'status': ('burst_not_evaluated' if out['yield_ok']
                               else 'yield_criterion_failed')})
        return out
    fb = burst_factor(out['design_factor'], elongation_pct)
    n_b = (math.sqrt(fu / peak) if elongation_pct < 3.0
           else math.sqrt(fb * fu / avg))
    ok = n_b >= BURST_SPEED_RATIO_MIN
    out.update({'burst_factor': fb, 'burst_speed_ratio': n_b, 'burst_ok': ok,
                'burst_status': 'evaluated',
                'status': ('adequate' if ok and out['yield_ok'] else
                           'burst_criterion_failed' if not ok else
                           'yield_criterion_failed')})
    return out


def disc_speed_limit(*, density_kg_m3: float, poisson_ratio: float,
                     yield_strength_Pa: float, ultimate_strength_Pa: float,
                     bore_to_rim_ratio: float = 0.0,
                     rim_to_pitch_ratio: float = 1.0,
                     rim_load_ratio: float = 0.0,
                     elongation_pct: Optional[float] = None) -> Dict:
    """Türbin çevre hızı sınırı: iki disk ölçütünü sağlayan en yüksek U.

    Sabit kalınlıklı diskte bütün gerilmeler U_jant² ile ölçeklenir; ölçekten
    kapalı çözülür. ``rim_load_ratio`` = σ_jant/(ρ·U_jant²) (kanat yükü).
    ``rim_to_pitch_ratio`` = R_jant/R_ortalama.
    """
    k = require_non_negative(bore_to_rim_ratio, 'bore_to_rim_ratio')
    if k >= 1.0:
        raise ValueError('bore_to_rim_ratio must be below 1')
    rp = require_positive(rim_to_pitch_ratio, 'rim_to_pitch_ratio')
    if rp > 1.0:
        raise ValueError('rim_to_pitch_ratio must not exceed 1')
    rl = require_non_negative(rim_load_ratio, 'rim_load_ratio')
    rho = require_positive(density_kg_m3, 'density_kg_m3')
    # birim hız: R = 1 m, ω = 1 rad/s → U = 1 m/s
    unit = uniform_disc_stresses(
        density_kg_m3=rho, poisson_ratio=poisson_ratio, outer_radius_m=1.0,
        speed_rad_s=1.0, inner_radius_m=k, rim_stress_Pa=rl * rho)
    a = disc_assessment(unit, yield_strength_Pa=yield_strength_Pa,
                        ultimate_strength_Pa=ultimate_strength_Pa,
                        elongation_pct=elongation_pct)
    u_y = a['yield_speed_ratio'] / YIELD_SPEED_RATIO_MIN
    u_b = (None if a['burst_speed_ratio'] is None
           else a['burst_speed_ratio'] / BURST_SPEED_RATIO_MIN)
    u_rim = u_y if u_b is None else min(u_y, u_b)
    return {'rim_speed_limit_m_s': u_rim,
            'pitch_speed_limit_m_s': u_rim / rp,
            'governing': ('yield' if u_b is None or u_y <= u_b
                          else 'burst'),
            'burst_status': a['burst_status'],
            'yield_limited_rim_speed_m_s': u_y,
            'burst_limited_rim_speed_m_s': u_b,
            '_basis': ('constant-thickness disc, conservative against a '
                       'tapered profile. ' + a['_basis'])}


# ===========================================================================
# R3 / R4 — mil ve yatak
# ===========================================================================
def shaft_diameter(*, power_W: float, speed_rpm: float,
                   yield_strength_Pa: float,
                   propellant_class: Optional[str] = None,
                   pumps_on_shaft: int = 1,
                   turbine_overhung: bool = True) -> Dict:
    """Yatak oturma çapı: burulma ve (konsol türbinde) kritik devir bağıntısı.

    Burulma: d = [16·T·1,05·SF/(π·τ_y)]^{1/3}, τ_y = σ_y/√3 (von Mises);
    SF 1,5 ve %5 değişken tork [SP-8110 §3.4.4.2]. Eğilme momenti YOK.
    Konsol türbinli milde SP-8107 eş. (10): N = (DN)^{4/3}/(K·hp^{1/3}).
    """
    p = require_positive(power_W, 'power_W')
    n = require_positive(speed_rpm, 'speed_rpm')
    fy = require_positive(yield_strength_Pa, 'yield_strength_Pa')
    torque = p / (n * math.pi / 30.0)
    tau = fy / math.sqrt(3.0)
    d_t = (16.0 * torque * (1.0 + SHAFT_ALTERNATING_TORQUE)
           * SHAFT_SAFETY_FACTOR / (math.pi * tau)) ** (1.0 / 3.0)
    d_c = None
    if turbine_overhung:
        key = (require_whole_number(pumps_on_shaft, 'pumps_on_shaft'),
               propellant_class)
        if key not in K_DN:
            raise ValueError(
                'the critical-speed shaft correlation (NASA SP-8107 Eq. 10) '
                'is published for (pumps_on_shaft, propellant_class) in '
                f'{sorted(K_DN)}; got {key}')
        hp = p / W_PER_HP
        d_c = (K_DN[key] * n * hp ** (1.0 / 3.0)) ** 0.75 / n * 1e-3
    need = d_t if d_c is None else max(d_t, d_c)
    bore = math.ceil(need / BEARING_BORE_STEP_M - 1e-9) * BEARING_BORE_STEP_M
    return {'torque_N_m': torque, 'torsion_diameter_m': d_t,
            'critical_speed_correlation_diameter_m': d_c,
            'governing': ('torsion' if d_c is None or d_t >= d_c
                          else 'critical_speed_correlation'),
            'required_diameter_m': need, 'bearing_bore_m': bore,
            '_basis': (
                'torsion with safety factor 1.5 and 5 % alternating torque '
                '(NASA SP-8110 Sec. 3.4.4.2), shear yield = yield/sqrt(3); '
                'bending is NOT included. Overhung-turbine shafts: NASA '
                'SP-8107 (1974) Eq. 10 p. 58, an empirical fit to flown '
                'turbopumps. Bore rounded up to 5 mm (ASSUMED step).')}


def pump_seat_diameter(*, torsion_diameter_m: float, bearing_bore_m: float,
                       hub_diameter_m: float) -> Dict:
    """Pompa oturma çapı: burulma, eğilme rijitliği oranı ve göbek payı.

    0,70·yatak çapı (``PUMP_SEAT_PER_BORE``); göbekte ``HUB_WALL_MIN_M`` et
    kalmıyorsa göbek belirler; burulma çapının altına inmez.
    """
    t = require_positive(torsion_diameter_m, 'torsion_diameter_m')
    b = require_positive(bearing_bore_m, 'bearing_bore_m')
    h = require_positive(hub_diameter_m, 'hub_diameter_m')
    room = h - 2.0 * HUB_WALL_MIN_M
    if room < t:
        raise ValueError(
            f'the pump hub ({h * 1e3:.1f} mm) cannot hold the {t * 1e3:.1f} '
            'mm shaft that the pump torque needs; raise the hub/tip ratio')
    want = PUMP_SEAT_PER_BORE * b
    d = max(t, min(want, room, b))
    return {'diameter_m': d,
            'governing': ('torsion' if d == t else
                          'impeller_hub' if room < want else
                          'bending_stiffness_ratio'),
            '_basis': (
                'pump seat 0.70 x bearing bore as on the J-2 and F-1 '
                'turbopumps (read from NASA SP-8107 (1974) Figs. 1 and 6), '
                'limited by the impeller hub, never below the torsion '
                'diameter')}


def shaft_in_spinner_m(hub_radius_m: float, seat_radius_m: float) -> float:
    """Milin eliptik burun içindeki boyu: burun boyunun en çok %55'i ve mil
    ucunda en az ``SPINNER_WALL_MIN_M`` et kalacak kadar."""
    rh = require_positive(hub_radius_m, 'hub_radius_m')
    q = (require_positive(seat_radius_m, 'seat_radius_m')
         + SPINNER_WALL_MIN_M) / rh
    if q >= 1.0:
        raise ValueError('the shaft seat leaves no spinner wall')
    return (SPINNER_LENGTH_PER_HUB_RADIUS * rh
            * min(SHAFT_IN_SPINNER, math.sqrt(1.0 - q * q)))


def bearing_assessment(bore_m: float, speed_rpm: float,
                       bearing_type: str = 'angular_contact_ball') -> Dict:
    """DN = iç çap [mm] × devir; hüküm SP-8048 Tablo III'e göre."""
    d = require_positive(bore_m, 'bore_m')
    n = require_positive(speed_rpm, 'speed_rpm')
    if bearing_type not in DN_LIMITS:
        raise ValueError(f'bearing_type must be one of {sorted(DN_LIMITS)}')
    dn = d * 1e3 * n
    flown, tested = DN_LIMITS[bearing_type]
    status = ('within_flown_range' if dn <= flown else
              'tested_not_flown' if dn <= tested else
              'above_demonstrated')
    return {'bore_m': d, 'dn_mm_rpm': dn, 'bearing_type': bearing_type,
            'dn_flown_max': flown, 'dn_tested_max': tested,
            'status': status,
            'bore_in_flown_range': (BEARING_BORE_RANGE_M[0] <= d
                                    <= BEARING_BORE_RANGE_M[1]),
            'envelope': None,
            'envelope_note': NOT_MODELLED['bearing_envelope'],
            '_basis': 'NASA SP-8048 (1971) Table III p. 12, bores p. 14'}


def bearing_envelope(bore_m: float) -> Optional[Dict]:
    """Tablodaki dış ölçü ve ASSUMED bilya düzeni; tabloda yoksa None."""
    mm = require_positive(bore_m, 'bore_m') * 1e3
    if abs(mm - round(mm)) > 1e-9 or round(mm) not in BEARING_61900:
        return None
    D, W = BEARING_61900[round(mm)]
    sec = 0.5 * (D - mm)
    ball, pitch = BALL_PER_SECTION * sec, 0.5 * (D + mm)
    return {'bore_m': bore_m, 'outer_diameter_m': D * 1e-3,
            'width_m': W * 1e-3, 'ball_diameter_m': ball * 1e-3,
            'pitch_diameter_m': pitch * 1e-3,
            'ball_count': int(math.pi * pitch
                              / (BALL_PITCH_PER_DIAMETER * ball)),
            '_basis': ('61900 series, distributor table (ISO 15 text not '
                       'available - source not verified); ball size and '
                       'count are ASSUMED rules')}


def _hertz_point_coefficient(r_roll, r_axial_ball, r_axial_race, e_star):
    """Hertz nokta teması: Q = K·δ^{3/2} için K [N/m^1,5].

    Tam çözüm (eliptik integraller): eğrilik toplamı Σρ ve farkı F(ρ) verilir,
    elips oranı κ köktür. ``r_roll``: yuvarlanma yönündeki eşdeğer yarıçap;
    eksenel yönde bilya (dışbükey) ile yuva (içbükey) yarıçapı.
    """
    a, b = 1.0 / r_roll, 1.0 / r_axial_ball - 1.0 / r_axial_race
    if b <= 0.0:
        raise ValueError('race radius must exceed the ball radius')
    total, diff = a + b, abs(a - b) / (a + b)

    def gap(k):
        m = 1.0 - 1.0 / k ** 2
        E, K = ellipe(m), ellipk(m)
        return ((k * k + 1.0) * E - 2.0 * K) / ((k * k - 1.0) * E) - diff
    k = brentq(gap, 1.0 + 1e-6, 1e3, xtol=1e-12)
    m = 1.0 - 1.0 / k ** 2
    E, K = ellipe(m), ellipk(m)
    # δ = K/π·... kapalı biçim: a* = (2κ²E/π)^{1/3}, δ* = 2K/π·(π/(2κ²E))^{1/3}
    ds = 2.0 * K / math.pi * (math.pi / (2.0 * k * k * E)) ** (1.0 / 3.0)
    # δ = δ*·(3Q/(2·E*·Σρ))^{2/3}·Σρ/2, 1/E* = Σ(1−ν²)/E
    return (2.0 / (ds * total)) ** 1.5 * 2.0 * e_star * total / 3.0


def ball_bearing_stiffness(*, bore_m: float, speed_rpm: float,
                           envelope: Optional[Dict] = None,
                           preload_N: float = BALL_PRELOAD_N,
                           contact_angle_deg: float = BALL_CONTACT_ANGLE_DEG,
                           race_curvature: float = BALL_RACE_CURVATURE
                           ) -> Dict:
    """Ön yüklü açısal temaslı bilyalı yatağın radyal rijitliği [N/m].

    Birinci ilkeden: iki bilezikte Hertz nokta teması + bilyanın merkezkaç
    kuvveti (Jones'un bilya dengesi; jiroskopik moment ve sürtünme yok).
    Eksenel ön yük SABİTtir (yaylı). Rijitlik, saf eksenel denge çevresinde
    küçük radyal yer değiştirmeye göredir: k_r = (Z/2)·∂F_r/∂δ_r.

    Yüksek devirde merkezkaç kuvveti iç bilezik temasını boşaltır ve
    rijitlik düşer; SP-8048 §2.1.3'ün 60 -> 40 lb örneği bu olaydır.
    """
    n = require_positive(speed_rpm, 'speed_rpm')
    Fa = require_positive(preload_N, 'preload_N')
    a0 = math.radians(require_positive(contact_angle_deg,
                                       'contact_angle_deg'))
    f = require_positive(race_curvature, 'race_curvature')
    if f <= 0.5:
        raise ValueError('race_curvature must exceed 0.5')
    env = bearing_envelope(bore_m) if envelope is None else envelope
    if env is None:
        raise ValueError(
            f'no bearing envelope is tabulated for a {bore_m * 1e3:.1f} mm '
            'bore; pass envelope with ball_diameter_m, pitch_diameter_m and '
            'ball_count')
    D = require_positive(env.get('ball_diameter_m'), 'ball_diameter_m')
    dm = require_positive(env.get('pitch_diameter_m'), 'pitch_diameter_m')
    Z = require_whole_number(env.get('ball_count'), 'ball_count')
    st = BEARING_STEEL
    e_star = st['elastic_modulus'] / (2.0 * (1.0 - st['poisson_ratio'] ** 2))
    g = D * math.cos(a0) / dm
    r = D / 2.0
    # yuvarlanma yönü: bilya ile iç (dışbükey) / dış (içbükey) bilezik
    Ki = _hertz_point_coefficient(r * (1.0 - g), r, f * D, e_star)
    Ko = _hertz_point_coefficient(r * (1.0 + g), r, f * D, e_star)
    w = n * math.pi / 30.0
    orbit = 0.5 * w * (1.0 - g)             # dış bilezik durur
    mb = st['density'] * math.pi * D ** 3 / 6.0
    Fc = 0.5 * mb * dm * orbit ** 2
    A = (2.0 * f - 1.0) * D                 # yüksüz eğrilik merkezleri arası
    ax0, ra0 = A * math.sin(a0), A * math.cos(a0)
    lo0 = (f - 0.5) * D

    def ball(da, dr):
        """(F_eksenel, F_radyal, Q_i, Q_o): iç bileziğin bilyaya kuvveti."""
        U, V = ax0 + da, ra0 + dr           # iç merkezin dış merkeze konumu

        def forces(x, y):
            lo, li = math.hypot(x, y), math.hypot(U - x, V - y)
            Qo = Ko * max(lo - lo0, 0.0) ** 1.5
            Qi = Ki * max(li - lo0, 0.0) ** 1.5
            return (Qo * x / lo - Qi * (U - x) / li,
                    Qo * y / lo - Qi * (V - y) / li - Fc, Qi, Qo, li)
        x, y = 0.5 * U, 0.5 * V + 1e-9
        for _ in range(200):
            fx, fy, *_r = forces(x, y)
            h = 1e-7 * D
            j11 = (forces(x + h, y)[0] - fx) / h
            j12 = (forces(x, y + h)[0] - fx) / h
            j21 = (forces(x + h, y)[1] - fy) / h
            j22 = (forces(x, y + h)[1] - fy) / h
            det = j11 * j22 - j12 * j21
            if det <= 0.0:                  # temas kopuk: dışa doğru it
                y += 1e-3 * lo0
                continue
            sx = -(fx * j22 - fy * j12) / det
            sy = -(j11 * fy - j21 * fx) / det
            k = min(1.0, 0.05 * lo0 / max(abs(sx), abs(sy), 1e-30))
            x, y = x + k * sx, y + k * sy
            if max(abs(sx), abs(sy)) < 1e-13 * D + 1e-17:
                break
        _fx, _fy, Qi, Qo, li = forces(x, y)
        return Qi * (U - x) / li, Qi * (V - y) / li, Qi, Qo

    def axial(da):
        return Z * ball(da, 0.0)[0] - Fa
    hi = 1e-6
    while axial(hi) < 0.0:
        hi *= 1.6
        if hi > 0.2 * D:
            raise ValueError('the preload does not seat the balls')
    lo = 0.0 if axial(0.0) < 0.0 else -0.5 * ax0
    da = brentq(axial, lo, hi, xtol=1e-14, rtol=1e-12)
    h = 1e-9
    kr = 0.5 * Z * (ball(da, h)[1] - ball(da, -h)[1]) / (2.0 * h)
    _a, _r, Qi, Qo = ball(da, 0.0)
    lo_, hi_ = BALL_STIFFNESS_PUBLISHED_N_M
    return {'radial_stiffness_N_m': kr, 'preload_N': Fa,
            'ball_count': Z, 'ball_diameter_m': D, 'pitch_diameter_m': dm,
            'ball_centrifugal_force_N': Fc, 'inner_contact_load_N': Qi,
            'outer_contact_load_N': Qo, 'contact_angle_deg':
            math.degrees(a0), 'race_curvature': f,
            'published_ball_range_N_m': [lo_, hi_],
            'inside_published_range': bool(lo_ <= kr <= hi_),
            '_basis': (
                'Hertz point contacts with ball centrifugal load (Jones '
                'ball equilibrium, constant axial preload). Curvature 0.52, '
                '15 deg and 60 lb preload: NASA SP-8048 (1971) Table IV and '
                'Sec. 2.1.3, whose experimental turbopump bearing needed '
                '120,000 lb/in and fell to 20,000 lb/in at 40 lb preload. '
                'Housing flexibility is not included')}


# ===========================================================================
# R5 — kritik devir
# ===========================================================================
def critical_speeds(*, segments: Sequence[Dict], discs: Sequence[Dict],
                    bearings: Sequence[Dict], elastic_modulus_Pa: float,
                    density_kg_m3: float, gyroscopic: bool = False,
                    max_element_length_ratio: float = 0.5,
                    count: int = 2) -> Dict:
    """Sönümsüz senkron kritik devirler (Euler-Bernoulli kirişi).

    ``segments``: [{'length_m', 'diameter_m', 'inner_diameter_m'?}] soldan
    sağa (roket turbopompası milleri çoğunlukla içi boştur).
    ``discs``: [{'position_m', 'mass_kg', 'diametral_inertia_kg_m2'?,
    'polar_inertia_kg_m2'?}]. ``bearings``: [{'position_m',
    'stiffness_N_m'?}]; rijitlik yoksa rijit mesnet.

    ``gyroscopic``: ileri senkron dönmede jiroskopik etki, disk çapsal
    ataletinin (I_d − I_p) alınmasına tam eşdeğerdir. Varsayılan kapalı
    (nokta kütle; B1 §1.5 R5).

    Dunkerley: 1/ω² = Σ m_i·a_ii; a_ii aynı kirişin esneklik katsayısı,
    toplam mil kütlesini de içerir → birinci kritik devrin ALT SINIRI.
    """
    e = require_positive(elastic_modulus_Pa, 'elastic_modulus_Pa')
    rho = require_positive(density_kg_m3, 'density_kg_m3')
    rat = require_positive(max_element_length_ratio,
                           'max_element_length_ratio')
    if not segments:
        raise ValueError('segments must not be empty')
    if len(bearings) < 2:
        raise ValueError('at least two bearings are required')
    edges = [0.0]
    dias = []
    for i, s in enumerate(segments):
        edges.append(edges[-1] + require_positive(
            s.get('length_m'), f'segments[{i}].length_m'))
        do = require_positive(s.get('diameter_m'),
                              f'segments[{i}].diameter_m')
        di = require_non_negative(s.get('inner_diameter_m', 0.0),
                                  f'segments[{i}].inner_diameter_m')
        if di >= do:
            raise ValueError(f'segments[{i}].inner_diameter_m must be below '
                             'diameter_m')
        dias.append((do, di))
    total = edges[-1]
    marks = set()
    for kind, items in (('discs', discs), ('bearings', bearings)):
        for i, it in enumerate(items):
            x = require_non_negative(it.get('position_m'),
                                     f'{kind}[{i}].position_m')
            if x > total * (1.0 + 1e-12):
                raise ValueError(f'{kind}[{i}].position_m lies outside the '
                                 'shaft')
            marks.add(min(x, total))
    pts = sorted(marks | set(edges))
    keep = [pts[0]]
    for x in pts[1:]:
        if x - keep[-1] > 1e-9 * total:
            keep.append(x)
    nodes, props = [keep[0]], []
    for a, b in zip(keep, keep[1:]):
        mid = 0.5 * (a + b)
        d = next(dd for lo, hi, dd in zip(edges, edges[1:], dias)
                 if lo <= mid <= hi)
        k = max(2, int(math.ceil((b - a) / (rat * d[0]))))
        for j in range(1, k + 1):
            nodes.append(a + (b - a) * j / k)
            props.append(d)
    nn = len(nodes)
    kk = np.zeros((2 * nn, 2 * nn))
    mm = np.zeros((2 * nn, 2 * nn))
    lump = np.zeros(nn)
    for i, (do, di) in enumerate(props):
        le = nodes[i + 1] - nodes[i]
        ei = e * math.pi * (do ** 4 - di ** 4) / 64.0
        ma = rho * math.pi * (do * do - di * di) / 4.0
        ke = ei / le ** 3 * np.array([
            [12, 6 * le, -12, 6 * le],
            [6 * le, 4 * le ** 2, -6 * le, 2 * le ** 2],
            [-12, -6 * le, 12, -6 * le],
            [6 * le, 2 * le ** 2, -6 * le, 4 * le ** 2]])
        me = ma * le / 420.0 * np.array([
            [156, 22 * le, 54, -13 * le],
            [22 * le, 4 * le ** 2, 13 * le, -3 * le ** 2],
            [54, 13 * le, 156, -22 * le],
            [-13 * le, -3 * le ** 2, -22 * le, 4 * le ** 2]])
        idx = slice(2 * i, 2 * i + 4)
        kk[idx, idx] += ke
        mm[idx, idx] += me
        lump[i] += ma * le / 2.0
        lump[i + 1] += ma * le / 2.0

    def node_at(x):
        return int(np.argmin(np.abs(np.asarray(nodes) - x)))
    for i, it in enumerate(discs):
        j = node_at(it['position_m'])
        m = require_positive(it.get('mass_kg'), f'discs[{i}].mass_kg')
        mm[2 * j, 2 * j] += m
        lump[j] += m
        if gyroscopic:
            idm = require_non_negative(it.get('diametral_inertia_kg_m2'),
                                       f'discs[{i}].diametral_inertia_kg_m2')
            ip = require_non_negative(it.get('polar_inertia_kg_m2'),
                                      f'discs[{i}].polar_inertia_kg_m2')
            mm[2 * j + 1, 2 * j + 1] += idm - ip
    fixed = set()
    for i, it in enumerate(bearings):
        j = node_at(it['position_m'])
        ks = it.get('stiffness_N_m')
        if ks is None:
            fixed.add(2 * j)
        else:
            kk[2 * j, 2 * j] += require_positive(
                ks, f'bearings[{i}].stiffness_N_m')
    free = [i for i in range(2 * nn) if i not in fixed]
    kf = kk[np.ix_(free, free)]
    mf = mm[np.ix_(free, free)]
    # M belirsiz işaretli olabilir (I_d − I_p < 0) → M φ = μ K φ, μ = 1/ω²
    mu = eigh(mf, kf, eigvals_only=True)
    mu = sorted((float(x) for x in mu if x > 0.0), reverse=True)
    rpm = [30.0 / math.pi / math.sqrt(x) for x in mu[:max(1, count)]]
    flex = np.linalg.inv(kf)
    pos = {g: i for i, g in enumerate(free)}
    s = sum(lump[j] * flex[pos[2 * j], pos[2 * j]]
            for j in range(nn) if 2 * j in pos)
    return {'critical_speeds_rpm': rpm,
            'dunkerley_rpm': 30.0 / math.pi / math.sqrt(float(s)),
            'gyroscopic': bool(gyroscopic), 'nodes': nn,
            'shaft_length_m': total,
            '_basis': (
                'undamped synchronous critical speeds of a stepped '
                'Euler-Bernoulli shaft with lumped discs (Hermite beam '
                'elements); Dunkerley sum over the same flexibility matrix '
                'is a lower bound of the first critical speed')}


def critical_speed_verdict(speed_rpm: float,
                           critical_rpm: Sequence[float]) -> Dict:
    """Ayrılma payı hükmü: ±%20 [SP-8109 §3.2.1.1; SP-8110 §3.5.1.2]."""
    n = require_positive(speed_rpm, 'speed_rpm')
    crit = [require_positive(c, 'critical_rpm') for c in critical_rpm]
    if not crit:
        raise ValueError('critical_rpm must not be empty')
    ratios = [c / n for c in crit]
    s = CRITICAL_SPEED_SEPARATION
    if any(abs(n / c - 1.0) < s for c in crit):
        status = 'too_close_to_critical'
    elif n <= (1.0 - s) * crit[0]:
        status = 'subcritical'
    else:
        status = 'supercritical'
    return {'status': status, 'critical_to_operating': ratios,
            'separation_required': s,
            '_basis': ('operating speed at least 20 % away from every '
                       'critical speed (NASA SP-8109 Sec. 3.2.1.1 p. 63); '
                       'subcritical when below 80 % of the first (NASA '
                       'SP-8110 Sec. 3.5.1.2 p. 116)')}


# ===========================================================================
# R6 / R7 — yerleşim ve kütle
# ===========================================================================
def inboard_bearing_layout(*, shaft_diameter_m: float,
                           pump_elements: Sequence[Dict],
                           turbine_elements: Sequence[Dict],
                           inner_elements: Sequence[Dict] = (),
                           pump_seat_diameter_m: Optional[float] = None,
                           shaft_front_m: float = 0.0,
                           shaft_rear_m: float = 0.0,
                           pump_side_gap_m: float = 0.0,
                           turbine_side_gap_m: float = 0.0,
                           bearing_width_m: Optional[float] = None,
                           seal_length_m: Optional[float] = None) -> Dict:
    """Konsol pompa – yatak – (iç kademeler) – sızdırmazlık – yatak – türbin.

    SP-8107 Şekil 30(a), s. 57 ("inboard bearings"; J-2, RL10, F-1). İki
    kademeli pompada ikinci çark yatakların ARASINA konur
    (``inner_elements``): RL10A-3-3 yakıt pompası, SP-8107 Şekil 3, s. 8.
    Elemanlar soldan sağa: {'name', 'length_m', 'mass_kg', ...}. Eksenel
    boylar elemanlardan; sızdırmazlık paketi (1,0·d, iki adet) ve yatak
    genişliği (0,5·d) ASSUMED kuraldır.

    Boşluklar (``*_gap_m``: yan boşluk + perde) ve mil uçları (burun, somun)
    verilirse mile eklenir; ``design_turbopump_rotor`` onları
    ``turbopump_housing`` ile aynı kurallardan verir.
    """
    d = require_positive(shaft_diameter_m, 'shaft_diameter_m')
    dp = (d if pump_seat_diameter_m is None
          else require_positive(pump_seat_diameter_m,
                                'pump_seat_diameter_m'))
    if not pump_elements or not turbine_elements:
        raise ValueError('pump_elements and turbine_elements must not be '
                         'empty')
    bw = (BEARING_WIDTH_PER_BORE * d if bearing_width_m is None
          else require_positive(bearing_width_m, 'bearing_width_m'))
    seal = (SEAL_PACK_LENGTH_PER_SHAFT_DIAMETER * d if seal_length_m is None
            else require_positive(seal_length_m, 'seal_length_m') / 2.0)
    x = 0.0
    discs, parts = [], []

    def add(items):
        nonlocal x
        for i, it in enumerate(items):
            ln = require_positive(it.get('length_m'),
                                  f"{it.get('name', i)}.length_m")
            # Sonraki elemana kadar boşluk kütlenin yerini kaydırmaz
            gap = require_non_negative(it.get('gap_after_m', 0.0),
                                       'gap_after_m')
            discs.append({k: v for k, v in it.items()
                          if k not in ('length_m', 'gap_after_m')})
            discs[-1]['position_m'] = x + ln / 2.0
            parts.append({'name': it.get('name'), 'start_m': x,
                          'length_m': ln, 'length_status': 'from_geometry'})
            x += ln
            if gap:
                rule(f"gap_after_{it.get('name')}", gap)

    def rule(name, ln):
        nonlocal x
        if ln <= 0.0:
            return x
        parts.append({'name': name, 'start_m': x, 'length_m': ln,
                      'length_status': 'ASSUMED'})
        x += ln
        return x - ln / 2.0
    rule('shaft_nose', require_non_negative(shaft_front_m, 'shaft_front_m'))
    add(pump_elements)
    x_pump = x
    rule('pump_side_gap', require_non_negative(pump_side_gap_m,
                                               'pump_side_gap_m'))
    b1 = rule('pump_side_bearing', bw)
    add(inner_elements)
    rule('seal_pack_pump_side', seal)
    rule('seal_pack_turbine_side', seal)
    b2 = rule('turbine_side_bearing', bw)
    rule('turbine_side_gap', require_non_negative(turbine_side_gap_m,
                                                  'turbine_side_gap_m'))
    add(turbine_elements)
    rule('shaft_nut_end', require_non_negative(shaft_rear_m, 'shaft_rear_m'))
    return {'segments': [{'length_m': x_pump, 'diameter_m': dp},
                         {'length_m': x - x_pump, 'diameter_m': d}],
            'discs': discs,
            'bearings': [{'position_m': b1}, {'position_m': b2}],
            'parts': parts, 'bearing_span_m': b2 - b1, 'length_m': x,
            '_basis': (
                'inboard bearing arrangement, NASA SP-8107 (1974) Fig. '
                '30(a); seal pack length, bearing width, side gaps, web and '
                'shaft ends are ASSUMED layout rules shared with the drawn '
                'assembly')}


def disc_mass_properties(*, outer_radius_m: float, thickness_m: float,
                         density_kg_m3: float,
                         inner_radius_m: float = 0.0,
                         rim_mass_kg: float = 0.0,
                         rim_radius_m: Optional[float] = None) -> Dict:
    """Düz disk + (varsa) jantta toplanmış kanat kütlesi."""
    ro = require_positive(outer_radius_m, 'outer_radius_m')
    ri = require_non_negative(inner_radius_m, 'inner_radius_m')
    if ri >= ro:
        raise ValueError('inner_radius_m must be below outer_radius_m')
    t = require_positive(thickness_m, 'thickness_m')
    rho = require_positive(density_kg_m3, 'density_kg_m3')
    mb = require_non_negative(rim_mass_kg, 'rim_mass_kg')
    rb = ro if rim_radius_m is None else require_positive(rim_radius_m,
                                                          'rim_radius_m')
    m = rho * math.pi * (ro * ro - ri * ri) * t
    ip = m * (ro * ro + ri * ri) / 2.0 + mb * rb * rb
    idm = (m * (3.0 * (ro * ro + ri * ri) + t * t) / 12.0
           + mb * rb * rb / 2.0)
    return {'mass_kg': m + mb, 'polar_inertia_kg_m2': ip,
            'diametral_inertia_kg_m2': idm, 'length_m': t}


def impeller_mass_properties(impeller: Dict, *, bore_radius_m: float,
                             density_kg_m3: float) -> Dict:
    """``turbopump_design.design_impeller`` çıktısından kütle ve atalet.

    Göbek konturunun altı dolu dönel gövde + arka duvar + örtü + kanatlar.
    Duvar kalınlığı 0,03·D2 ASSUMED. Hacimler kontur çokgeninden Pappus /
    kesik koni toplamıyla.
    """
    rb = require_positive(bore_radius_m, 'bore_radius_m')
    rho = require_positive(density_kg_m3, 'density_kg_m3')
    try:
        prof = impeller['meridional_profile']
        hub, shr = prof['hub_rz_m'], prof['shroud_rz_m']
        d2 = impeller['exit']['diameter_m']
        z = impeller['blade']['count_used']
        tb = (impeller['blade']['thickness_inlet_m'],
              impeller['blade']['thickness_exit_m'])
        camber = impeller['blade']['camber_r_theta']
        M = impeller['blade']['meridional_length_m']
        zh = prof['axial_extent_m']
    except (KeyError, TypeError) as exc:
        raise ValueError(f'impeller is missing the field {exc}') from None
    if rb >= hub[0][0]:
        raise ValueError(
            f'shaft bore radius {rb * 1e3:.1f} mm is not below the impeller '
            f'eye hub radius {hub[0][0] * 1e3:.1f} mm: the shaft does not '
            'fit inside this impeller; raise the hub/tip ratio')
    wall = IMPELLER_WALL_PER_DIAMETER * d2
    r2 = d2 / 2.0

    # Göbek gövdesi: ∫π(r² − rb²)dz ve ∫(π/2)(r⁴ − rb⁴)dz (Simpson, parça)
    vol = ip = 0.0
    for (r_a, z_a), (r_b, z_b) in zip(hub, hub[1:]):
        dz = z_b - z_a
        rm = 0.5 * (r_a + r_b)
        vol += math.pi * dz * ((r_a ** 2 + 4 * rm ** 2 + r_b ** 2) / 6.0
                               - rb ** 2)
        ip += math.pi / 2.0 * dz * ((r_a ** 4 + 4 * rm ** 4 + r_b ** 4) / 6.0
                                    - rb ** 4)
    vol += math.pi * (r2 ** 2 - rb ** 2) * wall
    ip += math.pi / 2.0 * (r2 ** 4 - rb ** 4) * wall
    for (r_a, z_a), (r_b, z_b) in zip(shr, shr[1:]):
        ds = math.hypot(r_b - r_a, z_b - z_a)
        rm = 0.5 * (r_a + r_b)
        v = 2.0 * math.pi * rm * ds * wall
        vol += v
        ip += v * rm ** 2
    # Kanatlar: kamber boyu × yerel genişlik × yerel kalınlık × adet. Kamber
    # noktaları Bezier parametresinde eşit aralıklıdır (giriş kenarından D2'ye).
    n, nc, mc = len(shr), len(camber), 0.0

    def width(i):
        t = LE_F + (1.0 - LE_F) * i / (nc - 1)
        j = min(n - 2, int(t * (n - 1)))
        q = t * (n - 1) - j
        w0, w1 = (math.hypot(shr[k][0] - hub[k][0], shr[k][1] - hub[k][1])
                  for k in (j, j + 1))
        return w0 + (w1 - w0) * q
    dz = impeller['blade']['camber_z_m']
    for i in range(nc - 1):
        (r_a, t_a), (r_b, t_b) = camber[i], camber[i + 1]
        rm = 0.5 * (r_a + r_b)
        dm = math.hypot(r_b - r_a, dz[i + 1] - dz[i])
        ds = math.hypot(dm, rm * (t_b - t_a))
        tk = tb[0] + (tb[1] - tb[0]) * min(1.0, (mc + 0.5 * dm) / M)
        mc += dm
        v = z * ds * 0.5 * (width(i) + width(i + 1)) * tk
        vol += v
        ip += v * rm ** 2
    length = zh + wall
    m = rho * vol
    ip *= rho
    return {'mass_kg': m, 'polar_inertia_kg_m2': ip,
            'diametral_inertia_kg_m2': ip / 2.0 + m * length ** 2 / 12.0,
            'length_m': length, 'wall_thickness_m': wall,
            '_basis': ('volume of the drawn impeller (solid hub, back wall '
                       'and shroud 0.03 x D2 ASSUMED, blades from the '
                       'camber line) times the material density')}


# ===========================================================================
# Rotor bütünü
# ===========================================================================
def design_turbopump_rotor(*, speed_rpm: float, shaft_power_W: float,
                           pump_power_W: float, pump_design: Dict,
                           turbine_design: Dict, shaft_material: Dict,
                           impeller_material: Dict, disc_material: Dict,
                           disc_temperature_K: float,
                           propellant_class: str,
                           disc_elongation_pct: Optional[float] = None,
                           bearing_type: str = 'angular_contact_ball',
                           bearing_stiffness_N_m: Optional[float] = None
                           ) -> Dict:
    """Tek pompalı, konsol türbinli milin rotor ön tasarımı.

    ``pump_design``: ``turbopump_design.design_pump`` çıktısı;
    ``turbine_design``: ``turbine_design.design_turbine`` çıktısı.
    Malzemeler ``materials_db.get_material`` kayıtlarıdır. Pompa oturma çapı
    pompa torkundan, yatak oturma çapı mil toplam gücünden boyutlanır.
    ``bearing_stiffness_N_m`` verilmezse ``ball_bearing_stiffness`` modeli
    kullanılır; tabloda olmayan yatakta mesnet rijittir ve bu yazılır.
    """
    n = require_positive(speed_rpm, 'speed_rpm')
    p_total = require_positive(shaft_power_W, 'shaft_power_W')
    p_pump = require_positive(pump_power_W, 'pump_power_W')
    if p_pump > p_total * (1.0 + 1e-9):
        raise ValueError('pump_power_W must not exceed shaft_power_W')
    imp = (pump_design or {}).get('impeller')
    if not isinstance(imp, dict):
        raise ValueError('pump_design holds no impeller (status: '
                         f"{(pump_design or {}).get('status')!r}); the rotor "
                         'cannot be laid out')
    rows = [r for r in (turbine_design or {}).get('rows', ())
            if r.get('kind') == 'rotor']
    if not rows:
        raise ValueError('turbine_design holds no rotor row')
    for name, mat in (('shaft_material', shaft_material),
                      ('impeller_material', impeller_material),
                      ('disc_material', disc_material)):
        for k in ('yield_strength', 'density', 'elastic_modulus',
                  'poisson_ratio'):
            if not isinstance(mat, dict) or mat.get(k) is None:
                raise ValueError(f'{name} is missing {k}')
    w = n * math.pi / 30.0

    shaft = shaft_diameter(power_W=p_total, speed_rpm=n,
                           yield_strength_Pa=shaft_material['yield_strength'],
                           propellant_class=propellant_class,
                           pumps_on_shaft=1, turbine_overhung=True)
    bore = shaft['bearing_bore_m']
    seat_info = pump_seat_diameter(
        torsion_diameter_m=shaft_diameter(
            power_W=p_pump, speed_rpm=n,
            yield_strength_Pa=shaft_material['yield_strength'],
            turbine_overhung=False)['torsion_diameter_m'],
        bearing_bore_m=bore,
        hub_diameter_m=imp['eye']['hub_diameter_m'])
    seat = seat_info['diameter_m']
    bearing = bearing_assessment(bore, n, bearing_type)
    env = bearing_envelope(bore)
    stiff = None
    if bearing_stiffness_N_m is None and env is not None:
        stiff = ball_bearing_stiffness(bore_m=bore, speed_rpm=n,
                                       envelope=env)
        k_b = stiff['radial_stiffness_N_m']
    else:
        k_b = bearing_stiffness_N_m
    web = max(CASTING_WALL_MIN_M, WEB_PER_BORE * bore)

    imp_mass = impeller_mass_properties(
        imp, bore_radius_m=seat / 2.0,
        density_kg_m3=impeller_material['density'])
    dm = turbine_design['mean_diameter_m']
    discs, assess = [], []
    strength = strength_at_temperature(disc_material, disc_temperature_K)
    for i, r in enumerate(rows, start=1):
        h, c, z = r['height_mean_m'], r['chord_m'], r['count']
        ro = dm / 2.0 - h / 2.0
        if ro <= bore / 2.0:
            raise ValueError(
                f'turbine disc radius {ro * 1e3:.1f} mm does not clear the '
                f'shaft seat {bore / 2.0 * 1e3:.1f} mm; the turbine is too '
                'small for this shaft')
        # Kesit alanı çizilen aksiyon profilindendir (SP-8110 §3.3.2)
        area = bg.impulse_profile(r['inlet_angle_deg'], r['exit_angle_deg'],
                                  c, r['pitch_m'])['area']
        mb = disc_material['density'] * z * h * area
        rim = mb * (dm / 2.0) * w * w / (2.0 * math.pi * ro * c)
        st = uniform_disc_stresses(
            density_kg_m3=disc_material['density'],
            poisson_ratio=disc_material['poisson_ratio'], outer_radius_m=ro,
            inner_radius_m=bore / 2.0, speed_rad_s=w, rim_stress_Pa=rim)
        assess.append(dict(
            disc_assessment(st, yield_strength_Pa=strength[
                'yield_strength_Pa'],
                ultimate_strength_Pa=strength['ultimate_strength_Pa'],
                elongation_pct=disc_elongation_pct),
            row=i, stresses=st, rim_stress_Pa=rim, thickness_m=c,
            blade_section_area_m2=area, outer_radius_m=ro))
        discs.append(dict(disc_mass_properties(
            outer_radius_m=ro, inner_radius_m=bore / 2.0,
            thickness_m=c + 2.0 * DISC_RIM_MARGIN_M,
            density_kg_m3=disc_material['density'], rim_mass_kg=mb,
            rim_radius_m=dm / 2.0), name=f'turbine_disc_{i}'))
        discs[-1]['length_m'] = c
        if i < len(rows):
            # Rotor arkası boşluk + ara sıra + onun boşluğu [SP-8110 §2.4]
            mid = turbine_design['rows'][r['row']]
            ln = (mid['chord_m'] if mid['kind'] == 'stator' else
                  bg.nozzle_passages(turbine_design, mid['row'])[
                      'axial_length_mm'] * 1e-3)
            discs[-1]['gap_after_m'] = ROW_GAP_PER_CHORD * c + (
                1.0 + ROW_GAP_PER_CHORD) * ln

    stages = int(pump_design.get('stage_count', 1))
    imps = [dict(imp_mass, name=f'impeller_{i + 1}') for i in range(stages)]
    ind = pump_design.get('inducer')
    front: List[Dict] = []
    if ind:
        tip, hub = ind['inlet']['tip_diameter_m'], ind['inlet'][
            'hub_diameter_m']
        # İndüser: göbek HALKASI (içinden mil geçer) + çizilen kanat hacmi
        rho_i = impeller_material['density']
        kan = bg.inducer_blades(ind, thickness_m=imp['blade']['thickness_m'],
                                root_overlap_mm=0.0, points=161)[0]
        ext = kan['hub_extension_mm'] * 1e-3
        ln = ind['axial_length_m'] + ext
        if seat >= hub:
            raise ValueError(
                f'shaft seat {seat * 1e3:.1f} mm does not fit inside the '
                f'inducer hub {hub * 1e3:.1f} mm')
        body = disc_mass_properties(
            outer_radius_m=hub / 2.0, inner_radius_m=seat / 2.0,
            thickness_m=ln, density_kg_m3=rho_i)
        mb = rho_i * kan['count'] * bg.blade_volume_mm3(kan) * 1e-9
        rm2 = (tip ** 2 + hub ** 2) / 8.0
        front.append({'name': 'inducer', 'length_m': ln,
                      'mass_kg': body['mass_kg'] + mb,
                      'polar_inertia_kg_m2':
                          body['polar_inertia_kg_m2'] + mb * rm2,
                      'diametral_inertia_kg_m2':
                          body['diametral_inertia_kg_m2'] + mb * rm2 / 2.0})
        nose = shaft_in_spinner_m(hub / 2.0, seat / 2.0)
        datum = nose + ext
    else:
        nose = datum = 0.0
    side = max(SIDE_GAP_MIN_M, SIDE_GAP_PER_D2 * imp['exit']['diameter_m'])
    lay = inboard_bearing_layout(
        shaft_diameter_m=bore, pump_seat_diameter_m=min(seat, bore),
        pump_elements=front + imps[:1], inner_elements=imps[1:],
        turbine_elements=discs, shaft_front_m=nose,
        shaft_rear_m=DISC_RIM_MARGIN_M + (SHAFT_NUT_PER_BORE
                                          + SHAFT_END_PER_BORE) * bore,
        pump_side_gap_m=side + web,
        turbine_side_gap_m=web + max(TURBINE_GAP_MIN_M,
                                     TURBINE_GAP_PER_BORE * bore),
        bearing_width_m=None if env is None else env['width_m'],
        seal_length_m=2.0 * SEAL_PACK_FILL
        * SEAL_PACK_LENGTH_PER_SHAFT_DIAMETER * bore)
    #: Çizimin sıfırı (indüser ucunun giriş kenarı) bu yerleşimde nerede
    lay['datum_m'] = datum
    common = dict(segments=lay['segments'], discs=lay['discs'],
                  elastic_modulus_Pa=shaft_material['elastic_modulus'],
                  density_kg_m3=shaft_material['density'])
    rigid = critical_speeds(bearings=[dict(b) for b in lay['bearings']],
                            **common)
    if k_b is not None:
        for b in lay['bearings']:
            b['stiffness_N_m'] = k_b
    common['bearings'] = lay['bearings']
    crit = critical_speeds(**common)
    gyro = critical_speeds(gyroscopic=True, **common)
    m_shaft = shaft_material['density'] * sum(
        math.pi / 4.0 * s['diameter_m'] ** 2 * s['length_m']
        for s in lay['segments'])
    parts = [{'name': d['name'], 'mass_kg': d['mass_kg']}
             for d in lay['discs']] + [{'name': 'shaft', 'mass_kg': m_shaft}]
    return {
        'speed_rpm': n,
        'shaft': dict(shaft, pump_seat_diameter_m=seat, pump_seat=seat_info),
        'bearing': dict(bearing, stiffness=stiff), 'layout': lay,
        'disc_material_strength': strength, 'turbine_discs': assess,
        'critical_speed': dict(
            crit, first_critical_gyroscopic_rpm=gyro[
                'critical_speeds_rpm'][0],
            rigid_support_critical_rpm=rigid['critical_speeds_rpm'][0],
            bearing_support=('rigid' if k_b is None else 'elastic'),
            bearing_stiffness_N_m=k_b,
            bearing_stiffness_source=(
                'caller supplied' if bearing_stiffness_N_m is not None else
                'no bearing envelope tabulated for this bore; rigid supports '
                'overestimate the critical speed' if stiff is None else
                stiff['_basis']),
            verdict=critical_speed_verdict(n, crit['critical_speeds_rpm'])),
        'mass': {'rotating_total_kg': sum(p['mass_kg'] for p in parts),
                 'parts': parts,
                 '_basis': ('rotating parts only, from the drawn volumes; '
                            'housings, manifolds, bearings and seals are '
                            'NOT included, so this is not the turbopump '
                            'mass')},
        'not_modelled': dict(NOT_MODELLED)}
