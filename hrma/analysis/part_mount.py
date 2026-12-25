"""Sıvı motorun araca bağlandığı montaj / gimbal flanşı (``L13``; V308 parça
FLANS; CAD v2 B1 §3.2).

Şekil: ön kapağa (ya da enjektör kubbesine) oturan silindirik gövde ve
üstünde cıvata daireli flanş. Gövdenin oturma ucu kafanın dış konturunu izler
(düz kapakta düz, kubbede eğri). Basınç sınırına cıvata deliği AÇILMAZ;
oksitleyici hattı ortadaki boşluktan geçer. Flanşın üstündeki
gimbal bloğu, mafsal ve aktüatörler aracın tarafındadır (karar 56), burada
çizilmez; onlardan yalnız yük gelir.

Yük (``gimbal_mount`` modülünden ithal bileşenler)
--------------------------------------------------
``N = F cos(delta)``, ``V = F sin(delta)``, kesitte ``M = V h + mu F d/2``.
``F``: yayımlanan itkilerin en büyüğü (vakum dahil). ``h``: mafsal ekseninin
kesitten yüksekliği. Mafsal çapı, NASA SP-125 §9.6'nın yatak basıncından
(halka tipi 10 000 psi, <= 20 000 lb; haç tipi 15 000 psi, <= 200 000 lb;
soket tipi 24 000 psi) ve sürtünme katsayısından çıkar.

Gimbal açısı bir GEREKSİNİMDİR; varsayılanı yoktur. Verilmezse parça
çizilmez ve eksik girdi adıyla yazılır (``gimbal_range``; sayfada alan var
ama yanıta girmiyor). ``context['mount_design_case'] = 'source_envelope'``
denirse SP-125 s. 379 bandının (±4° … ±10°) üst ucuyla boyutlanır ve bunu
beyan eder.

Kullanıcıya görünen metinler İngilizce'dir.
"""

import math
from typing import Dict, Optional

from hrma.analysis import part_flange_joint as pf
from hrma.analysis import part_retention as pr
from hrma.analysis.bolted_joint import BOLT_CLEARANCE_HOLE_DIAMETER_MM
from hrma.analysis.gimbal_mount import (GIMBAL_ANGLE_VALID_DEG,
                                        bolt_circle_max_load,
                                        thrust_components)
from hrma.data import fastener_tables as ft
from hrma.utils.input_guard import finite_number

__all__ = ['size_parts', 'design_mount', 'gimbal_bearing']

GENERATOR_ID = 'hrma.analysis.part_mount.size_parts'

LBF_TO_N = 4.4482216152605
PSI_TO_MPA = 6.894757293168e-3
#: NASA SP-125 §9.6 s. 379-381: tip, itki üst sınırı [lb], yatak basıncı
#: (izdüşüm alanı; bandın alt ucu) [psi], sürtünme katsayısı (üst uç).
GIMBAL_BEARING_TYPES = (
    ('ring', 20000.0, 10000.0, 0.08),
    ('cross', 200000.0, 15000.0, 0.10),
    ('socket', math.inf, 24000.0, 0.15))
#: SP-125 s. 379: "Generally ranging from +-4 deg to +-10 deg".
GIMBAL_RANGE_SOURCE_DEG = (4.0, 10.0)
GIMBAL_MOUNTS = ('gimbal_2axis', 'gimbal_1axis')
#: Cıvatalı yüzde kesmenin sürtünmeyle taşınması için katsayı (NASA-STD-
#: 5020A'nın kaplanmış/yağlı yüzey değeri; sayfa doğrulanmadı).
FAYING_FRICTION = 0.10

# --- Yerleşim ---------------------------------------------------------------
#: Mafsal ekseninin flanş üst yüzünden yüksekliği / mafsal çapı: kulağın
#: kenar uzaklığı (1,5 d).
PIVOT_HEIGHT_FACTOR = 1.5
#: Hat ile gövde içi arasında radyal boşluk [mm] (boru eti + montaj payı).
FLOW_THROUGH_CLEARANCE_MM = 10.0
#: Somunun altında anahtar için eksenel boşluk [mm].
NUT_ACCESS_MM = 5.0
#: Gövde ile yanındaki ağız borusu ya da kaynak kordonu arasında boşluk [mm].
NEIGHBOUR_GAP_MM = 2.0
MOUNT_BOLT_COUNTS = (4, 6, 8, 12, 16, 20, 24, 32, 40)

