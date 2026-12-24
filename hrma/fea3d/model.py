"""3B FEA model sözleşmesi — ``Model3D`` / ``Step`` (B2 v4 §2.1.2; kural 11).

ÖH V31 H2 · F1a (T-2 v5.2 S32a-7). **Sözleşme-önce:** sonraki kartlar (F2a
hüküm satırları, F3/F4 termal, F5 uç, MD modal) bu dosyaya DOKUNMAZ; yalnız
okur. Bu yüzden B2 §2.1.2'deki bütün alanlar burada tanımlı ve doğrulanır.
Çözücü kapsamı (3.0.8, 19 Kas): ``static`` adımı; basınç / düğüm kuvveti /
gövde kuvveti yükleri; sıfır ya da verilmiş yer değiştirme kısıtı; F1b ile
MPC (çevrimsel ``hrma.fea3d.constraints3d``), ön yük kesiti
(``hrma.fea3d.pretension3d``) ve tek yönlü aralık teması
(``hrma.fea3d.contact3d``). MPC / ön yük / aralık taşıyan model
``hrma.fea3d.contact3d.solve_static_general`` ile çözülür; temel
``hrma.fea3d.solve3d.solve_static`` onları İSİMLİ HATAYLA reddeder. Termal
yük ve sıcaklık alanı sözleşmede doğrulanır, çözücü onları İSİMLİ HATAYLA
reddeder (F3/F4; sessizce yok sayılmaz).

ŞEMA (``MODEL_SCHEMA = 'hrma.fea3d.model.v1'``)
----------------------------------------------
``Model3D``:
  nodes[N, 3] (m) · elements[E, 10] (tet10, gmsh düğüm sırası —
  ``hrma.mesh.topology``) · element_type ``'tet10'`` · groups{ad: Group} ·
  materials{anahtar: Material3D} · sections{eleman_grubu: malzeme} ·
  bcs[] · loads[] · mpcs[] · gaps[] · temperature (TemperatureField | None) ·
  steps[Step] · meta (ModelMeta) · inputs (ModelInputs) · mesh_generator ·
  mesh_params.

``meta`` = ``{plan_signature, geometry_signature, mesh_signature}`` (T-3 v2
§A.4 ortak kapı). ``mesh_signature`` verilirse kurulumda AĞDAN YENİDEN
HESAPLANIR (``hrma.fea3d.signature3d``); uyuşmazsa ``StaleSignatureError``
(bayat ağ sessizce çözülmez). ``inputs.design_cycles`` int ≥ 1 ya da
``None`` — **kaynaksız varsayılan YOK** (B2 §2.1.3 satır 4; ``None`` =
"girdi yok" → F2a yorulma satırı UYGULANAMAZ); alanın kendisi zorunludur.

Birimler SI: m, Pa, N, K, kg/m³, W/(m·K). Basınç pozitifse yüzeye DIŞ
normalin TERSİ yönünde (katıya doğru) etkir: t = −p·n_dış.

Hata sınıfları: ``Model3DError`` (``ValueError``), ``StaleSignatureError``.
Ağ/grup girdisi ``hrma.mesh`` doğrulamasından geçer (``EmptySetError`` boş
grup için aynen yükselir).
"""

from __future__ import annotations

import math
import numbers
import types
from dataclasses import dataclass, field
from typing import Mapping, Optional, Tuple, Union

import numpy as np

from hrma.mesh.signature import GROUP_KINDS, canonical_json, is_signature

__all__ = [
    'MODEL_SCHEMA', 'ELEMENT_TYPES', 'STEP_KINDS', 'PRETENSION_MODES',
    'OUTPUTS', 'DOF_NAMES', 'Model3DError', 'StaleSignatureError', 'Group',
    'Material3D', 'DisplacementBC', 'TemperatureBC', 'PressureLoad',
    'NodalForceLoad', 'BodyForceLoad', 'HeatFluxLoad', 'FilmLoad',
    'Pretension', 'CyclicSymmetry', 'MirrorSymmetry', 'Equation',
    'GapPairs',
    'TemperatureField', 'Step', 'ModelMeta', 'ModelInputs', 'Model3D',
]

MODEL_SCHEMA = 'hrma.fea3d.model.v1'
#: Desteklenen eleman türleri. Yeni tür = yeni şema sürümü (bilinçli değişiklik).
ELEMENT_TYPES = ('tet10',)
STEP_KINDS = ('static', 'thermal', 'thermo_static')
PRETENSION_MODES = ('force', 'lock')
OUTPUTS = ('displacement', 'stress', 'von_mises', 'reaction', 'temperature',
           'heat_flux', 'contact', 'section_force')
#: Yer değiştirme serbestlik dereceleri (düğüm başına 3).
DOF_NAMES = ('u_x', 'u_y', 'u_z')
_ELEMAN_DUGUM = {'tet10': 10}
_YUZ_SAYISI = {'tet10': 4}


class Model3DError(ValueError):
    """3B model sözleşmesi ihlali."""


class StaleSignatureError(Model3DError):
    """``meta.mesh_signature`` ağdan yeniden hesaplanan imzayla uyuşmuyor."""


