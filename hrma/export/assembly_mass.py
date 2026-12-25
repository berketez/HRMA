"""Montaj kütlesi, ağırlık merkezi ve atalet tensörü (boş / dolu).

ÖH V308 PARÇA-MONTAJ (22 Ara 2026). OCC'siz; hacim momentleri kapalı biçimde:

* dönel katı: ``∫∫ xⁱ rʲ dA`` Green teoremiyle kenar toplamı (çokgende tam);
* silindir, altıgen, halka, torus: el kitabı bağıntısı;
* eğimli delik: iki paralel düzlemle kesilen silindir (kesit elips, alan
  ``πa²/cos φ``); radyal delik ve soğutma kanalı: Gauss integrali.

Her parça ``(V, S = ∫r dV, P = ∫r rᵀ dV)`` üçlüsüyle taşınır; toplanır ya da
çıkarılır, atalet ``I = tr(P)·1 − P``. Paralel eksen teoremi böylece kendiliğinden
uygulanır.

Yoğunluk UYDURULMAZ: malzeme veritabanı, ısıl koruma tablosu, hibrit yakıt
tablosu ya da motor sonucunda yayımlanan alan. Bulunamazsa parçanın kütlesi
boş kalır, eksik girdinin adı yazılır ve toplam ``complete = False`` olur.

"Boş": itici (``class = propellant``) dışındaki bütün çizilen parçalar.
"Dolu": itici ve kayıtta akışkanı bildirilen iç hacimler dahil. Sıvı motorda
itici tanktadır; o kütle bu montajda değildir.
"""

import math
from dataclasses import replace

import numpy as np

from hrma.export.assembly_model import AssemblyError, radial_wall
from hrma.utils.input_guard import finite_positive

_G3 = ((-math.sqrt(0.6), 5.0 / 9.0), (0.0, 8.0 / 9.0),
       (math.sqrt(0.6), 5.0 / 9.0))
#: Eğri yüzle sınırlı deliklerin ve kanalların kalınlık yönü integrali.
_GN = np.polynomial.legendre.leggauss(48)
_GC = np.polynomial.legendre.leggauss(8)
#: Kanal kesiti dönel yüze taşınırken kenar örnekleme boyu [mm].
_CHANNEL_SEGMENT_MM = 0.5


class Moments:
    """``V`` [mm³], ``S`` [mm⁴], ``P`` [mm⁵] (başlangıç noktasına göre)."""

    def __init__(self, V=0.0, S=None, P=None):
        self.V = float(V)
        self.S = np.zeros(3) if S is None else np.asarray(S, dtype=float)
        self.P = np.zeros((3, 3)) if P is None else np.asarray(P, float)

    def __add__(self, o):
        return Moments(self.V + o.V, self.S + o.S, self.P + o.P)

    def __sub__(self, o):
        return Moments(self.V - o.V, self.S - o.S, self.P - o.P)

    def scaled(self, k):
        return Moments(self.V * k, self.S * k, self.P * k)

    @property
    def centroid(self):
        return self.S / self.V

    def inertia_about(self, nokta):
        """``nokta``ya göre atalet tensörü (birim yoğunlukla) [mm⁵]."""
        c = np.asarray(nokta, dtype=float)
        P = (self.P - np.outer(self.S, c) - np.outer(c, self.S)
             + self.V * np.outer(c, c))
        return np.trace(P) * np.eye(3) - P


# ---------------------------------------------------------------------------
# Temel hacimler
# ---------------------------------------------------------------------------
def _ring_moment(halka, i, j):
    """``∫∫ xⁱ rʲ dA`` (Green; halka yönüyle işaretli)."""
    t = 0.0
    k = list(halka)
    for (x0, r0), (x1, r1) in zip(k, k[1:]):
        dr = r1 - r0
        if dr == 0.0:
            continue
        for g, w in _G3:
            s = 0.5 * (1.0 + g)
            t += 0.5 * w * dr * (x0 + s * (x1 - x0)) ** (i + 1) \
                * (r0 + s * dr) ** j
    return t / (i + 1)


def area_moment(poligon, i, j):
    """Delikli çokgenin ``∫∫ xⁱ rʲ dA`` momenti (derece ≤ 4'te tam)."""
    if hasattr(poligon, 'geoms'):
        return sum(area_moment(p, i, j) for p in poligon.geoms
                   if p.geom_type == 'Polygon')
    if poligon.is_empty or poligon.geom_type != 'Polygon':
        return 0.0
    dis = abs(_ring_moment(poligon.exterior.coords, i, j)) \
        if (i, j) == (0, 0) else _signed(poligon.exterior, i, j)
    for h in poligon.interiors:
        dis -= _signed(h, i, j)
    return dis


def _signed(halka, i, j):
    m = _ring_moment(halka.coords, i, j)
    return m if halka.is_ccw else -m


