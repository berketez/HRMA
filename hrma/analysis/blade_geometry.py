"""Turbopompa kanatlarının üç boyutlu yüzeyleri: indüser, radyal çark, türbin.

V310 TURBO-CAD (22 Ara 2026). Bu modül ``turbopump_design`` ve
``turbine_design`` çıktısını okur, OCC kullanmaz; katıyı
``hrma.export.cad_turbopump`` kurar.

NE YAPAR
--------
Her kanat dört yan yüzeyle verilir: ``pressure``, ``le``, ``suction``, ``te``.
Her yüzey ``(nu, nv, 3)`` ızgarasıdır; son boyut silindirik ``(x, r, θ)``
[mm, mm, rad], ``v`` açıklık yönüdür (0 kök). Komşu yüzeyler kenar noktalarını
BİREBİR paylaşır; ızgaradan geçen B-spline yüzeyler bu yüzden boşluksuz kapanır.

* Çark: meridyen konturlar tasarımın Bezier'leridir; akış çizgisi boyunca
  dθ/dm = −1/(r·tan β). β(m) giriş ve çıkış açılarını TAM tutar. Ortalama
  (rms) akış çizgisinde β meridyen boyda DOĞRUSALdır ve sarımı tasarımın
  ``wrap_angle_deg`` değeridir; öteki açıklıklarda tek serbestlik
  (``mid_bulge_deg``, parabol) sarımı ona eşitler, giriş ve çıkış kenarları
  bu yüzden her açıklıkta aynı θ'dadır. (Sarımı serbest bırakıp β'yı her
  açıklıkta doğrusal tutmak giriş kenarını 90–99° yatırıyordu: elendi.)
  Kalınlık girişten çıkışa doğrusal artar (``thickness_inlet_m`` →
  ``thickness_exit_m``).
* İndüser: sabit hatveli helis (r·tan β sabit); istenirse kamburluk girişte
  sıfırdan başlar [NASA SP-8052 §2.1.12]. Giriş kenarı geriye süpürülür ve
  kayıp katılık eksenel boyla geri verilir [SP-8052 §3.1.7].
* Türbin rotoru ve dönüş kanadı: NASA SP-8110 §3.3.2 (Şekil 23) dairesel yay
  yöntemi. Basınç yüzü yay; emme yüzü yay + düz çıkış. Kanal genişliği
  sabittir ve açıklık o = C_e·p·sin β2 olur [SP-8110 §2.3.1, C_e ≥ 0,90].
* Nozul: iki boyutlu yakınsak(–ıraksak) kanal; boğaz ve çıkış alanı tasarımın
  sayısıdır. İç ve dış yarıçap kanal boyunca sabittir [SP-8110 §3.3.1].

YÖN KURALI: dönme +θ yönündedir (+Y'den +Z'ye, +x etrafında sağ el). Akış +x.
Pompa kanadında θ akış boyunca AZALIR (geriye eğik); basınç yüzü +θ yüzüdür.

ÇÖZÜLMEYEN: akım yüzeyi, kanat yükü ve gerilmesi. Biçim kuralları ``ASSUMED``
sözlüğündedir ve çıktıya yazılır.
"""

import math
from typing import Dict, List, Sequence

import numpy as np

from hrma.analysis._input_guards import (require_positive,
                                         require_whole_number)
from hrma.analysis.turbine_design import EDGE_COEFF
from hrma.analysis.turbopump_design import IMPELLER_LE_FRACTION
from hrma.analysis.turbopump_sizing import M_PER_IN

__all__ = ['blade_volume_mm3', 'impeller_blades', 'inducer_blades', 'turbine_row_blades',
           'nozzle_passages', 'impulse_profile', 'coons_cap', 'to_xyz',
           'ASSUMED']

MM = 1000.0
#: Giriş kenarı elipsinin eksen oranı: 2:1 ile 3:1 arası [SP-8109 §3.3.2.3.1].
LE_ELLIPSE_RATIO = 2.5
#: İndüser giriş kenarı kalınlığı 0,005–0,010 in; ortası [SP-8052 §2.1.6].
INDUCER_LE_THICKNESS_M = 0.0075 * M_PER_IN
#: Nozul ıraksak bölümünün yarım açısı [deg] (ASSUMED; bant kaynağı yok).
NOZZLE_DIVERGENCE_HALF_ANGLE_DEG = 5.0

