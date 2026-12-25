"""Montaj eşleşmeleri: oturma yüzleri, geçme, tolerans zinciri, delik hizası.

ÖH V308 PARÇA-MONTAJ (22 Ara 2026). Girdi ``assembly_model.build_models``
çıktısıdır; OCC yok. Eşleşme parça konumunu DEĞİŞTİRMEZ: konum kayıttan
gelir, burası konumun tutarlı olup olmadığını ölçer.

Eşleşme türleri:

* ``axial_face``   eksene dik iki yüz (boşluk X yönünde);
* ``radial_fit``   iç içe iki silindir (boşluk yarıçapta);
* ``conical_face`` eğik ortak yüz;
* ``seat``         cıvata başı / pul / somunun oturma yüzü;
* ``thread``       cıvata gövdesi ⟷ somun (aynı anma çapı);
* ``gland``        conta ⟷ oluk (sıkıştırma ``assembly_interference``te).

Kaynaklar
---------
* Genel toleranslar: ISO 2768-1:1989 Tablo 1 (doğrusal ölçüler, sınıf f, m).
  Yerel kopya yok; sayılar iki ikincil tabloyla teyitli (22 Ara 2026).
* Geçme: ISO 286-1:1988 Tablo 1 (IT8, IT7) ve Tablo 2 (mil temel sapması f).
  IS 919 (Part 1):1993 baskısının 11. ve 12. sayfalarından görüntüyle okundu.
* Serbest cıvata konum toleransı T = H − F: ASME Y14.5 "floating fastener"
  bağıntısı. Yerel kopya yok, kaynak doğrulanmadı; bağıntının kendisi
  geometriktir (iki delik de T kadar kayarsa cıvata yine geçer).
"""

import math

from hrma.export.assembly_model import contact_tolerance_mm
from hrma.export.motor_assembly import MATING_TAG_PREFIX
from hrma.utils.input_guard import finite_number

#: ISO 2768-1 Tablo 1: (üst sınır [mm] dahil, f, m) ± sapma [mm]. İlk satır
#: 0,5 mm'den başlar; 0,5'in altı ve 4000'in üstü tabloda yoktur.
ISO_2768_1_LINEAR = (
    (3.0, 0.05, 0.1), (6.0, 0.05, 0.1), (30.0, 0.1, 0.2), (120.0, 0.15, 0.3),
    (400.0, 0.2, 0.5), (1000.0, 0.3, 0.8), (2000.0, 0.5, 1.2),
    (4000.0, None, 2.0))
ISO_2768_1_MIN_MM = 0.5
GENERAL_TOLERANCE_CLASS = 'm'

#: ISO 286-1 Tablo 1-2: (üst sınır [mm] dahil, IT7, IT8, mil f için es) [µm].
ISO_286_1_ROWS = (
    (3, 10, 14, -6), (6, 12, 18, -10), (10, 15, 22, -13), (18, 18, 27, -16),
    (30, 21, 33, -20), (50, 25, 39, -25), (80, 30, 46, -30),
    (120, 35, 54, -36), (180, 40, 63, -43), (250, 46, 72, -50),
    (315, 52, 81, -56), (400, 57, 89, -62), (500, 63, 97, -68),
    (630, 70, 110, -76), (800, 80, 125, -80), (1000, 90, 140, -86),
    (1250, 105, 165, -98), (1600, 125, 195, -110), (2000, 150, 230, -120),
    (2500, 175, 280, -130), (3150, 210, 330, -145))

#: Beyanlı YERLEŞİM kuralları (kalınlık değil; yük hesabına girmez).
ASSEMBLY_RULES = {
    'GENERAL_TOLERANCE_RULE': {
        'class': 'layout',
        'text': 'assumed: undimensioned lengths carry the general tolerance '
                'ISO 2768-1 class m; a part record may state its own '
                'tolerance instead',
        'citation': 'ISO 2768-1:1989 Table 1',
        'confidence': 'secondary_copies_only'},
    'SLIP_FIT_RULE': {
        'class': 'layout',
        'text': 'assumed: machined parts that slide together are toleranced '
                'H8/f7 (hole basis, close running fit); the nominal '
                'diameters stay as published',
        'citation': 'ISO 286-1:1988 Tables 1 and 2 (IS 919-1:1993 p. 11-12)',
        'confidence': 'primary_table_read'},
}
#: Geçmesi talaşlı imalatla verilmeyen sınıflar: dökülür ya da yapıştırılır.
BONDED_CLASSES = ('propellant', 'thermal')

#: Yön karşılaştırmasında birim normalin en büyük sapması.
_PARALLEL_TOL = 1e-9