LAYOUT_RULES: Dict[str, Dict] = {
    'MOUNT_PIVOT_HEIGHT_RULE': {
        'class': 'layout',
        'constant': 'hrma.analysis.part_mount.PIVOT_HEIGHT_FACTOR',
        'text': ('assumed layout: gimbal pivot axis 1.5 bearing diameters '
                 'above the mount flange (lug edge distance)'),
        'parts': ('L13',), 'replaced_by': None},
    'MOUNT_FLOW_THROUGH_RULE': {
        'class': 'layout',
        'constant': 'hrma.analysis.part_mount.FLOW_THROUGH_CLEARANCE_MM',
        'text': ('assumed layout: the oxidizer line passes through the mount '
                 'with 10 mm radial clearance (flow-through ring gimbal, '
                 'NASA SP-125 fig. 9-23)'),
        'parts': ('L13',), 'replaced_by': None},
    'MOUNT_NUT_ACCESS_RULE': {
        'class': 'layout',
        'constant': 'hrma.analysis.part_mount.NUT_ACCESS_MM',
        'text': ('assumed layout: stub height = washer + nut + two pitches + '
                 '5 mm access below the flange'),
        'parts': ('L13',), 'replaced_by': None},
}

SOURCES: Dict[str, Dict] = {
    'method:mount_stub': {
        'kind': 'solver',
        'text': 'mount stub wall: axial force, bending moment and transverse '
                'shear of the gimballed thrust at the stub root, von Mises '
                '<= yield/SF; loads from hrma gimbal_mount, pivot size and '
                'bearing friction from the published gimbal bearing '
                'pressures',
        'citation': 'NASA SP-125 (Huzel & Huang 1967) sec. 9.6; hrma '
                    'analysis.gimbal_mount eq. (1), (5), (6)',
        'page': '379-381', 'confidence': 'text_read'},
    'method:mount_flange': {
        'kind': 'solver',
        'text': 'mount flange plate as a cantilever from the stub wall to '
                'the bolt circle under the line load N/(pi D) + 4M/(pi D^2)',
        'citation': 'Shigley, Mechanical Engineering Design, 10th ed., Ch. 3 '
                    'and Ch. 8 (bolt circle under a moment)',
        'page': None, 'confidence': 'page_not_verified'},
}

_ROW = ('L13', 'mount_gimbal_flange', '10_case', 'mount', 'structural')


def gimbal_bearing(thrust_n: float) -> Dict:
    """İtki sınıfına göre gimbal yatağı (SP-125 §9.6): tip ve çap [mm].

    Halka ve haç tipinde iki muylu, boy = çap: ``A = F/(2 p_b) = d^2``.
    Sokette izdüşüm dairesi: ``F/p_b = pi d^2/4``.
    """
    lbf = thrust_n / LBF_TO_N
    name, _lim, psi, mu = next(r for r in GIMBAL_BEARING_TYPES
                               if lbf <= r[1])
    p = psi * PSI_TO_MPA
    d = math.sqrt(4.0 * thrust_n / (math.pi * p)) if name == 'socket' \
        else math.sqrt(thrust_n / (2.0 * p))
    return {'type': name, 'bearing_pressure_mpa': p, 'friction': mu,
            'diameter_mm': d}


