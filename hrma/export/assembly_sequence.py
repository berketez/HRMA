"""Takma sırası, takılabilirlik, patlatılmış görünüm ve adım verisi.

ÖH V308 PARÇA-MONTAJ (22 Ara 2026). Girdi ``assembly_model`` modelidir; OCC
yok. Yöntem: "sökerek planlama" — montajın tersi. Kalan parçalar arasında X
ekseni boyunca hiçbir şeye çarpmadan çekilebilen parça sökülür; söküm
sırasının tersi takma sırasıdır. Tek parça çekilemiyorsa, engel çizgesinin
(yönlü "kim kimi tutuyor" çizgesi) dışarıya ok vermeyen kapalı kümesi alt
montaj olarak çekilir. Dayanak: Wilson ve Latombe, "Geometric reasoning about
mechanical assembly", Artificial Intelligence 71 (1994) 371-396 (yön başına
engel çizgesi); yerel kopya yok, sayfa doğrulanmadı.

Engel denetimi süpürmedir: parçanın kesiti ±X yönünde sonsuza kaydırılır;
süpürülen bölge başka parçanın metaline ``contact_tolerance_mm``den derin
girerse yol kapalıdır. Takma yönleri: ±X; radyal yerleşimli gövdede (ağız,
ateşleyici) ayrıca kendi ekseni (``RADIAL_OUT``); ±X'i kapalı somun ve pulda
yandan giriş (``LATERAL``). Başka yön denenmez; hiçbiri açık değilse sıra ADLI
olarak reddedilir.

Alt montajlar
-------------
* Kaynaklı parçalar (``weld_bead.between`` ya da kaynak bildiren
  ``interfaces``) sıraya tek gövde girer: kaynak tezgâhta yapılır, sonra
  gövde takılır.
* Oluğu taban parçada olmayan conta, oluğunun sahibiyle birlikte girer.
* Radyal oluktaki conta ve segman esner: oluktan çıkacak kadar radyal
  ötelenir, sonra eksenel kayar.

Patlatma
--------
Her takılan parça, sökme yönünde kendinden öncekilerin sınır kutusunun
dışına alınır. Öteleme t ∈ [0, 1] ile doğrusal ölçeklenince hiçbir çift
çakışmaz: iki parçanın bağıl hareketi, sökme sırasında engelsiz bulunan
yöndedir ya da x aralıkları baştan sona ayrıktır (test bunu sayısal sınar).
Radyal gövde varsa bu güvence yalnız ADIM ADIM oynatmada geçerlidir
(``simultaneous_safe`` False): boru yanındaki parça eksenel kayarken radyal
gövde henüz yolda olabilir.
"""

import math

from shapely.affinity import translate
from shapely.geometry import Polygon, box
from shapely.ops import unary_union

from hrma.export.assembly_model import contact_tolerance_mm

#: Patlatılmış görünümde parçalar arası boşluk: montaj boyunun kesri.
#: GÖRÜNÜM ayarıdır; hiçbir ölçüye girmez.
EXPLODE_GAP_FRACTION = 0.04

#: Sökmede öncelik: somun, pul, cıvata, sonra öbür parçalar.
_FAMILY_RANK = {'hex_nut': 0, 'washer': 1, 'hex_bolt': 2, 'socket_screw': 2}

#: Radyal gövdenin kendi ekseninde dışa çekilmesi (±1: ±X).
RADIAL_OUT = 'R'
#: Somun/pulun yandan çıkışı: ±X'te cıvatadan kurtulacak kadar kayar, sonra
#: her biri kendi açısında dışa gider. Yalnız ±X tamamen kapalıysa denenir
#: (iki flanş arasına takılan somun).
LATERAL = {'L+': 1, 'L-': -1}
#: Yandan çıkışta cıvata ucundan bırakılan eksenel pay [mm] (hareket ayarı).
LATERAL_CLEARANCE_MM = 1.0

#: Taban parça rolleri (ilk konan): kasa, yoksa ceket/gövde.
BASE_ROLES = ('case', 'jacket', 'nozzle_housing')


