"""Besleme hattı güzergâhı — saf geometri (V35 BESLEME, R1).

Hattın merkez çizgisini iki uç arasında, verilen toplam boyu ve dört 90°
dirseği TAM karşılayacak biçimde kurar. Basınç, gerilme ya da titreşim
hesaplamaz; ``pipe_stress`` ve ``line_modal`` bu modülün çıktısını okur.

Güzergâh ailesi (U genleşme ilmeği)
-----------------------------------
Hat motor eksenine (+x) paralel üç koşu ve onlara dik iki koşudan oluşur::

    S -> l1·x̂ -> h·n̂ -> l3·x̂ -> (Δ⊥ - h·n̂) -> l5·x̂ -> E

``n̂`` eksene dik ilmek yönü, ``Δ⊥`` uçların eksene dik farkıdır. Dördüncü
koşu da eksene dik olduğu için bütün köşeler 90°'dir. Köşeler arası çizginin
toplam boyu ``S_t``, istenen açınım boyu ``L`` ile::

    S_t = L + n·(2 - π/2)·r_b        (n = 4 dirsek, r_b bükme yarıçapı)

bağıntısını sağlar (90°'lik yay iki teğet boyunun yerini alır). İlmek
yüksekliği bundan TEK çözümle çıkar::

    C = S_t - |Δx|,   h + |Δ⊥ - h·n̂| = C
    h = (C² - |Δ⊥|²) / (2·(C - Δ⊥·n̂))

Kalan iki serbestlik (l1 : l3 : l5 oranı) ve ``n̂`` bir hesap sonucu
değildir; ``ROUTE_ASSUMED_RULES`` tablosunda ADIYLA beyan edilir.

Kaynaklar
---------
* Dirsek oranı r/D = 1,5: Crane TP-410 Ek A uzun yarıçaplı 90° dirsek
  tanımı (motorun ``FEED_K_ELBOW`` kalemi aynı dirseği varsayar).
* Güzergâhın bükümlerle esneklik kazanması: NASA SP-8123 (1977) §2.1.1.1.2,
  s. 20 (RL10 ve F-1 sert hatları).
* Yerleşim oranlarının KAYNAĞI YOKTUR; varsayımdır.

Ürün sabiti bu modülde TEKRARLANMAZ: hat boyu çağırandan gelir, verilmezse
güzergâh üretilmez. Kullanıcıya görünen metinler İngilizcedir.
"""

import hashlib
import json
import math
from typing import Dict, List, Optional, Sequence

import numpy as np

from hrma.analysis._input_guards import (require_non_negative,
                                         require_positive,
                                         require_whole_number)

__all__ = [
    'ROUTE_ELBOW_COUNT',
    'ROUTE_ASSUMED_RULES',
    'NOT_MODELLED',
    'not_computed',
    'route_from_corners',
    'loop_route',
    'assumed_endpoints',
    'envelope_clearance',
    'point_at_station',
    'discretize_route',
]

#: Bu ailenin dirsek sayısı (U ilmeği topolojisi; ayar değil, tanım).
ROUTE_ELBOW_COUNT = 4

