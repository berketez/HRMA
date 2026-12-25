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

V310 PARÇA-FEA ekleri: ``tilted_block`` (30° eğik delikte yerel yığılma) ve
``SteppedPlate`` (CAD'in 30 mm'lik galerili plakası: ``part_injector_plate``).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from functools import reduce

import numpy as np

from hrma.fea3d.cases_channel_wall import (MIN_ANGLE_DEG, CaseError, Seg,
                                           column_linearize, extrude,
                                           interpolate_columns, planar_mesh)
from hrma.fea3d.elements_tet10 import elasticity_matrix, von_mises
from hrma.fea3d.model import (DisplacementBC, Group, Material3D, MirrorSymmetry,
                              Model3D, ModelInputs, ModelMeta,
                              NodalForceLoad, PressureLoad,
                              Step)
from hrma.fea3d.recovery3d import nodal_patch2, recover_stresses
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
    sayısıdır (deliksiz doğrulama plakası). ``bore_radius_m`` > 0: ortasında
    tapayla kapalı delik (hibrit ateşleyici). Tapanın basınç yükü q·π·b²
    delik yüzüne eksenel kesme olarak girer, tapa kenarı TUTMAZ
    (``part_injector_plate.annular_plate_coefficient(plug=True)`` ile aynı
    kabul, temkinli)."""
    name: str
    radius_m: float
    thickness_m: float
    pressure_pa: float
    material: Material3D
    rings: tuple = ()
    sector_n: int = 8
    sources: tuple = ()
    bore_radius_m: float = 0.0

    def __post_init__(self):
        if not 0.0 <= self.bore_radius_m < self.radius_m:
            raise CaseError(f'orta delik yarıçapı {self.bore_radius_m!r}')
        for h in self.rings:
            if h.r + h.d / 2 >= self.radius_m:
                raise CaseError(f'{h}: delik plaka kenarını kesiyor')
            if self.bore_radius_m and h.r - h.d / 2 <= self.bore_radius_m:
                raise CaseError(f'{h}: delik orta deliği kesiyor')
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
        yol, r0 = [], p.bore_radius_m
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
    if p.bore_radius_m:
        dis.append(Seg(_pol(p.bore_radius_m, be), _pol(p.bore_radius_m, 0),
                       'BORE', (0.0, 0.0)))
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
    # (orta delikte merkez köşesi yoktur, köşeler diktir)
    pm = planar_mesh(halkalar, size, seed=seed, min_angle_deg=(
        MIN_ANGLE_DEG if p.bore_radius_m else min(
            MIN_ANGLE_DEG, 0.9 * math.degrees(be))))
    u = np.linspace(0.0, 1.0, nz + 1)
    if z_bias:
        u = 0.5 * (1 - np.cos(math.pi * u))
    return extrude(pm, p.thickness_m * u, params={
        'case': p.name, 'h': h, 'h_hole_rel': h_hole_rel, 'seed': seed,
        'rings': [[r.n, r.d, r.r] for r in p.rings]}, max_nodes=max_nodes)


def _tapa_yuku(p, m, mesh):
    """Tapanın basınç yükü (dilim payı q·b²·β/2) delik yüzünün düğümlerinde.

    Düğüm payları yüzün kendi tutarlı yükünden okunur: birim basıncın yük
    vektörü ∫N n dA'dır, radyal bileşeni düğümün alan payıdır."""
    from dataclasses import replace
    birim = replace(m, loads=(PressureLoad('dp', 'F_BORE', 1.0),))
    f = load_vector(birim, birim.steps[0]).reshape(-1, 3)
    k = np.asarray(mesh.groups['N_BORE'].ids)
    X = mesh.nodes[k]
    pay = np.einsum('ij,ij->i', f[k, :2], X[:, :2]) / np.hypot(X[:, 0],
                                                              X[:, 1])
    pay = np.where(np.abs(pay) > 1e-12 * np.abs(pay).max(), pay, 0.0)
    toplam = 0.5 * p.pressure_pa * p.bore_radius_m**2 * p.beta
    return k, toplam * pay / pay.sum()


