# -*- coding: utf-8 -*-
"""Turbopompa türbini — ortalama hat (mean-line) ön tasarımı.

``turbopump_sizing.size_turbine`` yalnız çevre hızı ve kademe SAYISI verir.
Bu modül aynı girdiden gaz yolunu kurar: hız üçgenleri, statik durumlar,
nozul boğaz/çıkış alanı, kanat boyları, giriş kesri (kısmi giriş), kanat
sayıları, diyagram verimi ve verilebilen güç.

Mimariler
---------
``pressure_compounded``  n kademe; her kademe nozul + tek sıra aksiyon
                         kanadı, eşit iş (C1 ve üçgenler özdeş).
``velocity_compounded``  tek nozul + iki rotor sırası + ara stator (Curtis).
Reaksiyon kademesi MODELLENMEZ (küçük bir reaksiyon kesri girilebilir).

Denklemler [SP-125 §6.5, s. 238-257]
------------------------------------
Nozul:  C1 = k_n·√(r_c·C_önceki² + 2Δh_n)                      (6-121/6-151)
Kanat:  V2 = √(k_b²·V1² + 2η_nΔh_r)                             (6-132/6-135)
İş:     w = U·Σ(C cosα)                                         (6-128/6-146)
Statik sıcaklık her sırada toplam entalpinin korunumundan bulunur; bu
SP-125'in "reheat" terimleriyle (6-122, 6-136) cebirsel olarak özdeştir.
Basınç, izentropik düşüşten (p2/p1 = (1 − Δh/(cp·T1))^{γ/(γ−1)}). Toplam
düşüş, son sıranın statik basıncı tam çıkış basıncına inecek şekilde çözülür
(SP-125 örneği bunu yaklaşık bırakır: 27,46 ⟷ 27 psia).

Kaynaklar: [SP-125] Huzel & Huang, NASA SP-125 (1967) §6.5;
[SP-8110] NASA SP-8110, "Liquid Rocket Engine Turbines" (1974).
Birim SI, metinler İngilizce, çıktı JSON-güvenli; eksik girdi adıyla ret.
"""

import math
from typing import Dict, List, Optional, Sequence

from hrma.constants import R_UNIVERSAL
from hrma.analysis._input_guards import (
    require_non_negative, require_positive, require_whole_number)
from hrma.analysis.turbopump_sizing import (
    M_PER_IN, TURBINE_NOZZLE_ANGLE_DEG, TURBINE_NOZZLE_ANGLE_VALID,
    TURBINE_PITCH_SPEED_LIMIT_M_S, TURBINE_STAGES_MAX)

__all__ = [
    'ARCHITECTURES', 'gas_state', 'nozzle_throat_area_m2', 'march_rows',
    'design_turbine', 'compare_architectures', 'recommend_staging',
    'efficiency_at_velocity_ratio', 'partial_admission_factors',
    'tip_clearance_factor', 'NOT_MODELLED',
]

ARCHITECTURES = ('pressure_compounded', 'velocity_compounded')

# ===========================================================================
# Katsayılar — tek yerde, künyeli
# ===========================================================================
#: Nozul hız katsayısı: band 0,89-0,98 [SP-125 s. 240]; örnek 6-11: 0,96.
NOZZLE_VELOCITY_COEFF = 0.96
NOZZLE_VELOCITY_COEFF_BAND = (0.89, 0.98)
#: Kanat hız katsayısı: band 0,80-0,90 [SP-125 s. 243]; örnek 6-11: 0,89.
BLADE_VELOCITY_COEFF = 0.89
BLADE_VELOCITY_COEFF_BAND = (0.80, 0.90)
#: Boğaz alan katsayısı 0,95-0,99 [SP-125 s. 240]; örnek 0,97.
THROAT_AREA_COEFF = 0.97
#: Çıkış/kanat alan katsayısı; örnek 6-11: 0,95.
EXIT_AREA_COEFF = 0.95
#: Kademeler arası taşıma oranı 0,4-1 [SP-125 s. 248]; örnek 6-11: 0,91.
CARRYOVER_RATIO = 0.91
#: Makine verimi (mekanik + kaçak + disk sürtünmesi): SP-125 örnek 6-11'in
#: geri hesabı 0,852 [s. 255]. TEK örnekten gelir → çıktıda ASSUMED.
MACHINE_EFFICIENCY = 0.852
#: Kanat kenarı tıkanması: SP-8110 Tablo VIII 0,871-0,916; SP-125 örneği 0,92.
EDGE_COEFF = 0.90
#: Kanat çıkış açısı girişten 5-15° küçük [SP-125 s. 243].
BLADE_EXIT_ANGLE_REDUCTION_DEG = 5.0
#: Kanat girişi bir önceki sıranın çıkışından %8 yüksek [SP-125 s. 247].
BLADE_HEIGHT_STEP = 1.08
#: Kanat ucu boşluğu: boyun %1'i, en az 0,0075 in [SP-8110 §3.4.1.1.6 ve
#: Tablo V'in en küçüğü, J-2 Mark 15-F].
BLADE_TIP_CLEARANCE_RATIO = 0.01
BLADE_TIP_CLEARANCE_MIN_M = 0.0075 * M_PER_IN
#: Uç boşluğu kaybı, aksiyon kademesi [SP-8110 Şekil 29, s. 43]: η_c/η_0 =
#: 1 − 1,65·(boşluk/boy). Okuma: %3,6'da 0,944, %11,8'de 0,805 (±0,005);
#: %3,6'nın altı sıfıra doğrusal uzatmadır.
TIP_CLEARANCE_LOSS_SLOPE = 1.65
TIP_CLEARANCE_RATIO_PUBLISHED_MAX = 0.118
#: Kanat açıklık/kiriş 1,3-2,5; katılık 1,4-2,0 [SP-125 s. 243].
BLADE_ASPECT_RATIO = 1.3
BLADE_SOLIDITY = 1.7
#: Nozul boyu/boğaz açıklığı: J-2 Mark 15-F 0,420/0,130 [SP-8110 Tablo VIII].
NOZZLE_ASPECT_RATIO = 0.420 / 0.130
#: Kısmi giriş kuralı: yayımlanmış TAM girişli roket türbinlerinin en kısa
#: nozul boyu (J-2 Mark 15-F 0,420 in, SP-8110 Tablo VIII).
FULL_ADMISSION_HEIGHT_MIN_M = 0.420 * M_PER_IN
#: Kanat boyu/çap üst sınırı (B1 §1.4 T5 bandı 0,05-0,15; kaynak
#: doğrulanmadı — SP-125 örneğinde 0,056-0,126).
BLADE_HEIGHT_RATIO_MAX = 0.15
#: İki sıralı hız bileşik kademede %10 reaksiyon önerilir: ilk rotorda yok,
#: üçte ikisi statorda, üçte biri ikinci rotorda [SP-8110 §3.2.3.1, s. 93].
VC_REACTION_DEFAULT = 0.10
VC_REACTION_SPLIT_DEFAULT = (0.0, 2.0 / 3.0, 1.0 / 3.0)
#: Reaksiyon kademesi %25-50 [SP-8110 §2.2.3, s. 28]; altı "küçük reaksiyonlu
#: aksiyon" sayılır (J-2 Mark 15-F: %11,6, Tablo VII).
REACTION_STAGE_MIN = 0.25
#: Yayımlanmış kısmi giriş deneylerinin en küçük kesri [SP-8110 Şekil 20].
ADMISSION_MIN_PUBLISHED = 0.12

