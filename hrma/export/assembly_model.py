"""Motor montajı — parça kayıtlarından ortak geometri modeli ve tek giriş.

ÖH V308 PARÇA-MONTAJ (22 Ara 2026). Sözleşme: ``docs/tasarim/cad-v2/
B1_tasarim.md`` §2.3-§2.7. Kanıt: ``docs/scofield/raw/OH/V308/parca-montaj/``.

NE YAPAR
--------
Girdi, B1 §2.3 parça kayıtlarının listesidir: bugünkü plan
(``motor_assembly.build_plan``) ve hesap modüllerinin ``size_parts``
çıktıları (``merge_part_results``). Bu modül kayıtları OCC'siz bir modele
çevirir; öteki ``assembly_*`` modülleri yalnız bu modeli okur:

* ``assembly_mates``: eşleşmeler, geçme, tolerans zinciri, delik hizası;
* ``assembly_interference``: çakışma ve temas (analitik, sonra OCC);
* ``assembly_sequence``: takma sırası, patlatma, adım verisi;
* ``assembly_bom``: parça listesi; ``assembly_mass``: kütle, KM, atalet;
* ``assembly_solids``: katılar ve STEP (OCC yalnız orada, işlev içinde).

KURALLAR
--------
* Ölçü TÜRETİLMEZ. Kayıtta olmayan ölçü ADLI rettir (``AssemblyError``);
  standart parçanın tablo ölçüsü de kaydın kendisinden okunur.
* Kesit ``(x, r)`` yarı düzleminde shapely çokgenidir. Eğri kenarlar
  ``CURVE_SAGITTA_MM`` kiriş hatasıyla örneklenir; bu yalnız denetim
  içindir, katı kurucu gerçek eğriyi kurar.
* Delik, oluk ve kanal ayrı parça değildir: ebeveynden çıkarılır
  (``FEATURE_KINDS``), parça listesinde satır açmaz.

ALAN SÖZLEŞMESİ (B1 §2.4'ün açık bıraktığı yerler; devir raporda)
----------------------------------------------------------------
* ``standard_part.placement[]``: ``{x_mm, ring_r_mm, count, phase_deg,
  direction}`` ya da tek tek ``{x_mm, ring_r_mm, angle_deg, direction}``.
  ``x_mm`` OTURMA yüzüdür (cıvatada baş altı, somun ve pulda ilk yüz; conta
  ve segmanda orta düzlem). ``direction`` (``'+x'`` / ``'-x'``) gövdenin
  oturma yüzünden uzandığı yöndür.
* Açı: +Y'den +Z'ye, ``(y, z) = (R cos a, R sin a)``; delik ve cıvatada aynı
  (``cad_solids.HOLE_ANGLE_RULE``).
* ``hole_set.holes[].depth``: yoksa ya da ``'through'`` ise deliğin geçtiği
  et boyunca; sayı ise ``x_mm`` yüzünden ``direction`` yönünde derinlik [mm].
* ``hole_set.holes[].incline_deg`` > 0: eksen +X yönünde ilerlerken motor
  eksenine yaklaşır (çarpışmalı enjektör); ``x_mm`` halka yarıçapının ölçüldüğü
  yüzdür. ``tangential_deg``: aynı yönde teğetsel eğim.
* ``revolve_placed``: kendi ekseninde dönel profil + ``placement[0]``
  ``{origin_mm, axis}``. Eksen X'e paralel ya da X'i dik keser (radyal ağız,
  ateşleyici); başka eğim adlı rettir.
* ``geometry.features[]``: ``bore`` ve ``counterbore`` (kendi parçasında).
  Kayıttaki ``cuts[]`` (oluk) ve ``interfaces[]`` (``*_bore``) BAŞKA parçayı
  işler; uygulanamayan işlem ``ModelSet.issues``te adıyla durur.
* Radyal ``bore`` etin tamamını geçer; dolu diskte biten delik için
  ``r_to_mm`` (dip yarıçapı) gerekir, yoksa delikler merkezde birleşir ve
  işlem ``bore_depth_missing`` ile reddedilir.
* ``interfaces[].kind`` kaynak ise iki parça sıraya tek gövde girer.
* ``assembly_method = 'formed_in_place'`` + ``formed_on: [kimlik, ...]``:
  parça takılmaz, üstüne kaplanır (elektroform kapatma kabuğu; NASA SP-8087).
  Boğazı saran tek parça kabuk başka türlü takılamaz.
* ``groove``: ``face`` için ``x_mm`` = açık yüz; ``radial`` için ``x_mm`` =
  oluğun orta düzlemi (``x0_mm`` + ``x1_mm`` verilirse onlar okunur).
"""

import copy
import math
from dataclasses import dataclass, field

from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union

from hrma.export.motor_assembly import (CURVE_SEGMENT_TYPES,
                                        MATING_TAG_PREFIX, PROFILE_AXES,
                                        ROLE_COLORS, canonical_json,
                                        geometry_signature)

#: Montaj çıktısının şema adı (planınkinden ayrı; plan alanı değişmez).
ASSEMBLY_SCHEMA_ID = 'hrma.motor_assembly_model.v1'

#: Katı parça türleri ve ebeveynden çıkarılan özellik türleri (B1 §2.4).
SOLID_KINDS = ('revolve', 'revolve_curve', 'revolve_placed',
               'extrude_section', 'torus_ring', 'standard_part', 'weld_bead')
FEATURE_KINDS = ('hole_set', 'groove', 'channel_array')

#: Eğri kenar ve daire örneklemesinde en büyük kiriş (ok) hatası [mm].
#: Montaj toleransının (0,001 mm) onda biri: denetimi örnekleme belirlemesin.
CURVE_SAGITTA_MM = 1e-4
#: Aynı okun yay yarıçapına oranı: 10 mm'den küçük yaylarda (conta kesiti)
#: etkilidir. Çokgenin alan hatası bunun 4/3 katıdır.
CURVE_SAGITTA_REL = 1e-5
#: Eğri başına nokta tavanı (süre koruması; ölçü değil).
CURVE_MAX_POINTS = 4000

#: Standart parça aileleri. ``dims``: kaydın TAŞIMASI gereken tablo ölçüleri
#: (ad -> kabul edilen yazımlar). Sayı burada YOK: tablo hesap modülünündür.
STANDARD_FAMILIES = {
    'hex_bolt': {
        'standards': ('ISO 4014', 'ISO 4017'),
        'dims': {'d_mm': ('d_mm', 'd', 'nominal_diameter_mm'),
                 'length_mm': ('length_mm', 'l_mm', 'l'),
                 'head_height_mm': ('head_height_mm', 'k_mm', 'k'),
                 'across_flats_mm': ('across_flats_mm', 's_mm', 's')}},
    'socket_screw': {
        'standards': ('ISO 4762',),
        'dims': {'d_mm': ('d_mm', 'd', 'nominal_diameter_mm'),
                 'length_mm': ('length_mm', 'l_mm', 'l'),
                 'head_height_mm': ('head_height_mm', 'k_mm', 'k'),
                 'head_diameter_mm': ('head_diameter_mm', 'dk_mm', 'dk')}},
    'hex_nut': {
        'standards': ('ISO 4032', 'ISO 4033'),
        'dims': {'d_mm': ('d_mm', 'd', 'nominal_diameter_mm'),
                 'height_mm': ('height_mm', 'm_mm', 'm'),
                 'across_flats_mm': ('across_flats_mm', 's_mm', 's')}},
    'washer': {
        'standards': ('ISO 7089', 'ISO 7090'),
        'dims': {'inner_diameter_mm': ('inner_diameter_mm', 'd1_mm', 'd1'),
                 'outer_diameter_mm': ('outer_diameter_mm', 'd2_mm', 'd2'),
                 'thickness_mm': ('thickness_mm', 'h_mm', 'h')}},
    'oring': {
        'standards': ('AS568', 'ISO 3601', 'ISO 3601-1'),
        'dims': {'inner_diameter_mm': ('inner_diameter_mm', 'd1_mm', 'd1'),
                 'section_diameter_mm': ('section_diameter_mm', 'd2_mm',
                                         'd2', 'cs_mm')}},
    'retaining_ring': {
        'standards': ('DIN 472', 'DIN 471'),
        'dims': {'inner_diameter_mm': ('inner_diameter_mm',),
                 'outer_diameter_mm': ('outer_diameter_mm',),
                 'thickness_mm': ('thickness_mm', 's_mm', 's')}},
}
#: Yönü olan aileler: ``direction`` yoksa adlı ret.
DIRECTED_FAMILIES = ('hex_bolt', 'socket_screw', 'hex_nut', 'washer')
#: Kesiti ``(x, r)``de tek halka olan aileler (eksen etrafında bir tane).
AXISYMMETRIC_FAMILIES = ('oring', 'retaining_ring')


class AssemblyError(ValueError):
    """Parça kaydı montaja alınamadı — adlı ret (``code``, ``part``)."""

    def __init__(self, code, message, part=None):
        super().__init__(f'{code}: {message}')
        self.code = code
        self.part = part


def contact_tolerance_mm():
    """Temas/çakışma eşiği [mm]: planın kendi montaj toleransı (tek tanım)."""
    from hrma.export.cad_visualization import _MONTAJ_GIRISIM_TOLERANS_MM
    return float(_MONTAJ_GIRISIM_TOLERANS_MM)


# ---------------------------------------------------------------------------
# Model kayıtları
# ---------------------------------------------------------------------------
@dataclass
class Segment:
    """Eksene paralel bir gövde dilimi (cıvata başı, gövdesi, somun ...)."""
    x0: float
    x1: float
    r_in: float
    r_out: float            # altıgende köşe (çevrel) yarıçapı
    shape: str = 'cylinder'  # 'cylinder' | 'hexagon'

    @property
    def r_flat(self):
        """Altıgende anahtar ağzının yarısı; silindirde dış yarıçap."""
        return (self.r_out * math.cos(math.pi / 6.0)
                if self.shape == 'hexagon' else self.r_out)


@dataclass
class Instance:
    """Standart parçanın bir yerleşimi: merkez (R, açı), yön ve dilimler."""
    ring_r: float
    angle_deg: float
    direction: int
    x_ref: float
    stack: list

    @property
    def yz(self):
        a = math.radians(self.angle_deg)
        return self.ring_r * math.cos(a), self.ring_r * math.sin(a)


