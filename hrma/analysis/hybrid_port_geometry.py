"""Hibrit yakıt bloğu port kesitleri: çok portlu ve özel şekilli tane.

V310 HİBRİT-TANE (22 Ara 2026). Sözleşme:
``HRMA-calisma/2026-12-22/sozlesme/BAGLANTI_SOZLESMESI.md`` "Hibrit port
nesnesi" (``Port`` / ``PortSet``). Birim SI (m); düzlem ``(y, z)``, kod içinde
karmaşık sayı ``y + i·z``.

YÖNTEM
------
Yanan yüzey yakıta DİK geriler; ``w`` kadar gerilemiş port, başlangıç portunun
``w`` ofsetidir. Bütün düz portlar tek biçimde yazılır::

    port(w) = çekirdek ⊕ disk(ρ + w)

Çekirdek yay ve doğru parçalarından kapalı bir zincirdir (dairede tek nokta),
``ρ`` köşe yuvarlaması (dairede port yarıçapı). Ofsetin sınırı yine yalnız yay
ve doğrudan oluştuğu için çevre ve alan KAPALI BİÇİMDE toplanır; çokgen
yaklaşımı yoktur (katı motorun ``_star_port_polygon`` yolu shapely ofsetidir ve
yay başına kiriş hatası taşır; buraya kopyalanmadı, testte ikinci yoldur).
İki dal:

* köşe kırpılması yoksa Steiner bağıntısı: ``P = P₀ + 2πd``,
  ``A = A₀ + P₀·d + πd²``;
* yıldızın sivri yakıt uçları, komşu portların birleşmesi ve dış cidara
  çıkış için ``_arrangement``: aday parçalar birbirleriyle kesiştirilip
  bölünür, bir portun içinde ya da dış çapın dışında kalan alt parça atılır.

Helisel port, dik kesiti daire olan bir borudur (merkez çizgisi helis). Boruyu
dik ofsetlemek aynı helisin daha kalın borusunu verir; boru eğrilik yarıçapına
varmadıkça hacim ``π r² · yay boyu``, yüzey ``2π r · yay boyu`` tam sonuçtur.

SINIRLAR
--------
* Web'in kırılması, desteksiz dilimin kopması ve yakıtın sürünmesi HESAPLANMAZ
  (``WEB_STRENGTH_STATUS``). Yalnız geometrik kopukluk bulunur: dış cidara bağı
  kalmayan yakıt adası (``PortState.detached_fuel_areas_m2``).
* Gerileme kesit boyunca ve port boyunca düzgündür (``w`` tek sayı).
"""

import math
from dataclasses import dataclass, field

import numpy as np

TWO_PI = 2.0 * math.pi
#: Kesişim ve üyelik toleransı (dış yarıçapa bağıl). Hiçbir ölçüye girmez.
GEOMETRY_REL_TOL = 1e-13
#: Teğet değme: kiriş yarısı yarıçapın bu katından kısaysa iki kesişim tek
#: teğet noktasıdır (aradaki sehim ~5e-15·r). Ayrı tutulursa yuvarlama hatası
#: ~1e-8·r boylu artık parçalar doğurur ve web tam bittiği anda sınır
#: kapanmaz (ölçüldü: rastgele 3286 şeklin 8'inde ``boundary_not_closed``).
TANGENT_HALF_CHORD_REL = 1e-7
#: Parça uçlarını halkaya bağlarken en büyük boşluk (dış yarıçapa bağıl).
LOOP_LINK_REL_TOL = 1e-9
#: "Noktanın çekirdek içinde" sınaması için yayın kiriş açısı [rad]; sınama
#: yalnız sınıra uzak noktada kullanılır (sehim payı ``INSIDE_REL_MARGIN``).
INSIDE_CHORD_RAD = 0.01
INSIDE_REL_MARGIN = 1e-4
#: ``polygons_m`` çıktısında yay başına en büyük açı adımı [rad] (yalnız çizim
#: ve ikinci yol; çevre ve alan çokgenden okunmaz).
DRAW_CHORD_RAD = math.pi / 90.0
#: Web dayanımı bu modülde hesaplanmaz; tüketici bu durumu yayımlar.
WEB_STRENGTH_STATUS = 'not_evaluated'
WEB_STRENGTH_REASON = (
    'web fracture, debonding and ejection of unsupported slivers are not '
    'computed: no stress analysis of the fuel web under chamber pressure, '
    'acceleration and thermal load is run, and no sourced allowable for the '
    'fuel is applied')


class PortGeometryError(ValueError):
    """Port kesiti kurulamıyor ya da istenen durum tanımsız (adlı ret)."""

    def __init__(self, code, message):
        super().__init__(f'{code}: {message}')
        self.code = code


def _positive(name, value):
    if isinstance(value, bool) or not isinstance(value, (int, float,
                                                         np.floating,
                                                         np.integer)) \
            or not math.isfinite(value) or value <= 0.0:
        raise PortGeometryError('dimension_not_positive',
                                f'{name} must be a finite number > 0')
    return float(value)


def _non_negative(name, value):
    if value == 0 and not isinstance(value, bool):
        return 0.0
    return _positive(name, value)


def _count(name, value, lo):
    if isinstance(value, bool) or not isinstance(value, (int, np.integer)) \
            or value < lo:
        raise PortGeometryError('count_invalid',
                                f'{name} must be a whole number >= {lo}')
    return int(value)


