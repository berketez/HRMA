"""Turbopompa yerleşimi ve gövdesi: parça kayıtları (CAD v2 biçimi), boşluklar.

V310 TURBO-CAD (22 Ara 2026). ``turbopump_design``, ``turbine_design`` ve
``rotor_design`` sonuçlarından tek birimin (bir mil) bütün parçalarını kurar;
OCC kullanmaz. Katıyı ``hrma.export.cad_turbopump`` üretir.

NEREDEN GELİR
-------------
* Akış yolu, kanat, salyangoz alanı, mil ve yatak çapı: tasarım modülleri.
* Gövde eti: ince cidar p·r/t, emniyet akmada 1,1 ve kopmada 1,4
  [NASA SP-8109 Tablo III]; döküm alt sınırı ASSUMED.
* Türbin giriş torusu: Mach 0,25–0,30, debiye %10–20 pay, sabit çap
  [SP-8110 §3.2.4]; sıra arası eksenel boşluk kirişin %25'i [SP-8110 §2.4];
  kanat ucu boşluğu boyun %1'i, en az 0,0075 in [SP-8110 §3.4.1.1.6, Tablo V].
* Aşınma halkası boşluğu 0,0005·D2 [SP-8109 §2.3.1]; indüser uç boşluğu
  0,005 in [SP-8052 Şekil 20, kaplanmış giriş].
* Labirent mil keçesi: çapsal boşluk en az 0,010 in, diş adımı çapsal
  boşluğun 10 katı [SP-8121 §3.3.5.1.1 ve Şekil 45; şekil 0,010 in'de başlar].
  0,0005-0,001·d kuralı YÜZER HALKA keçesinindir (§3.3.5.2.1; halka milde
  merkezlenir); sabit labirente uygulanınca 6,6 ve 12 µm çıkıyordu. Sızıntı
  debisi SP-8121 Şekil 43'ün akış katsayısıyla hesaplanır.
* Yatak dış ölçüsü: ``BEARING_61900`` (dağıtıcı tablosu, ISO 15 metni elde
  YOK; satırların kaynağı tabloda).

KATI TARİFİ: ``geometry.kind = 'turbo_csg'``; ``steps`` sırayla uygulanır.
``revolve`` (x, r) çokgeni (``{'spline': [...]}`` eğri parça), ``torus``,
``cylinder`` / ``cone`` (serbest eksen), ``hole_ring``, ``surface_set``
(``surface_sets`` içindeki kanat ya da salyangoz yüzeyleri) ve ``group``
(önce kendi içinde birleşen takım).

Ölçüler mm, eksen +x (pompa girişinden türbine), dönme +θ.
"""

import math
from typing import Dict, List, Optional

import numpy as np

from hrma.analysis import blade_geometry as bg
from hrma.analysis._input_guards import require_positive
from hrma.analysis.bolted_joint import (BOLT_CLEARANCE_HOLE_DIAMETER_MM,
                                        THREAD_STRESS_AREA_MM2)
from hrma.analysis.rotor_design import (
    BALL_PER_SECTION, BALL_PITCH_PER_DIAMETER, BEARING_61900,
    CASTING_WALL_MIN_M, DISC_RIM_MARGIN_M, IMPELLER_WALL_PER_DIAMETER,
    ROW_GAP_PER_CHORD, SEAL_PACK_FILL, SEAL_PACK_LENGTH_PER_SHAFT_DIAMETER,
    SHAFT_END_PER_BORE, SHAFT_NUT_PER_BORE,
    SIDE_GAP_MIN_M, SIDE_GAP_PER_D2, SPINNER_LENGTH_PER_HUB_RADIUS,
    TURBINE_GAP_MIN_M, TURBINE_GAP_PER_BORE, WEB_PER_BORE,
    shaft_in_spinner_m)
from hrma.analysis.turbine_design import (
    BLADE_TIP_CLEARANCE_MIN_M, BLADE_TIP_CLEARANCE_RATIO)
from hrma.analysis.turbopump_design import (
    DIFFUSER_INCLUDED_ANGLE_DEFAULT_DEG, design_conical_diffuser)
from hrma.analysis.turbopump_sizing import M_PER_IN
from hrma.constants import P_SEA_LEVEL_PA, R_UNIVERSAL
from hrma.data.fastener_tables import (BOLT_LENGTH_SERIES_MM, BOLT_SIZES,
                                       HEX_BOLT, ISO4017_LENGTH_RANGE_MM,
                                       nominal_diameter_mm)

__all__ = ['turbopump_unit', 'BEARING_61900', 'ASSUMED', 'TurbopumpLayoutError',
           'volute_surfaces', 'meridional_polygons', 'swept_clearances']

MM = 1000.0
IN = M_PER_IN * MM

#: Gövde emniyeti [SP-8109 Tablo III, s. 51].
YIELD_SF, ULTIMATE_SF = 1.1, 1.4
#: Türbin giriş torusu [SP-8110 §3.2.4].
MANIFOLD_MACH, MANIFOLD_FLOW_MARGIN = 0.275, 1.15
#: Türbin gaz geçidinin kökü ile orta gövdenin dış yüzü arasında kalması
#: gereken en az et [mm] (yerleşim payı; kaynak doğrulanmadı).
NOZZLE_RING_ROOT_MIN_MM = 1.0
BLADE_TIP_CLEARANCE_MIN_MM = BLADE_TIP_CLEARANCE_MIN_M * MM
WEAR_RING_CLEARANCE_PER_D2 = 0.0005          # SP-8109 §2.3.1
#: En küçük uçmuş çarkta (LR91-AJ-3, D2 4,35 in; SP-8109 Tablo I) aynı kuralın
#: verdiği boşluk [mm]: bunun altı yayımlanmış uygulamanın dışındadır.
WEAR_RING_CLEARANCE_PUBLISHED_MIN_MM = 0.0005 * 4.35 * IN
#: Labirent keçe [SP-8121 §3.3.5.1.1, Şekil 45]: en küçük çapsal boşluk ve
#: diş adımı / çapsal boşluk.
LABYRINTH_DIAMETRAL_CLEARANCE_MIN_MM = 0.010 * IN
LABYRINTH_PITCH_PER_CLEARANCE = 10.0
#: Düz labirentin akış katsayısı φ = Q/(A·√(2gΔH)) [SP-8121 Şekil 43, eğri 4,
#: 5 ve 10: boşluk 0,019 in, Re 2,2e4-8e4]; en küçük ve en büyük okuma ±0,02.
LABYRINTH_FLOW_COEFFICIENT = (0.36, 0.52)
INDUCER_TIP_CLEARANCE_MM = 0.005 * IN        # SP-8052 Şekil 20
#: Disk ve halka yüzü kanat kenarından bu kadar taşar [mm]: kanat giriş ve
#: çıkış kenarı disk yüzüne teğet kalırsa katı birleşimi kurulamıyor (ölçüldü).
RIM_MARGIN_MM = DISC_RIM_MARGIN_M * MM
#: Birleşme cıvatası sınıfı 8.8: kanıt gerilmesi 580 MPa (ISO 898-1, d ≤ 16).
BOLT_PROOF_MPA = 580.0

#: ASSUMED biçim kuralları: ad -> (değer, gerekçe). Çıktıya aynen yazılır.
ASSUMED = {
    'casting_wall_min_mm': (CASTING_WALL_MIN_M * MM, 'smallest cast wall; NASA SP-125 p. 222 only '
                            'says as thin as good foundry practice allows'),
    'side_gap_per_d2': (SIDE_GAP_PER_D2, 'impeller front and back side gap / D2, at '
                        'least 0.8 mm; no published ratio was found'),
    'web_per_bore': (WEB_PER_BORE, 'bearing web thickness / shaft diameter, not '
                     'below the casting wall'),
    'inlet_straight_per_tip': (0.35, 'straight inlet ahead of the spinner / '
                               'inducer tip diameter'),
    'spinner_per_hub': (SPINNER_LENGTH_PER_HUB_RADIUS, 'elliptic spinner length / hub radius'),
    'thread_engagement_per_d': (1.5, 'tapped length / bolt diameter'),
    'bolt_pitch_max_per_d': (6.0, 'largest bolt spacing / bolt diameter'),
    'ball_per_section': (BALL_PER_SECTION, 'ball diameter / radial section of the '
                         'bearing; the bearing maker decides it'),
    'neck_width_per_section': (0.60, 'volute throat neck width / section '
                               'diameter, capped by the design width b3'),
    'neck_width_max_per_b3': (0.92, 'largest neck width / design inlet width '
                              'b3; the neck stays inside the throat slot'),
    'volute_start_deg': (14.0, 'first drawn volute section; there the spiral '
                         'still lies inside the discharge duct'),
    'nozzle_ring_rim_mm': (2.5, 'solid rim above and below the turbine '
                           'nozzle passages'),
    'port_flange_gap_mm': (4.0, 'gap between the turbine casing flange and '
                           'the gas inlet flange, room for a bolt head'),
    'labyrinth_depth': (0.5, 'smallest share of the sleeve wall left under '
                        'the labyrinth cavities; NASA SP-8121 asks for a '
                        'cavity as deep as the pitch, the sleeve is thinner'),
}


def _a(ad):
    return ASSUMED[ad][0]


ROLE_COLOR = {'inducer': '#8f2f2f', 'impeller': '#b0483a', 'shaft': '#aab2bb',
              'turbine_rotor': '#a03a2a', 'bearing': '#d9dde2', 'cage': '#b98a3c',
              'pump_housing': '#7fa83a', 'inlet_housing': '#b9b7a2',
              'center_housing': '#3f6fb0', 'turbine_manifold': '#cf8f2e',
              'turbine_static': '#3a7f9c', 'turbine_casing': '#cf8f2e',
              'seal': '#d8b24a', 'fastener': '#5a6270', 'spinner': '#8f2f2f'}


class TurbopumpLayoutError(ValueError):
    """Yerleşim kurulamadı — adlı ret (``code``)."""

    def __init__(self, code, message):
        super().__init__(f'{code}: {message}')
        self.code = code


# ===========================================================================
# Küçük kurallar
# ===========================================================================
def wall_thickness_mm(pressure_Pa, radius_mm, material) -> float:
    """İnce cidar kuralı ile döküm alt sınırının büyüğü [mm]."""
    p = max(0.0, float(pressure_Pa))
    izin = min(material['yield_strength'] / YIELD_SF,
               material['ultimate_strength'] / ULTIMATE_SF)
    return max(_a('casting_wall_min_mm'), p * radius_mm / izin)