# ---------------------------------------------------------------------------
# Küçük doğrulayıcılar
# ---------------------------------------------------------------------------
def _ad(x, ne):
    if not isinstance(x, str) or not x.strip():
        raise Model3DError(f'{ne} adı boş olmayan metin olmalı: {x!r}')
    return x


def _sonlu(x, ne, pozitif=False, negatif_olmayan=False):
    if isinstance(x, bool) or not isinstance(x, numbers.Real):
        raise Model3DError(f'{ne} gerçel sayı olmalı: {x!r}')
    x = float(x)
    if not math.isfinite(x):
        raise Model3DError(f'{ne} sonlu olmalı: {x!r}')
    if pozitif and not x > 0.0:
        raise Model3DError(f'{ne} > 0 olmalı: {x!r}')
    if negatif_olmayan and x < 0.0:
        raise Model3DError(f'{ne} ≥ 0 olmalı: {x!r}')
    return x


def _vektor(x, ne, uzunluk=3, birim_olmayan_sifir=False):
    try:
        a = np.array(x, dtype=float).reshape(-1)
    except (TypeError, ValueError) as exc:
        raise Model3DError(f'{ne} sayısal vektör olmalı: {x!r}') from exc
    if a.shape != (uzunluk,) or not np.all(np.isfinite(a)):
        raise Model3DError(f'{ne} {uzunluk} bileşenli sonlu vektör olmalı')
    if birim_olmayan_sifir and not np.linalg.norm(a) > 0.0:
        raise Model3DError(f'{ne} sıfır vektör olamaz')
    a.setflags(write=False)
    return a


def _tablo_ya_da_sayi(x, ne):
    """Sayı ya da artan sıcaklıklı (T [K], değer) tablosu → değişmez demet."""
    if x is None:
        return None
    if isinstance(x, numbers.Real) and not isinstance(x, bool):
        return _sonlu(x, ne, pozitif=True)
    try:
        satirlar = tuple((float(t), float(v)) for t, v in x)
    except (TypeError, ValueError) as exc:
        raise Model3DError(f'{ne}: sayı ya da ((T, değer), …) tablosu '
                           'olmalı') from exc
    if len(satirlar) < 2:
        raise Model3DError(f'{ne} tablosu en az 2 satır olmalı')
    T = np.array([s[0] for s in satirlar])
    V = np.array([s[1] for s in satirlar])
    if not (np.all(np.isfinite(T)) and np.all(np.isfinite(V))):
        raise Model3DError(f'{ne} tablosu sonlu olmalı')
    if not (np.all(T > 0.0) and np.all(np.diff(T) > 0.0)):
        raise Model3DError(f'{ne}: sıcaklıklar pozitif ve kesin artan olmalı')
    if not np.all(V > 0.0):
        raise Model3DError(f'{ne}: değerler pozitif olmalı')
    return satirlar


def _cift_dizi(x, ne):
    try:
        a = np.array(x)
    except Exception as exc:                                # noqa: BLE001
        raise Model3DError(f'{ne} okunamadı') from exc
    if a.dtype == np.bool_ or a.dtype.kind not in 'iu' or a.ndim != 2 \
            or a.shape[1] != 2:
        raise Model3DError(f'{ne} (k, 2) tamsayı dizisi olmalı')
    if a.shape[0] == 0:
        from hrma.mesh._girdi import EmptySetError
        raise EmptySetError(f'{ne} boş — boş eşleme kümesi kabul edilmez')
    a = a.astype(np.int64)
    a.setflags(write=False)
    return a


# ---------------------------------------------------------------------------
# Bileşenler
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Group:
    """Adlı küme. ``kind`` ∈ ('node', 'element', 'face'); yüz üyeleri
    ``(eleman, yerel_yüz)`` çiftidir (yerel yüz ccx F1..F4 → 0..3)."""
    kind: str
    ids: np.ndarray

    def __post_init__(self):
        if self.kind not in GROUP_KINDS:
            raise Model3DError(f'grup türü {self.kind!r}; izinli {GROUP_KINDS}')
        a = np.array(self.ids)
        if a.dtype == np.bool_ or a.dtype.kind not in 'iu':
            raise Model3DError('grup üyeleri tamsayı olmalı')
        a = a.astype(np.int64)
        a.setflags(write=False)
        object.__setattr__(self, 'ids', a)