ASSUMED = {
    'impeller_leading_edge_position': (
        'the impeller leading edge sits at 4 % of the meridional Bezier '
        'parameter behind the eye plane; the design gives the angle at the '
        'eye, not the edge position'),
    'impeller_angle_distribution': (
        'blade angle is linear along the meridional length on the mean '
        'streamline; the other spans carry one parabolic term that keeps '
        'their wrap equal to it. The end angles are exact'),
    'inducer_thickness_taper': (
        'inducer blade thickness runs from 1.35 (hub) to 0.65 (tip) times the '
        'impeller blade thickness used by rotor_design; NASA SP-8052 Sec. '
        '3.1.11 asks for a thicker hub but gives no ratio'),
    'inducer_sweep': (
        'the leading edge is swept back by 40 deg of wrap at the tip; NASA '
        'SP-8052 Sec. 3.1.7 gives the rule (radial at the hub, solidity '
        'restored by extra length), not the angle'),
    'nozzle_divergence': (
        'half angle 5 deg in the diverging part of the turbine nozzle; no '
        'published value was found in NASA SP-8110'),
    'nozzle_inlet_width': (
        'nozzle passage inlet width is 80 % of the nozzle pitch'),
}
INDUCER_ROOT_TIP_THICKNESS = (1.35, 0.65)
INDUCER_SWEEP_DEG = 40.0
NOZZLE_INLET_WIDTH_RATIO = 0.80


# ===========================================================================
# Ortak araçlar
# ===========================================================================
def to_xyz(grid) -> np.ndarray:
    """(x, r, θ) ızgarası -> (x, y, z); açı kuralı (r cos θ, r sin θ)."""
    g = np.asarray(grid, dtype=float)
    return np.stack([g[..., 0], g[..., 1] * np.cos(g[..., 2]),
                     g[..., 1] * np.sin(g[..., 2])], axis=-1)


def coons_cap(sides: Dict, end: int) -> np.ndarray:
    """Dört yan yüzeyin ``v`` ucundaki kapak: ayrık Coons yaması (x, r, θ).

    ``end`` 0 (kök) ya da −1 (uç). Karışım silindirik koordinatta yapılır:
    kenarlar r = sabit üzerindeyse kapak da tam o silindirdedir. Dönüş
    ``(nu, nk, 3)``: u basınç/emme boyunca (giriş -> çıkış), k kalınlık yönü
    (basınç -> emme).
    """
    p = np.asarray(sides['pressure'])[:, end]
    s = np.asarray(sides['suction'])[::-1, end]
    le = np.asarray(sides['le'])[:, end]
    te = np.asarray(sides['te'])[:, end]
    nu, nk = len(p), len(le)
    u = np.linspace(0.0, 1.0, nu)[:, None, None]
    k = np.linspace(0.0, 1.0, nk)[None, :, None]
    out = ((1 - k) * p[:, None] + k * s[:, None]
           + (1 - u) * le[None] + u * te[None]
           - ((1 - u) * (1 - k) * p[0] + (1 - u) * k * s[0]
              + u * (1 - k) * p[-1] + u * k * s[-1]))
    # Kenarlar birebir (yuvarlama farkı bile kalmasın)
    out[:, 0], out[:, -1], out[0], out[-1] = p, s, le, te
    return out


def _close(sides: Dict) -> Dict:
    """Komşu kenarları birebir eşitler: basınç(LE->TE), te, emme(TE->LE), le.

    Yön: ``pressure`` LE->TE, ``te`` basınç->emme, ``suction`` TE->LE, ``le``
    basınç->emme (LE çevresinde).
    """
    s = {k: np.array(v, dtype=float) for k, v in sides.items()}
    s['te'][0], s['te'][-1] = s['pressure'][-1], s['suction'][0]
    s['le'][0], s['le'][-1] = s['pressure'][0], s['suction'][-1]
    return s


def _blade(name, sides, count, phase=0.0, **extra) -> Dict:
    s = _close(sides)
    return dict({'name': name, 'sides': s, 'count': int(count),
                 'caps': [coons_cap(s, 0), coons_cap(s, -1)],
                 'phase_rad': float(phase)}, **extra)


def blade_volume_mm3(blade: Dict) -> float:
    """Kapalı kanat yüzeyinin hacmi [mm³]: ıraksama teoremi, ızgara üçgenleri.

    Yan yüzeyler ve kapaklar aynı yöne bakmayabilir; kapaklar ortak kenardan
    yönlendirilir.
    """
    def akis(grid):
        g = to_xyz(grid)
        a, b, c, d = g[:-1, :-1], g[1:, :-1], g[1:, 1:], g[:-1, 1:]
        return float((np.einsum('ijk,ijk->', a, np.cross(b, c))
                      + np.einsum('ijk,ijk->', a, np.cross(c, d))) / 6.0)
    s = blade['sides']
    # Çevre: basınç(LE->TE), te(basınç->emme), emme(TE->LE), le ters
    yan = (akis(s['pressure']) + akis(s['te']) + akis(s['suction'])
           - akis(s['le']))
    # Kapak ızgarası (u LE->TE, k basınç->emme): uçta dışa, kökte içe bakar
    return abs(yan - akis(blade['caps'][0]) + akis(blade['caps'][1]))


def _cumtrapz(y, x):
    return np.concatenate([[0.0], np.cumsum(0.5 * (y[1:] + y[:-1])
                                            * np.diff(x))])