#: Yerleşim varsayımları. Hiçbiri hesap değildir ve hiçbirinin yayımlanmış
#: kaynağı yoktur (``bend_radius_ratio`` dışında); kullanılan her kural
#: çıktının ``declared`` listesine girer.
ROUTE_ASSUMED_RULES: Dict[str, Dict] = {
    'bend_radius_ratio': {
        'value': 1.5,
        'basis': ('centreline bend radius / pipe size = 1.5, the long-radius '
                  '90 deg elbow (Crane TP-410 Appendix A); applied to the '
                  'pipe OUTER diameter'),
        'sourced': True,
    },
    'axial_leg_split': {
        'value': (0.25, 0.50, 0.25),
        'basis': ('share of the free axial length given to the first, middle '
                  'and last axial legs; layout assumption, no source'),
        'sourced': False,
    },
    'loop_direction': {
        'value': 'radially_outward',
        'basis': ('the expansion loop bulges away from the engine axis; '
                  'layout assumption, no source'),
        'sourced': False,
    },
    'main_valve_station_fraction': {
        'value': 0.30,
        'basis': ('main valve at 30 % of the developed line length from the '
                  'upstream end; layout assumption, no source'),
        'sourced': False,
    },
    'supply_plane_offset_fraction': {
        'value': 0.15,
        'basis': ('upstream end (pump outlet or stage interface) lies 0.15 '
                  'engine lengths ahead of the reference plane; layout '
                  'assumption, no source. It is moved further ahead when '
                  'four elbows would not fit'),
        'sourced': False,
    },
    'supply_radial_gap_ratio': {
        'value': 2.0,
        'basis': ('upstream end sits 2 pipe outer diameters outside the head '
                  'outer radius; layout assumption, no source'),
        'sourced': False,
    },
    'manifold_radial_gap_ratio': {
        'value': 1.5,
        'basis': ('coolant-manifold end sits 1.5 pipe outer diameters outside '
                  'the nozzle exit outer radius; layout assumption, no '
                  'source'),
        'sourced': False,
    },
    'head_inlet_radius_fraction': {
        'value': 0.5,
        'basis': ('injector-head inlet at half the head outer radius; layout '
                  'assumption, no source'),
        'sourced': False,
    },
}

NOT_MODELLED = {
    'flexible_joints': (
        'Bellows, flexible hoses and gimbal-plane wraparound ducts are NOT '
        'routed or designed: the route is a hard line.'),
    'other_hardware': (
        'Interference is checked against the supplied chamber/nozzle '
        'envelope only. Turbopump, valves, actuators, brackets and the other '
        'propellant line are NOT checked.'),
    'route_pressure_drop': (
        'The route does not feed back into the line pressure drop: the '
        'engine pressure budget keeps its own declared length and elbow '
        'count.'),
}

#: 90°'lik yayın köşe çizgisine göre kısalması, bükme yarıçapı cinsinden.
_CORNER_SAVING = 2.0 - math.pi / 2.0
_UNIT_TOL = 1e-9
#: En yakın uzaklık taramasının adımı (dış çapın kesri; sayısal ayar).
_CLEARANCE_STEP_RATIO = 0.05


def not_computed(reason: str, missing: Sequence[str] = (), **extra) -> Dict:
    """Adlı ret kaydı: sayı yok, neden ve eksik girdiler var."""
    return {'status': 'not_computed', 'reason': str(reason),
            'missing_inputs': [str(m) for m in missing], **extra}


def _rule(name: str):
    return ROUTE_ASSUMED_RULES[name]['value']


def _declare(names: Sequence[str]) -> List[Dict]:
    return [{'rule': n,
             'value': (list(ROUTE_ASSUMED_RULES[n]['value'])
                       if isinstance(ROUTE_ASSUMED_RULES[n]['value'], tuple)
                       else ROUTE_ASSUMED_RULES[n]['value']),
             'kind': ('standard' if ROUTE_ASSUMED_RULES[n]['sourced']
                      else 'assumed'),
             'basis': ROUTE_ASSUMED_RULES[n]['basis']} for n in names]


def _point(value, name: str) -> np.ndarray:
    try:
        p = np.asarray(value, dtype=float)
    except (TypeError, ValueError):
        raise ValueError(f'{name} must be three finite coordinates [m]')
    if p.shape != (3,) or not np.all(np.isfinite(p)):
        raise ValueError(f'{name} must be three finite coordinates [m]')
    return p