@dataclass(frozen=True)
class Material3D:
    """İzotropik doğrusal elastik (+ isteğe bağlı ısıl) malzeme.

    ``source`` ZORUNLU (değerlerin künyesi; ör. ``'materials_db:steel_4130'``).
    Verilmeyen isteğe bağlı özellik ``None``dır — uydurma değer konmaz;
    gerektiren adım (ısıl, termoelastik, gövde ivmesi) isimli hatayla durur.
    ``conductivity`` ve ``yield_strength`` sayı ya da ((T [K], değer), …)
    tablosu olabilir.
    """
    E: float
    nu: float
    source: str
    rho: Optional[float] = None
    alpha: Optional[float] = None
    conductivity: Optional[Union[float, tuple]] = None
    yield_strength: Optional[Union[float, tuple]] = None
    ultimate_strength: Optional[float] = None
    name: str = ''

    def __post_init__(self):
        s = object.__setattr__
        s(self, 'E', _sonlu(self.E, 'E', pozitif=True))
        nu = _sonlu(self.nu, 'nu')
        if not (0.0 < nu < 0.5):
            raise Model3DError('Poisson oranı (0, 0.5) aralığında olmalı '
                               '(ν = 0,5 sıkışmaz sınır bu formülasyonda tekil)')
        s(self, 'nu', nu)
        _ad(self.source, 'malzeme kaynağı (source)')
        if self.rho is not None:
            s(self, 'rho', _sonlu(self.rho, 'rho', pozitif=True))
        if self.alpha is not None:
            s(self, 'alpha', _sonlu(self.alpha, 'alpha', pozitif=True))
        if self.ultimate_strength is not None:
            s(self, 'ultimate_strength',
              _sonlu(self.ultimate_strength, 'ultimate_strength', pozitif=True))
        s(self, 'conductivity', _tablo_ya_da_sayi(self.conductivity,
                                                  'conductivity'))
        s(self, 'yield_strength', _tablo_ya_da_sayi(self.yield_strength,
                                                    'yield_strength'))


@dataclass(frozen=True)
class DisplacementBC:
    """Düğüm grubunda ``dofs`` (0=x, 1=y, 2=z) yer değiştirmesi ``value`` [m]."""
    name: str
    node_group: str
    dofs: Tuple[int, ...]
    value: float = 0.0

    def __post_init__(self):
        _ad(self.name, 'sınır koşulu')
        d = tuple(self.dofs)
        if not d or len(set(d)) != len(d) or any(
                isinstance(x, bool) or x not in (0, 1, 2) for x in d):
            raise Model3DError(f'{self.name}: dofs (0, 1, 2) içinden tekrarsız '
                               f've boş olmayan olmalı: {self.dofs!r}')
        object.__setattr__(self, 'dofs', d)
        object.__setattr__(self, 'value', _sonlu(self.value, 'value'))


@dataclass(frozen=True)
class TemperatureBC:
    """Düğüm grubunda sabit sıcaklık [K] (ısıl adım)."""
    name: str
    node_group: str
    temperature: float

    def __post_init__(self):
        _ad(self.name, 'sınır koşulu')
        object.__setattr__(self, 'temperature',
                           _sonlu(self.temperature, 'temperature', pozitif=True))


@dataclass(frozen=True)
class PressureLoad:
    """Yüz grubunda düzgün basınç [Pa]; t = −p·n_dış."""
    name: str
    face_group: str
    pressure: float

    def __post_init__(self):
        _ad(self.name, 'yük')
        object.__setattr__(self, 'pressure', _sonlu(self.pressure, 'pressure'))


@dataclass(frozen=True)
class NodalForceLoad:
    """Grubun HER düğümüne aynı kuvvet vektörü [N] (düğüm başına)."""
    name: str
    node_group: str
    force: np.ndarray

    def __post_init__(self):
        _ad(self.name, 'yük')
        object.__setattr__(self, 'force', _vektor(self.force, 'force'))


@dataclass(frozen=True)
class BodyForceLoad:
    """Eleman grubunda hacimsel kuvvet yoğunluğu b [N/m³] (ρ·g gibi)."""
    name: str
    element_group: str
    force_density: np.ndarray

    def __post_init__(self):
        _ad(self.name, 'yük')
        object.__setattr__(self, 'force_density',
                           _vektor(self.force_density, 'force_density'))


@dataclass(frozen=True)
class HeatFluxLoad:
    """Yüz grubuna giren ısı akısı [W/m²] (ısıl adım)."""
    name: str
    face_group: str
    flux: float

    def __post_init__(self):
        _ad(self.name, 'yük')
        object.__setattr__(self, 'flux', _sonlu(self.flux, 'flux'))


@dataclass(frozen=True)
class FilmLoad:
    """Yüz grubunda taşınım: q = h (T_sink − T) [W/m²] (ısıl adım)."""
    name: str
    face_group: str
    h: float
    sink_temperature: float

    def __post_init__(self):
        _ad(self.name, 'yük')
        object.__setattr__(self, 'h', _sonlu(self.h, 'h', pozitif=True))
        object.__setattr__(self, 'sink_temperature',
                           _sonlu(self.sink_temperature, 'sink_temperature',
                                  pozitif=True))


