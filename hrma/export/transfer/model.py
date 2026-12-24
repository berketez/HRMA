# -*- coding: utf-8 -*-
"""Yazıcıların tek girdisi: çözücüden bağımsız eksenel simetrik model.

Yazıcı modülleri uç yanıtını GÖRMEZ (B1 F2); yanıtı okuyan tek katman
``sources``tır ve buradaki nesneyi doldurur. Model kendi kendini denetler:
ters eleman, eksik malzeme, sonlu olmayan sayı → ``TransferInputError``.

Çerçeve: düğümler ``(z, r)`` [m] olarak HRMA analiz çerçevesinde tutulur;
desteye ``x = r``, ``y = z + z_offset_m`` yazılır.
"""
import hashlib
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np

from hrma.export.transfer.limits import (END_FACE_FLATNESS_REL_TOL,
                                         MAX_ELEMENTS, MAX_NODES)


class TransferInputError(ValueError):
    """Adlı ret: hangi girdi, neden. Sayı uydurulmaz, dosya yazılmaz."""

    def __init__(self, code, item, reason):
        super().__init__(f'{code}: {item}: {reason}')
        self.code = code
        self.item = item
        self.reason = reason


STRUCTURAL = 'structural'
THERMAL = 'thermal'
MESH_ONLY = 'mesh_only'
MODEL_KINDS = (STRUCTURAL, THERMAL, MESH_ONLY)

#: Yerel yüz numarası → yerel köşe çifti. Abaqus "Axisymmetric solid element
#: library" (4 düğüm: yüz 1 = 1-2, 2 = 2-3, 3 = 3-4, 4 = 4-1) ve ANSYS
#: Element Reference PLANE182/PLANE292 (yüz 1 = J-I, 2 = K-J, 3 = L-K,
#: 4 = I-L) aynı numaralamayı kullanır (B1 §2.6 kaynak tablosu).
FACE_CORNERS = {1: (0, 1), 2: (1, 2), 3: (2, 3), 4: (3, 0)}

INNER, OUTER, END_ZMIN, END_ZMAX = (
    'INNER_SURFACE', 'OUTER_SURFACE', 'END_ZMIN', 'END_ZMAX')
SURFACE_NAMES = (INNER, OUTER, END_ZMIN, END_ZMAX)


@dataclass(frozen=True)
class Material:
    """Deste malzemesi (SI). ``None`` alan "yayımlanmadı" demektir."""
    name: str
    E_Pa: Optional[float] = None
    nu: Optional[float] = None
    density_kg_m3: Optional[float] = None
    conductivity_W_mK: Optional[float] = None
    specific_heat_J_kgK: Optional[float] = None
    expansion_1_K: Optional[float] = None

    def require(self, *names):
        for name in names:
            value = getattr(self, name)
            if value is None or not np.isfinite(value) or value <= 0.0:
                raise TransferInputError(
                    'missing_material_property', f'material.{name}',
                    f'positive finite value required, got {value!r}')


@dataclass(frozen=True)
class ThermalStep:
    """Sabit adımlı geçici ısı iletimi (HRMA'nın geri Euler adımı)."""
    dt_s: float
    n_steps: int
    T_initial_K: float

    @property
    def t_end_s(self):
        return self.dt_s * self.n_steps