# ---------------------------------------------------------------------------
# Tolerans tabloları
# ---------------------------------------------------------------------------
def general_tolerance_mm(length_mm, sinif=GENERAL_TOLERANCE_CLASS):
    """ISO 2768-1 ± sapması [mm]; tablo dışındaysa ``None`` (uydurulmaz)."""
    L = abs(float(length_mm))
    if L < ISO_2768_1_MIN_MM:
        return None
    k = {'f': 1, 'm': 2}[sinif]
    for satir in ISO_2768_1_LINEAR:
        if L <= satir[0]:
            return satir[k]
    return None


def slip_fit(diameter_mm):
    """H8/f7 çap boşluğu [mm]: ``(en az, en çok)``; tablo dışıysa ``None``."""
    d = float(diameter_mm)
    if d <= 0.0:
        return None
    for ust, it7, it8, es in ISO_286_1_ROWS:
        if d <= ust:
            return -es / 1000.0, (-es + it7 + it8) / 1000.0
    return None


# ---------------------------------------------------------------------------
# Yüz eşleme
# ---------------------------------------------------------------------------
def _faces(m, sinir, pay):
    """Kesit kenarları: ``(p, birim yön, dış normal, boy, etiketler)``;
    ``sinir`` kutusunun ``pay`` kadar yakınındakiler."""
    yon = m.edge_orientation
    ax, ar, bx, br = sinir
    out = []
    for e in m.edges:
        if (max(e.p[0], e.q[0]) < ax - pay or min(e.p[0], e.q[0]) > bx + pay
                or max(e.p[1], e.q[1]) < ar - pay
                or min(e.p[1], e.q[1]) > br + pay):
            continue
        dx, dr = e.q[0] - e.p[0], e.q[1] - e.p[1]
        L = math.hypot(dx, dr)
        if L == 0.0:
            continue
        ux, ur = dx / L, dr / L
        out.append((e.p, (ux, ur), (yon * ur, -yon * ux), L, e.tags))
    return out


def _facing(fa, fb):
    """Karşı karşıya iki kenar: ``(boşluk, örtüşme boyu, örtüşme uçları)``;
    paralel değilse ya da izdüşümleri örtüşmüyorsa ``None``. Boşluk A'nın dış
    normali boyuncadır (eksi = iç içe)."""
    pa, ua, na, La, _t = fa
    pb, ub, nb, Lb, _t = fb
    if abs(ua[0] * ub[1] - ua[1] * ub[0]) > _PARALLEL_TOL or \
            na[0] * nb[0] + na[1] * nb[1] > 0.0:
        return None
    vx, vr = pb[0] - pa[0], pb[1] - pa[1]
    bosluk = vx * na[0] + vr * na[1]
    t0 = vx * ua[0] + vr * ua[1]
    t1 = t0 + Lb * (ub[0] * ua[0] + ub[1] * ua[1])
    lo, hi = max(0.0, min(t0, t1)), min(La, max(t0, t1))
    if hi <= lo:
        return None
    return bosluk, hi - lo, ((pa[0] + lo * ua[0], pa[1] + lo * ua[1]),
                             (pa[0] + hi * ua[0], pa[1] + hi * ua[1]))


def _facing_candidates(yuzler, pay):
    """``aday(x)``: ``_facing(x, y)``nin ``None`` dönmeyebileceği ve
    boşluğu ``pay`` içinde kalabilecek ``yuzler`` sıraları (artan). Yalnız
    eler, hüküm ``_facing``indir; sonuç tam taramayla aynıdır (iki kanallı
    cidarda tam tarama 21 milyon çağrıydı)."""
    import numpy as np
    if not yuzler:
        return lambda x: ()
    p, u, n = (np.array([y[i] for y in yuzler], float) for i in range(3))
    L = np.array([y[3] for y in yuzler], float)
    eps = 1e-9

    def aday(x):
        (px, pr), (ux, ur), (nx, nr), La, _t = x
        ok = (np.abs(ux * u[:, 1] - ur * u[:, 0]) <= _PARALLEL_TOL + 1e-13) \
            & (nx * n[:, 0] + nr * n[:, 1] <= eps)
        vx, vr = p[:, 0] - px, p[:, 1] - pr
        t0 = vx * ux + vr * ur
        t1 = t0 + L * (u[:, 0] * ux + u[:, 1] * ur)
        ok &= np.minimum(La, np.maximum(t0, t1)) \
            - np.maximum(0.0, np.minimum(t0, t1)) > -eps
        if math.isfinite(pay):
            ok &= np.abs(vx * nx + vr * nr) <= pay + eps
        return np.nonzero(ok)[0]
    return aday