# ---------------------------------------------------------------------------
# Parçalar: doğru ve yay. İç bölge yolun SOLUNDADIR (saat yönünün tersi).
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Line:
    p0: complex
    p1: complex

    @property
    def length(self):
        return abs(self.p1 - self.p0)

    def point(self, t):
        return self.p0 + (self.p1 - self.p0) * t

    def tangent(self, _t):
        return (self.p1 - self.p0) / self.length

    @property
    def green(self):
        """½∮(y dz − z dy) katkısı."""
        return 0.5 * (self.p0.conjugate() * self.p1).imag

    def sub(self, a, b):
        return Line(self.point(a), self.point(b))

    def offset(self, d):
        return Line(self.p0 - 1j * self.tangent(0) * d,
                    self.p1 - 1j * self.tangent(0) * d)

    def rotated(self, q):
        return Line(self.p0 * q, self.p1 * q)


@dataclass(frozen=True)
class Arc:
    """``sweep`` > 0: saat yönünün tersi (port içi merkez tarafında)."""

    center: complex
    radius: float
    start: float
    sweep: float

    @property
    def length(self):
        return self.radius * abs(self.sweep)

    def point(self, t):
        return self.center + self.radius * np.exp(
            1j * (self.start + self.sweep * t))

    @property
    def p0(self):
        return complex(self.point(0.0))

    @property
    def p1(self):
        return complex(self.point(1.0))

    def tangent(self, t):
        return (1j if self.sweep > 0 else -1j) * complex(
            np.exp(1j * (self.start + self.sweep * t)))

    @property
    def green(self):
        return 0.5 * (self.radius ** 2 * self.sweep
                      + (self.center.conjugate() * (self.p1 - self.p0)).imag)

    def sub(self, a, b):
        return Arc(self.center, self.radius, self.start + self.sweep * a,
                   self.sweep * (b - a))

    def offset(self, d):
        """İçbükey yayda (``sweep`` < 0) yarıçap azalır; sıfıra inerse yok."""
        r = self.radius + (d if self.sweep > 0 else -d)
        return Arc(self.center, r, self.start, self.sweep) if r > 0 else None

    def rotated(self, q):
        return Arc(self.center * q, self.radius,
                   self.start + math.atan2(q.imag, q.real), self.sweep)


def _discretize(pieces, step):
    """Parça zinciri -> noktalar (son nokta tekrarlanmaz)."""
    out = []
    for p in pieces:
        n = 1 if isinstance(p, Line) else max(
            1, math.ceil(abs(p.sweep) / step - 1e-9))
        out.extend(complex(p.point(k / n)) for k in range(n))
    return out


class Core:
    """Kapalı çekirdek zinciri ya da tek nokta (daire portu)."""

    def __init__(self, pieces=(), point=None):
        self.pieces = list(pieces)
        self.vertices = ([complex(point)] if point is not None
                         else [p.p0 for p in self.pieces])
        self.perimeter = sum(p.length for p in self.pieces)
        self.area = sum(p.green for p in self.pieces)
        self.max_radius = self._max_radius()
        self.corner_arcs = []      # (köşe, başlangıç açısı, dönüş)
        self.has_reflex = False
        if point is not None:
            self.corner_arcs.append((complex(point), 0.0, TWO_PI))
        for i, p in enumerate(self.pieces):
            q = self.pieces[(i + 1) % len(self.pieces)]
            t0, t1 = p.tangent(1.0), q.tangent(0.0)
            turn = math.atan2((t0.conjugate() * t1).imag,
                              (t0.conjugate() * t1).real)
            if turn > 1e-12:
                n0 = -1j * t0
                self.corner_arcs.append(
                    (q.p0, math.atan2(n0.imag, n0.real), turn))
            elif turn < -1e-12:
                self.has_reflex = True
        #: Bu ofsete kadar kırpma yoktur (Steiner bağıntısı geçerli).
        self.regular_limit = 0.0 if self.has_reflex else min(
            [p.radius for p in self.pieces
             if isinstance(p, Arc) and p.sweep < 0], default=math.inf)
        self._poly = np.array(_discretize(self.pieces, INSIDE_CHORD_RAD))

    def _max_radius(self):
        r = max(abs(v) for v in self.vertices)
        for p in self.pieces:
            if isinstance(p, Arc):
                c = p.center
                a = math.atan2(c.imag, c.real) if abs(c) > 0 else p.start
                t = ((a - p.start) * math.copysign(1.0, p.sweep)) % TWO_PI
                if t <= abs(p.sweep):
                    r = max(r, abs(c) + p.radius)
        return r

    def rotated(self, q):
        if not self.pieces:
            return Core(point=self.vertices[0] * q)
        return Core([p.rotated(q) for p in self.pieces])

    def distance(self, z):
        """Noktaların çekirdeğe uzaklığı (içeride 0)."""
        z = np.atleast_1d(np.asarray(z, dtype=complex))
        d = np.min(np.abs(z[:, None] - np.array(self.vertices)), axis=1)
        for p in self.pieces:
            if isinstance(p, Line):
                u = p.p1 - p.p0
                t = np.clip(((z - p.p0) * u.conjugate()).real / abs(u) ** 2,
                            0.0, 1.0)
                d = np.minimum(d, np.abs(z - p.p0 - t * u))
            else:
                v = z - p.center
                t = np.mod((np.angle(v) - p.start)
                           * math.copysign(1.0, p.sweep), TWO_PI)
                d = np.where(t <= abs(p.sweep),
                             np.minimum(d, np.abs(np.abs(v) - p.radius)), d)
        if self.pieces:
            far = d > INSIDE_REL_MARGIN * self.max_radius
            if np.any(far):
                d[far] = np.where(self._inside(z[far]), 0.0, d[far])
        return d

    def _inside(self, z):
        a, b = self._poly, np.roll(self._poly, -1)
        zi = z[:, None]
        crosses = (a.imag > zi.imag) != (b.imag > zi.imag)
        with np.errstate(divide='ignore', invalid='ignore'):
            y = a.real + (zi.imag - a.imag) * (b.real - a.real) / (
                b.imag - a.imag)
        return np.sum(crosses & (zi.real < y), axis=1) % 2 == 1

    def offset_pieces(self, d):
        """Ofset sınırının ADAY parçaları (kırpılmamış)."""
        if d <= 0.0:
            return list(self.pieces)
        out = [q for q in (p.offset(d) for p in self.pieces) if q is not None]
        out.extend(Arc(v, d, a, s) for v, a, s in self.corner_arcs)
        return out

    def regular_outline(self, d):
        """Kırpma yokken sınır, sıralı (kesişim hesabına girmez)."""
        if d <= 0.0:
            return list(self.pieces)
        kose = {v: Arc(v, d, a, s) for v, a, s in self.corner_arcs}
        if not self.pieces:
            return list(kose.values())
        out = []
        for p in self.pieces:
            if p.p0 in kose:
                out.append(kose[p.p0])
            q = p.offset(d)
            if q is not None:
                out.append(q)
        return out