@dataclass
class Hole:
    """Ebeveyne açılan bir delik (tek konum)."""
    circuit: str
    ring_r: float
    angle_deg: float
    d: float
    x0: float
    x1: float
    x_ref: float
    incline_deg: float = 0.0
    tangential_deg: float = 0.0
    feature: str = None
    inner_d: float = 0.0       # havşada: içinden geçen deliğin çapı
    meets_counterbore: str = None   # orifis bu uçta havşaya açılır
    r_stop: float = 0.0        # kör radyal deliğin düz dibi (eksenden)

    def at(self, x):
        """Delik ekseninin ``x`` düzlemindeki (y, z) noktası."""
        d = self.direction
        y, z = self.yz
        k = (x - self.x_ref) / d[0]
        return y + d[1] * k, z + d[2] * k

    @property
    def radial(self):
        return abs(self.incline_deg) == 90.0

    @property
    def direction(self):
        """Eğimli deliğin birim doğrultusu (x bileşeni > 0): +X yönünde
        ilerlerken ``incline`` eksene, ``tangential`` teğet yönüne yatar."""
        a = math.radians(self.angle_deg)
        er, et = (math.cos(a), math.sin(a)), (-math.sin(a), math.cos(a))
        if self.radial:
            return 0.0, er[0], er[1]
        u = -math.tan(math.radians(self.incline_deg))
        t = math.tan(math.radians(self.tangential_deg))
        v = (1.0, u * er[0] + t * et[0], u * er[1] + t * et[1])
        n = math.sqrt(sum(c * c for c in v))
        return tuple(c / n for c in v)

    @property
    def axial(self):
        return self.incline_deg == 0.0 and self.tangential_deg == 0.0

    @property
    def yz(self):
        a = math.radians(self.angle_deg)
        return self.ring_r * math.cos(a), self.ring_r * math.sin(a)


@dataclass
class Edge:
    p: tuple
    q: tuple
    tags: tuple


@dataclass
class Radial:
    """Ekseni motor eksenini dik kesen dönel gövde. ``local``: ``(s, r)``
    profili; ``s`` motor ekseninden dışa doğru ölçülür."""
    x0: float
    angle_deg: float
    local: object

    @property
    def u(self):
        a = math.radians(self.angle_deg)
        return 0.0, math.cos(a), math.sin(a)

    @property
    def r(self):
        return self.local.bounds[3]