# ===========================================================================
# Radyal çark
# ===========================================================================
def _impeller_contours(impeller: Dict):
    """Tasarımın Bezier denetim noktaları (göbek, örtü) [mm]: (r, z)."""
    prof = impeller['meridional_profile']
    out = []
    for ad in ('hub_rz_m', 'shroud_rz_m'):
        k = prof[ad]
        (r0, z0), (r2, z2) = k[0], k[-1]
        # Şekil kuralı: eksenel giriş, radyal çıkış -> orta nokta (r0, z2)
        out.append(np.array([[r0, z0], [r0, z2], [r2, z2]]) * MM)
    return out


def _bezier(P, t):
    t = np.asarray(t, dtype=float)[..., None]
    return (1 - t) ** 2 * P[0] + 2 * t * (1 - t) * P[1] + t ** 2 * P[2]


def impeller_blades(impeller: Dict, *, x_eye_mm: float = 0.0,
                    span_overlap: Sequence[float] = (0.06, 0.06),
                    splitter: bool = False,
                    splitter_start: float = 0.45,
                    le_fraction: float = IMPELLER_LE_FRACTION,
                    points: int = 41, stations: int = 9,
                    phase_deg: float = 0.0) -> List[Dict]:
    """Çark kanatları (ana, istenirse ara) — ``design_impeller`` çıktısından.

    ``span_overlap``: kanadın göbek ve örtü içine taşma payı (açıklık kesri;
    katı birleşimi için). Kanat D2'nin DIŞINA taşar; katı kurucu r = D2/2'de
    keser. Dönüş: ``[ana]`` ya da ``[ana, ara]``.
    """
    d2 = require_positive(impeller['exit']['diameter_m'], 'exit.diameter_m')
    b = impeller['blade']
    z = require_whole_number(b['count_used'], 'count_used')
    t1 = require_positive(b['thickness_inlet_m'], 'thickness_inlet_m') * MM
    t2 = require_positive(b['thickness_exit_m'], 'thickness_exit_m') * MM
    beta2 = math.radians(b['angle_exit_deg'])
    wrap = math.radians(b['wrap_angle_deg'])
    eye, r2 = impeller['eye'], d2 / 2.0 * MM
    w = impeller['exit']['tip_speed_m_s'] / (d2 / 2.0)
    cm1 = eye['meridional_velocity_m_s']
    k1 = eye['tangential_velocity_m_s'] * eye['rms_diameter_m'] / 2.0
    H, S = _impeller_contours(impeller)
    ext = 2.0 * t2 + 0.02 * r2      # D2 dışına taşma [mm]

    def beta1(r_mm):
        r = r_mm / MM
        # Tasarımın giriş üçgeni: serbest girdap, sabit c_m
        return math.atan2(cm1, w * r - k1 / r)

    spans = np.linspace(-span_overlap[0], 1.0 + span_overlap[1], stations)
    tt = np.linspace(0.0, 1.0, 4001)

    def streamline(s):
        P = (1.0 - s) * H + s * S
        c = _bezier(P, tt)                      # (r, z)
        c = np.vstack([c, [c[-1, 0] + ext, c[-1, 1]]])
        m = np.concatenate([[0.0], np.cumsum(
            np.hypot(*np.diff(c, axis=0).T))])
        return c, m

    def build(m_start_frac, name, count, phase):
        g = {k: [] for k in ('pressure', 'suction', 'le', 'te')}
        info = []
        for s in spans:
            c, m = streamline(s)
            i_te = len(tt) - 1
            m0 = float(np.interp(le_fraction, tt, m[:-1]))
            M = m[i_te] - m0
            # Göbek ve örtü içindeki taşma payı duvardaki açıyı taşır
            sc = min(max(s, 0.0), 1.0)
            b1 = beta1((1.0 - sc) * H[0, 0] + sc * S[0, 0])
            y = np.clip((m - m0) / M, 0.0, 1.0)
            R = c[:, 0]

            def wrap_of(q):
                bq = b1 + (beta2 - b1) * y + q * 4.0 * y * (1.0 - y)
                f = np.where(m < m0, 0.0, 1.0 / (np.tan(bq) * R))
                tq = _cumtrapz(f, m)
                return tq - np.interp(m0, m, tq), bq
            # Sarım q ile tekdüze azalır; kökü ikiye bölmeyle.
            lo, hi = -0.9 * min(b1, beta2), math.radians(60.0)
            if (b1 + beta2) / 2.0 + hi > math.radians(88.0):
                hi = math.radians(88.0) - (b1 + beta2) / 2.0
            f_lo = wrap_of(lo)[0][i_te] - wrap
            f_hi = wrap_of(hi)[0][i_te] - wrap
            if f_lo * f_hi > 0:
                raise ValueError(
                    f'impeller blade wrap {math.degrees(wrap):.1f} deg cannot '
                    f'be reached at span {s:.2f} with the design end angles')
            for _ in range(60):
                q = 0.5 * (lo + hi)
                if wrap_of(q)[0][i_te] > wrap:
                    lo = q
                else:
                    hi = q
            sis = 0.5 * (lo + hi)
            th, bb = wrap_of(sis)
            th = -th
            kal = t1 + (t2 - t1) * y
            ms = m0 + m_start_frac * M
            tl = float(np.interp(ms, m, kal))
            a = LE_ELLIPSE_RATIO * tl / 2.0     # elips yarı uzun ekseni

            def pts(mc, half):
                bq = np.interp(mc, m, bb)
                mq = mc + half * np.cos(bq)
                rc = np.interp(mc, m, R)
                tq = np.interp(mc, m, th) + half * np.sin(bq) / rc
                return np.stack([np.interp(mq, m, c[:, 1]) + x_eye_mm,
                                 np.interp(mq, m, R), tq], axis=-1)
            # Ön kısımda sık nokta: u^1,5
            u = np.linspace(0.0, 1.0, points) ** 1.5
            m_end = m[-1] - 0.75 * t2
            mc = ms + a + u * (m_end - ms - a)
            h = 0.5 * np.interp(mc, m, kal)
            h[0] = 0.5 * tl         # burun elipsiyle birleşim
            g['pressure'].append(pts(mc, h))
            g['suction'].append(pts(mc, -h)[::-1])
            psi = np.linspace(math.pi / 2, -math.pi / 2, 11)
            g['le'].append(np.array([pts(np.array([ms + a * (
                1 - math.cos(p))]), 0.5 * tl * math.sin(p))[0] for p in psi]))
            hh = np.linspace(0.5 * t2, -0.5 * t2, 11)
            g['te'].append(np.array([pts(np.array([m_end]), q)[0]
                                     for q in hh]))
            info.append({'span': float(s), 'mid_bulge_deg': math.degrees(sis),
                         'beta_max_deg': math.degrees(float(bb.max())),
                         'beta_inlet_deg': math.degrees(b1),
                         'meridional_length_mm': float(M)})
        sides = {k: np.stack(v, axis=1) for k, v in g.items()}
        return _blade(name, sides, count, phase, thickness_mm=t1,
                      thickness_exit_mm=t2,
                      spans=[float(s) for s in spans], span_info=info)
    ph = math.radians(phase_deg)
    out = [build(0.0, 'main', z, ph)]
    if splitter:
        if not 0.2 <= splitter_start <= 0.8:
            raise ValueError('splitter_start must be between 0.2 and 0.8')
        out.append(build(splitter_start, 'splitter', z, ph + math.pi / z))
    return out