class Body:
    """Bir parça ya da standart parçanın aynı yüze oturan yerleşimleri."""

    def __init__(self, model, idx=None):
        self.model = model
        self.idx = idx
        self.key = (model.id, tuple(idx) if idx is not None else None)
        self._sweep = {}
        self.section = model.section
        # Radyal oluktaki halka: oluktan çıkmış (esnemiş) kesit ve oluğun
        # sahibi. Halka sahibiyle birlikte giriyorsa esneme yalnız sahibine
        # karşı geçerlidir; tek başına giriyorsa herkese karşı.
        self.shifted = None
        self.groove_owner = None
        self.rides_with_owner = False

    @property
    def instances(self):
        return [self.model.instances[i] for i in self.idx] \
            if self.idx is not None else []

    @property
    def radial(self):
        return self.model.radial

    @property
    def x_range(self):
        if self.idx is None:
            return self.model.x_range
        s = [t for i in self.instances for t in i.stack]
        return min(t.x0 for t in s), max(t.x1 for t in s)

    @property
    def r_max(self):
        if self.idx is None:
            return self.model.r_max
        return max(i.ring_r + s.r_out for i in self.instances
                   for s in i.stack)

    def flexes_against(self, o):
        return self.shifted is not None and (
            not self.rides_with_owner or o.model.id == self.groove_owner)

    def sweep(self, yon):
        """Kesitin ``yon`` yönünde sonsuza süpürdüğü bölge."""
        if yon not in self._sweep:
            self._sweep[yon] = _sweep(self.section, yon)
        return self._sweep[yon]


class Item:
    """Birlikte hareket eden gövdeler (tek parça ya da alt montaj)."""

    def __init__(self, bodies, kind='part'):
        self.bodies = list(bodies)
        self.kind = kind
        self.sub = None            # alt montajın kendi iç sırası
        self.offset = (0.0, 0.0, 0.0)   # patlatma ötelemesi (grubu içinde)
        self.lateral = None        # yandan çıkış: eksenel kayma [mm]
        self.radial_mm = 0.0       # yandan çıkış: her yerleşimin dışa yolu

    @property
    def directions(self):
        q = [b.radial for b in self.bodies]
        if all(r is not None for r in q) and all(
                abs(r.x0 - q[0].x0) < 1e-6
                and abs(r.angle_deg - q[0].angle_deg) < 1e-6 for r in q):
            return (RADIAL_OUT, 1, -1)
        return (1, -1)

    @property
    def x_range(self):
        u = [b.x_range for b in self.bodies]
        return min(v[0] for v in u), max(v[1] for v in u)

    @property
    def r_max(self):
        return max(b.r_max for b in self.bodies)

    @property
    def rank(self):
        return min(3 if b.model.in_place else
                   _FAMILY_RANK.get(b.model.family, 9) for b in self.bodies)

    @property
    def in_place(self):
        return all(b.model.in_place for b in self.bodies)

    def needed_by(self, o):
        """``o`` bu öğe yerindeyken mi eklenir (kaynak, kaplama)?"""
        ben = {b.model.id for b in self.bodies}
        return any(ben & set(b.model.joins + b.model.welded_to)
                   for b in o.bodies)

    @property
    def label(self):
        return self.bodies[0].key[0]


_FAR = 1e9


def _sweep(kesit, yon):
    tol = contact_tolerance_mm()
    dis = Polygon(kesit.exterior).simplify(tol / 4.0)
    nok = list(dis.exterior.coords)
    X = yon * _FAR
    parca = [dis]
    for (x0, r0), (x1, r1) in zip(nok, nok[1:]):
        if r0 == r1:
            continue
        parca.append(Polygon([(x0, r0), (x1, r1), (X, r1), (X, r0)]))
    return unary_union([p for p in parca if p.is_valid and p.area > 0.0])


def _deep(g, tol):
    """Örtüşme ``tol``den derin mi (``2·alan/çevre``)?"""
    for p in getattr(g, 'geoms', [g]):
        if isinstance(p, Polygon) and p.area > 0.0 and \
                2.0 * p.area / p.length > tol:
            return True
    return False


# ---------------------------------------------------------------------------
# Engel denetimi
# ---------------------------------------------------------------------------
def _instance_vs_revolved(f, p, yon, tol):
    """Eksene paralel gövde ``f`` ``yon`` yönünde çekilirken dönel ``p``ye
    çarpar mı? Gövdeyi tamamen içine alan delikler geçittir."""
    gorulen = set()
    for i in f.instances:
        delik = tuple(sorted({(h.x0, h.x1, h.d, round(math.hypot(
            h.yz[0] - i.yz[0], h.yz[1] - i.yz[1]), 6))
            for h in p.model.holes if h.axial and math.hypot(
                h.yz[0] - i.yz[0], h.yz[1] - i.yz[1]) < h.d}))
        anahtar = (round(i.ring_r, 6), delik)
        if anahtar in gorulen:
            continue
        gorulen.add(anahtar)
        for s in i.stack:
            x0, x1 = (s.x0, _FAR) if yon > 0 else (-_FAR, s.x1)
            engel = p.section.intersection(box(
                x0, max(0.0, i.ring_r - s.r_out), x1, i.ring_r + s.r_out))
            for a, b, d, e in delik:
                if s.r_out + e <= d / 2.0 + tol:
                    engel = engel.difference(box(a - tol, -1.0, b + tol,
                                                 _FAR))
            if _deep(engel, tol):
                return True
    return False


