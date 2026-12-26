# -*- coding: utf-8 -*-
"""``hrma-mesh3d/1``: blok, arayüz, yama; metrikler, eşleyici, denetim.

Sözleşme ``native/cfd/SOZLESME_3B.md``. Ağ düz bir sözlüktür; bu modül onu
kurar (:func:`assemble`), arayüzleri düğümlerden bulur (:func:`find_interfaces`)
ve dört değişmezi denetler (:func:`validate`). Bozuk girdi sessizce
düzeltilmez: :class:`MeshError` adlı ``code`` taşır.

Metrikler
---------
* Yüz vektörü ``S = ½ (köşegen₁ × köşegen₂)``. Çift doğrusal yüzün tam alan
  vektörüdür (∬ r_u × r_v du dv, dört köşenin cebirsel özdeşliği); yalnız o
  yüzün dört düğümünü okur, iki komşu hücre için aynı sayıdır. Altı yüzün
  toplamı cebirsel olarak sıfırdır.
* Hücre hacmi üç doğrusal eşlemenin tam hacmidir (altı düğüm farkının üçlü
  çarpımları; J. K. Dukowicz, J. Comput. Phys. 74 (1988) 493 biçimi — makale
  metni okunmadı, KAYNAK DOĞRULANMADI). Formül kaynağa değil sınamaya dayanır:
  ``tests/cfd3d/test_mesh3d.py`` onu 2×2×2 Gauss karesiyle (Jakobiyen her
  yönde en çok 2. derece, yani kare tam) karşılaştırır.
"""

from __future__ import annotations

import math

import numpy as np

SCHEMA = 'hrma-mesh3d/1'
FACES = ('i-', 'i+', 'j-', 'j+', 'k-', 'k+')
#: Yama türü → zorunlu parametreler (çözücü okur; ağ aşamasında boş olabilir).
PATCH_KINDS = {
    'inlet_total': ('p0', 'T0'), 'outlet_pressure': ('p',),
    'farfield': ('p', 'T', 'u'), 'slip_wall': (), 'noslip_adiabatic': (),
    'noslip_isothermal': ('T_wall',), 'symmetry': (),
}
#: İsteğe bağlı parametreler: serbest jette çıkış yüzünde geri akış olursa
#: çözücü emilen gazın sıcaklığını ister (yoksa adlı ret verir).
PATCH_OPTIONAL = {'outlet_pressure': ('T',)}
#: Sözleşme değişmezleri 2 ve 3.
NODE_TOL = 1e-12
CLOSURE_TOL = 1e-14
#: Metrik denetimi bu kadar hücrelik dilimlerle yapılır (tepe bellek sınırı).
CHUNK_CELLS = 400_000


class MeshError(ValueError):
    """Adlı ağ reddi: ``code`` makine okur, ileti insana."""

    def __init__(self, code, message):
        super().__init__(f'{code}: {message}')
        self.code = code


# ---------------------------------------------------------------- yüz/blok


def split_face(face):
    """'j+' → (1, +1)."""
    if face not in FACES:
        raise MeshError('bad_face_name', f'yüz {face!r}; geçerli: {FACES}')
    return 'ijk'.index(face[0]), (1 if face[1] == '+' else -1)


def face_axes(face):
    """Yüz düzlemindeki iki yön, artan harf sırasıyla (sözleşme R sırası)."""
    a, _ = split_face(face)
    return tuple(d for d in range(3) if d != a)


def cells(block):
    s = block['nodes'].shape
    return s[0] - 1, s[1] - 1, s[2] - 1


def face_shape(block, face):
    n = cells(block)
    a, b = face_axes(face)
    return n[a], n[b]


def face_nodes(block, face):
    """Yüz düğümleri (n1+1, n2+1, 3), görünüm; yön sırası artan harf."""
    a, side = split_face(face)
    ix = [slice(None)] * 3
    ix[a] = -1 if side > 0 else 0
    return block['nodes'][tuple(ix)]


def make_block(name, nodes):
    nodes = np.ascontiguousarray(nodes, dtype=np.float64)
    return {'name': str(name), 'nodes': nodes}