# ===========================================================================
# Köşe listesinden güzergâh
# ===========================================================================
def route_from_corners(corners_m: Sequence[Sequence[float]],
                       bend_radius_m: float) -> Dict:
    """Köşe noktaları ve tek bükme yarıçapından düz + yay güzergâhı.

    Köşe açısı serbesttir (90° şart değil). Teğet boyu ``r·tan(θ/2)``
    komşu düz parçaya sığmazsa ValueError: yarıçap sessizce küçültülmez.
    """
    r_b = require_positive(bend_radius_m, 'bend_radius_m', '[m]')
    pts = [_point(c, f'corners_m[{i}]') for i, c in enumerate(corners_m)]
    if len(pts) < 2:
        raise ValueError('corners_m needs at least two points')
    legs = [pts[i + 1] - pts[i] for i in range(len(pts) - 1)]
    lengths = [float(np.linalg.norm(v)) for v in legs]
    if min(lengths) <= 0.0:
        raise ValueError('corners_m contains two coincident points')
    dirs = [v / n for v, n in zip(legs, lengths)]

    tangents = [0.0]
    angles = []
    for i in range(1, len(pts) - 1):
        c = float(np.clip(np.dot(dirs[i - 1], dirs[i]), -1.0, 1.0))
        theta = math.acos(c)
        if theta <= _UNIT_TOL:
            raise ValueError(
                f'corners_m[{i}] is not a corner: its two legs are collinear')
        if math.pi - theta <= _UNIT_TOL:
            raise ValueError(
                f'corners_m[{i}] folds the line back on itself (180 deg)')
        angles.append(theta)
        tangents.append(r_b * math.tan(theta / 2.0))
    tangents.append(0.0)

    straights = []
    for i, n in enumerate(lengths):
        kalan = n - tangents[i] - tangents[i + 1]
        if kalan < -_UNIT_TOL:
            raise ValueError(
                f'bend radius {r_b:g} m does not fit on leg {i + 1}: the leg '
                f'is {n:g} m long and its two bends need '
                f'{tangents[i] + tangents[i + 1]:g} m. The radius was NOT '
                'reduced.')
        straights.append(max(0.0, kalan))

    segments: List[Dict] = []
    s = 0.0
    for i, d in enumerate(dirs):
        a = pts[i] + d * tangents[i]
        b = a + d * straights[i]
        segments.append({'kind': 'straight', 'index': i, 's0_m': s,
                         'length_m': straights[i], 'start_m': a.tolist(),
                         'end_m': b.tolist(), 'direction': d.tolist()})
        s += straights[i]
        if i < len(angles):
            d2 = dirs[i + 1]
            theta = angles[i]
            normal = d2 - d * math.cos(theta)
            normal /= np.linalg.norm(normal)
            centre = b + normal * r_b
            segments.append({
                'kind': 'bend', 'index': i, 's0_m': s,
                'length_m': r_b * theta, 'angle_rad': theta,
                'radius_m': r_b, 'centre_m': centre.tolist(),
                'start_m': b.tolist(),
                'end_m': (pts[i + 1] + d2 * tangents[i + 1]).tolist(),
                'direction': d.tolist(), 'normal': normal.tolist(),
                'end_direction': d2.tolist()})
            s += r_b * theta
    return {
        'status': 'computed',
        'corners_m': [p.tolist() for p in pts],
        'bend_radius_m': r_b,
        'length_m': s,
        'elbow_count': len(angles),
        'straight_lengths_m': straights,
        'segments': segments,
        'anchor_distance_m': float(np.linalg.norm(pts[-1] - pts[0])),
    }


def _segment_point(seg: Dict, u: float) -> np.ndarray:
    """Parçanın başından ``u`` metre içerideki nokta."""
    p0 = np.asarray(seg['start_m'])
    d = np.asarray(seg['direction'])
    if seg['kind'] == 'straight':
        return p0 + d * u
    phi = u / seg['radius_m']
    n = np.asarray(seg['normal'])
    return p0 + seg['radius_m'] * (d * math.sin(phi)
                                   + n * (1.0 - math.cos(phi)))


def point_at_station(route: Dict, s_m: float) -> List[float]:
    """Açınım koordinatı ``s`` [m] olan merkez çizgisi noktası."""
    s = require_non_negative(s_m, 's_m', '[m]')
    if s > route['length_m'] * (1.0 + _UNIT_TOL):
        raise ValueError(f's_m = {s:g} m is beyond the line length '
                         f"{route['length_m']:g} m")
    for seg in route['segments']:
        if s <= seg['s0_m'] + seg['length_m']:
            return _segment_point(seg, s - seg['s0_m']).tolist()
    return list(route['segments'][-1]['end_m'])