def revolved(poligon):
    """(x, r) kesitinin X ekseni etrafında tam dönel katısı."""
    V = 2.0 * math.pi * area_moment(poligon, 0, 1)
    Sx = 2.0 * math.pi * area_moment(poligon, 1, 1)
    Pxx = 2.0 * math.pi * area_moment(poligon, 2, 1)
    Pyy = math.pi * area_moment(poligon, 0, 3)
    return Moments(V, [Sx, 0.0, 0.0], np.diag([Pxx, Pyy, Pyy]))


def prism_x(alan, ikinci, y, z, x0, x1):
    """Eksene paralel, kesiti yön bağımsız (daire, altıgen) prizma."""
    L = x1 - x0
    V = alan * L
    xm = 0.5 * (x0 + x1)
    c = np.array([xm, y, z])
    P = V * np.outer(c, c)
    P[0, 0] += V * L * L / 12.0
    P[1, 1] += ikinci * L
    P[2, 2] += ikinci * L
    return Moments(V, V * c, P)


def cylinder_x(r, y, z, x0, x1):
    return prism_x(math.pi * r * r, math.pi * r ** 4 / 4.0, y, z, x0, x1)


def hexagon_x(r_kose, y, z, x0, x1):
    """Düzgün altıgen: alan ``3√3/2·r²``, eksene göre atalet ``5√3/16·r⁴``."""
    return prism_x(1.5 * math.sqrt(3.0) * r_kose ** 2,
                   5.0 * math.sqrt(3.0) / 16.0 * r_kose ** 4, y, z, x0, x1)


def torus(x, R, a):
    """Dolu torus (eksen X): ``V = 2π²Ra²``, ``∫r² dV = V(R² + 3a²/4)``."""
    V = 2.0 * math.pi ** 2 * R * a * a
    Pyy = V * (R * R / 2.0 + 3.0 * a * a / 8.0)
    return Moments(V, [V * x, 0.0, 0.0],
                   np.diag([V * (x * x + a * a / 4.0), Pyy, Pyy]))


def oblique_cylinder(h, r):
    """``x = x0`` ve ``x = x1`` düzlemleri arasında kalan eğimli silindir."""
    d = np.array(h.direction)
    y0, z0 = h.yz
    A = math.pi * r * r / d[0]
    yan = d[1:] / d[0]
    boy = float(np.hypot(*yan))
    u = yan / boy if boy > 0.0 else np.array([1.0, 0.0])
    v = np.array([-u[1], u[0]])
    ikinci = (A * r * r / 4.0) * (np.outer(u, u) / d[0] ** 2
                                  + np.outer(v, v))
    out = Moments()
    L = h.x1 - h.x0
    for g, w in _G3:
        x = 0.5 * (h.x0 + h.x1) + 0.5 * L * g
        c = np.array([x, y0 + yan[0] * (x - h.x_ref),
                      z0 + yan[1] * (x - h.x_ref)])
        dV = 0.5 * w * L * A
        P = dV * np.outer(c, c)
        P[1:, 1:] += 0.5 * w * L * ikinci
        out = out + Moments(dV, dV * c, P)
    return out


def _rotated(yerel, aci_deg):
    """Yerel ``(x, ρ, t)`` momentlerini motor eksenine (x, y, z) çevirir."""
    a = math.radians(aci_deg)
    R = np.array([[1.0, 0.0, 0.0],
                  [0.0, math.cos(a), -math.sin(a)],
                  [0.0, math.sin(a), math.cos(a)]])
    return Moments(yerel.V, R @ yerel.S, R @ yerel.P @ R.T)


def placed(yerel, baslangic, eksen):
    """Yerel ekseni X olan dönel momentleri ``baslangic`` + ``eksen``
    yerleşimine taşır (dönel olduğu için enine yön önemsizdir)."""
    e = np.asarray(eksen, dtype=float)
    yan = np.array([0.0, 0.0, 1.0]) if abs(e[2]) < 0.9 else \
        np.array([1.0, 0.0, 0.0])
    v = np.cross(e, yan)
    v /= np.linalg.norm(v)
    R = np.column_stack([e, v, np.cross(e, v)])
    o = np.asarray(baslangic, dtype=float)
    S = R @ yerel.S
    P = (R @ yerel.P @ R.T + np.outer(S, o) + np.outer(o, S)
         + yerel.V * np.outer(o, o))
    return Moments(yerel.V, S + yerel.V * o, P)