def bounding_length(blocks):
    lo = np.min([b['nodes'].min(axis=(0, 1, 2)) for b in blocks], axis=0)
    hi = np.max([b['nodes'].max(axis=(0, 1, 2)) for b in blocks], axis=0)
    return float(np.linalg.norm(hi - lo))


def rotate_x(p, deg):
    """x ekseni çevresinde dönme (…, 3); 90°'nin katları tam (takas)."""
    p = np.asarray(p)
    q, r = divmod(float(deg), 90.0)
    x, y, z = p[..., 0], p[..., 1], p[..., 2]
    if r == 0.0:
        y, z = ((y, z), (-z, y), (-y, -z), (z, -y))[int(q) % 4]
    else:
        c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
        y, z = c * y - s * z, s * y + c * z
    return np.stack([x, y, z], axis=-1)


# ----------------------------------------------------------------- metrikler


def _diag_cross(a, b, c, d):
    """½ (c − a) × (d − b); a, b, c, d yüzün dört köşesi (dolaşım sırasıyla).

    Normal, a→b→c→d dolaşımının sağ el yönündedir."""
    p = c - a
    q = d - b
    out = np.empty(p.shape)
    out[..., 0] = 0.5 * (p[..., 1] * q[..., 2] - p[..., 2] * q[..., 1])
    out[..., 1] = 0.5 * (p[..., 2] * q[..., 0] - p[..., 0] * q[..., 2])
    out[..., 2] = 0.5 * (p[..., 0] * q[..., 1] - p[..., 1] * q[..., 0])
    return out


def face_vectors(X):
    """Düğümler (ni+1, nj+1, nk+1, 3) → (S_i, S_j, S_k), +i/+j/+k yönlü."""
    si = _diag_cross(X[:, :-1, :-1], X[:, 1:, :-1], X[:, 1:, 1:], X[:, :-1, 1:])
    sj = _diag_cross(X[:-1, :, :-1], X[:-1, :, 1:], X[1:, :, 1:], X[1:, :, :-1])
    sk = _diag_cross(X[:-1, :-1, :], X[1:, :-1, :], X[1:, 1:, :], X[:-1, 1:, :])
    return si, sj, sk


def _det(a, b, c):
    return (a[..., 0] * (b[..., 1] * c[..., 2] - b[..., 2] * c[..., 1])
            - a[..., 1] * (b[..., 0] * c[..., 2] - b[..., 2] * c[..., 0])
            + a[..., 2] * (b[..., 0] * c[..., 1] - b[..., 1] * c[..., 0]))


def cell_volumes(X):
    """Üç doğrusal hücrenin tam hacmi (ni, nj, nk); sağ elli blokta pozitif."""
    def c(a, b, g):
        return X[a:X.shape[0] - 1 + a, b:X.shape[1] - 1 + b,
                 g:X.shape[2] - 1 + g]
    x0, x7 = c(0, 0, 0), c(1, 1, 1)
    d71, d72, d74 = x7 - c(1, 0, 0), x7 - c(0, 1, 0), x7 - c(0, 0, 1)
    d60, d50, d30 = c(0, 1, 1) - x0, c(1, 0, 1) - x0, c(1, 1, 0) - x0
    v = _det(d71 + d60, d72, d30)
    v += _det(d60, d72 + d50, d74)
    v += _det(d71, d50, d74 + d30)
    v /= 12.0
    return v