def _instance_vs_instance(f, g, yon, tol):
    for i in f.instances:
        for j in g.instances:
            D = math.hypot(i.yz[0] - j.yz[0], i.yz[1] - j.yz[1])
            for s in i.stack:
                for t in j.stack:
                    if D <= tol:
                        yan = min(s.r_out, t.r_out) - max(s.r_in, t.r_in)
                    else:
                        yan = s.r_out + t.r_out - D
                    if yan > tol and yon * ((t.x0 + t.x1)
                                            - (s.x0 + s.x1)) > 0.0:
                        return True
    return False


def _swap(g):
    """(x, s) izini (s, x)e çevirir: süpürme hep ilk koordinattadır."""
    from shapely.ops import transform
    return transform(lambda x, y: (y, x), g)


def _slice_blocked(u, v, yon, tol):
    return any(_deep(_sweep(p, yon).intersection(v), tol)
               for p in getattr(u, 'geoms', [u]) if p.area > 0.0)


def _radial_vs(a, b, yon, tol):
    """``a`` radyal; ``yon`` RADIAL_OUT ya da ±1. Engel, gövdenin yanal
    dilimlerinde aranır (orta düzlem ve kenara yakın iki düzlem)."""
    from hrma.export.assembly_interference import (radial_slice,
                                                   revolved_slice)
    q = a.radial
    if b.radial is not None:
        w = b.radial
        if abs((q.angle_deg - w.angle_deg + 180.0) % 360.0 - 180.0) > 1e-6:
            return False            # eksenleri ayrılır, dışarıda buluşmaz
        if yon == RADIAL_OUT and abs(q.x0 - w.x0) <= tol:
            return _deep(_sweep(q.local, 1).intersection(w.local), tol)
        if yon == RADIAL_OUT and abs(q.x0 - w.x0) >= q.r + w.r - tol:
            return False
        for k in (0.0, 0.5, 0.95):
            u, v = radial_slice(q, k * q.r), radial_slice(w, k * q.r)
            if v.is_empty:
                continue
            if yon == RADIAL_OUT:
                u, v = _swap(u), _swap(v)
            if _slice_blocked(u, v, 1 if yon == RADIAL_OUT else yon, tol):
                return True
        return False
    if b.idx is not None:
        for i in b.instances:
            f = math.radians(i.angle_deg - q.angle_deg)
            s, t = i.ring_r * math.cos(f), abs(i.ring_r * math.sin(f))
            for d in i.stack:
                if t >= q.r + d.r_out - tol:
                    continue
                if yon == RADIAL_OUT:
                    if s + d.r_out > q.local.bounds[0] and min(
                            d.x1, q.x0 + q.r) - max(d.x0, q.x0 - q.r) > tol:
                        return True
                elif min(s + d.r_out, q.local.bounds[2]) - max(
                        s - d.r_out, q.local.bounds[0]) > tol and \
                        yon * (d.x0 + d.x1 - 2.0 * q.x0) > 0.0:
                    return True
        return False
    for k in (0.0, 0.5, 0.95):
        t = k * q.r
        u = radial_slice(q, t)
        v = revolved_slice(b.model, t, q.angle_deg,
                           q.local.bounds[0] < 0.0)
        if u.is_empty or v.is_empty:
            continue
        if yon == RADIAL_OUT:
            u, v = _swap(u), _swap(v)
        if _slice_blocked(u, v, 1 if yon == RADIAL_OUT else yon, tol):
            return True
    return False


def body_blocked(a, b, yon):
    """``a`` ``yon`` (±1 = ±X, ``RADIAL_OUT``) yönünde çekilirken ``b``ye
    çarpar mı?"""
    tol = contact_tolerance_mm()
    if a.radial is not None:
        return _radial_vs(a, b, yon, tol)
    if b.radial is not None:
        return _radial_vs(b, a, -yon, tol)
    if a.idx is not None and b.idx is not None:
        return _instance_vs_instance(a, b, yon, tol)
    if a.idx is not None:
        return _instance_vs_revolved(a, b, yon, tol)
    if b.idx is not None:
        return _instance_vs_revolved(b, a, -yon, tol)
    if a.flexes_against(b):
        return _deep(_sweep(a.shifted, yon).intersection(b.section), tol)
    if b.flexes_against(a):
        return _deep(_sweep(b.shifted, -yon).intersection(a.section), tol)
    return _deep(a.sweep(yon).intersection(b.section), tol)