def _kind(n):
    if abs(n[1]) <= _PARALLEL_TOL:
        return 'axial_face'
    if abs(n[0]) <= _PARALLEL_TOL:
        return 'radial_fit'
    return 'conical_face'


def _pair_mates(a, b, tol):
    """İki dönel parçanın yüz temasları (tür başına tek kayıt)."""
    ea, eb = MATING_TAG_PREFIX + a.id, MATING_TAG_PREFIX + b.id
    alt_a, alt_b = MATING_TAG_PREFIX + a.name, MATING_TAG_PREFIX + b.name
    etiket_a = any(eb in e.tags or alt_b in e.tags for e in a.edges)
    etiket_b = any(ea in e.tags or alt_a in e.tags for e in b.edges)
    etiketli = etiket_a or etiket_b
    if a.section.distance(b.section) > tol and not etiketli:
        return [], None
    pay = tol if not etiketli else math.inf
    temas, uzak = {}, None
    fb = _faces(b, a.section.bounds, pay)
    adaylar = _facing_candidates(fb, pay)
    for x in _faces(a, b.section.bounds, pay):
        for iy in adaylar(x):
            y = fb[iy]
            k = _facing(x, y)
            if k is None or k[1] <= tol:
                continue
            bosluk, _L, uclar = k
            tur = _kind(x[2])
            if abs(bosluk) <= tol:
                yer = (uclar[0][0] if tur == 'axial_face' else
                       uclar[0][1] if tur == 'radial_fit' else None)
                anahtar = (tur, None if yer is None else round(yer / tol),
                           x[2] if tur != 'conical_face' else None)
                kayit = temas.setdefault(anahtar, {
                    'kind': tur, 'gap': bosluk, 'pts': [], 'normal': x[2],
                    'at': yer})
                kayit['pts'].extend(uclar)
                if abs(bosluk) > abs(kayit['gap']):
                    kayit['gap'] = bosluk
            elif bosluk > tol and (
                    (eb in x[4] or alt_b in x[4])
                    or (ea in y[4] or alt_a in y[4])):
                if uzak is None or bosluk < uzak['gap']:
                    uzak = {'kind': tur, 'gap': bosluk, 'pts': list(uclar),
                            'normal': x[2],
                            'at': (uclar[0][0] if tur == 'axial_face' else
                                   uclar[0][1])}
    sonuc = list(temas.values())
    if not sonuc and etiketli and uzak is not None:
        sonuc = [uzak]          # etiketli ama tasarlanmış boşluklu
    sorun = None
    if etiketli and not sonuc:
        sorun = {'code': 'tag_without_face', 'a': a.id, 'b': b.id,
                 'message': 'a MATING tag names the other part but no facing '
                            'surface exists'}
    elif etiketli and not (etiket_a and etiket_b):
        sorun = {'code': 'tag_one_sided', 'a': a.id, 'b': b.id,
                 'message': 'only one of the two parts carries the MATING '
                            'tag'}
    elif sonuc and not etiketli:
        sorun = {'code': 'contact_without_tag', 'a': a.id, 'b': b.id,
                 'message': 'the parts touch but carry no MATING tag'}
    return sonuc, sorun


def _fit(a, b, kayit):
    """Radyal geçme: talaşlı iki parçada H8/f7, dökülen/yapıştırılanda yok."""
    if a.cls in BONDED_CLASSES or b.cls in BONDED_CLASSES:
        return {'class': None,
                'reason': 'cast or bonded interface: the clearance is the '
                          'bond line, not a machined fit',
                'input_required': 'bond_line_thickness_mm'}
    if kayit['gap'] > contact_tolerance_mm():
        return {'class': None,
                'reason': 'designed radial clearance; the nominal gap '
                          'governs',
                'min_diametral_clearance_mm': None,
                'max_diametral_clearance_mm': None}
    c = slip_fit(2.0 * kayit['at'])
    if c is None:
        return {'class': None, 'reason': 'diameter outside ISO 286-1 Table '
                                         '1 (3150 mm)',
                'input_required': 'fit_clearance_mm'}
    return {'class': 'H8/f7', 'source': {'kind': 'assumed',
                                         'rule': 'SLIP_FIT_RULE'},
            'min_diametral_clearance_mm': c[0],
            'max_diametral_clearance_mm': c[1]}


# ---------------------------------------------------------------------------
# Bağlantı elemanı eşleşmeleri
# ---------------------------------------------------------------------------
def _coaxial(i, j, tol):
    (ya, za), (yb, zb) = i.yz, j.yz
    return math.hypot(ya - yb, za - zb) <= tol