COEFFICIENT_SOURCE = (
    'NASA SP-125 (Huzel & Huang 1967) Sec. 6.5 pp. 240-255: k_n 0.89-0.98 '
    '(0.96 used), k_b 0.80-0.90 (0.89 used), throat area coefficient 0.97, '
    'exit area coefficient 0.95, carryover 0.91 (sample calculation 6-11), '
    'blade aspect ratio 1.3-2.5, solidity 1.4-2.0. Blade edge coefficient '
    '0.90 and nozzle aspect ratio 3.2: NASA SP-8110 (1974) Table VIII.')

#: SP-8110 Şekil 13 (s. 17) sayısallaştırması: U/C0 -> η(T-S) [%].
#: 250 dpi görüntüden sütun taraması; belirsizlik ±1 puan.
_FIG13 = {
    1: ((0.04, 12.3), (0.06, 18.4), (0.08, 24.3), (0.10, 30.1),
        (0.12, 35.4), (0.14, 40.7), (0.17, 47.1), (0.20, 54.7),
        (0.23, 60.5), (0.25, 64.1), (0.30, 72.2), (0.35, 77.3),
        (0.40, 79.6), (0.43, 80.0), (0.45, 79.4), (0.50, 77.8),
        (0.55, 74.1), (0.58, 71.0)),
    2: ((0.04, 19.0), (0.06, 27.3), (0.08, 34.9), (0.10, 42.2),
        (0.12, 48.8), (0.15, 56.5), (0.17, 61.0), (0.20, 66.2),
        (0.23, 68.8), (0.25, 67.7), (0.28, 61.8)),
}
#: SP-8110 Şekil 20 (s. 27): η(ε)/η(ε=1), U/C0 = 0,20/0,25/0,30/0,35/0,378.
#: Elle okuma, ±1 puan; 3,75 in çaplı tek bir deney türbini.
_FIG20_U = (0.20, 0.25, 0.30, 0.35, 0.378)
_FIG20 = {
    1.00: (46.2, 54.6, 61.0, 65.7, 67.7),
    0.51: (44.3, 51.8, 58.0, 62.3, 63.8),
    0.31: (43.7, 51.0, 57.2, 60.8, 62.1),
    0.12: (42.9, 48.7, 53.4, 56.0, 56.4),
}

NOT_MODELLED = {
    'reaction_staging': (
        'Reaction stages are NOT modelled; NASA SP-8110 Sec. 3.1.4 '
        'recommends them above an isentropic velocity ratio of 0.45.'),
    'windage_loss': (
        'Windage of the inactive arc is NOT quantified: NASA SP-8110 Eq. 12 '
        'gives it without stating the units of density and speed. The '
        'measured partial-admission penalty of SP-8110 Fig. 20 is reported '
        'instead, for one 3.75 in test turbine.'),
    'secondary_and_clearance_losses': (
        'Secondary flow and incidence losses are NOT computed; they are '
        'lumped in the machine efficiency, which is taken from one large '
        'worked example (NASA SP-125 6-11). Small turbines tested lower: the '
        'Atlas sustainer turbine (6 in) reached 46 % where this model gives '
        '67 %. Tip clearance is included from NASA SP-8110 Fig. 29.'),
    'off_design_map': 'Off-design turbine performance is NOT modelled.',
    'supersonic_nozzle_contour': (
        'The converging-diverging nozzle contour is NOT designed, only its '
        'throat and exit areas.'),
    'blade_vibration': 'Blade natural frequencies are NOT computed.',
}


# ===========================================================================
# Gaz
# ===========================================================================
def _gas(gas: Dict) -> Dict:
    """Gaz sözlüğünü doğrular; çevrim çözücüsünün ``gas`` alanıyla uyumlu."""
    if not isinstance(gas, dict):
        raise ValueError('gas must be a dictionary with cp_J_kgK, gamma and '
                         'R_J_kgK or molecular_weight')
    for key in ('cp_J_kgK', 'gamma'):
        if gas.get(key) is None:
            raise ValueError(f'gas is missing {key}')
    cp = require_positive(gas['cp_J_kgK'], 'gas.cp_J_kgK')
    g = require_positive(gas['gamma'], 'gas.gamma')
    if g <= 1.0:
        raise ValueError('gas.gamma must exceed 1')
    if gas.get('R_J_kgK') is not None:
        r = require_positive(gas['R_J_kgK'], 'gas.R_J_kgK')
    elif gas.get('molecular_weight') is not None:
        r = R_UNIVERSAL / require_positive(gas['molecular_weight'],
                                           'gas.molecular_weight')
    else:
        raise ValueError('gas is missing R_J_kgK or molecular_weight')
    dev = g * r / (g - 1.0) / cp - 1.0
    if abs(dev) > 0.15:
        raise ValueError(
            f'gas properties are inconsistent: gamma*R/(gamma-1) differs '
            f'from cp_J_kgK by {dev * 100:.1f} % (limit 15 %)')
    return {'cp': cp, 'gamma': g, 'R': r, 'inconsistency_rel': dev}