# ---------------------------------------------------------------------------
# Birleşim sınırı (kesişim çekirdeği)
# ---------------------------------------------------------------------------
def _half_chord(r, dist):
    """Merkezden ``dist`` uzaktaki kirişin yarısı; teğette 0, dışta None."""
    h2 = (r - dist) * (r + dist)
    if abs(h2) <= (TANGENT_HALF_CHORD_REL * r) ** 2:
        return 0.0
    return math.sqrt(h2) if h2 > 0.0 else None


def _crossings(p, q):
    """İki parçanın kesişim noktaları (parça üstünde olması denetlenmez)."""
    if isinstance(p, Line) and isinstance(q, Line):
        u, v = p.p1 - p.p0, q.p1 - q.p0
        den = (u.conjugate() * v).imag
        if abs(den) <= 1e-14 * abs(u) * abs(v):
            return ()
        t = ((q.p0 - p.p0).conjugate() * v).imag / den
        return (p.p0 + t * u,)
    if isinstance(p, Arc) and isinstance(q, Line):
        p, q = q, p
    if isinstance(p, Line):
        u = (p.p1 - p.p0) / p.length
        foot = p.p0 + ((q.center - p.p0) * u.conjugate()).real * u
        h = _half_chord(q.radius, abs(foot - q.center))
        return () if h is None else (foot - h * u, foot + h * u)
    w = q.center - p.center
    s = abs(w)
    if s <= 1e-13 * (p.radius + q.radius):
        return ()
    a = (s * s + p.radius ** 2 - q.radius ** 2) / (2.0 * s)
    h = _half_chord(p.radius, abs(a))
    if h is None:
        return ()
    u = w / s
    return (p.center + (a + 1j * h) * u, p.center + (a - 1j * h) * u)


def _parameter(p, z):
    """Noktanın parça üstündeki 0..1 yeri (dışındaysa None)."""
    if isinstance(p, Line):
        u = p.p1 - p.p0
        t = ((z - p.p0) * u.conjugate()).real / abs(u) ** 2
    else:
        v = z - p.center
        t = ((math.atan2(v.imag, v.real) - p.start)
             * math.copysign(1.0, p.sweep)) % TWO_PI / abs(p.sweep)
    return t if 0.0 < t < 1.0 else None


def _bbox(p):
    if isinstance(p, Line):
        return (min(p.p0.real, p.p1.real), max(p.p0.real, p.p1.real),
                min(p.p0.imag, p.p1.imag), max(p.p0.imag, p.p1.imag))
    c, r = p.center, p.radius
    return c.real - r, c.real + r, c.imag - r, c.imag + r


def _arrangement(items, outer_radius):
    """``[(Core, d), ...]`` birleşiminin sınırı, dış çapa kırpılmış.

    Döner ``(yanan parçalar, cidara dayanan yaylar)``; parçalar port
    bölgesini solunda bırakır."""
    tol = GEOMETRY_REL_TOL * outer_radius
    pieces = [p for core, d in items for p in core.offset_pieces(d)
              if p.length > tol]
    wall = Arc(0j, outer_radius, 0.0, TWO_PI)
    reach = max(core.max_radius + d for core, d in items)
    pool = pieces + ([wall] if reach > outer_radius + tol else [])
    boxes = [_bbox(p) for p in pool]
    splits = [[0.0, 1.0] for _ in pool]
    for i, p in enumerate(pool):
        bi = boxes[i]
        for j in range(i + 1, len(pool)):
            bj = boxes[j]
            if bi[0] > bj[1] + tol or bj[0] > bi[1] + tol or \
                    bi[2] > bj[3] + tol or bj[2] > bi[3] + tol:
                continue
            for z in _crossings(p, pool[j]):
                a, b = _parameter(p, z), _parameter(pool[j], z)
                if a is not None:
                    splits[i].append(a)
                if b is not None:
                    splits[j].append(b)
    subs, is_wall = [], []
    for i, p in enumerate(pool):
        ts = sorted(splits[i])
        for a, b in zip(ts, ts[1:]):
            if (b - a) * p.length > tol:
                subs.append(p.sub(a, b))
                is_wall.append(i >= len(pieces))
    mids = np.array([complex(p.point(0.5)) for p in subs])
    margin = np.min([core.distance(mids) - d for core, d in items], axis=0)
    r = np.abs(mids)
    burning, exposed = [], []
    for k, p in enumerate(subs):
        if is_wall[k]:
            if margin[k] < -tol:
                exposed.append(p)
        elif margin[k] >= -10.0 * tol and r[k] <= outer_radius + tol:
            burning.append(p)
    return burning, exposed