def _seat_faces(inst):
    """Yerleşimin eksene dik uç yüzleri: ``(x, normal yönü, r_iç, r_dış)``."""
    out = []
    for s in inst.stack:
        out.append((s.x0, -1, s.r_in, s.r_out))
        out.append((s.x1, 1, s.r_in, s.r_out))
    return out


def _placement_groups(f):
    """Aynı yüze oturan yerleşimlerin ilk örnekleri (yüz başına bir)."""
    ilk = {}
    for i in f.instances:
        ilk.setdefault((round(i.x_ref, 6), i.direction), i)
    return list(ilk.values())


def _fastener_plate(f, p, tol):
    """Bağlantı elemanının dönel parçaya oturduğu yüzler."""
    yon = p.edge_orientation
    out = []
    for i in _placement_groups(f):
        R = i.ring_r
        for x, n, ri, ro in _seat_faces(i):
            for e in p.edges:
                dx, dr = e.q[0] - e.p[0], e.q[1] - e.p[1]
                if dr == 0.0 or abs(dx) > _PARALLEL_TOL * abs(dr):
                    continue
                normal = 1 if yon * dr > 0.0 else -1
                if normal == n or abs(e.p[0] - x) > tol:
                    continue
                lo = max(R + ri, min(e.p[1], e.q[1]))
                hi = min(R + ro, max(e.p[1], e.q[1]))
                if hi - lo > tol:
                    out.append({'kind': 'seat', 'gap': (e.p[0] - x) * n,
                                'at': x, 'normal': (float(n), 0.0),
                                'pts': [(x, R - ro), (x, R + ro)]})
                    break
    return out


def _fastener_fastener(f, g, tol):
    """Eş eksenli iki bağlantı elemanı: oturma yüzü ya da diş."""
    out = []
    for i in _placement_groups(f):
        for j in g.instances:
            if not _coaxial(i, j, tol):
                continue
            m = _coaxial_mate(i, j, tol,
                              'hex_nut' in (f.family, g.family))
            if m is not None:
                out.append(m)
    return out


def _coaxial_mate(i, j, tol, somunlu):
    for x, n, ri, ro in _seat_faces(i):
        for y, k, si, so in _seat_faces(j):
            if n != k and abs(x - y) <= tol and \
                    min(ro, so) - max(ri, si) > tol:
                return {'kind': 'seat', 'gap': (y - x) * n, 'at': x,
                        'normal': (float(n), 0.0),
                        'pts': [(x, i.ring_r - ro), (x, i.ring_r + ro)]}
    for s in i.stack:
        for t in j.stack:
            ic, dis = (s, t) if s.r_out <= t.r_in + tol else (t, s)
            if somunlu and ic.r_in == 0.0 and \
                    abs(ic.r_out - dis.r_in) <= tol and \
                    min(s.x1, t.x1) - max(s.x0, t.x0) > tol:
                x = max(s.x0, t.x0)
                return {'kind': 'thread', 'gap': 0.0, 'at': x,
                        'normal': (0.0, 1.0),
                        'pts': [(x, i.ring_r),
                                (min(s.x1, t.x1), i.ring_r)]}
    return None


def _bore_fits(f, p, tol):
    """Deliğine geçen boru (ağız): delik çapı − dış çap."""
    for i in f.instances if f.placed is not None else ():
        for h in p.holes:
            if not h.axial or _uzaklik(h.yz, i.yz) > tol:
                continue
            for s in i.stack:
                if min(s.x1, h.x1) - max(s.x0, h.x0) > tol and \
                        abs(h.d / 2.0 - s.r_out) <= h.d / 20.0:
                    return [{'kind': 'bore_fit', 'gap': h.d / 2.0 - s.r_out,
                             'at': h.x0, 'normal': (0.0, 1.0),
                             'pts': [(h.x0, h.ring_r), (h.x1, h.ring_r)]}]
    return []


def _radial_mates(a, b, tol):
    """Radyal gövde ⟷ deliği (``bore_fit``) ya da aynı eksendeki gövde."""
    if a.radial is None:
        a, b = b, a
    q = a.radial
    if b.radial is not None:
        w = b.radial
        if abs(q.x0 - w.x0) <= tol and _same_angle(q.angle_deg, w.angle_deg) \
                and q.local.distance(w.local) <= tol:
            return [{'kind': 'coaxial_contact', 'gap': 0.0, 'at': q.x0,
                     'normal': (0.0, 0.0), 'pts': [(q.x0, w.local.bounds[0])]}]
        return []
    for h in b.holes:
        if h.radial and abs(h.x_ref - q.x0) <= tol and \
                _same_angle(h.angle_deg, q.angle_deg):
            return [{'kind': 'bore_fit', 'gap': h.d / 2.0 - q.r,
                     'at': q.x0, 'normal': (0.0, 0.0),
                     'pts': [(q.x0, h.ring_r)]}]
    return []