def plate_model(p: PerforatedPlate, mesh, support='clamped') -> Model3D:
    """İki ayna düzlemi, z = 0 yüzünde basınç; orta delikte tapanın yükü.
    ``support``: 'clamped' ankastre kenar (u = 0), 'simple' dönebilen kenar
    (basıncın itelediği yüzün dış çemberi yalnız eksenel tutulu)."""
    m = _plate_model(p, mesh, support)
    if not p.bore_radius_m:
        return m
    from dataclasses import replace
    k, F = _tapa_yuku(p, m, mesh)
    gr, yuk = dict(m.groups), list(m.loads)
    # NodalForceLoad grubun her düğümüne aynı kuvveti koyar: eş paylılar bir
    # grupta toplanır.
    deger, sira = np.unique(np.round(F / np.abs(F).max(), 12),
                            return_inverse=True)
    for i, v in enumerate(deger):
        if v == 0.0:
            continue
        sec = np.ravel(sira) == i
        ad = f'N_PLUG_{i}'
        gr[ad] = Group('node', k[sec])
        yuk.append(NodalForceLoad(f'plug_{i}', ad, np.array(
            [0.0, 0.0, float(F[sec].mean())])))
    return replace(m, groups=gr, loads=tuple(yuk), steps=(Step(
        'load', 'static', tuple(y.name for y in yuk),
        ('displacement', 'stress', 'von_mises')),))


def _plate_model(p: PerforatedPlate, mesh, support='clamped') -> Model3D:
    be, gr = p.beta, mesh.groups
    if support == 'clamped':
        kenar = DisplacementBC('clamp', 'N_EDGE', (0, 1, 2))
    elif support == 'simple':
        ke = np.asarray(gr['N_EDGE'].ids)
        gr = dict(gr, N_SEAT=Group('node', ke[
            np.abs(mesh.nodes[ke, 2] - p.thickness_m) < 1e-9]))
        kenar = DisplacementBC('seat', 'N_SEAT', (2,))
    else:
        raise CaseError(f'bilinmeyen mesnet {support!r}')
    return Model3D(
        nodes=mesh.nodes, elements=mesh.elems, element_type='tet10',
        groups=gr, materials={'plate': p.material},
        sections={'E_BODY': 'plate'},
        steps=(Step('load', 'static', ('dp',),
                    ('displacement', 'stress', 'von_mises')),),
        meta=ModelMeta(None, None, None), inputs=ModelInputs(None),
        mesh_generator=mesh.generator, mesh_params=mesh.params,
        bcs=(kenar, DisplacementBC('sym0', 'N_SYM0', (1,))),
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
                method='auto', support='clamped') -> dict:
    """Çözüm + hüküm ölçüleri. ``summary``: gerilmeler [Pa]. Dönebilen
    kenarda (``support='simple'``) kenar momenti yoktur: ``edge_*`` ``None``."""
    m = plate_model(p, mesh, support)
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
    tutulu = support == 'clamped'
    o = {'support': support, 'edge_radial_bending_pa': sr if tutulu else None,
         'edge_mb_vm_pa': (sr * math.sqrt(1 - nu + nu**2) if tutulu
                           else None),
         'centre_w_m': float(np.max(np.abs(r.displacement[:, 2])))}
    if p.bore_radius_m:
        # Serbest kenar: orada M_r = 0, belirleyen teğet eğilmedir.
        o['bore_mb_vm_pa'] = float(mb[R <= p.bore_radius_m * (1 + 1e-6)]
                                   .max())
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
        # aynı tepe iki halkalı yamayla (yakınsaması bir mertebe hızlı)
        s2, _ = nodal_patch2(m.nodes, m.elements, f.gauss, f.gauss_xyz,
                             f.nodal, only=d)
        v2 = von_mises(s2[d])
        o['hole_peak_patch2_vm_pa'] = float(v2.max())
        o['hole_peak_patch2_xyz_m'] = mesh.nodes[d[np.argmax(v2)]].tolist()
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
    o['residual_rel'] = r.info['residual_rel']
    o['displacement_max_m'] = float(np.max(np.linalg.norm(r.displacement,
                                                          axis=1)))
    return {'summary': o, 'model': m, 'result': r, 'field': f,
            'membrane': M, 'bending': B, 'mb_vm': mb}


