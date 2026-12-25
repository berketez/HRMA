"""Katı motor ön kapak tutma birleşimi: DIN 472 segman, yuva, kasa uç halkası
(V308 parça FLANS; CAD v2 B1 §3.3, F-CAD-1) ve üç parça modülünün ortak
altyapısı (tasarım tabanı, parça kaydı, dairesel plaka çözücüsü).

Birleşimin yük yolu
-------------------
Oda basıncı kapağı öne iter: ``F = p * (pi/4) * D_conta^2``. Kapak segmana,
segman yuvanın dış yüzüne, yuva dudağı kasa uç halkasına yaslanır. Beş
yetmezlik modu ayrı ayrı sınanır; hepsi hedef emniyet katsayısını (SF, motor
yanıtından okunur) sağlamalıdır:

1. **Yuva ezilmesi**: DIN 472 tablosunun yuva kapasitesi ``F_N`` 200 MPa
   akma içindir; yuva malzemesinin akmasıyla orantılanır.
2. **Segmanın kendisi**: tablo kapasitesi ``F_R`` (keskin köşeli dayama).
3. **Dudak kesmesi**: ``tau = F / (pi * d2 * n)`` <= 0,577 sigma_y / SF
   (von Mises kesme akması).
4. **Yuva arkasında kalan kasa eti**: eksenel çekme + kaçıklık eğilmesi,
   ``sigma = f/t + 6 f e / t^2`` (f: birim çevre başına yük, e: segman temas
   yarıçapı ile kalan etin orta yarıçapı arası). Eğilmenin tamamı bu kesite
   verilir (dudak serbesttir; muhafazakâr).
5. **Kapak eğilmesi**: basit mesnetli dairesel plaka, düzgün basınç,
   ``sigma = 3 (3 + nu) p a^2 / (8 t^2)`` (Roark Tablo 11.2; deponun
   ``structural_analysis._analyze_end_caps`` ile aynı bağıntı).

Segman yöntemi yalnız arayüz çapı <= 10 inç (254 mm) iken seçilir: NASA
SP-8115 (1975) §2.2.3.6 s. 73-74 ve §3.2.3.6 s. 102-103; NASA SP-8025 (1970)
§2.3.4 s. 24. Aşılırsa cıvatalı kapak kullanılır
(``part_flange_joint``).

Kullanıcıya görünen metinler İngilizce'dir.
"""

import math
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from hrma.analysis import joint_temperature
from hrma.data import fastener_tables as ft

__all__ = [
    'size_parts', 'design_basis', 'design_retained_closure',
    'forward_retention_choice', 'annular_plate', 'SNAP_RING_MAX_DIAMETER_MM',
    'hold_axially', 'axial_hold_report',
]

GENERATOR_ID = 'hrma.analysis.part_retention.size_parts'

#: Segman / vidalı bağlantının üst çapı [mm] = 10 in (SP-8115 s. 74: "cost of
#: precise tolerance control makes the snap ring prohibitive at diameters
#: above about 10 in."; SP-8025 s. 24 aynı sınır).
SNAP_RING_MAX_DIAMETER_MM = 254.0
#: Kesme akması / çekme akması (von Mises, 1/sqrt(3)).
SHEAR_YIELD_RATIO = 1.0 / math.sqrt(3.0)

# --- Yerleşim kuralları (kalınlık DEĞİL; ``LAYOUT_RULES`` satırları) -------
#: Kapağın boru alnına oturacağı omuzun en küçük radyal genişliği [mm].
CLOSURE_SHOULDER_MIN_MM = 1.0
#: Boyutlanan kalınlıkların yukarı yuvarlama adımı [mm].
THICKNESS_STEP_MM = 0.5
#: Kaynak ağzı / boyun konik açısı [derece]: NASA SP-125 s. 363 "A taper
#: angle of 25 deg is generally used for the hub portion of the flange ring".
HUB_TAPER_DEG = 25.0
#: Köşe kaynağının en küçük ayağı [mm] (ince cidarda işçilik alt sınırı).
MIN_FILLET_LEG_MM = 3.0
#: Kaynak verimi: NASA SP-125 örnek 9-2 (s. 364) "Duct weld efficiency,
#: e_w = 0.75".
WELD_EFFICIENCY = 0.75

LAYOUT_RULES: Dict[str, Dict] = {
    'CLOSURE_SHOULDER_RULE': {
        'class': 'layout',
        'constant': 'hrma.analysis.part_retention.CLOSURE_SHOULDER_MIN_MM',
        'text': ('assumed layout: the retained closure is at least 2 x 1 mm '
                 'larger than the case bore, so it stops on the case tube '
                 'end face before the ring is fitted; the ring bore is the '
                 'next DIN 472 size'),
        'parts': ('S02', 'S04', 'S01'), 'replaced_by': None},
    'HUB_TAPER_RULE': {
        'class': 'layout',
        'constant': 'hrma.analysis.part_retention.HUB_TAPER_DEG',
        'text': ('assumed layout: 25 deg hub taper (NASA SP-125 p. 363, '
                 '"generally used for the hub portion of the flange ring")'),
        'parts': ('S01', 'H01', 'L12'), 'replaced_by': None},
    'SLEEVE_OVERLAP_RULE': {
        'class': 'layout',
        'defined_at': 'hrma/analysis/part_retention.py '
                      'design_retained_closure: overlap = sqrt(R_outer t)',
        'text': ('assumed layout: the case end ring overlaps the tube by one '
                 'shell attenuation length sqrt(R t) before its taper'),
        'parts': ('S01',), 'replaced_by': None},
}

#: Karbon çeliği bağlantı elemanı (ISO 898-1 8.8/10.9/12.9, DIN 472 yay
#: çeliği): ``materials_db`` anahtarı yalnız yoğunluk ve E içindir;
#: ``bolted_joint`` aynı anahtarı kullanır. Dayanım sınıftan/tablodan gelir.
FASTENER_STEEL = {'key': 'steel', 'field': None,
                  'note': 'density and modulus only; strength comes from the '
                          'fastener standard'}
FASTENER_STAINLESS = dict(FASTENER_STEEL, key='ss_304')

#: Yöntem künyeleri (``sources{}``). ``confidence``: ``page_image`` = sayfa
#: görüntüsünden okundu; ``text_read`` = yerel metinden okundu;
#: ``page_not_verified`` = yerel kopya yok, kaynak doğrulanmadı.
SOURCES: Dict[str, Dict] = {
    'method:din472_groove': {
        'kind': 'solver',
        'text': 'groove and ring capacity from the DIN 472 table, groove '
                'capacity scaled with the yield strength of the grooved part '
                '(table value is for 200 MPa)',
        'citation': 'DIN 472 (Aspen Fasteners / Maedler K43 N79 tables)',
        'page': None, 'confidence': 'two_secondary_tables'},
    'method:ring_wall': {
        'kind': 'solver',
        'text': 'wall behind the retaining-ring groove: axial tension plus '
                'full eccentric bending, sigma = f/t + 6 f e/t^2 <= '
                'sigma_y/SF; lip shear tau = F/(pi d2 n) <= 0.577 sigma_y/SF',
        'citation': 'elementary shell equilibrium; Shigley, Mechanical '
                    'Engineering Design, 10th ed., Ch. 3 and 5 (distortion '
                    'energy)',
        'page': None, 'confidence': 'page_not_verified'},
    'method:flat_plate': {
        'kind': 'solver',
        'text': 'simply supported circular plate under uniform pressure, '
                'sigma = 3 (3 + nu) p a^2 / (8 t^2); never thinner than the '
                'published flat closure head',
        'citation': "Roark's Formulas for Stress and Strain, Table 11.2; "
                    'hrma structural_analysis._analyze_end_caps',
        'page': None, 'confidence': 'page_not_verified'},
    'method:fillet_weld': {
        'kind': 'solver',
        'text': 'fillet weld leg from throat shear tau = F/(0.707 h pi D) <= '
                '0.75 x 0.577 sigma_y/SF (weld efficiency 0.75); a '
                'heat-treated aluminium case needs its own welded strength',
        'citation': 'Shigley, Mechanical Engineering Design, 10th ed., Ch. 9 '
                    '(throat area; page not verified); weld efficiency: '
                    'NASA SP-125 sample calculation 9-2, p. 364',
        'page': '364', 'confidence': 'text_read'},
    'method:joint_choice': {
        'kind': 'solver',
        'text': 'joint type by interface diameter: snap ring considered '
                'below about 10 in, bolted joint above',
        'citation': 'NASA SP-8115 (1975) sec. 2.2.3.6 p. 73-74, sec. 3.2.3.6 '
                    'p. 102-103; NASA SP-8025 (1970) sec. 2.3.4 p. 24',
        'page': '73-74; 102-103; 24', 'confidence': 'text_read'},
}


# ---------------------------------------------------------------------------
# Küçük yardımcılar
# ---------------------------------------------------------------------------
def positive(value) -> Optional[float]:
    """Sonlu ve pozitif sayı ya da ``None`` — merkezî kapıdan
    (``input_guard``; bool sayı sayılmaz)."""
    from hrma.utils.input_guard import finite_positive
    return finite_positive(value)


def lookup(data, paths: Iterable[str]) -> Tuple[Optional[float],
                                                Optional[str]]:
    """``paths``daki ilk pozitif alan: ``(değer, yol)``. Kökler sırayla gövde
    ve ``motor_geometry``dir (``motor_assembly._ilk_alan`` ile aynı)."""
    for root in ('', 'motor_geometry'):
        node = data if not root else (data or {}).get(root)
        if not isinstance(node, dict):
            continue
        for path in paths:
            cur = node
            for key in path.split('.'):
                cur = cur.get(key) if isinstance(cur, dict) else None
            v = positive(cur)
            if v is not None:
                return v, (f'{root}.{path}' if root else path)
    return None, None