@dataclass(frozen=True)
class Pretension:
    """Ön yük kesiti (B2: pretension(section_group, F_i | d)).

    ``section_group`` bir YÜZ grubudur: kesit düzleminde yatan yüzler ve
    bu yüzlerin sahibi elemanlar (A yanı). Kesit normali n, bu yüzlerin
    elemanlarından DIŞA bakan ortalama normaldir (A → B); CalculiX 2.23
    kılavuzu §7.107 ile aynı yön kuralı: pozitif kuvvet / pozitif kısalma
    alttaki yapıda ÇEKME demektir.

    ``kind='force'`` → ``value`` kesit kuvveti F_i [N] (> 0); ``kind=
    'displacement'`` → kesit kısalması d [m]. Adımın ``pretension_mode``'u
    'force' (tanımı uygula: F_i ya da d) / 'lock' (önceki adımın kısalmasını
    kilitle; dış yük ondan sonra gelir).

    Çözücüdeki yöntem (``hrma.fea3d.pretension3d``): kesit düğümleri
    kopyalanır, A yanındaki elemanlar kopyalara bağlanır, her düğüm çifti
    u_A = u_B + s·n ile bağlanır (s: ek ön yük DOF'u = kısalma). Kesit
    düzlemsel olmalı ve gövdeyi ikiye ayırmalı; değilse isimli hata.
    """
    name: str
    section_group: str
    kind: str
    value: float

    def __post_init__(self):
        _ad(self.name, 'ön yük')
        if self.kind not in ('force', 'displacement'):
            raise Model3DError(f'{self.name}: kind force|displacement olmalı')
        object.__setattr__(self, 'value', _sonlu(
            self.value, 'value', pozitif=(self.kind == 'force')))


@dataclass(frozen=True)
class CyclicSymmetry:
    """Çevrimsel simetri: (ana, bağımlı) düğüm çiftleri, N sektör, eksen."""
    name: str
    pairs: np.ndarray
    n_sectors: int
    axis_point: np.ndarray
    axis_direction: np.ndarray

    def __post_init__(self):
        _ad(self.name, 'MPC')
        object.__setattr__(self, 'pairs', _cift_dizi(self.pairs, 'pairs'))
        if isinstance(self.n_sectors, bool) or not isinstance(
                self.n_sectors, numbers.Integral) or self.n_sectors < 2:
            raise Model3DError(f'{self.name}: n_sectors ≥ 2 tamsayı olmalı')
        object.__setattr__(self, 'axis_point',
                           _vektor(self.axis_point, 'axis_point'))
        object.__setattr__(self, 'axis_direction',
                           _vektor(self.axis_direction, 'axis_direction',
                                   birim_olmayan_sifir=True))


@dataclass(frozen=True)
class MirrorSymmetry:
    """Ayna simetrisi: düğüm grubu düzlemde (nokta, normal) normal yönde sabit."""
    name: str
    node_group: str
    plane_point: np.ndarray
    plane_normal: np.ndarray

    def __post_init__(self):
        _ad(self.name, 'MPC')
        object.__setattr__(self, 'plane_point',
                           _vektor(self.plane_point, 'plane_point'))
        object.__setattr__(self, 'plane_normal',
                           _vektor(self.plane_normal, 'plane_normal',
                                   birim_olmayan_sifir=True))


@dataclass(frozen=True)
class Equation:
    """Genel doğrusal HOMOJEN bağ (V308 FEA3D-F1C kalem 2; ccx ``*EQUATION``).

    Satır i: Σ_j ``coefficients[i, j]`` · u(``nodes[i, j]``, ``dofs[i, j]``)
    = 0. Diziler (k, m) şeklinde, m ≥ 2 (tek terimli satır bir sınır
    koşuludur → ``DisplacementBC``). Düğüm bağı (tie) ``u_a − u_b = 0``,
    rijit yüz bağı ``u_i,d − u_ref,d = 0`` ve eğik düzlem ``n·u = 0`` bu
    türün özel durumlarıdır (kurucular ``hrma.fea3d.constraints3d``).
    Sağ taraf daima 0: homojen olmayan bağ ccx ``*EQUATION``'da ek düğüm
    ister (``inp3d`` adıyla reddeder) — bu türde YOKTUR.

    Kapılar (adlı ``Model3DError``): şekil, tamsayı düğüm/DOF, DOF ∈ {0,1,2},
    sonlu katsayı, satırda sıfırdan farklı en az iki terim, satır içinde
    yinelenen (düğüm, DOF) yok. Düğüm aralığı modelde denetlenir.
    """
    name: str
    nodes: np.ndarray
    dofs: np.ndarray
    coefficients: np.ndarray

    def __post_init__(self):
        _ad(self.name, 'MPC')
        n = np.array(self.nodes)
        d = np.array(self.dofs)
        c = np.array(self.coefficients, dtype=float)
        for ad, a in (('nodes', n), ('dofs', d)):
            if a.dtype == np.bool_ or a.dtype.kind not in 'iu':
                raise Model3DError(f'{self.name}: {ad} tamsayı olmalı')
        if n.ndim != 2 or n.shape[1] < 2 or n.shape[0] == 0 or \
                d.shape != n.shape or c.shape != n.shape:
            raise Model3DError(
                f'{self.name}: nodes/dofs/coefficients aynı (k, m) şeklinde, '
                f'k ≥ 1, m ≥ 2 olmalı (verilen {n.shape}, {d.shape}, '
                f'{c.shape}); tek terimli satır sınır koşuludur')
        n = n.astype(np.int64)
        d = d.astype(np.int64)
        if np.any((d < 0) | (d > 2)):
            raise Model3DError(f'{self.name}: dofs 0, 1, 2 olmalı')
        if not np.all(np.isfinite(c)):
            raise Model3DError(f'{self.name}: katsayılar sonlu olmalı')
        if np.any(np.count_nonzero(c, axis=1) < 2):
            raise Model3DError(f'{self.name}: her satırda sıfırdan farklı en '
                               'az iki terim olmalı')
        anahtar = np.sort(3 * n + d, axis=1)
        if np.any(anahtar[:, 1:] == anahtar[:, :-1]):
            raise Model3DError(f'{self.name}: bir satırda aynı (düğüm, DOF) '
                               'iki kez geçemez')
        for a in (n, d, c):
            a.setflags(write=False)
        object.__setattr__(self, 'nodes', n)
        object.__setattr__(self, 'dofs', d)
        object.__setattr__(self, 'coefficients', c)