# ---------------------------------------------------------------------------
# Eğik delik (V310 PARÇA-FEA): tek delikte ve çiftte yerel yığılma
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class TiltedHole:
    """Eğik delik: yüzdeki merkez ``x`` [m], çap ``d`` (deliğe dik), eğim
    ``tilt_deg`` (+ → derine gittikçe +x'e kayar)."""
    x: float
    d: float
    tilt_deg: float = 0.0


def _egik_donusum(holes, x0, x1):
    """Düz delikli ağı eğik deliğe götüren eşleme (delik yüzünde TAM).

    Delik bandında x' = x_i + (x − x_i) sec θ + z tan θ: yarıçapı r olan
    daire kesiti, ekseni θ eğik r yarıçaplı silindirin yatay kesitine (yarı
    ekseni r sec θ olan elips) gider. Bantların arasında ve kenarlara doğru
    ağırlık düzgün azalır; dış yüzler yerinde kalır."""
    hs = sorted(holes, key=lambda h: h.x)
    uc = [(x0, x0)] + [(h.x - h.d / 2, h.x + h.d / 2) for h in hs] + [
        (x1, x1)]

    def f(X):
        x, z = X[:, 0], X[:, 2]
        kay = np.zeros_like(x)
        for i, h in enumerate(hs):
            a, b = uc[i + 1]
            w = np.where(x < a, np.clip((x - uc[i][1]) / (a - uc[i][1]), 0,
                                        1), np.clip((uc[i + 2][0] - x) / (
                                            uc[i + 2][0] - b), 0, 1))
            w = w * w * (3 - 2 * w)
            q = math.radians(h.tilt_deg)
            kay += w * ((1 / math.cos(q) - 1) * (x - h.x) + z * math.tan(q))
        Y = X.copy()
        Y[:, 0] += kay
        return Y
    return f


