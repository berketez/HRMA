"""3B KANIT vakası: delikli enjektör plakası (V310 FEA3D-KANIT).

Soru: programın eşdeğer plaka formülü (``injector_plate_structural``:
Roark Tablo 11.2 durum 10b kenar gerilmesi 0,75·q·a²/t², ASME PG-52 kare
adımlı ligament verimine bölünür) delikleri gerçekten delinmiş plakaya göre
güvenli tarafta mı?

GEOMETRİ: ankastre daire plaka (a, t), eşmerkezli delik halkaları (n, d, r);
her halkanın bir deliği θ = 0'dadır. Halka sayılarının ortak böleni g ile
çözüm bölgesi θ ∈ [0, π/g] dilimidir (iki yanda ayna). Delikler plakaya dik
ve düz alınır (gerçek yüzde eğik ve kademelidir — beyanlı). Yük: delikler
dışında kalan yüzde düzgün basınç farkı; delik cidarındaki basınç yazılmaz
(beyanlı). Ağ: ``cases_channel_wall`` (kesit üçgenleri + çekme).

ÇIKTI: kalınlık boyunca zar + eğilme (``column_linearize``):
* ``edge``: ankastre kenar momentinden σ_r = 6M/t² ve σ_θ = ν σ_r ile von
  Mises (moment mesnet tepkisinden; kenarda delik yoktur),
* ``ligaments``: komşu delikler arasındaki her köprüde, köprü boyunca
  ORTALAMASI alınmış zar + eğilme (statik dayanım ölçüsü),
* ``hole_peak``: delik kenarındaki en büyük nokta von Mises (yığılma dahil;
  yorulma ölçüsü, hükme girmez).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import reduce

import numpy as np

from hrma.fea3d.cases_channel_wall import (MIN_ANGLE_DEG, CaseError, Seg,
                                           column_linearize, extrude,
                                           interpolate_columns, planar_mesh)
from hrma.fea3d.elements_tet10 import elasticity_matrix, von_mises
from hrma.fea3d.model import (DisplacementBC, Material3D, MirrorSymmetry,
                              Model3D, ModelInputs, ModelMeta, PressureLoad,
                              Step)
from hrma.fea3d.recovery3d import recover_stresses
from hrma.fea3d.solve3d import load_vector, solve_static

__all__ = ['HoleRing', 'PerforatedPlate', 'plate_mesh', 'plate_model',
           'solve_plate', 'program_plate_stress']


@dataclass(frozen=True)
class HoleRing:
    """Delik halkası: ``n`` delik, çap ``d`` [m], halka yarıçapı ``r`` [m]."""
    n: int
    d: float
    r: float


@dataclass(frozen=True)
class PerforatedPlate:
    """Ankastre delikli plaka [SI]. ``rings`` boşsa ``sector_n`` dilim
    sayısıdır (deliksiz doğrulama plakası)."""
    name: str
    radius_m: float
    thickness_m: float
    pressure_pa: float
    material: Material3D
    rings: tuple = ()
    sector_n: int = 8
    sources: tuple = ()

    def __post_init__(self):
        for h in self.rings:
            if h.r + h.d / 2 >= self.radius_m:
                raise CaseError(f'{h}: delik plaka kenarını kesiyor')
        rs = sorted(self.rings, key=lambda h: h.r)
        object.__setattr__(self, 'rings', tuple(rs))

    @property
    def g(self):
        return reduce(math.gcd, [h.n for h in self.rings]) if self.rings \
            else self.sector_n

    @property
    def beta(self):
        return math.pi / self.g

    def holes(self):
        """Dilimdeki delikler: (halka, açı, tür) — tür 0: θ = 0'da yarım,
        1: içeride tam, 2: θ = β'da yarım."""
        out = []
        for i, h in enumerate(self.rings):
            adim = 2 * math.pi / h.n
            k = 0
            while k * adim <= self.beta * (1 + 1e-9):
                a = k * adim
                tur = 0 if k == 0 else (
                    2 if abs(a - self.beta) < 1e-9 * self.beta else 1)
                out.append((i, a, tur))
                k += 1
        return out


