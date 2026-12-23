"""Motor montajının doğal frekansları ve etkin kütlesi (MD-2; V35).

Girdi: ``mesh_gmsh.mesh_revolved`` ağı (AYNI STEP'in parçaları, ara yüzlerde
ortak düğüm). Çözücü: ``modal3d.solve_modal`` (kaydırmalı Lanczos + Sturm
tamlık sayımı). Bu modül üç şeyi ekler: bağlantı durumu, mesnet, simetri.

BAĞLANTI RİJİTLİĞİ — İKİ UÇ
---------------------------
Ön yüklü bir eklemin gerçek rijitliği bilinmiyor (yüzey, ön yük, sızdırmazlık).
Uydurma yay sayısı YOK; iki uç hesaplanır:

* ``bonded``: temas eden bütün yüzler yapışık (kaynak gibi);
* ``bolt_only``: her sökülebilir ara yüz yalnız ``Joint.kind``'ın izin
  verdiği düğümlerde tutulur: ``bolted`` → cıvata ekseninden
  ``zone_radius_m`` içindekiler (rondela yarıçapı), ``open`` → hiçbiri,
  ``seat`` → hepsi (ön yükle bastırılan oturma yüzü), ``weld`` → hepsi.

Ağ iki uçta aynıdır; tutulan yerde düğüm ORTAK, bırakılan yerde KOPYADIR.
``bolt_only`` deneme uzayı ``bonded`` uzayını içerir ve kütle/rijitlik
biçimleri aynıdır → Rayleigh–Courant min-maks ilkesi: her sırada
f_i(bolt_only) ≤ f_i(bonded). Kapı bunu sayıyla da denetler. Gerçek değerin
bandın içinde kalması KANITLI DEĞİLDİR: cıvata gövdesinin esnemesi, yüz
pürüzü ve temas açılması modelde yok; bunlar alt ucu daha da düşürebilir.

SİMETRİ
-------
Montaj x ekseni etrafında dönel, bağlantılar 4'e bölünen cıvata sayısıyla
iki eksenel düzleme göre simetrik: çeyrek ağ + düzlem başına S/A koşulu dört
sınıf verir; birleşimleri tam çember tayfıdır (test M5: 360° ağla birebir).
Her sınıfın taşıdığı rijit yön ayrıdır (``CLASS_DIRECTIONS``); etkin kütle
4 çeyreğe ölçeklenir, öteki yönlerde simetri gereği tam 0'dır.

MESNET
------
``free``: serbest. ``gimbal``: bağlama yüzünün kütlesiz ORTALAMASI tutulur
(dağıtılmış bağ, RBE3 türü: Σ w u = 0; w: yüzün tutarlı alan ağırlıkları) →
dönme serbest, küresel mafsal; eksen etrafı dönme ortalaması da tutulur.
Eyleyici rijitliği GİRDİ DEĞİLDİR → iki salınım modu 0 Hz çıkar ve öyle
yayımlanır. ``clamped``: bağlama yüzü tam ankastre (kilitli gimbal üst ucu).

ETİKET: deney yok → her sonuç ``UNVERIFIED_LABEL`` taşır.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

import numpy as np

from hrma.fea3d.assembly3d import pressure_load
from hrma.fea3d.mass3d import P_FORMAL_FREQUENCY, ladder_with_order
from hrma.fea3d.mesh_gmsh import RevolvedMesh
from hrma.fea3d.modal3d import ModalError, solve_modal
from hrma.fea3d.model import (DisplacementBC, Equation, Group, Material3D,
                              Model3D, ModelInputs, ModelMeta, Step)
from hrma.fea3d.surface import boundary_faces, face_node_ids

__all__ = ['UNVERIFIED_LABEL', 'ASSEMBLY_MODAL_MAX_DOF', 'JOINT_KINDS',
           'SUPPORTS', 'CLASS_DIRECTIONS', 'AssemblyModalError', 'Joint',
           'BoltPattern', 'AssemblyModes', 'connect', 'build_class_model',
           'assembly_modes', 'joint_band', 'assembly_ladder',
           'default_material', 'homogenized_material']

UNVERIFIED_LABEL = 'doğrulanmamış büyüklük'
#: Çeyrek model başına DOF tavanı = ÖLÇÜLEN en büyük boy. ``MODAL_MAX_DOF``
#: dolu küp içindir; ince cidarlı montajda dolgu daha azdır. 22 Ara 2026,
#: M4 Max, 2 iş parçacığı, yük ~40: bugünkü COLAMD sıralamasıyla 41 304 DOF,
#: 4 sınıf 79 s (yapışık 40 239 DOF: 142 s / 2,9 GB). ``yama_modal3d_permc.diff`` (MMD_AT_PLUS_A) ile
#: 79 725 DOF, sınıf başına 80–117 s / 3,0–4,9 GB (olcum/sinif_L3_*.json).
ASSEMBLY_MODAL_MAX_DOF = 41_304
JOINT_KINDS = ('weld', 'seat', 'bolted', 'open')
SUPPORTS = ('free', 'gimbal', 'clamped')
#: Sınıf = (z = 0 düzlemi, y = 0 düzlemi) koşulu; taşıdığı rijit yönler
#: (x, y, z, rx, ry, rz) sırasıyla.
CLASS_DIRECTIONS = {
    'SS': (1, 0, 0, 0, 0, 0), 'SA': (0, 1, 0, 0, 0, 1),
    'AS': (0, 0, 1, 0, 1, 0), 'AA': (0, 0, 0, 1, 0, 0),
}
#: Rayleigh sıralama kapısının payı (çözücü yuvarlaması).
MONOTONIC_REL_TOL = 1e-6
_DUZLEM_TOL = 1e-9


class AssemblyModalError(ModalError):
    """Montaj modal girdisi ya da sonucu kabul edilmedi."""


@dataclass(frozen=True)
class BoltPattern:
    """Eksenel cıvata çemberi; ilk cıvata +y ekseninde."""
    count: int
    circle_radius_m: float
    zone_radius_m: float

    def __post_init__(self):
        if self.count < 4 or self.count % 4:
            raise AssemblyModalError('çeyrek simetri için cıvata sayısı '
                                     f'4\'ün katı olmalı: {self.count}')
        if not (self.circle_radius_m > 0 and self.zone_radius_m > 0):
            raise AssemblyModalError('cıvata yarıçapları > 0 olmalı')

    def inside(self, r, theta):
        """Düğüm cıvata bölgesinde mi (ara yüz düzleminde uzaklık)."""
        a = 2 * math.pi / self.count
        d = theta - a * np.round(theta / a)
        R = self.circle_radius_m
        return np.sqrt(r * r + R * R - 2 * r * R * np.cos(d)) <= \
            self.zone_radius_m * (1 + 1e-9)


@dataclass(frozen=True)
class Joint:
    """(a, b) ara yüzünün türü; ``bolted`` için ``bolts`` zorunlu."""
    a: str
    b: str
    kind: str
    bolts: BoltPattern = None
    reason: str = ''

    def __post_init__(self):
        if self.kind not in JOINT_KINDS:
            raise AssemblyModalError(f'bağlantı türü {self.kind!r}; izinli '
                                     f'{JOINT_KINDS}')
        if (self.kind == 'bolted') != (self.bolts is not None):
            raise AssemblyModalError(f'{self.a}–{self.b}: bolts yalnız ve '
                                     'mutlaka bolted türünde')


@dataclass
class AssemblyModes:
    """Tam çember modları (artan frekans; rijit modlar önce).

    ``effective_mass_kg`` (m, 6): x, y, z [kg], rx, ry, rz [kg·m²];
    ``effective_mass_ratio`` toplam kütleye/atalete oranı."""
    frequencies_hz: np.ndarray
    symmetry_class: tuple
    effective_mass_kg: np.ndarray
    effective_mass_ratio: np.ndarray
    total_mass_kg: float
    n_rigid: int
    support: str
    connection: str
    label: str = UNVERIFIED_LABEL
    info: dict = field(default_factory=dict)

    @property
    def elastic_hz(self):
        return self.frequencies_hz[self.n_rigid:]


# ---------------------------------------------------------------------------
# Bağlantı: düğüm paylaş / kopyala
# ---------------------------------------------------------------------------
def connect(rm: RevolvedMesh, joints, connection):
    """(düğümler, elemanlar, kaynak düğüm no, bilgi).

    Her (parça, düğüm) ayrı başlar; tutulan ara yüz düğümleri birleştirilir."""
    if connection not in ('bonded', 'bolt_only'):
        raise AssemblyModalError(f'connection {connection!r}: bonded|bolt_only')
    tanim = {}
    for j in joints:
        k = tuple(sorted((j.a, j.b)))
        if k in tanim:
            raise AssemblyModalError(f'{j.a}–{j.b} bağlantısı iki kez')
        tanim[k] = j
    var = {tuple(sorted(k)): v for k, v in rm.interfaces.items()}
    eksik = sorted(set(var) - set(tanim))
    fazla = sorted(set(tanim) - set(var))
    if eksik or fazla:
        raise AssemblyModalError(f'bağlantı tablosu ağla uyuşmuyor: türü '
                                 f'verilmeyen {eksik}, ağda olmayan {fazla}')
    E, ep = rm.mesh.elems, rm.element_part
    N = len(rm.mesh.nodes)
    no = {ad: i for i, ad in enumerate(rm.parts)}
    anahtar = ep[:, None] * N + E                       # (parça, düğüm)
    ek, inv = np.unique(anahtar, return_inverse=True)
    ata = np.arange(ek.size)

    def bul(i):
        while ata[i] != i:
            ata[i] = ata[ata[i]]
            i = ata[i]
        return i
    ozet = {}
    for k, ids in sorted(var.items()):
        j = tanim[k]
        if connection == 'bonded' or j.kind in ('weld', 'seat'):
            tut = np.ones(ids.size, dtype=bool)
        elif j.kind == 'open':
            tut = np.zeros(ids.size, dtype=bool)
        else:
            tut = j.bolts.inside(rm.node_xr[ids, 1], rm.node_theta[ids])
            if not tut.any():
                raise AssemblyModalError(f'{k}: cıvata bölgesinde ağ düğümü '
                                         'yok — dilim sayısını artırın')
        for n in ids[tut]:
            a = bul(int(np.searchsorted(ek, no[k[0]] * N + n)))
            b = bul(int(np.searchsorted(ek, no[k[1]] * N + n)))
            if a != b:
                ata[max(a, b)] = min(a, b)
        ozet[f'{k[0]}|{k[1]}'] = {'kind': j.kind, 'nodes': int(ids.size),
                                  'held': int(tut.sum()), 'reason': j.reason}
    kok = np.array([bul(i) for i in range(ek.size)])
    uk, yeni = np.unique(kok, return_inverse=True)
    kaynak = (ek[uk] % N).astype(np.int64)
    return (rm.mesh.nodes[kaynak], yeni[inv].reshape(E.shape), kaynak,
            {'joints': ozet, 'connection': connection,
             'split_nodes': int(uk.size - N)})


# ---------------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------------
def _mesnet_yuzu(rm, X, E, mount):
    """Bağlama yüzü: ``mount`` = (parça, x [m]) düzlemindeki sınır yüzleri."""
    ad, x0 = mount
    if ad not in rm.parts:
        raise AssemblyModalError(f'mount parçası yok: {ad!r}')
    f = boundary_faces(E)
    f = f[rm.element_part[f[:, 0]] == rm.parts.index(ad)]
    d = face_node_ids(E, f)
    sec = np.all(np.abs(X[d][:, :, 0] - x0) <= 1e-7, axis=1)
    if not sec.any():
        raise AssemblyModalError(f'{ad}: x = {x0} m düzleminde yüz yok')
    return f[sec]


def build_class_model(rm: RevolvedMesh, joints, materials, *, connection,
                      support, mount=None, symmetry=None) -> Model3D:
    """Bir simetri sınıfının (ya da ``symmetry=None``: tam çember) modeli."""
    if support not in SUPPORTS:
        raise AssemblyModalError(f'support {support!r}; izinli {SUPPORTS}')
    if (rm.span_quadrants == 1) != (symmetry in CLASS_DIRECTIONS):
        raise AssemblyModalError('çeyrek ağ bir simetri sınıfı ister; tam '
                                 'çember ağı sınıf almaz')
    if set(materials) != set(rm.parts):
        raise AssemblyModalError('materials her parça için verilmeli '
                                 f'(eksik/fazla: {set(materials) ^ set(rm.parts)})')
    X, E, _, bag = connect(rm, joints, connection)
    gruplar = {k: Group(*v) for k, v in rm.mesh.groups.items()}
    bcs, mpcs = [], []
    if symmetry is not None:
        R = float(np.max(np.abs(X[:, 1:])))
        for harf, eksen in zip(symmetry, (2, 1)):       # z = 0, y = 0
            g = f'N_{"XYZ"[eksen]}0'
            gruplar[g] = Group('node', np.flatnonzero(
                np.abs(X[:, eksen]) <= _DUZLEM_TOL * R))
            dofs = (eksen,) if harf == 'S' else tuple(
                d for d in range(3) if d != eksen)
            bcs.append(DisplacementBC(f'simetri_{g}', g, dofs))
    if support != 'free':
        if mount is None:
            raise AssemblyModalError(f'{support} mesnedi mount=(parça, x) ister')
        f = _mesnet_yuzu(rm, X, E, mount)
        w = np.abs(pressure_load(X, E, f, 1.0).reshape(-1, 3)[:, 0])
        ids = np.unique(face_node_ids(E, f))
        if support == 'clamped':
            gruplar['N_MOUNT'] = Group('node', ids)
            bcs.append(DisplacementBC('mesnet', 'N_MOUNT', (0, 1, 2)))
        else:
            # köşe düğümünün tutarlı ağırlığı düz yüzde 0'dır → atılır
            ids = ids[w[ids] > 1e-9 * w.max()]
            wi = w[ids] / w[ids].sum()
            yon = (1, 1, 1, 1) if symmetry is None else \
                CLASS_DIRECTIONS[symmetry][:4]
            for d in range(3):
                if yon[d]:
                    mpcs.append(Equation(f'mafsal_u{"xyz"[d]}', ids[None],
                                         np.full((1, ids.size), d), wi[None]))
            if yon[3]:
                r = np.hypot(X[ids, 1], X[ids, 2])
                c = np.concatenate([-wi * X[ids, 2] / r.max(),
                                    wi * X[ids, 1] / r.max()])
                c[np.abs(c) < 1e-14] = 0.0
                mpcs.append(Equation(
                    'mafsal_rx', np.concatenate([ids, ids])[None],
                    np.repeat([1, 2], ids.size)[None], c[None]))
    kesit = {'P_' + ad: ad for ad in rm.parts}
    m = Model3D(
        nodes=X, elements=E, element_type='tet10', groups=gruplar,
        materials=dict(materials), sections=kesit, bcs=tuple(bcs),
        mpcs=tuple(mpcs), steps=(Step('modal', 'static', (),
                                      ('displacement',)),),
        meta=ModelMeta(None, None, None), inputs=ModelInputs(None),
        mesh_generator=rm.mesh.generator,
        mesh_params=dict(rm.mesh.params, connection=connection,
                         support=support, symmetry=symmetry or 'full'))
    return m


# ---------------------------------------------------------------------------
# Çözüm
# ---------------------------------------------------------------------------
def assembly_modes(rm: RevolvedMesh, joints, materials, *, connection,
                   support, mount=None, n_modes=10, per_class=None,
                   max_dof=ASSEMBLY_MODAL_MAX_DOF) -> AssemblyModes:
    """İlk ``n_modes`` esnek mod (tam çember) ve etkin kütleler.

    ``per_class``: sınıf başına istenen esnek mod; varsayılan n_modes//2 + 1.
    Birleştirme yalnız her sınıfın son frekansının altında tamdır; n_modes
    o sınıra sığmazsa ``per_class`` artırılıp yeniden çözülür (en çok 3)."""
    siniflar = tuple(CLASS_DIRECTIONS) if rm.span_quadrants == 1 else (None,)
    k = int(per_class or (n_modes // 2 + 1 if siniflar[0] else n_modes))
    # eksen başvurusu: dönme etkin kütlesi kütle merkezinden değil, eksen
    # üstündeki kütle merkezi x'inden (bütün sınıflarda AYNI nokta)
    vol = rm.volumes_m3
    m_t = sum(materials[a].rho * vol[a] for a in rm.parts)
    t0 = time.perf_counter()
    kesin = {}
    for _ in range(3):
        for s in siniflar:
            if s in kesin and kesin[s][1] >= k:
                continue
            mdl = build_class_model(rm, joints, materials,
                                    connection=connection, support=support,
                                    mount=mount, symmetry=s)
            xm = _merkez_x(mdl)
            r = solve_modal(mdl, k, reference_point=(xm, 0.0, 0.0),
                            max_dof=max_dof)
            kesin[s] = (r, k, mdl.n_dof)
        sinir = min(float(r.frequencies_hz[-1]) for r, _, _ in kesin.values())
        f_es = np.sort(np.concatenate([r.frequencies_hz[r.n_rigid:]
                                       for r, _, _ in kesin.values()]))
        if siniflar[0] is None or np.count_nonzero(f_es <= sinir) >= n_modes:
            break
        k += max(2, n_modes // 2)
    else:
        raise AssemblyModalError(f'{n_modes} mod sınıf tamlık sınırının '
                                 f'({sinir:.1f} Hz) altına sığmadı')
    satir = []
    n_rijit = 0
    kat = 4.0 if siniflar[0] else 1.0
    for s, (r, _, _) in kesin.items():
        maske = np.array(CLASS_DIRECTIONS[s] if s else (1,) * 6, dtype=float)
        n_rijit += r.n_rigid
        for i, f in enumerate(r.frequencies_hz):
            satir.append((0 if i < r.n_rigid else 1, float(f), s or 'full',
                          kat * r.effective_mass[i] * maske,
                          r.effective_mass_ratio[i] * maske))
    satir.sort(key=lambda z: (z[0], z[1]))
    satir = satir[:n_rijit + n_modes]
    bir = next(iter(kesin.values()))[0]
    M = kat * float(bir.total_mass[0])
    if not abs(M / m_t - 1) <= 1e-3:
        raise AssemblyModalError(f'montaj kütlesi {M:.4f} kg, Σρ·V {m_t:.4f} kg')
    return AssemblyModes(
        frequencies_hz=np.array([z[1] for z in satir]),
        symmetry_class=tuple(z[2] for z in satir),
        effective_mass_kg=np.array([z[3] for z in satir]),
        effective_mass_ratio=np.array([z[4] for z in satir]),
        total_mass_kg=M, n_rigid=n_rijit, support=support,
        connection=connection,
        info={'classes': {str(s): {'n_dof': d, 'per_class': kk,
                                   'n_rigid': r.n_rigid,
                                   'residual_rel': r.info['residual_rel'],
                                   'time_solve_s': r.info['time_solve_s'],
                                   'mesh_signature': r.info['mesh_signature']}
                          for s, (r, kk, d) in kesin.items()},
              'complete_below_hz': sinir, 'wall_s': time.perf_counter() - t0,
              'joints': connect(rm, joints, connection)[3]['joints'],
              'mass_from_volumes_kg': m_t})


def _merkez_x(model):
    from hrma.fea3d.mesh_gmsh import mesh_volumes
    from hrma.fea3d.mass3d import element_density
    V = mesh_volumes(model.nodes, model.elements) * element_density(model)
    # eleman ağırlık merkezi: köşe ortalaması (başvuru noktası seçimi; sonuç
    # hatası değil, yalnız dönme kolunun nereden ölçüldüğü)
    c = model.nodes[model.elements[:, :4], 0].mean(axis=1)
    return float(np.sum(V * c) / np.sum(V))


def joint_band(rm, joints, materials, *, support, mount=None, n_modes=10,
               **kw) -> dict:
    """Bağlantı rijitliğinin iki ucu; Rayleigh sıralama kapısıyla."""
    alt = assembly_modes(rm, joints, materials, connection='bolt_only',
                         support=support, mount=mount, n_modes=n_modes, **kw)
    ust = assembly_modes(rm, joints, materials, connection='bonded',
                         support=support, mount=mount, n_modes=n_modes, **kw)
    if alt.n_rigid != ust.n_rigid:
        raise AssemblyModalError(
            f'yalnız cıvata durumunda {alt.n_rigid} rijit mod, yapışıkta '
            f'{ust.n_rigid}: bir parça hiçbir yerden tutulmuyor')
    kotu = alt.elastic_hz > ust.elastic_hz * (1 + MONOTONIC_REL_TOL)
    if kotu.any():
        raise AssemblyModalError('Rayleigh sıralaması bozuldu (f_alt > f_üst): '
                                 f'mod {np.flatnonzero(kotu).tolist()}')
    return {'status': 'ok', 'label': UNVERIFIED_LABEL, 'support': support,
            'n_rigid': alt.n_rigid, 'total_mass_kg': ust.total_mass_kg,
            'modes': [{'order': i + 1, 'frequency_low_hz': float(a),
                       'frequency_high_hz': float(b)} for i, (a, b) in
                      enumerate(zip(alt.elastic_hz, ust.elastic_hz))],
            'bolt_only': alt, 'bonded': ust}


def assembly_ladder(levels) -> dict:
    """AYNI sınıfın AYNI sıradaki modunun üç seviyeli yakınsaması.

    ``levels``: üç ``{'n_cells', 'value' [Hz], 'solver_ok', 'residual_rel'}``
    (``gci3d.gci_ladder`` sözleşmesi); formel mertebe 4 (frekans, tet10).
    Sınıflar karıştırılmaz: birleşik listede sıra ağla değişebilir."""
    return ladder_with_order(levels, P_FORMAL_FREQUENCY,
                             'assembly_frequency_tet10')


def homogenized_material(mat: Material3D, fill: float) -> Material3D:
    """Boşluklu (kanallı) parça: ρ ve E dolgu oranı φ ile ölçeklenir.

    ρ·φ kütleyi CAD'e eşitler. E·φ kanal yönünde Voigt karışımıdır (kanal
    boyunca kesin üst sınır); kanala dik yönde gerçek rijitlik daha düşüktür
    → sonuç üst taraflıdır ve doğrulanmadı."""
    if not 0.0 < fill <= 1.0:
        raise AssemblyModalError(f'dolgu oranı (0, 1] olmalı: {fill!r}')
    return Material3D(E=mat.E * fill, nu=mat.nu, rho=mat.rho * fill,
                      source=f'{mat.source}; homojen dolgu {fill:.4f}',
                      name=mat.name)


def default_material(key, part) -> Material3D:
    """``materials_db`` kaydından elastik malzeme (künyeli)."""
    from hrma.data.materials_db import get_material
    k = get_material(key)
    return Material3D(E=k['elastic_modulus'], nu=k['poisson_ratio'],
                      rho=k['density'], source=f'materials_db:{key}',
                      name=part)