def tilted_block(holes, thickness, x0, x1, half_pitch, h, h_hole_rel=0.1,
                 nz=8, material=None, max_dof=None, seed=0,
                 keep_nodal=False) -> dict:
    """Eğik delikli blok, iki bağımsız uzak çekme (birim gerilme): σ_x (eğim
    düzleminde) ve σ_y. Yarım model: y = 0 ayna (delik eksen düzlemi), y =
    ``half_pitch`` serbest düzlem çekme yüzü. Dönüş, birim yük başına düğüm
    gerilmeleri; ``combine_block`` yerel gerilmeyle birleştirir.

    z = 0 deliğin çıktığı yüzdür; iki yüzde de köşe katı açısı 180°'den
    küçüktür → tepe SONLUDUR (yakınsaması testte ölçülür)."""
    mat = material or Material3D(E=2e11, nu=0.3, source='unit block')
    hs = sorted(holes, key=lambda q: q.x)
    dis, r0 = [], x0
    for q in hs:
        m, r = (q.x, 0.0), q.d / 2
        if not q.x - r > r0:
            raise CaseError('delikler üst üste ya da kenarı kesiyor')
        dis.append(Seg((r0, 0.0), (q.x - r, 0.0), 'SYM0'))
        dis.append(Seg((q.x - r, 0.0), (q.x, r), 'HOLE', m))
        dis.append(Seg((q.x, r), (q.x + r, 0.0), 'HOLE', m))
        r0 = q.x + r
    if not r0 < x1:
        raise CaseError('delik bloğun dışında')
    dis += [Seg((r0, 0.0), (x1, 0.0), 'SYM0'),
            Seg((x1, 0.0), (x1, half_pitch), 'XP'),
            Seg((x1, half_pitch), (x0, half_pitch), 'YP'),
            Seg((x0, half_pitch), (x0, 0.0), 'XM')]

    def size(x):
        s = np.full(x.shape[0], float(h))
        for q in hs:
            d = np.maximum(np.hypot(x[:, 0] - q.x, x[:, 1]) - q.d / 2, 0.0)
            s = np.minimum(s, h_hole_rel * q.d + 0.3 * d)
        # komşu iki deliğin arası derinde açılır: eşleme dik, eleman ince
        for q, w in zip(hs[:-1], hs[1:]):
            a_, b_ = q.x + q.d / 2, w.x - w.d / 2
            ara = np.maximum(np.maximum(a_ - x[:, 0], x[:, 0] - b_), 0.0)
            s = np.minimum(s, 0.25 * (b_ - a_) + 0.35 * ara)
        return s
    pm = planar_mesh([dis], size, seed=seed)
    u = 0.5 * (1 - np.cos(math.pi * np.linspace(0, 1, nz + 1)))
    me = extrude(pm, thickness * u, transform=_egik_donusum(hs, x0, x1),
                 params={'case': 'tilted_block', 'h': h, 'hr': h_hole_rel,
                         'holes': [[q.x, q.d, q.tilt_deg] for q in hs]})
    X = me.nodes

    def en(p):
        return Group('node', np.array([int(np.argmin(np.linalg.norm(
            X - np.asarray(p, float), axis=1)))]))
    gr = dict(me.groups, N_A=en((x0, 0, 0)), N_B=en((x1, 0, 0)))
    out = {'mesh': me, 'nodes': X, 'fields': {}, 'info': {}, 'nodal': {}}
    for ad, yuzler in (('x', ('XP', 'XM')), ('y', ('YP',))):
        m = Model3D(
            nodes=X, elements=me.elems, element_type='tet10', groups=gr,
            materials={'b': mat}, sections={'E_BODY': 'b'},
            steps=(Step('load', 'static', tuple('t' + y for y in yuzler),
                        ('displacement', 'stress')),),
            meta=ModelMeta(None, None, None), inputs=ModelInputs(None),
            mesh_generator=me.generator, mesh_params=me.params,
            bcs=(DisplacementBC('s', 'N_SYM0', (1,)),
                 DisplacementBC('a', 'N_A', (0, 2)),
                 DisplacementBC('b', 'N_B', (2,))),
            loads=tuple(PressureLoad('t' + y, 'F_' + y, -1e6)
                        for y in yuzler))
        r = solve_static(m, method='cg_jacobi', max_dof=max_dof)
        f = recover_stresses(X, me.elems, r.displacement, elasticity_matrix(
            mat.E, mat.nu)[None], np.zeros(m.n_elems, dtype=int),
            method='average')
        k = np.asarray(me.groups['N_HOLE'].ids)
        s2, _ = nodal_patch2(X, me.elems, f.gauss, f.gauss_xyz, f.nodal,
                             only=k)
        out['fields'][ad] = {'average': f.nodal[k] / 1e6, 'patch2': s2[k]
                             / 1e6}
        out['hole_nodes'] = k
        if keep_nodal:
            out['nodal'][ad] = f.nodal / 1e6
        out['info'][ad] = {'n_dof': m.n_dof, 'residual_rel': r.info[
            'residual_rel'], 'method': r.info['method']}
    return out