def design_mount(thrust_n: float, angle_deg: float, yield_mpa: float,
                 material_key: str, sf: float, bore_r: float,
                 gimballed: bool, property_class: str,
                 min_height_mm: float = 0.0) -> Dict:
    """Montaj gövdesi + flanş + cıvata planı (saf sayı; mm, N, MPa).
    ``min_height_mm``: flanşın kafa cıvatalarının üstünden aşması için
    gövdenin en küçük boyu."""
    S = yield_mpa / sf
    bearing = gimbal_bearing(thrust_n)
    comp = thrust_components(thrust_n, angle_deg)
    n_ax = thrust_n * math.cos(math.radians(angle_deg))
    v = thrust_n * math.sin(math.radians(angle_deg))
    friction = (bearing['friction'] * thrust_n * bearing['diameter_mm'] / 2.0
                if gimballed else 0.0)
    pivot = PIVOT_HEIGHT_FACTOR * bearing['diameter_mm'] if gimballed else 0.0
    tried = []
    for size in ft.BOLT_SIZES:
        d = ft.nominal_diameter_mm(size)
        w, nut = ft.PLAIN_WASHER[size], ft.HEX_NUT[size]
        height = pr.ceil_step(max(min_height_mm, w['h'] + nut['m'] + 2.0
                                  * ft.THREAD_PITCH_MM[size]
                                  + NUT_ACCESS_MM))
        wall = pr.THICKNESS_STEP_MM * 2.0
        flange_t = pr.THICKNESS_STEP_MM * 2.0
        for _ in range(2000):
            r_s = bore_r + wall
            r_bc = pr.ceil_step(r_s + pf.wrench_radius_mm(size))
            m_f = v * pivot + friction            # flanş üst yüzünde
            m_root = v * (pivot + flange_t + height) + friction
            area = math.pi * (r_s ** 2 - bore_r ** 2)
            inertia = math.pi / 4.0 * (r_s ** 4 - bore_r ** 4)
            sigma = n_ax / area + m_root * r_s / inertia
            tau = 2.0 * v / area
            stub = math.hypot(sigma, math.sqrt(3.0) * tau)
            line = n_ax / (2.0 * math.pi * r_bc) \
                + m_f / (math.pi * r_bc ** 2)
            need_t = math.sqrt(6.0 * line * (r_bc - r_s) / S)
            if stub > S:
                wall += pr.THICKNESS_STEP_MM
            elif need_t > flange_t:
                flange_t = pr.ceil_step(need_t)
            else:
                break
        else:
            tried.append({'size': size, 'rejected': 'wall search limit'})
            continue
        grip = 2.0 * flange_t + 2.0 * w['h']
        bolt = ft.select_bolt_length(size, grip, grip + nut['m'] + 2.0
                                     * ft.THREAD_PITCH_MM[size])
        if bolt is None:
            tried.append({'size': size, 'rejected': 'no standard length'})
            continue
        for n in MOUNT_BOLT_COUNTS:
            pitch = 2.0 * math.pi * r_bc / n
            if pitch < pf.min_pitch_mm(size):
                tried.append({'size': size, 'rejected': f'{n} bolts do not '
                              'fit the circle'})
                break
            tension = bolt_circle_max_load(m_f / 1e3, 2.0 * r_bc / 1e3, n)
            # En yüklü cıvata bütün cıvatalara yayılır (muhafazakâr).
            group = pf.evaluate_bolts(
                size, property_class, n, grip, tension * n,
                [(material_key, yield_mpa, 0.0)], sf)
            if group['safety_factors'] is None or not group['ok']:
                continue
            slip = (FAYING_FRICTION * n * 0.75 * group['preload_n'] / v
                    if v > 0.0 else math.inf)
            if slip < sf:
                continue
            edge = max(pf.EDGE_DISTANCE_FACTOR * d,
                       w['d2'] / 2.0 + pf.WASHER_EDGE_MARGIN_MM)
            return {
                'feasible': True, 'size': size, 'count': n, 'bolt': bolt,
                'bolts': group, 'bolt_circle_r': r_bc, 'edge_mm': edge,
                'hole_d': BOLT_CLEARANCE_HOLE_DIAMETER_MM[size],
                'outer_r': r_bc + edge, 'stub_wall_mm': wall,
                'stub_height_mm': height, 'flange_thickness_mm': flange_t,
                'pivot_height_mm': pivot, 'bearing': bearing,
                'axial_n': n_ax, 'lateral_n': v,
                'thrust_loss_n': comp.get('thrust_loss_N'),
                'root_moment_n_mm': m_root, 'flange_moment_n_mm': m_f,
                'pitch_mm': pitch, 'tried': tried,
                'safety_factors': {
                    'stub_root': yield_mpa / stub,
                    'flange_bending': yield_mpa / (6.0 * line * (r_bc - r_s)
                                                   / flange_t ** 2),
                    'faying_face_slip': None if math.isinf(slip) else slip}}
        else:
            tried.append({'size': size, 'rejected': 'bolt strength or slip'})
    return {'feasible': False, 'tried': tried,
            'reason': 'no ISO metric bolt M4-M24 carries the gimbal moment '
                      'and side force on this bolt circle'}


def head_contour(profile):
    """Kafanın ÖNE bakan dış konturu: r artan ``(x, r)`` zinciri (r = en
    içten en dış yarıçapa). Düz kapakta iki nokta, kubbede dış eğri."""
    chain = pr._outer_chain(profile)
    x0 = min(x for x, _r in profile)
    front = [(x, r) for x, r in profile if abs(x - x0) <= 1e-9]
    out = [min(front, key=lambda q: q[1])]
    for x, r in chain:
        if r > out[-1][1] + 1e-9:
            out.append((float(x), float(r)))
    return [(float(x), float(r)) for x, r in out]


def contour_x(contour, r):
    """``head_contour`` üstünde ``r`` yarıçapındaki x (doğrusal ara değer;
    aralık dışında en yakın uç)."""
    if r <= contour[0][1]:
        return contour[0][0]
    for (xa, ra), (xb, rb) in zip(contour, contour[1:]):
        if ra <= r <= rb:
            return xa + (xb - xa) * (r - ra) / (rb - ra)
    return contour[-1][0]


def port_reach_mm(part) -> float:
    """Baş taraftaki ağzın motor ekseninden en uzak noktası [mm].

    Eksenden kaçık ağız kendi ekseninde yazılıdır (``placement``): kutusu
    yereldir, eksen kaçıklığı eklenir. Radyal ağızda uç uzaklığı."""
    r = part['bbox_mm']['r_mm'][1]
    yer = (part.get('geometry') or {}).get('placement') or ()
    if not yer or 'origin_mm' not in yer[0]:
        return r
    return math.hypot(*yer[0]['origin_mm'][1:]) + r