def _link(pieces, tol):
    """Parçaları uç uca ekleyip kapalı halkalar kurar."""
    if not pieces:
        return []
    starts = np.array([p.p0 for p in pieces])
    free = np.ones(len(pieces), dtype=bool)
    loops = []
    while free.any():
        first = int(np.argmax(free))
        free[first] = False
        loop = [pieces[first]]
        while abs(loop[-1].p1 - loop[0].p0) > tol:
            gap = np.where(free, np.abs(starts - loop[-1].p1), np.inf)
            k = int(np.argmin(gap))
            if gap[k] > tol:
                raise PortGeometryError(
                    'boundary_not_closed',
                    'the port boundary could not be linked into closed '
                    'loops; no area is reported for it')
            free[k] = False
            loop.append(pieces[k])
        loops.append(loop)
    return loops


# ---------------------------------------------------------------------------
# Sözleşme nesneleri
# ---------------------------------------------------------------------------
class Port:
    """Tek port (sözleşme arayüzü); ``count`` tane aynı davranan örnek.

    ``perimeter_m`` / ``area_m2`` / ``hydraulic_diameter_m`` TEK porta aittir
    ve komşudan bağımsızdır; bu yüzden ``web_max_m`` ötesinde adlı ret verir
    (birleşme sonrası için ``PortSet.state``). ``polygons_m`` bütün
    örneklerin halkalarını döner."""

    kind = 'straight'
    #: Motor ekseninin metresi başına port boyu (helisel portta > 1).
    path_ratio = 1.0

    def __init__(self, name, core, rho, count=1, phases=None):
        self.name = name
        self.count = count
        self.rho = rho
        self.core = core
        phases = phases if phases is not None else [
            TWO_PI * k / count for k in range(count)]
        self.cores = [core] if count == 1 and phases == [0.0] else [
            core.rotated(complex(math.cos(a), math.sin(a))) for a in phases]
        self.web_max_m = None      # PortSet atar

    def _check(self, w):
        """Skaler ya da dizi ``w``; en büyüğü web sınırıyla sınanır."""
        w = np.asarray(w, dtype=float)
        w = w if w.ndim else float(w)
        if not np.all(np.isfinite(w)) or np.min(w) < 0.0:
            raise PortGeometryError('web_invalid', 'w must be >= 0')
        if self.web_max_m is not None and \
                np.max(w) > self.web_max_m * (1.0 + 1e-9):
            raise PortGeometryError(
                'web_exceeded', f'port {self.name}: w = {np.max(w):.6g} m is '
                'beyond '
                f'web_max_m = {self.web_max_m:.6g} m; the port has merged or '
                'reached the outer wall, use PortSet.state')
        return w

    # Komşusuz ofset; boyutlandırma yineleyicisi web sınırını kendisi kurar.
    def free_perimeter_m(self, w):
        d = self.rho + w
        if np.max(d) <= self.core.regular_limit:
            return self.core.perimeter + TWO_PI * d
        return self._sum(d, 'length')

    def free_area_m2(self, w):
        d = self.rho + w
        if np.max(d) <= self.core.regular_limit:
            return self.core.area + self.core.perimeter * d + math.pi * d * d
        return self._sum(d, 'green')

    def _sum(self, d, what):
        if np.ndim(d):
            return np.array([self._sum(float(v), what) for v in d.flat]
                            ).reshape(d.shape)
        return sum(getattr(p, what) for p in self._free_pieces(d))

    def _free_pieces(self, d):
        if d <= 0.0:
            return self.core.pieces
        return _arrangement([(self.core, d)],
                            2.0 * (self.core.max_radius + d))[0]

    def perimeter_m(self, w):
        """Yanan çevre: motor ekseninin metresi başına yanan alan [m]."""
        return self.free_perimeter_m(self._check(w))

    def area_m2(self, w):
        """Akışa dik kesit alanı [m²] (akı ``G = ṁ/(count·area)``)."""
        return self.free_area_m2(self._check(w))

    def void_area_m2(self, w):
        """Eksene dik kesitte portun kapladığı alan [m²] (yakıt hacmi)."""
        return self.free_area_m2(self._check(w)) * self.path_ratio

    def hydraulic_diameter_m(self, w):
        return self.free_hydraulic_diameter_m(self._check(w))

    def free_hydraulic_diameter_m(self, w):
        return 4.0 * self.free_area_m2(w) * self.path_ratio / \
            self.free_perimeter_m(w)

    def outline(self, w):
        """Tek portun sınırı: sıralı ``Line`` / ``Arc`` listesi (CAD okur)."""
        d = self.rho + self._check(w)
        if d <= self.core.regular_limit:
            return self.core.regular_outline(d)
        pieces = self._free_pieces(d)
        link = LOOP_LINK_REL_TOL * (self.core.max_radius + d)
        loops = [lp for lp in _link(pieces, link)
                 if sum(p.length for p in lp) > 10.0 * link]
        if len(loops) != 1:
            raise PortGeometryError('outline_not_simple',
                                    f'port {self.name} has {len(loops)} loops')
        # Teğet noktada doğan artık parça (boyu ~1e-8·R) sınıra yazılmaz;
        # kalan boşluğu doğru parçasının ucu kapatır (yaylar değişmez).
        out = [p for p in loops[0] if p.length > link]
        for i in range(len(out)):
            p, q = out[i - 1], out[i]
            if isinstance(p, Line):
                out[i - 1] = Line(p.p0, q.p0)
            elif isinstance(q, Line):
                out[i] = Line(p.p1, q.p1)
        return out

    def polygons_m(self, w):
        nok = np.array(_discretize(self.outline(w), DRAW_CHORD_RAD))
        ref = self.core.vertices[0]
        rings = []
        for core in self.cores:
            q = core.vertices[0] / ref if abs(ref) > 0 else 1.0
            rings.append([(float(z.real), float(z.imag)) for z in nok * q])
        return rings