def _bolting(pressure_Pa, seal_radius_mm, inner_radius_mm) -> Dict:
    """Ayrılma kuvvetini taşıyan en küçük M boyu ve adedi (6'nın katı değil,
    çift sayı). Cıvata dairesi ``inner_radius_mm`` + baş payı."""
    F = max(0.0, pressure_Pa) * math.pi * (seal_radius_mm / MM) ** 2
    for size in BOLT_SIZES:
        d = nominal_diameter_mm(size)
        s = HEX_BOLT[size]['s']
        rb = inner_radius_mm + 0.5 * s / math.cos(math.pi / 6) + 0.8
        n = max(6, int(math.ceil(2 * math.pi * rb
                                 / (_a('bolt_pitch_max_per_d') * d))))
        n += n % 2
        need = F * ULTIMATE_SF / (BOLT_PROOF_MPA * 1e6
                                  * THREAD_STRESS_AREA_MM2[size] * 1e-6)
        n_max = int(2 * math.pi * rb / (1.25 * s))
        n = max(n, int(math.ceil(need)))
        n += n % 2
        if n <= n_max:
            return {'size': size, 'd_mm': d, 's_mm': s,
                    'k_mm': HEX_BOLT[size]['k'], 'count': n, 'ring_r_mm': rb,
                    'separating_force_N': F,
                    'proof_utilisation': F * ULTIMATE_SF / (
                        n * BOLT_PROOF_MPA * THREAD_STRESS_AREA_MM2[size]),
                    'outer_r_mm': rb + 0.5 * s + 1.2,
                    'hole_mm': BOLT_CLEARANCE_HOLE_DIAMETER_MM[size],
                    'engagement_mm': _a('thread_engagement_per_d') * d}
    raise TurbopumpLayoutError('bolting_not_found',
                               'no bolt pattern carries the separating force')


def _bolt_length(size, need):
    lo, hi = ISO4017_LENGTH_RANGE_MM[size]
    for l in BOLT_LENGTH_SERIES_MM:
        if l >= need - 1e-9 and lo <= l <= hi:
            return float(l)
    raise TurbopumpLayoutError('bolt_length_not_found',
                               f'no ISO 4017 length for {size} x {need:.1f}')


# ===========================================================================
# Salyangoz yüzeyleri
# ===========================================================================
def _area_law(volute, theta_deg):
    """Tasarımın alan kuralı A(θ) [mm²]; θ dil başına süpürme açısıdır."""
    son = volute['sections'][-1]
    a = son['section_radius_m'] * MM
    r3 = volute['tongue_radius_m'] * MM
    f = theta_deg / son['theta_deg']
    if volute['method'] == 'constant_mean_velocity':
        return math.pi * a * a * f
    k = (a + r3) - math.sqrt((a + r3) ** 2 - a * a)
    q = k * f
    return math.pi * (q + math.sqrt(2.0 * r3 * q)) ** 2


def _neck_section(area, r3, b3, x_v):
    """r3 dışında kalan alanı TAM ``area`` olan kesit: daire + boyun."""
    kn = _a('neck_width_per_section')

    def alan(a):
        w = min(b3, kn * 2.0 * a)
        kose = w * a - (0.5 * w * math.sqrt(a * a - 0.25 * w * w)
                        + a * a * math.asin(0.5 * w / a))
        return math.pi * a * a + kose, w
    lo, hi = 1e-6, math.sqrt(area / math.pi) * 1.0001
    for _ in range(80):
        m = 0.5 * (lo + hi)
        if alan(m)[0] < area:
            lo = m
        else:
            hi = m
    a = 0.5 * (lo + hi)
    return a, alan(a)[1]


def _volute_section(xv, rc, a, w, rb):
    """Dört kenar (x, y): boyun tabanı, iki yan, büyük yay — ve aynı nokta
    dağılımında TAM daire. ``rb``: boyun tabanının yarıçapı."""
    rj = rc - math.sqrt(a * a - 0.25 * w * w)
    if rj <= rb + 0.02:
        # Daire tabanın altına iniyor: boyun daralır.
        rj = rb + 0.02
        w = 2.0 * math.sqrt(max(a * a - (rc - rj) ** 2, 1e-6))
    f0 = math.asin(min(1.0, 0.5 * w / a))

    def yay(fa, fb, n):
        f = np.linspace(fa, fb, n)
        return np.stack([xv + a * np.sin(f), rc + a * np.cos(f)], -1)
    ana = yay(math.pi + f0, 3 * math.pi - f0, 41)
    taban = np.array([[xv - 0.5 * w, rb], [xv + 0.5 * w, rb]])
    boyun = {'pressure': np.linspace(taban[0], ana[0], 5), 'te': ana,
             'suction': np.linspace(ana[-1], taban[1], 5),
             'le': np.linspace(taban[0], taban[1], 41)}
    f1 = 0.4 * f0
    daire = {'pressure': yay(math.pi + f1, math.pi + f0, 5), 'te': ana,
             'suction': yay(3 * math.pi - f0, 3 * math.pi - f1, 5),
             'le': yay(math.pi + f1, math.pi - f1, 41)}
    return boyun, daire


def volute_surfaces(volute: Dict, *, x_center_mm: float, wall_mm: float,
                    duct_length_mm: float, included_angle_deg: float,
                    stations: int = 41) -> Dict:
    """Spiral ve çıkış konisi: akış hacmi ve dış kabuk (dörder yan + kapak).

    Kesit, r3'ten dışarıda tasarım alanını TAM taşır: boyun köşeleri kadar
    daire küçülür. θ = 360°'de (+Y ekseni) koni +Z yönünde teğet ayrılır;
    koninin ilk kesiti spiralin son kesitiyle AYNIDIR ve boyun bir yarıçap
    içinde daireye kapanır. Yüzeyler: ``fluid_spiral``, ``fluid_duct``,
    ``outer_spiral``, ``outer_duct``.
    """
    if volute['tongue_count'] != 1:
        raise TurbopumpLayoutError('double_volute_not_drawn',
                                   'only the single-tongue volute is drawn')
    r3 = volute['tongue_radius_m'] * MM
    b3 = _a('neck_width_max_per_b3') * volute['inlet_width_m'] * MM
    th0 = _a('volute_start_deg')
    a_e = volute['sections'][-1]['section_radius_m'] * MM
    rc_e = r3 + a_e
    tan = math.tan(math.radians(included_angle_deg) / 2.0)
    out, rapor = {}, []
    for ad, t, rb in (('fluid', 0.0, r3 - 0.5),
                      ('outer', wall_mm, r3 + 0.35 * wall_mm)):
        bas = th0 if t == 0.0 else max(
            1.0, th0 - math.degrees(wall_mm / r3))
        spiral = {k: [] for k in ('pressure', 'te', 'suction', 'le')}
        for d in np.linspace(bas, 360.0, stations):
            A = _area_law(volute, d)
            a, w = _neck_section(A, r3, b3, x_center_mm)
            by, da = _volute_section(x_center_mm, r3 + a, a + t,
                                     min(w + 2 * t, 1.8 * (a + t)), rb)
            for k in spiral:
                spiral[k].append(np.column_stack(
                    [by[k], np.full(len(by[k]), math.radians(d))]))
            if t == 0.0:
                rapor.append({'theta_deg': float(d), 'area_mm2': float(A),
                              'section_radius_mm': float(a),
                              'neck_mm': float(w)})
        son = by, a
        # Koni: z boyunca; ilk kesit = spiralin son kesiti
        L = duct_length_mm + (1.0 if t == 0.0 else 0.0)
        n = max(10, int(L / 3.0))
        z = np.concatenate([np.linspace(0.0, a_e, 6)[:-1],
                            np.linspace(a_e, L, n)])
        kanal = {k: [] for k in spiral}
        for i, zz in enumerate(z):
            f = min(1.0, zz / a_e)
            f = f * f * (3 - 2 * f)                 # boyun -> daire geçişi
            aa = (1 - f) * son[1] + f * a_e + zz * tan
            by, da = _volute_section(x_center_mm, r3 + (
                (1 - f) * son[1] + f * a_e), aa + t, min(
                    w + 2 * t, 1.8 * (aa + t)), rb)
            for k in kanal:
                q = (1 - f) * by[k] + f * da[k]
                kanal[k].append(np.column_stack([
                    q[:, 0], np.hypot(q[:, 1], zz),
                    2 * math.pi + np.arctan2(zz, q[:, 1])]))
        for tur, k in (('spiral', spiral), ('duct', kanal)):
            out[f'{ad}_{tur}'] = bg._blade(f'volute_{ad}_{tur}', {
                q: np.stack(v, axis=1) for q, v in k.items()}, 1,
                planar_caps=True)
    out['sections'] = rapor
    out['end_radius_mm'] = a_e
    out['end_center_mm'] = rc_e
    out['outlet_radius_mm'] = a_e + duct_length_mm * tan
    return out


# ===========================================================================
# Parça toplayıcı
# ===========================================================================
class _Unit:
    def __init__(self, unit, prefix, materials):
        self.unit, self.prefix, self.mat = unit, prefix, materials
        self.parts: List[Dict] = []
        self.sets: Dict[str, Dict] = {}
        self.not_modelled: List[Dict] = []
        self.warnings: List[Dict] = []
        self.clear: Dict[str, float] = {}
        self.bolts: List[Dict] = []

    def add(self, name, role, material, steps, rotating, dims=None,
            explode=0.0, group='pump'):
        n = len(self.parts) + 1
        pid = f'{self.prefix}{n:02d}'
        self.parts.append({
            'id': pid, 'name': f'{self.unit}_{name}', 'group': '80_turbopump',
            'subgroup': group, 'role': role, 'class': 'load_bearing',
            'load_bearing': True, 'material': material, 'drawn': True,
            'color': ROLE_COLOR[role], 'rotating': bool(rotating),
            'geometry': {'kind': 'turbo_csg', 'profile_axes': ['x', 'r'],
                         'steps': steps},
            'dims': dims or {}, 'declared': [], 'explode_order': explode})
        return self.parts[-1]

    def add_bolts(self, name, b, x_seat, direction, length, explode, phase):
        self.add(name, 'fastener', self.mat['bolt'], [
            {'op': 'add', 'shape': 'hex_bolts', 'x_mm': x_seat,
             'direction': direction, 'ring_r_mm': b['ring_r_mm'],
             'count': b['count'], 'phase_deg': phase, 'd_mm': b['d_mm'],
             'length_mm': length, 'head_height_mm': b['k_mm'],
             'across_flats_mm': b['s_mm']}], False,
            dims={'standard': 'ISO 4017', 'size': b['size'],
                  'length_mm': length, 'count': b['count'],
                  'property_class': '8.8',
                  'proof_utilisation': b['proof_utilisation']},
            explode=explode, group='fasteners')
        self.bolts.append(dict(b, name=name, length_mm=length))


def _rev(op, profile):
    # Kendini kesen profil OCC'de "geçerli" ama yanlış katı veriyordu.
    from shapely.geometry import Polygon
    pts = []
    for q in profile:
        pts += list(q['spline']) if isinstance(q, dict) else [q]
    if not Polygon(pts).is_valid:
        raise TurbopumpLayoutError('profile_self_intersects', 'a revolved '
                                   'profile crosses itself; the wall '
                                   'vanishes somewhere')
    return {'op': op, 'shape': 'revolve', 'profile': profile}


def _rect(op, x0, x1, r0, r1):
    return _rev(op, [[x0, r0], [x1, r0], [x1, r1], [x0, r1]])


def _joint_phase(count):
    """Gövde birleşmesi cıvatalarının açısı [°]: ağızlar (−Z dren, +Z basma)
    iki cıvatanın ORTASINA düşer. Sabit 15° iken altı cıvatalı LOX biriminde
    bir cıvata başı dren göbeğine giriyordu (OCC 19,9 mm³, 22 Ara 2026)."""
    return (270.0 + 180.0 / count) % (360.0 / count)


def _holes(x0, x1, R, d, n, phase=0.0):
    return {'op': 'cut', 'shape': 'hole_ring', 'x0_mm': x0, 'x1_mm': x1,
            'ring_r_mm': R, 'd_mm': d, 'count': n, 'phase_deg': phase}