@dataclass(frozen=True)
class GapPairs:
    """Düğüm-düğüm tek yönlü aralık çiftleri (B2: gaps(pair_map, k_pen, g0)).

    Çift (i, j) = ``pairs[k]``; ``direction`` (3,) ya da (k, 3) kapanma yönü
    n (kurulumda BİRİM vektöre normlanır); ``initial_gap`` g0 [m] skaler ya
    da (k,). Aralık koşulu (CalculiX 2.23 kılavuzu §7.65 denk. 896 ile aynı
    biçim): g = g0 + n·(u_j − u_i) ≥ 0, temas kuvveti N ≥ 0, N·g = 0.

    ``penalty_stiffness`` [N/m]:
    * ``None`` (VARSAYILAN) → KESİN kısıt: aktif küme (Signorini)
      yinelemesi; kapanan çift homojen olmayan MPC (n·(u_j − u_i) = −g0)
      olarak elenir, sızma 0'dır. Ceza sayısı UYDURULMAZ (E'den ölçekleme
      YOK).
    * sayı → beyanlı CEZA yolu: kapanan çifte k·n nᵀ yayı; sızma −g = N/k
      yanıtta yayımlanır.
    """
    name: str
    pairs: np.ndarray
    direction: np.ndarray
    initial_gap: Union[float, np.ndarray]
    penalty_stiffness: Optional[float] = None

    def __post_init__(self):
        _ad(self.name, 'aralık')
        p = _cift_dizi(self.pairs, 'pairs')
        object.__setattr__(self, 'pairs', p)
        d = np.array(self.direction, dtype=float)
        if d.shape == (3,):
            d = np.broadcast_to(d, (len(p), 3)).copy()
        if d.shape != (len(p), 3) or not np.all(np.isfinite(d)) or np.any(
                np.linalg.norm(d, axis=1) == 0.0):
            raise Model3DError(f'{self.name}: direction (3,) ya da (k, 3) '
                               'sıfırsız sonlu olmalı')
        d = d / np.linalg.norm(d, axis=1)[:, None]
        d.setflags(write=False)
        object.__setattr__(self, 'direction', d)
        g = np.array(self.initial_gap, dtype=float)
        if g.ndim == 0:
            g = np.full(len(p), float(g))
        if g.shape != (len(p),) or not np.all(np.isfinite(g)) or np.any(g < 0):
            raise Model3DError(f'{self.name}: initial_gap ≥ 0 sonlu, skaler '
                               'ya da (k,) olmalı')
        g.setflags(write=False)
        object.__setattr__(self, 'initial_gap', g)
        if self.penalty_stiffness is not None:
            object.__setattr__(self, 'penalty_stiffness', _sonlu(
                self.penalty_stiffness, 'penalty_stiffness', pozitif=True))


@dataclass(frozen=True)
class TemperatureField:
    """Düğüm sıcaklıkları [K] ve gerilmesiz başvuru sıcaklığı [K]."""
    values: np.ndarray
    reference: float

    def __post_init__(self):
        v = np.array(self.values, dtype=float).reshape(-1)
        if v.size == 0 or not np.all(np.isfinite(v)) or np.any(v <= 0.0):
            raise Model3DError('sıcaklık alanı pozitif sonlu (K) olmalı')
        v.setflags(write=False)
        object.__setattr__(self, 'values', v)
        object.__setattr__(self, 'reference',
                           _sonlu(self.reference, 'reference', pozitif=True))