class HelicalPort(Port):
    """Helisel (burulmuş) port: dik kesiti ``r`` yarıçaplı daire olan boru."""

    kind = 'helical'

    def __init__(self, name, radius, helix_radius, pitch, starts):
        super().__init__(name, Core(point=complex(helix_radius, 0.0)), radius,
                         starts)
        self.helix_radius_m = helix_radius
        self.pitch_m = pitch
        self.path_ratio = math.hypot(1.0, TWO_PI * helix_radius / pitch)
        #: Merkez çizgisinin eğrilik yarıçapı ``R·(1 + (P/2πR)²)``.
        self.curvature_radius_m = helix_radius * (
            1.0 + (pitch / (TWO_PI * helix_radius)) ** 2)

    def free_perimeter_m(self, w):
        return TWO_PI * (self.rho + w) * self.path_ratio

    def free_area_m2(self, w):
        return math.pi * (self.rho + w) ** 2

    def strand_distance_m(self):
        """Merkez çizgileri arasındaki en kısa uzaklık (yaklaşma yoksa ∞)."""
        from scipy.optimize import minimize_scalar
        R, k = self.helix_radius_m, self.pitch_m / TWO_PI

        def sq(phi, shift):
            return 2.0 * R * R * (1.0 - math.cos(phi + shift)) + (k * phi) ** 2
        best = math.inf
        for j in range(self.count):
            shift = TWO_PI * j / self.count
            # Aynı kolda (j = 0) φ = 0 noktanın kendisidir; ilk tepeden sonraki
            # yerel çukur (φ < -π) aranır. Komşu kolda çukur (-shift, 0)
            # içindedir; aralık uçları taşırılır ki uca yakın çukur kaçmasın.
            grid = np.linspace(-TWO_PI - 0.1, -math.pi if j == 0 else 0.1,
                               721)
            val = np.array([sq(p, shift) for p in grid])
            inner = [i for i in range(1, len(grid) - 1)
                     if val[i] <= val[i - 1] and val[i] <= val[i + 1]]
            for i in inner:
                r = minimize_scalar(sq, args=(shift,), method='bounded',
                                    bounds=(grid[i - 1], grid[i + 1]),
                                    options={'xatol': 1e-13})
                best = min(best, math.sqrt(r.fun))
        return best

    def outline(self, w):
        raise PortGeometryError(
            'helical_outline_not_arcs', 'the axial section of a helical port '
            'is not made of arcs; use polygons_m or the 3D sweep')

    def section_points(self, w, n=360, x=0.0):
        """``x`` düzleminin boruyla kesiti (kapalı biçim, ilk kol)."""
        r = self.rho + w
        k = self.pitch_m / TWO_PI
        R = self.helix_radius_m
        g = math.hypot(R, k)
        s, c = R / g, k / g
        phi = -TWO_PI * np.arange(n) / n
        # Asal normalin eksenel bileşeni yok; ikincil normalinki s.
        t = (x - r * s * np.sin(phi)) / k
        y = (R - r * np.cos(phi)) * np.cos(t) + r * np.sin(phi) * c * np.sin(t)
        z = (R - r * np.cos(phi)) * np.sin(t) - r * np.sin(phi) * c * np.cos(t)
        nok = y + 1j * z
        area = 0.5 * np.sum((np.conj(nok) * np.roll(nok, -1)).imag)
        return nok if area > 0 else nok[::-1]

    def polygons_m(self, w):
        nok = self.section_points(self._check(w))
        return [[(float(z.real), float(z.imag)) for z in
                 nok * complex(math.cos(a), math.sin(a))]
                for a in (TWO_PI * j / self.count for j in range(self.count))]


@dataclass
class PortState:
    """Bütün portların verilen gerilemelerdeki ortak durumu."""

    flow_area_m2: float
    void_area_m2: float
    burning_perimeter_m: float
    wall_perimeter_m: float
    fuel_area_m2: float
    port_regions: int
    detached_fuel_areas_m2: list = field(default_factory=list)
    loops: list = field(default_factory=list, repr=False)