def lookup_raw(data, path: str):
    """``path`` alanının ham değeri (gövde, sonra ``motor_geometry``)."""
    for root in ('', 'motor_geometry'):
        cur = data if not root else (data or {}).get(root)
        for key in path.split('.'):
            cur = cur.get(key) if isinstance(cur, dict) else None
        if cur is not None:
            return cur
    return None


def ceil_step(value: float, step: float = THICKNESS_STEP_MM) -> float:
    """``value``yu ``step`` katına YUKARI yuvarlar (kayan nokta payıyla)."""
    return math.ceil(value / step - 1e-9) * step


def rect(x0, x1, r0, r1) -> List[List[float]]:
    """[x0, x1] x [r0, r1] kapalı r–z profili (saat yönü tersi)."""
    return [[float(x0), float(r0)], [float(x1), float(r0)],
            [float(x1), float(r1)], [float(x0), float(r1)]]


# ---------------------------------------------------------------------------
# Parça kaydı (B1 §2.3)
# ---------------------------------------------------------------------------
class Ledger:
    """Parça, çizilmeyen, künye ve denetim listelerini toplar.

    ``sources`` yalnız KULLANILAN künyeleri taşır (D4). Künye kimliği
    ``motor_assembly._kunye`` ile aynı biçimdedir: ``standard:<tablo>``,
    ``rule:<kural>``, ``solver:<alan>``, ``user:<alan>``; yöntem künyeleri
    ``method:<ad>``.
    """

    def __init__(self, motor_type: str, method_sources: Dict,
                 rules: Dict, generator: str):
        self.motor_type = motor_type
        self.generator = generator
        self._methods = method_sources
        self._rules = rules
        self.parts: List[Dict] = []
        self.not_modelled: List[Dict] = []
        self.checks: Dict = {}
        self.sources: Dict = {}

    # -- ölçüler ------------------------------------------------------------
    def _bind(self, src: Dict, record: Dict, kid: str) -> Dict:
        self.sources.setdefault(kid, record)
        src['kunye_id'] = kid
        return src

    def calc(self, value: float, method: str, function: str,
             basis: str) -> Dict:
        """Bu kulvarın hesapladığı ölçü (``solver`` türü)."""
        kid = f'method:{method}'
        src = {'kind': 'solver', 'function': function, 'basis': basis}
        return {'value': float(value),
                'source': self._bind(src, dict(self._methods[kid]), kid)}

    def field(self, value: float, path: str, kind: str = 'solver') -> Dict:
        """Motor yanıtından okunan ölçü."""
        kid = f'{kind}:{path}'
        src = {'kind': kind, 'field': path}
        return {'value': float(value), 'source': self._bind(src, {
            'kind': kind, 'text': f'solver response field {path}'
            if kind == 'solver' else f'user input field {path}',
            'citation': path, 'page': None,
            'confidence': 'published_field'}, kid)}

    def standard(self, value: float, table: str, selected_by: str) -> Dict:
        kid = f'standard:{table}'
        src = {'kind': 'standard', 'table': table, 'standard': table,
               'selected_by': selected_by}
        return {'value': float(value), 'source': self._bind(
            src, dict(ft.STANDARD_TABLES[table], kind='standard'), kid)}

    def rule(self, value: float, rule: str) -> Dict:
        kid = f'rule:{rule}'
        row = self._rules[rule]
        src = {'kind': 'assumed', 'rule': rule}
        return {'value': float(value), 'source': self._bind(src, {
            'kind': 'assumed', 'text': row['text'],
            'citation': row.get('constant') or row.get('defined_at'),
            'page': None, 'confidence': 'declared_rule'}, kid)}

    # -- parçalar -----------------------------------------------------------
    def revolve(self, pid, name, group, role, cls, material, profile, dims,
                declared=(), holes=None, tags=None, extra=None) -> Dict:
        from hrma.export.motor_assembly import (NON_LOAD_BEARING_CLASSES,
                                                PROFILE_AXES, ROLE_COLORS,
                                                part_volume_mm3)
        prof = [[float(x), float(r)] for x, r in profile]
        edge_tags = [sorted((tags or {}).get(i, ())) for i in
                     range(len(prof))]
        geo = {'kind': 'revolve', 'profile_axes': list(PROFILE_AXES),
               'profile_rz_mm': prof, 'edge_tags': edge_tags}
        if holes:
            geo['holes'] = holes
        xs, rs = [p[0] for p in prof], [p[1] for p in prof]
        rec = {'id': pid, 'name': name, 'group': group, 'role': role,
               'class': cls,
               'load_bearing': cls not in NON_LOAD_BEARING_CLASSES,
               'material': material, 'color': ROLE_COLORS[role],
               'drawn': True, 'geometry': geo, 'dims': dims,
               'face_tags': _face_tags(edge_tags),
               'bbox_mm': {'x_mm': [min(xs), max(xs)],
                           'r_mm': [min(rs), max(rs)]},
               'declared': list(declared)}
        if extra:
            rec.update(extra)
        rec['volume_mm3'] = part_volume_mm3(rec)
        self.parts.append(rec)
        return rec

    def standard_part(self, pid, name, standard, table, designation,
                      dimensions, placement, dims, joint, declared=(),
                      material=None, extra=None) -> Dict:
        """``standard_part`` kaydı (B1 §2.4).

        ``dimensions``: kurucunun okuyacağı tablo ölçüleri
        (``geometry.dimensions_mm``). ``placement``: ``{x_mm, ring_r_mm,
        count, phase_deg, direction}``; ``x_mm`` oturma yüzü (cıvatada baş
        altı, somun ve pulda ilk yüz, segmanda orta düzlem), ``direction``
        gövdenin uzandığı yön. Açı kuralı ``cad_solids.HOLE_ANGLE_RULE``.
        """
        from hrma.export.motor_assembly import ROLE_COLORS
        solids = standard_solids(standard, dimensions)
        r_part = max(q['radius_mm'] for q in solids)
        xs, rs, count = [], [], 0
        for pl in placement:
            s = {'+x': 1.0, '-x': -1.0}.get(pl.get('direction'), 1.0)
            for q in solids:
                xs += [pl['x_mm'] + s * q['s0_mm'],
                       pl['x_mm'] + s * q['s1_mm']]
            r = pl['ring_r_mm']
            rs += [r - r_part, r + r_part] if r > 0.0 else [
                min(q['bore_radius_mm'] for q in solids), r_part]
            count += pl.get('count', 1)
        rec = {
            'id': pid, 'name': name, 'group': '60_fasteners',
            'role': 'fastener', 'class': 'fastener', 'load_bearing': True,
            'material': None if material is None else dict(material),
            'color': ROLE_COLORS['fastener'], 'drawn': True,
            'geometry': {'kind': 'standard_part', 'standard': standard,
                         'designation': designation, 'table_ref': table,
                         'dimensions_mm': dict(dimensions),
                         'placement': placement},
            'dims': dims, 'face_tags': {},
            'bbox_mm': {'x_mm': [min(xs), max(xs)],
                        'r_mm': [min(rs), max(rs)]},
            'declared': list(declared), 'count': count, 'joint': joint,
            'volume_mm3': count * sum(
                (q['s1_mm'] - q['s0_mm']) * (q['area_mm2']
                                             - math.pi
                                             * q['bore_radius_mm'] ** 2)
                for q in solids)}
        if extra:
            rec.update(extra)
        self.parts.append(rec)
        return rec

    def _shape(self, pid, name, role, cls, material, geometry, box, dims,
               volume, joint, declared, extra=None) -> Dict:
        from hrma.export.motor_assembly import ROLE_COLORS
        rec = {'id': pid, 'name': name, 'group': '10_case', 'role': role,
               'class': cls, 'load_bearing': True, 'material': material,
               'color': ROLE_COLORS[role], 'drawn': True,
               'geometry': geometry, 'dims': dims, 'face_tags': {},
               'bbox_mm': {'x_mm': [min(box[0]), max(box[0])],
                           'r_mm': [min(box[1]), max(box[1])]},
               'declared': list(declared), 'joint': joint,
               'volume_mm3': volume}
        if extra:
            rec.update(extra)
        self.parts.append(rec)
        return rec

    def weld_bead(self, pid, name, between, material, leg, x, r, leg_x,
                  function, load_n, joint) -> Dict:
        """Köşe kaynağı (B1 §2.4 ``weld_bead``): dik köşesi ``(x, r)``,
        eşit ayaklar ``leg_x`` yönünde ve dışa; boğaz = 0,707 ayak."""
        v = math.pi * leg ** 2 * (r + leg / 3.0)   # Pappus: A = h^2/2
        return self._shape(
            pid, name, 'flange', 'structural', material,
            {'kind': 'weld_bead', 'between': list(between), 'type': 'fillet',
             'throat_mm': math.sqrt(0.5) * leg, 'x_mm': float(x),
             'r_mm': float(r), 'leg_x': leg_x, 'leg_r': 1, 'edge_tags': []},
            ([x, x + leg_x * leg], [r, r + leg]),
            {'leg_mm': self.calc(leg, 'fillet_weld', function, 'throat shear '
                                 f'under the full load {load_n:.0f} N')},
            v, joint, ['fillet weld, equal legs; throat = 0.707 x leg'],
            {'joins': between[0], 'joint_method': 'fillet_weld'})

    def skip(self, pid, name, group, role, cls, reason_code, reason,
             fields=(), replaced_by=None, kind='not_modelled',
             extra=None) -> Dict:
        rec = {'id': pid, 'name': name, 'group': group, 'role': role,
               'class': cls, 'kind': kind, 'reason_code': reason_code,
               'reason': reason, 'fields_looked_for': list(fields)}
        if replaced_by:
            rec['replaced_by'] = replaced_by
        if extra:
            rec.update(extra)
        self.not_modelled.append(rec)
        return rec

    def result(self) -> Dict:
        used = set()
        for p in self.parts:
            for d in p['dims'].values():
                used.add(d['source']['kunye_id'])
        return {'generator': self.generator, 'motor_type': self.motor_type,
                'parts': self.parts, 'not_modelled': self.not_modelled,
                'sources': {k: self.sources[k] for k in sorted(used)},
                'checks': self.checks}