def _pol(r, a):
    return (r * math.cos(a), r * math.sin(a))


def plate_mesh(p: PerforatedPlate, h: float, h_hole_rel: float = 0.26,
               nz: int = 4, seed: int = 0, z_bias: bool = True,
               max_nodes=None):
    """Dilim ağı. ``h`` genel boyut [m]; delik çevresinde ``h_hole_rel``·d.
    ``z_bias``: kalınlık katları yüzeylere doğru sıklaşır (kosinüs)."""
    be, a = p.beta, p.radius_m
    delik = p.holes()
    dis = []
    for tur, aci in ((0, 0.0), (2, be)):
        ss = sorted(((p.rings[i].r, p.rings[i].d / 2) for i, _, t in delik
                     if t == tur))
        yol, r0 = [], 0.0
        yon = np.array([math.cos(aci), math.sin(aci)])
        # dilimin içine bakan dik yön
        ic = np.array([-math.sin(aci), math.cos(aci)]) * (1 if tur == 0
                                                          else -1)
        et = 'SYM0' if tur == 0 else 'SYMB'
        for r, rh in ss:
            m = tuple(r * yon)
            yol.append(Seg(tuple(r0 * yon), tuple((r - rh) * yon), et))
            tepe = tuple(r * yon + rh * ic)
            yol.append(Seg(tuple((r - rh) * yon), tepe, 'HOLE', m))
            yol.append(Seg(tepe, tuple((r + rh) * yon), 'HOLE', m))
            r0 = r + rh
        yol.append(Seg(tuple(r0 * yon), tuple(a * yon), et))
        if tur == 0:
            dis += yol + [Seg(_pol(a, 0), _pol(a, be), 'EDGE', (0.0, 0.0))]
        else:
            dis += [Seg(s.p1, s.p0, s.tag, s.center) for s in yol[::-1]]
    halkalar = [dis]
    for i, ac, t in delik:
        if t == 1:
            m = np.array(_pol(p.rings[i].r, ac))
            rh = p.rings[i].d / 2
            q = [tuple(m + rh * np.array(v)) for v in (
                (1, 0), (0, 1), (-1, 0), (0, -1))]
            halkalar.append([Seg(q[k], q[(k + 1) % 4], 'HOLE', tuple(m))
                             for k in range(4)])
    mk = np.array([_pol(p.rings[i].r, ac) for i, ac, _ in delik]
                  ).reshape(-1, 2)
    rd = np.array([p.rings[i].d / 2 for i, _, _ in delik])

    def size(x):
        s = np.full(x.shape[0], float(h))
        for c, rh in zip(mk, rd):
            d = np.maximum(np.linalg.norm(x - c, axis=1) - rh, 0.0)
            s = np.minimum(s, h_hole_rel * 2 * rh + 0.35 * d)
        return s
    # dilimin merkezdeki köşesi zaten β'dır; açı kapısı ona göre gevşer
    pm = planar_mesh(halkalar, size, seed=seed, min_angle_deg=min(
        MIN_ANGLE_DEG, 0.9 * math.degrees(be)))
    u = np.linspace(0.0, 1.0, nz + 1)
    if z_bias:
        u = 0.5 * (1 - np.cos(math.pi * u))
    return extrude(pm, p.thickness_m * u, params={
        'case': p.name, 'h': h, 'h_hole_rel': h_hole_rel, 'seed': seed,
        'rings': [[r.n, r.d, r.r] for r in p.rings]}, max_nodes=max_nodes)


def plate_model(p: PerforatedPlate, mesh) -> Model3D:
    """Ankastre kenar (u = 0), iki ayna düzlemi, z = 0 yüzünde basınç."""
    be = p.beta
    return Model3D(
        nodes=mesh.nodes, elements=mesh.elems, element_type='tet10',
        groups=mesh.groups, materials={'plate': p.material},
        sections={'E_BODY': 'plate'},
        steps=(Step('load', 'static', ('dp',),
                    ('displacement', 'stress', 'von_mises')),),
        meta=ModelMeta(None, None, None), inputs=ModelInputs(None),
        mesh_generator=mesh.generator, mesh_params=mesh.params,
        bcs=(DisplacementBC('clamp', 'N_EDGE', (0, 1, 2)),
             DisplacementBC('sym0', 'N_SYM0', (1,))),
        loads=(PressureLoad('dp', 'F_Z0', p.pressure_pa),),
        mpcs=(MirrorSymmetry('symb', 'N_SYMB', np.zeros(3), np.array(
            [-math.sin(be), math.cos(be), 0.0])),))