# ===========================================================================
# U ilmeği üreteci
# ===========================================================================
def loop_route(*, start_m=None, end_m=None,
               outer_diameter_m: Optional[float] = None,
               target_length_m: Optional[float] = None,
               elbow_count: int = ROUTE_ELBOW_COUNT,
               bend_radius_m: Optional[float] = None,
               loop_direction: Optional[Sequence[float]] = None,
               envelope_xr_m: Optional[Sequence[Sequence[float]]] = None
               ) -> Dict:
    """Verilen boyu ve dört dirseği tam karşılayan hat güzergâhı.

    ``target_length_m`` ZORUNLUDUR (motorun beyan ettiği hat boyu); burada
    ikinci bir kopyası tutulmaz. ``envelope_xr_m`` kamara/lüle dış zarfının
    (x, r) noktalarıdır; verilirse en yakın uzaklık denetlenir.

    Uçlar istenen boya sığmıyorsa güzergâh ÜRETİLMEZ (``not_computed``),
    boy değiştirilmez; gereken en kısa boy ``required_length_m``dedir.
    """
    eksik = [ad for ad, v in (('start_m', start_m), ('end_m', end_m),
                              ('outer_diameter_m', outer_diameter_m),
                              ('target_length_m', target_length_m))
             if v is None]
    if eksik:
        return not_computed('the route needs both end points, the pipe outer '
                            'diameter and the declared line length', eksik)
    s_pt, e_pt = _point(start_m, 'start_m'), _point(end_m, 'end_m')
    d_o = require_positive(outer_diameter_m, 'outer_diameter_m', '[m]')
    boy = require_positive(target_length_m, 'target_length_m', '[m]')
    n = require_whole_number(elbow_count, 'elbow_count', '[-]')
    if n != ROUTE_ELBOW_COUNT:
        return not_computed(
            f'this route family has exactly {ROUTE_ELBOW_COUNT} elbows; '
            f'{n} were requested')
    kurallar = ['axial_leg_split', 'main_valve_station_fraction']
    if bend_radius_m is None:
        r_b = _rule('bend_radius_ratio') * d_o
        kurallar.insert(0, 'bend_radius_ratio')
    else:
        r_b = require_positive(bend_radius_m, 'bend_radius_m', '[m]')

    delta = e_pt - s_pt
    dx = float(delta[0])
    yanal = np.array([0.0, delta[1], delta[2]])
    if loop_direction is None:
        kurallar.append('loop_direction')
        # Radyal dışa yön: başlangıcın eksenden uzaklaşma yönü; başlangıç
        # eksendeyse varış noktasınınki; ikisi de eksendeyse +y.
        for aday in (s_pt, e_pt, np.array([0.0, 1.0, 0.0])):
            v = np.array([0.0, aday[1], aday[2]])
            if np.linalg.norm(v) > _UNIT_TOL:
                break
    else:
        v = _point(loop_direction, 'loop_direction')
        if abs(v[0]) > _UNIT_TOL * np.linalg.norm(v):
            raise ValueError('loop_direction must be perpendicular to the '
                             'engine axis (zero x component)')
        if np.linalg.norm(v) <= 0.0:
            raise ValueError('loop_direction must not be the zero vector')
    n_hat = v / np.linalg.norm(v)

    # Her eksenel koşu komşu teğetlerini taşımalı: r + 2r + r = 4r.
    en_az_dx = ROUTE_ELBOW_COUNT * r_b
    if abs(dx) < en_az_dx * (1.0 - _UNIT_TOL):
        return not_computed(
            f'the two ends are {abs(dx):.4g} m apart along the engine axis, '
            f'but four elbows of radius {r_b:.4g} m need at least '
            f'{en_az_dx:.4g} m')
    kisalma = ROUTE_ELBOW_COUNT * _CORNER_SAVING * r_b
    c = boy + kisalma - abs(dx)
    # İlmeğin iki kolu da (h ve |Δ⊥ - h·n̂|) iki teğeti, 2·r_b'yi taşımalı.
    # Bunu sağlayan en küçük C, dolayısıyla en kısa hat boyu:
    kol = 2.0 * r_b
    yanal_n = float(np.dot(yanal, n_hat))
    dik2 = max(0.0, float(yanal @ yanal) - yanal_n ** 2)
    c_en_az = max(kol + math.sqrt((yanal_n - kol) ** 2 + dik2),
                  yanal_n + math.sqrt(max(0.0, kol ** 2 - dik2)) + kol)
    if c < c_en_az * (1.0 - _UNIT_TOL):
        gereken = abs(dx) + c_en_az - kisalma
        return not_computed(
            f'the declared line length {boy:.4g} m is too short for four '
            f'elbows of radius {r_b:.4g} m between these ends; at least '
            f'{gereken:.4g} m is needed. The length was NOT changed',
            required_length_m=float(gereken))
    h = (c * c - float(yanal @ yanal)) / (2.0 * (c - yanal_n))

    x_hat = np.array([math.copysign(1.0, dx), 0.0, 0.0])
    serbest = abs(dx) - en_az_dx
    pay = _rule('axial_leg_split')
    l1 = r_b + pay[0] * serbest
    l3 = 2.0 * r_b + pay[1] * serbest
    koseler = [s_pt, s_pt + l1 * x_hat]
    koseler.append(koseler[-1] + h * n_hat)
    koseler.append(koseler[-1] + l3 * x_hat)
    koseler.append(koseler[-1] + yanal - h * n_hat)
    koseler.append(e_pt)
    route = route_from_corners(koseler, r_b)

    route['outer_diameter_m'] = d_o
    route['loop_depth_m'] = h
    route['target_length_m'] = boy
    route['main_valve'] = {
        's_m': _rule('main_valve_station_fraction') * route['length_m']}
    route['main_valve']['position_m'] = point_at_station(
        route, route['main_valve']['s_m'])
    route['support_points'] = [
        {'s_m': 0.0, 'kind': 'fixed', 'position_m': s_pt.tolist()},
        {'s_m': route['length_m'], 'kind': 'fixed',
         'position_m': e_pt.tolist()}]
    route['declared'] = _declare(kurallar)
    route['checks'] = {'clearance': envelope_clearance(
        route, envelope_xr_m, d_o)}
    govde = json.dumps([route['corners_m'], r_b, d_o], sort_keys=True)
    route['route_signature'] = hashlib.sha256(
        govde.encode('utf-8')).hexdigest()[:16]
    route['not_modelled'] = dict(NOT_MODELLED)
    return route