def gas_state(gas: Dict, inlet_total_temperature_K: float,
              inlet_total_pressure_Pa: float,
              exit_static_pressure_Pa: float) -> Dict:
    """İzentropik düşüş ve fışkırma hızı (toplam-statik)."""
    g = _gas(gas)
    t0 = require_positive(inlet_total_temperature_K,
                          'inlet_total_temperature_K')
    p0 = require_positive(inlet_total_pressure_Pa, 'inlet_total_pressure_Pa')
    pe = require_positive(exit_static_pressure_Pa, 'exit_static_pressure_Pa')
    if pe >= p0:
        raise ValueError('exit_static_pressure_Pa must be below '
                         'inlet_total_pressure_Pa')
    k = (g['gamma'] - 1.0) / g['gamma']
    dh = g['cp'] * t0 * (1.0 - (pe / p0) ** k)
    return {'isentropic_work_J_kg': dh,
            'spouting_velocity_m_s': math.sqrt(2.0 * dh),
            'pressure_ratio': p0 / pe,
            'critical_pressure_ratio': (
                (g['gamma'] + 1.0) / 2.0) ** (1.0 / k)}


def nozzle_throat_area_m2(gas: Dict, mass_flow_kg_s: float,
                          total_temperature_K: float,
                          total_pressure_Pa: float,
                          area_coefficient: float =
                          THROAT_AREA_COEFF) -> float:
    """Tıkanmış nozul toplam boğaz alanı [SP-125 eş. 6-123]."""
    g = _gas(gas)
    m = require_positive(mass_flow_kg_s, 'mass_flow_kg_s')
    t = require_positive(total_temperature_K, 'total_temperature_K')
    p = require_positive(total_pressure_Pa, 'total_pressure_Pa')
    c = require_positive(area_coefficient, 'area_coefficient')
    gm = g['gamma']
    flux = p * math.sqrt(gm / (g['R'] * t)) * (2.0 / (gm + 1.0)) ** (
        (gm + 1.0) / (2.0 * (gm - 1.0)))
    return m / (c * flux)


# ===========================================================================
# Sıra yürüyüşü
# ===========================================================================
def march_rows(gas: Dict, *, total_temperature_K: float,
               total_pressure_Pa: float, pitch_speed_m_s: float,
               rows: Sequence[Dict],
               nozzle_velocity_coefficient: float = NOZZLE_VELOCITY_COEFF,
               blade_velocity_coefficient: float = BLADE_VELOCITY_COEFF,
               carryover_ratio: float = CARRYOVER_RATIO) -> Dict:
    """Verilen izentropik düşüşlerle sıraları yürütür.

    ``rows``: ``{'kind': 'nozzle'|'rotor'|'stator', 'drop_J_kg': Δh_is,
    'exit_angle_deg': açı ya da None}``. Açılar dönme düzleminden ölçülür.
    ``exit_angle_deg`` None: rotor β_çıkış = β_giriş − 5°, stator α_çıkış =
    α_giriş; nozul için açı zorunludur.
    """
    g = _gas(gas)
    cp, k = g['cp'], (g['gamma'] - 1.0) / g['gamma']
    u = require_positive(pitch_speed_m_s, 'pitch_speed_m_s')
    t = require_positive(total_temperature_K, 'total_temperature_K')
    p = require_positive(total_pressure_Pa, 'total_pressure_Pa')
    kn = require_positive(nozzle_velocity_coefficient,
                          'nozzle_velocity_coefficient')
    kb = require_positive(blade_velocity_coefficient,
                          'blade_velocity_coefficient')
    rc = require_non_negative(carryover_ratio, 'carryover_ratio')
    eta_n = kn ** 2
    # sıraya giren mutlak hız ve dönme yönündeki bileşeni
    c_in, a_in = 0.0, math.pi / 2.0
    stations: List[Dict] = []
    work = 0.0
    first = True
    for i, row in enumerate(rows):
        kind = row.get('kind')
        dh = require_non_negative(row.get('drop_J_kg'),
                                  f'rows[{i}].drop_J_kg')
        if dh >= cp * t:
            raise ValueError(f'rows[{i}].drop_J_kg exceeds the available '
                             'enthalpy')
        p_out = p * (1.0 - dh / (cp * t)) ** (1.0 / k)
        ang = row.get('exit_angle_deg')
        if kind == 'nozzle':
            if ang is None:
                raise ValueError(f'rows[{i}].exit_angle_deg is required for '
                                 'a nozzle')
            kin = 0.0 if first else rc * c_in ** 2
            v_out = kn * math.sqrt(kin + 2.0 * dh)
            t_out = t + (c_in ** 2 - v_out ** 2) / (2.0 * cp)
            a_out = math.radians(ang)
            st = {'kind': kind, 'frame': 'absolute'}
            c_in, a_in = v_out, a_out
        elif kind == 'stator':
            v_out = math.sqrt(kb ** 2 * c_in ** 2 + 2.0 * eta_n * dh)
            t_out = t + (c_in ** 2 - v_out ** 2) / (2.0 * cp)
            a_out = a_in if ang is None else math.radians(ang)
            st = {'kind': kind, 'frame': 'absolute',
                  'inlet_velocity_m_s': c_in,
                  'inlet_angle_deg': math.degrees(a_in)}
            c_in, a_in = v_out, a_out
        elif kind == 'rotor':
            ct, ca = c_in * math.cos(a_in), c_in * math.sin(a_in)
            if ct <= u:
                raise ValueError(
                    f'rows[{i}]: the pitch speed {u:.0f} m/s is not below '
                    f'the tangential gas velocity {ct:.0f} m/s; this rotor '
                    'row would do no work')
            v1 = math.hypot(ct - u, ca)
            b1 = math.atan2(ca, ct - u)
            v_out = math.sqrt(kb ** 2 * v1 ** 2 + 2.0 * eta_n * dh)
            t_out = t + (v1 ** 2 - v_out ** 2) / (2.0 * cp)
            b2 = (b1 - math.radians(BLADE_EXIT_ANGLE_REDUCTION_DEG)
                  if ang is None else math.radians(ang))
            if b2 <= 0.0:
                raise ValueError(f'rows[{i}]: non-positive blade exit angle')
            a_out = b2
            # çıkışta mutlak hız: dönmeye TERS bileşen artı sayılır
            c2t, c2a = v_out * math.cos(b2) - u, v_out * math.sin(b2)
            w = u * (ct + c2t)
            work += w
            st = {'kind': kind, 'frame': 'relative',
                  'inlet_velocity_m_s': v1,
                  'inlet_angle_deg': math.degrees(b1),
                  'work_J_kg': w,
                  'absolute_exit_velocity_m_s': math.hypot(c2t, c2a),
                  'absolute_exit_angle_deg': math.degrees(
                      math.atan2(c2a, c2t))}
            c_in, a_in = math.hypot(c2t, c2a), math.atan2(c2a, c2t)
        else:
            raise ValueError(f"rows[{i}].kind must be 'nozzle', 'rotor' or "
                             f"'stator'; got {kind!r}")
        first = False
        t, p = t_out, p_out
        rho = p / (g['R'] * t)
        st.update({
            'isentropic_drop_J_kg': dh, 'exit_velocity_m_s': v_out,
            'exit_angle_deg': math.degrees(a_out),
            'static_pressure_Pa': p, 'static_temperature_K': t,
            'density_kg_m3': rho,
            'exit_mach': v_out / math.sqrt(g['gamma'] * g['R'] * t)})
        stations.append(st)
    return {'stations': stations, 'work_J_kg': work,
            'exit_static_pressure_Pa': p, 'exit_static_temperature_K': t,
            'exit_absolute_velocity_m_s': c_in,
            'exit_absolute_angle_deg': math.degrees(a_in)}