def program_plate_stress(p: PerforatedPlate) -> dict:
    """Programın ``injector_plate_structural``'ı bu plakayla (en büyük delik
    çapı, toplam delik sayısı — sıvı sayfanın kuralı)."""
    from hrma.engines.injector_design import injector_plate_structural
    n = sum(h.n for h in p.rings)
    d = max((h.d for h in p.rings), default=0.0)
    # akma yalnız SF'yi ölçekler; gerilme malzemeden bağımsızdır
    r = injector_plate_structural(
        p.pressure_pa / 1e5, 2 * p.radius_m,
        {'yield_strength': 1e9, 'name': 'stress only'},
        plate_thickness_m=p.thickness_m, n_holes=n, hole_diameter_m=d)
    if r['status'] != 'analyzed':
        raise CaseError(f"program plakayı değerlendirmiyor: {r['reason']}")
    eta = r['ligament_efficiency']
    s = 0.75 * p.pressure_pa * (p.radius_m / p.thickness_m)**2
    return {'stress_pa': r['bending_stress_MPa'] * 1e6, 'solid_edge_pa': s,
            'ligament_efficiency': eta, 'n_holes': n, 'hole_diameter_m': d}


def _kopruler(p):
    """Komşu delik kenarları arasındaki köprüler: (ad, uç0, uç1, yarım).
    ``yarım``: köprü ayna düzleminde ikiye bölünür (öbür delik görüntüdür);
    uç1 düzlemdeki orta noktadır."""
    dl = p.holes()
    mk = [np.array(_pol(p.rings[i].r, a)) for i, a, _ in dl]
    rh = [p.rings[i].d / 2 for i, _, _ in dl]
    out = []
    n = len(dl)
    for i in range(n):
        for j in range(i + 1, n):
            v = mk[j] - mk[i]
            L = float(np.linalg.norm(v))
            araya = any(k not in (i, j) and np.linalg.norm(
                mk[k] - 0.5 * (mk[i] + mk[j])) < 0.5 * L for k in range(n))
            if araya:
                continue                     # Gabriel komşusu değil
            u = v / L
            out.append((f'{dl[i][0]}-{dl[j][0]}@{math.degrees(dl[i][1]):.1f}'
                        f'/{math.degrees(dl[j][1]):.1f}',
                        mk[i] + rh[i] * u, mk[j] - rh[j] * u, False))
    for i, (k, a, tur) in enumerate(dl):
        for duz, ayna in ((0.0, -a), (p.beta, 2 * p.beta - a)):
            if abs(ayna - a) < 1e-12 or abs(ayna - a) > \
                    2 * math.pi / p.rings[k].n * 1.01:
                continue                      # düzlemde ya da komşu değil
            m2 = np.array(_pol(p.rings[k].r, ayna))
            orta = 0.5 * (mk[i] + m2)
            u = (m2 - mk[i]) / np.linalg.norm(m2 - mk[i])
            out.append((f'{k}-{k}@{math.degrees(a):.1f}/ayna', mk[i]
                        + rh[i] * u, orta * (1 - 1e-9), True))
    return out


def _ayna_ortalamasi(s, u):
    """Voigt [xx, yy, zz, xy, xz, yz] ile u'ya dik düzlemdeki aynasının
    ortalaması."""
    u = np.append(np.asarray(u, float) / np.linalg.norm(u), 0.0)
    T = np.array([[s[0], s[3], s[4]], [s[3], s[1], s[5]], [s[4], s[5],
                                                          s[2]]])
    H = np.eye(3) - 2 * np.outer(u, u)
    T = 0.5 * (T + H @ T @ H)
    return np.array([T[0, 0], T[1, 1], T[2, 2], T[0, 1], T[0, 2], T[1, 2]])