class ModelSet(dict):
    """``{kimlik: PartModel}`` + uygulanamayan çapraz işlemler."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.issues = []
        self.rejected = []


@dataclass
class PartModel:
    record: dict
    kind: str
    section: object = None          # shapely (x, r); yerleşimli parçada None
    exact_section: bool = True      # eğri/daire örneklemesi varsa False
    envelope: bool = False          # extrude_section: kesit dış zarftır
    yz_section: object = None       # extrude_section: gerçek (y, z) kesiti
    yz_slabs: list = field(default_factory=list)    # [(x0, x1, kesit)]
    edges: list = field(default_factory=list)
    holes: list = field(default_factory=list)
    grooves: list = field(default_factory=list)
    channels: list = field(default_factory=list)
    axis_bores: list = field(default_factory=list)
    instances: list = field(default_factory=list)
    family: str = None
    std: dict = None
    joins: tuple = ()               # weld_bead: birleştirdiği parçalar
    welded_to: tuple = ()           # dikişsiz bildirilen kaynak
    radial: object = None           # Radial: radyal yerleşimli gövde
    placed: tuple = None            # (yerel kesit, başlangıç, eksen)
    # Çizimde yuvarlanan iç köşeler (``_groove_corners``, ``fillets``);
    # kesit ve kütle hesabı keskin köşeyi görür.
    rounded: list = field(default_factory=list)

    @property
    def id(self):
        return self.record['id']

    @property
    def name(self):
        return self.record['name']

    @property
    def cls(self):
        return self.record.get('class')

    @property
    def count(self):
        return len(self.instances) or 1

    @property
    def edge_orientation(self):
        """Kenar dizisinin dönüş yönü: +1 saat yönü tersi, −1 saat yönü."""
        return 1.0 if sum(e.p[0] * e.q[1] - e.q[0] * e.p[1]
                          for e in self.edges) >= 0.0 else -1.0

    @property
    def in_place(self):
        """Takılmayan, yerinde oluşan parça: kaynak dikişi, kaplama."""
        return self.kind == 'weld_bead' or \
            self.record.get('assembly_method') == 'formed_in_place'

    @property
    def is_seal(self):
        return self.family == 'oring' or (
            self.cls == 'seal' and self.section is not None)

    @property
    def seal_section_mm(self):
        """Contanın SERBEST kesit çapı (kayıttan; yoksa ``None``)."""
        if self.std:
            return self.std['section_diameter_mm']
        d = (self.record.get('dims') or {}).get('section_diameter_mm')
        d = d.get('value') if isinstance(d, dict) else d
        return float(d) if isinstance(d, (int, float)) and d > 0 else None

    @property
    def x_range(self):
        if self.radial is not None:
            return self.radial.x0 - self.radial.r, \
                self.radial.x0 + self.radial.r
        if self.instances:
            return (min(s.x0 for i in self.instances for s in i.stack),
                    max(s.x1 for i in self.instances for s in i.stack))
        b = self.section.bounds
        return b[0], b[2]

    @property
    def r_max(self):
        if self.radial is not None:
            return self.radial.local.bounds[2]
        if self.instances:
            return max(i.ring_r + s.r_out
                       for i in self.instances for s in i.stack)
        return self.section.bounds[3]


# ---------------------------------------------------------------------------
# Sayı okuma (B1 §2.9: her alan sonlu ve aralığında)
# ---------------------------------------------------------------------------
def _num(value, ad, pid, positive=False, minimum=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value):
        raise AssemblyError('field_missing',
                            f'part {pid}: {ad} is missing or not a finite '
                            'number', pid)
    v = float(value)
    if positive and v <= 0.0:
        raise AssemblyError('field_not_positive',
                            f'part {pid}: {ad} must be > 0', pid)
    if minimum is not None and v < minimum:
        raise AssemblyError('field_out_of_range',
                            f'part {pid}: {ad} must be >= {minimum:g}', pid)
    return v


def _count(value, ad, pid):
    from hrma.export.cad_visualization import MESH_MAX_INJECTOR_ORIFICES
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise AssemblyError('field_missing',
                            f'part {pid}: {ad} must be an integer >= 1', pid)
    if value > MESH_MAX_INJECTOR_ORIFICES:
        raise AssemblyError('cad_limit_exceeded',
                            f'part {pid}: {ad} is above the CAD pattern '
                            f'limit {MESH_MAX_INJECTOR_ORIFICES}', pid)
    return value


def _direction(value, pid, required=True):
    if value in ('+x', '+X', 1):
        return 1
    if value in ('-x', '-X', -1):
        return -1
    if value is None and not required:
        return 1
    raise AssemblyError('placement_direction_missing',
                        f"part {pid}: direction must be '+x' or '-x'", pid)


# ---------------------------------------------------------------------------
# Kesit kurma
# ---------------------------------------------------------------------------
def circle_points(cx, cr, radius, sagitta=CURVE_SAGITTA_MM):
    """Çembere İÇTEN çizilen çokgen; ok hatası ``sagitta``yı aşmaz."""
    oran = min(1.0, sagitta / radius)
    n = min(CURVE_MAX_POINTS,
            max(24, int(math.ceil(math.pi / math.acos(1.0 - oran)))))
    return [(cx + radius * math.cos(2.0 * math.pi * i / n),
             cr + radius * math.sin(2.0 * math.pi * i / n))
            for i in range(n)]


def _arc_points(p0, p1, p2):
    """Üç noktadan geçen yayın örnekleri (uçlar dahil)."""
    (ax, ay), (bx, by), (cx, cy) = p0, p1, p2
    d = 2.0 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if d == 0.0:
        return [p0, p1, p2]
    a2, b2, c2 = ax * ax + ay * ay, bx * bx + by * by, cx * cx + cy * cy
    ux = (a2 * (by - cy) + b2 * (cy - ay) + c2 * (ay - by)) / d
    uy = (a2 * (cx - bx) + b2 * (ax - cx) + c2 * (bx - ax)) / d
    r = math.hypot(ax - ux, ay - uy)
    t0, t1, t2 = (math.atan2(y - uy, x - ux) for x, y in (p0, p1, p2))
    toplam = (t2 - t0) % (2.0 * math.pi)
    if (t1 - t0) % (2.0 * math.pi) > toplam:   # saat yönü
        toplam -= 2.0 * math.pi
    adim = 2.0 * math.acos(1.0 - min(1.0, CURVE_SAGITTA_MM / r,
                                     CURVE_SAGITTA_REL))
    n = min(CURVE_MAX_POINTS, max(8, int(math.ceil(abs(toplam) / adim))))
    ic = [(ux + r * math.cos(t0 + toplam * i / n),
           uy + r * math.sin(t0 + toplam * i / n)) for i in range(1, n)]
    return [p0] + ic + [p2]


def spline_curve(seg):
    """Noktalardan geçen C2 kübik eğri, kiriş boyu parametreli: ``(t, eğri)``.

    Uç teğeti verilmemişse ilk/son üç noktadan geçen parabolün teğetidir. OCC
    ``GeomAPI_Interpolate`` ile aynı sınıf eğri; fark kanıt dizininde ölçülür
    (kütle ve denetim için; katı kurucu OCC eğrisini kurar)."""
    import numpy as np
    from scipy.interpolate import CubicSpline
    p = np.array(seg['points'], dtype=float)
    t = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))])

    def _uc(i, j, k, tanim):
        v = seg.get(tanim)
        if v is not None:
            v = np.array(v, dtype=float)
            return v / np.hypot(*v)
        h1, h2 = t[j] - t[i], t[k] - t[i]
        return ((p[j] - p[i]) * h2 / h1 - (p[k] - p[i]) * h1 / h2) / (h2 - h1)
    d0 = _uc(0, 1, 2, 'start_tangent')
    d1 = _uc(-1, -2, -3, 'end_tangent')
    return t, CubicSpline(t, p, bc_type=((1, d0), (1, d1)))


def _spline_points(seg):
    """``spline_curve``ün örnekleri; iki noktada doğru parçası."""
    import numpy as np
    p = np.array(seg['points'], dtype=float)
    if len(p) == 2:
        return [tuple(map(float, q)) for q in p]
    t, egri = spline_curve(seg)
    n = min(CURVE_MAX_POINTS, max(200, 16 * len(p)))
    s = np.unique(np.concatenate([np.linspace(0.0, t[-1], n), t]))
    q = egri(s)
    q[:, 1] = np.maximum(q[:, 1], 0.0)
    q[0], q[-1] = p[0], p[-1]
    return [tuple(map(float, v)) for v in q]


def _profile_key(geo, pid):
    for ad in ('profile_rz_mm', 'profile_xr_mm'):
        if ad in geo:
            return geo[ad]
    raise AssemblyError('field_missing',
                        f'part {pid}: geometry.profile_rz_mm is missing', pid)


def _axes_ok(geo, pid):
    if list(geo.get('profile_axes', PROFILE_AXES)) != list(PROFILE_AXES):
        raise AssemblyError('profile_axes_invalid',
                            f"part {pid}: profile_axes must be ['x', 'r']",
                            pid)


def _polygon(nok, pid):
    pol = Polygon(nok)
    if not pol.is_valid or pol.area <= 0.0:
        from shapely.validation import explain_validity
        raise AssemblyError('profile_invalid',
                            f'part {pid}: the (x, r) profile is not a simple '
                            'closed polygon with area '
                            f'({explain_validity(pol)})', pid)
    if pol.bounds[1] < -CURVE_SAGITTA_MM:
        raise AssemblyError('profile_crosses_axis',
                            f'part {pid}: the profile goes below r = 0', pid)
    return pol


def _revolve_section(geo, pid):
    _axes_ok(geo, pid)
    nok = [(_num(x, 'profile x', pid), _num(r, 'profile r', pid,
                                            minimum=0.0))
           for x, r in _profile_key(geo, pid)]
    if len(nok) > 1 and nok[0] == nok[-1]:
        nok = nok[:-1]
    et = geo.get('edge_tags') or [[] for _ in nok]
    if len(et) != len(nok):
        raise AssemblyError('edge_tags_mismatch',
                            f'part {pid}: edge_tags must list one set per '
                            f'profile edge ({len(nok)})', pid)
    kenar = [Edge(nok[i], nok[(i + 1) % len(nok)], tuple(et[i]))
             for i in range(len(nok))]
    return _polygon(nok, pid), kenar


def _curve_section(geo, pid):
    _axes_ok(geo, pid)
    seg = geo.get('segments')
    et = geo.get('edge_tags')
    if not isinstance(seg, list) or not seg:
        raise AssemblyError('field_missing',
                            f'part {pid}: geometry.segments is missing', pid)
    if et is None:
        et = [[] for _ in seg]
    if len(et) != len(seg):
        raise AssemblyError('edge_tags_mismatch',
                            f'part {pid}: edge_tags must list one set per '
                            f'segment ({len(seg)})', pid)
    nok, kenar = [], []
    for s, tags in zip(seg, et):
        if s.get('type') not in CURVE_SEGMENT_TYPES:
            raise AssemblyError('curve_segment_invalid',
                                f'part {pid}: unknown segment type', pid)
        p = [(_num(x, 'segment x', pid), _num(r, 'segment r', pid,
                                              minimum=0.0))
             for x, r in s['points']]
        if s['type'] == 'arc':
            p = _arc_points(*p)
        elif s['type'] == 'bspline_interp':
            p = _spline_points(dict(s, points=p))
        kenar.extend(Edge(a, b, tuple(tags)) for a, b in zip(p, p[1:]))
        nok.extend(p[:-1])
    return _polygon(nok, pid), kenar


def _rect(x0, x1, r0, r1):
    return Polygon([(x0, r0), (x1, r0), (x1, r1), (x0, r1)])


def _polygon_edges(pol):
    halka = list(pol.exterior.coords)[:-1]
    return [Edge(halka[i], halka[(i + 1) % len(halka)], ())
            for i in range(len(halka))]


def _torus_section(geo, pid):
    R = _num(geo.get('R_center_mm'), 'R_center_mm', pid, positive=True)
    rf = _num(geo.get('r_flow_mm'), 'r_flow_mm', pid, positive=True)
    et = _num(geo.get('wall_mm'), 'wall_mm', pid, positive=True)
    x = _num(geo.get('x_mm'), 'x_mm', pid)
    if rf + et >= R:
        raise AssemblyError('torus_self_intersects',
                            f'part {pid}: r_flow + wall must be smaller than '
                            'R_center', pid)
    dis = circle_points(x, R, rf + et)
    return Polygon(dis, [circle_points(x, R, rf)])


def _ring_list(sec, pid):
    """``section_xy_mm``: ``{outer, holes}`` ya da yalnız dış halka."""
    if isinstance(sec, dict):
        dis, delik = sec.get('outer'), sec.get('holes') or []
    else:
        dis, delik = sec, []
    if not isinstance(dis, (list, tuple)) or len(dis) < 3:
        raise AssemblyError('field_missing',
                            f'part {pid}: section_xy_mm.outer needs >= 3 '
                            'points', pid)

    def _nok(h):
        return [(_num(a, 'section y', pid), _num(b, 'section z', pid))
                for a, b in h]
    return _nok(dis), [_nok(h) for h in delik]


def _extrude(geo, pid):
    dis, delik = _ring_list(geo.get('section_xy_mm'), pid)
    x0 = _num(geo.get('x0'), 'x0', pid)
    x1 = _num(geo.get('x1'), 'x1', pid)
    if x1 <= x0:
        raise AssemblyError('field_out_of_range',
                            f'part {pid}: x1 must be > x0', pid)
    yz = Polygon(dis, delik)
    if not yz.is_valid or yz.area <= 0.0:
        raise AssemblyError('profile_invalid',
                            f'part {pid}: section_xy_mm is not a valid '
                            'polygon', pid)
    from shapely.geometry import Point
    r_dis = max(math.hypot(*p) for p in yz.exterior.coords)
    r_ic = 0.0 if yz.contains(Point(0.0, 0.0)) else \
        yz.distance(Point(0.0, 0.0))
    return _rect(x0, x1, r_ic, r_dis), yz


def _extrude_ports(geo, pid):
    """Planın port ilkelleriyle yazdığı tane (CV-11): dolu daire eksi portlar.

    Portlar tanenin yalnız bir bölümünde olabilir (kanatçıklı tane): kesit
    ``[(x0, x1, çokgen)]`` dilimleridir. Döner ``(zarf, dilimler)``."""
    from shapely.geometry import Point
    x0 = _num(geo.get('x0_mm'), 'x0_mm', pid)
    x1 = _num(geo.get('x1_mm'), 'x1_mm', pid)
    R = _num(geo.get('outer_radius_mm'), 'outer_radius_mm', pid,
             positive=True)
    if x1 <= x0:
        raise AssemblyError('field_out_of_range',
                            f'part {pid}: x1_mm must be > x0_mm', pid)
    disk = Polygon(circle_points(0.0, 0.0, R))
    portlar = []
    for p in geo['ports']:
        bos = []
        for q in p['primitives']:
            if q['type'] == 'circle':
                nok = circle_points(*map(float, q['center_mm']),
                                    float(q['r_mm']))
            elif q['type'] == 'polygon':
                nok = q['points_mm']
            else:       # yay kenarlı ya da helisel hibrit portu
                from hrma.export.cad_hybrid_ports import section_slabs_mm
                portlar.extend(
                    (a, b, Polygon(n)) for a, b, n in section_slabs_mm(
                        q, float(p['x0_mm']), float(p['x1_mm'])))
                continue
            bos.append(Polygon(nok))
        portlar.append((float(p['x0_mm']), float(p['x1_mm']),
                        unary_union([b.buffer(0.0) for b in bos])))
    xs = sorted({x0, x1} | {min(max(x, x0), x1)
                            for a, b, _g in portlar for x in (a, b)})
    dilim, r_ic = [], R
    for a, b in zip(xs, xs[1:]):
        yz = disk.difference(unary_union(
            [g for pa, pb, g in portlar if pa < b and pb > a]))
        if yz.geom_type != 'Polygon' or yz.is_empty:
            raise AssemblyError('profile_invalid', f'part {pid}: the ports '
                                'cut the grain into separate pieces', pid)
        dilim.append((a, b, yz))
        r_ic = min(r_ic, 0.0 if yz.contains(Point(0.0, 0.0))
                   else yz.distance(Point(0.0, 0.0)))
    return _rect(x0, x1, r_ic, R), dilim


def weld_leg_mm(throat_mm):
    """Eşit bacaklı köşe kaynağında bacak = boğaz·√2 (45° dik üçgen)."""
    return throat_mm * math.sqrt(2.0)


def _weld_section(geo, pid):
    """Köşe kaynağı kesiti: dik köşesi (``x_mm``, ``r_mm``), bacakları
    ``leg_x`` ve ``leg_r`` işaretleri yönünde."""
    if geo.get('profile_rz_mm'):        # eğri yüze oturan kordon
        return _polygon([(_num(x, 'weld x', pid),
                          _num(r, 'weld r', pid, minimum=0.0))
                         for x, r in geo['profile_rz_mm']], pid)
    bogaz = _num(geo.get('throat_mm'), 'throat_mm', pid, positive=True)
    x = _num(geo.get('x_mm'), 'x_mm (weld corner)', pid)
    r = _num(geo.get('r_mm'), 'r_mm (weld corner)', pid, minimum=0.0)
    sx, sr = geo.get('leg_x'), geo.get('leg_r')
    if sx not in (1, -1) or sr not in (1, -1):
        raise AssemblyError('field_missing',
                            f'part {pid}: leg_x and leg_r must be +1 or -1 '
                            '(weld leg directions)', pid)
    h = weld_leg_mm(bogaz)
    ucgen = _polygon([(x, r), (x + sx * h, r), (x, r + sr * h)], pid)
    return ucgen


#: Eksene paralel ama kaçık, konik profilli gövdede denetim dilimi sayısı.
PLACED_TAPER_SLICES = 8


def _slab_stack(kesit, x_of, dilim=PLACED_TAPER_SLICES):
    """Yerel profilin eksene paralel dilimleri. Konik parçada dilimin en
    geniş ve en dar yarıçapı alınır: denetim temkinli tarafta kalır."""
    xs = sorted({p[0] for p in kesit.exterior.coords})
    out = []
    for a, b in zip(xs, xs[1:]):
        if b - a <= 1e-9:
            continue
        orta = kesit.intersection(_rect(a, b, -1.0, kesit.bounds[3] + 1.0))
        for g in getattr(orta, 'geoms', [orta]):
            if g.geom_type != 'Polygon' or g.area <= 0.0:
                continue
            duz = len({round(p[1], 9) for p in g.exterior.coords}) == 2
            n = 1 if duz else dilim
            for i in range(n):
                u, v = a + (b - a) * i / n, a + (b - a) * (i + 1) / n
                k = g.intersection(_rect(u, v, -1.0, g.bounds[3] + 1.0))
                if k.is_empty or k.area <= 0.0:
                    continue
                p, q = sorted((x_of(u), x_of(v)))
                out.append(Segment(p, q, max(0.0, k.bounds[1]),
                                   k.bounds[3]))
    return out


def _placed_model(rec):
    pid, geo = rec['id'], rec['geometry']
    if geo.get('segments'):
        kesit, kenar = _curve_section(geo, pid)
    else:
        kesit, kenar = _revolve_section(geo, pid)
    yer = geo.get('placement')
    if not isinstance(yer, list) or len(yer) != 1 or \
            not isinstance(yer[0], dict):
        raise AssemblyError('placement_missing',
                            f'part {pid}: revolve_placed needs exactly one '
                            'placement {origin_mm, axis}', pid)
    o = [_num(v, 'placement.origin_mm', pid) for v in
         yer[0].get('origin_mm') or ()]
    e = [_num(v, 'placement.axis', pid) for v in yer[0].get('axis') or ()]
    if len(o) != 3 or len(e) != 3 or math.hypot(*e) == 0.0:
        raise AssemblyError('placement_missing',
                            f'part {pid}: origin_mm and axis need three '
                            'components', pid)
    n = math.hypot(*e)
    e = [v / n for v in e]
    m = PartModel(rec, 'revolve_placed', placed=(kesit, tuple(o), tuple(e)))
    if math.hypot(e[1], e[2]) <= 1e-9:
        yon = 1 if e[0] > 0 else -1

        def x_of(s_):
            return o[0] + yon * s_
        R = math.hypot(o[1], o[2])
        if R <= 1e-9:                       # motor ekseninde: düz dönel parça
            m.section = Polygon([(x_of(x), r) for x, r in
                                 kesit.exterior.coords])
            m.edges = [Edge((x_of(k.p[0]), k.p[1]), (x_of(k.q[0]), k.q[1]),
                            k.tags) for k in kenar]
            return m
        m.instances = [Instance(R, math.degrees(math.atan2(o[2], o[1])), yon,
                                o[0], _slab_stack(kesit, x_of))]
        return m
    if abs(e[0]) > 1e-9 or abs(o[1] * e[2] - o[2] * e[1]) > 1e-6:
        raise AssemblyError('placement_axis_unsupported',
                            f'part {pid}: the axis must be parallel to the '
                            'motor axis or cross it at a right angle', pid)
    kay = o[1] * e[1] + o[2] * e[2]
    m.radial = Radial(o[0], math.degrees(math.atan2(e[2], e[1])),
                      Polygon([(kay + x, r) for x, r in
                               kesit.exterior.coords]))
    return m


# ---------------------------------------------------------------------------
# Standart parça
# ---------------------------------------------------------------------------
def standard_family(standard, pid=None):
    ad = str(standard or '').strip()
    for aile, satir in STANDARD_FAMILIES.items():
        if any(ad == s or ad.startswith(s + ':') or ad.startswith(s + ' ')
               for s in satir['standards']):
            return aile
    raise AssemblyError('standard_unknown',
                        f'part {pid}: the standard is not one of the '
                        'assembly families '
                        f'{sorted(s for v in STANDARD_FAMILIES.values() for s in v["standards"])}',
                        pid)


def standard_dimensions(record):
    """Standart parçanın tablo ölçüleri KAYITTAN: ``geometry.dimensions_mm``,
    ``geometry``nin kendisi, sonra ``dims``. Eksik ölçü adıyla ret."""
    pid = record.get('id')
    geo = record['geometry']
    aile = standard_family(geo.get('standard'), pid)
    kaynaklar = [geo.get('dimensions_mm') or {}, geo,
                 record.get('dims') or {}]
    out, eksik = {}, []
    for ad, yazimlar in STANDARD_FAMILIES[aile]['dims'].items():
        deger = None
        for k in kaynaklar:
            for y in yazimlar:
                v = k.get(y) if isinstance(k, dict) else None
                if isinstance(v, dict):
                    v = v.get('value')
                if v is not None:
                    deger = v
                    break
            if deger is not None:
                break
        if deger is None:
            eksik.append(ad)
        else:
            out[ad] = _num(deger, ad, pid, positive=True)
    if eksik:
        raise AssemblyError('standard_dimensions_missing',
                            f'part {pid}: the record does not carry the '
                            f'table dimensions {eksik} of '
                            f'{geo.get("standard")}; they are not derived',
                            pid)
    return aile, out


def _placements(geo, pid, yonlu):
    liste = geo.get('placement')
    if not isinstance(liste, list) or not liste:
        raise AssemblyError('placement_missing',
                            f'part {pid}: geometry.placement[] is empty', pid)
    for e in liste:
        x = _num(e.get('x_mm'), 'placement.x_mm', pid)
        yon = _direction(e.get('direction'), pid, required=yonlu)
        R = e.get('ring_r_mm')
        if R is None and e.get('bolt_circle_diameter_mm') is not None:
            R = _num(e['bolt_circle_diameter_mm'],
                     'bolt_circle_diameter_mm', pid) / 2.0
        if R is None and not yonlu:
            R = 0.0
        R = _num(R, 'placement.ring_r_mm', pid, minimum=0.0)
        if 'count' in e:
            n = _count(e['count'], 'placement.count', pid)
            faz = _num(e.get('phase_deg', 0.0), 'placement.phase_deg', pid)
            for i in range(n):
                yield x, R, faz + 360.0 * i / n, yon
        else:
            yield x, R, _num(e.get('angle_deg', 0.0), 'placement.angle_deg',
                             pid), yon


def _stack(aile, o, x, yon):
    """Oturma yüzü ``x``, gövde yönü ``yon`` olan parçanın dilimleri."""
    def seg(a, b, ri, ro, sekil='cylinder'):
        u, v = x + yon * a, x + yon * b
        return Segment(min(u, v), max(u, v), ri, ro, sekil)
    kose = 1.0 / math.cos(math.pi / 6.0)
    if aile == 'hex_bolt':
        return [seg(-o['head_height_mm'], 0.0, 0.0,
                    o['across_flats_mm'] / 2.0 * kose, 'hexagon'),
                seg(0.0, o['length_mm'], 0.0, o['d_mm'] / 2.0)]
    if aile == 'socket_screw':
        return [seg(-o['head_height_mm'], 0.0, 0.0,
                    o['head_diameter_mm'] / 2.0),
                seg(0.0, o['length_mm'], 0.0, o['d_mm'] / 2.0)]
    if aile == 'hex_nut':
        return [seg(0.0, o['height_mm'], o['d_mm'] / 2.0,
                    o['across_flats_mm'] / 2.0 * kose, 'hexagon')]
    return [seg(0.0, o['thickness_mm'], o['inner_diameter_mm'] / 2.0,
                o['outer_diameter_mm'] / 2.0)]


def _standard_model(rec):
    pid = rec['id']
    geo = rec['geometry']
    aile, o = standard_dimensions(rec)
    if aile in AXISYMMETRIC_FAMILIES:
        yer = list(_placements(geo, pid, yonlu=False))
        if len(yer) != 1 or yer[0][1] != 0.0:
            raise AssemblyError('placement_invalid',
                                f'part {pid}: a ring sits once on the motor '
                                'axis (ring_r_mm = 0)', pid)
        x = yer[0][0]
        if aile == 'oring':
            r = o['section_diameter_mm'] / 2.0
            R = o['inner_diameter_mm'] / 2.0 + r
            kesit = Polygon(circle_points(x, R, r))
        else:
            t = o['thickness_mm'] / 2.0
            kesit = _rect(x - t, x + t, o['inner_diameter_mm'] / 2.0,
                          o['outer_diameter_mm'] / 2.0)
            if not kesit.is_valid or kesit.area <= 0:
                raise AssemblyError('field_out_of_range',
                                    f'part {pid}: outer diameter must exceed '
                                    'inner diameter', pid)
        return PartModel(rec, 'standard_part', section=kesit,
                         exact_section=aile != 'oring',
                         edges=_polygon_edges(kesit), family=aile, std=o)
    orn = [Instance(R, a, yon, x, _stack(aile, o, x, yon))
           for x, R, a, yon in _placements(geo, pid, yonlu=True)]
    return PartModel(rec, 'standard_part', instances=orn, family=aile, std=o)


# ---------------------------------------------------------------------------
# Özellikler (delik, oluk, kanal)
# ---------------------------------------------------------------------------
def _axial_intervals(kesit, r):
    """Kesitin ``r`` yarıçapındaki dolu x aralıkları."""
    b = kesit.bounds
    k = kesit.intersection(LineString([(b[0] - 1.0, r), (b[2] + 1.0, r)]))
    parcalar = getattr(k, 'geoms', [k])
    return [(g.bounds[0], g.bounds[2]) for g in parcalar
            if g.length > 0.0]


def _hole_extent(model, r, h, pid):
    """Deliğin eksenel boyu: ``depth`` ve ``x_mm`` alanlarından."""
    derinlik = h.get('depth')
    x_ref = h.get('x_mm')
    if isinstance(derinlik, (int, float)) and not isinstance(derinlik, bool):
        t = _num(derinlik, 'holes.depth', pid, positive=True)
        x = _num(x_ref, 'holes.x_mm (depth datum)', pid)
        yon = _direction(h.get('direction'), pid)
        return min(x, x + yon * t), max(x, x + yon * t), x
    if derinlik not in (None, 'through'):
        raise AssemblyError('field_missing',
                            f"part {pid}: holes.depth must be 'through' or a "
                            'number of mm', pid)
    ara = _axial_intervals(model.section, r)
    if x_ref is not None:
        x_ref = _num(x_ref, 'holes.x_mm', pid)
        tol = contact_tolerance_mm()
        ara = [a for a in ara if a[0] - tol <= x_ref <= a[1] + tol]
    if len(ara) != 1:
        raise AssemblyError(
            'hole_depth_ambiguous',
            f'part {pid}: a through hole at this radius meets {len(ara)} '
            'separate walls of the parent; give holes.x_mm on the wall to '
            'drill', pid)
    return ara[0][0], ara[0][1], (ara[0][1] if x_ref is None else x_ref)


def _add_holes(model, liste, pid, feature=None):
    for h in liste:
        n = _count(h.get('count', h.get('n')), 'holes.count', pid)
        d = _num(h.get('d_mm'), 'holes.d_mm', pid, positive=True)
        R = _num(h.get('ring_r_mm'), 'holes.ring_r_mm', pid, minimum=0.0)
        faz = _num(h.get('phase_deg', 0.0) or 0.0, 'holes.phase_deg', pid)
        eg = _num(h.get('incline_deg', 0.0) or 0.0, 'holes.incline_deg', pid)
        tg = _num(h.get('tangential_deg', 0.0) or 0.0,
                  'holes.tangential_deg', pid)
        if abs(eg) > 90.0 or abs(tg) >= 90.0 or (abs(eg) == 90.0 and tg):
            raise AssemblyError('hole_direction_invalid',
                                f'part {pid}: hole inclination must stay '
                                'within 90 deg of the motor axis', pid)
        if abs(eg) == 90.0:
            # Radyal delik (port): x_mm eksen düzlemi, ring_r_mm delinecek
            # etin içinde bir yarıçap; boy o etin kendisidir.
            x_ref = _num(h.get('x_mm'), 'holes.x_mm (radial hole)', pid)
            x0, x1 = x_ref - d / 2.0, x_ref + d / 2.0
        else:
            x0, x1, x_ref = _hole_extent(model, R, h, pid)
        havsa = h.get('counterbore')
        for i in range(n):
            a = faz + 360.0 * i / n
            model.holes.append(Hole(str(h.get('circuit') or 'holes'), R, a, d,
                                    x0, x1, x_ref, eg, tg, feature))
            if havsa:
                dh = _num(havsa.get('d_mm'), 'counterbore.d_mm', pid,
                          positive=True)
                t = _num(havsa.get('depth_mm'), 'counterbore.depth_mm', pid,
                         positive=True)
                on = havsa.get('side', 'fore') == 'fore'
                model.holes.append(Hole(
                    'counterbore', R, a, dh, x0 if on else x1 - t,
                    x0 + t if on else x1, x_ref, eg, tg, feature, d))


def _axis_bore(model, d, x0, x1, pid):
    """Motor eksenindeki delik döneldir: kesitten doğrudan düşülür (yoksa
    içinden geçen dönel parça çakışıyor görünür)."""
    yeni = model.section.difference(_rect(x0, x1, -1.0, d / 2.0))
    if yeni.geom_type != 'Polygon' or yeni.is_empty:
        raise AssemblyError('hole_splits_parent',
                            f'part {pid}: the bore on the axis cuts '
                            f'{model.id} into separate pieces', pid)
    model.section = yeni
    model.edges = _retag(yeni, model.edges)
    model.axis_bores.append((d, x0, x1))


def _windows(model, f, pid):
    """``channel_windows``: ete açılan ``n`` dikdörtgen pencere (kanal ⟷
    manifold geçişi). Yanakları meridyen düzlemine paralel, kanalla aynı
    model."""
    n = _count(f.get('count'), 'interfaces.count', pid)
    w = _num(f.get('width_mm'), 'interfaces.width_mm', pid, positive=True)
    boy = _num(f.get('length_mm'), 'interfaces.length_mm', pid,
               positive=True)
    orta = f.get('x_mm')
    orta = orta if isinstance(orta, (list, tuple)) else [orta]
    for x in orta:
        x = _num(x, 'interfaces.x_mm', pid)
        k = model.section.intersection(_rect(
            x - boy / 2.0, x + boy / 2.0, 0.0,
            model.section.bounds[3] + 1.0))
        if k.geom_type != 'Polygon' or k.is_empty:
            raise AssemblyError('hole_depth_ambiguous',
                                f'part {pid}: the window does not meet one '
                                f'single wall of {model.id}', pid)
        _x0, r0, _x1, r1 = k.bounds
        faz = float(f.get('phase_deg') or 0.0)
        if f.get('r_to_mm') is not None:    # kör pencere: dip yarıçapı
            r0 = max(r0, _num(f['r_to_mm'], 'interfaces.r_to_mm', pid,
                              minimum=0.0) + w)
        # Aynı düzlemdeki kanala açılan pencere kanalla TEK boşluktur.
        for kn in model.channels:
            if kn.get('built_in') and kn['count'] == n and \
                    kn['width_mm'] == w and kn['phase_deg'] == faz:
                pen = _rect(x - boy / 2.0, x + boy / 2.0, r0 - w,
                            0.5 * (r0 + r1))
                kn['region'] = unary_union([kn['region'], pen])
                kn['windows'].append(pen)
                break
        else:
            kn = None
        if kn is not None:
            continue
        if n * w >= 2.0 * math.pi * r0:
            raise AssemblyError('fit_failed',
                                f'part {pid}: the windows do not fit on the '
                                'circumference', pid)
        model.channels.append({
            'feature': pid, 'count': n, 'width_mm': w,
            'phase_deg': faz,
            'offset_mm': 0.0, 'depth_mm': r1 - r0,
            'region': _rect(x - boy / 2.0, x + boy / 2.0, r0 - w,
                            r1 + w)})


def _bore(model, d, pid, feature, x_mm=None, R=0.0, aci=0.0, radyal=False,
          n=1, dip=None):
    """Tek çaplı delik; o yerde et yoksa işlem yoktur (kayıt deliği zaten
    profilinde açık çizmiştir). Döner: açılan delik sayısı."""
    if model.radial is not None:
        # Aynı eksenli gövde (dişli yuva): delik profilinde açık olmalı.
        ic = model.radial.local.intersection(_rect(
            model.radial.local.bounds[0], model.radial.local.bounds[2], -1.0,
            d / 2.0 - contact_tolerance_mm()))
        if ic.area > 0.0:
            raise AssemblyError('interface_not_applied',
                                f'part {pid}: {model.id} is drawn without '
                                'its bore', pid)
        return 0
    if model.section is None:
        raise AssemblyError('feature_parent_missing',
                            f'part {pid}: {model.id} is not a revolved part',
                            pid)
    if radyal:
        k = model.section.intersection(LineString(
            [(x_mm, 0.0), (x_mm, model.section.bounds[3] + 1.0)]))
        etler = [g.bounds for g in getattr(k, 'geoms', [k]) if g.length > 0]
        if not etler:
            return 0
        if len(etler) > 1:
            raise AssemblyError('hole_depth_ambiguous',
                                f'part {pid}: the radial bore meets '
                                f'{len(etler)} walls of {model.id}', pid)
        r_ic, r_dis = etler[0][1], etler[0][3]
        if dip is not None:
            dip = _num(dip, 'interfaces.r_to_mm', pid, minimum=0.0)
            if dip >= r_dis:
                return 0            # delik bu parçaya ulaşmıyor
            r_ic = max(r_ic, dip)
        if n > 1 and n * d >= 2.0 * math.pi * r_ic:
            raise AssemblyError('bore_depth_missing',
                                f'part {pid}: {n} radial bores merge before '
                                f'they leave {model.id}; the record must '
                                'state the bottom radius (r_to_mm)', pid)
        for i in range(n):
            model.holes.append(Hole('bore', 0.5 * (r_ic + r_dis),
                                    aci + 360.0 * i / n, d,
                                    x_mm - d / 2.0, x_mm + d / 2.0, x_mm,
                                    90.0, 0.0, feature, r_stop=dip or 0.0))
        return n
    b = model.section.bounds
    k = model.section.intersection(_rect(b[0], b[2],
                                         max(0.0, R - d / 2.0), R + d / 2.0))
    if k.is_empty or k.area <= 0.0:
        return 0
    x0, x1 = k.bounds[0], k.bounds[2]
    if R == 0.0:
        _axis_bore(model, d, x0, x1, pid)
        return 1
    for i in range(n):
        model.holes.append(Hole('bore', R, aci + 360.0 * i / n, d, x0, x1,
                                x1, 0.0, 0.0, feature))
    return n


def _own_features(model, geo, pid):
    """``geometry.features[]``: parçanın kendi delikleri ve havşası."""
    for f in geo.get('features') or []:
        op = f.get('op')
        if op == 'bore':
            d = _num(f.get('d_mm'), 'features.d_mm', pid, positive=True)
            a = _num(f.get('angle_deg', 0.0), 'features.angle_deg', pid)
            if f.get('axis') == 'radial':
                _bore(model, d, pid, None, radyal=True, aci=a,
                      x_mm=_num(f.get('x_mm'), 'features.x_mm', pid))
            else:
                _bore(model, d, pid, None, aci=a, R=_num(
                    f.get('ring_r_mm', 0.0), 'features.ring_r_mm', pid,
                    minimum=0.0))
        elif op == 'counterbore':
            oran = _num(f.get('d_ratio'), 'features.d_ratio', pid,
                        positive=True)
            t = _num(f.get('depth_mm'), 'features.depth_mm', pid,
                     positive=True)
            on = f.get('from', 'back_face') == 'back_face'
            # Devreye özgü kör başlangıç: yakıt orifisi arka yüze (öteki
            # iticinin kubbesine) açılmaz, besleme geçişinden başlar.
            kor = f.get('blind_start_mm') or {}
            for h in [q for q in model.holes if q.circuit != 'bore']:
                if on and h.circuit in kor:
                    x_k = _num(kor[h.circuit], 'features.blind_start_mm', pid)
                    if not h.x0 < x_k < h.x0 + t:
                        raise AssemblyError(
                            'field_out_of_range', f'part {pid}: the blind '
                            'start must lie inside the counterbore', pid)
                    dip = h.x0 + t
                    y, z = h.at(dip)
                    model.holes.append(Hole(
                        'counterbore', math.hypot(y, z),
                        math.degrees(math.atan2(z, y)), h.d * oran, x_k, dip,
                        dip))
                    h.x0 = dip
                    h.meets_counterbore = 'fore'
                    continue
                if t >= h.x1 - h.x0:
                    raise AssemblyError('field_out_of_range',
                                        f'part {pid}: the counterbore is as '
                                        'deep as the wall', pid)
                dip = h.x0 + t if on else h.x1 - t
                y, z = h.at(dip)
                model.holes.append(Hole(
                    'counterbore', math.hypot(y, z),
                    math.degrees(math.atan2(z, y)), h.d * oran,
                    h.x0 if on else dip, dip if on else h.x1, dip))
                if on:
                    h.x0 = dip
                else:
                    h.x1 = dip
                h.meets_counterbore = 'fore' if on else 'aft'
        elif op in ('chamfer', 'fillet') and f.get('appearance') is True:
            continue                # görünüş (B1 §3.7): montaj hesabına girmez
        else:
            raise AssemblyError('feature_unknown',
                                f'part {pid}: geometry.features carries an '
                                'operation the assembly cannot apply', pid)


#: ``interfaces[].kind`` -> kaynaklı (ayrılmaz) bağlantı.
WELD_INTERFACES = ('full_penetration_weld',
                   'fillet_or_full_penetration_weld')
#: Geometriye dokunmayan bildirimler (hesabın kabulü ya da dış arayüz).
INFORMATIVE_INTERFACES = ('edge_clamp', 'feed_line_butt_weld', 'butt_weld',
                          'envelope')


def _cross_features(modeller, adlar, rec, coz):
    """Kaydın BAŞKA parçalarda istediği işlemler (``cuts``, ``interfaces``).
    Uygulanamayan işlem ``issues``e yazılır; sessizce atlanmaz."""
    pid = rec['id']
    m = modeller.get(pid)

    def sorun(kod, metin, hedef=None):
        modeller.issues.append({'code': kod, 'part': pid, 'target': hedef,
                                'message': metin})
    for c in rec.get('cuts') or ():
        hedef = c.get('parent')
        try:
            if c.get('op') != 'groove':
                raise AssemblyError('feature_unknown', 'unknown cut', pid)
            ana = coz(hedef, pid, 'cuts.parent')
            _apply_groove(ana, dict(c, kind='groove'), pid)
        except AssemblyError as exc:
            sorun(exc.code, str(exc), hedef)
    kaynak = []
    for f in rec.get('interfaces') or ():
        tur = f.get('kind')
        if tur in WELD_INTERFACES:
            hedef = f.get('with')
            if hedef in modeller or hedef in adlar:
                kaynak.append(hedef if hedef in modeller else adlar[hedef])
            else:
                sorun('feature_parent_missing',
                      'the part it is welded to is not in this assembly',
                      hedef)
            continue
        if tur in INFORMATIVE_INTERFACES:
            continue
        if tur not in ('threaded_bore', 'axial_bore', 'radial_bore',
                       'radial_bores', 'channel_windows'):
            sorun('interface_not_applied',
                  f'interface kind {tur!r} is not cut by the assembly',
                  ', '.join(map(str, f.get('in_parts') or ())))
            continue
        for hedef in f.get('in_parts') or ():
            try:
                ana = coz(hedef, pid, 'interfaces.in_parts')
                if tur == 'channel_windows':
                    _windows(ana, f, pid)
                    continue
                d = _num(f.get('d_mm'), 'interfaces.d_mm', pid,
                         positive=True)
                if tur in ('radial_bore', 'radial_bores'):
                    _bore(ana, d, pid, pid, radyal=True,
                          x_mm=_num(f.get('x_mm'), 'interfaces.x_mm', pid),
                          aci=float(f.get('angle_deg') or 0.0),
                          n=_count(f.get('count', 1), 'interfaces.count',
                                   pid), dip=f.get('r_to_mm'))
                elif m is not None and m.instances:
                    i = m.instances[0]
                    _bore(ana, d, pid, pid, R=i.ring_r, aci=i.angle_deg)
                else:
                    _bore(ana, d, pid, pid)
            except AssemblyError as exc:
                sorun(exc.code, str(exc), hedef)
    if m is not None and kaynak:
        m.welded_to = tuple(kaynak)


def radial_wall(kesit, x, r, a):
    """Radyal deliğin (yarıçap ``a``) deldiği et: ``[x − a, x + a]``
    şeridinde ``(x, r)`` noktasını içeren kesit parçası ve altındaki ilk
    başka ete kadar boşluk. Et yoksa ``(None, None)``."""
    b = kesit.bounds
    k = kesit.intersection(_rect(x - a, x + a, -1.0, b[3] + 1.0))
    parcalar = [g for g in getattr(k, 'geoms', [k])
                if g.geom_type == 'Polygon' and g.area > 0.0]
    from shapely.geometry import Point
    et = next((g for g in parcalar if g.buffer(1e-9).contains(
        Point(x, r))), None)
    if et is None:
        return None, None
    alt = [et.distance(g) for g in parcalar if g is not et
           and g.bounds[1] < et.bounds[1]]
    return et, min(alt, default=et.bounds[1])


def groove_rectangle(geo, kesit, pid):
    """Oluğun (x, r) dikdörtgeni; açık yönü ebeveyn kesitinden bulunur.

    Döner ``(dikdörtgen, tür, açık yön)``; açık yön ``face`` için ±x,
    ``radial`` için ±r (oluğun ağzının baktığı taraf)."""
    tur = geo.get('type')
    if geo.get('profile_rz_mm') is not None and tur in ('face', 'radial'):
        b = _polygon([(_num(x, 'groove x', pid), _num(r, 'groove r', pid))
                      for x, r in geo['profile_rz_mm']], pid).bounds
        geo = ({'type': 'radial', 'x0_mm': b[0], 'x1_mm': b[2],
                'd_inner_mm': 2.0 * b[1], 'd_outer_mm': 2.0 * b[3]}
               if tur == 'radial' else
               {'type': 'face', 'd_inner_mm': 2.0 * b[1],
                'd_outer_mm': 2.0 * b[3], 'depth_mm': b[2] - b[0],
                # Açık yüz: oluğun, ebeveyn etinin bittiği x'i.
                'x_mm': min((b[0], b[2]), key=lambda x: min(
                    abs(x - v) for a in _axial_intervals(
                        kesit, 0.5 * (b[1] + b[3])) or [(math.inf,
                                                         math.inf)]
                    for v in a))})
    if tur not in ('face', 'radial'):
        raise AssemblyError('field_missing',
                            f"part {pid}: groove type must be 'face' or "
                            "'radial'", pid)
    di, do = geo.get('d_inner_mm'), geo.get('d_outer_mm')
    der = geo.get('depth_mm')
    if tur == 'face':
        gen = geo.get('width_mm')
        if do is None and di is not None and gen is not None:
            do = di + 2.0 * gen
        if di is None and do is not None and gen is not None:
            di = do - 2.0 * gen
        r0 = _num(di, 'd_inner_mm', pid, minimum=0.0) / 2.0
        r1 = _num(do, 'd_outer_mm', pid, positive=True) / 2.0
        t = _num(der, 'depth_mm', pid, positive=True)
        x = _num(geo.get('x_mm'), 'x_mm (groove face)', pid)
        adaylar = [(_rect(x, x + t, r0, r1), -1), (_rect(x - t, x, r0, r1),
                                                   1)]
    else:
        if geo.get('x0_mm') is not None and geo.get('x1_mm') is not None:
            x0 = _num(geo['x0_mm'], 'x0_mm', pid)
            x1 = _num(geo['x1_mm'], 'x1_mm', pid)
        else:
            g = _num(geo.get('width_mm'), 'width_mm', pid, positive=True)
            x = _num(geo.get('x_mm'), 'x_mm (groove mid-plane)', pid)
            x0, x1 = x - g / 2.0, x + g / 2.0
        if (di is None) == (do is None) and di is None:
            raise AssemblyError('field_missing',
                                f'part {pid}: a radial groove needs '
                                'd_inner_mm or d_outer_mm', pid)
        if di is None or do is None:
            t = _num(der, 'depth_mm', pid, positive=True)
            di = do - 2.0 * t if di is None else di
            do = di + 2.0 * t if do is None else do
        r0 = _num(di, 'd_inner_mm', pid, minimum=0.0) / 2.0
        r1 = _num(do, 'd_outer_mm', pid, positive=True) / 2.0
        adaylar = [(_rect(x0, x1, r0, r1), None)]
    if adaylar[0][0].area <= 0.0:
        raise AssemblyError('field_out_of_range',
                            f'part {pid}: the groove rectangle has no area',
                            pid)
    dolu = [(p, y) for p, y in adaylar
            if p.intersection(kesit).area >= 0.5 * p.area]
    if len(dolu) != 1:
        raise AssemblyError('groove_outside_parent',
                            f'part {pid}: the groove does not cut into its '
                            'parent at one face', pid)
    dik, yon = dolu[0]
    if yon is None:
        # Ağız hangi tarafta? Oluğun hemen üstü/altı ebeveynde boş olan yan.
        a, b, c, d = dik.bounds
        eps = min(0.01, (d - b) / 10.0)
        ust = _rect(a, c, d, d + eps).intersection(kesit).area
        alt = _rect(a, c, max(0.0, b - eps), b).intersection(kesit).area
        if (ust == 0.0) == (alt == 0.0):
            raise AssemblyError('groove_outside_parent',
                                f'part {pid}: the radial groove does not open '
                                'on one cylindrical face of its parent', pid)
        yon = 1 if ust == 0.0 else -1
    return dik, tur, yon


def _apply_groove(m, geo, pid):
    dik, gtur, yon = groove_rectangle(geo, m.section, pid)
    yeni = m.section.difference(dik)
    if yeni.geom_type != 'Polygon':
        raise AssemblyError('groove_splits_parent',
                            f'part {pid}: the groove cuts its parent into '
                            'separate pieces', pid)
    m.section = yeni
    m.edges = _retag(yeni, m.edges)
    m.grooves.append({'feature': pid, 'rect': dik, 'type': gtur,
                      'opens': yon})
    R = geo.get('corner_radius_mm')
    if R is not None:
        m.rounded.extend(_groove_corners(dik, gtur, yon, _num(
            R, 'corner_radius_mm', pid, positive=True)))


def _groove_corners(dik, tur, yon, R):
    """Oluğun dibindeki iki iç köşe: ``[((x, r), (u, v), R), ...]``; ``u`` ve
    ``v`` köşeden oluğun içine giden iki birim yön (eksene dik ve paralel)."""
    x0, r0, x1, r1 = dik.bounds
    if tur == 'face':
        x, d = (x0, 1.0) if yon > 0 else (x1, -1.0)
        return [((x, r0), (d, 1.0), R), ((x, r1), (d, -1.0), R)]
    r, d = (r0, 1.0) if yon > 0 else (r1, -1.0)
    return [((x0, r), (1.0, d), R), ((x1, r), (-1.0, d), R)]


def _inner_contour(kesitler, x0, x1):
    """[x0, x1] boyunca kesitlerin iç (en küçük r) sınırı: çoklu çizgi."""
    birlik = unary_union(kesitler)
    if birlik.geom_type != 'Polygon':
        birlik = birlik.buffer(CURVE_SAGITTA_MM / 100.0, join_style='mitre')
    if birlik.geom_type != 'Polygon':
        return None
    xs = {x0, x1}
    for x, _r in birlik.exterior.coords:
        if x0 < x < x1:
            xs.add(x)
    nok = []
    for x in sorted(xs):
        k = birlik.intersection(LineString([(x, -1.0),
                                            (x, birlik.bounds[3] + 1.0)]))
        if k.is_empty:
            return None
        nok.append((x, k.bounds[1]))
    temiz = [nok[0]]
    for p in nok[1:]:
        if p[0] - temiz[-1][0] > 1e-9:
            temiz.append(p)
    return temiz


def channel_region(geo, kesitler, pid):
    """Kanalın meridyen bölgesi: gaz konturunun NORMAL yönde [t, t + h]
    ofseti (B1 §3.4; radyal ofset koni bölgesinde eti cos α kadar inceltir)."""
    t = _num(geo.get('offset_mm'), 'offset_mm', pid, positive=True)
    h = _num(geo.get('depth_mm'), 'depth_mm', pid, positive=True)
    x0 = _num(geo.get('x_start_mm'), 'x_start_mm', pid)
    x1 = _num(geo.get('x_end_mm'), 'x_end_mm', pid)
    if x1 <= x0:
        raise AssemblyError('field_out_of_range',
                            f'part {pid}: x_end_mm must be > x_start_mm', pid)
    kontur = _inner_contour(kesitler, x0, x1)
    if kontur is None or len(kontur) < 2:
        raise AssemblyError('channel_base_missing',
                            f'part {pid}: the base wall does not cover the '
                            'cooled span', pid)
    cizgi = LineString(kontur)
    # +x yönünde ilerlerken sol taraf +r'dir: pozitif ofset metale doğru.
    # Gönyeli köşe: kenar boyunca dik mesafe tam t, köşede t'den az olamaz.
    taban = cizgi.offset_curve(t, join_style='mitre', mitre_limit=5.0)
    tavan = cizgi.offset_curve(t + h, join_style='mitre', mitre_limit=5.0)
    if taban.geom_type != 'LineString' or tavan.geom_type != 'LineString':
        raise AssemblyError('channel_offset_failed',
                            f'part {pid}: the wall contour is too tight for '
                            'this channel offset', pid)
    halka = list(taban.coords) + list(tavan.coords)[::-1]
    bolge = Polygon(halka)
    if not bolge.is_valid:
        raise AssemblyError('channel_offset_failed',
                            f'part {pid}: the channel band crosses itself',
                            pid)
    return bolge


def _liner_channels(geo, kesit, pid):
    """Kanalları kendi kaydında olan astar (CV-5 ``channel_array`` parçası).

    Bölge kanal tabanı ile astarın dış yüzü arasıdır; dış uçta malzemenin
    dışına taşar ki yüzey örneklemesi sahte ince deri bırakmasın.
    ``built_in``: katıyı plan kurucusu kanallarıyla birlikte kurar."""
    k = geo.get('channels') or {}
    w = _num(k.get('width_mm'), 'channels.width_mm', pid, positive=True)
    h = _num(k.get('depth_mm'), 'channels.depth_mm', pid, positive=True)
    n = _count(k.get('count'), 'channels.count', pid)
    nok = []
    for s in k.get('floor_segments') or ():
        p = [(_num(x, 'floor x', pid), _num(r, 'floor r', pid, minimum=0.0))
             for x, r in s['points']]
        if s['type'] == 'bspline_interp':
            p = _spline_points(dict(s, points=p))
        nok.extend(p if not nok else p[1:])
    if len(nok) < 2:
        raise AssemblyError('field_missing', f'part {pid}: '
                            'channels.floor_segments is missing', pid)
    taban = LineString(nok)
    # Kanal tabanından dışa 2h: astarın dış yüzünü (taban + h) güvenle aşar.
    tavan = taban.offset_curve(2.0 * h, join_style='mitre', mitre_limit=5.0)
    x0, x1 = nok[0][0], nok[-1][0]
    ust = [(min(max(x, x0), x1), r) for x, r in tavan.coords]
    # Uçlar eksene dik düzlemdir (katı kurucu öyle keser): eğimli tabanda
    # normal ofsetin ucu geride kalır.
    if ust[-1][0] < x1:
        ust.append((x1, ust[-1][1]))
    if ust[0][0] > x0:
        ust.insert(0, (x0, ust[0][1]))
    bolge = Polygon(nok + ust[::-1])
    if not bolge.is_valid:
        raise AssemblyError('channel_offset_failed',
                            f'part {pid}: the channel band crosses itself',
                            pid)
    return {'feature': pid, 'region': bolge, 'width_mm': w, 'count': n,
            'phase_deg': float(k.get('phase_deg') or 0.0),
            'offset_mm': _num(k.get('hot_wall_mm'), 'channels.hot_wall_mm',
                              pid, positive=True),
            'depth_mm': h, 'built_in': True, 'windows': []}


def _add_channels(rec, tabanlar):
    pid = rec['id']
    geo = rec['geometry']
    w = _num(geo.get('width_mm'), 'width_mm', pid, positive=True)
    n = _count(geo.get('count'), 'count', pid)
    faz = _num(geo.get('phase_deg', 0.0) or 0.0, 'phase_deg', pid)
    bolge = channel_region(geo, [m.section for m in tabanlar], pid)
    r_dip = bolge.bounds[1]
    if n * w >= 2.0 * math.pi * r_dip:
        raise AssemblyError('fit_failed',
                            f'part {pid}: {n} channels of this width do not '
                            'fit on the smallest channel-floor circle', pid)
    for m in tabanlar:
        m.channels.append({'feature': pid, 'region': bolge, 'width_mm': w,
                           'count': n, 'phase_deg': faz,
                           'offset_mm': float(geo['offset_mm']),
                           'depth_mm': float(geo['depth_mm'])})


def _retag(kesit, eski):
    """Oluk sonrası kenarlar: aynı doğru üzerindeki eski kenarın etiketi
    yeni kenara geçer; oluğun kendi yüzleri etiketsizdir."""
    from hrma.export.motor_assembly import _kenar_ortusur
    tol = contact_tolerance_mm()
    etiketli = [e for e in eski if e.tags]
    adaylar = _collinear_candidates(etiketli, tol)
    out = []
    for k in _polygon_edges(kesit):
        tags = ()
        for i in adaylar(k):
            e = etiketli[i]
            if _kenar_ortusur(e.p, e.q, k.p, k.q, tol):
                tags = e.tags
                break
        out.append(Edge(k.p, k.q, tags))
    return out


#: Ön elemenin tolerans payı [mm]: dizi ile tek tek hesabın yuvarlama
#: farkından büyük, temas toleransından küçük.
_SCREEN_MARGIN_MM = 1e-9


def _collinear_candidates(kenarlar, tol):
    """``aday(k)``: iki ucu da ``k``nin uçlarıyla aynı doğruda olabilecek
    kenarların sıraları (artan). Yalnız ELER; hükmü ``_kenar_ortusur`` verir,
    bu yüzden sonuç tam taramayla aynıdır. Binlerce kenarlı kesitte (ofsetli
    B-spline cidar) tam tarama 7,6 milyon çağrı ediyordu."""
    import numpy as np
    if not kenarlar:
        return lambda k: ()
    p = np.array([e.p for e in kenarlar], float)
    d = np.array([e.q for e in kenarlar], float) - p
    boy = np.hypot(d[:, 0], d[:, 1])
    u = d / np.where(boy > 0.0, boy, 1.0)[:, None]
    sinir = tol + _SCREEN_MARGIN_MM

    def aday(k):
        ok = boy > 0.0
        for n in (k.p, k.q):
            ok = ok & (np.abs((n[0] - p[:, 0]) * u[:, 1]
                              - (n[1] - p[:, 1]) * u[:, 0]) <= sinir)
        return np.nonzero(ok)[0]
    return aday


# ---------------------------------------------------------------------------
# Kayıtlar -> model
# ---------------------------------------------------------------------------
def part_records(plan_or_parts):
    """Plan sözlüğünden ya da listeden parça kayıtları (kopyalanmaz)."""
    if isinstance(plan_or_parts, dict):
        parcalar = plan_or_parts.get('parts')
    else:
        parcalar = plan_or_parts
    if not isinstance(parcalar, (list, tuple)) or not parcalar:
        raise AssemblyError('parts_missing', 'there are no part records to '
                            'assemble')
    return list(parcalar)


def build_models(plan_or_parts, drop_invalid=False):
    """``{kimlik: PartModel}`` (kayıt sırasıyla). Özellik kayıtları
    ebeveynine uygulanır, ayrı parça döndürmez.

    ``drop_invalid``: geçersiz parça bütün montajı durdurmak yerine düşer ve
    ``rejected``e kodu ve gerekçesiyle yazılır (planın "dosya yine üretilir"
    ilkesi). Varsayılan: ilk geçersiz kayıtta ADLI ret."""
    if drop_invalid:
        parcalar, atilan = part_records(plan_or_parts), []
        while True:
            try:
                m = build_models(parcalar)
                m.rejected = atilan
                return m
            except AssemblyError as exc:
                if exc.part is None or not any(
                        p.get('id') == exc.part for p in parcalar):
                    raise
                atilan.append({'id': exc.part, 'code': exc.code,
                               'reason': str(exc)})
                parcalar = [p for p in parcalar if p.get('id') != exc.part]
    from hrma.export.cad_solids import PART_NAME_PATTERN
    modeller, ozellik, adlar = ModelSet(), [], {}
    for rec in part_records(plan_or_parts):
        if not isinstance(rec, dict) or not isinstance(rec.get('id'), str):
            raise AssemblyError('part_record_invalid',
                                'every part record needs a string id')
        pid = rec['id']
        ad = rec.get('name')
        if not isinstance(ad, str) or not PART_NAME_PATTERN.match(ad):
            raise AssemblyError('part_name_invalid',
                                'a part name must match ^[a-z0-9_]{1,64}$',
                                None)
        if pid in modeller or ad in adlar or any(o['id'] == pid
                                                 for o in ozellik):
            raise AssemblyError('part_duplicate',
                                f'part {pid} appears twice', pid)
        if rec.get('role') not in ROLE_COLORS:
            raise AssemblyError('part_role_unknown',
                                f'part {pid}: role is not in ROLE_COLORS',
                                pid)
        geo = rec.get('geometry')
        tur = geo.get('kind') if isinstance(geo, dict) else None
        adlar[ad] = pid
        kanalli = tur == 'channel_array' and bool(geo.get('segments'))
        if tur in FEATURE_KINDS and not kanalli:
            ozellik.append(rec)
            continue
        if tur == 'revolve':
            kesit, kenar = _revolve_section(geo, pid)
            m = PartModel(rec, tur, section=kesit, edges=kenar)
            _add_holes(m, geo.get('holes') or [], pid)
            _own_features(m, geo, pid)
        elif tur == 'revolve_curve':
            kesit, kenar = _curve_section(geo, pid)
            m = PartModel(rec, tur, section=kesit, edges=kenar,
                          exact_section=all(s['type'] == 'line'
                                            for s in geo['segments']))
            _add_holes(m, geo.get('holes') or [], pid)
            _own_features(m, geo, pid)
        elif kanalli:
            kesit, kenar = _curve_section(geo, pid)
            m = PartModel(rec, tur, section=kesit, edges=kenar,
                          exact_section=False)
            m.channels.append(_liner_channels(geo, kesit, pid))
            _own_features(m, geo, pid)
        elif tur == 'extrude_section':
            if geo.get('ports'):
                kesit, dilim = _extrude_ports(geo, pid)
                yz = dilim[0][2]
            else:
                kesit, yz = _extrude(geo, pid)
                dilim = [(kesit.bounds[0], kesit.bounds[2], yz)]
            m = PartModel(rec, tur, section=kesit, yz_section=yz,
                          yz_slabs=dilim, envelope=True,
                          exact_section=not geo.get('ports'),
                          edges=_polygon_edges(kesit))
        elif tur == 'torus_ring':
            kesit = _torus_section(geo, pid)
            m = PartModel(rec, tur, section=kesit, exact_section=False,
                          edges=_polygon_edges(kesit))
        elif tur == 'weld_bead':
            kesit = _weld_section(geo, pid)
            m = PartModel(rec, tur, section=kesit,
                          edges=_polygon_edges(kesit),
                          joins=tuple(geo.get('between') or ()))
        elif tur == 'standard_part':
            m = _standard_model(rec)
        elif tur == 'revolve_placed':
            m = _placed_model(rec)
        else:
            raise AssemblyError('geometry_kind_unknown',
                                f'part {pid}: geometry kind is not one of '
                                f'{list(SOLID_KINDS + FEATURE_KINDS)}', pid)
        modeller[pid] = m

    def _coz(ref, pid, alan):
        hedef = modeller.get(ref) or modeller.get(adlar.get(ref))
        if hedef is None or (hedef.section is None
                             and hedef.radial is None):
            raise AssemblyError('feature_parent_missing',
                                f'part {pid}: {alan} does not name a solid '
                                'part of this assembly', pid)
        return hedef

    for m in modeller.values():
        if m.record.get('assembly_method') == 'formed_in_place':
            m.joins = tuple(m.record.get('formed_on') or ())
            if not m.joins:
                raise AssemblyError('field_missing',
                                    f'part {m.id}: formed_in_place needs '
                                    'formed_on (the parts it is formed on)',
                                    m.id)
        if m.joins:
            m.joins = tuple(_coz(r, m.id, 'between').id for r in m.joins)
    # Önce oluklar (kesiti değiştirir), sonra delikler, en son kanallar.
    for tur in ('groove', 'hole_set', 'channel_array'):
        for rec in ozellik:
            geo = rec['geometry']
            pid = rec['id']
            if geo['kind'] != tur:
                continue
            if tur == 'channel_array':
                ref = geo.get('base_ref')
                ref = ref if isinstance(ref, (list, tuple)) else [ref]
                _add_channels(rec, [_coz(r, pid, 'base_ref') for r in ref])
                continue
            m = _coz(geo.get('parent'), pid, 'parent')
            if tur == 'hole_set':
                _add_holes(m, geo.get('holes') or [], pid, feature=pid)
                continue
            _apply_groove(m, geo, pid)
    for rec in part_records(plan_or_parts):
        _cross_features(modeller, adlar, rec, _coz)
    if not modeller:
        raise AssemblyError('parts_missing', 'there are only features and no '
                            'solid part to assemble')
    return modeller


# ---------------------------------------------------------------------------
# Plan ⟷ hesap modülleri birleştirmesi
# ---------------------------------------------------------------------------
#: Yerini alan parçaların HEPSİ çizilince düşen plan parçası (B1 §3.1: düz
#: kapak yalnız enjektör yüzü + dom + gövde birlikteyse kalkar).
SUPERSEDED_WHEN_ALL_DRAWN = {'L16': ('L01', 'L02', 'L17')}


def merge_part_results(plan, *results, drop=()):
    """Plan + ``size_parts`` çıktıları -> ``{'parts', 'not_modelled',
    'sources', 'checks', 'replaced', 'superseded', 'conflicts'}``.

    Aynı kimlikte hesap modülünün kaydı planınkinin yerini alır (ör. flanşlı
    kapak); iki hesap modülü aynı kimliği verirse ADLI ret: hangisinin doğru
    olduğuna montaj karar vermez. Çizilen parçanın ``not_modelled`` satırı
    düşer.

    ``supersedes`` bildiren kayıt PLAN parçasının yerini alır (kubbe ⟷ düz
    kapak). Yerini alacağı parça başka bir hesap modülünden geldiyse iki
    tasarım yarışıyor demektir: ikisi de kalır ve ``conflicts``e yazılır;
    seçimi çağıran ``drop=(kimlik, ...)`` ile yapar."""
    parcalar = {p['id']: p for p in part_records(plan)}
    eksik = {n['id']: n for n in plan.get('not_modelled') or ()}
    kaynak = dict(plan.get('sources') or {})
    denetim, veren, degisen, duser = {}, {}, [], []
    for i, s in enumerate(results):
        for p in s.get('parts') or ():
            pid = p['id']
            if pid in drop:
                continue
            if pid in veren:
                raise AssemblyError('part_sized_twice',
                                    f'part {pid} comes from two sizing '
                                    'results; one owner is needed', pid)
            veren[pid] = i
            if pid in parcalar:
                degisen.append(pid)
            parcalar[pid] = p
            # "S10-1" çizildiyse "S10" de çizilmiştir (segment kimliği).
            for k in (pid, pid.split('-')[0]):
                eksik.pop(k, None)
            duser.extend((e, pid) for e in p.get('supersedes') or ())
        for n in s.get('not_modelled') or ():
            if n['id'] not in parcalar:
                eksik[n['id']] = n
        kaynak.update(s.get('sources') or {})
        denetim.update(s.get('checks') or {})
    dusen = [{'id': d, 'superseded_by': []} for d in drop
             if parcalar.pop(d, None) is not None]
    catisma = []
    for eski, yeni in duser:
        if eski not in parcalar:
            continue
        if eski in veren:
            catisma.append({'code': 'two_designs', 'part': eski,
                            'superseded_by': yeni})
            continue
        parcalar.pop(eski)
        dusen.append({'id': eski, 'superseded_by': [yeni]})
    for eski, yeniler in SUPERSEDED_WHEN_ALL_DRAWN.items():
        if eski in parcalar and all(y in parcalar for y in yeniler):
            parcalar.pop(eski)
            dusen.append({'id': eski, 'superseded_by': list(yeniler)})
    return {'motor_type': plan.get('motor_type'),
            'parts': list(parcalar.values()),
            'not_modelled': [eksik[k] for k in sorted(eksik)],
            'sources': kaynak, 'checks': denetim,
            'replaced': sorted(degisen), 'superseded': dusen,
            'conflicts': catisma}


# ---------------------------------------------------------------------------
# Tek giriş
# ---------------------------------------------------------------------------
def build_assembly(plan, motor_type=None, motor_data=None, use_occ=False,
                   step_path=None, drop_invalid=False, extra=None):
    """Parça kayıtlarından tam montaj verisi (JSON'a uygun sözlük).

    ``plan``: plan sözlüğü, ``merge_part_results`` çıktısı ya da parça
    listesi. ``motor_data``: yoğunluk künyeleri için motor sonucu (yoksa
    yalnız malzeme veritabanı). ``use_occ``: OCC ortak hacim denetimi;
    ``step_path``: AP242 STEP yazılır ve geri okunup doğrulanır (OCC gerekir).
    ``drop_invalid``: ``build_models``.
    ``extra``: ``assembly_feed.size_extra_groups`` çıktısı (besleme, gimbal,
    turbopompa). Verilmezse sonuç bugünküdür; verilirse aynı alanlara ek
    grupların kayıtları eklenir. Ek parçaların katısı OCC ister: ``use_occ``
    ve ``step_path`` yoksa yalnız çizilmeyenler listesi işlenir.
    """
    from hrma.constants import MOTOR_TYPES
    from hrma.export import (assembly_bom, assembly_interference,
                             assembly_mass, assembly_mates,
                             assembly_sequence)
    ust = plan if isinstance(plan, dict) else {}
    tip = motor_type or ust.get('motor_type')
    if tip not in MOTOR_TYPES:
        raise AssemblyError('motor_type_unknown',
                            f'motor_type must be one of {list(MOTOR_TYPES)}')
    modeller = build_models(plan, drop_invalid)
    atilan = {a['id'] for a in modeller.rejected}
    kayitlar = [p for p in part_records(plan) if p['id'] not in atilan]
    katilar = olcum = None
    if use_occ or step_path:
        from hrma.export import assembly_solids
        if extra is not None:       # havuz açıksa pompa katıları da başlar
            from hrma.export import assembly_feed
            assembly_feed.start_pump_solids(extra)
        katilar = assembly_solids.build_part_solids(modeller)
        olcum = assembly_interference.measure_in_pool(modeller, katilar)
    ek_katilar = None
    if extra is not None and katilar is not None:
        from hrma.export import assembly_feed
        ek_katilar = assembly_feed.build_extra_solids(extra)
    esler = assembly_mates.find_mates(modeller)
    # Havuz açıksa çakışma ölçümü yan süreçlerde sürerken STEP yazılır;
    # hüküm yine ölçümün hepsi bitince verilir. Değilse sıra bugünküdür.
    ek_bitir = None
    if ek_katilar and olcum is not None:
        ek_bitir = assembly_feed.start_extra_interference(
            extra, ek_katilar, katilar)
    motor_katilari = katilar

    def cakisma_hukmu():
        c = assembly_interference.check_interference(
            modeller, solids=motor_katilari, measured=olcum)
        if not ek_katilar:
            return c
        return _with_extra_interference(
            c, assembly_feed.extra_interference(
                extra, ek_katilar, motor_katilari) if ek_bitir is None
            else assembly_feed.finish_extra_interference(ek_bitir))
    cakisma = cakisma_hukmu() if olcum is None else None
    sira = assembly_sequence.plan_sequence(modeller, esler['mates'])
    kutle = assembly_mass.mass_properties(modeller, tip, motor_data)
    liste = assembly_bom.bill_of_materials(
        modeller, kutle, not_modelled=ust.get('not_modelled'))
    hepsi, zincir_es = modeller, esler['mates']
    if ek_katilar:
        g = assembly_feed.extend_records(extra, ek_katilar, modeller,
                                         katilar, esler, sira, kutle, liste)
        hepsi, katilar = g['models'], g['solids']
        esler, sira, kutle, liste = (g[k] for k in (
            'mates', 'sequence', 'mass', 'bom'))
        kayitlar = kayitlar + extra['parts']
    out = {
        'schema': ASSEMBLY_SCHEMA_ID,
        'motor_type': tip,
        'geometry_signature': geometry_signature(kayitlar),
        'mates': esler,
        'tolerance_chain': assembly_mates.tolerance_chains(
            modeller, zincir_es),
        'hole_alignment': assembly_mates.hole_alignment(modeller),
        'interference': cakisma,
        'feature_issues': modeller.issues,
        'rejected_parts': modeller.rejected,
        'sequence': sira,
        'bom': liste,
        'mass': kutle,
    }
    if step_path:
        from hrma.export import assembly_solids
        out['step'] = assembly_solids.write_assembly_step(
            hepsi, katilar, step_path, tip, out['geometry_signature'],
            chambers=assembly_solids.assembly_chambers(motor_data))
    if cakisma is None:
        cakisma = out['interference'] = cakisma_hukmu()
    # Tek hüküm: çakışma, uygulanamayan işlem, delik hizası ya da sırası
    # kurulamayan montaj "tamam" değildir (kütle eksikliği ayrı alandır).
    out['ok'] = bool(cakisma['ok'] and not modeller.issues
                     and not modeller.rejected and sira['ok']
                     and out['hole_alignment']['ok']
                     and not ust.get('conflicts'))
    canonical_json(out)     # NaN ya da JSON'a girmeyen tür burada patlar
    return copy.deepcopy(out)


def _with_extra_interference(cakisma, ek):
    """Motorun çakışma kaydı + ek grupların OCC ölçümü (tek hüküm)."""
    kotu = [{'a': c['a'], 'b': c['b'], 'analytic': None, 'occ': {
        'volume_mm3': c['volume_mm3'], 'depth_mm': c['depth_mm']},
        'verdict': 'interference'} for c in ek['pairs']]
    return dict(
        cakisma, pairs=list(cakisma['pairs']) + kotu,
        interferences=cakisma['interferences'] + len(kotu),
        ok=False if kotu or not ek['ok'] else cakisma['ok'],
        extra={'pairs_checked': ek['pairs_checked'],
               'interferences': len(kotu), 'ok': ek['ok'],
               'units': {k: {a: u[a] for a in (
                   'pairs_checked', 'pairs_by_method',
                   'swept_min_clearance_mm', 'swept_min_pair', 'ok')}
                   for k, u in ek['units'].items()}})


__all__ = ['ASSEMBLY_SCHEMA_ID', 'AssemblyError', 'MATING_TAG_PREFIX',
           'PartModel', 'build_assembly', 'build_models',
           'contact_tolerance_mm', 'merge_part_results', 'part_records',
           'standard_dimensions', 'standard_family']