def _solve_drops(gas, t0, p0, pe, u, arch, n, alpha, reaction, angles,
                 coeffs, split=VC_REACTION_SPLIT_DEFAULT):
    """Son statik basınç = pe olacak düşüş dağılımı (ikiye bölme).

    pressure_compounded: ilk nozul düşüşü a; sonraki nozullar C'yi eşitler.
    velocity_compounded: reaksiyon payı üç kanat sırasına ``split`` ile
    dağılır.
    """
    dh = gas_state(gas, t0, p0, pe)['isentropic_work_J_kg']
    kn = coeffs['nozzle_velocity_coefficient']
    rc = coeffs['carryover_ratio']

    def build(scale):
        if arch == 'velocity_compounded':
            r = reaction * dh * scale
            kinds = (('nozzle', dh * scale * (1.0 - reaction), alpha),
                     ('rotor', r * split[0], angles.get('rotor')),
                     ('stator', r * split[1], angles.get('stator')),
                     ('rotor', r * split[2], angles.get('rotor_2')))
            rows = [{'kind': k, 'drop_J_kg': d, 'exit_angle_deg': a}
                    for k, d, a in kinds]
            return march_rows(gas, total_temperature_K=t0,
                              total_pressure_Pa=p0, pitch_speed_m_s=u,
                              rows=rows, **coeffs)
        r = reaction * dh / n
        first = dh * scale * (1.0 - reaction) / n
        rows = [{'kind': 'nozzle', 'drop_J_kg': first,
                 'exit_angle_deg': alpha},
                {'kind': 'rotor', 'drop_J_kg': r,
                 'exit_angle_deg': angles.get('rotor')}]
        res = march_rows(gas, total_temperature_K=t0, total_pressure_Pa=p0,
                         pitch_speed_m_s=u, rows=rows, **coeffs)
        for _ in range(1, n):
            c1 = res['stations'][0]['exit_velocity_m_s']
            c2 = res['exit_absolute_velocity_m_s']
            nxt = max(0.0, 0.5 * ((c1 / kn) ** 2 - rc * c2 ** 2))
            rows += [dict(rows[0], drop_J_kg=nxt), dict(rows[1])]
            res = march_rows(gas, total_temperature_K=t0,
                             total_pressure_Pa=p0, pitch_speed_m_s=u,
                             rows=rows, **coeffs)
        return res

    lo, hi = 0.5, 1.0
    # üst uç: basınç pe'nin altına inene kadar büyüt
    for _ in range(60):
        try:
            if build(hi)['exit_static_pressure_Pa'] <= pe:
                break
        except ValueError:
            break
        hi *= 1.05
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        try:
            low = build(mid)['exit_static_pressure_Pa'] <= pe
        except ValueError as exc:
            if 'exceeds the available' not in str(exc):
                raise
            low = True
        if low:
            hi = mid
        else:
            lo = mid
    return build(lo), dh