def standard_solids(standard: str, o: Dict) -> List[Dict]:
    """Standart parçanın eksen boyunca dilimleri: ``s0``…``s1`` (oturma
    yüzünden), kesit alanı, çevrel yarıçap, delik yarıçapı."""
    def hexagon(a, b, flats, bore=0.0):
        return {'s0_mm': a, 's1_mm': b, 'bore_radius_mm': bore / 2.0,
                'area_mm2': math.sqrt(3.0) / 2.0 * flats ** 2,
                'radius_mm': flats / math.sqrt(3.0)}

    def round_(a, b, d, bore=0.0):
        return {'s0_mm': a, 's1_mm': b, 'bore_radius_mm': bore / 2.0,
                'area_mm2': math.pi / 4.0 * d ** 2, 'radius_mm': d / 2.0}
    if standard in ('ISO 4014', 'ISO 4017'):
        return [hexagon(-o['head_height_mm'], 0.0, o['across_flats_mm']),
                round_(0.0, o['length_mm'], o['nominal_diameter_mm'])]
    if standard == 'ISO 4032':
        return [hexagon(0.0, o['height_mm'], o['across_flats_mm'],
                        o['nominal_diameter_mm'])]
    if standard == 'ISO 7089':
        return [round_(0.0, o['thickness_mm'], o['outer_diameter_mm'],
                       o['inner_diameter_mm'])]
    if standard == 'DIN 472':
        t = o['thickness_mm'] / 2.0
        return [round_(-t, t, o['outer_diameter_mm'],
                       o['inner_diameter_mm'])]
    raise ValueError(f'no solid description for standard {standard!r}')


def _face_tags(edge_tags: Sequence[Sequence[str]]) -> Dict[str, List[int]]:
    out: Dict[str, List[int]] = {}
    for i, tags in enumerate(edge_tags):
        for t in tags:
            out.setdefault(t, []).append(i)
    return {t: out[t] for t in sorted(out)}


# ---------------------------------------------------------------------------
# Tasarım tabanı (motor yanıtı + bugünkü plan / ``context``)
# ---------------------------------------------------------------------------
PRESSURE_FIELDS = (
    'structural_analysis.end_cap_analysis.design_pressure_bar',
    'structural_analysis.design_parameters.design_pressure')
SF_FIELDS = (
    'structural_analysis.end_cap_analysis.design_safety_factor_target',
    'structural_analysis.chamber_analysis.design_safety_factor_target',
    'structural_analysis.case_analysis.design_safety_factor')
CASE_YIELD_FIELDS = (
    'structural_analysis.case_analysis.yield_strength_mpa',
    'structural_analysis.chamber_analysis.yield_strength_used_MPa',
    'structural_analysis.chamber_structure.yield_strength_at_wall_temp')
HEAD_YIELD_FIELDS = (
    'structural_analysis.end_cap_analysis.yield_strength_used_MPa',)
CASE_IDS = {'solid': 'S01', 'hybrid': 'H01', 'liquid': 'L05'}
HEAD_IDS = {'solid': 'S02', 'hybrid': 'H02', 'liquid': 'L16'}
NOZZLE_IDS = {'solid': 'S09', 'hybrid': 'H10', 'liquid': 'L10'}


def _material_data(key: Optional[str]) -> Optional[Dict]:
    """Merkezî malzeme kaydı ya da ``None`` (bilinmeyen anahtar)."""
    if not isinstance(key, str):
        return None
    from hrma.data.materials_db import get_material
    try:
        return get_material(key)
    except Exception:  # bilinmeyen malzeme adı: uydurulmaz, eksik sayılır
        return None


#: ``revolve_curve`` yayının örnek sayısı (yalnız komşu yüzü okumak için).
ARC_SAMPLES = 48


def _arc(p, q, w) -> List[Tuple[float, float]]:
    """Üç noktadan geçen yayın örnekleri (uçlar dahil)."""
    (ax, ay), (bx, by), (cx, cy) = p, q, w
    d = 2.0 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:
        return [p, q, w]
    a2, b2, c2 = ax * ax + ay * ay, bx * bx + by * by, cx * cx + cy * cy
    ux = (a2 * (by - cy) + b2 * (cy - ay) + c2 * (ay - by)) / d
    uy = (a2 * (cx - bx) + b2 * (ax - cx) + c2 * (bx - ax)) / d
    r = math.hypot(ax - ux, ay - uy)
    t0, tm, t1 = (math.atan2(y - uy, x - ux) for x, y in (p, q, w))
    turn = 2.0 * math.pi
    span = (t1 - t0) % turn
    if (tm - t0) % turn > span:
        span -= turn
    pts = [(ux + r * math.cos(t0 + span * i / ARC_SAMPLES),
            uy + r * math.sin(t0 + span * i / ARC_SAMPLES))
           for i in range(ARC_SAMPLES + 1)]
    return [p] + pts[1:-1] + [w]


def profile_points(geometry) -> Optional[List[Tuple[float, float]]]:
    """Dönel parçanın kapalı kesit noktaları: ``profile_rz_mm`` ya da
    ``revolve_curve`` parçaları (yay örneklenir, eğri interpolasyon
    noktalarıyla okunur). Dönel değilse ``None``."""
    geo = geometry if isinstance(geometry, dict) else {}
    prof = geo.get('profile_rz_mm')
    if isinstance(prof, list) and len(prof) >= 3:
        return [(float(x), float(r)) for x, r in prof]
    pts: List[Tuple[float, float]] = []
    for seg in geo.get('segments') or ():
        p = [(float(x), float(r)) for x, r in seg.get('points') or ()]
        if seg.get('type') == 'arc' and len(p) == 3:
            p = _arc(*p)
        pts.extend(p[:-1])
    return pts if len(pts) >= 3 else None


def is_curved(geometry) -> bool:
    """Kaydın gerçek kenarı eğri mi (nokta zinciri onun kirişleri mi)?"""
    geo = geometry if isinstance(geometry, dict) else {}
    return bool(geo.get('curve_segments')
                or geo.get('kind') == 'revolve_curve')


def chord_sagitta(chain: Sequence[Tuple[float, float]]) -> float:
    """Zincirin kirişleriyle gerçek eğri arasındaki en büyük ok (komşu
    kirişlerin dönme açısından: ``s = (L/2) tan(theta/4)``)."""
    worst = 0.0
    for a, b, c in zip(chain, chain[1:], chain[2:]):
        u, v = (b[0] - a[0], b[1] - a[1]), (c[0] - b[0], c[1] - b[1])
        turn = abs(math.atan2(u[0] * v[1] - u[1] * v[0],
                              u[0] * v[0] + u[1] * v[1]))
        if turn < math.pi / 6.0:                # köşe değil, eğri
            worst = max(worst, 0.5 * max(math.hypot(*u), math.hypot(*v))
                        * math.tan(turn / 4.0))
    return worst


def clear_of_curve(chain: Sequence[Tuple[float, float]]) \
        -> List[Tuple[float, float]]:
    """Zinciri, gerçek eğrinin DIŞINDA kalacak kadar yarıçapça büyütür:
    kiriş oku yüzeyin normaliyledir, yarıçapa ``s sqrt(1 + (dr/dx)^2)``
    olarak geçer (dik kenarda 10 katla sınırlı)."""
    s, n = chord_sagitta(chain), len(chain)
    out = []
    for i, (x, r) in enumerate(chain):
        k = 1.0
        for j in (i, i + 1):
            if 0 < j < n:
                dx = chain[j][0] - chain[j - 1][0]
                dr = chain[j][1] - chain[j - 1][1]
                k = max(k, 10.0 if abs(dr) >= 10.0 * abs(dx)
                        else math.hypot(1.0, dr / dx))
        out.append((x, r + s * min(k, 10.0)))
    return out


def _outer_chain(profile) -> List[Tuple[float, float]]:
    """Kapalı r–z profilinin dış kenar zinciri (x artan)."""
    pts = [(float(x), float(r)) for x, r in profile]
    n = len(pts)
    x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts)
    a = max((i for i in range(n) if pts[i][0] == x0), key=lambda i: pts[i][1])
    b = max((i for i in range(n) if pts[i][0] == x1), key=lambda i: pts[i][1])

    def walk(step):
        out, i = [pts[a]], a
        while i != b:
            i = (i + step) % n
            out.append(pts[i])
        return out
    one, two = walk(1), walk(-1)

    def mean_r(chain):
        length = sum(math.dist(p, q) for p, q in zip(chain, chain[1:]))
        area = sum(math.dist(p, q) * (p[1] + q[1]) / 2.0
                   for p, q in zip(chain, chain[1:]))
        return area / length if length else 0.0
    return one if mean_r(one) >= mean_r(two) else two


