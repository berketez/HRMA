# -*- coding: utf-8 -*-
"""Ağ kalitesi: yüz açıları, en-boy, komşu hücre büyümesi ve kapısı.

* Açı: hücrenin altı yüzünün 24 köşe açısından en küçüğü ve en büyüğü.
* En-boy: hücrenin üç yön ortalama kenarının en büyüğü / en küçüğü.
* Dönme: ardışık iki kenar arasındaki açı (:func:`line_turn`).
* Büyüme: aynı ızgara çizgisinde ardışık iki kenarın oranı (≥ 1), arayüz
  geçişi dahil. Arayüzde iki bloğun yüze dik ilk kenarları karşılaştırılır.
"""

from __future__ import annotations

import math

import numpy as np

from .mesh3d import (MeshError, _side, cells, face_axes, slabs, split_face,
                     transform_matrix)

#: Kapı eşikleri (native/cfd/tools/ag3b/KABUL.md K7). ``growth``: i (eksen) ve
#: j (duvara dik); ``growth_cross``: k (çevresel/enine) ve arayüz geçişi.
LIMITS = {'growth': 1.2, 'growth_cross': 1.2, 'min_angle_deg': 35.0, 'aspect': 10.0,
          'aspect_clustered': 1000.0}
ANGLE_BINS = np.arange(0.0, 91.0, 1.0)


def _norm(v):
    return np.sqrt(np.einsum('...a,...a', v, v))


def _face_cosines(a, b, c, d):
    """Dört köşe açısının (en büyük, en küçük) kosinüsü."""
    e = [b - a, c - b, d - c, a - d]
    n = [_norm(v) for v in e]
    hi = lo = None
    for q in range(4):
        cosine = -np.einsum('...a,...a', e[q - 1], e[q]) / (n[q - 1] * n[q])
        hi = cosine if hi is None else np.maximum(hi, cosine)
        lo = cosine if lo is None else np.minimum(lo, cosine)
    return hi, lo


def cell_angles(X):
    """(en küçük, en büyük) yüz köşe açısı [°], hücre başına."""
    fi = _face_cosines(X[:, :-1, :-1], X[:, 1:, :-1], X[:, 1:, 1:], X[:, :-1, 1:])
    fj = _face_cosines(X[:-1, :, :-1], X[:-1, :, 1:], X[1:, :, 1:], X[1:, :, :-1])
    fk = _face_cosines(X[:-1, :-1, :], X[1:, :-1, :], X[1:, 1:, :], X[:-1, 1:, :])
    hi = np.maximum(fi[0][1:], fi[0][:-1])
    lo = np.minimum(fi[1][1:], fi[1][:-1])
    for q, a, b in ((fj, np.s_[:, 1:], np.s_[:, :-1]),
                    (fk, np.s_[:, :, 1:], np.s_[:, :, :-1])):
        np.maximum(hi, np.maximum(q[0][a], q[0][b]), out=hi)
        np.minimum(lo, np.minimum(q[1][a], q[1][b]), out=lo)
    return (np.degrees(np.arccos(np.clip(hi, -1, 1))),
            np.degrees(np.arccos(np.clip(lo, -1, 1))))


def edges(X):
    """Üç yönün kenar boyları (düğüm çizgileri üstünde)."""
    return tuple(_norm(np.diff(X, axis=d)) for d in range(3))


def cell_aspect(X):
    ei, ej, ek = edges(X)
    li = 0.25 * (ei[:, 1:, 1:] + ei[:, :-1, 1:] + ei[:, 1:, :-1] + ei[:, :-1, :-1])
    lj = 0.25 * (ej[1:, :, 1:] + ej[:-1, :, 1:] + ej[1:, :, :-1] + ej[:-1, :, :-1])
    lk = 0.25 * (ek[1:, 1:] + ek[:-1, 1:] + ek[1:, :-1] + ek[:-1, :-1])
    return (np.maximum(np.maximum(li, lj), lk)
            / np.minimum(np.minimum(li, lj), lk))


def line_turn(X):
    """Izgara çizgisinin düğümde dönmesi [°], yön başına en büyük (blok içi).

    Komşu çizgilerin aralık düzeni basamaklı değişirse enine çizgi zikzak
    yapar; açı ve büyüme bunu görmez, bu ölçü görür.
    """
    out = []
    for d in range(3):
        if X.shape[d] < 3:
            out.append(0.0)
            continue
        e = np.diff(X, axis=d)
        a = np.take(e, range(e.shape[d] - 1), axis=d)
        b = np.take(e, range(1, e.shape[d]), axis=d)
        c = np.einsum('...a,...a', a, b) / (_norm(a) * _norm(b))
        out.append(math.degrees(math.acos(max(-1.0, min(1.0, float(c.min()))))))
    return out


def _ratio(a, b):
    r = a / b
    return np.maximum(r, 1.0 / r)


def _normal_edge(block, face, rng):
    """Yüzdeki düğümlerde yüze dik ilk kenarın boyu; yön sırası artan harf."""
    a, side = split_face(face)
    X = np.moveaxis(block['nodes'], a, 0)
    (p0, p1), (q0, q1) = rng
    s = np.s_[p0:p1 + 1, q0:q1 + 1]
    e = X[-1] - X[-2] if side > 0 else X[1] - X[0]
    return _norm(e[s])