class PortSet:
    """Portlar + dış çap. ``gaps``: ``[(ad, ad, aralık)]`` komşu port
    aralıkları (iki yandan incelir); ilk ad ``ONE_SIDED``'dan biriyse tek
    yandan: ``wall`` portun dış cidara uzaklığı, ``curvature`` helisel borunun
    kendini kesmesine kalan yarıçap."""

    ONE_SIDED = ('wall', 'curvature')

    def __init__(self, shape, ports, outer_diameter_m, gaps, parameters,
                 webs=None):
        self.shape = shape
        self.ports = list(ports)
        self.outer_diameter_m = _positive('outer_diameter_m',
                                          outer_diameter_m)
        self.gaps = list(gaps)
        self.parameters = dict(parameters)
        for a, b, g in self.gaps:
            if not g > 0.0:
                raise PortGeometryError(*{
                    'wall': ('port_outside_grain',
                             f'port {b} has no fuel web to the outer wall'),
                    'curvature': ('helix_too_tight',
                                  'the helical port radius is not smaller '
                                  'than the curvature radius of its centre '
                                  'line; the tube cuts itself'),
                }.get(a, ('ports_overlap',
                          f'ports {a} and {b} overlap')))
        self.set_webs(webs)

    @property
    def outer_radius_m(self):
        return 0.5 * self.outer_diameter_m

    def port(self, name):
        for p in self.ports:
            if p.name == name:
                return p
        raise KeyError(name)

    def set_webs(self, webs=None):
        """``web_max_m``: ``webs`` verilirse portların yanma sonu web'i,
        verilmezse hepsi eşit hızda gerilerken ilk delinme anı."""
        if webs is None:
            w = min(g if a in self.ONE_SIDED else 0.5 * g
                    for a, _b, g in self.gaps)
            webs = {p.name: w for p in self.ports}
        for p in self.ports:
            p.web_max_m = float(webs[p.name])

    def web_margin_m(self, webs):
        """Verilen gerilemede incelen en ince yakıt [m] (< 0: delinmiş)."""
        return min(g - webs[b] - (0.0 if a in self.ONE_SIDED else webs[a])
                   for a, b, g in self.gaps)

    def _webs(self, webs):
        if isinstance(webs, dict):
            return {p.name: float(webs[p.name]) for p in self.ports}
        return {p.name: float(webs) for p in self.ports}

    def state(self, webs=0.0):
        """Birleşme ve dış cidar kırpması dahil gerçek durum."""
        webs = self._webs(webs)
        if any(not math.isfinite(w) or w < 0.0 for w in webs.values()):
            raise PortGeometryError('web_invalid', 'w must be >= 0')
        Rg = self.outer_radius_m
        grain = math.pi * Rg * Rg
        if any(p.kind == 'helical' for p in self.ports):
            return self._helical_state(webs, grain)
        items = [(core, p.rho + webs[p.name])
                 for p in self.ports for core in p.cores]
        burning, exposed = _arrangement(items, Rg)
        void = sum(p.green for p in burning) + sum(p.green for p in exposed)
        if not burning:     # yakıt bitti
            return PortState(grain, grain, 0.0, TWO_PI * Rg, 0.0, 1)
        link = LOOP_LINK_REL_TOL * Rg
        # Teğet değmede doğan ~1e-8·R boylu artık parçalar halka sayılmaz.
        loops = [lp for lp in _link(burning + exposed, link)
                 if sum(p.length for p in lp) > 10.0 * link]
        areas = [sum(p.green for p in lp) for lp in loops]
        return PortState(
            flow_area_m2=void, void_area_m2=void,
            burning_perimeter_m=sum(p.length for p in burning),
            wall_perimeter_m=sum(p.length for p in exposed),
            fuel_area_m2=grain - void,
            port_regions=sum(a > 0 for a in areas),
            detached_fuel_areas_m2=sorted(-a for a in areas if a < 0),
            loops=loops)

    def _helical_state(self, webs, grain):
        if self.web_margin_m(webs) < -1e-9 * self.outer_diameter_m:
            raise PortGeometryError(
                'helical_merge_not_modelled', 'the helical ports have merged, '
                'reached the outer wall or their own curvature radius; the '
                'section after that is not modelled')
        void = sum(p.count * p.free_area_m2(webs[p.name]) * p.path_ratio
                   for p in self.ports)
        return PortState(
            flow_area_m2=sum(p.count * p.free_area_m2(webs[p.name])
                             for p in self.ports),
            void_area_m2=void,
            burning_perimeter_m=sum(
                p.count * p.free_perimeter_m(webs[p.name])
                for p in self.ports),
            wall_perimeter_m=0.0, fuel_area_m2=grain - void,
            port_regions=sum(p.count for p in self.ports))

    def max_fuel_depth_m(self):
        """Yakıtın porta en uzak noktasının uzaklığı: bu gerilemede (eşit
        hız) hiç yakıt kalmaz. ``web_max_m`` ise İLK delinmedir."""
        lo, hi = 0.0, 2.0 * self.outer_radius_m
        if any(p.kind == 'helical' for p in self.ports):
            raise PortGeometryError(
                'helical_merge_not_modelled', 'the section of a helical port '
                'after the first breakthrough is not modelled')
        while hi - lo > 1e-12 * self.outer_radius_m:
            m = 0.5 * (lo + hi)
            lo, hi = (m, hi) if self.state(m).burning_perimeter_m > 0.0 \
                else (lo, m)
        return hi

    def initial_flow_area_m2(self):
        return sum(p.count * p.free_area_m2(0.0) for p in self.ports)

    def initial_fuel_area_m2(self):
        return math.pi * self.outer_radius_m ** 2 - sum(
            p.count * p.free_area_m2(0.0) * p.path_ratio for p in self.ports)

    def residual_area_m2(self):
        """Web bitince (her port kendi ``web_max_m``'inde) kalan kesit.

        Tek dairesel portta bu, iki eşit alanın farkıdır: yuvarlama artığı
        (±1 ulp) ekranda "−0,00 kg" yazdırıyordu. Tane kesitinin birkaç
        ulp'inden küçük artık sıfırdır.
        """
        kalan = self.state({p.name: p.web_max_m
                            for p in self.ports}).fuel_area_m2
        esik = 8.0 * math.ulp(math.pi * self.outer_radius_m ** 2)
        return 0.0 if abs(kalan) <= esik else kalan

    def loading_fraction(self):
        """Yakıt kesiti / tane kesiti (hacimsel yükleme)."""
        return self.initial_fuel_area_m2() / (
            math.pi * self.outer_radius_m ** 2)

    def sliver_fraction(self):
        """Kalan yakıt / yüklenen yakıt."""
        return self.residual_area_m2() / self.initial_fuel_area_m2()