# ===========================================================================
# Bilgi eğrileri
# ===========================================================================
def _interp(table, x):
    if x <= table[0][0]:
        return table[0][1]
    for (x0, y0), (x1, y1) in zip(table, table[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return table[-1][1]


def efficiency_at_velocity_ratio(velocity_ratio: float,
                                 rows: int) -> Dict:
    """SP-8110 Şekil 13 (tipik eğri) — BİLGİ; çevrim verimini değiştirmez."""
    x = require_positive(velocity_ratio, 'velocity_ratio')
    if rows not in _FIG13:
        raise ValueError('rows must be 1 or 2 (NASA SP-8110 Fig. 13 curves '
                         'digitised here)')
    t = _FIG13[rows]
    inside = t[0][0] <= x <= t[-1][0]
    return {'velocity_ratio': x, 'rows': rows,
            'efficiency': _interp(t, x) / 100.0 if inside else None,
            'status': 'interpolated' if inside else 'outside_curve',
            '_basis': (
                'NASA SP-8110 (1974) Fig. 13 p. 17, typical total-to-static '
                'efficiency of impulse staging, digitised +-1 point; full '
                'admission, large turbines')}


def partial_admission_factors(admission_fraction: float,
                              velocity_ratio: float,
                              blade_pitch_m: float,
                              active_arc_m: float,
                              velocity_retention: float) -> Dict:
    """Kısmi giriş verim çarpanları — iki bağımsız kaynak.

    * Stenning [SP-8110 eş. 13]: süpürme + momentum kaybı,
      (1 + K(1 − p/3f))/(1 + K), K = V_çıkış/V_giriş.
    * Şekil 20 ölçümü: η(ε)/η(1), 3,75 in çaplı deney türbini (rüzgâr
      kaybı dahil).
    """
    e = require_positive(admission_fraction, 'admission_fraction')
    if e > 1.0 + 1e-12:
        raise ValueError('admission_fraction must not exceed 1')
    x = require_positive(velocity_ratio, 'velocity_ratio')
    p = require_positive(blade_pitch_m, 'blade_pitch_m')
    f = require_positive(active_arc_m, 'active_arc_m')
    kk = require_positive(velocity_retention, 'velocity_retention')
    if e >= 1.0:
        sten = 1.0
        meas, status = 1.0, 'full_admission'
    else:
        sten = (1.0 + kk * (1.0 - p / (3.0 * f))) / (1.0 + kk)
        xc = min(max(x, _FIG20_U[0]), _FIG20_U[-1])
        levels = sorted(_FIG20)
        ratios = [(lv, _interp(list(zip(_FIG20_U, _FIG20[lv])), xc)
                   / _interp(list(zip(_FIG20_U, _FIG20[1.00])), xc))
                  for lv in levels]
        meas = _interp(ratios, e)
        status = ('interpolated' if e >= levels[0] and xc == x
                  else 'held_at_data_edge')
    return {'stenning_factor': sten, 'measured_factor': meas,
            'measured_factor_status': status,
            '_basis': (
                'Stenning scavenging/momentum factor: NASA SP-8110 Eq. 13. '
                'Measured factor: SP-8110 Fig. 20 (3.75 in test turbine, '
                'admission 12-100 %, U/C0 0.20-0.378), read +-1 point; '
                'includes windage. The measured factor is the one applied.')}


def tip_clearance_factor(blade_height_m: float) -> Dict:
    """Uç boşluğu verim çarpanı, %1 boşluklu kanada göre [SP-8110 Şekil 29].

    Makine verimi (SP-125 örnek 6-11) %1 mertebesinde boşluğu zaten içerir;
    çarpan yalnız kısa kanadın FAZLASIDIR (uzun kanatta tam 1).
    """
    h = require_positive(blade_height_m, 'blade_height_m')
    c = max(BLADE_TIP_CLEARANCE_RATIO * h, BLADE_TIP_CLEARANCE_MIN_M)
    x = c / h
    f = max(0.0, 1.0 - TIP_CLEARANCE_LOSS_SLOPE * x) / (
        1.0 - TIP_CLEARANCE_LOSS_SLOPE * BLADE_TIP_CLEARANCE_RATIO)
    return {'clearance_m': c, 'clearance_to_height': x, 'factor': f,
            'status': ('within_published_data'
                       if x <= TIP_CLEARANCE_RATIO_PUBLISHED_MAX
                       else 'extrapolated'),
            '_basis': ('NASA SP-8110 (1974) Fig. 29, impulse stage: '
                       'eta/eta0 = 1 - 1.65 x clearance/height; clearance 1 '
                       '% of the height, not less than 0.0075 in (Table V), '
                       'relative to a 1 % blade')}


def recommend_staging(pitch_speed_limit_m_s: float,
                      spouting_velocity_m_s: float) -> Dict:
    """Mimari önerisi: sınırdaki tek kademe hız oranından [SP-8110 §3.1.4]."""
    u = require_positive(pitch_speed_limit_m_s, 'pitch_speed_limit_m_s')
    c0 = require_positive(spouting_velocity_m_s, 'spouting_velocity_m_s')
    x = u / c0
    if x > 0.45:
        arch, n, why = ('pressure_compounded', 1, (
            'above 0.45 NASA SP-8110 recommends reaction staging, which is '
            'not modelled; a single impulse row at its optimum pitch speed '
            'is used instead'))
    elif x >= 0.30:
        arch, n, why = ('pressure_compounded', 1, (
            'a single-row impulse stage delivers its best performance '
            'between 0.30 and 0.40'))
    elif x >= 0.20:
        arch, n, why = ('velocity_compounded', 1, (
            'two-row velocity compounding is recommended between 0.20 and '
            '0.30'))
    else:
        arch, n, why = ('velocity_compounded', 1, (
            'below 0.20 a second row recovers part of the loss (about 10 '
            'points below 0.15); a third row is not modelled'))
    return {'architecture': arch, 'stage_count': n,
            'velocity_ratio_at_limit': x, 'reason': why,
            '_basis': 'NASA SP-8110 (1974) Sec. 3.1.4, p. 83'}


# ===========================================================================
# Tasarım
# ===========================================================================
def _coprime(z, others):
    """z'yi, listedekilerle ortak böleni kalmayana dek büyütür [SP-125 s.243]."""
    while any(math.gcd(z, o) > 1 for o in others if o > 1):
        z += 1
    return z


def design_turbine(*,
                   gas: Dict,
                   inlet_total_temperature_K: float,
                   inlet_total_pressure_Pa: float,
                   exit_static_pressure_Pa: float,
                   mass_flow_kg_s: float,
                   shaft_speed_rpm: float,
                   architecture: str,
                   stage_count: int = 1,
                   pitch_speed_limit_m_s: float =
                   TURBINE_PITCH_SPEED_LIMIT_M_S,
                   pitch_speed_m_s: Optional[float] = None,
                   nozzle_angle_deg: float = TURBINE_NOZZLE_ANGLE_DEG,
                   blade_exit_angles_deg: Optional[Dict] = None,
                   reaction_fraction: Optional[float] = None,
                   reaction_split: Optional[Sequence[float]] = None,
                   nozzle_velocity_coefficient: float =
                   NOZZLE_VELOCITY_COEFF,
                   blade_velocity_coefficient: float = BLADE_VELOCITY_COEFF,
                   carryover_ratio: float = CARRYOVER_RATIO,
                   machine_efficiency: float = MACHINE_EFFICIENCY,
                   required_power_W: Optional[float] = None,
                   cycle_efficiency: Optional[float] = None,
                   blade_density_kg_m3: Optional[float] = None) -> Dict:
    """Ortalama hat türbin tasarımı.

    Çevre hızı: verilmezse optimum (C1·cosα/2 tek sıra, C1·cosα/4 iki sıra;
    SP-125 s. 242, 247) ile ``pitch_speed_limit_m_s``'in küçüğü. Sınır,
    TÜRBİNİN kendi yapısal sınırıdır (``rotor_design.disc_speed_limit`` ya da
    450 m/s pratik bandı); pompa çark uç hızı KULLANILMAZ. Sınır bağlayıcıysa
    çap yine türbinin kendi büyüklüğüdür ve yayımlanır: "izin verilen en
    yüksek çevre hızı + gereken en az kademe" [SP-8110 §3.1.4].
    """
    if architecture not in ARCHITECTURES:
        raise ValueError(f'architecture must be one of {ARCHITECTURES}; got '
                         f'{architecture!r}')
    n = require_whole_number(stage_count, 'stage_count')
    if architecture == 'velocity_compounded' and n != 1:
        raise ValueError('velocity_compounded is modelled as one stage with '
                         'two rotor rows; stage_count must be 1')
    if not (1 <= n <= TURBINE_STAGES_MAX):
        raise ValueError(f'stage_count must be 1-{TURBINE_STAGES_MAX}')
    mdot = require_positive(mass_flow_kg_s, 'mass_flow_kg_s')
    rpm = require_positive(shaft_speed_rpm, 'shaft_speed_rpm')
    u_lim = require_positive(pitch_speed_limit_m_s, 'pitch_speed_limit_m_s')
    alpha = require_positive(nozzle_angle_deg, 'nozzle_angle_deg')
    if not (TURBINE_NOZZLE_ANGLE_VALID[0] <= alpha
            <= TURBINE_NOZZLE_ANGLE_VALID[1]):
        raise ValueError(f'nozzle_angle_deg {alpha:g} is outside '
                         f'{TURBINE_NOZZLE_ANGLE_VALID}')
    if reaction_fraction is None:
        react = (VC_REACTION_DEFAULT if architecture == 'velocity_compounded'
                 else 0.0)
    else:
        react = require_non_negative(reaction_fraction, 'reaction_fraction')
    if react >= REACTION_STAGE_MIN:
        raise ValueError(
            f'reaction_fraction {react:g} is a reaction stage (NASA SP-8110 '
            'Sec. 2.2.3: 25-50 %), which is not modelled')
    split = (VC_REACTION_SPLIT_DEFAULT if reaction_split is None
             else tuple(require_non_negative(x, 'reaction_split')
                        for x in reaction_split))
    if len(split) != 3 or abs(sum(split) - 1.0) > 1e-9:
        raise ValueError('reaction_split must hold three fractions (first '
                         'rotor, stator, second rotor) that sum to 1')
    if reaction_split is not None and architecture != 'velocity_compounded':
        raise ValueError('reaction_split applies to velocity_compounded only')
    eta_m = require_positive(machine_efficiency, 'machine_efficiency')
    if eta_m > 1.0:
        raise ValueError('machine_efficiency must not exceed 1')
    angles = dict(blade_exit_angles_deg or {})
    unknown = set(angles) - {'rotor', 'stator', 'rotor_2'}
    if unknown:
        raise ValueError('unknown blade_exit_angles_deg keys: '
                         f'{sorted(unknown)}')
    g = _gas(gas)
    st = gas_state(gas, inlet_total_temperature_K, inlet_total_pressure_Pa,
                   exit_static_pressure_Pa)
    t0, p0, pe = (float(inlet_total_temperature_K),
                  float(inlet_total_pressure_Pa),
                  float(exit_static_pressure_Pa))
    c0 = st['spouting_velocity_m_s']
    coeffs = {'nozzle_velocity_coefficient': nozzle_velocity_coefficient,
              'blade_velocity_coefficient': blade_velocity_coefficient,
              'carryover_ratio': carryover_ratio}
    rows_per_stage = 2 if architecture == 'velocity_compounded' else 1
    notes: List[Dict] = []

    # --- Çevre hızı ------------------------------------------------------
    ca = math.cos(math.radians(alpha))
    kn = require_positive(nozzle_velocity_coefficient,
                          'nozzle_velocity_coefficient')
    if pitch_speed_m_s is not None:
        u = require_positive(pitch_speed_m_s, 'pitch_speed_m_s')
        source = 'caller_supplied'
        res, dh = _solve_drops(gas, t0, p0, pe, u, architecture, n, alpha,
                               react, angles, coeffs, split)
        u_opt = (res['stations'][0]['exit_velocity_m_s'] * ca
                 / (2.0 * rows_per_stage))
    else:
        u = min(u_lim, kn * c0 / math.sqrt(n) * ca / (2.0 * rows_per_stage))
        for _ in range(60):
            res, dh = _solve_drops(gas, t0, p0, pe, u, architecture, n,
                                   alpha, react, angles, coeffs, split)
            u_opt = (res['stations'][0]['exit_velocity_m_s'] * ca
                     / (2.0 * rows_per_stage))
            new = min(u_lim, u_opt)
            if abs(new - u) <= 1e-10 * u:
                break
            u = new
        source = ('turbine_optimum' if u_opt <= u_lim
                  else 'turbine_structural_limit')
    if u > u_lim * (1.0 + 1e-12):
        notes.append({'field': 'pitch_speed', 'status': 'above_limit',
                      'message': (f'the supplied pitch speed {u:.0f} m/s '
                                  f'exceeds the limit {u_lim:.0f} m/s')})
    omega = rpm * math.pi / 30.0
    dm = 2.0 * u / omega
    ratio_1 = u / c0
    # Çok kademede pay √ΣU² [SP-8110 §2.1.3]; hız bileşik tek kademedir ve
    # Tablo I'de U/C0 tek U ile verilir.
    ratio_sp = math.sqrt(n) * u / c0

    # --- Nozul ------------------------------------------------------------
    stations = res['stations']
    s1 = stations[0]
    pr_noz = p0 / s1['static_pressure_Pa']
    choked = pr_noz >= st['critical_pressure_ratio']
    a_exit = mdot / (s1['density_kg_m3'] * s1['exit_velocity_m_s']
                     * EXIT_AREA_COEFF)
    a_throat = (nozzle_throat_area_m2(gas, mdot, t0, p0) if choked
                else a_exit)
    sin_a = math.sin(math.radians(alpha))
    h_full = a_exit / (math.pi * dm * sin_a * EDGE_COEFF)

    # --- Giriş kesri: ε·h = h_tam ----------------------------------------
    h_min = min(FULL_ADMISSION_HEIGHT_MIN_M, BLADE_HEIGHT_RATIO_MAX * dm)
    if h_full >= h_min:
        eps, h_noz = 1.0, h_full
    else:
        eps = max(h_full / h_min, ADMISSION_MIN_PUBLISHED)
        h_noz = h_full / eps
        if eps == ADMISSION_MIN_PUBLISHED and h_noz < h_min:
            notes.append({
                'field': 'blade_height', 'status': 'below_published_range',
                'message': (
                    f'the gas flow is so small that even at the lowest '
                    f'published arc of admission ({ADMISSION_MIN_PUBLISHED:.0%}'
                    f', NASA SP-8110 Fig. 20) the nozzle height is only '
                    f'{h_noz * 1e3:.2f} mm; leakage and clearance losses are '
                    'not covered by this model. A smaller pitch diameter '
                    '(higher shaft speed) or a lower exhaust pressure is '
                    'needed.')})
    if h_noz > BLADE_HEIGHT_RATIO_MAX * dm:
        notes.append({
            'field': 'blade_height_ratio', 'status': 'out_of_design_band',
            'message': (
                f'nozzle height/diameter {h_noz / dm:.3f} exceeds '
                f'{BLADE_HEIGHT_RATIO_MAX:g} (design band of this module, '
                'source not verified); radial equilibrium is not negligible.'
                )})
    arc = eps * math.pi * dm
    z_noz = max(1, int(math.ceil(a_throat * NOZZLE_ASPECT_RATIO
                                 / h_noz ** 2 - 1e-9)))

    # --- Sıra geometrisi --------------------------------------------------
    counts = [z_noz]
    h_prev = h_noz
    geo = [{'row': 1, 'kind': 'nozzle', 'count': z_noz,
            'height_inlet_m': None, 'height_exit_m': h_noz,
            'exit_angle_deg': alpha}]
    for i, s in enumerate(stations[1:], start=2):
        # Ara nozullar da aynı süreklilikle; alan katsayısı ortak.
        ang = math.radians(s['exit_angle_deg'])
        h_out = mdot / (s['density_kg_m3'] * s['exit_velocity_m_s']
                        * EXIT_AREA_COEFF * EDGE_COEFF * arc
                        * math.sin(ang))
        h_in = BLADE_HEIGHT_STEP * h_prev
        h_avg = 0.5 * (h_in + h_out)
        chord = h_avg / BLADE_ASPECT_RATIO
        pitch = chord / BLADE_SOLIDITY
        z = _coprime(max(3, int(round(math.pi * dm / pitch))), counts[-1:])
        counts.append(z)
        entry = {'row': i, 'kind': s['kind'], 'count': z,
                 'height_inlet_m': h_in, 'height_exit_m': h_out,
                 'height_mean_m': h_avg, 'chord_m': chord,
                 'pitch_m': math.pi * dm / z,
                 'exit_angle_deg': s['exit_angle_deg']}
        if s['kind'] == 'rotor':
            entry['inlet_angle_deg'] = s['inlet_angle_deg']
            if blade_density_kg_m3 is not None:
                rb = require_positive(blade_density_kg_m3,
                                      'blade_density_kg_m3')
                # Sabit kesitli kanat dibi çekmesi: ρω²·h·r_m [SP-125 6-141]
                entry['root_centrifugal_stress_Pa'] = (
                    rb * omega ** 2 * h_avg * dm / 2.0)
        geo.append(entry)
        h_prev = h_out

    # --- Verim ve güç -----------------------------------------------------
    eta_diag = res['work_J_kg'] / dh
    rotor1 = next(s for s in stations if s['kind'] == 'rotor')
    gr1 = next(e for e in geo if e['kind'] == 'rotor')
    pa = partial_admission_factors(
        eps, ratio_1, gr1['pitch_m'], arc,
        rotor1['exit_velocity_m_s'] / rotor1['inlet_velocity_m_s'])
    tip = tip_clearance_factor(gr1['height_mean_m'])
    eta_total = eta_diag * eta_m * pa['measured_factor'] * tip['factor']
    power = mdot * dh * eta_total
    info = efficiency_at_velocity_ratio(
        ratio_1 * math.sqrt(n) if architecture == 'pressure_compounded'
        else ratio_1, rows_per_stage)
    out_power = {'available_shaft_power_W': power}
    if required_power_W is not None:
        req = require_positive(required_power_W, 'required_power_W')
        out_power.update({
            'required_shaft_power_W': req,
            'margin_rel': power / req - 1.0,
            'mass_flow_for_required_power_kg_s': mdot * req / power,
            'status': 'sufficient' if power >= req else 'insufficient'})
    if cycle_efficiency is not None:
        ec = require_positive(cycle_efficiency, 'cycle_efficiency')
        out_power['cycle_efficiency'] = ec
        out_power['mean_line_to_cycle_efficiency'] = eta_total / ec

    return {
        'architecture': architecture,
        'stage_count': n,
        'rotor_row_count': n * rows_per_stage,
        'pitch_speed_m_s': u,
        'pitch_speed_optimum_m_s': u_opt,
        'pitch_speed_limit_m_s': u_lim,
        'pitch_speed_source': source,
        'mean_diameter_m': dm,
        'spouting_velocity_m_s': c0,
        'isentropic_work_J_kg': dh,
        'pressure_ratio': st['pressure_ratio'],
        'velocity_ratio_single_stage': ratio_1,
        'velocity_ratio_sp8110': ratio_sp,
        'reaction_fraction': react,
        'gas_consistency_rel': g['inconsistency_rel'],
        'nozzle': {
            'type': ('converging_diverging' if choked else 'converging'),
            'pressure_ratio': pr_noz,
            'throat_area_m2': a_throat, 'exit_area_m2': a_exit,
            'count': z_noz, 'height_m': h_noz,
            'throat_equivalent_diameter_m': math.sqrt(
                4.0 * a_throat / (math.pi * z_noz)),
            'exit_mach': s1['exit_mach'], 'exit_angle_deg': alpha},
        'admission': {
            'fraction': eps,
            'type': 'full' if eps >= 1.0 else 'partial',
            'full_admission_height_m': h_full,
            'arc_deg': 360.0 * eps,
            'efficiency_factors': pa,
            '_basis': (
                'full admission while the nozzle height stays above '
                f'{FULL_ADMISSION_HEIGHT_MIN_M * 1e3:.1f} mm, the shortest '
                'nozzle of a published full-admission rocket turbine (J-2 '
                'fuel turbine, NASA SP-8110 Table VIII), or 15 % of the '
                'pitch diameter; below that the arc is reduced, not under '
                'the 12 % of SP-8110 Fig. 20')},
        'stations': stations,
        'rows': geo,
        'exit': {'static_pressure_Pa': res['exit_static_pressure_Pa'],
                 'static_temperature_K': res['exit_static_temperature_K'],
                 'absolute_velocity_m_s': res['exit_absolute_velocity_m_s'],
                 'absolute_angle_deg': res['exit_absolute_angle_deg']},
        'efficiency': {
            'diagram': eta_diag,
            'machine': eta_m,
            'machine_status': 'ASSUMED (NASA SP-125 sample calculation '
                              '6-11, one worked example)'
            if eta_m == MACHINE_EFFICIENCY else 'caller supplied',
            'partial_admission': pa['measured_factor'],
            'tip_clearance': tip,
            'total_to_static': eta_total,
            'published_curve_info': info},
        'power': out_power,
        'validity': notes,
        'not_modelled': dict(NOT_MODELLED),
        '_basis': ('Mean-line impulse turbine, NASA SP-125 Eqs. 6-118 to '
                   '6-152. ' + COEFFICIENT_SOURCE),
    }


def compare_architectures(**inputs) -> Dict:
    """Dört aday mimariyi aynı girdiyle tasarlar; SP-8110 önerisini imler.

    Adaylar: 1/2/3 basınç kademesi ve iki sıralı hız bileşik kademe.
    ``architecture``/``stage_count`` verilmez. Tasarlanamayan aday nedeniyle
    birlikte listede kalır.
    """
    for bad in ('architecture', 'stage_count'):
        if bad in inputs:
            raise ValueError(f'{bad} is chosen here; do not pass it')
    out = []
    for arch, n in (('pressure_compounded', 1), ('velocity_compounded', 1),
                    ('pressure_compounded', 2), ('pressure_compounded', 3)):
        row = {'architecture': arch, 'stage_count': n}
        try:
            d = design_turbine(architecture=arch, stage_count=n, **inputs)
        except ValueError as exc:
            row.update({'status': 'not_designable', 'reason': str(exc)})
        else:
            row.update({
                'status': 'designed',
                'pitch_speed_m_s': d['pitch_speed_m_s'],
                'pitch_speed_source': d['pitch_speed_source'],
                'velocity_ratio_sp8110': d['velocity_ratio_sp8110'],
                'mean_diameter_m': d['mean_diameter_m'],
                'admission_fraction': d['admission']['fraction'],
                'nozzle_height_m': d['nozzle']['height_m'],
                'diagram_efficiency': d['efficiency']['diagram'],
                'total_to_static_efficiency':
                    d['efficiency']['total_to_static'],
                'power': d['power']})
        out.append(row)
    if all(r['status'] != 'designed' for r in out):
        raise ValueError('no candidate turbine could be designed: '
                         + out[0]['reason'])
    st = gas_state(inputs['gas'], inputs['inlet_total_temperature_K'],
                   inputs['inlet_total_pressure_Pa'],
                   inputs['exit_static_pressure_Pa'])
    rec = recommend_staging(
        inputs.get('pitch_speed_limit_m_s', TURBINE_PITCH_SPEED_LIMIT_M_S),
        st['spouting_velocity_m_s'])
    return {'candidates': out, 'recommended': rec}
