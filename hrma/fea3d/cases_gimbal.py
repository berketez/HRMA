"""3B KANIT vakası: gimbal kulağı (V310 FEA3D-KANIT).

Programda kulak ölçüsü ve hükmü YOKTUR (``gimbal_mount.NOT_MODELLED``: "weld
and lug stresses"). Bu vaka programın yük çıktısını (``mount_ring_loads``:
N = F cos δ, V = F sin δ) girdi ölçülü bir kulağa uygular ve delik kenarı
gerilmesini kapalı bağıntılarla karşılaştırır.

GEOMETRİ: yuvarlak uçlu düz kulak; genişlik W (uç yarıçapı W/2), kalınlık t,
delik d (uç yayıyla eş merkezli), delik merkezinden ankastre köke uzaklık L.
Eksen x: kökten uca; z: kalınlık.

YÜK: pimin deliğe basıncı kosinüs dağılımlıdır, p(φ) = p0 cos φ, |φ| ≤ 90°,
p0 = 4P/(π d t) (bileşkesi P; yatak basıncı kabulü — temas ÇÖZÜLMEZ,
beyanlı). Yay ``n_arc`` parçaya bölünür, her parçada düzgün basınç vardır.
Yük yönü ``angle_deg``: 0 → uca doğru çekme (net kesit), 180 → köke doğru
basma (gimbalde itki), ara açı → eksenel + yanal.

KAPALI BAĞINTILAR (kaynaklar işlevlerin notunda):
* ``howland_ktn``: delikli şerit, uzaktan çekme (yalnız doğrulama vakası).
* ``lug_ktn``: yuvarlak uçlu, sıkı pimli kulak, net kesit anmalı.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from hrma.fea3d.cases_channel_wall import (CaseError, Seg, extrude,
                                           planar_mesh)
from hrma.fea3d.elements_tet10 import elasticity_matrix, von_mises
from hrma.fea3d.model import (DisplacementBC, Material3D, Model3D,
                              ModelInputs, ModelMeta, PressureLoad, Step)
from hrma.fea3d.recovery3d import recover_stresses
from hrma.fea3d.solve3d import load_vector, solve_static

__all__ = ['Lug', 'lug_mesh', 'solve_lug', 'strip_with_hole', 'howland_ktn',
           'lug_ktn', 'lug_closed_form']


@dataclass(frozen=True)
class Lug:
    """Kulak ölçüleri [m], yük [N], yön [derece]. Hepsi girdidir."""
    name: str
    width_m: float
    thickness_m: float
    hole_m: float
    root_length_m: float
    load_n: float
    angle_deg: float
    material: Material3D
    sources: tuple = ()

    def __post_init__(self):
        if not 0 < self.hole_m < self.width_m:
            raise CaseError('0 < d < W olmalı')
        if not self.root_length_m > self.hole_m / 2:
            raise CaseError('kök uzaklığı delikten büyük olmalı')


def howland_ktn(d_over_w: float) -> float:
    """Sonlu genişlikli şeritte merkez delik, tek eksenli çekme, net kesit
    anmalı K_tn = 2 + 0,284(1−d/W) − 0,600(1−d/W)² + 1,32(1−d/W)³.

    Pilkey & Pilkey, *Peterson's Stress Concentration Factors*, 3. bs.,
    Çizelge 4.1 (Howland 1929–30 çözümüne eğri). Sayfa bu turda açılıp
    doğrulanmadı; değer ağ yakınsamasıyla bağımsız sınanır."""
    if not 0 < d_over_w < 1:
        raise CaseError('0 < d/W < 1 olmalı')
    y = 1 - d_over_w
    return 2 + 0.284 * y - 0.600 * y**2 + 1.32 * y**3


#: ``lug_ktn`` eğrisinin geçerlilik aralığı (d/W).
LUG_KTN_RANGE = (0.15, 0.75)


def lug_ktn(d_over_w: float) -> float:
    """Yuvarlak uçlu kulak, sıkı pim: K_tn = 12,882 − 52,714(d/W) +
    89,762(d/W)² − 51,667(d/W)³; anma gerilmesi P/((W − d)t); 0,15 ≤ d/W ≤
    0,75. Pilkey & Pilkey, *Peterson's Stress Concentration Factors*, kulak
    çizelgesi (deneysel eğri; pim boşluğu ≤ 0,1·d). Kitap sayfası bu turda
    açılmadı → "kaynak doğrulanmadı"; karşılaştırma bilgi amaçlıdır."""
    lo, hi = LUG_KTN_RANGE
    if not lo <= d_over_w <= hi:
        raise CaseError(f'd/W = {d_over_w:.3g}; eğri {lo}–{hi} aralığında')
    x = d_over_w
    return 12.882 - 52.714 * x + 89.762 * x**2 - 51.667 * x**3


def lug_closed_form(k: Lug) -> dict:
    """Net kesit ve yatak anma gerilmeleri ile K_tn tahmini [Pa]."""
    net = k.load_n / ((k.width_m - k.hole_m) * k.thickness_m)
    return {'net_pa': net, 'bearing_pa': k.load_n / (k.hole_m
                                                     * k.thickness_m),
            'ktn': lug_ktn(k.hole_m / k.width_m),
            'peak_pa': lug_ktn(k.hole_m / k.width_m) * net}


def _delik(d, yon, n_arc):
    """Delik halkası: yük yönü çevresinde ±90° ``PIN_k`` yayları."""
    acilar = yon - math.pi / 2 + np.arange(n_arc + 1) * math.pi / n_arc
    acilar = np.concatenate([acilar, yon + math.pi / 2 + np.arange(
        1, 5) * math.pi / 4])
    q = [(d / 2 * math.cos(a), d / 2 * math.sin(a)) for a in acilar]
    q[-1] = q[0]
    return [Seg(q[i], q[i + 1], f'PIN_{i}' if i < n_arc else 'HOLE',
                (0.0, 0.0)) for i in range(len(q) - 1)]


def lug_mesh(k: Lug, h: float, h_hole_rel: float = 0.12, nz: int = 2,
             n_arc: int = 24, seed: int = 0, max_nodes=None):
    """Kulak ağı (kesit + çekme); ``ROOT`` ankastre yüz x = −L'dedir."""
    R, L = k.width_m / 2, k.root_length_m
    dis = [Seg((-L, -R), (0.0, -R), 'SIDE'),
           Seg((0.0, -R), (R, 0.0), 'TIP', (0.0, 0.0)),
           Seg((R, 0.0), (0.0, R), 'TIP', (0.0, 0.0)),
           Seg((0.0, R), (-L, R), 'SIDE'), Seg((-L, R), (-L, -R), 'ROOT')]
    hd = _delik(k.hole_m, math.radians(k.angle_deg), n_arc)
    return _ag(dis, hd, k.hole_m, h, h_hole_rel, k.thickness_m, nz, seed,
               {'case': k.name, 'n_arc': n_arc, 'angle': k.angle_deg},
               max_nodes)