def assumed_endpoints(*, role: str, outer_diameter_m: float,
                      engine_length_m: float, head_x_m: float,
                      head_outer_radius_m: float, exit_x_m: float,
                      exit_outer_radius_m: float,
                      reference_x_m: Optional[float] = None,
                      azimuth_deg: float = 0.0) -> Dict:
    """CAD planı yokken kullanılacak VARSAYILMIŞ hat uçları.

    ``role``: ``'injector_head'`` (oksitleyici ya da ablatif motor yakıtı)
    ya da ``'coolant_manifold'`` (rejeneratif motorda yakıtın lüle çıkışına
    inişi). ``reference_x_m`` verilmezse kafa düzlemidir (gimbal ekseni
    biliniyorsa çağıran onu verir).
    """
    if role not in ('injector_head', 'coolant_manifold'):
        raise ValueError("role must be 'injector_head' or 'coolant_manifold' "
                         f'(got {role!r})')
    d_o = require_positive(outer_diameter_m, 'outer_diameter_m', '[m]')
    l_eng = require_positive(engine_length_m, 'engine_length_m', '[m]')
    r_head = require_positive(head_outer_radius_m, 'head_outer_radius_m',
                              '[m]')
    r_exit = require_positive(exit_outer_radius_m, 'exit_outer_radius_m',
                              '[m]')
    x_ref = float(head_x_m if reference_x_m is None else reference_x_m)
    r_b = _rule('bend_radius_ratio') * d_o
    kurallar = ['supply_plane_offset_fraction', 'supply_radial_gap_ratio']
    if role == 'injector_head':
        x_end = float(head_x_m)
        r_end = _rule('head_inlet_radius_fraction') * r_head
        kurallar.append('head_inlet_radius_fraction')
    else:
        x_end = float(exit_x_m)
        r_end = r_exit + _rule('manifold_radial_gap_ratio') * d_o
        kurallar.append('manifold_radial_gap_ratio')
    # Dört dirsek için gereken en az eksenel açıklık, kural payından büyükse
    # başlangıç o kadar geriye alınır.
    x_start = min(x_ref - _rule('supply_plane_offset_fraction') * l_eng,
                  x_end - ROUTE_ELBOW_COUNT * r_b)
    r_start = r_head + _rule('supply_radial_gap_ratio') * d_o
    az = math.radians(float(azimuth_deg))
    birim = np.array([0.0, math.cos(az), math.sin(az)])
    return {
        'start_m': (np.array([x_start, 0.0, 0.0]) + r_start * birim).tolist(),
        'end_m': (np.array([x_end, 0.0, 0.0]) + r_end * birim).tolist(),
        'role': role,
        'declared': _declare(kurallar),
    }