def combine_block(b, sx, sy, method='average') -> dict:
    """Yerel plaka gerilmesi (σ_x, σ_y) altında delikteki tepe: von Mises ve
    en büyük |asal|; ``k_vm`` anma von Mises'ine bölünmüş. Ortalama yöntemi:
    iki halkalı yama delik kenarının dik gradyanında h ≤ 0,03·d ister (0,11·d
    ağda tepeyi %15 düşük okudu, ölçüldü)."""
    S = sx * b['fields']['x'][method] + sy * b['fields']['y'][method]
    vm = von_mises(S)
    T = np.empty((len(S), 3, 3))
    for k, (i, j) in enumerate(((0, 0), (1, 1), (2, 2), (0, 1), (0, 2),
                                (1, 2))):
        T[:, i, j] = T[:, j, i] = S[:, k]
    w = np.abs(np.linalg.eigvalsh(T)).max(axis=1)
    i, j = int(np.argmax(vm)), int(np.argmax(w))
    anma = math.sqrt(sx**2 - sx * sy + sy**2)
    X = b['nodes'][b['hole_nodes']]
    return {'vm_max': float(vm[i]), 'principal_max': float(w[j]),
            'k_vm': float(vm[i] / anma), 'vm_xyz': X[i].tolist(),
            'principal_xyz': X[j].tolist()}


# ---------------------------------------------------------------------------
# 30 mm'lik kademeli plaka (part_injector_plate): eksenel simetrik dilim
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class SteppedPlate:
    """CAD'in enjektör plakası [SI]: (x, r) kesit çokgeni (galeriler kapak
    kaynağıyla kapalı), x = 0 manifold yüzü, x = t sıcak yüz."""
    name: str
    radius_m: float
    thickness_m: float
    bore_radius_m: float
    galleries: tuple          # (r_iç, r_dış, x0, x1) kapalı halka boşluklar
    rim_gallery: tuple        # (r_iç, x0, x1) ya da ()
    pressure_pa: float
    gallery_pressure_pa: float
    material: Material3D
    yield_pa: float
    program: dict = field(default_factory=dict)
    rings: tuple = ()         # (r, d, eğim, n, devre)


def stepped_plate_from_engine(results, case='start_shutdown', name='L01'):
    """``/calculate_liquid`` yanıtı → ``SteppedPlate`` (``design_plate``)."""
    from hrma.analysis.part_injector_plate import design_plate
    from hrma.analysis.part_manifold import Body, Missing, head_material
    from hrma.data.materials_db import get_material
    from hrma.export.assembly_full import _head_takes_jacket_material
    # Çizilen plakanın malzemesi: plan da aynı girdiyle kurar.
    b = Body(_head_takes_jacket_material(results), 'liquid')
    try:
        k = design_plate(b)
    except Missing as exc:
        raise CaseError(f'plaka tasarlanamadı: {exc}') from exc
    y = k['layout']
    if 'void_mm' not in y:
        raise CaseError('plakada galeri yok: bu vaka kademeli plaka içindir')
    v = k['cases'][case]
    anahtar = head_material(b)[0]
    m = get_material(anahtar)
    mm = 1e-3
    R, t = k['bore_mm'] / 2 * mm, k['thickness_mm'] * mm
    x0, x1 = y['cover_mm'] * mm, y['layer_mm'] * mm
    gal = [g for g in y['grooves']]
    kenar = [g for g in gal if g[1] * mm >= R * (1 - 1e-9)]
    ic = sorted((g[0] * mm, g[1] * mm, x0, x1) for g in gal
                if g[1] * mm < R * (1 - 1e-9))
    sf = v['safety_factor']
    return SteppedPlate(
        name, R, t, k['opening_mm'] / 2 * mm, tuple(ic),
        (kenar[0][0] * mm, x0, x1) if kenar else (), v['load_bar'] * 1e5,
        v['load_bar'] * 1e5, Material3D(
            E=float(m['elastic_modulus']), nu=float(m['poisson_ratio']),
            source=f'materials_db:{anahtar}'),
        v['yield_strength_MPa'] * 1e6,
        {'stress_pa': v['yield_strength_MPa'] * 1e6 / sf,
         'safety_factor': sf, 'target': v['target'],
         'efficiency': k['efficiency'], 'coefficient': k['coefficient'],
         'case': case, 'effective_thickness_m': t - x1},
        tuple((q['ring_r_mm'] * mm, q['d_mm'] * mm, q['incline_deg'],
               q['n'], q['circuit']) for q in y['rings']))