def slabs(block, chunk=CHUNK_CELLS):
    """(i0, i1) dilimleri; metrikler dilim dilim hesaplanır (bellek sınırı)."""
    ni, nj, nk = cells(block)
    step = max(1, int(chunk // max(1, nj * nk)))
    for i0 in range(0, ni, step):
        yield i0, min(ni, i0 + step)


def mesh_volume(mesh):
    """Toplam hacim [m³]."""
    return float(math.fsum(
        float(cell_volumes(b['nodes'][i0:i1 + 1]).sum())
        for b in mesh['blocks'] for i0, i1 in slabs(b)))


def cell_count(mesh):
    return int(sum(np.prod(cells(b)) for b in mesh['blocks']))


# ----------------------------------------------------------------- eşleyici

# Yüz köşelerinin yerel sırası: (0,0) (1,0) (0,1) (1,1).
_CORNERS = np.array([[0, 0], [1, 0], [0, 1], [1, 1]])


def _dihedral():
    """Sekiz yerleşim: (takas, s1, s2, köşe eşlemesi a köşesi → b köşesi)."""
    out = []
    for swap in (0, 1):
        for s1 in (1, -1):
            for s2 in (1, -1):
                # b birinci yönü a'nın (takassa ikinci) yönüdür.
                perm = []
                for p, q in _CORNERS:
                    p1 = p if s1 > 0 else 1 - p
                    q1 = q if s2 > 0 else 1 - q
                    b1, b2 = (q1, p1) if swap else (p1, q1)
                    perm.append(int(b1 + 2 * b2))
                out.append((swap, s1, s2, np.array(perm)))
    return out


_DIHEDRAL = _dihedral()


def _rectangles(first, second):
    """Hücre kümesi (p, q) → ayrık dikdörtgenler [[p0, p1], [q0, q1]]."""
    p0, q0 = int(first.min()), int(second.min())
    mask = np.zeros((int(first.max()) - p0 + 1, int(second.max()) - q0 + 1),
                    dtype=bool)
    mask[first - p0, second - q0] = True
    out = []
    while mask.any():
        a = int(np.argmax(mask.any(axis=1)))
        row = mask[a]
        b = int(np.argmax(row))
        run = row[b:]
        e = b + (len(run) if run.all() else int(np.argmin(run)))
        full = mask[a:, b:e].all(axis=1)
        d = a + (len(full) if full.all() else int(np.argmin(full)))
        mask[a:d, b:e] = False
        out.append([[a + p0, d + p0], [b + q0, e + q0]])
    return out


def _face_table(blocks, use=None):
    """Bütün (ya da ``use`` maskeli) sınır yüz hücreleri: kimlik ve köşeler."""
    ident, corner = [], []
    for ib, b in enumerate(blocks):
        for jf, f in enumerate(FACES):
            n1, n2 = face_shape(b, f)
            p, q = np.meshgrid(np.arange(n1), np.arange(n2), indexing='ij')
            keep = (np.ones((n1, n2), bool) if use is None else use[ib, jf])
            if not keep.any():
                continue
            p, q = p[keep], q[keep]
            X = face_nodes(b, f)
            corner.append(np.stack([X[p + u, q + v] for u, v in _CORNERS], 1))
            ident.append(np.stack([np.full(p.shape, ib), np.full(p.shape, jf),
                                   p, q], 1))
    if not ident:
        return np.empty((0, 4), int), np.empty((0, 4, 3))
    return np.concatenate(ident), np.concatenate(corner)


def _pairs_to_interfaces(blocks, ident, ca, cb, ia, ib, tol, rotation_deg):
    """Eşleşen yüz hücresi çiftleri → arayüz kayıtları (bitişik dikdörtgen)."""
    A, B = ca[ia], cb[ib]
    which = np.full(len(ia), -1)
    for g, (_, _, _, perm) in enumerate(_DIHEDRAL):
        d = np.abs(A - B[:, perm]).max(axis=(1, 2))
        which = np.where((which < 0) & (d <= tol), g, which)
    if (which < 0).any():
        m = int(np.argmax(which < 0))
        fa, fb = ident[ia[m]], ident[ib[m]]
        raise MeshError('interface_corner_mismatch',
                        f'yüz merkezleri çakışıyor, köşeler çakışmıyor: '
                        f'{blocks[fa[0]]["name"]} {FACES[fa[1]]} {fa[2:]} ⟷ '
                        f'{blocks[fb[0]]["name"]} {FACES[fb[1]]} {fb[2:]}')
    swap = np.array([g[0] for g in _DIHEDRAL])[which]
    s1 = np.array([g[1] for g in _DIHEDRAL])[which]
    s2 = np.array([g[2] for g in _DIHEDRAL])[which]
    fa, fb = ident[ia], ident[ib]
    ta = np.where(swap == 1, fb[:, 3], fb[:, 2])     # a'nın 1. yönünün b eşi
    tb = np.where(swap == 1, fb[:, 2], fb[:, 3])
    key = np.stack([fa[:, 0], fa[:, 1], fb[:, 0], fb[:, 1], swap, s1, s2,
                    ta - s1 * fa[:, 2], tb - s2 * fa[:, 3]], 1)
    uniq, inv = np.unique(key, axis=0, return_inverse=True)
    inv = np.asarray(inv).ravel()
    out = []
    for g, (ba, ja, bb, jb, sw, r1, r2, o1, o2) in enumerate(uniq.tolist()):
        m = inv == g
        fna, fnb = FACES[ja], FACES[jb]
        (na, sa), (nb, sb) = split_face(fna), split_face(fnb)
        a1, a2 = face_axes(fna)
        b1, b2 = face_axes(fnb)
        t = [0, 0, 0]
        t[na] = -sa * sb * (nb + 1)
        t[a1] = r1 * ((b2 if sw else b1) + 1)
        t[a2] = r2 * ((b1 if sw else b2) + 1)
        for (p0, p1), (q0, q1) in _rectangles(fa[m, 2], fa[m, 3]):
            r_p = sorted((r1 * p0 + o1, r1 * (p1 - 1) + o1))
            r_q = sorted((r2 * q0 + o2, r2 * (q1 - 1) + o2))
            r_p, r_q = [r_p[0], r_p[1] + 1], [r_q[0], r_q[1] + 1]
            out.append({
                'a': {'block': ba, 'face': fna, 'range': [[p0, p1], [q0, q1]]},
                'b': {'block': bb, 'face': fnb,
                      'range': [r_q, r_p] if sw else [r_p, r_q]},
                'transform': t, 'rotation_deg': float(rotation_deg)})
    return out


def find_interfaces(blocks, *, tol=None, rotation_deg=None):
    """Çakışan yüz hücrelerini bulur; kısmi örtüşme (T kavşağı) serbesttir.

    Yüz hücresi merkezleri k-d ağacında eşlenir, köşe sırası sekiz
    yerleşimden seçilir, aynı dizin eşlemesini paylaşan hücreler
    dikdörtgenlere bölünür. ``rotation_deg`` verilirse kalan yüzler bu kadar
    döndürülüp yeniden aranır (periyodik sektör). Dönen: (arayüzler, örtülü)
    — ``örtülü[(blok, yüz sırası)]`` yüz hücresi maskesidir.
    """
    from scipy.spatial import cKDTree
    if tol is None:
        tol = NODE_TOL * bounding_length(blocks)
    ident, corner = _face_table(blocks)
    centre = corner.mean(axis=1)
    pairs = cKDTree(centre).query_pairs(2.0 * tol, output_type='ndarray')
    count = np.bincount(pairs.ravel(), minlength=len(ident))
    if (count > 1).any():
        f = ident[int(np.argmax(count > 1))]
        raise MeshError('interface_ambiguous',
                        f'{blocks[f[0]]["name"]} {FACES[f[1]]} hücre '
                        f'{f[2:].tolist()} birden çok yüzle çakışıyor '
                        '(bozunuk yüz ya da üst üste binen blok)')
    pairs = np.sort(pairs, axis=1)
    out = _pairs_to_interfaces(blocks, ident, corner, corner, pairs[:, 0],
                               pairs[:, 1], tol, 0.0) if len(pairs) else []
    matched = count > 0
    if rotation_deg is not None:
        rest = np.flatnonzero(~matched)
        turned = rotate_x(corner[rest], rotation_deg)
        dist, hit = cKDTree(centre[rest]).query(
            turned.mean(axis=1), distance_upper_bound=2.0 * tol)
        ok = np.isfinite(dist)
        ia, ib = np.flatnonzero(ok), hit[ok]
        if abs(abs(float(rotation_deg)) - 180.0) < 1e-12:
            first = ia < ib                    # 180°: iki yön aynı çifttir
            ia, ib = ia[first], ib[first]
        seen = np.bincount(np.concatenate([ia, ib]), minlength=len(rest))
        if (seen > 1).any():
            raise MeshError('interface_ambiguous',
                            'periyodik yüz birden çok yüzle çakışıyor')
        if len(ia):
            out += _pairs_to_interfaces(blocks, ident[rest], turned,
                                        corner[rest], ia, ib, tol,
                                        rotation_deg)
        matched[rest[seen > 0]] = True
    covered = {(ib_, jf): np.zeros(face_shape(b, f), bool)
               for ib_, b in enumerate(blocks) for jf, f in enumerate(FACES)}
    hit = ident[matched]
    for ib_, jf in np.unique(hit[:, :2], axis=0).tolist():
        m = (hit[:, 0] == ib_) & (hit[:, 1] == jf)
        covered[(ib_, jf)][hit[m, 2], hit[m, 3]] = True
    return out, covered


# ----------------------------------------------------------------- kurucu


def assemble(blocks, tags, *, rotation_deg=None, meta=None):
    """Bloklar + yüz etiketleri → denetlenmemiş ağ sözlüğü.

    ``tags``: {(blok adı, yüz): (yama adı, tür[, params])}. Arayüzler
    düğümlerden bulunur; etiketli yüzün arayüze girmeyen kısmı yama olur
    (kısmi örtüşme serbest). Etiketsiz açık yüz ve hiç açık hücresi kalmayan
    etiket adlı ret alır: ikisi de topoloji hatasıdır.
    """
    names = [b['name'] for b in blocks]
    if len(set(names)) != len(names):
        raise MeshError('duplicate_block_name', str(sorted(names)))
    interfaces, covered = find_interfaces(blocks, rotation_deg=rotation_deg)
    patches, left = [], dict(tags)
    for ib, b in enumerate(blocks):
        for jf, f in enumerate(FACES):
            tag = left.pop((b['name'], f), None)
            p, q = np.nonzero(~covered[(ib, jf)])
            if p.size == 0:
                if tag is not None:
                    raise MeshError('tagged_face_is_interface',
                                    f'{b["name"]} {f} ({tag[0]}) bütünüyle '
                                    'arayüz; yama kalmadı')
                continue
            if tag is None:
                raise MeshError('uncovered_face',
                                f'{b["name"]} {f}: {p.size} yüz hücresi ne '
                                'arayüz ne yama')
            for r in _rectangles(p, q):
                patches.append({'name': tag[0], 'kind': tag[1], 'block': ib,
                                'face': f, 'range': r,
                                'params': dict(tag[2]) if len(tag) > 2 else {}})
    if left:
        raise MeshError('unknown_tag', f'karşılığı olmayan etiket: {list(left)}')
    return {'schema': SCHEMA, 'length_unit': 'm', 'blocks': blocks,
            'interfaces': interfaces, 'patches': patches,
            'meta': dict(meta or {})}


# ----------------------------------------------------------------- denetim


def _check_range(shape, r, where):
    try:
        (a0, a1), (b0, b1) = r
        vals = [a0, a1, b0, b1]
        ok = all(isinstance(v, (int, np.integer)) and not isinstance(v, bool)
                 for v in vals)
    except (TypeError, ValueError):
        ok = False
    if not ok:
        raise MeshError('bad_range', f'{where}: {r!r}')
    if not (0 <= a0 < a1 <= shape[0] and 0 <= b0 < b1 <= shape[1]):
        raise MeshError('bad_range', f'{where}: {r!r}, yüz {shape}')
    return int(a0), int(a1), int(b0), int(b1)


def _side(mesh, s, where):
    try:
        ib, f, r = s['block'], s['face'], s['range']
    except (TypeError, KeyError) as e:
        raise MeshError('bad_record', f'{where}: {e!r} eksik') from e
    if (not isinstance(ib, (int, np.integer)) or isinstance(ib, bool)
            or not 0 <= ib < len(mesh['blocks'])):
        raise MeshError('bad_block_index', f'{where}: blok {ib!r}')
    split_face(f)
    return int(ib), f, _check_range(face_shape(mesh['blocks'][ib], f), r, where)


def transform_matrix(t):
    """transform → 3×3 işaretli permütasyon T[b yönü, a yönü]."""
    try:
        t = [int(v) for v in t]
    except (TypeError, ValueError):
        t = []
    if len(t) != 3 or sorted(abs(v) for v in t) != [1, 2, 3]:
        raise MeshError('bad_transform', f'{t!r}: ±1, ±2, ±3 permütasyonu değil')
    T = np.zeros((3, 3), dtype=int)
    for d, v in enumerate(t):
        T[abs(v) - 1, d] = 1 if v > 0 else -1
    return T


def interface_nodes(mesh, itf):
    """(A, B): arayüzün iki yanındaki düğümler, a'nın dizin sırasıyla.

    B, ``transform`` ile a sırasına getirilir; ``rotation_deg`` A'ya uygulanır.
    """
    where = f'arayüz {itf.get("a")} ⟷ {itf.get("b")}'
    ia, fa, (p0, p1, q0, q1) = _side(mesh, itf.get('a'), where)
    ib, fb, (u0, u1, v0, v1) = _side(mesh, itf.get('b'), where)
    T = transform_matrix(itf.get('transform'))
    (na, sa), (nb, sb) = split_face(fa), split_face(fb)
    if T[nb, na] != -sa * sb:
        raise MeshError('bad_transform',
                        f'{where}: normal yönü {fa} → {fb} ile bağdaşmıyor')
    if round(np.linalg.det(T)) != 1:
        raise MeshError('left_handed_transform',
                        f'{where}: determinant −1 (sol elli blok ya da yanlış '
                        'işaret)')
    A = face_nodes(mesh['blocks'][ia], fa)[p0:p1 + 1, q0:q1 + 1]
    B = face_nodes(mesh['blocks'][ib], fb)[u0:u1 + 1, v0:v1 + 1]
    a1, a2 = face_axes(fa)
    b1, _ = face_axes(fb)
    swap = T[b1, a1] == 0
    if swap:
        B = B.transpose(1, 0, 2)
    if T[:, a1].sum() < 0:
        B = B[::-1]
    if T[:, a2].sum() < 0:
        B = B[:, ::-1]
    if A.shape != B.shape:
        raise MeshError('interface_shape_mismatch',
                        f'{where}: {A.shape[:2]} ⟷ {B.shape[:2]} düğüm')
    rot = itf.get('rotation_deg', 0.0)
    if not isinstance(rot, (int, float, np.floating)) or not math.isfinite(rot):
        raise MeshError('bad_rotation', f'{where}: rotation_deg {rot!r}')
    return (rotate_x(A, rot) if rot else A), B


def _check_blocks(mesh):
    if not isinstance(mesh, dict) or mesh.get('schema') != SCHEMA:
        raise MeshError('bad_schema', f'{SCHEMA!r} bekleniyordu')
    if mesh.get('length_unit') != 'm':
        raise MeshError('bad_length_unit', repr(mesh.get('length_unit')))
    if not mesh.get('blocks'):
        raise MeshError('no_blocks', 'blok listesi boş')
    names = set()
    for b in mesh['blocks']:
        X, name = b.get('nodes'), b.get('name')
        if name in names:
            raise MeshError('duplicate_block_name', repr(name))
        names.add(name)
        if (not isinstance(X, np.ndarray) or X.ndim != 4 or X.shape[3] != 3
                or min(X.shape[:3]) < 2):
            raise MeshError('bad_block_shape',
                            f'{name}: {getattr(X, "shape", type(X))}')
        if X.dtype != np.float64:
            raise MeshError('bad_dtype', f'{name}: {X.dtype}')
        if not X.flags['C_CONTIGUOUS']:
            raise MeshError('not_contiguous', f'{name}: C-bitişik değil')
        if not np.isfinite(X).all():
            raise MeshError('non_finite_node', f'{name}: sonlu olmayan düğüm')


def _check_patch(mesh, p):
    where = f'yama {p.get("name")!r}'
    if p.get('kind') not in PATCH_KINDS:
        raise MeshError('unknown_patch_kind', f'{where}: {p.get("kind")!r}')
    params = p.get('params', {})
    if not isinstance(params, dict):
        raise MeshError('bad_patch_params', f'{where}: params sözlük değil')
    for k, v in params.items():
        arr = np.asarray(v, dtype=object).ravel()
        num = all(isinstance(x, (int, float, np.number))
                  and not isinstance(x, bool) and math.isfinite(x) for x in arr)
        if (k not in PATCH_KINDS[p['kind']] + PATCH_OPTIONAL.get(p['kind'], ())
                or not num
                or (k != 'u' and not (arr.size == 1 and arr[0] > 0))
                or (k == 'u' and arr.size != 3)):
            raise MeshError('bad_patch_params', f'{where}: {k} = {v!r}')
    return _side(mesh, p, where)


def coverage(mesh):
    """Değişmez 1: her yüz hücresinin kaç kayda ait olduğu (sayım dizileri)."""
    cnt = {(ib, f): np.zeros(face_shape(b, f), dtype=np.int16)
           for ib, b in enumerate(mesh['blocks']) for f in FACES}
    sides = [_side(mesh, itf.get(s), 'arayüz')
             for itf in mesh['interfaces'] for s in 'ab']
    sides += [_check_patch(mesh, p) for p in mesh['patches']]
    for ib, f, (a0, a1, b0, b1) in sides:
        cnt[(ib, f)][a0:a1, b0:b1] += 1
    return cnt


def validate(mesh, *, node_tol=NODE_TOL, closure_tol=CLOSURE_TOL):
    """Dört değişmezin denetimi. Tutmazsa :class:`MeshError`; tutarsa ölçüm.

    Dönen sözlük: hücre/yüz sayıları, en büyük arayüz farkı (m ve /L), en
    küçük hacim, en büyük kapanış (hücrenin en büyük yüzüne göre).
    """
    _check_blocks(mesh)
    for ib, f in ((k, c) for k, c in coverage(mesh).items()):
        if (f == 1).all():
            continue
        name = mesh['blocks'][ib[0]]['name']
        if (f == 0).any():
            raise MeshError('uncovered_face',
                            f'{name} {ib[1]}: {int((f == 0).sum())} yüz '
                            'hücresi hiçbir kayda ait değil')
        raise MeshError('overlapping_face',
                        f'{name} {ib[1]}: {int((f > 1).sum())} yüz hücresi '
                        'birden çok kayda ait')
    L = bounding_length(mesh['blocks'])
    worst = 0.0
    for itf in mesh['interfaces']:
        A, B = interface_nodes(mesh, itf)
        d = float(np.abs(A - B).max())
        worst = max(worst, d)
        if d > node_tol * L:
            raise MeshError('interface_node_mismatch',
                            f'{itf["a"]} ⟷ {itf["b"]}: {d:.3e} m > '
                            f'{node_tol:g}·L ({node_tol * L:.3e} m)')
    v_min, c_max = math.inf, 0.0
    for b in mesh['blocks']:
        for i0, i1 in slabs(b):
            X = b['nodes'][i0:i1 + 1]
            v = cell_volumes(X)
            if not v.min() > 0.0:
                m = np.unravel_index(int(np.argmin(v)), v.shape)
                raise MeshError('nonpositive_volume',
                                f'{b["name"]} hücre '
                                f'{(m[0] + i0, m[1], m[2])}: {v[m]:.3e} m³')
            v_min = min(v_min, float(v.min()))
            c = closure(X)
            if c > closure_tol:
                raise MeshError('open_cell', f'{b["name"]}: |ΣS|/S = {c:.2e}')
            c_max = max(c_max, c)
    return {'blocks': len(mesh['blocks']), 'cells': cell_count(mesh),
            'interfaces': len(mesh['interfaces']),
            'patches': len(mesh['patches']), 'length_m': L,
            'interface_gap_m': worst, 'interface_gap_over_L': worst / L,
            'min_volume_m3': v_min, 'closure_max': c_max}


def closure(X):
    """max |Σ S| / (hücrenin en büyük yüzü) — düğüm dilimi için."""
    si, sj, sk = face_vectors(X)
    s = si[1:] - si[:-1]
    s += sj[:, 1:] - sj[:, :-1]
    s += sk[:, :, 1:] - sk[:, :, :-1]
    ref = np.zeros(s.shape[:3])
    for S, lo, hi in ((si, np.s_[:-1], np.s_[1:]),
                      (sj, np.s_[:, :-1], np.s_[:, 1:]),
                      (sk, np.s_[:, :, :-1], np.s_[:, :, 1:])):
        m = np.einsum('...a,...a', S, S)
        np.maximum(ref, m[lo], out=ref)
        np.maximum(ref, m[hi], out=ref)
    return float(np.sqrt((np.einsum('...a,...a', s, s) / ref).max()))