def _cyl(op, origin, axis, r, length, r1=None):
    k = {'op': op, 'shape': 'cylinder' if r1 is None else 'cone',
         'origin_mm': [float(v) for v in origin],
         'axis': [float(v) for v in axis], 'radius_mm': float(r),
         'length_mm': float(length)}
    if r1 is not None:
        k['radius_end_mm'] = float(r1)
    return k


def _port_flange(origin, axis, r_pipe, wall, length):
    """Boru ucuna flanş: (ekleme adımları, kesme adımları, künye)."""
    b = _bolting(0.0, r_pipe, r_pipe + wall)
    h = max(1.4 * wall, 1.25 * b['d_mm'])
    o = np.asarray(origin, float) + np.asarray(axis, float) * (length - h)
    add = [_cyl('add', o, axis, b['outer_r_mm'], h)]
    # Delikler: boru ekseni çevresinde
    ax = np.asarray(axis, float)
    u = np.array([1.0, 0.0, 0.0]) if abs(ax[0]) < 0.9 else np.array(
        [0.0, 1.0, 0.0])
    v = np.cross(ax, u)
    cut = []
    for i in range(b['count']):
        t = 2 * math.pi * (i + 0.5) / b['count']
        c = o + b['ring_r_mm'] * (u * math.cos(t) + v * math.sin(t))
        cut.append(_cyl('cut', c - ax * 1.0, ax, b['hole_mm'] / 2.0, h + 2.0))
    return add, cut, {'outer_diameter_mm': 2 * b['outer_r_mm'],
                      'bolt': b['size'], 'holes': b['count'],
                      'bore_mm': 2 * r_pipe, 'thickness_mm': h}


def _rim(x, L, rm, y0, y1):
    """Kanat kökü/ucu konisi, iki yana ``RIM_MARGIN_MM`` UZATILMIŞ: köşe tam
    kanat kenarına gelirse teğet değme olur ve birleşim kurulamaz."""
    e = (y1 - y0) / L * RIM_MARGIN_MM
    return [[x - RIM_MARGIN_MM, rm + y0 - e],
            [x + L + RIM_MARGIN_MM, rm + y1 + e]]


def _labyrinth(x0, x1, r_in, r_out, clearance):
    """Dişli burç profili (dönen): dış yüzde testere dişleri. Diş adımı çapsal
    boşluğun 10 katıdır [SP-8121 §3.3.5.1.1]; ``clearance`` radyaldir."""
    p = LABYRINTH_PITCH_PER_CLEARANCE * 2.0 * clearance
    n = max(2, int(round((x1 - x0) / p)))
    p = (x1 - x0) / n
    dip = max(r_out - p, r_in + _a('labyrinth_depth') * (r_out - r_in))
    pts = [[x0, r_in], [x0, r_out]]
    for i in range(n):
        xa = x0 + i * p
        pts += [[xa + 0.25 * p, r_out], [xa + 0.45 * p, dip],
                [xa + 0.80 * p, dip]]
        if i < n - 1:
            pts.append([xa + p, r_out])
    return pts + [[x1, r_out], [x1, r_in]]


def labyrinth_leakage(*, diameter_mm: float, clearance_mm: float,
                      pressure_drop_Pa: float, density_kg_m3: float,
                      flow_m3_s: float) -> Dict:
    """Sıvı labirent sızıntısı: Q = φ·A·√(2Δp/ρ) [SP-8121 Şekil 43].

    φ su deneyindendir (labirent çapı 9,0 in, boşluk 0,019 in); burada iki uç
    verilir. Diş sayısının etkisi AYRI sayılmaz, buharlaşma yok sayılır.
    """
    A = math.pi * require_positive(diameter_mm, 'diameter_mm') * \
        require_positive(clearance_mm, 'clearance_mm') * 1e-6
    v = math.sqrt(2.0 * require_positive(pressure_drop_Pa,
                                         'pressure_drop_Pa')
                  / require_positive(density_kg_m3, 'density_kg_m3'))
    q = require_positive(flow_m3_s, 'flow_m3_s')
    lo, hi = (k * A * v for k in LABYRINTH_FLOW_COEFFICIENT)
    return {'status': 'ok', 'clearance_area_m2': A,
            'flow_coefficient': list(LABYRINTH_FLOW_COEFFICIENT),
            'pressure_drop_Pa': pressure_drop_Pa,
            'leakage_m3_s': [lo, hi],
            'leakage_kg_s': [lo * density_kg_m3, hi * density_kg_m3],
            'fraction_of_pump_flow': [lo / q, hi / q],
            '_basis': (
                'straight labyrinth flow coefficient 0.36-0.52 from water '
                'tests (NASA SP-8121 (1978) Fig. 43, 9.0 in diameter, 0.019 '
                'in clearance); full discharge pressure across the pump-side '
                'pack, no flashing: an upper estimate')}


def _offset_curve(pts, dist):
    """(x, r) eğrisinin normal ötelemesi (sol normal: +r'den −x'e)."""
    p = np.asarray(pts, float)
    d = np.gradient(p, axis=0)
    d /= np.hypot(d[:, 0], d[:, 1])[:, None]
    return p + dist * np.stack([-d[:, 1], d[:, 0]], -1)


# ===========================================================================
# Birim
# ===========================================================================
#: Kanat kökünün göbeğe gömülme payı: göbek etinin (gözde) ve arka duvarın
#: küçüğüne oran; denenme sırası. Ölçüm (OCC, 23–24 Ara 2026): 0,6 mm ile
#: sınırlı kökle LOX çarkı altı konumun üçünde BOŞ katı verdi; 0,5 payla uzay
#: motorunun yakıt çarkı 20 parçaya bölündü, 0,8 ve 0,95 payla tek katı oldu.
ROOT_DEPTH_FRACTIONS = (0.8, 0.95, 0.5)


def _stage(U, i, pump, x_eye, r_seat, tw, gap, opts):
    """Çark ``i`` (0 tabanlı) ve çevresinin ortak ölçüleri; çarkı ekler."""
    imp = pump['impeller']
    d2 = imp['exit']['diameter_m'] * MM
    r2 = d2 / 2.0
    b2 = imp['exit']['width_m'] * MM
    wall = IMPELLER_WALL_PER_DIAMETER * d2
    H, S = bg._impeller_contours(imp)
    t = np.linspace(0, 1, 33)
    hub = bg._bezier(H, t)[:, ::-1] + [x_eye, 0.0]     # (x, r)
    shr = bg._bezier(S, t)[:, ::-1] + [x_eye, 0.0]
    zs, zh = S[-1, 1], H[-1, 1]
    re = S[0, 0]
    ov = 0.6
    dis = _offset_curve(shr, wall)
    x_land = x_eye + 0.40 * zs
    r_land = float(np.interp(x_land, dis[:, 0], dis[:, 1])) + 1e-3
    dis = dis[dis[:, 0] > x_land]
    rh = H[0, 0]
    if r_seat >= rh - 0.4:
        raise TurbopumpLayoutError(
            'shaft_does_not_fit',
            f'the shaft seat radius {r_seat:.2f} mm leaves less than 0.4 mm '
            f'of hub at the impeller eye ({rh:.2f} mm)')
    # Kök göbeğe derin girer (``ROOT_DEPTH_FRACTIONS``). Kök göbeğin İÇİNDE
    # kaldığı için derinlik parçanın biçimini değiştirmez; yalnız boolean'ın
    # kurulabilirliğini etkiler. İlk derinlikte kurulamayan çark ötekilerle
    # denenir (``geometry.root_alternates``).
    uc = min(0.5 * wall, 0.6) / (re - rh)
    adlar, yedek = [], []
    for n, pay in enumerate(ROOT_DEPTH_FRACTIONS):
        kok = pay * min(rh - r_seat, wall) / (re - rh)
        kan = bg.impeller_blades(imp, x_eye_mm=x_eye, span_overlap=(kok, uc),
                                 splitter=opts.get('splitter', False))
        esle = {}
        for k in kan:
            ad = f'impeller_{i + 1}_{k["name"]}'
            if n:
                esle[ad] = f'{ad}_root_{n}'
            else:
                adlar.append(ad)
                derinlik = kok
            U.sets[esle.get(ad, ad)] = k
        if n:
            yedek.append(esle)
    x_back = x_eye + zh + wall
    steps = [
        _rev('add', [[x_eye, r_seat], [x_eye, rh],
                     {'spline': hub.tolist()}, [x_eye + zh, r2 + ov],
                     [x_back, r2 + ov], [x_back, r_seat]]),
        _rev('add', [{'spline': shr.tolist()}, [x_eye + zs, r2 + ov],
                     [x_eye + zs - wall, r2 + ov],
                     {'spline': dis[::-1].tolist()},
                     [x_land, r_land], [x_eye, r_land], [x_eye, re]])]
    steps += [{'op': 'add', 'shape': 'surface_set', 'set': a} for a in adlar]
    steps.append(_rect('cut', x_eye - 1.0, x_back + 1.0, r2, r2 + 40 * ov))
    U.add(f'impeller_{i + 1}', 'impeller', U.mat['impeller'], steps, True,
          dims={'outer_diameter_mm': d2, 'exit_width_mm': b2,
                'blade_count': imp['blade']['count_used'],
                'splitter_count': (imp['blade']['count_used']
                                   if len(kan) > 1 else 0),
                'blade_thickness_mm': kan[0]['thickness_mm'],
                'wall_mm': wall}, explode=2.0 + i, group='rotor')
    # Aynı çark bir kez kurulur: sonraki kademeler ötelenir, mil deliği büyür
    U.parts[-1]['geometry']['repeat_key'] = {
        'group': 'impeller', 'x_mm': x_eye, 'bore_r_mm': r_seat,
        'length_mm': x_back - x_eye, 'root_overlap': derinlik}
    U.parts[-1]['geometry']['root_alternates'] = yedek
    vol = pump['volute']
    r3 = vol['tongue_radius_m'] * MM
    b3 = vol['inlet_width_m'] * MM
    x_v = x_eye + zs + 0.5 * b2
    c_w = WEAR_RING_CLEARANCE_PER_D2 * d2
    r_wo = r_land + c_w + 2.0
    # Aşınma halkası (duran)
    U.add(f'wear_ring_{i + 1}', 'seal', U.mat['wear_ring'],
          [_rect('add', x_eye, x_land, r_land + c_w, r_wo)], False,
          dims={'radial_clearance_mm': c_w, 'land_diameter_mm': 2 * r_land},
          explode=1.6 + i, group='seals')
    U.clear[f'wear_ring_{i + 1}'] = c_w
    if c_w < WEAR_RING_CLEARANCE_PUBLISHED_MIN_MM and i == 0:
        U.warnings.append({
            'code': 'warn.turbocad.wear_ring_clearance', 'severity':
            'warning', 'params': {
                'clearance_um': round(1e3 * c_w), 'published_min_um':
                round(1e3 * WEAR_RING_CLEARANCE_PUBLISHED_MIN_MM)},
            'fallback': 'the wear ring clearance rule (0.0005 x D2, NASA '
            'SP-8109) gives less than on the smallest flown impeller of that '
            'monograph; the ring may not be makeable at this size and the '
            'leakage will be larger than assumed'})
    # Örtü cebi: örtü dışı + yan boşluk
    cep = _offset_curve(dis, gap)
    cep = cep[cep[:, 1] > r_wo + 0.05]
    g_r = min(0.6 * (r3 - r2), gap)
    return {'x_eye': x_eye, 'x_back': x_back, 'x_v': x_v, 'r2': r2, 'r3': r3,
            'b3': b3, 'b2': b2, 're': re, 'rh': rh, 'x_land': x_land,
            'r_land': r_land, 'r_wo': r_wo, 'pocket': cep, 'g_r': g_r,
            'x_sf': x_v - 0.5 * b3, 'x_sr': x_v + 0.5 * b3, 'wall': wall,
            'x_rim': x_eye + zs - wall, 'a_end': vol['sections'][-1][
                'section_radius_m'] * MM}