def stepped_plate_mesh(p: SteppedPlate, h, h_gallery=None, beta_deg=6.0,
                       n_beta=2, seed=0):
    """(x, r) kesiti → β açılı dilim (``extrude`` + silindirik eşleme)."""
    R, t, a = p.radius_m, p.thickness_m, p.bore_radius_m
    if h_gallery is None and not p.galleries:
        raise CaseError('galerisiz plakada h_gallery verilmeli')
    hg = h_gallery or (p.galleries[0][3] - p.galleries[0][2]) / 4
    kose = [((0.0, a), (t, a), 'BORE'), ((t, a), (t, R), 'HOT')]
    if p.rim_gallery:
        rg, x0, x1 = p.rim_gallery
        kose += [((t, R), (x1, R), 'RIM'), ((x1, R), (x1, rg), 'GALLERY'),
                 ((x1, rg), (x0, rg), 'GALLERY'),
                 ((x0, rg), (x0, R), 'GALLERY'), ((x0, R), (0.0, R), 'RIM')]
    else:
        kose += [((t, R), (0.0, R), 'RIM')]
    kose += [((0.0, R), (0.0, a), 'BACK')]
    halka = [[Seg(u, v, g) for u, v, g in kose]]
    kutu = []
    for r0, r1, x0, x1 in p.galleries:
        q = [(x0, r0), (x1, r0), (x1, r1), (x0, r1)]
        halka.append([Seg(q[i], q[(i + 1) % 4], 'GALLERY')
                      for i in range(4)])
        kutu.append((x0, x1, r0, r1))
    if p.rim_gallery:
        kutu.append((p.rim_gallery[1], p.rim_gallery[2], p.rim_gallery[0],
                     R))

    def size(X):
        s = np.full(X.shape[0], float(h))
        for x0, x1, r0, r1 in kutu:
            d = np.hypot(np.maximum(np.maximum(x0 - X[:, 0], X[:, 0] - x1),
                                    0), np.maximum(np.maximum(
                                        r0 - X[:, 1], X[:, 1] - r1), 0))
            s = np.minimum(s, hg + 0.35 * d)
        return np.minimum(s, 0.35 * X[:, 1] + 0.2 * a)
    pm = planar_mesh(halka, size, seed=seed)
    be = math.radians(beta_deg)

    def sil(X):
        return np.column_stack([X[:, 0], X[:, 1] * np.cos(X[:, 2]),
                                X[:, 1] * np.sin(X[:, 2])])
    return extrude(pm, np.linspace(0, be, n_beta + 1), transform=sil, params={
        'case': p.name, 'h': h, 'beta_deg': beta_deg})