def _same_angle(a, b):
    return abs((a - b + 180.0) % 360.0 - 180.0) <= 1e-6


def _seal_mate(c, p, tol):
    """Conta ⟷ metal: teğet ya da sıkıştırılmış temas."""
    if c.section.distance(p.section) > tol:
        return None
    oluk = any(g['rect'].buffer(tol).intersects(c.section)
               for g in p.grooves)
    x = c.section.centroid.x
    r = c.section.centroid.y
    return {'kind': 'gland', 'gap': 0.0, 'at': x, 'normal': (0.0, 0.0),
            'pts': [(x, r)], 'groove_owner': oluk}


# ---------------------------------------------------------------------------
# Toplu eşleme
# ---------------------------------------------------------------------------
def find_mates(models):
    """Bütün eşleşmeler ve parça başına konum kısıtları.

    Döner ``{'mates', 'tag_issues', 'location', 'rules'}``. ``location``
    parçanın eksenel dayanaklarını ve radyal merkezlemesini söyler: eksenel
    dayanağı olmayan parça ``free`` yazılır, gizlenmez."""
    tol = contact_tolerance_mm()
    liste = list(models.values())
    ham, sorunlar = [], []
    for k, a in enumerate(liste):
        for b in liste[k + 1:]:
            if a.radial is not None or b.radial is not None:
                bulunan = _radial_mates(a, b, tol)
            elif a.instances and b.instances:
                bulunan = _fastener_fastener(a, b, tol)
            elif a.instances or b.instances:
                f, p = (a, b) if a.instances else (b, a)
                bulunan = _fastener_plate(f, p, tol) + _bore_fits(f, p, tol)
            elif a.is_seal or b.is_seal:
                c, p = (a, b) if a.is_seal else (b, a)
                bulunan = [_seal_mate(c, p, tol)]
            else:
                bulunan, sorun = _pair_mates(a, b, tol)
                if sorun:
                    sorunlar.append(sorun)
            for m in bulunan:
                if m is not None:
                    ham.append((a, b, m))
    mates = []
    for a, b, m in ham:
        xs = [p[0] for p in m['pts']]
        rs = [p[1] for p in m['pts']]
        kayit = {'id': f'M{len(mates) + 1:02d}', 'a': a.id, 'b': b.id,
                 'kind': m['kind'],
                 'x_mm': [min(xs), max(xs)], 'r_mm': [min(rs), max(rs)],
                 'gap_nominal_mm': m['gap'],
                 'in_contact': abs(m['gap']) <= tol}
        if m['kind'] == 'radial_fit':
            kayit['fit'] = _fit(a, b, m)
            kayit['outer_part'] = b.id if m['normal'][1] > 0.0 else a.id
        if m['kind'] == 'gland':
            kayit['groove_in_other_part'] = m['groove_owner']
        kayit['_normal_x'] = m['normal'][0]
        mates.append(kayit)
    konum = _locations(models, mates)
    for m in mates:
        m.pop('_normal_x')
    return {'mates': mates, 'tag_issues': sorunlar, 'location': konum,
            'rules': ASSEMBLY_RULES}


def _locations(models, mates):
    konum = {k: {'axial_stop_plus_x': [], 'axial_stop_minus_x': [],
                 'centred_by': []} for k in models}
    for m in models.values():       # kaynak: konum ve merkezleme tam
        for h in m.welded_to + m.joins:
            for x, y in ((m.id, h), (h, m.id)):
                for alan in ('axial_stop_plus_x', 'axial_stop_minus_x',
                             'centred_by'):
                    konum[x][alan].append(y)
    for m in mates:
        if not m['in_contact']:
            continue
        a, b, nx = m['a'], m['b'], m['_normal_x']
        if m['kind'] in ('axial_face', 'seat', 'conical_face') and nx:
            on, arka = ('axial_stop_plus_x', 'axial_stop_minus_x')
            # ``seat`` normali bağlantı elemanınındır; a dönel parçaysa çevir.
            if m['kind'] == 'seat' and not models[a].instances:
                nx = -nx
            konum[a][on if nx > 0 else arka].append(b)
            konum[b][arka if nx > 0 else on].append(a)
        if m['kind'] in ('radial_fit', 'conical_face'):
            konum[a]['centred_by'].append(b)
            konum[b]['centred_by'].append(a)
        if m['kind'] == 'coaxial_contact' or (
                m['kind'] == 'gland' and m['groove_in_other_part']):
            # Oluk halkayı iki yandan tutar (karşı yüz ayrı eşleşmedir);
            # dişli yuva da içindeki gövdeyi iki yönde tutar.
            c, p = (a, b) if models[a].is_seal or (
                models[a].radial is not None
                and not models[a].welded_to) else (b, a)
            for alan in ('axial_stop_plus_x', 'axial_stop_minus_x',
                         'centred_by'):
                konum[c][alan].append(p)
    for v in konum.values():
        n = bool(v['axial_stop_plus_x']) + bool(v['axial_stop_minus_x'])
        v['axial'] = ('fixed', 'one_sided', 'free')[2 - n]
    return konum