def context_records(context) -> Dict[str, Dict]:
    """``context``teki parça kayıtları: ``{'parts': [...]}``, kayıt listesi
    ya da ``{kimlik: kayıt}`` (öteki parça modülleriyle aynı biçimler)."""
    if isinstance(context, dict):
        raw = context['parts'] if isinstance(
            context.get('parts'), (list, tuple)) else list(context.values())
    elif isinstance(context, (list, tuple)):
        raw = context
    else:
        raw = ()
    return {p['id']: p for p in raw if isinstance(p, dict)
            and isinstance(p.get('id'), str) and isinstance(
                p.get('bbox_mm'), dict)}


def design_basis(motor_data, motor_type: str,
                 context=None) -> Dict:
    """Birleşim hesaplarının ortak girdisi.

    Döner ``{'missing': [alan adları], ...}``. ``missing`` boş değilse
    hiçbir parça boyutlandırılmaz; sayı uydurulmaz. Yüzler (boru, kapak,
    lüle) ``context['parts']``tan, orada yoksa bugünkü plandan
    (``motor_assembly.build_plan``) okunur.
    """
    from hrma.constants import MOTOR_TYPES
    if motor_type not in MOTOR_TYPES:
        raise ValueError(f'motor_type must be one of {list(MOTOR_TYPES)}; '
                         f'received {motor_type!r}')
    md = motor_data if isinstance(motor_data, dict) else {}
    given = context_records(context)
    plan_parts: Dict[str, Dict] = {}
    ids = (CASE_IDS[motor_type], HEAD_IDS[motor_type], NOZZLE_IDS[motor_type])
    readable = isinstance(md.get('structural_analysis') or {}, dict)
    if readable and not all(i in given for i in ids):
        from hrma.export.motor_assembly import build_plan
        plan = build_plan(md, motor_type)
        plan_parts = {p['id']: p for p in plan['parts']}
    if any((given.get(i) or {}).get('geometry', {}).get('kind')
           == 'channel_array' for i in ids):
        # Kanallı astar tek parça çizilince kamara borusu artık L05 + L07'dir.
        # Birleşimin yapısal görünüşü yine cidar yığını olan borudur.
        from hrma.export.motor_assembly import build_plan
        plan_parts = {p['id']: p for p in build_plan(md, motor_type)['parts']}
        given = {i: p for i, p in given.items() if i not in ids}
    pick = {i: given.get(i) or plan_parts.get(i) for i in ids}
    case, head, nozzle = (pick[i] for i in ids)

    b: Dict = {'motor_type': motor_type, 'missing': [], 'fields': {},
               'context_parts': given}
    p_bar, f = lookup(md, PRESSURE_FIELDS)
    b['p_mpa'], b['fields']['pressure'] = (
        None if p_bar is None else p_bar / 10.0), f
    if p_bar is None:
        b['missing'].append(PRESSURE_FIELDS[0])
    b['sf'], b['fields']['sf'] = lookup(md, SF_FIELDS)
    if b['sf'] is None:
        b['missing'].append(SF_FIELDS[0])
    b['case_yield'], b['fields']['case_yield'] = lookup(md, CASE_YIELD_FIELDS)
    if b['case_yield'] is None:
        b['missing'].append({'solid': CASE_YIELD_FIELDS[0],
                             'hybrid': CASE_YIELD_FIELDS[1],
                             'liquid': CASE_YIELD_FIELDS[2]}[motor_type])
    b['head_yield'], b['fields']['head_yield'] = lookup(md, HEAD_YIELD_FIELDS)
    b['poisson'], _ = lookup(
        md, ('structural_analysis.end_cap_analysis.poisson_ratio',))

    if case is None:
        b['missing'].append('chamber_length / chamber_diameter / wall '
                            f'thickness (part {ids[0]} is not placed)')
    else:
        r0, r1 = case['bbox_mm']['r_mm']
        x0, x1 = case['bbox_mm']['x_mm']
        b.update(r_bore=r0, r_tube=r1, wall=r1 - r0, x_fwd=x0, x_aft=x1)
        mat = case.get('material') or {}
        b['case_material'] = case.get('material')
        # Gövde kaydı kendi hesabının dayanımını taşıyorsa (ablatif kabuk:
        # astarın arkasında soğuk) o; yanıtın kamara akması astarsız sıcak
        # cidar sıcaklığındadır ve o kabuğa uygulanmaz.
        kendi = positive((case.get('safety') or {}).get(
            'yield_strength_MPa'))
        if motor_type == 'liquid' and kendi is not None:
            b['case_yield'] = kendi
            b['fields']['case_yield'] = f'{ids[0]}.safety.yield_strength_MPa'
            b['missing'] = [n for n in b['missing']
                            if n != CASE_YIELD_FIELDS[2]]
        b['case_props'] = _material_data(mat.get('key'))
        if b['case_props'] is None:
            b['missing'].append(f'material key of part {ids[0]} (known to '
                                'materials_db)')
        # Kaynak yükünü taşıyan katman: çift katmanlı rejeneratif cidarda
        # yalnız dış kabuk (closeout); aradaki kanal katmanı yük taşımaz.
        b['load_wall'], b['fields']['load_wall'] = b['wall'], None
        layers = lookup_raw(
            md, 'structural_analysis.chamber_structure.wall_layers')
        for i, layer in enumerate(layers if isinstance(layers, list) else ()):
            if isinstance(layer, dict) and layer.get('role') == 'closeout' \
                    and positive(layer.get('thickness_mm')):
                # SAYI/K13: kaynak hazne kesitindedir; kabuk orada incedir.
                alan = ('chamber_thickness_mm' if positive(layer.get(
                    'chamber_thickness_mm')) else 'thickness_mm')
                b['load_wall'] = float(layer[alan])
                b['fields']['load_wall'] = (
                    'structural_analysis.chamber_structure.wall_layers'
                    f'[{i}].{alan}')
    if head is None:
        b['missing'].append('structural_analysis.end_cap_analysis'
                            '.flat_head_thickness')
    else:
        b['head_thickness'] = head['bbox_mm']['x_mm'][1] \
            - head['bbox_mm']['x_mm'][0]
        b['head_material'] = head.get('material') or b.get('case_material')
        b['head_props'] = _material_data((b['head_material'] or {})
                                         .get('key'))
        if motor_type == 'liquid' and b['head_props'] is not None \
                and 'L01' in given:
            # V310/T3: sıvıda düz kapak enjektör plakasının ARKASINDADIR;
            # gazı plaka görür, kapağı itici ıslatır. Plakanın sıcak yüz
            # dayanımı kapağa uygulanmaz (kubbede zaten böyleydi).
            soguk = joint_temperature.closure_yield_mpa(
                motor_data, b['head_props'])
            if soguk is not None:
                b['head_yield'] = soguk
                b['fields']['head_yield'] = (
                    joint_temperature.FIELD + '.head_closure')
        if b['head_yield'] is None:
            b['missing'].append(HEAD_YIELD_FIELDS[0])
        if b['head_props'] is None:
            b['missing'].append(f'material key of part {ids[1]} (known to '
                                'materials_db)')
        elif b['poisson'] is None:
            b['poisson'] = float(b['head_props'].get('poisson_ratio') or 0.3)
    if nozzle is not None:
        pts = profile_points(nozzle.get('geometry'))
        chain = _outer_chain(pts) if pts else None
        b['nozzle_chain'] = chain
        b['nozzle_curved'] = is_curved(nozzle.get('geometry'))
        b['nozzle_material'] = nozzle.get('material')
        b['nozzle_wall'] = positive(((nozzle.get('dims') or {}).get(
            'wall_thickness_mm') or {}).get('value'))
    if b['missing']:
        return b
    b['case_allowable'] = b['case_yield'] / b['sf']
    b['head_allowable'] = (b['head_yield'] or 0.0) / b['sf'] or None
    return b


def skip_all(led: Ledger, rows, basis: Dict) -> Dict:
    """Taban eksikse bütün parçalar adıyla çizilmez (D3)."""
    for pid, name, group, role, cls in rows:
        led.skip(pid, name, group, role, cls, 'field_missing',
                 'the joint cannot be sized; missing: '
                 + '; '.join(basis['missing'])
                 + ' (no value is assumed in its place)',
                 fields=basis['missing'])
    return led.result()


