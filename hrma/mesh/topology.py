"""Eleman topolojisi — yerel düğüm, kenar ve yüz numaralandırmasının TEK tanımı.

ÖH V31 H2 (ag-uc çekirdeği + F1a). ``hrma/mesh/signature.py``,
``hrma/mesh/quality_metrics.py`` ve ``hrma/fea3d/*`` buradan okur; aynı
numaralandırmanın ikinci bir kopyası yazılmaz (parametre tutarlılığı).

Sözleşme
--------
* **Köşeler önce gelir.** Bütün eleman türlerinde ilk ``CORNER_COUNT[kind]``
  düğüm köşedir (gmsh ve CalculiX/Abaqus aynı). İkinci dereceden elemanın
  kalite ölçütü köşelerden (düz kenarlı eşinden) hesaplanır.
* **tet10 orta düğüm sırası gmsh'tir** (MSH ``Tetrahedron10``; gmsh
  kılavuzu "Node ordering" bölümü): 4:(0,1) 5:(1,2) 6:(2,0) 7:(3,0) 8:(3,2)
  9:(3,1). CalculiX/Abaqus C3D10'da 8 ve 9 (1 tabanlı 9. ve 10. düğüm) yer
  değiştirir: 8:(1,3) 9:(2,3). ``TET10_TO_CCX`` bu takası yapan TEK
  permütasyondur (F1b ``inp3d.py`` okur). Takasın atlanması T-2 A1 §4
  ölçümünde ccx'i negatif Jacobian vermeden saçma çözdürmüştü; bekçisi
  ``tests/fea3d`` içindedir.
* **Yüz numaraları CalculiX/Abaqus yüz sırasıdır** (C3D4/C3D10 F1..F4,
  C3D8 F1..F6; 0 tabanlı yerel yüz ``f`` = ccx ``F(f+1)``). Köşe sırası,
  pozitif hacimli elemanda sağ el kuralıyla elemanın İÇİNE bakar (ölçüldü:
  birim tet ve birim küpte her yüz için; bekçi ``tests/test_ag_olcutleri.py``).
  Dış normal bu yüzden ``-(x_b - x_a) × (x_c - x_a)`` (tet) ya da
  ``-½ (x_c - x_a) × (x_d - x_b)`` (dörtgen yüz) ile alınır.
* Pozitif hacim: ``det[x1-x0, x2-x0, x3-x0] > 0`` (tet); hex için alt yüz
  0-1-2-3 üstten bakınca saat yönü tersine, 4-7 onun üstünde.
"""

from __future__ import annotations

__all__ = [
    'CORNER_COUNT', 'NODES_PER_ELEMENT', 'SPATIAL_DIM', 'LINEAR_KIND',
    'TET_FACES', 'TET10_EDGES', 'TET10_TO_CCX', 'TET10_FACE_NODES',
    'TET_EDGES', 'HEX_FACES', 'HEX_EDGES', 'QUAD_EDGES', 'TRI_EDGES',
    'faces_of', 'edges_of',
]

#: Eleman türü -> düğüm sayısı.
NODES_PER_ELEMENT = {
    'tri3': 3, 'tri6': 6, 'quad4': 4, 'quad8': 8,
    'tet4': 4, 'tet10': 10, 'hex8': 8, 'hex20': 20,
}
#: Eleman türü -> köşe sayısı (köşeler düğüm listesinin başında).
CORNER_COUNT = {
    'tri3': 3, 'tri6': 3, 'quad4': 4, 'quad8': 4,
    'tet4': 4, 'tet10': 4, 'hex8': 8, 'hex20': 8,
}
#: Eleman türü -> uzay boyutu (eleman boyutu; düğüm koordinatı en az bu).
SPATIAL_DIM = {
    'tri3': 2, 'tri6': 2, 'quad4': 2, 'quad8': 2,
    'tet4': 3, 'tet10': 3, 'hex8': 3, 'hex20': 3,
}
#: Eleman türü -> köşelerden oluşan doğrusal eş.
LINEAR_KIND = {
    'tri3': 'tri3', 'tri6': 'tri3', 'quad4': 'quad4', 'quad8': 'quad4',
    'tet4': 'tet4', 'tet10': 'tet4', 'hex8': 'hex8', 'hex20': 'hex8',
}