# ===========================================================================
# İndüser
# ===========================================================================
def inducer_blades(inducer: Dict, *, thickness_m: float,
                   x_tip_le_mm: float = 0.0, root_overlap_mm: float = 0.3,
                   sweep_deg: float = INDUCER_SWEEP_DEG,
                   points: int = 41, stations: int = 9,
                   phase_deg: float = 0.0) -> List[Dict]:
    """İndüser kanadı — ``design_inducer`` çıktısından.

    Uçta giriş kenarı ``x_tip_le_mm``'de, çıkış kenarı ``axial_length_m``
    sonradadır: uç katılığı tasarımınkidir. Süpürme göbeği öne uzatır
    (``hub_extension_mm``). Kalınlık çağıranındır (``rotor_design`` çark
    kanadı kalınlığını kullanır).
    """
    t0 = require_positive(thickness_m, 'thickness_m') * MM
    i, o = inducer['inlet'], inducer['outlet']
    L = require_positive(inducer['axial_length_m'], 'axial_length_m') * MM
    z = require_whole_number(inducer['blade_count'], 'blade_count')
    rt = np.array([i['tip_diameter_m'], o['tip_diameter_m']]) / 2.0 * MM
    rh = np.array([i['hub_diameter_m'], o['hub_diameter_m']]) / 2.0 * MM
    lead0 = rt[0] * math.tan(math.radians(i['blade_angle_tip_deg']))
    lead1 = rt[1] * math.tan(math.radians(o['blade_angle_tip_deg']))
    sweep = math.radians(sweep_deg)
    q_root = -root_overlap_mm / (rt[0] - rh[0])
    # Uca doğru sık istasyon: giriş kenarı orada kıvrılır.
    qs = q_root + (1.0 - q_root) * np.linspace(0, 1, stations) ** 0.8
    qs[-1] = 1.0
    t_le = min(INDUCER_LE_THICKNESS_M * MM, 0.5 * t0)
    x_front = -lead0 * sweep                    # helis: Δx = (hatve/2π)·Δθ
    xx = np.linspace(x_front, L, 1201)
    # Kamburluk girişte sıfır eğimle başlar [SP-8052 §2.1.12]
    y = np.clip(xx / L, 0.0, 1.0)
    lead = lead0 + (lead1 - lead0) * y ** 2
    th = -_cumtrapz(1.0 / lead, xx)
    th -= np.interp(0.0, xx, th)

    g = {k: [] for k in ('pressure', 'suction', 'le', 'te')}
    for q in qs:
        qq = max(q, 0.0)
        cut = 1.0 - qq ** 2.5                   # göbekte radyal, uçta süpürük
        x_le = x_front * cut
        t = t0 * (INDUCER_ROOT_TIP_THICKNESS[0] + qq * (
            INDUCER_ROOT_TIP_THICKNESS[1] - INDUCER_ROOT_TIP_THICKNESS[0]))
        tl = min(t_le, 0.8 * t)

        def radius(x):
            f = np.clip(x / L, 0.0, 1.0)
            return (rh[0] + (rh[1] - rh[0]) * f) * (1 - q) + (
                rt[0] + (rt[1] - rt[0]) * f) * q

        r_m = float(radius(np.array([0.5 * L]))[0])
        be = math.atan(lead0 / r_m)
        chord = (L - x_le) / math.sin(be)
        fair = 0.30 * chord                     # kama boyu
        a = LE_ELLIPSE_RATIO * tl / 2.0

        def half(s):
            up = tl + (t - tl) * np.sin(
                np.clip((s - a) / fair, 0, 1) * math.pi / 2)
            dn = 1.0 - 0.55 * np.clip((s - 0.85 * chord) / (0.15 * chord),
                                      0, 1) ** 2
            return 0.5 * up * dn

        def pts(xc, h):
            rc = radius(xc)
            bq = np.arctan(np.interp(xc, xx, lead) / rc)
            xq = xc + h * np.cos(bq)
            tq = np.interp(xc, xx, th) + h * np.sin(bq) / rc
            return np.stack([xq, radius(xq), tq], axis=-1)
        u = np.linspace(0.0, 1.0, points) ** 1.3
        sc = a + u * (chord - a)
        xc = x_le + sc * math.sin(be)
        g['pressure'].append(pts(xc, half(sc)))
        g['suction'].append(pts(xc, -half(sc))[::-1])
        psi = np.linspace(math.pi / 2, -math.pi / 2, 11)
        g['le'].append(np.array([pts(np.array([x_le + a * (
            1 - math.cos(p)) * math.sin(be)]), 0.5 * tl * math.sin(p))[0]
            for p in psi]))
        he = float(half(np.array([chord]))[0])
        g['te'].append(np.array([pts(np.array([L]), h)[0]
                                 for h in np.linspace(he, -he, 11)]))
    sides = {k: np.stack(v, axis=1) for k, v in g.items()}
    for k in sides:
        sides[k][..., 0] += x_tip_le_mm
    return [_blade('inducer', sides, z, math.radians(phase_deg),
                   thickness_mm=t0, spans=[float(q) for q in qs],
                   hub_extension_mm=float(-x_front),
                   lead_mm=2 * math.pi * float(lead0))]