# ---------------------------------------------------------------------------
# Dairesel / delikli plaka (Kirchhoff, dönel simetrik)
# ---------------------------------------------------------------------------
def annular_plate(outer_r: float, inner_r: float, support_r: float,
                  thickness: float, nu: float, line_load_n: float = 0.0,
                  load_r: float = 0.0, pressure_mpa: float = 0.0,
                  pressure_r: float = 0.0, samples: int = 40) -> Dict:
    """İnce plaka çözümü: iç ve dış kenar serbest, ``support_r``de basit
    halka mesnet; ``load_r``de toplam ``line_load_n`` halka yükü ve/veya
    iç kenardan ``pressure_r``ye kadar düzgün basınç.

    Bölge çözümü (Timoshenko & Woinowsky-Krieger, dönel plaka; D ile
    çarpılmış eğim ``psi = D * dw/dr``), Q = V(r)/(2 pi r):
        psi = V0 r (2 ln r - 1)/(8 pi) + p r^3/16 + C1 r/2 + C2/r
        M_r = psi' + nu psi/r,   M_t = psi/r + nu psi'
    Sabitler sınır (serbest kenarda M_r = 0) ve sürekliliklerden (psi, psi')
    doğrusal sistemle bulunur. Dolu plakada (inner_r = 0) C2 = 0.

    Döner ``{'stress_max_mpa', 'radius_of_max_mm', 'm_r', 'm_t'}``;
    gerilme ``6 M / t^2``. Birimler mm, N, MPa.
    """
    cuts = {inner_r, outer_r}
    for r in (support_r, load_r if line_load_n else None,
              pressure_r if pressure_mpa else None):
        if r is not None and inner_r < r < outer_r:
            cuts.add(r)
    # Eğrilik logaritmik tekil: çok ince bölge doğrusal sistemi bozar.
    edges = sorted(cuts)
    if len(edges) < 2 or edges[-1] - edges[0] <= 0.0 or thickness <= 0.0:
        raise ValueError('annular_plate needs outer_r > inner_r and a '
                         'positive thickness')
    regions = list(zip(edges, edges[1:]))
    n = len(regions)
    total = line_load_n + pressure_mpa * math.pi * (
        max(pressure_r, inner_r) ** 2 - inner_r ** 2)

    def shear(i):
        """Bölgede V(r) = V0 + pi p r^2 katsayıları."""
        a, c = regions[i]
        mid = 0.5 * (a + c)
        v0, p = 0.0, 0.0
        if line_load_n and load_r <= mid:
            v0 += line_load_n
        if pressure_mpa:
            if mid < pressure_r:
                p = pressure_mpa
                v0 -= pressure_mpa * math.pi * inner_r ** 2
            else:
                v0 += pressure_mpa * math.pi * (pressure_r ** 2
                                                - inner_r ** 2)
        if support_r <= mid:
            v0 -= total
        return v0, p

    def particular(i, r):
        v0, p = shear(i)
        if r == 0.0:
            return 0.0, 0.0
        psi = v0 * r * (2.0 * math.log(r) - 1.0) / (8.0 * math.pi) \
            + p * r ** 3 / 16.0
        d = v0 * (2.0 * math.log(r) + 1.0) / (8.0 * math.pi) \
            + 3.0 * p * r ** 2 / 16.0
        return psi, d

    A, y = np.zeros((2 * n, 2 * n)), np.zeros(2 * n)
    row = 0

    def add_mr_zero(i, r):
        nonlocal row
        psi, d = particular(i, r)
        A[row, 2 * i] = 0.5 * (1.0 + nu)
        A[row, 2 * i + 1] = -(1.0 - nu) / r ** 2
        y[row] = -(d + nu * psi / r)
        row += 1
    if inner_r > 0.0:
        add_mr_zero(0, inner_r)
    else:
        A[row, 1] = 1.0
        row += 1
    for i in range(n - 1):
        r = regions[i][1]
        (p1, d1), (p2, d2) = particular(i, r), particular(i + 1, r)
        A[row, 2 * i:2 * i + 4] = (r / 2.0, 1.0 / r, -r / 2.0, -1.0 / r)
        y[row] = p2 - p1
        A[row + 1, 2 * i:2 * i + 4] = (0.5, -1.0 / r ** 2, -0.5,
                                       1.0 / r ** 2)
        y[row + 1] = d2 - d1
        row += 2
    add_mr_zero(n - 1, outer_r)
    # Satır ölçekleme: r'nin karesiyle değişen katsayılar.
    scale = np.max(np.abs(A), axis=1)
    c = np.linalg.solve(A / scale[:, None], y / scale)
    best = (0.0, inner_r, 0.0, 0.0)
    for i, (a, b_) in enumerate(regions):
        for k in range(samples + 1):
            r = a + (b_ - a) * k / samples
            psi, d = particular(i, r)
            if r == 0.0:
                ratio = d_tot = 0.5 * c[2 * i]
            else:
                ratio = (psi + c[2 * i] * r / 2.0 + c[2 * i + 1] / r) / r
                d_tot = d + 0.5 * c[2 * i] - c[2 * i + 1] / r ** 2
            mr, mt = d_tot + nu * ratio, ratio + nu * d_tot
            m = max(abs(mr), abs(mt))
            if m > best[0]:
                best = (m, r, mr, mt)
    return {'stress_max_mpa': 6.0 * best[0] / thickness ** 2,
            'radius_of_max_mm': best[1], 'm_r': best[2], 'm_t': best[3]}


def fillet_leg_mm(force_n: float, weld_diameter_mm: float,
                  allowable_mpa: float) -> float:
    """Köşe kaynağının gereken ayağı: ``h = F / (0,707 * 0,75 * 0,577 * S *
    pi * D)`` (Shigley Böl. 9 boğaz kesmesi, SP-125 kaynak verimi)."""
    return force_n / weld_capacity_n(1.0, weld_diameter_mm, allowable_mpa)


def weld_capacity_n(leg_mm: float, weld_diameter_mm: float,
                    strength_mpa: float) -> float:
    """Köşe kaynağının taşıdığı eksenel yük [N] (``strength_mpa``: çekme
    dayanımı; akma verilirse akma kapasitesi)."""
    return (math.sqrt(0.5) * leg_mm * math.pi * weld_diameter_mm
            * WELD_EFFICIENCY * SHEAR_YIELD_RATIO * strength_mpa)


# ---------------------------------------------------------------------------
# Segmanla tutulan kapak
# ---------------------------------------------------------------------------
def design_retained_closure(basis: Dict) -> Dict:
    """DIN 472 segmanlı ön kapak birleşimini boyutlandırır (saf sayı).

    Döner ``{'feasible': bool, 'reason': str | None, ...ölçüler ve SF'ler}``.
    """
    p, sf = basis['p_mpa'], basis['sf']
    sy, S = basis['case_yield'], basis['case_allowable']
    r_bore, r_tube = basis['r_bore'], basis['r_tube']
    min_bore = 2.0 * (r_bore + CLOSURE_SHOULDER_MIN_MM)
    out: Dict = {'feasible': False, 'reason': None,
                 'interface_diameter_limit_mm': SNAP_RING_MAX_DIAMETER_MM}
    if min_bore > SNAP_RING_MAX_DIAMETER_MM:
        out['reason'] = ('interface diameter above the 10 in (254 mm) limit '
                         'for snap-ring joints (NASA SP-8115 p. 74, SP-8025 '
                         'p. 24)')
        return out
    ring = ft.retaining_ring_for_bore(min_bore)
    if ring is None:
        out['reason'] = 'no DIN 472 size covers this bore'
        return out
    if ring['d1'] - min_bore > 0.25 * min_bore:
        out['reason'] = ('the smallest DIN 472 size in the table is far '
                         'larger than this bore')
        return out
    d1, d2 = ring['d1'], ring['d2']
    force = p * math.pi / 4.0 * d1 ** 2
    # Dudak: tablo en küçüğü ya da kesmenin istediği; yukarı yuvarlanır.
    n_shear = force * sf / (SHEAR_YIELD_RATIO * sy * math.pi * d2)
    lip = ceil_step(max(ring['n'], n_shear))
    # Yuva arkası et: f/t + 6 f (g + t/2)/t^2 = S, g = segman temas
    # yarıçapından yuva dibine; f orta yarıçapta (sabit nokta).
    g = (d2 - d1) / 4.0
    t = 1.0
    for _ in range(100):
        f = force / (math.pi * (d2 + t))
        # S t^2 - 4 f t - 6 f g = 0
        t_new = (4.0 * f + math.sqrt(16.0 * f * f + 24.0 * S * f * g)) \
            / (2.0 * S)
        if abs(t_new - t) < 1e-12:
            break
        t = t_new
    outer_r = ceil_step(max(d2 / 2.0 + t, r_tube + MIN_FILLET_LEG_MM))
    wall = outer_r - d2 / 2.0
    f = force / (math.pi * (d2 + wall))
    wall_stress = f / wall + 6.0 * f * (g + wall / 2.0) / wall ** 2
    a = d1 / 2.0
    nu = basis['poisson']
    S_head = basis['head_allowable']
    head_req = a * math.sqrt(3.0 * (3.0 + nu) * p / (8.0 * S_head))
    head_t = max(basis['head_thickness'], ceil_step(head_req)
                 if head_req > basis['head_thickness'] else 0.0)
    # Kaynak, segmanın bütün yükünü boruya geçirir (d1 üzerinden F).
    weld = ceil_step(max(MIN_FILLET_LEG_MM,
                         fillet_leg_mm(force, 2.0 * r_tube, S)))
    outer_r = max(outer_r, ceil_step(r_tube + weld))
    out.update(
        ring=ring, force_n=force, lip_mm=lip, wall_mm=wall,
        end_ring_outer_r_mm=outer_r, head_thickness_mm=head_t,
        head_thickness_required_mm=head_req, weld_leg_mm=weld,
        overlap_mm=ceil_step(math.sqrt(outer_r * (outer_r - r_bore))),
        safety_factors={
            'groove_bearing': ring['F_N_kN'] * 1e3
            * sy / ft.DIN472_GROOVE_REFERENCE_YIELD_MPA / force,
            'retaining_ring': ring['F_R_kN'] * 1e3 / force,
            'lip_shear': SHEAR_YIELD_RATIO * sy * math.pi * d2 * lip / force,
            'wall_behind_groove': sy / wall_stress,
            'closure_bending': basis['head_yield'] * 8.0 * head_t ** 2
            / (3.0 * (3.0 + nu) * p * a ** 2),
            'sleeve_weld_throat': weld_capacity_n(weld, 2.0 * r_tube, sy)
            / force,
        })
    weak = {k: v for k, v in out['safety_factors'].items()
            if v < sf * (1.0 - 1e-9)}
    if weak:
        out['reason'] = ('safety factor below the target '
                         f'{sf:g}: ' + ', '.join(
                             f'{k} = {v:.2f}' for k, v in sorted(
                                 weak.items())))
        return out
    out['feasible'] = True
    return out