def interface_growth(mesh, itf):
    """Arayüzün iki yanındaki dik kenar oranı (düğüm başına, ≥ 1)."""
    ia, fa, ra = _side(mesh, itf['a'], 'arayüz')
    ib, fb, rb = _side(mesh, itf['b'], 'arayüz')
    A = _normal_edge(mesh['blocks'][ia], fa, (ra[:2], ra[2:]))
    B = _normal_edge(mesh['blocks'][ib], fb, (rb[:2], rb[2:]))
    T = transform_matrix(itf['transform'])
    a1, a2 = face_axes(fa)
    if T[face_axes(fb)[0], a1] == 0:
        B = B.T
    if T[:, a1].sum() < 0:
        B = B[::-1]
    if T[:, a2].sum() < 0:
        B = B[:, ::-1]
    return _ratio(A, B)


def report(mesh):
    """Blok ve bütün ağ kalitesi.

    ``growth``: blok içi yön başına en büyük oran ve arayüzler;
    ``angle_histogram``: 1°'lik kutularda hücre sayısı (en küçük açı).
    """
    out = {'blocks': {}, 'interfaces': []}
    hist = np.zeros(len(ANGLE_BINS) - 1, dtype=np.int64)
    asp_all = []
    for b in mesh['blocks']:
        rec = {'cells': int(np.prod(cells(b))), 'min_angle_deg': 180.0,
               'max_angle_deg': 0.0, 'aspect_max': 1.0,
               'growth': [1.0, 1.0, 1.0], 'turn_deg': [0.0, 0.0, 0.0]}
        last = None
        for i0, i1 in slabs(b, 200_000):
            X = b['nodes'][i0:i1 + 1]
            lo, hi = cell_angles(X)
            rec['min_angle_deg'] = min(rec['min_angle_deg'], float(lo.min()))
            rec['max_angle_deg'] = max(rec['max_angle_deg'], float(hi.max()))
            hist += np.histogram(np.minimum(lo, 90.0), ANGLE_BINS)[0]
            ar = cell_aspect(X)
            rec['aspect_max'] = max(rec['aspect_max'], float(ar.max()))
            asp_all.append(np.percentile(ar, [50, 99]).tolist() + [ar.size])
            j0 = max(0, i0 - 1)                  # i dönmesi dilim sınırında da
            turn = line_turn(b['nodes'][j0:i1 + 1])
            rec['turn_deg'] = [max(p, r) for p, r in zip(rec['turn_deg'], turn)]
            ei, ej, ek = edges(X)
            if last is not None:
                ei = np.concatenate([last, ei])
            last = ei[-1:]
            for d, e in enumerate((ei, ej, ek)):
                if e.shape[d] > 1:
                    up = np.take(e, range(1, e.shape[d]), axis=d)
                    dn = np.take(e, range(e.shape[d] - 1), axis=d)
                    rec['growth'][d] = max(rec['growth'][d],
                                           float(_ratio(up, dn).max()))
        out['blocks'][b['name']] = rec
    for itf in mesh['interfaces']:
        r = interface_growth(mesh, itf)
        out['interfaces'].append({
            'a': (mesh['blocks'][itf['a']['block']]['name'], itf['a']['face']),
            'b': (mesh['blocks'][itf['b']['block']]['name'], itf['b']['face']),
            'growth': float(r.max())})
    recs = out['blocks'].values()
    n = int(hist.sum())
    cum = np.cumsum(hist)
    out['total'] = {
        'cells': n,
        'min_angle_deg': min(r['min_angle_deg'] for r in recs),
        'max_angle_deg': max(r['max_angle_deg'] for r in recs),
        'aspect_max': max(r['aspect_max'] for r in recs),
        'growth_i': max(r['growth'][0] for r in recs),
        'growth_j': max(r['growth'][1] for r in recs),
        'growth_k': max(r['growth'][2] for r in recs),
        'growth_interface': max([i['growth'] for i in out['interfaces']] or [1.0]),
        'turn_i_deg': max(r['turn_deg'][0] for r in recs),
        'turn_cross_deg': max(max(r['turn_deg'][1:]) for r in recs),
        'angle_p1_deg': float(ANGLE_BINS[1:][np.searchsorted(cum, 0.01 * n)]),
        'angle_median_deg': float(ANGLE_BINS[1:][np.searchsorted(cum, 0.5 * n)]),
        'aspect_median': float(np.average([a[0] for a in asp_all],
                                          weights=[a[2] for a in asp_all])),
    }
    out['angle_histogram'] = hist.tolist()
    return out


def gate(mesh, *, clustered=False, limits=None):
    """Kalite kapısı: eşik dışı ağ adlı ret alır; rapor ``meta``ya yazılır."""
    lim = dict(LIMITS, **(limits or {}))
    q = report(mesh)
    t = q['total']
    mesh['meta']['quality'] = t
    along = max(t['growth_i'], t['growth_j'])
    cross = max(t['growth_k'], t['growth_interface'])
    asp = lim['aspect_clustered' if clustered else 'aspect']
    for code, bad, text in (
            ('quality_min_angle', t['min_angle_deg'] < lim['min_angle_deg'],
             f'en küçük açı {t["min_angle_deg"]:.1f}° < {lim["min_angle_deg"]:g}°'),
            ('quality_growth',
             along > lim['growth'] or cross > lim['growth_cross'],
             f'büyüme i {t["growth_i"]:.3f}, j {t["growth_j"]:.3f} (eşik '
             f'{lim["growth"]:g}), k {t["growth_k"]:.3f}, arayüz '
             f'{t["growth_interface"]:.3f} (eşik {lim["growth_cross"]:g})'),
            ('quality_aspect', t['aspect_max'] > asp,
             f'en-boy {t["aspect_max"]:.1f} > {asp:g}')):
        if bad or not math.isfinite(t['min_angle_deg']):
            raise MeshError(code, text)
    return q