@dataclass(frozen=True)
class Step:
    """Analiz adımı (B2: Step{kind, active_loads, active_gaps,
    pretension_mode, outputs}).

    Yükler adım başına TOPLAMdır (artımlı değil): adım yalnız
    ``active_loads``'u taşır. ``active_gaps=False`` iken modelin aralık
    çiftleri o adımda yok sayılır. ``pretension_mode`` yalnız modelde
    ``Pretension`` varken anlamlıdır: 'force' her ön yük tanımını uygular
    (F_i ya da d); 'lock' her kesitin kısalmasını ÖNCEKİ adımdaki değerine
    kilitler (CalculiX ``*BOUNDARY, FIXED`` karşılığı)."""
    name: str
    kind: str
    active_loads: Tuple[str, ...]
    outputs: Tuple[str, ...]
    active_gaps: bool = False
    pretension_mode: str = 'force'

    def __post_init__(self):
        _ad(self.name, 'adım')
        if self.kind not in STEP_KINDS:
            raise Model3DError(f'{self.name}: kind {self.kind!r}; izinli '
                               f'{STEP_KINDS}')
        al = tuple(self.active_loads)
        if len(set(al)) != len(al) or not all(isinstance(x, str) for x in al):
            raise Model3DError(f'{self.name}: active_loads tekrarsız ad listesi')
        object.__setattr__(self, 'active_loads', al)
        out = tuple(self.outputs)
        if not out or any(o not in OUTPUTS for o in out) or \
                len(set(out)) != len(out):
            raise Model3DError(f'{self.name}: outputs {OUTPUTS} içinden, '
                               'tekrarsız ve boş olmayan olmalı')
        object.__setattr__(self, 'outputs', out)
        if not isinstance(self.active_gaps, bool):
            raise Model3DError(f'{self.name}: active_gaps bool olmalı')
        if self.pretension_mode not in PRETENSION_MODES:
            raise Model3DError(f'{self.name}: pretension_mode '
                               f'{PRETENSION_MODES} içinden olmalı')


@dataclass(frozen=True)
class ModelMeta:
    """Kimlik zinciri (T-3 v2 §A.4): plan → geometri → ağ. Her biri 16
    onaltılık imza ya da ``None`` (bilinmiyor; sahte imza yazılmaz)."""
    plan_signature: Optional[str]
    geometry_signature: Optional[str]
    mesh_signature: Optional[str]

    def __post_init__(self):
        for ad in ('plan_signature', 'geometry_signature', 'mesh_signature'):
            v = getattr(self, ad)
            if v is not None and not is_signature(v):
                raise Model3DError(f'meta.{ad} 16 karakterlik küçük harf '
                                   f'onaltılık imza ya da None olmalı: {v!r}')


@dataclass(frozen=True)
class ModelInputs:
    """Kullanıcı girdileri. ``design_cycles``: int ≥ 1 ya da ``None``
    ("girdi yok"). Varsayılan DEĞER YOKTUR — alan açıkça verilir."""
    design_cycles: Optional[int]

    def __post_init__(self):
        d = self.design_cycles
        if d is not None and (isinstance(d, bool) or not isinstance(
                d, numbers.Integral) or d < 1):
            raise Model3DError(f'design_cycles ≥ 1 tamsayı ya da None olmalı: '
                               f'{d!r}')


_YUK_GRUBU = {
    PressureLoad: ('face_group', 'face'),
    NodalForceLoad: ('node_group', 'node'),
    BodyForceLoad: ('element_group', 'element'),
    HeatFluxLoad: ('face_group', 'face'),
    FilmLoad: ('face_group', 'face'),
}
_MEKANIK_YUK = (PressureLoad, NodalForceLoad, BodyForceLoad)
_ISIL_YUK = (HeatFluxLoad, FilmLoad)