def published_bolt_plan(motor_data) -> Dict:
    """Kullanıcının verdiği kapak cıvata planı (``closure_joint`` bloğunda
    ``bolt_count`` varsa; hesap onu reddettiyse ``requested``te durur); yoksa
    boş sözlük."""
    for root in ('closure_joint', 'structural_analysis.closure_joint',
                 'structural_analysis.closure_joint.requested',
                 'structural_analysis.assembly_integrity.closure_joint'):
        blok = lookup_raw(motor_data, root)
        if isinstance(blok, dict) and positive(blok.get('bolt_count')):
            return {'field': root, 'count': int(blok['bolt_count']),
                    'size': blok.get('bolt_size'),
                    'property_class': blok.get('property_class')}
    return {}


def forward_retention_choice(basis: Dict, context: Optional[Dict] = None,
                             user_plan: Optional[Dict] = None) -> Dict:
    """Katı motorun ön kapağı segmanlı mı, cıvatalı mı?

    Sıra: ``context['forward_closure_joint']`` (``'retaining_ring'`` |
    ``'bolted'``) çağıranın seçimidir; yoksa kullanıcının kapak cıvata sayısı
    girmesi cıvatalı birleşim demektir; o da yoksa segman, kendi emniyet
    ölçütlerini ve SP-8115 çap sınırını sağlıyorsa seçilir.
    """
    want = (context or {}).get('forward_closure_joint')
    if want not in (None, 'retaining_ring', 'bolted'):
        raise ValueError("context['forward_closure_joint'] must be "
                         "'retaining_ring' or 'bolted'")
    if basis['motor_type'] != 'solid':
        return {'type': 'bolted', 'reason': 'not a solid motor',
                'design': None}
    if want == 'bolted':
        return {'type': 'bolted', 'reason': 'requested by the caller',
                'design': None}
    if user_plan and want is None:
        return {'type': 'bolted', 'reason': 'a closure bolt count is supplied '
                f"({user_plan['field']}.bolt_count)", 'design': None}
    design = design_retained_closure(basis)
    if design['feasible']:
        return {'type': 'retaining_ring', 'reason': None, 'design': design}
    return {'type': 'bolted', 'reason': design['reason'], 'design': design}


_ROWS = {
    'solid': (('S04', 'retaining_ring', '60_fasteners', 'fastener',
               'fastener'),),
}


def size_parts(motor_data, motor_type: str,
               context: Optional[Dict] = None) -> Dict:
    """Katı motorun segmanlı ön kapak birleşimi: ``S04`` segman, ``S02``
    kapak (bugünkü planın kaydını DEĞİŞTİRİR) ve ``S01-fwd`` kasa uç halkası.

    Hibrit ve sıvıda segman parçası katalogda yoktur; boş sonuç döner.
    """
    led = Ledger(motor_type, SOURCES, LAYOUT_RULES, GENERATOR_ID)
    basis = design_basis(motor_data, motor_type, context)
    rows = _ROWS.get(motor_type, ())
    if not rows:
        return led.result()
    if basis['missing']:
        return skip_all(led, rows, basis)
    options = context if isinstance(context, dict) else {}
    choice = forward_retention_choice(basis, options,
                                      published_bolt_plan(motor_data))
    d = choice['design']
    led.checks['forward_closure_joint'] = {
        'type': choice['type'], 'reason': choice['reason'],
        'target_safety_factor': basis['sf'],
        'design_pressure_bar': basis['p_mpa'] * 10.0,
        'fields': basis['fields'],
        'safety_factors': (d or {}).get('safety_factors'),
        'separating_force_n': (d or {}).get('force_n'),
        'ok': True if choice['type'] == 'retaining_ring' else None}
    if choice['type'] != 'retaining_ring':
        pid, name, group, role, cls = rows[0]
        led.skip(pid, name, group, role, cls, 'not_applicable',
                 'the forward closure is bolted in this motor, so there is '
                 'no retaining ring: ' + str(choice['reason']),
                 extra={'evaluated': d})
        return led.result()

    fn = 'hrma.analysis.part_retention.design_retained_closure'
    ring, sf = d['ring'], d['safety_factors']
    r_tube, x0 = basis['r_tube'], basis['x_fwd']
    head_t, lip, outer = d['head_thickness_mm'], d['lip_mm'], \
        d['end_ring_outer_r_mm']
    r1, r2 = ring['d1'] / 2.0, ring['d2'] / 2.0
    x_head = x0 - head_t                       # kapağın ön yüzü
    x_wall = x_head - ring['s']                # yuvanın yük taşıyan yüzü
    x_tip = x_wall - lip                       # kasa uç halkasının ön ucu
    x_groove = x_wall + ring['m']              # yuvanın arka yüzü
    toe = r_tube + d['weld_leg_mm']
    x_ov = x0 + d['overlap_mm']
    taper = max(outer - toe, 0.0) / math.tan(math.radians(HUB_TAPER_DEG))
    prof = [[x_tip, r1], [x0, r1], [x0, r_tube], [x_ov + taper, r_tube]]
    if taper > 0.0:
        prof += [[x_ov + taper, toe], [x_ov, outer]]
    else:
        prof += [[x_ov, outer]]
    prof += [[x_tip, outer]]
    led.revolve(
        'S01-fwd', 'case_forward_end_ring', '10_case', 'case',
        'pressure_boundary', basis['case_material'], prof,
        {'wall_thickness_mm': led.calc(
            d['wall_mm'], 'ring_wall', fn, 'wall behind the groove from '
            f'axial load {d["force_n"]:.0f} N with eccentric bending'),
         'lip_mm': led.calc(
             lip, 'ring_wall', fn, 'groove lip: larger of the DIN 472 edge '
             'margin and the shear requirement, rounded up to 0.5 mm'),
         'bore_diameter_mm': led.standard(ring['d1'], 'DIN472', fn),
         'outer_diameter_mm': led.calc(
             2.0 * outer, 'ring_wall', fn, 'groove diameter + 2 x wall, '
             'rounded up to 0.5 mm on the radius'),
         'overlap_mm': led.rule(d['overlap_mm'], 'SLEEVE_OVERLAP_RULE'),
         'taper_deg': led.rule(HUB_TAPER_DEG, 'HUB_TAPER_RULE')},
        declared=['machined end ring welded over the case tube; it carries '
                  'the retaining-ring groove, the tube itself is not grooved',
                  'wall_thickness_mm is the wall left behind the groove '
                  '(part S01-fwd-groove cuts this ring)',
                  'O-ring groove on the closure rim is NOT cut here '
                  '(F-CAD-6, part S13)'],
        tags={2: ('MATING_S01',)},
        extra={'joins': 'S01', 'joint_method': 'fillet_weld',
               'joint': 'forward_closure'})
    # Yuva ebeveynden çıkarılan özelliktir (B1 ``groove``).
    led._shape(
        'S01-fwd-groove', 'case_forward_ring_groove', 'case',
        'pressure_boundary', basis['case_material'],
        {'kind': 'groove', 'parent': 'S01-fwd', 'type': 'radial',
         'd_inner_mm': ring['d1'], 'd_outer_mm': ring['d2'],
         'width_mm': ring['m'], 'depth_mm': r2 - r1,
         'x_mm': 0.5 * (x_wall + x_groove), 'edge_tags': []},
        ([x_wall, x_groove], [r1, r2]),
        {'groove_diameter_mm': led.standard(ring['d2'], 'DIN472', fn),
         'groove_width_mm': led.standard(ring['m'], 'DIN472', fn)},
        math.pi * (r2 ** 2 - r1 ** 2) * ring['m'], 'forward_closure',
        ['feature cut from S01-fwd; volume_mm3 is the material removed'],
        {'feature_of': 'S01-fwd'})
    led.weld_bead('S01-fwd-weld', 'case_forward_end_ring_weld',
                  ('S01', 'S01-fwd'), basis['case_material'],
                  d['weld_leg_mm'], x_ov + taper, r_tube, 1, fn,
                  d['force_n'], 'forward_closure')
    led.revolve(
        'S02', 'forward_closure', '10_case', 'closure', 'pressure_boundary',
        basis['head_material'], rect(x_head, x0, 0.0, r1),
        {'thickness_mm': led.calc(
            head_t, 'flat_plate', fn, 'larger of the published flat head and '
            'the plate thickness at the retained diameter '
            f'({d["head_thickness_required_mm"]:.3f} mm)'),
         'outer_diameter_mm': led.standard(ring['d1'], 'DIN472', fn),
         'shoulder_mm': led.rule(r1 - basis['r_bore'],
                                 'CLOSURE_SHOULDER_RULE')},
        declared=['flat closure held by an internal retaining ring; it stops '
                  'on the case tube end face',
                  'outer diameter line to line with the end-ring bore'],
        extra={'replaces_plan_part': 'S02', 'joint': 'forward_closure'})
    led.standard_part(
        'S04', 'retaining_ring', 'DIN 472', 'DIN472',
        f'DIN 472 - {ring["d1"]:g} x {ring["s"]:g}',
        {'inner_diameter_mm': 2.0 * (r2 - ring['b']),
         'outer_diameter_mm': ring['d2'], 'thickness_mm': ring['s']},
        [{'x_mm': 0.5 * (x_wall + x_head), 'ring_r_mm': 0.0}],
        {'thickness_mm': led.standard(ring['s'], 'DIN472', fn),
         'radial_width_mm': led.standard(ring['b'], 'DIN472', fn),
         'outer_diameter_mm': led.standard(ring['d2'], 'DIN472', fn),
         'inner_diameter_mm': led.standard(2.0 * (r2 - ring['b']), 'DIN472',
                                           fn)},
        'forward_closure',
        declared=['DIN 472 ring drawn seated in its groove as a closed '
                  'concentric ring; the real ring is open with two lugs',
                  'spring steel per DIN 472; the capacity comes from the '
                  'table, the material key only gives density and modulus'],
        material=FASTENER_STEEL)
    led.checks['forward_closure_joint'].update(
        ring_designation=f'DIN 472 - {ring["d1"]:g} x {ring["s"]:g}',
        governing=min(sf, key=sf.get), minimum_safety_factor=min(sf.values()),
        occupied_x_mm=[x_tip, x_ov + taper], occupied_r_max_mm=outer,
        seal_diameter_mm=ring['d1'],
        not_checked=['dynamic seating impact at ignition', 'corrosion',
                     'groove stress concentration (static, ductile case)'])
    return led.result()