# ===========================================================================
# Türbin kanadı: SP-8110 dairesel yay yöntemi
# ===========================================================================
def impulse_profile(beta1_deg: float, beta2_deg: float, axial_width: float,
                    pitch: float, *, edge_coefficient: float = EDGE_COEFF,
                    points: int = 23) -> Dict:
    """Aksiyon kanadı kesiti (x eksenel, y teğetsel; birim serbest).

    Bağıl akış girişte (sin β1, +cos β1), çıkışta (sin β2, −cos β2) yönünde.
    Basınç yüzü R_p yarıçaplı yay; bir hatve ötedeki emme yüzü aynı merkezli
    R_s = R_p − o yayıdır, sonra çıkış yönünde DÜZ iner [SP-8110 §3.3.2,
    "straight-backed exit"]. o = C_e·p·sin β2; çıkış kenarı (1 − C_e)·p·sin β2
    [SP-8110 §2.3.1]. Eksenel genişlik kenar yuvarlarıyla birlikte tamdır.
    """
    b1 = math.radians(require_positive(beta1_deg, 'beta1_deg'))
    b2 = math.radians(require_positive(beta2_deg, 'beta2_deg'))
    if not (b1 < math.pi / 2 and b2 < math.pi / 2):
        raise ValueError('impulse blade angles must be below 90 deg')
    B = require_positive(axial_width, 'axial_width')
    p = require_positive(pitch, 'pitch')
    ce = require_positive(edge_coefficient, 'edge_coefficient')
    o = ce * p * math.sin(b2)
    t2 = p * math.sin(b2) - o
    t1 = p * math.sin(b1) - o
    if t1 <= 0.0:
        raise ValueError(
            f'impulse blade has no leading-edge thickness: inlet angle '
            f'{beta1_deg:.1f} deg is too small for the exit angle '
            f'{beta2_deg:.1f} deg at this pitch')
    e1, e2 = LE_ELLIPSE_RATIO * t1 / 2.0, t2 / 2.0
    d1 = np.array([math.sin(b1), math.cos(b1)])
    d2 = np.array([math.sin(b2), -math.cos(b2)])
    n1 = np.array([-math.cos(b1), math.sin(b1)])    # dışa (basınç -> emme)
    n2 = np.array([math.cos(b2), math.sin(b2)])

    def build(Rp):
        Rs = Rp - o
        O2 = np.array([0.0, p])
        f1, f2 = -(math.pi / 2 - b1), math.pi / 2 - b2
        fi = np.linspace(f1, f2, points)
        pres = Rp * np.stack([np.sin(fi), np.cos(fi)], -1)
        # emme: düz + yay + düz; nokta sıklığı uzunlukla orantılı
        sa = O2 + Rs * np.array([math.sin(f1), math.cos(f1)])
        sb = O2 + Rs * np.array([math.sin(f2), math.cos(f2)])
        s0 = pres[0] + n1 * t1
        s1 = pres[-1] + n2 * t2
        la, lc = float((sa - s0) @ d1), float((s1 - sb) @ d2)
        lb = Rs * (f2 - f1)
        dist = np.linspace(0.0, la + lb + lc, points)
        suc = np.empty((points, 2))
        for j, s in enumerate(dist):
            if s <= la:
                suc[j] = s0 + d1 * s
            elif s <= la + lb:
                f = f1 + (s - la) / Rs
                suc[j] = O2 + Rs * np.array([math.sin(f), math.cos(f)])
            else:
                suc[j] = sb + d2 * (s - la - lb)
        psi = np.linspace(0.0, math.pi, 9)
        c1, c2 = pres[0] + n1 * t1 / 2, pres[-1] + n2 * t2 / 2
        le = np.array([c1 - n1 * (t1 / 2) * math.cos(a)
                       - d1 * e1 * math.sin(a) for a in psi])
        te = np.array([c2 - n2 * (t2 / 2) * math.cos(a)
                       + d2 * e2 * math.sin(a) for a in psi])
        return {'pressure': pres, 'suction': suc, 'le': le, 'te': te,
                'Rs': Rs, 'straight_inlet': la, 'straight_exit': lc}

    def width(Rp):
        k = build(Rp)
        x = np.concatenate([k[a][:, 0] for a in ('pressure', 'suction', 'le',
                                                 'te')])
        return x.max() - x.min()
    lo, hi = o * 1.0005, o + 5.0 * B
    if width(lo) > B:
        raise ValueError(
            f'the axial width {B:.3f} is too small for a constant-width '
            f'channel of opening {o:.3f}; raise the chord or the blade count')
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if width(mid) < B:
            lo = mid
        else:
            hi = mid
    k = build(0.5 * (lo + hi))
    poly = np.vstack([k['pressure'], k['te'][1:-1], k['suction'][::-1],
                      k['le'][::-1][1:-1]])
    x, y = poly[:, 0], poly[:, 1]
    x1, y1 = np.roll(x, -1), np.roll(y, -1)
    cr = x * y1 - x1 * y
    A = 0.5 * cr.sum()
    cx = ((x + x1) * cr).sum() / (6.0 * A)
    cy = ((y + y1) * cr).sum() / (6.0 * A)
    shift = np.array([-x.min(), -cy])
    for ad in ('pressure', 'suction', 'le', 'te'):
        k[ad] = k[ad] + shift
    k.update({'opening': o, 'trailing_edge_thickness': t2,
              'leading_edge_thickness': t1,
              'max_thickness': p - o, 'area': abs(A),
              'centroid_x': cx - x.min(), 'pressure_radius':
              0.5 * (lo + hi), 'pitch': p,
              'min_suction_radius_ok': k['Rs'] > 0.0})
    return k