class _Blocks:
    """Engel sonuçlarının önbelleği (gövde çifti × yön)."""

    def __init__(self):
        self._c = {}

    def body(self, a, b, yon):
        k = (a.key, b.key, yon)
        if k not in self._c:
            v = body_blocked(a, b, yon)
            self._c[k] = v
            if yon != RADIAL_OUT:
                self._c[(b.key, a.key, -yon)] = v
        return self._c[k]

    def item(self, a, b, yon):
        return any(self.body(p, q, yon) for p in a.bodies for q in b.bodies)


def lateral_exit(f, digerleri, yon, tol):
    """Bağlantı elemanının yandan çıkışı: gereken eksenel kayma [mm] ya da
    ``None`` (yol kapalı). Bir yerleşim sınanır; takım eksen etrafında
    döndüğü için gerisi aynıdır."""
    i = f.instances[0]
    R, ro = i.ring_r, max(s.r_out for s in i.stack)
    x0, x1 = f.x_range
    kay = 0.0
    for o in digerleri:                 # delikten geçen eş eksenli eleman
        for j in o.instances:
            if math.hypot(i.yz[0] - j.yz[0], i.yz[1] - j.yz[1]) > tol:
                continue
            for t in j.stack:
                if t.r_out <= min(s.r_in for s in i.stack) + tol and \
                        t.x1 > x0 + tol and t.x0 < x1 - tol:
                    kay = max(kay, t.x1 - x0 if yon > 0 else x1 - t.x0)
    kay += LATERAL_CLEARANCE_MM
    a, b = (x0, x1 + kay) if yon > 0 else (x0 - kay, x1)
    y0, y1 = x0 + yon * kay, x1 + yon * kay
    for o in digerleri:
        if o.radial is not None:
            q = o.radial
            f_ = math.radians(q.angle_deg - i.angle_deg)
            if min(b, q.x0 + q.r) - max(a, q.x0 - q.r) > tol and \
                    q.local.bounds[2] * math.cos(f_) > R - ro and \
                    abs(R * math.sin(f_)) < ro + q.r:
                return None
            continue
        if o.idx is None:
            yol = o.section.intersection(box(a, max(0.0, R - ro), b, R + ro))
            cik = o.section.intersection(box(y0, max(0.0, R - ro), y1, _FAR))
            if _deep(yol, tol) or _deep(cik, tol):
                return None
            continue
        for j in o.instances:
            f_ = math.radians(j.angle_deg - i.angle_deg)
            s_, t_ = j.ring_r * math.cos(f_), abs(j.ring_r * math.sin(f_))
            for d in j.stack:
                if t_ >= ro + d.r_out - tol:
                    continue
                es = t_ <= tol and abs(s_ - R) <= tol
                if es and d.r_out <= min(k.r_in for k in i.stack) + tol:
                    if min(y1, d.x1) - max(y0, d.x0) > tol:
                        return None         # hâlâ cıvatanın üstünde
                    continue
                if s_ + d.r_out > R - ro and (
                        min(y1, d.x1) - max(y0, d.x0) > tol
                        or (abs(s_ - R) < ro + d.r_out and
                            min(b, d.x1) - max(a, d.x0) > tol)):
                    return None
    return yon * kay


# ---------------------------------------------------------------------------
# Esneyen parçalar (O-ring, segman)
# ---------------------------------------------------------------------------
def _groove_of(m, models):
    """Halkanın oturduğu oluk: ``(ebeveyn modeli, oluk)`` ya da ``None``."""
    c = m.section.centroid
    for p in models.values():
        for g in p.grooves:
            if g['rect'].contains(c) or _deep(
                    g['rect'].intersection(m.section),
                    contact_tolerance_mm()):
                return p, g
    return None


def _relax_seal(b, models):
    """Contanın sıkışmamış kesiti sökme denetiminde ezilmiş hâline iner:
    merkezinden en yakın metale kadar olan daire."""
    m = b.model
    if m.family != 'oring':
        return
    c = m.section.centroid
    en = min((q.section.distance(c) for q in models.values()
              if q is not m and q.section is not None), default=None)
    r = m.std['section_diameter_mm'] / 2.0
    if en is not None and 0.0 < en < r:
        b.section = c.buffer(en, quad_segs=64)