# ---------------------------------------------------------------------------
# Tolerans zinciri
# ---------------------------------------------------------------------------
def _own_tolerance(m):
    """Kaydın kendi eksenel toleransı (varsa): ``tolerances.axial_mm``."""
    t = (m.record.get('tolerances') or {}).get('axial_mm')
    t = finite_number(t) if isinstance(t, (int, float)) else None
    return t if t is not None and t >= 0 else None


def _member(m, x_in, x_out):
    L = abs(x_out - x_in)
    kendi = _own_tolerance(m)
    if kendi is not None:
        return {'part': m.id, 'from_x_mm': x_in, 'to_x_mm': x_out,
                'length_mm': L, 'tolerance_mm': kendi,
                'source': {'kind': 'user', 'field': 'tolerances.axial_mm'}}
    return {'part': m.id, 'from_x_mm': x_in, 'to_x_mm': x_out,
            'length_mm': L, 'tolerance_mm': general_tolerance_mm(L),
            'source': {'kind': 'assumed', 'rule': 'GENERAL_TOLERANCE_RULE'}}


def _chain(uyeler):
    """Uzunluğu sıfırdan büyük üyelerin en kötü durum ve RSS toplamı."""
    uye = [u for u in uyeler if u['length_mm'] > contact_tolerance_mm()]
    t = [u['tolerance_mm'] for u in uye]
    if any(v is None for v in t):
        return uye, None, None
    return uye, sum(t), math.sqrt(sum(v * v for v in t))


def _axial_faces(m):
    """Dönel parçanın eksene dik yüzleri: ``(x, normal yönü)``."""
    yon = m.edge_orientation
    out = {}
    for e in m.edges:
        dx, dr = e.q[0] - e.p[0], e.q[1] - e.p[1]
        if dr != 0.0 and abs(dx) <= _PARALLEL_TOL * abs(dr):
            n = 1 if yon * dr > 0.0 else -1
            out[(round(e.p[0], 6), n)] = (e.p[0], n)
    return list(out.values())