def _free_vortex_angles(station, inlet_ref, u, rm, r, kind):
    """Yarıçapa göre giriş ve çıkış açısı [deg]: c_u·r ve c_x sabit."""
    s = station
    b1, b2 = (math.radians(inlet_ref), math.radians(s['exit_angle_deg']))
    w1, w2 = s['inlet_velocity_m_s'], s['exit_velocity_m_s']
    k = rm / r
    ur = 0.0 if kind != 'rotor' else u / k
    um = 0.0 if kind != 'rotor' else u
    cu1 = (w1 * math.cos(b1) + um) * k - ur
    cu2 = (w2 * math.cos(b2) - um) * k + ur
    return (math.degrees(math.atan2(w1 * math.sin(b1), cu1)),
            math.degrees(math.atan2(w2 * math.sin(b2), cu2)))


def turbine_row_blades(turbine: Dict, row: int, *, x_le_mm: float,
                       root_overlap_mm: float = 0.3,
                       tip_overlap_mm: float = 0.0,
                       twist: str = 'none', stations: int = 5,
                       phase_deg: float = 0.0) -> Dict:
    """Rotor ya da dönüş (stator) sırasının kanadı.

    ``row``: ``turbine['rows']`` sırası (1 tabanlı). Eksenel genişlik
    tasarımın ``chord_m`` değeridir. Uç ve kök yarıçapı girişte
    ``height_inlet_m``, çıkışta ``height_exit_m`` ile ortalama çap etrafında
    açılır. Kesitler ağırlık merkezinden radyal bir doğruya dizilir.

    ``twist='none'`` (varsayılan): açılar açıklık boyunca sabittir. Dairesel yay
    yöntemi SP-8110 §2.3.2'de "radyal denge payı olmayan, paralel kenarlı"
    aksiyon kanadı için verilir. ``'free_vortex'``: açılar c_u·r = sabit ile
    döner; aksiyon kesitinin kurulamadığı yarıçapta ADLI ret gelir.
    """
    if twist not in ('free_vortex', 'none'):
        raise ValueError("twist must be 'free_vortex' or 'none'")
    geo = turbine['rows'][row - 1]
    st = turbine['stations'][row - 1]
    kind = geo['kind']
    if kind not in ('rotor', 'stator'):
        raise ValueError(f'row {row} is a {kind}; use nozzle_passages')
    b_in = geo.get('inlet_angle_deg') or st.get('inlet_angle_deg')
    if b_in is None:
        raise ValueError(f'row {row} has no inlet angle')
    rm = turbine['mean_diameter_m'] / 2.0 * MM
    B = geo['chord_m'] * MM
    z = geo['count']
    h1, h2 = geo['height_inlet_m'] * MM, geo['height_exit_m'] * MM
    hm = 0.5 * (h1 + h2)
    q0, q1 = -root_overlap_mm / hm, 1.0 + tip_overlap_mm / hm
    qs = np.linspace(q0, q1, stations)
    sgn = 1.0 if kind == 'rotor' else -1.0      # stator akışı ters çevirir
    g = {k: [] for k in ('pressure', 'suction', 'le', 'te')}
    info, mean = [], None
    # İstiflenme ekseni: ortalama kesitin ağırlık merkezi
    sections = []
    for q in list(qs) + [0.5]:
        r = rm + (q - 0.5) * hm
        a1, a2 = ((b_in, geo['exit_angle_deg']) if twist == 'none' else
                  _free_vortex_angles(st, b_in, turbine['pitch_speed_m_s'],
                                      rm, r, kind))
        pr = impulse_profile(a1, a2, B, 2.0 * math.pi * r / z)
        sections.append((q, r, a1, a2, pr))
    mean = sections.pop()[4]
    for q, r, a1, a2, pr in sections:
        for k in g:
            xy = pr[k]
            x = xy[:, 0]
            rr = rm + (q - 0.5) * (h1 + (h2 - h1) * np.clip(x / B, 0, 1))
            arr = np.stack([x_le_mm + x, rr, sgn * xy[:, 1] / r], axis=-1)
            g[k].append(arr[::-1] if k == 'suction' else arr)
        info.append({'span': float(q), 'radius_mm': float(r),
                     'inlet_angle_deg': a1, 'exit_angle_deg': a2,
                     'opening_mm': pr['opening'],
                     'max_thickness_mm': pr['max_thickness']})
    sides = {k: np.stack(v, axis=1) for k, v in g.items()}
    return _blade(f'row_{row}_{kind}', sides, z, math.radians(phase_deg),
                  row=row, kind=kind, spans=[float(q) for q in qs],
                  axial_width_mm=B, span_info=info,
                  mean_profile={k: mean[k] for k in (
                      'opening', 'trailing_edge_thickness', 'max_thickness',
                      'leading_edge_thickness', 'area', 'pressure_radius',
                      'Rs', 'pitch')},
                  heights_mm=[h1, h2], mean_radius_mm=rm)