def _flex(b, models):
    """Radyal oluktaki halka: oluktan çıkacak kadar radyal ötelenmiş kesit."""
    m = b.model
    if not m.is_seal and m.family != 'retaining_ring':
        return None
    yer = _groove_of(m, models)
    if yer is None or yer[1]['type'] != 'radial':
        return yer
    _x0, r0, _x1, r1 = yer[1]['rect'].bounds
    _a, s0, _b, s1 = b.section.bounds
    # Ağız dışa bakıyorsa (mil oluğu) halka açılır, içe bakıyorsa kapanır.
    kay = r1 - s0 if yer[1]['opens'] > 0 else r0 - s1
    b.shifted = translate(b.section, yoff=kay)
    b.groove_owner = yer[0].id
    return yer


# ---------------------------------------------------------------------------
# Sökme
# ---------------------------------------------------------------------------
def _same_shape_key(b):
    """Aynı biçimli dönel parçalar (tane segmentleri) aynı yönden takılsın."""
    if b.idx is not None or b.model.section is None:
        return (b.model.id,)
    x0 = b.model.section.bounds[0]
    return tuple((round(x - x0, 6), round(r, 6))
                 for x, r in list(b.model.section.exterior.coords)[:40])


def _scc(dugum, ok):
    """Tarjan: güçlü bağlı bileşenler (dışa ok vermeyenler önce)."""
    sira, dusuk, yigin, uzerinde, out = {}, {}, [], set(), []
    sayac = [0]

    def gez(v):
        sira[v] = dusuk[v] = sayac[0]
        sayac[0] += 1
        yigin.append(v)
        uzerinde.add(v)
        for w in ok[v]:
            if w not in sira:
                gez(w)
                dusuk[v] = min(dusuk[v], dusuk[w])
            elif w in uzerinde:
                dusuk[v] = min(dusuk[v], sira[w])
        if dusuk[v] == sira[v]:
            k = []
            while True:
                w = yigin.pop()
                uzerinde.discard(w)
                k.append(w)
                if w == v:
                    break
            out.append(k)
    for v in dugum:
        if v not in sira:
            gez(v)
    return out


def _disassemble(items, base, blok):
    """Söküm sırası ``[(öğe, yön), ...]`` ve sökülemeyenler."""
    kalan = [i for i in items if i is not base]
    sokum, tercih = [], {}
    while kalan:
        hepsi = kalan + [base]
        x0 = min(i.x_range[0] for i in hepsi)
        x1 = max(i.x_range[1] for i in hepsi)
        aday = []
        for n, it in enumerate(kalan):
            if any(it.needed_by(o) for o in hepsi if o is not it):
                continue            # üstüne kaynaklı/kaplı parça duruyor
            serbest = [y for y in getattr(it, 'directions', (1, -1))
                       if not any(blok.item(it, o, y) for o in hepsi
                                  if o is not it)]
            if not serbest and len(it.bodies) == 1 and \
                    it.bodies[0].model.family in ('hex_nut', 'washer'):
                oteki = [b for o in hepsi if o is not it for b in o.bodies]
                for ad, isaret in LATERAL.items():
                    d = lateral_exit(it.bodies[0], oteki, isaret,
                                     contact_tolerance_mm())
                    if d is not None:
                        serbest, it.lateral = [ad], d
                        break
            if not serbest and it.in_place:
                serbest = [0]       # takılmaz, yerinde oluşur
            if not serbest:
                continue
            u0, u1 = it.x_range
            mesafe = {1: x1 - u0, -1: u1 - x0, RADIAL_OUT: 0.0, 0: 0.0,
                      'L+': 0.0, 'L-': 0.0}
            t = tercih.get(_same_shape_key(it.bodies[0]))
            yon = t if t in serbest else RADIAL_OUT \
                if RADIAL_OUT in serbest else serbest[0] \
                if len(serbest) == 1 else min(
                    serbest, key=lambda y: (mesafe[y], -y))
            aday.append(((it.rank, round(it.r_max, 6), mesafe[yon], n), it,
                         yon))
        if aday:
            _k, it, yon = min(aday, key=lambda a: a[0])
            if yon in (1, -1):
                tercih.setdefault(_same_shape_key(it.bodies[0]), yon)
            kalan.remove(it)
            sokum.append((it, yon))
            continue
        # Tek parça çekilemiyor: bir yönde dışa ok vermeyen küme.
        secim = None
        for yon in (1, -1):
            ok = {i: [j for j, o in enumerate(hepsi) if j != i
                      and blok.item(hepsi[i], o, yon)]
                  for i in range(len(hepsi))}
            for k in _scc(range(len(hepsi)), ok):
                if len(hepsi) - 1 in k:
                    continue
                if any(j not in k for i in k for j in ok[i]):
                    continue
                if secim is None or len(k) < len(secim[0]):
                    secim = (k, yon)
        if secim is None:
            return sokum, kalan
        kume = [hepsi[i] for i in sorted(secim[0])]
        alt = Item([b for i in kume for b in i.bodies], 'subassembly')
        ic_taban = max(kume, key=lambda i: (i.rank, i.r_max,
                                            i.x_range[1] - i.x_range[0]))
        ic, kalan_ic = _disassemble(kume, ic_taban, blok)
        if kalan_ic:
            return sokum, kalan
        alt.sub = (ic_taban, ic)
        for i in kume:
            kalan.remove(i)
        sokum.append((alt, secim[1]))
    return sokum, []