@dataclass
class AxisymModel:
    """Tek ağ + tek adım. Bkz. modül künyesi."""
    kind: str
    title: str
    nodes_zr_m: np.ndarray
    elems: np.ndarray                      # (M, 4), 0-tabanlı, (z, r)'de CCW
    node_grid: np.ndarray                  # (n_axial+1, n_radial+1)
    z_offset_m: float
    frame: str                             # 'cad' | 'hrma_analysis'
    material: Optional[Material] = None
    groups: Dict[str, np.ndarray] = field(default_factory=dict)
    #: yük: (eleman [0-tabanlı], yüz 1..4, basınç [Pa]) — basınç elemana doğru +
    pressures: List[Tuple[int, int, float]] = field(default_factory=list)
    #: film: (eleman, yüz, gaz sıcaklığı [K], h [W/(m2 K)])
    films: List[Tuple[int, int, float, float]] = field(default_factory=list)
    fixed_axial_sets: Tuple[str, ...] = ()
    thermal_step: Optional[ThermalStep] = None
    notes: Tuple[str, ...] = ()
    #: Koordinatların birimi. ``mm`` destesi ``solid_units.axisym`` ile kurulur;
    #: o kopyada ``_m``/``_Pa`` ekli alanlar hedef takımdadır.
    length_unit: str = 'm'
    unit_text: str = 'SI (m, N, Pa, kg, s, K, W, J)'
    #: SI ağının imzası (birim çevrilmiş kopyada; yoksa kendi ağından).
    source_signature: Optional[str] = None

    def __post_init__(self):
        if self.kind not in MODEL_KINDS:
            raise TransferInputError('invalid_model', 'kind', repr(self.kind))
        self.nodes_zr_m = _finite_array(self.nodes_zr_m, 'mesh.nodes', 2)
        self.elems = _index_array(self.elems, 'mesh.elems', 4)
        self.node_grid = _index_array(self.node_grid, 'mesh.node_index_grid')
        n_nodes = len(self.nodes_zr_m)
        if not 0 < n_nodes <= MAX_NODES or not 0 < len(self.elems) <= MAX_ELEMENTS:
            raise TransferInputError(
                'mesh_size', 'mesh', f'{n_nodes} nodes / {len(self.elems)} '
                f'elements outside 1..{MAX_NODES} / 1..{MAX_ELEMENTS}')
        for name, arr in (('mesh.elems', self.elems),
                          ('mesh.node_index_grid', self.node_grid)):
            if arr.min() < 0 or arr.max() >= n_nodes:
                raise TransferInputError(
                    'invalid_mesh', name, 'node index outside the node table')
        if np.unique(self.node_grid).size != n_nodes:
            raise TransferInputError(
                'invalid_mesh', 'mesh.node_index_grid',
                'the structured grid must reference every node exactly once')
        if np.any(self.nodes_zr_m[:, 1] <= 0.0):
            raise TransferInputError('invalid_mesh', 'mesh.nodes', 'r <= 0')
        if not np.isfinite(self.z_offset_m):
            raise TransferInputError('invalid_frame', 'z_offset_m', 'not finite')
        # (z, r)'de CCW → (r, z)'de CW: sıra ters çevrilir (n00, n01, n11, n10).
        self.deck_elems = self.elems[:, [0, 3, 2, 1]]
        area = _signed_area(self.deck_coords()[self.deck_elems])
        if np.any(area <= 0.0):
            raise TransferInputError(
                'inverted_element', 'mesh.elems',
                f'{int(np.count_nonzero(area <= 0))} element(s) with '
                'non-positive area in the (r, z) deck frame')
        owners = {}
        for face, (a, b) in FACE_CORNERS.items():
            for elem, pair in enumerate(self.deck_elems[:, [a, b]].tolist()):
                owners.setdefault(frozenset(pair), []).append((elem, face))
        self.surfaces = {name: _surface_faces(ids, owners)
                         for name, ids in self.surface_nodes().items()}
        self._check_loads()

    # -- geometri -----------------------------------------------------------
    def deck_coords(self):
        """(N, 2) deste koordinatı [m]: x = r, y = z + öteleme."""
        return np.column_stack([self.nodes_zr_m[:, 1],
                                self.nodes_zr_m[:, 0] + self.z_offset_m])

    def surface_nodes(self):
        g = self.node_grid
        return {INNER: g[:, 0], OUTER: g[:, -1], END_ZMIN: g[0], END_ZMAX: g[-1]}

    def face_nodes(self, elem, face):
        a, b = FACE_CORNERS[face]
        return int(self.deck_elems[elem][a]), int(self.deck_elems[elem][b])

    def pressure_resultant(self):
        """Basınçların tam çevre bileşkesi: (eksenel [N], radyal ölçü [N]).

        Radyal "ölçü" ∫ p n_r dA'dır (çevrede vektörel toplamı sıfırdır);
        desteler arası denklik için kullanılır.
        """
        xy = self.deck_coords()
        axial = radial = 0.0
        for elem, face, p in self.pressures:
            a, b = self.face_nodes(elem, face)
            (r1, z1), (r2, z2) = xy[a], xy[b]
            ring = np.pi * (r1 + r2) * p
            # CCW elemanda dışa normal (Δz, −Δr); basınç içeri (−normal) iter.
            axial += ring * (r2 - r1)
            radial += -ring * (z2 - z1)
        return axial, radial

    def volume_m3(self):
        """Dönel hacim (Pappus): Σ 2π r̄ A, dörtgen iki üçgene bölünür."""
        p = self.deck_coords()[self.deck_elems]
        total = 0.0
        for tri in ((0, 1, 2), (0, 2, 3)):
            t = p[:, tri, :]
            total += np.sum(2.0 * np.pi * t[:, :, 0].mean(axis=1) * _signed_area(t))
        return float(total)

    def signature(self):
        """Ağ imzası: sha256(düğüm baytları ‖ eleman baytları)[:16].

        DEVİR: B1, imzayı ``hrma/mesh/signature.py``den ister; o modül bu
        tabanda yok. Gelince burası ona bağlanır (B1 §9).
        """
        if self.source_signature is not None:
            return self.source_signature
        digest = hashlib.sha256()
        digest.update(np.ascontiguousarray(self.nodes_zr_m, dtype='<f8').tobytes())
        digest.update(np.ascontiguousarray(self.elems, dtype='<i8').tobytes())
        return digest.hexdigest()[:16]

    # -- denetim --------------------------------------------------------------
    def _check_loads(self):
        for row in list(self.pressures) + list(self.films):
            if not all(np.isfinite(v) for v in row):
                raise TransferInputError('invalid_load', 'loads', 'not finite')
            if not 0 <= row[0] < len(self.elems) or row[1] not in FACE_CORNERS:
                raise TransferInputError('invalid_load', 'loads',
                                         'element or face outside the mesh')
        for name in self.fixed_axial_sets:
            if name not in SURFACE_NAMES:
                raise TransferInputError('invalid_support', 'fixed_axial_sets', name)
        for name, ids in self.groups.items():
            if len(ids) == 0:
                raise TransferInputError('invalid_mesh', f'groups.{name}', 'empty')
        if self.kind == MESH_ONLY:
            return
        if self.material is None:
            raise TransferInputError('missing_material', 'material', 'not published')
        if self.kind == STRUCTURAL:
            self.material.require('E_Pa', 'nu')
            if not self.pressures or not self.fixed_axial_sets:
                raise TransferInputError(
                    'incomplete_model', 'loads/support',
                    'a structural deck needs pressures and an axial support')
        else:
            self.material.require('conductivity_W_mK', 'specific_heat_J_kgK',
                                  'density_kg_m3')
            step = self.thermal_step
            if not self.films or step is None:
                raise TransferInputError(
                    'incomplete_model', 'loads/step',
                    'a thermal deck needs film loads and a time step')
            if not (step.dt_s > 0 and step.n_steps > 0 and step.T_initial_K > 0):
                raise TransferInputError('invalid_step', 'thermal_step', repr(step))
            if any(row[2] <= 0 or row[3] <= 0 for row in self.films):
                raise TransferInputError('invalid_load', 'films',
                                         'gas temperature and h must be > 0')