def tolerance_chains(models, mates):
    """Eksenel ölçü zincirleri.

    * ``closed_loops``: temas grafiğinin bağımsız çevrimleri. Bütün yüzler
      aynı anda değemez; en kötü durum toplamı, bırakılması gereken en küçük
      tasarım boşluğudur.
    * ``flush_ends``: aynı düzlemde bitmesi beklenen ama birbirine oturmayan
      yüzler; toplam, çıkıntının sınırıdır.
    """
    tol = contact_tolerance_mm()
    komsu = {k: [] for k in models}
    eksenel = [m for m in mates if m['kind'] == 'axial_face']
    for m in eksenel:
        komsu[m['a']].append((m['b'], m))
        komsu[m['b']].append((m['a'], m))
    ust, sira, agac = {}, [], set()
    for kok in models:
        if kok in ust or not komsu[kok]:
            continue
        ust[kok] = None
        kuyruk = [kok]
        while kuyruk:
            p = kuyruk.pop(0)
            sira.append(p)
            for q, m in komsu[p]:
                if q not in ust:
                    ust[q] = (p, m)
                    agac.add(m['id'])
                    kuyruk.append(q)

    def _face_x(m, pid):
        # Boşluklu eşleşmede iki parçanın yüzü ayrı x'tedir.
        x = m['x_mm'][0]
        return x if pid == m['a'] else x + m['_g']
    for m in eksenel:
        yon = 0.0
        if not m['in_contact']:
            fa = min(_axial_faces(models[m['a']]),
                     key=lambda f: abs(f[0] - m['x_mm'][0]))
            yon = fa[1]
        m['_g'] = m['gap_nominal_mm'] * yon

    def _yol(p):
        out = [p]
        while ust.get(p):
            p = ust[p][0]
            out.append(p)
        return out

    def _zincir(a, xa, b, xb):
        """a'nın xa yüzünden b'nin xb yüzüne ağaç yolu; yoksa ``None``."""
        ya, yb = _yol(a), _yol(b)
        if ya[-1] != yb[-1]:
            return None
        ortak = next(p for p in ya if p in yb)
        ileri = ya[:ya.index(ortak) + 1]
        geri = yb[:yb.index(ortak)][::-1]
        yol = ileri + geri
        uyeler, x = [], xa
        for p, q in zip(yol, yol[1:]):
            m = ust[p][1] if ust.get(p) and ust[p][0] == q else ust[q][1]
            xo = _face_x(m, p)
            uyeler.append(_member(models[p], x, xo))
            x = _face_x(m, q)
        uyeler.append(_member(models[yol[-1]], x, xb))
        return uyeler

    cevrim, uclar = [], []
    for m in eksenel:
        if m['id'] in agac:
            continue
        uyeler, wc, rss = _chain(_zincir(m['a'], _face_x(m, m['a']), m['b'],
                                         _face_x(m, m['b'])))
        cevrim.append({
            'closing_mate': m['id'], 'members': uyeler,
            'nominal_gap_mm': m['gap_nominal_mm'], 'worst_case_mm': wc,
            'rss_mm': rss,
            'faces_all_touch_nominally': m['in_contact'],
            'required_design_gap_mm': wc if m['in_contact'] else None,
            'ok': (None if wc is None else m['gap_nominal_mm'] >= wc)})
    degen = {frozenset((m['a'], m['b'])) for m in mates}
    kimlik = [k for k in models if k in ust]
    for i, a in enumerate(kimlik):
        for b in kimlik[i + 1:]:
            if frozenset((a, b)) in degen:
                continue
            for xa, na in _axial_faces(models[a]):
                for xb, nb in _axial_faces(models[b]):
                    if abs(xa - xb) > tol:
                        continue
                    z = _zincir(a, xa, b, xb)
                    if z is None:
                        continue
                    uyeler, wc, rss = _chain(z)
                    if uyeler:
                        uclar.append({'a': a, 'b': b, 'x_mm': xa,
                                      'facing': na != nb, 'members': uyeler,
                                      'worst_case_mm': wc, 'rss_mm': rss})
    for m in eksenel:
        m.pop('_g', None)
    return {'closed_loops': cevrim, 'flush_ends': uclar}


# ---------------------------------------------------------------------------
# Delik hizası
# ---------------------------------------------------------------------------
def _hole_at(m, x0, x1, tol):
    return [h for h in m.holes if h.axial and h.x0 - tol <= x0
            and h.x1 + tol >= x1]


def _uzaklik(p, q):
    return math.hypot(p[0] - q[0], p[1] - q[1])


def hole_alignment(models):
    """Cıvata ⟷ delik ve delik ⟷ delik hizası.

    ``fasteners``: her bağlantı elemanının gövdesi, geçtiği her dönel parçada
    deliğe düşüyor mu; en büyük kaçıklık, kalan radyal boşluk ve serbest
    cıvata konum toleransı T = H − F. ``patterns``: birbirine değen iki
    parçanın ortak düzlemini geçen delik düzenleri (halka, adet, faz)."""
    tol = contact_tolerance_mm()
    satir, duzen = [], []
    donel = [m for m in models.values() if m.section is not None
             and not m.envelope]
    for f in models.values():
        if f.family not in ('hex_bolt', 'socket_screw'):
            continue
        for p in donel:
            kotu, en_e, bosluk, H, delinen = None, 0.0, math.inf, None, False
            for i in f.instances:
                s = i.stack[1]
                R = i.ring_r
                k = p.section.intersection(_kutu(s.x0, s.x1, R - s.r_out,
                                                 R + s.r_out))
                if k.area <= tol * tol:
                    continue
                delinen = True
                a, _r, b, _q = k.bounds
                adaylar = _hole_at(p, a, b, tol)
                if not adaylar:
                    kotu = 'no_hole'
                    break
                h = min(adaylar, key=lambda q: _uzaklik(q.yz, i.yz))
                e = _uzaklik(h.yz, i.yz)
                en_e, H = max(en_e, e), h.d
                bosluk = min(bosluk, h.d / 2.0 - s.r_out - e)
            if not delinen:
                continue
            F = 2.0 * f.instances[0].stack[1].r_out
            if kotu is None and bosluk < -tol:
                kotu = 'undersized' if H < F - tol else 'misaligned'
            satir.append({
                'fastener': f.id, 'part': p.id, 'count': f.count,
                'status': kotu or 'ok', 'max_offset_mm': en_e,
                'radial_clearance_mm': (None if kotu == 'no_hole'
                                        else bosluk),
                'position_tolerance_zone_mm': (None if H is None else H - F),
                'basis': 'floating fastener T = H - F (ASME Y14.5; source '
                         'not verified, geometric identity)'})
    for i, a in enumerate(donel):
        for b in donel[i + 1:]:
            if a.section.distance(b.section) > tol:
                continue
            k = _pattern_pair(a, b, tol)
            if k is not None:
                duzen.append(dict({'a': a.id, 'b': b.id}, **k))
    yigin = _thread_engagement(models, tol)
    return {'fasteners': satir, 'patterns': duzen, 'threads': yigin,
            'ok': all(s['status'] == 'ok' for s in satir + duzen + yigin)}