# ===========================================================================
# Nozul kanalı
# ===========================================================================
#: Nozulun düz duvarları bu kadar noktayla örneklenir (helis sapması ~1/N²).
STRAIGHT_WALL_POINTS = 13
#: Bundan kısa giriş taşması ayrı katı olarak kurulmaz [mm].
MIN_OVERSHOOT_BLOCK_MM = 1e-3


def nozzle_passages(turbine: Dict, row: int = 1, *, x_exit_mm: float = 0.0,
                    overshoot_mm: float = 1.0, points: int = 25,
                    phase_deg: float = 0.0,
                    swirl_sign: int = 1) -> Dict:
    """Nozul halkasından ÇIKARILACAK kanal (akış hacmi) — sıra 1 ya da ara.

    Kısmi girişte kanallar ``arc_deg`` yayına eşit hatveyle dizilir. Kanal
    ortalama yarıçapta kurulur, duvarları radyaldir: genişlik r ile doğru
    orantılı olduğu için ortalama yarıçaptaki açıklık × boy TAM alandır.
    """
    geo = turbine['rows'][row - 1]
    if geo['kind'] != 'nozzle':
        raise ValueError(f'row {row} is not a nozzle row')
    rm = turbine['mean_diameter_m'] / 2.0 * MM
    z = geo['count']
    al = math.radians(geo['exit_angle_deg'])
    eps = turbine['admission']['fraction']
    pitch = eps * 2.0 * math.pi * rm / z
    st = turbine['stations'][row - 1]
    if row == 1:
        h = geo['height_exit_m'] * MM
        w_e = turbine['nozzle']['exit_area_m2'] * MM ** 2 / (z * h)
        w_t = turbine['nozzle']['throat_area_m2'] * MM ** 2 / (z * h)
    else:
        h = geo['height_exit_m'] * MM
        w_e = w_t = EDGE_COEFF * pitch * math.sin(al)
    w_t = min(w_t, w_e)
    d = np.array([math.sin(al), math.cos(al)])
    n = np.array([math.cos(al), -math.sin(al)])
    w_in = NOZZLE_INLET_WIDTH_RATIO * pitch
    if w_in <= w_t:
        raise ValueError('nozzle inlet is not wider than the throat')
    L = ((w_e - w_t) / 2.0
         / math.tan(math.radians(NOZZLE_DIVERGENCE_HALF_ANGLE_DEG)))
    # +n duvarı çıkış düzlemine (x = 0) önce varır: çıkış kesiti orada ölçülür
    E = -n * w_e / 2.0
    E = E - np.array([0.0, E[1]])
    T = E - d * L
    ell = 1.2 * w_in
    Q = T - d * ell
    x_in = Q[0] - 0.35 * w_in

    def wall(sign):
        """Giriş -> çıkış; Bezier yakınsak + düz ıraksak (+ düz sırt)."""
        Tw = T + sign * n * w_t / 2.0
        Ew = E + sign * n * w_e / 2.0
        yw = Q[1] + (-sign) * w_in / 2.0        # +n duvarı alttadır
        s = (yw - Tw[1]) / d[1]
        I = Tw + d * s
        t = np.linspace(0.0, 1.0, points)[:, None]
        # Taşma payı duvarın parça İÇİNDEKİ biçimini değiştirmemeli (22 Ara
        # 2026: P0 taşma kadar geri alınınca bütün Bezier kayıyor, halkadan
        # girişte %3,6 eksik hacim çıkıyordu). Eğri x_in'de başlar, taşma ayrı
        # düz dilimdir; P0 -> I eksenel olduğundan birleşim teğettir.
        P0 = np.array([x_in, yw])
        I = np.array([max(I[0], x_in + 0.02 * w_in), I[1]])
        conv = (1 - t) ** 2 * P0 + 2 * t * (1 - t) * I + t ** 2 * Tw
        ext = np.array([[x_in - overshoot_mm, yw], P0])
        s_end = (overshoot_mm - Ew[0]) / d[0]
        # Düz duvar açınımda doğrudur, silindirde helistir: iki uçla kurulursa
        # kiriş olur ve biçimi yine taşmaya bağlanır; sık örneklenir.
        u = np.linspace(0.0, 1.0, STRAIGHT_WALL_POINTS)[:, None]
        div = Tw + (Ew - Tw) * u
        out = Ew + d * s_end * u
        return ext, conv, div, out
    side = {}
    for ad, sg in (('lower', 1.0), ('upper', -1.0)):
        side[ad] = wall(sg)
    r_in, r_out = rm - h / 2.0, rm + h / 2.0

    def lift(xy):
        xy = np.asarray(xy, dtype=float)
        out = []
        for r in (r_in, r_out):
            out.append(np.stack([x_exit_mm + xy[:, 0],
                                 np.full(len(xy), r),
                                 swirl_sign * xy[:, 1] / rm], -1))
        return np.stack(out, axis=1)
    low_x, low_c, low_d, low_o = side['lower']
    up_x, up_c, up_d, up_o = side['upper']

    def block(low, up, ad):
        # Akış hacmi dilimi; kapaklar r = r_in ve r = r_out silindirlerinde
        k = {'pressure': lift(low), 'suction': lift(np.asarray(up)[::-1]),
             'le': lift(np.linspace(low[0], up[0], 7)),
             'te': lift(np.linspace(low[-1], up[-1], 7))}
        return _blade(f'nozzle_{row}_{ad}', k, z)
    # Boğazda eğim süreklidir, eğrilik değil: dilimler orada ayrılır.
    blocks = [block(low_c, up_c, 'convergent')]
    if L > 1e-6:
        blocks.append(block(low_d, up_d, 'divergent'))
    blocks.append(block(low_o, up_o, 'exit'))
    if overshoot_mm > MIN_OVERSHOOT_BLOCK_MM:
        blocks.append(block(low_x, up_x, 'inlet_overshoot'))
    # Çizilen kanaldan ölçü: iki duvar arasındaki en küçük uzaklık
    full_low = np.vstack([low_x[:1], low_c, low_d[-1:], low_o[-1:]])
    full_up = np.vstack([up_x[:1], up_c, up_d[-1:], up_o[-1:]])
    return {'row': row, 'count': z, 'phase_rad': math.radians(phase_deg),
            'pitch_rad': pitch / rm, 'full_admission': eps >= 1.0 - 1e-12,
            'arc_rad': 2.0 * math.pi * eps,
            'blocks': blocks,
            'walls_xy_mm': {'lower': full_low.tolist(),
                            'upper': full_up.tolist()},
            'height_mm': h, 'mean_radius_mm': rm,
            'radii_mm': [r_in, r_out], 'throat_width_mm': w_t,
            'exit_width_mm': w_e, 'x_inlet_mm': x_exit_mm + float(x_in),
            'x_exit_mm': x_exit_mm, 'axial_length_mm': float(-x_in),
            'exit_mach': st.get('exit_mach')}