def _mount_request(motor_data, ctx: Dict) -> Dict:
    """Montaj tipi ve gimbal açısı: çağıran, sonra yanıt. Döner
    ``{'mount', 'angle', 'angle_source', 'missing'}``."""
    def find(name):
        v = ctx.get(name)
        if v is not None:
            return v, f'context.{name}'
        return pr.lookup_raw(motor_data, name), name
    mount, _f = find('engine_mount')
    angle, field = find('gimbal_range')
    if mount == 'fixed_mount':
        return {'mount': mount, 'angle': 0.0, 'angle_field': 'engine_mount',
                'missing': []}
    angle = finite_number(angle)
    if angle is not None and 0.0 <= angle <= GIMBAL_ANGLE_VALID_DEG[1]:
        return {'mount': mount, 'angle': angle, 'angle_field': field,
                'missing': []}
    if ctx.get('mount_design_case') == 'source_envelope':
        return {'mount': mount, 'angle': GIMBAL_RANGE_SOURCE_DEG[1],
                'angle_field': None, 'missing': []}
    return {'mount': mount, 'angle': None, 'angle_field': None,
            'missing': ['gimbal_range'] if mount in GIMBAL_MOUNTS
            else ['engine_mount', 'gimbal_range']}


def ring_seat(flange, dome, fasteners) -> Optional[Dict]:
    """Kubbe flanşının (``L12-dome``) ön yüzünde gövdenin oturabileceği halka
    [mm]: içte flanşın deliği, dışta cıvata başına anahtar payı.

    ``inside_r``: kubbeye oturan gövdenin geçebileceği en büyük dış yarıçap
    (delikteki kordonun içinden; delik girişler için açıldıysa boşlukla). İtki çerçevesinin ayağı da aynı
    yüze oturur (``cad_feed_system.attachment_faces``)."""
    prof = pr.profile_points((flange or {}).get('geometry'))
    if not prof:
        return None
    x_on = min(x for x, _r in prof)
    r_b = min(r for x, r in prof if abs(x - x_on) <= 1e-9)
    dims = flange.get('dims') or {}
    from hrma.export.dome_flange_fit import weld_inner_radius_mm
    ic = weld_inner_radius_mm(flange, dome) - (
        NEIGHBOUR_GAP_MM if flange.get('bore_opened_for_inlets') else 0.0)
    r_bc = pr.positive((dims.get('bolt_circle_diameter_mm') or {}).get(
        'value'))
    # Flanşın önündeki bağ elemanları: pul, yük halkası, cıvata başı.
    bas = [p['bbox_mm']['r_mm'][0] for p in fasteners
           if p['bbox_mm']['x_mm'][0] < x_on - 1e-9]
    if r_bc is None or not bas:
        return None
    return {'x_mm': x_on, 'bore_r': r_b, 'inside_r': ic,
            'outer_r': min(bas) - NEIGHBOUR_GAP_MM,
            'bolt_circle_r': r_bc}


def ring_seat_bending(flange, joint, seat, d, sf) -> Dict:
    """Gövde kubbe flanşına oturunca flanşın eğilmesi: iki kenarı serbest
    halka plaka, cıvata dairesinde tutulu (``part_retention.annular_plate``;
    kubbenin rijitliği ve arkadaki kasa flanşının dayanması sayılmaz).

    Basınç halkanın iç kenarını öne çeker, itkiyi veren gövde arkaya iter:
    eksenel itki basıncın eğilmesini AZALTIR ve basınçsız etkimez. Bu yardım
    sayılmaz. İki hâl sınanır: ayak yükü tek başına; ve momentin itkiyi aşan
    çekme payı (``2M/r − F``) basınçla aynı yönde, birleşimin halka gerilmesine
    eklenerek."""
    props = pr._material_data((flange.get('material') or {}).get('key')) or {}
    sy = pr.positive(props.get('yield_strength'))
    halka_sf = pr.positive(((joint or {}).get(
        'structural_safety_factors') or {}).get('mate_flange_ring'))
    if sy is None or halka_sf is None:
        return {'ok': None, 'reason': 'the flange ring stress is not '
                'published'}
    sy, r_f = sy / 1e6, seat['foot_r']

    def plaka(yuk):
        return float(pr.annular_plate(
            flange['dims']['outer_diameter_mm']['value'] / 2.0,
            seat['bore_r'], seat['bolt_circle_r'],
            flange['dims']['thickness_mm']['value'],
            float(props.get('poisson_ratio') or 0.3), line_load_n=yuk,
            load_r=r_f)['stress_max_mpa'])
    esdeger = 2.0 * d['root_moment_n_mm'] / r_f     # momentin halka karşılığı
    cekme = max(0.0, esdeger - d['axial_n'])
    tek, ek = plaka(d['axial_n'] + esdeger), (plaka(cekme) if cekme else 0.0)
    emniyet = {'foot_load_alone': sy / tek,
               'with_pressure': sy / (sy / halka_sf + ek)}
    en = min(emniyet.values())
    return {'ok': bool(en >= sf * (1.0 - 1e-9)), 'safety_factor': en,
            'safety_factors': emniyet, 'target_safety_factor': sf,
            'foot_bending_mpa': tek, 'foot_tension_bending_mpa': ek,
            'ring_stress_mpa': sy / halka_sf, 'foot_radius_mm': r_f}