#: Tet yüzleri, ccx C3D4/C3D10 F1..F4 sırası (köşe sırası İÇE bakar).
TET_FACES = ((0, 1, 2), (0, 3, 1), (1, 3, 2), (2, 3, 0))
#: Tet kenarları (köşe çiftleri; sırası tet10 orta düğümleriyle aynı).
TET_EDGES = ((0, 1), (1, 2), (2, 0), (3, 0), (3, 2), (3, 1))
#: tet10 orta düğümü k (4..9) -> taşıdığı kenar. gmsh sırası.
TET10_EDGES = TET_EDGES
#: HRMA (gmsh) tet10 sırası -> CalculiX C3D10 sırası. ``ccx_row = row[TET10_TO_CCX]``.
TET10_TO_CCX = (0, 1, 2, 3, 4, 5, 6, 7, 9, 8)


def _tet10_face_nodes():
    """Her yüz için 6 düğümlü üçgen: (a, b, c, orta ab, orta bc, orta ca)."""
    kenar_dugum = {}
    for k, (i, j) in enumerate(TET10_EDGES):
        kenar_dugum[frozenset((i, j))] = 4 + k
    out = []
    for a, b, c in TET_FACES:
        out.append((a, b, c,
                    kenar_dugum[frozenset((a, b))],
                    kenar_dugum[frozenset((b, c))],
                    kenar_dugum[frozenset((c, a))]))
    return tuple(out)


#: tet10 yüz düğümleri (6 düğümlü üçgen; köşeler ``TET_FACES`` sırasıyla).
TET10_FACE_NODES = _tet10_face_nodes()

#: Hex yüzleri, ccx C3D8 F1..F6 sırası (köşe sırası İÇE bakar).
HEX_FACES = ((0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1),
             (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0))
#: Hex kenarları.
HEX_EDGES = ((0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4),
             (0, 4), (1, 5), (2, 6), (3, 7))
#: Dörtgen kenarları (2B elemanın "yüzü" kenardır).
QUAD_EDGES = ((0, 1), (1, 2), (2, 3), (3, 0))
#: Üçgen kenarları.
TRI_EDGES = ((0, 1), (1, 2), (2, 0))

_YUZLER = {
    'tet4': TET_FACES, 'tet10': TET_FACES,
    'hex8': HEX_FACES, 'hex20': HEX_FACES,
    'quad4': QUAD_EDGES, 'quad8': QUAD_EDGES,
    'tri3': TRI_EDGES, 'tri6': TRI_EDGES,
}
_KENARLAR = {
    'tet4': TET_EDGES, 'tet10': TET_EDGES,
    'hex8': HEX_EDGES, 'hex20': HEX_EDGES,
    'quad4': QUAD_EDGES, 'quad8': QUAD_EDGES,
    'tri3': TRI_EDGES, 'tri6': TRI_EDGES,
}


def faces_of(kind):
    """Eleman türünün yerel yüzleri (köşe indeksleri). 2B'de yüz = kenar."""
    try:
        return _YUZLER[kind]
    except KeyError:
        raise ValueError(f'bilinmeyen eleman türü: {kind!r} '
                         f'(bilinenler: {sorted(_YUZLER)})') from None


def edges_of(kind):
    """Eleman türünün köşe kenarları."""
    try:
        return _KENARLAR[kind]
    except KeyError:
        raise ValueError(f'bilinmeyen eleman türü: {kind!r} '
                         f'(bilinenler: {sorted(_KENARLAR)})') from None