def shaped_axial_hole(kesit, h):
    """Eğri ya da eğik yüzlü eti delen eksenel delik: delik dairesi üzerinde
    etin x boyu integrali (Gauss × düzgün açı)."""
    from hrma.export.assembly_model import _axial_intervals
    a = h.d / 2.0
    out = Moments()
    n_aci = 32
    for g, w in zip(*np.polynomial.legendre.leggauss(16)):
        ro = 0.5 * a * (1.0 + g)
        for k in range(n_aci // 2 + 1):
            fi = 2.0 * math.pi * k / n_aci
            kat = 1.0 if k in (0, n_aci // 2) else 2.0   # t -> -t simetrisi
            dA = 0.5 * a * w * ro * 2.0 * math.pi / n_aci * kat
            y, t = h.ring_r + ro * math.cos(fi), ro * math.sin(fi)
            for x0, x1 in _axial_intervals(kesit, math.hypot(y, t)):
                x0, x1 = max(x0, h.x0), min(x1, h.x1)
                if x1 <= x0:
                    continue
                L, m1 = x1 - x0, (x1 ** 2 - x0 ** 2) / 2.0
                V = L * dA
                P = np.array([[(x1 ** 3 - x0 ** 3) / 3.0 * dA, m1 * y * dA,
                               0.0], [m1 * y * dA, V * y * y, 0.0],
                              [0.0, 0.0, V * t * t]])
                out = out + Moments(V, [m1 * dA, V * y, 0.0], P)
    return _rotated(out, h.angle_deg)


def radial_hole(h, r0, r1):
    """Silindirik eti (``r0``-``r1``) radyal delen matkabın aldığı hacim."""
    a = h.d / 2.0
    if a >= r1:
        raise AssemblyError('hole_direction_invalid',
                            'a radial hole is wider than the wall it drills')
    out = Moments()
    for g, w in zip(*_GN):
        th = 0.5 * math.pi * g
        t = a * math.sin(th)
        c = a * math.cos(th)
        agirlik = 0.5 * math.pi * w * c      # dt
        p0 = math.sqrt(max(0.0, r0 * r0 - t * t))
        p1 = math.sqrt(r1 * r1 - t * t)
        n0, n1, n2 = p1 - p0, (p1 ** 2 - p0 ** 2) / 2.0, (p1 ** 3
                                                          - p0 ** 3) / 3.0
        x0 = 2.0 * c * agirlik
        x2 = 2.0 * c ** 3 / 3.0 * agirlik
        xr = h.x_ref
        V = x0 * n0
        P = np.array([[x2 * n0 + xr * xr * V, xr * x0 * n1, xr * V * t],
                      [xr * x0 * n1, x0 * n2, x0 * n1 * t],
                      [xr * V * t, x0 * n1 * t, V * t * t]])
        out = out + Moments(V, [xr * V, x0 * n1, V * t], P)
    return _rotated(out, h.angle_deg)


def shaped_radial_hole(et, h):
    """Eğri eti (torus, koni) radyal delen matkap: delik dairesinin her
    noktasında etin ``s`` boyu, ``s = √(r² − t²)``."""
    from shapely.geometry import LineString
    a = h.d / 2.0
    out = Moments()
    n_aci = 48
    for g, w in zip(*np.polynomial.legendre.leggauss(20)):
        ro = 0.5 * a * (1.0 + g)
        for k in range(n_aci):
            fi = 2.0 * math.pi * (k + 0.5) / n_aci
            dA = 0.5 * a * w * ro * 2.0 * math.pi / n_aci
            x, t = h.x_ref + ro * math.cos(fi), ro * math.sin(fi)
            c = et.intersection(LineString([(x, -1.0),
                                            (x, et.bounds[3] + 1.0)]))
            for q in getattr(c, 'geoms', [c]):
                if q.is_empty or q.length == 0.0:
                    continue
                s0, s1 = (math.sqrt(max(0.0, r * r - t * t))
                          for r in (q.bounds[1], q.bounds[3]))
                s0 = max(s0, h.r_stop)
                if s1 <= s0:
                    continue
                n0, n1, n2 = (s1 - s0) * dA, (s1 ** 2 - s0 ** 2) / 2 * dA, \
                    (s1 ** 3 - s0 ** 3) / 3 * dA
                out = out + Moments(n0, [x * n0, n1, t * n0], np.array(
                    [[x * x * n0, x * n1, x * t * n0],
                     [x * n1, n2, t * n1], [x * t * n0, t * n1,
                                            t * t * n0]]))
    return _rotated(out, h.angle_deg)


def squared_channel_region(k):
    """Astarın kendi kanalında bölge, uçları eksene DİK düzlemle bitmiş.

    Montaj modeli tavanı tabanın normal ofsetinden kurar; taban eğimli
    bitiyorsa bölgenin ucu da eğik kalır, oysa katı kurucu kanalı
    ``x_end_mm`` düzleminde keser. Aradaki üçgen (47 kanallı astarda
    41 mm³, göreli 6,3e-5) burada eklenir."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    bolge = k['region']
    if not k.get('built_in'):
        return bolge
    nok = list(bolge.exterior.coords)[:-1]
    ek = []
    for x in (bolge.bounds[0], bolge.bounds[2]):
        i = min(range(len(nok)), key=lambda j: (abs(nok[j][0] - x) > 1e-9,
                                                nok[j][1]))
        for o in (nok[i - 1], nok[(i + 1) % len(nok)]):
            # Taban ucundan tavana giden eğik kenar (öteki komşu tabandır).
            if o[1] - nok[i][1] > 1.5 * k['depth_mm'] and \
                    abs(o[0] - x) > 1e-9 and \
                    abs(o[0] - x) < 2.0 * k['depth_mm']:
                ek.append(Polygon([nok[i], o, (x, o[1])]).buffer(0.0))
    return unary_union([bolge] + ek) if ek else bolge


#: Hesaplanmış kanallar: aynı kesit ve kanal, itki çerçevesi turlarında ve
#: montajda yeniden sorulur. Girdinin tamamı anahtardadır; sonuç aynıdır.
_channel_memo = {}
CHANNEL_MEMO_MAX = 32


def channel(kesit, k):
    """``_channel``; aynı girdide bir kez hesaplanır."""
    anahtar = (kesit.wkb, repr(sorted(
        (a, v.wkb if hasattr(v, 'wkb') else [q.wkb for q in v]
         if a == 'windows' else v) for a, v in k.items())))
    if anahtar not in _channel_memo:
        if len(_channel_memo) >= CHANNEL_MEMO_MAX:
            _channel_memo.pop(next(iter(_channel_memo)))
        _channel_memo[anahtar] = _channel(kesit, k)
    return _channel_memo[anahtar]


def _channel(kesit, k):
    """Bir kanalın parçadan aldığı hacim. Oluğun yanakları meridyen
    düzlemine paralel (sabit genişlik); parça yüzeyi dönel olduğu için
    ``t`` ötesinde ``ρ = √(r² − t²)``."""
    w2 = k['width_mm'] / 2.0
    bolge = squared_channel_region(k)
    out = Moments()
    from shapely.geometry import Polygon
    genis = kesit.intersection(bolge.buffer(2.0 * w2 + k['depth_mm'])) \
        .segmentize(_CHANNEL_SEGMENT_MM)
    for g, w in zip(*_GC):
        t = w2 * g
        agirlik = w2 * w

        def tasi(p):
            return Polygon([(x, math.sqrt(max(0.0, r * r - t * t)))
                            for x, r in p.exterior.coords],
                           [[(x, math.sqrt(max(0.0, r * r - t * t)))
                             for x, r in h.coords] for h in p.interiors])
        for p in getattr(genis, 'geoms', [genis]):
            if p.geom_type != 'Polygon':
                continue
            o = tasi(p).intersection(bolge)
            A = area_moment(o, 0, 0)
            if A == 0.0:
                continue
            mx, mr = area_moment(o, 1, 0), area_moment(o, 0, 1)
            P = np.array([[area_moment(o, 2, 0), area_moment(o, 1, 1),
                           mx * t],
                          [area_moment(o, 1, 1), area_moment(o, 0, 2),
                           mr * t],
                          [mx * t, mr * t, A * t * t]])
            out = out + Moments(A, [mx, mr, A * t], P).scaled(agirlik)
    return out


# ---------------------------------------------------------------------------
# Parça momentleri
# ---------------------------------------------------------------------------
def _hole_segment(m, h):
    """Deliğin eksen parçası: iki uç nokta."""
    if h.radial:
        et, _alt = radial_wall(m.section, h.x_ref, h.ring_r, h.d / 2.0)
        r0, r1 = max(et.bounds[1], h.r_stop), et.bounds[3]
        u = h.direction
        return [(h.x_ref, r * u[1], r * u[2]) for r in (r0, r1)]
    return [(x, *h.at(x)) for x in (h.x0, h.x1)]


def _segment_distances(P, Q):
    """Doğru parçaları arasındaki en kısa uzaklıklar (n × n)."""
    d = Q - P
    n = len(P)
    r = P[:, None, :] - P[None, :, :]
    a = np.einsum('ij,ij->i', d, d)
    b = d @ d.T
    c = np.einsum('ik,ijk->ij', d, r)            # d1·r
    f = np.einsum('jk,ijk->ij', d, r)            # d2·r
    A, E = a[:, None] * np.ones(n), a[None, :] * np.ones((n, 1))
    pay = A * E - b * b
    s = np.where(pay > 1e-12 * A * E, np.clip(
        (b * f - c * E) / np.where(pay > 0, pay, 1.0), 0.0, 1.0), 0.0)
    t = (b * s + f) / E
    s = np.where(t < 0.0, np.clip(-c / A, 0.0, 1.0),
                 np.where(t > 1.0, np.clip((b - c) / A, 0.0, 1.0), s))
    t = np.clip(t, 0.0, 1.0)
    v = r + s[..., None] * d[:, None, :] - t[..., None] * d[None, :, :]
    return np.sqrt(np.einsum('ijk,ijk->ij', v, v))


def _overlapping_holes(m):
    """İç içe geçen delik çiftleri ``[(a, b)]`` (hacim iki kez düşülür).
    Havşa ile kendi orifisi uç uca değer; o çift sayılmaz."""
    if len(m.holes) < 2:
        return []
    out = []
    uc = np.array([_hole_segment(m, h) for h in m.holes])
    yari = np.array([h.d / 2.0 for h in m.holes])
    D = _segment_distances(uc[:, 0], uc[:, 1])
    kesisen = D < (yari[:, None] + yari[None, :]) * (1.0 - 1e-9)
    np.fill_diagonal(kesisen, False)
    for i, j in zip(*np.nonzero(np.triu(kesisen))):
        a, b = m.holes[i], m.holes[j]
        if (a.radial or b.radial) and _disjoint_bores(m, a, b):
            continue
        if 'counterbore' in (a.circuit, b.circuit) and not a.radial and \
                not b.radial:
            o, c = (a, b) if b.circuit == 'counterbore' else (b, a)
            if o.circuit != 'counterbore' and math.hypot(
                    *(u - v for u, v in zip(o.at(c.x_ref), c.yz))) < 1e-6:
                continue            # kendi havşası
        out.append((a, b))
    return out


def crossed_bores(m, a, b):
    """Eksenleri dik kesişen radyal ve eksenel deliğin ORTAK hacmi (yakıt
    geçidinin dirseği); başka konumda ``None``.

    Yerel ``(x, s, t)``: radyal delik ``(x − x₀)² + t² ≤ a²``, eksenel delik
    ``(s − R)² + t² ≤ b²``. Sabit ``t``de kesit dikdörtgendir; ``t`` boyunca
    Gauss (``t = w sin θ``, uçlarda düzgün)."""
    r, e = (a, b) if a.radial else (b, a)
    if not r.radial or not e.axial or abs(math.remainder(
            r.angle_deg - e.angle_deg, 360.0)) > 1e-9:
        return None
    et, _alt = radial_wall(m.section, r.x_ref, r.ring_r, r.d / 2.0)
    if et is None:
        return None
    ra, rb, w = r.d / 2.0, e.d / 2.0, min(r.d, e.d) / 2.0
    out = Moments()
    for g, k in zip(*_GN):
        th = 0.5 * math.pi * g
        t = w * math.sin(th)
        dt = 0.5 * math.pi * k * w * math.cos(th)
        hx, hs = math.sqrt(max(0.0, ra * ra - t * t)), math.sqrt(
            max(0.0, rb * rb - t * t))
        x0, x1 = max(r.x_ref - hx, e.x0), min(r.x_ref + hx, e.x1)
        ic = r.r_stop or math.sqrt(max(0.0, et.bounds[1] ** 2 - t * t))
        dis = math.sqrt(max(0.0, et.bounds[3] ** 2 - t * t))
        s0, s1 = max(e.ring_r - hs, ic), min(e.ring_r + hs, dis)
        if x1 <= x0 or s1 <= s0:
            continue
        V = (x1 - x0) * (s1 - s0) * dt
        xm, sm = 0.5 * (x0 + x1), 0.5 * (s0 + s1)
        xx = xm * xm + (x1 - x0) ** 2 / 12.0
        ss = sm * sm + (s1 - s0) ** 2 / 12.0
        out = out + Moments(V, [xm * V, sm * V, t * V], V * np.array(
            [[xx, xm * sm, xm * t], [xm * sm, ss, sm * t],
             [xm * t, sm * t, t * t]]))
    return _rotated(out, r.angle_deg)


def _bore_band(m, h):
    """Deliğin kapladığı ``(x0, x1, r0, r1)`` kutusu (düz uçlu silindir)."""
    if h.radial:
        (_x, ya, za), (_y, yb, zb) = _hole_segment(m, h)
        lo, hi = math.hypot(ya, za), math.hypot(yb, zb)
        # Silindirik yüzde biten deliğin kenarı eksen ucundan içeridedir.
        return h.x0, h.x1, math.sqrt(max(0.0, lo * lo - (h.d / 2.0) ** 2)), \
            hi
    uc = [math.hypot(*h.at(x)) for x in (h.x0, h.x1)]
    return h.x0, h.x1, min(uc) - h.d / 2.0, max(uc) + h.d / 2.0


def _disjoint_bores(m, a, b):
    """Biri radyal iki deliğin (x, r) kutuları ayrık mı? Eksen uzaklığı
    ölçüsü silindirlerin düz uçlarını yarım küre sayar; uç uca bakan iki
    delik (galerinin iki yanındaki geçitler) kesişmez."""
    p, q = _bore_band(m, a), _bore_band(m, b)
    return (min(p[1], q[1]) - max(p[0], q[0]) <= 1e-9
            or min(p[3], q[3]) - max(p[2], q[2]) <= 1e-9)


def _once(ortak, h, hesap):
    """Aynı delik takımının üyeleri birbirinin dönmüşüdür: integral bir kez
    açı 0'da alınır, sonra döndürülür."""
    k = (h.d, h.x_ref, h.x0, h.x1, h.ring_r, h.r_stop, h.radial)
    if k not in ortak:
        ortak[k] = hesap(replace(h, angle_deg=0.0))
    return _rotated(ortak[k], h.angle_deg)


def part_moments(m):
    """``(Moments, notlar)``. ``notlar`` boş değilse kapalı biçim tam
    değildir ve nedeni adıyla yazılır (katı hacmi OCC'den okunur)."""
    notlar = []
    if m.placed is not None and m.section is None:
        kesit, o, e = m.placed
        return placed(revolved(kesit), o, e), notlar
    if m.instances:
        top = Moments()
        for i in m.instances:
            y, z = i.yz
            for s in i.stack:
                govde = (hexagon_x if s.shape == 'hexagon' else cylinder_x)(
                    s.r_out, y, z, s.x0, s.x1)
                top = top + govde
                if s.r_in > 0.0:
                    top = top - cylinder_x(s.r_in, y, z, s.x0, s.x1)
        return top, notlar
    geo = m.record['geometry']
    if m.kind == 'torus_ring':
        R, x = float(geo['R_center_mm']), float(geo['x_mm'])
        rf, et = float(geo['r_flow_mm']), float(geo['wall_mm'])
        top = torus(x, R, rf + et) - torus(x, R, rf)
    elif m.family == 'oring':
        a = m.std['section_diameter_mm'] / 2.0
        top = torus(float(geo['placement'][0]['x_mm']),
                    m.std['inner_diameter_mm'] / 2.0 + a, a)
    elif m.yz_section is not None:
        top = Moments()
        for x0, x1, q in m.yz_slabs or [(*m.x_range, m.yz_section)]:
            L, xm = x1 - x0, 0.5 * (x0 + x1)
            A, y1, z1 = (area_moment(q, *e) for e in ((0, 0), (1, 0), (0, 1)))
            yy, yz, zz = (area_moment(q, *e) for e in ((2, 0), (1, 1), (0, 2)))
            V = A * L
            top = top + Moments(V, [V * xm, y1 * L, z1 * L], np.array(
                [[V * (xm * xm + L * L / 12.0), xm * y1 * L, xm * z1 * L],
                 [xm * y1 * L, yy * L, yz * L], [xm * z1 * L, yz * L, zz * L]]))
        if not m.exact_section:
            notlar.append('curved_profile_sampled')
    else:
        top = revolved(m.section)
        if not m.exact_section:
            notlar.append('curved_profile_sampled')
    ortak = {}
    for h in m.holes:
        if h.radial:
            et, _alt = radial_wall(m.section, h.x_ref, h.ring_r, h.d / 2.0)
            if et is None:
                raise AssemblyError('hole_depth_ambiguous',
                                    f'part {m.id}: no wall at the radial '
                                    'hole', m.id)
            _x0, r0, _x1, r1 = et.bounds
            duz = h.r_stop == 0.0 and abs(
                et.area - h.d * (r1 - r0)) <= 1e-9 * et.area
            top = top - _once(ortak, h, lambda q: (
                radial_hole(q, r0, r1) if duz
                else shaped_radial_hole(et, q)))
            # OCC'nin varsayılan hacim integrali eyer kenarında ~2e-6 sapar.
            notlar.append('radial_hole')
            continue
        if h.axial and not _flat_wall(m, h):
            top = top - _once(ortak, h, lambda q: shaped_axial_hole(
                m.section, q))
            notlar.append('hole_through_a_curved_wall_integrated')
            continue
        top = top - (cylinder_x(h.d / 2.0, *h.yz, h.x0, h.x1) if h.axial
                     else oblique_cylinder(h, h.d / 2.0))
        if h.inner_d:
            top = top + (cylinder_x(h.inner_d / 2.0, *h.yz, h.x0, h.x1)
                         if h.axial else
                         oblique_cylinder(h, h.inner_d / 2.0))
        if not _flat_wall(m, h):
            notlar.append('hole_ends_on_a_sloped_face')
    for a, b in _overlapping_holes(m):
        ortak_v = crossed_bores(m, a, b)
        if ortak_v is None:
            notlar.append('holes_overlap')
        else:               # iki kez düşülen dirsek geri eklenir
            top = top + ortak_v
            notlar.append('crossed_bores_integrated')
    for k in m.channels:
        biri = channel(m.section, k)
        for i in range(k['count']):
            top = top - _rotated(biri, k['phase_deg']
                                 + 360.0 * i / k['count'])
        notlar.append('channel_walls_integrated')
        if _window_meets_hole(m, k):
            notlar.append('holes_overlap')
    return top, sorted(set(notlar))


def _window_meets_hole(m, k):
    """Kanal/pencere bir deliğe açılıyor mu (ortak hacim iki kez düşer)?"""
    from shapely.geometry import LineString
    adim, w2 = 2.0 * math.pi / k['count'], k['width_mm'] / 2.0
    for h in m.holes:
        if h.radial:
            continue
        (xa, ya, za), (xb, yb, zb) = _hole_segment(m, h)
        izd = LineString([(xa, math.hypot(ya, za)),
                          (xb, math.hypot(yb, zb))])
        if izd.distance(k['region']) >= h.d / 2.0 * (1.0 - 1e-9):
            continue
        a = math.atan2(za, ya) - math.radians(k['phase_deg'])
        sapma = abs(math.remainder(a, adim))
        if math.hypot(ya, za) * math.sin(min(sapma, math.pi / 2.0)) \
                < (w2 + h.d / 2.0) * (1.0 - 1e-9):
            return True
    return False


def _flat_wall(m, h):
    """Deliğin iki ucu, delik çapı boyunca aynı düzlemde mi?"""
    from hrma.export.assembly_model import _axial_intervals
    if not h.axial and not h.radial and not h.tangential_deg:
        # Eğik delik: kesitteki şeridi bütünüyle ette mi? (Kaymayı iki yana
        # birden sayan eski ölçüt, deliğin hiç gelmediği film oluğunu görüp
        # hacim karşılaştırmasını kapatıyordu.)
        from shapely.geometry import Polygon
        yari = h.d / 2.0 / h.direction[0]
        e = -math.tan(math.radians(h.incline_deg))
        r0, r1 = (h.ring_r + e * (x - h.x_ref) for x in (h.x0, h.x1))
        serit = Polygon([(h.x0, r0 - yari), (h.x1, r1 - yari),
                         (h.x1, r1 + yari), (h.x0, r0 + yari)])
        return serit.difference(m.section.buffer(1e-6)).area <= 1e-9
    kay = 0.0 if h.axial else max(
        abs(c) for c in (np.array(h.direction[1:]) / h.direction[0])) \
        * (h.x1 - h.x0)
    for r in (h.ring_r - h.d / 2.0 - kay, h.ring_r + h.d / 2.0 + kay):
        if r <= 0.0:
            continue
        if not any(a <= h.x0 + 1e-6 and b >= h.x1 - 1e-6
                   for a, b in _axial_intervals(m.section, r)):
            return False
    return True


def contained_volume_mm3(m):
    """Parçanın içinde akışkan taşıyan hacim (torus manifold)."""
    if m.kind != 'torus_ring':
        return None
    geo = m.record['geometry']
    return torus(0.0, float(geo['R_center_mm']), float(geo['r_flow_mm'])).V


# ---------------------------------------------------------------------------
# Yoğunluk
# ---------------------------------------------------------------------------
def _yaprak(d, yol):
    for p in yol.split('.'):
        d = d.get(p) if isinstance(d, dict) else None
    return finite_positive(d) if isinstance(d, (int, float)) else None


def part_density(record, motor_type, motor_data=None):
    """``(yoğunluk [kg/m³], kaynak)`` ya da ``(None, eksik girdi adı)``."""
    mal = record.get('material')
    md = motor_data if isinstance(motor_data, dict) else {}
    pid = record['id']
    if isinstance(mal, dict) and _yaprak(mal, 'density_kg_m3'):
        return _yaprak(mal, 'density_kg_m3'), {
            'kind': 'solver', 'field': f'{pid}.material.density_kg_m3'}
    itici = record.get('class') == 'propellant'
    if itici and motor_type != 'hybrid':
        # Katı motorda tek itici vardır; yoğunluğu çözücü yayımlar (plan
        # malzeme anahtarını taşımasa da kütle bilinir).
        v = _yaprak(md, 'density')
        if v is not None:
            return v, {'kind': 'solver', 'field': 'density'}
        return None, 'density (propellant)'
    if not isinstance(mal, dict) or not isinstance(mal.get('key'), str):
        return None, f'material of {record["name"]}'
    ad = mal['key']
    if itici:
        from hrma.data.propellant_database import HYBRID_FUEL_DENSITY_KG_M3
        v = _yaprak(md, 'fuel_density')
        if v is not None:
            return v, {'kind': 'solver', 'field': 'fuel_density'}
        v = HYBRID_FUEL_DENSITY_KG_M3.get(ad)
        if v:
            return float(v), {
                'kind': 'solver', 'field':
                f'propellant_database.HYBRID_FUEL_DENSITY_KG_M3[{ad}]'}
        return None, 'fuel_density'
    from hrma.data.materials_db import canonical_name, get_material
    kanonik = canonical_name(ad)
    if kanonik is not None:
        return float(get_material(kanonik)['density']), {
            'kind': 'solver', 'field': f'materials_db.{kanonik}.density'}
    from hrma.analysis.thermal_protection import ABLATIVE_MATERIALS
    for k, r in ABLATIVE_MATERIALS.items():
        if ad in (k, r['name']):
            v = r['density_kg_m3'] or get_material(r['db_record'])['density']
            return float(v), {'kind': 'solver', 'field':
                              f'thermal_protection.ABLATIVE_MATERIALS.{k}'}
    alan = 'cad_design.insulation_system.thermal_barrier'
    v = _yaprak(md, alan + '.density')
    d = md
    for p in alan.split('.'):
        d = d.get(p) if isinstance(d, dict) else None
    if v is not None and isinstance(d, dict) and d.get('material') == ad:
        return v, {'kind': 'solver', 'field': alan + '.density'}
    return None, f'density of material used by {record["name"]}'


# ---------------------------------------------------------------------------
# Montaj toplamı
# ---------------------------------------------------------------------------
def _state(toplam):
    """kg·mm² -> kg·m²; ağırlık merkezi mm."""
    if toplam.V <= 0.0:
        return None
    c = toplam.centroid
    I = toplam.inertia_about(c) * 1e-6
    O = toplam.inertia_about((0.0, 0.0, 0.0)) * 1e-6

    def _t(m):
        return {'Ixx': m[0, 0], 'Iyy': m[1, 1], 'Izz': m[2, 2],
                'Ixy': m[0, 1], 'Ixz': m[0, 2], 'Iyz': m[1, 2]}
    return {'mass_kg': toplam.V, 'cg_mm': [float(v) for v in c],
            'inertia_cg_kg_m2': {k: float(v) for k, v in _t(I).items()},
            'inertia_origin_kg_m2': {k: float(v) for k, v in _t(O).items()}}


def mass_properties(models, motor_type, motor_data=None):
    """Parça parça ve toplam kütle özellikleri.

    ``empty`` / ``loaded`` yalnız yoğunluğu bilinen parçaların toplamıdır;
    eksik parça varsa ``complete`` False olur ve ``missing_inputs`` gereken
    girdiyi adıyla sayar. Tensör işareti: ``Ixy`` = −∫xy dm (tensör öğesi)."""
    satir, eksik = {}, []
    bos, dolu = Moments(), Moments()
    for m in models.values():
        top, notlar = part_moments(m)
        if top.V <= 0.0:
            raise AssemblyError('part_volume_not_positive',
                                f'part {m.id}: features remove the whole '
                                'part', m.id)
        rho, kaynak = part_density(m.record, motor_type, motor_data)
        kayit = {'volume_mm3': top.V, 'count': m.count,
                 'centroid_mm': [float(v) for v in top.centroid],
                 'density_kg_m3': rho, 'mass_kg': None,
                 'density_source': kaynak if rho is not None else None,
                 'volume_notes': notlar}
        if rho is None:
            eksik.append({'part': m.id, 'input': kaynak})
        else:
            kg = top.scaled(rho * 1e-9)       # mm³ -> m³
            kayit['mass_kg'] = kg.V
            if m.cls != 'propellant':
                bos = bos + kg
            dolu = dolu + kg
        sivi = m.record.get('fluid')
        if isinstance(sivi, dict):
            r = _yaprak(sivi, 'density_kg_m3')
            V = contained_volume_mm3(m)
            if r is None or V is None:
                eksik.append({'part': m.id, 'input': 'fluid.density_kg_m3'
                              if r is None else 'fluid volume'})
            else:
                g = m.record['geometry']
                icerik = torus(float(g['x_mm']), float(g['R_center_mm']),
                               float(g['r_flow_mm'])).scaled(r * 1e-9)
                kayit['fluid_mass_kg'] = icerik.V
                dolu = dolu + icerik
        satir[m.id] = kayit
    return {'units': {'mass': 'kg', 'length': 'mm', 'inertia': 'kg m2',
                      'density': 'kg/m3'},
            'frame': '+X, x=0 injector face; inertia tensor components '
                     '(products carry the tensor sign)',
            'parts': satir, 'empty': _state(bos), 'loaded': _state(dolu),
            'complete': not eksik, 'missing_inputs': eksik,
            'propellant_note': (
                'propellant is stored in the tanks, outside this assembly'
                if motor_type == 'liquid' else
                'loaded state includes the unburnt grain')}