def _surface_faces(ids, owners):
    """Yüzey düğüm zinciri → (eleman, yüz) listesi (zincir sırasıyla)."""
    faces = []
    for a, b in zip(ids[:-1], ids[1:]):
        found = owners.get(frozenset((int(a), int(b))), [])
        if len(found) != 1:
            raise TransferInputError(
                'invalid_mesh', 'mesh.node_index_grid',
                f'boundary edge {int(a)}-{int(b)} belongs to {len(found)} '
                'elements (exactly one expected)')
        faces.append(found[0])
    return faces


def end_traction_pressure(model_nodes_zr, end_ids, force_n):
    """z_min uç yüzüne −z yönünde ``force_n`` çekişinin eşdeğer yüz basıncı.

    Basınç elemana DOĞRU pozitiftir; z_min yüzünde bu +z'dir, bu yüzden
    çekiş negatif basınçtır: p = −F / (π(r_dış² − r_iç²)). Yüz eksene dik
    değilse düzgün basınç düzgün eksenel çekişe denk değildir → ret.
    """
    pts = np.asarray(model_nodes_zr, dtype=float)[np.asarray(end_ids, dtype=int)]
    z, r = pts[:, 0], pts[:, 1]
    width = float(r[-1] - r[0])
    if width <= 0.0 or np.ptp(z) > END_FACE_FLATNESS_REL_TOL * width:
        raise TransferInputError(
            'end_face_not_flat', 'END_ZMIN',
            'the end force can only be written as a uniform face traction when '
            'the end section is perpendicular to the axis')
    return -float(force_n) / (np.pi * (r[-1] ** 2 - r[0] ** 2))


def _signed_area(points):
    x, y = points[..., 0], points[..., 1]
    return 0.5 * np.sum(x * np.roll(y, -1, axis=-1)
                        - np.roll(x, -1, axis=-1) * y, axis=-1)


def _finite_array(value, item, columns):
    try:
        arr = np.asarray(value, dtype=float)
    except (TypeError, ValueError):
        raise TransferInputError('invalid_mesh', item, 'not a numeric table') from None
    if arr.ndim != 2 or arr.shape[1] != columns or not np.all(np.isfinite(arr)):
        raise TransferInputError('invalid_mesh', item,
                                 f'expected a finite (N, {columns}) table')
    return arr


def _index_array(value, item, columns=None):
    try:
        raw = np.asarray(value, dtype=float)
    except (TypeError, ValueError):
        raise TransferInputError('invalid_mesh', item, 'not an index table') from None
    if (raw.ndim != 2 or min(raw.shape) < (columns or 2)
            or (columns and raw.shape[1] != columns)
            or not np.all(np.isfinite(raw)) or np.any(raw != np.floor(raw))):
        raise TransferInputError('invalid_mesh', item, 'expected integer indices')
    return raw.astype(np.int64)