def turbopump_unit(pump: Dict, *, unit: str, prefix: str, shaft: Dict,
                   materials: Dict, discharge_pressure_Pa: float,
                   inlet_pressure_Pa: float, turbine: Optional[Dict] = None,
                   turbine_gas: Optional[Dict] = None,
                   rotor: Optional[Dict] = None,
                   splitter: bool = False,
                   bearing_outer: Optional[Dict] = None,
                   shaft_extension_mm: float = 0.0) -> Dict:
    """Tek milin bütün parçaları.

    ``pump``: ``design_pump`` çıktısı. ``shaft``: ``{'bearing_bore_m',
    'pump_seat_diameter_m'}`` (``shaft_diameter`` / ``design_turbopump_rotor``).
    ``turbine`` verilmezse mil dişli ucunda biter (dişli çizilmez).
    ``turbine_gas``: ``{'cp_J_kgK', 'gamma', 'molecular_weight',
    'total_temperature_K', 'total_pressure_Pa', 'mass_flow_kg_s',
    'exit_pressure_Pa'}``. ``rotor``: ``design_turbopump_rotor`` çıktısı; varsa
    türbin diskinin yeri onun yerleşiminden alınır. ``materials``: rol ->
    ``(ad, kayıt)``. ``bearing_outer``: tabloda olmayan yatak için
    ``{'outer_diameter_mm', 'width_mm', 'source'}``. ``shaft_extension_mm``:
    iki yatak arasına eklenen boy; orta gövdenin iki flanşı sığmıyorsa eksik
    kadar KENDİLİĞİNDEN eklenir ve uyarı yazılır.
    """
    args = dict(locals())
    pump_ = args.pop('pump')
    if (pump or {}).get('status') != 'designed':
        raise TurbopumpLayoutError(
            'pump_not_designed', 'the pump design holds no geometry '
            f"(status {(pump or {}).get('status')!r})")
    p_d = require_positive(discharge_pressure_Pa, 'discharge_pressure_Pa')
    p_i = require_positive(inlet_pressure_Pa, 'inlet_pressure_Pa')
    need = ('impeller', 'shaft', 'pump_housing', 'center_housing', 'bearing',
            'wear_ring', 'bolt') + (('disc', 'turbine_housing')
                                    if turbine else ())
    eksik = [k for k in need if k not in materials]
    if eksik:
        raise TurbopumpLayoutError('material_missing',
                                   f'materials are missing: {eksik}')
    mrec = {k: v[1] for k, v in materials.items()}
    U = _Unit(unit, prefix, {k: v[0] for k, v in materials.items()})
    ind, imp = pump['inducer'], pump['impeller']
    db = shaft['bearing_bore_m'] * MM
    ds = min(shaft['pump_seat_diameter_m'] * MM, db)
    rb, rs = db / 2.0, ds / 2.0
    if bearing_outer:
        D_b, W_b = bearing_outer['outer_diameter_mm'], bearing_outer['width_mm']
        yatak_kaynak = bearing_outer['source']
    elif round(db) in BEARING_61900 and abs(db - round(db)) < 1e-9:
        D_b, W_b = BEARING_61900[round(db)]
        yatak_kaynak = ('61900 series, distributor table (Emerson Bearing; '
                        'SKF for 40 mm); ISO 15 text not available - primary '
                        'source not verified')
    else:
        raise TurbopumpLayoutError(
            'bearing_envelope_unknown',
            f'no outside diameter is tabulated for a {db:.0f} mm bore; pass '
            'bearing_outer with its source')
    Rb = D_b / 2.0
    stages = int(pump['stage_count'])
    d2 = imp['exit']['diameter_m'] * MM
    gap = max(SIDE_GAP_MIN_M * MM, _a('side_gap_per_d2') * d2)
    a_end = pump['volute']['sections'][-1]['section_radius_m'] * MM
    tw = wall_thickness_mm(p_d, max(a_end, Rb), mrec['pump_housing'])
    web = max(_a('casting_wall_min_mm'), _a('web_per_bore') * db)
    r_om = 0.5 * (rb + Rb) + 0.32 * 0.5 * (D_b - db)    # omuz iç yarıçapı
    c_lab = 0.5 * LABYRINTH_DIAMETRAL_CLEARANCE_MIN_MM
    # Perde deliği keçe değildir: iki boşluk kuralının büyüğü
    c_web = max(c_lab, WEAR_RING_CLEARANCE_PER_D2 * d2)
    U.clear.update(side_gap=gap)

    # ---- Rotor önü ------------------------------------------------------
    if ind is None:
        raise TurbopumpLayoutError(
            'inducerless_pump_not_drawn', 'the pump has no inducer; the '
            'inducerless inlet is not drawn')
    r_t = ind['inlet']['tip_diameter_m'] / 2.0 * MM
    r_h = ind['inlet']['hub_diameter_m'] / 2.0 * MM
    L_i = ind['axial_length_m'] * MM
    if rs + 0.4 > r_h:
        raise TurbopumpLayoutError(
            'shaft_does_not_fit', f'the shaft seat radius {rs:.2f} mm leaves '
            f'less than 0.4 mm of hub in the inducer ({r_h:.2f} mm)')
    kan = bg.inducer_blades(ind, thickness_m=imp['blade']['thickness_m'],
                            root_overlap_mm=min(0.5 * (r_h - rs), 0.6))[0]
    U.sets['inducer_blades'] = kan
    x_h0 = -kan['hub_extension_mm']
    U.add('inducer', 'inducer', U.mat['impeller'], [
        _rect('add', x_h0, L_i, rs, r_h),
        {'op': 'add', 'shape': 'surface_set', 'set': 'inducer_blades'},
        # Kanadın göbek içindeki kök payı göbek boyunda biter (0,08 mm uzuyor,
        # çarka ve buruna giriyordu)
        _rect('cut', x_h0 - 1.0, x_h0, 0.0, r_h),
        _rect('cut', L_i, L_i + 1.0, 0.0, r_h)], True,
        dims={'tip_diameter_mm': 2 * r_t, 'hub_diameter_mm': 2 * r_h,
              'blade_count': kan['count'], 'lead_mm': kan['lead_mm'],
              'thickness_mm': kan['thickness_mm']}, explode=1.0,
        group='rotor')
    ln = _a('spinner_per_hub') * r_h
    fi = np.linspace(0.0, math.pi / 2, 21)
    burun = np.stack([x_h0 - ln * np.cos(fi), r_h * np.sin(fi)], -1)
    l_sp = shaft_in_spinner_m(r_h / MM, rs / MM) * MM
    x_sf = x_h0 - l_sp
    U.add('spinner', 'spinner', U.mat['shaft'], [
        _rev('add', [{'spline': burun.tolist()}, [x_h0, 0.0]]),
        _cyl('cut', (x_sf, 0, 0), (1, 0, 0), rs, l_sp + 1.0)], True,
        dims={'length_mm': ln}, explode=0.0, group='rotor')
    x_nose = x_h0 - ln

    # ---- Kademeler ------------------------------------------------------
    opts = {'splitter': splitter}
    st1 = _stage(U, 0, pump, L_i, rs, tw, gap, opts)
    joints = []

    def front_housing(st, i, x_front, r_bore, suction):
        """Çarkın önündeki gövde: emme borusu + aşınma halkası yuvası + kapak."""
        b = _bolting(p_d, st['r3'], max(st['r3'] + tw, r_bore + tw))
        eng = b['engagement_mm']
        x_j = min(st['x_v'] - st['a_end'] - 2.0 - eng, st['x_sf'] - 2.0)
        hf = max(1.25 * b['d_mm'], tw)
        r_t1 = r_bore + tw
        ax = [[x_front, r_bore]]
        x_step = st['x_eye'] - gap
        ic = [[x_step, r_bore], [x_step, st['r_wo']],
              [st['x_land'], st['r_wo']]] + st['pocket'].tolist()
        x_c = st['x_rim'] - gap
        rk = st['r2'] + st['g_r']
        ic = [p for p in ic if p[1] <= rk]
        ic += [[x_c, rk]]
        x_n = max(st['x_sf'], x_c)
        ic += ([[x_n, rk]] if x_n > x_c + 1e-9 else [])
        ic += [[x_n, st['r3']]]
        # Aşınma halkası ve örtü cebi borudan geniştir: flanş gerisindeki et
        # orada da en az tw kalır (yoksa halka gövdenin dışından görünür).
        r_b = tw + max([st['r_wo']] + [q[1] for q in ic
                                       if q[0] <= x_j - hf + 1e-9])
        r_b = min(max(r_b, r_t1), b['ring_r_mm'] - 0.5 * b['s_mm'] - 1.0)
        x_b = x_step - tw
        dis = [[x_j, st['r3']], [x_j, b['outer_r_mm']],
               [x_j - hf, b['outer_r_mm']]]
        if x_b < x_j - hf - 1e-6 and r_b > r_t1 + 1e-6:
            dis += [[x_j - hf, r_b], [x_b, r_b],
                    [x_b - (r_b - r_t1), r_t1]]
        else:
            dis += [[x_j - hf, r_t1]]
        steps, kes = [], []
        if suction == 'axial':
            bf = _bolting(p_i, r_bore, r_t1)
            hff = max(1.25 * bf['d_mm'], tw)
            on = [[x_front + hff, r_t1], [x_front + hff, bf['outer_r_mm']],
                  [x_front, bf['outer_r_mm']]]
            kes.append(_holes(x_front - 1, x_front + hff + 1, bf['ring_r_mm'],
                              bf['hole_mm'], bf['count']))
        else:
            on = [[x_front, r_t1]]
        if x_j - hf < x_front + (hff + 1.0 if suction == 'axial' else 0.0):
            raise TurbopumpLayoutError(
                'front_housing_too_short', 'the inlet housing has no room '
                'between its two flanges')
        steps.append(_rev('add', ax + ic + dis + on))
        kes.append(_holes(x_j - hf - 1, x_j + 1, b['ring_r_mm'],
                          b['hole_mm'], b['count']))
        return b, x_j, hf, steps, kes

    def volute_housing(st, i, b, x_j, seat, r_next=0.0):
        """Salyangoz gövdesi; ``seat``: bu gövdede yatak yuvası var mı."""
        eng = b['engagement_mm']
        x_w = max(st['x_sr'], st['x_back'] + gap)
        x_wb = x_w + web
        a_e = st['a_end']
        L_d = 1.15 * (st['r3'] + 2 * a_e + tw)
        # Sonraki kademenin emme borusu varsa cıvatalar onun DIŞINDADIR
        bb = _bolting(p_d, Rb, max(Rb + tw, r_next))

        def yayici(boy):
            return design_conical_diffuser(
                inlet_diameter_m=2 * a_e / MM,
                flow_m3_s=pump['volute']['throat_area_m2']
                * pump['volute']['throat_velocity_m_s'], length_m=boy / MM,
                included_angle_deg=DIFFUSER_INCLUDED_ANGLE_DEFAULT_DEG)
        dif = yayici(L_d)
        # Çıkış ağzının flanşı gövdenin iki birleşim flanşının üstünde
        # başlar; altında kalınca komşu gövdenin flanşına giriyordu (24 Ara:
        # küçük yakıt pompasında 0,21 mm³).
        for _ in range(3):
            kal = _port_flange((0, 0, 0), (0, 0, 1), dif['outlet_diameter_m']
                               / 2.0 * MM, tw, L_d)[2]['thickness_mm']
            en_az = max(b['outer_r_mm'], bb['outer_r_mm']) + 0.5 + kal
            if L_d >= en_az:
                break
            L_d = en_az
            dif = yayici(L_d)
        s = volute_surfaces(pump['volute'], x_center_mm=st['x_v'],
                            wall_mm=tw, duct_length_mm=L_d,
                            included_angle_deg=dif['included_angle_deg'])
        vs = {k: f'volute_{i + 1}_{k}' for k in (
            'fluid_spiral', 'fluid_duct', 'outer_spiral', 'outer_duct')}
        for k, ad in vs.items():
            U.sets[ad] = s[k]
        r_out = dif['outlet_diameter_m'] / 2.0 * MM
        o = (st['x_v'], s['end_center_mm'], 0.0)
        fa, fc, fk = _port_flange(o, (0, 0, 1), r_out, tw, L_d)
        steps = [
            # ön flanş ve dil halkası
            _rect('add', x_j, x_j + eng + 1.2, st['r3'], b['outer_r_mm']),
            _rect('add', x_j, x_wb, st['r3'], st['r3'] + tw),
            {'op': 'add', 'shape': 'surface_set', 'set': vs['outer_spiral']},
            {'op': 'add', 'shape': 'surface_set', 'set': vs['outer_duct']}]
        steps += fa
        rk = st['r2'] + st['g_r']
        r_sh = rb + c_web
        # arka perde
        steps.append(_rev('add', [[x_w, r_sh], [x_w, rk], [st['x_sr'], rk],
                                  [st['x_sr'], st['r3'] + 0.5 * tw],
                                  [x_wb, st['r3'] + 0.5 * tw], [x_wb, r_sh]]))
        if seat:
            x_e = x_wb + W_b + 1.5
        else:
            x_e = x_wb + 1.0
        x_e = max(x_e, st['x_v'] + st['a_end'] + tw + 1.0)
        h2 = bb['engagement_mm'] + 2.0
        x_e = max(x_e, x_w + h2 + 1.5)      # kör delik çark boşluğuna çıkmaz
        steps.append(_rect('add', x_w, x_e, Rb, Rb + tw))
        steps.append(_rect('add', x_e - h2, x_e, Rb, bb['outer_r_mm']))
        cuts = [{'op': 'cut', 'shape': 'group', 'items': [
                    {'op': 'add', 'shape': 'surface_set',
                     'set': vs['fluid_spiral']},
                    {'op': 'add', 'shape': 'surface_set',
                     'set': vs['fluid_duct']},
                    _rect('add', st['x_sf'], st['x_sr'], rk - 0.3,
                          st['r3'] + 1e-2 * tw)]},
                # Çıkış borusunun et payı dil bölgesinde içeri taşar (iç duvarı
                # y = r3 - tw düz çizgisidir): giriş gövdesinin geçtiği yuva ve
                # çark boşluğu ONDAN SONRA boşaltılır. Bu kesim yokken OCC
                # ortak hacmi çarkla 11,5 mm³, giriş gövdesiyle 15,5 mm³ idi
                # (22 Ara 2026); meridyen zarfı düz boruyu göremez.
                _rect('cut', x_j - 1.0, st['x_sf'], 0.0, st['r3']),
                _rect('cut', st['x_sf'], x_w, 0.0, rk),
                _rect('cut', x_wb, x_e + 1.0, r_sh - 1.0, Rb),
                # iç bilezik ve bilya perdeye değmez: yalnız dış bilezik oturur
                _rect('cut', x_wb - 0.5, x_wb + 0.5, r_sh - 1.0, r_om)]
        cuts += fc
        cuts.append(_holes(x_j - 1, x_j + eng + 1.0, b['ring_r_mm'],
                           b['d_mm'], b['count']))
        cuts.append(_holes(x_e - bb['engagement_mm'] - 1.0, x_e + 1.0,
                           bb['ring_r_mm'], bb['d_mm'], bb['count'],
                           _joint_phase(bb['count'])))
        U.add(f'volute_housing_{i + 1}', 'pump_housing',
              U.mat['pump_housing'], steps + cuts, False,
              dims={'wall_mm': tw, 'tongue_diameter_mm': 2 * st['r3'],
                    'throat_diameter_mm': 2 * s['end_radius_mm'],
                    'outer_diameter_mm': 2 * (s['end_center_mm']
                                              + s['end_radius_mm'] + tw),
                    'discharge': dict(fk, included_angle_deg=dif[
                        'included_angle_deg'], length_mm=L_d),
                    'slot_width_mm': st['b3']},
              explode=3.0 + 2 * i, group='pump')
        U.clear[f'web_bore_{i + 1}'] = c_web
        U.sets[f'volute_{i + 1}_sections'] = s['sections']
        return x_wb, x_e, bb, dif

    c_t = INDUCER_TIP_CLEARANCE_MM
    U.clear['inducer_tip'] = c_t
    x_f0 = x_nose - _a('inlet_straight_per_tip') * 2 * r_t
    b1, x_j1, hf1, ek, kes = front_housing(st1, 0, x_f0, r_t + c_t, 'axial')
    U.add('inlet_housing', 'inlet_housing', U.mat['pump_housing'], ek + kes,
          False, dims={'bore_mm': 2 * (r_t + c_t), 'wall_mm': tw},
          explode=0.2, group='pump')
    U.add_bolts('bolts_inlet', b1, x_j1 - hf1, '+x', _bolt_length(
        b1['size'], hf1 + 0.8 * b1['engagement_mm']), -0.6, 0.0)
    r_suc = 1.12 * st1['re']            # ara emme odasının iç yarıçapı
    x_wb, x_e, bb, dif = volute_housing(
        st1, 0, b1, x_j1, True, r_suc + tw if stages > 1 else 0.0)

    def bearing(ad, x0, explode):
        H = 0.5 * (D_b - db)
        rp = 0.5 * (rb + Rb)
        dk = _a('ball_per_section') * H
        ri, ro = rp - 0.28 * H, rp + 0.28 * H
        xm = x0 + 0.5 * W_b
        oluk = {'op': 'cut', 'shape': 'torus', 'x_mm': xm, 'ring_r_mm': rp,
                'section_r_mm': 0.52 * dk}
        n = int(2 * math.pi * rp / (BALL_PITCH_PER_DIAMETER * dk))
        d = {'series': '61900', 'bore_mm': db, 'outer_diameter_mm': D_b,
             'width_mm': W_b, 'balls': n, 'ball_mm': dk,
             'source': yatak_kaynak}
        U.add(f'{ad}_inner_race', 'bearing', U.mat['bearing'],
              [_rect('add', x0, x0 + W_b, rb, ri), oluk], True, dims=d,
              explode=explode, group='bearings')
        U.add(f'{ad}_balls', 'bearing', U.mat['bearing'],
              [{'op': 'add', 'shape': 'balls', 'x_mm': xm, 'ring_r_mm': rp,
                'd_mm': dk, 'count': n}], True, dims=d, explode=explode,
              group='bearings')
        # Kafes: bilya cepli tek parça halka (bilezik kılavuzluğu çizilmez)
        cep_r = 0.53 * dk
        U.add(f'{ad}_cage', 'cage', U.mat['wear_ring'], [
            _rect('add', xm - 0.40 * W_b, xm + 0.40 * W_b, rp - 0.13 * H,
                  rp + 0.13 * H),
            {'op': 'cut', 'shape': 'balls', 'x_mm': xm, 'ring_r_mm': rp,
             'd_mm': 2 * cep_r, 'count': n}], True, dims=d, explode=explode,
            group='bearings')
        U.add(f'{ad}_outer_race', 'bearing', U.mat['bearing'],
              [_rect('add', x0, x0 + W_b, ro, Rb), dict(oluk)], False, dims=d,
              explode=explode, group='bearings')
    bearing('bearing_1', x_wb, 4.0)
    x_b1 = x_wb
    prev_joint = (bb, x_e)
    x_cur = x_e
    # ---- İkinci ve sonraki kademeler -------------------------------------
    stage_dims = [st1]
    for i in range(1, stages):
        A_e = math.pi * (st1['re'] ** 2 - st1['rh'] ** 2)
        a_p = math.sqrt(A_e / math.pi)
        r_bore = r_suc
        x_p0 = x_cur + web
        bp, xp = prev_joint
        hp = max(1.25 * bp['d_mm'], tw)
        # Boru, ön flanşın cıvata başlarını geçince başlar
        x_pt = max(x_p0 + 1.0 + a_p, xp + hp + bp['k_mm'] + 1.5 + a_p + tw)
        x_eye = x_pt + a_p + tw + 1.5 + 0.15 * st1['re']
        st = _stage(U, i, pump, x_eye, rb, tw, gap, opts)
        stage_dims.append(st)
        b, x_j, hf, ek, kes = front_housing(st, i, x_p0, r_bore, 'radial')
        # Ön perde + önceki gövdeye flanş
        r_sh = rb + c_web
        ek.append(_rect('add', xp, x_p0, r_sh, r_bore + tw))
        ek.append(_rect('add', xp, xp + hp, r_bore + 0.5 * tw,
                        bp['outer_r_mm']))
        L_p = max(b['outer_r_mm'], st['r3'] + 2 * st['a_end']) * 1.15
        # Boru göbekten geçmesin: mil çevresinden dışarıda başlar
        ek.append(_cyl('add', (x_pt, 0, 0), (0, 0, 1), a_p + tw, L_p))
        fa, fc, fk = _port_flange((x_pt, 0, 0), (0, 0, 1), a_p, tw, L_p)
        ek += fa
        kes = [_rect('cut', xp - 1.0, x_eye - gap, 0.0, r_sh),
               _rect('cut', x_p0, x_eye - gap, 0.0, r_bore),
               _cyl('cut', (x_pt, 0, 0), (0, 0, 1), a_p, L_p + 1.0)] + kes
        kes += fc
        kes.append(_holes(xp - 1, xp + hp + 1, bp['ring_r_mm'],
                          bp['hole_mm'], bp['count'],
                          _joint_phase(bp['count'])))
        U.add(f'stage_{i + 1}_inlet_housing', 'inlet_housing',
              U.mat['pump_housing'], ek + kes, False,
              dims={'port': fk, 'bore_mm': 2 * r_bore},
              explode=4.6 + 2 * i, group='pump')
        U.add_bolts(f'bolts_stage_{i + 1}_front', bp, xp + hp, '-x',
                    _bolt_length(bp['size'], hp + 0.8 * bp['engagement_mm']),
                    5.0 + 2 * i, _joint_phase(bp['count']))
        U.add_bolts(f'bolts_stage_{i + 1}_volute', b, x_j - hf, '+x',
                    _bolt_length(b['size'], hf + 0.8 * b['engagement_mm']),
                    4.2 + 2 * i, 0.0)
        x_wb, x_cur, bb, dif = volute_housing(
            st, i, b, x_j, False, r_suc + tw if i < stages - 1 else 0.0)
        prev_joint = (bb, x_cur)
        U.not_modelled.append({
            'id': f'crossover_{i}_{i + 1}', 'reason_code': 'not_designed',
            'reason': f'the external crossover duct from stage {i} to stage '
            f'{i + 1} is not designed; both ports end in flanges'})
        U.warnings.append({
            'code': 'warn.turbocad.interstage_length', 'severity': 'info',
            'params': {'added_mm': x_eye - (x_p0 - web)},
            'fallback': 'the interstage suction chamber lengthens the shaft '
            'beyond the rotor layout'})
    last = stage_dims[-1]
    x_seal0 = x_cur if stages > 1 else x_b1 + W_b

    # ---- Türbin yeri -----------------------------------------------------
    rows = turbine['rows'] if turbine else []
    # rotor_design ile aynı: iki paket × 1,0 d, %80'i dolu
    seal_len = 2.0 * SEAL_PACK_LENGTH_PER_SHAFT_DIAMETER * db
    g_t = max(TURBINE_GAP_MIN_M * MM, TURBINE_GAP_PER_BORE * db)
    r_gov = Rb + wall_thickness_mm(p_d, Rb, mrec['center_housing'])
    halka_arkada = False
    if turbine:
        nz = bg.nozzle_passages(turbine, 1, x_exit_mm=0.0)
        if nz['radii_mm'][0] < r_gov + NOZZLE_RING_ROOT_MIN_MM:
            # Küçük ortalama çaplı türbin: gaz geçidinin kökü orta gövdenin
            # dış yüzünün içinde kalır. Halka gövdenin çevresine değil
            # arkasına konur; disk halkanın boyu kadar geriye gider.
            g_t = max(g_t, nz['axial_length_mm']
                      * (1.0 + ROW_GAP_PER_CHORD) + 0.5)
            halka_arkada = True
    notes = {}
    x_disc = None
    if rotor is not None and turbine:
        par = {p['name']: p for p in rotor['layout']['parts']}
        x_disc = (par['turbine_disc_1']['start_m']
                  - rotor['layout'].get('datum_m', 0.0)) * MM
        x_b2 = x_disc - g_t - web - W_b
        kalan = x_b2 - x_seal0
        if stages > 1 or kalan < 0.8 * db or shaft_extension_mm > 0.0:
            # rotor_design kademeler arası emme odasını saymaz
            x_b2 = x_seal0 + SEAL_PACK_FILL * seal_len + shaft_extension_mm
            x_disc = x_b2 + W_b + web + g_t
            notes['rotor_layout_length_kept'] = False
        else:
            notes['rotor_layout_length_kept'] = True
    else:
        x_b2 = x_seal0 + SEAL_PACK_FILL * seal_len + shaft_extension_mm
        x_disc = x_b2 + W_b + web + g_t if turbine else None
    x_b2e = x_b2 + W_b
    bearing('bearing_2', x_b2, 7.0)

    # ---- Mil keçeleri ----------------------------------------------------
    r_lab = rb + max(1.6, 0.10 * db)
    U.clear['shaft_seal'] = c_lab
    akis = pump.get('fluid')
    if akis:
        sizinti = labyrinth_leakage(
            diameter_mm=2 * r_lab, clearance_mm=c_lab,
            pressure_drop_Pa=max(p_d - P_SEA_LEVEL_PA, 1.0),
            density_kg_m3=akis['density_kg_m3'],
            flow_m3_s=akis['flow_m3_s'])
        U.warnings.append({
            'code': 'warn.turbocad.shaft_seal_leakage', 'severity': 'info',
            'params': {'clearance_um': round(1e3 * c_lab),
                       'percent_max': round(
                           100 * sizinti['fraction_of_pump_flow'][1], 1)},
            'fallback': 'the shaft seal clearance is the smallest that NASA '
            'SP-8121 gives data for; the leakage estimate is not part of the '
            'pump flow balance'})
    else:
        sizinti = {'status': 'not_evaluated', 'reason':
                   'the pump design carries no fluid density and flow'}
    bos = 0.8
    x_s0 = max(x_seal0 + bos, x_e + bos) if stages == 1 else x_seal0 + bos
    x_s1 = x_b2 - bos
    mid = 0.5 * (x_s0 + x_s1)
    dren = min(3.0, 0.12 * (x_s1 - x_s0))
    paketler = [(x_s0, mid - dren), (mid + dren, x_s1)]
    # Tek burç: iki dişli bölge arası düz
    U.add('labyrinth_sleeve', 'seal', U.mat['shaft'],
          [_rev('add', _labyrinth(*paketler[0], rb, r_lab, c_lab)[:-1]
                + [[paketler[0][1], 0.6 * r_lab + 0.4 * rb],
                   [paketler[1][0], 0.6 * r_lab + 0.4 * rb]]
                + _labyrinth(*paketler[1], rb, r_lab, c_lab)[1:])], True,
          dims={'outer_diameter_mm': 2 * r_lab}, explode=5.4, group='seals')
    for k, (xa, xb) in enumerate(paketler, start=1):
        U.add(f'shaft_seal_{k}', 'seal', U.mat['wear_ring'], [
            _rect('add', xa, xb, r_lab + c_lab, Rb),
            _rect('cut', xa + 0.30 * (xb - xa), xb - 0.30 * (xb - xa),
                  0.62 * Rb + 0.38 * r_lab, Rb + 1.0)], False,
            dims={'radial_clearance_mm': c_lab}, explode=5.4 + 0.3 * k,
            group='seals')

    # ---- Orta gövde ------------------------------------------------------
    bp, xp = prev_joint
    hp = max(1.25 * bp['d_mm'], tw)
    t_c = wall_thickness_mm(p_d, Rb, mrec['center_housing'])
    r_sh = rb + c_web
    c_steps = [_rect('add', xp, xp + hp, Rb, bp['outer_r_mm'])]
    c_cuts = [_holes(xp - 1, xp + hp + 1, bp['ring_r_mm'], bp['hole_mm'],
                     bp['count'], _joint_phase(bp['count']))]
    dims_c = {'wall_mm': t_c}
    if turbine:
        g = turbine_gas or {}
        for k in ('cp_J_kgK', 'gamma', 'molecular_weight',
                  'total_temperature_K', 'total_pressure_Pa',
                  'mass_flow_kg_s', 'exit_pressure_Pa'):
            require_positive(g.get(k), f'turbine_gas.{k}')
        Rg = R_UNIVERSAL / g['molecular_weight']      # J/(kmol·K)
        # Mach 0,275'te statik özellikler
        fac = 1 + 0.5 * (g['gamma'] - 1) * MANIFOLD_MACH ** 2
        T = g['total_temperature_K'] / fac
        p = g['total_pressure_Pa'] * fac ** (-g['gamma'] / (g['gamma'] - 1))
        V = MANIFOLD_MACH * math.sqrt(g['gamma'] * Rg * T)
        A = g['mass_flow_kg_s'] * MANIFOLD_FLOW_MARGIN / (p / (Rg * T) * V)
        a_t = math.sqrt(A / math.pi) * MM
        t_h = wall_thickness_mm(g['total_pressure_Pa'], a_t,
                                mrec['turbine_housing'])
        rim = _a('nozzle_ring_rim_mm')
        noz = bg.nozzle_passages(turbine, 1, x_exit_mm=0.0)
        r_ni, r_no = noz['radii_mm']
        L_n = noz['axial_length_mm']
        x_ne = x_disc - ROW_GAP_PER_CHORD * L_n
        x_ni = x_ne - L_n
        rm = noz['mean_radius_mm']
        r_ci = Rb + t_c                        # orta gövdenin dış yarıçapı
        r_tor = max(rm, r_ci + t_h + a_t)
        x_tor = x_ni - 1.0 - 0.75 * a_t
        bt = _bolting(g['total_pressure_Pa'], 0.5 * (r_ci + r_ni),
                      r_ci + 0.2)
        # Civata dairesi torusun iç yarısında kalırsa delik boşluğa çıkar:
        # flanş yüzü torusun tamamen önündedir.
        x_j3 = x_tor - a_t - 2.0 - bt['engagement_mm']
        h3 = max(1.25 * bt['d_mm'], t_c)
        c_steps += [_rect('add', xp, x_b2e + web, Rb, r_ci),
                    _rect('add', x_b2e, x_b2e + web, r_sh, r_ci),
                    _rect('add', x_j3 - h3, x_j3, Rb, bt['outer_r_mm'])]
        # Dren ağzı −Z'dedir: cıvatalar onun iki yanına düşsün (yarım adım)
        faz_t = 270.0 + 180.0 / bt['count']
        c_cuts.append(_holes(x_j3 - h3 - 1, x_j3 + 1, bt['ring_r_mm'],
                             bt['hole_mm'], bt['count'], faz_t))
        eksik_mm = xp + hp + max(bp['k_mm'], bt['k_mm']) + 1.0 - (x_j3 - h3)
        if eksik_mm > 1e-9:
            if shaft_extension_mm > 0.0:
                raise TurbopumpLayoutError(
                    'center_housing_too_short', 'the two flanges of the '
                    'centre housing overlap even on the extended shaft')
            args['shaft_extension_mm'] = eksik_mm + 0.5
            if rotor is not None and stages == 1:
                # aynı başlangıca eklenir: disk yeri + eksik
                args['shaft_extension_mm'] += max(
                    0.0, x_b2 - (x_seal0 + SEAL_PACK_FILL * seal_len))
            out = turbopump_unit(pump_, **args)
            out['warnings'].append({
                'code': 'warn.turbocad.shaft_extended', 'severity': 'info',
                'params': {'added_mm': args['shaft_extension_mm']},
                'fallback': 'the shaft was lengthened so that the turbine '
                'manifold clears the centre housing flange'})
            return out
        x_port = 0.5 * (xp + hp + x_j3 - h3)
    else:
        c_steps += [_rect('add', xp, x_b2e + web, Rb, Rb + t_c),
                    _rect('add', x_b2e, x_b2e + web, r_sh, Rb + t_c)]
        bg_ = _bolting(p_i, Rb, Rb + t_c)
        h3 = max(1.25 * bg_['d_mm'], t_c)
        c_steps.append(_rect('add', x_b2e + web - h3, x_b2e + web, Rb,
                             bg_['outer_r_mm']))
        c_cuts.append(_holes(x_b2e + web - h3 - 1, x_b2e + web + 1,
                             bg_['ring_r_mm'], bg_['hole_mm'], bg_['count']))
        x_port = 0.5 * (xp + hp + x_b2e + web - h3)
    c_cuts.append(_rect('cut', x_b2e - 0.5, x_b2e + 0.5, r_sh - 1.0, r_om))
    # Dren ağzı: iki keçe arasındaki odadan dışarı (−Z)
    r_dr = min(0.8 * dren, 2.2)
    x_dr = mid
    if turbine:         # göbek, manifold birleşme yüzünün önünde kalır
        x_dr = min(mid, x_j3 - r_dr - 2.0 - 0.3)
        if x_dr < mid - dren:
            r_dr = 0.0
            U.not_modelled.append({
                'id': 'seal_drain', 'reason_code': 'no_room',
                'reason': 'the seal drain port does not fit ahead of the '
                'turbine manifold'})
    if r_dr > 0.5:
        c_steps.append(_cyl('add', (x_dr, 0, -(Rb + 0.5 * t_c)), (0, 0, -1),
                            r_dr + 2.0, 0.5 * t_c + 9.0))
        c_cuts.append(_cyl('cut', (x_dr, 0, -(Rb - 1.0)), (0, 0, -1), r_dr,
                           t_c + 12.0))
        dims_c['drain_bore_mm'] = 2 * r_dr
    U.add('center_housing', 'center_housing', U.mat['center_housing'],
          c_steps + c_cuts, False, dims=dims_c, explode=6.2, group='pump')
    U.add_bolts('bolts_center', bp, xp + hp, '-x', _bolt_length(
        bp['size'], hp + 0.8 * bp['engagement_mm']), 6.6,
        _joint_phase(bp['count']))

    # ---- Türbin ----------------------------------------------------------
    x_end = x_b2e + web + 0.6 * db
    tur = {}
    if turbine:
        U.sets['nozzle_1'] = None
        noz = bg.nozzle_passages(turbine, 1, x_exit_mm=x_ne)
        for b in noz['blocks']:
            U.sets[b['name']] = dict(b, **_passage_pattern(noz))
        del U.sets['nozzle_1']
        r_a, r_b = r_ni - rim, r_no + rim
        if halka_arkada:        # milin ve keçenin dışında kalır
            r_a = max(r_a, r_lab + c_lab)
        elif r_a < r_ci + 0.5:
            r_a = r_ci + 0.5 * (r_ni - r_ci)
        tur.update(nozzle=noz)
        U.add('nozzle_ring', 'turbine_static', U.mat['disc'],
              [_rect('add', x_ni, x_ne, r_a, r_b)]
              + [{'op': 'cut', 'shape': 'surface_set', 'set': b['name']}
                 for b in noz['blocks']], False,
              dims={'passages': noz['count'],
                    'throat_width_mm': noz['throat_width_mm'],
                    'height_mm': noz['height_mm'],
                    'admission_arc_deg': math.degrees(noz['arc_rad'])},
              explode=8.6, group='turbine')
        # Sıraların eksenel yeri
        x = x_disc
        yer = []
        for r in rows[1:]:
            L = (r['chord_m'] * MM if 'chord_m' in r else None)
            if r['kind'] == 'nozzle':
                nn = bg.nozzle_passages(turbine, r['row'], x_exit_mm=0.0)
                L = nn['axial_length_mm']
            yer.append((r, x, L))
            x += L + ROW_GAP_PER_CHORD * L
        x_rows_end = yer[-1][1] + yer[-1][2]

        def half(r):
            hs = [r['height_exit_m'] * MM]
            if r.get('height_inlet_m'):
                hs.append(r['height_inlet_m'] * MM)
            return hs
        r_tip = {r['row']: rm + max(half(r)) / 2 for r in rows}
        c_b = {r['row']: max(BLADE_TIP_CLEARANCE_RATIO * max(half(r)),
                             BLADE_TIP_CLEARANCE_MIN_MM)
               for r in rows if r['kind'] == 'rotor'}
        U.clear['turbine_tip'] = min(c_b.values())
        statik = [y for y in yer if y[0]['kind'] != 'rotor']
        r_cas = rm + max(r_tip[k] - rm for k in r_tip) + max(
            c_b.values()) + 2.5
        t_x = wall_thickness_mm(g['exit_pressure_Pa'], r_cas,
                                mrec['turbine_housing'])
        bx = _bolting(g['exit_pressure_Pa'], r_cas, max(r_cas + t_x, r_b + 1))
        # Manifold
        engx = bx['engagement_mm'] + 2.0
        man = [
            _rect('add', x_j3, x_ne, r_ci, max(r_ci + 0.6 * (r_a - r_ci),
                                               r_ci + 0.3)),
            _rect('add', x_j3, x_tor, r_ci, bt['outer_r_mm']),
            {'op': 'add', 'shape': 'torus', 'x_mm': x_tor,
             'ring_r_mm': r_tor, 'section_r_mm': a_t + t_h},
            _rect('add', x_tor, x_ne, r_ci, r_b + t_h),
            _rect('add', x_ne - engx, x_ne, r_b, bx['outer_r_mm'])]
        h_p = _port_flange((0, 0, 0), (0, 0, 1), a_t, t_h, 1.0)[2][
            'thickness_mm']
        L_p = max(1.35 * (r_tor + a_t + t_h),
                  bx['outer_r_mm'] + _a('port_flange_gap_mm') + h_p)
        man.append(_cyl('add', (x_tor, 0, r_tor), (0, 0, 1), a_t + t_h,
                        L_p - r_tor))
        fa, fc, fk = _port_flange((x_tor, 0, r_tor), (0, 0, 1), a_t, t_h,
                                  L_p - r_tor)
        man += fa
        mcut = [{'op': 'cut', 'shape': 'torus', 'x_mm': x_tor,
                 'ring_r_mm': r_tor, 'section_r_mm': a_t},
                _cyl('cut', (x_tor, 0, r_tor), (0, 0, 1), a_t,
                     L_p - r_tor + 1.0),
                # Besleme halkasının iç duvarı orta gövdeye kadar inmez.
                _rect('cut', x_tor, x_ni, max(
                    r_ni, r_ci + NOZZLE_RING_ROOT_MIN_MM), r_no),
                _rect('cut', x_ni, x_ne + 1.0, r_a, r_b)] + fc
        mcut.append(_holes(x_j3 - 1, x_j3 + bt['engagement_mm'] + 1.0,
                           bt['ring_r_mm'], bt['d_mm'], bt['count'], faz_t))
        mcut.append(_holes(x_ne - bx['engagement_mm'] - 1.0, x_ne + 1.0,
                           bx['ring_r_mm'], bx['d_mm'], bx['count'], 8.0))
        U.add('turbine_manifold', 'turbine_manifold', U.mat[
            'turbine_housing'], man + mcut, False,
            dims={'torus_bore_mm': 2 * a_t, 'wall_mm': t_h,
                  'ring_diameter_mm': 2 * r_tor,
                  'inlet_mach': MANIFOLD_MACH, 'inlet_flange': fk},
            explode=7.8, group='turbine')
        U.add_bolts('bolts_manifold', bt, x_j3 - h3, '+x', _bolt_length(
            bt['size'], h3 + 0.8 * bt['engagement_mm']), 7.4, faz_t)

        # Diskler ve kanatlar
        k_disk = 0
        prev_end = None
        for r, xr, L in yer:
            if r['kind'] != 'rotor':
                continue
            k_disk += 1
            kb = bg.turbine_row_blades(turbine, r['row'], x_le_mm=xr,
                                       root_overlap_mm=0.6)
            U.sets[f'rotor_{r["row"]}'] = kb
            h1, h2 = kb['heights_mm']
            U.add(f'turbine_disc_{k_disk}', 'turbine_rotor', U.mat['disc'], [
                _rev('add', [[xr - RIM_MARGIN_MM, rb]]
                     + _rim(xr, L, rm, -h1 / 2, -h2 / 2)
                     + [[xr + L + RIM_MARGIN_MM, rb]]),
                {'op': 'add', 'shape': 'surface_set',
                 'set': f'rotor_{r["row"]}'}], True,
                dims={'mean_diameter_mm': 2 * rm, 'blade_count': r['count'],
                      'blade_height_mm': [h1, h2], 'axial_width_mm': L,
                      'opening_mm': kb['mean_profile']['opening']},
                explode=8.6 + 1.2 * k_disk, group='rotor')
            if prev_end is not None:
                U.add(f'disc_spacer_{k_disk - 1}', 'seal', U.mat['disc'],
                      [_rev('add', _labyrinth(
                          prev_end + RIM_MARGIN_MM, xr - RIM_MARGIN_MM, rb,
                          r_lab, c_lab))],
                      True, dims={'outer_diameter_mm': 2 * r_lab},
                      explode=8.6 + 1.2 * k_disk - 0.4, group='rotor')
            prev_end = xr + L
        # Durağan ara sıralar: dış halka + kanat + diyafram
        x_in = x_ne
        for r, xr, L in statik:
            rot_on = [y for y in yer if y[0]['row'] == r['row'] - 1][0]
            c1 = r_tip[rot_on[0]['row']] + c_b[rot_on[0]['row']]
            ad = f'stator_{r["row"]}'
            r_dia = r_lab + c_lab
            if r['kind'] == 'stator':
                kb = bg.turbine_row_blades(turbine, r['row'], x_le_mm=xr,
                                           root_overlap_mm=0.8,
                                           tip_overlap_mm=0.8)
                U.sets[ad] = kb
                h1, h2 = kb['heights_mm']
                q = RIM_MARGIN_MM
                kok = _rim(xr, L, rm, -h1 / 2, -h2 / 2)
                uc = _rim(xr, L, rm, h1 / 2, h2 / 2)
                st = [_rev('add', [[x_in, c1], [xr - 0.35 * (
                    xr - rot_on[1] - rot_on[2]), c1]] + uc
                    + [[xr + L + q, r_cas], [x_in, r_cas]]),
                    _rev('add', kok + [[xr + L + q, kok[-1][1] - 1.8],
                                       [xr + 0.68 * L, kok[-1][1] - 3.0],
                                       [xr + 0.68 * L, r_dia],
                                       [xr + 0.32 * L, r_dia],
                                       [xr + 0.32 * L, kok[0][1] - 3.0],
                                       [xr - q, kok[0][1] - 1.8]]),
                    {'op': 'add', 'shape': 'surface_set', 'set': ad}]
            else:
                nn = bg.nozzle_passages(turbine, r['row'],
                                        x_exit_mm=xr + L)
                h = nn['height_mm']
                st = [_rev('add', [[x_in, c1], [xr - 0.35 * (
                    xr - rot_on[1] - rot_on[2]), c1],
                    [xr, rm - h / 2 - 2.0], [xr + 0.32 * L, rm - h / 2 - 3.5],
                    [xr + 0.32 * L, r_dia], [xr + 0.68 * L, r_dia],
                    [xr + 0.68 * L, rm - h / 2 - 3.5],
                    [xr + L, rm - h / 2 - 2.0], [xr + L, r_cas],
                    [x_in, r_cas]])]
                for b in nn['blocks']:
                    U.sets[b['name']] = dict(b, **_passage_pattern(nn))
                    st.append({'op': 'cut', 'shape': 'surface_set',
                               'set': b['name']})
            U.add(ad, 'turbine_static', U.mat['disc'], st, False,
                  dims={'vanes': r['count'], 'height_mm': half(r)},
                  explode=8.6 + 1.2 * (k_disk - 0.5), group='turbine')
            U.clear[f'diaphragm_{r["row"]}'] = c_lab
            x_in = xr + L + (RIM_MARGIN_MM if r['kind'] == 'stator'
                             else 0.0)
        # Türbin gövdesi
        son = yer[-1]
        c2 = r_tip[son[0]['row']] + c_b[son[0]['row']]
        x_x = x_rows_end + 0.9 * rm
        be = _bolting(g['exit_pressure_Pa'], c2, c2 + 1.12 * t_x)
        he = max(1.25 * be['d_mm'], t_x)
        hx = max(1.25 * bx['d_mm'], t_x)
        r_x = c2 + (x_x - x_rows_end) * math.tan(math.radians(4.0))
        U.add('turbine_casing', 'turbine_casing', U.mat['turbine_housing'], [
            _rev('add', [[x_ne, r_cas], [x_in, r_cas], [x_in, c2],
                         [x_rows_end, c2], [x_x, r_x],
                         [x_x, max(be['outer_r_mm'], r_x + t_x + 4)],
                         [x_x - he, max(be['outer_r_mm'], r_x + t_x + 4)],
                         [x_x - he, r_x + t_x], [x_in, r_cas + t_x],
                         [x_ne + hx, r_cas + t_x],
                         [x_ne + hx, bx['outer_r_mm']],
                         [x_ne, bx['outer_r_mm']]]),
            _holes(x_ne - 1, x_ne + hx + 1, bx['ring_r_mm'], bx['hole_mm'],
                   bx['count'], 8.0),
            _holes(x_x - he - 1, x_x + 1, max(be['ring_r_mm'],
                                              r_x + t_x - 1.0),
                   min(be['hole_mm'], 4.5), be['count'])], False,
            dims={'wall_mm': t_x, 'exit_bore_mm': 2 * r_x,
                  'half_angle_deg': 4.0}, explode=12.6, group='turbine')
        U.add_bolts('bolts_casing', bx, x_ne + hx, '-x', _bolt_length(
            bx['size'], hx + 0.8 * bx['engagement_mm']), 13.6, 8.0)
        # Mil somunu
        ln2 = SHAFT_NUT_PER_BORE * db
        # Disk göbeği kanat ucundan RIM_MARGIN_MM uzundur; somun oraya oturur
        x_hub_end = x_rows_end + RIM_MARGIN_MM
        U.add('shaft_nut', 'fastener', U.mat['shaft'],
              [{'op': 'add', 'shape': 'hex_nut', 'x_mm': x_hub_end,
                'd_mm': db, 'length_mm': ln2, 'across_flats_mm': 1.55 * db}],
              True, explode=11.8, group='rotor')
        x_end = x_hub_end + ln2 + SHAFT_END_PER_BORE * db
        U.not_modelled.append({
            'id': 'disc_drive', 'reason_code': 'not_designed',
            'reason': 'the torque connection between shaft, discs and '
            'impeller (spline, curvic coupling or key) is not designed'})
        tur.update(mean_radius_mm=rm, exit_radius_mm=r_x,
                   rows=[{'row': r['row'], 'x_mm': xr, 'length_mm': L}
                         for r, xr, L in yer])
    else:
        U.not_modelled.append({
            'id': 'gear_drive', 'reason_code': 'not_designed',
            'reason': 'gears are not sized; the shaft ends in a plain drive '
            'stub'})

    # ---- Mil ---------------------------------------------------------------
    ch = min(0.08 * db, 1.0)
    U.add('shaft', 'shaft', U.mat['shaft'], [_rev('add', [
        [x_sf, 0.0], [x_sf, rs], [st1['x_back'], rs], [st1['x_back'], rb],
        [x_end - ch, rb], [x_end, rb - ch], [x_end, 0.0]])], True,
        dims={'bearing_diameter_mm': db, 'pump_seat_diameter_mm': ds,
              'length_mm': x_end - x_sf}, explode=6.0, group='rotor')
    U.not_modelled.append({
        'id': 'static_seals', 'reason_code': 'not_designed',
        'reason': 'O-rings and gaskets at the housing joints are not sized'})
    span = (x_b2 + 0.5 * W_b) - (x_b1 + 0.5 * W_b)
    if rotor is not None:
        notes['bearing_span_design_mm'] = rotor['layout'][
            'bearing_span_m'] * MM
        U.warnings.append({
            'code': 'warn.turbocad.bearing_span', 'severity': 'info',
            'params': {'drawn_mm': span,
                       'design_mm': notes['bearing_span_design_mm']},
            'fallback': 'the drawn bearing span differs from the rotor '
            'layout because side gaps and webs were added; critical speeds '
            'were computed with the design span'})
    out = {
        'status': 'ok', 'unit': unit, 'basis':
            'parts drawn from turbopump_design, turbine_design and '
            'rotor_design; gaps and walls from NASA SP-8109, SP-8110, '
            'SP-8121 or marked ASSUMED',
        'warnings': U.warnings, 'source': 'hrma.analysis.turbopump_housing',
        'parts': _plain(U.parts), 'surface_sets': U.sets,
        'not_modelled': U.not_modelled, 'clearances_mm': U.clear,
        'bolting': U.bolts, 'shaft_seal_leakage': sizinti,
        'assumed': {k: {'value': v[0], 'why': v[1]}
                    for k, v in ASSUMED.items()},
        'assumed_blades': dict(bg.ASSUMED),
        'stations_mm': {
            'inlet_flange': x_f0, 'spinner_nose': x_nose, 'inducer_tip_le':
            0.0, 'impeller_eye': [s['x_eye'] for s in stage_dims],
            'impeller_back': [s['x_back'] for s in stage_dims],
            'volute_center': [s['x_v'] for s in stage_dims],
            'bearing_1': [x_b1, x_b1 + W_b], 'bearing_2': [x_b2, x_b2e],
            'turbine_disc_1': x_disc, 'shaft_end': x_end,
            'bearing_span': span},
        'notes': notes, 'turbine': tur or None,
        'bearing': {'bore_mm': db, 'outer_diameter_mm': D_b, 'width_mm': W_b,
                    'source': yatak_kaynak}}
    return out