def _ag(dis, hd, d, h, hr, t, nz, seed, params, max_nodes):
    def size(x):
        u = np.maximum(np.linalg.norm(x, axis=1) - d / 2, 0.0)
        return np.minimum(h, hr * d + 0.35 * u)
    pm = planar_mesh([dis, hd], size, seed=seed)
    return extrude(pm, np.linspace(0, t, nz + 1), params=dict(
        params, h=h, h_hole_rel=hr, seed=seed), max_nodes=max_nodes)


def _coz(mesh, malzeme, yukler, bcs, max_dof=None):
    m = Model3D(
        nodes=mesh.nodes, elements=mesh.elems, element_type='tet10',
        groups=mesh.groups, materials={'lug': malzeme},
        sections={'E_BODY': 'lug'},
        steps=(Step('load', 'static', tuple(y.name for y in yukler),
                    ('displacement', 'stress', 'von_mises')),),
        meta=ModelMeta(None, None, None), inputs=ModelInputs(None),
        mesh_generator=mesh.generator, mesh_params=mesh.params, bcs=bcs,
        loads=tuple(yukler))
    r = solve_static(m, max_dof=max_dof)
    f = recover_stresses(
        m.nodes, m.elements, r.displacement, elasticity_matrix(
            malzeme.E, malzeme.nu)[None], np.zeros(m.n_elems, dtype=int),
        method='average')
    return m, r, f


def _delik_kenari(mesh, f, gruplar):
    """Delik düğümlerinde teğet gerilme ve von Mises; açı [derece]."""
    n = np.unique(np.concatenate([mesh.groups[g].ids for g in gruplar]))
    X = mesh.nodes[n]
    a = np.arctan2(X[:, 1], X[:, 0])
    s, c, S = np.sin(a), np.cos(a), f.nodal[n]
    st = S[:, 0] * s * s + S[:, 1] * c * c - 2 * S[:, 3] * s * c
    return n, np.degrees(a), st, von_mises(S)