def _thread_engagement(models, tol):
    """Cıvata ucu KENDİ somununun dışına çıkıyor mu? Eksi çıkıntı = diş tam
    kavramıyor (cıvata kısa).

    Kendi somunu: aynı eksende, baş altının önündeki en yakın somun. Ön ve
    arka flanşın delik çemberi eşitse iki birleşimin elemanları aynı eksene
    düşer; öteki flanşın somunu bu cıvatanın değildir ve başka cıvatanın
    daha yakın somunu sayılmaz."""
    cift = []
    for f in models.values():
        if f.family not in ('hex_bolt', 'socket_screw'):
            continue
        for i in _placement_groups(f):
            s, en = i.stack[1], None
            for g in models.values():
                if g.family != 'hex_nut':
                    continue
                for j in g.instances:
                    if not _coaxial(i, j, tol):
                        continue
                    t = j.stack[0]
                    sikma = (t.x0 - s.x0) if i.direction > 0 else \
                        (s.x1 - t.x1)
                    if sikma >= -tol and (en is None or sikma < en[0]):
                        en = (sikma, g.id, t)
            if en is not None:
                cift.append((f.id, i, s, en))
    sahip = {}
    for _f, _i, _s, (sikma, g, t) in cift:
        k = (g, round(t.x0, 6))
        sahip[k] = min(sahip.get(k, math.inf), sikma)
    out = []
    for f, i, s, (sikma, g, t) in cift:
        if sikma > sahip[g, round(t.x0, 6)] + tol:
            continue
        cikinti = (s.x1 - t.x1) if i.direction > 0 else (t.x0 - s.x0)
        out.append({'fastener': f, 'nut': g, 'grip_length_mm': sikma,
                    'protrusion_mm': cikinti,
                    'status': 'ok' if cikinti >= -tol else 'bolt_too_short'})
    return out


def _pattern_pair(a, b, tol):
    """Ortak eksenel düzlemi iki yandan geçen delik düzenleri."""
    for x, n in _axial_faces(a):
        for y, k in _axial_faces(b):
            if n == k or abs(x - y) > tol:
                continue
            # Yalnız aynı devrenin delikleri: cıvata dairesi orifisle
            # karşılaştırılmaz.
            ortak = {h.circuit for h in a.holes} & {h.circuit
                                                    for h in b.holes}
            ha = [h for h in a.holes if h.axial and h.circuit in ortak
                  and (h.x1 if n > 0 else h.x0) == _yakin(x, h, n, tol)]
            hb = [h for h in b.holes if h.axial and h.circuit in ortak
                  and (h.x0 if n > 0 else h.x1) == _yakin(y, h, -n, tol)]
            if not ha or not hb:
                continue
            ra, rb = {round(h.ring_r, 6) for h in ha}, \
                {round(h.ring_r, 6) for h in hb}
            # Halkası öbür parçanın dışında kalan delik karşılaştırılmaz.
            en_e = max(min(_uzaklik(h.yz, g.yz) for g in hb) for h in ha)
            durum = 'ok'
            if min(abs(p - q) for p in ra for q in rb) > tol:
                durum = 'ring_mismatch'
            elif len(ha) != len(hb):
                durum = 'count_mismatch'
            elif en_e > tol:
                durum = 'phase_mismatch'
            return {'x_mm': x, 'count_a': len(ha), 'count_b': len(hb),
                    'ring_r_a_mm': sorted(ra), 'ring_r_b_mm': sorted(rb),
                    'max_offset_mm': en_e, 'status': durum}
    return None


def _yakin(x, h, n, tol):
    u = h.x1 if n > 0 else h.x0
    return u if abs(u - x) <= tol else None


def _kutu(x0, x1, r0, r1):
    from shapely.geometry import box
    return box(x0, max(0.0, r0), x1, max(0.0, r1))