# ---------------------------------------------------------------------------
# Şekiller
# ---------------------------------------------------------------------------
def single_circular(port_diameter_m, grain_diameter_m):
    r = 0.5 * _positive('port_diameter_m', port_diameter_m)
    Rg = 0.5 * _positive('grain_diameter_m', grain_diameter_m)
    return PortSet('single_circular', [Port('center', Core(point=0j), r)],
                   2.0 * Rg, [('wall', 'center', Rg - r)],
                   {'port_diameter_m': 2.0 * r})


def circular_ring(count, port_diameter_m, pitch_radius_m, grain_diameter_m,
                  center_diameter_m=0.0):
    """Tek adım çemberinde ``count`` eşit daire; isteğe bağlı merkez portu."""
    n = _count('count', count, 2)
    r = 0.5 * _positive('port_diameter_m', port_diameter_m)
    Rp = _positive('pitch_radius_m', pitch_radius_m)
    Rg = 0.5 * _positive('grain_diameter_m', grain_diameter_m)
    rc = 0.5 * _non_negative('center_diameter_m', center_diameter_m)
    ports = [Port('outer', Core(point=complex(Rp, 0.0)), r, n)]
    gaps = [('outer', 'outer', 2.0 * Rp * math.sin(math.pi / n) - 2.0 * r),
            ('wall', 'outer', Rg - Rp - r)]
    if rc > 0.0:
        ports.append(Port('center', Core(point=0j), rc))
        gaps.append(('center', 'outer', Rp - r - rc))
    return PortSet('circular_ring', ports, 2.0 * Rg, gaps, {
        'count': n, 'port_diameter_m': 2.0 * r, 'pitch_radius_m': Rp,
        'center_diameter_m': 2.0 * rc})


def _slice_core(n, outer_radius, spoke, hub_radius, fillet):
    """Vagon dilimi çekirdeği (iki kol ekseni arasında, +y'ye bakışımlı).

    Kol yüzleri kol eksenine paraleldir (sabit kalınlık); köşeler ``fillet``
    ile yuvarlanır. İç yay kol yüzlerinin kesişiminden içerideyse dilim
    sivridir (iç yay yok)."""
    half = math.pi / n
    h = 0.5 * spoke + fillet
    R1 = outer_radius - fillet
    if R1 <= h / math.sin(half):
        raise PortGeometryError('slice_vanishes', 'the spokes and the fillet '
                                'leave no slice inside the outer radius')
    R2 = hub_radius + fillet
    top = half - math.asin(h / R1)
    if R2 > 0.0 and math.asin(min(1.0, h / R2)) < half and R2 > h:
        if R2 >= R1:
            raise PortGeometryError('slice_vanishes', 'the hub radius '
                                    'reaches the outer arc of the slice')
        bot = half - math.asin(h / R2)
        a, b = (R2 * np.exp(-1j * bot), R1 * np.exp(-1j * top))
        return Core([Line(complex(a), complex(b)),
                     Arc(0j, R1, -top, 2.0 * top),
                     Line(complex(b).conjugate(), complex(a).conjugate()),
                     Arc(0j, R2, bot, -2.0 * bot)]), True
    tip = complex(h / math.sin(half), 0.0)
    b = complex(R1 * np.exp(-1j * top))
    return Core([Line(tip, b), Arc(0j, R1, -top, 2.0 * top),
                 Line(b.conjugate(), tip)]), False


def wagon_wheel(count, outer_radius_m, spoke_thickness_m, hub_radius_m,
                fillet_radius_m, grain_diameter_m, center_diameter_m=0.0):
    """``count`` dilim port, sabit kalınlıklı kollar, köşe yuvarlaması,
    isteğe bağlı merkez portu. ``hub_radius_m``: dilimin iç yayı."""
    n = _count('count', count, 3)
    Ro = _positive('outer_radius_m', outer_radius_m)
    ts = _positive('spoke_thickness_m', spoke_thickness_m)
    Ri = _positive('hub_radius_m', hub_radius_m)
    f = _non_negative('fillet_radius_m', fillet_radius_m)
    Rg = 0.5 * _positive('grain_diameter_m', grain_diameter_m)
    rc = 0.5 * _non_negative('center_diameter_m', center_diameter_m)
    core, has_inner_arc = _slice_core(n, Ro, ts, Ri, f)
    ports = [Port('slice', core, f, n)]
    gaps = [('slice', 'slice', ts), ('wall', 'slice', Rg - Ro)]
    if rc > 0.0:
        ports.append(Port('center', Core(point=0j), rc))
        inner = Ri if has_inner_arc else (
            0.5 * ts + f) / math.sin(math.pi / n) - f
        gaps.append(('center', 'slice', inner - rc))
    return PortSet('wagon_wheel', ports, 2.0 * Rg, gaps, {
        'count': n, 'outer_radius_m': Ro, 'spoke_thickness_m': ts,
        'hub_radius_m': Ri, 'fillet_radius_m': f,
        'center_diameter_m': 2.0 * rc, 'inner_arc': has_inner_arc})