# ---------------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Model3D:
    """3B FEA modeli. Kurulumda baştan sona doğrulanır; diziler salt okunur."""
    nodes: np.ndarray
    elements: np.ndarray
    element_type: str
    groups: Mapping[str, Group]
    materials: Mapping[str, Material3D]
    sections: Mapping[str, str]
    steps: Tuple[Step, ...]
    meta: ModelMeta
    inputs: ModelInputs
    mesh_generator: str
    mesh_params: Optional[dict] = None
    bcs: Tuple[Union[DisplacementBC, TemperatureBC], ...] = ()
    loads: Tuple[object, ...] = ()
    mpcs: Tuple[Union[Pretension, CyclicSymmetry, MirrorSymmetry], ...] = ()
    gaps: Tuple[GapPairs, ...] = ()
    temperature: Optional[TemperatureField] = None
    schema: str = field(default=MODEL_SCHEMA, init=False)
    mesh_signature_computed: str = field(default='', init=False)

    # -- kurulum ------------------------------------------------------------
    def __post_init__(self):
        s = object.__setattr__
        if self.element_type not in ELEMENT_TYPES:
            raise Model3DError(f'element_type {self.element_type!r}; '
                               f'desteklenen {ELEMENT_TYPES}')
        if not isinstance(self.meta, ModelMeta):
            raise Model3DError('meta bir ModelMeta olmalı')
        if not isinstance(self.inputs, ModelInputs):
            raise Model3DError('inputs bir ModelInputs olmalı')
        X = np.array(self.nodes, dtype=float)
        if X.ndim != 2 or X.shape[1] != 3:
            raise Model3DError(f'nodes (N, 3) olmalı; şekil {X.shape}')
        E = np.array(self.elements)
        if E.dtype == np.bool_ or E.dtype.kind not in 'iu':
            raise Model3DError('elements tamsayı dizisi olmalı')
        E = E.astype(np.int64)
        X.setflags(write=False)
        E.setflags(write=False)
        s(self, 'nodes', X)
        s(self, 'elements', E)
        if self.mesh_params is not None:
            # kopya: çağıranın sözlüğü sonradan değişse de imza girdisi değişmez
            import json
            s(self, 'mesh_params', json.loads(canonical_json(self.mesh_params)))
        gruplar = {}
        if not isinstance(self.groups, Mapping):
            raise Model3DError('groups bir eşleme olmalı')
        for ad, g in self.groups.items():
            if not isinstance(g, Group):
                raise Model3DError(f'{ad!r}: grup bir Group olmalı')
            gruplar[ad] = g
        s(self, 'groups', types.MappingProxyType(dict(gruplar)))
        # Ağ + grup doğrulaması tek kaynaktan: imza hesabı her şeyi denetler
        # (şekil, sonluluk, aralık, boş küme, tekrar, yerel yüz numarası).
        from hrma.fea3d.signature3d import model_mesh_signature
        imza = model_mesh_signature(X, E, gruplar, generator=self.mesh_generator,
                                    params=self.mesh_params,
                                    plan_signature=self.meta.plan_signature)
        s(self, 'mesh_signature_computed', imza.signature)
        if self.meta.mesh_signature is not None and \
                self.meta.mesh_signature != imza.signature:
            raise StaleSignatureError(
                f'meta.mesh_signature {self.meta.mesh_signature} ağdan yeniden '
                f'hesaplanan {imza.signature} ile uyuşmuyor — bayat ağ çözülmez')
        self._malzeme_ve_kesit()
        self._bc_yuk_mpc()
        self._adimlar()

    def _grup(self, ad, tur, kim):
        g = self.groups.get(ad)
        if g is None:
            raise Model3DError(f'{kim}: {ad!r} grubu tanımlı değil')
        if g.kind != tur:
            raise Model3DError(f'{kim}: {ad!r} grubu {tur} türünde olmalı '
                               f'(verilen {g.kind})')
        return g

    def _malzeme_ve_kesit(self):
        s = object.__setattr__
        if not isinstance(self.materials, Mapping) or not self.materials:
            raise Model3DError('materials boş olmayan bir eşleme olmalı')
        for k, m in self.materials.items():
            _ad(k, 'malzeme anahtarı')
            if not isinstance(m, Material3D):
                raise Model3DError(f'{k!r}: Material3D olmalı')
        s(self, 'materials', types.MappingProxyType(dict(self.materials)))
        if not isinstance(self.sections, Mapping) or not self.sections:
            raise Model3DError('sections {eleman_grubu: malzeme} boş olamaz')
        kapsam = np.zeros(self.n_elems, dtype=np.int64)
        for g_ad, m_ad in self.sections.items():
            g = self._grup(g_ad, 'element', 'sections')
            if m_ad not in self.materials:
                raise Model3DError(f'sections: {m_ad!r} malzemesi tanımlı değil')
            np.add.at(kapsam, g.ids, 1)
        if np.any(kapsam != 1):
            eksik = int(np.count_nonzero(kapsam == 0))
            cift = int(np.count_nonzero(kapsam > 1))
            raise Model3DError(f'sections her elemanı TAM BİR KEZ kapsamalı: '
                               f'{eksik} eleman kesitsiz, {cift} eleman çift')
        s(self, 'sections', types.MappingProxyType(dict(self.sections)))

    def _bc_yuk_mpc(self):
        s = object.__setattr__
        adlar = set()

        def yeni_ad(ad):
            if ad in adlar:
                raise Model3DError(f'ad tekrarı: {ad!r} (bcs/loads/mpcs/gaps '
                                   'adları tekil olmalı)')
            adlar.add(ad)
        bcs = tuple(self.bcs)
        for b in bcs:
            if not isinstance(b, (DisplacementBC, TemperatureBC)):
                raise Model3DError(f'bcs öğesi tanınmıyor: {type(b).__name__}')
            yeni_ad(b.name)
            self._grup(b.node_group, 'node', b.name)
        loads = tuple(self.loads)
        for y in loads:
            if type(y) not in _YUK_GRUBU:
                raise Model3DError(f'loads öğesi tanınmıyor: {type(y).__name__}')
            yeni_ad(y.name)
            alan, tur = _YUK_GRUBU[type(y)]
            self._grup(getattr(y, alan), tur, y.name)
        mpcs = tuple(self.mpcs)
        for m in mpcs:
            yeni_ad(m.name)
            if isinstance(m, Pretension):
                self._grup(m.section_group, 'face', m.name)
            elif isinstance(m, MirrorSymmetry):
                self._grup(m.node_group, 'node', m.name)
            elif isinstance(m, CyclicSymmetry):
                self._cift_aralik(m.pairs, m.name)
            elif isinstance(m, Equation):
                if m.nodes.min() < 0 or m.nodes.max() >= self.n_nodes:
                    raise Model3DError(f'{m.name}: düğüm aralık dışı')
            else:
                raise Model3DError(f'mpcs öğesi tanınmıyor: {type(m).__name__}')
        gaps = tuple(self.gaps)
        for g in gaps:
            if not isinstance(g, GapPairs):
                raise Model3DError(f'gaps öğesi tanınmıyor: {type(g).__name__}')
            yeni_ad(g.name)
            self._cift_aralik(g.pairs, g.name)
        if self.temperature is not None:
            if not isinstance(self.temperature, TemperatureField):
                raise Model3DError('temperature bir TemperatureField olmalı')
            if self.temperature.values.shape != (self.n_nodes,):
                raise Model3DError('sıcaklık alanı düğüm sayısı uzunluğunda '
                                   'olmalı')
        s(self, 'bcs', bcs)
        s(self, 'loads', loads)
        s(self, 'mpcs', mpcs)
        s(self, 'gaps', gaps)

    def _cift_aralik(self, p, ad):
        if p.min() < 0 or p.max() >= self.n_nodes:
            raise Model3DError(f'{ad}: düğüm çifti aralık dışı')
        if np.any(p[:, 0] == p[:, 1]):
            raise Model3DError(f'{ad}: bir düğüm kendisiyle eşlenemez')

    def _adimlar(self):
        steps = tuple(self.steps)
        if not steps:
            raise Model3DError('en az bir adım (Step) gerekli')
        yuk = {y.name: y for y in self.loads}
        adlar = set()
        onceki_isil = False
        onceki_kuvvet_onyuk = False
        onyuk_var = any(isinstance(m, Pretension) for m in self.mpcs)
        for st in steps:
            if not isinstance(st, Step):
                raise Model3DError('steps öğeleri Step olmalı')
            if st.name in adlar:
                raise Model3DError(f'adım adı tekrarı: {st.name!r}')
            adlar.add(st.name)
            for ad in st.active_loads:
                if ad not in yuk:
                    raise Model3DError(f'{st.name}: {ad!r} yükü tanımlı değil')
                isil = isinstance(yuk[ad], _ISIL_YUK)
                if st.kind == 'thermal' and not isil:
                    raise Model3DError(f'{st.name}: ısıl adımda mekanik yük '
                                       f'{ad!r}')
                if st.kind != 'thermal' and isil:
                    raise Model3DError(f'{st.name}: mekanik adımda ısıl yük '
                                       f'{ad!r}')
            if st.active_gaps and not self.gaps:
                raise Model3DError(f'{st.name}: active_gaps ama gaps boş')
            kesit_malz = [self.materials[m] for m in self.sections.values()]
            if st.kind == 'thermal':
                if any(m.conductivity is None for m in kesit_malz):
                    raise Model3DError(f'{st.name}: ısıl adım için her kesit '
                                       'malzemesinde conductivity gerekli')
                onceki_isil = True
            if st.kind == 'thermo_static':
                if self.temperature is None and not onceki_isil:
                    raise Model3DError(f'{st.name}: termoelastik adım sıcaklık '
                                       'alanı ya da önceki ısıl adım ister')
                if any(m.alpha is None for m in kesit_malz):
                    raise Model3DError(f'{st.name}: termoelastik adım için her '
                                       'kesit malzemesinde alpha gerekli')
            if st.pretension_mode == 'lock':
                if not onyuk_var or not onceki_kuvvet_onyuk:
                    raise Model3DError(f'{st.name}: lock kipi için önce '
                                       "'force' kipinde ön yüklü bir adım "
                                       've Pretension gerekli')
            elif onyuk_var and st.kind != 'thermal':
                onceki_kuvvet_onyuk = True
        object.__setattr__(self, 'steps', steps)

    # -- yardımcılar --------------------------------------------------------
    @property
    def n_nodes(self) -> int:
        return int(self.nodes.shape[0])

    @property
    def n_elems(self) -> int:
        return int(self.elements.shape[0])

    @property
    def n_dof(self) -> int:
        return 3 * self.n_nodes

    def step(self, name: str) -> Step:
        for st in self.steps:
            if st.name == name:
                return st
        raise Model3DError(f'adım tanımlı değil: {name!r}')

    def load(self, name: str):
        for y in self.loads:
            if y.name == name:
                return y
        raise Model3DError(f'yük tanımlı değil: {name!r}')

    def element_materials(self):
        """(anahtarlar demeti, (E,) eleman → anahtar indeksi)."""
        anahtar = tuple(sorted(set(self.sections.values())))
        idx = np.empty(self.n_elems, dtype=np.int64)
        for g_ad, m_ad in self.sections.items():
            idx[self.groups[g_ad].ids] = anahtar.index(m_ad)
        return anahtar, idx

    def summary(self) -> dict:
        return {
            'schema': self.schema, 'element_type': self.element_type,
            'n_nodes': self.n_nodes, 'n_elems': self.n_elems,
            'n_dof': self.n_dof, 'groups': {k: g.kind for k, g in
                                            self.groups.items()},
            'materials': sorted(self.materials), 'steps': [
                {'name': s.name, 'kind': s.kind} for s in self.steps],
            'meta': {'plan_signature': self.meta.plan_signature,
                     'geometry_signature': self.meta.geometry_signature,
                     'mesh_signature': self.meta.mesh_signature,
                     'mesh_signature_computed': self.mesh_signature_computed},
            'inputs': {'design_cycles': self.inputs.design_cycles},
        }