# ===========================================================================
# Zarf denetimi ve ağ
# ===========================================================================
def _sample(route: Dict, step_m: float):
    """Merkez çizgisi noktaları ve açınım koordinatları."""
    pts, s_list = [], []
    for seg in route['segments']:
        if seg['length_m'] <= 0.0:
            continue
        n = max(1, int(math.ceil(seg['length_m'] / step_m)))
        for k in range(n):
            u = seg['length_m'] * k / n
            pts.append(_segment_point(seg, u))
            s_list.append(seg['s0_m'] + u)
    pts.append(np.asarray(route['segments'][-1]['end_m']))
    s_list.append(route['length_m'])
    return np.asarray(pts), np.asarray(s_list)


def _signed_distance(pts: np.ndarray, env: np.ndarray) -> np.ndarray:
    """Noktaların dönel zarfa uzaklığı; zarfın içinde eksi."""
    q = np.column_stack([pts[:, 0], np.hypot(pts[:, 1], pts[:, 2])])
    en_yakin = np.full(len(q), np.inf)
    # Zarf eğrisi + iki uç yüzü (eksene inen kapaklar).
    kenarlar = np.vstack([[env[0, 0], 0.0], env, [env[-1, 0], 0.0]])
    for a, b in zip(kenarlar[:-1], kenarlar[1:]):
        ab = b - a
        l2 = float(ab @ ab)
        t = (np.zeros(len(q)) if l2 == 0.0
             else np.clip(((q - a) @ ab) / l2, 0.0, 1.0))
        en_yakin = np.minimum(en_yakin, np.linalg.norm(
            q - (a + t[:, None] * ab), axis=1))
    icte = ((q[:, 0] > env[0, 0]) & (q[:, 0] < env[-1, 0])
            & (q[:, 1] < np.interp(q[:, 0], env[:, 0], env[:, 1])))
    return np.where(icte, -en_yakin, en_yakin)