def weak_head_reason(kafa) -> str:
    """Kafanın ayak yükünü taşıyamadığını ve çaresini söyleyen neden."""
    et = kafa.get('required_dome_thickness_mm')
    return (f"the mount stub load leaves the head a safety factor of "
            f"{kafa['safety_factor']:.2f} at r = {kafa['foot_radius_mm']:.1f} "
            f"mm; the target is {kafa['target_safety_factor']:g}"
            + (f"; a dome of {et:g} mm would carry it (drawn: "
               f"{kafa['drawn_dome_thickness_mm']:g} mm)" if et else ''))


def head_bending_note(kafa) -> str:
    """Parça kartındaki tek satır: ayağın altındaki kafa dayanımı."""
    if kafa['ok'] is None:
        return ('the local bending of the head under this ring load is NOT '
                'checked: ' + kafa['reason'])
    return (f"local bending of the head under this ring load: "
            f"{kafa['stress_mpa']:.0f} MPa, safety factor "
            f"{kafa['safety_factor']:.2f} (target "
            f"{kafa['target_safety_factor']:g})")


def _peak_thrust(motor_data) -> Dict:
    best, field = pr.lookup(motor_data, ('thrust',))
    rows = pr.lookup_raw(motor_data, 'altitude_performance')
    for i, row in enumerate(rows if isinstance(rows, list) else ()):
        v = pr.positive(row.get('thrust')) if isinstance(row, dict) else None
        if v is not None and (best is None or v > best):
            best, field = v, f'altitude_performance[{i}].thrust'
    return {'value': best, 'field': field}