def solve_stepped_plate(p: SteppedPlate, mesh, support='clamped',
                        max_dof=None) -> dict:
    """Plaka dilimi. ``support``: 'clamped' (CAD kabulü, programla aynı) ya
    da 'simple' (yalnız sıcak yüz kenarında eksenel tutulu: alt sınır).

    Delikler ağda YOKTUR: köprü zayıflaması programın verimiyle (aynı η)
    bölünerek, delik kenarı tepesi ``combine_block`` ile eklenir."""
    be = math.radians(mesh.params['beta_deg'])
    X = mesh.nodes
    r = np.hypot(X[:, 1], X[:, 2])
    gr = dict(mesh.groups)
    if support == 'clamped':
        bcs = [DisplacementBC('rim', 'N_RIM', (0, 1, 2))]
    elif support == 'simple':
        k = np.nonzero((np.abs(X[:, 0] - p.thickness_m) < 1e-9)
                       & (np.abs(r - p.radius_m) < 1e-9))[0]
        gr['N_EDGE'] = Group('node', k)
        bcs = [DisplacementBC('edge', 'N_EDGE', (0,))]
    else:
        raise CaseError(f'bilinmeyen mesnet {support!r}')
    yuk = (PressureLoad('back', 'F_BACK', p.pressure_pa),)
    if 'F_GALLERY' in gr:
        yuk += (PressureLoad('gal', 'F_GALLERY', p.gallery_pressure_pa),)
    # θ = 0 ve θ = β yüzleri: extrude'un Z0/Z1 yüzleri
    m = Model3D(
        nodes=X, elements=mesh.elems, element_type='tet10', groups=gr,
        materials={'plate': p.material}, sections={'E_BODY': 'plate'},
        steps=(Step('load', 'static', tuple(y.name for y in yuk),
                    ('displacement', 'stress')),),
        meta=ModelMeta(None, None, None), inputs=ModelInputs(None),
        mesh_generator=mesh.generator, mesh_params=mesh.params,
        bcs=tuple(bcs + [DisplacementBC('s0', 'N_Z0', (2,))]), loads=yuk,
        mpcs=(MirrorSymmetry('s1', 'N_Z1', np.zeros(3), np.array(
            [0.0, -math.sin(be), math.cos(be)])),))
    s = solve_static(m, max_dof=max_dof)
    f = recover_stresses(X, mesh.elems, s.displacement, elasticity_matrix(
        p.material.E, p.material.nu)[None], np.zeros(m.n_elems, dtype=int),
        method='average')
    sec = np.nonzero(np.abs(X[:, 2]) < 1e-12)[0]          # θ = 0: y = r
    N = f.nodal[sec]
    xx, rr = X[sec, 0], X[sec, 1]
    from scipy.interpolate import LinearNDInterpolator
    ara = LinearNDInterpolator(np.column_stack([xx, rr]) / p.thickness_m,
                               N[:, [1, 2, 0]])           # σ_r, σ_θ, σ_x
    t = p.thickness_m
    satir = []
    g, w = np.polynomial.legendre.leggauss(12)
    x1 = max([q[3] for q in p.galleries] + [p.rim_gallery[2]
                                            if p.rim_gallery else 0.0])
    for rq in np.linspace(p.bore_radius_m * 1.05, p.radius_m * 0.998, 60):
        x = x1 + (t - x1) * 0.5 * (g + 1)      # galerinin ardındaki tam et
        S = ara(np.column_stack([x, np.full_like(x, rq)]) / t)
        if not np.all(np.isfinite(S)):
            continue
        L = t - x1
        z = (x - x1) / L - 0.5
        M = np.tensordot(w / 2, S, 1)
        B = 12 * np.tensordot(w / 2 * z, S, 1) * 0.5   # yüzdeki eğilme payı
        for yer, q in (('hot', M + B), ('back', M - B)):
            vm = math.sqrt(max(q[0]**2 - q[0] * q[1] + q[1]**2, 0.0))
            satir.append({'r_m': float(rq), 'where': yer, 'sigma_r_pa':
                          float(q[0]), 'sigma_t_pa': float(q[1]),
                          'mb_vm_pa': vm})
    # Verim η yalnız delikli kuşakta uygulanır (en içteki halkanın yarım adım
    # içinden en dıştaki deliğin dışına); merkez ağzının ve ankastre kenarın
    # çevresinde orifis yoktur. Kenar köşesi TEKİLDİR: nokta değeri okunmaz,
    # kenar eğilmesi mesnet momentinden alınır (dünkü plaka vakasıyla aynı).
    eta = p.program['efficiency']
    P = p.program['stress_pa']
    if p.rings:
        r_en, _, _, n_en, _ = min(p.rings, key=lambda q: q[0])
        r_ic = r_en * (1 - math.pi / n_en)
        r_dis = max(q[0] + q[1] / 2 for q in p.rings)
    else:
        r_ic, r_dis = math.inf, 0.0
    son = max(r_dis, p.radius_m - (t - x1) / 4)
    satir = [q for q in satir if q['r_m'] <= son]
    if support == 'clamped':
        ke = np.asarray(mesh.groups['N_RIM'].ids)
        ke = ke[X[ke, 0] >= x1 - 1e-9]
        rk = np.hypot(X[ke, 1], X[ke, 2])
        Rr = np.einsum('ij,ij->i', s.reaction[ke, 1:], X[ke, 1:]) / rk
        L = t - x1
        en_ = p.radius_m * be
        N_ = float(Rr.sum()) / (en_ * L)
        M_ = 6 * float(np.sum(Rr * (X[ke, 0] - 0.5 * (x1 + t)))) / (
            en_ * L**2)
        nu = p.material.nu
        for yer, q in (('rim hot', N_ + M_), ('rim back', N_ - M_)):
            satir.append({'r_m': p.radius_m, 'where': yer, 'sigma_r_pa': q,
                          'sigma_t_pa': nu * q, 'mb_vm_pa': abs(q)
                          * math.sqrt(1 - nu + nu**2)})
    for q in satir:
        q['in_hole_band'] = bool(r_ic <= q['r_m'] <= r_dis)
        q['net_vm_pa'] = q['mb_vm_pa'] / (eta if q['in_hole_band'] else 1.0)
    en = max(satir, key=lambda q: q['net_vm_pa'])
    kus = [q for q in satir if q['in_hole_band']]
    ku = max(kus, key=lambda q: q['net_vm_pa']) if kus else None
    F = load_vector(m, m.steps[0]).reshape(-1, 3)[:, 0].sum()
    vmn = von_mises(f.nodal)
    o = {'support': support, 'net_max': en, 'profile': satir,
         'ligament_max': ku, 'program_stress_pa': P,
         'net_vs_program_pct': 100 * (en['net_vm_pa'] / P - 1),
         'yield_sf_net': p.yield_pa / en['net_vm_pa'],
         'deflection_m': float(s.displacement[:, 0].max()),
         'equilibrium_rel_error': abs(float(s.reaction[:, 0].sum()) / F + 1),
         'residual_rel': s.info['residual_rel'], 'n_dof': m.n_dof,
         'method': s.info['method'], 'gallery_corner_note':
         'sharp gallery corners are singular: nodal peak is not a verdict',
         'nodal_peak_pa': float(vmn.max())}
    return {'summary': o, 'model': m, 'result': s, 'field': f,
            'section_nodes': sec}