def solve_lug(k: Lug, mesh, max_dof=None) -> dict:
    """Pim yükü + ankastre kök. ``summary``: gerilmeler [Pa]."""
    n_arc = mesh.params['n_arc']
    p0 = 4 * k.load_n / (math.pi * k.hole_m * k.thickness_m)
    d = math.pi / n_arc
    yuk = []
    for i in range(n_arc):
        a0 = -math.pi / 2 + i * d
        # parça ortalaması: ∫cos / Δ — bileşkeyi p(φ) = p0 cos φ ile eşler
        p = p0 * (math.sin(a0 + d) - math.sin(a0)) / d
        yuk.append(PressureLoad(f'pin_{i}', f'F_PIN_{i}', p))
    m, r, f = _coz(mesh, k.material, yuk, (
        DisplacementBC('root', 'N_ROOT', (0, 1, 2)),), max_dof)
    F = load_vector(m, m.steps[0]).reshape(-1, 3).sum(axis=0)
    gr = [f'N_PIN_{i}' for i in range(n_arc)] + ['N_HOLE']
    n, aci, st, vm = _delik_kenari(mesh, f, gr)
    i = int(np.argmax(vm))
    j = int(np.argmax(st))
    x = mesh.nodes[:, 0]
    kok = x < -k.root_length_m + 0.02 * k.width_m
    o = {'applied_force_n': F.tolist(), 'equilibrium_rel_error': float(
            np.linalg.norm(r.reaction.sum(axis=0) + F) / np.linalg.norm(F)),
         'resultant_rel_error': float(np.linalg.norm(F) / k.load_n - 1),
         'hole_vm_max_pa': float(vm[i]), 'hole_vm_angle_deg': float(aci[i]),
         'hole_hoop_max_pa': float(st[j]),
         'hole_hoop_angle_deg': float(aci[j]),
         'root_nominal_note': 'clamped root corners are singular: excluded',
         'displacement_max_m': float(np.max(np.linalg.norm(
             r.displacement, axis=1))),
         'root_nodes': int(kok.sum()), 'method': r.info['method'],
         'mesh': {'n_dof': m.n_dof, **{a: b for a, b in mesh.info.items()
                                       if a[0] != '_'}}}
    return {'summary': o, 'model': m, 'result': r, 'field': f}


def strip_with_hole(width, hole, thickness, half_length, sigma, material, h,
                    h_hole_rel=0.1, nz=1, seed=0, max_dof=None) -> dict:
    """Doğrulama (K2d): merkez delikli şerit, uzaktan çekme, tam kesit."""
    W, L = width / 2, half_length
    dis = [Seg((-L, -W), (L, -W), 'SIDE'), Seg((L, -W), (L, W), 'PULL'),
           Seg((L, W), (-L, W), 'SIDE'), Seg((-L, W), (-L, -W), 'LEFT')]
    q = [(hole / 2 * math.cos(a), hole / 2 * math.sin(a))
         for a in np.arange(4) * math.pi / 2]
    hd = [Seg(q[i], q[(i + 1) % 4], 'HOLE', (0.0, 0.0)) for i in range(4)]
    me = _ag(dis, hd, hole, h, h_hole_rel, thickness, nz, seed,
             {'case': 'strip'}, None)
    # iki uçta çekme (uç basıncı −σ); rijit mod: üç noktada en az bağ
    X = me.nodes
    from hrma.fea3d.mesh_primitives import Tet10Mesh
    from hrma.fea3d.model import Group

    def en(p):
        return np.array([int(np.argmin(np.linalg.norm(X - p, axis=1)))])
    gr = dict(me.groups, N_A=Group('node', en([-L, -W, 0])),
              N_B=Group('node', en([L, -W, 0])),
              N_C=Group('node', en([-L, W, 0])))
    me = Tet10Mesh(X, me.elems, gr, me.generator, me.params, me.info)
    m, r, f = _coz(me, material, [
        PressureLoad('r', 'F_PULL', -sigma), PressureLoad('l', 'F_LEFT',
                                                          -sigma)],
        (DisplacementBC('a', 'N_A', (0, 1, 2)),
         DisplacementBC('b', 'N_B', (1, 2)),
         DisplacementBC('c', 'N_C', (2,))), max_dof)
    _, aci, st, _ = _delik_kenari(me, f, ['N_HOLE'])
    net = sigma * width / (width - hole)
    return {'ktn': float(st.max() / net), 'angle_deg': float(
        aci[np.argmax(st)]), 'closed': howland_ktn(hole / width),
        'n_dof': m.n_dof}
