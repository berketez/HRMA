"""3B KANIT vakası: gimbal kulağı (V310 FEA3D-KANIT).

``gimbal_mount``ta kulak ölçüsü ve hükmü YOKTUR; ölçüler ve yatak / net kesit
hükmü ``part_gimbal`` + ``gimbal_hardware``dadır (``pin_joint_from_design``).
Bu vaka programın yük çıktısını (``mount_ring_loads``:
N = F cos δ, V = F sin δ) girdi ölçülü bir kulağa uygular ve delik kenarı
gerilmesini kapalı bağıntılarla karşılaştırır.

GEOMETRİ: yuvarlak uçlu düz kulak; genişlik W (uç yarıçapı W/2), kalınlık t,
delik d (uç yayıyla eş merkezli), delik merkezinden ankastre köke uzaklık L.
Eksen x: kökten uca; z: kalınlık.

YÜK: pimin deliğe basıncı kosinüs dağılımlıdır, p(φ) = p0 cos φ, |φ| ≤ 90°,
p0 = 4P/(π d t) (bileşkesi P; yatak basıncı kabulü). Temas ``solve_lug``da
ÇÖZÜLMEZ; ``solve_pin_joint`` aynı kulağı pimle birlikte aktif küme temasıyla
çözer (V310 PARÇA-FEA) ve kabulün payını verir: pim düz kalırsa ≈ 0, pim
eğilince yük kulağın iç kenarına yığılır. Yay ``n_arc`` parçaya bölünür, her
parçada düzgün basınç vardır.
Yük yönü ``angle_deg``: 0 → uca doğru çekme (net kesit), 180 → köke doğru
basma (gimbalde itki), ara açı → eksenel + yanal.

KAPALI BAĞINTILAR (kaynaklar işlevlerin notunda):
* ``howland_ktn``: delikli şerit, uzaktan çekme (yalnız doğrulama vakası;
  eğri uydurma). ``strip_exact_ktn``: aynı düzlem problemin kendi çözümü.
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
           'strip_exact_ktn', 'lug_ktn', 'lug_closed_form']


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


def strip_exact_ktn(d_over_w: float, half_length_over_w: float = 1.5,
                    n_terms: int = 32) -> dict:
    """Merkez delikli DİKDÖRTGEN şeridin düzlem gerilme çözümü: K_tn.

    ``howland_ktn`` 1930 çözümüne uydurulmuş bir eğridir ve kendi artığı
    d/W = 0,5'te %0,5 mertebesindedir; 3B ağ ondan daha doğrudur. Bu işlev
    aynı düzlem problemini (uçlarda düzgün σ, yanlar ve delik serbest) kendi
    çözer: Muskhelishvili karmaşık potansiyelleri

        φ(z) = Σ a_k z^(2k+1),  ψ(z) = Σ b_k z^(2k+1),  k = −n…n−1

    (çift simetri: gerçel katsayı, tek kuvvet), σ_x + σ_y = 4 Re φ',
    σ_y − σ_x + 2iτ = 2(z̄ φ'' + ψ'); sınır gerilmeleri en küçük kareler.
    Dönüş ``ktn``, ``residual`` (sınırda en büyük artık / σ) ve ``angle``."""
    if not 0 < d_over_w < 1:
        raise CaseError('0 < d/W < 1 olmalı')
    W, r, L = 0.5, d_over_w / 2, half_length_over_w     # W: yarı genişlik
    m = 2 * np.arange(-n_terms, n_terms) + 1
    olc = np.where(m > 0, math.hypot(L, W), r).astype(float)

    def alan(z, c):
        """(σx, σy, τ) satırları; c verilirse değerleri."""
        z = z[:, None]
        d1 = m * (z / olc) ** (m - 1) / olc
        d2 = m * (m - 1) * (z / olc) ** (m - 2) / olc**2
        t = 4 * d1.real                              # σx + σy (φ)
        f = 2 * np.conj(z) * d2                      # φ payı
        g = 2 * d1                                   # ψ payı
        sx = np.hstack([(t - f.real) / 2, -g.real / 2])
        sy = np.hstack([(t + f.real) / 2, g.real / 2])
        ta = np.hstack([f.imag / 2, g.imag / 2])
        return (sx, sy, ta) if c is None else (sx @ c, sy @ c, ta @ c)
    q = 0.5 * (1 - np.cos(np.linspace(0, math.pi, 400)))
    a = np.linspace(0, math.pi / 2, 300)
    h = r * np.exp(1j * a)
    A, b = [], []
    sx, _, ta = alan(L + 1j * W * q, None)           # uç: σx = 1, τ = 0
    A += [sx, ta]
    b += [np.ones(q.size), np.zeros(q.size)]
    _, sy, ta = alan(L * q + 1j * W, None)           # yan: σy = τ = 0
    A += [sy, ta]
    b += [np.zeros(2 * q.size)]
    sx, sy, ta = alan(h, None)                       # delik: çekme yok
    c, s_ = np.cos(a)[:, None], np.sin(a)[:, None]
    A += [sx * c + ta * s_, ta * c + sy * s_]
    b += [np.zeros(2 * a.size)]
    A, b = np.vstack(A), np.concatenate(b)
    bo = np.linalg.norm(A, axis=0)
    x = np.linalg.lstsq(A / bo, b, rcond=1e-14)[0] / bo
    sx, sy, ta = alan(h, x)
    st = sx * np.sin(a)**2 + sy * np.cos(a)**2 - 2 * ta * np.sin(a) \
        * np.cos(a)
    i = int(np.argmax(st))
    return {'ktn': float(st[i] * (1 - d_over_w)), 'angle_deg': float(
        np.degrees(a[i])), 'residual': float(np.max(np.abs(A @ x - b)))}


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
    n, aci, st, _ = _delik_kenari(me, f, ['N_HOLE'])
    net = sigma * width / (width - hole)
    from hrma.fea3d.recovery3d import nodal_patch2
    s2, _ = nodal_patch2(m.nodes, m.elements, f.gauss, f.gauss_xyz, f.nodal,
                         only=n)
    k = aci > 89.999
    k &= aci < 90.001
    z = m.nodes[n[k], 2]
    sira = np.argsort(z)
    th = s2[n[k]][sira, 0]                # x = 0'da teğet gerilme σ_xx
    # kalınlık ortalaması: kat başına Simpson (uç, orta, uç)
    dz = np.diff(z[sira])[::2] * 2
    ort = float(np.sum(dz * (th[:-2:2] + 4 * th[1:-1:2] + th[2::2]) / 6)
                / thickness)
    kesin = strip_exact_ktn(hole / width, half_length / width)
    return {'ktn': float(st.max() / net), 'angle_deg': float(
        aci[np.argmax(st)]), 'closed': howland_ktn(hole / width),
        'ktn_thickness_mean': ort / net, 'ktn_mid': float(
            th[len(th) // 2] / net), 'ktn_face': float(th[0] / net),
        'exact_plane_stress': kesin['ktn'],
        'exact_residual': kesin['residual'], 'n_dof': m.n_dof}


# ---------------------------------------------------------------------------
# Pim teması (V310 PARÇA-FEA): kulak + pim, aktif küme
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class PinJoint:
    """Dış kulak + pim [SI]. ``part_gimbal`` ölçüleri: kulak genişliği,
    dış kulak eti, pim çapı, pim ekseninin plakaya yüksekliği, kulaklar arası
    boşluk, iç kulak eti. ``load_n`` DIŞ KULAĞA düşen yük (pim başına yükün
    yarısı). ``clearance_m`` çapsal boşluk (girdi; tasarımda yoktur)."""
    name: str
    width_m: float
    outer_m: float
    pin_m: float
    height_m: float
    gap_m: float
    inner_m: float
    load_n: float
    material: Material3D
    yield_pa: float
    clearance_m: float = 0.0
    toward_root: bool = True


def pin_joint_from_design(g: dict, name='gimbal') -> PinJoint:
    """``part_gimbal.design_gimbal`` sonucu → dış kulak + pim. Yük: pivot
    tepkisi / 2 pim / 2 dış kulak (tasarımın kendi paylaşımı)."""
    if g.get('status') != 'computed':
        raise CaseError(f"gimbal hesaplanmadı: {g.get('reason')}")
    from hrma.data.materials_db import get_material
    m = get_material(g['material'])
    r = max(q['pivot_reaction_N'] for q in g['hardware']['load_cases'])
    mm = 1e-3
    return PinJoint(
        name, g['lug_width_mm'] * mm, g['outer_mm'] * mm, g['pin_mm'] * mm,
        g['pivot_height_mm'] * mm, g['gap_mm'] * mm, g['inner_mm'] * mm,
        r / 4.0, Material3D(E=float(m['elastic_modulus']), nu=float(
            m['poisson_ratio']), source=f"materials_db:{g['material']}"),
        g['yield_mpa'] * 1e6)


def pin_joint_model(k: PinJoint, h_hole_rel=0.09, h=None, nz=4, n_arc=16,
                    pin_bending=True):
    """Yarım model (y ≥ 0): kulak 0 ≤ z ≤ t1, pim 0 ≤ z ≤ t1 + g + t2/2;
    z = son yüz birleşimin orta düzlemidir (u_z = 0). ``pin_bending=False``:
    pim yalnız kulak boyundadır ve yük pime düzgün hacim kuvvetiyle verilir
    (pim eğilmez; temas dağılımının payını pim eğilmesinden ayırır). Pim ve
    delik ağı delik yüzünde DÜĞÜM DÜĞÜME eşleşir (aynı yay noktaları)."""
    from hrma.fea3d.model import GapPairs, Group
    r, R, L = k.pin_m / 2, k.width_m / 2, k.height_m
    h = h or k.width_m / 8
    a = np.linspace(0.0, math.pi, n_arc + 1)
    q = [(r * math.cos(x), r * math.sin(x)) for x in a]
    q[0], q[-1] = (r, 0.0), (-r, 0.0)
    if n_arc % 2 == 0:
        q[n_arc // 2] = (0.0, r)

    def size(x):
        u = np.abs(np.linalg.norm(x, axis=1) - r)
        return np.minimum(h, h_hole_rel * k.pin_m + 0.35 * u)
    kulak = planar_mesh([
        [Seg((-L, 0.0), (-r, 0.0), 'SYM')]
        + [Seg(q[i + 1], q[i], f'H{i}', (0.0, 0.0))
           for i in range(n_arc - 1, -1, -1)]
        + [Seg((r, 0.0), (R, 0.0), 'SYM'), Seg((R, 0.0), (0.0, R), 'TIP',
                                               (0.0, 0.0)),
           Seg((0.0, R), (-L, R), 'SIDE'), Seg((-L, R), (-L, 0.0), 'ROOT')]
    ], size)
    pim = planar_mesh([[Seg(q[i], q[i + 1], f'P{i}', (0.0, 0.0))
                        for i in range(n_arc)]
                       + [Seg((-r, 0.0), (r, 0.0), 'PSYM')]], size)
    u = np.linspace(0.0, k.outer_m, nz + 1)
    ng, n2 = 1, max(2, nz // 2)
    z_p = u if not pin_bending else np.concatenate([
        u, k.outer_m + k.gap_m * np.arange(1, ng + 1) / ng,
        k.outer_m + k.gap_m + k.inner_m / 2 * np.arange(1, n2 + 1) / n2])
    A = extrude(kulak, u, params={'case': k.name})
    B = extrude(pim, z_p, layer_tags=tuple(f'P{i}' for i in range(n_arc)))
    nA, eA = len(A.nodes), len(A.elems)
    X = np.vstack([A.nodes, B.nodes])
    E = np.vstack([A.elems, B.elems + nA])

    def kay(g):
        i = np.asarray(g.ids)
        if g.kind == 'node':
            return Group('node', i + nA)
        if g.kind == 'element':
            return Group('element', i + eA)
        return Group('face', i + np.array([eA, 0]))
    gr = {'L_' + a_: g for a_, g in A.groups.items()}
    gr.update({'P_' + a_: kay(g) for a_, g in B.groups.items()})
    # eşleşme
    dA = np.unique(np.concatenate([A.groups[f'N_H{i}'].ids
                                   for i in range(n_arc)]))
    dB = np.unique(np.concatenate([B.groups[f'N_P{i}'].ids
                                   for i in range(n_arc)]))
    dB = dB[B.nodes[dB, 2] <= k.outer_m * (1 + 1e-9)]
    from scipy.spatial import cKDTree
    d, j = cKDTree(B.nodes[dB]).query(A.nodes[dA])
    if d.max() > 1e-7 * k.pin_m or len(np.unique(j)) != len(dA):
        raise CaseError(f'pim ile delik düğümleri eşleşmedi ({d.max():.2e})')
    dBe = dB[j]
    er = A.nodes[dA].copy()
    er[:, 2] = 0.0
    er /= np.linalg.norm(er, axis=1)[:, None]
    yon = -1.0 if k.toward_root else 1.0
    g0 = 0.5 * k.clearance_m * (1.0 - yon * er[:, 0])
    g0[g0 < 1e-15] = 0.0
    # Bileşke dış kulağın yükünün yarısıdır (yarım model). İç kulağın pime
    # bastığı kosinüs basıncı p0 cos φ; p0 = 2F/(π r w), ağın gerçek yüzüyle
    # bileşke tam tutsun diye sonda bir çarpanla düzeltilir.
    yuk = []
    if pin_bending:
        w = k.inner_m / 2
        p0 = 2.0 * k.load_n / (math.pi * r * w)
        parca = []
        for i in range(n_arc):
            a0, a1 = a[i], a[i + 1]
            c = -yon * (math.sin(a1) - math.sin(a0)) / (a1 - a0)
            if c > 1e-12:
                parca += [(i, kt, c) for kt in range(nz + ng, nz + ng + n2)]
        from hrma.fea3d.assembly3d import pressure_load
        F = sum(pressure_load(X, E, gr[f'P_F_P{i}__{kt}'].ids, p0 * c)
                for i, kt, c in parca).reshape(-1, 3)[:, 0].sum()
        duz = 0.5 * k.load_n / abs(float(F))
        yuk = [PressureLoad(f'in{i}_{kt}', f'P_F_P{i}__{kt}', p0 * c * duz)
               for i, kt, c in parca]
    else:
        from hrma.fea3d.elements_tet10 import element_volumes
        from hrma.fea3d.model import BodyForceLoad
        V = float(element_volumes(X[E[eA:]]).sum())
        yuk = [BodyForceLoad('govde', 'P_E_BODY',
                             (yon * 0.5 * k.load_n / V, 0.0, 0.0))]
    m = Model3D(
        nodes=X, elements=E, element_type='tet10', groups=gr,
        materials={'lug': k.material}, sections={'L_E_BODY': 'lug',
                                                 'P_E_BODY': 'lug'},
        steps=(Step('load', 'static', tuple(y.name for y in yuk),
                    ('displacement', 'stress', 'von_mises'), True),),
        meta=ModelMeta(None, None, None), inputs=ModelInputs(None),
        mesh_generator='hrma.fea3d.cases_gimbal.pin_joint_model',
        mesh_params={'case': k.name, 'h_hole_rel': h_hole_rel, 'nz': nz,
                     'pin_bending': pin_bending},
        bcs=(DisplacementBC('root', 'L_N_ROOT', (0, 1, 2)),
             DisplacementBC('ls', 'L_N_SYM', (1,)),
             DisplacementBC('ps', 'P_N_PSYM', (1,)),
             DisplacementBC('mid', 'P_N_Z1', (2,))) + (
                 () if pin_bending else (
                     DisplacementBC('mid0', 'P_N_Z0', (2,)),)),
        loads=tuple(yuk),
        gaps=(GapPairs('pin', np.column_stack([dBe + nA, dA]), er, g0),))
    return m, {'lug_nodes': nA, 'hole': dA, 'er': er, 'yon': yon}


def solve_pin_joint(k: PinJoint, max_dof=None, **ag) -> dict:
    """Temaslı çözüm. ``summary``: delik kenarı tepeleri [Pa], temas yayı."""
    m, b = pin_joint_model(k, **ag)
    r = solve_static(m, max_dof=max_dof)
    f = recover_stresses(
        m.nodes, m.elements, r.displacement, elasticity_matrix(
            k.material.E, k.material.nu)[None], np.zeros(m.n_elems,
                                                         dtype=int),
        method='average')
    n = b['hole']
    S, er = f.nodal[n], b['er']
    et = np.column_stack([-er[:, 1], er[:, 0]])
    st = S[:, 0] * et[:, 0]**2 + S[:, 1] * et[:, 1]**2 + 2 * S[:, 3] \
        * et[:, 0] * et[:, 1]
    vm = von_mises(S)
    aci = np.degrees(np.arctan2(er[:, 1], b['yon'] * er[:, 0]))
    c = r.info['contact']['pin']
    F = load_vector(m, m.steps[0]).reshape(-1, 3).sum(axis=0)
    Fc = (c['force'][:, None] * er).sum(axis=0)
    i, j = int(np.argmax(vm)), int(np.argmax(st))
    net = k.load_n / ((k.width_m - k.pin_m) * k.outer_m)
    # Yatak basıncının kulak eti boyunca yığılması: temas kuvvetinin iç
    # çeyrekteki payı / düzgün dağılımın payı (0,25). Kenar tepesi (temas
    # kenarı) ağla büyür; bu oran büyümez.
    zz = m.nodes[n, 2] / k.outer_m
    agir = c['force'] * er[:, 0]
    pay = float(agir[zz > 0.75 + 1e-9].sum() + 0.5 * agir[
        np.abs(zz - 0.75) <= 1e-9].sum()) / float(agir.sum())
    o = {'bearing_inner_quarter_share': pay,
         'bearing_inner_quarter_pa': pay / 0.25 * k.load_n / (
             k.pin_m * k.outer_m),
         'hole_vm_max_pa': float(vm[i]), 'hole_vm_angle_deg': float(aci[i]),
         'hole_vm_z_over_t': float(m.nodes[n[i], 2] / k.outer_m),
         'hole_hoop_max_pa': float(st[j]),
         'hole_hoop_angle_deg': float(aci[j]),
         'hole_hoop_z_over_t': float(m.nodes[n[j], 2] / k.outer_m),
         'net_nominal_pa': net, 'bearing_nominal_pa': k.load_n / (
             k.pin_m * k.outer_m),
         'kt_hoop': float(st[j] / net), 'kt_vm': float(vm[i] / net),
         'contact_half_angle_deg': float(np.max(aci[c['active']]))
         if c['active'].any() else 0.0,
         'min_contact_force_n': float(c['force'].min()),
         'min_gap_m': float(c['gap'].min()),
         'contact_resultant_rel_error': float(abs(Fc[0] / F[0]) - 1.0),
         'applied_rel_error': float(abs(F[0]) / (0.5 * k.load_n) - 1.0),
         'iterations': r.info['contact_iterations'], 'n_dof': m.n_dof,
         'method': r.info['method'], 'residual_rel': r.info['residual_rel'],
         'yield_sf_peak': k.yield_pa / float(vm[i])}
    return {'summary': o, 'model': m, 'result': r, 'field': f, 'info': b,
            'hoop': st, 'vm': vm, 'angle': aci}


__all__ += ['PinJoint', 'pin_joint_from_design', 'pin_joint_model',
            'solve_pin_joint']