# ---------------------------------------------------------------------------
# Patlatma
# ---------------------------------------------------------------------------
def _topla(u, v):
    return tuple(a + b for a, b in zip(u, v))


def _explode(base, sokum, bosluk, ofset, r_dis):
    """Öğe başına öteleme vektörü. ``ofset``: ``{gövde anahtarı: (dx, dy,
    dz)}`` doldurur; döner patlatılmış ``(x0, x1)``. Radyal gövde kendi
    ekseninde, bütün montajın dış yarıçapının (``r_dis``) ötesine çıkar."""
    x0, x1 = base.x_range
    if base.sub:
        x0, x1 = _explode(*base.sub, bosluk, ofset, r_dis)
    for b in base.bodies:
        ofset.setdefault(b.key, (0.0, 0.0, 0.0))
    for it, yon in reversed(sokum):
        u0, u1 = it.x_range
        if it.sub:
            u0, u1 = _explode(*it.sub, bosluk, ofset, r_dis)
        if yon == RADIAL_OUT:
            d = r_dis + bosluk - min(b.radial.local.bounds[0]
                                     for b in it.bodies)
            it.offset = tuple(d * c for c in it.bodies[0].radial.u)
            r_dis += bosluk + max(b.radial.local.bounds[2]
                                  - b.radial.local.bounds[0]
                                  for b in it.bodies)
        elif yon in LATERAL:
            i = it.bodies[0].instances[0]
            ro = max(k.r_out for k in i.stack)
            it.offset = (it.lateral, 0.0, 0.0)
            it.radial_mm = r_dis + bosluk - (i.ring_r - ro)
            r_dis += bosluk + 2.0 * ro
        else:
            d = 0.0 if yon == 0 else \
                max(0.0, x1 - u0 + bosluk) if yon > 0 else \
                min(0.0, x0 - u1 - bosluk)
            it.offset = (d, 0.0, 0.0)
            x0, x1 = min(x0, u0 + d), max(x1, u1 + d)
        for b in it.bodies:
            ofset[b.key] = _topla(ofset.get(b.key, (0.0, 0.0, 0.0)),
                                  it.offset)
            b.radial_mm = getattr(b, 'radial_mm', 0.0) + it.radial_mm
    return x0, x1


def _lock_formed(govde, ofset):
    """Yerinde oluşan kabuk (öteleme 0), üstüne kaplandığı parçayı patlatılmış
    görünümde keserse o parça da yerinde kalır. Döner ``{gövde: kabuk}``;
    takma adımı değişmez (kabuk o adımda henüz yoktur)."""
    tol = contact_tolerance_mm()
    kilit = {}
    for k in govde:
        if not k.model.in_place or any(ofset[k.key]):
            continue
        for o in govde:
            d = ofset[o.key][0]
            if o.model.id in k.model.joins and o.section is not None and \
                    d != 0.0 and any(_deep(translate(
                        o.section, xoff=t * d).intersection(k.section), tol)
                        for t in (0.25, 0.5, 0.75, 1.0)):
                ofset[o.key] = (0.0, 0.0, 0.0)
                kilit[o.key] = k.model.id
    return kilit


