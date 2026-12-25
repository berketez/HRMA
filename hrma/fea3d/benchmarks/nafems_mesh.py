"""NAFEMS LE1/LE10 eliptik halka çeyreği — yapısal tet10 ağı (V308 FEA3D-F2A).

PLANFORM (NAFEMS TNSB 1990, LE1 ve LE10; sayfa doğrulanmadı — RAPOR §A)
--------------------------------------------------------------------------
İç elips (x/2)² + (y/1)² = 1, dış elips (x/3,25)² + (y/2,75)² = 1; çeyrek
x ≥ 0, y ≥ 0. Kalınlık yönü z ∈ [z0, z1].

YÖNTEM
------
Parametrik ızgara genel API ``structured_box`` ile kurulur (birim küp,
(n_s, n_φ, n_z) hücre, Kuhn bölümü, tet10). Düğümlerin iki katlı tamsayı
indeksi koordinattan YUVARLANARAK geri alınır (s = I/(2 n_s) uç noktalarda
kesin). Eşleme

    P(s, φ) = (a(s) cos φ, b(s) sin φ),  a(s) = a_i + (a_o − a_i) s,
                                          b(s) = b_i + (b_o − b_i) s,

iç ve dış elipsin AYNI φ noktalarını doğruyla birleştirir. Orta düğümler de
eşlenir: sınır kenarları elips üstündedir (izoparametrik eğri kenar).
Jakobiyen (a_o − a_i)·b cos²φ + (b_o − b_i)·a sin²φ > 0 olduğundan
(yarı eksenler dışa doğru büyür) yönelim parametrik uzaydakiyle aynıdır.
φ = π/2 düzleminde x, φ = 0 düzleminde y TAM sıfıra yazılır (cos(π/2) ≈
6e-17 artığı simetri düzlemini bozmasın).

GRUPLAR (tamsayı indeksten; kayan nokta toleransı YOK)
------------------------------------------------------
yüz + ``N_`` düğüm eşi: INNER (s = 0), OUTER (s = 1), PLANE_Y0 (φ = 0, y = 0
düzlemi), PLANE_X0 (φ = π/2, x = 0 düzlemi), BOTTOM (z = z0), TOP (z = z1);
düğüm: N_OUTER_MID (s = 1 ve ζ = 1/2 çizgisi — LE10 orta düzlem desteği);
eleman: ALL. Ortak bir ağ ilkeli değildir; F1c'nin ``mesh_primitives``
dosyasına dokunulmaz (yalnız genel API okunur).
"""

from __future__ import annotations

import math

import numpy as np

from hrma.fea3d.mesh_primitives import (MeshPrimitiveError, Tet10Mesh,
                                        structured_box)

__all__ = ['GENERATOR_ELLIPTIC_ANNULUS', 'INNER_SEMI_AXES', 'OUTER_SEMI_AXES',
           'elliptic_annulus_quarter', 'grid_node']

GENERATOR_ELLIPTIC_ANNULUS = \
    'hrma.fea3d.benchmarks.nafems_mesh.elliptic_annulus_quarter'
#: NAFEMS LE1/LE10 planformu, yarı eksenler (x, y) [m].
INNER_SEMI_AXES = (2.0, 1.0)
OUTER_SEMI_AXES = (3.25, 2.75)

_YENI_AD = {'X0': 'INNER', 'X1': 'OUTER', 'Y0': 'PLANE_Y0',
            'Y1': 'PLANE_X0', 'Z0': 'BOTTOM', 'Z1': 'TOP'}


def elliptic_annulus_quarter(n_s, n_phi, n_z, z0, z1,
                             inner=INNER_SEMI_AXES, outer=OUTER_SEMI_AXES,
                             max_nodes=None) -> Tet10Mesh:
    """Eliptik halka çeyreği tet10 ağı; ``info['grid_index']`` (N, 3)
    iki katlı tamsayı ızgara indeksidir (nokta seçimi tolerans istemez)."""
    z0 = float(z0)
    z1 = float(z1)
    if not (math.isfinite(z0) and math.isfinite(z1) and z1 > z0):
        raise MeshPrimitiveError(f'z1 > z0 sonlu olmalı ({z0}, {z1})')
    ai, bi = (float(v) for v in inner)
    ao, bo = (float(v) for v in outer)
    if not (0.0 < ai < ao and 0.0 < bi < bo):
        raise MeshPrimitiveError('yarı eksenler pozitif ve dışa doğru büyümeli')
    box = structured_box(1.0, 1.0, 1.0, n_s, n_phi, n_z, max_nodes=max_nodes)
    n = np.array([2 * box.params['nx'], 2 * box.params['ny'],
                  2 * box.params['nz']])
    idx = np.rint(box.nodes * n).astype(np.int64)
    if np.max(np.abs(idx - box.nodes * n)) > 1e-9:
        raise MeshPrimitiveError('parametrik ızgara indeksi geri alınamadı')
    s = idx[:, 0] / n[0]
    phi = (0.5 * math.pi) * (idx[:, 1] / n[1])
    zeta = idx[:, 2] / n[2]
    a = ai + (ao - ai) * s
    b = bi + (bo - bi) * s
    x = np.where(idx[:, 1] == n[1], 0.0, a * np.cos(phi))
    y = np.where(idx[:, 1] == 0, 0.0, b * np.sin(phi))
    z = z0 + (z1 - z0) * zeta
    nodes = np.stack([x, y, z], axis=1)
    groups = {}
    for ad, (tur, uyeler) in box.groups.items():
        if ad == 'ALL':
            groups[ad] = (tur, uyeler)
        elif ad.startswith('N_'):
            groups['N_' + _YENI_AD[ad[2:]]] = (tur, uyeler)
        else:
            groups[_YENI_AD[ad]] = (tur, uyeler)
    if n[2] % 2:
        raise MeshPrimitiveError('iç hata: iki katlı z indeksi çift olmalı')
    orta = np.nonzero((idx[:, 0] == n[0]) & (idx[:, 2] == n[2] // 2))[0]
    groups['N_OUTER_MID'] = ('node', orta.astype(np.int64))
    params = {'n_s': int(box.params['nx']), 'n_phi': int(box.params['ny']),
              'n_z': int(box.params['nz']), 'z0': z0, 'z1': z1,
              'inner': [ai, bi], 'outer': [ao, bo]}
    info = dict(box.info)
    info['grid_index'] = idx
    info['grid_shape'] = n.tolist()
    return Tet10Mesh(nodes=nodes, elems=box.elems, groups=groups,
                     generator=GENERATOR_ELLIPTIC_ANNULUS, params=params,
                     info=info)


def grid_node(mesh: Tet10Mesh, i, j, k) -> int:
    """İki katlı ızgara indeksi (i, j, k) olan TEK düğüm (yoksa hata)."""
    idx = mesh.info['grid_index']
    hit = np.nonzero((idx[:, 0] == i) & (idx[:, 1] == j) & (idx[:, 2] == k))[0]
    if hit.size != 1:
        raise MeshPrimitiveError(f'ızgara düğümü ({i}, {j}, {k}) bulunamadı')
    return int(hit[0])
