"""tet10 ağının dış yüzeyi ve çizim üçgenleri — bağımlılıksız (F1a kalem 7).

* ``boundary_faces``: yalnız BİR elemanda görülen yüzler (köşe kümesi
  anahtarıyla); aynı yüz üç ya da daha çok elemanda görülürse manifold
  olmayan ağ → isimli hata.
* ``face_triangles``: her 6 düğümlü yüz 4 doğrusal alt üçgene bölünür
  (köşe–kenar ortası yelpazesi); üçgenler DIŞA bakar (görüntüleyicide arka
  yüz ayıklaması doğru çalışsın). Topoloji: yüz köşe sırası İÇE bakar
  (``hrma.mesh.topology``) → sıra ters çevrilir.
* ``face_normals``: yüz merkezinde dış birim normal (doğrusal yüz).
Kesit düzlemi ve alan örnekleme F5 sahne kartındadır.
"""

from __future__ import annotations

import numpy as np

from hrma.mesh.topology import TET10_FACE_NODES, TET_FACES

__all__ = ['SurfaceError', 'boundary_faces', 'face_node_ids',
           'face_triangles', 'face_normals']

#: Yüz yerel düğüm sırası (a, b, c, ab, bc, ca) → 4 alt üçgen (İÇE bakan sıra).
_ALT_UCGEN = ((0, 3, 5), (3, 1, 4), (5, 4, 2), (3, 4, 5))


class SurfaceError(ValueError):
    """Yüzey çıkarımı girdisi geçersiz."""


def boundary_faces(elems) -> np.ndarray:
    """Sınır yüzleri (k, 2) [eleman, yerel_yüz], eleman sırasıyla."""
    e = np.asarray(elems, dtype=np.int64)
    if e.ndim != 2 or e.shape[1] < 4 or e.shape[0] == 0:
        raise SurfaceError(f'eleman dizisi (E ≥ 1, ≥ 4) olmalı; {e.shape}')
    anahtar = np.stack([np.sort(e[:, list(f)], axis=1) for f in TET_FACES],
                       axis=1).reshape(-1, 3)
    sira = np.lexsort(anahtar.T[::-1])
    s = anahtar[sira]
    esit = np.all(s[1:] == s[:-1], axis=1)
    if esit.size > 1 and np.any(esit[1:] & esit[:-1]):
        raise SurfaceError('manifold olmayan ağ: aynı yüz üç ya da daha çok '
                           'elemanda')
    tekil = np.ones(s.shape[0], dtype=bool)
    tekil[1:] &= ~esit
    tekil[:-1] &= ~esit
    idx = np.sort(sira[tekil])
    return np.stack([idx // 4, idx % 4], axis=1)


def face_node_ids(elems, faces) -> np.ndarray:
    """Yüzlerin 6 düğümü (k, 6): (a, b, c, ab, bc, ca), köşeler içe sıralı."""
    e = np.asarray(elems, dtype=np.int64)
    f = np.asarray(faces, dtype=np.int64)
    yerel = np.array(TET10_FACE_NODES)[f[:, 1]]
    return np.take_along_axis(e[f[:, 0]], yerel, axis=1)


def face_triangles(elems, faces) -> np.ndarray:
    """Dışa bakan doğrusal alt üçgenler (4k, 3) — düğüm indeksleri."""
    d = face_node_ids(elems, faces)
    tri = np.stack([d[:, list(t)] for t in _ALT_UCGEN], axis=1)
    return tri.reshape(-1, 3)[:, ::-1].copy()


def face_normals(nodes, elems, faces) -> np.ndarray:
    """Yüz başına dış birim normal (k, 3), köşelerden."""
    X = np.asarray(nodes, dtype=float)
    d = face_node_ids(elems, faces)
    a, b, c = X[d[:, 0]], X[d[:, 1]], X[d[:, 2]]
    n = -np.cross(b - a, c - a)
    uz = np.linalg.norm(n, axis=1)
    if np.any(uz == 0.0):
        raise SurfaceError('dejenere yüz (sıfır alan)')
    return n / uz[:, None]