def tightening_order(n):
    """Çapraz sıkma sırası (1'den başlar). n = 4k'da her dörtlü 90° arayla,
    öbür çift sayılarda karşılıklı ikililer; tek sayıda yarım tur atlama.

    8 ve 12 cıvatada ASME PCC-1 çapraz düzeniyle aynı dizi (ikincil kaynakla
    teyitli; Tablo 4'ün kendisi okunmadı)."""
    if n % 4 == 0:
        k = n // 4
        return [q + s * k + 1 for q in range(k) for s in (0, 2, 1, 3)]
    if n % 2 == 0:
        return [q + s * (n // 2) + 1 for q in range(n // 2) for s in (0, 1)]
    adim = max(1, (n - 1) // 2)
    return [(i * adim) % n + 1 for i in range(n)]


# ---------------------------------------------------------------------------
# Plan
# ---------------------------------------------------------------------------
def _bodies(models):
    out = []
    for m in models.values():
        if not m.instances:
            out.append(Body(m))
            continue
        kume = {}
        for i, y in enumerate(m.instances):
            kume.setdefault((round(y.x_ref, 6), y.direction), []).append(i)
        out.extend(Body(m, v) for v in kume.values())
    return out


def _base_model(models):
    donel = [m for m in models.values() if m.section is not None
             and m.family is None and not m.in_place]
    if not donel:
        return next(iter(models.values()))
    for rol in BASE_ROLES:
        aday = [m for m in donel if m.record.get('role') == rol]
        if aday:
            return max(aday, key=lambda m: m.x_range[1] - m.x_range[0])
    return max(donel, key=lambda m: m.section.area)


def _action(it):
    b = it.bodies[0]
    if it.kind == 'subassembly' or len(it.bodies) > 1:
        return 'mount_subassembly'
    return {'hex_nut': 'fit_nuts', 'washer': 'place_washers',
            'hex_bolt': 'insert_bolts', 'socket_screw': 'insert_bolts',
            'oring': 'place_seal', 'retaining_ring': 'snap_ring'}.get(
                b.model.family, 'weld' if b.model.kind == 'weld_bead'
                else 'form_in_place' if b.model.in_place else 'insert')


def _instances_of(b):
    return None if b.idx is None else [i + 1 for i in b.idx]


def plan_sequence(models, mates=()):
    """Takma sırası, adım verisi ve patlatma ötelemeleri.

    Döner ``{'ok', 'base', 'steps', 'explode', ...}``. Sıra kurulamazsa
    ``ok = False``, ``code = 'not_assemblable'`` ve engellenen parçaların adı
    döner; yarım sıra yayımlanmaz. ``steps[].moves``: parçanın ötelemesi
    ``from_mm`` -> ``to_mm`` ([x, y, z]; patlatılmış konumdan yerine).
    ``radial_from_mm`` > 0 (yandan takılan somun/pul): her yerleşim ÖNCE kendi
    açısında bu kadar dışarıdan halkasına iner, SONRA eksenel yol izlenir.
    Süre ve kamera arayüzün işidir."""
    taban_m = _base_model(models)
    govde = _bodies(models)
    ait = {b.key: b for b in govde}
    grup = {b.key: b.key for b in govde}

    def kok(k):
        while grup[k] != k:
            k = grup[k]
        return k
    for b in govde:
        _relax_seal(b, models)
        yer = _flex(b, models)
        if b.model.is_seal and yer is not None and \
                yer[0] is not taban_m:
            grup[kok(b.key)] = kok((yer[0].id, None))
            b.rides_with_owner = True
        for j in b.model.joins + b.model.welded_to:
            hedef = next(q.key for q in govde if q.model.id == j)
            grup[kok(b.key)] = kok(hedef)
    blok = _Blocks()
    while True:
        kume = {}
        for b in govde:
            kume.setdefault(kok(b.key), []).append(b)
        ogeler, taban = [], None
        for uyeler in kume.values():
            it = Item(uyeler, 'part' if len(uyeler) == 1 else 'subassembly')
            if len(uyeler) > 1:
                hata = _inner(it, taban_m, blok)
                if hata:
                    return hata
            ogeler.append(it)
            if any(b.model is taban_m for b in uyeler):
                taban = it
        sokum, kalan = _disassemble(ogeler, taban, blok)
        # Cıvata yükünü yayan tek parça halka kaynaklı gövdenin iki çıkıntısı
        # arasında kalabilir (önünde flanş, arkasında nozul kabuğu): kaynaktan
        # ÖNCE geçirilir. Kaynaklı kümeye katılır, yeri kümenin iç sırasında
        # aranır; orada da çıkmıyorsa montaj reddedilir. Öteki parçalar
        # (ör. içeri taşan ağzın kestiği astar) için ret geçerli kalır.
        tutsak = [i.bodies[0] for i in kalan
                  if i is not taban and len(i.bodies) == 1
                  and i.bodies[0].model.family is None
                  and i.bodies[0].model.record.get('role') == 'fastener']
        if not (tutsak and len(tutsak) == len(kalan)
                and len(taban.bodies) > 1):
            break
        for b in tutsak:
            grup[kok(b.key)] = kok(taban.bodies[0].key)
    if kalan:
        return _refusal([b.model.id for i in kalan for b in i.bodies])
    lo = min(b.x_range[0] for b in govde)
    hi = max(b.x_range[1] for b in govde)
    ofset = {}
    x0, x1 = _explode(taban, sokum, EXPLODE_GAP_FRACTION * (hi - lo), ofset,
                      max(b.r_max for b in govde))
    kilit = _lock_formed(govde, ofset)
    adimlar = []
    _steps(taban, sokum, (0.0, 0.0, 0.0), False, mates, [], adimlar)
    return {
        'ok': True, 'base': taban_m.id, 'axis': '+X',
        'rule': 'disassembly planning: fasteners first, then the smallest '
                'outer radius; the assembly order is the reverse',
        'steps': adimlar,
        'explode': {
            'gap_fraction': EXPLODE_GAP_FRACTION,
            'x_range_mm': [x0, x1],
            'simultaneous_safe': all(b.radial is None and not getattr(
                b, 'radial_mm', 0.0) for b in govde),
            'offsets': [{'part': k[0], 'name': ait[k].model.name,
                         'instances': _instances_of(ait[k]),
                         'offset_mm': list(ofset[k]),
                         'radial_mm': getattr(ait[k], 'radial_mm', 0.0),
                         'locked_by': kilit.get(k)}
                        for k in ofset]}}


def _refusal(kimlikler):
    return {'ok': False, 'code': 'not_assemblable',
            'blocked_parts': sorted(set(kimlikler)), 'steps': [],
            'explode': None,
            'reason': 'no part or subassembly of these can be drawn out '
                      'along the motor axis without hitting another part'}


def _inner(it, taban_m, blok):
    """Alt montajın iç sırası (kaynaklı gövde, oluklu parça + conta)."""
    dolu = [b for b in it.bodies if b.section is not None
            and not b.model.is_seal and b.model.family is None
            and not b.model.in_place] or it.bodies[:1]
    ana = next((b for b in dolu if b.model is taban_m), None) or \
        max(dolu, key=lambda b: b.section.area if b.section is not None
            else 0.0)
    tekil = [Item([b]) for b in it.bodies]
    ic_taban = next(i for i in tekil if i.bodies[0] is ana)
    ic, kalan = _disassemble(tekil, ic_taban, blok)
    if kalan:
        return _refusal([b.model.id for i in kalan for b in i.bodies])
    it.sub = (ic_taban, ic)
    return None


def _steps(base, sokum, dis, tezgah, mates, takili, out):
    """Adımları yazar. ``dis``: bu grubun taban parçasının ötelemesi (alt
    montaj tezgâhta, yani patlatılmış yerinde kurulur; sonra tek parça gibi
    yerine gider)."""
    def yaz(it, yon, eylem, basla):
        yeni = {b.model.id for b in it.bodies}
        eski = {b.model.id for b in takili} - yeni
        kayit = {'step': len(out) + 1, 'action': eylem,
                 # Takılmaz, bu adımda oluşur: öncesinde gösterilmez.
                 'appears': yon == 0,
                 'insert_direction': None if not yon else
                 'radial_in' if yon == RADIAL_OUT else
                 'lateral_in' if yon in LATERAL else
                 ('-x' if yon > 0 else '+x'),
                 'at_bench': tezgah,
                 'mates_made': [m['id'] for m in mates
                                if (m['a'] in yeni and m['b'] in eski)
                                or (m['b'] in yeni and m['a'] in eski)],
                 'moves': [{'part': b.model.id, 'name': b.model.name,
                            'instances': _instances_of(b),
                            'from_mm': list(basla), 'to_mm': list(dis),
                            'radial_from_mm': it.radial_mm}
                           for b in it.bodies]}
        if eylem in ('fit_nuts', 'insert_bolts'):
            f = it.bodies[0]
            r = f.model.record
            tork = (r.get('dims') or {}).get(
                'tightening_torque_nm', r.get('tightening_torque_nm'))
            tork = tork.get('value') if isinstance(tork, dict) else tork
            kayit['fastening'] = {
                'count': len(f.idx),
                'cross_pattern': tightening_order(len(f.idx)),
                'torque_nm': tork,
                'input_required': None if tork is not None
                else 'tightening_torque_nm'}
        out.append(kayit)
        takili.extend(b for b in it.bodies if b not in takili)

    if base.sub:
        _steps(*base.sub, dis, tezgah, mates, takili, out)
    else:
        yaz(base, None, 'start_subassembly' if tezgah else 'place_base', dis)
    for it, yon in reversed(sokum):
        if it.sub:       # tezgâhta yalnız kendi parçaları birbirine değer
            _steps(*it.sub, _topla(dis, it.offset), True, mates, [], out)
        yaz(it, yon, _action(it), _topla(dis, it.offset))