def envelope_clearance(route: Dict,
                       envelope_xr_m: Optional[Sequence[Sequence[float]]],
                       outer_diameter_m: float) -> Dict:
    """Merkez çizgisinin dönel zarfa en küçük uzaklığı; ölçüt ≥ D_o.

    Zarf eksenel simetrik olduğundan uzaklık (x, r) yarı düzleminde
    ölçülür. Hat zarfa BAĞLANIYORSA (uç noktası zarfa D_o'dan yakınsa) o
    uçtaki son bükme ve düz parça denetim dışıdır ve ``excluded_ends``
    alanında adıyla durur; yoksa her bağlantı kendini ihlal sayardı.
    """
    d_o = require_positive(outer_diameter_m, 'outer_diameter_m', '[m]')
    if envelope_xr_m is None:
        return {'status': 'not_evaluated',
                'reason': 'no chamber/nozzle envelope was supplied',
                'missing_inputs': ['envelope_xr_m']}
    env = np.asarray(envelope_xr_m, dtype=float)
    if (env.ndim != 2 or env.shape[1] != 2 or len(env) < 2
            or not np.all(np.isfinite(env)) or np.any(env[:, 1] < 0.0)
            or np.any(np.diff(env[:, 0]) < 0.0)):
        raise ValueError('envelope_xr_m must be at least two finite (x, r) '
                         'points [m] with r >= 0 and x non-decreasing')
    pts, s = _sample(route, _CLEARANCE_STEP_RATIO * d_o)
    uzaklik = _signed_distance(pts, env)
    bukmeler = [g for g in route['segments'] if g['kind'] == 'bend']
    tut = np.ones(len(s), dtype=bool)
    haric = []
    if bukmeler and abs(uzaklik[0]) < d_o:
        tut &= s > bukmeler[0]['s0_m'] + bukmeler[0]['length_m']
        haric.append('upstream')
    if bukmeler and abs(uzaklik[-1]) < d_o:
        tut &= s < bukmeler[-1]['s0_m']
        haric.append('downstream')
    if not np.any(tut):
        return {'status': 'not_evaluated', 'excluded_ends': haric,
                'reason': 'the whole line lies in its end connections'}
    i = int(np.argmin(np.where(tut, uzaklik, np.inf)))
    en_az = float(uzaklik[i])
    return {
        'status': ('clear' if en_az >= d_o * (1.0 - _UNIT_TOL)
                   else 'violated'),
        'min_centreline_distance_m': en_az,
        'required_m': d_o,
        'at_m': pts[i].tolist(),
        'excluded_ends': haric,
        '_basis': ('smallest distance from the line centreline to the '
                   'axisymmetric envelope; required >= one pipe outer '
                   'diameter (layout assumption, no source). The last bend '
                   'and straight at an end that attaches to the envelope '
                   'are excluded'),
    }


def discretize_route(route: Dict, *, max_element_m: float,
                     bend_elements: int = 4,
                     stations_m: Sequence[float] = ()) -> Dict:
    """Merkez çizgisini kiriş düğümlerine böler (``line_modal`` okur).

    ``stations_m`` içindeki her açınım koordinatı bir düğüm olur (vana
    kütlesi ve destekler için). Dönüş: ``nodes_m``, ``s_m`` ve eleman
    başına ``element_kind`` / ``element_radius_m``.
    """
    h = require_positive(max_element_m, 'max_element_m', '[m]')
    n_b = require_whole_number(bend_elements, 'bend_elements', '[-]')
    if n_b < 1:
        raise ValueError('bend_elements must be at least 1')
    ist = sorted(require_non_negative(v, 'stations_m', '[m]')
                 for v in stations_m)
    if ist and ist[-1] > route['length_m'] * (1.0 + _UNIT_TOL):
        raise ValueError('stations_m lies beyond the line length')
    nodes, s_list, kinds, radii = [], [], [], []
    tol = 1e-9 * route['length_m']
    for seg in route['segments']:
        if seg['length_m'] <= tol:
            continue
        n = (n_b if seg['kind'] == 'bend'
             else max(1, int(math.ceil(seg['length_m'] / h - _UNIT_TOL))))
        u = [seg['length_m'] * k / n for k in range(n + 1)]
        for s in ist:
            yerel = s - seg['s0_m']
            if tol < yerel < seg['length_m'] - tol and all(
                    abs(yerel - v) > tol for v in u):
                u.append(yerel)
        u.sort()
        if not nodes:
            nodes.append(_segment_point(seg, 0.0))
            s_list.append(seg['s0_m'])
        for v in u[1:]:
            nodes.append(_segment_point(seg, v))
            s_list.append(seg['s0_m'] + v)
            kinds.append(seg['kind'])
            radii.append(seg.get('radius_m'))
    return {'nodes_m': np.asarray(nodes), 's_m': np.asarray(s_list),
            'element_kind': kinds, 'element_radius_m': radii}