# ---------------------------------------------------------------------------
# Eksenel tutma (V310): her parça ileri ve geri yönde tutulmuş mu?
# ---------------------------------------------------------------------------
#: Yapıştırılan parça -> üstüne yapıştığı parça (motor türüne göre; kimliğin
#: ailesi). Yerleşim kararıdır; yük hesabı ``bond_record``dadır.
BONDED_TO = {
    'solid': {'S05': 'S06', 'S06': 'S07', 'S07': 'S01', 'S08b': 'S09',
              'S10c': 'S09'},
    'hybrid': {'H07': 'H01', 'H09a': 'H01', 'H09b': 'H01', 'H11c': 'H10'},
    'liquid': {'L09': ('L05', 'L10')}}
#: Yapıştırıcı/conta dolu radyal aralığın üst sınırı [mm]: 0,030 in (NASA
#: SP-8124 §3.1.2.2.1, s. 66).
BOND_GAP_MAX_MM = 0.030 * 25.4
#: Isıl genleşme boşluğundan sonra duran mekanik dayanak: en büyük boşluk
#: [mm]. Bundan uzaktaki yüz dayanak sayılmaz.
STOP_CLEARANCE_MAX_MM = 1.0
RETENTION_SOURCES = {
    'method:adhesive_bond': {
        'kind': 'solver',
        'text': 'adhesive-filled gap of at most 0.030 in between liner and '
                'metal shell; the shell must also hold the liner '
                'mechanically (shoulder, flange or taper) if the bond fails',
        'citation': 'NASA SP-8124 (1977) sec. 3.1.2.2.1 and 3.1.2.2.2',
        'page': '66', 'confidence': 'text_read'},
    'method:clamped_plate_recess': {
        'kind': 'solver',
        'text': 'plate rim seated in a recess of the tube end: bearing '
                'stress F/(2 pi R w) <= yield/SF at the largest load case',
        'citation': 'force balance on the bearing ring',
        'page': None, 'confidence': 'elementary'}}
#: Yapışma emniyeti için gereken, hiçbir çözücünün yayımlamadığı girdiler.
BOND_INPUTS = ('bond_shear_strength_mpa', 'axial_acceleration_g')


def _family(pid: str) -> str:
    return pid.split('-')[0]


def _section(part):
    from shapely.geometry import Polygon
    prof = profile_points(part.get('geometry')) or ()
    return Polygon(prof) if len(prof) >= 3 else None


def _grain_section(part):
    """Uzatılmış tanenin (x, r) dış zarfı: yapışma yüzü dış silindirdir."""
    g = part.get('geometry') or {}
    R, a, b = (g.get(k) for k in ('outer_radius_mm', 'x0_mm', 'x1_mm'))
    from shapely.geometry import box
    return box(a, 0.0, b, R) if None not in (R, a, b) else None


def bond_area_mm2(part, base) -> float:
    """İki parçanın ortak dönel yüzü [mm²]; eksene dik yüz (alın) sayılmaz:
    onlar kayma değil çekme/basınç taşır."""
    a = _grain_section(part) or _section(part)
    b = _section(base)
    if a is None or b is None:
        return 0.0
    ortak = a.boundary.intersection(b.boundary.buffer(1e-3))
    top = 0.0
    for g in getattr(ortak, 'geoms', [ortak]):
        if g.geom_type != 'LineString':
            continue
        k = list(g.coords)
        for (x0, r0), (x1, r1) in zip(k, k[1:]):
            # Alın köşesindeki tolerans kıymığı (≤ 1e-3) yapışma yüzü değil.
            if abs(x1 - x0) > 5e-3:
                top += math.pi * (r0 + r1) * math.hypot(x1 - x0, r1 - r0)
    return top


def bond_record(part, base) -> Optional[Dict]:
    """Yapıştırma kaydı: yüz alanı ve bilinmeyenlerin adı. Kayma dayanımı ve
    ivme yayımlanmadığı için emniyet HESAPLANMAZ (sayı uydurulmaz)."""
    A = bond_area_mm2(part, base)
    if A <= 0.0:
        return None
    return {'method': 'adhesive_bond', 'to': base['id'],
            'directions': ['+x', '-x'], 'bond_area_mm2': A,
            'max_gap_mm': BOND_GAP_MAX_MM,
            'kunye_id': 'method:adhesive_bond', 'safety_factor': None,
            'status': 'not_evaluated', 'missing_inputs': list(BOND_INPUTS)}


#: Yüz contası plakanın ön yüzünün bu kadar önünde de olsa yuvanın önündedir.
SHOULDER_SEAL_REACH_MM = 5.0


def _clamped_plate(plate, tube, dome, checks, ring=None, others=()):
    """H03: plaka kenarı borunun ağzındaki yuvaya oturur, kubbe flanşı onu
    önden bastırır. Döner ``(kayıt, denetim)`` ya da ``(None, neden)``.

    Yuva ince boru cidarına sığmıyorsa boru plakanın arkasına kadar kısaltılır
    ve yuva ağzı saran kaynaklı halkaya (``ring``, H01-fwd) girer: plaka
    borunun kesilmiş alnı ile halkanın omzuna basar. (3.1.0, 25 Ara: 2,5
    emniyet hedefiyle cidarlar 2-3,75 mm'ye inince yuva dört hibritin dördünde
    de sığmıyor, plakayı öne doğru yalnız ateşleyici tapası tutuyordu.)"""
    x0, x1 = plate['bbox_mm']['x_mm']
    R = plate['bbox_mm']['r_mm'][1]
    et = tube['bbox_mm']['r_mm'][1] - tube['bbox_mm']['r_mm'][0]
    props = _material_data((tube.get('material') or {}).get('key'))
    durum = ((checks or {}).get('H03_strength') or {}).get('load_cases')
    if props is None or not durum or abs(R - tube['bbox_mm']['r_mm'][0]) \
            > 1e-6 or abs(x0 - tube['bbox_mm']['x_mm'][0]) > 1e-6:
        return None, 'the plate does not start at the tube end face'
    sy = float(props['yield_strength']) / 1e6

    def genislik(akma):
        g, ad = max((c['load_bar'] / 10.0 * math.pi * R ** 2
                     / (2.0 * math.pi * R * akma / c['target']), k)
                    for k, c in durum.items())
        return ceil_step(max(g, CLOSURE_SHOULDER_MIN_MM)), ad
    w, yon = genislik(sy)
    kalan = et - w
    r_dis = max(q[1] for q in profile_points(dome.get('geometry')) or ()
                if abs(q[0] - x0) <= 1e-6)
    halkada = kalan < CLOSURE_SHOULDER_MIN_MM
    if halkada:
        neden = f'a {w:g} mm recess does not fit the {et:.3g} mm tube wall'
        hal = _material_data(((ring or {}).get('material') or {}).get('key'))
        if hal is None:
            return None, neden
        sy = min(sy, float(hal['yield_strength']) / 1e6)
        w, yon = genislik(sy)
        # Halkada 1 mm'den dar bir omuz kalmasın (hepsi borunun alnında ya da
        # gerçek bir omuzda).
        w = et if w <= et else ceil_step(
            max(w, et + CLOSURE_SHOULDER_MIN_MM))
        kalan = 0.0
        hb, r_boru = ring['bbox_mm'], tube['bbox_mm']['r_mm'][1]
        engel = min([hb['r_mm'][1]] + [
            q['bbox_mm']['r_mm'][0] for q in others
            if q['bbox_mm']['x_mm'][0] < x1 and q['bbox_mm']['x_mm'][1] >
            x0 - 1e-6 - SHOULDER_SEAL_REACH_MM
            and q['bbox_mm']['r_mm'][0] > R + 1e-6])
        if abs(hb['r_mm'][0] - r_boru) > 1e-6 or hb['x_mm'][0] > x0 + 1e-6 \
                or hb['x_mm'][1] < x1 + w or R + w > \
                engel - CLOSURE_SHOULDER_MIN_MM:
            return None, neden + (', and the welded flange ring around the '
                                  'tube end has no room for it either')
        r_dis = max(r_dis, hb['r_mm'][1])
    if r_dis < R + w - 1e-9:
        return None, (f'a {w:g} mm recess does not fit the {et:.3g} mm tube '
                      'wall')
    import copy
    p = copy.deepcopy(plate)
    prof = [[x, R + w if abs(r - R) <= 1e-9 else r]
            for x, r in p['geometry']['profile_rz_mm']]
    p['geometry']['profile_rz_mm'] = prof
    p['bbox_mm']['r_mm'][1] = R + w
    p['dims']['outer_diameter_mm'] = {
        'value': 2.0 * (R + w), 'source': {
            'kind': 'solver',
            'function': 'hrma.analysis.part_retention.hold_axially',
            'basis': f'bore diameter {2.0 * R:.4g} mm + {w:g} mm bearing rim '
                     f'on each side ({yon} case)',
            'kunye_id': 'method:clamped_plate_recess'}}
    from hrma.export.motor_assembly import profile_volume_mm3
    p['volume_mm3'] = profile_volume_mm3([tuple(q) for q in prof])

    def yuva(parca, r_ic, r_ust):
        return {'op': 'groove', 'type': 'face', 'parent': parca['id'],
                'profile_rz_mm': [[x0, r_ic], [x1, r_ic], [x1, r_ust],
                                  [x0, r_ust]]}
    r_kes = min(R + w, tube['bbox_mm']['r_mm'][1])
    p['cuts'] = list(p.get('cuts') or ()) + [yuva(tube, R, r_kes)] + (
        [yuva(ring, r_kes, R + w)] if R + w > r_kes + 1e-6 else [])
    p['retention'] = [
        {'method': 'shoulder', 'to': tube['id'], 'directions': ['+x']},
        {'method': 'clamp', 'to': dome['id'], 'directions': ['-x']}]
    p['declared'] = list(p['declared']) + [
        'the rim sits in a counterbore of the welded head flange ring, '
        'against the cut-back end of the case tube, and is clamped by the '
        'dome flange' if halkada else
        'the rim sits in a recess of the case end and is clamped by the dome '
        'flange; the thinned tube end is inside the welded head flange ring']
    c = durum[yon]
    F = c['load_bar'] / 10.0 * math.pi * R ** 2
    sigma = F / (2.0 * math.pi * R * w)
    return p, {'ok': sy / sigma >= c['target'] * (1.0 - 1e-9),
               'bearing_stress_MPa': sigma, 'bearing_safety_factor':
               sy / sigma, 'target': c['target'], 'load_case': yon,
               'force_N': F, 'rim_width_mm': w,
               'tube_wall_left_mm': kalan,
               'seat': 'flange_ring' if halkada else 'tube_wall'}