def _plain(o):
    """NumPy sayılarını JSON'a uygun türe çevirir."""
    if isinstance(o, dict):
        return {k: _plain(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_plain(v) for v in o]
    if isinstance(o, np.ndarray):
        return _plain(o.tolist())
    if isinstance(o, np.generic):
        return o.item()
    return o


def _passage_pattern(noz):
    """Nozul kanallarının açısal dizilimi. Kısmi girişte yayın ortası gaz
    giriş borusunun (+Z) altındadır."""
    n, p = noz['count'], noz['pitch_rad']
    orta = math.pi / 2 if not noz['full_admission'] else 0.0
    return {'count': n, 'angles_rad': [
        float(orta + (i - 0.5 * (n - 1)) * p) for i in range(n)]}


# ===========================================================================
# Meridyen izdüşüm ve süpürülen zarf
# ===========================================================================
def _polygon(profile):
    from shapely.geometry import Polygon
    pts = []
    for p in profile:
        if isinstance(p, dict):
            pts += [list(q) for q in p['spline']]
        else:
            pts.append(list(p))
    return Polygon(pts).buffer(0)


def _set_polygon(k):
    """Kanadın (x, r) izdüşümü: ızgara dörtgenlerinin birleşimi."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    par = []
    s = k['sides']
    for g in (s['pressure'], s['suction'], s['le'], s['te']):
        q = g[..., :2]
        dis = np.vstack([q[:, 0], q[-1, 1:], q[-2::-1, -1], q[0, -2:0:-1]])
        par.append(Polygon(dis).buffer(1e-7))
    return unary_union(par).buffer(0)


def meridional_polygons(unit: Dict) -> Dict:
    """``{kimlik: shapely}``: her parçanın eksen etrafında SÜPÜRDÜĞÜ alan.

    Eksenel simetrik olmayan kesmeler (delik, salyangoz) yok sayılır: duran
    parça olduğundan dolu görünür, yani denetim güvenli taraftadır. Yan
    borular (radyal ağızlar) girmez: dönen parçalar onlara uzaktır.
    """
    from shapely.geometry import Point, Polygon, box
    from shapely.ops import unary_union
    ust = Polygon([(-1e4, 0), (1e4, 0), (1e4, 1e4), (-1e4, 1e4)])
    out = {}
    for p in unit['parts']:
        g = None
        for s in p['geometry']['steps']:
            sh = s['shape']
            if s['op'] == 'cut' and sh not in ('revolve', 'torus',
                                               'cylinder'):
                # Dönel olmayan kesme (kafesin bilya cebi, delik, kanal) öteki
                # açılarda parçanın var olduğu yeri silmez: alan küçülmez.
                continue
            if sh == 'revolve':
                q = _polygon(s['profile'])
            elif sh == 'torus':
                q = Point(s['x_mm'], s['ring_r_mm']).buffer(
                    s['section_r_mm'], quad_segs=64)
            elif sh == 'balls':
                q = Point(s['x_mm'], s['ring_r_mm']).buffer(
                    s['d_mm'] / 2.0, quad_segs=64)
            elif sh == 'surface_set' and s['op'] == 'add' and \
                    not s['set'].startswith('volute'):
                q = _set_polygon(unit['surface_sets'][s['set']])
            elif sh in ('hex_bolts', 'hex_nut'):
                rk = s['across_flats_mm'] / math.sqrt(3.0)
                if sh == 'hex_nut':
                    q = box(s['x_mm'], s['d_mm'] / 2, s['x_mm']
                            + s['length_mm'], rk)
                else:
                    y = 1.0 if s['direction'] == '+x' else -1.0
                    xs = sorted((s['x_mm'] - y * s['head_height_mm'],
                                 s['x_mm']))
                    xg = sorted((s['x_mm'], s['x_mm'] + y * s['length_mm']))
                    q = unary_union([
                        box(xs[0], s['ring_r_mm'] - rk, xs[1],
                            s['ring_r_mm'] + rk),
                        box(xg[0], s['ring_r_mm'] - s['d_mm'] / 2, xg[1],
                            s['ring_r_mm'] + s['d_mm'] / 2)])
            elif sh == 'cylinder' and s['axis'] == [1.0, 0.0, 0.0] and \
                    s['origin_mm'][1] == 0.0:
                q = box(s['origin_mm'][0], 0.0, s['origin_mm'][0]
                        + s['length_mm'], s['radius_mm'])
            else:
                continue
            if s['op'] == 'add':
                g = q if g is None else g.union(q)
            elif g is not None:
                g = g.difference(q)
        out[p['id']] = g.intersection(ust)
    return out


def swept_clearances(unit: Dict) -> List[Dict]:
    """Dönen ⟷ duran bütün çiftlerde süpürülen zarf boşluğu [mm].

    Yatak bilyası yuvarlanır (``rotating`` iç bileziktir); bilya–dış bilezik
    çifti yarıçap farkı kadar açıktır ve aynı ölçüye girer.
    """
    pol = meridional_polygons(unit)
    don = [p for p in unit['parts'] if p['rotating']]
    dur = [p for p in unit['parts'] if not p['rotating']]
    out = []
    for a in don:
        for b in dur:
            d = pol[a['id']].distance(pol[b['id']])
            ort = pol[a['id']].intersection(pol[b['id']]).area
            out.append({'rotating': a['name'], 'stationary': b['name'],
                        'clearance_mm': float(d), 'overlap_mm2': float(ort)})
    return sorted(out, key=lambda k: (k['clearance_mm'], -k['overlap_mm2']))