def solve_plate(p: PerforatedPlate, mesh, max_dof=None,
                method='auto') -> dict:
    """Çözüm + hüküm ölçüleri. ``summary``: gerilmeler [Pa]."""
    m = plate_model(p, mesh)
    r = solve_static(m, method=method, max_dof=max_dof)
    D = elasticity_matrix(p.material.E, p.material.nu)[None]
    f = recover_stresses(m.nodes, m.elements, r.displacement, D,
                         np.zeros(m.n_elems, dtype=int), method='average')
    M, B = column_linearize(mesh, f.nodal)
    mb = np.maximum(von_mises(M + B), von_mises(M - B))
    sut = mesh.info['_columns']
    XY = mesh.nodes[sut[:, 0], :2]
    R = np.hypot(XY[:, 0], XY[:, 1])
    vm = von_mises(f.nodal)
    # Ankastre kenar köşesinde 3B gerilme TEKİLDİR (nokta değeri ağla büyür);
    # kenar momenti mesnet tepkisinden alınır: M_r = Σ R_r (z − t/2) / (aβ).
    ke = np.asarray(mesh.groups['N_EDGE'].ids)
    X = mesh.nodes[ke]
    Rr = np.einsum('ij,ij->i', r.reaction[ke, :2], X[:, :2]) / p.radius_m
    t = p.thickness_m
    Mr = abs(float(np.sum(Rr * (X[:, 2] - t / 2)))) / (p.radius_m * p.beta)
    sr = 6.0 * Mr / t**2
    nu = p.material.nu
    o = {'edge_radial_bending_pa': sr,
         'edge_mb_vm_pa': sr * math.sqrt(1 - nu + nu**2),
         'centre_w_m': float(np.max(np.abs(r.displacement[:, 2])))}
    if p.rings:
        bag = []
        g, w = np.polynomial.legendre.leggauss(8)
        for ad, a, b, yarim in _kopruler(p):
            q = a + (0.5 * (g + 1))[:, None] * (b - a)
            MM = np.tensordot(w / 2, interpolate_columns(mesh, M, q), 1)
            BB = np.tensordot(w / 2, interpolate_columns(mesh, B, q), 1)
            if yarim:              # öbür yarı aynadır: τ_uv, τ_uz sıfırlanır
                MM, BB = _ayna_ortalamasi(MM, b - a), _ayna_ortalamasi(
                    BB, b - a)
            bag.append({'name': ad, 'length_m': float(np.linalg.norm(b - a)),
                        'mb_vm_pa': float(max(
                            von_mises((MM + BB)[None])[0],
                            von_mises((MM - BB)[None])[0]))})
        o['ligaments'] = bag
        en = max(bag, key=lambda x: x['mb_vm_pa'])
        o['ligament_max'] = en
        d = mesh.groups['N_HOLE'].ids
        i = d[np.argmax(vm[d])]
        o['hole_peak_vm_pa'] = float(vm[i])
        o['hole_peak_xyz_m'] = mesh.nodes[i].tolist()
    else:
        i = int(np.argmin(R))
        o['centre_bending_pa'] = float(np.abs(B[i, 0]))
    # kuvvet dengesi: ankastre kenarın z tepkisi ⟷ uygulanan basınç yükü
    F = float(load_vector(m, m.steps[0])[2::3].sum())
    o['equilibrium_rel_error'] = abs(float(r.reaction[:, 2].sum()) / F + 1.0)
    o['applied_force_n'] = F
    o['mesh'] = {'n_dof': m.n_dof, 'n_nodes': m.n_nodes,
                 **{k: v for k, v in mesh.info.items() if k[0] != '_'}}
    o['method'] = r.info['method']
    o['displacement_max_m'] = float(np.max(np.linalg.norm(r.displacement,
                                                          axis=1)))
    return {'summary': o, 'model': m, 'result': r, 'field': f,
            'membrane': M, 'bending': B, 'mb_vm': mb}
