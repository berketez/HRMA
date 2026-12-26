"""Çokgen yazılmış yay ve eğrileri gerçek kenara çevirir (tam montaj CAD'i).

3.1.0 (G5, 24 Ara 2026). Parça modülleri eğri kesitleri nokta dizisi olarak
yayımlar (hesap ve denetim için yeterlidir). STEP'te her kiriş ayrı bir koni
şeridi oluyordu: hibritte 272, katıda 241 şerit. Burada kaydın KESİTİ
değişmeden kenar türü geri kazanılır:

* **yay** (``arc``): noktalar tek çember üzerindeyse (en büyük sapma
  ``CIRCLE_TOL_MM``); 180°'yi geçen yay ikiye bölünür. O-ring kesiti, boğaz
  halkasının boğaz yayı.
* **eğri** (``bspline_interp``): noktalar çember değilse (elips koşutu, nozul
  konturu); eğri bütün noktalardan geçer.

Eğri parçası: ardışık köşelerde dönüş aynı yönde ve ``MAX_TURN_DEG``den
küçükse. Tek bir köşe ya da ``MIN_VERTICES``ten kısa dizi doğru kalır.

Kaydın ``volume_mm3`` alanı kenarların kendi hacmidir (yayda kapalı form,
Pappus + Green). Çokgenle fark kiriş okudur; ölçüleri değiştirmez. OCC
gerekmez.
"""

import copy
import math

__all__ = ['curved_record', 'revolved_volume_mm3', 'with_true_curves']

#: Bundan küçük dönüşlü ardışık köşeler eğrinin örnekleridir. O-ring yarım
#: dairesi 12 kirişle (15°) yazılır; en keskin imalat köşesi 25° (boyun
#: konisi, NASA SP-125 s. 363).
MAX_TURN_DEG = 16.0
#: Eğri sayılacak dizinin en az iç köşe sayısı.
MIN_VERTICES = 4
#: Noktaların çemberden en büyük sapması [mm]: montaj toleransının (0,001)
#: onda biri.
CIRCLE_TOL_MM = 1e-4
#: Eğrinin içinde ayrı yay sayılacak parçanın en az noktası ve dizideki payı
#: (sık örneklenmiş elipsin kısa bir parçası çembere benzer).
ARC_POINTS_MIN, ARC_SHARE_MIN = 6, 0.25
#: Eğri noktaları arasında en büyük kiriş dönüşü [derece].
DENSE_TURN_DEG = 2.0
#: Aynı doğrudan sapma [mm]; kesit yuvarlamasının üstü, ölçü değil.
COLLINEAR_TOL_MM = 1e-6
#: Köşesiz kesitte (O-ring) düz kenarın yay kirişine en az oranı.
LONG_EDGE_RATIO = 1.5
#: Eğri dizisinin ucundaki düz kenarın komşu kirişe en az oranı.
END_EDGE_RATIO = 4.0
#: Doğrultusu bundan az değişen ardışık kiriş aynı doğrudur [derece].
STRAIGHT_DEG = 0.02
#: Bundan çok sapan köşe, dönüşü ``STRAIGHT_DEG`` altında da olsa eğrinin
#: örneğidir [mm] (0,15 mm kirişle yazılmış nozul konturu).
SAG_MIN_MM = 5e-6
#: Yayın çember sayılacağı en büyük yarıçap / kiriş boyu; üstünde doğrudur.
MAX_RADIUS_RATIO = 1e4


def _turn(a, b, c):
    u, v = (b[0] - a[0], b[1] - a[1]), (c[0] - b[0], c[1] - b[1])
    return math.degrees(math.atan2(u[0] * v[1] - u[1] * v[0],
                                   u[0] * v[0] + u[1] * v[1]))