def _without_unhoused_seal(parts) -> Tuple[List[Dict], Dict]:
    """Segmanlı arka birleşimde (``S04-aft``) tutucunun yüz contası düşer.

    ``part_seals`` ``S03`` ile ``S01-aft``i cıvatalı yüz birleşimi sayar ve
    ikinci contayı tutucunun yüzünde, nozul ağzının dışında açar; segmanlı
    tutucuda o yüzün radyal eni oluğa yetmez. Gazı nozul gövdesinin kendi
    yüz contası (``S13-3``) uç halkasının omzunda keser."""
    kayit = {p['id']: p for p in parts}
    c, s03 = kayit.get('S13-2'), kayit.get('S03')
    if 'S04-aft' not in kayit or c is None or s03 is None or not any(
            q.get('parent') == 'S03' and max(
                r for _x, r in q['profile_rz_mm'])
            > s03['bbox_mm']['r_mm'][1] for q in c.get('cuts') or ()):
        return parts, {}
    return [p for p in parts if p['id'] != 'S13-2'], {'S13-2': {
        'ok': True, 'evaluated': False,
        'reason': 'no seal on the nozzle retainer: the retaining-ring joint '
                  'is sealed by the nozzle housing face seal (S13-3) on the '
                  'end-ring shoulder'}}


def hold_axially(parts, motor_type: str, checks=None):
    """Eksenel dayanağı olmayan parçalara tutma kaydı ekler.

    ``parts``: birleşik kayıt listesi. Döner ``(yeni liste, denetimler)``.
    Yapıştırma ``BONDED_TO`` tablosundan; H03 plakası boru ağzındaki yuvaya
    oturtulur. Kayıtlar kopyalanır, girdi değişmez."""
    parts, denetim = _without_unhoused_seal(parts)
    kayit = {p['id']: p for p in parts}
    tablo = BONDED_TO.get(motor_type, {})
    out = []
    for p in parts:
        hedef = tablo.get(_family(p['id']))
        if hedef and p.get('geometry', {}).get('kind') != 'groove':
            aday = [k for h in ((hedef,) if isinstance(hedef, str) else hedef)
                    for i, k in kayit.items() if i == h]
            baglar = [b for b in (bond_record(p, k) for k in aday) if b]
            if baglar:
                p = dict(p, retention=list(p.get('retention') or ())
                         + baglar)
        if p['id'] == 'H03' and {'H01', 'H04'} <= set(kayit):
            yeni, d = _clamped_plate(
                p, kayit['H01'], kayit['H04'], checks, kayit.get('H01-fwd'),
                [q for i, q in kayit.items() if i.startswith(('H13', 'H14'))])
            if yeni is not None:
                p, denetim['H03_retention'] = yeni, d
            else:
                denetim['H03_retention'] = {'ok': False, 'reason': d}
        out.append(p)
    return out, denetim


def _clearance_stop(models, m, yon):
    """``yon`` (+1/−1) yönünde en çok ``STOP_CLEARANCE_MAX_MM`` sonra duran
    parça ve boşluğu; yoksa ``None``."""
    from shapely.affinity import translate
    if m.section is None or m.instances:
        return None

    def carpan(c):
        s = translate(m.section, xoff=yon * c)
        for o in models.values():
            if o is m or o.section is None or o.instances:
                continue
            if s.intersection(o.section).area > \
                    m.section.intersection(o.section).area + 1e-3:
                return o.id
        return None
    o = carpan(STOP_CLEARANCE_MAX_MM)
    if o is None:
        return None
    lo, hi = 0.0, STOP_CLEARANCE_MAX_MM
    for _ in range(24):
        c = 0.5 * (lo + hi)
        k = carpan(c)
        if k is None:
            lo = c
        else:
            hi, o = c, k
    return {'method': 'stop_after_clearance', 'to': o, 'clearance_mm': hi}


#: Yük yolunun bittiği gövde: oda ya da kasa. Bir parçanın dayanakları zinciri
#: buna ulaşmıyorsa parça tutulmuyordur (karşılıklı birbirine yaslanan iki
#: parça dayanak sayılmaz).
LOAD_PATH_ROOTS = ('S01', 'H01', 'L05')
#: Başka parçanın yükünü taşımayan parçaların rolleri: ateşleyici kendi
#: ağzında durur, plakayı tutmaz (conta ``is_seal`` ile ayrılır).
CARRIED_ROLES = ('igniter',)


def _carries_load(m) -> bool:
    return not m.is_seal and m.record.get('role') not in CARRIED_ROLES


def _grounded(models, dayanak) -> Dict[str, set]:
    """Yön başına, yük yolu gövdeye ulaşan parçalar (en küçük sabit nokta).

    ``dayanak``: ``{parça: {yön: [kayıt]}}``. Kendi üstünde taşınan parça
    (plakanın galeri kapağı) yalnız o parçaya bağlıdır; çevrim gövdeye
    ulaşmadığı için kendiliğinden elenir."""
    out = {}
    for yon in ('+x', '-x'):
        tamam = {k for k in models if k in LOAD_PATH_ROOTS}
        # Dikişi çizilmeyen alın kaynağı (``solid_closure.hold_by_weld``).
        komsu = {k: {t['to'] for t in v[yon]} | (
            {models[k].record.get('joins')} if models[k].record.get(
                'joint_method') == 'butt_weld' else set())
            for k, v in dayanak.items()}
        degisti = bool(tamam)
        while degisti:
            yeni = {k for k, v in komsu.items() if k not in tamam and any(
                t in tamam and _carries_load(models[t]) for t in v)}
            tamam |= yeni
            degisti = bool(yeni)
        out[yon] = tamam
    return out


def axial_hold_report(models, mates: Dict) -> Dict:
    """Bekçi: her katı parça +x ve −x yönünde neyle tutuluyor?

    Kabul edilen yollar: temas eden dik/konik yüz, kaynak ya da yerinde
    oluşma, diş, cıvata ⟷ somun dişi, ısıl boşluktan sonra gelen dayanak ve
    kayıttaki yapıştırma. Yol, taşıyıcı parçalardan geçerek odaya (kasaya)
    ulaşmalıdır (``_grounded``); ulaşmayan parça ``no_load_path``e de yazılır.
    ``unheld`` boş değilse ``ok`` False'tur."""
    konum = mates['location']
    dis = {}
    for e in mates['mates']:
        if e['kind'] == 'thread':
            dis.setdefault(e['a'], []).append(e['b'])
            dis.setdefault(e['b'], []).append(e['a'])
    out, acik, yalniz = {}, [], []
    for pid, m in models.items():
        rec = m.record
        vida = [i for f in rec.get('interfaces') or ()
                if f.get('kind') == 'threaded_bore'
                for i in f.get('in_parts') or ()] + dis.get(pid, [])
        satir = {}
        for ad, alan, yon in (('+x', 'axial_stop_plus_x', 1),
                              ('-x', 'axial_stop_minus_x', -1)):
            tut = [{'method': 'contact', 'to': k}
                   for k in dict.fromkeys(konum[pid][alan])]
            tut += [{'method': 'thread', 'to': k}
                    for k in dict.fromkeys(vida)]
            mekanik = bool(tut)
            if not tut:
                s = _clearance_stop(models, m, yon)
                if s:
                    tut.append(s)
                    mekanik = True
            tut += [{'method': r['method'], 'to': r['to']}
                    for r in rec.get('retention') or ()
                    if r['method'] == 'adhesive_bond'
                    and ad in r['directions']]
            satir[ad] = tut
            if not tut:
                acik.append([pid, ad])
            elif not mekanik:
                yalniz.append([pid, ad])
        out[pid] = satir
    yolsuz = []
    if any(k in LOAD_PATH_ROOTS for k in models):
        bagli = _grounded(models, out)
        for pid, satir in out.items():
            for ad in ('+x', '-x'):
                if satir[ad] and pid not in bagli[ad] and \
                        _carries_load(models[pid]):
                    yolsuz.append([pid, ad])
    acik += yolsuz
    return {'ok': not acik, 'unheld': acik, 'no_load_path': yolsuz,
            # SP-8124 s. 66: yapışma bozulsa da mekanik dayanak önerilir.
            'bond_only': yalniz, 'parts': out}