def plate_hole_peaks(p: SteppedPlate, summary, blocks) -> list:
    """Her halkada delik kenarı tepesi: yerel (σ_r, σ_θ) × eğik delik bloğu.

    ``blocks``: {eğim |derece|: ``tilted_block`` sonucu (birim d)}. Sıcak yüz
    değeri orifis çıkışında, arka yüz havşada okunur (aynı K; geometri
    benzer)."""
    out = []
    pr = summary['profile']
    for r, d, e, n, dev in p.rings:
        for yer in ('hot', 'back'):
            q = [s for s in pr if s['where'] == yer]
            rr = np.array([s['r_m'] for s in q])
            sr = float(np.interp(r, rr, [s['sigma_r_pa'] for s in q]))
            st = float(np.interp(r, rr, [s['sigma_t_pa'] for s in q]))
            sat = {'ring_r_m': r, 'circuit': dev, 'where': yer,
                   'sigma_r_pa': sr, 'sigma_t_pa': st}
            for a, b in blocks.items():
                sat[f'peak_{a}_pa'] = combine_block(b, sr, st)['vm_max']
            out.append(sat)
    return out


__all__ += ['TiltedHole', 'tilted_block', 'combine_block', 'SteppedPlate',
            'stepped_plate_from_engine', 'stepped_plate_mesh',
            'solve_stepped_plate', 'plate_hole_peaks']