def _circle(p):
    """Üç noktadan geçen çember ``(x, r, R)``; doğrusalsa ``None``."""
    (ax, ay), (bx, by), (cx, cy) = p[0], p[len(p) // 2], p[-1]
    d = 2.0 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-14:
        return None
    a2, b2, c2 = ax * ax + ay * ay, bx * bx + by * by, cx * cx + cy * cy
    ux = (a2 * (by - cy) + b2 * (cy - ay) + c2 * (ay - by)) / d
    uy = (a2 * (cx - bx) + b2 * (ax - cx) + c2 * (bx - ax)) / d
    return ux, uy, math.hypot(ax - ux, ay - uy)


def _arcs(p, c):
    """Çember üzerindeki noktalardan en çok 90°'lik üç noktalı yaylar.

    OCC, düz kenarı eksene dik conta kesitinde 60° ve 45°'lik yayla geçersiz
    dönel katı kuruyor (A5, 23 Ara 2026); 90° ve 180° kuruluyor. Yaylar bu
    yüzden 90°'ye bölünür, artan parça sonda kalır."""
    x, y, R = c
    a = [math.atan2(q[1] - y, q[0] - x) for q in (p[0], p[1], p[-1])]
    yon = 1.0 if (a[1] - a[0]) % (2 * math.pi) < math.pi else -1.0
    top = (yon * (a[2] - a[0])) % (2 * math.pi)
    n = max(1, int(math.ceil(top / (math.pi / 2.0) - 1e-6)))

    def nokta(t):
        return [x + R * math.cos(a[0] + yon * t),
                y + R * math.sin(a[0] + yon * t)]
    uc = [list(p[0])] + [nokta(top * i / n) for i in range(1, n)] \
        + [list(p[-1])]
    return [{'type': 'arc', 'points': [uc[i], nokta(top * (i + 0.5) / n),
                                       uc[i + 1]]} for i in range(n)]


def _on_circle(run):
    """Noktalar tek çember üzerindeyse çember; değilse ``None``."""
    c = _circle(run)
    boy = math.dist(run[0], run[-1]) or 1.0
    if c is None or c[2] >= MAX_RADIUS_RATIO * boy or any(
            abs(math.hypot(q[0] - c[0], q[1] - c[1]) - c[2]) > CIRCLE_TOL_MM
            for q in run):
        return None
    return c


def _tangent(q, c, sonraki):
    """Çemberin ``q``daki teğeti, ``sonraki`` noktaya doğru."""
    v = (-(q[1] - c[1]), q[0] - c[0])
    ileri = v[0] * (sonraki[0] - q[0]) + v[1] * (sonraki[1] - q[1])
    return [v[0], v[1]] if ileri >= 0.0 else [-v[0], -v[1]]


def _segments(run, etiket):
    """Bir eğri dizisinin kenarları: çember parçaları yay, ötekiler eğri.

    Boğaz halkasında yakınsak kontur boğaz yayına teğet bağlanır; yay
    kendi kenarıdır, eğri ucuna yayın teğeti verilir."""
    c = _on_circle(run)
    if c is not None:
        return [(q, etiket) for q in _arcs(run, c)]
    n, en = len(run), None
    az = max(ARC_POINTS_MIN, int(math.ceil(ARC_SHARE_MIN * n)))
    for a in range(n - az + 1):
        for b in range(n, a + az - 1, -1):
            if en is not None and b - a <= en[1] - en[0]:
                break
            c = _on_circle(run[a:b])
            if c is not None:
                en = (a, b, c)
                break
    if en is None:
        return [(_dense({'type': 'bspline_interp',
                         'points': [list(q) for q in run]}), etiket)]
    a, b, c = en
    out = []
    if a:
        out.append({'type': 'bspline_interp' if a > 1 else 'line',
                    'points': [list(q) for q in run[:a + 1]]})
        if a > 1:
            out[-1]['end_tangent'] = _tangent(run[a], c, run[a + 1])
    out += _arcs(run[a:b], c)
    if b < n:
        out.append({'type': 'bspline_interp' if n - b > 1 else 'line',
                    'points': [list(q) for q in run[b - 1:]]})
        if n - b > 1:
            t = _tangent(run[b - 1], c, run[b - 2])
            out[-1]['start_tangent'] = [-t[0], -t[1]]
    return [(_dense(q), etiket) for q in out]


def _dense(seg):
    """Seyrek örneklenmiş eğriye kendi üstünden ara nokta: plan hacmi ve
    kesiti eğriyi kirişleriyle okur (5–10° dönüşlü kirişte 1e-3 fark).
    Nokta yerleri yöne göre simetriktir: komşu yüz aynı eğriyi alır."""
    if seg['type'] != 'bspline_interp':
        return seg
    p = seg['points']
    don = max(abs(_turn(a, b, c)) for a, b, c in zip(p, p[1:], p[2:]))
    m = int(math.ceil(don / DENSE_TURN_DEG))
    if m <= 1:
        return seg
    import numpy as np
    from hrma.export.assembly_model import spline_curve
    t, egri = spline_curve(seg)
    u = np.concatenate([np.linspace(a, b, m + 1)[:-1]
                        for a, b in zip(t, t[1:])] + [t[-1:]])
    q = [[float(x), float(r)] for x, r in egri(u)]
    for k, v in enumerate(p):           # verilen noktalar aynen kalır
        q[k * m] = list(v)
    return dict(seg, points=q)


def _vertices(part):
    """Dönel çokgen kaydın köşeleri ve kenar etiketleri; değilse ``None``."""
    geo = part.get('geometry') or {}
    prof = geo.get('profile_rz_mm')
    if geo.get('kind') != 'revolve' or not prof or len(prof) < 6 or \
            geo.get('ports') or part.get('drawn') is False:
        return None
    p = [tuple(map(float, q)) for q in prof]
    if p[0] == p[-1]:
        p = p[:-1]
    et = [tuple(t) for t in (geo.get('edge_tags') or [()] * len(p))]
    return (p, et) if len(et) == len(p) else None


def _merge_collinear(p, et):
    """Aynı doğru üzerindeki (sapma ≤ ``COLLINEAR_TOL_MM``), aynı etiketli
    ardışık kenarlar tek kenardır: biçim değişmez."""
    n = len(p)
    tut = []
    for i in range(n):
        a, b, c = p[i - 1], p[i], p[(i + 1) % n]
        L = math.dist(a, c)
        sap = abs((c[0] - a[0]) * (a[1] - b[1])
                  - (a[0] - b[0]) * (c[1] - a[1])) / L if L > 0 else 1.0
        ileri = (b[0] - a[0]) * (c[0] - b[0]) + (b[1] - a[1]) * (
            c[1] - b[1]) > 0.0
        if not (ileri and sap <= COLLINEAR_TOL_MM and et[i - 1] == et[i]):
            tut.append(i)
    if len(tut) < 3:
        return p, et
    q = [p[i] for i in tut]
    # Üst üste silinen köşeler birikmesin: silinen her köşe yeni kenarında mı?
    for k, i in enumerate(tut):
        j = tut[(k + 1) % len(tut)]
        a, b = p[i], p[j]
        L = math.dist(a, b)
        m = (i + 1) % n
        while m != j:
            if abs((b[0] - a[0]) * (a[1] - p[m][1]) - (a[0] - p[m][0])
                   * (b[1] - a[1])) > COLLINEAR_TOL_MM * L:
                return p, et
            m = (m + 1) % n
    return q, [et[i] for i in tut]


def _runs(p, et, breaks=()):
    """Eğri dizileri: ``[(ilk köşe, kenar sayısı), ...]`` (dairesel sıra).
    ``breaks``: dizinin bitmesi gereken köşeler (``_shared_breaks``)."""
    n = len(p)
    don = [_turn(p[i - 1], p[i], p[(i + 1) % n]) for i in range(n)]
    boy = [math.dist(p[i], p[(i + 1) % n]) for i in range(n)]

    def yumusak(i):
        # Sık örneklenmiş eğride dönüş çok küçüktür; doğru ile eğriyi köşenin
        # kirişten sapması ayırır.
        egri = abs(don[i]) > STRAIGHT_DEG or math.radians(abs(don[i])) \
            * boy[i - 1] * boy[i] / (boy[i - 1] + boy[i]) > SAG_MIN_MM
        return egri and abs(don[i]) < MAX_TURN_DEG and et[i - 1] == et[i] \
            and _key(p[i]) not in breaks
    if all(yumusak(i) for i in range(n)):
        # Köşesiz kapalı kesit (O-ring): düz kenarlar en uzun ikisidir.
        ort = sorted(boy)[n // 2]
        duz = [i for i in range(n) if boy[i] > LONG_EDGE_RATIO * ort]
        if not duz:
            # Tam daire: iki yarıya bölünür.
            return [(0, n // 2), (n // 2, n - n // 2)]
        return [((i + 1) % n, (duz[(k + 1) % len(duz)] - i - 1) % n or
                 n - 1) for k, i in enumerate(duz)]
    bas = next(i for i in range(n) if not yumusak(i))
    out, k = [], 0
    while k < n:
        i = (bas + k) % n
        m = 1
        while k + m < n:
            j = (i + m) % n
            if not yumusak(j) or don[j] * don[(i + 1) % n] <= 0.0:
                break
            m += 1
        # Eğriye teğet bağlanan uzun düz kenar eğrinin örneği değildir.
        while m > 2 and boy[i] > END_EDGE_RATIO * boy[(i + 1) % n]:
            i, m, k = (i + 1) % n, m - 1, k + 1
        while m > 2 and boy[(i + m - 1) % n] > \
                END_EDGE_RATIO * boy[(i + m - 2) % n]:
            m -= 1
        if m - 1 >= MIN_VERTICES:
            out.append((i, m))
        k += m if m - 1 >= MIN_VERTICES else 1
    return out


def _key(q):
    return (round(q[0], 6), round(q[1], 6))


def _shared_breaks(parts):
    """``{kimlik: bitiş köşeleri}``: iki parçanın eğri dizisi yalnız bir
    bölümde ortaksa ikisi de ortak bölümün uçlarında bölünür; ortak bölüm iki
    parçada aynı eğridir (nozul gövdesinin dış yüzü ile onu tutan halka)."""
    diz, cokgen = {}, set()
    for q in parts:
        v = _vertices(q)
        if v is not None:
            p, et = v
            cokgen.add(q['id'])
            diz[q['id']] = [[_key(p[(i + k) % len(p)]) for k in range(m + 1)]
                            for i, m in _runs(p, et)]
        else:
            diz[q['id']] = [[_key(x) for x in s['points']] for s in (
                q.get('geometry') or {}).get('segments') or ()
                if s.get('type') == 'bspline_interp']
    out = {i: set() for i in cokgen}
    for a in cokgen:
        for b in diz:
            if a == b:
                continue
            for ra in diz[a]:
                for rb in diz[b]:
                    kume = set(rb)
                    yer = [i for i, k in enumerate(ra) if k in kume]
                    if len(yer) <= MIN_VERTICES or \
                            yer[-1] - yer[0] != len(yer) - 1:
                        continue
                    # Ortak bölümden sonraki kiriş de doğru kalır: komşu o
                    # kirişin ortasında bitiyor olabilir, eğri yazılsaydı
                    # iki yüz kiriş oku kadar iç içe girerdi.
                    out[a] |= {ra[i] for i in (yer[0] - 1, yer[0], yer[-1],
                                               yer[-1] + 1)
                               if 0 < i < len(ra) - 1}
    return out


def _curve_points(part, breaks=()):
    """``(bütün köşeler, eğri dizileri)`` komşu denetimi için."""
    geo = part.get('geometry') or {}
    v = _vertices(part)
    if v is not None:
        p, et = v
        return {_key(q) for q in p}, {
            frozenset(_key(p[(i + k) % len(p)]) for k in range(m + 1)): None
            for i, m in _runs(p, et, breaks)}
    if geo.get('kind') == 'revolve' and geo.get('profile_rz_mm') \
            and part.get('drawn') is not False:
        # Az köşeli ya da delikli çokgen eğriye çevrilmez, ama yüzü yine
        # komşudur: ortak noktaları burada görünmezse öteki parça eğri
        # yazılır ve iki yüz kiriş oku kadar iç içe girer.
        return {_key(q) for q in geo['profile_rz_mm']}, {}
    diz = {frozenset(_key(q) for q in s['points']): s
           for s in geo.get('segments') or ()
           if s.get('type') == 'bspline_interp'}
    return {q for d in diz for q in d}, diz


def _same_curve(run, seg):
    """Komşunun eğri kenarı, bu dizinin yönünde (uç teğetleriyle)."""
    out = {'type': 'bspline_interp', 'points': [list(q) for q in run]}
    ters = _key(seg['points'][0]) != _key(run[0])
    for bu, o in (('start_tangent', 'end_tangent'),
                  ('end_tangent', 'start_tangent')):
        v = seg.get(o if ters else bu)
        if v is not None:
            out[bu] = [-v[0], -v[1]] if ters else list(v)
    return out


def curved_record(part, neighbours=(), breaks=()):
    """Eğri kenarları gerçek kenara çevrilmiş kayıt; değişecek bir şey yoksa
    kaydın kendisi.

    ``breaks``: ``_shared_breaks``. ``neighbours``: ``_curve_points`` çıktıları. Komşuyla ORTAK noktaları olan
    dizi ancak komşuda aynı dizi varsa eğri yazılır: birinde eğri, ötekinde
    kiriş kalan iki yüz birbirinin içine girerdi."""
    v = _vertices(part)
    if v is None:
        return _smooth_segments(part)
    p, et = v
    kosu, hazir = {}, {}
    for i, m in _runs(p, et, breaks):
        run = [p[(i + k) % len(p)] for k in range(m + 1)]
        ic = {_key(q) for q in run[1:-1]}
        tum = frozenset(_key(q) for q in run)
        if all(len(ic & nok) < 2 or tum in diz for nok, diz in neighbours):
            kosu[i] = m
            for _nok, diz in neighbours:
                if diz.get(tum) is not None:
                    hazir[i] = _same_curve(run, diz[tum])
    if not kosu:
        q, e = _merge_collinear(p, et)
        if len(q) == len(p):
            return part
        yeni = copy.deepcopy(part)
        yeni['geometry'].update(profile_rz_mm=[list(x) for x in q])
        if 'edge_tags' in yeni['geometry']:
            yeni['geometry']['edge_tags'] = [list(t) for t in e]
        if 'face_tags' in yeni:
            yeni['face_tags'] = _face_tags(e)
        return yeni
    out, i0 = [], min(kosu)
    k, n = 0, len(p)
    while k < n:
        i = (i0 + k) % n
        m = kosu.get(i, 1)
        run = [p[(i + q) % n] for q in range(m + 1)]
        if i in hazir:
            out.append((hazir[i], et[i]))
        elif i in kosu:
            out += _segments(run, et[i])
        else:
            out.append(({'type': 'line', 'points': [list(q) for q in run]},
                        et[i]))
        k += m
    out = _join_lines(out)
    segs = [s for s, _t in out]
    yeni = copy.deepcopy(part)
    from hrma.export.motor_assembly import section_polygon
    yeni['geometry'].update(
        kind='revolve_curve', segments=segs,
        edge_tags=[list(t) for _s, t in out],
        profile_rz_mm=[list(q) for q in section_polygon(segs)[0]])
    if 'face_tags' in yeni:
        yeni['face_tags'] = _face_tags([t for _s, t in out])
    yeni['volume_basis'] = 'section_polygon'
    yeni['volume_mm3'] = part['volume_mm3'] + (
        revolved_volume_mm3(segs) - _polygon_volume(p))
    return yeni


def _smooth_segments(part):
    """Kenarları zaten yazılmış kayıtta (``revolve_curve``) eğriyi kirişleriyle
    izleyen ardışık ``line`` dizisi tek eğri olur (soğutucu manifoldunun
    cekete oturan yüzü: 39 kenarın 37'si böyleydi)."""
    geo = part.get('geometry') or {}
    segs = geo.get('segments')
    if geo.get('kind') != 'revolve_curve' or not segs:
        return part
    et = [tuple(t) for t in (geo.get('edge_tags') or [()] * len(segs))]
    if len(et) != len(segs):
        return part
    out, i, n = [], 0, len(segs)
    while i < n:
        j = i
        while j < n and segs[j]['type'] == 'line' and et[j] == et[i]:
            j += 1
        p = [list(segs[i]['points'][0])] + [
            list(q['points'][-1]) for q in segs[i:j]]
        a = 0
        while a < j - i:                # p[a] ... : en uzun yumuşak dizi
            m = a + 1
            while m < j - i and _is_sample(p[m - 1], p[m], p[m + 1]):
                m += 1
            if m - a - 1 >= MIN_VERTICES:
                out.append((_dense({'type': 'bspline_interp',
                                    'points': p[a:m + 1]}), et[i]))
            else:
                out += [(q, et[i]) for q in segs[i + a:i + m]]
            a = m
        if j == i:
            out.append((segs[i], et[i]))
            j = i + 1
        i = j
    if len(out) == n:
        return part
    from hrma.export.motor_assembly import section_polygon
    yeni = copy.deepcopy(part)
    s = [q for q, _t in out]
    yeni['geometry'].update(
        segments=s, edge_tags=[list(t) for _q, t in out],
        profile_rz_mm=[list(q) for q in section_polygon(s)[0]])
    if 'face_tags' in yeni:
        yeni['face_tags'] = _face_tags([t for _q, t in out])
    yeni['volume_mm3'] = part['volume_mm3'] + (
        revolved_volume_mm3(s) - revolved_volume_mm3(segs))
    return yeni


def _is_sample(a, b, c):
    """``b`` köşesi bir eğrinin örneği mi (doğru değil, köşe de değil)?"""
    don = abs(_turn(a, b, c))
    u, v = math.dist(a, b), math.dist(b, c)
    return don < MAX_TURN_DEG and (
        don > STRAIGHT_DEG or math.radians(don) * u * v / (u + v)
        > SAG_MIN_MM)


def _join_lines(out):
    """Ardışık, aynı doğru üzerindeki ``line`` kenarlarını birleştirir."""
    r = []
    for s, t in out:
        if r and s['type'] == 'line' == r[-1][0]['type'] and r[-1][1] == t:
            a, b = r[-1][0]['points'][0], r[-1][0]['points'][1]
            c = s['points'][1]
            L = math.dist(a, c)
            if L > 0 and (b[0] - a[0]) * (c[0] - b[0]) + (b[1] - a[1]) * (
                    c[1] - b[1]) > 0 and abs(
                    (c[0] - a[0]) * (a[1] - b[1]) - (a[0] - b[0])
                    * (c[1] - a[1])) <= COLLINEAR_TOL_MM * L:
                r[-1] = ({'type': 'line', 'points': [a, c]}, t)
                continue
        r.append((s, t))
    return r


def _face_tags(etiketler):
    out = {}
    for i, ts in enumerate(etiketler):
        for t in ts:
            out.setdefault(t, []).append(i)
    return out


def with_true_curves(plan):
    """Plandaki bütün dönel kayıtlar (plan değişmez, yenisi döner)."""
    ucl = _shared_breaks(plan['parts'])
    nok = {p['id']: _curve_points(p, ucl.get(p['id'], ()))
           for p in plan['parts']}
    return dict(plan, parts=[curved_record(
        p, [v for i, v in nok.items() if i != p['id']], ucl.get(
            p['id'], ())) for p in plan['parts']])


# ---------------------------------------------------------------------------
# Hacim: V = |π ∮ r² dx|
# ---------------------------------------------------------------------------
def _polygon_volume(p):
    return abs(math.pi / 3.0 * sum(
        (b[0] - a[0]) * (a[1] ** 2 + a[1] * b[1] + b[1] ** 2)
        for a, b in zip(p, p[1:] + p[:1])))


def _arc_term(q):
    """Yay boyunca ``∫ r² dx`` (kapalı form)."""
    x, y, R = _circle(q)
    a = [math.atan2(s[1] - y, s[0] - x) for s in q]
    top = (a[2] - a[0]) % (2 * math.pi)
    if (a[1] - a[0]) % (2 * math.pi) > top:
        top -= 2 * math.pi

    def F(t):       # ∫ (y + R sin t)² (−R sin t) dt
        s, c = math.sin(t), math.cos(t)
        return -R * (-y * y * c + 2 * y * R * (t / 2 - s * c / 2)
                     + R * R * (c ** 3 / 3 - c))
    return F(a[0] + top) - F(a[0])


def revolved_volume_mm3(segments):
    """Kenar zincirinin X ekseni etrafında süpürdüğü hacim. Doğru ve yay tam;
    eğri, montaj modelinin örnekleriyle (``assembly_model._spline_points``)."""
    from hrma.export.assembly_model import _spline_points
    t = 0.0
    for s in segments:
        q = [tuple(v) for v in s['points']]
        if s['type'] == 'arc':
            t += _arc_term(q)
            continue
        if s['type'] == 'bspline_interp':
            q = _spline_points(dict(s, points=q))
        t += sum((b[0] - a[0]) * (a[1] ** 2 + a[1] * b[1] + b[1] ** 2) / 3.0
                 for a, b in zip(q, q[1:]))
    return abs(math.pi * t)