def size_parts(motor_data, motor_type: str,
               context: Optional[Dict] = None) -> Dict:
    """``L13`` montaj flanşı (yalnız sıvı; katı ve hibritte katalogda yok).

    ``context``: ``parts``; ``engine_mount`` (sayfa seçenekleri),
    ``gimbal_range`` [±derece], ``mount_design_case`` =
    ``'source_envelope'``, ``bolt_property_class``.
    """
    led = pr.Ledger(motor_type, dict(pr.SOURCES, **SOURCES),
                    dict(pr.LAYOUT_RULES, **pf.LAYOUT_RULES,
                         **LAYOUT_RULES), GENERATOR_ID)
    ctx = context if isinstance(context, dict) else {}
    if motor_type != 'liquid':
        from hrma.constants import MOTOR_TYPES
        if motor_type not in MOTOR_TYPES:
            raise ValueError(f'motor_type must be one of {list(MOTOR_TYPES)}')
        return led.result()
    basis = pr.design_basis(motor_data, motor_type, context)
    thrust = _peak_thrust(motor_data)
    request = _mount_request(motor_data, ctx)
    missing = list(basis['missing'])
    if thrust['value'] is None:
        missing.append('thrust')
    if missing:
        return pr.skip_all(led, (_ROW,), dict(basis, missing=missing))
    if request['missing']:
        led.skip(*_ROW, 'input_required',
                 'the mount carries the gimballed thrust, so its size depends '
                 'on the gimbal angle; missing input: '
                 + ', '.join(request['missing'])
                 + ' (the liquid page has these fields but the result does '
                 'not carry them); no angle is assumed',
                 fields=request['missing'])
        led.checks['mount'] = {
            'ok': None, 'missing': request['missing'],
            'peak_thrust_n': thrust['value'],
            'published_range_deg': list(GIMBAL_RANGE_SOURCE_DEG)}
        return led.result()

    # Oturma: kafanın en öndeki parçası. Bağlamda kafa parçası (L16 / L17 /
    # L02) yoksa bu kulvarın kapağı; kafa cıvataları her iki durumda gerekir.
    # ``design_basis`` kanallı astarda kasa, kapak ve nozul kayıtlarını düşürür
    # (birleşim boru görünüşünden hesaplanır); montajın oturduğu yüz ise
    # ÇİZİLEN kapaktır. Kayıt düşünce birleşim burada kaldıraç modeli olmadan
    # yeniden boyutlanıyor, gövde kapağın içine giriyordu.
    given = dict(basis['context_parts'])
    kapak = pr.context_records(context).get('L16')
    if kapak is not None:
        given['L16'] = kapak
    def head_fasteners(parts):
        return [p for p in parts if p.get('joint') == 'head_end'
                and p['group'] == '60_fasteners']
    joint_parts = head_fasteners(given.values())
    # Plandaki (flanşsız) L16 geçici disktir; yalnız flanşlı kayıt okunur.
    heads = [p for pid, p in given.items() if pid in ('L17', 'L02')
             or (pid == 'L16' and p.get('joint') == 'head_end')]
    if not heads or not joint_parts:
        joint = pf.size_parts(motor_data, motor_type, context)
        joint_parts = joint_parts or head_fasteners(joint['parts'])
        heads = heads or [p for p in joint['parts'] if p['id'] == 'L16']
    heads = [p for p in heads if pr.profile_points(p.get('geometry'))]
    if not heads:
        led.skip(*_ROW, 'fit_failed', 'no head part is drawn, so the mount '
                 'has no seat face', fields=['L16', 'L17', 'L02'])
        return led.result()
    seat = min(heads, key=lambda p: p['bbox_mm']['x_mm'][0])
    mat = seat.get('material')
    props = pr._material_data((mat or {}).get('key'))
    if props is None:
        led.skip(*_ROW, 'field_missing', f"material key of part {seat['id']} "
                 'is not published', fields=[f"{seat['id']}.material.key"])
        return led.result()
    yield_mpa = float(props['yield_strength']) / 1e6
    if seat['id'] == 'L16' and basis['head_yield']:
        yield_mpa = min(yield_mpa, basis['head_yield'])
    line_d, line_f = pr.lookup(motor_data, (
        'feed_system.pressure_drops.oxidizer_line.line_diameter_mm',))
    # Eksendeki giriş ağzı (L04) çizildiyse onun dış yarıçapı da geçmeli.
    ports = [port_reach_mm(p) for pid, p in given.items()
             if pid.split('-')[0] in ('L04', 'L14') and p['bbox_mm'][
                 'r_mm'][0] < p['bbox_mm']['r_mm'][1]
             and p['bbox_mm']['x_mm'][0] < seat['bbox_mm']['x_mm'][0]]
    bore = bore_dome = pr.ceil_step(max(
        [0.0 if line_d is None else line_d / 2.0 + FLOW_THROUGH_CLEARANCE_MM]
        + [r + NEIGHBOUR_GAP_MM for r in ports]))
    gimballed = request['mount'] != 'fixed_mount'
    ladder = (ctx['bolt_property_class'],) if ctx.get(
        'bolt_property_class') else pf.BOLT_CLASS_LADDER
    contour = head_contour(pr.profile_points(seat['geometry']))
    if pr.is_curved(seat['geometry']):
        # Kirişler kubbenin içinde kalır; ayak kiriş oku kadar öne alınır.
        s = pr.chord_sagitta(contour)
        contour = [(x - s, r) for x, r in contour]
    r_flat = contour[-1][1]                     # kafanın dış yarıçapı
    halka = ring_seat(given.get('L12-dome'), seat, joint_parts) \
        if seat['id'] == 'L02' else None

    def design(min_height=0.0):
        out: Dict = {}
        for cls in ladder:
            out = design_mount(thrust['value'], request['angle'], yield_mpa,
                               mat['key'], basis['sf'], bore, gimballed, cls,
                               min_height)
            if out['feasible']:
                return dict(out, property_class=cls)
        return out

    def clear_obstacles(d):
        """Kafanın önündeki engeller: birleşim cıvataları ve kubbe flanşı.
        Montaj flanşı bunların üstüne taşıyorsa gövde uzar."""
        ahead = [p['bbox_mm'] for p in list(joint_parts) + [
            p for pid, p in given.items() if pid in (
                'L12-dome', 'H04-flange')]
                 if p['bbox_mm']['x_mm'][0] < seat['bbox_mm']['x_mm'][1]]
        kisa = d.get('stub_height_mm')
        for _ in range(4):
            if not d['feasible']:
                break
            r_s = min(bore + d['stub_wall_mm'], r_flat)
            x_seat = contour_x(contour, r_s)
            x_obs = min((b['x_mm'][0] for b in ahead
                         if d['outer_r'] > b['r_mm'][0] - NUT_ACCESS_MM),
                        default=None)
            # Engel ile flanş arasında kendi somunu için kısa gövde boyu
            # kalır.
            if x_obs is None or x_seat - d['stub_height_mm'] <= \
                    x_obs - kisa + 1e-9:
                break
            d = design(x_seat - x_obs + kisa)
        return d

    d = design()
    dar = halka is not None and d['feasible'] and \
        bore + d['stub_wall_mm'] > min(halka['inside_r'], r_flat) + 1e-9
    kafa = None                     # gövdenin altında kafanın dayanımı
    if not dar:
        d = clear_obstacles(d)
        if d['feasible'] and bore + d['stub_wall_mm'] <= r_flat + 1e-9:
            from hrma.analysis.dome_ring_load import head_foot_check
            kafa = head_foot_check(
                seat, ((ctx.get('checks') or {}).get('joints') or {}).get(
                    'head_end'), d, bore + d['stub_wall_mm'] / 2.0,
                yield_mpa, float(props.get('poisson_ratio') or 0.3),
                basis['sf'])
    zayif = kafa is not None and kafa['ok'] is False
    if halka is not None and (dar or zayif):
        # Gövde kubbe ile flanş deliğindeki kordonun arasına sığmıyor ya da
        # kubbe ayak yükünü taşımıyor: flanşın ön yüzüne oturur (itki
        # çerçevesinin ayağıyla aynı yüz).
        bore = pr.ceil_step(max(bore_dome, halka['bore_r']))
        d = design()
        if d['feasible'] and bore + d['stub_wall_mm'] > \
                halka['outer_r'] + 1e-9:
            neden = (
                (f'the mount stub needs r = {bore:.1f} to '
                 f"{bore + d['stub_wall_mm']:.1f} mm around the inlets; the "
                 f"dome flange leaves room inside r = {halka['inside_r']:.1f} "
                 f"mm (weld in its bore) and between r = {halka['bore_r']:.1f}"
                 f" and {halka['outer_r']:.1f} mm (bolt heads)") if dar else
                weak_head_reason(kafa) + '; the dome flange has no room for '
                'the stub either')
            led.checks['mount'] = {'ok': False, 'reason': neden,
                                   'seat_part': 'L12-dome',
                                   **({'seat_head_bending': kafa}
                                      if zayif else {})}
            led.skip(*_ROW, 'fit_failed', neden, fields=['L12-dome'])
            return led.result()
        if d['feasible']:
            seat = given['L12-dome']
            mat = seat['material']
            x_on = halka['x_mm']
            contour = [(x_on, halka['bore_r']), (x_on, halka['outer_r'])]
            r_flat = halka['outer_r']
        d = clear_obstacles(d)
    else:
        halka = None
    block = {
        'peak_thrust_n': thrust['value'], 'thrust_field': thrust['field'],
        'gimbal_angle_deg': request['angle'],
        'gimbal_angle_field': request['angle_field'],
        'design_case': ('user_input' if request['angle_field'] else
                        'source_envelope: upper end of the published +-4 to '
                        '+-10 deg range, NASA SP-125 p. 379'),
        'target_safety_factor': basis['sf'], 'seat_part': seat['id'],
        'flow_through_field': line_f}
    if not d['feasible']:
        led.checks['mount'] = dict(block, ok=False, reason=d['reason'],
                                   sizes_tried=d['tried'])
        led.skip(*_ROW, 'fit_failed', d['reason'])
        return led.result()
    r_s = bore + d['stub_wall_mm']
    if r_s > r_flat + 1e-9:
        led.checks['mount'] = dict(block, ok=False, reason='no seat')
        led.skip(*_ROW, 'fit_failed',
                 f"part {seat['id']} ends at r = {r_flat:.1f} mm; the mount "
                 f'stub needs {r_s:.1f} mm', fields=[seat['id']])
        return led.result()
    if kafa is not None:
        # Kubbe zayıf çıkıp gövde flanşa geçtiyse kayıt nedeni gösterir.
        block['seat_head_bending'] = kafa
    if zayif and halka is None:
        neden = weak_head_reason(kafa)
        led.checks['mount'] = dict(block, ok=False, reason=neden)
        led.skip(*_ROW, 'fit_failed', neden, fields=[seat['id']])
        return led.result()
    egilme = None
    if halka is not None:
        egilme = ring_seat_bending(
            given['L12-dome'], ((ctx.get('checks') or {}).get(
                'joints') or {}).get('head_end'),
            dict(halka, foot_r=bore + d['stub_wall_mm'] / 2.0), d,
            basis['sf'])
        block['seat_flange_bending'] = egilme
        if egilme['ok'] is False:
            neden = (f"the mount stub on the dome flange bends it to a safety "
                     f"factor of {egilme['safety_factor']:.2f}; the target "
                     f"is {basis['sf']:g}")
            led.checks['mount'] = dict(block, ok=False, reason=neden)
            led.skip(*_ROW, 'fit_failed', neden, fields=['L12-dome'])
            return led.result()
    x_seat = contour_x(contour, r_s)
    foot = [[x, r] for x, r in contour if bore + 1e-9 < r < r_s - 1e-9]
    foot = [[contour_x(contour, bore), bore]] + foot + [[x_seat, r_s]]
    curved = max(x for x, _r in foot) - min(x for x, _r in foot) > 1e-6

    fn = 'hrma.analysis.part_mount.design_mount'
    x_low = x_seat - d['stub_height_mm']            # flanşın alt yüzü
    x_top = x_low - d['flange_thickness_mm']
    r_o = d['outer_r']
    # Gövde ve flanş iki dönel kesit; delikler yalnız flanşta olduğu için
    # (plan hacmi delik x parça boyu sayar) iki parça olarak yazılır.
    led.revolve(
        'L13-stub', 'mount_stub', '10_case', 'mount', 'structural', mat,
        [[x_low, bore]] + (foot if curved else [foot[0], foot[-1]])
        + [[x_low, r_s]],
        {'wall_thickness_mm': led.calc(
            d['stub_wall_mm'], 'mount_stub', fn,
            f"N = {d['axial_n']:.0f} N, V = {d['lateral_n']:.0f} N, M = "
            f"{d['root_moment_n_mm'] / 1e3:.0f} N m at the root"),
         'height_mm': led.rule(d['stub_height_mm'], 'MOUNT_NUT_ACCESS_RULE'),
         'bore_diameter_mm': led.rule(2.0 * bore, 'MOUNT_FLOW_THROUGH_RULE')},
        declared=['joined to the head by a full-penetration weld or machined '
                  'in one piece; no bolt hole enters the pressure boundary',
                  'the thrust pushes against the chamber pressure on the '
                  'head; that relief is NOT credited',
                  head_bending_note(kafa)]
        if halka is None else [
            'welded to the front face of the dome flange: ' + (
                weak_head_reason(kafa) if zayif else
                'the inlets leave no room for the stub between them and the '
                'weld in the flange bore') + '; no bolt hole enters the '
            'pressure boundary',
            'the flange is checked as a free annular plate held at the bolt '
            'circle under this ring load; the stiffness of the dome and the '
            'pressure relief are NOT credited'],
        tags={i + 1: (f"MATING_{seat['id']}",)
              for i in range(len(foot) - 1 if curved else 1)},
        extra={'joins': seat['id'], 'joint_method': 'full_penetration',
               'joint': 'mount', 'interfaces': [
                   {'kind': 'full_penetration_weld', 'with': seat['id']}]})
    led.revolve(
        'L13', 'mount_gimbal_flange', '10_case', 'mount', 'structural', mat,
        pr.rect(x_top, x_low, bore, r_o),
        {'thickness_mm': led.calc(
            d['flange_thickness_mm'], 'mount_flange', fn,
            'cantilever from the stub wall to the bolt circle'),
         'outer_diameter_mm': led.rule(2.0 * r_o, 'FLANGE_EDGE_RULE'),
         'bolt_circle_diameter_mm': led.rule(2.0 * d['bolt_circle_r'],
                                             'BOLT_CIRCLE_RULE'),
         'bolt_hole_diameter_mm': led.standard(d['hole_d'], 'ISO273', fn),
         'bolt_count': led.calc(d['count'], 'mount_flange', fn,
                                'bolt tension from the moment and slip of '
                                'the faying face')},
        declared=['the gimbal block, pivot, actuators and their bolts are on '
                  'the vehicle side and are not drawn'],
        holes=[{'circuit': 'mount_bolts', 'n': d['count'],
                'd_mm': d['hole_d'], 'ring_r_mm': d['bolt_circle_r'],
                'count_field': None, 'diameter_field': 'ISO 273 medium'}],
        tags={1: ('BOLT_BEARING',)},
        extra={'joins': 'L13-stub', 'joint_method': 'integral',
               'joint': 'mount', 'interfaces': [
                   {'kind': 'full_penetration_weld', 'with': 'L13-stub'}]})
    sfs = d['safety_factors']
    if halka is None and kafa['ok'] is not None:
        sfs = dict(sfs, head_under_stub=kafa['safety_factor'])
    led.checks['mount'] = dict(
        block, ok=all(v is None or v >= basis['sf'] * (1.0 - 1e-9)
                      for v in sfs.values()),
        bolt_designation=f"{d['count']} x {d['size']} x "
        f"{d['bolt']['length_mm']:g} - {d['property_class']} (mating flange "
        'of equal thickness)',
        bolt_safety_factors=d['bolts']['safety_factors'],
        structural_safety_factors=sfs, bearing=d['bearing'],
        pivot_height_mm=d['pivot_height_mm'], axial_n=d['axial_n'],
        lateral_n=d['lateral_n'], root_moment_n_mm=d['root_moment_n_mm'],
        occupied_x_mm=[x_top, x_seat], occupied_r_max_mm=r_o,
        not_modelled=([] if halka is not None or kafa.get('ok') is not None
                      else ['local bending of the head under the stub ring '
                            'load: ' + kafa['reason']]) + (
                      ['inlet openings beside the stub (their metal is '
                       'replaced by the UG-37 area; the edge stress of the '
                       'opening under the stub load is not computed)']
                      if halka is None and kafa.get(
                          'model') == 'shell_edge_solution' else []) + [
                      'slew inertia moment (needs engine moment of inertia)',
                      'flexible line stiffness', 'actuator attachment lug '
                      '(needs gimbal_actuator_arm)', 'gimbal block and '
                      'vehicle thrust structure'])
    return led.result()