def double_d(outer_radius_m, web_thickness_m, fillet_radius_m,
             grain_diameter_m):
    """Çapsal bir web'in iki yanında iki D port."""
    Ro = _positive('outer_radius_m', outer_radius_m)
    t = _positive('web_thickness_m', web_thickness_m)
    f = _non_negative('fillet_radius_m', fillet_radius_m)
    Rg = 0.5 * _positive('grain_diameter_m', grain_diameter_m)
    h, R1 = 0.5 * t + f, Ro - f
    if R1 <= h:
        raise PortGeometryError('slice_vanishes', 'the diametral web and the '
                                'fillet leave no D port')
    a = math.acos(h / R1)
    p = complex(R1 * np.exp(-1j * a))
    core = Core([Line(p.conjugate(), p), Arc(0j, R1, -a, 2.0 * a)])
    return PortSet('double_d', [Port('d', core, f, 2)], 2.0 * Rg,
                   [('d', 'd', t), ('wall', 'd', Rg - Ro)],
                   {'outer_radius_m': Ro, 'web_thickness_m': t,
                    'fillet_radius_m': f})


def star(points, tip_radius_m, valley_radius_m, fillet_radius_m,
         grain_diameter_m):
    """``points`` uçlu yıldız port. Uçlar ``fillet_radius_m`` ile
    yuvarlanır (``tip_radius_m`` yuvarlak ucun en dış noktası), vadideki
    yakıt köşeleri sivridir."""
    from scipy.optimize import brentq
    n = _count('points', points, 3)
    Rt = _positive('tip_radius_m', tip_radius_m)
    Rv = _positive('valley_radius_m', valley_radius_m)
    f = _non_negative('fillet_radius_m', fillet_radius_m)
    Rg = 0.5 * _positive('grain_diameter_m', grain_diameter_m)
    half = math.pi / n
    tip = Rt - f
    if Rv >= Rt * math.cos(half):
        raise PortGeometryError('star_not_reentrant', 'the valley radius is '
                                'not inside the chord between two tips; the '
                                'section is not a star')

    def valley(rv):
        """Çekirdek vadi yarıçapı ``rv`` iken gerçek vadi yarıçapı."""
        edge = tip * complex(math.cos(half), math.sin(half)) - rv
        return rv + f / math.sin(math.atan2(edge.imag, edge.real))
    if f > 0.0:
        lo, hi = 1e-9 * Rt, min(Rv, tip * math.cos(half))
        if tip <= 0.0 or valley(lo) > Rv:
            raise PortGeometryError('star_fillet_too_large', 'the tip fillet '
                                    'does not fit between the valley and the '
                                    'tip radius')
        rv = brentq(lambda r: valley(r) - Rv, lo, hi, xtol=1e-16, rtol=1e-15)
    else:
        rv = Rv
    nok = []
    for k in range(n):
        nok.append(complex(tip * np.exp(1j * TWO_PI * k / n)))
        nok.append(complex(rv * np.exp(1j * (TWO_PI * k / n + half))))
    core = Core([Line(a, b) for a, b in zip(nok, nok[1:] + nok[:1])])
    return PortSet('star', [Port('star', core, f)], 2.0 * Rg,
                   [('wall', 'star', Rg - Rt)],
                   {'points': n, 'tip_radius_m': Rt, 'valley_radius_m': Rv,
                    'fillet_radius_m': f})


def helical(port_diameter_m, helix_radius_m, pitch_m, grain_diameter_m,
            starts=1):
    """Helisel port: ``pitch_m`` bir turun eksenel ilerlemesi."""
    n = _count('starts', starts, 1)
    r = 0.5 * _positive('port_diameter_m', port_diameter_m)
    R = _positive('helix_radius_m', helix_radius_m)
    P = _positive('pitch_m', pitch_m)
    Rg = 0.5 * _positive('grain_diameter_m', grain_diameter_m)
    port = HelicalPort('helix', r, R, P, n)
    gaps = [('wall', 'helix', Rg - R - r),
            # Boru yarıçapı eğrilik yarıçapına varınca yüzey kendini keser.
            ('curvature', 'helix', port.curvature_radius_m - r)]
    d = port.strand_distance_m()
    if math.isfinite(d):
        gaps.append(('helix', 'helix', d - 2.0 * r))
    return PortSet('helical', [port], 2.0 * Rg, gaps, {
        'port_diameter_m': 2.0 * r, 'helix_radius_m': R, 'pitch_m': P,
        'starts': n, 'path_ratio': port.path_ratio,
        'curvature_radius_m': port.curvature_radius_m})


#: Şekil adı -> kurucu.
SHAPES = {'single_circular': single_circular, 'circular_ring': circular_ring,
          'wagon_wheel': wagon_wheel, 'star': star, 'double_d': double_d,
          'helical': helical}
